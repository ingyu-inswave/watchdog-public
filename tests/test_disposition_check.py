"""#1963 판 2 Task 1 — 위임 처분 정책 층(검사·상한 셈·거절 줄)과 손 붙이기 입구의 inherit 거절.

검사는 아무것도 쓰지 않는다. 거절 줄은 `refuse` 하나가 발견처에 한 줄만 남긴다. 상한은 출처가 `dispose` 인
`[위임 처분]` 줄만 센다 — 같은 줄머리를 다른 출처로 흉내 내도 안 센다."""
import pytest

import disposition
import issues
import tracker
from helpers import new_issue

BG = "aaaa1111"  # 관제소 루트 conftest 의 `origin_bound` 세션 id8


def _tomorrow():
    import datetime
    return (datetime.date.today() + datetime.timedelta(days=1)).isoformat()


F = {"title": "로그 줄 오타", "body": "", "why": "판 밖", "size": "S"}


def test_passes_for_bound_live_session(conn, origin_bound):
    f = {"title": "로그 줄 오타", "body": "", "why": "판 밖", "size": "S"}
    assert disposition.check(conn, "등록만", origin_bound.iid, f, origin_bound.sid,
                             agents=origin_bound.agents) is None


def test_continue_and_record_pass_too(conn, origin_bound):
    for kind in ("이어서", "기록만"):
        assert disposition.check(conn, kind, origin_bound.iid, dict(F), origin_bound.sid,
                                 agents=origin_bound.agents) is None, kind


def _dispose_line(conn, iid, n=1):
    for _ in range(n):
        tracker.add_log(conn, iid, f"{disposition.HEAD} 등록만 #1 「x」", src=("dispose", "등록만", ""))


@pytest.mark.parametrize("case,key", [
    ("switch_off", "꺼짐"), ("origin_done", "발견처"), ("origin_archived", "발견처"), ("fragment", "발견처"),
    ("origin_missing", "발견처"),
    ("unbound", "신원"), ("attach_only", "신원"), ("dead", "신원"), ("no_sid", "신원"),
    ("cap_all", "상한"), ("cap_issue", "상한"), ("risk_tag", "위험"), ("risk_word_body", "위험"),
    ("risk_word_title", "위험"), ("risk_word_why", "위험"),
    ("continue_m", "크기"), ("continue_queued", "머지 큐"), ("continue_merged", "머지 큐")])
def test_refusal_keys(conn, origin_bound, case, key):
    kind, f, sid, agents, iid = "등록만", dict(F), origin_bound.sid, origin_bound.agents, origin_bound.iid
    if case == "switch_off":
        tracker.setting_set(conn, "dispose.on", "0")
    elif case == "origin_done":
        conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
        conn.commit()
    elif case == "origin_archived":
        assert tracker.archive(conn, iid, _tomorrow())
    elif case == "fragment":
        parent = new_issue(conn, "조정 이슈", tags=tracker.COORD_TAG)
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (parent, iid))
        conn.commit()
    elif case == "origin_missing":
        iid = 999999
    elif case == "unbound":
        sid, agents = "bbbb2222", {**agents, "bbbb2222": {"state": "working", "pid": "1"}}
    elif case == "attach_only":
        other = new_issue(conn, "붙임만")
        tracker.attach_session(conn, other, "cccc3333", {"sid": "", "name": "x"}, origin="attach")
        tracker.attach_session(conn, iid, "cccc3333", {"sid": "", "name": "x"}, origin="attach")
        sid, agents = "cccc3333", {**agents, "cccc3333": {"state": "working", "pid": "1"}}
    elif case == "dead":
        agents = {BG: {"state": "idle"}}
    elif case == "no_sid":
        sid = ""
    elif case == "cap_all":
        tracker.setting_set(conn, "dispose.daily_cap", "5")
        other = new_issue(conn, "다른 발견처")
        _dispose_line(conn, other, 5)
    elif case == "cap_issue":
        _dispose_line(conn, iid, 4)
    elif case == "risk_tag":
        conn.execute("UPDATE issue SET tags=? WHERE id=?", ("foo, Delivery ", iid))
        conn.commit()
    elif case == "risk_word_body":
        f["body"] = "운영 서버 로그 정리"
    elif case == "risk_word_title":
        f["title"] = "고객 화면 문구"
    elif case == "risk_word_why":
        f["why"] = "drop table 이 남았다"
    elif case == "continue_m":
        kind, f["size"] = "이어서", "M"
    elif case in ("continue_queued", "continue_merged"):
        kind = "이어서"
        state = "waiting" if case == "continue_queued" else "merged"
        conn.execute("INSERT INTO merge_request(issue_id,branch,state,created,updated) VALUES(?,?,?,?,?)",
                     (iid, "b", state, tracker._now(), tracker._now()))
        conn.commit()
    got = disposition.check(conn, kind, iid, f, sid, agents=agents)
    assert got is not None and got[0] == key, got


