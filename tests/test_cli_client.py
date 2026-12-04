"""CLI 공용 도우미 — 토큰 찾기, 경로를 품은 콘솔 주소, TLS(이슈 #1159 Task 2).

세션 CLI 가 부를 한 자리(`config.cli_token`·`cli_request`·`ssl_context`·`console_url`)와 실행기
설정 읽기(`config.executor_conf`)를 잰다. 홈 아래 경로는 상수라 모듈 속성을 tmp 로 갈아 끼운다.
"""
import os
import ssl
import sys
import threading
import time
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

PERSONAL_BASE = "https://personal.example:8097"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """홈 아래 자리 넷(개인 토큰·실행기 설정·세션 토큰 디렉터리·잡 디렉터리)을 tmp 로 옮기고, 이 세션이
    물려받은 env(진짜 세션 id·토큰·주소)를 지운다."""
    wd = tmp_path / ".watchdog"
    (wd / "executor" / "session-tokens").mkdir(parents=True)
    monkeypatch.setattr(config, "TOKEN_PATH", str(wd / "token"))
    monkeypatch.setattr(config, "EXECUTOR_CONF_PATH", str(wd / "executor.toml"))
    monkeypatch.setattr(config, "SESSION_TOKEN_DIR", str(wd / "executor" / "session-tokens"))
    monkeypatch.setattr(config, "OPS_SVC_BASE", PERSONAL_BASE)
    for k in ("WATCHDOG_TOKEN", "WATCHDOG_OPS", "CLAUDE_JOB_DIR", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    return wd


def _job(monkeypatch, tmp_path, id8):
    monkeypatch.setenv("CLAUDE_JOB_DIR", str(tmp_path / ".claude" / "jobs" / id8))


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ── 토큰 찾기 ────────────────────────────────────────────────────────────────

def test_env_token_wins(home, tmp_path, monkeypatch):
    _write(home / "token", "personal\n")
    _write(home / "executor" / "session-tokens" / "abcd1234", "wdt_x\n")
    _write(home / "executor.toml", 'console = "https://h/watchdog"\n')
    _job(monkeypatch, tmp_path, "abcd1234")
    monkeypatch.setenv("WATCHDOG_TOKEN", "t1")
    assert config.cli_token() == ("t1", PERSONAL_BASE)
    monkeypatch.setenv("WATCHDOG_OPS", "https://h/watchdog")
    assert config.cli_token() == ("t1", "https://h/watchdog")


def test_team_session_goes_to_executor_console(home, tmp_path, monkeypatch):
    _write(home / "token", "personal\n")
    _write(home / "executor.toml", 'console = "https://h/watchdog"\ntoken = "wde_secret"\n')
    _write(home / "executor" / "session-tokens" / "abcd1234", "wdt_x\n")
    _job(monkeypatch, tmp_path, "abcd1234")
    assert config.cli_token() == ("wdt_x", "https://h/watchdog")


def test_waits_for_token_while_launch_pending(home, tmp_path, monkeypatch):
    _write(home / "executor.toml", 'console = "https://h/watchdog"\n')
    _write(home / "executor" / "session-tokens" / ".pending-7", "")
    _job(monkeypatch, tmp_path, "abcd1234")

    def later():
        time.sleep(1.0)
        _write(home / "executor" / "session-tokens" / "abcd1234", "wdt_late\n")
    t = threading.Thread(target=later)
    t.start()
    t0 = time.monotonic()
    try:
        got = config.cli_token()
    finally:
        t.join()
    took = time.monotonic() - t0
    assert got == ("wdt_late", "https://h/watchdog")
    assert took < 2.0, took


def test_wait_gives_up_after_limit(home, tmp_path, monkeypatch):
    """표식이 남아 있어도 기다림은 상한까지다 — 그 뒤엔 개인 토큰으로 떨어진다(상한은 줄여 잰다)."""
    monkeypatch.setattr(config, "SESSION_TOKEN_WAIT_SEC", 0.6)
    monkeypatch.setattr(config, "SESSION_TOKEN_POLL_SEC", 0.1)
    _write(home / "token", "personal\n")
    _write(home / "executor" / "session-tokens" / ".pending-9", "")
    _job(monkeypatch, tmp_path, "abcd1234")
    t0 = time.monotonic()
    assert config.cli_token() == ("personal", PERSONAL_BASE)
    assert 0.5 <= time.monotonic() - t0 < 1.5


def test_personal_session_on_executor_machine_no_wait(home, tmp_path, monkeypatch):
    _write(home / "token", "personal\n")
    _write(home / "executor.toml", 'console = "https://h/watchdog"\ntoken = "wde_secret"\n')
    _job(monkeypatch, tmp_path, "abcd1234")
    t0 = time.monotonic()
    got = config.cli_token()
    assert time.monotonic() - t0 < 0.3
    assert got == ("personal", PERSONAL_BASE)


def test_executor_token_never_used(home, tmp_path, monkeypatch):
    _write(home / "executor.toml", 'console = "https://h/watchdog"\ntoken = "wde_secret"\n')
    _job(monkeypatch, tmp_path, "abcd1234")
    tok, _base = config.cli_token()
    assert tok == ""
    monkeypatch.delenv("CLAUDE_JOB_DIR")
    assert config.cli_token()[0] == ""


# ── 실행기 설정 ──────────────────────────────────────────────────────────────

def test_executor_conf_missing_is_empty(home):
    assert config.executor_conf() == {}


def test_executor_conf_defaults_and_tilde(home, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    _write(home / "executor.toml",
           'console = "https://h/watchdog"\ntoken = "wde_a"\nca = "~/.watchdog/team-ca.pem"\n'
           'wd_bin = "~/.local/share/x/bin"\n[repos]\nr1 = "~/src/E"\n')
    c = config.executor_conf()
    assert c["console"] == "https://h/watchdog" and c["token"] == "wde_a"
    assert c["ca"] == str(tmp_path / ".watchdog" / "team-ca.pem")
    assert c["wd_bin"] == str(tmp_path / ".local" / "share" / "x" / "bin")
    assert c["repos"] == {"r1": str(tmp_path / "src" / "E")}
    assert (c["max_sessions"], c["allow_skip_perms"]) == (2, False)
    assert (c["wd_dir"], c["ctx_cmd"], c["plugins"]) == ("", "", "")
    # 경로를 직접 주면 그 파일을 읽는다
    other = tmp_path / "other.toml"
    _write(other, "max_sessions = 5\n")
    assert config.executor_conf(str(other))["max_sessions"] == 5


def test_executor_conf_broken_raises(home):
    _write(home / "executor.toml", "console = \n")
    with pytest.raises(ValueError, match="executor.toml"):
        config.executor_conf()


# ── 주소·TLS ─────────────────────────────────────────────────────────────────

def test_console_url_keeps_path():
    assert config.console_url("https://h/watchdog", "/api/notify") == "https://h/watchdog/api/notify"
    assert config.console_url("https://h/watchdog/", "api/x") == "https://h/watchdog/api/x"


@pytest.fixture
def fake_ctx(monkeypatch):
    calls = []
    real = ssl.create_default_context

    def fake(*a, **kw):
        calls.append(kw)
        return real()  # cafile 은 진짜 파일이 없어 넘기지 않는다 — 인자만 잰다
    monkeypatch.setattr(config.ssl, "create_default_context", fake)
    return calls


def test_ssl_context_ca_empty_is_system(home, fake_ctx):
    assert config.ssl_context("http://127.0.0.1:8097") is None
    assert fake_ctx == []
    _write(home / "executor.toml", 'console = "https://h/watchdog"\nca = ""\n')
    ctx = config.ssl_context("https://h/watchdog")
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert fake_ctx == [{}]
    _write(home / "executor.toml", 'console = "https://h/watchdog"\nca = "/x.pem"\n')
    config.ssl_context("https://h/watchdog")
    assert fake_ctx[-1] == {"cafile": "/x.pem"}


def test_ssl_context_ca_follows_console_not_token_source(home, fake_ctx):
    """`ca` 는 대상 주소가 실행기 설정의 콘솔(또는 그 아래)일 때 쓴다 — 토큰이 env 로 왔든 파일로 왔든
    같다(preflight F12). 다른 주소(개인 콘솔)는 시스템 CA 다."""
    _write(home / "executor.toml", 'console = "https://h/watchdog/"\nca = "/x.pem"\n')
    config.ssl_context("https://h/watchdog")
    config.ssl_context("https://h/watchdog/api/notify")
    assert fake_ctx == [{"cafile": "/x.pem"}, {"cafile": "/x.pem"}]
    config.ssl_context("https://h/watchdogX")
    config.ssl_context(PERSONAL_BASE)
    assert fake_ctx[2:] == [{}, {}]


# ── 요청 ─────────────────────────────────────────────────────────────────────

class _FakeOpener:
    def __init__(self):
        self.reqs = []

    def open(self, req, timeout=None):
        self.reqs.append((req, timeout))
        return "resp"


def test_cli_request_headers(home, tmp_path, monkeypatch):
    _write(home / "executor.toml", 'console = "https://h/watchdog"\n')
    _write(home / "executor" / "session-tokens" / "abcd1234", "wdt_x\n")
    _job(monkeypatch, tmp_path, "abcd1234")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abcd1234-0000-0000-0000-000000000000")
    op = _FakeOpener()
    got = config.cli_request("issue-log", "/issues/7/log", data={"text": "가 b"},
                             headers={"Accept": "application/json"}, timeout=3, opener=op)
    assert got == "resp"
    (req, timeout), = op.reqs
    assert timeout == 3
    assert req.full_url == "https://h/watchdog/issues/7/log"
    assert req.get_method() == "POST"
    assert req.data == b"text=%EA%B0%80+b"
    assert req.get_header("X-watchdog-token") == "wdt_x"
    assert req.get_header("X-watchdog-src") == "cli:issue-log"
    assert req.get_header("X-watchdog-session") == "abcd1234"
    assert req.get_header("Accept") == "application/json"


def test_cli_request_handler_class_gets_tls_context(home, monkeypatch):
    """`opener` 로 처리기(예: 리다이렉트를 안 따라가는 `_NoRedirect`)를 주면 도우미가 그것과 TLS 문맥을
    함께 묶은 opener 로 연다 — 처리기를 넘긴 호출만 TLS 를 잃는 길을 막는다."""
    monkeypatch.setenv("WATCHDOG_TOKEN", "t1")
    monkeypatch.setenv("WATCHDOG_OPS", "https://h/watchdog")
    sentinel = ssl.create_default_context()
    monkeypatch.setattr(config, "ssl_context", lambda base: sentinel)
    built = []

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        pass

    def fake_build(*handlers):
        built.append(handlers)
        return _FakeOpener()
    monkeypatch.setattr(config.urllib.request, "build_opener", fake_build)
    config.cli_request("issue-decided", "api/x", opener=_NoRedirect)
    (handlers,), = [built]
    assert handlers[0] is _NoRedirect
    https = [h for h in handlers if isinstance(h, urllib.request.HTTPSHandler)]
    assert len(https) == 1 and https[0]._context is sentinel


def test_cli_request_default_uses_urlopen_with_context(home, monkeypatch):
    monkeypatch.setenv("WATCHDOG_TOKEN", "t1")
    monkeypatch.setenv("WATCHDOG_OPS", "http://127.0.0.1:8097")
    seen = []
    monkeypatch.setattr(config.urllib.request, "urlopen",
                        lambda req, timeout=None, context=None: seen.append((req, timeout, context)) or "r")
    assert config.cli_request("notify", "/api/notify", data=b"raw", method="PUT") == "r"
    (req, timeout, context), = seen
    assert (req.full_url, req.get_method(), req.data, timeout, context) == (
        "http://127.0.0.1:8097/api/notify", "PUT", b"raw", 15, None)


def test_cli_request_uses_resolved_source_without_looking_again(home, monkeypatch):
    """스크립트가 이미 찾은 (토큰, 주소)를 주면 다시 찾지 않는다 — 한 실행의 본문 토큰·헤더 토큰·출력 주소가
    한 출처에서 오고, 실행기 발사 중 표식 기다림도 한 번뿐이다(이슈 #1159 Task 11 고침 M2)."""
    monkeypatch.setenv("WATCHDOG_TOKEN", "env-token")
    monkeypatch.setattr(config, "cli_token", lambda: pytest.fail("다시 찾았다"))
    seen = []
    monkeypatch.setattr(config.urllib.request, "urlopen",
                        lambda req, timeout=None, context=None: seen.append(req) or "r")
    config.cli_request("issue-log", "/issues/7/log", data=b"x", resolved=("wdt_once", "http://h:1/watchdog/"))
    (req,) = seen
    assert req.full_url == "http://h:1/watchdog/issues/7/log"
    assert req.get_header("X-watchdog-token") == "wdt_once"


def test_cli_request_no_token_sends_no_header(home, monkeypatch):
    seen = []
    monkeypatch.setattr(config.urllib.request, "urlopen",
                        lambda req, timeout=None, context=None: seen.append(req) or "r")
    config.cli_request("issue-log", "/x")
    assert seen[0].get_header("X-watchdog-token") is None
    assert seen[0].get_method() == "GET"
