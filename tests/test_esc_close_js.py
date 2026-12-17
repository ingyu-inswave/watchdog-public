"""Esc 닫기(이슈 #780 3j)의 행동 — web/layerkeys.js 와 web/tray.js.

test_kbd_repairs.py 의 글자 그물은 의도를 적어 두는 자리이고, 행동을 깨고 글자만 남기는
변이(소비를 빼거나 순서를 바꾸는 것)는 거기서 살아남는다. 여기서는 node 위에서 가짜 DOM 으로
두 스크립트를 실제로 돌려 keydown 한 번이 무엇을 닫고 무엇을 남기는지 잰다(test_sessionchat_js.py
와 같은 방식). 가짜 DOM 은 **받은 선택자를 본다** — 화면 고유의 창이 떠 있는지·포커스가 글쓰기 칸에
있는지를 스크립트가 물은 선택자가 표준 선택자와 같을 때만 「그렇다」고 답한다(오타가 나면 못 알아보고
Esc 가 잘못 먹힌다). 표준 선택자가 정말 그 창을 만드는 스크립트의 낱말인지는 마지막 테스트가 잰다.
실제 브라우저의 포커스·좌표·창 겹침은 tests/live/keyboard-only.mjs 흐름 9 가 잰다. node 가 없으면
건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui

# 네 스크립트(rowmenu·peek·fab·tray)가 같이 쓰는 「글을 쓰는 칸」 목록 — 한 벌이어야 한다.
WRITE = ("input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]),"
         "textarea,select,[contenteditable]")
# 화면 고유의 창이 떠 있을 때 그 창을 잡는 표준 선택자 — layerkeys.js 는 이 셋을 한 목록으로 묻는다.
WINDOW_SEL = {"rowmenu": "details.rowmenu[open]", "peek": "body>.card.peek",
              "tray": "#codetray .traybody"}


def _node(js):
    """node 로 JS 한 토막을 돌려 마지막 `console.log` 의 JSON 을 돌려준다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — Esc 처리기 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _script(harness, src, body):
    return (harness.replace("__SRC__", json.dumps(src)).replace("__WRITE__", json.dumps(WRITE))
            .replace("__WINDOWS__", json.dumps(WINDOW_SEL)) + body)


# 스크립트는 `new Function` 의 인자로 가짜를 받는다 — node 의 진짜 전역을 덮지 않고, 스크립트가
# 쓰는 이름만 가짜로 묶는다. preventDefault 를 몇 번 불렀는지(calls)가 「소비」의 증거다.
_COMMON = r"""
var SRC = __SRC__, WRITE = __WRITE__, WINDOWS = __WINDOWS__;
function esc(o){
  var e = {key: 'Escape', defaultPrevented: false, ctrlKey: false, metaKey: false, altKey: false, calls: 0,
           preventDefault: function(){ this.defaultPrevented = true; this.calls++; }};
  for (var k in (o || {})) e[k] = o[k];
  return e;
}
"""

_FAB = _COMMON + r"""
// layerkeys.js 가 만지는 것만: 체크박스 둘, 글쓰기 칸 판정, 화면 고유 창 판정, keydown 등록.
// 글쓰기 칸·화면 고유의 창 판정은 받은 선택자를 본다 — 표준 선택자와 다르면 「아니다」.
function boot(o){
  o = o || {};
  var W = {focus: [], handlers: [], queries: [], closests: []}, doc = {};
  function box(id, on){
    return {id: id, checked: on, focus: function(opt){ W.focus.push(id + ':' + JSON.stringify(opt)); doc.activeElement = this; }};
  }
  var fab = box('fabtog', !!o.fab), mtog = box('mtog', !!o.mtog);
  doc.activeElement = {closest: function(s){ W.closests.push(s); return o.writing && s === WRITE ? {} : null; }};
  doc.getElementById = function(id){ return id === 'fabtog' ? fab : id === 'mtog' ? mtog : null; };
  doc.querySelector = function(s){
    W.queries.push(s);
    if (s === '.fabtop' || !o.window) return null;
    return s.split(',').map(function(x){ return x.trim(); }).indexOf(WINDOWS[o.window]) >= 0 ? {} : null;
  };
  doc.addEventListener = function(t, f){ if (t === 'keydown') W.handlers.push(f); };
  new Function('document', SRC)(doc);
  W.fire = function(over){ var e = esc(over); W.handlers.forEach(function(f){ f(e); }); return e; };
  W.state = function(){ return {fab: fab.checked, mtog: mtog.checked, focus: W.focus.slice()}; };
  return W;
}
"""

