"""이슈 #20018 — 예약 판정(`reserve.of_row`·`of`·`target_pan`·`word`·`text`)과 장부 없는 예약의 칸(`tracker.resv_*`). 예약은 저장하는
상태가 아니라 판 장부나 이슈 행의 날짜에서 계산하는 사실이다. 두 자리의 예약은 나란히 잰다. 날짜는 오늘에서 센다(절대 날짜 금지)."""
import datetime
import os
import subprocess
import sys

import pytest

import chain_state
import pan_ledger
import reserve
import team_fixture
import teamapply
import teamschema
import tracker
from server import journal

COND = "전환 뒤 이레 지켜보기"


def _day(delta):
    """부르는 때의 오늘에서 센다 — 모듈 상수로 잡으면 수집과 실행 사이에 자정이 지날 때 제품의 오늘과 어긋난다(#20138)."""
    return (datetime.date.today() + datetime.timedelta(days=delta)).isoformat()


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


def _of(conn, iid):
    return reserve.of(conn, tracker.get(conn, iid), _day(0))


def _woke(conn, iid, k, delta, tail="launched"):
    tracker.add_log(conn, iid, f"{pan_ledger.WAKE_TAG} 판 {k} {_day(delta)} — {tail}")


PLACES = ("ledger", "row")             # 예약이 적힌 자리 — 판 장부의 기다림 판, 이슈 행의 칸


def _booked(conn, place, delta, *, cond=COND, woke="", state="open"):
    """그 자리에 예약을 적은 이슈. `woke` 는 깨웠는데 안 뜬 까닭(장부는 깨운 줄, 행은 `resv_woke`)."""
    if place == "ledger":
        iid = _issue(conn, _wait(delta, cond), state=state)
        if woke:
            _woke(conn, iid, 1, delta, woke)
        return iid
    iid = tracker.create(conn, "장부 없음", size="S")
    if state != "open":
        tracker.update(conn, iid, state=state)
    assert tracker.resv_set(conn, iid, _day(delta), cond)
    if woke:
        assert tracker.resv_woke(conn, iid, _day(delta), woke)
    return iid


def _of_body(body):
    return reserve.of_row({"body": body}, _day(0))


# ── of_row(순수) ──────────────────────────────────────────────────────

@pytest.mark.parametrize("body", ["", None, "장부 없는 글", f"{pan_ledger.BEGIN}\n판 없는 구획\n{pan_ledger.END}"])
def test_no_ledger_is_no_reservation(body):
    assert _of_body(body) is None


def test_all_remaining_pans_waiting_is_a_reservation():
    r = _of_body(_body("끝남 abc1234", "안 함 1.1", _wait(6)))
    assert r == reserve.Resv(at=_day(6), cond=COND, pan=3, n=3, left=1, past=False, why="")


@pytest.mark.parametrize("other", ["진행", "", "기다림 언젠가"])
def test_any_other_remaining_pan_means_no_reservation(other):
    assert _of_body(_body(_wait(6), other)) is None


def test_all_finished_is_no_reservation():
    assert _of_body(_body("끝남 abc1234", "안 함 1.1")) is None


def test_earliest_date_is_picked():
    r = _of_body(_body(_wait(9, "늦은 것"), _wait(2, "이른 것"), _wait(2, "같은 날 뒤 판")))
    assert (r.at, r.pan, r.cond, r.left) == (_day(2), 2, "이른 것", 3)


def test_date_before_today_is_past_and_today_is_not():
    r = _of_body(_body(_wait(-3)))
    assert r.past and r.why == reserve.WHY_MISSED
    assert not _of_body(_body(_wait(0))).past


@pytest.mark.parametrize("body", [None, "장부 없는 글", _body("끝남 abc1234"), _body("진행", ""), _body(_wait(2), "")],
                         ids=["none", "plain", "finished", "two-open", "one-waits"])
