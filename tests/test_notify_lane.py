"""관심사 갈래 표(이슈 #20415 판 2) — `INTEREST`·`lane_of`·`LANE_SQL`·`deliver_of(lane=)`·갈래 설정 넷과 옮김."""
import itertools
import json

import pytest

import notifications
import notify
import people
import tracker
from helpers import capture_notes


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def test_interest_table_matches_spec():
    L = notify.lane_of
    for k in ("decision", "perm_ask", "report_ask", "blocked", "recheck"):
        assert L(k) == "ask"
    for k in ("merge_fail", "watch_fail", "ci", "sched_fail", "team", "hz_advisory", "license", "ddl_drift", "coord"):
        assert L(k) == "alert"
    for k in ("report_done", "plan_ready", "work_done", "cal_soon", "briefing", "mail_draft", "remind", "dispose"):
        assert L(k) == "result"
    for k in ("session_end", "chain_done", "merge", "decision_resume", "merge_resume", "push_resume", "perm_auto",
              "launch_blocked", "spawn", "dep_unblocked", "next_round", "watch_ok", "pan_check", "steward", "team_link"):
        assert L(k) == "log"
    assert set(notify.INTEREST.values()) <= set(notify.LANES)
    assert set(notify.INTEREST) <= set(notify.KINDS)
    assert notify.LANES == ("ask", "alert", "result", "log")


def test_lane_of_two_meaning_kinds():
    assert notify.lane_of("batch", prio=4) == "alert" and notify.lane_of("batch", prio=3) == "log"
    assert notify.lane_of("other", reply=True, url="https://x") == "ask"
    assert notify.lane_of("other", url="https://x/r") == "result"
    assert notify.lane_of("other") == "log"


def _put(conn, at, kind, prio=3, url="", refs="", issue_id=None):
    cur = conn.execute("INSERT INTO notification(at,kind,title,prio,url,refs,issue_id) VALUES(?,?,?,?,?,?,?)",
                       (at, kind, "t", prio, url, refs, issue_id))
    conn.commit()
    return cur.lastrowid


def _sql_lane(conn, nid):
    return conn.execute(f"SELECT {notify.LANE_SQL} FROM notification WHERE id=?", (nid,)).fetchone()[0]


def test_unknown_kind_is_alert_in_python_and_sql(conn):
    assert notify.lane_of("nightly") == "alert" and notify.lane_of("no_such") == "alert"
    assert _sql_lane(conn, _put(conn, "2026-12-14T10:00:00", "no_such")) == "alert"
    assert _sql_lane(conn, _put(conn, "2026-12-14T10:00:00", "nightly")) == "alert"


def test_lane_sql_agrees_with_row_lane(conn):
    at = "2026-12-14T10:00:00"
    # other 의 답 판정 — 세 이슈: at-10분(답) · at-20분(15분 밖) · at+1분(뒤라 아님)
    for issue, created in ((1, "2026-12-14T09:50:00"), (2, "2026-12-14T09:40:00"), (3, "2026-12-14T10:01:00")):
        conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,created,state,updated) VALUES(?,?,?,?,?,?,?)",
                     (issue, "s", f"m{issue}", "q", created, "sent", created))
    conn.commit()
    ids = []
    for kind, prio, url, refs, issue in itertools.product(
            notify.KINDS, (3, 4), ("", "https://x"), ("", '{"lane":"result"}', "깨진{", '{"lane":"nope"}'), (None, 1, 2, 3)):
        if kind != "other" and issue is not None:
            continue
        ids.append(_put(conn, at, kind, prio, url, refs, issue))
    assert len(ids) > 400
    rows = conn.execute(f"SELECT *, {notify.LANE_SQL} AS lane_sql FROM notification").fetchall()
    for r in rows:
        assert r["lane_sql"] == notify.row_lane(r, conn), dict(r)
    by = {(r["kind"], r["issue_id"], r["url"], r["refs"], r["prio"]): r["lane_sql"] for r in rows}
    assert by[("other", 1, "", "", 3)] == "ask" and by[("other", 2, "", "", 3)] == "log"
    assert by[("other", 3, "https://x", "", 3)] == "result"
    assert by[("merge", None, "", '{"lane":"result"}', 3)] == "result"      # refs 의 갈래가 종류보다 앞선다
    assert by[("merge", None, "", "깨진{", 3)] == "log"                       # 깨진 refs 는 무시