_TRAY = _COMMON + r"""
// tray.js 가 만지는 것만: #codetray 상자(통째로 다시 그리면 옛 토글이 떨어져 나간다), 포커스, keydown 등록.
// 글쓰기 칸 판정은 받은 선택자를 본다(W.closests 에 남는다).
function boot(){
  var W = {focus: [], closests: [], docHandlers: [], store: {}}, doc = {}, win = {};
  var host = {dataset: {max: '20', targets: '/t', send: '/s', status: '/st', token: 'T',
                        repo: 'r', ref: 'main', sha: 'abc'}, _html: '', toggle: null, listeners: {}};
  W.plain = {classList: {contains: function(){ return false; }}, closest: function(){ return null; }};
  W.writing = {classList: {contains: function(){ return false; }},
               closest: function(s){ W.closests.push(s); return s === WRITE ? {} : null; }};
  function mkToggle(){
    return {classList: {contains: function(c){ return c === 'traytoggle'; }}, closest: function(){ return null; },
            focus: function(opt){ W.focus.push('traytoggle:' + JSON.stringify(opt)); doc.activeElement = this; }};
  }
  Object.defineProperty(host, 'innerHTML', {
    get: function(){ return this._html; },
    set: function(v){ this._html = String(v); this.toggle = /class="traytoggle"/.test(this._html) ? mkToggle() : null; }
  });
  host.getClientRects = function(){ return [1]; };
  host.contains = function(el){ return !!el && (el === this.toggle || el === this.inner); };   // inner: 안쪽 다른 조작 요소
  host.querySelector = function(s){ return s === '.traytoggle' ? this.toggle : null; };
  host.addEventListener = function(t, f){ this.listeners[t] = f; };
  doc.activeElement = W.plain;
  doc.getElementById = function(id){ return id === 'codetray' ? host : null; };
  doc.querySelector = function(){ return null; };
  doc.addEventListener = function(t, f){ if (t === 'keydown') W.docHandlers.push(f); };
  win.addEventListener = function(){};
  var ls = {getItem: function(k){ return k in W.store ? W.store[k] : null; },
            setItem: function(k, v){ W.store[k] = String(v); }};
  var fetch = function(){ return new Promise(function(){}); };   // 답을 안 준다 — 받는 쪽 조회는 멈춘 채로 둔다
  new Function('window', 'document', 'localStorage', 'fetch', SRC)(win, doc, ls, fetch);
  W.host = host; W.doc = doc; W.win = win;
  W.isOpen = function(){ return /class="traybody"/.test(host.innerHTML); };
  W.fire = function(over){ var e = esc(over); W.docHandlers.forEach(function(f){ f(e); }); return e; };
  // 토글 버튼을 누른다 — Enter 가 만드는 click(host 위임)
  W.clickToggle = function(){ var t = host.toggle; host.listeners.click({target: {closest: function(){ return t; }}}); };
  return W;
}
"""

_P = '{"preventScroll":true}'


def test_fab_esc_closes_drawer_first_then_dial_one_at_a_time_and_returns_focus():
    """서랍은 어두운 스크림과 함께 다이얼 위에 뜬다(ui.py 의 층 순서) — 함께 열려 있으면 덮는 쪽인
    서랍이 먼저 닫힌다(판정 T10-d). 하나만 열린 상태의 동작은 그대로다."""
    got = _node(_script(_FAB, ui.LAYERKEYS_JS, r"""
var W = boot({fab: 1, mtog: 1}), out = {both: []};
for (var i = 0; i < 3; i++){ var e = W.fire(); out.both.push({calls: e.calls, state: W.state()}); }
W = boot({fab: 1}); e = W.fire(); out.dial_only = {calls: e.calls, state: W.state()};
W = boot({mtog: 1}); e = W.fire(); out.drawer_only = {calls: e.calls, state: W.state()};
console.log(JSON.stringify(out));
"""))
    both = got["both"]
    assert both[0] == {"calls": 1, "state": {"fab": True, "mtog": False, "focus": [f"mtog:{_P}"]}}
    assert both[1] == {"calls": 1, "state": {"fab": False, "mtog": False,
                                             "focus": [f"mtog:{_P}", f"fabtog:{_P}"]}}
    # 닫을 것이 없으면 소비하지 않는다 — 뒤의 처리기가 같은 Esc 를 받는다
    assert both[2]["calls"] == 0 and both[2]["state"] == both[1]["state"]
    assert got["dial_only"] == {"calls": 1, "state": {"fab": False, "mtog": False, "focus": [f"fabtog:{_P}"]}}
    assert got["drawer_only"] == {"calls": 1, "state": {"fab": False, "mtog": False, "focus": [f"mtog:{_P}"]}}


