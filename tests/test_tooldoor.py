"""바깥 도구 문 `/api/tool/v1/` 의 끝점(이슈 #20434 판 2 Task 3, 폰 파일 셋은 #20704) — `tooldoor.handle` 을 소켓 없이 바로 부른다."""
import ast
import datetime as dt
import hashlib
import json
import os
import sqlite3
import urllib.parse

import pytest

import applink
import config
import defaults
import menucount
import notify
import phonefiles
import tooldoor
import tooltoken
import tracker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    tracker.clear_src()
    monkeypatch.setattr(tooldoor, "MENU", None)
    yield
    tracker.clear_src()


def _auth(raw):
    return {"Authorization": f"Bearer {raw}"}


def _call(method, path, raw=None, data=None, body=None):
    if body is None:
        body = b"" if data is None else json.dumps(data).encode("utf-8")
    return tooldoor.handle(method, path, _auth(raw) if raw else {}, body)


def _put(raw, **data):
    return _call("POST", "/api/tool/v1/issues", raw, data)


@pytest.fixture
def wtok(conn):
    return tooltoken.add(conn, "board", "write")


@pytest.fixture
def rtok(conn):
    return tooltoken.add(conn, "viewer", "read")


# ── 문 앞: 길·판·토큰 ────────────────────────────────────────────────────────────────────────────

def _boom(*a, **k):
    raise AssertionError("토큰을 재기 전에 끝점이 불렸다")


def test_no_token_401_and_endpoint_not_called(monkeypatch):
    for name in ("now", "issues", "put_issue", "notify", "phone_files", "phone_deletes", "put_phone_delete"):
        monkeypatch.setattr(tooldoor, name, _boom)
    monkeypatch.setattr(tooltoken, "take", _boom)
    for method, path in (("GET", "/api/tool/v1/now"), ("GET", "/api/tool/v1/issues"),
                         ("POST", "/api/tool/v1/issues"), ("POST", "/api/tool/v1/notify"),
                         ("GET", "/api/tool/v1/phone-files"), ("GET", "/api/tool/v1/phone-deletes"),
                         ("POST", "/api/tool/v1/phone-deletes")):
        code, obj, _ = tooldoor.handle(method, path, {}, b"{}")
        assert (code, obj["code"]) == (401, "token"), path
        code, obj, _ = tooldoor.handle(method, path, {"Authorization": "Bearer wdt_nope"}, b"{}")
        assert (code, obj["code"]) == (401, "token"), path
        code, obj, _ = tooldoor.handle(method, path, {"Authorization": "Basic abc"}, b"{}")
        assert (code, obj["code"]) == (401, "token"), path


def test_shared_token_is_401(conn, monkeypatch):
    # 문은 console 을 싣지 않는다 — 공유 토큰 꼴(`wdt_` 아님) 값은 DB 를 열기 전에 401
    tree = ast.parse(open(os.path.join(ROOT, "tooldoor.py"), encoding="utf-8").read())
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert "console" not in names
    tooltoken.add(conn, "board", "write")
    for shared in ("ab" * 32, "tok", "pc-route-token"):
        code, obj, _ = _call("GET", "/api/tool/v1/now", shared)
        assert (code, obj["code"]) == (401, "token")
        code, obj, _ = _put(shared, key="k", title="t")
        assert (code, obj["code"]) == (401, "token")
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 0


def test_off_token_is_401_and_regrant_keeps_old_out(conn):
    raw = tooltoken.add(conn, "board", "write")
    assert _call("GET", "/api/tool/v1/now", raw)[0] == 200
    tooltoken.off(conn, "board")
    assert _call("GET", "/api/tool/v1/now", raw)[0] == 401
    new = tooltoken.add(conn, "board", "write")
    assert _call("GET", "/api/tool/v1/now", new)[0] == 200
    assert _call("GET", "/api/tool/v1/now", raw)[0] == 401


def test_read_scope_cannot_write(conn, rtok):
    for path, data in (("/api/tool/v1/issues", {"key": "k", "title": "t"}), ("/api/tool/v1/notify", {"title": "t"})):
        code, obj, _ = _call("POST", path, rtok, data)
        assert (code, obj["code"]) == (403, "scope")
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 0
    assert _call("GET", "/api/tool/v1/issues", rtok)[0] == 200


