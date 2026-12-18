"""이슈 #20485 3-2 — 정한 때(날짜·시각) 깨우기와 「계정 여유가 돌아오면」 재개(설계 `specs/2026-12-18-resv-time-design.md` 5.2 판정표).

진짜 `_auto_launch` 를 태우고 `run_claude` 만 대역이다(`tests/test_acct_brake.py` 꼴). 시계는 `tracker._now` 로 묶고 날짜는 오늘에서
센다(절대 날짜 금지). 계정 사용량은 스냅숏 파일(`acctroom.publish`)로 준다 — 없으면 「못 읽음」이다.

사용자 답(결정 2026-12-18) 넷을 행마다 잰다:
  2 — 정한 때 예약은 막이가 늘 켜져 있다: 그때 여유가 없으면 미뤘다가 돌아오면 띄운다.
  3 — 사용량을 못 읽으면 정한 때 예약은 띄우고, 「계정 여유가 돌아오면」 예약만 기다린다.
  4 — 「계정 여유가 돌아오면」은 시각이 없다 — 여유가 있으면 다음 차례에 뜬다.
"""
import datetime
import json

import pytest

import acctroom
import batch
import dispatch
import issues
import pan_ledger
import reserve
import sessguard
import tracker

COND = "현장에서 한 주 돈 뒤"


@pytest.fixture
def fired(monkeypatch):
    seen = []

    def _run(prompt, seq, *a, issue_id=None, **k):
        seen.append(issue_id)
        return f"lbl-{seq}", 0, f"backgrounded · {len(seen):08x} · x"
    monkeypatch.setattr(dispatch, "run_claude", _run)
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    return seen


@pytest.fixture
def clock(monkeypatch):
    """제품의 지금 — `clock("18:30")` 으로 오늘 그 시각으로 옮긴다(초 00)."""
    today = datetime.date.today().isoformat()
    now = [f"{today}T07:00:00"]
    monkeypatch.setattr(tracker, "_now", lambda: now[0])
    monkeypatch.setattr(tracker, "today_str", lambda: now[0][:10])

    def at(hm, day=0):
        d = (datetime.date.fromisoformat(today) + datetime.timedelta(days=day)).isoformat()
        now[0] = f"{d}T{hm}:00" if len(hm) == 5 else f"{d}T{hm}"
        return now[0]
    return at


def _day(delta):
    return (datetime.date.fromisoformat(tracker.today_str()) + datetime.timedelta(days=delta)).isoformat()


def _room(pct):
    acctroom.publish([{"name": "a1", "weekly_pct": pct, "resets_at": None, "active": True}])


def _issue(conn, state="doing", body=""):
    iid = tracker.create(conn, "트랙", size="M", body=body)
    if state != "open":
        tracker.update(conn, iid, state=state)
    return iid


def _ledger(status):
    return ("머리 글\n<!-- 이정표:시작 -->\n## 판 장부\n크기: L\n판수: 2\n\n"
            "### 판 1/2 — 앞 판\n크기: M\n상태: 끝남 abc1234\n\n"
            f"### 판 2/2 — 뒤 판\n크기: M\n상태: {status}\n<!-- 이정표:끝 -->\n")


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def _events(conn, iid):
    return [json.loads(r["detail"]) for r in conn.execute(
        "SELECT detail FROM session_event WHERE issue_id=? AND kind=? ORDER BY id", (iid, tracker.ACCT_WAIT_EV))]


def _room_book(conn, iid, k=0, date="", cond=""):
    """「계정 여유가 돌아오면」 예약의 저장 꼴(설계 4절) — 꼬리표와 맡김 사건(`wake.room`). 창·CLI 의 걸기는 `tests/test_resvact.py` 가 잰다."""
    tracker.add_issue_tag(conn, iid, tracker.WAIT_ACCT_TAG)
    tracker.add_event(conn, tracker.ACCT_WAIT_EV, issue_id=iid, detail=json.dumps(
        {"by": "date", "why": "계정 여유 예약", "wake": {"k": k, "date": date, "room": 1, "cond": cond}}, ensure_ascii=False))


def _tick(conn):
    """배치 tick 한 번의 두 몫 — 판 깨우기(때가 지난 것)와 계정 여유 재개. 같은 연결로 잰다."""
    batch._wake_pass(conn, tracker._now())
    return batch.resume_on_acct()


# ── 정한 때 ─────────────────────────────────────────────────────────────────