def test_fab_esc_yields_to_consumed_events_screen_windows_and_writing_fields():
    got = _node(_script(_FAB, ui.LAYERKEYS_JS, r"""
var cases = {
  consumed: [{fab: 1, mtog: 1}, {defaultPrevented: true}],      // 앞선 처리기(행 메뉴·바구니·작은 창)가 이미 닫았다
  window_rowmenu: [{fab: 1, mtog: 1, window: 'rowmenu'}, {}],   // 화면 고유의 창이 떠 있다 — 창마다 표준 선택자로
  window_peek: [{fab: 1, mtog: 1, window: 'peek'}, {}],
  window_tray: [{fab: 1, mtog: 1, window: 'tray'}, {}],
  writing: [{fab: 1, mtog: 1, writing: 1}, {}],                 // 글쓰기 칸 위(포커스는 keys.js 몫)
  ctrl: [{fab: 1}, {ctrlKey: true}], meta: [{fab: 1}, {metaKey: true}], alt: [{fab: 1}, {altKey: true}],
  other_key: [{fab: 1}, {key: 'Enter'}]
}, out = {};
Object.keys(cases).forEach(function(k){
  var W = boot(cases[k][0]), e = W.fire(cases[k][1]);
  out[k] = {calls: e.calls, state: W.state(), queries: W.queries, closests: W.closests};
});
console.log(JSON.stringify(out));
"""))
    for name, r in got.items():
        assert r["calls"] == 0, name
        assert r["state"]["focus"] == [], name          # 어느 체크박스도 안 건드렸다
        assert r["state"]["fab"] is True, name
    for name in ("consumed", "window_rowmenu", "window_peek", "window_tray", "writing"):
        assert got[name]["state"]["mtog"] is True, name
    # 받은 선택자: 창 검사는 표준 선택자 셋을 한 목록으로 묻고, 글쓰기 칸 검사는 네 스크립트 공통 목록으로 묻는다
    for name in ("window_rowmenu", "window_peek", "window_tray"):
        guard = [q for q in got[name]["queries"] if q != ".fabtop"]
        assert len(guard) == 1 and all(sel in guard[0].split(",") for sel in WINDOW_SEL.values()), (name, guard)
    assert WRITE in got["writing"]["closests"]


def test_tray_redraw_keeps_focus_on_the_toggle_and_esc_closes_it():
    got = _node(_script(_TRAY, ui.TRAY_JS, r"""
var W = boot(), out = {};
var t0 = W.host.toggle;
t0.focus();                                   // Tab 으로 토글에 닿았다
W.clickToggle();                              // Enter — 바구니가 열리며 통째로 다시 그려진다
out.after_open = {open: W.isOpen(), replaced: W.host.toggle !== t0, focus_on_new: W.doc.activeElement === W.host.toggle};
W.doc.activeElement = W.plain;                // 포커스가 토글 밖(예: 본문)에 있다
var e = W.fire();
out.after_esc = {calls: e.calls, open: W.isOpen(), focus_on_toggle: W.doc.activeElement === W.host.toggle,
                 focus_log: W.focus.slice(-1)[0]};
out.close_when_closed = W.win._codeTray.close();
W.clickToggle(); out.close_when_open = W.win._codeTray.close(); out.closed_by_api = !W.isOpen();
console.log(JSON.stringify(out));
"""))
    assert got["after_open"] == {"open": True, "replaced": True, "focus_on_new": True}
    assert got["after_esc"] == {"calls": 1, "open": False, "focus_on_toggle": True,
                                "focus_log": 'traytoggle:{"preventScroll":true}'}
    assert got["close_when_closed"] is False
    assert got["close_when_open"] is True and got["closed_by_api"] is True


