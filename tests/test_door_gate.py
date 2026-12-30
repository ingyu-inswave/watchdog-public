"""직접 주소의 문(이슈 #20757)의 콘솔 입구 — 문을 세운 루프백 콘솔에 진짜 요청을 보내 무엇이 지나고 무엇이 막히는지 잰다.

실패 글에 토큰·쿠키·표·코드의 값이 찍히지 않게, 값을 견주는 단언은 먼저 `ok` 로 참·거짓을 만든 뒤 한다."""
import base64
import contextlib
import hashlib
import html
import http.client
import re
import sqlite3
import urllib.parse

import pytest

import auth
import config
import console
import devdoor
import door_page
import helpers
import showreg
import showroute
import tracker
import ui
from helpers import LiveConsole, relay_request

FILE_TOKEN = "door-test-file-token"
CHROME = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/143.0 Safari/537.36"
PAGE_TOKEN_SOURCE = lambda: auth.page_token()       # noqa: E731 — conftest 가 빈 값으로 막은 `ui._page_token` 을 되살린다


class Reply:
    def __init__(self, resp):
        self.code, self.headers, self.body = resp.status, resp.headers, resp.read()
        self.text = self.body.decode("utf-8", "replace")
        self.loc = self.headers.get("Location", "")


class Door:
    def __init__(self, live, token_path):
        self.live, self.token_path, self.port = live, token_path, live.srv.server_address[1]

    def ask(self, method, path, headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.request(method, path, body=body, headers={"User-Agent": CHROME, **(headers or {})})
            return Reply(c.getresponse())
        finally:
            c.close()

    def get(self, path, headers=None, cookie=""):
        return self.ask("GET", path, {**(headers or {}), **({"Cookie": cookie} if cookie else {})})

    def post(self, path, fields=(), headers=None, cookie=""):
        return self.ask("POST", path, {"Content-Type": "application/x-www-form-urlencoded", **(headers or {}),
                                       **({"Cookie": cookie} if cookie else {})}, urllib.parse.urlencode(dict(fields)))

    def register(self, label="PC"):
        """코드로 등록하고 `Cookie` 머리 값을 준다."""
        r = self.post("/device", {"code": devdoor.new_code(), "label": label})
        assert r.code == 303
        return r.headers["Set-Cookie"].split(";", 1)[0]

    @property
    def page_token(self):
        return devdoor.page_token(FILE_TOKEN)

    def clean(self, r):
        """토큰도 셸도 없는 응답인가."""
        return not any(t in r.text or t in str(r.headers) for t in (FILE_TOKEN, self.page_token)) and 'ref="/assets/' not in r.text \
            and "data-token" not in r.text and "<nav" not in r.text


def _issue(conn):
    return helpers.new_issue(conn, "문 시험 이슈")


def _db(fn):
    with contextlib.closing(tracker.connect()) as conn:
        return fn(conn)


@pytest.fixture
def stand(monkeypatch, tmp_path):
    """문이 설 수 있고 아직 꺼진 콘솔."""
    tok = tmp_path / "door-token"
    tok.write_text(FILE_TOKEN + "\n", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_DOOR", "1")
    monkeypatch.setattr(console, "TOKEN_PATH", str(tok))
    monkeypatch.setattr(config, "TOKEN_PATH", str(tok))
    monkeypatch.setattr(ui, "_page_token", PAGE_TOKEN_SOURCE)
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    monkeypatch.setattr(console, "BAD_CODE_SEC", 0)
    monkeypatch.setattr(showreg, "checkout_roots", lambda: [str(tmp_path)])
    devdoor.reset_for_tests()
    _db(lambda c: None)                 # 스키마
    with LiveConsole() as live:
        yield Door(live, tok)
    devdoor.reset_for_tests()


@pytest.fixture
def door(stand):
    """켜진 문. 켜기의 문턱(쓴 기기가 있어야 한다)은 `set_on` 의 몫이라 설정을 바로 적는다."""
    _db(lambda c: tracker.setting_set(c, devdoor.SETTING, "1"))
    devdoor.reset_for_tests()
    return stand


def _oplog():
    try:
        with open(console.OPS_LOG, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


# ── 등록하지 않은 기기 ──────────────────────────────────────────────────────

SEALED = ["/", "/issues", "/sessions", "/settings", "/code", "/secretary/state", "/fresh", "/statusbar", "/menu/count", "/fragment/x", "/sw.js",
          "/assets/shell.css", "/issues/1/file/1", "/show/abcdefgh/", "/perm/x", "/no/such/place", "//issues", "/device/../issues",
          "/assets/../issues", "/assets/x.png/..", "/%61ssets/icon.png", "/api/app/code", "/api/app/qr", "/screen/a/b/c", "/device/",
          "http://127.0.0.1/issues", "/api/app/zzz", "/api/app/link", "/~x/issues", "/device;x", "/confirm?name=x"]


@pytest.mark.parametrize("path", SEALED)
def test_unregistered_sees_nothing(door, path):
    r = door.get(path)
    ok = door.clean(r)
    assert ok and r.code == 401 and r.headers["X-Watchdog-Door"] == "1" and r.headers["Cache-Control"] == "no-store"
    assert "이 기기는 등록되지 않았습니다" in r.text


def test_fetch_gets_a_short_word(door):
    r = door.get("/issues", {"Sec-Fetch-Dest": "empty", "Sec-Fetch-Mode": "cors"})
    assert (r.code, r.text, r.headers["X-Watchdog-Door"]) == (401, "등록하지 않은 기기다", "1")
    assert r.headers["Content-Type"].startswith("text/plain")


def test_unregistered_post_refused(door):
    iid = _db(_issue)
    before = _db(lambda c: list(c.iterdump()))
    for path in ("/op", f"/issues/{iid}/log", f"/issues/{iid}", "/api/app/code", "/sw.js", "/relay/up", "/assets/x.png", "/favicon.ico", "/no/such",
                 "/perm/x/answer", "/~" + "0" * 32 + "/show/abcdefgh/"):
        r = door.post(path, {"token": door.page_token, "text": "x"}, {"X-Watchdog-Token": door.page_token})
        ok = door.clean(r)
        assert ok and (r.code, r.headers["X-Watchdog-Door"]) == (401, "1"), path
    ok = _db(lambda c: list(c.iterdump())) == before
    assert ok


def test_blocked_form_navigation_shows_registration(door):
    """화면의 폼을 누른 이동은 짧은 글이 아니라 등록 화면이다 — 화면의 대비 길(`form.submit()`)이 새로고침을 덮어도 막다른 글을 안 본다."""
    r = door.post("/issues/1/log", {"token": door.page_token, "text": "x"}, {"Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate"})
    ok = door.clean(r)
    assert ok and r.code == 401 and 'name="code"' in r.text and "/issues/1/log" not in r.text


@pytest.mark.parametrize("method", ["HEAD", "OPTIONS", "PUT", "DELETE", "PATCH", "CONNECT", "TRACE"])
def test_other_methods_are_not_served(door, method):
    r = door.ask(method, "/issues")
    ok = door.clean(r)
    assert ok and r.code == 501


def test_upgrade_does_not_pass(door):
    r = door.get("/issues", {"Upgrade": "websocket", "Connection": "Upgrade"})
    assert r.code == 401


def test_bad_cookie_shapes_are_unregistered(door):
    name = f"wd_dev_{config.CONSOLE_PORT}"
    for value in ("", "x", '"wdd_x"', "wdd_" + "a" * 43, "wds_9999999999_" + "0" * 32, "a" * 5000):
        r = door.get("/issues", cookie=f"{name}={value}")
        assert r.code == 401


# ── 등록 없이 여는 주소에서 셸이 새지 않는다 ─────────────────────────────────

@pytest.mark.parametrize("path", ["/assets/nothing.png", "/assets/x.svg", "/assets/x.woff2"])
def test_unknown_asset_is_a_short_word(door, path):
    r = door.get(path)
    ok = door.clean(r)
    assert ok and (r.code, r.text) == (404, "없는 주소다") and r.headers["Content-Type"].startswith("text/plain")


def test_broken_public_route_is_a_short_word(door, monkeypatch):
    def boom(*_a):
        raise RuntimeError("x")
    monkeypatch.setattr(console, "asset_response", boom)
    r = door.get("/assets/x.png")
    ok = door.clean(r)
    assert ok and (r.code, r.text) == (500, "처리하지 못했다")


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("path", ["/api/app/zzz", "/api/tool/v1/zzz", "/api/app/link", "/api/app/push", "/api/tool/v1/issues"])
def test_app_and_tool_doors_never_fall_through(door, method, path):
    r = door.get(path) if method == "GET" else door.post(path, {"token": door.page_token})
    ok = door.clean(r)
    assert ok and r.code in (400, 401, 404, 405)
    if method == "POST" or path.startswith("/api/tool/"):
        assert "X-Watchdog-Door" not in r.headers and r.headers["Content-Type"].startswith("application/json")


def test_app_and_tool_doors_answer_themselves(door):
    for r in (door.post("/api/app/push", {}), door.get("/api/tool/v1/issues")):
        assert r.code == 401 and "X-Watchdog-Door" not in r.headers


def test_free_paths_go_only_to_self_guarded_routes():
    """문이 그냥 보내는 폰 앱·바깥 도구의 주소는 모두 제 토큰을 재는 라우트(`auth="tool"`)다."""
    for table in (console.GET_ROUTES, console.POST_ROUTES):
        for path in ("/api/app/push", "/api/app/rec/part", "/api/app/files/list", "/api/app/x/y", "/api/tool/v1/issues"):
            route = table.resolve("GET" if table is console.GET_ROUTES else "POST", path)
            assert route is None or route.auth == "tool", path


def test_public_addresses_open(door):
    for path in ("/device", "/favicon.ico", "/relay/up", "/assets/console-icon-192.png"):
        r = door.get(path)
        ok = door.clean(r)
        assert ok and r.code == 200, path


# ── 지나는 길 ───────────────────────────────────────────────────────────────

def test_file_token_header_passes(door, monkeypatch):
    assert door.get("/issues", {"X-Watchdog-Token": FILE_TOKEN}).code == 200
    assert door.get("/issues", {"X-Watchdog-Token": door.page_token}).code == 401

    def shut(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(devdoor, "active", shut)            # 토큰 머리는 문의 설정도 기기 표도 묻지 않는다
    monkeypatch.setattr(devdoor, "who", shut)
    assert door.get("/fresh", {"X-Watchdog-Token": FILE_TOKEN}).code == 200


def test_relay_passes(door, relay_srv):
    code, headers, body = relay_request(relay_srv, "GET", "/issues")
    ok = FILE_TOKEN.encode() not in body
    assert ok and code == 200 and "x-watchdog-door" not in headers
    assert relay_request(relay_srv, "GET", "/device")[0] == 404
    assert relay_request(relay_srv, "POST", "/device", body=b"code=x")[0] == 404


def test_register_then_open(door):
    code = devdoor.new_code()
    r = door.post("/device", {"code": code[:4].lower() + "-" + code[4:], "label": "거실 PC"}, {"Sec-Fetch-Site": "same-origin"})
    assert (r.code, r.loc) == (303, "/")
    ok = r.headers["Set-Cookie"].startswith(f"wd_dev_{config.CONSOLE_PORT}=wdd_")
    assert ok and "HttpOnly" in r.headers["Set-Cookie"] and "SameSite=Lax" in r.headers["Set-Cookie"]
    cookie = r.headers["Set-Cookie"].split(";", 1)[0]
    assert door.get("/issues", cookie=cookie).code == 200
    assert [d["label"] for d in _db(devdoor.devices)] == ["거실 PC"]
    assert "이미 등록한 기기입니다" in door.get("/device", cookie=cookie).text
    # 이미 등록한 브라우저가 다시 보내면 행을 더하지 않고 코드도 쓰지 않는다
    again = devdoor.new_code()
    assert door.post("/device", {"code": again}, cookie=cookie).code == 303
    assert len(_db(devdoor.devices)) == 1
    assert door.post("/device", {"code": again}).code == 303


def test_register_returns_to_the_asked_page(door):
    page = door.get("/issues?q=%EA%B0%80&all=1").text
    assert 'name="next" value="/issues?q=%EA%B0%80&amp;all=1"' in page
    r = door.post("/device", {"code": devdoor.new_code(), "next": "/issues?q=%EA%B0%80"})
    assert (r.code, r.loc) == (303, "/issues?q=%EA%B0%80")
    r = door.post("/device", {"code": devdoor.new_code(), "next": "//evil.example/"})
    assert (r.code, r.loc) == (303, "/issues")


def test_wrong_code(door, monkeypatch):
    slept = []
    monkeypatch.setattr(console, "BAD_CODE_SEC", 0.5)
    monkeypatch.setattr(console.time, "sleep", slept.append)
    r = door.post("/device", {"code": "AAAA-AAAA", "label": '"><b>x'})
    assert r.code == 403 and door_page.BAD_CODE in r.text and "Set-Cookie" not in r.headers and 0.5 in slept
    assert "<b>x" not in r.text and "&quot;&gt;&lt;b&gt;x" in r.text and "AAAA" not in r.text
    # 켜진 문은 폼 토큰으로 등록하지 않는다
    assert door.post("/device", {"token": door.page_token}).code == 403
    assert door.post("/device", {"token": FILE_TOKEN}).code == 403
    assert _db(devdoor.devices) == []


def test_register_from_elsewhere_refused(door):
    code = devdoor.new_code()
    for site in ("cross-site", "same-site", "none"):
        assert door.post("/device", {"code": code}, {"Sec-Fetch-Site": site}).code == 403
    assert door.post("/device", {"code": code, "label": "x" * 3000}).code == 413
    assert door.post("/device", {"code": code}).code == 303


def test_lan_login_continues_after_registration(door):
    """팀 서버의 사내 로그인 단추가 여는 주소 — 등록 안 한 브라우저는 등록 화면을 받고, 등록하면 그 주소로 이어 간다. state 는 감사 줄에 남지 않는다."""
    state = "s" * 43
    path = f"/lan-login?state={state}&next=%2Fc%2Fme%2Fissues"
    r = door.get(path, {"Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "cross-site"})
    assert r.code == 401 and f'name="next" value="{html.escape(path)}"' in r.text
    back = door.post("/device", {"code": devdoor.new_code(), "label": "PC", "next": path})
    assert (back.code, back.loc) == (303, path)
    assert state not in _oplog()


def test_revoked_browser_is_out(door, tmp_path):
    cookie = door.register()
    (tmp_path / "pages").mkdir()
    (tmp_path / "pages" / "index.html").write_text("<p>표로 여는 문서</p>", encoding="utf-8")
    key = _show(tmp_path / "pages")
    ticketed = door.get(f"/show/{key}/", cookie=cookie).loc
    assert door.get(ticketed).code == 200
    _db(lambda c: devdoor.off(c, devdoor.devices(c)[0]["id"]))
    assert door.get("/issues", cookie=cookie).code == 401
    assert door.get("/issues", {"X-Watchdog-Token": door.page_token}, cookie=cookie).code == 401
    assert door.post("/op", {"token": door.page_token}, {"X-Watchdog-Token": door.page_token}, cookie=cookie).code == 401
    r = door.get(ticketed)
    assert (r.code, r.text) == (404, "없는 주소다")


def test_pass_cookie_opens_and_is_not_renewed(door):
    cookie = f"wd_dev_{config.CONSOLE_PORT}={devdoor.session_pass(FILE_TOKEN)}"
    r = door.get("/issues", {"Sec-Fetch-Mode": "navigate"}, cookie=cookie)
    assert r.code == 200 and "Set-Cookie" not in r.headers


def test_cookie_renewed_once_a_day(door, monkeypatch):
    cookie = door.register()
    assert "Set-Cookie" not in door.get("/fresh", {"Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"}, cookie=cookie).headers
    first = door.get("/issues", {"Sec-Fetch-Mode": "navigate"}, cookie=cookie)
    ok = first.headers["Set-Cookie"].startswith(cookie + ";")
    assert ok and "Max-Age=34560000" in first.headers["Set-Cookie"]
    assert "Set-Cookie" not in door.get("/issues", {"Sec-Fetch-Mode": "navigate"}, cookie=cookie).headers
    real = devdoor.time.time
    monkeypatch.setattr(devdoor.time, "time", lambda: real() + devdoor.RENEW_SEC + 1)
    assert "Set-Cookie" in door.get("/issues", {"Sec-Fetch-Mode": "navigate"}, cookie=cookie).headers


# ── 화면에 싣는 토큰 ────────────────────────────────────────────────────────

def test_pages_never_carry_file_token(door):
    cookie = door.register()
    iid = _db(_issue)
    seen = 0
    for path in ("/issues", f"/issues/{iid}", f"/issues/{iid}/talk", "/sessions", "/settings", "/merge", "/batch", "/todos", "/keys", "/talk", "/inbox",
                 "/repos", "/update", "/menu", "/secretary", "/infra/claude/usage", "/infra/pc", "/show", "/rules", "/search?q=a", "/o", "/asks",
                 "/retention", "/field", "/plan", "/decisions", "/no/such/place", "/issues/flow", "/statusbar", "/menu/count", "/palette/items",
                 "/sw.js", "/delegate", "/dashboard", "/projects", "/code"):
        r = door.get(path, cookie=cookie)
        ok = FILE_TOKEN not in r.text and FILE_TOKEN not in str(r.headers)
        assert ok, path
        seen += door.page_token in r.text
    assert seen >= 10
    r = door.post(f"/issues/{iid}/log", {"token": door.page_token, "text": "화면에서 쓴 줄"}, cookie=cookie)
    assert r.code == 302
    r = door.post("/api/app/code", headers={"X-Watchdog-Token": door.page_token}, cookie=cookie)
    assert r.code == 200


def test_file_token_change_kills_old_page(door):
    """미리 지은 화면의 지문은 화면이 싣는 토큰과 같은 원천을 읽는다 — 파일의 값을 바꾸면 옛 판을 내지 않는다."""
    key = ("/issues", None, True, None)

    def sig():
        ctx = console.target_ctx(key)
        ok = ctx["token"] == devdoor.page_token(door.token_path.read_text(encoding="utf-8").strip())
        assert ok
        return console._pb_state({**ctx, "dv": [1, 1], "stamp": [0, 0]}, 0, key)
    old = sig()
    assert sig() == old
    door.token_path.write_text("another-file-token\n", encoding="utf-8")
    new = sig()
    assert new.sig != old.sig and not new.only_moved(old)
    cookie = door.register()
    r = door.get("/issues", cookie=cookie)
    ok = door.page_token not in r.text and devdoor.page_token("another-file-token") in r.text
    assert ok
    assert door.post("/op", {"token": door.page_token}, cookie=cookie).code == 403


# ── 격리 문서와 표 ──────────────────────────────────────────────────────────

def _show(target):
    return _db(lambda c: showreg.register(c, str(target), issue=None, title="", session="", now=tracker._now()))[0]["key"]


@pytest.fixture
def shown(door, tmp_path):
    d = tmp_path / "shown"
    (d / "sub").mkdir(parents=True)
    (d / "index.html").write_text('<img src="a.svg"><p>문서</p>', encoding="utf-8")
    (d / "sub" / "index.html").write_text("<p>아래 문서</p>", encoding="utf-8")
    (d / "a.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
    return _show(d)


def test_isolated_document_moves_to_a_ticket(door, shown):
    cookie = door.register()
    r = door.get(f"/show/{shown}/?x=1", {"Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate"}, cookie=cookie)
    ok = re.fullmatch(rf"/~[0-9a-f]{{32}}/show/{shown}/\?x=1", r.loc) is not None
    assert ok and r.code == 302 and r.headers["Cache-Control"] == "no-store"
    base = r.loc.split("?")[0]
    page = door.get(base)                                   # 쿠키 없이
    assert page.code == 200 and "문서" in page.text
    ok = f"default-src http://127.0.0.1:{door.port}{base} " in page.headers["Content-Security-Policy"]
    assert ok and page.headers["Content-Security-Policy"].startswith("sandbox")
    assert door.get(base + "a.svg", {"Sec-Fetch-Dest": "image"}).code == 200
    moved = door.get(base + "sub")
    assert (moved.code, moved.loc) == (302, "sub/") and door.get(base + "sub/").code == 200
    # 딸린 그림은 쿠키로도 그대로 열린다(콘솔 화면이 품은 것)
    assert door.get(f"/show/{shown}/a.svg", {"Sec-Fetch-Dest": "image"}, cookie=cookie).code == 200


def test_ticket_opens_only_its_prefix(door, shown, tmp_path):
    cookie = door.register()
    base = door.get(f"/show/{shown}/", cookie=cookie).loc
    ticket = base.split("/")[1]
    other = tmp_path / "other.html"
    other.write_text("<p>다른 것</p>", encoding="utf-8")
    away = f"/show/{_show(other)}/"
    for path in ("/issues", f"/show/{shown}/../../issues", f"/show/{shown}/%2e%2e/x", "/", "/device", "/assets/x.png"):
        r = door.get(f"/{ticket}{path}", cookie=cookie)     # 격리 문서가 아닌 주소는 쿠키가 있어도 404
        assert (r.code, r.text) == (404, "없는 주소다"), path
    for path in (away, "/code/edge/main/preview/x.html", "/screen/edge/main/x.html"):
        assert door.get(f"/{ticket}{path}").code == 404, path
        assert door.get(f"/{ticket}{path}", {"Sec-Fetch-Dest": "image", "Sec-Fetch-Mode": "no-cors"}, cookie=cookie).code == 404, path
    assert door.get(f"/{ticket}/screen/edge/main/x.html", cookie=cookie).code == 404
    bad = "/~" + "0" * 32 + f"/show/{shown}/"
    assert door.get(bad).code == 404
    r = door.get(base + "no-such.html")
    ok = door.clean(r)
    assert ok and r.code == 404
    assert door.post(base, {"token": door.page_token}).code == 401


def test_ticket_reply_without_isolation_is_folded(door, shown, monkeypatch):
    """격리 문서의 라우트가 콘솔 화면으로 답하면(없는 시안, 예외) 표로 온 요청에는 나가지 않는다."""
    cookie = door.register()
    iid = _db(_issue)
    loc = door.get(f"/issues/{iid}/report/1/a/x.html", cookie=cookie).loc
    ok = loc.startswith("/~") and loc.endswith(f"/issues/{iid}/report/1/a/x.html")
    assert ok
    r = door.get(loc)
    assert (r.code, r.text) == (404, "없는 주소다")


def test_report_mock_opens_by_ticket(door, monkeypatch):
    cookie = door.register()
    iid = _db(_issue)
    monkeypatch.setattr(console.issue_report, "read_asset", lambda *_a: ("<p>시안</p>".encode(), "text/html; charset=utf-8"))
    loc = door.get(f"/issues/{iid}/report/1/a/x.html", {"Sec-Fetch-Dest": "iframe", "Sec-Fetch-Mode": "navigate"}, cookie=cookie).loc
    r = door.get(loc)
    # 격리 문서의 저장소 대역이 앞에 붙는다(이슈 #20827)
    assert (r.code, r.text) == (200, showroute.STORE_TAG.decode() + "<p>시안</p>") and r.headers["Content-Security-Policy"].startswith("sandbox")
    assert "Access-Control-Allow-Origin" not in r.headers


def test_expired_ticket(door, shown):
    cookie = door.register()
    dev = _db(devdoor.devices)[0]
    prefix = f"/show/{shown}/"
    old = devdoor.ticket(FILE_TOKEN, f"dev:{dev['id']}", prefix, now=devdoor.time.time() - 2 * devdoor.TICKET_SLOT)
    assert door.get(f"/~{old}{prefix}").code == 404
    again = door.get(f"/~{old}{prefix}?a=1", cookie=cookie)     # 등록한 기기가 열어 둔 문서를 새로고침하면 새 표로 간다
    assert again.code == 302 and again.loc.endswith(prefix + "?a=1") and old not in again.loc and door.get(again.loc).code == 200
    _db(lambda conn: devdoor.off(conn, dev["id"]))
    assert door.get(f"/~{old}{prefix}", cookie=cookie).code == 404 and door.get(again.loc).code == 404


def test_client_gone_is_not_a_failed_check(door, shown, monkeypatch):
    """받는 쪽이 떠난 것을 「확인하지 못했다」로 읽지 않는다 — 503 을 덧쓰지 않는다."""
    codes = []
    real = console.Handler._door_answer

    def gone(self, method, code, *a, **k):
        codes.append(code)
        real(self, method, code, *a, **k)
        raise console.ClientGone()
    monkeypatch.setattr(console.Handler, "_door_answer", gone)
    try:
        door.get("/~" + "0" * 32 + f"/show/{shown}/")
    except OSError:
        pass
    assert codes == [404]


def test_page_token_never_falls_back_to_the_file_value(stand, monkeypatch):
    reads = iter(["", FILE_TOKEN])
    monkeypatch.setattr(auth, "_shared_token", lambda: next(reads))
    assert auth.page_token() == ""


def test_refused_post_does_not_touch_prebuild(door, monkeypatch):
    calls = []

    class Mgr:
        def press_begin(self):
            calls.append("begin")

        def press_end(self):
            calls.append("end")

        def __getattr__(self, _name):
            return lambda *a, **k: None
    monkeypatch.setattr(console, "_PREBUILD", Mgr())
    monkeypatch.setattr(console, "_human_press", lambda *_a: True)
    assert door.post("/issues/1/log", {"token": door.page_token}).code == 401 and calls == []
    door.post("/issues/1/log", {"token": door.page_token}, cookie=door.register())
    assert calls[-2:] == ["begin", "end"]


# ── 꺼진 문, 설 수 없는 문 ───────────────────────────────────────────────────

def test_door_off_changes_nothing(stand, monkeypatch):
    monkeypatch.delenv("WATCHDOG_DOOR")
    cookie = f"wd_dev_{config.CONSOLE_PORT}=wdd_" + "a" * 43
    opened = []
    monkeypatch.setattr(devdoor, "who", lambda *a, **k: opened.append(1))
    r = stand.get("/issues", cookie=cookie)
    ok = FILE_TOKEN in r.text and stand.page_token not in r.text
    assert ok and r.code == 200 and "Set-Cookie" not in r.headers and not opened
    missing = stand.get("/no/such/place")
    for reply in (stand.get("/device"), stand.post("/device", {"code": "x"}), stand.post("/device", {"code": "x" * 3000})):
        assert reply.code == 404
        assert re.findall(r"<title>.*?</title>|<h1.*?</h1>", reply.text) == re.findall(r"<title>.*?</title>|<h1.*?</h1>", missing.text)
        assert "이 기기는 등록되지 않았습니다" not in reply.text
    ok = auth.form_ok(FILE_TOKEN) and not auth.form_ok(stand.page_token)
    assert ok


def test_off_door_lets_everyone_in_and_marks_use(stand):
    r = stand.get("/issues")
    ok = FILE_TOKEN not in r.text and stand.page_token in r.text
    assert ok and r.code == 200
    cookie = stand.register("꺼진 채 등록")
    assert _db(devdoor.devices)[0]["last_at"] in ("", None)
    r = stand.get("/issues", {"Sec-Fetch-Mode": "navigate"}, cookie=cookie)
    assert r.code == 200 and "Set-Cookie" not in r.headers
    assert _db(devdoor.devices)[0]["last_at"]
    assert _db(devdoor.ready) == ""


def test_off_door_ignores_a_broken_table(stand, monkeypatch):
    def shut(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(devdoor, "who", shut)
    assert stand.get("/issues", cookie=f"wd_dev_{config.CONSOLE_PORT}=wdd_" + "a" * 43).code == 200


def test_off_door_does_not_open_db_without_cookie(stand, monkeypatch):
    opened = []
    monkeypatch.setattr(devdoor, "who", lambda *a, **k: opened.append(1))
    stand.get("/fresh", cookie="other=1")
    assert not opened


def test_off_door_registers_by_form_token_or_code(stand):
    page = stand.get("/device")
    assert page.code == 200 and 'href="/settings#sec-door"' in page.text and stand.clean(page)
    assert stand.post("/device", {"token": stand.page_token, "label": "카드"}).code == 303
    assert stand.post("/device", {"code": devdoor.new_code(), "label": "코드"}).code == 303
    assert stand.post("/device", {"token": "x", "label": "아무나"}).code == 403
    assert [d["label"] for d in _db(devdoor.devices)] == ["카드", "코드"]


# ── 못 읽을 때와 기록 ───────────────────────────────────────────────────────

def test_db_error_is_503(door, monkeypatch):
    cookie = door.register()

    def shut(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(devdoor, "who", shut)
    for r in (door.get("/issues", cookie=cookie), door.post("/op", {"token": door.page_token}, cookie=cookie), door.get("/device", cookie=cookie)):
        ok = door.clean(r)
        assert ok and r.code == 503 and r.headers["Content-Type"].startswith("text/plain")
    assert door.get("/issues", {"X-Watchdog-Token": FILE_TOKEN}).code == 200


def test_unknown_door_state_is_503(door, monkeypatch):
    monkeypatch.setattr(auth, "light_connect", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("x")))
    devdoor.reset_for_tests()
    r = door.get("/issues")
    ok = door.clean(r)
    assert ok and r.code == 503


def test_ticket_not_logged(door, shown):
    cookie = door.register()
    loc = door.get(f"/show/{shown}/", cookie=cookie).loc
    door.get(loc)
    door.get("/~" + "0" * 32 + f"/show/{shown}/")
    door.get("/~" + "0" * 32 + "/issues?x=1")
    door.post(loc)
    console._log("GET", loc, False, 500)                    # 예외 갈래가 넘기는 원래 경로
    log = _oplog()
    ok = loc.split("/")[1] not in log and "0" * 32 not in log and shown not in log
    assert ok and "/~<ticket>/show/<key>/ " in log and "/~<ticket>/issues?x=1 " in log


def test_code_not_logged(door):
    code = devdoor.new_code()
    door.get(f"/device?code={code}")
    door.post(f"/device?code={code}", {"code": code})
    door.post("/device", {"code": code})
    log = _oplog()
    ok = code not in log and "wdd_" not in log
    assert ok and "POST /device " in log


# ── 등록 화면 ───────────────────────────────────────────────────────────────

def test_page_is_self_contained(door):
    r = door.get("/device")
    csp = r.headers["Content-Security-Policy"]
    for tag in ("script", "style"):
        blocks = re.findall(rf"<{tag}>(.*?)</{tag}>", r.text, re.S)
        assert len(blocks) == 1 and f"{tag}-src 'sha256-{base64.b64encode(hashlib.sha256(blocks[0].encode()).digest()).decode()}'" in csp
    assert "default-src 'none'" in csp and "frame-ancestors 'self'" in csp
    assert (r.headers["Referrer-Policy"], r.headers["X-Frame-Options"], r.headers["X-Content-Type-Options"]) == ("no-referrer", "SAMEORIGIN", "nosniff")
    assert "addEventListener('hashchange', take)" in r.text     # 이미 떠 있는 탭에서 QR 링크를 열어도 `#` 을 지운다
    assert not re.search(r"<(?:link|img|script src)|url\(|\son\w+=|\sstyle=", r.text)
    assert 'value="Chrome · Linux"' in r.text
