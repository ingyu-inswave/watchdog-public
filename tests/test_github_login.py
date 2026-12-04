"""팀 콘솔 P3 Task 5 — GitHub 로그인 웹 흐름(이슈 #1157).

`/login` · `/auth/github/start` · `/auth/github/callback` · `POST /logout` 을 진짜 소켓의 콘솔로 지나가며 잰다.
GitHub 는 가짜 `urlopen` 으로 대신한다 — 네트워크 0. 비밀값 파일은 tmp 파일이고 라이브 `~/.watchdog/` 는 안 건드린다.
"""
import http.client
import io
import json
import os
import sys
import urllib.error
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

# 접두를 잘라 쓴다 — 저장소 비밀값 스캐너(secret-scrub)가 토큰 꼴 글자를 가리지 않게
TOKEN_TEXT = "gh" + "o_" + "SUPERSECRETACCESSTOKEN0123456789"
APP_SECRET = "app-secret-from-0600-file"
OPS = "https://ops.example.test/watchdog"
REAL_EXCHANGE = auth.github_exchange


class _Resp:
    def __init__(self, obj):
        self._b = json.dumps(obj).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeGitHub:
    """`urlopen` 대역 — 토큰 교환(POST)과 `/user`(GET)를 흉내 내고 요청을 기록한다."""

    def __init__(self):
        self.user = {"id": 101, "login": "alice", "name": "Alice A"}
        self.fail_status = None          # 정수면 토큰 교환이 그 상태로 실패
        self.token_reply = {"access_token": TOKEN_TEXT, "token_type": "bearer"}
        self.calls = []

    def urlopen(self, req, timeout=None):
        url = req.full_url
        self.calls.append((req.get_method(), url, dict(req.header_items()),
                           (req.data or b"").decode()))
        if self.fail_status:
            raise urllib.error.HTTPError(url, self.fail_status, "boom", {}, io.BytesIO(b"{}"))
        if url.startswith("https://github.com/login/oauth/access_token"):
            return _Resp(self.token_reply)
        if url == "https://api.github.com/user":
            return _Resp(self.user)
        raise AssertionError(f"뜻밖의 주소: {url}")


@pytest.fixture
def gh(monkeypatch, tmp_path):
    secret = tmp_path / "github-login-secret"
    secret.write_text(APP_SECRET + "\n")
    os.chmod(secret, 0o600)
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "cid-123", "secret_file": str(secret)})
    monkeypatch.setattr(config, "OPS_SVC_BASE", OPS)
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    fake = FakeGitHub()
    monkeypatch.setattr(auth, "github_exchange",
                        lambda code, redirect_uri: REAL_EXCHANGE(code, redirect_uri, urlopen=fake.urlopen))
    return fake


@pytest.fixture
def db():
    c = tracker.connect()
    yield c
    c.close()


def _call(lc, method, path, headers=None, body=b""):
    """(status, 헤더 목록 [(이름 소문자, 값)], 본문) — Set-Cookie 가 둘이라 dict 로 접지 않는다."""
    port = urllib.parse.urlparse(lc.base).port
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request(method, path, body=body or None, headers=headers or {})
        r = conn.getresponse()
        data = r.read().decode("utf-8", "replace")
        return r.status, [(k.lower(), v) for k, v in r.getheaders()], data
    finally:
        conn.close()


def _h(headers, name):
    return [v for k, v in headers if k == name]


def _cookie_kv(set_cookie):
    name, _, rest = set_cookie.partition("=")
    return name, rest.split(";", 1)[0]


def _start(lc, next_=None):
    path = "/auth/github/start" + ("?next=" + urllib.parse.quote(next_, safe="") if next_ is not None else "")
    code, hdrs, _ = _call(lc, "GET", path)
    assert code == 302, (code, hdrs)
    oauth = [c for c in _h(hdrs, "set-cookie") if c.startswith("wd_oauth=")]
    assert len(oauth) == 1
    return _h(hdrs, "location")[0], oauth[0]


