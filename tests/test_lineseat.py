"""줄의 자리(`lineseat`, 이슈 #20701) — 붙어 기다릴 수 없는 쪽이 원장에 두고 가는 행. 차례를 주는 펌프는 `test_linepump.py`."""
import json
import sqlite3
import threading

import pytest

import heavyline
import lineseat
import owner
import pcrun
import pcs
import tracker

NOW = 1_765_335_600.0


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _stand(conn, waiter="merge:7", *, now=NOW, tower=True, remote=True, **kw):
    return lineseat.stand(conn, waiter, **{"repo": "demo", "kind": "k", "caller": "merge", "label": "t", "issue_id": None,
                                           "now": now, "tower": tower, "remote": remote, **kw})


def _row(conn, rid):
    return dict(conn.execute("SELECT * FROM pc_run WHERE id=?", (rid,)).fetchone())


def _call(conn, rid, pc="lg", *, at=NOW):
    conn.execute("UPDATE pc_run SET pc=?, called=?, beat=? WHERE id=?", (pc, int(at), int(at), rid))
    conn.commit()


def test_stand_twice_is_one_seat(conn):
    a = _stand(conn, came=NOW - 500, tower=False, issue_id=3, sha="a" * 40)
    assert _stand(conn, now=NOW + 5000, came=NOW - 9) == a
    row = _row(conn, a)
    assert (row["came"], row["waiter"], row["state"], row["fired"], row["issue_id"]) == (int(NOW - 500), "merge:7", "queued", 0, 3)
    assert json.loads(row["line"]) == {"tower": False, "remote": True, "skip": [], "gone": 0}
    other = _stand(conn, "job:7", caller="batch")
    assert other != a and _row(conn, other)["came"] == int(NOW)


def test_threads_standing_together_share_one_seat(conn):
    start, got = threading.Barrier(6), []

    def go():
        c = tracker.connect()
        try:
            start.wait(10)
            got.append(_stand(c))
        finally:
            c.close()
    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert len(got) == 6 and len(set(got)) == 1


@pytest.mark.parametrize("waiter", ["", "merge:", "merge:x", "session:3", "job:3 "])
def test_only_the_three_kinds_of_waiter_may_stand(conn, waiter):
    with pytest.raises(ValueError):
        _stand(conn, waiter)


def test_dead_runner_does_not_hold_the_seat(conn):
    a = _stand(conn)
    _call(conn, a)
    assert lineseat.take(conn, a, now=NOW) == "lg"
    assert _stand(conn, now=NOW + pcs.RUN_STALE_S) == a
    b = _stand(conn, now=NOW + pcs.RUN_STALE_S + 1)
    assert b != a and lineseat.seats(conn, now=NOW + pcs.RUN_STALE_S + 1)["merge:7"]["id"] == b


def test_seats_say_where_the_call_stands(conn):
    ids = {n: _stand(conn, f"merge:{n}") for n in (1, 2, 3, 4)}
    job = _stand(conn, "job:1", caller="batch")
    _call(conn, ids[2])
    _call(conn, ids[3])
    lineseat.take(conn, ids[3], now=NOW)
    lineseat.end(conn, ids[4], "cancelled", now=NOW)

    def calls(now, prefix="merge:"):
        return {w: r["call"] for w, r in lineseat.seats(conn, prefix=prefix, now=now).items()}
    assert calls(NOW + 60) == {"merge:1": "waiting", "merge:2": "called", "merge:3": "running"}
    assert calls(NOW + heavyline.CALL_S)["merge:2"] == "waiting"
    assert calls(NOW + pcrun.LINE_BLIND_S)["merge:1"] == "waiting"
    assert calls(NOW + pcrun.LINE_BLIND_S + 1) == {"merge:1": "blind", "merge:2": "blind"}
    assert lineseat.seats(conn, now=NOW)["job:1"]["id"] == job


