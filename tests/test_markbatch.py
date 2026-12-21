"""보낼 마크 묶음(`markbatch.py`, 이슈 #20442) — 담기, 유예와 조용한 시간, 담당자에게 한 번 보내기, 재기동과 겹침.

시각은 `add`·`act`·`tick` 의 인자로 준다. 팀원 콘솔은 `test_screensend_team` 의 픽스처이고 팀 서버는 받은 칸을 되돌려 주는 가짜(`Server`)이거나
끝에서 끝 하나는 하위 프로세스로 띄운 시험 서버다. 상태는 파일에만 있어서 `tick` 을 다시 부르는 것이 곧 다시 뜬 콘솔이다.
"""
import json
import os
import re
import sqlite3
import stat
import threading
import time

import pytest

import defaults
import inbox
import markbatch
import markreq
import newissue
import teamapi
import teamsync
import tracker
from helpers import LiveConsole
from test_newissue_2344 import _json as _send
from test_screensend_team import (SERVER_FILE, _keeper, _pull, _rows, _self_repo, member, srv, team)  # noqa: F401 — 픽스처
from test_team_create import _server_issue

JPG = b"\xff\xd8\xff\xe0JPEG"
QUIET = 300


@pytest.fixture
def now():
    return time.time()


class Server:
    """팀 서버 대신 — 이슈를 번호 150 부터 만들고 받은 칸을 그대로 되돌린다. `issue`·`file` 에 (코드, 답)을 넣으면 그 답을 낸다."""

    def __init__(self, monkeypatch):
        self.made, self.files, self.issue, self.file = [], [], None, None
        monkeypatch.setattr(teamapi, "call", self._call)

    def _call(self, method, path, *, json=None, data=None, query=None, **_kw):
        import json as _j
        if (method, path) == ("POST", "/issues"):
            if self.issue:
                return (*self.issue, {})
            req = json if isinstance(json, dict) else _j.loads(data if json is None else json)
            self.made.append(req)
            row = {**{k: v for k, v in req["fields"].items()}, "src_kind": req["src"]["kind"], "src_detail": req["src"]["detail"]}
            at = tracker._now()
            return 201, {"issue": _server_issue(**{**row, "id": 149 + len(self.made), "created": at, "updated": at})}, {}
        m = re.fullmatch(r"/issues/(\d+)/files", path)
        if method == "POST" and m:
            if self.file:
                return (*self.file, {})
            self.files.append((int(m[1]), query["name"]))
            return 201, {"file": {**SERVER_FILE, "id": 699 + len(self.files), "issue_id": int(m[1]), "name": query["name"]}}, {}
        return 0, {"error": "net"}, {}


@pytest.fixture
def server(member, monkeypatch):  # noqa: F811
    return Server(monkeypatch)


def _key(n):
    return f"mark{n:06d}"


def _payload(memo, **kw):
    return json.dumps({"memo": memo, "path": "/issues?view=made", "title": "이슈", "selector": "div.rows > a", "excerpt": "누른 글",
                       "vw": 1280, "vh": 900, "rect": {"x": 1, "y": 2, "w": 30, "h": 40}, **kw}, ensure_ascii=False)


def _add(now, n, memo=None, pic=JPG, form=None, **kw):
    f = {"key": [_key(n)], "payload": [_payload(memo or f"메모 {n}", **kw)], "nopic": [""], "masked": ["0"], **(form or {})}
    return markbatch.add(f, [{"name": "pic", "filename": "a.jpg", "data": pic}] if pic is not None else [], now)


def _ok(got):
    assert got[0] == 200, got
    return got[1]


def _op(now, op, key=""):
    return markbatch.act({"op": [op], "key": [key]}, now)


def _pics():
    return sorted(f for f in os.listdir(markbatch._dir()) if f.endswith(".jpg"))


def _ideas(conn):
    g = inbox.open_mark_group(conn)
    return [r["title"] for r in tracker.list_ideas(conn, parent_id=g["id"])] if g else []


# ── 때 ─────────────────────────────────────────────────────────────────────

