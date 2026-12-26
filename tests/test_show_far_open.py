"""관제소가 다른 PC 의 것을 여는 쪽(이슈 #20676 판 5) — 같은 경로와 같은 포트가 두 PC 에 있어도 등록한 PC 의 것이 열리고, 안 닿으면 그렇게 말하나.

창구는 진짜(`farside.serve`)이고 콘솔도 진짜 처리기다. 두 PC 가 한 기계라, 작업자의 경로는 적어 둔 열쇠의 자리를 딴 폴더로 돌려서, 포트는 같은 번호를
`127.0.0.1`(관제소)과 `127.0.0.2`(작업자)에 따로 띄워서 가른다."""
import contextlib
import http.client
import http.server
import json
import os
import shutil
import ssl
import subprocess
import threading
import urllib.parse

import pytest

import config
import console
import farside
import fileview
import mylinks
import mylinks_view
import people
import relayproto
import showhost
import showproxy
import showreg
import showroute
from helpers import LiveConsole, relay_request
from showapp import ShowApp
from test_show_far import ask, conn, reg, win  # noqa: F401 — 창구와 부탁의 대역
from test_showreg import area  # noqa: F401 — 허용 자리 한 벌

T = "0123456789abcdef0123456789abcdef"
V = "11111111111111111111111111111111"
OWNER = {relayproto.H_TICKET: T, relayproto.H_VIEWER: V}
GUEST = {**OWNER, relayproto.H_GUEST: "1"}


@pytest.fixture
def lc(win, relay_srv):  # noqa: F811
    with LiveConsole() as c:
        c.outer = relay_srv
        yield c


