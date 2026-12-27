"""옮겨 간 세션이 보낸 쓰기를 콘솔이 거절한다(이슈 #20676 판 7) — 끊긴 PC 의 세션이 직접 주소로 콘솔에 닿는 길이다."""
import http.server
import json
import os
import sqlite3
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

import auth
import console
import movedrow
import pcmove
import sessguard
import tracker
from test_pcleave import A, B, conn, far_row, local, new, ready, site, two, wd  # noqa: F401 — 픽스처
from test_pcmove_mark import NOW, cut, lost  # noqa: F401 — 픽스처

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
C = "c" * 8 + A[8:]


@pytest.fixture
def web(monkeypatch):
    """진짜 `do_POST` 를 여는 서버."""
    monkeypatch.setattr(auth, "_token_source", lambda: "tok")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), console.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"

    def ask(path, bg=None, method="POST", body=b"token=tok&text=x", **headers):
        h = {"X-Watchdog-Token": "tok", "Content-Type": "application/x-www-form-urlencoded", **headers}
        if bg is not None:
            h |= {"X-Watchdog-Src": "cli:issue-log", "X-Watchdog-Session": bg}
        req = urllib.request.Request(base + path, data=body if method == "POST" else None, method=method, headers=h)
        try:
            with urllib.request.build_opener(_Stay).open(req, timeout=20) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()
    ask.base = base
    yield ask
    srv.shutdown()
    srv.server_close()


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def logs(conn, iid):
    return [x["text"] for x in tracker.logs(conn, iid)]


def test_옮겨_간_세션의_쓰기는_어디든_거절되고_나머지는_된다(conn, lost, web):  # noqa: F811
    other = new(conn, C, pc="w1")
    assert web(f"/issues/{lost}/log", A[:8])[0] == 302, "끊겼을 뿐 안 옮긴 세션이다"
    pcmove.mark(conn, lost, "w1", "w2", NOW, target="box")
    tracker.add_session(conn, lost, "t2", claude_sid=B, bg_id=B[:8], pc="w2")
    was = logs(conn, lost)
    for path in (f"/issues/{lost}/log", f"/issues/{other}/log", "/issues/new", "/api/merge/request", "/api/tooltoken/list", "/없는-길"):
        code, said = web(urllib.request.quote(path), A[:8])
        assert code == 409 and f"#{lost}" in said and "w2" in said and "멈춰라" in said, path
    assert json.loads(web("/api/merge/request", A[:8])[1])["error"].startswith("이 세션의 이슈")
    assert logs(conn, lost) == was and not logs(conn, other)
    assert web(f"/issues/{lost}", A[:8], method="GET")[0] == 200, "읽기는 된다"
    for bg in (C[:8], B[:8], None):
        assert web(f"/issues/{lost}/log", bg)[0] == 302, bg


def test_큰_본문을_보낸_세션도_까닭을_읽는다(conn, lost, web):  # noqa: F811
    pcmove.mark(conn, lost, "w1", "", NOW)
    code, said = web(f"/issues/{lost}/log", A[:8], body=b"text=" + b"x" * 700_000)
    assert code == 409 and "관제소 PC" in said


def test_못_읽으면_적지_않는다(conn, lost, web, monkeypatch):  # noqa: F811
    def broken(bg):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(movedrow, "gave", broken)
    assert web(f"/issues/{lost}/log", C[:8])[0] == 503 and not logs(conn, lost)
    assert web(f"/issues/{lost}/log")[0] == 302, "머리가 없는 화면의 쓰기는 안 묻는다"


def test_다른_PC_가_없으면_DB_를_안_연다(monkeypatch):
    monkeypatch.setattr(sessguard, "has_far", lambda: False)
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("열었다"))
    assert movedrow.refusal(A[:8]) == ""


def test_명령은_그_글을_그대로_보인다(conn, lost, web, tmp_path):  # noqa: F811
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    env = {**os.environ, "WATCHDOG_HOME": str(tmp_path / "cli"), "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_TOKEN": "tok", "WATCHDOG_OPS": web.base,
           "CLAUDE_CODE_SESSION_ID": A}
    p = subprocess.run([sys.executable, os.path.join(HERE, "bin", "issue-log"), str(lost), "하던 일"], env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode and movedrow.refusal(A[:8]) in p.stderr
    assert not logs(conn, lost)
