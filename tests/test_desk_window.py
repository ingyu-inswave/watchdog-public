"""데스크톱 창 설정(이슈 #20433) — 카드 자리와 저장 계약, 「지금 이 창」 줄과 전환(`web/deskset.js`). 셸 판정은 `test_desk.py` 가 잰다."""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import defaults  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from test_popout import _node  # noqa: E402


@pytest.fixture(autouse=True)
def _factory():
    ui.set_desk_window("tabs")
    yield
    ui.set_desk_window("tabs")


def _saved():
    conn = tracker.connect()
    try:
        return [r[0] for r in conn.execute("SELECT value FROM setting WHERE key='desk.window'")]
    finally:
        conn.close()


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def test_spec():
    s = defaults.spec("desk.window")
    assert (s.group, s.kind, s.default, s.scope) == ("desk", "select", "tabs", "team")
    assert [v for v, _l in s.options] == ["tabs", "single"]
    assert "MDI" in s.options[0][1] and "SDI" in s.options[1][1]


def test_card_stands_outside_the_save_form():
    html = settings_page.render_page("T")
    i = html.index('id="sec-desk"')
    card = html[i:html.index("<script>", i)]
    assert html.index('id="sec-menu"') < i < html.index('id="sec-g-view"') < html.index('<form class="set-form"')
    assert re.search(r'<select [^>]*name="desk_window"[^>]*data-fresh-ignore', card) and "저장</button>" not in card
    assert 'id="desk-now" hidden' in card                          # 스크립트가 없으면 빈 줄이 안 선다
    assert "set-desk_window" not in html[html.index('<form class="set-form"'):]


def test_live_save_and_full_form_leaves_it():
    """바로 남기기만 쓴다 — 전체 폼에 실려 와도 이 화면을 열 때의 값으로 덮지 않는다(「보기」와 같은 계약)."""
    assert settings_page.handle_save(_f(_live="1", desk_window="single"))[0] == 204
    assert _saved() == ["single"] and ui.desk_window() == "single"
    settings_page.handle_save(_f(_form="settings", desk_window="tabs"))
    assert _saved() == ["single"] and ui.desk_window() == "single"
    assert settings_page.handle_save(_f(_live="1", desk_window="mdi"))[0] == 400
    assert _saved() == ["single"]


_RIG = """
var C = %s, log = [], on = {};
var b = {textContent: ''}, why = {textContent: ''};
var row = {hidden: true, querySelector: function(q){ return q === 'b' ? b : why; }};
var s = {value: '', options: ['tabs', 'single'].map(function(v){ return {value: v, defaultSelected: v === C.set}; }),
  addEventListener: function(k, f){ on[k] = f; }};
var card = {querySelector: function(){ return s; }};
var form = {getAttribute: function(){ return '/settings/save'; }};
global.document = {getElementById: function(id){ return id === 'sec-desk' ? card : row; }, body: {classList: {contains: function(){ return !!C.pop; }}},
  querySelector: function(q){ return q === '.set-form' ? form : {value: 'T'}; }};
global.window = {addEventListener: function(){}, wdPopout: {typing: function(){ return !!C.typing; }}};
window.top = C.shell ? {wdDesk: {single: function(o){ log.push(o ? 'single ' + o.to : 'cancel'); window.o = o; }}} : window;
global.matchMedia = function(){ return {matches: !C.touch}; };
Object.defineProperty(global, 'navigator', {value: {userAgentData: C.plain ? undefined : {mobile: false}}, configurable: true});
global.innerWidth = C.w || 1280;
global.location = {pathname: '/settings', replace: function(u){ log.push('go ' + u); }};
global.fetch = function(u, o){ log.push(u + ' ' + o.body.toString()); return Promise.resolve({status: C.fail && o.body.get('desk_window') === C.fail ? 503 : C.status || 204}); };
%s
function out(){ console.log(JSON.stringify({now: b.textContent, why: why.textContent, v: s.value, hidden: row.hidden, log: log})); }
function pick(v){ s.value = v; on.change(); }
%s
"""


