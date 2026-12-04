"""팀 콘솔 P3 Task 6 — 콘솔 진입 게이트: 팀 모드는 GET 포함 모든 요청에 로그인(이슈 #1157).

진짜 소켓의 콘솔을 쿠키 없이 훑는다. 열린 것은 `/login`·`/auth/github/start`·`/auth/github/callback`·정적 자원
(`/assets/…`)뿐이다. 개인 모드는 게이트를 안 탄다 — 같은 순회가 라우트 골든과 같은 코드를 낸다.
"""
import json
import os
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
import tracker
import ui
from helpers import LiveConsole
from test_route_characterization import (ALLOW, GET_PATHS, GOLDEN, PK, POST_FORM, POST_NEIGHBOURS, POST_RAW,
                                         _request_parts, _with_slash)

TOKEN = "team-gate-token"
OPEN_LOGIN = ("/login", "/auth/github/start", "/auth/github/callback")
FORM_CT = "application/x-www-form-urlencoded"


def _fill(tmpl):
    css = sorted(n for n in ui._ASSETS if n.endswith(".css"))
    return (tmpl.replace("{id}", "7").replace("{pk}", PK).replace("{css}", css[0] if css else "none.css"))


def _is_open(path):
    p = path.split("?", 1)[0]
    return p in OPEN_LOGIN or p.startswith("/assets/")


def _gate_answer(status, headers, body):
    """게이트의 답인가 — 로그인 화면으로 302 이거나 401 JSON."""
    if status == 302:
        return headers.get("location", "").startswith("/login?next=")
    return status == 401


