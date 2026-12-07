"""이슈 #20018 판 1 — 예약 판정(`reserve.of_body`·`of`·`word`·`text`). 예약은 저장하는 상태가 아니라 판 장부에서 계산하는 사실이다.
날짜는 오늘에서 센다(절대 날짜 금지)."""
import datetime
import os
import subprocess
import sys

import pytest

import pan_ledger
import reserve
import tracker

COND = "전환 뒤 이레 지켜보기"


def _day(delta):
    return (datetime.date.today() + datetime.timedelta(days=delta)).isoformat()


TODAY = _day(0)


def _wait(delta, cond=COND):
    return f"기다림 {_day(delta)} — {cond}"


def _body(*states):
    """상태 글마다 판 하나인 장부 본문 — 빈 글은 손 안 댄 판."""
    n = len(states)
    blocks = "".join(f"### 판 {k}/{n} — 판{k}\n크기: M\n" + (f"상태: {s}\n" if s else "") + "\n"
                     for k, s in enumerate(states, 1))
    return f"머리 글\n{pan_ledger.BEGIN}\n## 판 장부\n\n{blocks}{pan_ledger.END}\n"


def _issue(conn, *states, state="open"):
    iid = tracker.create(conn, "트랙", size="L", body=_body(*states))
    if state != "open":
        tracker.update(conn, iid, state=state)
    return iid


def _of(conn, iid, today=TODAY):
    return reserve.of(conn, tracker.get(conn, iid), today)


def _woke(conn, iid, k, delta, tail="launched"):
    tracker.add_log(conn, iid, f"{pan_ledger.WAKE_TAG} 판 {k} {_day(delta)} — {tail}")


# ── of_body(순수) ─────────────────────────────────────────────────────

@pytest.mark.parametrize("body", ["", None, "장부 없는 글", f"{pan_ledger.BEGIN}\n판 없는 구획\n{pan_ledger.END}"])
def test_no_ledger_is_no_reservation(body):
    assert reserve.of_body(body, TODAY) is None


def test_all_remaining_pans_waiting_is_a_reservation():
    r = reserve.of_body(_body("끝남 abc1234", "안 함 1.1", _wait(6)), TODAY)
    assert r == reserve.Resv(at=_day(6), cond=COND, pan=3, n=3, left=1, past=False, why="")


@pytest.mark.parametrize("other", ["진행", "", "기다림 언젠가"])
def test_any_other_remaining_pan_means_no_reservation(other):
    assert reserve.of_body(_body(_wait(6), other), TODAY) is None


def test_all_finished_is_no_reservation():
    assert reserve.of_body(_body("끝남 abc1234", "안 함 1.1"), TODAY) is None


def test_earliest_date_is_picked():
    r = reserve.of_body(_body(_wait(9, "늦은 것"), _wait(2, "이른 것"), _wait(2, "같은 날 뒤 판")), TODAY)
    assert (r.at, r.pan, r.cond, r.left) == (_day(2), 2, "이른 것", 3)


def test_date_before_today_is_past_and_today_is_not():
    r = reserve.of_body(_body(_wait(-3)), TODAY)
    assert r.past and r.why == reserve.WHY_MISSED
    assert not reserve.of_body(_body(_wait(0)), TODAY).past


# ── of(깨움 기록·이슈 상태) ─────────────────────────────────────────────

def test_of_reads_the_ledger_of_an_open_issue(conn):
    for state in ("open", "doing"):
        r = _of(conn, _issue(conn, "끝남 abc1234", _wait(6), state=state))
        assert (r.at, r.pan, r.n, r.left, r.past) == (_day(6), 2, 2, 1, False)


def test_closed_issue_is_not_a_reservation(conn):
    iid = _issue(conn, _wait(6))
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    assert _of(conn, iid) is None


def test_woken_date_moves_on_to_the_next_unwoken_one(conn):
    iid = _issue(conn, _wait(-2, "깨운 판"), _wait(5, "다음 판"))
    _woke(conn, iid, 1, -2)
    r = _of(conn, iid)
    assert (r.at, r.pan, r.cond, r.past) == (_day(5), 2, "다음 판", False)


def test_missed_date_wins_over_a_woken_one(conn):
    iid = _issue(conn, _wait(-5), _wait(-2))
    _woke(conn, iid, 1, -5)
    r = _of(conn, iid)
    assert (r.at, r.pan, r.past, r.why) == (_day(-2), 2, True, reserve.WHY_MISSED)


def test_all_woken_is_past_at_the_latest_woken_date(conn):
    iid = _issue(conn, _wait(0, "오늘 깨운 판"), _wait(-4))
    _woke(conn, iid, 2, -4)
    _woke(conn, iid, 1, 0)
    r = _of(conn, iid)
    assert (r.at, r.pan, r.past, r.why) == (_day(0), 1, True, reserve.WHY_STALE)


def test_today_before_the_wake_is_not_past(conn):
    r = _of(conn, _issue(conn, _wait(0)))
    assert r.at == TODAY and not r.past


def test_failed_wake_line_is_not_a_wake(conn):
    iid = _issue(conn, _wait(0))
    tracker.add_log(conn, iid, f"{pan_ledger.WAKE_FAIL_TAG} 판 1 {TODAY} — 세션 확인 실패, 띄우지 않음: x")
    assert not _of(conn, iid).past


