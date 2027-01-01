"""앱 문 `/api/app/`(이슈 #20594 판 1 Task 3) — `appdoor.handle` 을 소켓 없이 바로 부르고, 코드 끝점과 배선은 진짜 콘솔로 잰다."""
import datetime as dt
import errno
import json
import re
import socket
import struct
import time

import pytest

import appdoor
import applink
import config
import console
import fcm
import menucount
import phoneanswer
import plugin_registry
import teamapi
import tlsserve
import tracker
from helpers import LiveConsole
from test_pushrules import _decision, _issue

TOKEN_HEADER = "X-WD-App-Token"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    applink._CODES.clear()
    monkeypatch.setattr(applink.notify, "enabled_sinks", lambda env=None: [])
    monkeypatch.setattr(teamapi, "url", lambda: "")
    monkeypatch.delitem(plugin_registry.PROVIDERS, "app_photo", raising=False)     # 상태 보고의 `photo` 칸
    yield
    applink._CODES.clear()


class _Sender:
    def __init__(self, ready):
        self._ready = ready

    def ready(self):
        return self._ready


def _call(conn, path, data=None, token=None, body=None):
    if body is None:
        body = b"" if data is None else json.dumps(data).encode("utf-8")
    return appdoor.handle(conn, path, {TOKEN_HEADER: token} if token else {}, body)


def _answer(got):
    """등록 답에서 결정 수 두 칸(결정 없는 DB)과 사진 칸(제공자 없음)을 확인하고 뗀다."""
    code, obj = got
    assert obj.pop("dec") == 0 and obj.pop("dec_at") > 0 and obj.pop("photo") is False
    return code, obj


def _link(conn, label="폰"):
    code = applink.new_code()
    return _call(conn, "/api/app/link", {"code": code, "label": label})


@pytest.fixture
def tok(conn):
    code, obj = _link(conn)
    assert code == 201
    return obj["token"]


# ── link ─────────────────────────────────────────────────────────────────────────────────────

def test_link_201(conn):
    code, obj = _link(conn)
    assert code == 201
    assert set(obj) == {"v", "token", "key", "console_id", "name", "webpush", "own"}


def test_door_errors_look_alike(conn):
    ok = applink.new_code()
    assert _call(conn, "/api/app/link", {"code": ok, "label": "a"})[0] == 201
    used = _call(conn, "/api/app/link", {"code": ok, "label": "a"})                    # 쓴 코드
    wrong = _call(conn, "/api/app/link", {"code": "AAAAAAAA", "label": "a"})            # 틀린 코드
    old = applink.new_code(now=1.0)                                                      # 지난 코드(옛 시각에 만들었다)
    expired = _call(conn, "/api/app/link", {"code": old, "label": "a"})
    assert used[0] == wrong[0] == expired[0] == 403
    assert used == wrong == expired
    assert used[1]["error"] == "code" and used[1]["message"]


def test_link_input_errors(conn):
    assert _call(conn, "/api/app/link", body="{깨짐".encode())[0:2] == (400, {"error": "input", "message": "요청 본문이 JSON 이 아니다"})
    assert _call(conn, "/api/app/link", body=b"[]")[1]["error"] == "input"
    assert _call(conn, "/api/app/link", body=b"")[1]["error"] == "input"
    assert _call(conn, "/api/app/link", {"code": 5, "label": "a"})[1]["error"] == "input"
    assert _call(conn, "/api/app/link", {"code": "ABCDEFGH", "label": 5})[1]["error"] == "input"
    assert _call(conn, "/api/app/link", {"label": "a"})[1]["error"] == "input"


def test_link_label_optional(conn):
    code = applink.new_code()
    assert _call(conn, "/api/app/link", {"code": code})[0] == 201


def test_unknown_end_is_404_path(conn):
    for p in ("/api/app/nope", "/api/app/", "/api/app", "/api/app/link/x", "/api/other/link", "/api/app/code"):
        code, obj = _call(conn, p, {})
        assert (code, obj["error"]) == (404, "path"), p
    assert _call(conn, "/api/app/nope", {}, token="wdp_x")[0] == 404                    # 토큰이 있어도, 없어도 길이 먼저


def test_query_string_is_ignored(conn, tok):
    assert _call(conn, "/api/app/unlink?x=1", token=tok)[0] == 200


def test_door_over_relay(conn, monkeypatch):
    monkeypatch.setattr(config, "request_is_relay", lambda: True)                       # 도구 문과 다르다 — 사외 길에서도 된다
    code, obj = _link(conn)
    assert code == 201
    assert _call(conn, "/api/app/seen", {"items": []}, token=obj["token"])[0] == 200


# ── 토큰 끝점 ────────────────────────────────────────────────────────────────────────────────

def test_token_endpoints_need_token(conn, tok):
    for p in ("push", "seen", "unlink"):
        code, obj = _call(conn, f"/api/app/{p}", {"server": "https://t.example", "permit": "wdn_a", "items": []})
        assert (code, obj["error"]) == (401, "token"), p
        assert _call(conn, f"/api/app/{p}", {}, token="wdp_wrong")[0] == 401
        assert _call(conn, f"/api/app/{p}", {}, token="wdt_" + tok[4:])[0] == 401
    assert _call(conn, "/api/app/unlink", token=tok)[0] == 200
    assert _call(conn, "/api/app/unlink", token=tok)[0] == 401                          # 끊은 토큰


def test_token_header_case_insensitive(conn, tok):
    body = json.dumps({"items": []}).encode()
    assert appdoor.handle(conn, "/api/app/seen", {"x-wd-app-token": tok}, body)[0] == 200


def test_push_server_rule(conn, tok, monkeypatch):
    def push(server, permit="wdn_abc123"):
        return _call(conn, "/api/app/push", {"server": server, "permit": permit}, token=tok)
    assert push("https://team.example.org")[0] == 200
    assert push("https://team.example.org/base/")[0] == 200
    assert push("http://127.0.0.1:8099")[0] == 200
    assert push("http://localhost:8099")[0] == 200
    assert push("http://[::1]:8099")[0] == 200
    for bad in ("http://team.example.org", "http://10." + "0.0.5:8099", "ftp://x.example", "team.example.org", "",
                "https://", "https://" + "user:pw" + "@team.example.org", "https://user" + "@team.example.org",
                "http://127.0.0.1@evil.example", "https://team.example.org?x=1", "https://team.example.org#f",
                "https://a b.example", "javascript:alert(1)"):
        code, obj = push(bad)
        assert (code, obj["error"]) == (400, "server"), bad
    monkeypatch.setattr(teamapi, "url", lambda: "http://team.lan:8099")                  # 팀 서버 주소와 같으면 http 도 된다
    assert push("http://team.lan:8099")[0] == 200
    assert push("http://team.lan:8099/")[0] == 200
    assert push("http://team.lan:9999")[0] == 400
    assert push("http://other.lan:8099")[0] == 400