def test_row_lane_reads_dicts_with_missing_columns():
    assert notify.row_lane({"kind": "decision"}) == "ask"
    assert notify.row_lane({"kind": "batch", "prio": 4}) == "alert"
    assert notify.row_lane({"kind": "other", "url": "u"}) == "result"      # conn 없으면 답 판정은 안 한다


def test_deliver_of_lane_defaults():
    p = {"lanes": dict(notify.LANE_DEFAULT), "deliver": {}, "mute_kinds": ()}
    assert notify.deliver_of("decision", p) == "sound"
    assert notify.deliver_of("report_done", p) == "quiet"
    assert notify.deliver_of("session_end", p) == "inbox"
    assert notify.deliver_of("blocked", p, lane="alert") == "sound"
    assert notify.deliver_of("no_such", p) == "sound"            # 모르는 종류 = 이상
    assert notify.deliver_of("merge", {}) == "inbox"             # lanes 가 없으면 공장값


def test_deliver_override_and_mute_beat_lane():
    p = {"lanes": dict(notify.LANE_DEFAULT), "deliver": {"report_done": "digest", "merge_fail": "quiet"},
         "mute_kinds": ("ci",)}
    assert notify.deliver_of("report_done", p) == "digest"
    assert notify.deliver_of("merge_fail", p) == "quiet"
    assert notify.deliver_of("ci", p) == "off"


def test_acct_kinds_ignore_lanes():
    p = {"lanes": {l: "inbox" for l in notify.LANES}, "deliver": {}, "mute_kinds": (), "phone_notice": "hold"}
    assert notify.deliver_of("acct_limit", p) == "" and notify.deliver_of("acct_switch", p) == "digest"
    assert notify.deliver_of("acct_switch", dict(p, phone_notice="send")) == ""


def test_digest_self_never_inbox():
    p = {"lanes": {"ask": "sound", "alert": "sound", "result": "digest", "log": "inbox"}, "deliver": {}, "mute_kinds": ()}
    assert notify.deliver_of("notice_digest", p, lane="log") == "quiet"
    assert notify.deliver_of("notice_digest", p, lane="result") == "quiet"
    assert notify.deliver_of("quiet_digest", p, lane="ask") == "sound"


def test_load_pref_lane_factory_and_bad_value(conn):
    assert notify.load_pref(conn)["lanes"] == notify.LANE_DEFAULT
    people.pref_set(conn, "notify.lane.ask", None, "digest")        # ask 에 없는 선택지 → 공장값
    assert notify.load_pref(conn)["lanes"]["ask"] == "sound"
    assert "quiet" in notify.parse_deliver("merge=quiet").values()


def test_load_pref_migrates_phone_notice_once(conn):
    people.pref_set(conn, "notify.phone_notice", None, "send")
    assert notify.load_pref(conn)["lanes"]["log"] == "quiet"
    assert notify.load_pref(conn)["phone_notice"] == "send"
    people.pref_set(conn, "notify.lane.log", None, "inbox")
    assert notify.load_pref(conn)["lanes"]["log"] == "inbox"


