"""403·413 은 한 라우트 안에서 같은 형식이다(이슈 #737 발견 7).

옛 콘솔은 403 과 413 을 라우트마다 손으로 골라, 같은 CLI 라우트가 403 은 평문·413 은
HTML 이었다(attach·scope·spawn·merge-request), /api 는 403 JSON·413 HTML 이었다.
이제 둘 다 라우트 표의 `resp` 한 칸(`Handler._send_error`)을 거친다. 이 파일은 그
약속을 **표의 메타에서** 뽑아 진짜 소켓으로 잰다 — 누가 413 분기에 경로 특례를 다시
박거나 핸들러가 403 을 제 손으로 내면 여기서 선다. 새 라우트를 표에 넣으면 자동으로
그물 안에 들어온다.
"""
import pytest

import console
import plainchat
import tracker
from helpers import LiveConsole

TOKEN = "error-shape-token"
HUGE = str(10 ** 9)
FAMILY = {"html": "text/html", "plain": "text/plain", "json": "application/json"}


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "형식 그물", size="S")
        assert tracker.project_create(conn, "shape-key", "형식 그물 프로젝트")
    finally:
        conn.close()
    with LiveConsole() as lc:
        yield lc, iid


def _ctype(headers):
    return (headers.get("content-type") or "").split(";")[0].strip()


def _multipart(token):
    b = "shapeboundary"
    body = (f'--{b}\r\nContent-Disposition: form-data; name="token"\r\n\r\n'
            f"{token}\r\n--{b}--\r\n").encode()
    return body, f"multipart/form-data; boundary={b}"


def _path(route, iid):
    path = (route.label.replace("<id>", str(iid))
            .replace("<key>", "shape-key").replace("<file-op>", "<op>").replace("<동작>", "close").replace("<걸음>", "state").replace("<일>", "list").replace("<채널>", "a" * 32)
            .replace("<pid>", "a" * 32).replace("<n>", "1"))      # 사진 묶음(이슈 #20792) — 32자리가 아니면 없는 주소다
    # 「<op>」 자리는 그 행이 받는 실제 조작 이름으로 채운다 — 글자 그대로 두면 다른 행(HTML)으로 빠진다(이슈 #20061).
    for op in ("stop", "pin", "give", *plainchat.OPS):
        cand = path.replace("<op>", op)
        if "<op>" in path and console.POST_ROUTES.resolve("POST", cand) is route:
            return cand
    return path


def _forbidden(lc, route, path, extra=None):
    """토큰이 틀린 요청 — 헤더 토큰 라우트는 헤더 없이, 필드 토큰 라우트는
    multipart 필드에 틀린 값을 싣는다(필드를 안 실으면 400 으로 먼저 갈린다)."""
    headers = dict(extra or {})
    if route.auth == "field":
        body, ct = _multipart("wrong")
        headers["Content-Type"] = ct
    else:
        body = b"x=1"
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    return lc.request("POST", path, headers, body)


def _too_large(lc, path, extra=None):
    headers = {"Content-Type": "application/x-www-form-urlencoded",
               "Content-Length": HUGE, **(extra or {})}
    return lc.request("POST", path, headers, b"")


def _token_routes():
    # `tool` 행(바깥 도구 문, 이슈 #20434)은 표가 아니라 문 핸들러가 재고 토큰 없음은 401 이라 이 403 대조 밖이다 —
    # 그 행의 오류 꼴·413 은 tests/test_tooldoor_routes.py 가 잰다
    return [r for r in console.POST_ROUTES.routes() if r.auth not in ("none", "tool")]


def test_every_table_route_is_covered():
    """표의 모든 행이 토큰을 잰다 — 토큰 없는 행이 생기면 아래 403 대조가 그 행을
    조용히 건너뛴다. 그런 행이 필요해지면 이 테스트부터 고쳐 그 사실을 드러내라."""
    assert _token_routes() == [r for r in console.POST_ROUTES.routes() if r.auth != "tool"]


@pytest.mark.parametrize("route", _token_routes(), ids=lambda r: r.label)
def test_table_route_403_and_413_share_resp_family(live, route, monkeypatch):
    lc, iid = live
    monkeypatch.setenv("WATCHDOG_DOOR", "1")        # 기기 등록과 문을 다루는 주소는 문이 설 수 있는 관제소에만 있다(이슈 #20757)
    path = _path(route, iid)
    want = FAMILY[route.resp]
    s403, h403, _ = _forbidden(lc, route, path)
    s413, h413, _ = _too_large(lc, path)
    assert (s403, _ctype(h403)) == (403, want), f"{route.label} 403"
    assert (s413, _ctype(h413)) == (413, want), f"{route.label} 413"


