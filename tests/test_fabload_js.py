"""web/fabload.js(이슈 #20679 설계 3·6절)의 순수 판정 — 고리와 눈금의 크기, 넘음을 붙드는 규칙, 단추 위 낱말, 읽는 이름,
판의 부하 줄과 많이 쓰는 것. node 로 `wdFabLoad.pure` 를 잰다."""
import json
import pathlib

import pytest

import ui
from test_fresh_js import _node

JS = (pathlib.Path(__file__).resolve().parent.parent / "web" / "fabload.js").read_text(encoding="utf-8")
NOW = 1_800_000_000_000


def _run(expr, base=""):
    return _node("var window = {WD_BASE: %s};\n" % json.dumps(base) + ui.FEEL_JS + "\n" + JS
                 + "\nvar P = window.wdFabLoad.pure, K = window.esqFeel.K, NOW = %d;\nconsole.log(JSON.stringify(%s));" % (NOW, expr))


def _load(l1, l5=None, o=(), lv=None, box="타워", cores=24):
    return {"box": box, "cores": cores, "l": [l1, l1 if l5 is None else l5, l1],
            "lv": ("warn" if l1 > cores else "") if lv is None else lv, "o": [list(x) for x in o]}


def _fail(word="못 읽음", why="수집기 응답 없음, 마지막 값 03:41", o=()):
    return {"box": "타워", "fail": [word, why], "o": [list(x) for x in o]}


MEM = ("mem", "메모리", "92%", "warn")
HOT = ("temp", "온도", "91°", "stop")


def test_loading_the_file_twice_keeps_the_first_object():
    assert _node("var window = {};\n" + JS + "\nvar a = window.wdFabLoad;\n" + JS
                 + "\nconsole.log(JSON.stringify([window.wdFabLoad === a, Object.keys(a.pure).sort()]));") == [
        True, ["guide", "over", "pcs", "phase", "ring", "row", "say", "seats", "strip", "tag", "users", "word"]]


def test_phase_names_the_five_moments_of_the_contract():
    v = json.dumps(_load(3.1))
    info = {"fresh": "{v: %s, t: NOW - 5000, lost: null}" % v,
            "waking": "{v: %s, t: NOW - 70000, lost: null}" % v,
            "first": "{v: null, t: null, lost: null}",
            "failing": "{v: %s, t: NOW - 70000, lost: 30000}" % v,
            "lost": "{v: %s, t: NOW - 90000, lost: 60000}" % v,
            "neverAnswered": "{v: null, t: null, lost: 61000}",
            "serverFail": "{v: %s, t: NOW - 5000, lost: null}" % json.dumps(_fail()),
            "oldServer": "{v: null, t: NOW - 5000, lost: null}",
            "otherTabFresh": "{v: %s, t: NOW - 5000, lost: 90000}" % v,
            "edge": "{v: %s, t: NOW - 60000, lost: null}" % v}
    got = _run("{%s}" % ", ".join("%s: P.phase(%s, NOW)" % kv for kv in info.items()))
    assert got == {"fresh": "val", "waking": "wait", "first": "wait", "failing": "wait", "lost": "lost", "neverAnswered": "lost",
                   "serverFail": "fail", "oldServer": "none", "otherTabFresh": "val", "edge": "wait"}


def test_ring_follows_the_five_row_table():
    # 표의 3.1 줄(13%)은 3.15 에서 셈한 값이다 — 식은 floor 라 3.1 은 12 다
    got = _run("[3.1, 3.15, 20.8, 25.9, 51.6, 96.5].map(function(l){var v = {cores: 24, l: [l, l, l], lv: l > 24 ? 'warn' : '', o: []},"
               " r = P.ring(v, false); return [r.on, r.stop, r.len, Math.round(r.t * 10) / 10];})")
    assert got == [[False, False, 12, 4], [False, False, 13, 4], [False, False, 86, 4],
                   [True, False, 100, 4.9], [True, False, 100, 10.4], [True, False, 100, 13]]


def test_ring_stops_at_96_and_holding_closes_it_at_4px():
    got = _run("[P.ring(%s, false), P.ring(%s, true), P.ring(%s, false)]"
               % (json.dumps(_load(24.0)), json.dumps(_load(17.4)), json.dumps(_load(30.0, lv="stop"))))
    assert got[0] == {"on": False, "stop": False, "len": 96, "t": 4}
    assert got[1] == {"on": True, "stop": False, "len": 100, "t": 4}
    assert got[2]["on"] is True and got[2]["stop"] is True


