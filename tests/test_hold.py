"""관제소 멈춤(`hold`, 이슈 #20676 판 8)."""
import fcntl
import json
import os
import time

import pytest

import batch
import console
import dispatch
import hold
import linepump
import merge_worker
import mergehome
import tick
import tracker
import wdhome
import work

RUN, RESUME = dispatch.run_claude, dispatch.resume_claude


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "tracker.db"))
    monkeypatch.setattr(dispatch, "run_claude", RUN)
    monkeypatch.setattr(dispatch, "resume_claude", RESUME)
    locks = tmp_path / "locks"
    locks.mkdir()
    monkeypatch.setattr(merge_worker, "LOCK_DIR", str(locks))
    monkeypatch.setattr(hold, "_programs", lambda _c: [])
    monkeypatch.setattr(hold, "_SOURCES", tuple((w, (lambda _c: []) if f.__name__ == "_programs" else f) for w, f in hold._SOURCES))
    yield tmp_path
    hold.lift()


@pytest.fixture
def conn(home):
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def ran(monkeypatch):
    """발사의 몸통 대역 — 부른 종류를 적는다."""
    did = []
    for kind in ("launch", "resume", "stop", "chat"):
        monkeypatch.setitem(work._HANDLERS, kind, lambda p, k=kind: (did.append(k), (("n", 0, "ok") if k == "launch" else (True, "ok"), "done", {}))[1])
        monkeypatch.delitem(work._RECORDS, kind, raising=False)
    return did


# ── 스위치 ────────────────────────────────────────────────────────────────

def test_no_file_is_no_hold_and_costs_one_stat(home, monkeypatch):
    calls = []
    real = os.lstat
    with monkeypatch.context() as m:
        m.setattr(hold.os, "lstat", lambda p, **k: (calls.append(p), real(p, **k))[1])
        said = hold.why()
    assert said == "" and calls == [str(home / "run" / "hold.json")]
    assert not (home / "run").exists()


def test_put_why_lift(home):
    hold.put("관제소를 옮기는 중", "console-move")
    assert hold.why() == "관제소를 옮기는 중"
    row = json.loads((home / "run" / "hold.json").read_text(encoding="utf-8"))
    assert set(row) == {"at", "why", "by"} and row["by"] == "console-move"
    assert hold.lift() is True and hold.why() == "" and hold.lift() is False


@pytest.mark.parametrize("text", ["", "{", "[]", "null", '{"why": 3}', '{"why": " "}'])
def test_an_unreadable_file_is_a_hold(home, text):
    (home / "run").mkdir()
    (home / "run" / "hold.json").write_text(text, encoding="utf-8")
    assert hold.why()


def test_a_dangling_link_and_a_closed_folder_are_holds(home):
    (home / "run").mkdir()
    (home / "run" / "hold.json").symlink_to(home / "none")
    assert hold.why()
    (home / "run" / "hold.json").unlink()
    (home / "run").chmod(0)
    try:
        assert hold.why()
    finally:
        (home / "run").chmod(0o700)


def test_put_refuses_an_empty_reason(home):
    with pytest.raises(ValueError):
        hold.put(" ", "x")
    assert hold.why() == ""


# ── 발사 ──────────────────────────────────────────────────────────────────

def test_a_launch_is_refused_with_the_reason_and_leaves_nothing_to_run_later(conn, ran):
    hold.put("관제소를 옮기는 중", "t")
    res = dispatch.run_claude("글", 0, display="x")
    assert res[1] == 2 and "관제소를 옮기는 중" in res[2] and "풀린 뒤에 다시" in res[2]
    assert isinstance(res, dispatch.PutOff) and "관제소를 옮기는 중" in res.why
    ok, said = dispatch.resume_claude("a" * 8 + "-0000-4000-8000-000000000000", "글", "/")
    assert not ok and "관제소를 옮기는 중" in said
    assert ran == []
    assert conn.execute("SELECT COUNT(*) FROM work WHERE state NOT IN ('refused')").fetchone()[0] == 0
    hold.lift()
    assert dispatch.run_claude("글", 0, display="x")[1] == 0 and ran == ["launch"]


def test_a_launch_past_the_first_check_is_seen_by_busy_or_refused(conn, ran, monkeypatch):
    """멈춤이 첫 확인 뒤에 걸려도: 행이 먼저 서고 그 뒤에 다시 본다."""
    begin, seen = work._Ledger.begin, []

    def late(self, *a, **kw):
        begin(self, *a, **kw)
        hold.put("멈춤", "t")
        seen.extend(hold.busy(conn))
    monkeypatch.setattr(work._Ledger, "begin", late)
    res = dispatch.run_claude("글", 0, display="x")
    assert res[1] == 2 and ran == [] and any("launch" in s for s in seen)
    assert hold.busy(conn) == []


def test_a_running_launch_is_busy(conn, monkeypatch):
    seen = []

    def body(_p):
        hold.put("멈춤", "t")
        seen.extend(hold.busy(conn))
        return ("n", 0, "ok"), "done", {}
    monkeypatch.setitem(work._HANDLERS, "launch", body)
    dispatch.run_claude("글", 0, display="x")
    assert len(seen) == 1 and "launch" in seen[0]