def test_digest_where_agrees_with_deliver_of(conn):
    at = "2026-12-14T10:00:00"
    conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,created,state,updated) VALUES(1,'s','m','q',?, 'sent', ?)",
                 ("2026-12-14T09:55:00", "2026-12-14T09:55:00"))
    conn.commit()
    kinds = list(notify.KINDS) + ["no_such"]
    for k in kinds:
        _put(conn, at, k, 4 if k == "batch" else 3)
    _put(conn, at, "other", url="https://x/r")
    _put(conn, at, "other", issue_id=1)
    _put(conn, at, "merge", refs='{"lane":"result"}')
    _put(conn, at, "notice_digest", refs='{"lane":"result"}')
    rows = conn.execute("SELECT * FROM notification").fetchall()
    base = {"deliver": {"report_done": "digest", "merge_fail": "quiet"}, "mute_kinds": ("ci", "spawn"), "phone_notice": "hold"}
    for lanes in ({"log": "digest"}, {"result": "digest"}, {"result": "digest", "log": "digest"}, {}):
        pref = dict(base, lanes=dict(notify.LANE_DEFAULT, **lanes))
        where, args = notify.digest_where(pref)
        got = {r[0] for r in conn.execute(f"SELECT id FROM notification WHERE {where}", args)}
        want = {r["id"] for r in rows if notify.deliver_of(r["kind"], pref, lane=notify.row_lane(r, conn)) == "digest"}
        assert got == want and want, lanes
    # 아무것도 낮 묶음이 아니면 식은 거짓이다
    pref = {"lanes": dict(notify.LANE_DEFAULT), "deliver": {}, "mute_kinds": (), "phone_notice": "send"}
    where, args = notify.digest_where(pref)
    assert conn.execute(f"SELECT COUNT(*) FROM notification WHERE {where}", args).fetchone()[0] == 0


def test_digest_on():
    p = {"lanes": dict(notify.LANE_DEFAULT), "deliver": {}, "mute_kinds": (), "phone_notice": "send"}
    assert notify.digest_on(p) is False
    assert notify.digest_on(dict(p, phone_notice="hold")) is True                          # 계정 종류
    assert notify.digest_on(dict(p, lanes=dict(p["lanes"], log="digest"))) is True
    assert notify.digest_on(dict(p, deliver={"spawn": "digest"})) is True
    assert notify.digest_on(dict(p, deliver={"spawn": "banner"})) is False


# ── emit_detail 이 갈래를 따른다(Task 2) ──────────────────────────────────────────────────────────────


def test_log_lane_is_inbox_only_by_factory(monkeypatch, conn):
    sent = capture_notes(monkeypatch)
    assert notify.emit_detail("session_end", "끝", now="2026-12-14T12:00:00", conn=conn) == (False, "lane")
    row = conn.execute("SELECT gate, sent FROM notification").fetchone()
    assert (row["gate"], row["sent"]) == ("lane", 0) and sent == []


def test_log_lane_at_night_is_lane_not_quiet(monkeypatch, conn):
    """알림함만이 조용시간보다 먼저다 — 밤 행이 `quiet` 를 받으면 아침 밤사이 묶음이 폰으로 끌어온다."""
    capture_notes(monkeypatch)
    notify.emit_detail("spawn", "발사", now="2026-12-14T23:00:00", conn=conn)
    assert conn.execute("SELECT gate FROM notification").fetchone()["gate"] == "lane"


def test_note_carries_lane_and_mode(monkeypatch, conn):
    sent = capture_notes(monkeypatch)
    notify.emit_detail("report_done", "리포트", now="2026-12-14T12:00:00", conn=conn)
    assert sent[-1]["lane"] == "result" and sent[-1]["mode"] == "quiet"


def test_lane_sound_keeps_prio_but_override_sound_lifts(monkeypatch, conn):
    sent = capture_notes(monkeypatch)
    notify.emit_detail("decision", "결정", prio=2, now="2026-12-14T12:00:00", conn=conn)
    assert sent[-1]["mode"] == "sound" and sent[-1]["prio"] == 2
    people.pref_set(conn, "notify.deliver", None, "decision=sound")
    notify.emit_detail("decision", "결정2", prio=2, now="2026-12-14T12:01:00", conn=conn, burst=False, backoff=False)
    assert sent[-1]["prio"] == 3


