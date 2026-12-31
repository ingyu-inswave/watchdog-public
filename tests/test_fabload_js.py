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
        True, ["boxes", "guide", "layout", "over", "pcs", "phase", "places", "ring", "row", "say", "sayAll", "seats", "strip", "tag", "users",
               "word", "zone"]]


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


# ── PC 여럿의 띠(이슈 #20848) — 시안 `specs/2026-12-30-load-layers-20848-mockups/decisions.md` 4·5·7절 ──

def _pc(n, l, c=8, s=1, lv=None, o=(), **more):
    """답의 `load.pcs[]` 한 줄. `s=0` 이면 띠에 안 선다."""
    out = {"n": n, "l": l, "c": c, "lv": ("warn" if l and c and l > c else "") if lv is None else lv, "o": [list(x) for x in o], **more}
    if s:
        out["s"] = 1
    return out


def _gone(n, why="PC 가 답이 없다 — 마지막 닿음 09:12", **more):
    return {"n": n, "why": why, "s": 1, **more}


def _many(l=9.8, *pcs, **kw):
    return dict(_load(l, **kw), pcs=list(pcs) or [_pc("lg", 0.4)])


def _boxes(load, ph="val", form="side"):
    return _run("P.boxes(%s, %s, %s)" % (json.dumps(load), json.dumps(ph), json.dumps(form)))


def test_boxes_puts_the_console_pc_first_and_takes_only_standing_pcs():
    load = _many(9.8, _pc("lg", 0.4), _pc("세션", 1.0, s=0), _pc("x1", 14.2, 12))
    got = _boxes(load)
    assert got == [{"n": "타워", "l": 9.8, "c": 24, "lv": "", "ph": ""}, {"n": "lg", "l": 0.4, "c": 8, "lv": "", "ph": ""},
                   {"n": "x1", "l": 14.2, "c": 12, "lv": "warn", "ph": ""}]
    assert _boxes(load, form="lay") == got
    for form in ("one", "", None):
        assert [b["n"] for b in _boxes(load, form=form)] == ["타워"]
    assert [b["n"] for b in _boxes(dict(_load(3.1), pcs=[{"n": "w1", "l": 1.0, "c": 8, "lv": "", "o": []}]))] == ["타워"]      # 옛 서버
    assert _boxes(load, "none") == []


def test_boxes_marks_the_unread_and_the_measuring():
    load = _many(9.8, _gone("lg"), _pc("x1", None), _pc("x2", 3.1, None))
    assert [b["ph"] for b in _boxes(load)] == ["", "fail", "fail", "fail"]
    assert [b["ph"] for b in _boxes(load, "lost")] == ["fail"] * 4
    assert [b["ph"] for b in _boxes(load, "wait")] == ["wait"] * 4
    assert [b["ph"] for b in _boxes(dict(_fail(), pcs=[_pc("lg", 0.4)]), "fail")] == ["fail", ""]      # 타워만 못 읽었다
    assert [b["ph"] for b in _boxes(dict(_fail("재는 중", "x"), pcs=[_pc("lg", 0.4)]), "fail")] == ["wait", ""]
    assert _boxes(None, "wait") == [{"n": "", "lv": "", "ph": "wait"}]


def test_zone_has_fewer_cells_as_the_pcs_grow():
    got = _run("[1, 2, 3, 4, 5, 8, 9].map(P.zone)")
    assert [(z["n"], z["g"]) for z in got] == [(4, 28), (4, 28), (4, 28), (3, 28), (2, 28), (2, 28), (1, 12)]


def _names_of(k):
    return ["lg", "x1", "x2", "x3", "x4", "x5", "x6", "x7"][:k - 1]


def _layout(k, form="side", held=False, loads=None, tower=9.8, ph="val"):
    pcs = [_pc(n, (loads or {}).get(n, 0.4)) for n in _names_of(k)]
    return _run("P.layout(P.boxes(%s, '%s', '%s'), '%s', %s)" % (json.dumps(_many(tower, *pcs)), ph, form, form, json.dumps(held)))


def _width(seg, total=384):
    return round(total - seg["l"][0] * total / 100 - seg["l"][1] - seg["r"][0] * total / 100 - seg["r"][1], 1)


