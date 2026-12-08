"""콘솔 `/show/<열쇠>/…` — 폴더·파일 내기, 사내 포트 302, 실패 화면, 표 POST 문(이슈 #20059 판 2, 설계 4.2).

등록은 `showreg.register` 를 직접, 허용 자리는 `tmp_path` 의 리포트 서빙 자리(`SERVED_ROOT`)로 갈아 끼운다. 사내는
`LiveConsole`(127.0.0.1:0), 사외 표 요청은 `helpers.relay_request` 로 실제 콘솔 핸들러에 넣는다.
"""
import http.client
import http.server
import os
import threading

import pytest

import config
import isolate
import relayproto
import showreg
import showroute
import tracker
from helpers import RELAY_PREFIX, LiveConsole, relay_request

TICKET = "0123456789abcdef0123456789abcdef"
VIEWER = "fedcba9876543210fedcba9876543210"
ORIGIN = "https://out.example"
TICKET_HDRS = {relayproto.H_TICKET: TICKET, relayproto.H_VIEWER: VIEWER}
GUEST_HDRS = {**TICKET_HDRS, relayproto.H_GUEST: "1"}


@pytest.fixture
def area(tmp_path, monkeypatch):
    served = tmp_path / "served"
    site = served / "site"
    (site / "sub").mkdir(parents=True)
    (site / "index.html").write_text("<p>show-index</p>", encoding="utf-8")
    (site / "a.css").write_text("p{color:red}", encoding="utf-8")
    (site / "sub" / "index.html").write_text("<p>sub-index</p>", encoding="utf-8")
    (site / "clip.mp4").write_bytes(b"0123456789abcdef")
    monkeypatch.setattr(config, "MERGE_REPOS", {})
    monkeypatch.setattr(showreg, "JOBS_ROOT", str(tmp_path / "jobs"))
    monkeypatch.setattr(showreg, "JOBS_ARCHIVE_ROOT", str(tmp_path / "jobs-archive"))
    monkeypatch.setattr(showreg, "PROOF_ROOT", str(tmp_path / "proof"))
    monkeypatch.setattr(showreg, "SERVED_ROOT", str(served))
    return {"tmp": tmp_path, "served": served, "site": site}


def _register(target, issue=None):
    conn = tracker.connect()
    try:
        row, _existing = showreg.register(conn, str(target), issue=issue, title="", session="", now=tracker._now())
    finally:
        conn.close()
    showreg.forget(row["key"])
    return row


def _inside(lc, method, path, headers=None, body=None):
    host, port = lc.srv.server_address[:2]
    c = http.client.HTTPConnection(host, port, timeout=10)
    try:
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        c.close()


def _relay(srv, method, path, headers=None, body=b""):
    return relay_request(srv, method, path, headers, body, origin=ORIGIN)


def _relay_front(key):
    return f"{ORIGIN}{RELAY_PREFIX}/~{TICKET}/show/{key}/"


def test_inside_folder_serves_with_sandbox_and_cors(area):
    row = _register(area["site"])
    k = row["key"]
    with LiveConsole() as lc:
        s, h, body = _inside(lc, "GET", f"/show/{k}/")
        assert s == 200 and body == b"<p>show-index</p>"
        assert h["content-security-policy"] == isolate.csp(f"{lc.base}/show/{k}/")
        assert "allow-same-origin" not in h["content-security-policy"]
        assert h["access-control-allow-origin"] == "*"
        assert h["referrer-policy"] == "no-referrer"
        assert h["x-content-type-options"] == "nosniff"
        s, h, body = _inside(lc, "GET", f"/show/{k}/a.css")
        assert s == 200 and body == b"p{color:red}"
        assert h["content-type"] == "text/css; charset=utf-8"
        s, _h, body = _inside(lc, "GET", f"/show/{k}/sub/")
        assert s == 200 and body == b"<p>sub-index</p>"


