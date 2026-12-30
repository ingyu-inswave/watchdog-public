"""세션 CLI 가 찍는 링크와 부르는 주소(이슈 #20637) — API 세션의 상자에서는 둘이 다르다."""
import http.server
import os
import re
import subprocess
import sys
import threading

import pytest

import config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC = "https://wd.example:8097/base"


@pytest.fixture
def console():
    """부른 주소를 적고 늘 이슈 7 로 돌려보내는 콘솔."""
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append(self.path)
            self.send_response(200 if self.path.endswith(("/check", "/log", "/said")) else 303)
            self.send_header("Location", "/issues/7")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}", seen
    s.shutdown()
    s.server_close()


def run(base, link, name, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "CLAUDE"))}
    env.update(WATCHDOG_OPS=base, WATCHDOG_TOKEN="t", PYTHONDONTWRITEBYTECODE="1", WATCHDOG_SITE="/dev/null")
    if link:
        env["WATCHDOG_LINK"] = link
    return subprocess.run([sys.executable, os.path.join(ROOT, "bin", name), *args], env=env, capture_output=True, text=True, timeout=60)


CALLS = [("issue-log", "7", "글"), ("issue-ask", "7", "--short", "어느 사이트인가요?"), ("issue-launch", "7"),
         ("issue-decided", "7", "제목", "--chose", "고른 것"), ("issue-said", "7", "c0000abcd", "그대로", "고쳤다"), ("issue-wait-decision", "7"), ("issue-wait-decision", "7", "--off")]


@pytest.mark.parametrize("link", [PUBLIC, PUBLIC + "/", ""])
@pytest.mark.parametrize("call", CALLS, ids=lambda c: " ".join(c[:1] + c[2:3]))
def test_link_is_public_and_the_call_is_not(console, call, link):
    base, seen = console
    r = run(base, link, *call)
    assert seen, r.stderr
    said = r.stdout + r.stderr
    assert f"{(link or base).rstrip('/')}/issues/7" in said, said
    assert not link or base not in said


def test_unreachable_console_names_the_address_it_called():
    r = run("http://127.0.0.1:9", PUBLIC, "issue-log", "7", "글")
    assert r.returncode and "http://127.0.0.1:9" in r.stderr and PUBLIC not in r.stderr


def test_config_link(monkeypatch):
    monkeypatch.setenv("WATCHDOG_OPS", "http://127.0.0.1:4097")
    monkeypatch.setenv("WATCHDOG_TOKEN", "t")
    assert config.cli_link(config.cli_token()[1]) == "http://127.0.0.1:4097"
    monkeypatch.setenv("WATCHDOG_LINK", PUBLIC + "/")
    assert config.cli_token() == ("t", "http://127.0.0.1:4097") and config.cli_link(config.cli_token()[1]) == PUBLIC


def test_no_issue_command_builds_a_link_from_the_called_address():
    """`{base}/issues/…` 꼴로 찍으면 상자 안에서 중계 주소가 나간다."""
    bad = []
    for n in sorted(os.listdir(os.path.join(ROOT, "bin"))):
        if n == "issue" or n.startswith("issue-"):
            with open(os.path.join(ROOT, "bin", n), encoding="utf-8") as f:
                bad += [f"{n}: {ln.strip()}" for ln in f if re.search(r"\{(base|_base\([^}]*\)|src\[1\][^}]*|resolved\[1\][^}]*)\}/(issues|decisions)", ln)
                        and "POST " not in ln]
    assert bad == []
