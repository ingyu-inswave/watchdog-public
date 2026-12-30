"""다른 PC 가 없을 때의 `/show`·`/offsite/`·`/f/`(이슈 #20676) — 다른 PC 를 여는 길이 생기기 앞과 같은 답이고, SQL 과 프로세스(git)가 안 는다.

`WAS` 는 그 길이 없던 판(16c82ad21 의 앞)에서 `walk` 로 잰 값이다. `list` 의 SQL 하나는 지울 때가 된 행을 찾는 것이다(`showreg._cited`, 이슈 #20827). 그때 글도 글자까지 견줬고, 여기서는 PC 의 흔적이 없는 것만 본다."""
import datetime
import http.client
import http.server
import re
import subprocess
import threading

import pytest

import config
import console
import decisions
import fileview
import mdrender
import mylinks
import mylinks_view
import relayproto
import sessguard
import showreg
import textlinks
import tracker
from helpers import LiveConsole, relay_request

OWNER = {relayproto.H_TICKET: "0123456789abcdef" * 2, relayproto.H_VIEWER: "1" * 32, "Sec-Fetch-Dest": "document"}


class App(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"app " + self.path.encode())

    def log_message(self, *a):
        pass


@pytest.fixture
def app():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), App)
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    yield s.server_address[1]
    s.shutdown()
    s.server_close()


def walk(tmp_path, monkeypatch, relay_srv, port):
    """화면마다 `(상태, 가는 곳, SQL 수, 프로세스 수, 글)`. 때마다 다른 글자(열쇠, 포트, 토큰, 때)는 지운다."""
    served = tmp_path / "served"
    site = served / "site"
    (site / "pics").mkdir(parents=True)
    (site / "index.html").write_text("<p>hi</p>")
    (site / "pics" / "1.png").write_bytes(b"\x89PNG")
    (site / "v.mp4").write_bytes(b"0123456789")
    (served / "gone").mkdir()
    place = tmp_path / "place"
    place.mkdir()
    (place / "a.py").write_text("print(1)\n")
    (place / "p.png").write_bytes(b"\x89PNG\x00\xff")
    for name, value in (("MERGE_REPOS", {}), ("OPS_SVC_BASE", "http://127.0.0.1:8097"), ("LEGACY_OPS_BASES", ()), ("CODE_SERVER_BASE", "")):
        monkeypatch.setattr(config, name, value)
    for name in ("JOBS_ROOT", "JOBS_ARCHIVE_ROOT", "PROOF_ROOT"):
        monkeypatch.setattr(showreg, name, str(tmp_path / name))
    monkeypatch.setattr(showreg, "SERVED_ROOT", str(served))
    monkeypatch.setattr(fileview, "places", lambda: {"it": str(place)})
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(mylinks_view, "_SEEN", {})

    keys, conn = {}, tracker.connect()
    for n, (name, target) in enumerate((("folder", site), ("lost", served / "gone"), ("port", f"http://127.0.0.1:{port}"))):
        at = (datetime.datetime.now() - datetime.timedelta(hours=9 - n)).isoformat(timespec="seconds")
        keys[name] = showreg.register(conn, str(target), issue=None, title=name, session="", now=at)[0]["key"]
    link = mylinks.add(conn, "도구", f"http://127.0.0.1:{port}/t", show=True)
    (served / "gone").rmdir()

    counts, connect, start = {"sql": 0, "proc": 0}, tracker.connect, subprocess.Popen.__init__

    def counted(*a, **k):
        c = connect(*a, **k)
        c.set_trace_callback(lambda _s: counts.__setitem__("sql", counts["sql"] + 1))
        return c

    def started(self, *a, **k):
        counts["proc"] += 1
        return start(self, *a, **k)
    monkeypatch.setattr(tracker, "connect", counted)
    monkeypatch.setattr(subprocess.Popen, "__init__", started)

    def plain(text):
        text = text.decode("utf-8", "replace") if isinstance(text, bytes) else text or ""
        text = re.sub(r"[0-9a-f]{32,}", "K", text).replace(str(port), "PORT").replace(link["id"], "LINK").replace(str(tmp_path), "TMP")
        text = re.sub(r'data-fresh-boot="[^"]*"|(name="token" value=")[^"]*', r"\1", text)
        return re.sub(r"\d{4}-\d{2}-\d{2}T[\d:]+|\b\d{2}-\d{2}\b|\b\d{2}:\d{2}(:\d{2})?\b", "T", text)

    seen = {}

    def note(name, call):
        for k in keys.values():
            showreg.forget(k)
        textlinks.clear()
        counts.update(sql=0, proc=0)
        code, loc, data = call()
        seen[name] = (code, plain(loc), counts["sql"], counts["proc"], plain(data))

    with LiveConsole() as lc:
        def inside(path, **headers):
            c = http.client.HTTPConnection(*lc.srv.server_address[:2], timeout=20)
            c.request("GET", path, headers={k.replace("_", "-"): v for k, v in headers.items()})
            r = c.getresponse()
            out = r.status, r.getheader("Location"), r.read()
            c.close()
            return out

        def outside(path):
            code, head, data = relay_request(relay_srv, "GET", path, OWNER, origin="https://out.example")
            return code, head.get("location"), data
        doc = {"Sec_Fetch_Dest": "document"}
        folder, at = f"/show/{keys['folder']}", f"/offsite/http/127.0.0.1:{port}/a?b=1"
        inside("/show")                                       # 처음 한 번만 하는 일은 재지 않는다
        sessguard.has_far()
        for name, path, headers in (("folder", f"{folder}/", doc), ("listing", f"{folder}/pics/", doc), ("slash", f"{folder}/pics?a=1", {}),
                                    ("video", f"{folder}/v.mp4", {"Range": "bytes=2-5"}), ("none", f"{folder}/none", {}),
                                    ("lost", f"/show/{keys['lost']}/", doc), ("port", f"/show/{keys['port']}/x?y=1", doc),
                                    ("offsite", at, {}), ("place", "/f/it/a.py", {}), ("picture", "/f/it/p.png", {}),
                                    ("download", "/f/it/a.py?dl=1", {}), ("outside the place", "/f/it/../x", {}), ("list", "/show", {})):
            note(name, lambda path=path, headers=headers: inside(path, **headers))
        note("relayed folder", lambda: outside(f"{folder}/pics/"))
        note("relayed port", lambda: outside(f"/show/{keys['port']}/x?y=1"))
        showreg.off(conn, keys["port"])
        note("offsite unregistered", lambda: inside(at))
        note("closed link", lambda: (200, None, str(mylinks_view._act_look(conn, {})[1]["rows"])))
    url = "http://localhost:5173/a?b=1&c=2"
    for name, who in (("text", textlinks.by("")), ("unknown writer", textlinks.by_session(bg="cccccccc"))):
        with who:
            note(name, lambda: (200, None, " ".join((textlinks.esc(url), textlinks.html("a http://127.0.0.1:3/x"),
                                                     mdrender._md_inline(f"[글]({url}) {url}"), decisions.see_html([("화면", url)])))))
    conn.close()
    return seen