def test_failed_merge_request_does_not_block_continue(conn, origin_bound):
    conn.execute("INSERT INTO merge_request(issue_id,branch,state,created,updated) VALUES(?,?,?,?,?)",
                 (origin_bound.iid, "b", "failed", tracker._now(), tracker._now()))
    conn.commit()
    assert disposition.check(conn, "이어서", origin_bound.iid, dict(F), origin_bound.sid,
                             agents=origin_bound.agents) is None


def test_inherit_bound_session_passes(conn):
    iid = new_issue(conn, "승계 발견처")
    tracker.attach_session(conn, iid, "dddd4444", {"sid": "", "name": "x"}, origin="inherit")
    assert disposition.check(conn, "기록만", iid, dict(F), "dddd4444",
                             agents={"dddd4444": {"state": "blocked", "pid": "1"}}) is None


def test_check_order_off_wins_over_everything(conn, origin_bound):
    tracker.setting_set(conn, "dispose.on", "0")
    assert disposition.check(conn, "이어서", 999999, {"title": "운영 DB", "size": "M"}, "",
                             agents=None)[0] == "꺼짐"


@pytest.mark.parametrize("text,hit", [
    ("DB 스키마", True), ("db 정리", True), ("운영db", True), ("IDB 정리", False), ("DBus 오류", False),
    ("PASSWORD 칸", True), ("Production 로그", True), ("릴리스 노트", True), ("로그 줄 오타", False),
    ("비밀값", True), ("토큰 만료", True), ("인증서", True), ("마이그레이션", True), ("공용 dev", True)])
def test_risk_words(text, hit):
    assert bool(disposition.RISK_WORDS_RE.search(text)) is hit


def test_risk_tags_are_lowercase():
    assert all(t == t.lower() for t in disposition.RISK_TAGS)
    assert {"delivery", "납품", "security", "보안", "db", "deploy", "배포", "release",
            "site-ledger"} == disposition.RISK_TAGS


def test_same_title_open_issue_refused_with_number(conn, origin_bound):
    first = tracker.create(conn, "로그 줄 오타", size="S")
    key, why = disposition.check(conn, "등록만", origin_bound.iid,
                                 {"title": "로그 줄 오타", "body": "", "why": "x", "size": "S"},
                                 origin_bound.sid, agents=origin_bound.agents)
    assert key == "같은 일" and f"#{first}" in why and "--covered" in why
    # 응답 글은 다시 부르라는 말로 끝난다 — 「결정으로 물어라」를 붙이면 `_DISPOSE_RULE` 의 「같은 일」 갈래와 어긋난다
    msg = disposition.refuse(conn, "등록만", origin_bound.iid, {"title": "로그 줄 오타"}, key, why)
    assert msg == f"거절(같은 일): {why}" and msg.endswith("로 다시 불러라")
    assert "결정으로 물어라" not in msg


def test_same_title_only_for_register(conn, origin_bound):
    tracker.create(conn, "로그 줄 오타", size="S")
    assert disposition.check(conn, "기록만", origin_bound.iid, dict(F), origin_bound.sid,
                             agents=origin_bound.agents) is None


def test_same_title_closed_issue_does_not_refuse(conn, origin_bound):
    first = tracker.create(conn, "로그 줄 오타", size="S")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (first,))
    conn.commit()
    assert disposition.check(conn, "등록만", origin_bound.iid, dict(F), origin_bound.sid,
                             agents=origin_bound.agents) is None


def test_cap_counts_only_dispose_source_head_lines(conn, origin_bound):
    tracker.add_log(conn, origin_bound.iid, "[위임 처분] 등록만 #1 「x」", src=("cli", "issue-log", ""))
    assert disposition.count_today(conn) == 0               # 흉내 낸 줄은 출처가 cli 라 안 센다
    tracker.add_log(conn, origin_bound.iid, "[위임 처분] 등록만 #1 「x」", src=("dispose", "등록만", ""))
    assert disposition.count_today(conn) == 1 and disposition.count_today(conn, origin_bound.iid) == 1


def test_cap_ignores_other_heads_and_days(conn, origin_bound):
    tracker.add_log(conn, origin_bound.iid, "[위임 등록] #1 에서 위임 처분으로 등록 — x",
                    src=("dispose", "등록만", ""))
    tracker.add_log(conn, origin_bound.iid, "[위임 처분] 등록만 #1 「x」", src=("dispose", "등록만", ""))
    other = new_issue(conn, "다른 이슈")
    tracker.add_log(conn, other, "[위임 처분] 기록만 「y」", src=("dispose", "기록만", ""))
    assert disposition.count_today(conn) == 2
    assert disposition.count_today(conn, origin_bound.iid) == 1
    assert disposition.count_today(conn, day="2000-01-01") == 0