@pytest.mark.parametrize("k, n, width", [(2, 4, 178), (3, 4, 109.3), (4, 3, 75), (5, 2, 54.4), (9, 1, 32)])
def test_side_by_side_gives_every_pc_the_same_width_with_the_console_pc_at_the_right(k, n, width):
    g = _layout(k)
    assert [s["i"] for s in g["S"]] == list(range(1, k)) + [0]
    assert [s["n"] for s in g["S"]] == [n] * k and [len(s["c"]) for s in g["S"]] == [n] * k
    if k == 9:
        width = round((384 - 12 * 8) / 9, 1)
    assert [_width(s) for s in g["S"]] == [width] * k
    assert [(s["y"], s["t"], s["oy"], s["oh"], s["uh"]) for s in g["S"]] == [(0, 2, 0, 4, 6)] * k
    gap = 12 if k > 8 else 28
    assert [z["x"] for z in g["Z"]] == [[pytest.approx(100 * i / k), pytest.approx(gap * (i / k - .5) - 1)] for i in range(1, k)]
    assert [(z["y"], z["h"]) for z in g["Z"]] == [(0, 6)] * (k - 1)
    assert g["key"] == "side" + ",".join([str(n)] * k)


def test_side_by_side_fills_each_zone_by_its_own_cores():
    g = _layout(3, loads={"lg": 14.2, "x1": 7.9}, tower=23.6)
    assert [(s["i"], s["c"], s["on"], s["w"]) for s in g["S"]] == [(1, "llll", True, 4), (2, "llll", False, 0), (0, "llll", False, 0)]
    low = _layout(2, loads={"lg": 0.4})
    assert [(s["c"], s["on"], s["un"]) for s in low["S"]] == [("lddd", False, False), ("lldd", False, False)]


def test_side_by_side_draws_unread_and_measuring_zones():
    bs = "P.boxes(%s, 'val', 'side')" % json.dumps(_many(94.0, _gone("lg")))
    g = _run("P.layout(%s, 'side', true)" % bs)
    lg, tower = g["S"]
    assert (lg["c"], lg["un"], lg["on"], lg["w"], lg["uh"]) == ("dddd", True, False, 0, 6)
    assert (tower["on"], tower["w"], tower["un"]) == (True, 4, False)
    wait = _layout(2, ph="wait")
    assert [(s["c"], s["un"], s["on"]) for s in wait["S"]] == [("dddd", False, False)] * 2
    lost = _layout(2, ph="lost", tower=94.0, held=True)
    assert [(s["un"], s["on"]) for s in lost["S"]] == [(True, False)] * 2


def test_holding_and_stop_stay_on_their_own_pc():
    g = _layout(2, held=True)
    assert [(s["i"], s["on"], s["w"]) for s in g["S"]] == [(1, False, 0), (0, True, 0)]      # 붙듦은 관제소 PC 만
    g = _run("P.layout(P.boxes(%s, 'val', 'side'), 'side', false)" % json.dumps(_many(9.8, _pc("lg", 9.0, lv="stop"))))
    assert [(s["on"], s["stop"]) for s in g["S"]] == [(True, True), (False, False)]


@pytest.mark.parametrize("tower, lg, a, b", [
    (94.0, 0.4, (True, 3, 0), (False, 2, 4)),       # 타워만
    (9.8, 14.2, (False, 2, 0), (True, 3, 3)),       # lg 만
    (94.0, 14.2, (True, 2.5, 0), (True, 2.5, 3.5)),  # 둘 다
    (9.8, 0.4, (False, 2, 0), (False, 2, 4))])      # 여유
def test_layers_thicken_the_one_that_is_over(tower, lg, a, b):
    g = _layout(2, "lay", loads={"lg": lg}, tower=tower)
    top, low = g["S"]
    assert (top["i"], top["n"], top["y"], top["t"], top["oy"]) == (0, 8, 0, 2, 0)
    assert (low["i"], low["n"], low["y"], low["t"]) == (1, 8, 4, 2)
    assert (top["on"], top["oh"], top["oy"]) == a and (low["on"], low["oh"], low["oy"]) == b
    assert top["w"] == low["w"] == 0 and (top["uh"], low["uh"]) == (2, 2)
    assert g["Z"] == [] and _width(top) == _width(low) == 384


def test_layers_split_the_lower_one_from_three_pcs():
    g = _layout(3, "lay", loads={"x1": 14.2})
    top, a, b = g["S"]
    assert [s["i"] for s in g["S"]] == [0, 1, 2] and top["n"] == 8 and [a["n"], b["n"]] == [4, 4]
    assert [_width(a), _width(b)] == [178, 178] and _width(top) == 384
    assert [(z["y"], z["h"]) for z in g["Z"]] == [(3.5, 2.5)] and g["key"] == "lay8,4,4"


