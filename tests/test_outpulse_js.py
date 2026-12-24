"""web/outpulse.js 순수 부분과 손맛 상수(이슈 #20699). node 위 빈 창에서 `window.wdOutPulse.pure` 만 부른다.
받기·목록 갈림·거르기·움직임은 사본 콘솔에서 잰다(`tests/live/row-tokens.mjs`)."""
import json

import flow
import flow_view as fv
import pulse_view as pv
import ui
from test_flow_page import _issue, _rows
from test_sessionchat_js import _node

FULL = 7000


def _run(body, **values):
    given = "".join(f"var {k} = {json.dumps(v)};\n" for k, v in values.items())
    return _node("var window = {};\n" + str(ui.OUTPULSE_JS) + "\nvar P = window.wdOutPulse.pure;\n" + given
                 + "console.log(JSON.stringify((function(){" + body + "})()));")


def test_loads_without_a_document():
    assert _run("return Object.keys(P).sort();") == ["height", "step", "sum", "unit"]


def test_unit_and_height_match_python():
    """처음 그린 글과 5초 뒤 고쳐 쓴 글이 같은 값에서 갈리면 숫자가 까닭 없이 한 번 튄다. 딱 절반인 값과 단위가 바뀌는 값을 넣는다."""
    ns = [0, 1, 7, 99, 950, 999, 1000, 1049, 1050, 1149, 1150, 1250, 1350, 8650, 8749, 8750, 9949, 9950, 9999, 10000,
          10050, 43210, 99949, 99950, 129247, 182340, 281950, 500050, 999949, 999950, 999999, 1000000, 1004999, 1005000, 1015000,
          1204388, 1995000, 9995000, 12345678, 123456789]
    assert len(ns) == 40
    got = _run("return ns.map(function(n){ return [P.unit(n), P.height(n, 7000), P.height(n, 20000)]; });", ns=ns)
    assert got == [[pv.unit(n), pv.height(n, FULL), pv.height(n, pv.TOTAL_FULL)] for n in ns]
    assert pv.ROW_FULL == FULL


def test_step_first_value_is_still():
    assert _run("return [P.step(null, {key: 'a', round: 900}), P.step(undefined, {key: 'a', round: 0}),"
                " P.step({key: 'a', round: null}, {key: 'a', round: 900})];") == [
        {"from": 900, "to": 900, "plus": 0}, {"from": 0, "to": 0, "plus": 0}, {"from": 900, "to": 900, "plus": 0}]


def test_step_counts_up_by_the_difference():
    assert _run("return [P.step({key: 'a', round: 900}, {key: 'a', round: 2600}), P.step({key: 'a', round: 900}, {key: 'a', round: 900})];") == [
        {"from": 900, "to": 2600, "plus": 1700}, {"from": 900, "to": 900, "plus": 0}]


def test_step_never_goes_back():
    """목록과 5초 답은 따로 오니 늦게 닿은 옛 값이 있다. 못 읽은 답(None)도 아는 값을 지우지 않는다."""
    assert _run("return [P.step({key: 'a', round: 2600}, {key: 'a', round: 900}), P.step({key: 'a', round: 2600}, {key: 'a', round: null})];") == [
        {"from": 2600, "to": 2600, "plus": 0}] * 2


def test_step_new_round_key_starts_fresh():
    assert _run("return P.step({key: 's-old', round: 90000}, {key: 's-new', round: 1200});") == {"from": 1200, "to": 1200, "plus": 0}


def test_sum_of_visible():
    a, b = [0] * 9 + [100], [5] * 10
    got = _run("return [P.sum([{round: 1000, bars: a}, {round: 250, bars: b}, {round: null, bars: null}]), P.sum([]),"
               " P.sum([{round: 1000, bars: a}, {round: 250}])];", a=a, b=b)
    assert got[0] == {"n": 1250, "bars": [5] * 9 + [105]}
    assert got[1] == {"n": 0, "bars": None}
    assert got[2] == {"n": 1250, "bars": None}                    # 막대를 모르는 줄이 섞이면 막대의 합도 모른다


def test_feel_constants():
    k = _node("var window = {};\n" + ui.FEEL_JS + "\nconsole.log(JSON.stringify(window.esqFeel.K));")
    assert (k["tkCount"], k["tkPlus"], k["tkBar"], k["tkEase"]) == (1200, 2600, 600, [0.05, 0.7, 0.1, 1])


def test_issues_page_inlines_script_after_the_list(monkeypatch):
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [], ""))
    h = fv.render_page("TOK")
    assert h.count(ui.OUTPULSE_JS) == 1
    assert h.index('data-pane="list"') < h.index(ui.ISSUELOAD_JS) < h.index(ui.OUTPULSE_JS)
    assert "fetch('/issues/pulse'" in h
