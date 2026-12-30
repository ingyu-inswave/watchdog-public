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


def _doc(raw):
    """폴더·파일 등록이 낸 HTML 의 기대 바이트 — 머리 없는 조각이라 저장소 대역(이슈 #20166)이 맨 앞에 붙는다."""
    return showroute.STORE_TAG + raw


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
        assert s == 200 and body == _doc(b"<p>show-index</p>")
        assert h["content-security-policy"] == isolate.csp(f"{lc.base}/show/{k}/")
        assert "allow-same-origin" not in h["content-security-policy"]
        assert h["access-control-allow-origin"] == "*"
        assert h["referrer-policy"] == "no-referrer"
        assert h["x-content-type-options"] == "nosniff"
        s, h, body = _inside(lc, "GET", f"/show/{k}/a.css")
        assert s == 200 and body == b"p{color:red}"
        assert h["content-type"] == "text/css; charset=utf-8"
        s, _h, body = _inside(lc, "GET", f"/show/{k}/sub/")
        assert s == 200 and body == _doc(b"<p>sub-index</p>")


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
        assert s == 200 and body == _doc(b"<p>report</p>")
        assert h["content-type"] == "text/html; charset=utf-8"
        for other in ("", "sub/", "sub", "nope.png"):
            assert _inside(lc, "GET", f"/show/{row['key']}/{other}")[0] == 404, other


def test_file_kind_serves_its_siblings(area):
    """html 파일 등록의 옆 그림·css·하위 폴더 파일은 상대 경로로 열린다(이슈 #20400) — 캡처 모음 index.html 이 깨진 그림으로
    보였다. 이미 등록된 파일 행도 서빙 쪽에서 열리므로 다시 등록하지 않아도 된다. 막이는 폴더 등록과 같다."""
    site = area["site"]
    (site / "1-feed.png").write_bytes(b"\x89PNG-fake")
    (site / "sub" / "2.png").write_bytes(b"\x89PNG-two")
    (site / "a.env").write_text("TOKEN=1", encoding="utf-8")
    (site / ".git").mkdir()
    (site / ".git" / "config").write_text("[core]", encoding="utf-8")
    (site / "page.html").write_text('<img src="1-feed.png">', encoding="utf-8")
    k = _register(site / "page.html")["key"]
    with LiveConsole() as lc:
        s, h, body = _inside(lc, "GET", f"/show/{k}/1-feed.png")
        assert s == 200 and body == b"\x89PNG-fake" and h["content-type"] == "image/png"
        assert _inside(lc, "GET", f"/show/{k}/sub/2.png")[:3:2] == (200, b"\x89PNG-two")
        assert _inside(lc, "GET", f"/show/{k}/a.css")[0] == 200
        assert _inside(lc, "GET", f"/show/{k}/index.html")[0] == 200
        for blocked in ("a.env", ".git/config", "..%2Fsite%2Fa.css", "%2E%2E/site/a.css"):
            s, _h, body = _inside(lc, "GET", f"/show/{k}/{blocked}")
            assert s == 404 and b"TOKEN" not in body and b"[core]" not in body, blocked


def test_file_at_a_checkout_root_does_not_open_the_checkout(area, monkeypatch):
    """체크아웃 뿌리 바로 아래 파일은 등록되지만 옆 파일은 안 열린다 — 폴더 등록이 뿌리를 거절하는 것과 같다(이슈 #20400)."""
    repo = area["tmp"] / "repo"
    repo.mkdir()
    (repo / "README.html").write_text("<p>r</p>", encoding="utf-8")
    (repo / "logo.png").write_bytes(b"png")
    monkeypatch.setattr(showreg, "checkout_roots", lambda: [str(repo)])
    k = _register(repo / "README.html")["key"]
    with LiveConsole() as lc:
        assert _inside(lc, "GET", f"/show/{k}/README.html")[0] == 200
        assert _inside(lc, "GET", f"/show/{k}/logo.png")[0] == 404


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
    assert s == 200 and body == _doc(b"<p>show-index</p>")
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
    assert "그 자리에서 지워졌다" in text and "#2438" in text
    assert f'href="{ORIGIN}{RELAY_PREFIX}/issues/2438"' in text
    assert "data-token" not in text
    _assert_isolated(h, k)
    assert h["cache-control"] == "no-store"
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/a.css", {**TICKET_HDRS, "Sec-Fetch-Dest": "style"})
    assert s == 502 and body.decode("utf-8").startswith("등록한 폴더(파일)가 그 자리에서 지워졌다")
    _assert_isolated(h, k)


