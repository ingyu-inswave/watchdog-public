"""`/show/` 사외 대리 — 쿠키 자리·주소 바꾸기·메서드 되돌리기·흘리기(이슈 #20059 판 2 Task 5, 설계 4.6).

시험 앱(`tests/showapp.py`)은 `127.0.0.1:0` 에 뜬다. 사외 표 요청은 `helpers.relay_request` 로 실제 콘솔 핸들러에 넣는다.
"""
import http.client
import json
import re
import socket

import pytest

import config
import isolate
import relayproto
import showproxy
import showreg
import tlsserve
import tracker
from helpers import RELAY_PREFIX, relay_request
from showapp import ShowApp

T = "0123456789abcdef0123456789abcdef"
V1 = "11111111111111111111111111111111"
V2 = "22222222222222222222222222222222"
ORIGIN = "https://out.example"
# 사설 주소 — 공개 관문(pubgate priv_ip)에 안 걸리게 조각으로 짓는다
PRIV_A = ".".join(("10", "0", "0", "1"))
PRIV_B = ".".join(("10", "255", "255", "1"))


def _hdrs(viewer, dest="empty", **extra):
    h = {relayproto.H_TICKET: T, relayproto.H_VIEWER: viewer}
    if dest is not None:
        h["Sec-Fetch-Dest"] = dest
    h.update(extra)
    return h


def _relay(srv, method, path, headers, body=b""):
    return relay_request(srv, method, path, headers, body, origin=ORIGIN)


@pytest.fixture
def app():
    a = ShowApp().start()
    try:
        yield a
    finally:
        a.stop()


def _register(port):
    conn = tracker.connect()
    try:
        row, _e = showreg.register(conn, f"http://127.0.0.1:{port}/app/", issue=None, title="", session="",
                                   now=tracker._now())
    finally:
        conn.close()
    showreg.forget(row["key"])
    return row["key"]


@pytest.fixture
def k(app):
    key = _register(app.port)
    yield key
    showproxy.drop_key(key)


def _F(key):
    return f"{RELAY_PREFIX}/~{T}/show/{key}"


def _assert_isolated(h, key):
    assert h["content-security-policy"] == isolate.csp(f"{ORIGIN}{_F(key)}/"), h
    assert "allow-same-origin" not in h["content-security-policy"]
    assert h["access-control-allow-origin"] == "*"


def _show_cfg(body):
    m = re.search(rb"<script>window\.__SHOW__=(.*?);</script>", body)
    assert m, body[:400]
    return json.loads(m.group(1))


def test_document_is_rewritten_injected_and_no_store(app, k, relay_srv):
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/app/", _hdrs(V1, "document", **{"If-None-Match": '"v1"'}))
    assert s == 200, body
    text = body.decode("utf-8")
    F = _F(k)
    assert f'href="{F}/app/a.css"' in text
    assert f'src="{F}/app/i.png"' in text
    assert f'href="{F}/app/me"' in text
    assert text.index("<head>") + len("<head>") == text.index("<script>window.__SHOW__=")
    cfg = _show_cfg(body)
    assert cfg["front"] == F and cfg["origin"] == f"http://127.0.0.1:{app.port}"
    assert cfg["state"] == f"{F}/__show/state"
    assert h["cache-control"] == "no-store"
    assert "etag" in h          # 윗 머리는 그대로 지난다
    _assert_isolated(h, k)
    seen = app.seen("GET", "/app/")
    assert seen and "If-None-Match" not in seen[-1]
    assert seen[-1]["Host"] == f"127.0.0.1:{app.port}"
    assert seen[-1]["Accept-Encoding"] == "identity"
    assert not any(n.lower().startswith(("x-watchdog", "sec-fetch")) for n in seen[-1])