def test_hand_send_waits_ten_seconds_then_goes_once(member, server, now):  # noqa: F811
    _ok(_add(now, 1, "글자가 작다\n둘째 줄"))
    st = _ok(_add(now, 2))
    assert (st["state"], st["n"], st["keeper"], st["due"]) == ("wait", 2, "bob", now + QUIET)
    st = _ok(_op(now, "send"))
    assert (st["state"], st["due"]) == ("grace", now + 10)
    assert _ok(_op(now + 5, "send"))["due"] == now + 10                  # 두 번 눌러도 다시 안 센다
    assert markbatch.tick(now + 9) == now + 10 and server.made == []
    assert markbatch.tick(now + 10) is None
    (req,) = server.made
    assert (req["fields"]["title"], req["fields"]["assignee"]) == ("2곳 · 글자가 작다", "bob")
    assert (req["src"]["kind"], req["src"]["detail"]) == tracker.MARK_SEND_SRC
    marks = markreq.parse(req["fields"]["body"])
    assert [m["memo"] for m in marks] == ["글자가 작다\n둘째 줄", "메모 2"] and marks[0]["rect"] == (1, 2, 30, 40)
    assert server.files == [(150, m["pic"]) for m in marks] and len({m["pic"] for m in marks}) == 2
    assert [f["name"] for f in tracker.files_for(member, 150)][::-1] == [m["pic"] for m in marks]
    assert _pics() == []                                                # 간 그림은 안 남는다
    st = markbatch.status(now + 11)
    assert (st["state"], st["n"], st["note"]["kind"], st["note"]["issue"], st["note"]["n"]) == ("idle", 0, "sent", 150, 2)
    assert markbatch.status(now + 80)["note"] is None
    markbatch.tick(now + 1000)
    assert len(server.made) == 1


def test_quiet_five_minutes_sends_without_grace(server, now):
    _ok(_add(now, 1))
    assert markbatch.status(now)["due_text"] == time.strftime("%H:%M", time.localtime(now + QUIET))
    assert markbatch.tick(now + QUIET - 1) == now + QUIET and server.made == []
    markbatch.tick(now + QUIET)
    assert [r["fields"]["title"] for r in server.made] == ["메모 1"]


def test_adding_restarts_the_clock(member, server, now):  # noqa: F811
    _ok(_add(now, 1))
    tracker.setting_set(member, "mark.quiet", "10")
    assert _ok(_add(now + 200, 2))["due"] == now + 200 + 600             # 담을 때의 설정으로 센다
    tracker.setting_set(member, "mark.quiet", "1")
    assert _ok(_op(now + 210, "release"))["due"] == now + 210 + 600      # 이미 담은 묶음의 시각은 안 바뀐다
    markbatch.tick(now + QUIET)
    assert server.made == []


def test_open_memo_box_holds_it(server, now):
    assert defaults.bounds("mark.quiet")[0] * 60 >= 60                   # `hold` 60초가 유효한 근거
    _ok(_add(now, 1))
    _ok(_op(now + 290, "hold"))
    markbatch.tick(now + QUIET)
    markbatch.tick(now + 290 + 60)
    assert server.made == []
    assert _ok(_op(now + 360, "release"))["due"] == now + 360 + QUIET
    _ok(_op(now + 400, "hold"))                                          # 끊겼다 — 마지막 신호에서 조용한 시간
    assert markbatch.tick(now + 400 + QUIET - 1) == now + 400 + QUIET and server.made == []
    markbatch.tick(now + 400 + QUIET)
    assert len(server.made) == 1


def test_a_memo_box_in_another_tab_does_not_stop_a_send(server, now):
    _ok(_add(now, 1))
    _ok(_op(now, "send"))
    for op in ("hold", "release"):
        assert _ok(_op(now + 3, op))["due"] == now + 10
    markbatch.tick(now + 10)
    assert len(server.made) == 1


# ── 되돌리기와 빼기 ───────────────────────────────────────────────────────────

def test_undo_brings_everything_back(server, now):
    _ok(_add(now, 1))
    _ok(_add(now, 2))
    _ok(_op(now, "send"))
    st = _ok(_op(now + 9, "undo"))
    assert (st["state"], st["n"], st["due"]) == ("wait", 2, now + 9 + QUIET) and len(_pics()) == 2
    markbatch.tick(now + 10)
    assert server.made == []
    code, r = _op(now + 11, "undo")
    assert code == 409 and r["error"] and r["batch"]["state"] == "wait"


def test_adding_during_grace_stops_the_send(server, now):
    _ok(_add(now, 1))
    _ok(_op(now, "send"))
    st = _ok(_add(now + 5, 2))
    assert (st["state"], st["n"], st["due"]) == ("wait", 2, now + 5 + QUIET)
    markbatch.tick(now + 10)
    assert server.made == []


