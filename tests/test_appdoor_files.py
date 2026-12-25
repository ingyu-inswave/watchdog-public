"""앱 문의 폰 파일 끝 셋 `files/beat`·`files/list`·`files/done`(이슈 #20704 판 1 Task 2) — 사외 길 거절, 크기 상한, 받을 폴더 설정, 로그."""
import hashlib
import json
import socket

import pytest

import appdoor
import applink
import console
import defaults
import phonefiles
import plugin_registry
import teamapi
import tlsserve
import tooltoken
import tracker
from helpers import LiveConsole

TOKEN_HEADER = "X-WD-App-Token"
EPOCH, FID = "e1" * 8, "f1" * 8
SHA = "b" * 64
MS = 1_700_000_000_000
TABLES = ("phone_watch", "phone_folder", "phone_file", "phone_ask")
ENDS = ("files/beat", "files/list", "files/done")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    applink._CODES.clear()
    monkeypatch.setattr(applink.notify, "enabled_sinks", lambda env=None: [])
    monkeypatch.setattr(teamapi, "url", lambda: "")
    yield
    applink._CODES.clear()


@pytest.fixture
def tok(conn):
    tooltoken.add(conn, "mover", "read", "delete")      # 켜진 `delete` 도구의 부탁만 폰에 간다
    return applink.link(conn, applink.new_code(), "폰")["token"]


@pytest.fixture
def live():
    with LiveConsole() as c:
        yield c


def _relay(monkeypatch):
    monkeypatch.setattr(tlsserve, "relay_prefix", lambda h: "/c/alice")
    monkeypatch.setattr(tlsserve, "relay_origin", lambda h: "https://team.example")


def _call(conn, end, data, token):
    body = json.dumps(data).encode("utf-8")
    return appdoor.handle(conn, f"/api/app/{end}", {TOKEN_HEADER: token} if token else {}, body)


def _post(c, end, token, data):
    body = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
    code, _, text = c.request("POST", f"/api/app/{end}", {TOKEN_HEADER: token, "Content-Type": "application/json"}, body)
    return code, json.loads(text)


def _fp(files):
    return hashlib.sha256(repr(files).encode("utf-8")).hexdigest()


def _rows(*names):
    return [[n, 10, MS] for n in names]


def _beat(files, path="DCIM/Camera", epoch=EPOCH, fid=FID):
    return {"epoch": epoch, "folders": [{"id": fid, "path": path, "types": ["mp4"], "keep": True, "state": "ok",
                                         "n": len(files), "fp": _fp(files)}]}


def _list(files, epoch=EPOCH, fid=FID):
    return {"epoch": epoch, "folder": fid, "fp": _fp(files), "part": 0, "last": True, "files": files}


def _count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _ask(conn, name="a.mp4", folder="DCIM/Camera"):
    return phonefiles.ask(conn, "mover", {"key": "k1", "folder": folder, "name": name, "size": 10, "sha256": SHA})[0]


# ── 왕복 ─────────────────────────────────────────────────────────────────────────────────────

def test_beat_list_done_round_trip(tok, conn):
    files = _rows("a.mp4", "b.mp4")
    code, obj = _call(conn, "files/beat", _beat(files), tok)
    assert (code, obj) == (200, {"want": [FID], "refused": [], "asks": [], "more": False})
    assert _call(conn, "files/list", _list(files), tok) == (200, {})
    assert [f["name"] for f in phonefiles.listing(conn)[0]["folders"][0]["files"]] == ["a.mp4", "b.mp4"]
    ask = _ask(conn)
    code, obj = _call(conn, "files/beat", _beat(files), tok)
    assert (code, [a["id"] for a in obj["asks"]]) == (200, [ask["rid"]])
    item = {"id": ask["rid"], "result": "deleted", "at": "2026-12-20T10:00:00+00:00"}
    assert _call(conn, "files/done", {"items": [item]}, tok) == (200, {"got": 1})


def test_files_need_app_token(conn):
    for end in ENDS:
        for token in ("", "wdp_nope"):
            code, obj = _call(conn, end, {}, token)
            assert (code, obj["error"]) == (401, "token"), end


def test_bad_input_is_400(tok, conn):
    code, obj = _call(conn, "files/beat", {"epoch": "x"}, tok)
    assert (code, obj["error"]) == (400, "input")
    assert _call(conn, "files/list", {}, tok)[0] == 400
    assert _call(conn, "files/done", {"items": 1}, tok)[0] == 400


def test_stale_is_409(tok, conn):
    code, obj = _call(conn, "files/list", _list(_rows("a.mp4")), tok)
    assert (code, obj) == (409, {"error": "stale", "message": "목록이 그새 바뀌었다"})