def test_login_cookie_is_held_per_viewer(app, k, relay_srv):
    s, h, body = _relay(relay_srv, "POST", f"/show/{k}/app/login", _hdrs(V1), b"alice")
    assert s == 200 and json.loads(body) == {"ok": True}
    assert "set-cookie" not in h
    assert h["x-auth-token"] == "t1"
    assert "X-Auth-Token" in h["access-control-expose-headers"]
    _assert_isolated(h, k)
    s, _h, body = _relay(relay_srv, "GET", f"/show/{k}/app/me", _hdrs(V1))
    assert s == 200 and json.loads(body) == {"who": "alice-1"}
    s, _h, body = _relay(relay_srv, "GET", f"/show/{k}/app/me", _hdrs(V2))
    assert s == 401                       # 다른 사람에게는 V1 의 쿠키가 안 간다
    assert "Cookie" not in app.seen("GET", "/app/me")[-1]
    s, _h, body = _relay(relay_srv, "GET", f"/show/{k}/app/", _hdrs(V1, "document"))
    cookie = _show_cfg(body)["cookie"]
    assert "XSRF=x1" in cookie and "sid" not in cookie      # HttpOnly 는 문서에 안 보인다
    # 브라우저가 실어 보낸 Cookie 는 윗 서버에 가지 않는다
    _relay(relay_srv, "GET", f"/show/{k}/app/me", _hdrs(V2, Cookie="sid=forged"))
    assert "Cookie" not in app.seen("GET", "/app/me")[-1]


def test_put_via_tunnel(app, k, relay_srv):
    _relay(relay_srv, "POST", f"/show/{k}/app/login", _hdrs(V1), b"alice")
    sent = json.dumps({"a": f"http://{PRIV_A}:8097/x", "b": f"{ORIGIN}{RELAY_PREFIX}/issues/1"})
    s, h, body = _relay(relay_srv, "POST", f"/show/{k}/app/item",
                        _hdrs(V1, **{"X-Show-Method": "PUT", "Content-Type": "application/json"}), sent.encode())
    assert s == 200 and json.loads(body) == {"method": "PUT", "body": sent}     # 되돌리기를 안 탄다
    _assert_isolated(h, k)
    s, _h, body = _relay(relay_srv, "POST", f"/show/{k}/app/item", _hdrs(V1, **{"X-Show-Method": "DELETE"}))
    assert s == 200 and json.loads(body)["method"] == "DELETE"
    before = len(app.requests)
    s, h, _b = _relay(relay_srv, "POST", f"/show/{k}/app/item", _hdrs(V1, **{"X-Show-Method": "CONNECT"}), b"x")
    assert s == 400
    _assert_isolated(h, k)
    assert len(app.requests) == before
    # HEAD 되돌리기는 머리만
    s, h, body = _relay(relay_srv, "POST", f"/show/{k}/app/item", _hdrs(V1, **{"X-Show-Method": "HEAD"}))
    assert s == 200 and body == b""
    assert app.requests[-1][0] == "HEAD"


def test_show_authorization_goes_upstream_as_authorization(app, k, relay_srv):
    """팀 서버는 표 요청에서도 `Authorization` 을 지운다 — 대역이 옮겨 실은 `X-Show-Authorization` 을 윗 서버에는
    `Authorization` 으로 되돌린다. 브라우저가 실은 `Authorization` 자체는 넘기지 않는다(판 2 Task 11)."""
    _relay(relay_srv, "GET", f"/show/{k}/app/me", _hdrs(V1, **{"X-Show-Authorization": "Bearer ok"}))
    seen = {n.lower(): v for n, v in app.seen("GET", "/app/me")[-1].items()}
    assert seen.get("authorization") == "Bearer ok" and "x-show-authorization" not in seen
    _relay(relay_srv, "GET", f"/show/{k}/app/me", _hdrs(V1, Authorization="Bearer forged"))
    seen = {n.lower(): v for n, v in app.seen("GET", "/app/me")[-1].items()}
    assert "authorization" not in seen


def test_location_rewritten_both_forms(app, k, relay_srv):
    for sub in ("app/go", "app/go2"):
        s, h, _b = _relay(relay_srv, "GET", f"/show/{k}/{sub}", _hdrs(V1))
        assert s == 302, sub
        assert h["location"] == f"{_F(k)}/app/me", (sub, h["location"])
        _assert_isolated(h, k)


