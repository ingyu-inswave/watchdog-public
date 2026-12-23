"""앱 받기(`server/appget.py`, 이슈 #20594 판 5) — 새 판 묻기, 로그인 받기, 링크 받기, 이어 받기, 받는 중 새 판, 로그의 열쇠.

서버는 루프백 빈 포트에 띄운다. 앱 폴더는 루트 conftest 가 시험마다 돌린 임시 `tracker.DB_PATH` 옆이다."""
import hashlib
import http.client
import io
import json
import os
import socket
import struct
import threading
import time

import pytest

from server import app, appfile, appget, applink_srv, db, people_srv, webauth

APP = {"Sec-Fetch-Site": "none", "X-WD-App": "1"}
SIZE = 2 * appfile.PIECE + 123


def put(code, size=SIZE, note="바뀐 것"):
    data = (appfile.MAGIC + bytes([code]) * 8 + os.urandom(64)) * (size // 76 + 1)
    data = data[:size]
    appfile.put(io.BytesIO(data), f"0.4.{code}", code, hashlib.sha256(data).hexdigest(), note)
    return data


def wait_for(fn, tries=500):
    for _ in range(tries):
        if fn():
            return True
        time.sleep(0.01)
    return False


class Running:
    def __init__(self, base=""):
        self.conn = db.connect()
        db.init(self.conn)
        self.alice = people_srv.add(self.conn, "alice")["id"]
        self.bob = people_srv.add(self.conn, "bob")["id"]
        self.srv = app.make_server("127.0.0.1", 0, base=base)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def cookie(self, uid=None):
        with db.tx(self.conn):
            cookie, _csrf = webauth.login_start(self.conn, uid or self.alice, ip="127.0.0.1", ua="t")
        return {"Cookie": f"{webauth.COOKIE}={cookie}"}

    def get(self, path, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.request("GET", path, headers=headers or {})
            r = c.getresponse()
            return r.status, r.headers, r.read()
        finally:
            c.close()

    def link(self, uid=None):
        return applink_srv.create(self.conn, uid or self.alice, "외주")

    def count(self, lid):
        return self.conn.execute("SELECT n FROM app_link WHERE id=?", (lid,)).fetchone()[0]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.conn.close()


@pytest.fixture
def run():
    r = Running()
    yield r
    r.close()


# ── 새 판 묻기 ────────────────────────────────────────────────────────

def test_latest_needs_only_the_app_headers(run):
    code, h, body = run.get("/api/app/latest", APP)
    assert (code, json.loads(body), h["Cache-Control"]) == (200, {}, "no-store")
    data = put(6)
    code, h, body = run.get("/api/app/latest", APP)
    assert (code, h["Cache-Control"]) == (200, "no-store")
    assert json.loads(body) == {"version": "0.4.6", "code": 6, "note": "바뀐 것", "bytes": len(data)}
    for bad in ({}, {"X-WD-App": "1"}, {"Sec-Fetch-Site": "same-origin", "X-WD-App": "1"}, run.cookie()):
        code, h, body = run.get("/api/app/latest", bad)
        assert (code, json.loads(body)["error"], h["Cache-Control"]) == (403, "app_only", "no-store")


# ── 로그인 받기 ───────────────────────────────────────────────────────

def test_get_without_login_goes_to_login(run):
    put(6)
    for headers in ({}, {"Cookie": f"{webauth.COOKIE}=wds_nope"}):
        code, h, body = run.get("/app/get", headers)
        assert (code, h["Location"], body) == (302, "/login?next=%2Fapp", b"")


def test_get_of_a_disabled_person_goes_to_login_like_other_screens(run):
    put(6)
    ck = run.cookie(run.bob)
    people_srv.set_disabled(run.conn, run.bob, True)
    assert [run.get(p, ck)[0] for p in ("/app/get", "/token")] == [302, 302]


def test_login_redirect_carries_the_prefix():
    r = Running(base="/watchdog")
    try:
        code, h, _b = r.get("/watchdog/app/get")
        assert (code, h["Location"]) == (302, "/watchdog/login?next=%2Fapp")
    finally:
        r.close()


def test_get_whole_file(run):
    ck = run.cookie(run.bob)                                # 관리자가 아닌 팀원도 받는다
    code, h, body = run.get("/app/get", ck)
    assert (code, h["Location"], body) == (302, "/app", b"")      # 까닭은 그 화면이 말한다
    data = put(6)
    code, h, body = run.get("/app/get", ck)
    assert code == 200 and body == data
    assert h["Content-Type"] == "application/vnd.android.package-archive"
    assert h["Content-Disposition"] == 'attachment; filename="watchdog-0.4.6-6.apk"'
    assert h["Content-Length"] == str(len(data)) and h["Cache-Control"] == "private, no-store"
    assert h["ETag"] == f'"{hashlib.sha256(data).hexdigest()}"' and h["Accept-Ranges"] == "bytes"
    assert h.get_all("X-Content-Type-Options") == ["nosniff"] and h["Content-Range"] is None
    assert h[app.VERSION_HEADER]


# ── 이어 받기 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("rng,first,last", [
    ("bytes=0-", 0, SIZE - 1), ("bytes=5-", 5, SIZE - 1), ("bytes=5-9", 5, 9), ("bytes=0-0", 0, 0),
    (f"bytes={SIZE - 1}-", SIZE - 1, SIZE - 1), (f"bytes=100-{SIZE + 50}", 100, SIZE - 1),
    (f"bytes=3-{appfile.PIECE + 10}", 3, appfile.PIECE + 10)])
