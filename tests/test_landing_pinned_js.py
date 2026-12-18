"""web/landing.js `pinned()` — 칸이 붙는 띠 안에 서는 화면(할 일의 갈래 띠)은 칸 자신이 아니라 가장 가까운 붙는 조상이 붙는다.
행이 그 띠 밑에 묻히지 않게 위를 띠 높이만큼 비워 굴리는지, 칸 자신이 붙는 화면(설정)은 그대로인지, 아무것도 안 붙으면 PAD 만 비우는지 잰다."""
import json

import ui
from test_sessionchat_js import _node

_JS = r"""
function mk(pos, rect, parent){ return {pos: pos, rect: rect, parentElement: parent || null}; }
function run(barParentPos, barPos, rowRect, floors){
  var scrolls = [], body = {};
  var band = mk(barParentPos, {top: 0, bottom: 48});           /* 띠: 위 0 ~ 아래 48 */
  var bar = mk(barPos, {top: 4, bottom: 40}, band);            /* 띠 안의 칸 */
  band.parentElement = {pos: 'static', parentElement: body};
  var row = {rect: rowRect || {top: 20, bottom: 70}, hasAttribute: function(){ return false; }, setAttribute: function(){}, removeAttribute: function(){},
    addEventListener: function(){}, removeEventListener: function(){}, contains: function(){ return true; }, focus: function(){}};
  row.getBoundingClientRect = function(){ return row.rect; };
  bar.getBoundingClientRect = function(){ return bar.rect; };
  band.getBoundingClientRect = function(){ return band.rect; };
  var win = {scrollY: 100, innerHeight: 800, scrollTo: function(x, y){ scrolls.push(y); },
    matchMedia: function(){ return {matches: true}; }, addEventListener: function(){}};
  var doc = {body: body, querySelector: function(s){ return s === '[data-wd-fbar]' ? bar : null; }, querySelectorAll: function(s){ return /fabmain/.test(s) ? (floors || []).map(function(f){
      return {pos: f.pos, parentElement: body, getBoundingClientRect: function(){ return f; }}; }) : []; },
    hasFocus: function(){ return true; }};
  var gcs = function(el){ return {position: el.pos || 'static', scrollMarginBottom: '0'}; };
  new Function('window', 'document', 'getComputedStyle', SRC)(win, doc, gcs);
  win.wdLand.mark(row);
  return scrolls;
}
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.LANDING_JS)};\n" + _JS + "\n(function(){\n" + scenario + "\n})();")


def test_pinned_ancestor_clears_the_sticky_band():
    """칸은 안 붙고 띠가 붙는다 — 행(화면 위 20)은 띠 아래(48)+PAD(8) 밑으로 굴려 내려진다: 100 + 20 - 56."""
    got = _run("console.log(JSON.stringify(run('sticky', 'static')));")
    assert got == [64]


def test_bar_itself_sticky_and_nothing_sticky():
    """칸 자신이 붙으면 칸 아래(40)+PAD, 아무것도 안 붙으면 PAD 만 비운다 — 둘 다 옛 길 그대로."""
    got = _run("console.log(JSON.stringify([run('static', 'sticky'), run('static', 'static')]));")
    assert got[0] == [72]            # 100 + 20 - (40 + 8)
    assert got[1] == []             # 행(20~70)이 PAD(8) 밑·바닥 안이라 이미 한 화면에 있고 칸은 안 붙어 굴리지 않는다


def test_phone_tabs_and_fab_are_the_floor():
    """폰 하단 탭과 ＋ 는 화면에 떠 있다 — 바닥 근처 행(731~790)은 이미 보이는 것이 아니라 그 위로 굴린다. 행과 가로로 안 겹치는 것
    (데스크톱 레일의 「빠른 액션」)과 안 붙은 것은 바닥이 아니다."""
    row = "{top: 700, bottom: 780, left: 27, right: 363}"
    fab = "{pos: 'fixed', top: 690, bottom: 740, left: 334, right: 382, height: 50}"
    rail = "{pos: 'fixed', top: 690, bottom: 740, left: 0, right: 20, height: 50}"
    flow = "{pos: 'static', top: 690, bottom: 740, left: 0, right: 390, height: 50}"
    got = _run("console.log(JSON.stringify([" + ", ".join(
        f"run('static', 'static', {row}, {f})" for f in ("[]", f"[{fab}]", f"[{rail}]", f"[{flow}]")) + "]));")
    assert got[0] == [] and got[2] == [] and got[3] == []
    assert got[1] == [792]           # 칸(위 4)과 행이 한 화면에 안 든다(780 - 4 > 690 - 16) — 행을 위로: 100 + 700 - 8


def test_mark_follows_the_row_until_the_person_takes_over():
    """표시한 뒤 위에 늦은 조각이 차 행이 화면 밖으로 밀리면 다시 굴린다(할 일 화면). 사람이 누르거나 굴리거나 글쇠를 치면 놓고,
    표시가 떨어지면 놓는다."""
    js = f"var SRC = {json.dumps(ui.LANDING_JS)};\n" + r"""
function boot(){
  var scrolls = [], ev = {}, ros = [], at = false, body = {};
  var row = {rect: {top: 700, bottom: 760}, isConnected: true, hasAttribute: function(n){ return n === 'data-wd-at' ? at : true; },
    setAttribute: function(n){ if (n === 'data-wd-at') at = true; }, removeAttribute: function(n){ if (n === 'data-wd-at') at = false; },
    addEventListener: function(){}, removeEventListener: function(){}, contains: function(){ return true; }, focus: function(){},
    getBoundingClientRect: function(){ return this.rect; }};
  function RO(f){ this.f = f; this.on = false; ros.push(this); }
  RO.prototype.observe = function(){ this.on = true; }; RO.prototype.disconnect = function(){ this.on = false; };
  var win = {scrollY: 0, innerHeight: 900, scrollTo: function(x, y){ scrolls.push(y); }, matchMedia: function(){ return {matches: true}; },
    addEventListener: function(n, f){ (ev[n] = ev[n] || []).push(f); }, ResizeObserver: RO};
  var doc = {body: body, querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }, hasFocus: function(){ return true; }};
  new Function('window', 'document', 'getComputedStyle', SRC)(win, doc, function(){ return {position: 'static', scrollMarginBottom: '0'}; });
  win.wdLand.mark(row);
  return {scrolls: scrolls, row: row, off: function(){ at = false; }, fire: function(n){ (ev[n] || []).forEach(function(f){ f(); }); },
    grow: function(){ ros.forEach(function(r){ if (r.on) r.f(); }); }, on: function(){ return ros.filter(function(r){ return r.on; }).length; }};
}
(function(){
  var out = {}, w = boot();
  w.grow(); out.still = w.scrolls.slice();                 // 높이만 바뀌고 행은 화면 안 — 안 굴린다
  w.row.rect = {top: 1348, bottom: 1408}; w.grow(); out.pushed = w.scrolls.slice();
  ['pointerdown', 'keydown', 'wheel', 'touchstart'].forEach(function(n){ var x = boot(); x.fire(n); x.row.rect = {top: 1348, bottom: 1408}; x.grow(); out[n] = x.scrolls.slice(); });
  var y = boot(); y.off(); y.grow(); out.unmarked = y.on();
  w.fire('wheel');
  console.log(JSON.stringify(out));
})();"""
    got = _node(js)
    assert got["still"] == [] and got["pushed"] == [1340]
    assert all(got[n] == [] for n in ("pointerdown", "keydown", "wheel", "touchstart"))
    assert got["unmarked"] == 0
