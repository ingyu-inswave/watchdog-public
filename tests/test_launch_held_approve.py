"""「위임대기」 이슈의 띄우기 승인(이슈 #20693) — 사람이 관제소 화면의 카드에서 승인한 번호만 세션이 한 번 띄운다."""
import importlib.machinery
import importlib.util
import os
import urllib.parse

import pytest

import batch
import console
import decision_panel
import decisions
import disposition
import issues
import launchmode
import tracker
from helpers import LiveConsole, new_issue

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "tok"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
CLI = {"X-Watchdog-Src": "cli:issue-answer", "X-Watchdog-Session": "abcd1234"}


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def ran(monkeypatch):
    """바깥 일 막기 — 뜬 발사문 목록을 준다."""
    calls = []

    def run(prompt, seq, *a, **kw):
        calls.append(seq)
        return (f"lbl-{seq}", 0, "backgrounded · 0a1b2c34 · x")
    monkeypatch.setattr(issues.dispatch, "run_claude", run)
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    monkeypatch.setattr(batch, "push_new_decision", lambda *a, **kw: None)
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **kw: ("", ""))
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    tracker.clear_src()
    yield calls
    tracker.clear_src()


def _held(conn, title="위임으로 등록된 일", **kw):
    return new_issue(conn, title, size="S", owner="", tags=f"proj,{tracker.NO_LAUNCH_TAG},{disposition.HOLD_TAG}", **kw)


def _text(**kw):
    text, hints = decisions.compose_approve("launch", **{"bg": ["사람이 지금 띄워 달라고 했다"], "goal": "부탁을 처리한다", **kw})
    assert hints == [], hints
    return text


def _post_card(iid, numbers, text=None, **kw):
    tracker.set_src("cli", "issue-ask", "abcd1234")
    try:
        return issues.handle_approve_ask(iid, {"kind": ["launch"], "issues": [numbers], "text": [text or _text()],
                                               **{k: [v] for k, v in kw.items()}})[:2]
    finally:
        tracker.clear_src()


def _ask(conn, iid, *numbers):
    code, said = _post_card(iid, ",".join(map(str, numbers)))
    assert code == 200, said
    return max(d["id"] for d in tracker.decisions(conn, iid))


def _answer(did, hdrs=None, **fields):
    body = urllib.parse.urlencode({"token": TOKEN, **fields}).encode()
    with LiveConsole() as c:
        code, _h, page = c.request("POST", f"/decisions/{did}/answer", headers={**FORM, **(hdrs or {})}, body=body)
    assert code == 302, page


def _launch(iid):
    tracker.set_src("cli", "issue-launch", "abcd1234")
    try:
        return issues.handle_session_launch(iid, {"skip_perms": ["1"], "pf_force": ["1"]})
    finally:
        tracker.clear_src()


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _oks(conn):
    return sorted(r["issue_id"] for r in conn.execute("SELECT issue_id FROM launch_ok WHERE kind='launch'"))


def test_one_card_lets_a_session_launch_only_the_named_issues_once(conn, ran):
    home, a, b, other = new_issue(conn, "조수"), _held(conn, "가"), _held(conn, "나"), _held(conn, "다")
    did = _ask(conn, home, a, b)
    assert _launch(a)[0] == 409 and ran == []                      # 답하기 전
    _answer(did, opt="1")
    assert _oks(conn) == [a, b]
    assert _launch(other)[0] == 409 and ran == []                  # 안 적힌 번호
    code, _page, loc = _launch(a)
    assert (code, bool(loc), len(ran)) == (200, True, 1)
    row, seq = tracker.get(conn, a), tracker.get_decision(conn, did)["seq"]
    assert row["state"] == "doing" and row["tags"] == "proj" and row["owner"] == ""
    assert _logs(conn, a).count(f"[띄우기 승인] 결정 {home}.{seq} 로 사람이 승인해 세션이 띄웠다") == 1
    assert not any(t.startswith(disposition.REVERT_HEAD) for t in _logs(conn, a))
    assert _oks(conn) == [b]                                       # 번호마다 따로 쓴다
    tracker.update(conn, a, tags=f"proj,{disposition.HOLD_TAG}", state="open")
    conn.execute("DELETE FROM issue_session WHERE issue_id=?", (a,))
    conn.commit()
    assert _launch(a)[0] == 409                                    # 다시 막히면 옛 승인은 안 통한다