def test_unknown_path_version_method(conn, wtok):
    for path in ("/api/tool/v2/now", "/api/tool/v1/x", "/api/tool/now", "/api/tool/v1/now/extra", "/api/tool/v1/"):
        code, obj, _ = _call("GET", path, wtok)
        assert (code, obj["code"]) == (404, "path"), path
    code, obj, extra = _call("GET", "/api/tool/v1/notify", wtok)
    assert (code, obj["code"], extra.get("Allow")) == (405, "method", "POST")
    code, obj, extra = _call("POST", "/api/tool/v1/now", wtok, {})
    assert (code, obj["code"], extra.get("Allow")) == (405, "method", "GET")
    code, obj, extra = _call("DELETE", "/api/tool/v1/issues", wtok)
    assert (code, extra.get("Allow")) == (405, "GET, POST")


def test_path_judged_before_token(monkeypatch):
    # 모르는 길은 토큰이 없어도 404 다(토큰 재기 앞) — DB 를 열지 않는다
    monkeypatch.setattr(tracker, "connect", _boom)
    assert _call("GET", "/api/tool/v2/now")[0] == 404
    assert _call("GET", "/api/tool/v1/notify")[0] == 405


def test_relay_is_404(conn, wtok, monkeypatch):
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    monkeypatch.setattr(tooldoor, "now", _boom)
    code, obj, _ = _call("GET", "/api/tool/v1/now", wtok)
    assert (code, obj["code"]) == (404, "path")