def test_undo_after_sending_started_is_refused(member, server, now, monkeypatch):  # noqa: F811
    """부르는 도중(잠금 밖)에 누르고 담고 뺀다 — 가는 묶음은 안 바뀌고 새 마크는 새 묶음이다."""
    _ok(_add(now, 1))
    _ok(_add(now, 2))
    _ok(_op(now, "drop", _key(2)))
    _ok(_op(now + 1, "undrop", _key(2)))
    _ok(_add(now + 8, 3))
    _ok(_op(now + 9, "drop", _key(3)))                                   # 보낼 때 아직 되돌릴 수 있는 마크
    _ok(_op(now + 8, "send"))
    real, seen = newissue._to_keeper, {}

    def slow(*a, **kw):
        def use():
            t = now + 18
            seen["undo"] = _op(t, "undo")
            seen["drop"] = _op(t, "drop", _key(1))
            seen["state"] = markbatch.status(t)["state"]
            seen["pic"] = markbatch.picture(_key(1))
            seen["again"] = _op(t, "send")                               # 보낼 것은 이미 가고 있다
            seen["undrop"] = _op(t, "undrop", _key(3))
            seen["add"] = _add(t, 4)
            seen["late"] = _add(t, 1)                                    # 가는 중인 마크를 탭이 늦게 되보냈다
        th = threading.Thread(target=use)                                # 다른 요청 스레드 — 잠금을 쥔 채 부르면 여기서 멈춘다
        th.start()
        th.join(10)
        assert not th.is_alive()
        return real(*a, **kw)
    monkeypatch.setattr(newissue, "_to_keeper", slow)
    assert markbatch.tick(now + 18) == now + 18 + QUIET
    assert (seen["undo"][0], seen["drop"][0], seen["state"], seen["pic"], seen["again"][0]) == (409, 409, "sending", JPG, 200)
    assert seen["undo"][1]["batch"]["state"] == "sending"
    assert (seen["undrop"][0], seen["add"][1]["n"], seen["late"][1]["n"]) == (200, 2, 2)
    (req,) = server.made
    assert [m["memo"] for m in markreq.parse(req["fields"]["body"])] == ["메모 1", "메모 2"]
    st = markbatch.status(now + 18)
    assert ([m["key"] for m in st["marks"]], st["note"]["kind"]) == ([_key(3), _key(4)], "sent")
    assert _pics() == [_key(3) + ".jpg", _key(4) + ".jpg"]


def test_closing_a_note_while_sending_closes_only_that_one(server, now, monkeypatch):
    _ok(_add(now, 1))
    markbatch.tick(now + QUIET)
    old = markbatch.status(now + QUIET)["note"]
    _ok(_add(now + QUIET, 2))
    _ok(_op(now + QUIET, "send"))
    real = newissue._to_keeper
    monkeypatch.setattr(newissue, "_to_keeper", lambda *a, **kw: (_op(now + QUIET + 10, "hush", old["id"]), real(*a, **kw))[1])
    markbatch.tick(now + QUIET + 10)
    note = markbatch.status(now + QUIET + 10)["note"]
    assert note["issue"] == 151 and note["id"] != old["id"]
    assert _ok(_op(now + QUIET + 11, "hush", old["id"]))["note"] == note     # 옛 알림을 늦게 닫아도 새 알림은 남는다
    assert _ok(_op(now + QUIET + 11, "hush"))["note"] is None


def test_drop_undrop_dropall(server, now):
    _ok(_add(now, 1))
    _ok(_add(now, 2))
    st = _ok(_op(now + 1, "drop", _key(1)))
    assert (st["n"], st["due"], [m["gone"] for m in st["marks"]]) == (1, now + QUIET, [True, False])
    assert len(_pics()) == 2
    assert _ok(_op(now + 5, "drop", _key(1)))["marks"][0]["gone"]        # 또 빼도 10초를 다시 안 센다
    assert _ok(_op(now + 10, "undrop", _key(1)))["n"] == 2
    _ok(_op(now + 10, "drop", _key(1)))
    assert markbatch.tick(now + 19) == now + 20 and len(_pics()) == 2
    markbatch.tick(now + 20)
    assert _pics() == [_key(2) + ".jpg"] and _op(now + 20, "undrop", _key(1))[0] == 409
    assert _ok(_add(now + 21, 1))["n"] == 1                              # 뺀 마크를 탭이 늦게 되보냈다 — 되살아나지 않는다
    st = _ok(_op(now + 30, "dropall"))
    assert (st["state"], st["n"], st["due"], len(st["marks"])) == ("idle", 0, None, 1)
    assert _op(now + 31, "send")[0] == 409
    st = _ok(_op(now + 35, "undrop", _key(2)))
    assert (st["state"], st["due"]) == ("wait", now + 35 + QUIET)
    _ok(_op(now + 36, "send"))
    assert _ok(_op(now + 37, "dropall"))["state"] == "idle"              # 유예 중에 다 뺐다
    markbatch.tick(now + 1000)
    assert server.made == [] and _pics() == []