def test_a_timed_row_reservation_launches_at_its_minute_once(conn, fired, clock):
    iid = _issue(conn)
    at = f"{_day(0)}T18:30"
    assert tracker.resv_set(conn, iid, at, COND)
    clock("18:29:59")
    assert batch._wake_pass(conn, tracker._now()) == [] and fired == []
    clock("18:30")
    assert batch._wake_pass(conn, tracker._now()) == ["launched"] and fired == [iid]
    assert tracker.get(conn, iid)["resv_at"] == ""                         # 저장 글 그대로의 열쇠로 비웠다
    assert f"{batch.ROW_WAKE_TAG} {_day(0)[5:]} 18:30 — launched" in _logs(conn, iid)
    clock("18:40")
    assert batch._wake_pass(conn, tracker._now()) == [] and fired == [iid]       # 한 번만


def test_an_old_date_only_reservation_is_eight_oclock(conn, fired, clock):
    iid = _issue(conn)
    assert tracker.resv_set(conn, iid, _day(0), COND)                       # 옛 꼴 — 시각 없음
    clock("07:59")
    assert batch._wake_pass(conn, tracker._now()) == [] and fired == []
    clock("08:00")
    assert batch._wake_pass(conn, tracker._now()) == ["launched"] and fired == [iid]
    assert f"{batch.ROW_WAKE_TAG} {_day(0)[5:]} — launched" in _logs(conn, iid)


def test_a_timed_ledger_wait_wakes_once_with_its_time_key(conn, fired, clock):
    iid = _issue(conn, body=_ledger(f"기다림 {_day(0)} 18:30 — 재기"))
    clock("18:20")
    assert batch._wake_pass(conn, tracker._now()) == []
    clock("18:30")
    assert batch._wake_pass(conn, tracker._now()) == ["launched"]
    assert batch._wake_pass(conn, tracker._now()) == [] and fired == [iid]
    assert [t for t in _logs(conn, iid) if t.startswith(pan_ledger.WAKE_TAG)] == [
        f"{pan_ledger.WAKE_TAG} 판 2 {_day(0)} 18:30 — launched"]


def test_a_date_only_wait_is_not_taken_as_woken_by_a_timed_line(conn, fired, clock):
    """깨운 줄 열쇠 충돌 — 「판 2 <날짜> 18:30」 줄은 같은 날 08:00 기다림을 깨운 것이 아니다."""
    iid = _issue(conn, body=_ledger(f"기다림 {_day(0)} — 재기"))
    tracker.add_log(conn, iid, f"{pan_ledger.WAKE_TAG} 판 2 {_day(0)} 18:30 — launched")
    assert not pan_ledger.pan_woken(conn, iid, 2, _day(0))
    clock("08:00")
    assert batch._wake_pass(conn, tracker._now()) == ["launched"] and fired == [iid]


# ── 정한 때의 막이(사용자 답 2·3) ────────────────────────────────────────────

def test_full_room_at_the_time_parks_with_the_stored_key(conn, fired, clock):
    """답 2 — 그때 여유가 없으면 미룬다. 맡김 사건의 `wake.date` 는 저장된 글 그대로다."""
    _room(97)
    tracker.setting_set(conn, "launch.acct_floor", "95")
    iid = _issue(conn)
    at = f"{_day(0)}T18:30"
    assert tracker.resv_set(conn, iid, at, COND)
    clock("18:30")
    batch._wake_pass(conn, tracker._now())
    assert fired == [] and tracker.WAIT_ACCT_TAG in _tags(conn, iid)
    ev = _events(conn, iid)[-1]
    assert ev["by"] == "date" and ev["wake"] == {"k": 0, "date": at} and not ev["wake"].get("room")
    assert reserve.room(conn, tracker.get(conn, iid)) is None             # 엔진이 맡긴 것은 계정 여유 예약이 아니다
    clock("18:40")
    assert batch._wake_pass(conn, tracker._now()) == []                    # 맡긴 동안 깨우기는 건너뛴다
    _room(4)                                                               # 여유가 돌아왔다
    assert batch.resume_on_acct()[0] == 1 and fired == [iid]
    assert tracker.get(conn, iid)["resv_at"] == ""                         # 저장 글 열쇠로 비웠다
    assert batch._wake_pass(conn, tracker._now()) == [] and fired == [iid]


def test_unknown_usage_at_the_time_launches(conn, fired, clock):
    """답 3 — 사용량을 못 읽으면(스냅숏 없음) 정한 때 예약은 띄운다."""
    iid = _issue(conn)
    assert tracker.resv_set(conn, iid, f"{_day(0)}T18:30", COND)
    clock("18:30")
    assert batch._wake_pass(conn, tracker._now()) == ["launched"] and fired == [iid]