def _counts(conn, iid):
    return (conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM issue_decision").fetchone()[0],
            tracker.get(conn, iid)["tags"])


def test_refuse_writes_one_line_and_changes_nothing_else(conn, origin_bound):
    f = {"title": "운영 로그 정리", "body": "", "why": "판 밖", "size": "S"}
    key, reason = disposition.check(conn, "등록만", origin_bound.iid, f, origin_bound.sid,
                                    agents=origin_bound.agents)
    assert key == "위험"
    before = _counts(conn, origin_bound.iid)
    logs_before = len(tracker.logs(conn, origin_bound.iid))
    msg = disposition.refuse(conn, "등록만", origin_bound.iid, f, key, reason)
    assert _counts(conn, origin_bound.iid) == before
    logs = tracker.logs(conn, origin_bound.iid)
    assert len(logs) == logs_before + 1
    assert logs[0]["text"] == f"[위임 거절] 등록만 「운영 로그 정리」 — 위험: {reason}"
    assert logs[0]["src_kind"] != "dispose"
    assert disposition.count_today(conn) == 0
    assert msg == f"거절(위험): {reason} — 결정으로 물어라"


def test_refuse_without_origin_writes_nothing(conn):
    n = conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0]
    msg = disposition.refuse(conn, "기록만", 999999, dict(F), "발견처", "없는 이슈")
    assert conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0] == n
    assert msg.startswith("거절(발견처): 없는 이슈")


def test_check_writes_nothing(conn, origin_bound):
    n = conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0]
    disposition.check(conn, "등록만", origin_bound.iid, {"title": "운영", "size": "S"}, origin_bound.sid,
                      agents=origin_bound.agents)
    disposition.check(conn, "등록만", origin_bound.iid, dict(F), origin_bound.sid, agents=origin_bound.agents)
    assert conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0] == n


def test_names_letter_for_letter():
    assert disposition.KINDS == ("이어서", "등록만", "기록만")
    assert disposition.HOLD_TAG == "위임대기"
    assert disposition.HEAD == "[위임 처분]"
    assert disposition.ORIGIN_HEAD == "[위임 등록]"
    assert disposition.REJECT_HEAD == "[위임 거절]"
    assert "dispose" in tracker.SRC_KINDS and tracker.SRC_LABEL["dispose"] == "위임 처분"
    assert "dispose" not in tracker.OWNER_GATE_OPEN


def test_dispose_src_survives_set_src():
    tracker.set_src("dispose", "등록만")
    try:
        assert tracker.src_kind_now() == "dispose"
    finally:
        tracker.clear_src()


def test_spec_defaults(conn):
    import defaults
    assert dict(defaults.GROUPS)["dispose"] == "위임 처분"
    assert defaults.get(conn, "dispose.on") is True
    assert defaults.get(conn, "dispose.daily_cap") == 15
    assert defaults.get(conn, "dispose.issue_cap") == 4
    assert [v for v, _ in defaults.spec("dispose.daily_cap").options] == [5, 10, 15, 20, 30]
    assert [v for v, _ in defaults.spec("dispose.issue_cap").options] == [2, 3, 4, 6, 8]


# ── 손 붙이기 입구의 inherit 거절 ─────────────────────────────────────────────

@pytest.fixture
def quiet_attach(monkeypatch):
    monkeypatch.setattr(issues.claude_run, "session_meta",
                        lambda bg, agents=None: {"sid": "", "name": "x", "started": "2026-11-19T08:00:00"})
    monkeypatch.setattr(issues.claude_run, "rename_session", lambda bg, no, jobs_dir=None: True)


def test_http_attach_refuses_inherit_origin(conn, quiet_attach):
    iid = new_issue(conn, "붙이기 입구")
    code, text = issues.handle_attach_api(iid, "eeee5555", "inherit", "")
    assert code == 400 and "inherit" in text and "#1963" in text
    assert tracker.sessions_for(conn, iid) == []
    for i, origin in enumerate(("attach", "commit")):
        code, text = issues.handle_attach_api(iid, f"ffff{i}{i}{i}{i}", origin, "")
        assert code == 200, text
    assert {r["origin"] for r in tracker.sessions_for(conn, iid)} == {"attach", "commit"}


def test_relay_inherit_still_attaches(conn, quiet_attach):
    a = new_issue(conn, "앞 세대 이슈")
    tracker.attach_session(conn, a, "aaaa9999", {"sid": "", "name": "x"}, origin="launch")
    n, why = issues.relay_inherit(conn, "aaaa9999", "bbbb9999")
    assert n == 1, why
    rows = [r for r in tracker.sessions_for(conn, a) if r["bg_id"] == "bbbb9999"]
    assert [r["origin"] for r in rows] == ["inherit"]
