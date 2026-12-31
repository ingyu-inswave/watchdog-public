"""팀 콘솔 P1(이슈 #1153) Task 4 — `work.py` 표와 내장 실행기."""
import datetime
import json
import os
import sqlite3
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import tracker  # noqa: E402
import work  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch):
    """처리기 등록부는 모듈 전역이다 — 테스트끼리 새지 않게 비운 사본으로 갈아 끼운다."""
    monkeypatch.setattr(work, "_HANDLERS", {})


def _rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM work ORDER BY id")]


def test_constants():
    assert work.LOCAL_EXECUTOR == "local"
    assert len(work.KINDS) == 20
    assert work.PRIORITY["chat_after"] == 0
    assert work.PRIORITY["chat_sched"] == 0
    assert work.PRIORITY["chat_stt"] == 0
    assert work.PRIORITY["chat"] == work.PRIORITY["stop"] == work.PRIORITY["code_mail"] == 0
    assert work.PRIORITY["launch"] == work.PRIORITY["resume"] == work.PRIORITY["session"] == 1
    assert set(work.PRIORITY) == set(work.KINDS)
    assert work.PRIORITY["merge_local"] == 1
    assert work.PRIORITY["command"] == 2
    assert (work.LEASE_SEC, work.KEEP_DAYS, work.DB_WAIT_SEC) == (60, 14, 2)


def test_run_records_lifecycle(conn):
    seen = {}

    def handler(payload):
        seen["payload"] = payload
        # 처리기가 도는 동안 행은 started 여야 한다.
        seen["state"] = conn.execute("SELECT state FROM work").fetchone()[0]
        return ("v", "done", {"x": 1})

    work.register("launch", handler)
    got = work.run("launch", {"a": "한글"}, issue_id=7, requested_by="tester")
    assert got == "v"
    assert seen["payload"] == {"a": "한글"}
    assert seen["state"] == "started"
    rows = _rows(conn)
    assert len(rows) == 1
    r = rows[0]
    assert r["state"] == "done"
    assert json.loads(r["result"]) == {"x": 1}
    assert r["executor_id"] == "local"
    assert r["kind"] == "launch"
    assert r["priority"] == work.PRIORITY["launch"]
    assert r["issue_id"] == 7
    assert r["requested_by"] == "tester"
    assert json.loads(r["payload"]) == {"a": "한글"}
    assert r["lease_until"]


def test_priority_override(conn):
    work.register("merge_local", lambda p: (None, "done", {}))
    work.run("merge_local", {}, priority=0)
    assert _rows(conn)[0]["priority"] == 0


def test_unknown_kind_refused(conn):
    with pytest.raises(work.Refused):
        work.run("nope", {})
    assert _rows(conn) == []


def test_missing_handler_refused(conn):
    with pytest.raises(work.Refused):
        work.run("diff", {})
    rows = _rows(conn)
    assert len(rows) == 1 and rows[0]["state"] == "refused"
    assert json.loads(rows[0]["result"]) == {"reason": "처리기 없음"}


def test_handler_refused_recorded_and_reraised(conn):
    def handler(payload):
        raise work.Refused("자리표시 남음")

    work.register("command", handler)
    with pytest.raises(work.Refused):
        work.run("command", {})
    r = _rows(conn)[0]
    assert r["state"] == "refused"
    assert "자리표시 남음" in json.loads(r["result"])["reason"]


def test_handler_exception_failed_and_reraised(conn):
    def handler(payload):
        raise ValueError("boom")

    work.register("launch", handler)
    with pytest.raises(ValueError):
        work.run("launch", {})
    r = _rows(conn)[0]
    assert r["state"] == "failed"
    assert json.loads(r["result"]) == {"error": "ValueError: boom"}


def test_timeout_reraised_and_uncertain(conn):
    def handler(payload):
        raise subprocess.TimeoutExpired(["x"], 1)

    work.register("launch", handler)
    with pytest.raises(subprocess.TimeoutExpired):
        work.run("launch", {})
    assert _rows(conn)[0]["state"] == "uncertain"