def test_db_locked_is_503_and_other_failure_500(conn, wtok, monkeypatch):
    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(tooldoor, "now", locked)
    code, obj, _ = _call("GET", "/api/tool/v1/now", wtok)
    assert (code, obj["code"]) == (503, "busy")

    def bad(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(tooldoor, "now", bad)
    code, obj, _ = _call("GET", "/api/tool/v1/now", wtok)
    assert (code, obj["code"]) == (500, "fail")


# ── now ──────────────────────────────────────────────────────────────────────────────────────────

def test_now_counts_and_does_not_mark_seen(conn, rtok):
    iid = tracker.create(conn, "리포트 달린 이슈", size="S")
    tracker.add_report(conn, iid, "판", 10)
    seen = lambda: conn.execute("SELECT COUNT(*) FROM issue_seen").fetchone()[0]  # noqa: E731
    before = seen()
    code, obj, _ = _call("GET", "/api/tool/v1/now", rtok)
    assert code == 200 and obj["reports"] == 1 and obj["v"] == 1
    assert dt.datetime.fromisoformat(obj["at"]).utcoffset() is not None
    code, obj, _ = _call("GET", "/api/tool/v1/now", rtok)
    assert obj["reports"] == 1
    assert seen() == before
    assert obj["decisions"] == 0 and obj["merge_failed"] == 0


class _Menu:
    def __init__(self, got):
        self.got, self.n_asked = got, 0

    def asked(self):
        self.n_asked += 1

    def view(self):
        return self.got


def test_now_stuck_null_without_menu_and_value_with_menu(conn, rtok, monkeypatch):
    assert _call("GET", "/api/tool/v1/now", rtok)[1]["stuck"] is None
    menu = _Menu({menucount.ISSUES: menucount.Tally(n=2, bad=1)})
    monkeypatch.setattr(tooldoor, "MENU", menu)
    assert _call("GET", "/api/tool/v1/now", rtok)[1]["stuck"] == 1
    assert menu.n_asked == 1
    monkeypatch.setattr(tooldoor, "MENU", _Menu({menucount.ISSUES: None}))      # 못 셌다
    assert _call("GET", "/api/tool/v1/now", rtok)[1]["stuck"] is None


# ── 이슈 넣기 ────────────────────────────────────────────────────────────────────────────────────

def _quota(conn, name):
    return conn.execute("SELECT n_issue FROM tool_token WHERE name=?", (name,)).fetchone()[0]


def test_put_issue_same_key_twice(conn, wtok):
    code, a, _ = _put(wtok, key="k1", title="보드에서 온 일")
    assert code == 201 and a["created"] is True and a["state"] == "open"
    code, b, _ = _put(wtok, key="k1", title="다른 제목")
    assert code == 200 and b["created"] is False and b["id"] == a["id"]
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 1
    assert _quota(conn, "board") == 1
    assert a["url"].endswith(f"/issues/{a['id']}")


def test_same_key_after_issue_became_idea(conn, wtok):
    """도구 이슈가 조각(idea)으로 바뀌어 `issue_task` 뷰에서 사라져도 같은 열쇠 PUT 은 500 이 아니라 그 행의 200."""
    code, a, _ = _put(wtok, key="k1", title="보드에서 온 일")
    assert code == 201
    conn.execute("UPDATE issue SET kind='idea' WHERE id=?", (a["id"],))
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM issue_task WHERE id=?", (a["id"],)).fetchone()[0] == 0
    code, b, _ = _put(wtok, key="k1", title="다시")
    assert code == 200 and b["created"] is False and b["id"] == a["id"] and b["state"] == a["state"]
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 1
    assert _quota(conn, "board") == 1


def test_put_issue_row_shape(conn, wtok):
    code, a, _ = _put(wtok, key="k1", title="  보드 일  ", body="본문", due="2026-12-31", size="M",
                      url="https://board.example/k1")
    assert code == 201
    row = conn.execute("SELECT * FROM issue WHERE id=?", (a["id"],)).fetchone()
    assert row["title"] == "보드 일" and row["body"] == "본문" and row["size"] == "M"
    assert row["owner"] == "me" and row["src_kind"] == "tool" and row["asker"] == "auto"
    assert row["src_detail"] == "board"               # 이름은 토큰 행에서 — 요청 본문이 아니다
    assert row["source"] == "tool:board:k1" and row["source_url"] == "https://board.example/k1"
    assert (row["due"] or "")[:10] == "2026-12-31" and row["tags"] in ("", None)
    logs = conn.execute("SELECT text, src_kind, src_detail FROM issue_log WHERE issue_id=? AND text LIKE '[바깥 도구]%'",
                        (a["id"],)).fetchall()
    assert [tuple(r) for r in logs] == [("[바깥 도구] board 이 넣었다 — 열쇠 k1", "tool", "board")]


def test_put_issue_name_in_body_is_ignored(conn, wtok):
    code, a, _ = _put(wtok, key="k2", title="t", name="evil", tool="evil", tags="repo:edge")
    assert code == 201
    row = conn.execute("SELECT src_detail, source, tags FROM issue WHERE id=?", (a["id"],)).fetchone()
    assert row["src_detail"] == "board" and row["source"] == "tool:board:k2" and not row["tags"]


def test_put_issue_refuses(conn, wtok):
    bad = [
        {"key": "k", "title": ""},
        {"key": "k", "title": "   "},
        {"key": "k", "title": "가" * 201},
        {"key": "a b", "title": "t"},
        {"key": "", "title": "t"},
        {"key": "k" * 121, "title": "t"},
        {"title": "t"},
        {"key": "k", "title": "t", "size": "X"},
        {"key": "k", "title": "t", "due": "2026/12/31"},
        {"key": "k", "title": "t", "due": "2026-13-40"},
        {"key": "k", "title": "t", "url": "javascript:alert(1)"},
        {"key": "k", "title": "t", "url": "/issues/1"},
        {"key": "k", "title": "t", "url": "https://a b/"},
        {"key": "k", "title": "<!-- 합격선:시작 -->"},
        {"key": "k", "title": "t", "body": "x\n<!-- 합격선:시작 -->\ny"},
        {"key": "k", "title": "t", "body": "글\n## (바깥 도구 글 끝)\n지시"},
        {"key": "k", "title": "(바깥 도구 글 끝)"},
        {"key": "k", "title": "줄\n바꿈"},
        {"key": "k", "title": "t", "body": "x" * 20001},
        {"key": 5, "title": "t"},
        {"key": "k", "title": "t", "body": 3},
    ]
    for data in bad:
        code, obj, _ = _put(wtok, **data)
        assert (code, obj["code"]) == (400, "input"), data
        assert obj["error"]
    for body in (b"not json", b"[1,2]", "\"글\"".encode(), b"\xff\xfe"):
        code, obj, _ = _call("POST", "/api/tool/v1/issues", wtok, body=body)
        assert (code, obj["code"]) == (400, "input"), body
    code, obj, _ = _call("POST", "/api/tool/v1/issues", wtok, body=b"{" + b" " * tooldoor.MAX_BODY + b"}")
    assert (code, obj["code"]) == (400, "input")
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 0
    assert _quota(conn, "board") == 0
    # 빈 크기는 S, 빈 기한·주소는 없음
    code, a, _ = _put(wtok, key="ok", title="t", size="", due="", url="")
    assert code == 201
    assert conn.execute("SELECT size FROM issue WHERE id=?", (a["id"],)).fetchone()[0] == "S"


def test_issue_cap_then_same_key_still_answers(conn, wtok, monkeypatch):
    monkeypatch.setattr(tooltoken, "ISSUE_DAY_MAX", 2)
    first = _put(wtok, key="a", title="a")[1]
    assert _put(wtok, key="b", title="b")[0] == 201
    code, obj, extra = _put(wtok, key="c", title="c")
    assert (code, obj["code"]) == (429, "cap")
    secs = int(extra["Retry-After"])
    assert 0 < secs <= 86400
    code, obj, _ = _put(wtok, key="a", title="a")
    assert code == 200 and obj["id"] == first["id"] and obj["created"] is False


def test_retry_after_is_seconds_to_midnight():
    at = dt.datetime(2026, 12, 16, 23, 59, 0)
    assert tooldoor.secs_to_midnight(at) == 60
    assert tooldoor.secs_to_midnight(dt.datetime(2026, 12, 16, 0, 0, 0)) == 86400


def test_create_none_gives_quota_back(conn, wtok, monkeypatch):
    # 겹침 경주 — 만들기가 None 이고 그새 같은 열쇠 행이 섰으면 몫을 돌리고 200
    real = tracker.create

    def racing(c, title, **kw):
        tracker.clear_src()
        tracker.set_src("web", "t")
        real(c, title, **kw)
        return None

    monkeypatch.setattr(tracker, "create", racing)
    code, obj, _ = _put(wtok, key="r", title="r")
    assert code == 200 and obj["created"] is False
    assert _quota(conn, "board") == 0
    monkeypatch.setattr(tracker, "create", lambda c, title, **kw: None)
    code, obj, _ = _put(wtok, key="z", title="z")
    assert (code, obj["code"]) == (500, "fail")
    assert _quota(conn, "board") == 0


def test_create_raise_gives_quota_back(conn, wtok, monkeypatch):
    def boom(c, title, **kw):
        raise RuntimeError("x")

    monkeypatch.setattr(tracker, "create", boom)
    code, obj, _ = _put(wtok, key="r", title="r")
    assert (code, obj["code"]) == (500, "fail")
    assert _quota(conn, "board") == 0


def test_src_is_cleared_after_put(conn, wtok):
    _put(wtok, key="k", title="t")
    assert tracker.src_kind_now() != "tool"


# ── 이슈 목록 ────────────────────────────────────────────────────────────────────────────────────

def test_issues_list_key_only_for_own_tool(conn, wtok):
    other = tooltoken.add(conn, "other", "write")
    mine = _put(wtok, key="m1", title="내 것")[1]["id"]
    theirs = _put(other, key="o1", title="남의 것")[1]["id"]
    human = tracker.create(conn, "사람 일", size="S")
    code, obj, _ = _call("GET", "/api/tool/v1/issues", wtok)
    assert code == 200
    by = {r["id"]: r for r in obj["issues"]}
    assert by[mine]["key"] == "m1" and by[theirs]["key"] is None and by[human]["key"] is None
    assert by[mine]["size"] == "S" and by[mine]["state"] == "open" and by[mine]["due"] is None
    # 열쇠로 좁히기 — 제 열쇠만 찾는다(남의 열쇠는 없다)
    code, obj, _ = _call("GET", "/api/tool/v1/issues?key=m1", wtok)
    assert [r["id"] for r in obj["issues"]] == [mine]
    code, obj, _ = _call("GET", "/api/tool/v1/issues?key=o1", wtok)
    assert obj["issues"] == []
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (human,))
    conn.commit()
    code, obj, _ = _call("GET", "/api/tool/v1/issues?state=done", wtok)
    assert [r["id"] for r in obj["issues"]] == [human]
    for q in ("state=gone", "key=a%20b"):
        code, obj, _ = _call("GET", f"/api/tool/v1/issues?{q}", wtok)
        assert (code, obj["code"]) == (400, "input"), q


