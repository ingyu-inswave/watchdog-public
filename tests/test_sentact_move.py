"""보낸 글이나 글 칸의 글을 다른 대화로 옮기기(이슈 #20705) — `POST …/sessionchat/mine/move`, 옮기기 취소, `GET /talk/dests`.

지키는 것: 받는 쪽 행이 먼저 서고 섰을 때만 여기를 놓는다 · 글이 어느 쪽에도 없거나 양쪽에 있는데 여기가 모르는 상태가 없다 · 두 번
눌러도 한 번이다 · 첨부를 못 베끼면 여기는 그대로다 · GET 은 아무것도 쓰지 않는다."""
import contextlib
import json

import pytest

import auth
import chathold
import config
import console
import defaults
import issue_file
import sentact
import sessguard
import sessionchat
import sessionchat_data as sd
import sessionctl
import tracker
import transcript
import transcript_data as td
from helpers import LiveConsole
from test_chathold import DUE, _row
from test_sentact_acts import A, SockEnv, _act, _after_job, _cap, _drops, _opens, _promote, _record, _sent
from transcript_data import T

BG2 = "dddd0000"


@pytest.fixture(autouse=True)
def _kst(monkeypatch):
    monkeypatch.setattr(sessionchat, "_AFTER_LAST", {})
    with sd.pinned_tz("Asia/Seoul"):
        yield


class Two(SockEnv):
    """여기(`SID`)와 받는 대화(`SID2`) 둘."""

    def agents(self):
        return {**sd.live(), **sd.live(sid=sd.SID2, bg=BG2)}


@pytest.fixture
def env(tmp_path):
    return Two(tmp_path, up={sd.SID: "busy", sd.SID2: "idle"})


@pytest.fixture
def iid(conn, tmp_path, monkeypatch):
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("시작", "p0", ts=T(0)), td.turn_end(ts=T(1))])
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("시작", "q0", ts=T(0)), td.turn_end(ts=T(1))], sid=sd.SID2)
    monkeypatch.setattr(sessguard, "registry_rows", lambda **kw: [])
    return sd.issue_with_session(conn)


@pytest.fixture
def to(conn, iid):
    return _talk(conn, "받는 이슈", sd.SID2, BG2)


def _talk(conn, title, sid="", bg="", tags="", state=None):
    n = tracker.create(conn, title, size="M", tags=tags)
    if sid:
        tracker.add_session(conn, n, f"i{n}x1", claude_sid=sid, bg_id=bg)
    if state:
        conn.execute("UPDATE issue SET state=? WHERE id=?", (state, n))
        conn.commit()
    return n


def _off(n):
    """등록부에 없는(꺼진) 세션 하나 — `_talk` 의 인자."""
    return {"sid": f"{n:08d}-1111-4222-8333-444444444444", "bg": f"{n:08d}"}


def _world(env, registry=0):
    reg = [sd.reg(sid=s, bg=sd.BG if s == sd.SID else BG2, status=v) for s, v in env.up.items()]
    return sentact.World(env.agents(), "", env.agents_all, reg if registry == 0 else registry, env.resume, env.lookup, env.post,
                         env.guard, None, transcript.path_for, transcript.tail_rows, sd.NOW)


def _move(env, conn, iid, to, mid="", files=(), registry=0, **form):
    fields = {k: [v] for k, v in {**({"mid": mid} if mid else {}), "to": str(to), **form}.items()}
    return sentact.act(conn, iid, "mine/move", fields, _world(env, registry), files=list(files))


def _moved(env, conn, iid, to, mid="", **kw):
    code, obj = _move(env, conn, iid, to, mid, **kw)
    assert code == 200, obj
    return obj


def _rows(conn, iid):
    return [dict(r) for r in conn.execute("SELECT * FROM issue_session_chat WHERE issue_id=? ORDER BY id", (iid,))]


def _fids(row):
    return sessionchat._fid_list(row["fids"])


def _files(conn, iid):
    return [r[0] for r in conn.execute("SELECT name FROM issue_file WHERE issue_id=? ORDER BY id", (iid,))]


def _with_file(conn, iid, text=A, state="hold", mid="c0000000a", name="표.txt", data=b"abc"):
    fid = issue_file.save(conn, iid, name, data)
    return _sent(conn, iid, text, mid, fids=[fid], state=state), fid


def _tick(env, now=DUE):
    return env.tick(now=now)


# ── 옮기기 ────────────────────────────────────────────────────────────────────

def test_move_holds_in_target_and_lets_go_here(conn, env, iid, to):
    a = _sent(conn, iid, state="hold", due="2026-09-25T20:30:10.000")
    got = _moved(env, conn, iid, to, a["mid"])
    (there,) = _rows(conn, to)
    assert got == {"ok": True, "to": to, "name": f"#{to} 받는 이슈", "mid": there["mid"], "due_ms": chathold.due_ms(there),
                   "did": "cancel", "late": ""}
    assert (there["state"], there["sid"], there["text"], there["reason"]) == ("hold", sd.SID2, A, "after")
    assert chathold.due_ms(there) == int(DUE * 1000)          # 받는 쪽도 5초를 갖는다
    here = _row(conn, a["id"])
    assert (here["state"], here["fate"], here["fate_row"]) == ("withdrawn", "move", there["id"])
    assert sentact.moved_of(conn, here) == {"name": got["name"], "st": "hold", "due": got["due_ms"]}
    assert env.posts == []
    assert _tick(env) == 1 and [s for s, _b in env.posts] == [env.lookup(sd.SID2)["sock"]]
    assert env.said() == [A]
    assert sentact.moved_of(conn, _row(conn, a["id"])) == {"name": got["name"], "st": "sent", "due": None}


def test_move_copies_files(conn, env, iid, to):
    a, fid = _with_file(conn, iid)
    got = _moved(env, conn, iid, to, a["mid"])
    (there,) = _rows(conn, to)
    (nfid,) = _fids(there)
    assert nfid != fid and issue_file.read(conn, to, nfid) == b"abc" and _files(conn, to) == ["표.txt"]
    assert issue_file.read(conn, iid, fid) == b"abc" and _row(conn, a["id"])["fids"] == str(fid)
    _tick(env)
    assert "표.txt" in env.posts[-1][1] or str(nfid) in env.posts[-1][1]


@pytest.mark.parametrize("state", ["hold", "after", "sent"])
def test_copy_failure_leaves_here_untouched(conn, env, iid, to, tmp_path, monkeypatch, state):
    if state == "sent":
        _cap()
    a, fid = _with_file(conn, iid, state=state)
    if state == "sent":
        _record(tmp_path, monkeypatch, _opens(a["mid"]))
    issue_file.save(conn, iid, "둘.txt", b"def")
    two = [fid, fid + 1]
    conn.execute("UPDATE issue_session_chat SET fids=? WHERE id=?", (",".join(map(str, two)), a["id"]))
    conn.commit()
    before = _row(conn, a["id"])
    real, calls = issue_file.save, []

    def save(c, n, name, data, *args, **kw):
        calls.append(name)
        if len(calls) == 2:
            raise OSError("디스크가 찼다")
        return real(c, n, name, data, *args, **kw)
    monkeypatch.setattr(issue_file, "save", save)
    code, obj = _move(env, conn, iid, to, a["mid"])
    assert code == 409 and "첨부" in obj["error"] and len(calls) == 2
    assert _row(conn, a["id"]) == before and _rows(conn, to) == [] and _files(conn, to) == []
    assert _files(conn, iid) == ["표.txt", "둘.txt"]
    assert sessionctl.marker(sd.SID) is None and env.posts == [] and _drops(conn) == []


def test_busy_target_waits(conn, env, iid, to):
    env.up[sd.SID2] = "busy"
    a = _sent(conn, iid, state="hold", due="2026-09-25T20:30:10.000")
    _moved(env, conn, iid, to, a["mid"])
    _tick(env)
    (there,) = _rows(conn, to)
    assert there["state"] == "after" and env.posts == []
    assert sentact.moved_of(conn, _row(conn, a["id"]))["st"] == "sent"