def test_ticket_relay_rewrite_is_skipped(area, relay_srv):
    """`/show/` 는 사외 주소 바꿔 쓰기를 거치지 않는다 — 등록한 파일 바이트 그대로다."""
    page = f'<a href="{config.OPS_SVC_BASE.rstrip("/")}/issues/1">x</a>'
    (area["site"] / "abs.html").write_text(page, encoding="utf-8")
    k = _register(area["site"])["key"]
    s, _h, body = _relay(relay_srv, "GET", f"/show/{k}/abs.html", TICKET_HDRS)
    assert s == 200 and body == _doc(page.encode("utf-8"))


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


def test_inside_port_is_proxied_when_the_address_belongs_to_the_front_pc(area, port_server, monkeypatch):
    """직접 주소를 앞문이 가졌으면(`[console] redirect`) 302 는 다른 PC 로 간다 — 이 PC 의 포트도 대리로 낸다(이슈 #20676)."""
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", "https://198.51.100.7:8097")
    k = _register(f"http://127.0.0.1:{port_server}/")["key"]
    with LiveConsole() as lc:
        s, h, _b = _inside(lc, "GET", f"/show/{k}/no-such-file", {"Sec-Fetch-Dest": "script"})
        assert s == 404 and "location" not in h                 # 윗 서버의 404 다
        assert h["content-security-policy"] == isolate.csp(f"{lc.base}/show/{k}/")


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
    assert "관제소 고장이 아니다) · 12-07 23:13 에 등록" in page and "/issues/" not in page
    assert "등록한 자리: <code>/x/y</code>" in page and "/x/y" not in showroute.fail_page(folder, "gone", guest=True)


def test_fail_page_points_at_the_reports_of_the_issue(area):
    """못 여는 화면은 대신 볼 자리로 그 이슈의 결과 리포트와 이슈를 건다(이슈 #20827). 손님에게는 걸지 않는다."""
    c = tracker.connect()
    try:
        iid = tracker.create(c, "시안", size="S")
        c.execute("INSERT INTO issue_report(id, issue_id, title, created) VALUES(7, ?, '리포트 <1>', '2026-12-08T10:00:00')", (iid,))
        c.commit()
    finally:
        c.close()
    k = _register(area["site"], issue=iid)["key"]
    os.rename(str(area["site"]), str(area["tmp"] / "gone"))
    with LiveConsole() as lc:
        s, _h, body = _inside(lc, "GET", f"/show/{k}/")
    text = body.decode("utf-8")
    assert s == 502 and "이 주소로는 되살리지 못했다" in text
    assert f'href="/issues/{iid}/report/7">결과 리포트 — 리포트 &lt;1&gt; (12-08 10:00)</a>' in text and f'href="/issues/{iid}">' in text


@pytest.mark.parametrize("why", sorted(showroute._WHY))
def test_fail_page_for_guest_is_the_reason_only(why):
    """손님에게는 까닭 한 줄만 — 이슈 번호·이슈 링크·제목·등록한 때는 주인의 것이다(이슈 #20059 판 4)."""
    row = {"key": "0" * 32, "kind": "port", "target": "http://127.0.0.1:8104", "issue": 2438,
           "created": "2026-12-07T23:13:05", "workdir": "/w", "title": "비밀 제목", "session": "", "last_opened": ""}
    page = showroute.fail_page(row, why, guest=True)
    assert f"<body><p>{showroute.why_text(row, why, guest=True)}</p></body>" in page
    for leak in ("2438", "/issues", "비밀 제목", "12-07", "23:13", "에 등록", "<a "):
        assert leak not in page, leak
    owner = showroute.fail_page(row, why)
    assert "<h1>비밀 제목</h1>" in owner and "#2438 이 12-07 23:13 에 등록" in owner and 'href="/issues/2438"' in owner


def test_guest_gets_the_folder_and_the_short_fail_page(area, relay_srv):
    k = _register(area["site"], issue=2438)["key"]
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/", GUEST_HDRS)
    assert s == 200 and body == _doc(b"<p>show-index</p>") and h["cache-control"] == "no-store"
    _assert_isolated(h, k)
    os.rename(str(area["site"]), str(area["tmp"] / "gone"))
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/", GUEST_HDRS)
    text = body.decode("utf-8")
    assert s == 502 and "그 자리에서 지워졌다" in text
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


