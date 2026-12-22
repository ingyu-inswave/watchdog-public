"""머지 한 건이 `merge_local` 일 하나(팀 콘솔 P2, 이슈 #1155 Task 2).

그물의 축: ① 워커(`drain`)와 화면 단발(`merge_queue.run`) 둘 다 `work` 행을 남기는가
② 처리기가 페이로드와 다른 행을 거절하는가 ③ verdict 가 끝 상태로 옳게 옮겨지는가
④ 예외가 지금처럼 행을 failed 로 내리는가 ⑤ 일마다 탐침(`fresh=True`)이 한 번인가.
"""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import merge_queue
import merge_worker
import tracker
import work


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _isolate_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))


def _approved(conn, branch="feature"):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "esq-test 초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    return iid, rid


def _work_rows(conn):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM work WHERE kind='merge_local' ORDER BY id")]


def _payload(row):
    return {"request": row["id"], "repo": row["repo"], "base": row["base"],
            "branch": row["branch"], "issue": row["issue_id"], "green": row["green"]}


def test_drain_runs_merge_local_work(conn, monkeypatch, tmp_path):
    iid, rid = _approved(conn)
    monkeypatch.setattr(merge_worker, "process", lambda rid, **kw: (True, "머지", "ok"))
    merge_worker.drain(repo="edge")
    rows = _work_rows(conn)
    assert len(rows) == 1
    w = rows[0]
    assert w["state"] == "done"
    payload = json.loads(w["payload"])
    for k in ("request", "repo", "base", "branch", "issue", "green"):
        assert k in payload, k
    assert payload["request"] == rid and payload["issue"] == iid
    assert payload["branch"] == "feature" and payload["green"] == "esq-test 초록"
    assert w["issue_id"] == iid and w["requested_by"] == "merge-queue"
    assert tracker.merge_req(conn, rid)["work_id"] == w["id"]
    created = dt.datetime.fromisoformat(w["created"])
    lease = dt.datetime.fromisoformat(w["lease_until"])
    assert (lease - created).total_seconds() >= 1790, \
        "started 임대는 게이트 기한 + 10분이다 — 60초면 게이트 도중 만료로 보인다"


def test_manual_run_goes_through_work(conn, monkeypatch):
    _iid, rid = _approved(conn)
    monkeypatch.setattr(merge_worker, "process", lambda rid, **kw: (True, "머지", "ok"))
    ok, summary = merge_queue.run(rid)
    assert ok and summary == "머지"
    rows = _work_rows(conn)
    assert len(rows) == 1 and rows[0]["state"] == "done"
    assert json.loads(rows[0]["payload"])["request"] == rid


def test_manual_run_missing_row_answers_as_before(conn):
    ok, summary = merge_queue.run(999999)
    assert (ok, summary) == (False, "없는 요청이다")
    assert _work_rows(conn) == []


def test_merge_local_refuses_mismatch(conn):
    _iid, rid = _approved(conn)
    payload = _payload(tracker.merge_req(conn, rid))
    payload["branch"] = "other"
    with pytest.raises(work.Refused):
        work.run("merge_local", payload, requested_by="merge-queue")
    rows = _work_rows(conn)
    assert len(rows) == 1 and rows[0]["state"] == "refused"
    assert tracker.merge_req(conn, rid)["state"] == "approved", "거절은 행을 안 건드린다"


def test_merge_local_refuses_missing_request(conn):
    with pytest.raises(work.Refused):
        work.run("merge_local", {"request": 999999, "repo": "edge", "base": "develop",
                                 "branch": "feature", "issue": 1, "green": "g"})
    assert _work_rows(conn)[0]["state"] == "refused"


def test_held_is_done_and_conflict_is_failed(conn, monkeypatch):
    _i1, r1 = _approved(conn, "b1")
    _i2, r2 = _approved(conn, "b2")
    verdicts = {r1: (False, "보류", "held"), r2: (False, "충돌", "conflict")}
    monkeypatch.setattr(merge_worker, "process", lambda rid, **kw: verdicts[rid])
    assert merge_worker.run_local(tracker.merge_req(conn, r1)) == (False, "보류", "held")
    assert merge_worker.run_local(tracker.merge_req(conn, r2)) == (False, "충돌", "conflict")
    held, conflict = _work_rows(conn)
    assert held["state"] == "done"
    assert conflict["state"] == "failed"
    res = json.loads(conflict["result"])
    assert res == {"verdict": "conflict", "summary": "충돌", "request": r2}