def test_push_input_errors(conn, tok):
    assert _call(conn, "/api/app/push", {"server": "https://t.example"}, token=tok)[1]["error"] == "input"
    assert _call(conn, "/api/app/push", {"server": "https://t.example", "permit": ""}, token=tok)[1]["error"] == "input"
    assert _call(conn, "/api/app/push", {"server": "https://t.example", "permit": "wdn_a b"}, token=tok)[1]["error"] == "input"
    assert _call(conn, "/api/app/push", {"server": "https://t.example", "permit": "x" * 300}, token=tok)[1]["error"] == "input"
    assert _call(conn, "/api/app/push", {"server": 5, "permit": "wdn_a"}, token=tok)[1]["error"] == "input"
    assert _call(conn, "/api/app/push", body=b"nope", token=tok)[1]["error"] == "input"


def test_push_tells_a_dead_addr_only_to_an_app_that_renews(conn, tok):
    push = lambda **kw: _call(conn, "/api/app/push", {"addr": "fcm-1", **kw}, token=tok)      # noqa: E731
    answer = lambda **kw: _answer(push(**kw))      # noqa: E731
    assert answer(renew=True) == (200, {"own": False})
    conn.execute("UPDATE app_phone SET addr=?, push_err='gone'", (fcm.dead_mark("fcm-1"),))
    conn.commit()
    assert answer(renew=True) == (200, {"own": False, "gone": True})
    assert answer(renew=True, addr="fcm-2") == (200, {"own": False})
    conn.execute("UPDATE app_phone SET addr=?, push_err='gone'", (fcm.dead_mark("fcm-1"),))
    conn.commit()
    assert answer() == (200, {"own": False})                                                # 옛 앱 — 답도 뒤도 전과 같다
    assert push(renew=1)[1]["error"] == "input"


def test_push_sets_row_and_switch(conn, tok):
    assert tracker.setting_get(conn, "app.push") == ""
    assert _answer(_call(conn, "/api/app/push", {"server": "https://t.example/", "permit": "wdn_abc"}, token=tok)) == (200, {"own": False})
    r = conn.execute("SELECT server, permit, push_err FROM app_phone").fetchone()
    assert (r["server"], r["permit"], r["push_err"]) == ("https://t.example", "wdn_abc", "")   # 끝 `/` 는 뗀다
    assert tracker.setting_get(conn, "app.push") == "1"
    assert _call(conn, "/api/app/unlink", token=tok) == (200, {})
    assert tracker.setting_get(conn, "app.push") == ""
    assert conn.execute("SELECT permit, seal_key FROM app_phone").fetchone()[:] == ("", "")


def test_seen_validates(conn, tok):
    now = dt.datetime.now().isoformat(timespec="seconds")
    items = [{"tag": "n5", "how": "click", "at": now}, {"tag": "bogus", "how": "click", "at": now}]
    assert _call(conn, "/api/app/seen", {"items": items}, token=tok) == (200, {})
    assert [r["tag"] for r in conn.execute("SELECT tag FROM app_seen")] == ["n5"]
    big = [{"tag": "n1", "how": "click", "at": now}] * 100
    assert _call(conn, "/api/app/seen", {"items": big}, token=tok)[0] == 200
    code, obj = _call(conn, "/api/app/seen", {"items": big + big[:1]}, token=tok)       # 101개
    assert (code, obj["error"]) == (400, "input")
    assert _call(conn, "/api/app/seen", {"items": "n5"}, token=tok)[1]["error"] == "input"
    assert _call(conn, "/api/app/seen", {}, token=tok)[1]["error"] == "input"


# ── 콘솔 배선 ────────────────────────────────────────────────────────────────────────────────

def test_code_needs_page_token(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "page-tok")
    with LiveConsole() as c:
        code, _, body = c.request("POST", "/api/app/code")
        assert code == 403
        code, _, _ = c.request("POST", "/api/app/code", {"X-Watchdog-Token": "wrong-tok"})
        assert code == 403
        code, hdr, body = c.request("POST", "/api/app/code", {"X-Watchdog-Token": "page-tok"})
        assert code == 200 and hdr["content-type"].startswith("application/json")
        obj = json.loads(body)
        assert obj["ttl"] == 60 and len(obj["code"]) == 8
        code, _, body = c.request("POST", "/api/app/link", {"Content-Type": "application/json"},
                                  json.dumps({"code": obj["code"], "label": "시험 폰"}).encode())
        assert code == 201
        link = json.loads(body)
        assert link["token"].startswith("wdp_")
        code, _, body = c.request("POST", "/api/app/link", {"Content-Type": "application/json"},
                                  json.dumps({"code": obj["code"], "label": "시험 폰"}).encode())   # 같은 코드를 또
        assert code == 403 and json.loads(body)["error"] == "code"
        code, _, body = c.request("POST", "/api/app/seen", {TOKEN_HEADER: link["token"], "Content-Type": "application/json"},
                                  b'{"items": []}')
        assert code == 200
        code, _, body = c.request("POST", "/api/app/seen", {"Content-Type": "application/json"}, b'{"items": []}')
        assert code == 401 and json.loads(body)["error"] == "token"


def test_door_body_limit_is_16k(monkeypatch):
    with LiveConsole() as c:
        code, _, body = c.request("POST", "/api/app/link",
                                  {"Content-Type": "application/json", "Content-Length": str(appdoor.MAX_BODY + 1)})
        assert code == 413


def test_routes_are_core_with_expected_auth():
    import console
    r = console.POST_ROUTES.resolve("POST", "/api/app/code")
    assert (r.kind, r.auth) == ("exact", "header")
    r = console.POST_ROUTES.resolve("POST", "/api/app/link")
    assert (r.kind, r.auth, r.pattern) == ("prefix", "tool", appdoor.PREFIX)
    assert r.limit() == appdoor.MAX_BODY


# ── 리뷰 1회차 ───────────────────────────────────────────────────────────────────────────────

class _NoDb:
    def __getattr__(self, name):
        raise AssertionError("DB 를 만졌다")


def test_precheck_rejects_before_db():
    assert appdoor.precheck("/api/app/nope", {})[0] == 404
    assert appdoor.precheck("/api/app/push", {})[0] == 401
    assert appdoor.precheck("/api/app/push", {TOKEN_HEADER: "wdt_x"})[0] == 401
    assert appdoor.precheck("/api/app/seen", {TOKEN_HEADER: "wdp_\ud800"})[0] == 401
    assert appdoor.precheck("/api/app/link", {}) is None
    assert appdoor.precheck("/api/app/push", {TOKEN_HEADER: "wdp_abc"}) is None
    assert appdoor.handle(_NoDb(), "/api/app/push", {}, b"{}")[0] == 401


def test_console_does_not_open_db_for_bad_requests(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "page-tok")

    def boom(*a, **k):
        raise AssertionError("DB 를 열었다")
    monkeypatch.setattr(console.tracker, "connect", boom)
    with LiveConsole() as c:
        assert c.request("POST", "/api/app/nope", {"Content-Type": "application/json"}, b"{}")[0] == 404
        assert c.request("POST", "/api/app/push", {"Content-Type": "application/json"}, b"{}")[0] == 401
        assert c.request("POST", "/api/app/push", {TOKEN_HEADER: "wdt_x", "Content-Type": "application/json"}, b"{}")[0] == 401


