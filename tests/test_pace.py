"""계정 사용 속도(이슈 #20511 판 1) — 표본 읽기, 넓혀 가는 창, 초기화, 토큰 속도. 시각은 모두 NOW 에서 끌어낸다."""
import collections
import datetime
import json

import pytest

import acctroom
import batch
import config
import defaults
import pace
import tracker

NOW = 1_800_000_000
H = 3600


def iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).isoformat()


def sample(name, at, weekly, *, resets_at=None, session=None, session_resets_at=None, active=False, error=False, no_auto=False):
    return {"at": int(at), "name": name, "weekly_pct": weekly, "resets_at": resets_at, "session_pct": session,
            "session_resets_at": session_resets_at, "active": active, "error": error, "no_auto": no_auto}


def write_log(rows):
    with open(config.ACCT_ROOM_LOG_PATH, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)


STEADY = [(NOW - 6 * H + i * 900, 10 + i // 4) for i in range(25)]     # 15분마다, 시간당 1%p


@pytest.mark.parametrize("pts, rate, since, after", [
    (STEADY, 1.0, NOW - 3 * H, False),                                          # 3시간 앞이 처음으로 3%p
    ([(NOW - 5 * H, 10), (NOW - 4 * H, 12), (NOW - 3 * H, 20), (NOW - H, 30), (NOW, 40)], 20 / 3, NOW - 3 * H, False),
    ([(NOW - 12 * H, 10), (NOW - 6 * H, 11), (NOW, 12)], 2 / 12, NOW - 12 * H, False),   # 12시간에 3%p 안 됨 → 12시간 기울기
    ([(NOW - 20 * H, 0), (NOW - 13 * H, 50), (NOW - 6 * H, 60), (NOW, 61)], 1 / 6, NOW - 6 * H, False),  # 12시간 밖은 안 본다
    ([(NOW - 4 * H, 23), (NOW, 23)], 0.0, NOW - 4 * H, False),                  # 그대로면 0
])
def test_slope_widens_from_three_to_twelve_hours(pts, rate, since, after):
    got = pace.slope(pts)
    assert got.rate == pytest.approx(rate) and got.since == since and got.until == NOW and got.after_reset is after


def test_slope_uses_only_samples_after_a_reset():
    got = pace.slope([(NOW - 6 * H, 98), (NOW - 4 * H, 100), (NOW - 2 * H, 1), (NOW, 5)])
    assert (got.rate, got.since, got.rise, got.after_reset) == (2.0, NOW - 2 * H, 4, True)


@pytest.mark.parametrize("pts", [[], [(NOW, 10)], [(NOW - 50 * 60, 10), (NOW, 12)], [(NOW - 3 * H, 90), (NOW - 30 * 60, 1), (NOW, 2)]])
def test_slope_cannot_measure_below_two_samples_or_one_hour(pts):
    assert pace.slope(pts) is None


def test_ready_at_is_first_sample_after_reset_plus_an_hour():
    assert pace.ready_at([(NOW - 6 * H, 98), (NOW - 30 * 60, 1), (NOW, 1)]) == NOW + 30 * 60
    assert pace.ready_at([]) is None


def test_read_log_skips_junk_future_and_old():
    write_log([sample("a", NOW - 13 * H, 1), sample("a", NOW - H, 30), sample("a", NOW + 60, 99)])
    with open(config.ACCT_ROOM_LOG_PATH, "a", encoding="utf-8") as f:
        f.write('not json\n{"at": true, "name": "a", "weekly_pct": 5}\n' + json.dumps(sample("b", NOW - 2 * H, 7)) + "\n")
    got = pace.read_log(NOW)
    assert [(s.name, s.at, s.weekly) for s in got] == [("b", NOW - 2 * H, 7), ("a", NOW - H, 30)]


def test_read_log_survives_a_line_with_broken_utf8():
    write_log([sample("a", NOW - H, 30)])
    with open(config.ACCT_ROOM_LOG_PATH, "ab") as f:                         # 쓰다 끊긴 한글 한 글자(바이트 둘만)
        f.write(b'{"at": 1, "name": "\xea\xb0"\n' + json.dumps(sample("b", NOW - 2 * H, 7)).encode() + b"\n")
    got = pace.read_log(NOW)
    assert [(s.name, s.at, s.weekly) for s in got] == [("b", NOW - 2 * H, 7), ("a", NOW - H, 30)]


def test_read_log_without_file_is_empty():
    assert pace.read_log(NOW) == []


def test_speeds_per_account():
    write_log([sample("a", NOW - 3 * H, 10), sample("a", NOW, 16), sample("b", NOW - 2 * H, 5), sample("b", NOW, 5),
               sample("c", NOW, 50)])
    got = pace.speeds(pace.read_log(NOW))
    assert set(got) == {"a", "b"} and got["a"].rate == 2.0 and got["b"].rate == 0.0


Cell = collections.namedtuple("Cell", "tok usd")


def test_token_speed_averages_three_hours_and_marks_unknown_price():
    first = datetime.datetime(2026, 1, 1, 14)                                    # 칸 시각 — 날짜는 셈에 안 든다
    got = pace.token_speed([Cell((0, 0, 3_000_000), 60.0), Cell((300, 0, 0), None)], first, first + datetime.timedelta(hours=3))
    assert got.tok == pytest.approx(1_000_100) and got.usd == pytest.approx(20.0) and got.at_least is True
    assert pace.token_speed([], first, first + datetime.timedelta(hours=3)) is None
    only_unknown = pace.token_speed([Cell((0, 0, 30), None)], first, first + datetime.timedelta(hours=3))
    assert only_unknown.usd is None and only_unknown.at_least is True


def test_epoch_reads_z_and_offset_and_rejects_junk():
    assert pace._epoch("2027-01-15T08:00:00Z") == pace._epoch("2027-01-15T17:00:00+09:00") == 1_800_000_000
    assert pace._epoch("1970-01-02T00:00:00Z") == 86400
    assert pace._epoch("1970-01-02T09:00:00+09:00") == 86400
    assert pace._epoch("bad") is None and pace._epoch(None) is None and pace._epoch("") is None


def room(rows, switch_pct=98):
    return {"rows": [acctroom._clean_row(r) for r in rows], "switch_pct": switch_pct, "next": "", "switched_at": 0}


def row(name, pct, reset_in_h, *, active=False, session=None, session_reset_in_h=None, error=False, no_auto=False):
    return {"name": name, "weekly_pct": pct, "resets_at": None if reset_in_h is None else iso(NOW + reset_in_h * H),
            "active": active, "session_pct": session,
            "session_resets_at": None if session_reset_in_h is None else iso(NOW + session_reset_in_h * H),
            "error": error, "no_auto": no_auto, "at": NOW - 60}


LIVE = [row("edge01", 38, 150, active=True), row("edge02", 100, 2), row("edge03", 100, 70), row("edge04", 100, 3),
        row("fin03", 23, 130, no_auto=True), row("whbaek76", None, None, error=True, no_auto=True)]
EDGE01 = [sample("edge01", NOW - 9 * H, 2), sample("edge01", NOW - 6 * H, 14), sample("edge01", NOW - 3 * H, 26), sample("edge01", NOW, 38)]


def judge(rows, logs=(), *, switch_pct=98, ts=NOW - 60):
    write_log(list(logs))
    return pace.judge(room(rows, switch_pct), pace.read_log(NOW), NOW, ts=ts)


def test_pool_is_auto_switch_accounts_and_room_when_the_earliest_reset_comes_first():
    v = judge(LIVE, EDGE01)
    assert (v.state, v.pool, v.spent, v.active) == ("room", ("edge01", "edge02", "edge03", "edge04"), ("edge02", "edge03", "edge04"), "edge01")
    assert (v.left, v.rate, v.deadline, v.deadline_name) == (62, 4.0, NOW + 2 * H, "edge02")
    assert v.fair == pytest.approx(31.0) and v.ratio == pytest.approx(4 / 31) and v.eta == NOW + int(62 / 4 * H)
    assert v.rates == (("edge01", 4.0),) and v.at == NOW - 60


def test_switch_off_looks_at_the_active_account_only():
    v = judge(LIVE, EDGE01, switch_pct=0)
    assert v.pool == ("edge01",) and v.left == 62 and v.deadline == NOW + 150 * H
    assert v.state == "soon" and v.ratio > 1.0      # 시간당 4%p 로 62%p 는 15시간 반 — 150시간 뒤 초기화 전에 다 찬다


def test_soon_when_the_speed_reaches_the_fair_speed():
    v = judge([row("edge03", 95, 70, active=True)], [sample("edge03", NOW - 3 * H, 85), sample("edge03", NOW, 95)], switch_pct=0)
    assert v.state == "soon" and v.ratio >= 1.0 and v.eta == NOW + int(5 / (10 / 3) * H)


def test_full_when_every_pool_account_is_spent():
    v = judge([row("a", 100, 5, active=True), row("b", 100, 2), row("c", 10, 9, no_auto=True)])
    assert (v.state, v.deadline, v.deadline_name) == ("full", NOW + 2 * H, "b")


def test_full_still_carries_the_known_fields():
    v = judge([row("a", 100, 5, active=True, session=40, session_reset_in_h=2), row("b", 100, 2)],
              [sample("a", NOW - 3 * H, 100), sample("a", NOW, 100), sample("a", NOW - 2 * H, 100, session=30), sample("a", NOW, 100, session=40)])
    assert v.state == "full" and v.left == 0 and v.session.pct == 40 and v.session.rate == 5.0
    assert v.active == "a" and v.active_pct == 100 and v.active_speed is not None and v.active_speed.rate == 0.0


def test_unknown_active_weekly_pct_is_measuring():
    v = judge([row("a", None, None, active=True), row("b", 20, 60)])
    assert (v.state, v.active, v.active_pct, v.pool, v.left) == ("measuring", "a", None, ("a", "b"), None)


def test_session_is_kept_when_the_active_weekly_pct_is_unknown():
    """판 1 리뷰 Minor ② — 주간 % 를 모르는 활성 계정도 5시간 창 값이 있으면 판정이 싣는다(띠 사실 줄이 「모름」이 아니다)."""
    v = judge([row("a", None, None, active=True, session=40, session_reset_in_h=2)],
              [sample("a", NOW - 2 * H, None, session=30), sample("a", NOW, None, session=40)], switch_pct=0)
    assert v.state == "measuring" and v.active_pct is None
    # 창 시작 NOW-3h, 점 (NOW-2h,30)·(NOW,40) — 3시간 떨어진 점이 없어 가장 먼 점: 10%p / 2시간 = 5.0, 남은 60 / 5.0 = 12시간
    assert v.session == pace.Session(pct=40, rate=5.0, resets=NOW + 2 * H, eta=NOW + int(60 / 5.0 * H))


def test_reset_passed_row_counts_as_empty_not_spent():
    v = judge([row("a", 38, 150, active=True), row("b", 100, -1)], [sample("a", NOW - 3 * H, 26), sample("a", NOW, 38)])
    assert v.spent == () and v.left == 62 + 100 and v.deadline == NOW + 150 * H     # 지난 초기화는 기한 후보가 아니다


def test_measuring_until_the_active_account_has_an_hour_of_samples():
    v = judge(LIVE, [sample("edge01", NOW - 10 * 60, 38), sample("edge01", NOW, 38)])
    assert (v.state, v.ready, v.active_pct) == ("measuring", NOW + 50 * 60, 38)
    assert judge(LIVE).ready is None


def test_measuring_without_any_future_reset():
    assert judge([row("a", 38, None, active=True)], [sample("a", NOW - 3 * H, 26), sample("a", NOW, 38)], switch_pct=0).state == "measuring"


def test_session_window_first_when_hot_and_filling_before_its_end():
    hot = [row("a", 40, 100, active=True, session=92, session_reset_in_h=1)]
    logs = [sample("a", NOW - 3 * H, 40), sample("a", NOW, 40)]                    # 주간은 그대로(시간당 0) — 주간 판정이 끼지 않게
    v = judge(hot, logs + [sample("a", NOW - 2 * H, 40, session=70), sample("a", NOW, 40, session=92)], switch_pct=0)
    assert v.state == "soon_session" and v.session.pct == 92 and v.session.rate == 11.0 and v.session.eta < NOW + H
    calm = judge(hot, logs + [sample("a", NOW - 2 * H, 40, session=90), sample("a", NOW, 40, session=92)], switch_pct=0)
    assert calm.state == "room" and calm.session.rate == 1.0


def test_session_samples_before_the_window_start_are_ignored():
    v = judge([row("a", 40, 100, active=True, session=20, session_reset_in_h=3)],
              [sample("a", NOW - 3 * H, 40, session=5), sample("a", NOW - 90 * 60, 40, session=10), sample("a", NOW, 40, session=20)], switch_pct=0)
    assert v.session.rate == pytest.approx(10 / 1.5)        # 창 시작(NOW-2h) 앞 표본을 넣으면 3시간 창 15/3 = 5.0 이 된다


def test_no_active_row_takes_the_least_used_account_like_acctroom():
    v = judge([row("a", 70, 50), row("b", 20, 60)], [sample("b", NOW - 3 * H, 14), sample("b", NOW, 20)], switch_pct=0)
    assert v.active == "b" and v.pool == ("b",)


def test_stale_and_none():
    assert pace.judge(None, [], NOW, ts=NOW - 50 * 60) == pace.Verdict("stale", at=NOW - 50 * 60, stale_min=50)
    assert pace.judge(None, [], NOW, ts=None).state == "none"
    assert pace.judge({"rows": [], "switch_pct": 0, "next": "", "switched_at": 0}, [], NOW, ts=NOW).state == "none"


def test_verdict_reads_the_snapshot_and_the_log():
    acctroom.publish([row("a", 38, 150, active=True)], now=NOW - 60, switch_pct=0)
    write_log([sample("a", NOW - 3 * H, 26), sample("a", NOW, 38)])
    v = pace.verdict(now=NOW)
    assert v.state == "soon" and v.rate == 4.0 and v.at == NOW - 60


def test_limit_line_carries_the_verdict_the_level_and_the_pick(conn):
    acctroom.publish([row("a", 38, 12, active=True)], now=NOW - 60, switch_pct=0)
    write_log([sample("a", NOW - 3 * H, 26), sample("a", NOW, 38)])        # 12%p/3시간 = 4.0, 남은 62 / 12시간 = 5.2 → room
    got = pace.limit_line(now=NOW)
    line = got.split('class="card pace-ln"', 1)[1].split("</a>", 1)[0]
    assert 'href="/usage#pace"' in line and "a는 다 차기 전에 풀린다" in line and "처리량 자동 · 보통" in line and "지금 시간당 4.0%" in line
    assert got.count('class="card pace-ln"') == 1 and 'id="pace-pick"' in got and 'data-pact="pace"' in got
    assert '<input type="hidden" name="back" value="/infra/claude">' in got
    tracker.setting_set(conn, "launch.pace", "stop")
    line = pace.limit_line(now=NOW).split('class="card pace-ln"', 1)[1].split("</a>", 1)[0]
    assert "push_pin" in line and "처리량 멈춤(손)" in line and "pace-warn" in line                  # 판단 32


def test_limit_line_is_empty_without_a_snapshot_and_has_no_speed_while_measuring():
    assert pace.limit_line(now=NOW) == ""
    acctroom.publish([row("a", 38, 150, active=True)], now=NOW - 60, switch_pct=0)
    got = pace.limit_line(now=NOW)
    assert "속도를 재는 중" in got and "지금 시간당" not in got


def test_limit_line_signature_is_the_plugin_contract():
    import inspect
    assert list(inspect.signature(pace.limit_line).parameters) == ["now"]


# ── 처리량 단계(판 2) ──────────────────────────────────────────────
ROOMY = pace.Verdict("room", ratio=0.1, left=62)            # 넉넉 — 써도 되는 속도의 10%, 남은 62
TIGHT = pace.Verdict("soon", ratio=1.4, left=10)            # 초기화 전에 다 찬다
CALM = pace.Verdict("room", ratio=0.8, left=62)             # 그 사이


def _fix(monkeypatch, v):
    """자동 판정이 읽는 판정을 고정한다 — 스냅숏·표본 대신."""
    monkeypatch.setattr(pace, "verdict", lambda now=None: v)


def test_scale_by_level():
    got = {lv: (pace.scale(lv, 3), pace.scale(lv, 2)) for lv in pace.LEVELS}
    assert got == {"stop": (0, 0), "low": (2, 1), "mid": (3, 2), "high": (6, 4)}            # 설계 3.1 표 — 낮음 (b+1)//2, 높음 max(b, min(2b, 6))
    assert [pace.scale(lv, 0) for lv in pace.LEVELS] == [0, 0, 0, 0]                          # 끈 대기열은 어느 단계에서도 0
    assert (pace.scale("high", 7), pace.scale("high", 6), pace.scale("low", 1)) == (7, 6, 1)    # 기준 7 이상이면 높음은 기준 그대로


def test_scale_takes_the_picked_number_but_keeps_the_order():
    """사람이 정한 수(이슈 #20610) — 높음은 6보다 커도 되고, 낮음 ≤ 보통 ≤ 높음은 셈이 지킨다. 보통·멈춤·끈 대기열은 안 탄다."""
    p = {"low": 1, "high": 9}
    assert [pace.scale(lv, 3, p) for lv in pace.LEVELS] == [0, 1, 3, 9]
    assert pace.scale("low", 3, {"low": 8}) == 3 and pace.scale("high", 5, {"high": 2}) == 5       # 어긋난 값은 보통 값
    assert [pace.scale(lv, 0, p) for lv in pace.LEVELS] == [0, 0, 0, 0]
    assert pace.scale("low", 3, {"high": 9}) == 2 and pace.scale("high", 3, {"low": 1}) == 6       # 안 정한 쪽은 오늘 셈


def test_picked_numbers_reach_the_cap_and_the_screen(conn):
    """실제 상한(`cap`)과 화면 값(`current().caps`)이 모든 단계에서 같고, 자동이 고른 높음도 같은 수를 쓴다. 두 갈래는 따로다."""
    for k, v in (("launch.queue_high", "9"), ("launch.spawn_high", "7"), ("launch.queue_low", "1")):
        tracker.setting_set(conn, k, v)
    for lv in pace.LEVELS:
        tracker.setting_set(conn, "launch.pace", lv)
        cur = pace.current(conn, NOW)
        assert cur.caps(lv) == (cur.queue, cur.spawn) == (pace.cap(conn, "queue"), pace.cap(conn, "spawn"))
    assert (cur.queue, cur.spawn) == (9, 7) and cur.caps("low") == (1, 1) and cur.caps("mid") == (3, 2)
    assert (pace.cap(conn, "queue", human=True), pace.cap(conn, "queue", human=True, lv="low")) == (9, 3)   # 사람 손은 기준 밑으로 안 내려간다
    tracker.setting_set(conn, "launch.pace", "auto")
    pace._append(pace.Change(NOW, "auto", "mid", "high", "auto", "auto", "넉넉하다"), now=NOW)
    assert pace.cap(conn, "queue") == 9 and pace.current(conn, NOW).queue == 9
    tracker.setting_set(conn, "launch.queue_cap", "0")
    assert pace.cap(conn, "queue") == 0 and pace.cap(conn, "queue", human=True) == 0


def test_high_can_be_opened_without_a_limit_while_memory_lasts(conn, monkeypatch):
    """무제한(이슈 #20610, 대화 c3043fa5a) — 고른 갈래의 높음만 풀린다. 메모리가 모자라면 정한 수, 끈 대기열은 0, 다른 단계는 그대로다."""
    tight = [False]
    monkeypatch.setattr(pace, "mem_tight", lambda: tight[0])
    tracker.setting_set(conn, "launch.pace", "high")
    tracker.setting_set(conn, "launch.queue_high", "9")
    got = {}
    for v in ("none", "queue", "spawn", "both"):
        tracker.setting_set(conn, "launch.high_open", v)
        got[v] = tuple(pace.count(pace.cap(conn, k), "개") for k in ("queue", "spawn"))
    assert got == {"none": ("9개", "4개"), "queue": ("무제한", "4개"), "spawn": ("9개", "무제한"), "both": ("무제한", "무제한")}
    cur = pace.current(conn, NOW)
    assert cur.caps("high") == (pace.UNLIMITED,) * 2 and cur.caps("mid") == (3, 2) and cur.caps("low") == (2, 1) and not cur.open_held
    tight[0] = True
    assert (pace.cap(conn, "queue"), pace.cap(conn, "spawn")) == (9, 4) and pace.current(conn, NOW).open_held
    tight[0] = False
    tracker.setting_set(conn, "launch.queue_cap", "0")
    assert pace.cap(conn, "queue") == 0


def test_tick_cap_bounds_an_open_tick_but_never_below_the_typed_number(conn, monkeypatch):
    """무제한의 tick 몫(이슈 #20610) — 시작할 때 산 수에 넷을 더한 데까지, 다만 정한 수보다 좁아지지는 않는다. 무제한이 아니면 `cap` 그대로다."""
    monkeypatch.setattr(pace, "mem_tight", lambda: False)
    tracker.setting_set(conn, "launch.pace", "high")
    tracker.setting_set(conn, "launch.queue_high", "9")
    assert pace.tick_cap(conn, "queue", 0) == 9 == pace.cap(conn, "queue")
    tracker.setting_set(conn, "launch.high_open", "both")
    assert [pace.tick_cap(conn, "queue", n) for n in (0, 5, 6, 30)] == [9, 9, 10, 34]
    assert pace.tick_cap(conn, "spawn", 0) == 4 and pace.tick_cap(conn, "spawn", 3, human=True) == 7
    tracker.setting_set(conn, "launch.pace", "low")
    assert pace.tick_cap(conn, "queue", 30) == 2 and pace.tick_cap(conn, "queue", 30, human=True) == 3


def test_mem_tight_reads_meminfo_and_fails_closed(monkeypatch):
    import builtins
    import io

    def meminfo(text):
        monkeypatch.setattr(builtins, "open", lambda *a, **k: io.StringIO(text))
        try:
            return pace.mem_tight()
        finally:
            monkeypatch.undo()
    assert meminfo("MemTotal: 1000 kB\nMemAvailable: 149 kB\n") and not meminfo("MemTotal: 1000 kB\nMemAvailable: 150 kB\n")
    assert meminfo("MemTotal: 1000 kB\n") and meminfo("")                    # 못 읽으면 모자란 것으로 본다


def test_settings_values_are_the_setting_choices():
    assert pace.SETTINGS == defaults.choices("launch.pace") == ("auto", "stop", "low", "mid", "high")


def test_level_is_the_hand_setting_or_the_last_auto_line(conn):
    assert pace.level(conn) == "mid" and pace.cap(conn, "queue") == 3 and pace.cap(conn, "spawn") == 2   # 공장값 자동 + 이력 없음 = 오늘 동작
    pace._append(pace.Change(NOW, "auto", "mid", "high", "auto", "auto", "넉넉하다"), now=NOW)
    assert pace.level(conn) == "high" and pace.cap(conn, "queue") == 6
    tracker.setting_set(conn, "launch.pace", "stop")
    assert pace.level(conn) == "stop" and pace.cap(conn, "queue") == 0
    assert pace.cap(conn, "spawn", 2, human=True) == 2                                         # 사람 손 길은 기준값


def test_human_cap_never_drops_below_the_base_but_rides_high(conn):
    """사람 손 길은 기준값 밑으로 내려가지 않고, 단계가 기준값보다 높으면 그 값을 받는다(설계 3.1, 최종 리뷰 I1)."""
    got = {}
    for lv in pace.LEVELS:
        tracker.setting_set(conn, "launch.pace", lv)
        got[lv] = (pace.cap(conn, "queue", human=True), pace.cap(conn, "spawn", human=True))
    assert got == {"stop": (3, 2), "low": (3, 2), "mid": (3, 2), "high": (6, 4)}
    assert pace.cap(conn, "spawn", 7, human=True) == 7 and pace.cap(conn, "spawn", 0, human=True) == 0   # 기준 7 은 그대로, 끈 0 은 0


def test_cap_reads_the_base_setting_for_its_kind(conn):
    tracker.setting_set(conn, "launch.queue_cap", "4")
    tracker.setting_set(conn, "launch.pace", "low")
    assert (pace.cap(conn, "queue"), pace.cap(conn, "spawn")) == (2, 1)                       # 4 의 절반, 공장값 2 의 절반(올림)


@pytest.mark.parametrize("v, lv", [
    (pace.Verdict("none"), "mid"),
    (pace.Verdict("stale", stale_min=50), "mid"),
    (pace.Verdict("measuring"), "mid"),
    (pace.Verdict("full", left=0), "low"),                                                   # D5 — 남은 0 이면 r = ∞
    (pace.Verdict("soon_session", ratio=0.2, left=62, session=pace.Session(92, 11.0, NOW + H, NOW + 2000)), "low"),
    (pace.Verdict("soon", ratio=1.0, left=10), "low"),
    (pace.Verdict("room", ratio=0.5, left=30), "high"),                                      # 문턱과 같으면 높임(이하), 남은 30 도 이상
    (pace.Verdict("room", ratio=0.5, left=29), "mid"),
    (pace.Verdict("room", ratio=0.51, left=62), "mid"),
])
def test_want_follows_the_design_table(v, lv):
    assert pace.want(v, 0.5)[0] == lv


def test_tick_goes_down_at_once_and_up_after_hold(conn, monkeypatch):
    seen = {"v": ROOMY}
    monkeypatch.setattr(pace, "verdict", lambda now=None: seen["v"])
    c = pace.tick(conn, NOW)                                      # 이력이 없다 — 앞 변경이 없어 바로 오른다
    assert (c.by, c.frm, c.to, c.frm_set, c.to_set) == ("auto", "mid", "high", "auto", "auto") and pace.level(conn) == "high"
    seen["v"] = TIGHT
    assert pace.tick(conn, NOW + 60).to == "low"                  # 내려가는 쪽은 바로
    seen["v"] = ROOMY
    assert pace.tick(conn, NOW + 60 + 29 * 60) is None            # 오르는 쪽은 앞 변경(NOW+60)에서 30분 — 29분은 아직
    assert pace.tick(conn, NOW + 60 + 30 * 60).to == "high"
    assert [(x.frm, x.to) for x in pace.read_changes()] == [("mid", "high"), ("high", "low"), ("low", "high")]


def test_tick_does_nothing_by_hand_or_when_the_level_holds(conn, monkeypatch):
    _fix(monkeypatch, CALM)
    assert pace.tick(conn, NOW) is None and pace.read_changes() == []      # 보통 → 보통이면 줄 없음
    tracker.setting_set(conn, "launch.pace", "low")
    _fix(monkeypatch, ROOMY)
    assert pace.tick(conn, NOW) is None and pace.level(conn) == "low"     # 손 단계는 자동이 안 건드린다


def test_tick_uses_the_room_setting(conn, monkeypatch):
    _fix(monkeypatch, pace.Verdict("room", ratio=0.6, left=62))
    assert pace.tick(conn, NOW) is None                                    # 문턱 0.5 — 0.6 은 보통
    tracker.setting_set(conn, "launch.pace_room", "0.7")
    assert pace.tick(conn, NOW).to == "high"


def test_choose_writes_the_setting_and_a_hand_line_at_once(conn, monkeypatch):
    _fix(monkeypatch, ROOMY)
    pace._append(pace.Change(NOW - 600, "auto", "mid", "high", "auto", "auto", "넉넉하다"), now=NOW - 600)
    c = pace.choose(conn, "stop", now=NOW)
    assert (c.by, c.frm_set, c.frm, c.to_set, c.to, c.why) == ("hand", "auto", "high", "stop", "stop", pace.HAND_WHY)
    assert defaults.get(conn, "launch.pace") == "stop" and pace.cap(conn, "queue") == 0
    assert pace.choose(conn, "stop", now=NOW + 1) is None and len(pace.read_changes()) == 2      # 같은 값은 줄을 안 남긴다
    back = pace.choose(conn, "auto", now=NOW + 60, why=pace.UNDO_WHY)
    assert (back.frm, back.to, back.to_set, back.why) == ("stop", "high", "auto", pace.UNDO_WHY)    # 자동을 고르면 그 자리 판정(D4)
    assert back.auto_why.startswith("지금 속도가 써도 되는 속도의 절반 이하") and pace.level(conn) == "high"
    with pytest.raises(ValueError):
        pace.choose(conn, "fast", now=NOW)


def test_choose_raises_locked_and_changes_nothing_when_the_team_locked_it(conn, monkeypatch):
    _fix(monkeypatch, ROOMY)
    conn.execute("INSERT INTO setting(key,value,updated) VALUES('team.srv.cs.launch.pace', ?, 't')",
                 (json.dumps({"value": "mid", "mode": "lock", "by": "a", "at": "t", "seq": 1}),))
    conn.commit()
    with pytest.raises(defaults.Locked):
        pace.choose(conn, "stop", now=NOW)
    assert pace.read_changes() == [] and pace.setting(conn) == "mid"
    assert pace.choose(conn, "mid", now=NOW) is None                 # 지금 듣는 값과 같으면 거절이 아니다


def test_current_says_who_chose_and_since_when(conn, monkeypatch):
    _fix(monkeypatch, ROOMY)
    cur = pace.current(conn, NOW)
    assert (cur.setting, cur.level, cur.queue, cur.spawn, cur.queue_base, cur.spawn_base, cur.since) == ("auto", "mid", 3, 2, 3, 2, None)
    assert cur.why == pace.NO_AUTO_YET and cur.changes == ()
    pace.tick(conn, NOW)
    cur = pace.current(conn, NOW + 60)
    assert (cur.level, cur.queue, cur.spawn) == ("high", 6, 4) and cur.why.startswith("지금 속도가 써도 되는 속도의 절반 이하")
    pace.choose(conn, "low", now=NOW + 120)
    cur = pace.current(conn, NOW + 180)
    assert (cur.setting, cur.level, cur.since, cur.queue, cur.spawn, cur.why) == ("low", "low", NOW + 120, 2, 1, "")
    assert [x.by for x in cur.changes] == ["hand", "auto"]                                      # 새 것부터


def test_log_keeps_eight_days_and_skips_junk(conn):
    old = NOW - pace.KEEP_DAYS * 86400 - 60
    with open(config.PACE_LOG_PATH, "w", encoding="utf-8") as f:
        f.write(json.dumps({"at": old, "by": "auto", "from": "mid", "to": "low", "from_set": "auto", "set": "auto", "why": "옛"})
                + "\nnot json\n"
                + json.dumps({"at": NOW - 60, "by": "robot", "from": "mid", "to": "low", "from_set": "auto", "set": "auto"}) + "\n")
    assert [c.at for c in pace.read_changes()] == [old]                    # 모르는 `by` 는 건너뛴다
    assert pace.level(conn) == "low"                                       # 8일 넘었어도 마지막 줄이면 지금 단계다(D2)
    pace._append(pace.Change(NOW, "auto", "low", "mid", "auto", "auto", "새"), now=NOW)
    assert [c.at for c in pace.read_changes()] == [NOW]                    # 덧붙일 때 8일 넘은 줄을 걷는다
    assert pace.current(conn, NOW).changes[0].why == "새"


def test_pace_tick_writes_one_auto_line(conn, monkeypatch):
    _fix(monkeypatch, TIGHT)
    assert batch.pace_tick(NOW) == (1, "보통에서 낮음으로 — 지금 속도면 풀리기 전에 다 찬다")
    assert batch.pace_tick(NOW + 600) == (0, "")


def test_tick_judges_the_pace_before_the_launch_paths():
    src = open(batch.__file__, encoding="utf-8").read()
    main = src[src.rindex('if __name__ == "__main__":'):]
    assert main.index("pace_tick(") < main.index("resume_on_slot(") < main.index("fill_launch_queue(")
