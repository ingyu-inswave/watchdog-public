"""끊긴 PC 에서 옮긴 이슈가 자리를 기다릴 때(이슈 #20676 판 7) — 기다리는 까닭을 말한다."""
import time

import batch
import driver
import farwait
import flow
import flow_view
import launchgate
import pclost_view
import pcpick
import tracker
from test_pcleave import conn, local, ready, site, two, wd  # noqa: F401
from test_pcmove_facts import worker_known  # noqa: F401
from test_pcmove_go import lab  # noqa: F401
from test_pcmove_mark import lost  # noqa: F401


# ── 자리를 기다리는 까닭 ────────────────────────────────────────────────────

ROOM = "w2 에 자리가 없어 기다린다"


def turn(conn, iid):  # noqa: F811
    """배치의 차례."""
    return batch.resume_on_pc(conn, [dict(tracker.get(conn, iid))])


def said(conn, iid, why):  # noqa: F811
    return [t for t, in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,)) if t.startswith(farwait.HEAD) and why in t]


def events(conn, iid):  # noqa: F811
    return conn.execute("SELECT COUNT(*) FROM session_event WHERE issue_id=? AND kind=?", (iid, tracker.PC_WAIT_EV)).fetchone()[0]


def note(conn, iid):  # noqa: F811
    row = {"iid": iid, "bucket": "wait"}
    pclost_view.attach(conn, [row], time.time())
    return row["note"]


def test_a_moved_issue_says_it_waits_for_a_seat(lab, conn, lost):  # noqa: F811
    lab.full = {"w2"}
    lab.go()
    assert farwait.read(conn, lost).why == ROOM and note(conn, lost) == ["자리가 찼다 · w1 에서 w2 로 옮겨 왔다"]
    n = events(conn, lost)
    for _ in range(3):
        turn(conn, lost)
    assert said(conn, lost, ROOM) == [f"{farwait.HEAD} {ROOM} — {farwait.ROOM_TAIL}"] and events(conn, lost) == n
    lab.full = set()
    turn(conn, lost)
    assert lab.launched == [(lost, "w2")] and note(conn, lost) == ["w1 에서 w2 로 옮겨 왔다"]


def test_the_reason_stays_when_the_first_pc_is_back(lab, conn, lost):  # noqa: F811
    """옮겨 왔다는 말은 w1 이 돌아오면 사라진다. 이슈는 그대로 w2 의 자리를 기다린다. 끊긴 지 5분 안 된 PC 에서 옮긴 때도 같다."""
    def row():
        return next(r for r in flow_view._build(None)[0] if r["iid"] == lost)
    lab.full = {"w2"}
    lab.go()
    conn.execute("UPDATE pc_move SET back_at='2026-12-26T00:00:00'")
    conn.commit()
    r = row()
    assert r["note"].count("w2: 자리가 찼다") == 1 and flow.PC_WAIT in r["why"] and "lostpc" not in r
    pclost_view.attach(conn, [r], time.time())
    assert r["note"].count("w2: 자리가 찼다") == 1
    lab.full = set()
    turn(conn, lost)
    assert not any("자리가" in n for n in row()["note"])


def test_a_seat_that_went_while_launching_is_said_too(lab, conn, lost, monkeypatch):  # noqa: F811
    """보고 띄우는 사이에 찼다 — 발사 문이 말한 까닭이다. 까닭이 번갈아 바뀌어도 로그는 까닭마다 한 줄이다."""
    why = [pcpick.FULL]
    monkeypatch.setattr(batch, "_launch_parked", lambda *a, **k: launchgate.held_line(why[0]))
    lab.go()
    for why[0] in (ROOM, pcpick.FULL, ROOM):
        turn(conn, lost)
        assert farwait.read(conn, lost).why == why[0] and farwait.read(conn, lost).round and not farwait.read(conn, lost).taken
    assert len(said(conn, lost, "자리가")) == 2


def test_a_seat_that_came_back_is_no_longer_the_reason(lab, conn, lost, monkeypatch):  # noqa: F811
    """자리는 났는데 다른 까닭으로 이번 차례에 못 띄운다."""
    lab.full = {"w2"}
    lab.go()
    lab.full = set()
    monkeypatch.setattr(driver, "refusal", lambda *a, **kw: "발사가 막혔다")
    turn(conn, lost)
    assert farwait.read(conn, lost).round and note(conn, lost) == ["w1 에서 w2 로 옮겨 왔다"]