def test_console_lock_on_connect_is_503(monkeypatch):
    import console

    def locked(*a, **k):
        raise console.tracker.sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(console.tracker, "connect", locked)
    with LiveConsole() as c:
        code, _, body = c.request("POST", "/api/app/link", {"Content-Type": "application/json"}, b'{"code": "AAAAAAAA"}')
        assert code == 503 and json.loads(body)["error"] == "busy"


def test_deeply_nested_body_is_400(conn):
    code, obj = _call(conn, "/api/app/link", body=b"[" * 200000)
    assert (code, obj["error"]) == (400, "input")


def test_server_too_long_is_400_server(conn, tok):
    ok = "https://t.example/" + "a" * (appdoor.SERVER_MAX - len("https://t.example/"))
    assert _call(conn, "/api/app/push", {"server": ok, "permit": "wdn_a"}, token=tok)[0] == 200
    code, obj = _call(conn, "/api/app/push", {"server": ok + "a", "permit": "wdn_a"}, token=tok)
    assert (code, obj["error"]) == (400, "server")


def test_surrogates_in_push_and_link_are_400_not_500(conn, tok):
    assert _call(conn, "/api/app/push", {"server": "https://t.example/\ud800", "permit": "wdn_a"}, token=tok)[1]["error"] == "server"
    assert _call(conn, "/api/app/push", {"server": "https://t.example", "permit": "wdn_\ud800"}, token=tok)[1]["error"] == "input"
    code = applink.new_code()
    assert _call(conn, "/api/app/link", {"code": code, "label": "a\ud800"})[0] == 201      # 코드를 태우지 않고 지워서 잇는다


def test_seen_overflow_item_keeps_the_rest(conn, tok):
    now = dt.datetime.now().isoformat(timespec="seconds")
    items = [{"tag": "n1", "how": "click", "at": "0001-01-01T00:00:00+23:00"}, {"tag": "n2", "how": "click", "at": now}]
    assert _call(conn, "/api/app/seen", {"items": items}, token=tok) == (200, {})
    assert [r["tag"] for r in conn.execute("SELECT tag FROM app_seen")] == ["n2"]


def test_no_secret_in_log_or_stderr(monkeypatch, capfd):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "page-tok")
    secrets_seen = []
    hdr = {"Content-Type": "application/json"}
    with LiveConsole() as c:
        _, _, body = c.request("POST", "/api/app/code", {"X-Watchdog-Token": "page-tok"})
        appcode = json.loads(body)["code"]
        _, _, body = c.request("POST", "/api/app/link", hdr, json.dumps({"code": appcode, "label": "시험 폰"}).encode())
        link = json.loads(body)
        secrets_seen += [appcode, link["token"], link["key"]]
        th = {**hdr, TOKEN_HEADER: link["token"]}
        permit = "wdn_secretpermit123"
        secrets_seen.append(permit)
        assert c.request("POST", "/api/app/push", th, json.dumps({"server": "https://t.example", "permit": permit}).encode())[0] == 200
        assert c.request("POST", "/api/app/seen", th, b'{"items": []}')[0] == 200
        assert c.request("POST", "/api/app/unlink", th)[0] == 200
        assert c.request("POST", "/api/app/seen", th, b'{"items": []}')[0] == 401
    log = open(console.OPS_LOG, encoding="utf-8").read()
    cap = capfd.readouterr()
    for s in secrets_seen:
        assert s not in log and s not in cap.out and s not in cap.err, s[:6]
    assert "/api/app/link" in log                    # 줄은 남는다(경로와 상태만)


def test_relay_keeps_app_token_header():
    import relayproto
    pairs = [["Cookie", "a=b"], ["Authorization", "Bearer x"], ["X-Watchdog-Relay-Ticket", "t"],
             ["X-WD-App-Token", "wdp_abc"], ["Content-Type", "application/json"]]
    kept = {k.lower() for k, _ in relayproto.request_headers(pairs)}
    assert "x-wd-app-token" in kept
    assert not kept & {"cookie", "authorization", "x-watchdog-relay-ticket"}


def test_busy_leaves_one_line_with_class_only(conn, tok, monkeypatch, capsys):
    """503 은 stderr 에 예외 종류만 한 줄 — 예외 글(경로·값이 비칠 수 있다)은 안 싣는다. 처리기 안에서 나든 DB 를 열다 나든 같은 자리다."""
    def locked(*a, **k):
        raise tracker.sqlite3.OperationalError("database is locked: /secret/path")

    monkeypatch.setattr(applink, "seen", locked)
    assert _call(conn, "/api/app/seen", {"items": []}, token=tok)[0] == 503
    assert appdoor.error_for(tracker.sqlite3.OperationalError("database is locked"))[0] == 503
    err = capsys.readouterr().err.splitlines()
    assert err == ["[appdoor] 503 OperationalError"] * 2
    assert appdoor.error_for(ValueError("x"))[0] == 500
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("text, code", [("database or disk is full", 507), ("disk I/O error", 500), ("no such table: x", 500)])
def test_full_disk_from_the_db_is_507_too(conn, tok, monkeypatch, capsys, text, code):
    def full(*a, **k):
        raise tracker.sqlite3.OperationalError(text)

    monkeypatch.setattr(applink, "seen", full)
    assert appdoor.error_for(tracker.sqlite3.OperationalError(text))[0] == code
    if code == 507:
        got, obj = _call(conn, "/api/app/seen", {"items": []}, token=tok)
        assert (got, obj["error"]) == (507, "disk")
        assert capsys.readouterr().err.splitlines() == ["[appdoor] 507 OperationalError"] * 2


# ── 직접 잇기 문과 폰의 길 둘(이슈 #20594 판 2 Task 2) ─────────────────────────────────────────

def _routes(conn):
    r = conn.execute("SELECT server, permit, addr, push_err FROM app_phone").fetchone()
    return r["server"], r["permit"], r["addr"], r["push_err"]


def test_push_routes(conn, tok, monkeypatch):
    """본문이 이 폰의 길 전부다 — 빠진 길은 지운다. 짝이 하나 빠지면 400. 답의 own 은 키 유무다."""
    push = lambda data: _call(conn, "/api/app/push", data, token=tok)      # noqa: E731
    assert _answer(push({"addr": "fcm-A_b:1"})) == (200, {"own": False})
    assert _routes(conn) == ("", "", "fcm-A_b:1", "")
    assert tracker.setting_get(conn, "app.push") == "1"                        # 주소만 있어도 보낼 폰이다
    monkeypatch.setattr(applink, "SENDER", _Sender(True))
    assert _answer(push({"server": "https://t.example/", "permit": "wdn_a"})) == (200, {"own": True})
    assert _routes(conn) == ("https://t.example", "wdn_a", "", "")             # 빠진 주소는 지운다
    assert push({"server": "https://t.example", "permit": "wdn_a", "addr": "fcm-x"})[0] == 200
    assert _routes(conn) == ("https://t.example", "wdn_a", "fcm-x", "")
    assert push({"addr": "fcm-y"})[0] == 200
    assert _routes(conn) == ("", "", "fcm-y", "")                              # 서버·허가증이 빠졌으니 지운다
    assert push({"server": None, "permit": None, "addr": "fcm-z"})[0] == 200   # null 은 빠진 것과 같다
    assert _routes(conn) == ("", "", "fcm-z", "")
    assert _answer(push({})) == (200, {"own": True})
    assert _routes(conn) == ("", "", "", "")
    assert tracker.setting_get(conn, "app.push") == ""