def test_creates_table_when_db_missing(tmp_path, monkeypatch):
    """DB 파일이 아직 없어도(표 없음) 일은 기록된다 — tracker.connect 가 스키마를 만든다."""
    path = str(tmp_path / "fresh.db")
    monkeypatch.setattr(tracker, "DB_PATH", path)
    work.register("launch", lambda p: ("ok", "done", {}))
    assert work.run("launch", {}) == "ok"
    c = sqlite3.connect(path)
    assert c.execute("SELECT state FROM work").fetchall() == [("done",)]
    c.close()


def test_launch_proceeds_when_db_locked(tmp_path, monkeypatch, capsys):
    path = str(tmp_path / "locked.db")
    monkeypatch.setattr(tracker, "DB_PATH", path)
    tracker.connect(path).close()
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    called = []

    def handler(payload):
        called.append(payload)
        return ("v", "done", {})

    work.register("launch", handler)
    t0 = time.monotonic()
    try:
        got = work.run("launch", {"k": 1})
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    elapsed = time.monotonic() - t0
    assert got == "v"
    assert called == [{"k": 1}]
    assert elapsed < 6
    assert "[work] 기록 실패(launch)" in capsys.readouterr().err


def test_prune_blanks_old_payload(conn):
    now = datetime.datetime(2026, 10, 16, 12, 0, 0)

    def ins(state, days_ago):
        at = (now - datetime.timedelta(days=days_ago)).isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO work(executor_id,kind,payload,state,created,updated)"
            " VALUES('local','launch','{\"p\":1}',?,?,?)", (state, at, at))

    ins("done", 15)       # 비운다
    ins("failed", 20)     # 비운다
    ins("done", 1)        # 그대로
    ins("queued", 30)     # 끝난 일이 아니므로 그대로
    conn.commit()
    n = work.prune(conn, now=now.isoformat(timespec="seconds"))
    assert n == 2
    got = [(r["state"], r["payload"]) for r in _rows(conn)]
    assert got == [("done", "{}"), ("failed", "{}"),
                   ("done", '{"p":1}'), ("queued", '{"p":1}')]
    assert work.prune(conn, now=now.isoformat(timespec="seconds")) == 0