def get(lc, path, method="GET", body=None, **headers):
    c = http.client.HTTPConnection(*lc.srv.server_address[:2], timeout=20)
    with contextlib.closing(c):
        c.request(method, path, body=body, headers={k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()


def out(lc, path, headers=OWNER, method="GET", body=b""):
    return relay_request(lc.outer, method, path, {"Sec-Fetch-Dest": "document", **headers}, body, origin="https://out.example")


def turn(key, target):
    """작업자가 그 열쇠로 여는 것을 `target` 으로 돌린다 — 같은 경로의, 다른 PC 의 것이다."""
    path = showhost._path(key)
    with open(path, encoding="utf-8") as f:
        row = json.load(f)
    row["target"] = str(target)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(row, f)
    showreg.forget(key)


def cut(short_dir):
    os.unlink(short_dir / "run" / "far" / "w1.sock")


@pytest.fixture
def pair(conn, ask, win, area, tmp_path):  # noqa: F811
    """같은 폴더를 두 PC 가 등록했다 → `(관제소의 열쇠, 작업자의 열쇠, 작업자의 폴더)`."""
    docs, far = area["repo"] / "docs", tmp_path / "far-docs"
    shutil.copytree(docs, far)
    (docs / "only-hub.txt").write_text("hub")
    (far / "index.html").write_text("<p>worker</p>")
    (far / "b.md").write_text("# 머리\n[옆](c.md)")
    (far / "big.mp4").write_bytes(bytes(range(256)) * 40)
    (far / "x.zip").write_bytes(b"PK")
    (far / "pics").mkdir()
    (far / "pics" / "1.png").write_bytes(b"\x89PNG")
    here, there = reg(conn, docs, "")[0]["key"], reg(conn, docs, "w1")[0]["key"]
    turn(there, far)
    return here, there, far


# ── 폴더와 파일 ─────────────────────────────────────────────────────────────

def test_the_same_path_opens_the_side_that_registered(lc, pair):
    here, there, _far = pair
    assert b"<p>hi</p>" in get(lc, f"/show/{here}/")[2]
    code, head, body = get(lc, f"/show/{there}/")
    assert code == 200 and b"<p>worker</p>" in body and "sandbox" in head["content-security-policy"]
    assert get(lc, f"/show/{here}/only-hub.txt")[0] == 200 and get(lc, f"/show/{there}/only-hub.txt")[0] == 404
    assert b"<p>worker</p>" in out(lc, f"/show/{there}/")[2]


def test_a_far_folder_reads_like_the_hubs(lc, pair, monkeypatch):
    _here, key, _far = pair
    code, head, _body = get(lc, f"/show/{key}/pics?a=1")
    assert (code, head["location"]) == (302, "pics/?a=1")
    code, _head, body = get(lc, f"/show/{key}/pics/", Sec_Fetch_Dest="document")
    assert code == 200 and "1.png" in body.decode() and '<span class="pc-n">w1</span>' in body.decode()
    assert b"w1" not in out(lc, f"/show/{key}/pics/", GUEST)[2], "손님에게는 PC 이름을 말하지 않는다"
    assert get(lc, f"/show/{key}/pics/1.png")[2] == b"\x89PNG"
    code, _head, body = get(lc, f"/show/{key}/b.md")
    assert code == 200 and "머리" in body.decode()
    code, _head, body = get(lc, f"/show/{key}/x.zip")
    assert code == 404 and "형식" in body.decode()
    for bad in ("../a.txt", "%2e%2e/a.txt", ".git/config", "none.txt"):
        assert get(lc, f"/show/{key}/{bad}")[0] == 404
    assert get(lc, f"/show/{key}/", "POST", b"x")[0] == 404
    monkeypatch.setattr(showroute, "FILE_MAX", 3)
    code, _head, body = get(lc, f"/show/{key}/pics/1.png")
    assert code == 404 and "파일은 있다" in body.decode()


def test_a_far_video_is_read_by_range(lc, pair, monkeypatch):
    _here, key, far = pair
    whole = (far / "big.mp4").read_bytes()
    monkeypatch.setattr(fileview.FarFile, "CHUNK", 1000)
    asked, real = [], farside.ask
    monkeypatch.setattr(farside, "ask", lambda pc, do, a, **kw: asked.append(a.get("size")) or real(pc, do, a, **kw))
    code, head, body = get(lc, f"/show/{key}/big.mp4")
    assert (code, body, head["accept-ranges"]) == (200, whole, "bytes")
    asked.clear()
    code, head, body = get(lc, f"/show/{key}/big.mp4", Range="bytes=5000-5099")
    assert (code, head["content-range"], body) == (206, f"bytes 5000-5099/{len(whole)}", whole[5000:5100])
    assert sum(n or 0 for n in asked) <= 1000, "구간만 묻는다"
    assert get(lc, f"/show/{key}/big.mp4", Range="bytes=-10")[2] == whole[-10:]
    assert get(lc, f"/show/{key}/big.mp4", Range=f"bytes={len(whole)}-")[0] == 416


def test_a_far_file_that_was_removed(lc, conn, ask, area, tmp_path):  # noqa: F811
    key = reg(conn, area["repo"] / "report.html", "w1")[0]["key"]
    (tmp_path / "f").mkdir()
    turn(key, tmp_path / "f" / "report.html")
    code, _head, body = get(lc, f"/show/{key}/report.html", Sec_Fetch_Dest="document")
    assert code == 502 and "지워졌다" in body.decode(), "관제소에 같은 파일이 있어도 그것을 안 연다"
    (tmp_path / "f" / "report.html").write_text("<p>w</p>")
    assert b"<p>w</p>" in get(lc, f"/show/{key}/report.html", Sec_Fetch_Dest="document")[2]


def test_a_pc_that_does_not_answer(lc, pair, short_dir):
    _here, key, _far = pair
    cut(short_dir)
    showreg.forget(key)
    for way, sees in ((lambda **h: get(lc, f"/show/{key}/", **h), "w1"), (lambda **h: out(lc, f"/show/{key}/", {**GUEST, **{k.replace("_", "-"): v for k, v in h.items()}}), "그 PC")):
        for dest in ("document", "image"):
            code, _head, body = way(Sec_Fetch_Dest=dest)
            assert code == 502 and f"{sees} 에 닿지 않는다" in body.decode()
            assert "꺼져 있다" not in body.decode() and "없는 파일" not in body.decode()
    assert "w1" not in out(lc, f"/show/{key}/", GUEST)[2].decode()


def test_a_key_the_worker_lost(lc, pair):
    _here, key, _far = pair
    showhost.drop(key)
    code, _head, body = get(lc, f"/show/{key}/", Sec_Fetch_Dest="document")
    assert code == 502 and "w1 에 이 등록이 남아 있지 않다" in body.decode()


# ── 포트 ────────────────────────────────────────────────────────────────────

class Says(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.server.gone.clear()
        if self.path == "/drop":
            self.server.first()
            self.connection.close()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if self.path == "/sse" else "text/plain")
        self.end_headers()
        self.wfile.write(self.server.word)
        self.wfile.flush()
        if self.path == "/sse":
            self.connection.settimeout(10)
            with contextlib.suppress(OSError):
                if self.connection.recv(1) == b"":
                    self.server.gone.set()

    def log_message(self, *a):
        pass


@contextlib.contextmanager
def says(word, at=("127.0.0.1", 0), ctx=None):
    s = http.server.ThreadingHTTPServer(at, Says)
    s.word, s.gone, s.first, s.daemon_threads = word, threading.Event(), lambda: None, True
    if ctx:
        s.socket = ctx.wrap_socket(s.socket, server_side=True)
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    try:
        yield s
    finally:
        s.shutdown()
        s.server_close()


def test_the_same_port_opens_the_side_that_registered(lc, conn, ask):  # noqa: F811
    with says(b"hub") as hub, says(b"worker", ("127.0.0.2", hub.server_address[1])):
        url = f"http://127.0.0.1:{hub.server_address[1]}"
        here, there = reg(conn, url, "")[0]["key"], reg(conn, url, "w1")[0]["key"]
        turn(there, url.replace("127.0.0.1", "127.0.0.2"))
        code, head, _body = get(lc, f"/show/{here}/x")
        assert code == 302 and head["location"] == f"{url}/x"
        assert out(lc, f"/show/{here}/x")[2] == b"hub"
        code, head, body = get(lc, f"/show/{there}/x")
        assert (code, body) == (200, b"worker") and "sandbox" in head["content-security-policy"]
        assert out(lc, f"/show/{there}/x")[2] == b"worker"


def test_the_direct_address_only_reads(lc, conn, ask):  # noqa: F811
    with ShowApp() as app:
        key = reg(conn, f"http://127.0.0.1:{app.port}/app/", "w1")[0]["key"]
        try:
            code, _head, body = get(lc, f"/show/{key}/app/", Sec_Fetch_Dest="document")
            page = body.decode()
            assert code == 200 and f"/show/{key}/app/a.css" in page and f"127.0.0.1:{app.port}/app/me" not in page
            assert get(lc, f"/show/{key}/app/i.png")[2] == b"\x89PNG-fixture"
            code, head, _body = get(lc, f"/show/{key}/app/go")
            assert code == 302 and head["location"].endswith(f"/show/{key}/app/me") and "/~" not in head["location"]
            for more in ({}, {"X-Show-Method": "PUT"}):
                assert get(lc, f"/show/{key}/app/login", "POST", b"me", **more)[0] == 404
            assert {m for m, _p, _h in app.requests} == {"GET"}
            assert out(lc, f"/show/{key}/app/login", {**OWNER, "Sec-Fetch-Dest": "empty"}, "POST", b"me")[0] == 200
            assert json.loads(out(lc, f"/show/{key}/app/me")[2]) == {"who": "me-1"}
            assert get(lc, f"/show/{key}/app/me")[0] == 401, "사외에서 로그인한 자리를 사내가 물려받지 않는다"
        finally:
            showproxy.drop_key(key)


def test_events_flow_and_stop_when_the_browser_leaves(lc, conn, ask):  # noqa: F811
    with says(b"data: one\n\n") as app:
        key = reg(conn, f"http://127.0.0.1:{app.server_address[1]}", "w1")[0]["key"]
        c = http.client.HTTPConnection(*lc.srv.server_address[:2], timeout=10)
        c.request("GET", f"/show/{key}/sse")
        r = c.getresponse()
        assert r.status == 200 and r.read1(100) == b"data: one\n\n"
        assert not app.gone.wait(0.3), "듣는 동안은 안 끊는다"
        r.close()
        c.close()
        assert app.gone.wait(10), "떠난 브라우저의 이음이 작업자의 자리를 쥐고 있다"


@pytest.fixture
def tls(tmp_path):
    pem = tmp_path / "t.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2", "-subj", "/CN=w1",
                    "-keyout", str(tmp_path / "k"), "-out", str(tmp_path / "c")], check=True, capture_output=True)
    pem.write_bytes((tmp_path / "k").read_bytes() + (tmp_path / "c").read_bytes())
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(pem)
    return ctx