def test_push_pair_and_addr_input_errors(conn, tok):
    push = lambda data: _call(conn, "/api/app/push", data, token=tok)      # noqa: E731
    assert push({"addr": "fcm-keep"})[0] == 200
    for bad in ({"server": "https://t.example"}, {"permit": "wdn_a"}, {"permit": "wdn_a", "addr": "fcm-x"},
                {"addr": ""}, {"addr": "a b"}, {"addr": "a/b"}, {"addr": "가"}, {"addr": "x" * 513}, {"addr": 5},
                {"addr": ["fcm"]}, {"addr": "fcm\ud800"}):
        code, obj = push(bad)
        assert (code, obj["error"]) == (400, "input"), bad
    assert _routes(conn) == ("", "", "fcm-keep", "")                            # 거절된 요청은 길을 건드리지 않는다
    assert push({"addr": "x" * 512})[0] == 200
    assert push({"addr": "fcm", "server": "https://user@t.example", "permit": "wdn_a"})[1]["error"] == "server"
    assert _routes(conn)[2] == "x" * 512


def test_link_says_own(conn, monkeypatch):
    monkeypatch.setattr(applink, "SENDER", _Sender(True))
    assert _link(conn)[1]["own"] is True
    monkeypatch.setattr(applink, "SENDER", _Sender(False))
    assert _link(conn)[1]["own"] is False


class _WpKey:
    def __init__(self, public):
        self._public = public

    def public(self):
        return self._public


def test_link_and_push_answers_carry_vapid(conn, tok, monkeypatch):
    """공개 키 칸은 켰을 때만 답에 실린다(키를 못 읽으면 빈 글) — 끈 관제소의 답은 지금과 글자까지 같다."""
    def push(data):
        code, obj = _call(conn, "/api/app/push", data, token=tok)
        return code, {k: v for k, v in obj.items() if k not in ("dec", "dec_at", "photo")}
    monkeypatch.setattr(applink, "WP_SENDER", _WpKey("PUB"))
    assert push({"addr": "wp:a", "renew": True}) == (200, {"own": False}) and "vapid" not in _link(conn)[1]
    assert _routes(conn) == ("", "", "", "")
    tracker.setting_set(conn, applink.DIRECT_KEY, "1")
    assert push({"server": "https://t.example", "permit": "wdn_a"}) == (200, {"own": False, "vapid": "PUB"})
    assert _link(conn)[1]["vapid"] == "PUB"
    assert push({"addr": "wp:a", "renew": True, "server": "https://t.example", "permit": "wdn_a"}) == (200, {"own": False, "vapid": "PUB"})
    assert _routes(conn) == ("", "", "wp:a", "")
    conn.execute("UPDATE app_phone SET addr=?, push_err='gone' WHERE addr='wp:a'", (applink.wppush.dead_mark("wp:a"),))
    conn.commit()
    assert push({"addr": "wp:a", "renew": True}) == (200, {"own": False, "vapid": "PUB", "gone": True})
    for data in ({"server": "https://t.example", "permit": "wdn_a", "renew": True}, {"server": "https://t.example", "permit": "wdn_a"}, {"addr": "fcm"}):
        assert push(data) == (200, {"own": False, "vapid": "PUB", "moved": True})      # 알린 것은 버렸다 — 앱이 켜졌다고 말하지 않게
    tracker.setting_set(conn, applink.FALLBACK_KEY, "1")
    assert push({"server": "https://t.example", "permit": "wdn_a"}) == (200, {"own": False, "vapid": "PUB"})      # 허가증 길로 온다
    tracker.setting_set(conn, applink.FALLBACK_KEY, "")
    monkeypatch.setattr(applink, "WP_SENDER", _WpKey(""))
    for data in ({"addr": "wp:b"}, {"server": "https://t.example", "permit": "wdn_a", "renew": True}):      # 켰는데 키를 못 읽는다 — 끈 것과 갈리고, 새 주소를 받으라고 안 한다
        assert push(data) == (200, {"own": False, "vapid": "", **({} if "addr" in data else {"moved": True})})
    assert _link(conn)[1]["vapid"] == ""
    assert push({"addr": "wp:b", "vapid": 3})[0] == push({"addr": "wp:b", "vapid": ""})[0] == 400


def test_link_reads_the_public_key_before_the_phone_is_made(conn, monkeypatch):
    """공개 키를 읽다 지면 폰이 안 생기고 코드도 산다 — 토큰을 못 받은 폰이 남지 않게."""
    def boom(_conn):
        raise tracker.sqlite3.OperationalError("database is locked")
    tracker.setting_set(conn, applink.DIRECT_KEY, "1")
    monkeypatch.setattr(applink, "vapid", boom)
    code = applink.new_code()
    assert _call(conn, "/api/app/link", {"code": code})[0] == 503
    assert conn.execute("SELECT COUNT(*) FROM app_phone").fetchone()[0] == 0 and code in applink._CODES


def test_off_clears_addr_through_unlink(conn, tok):
    assert _call(conn, "/api/app/push", {"addr": "fcm-secret"}, token=tok)[0] == 200
    assert _call(conn, "/api/app/unlink", token=tok) == (200, {})
    assert conn.execute("SELECT addr FROM app_phone").fetchone()["addr"] == ""
    assert tracker.setting_get(conn, "app.push") == ""


# ── POST /api/app/qr ────────────────────────────────────────────────────────────────────────

URL = "https://console.example:8097"


def _tls(tls_pki, monkeypatch):
    import tlsserve
    monkeypatch.setattr(config, "TLS_CERT", tls_pki["cert"])
    tlsserve.make_context(tls_pki["cert"], tls_pki["key"])


def _post_qr(c, token="page-tok"):
    hdr = {"X-Watchdog-Token": token} if token else {}
    code, h, body = c.request("POST", "/api/app/qr", hdr)
    return code, h, json.loads(body) if body else {}