def test_one_range(run, rng, first, last):
    data = put(6)
    code, h, body = run.get("/app/get", {**run.cookie(), "Range": rng})
    assert code == 206 and body == data[first:last + 1]
    assert h["Content-Range"] == f"bytes {first}-{last}/{SIZE}" and h["Content-Length"] == str(last - first + 1)


@pytest.mark.parametrize("rng", ["bytes=-5", "bytes=9-5", "bytes=1-2,4-5", "items=1-2", "bytes=a-b", "bytes=", "bytes=" + "9" * 40 + "-"])
def test_other_range_shapes_give_the_whole_file(run, rng):
    data = put(6, 4000)
    code, h, body = run.get("/app/get", {**run.cookie(), "Range": rng})
    assert (code, body, h["Content-Range"]) == (200, data, None)


def test_out_of_range_is_416(run):
    put(6)
    lid, key = run.link()
    for path, headers in (("/app/get", run.cookie()), (f"/app/l/{key}/get", {})):
        code, h, _b = run.get(path, {**headers, "Range": f"bytes={SIZE}-"})
        assert (code, h["Content-Range"]) == (416, f"bytes */{SIZE}")
    assert run.count(lid) == 0


def test_if_range(run):
    old = put(6)
    tag = f'"{hashlib.sha256(old).hexdigest()}"'
    ck = run.cookie()
    ask = lambda t: run.get("/app/get", {**ck, "Range": "bytes=1000-", "If-Range": t})  # noqa: E731
    code, _h, body = ask(tag)
    assert (code, body) == (206, old[1000:])
    new = put(7)                                            # 끊긴 사이 새 판이 올라왔다 — 섞지 않고 처음부터
    for t in (tag, "W/" + tag, "Wed, 23 Dec 2026 00:00:00 GMT"):
        code, _h, body = ask(t)
        assert (code, body) == (200, new), t


def test_if_match_never_joins_two_versions(run):
    """받다 끊긴 것을 `If-Match` 로 잇는 폰(안드로이드 내려받기)에 새 버전의 뒷부분을 주면 섞인 파일이 된다."""
    old = put(6)
    tag = f'"{hashlib.sha256(old).hexdigest()}"'
    lid, key = run.link()
    ask = lambda t, **h: run.get(f"/app/l/{key}/get", {"If-Match": t, **h})  # noqa: E731
    for t in (tag, f'"x", {tag}', "*"):
        code, _h, body = ask(t, Range="bytes=1000-")
        assert (code, body) == (206, old[1000:]), t
    new = put(7)
    for h in ({"Range": "bytes=1000-"}, {}):
        code, _h, body = ask(tag, **h)
        assert code == 412 and new[1000:1100] not in body
    assert run.count(lid) == 0                               # 돌려보낸 것은 받은 것으로 세지 않는다
    assert ask("*")[2] == new


def test_too_many_at_once_is_a_503_and_the_room_comes_back(run, monkeypatch, gated):
    reached, go = gated
    monkeypatch.setattr(appget, "_SENDS", threading.BoundedSemaphore(1))
    data = put(6)
    ck, got = run.cookie(), []
    t = threading.Thread(target=lambda: got.append(run.get("/app/get", ck)))
    t.start()
    assert reached.wait(20)
    code, h, _b = run.get("/app/get", ck)
    assert (code, h["Retry-After"]) == (503, "60")
    assert run.get("/api/app/latest", APP)[0] == 200         # 다른 끝점은 그대로 답한다
    go.set()
    t.join(20)
    assert got[0][2] == data
    assert wait_for(lambda: run.get("/app/get", ck)[0] == 200)
    for h in ({"Range": f"bytes={SIZE}-"}, {"If-Match": '"x"'}):            # 보내지 않고 끝난 것도 자리를 돌려준다
        run.get("/app/get", {**ck, **h})
    assert wait_for(lambda: run.get("/app/get", ck)[0] == 200)