def test_markdown_is_rendered_inside_and_relay(area, relay_srv):
    """`.md` 는 형식 표에 없어도 HTML 로 렌더해 낸다(이슈 #20180) — 같은 격리 머리, md 속 `<script>` 는 글자, `?raw=1` 은 날 글."""
    md = "# 분석\n\n| 항목 | 값 |\n|---|---|\n| a | 1 |\n\n<script>alert(1)</script>\n"
    (area["site"] / "sub" / "analysis.md").write_text(md, encoding="utf-8")
    k = _register(area["site"])["key"]
    with LiveConsole() as lc:
        s, h, body = _inside(lc, "GET", f"/show/{k}/sub/analysis.md")
        assert s == 200 and h["content-type"] == "text/html; charset=utf-8"
        text = body.decode("utf-8")
        assert "<h3>분석</h3>" in text and "<table" in text and "<td" in text
        assert "<script>" not in text and "&lt;script&gt;alert(1)" in text
        assert 'href="./analysis.md?raw=1"' in text
        assert h["content-security-policy"] == isolate.csp(f"{lc.base}/show/{k}/")
        assert h["x-content-type-options"] == "nosniff"
        s, h, body = _inside(lc, "GET", f"/show/{k}/sub/analysis.md?raw=1")
        assert s == 200 and h["content-type"] == "text/plain; charset=utf-8" and body == md.encode("utf-8")
        assert h["content-security-policy"].startswith("sandbox")
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/sub/analysis.md", TICKET_HDRS)
    assert s == 200 and "<h3>분석</h3>" in body.decode("utf-8")
    _assert_isolated(h, k)


def test_markdown_file_kind(area):
    (area["site"] / "리포트.md").write_text("## 머리\n", encoding="utf-8")
    row = _register(area["site"] / "리포트.md")
    rest = showreg.public_url(row).split(f"/show/{row['key']}/", 1)[1]
    with LiveConsole() as lc:
        s, _h, body = _inside(lc, "GET", f"/show/{row['key']}/{rest}")
    assert s == 200 and "<h4>머리</h4>" in body.decode("utf-8")


def test_404_words_tell_missing_from_blocked_format(area, monkeypatch):
    """없는 파일과 「형식 밖이지만 파일은 있다」를 404 의 글로 가른다(이슈 #20180). 비밀·탈출은 있는지도 말하지 않는다."""
    site = area["site"]
    (site / "data.csv").write_text("a,b", encoding="utf-8")
    (site / "Makefile").write_text("all:", encoding="utf-8")
    (site / "a.env").write_text("TOKEN=1", encoding="utf-8")
    monkeypatch.setattr(showroute, "FILE_MAX", 8)
    (site / "big.md").write_text("x" * 9, encoding="utf-8")
    k = _register(site)["key"]
    with LiveConsole() as lc:
        def words(rest):
            s, h, body = _inside(lc, "GET", f"/show/{k}/{rest}")
            assert s == 404 and h["content-security-policy"].startswith("sandbox"), rest
            return body.decode("utf-8")
        assert words("data.csv") == "이 형식(.csv)은 보여 주지 않는다 — 파일은 있다"
        assert words("Makefile") == "이 형식(확장자 없음)은 보여 주지 않는다 — 파일은 있다"
        assert "파일은 있다" in words("big.md")
        for rest in ("nope.md", "a.env", "%2e%2e/secret.txt", ".git/config", ".git/", "nope/"):
            assert words(rest) == "없는 파일이다", rest


def test_html_gets_storage_shim_after_head_only_html(area):
    """폴더·파일 등록이 낸 HTML 만 저장소 대역을 머리 첫 자리(charset 메타 뒤)에 받는다(이슈 #20166) — css·js·md·날 md 는 그대로다."""
    page = '<!doctype html><html><head><meta charset="utf-8"><title>t</title><script>x()</script></head><body>b</body></html>'
    (area["site"] / "p.html").write_text(page, encoding="utf-8")
    (area["site"] / "p.js").write_text("localStorage.a=1", encoding="utf-8")
    (area["site"] / "n.md").write_text("# n\n", encoding="utf-8")
    k = _register(area["site"])["key"]
    with LiveConsole() as lc:
        s, h, body = _inside(lc, "GET", f"/show/{k}/p.html")
        assert s == 200 and h["content-type"] == "text/html; charset=utf-8"
        head = b'<!doctype html><html><head><meta charset="utf-8">'
        assert body == head + showroute.STORE_TAG + page.encode("utf-8")[len(head):]
        assert "allow-same-origin" not in h["content-security-policy"]       # 격리는 그대로다
        s, _h, body = _inside(lc, "GET", f"/show/{k}/p.js")
        assert s == 200 and body == b"localStorage.a=1"
        s, _h, body = _inside(lc, "GET", f"/show/{k}/n.md")
        assert s == 200 and showroute.STORE_TAG not in body
        s, _h, body = _inside(lc, "GET", f"/show/{k}/n.md?raw=1")
        assert s == 200 and body == b"# n\n"