def test_no_top_level_tracker_import():
    """work 는 모듈 머리에서 tracker 를 import 하지 않는다 — DB 없이 import 되는 성질."""
    r = subprocess.run(
        [sys.executable, "-c", "import sys, work; sys.exit(1 if 'tracker' in sys.modules else 0)"],
        cwd=os.path.join(os.path.dirname(__file__), ".."), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# ---- 팀 콘솔 P2(이슈 #1155) Task 1 — 종류별 임대·현재 일 번호·만료·고아·정리 -------------------

def _ins(conn, kind, state, lease_until=None, payload="{}"):
    now = work._now()
    cur = conn.execute(
        "INSERT INTO work(executor_id,kind,payload,state,lease_until,created,updated)"
        " VALUES('local',?,?,?,?,?,?)", (kind, payload, state, lease_until, now, now))
    conn.commit()
    return cur.lastrowid


def _spy(seen):
    seen.append(work.current_id())
    return (None, "done", {})


def _state(conn, wid):
    return conn.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()[0]


def _secs(a, b):
    f = datetime.datetime.fromisoformat
    return (f(b) - f(a)).total_seconds()


def test_started_lease_per_kind(conn):
    work.register("merge_local", lambda p: (None, "done", {}))
    work.register("launch", lambda p: (None, "done", {}))
    work.run("merge_local", {}, lease_sec=1800)
    work.run("launch", {})
    long_row, short_row = _rows(conn)
    assert _secs(long_row["created"], long_row["lease_until"]) >= 1790
    assert _secs(short_row["created"], short_row["lease_until"]) <= 61  # 초 경계에서 61 이 될 수 있다


def test_current_id_inside_handler(conn):
    seen = []
    work.register("launch", lambda p: _spy(seen))
    assert work.current_id() is None
    work.run("launch", {})
    assert seen == [_rows(conn)[0]["id"]]
    assert work.current_id() is None


def test_current_id_none_when_ledger_dead(tmp_path, monkeypatch):
    path = str(tmp_path / "locked.db")
    monkeypatch.setattr(tracker, "DB_PATH", path)
    tracker.connect(path).close()
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    seen = []
    work.register("launch", lambda p: _spy(seen))
    try:
        work.run("launch", {})
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert seen == [None]


def test_expire_marks_uncertain(conn):
    past = work._now(-100)
    future = work._now(100)
    old = _ins(conn, "merge_local", "started", past)
    old_leased = _ins(conn, "merge_local", "leased", past)
    fresh = _ins(conn, "merge_local", "started", future)
    done = _ins(conn, "merge_local", "done", past)
    changed = work.expire(conn)
    assert sorted(r["id"] for r in changed) == [old, old_leased]
    assert all(r["state"] == "uncertain" for r in changed)
    assert [_state(conn, i) for i in (old, old_leased, fresh, done)] == [
        "uncertain", "uncertain", "started", "done"]


def test_orphan_marks_only_open_rows_of_kinds(conn):
    ml = _ins(conn, "merge_local", "started", work._now(100))
    ml_leased = _ins(conn, "merge_local", "leased", work._now(100))
    ml_done = _ins(conn, "merge_local", "done")
    la = _ins(conn, "launch", "started", work._now(100))
    changed = work.orphan(conn, kinds=("merge_local",))
    assert sorted(r["id"] for r in changed) == [ml, ml_leased]
    assert [_state(conn, i) for i in (ml, ml_leased, ml_done, la)] == [
        "uncertain", "uncertain", "done", "started"]


def test_expire_respects_kinds(conn):
    past = work._now(-100)
    cmd = _ins(conn, "command", "started", past)
    ml = _ins(conn, "merge_local", "started", past)
    changed = work.expire(conn, kinds=("merge_local",))
    assert [r["id"] for r in changed] == [ml]
    assert _state(conn, cmd) == "started"


def test_open_rows_decodes_payload(conn):
    a = _ins(conn, "merge_local", "uncertain", payload='{"request": 5}')
    _ins(conn, "merge_local", "done", payload='{"request": 6}')
    _ins(conn, "submit", "uncertain", payload='{"request": 7}')
    rows = work.open_rows(conn, "merge_local")
    assert [(r["id"], r["payload"]) for r in rows] == [(a, {"request": 5})]
    both = work.open_rows(conn, "merge_local", states=("uncertain", "done"))
    assert len(both) == 2


def test_settle_only_from_uncertain(conn):
    wid = _ins(conn, "merge_local", "uncertain")
    assert work.settle(conn, wid, "done", {"merged": True}, how="measured") is True
    assert work.settle(conn, wid, "failed", {}, how="measured") is False
    row = _rows(conn)[0]
    assert row["state"] == "done"
    assert json.loads(row["result"]) == {"merged": True, "settled": "measured"}
    running = _ins(conn, "merge_local", "started")
    assert work.settle(conn, running, "done", {}, how="measured") is False


@pytest.mark.parametrize("kind", ["chat_sched", "chat_hold", "app_answer"])
def test_chat_sched_is_a_requeued_kind(kind):
    """예약 발송 일(이슈 #20289)과 들고 있던 글의 일(이슈 #20705), 폰 알림에서 누른 답의 일(이슈 #20790)은 콘솔 재기동 뒤 임대가 지난 것이 다시 줄에 선다 — 행을 잡는 한 문장이
    한 번만 보낸다."""
    conn = tracker.connect()
    try:
        wid = work.enqueue(conn, kind, {"chat_id": 1}, executor_id=work.LOCAL_EXECUTOR, not_before=work._now())
        conn.execute("UPDATE work SET state='started', lease_until=? WHERE id=?", ("2000-01-01T00:00:00", wid))
        conn.commit()
        work._requeue_stale_stops(conn, work._now())
        assert conn.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()[0] == "queued"
    finally:
        conn.close()


def test_app_answer_kind():
    """폰 알림에서 누른 답의 일(이슈 #20790)은 대화 급이다."""
    import phoneanswer
    assert phoneanswer.KIND == "app_answer" and work.PRIORITY["app_answer"] == 0