def test_qr_text(tls_pki, monkeypatch, conn):
    import console
    import qr
    monkeypatch.setattr(console, "_read_token", lambda: "page-tok")
    monkeypatch.setattr(config, "OPS_SVC_BASE", URL + "/")
    _tls(tls_pki, monkeypatch)
    fp, shown = applink.cert_mark()
    with LiveConsole() as c:
        code, hdr, obj = _post_qr(c)
        assert code == 200 and hdr["content-type"].startswith("application/json")
        assert hdr["cache-control"] == "no-store"
        assert set(obj) == {"code", "ttl", "url", "print", "svg"}
        assert obj["ttl"] == 60 and obj["url"] == URL and obj["print"] == shown
        assert re.fullmatch(r"[A-HJKMNP-Z2-9]{8}", obj["code"])
        assert obj["svg"] == qr.svg(f"WDAPP1 {URL} {obj['code']} {fp} {applink.console_id(conn)}")
        code, _, body = c.request("POST", "/api/app/link", {"Content-Type": "application/json"},
                                  json.dumps({"code": obj["code"], "label": "시험 폰"}).encode())
        assert code == 201                                                      # 그 코드로 이어진다


@pytest.mark.parametrize("base,why", [("https://127.0.0.1:8097", "loopback"), ("http://localhost:8097", "loopback"),
                                      ("http://console.example:8097", "http")])
def test_qr_why(monkeypatch, base, why, tls_pki):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "page-tok")
    monkeypatch.setattr(config, "OPS_SVC_BASE", base)
    _tls(tls_pki, monkeypatch)
    with LiveConsole() as c:
        code, hdr, obj = _post_qr(c)
        assert (code, obj["error"]) == (409, why) and obj["message"]
        assert hdr["cache-control"] == "no-store"
    assert applink._CODES == {}                                                  # 코드를 만들지 않는다


def test_qr_why_long(monkeypatch, tls_pki):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "page-tok")
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://" + "a" * 126 + ".ex")           # 137자 — QR 글이 214바이트가 된다
    _tls(tls_pki, monkeypatch)
    with LiveConsole() as c:
        code, hdr, obj = _post_qr(c)
        assert (code, obj["error"]) == (409, "long") and obj["message"]
        assert hdr["cache-control"] == "no-store"
    assert applink._CODES == {}                                                  # 코드를 만들기 전에 가른다


def test_qr_why_cert(monkeypatch):
    import console
    import tlsserve
    monkeypatch.setattr(console, "_read_token", lambda: "page-tok")
    monkeypatch.setattr(config, "OPS_SVC_BASE", URL)
    monkeypatch.setattr(tlsserve, "_LEAF", {})
    with LiveConsole() as c:
        code, _, obj = _post_qr(c)
        assert (code, obj["error"]) == (409, "cert")
    assert applink._CODES == {}


def test_qr_needs_page_token(tls_pki, monkeypatch):
    import console
    from helpers import relay_request
    import tlsserve
    monkeypatch.setattr(console, "_read_token", lambda: "page-tok")
    monkeypatch.setattr(config, "OPS_SVC_BASE", URL)
    _tls(tls_pki, monkeypatch)
    with LiveConsole() as c:
        assert _post_qr(c, token=None)[0] == 403
        assert _post_qr(c, token="wrong-tok")[0] == 403
    assert applink._CODES == {}
    srv = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    try:
        assert relay_request(srv, "POST", "/api/app/qr")[0] == 403
        code, hdr, body = relay_request(srv, "POST", "/api/app/qr", {"X-Watchdog-Token": "page-tok"})   # 사외 길도 된다
        assert code == 200 and hdr["cache-control"] == "no-store"
        obj = json.loads(body)
        assert obj["url"] == URL                                  # 사외 길의 주소 바꿔 쓰기를 지나도 직접 주소 그대로다(폰에 옮겨 적는 값)
        assert b":\\/\\/" in body and URL.encode() not in body      # 글자로는 `:\/\/` 로 적혀 바꾸기에 안 걸린다
        assert obj["svg"].startswith("<svg") and applink._CODES
        # 같은 요청의 다른 JSON(409 까닭)은 이 길을 안 타도 멀쩡하다
        monkeypatch.setattr(config, "OPS_SVC_BASE", "http://console.example:8097")
        code, _, body = relay_request(srv, "POST", "/api/app/qr", {"X-Watchdog-Token": "page-tok"})
        assert code == 409 and json.loads(body)["error"] == "http"
    finally:
        srv.server_close()


def test_qr_leaves_no_secret_in_log_or_stderr(tls_pki, monkeypatch, capfd):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "page-tok")
    monkeypatch.setattr(config, "OPS_SVC_BASE", URL)
    _tls(tls_pki, monkeypatch)
    with LiveConsole() as c:
        _, _, obj = _post_qr(c)
    log = open(console.OPS_LOG, encoding="utf-8").read()
    cap = capfd.readouterr()
    for s in (obj["code"], applink.cert_mark()[0]):
        assert s not in log and s not in cap.out and s not in cap.err
    assert "/api/app/qr" in log


def test_qr_route_is_core_with_header_auth():
    import console
    r = console.POST_ROUTES.resolve("POST", "/api/app/qr")
    assert (r.kind, r.auth) == ("exact", "header")


# ── 녹음 끝점(이슈 #20594 판 3) — 제공자 자리 `app_rec` 는 가짜로 잰다 ──────────────────────────────

class _Rec:
    def __init__(self):
        self.calls, self.boom = [], None

    def call(self, end, data, query, phone_id):
        self.calls.append((end, data, query, phone_id))
        if self.boom:
            raise self.boom
        return 200, {"ok": end}


@pytest.fixture
def rec(monkeypatch):
    fake = _Rec()
    monkeypatch.setitem(plugin_registry.PROVIDERS, "app_rec", fake)
    return fake


REC_ENDS = ("new", "part", "state", "kind", "drop")
OCTET = "application/octet-stream"


def test_rec_ends_need_token(conn, rec):
    for end in REC_ENDS:
        assert _call(conn, f"/api/app/rec/{end}", {})[0] == 401, end
        assert _call(conn, f"/api/app/rec/{end}", {}, token="wdp_nope")[0] == 401, end
    assert rec.calls == []


def test_rec_calls_provider_with_json_and_phone(conn, tok, rec):
    for end in ("new", "state", "kind", "drop"):
        assert _call(conn, f"/api/app/rec/{end}", {"a": end}, token=tok) == (200, {"ok": end})
    assert [(c[0], c[1]) for c in rec.calls] == [(e, {"a": e}) for e in ("new", "state", "kind", "drop")]
    assert all(c[3] == applink.who(conn, tok)["id"] for c in rec.calls)


def test_rec_part_body_is_bytes_and_query_is_passed(conn, tok, rec):
    raw = b"{not json\xff\x00"
    assert appdoor.handle(conn, "/api/app/rec/part", {TOKEN_HEADER: tok}, raw, query="id=abc&off=7")[0] == 200
    assert rec.calls == [("part", raw, {"id": "abc", "off": "7"}, applink.who(conn, tok)["id"])]


def test_rec_json_ends_reject_non_json(conn, tok, rec):
    assert _call(conn, "/api/app/rec/new", token=tok, body=b"\xff")[1]["error"] == "input"
    assert rec.calls == []


def test_rec_without_provider_is_409_off(conn, tok, monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "app_rec", raising=False)
    for end in REC_ENDS:
        code, obj = _call(conn, f"/api/app/rec/{end}", {}, token=tok)
        assert (code, obj["error"]) == (409, "off"), end
        assert "회의록" in obj["message"]