def test_sleeping_target_wakes_it(conn, env, iid, to):
    env.up.pop(sd.SID2)
    a = _sent(conn, iid, state="hold", due="2026-09-25T20:30:10.000")
    _moved(env, conn, iid, to, a["mid"])
    _tick(env)
    (there,) = _rows(conn, to)
    assert there["state"] == "waking" and len(env.spawned) == 1


def test_zero_seconds_goes_at_once(conn, env, iid, to):
    defaults.put(conn, "talk.hold_s", "0", auth.acting_user())
    a = _sent(conn, iid, state="hold", due="2026-09-25T20:30:10.000")
    got = _moved(env, conn, iid, to, a["mid"])
    assert got["due_ms"] == int(sd.NOW * 1000)
    assert _tick(env, now=sd.NOW) == 1 and env.said() == [A]


def test_move_running_solo_message_stops_here(conn, env, iid, to, tmp_path, monkeypatch):
    _cap()
    a = _sent(conn, iid)
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    _moved(env, conn, iid, to, a["mid"])
    here = _row(conn, a["id"])
    assert here["fate"] == "move" and sessionctl.marker(sd.SID) is not None
    assert len(_rows(conn, to)) == 1 and _drops(conn) == []


def test_move_shared_turn_drops_once_even_when_moved_again(conn, env, iid, to, tmp_path, monkeypatch):
    other = _talk(conn, "다른 이슈", sd.SID2, BG2)
    _cap()
    a = _sent(conn, iid)
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    _sent(conn, iid, "다른 글", "c0000000b")
    _moved(env, conn, iid, to, a["mid"])
    assert len(_drops(conn)) == 1
    first = _rows(conn, to)[0]
    _moved(env, conn, iid, other, a["mid"])
    assert len(_drops(conn)) == 1                               # 여기에는 다시 빼라고 보내지 않는다
    assert _row(conn, first["id"])["state"] == "withdrawn"      # 아직 안 간 앞 대화의 글은 거둔다
    (there,) = _rows(conn, other)
    assert _row(conn, a["id"])["fate_row"] == there["id"]


def test_move_after_undo_drop_drops_once(conn, env, iid, to, tmp_path, monkeypatch):
    _cap()
    a = _sent(conn, iid)
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    _sent(conn, iid, "다른 글", "c0000000b")
    assert _undo(env, conn, iid, a["mid"])["did"] == "drop" and len(_drops(conn)) == 1
    _moved(env, conn, iid, to, a["mid"])
    assert len(_drops(conn)) == 1 and _row(conn, a["id"])["fate"] == "move" and len(_rows(conn, to)) == 1


@pytest.mark.parametrize("how", ["move", "undo", "take"])
def test_a_message_the_session_never_got_is_not_dropped(conn, env, iid, how):
    """취소에 진 사이 예약으로 바뀐 글 — 세션은 모르므로 멈추지도 빼지도 않는다. 글도 안 돌려준다: 예약이 마저 가서 두 번 간다."""
    _cap()
    a = _sent(conn, iid, state="hold")
    conn.execute("UPDATE issue_session_chat SET state='sched' WHERE id=?", (a["id"],))
    conn.commit()
    before = _row(conn, a["id"])
    assert sentact.let_go(conn, iid, a, _world(env), how=how) == (409, {"error": sentact.CHANGED})
    assert _row(conn, a["id"]) == before and _drops(conn) == [] and sessionctl.marker(sd.SID) is None and env.posts == []


def test_old_queue_message_cannot_be_moved(conn, env, iid, to):
    fid = issue_file.save(conn, iid, "표.txt", b"abc")
    cid = tracker.park_chat(conn, iid, "c0000000d", "옛 세션 큐의 글", [fid], kind="queue")
    before = _row(conn, cid)
    assert _move(env, conn, iid, to, "c0000000d") == (409, {"error": sentact.RELAYING})
    assert _row(conn, cid) == before and _rows(conn, to) == [] and _files(conn, to) == []


def test_refused_let_go_takes_the_copy_back(conn, env, iid, to, monkeypatch):
    a, _fid = _with_file(conn, iid)
    monkeypatch.setattr(sentact, "let_go", lambda *args, **kw: (409, {"error": "못 놓았다"}))
    assert _move(env, conn, iid, to, a["mid"]) == (409, {"error": "못 놓았다"})
    assert _row(conn, a["id"]) == a and _files(conn, to) == []
    assert [r["state"] for r in _rows(conn, to)] == ["withdrawn"] and env.posts == []


def test_double_press_is_one_move(conn, env, iid, to):
    a, _fid = _with_file(conn, iid)
    first = _moved(env, conn, iid, to, a["mid"])
    assert _moved(env, conn, iid, to, a["mid"]) == first
    assert len(_rows(conn, to)) == 1 and _files(conn, to) == ["표.txt"]
    _tick(env)
    assert _moved(env, conn, iid, to, a["mid"])["mid"] == first["mid"] and len(env.posts) == 1


def test_move_cancelled_message_still_moves(conn, env, iid, to):
    a = _sent(conn, iid, state="withdrawn")
    _moved(env, conn, iid, to, a["mid"])
    assert _row(conn, a["id"])["fate"] == "move" and len(_rows(conn, to)) == 1


def test_move_strips_the_swap_line(conn, env, iid, to):
    old = _sent(conn, iid, "앞 글", "c0000000a")
    new = _sent(conn, iid, "「앞 글」 대신 이 글을 따른다.\n\n뒷 글", "c0000000b", state="hold")
    tracker.set_session_chat_fate(conn, old["id"], "swap", new["id"])
    _moved(env, conn, iid, to, new["mid"])
    assert _rows(conn, to)[0]["text"] == "뒷 글"


def test_move_composer_text(conn, env, iid, to):
    have = issue_file.save(conn, iid, "옛.txt", b"old")
    got = _moved(env, conn, iid, to, text="글 칸의 글", fids=str(have), sid=sd.SID,
                 files=[{"filename": "새.txt", "data": b"new"}])
    (there,) = _rows(conn, to)
    assert there["text"] == "글 칸의 글" and _files(conn, to) == ["옛.txt", "새.txt"]
    assert [issue_file.read(conn, to, f) for f in _fids(there)] == [b"old", b"new"]
    (here,) = _rows(conn, iid)
    assert (here["state"], here["fate"], here["fate_row"], here["sid"], here["text"]) == \
        ("withdrawn", "move", there["id"], sd.SID, "글 칸의 글")
    assert [issue_file.read(conn, iid, f) for f in _fids(here)] == [b"old", b"new"]
    assert sentact.moved_of(conn, here) == {"name": got["name"], "st": "hold", "due": got["due_ms"]}
    assert sessionctl.marker(sd.SID) is None and env.posts == []


def test_move_composer_copy_failure(conn, env, iid, to, monkeypatch):
    real = issue_file.save

    def save(c, n, *args, **kw):
        if n == iid:
            raise OSError("디스크가 찼다")
        return real(c, n, *args, **kw)
    monkeypatch.setattr(issue_file, "save", save)
    code, obj = _move(env, conn, iid, to, text="글", files=[{"filename": "새.txt", "data": b"new"}])
    assert code == 409 and "첨부" in obj["error"]
    assert _rows(conn, to) == [] and _rows(conn, iid) == [] and _files(conn, to) == []


def test_composer_limits(conn, env, iid, to):
    assert _move(env, conn, iid, to)[0] == 400
    assert _move(env, conn, iid, to, text="x" * (sessionchat.TEXT_MAX + 1))[0] == 400
    assert _move(env, conn, iid, to, text="x", fids="999999")[0] == 400
    assert _rows(conn, to) == [] and _rows(conn, iid) == []


# ── 못 옮기는 것 ──────────────────────────────────────────────────────────────

