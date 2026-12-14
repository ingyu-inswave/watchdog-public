"""팀 주기 작업의 차례 판정(이슈 #20223 판 3, `server/tjobs_sched.py`) — 요일·시각·간격 슬롯, 하루 경계, 같은 슬롯 두 번 안 됨,
유예 경계, 틀린 꼴."""
import datetime as dt

import pytest

from server import schema, tjobs_sched as ts

JOB = {"enabled": 1}


def at(s):
    return dt.datetime.fromisoformat(s)


def sched(**kw):
    return {"dow": "*", "at": "", "every_min": 0, "enabled": 1, "last_slot": None, **kw}


def test_tables_are_in_schema():
    for name in ("tjob", "tjob_sched", "tjob_run"):
        assert name in schema.TABLES and f"CREATE TABLE IF NOT EXISTS {name} (" in schema.SCHEMA


@pytest.mark.parametrize("raw, want", [("*", set(range(7))), ("", set(range(7))), (None, set(range(7))),
                                       ("0,4", {0, 4}), (" 1 , 2 ", {1, 2}), ("1,x,9", {1}), ("x", set())])
def test_parse_dow_drops_bad_pieces(raw, want):
    assert ts.parse_dow(raw) == want


@pytest.mark.parametrize("raw, want", [("03:00", 180), ("3:05", 185), ("23:59", 1439), ("00:00", 0)])
def test_parse_at(raw, want):
    assert ts.parse_at(raw) == want


@pytest.mark.parametrize("raw", ["", "24:00", "12:60", "12", "a:b", "12:5", None, "12:00:00"])
def test_parse_at_rejects(raw):
    with pytest.raises(ValueError):
        ts.parse_at(raw)


def test_fixed_slot_and_due():
    s = sched(at="09:00", dow="0,1,2,3,4")          # 2026-12-14 은 월요일
    assert ts.slot_of(s, at("2026-12-14T08:59:59")) == "2026-12-11 09:00"   # 아직 오늘 슬롯 전 — 지난 금요일
    assert ts.slot_of(s, at("2026-12-14T09:00:00")) == "2026-12-14 09:00"
    assert ts.due(JOB, s, at("2026-12-14T08:59:00")) is None
    assert ts.due(JOB, s, at("2026-12-14T09:00:00")) == "2026-12-14 09:00"
    # 같은 슬롯은 두 번 안 된다
    assert ts.due(JOB, {**s, "last_slot": "2026-12-14 09:00"}, at("2026-12-14T09:05:00")) is None
    # 주말은 안 돈다 — 2026-12-19 토요일
    assert ts.due(JOB, s, at("2026-12-19T09:01:00")) is None


def test_interval_slots():
    s = sched(every_min=10)
    assert ts.slot_of(s, at("2026-12-14T10:00:00")) == "2026-12-14 10:00"
    assert ts.slot_of(s, at("2026-12-14T10:09:59")) == "2026-12-14 10:00"
    assert ts.slot_of(s, at("2026-12-14T10:10:00")) == "2026-12-14 10:10"
    assert ts.due(JOB, {**s, "last_slot": "2026-12-14 10:00"}, at("2026-12-14T10:09:00")) is None
    assert ts.due(JOB, {**s, "last_slot": "2026-12-14 10:00"}, at("2026-12-14T10:10:00")) == "2026-12-14 10:10"
    # 나누어떨어지지 않는 간격은 그날 0시부터 센다 — 23:55 다음은 다음 날 00:00
    s7 = sched(every_min=7)
    assert ts.slot_of(s7, at("2026-12-14T23:59:00")) == "2026-12-14 23:55"
    assert ts.slot_of(s7, at("2026-12-15T00:03:00")) == "2026-12-15 00:00"


def test_day_boundary_looks_back():
    s = sched(at="23:55")
    assert ts.slot_of(s, at("2026-12-15T00:05:00")) == "2026-12-14 23:55"
    assert ts.due(JOB, s, at("2026-12-15T00:05:00")) == "2026-12-14 23:55"     # 10분 — 유예 안
    assert ts.missed(JOB, s, at("2026-12-15T00:11:00")) == "2026-12-14 23:55"  # 16분 — 놓침
    sm = sched(every_min=60, dow="0")                                       # 월요일만, 한 시간마다
    assert ts.slot_of(sm, at("2026-12-15T00:30:00")) == "2026-12-14 23:00"  # 화요일 0시 반 — 월요일 마지막 슬롯


