"""dash_judge — 띠·바닥값·판정을 순수 함수로(이슈 #2386 판 1). 시안 r3 `collect.metric` 의 예시 값을 그대로 쓴다."""
import pytest

import dash_judge as J
import retract


def _v(v0, usual, tail=None):
    """창 0 값 + 평소 14개 + 나머지(창 15~28) = 길이 29."""
    assert len(usual) == 14
    return [v0] + list(usual) + (tail if tail is not None else [None] * 14)


def test_constants_match_global_constraints():
    assert (J.COUNT_FLOOR, J.RATE_FLOOR, J.MIN_N, J.MIN_USUAL, J.MIN_SAME) == (3, 5.0, 5, 4, 2)
    assert (J.REPO_THIN, J.QUEUE_FLOOR_MIN, J.URGENT_H, J.REPEAT_MIN) == (10, 30, 24, 3)
    assert list(J.USUAL) == list(range(1, 15))
    assert J.SAME == (7, 14, 21, 28)
    assert J.RANK == {"urgent": 0, "err": 1, "warn": 2}


def test_band_drops_one_high_one_low():
    assert J.band_of([49, 27, 25, 35, 7, 2, 39, 25, 25, 39, 29, 13, 5, 8]) == (5, 39)
    assert J.band_of([1, 2, 3]) is None
    assert J.band_of([1, None, 2, None, 3]) is None          # None 은 세지 않는다
    assert J.band_of([1, 2, 3, 4]) == (2, 3)                 # MIN_USUAL 개면 띠가 선다


def test_floor_time_half_clamped():
    assert J.floor_of("time", (0.08, 8.5)) == 4.25
    assert J.floor_of("time", (0.1, 1.0)) == 1.0
    assert J.floor_of("time", (5, 14)) == 5.0
    assert J.floor_of("time", None) == 5.0
    assert J.floor_of("count", (1, 2)) == 3
    assert J.floor_of("rate", (1, 2)) == 5.0


def test_win_value_median_or_none():
    assert J.win_value("time", []) is None
    assert J.win_value("time", [3.0, 1.0, 2.0]) == 2.0
    assert J.win_value("time", [1.0, 3.0]) == 2.0


def test_median_public():
    assert J.median([]) is None
    assert J.median([None, 4, 2]) == 3


# 띠 (0.08, 8.5): 둘째로 낮은 값 0.08, 둘째로 높은 값 8.5
_WAIT_USUAL = [0.01, 0.08, 0.5, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 7.5, 8.0, 8.5, 30.0]


def test_metric_wait_warn():
    r = J.metric("time", "high", _v(20.2, _WAIT_USUAL), [8] * 29)
    assert r["band"] == (0.08, 8.5)
    assert r["st"] == "warn" and r["why"] == "느려짐" and r["verdict"] == "warn"
    assert r["pos"] == "above"
    assert r["excess"] == pytest.approx(11.7)
    assert r["floor"] == 4.25
    assert r["used"] == 14 and r["dropped"] == 0 and r["missing"] == 0


def test_metric_rate_inside_floor():
    # 띠 위 끝 13.8, 창 0 = 18.6 → 차이 4.8 < 5 → 바닥값 안
    usual = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 12.0, 13.8, 40.0]
    r = J.metric("rate", "high", _v(18.6, usual), [10] * 29)
    assert r["band"] == (1.0, 13.8)
    assert r["st"] == "out" and r["why"] == "바닥값 안" and r["verdict"] == "above"
    assert r["excess"] == pytest.approx(4.8)


def test_metric_floor_equal_is_warn():
    # 차이 == 바닥값은 주의다(`excess < floor` 일 때만 바닥값 안)
    usual = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 12.0, 14.0, 40.0]
    r = J.metric("rate", "high", _v(19.0, usual), [10] * 29)
    assert r["band"] == (1.0, 14.0) and r["excess"] == 5.0
    assert r["st"] == "warn" and r["why"] == "높아짐"


def test_metric_on_band_edge_is_in():
    r = J.metric("time", "high", _v(8.5, _WAIT_USUAL), [8] * 29)
    assert r["pos"] == "in" and r["st"] == "ok" and r["verdict"] == "ok" and r["excess"] == 0
    r = J.metric("time", "high", _v(0.08, _WAIT_USUAL), [8] * 29)
    assert r["pos"] == "in" and r["st"] == "ok"


def test_metric_good_side_is_not_warn():
    r = J.metric("count", "low", _v(40, [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23]))
    assert r["pos"] == "above" and r["st"] == "out" and r["why"] == "나쁜 쪽 아님" and r["verdict"] == "above"


_COUNT_USUAL = [20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33]     # 띠 (21, 32)


def test_metric_count_warn_without_same_weekday():
    # 같은 요일 창(7·14·21·28)이 모두 기록 없음이면 같은 요일을 쓰지 않는다
    usual = list(_COUNT_USUAL)
    usual[6] = None
    usual[13] = None
    r = J.metric("count", "low", _v(10, usual))
    assert r["same_rng"] is None
    assert r["st"] == "warn" and r["why"] == "줄어듦" and r["verdict"] == "warn"


