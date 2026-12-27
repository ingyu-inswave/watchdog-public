"""옮기는 몸의 남은 자리(이슈 #20676 판 7) — 자리를 기다리는 동안 사람이 고른 PC, 마지막 작업자를 뺀 뒤, 멈춘 뒤에 바뀐 빼기."""
import json
import time

import pytest

import batch
import dispatch
import errand
import farwait
import pcleave
import pclink
import pcmove
import quarantine
import sessguard
import tracker
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, told, two, wd  # noqa: F401 — 픽스처
from test_pcmove_facts import cap, hold, worker_known  # noqa: F401
from test_pcmove_fixed import said, scene  # noqa: F401
from test_pcmove_go import GOT, lab, leaving, moves  # noqa: F401
from test_pcmove_mark import cut, link, lost  # noqa: F401


def back(conn, monkeypatch, lost, at="2026-12-26T01:00:00"):  # noqa: F811
    """옮긴 지 한참이고 w1 의 격리도 비었다. 회차는 w2 의 자리를 기다린다."""
    conn.execute("UPDATE pc_move SET done_at=? WHERE issue_id=?", (at, lost))
    conn.execute("UPDATE issue_session SET moved_at=? WHERE moved_at<>''", (at,))
    conn.commit()
    quarantine.remove("w1", quarantine.read("w1")["sids"])
    leaving(conn, "")


def test_another_pc_picked_while_the_moved_round_waits(scene, conn, lost, monkeypatch):  # noqa: F811
    """시킨 뒤에 옮긴 것만 거절한다. 옮긴 뒤에 사람이 고른 것은 돌아온 옛 PC 라도 간다."""
    monkeypatch.setattr(pcmove, "_start_round", lambda c, i: None)
    scene.upto_carry()
    pcmove.leave_all(conn, "w1")
    back(conn, monkeypatch, lost)
    assert sessguard.check_start(conn, lost, there=None, pick="w1").ok
    assert dispatch.run_claude("p", 1, issue_id=lost, pc="w1")[1] == 0 and scene.ran[-1] == ("w1", "launch")


@pytest.mark.parametrize("pc,ok", [("w1", False), ("w3", False), ("w2", True)])
def test_a_launch_asked_before_the_move_is_not_sent(scene, conn, lost, monkeypatch, pc, ok):  # noqa: F811
    monkeypatch.setattr(pcmove, "_start_round", lambda c, i: None)
    scene.upto_carry()
    pcmove.leave_all(conn, "w1")
    asked = conn.execute("SELECT done_at FROM pc_move WHERE issue_id=?", (lost,)).fetchone()[0]
    with conn:
        n = conn.execute("INSERT INTO work(kind, issue_id, payload, state, created, updated, result, executor_id) VALUES ('launch',?,'{}','started',?,?,'{}','local')", (lost, asked, asked)).lastrowid
    monkeypatch.setattr(sessguard.work, "current_id", lambda: n)
    why = sessguard.moved_off(conn, pc, lost)
    assert (why == "") is ok and (ok or sessguard.waits(why) and "w2 로 옮겨" in why)


def test_the_last_worker_is_gone_and_the_failure_is_still_said(lab, conn, lost, told, monkeypatch):  # noqa: F811
    lab.full = {"w2"}
    lab.go()
    lab.full = set()
    monkeypatch.setattr(batch, "_launch_parked", lambda *a, **k: "launch-failed: 로그인이 풀렸다")
    batch.resume_on_pc(conn, [dict(tracker.get(conn, lost))])
    monkeypatch.setattr(pclink, "wants_any", lambda: False)
    errand._mark_used()
    for _ in range(3):
        pcmove.tend(tracker.connect, time.time())
    assert len(told) == 1 and "로그인이 풀렸다" in str(told)


def test_a_console_that_never_had_a_worker_opens_nothing(wd, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pclink, "wants_any", lambda: False)
    monkeypatch.setattr(errand, "used", lambda: False)
    pcmove.tend(lambda: 1 / 0, time.time())


