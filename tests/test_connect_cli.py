"""`bin/connect`·`bin/mylink`(이슈 #20434 판 4) — 대역 서버로 실제 보낸 경로·머리·본문과 출력 줄을 잰다. 진짜 콘솔은 안 부른다."""
import http.server
import json
import os
import subprocess
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONNECT = os.path.join(ROOT, "bin", "connect")
MYLINK = os.path.join(ROOT, "bin", "mylink")


class _Stub(http.server.BaseHTTPRequestHandler):
    seen = []
    reply = (200, {})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode()
        type(self).seen.append({"path": self.path, "headers": dict(self.headers), "body": body})
        code, obj = type(self).reply
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


@pytest.fixture
def stub():
    _Stub.seen = []
    _Stub.reply = (200, {})
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield _Stub, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture
def home(tmp_path):
    return str(tmp_path)


def run(script, base, *args, home, cwd=None, extra=None):
    env = {"PATH": os.environ["PATH"], "WATCHDOG_OPS": base, "WATCHDOG_TOKEN": "shared-secret",
           "WATCHDOG_TOKEN_FILE": os.path.join(home, "none"), "HOME": home, "WATCHDOG_HOME": home,
           "WATCHDOG_TRACKER_DB": os.path.join(home, "t.db"), **(extra or {})}
    return subprocess.run([sys.executable, script, *args], env=env, capture_output=True, text=True, timeout=30, cwd=cwd)


def _form(body):
    import urllib.parse
    return {k: v[0] for k, v in urllib.parse.parse_qs(body, keep_blank_values=True).items()}


def test_scripts_are_executable():
    assert os.access(CONNECT, os.X_OK) and os.access(MYLINK, os.X_OK)


# ── connect ─────────────────────────────────────────────────────────────


def test_connect_launched_line_and_request(stub, home):
    S, base = stub
    S.reply = (200, {"ok": True, "issue": 77, "launched": True, "existing": False, "bg": "abcd1234", "folder": "/x"})
    r = run(CONNECT, base, "my-tool", home=home, cwd=home)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"launched #77 {base}/issues/77 · 세션 abcd1234"
    s = S.seen[0]
    assert s["path"] == "/api/connect/start" and s["headers"]["X-Watchdog-Token"] == "shared-secret"
    assert s["headers"]["X-Watchdog-Src"] == "cli:connect"
    assert _form(s["body"]) == {"folder": os.path.join(os.path.realpath(home), "my-tool")}      # 상대경로는 절대경로로 보낸다


def test_connect_sends_absolute_path_untouched(stub, home):
    S, base = stub
    S.reply = (200, {"ok": True, "issue": 5, "launched": True, "bg": "b"})
    assert run(CONNECT, base, "/abs/tool dir", home=home).returncode == 0
    assert _form(S.seen[0]["body"]) == {"folder": "/abs/tool dir"}


def test_connect_existing_line(stub, home):
    S, base = stub
    S.reply = (200, {"ok": True, "issue": 77, "launched": False, "existing": True, "bg": "ffff0000"})
    r = run(CONNECT, base, "/t", home=home)
    assert r.returncode == 0 and r.stdout.strip() == f"existing #77 {base}/issues/77 · 세션 ffff0000 이 살아 있다 — 새로 띄우지 않았다"


def test_connect_json_prints_response(stub, home):
    S, base = stub
    S.reply = (200, {"ok": True, "issue": 9, "launched": True, "bg": "b"})
    r = run(CONNECT, base, "/t", "--json", home=home)
    assert r.returncode == 0 and json.loads(r.stdout)["issue"] == 9 and "launched #" not in r.stdout


def test_connect_refusal_rc1_names_the_issue(stub, home):
    S, base = stub
    S.reply = (502, {"ok": False, "issue": 12, "error": "띄우지 못했다(rc=1)", "maybe": False})
    r = run(CONNECT, base, "/t", home=home)
    assert r.returncode == 1 and r.stdout == "" and "띄우지 못했다(502)" in r.stderr and "이슈 #12 는 남았다" in r.stderr
    S.reply = (400, {"ok": False, "error": "폴더가 없다: /t"})
    r = run(CONNECT, base, "/t", home=home)
    assert r.returncode == 1 and "폴더가 없다" in r.stderr and "남았다" not in r.stderr


def test_connect_maybe_warns_not_to_resend(stub, home):
    S, base = stub
    S.reply = (500, {"ok": False, "issue": 3, "error": "끊김", "maybe": True})
    r = run(CONNECT, base, "/t", home=home)
    assert r.returncode == 1 and "다시 보내지 말고" in r.stderr


@pytest.mark.parametrize("args", [[], ["--bogus"], ["a", "b"], ["--json"]])
def test_connect_bad_usage_rc2(stub, home, args):
    S, base = stub
    r = run(CONNECT, base, *args, home=home)
    assert r.returncode == 2 and "usage: connect" in r.stderr and S.seen == []


