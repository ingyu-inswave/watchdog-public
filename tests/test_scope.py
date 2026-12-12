"""보는 저장소 낱말과 쿠키, `POST /scope`(이슈 #20179 판 4 작업 1) — 낱말 왕복, 쿠키 글, 요청 들머리의 심기와 지우기.

범위의 표현: 키 하나(등록 키·`repos.NO_REPO`·「안 정함」 빈 글), 「전체」는 None. 잠시 보기(`?repo=`)는 같은 꼴에 「전체」 자리만
`scope.PEEK_ALL` 이다(None 은 「잠시 보기 없음」이라 「전체를 잠시 본다」를 따로 말해야 한다).
"""
import time
import urllib.parse

import pytest

import config
import console
import repos
import scope
import tracker
import ui
from helpers import LiveConsole

TOKEN = "scope-token"


@pytest.fixture
def conn():
    c = tracker.connect()
    for key in ("aa", "bb-vapid"):
        repos.add(c, key, github=f"own/{key}", base="main")
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def clean_scope():
    ui.clear_scope()
    yield
    ui.clear_scope()


# ---------------------------------------------------------------- 낱말 ↔ 키

def test_none_word_is_the_repos_marker():
    assert scope.NONE == repos.NO_REPO


def test_key_pattern_matches_registry_and_peek_all_is_no_key():
    assert scope._KEY_RE.pattern == repos.KEY_RE.pattern
    assert not repos.KEY_RE.match(scope.PEEK_ALL)


@pytest.mark.parametrize("word,key", [("aa", "aa"), ("bb-vapid", "bb-vapid"), ("none", repos.NO_REPO),
                                      ("undecided", ""), ("all", None)])
def test_word_round_trip(conn, word, key):
    assert scope.parse(word, conn) == (True, key)
    assert scope.word_of(key) == word


def test_no_issue_key_has_no_word():
    assert scope.word_of(repos.NO_ISSUE) is None


@pytest.mark.parametrize("word", ["", "zz", "-", "NONE", "ALL", "aa ", None, "a/b", "none;x"])
def test_unknown_word_folds_to_all(conn, word):
    assert scope.parse(word, conn) == (False, None)


def test_removed_key_folds_to_all(conn):
    """등록 표에서 지워진 키(쿠키에 남은 옛 값)는 「전체」로 접힌다 — 모르는 키가 화면을 비우지 않는다."""
    assert scope.parse("aa", conn) == (True, "aa")
    conn.execute("DELETE FROM repo WHERE key=?", ("aa",))
    conn.commit()
    assert scope.parse("aa", conn) == (False, None)


# ---------------------------------------------------------------- 쿠키 글