def test_say_all_reads_every_pc_then_the_other_troubles_of_the_console_pc():
    def s(load, ph="val", form="side"):
        return _run("P.sayAll(%s, '%s', '%s')" % (json.dumps(load), ph, form))

    load = _many(94.0, _pc("lg", 0.4))
    assert s(load) == "타워 부하 94.0, 24코어, 주의, 작업 70개쯤이 기다린다. lg 부하 0.4, 8코어"
    assert s(load, form="lay") == s(load)
    assert s(_many(9.8, _gone("lg"), _pc("x1", 3.1, None), o=[MEM])) == (
        "타워 부하 9.8, 24코어. lg 부하 못 읽음. x1 부하 3.1, 코어 수 못 읽음. 메모리 92% 주의")
    assert s(load, "wait") == "타워 부하 재는 중. lg 부하 재는 중"
    assert s(_many(94.0, _pc("x2", 3.1, None), o=[MEM]), "lost") == "타워 부하 못 읽음. x2 부하 못 읽음"
    assert s(dict(_fail(o=[MEM]), pcs=[_pc("lg", 14.2)]), "fail") == (
        "타워 부하 못 읽음. lg 부하 14.2, 8코어, 주의, 작업 7개쯤이 기다린다. 메모리 92% 주의")
    # 한 대면 지금 띠의 이름과 같다
    for one, ph, form in ((load, "val", "one"), (_load(51.6, o=[MEM]), "val", "side"), (_fail(o=[MEM]), "fail", "side")):
        assert s(one, ph, form) == "타워 " + _run("P.say(%s, '%s')" % (json.dumps(one), ph))
    assert s(None, "lost") == "부하 못 읽음" and s(load, "none") == ""


def _places(load, mode="top", form="side", ph="val"):
    return _run("P.places(%s, '%s', '%s', '%s')" % (json.dumps(load), ph, mode, form))


def test_places_say_where_each_pc_stands_side_by_side():
    assert _places(_many(9.8, _pc("lg", 0.4))) == ["띠의 오른쪽, 한 칸 6코어", "띠의 왼쪽, 한 칸 2코어"]
    three = _many(9.8, _pc("lg", 0.4), _pc("x1", 1.0, 12))
    assert _places(three, "bot") == ["띠의 오른쪽, 한 칸 6코어", "띠의 왼쪽, 한 칸 2코어", "띠의 가운데, 한 칸 3코어"]
    four = _many(9.8, _pc("lg", 0.4), _pc("x1", 1.0, 12), _pc("x2", 1.0, 16))
    assert _places(four, "both") == ["띠의 오른쪽 끝, 한 칸 8코어", "띠의 왼쪽에서 1번째, 한 칸 2.7코어쯤",
                                     "띠의 왼쪽에서 2번째, 한 칸 4코어", "띠의 왼쪽에서 3번째, 한 칸 5.3코어쯤"]


def test_places_say_the_layer_and_the_ring():
    two = _many(94.0, _pc("lg", 0.4))
    assert _places(two, "top", "lay") == ["띠의 위 겹, 한 칸 3코어", "띠의 아래 겹, 한 칸 1코어"]
    three = _many(9.8, _pc("lg", 0.4), _pc("x1", 1.0, 12))
    assert _places(three, "top", "lay")[1:] == ["띠의 아래 겹의 왼쪽, 한 칸 2코어", "띠의 아래 겹의 오른쪽, 한 칸 3코어"]
    five = _many(9.8, _pc("lg", 0.4), _pc("x1", 1.0, 12), _pc("x2", 1.0, 16), _pc("x3", 1.0, 16))
    assert _places(five, "top", "lay")[1] == "띠의 아래 겹의 왼쪽에서 1번째, 한 칸 2.7코어쯤"      # 아래 겹 넷은 세 칸씩
    for mode in ("topfab", "all"):
        assert _places(two, mode) == ["띠의 오른쪽과 ＋ 둘레, 한 칸 6코어", "띠의 왼쪽, 한 칸 2코어"]


def test_places_of_an_unread_pc_and_without_a_core_count():
    load = _many(9.8, _gone("lg"), _pc("x1", None))
    assert _places(load)[1:] == ["띠의 왼쪽, 빗금은 못 읽었다는 뜻이다", "띠의 가운데, 빗금은 못 읽었다는 뜻이다"]
    assert _places(load, "all", ph="lost")[0] == "띠의 오른쪽, 빗금은 못 읽었다는 뜻이다"      # 못 읽은 타워는 고리를 말하지 않는다
    # 재는 중에는 코어를 알면 한 칸 글까지, 모르면 자리만
    assert _places(load, ph="wait") == ["띠의 오른쪽, 한 칸 6코어", "띠의 왼쪽", "띠의 가운데, 한 칸 2코어"]
    assert _places(dict(_fail("재는 중", "x"), pcs=[_pc("lg", 0.4)]), ph="fail") == ["띠의 오른쪽", "띠의 왼쪽, 한 칸 2코어"]