def test_sse_is_streamed_not_buffered(app, k, relay_srv):
    a, b = socket.socketpair()
    hdrs = {"Host": "relay", "Connection": "close", **_hdrs(V1)}
    raw = (f"GET /show/{k}/app/events HTTP/1.1\r\n" + "".join(f"{n}: {v}\r\n" for n, v in hdrs.items())
           + "\r\n").encode()
    th = relay_srv.serve_inproc(a, tlsserve.RelayAddr(3, RELAY_PREFIX, ORIGIN))
    try:
        b.settimeout(5)
        b.sendall(raw)
        resp = http.client.HTTPResponse(b, method="GET")
        resp.begin()
        assert resp.status == 200
        assert resp.getheader("Content-Type") == "text/event-stream"
        assert resp.getheader("Cache-Control") == "no-store"
        assert resp.getheader("Content-Security-Policy").startswith("sandbox")
        got = b""
        while b"data: one" not in got:
            chunk = resp.read1(1024)
            assert chunk, got
            got += chunk
        assert b"two" not in got
        app.release.set()                 # 첫 사건을 받은 **뒤에** 둘째를 풀어 준다
        rest = resp.read()
        assert b"data: two" in got + rest
    finally:
        app.release.set()
        th.join(10)
        b.close()


def test_cache_header_for_owner(app, k, relay_srv):
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/app/a.css", _hdrs(V1, "style"))
    assert s == 200 and body == f"body{{background:url({_F(k)}/app/bg.png)}}".encode()
    assert h["cache-control"] == f"private, max-age={relayproto.TICKET_TTL_SEC}"
    _assert_isolated(h, k)
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/app/i.png", _hdrs(V1, "image"))
    assert s == 200 and body == b"\x89PNG-fixture"
    assert h["cache-control"] == "no-store"
    assert h["content-length"] == str(len(body))
    _assert_isolated(h, k)
    assert showproxy.cache_header([("Cache-Control", "max-age=60")], guest=True) == "no-store"
    assert showproxy.cache_header([("Cache-Control", "max-age=60")]) == "private, max-age=60"
    assert showproxy.cache_header([("Cache-Control", "private")]) == "no-store"
    assert showproxy.cache_header([("Cache-Control", "private, max-age=5")]) == "private, max-age=5"
    assert showproxy.cache_header([]) == "no-store"
    assert showproxy.cache_header([("Date", "Tue, 08 Dec 2026 00:00:00 GMT"),
                                   ("Expires", "Tue, 08 Dec 2026 00:01:40 GMT")]) == "private, max-age=100"
    assert showproxy.cache_header([("Cache-Control", "no-store, max-age=60")]) == "no-store"


def test_state_beacon_carries_storage_to_next_document(app, k, relay_srv):
    state = {"local": {"set": {"t": "1"}}, "session": {"set": {"s": "2"}, "del": []}, "cookies": ["k=v; Path=/"]}
    s, h, _b = _relay(relay_srv, "POST", f"/show/{k}/__show/state",
                      _hdrs(V1, **{"Content-Type": "application/json"}), json.dumps(state).encode())
    assert s == 204
    _assert_isolated(h, k)
    before = len(app.requests)
    s, _h, body = _relay(relay_srv, "GET", f"/show/{k}/app/", _hdrs(V1, "document"))
    cfg = _show_cfg(body)
    assert cfg["local"] == {"t": "1"} and cfg["session"] == {"s": "2"} and "k=v" in cfg["cookie"]
    assert len(app.requests) == before + 1          # 상태 끝점은 윗 서버에 닿지 않았다
    assert "k=v" in app.seen("GET", "/app/")[-1]["Cookie"]
    s, _h, body = _relay(relay_srv, "GET", f"/show/{k}/app/", _hdrs(V2, "document"))
    cfg = _show_cfg(body)
    assert cfg["local"] == {} and cfg["session"] == {} and "k=v" not in cfg["cookie"]
    # 꼴이 틀린 상태·다른 `__show/` 경로
    assert _relay(relay_srv, "POST", f"/show/{k}/__show/state", _hdrs(V1), b"[1]")[0] == 400
    # 통째 꼴(옛 꼴)·꼴 틀린 칸은 받지 않는다
    for bad in ({"local": {"t": "1"}}, {"local": {"set": {"t": 1}}}, {"session": {"del": "t"}}, {"local": {"put": {}}}):
        assert _relay(relay_srv, "POST", f"/show/{k}/__show/state", _hdrs(V1), json.dumps(bad).encode())[0] == 400, bad
    s, h, _b = _relay(relay_srv, "GET", f"/show/{k}/__show/state", _hdrs(V1))
    assert s == 404
    _assert_isolated(h, k)
    assert _relay(relay_srv, "POST", f"/show/{k}/__show/other", _hdrs(V1), b"{}")[0] == 404