def test_a_launch_inside_running_work_goes_on(home, ran, monkeypatch):
    """넘기기처럼 옛 세션을 이미 끈 일이 멈춤에 걸려 새 세션을 못 띄우면 이슈에 세션이 없다."""
    def outer(_p):
        hold.put("멈춤", "t")
        return dispatch.run_claude("글", 0, display="x"), "done", {}
    monkeypatch.setitem(work._HANDLERS, "force_relay", outer)
    assert work.run("force_relay", {})[1] == 0 and ran == ["launch"]


def test_stop_and_chat_go_on(home, ran):
    hold.put("멈춤", "t")
    work.run("stop", {})
    work.run("chat", {})
    assert ran == ["stop", "chat"]


# ── 진입점 ────────────────────────────────────────────────────────────────

def test_waiting_work_waits_and_goes_on_after_the_lift(conn, ran):
    wid = work.enqueue(conn, "stop", {"bg_id": "x"}, executor_id=work.LOCAL_EXECUTOR, not_before=work._now(-5))
    hold.put("멈춤", "t")
    rounds = iter(range(3))

    def wait(_s):
        n = next(rounds)
        if n == 2:
            raise KeyboardInterrupt
        if n == 1:
            assert ran == []
            hold.lift()
    with pytest.raises(KeyboardInterrupt):
        console._local_queue_loop(wait=wait)
    assert ran == ["stop"]
    assert conn.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()[0] == "done"


def test_leased_work_goes_back_when_the_hold_comes_between(conn, ran, monkeypatch):
    wid = work.enqueue(conn, "stop", {"bg_id": "x"}, executor_id=work.LOCAL_EXECUTOR, not_before=work._now(-5))
    lease = work.lease

    def late(*a, **kw):
        got = lease(*a, **kw)
        hold.put("멈춤", "t")
        return got
    monkeypatch.setattr(work, "lease", late)
    work.run_queued(conn)
    assert ran == [] and conn.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()[0] == "queued"


def test_the_pump_asks_nothing(home, monkeypatch):
    hold.put("멈춤", "t")
    monkeypatch.setattr(linepump, "_live_db", lambda _p: pytest.fail("멈췄는데 돌았다"))
    linepump.one_round(time.time())


def test_drain_started_during_a_hold_does_nothing(home, monkeypatch, capsys):
    hold.put("멈춤", "t")
    monkeypatch.setattr(merge_worker, "_preload", lambda: pytest.fail("멈췄는데 돌았다"))
    for argv in (["--drain"], ["--tick"], ["--owed"]):
        assert merge_worker.main(argv) == 0
        assert "멈춤" in capsys.readouterr().out
    hold.lift()


def test_a_running_worker_folds_before_the_next_row(home):
    stamp = merge_worker.deploy_stamp()
    assert not merge_worker._deploy_moved(stamp)
    hold.put("멈춤", "t")
    assert merge_worker._deploy_moved(stamp)


def test_run_one_says_why_and_run_due_does_nothing(conn, monkeypatch):
    hold.put("관제소를 옮기는 중", "t")
    monkeypatch.setattr(batch, "_fire", lambda *a, **k: pytest.fail("멈췄는데 돌았다"))
    ok, why = batch.run_one(1)
    assert ok is False and "관제소를 옮기는 중" in why
    assert batch.run_due() == (0, 0)


def test_the_five_minute_round_only_settles(home, monkeypatch):
    hold.put("멈춤", "t")
    did = []
    monkeypatch.setattr(batch, "settle_asks", lambda c: did.append("settle") or [])
    monkeypatch.setattr(tick, "run", lambda now: pytest.fail("멈췄는데 돌았다"))
    tick.main(1)
    assert did == ["settle"]


# ── 도는 것 ───────────────────────────────────────────────────────────────

def test_busy_is_empty_on_a_quiet_console(conn):
    assert hold.busy(conn) == []


def test_busy_names_held_locks(conn, home):
    held = []
    for name in ("merge-worker.edge.lock", "repo-job.7.lock"):
        f = open(home / "locks" / name, "a")
        fcntl.flock(f, fcntl.LOCK_EX)
        held.append(f)
    said = " / ".join(hold.busy(conn))
    assert "머지 edge" in said and "저장소 작업 7" in said
    for f in held:
        f.close()
    assert hold.busy(conn) == []


def test_busy_sees_a_deploy_but_not_its_own_grip(conn):
    lock = merge_worker._try_flock(merge_worker.deploy_lock_path())
    assert hold.busy(conn) == ["배포"] and hold.grip() is None
    lock.close()
    with hold.grip():
        assert hold.busy(conn) == [] and merge_worker.deploy_running()
    assert not merge_worker.deploy_running()