def test_tray_esc_yields_to_consumed_events_writing_fields_and_stays_out_when_closed():
    got = _node(_script(_TRAY, ui.TRAY_JS, r"""
var out = {};
function opened(){ var W = boot(); W.clickToggle(); W.doc.activeElement = W.plain; return W; }
var W = opened(), e = W.fire({defaultPrevented: true});
out.consumed = {calls: e.calls, open: W.isOpen()};
W = opened(); W.doc.activeElement = W.writing; e = W.fire();
out.writing = {calls: e.calls, open: W.isOpen(), closests: W.closests};
W = opened(); e = W.fire({ctrlKey: true}); out.ctrl = {calls: e.calls, open: W.isOpen()};
W = opened(); e = W.fire({key: 'Enter'}); out.other_key = {calls: e.calls, open: W.isOpen()};
W = boot(); e = W.fire(); out.closed = {calls: e.calls, open: W.isOpen()};   // 닫혀 있으면 소비하지 않는다
console.log(JSON.stringify(out));
"""))
    for name in ("consumed", "writing", "ctrl", "other_key"):
        assert (got[name]["calls"], got[name]["open"]) == (0, True), name   # 열린 채 그대로, 소비도 안 한다
    # 글쓰기 칸 검사는 네 스크립트 공통 목록으로 묻는다 — 목록이 줄면 메모 칸을 못 알아보고 Esc 가 바구니를 닫는다
    assert WRITE in got["writing"]["closests"]
    # 닫혀 있는 바구니가 Esc 를 삼키면 뒤의 FAB 다이얼·서랍이 영영 못 닫힌다
    assert got["closed"] == {"calls": 0, "open": False}


def test_tray_redraw_does_not_pull_focus_onto_the_toggle_from_other_controls():
    """토글에 포커스가 **있었을 때만** 되돌린다 — 바구니 안 다른 버튼에 있던 포커스를 토글로 끌어가면
    안 된다(다시 그리면 그 버튼은 사라지지만, 어디로 갈지는 브라우저 몫이다)."""
    got = _node(_script(_TRAY, ui.TRAY_JS, r"""
var W = boot(); W.clickToggle();                                   // 열어 둔다
var b = {classList: {contains: function(){ return false; }}, dataset: {tray: 'rm', i: '0'}, closest: function(){ return null; }};
W.host.inner = b; W.doc.activeElement = b;                         // 포커스가 안쪽 버튼(빼기)에 있다
var before = W.focus.length;
W.host.listeners.click({target: {closest: function(){ return b; }}});   // 그 버튼을 눌러 다시 그린다
console.log(JSON.stringify({open: W.isOpen(), pulled: W.focus.length !== before,
                            active_is_toggle: W.doc.activeElement === W.host.toggle}));
"""))
    assert got == {"open": True, "pulled": False, "active_is_toggle": False}


def test_esc_selectors_and_write_list_match_the_scripts_that_create_those_things():
    """위 가짜 DOM 이 「떠 있다」고 알아보는 표준 선택자는 각 창을 만드는 스크립트의 낱말과 같아야 한다 —
    다르면(`.card.peak` 같은 오타, 창 쪽 클래스 개명) 가짜 DOM 만으로는 못 잡는다. 글을 쓰는 칸 목록은
    네 스크립트가 한 벌을 쓴다."""
    # 행 메뉴: rowmenu.js 가 스스로 열린 메뉴를 그 선택자로 찾는다
    assert f"document.querySelector('{WINDOW_SEL['rowmenu']}')" in ui.ROWMENU_JS
    # 작은 창: peek.js 가 body 직속에 `.card.peek` 를 붙인다
    assert "pop.className='card peek'" in ui.PEEK_JS and "document.body.appendChild(pop)" in ui.PEEK_JS
    assert WINDOW_SEL["peek"] == "body>.card.peek"
    # 바구니: tray.js 가 `#codetray` 안에 `.traybody` 를 그린다
    assert "document.getElementById('codetray')" in ui.TRAY_JS and '<div class="traybody">' in ui.TRAY_JS
    assert WINDOW_SEL["tray"] == "#codetray .traybody"
    for name, js in (("rowmenu", ui.ROWMENU_JS), ("peek", ui.PEEK_JS), ("fab", ui.LAYERKEYS_JS), ("tray", ui.TRAY_JS)):
        assert f"var WRITE='{WRITE}';" in js, name