def test_a_row_date_is_a_reservation_when_the_ledger_is_not(body):
    got = reserve.of_row({"body": body, "resv_at": _day(6), "resv_cond": COND, "resv_woke": ""}, _day(0))
    assert got == reserve.Resv(at=_day(6), cond=COND, pan=0, n=0, left=0, past=False, why="")


def test_the_ledger_wins_over_the_row_date():
    row = {"state": "doing", "body": _body(_wait(6)), "resv_at": _day(-2), "resv_cond": "행", "resv_woke": "backstop"}
    r = reserve.of_row(row, _day(0))
    assert (r.at, r.pan, r.cond, r.past) == (_day(6), 1, COND, False)
    assert reserve.row_date(row) == _day(6)


@pytest.mark.parametrize("row", [{}, {"body": ""}, {"body": "", "resv_at": ""}, {"body": None, "resv_at": None}])
def test_a_row_without_the_columns_is_no_reservation(row):
    assert reserve.of_row(row, _day(0)) is None


# ── of(깨움 기록·이슈 상태) ─────────────────────────────────────────────

@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("delta, woke, past, why", [
    (6, "", False, ""), (0, "", False, ""), (-3, "", True, reserve.WHY_MISSED),
    (0, "backstop", True, reserve.WHY_BACKSTOP), (-1, "backstop", True, reserve.WHY_BACKSTOP),
    (-1, "blocked: 미발사 — 저장소가 잠겼다 — 사람이 띄운다", True, "저장소가 잠겼다"),
    (-1, "blocked", True, reserve.WHY_BLOCKED)])
def test_both_places_read_the_same(conn, place, delta, woke, past, why):
    r = _of(conn, _booked(conn, place, delta, woke=woke))
    assert (r.at, r.cond, r.past, r.why) == (_day(delta), COND, past, why)
    assert (r.pan, r.n, r.left) == ((1, 1, 1) if place == "ledger" else (0, 0, 0))


@pytest.mark.parametrize("place", PLACES)
def test_a_human_hold_and_a_closed_issue_have_no_reservation_in_either_place(conn, place):
    iid = _booked(conn, place, 6, state="hold")
    assert _of(conn, iid) is None
    assert reserve.of_row(tracker.get(conn, iid), _day(0)).at == _day(6)          # 멈춘 예약의 날짜는 남는다 — 보류를 풀면 되살아난다
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    assert _of(conn, iid) is None


def test_the_row_carries_the_date_until_the_whole_ledger_waits(conn):
    """할 판이 둘이면 판 하나만 기다림으로 두어도 예약이 아니라 행에 적는다. 둘 다 기다리면 장부가 예약이고 행은 빈다."""
    iid = _issue(conn, "끝남 abc1234", "", "", state="doing")
    assert tracker.resv_set(conn, iid, _day(6), COND)
    assert (_of(conn, iid).at, _of(conn, iid).pan) == (_day(6), 0)
    assert pan_ledger.apply(conn, iid, 2, _wait(3))[0] == 200
    assert (_of(conn, iid).at, _of(conn, iid).pan) == (_day(6), 0)
    assert pan_ledger.apply(conn, iid, 3, _wait(9))[0] == 200
    assert (_of(conn, iid).at, _of(conn, iid).pan) == (_day(3), 2) and tracker.get(conn, iid)["resv_at"] == ""


def _finish(conn, iid, k, how, sha="dddddddddd"):
    """판 k 를 끝낸다 — 세션이 적거나(`apply`) 그 판의 머지가 착지한다(`mark_landed`)."""
    rid = tracker.merge_req_create(conn, iid, f"i{iid}-{sha}", "초록", pan=k)
    tracker.merge_req_mark(conn, rid, "merged", sha)
    if how == "apply":
        assert pan_ledger.apply(conn, iid, k, f"끝남 {sha}")[0] == 200
    else:
        assert pan_ledger.mark_landed(conn, tracker.merge_req(conn, rid), sha)