def _callback(lc, oauth_cookie, *, code="the-code", state=None, extra_cookie=""):
    """시작 단계 쿠키로 콜백을 친다. state 를 안 주면 쿠키 안의 올바른 state 를 쓴다."""
    _, val = _cookie_kv(oauth_cookie)
    if state is None:
        state = urllib.parse.unquote(val).split("|", 1)[0]
    q = urllib.parse.urlencode({"code": code, "state": state})
    return _call(lc, "GET", "/auth/github/callback?" + q,
                 {"Cookie": f"wd_oauth={val}" + extra_cookie})


def _dump(db):
    return "\n".join(db.iterdump())


# ── safe_next ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw", [
    "//evil.example", "https://evil", "/\\evil", "\\evil", "http:/evil", "javascript:alert(1)",
    "/\tevil", "/x\r\nSet-Cookie: a=b", "/x\nfoo", "/a\x00b", "/a b", "/a\x7fb", "/é",
    "", None, "issues", "?x=1", "/ /evil", "/a\\b",
])
def test_safe_next_rejects_to_issues(raw):
    assert auth.safe_next(raw) == "/issues"


@pytest.mark.parametrize("raw", ["/issues", "/issues/7", "/issues?state=open&x=1", "/", "/a/b%20c?d=e#f"])
def test_safe_next_keeps_app_paths(raw):
    assert auth.safe_next(raw) == raw


@pytest.mark.parametrize("raw", [
    "/..", "/../x", "/../phish/", "/a/../x", "/a/..", "/./x", "/a/./b", "/.",
    "/%2e%2e/x", "/%2E%2E/x", "/%2e./x", "/.%2e/x", "/a/%2E./x", "/a/%2e%2E/x", "/%2e/x", "/a/%2E",
    "/a/../x?y=1", "/a/%2e%2e?y=1", "/a/..#f",
])
def test_safe_next_rejects_dot_segments(raw):
    """점 마디(`.`·`..`·퍼센트 변형)는 `Location: /watchdog/../x` 로 접두 밖에 닿는다(최종 리뷰 I1)."""
    assert auth.safe_next(raw) == "/issues"


@pytest.mark.parametrize("raw", [
    "/code/r/main/blob/.github/x", "/a/..foo/b", "/a/foo../b", "/.github", "/a/.hidden?x=1", "/a/b.c/d",
    "/a?x=/../y", "/a?next=/%2e%2e/y", "/a#/../f", "/a/%252e%252e/b", "/a/%2e%2efoo", "/a/...",
])
def test_safe_next_keeps_dot_file_segments(raw):
    """마디 전체가 점 하나·둘일 때만 거절한다 — 점 파일 경로와 쿼리·조각 속 `..` 은 통과."""
    assert auth.safe_next(raw) == raw


# ── 개인 모드는 라우트가 없다 ───────────────────────────────────────────────