def test_same_key_twice_is_one_mark(server, now):
    _ok(_add(now, 1))
    _ok(_op(now, "send"))
    st = _ok(_add(now + 3, 1))                                           # 같은 것의 되보내기는 보내기를 안 멈춘다
    assert (st["state"], st["n"], st["due"]) == ("grace", 1, now + 10)
    st = _ok(_add(now + 4, 1, "고친 메모", pic=None, form={"nopic": ["user"]}))     # 답을 못 받은 상자에서 메모를 고치고 그림을 뺐다
    assert (st["state"], st["n"], st["marks"][0]["memo"], st["marks"][0]["pic"]) == ("wait", 1, "고친 메모", False)
    assert _pics() == [] and markbatch.picture(_key(1)) is None
    markbatch.tick(now + 4 + QUIET)
    assert _ok(_add(now + 400, 1))["n"] == 0 and len(server.made) == 1   # 이미 간 열쇠


def test_two_tabs_at_once(server, now):
    ts = [threading.Thread(target=_add, args=(now, k % 4)) for k in range(16)]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    st = markbatch.status(now)
    assert sorted(m["key"] for m in st["marks"]) == [_key(k) for k in range(4)] and len(_pics()) == 4


def test_twentieth_mark_fills_it(server, now):
    for k in range(20):
        st = _ok(_add(now, k))
        assert st["full"] is (k == 19)
    code, r = _add(now, 20)
    assert code == 409 and "20" in r["error"] and r["batch"]["n"] == 20
    _ok(_op(now, "drop", _key(0)))
    _ok(_add(now, 21))
    assert _op(now, "undrop", _key(0))[0] == 409
    markbatch.tick(now + QUIET)
    assert len(server.files) == 20 and markreq.parse(server.made[0]["fields"]["body"])[19]["memo"] == "메모 21"


# ── 재기동과 실패 ─────────────────────────────────────────────────────────────

def test_restart_while_sending_makes_one_issue(member, server, now, monkeypatch):  # noqa: F811
    """이슈가 생긴 뒤 끊겼다 — 다시 뜬 콘솔이 10분 넘게 지나 불러도 같은 이슈이고, 못 붙인 그림은 그때 붙는다."""
    _ok(_add(now, 1))
    real = newissue._keep_pictures

    def die(*a):
        raise SystemExit                                                 # 프로세스가 죽은 것과 같다 — 뒤 줄이 하나도 안 돈다
    monkeypatch.setattr(newissue, "_keep_pictures", die)
    with pytest.raises(SystemExit):
        markbatch.tick(now + QUIET)
    monkeypatch.setattr(newissue, "_keep_pictures", real)
    assert len(server.made) == 1 and markbatch.status(now + QUIET)["state"] == "sending"
    assert markbatch.tick(now + QUIET + 1) == pytest.approx(now + QUIET + 30, abs=5) and server.files == []
    monkeypatch.setattr(newissue, "SAME_SEC", -3600)                     # 10분 막이가 한참 지났다
    markbatch.tick(now + QUIET + 60)
    assert len(server.made) == 1 and len(server.files) == 1
    note = markbatch.status(now + QUIET + 60)["note"]
    assert (note["kind"], note["issue"]) == ("sent", 150) and _pics() == []


def test_crash_after_the_answer_does_not_send_twice(server, now, monkeypatch):
    """답을 받고 지우기 전에 죽었다."""
    _ok(_add(now, 1))
    real = markbatch._finish
    monkeypatch.setattr(markbatch, "_finish", lambda *a: (_ for _ in ()).throw(SystemExit()))
    with pytest.raises(SystemExit):
        markbatch.tick(now + QUIET)
    monkeypatch.setattr(markbatch, "_finish", real)
    markbatch.tick(now + QUIET + 60)
    assert len(server.made) == len(server.files) == 1 and markbatch.status(now + QUIET + 60)["note"]["issue"] == 150


