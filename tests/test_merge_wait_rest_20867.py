"""이슈 #20867 — 기다리던 머지가 들어갔는데 상한이나 날짜 예약 때문에 못 깬 대기자가 저절로 이어 뜬다.

12-30 실측 둘. ① #20794 의 착지가 후속 셋을 띄우고 넷째 #20848 은 #20794 로그에만 「수동 발사 필요」로 남겼다 — 그 착지는 다시
오지 않아 아무도 안 깨웠다. ② 예약이 선 #20811·#20816 은 착지 때 안 깨고, `merge-request --wait` 가 건 선행이 남아 예약한 때에도
발사 문이 「선행이 안 끝났다」로 막았다.

고친 뒤: 넘은 대기자는 제 로그에 한 줄을 남기고 다음 tick 들이 상한씩 이어 깨운다. 예약이 선 대기자는 `--wait` 가 건 그 선행만
풀리고 예약은 그대로다. 사람이 건 선행은 남는다."""
import datetime as dt

import pytest

import batch
import issues
import launchgate
import notify
import sessguard
import tracker

SHA = "c0ffee11234567"
MAX = batch.PUSH_RESUME_MAX


@pytest.fixture
def launches(monkeypatch):
    seen = []
    monkeypatch.setattr(notify, "emit", lambda *a, **k: True)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda conn, iid, last, **k: seen.append(iid) or "launched · zzzz9999 (머지 재개)")
    return seen


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def _deps(conn, iid):
    return [r[0] for r in conn.execute("SELECT dep_id FROM issue_dep WHERE issue_id=? ORDER BY dep_id", (iid,))]


def _doing(conn, title, **k):
    iid = tracker.create(conn, title, size="M", **k)
    tracker.update(conn, iid, state="doing")
    return iid


def _tick(conn):
    """5분 뒤의 tick — 대기 사건을 5분 앞으로 민다."""
    at = (dt.datetime.fromisoformat(tracker._now()) - dt.timedelta(minutes=5)).isoformat(timespec="seconds")
    conn.execute("UPDATE session_event SET at=? WHERE kind=? AND at>?", (at, batch.MISSED_WAKE_EV, at))
    conn.commit()
    return batch.retry_missed_wakes(conn)


def _crowd(conn, n):
    rival = _doing(conn, "상대")
    kids = []
    for k in range(n):
        kids.append(tracker.create(conn, f"대기자 {k}", size="M", tags="wait:merge"))
        assert tracker.add_dep(conn, kids[-1], rival) is None
    return rival, kids


def _booked_waiter(conn, rival, *, mark=True, days=1):
    """`--wait` 로 `rival` 의 요청을 기다리며 앞날 예약을 건 이슈 — (이슈, 요청 번호)."""
    rid = tracker.merge_req_create(conn, rival, "rival-branch", "초록", repo="edge")
    tracker.merge_req_mark(conn, rid, "approved", "")
    me = _doing(conn, "예약한 대기자", tags="wait:merge")
    assert tracker.add_dep(conn, me, rival) is None
    if mark:
        issues.note_wait_dep(conn, me, rival, rid)
        tracker.add_event(conn, issues.CONFLICT_WAIT_EV, issue_id=me, detail=str(rid))
    day = (dt.date.fromisoformat(tracker.today_str()) + dt.timedelta(days=days)).isoformat()
    assert tracker.resv_set(conn, me, f"{day}T09:00", "착지했나")
    return me, rid


def _land(conn, rival, rid=0):
    if rid:
        tracker.merge_req_mark(conn, rid, "merged", "")
    return batch.resume_on_merge(rival, SHA, branch="rival-branch", conn=conn, rid=rid)


def test_over_cap_waiters_wake_on_next_ticks_by_the_same_cap(conn, launches):
    rival, kids = _crowd(conn, MAX * 2 + 1)
    n, summary = _land(conn, rival)
    assert n == MAX and launches == kids[:MAX] and "수동 발사" not in summary
    for k in kids[MAX:]:
        assert "wait:merge" in _tags(conn, k)
        assert len([t for t in _logs(conn, k) if t.startswith("[머지 재개 보류]") and "다음 차례에 이어 깨운다" in t]) == 1

    assert batch.retry_missed_wakes(conn)["launched"] == 0, "착지한 그 tick 에는 더 띄우지 않는다"
    assert _tick(conn) == {"delivered": 0, "launched": MAX, "failed": 0, "waiting": 1}
    assert launches == kids[:MAX * 2]
    assert _tick(conn)["launched"] == 1 and launches == kids
    assert not any(_tick(conn).values()) and launches == kids
    assert all("wait:merge" not in _tags(conn, k) for k in kids)


