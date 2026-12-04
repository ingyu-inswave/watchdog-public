"""세션 CLI 는 공용 도우미로만 콘솔에 닿는다(이슈 #1159 Task 11, 하위 설계 2 의 5.2·8절).

토큰 찾기(① env ② 실행기 세션 토큰 파일 ③ 실행기 토큰은 안 씀 ④ 개인 토큰)와 TLS(실행기 설정 `ca`)는
`config.cli_token`·`config.cli_request` 한 자리에 있다. 스크립트가 제 토큰 읽기나 맨 `urlopen` 을 다시 가지면
실행기가 띄운 세션의 CLI 만 조용히 개인 토큰·시스템 CA 로 엉뚱한 콘솔에 간다 — 그 꼴을 AST 로 막는다.
조정 호출(`coord.poke`·`call_via_console`)은 팀 모드에서 콘솔 머신 서비스 토큰을 싣는다(열린 결정 1).
"""
import ast
import glob
import http.server
import json
import os
import runpy
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
import coord
import sesstoken
from helpers import _REAL_COORD_POKE
from test_session_cli_db import SESSION_CLIS

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(WD, "bin")
TOKEN_READERS = ("read_token", "_token", "_read_token")
PERSONAL_TOKEN = "~/.watchdog/token"
# 개인 토큰을 만드는 설치 스크립트(셸)는 그 자리를 글자로 갖는 것이 설계다.
OWNS_THE_TOKEN = ("install",)
# 콘솔에 직접 닿는 이름 — 세션 CLI 는 `config.cli_request` 를 거친다.
BARE_NET = ("urlopen", "build_opener", "Request")


def _python_scripts():
    out = []
    for p in sorted(glob.glob(os.path.join(BIN, "*"))):
        name = os.path.basename(p)
        if not os.path.isfile(p) or name in OWNS_THE_TOKEN:
            continue
        with open(p, "rb") as f:
            head = f.readline()
        if b"python" in head:
            out.append(p)
    return out