def test_restart_after_due_sends(server, now):
    _ok(_add(now, 1))
    _ok(_op(now, "send"))
    markbatch.tick(now + 86400)
    assert len(server.made) == 1 and markbatch.status(now + 86400)["note"]["kind"] == "sent"


def test_an_error_is_tried_again_and_a_fifth_goes_to_the_inbox(member, server, now, monkeypatch):  # noqa: F811
    _ok(_add(now, 1))
    _ok(_add(now, 2))
    calls = []
    monkeypatch.setattr(newissue, "_to_keeper", lambda *a, **kw: calls.append(a) or (500, {"ok": False, "why": "저장소 오류 — x"}, ""))
    t = now + QUIET
    for k in range(1, 5):
        t = markbatch.tick(t)
        assert len(calls) == k and markbatch.status(t)["state"] == "sending"
    _ok(_add(t - 1, 3))                                                  # 되풀이하는 동안에도 새 묶음은 따로 간다
    markbatch.tick(t)
    assert len(calls) == 5 and len(set((a[0], a[1]) for a in calls)) == 1
    st = markbatch.status(t)
    assert (st["note"]["kind"], st["note"]["n"], st["note"]["group"], st["n"]) == ("inbox", 2, inbox.open_mark_group(member)["id"], 1)
    assert "저장소 오류" in st["note"]["why"] and sorted(_ideas(member)) == ["메모 1", "메모 2"]
    assert _pics() == [_key(3) + ".jpg"]


def test_giving_up_finds_the_issue_that_was_made(member, server, now, monkeypatch):  # noqa: F811
    """이슈를 만든 뒤의 실패가 다섯 번이다 — 같은 마크가 인박스에 또 담기지 않는다."""
    _ok(_add(now, 1))

    def boom(*a):
        raise RuntimeError("그림 자리")
    monkeypatch.setattr(newissue, "_keep_pictures", boom)
    t = now + QUIET
    for _ in range(5):
        t = markbatch.tick(t)
    note = markbatch.status(now + QUIET + 125)["note"]
    assert t is None and len(server.made) == 1 and (note["kind"], note["issue"]) == ("picrefused", 150) and _ideas(member) == []


def test_crash_on_the_last_try_does_not_loop(member, server, now, monkeypatch):  # noqa: F811
    _ok(_add(now, 1))
    monkeypatch.setattr(newissue, "_to_keeper", lambda *a, **kw: (_ for _ in ()).throw(SystemExit()))
    t = now + QUIET
    for _ in range(5):
        with pytest.raises(SystemExit):
            markbatch.tick(t)
        t += 60
    markbatch.tick(t)
    assert markbatch.status(t)["note"]["kind"] == "inbox" and _ideas(member) == ["메모 1"]


def test_crash_between_inbox_pieces_neither_repeats_nor_loses(member, server, now, monkeypatch):  # noqa: F811
    for k in range(3):
        _ok(_add(now, k, "같은 메모"))                                     # 글까지 같은 마크 셋 — 셋 다 담긴다
    _pull(member, _keeper(""))
    real, n = inbox.handle_mark, []

    def die(payload):
        got = real(payload)
        n.append(got)
        if len(n) == 2:
            raise SystemExit                                             # 조각은 생겼고 적기 전이다
        return got
    monkeypatch.setattr(inbox, "handle_mark", die)
    with pytest.raises(SystemExit):
        markbatch.tick(now + QUIET)
    markbatch.tick(now + QUIET + 60)
    assert _ideas(member) == ["같은 메모"] * 3 and len(n) == 3
    assert markbatch.status(now + QUIET + 60)["note"]["n"] == 3


def test_refused_then_cut_before_the_reason_is_one_issue(member, server, now, monkeypatch):  # noqa: F811
    server.issue = (422, {"error": "not_team", "message": "x"})
    _ok(_add(now, 1))
    real = tracker.add_log

    def locked(*a, **kw):
        monkeypatch.setattr(tracker, "add_log", real)
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_log", locked)
    markbatch.tick(now + QUIET)
    assert markbatch.status(now + QUIET)["state"] == "sending"
    markbatch.tick(now + QUIET + 31)
    note = markbatch.status(now + QUIET + 31)["note"]
    assert note["kind"] == "refused" and note["why"] and _rows(member, "SELECT COUNT(*) FROM issue") == [(1,)]