def test_an_https_server_on_the_worker(lc, conn, ask, tls):  # noqa: F811
    with says(b"secure", ctx=tls) as app:
        key = reg(conn, f"https://127.0.0.1:{app.server_address[1]}", "w1")[0]["key"]
        assert get(lc, f"/show/{key}/")[::2] == (200, b"secure")


def test_a_port_that_closed_and_a_pc_that_left_are_told_apart(lc, conn, ask, short_dir):  # noqa: F811
    with says(b"x") as app:
        key = reg(conn, f"http://127.0.0.1:{app.server_address[1]}", "w1")[0]["key"]
        assert get(lc, f"/show/{key}/", Sec_Fetch_Dest="document")[0] == 200
        code, _head, body = get(lc, f"/show/{key}/drop")
        assert code == 502 and "읽다가 졌다" in body.decode(), "산 서버가 말하다 끊었다"
        app.first = lambda: cut(short_dir)
        assert "w1 에 닿지 않는다" in get(lc, f"/show/{key}/drop")[2].decode(), "말하는 사이에 다리가 끊겼다"
        os.symlink("../far.sock", short_dir / "run" / "far" / "w1.sock")
    code, _head, body = get(lc, f"/show/{key}/", Sec_Fetch_Dest="document")
    down = body.decode()
    assert code == 502 and "닿지 않는다" not in down and str(app.server_address[1]) in down and "w1" in down
    cut(short_dir)
    for dest in ("document", "image"):
        code, _head, body = get(lc, f"/show/{key}/", Sec_Fetch_Dest=dest)
        assert code == 502
        if dest == "document":
            assert "w1 에 닿지 않는다" in body.decode()
    showreg.forget(key)
    assert "w1 에 닿지 않는다" in get(lc, f"/show/{key}/a.png", Sec_Fetch_Dest="image")[2].decode()