# 시안 `work/proto.src.html` 의 EDGE — 5초마다 코어 수 24 언저리를 오가는 23표본
EDGE = [23.1, 23.8, 24.3, 23.9, 24.6, 23.7, 24.2, 23.6, 24.4, 24.0, 23.9, 24.5, 23.8, 23.2, 22.6, 21.9, 21.1, 20.4, 19.8, 19.1,
        18.5, 18.0, 17.4]


def test_hovering_around_the_threshold_flips_the_ring_twice_and_breathes_once():
    got = _run("(function(){var mem = null, on = false, flips = 0, breaths = 0, raw = 0, was = '';"
               "%s.forEach(function(l, i){var lv = l > 24 ? 'warn' : '', r = P.over(mem, NOW + i * 5000, lv, K); mem = r.mem;"
               " if (r.on !== on) flips++; on = r.on; if (r.breathe) breaths++; if (lv !== was) raw++; was = lv;});"
               " return [%s.length, raw, flips, breaths, on];})()" % (EDGE, EDGE))
    assert got == [23, 10, 2, 1, False]


def test_over_holds_30s_and_breathes_again_only_after_10_minutes():
    got = _run("{first: P.over(null, NOW, 'warn', K), nine: P.over(NOW - 540000, NOW, 'warn', K),"
               " ten: P.over(NOW - 600001, NOW, 'warn', K), held: P.over(NOW - 29999, NOW, '', K),"
               " freed: P.over(NOW - 30000, NOW, '', K), never: P.over(null, NOW, '', K), bad: P.over('x', NOW, '', K),"
               " ahead: P.over(NOW + 3600000, NOW, '', K)}")
    assert got["first"] == {"mem": NOW, "on": True, "breathe": True}
    assert got["nine"] == {"mem": NOW, "on": True, "breathe": False}
    assert got["ten"] == {"mem": NOW, "on": True, "breathe": True}
    assert got["held"] == {"mem": NOW - 29999, "on": True, "breathe": False}
    assert got["freed"] == {"mem": NOW - 30000, "on": False, "breathe": False}
    assert got["never"] == got["bad"] == {"mem": None, "on": False, "breathe": False}
    assert got["ahead"]["on"] is False


def test_word_above_the_button_is_the_first_other_trouble():
    def w(load, phase="val"):
        return _run("P.word(%s, '%s')" % (json.dumps(load), phase))

    assert w(_load(3.1, o=[MEM])) == {"t": "메모리", "lv": "warn"}
    assert w(_load(3.1, o=[HOT, MEM])) == {"t": "온도", "lv": "stop"}
    assert w(_load(3.1, o=[("disk", "디스크 /", "96%", "stop")])) == {"t": "디스크", "lv": "stop"}
    # cpu 와 못 읽은 값은 판에만 적는다
    assert w(_load(3.1, o=[("cpu", "CPU", "93%", "warn"), ("temp", "온도", "못 읽음", "off")])) is None
    assert w(_load(3.1, o=[("cpu", "CPU", "93%", "warn"), MEM])) == {"t": "메모리", "lv": "warn"}
    assert w(_load(3.1)) is None
    assert w(_fail(), "fail") == {"t": "못 읽음", "lv": "off"}
    assert w(_fail(o=[MEM]), "fail") == {"t": "메모리", "lv": "warn"}
    assert w(_fail("재는 중", "수집기가 첫 값을 재고 있다"), "fail") is None
    assert w(_load(3.1, o=[MEM]), "lost") == {"t": "못 읽음", "lv": "off"}      # 묵은 값의 낱말은 안 쓴다
    assert w(None, "lost") == {"t": "못 읽음", "lv": "off"}
    assert w(_load(3.1, o=[MEM]), "wait") is None and w(None, "none") is None


def test_say_is_the_accessible_name_after_the_prefix():
    def s(load, phase="val"):
        return _run("P.say(%s, '%s')" % (json.dumps(load), phase))

    assert s(_load(51.6, o=[MEM])) == "부하 51.6, 24코어, 주의, 작업 28개쯤이 기다린다. 메모리 92% 주의"
    assert s(_load(9)) == "부하 9.0, 24코어"
    assert s(_load(30, lv="stop", o=[HOT, ("disk", "디스크 /", "못 읽음", "off")])) == (
        "부하 30.0, 24코어, 위험, 작업 6개쯤이 기다린다. 온도 91° 위험. 디스크 / 못 읽음")
    assert s(None, "wait") == "부하 재는 중"
    assert s(None, "lost") == "부하 못 읽음"
    assert s(_fail(o=[MEM]), "fail") == "부하 못 읽음. 메모리 92% 주의"
    assert s(_fail("재는 중", "x"), "fail") == "부하 재는 중"
    assert s(None, "none") == ""


