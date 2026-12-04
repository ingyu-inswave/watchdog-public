"""이슈 #1779 D10 — `bin/issue-split`: 새 분할은 만들지 않는다.

예전(이슈 #1016)에는 구획 쓰기와 분할 실행을 차례로 쳐 판마다 새 이슈를 만들었다. 이제 서버 분할 처리가 어느 이슈든
거절하고, 이 CLI 는 분할 실행 요청 하나만 보내 그 거절 화면 글을 찍고 1 로 끝난다. 구획 쓰기·머지 큐 조회는 안
한다 — 거절될 명령이 판 장부를 대신 써 두면 안 된다."""
import email.message
import http.server
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import issues

CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue-split")
WHY = ("새 분할은 만들지 않는다(#1779) — 판은 같은 이슈의 판 장부로 잇는다. "
       "장부 등록: /x/bin/issue-milestone 7 --file <장부.md> · 판 상태: /x/bin/issue-pan 7 <판> <상태>")


def _load_cli():
    loader = importlib.machinery.SourceFileLoader("issue_split_cli", CLI)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _refusal_page():
    """서버가 내는 그 거절 화면(`issues._split_error`) — CLI 가 찾는 글자를 서버 쪽에서 짓는다."""
    _code, page = issues._split_error(7, WHY)
    return page


def _fake_resp(text):
    class _R:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return text.encode("utf-8")
    return _R()


@pytest.fixture
def cli():
    return _load_cli()


def _fake_console(monkeypatch, answer):
    """가짜 관제소 — 보낸 요청을 모으고 `answer(req)` 로 답한다(예외를 던지면 그것이 답이다)."""
    seen = []

    class _Opener:
        def open(self, req, timeout=None):
            seen.append(req)
            return answer(req)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: _Opener())
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    return seen


@pytest.mark.parametrize("argv", [["7"], ["7", "--file", "/nonexistent/pans.md", "--plan", "p.md"],
                                  ["7", "--file", "/nonexistent/pans.md", "--dry-run"]],
                         ids=["bare", "old-args", "old-dry-run"])
def test_cli_split_sends_only_the_split_request_and_prints_refusal(cli, monkeypatch, argv):
    """옛 인자를 줘도 usage 가 아니라 거절 글이다. 보내는 것은 분할 실행 요청 하나 — 구획 쓰기·머지 큐 조회 없음."""
    seen = _fake_console(monkeypatch, lambda req: _fake_resp(_refusal_page()))
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-split", *argv])
    msg = str(e.value.code)
    assert msg.startswith("분할을 실행할 수 없다") and WHY in msg
    req, = seen
    assert req.full_url == "http://ops.example/issues/7/split" and req.get_method() == "POST"
    assert dict(urllib.parse.parse_qsl(req.data.decode())) == {"token": "tok", "confirm": "1"}
    assert req.get_header("X-watchdog-token") == "tok"
    assert req.get_header("X-watchdog-src") == "cli:issue-split"


def test_cli_split_302_is_failure_not_success(cli, monkeypatch):
    """거절하는 관제소는 302 를 안 낸다 — 302 는 옛 관제소가 분할을 실행했을 수 있다는 뜻이라 실패로 알린다."""
    def answer(req):
        h = email.message.Message()
        h["Location"] = "/issues/7"
        raise urllib.error.HTTPError(req.full_url, 302, "Found", h, None)
    _fake_console(monkeypatch, answer)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-split", "7"])
    msg = str(e.value.code)
    assert "302" in msg and "/issues/7" in msg and "확인해라" in msg


def test_cli_split_http_error_and_unknown_page(cli, monkeypatch):
    def not_found(req):
        raise urllib.error.HTTPError(req.full_url, 404, "x", {}, None)
    _fake_console(monkeypatch, not_found)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-split", "7"])
    assert str(e.value.code).startswith("분할 요청이 실패했다 404")
    _fake_console(monkeypatch, lambda req: _fake_resp("<p>다른 화면</p>"))
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-split", "7"])
    assert "뜻밖의 화면" in str(e.value.code) and "다른 화면" in str(e.value.code)


@pytest.mark.parametrize("argv", [[], ["abc"], ["--file", "x"]])
def test_cli_split_usage(cli, monkeypatch, argv):
    seen = _fake_console(monkeypatch, lambda req: pytest.fail("usage 인데 요청을 보냈다"))
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-split", *argv])
    assert str(e.value.code).startswith("usage: issue-split") and seen == []


def test_cli_split_prints_refusal_and_exits_1(tmp_path):
    """진짜 프로세스·진짜 소켓 — 거절 글은 표준에러로 나가고 종료 코드는 1 이다. 받은 요청은 분할 POST 하나다."""
    seen = []
    page = _refusal_page().encode("utf-8")

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):                       # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            seen.append(("POST", self.path, self.rfile.read(n).decode()))
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def do_GET(self):                        # noqa: N802
            seen.append(("GET", self.path, ""))
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = dict(os.environ, WATCHDOG_OPS=f"http://127.0.0.1:{srv.server_port}", WATCHDOG_TOKEN="tok",
               WATCHDOG_SITE="/nonexistent/site.toml", WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"))
    try:
        p = subprocess.run([sys.executable, CLI, "7", "--file", "pans.md"], env=env, capture_output=True,
                           text=True, timeout=60)
    finally:
        srv.shutdown()
        srv.server_close()
    assert p.returncode == 1, (p.stdout, p.stderr)
    assert p.stdout == "" and WHY in p.stderr and "분할을 실행할 수 없다" in p.stderr
    assert [(m, path) for m, path, _b in seen] == [("POST", "/issues/7/split")]