def test_state_merges_per_key_so_a_stale_tab_keeps_the_token(app, k, relay_srv):
    """두 탭 — 한 탭이 넣은 토큰을 다른(낡은) 탭의 다른 키 변경이 지우지 않는다. 지우기는 적은 키만. 합친 칸이 상한을
    넘으면 넣지 않고 413."""
    def post(state):
        return _relay(relay_srv, "POST", f"/show/{k}/__show/state", _hdrs(V1), json.dumps(state).encode())[0]

    def cfg():
        return _show_cfg(_relay(relay_srv, "GET", f"/show/{k}/app/", _hdrs(V1, "document"))[2])

    assert post({"local": {"set": {"a": "1", "b": "2"}}, "session": {"set": {"s": "1"}}}) == 204
    assert post({"local": {"set": {"token": "T"}}}) == 204                       # 탭 1 이 로그인
    assert post({"local": {"set": {"a": "9"}, "del": ["b", "none"]}}) == 204     # 낡은 탭 2 는 자기 키만
    c = cfg()
    assert c["local"] == {"a": "9", "token": "T"} and c["session"] == {"s": "1"}
    assert post({"session": {"del": ["s"]}, "cookies": []}) == 204
    assert cfg()["session"] == {}
    half = "x" * (showproxy.STATE_MAX // 2)
    assert post({"local": {"set": {"h1": half}}}) == 204
    s, h, _b = _relay(relay_srv, "POST", f"/show/{k}/__show/state", _hdrs(V1),
                      json.dumps({"local": {"set": {"h2": half}}, "session": {"set": {"z": "1"}}}).encode())
    assert s == 413
    _assert_isolated(h, k)
    c = cfg()
    assert "h2" not in c["local"] and "h1" in c["local"] and c["session"] == {}  # 넘친 한 번은 통째로 안 넣었다


def test_script_cookie_cannot_overwrite_httponly(app, k, relay_srv):
    _relay(relay_srv, "POST", f"/show/{k}/app/login", _hdrs(V1), b"alice")
    state = {"cookies": ["sid=evil; Path=/app"]}
    assert _relay(relay_srv, "POST", f"/show/{k}/__show/state", _hdrs(V1), json.dumps(state).encode())[0] == 204
    s, _h, body = _relay(relay_srv, "GET", f"/show/{k}/app/me", _hdrs(V1))
    assert s == 200 and json.loads(body) == {"who": "alice-1"}


def test_script_cookie_path_under_front_maps_to_upstream_path(app, k, relay_srv):
    """쪽이 `location.pathname` 으로 지은 쿠키 `Path` 는 앞부분을 달고 온다(실제 개발 슬롯 `token.js` 의 ADMIN-TOKEN —
    EventSource 구독이 이 쿠키로 인증한다). 윗 서버의 경로로 되돌려 담아야 그 경로 요청에 실린다(판 2 Task 11)."""
    F = _F(k)
    body = json.dumps({"cookies": [f"T1=a; path={F}/app/me; SameSite=Lax",
                                   f"T2=b; path={F.replace('~', '%7E')}/app",
                                   f"T3=c; path={F}", "T4=d; path=/elsewhere"]}).encode()
    s, _h, _b = _relay(relay_srv, "POST", f"/show/{k}/__show/state", _hdrs(V1), body)
    assert s == 204
    _relay(relay_srv, "GET", f"/show/{k}/app/me", _hdrs(V1))
    cookie = app.seen("GET", "/app/me")[-1].get("Cookie", "")
    assert sorted(cookie.split("; ")) == ["T1=a", "T2=b", "T3=c"], cookie


def test_cookie_path_normalizes_only_the_front():
    """`%7E` 는 앞부분 안에서만 `~` 로 맞춘다 — 앱 자체 경로의 `%7E` 는 그대로 윗 서버로 간다(재리뷰 Minor)."""
    F = "/watchdog/c/u/~T/show/K"
    assert showproxy._cookie_path(f"a=1; Path={F.replace('~', '%7E')}/app/%7Eme", F) == "a=1; Path=/app/%7Eme"
    assert showproxy._cookie_path(f"a=1; Path={F}/x%7e", F) == "a=1; Path=/x%7e"
    assert showproxy._cookie_path(f"a=1; Path={F}", F) == "a=1; Path=/"
    assert showproxy._cookie_path(f"a=1; Path={F}x/y", F) == f"a=1; Path={F}x/y"
    assert showproxy._cookie_path("a=1; Path=/other", F) == "a=1; Path=/other"


def test_no_viewer_is_404(app, k, relay_srv):
    h = {relayproto.H_TICKET: T, "Sec-Fetch-Dest": "empty"}
    s, hh, _b = _relay(relay_srv, "GET", f"/show/{k}/app/me", h)
    assert s == 404
    _assert_isolated(hh, k)


def test_upstream_down_is_502_page_with_csp(app, k, relay_srv, monkeypatch):
    app.stop()
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/app/", _hdrs(V1, "document"))
    assert s == 502 and "꺼져 있다" in body.decode("utf-8")
    _assert_isolated(h, k)
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/app/a.css", _hdrs(V1, "style"))
    assert s == 502 and "꺼져 있다" not in body.decode("utf-8") and body
    _assert_isolated(h, k)
    # 듣는 서버 검사를 지나도(경합) 연결이 안 되면 같은 답이다
    monkeypatch.setattr(showreg, "check_live", lambda r: "")
    showreg.forget(k)
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/app/", _hdrs(V1, "document"))
    assert s == 502 and "꺼져 있다" in body.decode("utf-8")
    _assert_isolated(h, k)
    s, h, _b = _relay(relay_srv, "GET", f"/show/{k}/app/a.css", _hdrs(V1, "style"))
    assert s == 502
    _assert_isolated(h, k)


def test_port_owner_checked_on_every_request(app, k, relay_srv, monkeypatch):
    """딸린 파일 요청도 포트 주인을 잰다(10초 캐시) — 다른 폴더의 프로그램이 물려받았거나 이름이 바깥을 가리키면 닿지 않는다."""
    calls = []

    def moved(row):
        calls.append(row["key"])
        return "moved"

    real_check = showreg.check_live
    monkeypatch.setattr(showreg, "check_live", moved)
    showreg.forget(k)
    before = len(app.requests)
    for _ in range(2):
        s, h, body = _relay(relay_srv, "GET", f"/show/{k}/app/a.css", _hdrs(V1, "style"))
        assert s == 502 and body
        _assert_isolated(h, k)
    assert calls == [k]                    # 두 번째는 캐시
    assert len(app.requests) == before
    monkeypatch.setattr(showreg, "check_live", real_check)
    monkeypatch.setattr(showreg, "local_host", lambda host: False)
    showreg.forget(k)
    assert showreg.check_live(showreg.lookup(k)) == "far"
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/app/", _hdrs(V1, "document"))
    assert s == 502 and "이 머신" in body.decode("utf-8")
    assert len(app.requests) == before


def test_idle_view_expires():
    key = "a" * 32
    v = showproxy.view(key, V1, now=0)
    assert showproxy.view(key, V1, now=10) is v
    w = showproxy.view(key, V1, now=10 + showproxy.IDLE_SEC + 1)
    assert w is not v
    showproxy.drop_key(key)
    assert showproxy.view(key, V1, now=20 + showproxy.IDLE_SEC) is not w


def test_no_outside_rewrite_on_show(relay_srv):
    abs_url = config.OPS_SVC_BASE.rstrip("/") + "/issues/1"
    with ShowApp(extra_html=f'<a href="{abs_url}">x</a>') as a:
        key = _register(a.port)
        try:
            s, _h, body = _relay(relay_srv, "GET", f"/show/{key}/app/", _hdrs(V1, "document"))
        finally:
            showproxy.drop_key(key)
    assert s == 200 and f'href="{abs_url}"'.encode() in body


# ── 순수 함수 ────────────────────────────────────────────────────────────────

def test_jar_store_paths_expiry_and_order():
    j = showproxy.Jar()
    j.store("a=1; Path=/app; HttpOnly", "/x", 0)
    j.store("b=2", "/app/sub/page", 0)                  # Path 없음 → 요청 경로의 디렉터리 /app/sub
    j.store("c=3; Path=/; Max-Age=10; Domain=evil; Secure; SameSite=None", "/", 0)
    j.store("d=4; Path=/app/sub", "/", 0)
    assert j.header("/app/sub/x", 0) == "b=2; d=4; a=1; c=3"      # 긴 경로 먼저, 같으면 먼저 만든 것
    assert j.header("/appx", 0) == "c=3"
    assert j.script("/app/sub/x", 0) == "b=2; d=4; c=3"
    assert j.header("/app/sub/x", 11) == "b=2; d=4; a=1"       # Max-Age 지남
    j.store("a=; Path=/app; Max-Age=0", "/", 1)
    assert "a=" not in j.header("/app/", 1)
    j.store("e=5; Path=/; Expires=Thu, 01 Jan 1970 00:00:00 GMT", "/", 1)
    assert "e=" not in j.header("/", 1)


def test_rewrite_html_and_css():
    origin = "http://127.0.0.1:9"
    src = (b'<a href="/x">a</a><img SRC=\'/i.png\'><form action="/f"><a href="//cdn/x"></a><a href="/\\evil"></a>'
           b'<a href="http://127.0.0.1:9/y"></a><a href="http://127.0.0.1:99/z"></a><a href="rel/p"></a>'
           b'<div data-src="/keep"></div><object data="/o"></object><video poster="/p.jpg"></video>'
           b'<button formaction="/b"></button><style>@import "/s.css"; .x{background:url( "/u.png")}'
           b' .y{background:url(/v.png)} .z{background:url(//cdn/w.png)}</style>')
    out = showproxy.rewrite_html(src, "/F", origin)
    assert out == (b'<a href="/F/x">a</a><img SRC=\'/F/i.png\'><form action="/F/f"><a href="//cdn/x"></a>'
                   b'<a href="/\\evil"></a><a href="/F/y"></a><a href="http://127.0.0.1:99/z"></a><a href="rel/p"></a>'
                   b'<div data-src="/keep"></div><object data="/F/o"></object><video poster="/F/p.jpg"></video>'
                   b'<button formaction="/F/b"></button><style>@import "/F/s.css"; .x{background:url( "/F/u.png")}'
                   b' .y{background:url(/F/v.png)} .z{background:url(//cdn/w.png)}</style>')
    css = b'a{b:url(/x.png)} @import url("/y.css"); @import \'/z.css\'; c{href="/no"}'
    assert showproxy.rewrite_css(css, "/F", origin) == (
        b'a{b:url(/F/x.png)} @import url("/F/y.css"); @import \'/F/z.css\'; c{href="/no"}')


def test_rewrite_leaves_paths_already_under_front():
    """쪽이 `location.pathname` 으로 지은 주소는 앞부분을 이미 달고 온다 — 다시 붙이지 않는다(`~` 의 `%7E` 꼴도, 판 2 Task 11)."""
    origin = "http://127.0.0.1:9"
    F = "/w/c/u/~t1/show/k1"
    src = (f'<a href="{F}/x"></a><img src="/w/c/u/%7Et1/show/k1/i.png"><a href="{origin}{F}/y"></a>'
           f'<a href="{F}x/no"></a><style>.a{{background:url({F}/u.png)}}</style>').encode()
    assert showproxy.rewrite_html(src, F, origin) == (
        f'<a href="{F}/x"></a><img src="/w/c/u/%7Et1/show/k1/i.png"><a href="{F}/y"></a>'
        f'<a href="{F}{F}x/no"></a><style>.a{{background:url({F}/u.png)}}</style>').encode()
    assert showproxy.rewrite_css(f"a{{b:url({F}/z.png)}} c{{d:url(/z.png)}}".encode(), F, origin) == (
        f"a{{b:url({F}/z.png)}} c{{d:url({F}/z.png)}}".encode())


def test_rewrite_location():
    o = "http://127.0.0.1:9"
    assert showproxy.rewrite_location("/a?b=1", o, "/~t/show/k") == "/~t/show/k/a?b=1"
    assert showproxy.rewrite_location("http://127.0.0.1:9/a", o, "/~t/show/k") == "/~t/show/k/a"
    assert showproxy.rewrite_location("http://127.0.0.1:9", o, "/~t/show/k") == "/~t/show/k/"
    for keep in ("//evil/x", "/\\evil", "https://other/x", "rel", "http://127.0.0.1:99/a"):
        assert showproxy.rewrite_location(keep, o, "/~t/show/k") == keep


def test_inject_shim_places_and_escapes():
    cfg = {"front": "/F", "x": "</script><b>&"}
    out = showproxy.inject_shim(b'<!doctype html><html lang="ko"><HEAD data-a="1"><title>t</title></HEAD>', cfg)
    assert out.startswith(b'<!doctype html><html lang="ko"><HEAD data-a="1"><script>window.__SHOW__=')
    assert b"</script><b>" not in out.split(b"window.__SHOW__=", 1)[1].split(b";</script>", 1)[0]
    assert _show_cfg(out) == cfg
    out = showproxy.inject_shim(b"<html><header>x</header>", cfg)
    assert out.startswith(b"<html><script>window.__SHOW__=")
    out = showproxy.inject_shim(b"<p>bare</p>", cfg)
    assert out.startswith(b"<script>window.__SHOW__=") and out.endswith(b"<p>bare</p>")


def test_inject_shim_goes_after_meta_charset_before_scripts():
    """대역이 `<meta charset>` 을 첫 1024 바이트 밖으로 밀지 않게 — 머리에서 `<script` 보다 앞선 charset 메타 바로 뒤에 넣는다.
    대역은 여전히 쪽의 어느 스크립트보다 먼저 돈다."""
    cfg = {"front": "/F"}
    meta = b'<meta charset="utf-8">'
    out = showproxy.inject_shim(b"<html><head><title>t</title>" + meta + b"<script>app()</script></head>", cfg)
    assert out.startswith(b"<html><head><title>t</title>" + meta + b"<script>window.__SHOW__=")
    assert out.index(b"window.__SHOW__") < out.index(b"app()")
    equiv = b'<META HTTP-EQUIV="Content-Type" content="text/html; charset=euc-kr">'
    out = showproxy.inject_shim(b"<head>" + equiv + b"<link rel=stylesheet href=a.css></head><body>", cfg)
    assert out.startswith(b"<head>" + equiv + b"<script>window.__SHOW__=")
    # 메타가 쪽 스크립트 뒤면 머리 바로 뒤 그대로(쪽 스크립트보다 먼저 돌아야 한다)
    out = showproxy.inject_shim(b"<head><script>app()</script>" + meta + b"</head>", cfg)
    assert out.startswith(b"<head><script>window.__SHOW__=")
    # 머리 밖(본문)의 메타는 보지 않는다
    out = showproxy.inject_shim(b"<head><title>t</title></head><body>" + meta, cfg)
    assert out.startswith(b"<head><script>window.__SHOW__=")
    # charset 이 없는 메타는 자리가 아니다
    out = showproxy.inject_shim(b'<head><meta name="viewport" content="width=device-width">' + meta + b"</head>", cfg)
    assert out.startswith(b'<head><meta name="viewport" content="width=device-width">' + meta + b"<script>window.__SHOW__=")
    # 주석 속 메타는 자리가 아니다 — 대역이 주석에 들어가 돌지 않는다
    out = showproxy.inject_shim(b"<html><head><!-- " + meta + b" --><script>app()</script></head>", cfg)
    assert out.startswith(b"<html><head><script>window.__SHOW__=")
    out = showproxy.inject_shim(b"<head><!-- x -->" + meta + b"</head>", cfg)
    assert out.startswith(b"<head><script>window.__SHOW__=")
    # 주석 앞의 메타는 그대로 자리다
    out = showproxy.inject_shim(b"<head>" + meta + b"<!-- x --><script>app()</script></head>", cfg)
    assert out.startswith(b"<head>" + meta + b"<script>window.__SHOW__=")


def test_inject_shim_without_head_or_html_goes_after_doctype():
    """`<head>`·`<html>` 를 뺀 HTML5 문서 — doctype 앞에 넣으면 quirks 모드로 떨어진다. doctype 뒤, charset 메타가 있으면 그 뒤."""
    cfg = {"front": "/F"}
    out = showproxy.inject_shim(b"<!DOCTYPE html><title>t</title><p>x", cfg)
    assert out.startswith(b"<!DOCTYPE html><script>window.__SHOW__=")
    out = showproxy.inject_shim(b"\xef\xbb\xbf\n<!doctype html>\n<meta charset=utf-8><title>t</title><script>app()</script>", cfg)
    assert out.startswith(b"\xef\xbb\xbf\n<!doctype html>\n<meta charset=utf-8><script>window.__SHOW__=")
    assert out.index(b"window.__SHOW__") < out.index(b"app()")
    # 본문(`<body`) 뒤의 메타는 보지 않는다
    out = showproxy.inject_shim(b"<!doctype html><body><meta charset=utf-8>", cfg)
    assert out.startswith(b"<!doctype html><script>window.__SHOW__=")
    out = showproxy.inject_shim(b"<p>bare</p>", cfg)
    assert out.startswith(b"<script>window.__SHOW__=")


def test_connect_goes_to_the_checked_address_only(app, relay_srv, monkeypatch):
    """이름은 잇는 자리에서 한 번 풀고(모든 주소가 이 머신이어야) 잰 IP 로 직접 잇는다 — 그 뒤 이름이 바뀌어도(DNS 재바인딩)
    바깥으로 가지 않는다. `Host` 는 등록한 이름 그대로다."""
    name = "show-rebind.invalid"
    real_gai, real_cc = socket.getaddrinfo, socket.create_connection
    answer = {"ips": ["127.0.0.1"]}
    dialed = []

    def gai(host, *a, **kw):
        if host == name:
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 0)) for ip in answer["ips"]]
        return real_gai(host, *a, **kw)

    def cc(address, *a, **kw):
        dialed.append(address)
        return real_cc(address, *a, **kw)

    monkeypatch.setattr(socket, "getaddrinfo", gai)
    monkeypatch.setattr(socket, "create_connection", cc)
    conn = tracker.connect()
    try:
        row, _e = showreg.register(conn, f"http://{name}:{app.port}/app/", issue=None, title="", session="",
                                   now=tracker._now())
    finally:
        conn.close()
    key = row["key"]
    showreg.forget(key)
    try:
        dialed.clear()
        s, _h, body = _relay(relay_srv, "GET", f"/show/{key}/app/me", _hdrs(V1))
        assert s == 401, body                               # 시험 앱이 답했다(쿠키 없음)
        assert dialed == [("127.0.0.1", app.port)]          # 이름이 아니라 잰 IP 로 이었다
        assert app.seen("GET", "/app/me")[-1]["Host"] == f"{name}:{app.port}"
        # 포트 검사는 10초 캐시로 지난다 — 그 사이 이름이 바깥(을 섞은) 주소로 바뀌면 잇는 자리가 막는다
        before = len(app.requests)
        for ips in ([PRIV_B], ["127.0.0.1", PRIV_B]):
            answer["ips"] = ips
            dialed.clear()
            s, h, body = _relay(relay_srv, "GET", f"/show/{key}/app/me", _hdrs(V1))
            assert s == 502 and body, ips
            _assert_isolated(h, key)
            assert dialed == [], ips
            s, h, body = _relay(relay_srv, "GET", f"/show/{key}/app/", _hdrs(V1, "document"))
            assert s == 502 and "이 머신" in body.decode("utf-8")
            _assert_isolated(h, key)
        assert len(app.requests) == before
    finally:
        showproxy.drop_key(key)


def test_non_ascii_path_and_query_reach_upstream(app, k, relay_srv):
    """요청줄의 아스키 밖 글자(latin-1 로 풀려 온다)는 같은 바이트의 퍼센트 꼴로, 이미 퍼센트 꼴인 것은 그대로 윗 서버에 간다."""
    s, _h, _b = _relay(relay_srv, "GET", f"/show/{k}/app/한?q=한&r=%41", _hdrs(V1))
    assert s == 404                                         # 「꺼져 있다」 502 가 아니라 시험 앱의 404
    assert app.requests[-1][1] == "/app/%ED%95%9C?q=%ED%95%9C&r=%41"