def test_closed_target_409(conn, env, iid):
    done = _talk(conn, "닫힌 이슈", sd.SID2, BG2, state="done")
    a, _fid = _with_file(conn, iid)
    assert _move(env, conn, iid, done, a["mid"]) == (409, {"error": "그 대화가 닫혔다"})
    assert _row(conn, a["id"]) == a and _rows(conn, done) == [] and _files(conn, done) == []


def test_bad_targets(conn, env, iid, to):
    a = _sent(conn, iid, state="hold")
    idea = _talk(conn, "조각")
    conn.execute("UPDATE issue SET kind='idea' WHERE id=?", (idea,))
    conn.commit()
    temp = _talk(conn, "임시", sd.SID2, BG2, tags="임시조수")
    assert _move(env, conn, iid, "x", a["mid"])[0] == 400
    assert _move(env, conn, iid, iid, a["mid"])[0] == 400
    assert _move(env, conn, iid, 999999, a["mid"])[0] == 409
    assert _move(env, conn, iid, idea, a["mid"])[0] == 409
    assert _move(env, conn, iid, temp, a["mid"])[0] == 409
    bare = _talk(conn, "세션 없는 이슈")
    code, obj = _move(env, conn, iid, bare, a["mid"])
    assert code == 409 and "세션" in obj["error"]
    assert _row(conn, a["id"]) == a
    assert _move(env, conn, iid, to, "c9999999z") == (404, {"error": sentact.NO_ROW})


def test_target_guard_gives_its_reason(conn, env, iid, to):
    env.guard = lambda c, who, resume: "이 이슈에는 산 세션이 있다"
    a = _sent(conn, iid, state="hold")
    assert _move(env, conn, iid, to, a["mid"]) == (409, {"error": "이 이슈에는 산 세션이 있다"})
    assert _row(conn, a["id"]) == a and _rows(conn, to) == []


def test_relaying_target_takes_it(conn, env, iid, to, monkeypatch):
    monkeypatch.setattr(tracker, "relay_active", lambda c, n, now=None: {"id": 1} if int(n) == to else None)
    env.up.pop(sd.SID2)
    a = _sent(conn, iid, state="hold", due="2026-09-25T20:30:10.000")
    _moved(env, conn, iid, to, a["mid"])
    _tick(env)
    assert _rows(conn, to)[0]["state"] == "held" and env.resumes == [] and env.spawned == []


def test_temp_message_cannot_be_moved(conn, env, iid, to):
    a = _sent(conn, iid, state="temp")
    assert _move(env, conn, iid, to, a["mid"]) == (409, {"error": sentact.NO_TEMP})
    assert _rows(conn, to) == [] and _row(conn, a["id"]) == a


# ── moved_of ──────────────────────────────────────────────────────────────────

def test_moved_of(conn, env, iid, to):
    a = _sent(conn, iid, state="hold", due="2026-09-25T20:30:10.000")
    assert sentact.moved_of(conn, a) is None
    _moved(env, conn, iid, to, a["mid"])
    here = _row(conn, a["id"])
    there = _rows(conn, to)[0]
    for state, st in (("sent", "sent"), ("waking", "sent"), ("after", "sent"), ("held", "sent"), ("sched", "sent"),
                      ("failed", "lost"), ("withdrawn", "lost")):
        conn.execute("UPDATE issue_session_chat SET state=? WHERE id=?", (state, there["id"]))
        assert sentact.moved_of(conn, here)["st"] == st, state
    tracker.set_session_chat_fate(conn, there["id"], "move", 1)         # 받은 대화에서 또 옮겼다
    assert sentact.moved_of(conn, here)["st"] == "sent"
    conn.execute("DELETE FROM issue_session_chat WHERE id=?", (there["id"],))
    assert sentact.moved_of(conn, here) is None


def test_secretary_name(conn, env, iid):
    sec = _talk(conn, "[조수] 관제소", sd.SID2, BG2, tags="조수")
    a = _sent(conn, iid, state="hold")
    assert _moved(env, conn, iid, sec, a["mid"])["name"] == "조수 · 관제소"


# ── 옮기기 취소 ───────────────────────────────────────────────────────────────

def _undo(env, conn, iid, mid):
    code, obj = _act(env, conn, iid, "mine/undo", mid)
    assert code == 200, obj
    return obj


def test_undo_move_returns_text(conn, env, iid, to):
    a, fid = _with_file(conn, iid)
    _moved(env, conn, iid, to, a["mid"])
    got = _undo(env, conn, iid, a["mid"])
    assert got == {"ok": True, "did": "cancel", "late": "", "text": A,
                   "files": [{"id": fid, "name": "표.txt", "img": False}], "swap": ""}
    (there,) = _rows(conn, to)
    assert there["state"] == "withdrawn" and _files(conn, to) == []
    here = _row(conn, a["id"])
    assert (here["state"], here["fate"], here["fate_row"]) == ("withdrawn", "", None)
    assert _tick(env) == 0 and env.posts == []


def test_undo_move_keeps_the_stop(conn, env, iid, to, tmp_path, monkeypatch):
    _cap()
    a = _sent(conn, iid)
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    _moved(env, conn, iid, to, a["mid"])
    got = _undo(env, conn, iid, a["mid"])
    assert (got["did"], got["text"], got["swap"]) == ("cancel", A, "")
    here = _row(conn, a["id"])
    assert (here["state"], here["fate"]) == ("sent", "stop") and sessionctl.marker(sd.SID) is not None
    assert _rows(conn, to)[0]["state"] == "withdrawn"


def test_undo_move_keeps_the_drop(conn, env, iid, to, tmp_path, monkeypatch):
    _cap()
    a = _sent(conn, iid)
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    _sent(conn, iid, "다른 글", "c0000000b")
    _moved(env, conn, iid, to, a["mid"])
    (drop,) = _drops(conn)
    _undo(env, conn, iid, a["mid"])
    here = _row(conn, a["id"])
    assert (here["fate"], here["fate_row"]) == ("drop", drop["id"])


def test_undo_move_too_late(conn, env, iid, to):
    a = _sent(conn, iid, state="hold", due="2026-09-25T20:30:10.000")
    _moved(env, conn, iid, to, a["mid"])
    _tick(env)
    before = _row(conn, a["id"]), _rows(conn, to)
    got = _undo(env, conn, iid, a["mid"])
    assert (got["did"], got["late"], got["text"]) == ("", "moved", A)
    assert got["moved"] == {"name": f"#{to} 받는 이슈", "st": "sent", "due": None}
    assert (_row(conn, a["id"]), _rows(conn, to)) == before


def test_undo_composer_move(conn, env, iid, to):
    _moved(env, conn, iid, to, text="글 칸의 글", files=[{"filename": "새.txt", "data": b"new"}])
    (here,) = _rows(conn, iid)
    got = _undo(env, conn, iid, here["mid"])
    assert (got["did"], got["text"], [f["name"] for f in got["files"]]) == ("cancel", "글 칸의 글", ["새.txt"])
    assert _row(conn, here["id"])["fate"] == "" and _rows(conn, to)[0]["state"] == "withdrawn" and _files(conn, to) == []


def test_take_on_moved_message(conn, env, iid, to):
    a = _sent(conn, iid, state="hold", due="2026-09-25T20:30:10.000")
    _moved(env, conn, iid, to, a["mid"])
    code, got = _act(env, conn, iid, "mine/take", a["mid"])
    assert (code, got["did"], got["text"]) == (200, "cancel", A) and _rows(conn, to)[0]["state"] == "withdrawn"
    b = _sent(conn, iid, "둘째", "c0000000b", state="hold", due="2026-09-25T20:30:10.000")
    _moved(env, conn, iid, to, b["mid"])
    _tick(env)
    code, got = _act(env, conn, iid, "mine/take", b["mid"])
    assert (code, got["did"], got["text"]) == (200, "copy", "둘째")


