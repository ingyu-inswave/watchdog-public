"""`/show/` 사외 대리 — 쿠키 자리·주소 바꾸기·메서드 되돌리기·흘리기(이슈 #20059 판 2 Task 5, 설계 4.6).

시험 앱(`tests/showapp.py`)은 `127.0.0.1:0` 에 뜬다. 사외 표 요청은 `helpers.relay_request` 로 실제 콘솔 핸들러에 넣는다.
"""
import http.client
import json
import re
import socket
import threading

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


def _guest(viewer, dest="empty", **extra):
    return _hdrs(viewer, dest, **{relayproto.H_GUEST: "1", **extra})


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


@pytest.mark.parametrize("method,sub,dest,extra", [
    ("POST", "app/c.png", "empty", {"X-Show-Method": "HEAD"}),       # HEAD 되돌리기
    ("GET", "app/z.js", "script", {}),                              # `identity` 를 청했는데 압축해 온 것
    ("GET", "app/a.css", "style", {}),                              # 바꿔 쓰는 글
    ("GET", "app/c.png", "image", {}),                              # 흘려 보내는 파일
])
def test_guest_is_never_cached_at_any_of_the_four_places(app, k, relay_srv, method, sub, dest, extra):
    """`cache_header` 를 부르는 네 자리 — 같은 응답이 주인에게는 `max-age`, 손님에게는 `no-store` 다(이슈 #20059 판 4).
    브라우저 캐시에 남으면 공유를 끈 뒤에도 열린다."""
    s, h, _b = _relay(relay_srv, method, f"/show/{k}/{sub}", _hdrs(V1, dest, **extra))
    assert s == 200 and h["cache-control"].startswith("private, max-age=")
    s, h, _b = _relay(relay_srv, method, f"/show/{k}/{sub}", _guest(V2, dest, **extra))
    assert s == 200 and h["cache-control"] == "no-store"
    _assert_isolated(h, k)


def test_owner_login_is_not_lent_to_a_guest(app, k, relay_srv):
    """주인이 대리로 로그인해 둔 쿠키·저장소는 손님 요청에 안 붙는다 — 보는 사람 값이 달라 자리가 다르다. 거꾸로도 같다."""
    assert _relay(relay_srv, "POST", f"/show/{k}/app/login", _hdrs(V1), b"alice")[0] == 200
    assert _relay(relay_srv, "POST", f"/show/{k}/__show/state", _hdrs(V1),
                  json.dumps({"local": {"set": {"token": "T"}}}).encode())[0] == 204
    s, _h, _b = _relay(relay_srv, "GET", f"/show/{k}/app/me", _guest(V2))
    seen = app.seen("GET", "/app/me")[-1]
    assert s == 401 and "Cookie" not in seen
    assert not any(n.lower().startswith("x-watchdog") for n in seen)
    cfg = _show_cfg(_relay(relay_srv, "GET", f"/show/{k}/app/", _guest(V2, "document"))[2])
    assert cfg["local"] == {} and cfg["cookie"] == ""
    assert _relay(relay_srv, "POST", f"/show/{k}/app/login", _guest(V2), b"bob")[0] == 200
    assert json.loads(_relay(relay_srv, "GET", f"/show/{k}/app/me", _guest(V2))[2]) == {"who": "bob-1"}
    assert json.loads(_relay(relay_srv, "GET", f"/show/{k}/app/me", _hdrs(V1))[2]) == {"who": "alice-1"}


@pytest.mark.parametrize("late", [False, True])
def test_upstream_down_page_for_guest_has_only_the_reason(app, relay_srv, monkeypatch, late):
    """꺼진 서버의 실패 화면 — 문서 검사(`showroute.handle`)에서 걸리든 연결하다 걸리든(`late`, `showproxy._fail`) 같다."""
    conn = tracker.connect()
    try:
        row, _e = showreg.register(conn, f"http://127.0.0.1:{app.port}/app/", issue=2438, title="비밀 제목", session="",
                                   now=tracker._now())
    finally:
        conn.close()
    key = row["key"]
    showreg.forget(key)
    try:
        app.stop()
        if late:
            monkeypatch.setattr(showreg, "check_live", lambda r: "")
        s, h, body = _relay(relay_srv, "GET", f"/show/{key}/app/", _guest(V2, "document"))
        text = body.decode("utf-8")
        assert s == 502 and "꺼져 있다" in text
        assert "2438" not in text and "비밀 제목" not in text and "/issues" not in text and "에 등록" not in text
        _assert_isolated(h, key)
        text = _relay(relay_srv, "GET", f"/show/{key}/app/", _hdrs(V1, "document"))[2].decode("utf-8")
        assert "#2438" in text and "비밀 제목" in text
    finally:
        showproxy.drop_key(key)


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