@pytest.mark.parametrize("how", ["apply", "landed"])
def test_finishing_the_last_pan_ends_the_row_reservation(conn, how):
    """남은 판이 없으면 닫을 차례다 — 예약이 남으면 예약으로 서서 그날 할 일 없는 회차가 뜬다."""
    iid = _issue(conn, "끝남 abc1234", "진행", "", state="doing")
    assert tracker.resv_set(conn, iid, _day(6), COND)
    _finish(conn, iid, 2, how)
    assert _of(conn, iid).at == _day(6)                              # 할 판이 남았다
    _finish(conn, iid, 3, how, "eeeeeeeeee")
    assert _of(conn, iid) is None and _cols(conn, iid) == ("", "", "")
    assert chain_state.kind_of(conn, tracker.get(conn, iid), live=set())["kind"] == "close"
    assert [r["text"] for r in tracker.logs(conn, iid)].count(f"{pan_ledger.LOG_TAG} 판이 모두 끝나 {_day(6)[5:]} 예약을 걷었다") == 1


@pytest.mark.parametrize("how", ["apply", "landed"])
def test_a_reservation_made_after_the_last_pan_stays(conn, how):
    """다 끝난 장부 위에 사람이 새로 잡은 날짜 — 끝난 판의 고침 머지가 들어가도 남는다."""
    iid = _issue(conn, "끝남 abc1234", "끝남 bcd1234", state="doing")
    assert tracker.resv_set(conn, iid, _day(6), COND)
    _finish(conn, iid, 2, how)
    assert _cols(conn, iid) == (_day(6), COND, "")


@pytest.mark.parametrize("how", ["apply", "landed"])
def test_finishing_the_pan_that_kept_the_ledger_from_being_a_reservation(conn, how):
    iid = _issue(conn, _wait(3), "진행", state="doing")
    assert tracker.resv_set(conn, iid, _day(6), COND)
    _finish(conn, iid, 2, how)
    assert (_of(conn, iid).at, _of(conn, iid).pan) == (_day(3), 1) and _cols(conn, iid) == ("", "", "")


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
    assert r.at == _day(0) and not r.past


def test_failed_wake_line_is_not_a_wake(conn):
    iid = _issue(conn, _wait(0))
    tracker.add_log(conn, iid, f"{pan_ledger.WAKE_FAIL_TAG} 판 1 {_day(0)} — 세션 확인 실패, 띄우지 않음: x")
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
    """열린 이슈마다 부르므로 장부가 없거나 앞날 예약이면 DB 를 안 읽는다. 행의 예약은 깨운 기록도 행에 있다."""
    rows = [tracker.get(conn, i) for i in (_booked(conn, "ledger", 6), _booked(conn, "row", 6), _booked(conn, "row", -1),
                                           tracker.create(conn, "예약 없음", size="S"))]
    seen = []
    conn.set_trace_callback(seen.append)
    try:
        got = [reserve.of(conn, r, _day(0)) for r in rows]
    finally:
        conn.set_trace_callback(None)
    assert [g is not None for g in got] == [True, True, True, False] and seen == []


# ── 어느 판에 적나 ─────────────────────────────────────────────────────

@pytest.mark.parametrize("states, k", [
    (["끝남 abc1234", "진행"], 2), (["끝남 abc1234", ""], 2), (["기다림 언젠가"], 1), ([_wait(3), "진행"], 2),
    (["진행", ""], None), (["끝남 abc1234", "안 함 1.1"], None)])
def test_target_pan_is_the_one_that_makes_the_issue_reserved(states, k):
    body = _body(*states)
    p = reserve.target_pan(pan_ledger.parse_ledger(body), None)
    assert (p and p.k) == k
    if p:
        assert _of_body(pan_ledger.set_status(body, p.k, _wait(6))) is not None


def test_target_pan_of_a_reserved_issue_is_the_pan_the_screen_names(conn):
    """이른 판을 이미 깨웠으면 화면의 예약은 다음 판이다 — 바꾸는 판도 그 판이어야 한다."""
    iid = _issue(conn, _wait(-2, "깨운 판"), _wait(5, "다음 판"))
    pans = pan_ledger.parse_ledger(tracker.get(conn, iid)["body"])
    assert reserve.target_pan(pans, _of(conn, iid)).k == 1
    _woke(conn, iid, 1, -2)
    assert reserve.target_pan(pans, _of(conn, iid)).k == 2


