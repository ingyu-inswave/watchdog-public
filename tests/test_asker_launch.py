"""이슈 출처 가르기 판 A(이슈 #20259 설계 4.2) — 손 발사는 사람 쪽으로, 손 옮기기 라우트, 사람 글 번호 지시."""
import pytest

import console
import issues
import tracker


@pytest.fixture(autouse=True)
def _clean_src():
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture
def fake_run(monkeypatch):
    calls = []
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda prompt, seq, *a, **kw: calls.append(prompt) or (f"lbl-{seq}", 0, "backgrounded · 0a1b2c34 · x"))
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    return calls


def _auto_issue(conn):
    iid = tracker.create(conn, "세션이 연", size="S")
    tracker.set_asker(conn, iid, "auto")
    return iid


def _hand_lines(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"] == tracker.ASKER_HAND_LINE]


def test_web_hand_launch_moves_to_me_once(conn, fake_run):
    iid = _auto_issue(conn)
    tracker.set_src("web", "POST /issues/1/session")
    code, _b, loc = issues.handle_session_launch(iid, {"token": ["t"], "pf_force": ["1"]})
    assert loc and len(fake_run) == 1
    assert tracker.get(conn, iid)["asker"] == "me" and len(_hand_lines(conn, iid)) == 1


def test_cli_launch_keeps_auto(conn, fake_run):
    iid = _auto_issue(conn)
    tracker.set_src("cli", "issue-launch", "abcd1234")
    issues.handle_session_launch(iid, {"pf_force": ["1"]})
    assert tracker.get(conn, iid)["asker"] == "auto" and _hand_lines(conn, iid) == []


def test_console_post_from_session_does_not_move(conn, fake_run, monkeypatch):
    iid = _auto_issue(conn)
    monkeypatch.setattr(issues.auth, "session_caller", lambda: True)
    tracker.set_src("web", "POST /issues/1/session")
    issues.handle_session_launch(iid, {"pf_force": ["1"]})
    assert tracker.get(conn, iid)["asker"] == "auto"


def test_answer_resume_in_web_request_keeps_auto(conn, fake_run):
    iid = _auto_issue(conn)
    tracker.set_src("web", "POST /decisions/1/answer")
    assert issues._auto_launch(conn, iid, {}, by="answer").startswith("launched")
    assert tracker.get(conn, iid)["asker"] == "auto" and _hand_lines(conn, iid) == []


def test_hand_launch_of_me_issue_writes_no_line(conn, fake_run):
    iid = tracker.create(conn, "사람 일", size="S")
    tracker.set_src("web", "POST /issues/1/session")
    issues.handle_session_launch(iid, {"pf_force": ["1"]})
    assert _hand_lines(conn, iid) == []


def test_route_is_wired():
    assert console.parse_issue_path("/issues/12/asker") == (12, "asker")
    assert console.ISSUE_FORM_ACTIONS["asker"] == "handle_asker" and callable(issues.handle_asker)


@pytest.mark.parametrize("to,want,line", [("auto", "auto", "[목록 갈래] 세션이 연 이슈로"), ("me", "me", "[목록 갈래] 내 목록으로")])
def test_route_moves_by_hand(conn, to, want, line):
    iid = _auto_issue(conn) if to == "me" else tracker.create(conn, "사람 일", size="S")
    tracker.set_src("web", f"POST /issues/{iid}/asker")
    code, _b, loc = issues.handle_asker(iid, {"to": [to]})
    assert code == 200 and loc and tracker.get(conn, iid)["asker"] == want
    assert [r["text"] for r in tracker.logs(conn, iid)].count(line) == 1


def test_route_refuses_cli(conn):
    iid = _auto_issue(conn)
    tracker.set_src("cli", "issue", "abcd1234")
    code, body, loc = issues.handle_asker(iid, {"to": ["me"]})
    assert (code, loc) == (403, "") and tracker.get(conn, iid)["asker"] == "auto"


def test_route_refuses_session_caller(conn, monkeypatch):
    iid = _auto_issue(conn)
    monkeypatch.setattr(issues.auth, "session_caller", lambda: True)
    tracker.set_src("web", "POST /issues/1/asker")
    assert issues.handle_asker(iid, {"to": ["me"]})[0] == 403 and tracker.get(conn, iid)["asker"] == "auto"


def test_route_bad_value_and_missing_issue(conn):
    tracker.set_src("web", "t")
    assert issues.handle_asker(_auto_issue(conn), {"to": ["남"]})[0] == 400
    assert issues.handle_asker(987654, {"to": ["me"]})[0] == 404


import tempsec  # noqa: E402


def test_issue_tail_carries_src_mid_block_before_budget():
    t = issues.followup_block(7, 70, False)
    assert t.count(issues._SRC_MID_BLOCK) == 1
    assert t.index("## 판 밖 발견\n") < t.index("## 사람 글 번호\n") < t.index("## 예산")


@pytest.mark.parametrize("kw", [dict(mode="probe"), dict(mode="design"), dict(perm_mode="plan"),
                                dict(mode="secretary"), dict(mode=issues.TEMP_SECRETARY_MODE),
                                dict(fragment_of=900)])
def test_non_work_tails_do_not_carry_it(kw):
    assert "## 사람 글 번호" not in issues.followup_block(7, 70, False, **kw)


def test_secretary_rules_carry_src_mid_once():
    assert tempsec._rules().count("--src-mid <대화 번호>") == 1
