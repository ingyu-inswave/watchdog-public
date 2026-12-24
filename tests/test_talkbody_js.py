"""web/talkbody.js — 대화 면 본문 팝업과 머리 ⋮ 칸 창 API(이슈 #20420 ③④). node 가짜 DOM 으로 여는 꼴(셸 시트·`<dialog>` 모달),
제목 누름이 링크 기본을 막는지, 닫기·막 누름·Esc, 시트 안 「정보 면 전체 보기」가 시트 칸을 걷은 뒤 면을 옮기는지, `wdTalkMore.toggle` 이
머리 ⋮ 를 손가락 누름(`detail` 1)으로 누르는지 잰다. 실제 화면은 라이브(`tests/live/face-swipe.mjs`)와 controller 의 사본 콘솔 확인이다."""
import json

import ui
from test_sessionchat_js import _node

_ENV = r"""
function Bus(){ this.l = {}; }
Bus.prototype.addEventListener = function(t, f){ (this.l[t] = this.l[t] || []).push(f); };
Bus.prototype.removeEventListener = function(t, f){ this.l[t] = (this.l[t] || []).filter(function(g){ return g !== f; }); };
Bus.prototype.fire = function(t, e){ (this.l[t] || []).slice().forEach(function(f){ f(e); }); };
function Ev(t, o){ o = o || {}; this.type = t; this.target = o.target || null; this.button = o.button || 0; this.detail = o.detail || 0;
  this.key = o.key; this.ctrlKey = !!o.ctrlKey; this.metaKey = false; this.shiftKey = false; this.altKey = false; this.defaultPrevented = false; }
Ev.prototype.preventDefault = function(){ this.defaultPrevented = true; };
/* 요소 — 위로 오르는 `closest` 는 표지 이름 목록(`marks`)으로 맞춘다 */
function El(tag, marks, up){ Bus.call(this); this.tagName = tag; this.marks = marks || []; this.parent = up || null; this.at = {}; this.hidden = false; }
El.prototype = Object.create(Bus.prototype);
El.prototype.hasAttribute = function(k){ return k in this.at || this.marks.indexOf('[' + k + ']') >= 0; };
El.prototype.getAttribute = function(k){ return k in this.at ? this.at[k] : null; };
El.prototype.setAttribute = function(k, v){ this.at[k] = String(v); };
El.prototype.removeAttribute = function(k){ delete this.at[k]; };
El.prototype.closest = function(sel){
  var want = sel.split(',');
  for (var el = this; el; el = el.parent) if (want.some(function(w){ return el.marks.indexOf(w) >= 0; })) return el;
  return null;
};
var env = {modal: 0, sheetOpen: false, sheetHtml: '', sheetLabel: '', closes: [], went: [], replaced: [], hasSheet: true, phone: true};
var root = new El('DIV', ['#sessionchat']);
root.classList = {contains: function(c){ return c === 'talk'; }};
var tt = new El('A', ['.tk-tt', '[data-bp-open]'], root);
var tt1 = new El('SPAN', ['.tk-tt1'], tt);
var title = new El('SPAN', ['.tk-title', '[data-bp-open]'], root);
var hmore = new El('BUTTON', ['.tk-hmore'], root);
var menu = new El('DIV', ['.tk-menu'], root); menu.hidden = true;
hmore.dispatchEvent = function(e){ env.press = e.detail; menu.hidden = !menu.hidden; };
var dlg = new El('DIALOG', ['.tk-bodypop'], root); dlg.open = false;
dlg.showModal = function(){ env.modal++; dlg.open = true; };
dlg.close = function(){ dlg.open = false; dlg.fire('close', new Ev('close')); };
var pin = new El('DIV', ['.tk-bpin'], dlg); pin.outerHTML = '<div class="tk-bpin">본문</div>';
var xbtn = new El('BUTTON', ['[data-bp-close]'], pin);
var link = new El('A', ['.tk-bpl'], pin); link.at.href = '/issues/7#info';
var Q = {'.tk-bodypop': dlg, '.tk-bpin': pin, '.tk-hmore': hmore, '.tk-menu': menu, '.tk-title': title};
root.querySelector = function(s){ return Q[s] || null; };
dlg.querySelector = function(s){ return Q[s] || null; };
var doc = new Bus(); doc.getElementById = function(){ return root; };
var win = new Bus();
win.matchMedia = function(){ return {matches: env.phone}; };
win.MouseEvent = function(t, o){ return new Ev(t, o); };
win.location = {replace: function(h){ env.replaced.push(h); }};
win.esqSwipe = {faceGo: function(h){ env.went.push(h); }};
function sheet(){ return env.hasSheet ? {open: function(h, o){ env.sheetOpen = true; env.sheetHtml = h; env.sheetLabel = o.label; env.pull = o.pull; env.onClose = o.onClose; return true; },
  isOpen: function(){ return env.sheetOpen; }, close: function(why){ env.closes.push(why || ''); env.sheetOpen = false; if (env.onClose) env.onClose(why); }} : undefined; }
/* 누름 — 대상에서 뿌리, 문서 차례로 오른다(같은 Ev) */
function tap(el, o){ var e = new Ev('click', Object.assign({target: el}, o || {})); for (var x = el; x; x = x.parent) x.fire('click', e); doc.fire('click', e); return e; }
function boot(){
  win.esqSheet = sheet();
  (new Function('window', 'document', 'setTimeout', SRC))(win, doc, function(f){ env.timer = f; });
  return win;
}
"""