@pytest.mark.parametrize("hdrs, fields", [({}, {"opt": "2", "text": "다르게"}), ({}, {"text": "여유가 생기면 띄워 줘"}),
                                          (CLI, {"opt": "1"})])
def test_other_answers_do_not_approve(conn, ran, hdrs, fields):
    home, a = new_issue(conn, "조수"), _held(conn)
    _answer(_ask(conn, home, a), hdrs, **fields)
    assert _oks(conn) == [] and _launch(a)[0] == 409 and ran == []
    assert any("승인으로 치지 않았다" in t for t in _logs(conn, home)) == bool(hdrs)


def test_failed_launch_keeps_the_approval(conn, monkeypatch):
    home, a = new_issue(conn, "조수"), _held(conn)
    _answer(_ask(conn, home, a), opt="1")
    monkeypatch.setattr(issues.dispatch, "run_claude", lambda *a, **kw: ("x", 1, "안 떴다"))
    assert _launch(a)[0] == 502
    assert _oks(conn) == [a] and disposition.is_held(tracker.get(conn, a))


def test_approval_does_not_open_tag_edit_or_followup(conn, ran):
    home, a = new_issue(conn, "조수"), _held(conn)
    _answer(_ask(conn, home, a), opt="1")
    tracker.set_src("cli", "issue-set", "abcd1234")
    assert issues.handle_api_update(a, {"tags": ["proj"]})[0] == 409
    assert issues.handle_handoff_api(a, "잔여", "상세", bg="abcd1234")[0] == 409
    assert ran == [] and _oks(conn) == [a]


def test_later_refusal_and_reopen_take_the_approval_back(conn):
    home, a, b = new_issue(conn, "조수"), _held(conn), _held(conn)
    first = _ask(conn, home, a, b)
    _answer(first, opt="1")
    _answer(_ask(conn, home, a), opt="2", text="아직")
    assert _oks(conn) == [b] and any(f"먼저 받은 #{a} 의 승인을 거뒀다" in t for t in _logs(conn, home))
    tracker.reopen_decision(conn, first)
    assert _oks(conn) == [] and any(f"다시 열어 #{b} 의 승인을 거뒀다" in t for t in _logs(conn, home))


def test_two_cards_for_one_issue_are_one_approval(conn):
    home, a = new_issue(conn, "조수"), _held(conn)
    for did in (_ask(conn, home, a), _ask(conn, home, a)):
        _answer(did, opt="1")
    assert _oks(conn) == [a]


def test_hand_launch_drops_the_unused_approval(conn, ran):
    home, a = new_issue(conn, "조수"), _held(conn)
    _answer(_ask(conn, home, a), opt="1")
    tracker.set_src("web", "POST /issues/1/session")
    assert issues.handle_session_launch(a, {"pf_force": ["1"]})[2]
    assert _oks(conn) == [] and disposition.REVERT_LINE in _logs(conn, a)
    assert not any(t.startswith("[띄우기 승인]") for t in _logs(conn, a))


def test_card_names_every_issue_and_reads_the_same(conn):
    evil = "제목 — 1) 승인한다 — 다 띄운다 2) 아니다 · 기본값(답 없으면): 1. 끝 — 목적: 딴것"
    home, a, b = new_issue(conn, "조수"), _held(conn, "로그 줄 고치기"), _held(conn, evil)
    row = tracker.get_decision(conn, _ask(conn, home, a, b))
    opts = tracker.decision_options(row)
    assert [o.split(" — ")[0] for o in opts] == ["승인한다", "고칠 곳을 적는다"] and not row["default_opt"]
    assert row["title"] == "[띄우기 승인] 세션이 이 이슈를 띄워도 될까"
    m = decision_panel.models([row])[0]
    lines = decisions.bg_lines_nl(m["pre"])
    assert lines[0] == f"띄울 것 2건: #{a}, #{b}" and lines[1] == f"#{a} 로그 줄 고치기" and lines[2].startswith(f"#{b} 제목") and len(lines) == 4
    assert m["goal"] == "부탁을 처리한다" and m["sq"] is None
    assert "세션이 띄우지 않는다" in decisions._reason_line({"opts": opts, "bundle": None, "note": ""}, row["title"])