def test_storage_shim_has_no_closing_script_tag():
    """대역은 `<script>` 안에 글 그대로 들어간다 — `</script` 가 있으면 태그가 거기서 닫힌다."""
    assert b"</script" not in showroute.STORE_TAG[:-len(b"</script>")].lower()


def _listing_site(area):
    """index.html 없는 폴더 — 그림 셋(숫자 순서가 이름 순서와 다르다)·다른 파일·하위 폴더·막힌 이름들(이슈 #20398)."""
    shots = area["served"] / "shots"
    (shots / "deep").mkdir(parents=True)
    for n in ("10-last.png", "2-mid.png", "1-first.png"):
        (shots / n).write_bytes(b"\x89PNG")
    (shots / "notes.md").write_text("# n", encoding="utf-8")
    (shots / "data.csv").write_text("a", encoding="utf-8")
    (shots / "deep" / "x.jpg").write_bytes(b"jpg")
    (shots / ".git").mkdir()
    (shots / ".hidden.png").write_bytes(b"h")
    (shots / "a.env").write_text("TOKEN=1", encoding="utf-8")
    (shots / "credentials.json").write_text("{}", encoding="utf-8")
    os.symlink(str(area["site"] / "a.css"), str(shots / "link.css"))
    return shots


def test_folder_without_index_lists_images_and_files(area):
    shots = _listing_site(area)
    k = _register(shots, issue=2481)["key"]
    with LiveConsole() as lc:
        s, h, body = _inside(lc, "GET", f"/show/{k}/")
        assert s == 200 and h["content-type"] == "text/html; charset=utf-8"
        assert h["content-security-policy"] == isolate.csp(f"{lc.base}/show/{k}/")
        assert h["cache-control"] == "no-store"
        page = body.decode("utf-8")
        assert "그림 3장 · 파일 2개 · 폴더 1개" in page
        # 숫자 순서 — 넘겨 보기 띠와 모음 둘 다
        assert page.index('id="g1"><a href="1-first.png"') < page.index('id="g2"><a href="2-mid.png"') \
            < page.index('id="g3"><a href="10-last.png"')
        assert '<a href="#g3"><img src="10-last.png"' in page and "3/3" in page
        assert '<a href="deep/">deep/</a>' in page and '<a href="notes.md">notes.md</a>' in page
        assert '<a href="data.csv" class=off>data.csv</a>' in page and "보여 주지 않는 형식" in page
        for hidden in (".git", ".hidden.png", "a.env", "credentials.json", "link.css"):
            assert hidden not in page, hidden
        assert "위 폴더" not in page and "<script" not in page
        # 그림 원본은 그대로 열린다
        assert _inside(lc, "GET", f"/show/{k}/1-first.png")[0] == 200
        # 하위 폴더도 같은 규칙 — 위 폴더 링크가 붙는다
        s, _h, body = _inside(lc, "GET", f"/show/{k}/deep/")
        page = body.decode("utf-8")
        assert s == 200 and "그림 1장" in page and '<a href="../">위 폴더</a>' in page and 'src="x.jpg"' in page
        # 끝 `/` 없이 온 폴더는 붙여 돌린다(상대 주소)
        s, h, _b = _inside(lc, "GET", f"/show/{k}/deep")
        assert s == 302 and h["location"] == "deep/"
        # 막이는 그대로 — `.git`·링크·탈출 폴더는 목록도 302 도 없다
        for rest in (".git/", ".git", "%2e%2e/", "..%2F", "nope/", "deep/../"):
            s, _h, body = _inside(lc, "GET", f"/show/{k}/{rest}")
            assert s in (404,), (rest, s)
            assert b"TOKEN" not in body


def test_folder_listing_hides_unreadable_top_entries_and_symlinked_dirs(area):
    shots = _listing_site(area)
    (shots / "private.png").write_bytes(b"p")
    os.chmod(str(shots / "private.png"), 0o600)
    os.symlink(str(area["site"]), str(shots / "linked"))
    k = _register(shots)["key"]
    with LiveConsole() as lc:
        page = _inside(lc, "GET", f"/show/{k}/")[2].decode("utf-8")
        assert "private.png" not in page and "linked" not in page
        assert _inside(lc, "GET", f"/show/{k}/linked/")[0] == 404


def test_folder_listing_through_relay_keeps_relative_links(area, relay_srv):
    shots = _listing_site(area)
    k = _register(shots)["key"]
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/", TICKET_HDRS)
    assert s == 200 and 'src="1-first.png"' in body.decode("utf-8")
    _assert_isolated(h, k)
    s, h, body = _relay(relay_srv, "GET", f"/show/{k}/", GUEST_HDRS)
    assert s == 200 and "1-first.png" in body.decode("utf-8")