WAS = {
    "folder": (200, "", 5, 0), "listing": (200, "", 2, 0), "slash": (302, "pics/?a=1", 2, 0), "video": (206, "", 2, 0), "none": (404, "", 2, 0),
    "lost": (502, "", 1, 0), "port": (302, "http://127.0.0.1:PORT/x?y=1", 5, 0), "offsite": (302, "/show/K/a?b=1", 1, 0),
    "place": (200, "", 0, 0), "picture": (200, "", 0, 0), "download": (200, "", 0, 0), "outside the place": (403, "", 0, 0), "list": (200, "", 6, 0),
    "relayed folder": (200, "", 2, 0), "relayed port": (200, "", 2, 0), "offsite unregistered": (200, "", 1, 0), "closed link": (200, "", 0, 0),
    "text": (200, "", 0, 0), "unknown writer": (200, "", 0, 0)}


def test_one_pc_is_as_it_was(tmp_path, monkeypatch, relay_srv, app):
    import farside
    for name in ("ask", "stream"):
        monkeypatch.setattr(farside, name, lambda *a, **k: pytest.fail("창구에 물었다"))
    monkeypatch.setattr(showreg, "worker_pc", lambda *a: pytest.fail("작업자를 찾았다"))
    got = walk(tmp_path, monkeypatch, relay_srv, app)
    assert {name: row[:4] for name, row in got.items()} == WAS
    for name, row in got.items():
        shown = re.sub(r"<(script|style)\b.*?</\1>", "", row[4], flags=re.S)
        assert 'class="pc-n"' not in shown and "?pc=" not in shown and "작업자 PC" not in shown, name
    assert got["text"] == got["unknown writer"] and "as-written" not in got["text"][4]