def test_call_site_lane_overrides_and_lands_in_refs(monkeypatch, conn):
    sent = capture_notes(monkeypatch)
    notify.emit_detail("blocked", "보류", prio=4, lane="alert", refs={"merge_request": 7},
                       now="2026-12-14T12:00:00", conn=conn)
    assert sent[-1]["lane"] == "alert"
    assert json.loads(conn.execute("SELECT refs FROM notification").fetchone()["refs"]) == {"lane": "alert", "merge_request": 7}


def test_call_site_lane_decides_the_mode(monkeypatch, conn):
    """덮은 갈래의 받는 방식을 쓴다 — 기록 종류도 `lane="result"` 면 결과 갈래 공장값(조용히)으로 나간다."""
    sent = capture_notes(monkeypatch)
    assert notify.emit_detail("team_link", "넘어옴", lane="result", now="2026-12-14T12:00:00", conn=conn) == (True, "")
    assert sent[-1]["lane"] == "result" and sent[-1]["mode"] == "quiet"
    assert json.loads(conn.execute("SELECT refs FROM notification").fetchone()["refs"]) == {"lane": "result"}


def test_bad_lane_argument_is_ignored(monkeypatch, conn, capsys):
    sent = capture_notes(monkeypatch)
    notify.emit_detail("decision", "결정", lane="nope", now="2026-12-14T12:00:00", conn=conn)
    assert sent[-1]["lane"] == "ask"
    assert conn.execute("SELECT refs FROM notification").fetchone()["refs"] == ""
    assert "nope" in capsys.readouterr().err


def test_other_reply_url_and_bare(monkeypatch, conn):
    sent = capture_notes(monkeypatch)
    conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,created,state,updated) VALUES(5,'s','m','q',?,'sent',?)",
                 ("2026-12-14T11:55:00", "2026-12-14T11:55:00"))
    conn.commit()
    assert notify.emit_detail("other", "답", issue_id=5, now="2026-12-14T12:00:00", conn=conn) == (True, "")
    assert sent[-1]["lane"] == "ask" and sent[-1]["mode"] == "sound"
    assert notify.emit_detail("other", "결과", url="https://h/r", now="2026-12-14T12:01:00", conn=conn) == (True, "")
    assert sent[-1]["lane"] == "result"
    assert notify.emit_detail("other", "그냥", now="2026-12-14T12:02:00", conn=conn) == (False, "lane")


def test_acct_kind_note_mode_is_blank(monkeypatch, conn):
    """계정 한도 종류는 갈래 밖이라 받는 방식이 빈 값(중요도대로) — note 의 `mode` 도 빈 값이다."""
    sent = capture_notes(monkeypatch)
    notify.emit_detail("acct_limit", "한도", prio=4, now="2026-12-14T12:00:00", conn=conn)
    assert sent[-1]["mode"] == "" and sent[-1]["lane"] == "alert"


def test_gate_label_lane():
    assert notifications.GATE_LABEL["lane"] == "알림함만"


def test_blocked_two_meanings(monkeypatch, conn):
    """머지 보류·경합 `blocked` 는 이상 갈래, 세션 막힘(호출부 갈래 없음)은 종류 기본인 답 필요다."""
    import merge_worker
    sent = capture_notes(monkeypatch)
    people.pref_set(conn, "notify.lane.ask", None, "inbox")
    row = {"issue_id": 5, "branch": "b", "id": 1}
    merge_worker._notify(row, "보류", "x", kind="blocked")
    assert sent and sent[-1]["lane"] == "alert"
    assert notify.emit_detail("blocked", "막힘", prio=4, now="2026-12-14T12:00:00", conn=conn) == (False, "lane")


def test_merge_fail_has_no_lane_override(monkeypatch, conn):
    """`merge_fail` 은 종류 기본(이상)이라 호출부가 갈래를 `refs` 에 박지 않는다."""
    import merge_worker
    capture_notes(monkeypatch)
    merge_worker._notify({"issue_id": 5, "branch": "b", "id": 1}, "실패", "x")
    refs = json.loads(conn.execute("SELECT refs FROM notification WHERE kind='merge_fail'").fetchone()["refs"] or "{}")
    assert "lane" not in refs