def test_unlink_clears_files(tok, conn):
    files = _rows("a.mp4")
    _call(conn, "files/beat", _beat(files), tok)
    _call(conn, "files/list", _list(files), tok)
    _ask(conn)
    assert appdoor.handle(conn, "/api/app/unlink", {TOKEN_HEADER: tok}, b"") == (200, {})
    assert [_count(conn, t) for t in TABLES[:3]] == [0, 0, 0]
    assert phonefiles.find(conn, "mover", "k1")["why"] == "unlinked"


# ── 받을 폴더 ─────────────────────────────────────────────────────────────────────────────────

def test_scope_test_refuses(tok, conn):
    defaults.put(conn, "app.files_scope", "test")
    code, obj = _call(conn, "files/beat", _beat(_rows("a.mp4")), tok)
    assert (code, obj["refused"], obj["want"]) == (200, [FID], [])
    assert _count(conn, "phone_folder") == 0 and _count(conn, "phone_file") == 0
    code, obj = _call(conn, "files/beat", _beat(_rows("a.mp4"), path="Download/watchdog-test"), tok)
    assert (code, obj["refused"], obj["want"]) == (200, [], [FID])


def test_scope_switch_refuses_late_part(tok, conn):
    old, new = _rows("a.mp4"), _rows("a.mp4", "late.mp4")
    _call(conn, "files/beat", _beat(old), tok)
    assert _call(conn, "files/list", _list(old), tok) == (200, {})
    _call(conn, "files/beat", _beat(new), tok)                       # 새 목록을 달라고 한 뒤에 설정이 바뀐다
    defaults.put(conn, "app.files_scope", "test")
    before = [tuple(r) for r in conn.execute("SELECT * FROM phone_file ORDER BY rowid")]
    for late in (new, old):
        code, obj = _call(conn, "files/list", _list(late), tok)
        assert (code, obj["error"]) == (409, "stale")
    assert [tuple(r) for r in conn.execute("SELECT * FROM phone_file ORDER BY rowid")] == before
    assert _call(conn, "files/beat", _beat(new), tok)[1]["refused"] == [FID]
    assert _count(conn, "phone_folder") == 0 and _count(conn, "phone_file") == 0


def test_scope_test_takes_part_of_test_folder(tok, conn):
    defaults.put(conn, "app.files_scope", "test")
    files = _rows("a.mp4")
    _call(conn, "files/beat", _beat(files, path="Download/watchdog-test"), tok)
    assert _call(conn, "files/list", _list(files), tok) == (200, {})
    assert _count(conn, "phone_file") == 1


def test_scope_ignores_team_value(conn):
    for mode in ("default", "lock"):
        tracker.setting_set(conn, defaults.TEAM_PREFIX + "app.files_scope",
                            json.dumps({"value": "all", "mode": mode, "by": "x", "at": "", "seq": 1}))
        defaults.put(conn, "app.files_scope", "test")                # 잠금이어도 `Locked` 가 아니다
        got = defaults.resolve(conn, "app.files_scope")
        assert (got.value, got.src, got.team) == ("test", "own", None), mode
        assert defaults.get(conn, "app.files_scope") == "test"


def test_scope_factory_takes_every_folder(tok, conn):
    assert defaults.get(conn, "app.files_scope") == "all"
    assert _call(conn, "files/beat", _beat(_rows("a.mp4")), tok)[1]["refused"] == []


# ── 사외 길(중계) ─────────────────────────────────────────────────────────────────────────────

def test_files_refused_over_relay(live, tok, conn, monkeypatch):
    _relay(monkeypatch)
    files = _rows("a.mp4")
    for end, data in (("files/beat", _beat(files)), ("files/list", _list(files)), ("files/done", {"items": []})):
        code, obj = _post(live, end, tok, data)
        assert (code, obj) == (403, {"error": "relay", "message": "파일 목록은 관제소에 직접 닿을 때만 받는다"}), end
        code, obj = _post(live, end, "wdp_nope", data)                  # 토큰보다 먼저 가른다
        assert (code, obj["error"]) == (403, "relay"), end
    assert [_count(conn, t) for t in TABLES] == [0, 0, 0, 0]


def test_relay_refused_before_body_is_read(live, tok, monkeypatch):
    _relay(monkeypatch)
    port = live.srv.server_address[1]
    for end in ENDS:
        s = socket.create_connection(("127.0.0.1", port), timeout=10)
        try:
            s.sendall(f"POST /api/app/{end} HTTP/1.1\r\nHost: 127.0.0.1\r\n{TOKEN_HEADER}: {tok}\r\n"
                      "Content-Type: application/json\r\nContent-Length: 1000\r\n\r\n".encode())
            got = b""
            while b'"relay"' not in got:
                chunk = s.recv(4096)
                assert chunk, got
                got += chunk
        finally:
            s.close()
        assert got.split(b"\r\n")[0].split()[1] == b"403", end


def test_rec_still_works_over_relay(live, tok, monkeypatch):
    class Rec:
        def call(self, end, data, query, phone_id):
            return 200, {}

    monkeypatch.setitem(plugin_registry.PROVIDERS, "app_rec", Rec())
    _relay(monkeypatch)
    assert _post(live, "rec/state", tok, {}) == (200, {})
    assert _post(live, "seen", tok, {"items": []}) == (200, {})