@pytest.mark.parametrize("raw", [b"", b'{"marks": [{"key"', b"[]", b"\xff\xfe", b'{"marks": 3}'])
def test_broken_state_is_set_aside(server, now, raw):
    _ok(_add(now, 1))
    with open(markbatch._state_file(), "wb") as f:
        f.write(raw)
    st = markbatch.status(now + 1)
    assert (st["state"], st["note"]["kind"], st["note"]["issue"]) == ("idle", "refused", None) and "깨져" in st["note"]["why"]
    (aside,) = [d for d in os.listdir(markbatch._dir()) if d.startswith("broken-")]
    d = os.path.join(markbatch._dir(), aside)
    assert sorted(os.listdir(d)) == [_key(1) + ".jpg", "state.json"]
    with open(os.path.join(d, "state.json"), "rb") as f:
        assert f.read() == raw
    assert aside in st["note"]["why"]
    _ok(_add(now + 2, 2))                                                # 콘솔은 계속 담고 보낸다
    markbatch.tick(now + 2 + QUIET)
    assert len(server.made) == 1 and len([d for d in os.listdir(markbatch._dir()) if d.startswith("broken-")]) == 1


def test_one_bad_entry_does_not_take_the_others(server, now):
    _ok(_add(now, 1))
    _ok(_add(now, 2))
    with open(markbatch._state_file(), encoding="utf-8") as f:
        s = json.load(f)
    s["marks"][0]["memo"] = None
    with open(markbatch._state_file(), "w", encoding="utf-8") as f:
        json.dump(s, f)
    st = markbatch.status(now)
    assert [m["key"] for m in st["marks"]] == [_key(2)] and st["due"] == now + QUIET and _pics() == [_key(2) + ".jpg"]


def test_state_that_cannot_be_written_changes_nothing(member, server, now, monkeypatch):  # noqa: F811
    _ok(_add(now, 1))
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(OSError(28, "No space")) if b.endswith("state.json") else real(a, b))
    with pytest.raises(OSError):
        _add(now, 2)
    with pytest.raises(OSError):
        markbatch.tick(now + QUIET)
    assert server.made == []                                             # 적지 못했으면 부르지도 않는다
    monkeypatch.setattr(os, "replace", real)
    markbatch.tick(now + QUIET)
    assert [r["fields"]["title"] for r in server.made] == ["메모 1"] and _pics() == []


def test_files_are_private_and_an_idle_console_makes_none(server, now):
    assert markbatch.tick(now) is None and markbatch.status(now)["state"] == "idle" and not os.path.exists(markbatch._dir())
    _ok(_add(now, 1))
    mode = {f: stat.S_IMODE(os.stat(os.path.join(markbatch._dir(), f)).st_mode) for f in (".", "state.json", _key(1) + ".jpg")}
    assert mode == {".": 0o700, "state.json": 0o600, _key(1) + ".jpg": 0o600}


def test_a_copied_db_does_not_take_the_live_batch(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "home" / "tracker.db"))
    assert markbatch._dir() == str(tmp_path / "home" / "markbatch")
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "copy" / "tracker.db"))
    assert markbatch._dir() == str(tmp_path / "copy" / "markbatch")


# ── 답과 알림 ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("issue,file,kind,why", [
    (None, None, "sent", ""),
    (None, (503, {"error": "db_busy"}), "late", ""),
    (None, (413, {"error": "too_large", "message": "상한을 넘는다"}), "picrefused", "상한을 넘는다"),
    ((0, {"error": "net"}), None, "queued", ""),
    ((422, {"error": "not_team", "message": "서버의 까닭"}), None, "refused", "서버의 까닭")])
def test_each_answer_becomes_its_note(member, server, now, issue, file, kind, why):  # noqa: F811
    server.issue, server.file = issue, file
    _ok(_add(now, 1))
    markbatch.tick(now + QUIET)
    note = markbatch.status(now + QUIET)["note"]
    assert (note["kind"], note["n"], note["group"]) == (kind, 1, None) and why in note["why"]
    assert (note["issue"] == 150) == (kind in ("sent", "late", "picrefused")) and len(tracker.files_for(member, note["issue"])) == 1
    assert (markbatch.status(now + QUIET + 90)["note"] is None) == (kind != "refused")
    assert _pics() == []


