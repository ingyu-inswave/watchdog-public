"""도구 장부에서 한 이슈를 둘이 한 때를 찾는 셈(`tests/vpc/calls.py`) — 가상 PC 는 안 세운다."""
from vpc import calls


def _call(sid, a, b=None, name="#7 1회", tid=""):
    row = {"sid": sid, "name": name, "tool": "Read", "agent": "", "id": tid or f"{sid}{a}"}
    return [{**row, "end": False, "t": a}, *([{**row, "end": True, "t": b}] if b is not None else [])]


def test_calls_one_after_another_do_not_overlap():
    assert calls.overlaps({"w1": _call("a", 1, 2) + _call("a", 3, 4), "w2": _call("b", 5, 6)}) == []


def test_alternating_calls_count_as_two_at_work():
    assert calls.overlaps({"w1": _call("a", 1, 2) + _call("a", 5, 6), "w2": _call("b", 3, 4)})[0][0] == 7


def test_a_call_without_an_end_runs_until_the_pc_died():
    books = {"w1": _call("a", 1), "w2": _call("b", 5, 6)}
    assert calls.overlaps(books) and calls.overlaps(books, {"w1": 3}) == []
    again = {"w1": books["w1"] + _call("c", 7, None), "w2": _call("b", 8, 9)}
    assert calls.overlaps(again, {"w1": 3}), "다시 켠 PC 에서 도는 호출은 꺼진 때에 안 끝났다"


def test_other_issues_and_plain_sessions_do_not_count():
    assert calls.overlaps({"w1": _call("a", 1, 9), "w2": _call("b", 2, 3, name="#8 1회") + _call("c", 2, 3, name="대화")}) == []


def test_a_torn_last_line_is_dropped():
    assert calls.read('{"t": 1}\n{"t": ') == [{"t": 1}]