# ── 크기 상한 ────────────────────────────────────────────────────────────────────────────────

def test_list_takes_500_long_names(live, tok):
    files = _rows(*(f"{'가' * 33}{i:03d}.mp4" for i in range(500)))
    assert len(files[0][0]) == 40
    body = json.dumps(_list(files)).encode("utf-8")
    assert 100 * 1024 < len(body) < appdoor.FILES_MAX_BODY
    assert _post(live, "files/beat", tok, _beat(files))[0] == 200
    assert _post(live, "files/list", tok, body) == (200, {})


def test_list_over_256k_is_413(live, tok):
    assert appdoor.FILES_MAX_BODY == 256 * 1024
    for end in ("files/list", "files/done"):
        code, _, body = live.request("POST", f"/api/app/{end}", {TOKEN_HEADER: tok, "Content-Type": "application/json",
                                                                  "Content-Length": str(appdoor.FILES_MAX_BODY + 1)})
        assert (code, json.loads(body)["error"]) == (413, "big"), end


def test_files_routes(monkeypatch):
    for end in ("files/list", "files/done"):
        r = console.POST_ROUTES.resolve("POST", f"/api/app/{end}")
        assert (r.kind, r.auth, r.body, r.handler) == ("exact", "tool", "json", "_app_door_post"), end
        assert r.limit() == appdoor.FILES_MAX_BODY
    r = console.POST_ROUTES.resolve("POST", "/api/app/files/beat")
    assert (r.kind, r.auth, r.body, r.handler) == ("exact", "tool", "json", "_app_door_post")
    assert r.limit() == appdoor.FILES_BEAT_MAX_BODY == 64 * 1024


def test_beat_takes_ten_long_korean_paths(live, tok, conn):
    folders = [{"id": f"{i:016x}", "path": "가" * 999 + str(i), "types": ["mp4"], "keep": True, "state": "ok", "n": 0, "fp": _fp([])}
               for i in range(10)]
    body = json.dumps({"epoch": EPOCH, "folders": folders}).encode("utf-8")
    assert appdoor.MAX_BODY < len(body) < appdoor.FILES_BEAT_MAX_BODY
    assert _post(live, "files/beat", tok, body)[0] == 200
    assert _count(conn, "phone_folder") == 10
    code, _, text = live.request("POST", "/api/app/files/beat", {TOKEN_HEADER: tok, "Content-Type": "application/json",
                                                                 "Content-Length": str(appdoor.FILES_BEAT_MAX_BODY + 1)})
    assert (code, json.loads(text)["error"]) == (413, "big")


# ── 로그 ─────────────────────────────────────────────────────────────────────────────────────

def test_log_has_no_names(live, tok, conn, capfd, monkeypatch):
    folder, name, place = "Private/비밀폴더", "비밀파일.mp4", "비밀자리/사본"
    files = _rows(name)
    seen = [folder, "비밀폴더", name, "비밀파일", place, SHA]
    assert _post(live, "files/beat", tok, _beat(files, path=folder))[0] == 200
    assert _post(live, "files/list", tok, _list(files))[0] == 200
    ask = phonefiles.ask(conn, "mover", {"key": "k1", "folder": folder, "name": name, "size": 10, "sha256": SHA, "place": place})[0]
    assert _post(live, "files/done", tok, {"items": [{"id": ask["rid"], "result": "gone", "at": "2026-12-20T10:00:00+00:00"}]})[0] == 200
    answers = [_post(live, "files/beat", tok, {"epoch": name, "folders": []}),
               _post(live, "files/list", tok, _list(_rows(name + "x"))),
               _post(live, "files/beat", tok, f'{{"{name}'.encode())]
    assert [a[0] for a in answers] == [400, 409, 400]

    def boom(exc):
        def raise_it(*a, **k):
            raise exc
        return raise_it

    for end, fn, exc in (("files/beat", "beat", RuntimeError(f"{folder} {name}")),
                         ("files/list", "put_part", tracker.sqlite3.OperationalError(f"no such column: {name}")),
                         ("files/done", "done", UnicodeEncodeError("utf-8", name, 0, 1, place))):
        monkeypatch.setattr(phonefiles, fn, boom(exc))
        code, obj = _post(live, end, tok, {})
        assert (code, obj["error"]) == (500, "fail"), end
        answers.append((code, obj))
    log = open(console.OPS_LOG, encoding="utf-8").read()
    cap = capfd.readouterr()
    text = json.dumps(answers, ensure_ascii=False)
    for s in seen:
        assert all(s not in where for where in (log, cap.out, cap.err, text)), s
    for end, kind in zip(ENDS, ("RuntimeError", "OperationalError", "UnicodeEncodeError")):
        assert f"[appdoor] 500 {end} {kind}" in cap.err
    assert "/api/app/files/list" in log
