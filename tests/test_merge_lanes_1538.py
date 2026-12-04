"""저장소마다 따로 도는 머지 줄(이슈 #1538) — 락 하나·줄 하나를 저장소마다로 가른다.

2026-11-06 실측: claude-home 요청 하나가 EdgeSquare 게이트 여섯 개(건당 15~26분) 뒤에서 1.5시간을 기다렸다.
두 저장소는 게이트 자리·체크아웃이 달라 나눠 쓰는 것이 없다 — 줄과 락만 같이 썼다.

그물의 축: ① edge 게이트가 도는 동안 claude 요청이 제 차례에 머지된다(두 프로세스) ② 한 저장소 안은 FIFO·한
워커 그대로 ③ 다른 저장소 행·일을 줍거나 거두지 않는다(줄·회수·확인 불가 재기) ④ 옛 단일 락이 살아 있으면
새 워커가 비켜선다 ⑤ 배포 중에는 워커가 안 뜨고, 도는 워커는 배포를 보면 패스를 접는다 ⑥ `--tick` 은 저장소마다
띄우고 못 띄우면 그 자리에서 돈다 ⑦ 화면 대기 줄은 같은 저장소만 센다 ⑧ 배치 `lock = true` 는 그 작업 저장소의 락.
"""
import fcntl
import json
import multiprocessing as mp
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import merge_queue
import merge_worker
import tracker
import work

# autouse 격리(`_isolate_merge_worker_spawn`)가 덮기 전의 진짜 발사 함수 — 발사 꼴을 재는 시험이 되돌린다.
_REAL_SPAWN_WORKER = merge_queue.spawn_worker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def quiet_after(monkeypatch):
    """머지 뒤 작업(배포·push·훅)을 끈다 — 여기서 재는 것은 줄과 락이다."""
    for name in ("_deploy_after_drain", "_push_after_drain", "_hooks_after_drain"):
        monkeypatch.setattr(merge_worker, name, lambda *a, **k: None)


def _req(conn, repo, branch, state="approved"):
    iid = tracker.create(conn, f"이슈 {branch}", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo=repo)
    tracker.merge_req_mark(conn, rid, state, "자동 처리 대기")
    return rid


def _merge_fake(row, prev_detail=None):
    c = tracker.connect()
    try:
        tracker.merge_req_mark(c, row["id"], "merged", "abc1234 가짜 머지")
    finally:
        c.close()
    return True, "가짜 머지", "ok"


# ── ① 두 프로세스: edge 게이트가 도는 동안 claude 가 머지된다 ─────────────────────

def _edge_worker(started, release, q):
    def slow(row, prev_detail=None):
        started.set()
        release.wait(20)
        return _merge_fake(row, prev_detail)
    merge_worker.run_local = slow
    q.put(merge_worker.drain(repo="edge"))


def test_claude_merges_in_its_own_turn_while_the_edge_gate_runs(conn, monkeypatch, quiet_after):
    edge = _req(conn, "edge", "e1")
    claude = _req(conn, "claude", "c1")
    ctx = mp.get_context("fork")
    started, release, q = ctx.Event(), ctx.Event(), ctx.Queue()
    p = ctx.Process(target=_edge_worker, args=(started, release, q))
    p.start()
    try:
        assert started.wait(10), "edge 워커가 게이트를 시작하지 않았다"
        monkeypatch.setattr(merge_worker, "run_local", _merge_fake)
        got = merge_worker.drain(repo="claude")
        assert got["merged"] == 1 and "skipped" not in got, got
        assert tracker.merge_req(conn, claude)["state"] == "merged", "claude 요청은 edge 게이트를 기다리지 않는다"
        assert tracker.merge_req(conn, edge)["state"] == "running", "edge 는 아직 게이트 중이다"
        # 같은 저장소의 둘째 워커는 비켜선다 — 한 저장소 안은 여전히 한 워커다
        same = merge_worker.drain(repo="edge")
        assert same["merged"] == 0 and same.get("skipped") == "다른 워커가 돌고 있다", same
    finally:
        release.set()
        p.join(20)
    assert p.exitcode == 0
    assert q.get(timeout=5)["merged"] == 1
    assert tracker.merge_req(conn, edge)["state"] == "merged"


