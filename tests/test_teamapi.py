"""콘솔 쪽 팀 서버 연결(이슈 #2294 판 B 작업 7, 2.5) — `teamapi.py` 와 `watchdog team check`.

서버는 루프백 빈 포트에 이 프로세스 안에서 띄운다(`tests/server_api_fixture.Running` — 사람 alice·bob 과 토큰). 콘솔 쪽은
임시 사이트 파일(`[team] url`·`token_file`)만 본다. `check` 는 하위 프로세스로 `bin/watchdog team check` 를 쳐서 하위 명령
잡기까지 잰다. 실패 셋(토큰 없음·401·못 닿음)은 안내 글이 **무엇을 고칠지**를 말하는지 본다."""
import os
import socket
import subprocess
import sys
import threading
import time

import pytest

import release
import sitecfg
import team_fixture
import teamapi

from server_api_fixture import Running

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCHDOG = os.path.join(WD, "bin", "watchdog")
_N = release.number()   # 이 트리의 발행 번호 — 원본 트리 0, 발행 트리는 release.json 의 번호(bin/publish 가 시험 전에 찍는다)


@pytest.fixture
def srv():
    r = Running()
    yield r
    r.close()


def _site(tmp_path, monkeypatch, url, token_file=None):
    p = tmp_path / "site.toml"
    lines = ["[team]"]
    if url is not None:
        lines.append(f'url = "{url}"')
    if token_file is not None:
        lines.append(f'token_file = "{token_file}"')
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    return p


def _token(tmp_path, text, mode=0o600):
    p = tmp_path / "team-token"
    p.write_text(text + "\n", encoding="utf-8")
    os.chmod(p, mode)
    return p


def _base(srv):
    return f"http://127.0.0.1:{srv.srv.server_address[1]}"


