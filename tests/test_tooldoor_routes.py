"""콘솔에 단 바깥 도구 문과 도구 토큰 관리 주소(이슈 #20434 판 2 작업 4) — 진짜 소켓으로 지난다.

문 안쪽 동작은 `test_tooldoor*.py` 가 재고, 여기는 라우트 표·머리·413·토큰 길이 맞게 걸렸는지만 잰다."""
import json
import urllib.parse

import pytest

import appdoor
import console
import tooldoor
from helpers import LiveConsole

TOKEN = "door-route-token"
SHARED = {"X-Watchdog-Token": TOKEN}


@pytest.fixture
def lc(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as c:
        yield c


def _call(lc, method, path, headers=None, body=b""):
    code, hdrs, text = lc.request(method, path, headers=headers, body=body)
    try:
        obj = json.loads(text) if text else None
    except ValueError:
        obj = None
    return code, hdrs, obj, text


def _mint(lc, name="memo", scope="write"):
    body = urllib.parse.urlencode({"name": name, "scope": scope}).encode()
    code, _h, obj, text = _call(lc, "POST", "/api/tooltoken/add", {**SHARED, "Content-Type": "application/x-www-form-urlencoded"}, body)
    assert code == 201, text
    return obj["token"]


def _bearer(raw, **extra):
    return {"Authorization": "Bearer " + raw, **extra}


def _post_json(lc, path, raw, obj):
    return _call(lc, "POST", path, _bearer(raw, **{"Content-Type": "application/json"}), json.dumps(obj).encode())


def test_door_roundtrip_over_socket(lc):
    raw = _mint(lc)
    code, hdrs, obj, _ = _call(lc, "GET", "/api/tool/v1/now", _bearer(raw))
    assert code == 200 and obj["v"] == 1 and "at" in obj
    for k, v in tooldoor.HEADERS.items():
        assert hdrs[k.lower()] == v
    code, hdrs, obj, _ = _post_json(lc, "/api/tool/v1/issues", raw, {"key": "k-1", "title": "첫 일"})
    assert (code, obj["created"]) == (201, True)
    iid = obj["id"]
    code, _h, obj, _ = _post_json(lc, "/api/tool/v1/issues", raw, {"key": "k-1", "title": "첫 일"})
    assert (code, obj["created"], obj["id"]) == (200, False, iid)
    code, _h, obj, _ = _call(lc, "GET", "/api/tool/v1/issues", _bearer(raw))
    assert code == 200 and [i["id"] for i in obj["issues"]] == [iid]
    code, _h, obj, _ = _post_json(lc, "/api/tool/v1/notify", raw, {"title": "안녕"})
    assert (code, obj) == (200, {"v": 1, "ok": True})


def test_door_passes_query_string(lc):
    raw = _mint(lc)
    a = _post_json(lc, "/api/tool/v1/issues", raw, {"key": "k-a", "title": "에이"})[2]["id"]
    _post_json(lc, "/api/tool/v1/issues", raw, {"key": "k-b", "title": "비"})
    code, _h, obj, _ = _call(lc, "GET", "/api/tool/v1/issues?key=k-a", _bearer(raw))
    assert code == 200 and [i["id"] for i in obj["issues"]] == [a]


def test_door_errors_carry_all_headers(lc):
    code, hdrs, obj, _ = _call(lc, "GET", "/api/tool/v1/now")
    assert (code, obj["code"]) == (401, "token")
    for k, v in tooldoor.HEADERS.items():
        assert hdrs[k.lower()] == v
    raw = _mint(lc)
    code, hdrs, obj, _ = _call(lc, "POST", "/api/tool/v1/now", _bearer(raw, **{"Content-Type": "application/json"}), b"{}")
    assert (code, obj["code"], hdrs["allow"]) == (405, "method", "GET")
    for k, v in tooldoor.HEADERS.items():
        assert hdrs[k.lower()] == v


def test_tool_token_is_403_outside_the_door(lc):
    raw = _mint(lc)
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    probes = [("GET", "/api/issues", b""), ("GET", "/api/decisions", b""),
              ("POST", "/api/notify", b""), ("POST", "/issues/new", b""),
              ("POST", "/issues/1/close", b""), ("POST", "/api/issues/1", b""),
              ("POST", "/api/tooltoken/add", urllib.parse.urlencode({"name": "x", "scope": "read"}).encode())]
    for method, path, body in probes:
        for how in ("bearer", "header", "field"):
            headers = dict(form)
            data = body
            if how == "bearer":
                headers["Authorization"] = "Bearer " + raw
            elif how == "header":
                headers["X-Watchdog-Token"] = raw
            else:
                data = (body + b"&" if body else b"") + b"token=" + urllib.parse.quote(raw).encode()
            code, _h, _o, text = _call(lc, method, path, headers, data)
            assert code == 403, (method, path, how, code, text[:80])


def test_tokenless_screen_is_same_with_tool_token(lc):
    raw = _mint(lc)
    plain = lc.request("GET", "/issues")[0]
    with_tool = lc.request("GET", "/issues", headers=_bearer(raw))[0]
    assert plain == with_tool


def test_door_413_is_json(lc):
    raw = _mint(lc)
    code, hdrs, obj, text = _call(lc, "POST", "/api/tool/v1/issues",
                                  _bearer(raw, **{"Content-Type": "application/json",
                                                  "Content-Length": str(tooldoor.MAX_BODY + 1)}))
    assert code == 413, text
    assert obj["v"] == 1 and obj["code"] == "input" and "error" in obj
    for k, v in tooldoor.HEADERS.items():
        assert hdrs[k.lower()] == v


def test_no_cors_headers_and_options_501(lc):
    raw = _mint(lc)
    code, hdrs, _o, _t = _call(lc, "GET", "/api/tool/v1/now", _bearer(raw))
    assert code == 200 and not [k for k in hdrs if k.startswith("access-control-")]
    assert lc.request("OPTIONS", "/api/tool/v1/now")[0] == 501


def test_tooltoken_add_needs_shared_header(lc):
    body = urllib.parse.urlencode({"name": "memo", "scope": "read"}).encode()
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    assert _call(lc, "POST", "/api/tooltoken/add", form, body)[0] == 403
    assert _call(lc, "POST", "/api/tooltoken/add", {**form, "X-Watchdog-Token": "wrong"}, body)[0] == 403


def test_tooltoken_add_list_off(lc):
    form = {**SHARED, "Content-Type": "application/x-www-form-urlencoded"}
    enc = lambda **kw: urllib.parse.urlencode(kw).encode()   # noqa: E731
    code, _h, obj, text = _call(lc, "POST", "/api/tooltoken/add", form, enc(name="memo", scope="write"))
    assert code == 201 and obj["name"] == "memo" and obj["scope"] == "write" and obj["token"].startswith("wdt_")
    code, _h, obj, _ = _call(lc, "POST", "/api/tooltoken/add", form, enc(name="memo", scope="write"))
    assert code == 400 and "error" in obj and "token" not in obj
    code, _h, obj, _ = _call(lc, "POST", "/api/tooltoken/add", form, enc(name="Bad Name", scope="write"))
    assert code == 400
    code, _h, obj, text = _call(lc, "POST", "/api/tooltoken/list", form, b"")
    assert code == 200 and [t["name"] for t in obj["tools"]] == ["memo"] and "wdt_" not in text
    assert _call(lc, "POST", "/api/tooltoken/off", form, enc(name="nope"))[0] == 404
    assert _call(lc, "POST", "/api/tooltoken/off", form, enc(name="memo"))[0] == 200
    assert _call(lc, "POST", "/api/tooltoken/zzz", form, b"")[0] == 404


def test_off_token_is_401_at_the_door(lc):
    raw = _mint(lc)
    form = {**SHARED, "Content-Type": "application/x-www-form-urlencoded"}
    _call(lc, "POST", "/api/tooltoken/off", form, urllib.parse.urlencode({"name": "memo"}).encode())
    code, _h, obj, _ = _call(lc, "GET", "/api/tool/v1/now", _bearer(raw))
    assert (code, obj["code"]) == (401, "token")


def test_phone_paths_over_socket_keep_query_out_of_logs(lc, capfd, tmp_path, monkeypatch):
    """폰 파일 주소는 질의에 폴더 이름이 실린다(이슈 #20704) — 감사 줄과 stderr 에 남지 않는다."""
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    form = {**SHARED, "Content-Type": "application/x-www-form-urlencoded"}
    enc = lambda **kw: urllib.parse.urlencode(kw).encode()   # noqa: E731
    raw = _mint(lc, "mover", "read")
    assert _call(lc, "GET", "/api/tool/v1/phone-files", _bearer(raw))[0] == 403
    code, _h, obj, _ = _call(lc, "POST", "/api/tooltoken/phone", form, enc(name="mover", phone="delete"))
    assert code == 200 and obj == {"name": "mover", "phone": "delete"}
    q = urllib.parse.urlencode({"folder": "비밀폴더"})
    code, _h, obj, _ = _call(lc, "GET", f"/api/tool/v1/phone-files?{q}", _bearer(raw))
    assert (code, obj["phones"]) == (200, [])
    code, _h, obj, _ = _call(lc, "GET", f"/api/tool/v1/phone-deletes?key=abc123", _bearer(raw))
    assert (code, obj["deletes"]) == (200, [])
    console._log("GET", f"/api/tool/v1/phone-files?{q}", True, 500)      # 다른 갈래가 `self.path` 를 그대로 넘겨도 가린다
    text = log.read_text() + "".join(capfd.readouterr())
    assert "/api/tool/v1/phone-files " in text
    assert q not in text and "비밀폴더" not in text and "abc123" not in text


def test_tooltoken_phone_and_add_with_phone(lc):
    form = {**SHARED, "Content-Type": "application/x-www-form-urlencoded"}
    enc = lambda **kw: urllib.parse.urlencode(kw).encode()   # noqa: E731
    code, _h, obj, _ = _call(lc, "POST", "/api/tooltoken/add", form, enc(name="memo", scope="read", phone="list"))
    assert code == 201 and obj["phone"] == "list"
    code, _h, obj, _ = _call(lc, "POST", "/api/tooltoken/add", form, enc(name="m2", scope="read"))
    assert code == 201 and obj["phone"] == "off"
    assert _call(lc, "POST", "/api/tooltoken/add", form, enc(name="m3", scope="read", phone="all"))[0] == 400
    assert _call(lc, "POST", "/api/tooltoken/phone", form, enc(name="memo", phone="all"))[0] == 400
    assert _call(lc, "POST", "/api/tooltoken/phone", form, enc(name="nope", phone="list"))[0] == 404
    code, _h, obj, _ = _call(lc, "POST", "/api/tooltoken/list", form, b"")
    assert {t["name"]: t["phone"] for t in obj["tools"]} == {"m2": "off", "memo": "list"}


def test_route_rows_under_tool_prefix_are_auth_tool():
    rows = [r for t in (console.GET_ROUTES, console.POST_ROUTES) for r in t.routes()
            if isinstance(r.pattern, str) and r.pattern.startswith(tooldoor.PREFIX)]
    assert len(rows) == 2 and {r.method for r in rows} == {"GET", "POST"}
    assert all(r.auth == "tool" and r.resp == "json" for r in rows)
    assert {r.handler for r in rows} == {"_tool_door_get", "_tool_door_post"}
    assert console.post_max_bytes("/api/tool/v1/issues") == tooldoor.MAX_BODY


def test_every_auth_tool_row_is_under_tool_prefix():
    """라우트 표는 `tool` 인증을 강제하지 않는다 — 문 밖에 `tool` 행이 있으면 그 행은 열린 길이다.
    문은 둘이다: 바깥 도구 문(`tooldoor`)과 앱 문(`appdoor`, 이슈 #20594) — 둘 다 핸들러 첫 줄에서 제 토큰을 잰다."""
    rows = [r for t in (console.GET_ROUTES, console.POST_ROUTES) for r in t.routes() if r.auth == "tool"]
    assert rows
    doors = (tooldoor.PREFIX, appdoor.PREFIX)
    for r in rows:
        assert isinstance(r.pattern, str) and r.pattern.startswith(doors), (r.method, r.pattern)


def test_menu_is_wired():
    assert tooldoor.MENU is console.MENU