# ── ② 줄: 저장소 안 FIFO, 다른 저장소 행은 안 집는다 ──────────────────────────────

def test_merge_req_next_stays_in_its_repo_and_keeps_fifo(conn):
    c1 = _req(conn, "claude", "c1")
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    c2 = _req(conn, "claude", "c2")
    assert tracker.merge_req_next(conn, repo="edge")["id"] == e1
    assert tracker.merge_req_next(conn, repo="claude")["id"] == c1
    tracker.merge_req_mark(conn, e1, "merged", "x")
    tracker.merge_req_mark(conn, c1, "merged", "x")
    assert tracker.merge_req_next(conn, repo="edge")["id"] == e2
    assert tracker.merge_req_next(conn, repo="claude")["id"] == c2
    # 저장소를 안 주면 옛 뜻 그대로(「무엇이든 기다리나」) — 저장소를 가리지 않는 가장 낮은 id
    assert tracker.merge_req_next(conn)["id"] == e2
    assert tracker.merge_req_next(conn, repo="nope") is None


def test_empty_repo_column_belongs_to_the_default_repo(conn):
    rid = _req(conn, "edge", "e1")
    conn.execute("UPDATE merge_request SET repo='' WHERE id=?", (rid,))
    conn.commit()
    assert tracker.merge_req_next(conn, repo="edge")["id"] == rid
    assert tracker.merge_req_next(conn, repo="claude") is None


def test_drain_never_picks_other_repo_rows(conn, monkeypatch, quiet_after):
    e1 = _req(conn, "edge", "e1")
    c1 = _req(conn, "claude", "c1")
    seen = []
    monkeypatch.setattr(merge_worker, "run_local", lambda row, prev_detail=None: seen.append(row["id"])
                        or _merge_fake(row))
    out = merge_worker.drain(repo="claude")
    assert seen == [c1] and out["merged"] == 1
    assert tracker.merge_req(conn, e1)["state"] == "approved"


def test_drain_without_repo_runs_each_lane_under_its_own_lock(conn, monkeypatch, quiet_after):
    _req(conn, "edge", "e1")
    _req(conn, "claude", "c1")
    taken = []
    real = merge_worker.acquire_lock
    monkeypatch.setattr(merge_worker, "acquire_lock", lambda repo: taken.append(repo) or real(repo))
    monkeypatch.setattr(merge_worker, "run_local", _merge_fake)
    out = merge_worker.drain()
    assert set(out) == {"edge", "claude"}, out
    assert out["edge"]["merged"] == 1 and out["claude"]["merged"] == 1
    assert sorted(taken) == ["claude", "edge"]


def test_merge_req_lanes_lists_repos_with_work(conn):
    assert tracker.merge_req_lanes(conn) == []
    _req(conn, "claude", "c1")
    _req(conn, "edge", "e1", state="waiting")
    assert tracker.merge_req_lanes(conn) == ["claude"], "승인 대기(waiting)는 워커 몫이 아니다"


# ── ③ 회수·확인 불가 재기는 제 저장소만 ─────────────────────────────────────────

def _started_work(conn, rid, repo):
    row = tracker.merge_req(conn, rid)
    payload = {"request": rid, "repo": repo, "base": row["base"], "branch": row["branch"],
               "issue": row["issue_id"], "green": "초록"}
    now = work._now()
    cur = conn.execute(
        "INSERT INTO work(executor_id,kind,payload,state,priority,lease_until,issue_id,"
        "requested_by,result,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (work.LOCAL_EXECUTOR, "merge_local", json.dumps(payload), "started", 1,
         work._now(merge_worker.MERGE_LOCAL_LEASE_SEC), row["issue_id"], "merge-queue", "", now, now))
    conn.commit()
    tracker.merge_req_set_work(conn, rid, cur.lastrowid)
    return cur.lastrowid