def _closed_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _run(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update({"HOME": str(tmp_path / "home"), "WATCHDOG_SITE": os.environ["WATCHDOG_SITE"],
                "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ""})
    return subprocess.run([WATCHDOG, "team", *args], capture_output=True, text=True, env=env, timeout=60)


# ── teamapi.call ─────────────────────────────────────────────────────

def test_call_reads_site_and_token_and_sends_version(srv, tmp_path, monkeypatch):
    tok = _token(tmp_path, srv.tokens["alice"])
    _site(tmp_path, monkeypatch, _base(srv) + "/", tok)
    assert teamapi.url() == _base(srv) and teamapi.token_file() == str(tok)
    code, body, h = teamapi.call("GET", "/me")
    assert code == 200 and body["login"] == "alice"
    assert body["version"]["console"] == teamapi.version_header()           # 판 머리가 실렸다
    assert h["x-watchdog-server-version"]                                     # 머리는 소문자 이름
    code, body, _ = teamapi.call("GET", "/changes", query={"after": 0, "limit": 5})
    assert code == 200 and body["after"] == 0


def test_call_posts_json_and_raw(srv, tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, _base(srv), _token(tmp_path, srv.tokens["bob"]))
    code, body, _ = teamapi.call("POST", "/issues", json={"op_id": "t-1", "fields": {"title": "팀 일", "size": "S"},
                                                         "projects": ["team"], "src": {"kind": "cli", "detail": "t"}})
    assert code == 201 and body["issue"]["created_login"] == "bob"
    iid = body["issue"]["id"]
    code, body, _ = teamapi.call("POST", f"/issues/{iid}/files", data=b"abc", ctype="application/octet-stream",
                                 query={"op_id": "t-2", "name": "a.txt"})
    assert code == 201 and body["file"]["bytes"] == 3
    code, raw, h = teamapi.call("GET", f"/files/{body['file']['id']}")
    assert code == 200 and raw == b"abc" and h["x-file-name"] == "a.txt"


def test_call_error_bodies_come_back_as_dicts(srv, tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, _base(srv), tmp_path / "missing")
    code, body, h = teamapi.call("GET", "/me")                                  # 토큰 파일 없음 → 토큰 없이
    assert code == 401 and body["error"] == "no_token" and h["www-authenticate"] == "Bearer"


def test_call_server_500_is_a_server_error_not_net(srv, tmp_path, monkeypatch):
    """서버 안의 뜻밖의 실패는 500 `internal` JSON 으로 온다 — 동기화가 「못 닿음(net)」으로 오인하지 않는다."""
    from server import journal

    def boom(self, *args, **kw):
        raise RuntimeError("뜻밖의 실패")
    _site(tmp_path, monkeypatch, _base(srv), _token(tmp_path, srv.tokens["alice"]))
    iid = srv.api.new_issue()
    monkeypatch.setattr(journal.Journal, "add", boom)
    code, body, h = teamapi.call("POST", f"/issues/{iid}/logs", json={"op_id": "boom-1", "text": "x"})
    assert (code, body["error"]) == (500, "internal") and h["x-watchdog-server-version"]


def test_call_unreachable_is_code_zero_net(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, f"http://127.0.0.1:{_closed_port()}")
    code, body, h = teamapi.call("GET", "/me", timeout=5)
    assert code == 0 and body["error"] == "net" and body["message"] and h == {}


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_call_connect_is_capped_at_two_seconds(tmp_path, monkeypatch, scheme):
    """연결은 요청의 기다림 상한과 따로 2초에서 끊는다(spec 3.5 「연결 2초」, 최종 리뷰 I2) — 닿지 않는 주소에 30초짜리 본문
    요청을 해도 연결에서 2초 남짓에 코드 0 으로 돌아온다."""
    seen, me, real = [], threading.get_ident(), socket.create_connection

    def stuck(addr, timeout=None, *a, **kw):              # 응답 없는 주소로 가는 연결 — 상한까지 매달린다
        if threading.get_ident() != me:                  # 앞 시험이 남긴 스레드의 연결 — 이 시험의 것이 아니다(이슈 #20747)
            return real(addr, timeout, *a, **kw)
        seen.append(timeout)
        time.sleep(timeout if isinstance(timeout, (int, float)) else 10)
        raise TimeoutError("timed out")

    monkeypatch.setattr(socket, "create_connection", stuck)
    _site(tmp_path, monkeypatch, f"{scheme}://127.0.0.1:{_closed_port()}")
    t0 = time.monotonic()
    code, body, _h = teamapi.call("POST", "/issues/1/reports", data=b"x", timeout=30)
    took = time.monotonic() - t0
    assert code == 0 and body["error"] == "net"
    # 상한은 `seen` 이 잰다. 걸린 시간은 30초 기다림과만 가른다 — 2.5초로 재면 바쁜 기계에서 거짓 빨강이 난다(이슈 #20602, 2.58초)
    assert seen == [teamapi.CONNECT_TIMEOUT] == [2] and took < 10, (seen, took)


def test_call_read_waits_its_own_timeout_after_connect(tmp_path, monkeypatch):
    """연결 뒤 읽기는 요청의 상한을 그대로 기다린다 — 연결 상한 2초가 읽기를 자르지 않는다."""
    with team_fixture.HangServer() as s:
        _site(tmp_path, monkeypatch, s.url)
        t0 = time.monotonic()
        code, body, _h = teamapi.call("GET", "/me", timeout=3)
        took = time.monotonic() - t0
    assert code == 0 and body["error"] == "net"
    assert 2.8 <= took <= 4.5, took


def test_call_without_url_is_not_configured(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, None)
    with pytest.raises(teamapi.NotConfigured):
        teamapi.call("GET", "/me")


def test_token_file_default(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, "http://x")
    assert teamapi.token_file() == os.path.expanduser("~/.watchdog/team-token")


# ── watchdog team check ──────────────────────────────────────────────

def test_check_succeeds_against_a_running_server(srv, tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, _base(srv), _token(tmp_path, srv.tokens["alice"]))
    p = _run(tmp_path, "check")
    assert p.returncode == 0, p.stderr
    from server import db
    want = f"서버 {_base(srv)}, 나 alice, 세대 {db.epoch(srv.conn)}, 순번 "
    assert p.stdout.startswith(want) and p.stderr == ""


def test_check_missing_token_file_says_where_to_get_one(srv, tmp_path, monkeypatch):
    missing = tmp_path / "nope" / "team-token"
    _site(tmp_path, monkeypatch, _base(srv), missing)
    p = _run(tmp_path, "check")
    assert p.returncode == 1 and p.stdout == ""
    line = p.stderr.strip()
    assert "연결 토큰 파일이 없다" in line and str(missing) in line
    assert f"{_base(srv)}/token" in line and f"chmod 600 {missing}" in line          # 어디서 받아 어디 둘지


def test_check_garbage_token_says_replace_first_line(srv, tmp_path, monkeypatch):
    tok = _token(tmp_path, "not-a-token")
    _site(tmp_path, monkeypatch, _base(srv), tok)
    rc, lines = teamapi.check()
    assert rc == 1 and "wdc_" in lines[-1] and "첫 줄" in lines[-1] and f"{_base(srv)}/token" in lines[-1]


def test_check_401_says_issue_a_new_token(srv, tmp_path, monkeypatch):
    tok = _token(tmp_path, "wdc_" + "x" * 43)
    _site(tmp_path, monkeypatch, _base(srv), tok)
    p = _run(tmp_path, "check")
    assert p.returncode == 1
    line = p.stderr.strip()
    assert "받지 않는다" in line and "bad_token" in line
    assert f"{_base(srv)}/token" in line and f"{tok} 첫 줄을 바꿔라" in line


def test_check_revoked_token_is_401_guidance(srv, tmp_path, monkeypatch):
    from server import conntoken
    _site(tmp_path, monkeypatch, _base(srv), _token(tmp_path, srv.tokens["alice"]))
    tid = conntoken.lookup(srv.conn, srv.tokens["alice"])["id"]
    uid = conntoken.lookup(srv.conn, srv.tokens["alice"])["user_id"]
    assert conntoken.revoke(srv.conn, uid, tid)
    rc, lines = teamapi.check()
    assert rc == 1 and "폐기됐거나" in lines[-1]


def test_check_unreachable_says_what_to_look_at(tmp_path, monkeypatch):
    base = f"http://127.0.0.1:{_closed_port()}"
    site = _site(tmp_path, monkeypatch, base, _token(tmp_path, "wdc_" + "y" * 43))
    p = _run(tmp_path, "check")
    assert p.returncode == 3                                          # 못 닿음은 3(판 5 결함 6, `bin/team` 머리)
    line = p.stderr.strip()
    assert "\n" not in line and line.startswith(f"팀 서버에 닿지 못했다({base}): ")
    assert "[team] url" in line and str(site) in line and "서버가 떠 있는지" in line


def test_check_without_url_says_which_file(tmp_path, monkeypatch):
    site = _site(tmp_path, monkeypatch, None)
    p = _run(tmp_path, "check")
    assert p.returncode == 1 and str(site) in p.stderr and "[team]" in p.stderr and "url =" in p.stderr


def test_check_wrong_root_is_404_guidance(srv, tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, _base(srv) + "/elsewhere", _token(tmp_path, srv.tokens["alice"]))
    rc, lines = teamapi.check()
    assert rc == 1 and "404" in lines[-1] and "뿌리" in lines[-1]


def test_check_warns_on_loose_token_file(srv, tmp_path, monkeypatch):
    tok = _token(tmp_path, srv.tokens["alice"], mode=0o644)
    _site(tmp_path, monkeypatch, _base(srv), tok)
    rc, lines = teamapi.check()
    assert rc == 0 and lines[0] == f"경고: 연결 토큰 파일 권한이 644 다 — chmod 600 {tok}"
    assert lines[1].startswith("서버 ")


# ── 판 줄(판 D 3.4) — 서버 판만 바꾼다(하위 프로세스 콘솔은 원본 트리의 호환 1, 발행 0) ──────────

def test_check_version_line_ok(srv, tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, _base(srv), _token(tmp_path, srv.tokens["alice"]))
    p = _run(tmp_path, "check")
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip().splitlines()[-1] == f"버전: 이 콘솔 r{_N}(호환 1), 서버 r{_N}(호환 1), 허용 호환 -1 이상 — 맞음"


def test_check_version_line_needs_update(srv, tmp_path, monkeypatch):
    import release
    monkeypatch.setattr(release, "COMPAT", 5)
    _site(tmp_path, monkeypatch, _base(srv), _token(tmp_path, srv.tokens["alice"]))
    p = _run(tmp_path, "check")
    assert p.returncode == 1
    out = (p.stdout + p.stderr).strip().splitlines()
    assert out[-1] == f"버전: 이 콘솔 r{_N}(호환 1), 서버 r{_N}(호환 5), 허용 호환 3 이상 — 갱신 필요"


def test_check_version_line_server_older(srv, tmp_path, monkeypatch):
    import release
    monkeypatch.setattr(release, "COMPAT", 0)
    _site(tmp_path, monkeypatch, _base(srv), _token(tmp_path, srv.tokens["alice"]))
    p = _run(tmp_path, "check")
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip().splitlines()[-1].endswith("— 서버가 옛 버전")


def test_team_is_a_watchdog_subcommand(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, None)
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env["HOME"] = str(tmp_path)
    p = subprocess.run([WATCHDOG, "help"], capture_output=True, text=True, env=env, timeout=30)
    assert "  team\n" in p.stdout
    p = _run(tmp_path, "nope")
    assert p.returncode == 2


def test_teamapi_does_not_load_the_server():
    """콘솔 쪽 클라이언트는 서버와 HTTP 계약으로만 만난다 — `server` 를 싣지 않는다."""
    code = "import sys; sys.path.insert(0, %r); import teamapi; print(any(m == 'server' or m.startswith('server.') " \
           "for m in sys.modules))" % WD
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "WATCHDOG_PLUGIN_PATH": ""})
    assert p.returncode == 0 and p.stdout.strip() == "False", p.stderr