def test_a_parked_timed_reservation_launches_when_usage_goes_unknown(conn, fired, clock, tmp_path):
    """답 3 — 엔진이 맡긴 정한 때는 사용량을 못 읽게 돼도 띄운다(지금 규칙)."""
    import config
    import os
    _room(97)
    tracker.setting_set(conn, "launch.acct_floor", "95")
    iid = _issue(conn)
    assert tracker.resv_set(conn, iid, f"{_day(0)}T18:30", COND)
    clock("18:30")
    batch._wake_pass(conn, tracker._now())
    assert fired == [] and tracker.WAIT_ACCT_TAG in _tags(conn, iid)
    os.remove(config.ACCT_ROOM_PATH)                                       # 스냅숏이 사라졌다 — 못 읽음
    assert batch.resume_on_acct()[0] == 1 and fired == [iid] and tracker.get(conn, iid)["resv_at"] == ""


# ── 「계정 여유가 돌아오면」(사용자 답 3·4) ─────────────────────────────────────

def test_room_booking_launches_on_the_next_tick_when_there_is_room(conn, fired, clock):
    """답 4 — 시각이 없다. 여유가 있으면 다음 차례에 뜬다."""
    _room(4)
    iid = _issue(conn)
    _room_book(conn, iid, cond=COND)
    assert _tick(conn)[0] == 1 and fired == [iid]
    assert tracker.WAIT_ACCT_TAG not in _tags(conn, iid)
    assert f"{batch.ROW_WAKE_TAG} 계정 여유 — launched" in _logs(conn, iid)
    assert _tick(conn)[0] == 0 and fired == [iid]                          # 한 번만


def test_room_booking_waits_while_usage_is_unknown(conn, fired, clock):
    """답 3 — 사용량을 못 읽으면 「계정 여유가 돌아오면」만 기다린다(표식 그대로)."""
    iid = _issue(conn)
    _room_book(conn, iid)
    assert _tick(conn) == (0, "") and fired == []
    assert tracker.WAIT_ACCT_TAG in _tags(conn, iid) and reserve.room(conn, tracker.get(conn, iid)) is not None
    _room(4)                                                               # 읽히고 여유가 있다
    assert _tick(conn)[0] == 1 and fired == [iid]


def test_room_booking_waits_while_full(conn, fired, clock):
    _room(97)
    tracker.setting_set(conn, "launch.acct_floor", "95")
    iid = _issue(conn)
    _room_book(conn, iid)
    assert _tick(conn) == (0, "") and fired == [] and tracker.WAIT_ACCT_TAG in _tags(conn, iid)


def test_room_booking_launches_when_the_floor_is_off(conn, fired, clock):
    _room(100)
    tracker.setting_set(conn, "launch.acct_floor", "0")
    iid = _issue(conn)
    _room_book(conn, iid)
    assert _tick(conn)[0] == 1 and fired == [iid]


def test_room_booking_on_a_ledger_pan_marks_that_pan_woken(conn, fired, clock):
    """장부 이슈의 계정 여유 예약 — 그 판을 깨운 줄이 남아, 뒤에 그 판의 날짜가 와도 다시 안 깨운다."""
    _room(4)
    iid = _issue(conn, body=_ledger(f"기다림 {_day(2)} — 재기"))
    _room_book(conn, iid, k=2, date=_day(2), cond="재기")
    assert _tick(conn)[0] == 1 and fired == [iid]
    assert f"{pan_ledger.WAKE_TAG} 판 2 {_day(2)} — launched" in _logs(conn, iid)
    clock("08:00", day=2)
    assert batch._wake_pass(conn, tracker._now()) == [] and fired == [iid]


def test_a_room_booking_blocked_by_the_gate_keeps_its_place(conn, fired, clock):
    """문(사람이 띄울 판 등)에 막히면 표식을 되달고 몫을 돌려준다 — 막은 것이 풀리면 다음 차례에 뜬다."""
    _room(4)
    iid = _issue(conn)
    _room_book(conn, iid)
    tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
    assert _tick(conn)[0] == 0 and fired == [] and tracker.WAIT_ACCT_TAG in _tags(conn, iid)
    tracker.claim_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
    assert _tick(conn)[0] == 1 and fired == [iid]


# ── 잡 「판 깨우기」의 세 조건(배치 예외) ────────────────────────────────────

def _seed_job(conn):
    batch.ensure_catalog_jobs(conn, tracker._now())
    return tracker.batch_job_by_key(conn, "pan-wake")


def _runs(conn, jid):
    return [r["detail"] for r in conn.execute("SELECT detail FROM batch_run WHERE job_id=? ORDER BY id", (jid,))]