def test_personal_mode_has_no_login_routes(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    with LiveConsole() as lc:
        for path in ("/login", "/auth/github/start", "/auth/github/callback?code=x&state=y"):
            assert _call(lc, "GET", path)[0] == 404, path
        for path in ("/logout",):
            assert _call(lc, "POST", path, {"Content-Type": "application/x-www-form-urlencoded"},
                         b"token=x")[0] == 404, path


# ── authorize URL ───────────────────────────────────────────────────────────

def test_authorize_url_has_client_id_redirect_state_and_no_scope(gh):
    url = auth.github_authorize_url("st-1", OPS + "/auth/github/callback")
    p = urllib.parse.urlsplit(url)
    assert (p.scheme, p.netloc, p.path) == ("https", "github.com", "/login/oauth/authorize")
    q = urllib.parse.parse_qs(p.query)
    assert q == {"client_id": ["cid-123"], "redirect_uri": [OPS + "/auth/github/callback"],
                 "state": ["st-1"]}


# ── /login ──────────────────────────────────────────────────────────────────

def test_login_page_shows_one_button_and_reason(gh):
    with LiveConsole() as lc:
        code, hdrs, body = _call(lc, "GET", "/login")
        code_na, _, body_na = _call(lc, "GET", "/login?err=not-allowed")
        code_gh, _, body_gh = _call(lc, "GET", "/login?err=github")
        _, _, body_junk = _call(lc, "GET", "/login?err=%3Cb%3E")
    assert code == code_na == code_gh == 200
    assert "/auth/github/start" in body and body.count("/auth/github/start") == 1
    assert "허용 목록" in body_na and "허용 목록" not in body
    assert "GitHub" in body_gh and "다시" in body_gh
    assert "<b>" not in body_junk                       # 모르는 사유는 글로 안 찍는다
    assert "no-store" in " ".join(_h(hdrs, "cache-control"))


def test_login_page_next_is_filtered_before_reaching_the_button(gh):
    with LiveConsole() as lc:
        _, _, body = _call(lc, "GET", "/login?next=" + urllib.parse.quote("//evil.example"))
        _, _, ok = _call(lc, "GET", "/login?next=" + urllib.parse.quote("/issues/7"))
    assert "evil.example" not in body
    assert "next=%2Fissues%2F7" in ok


# ── start ───────────────────────────────────────────────────────────────────

def test_start_sets_short_cookie_and_redirects_to_github(gh):
    with LiveConsole() as lc:
        loc, cookie = _start(lc, "/issues/7")
    p = urllib.parse.urlsplit(loc)
    q = urllib.parse.parse_qs(p.query)
    assert (p.scheme, p.netloc, p.path) == ("https", "github.com", "/login/oauth/authorize")
    assert q["client_id"] == ["cid-123"] and q["redirect_uri"] == [OPS + "/auth/github/callback"]
    assert "scope" not in q
    state = q["state"][0]
    assert len(state) >= 43                              # 32 바이트 → urlsafe 43자
    name, val = _cookie_kv(cookie)
    assert urllib.parse.unquote(val) == f"{state}|/issues/7"
    for attr in ("Max-Age=600", "HttpOnly", "Path=/", "SameSite=Lax"):
        assert attr in cookie, cookie
    assert "Secure" not in cookie


def test_start_cookie_carries_secure_and_prefix_path_from_config(gh, monkeypatch):
    monkeypatch.setattr(config, "COOKIE_SECURE", True)
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    with LiveConsole() as lc:
        _, cookie = _start(lc)
    assert "Secure" in cookie and "Path=/watchdog/;" in cookie


def test_start_states_differ_and_bad_next_falls_back(gh):
    with LiveConsole() as lc:
        loc1, c1 = _start(lc, "//evil.example")
        loc2, c2 = _start(lc, None)
    s1 = urllib.parse.parse_qs(urllib.parse.urlsplit(loc1).query)["state"][0]
    s2 = urllib.parse.parse_qs(urllib.parse.urlsplit(loc2).query)["state"][0]
    assert s1 != s2
    assert urllib.parse.unquote(_cookie_kv(c1)[1]) == f"{s1}|/issues"


def test_start_without_client_id_goes_back_to_login_with_github_error(gh, monkeypatch):
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    with LiveConsole() as lc:
        code, hdrs, _ = _call(lc, "GET", "/auth/github/start")
    assert code == 302 and _h(hdrs, "location") == ["/login?err=github"]
    assert not [c for c in _h(hdrs, "set-cookie") if c.startswith("wd_oauth=")]


# ── callback: 정상 흐름 ─────────────────────────────────────────────────────

def test_happy_path_sets_session_cookie_clears_oauth_and_redirects_to_next(gh, db):
    uid = people.add(db, "alice", role="member")
    with LiveConsole() as lc:
        _, oauth = _start(lc, "/issues/7?x=1")
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/issues/7?x=1"]
    cookies = _h(hdrs, "set-cookie")
    assert len(cookies) == 2
    sess = [c for c in cookies if c.startswith("wd_session=")][0]
    gone = [c for c in cookies if c.startswith("wd_oauth=")][0]
    assert "HttpOnly" in sess and "Path=/" in sess and "Max-Age" not in sess
    assert "Max-Age=0" in gone
    value = _cookie_kv(sess)[1]
    assert value.startswith(auth.SESSION_PREFIX)
    # 세션이 진짜로 서 있다 — 쿠키로 풀면 그 사람이다
    p = auth.resolve({"Cookie": f"wd_session={value}"}, conn=db)
    assert (p.user_id, p.via, p.role) == (uid, "cookie", "member")
    row = people.get(db, uid)
    assert row["github_id"] == 101 and row["github_login"] == "alice" and row["last_login"]
    # 토큰 교환 요청의 모양
    methods = [(m, u) for m, u, _, _ in gh.calls]
    assert methods == [("POST", "https://github.com/login/oauth/access_token"),
                       ("GET", "https://api.github.com/user")]
    post = gh.calls[0]
    assert "application/json" in post[2].get("Accept", "")
    form = urllib.parse.parse_qs(post[3])
    assert form["client_id"] == ["cid-123"] and form["client_secret"] == [APP_SECRET]
    assert form["code"] == ["the-code"] and form["redirect_uri"] == [OPS + "/auth/github/callback"]
    assert gh.calls[1][2].get("Authorization") == f"Bearer {TOKEN_TEXT}"


def test_happy_path_honours_base_path_in_location_and_cookie_path(gh, db, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    people.add(db, "alice")
    with LiveConsole() as lc:
        _, oauth = _start(lc, "/issues/7")
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/watchdog/issues/7"]
    assert all("Path=/watchdog/;" in c for c in _h(hdrs, "set-cookie"))


def test_next_containing_scheme_text_still_gets_base_path_prefix(gh, db, monkeypatch):
    """리뷰 I1 — 경로 안의 `://` 가 `ui.url()` 을 건너뛰게 하지 않는다."""
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    people.add(db, "alice")
    with LiveConsole() as lc:
        _, oauth = _start(lc, "/issues?q=https://x")
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/watchdog/issues?q=https://x"]


def test_first_login_by_login_only_binds_numeric_id(gh, db):
    uid = people.add(db, "Alice")                       # 대소문자 달라도 아이디로 찾는다
    assert people.get(db, uid)["github_id"] is None
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, _, _ = _callback(lc, oauth)
    assert code == 302
    assert people.get(db, uid)["github_id"] == 101


def test_renamed_login_is_refreshed_for_bound_row(gh, db):
    uid = people.add(db, "oldname")
    people.bind_github(db, uid, 101, "oldname")
    gh.user = {"id": 101, "login": "newname", "name": "N"}
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/issues"]
    assert people.get(db, uid)["github_login"] == "newname"


# ── callback: state·쿠키 ────────────────────────────────────────────────────

def test_state_mismatch_is_403_and_no_session(gh, db):
    people.add(db, "alice")
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth, state="not-the-state")
    assert code == 403
    assert not [c for c in _h(hdrs, "set-cookie") if c.startswith("wd_session=")]
    assert gh.calls == []                                # GitHub 는 부르지도 않는다
    assert db.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 0


def test_missing_oauth_cookie_is_403(gh, db):
    people.add(db, "alice")
    with LiveConsole() as lc:
        code, hdrs, _ = _call(lc, "GET", "/auth/github/callback?code=c&state=s")
        code_empty, _, _ = _call(lc, "GET", "/auth/github/callback?code=c&state=",
                                 {"Cookie": "wd_oauth="})
    assert code == 403 and code_empty == 403
    assert gh.calls == []


def test_empty_state_never_matches_empty_cookie_state(gh):
    with LiveConsole() as lc:
        code, _, _ = _call(lc, "GET", "/auth/github/callback?code=c&state=",
                           {"Cookie": "wd_oauth=|/issues"})
    assert code == 403 and gh.calls == []


def test_callback_cookie_next_is_filtered_again(gh, db):
    """쿠키는 클라이언트가 쥔다 — 콜백이 `next` 를 다시 거른다. 첫 `|` 에서만 쪼갠다."""
    people.add(db, "alice")
    state = "forged-state"
    for forged in ("//evil.example", "/\\evil", "/x\r\nSet-Cookie: a=b", "https://evil"):
        cookie = urllib.parse.quote(f"{state}|{forged}", safe="")
        with LiveConsole() as lc:
            code, hdrs, _ = _call(lc, "GET", f"/auth/github/callback?code=c&state={state}",
                                  {"Cookie": f"wd_oauth={cookie}"})
        assert code == 302 and _h(hdrs, "location") == ["/issues"], forged
    # 다음 부분에 `|` 가 들어 있어도 state 는 첫 `|` 앞이다
    cookie = urllib.parse.quote(f"{state}|/issues?a=b|c", safe="")
    with LiveConsole() as lc:
        code, hdrs, _ = _call(lc, "GET", f"/auth/github/callback?code=c&state={state}",
                              {"Cookie": f"wd_oauth={cookie}"})
    assert code == 302 and _h(hdrs, "location") == ["/issues?a=b|c"]


# ── callback: 허용 목록 ─────────────────────────────────────────────────────

def test_unlisted_account_is_not_allowed_and_no_row_added(gh, db, tmp_path):
    before = db.execute("SELECT COUNT(*) FROM user").fetchone()[0]
    gh.user = {"id": 777, "login": "mallory", "name": "M"}
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/login?err=not-allowed"]
    assert not [c for c in _h(hdrs, "set-cookie") if c.startswith("wd_session=")]
    assert [c for c in _h(hdrs, "set-cookie") if c.startswith("wd_oauth=") and "Max-Age=0" in c]
    assert db.execute("SELECT COUNT(*) FROM user").fetchone()[0] == before
    assert db.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 0
    log = open(console.OPS_LOG).read()
    assert "mallory" in log                              # 누가 시도했는지 아이디만
    assert "the-code" not in log and TOKEN_TEXT not in log


def test_disabled_person_is_rejected(gh, db):
    uid = people.add(db, "alice")
    people.set_disabled(db, uid, True)
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/login?err=not-allowed"]
    assert db.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 0
    assert people.get(db, uid)["last_login"] in (None, "")


def test_login_name_taken_by_someone_else_numeric_id_is_not_handed_over(gh, db):
    """아이디만 같고 숫자 id 가 다른(남이 넘겨받은) 계정은 이미 묶인 행을 못 얻는다."""
    uid = people.add(db, "alice")
    people.bind_github(db, uid, 55, "alice")
    gh.user = {"id": 101, "login": "alice", "name": "impostor"}
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/login?err=not-allowed"]
    assert people.get(db, uid)["github_id"] == 55


def test_bind_conflict_is_not_allowed_and_keeps_original_binding(gh, db, monkeypatch):
    """R16 — 묶는 중 ValueError 는 not-allowed 다(숫자 id 로 찾은 행이 아니라 아이디로 찾은 행이 충돌)."""
    uid = people.add(db, "alice")
    monkeypatch.setattr(people, "bind_github",
                        lambda *a, **k: (_ for _ in ()).throw(ValueError("충돌")))
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/login?err=not-allowed"]
    assert db.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 0
    assert people.get(db, uid)["github_id"] is None


# ── callback: GitHub 쪽 실패 ────────────────────────────────────────────────

def test_github_500_goes_back_to_login_with_github_error(gh, db):
    people.add(db, "alice")
    gh.fail_status = 500
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/login?err=github"]
    assert not [c for c in _h(hdrs, "set-cookie") if c.startswith("wd_session=")]
    assert db.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 0


@pytest.mark.parametrize("reply", [
    {"error": "bad_verification_code"}, {}, {"access_token": ""}, {"access_token": 5},
])
def test_token_exchange_without_access_token_is_github_error(gh, db, reply):
    people.add(db, "alice")
    gh.token_reply = reply
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/login?err=github"]


@pytest.mark.parametrize("user", [
    {}, {"id": "101", "login": "alice"}, {"id": True, "login": "alice"}, {"id": 101, "login": ""},
    {"id": 101}, [1, 2],
])
def test_malformed_user_reply_is_github_error(gh, db, user):
    people.add(db, "alice")
    gh.user = user
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/login?err=github"]
    assert db.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 0


def test_missing_secret_file_is_github_error(gh, db, monkeypatch, tmp_path):
    people.add(db, "alice")
    monkeypatch.setattr(config, "GITHUB_LOGIN",
                        {"client_id": "cid-123", "secret_file": str(tmp_path / "nope")})
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth)
    assert code == 302 and _h(hdrs, "location") == ["/login?err=github"]
    assert gh.calls == []