def test_over_cap_waiter_already_moved_on_is_left_alone(conn, launches):
    """그새 사람이 띄운 이슈는 다시 안 띄운다."""
    rival, kids = _crowd(conn, MAX + 1)
    _land(conn, rival)
    tracker.add_session(conn, kids[-1], "bg", "by-hand1", "", "")
    conn.execute("UPDATE issue_session SET created='2099-01-01T00:00:00' WHERE issue_id=?", (kids[-1],))
    conn.commit()
    assert not any(_tick(conn).values()) and kids[-1] not in launches


def test_over_cap_waiter_that_gets_held_is_not_launched(conn, launches):
    rival, kids = _crowd(conn, MAX + 1)
    _land(conn, rival)
    tracker.update(conn, kids[-1], state="hold")
    assert _tick(conn)["launched"] == 0 and kids[-1] not in launches
    tracker.update(conn, kids[-1], state="doing")
    assert _tick(conn)["launched"] == 1 and launches[-1] == kids[-1]


@pytest.mark.parametrize("how", ["failed", "far"])
def test_over_cap_waiter_whose_first_try_fails_says_so_once(conn, monkeypatch, launches, how):
    rival, kids = _crowd(conn, MAX + 1)
    _land(conn, rival)
    told = []
    monkeypatch.setattr(batch, "_missed_notify", lambda c, iid, line: told.append(iid))
    monkeypatch.setattr(batch, "_wake_waiter_live", lambda *a, **k: (how, "산 세션 ab 전달 실패: 거절", ""))
    before = len(_logs(conn, kids[-1]))
    assert _tick(conn)["waiting"] == 1 and _tick(conn)["waiting"] == 1
    assert len(_logs(conn, kids[-1])) == before + 1
    assert told == ([kids[-1]] if how == "failed" else [])


def test_booked_waiter_is_freed_at_landing_and_wakes_at_its_time(conn, launches):
    rival = _doing(conn, "여러 판짜리 상대")
    me, rid = _booked_waiter(conn, rival)
    at = tracker.get(conn, me)["resv_at"]
    n, summary = _land(conn, rival, rid)
    row = tracker.get(conn, me)
    assert n == 0 and launches == [], "예약을 앞당기지 않는다"
    assert row["resv_at"] == at and _deps(conn, me) == [] and "wait:merge" not in _tags(conn, me)
    assert launchgate.block(conn, row, by="date") is None and f"#{me}" in summary
    batch.wake_waiting_pans(now=f"{tracker.today_str()}T23:59", conn=conn)
    assert launches == []
    batch.wake_waiting_pans(now=at, conn=conn)
    assert launches == [me]


def test_booked_waiter_keeps_the_dep_a_person_set(conn, launches):
    rival = _doing(conn, "상대")
    me, rid = _booked_waiter(conn, rival, mark=False)
    _land(conn, rival, rid)
    assert _deps(conn, me) == [rival] and "wait:merge" in _tags(conn, me) and launches == []


def test_booked_waiter_with_another_dep_keeps_that_dep_and_the_tag(conn, launches):
    rival, other = _doing(conn, "상대"), _doing(conn, "사람이 건 선행")
    me, rid = _booked_waiter(conn, rival)
    assert tracker.add_dep(conn, me, other) is None
    _land(conn, rival, rid)
    assert _deps(conn, me) == [other] and "wait:merge" in _tags(conn, me)
    assert any(f"남은 선행 #{other}" in t for t in _logs(conn, me))


def test_booked_waiter_is_not_freed_by_another_request_of_the_same_issue(conn, launches):
    """기다리는 요청이 아직 열려 있으면 같은 이슈의 다른 착지는 대기를 풀지 않는다."""
    rival = _doing(conn, "상대")
    me, _rid = _booked_waiter(conn, rival)
    other = tracker.merge_req_create(conn, rival, "other-branch", "초록", repo="edge")
    _land(conn, rival, other)
    assert _deps(conn, me) == [rival] and "wait:merge" in _tags(conn, me)


def test_waiter_booked_while_queued_over_the_cap_is_freed_too(conn, launches):
    rival, _kids = _crowd(conn, MAX)
    me, rid = _booked_waiter(conn, rival)
    at = tracker.get(conn, me)["resv_at"]
    tracker.resv_clear(conn, me, at=at)
    _land(conn, rival, rid)
    assert me not in launches and _deps(conn, me) == [rival]
    assert tracker.resv_set(conn, me, at, "나중에")
    _tick(conn)
    assert me not in launches and _deps(conn, me) == [] and tracker.get(conn, me)["resv_at"] == at


def test_wait_note_says_the_booking_still_wakes(conn, launches):
    me, _rid = _booked_waiter(conn, _doing(conn, "상대"))
    note = batch.wait_gate_note(conn, me)
    assert "예약한 때에 깬다" in note and "막은 것을 풀어야" not in note
