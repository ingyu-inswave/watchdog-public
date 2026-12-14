"""보류된 머지 수리를 tick 이 다시 집는다(이슈 #959).

큐 645 실측: 충돌 실패 → 같은 초에 `[머지 수리 보류]`(산 세션) → 10초 뒤 그 세션이 닫혔다.
보류를 다시 보는 길이 없어 실패 행은 사람이 볼 때까지 하루 동안 방치됐다."""
import datetime as dt

import pytest

import merge_worker
import sessguard
import tracker
from helpers import write_session

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def alive(monkeypatch):
    table = {}
    monkeypatch.setattr(sessguard, "proc_start", table.get)
    return table


@pytest.fixture
def env(monkeypatch, tmp_path):
    """수리 발사 주변을 끊는다 — 워크트리는 있고, 알림·프롬프트는 기록만 한다."""
    seen = {"notes": [], "verdicts": []}
    monkeypatch.setattr(merge_worker, "_spec", lambda row: {"path": str(tmp_path)})
    monkeypatch.setattr(merge_worker, "_worktree_for",
                        lambda path, branch, listing=None: str(tmp_path))
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, body, kind="merge", **_kw: seen["notes"].append(body))

    def prompt(row, verdict, detail):
        seen["verdicts"].append(verdict)
        return "고쳐라"
    monkeypatch.setattr(merge_worker, "repair_prompt", prompt)
    return seen


def _busy_session(conn, alive, iid):
    tracker.add_session(conn, iid, "lbl", SID_A, "aaaaaaaa")
    write_session(sessguard.root(), SID_A, pid=11, status="busy")
    alive[11] = "100"


def _failed(conn, iid, branch="b", detail="충돌: 선병합 실패"):
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo="claude")
    tracker.merge_req_mark(conn, rid, "failed", detail)
    return tracker.merge_req(conn, rid)


def _held(conn, alive, iid, verdict="conflict", branch="b"):
    """실 경로 그대로 보류를 만든다 — 산 세션이 있는 채로 launch_repair."""
    _busy_session(conn, alive, iid)
    row = _failed(conn, iid, branch)
    merge_worker.launch_repair(row, verdict, row["detail"])
    return row


def _session_ends(alive):
    alive.pop(11, None)