# ── `/f/<자리>/…?pc=` ───────────────────────────────────────────────────────

@pytest.fixture
def place(tmp_path, monkeypatch, conn):  # noqa: F811
    """작업자의 자리 하나. 이 PC 의 같은 자리를 보면 진다."""
    root = tmp_path / "w-place"
    (root / "d").mkdir(parents=True)
    (root / "d" / "a.py").write_text("print('worker')\n")
    (root / "d" / "b.md").write_text("# 머리")
    (root / "d" / "p.png").write_bytes(b"\x89PNG\x00\xff")
    (root / "d" / "z.bin").write_bytes(b"\x00\xff" * 700_000)
    (root / "d" / "db.env").write_text("비밀")
    (root / "out").symlink_to("/etc")
    monkeypatch.setattr(fileview, "places", lambda: {"it": str(root)})
    monkeypatch.setattr(fileview, "resolve", lambda *a: pytest.fail("이 PC 의 같은 자리를 봤다"))
    return root


def test_a_far_place_opens_text_pictures_and_downloads(lc, place, monkeypatch):
    code, _head, body = get(lc, "/f/it/d/a.py?pc=w1")
    page = body.decode()
    assert code == 200 and "worker" in page and '<span class="pc-n">w1</span>' in page and "/f/it/d/a.py?dl=1&amp;pc=w1" in page
    assert "머리" in get(lc, "/f/it/d/b.md?pc=w1")[2].decode()
    code, head, body = get(lc, "/f/it/d/p.png?pc=w1")
    assert (code, head["content-type"], body) == (200, "image/png", b"\x89PNG\x00\xff")
    code, head, body = get(lc, "/f/it/d/a.py?dl=1&pc=w1")
    assert code == 200 and head["content-disposition"].startswith("attachment") and body == b"print('worker')\n"
    monkeypatch.setattr(fileview.FarFile, "CHUNK", 300_000)
    code, head, body = get(lc, "/f/it/d/z.bin?pc=w1")
    assert code == 200 and body == (place / "d" / "z.bin").read_bytes() and head["content-length"] == str(len(body))


