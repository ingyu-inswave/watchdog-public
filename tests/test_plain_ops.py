"""대화 하나에 하는 동작 길 `POST /talk/<번호>/<동작>`(이슈 #20544 판 1 Task 9) — 이름·보관·고정·읽음.

이슈로 바꾸기와 되돌리기(`promote`·`unpromote`)는 tests/test_plain_promote.py 가 잰다. 화면 쪽 판단은 tests/test_plainops_js.py 다."""
import datetime as dt
import json
import urllib.error
import urllib.parse
import urllib.request

import pytest

import console
import issues
import plainchat
import plainlist
import teampromote
import test_plainlist as T
import tracker
from helpers import LiveConsole

OPS = ("rename", "archive", "unarchive", "pin", "unpin", "seen")


@pytest.fixture
def agents(monkeypatch):
    """발사 직전 세션 목록의 대역 — `agents[…]` 에 산 세션을 넣는다. 부른 수는 `agents.calls`."""
    class A(dict):
        calls = 0
    a = A()

    def fake():
        a.calls += 1
        return dict(a)
    monkeypatch.setattr(issues, "_launch_agents", fake)
    return a


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(plainchat, "_rules", lambda: teampromote._secret_rules(values=[]))


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def web(monkeypatch, agents):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    with LiveConsole() as c:
        yield c


def _post(web, iid, op, token="tok", **fields):
    req = urllib.request.Request(f"{web.base}/talk/{iid}/{op}", method="POST",
                                 data=urllib.parse.urlencode({"token": token, **fields}).encode())
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _ago(**kw):
    return dt.datetime.now().replace(microsecond=0) - dt.timedelta(**kw)


@pytest.mark.parametrize("op", OPS)
def test_token_and_number_are_checked(conn, web, op):
    iid, _sid = T._chat(conn, rows=())
    plain = tracker.create(conn, "보통 이슈", size="S")
    before = plainchat.get(conn, iid)
    code, obj = _post(web, iid, op, token="bad", title="새 이름")
    assert (code, obj["ok"]) == (403, False)
    assert plainchat.get(conn, iid) == before
    for n in (plain, 99999):
        code, obj = _post(web, n, op, title="새 이름")
        assert (code, obj["ok"], obj["error"]) == (404, False, "없는 대화다")
    assert tracker.get(conn, plain)["title"] == "보통 이슈"


def test_rename(conn, web):
    iid, _sid = T._chat(conn, rows=())
    assert _post(web, iid, "rename", title="  새 이름 ") == (200, {"ok": True, "id": iid, "title": "새 이름"})
    assert plainchat.get(conn, iid)["title"] == "새 이름"
    assert _post(web, iid, "rename", title="  ") == (400, {"ok": False, "error": "이름이 비었다"})
    plainchat.promote(conn, iid, "이슈 제목")
    code, obj = _post(web, iid, "rename", title="또")
    assert code == 409 and obj["error"] == "이슈가 된 대화는 이슈 화면에서 이름을 고친다"
    assert plainchat.get(conn, iid)["title"] == "이슈 제목"


def test_pin_and_unpin(conn, web):
    iid, _sid = T._chat(conn, rows=())
    for _twice in range(2):
        assert _post(web, iid, "pin") == (200, {"ok": True, "id": iid})
        assert plainchat.get(conn, iid)["pinned_at"]
    for _twice in range(2):
        assert _post(web, iid, "unpin")[0] == 200
        assert plainchat.get(conn, iid)["pinned_at"] == ""


def test_archive_and_back(conn, web):
    iid, _sid = T._chat(conn, at=_ago(hours=1))
    for _twice in range(2):
        assert _post(web, iid, "archive") == (200, {"ok": True, "id": iid, "undo_sec": plainchat.UNDO_SEC})
        assert plainchat.get(conn, iid)["archived_at"]
    for _twice in range(2):
        assert _post(web, iid, "unarchive")[0] == 200
        assert plainchat.get(conn, iid)["archived_at"] == ""


@pytest.mark.parametrize("cols, word", [({"turn": "work"}, "일하는 중이거나"), ({"turn": "wait"}, "일하는 중이거나"),
                                        ({"hold_at": "2026-12-18T09:00:00"}, "보내려고 기다리는 글")])
def test_archive_is_refused_while_busy_or_holding(conn, web, cols, word):
    iid, _sid = T._chat(conn, at=_ago(hours=1), rows=(), **{"turn_at": T._loc(_ago(minutes=1)), **cols})
    code, obj = _post(web, iid, "archive")
    assert code == 409 and not obj["ok"] and word in obj["error"]
    assert plainchat.get(conn, iid)["archived_at"] == ""


def test_archive_reads_the_record_before_it_judges(conn, web):
    """담아 둔 턴은 늦을 수 있다 — 방금 답을 마친 대화는 보관되고, 방금 다시 일하기 시작한 대화는 안 된다."""
    at = _ago(hours=1)
    done, _ = T._chat(conn, at=at, turn="work", turn_at=T._loc(at))
    assert _post(web, done, "archive")[0] == 200
    now = _ago(seconds=5)
    busy, sid = T._chat(conn, at=at, rows=T._turn("일", at))
    plainlist.refresh(conn, agents={})
    assert plainchat.get(conn, busy)["turn"] == "done"
    T._write(sid, [*T._turn("일", at), *T._turn("둘", now, say="", end=False)], now)
    code, obj = _post(web, busy, "archive")
    assert code == 409 and "일하는 중이거나" in obj["error"]


def test_archive_asks_for_sessions_only_when_needed(conn, web, agents):
    """보관한 대화를 또 보관하거나 없는 번호면 세션 목록을 묻지 않는다(묻는 데 0.3~0.5초)."""
    iid, _sid = T._chat(conn, at=_ago(hours=1), archived_at="2026-12-18T09:00:00")
    assert _post(web, iid, "archive")[0] == 200
    assert _post(web, 99999, "archive")[0] == 404
    assert agents.calls == 0


def test_seen_clears_the_new_answer_mark_until_the_next_answer(conn, web):
    at = _ago(minutes=10)
    iid, sid = T._chat(conn, at=at)

    def state():
        page = plainlist.build(conn, scope=None, agents={})
        return next(r.state for _n, rows in page.groups for r in rows if r.id == iid)
    assert state() == "new"
    assert _post(web, iid, "seen") == (200, {"ok": True, "id": iid})
    assert state() == ""
    # 읽은 뒤의 새 답은 다시 선다
    later = dt.datetime.now().replace(microsecond=0) + dt.timedelta(seconds=2)
    T._write(sid, [*T._turn("일", at), *T._turn("둘", later, say="새 답")], later)
    assert state() == "new"