def _run(body):
    return _node("var SRC = " + json.dumps(ui.TALKBODY_JS) + ";\n" + _ENV + "(function(){ var out = [];\n" + body
                 + "\nconsole.log(JSON.stringify(out)); })();")


def test_mode_and_takes_are_pure():
    r = _run("var w = {}; (new Function('window', SRC))(w);"
             "var M = w.WDTalkBody.mode; out.push(M(true, true, true), M(true, false, true), M(false, true, true), M(false, false, false));"
             "var T = w.WDTalkBody.takes; out.push(T({button:0}), T({button:1}), T({button:0, ctrlKey:true}), T(null));")
    assert r == ["sheet", "modal", "modal", "attr", True, False, False, False]


def test_phone_title_tap_opens_the_sheet_and_blocks_the_link():
    """폰 — 제목 덩이 누름은 링크 기본(정보 면)을 막고 `.tk-bpin` 을 셸 시트에 연다. 다시 열면 그대로, 닫으면 닫힌다."""
    r = _run("var w = boot(); var e = tap(tt1); out.push(e.defaultPrevented, env.sheetOpen, env.sheetHtml, env.sheetLabel, env.modal,"
             " w.wdTalkBody.isOpen());"
             "tap(xbtn); out.push(env.sheetOpen, env.closes.slice(), w.wdTalkBody.isOpen());"
             "var e2 = tap(tt, {ctrlKey: true}); out.push(e2.defaultPrevented, env.sheetOpen);")
    assert r == [True, True, '<div class="tk-bpin">본문</div>', "이 대화를 시작한 이유", 0, True, False, [""], False, False, False]


def test_sheet_body_hands_the_finger_to_the_sheet():
    """본문에서 끌어도 시트가 구르고 닫히고 커진다(이슈 #20688) — 시트를 `pull` 로 열고, 시트 안 본문 칸은 넘침 막이를 푼다. 데스크톱
    모달의 막이는 남는다. 진짜 터치 손짓은 `tests/live/sheet-body-drag.mjs` 가 잰다."""
    assert _run("boot(); tap(tt1); out.push(env.pull);") == [True]
    css = open("web/talk.css", encoding="utf-8").read()
    assert ".sheet .tk-bpin .tk-bpb{overscroll-behavior-y:auto}" in css
    assert "overflow-y:auto;overscroll-behavior:contain" in css[css.index("\n.tk-bpin .tk-bpb{"):].split("}")[0]