def test_user_denied_at_github_is_github_error_after_state_check(gh):
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        _, val = _cookie_kv(oauth)
        state = urllib.parse.unquote(val).split("|", 1)[0]
        code, hdrs, _ = _call(lc, "GET", f"/auth/github/callback?error=access_denied&state={state}",
                              {"Cookie": f"wd_oauth={val}"})
        bad, _, _ = _call(lc, "GET", "/auth/github/callback?error=access_denied&state=zzz",
                          {"Cookie": f"wd_oauth={val}"})
    assert code == 302 and _h(hdrs, "location") == ["/login?err=github"]
    assert bad == 403 and gh.calls == []


# ── 토큰 비보관 ─────────────────────────────────────────────────────────────

def test_access_token_text_is_nowhere(gh, db, capfd):
    people.add(db, "alice")
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, body = _callback(lc, oauth)
        gh.user = {"id": 9, "login": "mallory", "name": ""}
        _, oauth2 = _start(lc)
        _, hdrs2, body2 = _callback(lc, oauth2)
        gh.fail_status = 500
        _, oauth3 = _start(lc)
        _, hdrs3, body3 = _callback(lc, oauth3)
    assert code == 302
    out, err = capfd.readouterr()
    haystacks = [_dump(db), open(console.OPS_LOG).read(), out, err, body, body2, body3,
                 repr(hdrs), repr(hdrs2), repr(hdrs3)]
    for h in haystacks:
        assert TOKEN_TEXT not in h
        assert APP_SECRET not in h
    assert "the-code" not in haystacks[1] and "the-code" not in _dump(db)