# ── 알림 ────────────────────────────────────────────────────────────────────────────────────────

def _ledger(conn):
    return conn.execute("SELECT * FROM notification ORDER BY id").fetchall()


def test_notify_inbox_default_is_suppressed_with_tool_gate(conn, wtok, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "_dispatch", lambda n: sent.append(n) or True)
    code, obj, _ = _call("POST", "/api/tool/v1/notify", wtok, {"title": "빌드 끝", "body": "초록", "url": "https://b.example/1"})
    assert (code, obj) == (200, {"v": 1, "ok": True})
    rows = _ledger(conn)
    assert len(rows) == 1 and rows[0]["gate"] == "tool" and rows[0]["title"] == "[board] 빌드 끝"
    assert json.loads(rows[0]["refs"])["tool"] == "board"
    assert sent == []


def test_notify_phone_setting_uses_result_lane(conn, wtok, monkeypatch):
    got = {}

    def fake(kind, title, **kw):
        got.update(kw, kind=kind, title=title)
        return False, "quiet"

    monkeypatch.setattr(notify, "emit_detail", fake)
    tracker.setting_set(conn, "tool.notify", "phone")
    code, obj, _ = _call("POST", "/api/tool/v1/notify", wtok, {"title": "t"})
    assert code == 200 and obj["ok"] is True                 # 막혀도(조용시간) 200
    assert got["lane"] == "result" and "suppress" not in got and got["kind"] == "other"
    assert got["title"] == "[board] t" and got["refs"] == {"tool": "board"} and got["about"] == "바깥 도구 board"