def _work_state(conn, wid):
    return conn.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()[0]


def test_settle_uncertain_leaves_the_other_repos_live_work(conn):
    """claude 워커가 edge 의 산 `merge_local` 을 「죽은 워커의 것」으로 내리면 edge 큐가 확인 불가로 선다."""
    erid = _req(conn, "edge", "e1", state="running")
    ewid = _started_work(conn, erid, "edge")
    out = merge_worker.settle_uncertain(conn, "claude")
    assert out == {"merged": 0, "failed": 0, "blocked": {}}
    assert _work_state(conn, ewid) == "started"
    # 같은 저장소면 옛 뜻 그대로 — 락을 쥔 자리라 started 는 죽은 워커의 것이다
    merge_worker.settle_uncertain(conn, "edge")
    assert _work_state(conn, ewid) == "uncertain"


def test_work_repo_filter_treats_missing_repo_as_default(conn):
    erid = _req(conn, "edge", "e1", state="running")
    wid = _started_work(conn, erid, "edge")
    conn.execute("UPDATE work SET payload=? WHERE id=?", (json.dumps({"request": erid}), wid))
    conn.commit()
    assert work.orphan(conn, kinds=("merge_local",), repo="claude", default_repo="edge") == []
    assert [r["id"] for r in work.orphan(conn, kinds=("merge_local",), repo="edge", default_repo="edge")] == [wid]
    assert [r["id"] for r in work.open_rows(conn, "merge_local", repo="edge", default_repo="edge")] == [wid]
    assert work.open_rows(conn, "merge_local", repo="claude", default_repo="edge") == []


def test_reap_stale_running_only_reaps_its_repo(conn):
    import datetime as dt
    old = (dt.datetime.now() - dt.timedelta(minutes=31)).strftime("%Y-%m-%dT%H:%M:%S")
    erid = _req(conn, "edge", "e1", state="running")
    crid = _req(conn, "claude", "c1", state="running")
    conn.execute("UPDATE merge_request SET updated=? WHERE id IN (?,?)", (old, erid, crid))
    conn.commit()
    assert merge_worker.reap_stale_running(conn, "claude") == 1
    assert tracker.merge_req(conn, crid)["state"] == "approved"
    assert tracker.merge_req(conn, erid)["state"] == "running", "edge 의 도는 게이트를 claude 워커가 거두면 안 된다"
    assert [r["id"] for r in tracker.merge_req_stale_running(conn, 30, repo="edge")] == [erid]
    assert tracker.merge_req_running_with_work(conn, repo="edge") is False


# ── ④ 락 ─────────────────────────────────────────────────────────────────────

def test_repo_locks_are_independent_and_exclusive():
    e = merge_worker.acquire_lock("edge")
    assert e is not None
    try:
        assert merge_worker.acquire_lock("edge") is None, "한 저장소는 한 워커"
        c = merge_worker.acquire_lock("claude")
        assert c is not None, "다른 저장소 락은 따로다"
        c.close()
    finally:
        e.close()
    assert merge_worker.lock_path("edge") == os.path.join(merge_worker.LOCK_DIR, "merge-worker.edge.lock")


@pytest.mark.parametrize("bad", [None, "", "../x", "a b", "edge/x"])
def test_acquire_lock_refuses_a_non_plain_repo_key(bad):
    with pytest.raises(ValueError):
        merge_worker.acquire_lock(bad)


def _hold_legacy_ex():
    os.makedirs(os.path.dirname(merge_worker.LOCK_PATH), exist_ok=True)
    held = open(merge_worker.LOCK_PATH, "a")
    fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    return held


def _bash_flock_legacy():
    """edge-follow·nightly-full 이 옛 락을 잡는 꼴 그대로(`exec 9>>…; flock -n 9`) → 잡았나."""
    p = subprocess.run(["bash", "-c", 'exec 9>>"$1"; flock -n 9', "_", merge_worker.LOCK_PATH], timeout=10)
    return p.returncode == 0