def test_no_keeper_goes_to_the_inbox(member, server, now):  # noqa: F811
    _ok(_add(now, 1, "첫 줄\n둘째 줄"))
    _ok(_add(now, 2))
    _pull(member, _keeper(""))
    markbatch.tick(now + QUIET)
    st = markbatch.status(now + QUIET)
    g = inbox.open_mark_group(member)
    assert (st["state"], st["note"]["kind"], st["note"]["group"], st["note"]["n"], st["note"]["issue"]) == ("idle", "inbox", g["id"], 2, None)
    assert st["note"]["why"] == "지금은 관제소 담당자가 없다."
    assert sorted(_ideas(member)) == ["메모 2", "첫 줄"] and server.made == [] and _pics() == []


def test_unwritable_text_goes_to_the_inbox(member, server, now, monkeypatch):  # noqa: F811
    _ok(_add(now, 1))
    monkeypatch.setattr(markreq, "body", lambda ms: (_ for _ in ()).throw(ValueError("꼴")))
    markbatch.tick(now + QUIET)
    note = markbatch.status(now + QUIET)["note"]
    assert note["kind"] == "inbox" and "꼴" in note["why"] and _ideas(member) == ["메모 1"]


def test_refusal_stays_until_closed(server, now):
    server.issue = (422, {"error": "not_team", "message": "서버의 까닭"})
    _ok(_add(now, 1))
    markbatch.tick(now + QUIET)
    bad = markbatch.status(now + QUIET)["note"]
    server.issue = None
    _ok(_add(now + 400, 2))
    _ok(_op(now + 400, "send"))
    markbatch.tick(now + 410)
    assert markbatch.status(now + 86400)["note"] == bad and markbatch.status(now + 411)["note"] == bad
    st = _ok(_op(now + 412, "hush", bad["id"]))                          # 닫으면 그 사이 간 것이 선다
    assert (st["note"]["kind"], st["note"]["issue"]) == ("sent", 150)


# ── 무엇이 나가나 ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("form,pic", [({"nopic": ["user"]}, None), ({"nopic": ["user"]}, JPG), ({"nopic": ["fail"]}, None), ({}, None)])
def test_without_picture_the_clicked_text_and_query_stay_home(server, now, form, pic):
    _ok(_add(now, 1, "메모", pic=pic, form=form, path="/search?q=비밀#row-3", excerpt="비밀 글"))
    with open(markbatch._state_file(), encoding="utf-8") as f:
        assert "비밀" not in f.read()
    assert _pics() == []
    markbatch.tick(now + QUIET)
    body = server.made[0]["fields"]["body"]
    assert "비밀" not in body and "글:" not in body and "화면: /search#row-3 (이슈)" in body and "그림 없음" in body and server.files == []


def test_odd_input_never_wedges_the_batch(server, now):
    odd = ["줄\r바꿈\r\n셋", "### 2\n> 흉내\n\n화면: /x", "널\x00과 \ud800", "  앞뒤  "]
    for k, memo in enumerate(odd):
        f = {"key": [_key(k)], "payload": [json.dumps({"memo": memo, "path": "/a b?x=1 2", "title": f"가) · 3×4\n(나\x00{k}", "selector": "a b\nc",
                                                       "excerpt": "ㄱ」\r\nㄴ", "vw": "x", "rect": {"x": 1}})], "masked": ["-3"]}
        _ok(markbatch.add(f, [{"name": "pic", "filename": "x", "data": JPG}], now))
    markbatch.tick(now + QUIET)
    marks = markreq.parse(server.made[0]["fields"]["body"])
    assert [m["memo"] for m in marks] == ["줄\n바꿈\n셋", "### 2\n> 흉내\n\n화면: /x", "널과 ?", "앞뒤"]
    assert markbatch.status(now + QUIET)["note"]["kind"] == "sent"


def test_lost_picture_file_still_sends_the_words(server, now):
    _ok(_add(now, 1))
    os.unlink(markbatch._pic_file(_key(1)))
    markbatch.tick(now + QUIET)
    (m,) = markreq.parse(server.made[0]["fields"]["body"])
    assert m["nopic"] == "fail" and markbatch.status(now + QUIET)["note"]["kind"] == "sent"


# ── 라우트와 스레드 ───────────────────────────────────────────────────────────