def _row(load, phase="val", why=None):
    return _run("P.row(%s, '%s'%s)" % (json.dumps(load), phase, "" if why is None else ", " + json.dumps(why)))


def test_row_below_the_threshold_says_how_many_cores_are_free():
    assert _row(_load(9.8, 9.8)) == {"name": "타워 부하", "n": "9.8", "cores": 24, "lv": "", "sub": "14코어쯤 비어 있다",
                                     "trend": "그대로", "bar": 40.8, "mark": 100, "o": []}
    assert _row(_load(23.6, 20.0))["sub"] == "빈 코어가 거의 없다"


def test_row_over_the_threshold_counts_the_waiting_work_and_shows_the_core_mark():
    r = _row(_load(51.6, 38.4))
    assert (r["n"], r["lv"], r["sub"], r["trend"], r["bar"], r["mark"]) == (
        "51.6", "warn", "작업 28개쯤이 차례를 기다린다", "오르는 중", 100, 46.5)
    assert _row(_load(25.4, 30.0))["trend"] == "내려가는 중"
    assert _row(_load(25.4, 24.6))["trend"] == "그대로"      # 1분과 5분을 반올림해 견준다


def test_row_never_says_empty_when_another_value_is_in_trouble():
    for key, name, said in (("temp", "온도", "온도"), ("disk", "디스크 /", "디스크"), ("mem", "메모리", "메모리"), ("cpu", "CPU", "CPU")):
        for lv, word in (("warn", "주의다"), ("stop", "위험이다")):
            r = _row(_load(3.1, o=[(key, name, "91", lv)]))
            assert r["sub"] == "부하는 안 넘었지만 %s가 %s" % (said, word)
            assert "비어" not in r["sub"]
    # 못 읽은 값만 있으면 평소 글이고, 줄은 위에 선다
    r = _row(_load(3.1, o=[("temp", "온도", "못 읽음", "off")]))
    assert r["sub"] == "20코어쯤 비어 있다" and r["o"] == ["온도 못 읽음"]
    assert _row(_load(3.1, o=[HOT, MEM]))["o"] == ["온도 91° 위험", "메모리 92% 주의"]


def test_row_without_a_value_gives_the_word_and_the_reason():
    stale = _load(51.6, o=[MEM], box="서버실")
    assert _row(stale, "wait") == {"name": "서버실 부하", "n": "재는 중", "cores": None, "lv": "", "sub": "값을 받는 중이다",
                                   "trend": "", "bar": None, "mark": None, "o": []}
    r = _row(stale, "lost")
    assert (r["n"], r["sub"], r["o"]) == ("못 읽음", "관제소에서 1분 넘게 답이 없다", [])
    r = _row(_fail(o=[MEM]), "fail")
    assert (r["n"], r["sub"], r["o"]) == ("못 읽음", "수집기 응답 없음, 마지막 값 03:41", ["메모리 92% 주의"])
    assert _row(None, "wait")["name"] == "부하"
    assert _row(None, "wait", "다른 까닭")["sub"] == "다른 까닭"


def test_row_uses_the_box_name_of_this_console():
    assert _row(_load(3.1, box="서버실"))["name"] == "서버실 부하"


def _reply(top, use=23.5, state="ready"):
    return {"state": state, "use": use, "top": top}


ISS = {"kind": "issue", "n": 2636, "t": '<b>"x', "cpu": 11.2}
FREE = {"kind": "free", "n": None, "t": "이슈 없는 세션", "cpu": 4.2}


def _users(reply, base=""):
    return _run("P.users(%s)" % json.dumps(reply), base)


