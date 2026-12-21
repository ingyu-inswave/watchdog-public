"""앱 문 `/api/app/`(이슈 #20594 판 1 Task 3) — `appdoor.handle` 을 소켓 없이 바로 부르고, 코드 끝점과 배선은 진짜 콘솔로 잰다."""
import datetime as dt
import json

import pytest

import appdoor
import applink
import config
import teamapi
import tracker
from helpers import LiveConsole

TOKEN_HEADER = "X-WD-App-Token"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    applink._CODES.clear()
    monkeypatch.setattr(applink.notify, "enabled_sinks", lambda env=None: [])
    monkeypatch.setattr(teamapi, "url", lambda: "")
    yield
    applink._CODES.clear()


def _call(conn, path, data=None, token=None, body=None):
    if body is None:
        body = b"" if data is None else json.dumps(data).encode("utf-8")
    return appdoor.handle(conn, path, {TOKEN_HEADER: token} if token else {}, body)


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
    assert set(obj) == {"v", "token", "key", "console_id", "name", "webpush"}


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


def test_push_sets_row_and_switch(conn, tok):
    assert tracker.setting_get(conn, "app.push") == ""
    assert _call(conn, "/api/app/push", {"server": "https://t.example/", "permit": "wdn_abc"}, token=tok) == (200, {})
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