def test_target_pan_with_a_row_reservation(conn):
    r = _of(conn, _booked(conn, "row", 6))
    assert reserve.target_pan(None, r) is None
    assert reserve.target_pan(pan_ledger.parse_ledger(_body("진행")), r).k == 1       # 할 판이 하나로 줄었다 — 다음에 바꾸면 장부로 간다
    assert reserve.target_pan(pan_ledger.parse_ledger(_body("진행", "")), r) is None


def test_blank_condition_is_a_ledger_condition():
    assert pan_ledger.parse_status(f"기다림 {_day(6)} — {reserve.COND_BLANK}")["cond"] == reserve.COND_BLANK


# ── 이슈 행의 칸 ───────────────────────────────────────────────────────

COLS = ("resv_at", "resv_cond", "resv_woke")


def _cols(conn, iid):
    return tuple(tracker.get(conn, iid)[c] for c in COLS)


def _touched(conn, iid):
    """`updated` 를 올렸나 — 물은 뒤 옛날로 되돌린다."""
    old = "2000-01-01T00:00:00"
    got = tracker.get(conn, iid)["updated"] != old
    conn.execute("UPDATE issue SET updated=? WHERE id=?", (old, iid))
    conn.commit()
    return got


def test_the_three_writers(conn):
    iid = tracker.create(conn, "t", size="S")
    assert _cols(conn, iid) == ("", "", "") and _touched(conn, iid)
    assert tracker.resv_set(conn, iid, _day(3), COND) and _cols(conn, iid) == (_day(3), COND, "") and _touched(conn, iid)
    assert tracker.resv_woke(conn, iid, _day(3), "backstop") and _cols(conn, iid)[2] == "backstop" and _touched(conn, iid)
    assert not tracker.resv_woke(conn, iid, _day(4), "blocked: x") and _cols(conn, iid)[2] == "backstop"    # 그새 날짜가 바뀌었다
    assert tracker.resv_set(conn, iid, _day(5), "") and _cols(conn, iid) == (_day(5), "", "") and _touched(conn, iid)
    assert tracker.resv_clear(conn, iid) == (_day(5), "") and _cols(conn, iid) == ("", "", "") and _touched(conn, iid)
    assert tracker.resv_clear(conn, iid) is None and not _touched(conn, iid)                # 없던 것은 안 건드린다
    assert not set(tracker._EDITABLE) & set(COLS)


@pytest.mark.parametrize("at", ["", "20261213", "2026-13-01", "내일", None])
def test_only_a_canonical_day_is_written(conn, at):
    iid = tracker.create(conn, "t", size="S")
    assert not tracker.resv_set(conn, iid, at, COND) and _cols(conn, iid) == ("", "", "")


def test_a_missing_issue_is_not_written(conn):
    assert not tracker.resv_set(conn, 999999, _day(3), COND) and tracker.resv_clear(conn, 999999) is None


def test_commit_false_leaves_the_transaction_to_the_caller(conn):
    iid = tracker.create(conn, "t", size="S")
    assert tracker.resv_set(conn, iid, _day(3), COND, commit=False)
    conn.rollback()
    assert _cols(conn, iid) == ("", "", "")
    tracker.resv_set(conn, iid, _day(3), COND)
    assert tracker.resv_clear(conn, iid, commit=False) == (_day(3), COND)
    conn.rollback()
    assert _cols(conn, iid) == (_day(3), COND, "")