def test_team_lanes(monkeypatch, conn):
    """`teampush._notify(lane="result")` 는 결과, 받기 멈춤 경로(갈래 없음)는 종류 기본 이상, teamapply 처리는 결과."""
    import teamapply
    import teampush
    sent = capture_notes(monkeypatch)
    teampush._notify("내 답이 늦어", "b", 7, lane="result")
    assert sent[-1]["lane"] == "result"
    teampush._notify("팀 보내기가 막혔다", "b", 8)
    assert sent[-1]["lane"] == "alert"
    teamapply.run_after(conn, teamapply.Ctx(ranges={}, me="me", after=[("notify", "넘어왔다", "본문", 9)], seen={}))
    # 꼴 손질(판 3) 뒤라 제목은 `결과 · #9`, 원래 제목 글은 본문 요지가 든다
    assert sent[-1]["lane"] == "result" and sent[-1]["title"].startswith("결과 · ") and "넘어왔다" in sent[-1]["body"]


# ── 알림함 네 갈래(Task 6) ─────────────────────────────────────────────────

def test_recent_and_unread_count_take_lanes(conn):
    for i, kind in enumerate(("decision", "merge_fail", "report_done", "session_end")):
        _put(conn, f"2026-12-14T10:0{i}:00", kind)
    _put(conn, "2026-12-14T10:05:00", "blocked", refs=json.dumps({"lane": "alert"}))   # 호출부가 덮은 갈래
    rows = notify.recent(conn, lanes=("log",))
    assert [r["kind"] for r in rows] == ["session_end"]
    assert all("lane" in r for r in notify.recent(conn)) and all("lane" in r for r in notify.recent(conn, fold=True))
    assert {r["kind"]: r["lane"] for r in notify.recent(conn, fold=True)} == {
        "decision": "ask", "merge_fail": "alert", "report_done": "result", "session_end": "log", "blocked": "alert"}
    assert sorted(r["kind"] for r in notify.recent(conn, lanes=("alert",), fold=True)) == ["blocked", "merge_fail"]
    assert notify.recent(conn, lanes=("alert",), kind="blocked")[0]["kind"] == "blocked"        # 종류와 AND
    assert notify.recent(conn, lanes=("ask",), kind="merge_fail") == []
    assert notify.unread_count(conn, lanes=("ask", "alert")) == 3
    assert notify.unread_count(conn, lanes=("ask", "alert"), fold=True) == 3
    assert notify.unread_count(conn, lanes=notify.LANES, fold=True) == 5
    assert notify.unread_count(conn, lanes=("bogus",)) == 0
    assert notify.unread_count(conn) == 4 and notify.unread_count(conn, notice=True) == 1        # 옛 길 그대로


# ── 최종 리뷰 반영(F1·F4) ─────────────────────────────────────────────────

def test_batch_limit_stop_failure_is_alert_and_reaches_the_phone(monkeypatch, conn):
    """한도로 선 세션을 못 끈 알림(`batch`, 기본 중요도 3)은 이상 갈래다 — 사람이 그 세션을 봐야 push 가 풀리니 공장 설정에서도
    폰에 간다. 갈래를 안 덮으면 `batch` 중요도 3 은 기록이라 알림함에만 남는다."""
    import batch
    import dispatch
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: (False, "no such session"))
    monkeypatch.setattr(notify, "_now", lambda: "2026-12-14T12:00:00")
    sent = capture_notes(monkeypatch)
    assert batch.stop_limit_stopped("abcd1234", "push")[0] is False
    assert [n["kind"] for n in sent] == ["batch"]
    assert sent[0]["lane"] == "alert" and sent[0]["mode"] == "sound"
    row = tracker.connect().execute("SELECT gate, sent FROM notification WHERE kind='batch'").fetchone()
    assert row["gate"] == ""