def test_a_far_place_refuses_and_never_falls_back(lc, place, short_dir):
    for pc in ("w9", "../w1", "w1/..", "local", "W1%00", "-"):
        code, _head, body = get(lc, f"/f/it/d/a.py?pc={pc}")
        assert code == 404 and "등록된 작업자 PC" in body.decode(), pc
    assert get(lc, "/f/it/d/none.py?pc=w1")[0] == 404 and get(lc, "/f/nowhere/a?pc=w1")[0] == 404
    for bad in ("../x", "%2e%2e/x", "out/passwd", "d/../../x"):
        assert get(lc, f"/f/it/{bad}?pc=w1")[0] in (403, 404), bad
    code, _head, body = get(lc, "/f/it/d/db.env?pc=w1")
    assert code in (403, 404) and "비밀" not in body.decode()
    cut(short_dir)
    code, _head, body = get(lc, "/f/it/d/a.py?pc=w1")
    assert code == 502 and "w1 에 닿지 않는다" in body.decode() and "찾지 못했다" not in body.decode()


class Sends(http.server.BaseHTTPRequestHandler):
    """물은 대로 보내는 앱 — `/go?<주소>` 는 302, `/late?<주소>` 는 `Refresh`, 나머지는 그 주소들이 든 쪽이다."""

    def do_GET(self):  # noqa: N802
        path, _q, to = self.path.partition("?")
        body = self.server.page.encode()
        self.send_response(302 if path == "/go" else 200)
        if path in ("/go", "/late"):
            self.send_header(*(("Location", to) if path == "/go" else ("Refresh", f"0; url={to}")))
        self.send_header("Content-Type", "text/css" if path == "/a.css" else "text/html")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def sends(lc, conn, ask):  # noqa: F811
    """작업자의 앱 하나와 그 열쇠. 관제소에는 같은 PC 의 두 포트가 이미 등록돼 있다."""
    with says(b"hub") as other, says(b"hub") as hub:
        s = http.server.ThreadingHTTPServer(("127.0.0.2", hub.server_address[1]), Sends)
        threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        s.page, s.mine, s.other = "", hub.server_address[1], other.server_address[1]
        hubs = [reg(conn, f"http://127.0.0.1:{p}", "")[0]["key"] for p in (s.mine, s.other)]
        s.key = reg(conn, f"http://127.0.0.1:{s.mine}", "w1")[0]["key"]
        turn(s.key, f"http://127.0.0.2:{s.mine}")
        s.clean = lambda text: not [k for k in hubs if k in text] and f"/offsite/http/127.0.0.1:{s.mine}" not in text
        yield s
        s.shutdown()
        s.server_close()