def test_wake_tick_follows_the_job_switch(conn, fired, clock):
    job = _seed_job(conn)
    iid = _issue(conn)
    assert tracker.resv_set(conn, iid, f"{_day(0)}T18:30", COND)
    clock("18:30")
    tracker.batch_set_enabled(conn, job["id"], False)
    assert batch.catalog_off(conn, "pan-wake")
    assert batch.wake_tick(tracker._now()) == (0, "") and fired == [] and _runs(conn, job["id"]) == []


def test_wake_tick_leaves_one_run_line_only_when_it_woke(conn, fired, clock):
    job = _seed_job(conn)
    iid = _issue(conn)
    assert tracker.resv_set(conn, iid, f"{_day(0)}T18:30", COND)
    clock("18:20")
    assert batch.wake_tick(tracker._now()) == (0, "")                      # 빈 tick — 줄 없음
    clock("18:30")
    n, summary = batch.wake_tick(tracker._now())
    assert n == 1 and fired == [iid] and summary.startswith("판 깨움 1건")
    assert _runs(conn, job["id"]) == [f"[10분 차례] {summary}"]
    clock("18:40")
    assert batch.wake_tick(tracker._now()) == (0, "") and len(_runs(conn, job["id"])) == 1


def test_room_booking_follows_the_pan_wake_job_switch(conn, fired, clock):
    """사람·세션이 건 계정 여유 예약은 「판 깨우기」 잡이 꺼지면 안 뜬다(표식 그대로), 켜면 뜨고 그 잡에 batch_run 한 줄이 남는다."""
    _room(4)
    job = _seed_job(conn)
    iid = _issue(conn)
    _room_book(conn, iid, cond=COND)
    tracker.batch_set_enabled(conn, job["id"], False)
    assert batch.resume_on_acct() == (0, "") and fired == []              # 꺼짐 — 안 뜨고 예약은 그대로
    assert tracker.WAIT_ACCT_TAG in _tags(conn, iid) and reserve.room(conn, tracker.get(conn, iid)) is not None
    assert _runs(conn, job["id"]) == []
    tracker.batch_set_enabled(conn, job["id"], True)                      # 켬 — 뜨고 줄이 남는다
    assert batch.resume_on_acct()[0] == 1 and fired == [iid]
    assert tracker.WAIT_ACCT_TAG not in _tags(conn, iid)
    assert _runs(conn, job["id"]) == [f"[계정 여유] #{iid} launched"]


def test_engine_resume_without_wake_room_ignores_the_pan_wake_job(conn, fired, clock):
    """엔진이 맡긴 재개(`wake.room` 없음)는 잡 켬·끔과 무관하다 — 지금 그대로 뜨고 그 잡에 줄을 안 남긴다."""
    _room(4)
    job = _seed_job(conn)
    tracker.batch_set_enabled(conn, job["id"], False)
    iid = _issue(conn)
    tracker.add_issue_tag(conn, iid, tracker.WAIT_ACCT_TAG)
    tracker.add_event(conn, tracker.ACCT_WAIT_EV, issue_id=iid, detail=json.dumps(
        {"by": "event", "why": "계정 여유 재개", "wake": {"k": 0, "date": ""}}, ensure_ascii=False))
    assert batch.resume_on_acct()[0] == 1 and fired == [iid]
    assert _runs(conn, job["id"]) == []


def test_wake_tick_ignores_a_date_only_now(conn, fired, clock):
    """tick 인자가 날짜만이면 그날 안 모두를 깨우게 되므로 지금 시각으로 갈음한다."""
    _seed_job(conn)
    iid = _issue(conn)
    assert tracker.resv_set(conn, iid, f"{_day(0)}T18:30", COND)
    clock("09:00")
    assert batch.wake_tick(_day(0)) == (0, "") and fired == []


def test_the_scheduled_run_is_the_same_function_and_respects_the_time(conn, fired, clock):
    """잡 스케줄 실행(공장값 08:00)도 같은 함수 — 18:30 예약을 08:00 에 깨우지 않는다."""
    assert batch.RUNNERS["pan_wake"] is batch.wake_waiting_pans
    iid = _issue(conn)
    assert tracker.resv_set(conn, iid, f"{_day(0)}T18:30", COND)
    clock("08:00")
    (ok, detail), state, _res = batch.run_plugin_job({"job": "pan-wake"})
    assert ok and state == "done" and detail.startswith("판 깨움 0건") and fired == []
    clock("18:30")
    (ok, detail), state, _res = batch.run_plugin_job({"job": "pan-wake"})
    assert detail.startswith("판 깨움 1건") and fired == [iid]