def test_legacy_lock_ex_holder_keeps_every_new_worker_out():
    """옛 단일 락을 EX 로 쥔 쪽(옛 코드 워커·edge-follow·nightly-full)이 있으면 새 워커는 저장소를 가리지 않고 비켜선다."""
    held = _hold_legacy_ex()
    try:
        assert merge_worker.acquire_lock("claude") is None
        assert merge_worker.acquire_lock("edge") is None
    finally:
        held.close()
    got = merge_worker.acquire_lock("claude")
    assert got is not None, "옛 락이 풀리면 바로 잡힌다"
    got.close()


def test_new_worker_holds_the_legacy_lock_shared_so_external_holders_step_aside():
    """edge-follow(`flock -n` 으로 옛 락)가 새 edge 워커 곁에서 develop 을 움직이면 한 체크아웃에 쓰는 쪽이 둘이다."""
    assert _bash_flock_legacy(), "아무도 안 쥐었으면 바깥 쪽이 잡는다(시험 전제)"
    lock = merge_worker.acquire_lock("edge")
    assert lock is not None
    try:
        assert not _bash_flock_legacy(), "새 워커가 도는 동안 바깥 EX 는 못 잡아야 한다"
    finally:
        lock.close()
    assert _bash_flock_legacy(), "닫으면 두 fd 가 다 풀린다"


def test_two_repo_workers_share_the_legacy_lock():
    e = merge_worker.acquire_lock("edge")
    c = merge_worker.acquire_lock("claude")
    try:
        assert e is not None and c is not None, "다른 저장소 워커끼리는 옛 락 SH 를 함께 쥔다"
        assert not _bash_flock_legacy()
    finally:
        e.close()
        c.close()
    assert _bash_flock_legacy()


def test_repo_lock_miss_releases_the_legacy_share():
    """저장소 락을 못 잡으면 옛 락 SH 도 놓아야 한다 — 남기면 그 프로세스가 사는 동안 바깥 EX 가 막힌다."""
    first = merge_worker.acquire_lock("edge")
    try:
        assert merge_worker.acquire_lock("edge") is None
    finally:
        first.close()
    assert _bash_flock_legacy()


def test_merge_queue_run_takes_the_rows_repo_lock(conn, monkeypatch):
    rid = _req(conn, "claude", "c1")
    held = merge_worker.acquire_lock("edge")
    try:
        monkeypatch.setattr(merge_worker, "run_local", lambda row, prev_detail=None: (True, "머지", "ok"))
        assert merge_queue.run(rid) == (True, "머지"), "edge 락이 잡혀 있어도 claude 요청은 민다"
    finally:
        held.close()
    held = merge_worker.acquire_lock("claude")
    try:
        ok, msg = merge_queue.run(rid)
        assert ok is False and "진행 중" in msg
    finally:
        held.close()


def test_repo_job_lock_true_takes_the_jobs_repo_lock(conn, monkeypatch):
    """claude 락이 잡혀 있어도 edge 작업은 안 미룬다 — 작업이 지키는 것은 그 저장소 체크아웃이다."""
    seen = []
    monkeypatch.setattr(batch, "_team_command_task", lambda conn, job: None)

    class _Task:
        action, lock, key, trigger, timeout = "command", True, "nightly", "schedule", 60
    monkeypatch.setattr(batch, "_repo_task", lambda job: (_Task(), "", ""))
    monkeypatch.setattr(batch.repo_jobs, "payload_for", lambda conn, rk, key, trig: {"repo": rk})
    monkeypatch.setattr(batch.work, "run", lambda *a, **k: seen.append(a) or (True, "돌았다"))
    monkeypatch.setattr(tracker, "batch_job", lambda conn, jid: {"id": jid, "repo_key": "edge", "key": "j",
                                                              "name": "j", "trigger": "manual"})
    monkeypatch.setattr(tracker, "batch_mark_run", lambda *a, **k: None)
    other = merge_worker.acquire_lock("claude")
    try:
        assert batch.run_repo_job(1, "")[0] is True and seen
    finally:
        other.close()
    mine = merge_worker.acquire_lock("edge")
    try:
        ok, detail = batch.run_repo_job(1, "")
        assert ok is False and "머지 락" in detail
    finally:
        mine.close()