def test_batch_limit_stop_success_stays_log(monkeypatch, conn):
    import batch
    import dispatch
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: (True, "stopped"))
    monkeypatch.setattr(notify, "_now", lambda: "2026-12-14T12:00:00")
    sent = capture_notes(monkeypatch)
    assert batch.stop_limit_stopped("abcd1234", "push")[0] is True
    assert sent == []                                             # push_resume 은 기록 — 알림함에만


def test_emit_never_raises_on_non_dict_refs(monkeypatch, conn):
    """`emit()` 은 안 터진다 — `lane=` 을 덮을 때 refs 가 dict 가 아니어도 갈래만 무시하고 알림은 간다."""
    capture_notes(monkeypatch)
    assert notify.emit_detail("decision", "결정", refs="이상한 글", lane="alert",
                              now="2026-12-14T12:00:00", conn=conn)[0] in (True, False)
    assert notify.emit("decision", "결정2", refs=["a"], lane="alert", now="2026-12-14T12:05:00", conn=conn) in (True, False)


# ── 꼴 하나(판 3 Task 1) ───────────────────────────────────────────────────

def test_emit_shapes_outgoing_note_but_not_ledger_row(monkeypatch, conn):
    """발송 note 는 `답 필요 · #N <이슈 제목>` 꼴이고 원장 행의 제목·본문은 호출부가 준 그대로다."""
    iid = tracker.create(conn, "검색·필터 꼴", size="S")
    sent = capture_notes(monkeypatch)
    title = f"🧭 결정 필요: #{iid} 검색"
    notify.emit_detail("decision", title, body="고를 것이 있다\n둘째 줄", issue_id=iid,
                       url=f"{notify.config.OPS_SVC_BASE.rstrip('/')}/decisions?d=1", now="2026-12-14T12:00:00", conn=conn)
    n = sent[-1]
    assert n["shaped"] is True
    assert n["title"] == f"답 필요 · #{iid} 검색·필터 꼴"
    assert n["body"].splitlines()[-1] == "→ 결정 카드" and n["body"].startswith("결정 필요 — 고를 것이 있다")
    row = conn.execute("SELECT title, body FROM notification WHERE kind='decision'").fetchone()
    assert (row["title"], row["body"]) == (title, "고를 것이 있다\n둘째 줄")


def test_emit_about_gist_columns(monkeypatch, conn):
    sent = capture_notes(monkeypatch)
    notify.emit_detail("merge_fail", "머지 실패", body="긴 본문", about="머지 게이트 빨강 #2294",
                       gist="전체 시험 1건 실패", url=f"{notify.config.OPS_SVC_BASE.rstrip('/')}/merge?repo=watchdog",
                       now="2026-12-14T12:00:00", conn=conn)
    assert sent[-1]["title"] == "이상 · 머지 게이트 빨강 #2294"
    assert sent[-1]["body"] == "전체 시험 1건 실패\n→ 머지 요청"


def test_shape_failure_sends_original_note(monkeypatch, conn, capsys):
    import notifshape
    sent = capture_notes(monkeypatch)
    monkeypatch.setattr(notifshape, "shape", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert notify.emit_detail("decision", "결정 필요: 원문", body="본문", now="2026-12-14T12:00:00", conn=conn)[0] is True
    assert sent[-1]["title"] == "결정 필요: 원문" and sent[-1]["body"] == "본문" and not sent[-1].get("shaped")
    assert "꼴 손질 실패" in capsys.readouterr().err


def test_acct_kinds_are_not_shaped(monkeypatch, conn):
    sent = capture_notes(monkeypatch)
    notify.emit_detail("acct_limit", "계정 한도 70%", body="본문", now="2026-12-14T12:00:00", conn=conn)
    assert sent[-1]["title"] == "계정 한도 70%" and sent[-1]["body"] == "본문" and not sent[-1].get("shaped")