@pytest.fixture
def team_console(monkeypatch):
    """팀 모드 콘솔 — 밖으로 나가는 길(자식 프로세스·남의 소켓)을 막는다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(*a, **kw):
        raise OSError("team gate: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"team gate: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    c = tracker.connect()
    c.close()
    with lc:
        yield lc


def _login(headers=None):
    """멤버 한 명을 만들고 로그인 세션 쿠키 헤더를 낸다."""
    c = tracker.connect()
    try:
        uid = people.add(c, "alice", role="member")
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    return {**(headers or {}), "Cookie": f"{auth.COOKIE}={cookie}"}, csrf, uid


# ── 팀 모드: 로그인 없이는 닫힌다 ───────────────────────────────────────────

def test_team_every_get_route_needs_login(team_console):
    paths = [_fill(p) for p in GET_PATHS]
    # 표 행(정확·접두)도 훑는다 — 플러그인(edgesquare)이 실렸으면 그 행까지. 술어 행은 위 목록이 덮는다.
    for r in console.GET_ROUTES.routes():
        if r.kind == "exact":
            paths.append(r.pattern)
        elif r.kind == "prefix":
            paths.append(r.pattern + "x")
    paths += ["/db", "/db/q", "/login-anything", "/assetsX", "/assets", "/auth/github/started",
              "/auth/github/callbackx", "/Login", "/login/", "/auth/github", "/x/../login"]
    seen = set()
    for path in paths:
        if path in seen:
            continue
        seen.add(path)
        status, headers, body = team_console.request("GET", path)
        if _is_open(path):
            assert not _gate_answer(status, headers, body), (path, status, headers)
        else:
            assert _gate_answer(status, headers, body), (path, status, headers.get("location"))
            if path.startswith(("/api/", "/fragment/")):
                assert status == 401, path
                assert json.loads(body) == {"error": "로그인 필요"}, path
                assert headers["content-type"].startswith("application/json"), path
            else:
                assert status == 302 and headers["location"].startswith("/login?next="), path
                assert "set-cookie" not in headers, path


def test_team_open_paths_answer_without_login(team_console):
    status, _h, body = team_console.request("GET", "/login")
    assert status == 200 and "/auth/github/start" in body
    status, h, _ = team_console.request("GET", "/auth/github/start")
    assert status == 302 and h["location"] == "/login?err=github"          # 클라이언트 ID 가 없으니 로그인 화면으로
    status, _h, _ = team_console.request("GET", "/auth/github/callback?code=x&state=y")
    assert status == 403                                                    # state 불일치 — 게이트가 아니라 콜백이 답한다
    css = sorted(n for n in ui._ASSETS if n.endswith(".css"))[0]
    status, _h, _ = team_console.request("GET", "/assets/" + css)
    assert status == 200
    status, _h, _ = team_console.request("GET", "/assets/no-such.css")
    assert status == 404                                                    # 열린 길이 받아 없다고 답한다


@pytest.mark.parametrize("path", ["/login-anything", "/loginx", "/assetsX", "/assets", "/auth/github/startx",
                                  "/auth/github/callback/", "/auth/github", "/Login", "/login/"])
def test_team_near_miss_paths_stay_gated(team_console, path):
    status, headers, body = team_console.request("GET", path)
    assert _gate_answer(status, headers, body), (path, status)


def test_team_post_open_paths_are_get_only(team_console):
    """로그인 셋·자산은 GET 만 연다 — 같은 경로의 POST 는 닫혀 있다."""
    for path in ("/login", "/auth/github/start", "/auth/github/callback", "/assets/x.css"):
        status, _h, _b = team_console.request("POST", path, {"Content-Type": FORM_CT}, b"x=1")
        assert status == 401, path


def test_team_redirect_carries_the_original_path_quoted(team_console):
    status, h, _ = team_console.request("GET", "/issues/7?state=open&q=a%20b")
    assert status == 302
    loc = urllib.parse.urlsplit(h["location"])
    assert loc.path == "/login"
    assert urllib.parse.parse_qs(loc.query) == {"next": ["/issues/7?state=open&q=a%20b"]}
    # 다시 로그인 화면으로 가도 그 next 가 안전 검사를 통과해 단추에 실린다
    assert auth.safe_next(urllib.parse.parse_qs(loc.query)["next"][0]) == "/issues/7?state=open&q=a%20b"


def test_team_redirect_location_has_base_path_prefix(team_console, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    status, h, _ = team_console.request("GET", "/issues")
    assert status == 302 and h["location"] == "/watchdog/login?next=%2Fissues"


def test_team_hostile_next_cannot_inject_headers(team_console):
    status, h, _ = team_console.request("GET", "/issues?x=%0d%0aSet-Cookie:%20a=b")
    assert status == 302
    assert "set-cookie" not in h
    assert "\r" not in h["location"] and "\n" not in h["location"]


def test_team_post_without_login_401(team_console):
    paths = _with_slash(POST_RAW + POST_FORM) + POST_NEIGHBOURS + ["/db/q", "/logout"]
    seen = set()
    for tmpl in paths:
        if tmpl in seen:
            continue
        seen.add(tmpl)
        path = _fill(tmpl)
        for mode in ("anon", "huge"):                      # 본문 상한 초과(413)도 로그인이 먼저다
            headers, body = _request_parts("POST", path, mode)
            status, rh, text = team_console.request("POST", path, headers, body)
            assert status == 401, (path, mode, status)
            assert rh["content-type"].split(";")[0] in ("text/html", "text/plain", "application/json"), path
            assert "로그인 필요" in text, (path, mode)


def test_team_post_401_follows_the_route_response_kind(team_console):
    status, h, body = team_console.request("POST", "/api/issues", {"Content-Type": FORM_CT}, b"x=1")
    assert status == 401 and h["content-type"].startswith("application/json")
    assert json.loads(body) == {"error": "로그인 필요"}
    status, h, body = team_console.request("POST", "/issues/7/close", {"Content-Type": FORM_CT}, b"x=1")
    assert status == 401 and h["content-type"].startswith("text/plain") and body == "로그인 필요"
    status, h, body = team_console.request("POST", "/issues/7/state", {"Content-Type": FORM_CT}, b"x=1")
    assert status == 401 and h["content-type"].startswith("text/html")


def test_team_shared_token_opens_nothing(team_console):
    """공유 토큰은 팀 모드에서 아무것도 열지 않는다 — GET·POST 모두."""
    h = {"X-Watchdog-Token": TOKEN}
    status, rh, body = team_console.request("GET", "/api/issues", h)
    assert status == 401
    status, rh, body = team_console.request("POST", "/issues/7/close", {**h, "Content-Type": FORM_CT}, b"token=" + TOKEN.encode())
    assert status == 401


def test_team_garbage_or_unknown_session_cookie_is_denied(team_console):
    for cookie in (f"{auth.COOKIE}=wds_nope", f"{auth.COOKIE}=", "x=1", f"{auth.COOKIE}=" + "A" * 4000):
        status, h, _ = team_console.request("GET", "/issues", {"Cookie": cookie})
        assert status == 302 and h["location"].startswith("/login?next="), cookie


def test_team_forwarded_for_gives_no_identity(team_console):
    status, h, _ = team_console.request("GET", "/issues", {"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1"})
    assert status == 302


def test_team_gate_uses_no_full_connect(team_console, monkeypatch):
    """요청마다 스키마·이관·씨앗을 다시 돌리는 전체 connect 를 게이트가 열지 않는다."""
    real = tracker.connect

    def _boom(*a, **k):
        raise AssertionError("게이트가 tracker.connect 를 열었다")
    monkeypatch.setattr(tracker, "connect", _boom)
    status, _h, _b = team_console.request("GET", "/issues")
    assert status == 302
    headers, _csrf, _uid = _login_with(real)
    status, _h, _b = team_console.request("GET", "/api/no-such", headers)
    assert status != 401


def _login_with(connect):
    c = connect()
    try:
        uid = people.add(c, "bob", role="member")
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    return {"Cookie": f"{auth.COOKIE}={cookie}"}, csrf, uid


# ── 로그인한 사람은 지나간다 ────────────────────────────────────────────────

def test_logged_in_member_gets_200(team_console):
    headers, _csrf, _uid = _login()
    status, _h, body = team_console.request("GET", "/issues", headers)
    assert status == 200 and "<title>" in body


def test_logged_in_member_sees_api_without_401(team_console):
    headers, _csrf, _uid = _login()
    status, _h, _b = team_console.request("GET", "/api/issues", headers)
    assert status != 401                                  # 게이트는 지났다(라우트 쪽 토큰 검사는 다음 태스크 몫)


def test_disabled_member_is_denied(team_console):
    headers, _csrf, uid = _login()
    c = tracker.connect()
    try:
        c.execute("UPDATE user SET disabled=1 WHERE id=?", (uid,))
        c.commit()
    finally:
        c.close()
    status, h, _ = team_console.request("GET", "/issues", headers)
    assert status == 302 and h["location"].startswith("/login?next=")


def test_team_logout_after_login_reaches_the_handler(team_console):
    """게이트가 심은 주체로 쿠키 세션 CSRF 를 대조한다 — 로그아웃이 따로 주체를 안 심는다."""
    headers, csrf, _uid = _login()
    status, h, _ = team_console.request(
        "POST", "/logout", {**headers, "Content-Type": FORM_CT}, ("token=" + csrf).encode())
    assert status == 302 and h["location"] == "/login"
    status, _h, _ = team_console.request("GET", "/issues", headers)
    assert status == 302                                   # 세션이 지워졌다


def test_team_principal_does_not_leak_between_requests(team_console):
    headers, _csrf, _uid = _login()
    assert team_console.request("GET", "/issues", headers)[0] == 200
    assert team_console.request("GET", "/issues")[0] == 302
    assert auth.current() == auth.ANON                    # 서버 스레드의 바인딩은 끝났다(이 스레드는 원래 비었다)


# ── 개인 모드는 게이트를 안 탄다 ────────────────────────────────────────────

def test_personal_gate_untouched(monkeypatch):
    """개인 모드: GET 은 지금처럼 무인증이고, 같은 순회가 라우트 골든과 같은 코드를 낸다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(*a, **kw):
        raise OSError("team gate: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    golden = json.loads(GOLDEN.read_text())["cases"]
    c = tracker.connect()
    c.close()
    skip = ("/", "/infra", "/infra/", "/claude-run")      # 밖 연결을 부를 수 있는 화면은 골든 그물이 따로 잰다
    with LiveConsole() as lc:
        checked = 0
        for tmpl in GET_PATHS:
            if tmpl in skip or "{" in tmpl:
                continue
            want = golden.get(f"GET {tmpl} [anon]")
            if want is None:
                continue
            status, headers, _body = lc.request("GET", tmpl)
            expect = ALLOW.get(f"GET {tmpl} [anon]", ("", want))[1].get("status", want["status"])
            assert status == expect, (tmpl, status, expect)
            assert not headers.get("location", "").startswith("/login"), tmpl
            checked += 1
        assert checked > 40
        for tmpl in ("/login", "/auth/github/start", "/auth/github/callback"):
            assert lc.request("GET", tmpl)[0] == 404, tmpl        # 개인 모드엔 로그인 길이 없다


def test_personal_mode_opens_no_db_for_the_principal(monkeypatch):
    """개인 모드 요청은 주체를 묻는 코드가 없으면 DB 를 따로 열지 않는다(늦게 풀기)."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    calls = []
    real = auth.resolve
    monkeypatch.setattr(auth, "resolve", lambda *a, **k: calls.append(1) or real(*a, **k))
    auth.bind_request({})
    try:
        assert calls == []
        auth.current()
        assert calls == [1]
    finally:
        auth.clear()