def test_rec_unknown_end_is_404(conn, tok, rec):
    for p in ("/api/app/rec/x", "/api/app/rec", "/api/app/rec/", "/api/app/rec/part/", "/api/app/rec/new/x"):
        assert _call(conn, p, {}, token=tok)[0] == 404, p
    assert rec.calls == []


def test_rec_provider_error_is_500_without_its_text(conn, tok, rec, capsys):
    rec.boom = OSError("secret-name.m4a")
    code, obj = _call(conn, "/api/app/rec/state", {}, token=tok)
    assert (code, obj["error"]) == (500, "fail")
    assert "secret-name" not in json.dumps(obj, ensure_ascii=False)
    err = capsys.readouterr().err
    assert "OSError" in err and "secret-name" not in err


def _post(c, path, token, body, ctype=OCTET):
    return c.request("POST", path, {TOKEN_HEADER: token, "Content-Type": ctype}, body)


def test_console_rec_part_bytes_and_limits(conn, tok, rec):
    with LiveConsole() as c:
        big = b"\x01" * appdoor.PART_MAX
        assert _post(c, "/api/app/rec/part?id=abc&off=0", tok, big)[0] == 200
        assert rec.calls[-1][:3] == ("part", big, {"id": "abc", "off": "0"})
        rec.calls.clear()
        code, _, body = c.request("POST", "/api/app/rec/part",
                                  {TOKEN_HEADER: tok, "Content-Type": OCTET, "Content-Length": str(appdoor.PART_MAX + 1)})
        assert (code, json.loads(body)["error"]) == (413, "big")
        code, _, body = c.request("POST", "/api/app/rec/new",
                                  {TOKEN_HEADER: tok, "Content-Type": "application/json",
                                   "Content-Length": str(appdoor.MAX_BODY + 1)})
        assert (code, json.loads(body)["error"]) == (413, "big")
        assert _post(c, "/api/app/rec/part?id=abc&off=0", "wdp_nope", b"x")[0] == 401
        assert rec.calls == []


def test_console_rec_part_over_relay_keeps_bytes(conn, tok, rec, monkeypatch):
    """중계로 온 `part` 는 주소 되돌리기를 거치지 않는다. 같은 글을 JSON 으로 보내면 바뀐다(이 시험이 헛돌지 않는다는 대조)."""
    monkeypatch.setattr(tlsserve, "relay_prefix", lambda h: "/c/alice")
    monkeypatch.setattr(tlsserve, "relay_origin", lambda h: "https://team.example")
    outside = "https://team.example/c/alice/issues/3"
    with LiveConsole() as c:
        raw = b"\x00\xff " + outside.encode() + b" \x01"
        assert _post(c, "/api/app/rec/part?id=abc&off=0", tok, raw)[0] == 200
        assert rec.calls[-1][1] == raw
        assert _post(c, "/api/app/rec/new", tok, json.dumps({"title": outside}).encode(), "application/json")[0] == 200
        assert rec.calls[-1][1]["title"] != outside


def test_rec_part_route_is_core_exact_raw():
    import console
    r = console.POST_ROUTES.resolve("POST", "/api/app/rec/part")
    assert (r.kind, r.auth, r.body, r.handler) == ("exact", "tool", "raw", "_app_door_post")
    assert r.limit() == appdoor.PART_MAX
    assert console.POST_ROUTES.resolve("POST", "/api/app/rec/new").limit() == appdoor.MAX_BODY


# ── 쓰면서 확인된 것(`marks`) ────────────────────────────────────────────────────────────────

def _marks(conn, token, items):
    return _call(conn, "/api/app/marks", {"items": items}, token=token)


def _rows(conn):
    return [tuple(r) for r in conn.execute("SELECT phone_id,k,first_at,last_at FROM app_mark ORDER BY phone_id,k")]


def _mk(k, at="2026-12-20T10:00:00+00:00"):
    return {"k": k, "at": at}


def test_marks_need_token(conn, tok):
    assert _marks(conn, None, [])[0] == 401
    assert _marks(conn, "wdp_nope", [])[0] == 401
    assert appdoor.handle(_NoDb(), "/api/app/marks", {}, b"{}")[0] == 401


def test_marks_input_errors(conn, tok):
    for data in ({}, {"items": "x"}, {"items": [_mk("open")] * 21}):
        code, obj = _call(conn, "/api/app/marks", data, token=tok)
        assert (code, obj["error"]) == (400, "input"), data
    assert _rows(conn) == []
    assert _marks(conn, tok, [_mk("open")] * 20) == (200, {})


def test_marks_skip_unknown_and_broken_items(conn, tok):
    items = [_mk("later_word"), {"k": "open"}, {"k": "drop", "at": "어제"}, "x", {"k": ["open"], "at": "2026-12-20T10:00:00Z"}, _mk("qr")]
    assert _marks(conn, tok, items) == (200, {})
    assert [r[1] for r in _rows(conn)] == ["qr"]


def _at(iso):
    return applink._seen_at(iso, dt.datetime.now())


def test_marks_keep_earliest_first_and_latest_last(conn, tok):
    mid, early, late = "2026-12-20T10:00:00+00:00", "2026-12-19T10:00+00:00", "2026-12-21T10:00:00+00:00"
    for _ in range(2):
        _marks(conn, tok, [_mk("open", mid)])
    assert [r[1:] for r in _rows(conn)] == [("open", _at(mid), _at(mid))]
    _marks(conn, tok, [_mk("open", early)])                  # 늦게 온 이른 때 — 초가 0 이면 앱(Java)은 초를 안 적는다
    assert [r[1:] for r in _rows(conn)] == [("open", _at(early), _at(mid))]
    _marks(conn, tok, [_mk("open", late)])
    assert [r[1:] for r in _rows(conn)] == [("open", _at(early), _at(late))]


def test_marks_are_per_phone(conn, tok):
    other = _link(conn, "다른 폰")[1]["token"]
    _marks(conn, tok, [_mk("open")])
    _marks(conn, other, [_mk("qr")])
    a, b = applink.who(conn, tok)["id"], applink.who(conn, other)["id"]
    assert [r[:2] for r in _rows(conn)] == [(a, "open"), (b, "qr")]


def test_marks_table_appears_in_old_db(tmp_path):
    path = str(tmp_path / "old.db")
    c = tracker.connect(path)
    c.execute("DROP TABLE app_mark")
    c.commit()
    c.close()
    c = tracker.connect(path)
    try:
        assert c.execute("SELECT COUNT(*) FROM app_mark").fetchone()[0] == 0
    finally:
        c.close()


# ── 문 단단히 하기 — 토큰을 먼저, 디스크가 차면 507, 끊긴 조각 ───────────────────────────────