def test_cookie_name_carries_console_port(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_PORT", 8123)
    assert scope.cookie_name() == "wd_repo_8123"


def test_cookie_header_set(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    assert scope.cookie_header("aa") == "wd_repo_8097=aa; Path=/; HttpOnly; SameSite=Lax; Max-Age=34560000"
    assert scope.cookie_header("") == "wd_repo_8097=undecided; Path=/; HttpOnly; SameSite=Lax; Max-Age=34560000"
    assert scope.cookie_header(repos.NO_REPO).startswith("wd_repo_8097=none; ")


def test_cookie_header_secure_and_prefix(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    monkeypatch.setattr(config, "COOKIE_SECURE", True)
    assert scope.cookie_header("aa") == ("wd_repo_8097=aa; Path=/watchdog/; HttpOnly; SameSite=Lax; Secure;"
                                         " Max-Age=34560000")


def test_cookie_header_all_clears(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "COOKIE_SECURE", True)
    assert scope.cookie_header(None) == "wd_repo_8097=; Path=/; HttpOnly; SameSite=Lax; Secure; Max-Age=0"


def test_cookie_header_refuses_wordless_key():
    with pytest.raises(ValueError):
        scope.cookie_header(repos.NO_ISSUE)


def test_cookie_word_reads_own_port_only(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    h = {"Cookie": "a=1; wd_repo_8098=bb; wd_repo_8097=aa; z=2"}
    assert scope.cookie_word(h) == "aa"
    assert scope.cookie_word({"Cookie": "wd_repo_8098=bb"}) == ""
    assert scope.cookie_word({}) == ""          # 사외 길은 쿠키 머리가 아예 없다


# ---------------------------------------------------------------- 요청 들머리

@pytest.fixture
def port(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)


def test_entry_without_cookie_or_query_is_all_and_opens_no_db(port):
    def boom():
        raise AssertionError("쿠키도 질의도 없으면 DB 를 열지 않는다")
    assert scope.entry({}, "", connect=boom) == (None, None)


def test_entry_reads_cookie(port, conn):
    assert scope.entry({"Cookie": "wd_repo_8097=aa"}, "") == ("aa", None)
    assert scope.entry({"Cookie": "wd_repo_8097=undecided"}, "") == ("", None)
    assert scope.entry({"Cookie": "wd_repo_8097=none"}, "") == (repos.NO_REPO, None)


def test_entry_unknown_cookie_is_all(port, conn):
    assert scope.entry({"Cookie": "wd_repo_8097=gone"}, "") == (None, None)
    assert scope.entry({"Cookie": "wd_repo_8097=-"}, "") == (None, None)
    assert scope.entry({"Cookie": "wd_repo_8097="}, "") == (None, None)


def test_entry_peek_from_query(port, conn):
    assert scope.entry({"Cookie": "wd_repo_8097=aa"}, "repo=bb-vapid&x=1") == ("aa", "bb-vapid")
    assert scope.entry({}, "repo=aa") == (None, "aa")
    assert scope.entry({"Cookie": "wd_repo_8097=aa"}, "repo=all") == ("aa", scope.PEEK_ALL)


def test_entry_peek_is_none_when_empty_unknown_or_same(port, conn):
    c = {"Cookie": "wd_repo_8097=aa"}
    assert scope.entry(c, "repo=") == ("aa", None)           # 빈 값 = 값 없음
    assert scope.entry(c, "repo=zz") == ("aa", None)         # 모르는 키
    assert scope.entry(c, "repo=aa") == ("aa", None)         # 기억한 값과 같다
    assert scope.entry({}, "repo=all") == (None, None)       # 기억이 전체일 때 전체 잠시 보기는 없는 것
    assert scope.entry({"Cookie": "wd_repo_8097=undecided"}, "repo=undecided") == ("", None)


def test_entry_db_failure_falls_back_to_all(port):
    def broken():
        raise OSError("db")
    assert scope.entry({"Cookie": "wd_repo_8097=aa"}, "repo=bb", connect=broken) == (None, None)


# ---------------------------------------------------------------- ui 요청 지역 값

def test_ui_defaults_outside_request():
    assert ui.scope() is None and ui.peek() is None and ui.shown_scope() is None


def test_shown_scope_peek_wins():
    ui.set_scope("aa", None)
    assert (ui.scope(), ui.peek(), ui.shown_scope()) == ("aa", None, "aa")
    ui.set_scope("aa", "bb-vapid")
    assert (ui.scope(), ui.peek(), ui.shown_scope()) == ("aa", "bb-vapid", "bb-vapid")
    ui.set_scope("aa", scope.PEEK_ALL)
    assert (ui.scope(), ui.peek(), ui.shown_scope()) == ("aa", scope.PEEK_ALL, None)
    ui.set_scope("", "aa")                       # 「안 정함」 빈 글도 기억한 값이다
    assert (ui.scope(), ui.shown_scope()) == ("", "aa")
    ui.set_scope("", None)
    assert ui.shown_scope() == ""


def test_clear_scope():
    ui.set_scope("aa", "bb-vapid")
    ui.clear_scope()
    assert (ui.scope(), ui.peek(), ui.shown_scope()) == (None, None, None)


# ---------------------------------------------------------------- 진짜 소켓: 들머리 심기·지우기, POST /scope

@pytest.fixture
def live(monkeypatch, conn):
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    seen = []
    real_get = console.Handler._do_get

    def spy(self):
        seen.append(("in", ui.scope(), ui.peek(), ui.shown_scope()))
        real_get(self)
    monkeypatch.setattr(console.Handler, "_do_get", spy)
    real_do_get = console.Handler.do_GET

    def after(self):
        real_do_get(self)
        seen.append(("after", ui.scope(), ui.peek(), ui.shown_scope()))      # 같은 스레드 — 요청이 끝난 뒤의 값
    monkeypatch.setattr(console.Handler, "do_GET", after)
    real_do_post = console.Handler.do_POST

    def post_after(self):
        real_do_post(self)
        seen.append(("post-after", ui.scope(), ui.peek(), ui.shown_scope()))
    monkeypatch.setattr(console.Handler, "do_POST", post_after)
    with LiveConsole() as c:
        c.seen = seen
        yield c


def _last(live, tag):
    """요청 끝 기록 — 손님은 답을 받자마자 돌아오고 처리 스레드는 그 뒤에 `finally` 와 끝 기록을 마친다. 그 기록이 설 때까지만 기다린다
    (부하 아래 동시 시험에서 답보다 늦게 섰다)."""
    end = time.monotonic() + 5
    while time.monotonic() < end and not (live.seen and live.seen[-1][0] == tag):
        time.sleep(0.01)
    return live.seen[-1]


def test_get_plants_scope_and_clears_after(live):
    code, _loc, _body = live.get_raw("/issues?repo=bb-vapid", {"Cookie": "wd_repo_8097=aa"})
    assert code == 200
    assert ("in", "aa", "bb-vapid", "bb-vapid") in live.seen
    assert _last(live, "after") == ("after", None, None, None)


def test_get_without_cookie_header_is_all(live):
    """사외 길 요청은 쿠키 머리가 오지 않는다 — 늘 전체이고 오류가 없다."""
    code, _loc, _body = live.get_raw("/issues")
    assert code == 200
    assert ("in", None, None, None) in live.seen


def test_get_scope_does_not_leak_between_requests(live):
    live.get_raw("/issues", {"Cookie": "wd_repo_8097=aa"})
    live.seen.clear()
    live.get_raw("/issues")
    assert ("in", None, None, None) in live.seen


def test_post_scope_sets_cookie(live):
    code, hdr, body = live.request("POST", "/scope", {"Content-Type": "application/x-www-form-urlencoded"},
                                   urllib.parse.urlencode({"repo": "aa", "token": TOKEN}).encode())
    assert (code, body) == (204, "")
    assert hdr["set-cookie"] == "wd_repo_8097=aa; Path=/; HttpOnly; SameSite=Lax; Max-Age=34560000"


@pytest.mark.parametrize("word,expect", [("all", "wd_repo_8097=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"),
                                         ("undecided", "wd_repo_8097=undecided; "),
                                         ("none", "wd_repo_8097=none; ")])
def test_post_scope_words(live, word, expect):
    code, hdr, _ = live.request("POST", "/scope", {"Content-Type": "application/x-www-form-urlencoded"},
                                urllib.parse.urlencode({"repo": word, "token": TOKEN}).encode())
    assert code == 204 and hdr["set-cookie"].startswith(expect)


@pytest.mark.parametrize("word", ["zz", "", "-"])
def test_post_scope_unknown_word_is_400(live, word):
    code, hdr, _ = live.request("POST", "/scope", {"Content-Type": "application/x-www-form-urlencoded"},
                                urllib.parse.urlencode({"repo": word, "token": TOKEN}).encode())
    assert code == 400 and "set-cookie" not in hdr


@pytest.mark.parametrize("fields", [{"repo": "aa"}, {"repo": "aa", "token": "bad"}])
def test_post_scope_token_refused(live, fields):
    code, hdr, _ = live.request("POST", "/scope", {"Content-Type": "application/x-www-form-urlencoded"},
                                urllib.parse.urlencode(fields).encode())
    assert code == 403 and "set-cookie" not in hdr


def test_post_scope_on_relay_is_409(live, monkeypatch):
    """사외 길(중계)은 응답 `Set-Cookie` 를 떼므로 기억할 수 없다 — 204 로 답하면 화면은 바꿨다고 믿고 다시 실려 그대로 「전체」다. 409 로
    거절해 누른 쪽이 잠시 보기 주소로 가게 한다(갈림길 3, 이슈 #20179 판 4 작업 5)."""
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    code, hdr, _ = live.request("POST", "/scope", {"Content-Type": "application/x-www-form-urlencoded"},
                                urllib.parse.urlencode({"repo": "aa", "token": TOKEN}).encode())
    assert code == 409 and "set-cookie" not in hdr


def test_post_scope_writes_no_audit_line_on_success(live, tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    code, _h, _b = live.request("POST", "/scope", {"Content-Type": "application/x-www-form-urlencoded"},
                                urllib.parse.urlencode({"repo": "aa", "token": TOKEN}).encode())
    assert code == 204 and not log.exists()


def test_post_clears_scope_after_request(live):
    live.request("POST", "/scope?repo=aa", {"Content-Type": "application/x-www-form-urlencoded",
                                            "Cookie": "wd_repo_8097=bb-vapid"},
                 urllib.parse.urlencode({"repo": "aa", "token": TOKEN}).encode())
    assert _last(live, "post-after") == ("post-after", None, None, None)


def test_malformed_target_bind_scope_does_not_raise(port):
    """`http://[abc/x` 는 `urlsplit` 이 ValueError 를 던진다. 들머리(`_bind_scope`)는 `finally` 밖이라 던지면 요청 접두·인증이 스레드에
    남고 응답이 빈 채 끊긴다 — 던지지 않고 잠시 보기 없음으로 읽는다. 쿠키는 그대로 읽힌다."""
    import types
    h = types.SimpleNamespace(headers={"Cookie": "wd_repo_8097=aa"}, path="http://[abc/x")
    console.Handler._bind_scope(h)
    assert ui.peek() is None


def test_malformed_target_get_runs_to_the_end(live):
    """GET 은 `do_GET` 이 끝까지 돌아(마커 = 정상 반환) 빈 응답으로 끊기지 않는다. POST 는 아래 시험."""
    import socket
    host, port_ = live.base.removeprefix("http://").split(":")
    with socket.create_connection((host, int(port_)), timeout=10) as sk:
        sk.sendall(b"GET http://[abc/x HTTP/1.0\r\nCookie: wd_repo_8097=aa\r\n\r\n")
        reply = b""
        while chunk := sk.recv(4096):
            reply += chunk
    assert reply.startswith(b"HTTP/"), reply[:80]
    assert _last(live, "after") == ("after", None, None, None), live.seen


def test_malformed_target_post_runs_to_the_end(live):
    """POST 도 같다 — `_req_src` 의 `urlparse` 가 `try` 밖에서 던져 빈 응답으로 끊기던 것(작업 1 리뷰, 판 밖 승인)."""
    import socket
    host, port_ = live.base.removeprefix("http://").split(":")
    with socket.create_connection((host, int(port_)), timeout=10) as sk:
        sk.sendall(b"POST http://[abc/x HTTP/1.0\r\nCookie: wd_repo_8097=aa\r\nContent-Length: 0\r\n\r\n")
        reply = b""
        while chunk := sk.recv(4096):
            reply += chunk
    assert reply.startswith(b"HTTP/1.") and b" 400 " in reply.split(b"\r\n", 1)[0], reply[:80]   # 요청 탓이라 400(결정 20179.16)
    assert _last(live, "post-after") == ("post-after", None, None, None), live.seen