def test_github_exchange_returns_only_id_login_name(gh):
    got = REAL_EXCHANGE("c", OPS + "/auth/github/callback", urlopen=gh.urlopen)
    assert got == {"id": 101, "login": "alice", "name": "Alice A"}


# ── POST /logout ────────────────────────────────────────────────────────────

def _login(lc, db, gh_obj=None):
    _, oauth = _start(lc)
    code, hdrs, _ = _callback(lc, oauth)
    assert code == 302
    sess = [c for c in _h(hdrs, "set-cookie") if c.startswith("wd_session=")][0]
    return _cookie_kv(sess)[1]


def _post_logout(lc, cookie, token):
    body = urllib.parse.urlencode({"token": token}).encode() if token is not None else b""
    return _call(lc, "POST", "/logout",
                 {"Content-Type": "application/x-www-form-urlencoded",
                  **({"Cookie": f"wd_session={cookie}"} if cookie else {})}, body)


def test_logout_with_csrf_ends_session_clears_cookie_and_redirects(gh, db):
    people.add(db, "alice")
    with LiveConsole() as lc:
        cookie = _login(lc, db)
        csrf = auth.resolve({"Cookie": f"wd_session={cookie}"}, conn=db).csrf
        code, hdrs, _ = _post_logout(lc, cookie, csrf)
    assert code == 302 and _h(hdrs, "location") == ["/login"]
    gone = [c for c in _h(hdrs, "set-cookie") if c.startswith("wd_session=")]
    assert gone and "Max-Age=0" in gone[0]
    assert db.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 0
    assert auth.resolve({"Cookie": f"wd_session={cookie}"}, conn=db).via == "none"