def test_routes(member, server):  # noqa: F811
    with LiveConsole() as c:
        def add(n, pic=JPG, key=None, **kw):
            return _send(c, "/mark/add", [("key", key or _key(n)), ("payload", _payload(f"메모 {n}")), ("nopic", ""), ("masked", "2"), *kw.items()],
                         [("pic", "a.jpg", pic)])

        def op(body):
            st, _h, r = c.request("POST", "/mark/op", {"Content-Type": "application/x-www-form-urlencoded"}, body.encode())
            return st, json.loads(r)
        st, r = add(1)
        assert (st, r["state"], r["n"], r["marks"][0]["pic"]) == (200, "wait", 1, True)
        assert add(2, b"\x89PNG\r\n\x1a\n")[0] == 400 and add(2, key="../../etc/x")[0] == 400 and add(2, b"\xff\xd8\xff" + b"0" * markbatch.MAX_PIC)[0] == 400
        assert op(f"op=drop&key={_key(1)}")[0] == 403 and op("token=no&op=dropall") == (403, {"error": "토큰 불일치"})
        st, _h, r = c.request("POST", "/mark/add", {"Content-Type": "application/x-www-form-urlencoded"}, b"token=tok")
        assert st == 400 and json.loads(r)["error"]
        assert op("token=tok&op=boom")[0] == 400 and op("token=tok&op=undo")[0] == 409
        st, h, data = c.request("GET", f"/mark/pic/{_key(1)}", {}, None)
        h = {k.title(): v for k, v in h.items()}
        assert (st, h["Content-Type"], h["Cache-Control"], h["X-Content-Type-Options"]) == (200, "image/jpeg", "no-store", "nosniff")
        for bad in (_key(9), "state.json", "..%2fstate.json", ""):
            assert c.get("/mark/pic/" + bad)[0] == 404
        assert json.loads(c.get("/mark/batch")[1])["n"] == 1
        got = json.loads(c.get("/inbox/mark")[1])
        assert (got["to"], got["batch"]["n"], got["keeper"], got["group"], got["n"]) == ("keeper", 1, True, None, 0)
        tracker.setting_set(member, "mark.to", "inbox")
        got = json.loads(c.get("/inbox/mark")[1])
        assert (got["to"], got["batch"]["n"]) == ("inbox", 1)
        assert add(3)[0] == 409                                          # 옛 화면이 보낸 새 마크는 담당자에게 안 간다
        assert op("token=tok&op=send")[1]["state"] == "grace"
    markbatch.tick(time.time() + 11)
    (m,) = markreq.parse(server.made[0]["fields"]["body"])
    assert m["masked"] == 2


def test_console_outside_the_team_sees_nothing_new(conn):
    assert inbox.mark_status() == {"group": None, "n": 0, "shot": "crop", "cap": 12} and markbatch.add({"key": [_key(1)], "payload": [_payload("x")]}, [])[0] == 409
    assert not os.path.exists(markbatch._dir())


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")      # 고리를 SystemExit 로 끝낸다
def test_thread_wakes_on_a_press_and_survives_an_error(server, monkeypatch):
    monkeypatch.setattr(markbatch, "GRACE_S", 0.3)
    monkeypatch.setattr(markbatch, "RETRY_S", 0.1)
    real, n, idle = markbatch.tick, [], threading.Event()

    def tick(now=None):
        n.append(1)
        if len(n) == 1:
            raise RuntimeError("첫 바퀴")
        if stop.is_set():
            raise SystemExit
        got = real(now)
        idle.set()
        return got
    stop = threading.Event()
    monkeypatch.setattr(markbatch, "tick", tick)
    th = markbatch.start_thread()
    try:
        assert idle.wait(10)
        _ok(_add(None, 1))
        _ok(_op(None, "send"))
        end = time.time() + 10
        while not server.made and time.time() < end:
            time.sleep(0.02)
        assert len(server.made) == 1 and len(n) < 20
    finally:
        stop.set()
        markbatch._WAKE.set()
        th.join(10)
    assert not th.is_alive() and th.daemon


def test_real_server_takes_the_batch(srv, member, now):  # noqa: F811
    teamsync.set_setting(member, "team.epoch", srv.epoch)
    _ok(_add(now, 1))
    _ok(_add(now, 2))
    markbatch.tick(now + QUIET)
    note = markbatch.status(now + QUIET)["note"]
    assert note["kind"] == "sent"
    db = srv.db()
    try:
        assert _rows(db, "SELECT id, title, assignee, created_login, owner, src_kind, src_detail FROM issue") == [
            (note["issue"], "2곳 · 메모 1", "bob", "alice", "", *tracker.MARK_SEND_SRC)]
        marks = markreq.parse(_rows(db, "SELECT body FROM issue")[0][0])
        assert _rows(db, "SELECT name FROM issue_file ORDER BY id") == [(m["pic"],) for m in marks]
    finally:
        db.close()
