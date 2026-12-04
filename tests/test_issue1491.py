"""이슈 #1491 — 세션이 `bin/console post` 로 사람 완료 길을 불러 닫기 게이트를 건너뛰지 못한다.

사람 완료 길 다섯(상태 폼 `/state`·사이드바 `/set`·편집 폼 `/issues/<N>`·후속 등록의 원 이슈 완료
`/followup close_parent=1`·판정 칸 「안 함」 `/verdict verdict=drop`)은 사람이 리포트 없이 닫을 수 있어야 해서
닫기 게이트(리포트 0건·미응답 결정·종료 유형·판 밖 등록 물음) 밖이다. `bin/console` 은 화면 폼과 같은
요청을 보내므로, 세션이 그 길을 부르면 게이트를 통째로 건너뛰었다(#1488 은 API 부분 갱신만 막았다).

세션 판별은 둘이다 — 개인 모드는 `bin/console` 이 Claude Code 안에서 돌 때 붙이는 호출자 표식
(`X-Watchdog-Caller: session`), 팀 모드는 세션 토큰(`via=session`). 사람 요청(표식 없음·쿠키)은 종전대로 닫힌다.

그물의 중심은 진짜 소켓에 띄운 콘솔에 진짜 `bin/console` 을 쏘는 시험이다 — 핸들러만 부르면 CLI 가 표식을
빠뜨리거나 진입 게이트가 표식을 안 심어도 초록이다.
"""
import importlib.machinery
import importlib.util
import io
import os
from contextlib import redirect_stderr, redirect_stdout

import pytest

import auth
import config
import console
import issues
import tracker
from helpers import LiveConsole

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSION_ENV = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID")


def _load_cli():
    path = os.path.join(ROOT, "bin", "console")
    spec = importlib.util.spec_from_loader(
        "console_cli_1491", importlib.machinery.SourceFileLoader("console_cli_1491", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cli = _load_cli()


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    with LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        yield c


def _as_session(monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")


def _as_person(monkeypatch):
    for k in SESSION_ENV:
        monkeypatch.delenv(k, raising=False)


def _cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["console", "post"] + argv)
    return code, out.getvalue(), err.getvalue()


def _open_issue(conn, title="게이트 우회 재현"):
    iid = tracker.create(conn, title, size="S")
    text = "[결정 필요] 시험 결정 — 1) 가 2) 나 · 기본값(답 없으면): 1"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, text), text)
    conn.commit()
    return iid


def _state(conn, iid):
    return tracker.get(conn, iid)["state"]


def _update_form(conn, iid):
    row = tracker.get(conn, iid)
    return [f"title={row['title']}", "state=done", "prio=normal", "kind=normal"]


ROUTES = {
    "state": lambda conn, iid: [f"/issues/{iid}/state", "state=done"],
    "set": lambda conn, iid: [f"/issues/{iid}/set", "set=state", "state=done"],
    "update": lambda conn, iid: [f"/issues/{iid}"] + _update_form(conn, iid),
    "followup": lambda conn, iid: [f"/issues/{iid}/followup", "title=잔여", "close_parent=1"],
    "verdict": lambda conn, iid: [f"/issues/{iid}/verdict", "verdict=drop"],
}


# ── 세션 호출은 다섯 길 모두 거절 ────────────────────────────────────────────

@pytest.mark.parametrize("route", sorted(ROUTES))
def test_session_cannot_close_through_human_route(live, conn, monkeypatch, route):
    """재현 그대로 — 리포트 0건·미응답 결정 1건 이슈. 고치기 전엔 302 로 done 이 됐다."""
    _as_session(monkeypatch)
    iid = _open_issue(conn)
    before = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    code, out, err = _cli(ROUTES[route](conn, iid))
    assert code == 1, (out, err)
    assert "실패 409" in err
    assert f"issue-close {iid}" in err and "--end" in err
    row = tracker.get(conn, iid)
    assert row["state"] == "open"
    assert row["end_kind"] == ""
    # 후속 길은 후속도 안 만든다 — 「후속은 됐고 닫기는 안 됐다」가 되면 안 된다.
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == before


def test_session_marker_from_session_id_alone(live, conn, monkeypatch):
    """`CLAUDECODE` 가 없어도 `CLAUDE_CODE_SESSION_ID` 만으로 세션이다."""
    _as_person(monkeypatch)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "00000000-0000-0000-0000-000000001491")
    iid = _open_issue(conn)
    code, _, err = _cli([f"/issues/{iid}/state", "state=done"])
    assert code == 1 and "실패 409" in err
    assert _state(conn, iid) == "open"


