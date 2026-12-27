"""web/statusbar.js 순수 부분(이슈 #20109) — 답 읽기, 물음 차례, 조각 견주기, 탭 고르기, 덜어 내는 단계, 시계. node 위 최소 가짜 창으로
`window.wdDesk.bar.pure` 만 부른다(test_desk_js.py 와 같은 방식). DOM 연결은 tests/live/statusbar.mjs 가 잰다. node 가 없으면 건너뛴다."""
import json
import os
import shutil
import subprocess

import pytest

import ui


def _run(body, tz="Asia/Seoul"):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — statusbar.js 동작 검사를 건너뛴다")
    js = "var window = {};\n" + str(ui.STATUSBAR_JS) + "\nvar P = window.wdDesk.bar.pure;\nconsole.log(JSON.stringify((function(){" + body + "})()));"
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30, env={**os.environ, "TZ": tz})
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _call(*exprs):
    return _run("return [" + ",".join(exprs) + "];")


def test_loads_next_to_the_shell_object():
    """desk.js 가 먼저 세운 `wdDesk` 를 덮지 않는다."""
    assert _run("return true;") is True
    assert "window.wdDesk=window.wdDesk||{}" in ui.STATUSBAR_JS and "window.wdDesk=window.wdDesk||{}" in ui.DESK_JS


def test_parse_takes_only_the_contract():
    good = {"at": 5.5, "line": {"dec": "<a>"}, "pane": {"key": "ops", "html": "<div>"}}
    got = _call(*(f"P.parse({json.dumps(t)})" for t in (
        json.dumps(good), json.dumps({**good, "pane": None}), json.dumps({**good, "pane": {"key": "x", "html": ""}}),
        json.dumps({**good, "pane": {"key": "me"}}), "<!doctype html>", "null", '{"at":1}', '{"at":"1","line":{}}', "")))
    assert got == [good, {**good, "pane": None}, {**good, "pane": None}, {**good, "pane": None}, None, None, None, None, None]


def test_parse_passes_the_issue_numbers_through():
    """탭의 「답할 것」(이슈 #20088) — 빈 목록, 못 읽음(null), 낱말 없음을 뭉개지 않는다. 배열일 때만 쓰는 것은 `take` 다."""
    ways = ({"asks": [3, 9]}, {"asks": []}, {"asks": None}, {})
    got = _call(*(f"P.parse({json.dumps(json.dumps({'at': 1, 'line': {}, **x}))})" for x in ways))
    assert got == [{"at": 1, "line": {}, "pane": None, **x} for x in ways]


def test_parse_passes_the_turns_through():
    """뒤 대화의 신호(이슈 #20156 판 2) — 지도, 못 지음(null), 낱말 없음을 그대로 넘긴다. 객체일 때만 쓰는 것은 `take` 다."""
    t = {"12": {"sid": "abcdefgh", "state": "run", "n": 3}}
    ways = ({"turns": t}, {"turns": {}}, {"turns": None}, {})
    got = _call(*(f"P.parse({json.dumps(json.dumps({'at': 1, 'line': {}, **x}))})" for x in ways))
    assert got == [{"at": 1, "line": {}, "pane": None, **x} for x in ways]


def test_late_answers_lose_and_two_misses_in_a_row_count():
    def play(*steps):
        return _run("var st={n:0,seen:0,miss:0}, out=[];" + json.dumps(steps)
                    + ".forEach(function(s){ out.push([P.settle(st,s[0],s[1]), st.seen, st.miss]); }); return out;")
    assert play([1, True], [3, True], [2, True]) == [[True, 1, 0], [True, 3, 0], [False, 3, 0]]          # 겹친 물음의 늦은 답
    assert play([1, True], [2, False], [3, False]) == [[True, 1, 0], [False, 1, 1], [False, 1, 2]]
    assert play([1, True], [2, False], [3, True], [4, False]) == [[True, 1, 0], [False, 1, 1], [True, 3, 0], [False, 3, 1]]
    assert play([2, True], [1, False]) == [[True, 2, 0], [False, 2, 0]]                                   # 새 답 뒤에 온 옛 실패
    assert play([2, False], [1, True]) == [[False, 0, 1], [True, 1, 0]]                                   # 새 물음은 졌어도 앞 답은 쓴다


def test_due_is_five_seconds_from_the_last_ask_and_one_for_news():
    assert _call("P.due(1000,1000,false)", "P.due(3000,1000,false)", "P.due(9000,1000,false)", "P.due(1200,1000,true)", "P.due(2500,1000,true)",
                 "P.due(1000,90000,false)") == [5000, 3000, 0, 800, 0, 5000]      # 끝은 시계가 뒤로 간 때


def test_changed_names_only_the_fragments_that_differ():
    held = {"dec": "<a>1</a>", "acct": "<a>x</a>"}
    line = {"dec": "<a>1</a>", "turn": "<a>2</a>", "sink": "", "acct": "", "cpu": None}
    keys = ["dec", "turn", "sink", "acct", "cpu", "mem"]
    assert _call(f"P.changed({json.dumps(held)},{json.dumps(line)},{json.dumps(keys)})") == [["turn", "acct"]]


def test_the_other_pcs_cell_goes_when_the_answer_no_longer_has_it():
    keys = ["dec", "pcs"]
    held = {"dec": "<a>1</a>", "pcs": "<span>w1</span>"}
    assert _call(f"P.changed({json.dumps(held)},{{}},{json.dumps(keys)})", f"P.changed({{}},{{}},{json.dumps(keys)})") == [["pcs"], []]