def _texts(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def test_held_line_names_the_queue_row_and_the_verdict(conn, alive, env,
                                                       _isolate_dispatch_run_claude):
    iid = tracker.create(conn, "판", size="M")
    row = _held(conn, alive, iid, verdict="gate_red")
    held = [t for t in _texts(conn, iid) if t.startswith("[머지 수리 보류]")]
    assert held and held[0].startswith(f"[머지 수리 보류] b (큐 {row['id']} · 머지 게이트 red) — ")
    assert _isolate_dispatch_run_claude == []


def test_tick_relaunches_once_after_the_session_ends(conn, alive, env,
                                                     _isolate_dispatch_run_claude):
    iid = tracker.create(conn, "판", size="M")
    row = _held(conn, alive, iid)
    _session_ends(alive)

    out = merge_worker.sweep_held_repairs(conn)
    assert out["relaunched"] == 1 and len(_isolate_dispatch_run_claude) == 1
    assert env["verdicts"] == ["conflict"]
    texts = _texts(conn, iid)
    assert texts[0].startswith("[머지 수리 발사] b — 세션 deadbeef")
    assert texts[1].startswith(f"[머지 수리 재개] b (큐 {row['id']}) — ")

    again = merge_worker.sweep_held_repairs(conn)
    assert again["relaunched"] == 0 and len(_isolate_dispatch_run_claude) == 1


def test_gate_red_verdict_survives_the_round_trip(conn, alive, env,
                                                  _isolate_dispatch_run_claude):
    iid = tracker.create(conn, "판", size="M")
    _held(conn, alive, iid, verdict="gate_red")
    _session_ends(alive)
    merge_worker.sweep_held_repairs(conn)
    assert env["verdicts"] == ["gate_red"]


def test_still_alive_session_is_waited_for_silently(conn, alive, env,
                                                    _isolate_dispatch_run_claude):
    """산 세션이 남아 있으면 매 tick 로그·알림을 쌓지 않고 다음 tick 을 기다린다."""
    iid = tracker.create(conn, "판", size="M")
    _held(conn, alive, iid)
    before_logs, before_notes = len(_texts(conn, iid)), len(env["notes"])
    for _ in range(3):
        out = merge_worker.sweep_held_repairs(conn)
        assert out["relaunched"] == 0 and out["waiting"] == 1
    assert len(_texts(conn, iid)) == before_logs and len(env["notes"]) == before_notes
    assert _isolate_dispatch_run_claude == []
    _session_ends(alive)
    assert merge_worker.sweep_held_repairs(conn)["relaunched"] == 1


def test_reregistered_branch_is_left_alone(conn, alive, env, _isolate_dispatch_run_claude):
    """같은 브랜치를 다시 올렸으면 그 세션이 실패를 받은 것이다."""
    iid = tracker.create(conn, "판", size="M")
    _held(conn, alive, iid)
    _session_ends(alive)
    tracker.merge_req_create(conn, iid, "b", "초록 2", repo="claude")
    assert merge_worker.sweep_held_repairs(conn)["relaunched"] == 0
    assert _isolate_dispatch_run_claude == []


@pytest.mark.parametrize("state", ["approved", "merged", "canceled"])
def test_row_that_left_failed_is_left_alone(conn, alive, env, _isolate_dispatch_run_claude,
                                            state):
    """사람이 「재시도」·취소했으면 실패 행이 아니다."""
    iid = tracker.create(conn, "판", size="M")
    row = _held(conn, alive, iid)
    _session_ends(alive)
    tracker.merge_req_mark(conn, row["id"], state, "")
    assert merge_worker.sweep_held_repairs(conn)["relaunched"] == 0
    assert _isolate_dispatch_run_claude == []


def test_failed_row_without_a_hold_is_not_touched(conn, alive, env,
                                                  _isolate_dispatch_run_claude):
    """보류 없이 실패한 행(수리가 이미 떴거나 경합)은 이 단계의 몫이 아니다."""
    iid = tracker.create(conn, "판", size="M")
    _failed(conn, iid)
    assert merge_worker.sweep_held_repairs(conn)["relaunched"] == 0
    assert _isolate_dispatch_run_claude == []


def test_old_rows_are_out_of_the_window(conn, alive, env, _isolate_dispatch_run_claude):
    iid = tracker.create(conn, "판", size="M")
    row = _held(conn, alive, iid)
    _session_ends(alive)
    old = (dt.datetime.now() - dt.timedelta(days=merge_worker.HELD_REPAIR_DAYS + 1)
           ).isoformat(timespec="seconds")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (old, row["id"]))
    conn.commit()
    assert merge_worker.sweep_held_repairs(conn)["relaunched"] == 0


def test_hold_after_resume_rearms(conn, alive, env, _isolate_dispatch_run_claude):
    """재개 직후 새 세션이 끼어 다시 보류되면, 그 세션이 끝난 뒤 한 번 더 집는다."""
    iid = tracker.create(conn, "판", size="M")
    row = _held(conn, alive, iid)
    tracker.add_log(conn, iid, f"[머지 수리 재개] b (큐 {row['id']}) — 앞 회차")
    merge_worker.launch_repair(row, "conflict", row["detail"])   # 아직 산 세션 → 다시 보류
    _session_ends(alive)
    assert merge_worker.sweep_held_repairs(conn)["relaunched"] == 1


def test_per_tick_limit(conn, alive, env, _isolate_dispatch_run_claude):
    for n in range(merge_worker.HELD_REPAIR_LIMIT + 1):
        iid = tracker.create(conn, f"판 {n}", size="M")
        _held(conn, alive, iid, branch=f"b{n}")
    _session_ends(alive)
    out = merge_worker.sweep_held_repairs(conn)
    assert out["relaunched"] == merge_worker.HELD_REPAIR_LIMIT and out["deferred"] == 1
    assert merge_worker.sweep_held_repairs(conn)["relaunched"] == 1


def test_tick_runs_the_step_and_survives_its_failure(monkeypatch, capsys):
    monkeypatch.setattr(merge_worker.worktree_archive, "prune", lambda: 0)
    monkeypatch.setattr(merge_worker, "sweep_leftover_worktrees", lambda conn: {})
    monkeypatch.setattr(merge_worker, "sweep_held_repairs", lambda conn: {"relaunched": 0})
    merge_worker.main(["--tick"])
    assert "'held_repairs': {'relaunched': 0}" in capsys.readouterr().out

    def boom(conn):
        raise RuntimeError("터짐")
    monkeypatch.setattr(merge_worker, "sweep_held_repairs", boom)
    merge_worker.main(["--tick"])
    out = capsys.readouterr().out
    assert "held_repair_error" in out and "'leftovers'" in out