def test_places_are_empty_without_a_strip_or_with_one_pc():
    load = _many(9.8, _pc("lg", 0.4))
    assert _places(load, "fab") == _places(load, "off") == _places(load, form="one") == []
    assert _places(_load(3.1)) == [] and _places(load, ph="none") == []


def test_guide_tells_the_zones_of_several_pcs():
    def g(mode, load, form="side", ph="val"):
        return _run("P.guide('%s', %s, '%s', '%s')" % (mode, json.dumps(load), form, ph))

    two, three = _many(9.8, _pc("lg", 0.4)), _many(9.8, _pc("lg", 0.4), _pc("x1", 1.0))
    tail = " 칸이 다 차면 그 PC 의 코어가 다 일하고, 넘으면 이어져 두꺼워진다. 빗금은 못 읽은 PC 다."
    assert g("top", two) == "맨 위 띠는 PC 마다 한 구역이다. 왼쪽이 lg, 오른쪽이 타워 부하다." + tail
    assert g("top", three) == "맨 위 띠는 PC 마다 한 구역이다. 왼쪽부터 lg, x1, 타워 부하다." + tail
    assert g("top", two, "lay") == "맨 위 띠는 PC 마다 한 겹이다. 위가 타워, 아래가 lg 부하다." + tail
    assert g("top", three, "lay") == "맨 위 띠는 PC 마다 한 겹이다. 위가 타워, 아래는 왼쪽부터 lg, x1 부하다." + tail
    assert g("bot", two).startswith("맨 아래 띠는 PC 마다")
    assert g("both", two).startswith("맨 위와 맨 아래 띠는 PC 마다")
    ring = " ＋ 둘레는 타워만 말한다."
    assert g("topfab", two) == g("top", two) + ring
    assert g("all", two) == g("both", two) + ring
    assert g("fab", two) == g("off", two) == ""
    assert g("top", two, ph="lost") == g("top", two) and g("top", two, ph="wait") == g("top", two)
    # 한 대면 #20769 의 글 그대로
    old = _run("P.guide('topfab', %s)" % json.dumps(two))
    assert g("topfab", two, "one") == old and "여덟 칸" in old
    assert g("top", _load(3.1)) == _run("P.guide('top', %s)" % json.dumps(_load(3.1)))


def test_phone_rows_of_a_test_only_pc_end_with_the_free_cores():
    def rows(*pcs, ph="val"):
        return _run("P.pcs(%s, '%s')" % (json.dumps({"pcs": list(pcs)}), ph))

    mem, disk = ["메모리", "50%", ""], ["디스크", "96%", "stop"]
    a, b, c, d = rows(_pc("lg", 0.4, o=[mem], run=1), _pc("lg2", 1.0, o=[mem, disk], run=1), _pc("lg3", 14.2, o=[], run=1),
                      _pc("lg4", 8.0, o=[["디스크", "못 읽음", ""]], run=1))
    assert a["sub"] == "7코어쯤 비어 있다 · 무거운 시험만 받는 PC" and "out" not in a
    assert b["sub"] == "디스크 96% 위험 · 7코어쯤 비어 있다 · 무거운 시험만 받는 PC" and b["slv"] == "stop"
    assert c["sub"] == "작업 7개쯤이 차례를 기다린다 · 무거운 시험만 받는 PC"
    assert d["sub"] == "디스크 못 읽음 · 빈 코어가 거의 없다 · 무거운 시험만 받는 PC"      # 못 읽은 값은 정상처럼 빠지지 않는다
    # 부하나 코어가 없으면 지금 글 그대로
    n, m = rows(_pc("lg", None, o=[mem], run=1), _pc("lg", 3.1, None, o=[mem], run=1))
    assert (n["n"], n["sub"]) == ("못 읽음", "메모리 50%") and (m["n"], m["sub"]) == ("3.1", "메모리 50%")
    assert rows(_pc("lg", 0.4, o=[mem]))[0]["sub"] == "메모리 50%"
    assert rows(_gone("lg", run=1))[0]["sub"] == "PC 가 답이 없다 — 마지막 닿음 09:12"


def test_phone_row_of_a_taken_out_pc_says_why():
    def rows(ph):
        return _run("P.pcs({pcs:[{n:'lg', why:'빼 둠 — 18:00 까지', out:1, run:1}]}, '%s')" % ph)

    assert rows("val") == [{"key": "lg", "name": "lg", "n": "빼 둠 — 18:00 까지", "c": "", "w": "", "lv": "", "bar": None, "mark": None,
                            "sub": "일을 안 받아 띠에 서지 않는다", "slv": "", "out": True}]
    assert rows("lost")[0]["n"] == "못 읽음" and "out" not in rows("lost")[0]      # 묵은 답으로는 말하지 않는다
