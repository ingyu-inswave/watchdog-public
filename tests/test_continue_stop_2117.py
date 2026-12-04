"""이어달리기 뒤 옛 세대 정지를 15초 고리로 당긴다(이슈 #2117).

잠금 정리(`sessguard.resolve_leases`)만 기다리면 5분 점검 주기라 옛 세대가 턴을 끝내고도 몇 분 떠 있었다
(#2105 2회차 c8f95ab0 — 쉰 뒤 5분 5초). 이어달리기 발사가 정지 일을 바로 넣고, 처리기는 새 세대가 살아 있고
옛 세대가 턴을 끝냈을 때 멈추며, 상한(`idle_by`)이 지나면 조건 없이 멈춘다."""
import json

import pytest

import dispatch
import issues
import sessguard
import tracker
import work
from helpers import write_session

OLD, NEW = "aaaaaaaa", "deadbeef"           # NEW 는 `_isolate_dispatch_run_claude` 가 돌려주는 id8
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


def _stops(conn):
    out = [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind='stop' ORDER BY id")]
    for r in out:
        r["payload"] = json.loads(r["payload"])
    return out


def _issue(conn, alive, owned=True):
    iid = tracker.create(conn, "판", size="M")
    if owned:
        tracker.add_session(conn, iid, "lbl", SID_A, OLD)                 # 관제소 발사분
    else:
        tracker.attach_session(conn, iid, OLD, {"sid": SID_A}, origin="attach")
    write_session(sessguard.root(), SID_A, pid=11, status="busy")         # 부른 세션 자신은 일하는 중
    alive[11] = "100"
    return iid


# ── 1. 발사 쪽 — 이어달리기만, 관제소가 띄운 옛 세대만 ─────────────────────────

def test_continue_launch_queues_an_idle_wait_stop_for_the_caller(conn, alive, _isolate_dispatch_run_claude):
    iid = _issue(conn, alive)
    before = work._now()
    line = issues._auto_launch(conn, iid, {}, caller=OLD, lease_kind="continue")
    [w] = _stops(conn)
    assert line.startswith(f"launched · {NEW} (") and f"옛 세대 {OLD} 는 턴을 끝내면 곧 정지한다(관제소 일 #{w['id']})" in line
    assert (w["executor_id"], w["issue_id"], w["state"]) == ("local", iid, "queued")
    assert w["payload"]["bg_id"] == OLD and w["payload"]["if_alive"] == NEW
    assert w["not_before"] <= work._now()                                  # 다음 고리(15초)가 바로 집는다
    assert w["payload"]["idle_by"] >= work._now(dispatch.STOP_DELAY_SEC - 5) and w["payload"]["idle_by"] > before
    # 잠금은 그대로 남는다 — 정지가 먹었는지는 잠금 정리가 보고 닫는다
    assert [(x["old_bg"], x["new_bg"]) for x in tracker.leases_open(conn, iid)] == [(OLD, NEW)]


def test_human_caller_is_not_stopped(conn, alive, _isolate_dispatch_run_claude):
    """사람 터미널 세션(관제소 발사분이 아님)은 잠금 정리처럼 멈추지 않는다(spec 9.2)."""
    iid = _issue(conn, alive, owned=False)
    line = issues._auto_launch(conn, iid, {}, caller=OLD, lease_kind="continue")
    assert line.startswith("launched") and "정지" not in line and _stops(conn) == []


def test_kept_caller_is_not_stopped(conn, alive, _isolate_dispatch_run_claude):
    """인계 전에 살려 둠이 켜진 옛 세대(기술지원 세션·`--keep-session`)에는 정지 일을 넣지 않는다."""
    iid = _issue(conn, alive)
    conn.execute("UPDATE issue_session SET keep=1 WHERE issue_id=? AND bg_id=?", (iid, OLD))
    conn.commit()
    line = issues._auto_launch(conn, iid, {}, caller=OLD, lease_kind="continue")
    assert line.startswith(f"launched · {NEW}") and "살려 둠이 켜져 있어 정지를 걸지 않았다" in line
    assert _stops(conn) == []


def test_keep_after_handoff_cancels_the_queued_stop(conn, alive, _isolate_dispatch_run_claude):
    """인계 뒤에 켠 살려 둠은 기존 `_keep_session` 이 대기 중인 정지 일을 거둔다."""
    iid = _issue(conn, alive)
    issues._auto_launch(conn, iid, {}, caller=OLD, lease_kind="continue")
    [w] = _stops(conn)
    kept, cancelled = issues._keep_session(conn, iid, OLD)
    assert kept and cancelled == [w["id"]] and _stops(conn)[0]["state"] == "cancelled"


def test_other_lease_kinds_and_no_caller_queue_nothing(conn):
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", SID_A, OLD)
    assert issues._schedule_continue_stop(conn, iid, "relay", OLD, NEW) == ""
    assert issues._schedule_continue_stop(conn, iid, "continue", "", NEW) == ""
    assert _stops(conn) == []


def test_stop_queue_failure_keeps_the_launch(conn, alive, monkeypatch, _isolate_dispatch_run_claude):
    def boom(*a, **kw):
        raise LookupError("실행기 없음")
    monkeypatch.setattr(dispatch, "schedule_stop", boom)
    iid = _issue(conn, alive)
    line = issues._auto_launch(conn, iid, {}, caller=OLD, lease_kind="continue")
    assert line.startswith(f"launched · {NEW}") and "정지 예약 실패" in line and "5분 점검" in line
    assert len(_isolate_dispatch_run_claude) == 1 and tracker.leases_open(conn, iid)


# ── 2. 처리기 — 턴 끝을 기다리고, 상한이 지나면 멈춘다 ──────────────────────────

def _agents(monkeypatch, rows):
    monkeypatch.setattr(dispatch, "agents", lambda: rows)


def _stopper(monkeypatch):
    stopped = []
    monkeypatch.setattr(dispatch, "_stop_now", lambda bg: stopped.append(bg) or (True, f"stopped {bg}"))
    return stopped


def test_busy_old_generation_is_held_until_idle(monkeypatch):
    stopped = _stopper(monkeypatch)
    p = {"bg_id": OLD, "if_alive": NEW, "idle_by": work._now(120)}
    _agents(monkeypatch, [{"id": NEW, "status": "busy"}, {"id": OLD, "state": "working", "status": "busy"}])
    _v, state, result = dispatch._h_stop(p)
    assert state == "held" and result["retry_sec"] == dispatch.IDLE_POLL_SEC and stopped == []
    # 쉬는 세션도 `state` 가 working 으로 남는다 — 판정은 status 다
    _agents(monkeypatch, [{"id": NEW, "status": "busy"}, {"id": OLD, "state": "working", "status": "idle"}])
    assert dispatch._h_stop(p)[1] == "done" and stopped == [OLD]


def test_deadline_passed_stops_even_if_busy(monkeypatch):
    stopped = _stopper(monkeypatch)
    _agents(monkeypatch, [{"id": NEW, "status": "busy"}, {"id": OLD, "status": "busy"}])
    assert dispatch._h_stop({"bg_id": OLD, "if_alive": NEW, "idle_by": work._now(-1)})[1] == "done"
    assert stopped == [OLD]


def test_new_generation_missing_still_refuses_before_waiting(monkeypatch):
    stopped = _stopper(monkeypatch)
    _agents(monkeypatch, [{"id": OLD, "status": "idle"}])
    with pytest.raises(work.Refused, match="STOP-SKIPPED"):
        dispatch._h_stop({"bg_id": OLD, "if_alive": NEW, "idle_by": work._now(120)})
    assert stopped == []


def test_old_generation_already_gone_is_not_held(monkeypatch):
    """옛 세대가 목록에 없으면 기다릴 턴이 없다 — 기다리지 않고 정지를 보낸다(없는 id 의 정지는 해가 없다)."""
    stopped = _stopper(monkeypatch)
    _agents(monkeypatch, [{"id": NEW, "status": "busy"}])
    assert dispatch._h_stop({"bg_id": OLD, "if_alive": NEW, "idle_by": work._now(120)})[1] == "done"
    assert stopped == [OLD]


# ── 3. 대기 일 고리 — held 는 같은 일 번호로 15초 뒤 다시 ─────────────────────

def test_local_queue_retries_a_held_stop_then_stops_once_idle(conn, monkeypatch):
    stopped = _stopper(monkeypatch)
    wid = dispatch.schedule_stop(conn, OLD, delay=0, if_alive=NEW, idle_by=work._now(120))
    _agents(monkeypatch, [{"id": NEW, "status": "busy"}, {"id": OLD, "status": "busy"}])
    assert work.run_queued(conn) == [wid] and stopped == []
    [w] = _stops(conn)
    assert w["id"] == wid and w["state"] == "queued" and w["lease_until"] is None
    assert work._now(dispatch.IDLE_POLL_SEC - 2) <= w["not_before"] <= work._now(dispatch.IDLE_POLL_SEC + 2)
    assert work.run_queued(conn) == []                                     # 아직 때가 아니다
    _agents(monkeypatch, [{"id": NEW, "status": "busy"}, {"id": OLD, "status": "idle"}])
    assert work.run_queued(conn, now=work._now(dispatch.IDLE_POLL_SEC + 1)) == [wid]
    assert stopped == [OLD] and _stops(conn)[0]["state"] == "done"
    assert work.run_queued(conn, now=work._now(600)) == []                 # 한 번만


def test_report_held_default_retry_is_unchanged(conn):
    """팀 실행기의 `held`(풀 소진)는 종전대로 HELD_RETRY_SEC 뒤다 — `retry_sec` 는 준 쪽만 바꾼다."""
    wid = work.enqueue(conn, "stop", {"bg_id": OLD}, executor_id="local", not_before=work._now())
    [r] = work.lease(conn, "local", free=0, delayed_only=True)
    assert r["id"] == wid
    row = work.report(conn, "local", wid, "held", {})
    assert row["state"] == "queued" and row["not_before"] >= work._now(work.HELD_RETRY_SEC - 2)