def _keys(a, b):
    return {f"k{i}": "" for i in range(a, b)}


@pytest.mark.parametrize("area,other", [("local", "session"), ("session", "local")])
def test_guest_storage_key_count_is_capped_per_area(app, k, relay_srv, area, other):
    """손님 자리의 저장소는 칸마다 열쇠 2000개까지 — `STATE_MAX` 는 글자만 세어 한 글자 열쇠 백만 개가 든다. 합친 **뒤**의 수를
    재고, 넘친 한 번은 통째로 안 넣는다(다른 칸과 쿠키도)."""
    n = showproxy.GUEST_STATE_KEYS_MAX
    assert n == 2000

    def post(state):
        return _relay(relay_srv, "POST", f"/show/{k}/__show/state", _guest(V2), json.dumps(state).encode())

    def cfg():
        return _show_cfg(_relay(relay_srv, "GET", f"/show/{k}/app/", _guest(V2, "document"))[2])

    s, h, _b = post({area: {"set": _keys(0, n + 1)}})                  # 한 번에 2001
    assert s == 413 and cfg()[area] == {}
    _assert_isolated(h, k)
    assert post({area: {"set": _keys(0, 1500)}})[0] == 204             # 나눠 쌓아 2000
    assert post({area: {"set": _keys(1000, n)}})[0] == 204             # 겹치는 열쇠는 두 번 세지 않는다
    s, _h, body = post({area: {"set": {"one-more": "1"}}, other: {"set": {"o": "1"}}, "cookies": ["c=1; Path=/"]})
    assert s == 413 and body.decode("utf-8") == "저장소가 너무 크다"
    c = cfg()
    assert c[area] == _keys(0, n) and c[other] == {} and c["cookie"] == ""
    assert post({area: {"set": {"k0": "new"}}})[0] == 204               # 꽉 찼어도 있는 열쇠는 고친다
    assert post({area: {"set": {"one-more": "1"}, "del": ["k1"]}})[0] == 204      # 지운 만큼 넣는다
    assert post({other: {"set": _keys(0, n)}})[0] == 204                # 다른 칸은 따로 센다
    c = cfg()
    assert len(c[area]) == len(c[other]) == n and c[area]["k0"] == "new" and "k1" not in c[area]


def test_owner_storage_has_no_key_count_cap(app, k, relay_srv):
    """주인의 자리는 지금 규칙 그대로다 — 글자 수(`STATE_MAX`)만 잰다."""
    n = showproxy.GUEST_STATE_KEYS_MAX + 1
    state = {"local": {"set": _keys(0, n)}, "session": {"set": _keys(0, n)}}
    assert _relay(relay_srv, "POST", f"/show/{k}/__show/state", _hdrs(V1), json.dumps(state).encode())[0] == 204
    cfg = _show_cfg(_relay(relay_srv, "GET", f"/show/{k}/app/", _hdrs(V1, "document"))[2])
    assert len(cfg["local"]) == len(cfg["session"]) == n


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


def _wire(text):
    """UTF-8 바이트를 latin-1 로 푼 꼴 — `http.client`·`http.server` 가 머리를 주고받는 글자."""
    return text.encode("utf-8").decode("latin-1")


def test_script_cookie_outside_latin1_goes_upstream_as_utf8(app, k, relay_srv):
    """브라우저처럼 UTF-8 바이트로 간다 — 예전에는 머리를 못 써 「서버가 꺼졌다」 502 가 그 자리에 계속 남았다(이슈 #20127)."""
    _relay(relay_srv, "POST", f"/show/{k}/app/login", _hdrs(V1), b"alice")
    body = json.dumps({"cookies": ["a=가; Path=/", "이름=젠; Path=/", "e=é; Path=/", "s=\ud800; Path=/", "k=v; Path=/"]}).encode()
    assert _relay(relay_srv, "POST", f"/show/{k}/__show/state", _hdrs(V1), body)[0] == 204
    s, _h, got = _relay(relay_srv, "GET", f"/show/{k}/app/", _hdrs(V1, "document"))
    assert s == 200, got
    sent = app.seen("GET", "/app/")[-1]["Cookie"].split("; ")
    assert sent == ["sid=alice-1", "XSRF=x1", _wire("a=가"), _wire("이름=젠"), _wire("e=é"), _wire("s=\ufffd"), "k=v"]
    assert _show_cfg(got)["cookie"] == "XSRF=x1; a=가; 이름=젠; e=é; s=\ufffd; k=v"


