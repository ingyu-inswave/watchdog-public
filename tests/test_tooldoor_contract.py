"""바깥 도구 문 v1 꼴 골든(이슈 #20434 판 2 Task 3) — 끝점마다 성공 답과 오류 답의 키 집합과 값의 타입을 리터럴 표로 박는다.

이 표는 문서 예시의 정본이다. 표와 답이 어긋나 지면: 칸을 **더한** 것이면 표만 고친다. 칸을 빼거나 뜻을 바꾼 것이면
판을 올린다(`/api/tool/v2/`, 설계 5.4) — v1 을 쓰는 바깥 도구가 소리 없이 깨지기 때문이다."""
import json

import pytest

import menucount
import tooldoor
import tooltoken
import tracker

MSG = "v1 꼴이 바뀌었다 — 더하기는 표만 고치고, 빼거나 뜻을 바꾸면 판을 올려라(설계 5.4)"
NONE = type(None)

# 끝점 → (메서드, 경로, 성공 코드, 답의 키 → 타입)
SUCCESS = {
    "now": ("GET", "/api/tool/v1/now", 200,
            {"v": int, "at": str, "decisions": int, "reports": int, "stuck": (int, NONE), "merge_failed": int}),
    "issues": ("GET", "/api/tool/v1/issues", 200, {"v": int, "issues": list}),
    "put_issue": ("POST", "/api/tool/v1/issues", 201, {"v": int, "id": int, "created": bool, "state": str, "url": str}),
    "put_issue_again": ("POST", "/api/tool/v1/issues", 200, {"v": int, "id": int, "created": bool, "state": str, "url": str}),
    "notify": ("POST", "/api/tool/v1/notify", 200, {"v": int, "ok": bool}),
}
ISSUE_ITEM = {"id": int, "title": str, "state": str, "size": (str, NONE), "due": (str, NONE), "url": str, "key": (str, NONE)}
ERROR = {"v": int, "error": str, "code": str}
# HTTP → 오류 코드(여덟). 머리를 다는 것은 405(`Allow`)·429(`Retry-After`)다.
ERROR_CODES = {401: "token", 403: "scope", 400: "input", 404: "path", 405: "method", 429: "cap", 503: "busy", 500: "fail"}
ERROR_HEADERS = {405: "Allow", 429: "Retry-After"}
HEADERS = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
SHAPES = {"name": r"^[a-z0-9][a-z0-9-]{0,30}\Z", "key": r"^[A-Za-z0-9._~:/@#+-]{1,120}\Z"}
LIMITS = {"title": 200, "issue_body": 20000, "note_body": 2000, "max_body": 64 * 1024, "sizes": ("S", "M", "L")}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    tracker.clear_src()
    monkeypatch.setattr(tooldoor, "MENU", None)
    yield
    tracker.clear_src()


def _shape(obj, table, where):
    assert set(obj) == set(table), f"{MSG} — {where}: {sorted(obj)} ≠ {sorted(table)}"
    for k, t in table.items():
        ok = isinstance(obj[k], t) and not (t is int and isinstance(obj[k], bool))
        assert ok, f"{MSG} — {where}.{k}: {type(obj[k]).__name__}"


def _go(method, path, raw, data=None, body=None):
    if body is None:
        body = b"" if data is None else json.dumps(data).encode()
    hdr = {"Authorization": f"Bearer {raw}"} if raw else {}
    return tooldoor.handle(method, path, hdr, body)


def test_module_constants_match_contract():
    assert tooldoor.API_VERSION == 1, MSG
    assert tooldoor.PREFIX == "/api/tool/", MSG
    assert tooldoor.MAX_BODY == LIMITS["max_body"], MSG
    assert tooldoor.ERRORS == ERROR_CODES, MSG
    assert tooldoor.HEADERS == HEADERS, MSG
    assert tooltoken.NAME_RE.pattern == SHAPES["name"] and tooltoken.KEY_RE.pattern == SHAPES["key"], MSG
    assert (tooldoor.TITLE_MAX, tooldoor.ISSUE_BODY_MAX, tooldoor.NOTE_BODY_MAX) == \
        (LIMITS["title"], LIMITS["issue_body"], LIMITS["note_body"]), MSG
    assert tuple(tracker.SIZES) == LIMITS["sizes"], MSG
    assert tooldoor.ENDPOINTS == {"now": {"GET": "now"}, "issues": {"GET": "issues", "POST": "put_issue"},
                                  "notify": {"POST": "notify"}}, MSG


