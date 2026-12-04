"""pool.pick — 발사 직전 계정 고르기(이슈 #1163 Task 5, 하위 설계 2 의 11.3). 맥박 줄 꼴(`pool.rows`)을 받아
후보(`ok` 이고 두 문턱 아래) 가운데 `(five_hour, seven_day, last_pick_at)` 가 가장 낮은 이름을 낸다."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pool  # noqa: E402

NOW = 1_800_000_000.0


def r(name, five, seven, *, state="ok", last=None, resets=None):
    return {"name": name, "five_hour": five, "seven_day": seven, "resets": resets or {}, "read_at": None,
            "running": 0, "last_pick_at": last, "state": state}


def test_pick_lowest_five_hour():
    rows = [r("a", 50, 10), r("b", 20, 85), r("c", 20, 40)]
    assert pool.pick(rows, five_max=80, seven_max=90, now=NOW) == "c"


def test_pick_excludes_over_threshold_and_bad_state():
    rows = [r("a", 80, 10), r("b", 10, 90), r("c", 5, 5, state="login"), r("d", 5, 5, state="stale")]
    assert pool.pick(rows, five_max=80, seven_max=90, now=NOW) is None


def test_pick_tie_oldest_pick():
    rows = [r("a", 20, 20, last="2026-10-21T09:00:00"), r("b", 20, 20, last="2026-10-21T08:00:00")]
    assert pool.pick(rows, five_max=80, seven_max=90, now=NOW) == "b"


def test_pick_never_picked_wins_tie():
    rows = [r("a", 20, 20, last="2026-10-21T09:00:00"), r("b", 20, 20)]
    assert pool.pick(rows, five_max=80, seven_max=90, now=NOW) == "b"


def test_pick_excludes_off_and_near_and_missing_values():
    rows = [r("a", 5, 5, state="off"), r("b", 5, 5, state="near"), r("c", None, 5), r("d", 5, None)]
    assert pool.pick(rows, five_max=80, seven_max=90, now=NOW) is None
    assert pool.pick([], five_max=80, seven_max=90, now=NOW) is None


def test_earliest_reset_skips_off_login_and_past():
    rows = [r("a", 90, 10, resets={"five_hour": "2026-10-21T15:00:00+00:00", "seven_day": "2026-10-25T00:00:00+00:00"}),
            r("b", 10, 95, resets={"seven_day": "2026-10-21T14:30:00+00:00"}),
            r("c", 5, 5, state="off", resets={"five_hour": "2026-10-21T13:00:00+00:00"}),
            r("d", 5, 5, state="login", resets={"five_hour": "2026-10-21T13:10:00+00:00"}),
            r("e", 99, 5, resets={"five_hour": "2020-01-01T00:00:00+00:00"})]
    now = 1792580000.0          # 2026-10-21T10:53:20+00:00
    assert pool.earliest_reset(rows, now=now, five_max=80, seven_max=90) == "2026-10-21T14:30:00+00:00"
    assert pool.earliest_reset([r("a", 90, 10)], now=now, five_max=80, seven_max=90) is None


def test_earliest_reset_seven_day_block_waits_for_seven_day_reset():
    """모든 계정이 7일 창으로만 막혔다 — 다음 5시간 재설정이 와도 여전히 막혀 있다. 약속은 7일 재설정이다."""
    rows = [r("a", 10, 95, resets={"five_hour": "2026-10-21T12:00:00+00:00", "seven_day": "2026-10-22T09:00:00+00:00"}),
            r("b", 20, 92, resets={"five_hour": "2026-10-21T11:30:00+00:00", "seven_day": "2026-10-23T00:00:00+00:00"})]
    now = 1792580000.0          # 2026-10-21T10:53:20+00:00
    assert pool.earliest_reset(rows, now=now, five_max=80, seven_max=90) == "2026-10-22T09:00:00+00:00"


def test_earliest_reset_latest_window_per_account_earliest_across_and_skips_stale():
    """한 계정 안에서는 문턱을 넘은 창들의 재설정 가운데 늦은 것(그때야 풀린다), 계정끼리는 이른 것. `stale` 은
    재설정과 무관하게 막혀 있어 뺀다. 문턱 아래 창의 재설정은 그 계정을 풀지 않으니 보지 않는다."""
    rows = [r("a", 85, 95, resets={"five_hour": "2026-10-21T12:00:00+00:00", "seven_day": "2026-10-22T00:00:00+00:00"}),
            r("b", 85, 10, resets={"five_hour": "2026-10-21T13:00:00+00:00", "seven_day": "2026-10-21T11:00:00+00:00"}),
            r("c", 95, 10, state="stale", resets={"five_hour": "2026-10-21T11:10:00+00:00"})]
    now = 1792580000.0          # 2026-10-21T10:53:20+00:00
    assert pool.earliest_reset(rows, now=now, five_max=80, seven_max=90) == "2026-10-21T13:00:00+00:00"
    # 넘은 창의 재설정을 모르면 그 계정이 언제 풀릴지 약속하지 않는다
    unknown = [r("a", 85, 95, resets={"five_hour": "2026-10-21T12:00:00+00:00"})]
    assert pool.earliest_reset(unknown, now=now, five_max=80, seven_max=90) is None