def test_logout_without_or_with_wrong_csrf_is_403_and_keeps_session(gh, db):
    people.add(db, "alice")
    with LiveConsole() as lc:
        cookie = _login(lc, db)
        no_token = _post_logout(lc, cookie, None)[0]
        wrong = _post_logout(lc, cookie, "nope")[0]
        shared = _post_logout(lc, cookie, "shared-token-for-tests")[0]
        anon = _post_logout(lc, None, "x")[0]
    # 쿠키 없는 로그아웃은 진입 게이트(Task 6)가 먼저 401 로 막는다 — 로그인 세션이 있는 쪽만 CSRF 로 가려진다
    assert (no_token, wrong, shared, anon) == (403, 403, 403, 401)
    assert db.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 1
    assert auth.resolve({"Cookie": f"wd_session={cookie}"}, conn=db).via == "cookie"


def test_logout_with_base_path_redirects_under_prefix(gh, db, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    people.add(db, "alice")
    with LiveConsole() as lc:
        cookie = _login(lc, db)
        csrf = auth.resolve({"Cookie": f"wd_session={cookie}"}, conn=db).csrf
        code, hdrs, _ = _post_logout(lc, cookie, csrf)
    assert code == 302 and _h(hdrs, "location") == ["/watchdog/login"]
    assert "Path=/watchdog/;" in _h(hdrs, "set-cookie")[0]
