"""결정 답 재개로 다음 회차가 뜨면 앞 회차 세션 정지를 건다(이슈 #2419).

실측(2026-12-06, #2393): 결정 답 자동 발사로 다음 회차가 뜬 다섯 이슈의 앞 회차가 프로세스 없이 agents 목록에
Needs input(blocked) 줄로 남았다. 인계 경로는 `_schedule_continue_stop` 으로 앞 세대 정지를 거는데 결정 재개
경로에는 그 일이 없었다.

양 상태(공리 1): 산 세션에 답을 넣은 경우(발사 없음)·발사가 막힌 경우는 정지를 걸지 않고, 사람이 붙인 세션·살려
둠·목록에 없는 세대도 건드리지 않는다.
"""
import json

import pytest

import batch
import dispatch
import issues
import tracker
import work
from helpers import capture_notes

TAG = "wait:decision"
OLD, NEW = "aaaaaaaa", "bbbbbbbb"
SID_OLD = "aaaaaaaa-1111-4222-8333-944455556666"


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def _quiet_notify(monkeypatch):
    capture_notes(monkeypatch)


@pytest.fixture()
def listed(monkeypatch):
    """agents 목록 — 기본은 앞 세대가 프로세스 없이 blocked 줄로 남은 모양(실측 꼴)."""
    rows = [{"id": OLD, "state": "blocked", "status": "", "pid": ""},
            {"id": NEW, "state": "working", "status": "busy", "pid": "77"}]
    monkeypatch.setattr(dispatch, "agents", lambda: rows)
    return rows


@pytest.fixture()
def launch(monkeypatch):
    out = {"line": f"launched · {NEW} (결정 답 재개)"}
    monkeypatch.setattr(issues, "_auto_launch", lambda c, iid, last, **kw: out["line"])
    return out


def _stops(conn):
    out = [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind='stop' ORDER BY id")]
    for r in out:
        r["payload"] = json.loads(r["payload"])
    return out


def _stop_log(conn, iid):
    """`[앞 회차 정지]` 줄 — 발사 줄(`[결정 재개] …`) 바로 뒤 따로 선다. 없으면 ''."""
    return next((r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith("[앞 회차 정지]")), "")


def _issue(conn, *, owned=True):
    iid = tracker.create(conn, "결정 재개 대상", tags=TAG, size="M")
    if owned:
        tracker.add_session(conn, iid, "i1x1", claude_sid=SID_OLD, bg_id=OLD, skip_perms=1, notify=1)
    else:
        tracker.add_session(conn, iid, "i1x1", claude_sid="", bg_id="", skip_perms=1, notify=1)  # 발사분은 있다
        tracker.attach_session(conn, iid, OLD, {"name": "터미널", "sid": SID_OLD}, origin="attach")
    did = tracker.add_decision(conn, iid, title="결정", body="본문", options=["가", "나"])
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    return iid


def test_decision_launch_queues_a_guarded_stop_for_the_prior_round(conn, listed, launch):
    iid = _issue(conn)
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    [w] = _stops(conn)
    assert st == "launched" and line.startswith("[결정 재개] 마지막 결정에 사람이 답했다")
    assert _stop_log(conn, iid) == f"[앞 회차 정지] 앞 세대 {OLD} 는 곧 정지한다(관제소 일 #{w['id']})"
    assert (w["executor_id"], w["issue_id"], w["state"]) == ("local", iid, "queued")
    assert w["payload"]["bg_id"] == OLD and w["payload"]["if_alive"] == NEW      # 새 세대가 살아 있을 때만
    assert w["payload"]["idle_by"] >= work._now(dispatch.STOP_DELAY_SEC - 5)     # 상한 뒤 조건 없이
    assert line in [r["text"] for r in tracker.logs(conn, iid)]


def test_stop_line_comes_right_after_the_launch_line(conn, listed, launch):
    """줄 차례 — 발사 줄(`[결정 재개] … 세션 자동 발사`)이 먼저, `[앞 회차 정지]` 줄이 바로 뒤다. 발사 조각(`batch._launch_round`)을
    떼어 냈어도 정지 줄은 부르는 쪽이 발사 줄 뒤에 적는다(이슈 #20494 판 2 Task 4)."""
    iid = _issue(conn)
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    rows = sorted(tracker.logs(conn, iid), key=lambda r: r["id"])
    at = next(k for k, r in enumerate(rows) if r["text"] == line)
    assert st == "launched" and rows[at + 1]["text"].startswith("[앞 회차 정지] 앞 세대 ")
    assert len(rows) == at + 2                                                   # 정지 줄이 마지막이다


def test_blocked_launch_queues_nothing(conn, listed, launch):
    launch["line"] = "launch-blocked: 산 세션이 있다 (발사는 관제소에서)"
    iid = _issue(conn)
    st, _ = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert st == "failed" and _stops(conn) == []


def test_prior_round_gone_from_the_list_is_left_alone(conn, listed, launch):
    del listed[0]
    iid = _issue(conn)
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert st == "launched" and _stop_log(conn, iid) == "" and _stops(conn) == []


def test_human_attached_session_is_not_stopped(conn, listed, launch):
    iid = _issue(conn, owned=False)
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert st == "launched" and _stops(conn) == [] and _stop_log(conn, iid) == ""


def test_kept_prior_round_is_not_stopped(conn, listed, launch):
    iid = _issue(conn)
    conn.execute("UPDATE issue_session SET keep=1 WHERE issue_id=? AND bg_id=?", (iid, OLD))
    conn.commit()
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert st == "launched" and _stops(conn) == [] and f"앞 세대 {OLD} 는 살려 둠" in _stop_log(conn, iid)


def test_agents_failure_keeps_the_launch(conn, launch, monkeypatch):
    def boom():
        raise RuntimeError("agents 조회 실패(rc=1)")
    monkeypatch.setattr(dispatch, "agents", boom)
    iid = _issue(conn)
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert st == "launched" and _stops(conn) == [] and "agents 목록을 못 읽어" in _stop_log(conn, iid)


def test_helper_ignores_non_bg_ids_and_the_new_round_itself(conn, listed):
    iid = _issue(conn)
    assert issues.schedule_prior_stop(conn, iid, "") == ""
    assert issues.schedule_prior_stop(conn, iid, "(결정") == ""
    assert issues.schedule_prior_stop(conn, iid, OLD) == ""                     # 새 세대가 곧 그 세대면 멈출 앞 세대가 없다
    assert _stops(conn) == []