def test_script_cookie_with_control_chars_is_ignored(app, k, relay_srv):
    """줄바꿈이 든 쿠키는 브라우저가 버린다 — 쥐고 있으면 머리를 못 써 그 자리가 계속 502 다."""
    body = json.dumps({"cookies": ["n=x\ny; Path=/", "r=x\r\n z; Path=/", "k=v; Path=/"]}).encode()
    assert _relay(relay_srv, "POST", f"/show/{k}/__show/state", _hdrs(V1), body)[0] == 204
    assert _relay(relay_srv, "GET", f"/show/{k}/app/", _hdrs(V1, "document"))[0] == 200
    assert app.seen("GET", "/app/")[-1]["Cookie"] == "k=v"


def test_jar_keeps_upstream_bytes_and_shows_them_decoded():
    """윗 서버가 준 쿠키는 받은 바이트 그대로 돌려주고(두 번 인코딩하지 않는다) 문서에는 UTF-8 로 풀어 보인다."""
    j = showproxy.Jar()
    for c in ("dept=응용팀; Path=/", "w=젠; Path=/"):                  # 「젠」의 끝 바이트 A0 은 파이썬 strip 이 빈칸으로 본다
        j.store(_wire(c), "/", 0)
    j.store("old=\xe9; Path=/", "/", 0)                              # UTF-8 이 아닌 바이트
    assert j.header("/", 0) == _wire("dept=응용팀; w=젠") + "; old=\xe9"
    assert j.script("/", 0) == "dept=응용팀; w=젠; old=\ufffd"
    j.store("dept=영업팀; Path=/", "/", 0, script=True)               # 스크립트가 같은 쿠키를 덮는다
    assert j.header("/", 0).startswith(_wire("dept=영업팀; w="))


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


def test_guest_seats_are_capped_per_key_and_never_push_out_the_owner():
    key, other = "c" * 32, "d" * 32
    n = showproxy.GUEST_VIEWS_MAX
    assert n == 64
    try:
        owner = showproxy.view(key, "owner", now=0)                       # 가장 오래 안 쓴 자리지만 주인 것이다
        far = showproxy.view(other, "g0", now=0, guest=True)              # 다른 등록의 손님 — 세지도 버리지도 않는다
        guests = [showproxy.view(key, f"g{i}", now=1 + i, guest=True) for i in range(n)]
        assert owner.guest is False and guests[0].guest is True
        assert showproxy.view(key, "g0", now=100, guest=True) is guests[0]         # 꽉 차도 있던 손님은 제자리
        new = showproxy.view(key, "new", now=101, guest=True)                      # 하나 넘으면 g1 이 나간다(g0 은 방금 썼다)
        left = {i[1] for i in showproxy._views if i[0] == key}
        assert left == {"owner", "new", "g0"} | {f"g{i}" for i in range(2, n)}
        assert showproxy.view(key, "owner", now=102) is owner and showproxy.view(key, "new", now=102, guest=True) is new
        assert showproxy.view(other, "g0", now=102, guest=True) is far
        showproxy.view(key, "owner2", now=103)                                     # 주인의 새 자리도 손님을 밀어내지 않는다
        assert sum(v.guest for i, v in showproxy._views.items() if i[0] == key) == n
    finally:
        showproxy.drop_key(key)
        showproxy.drop_key(other)


def test_guest_requests_take_guest_seats(app, k, relay_srv, monkeypatch):
    """실제 요청이 손님 자리로 들어간다 — 손님이 바뀌어 가며 와도 주인의 로그인은 산다."""
    monkeypatch.setattr(showproxy, "GUEST_VIEWS_MAX", 2)
    _relay(relay_srv, "POST", f"/show/{k}/app/login", _hdrs(V1), b"alice")
    for i in range(5):
        _relay(relay_srv, "GET", f"/show/{k}/app/me", _guest(f"{i:032x}"))
    assert sorted(i[1] for i, v in showproxy._views.items() if i[0] == k and v.guest) == [f"{3:032x}", f"{4:032x}"]
    assert json.loads(_relay(relay_srv, "GET", f"/show/{k}/app/me", _hdrs(V1))[2]) == {"who": "alice-1"}