# ── 좁은 폭 서랍의 Tab 가두기(#953) ──────────────────────────────────────────
# layerkeys.js 가 만지는 것만: #mtog, `aside.drawer` 안 조작 요소(보이는 것만 센다), `.scrim` 의 계산된 display
# (1180px+ 레일이면 none — 모달이 아니다), 열린 dialog(팔레트) 판정. 서랍 끝에 숨은 항목(`.dfold` 는 좁은 폭에서
# display:none)을 하나 둬서, 그걸 「끝」으로 치면 마지막 보이는 항목에서 Tab 이 서랍 밖으로 샌다.
_TRAP = r"""
var SRC = __SRC__;
function boot(o){
  o = o || {};
  var W = {handlers: [], focused: null, sel: null}, doc = {};
  function el(name, shown){
    return {name: name, checked: false, getClientRects: function(){ return shown ? [1] : []; },
            closest: function(s){ return o.inDialog && s === 'dialog[open]' ? {} : null; },
            focus: function(){ W.focused = name; doc.activeElement = this; }};
  }
  var items = [el('first', 1), el('mid', 1), el('last', 1), el('dfold', 0)];
  var mtog = el('mtog', 1); mtog.checked = !!o.open;
  var fabtog = el('fabtog', 1), outside = el('outside', 1);
  var scrim = {}, drawer = {querySelectorAll: function(s){ W.sel = s; return items; }};
  doc.getElementById = function(id){ return id === 'mtog' ? mtog : id === 'fabtog' ? fabtog : null; };
  doc.querySelector = function(s){ return s === 'aside.drawer' ? drawer : s === '.scrim' ? scrim : null; };
  doc.addEventListener = function(t, f){ if (t === 'keydown') W.handlers.push(f); };
  var gcs = function(x){ return x === scrim ? {display: o.wide ? 'none' : 'block'} : {visibility: 'visible'}; };
  var at = {mtog: mtog, outside: outside};
  items.forEach(function(i){ at[i.name] = i; });
  doc.activeElement = at[o.at || 'mtog'];
  new Function('document', 'getComputedStyle', SRC)(doc, gcs);
  W.tab = function(over){
    var e = {key: 'Tab', shiftKey: false, defaultPrevented: false, ctrlKey: false, metaKey: false, altKey: false,
             calls: 0, preventDefault: function(){ this.defaultPrevented = true; this.calls++; }};
    for (var k in (over || {})) e[k] = over[k];
    W.handlers.forEach(function(f){ f(e); });
    return {calls: e.calls, to: W.focused};
  };
  return W;
}
"""


def test_drawer_traps_tab_only_at_its_ends_while_it_is_a_modal():
    got = _node(_TRAP.replace("__SRC__", json.dumps(ui.LAYERKEYS_JS)) + r"""
var S = {shiftKey: true}, cases = {
  from_toggle: [{open: 1, at: 'mtog'}, {}],              // 연 직후 — 첫 Tab 은 서랍 첫 항목(종전엔 #fabtog)
  from_toggle_back: [{open: 1, at: 'mtog'}, S],
  last_wraps: [{open: 1, at: 'last'}, {}],               // 숨은 .dfold 를 건너 첫 항목으로 돈다
  first_wraps_back: [{open: 1, at: 'first'}, S],
  outside_comes_in: [{open: 1, at: 'outside'}, {}],
  middle_is_native: [{open: 1, at: 'mid'}, {}],          // 중간은 브라우저 기본 Tab
  first_forward_native: [{open: 1, at: 'first'}, {}],
  closed: [{at: 'mtog'}, {}],
  wide_rail: [{open: 1, wide: 1, at: 'last'}, {}],       // 1180px+ — 스크림이 없으면 모달이 아니다
  in_dialog: [{open: 1, inDialog: 1, at: 'last'}, {}],   // 팔레트(dialog) 안의 Tab 은 그쪽 몫
  consumed: [{open: 1, at: 'last'}, {defaultPrevented: true}],
  ctrl: [{open: 1, at: 'last'}, {ctrlKey: true}],
  other_key: [{open: 1, at: 'last'}, {key: 'Enter'}]
}, out = {};
Object.keys(cases).forEach(function(k){ var W = boot(cases[k][0]); out[k] = W.tab(cases[k][1]); out[k].sel = W.sel; });
console.log(JSON.stringify(out));
""")
    assert got["from_toggle"]["calls"] == 1 and got["from_toggle"]["to"] == "first"
    assert got["from_toggle_back"]["calls"] == 1 and got["from_toggle_back"]["to"] == "last"
    assert got["last_wraps"]["calls"] == 1 and got["last_wraps"]["to"] == "first"
    assert got["first_wraps_back"]["calls"] == 1 and got["first_wraps_back"]["to"] == "last"
    assert got["outside_comes_in"]["calls"] == 1 and got["outside_comes_in"]["to"] == "first"
    for name in ("middle_is_native", "first_forward_native", "closed", "wide_rail", "in_dialog",
                 "consumed", "ctrl", "other_key"):
        assert got[name]["calls"] == 0 and got[name]["to"] is None, name
    # 서랍 안 조작 요소는 링크·버튼·입력칸을 다 묻는다 — 링크만 물으면 서랍에 버튼이 생기는 날 그 버튼이 끝을 못 막는다
    assert all(t in got["from_toggle"]["sel"] for t in ("a[href]", "button", "input", "[tabindex]"))


# 달력 빠른 만들기 창의 Esc(#953)는 판 G 가 google 플러그인으로 옮겼다 —
# `plugins/google/tests/test_esc_close_js_google.py`.