@pytest.mark.parametrize("path", sorted(console.FALLBACK_POST_RESP))
def test_fallback_route_403_and_413_share_resp_family(live, path):
    """표 밖(옛 사슬) 라우트 중 HTML 이 아닌 것 — 폼 토큰이 틀린 403 과 413 이
    FALLBACK_POST_RESP 의 형식 하나다."""
    lc, _iid = live
    want = FAMILY[console.FALLBACK_POST_RESP[path]]
    s403, h403, _ = lc.request(
        "POST", path, {"Content-Type": "application/x-www-form-urlencoded"},
        b"token=wrong")
    s413, h413, _ = _too_large(lc, path)
    assert (s403, _ctype(h403)) == (403, want)
    assert (s413, _ctype(h413)) == (413, want)


def test_json_body_shape_matches_existing_403():
    """JSON 오류 본문은 /api 가 원래 내던 `{"error": "..."}` 모양 그대로다."""
    import json

    class _H:
        headers = {}
        sent = None

        def _send_json(self, code, body):
            self.sent = (code, body)
    h = _H()
    console.Handler._send_error(h, 403, "토큰 불일치", "json")
    assert h.sent == (403, '{"error": "토큰 불일치"}')
    assert json.loads(h.sent[1]) == {"error": "토큰 불일치"}


def test_unknown_api_path_413_is_json_and_other_unknown_is_html(live):
    lc, _iid = live
    s, h, _ = _too_large(lc, "/api/no-such")
    assert (s, _ctype(h)) == (413, "application/json")
    s, h, _ = _too_large(lc, "/no-such-route")
    assert (s, _ctype(h)) == (413, "text/html")


def test_accept_json_caller_gets_json_for_both(live):
    """세션 대화 보내기는 폼 라우트(resp=html)지만 web/sessionchat.js 의 fetch 는
    `Accept: application/json` 을 싣고 JSON 을 읽는다 — 403 은 핸들러가 원래
    그 계약을 따랐고, 413 도 같은 JSON 이어야 사유가 화면에 보인다."""
    lc, iid = live
    route = console.POST_ROUTES.resolve("POST", f"/issues/{iid}/sessionchat")
    path = f"/issues/{iid}/sessionchat"
    accept = {"Accept": "application/json"}
    s403, h403, _ = _forbidden(lc, route, path, accept)
    s413, h413, _ = _too_large(lc, path, accept)
    assert (s403, _ctype(h403)) == (403, "application/json")
    assert (s413, _ctype(h413)) == (413, "application/json")


def test_show_post_cap_is_32mib_and_plain(relay_srv):
    """`/show/` POST 는 32 MiB 상한·평문 오류다. 표로 온 사외 413 도 격리 머리(sandbox CSP)를 달아 글 없는 404 로 접히지
    않는다(이슈 #20059 판 2)."""
    import relayproto
    import showroute
    from helpers import relay_request
    assert console.post_max_bytes("/show/k/x") == showroute.MAX_BODY == 32 * 1024 * 1024
    assert console.post_resp_kind("/show/k/x") == "plain"
    key = "0123456789abcdef" * 2
    s, h, body = relay_request(relay_srv, "POST", f"/show/{key}/x",
                               {relayproto.H_TICKET: "fedcba9876543210" * 2,
                                "Content-Length": str(showroute.MAX_BODY + 1)}, origin="https://out.example")
    assert s == 413 and _ctype(h) == "text/plain" and body
    assert h["content-security-policy"].startswith("sandbox")


def test_guest_413_is_only_for_show_key(relay_srv):
    """손님(이슈 #20059 판 4)의 큰 본문 — `/show/<열쇠>/` 만 413 이고 나머지는 상한을 재기 전에 글 없는 404 다. 413 의 글과
    형식은 어느 라우트가 있는지를 알려 준다. 표 없는 손님도 같다."""
    import relayproto
    from helpers import relay_request
    show = f"/show/{'0123456789abcdef' * 2}/x"
    bare = {relayproto.H_GUEST: "1", "Content-Length": HUGE}
    guest = {**bare, relayproto.H_TICKET: "fedcba9876543210" * 2}
    for hdrs, path in [(h, p) for h in (bare, guest)
                       for p in ("/show", "/show/", "/api/show/list", "/issues/1/report", "/no-such-route")] + [(bare, show)]:
        s, h, body = relay_request(relay_srv, "POST", path, hdrs, origin="https://out.example")
        assert (s, _ctype(h), body) == (404, "text/plain", b""), path
    s, h, body = relay_request(relay_srv, "POST", show, guest, origin="https://out.example")
    assert s == 413 and _ctype(h) == "text/plain" and body
    assert h["content-security-policy"].startswith("sandbox")