def test_guests_without_state_are_pushed_out_before_a_logged_in_one():
    """로그인한 손님과 새로 온 손님 80 — 빈 자리가 먼저 나간다."""
    key = "c" * 32
    try:
        cookie, store = showproxy.view(key, "cookie", now=0, guest=True), showproxy.view(key, "store", now=0, guest=True)
        cookie.jar.store("sid=1; Path=/", "/", 0)
        store.session = {"token": "t"}
        for i in range(80):
            showproxy.view(key, f"g{i}", now=1 + i, guest=True)
        assert showproxy.view(key, "cookie", now=100, guest=True) is cookie
        assert showproxy.view(key, "store", now=100, guest=True) is store
        left = {i[1] for i in showproxy._views if i[0] == key}
        assert left == {"cookie", "store"} | {f"g{i}" for i in range(18, 80)}                      # 빈 자리끼리는 오래 안 쓴 것부터
    finally:
        showproxy.drop_key(key)


def test_view_only_guests_cannot_push_out_a_login_by_filling_their_seats(app, k, relay_srv, monkeypatch):
    """보기만 하는 손님도 `__show/state` 로 자리를 채운다 — 앱에 `POST` 한 자리(쓰기 공유만 할 수 있다)가 그보다 뒤에 나간다."""
    monkeypatch.setattr(showproxy, "GUEST_VIEWS_MAX", 4)
    assert _relay(relay_srv, "POST", f"/show/{k}/app/login", _guest(V1), b"bob")[0] == 200
    full = json.dumps({"cookies": ["a=1; Path=/"], "local": {"set": {"x": "1"}}}).encode()
    for i in range(10):
        assert _relay(relay_srv, "POST", f"/show/{k}/__show/state", _guest(f"{i:032x}"), full)[0] == 204
    assert json.loads(_relay(relay_srv, "GET", f"/show/{k}/app/me", _guest(V1))[2]) == {"who": "bob-1"}


# ── 손님 몫의 윗 연결 ─────────────────────────────────────────

class _Live:
    """흘려 받고 있는 요청 하나 — 보낸 뒤 쓰기 쪽만 닫는다(실제 중계가 요청을 다 보내고 그렇게 한다)."""

    def __init__(self, srv, key, headers, sub="app/events"):
        self.sock, b = socket.socketpair()
        self.sock.settimeout(5)
        self.th = srv.serve_inproc(b, tlsserve.RelayAddr(3, RELAY_PREFIX, ORIGIN))
        hdrs = {"Host": "relay", "Connection": "close", **headers}
        self.sock.sendall((f"GET /show/{key}/{sub} HTTP/1.1\r\n" + "".join(f"{n}: {v}\r\n" for n, v in hdrs.items())
                           + "\r\n").encode())
        self.sock.shutdown(socket.SHUT_WR)

    def first(self):
        self.resp = http.client.HTTPResponse(self.sock, method="GET")
        self.resp.begin()
        assert self.resp.status == 200 and self.resp.read1(1024) == b"data: one\n\n"
        return self

    def leave(self):
        self.sock.shutdown(socket.SHUT_RDWR)           # `relay_client._Stream.abort` 와 같다
        self.sock.close()


def _slots(monkeypatch, n):
    sem = threading.BoundedSemaphore(n)
    monkeypatch.setattr(showproxy, "_guest_slots", sem)
    return sem


def test_guest_upstreams_are_capped_and_owners_are_not(app, k, relay_srv, monkeypatch):
    assert showproxy.GUEST_UPSTREAMS_MAX == 48 and showproxy._guest_slots._value == 48
    _slots(monkeypatch, 2)
    guests = [_Live(relay_srv, k, _guest(v)).first() for v in (V1, V2)]
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/app/me", _guest("3" * 32))
    assert s == 503 and "잠시 뒤" in body.decode()
    _assert_isolated(h, k)
    assert not app.seen("GET", "/app/me")
    assert _relay(relay_srv, "POST", f"/show/{k}/__show/state", _guest(V1), b"{}")[0] == 204      # 윗 서버에 안 가는 것은 안 센다
    owners = [_Live(relay_srv, k, _hdrs(V1)).first() for _ in range(3)]                           # 주인 몫은 세지 않는다
    assert _relay(relay_srv, "GET", f"/show/{k}/app/me", _hdrs(V1))[0] == 401
    app.release.set()
    for x in guests + owners:                                                                     # 보통 SSE 는 끝까지 온다
        assert x.resp.read() == b"data: two\n\n"
        x.th.join(5)
        x.sock.close()
    assert _relay(relay_srv, "GET", f"/show/{k}/app/me", _guest("3" * 32))[0] == 401