def _raw(c, path, headers, sent=b"", length=None, half_close=False):
    """소켓에 머리와 `sent` 만 보내고 답을 읽는다 → (코드, 본문 객체). `length` 는 알리는 Content-Length."""
    s = socket.create_connection(("127.0.0.1", c.srv.server_address[1]), timeout=8)
    try:
        head = "".join(f"{k}: {v}\r\n" for k, v in {**headers, "Content-Length": len(sent) if length is None else length}.items())
        s.sendall(f"POST {path} HTTP/1.0\r\nHost: x\r\n{head}\r\n".encode() + sent)
        if half_close:
            s.shutdown(socket.SHUT_WR)
        got = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            got += chunk
            if b"\r\n\r\n" in got and got.rstrip().endswith(b"}"):
                break
    finally:
        s.close()
    head, _, body = got.partition(b"\r\n\r\n")
    return int(head.split()[1]), json.loads(body)


PART = "/api/app/rec/part?id=abc&off=0"


@pytest.mark.parametrize("token", ["wdp_nope", None])
def test_bad_token_is_answered_without_waiting_for_the_body(conn, tok, rec, token):
    """4MB 를 알리고 한 바이트도 안 보낸다 — 본문을 먼저 읽으면 답이 안 온다."""
    with LiveConsole() as c:
        hdr = {"Content-Type": OCTET, **({TOKEN_HEADER: token} if token else {})}
        code, obj = _raw(c, PART, hdr, length=appdoor.PART_MAX)
    assert (code, obj["error"]) == (401, "token") and rec.calls == []


def test_bad_token_over_relay_is_answered_without_waiting(conn, tok, rec, monkeypatch):
    monkeypatch.setattr(tlsserve, "relay_prefix", lambda h: "/c/alice")
    monkeypatch.setattr(tlsserve, "relay_origin", lambda h: "https://team.example")
    with LiveConsole() as c:
        code, _ = _raw(c, "/api/app/rec/new", {TOKEN_HEADER: "wdp_nope", "Content-Type": "application/json"}, length=1000)
    assert code == 401


def test_bad_token_client_that_sends_all_first_still_gets_the_answer(conn, tok, rec):
    """다 보낸 뒤에야 답을 읽는 클라이언트 — 서버가 남은 본문을 안 흘려보내고 닫으면 보내기가 깨진다."""
    with LiveConsole() as c:
        for _ in range(3):
            code, _, body = _post(c, PART, "wdp_nope", b"\x01" * appdoor.PART_MAX)
            assert (code, json.loads(body)["error"]) == (401, "token")
    assert rec.calls == []


def test_cut_chunk_is_400_and_nothing_is_appended(conn, tok, rec):
    with LiveConsole() as c:
        code, obj = _raw(c, PART, {TOKEN_HEADER: tok, "Content-Type": OCTET}, sent=b"abc", length=10, half_close=True)
    assert (code, obj["error"]) == (400, "input") and rec.calls == []


def _reset_mid_body(c, path, headers):
    """본문을 반만 보내고 RST 로 끊는다 — 신호를 잃은 폰의 꼴."""
    s = socket.create_connection(("127.0.0.1", c.srv.server_address[1]), timeout=8)
    head = "".join(f"{k}: {v}\r\n" for k, v in {**headers, "Content-Length": 1000}.items())
    s.sendall(f"POST {path} HTTP/1.0\r\nHost: x\r\n{head}\r\n".encode() + b"abc")
    time.sleep(0.3)                             # 서버가 본문을 기다리는 자리에 들게
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    s.close()


@pytest.mark.parametrize("relay", [False, True], ids=["직접", "중계"])
def test_phone_dropping_mid_chunk_is_quiet(conn, tok, rec, monkeypatch, capfd, relay):
    if relay:
        monkeypatch.setattr(tlsserve, "relay_prefix", lambda h: "/c/alice")
        monkeypatch.setattr(tlsserve, "relay_origin", lambda h: "https://team.example")
    lines = []
    monkeypatch.setattr(console, "_log", lambda m, p, t, code: lines.append((p, code)))
    with LiveConsole() as c:
        _reset_mid_body(c, PART, {TOKEN_HEADER: tok, "Content-Type": OCTET})
        until = time.monotonic() + 5
        while not lines and time.monotonic() < until:
            time.sleep(0.02)
        time.sleep(0.2)
        assert _post(c, PART, tok, b"x")[0] == 200         # 콘솔은 그대로 다음 조각을 받는다
    assert lines[0] == ("/api/app/rec/part", console.CLIENT_GONE_CODE) and len(rec.calls) == 1
    assert "Traceback" not in capfd.readouterr().err


def test_other_ends_still_report_a_dropped_body(conn, monkeypatch, capfd):
    """조용히 끝내는 것은 앱 문뿐이다."""
    lines = []
    monkeypatch.setattr(console, "_log", lambda m, p, t, code: lines.append(code))
    with LiveConsole() as c:
        _reset_mid_body(c, "/op", {"Content-Type": "application/x-www-form-urlencoded"})
        until = time.monotonic() + 5
        while not lines and time.monotonic() < until:
            time.sleep(0.02)
        time.sleep(0.2)
    assert lines == [500] and "ConnectionResetError" in capfd.readouterr().err


def test_unlinked_phone_token_on_recording_ends(conn, tok, rec):
    applink.off(conn, applink.who(conn, tok)["id"])
    for end in REC_ENDS:
        assert _call(conn, f"/api/app/rec/{end}", {}, token=tok)[0] == 401, end
    with LiveConsole() as c:
        assert _post(c, PART, tok, b"x")[0] == 401
    assert rec.calls == []


@pytest.mark.parametrize("no", [errno.ENOSPC, errno.EDQUOT])
def test_full_disk_is_507_disk(conn, tok, rec, capsys, no):
    rec.boom = OSError(no, "No space left on device", "secret-name.m4a")
    code, obj = appdoor.handle(conn, "/api/app/rec/part", {TOKEN_HEADER: tok}, b"x", query="id=abc&off=0")
    assert (code, obj["error"]) == (507, "disk")
    err = capsys.readouterr().err
    assert "secret-name" not in err + json.dumps(obj, ensure_ascii=False) and "Traceback" not in err


def test_push_answer_carries_the_open_decision_count(conn, tok):
    """앱이 앞으로 나올 때마다 하는 등록의 답에 열린 결정의 수와 센 때가 온다(이슈 #20766)."""
    iid = _issue(conn)
    _decision(conn, iid)
    before = time.time_ns() // 1_000_000
    code, obj = _call(conn, "/api/app/push", {}, token=tok)
    assert code == 200 and set(obj) == {"own", "photo", "dec", "dec_at"} and obj["dec"] == 1
    assert before <= obj["dec_at"] <= time.time_ns() // 1_000_000


def test_push_answers_without_the_count_when_counting_fails(conn, tok, monkeypatch):
    def boom(c):
        raise RuntimeError("x")

    monkeypatch.setattr(menucount, "decision_count", boom)
    assert _call(conn, "/api/app/push", {}, token=tok) == (200, {"own": False, "photo": False})


# ── 알림에서 바로 답하기(이슈 #20790) ──────────────────────────────────────────