def test_folder_escapes_are_404(area, monkeypatch):
    site = area["site"]
    (area["served"] / "secret.txt").write_text("top-secret", encoding="utf-8")
    os.symlink(str(area["served"] / "secret.txt"), str(site / "link.txt"))
    (site / ".git").mkdir()
    (site / ".git" / "config").write_text("[core]", encoding="utf-8")
    (site / "a.env").write_text("TOKEN=1", encoding="utf-8")
    (site / "credentials.json").write_text('{"k": 1}', encoding="utf-8")
    (site / "api_token.json").write_text('{"k": 1}', encoding="utf-8")
    (site / "x.exe").write_bytes(b"MZ")
    monkeypatch.setattr(showroute, "FILE_MAX", 64)
    (site / "big.txt").write_bytes(b"x" * 65)
    (site / "ok.txt").write_bytes(b"x" * 64)
    k = _register(site)["key"]
    with LiveConsole() as lc:
        assert _inside(lc, "GET", f"/show/{k}/ok.txt")[0] == 200
        for rest in ("%2e%2e/secret.txt", "..%2F..%2Fsecret.txt", "..%2Fsecret.txt", "link.txt", ".git/config",
                     "%2Egit/config", "a.env", "credentials.json", "api_token.json", "big.txt", "x.exe", "nope.html",
                     "sub//index.html", "sub/%00x"):
            s, h, body = _inside(lc, "GET", f"/show/{k}/{rest}")
            assert s == 404, (rest, s)
            assert b"top-secret" not in body and b"TOKEN" not in body
            assert h["content-security-policy"].startswith("sandbox"), rest
        # 모르는 열쇠·꼴이 틀린 열쇠도 404
        assert _inside(lc, "GET", "/show/" + "0" * 32 + "/")[0] == 404
        assert _inside(lc, "GET", "/show/nope/")[0] == 404


def test_registered_folder_moved_behind_symlink_is_not_served(area):
    """등록 뒤 상위 폴더가 링크로 바뀌면(`locate` 는 조상 링크를 다시 재지 않는다) 내지 않는다."""
    site = area["site"]
    k = _register(site)["key"]
    other = area["tmp"] / "elsewhere"
    os.rename(str(area["served"]), str(other))
    os.symlink(str(other), str(area["served"]))
    with LiveConsole() as lc:
        s, h, body = _inside(lc, "GET", f"/show/{k}/index.html", {"Sec-Fetch-Dest": "style"})
    assert s in (404, 502) and b"show-index" not in body
    assert h["content-security-policy"].startswith("sandbox")


def test_file_kind_serves_only_its_name(area):
    (area["site"] / "리포트 1.html").write_text("<p>report</p>", encoding="utf-8")
    row = _register(area["site"] / "리포트 1.html")
    url = showreg.public_url(row)
    rest = url.split(f"/show/{row['key']}/", 1)[1]
    assert rest == "%EB%A6%AC%ED%8F%AC%ED%8A%B8%201.html"
    with LiveConsole() as lc:
        s, h, body = _inside(lc, "GET", f"/show/{row['key']}/{rest}")
        assert s == 200 and body == b"<p>report</p>"
        assert h["content-type"] == "text/html; charset=utf-8"
        for other in ("", "a.css", "index.html"):
            assert _inside(lc, "GET", f"/show/{row['key']}/{other}")[0] == 404, other


def test_mp4_range(area):
    k = _register(area["site"])["key"]
    with LiveConsole() as lc:
        s, h, body = _inside(lc, "GET", f"/show/{k}/clip.mp4", {"Range": "bytes=0-3", "Sec-Fetch-Dest": "video"})
        assert s == 206 and body == b"0123"
        assert h["content-range"] == "bytes 0-3/16"
        assert h["content-type"] == "video/mp4"
        assert h["content-security-policy"].startswith("sandbox")
        assert h["access-control-allow-origin"] == "*"
        s, h, body = _inside(lc, "GET", f"/show/{k}/clip.mp4", {"Range": "bytes=99-", "Sec-Fetch-Dest": "video"})
        assert s == 416 and h["content-range"] == "bytes */16"
        assert h["content-security-policy"].startswith("sandbox")
        assert h["access-control-allow-origin"] == "*"