def _run(steps, **c):
    c.setdefault("set", "tabs")
    return _node(_RIG % (json.dumps(c), ui.DESKSET_JS, steps))


@pytest.mark.parametrize("c, now, word", [
    ({"shell": 1}, "탭으로", "탭 줄이 서 있다"),
    ({"shell": 1, "set": "single"}, "탭으로", "새로 읽으면 바뀐다"),
    ({"touch": 1}, "한 화면씩", "터치로 쓰는 기기"),
    ({"plain": 1}, "한 화면씩", "이 브라우저에서는"),
    ({"set": "single"}, "한 화면씩", "설정을 따랐다"),
    ({"pop": 1}, "한 화면씩", "따로 연 창"),
    ({"w": 700}, "한 화면씩", "768px 보다 좁아서"),
    ({}, "한 화면씩", "다음에 여는 화면부터"),
])
def test_now_line(c, now, word):
    r = _run("out();", **c)
    assert r["now"] == now and word in r["why"] and r["hidden"] is False


def test_pick_tabs_moves_to_the_shell_address():
    r = _run("pick('tabs'); setTimeout(out, 5);", set="single")
    assert r["log"] == ["/settings/save token=T&_live=1&desk_window=tabs", "go /settings?desk=1#sec-desk"]


def test_pick_tabs_keeps_typed_values():
    r = _run("pick('tabs'); setTimeout(out, 5);", set="single", typing=1)
    assert len(r["log"]) == 1 and "적던 값이 있어" in r["why"] and r["v"] == "tabs"


@pytest.mark.parametrize("c", [{"touch": 1}, {"pop": 1}, {"w": 700}, {"plain": 1}])
def test_pick_tabs_stays_where_no_shell_can_stand(c):
    r = _run("pick('tabs'); setTimeout(out, 5);", set="single", **c)
    assert len(r["log"]) == 1 and r["now"] == "한 화면씩"


def test_failed_save_puts_the_value_back():
    r = _run("pick('tabs'); setTimeout(out, 5);", set="single", status=503)
    assert r["v"] == "single" and "저장하지 못했다" in r["why"] and len(r["log"]) == 1


def test_shell_decides_when_to_save():
    """칸 안에서 한 화면씩을 고르면 셸이 먼저다 — 물르면 아무것도 남기지 않는다."""
    r = _run("pick('single'); window.o.back(); out();", shell=1)
    assert r["log"] == ["single /settings#sec-desk"] and r["v"] == "tabs" and "탭 줄이 서 있다" in r["why"]
    r = _run("pick('single'); window.o.save().then(function(ok){ log.push(ok); out(); });", shell=1)
    assert r["log"][1:] == ["/settings/save token=T&_live=1&desk_window=single", True]
    r = _run("pick('single'); pick('tabs'); setTimeout(out, 5);", shell=1)      # 기다리는 동안 되돌렸다
    assert r["log"] == ["single /settings#sec-desk", "cancel"] and r["v"] == "tabs"


def test_taking_it_back_while_saving():
    """저장이 나간 뒤 답이 오기 전에 되돌리면 되돌린 값도 보낸다 — 안 보내면 화면은 탭인데 DB 는 한 화면씩으로 남는다."""
    steps = "pick('single'); window.o.save(); pick('tabs'); setTimeout(out, 20);"
    r = _run(steps, shell=1)
    assert [x.rsplit("=", 1)[-1] for x in r["log"] if "desk_window" in x] == ["single", "tabs"] and r["v"] == "tabs"
    r = _run(steps, shell=1, fail="single")                       # 앞엣것이 실패해도 다시 고른 값은 그대로다
    assert [x.rsplit("=", 1)[-1] for x in r["log"] if "desk_window" in x] == ["single", "tabs"]
    assert r["v"] == "tabs" and "탭 줄이 서 있다" in r["why"]