# ── 링크 받기 ─────────────────────────────────────────────────────────

def test_link_page_and_download(run):
    data = put(6)
    lid, key = run.link()
    code, h, _b = run.get(f"/app/l/{key}")
    assert (code, h["Cache-Control"], h["Referrer-Policy"], run.count(lid)) == (200, "no-store", "no-referrer", 0)      # 화면은 세지 않는다
    code, h, body = run.get(f"/app/l/{key}/get")
    assert (code, body, run.count(lid)) == (200, data, 1)
    assert h["Content-Disposition"] == 'attachment; filename="watchdog-0.4.6-6.apk"'
    assert run.get(f"/app/l/{key}/get", {"Range": "bytes=0-"})[0] == 206 and run.count(lid) == 2
    assert run.get(f"/app/l/{key}/get", {"Range": "bytes=7-"})[0] == 206 and run.count(lid) == 2     # 이어 받기는 새 받기가 아니다


def test_link_always_gives_the_current_version(run):
    put(6)
    _lid, key = run.link()
    new = put(7)
    assert run.get(f"/app/l/{key}/get")[2] == new
    appfile.back()
    assert run.get(f"/app/l/{key}/get")[1]["Content-Disposition"].endswith('-6.apk"')


def test_live_link_without_an_app(run):
    lid, key = run.link()
    code, _h, body = run.get(f"/app/l/{key}/get")
    assert code == 404 and "지금은 받을 앱이 없다" in body.decode() and run.count(lid) == 0


def test_dead_links_all_look_the_same(run):
    put(6)
    off, late = run.link(), run.link()
    _lid, gone = run.link(run.bob)
    live = run.link()[1]
    applink_srv.off(run.conn, run.alice, off[0])
    with db.tx(run.conn):
        run.conn.execute("UPDATE app_link SET expires='2026-01-01T00:00:00' WHERE id=?", (late[0],))
    people_srv.set_disabled(run.conn, run.bob, True)
    for tail in ("", "/get"):
        seen = {(c, h["Content-Type"], b) for c, h, b in (
            run.get(f"/app/l/{k}{tail}") for k in (off[1], late[1], gone, "wdl_" + "x" * 32, "nope", "%EA%B0%80"))}
        assert len(seen) == 1 and next(iter(seen))[0] == 404
    for path in ("/app/l/", f"/app/l/{live}/", f"/app/l/{live}/get/", f"/app/l/{live}/x", f"/app/l/{live}//get", f"/app/l/{live}/get/x"):
        assert run.get(path)[0] == 404, path


def test_a_link_opens_nothing_but_the_app(run):
    put(6)
    _lid, key = run.link()
    for path in ("/token", "/app/get"):
        assert run.get(path, {"Cookie": f"{webauth.COOKIE}={key}", "Authorization": f"Bearer {key}"})[0] == 302
    assert run.get("/api/v1/me", {"Authorization": f"Bearer {key}"})[0] == 401


def test_db_trouble_before_the_file_is_an_answer(run, monkeypatch):
    put(6)
    _lid, key = run.link()

    def busy(*_a):
        raise db.DbBusy("locked")

    monkeypatch.setattr(applink_srv, "lookup", busy)
    for path in (f"/app/l/{key}", f"/app/l/{key}/get"):
        code, h, _b = run.get(path)
        assert (code, h["Retry-After"]) == (503, "5")


# ── 흘려보내는 동안 ───────────────────────────────────────────────────

class Gated:
    """둘째 조각 앞에서 멈추는 파일 — 받는 중인 순간을 붙든다."""

    def __init__(self, f, reached, go):
        self.f, self.reached, self.go, self.n = f, reached, go, 0

    def read(self, n):
        self.n += 1
        if self.n == 2:
            self.reached.set()
            assert self.go.wait(20)
        return self.f.read(n)

    def seek(self, *a):
        return self.f.seek(*a)

    def close(self):
        self.f.close()


@pytest.fixture
def gated(monkeypatch):
    reached, go, real = threading.Event(), threading.Event(), appget._open

    def wrapped(info):
        f, info = real(info)
        return (Gated(f, reached, go) if f else f), info

    monkeypatch.setattr(appget, "_open", wrapped)
    yield reached, go
    go.set()