@pytest.mark.parametrize("tail, want", [
    ("launched", reserve.WHY_STALE),
    ("delivered", reserve.WHY_STALE),
    ("blocked: launch-skipped: 띄우지 말라고 넘긴 판이다(표식 hold:no-launch) — 사람이 띄운다",
     "띄우지 말라고 넘긴 판이다(표식 hold:no-launch)"),
    ("blocked: 미발사 — 12-15 까지 보관 중이다(기한이 차면 돌아온다)", "12-15 까지 보관 중이다(기한이 차면 돌아온다)"),
    ("blocked", reserve.WHY_BLOCKED),
    ("backstop", reserve.WHY_BACKSTOP),
])
def test_past_why_comes_from_the_wake_line(conn, tail, want):
    """깨웠는데 못 뜬 까닭은 `batch.wake_waiting_pans` 가 남긴 줄의 첫 문장이다(#2118 꼴)."""
    iid = _issue(conn, _wait(-1))
    _woke(conn, iid, 1, -1, tail)
    assert _of(conn, iid).why == want


def test_machine_hold_is_a_reservation_and_human_hold_is_not(conn):
    ours = _issue(conn, _wait(6), state="hold")
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=ours, detail=f"1:{_day(6)}")
    human = _issue(conn, _wait(6), state="hold")
    blocked = _issue(conn, _wait(6), state="hold")
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=blocked)
    tracker.add_event(conn, "decision_block", issue_id=blocked)
    assert _of(conn, ours).at == _day(6)
    assert _of(conn, human) is None and _of(conn, blocked) is None


def test_future_reservation_costs_no_query(conn):
    """열린 이슈마다 부르므로 장부가 없거나 앞날 예약이면 DB 를 안 읽는다."""
    rows = [tracker.get(conn, _issue(conn, _wait(6))), tracker.get(conn, tracker.create(conn, "장부 없음", size="S"))]
    seen = []
    conn.set_trace_callback(seen.append)
    try:
        got = [reserve.of(conn, r, TODAY) for r in rows]
    finally:
        conn.set_trace_callback(None)
    assert got[0] is not None and got[1] is None and seen == []


# ── 예약을 잡은 때(발사 실패 기록과 견준다) ───────────────────────────────

def test_made_after_reads_the_ledger_log_in_row_order(conn):
    iid = _issue(conn, "진행")
    before = tracker.add_log(conn, iid, "[발사 실패] 앞")
    assert pan_ledger.apply(conn, iid, 1, _wait(6))[0] == 200
    after = tracker.add_log(conn, iid, "[발사 실패] 뒤")
    stamp = f"{TODAY}T07:00:00"
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=?", (stamp, iid))     # 같은 초 — 행 번호로 가른다
    conn.commit()
    assert reserve.made_after(conn, iid, stamp, before) and not reserve.made_after(conn, iid, stamp, after)
    assert reserve.made_after(conn, iid, f"{TODAY}T06:00:00", after)             # 시각이 앞서면 행 번호는 안 본다


def test_made_after_ignores_other_ledger_changes(conn):
    iid = _issue(conn, _wait(6))
    lid = tracker.add_log(conn, iid, "[발사 실패] x")
    assert pan_ledger.apply(conn, iid, 1, "진행")[0] == 200          # 기다림 → 진행 은 예약을 잡은 것이 아니다
    assert not reserve.made_after(conn, iid, f"{_day(-1)}T00:00:00", lid)


@pytest.mark.parametrize("ev", [pan_ledger.RESV_ON_EV, pan_ledger.WAIT_BLOCK_EV])
def test_made_after_reads_the_booking_event(conn, ev):
    """같은 날짜로 다시 건 기다림은 장부 로그가 없고(무동작) 사건만 남는다."""
    iid = _issue(conn, _wait(6))
    lid = tracker.add_log(conn, iid, "[발사 실패] x")
    tracker.add_event(conn, ev, issue_id=iid, detail=f"1:{_day(6)}")
    assert reserve.made_after(conn, iid, f"{_day(-1)}T00:00:00", lid)
    assert not reserve.made_after(conn, iid, f"{_day(1)}T00:00:00", lid)


# ── 낱말 ──────────────────────────────────────────────────────────────

def _resv(delta, **kw):
    return reserve.Resv(**{"at": _day(delta), "cond": COND, "pan": 6, "n": 7, "left": 1, "past": False, "why": "", **kw})


def test_word():
    assert reserve.word(_resv(6), TODAY) == f"예약 {_day(6)[5:]}"
    assert reserve.word(_resv(0), TODAY) == "예약 오늘 08:00"
    assert reserve.word(_resv(1), TODAY) == "예약 내일 08:00"
    assert reserve.word(_resv(-3, past=True, why="x"), TODAY) == f"지난 예약 {_day(-3)[5:]}"
    assert reserve.word(_resv(0, past=True, why="x"), TODAY) == f"지난 예약 {TODAY[5:]}"


def test_text_says_the_condition_is_checked_after_the_launch():
    assert reserve.text(_resv(6), TODAY) == f"예약 {_day(6)[5:]} · 뜨면 먼저: {COND}"
    assert reserve.text(_resv(-3, past=True, why="까닭"), TODAY) == f"지난 예약 {_day(-3)[5:]} · 까닭"


def test_wake_clock_is_the_batch_seed():
    import batch
    assert batch.CATALOG["pan-wake"]["seed"] == [("*", reserve.WAKE_AT)]


def test_reserve_does_not_load_the_heavy_modules():
    out = subprocess.run([sys.executable, "-c", "import sys, reserve; print([m for m in "
                          "('issues', 'flow', 'batch', 'chain_state') if m in sys.modules])"],
                         capture_output=True, text=True, cwd=os.path.dirname(os.path.abspath(reserve.__file__)))
    assert out.stdout.strip() == "[]", out.stderr