def _assert_isolated(h, key):
    assert h["content-security-policy"] == isolate.csp(_relay_front(key)), h
    assert h["access-control-allow-origin"] == "*"


def test_ticket_relay_every_status_keeps_csp(area, relay_srv):
    k = _register(area["site"], issue=2438)["key"]
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/", TICKET_HDRS)
    assert s == 200 and body == b"<p>show-index</p>"
    _assert_isolated(h, k)
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/nope.css", {**TICKET_HDRS, "Sec-Fetch-Dest": "style"})
    assert s == 404 and body
    _assert_isolated(h, k)
    s, h, body = _relay(relay_srv, "POST", f"/show/{k}/x", {**TICKET_HDRS, "Content-Length": str(showroute.MAX_BODY + 1)})
    assert s == 413 and body and h["content-type"].startswith("text/plain")
    _assert_isolated(h, k)
    s, h, body = _relay(relay_srv, "POST", f"/show/{k}/x", TICKET_HDRS, b"a=1")
    assert s == 405 and body
    _assert_isolated(h, k)
    # 폴더가 사라지면 문서는 실패 화면, 딸린 파일은 짧은 502
    os.rename(str(area["site"]), str(area["tmp"] / "gone"))
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/", TICKET_HDRS)
    assert s == 502
    text = body.decode("utf-8")
    assert "보여 줄 폴더(파일)가 사라졌다" in text and "#2438" in text
    assert f'href="{ORIGIN}{RELAY_PREFIX}/issues/2438"' in text
    assert "data-token" not in text
    _assert_isolated(h, k)
    assert h["cache-control"] == "no-store"
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/a.css", {**TICKET_HDRS, "Sec-Fetch-Dest": "style"})
    assert s == 502 and body.decode("utf-8") == "보여 줄 대상이 없다"
    _assert_isolated(h, k)


def test_ticket_relay_rewrite_is_skipped(area, relay_srv):
    """`/show/` 는 사외 주소 바꿔 쓰기를 거치지 않는다 — 등록한 파일 바이트 그대로다."""
    page = f'<a href="{config.OPS_SVC_BASE.rstrip("/")}/issues/1">x</a>'
    (area["site"] / "abs.html").write_text(page, encoding="utf-8")
    k = _register(area["site"])["key"]
    s, _h, body = _relay(relay_srv, "GET", f"/show/{k}/abs.html", TICKET_HDRS)
    assert s == 200 and body.decode("utf-8") == page


def test_post_without_relay_ticket_is_404(area, relay_srv):
    k = _register(area["site"])["key"]
    with LiveConsole() as lc:
        s, h, _b = _inside(lc, "POST", f"/show/{k}/x", {"Content-Type": "application/x-www-form-urlencoded"}, b"a=1")
        assert s == 404
        assert h["content-security-policy"].startswith("sandbox")
    s, _h, _b = _relay(relay_srv, "POST", f"/show/{k}/x", {"Content-Type": "application/x-www-form-urlencoded"},
                       b"a=1")
    assert s == 404
    s, _h, body = _relay(relay_srv, "GET", f"/show/{k}/")
    assert s == 404 and b"show-index" not in body


def test_ticket_relay_without_origin_is_404(area, relay_srv):
    k = _register(area["site"])["key"]
    s, h, body = relay_request(relay_srv, "GET", f"/show/{k}/", TICKET_HDRS)
    assert s == 404 and b"show-index" not in body and "content-security-policy" not in h


@pytest.fixture
def port_server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    th.start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(5)