def test_new_versions_in_the_middle_do_not_mix_and_no_db_is_open(run, monkeypatch, gated):
    reached, go = gated
    live, real = [], db.connect

    def connect(*a, **kw):
        c = real(*a, **kw)
        live.append(c)
        return c

    def is_open(c):
        try:
            c.total_changes
        except Exception:  # noqa: BLE001 — 닫힌 연결
            return False
        return True

    monkeypatch.setattr(db, "connect", connect)
    old = put(6)
    for path, headers in ((f"/app/l/{run.link()[1]}/get", {}), ("/app/get", run.cookie())):
        old = put(appfile.current()["code"] + 1)
        reached.clear()
        go.clear()
        live.clear()
        got = []
        t = threading.Thread(target=lambda: got.append(run.get(path, headers)))
        t.start()
        assert reached.wait(20)
        assert live and not any(is_open(c) for c in live)    # 문은 DB 로 쟀고, 보내는 동안 열린 연결은 없다
        code = appfile.current()["code"]
        put(code + 1)
        put(code + 2)                                       # 받던 판의 파일은 이미 지워졌다
        assert not os.path.exists(appfile.path_for(code))
        go.set()
        t.join(20)
        assert got[0][0] == 200 and got[0][2] == old


def test_hang_up_in_the_middle_is_quiet(run, capsys, gated):
    reached, go = gated
    put(6, 40 * appfile.PIECE)
    _lid, key = run.link()
    s = socket.create_connection(("127.0.0.1", run.port), timeout=20)
    s.sendall(f"GET /app/l/{key}/get HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    assert reached.wait(20)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))      # 닫을 때 RST — 끊긴 폰
    s.close()
    go.set()
    text = []

    def logged():
        cap = capsys.readouterr()
        text.append(cap.out + cap.err)
        return "/app/l/~ -> raw" in "".join(text)

    assert wait_for(logged)
    time.sleep(0.05)
    logged()
    assert "Traceback" not in "".join(text) and "Exception" not in "".join(text) and key not in "".join(text)
    assert run.get("/api/app/latest", APP)[0] == 200


def test_file_replaced_twice_before_opening(run, monkeypatch):
    """판을 읽고 파일을 열기 사이에 새 판이 두 번 올라왔다 — 지금 판을 준다."""
    put(6)
    stale = appfile.current()
    put(7)
    new = put(8)
    real = appfile.current
    answers = iter([stale])
    monkeypatch.setattr(appfile, "current", lambda: next(answers, None) or real())
    code, h, body = run.get("/app/get", run.cookie())
    assert (code, body) == (200, new) and h["Content-Disposition"].endswith('-8.apk"')


# ── 로그 ──────────────────────────────────────────────────────────────

K = "wdl_" + "aB3-_" * 6 + "xy"


@pytest.mark.parametrize("path,base,shown", [
    (f"/app/l/{K}", "", "/app/l/~"),
    (f"/app/l/{K}/get", "", "/app/l/~"),
    (f"/watchdog/app/l/{K}/get", "/watchdog", "/watchdog/app/l/~"),
    (f"//app/l/{K}", "", "//app/l/~"),
    (f"/watchdog//app/l/{K}", "/watchdog", "/watchdog//app/l/~"),
    (f"/app/l/wdl%5F{K[4:]}", "", "/app/l/~"),
    (f"app/l/{K}", "", "/app/l/~"),
    (f"app/l/{K}/get", "", "/app/l/~"),
    (f"/APP/l/{K}/get", "", "/APP/l/~/get"),
    (f"/app//l/{K}", "", "/app//l/~"),
    (f"/%61pp/l/wdl%5f{K[4:]}", "", "/%61pp/l/~"),
    ("/app/get", "", "/app/get"),
    ("/api/app/latest", "", "/api/app/latest"),
])
def test_log_path_hides_the_link_key(path, base, shown):
    assert app.log_path(path, base) == shown


def test_server_log_never_has_the_key(run, capsys, monkeypatch):
    put(6, 4000)
    _lid, key = run.link()
    for path in (f"/app/l/{key}", f"/app/l/{key}/get", f"/app/l/{key}/x", f"//app/l/{key}", f"/APP/l/{key}"):
        run.get(path)

    def boom(*_a):
        raise RuntimeError("뜻밖")

    monkeypatch.setattr(applink_srv, "lookup", boom)
    assert run.get(f"/app/l/{key}/get")[0] == 500
    text = []
    assert wait_for(lambda: text.append("".join(capsys.readouterr())) or "".join(text).count("-> ") >= 6)
    assert "internal GET /app/l/~" in "".join(text)
    assert key not in "".join(text) and key[4:] not in "".join(text)