def test_connect_help_and_no_token(stub, home):
    S, base = stub
    r = run(CONNECT, base, "--help", home=home)
    assert r.returncode == 0 and "도구 폴더" in r.stdout and S.seen == []
    r = run(CONNECT, base, "/t", home=home, extra={"WATCHDOG_TOKEN": ""})
    assert r.returncode == 1 and "토큰이 없다" in r.stderr and S.seen == []


def test_connect_unreachable_rc1(home):
    r = run(CONNECT, "http://127.0.0.1:9", "/t", home=home)
    assert r.returncode == 1 and "닿지 못했다" in r.stderr


# ── mylink ──────────────────────────────────────────────────────────────


def test_mylink_add_request_and_output(stub, home):
    S, base = stub
    S.reply = (200, {"card": "<div></div>", "ext": "", "focus": "", "say": "「위키」 링크를 더했다. 메뉴의 「바로가기」에 섰다."})
    r = run(MYLINK, base, "add", "위키", "http://127.0.0.1:8181/", home=home)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "「위키」 링크를 더했다. 메뉴의 「바로가기」에 섰다."
    s = S.seen[0]
    assert s["path"] == "/settings/links/add" and s["headers"]["X-Watchdog-Src"] == "cli:mylink"
    assert _form(s["body"]) == {"token": "shared-secret", "name": "위키", "url": "http://127.0.0.1:8181/", "via": "1"}


def test_mylink_add_no_via(stub, home):
    S, base = stub
    S.reply = (200, {"say": "ok"})
    assert run(MYLINK, base, "add", "위키", "https://w.example/", "--no-via", home=home).returncode == 0
    assert _form(S.seen[0]["body"])["via"] == "0"


def test_mylink_add_prints_a_line_per_rejected_field(stub, home):
    S, base = stub
    S.reply = (400, {"card": "<div></div>", "ext": "", "focus": "x",
                     "errors": {"name": "같은 이름의 링크가 이미 있다.", "url": "주소 꼴이 아니다.", "fix": "http://w.example:80/"}})
    r = run(MYLINK, base, "add", "위키", "w.example:80", home=home)
    assert r.returncode == 1 and r.stdout == ""
    lines = r.stderr.strip().splitlines()
    assert len(lines) == 3
    assert "이름: 같은 이름의 링크가 이미 있다." in lines[0] and "주소: 주소 꼴이 아니다." in lines[1]
    assert "고친 주소 제안: http://w.example:80/" in lines[2]


def test_mylink_add_way_and_note_and_error_fallbacks(stub, home):
    S, base = stub
    S.reply = (400, {"errors": {"way": "관제소를 거쳐 열 수 없다: 8181 에서 듣는 서버가 없다."}})
    r = run(MYLINK, base, "add", "도구", "http://127.0.0.1:8181/", home=home)
    assert r.returncode == 1 and "여는 길: 관제소를 거쳐 열 수 없다" in r.stderr
    S.reply = (400, {"say": "링크는 20개까지 둔다."})
    r = run(MYLINK, base, "add", "도구", "http://a.example/", home=home)
    assert r.returncode == 1 and "링크는 20개까지 둔다." in r.stderr
    S.reply = (403, {"error": "토큰이 맞지 않는다. 화면을 다시 연다."})
    r = run(MYLINK, base, "add", "도구", "http://a.example/", home=home)
    assert r.returncode == 1 and "(403)" in r.stderr and "토큰이 맞지 않는다" in r.stderr


@pytest.mark.parametrize("args", [[], ["add"], ["add", "하나"], ["add", "a", "b", "c"], ["add", "a", "b", "--x"], ["bogus"], ["list", "x"]])
def test_mylink_bad_usage_rc2(stub, home, args):
    S, base = stub
    r = run(MYLINK, base, *args, home=home)
    assert r.returncode == 2 and "usage: mylink" in r.stderr and S.seen == []


def test_mylink_help_and_unreachable(stub, home):
    S, base = stub
    r = run(MYLINK, base, "--help", home=home)
    assert r.returncode == 0 and "mylink add" in r.stdout and S.seen == []
    r = run(MYLINK, "http://127.0.0.1:9", "add", "a", "http://a.example/", home=home)
    assert r.returncode == 1 and "닿지 못했다" in r.stderr


def test_mylink_list_reads_the_saved_links(stub, home):
    import mylinks
    import tracker
    S, base = stub
    conn = tracker.connect()
    try:
        mylinks.add(conn, "위키", "https://wiki.example.com/", show=False)
        mylinks.add(conn, "녹화", "https://rec.example.com:8443/", show=False)
    finally:
        conn.close()
    r = run(MYLINK, base, "list", home=home, extra={"WATCHDOG_TRACKER_DB": tracker.DB_PATH})
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["위키  https://wiki.example.com/", "녹화  https://rec.example.com:8443/"] and S.seen == []