def test_desktop_title_opens_the_modal_and_backdrop_esc_close():
    """넓은 창(또는 셸 시트 없음) — `<dialog>` 모달. 막 누름(대상이 dialog 자신)·Esc·[닫기]가 닫고, Enter 로도 연다."""
    r = _run("env.phone = false; var w = boot(); tap(title); out.push(env.modal, dlg.open);"
             "dlg.fire('click', new Ev('click', {target: pin})); out.push(dlg.open);"
             "dlg.fire('click', new Ev('click', {target: dlg})); out.push(dlg.open);"
             "var k = new Ev('keydown', {target: title, key: 'Enter'}); root.fire('keydown', k); out.push(k.defaultPrevented, dlg.open);"
             "var esc = new Ev('keydown', {key: 'Escape'}); win.fire('keydown', esc); out.push(esc.defaultPrevented, dlg.open);"
             "w.wdTalkBody.open(); tap(xbtn); out.push(dlg.open, env.sheetOpen);")
    assert r == [1, True, True, False, True, True, True, False, False, False]


def test_sheet_info_link_rewinds_the_sheet_then_moves_the_face():
    """시트 안 「정보 면 전체 보기」 — 링크 기본을 막고 시트를 닫은 뒤(기록 칸을 걷는다) popstate 에 `esqSwipe.faceGo`. 시한도 한 번만 간다."""
    r = _run("var w = boot(); tap(tt); var e = tap(link); out.push(e.defaultPrevented, env.sheetOpen, env.closes.slice(), env.went.slice());"
             "win.fire('popstate', {}); out.push(env.went.slice()); env.timer(); out.push(env.went, env.replaced);")
    assert r == [True, False, [""], [], ["/issues/7#info"], ["/issues/7#info"], []]


def test_modal_info_link_is_left_to_the_link():
    """모달 안 링크는 막지 않는다 — 데스크톱 링크 기본·폰 면 넘기기(`web/swipe.js`)가 간다."""
    r = _run("env.hasSheet = false; var w = boot(); tap(tt); var e = tap(link); out.push(dlg.open, e.defaultPrevented, env.went);")
    assert r == [True, False, []]


def test_more_toggle_presses_the_head_button_like_a_finger():
    """껍데기 머리 ⋮ 가 부르는 `wdTalkMore.toggle` — 칸의 `.tk-hmore` 를 `detail` 1 로 눌러 메뉴를 여닫고 열림을 돌려준다."""
    r = _run("var w = boot(); out.push(w.wdTalkMore.toggle(), env.press, w.wdTalkMore.isOpen(), w.wdTalkMore.open(), w.wdTalkMore.toggle(),"
             " w.wdTalkMore.open());")
    assert r == [True, 1, True, True, False, True]


def test_esc_goes_through_kb0_and_gives_focus_back():
    """겹친 층 Esc(이슈 #20292) — 키 바탕(`_kb0`)이 있으면 `takeEsc` 로 받고, 닫은 뒤 `giveBack(층, 연 자리, 머리 제목)` 으로 포커스를 돌린다.
    앞 층이 받은 Esc(takeEsc 가 false)는 비킨다."""
    r = _run("env.phone = false; doc.activeElement = title; var gb = [], take = false;"
             "win._kb0 = {takeEsc: function(e){ if (!take) return false; e.preventDefault(); return true; },"
             " giveBack: function(l, o, f){ gb.push([l === dlg, o === title, f === title]); }};"
             "var w = boot(); tap(title); win.fire('keydown', new Ev('keydown', {key: 'Escape'})); out.push(dlg.open, gb.length);"
             "take = true; win.fire('keydown', new Ev('keydown', {key: 'Escape'})); out.push(dlg.open, gb);")
    assert r == [True, 0, False, [[True, True, True]]]