# ── 멈춘 뒤에 바뀐 빼기 ─────────────────────────────────────────────────────

def wait_push(conn, scene, n=4):  # noqa: F811
    """「기다린다」로 바꾼 뒤의 점검들."""
    pcleave.start(conn, "w1", how="wait", now=time.time())
    pcmove.unleft(conn)
    out = []
    for _ in range(n):
        out.append(pcleave._clear(conn, pcleave.pcs.get(conn, "w1"), pcleave.read(pcleave.pcs.get(conn, "w1")))[1])
        scene.snap[0] = max(scene.snap[0], time.time()) + 60
    return out


@pytest.fixture
def cutting(monkeypatch):
    """끊기 바로 앞까지 간다."""
    did = []
    monkeypatch.setattr(pcleave, "_gather", lambda *a: "")
    monkeypatch.setattr(pcleave, "_cut", lambda conn, name, away=False: did.append(name) or ("", ""))  # noqa: F811
    return did


def test_a_leave_that_turns_to_waiting_still_carries_what_it_stopped(scene, conn, lost, cutting):  # noqa: F811
    """안 멈춘 이슈는 안 옮긴다."""
    other = new(conn, "cc" + A[2:], pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00' WHERE issue_id=?", (other,))
    conn.commit()
    alive("w1", far_row(A, status="busy"))
    pcmove.leave_all(conn, "w1")
    alive("w1")
    wait_push(conn, scene)
    assert moves(conn, lost)[-1]["to_pc"] == "w2" and not moves(conn, other) and scene.ran == [("w1", "stop"), ("w2", "launch")]
    assert cutting and pcmove._steps() == {} and not any("취소" in t for t in said(conn, lost))


def test_a_stopped_session_that_someone_started_again_is_left_alone(scene, conn, lost, cutting):  # noqa: F811
    alive("w1", far_row(A, status="busy"))
    pcmove.leave_all(conn, "w1")
    alive("w1")
    pcmove.leave_all(conn, "w1")
    alive("w1", far_row(A))
    got = wait_push(conn, scene)
    assert "끝나기를 기다린다" in got[-1] and scene.ran == [("w1", "stop")] and not cutting and pcmove._steps() == {}


def test_a_session_still_stopping_when_the_choice_changes(scene, conn, lost, cutting):  # noqa: F811
    """아직 산 목록에 있다 — 다시 멈추라 하지 않고 기다리고, 사라지면 옮긴다."""
    alive("w1", far_row(A, status="busy"))
    pcmove.leave_all(conn, "w1")
    assert "끝나기를 기다린다" in wait_push(conn, scene, 2)[-1] and scene.ran == [("w1", "stop")] and not cutting
    alive("w1")
    wait_push(conn, scene)
    assert moves(conn, lost)[-1]["to_pc"] == "w2" and scene.ran == [("w1", "stop"), ("w2", "launch")] and cutting


@pytest.mark.parametrize("how", ["wait", "move"])
def test_leaving_again_before_the_handed_round_started(scene, conn, lost, monkeypatch, cutting, how):  # noqa: F811
    """취소해 w1 에 맡긴 회차가 자리를 기다리는데 다시 뺀다."""
    start = pcmove._start_round
    monkeypatch.setattr(pcmove, "_start_round", lambda c, i: None)
    alive("w1", far_row(A, status="busy"))
    pcmove.leave_all(conn, "w1")
    alive("w1")
    pcleave.cancel(conn, "w1")
    pcmove.unleft(conn)
    pcmove.unleft(conn)
    assert farwait.read(conn, lost).pc == "w1"
    monkeypatch.setattr(pcmove, "_start_round", start)
    wait_push(conn, scene) if how == "wait" else [leaving(conn), scene.upto_carry(), pcmove.leave_all(conn, "w1")]
    assert moves(conn, lost)[-1]["to_pc"] == "w2" and scene.ran.count(("w2", "launch")) == 1 and ("w1", "launch") not in scene.ran and pcmove._steps() == {}


def test_a_handed_round_that_failed_is_not_handed_again(scene, conn, lost, two):  # noqa: F811
    alive("w1", far_row(A, status="busy"))
    pcmove.leave_all(conn, "w1")
    alive("w1")
    ran = []
    two["w1"].say = lambda name, args: ran.append(name) or ("done", {"rc": 1, "out": "not logged in", "id8": "", "via": ""})
    pcleave.cancel(conn, "w1")
    for _ in range(4):
        pcmove.unleft(conn)
    assert ran == ["launch"] and pcmove._steps() == {}


def test_the_last_worker_is_forced_out_after_a_stop(scene, conn, lost, monkeypatch):  # noqa: F811
    """멈춘 뒤 끊겨 옮기지 못한 채 등록에서 지웠다. 그 이슈가 말없이 멈추지 않는다."""
    alive("w1", far_row(A, status="busy"))
    pcmove.leave_all(conn, "w1")
    alive("w1")
    conn.execute("DELETE FROM pc WHERE name='w1'")
    conn.commit()
    errand._mark_used()
    monkeypatch.setattr(pclink, "wants_any", lambda: False)
    monkeypatch.setattr(pcmove, "_start_round", lambda c, i: None)
    for _ in range(2):
        pcmove.tend(tracker.connect, time.time())
    assert farwait.read(conn, lost).round


# ── 물러선 뒤와 여럿을 옮길 때 ──────────────────────────────────────────────

def test_a_cancel_after_the_carry_gives_the_branch_back(scene, conn, lost, monkeypatch):  # noqa: F811
    did = []
    monkeypatch.setattr(pcmove, "_give_back", lambda c, i, s, t: did.append((s, t)))

    def carry(c, iid, src, to):
        pcleave.cancel(c, "w1")
        return json.loads(json.dumps(GOT))
    monkeypatch.setattr(pcmove, "carry", carry)
    scene.upto_carry()
    pcmove.leave_all(conn, "w1")
    assert did == [("w1", "w2")]


@pytest.mark.parametrize("status,n", [("", 0), ("idle", 0), ("busy", 1)])
def test_a_plain_chat_that_leaves(scene, conn, lost, status, n):  # noqa: F811
    conn.execute("UPDATE issue SET kind=? WHERE id=?", (tracker.CHAT_KIND, lost))
    conn.commit()
    scene.upto_carry(status)
    assert pcmove.leave_all(conn, "w1") == "" and scene.ran.count(("w2", "launch")) == n and moves(conn, lost)[-1]["to_pc"] == "w2"


def test_a_plain_chat_of_unknown_state_is_not_started_after_a_cancel(scene, conn, lost):  # noqa: F811
    conn.execute("UPDATE issue SET kind=? WHERE id=?", (tracker.CHAT_KIND, lost))
    conn.commit()
    alive("w1", far_row(A, status=""))
    pcmove.leave_all(conn, "w1")
    alive("w1")
    pcleave.cancel(conn, "w1")
    pcmove.unleft(conn)
    assert scene.ran == [("w1", "stop")] and pcmove._steps() == {}


@pytest.mark.parametrize("clears,waits", [(False, 1), (True, 4)])
def test_a_bridge_that_does_not_come_back_is_waited_for_once(scene, conn, lost, monkeypatch, clears, waits):  # noqa: F811
    """다시 이어지면 옮길 때마다 기다리고, 안 이어지면 한 번만이다. 나머지는 저마다 까닭을 말한다."""
    for i in range(4):
        new(conn, f"c{i}" + A[2:], pc="w1")
    n, asked = [], []
    monkeypatch.setattr(pcmove, "_wait_clear", lambda pc: n.append(pc))

    def one(c, iid, pc):
        asked.append(iid)
        return "" if clears or len(asked) == 1 else "산 목록을 못 읽어"
    monkeypatch.setattr(pcmove, "move_live", one)
    got = pcmove.leave_all(conn, "w1")
    assert (len(n), len(asked)) == (waits, 5) and (got == "") is clears