# ── 고르는 목록 ───────────────────────────────────────────────────────────────

def _dests(conn, env, q="", here=0, registry=0):
    reg = [sd.reg(sid=s, bg=sd.BG if s == sd.SID else BG2, status=v) for s, v in env.up.items()]
    return sentact.dests(conn, agents=env.agents(), registry=reg if registry == 0 else registry, q=q, here=here)


def test_dests_order_and_limit(conn, env, iid):
    sec = _talk(conn, "[조수] 관제소", tags="조수", **_off(1))
    run = _talk(conn, "도는 이슈", sd.SID2, BG2)
    env.up = {sd.SID2: "busy"}
    olds = [_talk(conn, f"옛 이슈 {n}", **_off(10 + n)) for n in range(12)]
    for n, i in enumerate(olds):
        tracker.add_session_chat(conn, i, sd.SID, f"m{n}", "socket", "x", [])
        conn.execute("UPDATE issue_session_chat SET created=? WHERE issue_id=?", (f"2026-09-{n + 1:02d}T10:00:00", i))
    _talk(conn, "글을 안 보낸 이슈", **_off(2))
    closed = _talk(conn, "닫힌 이슈", **_off(3), state="done")
    tracker.add_session_chat(conn, closed, sd.SID, "mz", "socket", "x", [])
    temp = _talk(conn, "임시", tags="임시조수", **_off(4))
    tracker.add_session_chat(conn, temp, sd.SID, "mt", "socket", "x", [])
    tracker.add_session_chat(conn, iid, sd.SID, "mh", "socket", "x", [])
    conn.commit()
    got = _dests(conn, env, here=iid)
    assert got["found"] is True and len(got["rows"]) == 8
    assert [r["iid"] for r in got["rows"]] == [sec, run, *olds[::-1][:6]]
    assert got["rows"][0] == {"iid": sec, "name": "조수 · 관제소", "word": "꺼짐", "kind": "sec"}
    assert got["rows"][1] == {"iid": run, "name": f"#{run} 도는 이슈", "word": "작업 중", "kind": "talk"}


def test_dests_waiting_goes_before_busy_and_words(conn, env, iid):
    busy = _talk(conn, "도는", sd.SID, "aaaa1111")
    ask = _talk(conn, "묻는", sd.SID2, BG2)
    idle = _talk(conn, "쉬는", "33333333-7777-4888-9999-aaaaaaaaaaaa", "eeee0000")
    tracker.add_session_chat(conn, idle, sd.SID, "m1", "socket", "x", [])
    reg = [sd.reg(sid=sd.SID, bg="aaaa1111", status="busy"), sd.reg(sid=sd.SID2, bg=BG2, status="waiting"),
           sd.reg(sid="33333333-7777-4888-9999-aaaaaaaaaaaa", bg="eeee0000", status="idle")]
    got = _dests(conn, env, here=iid, registry=reg)["rows"]
    assert [(r["iid"], r["word"]) for r in got] == [(ask, "작업 중"), (busy, "작업 중"), (idle, "쉬는 중")]


def test_dests_find_by_number_and_title(conn, env, iid):
    a = _talk(conn, "고르는 창 만들기", **_off(5))
    b = _talk(conn, "다른 일", **_off(6))
    closed = _talk(conn, "고르는 창 닫힌 것", **_off(7), state="done")
    _talk(conn, "고르는 임시", tags="임시조수", **_off(4))
    assert [r["iid"] for r in _dests(conn, env, q="고르는 창", here=iid)["rows"]] == [a]
    assert [r["iid"] for r in _dests(conn, env, q=f"#{b}", here=iid)["rows"]][0] == b
    assert closed not in [r["iid"] for r in _dests(conn, env, q=str(closed), here=iid)["rows"]]
    assert iid not in [r["iid"] for r in _dests(conn, env, q="대화 이슈", here=iid)["rows"]]
    assert _dests(conn, env, q="없는 말", here=iid) == {"rows": [], "found": False}


def test_dests_never_writes(conn, env, iid, to):
    tracker.add_session_chat(conn, to, sd.SID2, "m1", "socket", "x", [])
    before = conn.total_changes
    _dests(conn, env, here=iid)
    _dests(conn, env, q="이슈", here=iid)
    assert conn.total_changes == before


# ── 라우트 ────────────────────────────────────────────────────────────────────

