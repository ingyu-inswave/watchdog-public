"""팀 모드에서 세션 토큰으로 폼 라우트를 치는 세션 CLI 여섯(이슈 #1159 Task 11 고침 회차 1).

`issue-log`·`issue-decided`·`issue-wait-decision`·`issue-new`·`issue-answer`·`issue-split` 은 폼 라우트를 친다 —
폼 검사(`auth.form_ok`)가 쿠키 세션의 CSRF 만 받으면 실행기가 띄운 세션의 CLI 는 팀 모드에서 403 이다. 세션 토큰은
헤더(`X-Watchdog-Token`)로 오고 브라우저가 저절로 싣지 않으니 CSRF 대상이 아니다(Ruling). 쿠키 세션은 지금처럼
제 CSRF 만, 실행기 토큰은 여전히 실행기 끝점 밖에서 막힌다.

진짜 콘솔(팀 모드)을 소켓에 띄우고 진짜 스크립트를 같은 프로세스에서 돌린다 — 자식 프로세스·바깥 연결은 막는다.
"""
import os
import runpy
import socket
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import people
import sesstoken
import tracker
from helpers import LiveConsole

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(WD, "bin")
SHARED = "team-forms-shared-token"
FORM_CT = "application/x-www-form-urlencoded"


@pytest.fixture
def team_console(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: SHARED)

    def _no_proc(*a, **kw):
        raise OSError("team forms: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"team forms: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    for k in ("CLAUDE_JOB_DIR", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WATCHDOG_OPS", lc.base)
    with lc:
        yield lc
    auth.clear()


def _session_token(iid):
    """실행기(주인 alice)가 띄운 세션의 토큰 — 시킨 사람은 alice, 멤버 권한."""
    c = tracker.connect()
    try:
        uid = people.add(c, "alice")
        eid, _ = people.executor_new(c, uid, "laptop")
        tok = sesstoken.issue(c, work_id=1, issue_id=iid, user_id=uid, executor_id=eid, now=auth._now())
        sesstoken.bind_id8(c, 1, "ab12cd34")
    finally:
        c.close()
    return tok


def _issue(title="세션 폼", **kw):
    c = tracker.connect()
    try:
        return tracker.create(c, title, size="M", **kw)
    finally:
        c.close()


def _run(monkeypatch, capsys, name, *argv):
    monkeypatch.setattr(sys, "argv", [name, *argv])
    monkeypatch.setattr(sys, "path", list(sys.path))
    code = None
    try:
        runpy.run_path(os.path.join(BIN, name), run_name="__main__")
    except SystemExit as e:
        code = e.code
    out, err = capsys.readouterr()
    return code, out, err


def _ok(code):
    return code in (None, 0)


def test_issue_log_with_session_token(team_console, monkeypatch, capsys):
    iid = _issue()
    monkeypatch.setenv("WATCHDOG_TOKEN", _session_token(iid))
    code, out, err = _run(monkeypatch, capsys, "issue-log", str(iid), "세션이 남긴 한 줄")
    assert _ok(code), (code, out, err)
    assert out == f"logged #{iid} — {team_console.base}/issues/{iid}\n"
    c = tracker.connect()
    try:
        texts = [r["text"] for r in tracker.logs(c, iid)]
    finally:
        c.close()
    assert "세션이 남긴 한 줄" in texts


def test_issue_decided_with_session_token(team_console, monkeypatch, capsys):
    iid = _issue()
    monkeypatch.setenv("WATCHDOG_TOKEN", _session_token(iid))
    code, out, err = _run(monkeypatch, capsys, "issue-decided", str(iid), "갈림길", "--chose", "고른 길")
    assert _ok(code), (code, out, err)
    assert out.startswith(f"기록했다 #{iid} — 갈림길 → 고른 길")


def test_issue_wait_decision_with_session_token(team_console, monkeypatch, capsys):
    iid = _issue()
    c = tracker.connect()
    try:
        tracker.add_decision(c, iid, title="물을 것", body="b", options=["가", "나"])
    finally:
        c.close()
    monkeypatch.setenv("WATCHDOG_TOKEN", _session_token(iid))
    code, out, err = _run(monkeypatch, capsys, "issue-wait-decision", str(iid))
    assert _ok(code), (code, out, err)
    assert out.startswith(f"표식을 달았다 #{iid}")


def test_issue_new_with_session_token(team_console, monkeypatch, capsys):
    parent = _issue("부모")
    monkeypatch.setenv("WATCHDOG_TOKEN", _session_token(parent))
    code, out, err = _run(monkeypatch, capsys, "issue-new", "세션이 연 이슈", "--size", "S")
    assert _ok(code), (code, out, err)
    first = out.splitlines()[0]
    assert first.startswith("#") and f" {team_console.base}/issues/" in first
    new = int(first.split()[0][1:])
    c = tracker.connect()
    try:
        assert tracker.get(c, new)["title"] == "세션이 연 이슈"
    finally:
        c.close()


def test_issue_answer_with_session_token(team_console, monkeypatch, capsys):
    iid = _issue()
    c = tracker.connect()
    try:
        did = tracker.add_decision(c, iid, title="고를 것", body="b", options=["가", "나"])
        seq = tracker.get_decision(c, did)["seq"]
    finally:
        c.close()
    monkeypatch.setenv("WATCHDOG_TOKEN", _session_token(iid))
    code, out, err = _run(monkeypatch, capsys, "issue-answer", f"{iid}.{seq}", "2",
                          "--via-session", "사용자가 나라고 했다")
    assert _ok(code), (code, out, err)
    assert out == f"answered {iid}.{seq} — {team_console.base}/decisions?d={did}\n"
    c = tracker.connect()
    try:
        assert tracker.get_decision(c, did)["state"] == "answered"
    finally:
        c.close()


def test_issue_split_with_session_token(team_console, monkeypatch, capsys):
    """세션 토큰의 `issue-split` 은 폼 검사를 지나 분할 처리에 닿고, 새 분할 거절(이슈 #1779 D10)을 받는다 — 안내
    명령의 경로는 그 세션을 띄운 실행기가 알린 `wd_bin`(`cli_bin_for`)이다. 403 이 아니라 거절 글이어야 폼 길이
    열렸다는 증거다."""
    iid = _issue("나눌 설계", body="계획")
    monkeypatch.setenv("WATCHDOG_TOKEN", _session_token(iid))
    c = tracker.connect()
    try:
        c.execute("UPDATE executor SET hello=?", ('{"wd_bin": "/opt/alice-wd/bin"}',))
        c.commit()
    finally:
        c.close()
    code, out, err = _run(monkeypatch, capsys, "issue-split", str(iid))
    assert not _ok(code), (code, out, err)
    msg = str(code)
    assert "새 분할은 만들지 않는다(#1779)" in msg and "토큰 불일치" not in msg
    assert f"/opt/alice-wd/bin/issue-milestone {iid} --file <장부.md>" in msg


# ── 열지 않는 것 — 쿠키 세션은 제 CSRF 만, 실행기 토큰은 실행기 끝점만 ─────────────────────────────

def test_cookie_without_csrf_still_403_on_form_route(team_console):
    iid = _issue()
    c = tracker.connect()
    try:
        uid = people.add(c, "mia")
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    hdr = {"Cookie": f"{auth.COOKIE}={cookie}", "Content-Type": FORM_CT}
    body = urllib.parse.urlencode({"text": "쿠키만"}).encode()
    status, _h, text = team_console.request("POST", f"/issues/{iid}/log", hdr, body)
    assert status == 403 and "토큰 불일치" in text
    # 쿠키 세션이 헤더에 남의 글을 실어도 CSRF 를 비켜 가지 못한다
    status, _h, _t = team_console.request("POST", f"/issues/{iid}/log",
                                          {**hdr, "X-Watchdog-Token": "wdt_not-a-session"}, body)
    assert status == 403
    body = urllib.parse.urlencode({"text": "제 CSRF", "token": csrf}).encode()
    status, _h, _t = team_console.request("POST", f"/issues/{iid}/log", hdr, body)
    assert status not in (401, 403)


def test_executor_token_still_refused_on_form_route(team_console, monkeypatch, capsys):
    iid = _issue()
    c = tracker.connect()
    try:
        uid = people.add(c, "ada", role="admin")
        _eid, etok = people.executor_new(c, uid, "box")
    finally:
        c.close()
    body = urllib.parse.urlencode({"text": "실행기", "token": etok}).encode()
    status, _h, _t = team_console.request(
        "POST", f"/issues/{iid}/log", {"X-Watchdog-Token": etok, "Content-Type": FORM_CT}, body)
    assert status == 401
    monkeypatch.setenv("WATCHDOG_TOKEN", etok)
    code, _out, err = _run(monkeypatch, capsys, "issue-log", str(iid), "실행기")
    assert not _ok(code) and "401" in str(code)
