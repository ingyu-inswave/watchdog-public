"""맨 위 카드 모형과 글(이슈 #20072 Task 4, `wpcard`) — 안 본·본 할 일, 확인할 것·소식, 못 셈.

원장은 루트 conftest 가 시험마다 돌리는 임시 `tracker.DB_PATH` 다. 시각은 지금 기준 상대값으로만 적는다."""
import datetime
import os
import sqlite3
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import pytest  # noqa: E402
import notify  # noqa: E402
import retract  # noqa: E402
import tracker  # noqa: E402
import wpcard  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(_PLUGIN)), "tests"))     # 핵심 tests — 요청 사본 도우미
from ask_copy_fixture import apply_changes, console_at, send_changes  # noqa: E402

NOW_DT = datetime.datetime.now().replace(microsecond=0)
NOW = NOW_DT.isoformat()


def ago(minutes):
    return (NOW_DT - datetime.timedelta(minutes=minutes)).isoformat()


@pytest.fixture
def conn():
    c = tracker.connect()
    tracker.setting_set(c, retract.FROM_KEY, "0")     # 쓸기 시작점 — 배포 뒤 첫 tick 이 적는 값
    yield c
    c.close()


def _note(conn, kind, title="t", *, at=None, sent=1, gate="", dedup="", issue_id=None, prio=3, cleared_at=None, url=""):
    cur = conn.execute(
        "INSERT INTO notification(at,kind,title,prio,issue_id,dedup,sent,gate,cleared_at,url) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (at or ago(5), kind, title, prio, issue_id, dedup, sent, gate, cleared_at, url))
    conn.commit()
    return cur.lastrowid


def _issue(conn, title):
    cur = conn.execute("INSERT INTO issue(title, created, updated) VALUES(?,?,?)", (title, ago(600), ago(600)))
    conn.commit()
    return cur.lastrowid


def _decision(conn, iid, *, at=None, deferred=False):
    seq = conn.execute("SELECT COALESCE(MAX(seq),0)+1 FROM issue_decision WHERE issue_id=?", (iid,)).fetchone()[0]
    conn.execute("INSERT INTO issue_decision(issue_id,seq,title,created,deferred_at) VALUES(?,?,?,?,?)",
                 (iid, seq, "d", at or ago(5), ago(1) if deferred else None))
    conn.commit()


def _collect(conn, *, seen_at=None, dismissed=(), pref=None):
    return wpcard.collect(conn, NOW, seen_at=ago(60) if seen_at is None else seen_at, dismissed=dismissed if isinstance(dismissed, dict) else set(dismissed),
                          pref=pref if pref is not None else notify.load_pref(conn))


def _item(cat, n=1, label="", at=None, url=None):
    return {"cat": cat, "key": f"{cat}:{label}", "issue": None, "label": label or cat, "at": at or ago(5),
            "tag": "", "n": n, "url": url if url is not None else f"/x/{cat}"}


def _model(unseen=(), seen=()):
    return {"unseen": list(unseen), "seen": list(seen), "counted_at": NOW}


# ── render ─────────────────────────────────────────────────────────────────────

UNSEEN_4 = _model(unseen=[_item("perm_ask", label="권한 요청 #7"), _item("decision", n=2, label="#1 결정 2 · 가"),
                          _item("decision", label="#2 결정 · 나")])
SEEN_4 = _model(seen=[_item("decision", n=3, label="#1 결정 3 · 가"), _item("login", label="Claude 로그인 edge01")])


def test_render_titles():
    r = wpcard.render(UNSEEN_4)
    assert r["title"] == "할 일 4건 · 결정 3 · 권한 요청 1"
    assert (r["state"], r["n"], r["url_path"]) == ("new", 4, "/decisions")
    assert r["body"].startswith("#1 결정 2 · 가 / #2 결정 · 나 / 권한 요청 #7 — ")   # 갈래 차례: 결정 · 권한 요청
    r = wpcard.render(SEEN_4)
    assert (r["title"], r["state"], r["url_path"]) == ("본 할 일 4건 남음", "calm", "/notifications")
    r = wpcard.render(_model())
    assert (r["title"], r["state"], r["url_path"]) == ("할 일 없음", "calm", "/notifications")
    r = wpcard.render(None, last_at=ago(30))
    assert (r["title"], r["state"], r["url_path"]) == ("할 일 수 확인 못 함", "unknown", "/notifications")
    assert r["body"] == f"관제소를 열어 보기 — 마지막으로 센 때 {ago(30)[11:16]}"


def test_render_never_says_new():
    for m in (UNSEEN_4, SEEN_4, _model(), None):
        r = wpcard.render(m)
        assert "새" not in r["title"] and "새" not in r["body"]


def test_render_body_order():
    """판단 10 차례 — 안 본 할 일 세 줄 + 그 밖 → 본 할 일 수 → 확인 시각. 확인할 것·소식은 카드에 안 접는다."""
    unseen = [_item("blocked", label=f"#{i} 막힘") for i in range(1, 6)]
    r = wpcard.render(_model(unseen=unseen, seen=SEEN_4["seen"]))
    assert r["body"] == ("#1 막힘 / #2 막힘 / #3 막힘 / 그 밖 2건 — 본 할 일 4건 남음"
                         f" — 확인 {NOW[11:16]}")
    assert [k for k, _ in r["parts"]] == ["todo", "seen", "time"]
    assert " — ".join(t for _, t in r["parts"]) == r["body"]
    r = wpcard.render(_model(seen=SEEN_4["seen"]))         # 안 본 것이 없으면 본 할 일을 줄로
    assert r["body"] == f"#1 결정 3 · 가 / Claude 로그인 edge01 — 확인 {NOW[11:16]}"


def test_card_has_no_fold_parts():
    for m in (UNSEEN_4, SEEN_4, _model(), None, _model(unseen=[_item("blocked")], seen=SEEN_4["seen"])):
        r = wpcard.render(m)
        assert {k for k, _ in r["parts"]} <= {"todo", "seen", "time", "open"}
        assert "fold" not in r


def test_card_tap_single_unseen_goes_to_it():
    m = _model(unseen=[_item("merge_fail", label="머지 실패 #5", url="/merge?repo=w")])
    c = wpcard.render(m)
    assert c["url_path"] == "/merge?repo=w" and c["actions"] == [("알림함", "/notifications")]


def test_card_tap_single_item_with_many_decisions_is_still_one():
    c = wpcard.render(_model(unseen=[_item("decision", n=3, url="/decisions?d=9")]))
    assert c["url_path"] == "/decisions?d=9" and c["actions"] == [("알림함", "/notifications")]


def test_card_tap_many_unseen_goes_to_decisions():
    c = wpcard.render(UNSEEN_4)
    assert c["url_path"] == "/decisions"
    # 갈래 차례 첫 Item — 결정이 권한 요청보다 앞이다(입력 차례는 권한 요청이 먼저)
    assert c["actions"] == [("첫 할 일", "/x/decision"), ("알림함", "/notifications")]
    assert UNSEEN_4["unseen"][0]["cat"] == "perm_ask"


def test_card_tap_many_unseen_without_decision_goes_to_notifications():
    """안 본 Item 이 둘 넘어도 결정이 없으면 결정 목록이 아니라 알림함으로 간다 — 단추는 그대로다."""
    m = _model(unseen=[_item("perm_ask", label="권한 요청 #7"), _item("blocked", label="#2 막힘")])
    c = wpcard.render(m)
    assert c["url_path"] == "/notifications"
    assert c["actions"] == [("첫 할 일", "/x/blocked"), ("알림함", "/notifications")]      # 갈래 차례 첫 Item


def test_card_tap_calm_and_unknown_go_to_notifications():
    for m in (_model(), _model(seen=SEEN_4["seen"]), None):
        c = wpcard.render(m)
        assert c["url_path"] == "/notifications" and c["actions"] == []


def test_render_seen_lines_cap_with_rest():
    """안 본 것이 없을 때 본 할 일 줄도 안 본 줄과 같은 꼴 — 세 줄 + 「그 밖 N건」."""
    seen = [_item("blocked", label=f"#{i} 막힘") for i in range(1, 6)]
    r = wpcard.render(_model(seen=seen))
    assert r["body"] == f"#1 막힘 / #2 막힘 / #3 막힘 / 그 밖 2건 — 확인 {NOW[11:16]}"


def test_render_quiet_suffix():
    r = wpcard.render(_model(), quiet_until="07:30")
    assert r["body"].endswith("조용시간 — 07:30 에 다시 센다")


# ── collect ────────────────────────────────────────────────────────────────────

def test_collect_counts_quiet_gated_todo(conn):
    nid = _note(conn, "perm_ask", "권한 요청: x", sent=0, gate="quiet", dedup="perm_ask:12")
    m = _collect(conn)
    assert [(i["cat"], i["key"], i["tag"]) for i in m["unseen"]] == [("perm_ask", "perm_ask:12", f"n{nid}")]
    assert wpcard.render(m)["title"] == "할 일 1건 · 권한 요청 1"


def test_collect_skips_user_gated_rows(conn):
    """사람이 고른 게이트(mute·minprio·notice)에 막힌 행·거둔 행·창 밖 행은 안 센다."""
    for gate in ("mute", "minprio", "notice"):
        _note(conn, "blocked", sent=0, gate=gate)
    _note(conn, "blocked", cleared_at=ago(1))
    _note(conn, "blocked", at=ago(60 * 24 * (retract.WINDOW_DAYS + 1)))
    m = _collect(conn)
    assert m["unseen"] == [] and m["seen"] == []


def test_collect_skips_user_muted_kind(conn):
    _note(conn, "perm_ask", dedup="perm_ask:3")
    _note(conn, "blocked", issue_id=None, dedup="blocked:abc")
    tracker.setting_set(conn, "notify.deliver", "perm_ask=off")
    assert [i["cat"] for i in _collect(conn)["unseen"]] == ["blocked"]
    tracker.setting_set(conn, "notify.deliver", "blocked=digest,perm_ask=off")
    assert _collect(conn)["unseen"] == []


def test_collect_skips_inbox_only_lane_and_reads_refs_lane(conn):
    """갈래 방식 알림함만(`inbox`)은 사람이 끈 것과 같다(#20415 판 2) — 카드가 안 센다. 호출부가 덮은 갈래(`refs.lane`)를 읽는다."""
    assert "inbox" in wpcard._USER_OFF
    _note(conn, "perm_ask", dedup="perm_ask:3")
    nid = _note(conn, "blocked", issue_id=None, dedup="blocked:abc")
    conn.execute("UPDATE notification SET refs=? WHERE id=?", ('{"lane":"alert"}', nid))
    conn.commit()
    tracker.setting_set(conn, "notify.lane.ask", "inbox")
    assert [i["cat"] for i in _collect(conn)["unseen"]] == ["blocked"]       # 머지 보류는 이상 갈래라 남는다
    tracker.setting_set(conn, "notify.lane.alert", "inbox")
    assert _collect(conn)["unseen"] == []


def test_collect_skips_below_min_prio(conn):
    _note(conn, "blocked", prio=2, dedup="blocked:a")
    tracker.setting_set(conn, "notify.min_prio", "3")
    assert _collect(conn)["unseen"] == []


def test_collect_dedups_perm_ask_again(conn):
    _note(conn, "perm_ask", "권한 요청: x", at=ago(40), dedup="perm_ask:12")
    late = _note(conn, "perm_ask", "권한 요청 — 30분째 답 없음: x", at=ago(10), dedup="perm_ask_again:12")
    m = _collect(conn)
    assert len(m["unseen"]) == 1
    assert (m["unseen"][0]["key"], m["unseen"][0]["at"], m["unseen"][0]["tag"]) == ("perm_ask:12", ago(10), f"n{late}")


def test_collect_seen_by_dismiss(conn):
    a = _note(conn, "blocked", issue_id=None, dedup="blocked:a")
    _note(conn, "blocked", issue_id=None, dedup="blocked:b")
    m = _collect(conn, dismissed={f"n{a}"})
    assert [i["key"] for i in m["unseen"]] == ["blocked:blocked:b"]
    assert [i["key"] for i in m["seen"]] == ["blocked:blocked:a"]


def test_collect_dismiss_before_seen_at_does_not_hide_a_later_alert(conn):
    """본 때 앞에 밀어 치운 앞 장은 본 때가 이미 덮는다 — 그 뒤 같은 대상의 다시 알림은 안 본 할 일이다."""
    old = _note(conn, "perm_ask", at=ago(90), dedup="perm_ask:5")
    _note(conn, "perm_ask", at=ago(10), dedup="perm_ask_again:5")
    m = _collect(conn, seen_at=ago(60), dismissed={f"n{old}"})
    assert [i["key"] for i in m["unseen"]] == ["perm_ask:5"]


def test_collect_dismiss_covers_only_what_came_before_it(conn):
    """밀어 치운 장 뒤에 온 같은 대상의 알림은 안 본 할 일이다(판단 9) — 치운 것은 그 장까지만 「봤다」다."""
    iid = _issue(conn, "가")
    q1 = _note(conn, "report_ask", "첫 물음", issue_id=iid, at=ago(40))
    m = _collect(conn, dismissed={f"n{q1}"})
    assert m["unseen"] == [] and [i["key"] for i in m["seen"]] == [f"report_ask:#{iid}"]      # 뒤에 온 것이 없으면 본 채다
    q2 = _note(conn, "report_ask", "둘째 물음", issue_id=iid, at=ago(20))
    m = _collect(conn, dismissed={f"n{q1}"})
    assert [(i["key"], i["tag"], i["n"]) for i in m["unseen"]] == [(f"report_ask:#{iid}", f"n{q2}", 1)] and m["seen"] == []
    m = _collect(conn, dismissed={f"n{q1}", f"n{q2}"})
    assert m["unseen"] == [] and [i["n"] for i in m["seen"]] == [1]


def test_dec_dismiss_does_not_cover_later_decision(conn):
    """결정 장(`wd.dec.<이슈>`)을 치운 때 뒤에 온 결정은 안 본 것이다 — 치운 때가 그 알림 행보다 늦어야 센다."""
    iid = _issue(conn, "가")
    _decision(conn, iid, at=ago(30))
    _note(conn, "decision", "결정", issue_id=iid, at=ago(30))
    _decision(conn, iid, at=ago(20))
    _note(conn, "decision", "결정 둘", issue_id=iid, at=ago(20))
    tag = f"wd.dec.{iid}"
    m = _collect(conn, dismissed={tag: ago(25)})
    assert [(i["key"], i["n"]) for i in m["unseen"]] == [(f"decision:{iid}", 1)]
    assert [(i["key"], i["n"]) for i in m["seen"]] == [(f"decision:{iid}", 1)]
    m = _collect(conn, dismissed={tag: ago(15)})
    assert m["unseen"] == [] and [(i["key"], i["n"]) for i in m["seen"]] == [(f"decision:{iid}", 2)]


def test_dec_dismiss_does_not_cover_a_decision_that_never_reached_the_phone(conn):
    """나가지 못한 결정 행(burst 로 막힘, sent=0)은 장이 보여 준 적이 없다 — 장을 치워도 그 결정은 안 본 채다."""
    iid = _issue(conn, "가")
    _decision(conn, iid, at=ago(30))
    _note(conn, "decision", "결정", issue_id=iid, at=ago(30), sent=1)
    _decision(conn, iid, at=ago(29))
    _note(conn, "decision", "결정 둘", issue_id=iid, at=ago(29), sent=0, gate="burst")
    m = _collect(conn, dismissed={f"wd.dec.{iid}": ago(25)})
    assert [(i["key"], i["n"]) for i in m["unseen"]] == [(f"decision:{iid}", 1)]
    assert [(i["key"], i["n"]) for i in m["seen"]] == [(f"decision:{iid}", 1)]


def test_decision_group_carries_latest_open_decision_id(conn):
    """그룹이 가장 늦게 만들어진 열린 결정 id(`did`)를 싣는다 — 카드 탭 주소가 쓴다."""
    iid = _issue(conn, "가")
    _decision(conn, iid, at=ago(30))
    _decision(conn, iid, at=ago(20))
    _decision(conn, iid, at=ago(10), deferred=True)
    g = wpcard._decision_groups(conn, ago(600), notify.load_pref(conn))[f"decision:{iid}"]
    last = conn.execute("SELECT id FROM issue_decision WHERE issue_id=? AND seq=2", (iid,)).fetchone()[0]
    assert g["did"] == last


def test_decision_groups_skip_other_peoples_asks(tmp_path):
    """남의 요청(`team_ask` 에서 받은 사람이 내가 아니거나 답을 기다리지 않는 것)의 열린 물음은 맨 위 카드에 안 선다(이슈 #20494 판 2, M-3)."""
    changes = send_changes(5001, "alice", "bob", 2)
    alice, bob = console_at(tmp_path / "a.db", "alice"), console_at(tmp_path / "b.db", "bob")
    try:
        for c, me in ((alice, "alice"), (bob, "bob")):
            apply_changes(c, changes, me)
        assert wpcard._decision_groups(alice, ago(600), notify.load_pref(alice)) == {}
        assert wpcard._decision_groups(bob, ago(600), notify.load_pref(bob))["decision:5001"]["n"] == 2
    finally:
        alice.close()
        bob.close()


def test_collect_dedup_row_does_not_make_a_seen_one_unseen(conn):
    """중복으로 막힌 행은 같은 일을 또 알린 것이다 — 본 할 일을 알림 없이 안 본 것으로 되살리지 않는다. 앞 행이 끝났으면 새 할 일이다."""
    iid = _issue(conn, "가")
    a = _note(conn, "blocked", "막힘", issue_id=iid, at=ago(40), dedup="blocked:x")
    b = _note(conn, "blocked", "막힘", issue_id=iid, at=ago(20), dedup="blocked:x", sent=0, gate="dedup")
    m = _collect(conn, dismissed={f"n{a}"})
    assert m["unseen"] == [] and len(m["seen"]) == 1
    assert _collect(conn, seen_at=ago(30))["unseen"] == []
    conn.execute("UPDATE notification SET cleared_at=? WHERE id=?", (ago(30), a))
    conn.commit()
    assert [i["tag"] for i in _collect(conn, dismissed={f"n{a}"})["unseen"]] == [f"n{b}"]


def test_collect_quiet_repeat_is_not_a_new_todo(conn):
    """밤에 또 낸 같은 알림은 `quiet` 으로 막힌다(조용시간 판정이 먼저) — `dedup` 이 같으면 본 채, 비었으면 정말 새로 온 할 일이다."""
    iid = _issue(conn, "가")
    _note(conn, "blocked", "막힘", issue_id=iid, at=ago(40), dedup="blocked:x")
    _note(conn, "blocked", "막힘", issue_id=iid, at=ago(20), dedup="blocked:x", sent=0, gate="quiet")
    assert _collect(conn, seen_at=ago(30))["unseen"] == []
    jid = _issue(conn, "나")
    _note(conn, "blocked", "막힘", issue_id=jid, at=ago(40))
    b = _note(conn, "blocked", "또 막힘", issue_id=jid, at=ago(20), sent=0, gate="quiet")
    assert [i["tag"] for i in _collect(conn, seen_at=ago(30))["unseen"]] == [f"n{b}"]


def _split(m):
    return [(i["key"], i["n"], i["at"]) for i in m["unseen"]], [(i["key"], i["n"], i["at"]) for i in m["seen"]]


def test_collect_decisions_split_by_dismiss_within_one_issue(conn):
    """같은 이슈 결정 둘 — 앞 것을 밀어 치운 뒤 온 결정은 안 본 것 하나, 앞 것은 본 것 하나로 센다. 본문 줄만 이슈마다 묶는다."""
    iid = _issue(conn, "가")
    key = f"decision:{iid}"
    _decision(conn, iid, at=ago(50))
    a = _note(conn, "decision", issue_id=iid, at=ago(50))
    assert _split(_collect(conn, dismissed={f"n{a}"})) == ([], [(key, 1, ago(50))])
    _decision(conn, iid, at=ago(20))
    b = _note(conn, "decision", issue_id=iid, at=ago(20))
    m = _collect(conn, dismissed={f"n{a}"})
    assert _split(m) == ([(key, 1, ago(20))], [(key, 1, ago(50))])
    assert [i["label"] for i in m["unseen"] + m["seen"]] == [f"#{iid} 결정 · 가"] * 2
    r = wpcard.render(m)
    assert (r["title"], r["n"]) == ("할 일 1건 · 결정 1", 1) and "본 할 일 1건 남음" in r["body"]
    assert _split(_collect(conn, dismissed={f"n{a}", f"n{b}"})) == ([], [(key, 2, ago(20))])


def test_collect_decisions_split_by_seen_at_within_one_issue(conn):
    iid = _issue(conn, "가")
    _decision(conn, iid, at=ago(90))
    _decision(conn, iid, at=ago(30))
    key = f"decision:{iid}"
    assert _split(_collect(conn, seen_at=ago(60))) == ([(key, 1, ago(30))], [(key, 1, ago(90))])


def test_collect_decision_renotify_does_not_make_a_dismissed_one_unseen(conn):
    """결정은 자기가 만들어진 때로 잰다 — 밀어 치운 결정의 재알림(확정 예고) 행이 와도 본 채다. 할 일이 새로 온 것이 아니다."""
    iid = _issue(conn, "가")
    _decision(conn, iid, at=ago(50))
    a = _note(conn, "decision", issue_id=iid, at=ago(50))
    _note(conn, "decision", "곧 기본값으로 확정", issue_id=iid, at=ago(10))
    assert _split(_collect(conn, dismissed={f"n{a}"})) == ([], [(f"decision:{iid}", 1, ago(50))])


def test_collect_seen_by_seen_at(conn):
    _note(conn, "blocked", at=ago(90), dedup="blocked:a")
    m = _collect(conn, seen_at=ago(60))
    assert m["unseen"] == [] and [i["key"] for i in m["seen"]] == ["blocked:blocked:a"]


def test_collect_rows_before_start_point_not_counted(conn):
    """시작점(`notify.clear_from_id`) 앞의 원장 할 일 행은 나갔든 막혔든 쓸기가 해소를 안 적는다 — 세면 영영 남는다. 시작점이
    비면 원장 할 일 행은 하나도 안 센다(열린 결정은 센다)."""
    _note(conn, "blocked", sent=0, gate="quiet", dedup="blocked:old-gated")
    old = _note(conn, "blocked", dedup="blocked:old-sent")
    tracker.setting_set(conn, retract.FROM_KEY, str(old))
    _note(conn, "blocked", sent=0, gate="dedup", dedup="blocked:new-gated")
    _note(conn, "blocked", dedup="blocked:new-sent")
    assert sorted(i["key"] for i in _collect(conn)["unseen"]) == ["blocked:blocked:new-gated", "blocked:blocked:new-sent"]
    conn.execute("DELETE FROM setting WHERE key=?", (retract.FROM_KEY,))
    conn.commit()
    iid = _issue(conn, "가")
    _decision(conn, iid)
    assert [i["key"] for i in _collect(conn)["unseen"]] == [f"decision:{iid}"]


def test_decision_item_url(conn):
    """열린 결정이 여럿이면 가장 늦게 만든 결정으로 — 밀어 둔 결정은 세지 않는다."""
    iid = _issue(conn, "가")
    _decision(conn, iid, at=ago(20))
    _decision(conn, iid, at=ago(10))
    want = conn.execute("SELECT MAX(id) FROM issue_decision WHERE issue_id=?", (iid,)).fetchone()[0]
    _decision(conn, iid, at=ago(8), deferred=True)
    m = _collect(conn)
    assert [(i["key"], i["url"]) for i in m["unseen"]] == [(f"decision:{iid}", f"/decisions?d={want}")]


def test_ledger_item_url_is_latest_row_url_or_filled(conn):
    """원장 할 일 그룹의 주소 — 가장 늦은 행의 `url` 칸, 비었으면 `notify.note_url` 이 채운 것(이슈 화면 → 종류별 기본 → 알림함 그 행)."""
    iid = _issue(conn, "가")
    _note(conn, "blocked", issue_id=iid, dedup="blocked:s1", at=ago(20), url="/old")
    _note(conn, "blocked", issue_id=iid, dedup="blocked:s2", at=ago(10), url="/issues/%d/talk" % iid)
    nid = _note(conn, "perm_ask", dedup="perm_ask:7", at=ago(10))
    base = notify.config.OPS_SVC_BASE.rstrip("/")
    _note(conn, "watch_fail", "ci_x", dedup="ci_x", at=ago(9))
    got = {i["cat"]: i["url"] for i in _collect(conn)["unseen"]}
    assert got["blocked"] == f"/issues/{iid}/talk"
    assert got["perm_ask"] == f"{base}/notifications#n{nid}"
    assert got["watch_fail"] == f"{base}/infra/check"


def test_collect_targets(conn):
    """판단 13 열쇠 — 막힘·확인 요청은 이슈, 머지 실패는 이슈+브랜치, 감시 실패는 계정·점검 이름."""
    iid = _issue(conn, "아주 긴 이슈 제목이 스물네 글자를 넘어서 잘린다")
    _note(conn, "blocked", issue_id=iid, dedup="blocked:s1")
    _note(conn, "blocked", issue_id=iid, dedup="blocked:s2")
    _note(conn, "report_ask", issue_id=iid)
    _note(conn, "merge_fail", f"머지 실패: #{iid} br-a", issue_id=iid)
    _note(conn, "merge_fail", f"머지 실패: #{iid} br-b", issue_id=iid)
    _note(conn, "merge_fail", f"🚨 머지 실패: #{iid} br-a", issue_id=iid)
    _note(conn, "watch_fail", "🔴 Claude 로그인 만료", dedup="claude-relogin:edge04:abc")
    _note(conn, "watch_fail", "⏰ 마감", dedup="claude-deadline:edge04:1")
    _note(conn, "watch_fail", "⚠️ disk")
    _note(conn, "watch_fail", "🔴 disk")
    m = _collect(conn)
    got = sorted((i["cat"], i["key"]) for i in m["unseen"])
    assert got == sorted([("blocked", f"blocked:#{iid}"), ("report_ask", f"report_ask:#{iid}"),
                          ("merge_fail", f"merge_fail:#{iid}:br-a"), ("merge_fail", f"merge_fail:#{iid}:br-b"),
                          ("login", "login:edge04"), ("watch_fail", "watch_fail:감시 실패: disk")])
    labels = {i["key"]: i["label"] for i in m["unseen"]}
    assert labels[f"blocked:#{iid}"] == f"#{iid} 막힘 · 아주 긴 이슈 제목이 스물네 글자를 넘어서…"
    assert labels["login:edge04"] == "Claude 로그인 edge04"
    assert labels["watch_fail:감시 실패: disk"] == "감시 실패 disk"
    cats = [i["cat"] for i in m["unseen"]]
    assert cats == sorted(cats, key=["merge_fail", "blocked", "decision", "perm_ask", "report_ask",
                                     "watch_fail", "login"].index)


def test_collect_decisions_from_open_decisions(conn):
    """결정은 원장 행이 아니라 밀어 두지 않은 열린 결정 — 이슈마다 한 Item, n 은 그 이슈의 열린 결정 수."""
    a, b = _issue(conn, "가"), _issue(conn, "나")
    _decision(conn, a, at=ago(20))
    _decision(conn, a, at=ago(10))
    _decision(conn, b, at=ago(90))
    _decision(conn, b, deferred=True)
    conn.execute("UPDATE issue_decision SET state='answered' WHERE issue_id=? AND seq=1", (b,))
    conn.commit()
    _decision(conn, b, at=ago(120))
    m = _collect(conn)
    assert [(i["key"], i["n"], i["label"]) for i in m["unseen"]] == [(f"decision:{a}", 2, f"#{a} 결정 2 · 가")]
    assert [(i["key"], i["n"], i["label"]) for i in m["seen"]] == [(f"decision:{b}", 1, f"#{b} 결정 · 나")]
    d = _note(conn, "decision", issue_id=a, at=ago(10))      # 그 결정 알림을 밀어 치웠다
    m = _collect(conn, dismissed={f"n{d}"})
    assert [i["key"] for i in m["seen"]] == [f"decision:{a}", f"decision:{b}"]
    tracker.setting_set(conn, "notify.deliver", "decision=digest")
    m = _collect(conn)
    assert m["unseen"] == [] and m["seen"] == []


def test_target_is_public(conn):
    nid = _note(conn, "perm_ask", dedup="perm_ask_again:12")
    row = conn.execute("SELECT id, kind, title, issue_id, dedup FROM notification WHERE id=?", (nid,)).fetchone()
    assert wpcard.target(row) == ("perm_ask", "perm_ask:12", None)


# ── strip_glyphs · count ───────────────────────────────────────────────────────

def test_strip_glyphs():
    assert wpcard.strip_glyphs("🚨 머지 실패: #12 br", "merge_fail") == "머지 실패: #12 br"
    assert wpcard.strip_glyphs("⚠️ disk", "watch_fail") == "감시 실패: disk"
    assert wpcard.strip_glyphs("#2393 내 글", "other") == "#2393 내 글"
    assert wpcard.strip_glyphs("⚠️ disk", "batch") == "disk"


def test_card_unknown_on_locked_db(monkeypatch):
    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(wpcard, "collect", locked)
    assert wpcard.count(NOW, seen_at=ago(60), dismissed=set()) is None


def test_card_unknown_on_any_error_or_slow(monkeypatch):
    monkeypatch.setattr(wpcard, "collect", lambda *a, **kw: 1 / 0)
    assert wpcard.count(NOW, seen_at="", dismissed=set()) is None
    clock = iter([0.0, wpcard.CARD_COUNT_SEC + 0.5])
    monkeypatch.setattr(wpcard.time, "monotonic", lambda: next(clock, 99.0))
    monkeypatch.setattr(wpcard, "collect", lambda *a, **kw: _model())
    assert wpcard.count(NOW, seen_at="", dismissed=set()) is None


def test_count_reads_the_ledger(conn):
    _note(conn, "perm_ask", dedup="perm_ask:1")
    m = wpcard.count(NOW, seen_at=ago(60), dismissed=set())
    assert [i["key"] for i in m["unseen"]] == ["perm_ask:1"]


# ── 챙길 차례(이슈 #20147 규칙 타) ─────────────────────────────────────────────────

def _hold(conn, iid, until, since):
    conn.execute("UPDATE issue SET archived_until=?, wait_since=? WHERE id=?", (until, since, iid))
    conn.commit()


def test_recheck_lane_counts_issues_from_0830_and_sits_last(conn):
    """목록에는 자정부터, 카드는 08:30 부터. 지난 것은 늘. 한 이슈에 결정과 챙길 차례가 함께면 둘로 센다. 갈래는 맨 끝, 같은 갈래
    안은 목록 차례(이른 날 먼저). 받는 방식이 끔이면 없다."""
    assert wpcard.LANES[-1] == ("recheck", "챙길 차례") and "recheck" not in wpcard._ROW_KINDS
    today = NOW_DT.date()
    day = lambda n: (today + datetime.timedelta(days=n)).isoformat()   # noqa: E731
    a, b = _issue(conn, "고객사 나 — 새 버전 전달"), _issue(conn, "고객사 사 — 시험 서버 주소 받기")
    _hold(conn, a, day(0), day(-14))
    _hold(conn, b, day(-2), day(-20))
    plain = _issue(conn, "그냥 보관")
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", (day(-1), plain))
    conn.commit()
    _decision(conn, a, at=f"{day(0)}T08:00:00")
    pref, seen = notify.load_pref(conn), f"{day(-30)}T00:00:00"

    def collect(hm, **kw):
        return wpcard.collect(conn, f"{day(0)}T{hm}:00", seen_at=seen, dismissed=kw.get("dismissed", set()), pref=pref)

    early = collect("08:20")
    assert [i["key"] for i in early["unseen"] if i["cat"] == "recheck"] == [f"recheck:{b}"]
    m = collect("08:40")
    assert [i["key"] for i in m["unseen"]] == [f"decision:{a}", f"recheck:{b}", f"recheck:{a}"]
    labels = {i["key"]: i["label"] for i in m["unseen"]}
    assert labels[f"recheck:{a}"] == f"#{a} 챙길 차례 · 고객사 나 — 새 버전 전달"
    assert {i["key"]: i["url"] for i in m["unseen"] if i["cat"] == "recheck"} == {f"recheck:{a}": f"/issues/{a}",
                                                                                   f"recheck:{b}": f"/issues/{b}"}
    assert wpcard.render(m)["title"] == "할 일 3건 · 결정 1 · 챙길 차례 2"

    # 그 이슈를 실은 챙길 차례 알림을 밀어 치우면 본 것이 된다
    nid = conn.execute("INSERT INTO notification(at,kind,title,sent,refs) VALUES(?,?,?,?,?)",
                       (f"{day(0)}T08:30:05", "recheck", "챙길 이슈 2건", 1,
                        f'{{"recheck": {{"{a}": "{day(0)}"}}}}')).lastrowid
    conn.commit()
    m = collect("08:40", dismissed={f"n{nid}"})
    assert [i["key"] for i in m["seen"]] == [f"recheck:{a}"]

    tracker.setting_set(conn, "notify.deliver", "recheck=off")
    pref = notify.load_pref(conn)
    assert [i for i in collect("08:40")["unseen"] if i["cat"] == "recheck"] == []