def test_ok_result_carries_sha(conn, monkeypatch):
    _iid, rid = _approved(conn)

    def fake(rid, **kw):
        tracker.merge_req_mark(conn, rid, "merged", "abc1234 (게이트 생략)")
        return True, "머지", "ok"

    monkeypatch.setattr(merge_worker, "process", fake)
    merge_worker.run_local(tracker.merge_req(conn, rid))
    res = json.loads(_work_rows(conn)[0]["result"])
    assert res["sha"] == "abc1234" and res["verdict"] == "ok"


def test_ok_sha_read_failure_keeps_merge_ok(conn, monkeypatch):
    """머지 뒤 sha 를 다시 읽다 DB 가 잠겨도 던지지 않는다 — 던지면 `drain` 이 머지된 행을
    failed 로 내린다."""
    import sqlite3
    _iid, rid = _approved(conn)
    real_connect = tracker.connect
    state = {"merged": False}

    def fake_process(rid, **kw):
        state["merged"] = True
        return True, "머지", "ok"

    def flaky_connect(*a, **k):
        if state["merged"]:
            raise sqlite3.OperationalError("database is locked")
        return real_connect(*a, **k)

    row = tracker.merge_req(conn, rid)
    monkeypatch.setattr(merge_worker, "process", fake_process)
    monkeypatch.setattr(tracker, "connect", flaky_connect)
    assert merge_worker.run_local(row) == (True, "머지", "ok")
    w = _work_rows(conn)[0]
    assert w["state"] == "done" and json.loads(w["result"])["sha"] == ""


def test_prev_detail_rides_payload_and_reaches_process(conn, monkeypatch):
    _iid, rid = _approved(conn)
    seen = []

    def fake(rid, **kw):
        seen.append(kw)
        return False, "보류", "held"

    monkeypatch.setattr(merge_worker, "process", fake)
    merge_worker.run_local(tracker.merge_req(conn, rid), prev_detail="보류(1/3): x")
    assert seen == [{"prev_detail": "보류(1/3): x"}]
    assert json.loads(_work_rows(conn)[0]["payload"])["prev_detail"] == "보류(1/3): x"
    # 안 주면 페이로드에도 없다 — 개인 모드의 「있을 때만」
    merge_worker.run_local(tracker.merge_req(conn, rid))
    assert "prev_detail" not in json.loads(_work_rows(conn)[1]["payload"])


def test_process_exception_fails_work_and_row(conn, monkeypatch):
    _iid, rid = _approved(conn)

    def boom(rid, **kw):
        raise OSError("fork 실패")

    monkeypatch.setattr(merge_worker, "process", boom)
    monkeypatch.setattr(merge_worker, "_notify", lambda *a, **k: None)
    result = merge_worker.drain(repo="edge")
    assert result["failed"] == 1
    w = _work_rows(conn)[0]
    assert w["state"] == "failed" and "OSError" in w["result"]
    assert tracker.merge_req(conn, rid)["state"] == "failed"


def _count_fresh(monkeypatch, tmp_path):
    calls = []
    spec = {"path": str(tmp_path / "nowhere"), "base": "develop", "gate": ["true"]}

    def fake(key, *, fresh=False):
        calls.append(fresh)
        return dict(spec)

    monkeypatch.setattr(config, "merge_repo", fake)
    return calls


def test_one_probe_per_job(conn, monkeypatch, tmp_path):
    _iid, rid = _approved(conn)
    row = tracker.merge_req(conn, rid)
    calls = _count_fresh(monkeypatch, tmp_path)
    got = []

    def fake(rid, **kw):
        for _ in range(7):
            got.append(merge_worker._spec(row))
        return False, "보류", "held"

    monkeypatch.setattr(merge_worker, "process", fake)
    merge_worker.run_local(row)
    assert calls.count(True) == 1, calls
    got[0]["gate"].append("오염")
    assert got[1]["gate"] == ["true"], "메모는 사본을 준다 — 한 호출부의 손질이 번지면 안 된다"
    # 일 밖은 지금처럼 매번 탐침한다
    merge_worker._spec(row)
    merge_worker._spec(row)
    assert calls.count(True) == 3


def test_sweep_leftover_does_not_probe(conn, monkeypatch, tmp_path):
    iid = tracker.create(conn, "이슈", size="M")
    for b in ("b1", "b2", "b3"):
        rid = tracker.merge_req_create(conn, iid, b, "초록")
        tracker.merge_req_mark(conn, rid, "merged", "abc1234")
    calls = _count_fresh(monkeypatch, tmp_path)
    merge_worker.sweep_leftover_worktrees(conn)
    assert len(calls) == 3
    assert calls.count(True) == 0