def test_metric_same_weekday_softens():
    # 띠 아래로 11 벗어났지만(21 − 10), 같은 요일 최솟값(12)과 창 0(10)의 차이가 2 < 3
    usual = list(_COUNT_USUAL)
    usual[6] = 12      # 창 7
    usual[13] = 15     # 창 14
    tail = [None] * 14
    tail[6] = 14       # 창 21
    tail[13] = 13      # 창 28
    r = J.metric("count", "low", _v(10, usual, tail))
    assert r["same_rng"] == [12, 15] and r["same_n"] == 4
    assert r["excess"] > 3
    assert r["st"] == "out" and r["why"] == "같은 요일 범위 안" and r["verdict"] == "below"


def test_metric_same_weekday_needs_two():
    usual = list(_COUNT_USUAL)
    usual[6] = None
    usual[13] = None
    tail = [None] * 14
    tail[6] = 12
    r = J.metric("count", "low", _v(10, usual, tail))
    assert r["same_n"] == 1 and r["same_rng"] is None
    assert r["st"] == "warn"                                   # 띠만으로 판정


def test_metric_same_weekday_high_bad():
    # 나쁜 쪽이 높은 쪽: 창 0 − 같은 요일 최댓값이 3 미만이면 범위 안
    tail = [None] * 14
    tail[6] = 6
    tail[13] = 6
    r = J.metric("count", "high", _v(8, [1] * 14, tail))
    assert r["band"] == (1, 1) and r["same_rng"] == [1, 6]
    assert r["excess"] == 7
    assert r["st"] == "out" and r["why"] == "같은 요일 범위 안"


def test_metric_small_window():
    n = [8] * 29
    n[0] = 3
    r = J.metric("time", "high", _v(20.2, _WAIT_USUAL), n)
    assert r["st"] == "nocmp" and r["why"] == "건 3개뿐" and r["verdict"] == "nocmp"


def test_metric_thin_usual_windows_are_dropped():
    n = [8] * 29
    for i in (1, 2, 3):
        n[i] = 4                                            # MIN_N 미만 → 평소에서 뺀다
    r = J.metric("time", "high", _v(2.0, _WAIT_USUAL), n)
    assert r["dropped"] == 3 and r["used"] == 11
    assert r["excluded"] == [1, 2, 3]


def test_metric_not_enough_usual():
    n = [8] * 29
    for i in range(1, 12):
        n[i] = 1                                            # 11개 뺌 → 3개 남아 MIN_USUAL 미만
    r = J.metric("time", "high", _v(2.0, _WAIT_USUAL), n)
    assert r["band"] is None
    assert r["st"] == "nocmp" and r["why"] == "평소 표본 적음"


def test_metric_no_record_and_no_items():
    r = J.metric("count", "low", [None] * 29)
    assert r["st"] == "nocmp" and r["why"] == "기록 없음" and r["missing"] == 14
    r = J.metric("time", "high", _v(None, _WAIT_USUAL), [8] * 29)
    assert r["st"] == "nocmp" and r["why"] == "건 없음"
    r = J.metric("time", "high", _v(None, _WAIT_USUAL), [None] + [8] * 28)
    assert r["why"] == "기록 없음"


def test_metric_does_not_round():
    r = J.metric("rate", "high", _v(18.666666, [0.123456] * 14), [10] * 29)
    assert r["v"][0] == 18.666666 and r["med"] == 0.123456


def test_session_counts_and_verdict():
    states = {"a": "working", "b": "busy", "c": "blocked", "d": "done", "e": "failed", "f": "", "g": "machine", "h": "still"}
    c = J.session_counts(states)
    assert c == {"working": 2, "blocked": 1, "still": 1, "machine": 1, "failed": 1, "done": 1, "unknown": 1}
    assert J.session_verdict(c, 30) == "warn"
    assert J.session_verdict(c, 601) == "err"
    assert J.session_verdict(c, None) == "err"
    assert J.session_verdict(c, retract.AGENTS_FRESH_S) == "warn"       # 경계는 신선
    ok = J.session_counts({"a": "working", "b": "done", "c": "weird", "d": "machine"})
    assert ok["unknown"] == 1 and J.session_verdict(ok, 0) == "ok"


def test_queue_verdict_floor():
    items = [{"waited_min": 31.0}, {"waited_min": 5.0}]
    assert J.queue_verdict(items, 10) == ("warn", 30)
    assert J.queue_verdict([{"waited_min": 30.0}], 10) == ("ok", 30)        # 같으면 정상(넘어야 주의)
    assert J.queue_verdict(items, 20) == ("ok", 40)
    assert J.queue_verdict(items, None) == ("warn", 30)
    assert J.queue_verdict([], 10) == ("ok", 30)


def test_repeat_jobs():
    rows = [{"name": "a", "n": 2}, {"name": "b", "n": 5}, {"name": "c", "n": 3}]
    assert [r["name"] for r in J.repeat_jobs(rows)] == ["b", "c"]