def _ask_card(conn):
    got = tracker.parse_decision("[결정 필요] 시험을 어디로 보낼까 — 타워가 바쁘다 · 1) 두 곳에 보낸다 · 2) 타워에만 둔다 · 기본값(답 없으면): 1")
    did = tracker.add_decision(conn, _issue(conn), **{k: got[k] for k in ("title", "body", "options", "default_opt", "default_note")})
    return tracker.get_decision(conn, did)


def test_answer_and_undo_over_the_door(conn, tok):
    row = _ask_card(conn)
    press = {"d": row["id"], "k": phoneanswer.mark(row), "o": 1, "once": "once-0001"}
    code, obj = _call(conn, "/api/app/answer", press, token=tok)
    assert (code, obj["state"], obj["t"]) == (200, "hold", "두 곳에 보낸다") and 0 < obj["left"] <= 10_000
    other = {**press, "o": 2, "once": "once-0002"}
    assert _call(conn, "/api/app/answer", other, token=tok) == (
        409, {"error": "answered", "message": "이미 답한 결정이다", "said": "두 곳에 보낸다"})
    assert _call(conn, "/api/app/answer/undo", {"d": row["id"], "once": "once-0001"}, token=tok) == (
        200, {"state": "undone", "open": True})
    assert _call(conn, "/api/app/answer", press, token=tok) == (200, {"state": "undone", "open": True})
    assert _call(conn, "/api/app/answer", {**other, "k": "0" * 16, "once": "once-0003"}, token=tok) == (
        409, {"error": "changed", "message": "여기서는 답할 수 없는 결정이다"})
    assert _call(conn, "/api/app/answer", other, token=tok)[1]["state"] == "hold"
    conn.execute("UPDATE app_answer SET state='done' WHERE once='once-0002'")
    conn.commit()
    assert _call(conn, "/api/app/answer", other, token=tok) == (200, {"state": "done"})
    assert _call(conn, "/api/app/answer/undo", {"d": row["id"], "once": "once-0002"}, token=tok) == (
        409, {"error": "late", "message": "이미 세션이 받았다"})


def test_answer_input_is_400(conn, tok):
    for end in ("answer", "answer/undo"):
        code, obj = _call(conn, f"/api/app/{end}", {}, token=tok)
        assert (code, obj["error"]) == (400, "input"), end
        assert _call(conn, f"/api/app/{end}", token=tok, body=b"[]")[0] == 400


def test_answer_needs_token(conn, tok):
    row = _ask_card(conn)
    press = {"d": row["id"], "k": phoneanswer.mark(row), "o": 1, "once": "once-0001"}
    for end in ("answer", "answer/undo"):
        assert _call(conn, f"/api/app/{end}", press)[0] == 401
        assert _call(conn, f"/api/app/{end}", press, token="wdp_wrong")[0] == 401
    assert conn.execute("SELECT COUNT(*) FROM app_answer").fetchone()[0] == 0


def test_answer_failure_keeps_the_text_out_of_stderr(conn, tok, monkeypatch, capsys):
    secret = "".join(["어디", "로"])          # 자취에는 원본 줄이 찍히니 줄에 글자를 적지 않는다

    def boom(*a, **k):
        raise ValueError(secret)

    monkeypatch.setattr(phoneanswer, "hold", boom)
    assert _call(conn, "/api/app/answer", {}, token=tok)[0] == 500
    err = capsys.readouterr().err
    assert "ValueError" in err and secret not in err

    monkeypatch.setattr(phoneanswer, "hold", lambda *a, **k: (_ for _ in ()).throw(tracker.sqlite3.OperationalError("database is locked")))
    assert _call(conn, "/api/app/answer", {}, token=tok)[0] == 503


# ── 사진 끝(이슈 #20792) ─────────────────────────────────────────────────────

PHOTO_ENDS = ("new", "part", "state", "drop")


@pytest.fixture
def photo(monkeypatch):
    fake = _Rec()
    monkeypatch.setitem(plugin_registry.PROVIDERS, "app_photo", fake)
    return fake


def test_photo_ends_need_token(conn, photo):
    for end in PHOTO_ENDS:
        assert _call(conn, f"/api/app/photo/{end}", {})[0] == 401, end
        assert _call(conn, f"/api/app/photo/{end}", {}, token="wdp_nope")[0] == 401, end
    assert photo.calls == []


def test_photo_calls_provider_with_json_bytes_and_query(conn, tok, photo):
    for end in ("new", "state", "drop"):
        assert _call(conn, f"/api/app/photo/{end}", {"a": end}, token=tok) == (200, {"ok": end})
    raw = b"\xff\xd8\x00"
    assert appdoor.handle(conn, "/api/app/photo/part", {TOKEN_HEADER: tok}, raw, query="id=a&n=1&off=0")[0] == 200
    phone = applink.who(conn, tok)["id"]
    assert photo.calls == [(e, {"a": e}, {}, phone) for e in ("new", "state", "drop")] + [
        ("part", raw, {"id": "a", "n": "1", "off": "0"}, phone)]


def test_photo_without_provider_is_409_off(conn, tok, monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "app_photo", raising=False)
    for end in PHOTO_ENDS:
        code, obj = _call(conn, f"/api/app/photo/{end}", {}, token=tok)
        assert (code, obj["error"]) == (409, "off"), end


@pytest.mark.parametrize("boom, code, word", [(OSError(errno.ENOSPC, "x"), 507, "disk"), (RuntimeError("비밀 이름"), 500, "fail")])
def test_photo_provider_failure_is_json_without_its_words(conn, tok, photo, capsys, boom, code, word):
    photo.boom = boom
    got, obj = _call(conn, "/api/app/photo/new", {}, token=tok)
    assert (got, obj["error"]) == (code, word) and "비밀 이름" not in capsys.readouterr().err + obj["message"]


@pytest.mark.parametrize("can, want", [(None, True), (lambda: True, True), (lambda: False, False), (lambda: 1 / 0, False)])
def test_push_says_whether_photos_are_taken(conn, tok, photo, can, want):
    if can:
        photo.can = can
    assert _call(conn, "/api/app/push", {}, token=tok)[1]["photo"] is want


def test_photo_part_route_is_core_exact_raw():
    import console
    r = console.POST_ROUTES.resolve("POST", "/api/app/photo/part")
    assert (r.kind, r.auth, r.body, r.handler) == ("exact", "tool", "raw", "_app_door_post")
    assert r.limit() == appdoor.PART_MAX
    assert console.POST_ROUTES.resolve("POST", "/api/app/photo/new").limit() == appdoor.MAX_BODY


def test_console_refuses_photo_bytes_before_reading_them(conn, photo):
    """길이만 크게 알리고 본문은 안 보낸다 — 본문을 먼저 읽는 콘솔이면 답이 안 온다."""
    size = {"Content-Length": str(appdoor.PART_MAX)}
    with LiveConsole() as c:
        for token in ({}, {TOKEN_HEADER: "wdp_nope"}):
            assert c.request("POST", "/api/app/photo/part?id=a&n=1&off=0", {**token, **size})[0] == 401
    assert photo.calls == []