@pytest.mark.parametrize("base", ["http://127.0.0.1:8097", "http://192.0.2.8:8097"])
def test_a_workers_redirect_never_leaves_for_the_hubs_port(lc, sends, monkeypatch, base):
    monkeypatch.setattr(config, "OPS_SVC_BASE", base)
    key, mine, other = sends.key, sends.mine, sends.other
    doc = {"Sec-Fetch-Dest": "document"}

    def go(to):
        near = get(lc, f"/show/{key}/go?{to}", **{"Sec_Fetch_Dest": "document"})[1]["location"]
        far = out(lc, f"/show/{key}/go?{to}")[1]["location"]
        guest = out(lc, f"/show/{key}/go?{to}", {**GUEST, **doc})[1]["location"]
        assert all(map(sends.clean, (near, far, guest)))
        lead = guest.partition("/~")[0]
        return near, far.removeprefix(lead), guest.removeprefix(lead), lead
    for host in ("127.0.0.1", "localhost", "LOCALHOST", "0.0.0.0", "[::1]", "me@127.0.0.1"):
        for to, rest in ((f"http://{host}:{mine}/a?b=1", "a?b=1"), (f"http://{host}:{mine}", ""), (f"//{host}:{mine}/a", "a"), (f"http://{host}:{mine}?c", "?c")):
            near, far, guest, _lead = go(to)
            assert (near, far, guest) == (f"/show/{key}/{rest}", f"/~{T}/show/{key}/{rest}", f"/~{T}/show/{key}/{rest}"), to
    for scheme, host, port in (("http", "localhost", other), ("https", "127.0.0.1", mine), ("http", "[::1]", other)):
        near, far, guest, lead = go(f"{scheme}://{host}:{port}/login?x=1")
        assert near == f"/offsite/{scheme}@w1/{host}:{port}/login?x=1" == far.removeprefix(lead), "그 PC 의 포트로 물어 연다"
        assert guest == f"/~{T}/show/{key}/{showproxy.OTHER_SUB}" and "w1" not in guest and str(port) not in guest
    assert go("https://example.com/a")[0] == "https://example.com/a"
    code, _head, body = out(lc, go(f"http://localhost:{other}/")[2].removeprefix(f"/~{T}"), {**GUEST, **doc})
    assert code == 502 and "다른 서버" in body.decode() and "w1" not in body.decode()
    code, _head, body = get(lc, f"/offsite/http@w1/localhost:{other}/login?x=1")
    assert code == 200 and "작업자 PC" in body.decode()


def test_the_consoles_own_address_and_what_rides_in_a_query(lc, sends, monkeypatch):
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://127.0.0.1:8097")
    key, base = sends.key, "http://127.0.0.1:8097"
    assert get(lc, f"/show/{key}/go?{base}/issues/5")[1]["location"] == f"{base}/issues/5"
    assert out(lc, f"/show/{key}/go?{base}/issues/5")[1]["location"].endswith("/issues/5")
    back = f"http://127.0.0.1:{sends.mine}/x"
    for to in (f"/login?next={back}", f"https://example.com/?next={back}"):
        loc = out(lc, f"/show/{key}/go?{to}")[1]["location"]
        assert sends.clean(loc) and urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query)["next"] == [back], "질의에 든 것은 그 앱이 읽을 글이다"


def test_the_registered_address_of_the_worker_counts_too(lc, sends, conn):  # noqa: F811
    """등록한 주소가 루프백이 아니면 그 주소의 다른 포트도 그 PC 의 것이고, 등록에 없는 주소는 안 받는다."""
    conn.execute("UPDATE show SET target=? WHERE key=?", (f"http://192.0.2.7:{sends.mine}", sends.key))
    conn.commit()
    showreg.forget(sends.key)
    assert get(lc, f"/show/{sends.key}/go?http://192.0.2.7:{sends.mine}/a")[1]["location"] == f"/show/{sends.key}/a"
    loc = get(lc, f"/show/{sends.key}/go?http://192.0.2.7:{sends.other}/a")[1]["location"]
    assert loc == f"/offsite/http@w1/192.0.2.7:{sends.other}/a" and get(lc, loc)[0] == 200
    assert get(lc, loc.replace("192.0.2.7", "192.0.2.8"))[0] == 404