def test_inside_loopback_target_listening_everywhere_follows_host(area, monkeypatch):
    """루프백으로 등록했지만 0.0.0.0 에 듣는 서버 — VPN 폰·다른 PC 는 요청의 Host(관제소 이름)로 같은 포트에 간다(R-T11-2)."""
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", 0), http.server.SimpleHTTPRequestHandler)
    th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    th.start()
    try:
        port = srv.server_address[1]
        k = _register(f"http://127.0.0.1:{port}/")["key"]
        with LiveConsole() as lc:
            s, h, _b = _inside(lc, "GET", f"/show/{k}/a?b=1", {"Host": "tower.test:8097"})
            assert s == 302 and h["location"] == f"http://tower.test:{port}/a?b=1"
            s, h, _b = _inside(lc, "GET", f"/show/{k}/a", {"Host": "[fd00::5]:8097"})
            assert s == 302 and h["location"] == f"http://[fd00::5]:{port}/a"
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(5)


def test_inside_port_redirects_and_closed_when_moved(area, port_server, monkeypatch, relay_srv):
    row = _register(f"http://127.0.0.1:{port_server}/")
    k = row["key"]
    with LiveConsole() as lc:
        s, h, _b = _inside(lc, "GET", f"/show/{k}/a?b=1")
        assert s == 302 and h["location"] == f"http://127.0.0.1:{port_server}/a?b=1"
        assert h["content-security-policy"] == isolate.csp(f"{lc.base}/show/{k}/")
        assert h["access-control-allow-origin"] == "*"
        # 루프백에만 듣는 서버는 호스트를 바꾸지 않는다 — 바꾸면 같은 머신에서도 안 열린다(R-T11-2)
        s, h, _b = _inside(lc, "GET", f"/show/{k}/a?b=1", {"Host": "tower.test:8097"})
        assert s == 302 and h["location"] == f"http://127.0.0.1:{port_server}/a?b=1"
        assert _inside(lc, "POST", f"/show/{k}/a", {}, b"x")[0] == 404
        # 표로 온 사외는 대리(`showproxy`) — 윗 서버의 404 도 격리 머리를 단다
        s, h, _b = _relay(relay_srv, "GET", f"/show/{k}/no-such-file", {**TICKET_HDRS, "Sec-Fetch-Dest": "script"})
        assert s == 404
        _assert_isolated(h, k)
        monkeypatch.setattr(showreg, "check_live", lambda r: "moved")
        s, h, body = _inside(lc, "GET", f"/show/{k}/a")
        assert s == 502 and "다른 폴더" in body.decode("utf-8")
        assert h["content-security-policy"].startswith("sandbox") and "location" not in h
        s, _h, body = _inside(lc, "GET", f"/show/{k}/a", {"Sec-Fetch-Dest": "script"})
    # 딸린 파일 요청은 문서 검사를 하지 않는다 — 사내는 그대로 302(브라우저가 그 서버로 직접 간다)
    assert s == 302


def test_inside_location_keeps_non_loopback_target(monkeypatch):
    """대상 호스트가 루프백이 아니면(사내 주소로 등록) 그대로 — 루프백(이름이 127.0.1.1 로 풀리는 머신 이름 포함)만 Host 로."""
    names = {"lan.test": ["192.0.2.7"], "box.test": ["127.0.1.1"], "dual.test": ["127.0.0.1", "::1"]}
    monkeypatch.setattr(showreg, "local_addrs", lambda host: names.get(host, []))
    row = {"target": "http://lan.test:8104"}
    assert showroute.inside_location(row, "x", "q=1", "tower.test:8097") == "http://lan.test:8104/x?q=1"
    for host in ("box.test", "dual.test", "localhost", "127.0.0.1", "[::1]"):
        row = {"target": f"https://{host}:8104"}
        assert showroute.inside_location(row, "", "", "tower.test") == "https://tower.test:8104/", host