def test_pick_opens_the_last_tab_or_closes():
    assert _call("P.pick('','','')", "P.pick(undefined,'',null)", "P.pick('','','box')", "P.pick('','','gone')", "P.pick('ops','','box')",
                 "P.pick('ops','me','me')", "P.pick('me','me','me')", "P.pick(undefined,'box','box')") == ["me", "me", "box", "me", "ops", "ops", "", ""]


def test_arrows_go_round():
    assert _call("P.beside('me','ArrowRight')", "P.beside('box','ArrowRight')", "P.beside('me','ArrowLeft')", "P.beside('ops','ArrowLeft')",
                 "P.beside('ops','Enter')") == ["ops", "me", "box", "me", ""]


def test_tier_by_width():
    widths = {1920: 0, 1680: 0, 1679: 1, 1600: 1, 1440: 1, 1439: 2, 1280: 2, 1279: 3, 1180: 3, 1179: 4, 1024: 4, 1023: 5, 768: 5, 767: 9, 390: 9}
    assert dict(zip(widths, _call(*(f"P.tier({w})" for w in widths)))) == widths


def test_sec_cell_keeps_its_pressed_look_through_new_lines():
    """조수 창이 열린 동안(이슈 #20243 판단 54) 받은 줄로 칸을 갈아도 눌린 꼴이 남는다 — 받은 조각은 `take` 가 늘 `mark` 를 거쳐 칸에 쓴다.
    보이는 글(이름·수)과 접근 이름은 그대로이고, 닫혀 있으면 안 눌린 꼴이다."""
    import statusbar
    v = {"see": 2, "temps": [1], "busy": False}
    html = statusbar._c_sec(v, 0, None)
    on, off = _call(f"P.mark({json.dumps(html)}, true)", f"P.mark({json.dumps(html)}, false)")
    head_on, head_off = on[:on.index(">") + 1], off[:off.index(">") + 1]
    assert 'aria-pressed="true"' in head_on and "sb-front" in head_on
    assert head_on.replace(' aria-pressed="true"', "").replace(" sb-front", "") == html[:html.index(">") + 1]   # 접근 이름·풍선은 그대로
    assert on[len(head_on):] == html[html.index(">") + 1:]                             # 속(이름·수·화살표)은 그대로
    assert 'aria-pressed="false"' in head_off and "sb-front" not in head_off and off.replace(' aria-pressed="false"', "") == html
    twice = _run(f"return P.mark(P.mark({json.dumps(html)}, true), true);")
    assert twice.count("aria-pressed") == 1 and twice.count("sb-front") == 1
    assert "sb-front" not in _run(f"return P.mark(P.mark({json.dumps(html)}, true), false);")
    assert _call("P.mark('', true)", "P.mark('<b>x</b>', true)") == ["", "<b>x</b>"]
    # 받은 줄은 조수 칸만 이것을 거친다(보는 저장소 칸은 잠시 보기 글 — 아래 시험)
    assert "cell(k, k==='sec'?mark(r.line[k], secTo):k==='scope'?" in ui.STATUSBAR_JS


def test_scope_cell_says_this_screen_only_during_a_peek():
    """잠시 보기(이슈 #20179 판 4 작업 8, 판단 81) — 앞 칸 문서가 `data-peek` 를 들면 보는 저장소 칸 이름 뒤에 「· 이 화면만 X」, 읽는 이름·풍선도
    같이. 숫자(「다른 n」·빨간 줄)는 기억한 값 그대로 남는다(판단 47). 이름이 비면 그대로다."""
    import statusbar
    html = statusbar._c_scope({"name": "관제소", "other": 2, "red": ["EdgeSquare 문제 1"]}, 0, None)
    on = _run(f"return P.peekMark({json.dumps(html)}, 'Edge<S>');")
    body = on[on.index(">") + 1:]
    assert body.startswith('<span class="msr" aria-hidden="true">source</span><span class="sb-lb">관제소</span>'
                           '<span class="sb-sub">·</span><b class="sb-n sb-pk">이 화면만 Edge&lt;S&gt;</b>')
    assert "다른 2" in body and "EdgeSquare 문제 1" in body
    assert on[:on.index(">")].count("보는 저장소 관제소 · 이 화면만 Edge&lt;S&gt; · 다른 저장소 2") == 3
    plain = statusbar._c_scope({"name": "전체", "other": None, "red": []}, 0, None)
    assert "보는 저장소 전체 · 이 화면만 EdgeSquare — 결정" in _run(f"return P.peekMark({json.dumps(plain)}, 'EdgeSquare');")
    assert _call(f"P.peekMark({json.dumps(html)}, '')") == [html]
    # 받은 줄의 보는 저장소 칸은 늘 이것을 거친다
    assert "k==='scope'?peekMark(r.line[k], peekHeld)" in ui.STATUSBAR_JS


def test_sec_cell_press_goes_through_the_one_rule():
    """표시줄 칸 누름은 칸 줄 끝 단추와 같은 규칙 하나(`wdSec.press('bar')`, 결정 10)이고, 표시줄 판이 열리면 조수 고르기 판은 닫힌다."""
    js = ui.STATUSBAR_JS
    assert "S.press('bar', s)" in js and "e.target.closest('[data-c=\"sec\"]')" in js
    assert js.count("secShut();") == 2 and "S.close()" in js


def test_stamp_is_the_browser_clock():
    assert _run("return P.stamp(new Date(1796707000000));") == {"time": "14:16", "date": "12-08 (화)", "full": "2026-12-08 (화) 14:16"}
    assert _run("return P.stamp(new Date(1796707000000)).time;", tz="UTC") == "05:16"