def test_a_workers_page_does_not_carry_the_hubs_ports(lc, sends, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    mine, other, front = sends.mine, sends.other, f"/wd/show/{sends.key}"
    sends.page = (f'<a href="http://localhost:{mine}/a">1</a><a href="http://127.0.0.1:{mine}">2</a><img src="//localhost:{other}/i.png">'
                  f'<form action="http://127.0.0.1:{other}/login"></form><meta http-equiv="refresh" content="3;url=http://localhost:{other}/m">'
                  f'<a href="https://example.com/">3</a>글 http://localhost:{other}/t')
    page = get(lc, f"/show/{sends.key}/", Sec_Fetch_Dest="document")[2].decode().split("</script>")[-1]
    far = "/wd/offsite/http@w1"
    assert page == (f'<a href="{front}/a">1</a><a href="{front}/">2</a><img src="{far}/localhost:{other}/i.png">'
                    f'<form action="{far}/127.0.0.1:{other}/login"></form><meta http-equiv="refresh" content="3;url={far}/localhost:{other}/m">'
                    f'<a href="https://example.com/">3</a>글 http://localhost:{other}/t')
    assert get(lc, f"/show/{sends.key}/late?http://localhost:{other}/z")[1]["refresh"] == f"0; url={far}/localhost:{other}/z"
    sends.page = f"a{{background:url(http://localhost:{other}/b.png)}} @import 'http://localhost:{mine}/c.css';"
    assert get(lc, f"/show/{sends.key}/a.css")[2].decode() == f"a{{background:url({far}/localhost:{other}/b.png)}} @import '{front}/c.css';"


# ── 글 속 `localhost` ───────────────────────────────────────────────────────

def test_a_workers_localhost_registers_and_opens_on_that_pc(lc, conn, ask, monkeypatch):  # noqa: F811
    with says(b"hub") as hub, says(b"worker", ("127.0.0.2", hub.server_address[1])):
        port = hub.server_address[1]
        at = f"/offsite/http@w1/localhost:{port}/x?a=1"
        code, _head, body = get(lc, at)
        page = body.decode()
        assert code == 200 and "작업자 PC" in page and '<span class="pc-n">w1</span>' in page and f'action="{at}"' in page
        assert 'id="offsite-open"' not in page and "원래 주소" not in page and ask == [], "GET 은 등록하지 않는다"
        monkeypatch.setattr(console.auth, "form_ok", lambda t: t == "ok")
        code, head, _body = get(lc, at, "POST", b"token=ok", Content_Type="application/x-www-form-urlencoded")
        key = conn.execute("SELECT key FROM show WHERE pc='w1'").fetchone()["key"]
        assert code == 302 and head["location"].endswith(f"/show/{key}/x?a=1") and ask == [("w1", "add")]
        turn(key, f"http://127.0.0.2:{port}")
        code, head, _body = get(lc, at, Sec_Fetch_Dest="document")
        assert code == 302 and get(lc, f"/show/{key}/x?a=1")[2] == b"worker"
        code, head, _body = relay_request(lc.outer, "GET", at, {"Sec-Fetch-Dest": "document"}, origin="https://out.example")
        assert code == 302 and head["location"].endswith(f"/show/{key}/x?a=1"), "이 브라우저가 닿을 원래 주소가 없으니 갈림 화면도 없다"


def test_a_workers_localhost_when_it_cannot_open(lc, conn, ask, short_dir):  # noqa: F811
    with says(b"x") as app:
        port = app.server_address[1]
        reg(conn, f"http://localhost:{port}", "w1")
        for bad in (f"http@w9/localhost:{port}", f"http@/localhost:{port}", f"http@w1/192.0.2.8:{port}", f"http@../localhost:{port}", "http@w1/localhost"):
            for method in ("GET", "POST"):
                assert get(lc, f"/offsite/{bad}/", method, b"token=x" if method == "POST" else None)[0] in (403, 404), bad
        cut(short_dir)
        code, _head, body = get(lc, f"/offsite/http@w1/localhost:{port}/")
        assert code == 200 and "w1 에 닿지 않는다" in body.decode() and "꺼져 있다" not in body.decode()


# ── 목록과 내 링크 ──────────────────────────────────────────────────────────

def test_the_list_names_the_other_pc(lc, pair, monkeypatch):
    here, there, _far = pair
    rows = {k: part for part in get(lc, "/show")[2].decode().split('<div class="row">')[1:] for k in (here, there) if f'value="{k}"' in part}
    assert '<span class="pc-n">w1</span>' in rows[there] and "pc-n" not in rows[here]


@pytest.fixture
def link(lc, conn, ask, monkeypatch):  # noqa: F811
    """작업자의 포트를 여는 내 링크 하나 → `(행, 포트의 앱, 지금 상태를 묻는 함수)`."""
    monkeypatch.setattr(mylinks_view, "_SEEN", {})
    with says(b"w") as app:
        url = f"http://localhost:{app.server_address[1]}/t"
        key = reg(conn, url, "w1")[0]["key"]
        rid = "my-0000000a"
        people.pref_set(conn, mylinks.KEY, None, json.dumps([{"id": rid, "name": "도구", "url": url, "show": key}], ensure_ascii=False))

        def look():
            showreg.forget(mylinks.load(conn)[0]["show"])
            return mylinks_view._act_look(conn, {})[1]["rows"][rid]
        yield rid, app, look


def test_a_link_to_another_pc_says_what_it_knows(link, conn, short_dir):  # noqa: F811
    rid, app, look = link
    port = app.server_address[1]
    got = look()
    assert (got["st"], got["why"]) == ("", "") and '<span class="pc-n">w1</span>' in got["way"] and "관제소 PC 에서만" not in got["way"]
    key = mylinks.load(conn)[0]["show"]
    showhost.drop(key)
    got = look()
    assert "닫힘" in got["st"] and "w1 에 이 등록이 남아 있지 않아" in got["why"] and "다시 잇기" in got["why"]
    assert mylinks.relink(conn, rid)["show"] and showreg.get(conn, mylinks.load(conn)[0]["show"])["pc"] == "w1"
    assert not conn.execute("SELECT 1 FROM show WHERE pc=''").fetchone(), "관제소의 같은 포트로 잇지 않는다"
    assert look()["st"] == ""
    app.shutdown()
    app.socket.close()
    got = look()
    assert "도구 꺼짐" in got["st"] and f"w1 의 {port}" in got["why"]
    cut(short_dir)
    got = look()
    assert "확인 못 함" in got["st"] and "w1 에 닿지 않아" in got["why"] and "다시 잇기" not in got["why"] and "다른 폴더" not in got["why"]
    card = mylinks_view._row_html("tok", mylinks.load(conn)[0], 0, 1, is_open=False, form=None, errors={}, fresh=False)
    assert "w1 에 닿지 않아" in card and '<span class="pc-n">w1</span>' in card, "마지막으로 안 것이 다음 그림에도 선다"


def test_every_far_word_has_its_own_sentence():
    row = {"id": "my-0000000a", "name": "도구", "url": "http://localhost:8181/", "show": "a" * 32}
    said = {why: mylinks_view._why_html(row, why, "w1") for why in (*showreg.FAR_WHY, *(w for w in showreg._SEEN_WHY if w))}
    assert len(set(said.values())) == len(said) and all("이 PC" not in s for s in said.values())
    assert not [w for w in showreg.FAR_WHY if "다른 폴더" in said[w]] and set(showreg.FAR_WHY) <= set(showroute._WHY)


def test_editing_a_link_keeps_it_on_its_pc(link, conn):  # noqa: F811
    rid, _app, _look = link
    with says(b"w2") as other:
        got = mylinks.edit(conn, rid, "도구", f"http://localhost:{other.server_address[1]}/", show=True)
        assert showreg.get(conn, got["show"])["pc"] == "w1"
        with pytest.raises(showreg.Refused, match="^(?!w1: )"):
            mylinks.edit(conn, rid, "도구", "http://192.0.2.8:5173/", show=True)