# ── ⑤ 배포 락·세대 표식 ──────────────────────────────────────────────────────

def _hold_deploy():
    os.makedirs(merge_worker.LOCK_DIR, exist_ok=True)
    f = open(merge_worker.deploy_lock_path(), "w")
    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    return f


@pytest.mark.parametrize("argv", [["--drain", "--repo", "edge"], ["--tick"]])
def test_worker_entry_exits_while_a_deploy_runs(argv, monkeypatch, capsys):
    monkeypatch.setattr(merge_worker, "drain", lambda *a, **k: pytest.fail("배포 중에 drain 이 돌았다"))
    monkeypatch.setattr(merge_worker.tracker, "connect", lambda: pytest.fail("배포 중에 DB 를 열었다"))
    f = _hold_deploy()
    try:
        assert merge_worker.main(argv) == 0
    finally:
        f.close()
    assert "배포 중" in capsys.readouterr().out


def test_worker_entry_does_not_hold_the_deploy_lock_during_the_drain(monkeypatch):
    """SH 를 쥔 채 drain 하면 claude 배포가 한 시간짜리 edge drain 을 기다린다."""
    seen = {}

    def fake_drain(limit=50, repo=None):
        f = open(merge_worker.deploy_lock_path(), "w")
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            seen["free"] = True
        except OSError:
            seen["free"] = False
        finally:
            f.close()
        return {"merged": 0}
    monkeypatch.setattr(merge_worker, "drain", fake_drain)
    assert merge_worker.main(["--drain", "--repo", "edge"]) == 0
    assert seen == {"free": True}


def test_stamp_change_mid_drain_stops_the_pass_and_respawns(conn, monkeypatch, quiet_after):
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    spawned = []
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: spawned.append(repo) or True)

    def merge_then_redeploy(row, prev_detail=None):
        res = _merge_fake(row)
        merge_worker._touch_deploy_stamp()        # 다른 저장소 워커가 그새 배포를 마쳤다
        return res
    monkeypatch.setattr(merge_worker, "run_local", merge_then_redeploy)
    out = merge_worker.drain(repo="edge")
    assert out["merged"] == 1 and out.get("redeployed") == e2, out
    assert tracker.merge_req(conn, e2)["state"] == "approved", "남은 행은 새 코드 워커가 민다"
    assert spawned == ["edge"], "패스를 접은 저장소의 새 워커를 띄운다"


def test_running_deploy_mid_drain_also_stops_the_pass(conn, monkeypatch, quiet_after):
    _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: True)
    monkeypatch.setattr(merge_worker, "DEPLOY_LOCK_WAIT_SEC", 0.2)
    held = []

    def merge_then_deploy_starts(row, prev_detail=None):
        res = _merge_fake(row)
        held.append(_hold_deploy())
        return res
    monkeypatch.setattr(merge_worker, "run_local", merge_then_deploy_starts)
    try:
        out = merge_worker.drain(repo="edge")
    finally:
        for f in held:
            f.close()
    assert out["merged"] == 1 and out.get("redeployed") == e2, out


def test_deploy_after_drain_holds_the_deploy_lock_and_moves_the_stamp(monkeypatch):
    seen = {}

    def fake_run(spec):
        f = open(merge_worker.deploy_lock_path(), "w")
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            seen["sh_free"] = True
        except OSError:
            seen["sh_free"] = False
        finally:
            f.close()
        return 0, "배포 완료"
    monkeypatch.setattr(merge_worker, "run_deploy", fake_run)
    monkeypatch.setattr(merge_worker.config, "merge_repo",
                        lambda key, fresh=False: {"path": "/x", "base": "main", "deploy": {"cmd": ["bin/d"]}})
    monkeypatch.setattr(merge_worker, "_log", lambda *a, **k: None)
    before = merge_worker.deploy_stamp()
    out = {}
    merge_worker._deploy_after_drain(None, {"claude": [{"issue_id": 1, "id": 9}]}, out)
    assert seen == {"sh_free": False}, "배포 동안 새 워커가 뜨면 안 된다(섞인 버전)"
    assert out["deploy"]["claude"]["rc"] == 0
    assert merge_worker.deploy_stamp() != before


