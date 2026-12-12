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


def _note(conn, kind, title="t", *, at=None, sent=1, gate="", dedup="", issue_id=None, prio=3, cleared_at=None):
    cur = conn.execute(
        "INSERT INTO notification(at,kind,title,prio,issue_id,dedup,sent,gate,cleared_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (at or ago(5), kind, title, prio, issue_id, dedup, sent, gate, cleared_at))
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
    return wpcard.collect(conn, NOW, seen_at=ago(60) if seen_at is None else seen_at, dismissed=set(dismissed),
                          pref=pref if pref is not None else notify.load_pref(conn))


def _item(cat, n=1, label="", at=None):
    return {"cat": cat, "key": f"{cat}:{label}", "issue": None, "label": label or cat, "at": at or ago(5),
            "tag": "", "n": n}


def _model(unseen=(), seen=(), check=(), info=()):
    return {"unseen": list(unseen), "seen": list(seen), "check": list(check), "info": list(info), "counted_at": NOW}


# ── render ─────────────────────────────────────────────────────────────────────

UNSEEN_4 = _model(unseen=[_item("perm_ask", label="권한 요청 #7"), _item("decision", n=2, label="#1 결정 2 · 가"),
                          _item("decision", label="#2 결정 · 나")])
SEEN_4 = _model(seen=[_item("decision", n=3, label="#1 결정 3 · 가"), _item("login", label="Claude 로그인 edge01")])


def test_render_titles():
    r = wpcard.render(UNSEEN_4)
    assert r["title"] == "할 일 4건 · 결정 3 · 권한 요청 1"
    assert (r["state"], r["n"], r["url_path"]) == ("new", 4, "/")
    assert r["body"].startswith("#1 결정 2 · 가 / #2 결정 · 나 / 권한 요청 #7 — ")   # 갈래 차례: 결정 · 권한 요청
    r = wpcard.render(SEEN_4)
    assert (r["title"], r["state"], r["url_path"]) == ("본 할 일 4건 남음", "calm", "/")
    r = wpcard.render(_model())
    assert (r["title"], r["state"], r["url_path"]) == ("할 일 없음", "calm", "/notifications")
    r = wpcard.render(None, last_at=ago(30))
    assert (r["title"], r["state"], r["url_path"]) == ("할 일 수 확인 못 함", "unknown", "/")
    assert r["body"] == f"관제소를 열어 보기 — 마지막으로 센 때 {ago(30)[11:16]}"


def test_render_never_says_new():
    for m in (UNSEEN_4, SEEN_4, _model(), None):
        r = wpcard.render(m)
        assert "새" not in r["title"] and "새" not in r["body"]


def test_render_body_order_and_fold():
    """판단 10 차례 — 안 본 할 일 세 줄 + 그 밖 → 확인할 것 → 소식 → 본 할 일 수 → 확인 시각. 접힌 줄이 있으면 fold."""
    unseen = [_item("blocked", label=f"#{i} 막힘") for i in range(1, 6)]
    m = _model(unseen=unseen, seen=SEEN_4["seen"], check=[("배치", "배치 실패 x"), ("CI", "빌드 깨짐")],
               info=[f"소식{i}" for i in range(7)])
    r = wpcard.render(m)
    assert r["body"] == ("#1 막힘 / #2 막힘 / #3 막힘 / 그 밖 2건 — 확인할 것 2건: 배치 실패 x / CI · 빌드 깨짐"
                         " — 소식 7건: 소식0 / 소식1 / 소식2 / 소식3 / 소식4 / 그 밖 2건 — 본 할 일 4건 남음"
                         f" — 확인 {NOW[11:16]}")
    assert r["fold"] is True
    assert [k for k, _ in r["parts"]] == ["todo", "check", "info", "seen", "time"]
    assert " — ".join(t for _, t in r["parts"]) == r["body"]
    r = wpcard.render(_model(seen=SEEN_4["seen"]))         # 안 본 것이 없으면 본 할 일을 줄로
    assert r["body"] == f"#1 결정 3 · 가 / Claude 로그인 edge01 — 확인 {NOW[11:16]}"
    assert r["fold"] is False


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


def test_collect_check_and_info(conn):
    """확인할 것·소식 — 본 때 뒤에 나간 행, 최신이 위. 확인할 것은 종류 이름을 앞에(제목이 그 이름으로 시작하면 생략)."""
    tracker.setting_set(conn, "notify.phone_notice", "send")    # 통지(머지됨)를 폰에 보내는 사람 — 기본(hold)이면 낮 묶음이라 안 실린다
    _note(conn, "batch", "🔔 배치 늦음", prio=4, at=ago(20))
    _note(conn, "ci", "CI 깨짐", at=ago(15))
    _note(conn, "merge", "✅ 머지됨 #3", at=ago(10))
    _note(conn, "other", "회의록 정리 끝", at=ago(5))
    _note(conn, "merge", "본 때 앞", at=ago(90))
    _note(conn, "ci", "막힌 행", sent=0, gate="quiet", at=ago(5))
    tracker.setting_set(conn, "notify.deliver", "batch=banner")
    _note(conn, "spawn", "판 밖 발사됨", at=ago(3))
    m = _collect(conn)
    assert m["check"] == [("판 밖 발사", "판 밖 발사됨"), ("CI", "CI 깨짐")]    # 배너로 고른 배치는 크게(loud) — 안 접힌다
    assert m["info"] == ["회의록 정리 끝", "머지됨 #3"]
    assert m["counted_at"] == NOW
    assert "CI 깨짐" in wpcard.render(m)["body"] and "CI · CI 깨짐" not in wpcard.render(m)["body"]


def _chat(conn, iid, *, created, updated=None, state="sent"):
    conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,created,state,updated) VALUES(?,?,?,?,?,?,?,?)",
                 (iid, "s", "m", "session", "글", created, state, updated or created))
    conn.commit()