def test_grip_lets_a_running_merge_deploy_first(conn, monkeypatch):
    """멈출 때 돌던 머지가 착지한 뒤 배포 잠금을 잡는다. 다른 PC 에는 기다리는 동안에도 알린다."""
    import threading
    monkeypatch.setattr(merge_worker.mergehome, "_others", lambda: True)
    hold.put("옮긴다", "시험")
    worker, got = merge_worker._try_flock(merge_worker.lock_path("edge")), []
    th = threading.Thread(target=lambda: got.append(hold.grip(wait=30)))
    th.start()
    end = time.monotonic() + 10
    while not tracker.deploy_said(conn) and time.monotonic() < end:
        time.sleep(0.02)
    assert tracker.deploy_said(conn), "기다리기 앞에 알린다"
    deploy = merge_worker._wait_deploy_lock(fcntl.LOCK_EX, 0.5)
    assert deploy is not None and not got, "도는 머지의 배포가 잠금을 잡는다"
    tracker.deploy_hush(conn, "x", 0)
    deploy.close()
    worker.close()
    th.join(20)
    assert got and got[0] is not None and merge_worker._try_flock(merge_worker.deploy_lock_path()) is None
    got[0].close()
    assert not tracker.deploy_said(conn)


def test_a_hushed_grip_keeps_the_lock_and_never_opens_the_db_again(conn, monkeypatch, capsys):
    monkeypatch.setattr(merge_worker.mergehome, "_others", lambda: True)
    held = hold.grip()
    assert tracker.deploy_said(conn)
    held.hush()
    assert not tracker.deploy_said(conn) and merge_worker._try_flock(merge_worker.deploy_lock_path()) is None
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("내려놓은 DB 를 열었다"))
    held.hush()
    held.close()
    lock = merge_worker._try_flock(merge_worker.deploy_lock_path())
    assert lock is not None and "못 적었다" not in capsys.readouterr().err
    lock.close()


def test_grip_gives_up_when_the_merge_does_not_end(conn):
    worker = merge_worker._try_flock(merge_worker.lock_path("edge"))
    assert hold.grip(wait=0.3) is None
    lock = merge_worker._try_flock(merge_worker.deploy_lock_path())
    assert lock is not None
    lock.close()
    worker.close()


@pytest.mark.parametrize("payload,state,age,going", [
    ({}, "started", 60, True),
    ({}, "started", 9000, False),
    ({}, "started", 200 * 86400, False),                                # 끝을 못 적고 죽은 행이 몇 달 남아 있다
    ({}, "leased", 200 * 86400, False),
    ({"pc": "w1", "ask": "a" * 32}, "uncertain", 2 * 86400, True),      # 정산이 아직 물을 수 있다
    ({"pc": "w1", "ask": "a" * 32}, "uncertain", 4 * 86400, False),     # 그 PC 의 장부가 지워졌다
    ({"pc": "w1"}, "uncertain", 9000, False),                           # 번호가 없어 물을 길이 없다
])
def test_only_work_that_can_still_run_blocks_and_the_rest_is_a_note(conn, payload, state, age, going):
    wid = work.enqueue(conn, "launch", payload, executor_id=work.LOCAL_EXECUTOR)
    at = work._now(-age)
    conn.execute("UPDATE work SET state=?, lease_until=?, updated=? WHERE id=?", (state, at, at, wid))
    conn.commit()
    live, old = hold.busy(conn), hold.stale(conn)
    assert (len(live), len(old)) == ((1, 0) if going else (0, 1))
    assert f"일 {wid} launch" in (live or old)[0] and ("모른다" in (live or old)[0]) == (state == "uncertain")


def test_busy_says_it_does_not_know(conn, monkeypatch):
    import config
    monkeypatch.setitem(config.MERGE_REPOS, "far", {"home": "w1"})
    monkeypatch.setattr(mergehome, "_look", lambda repo, pc: None)
    assert any("far" in s and "모른다" in s for s in hold.busy(conn))
    conn.close()
    assert any("대기 일" in s and "모른다" in s for s in hold.busy(conn))


def test_programs_are_ours_and_run_as_scripts(tmp_path, monkeypatch):
    import worktree_procs
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    proc = tmp_path / "proc"

    def put(pid, argv, home=str(tmp_path / "wd")):
        d = proc / str(pid)
        d.mkdir(parents=True)
        (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
        (d / "environ").write_bytes(b"HOME=/srv/x\0WATCHDOG_HOME=" + home.encode() + b"\0")
    put(900001, ["/usr/bin/python3", "/srv/w/batch.py"])
    put(900002, ["/usr/bin/python3", "/srv/w/batch.py"], home="/srv/other")
    put(900003, ["grep", "batch.py"])
    put(900004, ["bash", "/srv/w/bin/deploy-console"])
    put(900005, ["/usr/bin/python3", "/srv/w/console.py"])
    for n, words in enumerate((["issue_triage.py", "--ids", "3"], ["pcmove.py", "go"], ["pcleave.py", "go"], ["bin/update-run", "--run", "x"])):       # 떼어 띄워 DB 에 쓴다
        put(900010 + n, ["/usr/bin/python3", "/srv/w/" + words[0], *words[1:]])
    monkeypatch.setattr(worktree_procs, "proc_root", lambda: str(proc))
    assert [s.split()[1] for s in hold._programs(None)] == ["batch.py", "deploy-console", "issue_triage.py", "pcmove.py", "pcleave.py", "update-run"]
    assert wdhome.root() == str(tmp_path / "wd")