def test_only_one_takes_a_call(conn):
    rid = _stand(conn, came=NOW - 90)
    _call(conn, rid)
    start, got = threading.Barrier(8), []

    def go():
        c = tracker.connect()
        try:
            start.wait(10)
            got.append(lineseat.take(c, rid, now=NOW + 10))
        finally:
            c.close()
    threads = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert sorted(got) == [""] * 7 + ["lg"]
    row = _row(conn, rid)
    assert (row["state"], row["waited"], row["started"]) == ("running", 100, pcs._stamp(NOW + 10))


def test_late_call_is_not_taken(conn):
    rid = _stand(conn)
    assert lineseat.take(conn, rid, now=NOW) == ""                      # 아직 안 불렸다
    _call(conn, rid, at=NOW - heavyline.CALL_S - 1)
    assert lineseat.take(conn, rid, now=NOW) == ""
    assert _row(conn, rid)["state"] == "queued"


def test_a_blind_seat_is_taken_here_once(conn):
    rid = _stand(conn)
    late = NOW + pcrun.LINE_BLIND_S + 1
    assert not lineseat.take_blind(conn, rid, "tower", now=late - 1)
    assert lineseat.take_blind(conn, rid, "tower", now=late)
    assert not lineseat.take_blind(conn, rid, "tower", now=late)
    row = _row(conn, rid)
    assert (row["state"], row["pc"], row["beat"]) == ("running", "tower", int(late))


def test_back_keeps_when_it_came(conn):
    rid = _stand(conn, came=NOW - 500)
    _call(conn, rid)
    lineseat.take(conn, rid, now=NOW)
    lineseat.back(conn, rid, "줄 밖의 시험이 돈다", now=NOW + 5)
    row = _row(conn, rid)
    assert (row["state"], row["pc"], row["called"], row["came"], row["note"]) == ("queued", "", 0, int(NOW - 500), "줄 밖의 시험이 돈다")
    assert (row["started"], row["waited"]) == ("", 0)                   # 다시 돌 때의 시각으로 잰다
    assert _stand(conn, now=NOW + 9) == rid
    _call(conn, rid, at=NOW + 20)
    assert lineseat.take(conn, rid, now=NOW + 20) == "lg" and _row(conn, rid)["waited"] == 520


def test_back_does_not_revive_a_finished_run(conn):
    rid = _stand(conn)
    lineseat.end(conn, rid, "cancelled", now=NOW)
    lineseat.back(conn, rid, "늦은 말", now=NOW)
    assert _row(conn, rid)["state"] == "cancelled"


def test_end_closes_a_running_row(conn):
    rid = _stand(conn)
    _call(conn, rid)
    lineseat.take(conn, rid, now=NOW)
    lineseat.end(conn, rid, "done", now=NOW + 60, rc=1, note="빨강")
    lineseat.end(conn, rid, "failed", now=NOW + 90, rc=9, note="두 번째")
    row = _row(conn, rid)
    assert (row["state"], row["rc"], row["note"], row["ended"]) == ("done", 1, "빨강", pcs._stamp(NOW + 60))


def test_end_leaves_a_row_that_went_back(conn):
    rid = _stand(conn)
    _call(conn, rid)
    lineseat.take(conn, rid, now=NOW)
    pcs.run_update(conn, rid, now=NOW + 5, state="queued", pc="")       # `pc-run` 이 줄로 되돌렸다
    lineseat.end(conn, rid, "done", now=NOW + 6)
    assert _row(conn, rid)["state"] == "queued"
    lineseat.end(conn, rid, "cancelled", now=NOW + 7)
    assert _row(conn, rid)["state"] == "cancelled"


def test_beating_touches_only_a_running_row(conn, monkeypatch):
    monkeypatch.setattr(lineseat, "BEAT_S", 0.01)
    beats, real = threading.Semaphore(0), lineseat._beat
    monkeypatch.setattr(lineseat, "_beat", lambda rid: (real(rid), beats.release()))
    waiting, running = _stand(conn, "merge:1"), _stand(conn, "merge:2")
    _call(conn, running)
    lineseat.take(conn, running, now=NOW)
    for rid in (waiting, running):
        with lineseat.beating(rid):
            assert beats.acquire(timeout=10)
    assert _row(conn, waiting)["beat"] == int(NOW) and _row(conn, running)["beat"] > NOW


