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
  addEventListener: function(k, f){ on[k] = f; }, dispatchEvent: function(e){ log.push(e.type); }};
var card = {querySelector: function(){ return s; }};
var form = {getAttribute: function(){ return '/settings/save'; }};
global.document = {getElementById: function(id){ return id === 'sec-desk' ? card : row; }, body: {classList: {contains: function(){ return !!C.pop; }}},
  querySelector: function(q){ return q === '.set-form' ? form : {value: 'T'}; }};
global.window = {addEventListener: function(){}, wdPopout: {typing: function(){ return !!C.typing; }}};
window.top = C.shell || C.solo ? {wdDesk: {solo: !!C.solo, single: function(o){ log.push(o ? 'single ' + (o.to || 'reload') : 'cancel'); window.o = o; }}} : window;
global.matchMedia = function(){ return {matches: !C.touch}; };
Object.defineProperty(global, 'navigator', {value: {userAgentData: C.plain ? undefined : {mobile: false}}, configurable: true});
global.innerWidth = C.w || 1280;
global.location = {pathname: '/settings', replace: function(u){ log.push('go ' + u); }};
global.fetch = function(u, o){ log.push(u + ' ' + o.body.toString()); return Promise.resolve({status: C.fail && o.body.get('desk_window') === C.fail ? 503 : C.status || 204}); };
%s
window.CustomEvent = C.kept ? CustomEvent : null;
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
    ({"solo": 1, "set": "single"}, "한 화면씩", "설정을 따랐다"),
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


def test_locked_save_puts_the_value_back_and_says_the_team_locked_it():
    """그새 팀이 잠갔다(이슈 #20575) — 서버가 409 로 거절한다. 값은 되돌리고 까닭이 「저장하지 못했다」가 아니라 「팀이 잠갔다」다."""
    r = _run("pick('tabs'); setTimeout(out, 5);", set="single", status=409)
    assert r["v"] == "single" and "팀이 잠갔다" in r["why"] and "저장하지 못했다" not in r["why"] and len(r["log"]) == 1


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


def test_solo_shell_hands_tabs_to_the_shell_and_reloads_in_place():
    """칸 하나 꼴 셸 안에서 탭으로를 고르면 셸에 맡긴다 — 떠날 주소 없이(셸이 이 주소를 새로 읽는다), 물음 글은 탭으로 바꾸는 말이다."""
    r = _run("pick('tabs'); out();", solo=1, set="single")
    assert r["log"] == ["single reload"] and "살피고 바꾼다" in r["why"]
    r = _run("pick('tabs'); window.o.save().then(function(ok){ log.push(ok); log.push(window.o.ask.q); out(); });", solo=1, set="single")
    assert r["log"][1:3] == ["/settings/save token=T&_live=1&desk_window=tabs", True] and "탭으로" in r["log"][3]
    assert not any(str(x).startswith("go ") for x in r["log"])           # 주소로 가지 않는다 — 새로 읽는 것은 셸 몫


def test_solo_shell_back_keeps_the_old_value():
    r = _run("pick('tabs'); window.o.back(); out();", solo=1, set="single")
    assert r["v"] == "single" and r["log"] == ["single reload"] and "설정을 따랐다" in r["why"]


def test_solo_shell_picking_single_again_cancels_and_saves_nothing_new():
    r = _run("pick('tabs'); pick('single'); setTimeout(out, 5);", solo=1, set="single")
    assert r["log"] == ["single reload", "cancel"] and r["v"] == "single"


@pytest.mark.parametrize("window, want", [("single", True), ("tabs", False)])
def test_slot_doc_draws_the_header_buttons_only_in_the_solo_shell(window, want):
    """칸 하나 꼴 셸에는 칸 줄 끝 조수 단추와 레일이 없다 — 지금 「한 화면씩」처럼 화면 머리가 조수 단추와 메뉴 단추를 든다. 탭 셸의 칸은 둘 다 셸에 있어 안 그린다."""
    ui.set_desk_window(window)
    ui.set_slot(True)
    try:
        html = ui.page("x", "<p>x</p>")
    finally:
        ui.set_slot(False)
    assert ('class="topsec' in html) is want
    assert ('class="topmenu"' in html) is want          # 레일 없는 창 폭의 메뉴 단추 — 셸의 드로어를 연다(web/slot.js)
    assert ('class="topscope"' in html) is want         # 같은 폭의 보는 저장소 이름표와 「다른」 칩 — 보이는 폭은 web/desk.css 가 정한다
    assert ('class="topother"' in html) is want