def test_grace_boundary():
    s = sched(at="03:00")
    assert ts.due(JOB, s, at("2026-12-14T03:15:00")) == "2026-12-14 03:00"
    assert ts.missed(JOB, s, at("2026-12-14T03:15:00")) is None
    assert ts.due(JOB, s, at("2026-12-14T03:15:01")) is None
    assert ts.missed(JOB, s, at("2026-12-14T03:15:01")) == "2026-12-14 03:00"
    assert ts.missed(JOB, {**s, "last_slot": "2026-12-14 03:00"}, at("2026-12-14T05:00:00")) is None
    assert ts.missed(JOB, s, at("2026-12-14T03:20:00"), grace_min=30) is None


def test_disabled_never_due_or_missed():
    s = sched(at="03:00")
    for job, sc in (({"enabled": 0}, s), (JOB, {**s, "enabled": 0}), (JOB, {**s, "dow": "x"})):
        assert ts.due(job, sc, at("2026-12-14T03:01:00")) is None
        assert ts.missed(job, sc, at("2026-12-14T05:00:00")) is None


def test_overdue_slot_is_first_unclaimed_after_last_slot():
    """실행기가 안 온 차례 — 켜진 일정마다 `last_slot` 다음 첫 슬롯이 유예를 넘겼으면 그것, 일정들 가운데 가장 이른 것."""
    a, b = sched(at="03:00", last_slot="2026-12-13 03:00"), sched(at="09:00", last_slot="2026-12-13 09:00")
    assert ts.overdue_slot(JOB, [a, b], at("2026-12-14T03:15:00")) is None            # 유예 안
    assert ts.overdue_slot(JOB, [a, b], at("2026-12-14T03:16:00")) == "2026-12-14 03:00"
    assert ts.overdue_slot(JOB, [a, b], at("2026-12-14T09:20:00")) == "2026-12-14 03:00"   # 가장 이른 것 — 늦은 차례로 옮기지 않는다
    done = {**b, "last_slot": "2026-12-14 09:00"}
    assert ts.overdue_slot(JOB, [a, done], at("2026-12-14T09:20:00")) == "2026-12-14 03:00"
    assert ts.overdue_slot(JOB, [{**a, "last_slot": "2026-12-14 03:00"}, done], at("2026-12-14T09:20:00")) is None
    assert ts.overdue_slot({"enabled": 0}, [a, b], at("2026-12-14T09:20:00")) is None
    assert ts.overdue_slot(JOB, [{**a, "enabled": 0}], at("2026-12-14T09:20:00")) is None
    assert ts.overdue_slot(JOB, [], at("2026-12-14T09:20:00")) is None


def test_overdue_short_interval_is_first_missed_and_stable():
    """10분 간격(유예 15분 이하)도 연락 없는 차례가 선다 — 실행기가 5시간 죽어 있어도 첫 놓친 슬롯에 고정된다."""
    s = sched(every_min=10, last_slot="2026-12-14 02:50")
    assert ts.overdue_slot(JOB, [s], at("2026-12-14T03:15:00")) is None               # 03:00 슬롯은 아직 유예 안
    got = {ts.overdue_slot(JOB, [s], at("2026-12-14T03:16:00") + dt.timedelta(minutes=m)) for m in range(0, 300, 7)}
    assert got == {"2026-12-14 03:00"}


def test_overdue_half_hour_interval_does_not_flicker():
    """30분 간격 — 새 슬롯이 서도(유예 안이어도) 첫 놓친 슬롯이 그대로다(깜빡이며 슬롯마다 다시 알리지 않는다)."""
    s = sched(every_min=30, last_slot="2026-12-14 02:30")
    seen = [ts.overdue_slot(JOB, [s], at("2026-12-14T03:16:00") + dt.timedelta(minutes=m)) for m in range(0, 180)]
    assert set(seen) == {"2026-12-14 03:00"}