def test_fail_page_words():
    row = {"key": "0" * 32, "kind": "port", "target": "http://127.0.0.1:8104", "issue": 2438,
           "created": "2026-12-07T23:13:05", "workdir": "/w", "title": "", "session": "", "last_opened": ""}
    page = showroute.fail_page(row, "down")
    assert "미리보기 서버(포트 8104)가 꺼져 있다 · #2438 이 12-07 23:13 에 등록" in page
    assert 'href="/issues/2438"' in page
    assert "data-token" not in page
    assert "포트 8104 를 다른 폴더의 프로그램이 쥐고 있다" in showroute.fail_page(row, "moved")
    assert "포트 8104 를 관제소(사본 포함)·팀 포털이 쥐고 있다" in showroute.fail_page(row, "console")
    assert "관제소인지 확인하지 못했다" in showroute.fail_page(row, "unsure")
    folder = dict(row, kind="folder", target="/x/y", issue=None)
    page = showroute.fail_page(folder, "gone")
    assert "보여 줄 폴더(파일)가 사라졌다 · 12-07 23:13 에 등록" in page and "/issues/" not in page


@pytest.mark.parametrize("why", sorted(showroute._WHY))
def test_fail_page_for_guest_is_the_reason_only(why):
    """손님에게는 까닭 한 줄만 — 이슈 번호·이슈 링크·제목·등록한 때는 주인의 것이다(이슈 #20059 판 4)."""
    row = {"key": "0" * 32, "kind": "port", "target": "http://127.0.0.1:8104", "issue": 2438,
           "created": "2026-12-07T23:13:05", "workdir": "/w", "title": "비밀 제목", "session": "", "last_opened": ""}
    page = showroute.fail_page(row, why, guest=True)
    assert f"<body><p>{showroute.why_text(row, why)}</p></body>" in page
    for leak in ("2438", "/issues", "비밀 제목", "12-07", "23:13", "에 등록", "<a "):
        assert leak not in page, leak
    owner = showroute.fail_page(row, why)
    assert "<h1>비밀 제목</h1>" in owner and "#2438 이 12-07 23:13 에 등록" in owner and 'href="/issues/2438"' in owner


def test_guest_gets_the_folder_and_the_short_fail_page(area, relay_srv):
    k = _register(area["site"], issue=2438)["key"]
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/", GUEST_HDRS)
    assert s == 200 and body == b"<p>show-index</p>" and h["cache-control"] == "no-store"
    _assert_isolated(h, k)
    os.rename(str(area["site"]), str(area["tmp"] / "gone"))
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/", GUEST_HDRS)
    text = body.decode("utf-8")
    assert s == 502 and "보여 줄 폴더(파일)가 사라졌다" in text
    assert "2438" not in text and "/issues" not in text and "에 등록" not in text
    _assert_isolated(h, k)
    # 같은 순간 주인은 지금 그대로다
    s, _h, body = _relay(relay_srv, "GET", f"/show/{k}/", TICKET_HDRS)
    assert s == 502 and f'href="{ORIGIN}{RELAY_PREFIX}/issues/2438"' in body.decode("utf-8")


def test_guest_without_ticket_is_404(area, relay_srv):
    k = _register(area["site"])["key"]
    s, _h, body = _relay(relay_srv, "GET", f"/show/{k}/", {relayproto.H_GUEST: "1", relayproto.H_VIEWER: VIEWER})
    assert s == 404 and b"show-index" not in body


def test_split():
    k = "a" * 32
    assert showroute.split(f"/show/{k}/") == (k, "")
    assert showroute.split(f"/show/{k}/a/b%20c.html") == (k, "a/b%20c.html")
    assert showroute.split(f"/show/{k}") is None
    assert showroute.split("/show/NOPE/x") is None
    assert showroute.split(f"/shows/{k}/") is None


def test_send_show_stream_writes_cors_and_survives_disconnect():
    import console

    class _Fake:
        def __init__(self, broken=False):
            self.lines, self.broken, self.close_connection = [], broken, False
            self.wfile = self

        def send_response(self, code):
            self.lines.append(("status", code))

        def send_header(self, k, v):
            self.lines.append((k, v))

        def end_headers(self):
            self.lines.append(("end", ""))

        def write(self, b):
            if self.broken:
                raise BrokenPipeError
            self.lines.append(("body", b))

        def flush(self):
            pass

    f = _Fake()
    console.Handler._send_show_stream(f, 200, (("Content-Type", "text/event-stream"),), iter([b"a", b"b"]))
    assert ("Access-Control-Allow-Origin", "*") in f.lines
    exposed = dict(f.lines)["Access-Control-Expose-Headers"]
    assert "Content-Type" in exposed
    assert [b for k, b in f.lines if k == "body"] == [b"a", b"b"]
    g = _Fake(broken=True)
    console.Handler._send_show_stream(g, 200, (), iter([b"a"]))
    assert g.close_connection is True