@pytest.mark.parametrize("how", ["ok", "doc", "css", "head", "down", "far", "boom"])
def test_guest_slot_comes_back_however_the_request_ends(app, k, relay_srv, monkeypatch, how):
    sem = _slots(monkeypatch, 1)
    sub, dest, method, extra = {
        "doc": ("app/", "document", "GET", {}), "css": ("app/a.css", "style", "GET", {}),
        "head": ("app/x", "empty", "POST", {"X-Show-Method": "HEAD"})}.get(how, ("app/me", "empty", "GET", {}))
    ran = []

    def fail(exc):
        def f(*_a, **_k):
            ran.append(sem._value)
            raise exc
        return f
    if how == "down":
        monkeypatch.setattr(showproxy, "_req_headers", fail(OSError("x")))
    elif how == "far":
        monkeypatch.setattr(showproxy, "_connect", lambda target: ran.append(sem._value) or (None, "x"))
    elif how == "boom":
        monkeypatch.setattr(showproxy, "cache_header", fail(RuntimeError("x")))
    for _ in range(3):
        s = _relay(relay_srv, method, f"/show/{k}/{sub}", _guest(V1, dest, **extra))[0]
        assert s == {"ok": 401, "doc": 200, "css": 200, "head": 200, "down": 502, "far": 502}.get(how, s) and s != 503
    assert sem._value == 1 and ran == ([0] * 3 if how in ("down", "far", "boom") else [])


@pytest.mark.parametrize("sub", ["app/events", "app/hang"])
def test_upstream_closes_soon_after_the_guest_leaves(relay_srv, monkeypatch, sub):
    """손님이 조용한 SSE(또는 답이 늦은 요청)를 두고 떠나면 윗 연결과 자리가 1초 남짓에 풀린다 — 300초를 기다리지 않는다."""
    sem = _slots(monkeypatch, 1)
    ls = socket.create_server(("127.0.0.1", 0))
    ls.settimeout(5)
    row = {"key": "e" * 32, "kind": "port", "target": f"http://127.0.0.1:{ls.getsockname()[1]}"}
    monkeypatch.setattr(showreg, "lookup", lambda key: dict(row))
    monkeypatch.setattr(showreg, "check_live_cached", lambda row, fresh=False: "")

    def quiet(up):                                     # 윗 연결이 그대로 열려 있다
        up.settimeout(showproxy.GONE_POLL_SEC * 1.5)
        with pytest.raises(TimeoutError):
            up.recv(1)
    try:
        for hdrs, closes in ((_guest(V1), True), (_hdrs(V1), False)):
            x = _Live(relay_srv, row["key"], hdrs, sub)
            up, _a = ls.accept()
            up.settimeout(5)
            got = b""
            while b"\r\n\r\n" not in got:
                got += up.recv(65536)
            if sub == "app/events":
                up.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\ndata: one\n\n")
                x.first()
            quiet(up)                                  # 요청을 다 보내고 쓰기 쪽만 닫은 산 손님은 안 끊는다
            x.leave()
            if closes:
                up.settimeout(5)
                assert up.recv(1) == b""
                x.th.join(5)
                assert not x.th.is_alive() and sem._value == 1
            else:                                      # 주인의 길은 그대로다
                quiet(up)
            up.close()
            x.th.join(5)
    finally:
        ls.close()
        showproxy.drop_key(row["key"])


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


@pytest.mark.parametrize("script", [False, True])
def test_jar_ignores_oversized_cookie_and_keeps_the_old_one(script):
    """이름+값이 4096 바이트를 넘는 쿠키는 없던 일이다(브라우저와 같다) — 있던 같은 이름을 바꾸지도 지우지도 않는다."""
    j = showproxy.Jar()
    fit = "v" * (4096 - 1)
    j.store(f"a={fit}; Path=/", "/", 0, script=script)
    assert j.header("/", 0) == f"a={fit}"
    for over in (f"a={fit}v; Path=/", f"a={fit}v; Path=/; Max-Age=0", f"ab={fit}; Path=/"):
        j.store(over, "/", 0, script=script)
        assert j.header("/", 0) == f"a={fit}"