def _multipart(fields, name, data):
    """새 파일 하나(`img`)를 실은 multipart 본문 → (바이트, Content-Type)."""
    parts = [f'--b\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
    parts.append(f'--b\r\nContent-Disposition: form-data; name="img"; filename="{name}"\r\n\r\n'.encode() + data + b"\r\n")
    return b"".join(parts) + b"--b--\r\n", "multipart/form-data; boundary=b"

def test_routes(conn, env, iid, to, monkeypatch):
    assert console.sessionchat_op(f"/issues/{iid}/sessionchat/mine/move") is None
    assert console.sessionchat_op(f"/issues/{iid}/sessionchat/mine/undo") == (iid, "mine/undo")
    assert console.sessionchat_move_iid(f"/issues/{iid}/sessionchat/mine/move") == iid
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as live:
        monkeypatch.setattr(console, "_agents_or_none", lambda: (env.agents(), ""))
        monkeypatch.setattr(console, "peek_agents", lambda age: (env.agents(), 0))
        monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
        before = conn.total_changes
        code, body = live.get(f"/talk/dests?here={iid}&q={to}")
        got = json.loads(body)
        assert code == 200 and got["found"] and got["rows"][0]["iid"] == to and conn.total_changes == before
        seen = []
        monkeypatch.setattr(console, "sessionchat_act", lambda n, op, fields, files=(): seen.append(
            (n, op, fields["to"], [(f["name"], f["filename"], f["data"]) for f in files])) or (409, {"error": "그 대화가 닫혔다"}))
        path = f"/issues/{iid}/sessionchat/mine/move"
        code, _loc, body = live.post(path, {"to": str(to), "mid": "c0000000a"}, token="tok")
        assert (code, json.loads(body)) == (409, {"error": "그 대화가 닫혔다"})
        big = b"x" * (console.MAX_POST_BYTES + 1)
        body, ctype = _multipart({"token": "tok", "to": str(to), "text": "글"}, "큰.bin", big)
        code, _head, body = live.request("POST", path, {"Content-Type": ctype}, body)
        assert code == 409 and seen[1] == (iid, "mine/move", [str(to)], [("img", "큰.bin", big)])
        assert live.post(path, {"to": str(to)}, token="bad")[0] == 403
        assert len(seen) == 2


# ── 고쳐 쓴 글을 옮기면 앞 글은 ───────────────────────────────────────────────

@pytest.mark.parametrize("state,want", [("hold", ("", None)), ("sent", "swap")])
def test_moving_the_rewrite_frees_the_old_message_unless_it_was_delivered(conn, env, iid, to, state, want):
    """여기서 안 간 글이 딴 대화로 갔으면 앞 글은 바뀐 것이 아니다. 이미 간 글이면 이 세션은 그 글을 따른다."""
    old = _sent(conn, iid, "앞 글", "c0000000a")
    new = _sent(conn, iid, "「앞 글」 대신 이 글을 따른다.\n\n뒷 글", "c0000000b", state=state)
    tracker.set_session_chat_fate(conn, old["id"], "swap", new["id"])
    _moved(env, conn, iid, to, new["mid"])
    r = _row(conn, old["id"])
    assert (r["fate"], r["fate_row"]) == (("swap", new["id"]) if want == "swap" else want)
    assert _row(conn, new["id"])["fate"] == "move"
    if state == "hold":                                       # 옮기기를 취소하면 글 칸의 글은 다시 그 앞 글을 대신한다
        code, got = _act(env, conn, iid, "mine/undo", new["mid"])
        assert (code, got["did"], got["swap"]) == (200, "cancel", old["mid"])


def test_resending_a_rewrite_does_not_overwrite_a_moved_message(conn, env, iid, to):
    old = _sent(conn, iid, "앞 글", "c0000000a")
    bad = _sent(conn, iid, "「앞 글」 대신 이 글을 따른다.\n\n뒷 글", "c0000000b", state="failed", reason="세션이 꺼졌다")
    _moved(env, conn, iid, to, old["mid"])
    there = _rows(conn, to)[0]
    assert _act(env, conn, iid, "resend", bad["mid"], sid=sd.SID)[0] == 200
    assert (_row(conn, old["id"])["fate"], _row(conn, old["id"])["fate_row"]) == ("move", there["id"])


# ── 1차 고침: 여기를 못 세웠으면 옮기지 않는다(I-1) ───────────────────────────

def _solo(conn, iid, tmp_path, monkeypatch, *more, cap=True):
    if cap:
        _cap()
    a = _sent(conn, iid)
    _record(tmp_path, monkeypatch, _opens(a["mid"]), *more)
    return a


def _shared(conn, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    _sent(conn, iid, "다른 글", "c0000000b")
    return a


def _live_drops(conn):
    return [r for r in _drops(conn) if r["state"] not in ("failed", "withdrawn")]


def _only_here(env, conn, iid, to, a, now=DUE + 60):
    """글은 여기에만 있고 여기는 하나도 안 바뀌었다 — 때가 지나도 받는 쪽에 안 간다."""
    n = len(env.posts)
    assert _row(conn, a["id"]) == a and sessionctl.marker(sd.SID) is None and _live_drops(conn) == []
    for _ in range(2):
        _tick(env, now)
    assert len(env.posts) == n and _files(conn, to) == []
    assert [r["state"] for r in _rows(conn, to) if r["state"] not in ("withdrawn",)] == []


def _hold_s(conn, sec):
    defaults.put(conn, "talk.hold_s", sec, auth.acting_user())


SEC = pytest.mark.parametrize("sec", ["5", "0"])


@SEC
@pytest.mark.parametrize("why", ["socket", "registry", "relay", "marker", "waiting", "asked"])
def test_a_passing_failure_refuses_and_changes_nothing(conn, env, iid, to, tmp_path, monkeypatch, sec, why):
    _hold_s(conn, sec)
    a = (_solo if why in ("marker", "relay") else _shared)(conn, iid, tmp_path, monkeypatch)
    kw, want = {}, 502
    if why == "socket":
        env.fail = 1
    elif why == "registry":
        kw = {"registry": None}
    elif why == "relay":
        monkeypatch.setattr(tracker, "relay_active", lambda c, n, now=None: {"id": 1} if int(n) == iid else None)
        want = 409
    elif why == "marker":
        monkeypatch.setattr(sessionctl, "put_marker", lambda *x: (_ for _ in ()).throw(OSError("꽉 찼다")))
    elif why == "waiting":
        env.up[sd.SID], env.fail = "waiting", 1
    else:
        # 목록에는 있는데 넣을 때 등록부를 못 읽는다
        monkeypatch.setattr(sentact, "send_drop", lambda *x: (502, {"error": "세션 목록을 못 물어봤다"}))
    before = len(_rows(conn, to))
    code, obj = _move(env, conn, iid, to, a["mid"], **kw)
    assert code == want and obj["error"] and set(obj) >= {"error"} and "ok" not in obj
    if why in ("registry", "relay"):
        assert len(_rows(conn, to)) == before                 # 미리 알 수 있는 것은 받는 쪽을 세우기 전에 거절한다
    _only_here(env, conn, iid, to, a)


def test_after_a_refusal_the_next_press_moves(conn, env, iid, to, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    env.fail = 1
    assert _move(env, conn, iid, to, a["mid"])[0] == 502
    got = _moved(env, conn, iid, to, a["mid"])
    assert got["did"] == "drop" and len(_live_drops(conn)) == 1
    assert [r["state"] for r in _rows(conn, to)] == ["withdrawn", "hold"]


@pytest.mark.parametrize("why,late", [("nogate", ""), ("terminal", ""), ("terminal-shared", ""), ("guard", ""), ("given", ""),
                                      ("answered", "answered"), ("answered-relay", "answered"), ("dead", "answered"),
                                      ("died-now", "answered"), ("failed", "answered"), ("unsure", "")])
def test_what_can_never_be_stopped_moves_and_says_so(conn, env, iid, to, tmp_path, monkeypatch, why, late):
    end = (td.turn_end(ts=T(4)),) if why.startswith("answered") else ()
    a = _solo(conn, iid, tmp_path, monkeypatch, *end, cap=why not in ("nogate", "terminal"))
    kw = {}
    if why in ("terminal-shared", "guard", "died-now"):
        _sent(conn, iid, "다른 글", "c0000000b")
    if why.startswith("terminal"):
        kw = {"registry": [{**sd.reg(status="busy"), "kind": "interactive"}, sd.reg(sid=sd.SID2, bg=BG2)]}
        monkeypatch.setattr(sessguard, "registry_rows", lambda **k: [{**sd.reg(status="busy"), "kind": "interactive"}])
    if why in ("terminal-shared", "died-now"):
        up = env.lookup
        monkeypatch.setattr(env, "lookup", lambda sid: None if sid == sd.SID else up(sid))
    if why == "died-now":                                     # 요청 머리에서 읽은 등록부에는 있는데 그새 꺼졌다
        kw = {"registry": [sd.reg(status="busy"), sd.reg(sid=sd.SID2, bg=BG2)]}
    if why == "guard":
        env.guard = lambda c, who, resume: "" if who == BG2 else "옛 조정자다"
    if why in ("given", "failed", "unsure"):
        reason = sessionchat.UNSURE_FAIL if why == "unsure" else ""
        conn.execute("UPDATE issue_session_chat SET state=?, reason=? WHERE id=?",
                     ("given" if why == "given" else "failed", reason, a["id"]))
        conn.commit()
        _record(tmp_path, monkeypatch)
    if why == "answered-relay":
        monkeypatch.setattr(tracker, "relay_active", lambda c, n, now=None: {"id": 1} if int(n) == iid else None)
    if why == "dead":
        env.up.pop(sd.SID)
    got = _moved(env, conn, iid, to, a["mid"], **kw)
    assert (got["did"], got["late"]) == ("copy", late)
    (there,) = _rows(conn, to)
    assert there["state"] == "hold" and (_row(conn, a["id"])["fate"], _row(conn, a["id"])["fate_row"]) == ("move", there["id"])
    assert _live_drops(conn) == [] and sessionctl.marker(sd.SID) is None


def test_moving_from_an_already_stopped_turn_says_stop(conn, env, iid, to, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    _undo(env, conn, iid, a["mid"])
    m = sessionctl.marker(sd.SID)
    assert _moved(env, conn, iid, to, a["mid"])["did"] == "stop" and sessionctl.marker(sd.SID) == m
    assert _moved(env, conn, iid, to, a["mid"])["did"] == "stop"             # 두 번 눌러도 같은 답이다


def _pokes(env, conn, to, seen):
    """놓는 사이에 타이머가 돌고, 받는 대화에서 바로 가는 글이 앞 글을 밀어낸다."""
    before = [b for _s, b in env.posts]
    env.tick(now=DUE + 60)
    chathold.flush(conn, to, deps=env.deps(), now=DUE + 60)
    seen.append([b for _s, b in env.posts] == before and [r["state"] for r in _rows(conn, to)] == ["hold"])


@SEC
@pytest.mark.parametrize("fails", [False, True])
def test_the_destination_waits_until_here_is_let_go(conn, env, iid, to, tmp_path, monkeypatch, sec, fails):
    _hold_s(conn, sec)
    a, seen, real = _shared(conn, iid, tmp_path, monkeypatch), [], sentact.send_drop

    def drop(*args):
        _pokes(env, conn, to, seen)
        env.fail = int(fails)
        got = real(*args)
        _pokes(env, conn, to, seen)
        return got
    monkeypatch.setattr(sentact, "send_drop", drop)
    code, obj = _move(env, conn, iid, to, a["mid"])
    assert seen == [True, True]
    if fails:
        assert code == 502
        return _only_here(env, conn, iid, to, a)
    assert (code, obj["did"]) == (200, "drop")
    assert _tick(env) == 1 and env.said()[-1] == A and len(env.posts) == 2        # 놓은 뒤에는 간다


@SEC
def test_an_exception_before_anything_happened_changes_nothing(conn, env, iid, to, tmp_path, monkeypatch, sec):
    _hold_s(conn, sec)
    a, seen, real = _solo(conn, iid, tmp_path, monkeypatch), [], sessionctl.stop

    def boom(*args, **kw):
        _pokes(env, conn, to, seen)
        raise RuntimeError("터졌다")
    monkeypatch.setattr(sessionctl, "stop", boom)
    code, obj = _move(env, conn, iid, to, a["mid"])
    assert code == 500 and "터졌다" in obj["error"] and seen == [True]
    _only_here(env, conn, iid, to, a)
    monkeypatch.setattr(sessionctl, "stop", real)
    assert _moved(env, conn, iid, to, a["mid"])["did"] == "stop"             # 둘째 누름이 여기를 세운다
    assert sessionctl.marker(sd.SID) is not None


@SEC
@pytest.mark.parametrize("how", ["cancel", "stop", "drop"])
def test_an_exception_after_here_was_let_go_still_delivers(conn, env, iid, to, tmp_path, monkeypatch, sec, how):
    """놓은 뒤의 예외 — 받는 쪽을 거두면 글이 어디에도 없다."""
    _hold_s(conn, sec)
    a = _sent(conn, iid, state="hold", due="2026-09-25T20:30:10.000") if how == "cancel" else \
        (_solo if how == "stop" else _shared)(conn, iid, tmp_path, monkeypatch)
    if how == "cancel":
        monkeypatch.setattr(sentact, "_out", lambda *x, **kw: (_ for _ in ()).throw(RuntimeError("터졌다")))
    else:
        real = tracker.set_session_chat_fate

        def fate(c, cid, value, *args, **kw):
            if value in ("stop", "drop"):
                raise RuntimeError("터졌다")
            return real(c, cid, value, *args, **kw)
        monkeypatch.setattr(tracker, "set_session_chat_fate", fate)
    got = _moved(env, conn, iid, to, a["mid"])
    (there,) = _rows(conn, to)
    assert got["did"] == how and (_row(conn, a["id"])["fate"], _row(conn, a["id"])["fate_row"]) == ("move", there["id"])
    assert len(_live_drops(conn)) == (how == "drop") and (sessionctl.marker(sd.SID) is not None) == (how == "stop")
    assert _tick(env) == 1 and env.said()[-1] == A


def test_a_drop_that_went_but_was_not_recorded_counts_as_dropped(conn, env, iid, to, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    monkeypatch.setattr(sentact, "send_drop", lambda *x: (500, {"error": "글은 갔는데 기록을 못 남겼다", "mid": "c0000000z"}))
    assert _moved(env, conn, iid, to, a["mid"])["did"] == "drop" and _rows(conn, to)[0]["state"] == "hold"


@SEC
def test_a_copy_that_cannot_be_withdrawn_now_is_never_handed_over(conn, env, iid, to, tmp_path, monkeypatch, sec):
    """거절했는데 잠긴 DB 라 받는 쪽도 못 거뒀다 — 타이머가 넘기지 않고 마저 거둔다."""
    import sqlite3
    _hold_s(conn, sec)
    a = _shared(conn, iid, tmp_path, monkeypatch)
    env.fail, real, lock = 1, tracker.set_session_chat_state, [1]

    def state(c, cid, value, **kw):
        if lock and value == "withdrawn":
            raise sqlite3.OperationalError("database is locked")
        return real(c, cid, value, **kw)
    monkeypatch.setattr(tracker, "set_session_chat_state", state)
    assert _move(env, conn, iid, to, a["mid"])[0] == 502
    _tick(env, DUE + 60)
    assert env.posts == [] and _rows(conn, to)[0]["state"] == "hold"
    lock.clear()
    _only_here(env, conn, iid, to, a)
    assert _rows(conn, to)[0]["state"] == "withdrawn"


@SEC
def test_a_console_death_in_between_still_delivers(conn, env, iid, to, tmp_path, monkeypatch, sec):
    _hold_s(conn, sec)
    a = _solo(conn, iid, tmp_path, monkeypatch)

    class Dead(BaseException):
        pass
    monkeypatch.setattr(sessionctl, "stop", lambda *x, **kw: (_ for _ in ()).throw(Dead()))
    monkeypatch.setattr(chathold, "unpin", lambda *x, **kw: None)              # 죽은 프로세스는 뒤처리를 못 한다
    with pytest.raises(Dead):
        _move(env, conn, iid, to, a["mid"])
    for name in ("_pinned", "_until"):                                         # 새 프로세스 — 메모리는 비었다
        monkeypatch.setattr(chathold, name, {})
    assert chathold.boot(conn) == 1 and _tick(env) == 1 and env.said() == [A]


def test_pins_do_not_pile_up(conn, env, iid, to, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    env.fail = 1
    _move(env, conn, iid, to, a["mid"])
    _moved(env, conn, iid, to, a["mid"])
    monkeypatch.setattr(tracker, "add_session_chat", lambda *x, **kw: (_ for _ in ()).throw(RuntimeError("터졌다")))
    with pytest.raises(RuntimeError):
        chathold.keep(conn, to, sd.SID2, "글", [], sec=5, now=sd.NOW, pin=True)
    assert chathold._pinned == {}


# ── 1차 고침: 다시 옮긴 글은 한 곳에만 간다(I-2) ──────────────────────────────

@pytest.mark.parametrize("state", ["hold", "after", "held", "parked"])
def test_moving_again_withdraws_the_first_destination(conn, env, iid, to, state):
    other = _talk(conn, "다른 이슈", sd.SID2, BG2)
    a, _fid = _with_file(conn, iid)
    _moved(env, conn, iid, to, a["mid"])
    first = _rows(conn, to)[0]
    if state == "parked":
        assert tracker.repark_chat(conn, first["id"], kind="after", only_from="hold") == 1
    else:
        conn.execute("UPDATE issue_session_chat SET state=? WHERE id=?", (state, first["id"]))
        conn.commit()
    got = _moved(env, conn, iid, other, a["mid"])
    (there,) = _rows(conn, other)
    assert (got["did"], got["late"]) == ("cancel", "") and _row(conn, first["id"])["state"] == "withdrawn" and _files(conn, to) == []
    assert _row(conn, a["id"])["fate_row"] == there["id"]
    _tick(env)
    assert len(env.posts) == 1 and A in env.posts[0][1] and _row(conn, there["id"])["state"] == "sent"


@pytest.mark.parametrize("state,late", [("sent", "moved"), ("waking", "moved"), ("sched", "moved"), ("queue", "moved"), ("failed", ""),
                                        ("withdrawn", ""), ("on", "moved")])
def test_moving_again_after_the_first_went_says_so(conn, env, iid, to, state, late):
    other = _talk(conn, "다른 이슈", sd.SID2, BG2)
    a = _sent(conn, iid, state="hold")
    _moved(env, conn, iid, to, a["mid"])
    first = _rows(conn, to)[0]
    if state == "queue":                                      # 옛 세션 큐의 글 — 그 세션이 아직 읽을 수 있다
        conn.execute("UPDATE issue_session_chat SET state='sent' WHERE id=?", (first["id"],))
        assert tracker.repark_chat(conn, first["id"], kind="queue", only_from="sent") == 1
    else:
        conn.execute("UPDATE issue_session_chat SET state=?, fate=? WHERE id=?",
                     ("withdrawn" if state == "on" else state, "move" if state == "on" else "", first["id"]))
        conn.commit()
    before = _row(conn, first["id"])
    got = _moved(env, conn, iid, other, a["mid"])
    assert got["late"] == late and _row(conn, first["id"]) == before
    assert _row(conn, a["id"])["fate_row"] == _rows(conn, other)[0]["id"]


def test_moving_again_when_the_first_cannot_be_checked_changes_nothing(conn, env, iid, to, monkeypatch):
    other = _talk(conn, "다른 이슈", sd.SID2, BG2)
    a = _sent(conn, iid, state="hold")
    _moved(env, conn, iid, to, a["mid"])
    first, here, real = _rows(conn, to)[0], _row(conn, a["id"]), tracker.set_session_chat_state

    def state(c, cid, value, **kw):
        if cid == first["id"]:
            raise RuntimeError("터졌다")
        return real(c, cid, value, **kw)
    monkeypatch.setattr(tracker, "set_session_chat_state", state)
    assert _move(env, conn, iid, other, a["mid"])[0] == 500
    assert _row(conn, a["id"]) == here and _rows(conn, other)[0]["state"] == "withdrawn" and _row(conn, first["id"]) == first


# ── 1차 고침: 작은 것 ─────────────────────────────────────────────────────────

def test_composer_move_that_fails_leaves_no_row_here(conn, env, iid, to, monkeypatch):
    import sqlite3
    monkeypatch.setattr(chathold, "keep", lambda *x, **kw: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    code, obj = _move(env, conn, iid, to, text="글", files=[{"filename": "새.txt", "data": b"new"}])
    assert code == 500 and _rows(conn, iid) == [] and _files(conn, iid) == [] and _files(conn, to) == []


@SEC
def test_composer_move_whose_row_here_fails_is_taken_back(conn, env, iid, to, monkeypatch, sec):
    _hold_s(conn, sec)
    real = tracker.add_session_chat

    def add(c, n, *args, **kw):
        if int(n) == iid:
            env.tick(now=DUE + 60)
            raise RuntimeError("터졌다")
        return real(c, n, *args, **kw)
    monkeypatch.setattr(tracker, "add_session_chat", add)
    assert _move(env, conn, iid, to, text="글", files=[{"filename": "새.txt", "data": b"new"}])[0] == 500
    _tick(env, DUE + 60)
    assert env.posts == [] and [r["state"] for r in _rows(conn, to)] == ["withdrawn"]
    assert _files(conn, iid) == [] and _files(conn, to) == []


def test_composer_move_checks_this_conversation(conn, env, iid, to):
    assert _move(env, conn, 999999, to, text="글")[0] == 404
    assert _move(env, conn, iid, to, text="글", sid=sd.SID2)[0] == 400           # 받는 대화의 세션이다
    assert _move(env, conn, iid, to, text="글", sid="아무거나")[0] == 400
    assert _rows(conn, to) == [] and _rows(conn, iid) == []
    got = _moved(env, conn, iid, to, text="글")                                 # 안 실으면 기본 받는 세션이다
    assert (got["did"], got["late"], _rows(conn, iid)[0]["sid"]) == ("cancel", "", sd.SID)


@pytest.mark.parametrize("op", ["mine/undo", "mine/take"])
def test_a_cancel_during_a_move_waits_for_it(conn, env, iid, to, monkeypatch, op):
    """다른 기기가 옮기는 도중에 취소한다 — 글을 돌려받으면 받는 쪽에는 안 간다."""
    import threading
    a, out, real = _sent(conn, iid, state="hold", due="2026-09-25T20:30:10.000"), [], chathold.keep

    def other():
        with contextlib.closing(tracker.connect()) as c:
            out.append(_act(env, c, iid, op, a["mid"]))
    th = threading.Thread(target=other)

    def keep(*args, **kw):
        th.start()
        th.join(0.3)
        assert out == []                                      # 옮기기가 끝나기를 기다린다
        return real(*args, **kw)
    monkeypatch.setattr(chathold, "keep", keep)
    _moved(env, conn, iid, to, a["mid"])
    th.join(10)
    assert out[0][1]["did"] == "cancel" and out[0][1]["text"] == A
    assert _rows(conn, to)[0]["state"] == "withdrawn" and _row(conn, a["id"])["fate"] == ""
    assert _tick(env) == 0 and env.posts == []


def test_a_cancel_does_not_wait_for_another_handover(conn, env, iid):
    """앞 글을 넣는 느린 소켓이나 끄기가 자리를 잡고 있어도 취소는 바로 이긴다."""
    import threading
    a, held, go = _sent(conn, iid, state="hold"), threading.Event(), threading.Event()

    def busy():
        with chathold.lock(iid):
            held.set()
            go.wait(10)
    th = threading.Thread(target=busy)
    th.start()
    held.wait(10)
    out = []
    un = threading.Thread(target=lambda: out.append(_quick(env, iid, a["mid"])))
    un.start()
    un.join(5)
    alive = un.is_alive()
    go.set()
    th.join(10)
    un.join(10)
    assert not alive and out[0][1]["did"] == "cancel"


def _quick(env, iid, mid):
    with contextlib.closing(tracker.connect()) as c:
        return _act(env, c, iid, "mine/undo", mid)


def test_a_cancel_does_not_wait_for_a_move_of_another_message(conn, env, iid, to):
    """m1 을 옮기는데 앞 글을 넣는 느린 소켓이 자리를 잡고 있다 — 그래도 m2 의 취소는 바로 이긴다(이슈 #20705)."""
    import threading
    a, b = _sent(conn, iid, state="hold"), _sent(conn, iid, "뒷 글", "c0000000b", state="hold")
    held, go, out, moved = threading.Event(), threading.Event(), [], []

    def busy():
        with chathold.lock(iid):
            held.set()
            go.wait(10)

    def mover():
        with contextlib.closing(tracker.connect()) as c:
            moved.append(_move(env, c, iid, to, a["mid"]))
    th, mv = threading.Thread(target=busy), threading.Thread(target=mover)
    th.start()
    held.wait(10)
    mv.start()
    mv.join(0.3)                                      # 옮기기는 자리를 기다린다
    un = threading.Thread(target=lambda: out.append(_quick(env, iid, b["mid"])))
    un.start()
    un.join(5)
    alive = un.is_alive()
    go.set()
    for t in (th, mv, un):
        t.join(10)
    assert not alive and out[0][1]["did"] == "cancel" and moved[0][0] == 200


def test_move_takes_a_waiting_temp_row_before_the_child(conn, env, iid, to):
    """임시 조수를 띄우기 전의 글은 옮길 수 있다 — 여기서는 취소되고 임시 조수는 안 뜬다."""
    a = _sent(conn, iid, state="temp", due=chathold._stamp(round((sd.NOW + 4) * 1000)))
    got = _moved(env, conn, iid, to, a["mid"])
    assert (got["did"], got["late"]) == ("cancel", "")
    row = _row(conn, a["id"])
    assert (row["state"], row["fate"]) == ("withdrawn", "move") and row["child_id"] is None
    assert [r["text"] for r in _rows(conn, to)] == [A]


@pytest.mark.parametrize("due,child", [("", None), ("2026-09-25T20:30:10.000", 999)])
def test_move_refuses_a_temp_row_that_is_being_started(conn, env, iid, to, due, child):
    a = _sent(conn, iid, state="temp", due=due)
    if child:
        tracker.set_session_chat_state(conn, a["id"], "temp", child_id=child)
    assert _move(env, conn, iid, to, a["mid"]) == (409, {"error": sentact.NO_TEMP})
    assert _row(conn, a["id"])["state"] == "temp" and _rows(conn, to) == []


def test_undo_move_keeps_the_swap(conn, env, iid, to):
    old = _sent(conn, iid, "앞 글", "c0000000a")
    new = _sent(conn, iid, "「앞 글」 대신 이 글을 따른다.\n\n뒷 글", "c0000000b")
    tracker.set_session_chat_fate(conn, old["id"], "swap", new["id"])
    env.up.pop(sd.SID)
    _moved(env, conn, iid, to, old["mid"])
    _undo(env, conn, iid, old["mid"])
    assert (_row(conn, old["id"])["fate"], _row(conn, old["id"])["fate_row"]) == ("swap", new["id"])


def test_undo_move_does_not_revive_a_dead_swap(conn, env, iid, to):
    old = _sent(conn, iid, "앞 글", "c0000000a")
    new = _sent(conn, iid, "「앞 글」 대신 이 글을 따른다.\n\n뒷 글", "c0000000b", state="after")
    tracker.set_session_chat_fate(conn, old["id"], "swap", new["id"])
    env.up.pop(sd.SID)
    _moved(env, conn, iid, to, old["mid"])
    tracker.set_session_chat_state(conn, new["id"], "failed", reason="x")      # 옮겨 둔 사이 고친 글이 못 갔다
    _undo(env, conn, iid, old["mid"])
    assert _row(conn, old["id"])["fate"] == ""


@pytest.mark.parametrize("state,st", [("failed", "lost"), ("withdrawn", "lost"), ("sent", "sent"), (None, None)])
def test_a_late_undo_says_where_the_message_is(conn, env, iid, to, state, st):
    a = _sent(conn, iid, state="hold")
    _moved(env, conn, iid, to, a["mid"])
    there = _rows(conn, to)[0]
    conn.execute(*(("DELETE FROM issue_session_chat WHERE id=?", (there["id"],)) if state is None else
                   ("UPDATE issue_session_chat SET state=? WHERE id=?", (state, there["id"]))))
    conn.commit()
    got = _undo(env, conn, iid, a["mid"])
    assert (got["did"], got["late"]) == ("", "moved") and (got["moved"] or {}).get("st") == st
    assert got["moved"] == sentact.moved_of(conn, _row(conn, a["id"]))


def test_dests_leaves_out_issues_without_a_session(conn, env, iid, to):
    bare = _talk(conn, "받는 이슈인데 세션이 없다")
    tracker.add_session_chat(conn, bare, "", "m1", "socket", "x", [])
    sec = _talk(conn, "[조수] 관제소", tags="조수")
    assert {bare, sec}.isdisjoint(r["iid"] for r in _dests(conn, env, here=iid)["rows"])
    assert [r["iid"] for r in _dests(conn, env, q="받는 이슈", here=iid)["rows"]] == [to]
    assert _dests(conn, env, q=str(bare), here=iid)["rows"] == []


@pytest.mark.parametrize("reg,asks", [([], 0), (None, 1)])
def test_dests_route_asks_for_sessions_only_without_the_registry(conn, env, iid, to, monkeypatch, reg, asks):
    n = []
    monkeypatch.setattr(config, "BASE_PATH", "")
    with LiveConsole() as live:
        monkeypatch.setattr(console, "_agents_or_none", lambda: n.append(1) or (env.agents(), ""))
        monkeypatch.setattr(console, "peek_agents", lambda age: (None, 0))
        monkeypatch.setattr(console, "_registry_or_none", lambda: (reg, ""))
        n.clear()
        code, body = live.get(f"/talk/dests?here={iid}&q={to}")
    assert code == 200 and json.loads(body)["rows"][0]["iid"] == to and len(n) == asks


# ── 2차 고침 ──────────────────────────────────────────────────────────────────

def test_a_moved_message_does_not_wait_for_a_background_command(conn, env, iid, to):
    """받는 쪽의 턴은 끝났고 명령만 돈다 — 5초 뒤 바로 간다."""
    a = _sent(conn, iid, state="hold")
    env.up[sd.SID2] = "shell"
    _moved(env, conn, iid, to, a["mid"])
    assert _tick(env) == 1 and _rows(conn, to)[0]["state"] == "sent" and env.said() == [A]


@pytest.mark.parametrize("relay", [False, True])
def test_a_moved_message_waits_for_the_turn_but_not_for_the_command(conn, env, iid, to, relay):
    """`relay` 는 들고 있던 글을 새 세션으로 넘기며 「끝난 뒤」로 건 것이다."""
    import forcerelay
    a = _sent(conn, iid, state="hold")
    env.up[sd.SID2] = "busy"
    _moved(env, conn, iid, to, a["mid"])
    there = _rows(conn, to)[0]
    if relay:
        assert tracker.repark_chat(conn, there["id"], kind="after", only_from="hold") == 1
        assert forcerelay.deliver(conn, to, sid=sd.SID2, sock="/s/new", post=env.post, n_new=2) == 1
    else:
        assert _tick(env) == 1
    assert _row(conn, there["id"])["state"] == "after" and env.posts == []
    sock = env.tmp / "s"
    sock.write_text("")
    for status, went in (("busy", None), ("shell", True)):
        reg = lambda broken=None, st=status: [{**sd.reg(sid=sd.SID2, bg=BG2, status=st), "sock": str(sock)}]            # noqa: E731
        assert sessionchat.run_after(_after_job(conn, there["id"]), registry=reg, post=env.post)[2].get("sent") is went
    assert len(env.posts) == 1


def test_moving_a_parked_message_withdraws_its_parked_drop(conn, env, iid, to, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    assert _undo(env, conn, iid, a["mid"])["did"] == "drop"
    (drop,) = _drops(conn)
    for r in (a, drop):
        assert tracker.repark_chat(conn, r["id"], kind="queue", only_from="sent") == 1
    del env.up[sd.SID]
    got = _moved(env, conn, iid, to, a["mid"])
    assert got["did"] == "cancel" and _row(conn, drop["id"])["state"] == "withdrawn"
    assert (_row(conn, a["id"])["fate"], _row(conn, a["id"])["fate_row"]) == ("move", _rows(conn, to)[0]["id"])


def test_old_number_message_is_moved_from_the_new_number(conn, env, iid, to):
    """팀으로 올려 번호가 바뀐 대화의 옛 글(이슈 #20705) — 새 번호 화면에서 옮긴다."""
    a = _sent(conn, iid, state="after")
    new = _promote(conn, iid)
    got = _moved(env, conn, new, to, a["mid"])
    (there,) = _rows(conn, to)
    assert (got["did"], there["text"]) == ("cancel", A)
    assert (_row(conn, a["id"])["state"], _row(conn, a["id"])["fate"], _row(conn, a["id"])["fate_row"]) == ("withdrawn", "move", there["id"])


def test_move_copies_an_old_number_file_from_the_new_number(conn, env, iid, to):
    import migrate
    import teampromote
    a, fid = _with_file(conn, iid)
    new = tracker.create(conn, "올린 것", size="S")
    conn.execute(migrate.MAP_SCHEMA)
    conn.commit()
    teampromote.rebind_after_promote(conn, iid, new)
    migrate.seal_one(conn, iid, new, f"/issues/{new}")
    _moved(env, conn, new, to, a["mid"])
    (there,) = _rows(conn, to)
    (nfid,) = _fids(there)
    assert issue_file.read(conn, to, nfid) == b"abc" and issue_file.read(conn, iid, fid) == b"abc"


def test_move_from_the_composer_copies_an_old_number_file(conn, env, iid, to):
    import migrate
    import teampromote
    fid = issue_file.save(conn, iid, "표.txt", b"abc")
    new = tracker.create(conn, "올린 것", size="S")
    conn.execute(migrate.MAP_SCHEMA)
    conn.commit()
    teampromote.rebind_after_promote(conn, iid, new)
    migrate.seal_one(conn, iid, new, f"/issues/{new}")
    _moved(env, conn, new, to, text="글 칸", fids=str(fid), sid=sd.SID)
    (there,) = _rows(conn, to)
    (nfid,) = _fids(there)
    assert issue_file.read(conn, to, nfid) == b"abc"