def test_beating_survives_a_broken_db(monkeypatch):
    tried = threading.Semaphore(0)

    def broken(*_a, **_k):
        tried.release()
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(lineseat, "BEAT_S", 0.01)
    monkeypatch.setattr(tracker, "connect_plain", broken)
    with lineseat.beating(1):
        assert tried.acquire(timeout=10) and tried.acquire(timeout=10)      # 한 번 실패해도 다시 친다


def test_old_db_gets_the_seat_columns(tmp_path):
    """판 1 의 DB(차례 칸까지만 있다)도 새 칸이 같은 순서로 붙는다."""
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE pc_run (id INTEGER PRIMARY KEY AUTOINCREMENT, pc TEXT NOT NULL DEFAULT '', "
                "run_id TEXT NOT NULL DEFAULT '', repo TEXT NOT NULL, kind TEXT NOT NULL, issue_id INTEGER, "
                "caller TEXT NOT NULL, label TEXT NOT NULL DEFAULT '', sha TEXT NOT NULL DEFAULT '', "
                "state TEXT NOT NULL DEFAULT 'queued', rc INTEGER, note TEXT NOT NULL DEFAULT '', queued TEXT NOT NULL, "
                "started TEXT NOT NULL DEFAULT '', ended TEXT NOT NULL DEFAULT '', beat INTEGER NOT NULL DEFAULT 0, "
                "came INTEGER NOT NULL DEFAULT 0, called INTEGER NOT NULL DEFAULT 0, waited INTEGER NOT NULL DEFAULT 0, "
                "line TEXT NOT NULL DEFAULT '')")
    old.execute("INSERT INTO pc_run(repo, kind, caller, queued) VALUES ('demo', 'k', 'session', 'x')")
    old.commit()
    old.close()
    c = tracker.connect(path)
    try:
        row = dict(c.execute("SELECT * FROM pc_run").fetchone())
        fresh = [r[1] for r in c.execute("PRAGMA table_info(pc_run)")]
    finally:
        c.close()
    assert (row["repo"], row["waiter"], row["fired"]) == ("demo", "", 0)
    c = tracker.connect(str(tmp_path / "new.db"))
    try:
        assert [r[1] for r in c.execute("PRAGMA table_info(pc_run)")] == fresh
    finally:
        c.close()


def _pcs(conn, monkeypatch, *names):
    monkeypatch.setattr(pcs, "rows", lambda c: [{"name": n, "ssh": "local" if n == "hub1" else f"u@{n}"} for n in names])


def test_this_machine_is_the_worker_itself_at_a_worker_home(conn, monkeypatch):
    """관제소의 `local` 행은 관제소에서만 이 머신이다(이슈 #20676)."""
    _pcs(conn, monkeypatch, "hub1", "w1")
    assert lineseat.here(conn) == {"hub1"}
    monkeypatch.setattr(owner, "worker", lambda: True)
    monkeypatch.setattr(owner, "pc_name", lambda: "w1")
    assert lineseat.here(conn) == {"w1"}
    rid = _stand(conn, now=NOW - 9999)
    got = lineseat.take_here(conn, rid)
    assert got[0] == "w1" and _row(conn, rid)["pc"] == "w1"
    got[1].close()


def test_a_worker_that_does_not_know_its_name_takes_nothing(conn, monkeypatch):
    """이름 없이 도는 행은 관제소 PC 를 쥔 것으로 읽힌다."""
    _pcs(conn, monkeypatch, "hub1", "w1")
    monkeypatch.setattr(owner, "worker", lambda: True)
    monkeypatch.setattr(owner, "pc_name", lambda: "")
    rid = _stand(conn, now=NOW - 9999)
    assert lineseat.here(conn) == set() and lineseat.take_here(conn, rid) is None and _row(conn, rid)["state"] == "queued"
    lock = pcrun.heavy_slot(wait_s=0)
    assert lock is not None, "잠금을 도로 놓았다"
    lock.close()