def test_success_shapes(conn, monkeypatch):
    raw = tooltoken.add(conn, "board", "write")
    monkeypatch.setattr(tooldoor, "MENU", None)
    m, p, want, table = SUCCESS["now"]
    code, obj, _ = _go(m, p, raw)
    assert code == want and obj["stuck"] is None
    _shape(obj, table, "now")

    class Menu:
        def asked(self):
            pass

        def view(self):
            return {menucount.ISSUES: menucount.Tally(n=3, bad=2)}

    monkeypatch.setattr(tooldoor, "MENU", Menu())
    _shape(_go(m, p, raw)[1], table, "now(셈 있음)")

    data = {"key": "k1", "title": "t", "body": "b", "due": "2026-12-31", "size": "M", "url": "https://b.example/1"}
    m, p, want, table = SUCCESS["put_issue"]
    code, obj, _ = _go(m, p, raw, data)
    assert code == want and obj["created"] is True
    _shape(obj, table, "put_issue")
    m, p, want, table = SUCCESS["put_issue_again"]
    code, obj, _ = _go(m, p, raw, data)
    assert code == want and obj["created"] is False
    _shape(obj, table, "put_issue(같은 열쇠)")
    _go("POST", "/api/tool/v1/issues", raw, {"key": "k2", "title": "u"})   # 기한·크기 빈 것

    m, p, want, table = SUCCESS["issues"]
    code, obj, _ = _go(m, p, raw)
    assert code == want and len(obj["issues"]) == 2
    _shape(obj, table, "issues")
    for item in obj["issues"]:
        _shape(item, ISSUE_ITEM, "issues[]")
    full = next(i for i in obj["issues"] if i["key"] == "k1")
    assert full["due"] == "2026-12-31" and full["size"] == "M", MSG

    m, p, want, table = SUCCESS["notify"]
    code, obj, _ = _go(m, p, raw, {"title": "t"})
    assert code == want
    _shape(obj, table, "notify")


def test_error_shapes_all_eight(conn, monkeypatch):
    import sqlite3
    w = tooltoken.add(conn, "board", "write")
    r = tooltoken.add(conn, "viewer", "read")
    got = {}
    got[401] = _go("GET", "/api/tool/v1/now", None)
    got[403] = _go("POST", "/api/tool/v1/notify", r, {"title": "t"})
    got[400] = _go("POST", "/api/tool/v1/notify", w, {"title": ""})
    got[404] = _go("GET", "/api/tool/v2/now", w)
    got[405] = _go("GET", "/api/tool/v1/notify", w)
    monkeypatch.setattr(tooltoken, "NOTE_DAY_MAX", 1)
    assert _go("POST", "/api/tool/v1/notify", w, {"title": "t"})[0] == 200
    got[429] = _go("POST", "/api/tool/v1/notify", w, {"title": "t"})

    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    def bad(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(tooldoor, "now", locked)
    got[503] = _go("GET", "/api/tool/v1/now", w)
    monkeypatch.setattr(tooldoor, "now", bad)
    got[500] = _go("GET", "/api/tool/v1/now", w)
    assert set(got) == set(ERROR_CODES), MSG
    for http, (code, obj, extra) in got.items():
        assert code == http, (http, obj)
        _shape(obj, ERROR, f"오류 {http}")
        assert obj["v"] == 1 and obj["code"] == ERROR_CODES[http] and obj["error"], MSG
        want = {ERROR_HEADERS[http]} if http in ERROR_HEADERS else set()
        assert set(extra) == want, f"{MSG} — 오류 {http} 머리 {sorted(extra)}"