@pytest.mark.parametrize("states, value, code, kept", [
    (("진행",), _wait(9), 200, False),
    ((_wait(9),), _wait(9), 200, False),        # 같은 값을 다시 걸어도 장부가 예약이면 비운다
    (("진행", ""), _wait(9), 200, True),        # 다른 판이 남아 장부는 예약이 아니다
    (("진행",), "없음", 200, True),
    (("진행",), _wait(-1), 409, True)], ids=["진행을 예약으로", "같은 예약", "다른 판이 남음", "없음", "지난 날"])      # 날짜가 이름에 들면 자정을 넘긴 판에서 워커마다 이름이 갈린다
def test_a_ledger_reservation_empties_the_row(conn, states, value, code, kept):
    iid = _issue(conn, *states)
    tracker.resv_set(conn, iid, _day(3), COND)
    assert pan_ledger.apply(conn, iid, 1, value)[0] == code
    assert _cols(conn, iid) == ((_day(3), COND, "") if kept else ("", "", ""))


def test_team_sync_neither_sends_nor_wipes_the_row(conn):
    """행에 적힌 예약은 이 PC 것이다 — 보낼 칸에 안 오르고, 서버 행을 받아도 그대로다."""
    assert not set(COLS) & {*teamschema.SHARED_ISSUE_FIELDS, *journal.ISSUE_COLS}
    team_fixture.joined(conn)
    team_fixture.team_issue(conn, 150, title="팀", assignee="alice", size="S")
    sent = conn.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0]
    assert tracker.resv_set(conn, 150, _day(3), COND) and tracker.resv_woke(conn, 150, _day(3), "backstop")
    assert conn.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0] == sent
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="alice", after=[], seen=None)
    with teamschema.applying(conn, "t"):
        teamapply.apply_issue_row(conn, dict(tracker.get(conn, 150), title="서버 제목", **dict.fromkeys(COLS, "")), ctx=ctx)
    assert tracker.get(conn, 150)["title"] == "서버 제목" and _cols(conn, 150) == (_day(3), COND, "backstop")


# ── 예약을 잡은 때(발사 실패 기록과 견준다) ───────────────────────────────

def test_made_after_reads_the_ledger_log_in_row_order(conn):
    iid = _issue(conn, "진행")
    before = tracker.add_log(conn, iid, "[발사 실패] 앞")
    assert pan_ledger.apply(conn, iid, 1, _wait(6))[0] == 200
    after = tracker.add_log(conn, iid, "[발사 실패] 뒤")
    stamp = f"{_day(0)}T07:00:00"
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=?", (stamp, iid))     # 같은 초 — 행 번호로 가른다
    conn.commit()
    assert reserve.made_after(conn, iid, stamp, before) and not reserve.made_after(conn, iid, stamp, after)
    assert reserve.made_after(conn, iid, f"{_day(0)}T06:00:00", after)             # 시각이 앞서면 행 번호는 안 본다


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
    assert reserve.word(_resv(6), _day(0)) == f"예약 {_day(6)[5:]}"
    assert reserve.word(_resv(0), _day(0)) == "예약 오늘 08:00"
    assert reserve.word(_resv(1), _day(0)) == "예약 내일 08:00"
    assert reserve.word(_resv(-3, past=True, why="x"), _day(0)) == f"지난 예약 {_day(-3)[5:]}"
    assert reserve.word(_resv(0, past=True, why="x"), _day(0)) == f"지난 예약 {_day(0)[5:]}"


def test_text_says_the_condition_is_checked_after_the_launch():
    assert reserve.text(_resv(6), _day(0)) == f"예약 {_day(6)[5:]} · 뜨면 먼저: {COND}"
    assert reserve.text(_resv(-3, past=True, why="까닭"), _day(0)) == f"지난 예약 {_day(-3)[5:]} · 까닭"


def test_an_empty_condition_leaves_no_dangling_separator():
    bare = _resv(6, cond="", pan=0, n=0, left=0)
    assert reserve.tail(bare) == "" and reserve.text(bare, _day(0)) == f"예약 {_day(6)[5:]}"
    assert reserve.text(bare._replace(past=True, why="까닭"), _day(0)) == f"지난 예약 {_day(6)[5:]} · 까닭"