def test_deploy_after_drain_gives_up_when_the_deploy_lock_stays_busy(monkeypatch):
    monkeypatch.setattr(merge_worker, "DEPLOY_LOCK_WAIT_SEC", 0.2)
    monkeypatch.setattr(merge_worker, "run_deploy", lambda spec: pytest.fail("락 없이 배포했다"))
    monkeypatch.setattr(merge_worker.config, "merge_repo",
                        lambda key, fresh=False: {"path": "/x", "base": "main", "deploy": {"cmd": ["bin/d"]}})
    logs, notes = [], []
    monkeypatch.setattr(merge_worker, "_log", lambda conn, iid, line: logs.append(line))
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, msg, kind="", dedup="": notes.append(kind))
    f = _hold_deploy()
    try:
        out = {}
        merge_worker._deploy_after_drain(None, {"claude": [{"issue_id": 1, "id": 9}]}, out)
    finally:
        f.close()
    assert out["deploy"]["claude"]["rc"] != 0
    assert notes == ["blocked"] and logs and "[배포 실패]" in logs[0]


# ── ⑥ 발사·--tick ────────────────────────────────────────────────────────────

def test_spawn_worker_names_the_repo(monkeypatch):
    calls = []

    class _P:
        returncode = 0
        stdout = stderr = ""
    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER)
    monkeypatch.setattr(merge_queue.subprocess, "run", lambda a, **kw: calls.append(a) or _P())
    assert merge_queue.spawn_worker("claude") is True
    assert calls[0][-3:] == ["--drain", "--repo", "claude"]
    assert merge_queue.spawn_worker("../x") is False and len(calls) == 1, "형식 밖 키는 띄우지 않는다"


def test_spawn_worker_without_repo_spawns_each_lane(conn, monkeypatch):
    _req(conn, "edge", "e1")
    _req(conn, "claude", "c1")
    calls = []

    class _P:
        returncode = 0
        stdout = stderr = ""
    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER)
    monkeypatch.setattr(merge_queue.subprocess, "run", lambda a, **kw: calls.append(a[-1]) or _P())
    assert merge_queue.spawn_worker() is True
    assert sorted(calls) == ["claude", "edge"]


def test_tick_spawns_one_worker_per_lane(conn, monkeypatch):
    _req(conn, "edge", "e1")
    _req(conn, "claude", "c1")
    spawned = []
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: spawned.append(repo) or True)
    monkeypatch.setattr(merge_worker, "drain", lambda *a, **k: pytest.fail("띄웠으면 그 자리에서 돌지 않는다"))
    monkeypatch.setattr(merge_worker, "reap_stale_running", lambda *a, **k: pytest.fail("락 밖 회수"))
    monkeypatch.setattr(merge_worker.worktree_archive, "prune", lambda: 0)
    assert merge_worker.main(["--tick"]) == 0
    assert sorted(spawned) == ["claude", "edge"]


def test_tick_falls_back_to_an_inline_drain_when_spawn_fails(conn, monkeypatch, capsys):
    _req(conn, "claude", "c1")
    drained = []
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: False)
    monkeypatch.setattr(merge_worker, "drain",
                        lambda limit=50, repo=None: drained.append(repo) or {"merged": 1})
    monkeypatch.setattr(merge_worker.worktree_archive, "prune", lambda: 0)
    assert merge_worker.main(["--tick"]) == 0
    assert drained == ["claude"]
    assert "'claude'" in capsys.readouterr().out