def test_prebuild_ctx_carries_the_window_shape():
    """미리 지은 칸 문서에도 조수 단추가 서야 한다 — 짓기 프로세스는 이 값을 ctx 로만 안다(지문에 들어가 바꾸면 다시 지어진다)."""
    import console
    ui.set_desk_window("single")
    assert console.target_ctx(("/issues", None))["shell"]["deskwin"] == "single"
    ui.set_desk_window("tabs")
    assert console.target_ctx(("/issues", None))["shell"]["deskwin"] == "tabs"


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MINE = ("/issues", "/decisions", "/merge", "/infra")


def _doc(window, *, slot=False, stage=False, mine=(), active="/issues"):
    ui.set_desk_window(window)
    ui.set_mine(mine)
    ui.set_slot(slot)
    ui.set_stage_slot(stage)
    try:
        return ui.page("x", "<p>x</p>", active=active)
    finally:
        ui.set_slot(False)
        ui.set_stage_slot(False)
        ui.set_mine(())


def _bar(html, opener):
    at = html.index(opener)
    return html[at:html.index("</nav>", at)]


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _rules(css, part):
    """`{}` 하나짜리 규칙의 (선택자, 선언) 가운데 선택자에 `part` 가 든 것 — `@media` 머리는 선택자 쪽에 붙어 나오므로 시험이 그것으로 가른다."""
    return [(sel.strip(), body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if part in sel]


@pytest.mark.parametrize("mine", [(), MINE])
def test_slot_doc_draws_the_bottom_bar_only_in_the_solo_shell(mine):
    """레일 없는 창 폭(768~1179)의 지금 「한 화면씩」(셸 없는 화면)은 하단 탭 줄을 든다 — 칸 하나 꼴 셸의 칸 문서가 같은 줄을 그린다(모양은 `desk.css`).
    탭 셸의 칸은 줄이 셸에 있어 안 그린다. 접힌 메뉴(내 메뉴)의 줄은 「검색」·「메뉴」 칸이 있고 그 밖의 메뉴는 다섯 칸이다."""
    solo, tabs = _doc("single", slot=True, mine=mine), _doc("tabs", slot=True, mine=mine)
    assert "<nav" not in tabs
    # 접힌 메뉴의 줄만 다시 누르기 설정을 `data-retap` 으로 단다(이슈 #20564) — 묶음 넷 메뉴의 줄은 그대로다
    opener = '<nav data-solo data-retap="view" data-find="screen">' if mine else "<nav data-solo>"
    assert solo.count("<nav") == 1 and solo.count(opener) == 1
    bar = _bar(solo, opener)
    assert ('class="nmenu' in bar) is bool(mine)       # 접힌 메뉴만 「메뉴」 칸이 있다 — 머리 단추는 그 메뉴에서 감춘다(`team.css`)
    assert ("data-swopen" in bar) is bool(mine)
    assert 'class="on"' in bar                            # 지금 화면의 칸이 켜진다


@pytest.mark.parametrize("mine", [(), MINE])
def test_bar_is_the_cells_of_the_plain_pages_bottom_tabs(mine):
    """줄의 칸은 셸 없는 화면의 하단 탭과 같은 글이다 — 여는 태그의 표지 하나만 더 달린다."""
    plain, solo = _doc("single", mine=mine), _doc("single", slot=True, mine=mine)
    tail = ' data-retap="view" data-find="screen">' if mine else ">"             # 접힌 메뉴의 줄만 `data-retap` 이 있다(이슈 #20564)
    assert _bar(solo, "<nav data-solo" + tail).replace("<nav data-solo", "<nav", 1) == _bar(plain, "<nav" + tail)


@pytest.mark.parametrize("mine", [(), MINE])
@pytest.mark.parametrize("kw", [dict(stage=True), dict()])
def test_window_shape_changes_nothing_in_the_phone_stage_or_plain_docs(kw, mine):
    """폰 단계 껍데기의 칸 문서(`wdstage=1`)와 맨 화면은 창 꼴 설정을 안 본다 — 「한 화면씩」이어도 「탭으로」와 바이트가 같다(폰 화면이 안 바뀐다)."""
    assert _doc("single", mine=mine, **kw) == _doc("tabs", mine=mine, **kw)


def test_bar_css_is_hidden_unless_the_solo_shell_asks_for_it():
    """줄은 칸 문서마다 기본으로 감춘다(폰이 `wdslot=1` 칸 문서를 받아도 안 선다) — 칸 하나 꼴 셸이 창 폭 1179 밑을 알리는 표지(`data-wd-menu`)가 있을 때만 선다.
    줄의 규칙은 칸 폭이 아니라 창 폭이라 서버가 옮기는 공유 CSS 가 아니라 `desk.css` 에 있다."""
    css = _read("web", "desk.css")
    assert "body.slot>nav[data-solo]{display:none}" in css
    shown = [sel for sel, body in _rules(css, "nav[data-solo]") if "display:flex" in body]
    assert shown and all(sel.startswith("html[data-wd-solo][data-wd-menu]") for sel in shown)
    assert not [sel for sel, _b in _rules(css, "nav[data-solo]") if "@media" in sel]


def test_header_menu_button_stays_off_the_folded_menu():
    """머리 메뉴 단추는 셸 없는 화면에서 접힌 메뉴(`html.mine`)면 `team.css` 가 걷고 아래 줄의 「메뉴」 칸이 대신한다 — 칸 하나 꼴 셸도 같게."""
    css = _read("web", "desk.css")
    for want in ("display:flex", "--tl:46px"):
        on = [sel for sel, body in _rules(css, "data-wd-menu") if want in body and "body.slot" in sel and "nav" not in sel]
        assert len(on) == 1 and ":not(.mine)" in on[0], want


def test_slot_js_forwards_the_bar_menu_cell_and_tags_window_widths():
    js = _read("web", "slot.js")
    assert "label.topmenu,label.nmenu" in js
    for flag in ("data-wd-menu", "data-wd-col", "data-wd-fab"):
        assert flag in js


def test_things_stuck_to_the_bottom_stand_on_the_bar():
    """각 화면 CSS 의 1179 밑 규칙은 칸 문서에서 칸 폭(963 밑)으로 옮겨져 창 폭 964~1179 의 칸 하나 꼴 셸에서는 안 걸린다 —
    바닥에 붙는 줄·안내·이슈 화면의 상세 판이 하단 탭 줄을 덮지 않게 창 폭 표지로 다시 쓴다."""
    css = _read("web", "desk.css")
    for name in (".set-bar.on", ".mm-bar", ".hkline", ".hkpromo", ".ss-toast", ".toast.mm-toast"):
        rules = [(sel, body) for sel, body in _rules(css, "[data-wd-menu] body.slot") if name in sel]
        assert len(rules) == 1 and "bottom:calc(" in rules[0][1], name
    assert "html[data-wd-solo][data-wd-menu] body.slot>.wf-cols>.wf-detail{bottom:calc(53px + env(safe-area-inset-bottom))}" in _read("web", "shell.css")


def test_slot_js_lets_go_of_the_shell_when_its_document_leaves():
    """창 폭 물음은 셸 창의 것이다 — 떠나는 칸 문서가 떼지 않으면 걷힌 문서가 셸에 붙들려 남는다."""
    js = _read("web", "slot.js")
    leave = js[js.index("addEventListener('pagehide'"):]
    assert "removeEventListener('change'" in leave[:leave.index("\n")]


def test_drawer_opened_from_a_slot_takes_the_focus_with_it():
    """서랍을 닫는 Esc 와 Tab 가두기는 셸 문서의 키를 듣는다 — 초점이 칸에 남으면 둘 다 안 듣는다."""
    js = _read("web", "slot.js")
    assert "m.click();if(m.checked)m.focus(" in js


def test_only_the_solo_shell_carries_the_rail_keys():
    """서랍·빠른 액션의 Esc 와 Tab 가두기, 접힌 레일의 이름표는 화면 문서의 공용 묶음에 있다 — 칸 하나 꼴 셸은 그 둘을 스스로 싣고, 탭 셸의 글은 그대로다."""
    import desk
    solo, tabs = desk.render_shell("/issues", solo=True), desk.render_shell("/issues", solo=False)
    assert ui.RAILKEYS_JS_URL in solo and ui.RAILKEYS_JS_URL not in tabs
    js = ui.shell_asset(ui.RAILKEYS_JS_URL.rpartition("/")[2])[0].decode()
    assert "var ids=['mtog','fabtog'];" in js and ui.TIP_JS in js


def test_kept_value_is_told_and_a_failed_one_is_not():
    """남긴 뒤에만 `wd:kept` 로 알린다(이슈 #20575) — 팀 줄이 「내 값」으로 바뀐다(`web/teamset.js`)."""
    go = "pick('single'); setTimeout(out, 5);"
    assert "wd:kept" in _run(go, kept=1)["log"] and "wd:kept" not in _run(go, kept=1, status=409)["log"]