def test_send_show_stream_folds_ticketed_response_without_sandbox():
    """표로 온 흘리기 응답에 `sandbox` CSP 가 없으면 `_send_bytes` 처럼 글 없는 404 로 접는다 — 몸은 한 바이트도 안 나간다."""
    import console

    lines = []

    class _Fake:
        close_connection = False

        def __init__(self):
            self.wfile = self

        def send_response(self, code):
            lines.append(("status", code))

        def send_header(self, k, v):
            lines.append((k, v))

        def end_headers(self):
            pass

        def write(self, b):
            lines.append(("body", b))

    config.set_request_base("/p", "https://o", TICKET)
    try:
        console.Handler._send_show_stream(_Fake(), 200, (("Content-Type", "text/html"),), iter([b"secret"]))
        assert ("status", 404) in lines and not any(k == "body" for k, _v in lines)
        lines.clear()
        console.Handler._send_show_stream(_Fake(), 200, showroute.base_headers("https://o/p/"), iter([b"x"]))
        assert ("status", 200) in lines and ("body", b"x") in lines
    finally:
        config.set_request_base(None)


def test_send_show_stream_closes_upstream_on_every_path():
    """머리를 쓰다 끊겨 몸을 한 번도 읽지 않았어도, 접혀도, 다 읽어도 `chunks.close()` 를 부른다(윗 연결을 닫는다)."""
    import console

    class _Chunks:
        def __init__(self):
            self.closed = 0

        def __iter__(self):
            return iter([b"x"])

        def close(self):
            self.closed += 1

    class _Fake:
        close_connection = False

        def __init__(self, broken):
            self.wfile, self.broken = self, broken

        def send_response(self, code):
            if self.broken:
                raise BrokenPipeError

        def send_header(self, k, v):
            pass

        def end_headers(self):
            pass

        def write(self, b):
            pass

    for broken in (True, False):
        c = _Chunks()
        console.Handler._send_show_stream(_Fake(broken), 200, showroute.base_headers("https://o/p/"), c)
        assert c.closed >= 1, broken
    c = _Chunks()
    config.set_request_base("/p", "https://o", TICKET)
    try:
        console.Handler._send_show_stream(_Fake(False), 200, (), c)      # 격리 머리 없음 → 접힘
    finally:
        config.set_request_base(None)
    assert c.closed >= 1


def test_413_log_masks_key(area, relay_srv, monkeypatch):
    import console
    logged = []
    monkeypatch.setattr(console, "_log", lambda m, p, t, c: logged.append((m, p, c)))
    k = _register(area["site"])["key"]
    s, _h, _b = _relay(relay_srv, "POST", f"/show/{k}/x", {**TICKET_HDRS, "Content-Length": str(showroute.MAX_BODY + 1)})
    assert s == 413
    assert ("POST", "/show/<key>/", 413) in logged and not any(k in p for _m, p, _c in logged)


def test_ops_log_never_writes_show_key(tmp_path, monkeypatch):
    """감사 로그는 `/show/<열쇠>/…` 를 가린 꼴로만 적는다 — 예외 갈래(500)처럼 `self.path` 를 그대로 넘기는 자리도(판 2 Task 11)."""
    import console
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    k = "ab" * 16
    console._log("GET", f"/show/{k}/a/b.png?x=1", False, 500)
    console._log("POST", f"/show/{k}/api", True, 500)
    console._log("GET", "/issues/1", False, 200)
    text = log.read_text(encoding="utf-8")
    assert k not in text
    assert text.count(" /show/<key>/ ") == 2 and " /issues/1 " in text