def test_overdue_daily_and_fallback_without_last_slot():
    s = sched(at="03:00", last_slot="2026-12-13 03:00")
    assert ts.overdue_slot(JOB, [s], at("2026-12-14T03:16:00")) == "2026-12-14 03:00"
    assert ts.overdue_slot(JOB, [s], at("2026-12-15T05:00:00")) == "2026-12-14 03:00"     # 다음 날에도 첫 놓친 날 그대로
    assert ts.overdue_slot(JOB, [sched(at="03:00")], at("2026-12-14T03:16:00")) == "2026-12-14 03:00"  # last_slot 없음 — 가장 늦은 슬롯
    assert ts.overdue_slot(JOB, [sched(at="03:00", dow="0,1,2,3,4", last_slot="2026-12-11 03:00")],
                           at("2026-12-14T03:16:00")) == "2026-12-14 03:00"            # 금요일 다음은 월요일(주말 건너뜀)


def test_next_slot_after():
    assert ts.next_slot_after(sched(every_min=10), "2026-12-14 02:50") == "2026-12-14 03:00"
    assert ts.next_slot_after(sched(every_min=25), "2026-12-14 23:45") == "2026-12-15 00:00"   # 그날 끝을 넘으면 다음 날 0시
    assert ts.next_slot_after(sched(at="03:00"), "2026-12-14 03:00") == "2026-12-15 03:00"
    assert ts.next_slot_after(sched(at="03:00"), "2026-12-14 02:59") == "2026-12-14 03:00"
    assert ts.next_slot_after(sched(at="03:00"), "엉터리") is None
    assert ts.next_slot_after(sched(at="03:00", dow="x"), "2026-12-14 02:59") is None


def test_start_slot_claims_latest_even_within_grace():
    """관리자가 바꾼 일정은 바꾼 뒤의 다음 차례부터 — 5분 전 슬롯도 선점한 것으로 둔다."""
    assert ts.start_slot(sched(at="03:00"), at("2026-12-14T03:05:00")) == "2026-12-14 03:00"
    assert ts.start_slot(sched(at="03:00"), at("2026-12-14T02:55:00")) == "2026-12-13 03:00"
    assert ts.start_slot(sched(at="03:00", dow="x"), at("2026-12-14T03:05:00")) is None


def test_settle_only_skips_slots_past_grace():
    """새 일정·다시 켬은 유예를 넘긴 지난 슬롯을 놓침으로 남기지 않게 미리 선점한 것으로 둔다 — 유예 안이면 그대로(곧 돈다)."""
    s = sched(at="03:00")
    assert ts.settle(s, at("2026-12-14T05:00:00")) == "2026-12-14 03:00"
    assert ts.settle(s, at("2026-12-14T03:05:00")) is None
    assert ts.settle({**s, "last_slot": "x"}, at("2026-12-14T03:05:00")) == "x"
    assert ts.settle(sched(at="03:00", dow="x"), at("2026-12-14T05:00:00")) is None


@pytest.mark.parametrize("raw, want", [
    ({"at": "3:00"}, {"dow": "*", "at": "03:00", "every_min": 0, "enabled": 1}),
    ({"dow": "4,0,0", "at": "18:30"}, {"dow": "0,4", "at": "18:30", "every_min": 0, "enabled": 1}),
    ({"every_min": 10}, {"dow": "*", "at": "", "every_min": 10, "enabled": 1}),
    ({"dow": "*", "every_min": 60, "enabled": 0}, {"dow": "*", "at": "", "every_min": 60, "enabled": 0}),
])
def test_clean_sched(raw, want):
    assert ts.clean_sched(raw) == want


@pytest.mark.parametrize("raw", [
    {}, {"at": "25:00"}, {"at": "03:00", "every_min": 10}, {"every_min": 0}, {"every_min": 1441},
    {"every_min": True}, {"every_min": "10"}, {"dow": "1,x", "at": "03:00"}, {"dow": "", "at": "03:00"},
    {"dow": 1, "at": "03:00"}, {"at": "03:00", "enabled": 2}, {"at": "03:00", "who": 1}, [], "03:00",
])
def test_clean_sched_rejects(raw):
    with pytest.raises(ValueError):
        ts.clean_sched(raw)
