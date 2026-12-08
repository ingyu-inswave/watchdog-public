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


def test_pick_opens_the_last_tab_or_closes():
    assert _call("P.pick('','','')", "P.pick(undefined,'',null)", "P.pick('','','box')", "P.pick('','','gone')", "P.pick('ops','','box')",
                 "P.pick('ops','me','me')", "P.pick('me','me','me')", "P.pick(undefined,'box','box')") == ["me", "me", "box", "me", "ops", "ops", "", ""]


def test_arrows_go_round():
    assert _call("P.beside('me','ArrowRight')", "P.beside('box','ArrowRight')", "P.beside('me','ArrowLeft')", "P.beside('ops','ArrowLeft')",
                 "P.beside('ops','Enter')") == ["ops", "me", "box", "me", ""]


def test_tier_by_width():
    widths = {1920: 0, 1680: 0, 1679: 1, 1600: 1, 1440: 1, 1439: 2, 1280: 2, 1279: 3, 1180: 3, 1179: 4, 1024: 4, 1023: 5, 768: 5, 767: 9, 390: 9}
    assert dict(zip(widths, _call(*(f"P.tier({w})" for w in widths)))) == widths


def test_stamp_is_the_browser_clock():
    assert _run("return P.stamp(new Date(1796707000000));") == {"time": "14:16", "date": "12-08 (화)", "full": "2026-12-08 (화) 14:16"}
    assert _run("return P.stamp(new Date(1796707000000)).time;", tz="UTC") == "05:16"