def test_users_head_and_rows():
    got = _users(_reply([ISS, FREE]), "/watchdog")
    assert got == {"head": "둘이 15.4 / 전체 23.5코어", "rows": [
        {"href": "/watchdog/issues/2636", "n": 2636, "t": '<b>"x', "cpu": "11.2", "hot": True},
        {"href": "/watchdog/infra#cpu", "n": None, "t": "이슈 없는 세션", "cpu": "4.2", "hot": True}]}
    assert _users(_reply([ISS, FREE], use=None))["head"] == "둘이 15.4코어"
    one = dict(ISS, cpu=7.7)
    assert _users(_reply([one]))["head"] == "7.7 / 전체 23.5코어"
    assert _users(_reply([one], use=None))["head"] == "7.7코어"
    low = _users(_reply([dict(ISS, cpu=1.9)]))["rows"][0]
    assert (low["href"], low["cpu"], low["hot"]) == ("/issues/2636", "1.9", False)


def test_users_empty_and_not_ready():
    assert _users(_reply([])) == {"empty": "0.3코어 넘게 쓰는 이슈나 세션이 없다. 위 줄을 누르면 프로그램 이름까지 본다"}
    assert _users(_reply([], state="measuring")) is None
    assert _users({"state": "ready", "issues": {}}) is None      # `users=1` 을 모르는 옛 서버
    assert _users(None) is None


# ── 부하 띠(이슈 #20769) ──

@pytest.mark.parametrize("l, lv, held, c, on, w", [
    (9.8, "", False, "lllldddd", False, 0), (19.4, "", False, "llllllld", False, 0), (20.8, "", False, "llllllld", False, 0),
    (24.0, "", False, "llllllll", False, 0), (24.2, "warn", False, "llllllll", True, 1), (25.9, "warn", False, "llllllll", True, 1),
    (53.0, "warn", False, "llllllll", True, 8), (20.0, "", True, "llllllld", True, 0), (0.0, "", False, "lddddddd", False, 0)])
def test_strip_fills_eight_cells_on_a_ruler_that_ends_at_the_core_count(l, lv, held, c, on, w):
    got = _run("P.strip(%s, 'val', %s)" % (json.dumps(_load(l, lv=lv)), json.dumps(held)))
    assert got == {"c": c, "on": on, "stop": False, "w": w}


def test_strip_stop_level_and_the_three_states_without_a_value():
    assert _run("P.strip(%s, 'val', false).stop" % json.dumps(_load(30.0, lv="stop"))) is True
    got = _run("[P.strip(null, 'wait', false), P.strip(%s, 'fail', true), P.strip(null, 'lost', false), P.strip(null, 'none', false)]"
               % json.dumps(_fail()))
    blank = {"on": False, "stop": False, "w": 0}
    assert got == [{"c": "dddddddd", **blank}, {"c": "ll....ll", **blank}, {"c": "ll....ll", **blank}, None]


def test_seats_say_where_each_setting_stands():
    got = _run("['top', 'bot', 'both', 'topfab', 'all', 'fab', 'off'].map(function(m){var s = P.seats(m); return [s.top, s.bot, s.ring];})")
    assert got == [[True, False, False], [False, True, False], [True, True, False], [True, False, True], [True, True, True],
                   [False, False, True], [False, False, False]]


def test_tag_is_only_the_word_above_the_button():
    words = [None, {"t": "디스크", "lv": "warn"}, {"t": "온도", "lv": "stop"}, {"t": "못 읽음", "lv": "off"}, {"t": "부하 넘침", "lv": "warn"}]
    assert _run("%s.map(P.tag)" % json.dumps(words)) == ["", "디스크 주의", "온도 위험", "부하 못 읽음", "부하 넘침"]


def test_guide_starts_with_where_the_strip_stands():
    rest = " 타워 부하다. 여덟 칸이 다 차면 코어 24개가 다 일한다. 넘으면 칸이 이어져 두꺼워지고, 그 아랫줄이 차례를 기다리는 작업이다."
    got = _run("['top', 'bot', 'both', 'topfab', 'all', 'fab', 'off'].map(function(m){return P.guide(m, %s);})" % json.dumps(_load(3.1)))
    heads = ["맨 위 띠가", "맨 아래 띠가", "맨 위와 맨 아래 띠가", "맨 위 띠와 ＋ 둘레가", "맨 위와 맨 아래 띠, ＋ 둘레가"]
    assert got == [h + rest for h in heads] + ["", ""]


def test_guide_without_a_core_count_drops_the_number():
    assert _run("P.guide('top', null)") == ("맨 위 띠가 부하다. 여덟 칸이 다 차면 코어가 다 일한다. 넘으면 칸이 이어져 두꺼워지고, "
                                           "그 아랫줄이 차례를 기다리는 작업이다.")
