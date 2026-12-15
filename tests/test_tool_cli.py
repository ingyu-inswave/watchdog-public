"""`bin/tool` — 바깥 도구 문 명령(이슈 #20434 판 2). 대역 서버로 실제 보낸 머리·본문을 잰다."""
import http.server
import json
import os
import subprocess
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "bin", "tool")


class _Stub(http.server.BaseHTTPRequestHandler):
    seen = []
    reply = (200, {}, {})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode()
        type(self).seen.append({"path": self.path, "headers": dict(self.headers), "body": body})
        code, obj, extra = type(self).reply
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, v in extra.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


@pytest.fixture
def stub():
    _Stub.seen = []
    _Stub.reply = (200, {}, {})
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield _Stub, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def run(base, *args, tool_token=None, home):
    env = {"PATH": os.environ["PATH"], "WATCHDOG_OPS": base, "WATCHDOG_TOKEN": "shared-secret",
           "WATCHDOG_TOKEN_FILE": os.path.join(home, "none"), "HOME": home, "WATCHDOG_HOME": home}
    if tool_token:
        env["WATCHDOG_TOOL_TOKEN"] = tool_token
    return subprocess.run([sys.executable, TOOL, *args], env=env, capture_output=True, text=True, timeout=30)


@pytest.fixture
def home(tmp_path):
    return str(tmp_path)


def test_add_prints_token_once_with_management_token(stub, home):
    S, base = stub
    S.reply = (201, {"name": "n1", "scope": "write", "token": "RAWTOKEN123"}, {})
    r = run(base, "add", "n1", "--scope", "write", home=home)
    assert r.returncode == 0, r.stderr
    assert r.stdout.count("RAWTOKEN123") == 1
    assert "RAWTOKEN123" not in r.stderr
    assert "지금만 보인다" in r.stdout + r.stderr
    s = S.seen[0]
    assert s["path"] == "/api/tooltoken/add"
    assert s["headers"]["X-Watchdog-Token"] == "shared-secret"
    assert "name=n1" in s["body"] and "scope=write" in s["body"]


def test_add_server_error_rc1(stub, home):
    S, base = stub
    S.reply = (400, {"error": "이름이 겹친다"}, {})
    r = run(base, "add", "n1", "--scope", "read", home=home)
    assert r.returncode == 1 and "이름이 겹친다" in r.stderr and r.stdout == ""


def test_list_and_off(stub, home):
    S, base = stub
    S.reply = (200, {"tools": [{"name": "n1", "scope": "write", "on": True, "created": "c",
                                "last_at": None, "today_issues": 2, "today_notes": 1}]}, {})
    r = run(base, "list", home=home)
    assert r.returncode == 0 and "n1" in r.stdout and "write" in r.stdout
    S.reply = (404, {"error": "없는 도구"}, {})
    r = run(base, "off", "zz", home=home)
    assert r.returncode == 1 and "없는 도구" in r.stderr
    S.reply = (200, {"ok": True}, {})
    assert run(base, "off", "n1", home=home).returncode == 0


@pytest.mark.parametrize("args", [
    ["add", "n1"],
    ["add", "--scope", "write"],
    ["add", "n1", "--scope", "x"],
    ["put-issue", "--key", "k"],
    ["put-issue", "T"],
    ["put-issue", "--key", "k", "T", "--size", "X"],
    ["put-issue", "--key", "k", "T", "--body", "a", "--body-file", "/dev/null"],
    ["bogus"],
    [],
])
def test_bad_usage_rc2(stub, home, args):
    S, base = stub
    r = run(base, *args, tool_token="tt", home=home)
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert S.seen == []


def test_put_issue_sends_bearer_not_shared(stub, home):
    S, base = stub
    S.reply = (201, {"v": 1, "id": 77, "created": True, "state": "open", "url": "u"}, {})
    r = run(base, "put-issue", "--key", "K1", "제목", "--body", "본문", "--due", "2026-12-20",
            "--size", "M", "--url", "http://x/y", tool_token="TT-1", home=home)
    assert r.returncode == 0, r.stderr
    assert "#77 새로 넣었다" in r.stdout
    s = S.seen[0]
    assert s["path"] == "/api/tool/v1/issues"
    h = {k.lower(): v for k, v in s["headers"].items()}
    assert h["authorization"] == "Bearer TT-1"
    assert "x-watchdog-token" not in h
    assert h["content-type"].startswith("application/json")
    b = json.loads(s["body"])
    assert b["key"] == "K1" and b["title"] == "제목" and b["body"] == "본문"
    assert b["due"] == "2026-12-20" and b["size"] == "M" and b["url"] == "http://x/y"


def test_put_issue_existing_and_body_file_and_token_file(stub, home, tmp_path):
    S, base = stub
    S.reply = (200, {"v": 1, "id": 5, "created": False, "state": "open", "url": "u"}, {})
    bf = tmp_path / "b.txt"
    bf.write_text("파일 본문")
    tf = tmp_path / "tok"
    tf.write_text("FILETOK\n")
    r = run(base, "put-issue", "--key", "K", "T", "--body-file", str(bf), "--token-file", str(tf), home=home)
    assert r.returncode == 0, r.stderr
    assert "#5 이미 있다(상태 open)" in r.stdout
    h = {k.lower(): v for k, v in S.seen[0]["headers"].items()}
    assert h["authorization"] == "Bearer FILETOK"
    assert json.loads(S.seen[0]["body"])["body"] == "파일 본문"


def test_no_tool_token_rc2_never_falls_back(stub, home):
    S, base = stub
    r = run(base, "notify", "제목", home=home)
    assert r.returncode == 2 and "WATCHDOG_TOOL_TOKEN" in r.stderr
    assert S.seen == []


def test_notify_ok_and_429(stub, home):
    S, base = stub
    S.reply = (200, {"v": 1, "ok": True}, {})
    r = run(base, "notify", "제목", "--body", "b", tool_token="T", home=home)
    assert r.returncode == 0
    s = S.seen[0]
    assert s["path"] == "/api/tool/v1/notify"
    assert "X-Watchdog-Token" not in s["headers"]
    S.reply = (429, {"v": 1, "error": "너무 잦다", "code": "rate"}, {"Retry-After": "30"})
    r = run(base, "notify", "제목", tool_token="T", home=home)
    assert r.returncode == 1 and "너무 잦다" in r.stderr and "30" in r.stderr


def test_help_flag(stub, home):
    S, base = stub
    for a in (["-h"], ["--help"], ["put-issue", "-h"]):
        r = run(base, *a, home=home)
        assert r.returncode == 0 and "usage" in r.stdout.lower()
    assert S.seen == []