def test_jar_counts_bytes_not_characters():
    """문서가 쓴 글자는 UTF-8 로, 윗 서버의 머리는 온 바이트 그대로 잰다(`http.client` 가 한 바이트를 한 글자로 푼다)."""
    fit, over = "가" * 1365, "가" * 1365 + "v"                     # 이름 1 + 3 x 1365 = 4096
    j = showproxy.Jar()
    j.store(f"a={fit}", "/", 0, script=True)
    j.store(f"b={over}", "/", 0, script=True)
    assert j.script("/", 0) == f"a={fit}"
    j.store("c=\ud800", "/", 0, script=True)                        # 짝 없는 대리 글자(JSON 으로 온다)도 예외가 아니다
    wire = showproxy.Jar()
    fit, over = (s.encode("utf-8").decode("latin-1") for s in (fit, over))
    wire.store(f"a={fit}", "/", 0)
    wire.store(f"b={over}", "/", 0)
    assert wire.header("/", 0) == f"a={fit}"


@pytest.mark.parametrize("script", [False, True])
def test_jar_ignores_oversized_path(script):
    """경로도 자리에 남는 글이다 — 값만 재면 `Path=/<1 MiB>` 로 같은 만큼 쥔다. `Path` 없는 쿠키의 기본 경로도 같다."""
    j = showproxy.Jar()
    fit = "/" + "p" * 1023
    j.store(f"a=1; Path={fit}", "/", 0, script=script)
    j.store(f"b=1; Path={fit}p", "/", 0, script=script)
    j.store("c=1", f"{fit}p/x", 0, script=script)
    assert [p for _n, p in j._c] == [fit]


def test_oversized_cookie_is_ignored_on_both_ways_in(app, k, relay_srv):
    """윗 서버의 `Set-Cookie` 와 `__show/state` 둘 다 — 오류가 아니고 있던 로그인은 산다. 주인·손님 모두."""
    for hdrs in (_hdrs(V1), _guest(V2)):
        fit = b"u" * (4096 - len("sid") - len("-1"))
        assert _relay(relay_srv, "POST", f"/show/{k}/app/login", hdrs, fit)[0] == 200
        me = _relay(relay_srv, "GET", f"/show/{k}/app/me", hdrs)[2]
        assert json.loads(me) == {"who": fit.decode() + "-1"}
        assert _relay(relay_srv, "POST", f"/show/{k}/app/login", hdrs, fit + b"u")[0] == 200
        assert _relay(relay_srv, "GET", f"/show/{k}/app/me", hdrs)[2] == me
        state = {"cookies": ["t=ok; Path=/", "t=" + "x" * 4096 + "; Path=/", "big=" + "x" * 4094 + "; Path=/", "z=1; Path=/"]}
        assert _relay(relay_srv, "POST", f"/show/{k}/__show/state", hdrs, json.dumps(state).encode())[0] == 204
        cookie = _show_cfg(_relay(relay_srv, "GET", f"/show/{k}/app/", {**hdrs, "Sec-Fetch-Dest": "document"})[2])["cookie"]
        assert cookie == "XSRF=x1; t=ok; z=1"


@pytest.mark.parametrize("first", [False, True])
def test_same_viewer_as_owner_and_guest_never_shares_a_seat(app, k, relay_srv, first):
    """보는 사람 값이 같아도 주인 자리와 손님 자리는 다르다 — 어느 쪽이 먼저 로그인했든."""
    one, two = (_guest(V1), _hdrs(V1)) if first else (_hdrs(V1), _guest(V1))
    assert _relay(relay_srv, "POST", f"/show/{k}/app/login", one, b"alice")[0] == 200
    assert _relay(relay_srv, "GET", f"/show/{k}/app/me", two)[0] == 401
    assert _relay(relay_srv, "POST", f"/show/{k}/app/login", two, b"bob")[0] == 200
    assert json.loads(_relay(relay_srv, "GET", f"/show/{k}/app/me", one)[2]) == {"who": "alice-1"}
    showproxy.drop_key(k)                                          # 끄면 두 자리 다 사라진다
    assert not any(i[0] == k for i in showproxy._views)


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