# ── 변이 방향: 사람 길·닫기 아닌 동작·멱등은 그대로 ────────────────────────────

def test_person_console_still_closes_without_report(live, conn, monkeypatch):
    """사람은 리포트 없이 닫을 수 있다는 계약 — 표식 없는 같은 요청은 302 로 done."""
    _as_person(monkeypatch)
    iid = _open_issue(conn)
    code, out, err = _cli([f"/issues/{iid}/state", "state=done", "confirm_register=1"])
    assert code == 0, (out, err)
    assert out.startswith("302")
    assert _state(conn, iid) == "done"


def test_person_browser_form_still_closes(live, conn):
    """화면 폼(표식 헤더 없는 POST) — 사람 완료 길은 막히지 않는다."""
    iid = _open_issue(conn)
    status, _, _ = live.post(f"/issues/{iid}/state", {"state": "done"}, token="tok")
    assert status == 302
    assert _state(conn, iid) == "done"


def test_session_non_close_state_change_passes(live, conn, monkeypatch):
    """막는 것은 완료 전이 하나 — 세션의 다른 상태 변경은 그대로 닿는다."""
    _as_session(monkeypatch)
    iid = _open_issue(conn)
    code, out, err = _cli([f"/issues/{iid}/state", "state=hold"])
    assert code == 0, (out, err)
    assert _state(conn, iid) == "hold"


def test_session_repost_on_done_issue_is_not_refused(live, conn, monkeypatch):
    """이미 done 인 이슈에 같은 값 — 닫기가 아니라 멱등이다(#1488 과 같은 경계)."""
    iid = _open_issue(conn)
    tracker.update(conn, iid, state="done")
    _as_session(monkeypatch)
    code, out, err = _cli([f"/issues/{iid}/state", "state=done"])
    assert code == 0, (out, err)
    assert _state(conn, iid) == "done"


def test_session_followup_without_close_parent_passes(live, conn, monkeypatch):
    """후속 등록 자체는 막지 않는다 — 원 이슈를 닫는 칸만 거절한다."""
    _as_session(monkeypatch)
    iid = _open_issue(conn)
    code, out, err = _cli([f"/issues/{iid}/followup", "title=잔여"])
    assert code == 0, (out, err)
    assert _state(conn, iid) == "open"
    assert conn.execute("SELECT COUNT(*) FROM issue WHERE parent_id=?", (iid,)).fetchone()[0] == 1


# ── CLI 가 표식을 붙이는 조건 ────────────────────────────────────────────────

def test_cli_marks_only_inside_session():
    _, inside, _ = cli.build_request("http://h", "/x", [], "t", env={"CLAUDECODE": "1"})
    _, outside, _ = cli.build_request("http://h", "/x", [], "t", env={})
    assert inside.get(auth.CALLER_HEADER) == auth.CALLER_SESSION
    assert auth.CALLER_HEADER not in outside


def test_cli_dry_run_shows_marker(monkeypatch, capsys):
    _as_session(monkeypatch)
    monkeypatch.setenv("WATCHDOG_TOKEN", "t")
    assert cli.main(["console", "post", "/issues/1/state", "state=done", "--dry-run"]) == 0
    assert f"{auth.CALLER_HEADER}: {auth.CALLER_SESSION}" in capsys.readouterr().out


# ── 서버 판별: 개인 모드 표식 · 팀 모드 세션 토큰 ──────────────────────────────

def test_bind_request_reads_marker_and_clear_drops_it():
    auth.bind_request({auth.CALLER_HEADER: "Session"})
    try:
        assert auth.session_caller()
    finally:
        auth.clear()
    assert not auth.session_caller()
    auth.bind_request({})
    try:
        assert not auth.session_caller()
    finally:
        auth.clear()


def test_team_session_token_refused_without_marker(conn, monkeypatch):
    """팀 모드 세션 토큰은 표식 없이도 세션이다 — 암호로 갈린다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    iid = _open_issue(conn)
    auth.bind(auth.Principal(1, "member", "session", issue_id=iid))
    try:
        code, _, _ = issues.handle_state(iid, {"state": ["done"]})
    finally:
        auth.clear()
    assert code == 409
    assert _state(conn, iid) == "open"


def test_team_cookie_person_still_closes(conn, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    iid = _open_issue(conn)
    auth.bind(auth.Principal(1, "admin", "cookie", csrf="c"))
    try:
        code, _, _ = issues.handle_state(iid, {"state": ["done"], "confirm_register": ["1"]})
    finally:
        auth.clear()
    assert code == 200
    assert _state(conn, iid) == "done"