def test_drain_cli_parses_the_repo(monkeypatch):
    got = []
    monkeypatch.setattr(merge_worker, "drain", lambda limit=50, repo=None: got.append(repo) or {"merged": 0})
    assert merge_worker.main(["--drain", "--repo", "claude"]) == 0
    assert merge_worker.main(["--drain", "--repo", "nope"]) == 2, "모르는 저장소"
    assert merge_worker.main(["--drain", "--repo"]) == 2
    assert got == ["claude"]


def test_worker_alive_per_repo(monkeypatch):
    mw = "/x/merge_worker.py"
    monkeypatch.setattr(merge_queue, "_worker_argvs", lambda: iter([["python3", mw, "--drain", "--repo", "edge"]]))
    assert merge_queue.worker_alive("edge") is True
    assert merge_queue.worker_alive("claude") is False
    assert merge_queue.worker_alive() is True
    monkeypatch.setattr(merge_queue, "_worker_argvs", lambda: iter([["python3", mw, "--tick"]]))
    assert merge_queue.worker_alive("claude") is True, "옛 꼴(저장소 없음)은 모든 저장소를 돈다"


# ── ⑦ 화면 대기 줄 ───────────────────────────────────────────────────────────

def _r(rid, state, repo):
    return {"id": rid, "issue_id": 1, "repo": repo, "branch": f"b{rid}", "base": "main", "state": state,
            "detail": "자동 처리 대기", "green": "초록", "created": "2026-10-16T11:00:00",
            "updated": "2026-10-16T11:53:00"}


def test_wait_reason_counts_only_its_own_repo():
    import datetime as dt
    now = dt.datetime(2026, 10, 16, 12, 0, 0)
    rows = [_r(10, "running", "edge"), _r(11, "approved", "edge"), _r(12, "approved", "claude")]
    text, _kick = merge_queue.wait_reason(rows[2], rows, alive=True, now=now)
    assert text == "다음 차례 · 워커가 도는 중 — 곧 집는다", "edge 게이트·차례는 claude 줄과 무관하다"
    text, _kick = merge_queue.wait_reason(rows[1], rows, alive=True, now=now)
    assert text == "다음 차례", text       # 진행 중 꼬리는 요약 카드 몫(이슈 #1217) — 같은 저장소 진행 중이라 깨우기도 없다


def test_issue_band_ahead_counts_only_its_own_repo(conn):
    """이슈 화면 머지 띠의 「앞에 N건」도 같은 줄이다 — 개인 모드는 같은 저장소."""
    import merge_progress
    _req(conn, "edge", "e1", state="running")
    _req(conn, "edge", "e2")
    c1 = _req(conn, "claude", "c1")
    e3 = _req(conn, "edge", "e3")
    assert merge_progress.band(conn, c1, with_next=False)["ahead_n"] == 0
    assert merge_progress.band(conn, e3, with_next=False)["ahead_n"] == 2


def test_legacy_drain_stops_later_lanes_after_a_deploy(conn, monkeypatch, quiet_after):
    """옛 꼴 `drain()` 이 앞 저장소에서 배포를 쳤으면 뒤 저장소는 이 프로세스(옛 판 모듈)로 밀지 않는다."""
    c1 = _req(conn, "claude", "c1")
    e1 = _req(conn, "edge", "e1")
    spawned = []
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: spawned.append(repo) or True)

    def merge_and_deploy(row, prev_detail=None):
        res = _merge_fake(row)
        if row["repo"] == "claude":
            merge_worker._touch_deploy_stamp()
        return res
    monkeypatch.setattr(merge_worker, "run_local", merge_and_deploy)
    out = merge_worker.drain()
    assert out["claude"]["merged"] == 1
    assert out["edge"]["merged"] == 0 and "배포" in out["edge"]["skipped"], out
    assert spawned == ["edge"]
    assert tracker.merge_req(conn, e1)["state"] == "approved" and tracker.merge_req(conn, c1)["state"] == "merged"


# ── 리뷰 반영: --tick 그 자리 drain 의 벽시계 · 배포 검사 실패 · 진입 표식 · 실행기 키 ─────────