def _private_token_reading(path):
    """(줄, 무엇) — 제 토큰 읽기 정의와 개인 토큰 자리 글자(경로 그대로인 문자열 상수)·`TOKEN_PATH` 참조."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in TOKEN_READERS:
            found.append((node.lineno, f"def {node.name}"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.strip() == PERSONAL_TOKEN:
            found.append((node.lineno, PERSONAL_TOKEN))
        elif (isinstance(node, ast.Name) and node.id == "TOKEN_PATH") or (
                isinstance(node, ast.Attribute) and node.attr == "TOKEN_PATH"):
            found.append((node.lineno, "TOKEN_PATH"))
        elif isinstance(node, ast.alias) and node.name == "TOKEN_PATH":
            found.append((0, "import TOKEN_PATH"))
    return found


def _bare_net_calls(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
        if name in BARE_NET:
            found.append((node.lineno, name))
    return found


def test_there_are_scripts_to_check():
    """대상이 0건이면 아래 전수 검사가 조용히 통과한다(fail-open)."""
    assert len(_python_scripts()) >= 30
    assert len(SESSION_CLIS) == 31          # `merge-bump`(이슈 #2362)으로 31


def test_no_private_token_reader():
    bad = {os.path.basename(p): hits for p in _python_scripts() if (hits := _private_token_reading(p))}
    assert bad == {}, f"제 토큰 읽기가 남은 스크립트: {bad}"


def test_no_bare_urlopen_in_session_clis():
    bad = {rel: hits for rel in SESSION_CLIS if (hits := _bare_net_calls(os.path.join(WD, rel)))}
    assert bad == {}, f"도우미를 거치지 않는 요청: {bad}"


def test_the_nets_catch_the_old_shape(tmp_path):
    """그물 자체의 시험 — 지금까지의 꼴(제 토큰 읽기 + 맨 urlopen)은 잡고, 안내 글 속 경로는 놓아 준다."""
    p = tmp_path / "cli"
    p.write_text('import os, urllib.request\n'
                 'def read_token():\n    return open(os.path.expanduser("~/.watchdog/token")).read()\n'
                 'def go(req):\n    return urllib.request.urlopen(req)\n'
                 'MSG = "토큰이 없다 — WATCHDOG_TOKEN 또는 ~/.watchdog/token"\n', encoding="utf-8")
    assert _private_token_reading(str(p)) == [(2, "def read_token"), (3, PERSONAL_TOKEN)]
    assert _bare_net_calls(str(p)) == [(5, "urlopen")]


def test_console_driver_uses_helper_token_and_tls():
    """`bin/console` 은 리다이렉트를 따라가지 않으려고 `http.client` 를 쓴다 — 토큰·주소·TLS 는 도우미 몫이다."""
    src = open(os.path.join(BIN, "console"), encoding="utf-8").read()
    assert "cli_token()" in src and "ssl_context(" in src and "context=" in src


# ── 왕복 — 실행기가 띄운 세션의 CLI 는 실행기 콘솔(경로를 품은 주소)로 세션 토큰을 싣고 간다 ─────────

@pytest.fixture
def stub_console():
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def _answer(self):
            n = int(self.headers.get("Content-Length") or 0)
            seen.append({"method": self.command, "path": self.path,
                         "token": self.headers.get("X-Watchdog-Token"),
                         "src": self.headers.get("X-Watchdog-Src"),
                         "body": self.rfile.read(n).decode("utf-8") if n else ""})
            data = json.dumps({"rows": []}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _answer                    # noqa: N815

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", seen
    finally:
        srv.shutdown()
        srv.server_close()


def _run(monkeypatch, name, argv):
    monkeypatch.setattr(sys, "argv", [name, *argv])
    monkeypatch.setattr(sys, "path", list(sys.path))
    try:
        runpy.run_path(os.path.join(BIN, name), run_name="__main__")
    except SystemExit as e:
        return e.code
    return None


def test_executor_session_cli_goes_to_executor_console(stub_console, monkeypatch, tmp_path, capsys):
    base, seen = stub_console
    for k in ("WATCHDOG_TOKEN", "WATCHDOG_OPS", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    conf = tmp_path / "executor.toml"
    conf.write_text(f'console = "{base}/watchdog"\ntoken = "wde_executor"\n', encoding="utf-8")
    tokdir = tmp_path / "session-tokens"
    tokdir.mkdir()
    (tokdir / "ab12cd34").write_text("wdt_session\n", encoding="utf-8")
    personal = tmp_path / "token"
    personal.write_text("personal\n", encoding="utf-8")
    monkeypatch.setattr(config, "EXECUTOR_CONF_PATH", str(conf))
    monkeypatch.setattr(config, "SESSION_TOKEN_DIR", str(tokdir))
    monkeypatch.setattr(config, "TOKEN_PATH", str(personal))
    monkeypatch.setenv("CLAUDE_JOB_DIR", str(tmp_path / "jobs" / "ab12cd34"))
    assert _run(monkeypatch, "issue-decisions", ["7"]) in (None, 0)
    (req,) = seen
    assert req["path"] == "/watchdog/api/decisions?issue=7" and req["token"] == "wdt_session"


def test_personal_session_cli_keeps_form_token_and_address(stub_console, monkeypatch, tmp_path, capsys):
    """개인 모드: 주소는 `WATCHDOG_OPS`, 토큰은 개인 토큰 — 폼 본문의 `token` 칸도 지금처럼 싣는다."""
    base, seen = stub_console
    for k in ("WATCHDOG_TOKEN", "CLAUDE_JOB_DIR", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    personal = tmp_path / "token"
    personal.write_text("personal\n", encoding="utf-8")
    monkeypatch.setattr(config, "TOKEN_PATH", str(personal))
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setattr(sys, "argv", ["issue-log", "7", "한 줄"])
    monkeypatch.setattr(sys, "path", list(sys.path))
    runpy.run_path(os.path.join(BIN, "issue-log"), run_name="__main__")
    (req,) = seen
    assert req["path"] == "/issues/7/log" and req["src"] == "cli:issue-log"
    assert "token=personal" in req["body"]
    assert capsys.readouterr().out == f"logged #7 — {base}/issues/7\n"


# ── 조정 호출 — 팀 모드는 서비스 토큰 ───────────────────────────────────────

class _Resp:
    status = 202

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_coord_uses_service_token_in_team(monkeypatch, tmp_path):
    personal = tmp_path / "token"
    personal.write_text("personal\n", encoding="utf-8")
    monkeypatch.setattr(config, "TOKEN_PATH", str(personal))
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    sent = []

    def urlopen(req, timeout):
        sent.append(req.get_header("X-watchdog-token"))
        return _Resp()
    assert _REAL_COORD_POKE(urlopen=urlopen) is True
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert _REAL_COORD_POKE(urlopen=urlopen) is False                 # 서비스 토큰이 아직 없다
    svc = sesstoken.service_token(create=True)
    assert _REAL_COORD_POKE(urlopen=urlopen) is True
    assert sent == ["personal", svc] and svc.startswith("wdv_")
    assert coord._console_token() == svc


# ── 한 실행 한 출처 — 스크립트가 찾은 (토큰, 주소)를 요청마다 넘긴다(Task 11 고침 M2) ─────────────────

def _cli_request_calls_without_resolved(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    return [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "cli_request"
            and not any(k.arg == "resolved" for k in n.keywords)]


def test_every_cli_request_passes_the_resolved_source():
    """`cli_request` 가 스스로 다시 찾으면 그 사이 토큰 파일이 생긴 실행에서 폼 본문 토큰·헤더 토큰·출력 주소가
    서로 다른 출처에서 오고, 실행기 발사 중 표식 기다림(최대 5초)이 요청마다 되풀이된다."""
    bad = {rel: lines for rel in SESSION_CLIS
           if (lines := _cli_request_calls_without_resolved(os.path.join(WD, rel)))}
    assert bad == {}, f"resolved= 없이 부르는 자리: {bad}"


@pytest.fixture
def form_console():
    """폼 CLI 용 가짜 콘솔 — 결정 조회는 한 줄(seq 1 → id 5), POST 는 302(`?added=9`), 그 밖은 빈 JSON."""
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def _send(self, code, data=b"", loc=""):
            self.send_response(code)
            if loc:
                self.send_header("Location", loc)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):                             # noqa: N802
            seen.append(("GET", self.path, self.headers.get("X-Watchdog-Token")))
            if self.path.startswith("/api/decisions"):
                rows = [{"id": 5, "seq": 1, "title": "t", "state": "pending", "default_opt": 1}]
                return self._send(200, json.dumps(rows).encode())
            return self._send(200, b"{}")

        def do_POST(self):                            # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n).decode("utf-8") if n else ""
            seen.append(("POST", self.path, self.headers.get("X-Watchdog-Token"), body))
            return self._send(302, loc="/issues?added=9")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", seen
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("name,argv", [
    ("issue-answer", ["7.1", "2"]),
    ("issue-answer", ["7", "--all-default"]),
    ("issue-decided", ["7", "갈림길", "--chose", "가"]),
    ("issue-wait-decision", ["7"]),
    ("issue-log", ["7", "한 줄"]),
    ("issue-new", ["새 이슈", "--size", "S", "--owner", "me"]),
])
def test_one_token_lookup_per_run(form_console, monkeypatch, capsys, name, argv):
    """한 실행에 토큰 찾기는 한 번 — 폼 본문의 `token` 과 헤더 토큰이 같은 값이다."""
    base, seen = form_console
    for k in ("WATCHDOG_TOKEN", "CLAUDE_JOB_DIR", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WATCHDOG_OPS", base)
    real = config.cli_token
    calls = []

    def counted():
        calls.append(1)
        return ("tok-%d" % len(calls),) + real()[1:]          # 찾을 때마다 다른 값 — 섞이면 드러난다
    monkeypatch.setattr(config, "cli_token", counted)
    assert _run(monkeypatch, name, argv) in (None, 0), capsys.readouterr()
    assert len(calls) == 1
    assert seen and all(r[2] == "tok-1" for r in seen), seen
    for r in seen:
        if r[0] == "POST" and "token=" in r[3]:
            assert "token=tok-1" in r[3], r