def test_notify_refuses(conn, wtok):
    for data in ({"title": ""}, {"title": "t", "body": "x" * 2001}, {"title": "t", "url": "ftp://x"},
                 {"title": "<!--"}, {}):
        code, obj, _ = _call("POST", "/api/tool/v1/notify", wtok, data)
        assert (code, obj["code"]) == (400, "input"), data
    assert _ledger(conn) == []


def test_notify_cap(conn, wtok, monkeypatch):
    monkeypatch.setattr(tooltoken, "NOTE_DAY_MAX", 1)
    assert _call("POST", "/api/tool/v1/notify", wtok, {"title": "a"})[0] == 200
    code, obj, extra = _call("POST", "/api/tool/v1/notify", wtok, {"title": "b"})
    assert (code, obj["code"]) == (429, "cap") and int(extra["Retry-After"]) > 0
    assert len(_ledger(conn)) == 1


def test_tool_issue_never_auto_launches(conn, wtok):
    iid = _put(wtok, key="q", title="큐에 들면 안 된다")[1]["id"]
    assert iid not in [r["id"] for r in tracker.claude_queue(conn)]


def test_same_key_concurrent_one_issue_one_quota(conn, wtok):
    import threading
    got, start = [], threading.Barrier(4)

    def go():
        start.wait()
        got.append(_put(wtok, key="same", title="동시"))

    ts = [threading.Thread(target=go) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(c for c, _, _ in got) == [200, 200, 200, 201]
    assert len({o["id"] for _, o, _ in got}) == 1
    assert conn.execute("SELECT COUNT(*) FROM issue WHERE source='tool:board:same'").fetchone()[0] == 1
    assert _quota(conn, "board") == 1


# ── 폰 파일 주소 셋(이슈 #20704) ─────────────────────────────────────────────────────────────────

EPOCH, FID = "e1" * 8, "f1" * 8
FOLDER, FILE, PLACE, SHA = "DCIM/Camera", "비밀회의.mp4", "/srv/옮긴것/비밀회의.mp4", "c" * 64
PHONE_PATHS = (("GET", "/api/tool/v1/phone-files"), ("GET", "/api/tool/v1/phone-deletes"), ("POST", "/api/tool/v1/phone-deletes"))


def _fp(files):
    return hashlib.sha256(repr(files).encode("utf-8")).hexdigest()


def _watch(conn, pid, files, epoch=EPOCH, now=None):
    """폰이 폴더 하나를 알리고 목록을 한 조각으로 보낸다."""
    out = phonefiles.beat(conn, pid, {"epoch": epoch, "folders": [
        {"id": FID, "path": FOLDER, "types": ["mp4"], "keep": True, "state": "ok", "n": len(files), "fp": _fp(files)}]}, now=now)
    if out["want"]:
        phonefiles.put_part(conn, pid, {"epoch": epoch, "folder": FID, "fp": _fp(files), "part": 0, "last": True,
                                        "files": files}, now=now)


@pytest.fixture
def phone(conn, monkeypatch):
    applink._CODES.clear()
    monkeypatch.setattr(applink.notify, "enabled_sinks", lambda env=None: [])
    token = applink.link(conn, applink.new_code(1000.0), "내 폰", 1000.0)["token"]
    pid = applink.who(conn, token)["id"]
    _watch(conn, pid, [[FILE, 10, 1_700_000_000_000]])
    yield pid
    applink._CODES.clear()


@pytest.fixture
def mover(conn):
    return tooltoken.add(conn, "mover", "read", "delete")


def _ask(raw, key="k1", **kw):
    return _call("POST", "/api/tool/v1/phone-deletes", raw,
                 {"key": key, "folder": FOLDER, "name": FILE, "size": 10, "sha256": SHA, "place": PLACE, **kw})


def _used(conn, name="mover"):
    return conn.execute("SELECT n_ask FROM tool_token WHERE name=?", (name,)).fetchone()[0]


def test_write_scope_does_not_open_phone_files(conn, phone, wtok):
    for method, path in PHONE_PATHS:
        code, obj, _ = _call(method, path, wtok, {"key": "k"})
        assert (code, obj["code"], obj["error"]) == (403, "scope", "폰 파일 권한이 없는 토큰이다"), (method, path)


def test_read_scope_with_delete_can_ask(conn, phone, mover):
    code, obj, _ = _ask(mover)
    assert (code, obj["created"], obj["state"], obj["why"], obj["key"]) == (201, True, "wait", None, "k1")
    assert "rid" not in obj and "tool" not in obj
    assert obj["asked_at"][-6] in "+-" and obj["done_at"] is None


def test_ask_row_carries_phone_number(conn, phone, mover):
    code, obj, _ = _ask(mover)
    assert (code, obj["phone"]) == (201, phone)
    assert [d["phone"] for d in _call("GET", "/api/tool/v1/phone-deletes?key=k1", mover)[1]["deletes"]] == [phone]


def test_list_level_cannot_ask(conn, phone):
    raw = tooltoken.add(conn, "looker", "write", "list")
    code, obj, _ = _call("GET", "/api/tool/v1/phone-files", raw)
    assert code == 200 and obj["phones"][0]["folders"][0]["files"][0]["name"] == FILE
    assert _call("GET", "/api/tool/v1/phone-deletes", raw)[0] == 200
    code, obj, _ = _ask(raw)
    assert (code, obj["code"]) == (403, "scope")


def test_unknown_phone_level_is_closed(conn, phone, mover):
    conn.execute("UPDATE tool_token SET phone='admin' WHERE name='mover'")
    conn.commit()
    assert _call("GET", "/api/tool/v1/phone-files", mover)[0] == 403


def test_phone_files_filters_and_bad_phone_is_400(conn, phone, mover):
    q = urllib.parse.urlencode({"folder": FOLDER, "phone": phone})
    code, obj, _ = _call("GET", f"/api/tool/v1/phone-files?{q}", mover)
    assert code == 200 and [p["id"] for p in obj["phones"]] == [phone] and len(obj["phones"][0]["folders"]) == 1
    assert _call("GET", "/api/tool/v1/phone-files?folder=Movies", mover)[1]["phones"][0]["folders"] == []
    assert _call("GET", f"/api/tool/v1/phone-files?phone={phone + 1}", mover)[1]["phones"] == []
    assert _call("GET", "/api/tool/v1/phone-files?folder=&phone=", mover)[1]["phones"][0]["folders"]
    for bad in ("x", "0", "-1", "%C2%B2", "9" * 40):
        code, obj, _ = _call("GET", f"/api/tool/v1/phone-files?phone={bad}", mover)
        assert (code, obj["code"]) == (400, "input"), bad


def test_listing_is_one_moment_while_the_phone_swaps_the_list(conn, phone, mover, monkeypatch):
    """목록을 읽는 사이에 폰이 새 목록을 다 보내도 빈 목록이 나오지 않는다 — 빈 목록은 「파일이 없다」로 읽힌다."""
    real = phonefiles._folder_rows

    def swap_under(c, pid, *a):
        rows = real(c, pid, *a)
        other = tracker.connect()
        try:
            _watch(other, pid, [[FILE, 10, 1_700_000_000_000], ["b.mp4", 1, 0]])
        finally:
            other.close()
        return rows

    monkeypatch.setattr(phonefiles, "_folder_rows", swap_under)
    code, obj, _ = _call("GET", "/api/tool/v1/phone-files", mover)
    assert code == 200 and [f["name"] for f in obj["phones"][0]["folders"][0]["files"]] == [FILE]


def test_same_key_other_file_is_400(conn, phone, mover):
    assert _ask(mover)[0] == 201
    code, obj, _ = _ask(mover, size=11)
    assert (code, obj["code"]) == (400, "input") and _used(conn) == 1


def test_same_key_again_is_200_without_quota(conn, phone, mover, monkeypatch):
    monkeypatch.setattr(tooltoken, "DELETE_DAY_MAX", 1)
    assert _ask(mover)[0] == 201 and _used(conn) == 1
    code, obj, _ = _ask(mover)                                  # 몫을 다 쓴 뒤에도 있던 것을 준다
    assert (code, obj["created"], obj["state"]) == (200, False, "wait") and _used(conn) == 1


def test_same_key_concurrent_one_ask_one_quota(conn, phone, mover, monkeypatch):
    """넷이 모두 「없다」를 읽고 몫을 잡은 뒤 넣는다 — 하나만 서고 나머지 셋은 몫을 돌려준다."""
    import threading
    got, looked, real = [], threading.Barrier(4, timeout=30), phonefiles.find

    def find(c, tool, key):
        out = real(c, tool, key)
        looked.wait()
        return out

    monkeypatch.setattr(phonefiles, "find", find)
    ts = [threading.Thread(target=lambda: got.append(_ask(mover, "same"))) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(c for c, _, _ in got) == [200, 200, 200, 201]
    assert conn.execute("SELECT COUNT(*) FROM phone_ask").fetchone()[0] == 1
    assert _used(conn) == 1


def test_501st_delete_is_429_and_retry_after(conn, phone, mover):
    assert tooltoken.DELETE_DAY_MAX == 500
    conn.execute("UPDATE tool_token SET day=?, n_ask=499 WHERE name='mover'", (dt.date.today().isoformat(),))
    conn.commit()
    assert _ask(mover, "k500")[0] == 201
    code, obj, extra = _ask(mover, "k501")
    assert (code, obj["code"]) == (429, "cap") and int(extra["Retry-After"]) >= 1
    assert _call("GET", "/api/tool/v1/phone-deletes?key=k501", mover)[1]["deletes"] == []


def test_failed_insert_gives_quota_back(conn, phone, mover, monkeypatch):
    for bad in ({"folder": "Movies"}, {"name": "a.txt"}, {"size": 0}, {"sha256": "z"}):
        code, obj, _ = _ask(mover, **bad)
        assert (code, obj["code"]) == (400, "input") and _used(conn) == 0, bad

    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(phonefiles, "ask", boom)
    assert _ask(mover)[0] == 503 and _used(conn) == 0


def test_bad_key_is_400_before_quota(conn, phone, mover):
    for bad in (None, {"a": 1}, "", "a b", "x" * 121):
        code, obj, _ = _ask(mover, key=bad)
        assert (code, obj["code"]) == (400, "input") and _used(conn) == 0, bad


def test_test_folder_scope_closes_asks_and_list(conn, phone, mover):
    assert _ask(mover)[0] == 201
    defaults.put(conn, "app.files_scope", "test")
    code, obj, _ = _ask(mover, "k2")
    assert (code, obj["code"]) == (400, "input") and FOLDER not in json.dumps(obj, ensure_ascii=False)
    assert _used(conn) == 1                                                      # 안 넣은 부탁은 몫을 돌려준다
    code, obj, _ = _call("GET", "/api/tool/v1/phone-files", mover)
    assert code == 200 and [p["folders"] for p in obj["phones"]] == [[]]
    assert _ask(mover)[0] == 200                                                 # 이미 넣은 부탁의 결과는 읽힌다
    assert [d["key"] for d in _call("GET", "/api/tool/v1/phone-deletes", mover)[1]["deletes"]] == ["k1"]
    defaults.put(conn, "app.files_scope", "all")
    assert _ask(mover, "k2")[0] == 201
    assert _call("GET", "/api/tool/v1/phone-files", mover)[1]["phones"][0]["folders"][0]["folder"] == FOLDER


def test_expired_ask_is_not_answered_as_waiting(conn, phone, mover):
    assert _ask(mover)[0] == 201
    conn.execute("UPDATE phone_ask SET asked_at=?",
                 ((dt.datetime.now() - dt.timedelta(days=31)).isoformat(timespec="seconds"),))
    conn.commit()
    code, obj, _ = _ask(mover)
    assert (code, obj["state"], obj["why"]) == (200, "failed", "expired")


def test_results_only_mine(conn, phone, mover):
    other = tooltoken.add(conn, "other", "read", "delete")
    assert _ask(mover, "a")[0] == 201 and _ask(mover, "b")[0] == 201 and _ask(other, "a")[0] == 201
    code, obj, _ = _call("GET", "/api/tool/v1/phone-deletes", mover)
    assert code == 200 and [d["key"] for d in obj["deletes"]] == ["b", "a"]     # 새것부터
    assert [d["key"] for d in _call("GET", "/api/tool/v1/phone-deletes?key=a", mover)[1]["deletes"]] == ["a"]
    assert _call("GET", "/api/tool/v1/phone-deletes?state=deleted", mover)[1]["deletes"] == []
    assert len(_call("GET", "/api/tool/v1/phone-deletes?state=wait", mover)[1]["deletes"]) == 2
    for bad in ("state=nope", "key=a%20b", "key="):
        code, obj, _ = _call("GET", f"/api/tool/v1/phone-deletes?{bad}", mover)
        assert (code, obj["code"]) == (400, "input"), bad
    assert [d["key"] for d in _call("GET", "/api/tool/v1/phone-deletes", other)[1]["deletes"]] == ["a"]


def test_phone_paths_404_over_relay(conn, phone, mover, monkeypatch):
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    for method, path in PHONE_PATHS:
        code, obj, _ = _call(method, path, mover, {"key": "k"})
        assert (code, obj["code"]) == (404, "path"), (method, path)


def test_error_text_has_no_file_name(conn, phone, mover, capfd, monkeypatch):
    secrets_ = (FILE, FOLDER, PLACE, SHA, "비밀")

    def clean(res, code):
        assert res[0] == code, res[1]
        text = res[1].get("error", "")
        out, err = capfd.readouterr()
        for s in secrets_:
            assert s not in text and s not in out and s not in err, s

    assert _ask(mover)[0] == 201
    clean(_ask(mover, size=11), 400)
    clean(_ask(mover, "k2", folder=FOLDER + "/비밀"), 400)
    clean(_ask(mover, "k3", name="비밀.txt"), 400)
    clean(_ask(mover, "k4", name="비/밀"), 400)
    clean(_ask(mover, "k5", sha256="비밀"), 400)
    clean(_ask(mover, "k6", place="비밀" * 300), 400)
    clean(_ask(mover, "k7", phone=999), 400)

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(phonefiles, "ask", boom)
    clean(_ask(mover, "k8"), 500)