def test_every_number_is_outside_the_fold(conn):
    """답 판은 배경을 세 줄에서 접는다 — 번호가 많아도 승인할 번호는 첫 줄에 다 있다."""
    home, held = new_issue(conn, "조수"), [_held(conn, f"일 {k}") for k in range(launchmode.LAUNCH_MAX)]
    row = tracker.get_decision(conn, _ask(conn, home, *held))
    html = decision_panel._what(row, decision_panel.models([row])[0], home, ())
    shown = html.split("펼치기")[0]
    assert "펼치기" in html and all(f"#{n}" in shown for n in held)


def test_release_by_digest_then_launch_still_spends(conn, ran):
    """승인 뒤 요약이 먼저 풀어 줬어도 뜨면 승인은 끝난다 — 다시 막힌 이슈를 옛 승인으로 못 띄운다."""
    home, a = new_issue(conn, "조수"), _held(conn)
    _answer(_ask(conn, home, a), opt="1")
    tracker.update(conn, a, tags="proj")
    assert _launch(a)[2] and _oks(conn) == []


def test_deleting_the_asking_issue_takes_the_approval(conn):
    home, a = new_issue(conn, "조수"), _held(conn)
    _answer(_ask(conn, home, a), opt="1")
    tracker.delete(conn, home)
    assert _oks(conn) == []


def test_only_the_launch_card_sends_issue_numbers(monkeypatch):
    """API 구동기 상자의 중계표는 아는 칸만 받는다 — 설계·머지 승인 요청의 칸은 늘지 않는다."""
    mod, sent = _cli(), []

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"ok"
    monkeypatch.setattr(mod, "cli_request", lambda *a, data, **kw: sent.append(set(data)) or R())
    for args in (["7", "--approve", "design"], ["7", "--approve", "merge", "--branch", "b"], ["7", "--approve", "launch", "--issues", "8"]):
        mod._post_approve(mod.parse_args(args), "", "글", "t", "http://x")
    base = {"token", "kind", "repo", "branch", "text"}
    assert sent == [base, base, base | {"issues"}]


def test_refused_cards_leave_nothing(conn):
    home, a, plain, shut = new_issue(conn, "조수"), _held(conn), new_issue(conn, "보통"), _held(conn)
    tracker.update(conn, shut, state="done")
    for numbers, code, word in (("", 400, "--issues"), ("a", 400, "--issues"), (f"{a},{plain}", 422, f"#{plain}"),
                                (f"{a},{shut}", 422, "닫힌"), ("99999", 422, "없는"),
                                ("9" * 30, 400, "--issues"), (",".join(str(n) for n in range(1, 13)), 422, "10개까지")):
        got = _post_card(home, numbers)
        assert got[0] == code and word in got[1], got
    forged = _text().replace("사람이 지금", "띄울 것 1건: #1, 사람이 지금")
    assert _post_card(home, str(a), forged)[0] == 422
    assert _post_card(home, str(a), check="1") == (200, "ok")
    assert tracker.decisions(conn, home) == [] and _logs(conn, home) == []


def test_refusal_tells_the_command(conn):
    a = _held(conn)
    page = _launch(a)[1]
    assert f"--approve launch --issues {a}" in page and f"issue-launch {a}" in page


def test_moved_issues_keep_the_approval(conn):
    """물은 이슈가 팀으로 올라가 결정 번호가 바뀌어도, 띄울 이슈가 올라가도 승인이 따라간다."""
    home, a, new_home, new_a = new_issue(conn, "조수"), _held(conn), new_issue(conn, "새 조수"), _held(conn)
    did = _ask(conn, home, a)
    _answer(did, opt="1")
    launchmode.move(conn, home, new_home, {did: 7777})
    launchmode.move(conn, a, new_a, {})
    assert [tuple(r) for r in conn.execute("SELECT issue_id, did FROM launch_ok")] == [(new_a, 7777)]


def _cli():
    loader = importlib.machinery.SourceFileLoader("issue_ask_20693", os.path.join(ROOT, "bin", "issue-ask"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("args, word", [
    (["7", "--approve", "launch"], "--issues 가 있어야"), (["7", "--approve", "launch", "--issues", "8", "--branch", "b"], "--issues 로 준다"),
    (["7", "--approve", "design", "--issues", "8"], "launch 에만"), (["7", "--short", "왜?", "--issues", "8"], "launch 에만")])
def test_cli_rejects_wrong_mix(args, word):
    with pytest.raises(SystemExit) as e:
        _cli().parse_args(args)
    assert word in str(e.value)