def test_collect_folded_skips_replies(conn):
    """내 글에 온 답은 제 대화 장으로 나갔다 — 카드의 소식으로 한 번 더 세지 않는다. 발송 때와 같은 판정이라, 보낸 글이 15분보다
    앞이거나 알림 뒤이거나 알림 뒤에야 전달된 것이면 소식이다."""
    ids = {k: _issue(conn, k) for k in ("답", "늦은 답", "알림 뒤 글", "알림 뒤 전달")}
    _chat(conn, ids["답"], created=ago(20))
    _chat(conn, ids["늦은 답"], created=ago(10 + notify.REPLY_MIN + 1))
    _chat(conn, ids["알림 뒤 글"], created=ago(5))
    _chat(conn, ids["알림 뒤 전달"], created=ago(12), updated=ago(5))
    for title, iid in ids.items():
        _note(conn, "other", title, at=ago(10), issue_id=iid)
    _note(conn, "ci", "CI 깨짐", at=ago(10), issue_id=ids["답"])          # `other` 만 답이다
    m = _collect(conn)
    assert sorted(m["info"]) == sorted(["늦은 답", "알림 뒤 글", "알림 뒤 전달"])
    assert m["check"] == [("CI", "CI 깨짐")]


def test_count_is_unknown_when_replies_cannot_be_read(conn, monkeypatch):
    """답 판정이 실패하면 소식 수를 지어내지 않는다 — 카드는 못 셈이다(판단 20)."""
    iid = _issue(conn, "가")
    _note(conn, "other", "답", issue_id=iid)
    assert wpcard.count(NOW, seen_at=ago(60), dismissed=set())["info"] == ["답"]

    def locked(*a):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(notify, "is_reply", locked)
    assert wpcard.count(NOW, seen_at=ago(60), dismissed=set()) is None


def test_collect_folded_skips_user_off_kind(conn):
    """끔·낮 묶음으로 둔 종류는 카드의 확인할 것·소식에도 안 실린다 — 바꾸기 전에 나간 행이어도(전역 제약, 판단 15)."""
    _note(conn, "ci", "CI 깨짐", at=ago(15))
    _note(conn, "other", "회의록 정리 끝", at=ago(5))
    tracker.setting_set(conn, "notify.deliver", "ci=digest,other=off")
    m = _collect(conn)
    assert m["check"] == [] and m["info"] == []


def test_fold_line():
    assert wpcard.fold_line("check", "ci", "🔴 CI 깨짐") == ("CI", "CI 깨짐")
    assert wpcard.fold_line("info", "other", "📝 회의록 정리 끝") == "회의록 정리 끝"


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