# ── 타워 로컬 게이트 우선순위(이슈 #1527 Task C4) ─────────────────────────────────────
# autouse `_no_low_prio_prefix`(conftest)가 접두를 `[]` 로 덮는다 — 진짜 함수는 helpers 가 붙잡는다.
import shutil
import subprocess

import helpers

LOW_PRIO = ["systemd-run", "--user", "--scope", "--quiet", "--slice=esqgate.slice",
            "--property=CPUWeight=20", "--", "nice", "-n", "19", "ionice", "-c", "3"]


def _user_manager(monkeypatch, tmp_path, *, binary, socket):
    """`claude_run.systemd_user_ok` 의 두 신호(이슈 #20089)를 그대로 꾸민다 — `systemd-run` PATH 와 매니저 소켓."""
    rt = tmp_path / "rt"
    rt.mkdir()
    if socket:
        (rt / "systemd").mkdir()
        (rt / "systemd" / "private").write_text("", encoding="utf-8")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(rt))
    monkeypatch.setattr(shutil, "which", (lambda name: "/usr/bin/" + name) if binary else (lambda name: None))


def test_low_prio_prefix_is_the_declared_list(monkeypatch, tmp_path):
    _user_manager(monkeypatch, tmp_path, binary=True, socket=True)
    assert helpers._REAL_LOW_PRIO_PREFIX() == LOW_PRIO


def test_low_prio_prefix_empty_without_systemd_run(monkeypatch, tmp_path):
    _user_manager(monkeypatch, tmp_path, binary=False, socket=True)
    assert helpers._REAL_LOW_PRIO_PREFIX() == []


def test_low_prio_prefix_empty_without_user_manager(monkeypatch, tmp_path):
    """`systemd-run` 은 있는데 사용자 매니저가 없는 자리(systemd 없는 WSL, 패키지만 든 컨테이너, 이슈 #20089) —
    접두를 붙이면 `systemd-run --user` 가 실패해 게이트가 빨개지고 큐가 선다. 빈 목록이어야 한다."""
    _user_manager(monkeypatch, tmp_path, binary=True, socket=False)
    assert helpers._REAL_LOW_PRIO_PREFIX() == []


def test_local_gate_argv_has_low_prio_prefix(monkeypatch):
    seen = {}

    def fake_run(argv, cwd, env, timeout):
        seen["argv"] = list(argv)
        seen["env"] = env
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(merge_worker, "_low_prio_prefix", lambda: list(LOW_PRIO))
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    spec = {"gate": ["bin/esq-test"]}
    merge_worker._local_gate(spec, "/tmp", None, timeout=5)
    assert seen["argv"] == LOW_PRIO + ["bin/esq-test"]
    assert spec["gate"] == ["bin/esq-test"], "접두가 선언(spec)을 바꿨다"
    assert seen["env"]["ESQ_TEST_LOW_PRIO"] == "1"


def test_local_full_gate_holds_the_mark_and_the_quick_check_does_not(monkeypatch):
    """타워에서 게이트 전체 시험이 도는 동안만 표지가 선다 — 배치 전체 시험이 보고 기다린다(이슈 #20545)."""
    seen = []
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", lambda argv, **k: seen.append(merge_worker.pcrun.gate_on())
                        or subprocess.CompletedProcess(argv, 0, stdout="", stderr=""))
    merge_worker._local_gate({"gate": ["bin/t"], "gate_marks": ()}, "/tmp", None, timeout=5)
    merge_worker._local_gate({"gate": ["bin/t"], "gate_marks": (), "late_holds": True}, "/tmp", None, timeout=5)
    merge_worker._local_gate({"gate": ["bin/t"], "gate_marks": (), "late_holds": True, "light": True}, "/tmp", None, timeout=5)
    assert seen == [True, True, False] and not merge_worker.pcrun.gate_on()


def test_local_gate_argv_plain_without_prefix(monkeypatch):
    seen = {}

    def fake_run(argv, cwd, env, timeout):
        seen["argv"] = list(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)    # conftest: 접두 []
    merge_worker._local_gate({"gate": ["bin/esq-test"]}, "/tmp", None, timeout=5)
    assert seen["argv"] == ["bin/esq-test"]