def test_tick_inline_fallback_defers_later_repos_once_a_row_ran(conn, monkeypatch, capsys):
    """그 자리 drain 은 한 프로세스 안에서 차례로 돈다 — 저장소마다 벽시계를 새로 재면 합이 유닛 90분을 넘는다."""
    _req(conn, "claude", "c1")
    _req(conn, "edge", "e1")
    drained = []
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: False)
    monkeypatch.setattr(merge_worker, "drain",
                        lambda limit=50, repo=None: drained.append(repo) or {"merged": 1, "failed": 0, "held": 0})
    monkeypatch.setattr(merge_worker.worktree_archive, "prune", lambda: 0)
    assert merge_worker.main(["--tick"]) == 0
    assert drained == ["claude"], "한 저장소가 행을 집었으면 나머지는 다음 tick 으로"
    assert "다음 tick" in capsys.readouterr().out


def test_tick_inline_fallback_keeps_going_while_nothing_ran(conn, monkeypatch):
    _req(conn, "claude", "c1")
    _req(conn, "edge", "e1")
    drained = []
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: False)
    monkeypatch.setattr(merge_worker, "drain",
                        lambda limit=50, repo=None: drained.append(repo)
                        or {"merged": 0, "failed": 0, "held": 0, "skipped": "다른 워커가 돌고 있다"})
    monkeypatch.setattr(merge_worker.worktree_archive, "prune", lambda: 0)
    assert merge_worker.main(["--tick"]) == 0
    assert drained == ["claude", "edge"]


def test_deploy_check_error_does_not_eat_the_after_merge_steps(conn, monkeypatch):
    """배포 검사가 OSError 로 죽으면 「배포 없음」으로 접는다 — 새면 머지된 행의 배포·push·훅이 통째로 빠진다."""
    _req(conn, "claude", "c1")
    _req(conn, "claude", "c2")
    after = []
    for name in ("_deploy_after_drain", "_push_after_drain", "_hooks_after_drain"):
        monkeypatch.setattr(merge_worker, name, lambda c, merged, out, _n=name: after.append((_n, sorted(merged))))
    monkeypatch.setattr(merge_worker, "run_local", _merge_fake)

    def boom():
        raise OSError("디스크 꽉 참")
    monkeypatch.setattr(merge_worker, "deploy_running", boom)
    out = merge_worker.drain(repo="claude")
    assert out["merged"] == 2 and "error" not in out, out
    assert [n for n, _ in after] == ["_deploy_after_drain", "_push_after_drain", "_hooks_after_drain"]
    assert after[2][1] == ["claude"]


def test_drain_compares_against_the_stamp_seen_at_worker_entry(conn, monkeypatch, quiet_after):
    """표식은 진입 때 읽는다 — 진입 뒤(미리 싣기·회수 도중) 끝난 배포도 놓치지 않는다."""
    rid = _req(conn, "edge", "e1")
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: True)
    monkeypatch.setattr(merge_worker, "run_local", _merge_fake)
    seen = {}

    def drain_after_a_deploy(limit=50, repo=None):
        merge_worker._touch_deploy_stamp()      # 진입과 drain 사이에 다른 저장소 배포가 끝났다
        seen["out"] = real(limit, repo=repo)
        return seen["out"]
    real = merge_worker.drain
    monkeypatch.setattr(merge_worker, "drain", drain_after_a_deploy)
    monkeypatch.setattr(merge_worker, "_preload", lambda: None)
    assert merge_worker.main(["--drain", "--repo", "edge"]) == 0
    assert seen["out"].get("redeployed") == rid and seen["out"]["merged"] == 0, seen


def test_team_exec_invalid_repo_key_fails_as_git_error():
    import team_merge_exec
    conf = {"repos": {"a b": "/nonexistent/x"}}
    for call in (lambda: team_merge_exec.do_submit({"repo": "a b", "base": "develop"}, conf, None),
                 lambda: team_merge_exec.do_submit_after({"repo": "a b", "base": "develop", "head_sha": "x"}, conf)):
        with pytest.raises(team_merge_exec.GitError):
            call()