def test_reserve_does_not_load_the_heavy_modules():
    out = subprocess.run([sys.executable, "-c", "import sys, reserve; print([m for m in "
                          "('issues', 'flow', 'batch', 'chain_state') if m in sys.modules])"],
                         capture_output=True, text=True, cwd=os.path.dirname(os.path.abspath(reserve.__file__)))
    assert out.stdout.strip() == "[]", out.stderr


# ── 때에 시각(이슈 #20485 3-2) ───────────────────────────────────────────────

def test_word_with_time():
    assert reserve.word(_resv(0, hm="18:30"), _day(0)) == "예약 오늘 18:30"
    assert reserve.word(_resv(1, hm="18:30"), _day(0)) == "예약 내일 18:30"
    assert reserve.word(_resv(6, hm="08:00"), _day(0)) == f"예약 {_day(6)[5:]}"
    assert reserve.word(_resv(6, hm="18:30"), _day(0)) == f"예약 {_day(6)[5:]} 18:30"
    assert reserve.word(_resv(-3, hm="18:30", past=True, why="x"), _day(0)) == f"지난 예약 {_day(-3)[5:]}"


def test_row_resv_reads_time(conn):
    iid = tracker.create(conn, "t", size="S")
    assert tracker.resv_set(conn, iid, f"{_day(3)}T18:30", COND)
    row = tracker.get(conn, iid)
    r = reserve.of_row(row, _day(0))
    assert (r.at, r.hm, r.pan) == (_day(3), "18:30", 0)
    assert reserve.stamp(r) == f"{_day(3)}T18:30"
    assert reserve.row_date(row) == _day(3) and reserve.state_word(row) == f"예약 {_day(3)[5:]}"
    p = reserve.row_pan(row)
    assert (p.k, p.date, p.hm, p.cond) == (0, _day(3), "18:30", COND)
    assert tracker.resv_set(conn, iid, _day(4), COND)                     # 옛 꼴 — 08:00
    r = reserve.of_row(tracker.get(conn, iid), _day(0))
    assert (r.at, r.hm) == (_day(4), "08:00")


def test_ledger_resv_reads_time_and_orders_by_time(conn):
    iid = _issue(conn, f"기다림 {_day(2)} 18:30 — 늦은", f"기다림 {_day(2)} 09:00 — 이른")
    r = _of(conn, iid)
    assert (r.at, r.hm, r.pan) == (_day(2), "09:00", 2)


@pytest.mark.parametrize("at", ["T18:30", "T24:00", "T8:00", "T18:30:00"])
def test_resv_set_takes_a_canonical_stamp(conn, at):
    iid = tracker.create(conn, "t", size="S")
    ok = at == "T18:30"
    assert tracker.resv_set(conn, iid, _day(3) + at, COND) is ok
    assert _cols(conn, iid)[0] == (_day(3) + at if ok else "")


def test_room_reads_only_a_room_booking(conn):
    """「계정 여유가 돌아오면」 예약(이슈 #20485 3-2) — 꼬리표와 마지막 맡김 사건의 `wake.room`."""
    import json
    iid = tracker.create(conn, "t", size="S")
    assert reserve.room(conn, tracker.get(conn, iid)) is None                      # 꼬리표 없음
    tracker.add_issue_tag(conn, iid, tracker.WAIT_ACCT_TAG)
    tracker.add_event(conn, tracker.ACCT_WAIT_EV, issue_id=iid,
                      detail=json.dumps({"by": "date", "wake": {"k": 0, "date": _day(1)}}))
    assert reserve.room(conn, tracker.get(conn, iid)) is None                      # 엔진이 맡긴 정한 때
    tracker.add_event(conn, tracker.ACCT_WAIT_EV, issue_id=iid,
                      detail=json.dumps({"by": "date", "wake": {"k": 2, "date": _day(1), "room": 1, "cond": COND}}))
    r = reserve.room(conn, tracker.get(conn, iid))
    assert (r.k, r.date, r.cond) == (2, _day(1), COND) and r.at
