"""대화 면 흐름 글자 크기(이슈 #2245 판 2 Task 7) — 머리 단추 마크업·CSS 계약·`web/talkzoom.js` 동작(node 가짜 DOM).

가짜 DOM(`_ZOOM`)은 이 파일 안에 둔다 — 공용 `_HARNESS`/`_MINI` 는 자손 고르개·class 달기·줄 기하를 못 본다. 뿌리·머리 줄
(`.hd` 안 단추 셋 + 좁은 창 단추)·흐름 상자(`.sc-body` > `.sc-log` > 줄)·올리는 중 칸·바닥 칸을 짓고, 듣개는 대상에서 뿌리를
거쳐 문서까지 거슬러 부른다. 문서에 단 `wheel`·`touch*` 듣개는 브라우저처럼 `{passive:false}` 가 아니면 `preventDefault` 가
먹지 않는다. 줄 높이는 `--fz` 비례(fz/14 × 100px), 흐름 상자 `clientHeight` 500(사전 점검 P20)."""
import json
import re

import ui
import talkview
from test_sessionchat_js import _node


_ZOOM = r"""
var store = {}, timers = [], buzz = [], root, head, body, log, dock, pend, docL = [];
function El(tag, cls){
  var self = this;
  this.tagName = tag; this.cls = {}; this.attrs = {}; this.children = []; this.parentNode = null; this.L = [];
  this.disabled = false; this.textContent = ''; this.st = {};
  (cls || '').split(' ').forEach(function(c){ if (c) self.cls[c] = 1; });
  this.classList = {
    contains: function(c){ return !!self.cls[c]; },
    add: function(c){ self.cls[c] = 1; },
    remove: function(c){ delete self.cls[c]; },
    toggle: function(c, f){ var on = f === undefined ? !self.cls[c] : !!f; if (on) self.cls[c] = 1; else delete self.cls[c]; return on; }
  };
  this.style = {setProperty: function(k, v){ self.st[k] = v; if (k === '--fz') self.style.fz = v; }};
}
El.prototype.appendChild = function(c){ c.parentNode = this; this.children.push(c); return c; };
El.prototype.setAttribute = function(k, v){ v = String(v); if (k === 'class') { this.cls = {}; var s = this; v.split(' ').forEach(function(c){ if (c) s.cls[c] = 1; }); } else this.attrs[k] = v; };
El.prototype.getAttribute = function(k){ return k in this.attrs ? this.attrs[k] : null; };
El.prototype.removeAttribute = function(k){ delete this.attrs[k]; };
El.prototype.addEventListener = function(t, f, o){ this.L.push({t: t, f: f, o: o}); };
/* 고르개 — 쉼표로 가른 단순 고르개(`tag`·`.a.b`·`[k]`·`[k=v]`·`[k="v"]`)만. 자손 고르개는 던진다 */
function one(el, s){
  s = s.trim();
  if (/\s|>/.test(s)) throw new Error('고르개: ' + s);
  var m, rest = s;
  while (rest) {
    if ((m = /^\.([\w-]+)/.exec(rest))) { if (!el.cls[m[1]]) return false; }
    else if ((m = /^\[([\w-]+)(?:="?([^"\]]*)"?)?\]/.exec(rest))) {
      var v = el.getAttribute(m[1]);
      if (v === null || (m[2] !== undefined && v !== m[2])) return false;
    }
    else if ((m = /^([a-z]+)/i.exec(rest))) { if (el.tagName.toLowerCase() !== m[1].toLowerCase()) return false; }
    else throw new Error('고르개: ' + s);
    rest = rest.slice(m[0].length);
  }
  return true;
}
El.prototype.matches = function(s){ var el = this; return s.split(',').some(function(x){ return one(el, x); }); };
El.prototype.closest = function(s){ for (var e = this; e; e = e.parentNode) if (e.matches(s)) return e; return null; };
El.prototype.querySelector = function(s){
  for (var i = 0; i < this.children.length; i++) {
    var c = this.children[i];
    if (c.matches(s)) return c;
    var d = c.querySelector(s); if (d) return d;
  }
  return null;
};
El.prototype.contains = function(n){ for (var e = n; e; e = e.parentNode) if (e === this) return true; return false; };
El.prototype.focus = function(){ focused = this; };
var focused = null;
function mk(tag, cls, parent, attrs){
  var e = new El(tag, cls); if (parent) parent.appendChild(e);
  for (var k in (attrs || {})) e.setAttribute(k, attrs[k]);
  return e;
}
/* 기하 — 줄 높이는 뿌리 `--fz` 에 비례, 흐름 상자 위 끝은 화면 100px */
function fzNow(){ return parseFloat(root.style.fz || '14px'); }
function lineH(){ return fzNow() / 14 * 100; }
function boxRect(){ return {top: 100, bottom: 600, height: 500}; }
function lineTop(i){ return Math.round((100 + i * lineH() - body.scrollTop) * 1000) / 1000; }
var fDoc = {
  getElementById: function(id){ return id === 'sessionchat' ? root : null; },
  createElement: function(t){ return new El(t.toUpperCase()); },
  addEventListener: function(t, f, o){ docL.push({t: t, f: f, o: o}); }
};
var fStore = {
  getItem: function(k){ return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
  setItem: function(k, v){ store[k] = String(v); }
};
var fNav = {vibrate: function(ms){ buzz.push(ms); return true; }};
/* 가짜 전역은 다른 이름으로 짓고 스크립트에 인자로 묶는다 — node 의 진짜 전역(`navigator` 등)은 덮어쓸 수 없다 */
function fSet(f, ms){ timers.push({f: f, ms: ms}); return timers.length; }
function fClear(id){ if (id && timers[id - 1]) timers[id - 1].f = null; }
var clock = 0, fDate = {now: function(){ return clock; }};
function tick(){ timers.forEach(function(x){ var f = x.f; x.f = null; if (f) f(); }); }
var fWin = {localStorage: fStore, navigator: fNav};
function boot(opts){
  root = mk('DIV', 'sc talk', null, {id: 'sessionchat'});
  head = mk('HEADER', 'hd', root);
  var g = mk('DIV', 'tk-fz', head);
  mk('BUTTON', 'btn ghost', g, {'data-fz': 'down'});
  mk('BUTTON', 'btn ghost tk-fzv', g, {'data-fz': 'reset'}).textContent = '100%';
  mk('BUTTON', 'btn ghost', g, {'data-fz': 'up'});
  mk('BUTTON', 'btn ghost tk-fz1', head, {'data-fz': 'pop', 'aria-expanded': 'false'}).textContent = '100%';
  body = mk('DIV', 'sc-body', root);
  var st = 0;
  Object.defineProperty(body, 'clientHeight', {get: function(){ return 500; }});
  Object.defineProperty(body, 'scrollHeight', {get: function(){ return Math.max(500, ((opts.lines || 0) * lineH())); }});
  Object.defineProperty(body, 'scrollTop', {get: function(){ return st; },
    set: function(v){ st = Math.max(0, Math.min(v, body.scrollHeight - body.clientHeight)); }});
  body.getBoundingClientRect = boxRect;
  log = mk('DIV', 'sc-log', body);
  for (var i = 0; i < (opts.lines || 0); i++) {
    (function(i){
      var l = mk('DIV', 'ln say', log, {'data-k': 'k' + i});
      l.getBoundingClientRect = function(){ var t = 100 + i * lineH() - body.scrollTop; return {top: t, bottom: t + lineH(), height: lineH()}; };
    })(i);
  }
  pend = mk('DIV', 'tk-pend', root);
  dock = mk('DIV', 'sc-dockwrap', root);
  mk('TEXTAREA', '', dock);
  if (opts.store !== undefined && opts.store !== null) store['talk:fz'] = opts.store;
  new Function('window', 'document', 'localStorage', 'navigator', 'setTimeout', 'clearTimeout', 'Date', SRC)(
    fWin, fDoc, fStore, fNav, fSet, fClear, fDate);
  talkZoom = fWin.talkZoom;
}
var talkZoom;
/* 이벤트 — 문서 잡기 단계(capture) 듣개 먼저, 그다음 대상에서 뿌리까지 거슬러, 끝에 문서. 문서의 wheel·touch* 는
   passive:false 가 아니면 막기가 먹지 않는다. `cancelable:false` 인 이벤트를 막으려 하면 브라우저처럼 먹지 않고 경고(`ignored`)만
   남는다. `stopPropagation` 은 그 뒤 차례를 끊는다 */
var PASSIVE_DOC = {wheel: 1, touchstart: 1, touchmove: 1}, ignored = 0;
function capt(o){ return o === true || !!(o && typeof o === 'object' && o.capture); }
function fire(type, target, props){
  var ev = {type: type, target: target, defaultPrevented: false, cancelable: true}, stop = false;
  for (var k in (props || {})) ev[k] = props[k];
  ev.stopPropagation = function(){ stop = true; };
  function call(ls, isDoc, capture){
    ls.forEach(function(x){
      if (x.t !== type || stop || capt(x.o) !== capture) return;
      var passive = x.o && typeof x.o === 'object' && x.o.passive !== undefined ? x.o.passive : (isDoc && PASSIVE_DOC[type]);
      ev.preventDefault = passive ? function(){} : function(){ if (ev.cancelable) ev.defaultPrevented = true; else ignored++; };
      x.f.call(null, ev);
    });
  }
  call(docL, true, true);
  for (var e = target; e && !stop; e = e.parentNode) call(e.L, false, false);
  call(docL, true, false);
  return ev.defaultPrevented;
}
function btn(v){ return root.querySelector('[data-fz="' + v + '"]'); }
function txt(v){ return btn(v).textContent; }
function dis(v){ return btn(v).disabled; }
function attr(v, n){ return btn(v).getAttribute(n); }
function click(v){ return fire('click', btn(v)); }
function key(k){ return fire('keydown', root, {key: k}); }
function wheel(t, dy, ctrl){ return fire('wheel', t, {deltaY: dy, ctrlKey: !!ctrl, metaKey: false}); }
/* `t` 가 [첫 손가락 자리, 둘째 손가락 자리] 면 손가락마다 제 `target` 을 갖고, 이벤트 대상은 새로 닿은 둘째 손가락 자리다 */
function touch(type, t, dists, more){
  var ts0 = Array.isArray(t) ? t : [t, t], tg = ts0[ts0.length - 1];
  var ts = dists === null ? [{clientX: 10, clientY: 10, target: ts0[0]}]
         : dists.map(function(d){ return [{clientX: 0, clientY: 0, target: ts0[0]}, {clientX: d, clientY: 0, target: ts0[1]}]; })[0] || [];
  var p = {touches: ts};
  for (var k in (more || {})) p[k] = more[k];
  return fire(type, tg, p);
}
var SRC = """ + json.dumps(ui.TALKZOOM_JS) + ";\n"


def test_page_has_zoom_buttons_and_script():
    html = talkview._zoom_html()
    for v in ("down", "reset", "up", "pop"):
        assert f'data-fz="{v}"' in html
    assert 'aria-label="글자 작게"' in html and 'aria-label="글자 크게"' in html and ">100%<" in html
    assert '>remove</span>' in html and '>add</span>' in html                  # ui.icon 꼴 — 아이콘 그물이 소스에서 이름을 찾는다
    assert "talk:fz" in ui.TALKZOOM_JS and "#sessionchat" not in ui.TALKZOOM_JS


def test_flow_only_font_tokens():
    css = ui.TALK_CSS
    assert "#sessionchat.talk>.sc-body,#sessionchat.talk>.tk-pend{--fs-body:var(--fz,14px)" in css
    assert "touch-action:pan-x pan-y" in css
    assert ".hd{" in css and "--fz" not in css.split("#sessionchat.talk>.hd{")[1].split("}")[0]


# node 시나리오(하네스 `_ZOOM` 은 이 파일에 둔다). 각 시나리오는 마지막에 JSON 을 console.log 한다.
def test_zoom_steps_store_and_disable_ends():
    r = _node(_ZOOM + "boot({}); talkZoom.set(16, false); var a=[root.style.fz, txt('reset'), store['talk:fz']];"
              " talkZoom.step(9, false); a.push(talkZoom.get(), dis('up')); talkZoom.step(-99, false);"
              " a.push(talkZoom.get(), dis('down')); console.log(JSON.stringify(a));")
    assert r == ["16px", "114%", "16", 24, True, 8, True]


def test_zoom_bad_store_defaults_to_14():
    for bad in ("x", "13", "30", None):
        r = _node(_ZOOM + f"boot({{store: {json.dumps(bad)}}}); console.log(JSON.stringify(talkZoom.get()));")
        assert r == 14


def test_ctrl_wheel_on_flow_steps_per_100():
    r = _node(_ZOOM + "boot({}); var p=[]; p.push(wheel(body, -60, true)); p.push(talkZoom.get());"
              " p.push(wheel(body, -60, true)); p.push(talkZoom.get()); p.push(wheel(body, -200, false));"
              " p.push(wheel(head, -200, true)); p.push(talkZoom.get()); console.log(JSON.stringify(p));")
    assert r == [True, 14, True, 16, False, False, 16]       # wheel(...) 은 preventDefault 했나


def test_pinch_on_flow_steps_by_ratio():
    r = _node(_ZOOM + "boot({}); var p=[]; p.push(touch('touchstart', body, [100])); p.push(touch('touchmove', body, [116]));"
              " p.push(talkZoom.get()); p.push(touch('touchmove', body, [100])); p.push(talkZoom.get()); console.log(JSON.stringify(p));")
    assert r == [True, True, 16, True, 14]


def test_pinch_state_clears_on_cancel_and_single_touch_is_left_alone():
    r = _node(_ZOOM + "boot({}); var p=[]; touch('touchstart', body, [100]); touch('touchcancel', body, []);"
              " p.push(touch('touchmove', body, [200])); p.push(talkZoom.get());"
              " p.push(touch('touchstart', body, null)); p.push(touch('touchstart', dock, [100]));"
              " p.push(touch('touchmove', dock, [200])); p.push(talkZoom.get()); console.log(JSON.stringify(p));")
    assert r == [False, 14, False, False, False, 14]          # touch(...) 은 preventDefault 했나 · 거리 null = 한 손가락


def test_zoom_keeps_the_reading_line():
    r = _node(_ZOOM + "boot({lines: 30}); body.scrollTop = 1000; var before = lineTop(10);"
              " talkZoom.set(20, false); console.log(JSON.stringify([lineTop(10) === before, body.scrollTop !== 1000]));")
    assert r == [True, True]


def test_pop_button_opens_and_escape_closes():
    r = _node(_ZOOM + "boot({}); click('pop'); var a=[root.cls.fzpop === 1, attr('pop', 'aria-expanded')];"
              " key('Escape'); a.push(!root.cls.fzpop, attr('pop', 'aria-expanded')); console.log(JSON.stringify(a));")
    assert r == [True, "true", True, "false"]


# ── 계획 밖 덧붙임: 위 시나리오가 안 잡는 경계 ───────────────────────────────────────────────

def test_flow_box_scales_inherited_text_and_shell_md_and_anchors_floats():
    """흐름 상자 규칙은 body 15px 을 물려받던 글(말풍선·도구 줄 이름)도 같은 비율로 키운다(사전 점검 P5 — 100% 에서 15px).
    셸 `.md` 고정 크기는 흐름 안에서 덮고, 뜬 칸·알약의 자리 기준은 뿌리다(P8)."""
    css = ui.TALK_CSS
    rule = css.split("#sessionchat.talk>.sc-body,#sessionchat.talk>.tk-pend{")[1].split("}")[0]
    assert "font-size:calc(var(--fz,14px) * 15 / 14)" in rule
    assert ("#sessionchat.talk>.sc-body .md,#sessionchat.talk>.sc-body .ln.mine .txt,"
            "#sessionchat.talk>.sc-body .ln.other .txt{font-size:var(--fs-body)}") in css   # 이슈 2414 — 본문 한 단계
    assert "#sessionchat.talk>.sc-body .md pre{font-size:var(--fs-meta)}" in css
    assert "#sessionchat.talk{position:relative}" in css
    assert "#sessionchat.talk.fzpop .tk-fz{display:inline-flex}" in css


def test_decision_card_goal_and_see_follow_body_step_and_autosize_is_off():
    """이슈 #20006 — 대화 결정 카드의 목적 줄·볼 것 알약은 셸 공용 13px 고정 대신 본문 단계(`--fs-body`, `--fz` 비례)를 따르고,
    셸 body 는 접두·접두 없는 text-size-adjust 둘 다 100% 로 둬 폰 브라우저 글자 자동 확대를 끈다. 셸 공용 규칙(이슈 화면 카드도 씀)은 13px 그대로."""
    assert "#sessionchat.talk .dc .dgoal,#sessionchat.talk .dc .dsee a{font-size:var(--fs-body)}" in ui.TALK_CSS
    body = ui.CSS.split("\nbody{", 1)[1].split("}", 1)[0]
    assert "-webkit-text-size-adjust:100%" in body
    assert re.search(r"(?<![-\w])text-size-adjust:100%", body)
    assert ".dgoal{margin:0 0 4px;font-size:13px;" in ui.CSS



def test_head_buttons_step_reset_and_show_then_hide_the_size():
    """머리 단추 셋과 표시 알약 — [+] 한 단계, 가운데는 14px 로, 알약 글은 「글자 nnpx」이고 1000ms 뒤 빈다."""
    r = _node(_ZOOM + "boot({}); click('up'); click('up'); var z = root.querySelector('.tk-zind');"
              " var a=[talkZoom.get(), z.textContent, z.getAttribute('role'), timers.map(function(t){ return t.ms; }).pop()];"
              " click('reset'); a.push(talkZoom.get(), txt('pop'), attr('reset', 'aria-label')); tick(); a.push(z.textContent);"
              " click('down'); a.push(talkZoom.get(), attr('pop', 'aria-label')); console.log(JSON.stringify(a));")
    assert r == [18, "글자 18px", "status", 1000, 14, "100%", "글자 크기 100%, 누르면 기본 크기로", "", 12,
                 "흐름 글자 크기 86%, 조정 칸 열기"]


def test_zoom_at_bottom_stays_at_bottom():
    """맨 아래(빈 틈 ≤ 48px)에서 키우면 맨 아래에 남는다 — 줄 붙들기가 아니라 끝 붙들기다."""
    r = _node(_ZOOM + "boot({lines: 30}); body.scrollTop = 2460; talkZoom.set(24, false);"
              " console.log(JSON.stringify(Math.round(body.scrollHeight - body.scrollTop - body.clientHeight)));")
    assert r == 0


def test_pop_closes_on_outside_press_but_not_inside():
    """좁은 창 뜬 칸 — 칸 안 [+] 는 닫지 않고, 흐름을 누르면 닫는다."""
    r = _node(_ZOOM + "boot({}); click('pop'); click('up'); var a=[root.cls.fzpop === 1, talkZoom.get()];"
              " fire('click', body); a.push(!root.cls.fzpop, attr('pop', 'aria-expanded'), txt('pop')); console.log(JSON.stringify(a));")
    assert r == [True, 16, True, "false", "114%"]


def test_pinch_buzzes_only_when_the_step_changes_and_ios_gesture_only_on_flow():
    """끝(24px)에서 더 벌려도 진동하지 않는다. iOS gesture* 는 흐름 위에서만 막는다. 세 손가락은 집기를 끊는다."""
    r = _node(_ZOOM + "boot({store: '22'}); touch('touchstart', body, [100]); touch('touchmove', body, [120]);"
              " touch('touchmove', body, [140]); var a=[talkZoom.get(), buzz.slice()];"
              " a.push(fire('gesturestart', body), fire('gesturechange', body), fire('gesturestart', dock));"
              " fire('touchstart', body, {touches: [{clientX:0,clientY:0},{clientX:100,clientY:0},{clientX:50,clientY:50}]});"
              " a.push(fire('touchmove', body, {touches: [{clientX:0,clientY:0},{clientX:200,clientY:0}]}));"
              " console.log(JSON.stringify(a));")
    assert r == [24, [10], True, True, False, False]


# ── 고침 1(리뷰 판정): 섞인 손가락 자리·막을 수 없는 터치·휠 나머지 비우기·나쁜 기억 고쳐 쓰기·Esc 가로채기 ─────────────

def test_pinch_with_any_finger_on_flow_is_taken_in_either_order():
    """한 손가락이라도 흐름 위에 있으면 집기를 받는다 — 흐름 먼저·바닥 칸 다음이든 그 반대든. 흐름 상자의 touch-action 이
    이미 브라우저 확대를 막으니, 둘째 손가락 자리만 보면 「흐름 먼저, 바닥 칸 다음」이 아무 일도 안 하는 손짓이 된다.
    머리 줄·바닥 칸에만 닿은 집기는 건드리지 않는다(브라우저 확대 그대로)."""
    r = _node(_ZOOM + "boot({}); var p=[];"
              " p.push(touch('touchstart', [body, dock], [100]), touch('touchmove', [body, dock], [116]), talkZoom.get());"
              " touch('touchend', [body, dock], []);"
              " p.push(touch('touchstart', [dock, body], [100]), touch('touchmove', [dock, body], [116]), talkZoom.get());"
              " touch('touchend', [dock, body], []);"
              " p.push(touch('touchstart', [head, dock], [100]), touch('touchmove', [head, dock], [200]), talkZoom.get());"
              " console.log(JSON.stringify(p));")
    assert r == [True, True, 16, True, True, 18, False, False, 18]


def test_non_cancelable_touch_is_not_blocked_but_still_steps():
    """굴리기가 이미 시작돼 막을 수 없는 터치(`cancelable:false`)는 막으려 하지 않는다(브라우저 콘솔 경고) — 크기는 바뀐다."""
    r = _node(_ZOOM + "boot({}); var p=[touch('touchstart', body, [100], {cancelable: false}),"
              " touch('touchmove', body, [116], {cancelable: false}), talkZoom.get(), ignored];"
              " console.log(JSON.stringify(p));")
    assert r == [False, False, 16, 0]


def test_wheel_sum_resets_on_direction_flip_and_after_idle():
    """Ctrl+휠 모은 양은 굴리는 방향이 바뀌거나 300ms 넘게 쉬면 비운다 — 앞 손짓의 나머지가 다음 한 단계를 앞당기지 않는다."""
    r = _node(_ZOOM + "boot({}); wheel(body, -90, true); wheel(body, 90, true); wheel(body, 20, true); var p=[talkZoom.get()];"
              " clock += 400; wheel(body, 95, true); p.push(talkZoom.get()); console.log(JSON.stringify(p));")
    assert r == [12, 12]


def test_bad_store_is_rewritten_to_the_default():
    """단계 밖 기억(13px)은 묶을 때 14 로 고쳐 쓴다 — 기억도 화면과 같은 값이다."""
    r = _node(_ZOOM + "boot({store: '13'}); console.log(JSON.stringify([store['talk:fz'], root.style.fz, txt('reset')]));")
    assert r == ["14", "14px", "100%"]


def test_escape_closing_pop_does_not_reach_the_shell_escape():
    """뜬 칸을 닫는 Esc 는 먼저 달린 셸 문서 듣개(`keys.js`·`fab.js` 의 Esc)에 닿지 않는다. 칸이 닫혀 있으면 그대로 닿는다."""
    r = _node(_ZOOM + "var shell = 0; fDoc.addEventListener('keydown', function(e){ if (e.key === 'Escape') shell++; });"
              " boot({}); click('pop'); key('Escape'); var a=[shell, !root.cls.fzpop]; key('Escape'); a.push(shell);"
              " console.log(JSON.stringify(a));")
    assert r == [0, True, 1]


def test_escape_after_widening_with_pop_left_open_reaches_the_shell():
    """좁은 창에서 칸을 연 채 창을 넓히면 백분율 단추가 숨고(`offsetParent` null) 뜬 칸도 없다 — 그 Esc 는 셸에 닿고 남은 표는
    지워진다(최종 리뷰 Minor: 보이지 않는 칸이 Esc 한 번을 먹었다)."""
    r = _node(_ZOOM + "var shell = 0; fDoc.addEventListener('keydown', function(e){ if (e.key === 'Escape') shell++; });"
              " boot({}); click('pop'); root.querySelector('.tk-fz1').offsetParent = null;"
              " key('Escape'); console.log(JSON.stringify([shell, !root.cls.fzpop]));")
    assert r == [1, True]


# 폭 규칙(Task 8, 판단 32) — 같은 「대화 면 CSS 계약」 파일에 둔다
def test_width_rule_lifts_the_column_cap_and_caps_only_text_blocks():
    css = ui.TALK_CSS
    assert "body:has(#sessionchat.talk){--colcap:none}" in css
    assert "max-width:min(85%,160ch)" in css
    sel = css.split("{max-width:160ch}")[0].rsplit("}", 1)[-1]               # 160ch 규칙의 고르개 목록
    assert ".ln.say .md>" in sel and ".ln.hist .tx" in sel
    assert ".out" not in sel and ".sc-dockwrap" not in sel and ".ln.tool" not in sel


def test_width_rule_is_wide_window_only_and_keeps_the_phone_bubble():
    """160ch·말풍선 `min(85%,160ch)` 는 넓은 창 질의 안에만 있고(판 1 폰 판정의 반대), 판 1 의 폰 말풍선 `min(85%,560px)` 는
    질의 밖 기본값으로 남아 질의보다 앞에 온다(같은 특이도 — 뒤에 오는 넓은 창 값이 이긴다). 주석은 빼고 센다."""
    import re
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    q = "@media (min-width:1180px),(pointer:fine){"
    blocks = [b.split("\n}")[0] for b in css.split(q)[1:]]                  # 같은 질의는 그림 칸·덮개 단추(#2331)도 쓴다
    block = next(b for b in blocks if "160ch" in b)
    assert sum("160ch" in b for b in blocks) == 1
    assert block.count("}") == 2                                              # 질의 안 규칙 둘 — 질의가 비거나 일찍 닫히면 깨진다
    assert "{max-width:160ch}" in block and "#sessionchat.talk .ln.mine>div{max-width:min(85%,160ch)}" in block
    assert css.count("{max-width:160ch}") == 1 and css.count("min(85%,160ch)") == 1
    phone = "#sessionchat.talk .ln.mine>div{justify-self:end;min-width:0;max-width:min(85%,560px);"
    assert phone in css and css.index(phone) < css.index(q)


def test_column_cap_is_lifted_only_on_the_talk_face():
    """`--colcap` 을 푸는 선언은 대화 면 뿌리를 가진 body 에만 걸린다 — 다른 화면은 셸 상한(1200·1280)을 그대로 받는다.
    대화 면 CSS 는 대화 면 페이지만 싣고, 셸 CSS 의 `--colcap:none` 은 집중 보기(`html.zen`) 하나뿐이다."""
    import pathlib
    import re
    nocomment = lambda t: re.sub(r"/\*.*?\*/", "", t, flags=re.S)
    decls = re.findall(r"([^{}]*)\{[^{}]*--colcap\s*:[^{}]*\}", nocomment(ui.TALK_CSS))
    assert [d.strip() for d in decls] == ["body:has(#sessionchat.talk)"]
    wd = pathlib.Path(__file__).resolve().parent.parent
    users = sorted(p.name for p in wd.glob("*.py") if "TALK_CSS" in p.read_text(encoding="utf-8") and p.name != "ui.py")
    assert users == ["talkview.py"]
    shell = (wd / "web" / "shell.css").read_text(encoding="utf-8")
    assert [d.strip() for d in re.findall(r"([^{};]*)\{--colcap:none\}", nocomment(shell))] == ["html.zen body"]


def test_zoom_pill_hides_while_the_pop_panel_is_open():
    """뜬 칸이 열려 있으면 「글자 nnpx」 알약을 숨긴다 — 칸(z 10)이 알약(z 4)을 반쯤 덮었다(Task 9 폰 캡처)."""
    assert "#sessionchat.talk.fzpop .tk-zind{display:none}" in ui.TALK_CSS


def test_flow_row_heights_and_gaps_follow_the_font_size():
    """이슈 #2326 — 글자만 줄고 px 고정 줄 높이·여백이 남아 57% 에서도 한 화면 줄 수가 그대로였다. 흐름 상자 안 세로 길이는
    `--zk`(글자 크기/14, 100% 에서 1px) 배수이고, 누르는 줄(묶음 머리·접힌 글·도구 줄)은 터치에서 24px 아래로 안 내린다."""
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    assert "#sessionchat.talk>.sc-body,#sessionchat.talk>.tk-pend{--zk:calc(var(--fz,14px) / 14);--rowz:calc(var(--zk) * 32);--hit:0px}" in css
    # 터치 블록은 여럿이다(결정 카드 그림 지우기 단추도 제 블록을 둔다, 이슈 #2403) — 그중 하나가 줄 높이를 정한다
    coarse = [blk.split("}")[0] for blk in css.split("@media (pointer:coarse){")[1:]]
    assert any("--rowz:calc(var(--zk) * 48);--hit:24px" in blk for blk in coarse)   # 셸 `.sc` 의 터치 --row 48 과 같은 100% 값
    tap = "min-height:max(var(--hit,0px),var(--rowz,var(--row)))"
    for sel in ("#sessionchat.talk .tb .tg{", "#sessionchat.talk details.ln.fold>summary{"):
        assert tap in css.split(sel, 1)[1].split("}")[0], sel
    assert "#sessionchat.talk .ln.tool{min-height:max(var(--hit,0px),calc(var(--zk,1px) * 24))}" in css
    assert "margin:calc(var(--zk,1px) * 24) 16px calc(var(--zk,1px) * 8)" in css.split("#sessionchat.talk .seam{", 1)[1].split("}")[0]
    # 셸 `.ln` 4px 를 덮는 규칙은 제 세로 여백을 따로 정하는 줄(도구 padding 0·날짜 0·내 글·턴 끝)을 빼야 그 값을 안 덮는다
    assert "#sessionchat.talk>.sc-body .ln:not(.tool):not(.day):not(.mine):not(.end){padding-top:calc(var(--zk) * 4)" in css
    # 아이콘 위 2px 도 같다 — 도구 줄 아이콘은 셸이 0 으로 두므로(`.ln.tool>.msr`) 빼야 100% 에서 1px 내려가지 않는다(독립 확인 회차 1)
    assert "#sessionchat.talk>.sc-body .ln:not(.tool)>.msr{margin-top:calc(var(--zk) * 2)}" in css


def test_flow_file_pill_and_leftover_fixed_text_follow_the_font_size():
    """이슈 #2327 — 첨부 파일 알약은 셸 `.pill`(11.5px, 터치 높이 44)을 그대로 써서 57% 에서도 100% 크기로 튀었다. 흐름 안 알약·
    본문 속 코드·「배경 작업 끝 알림」·[다 보기] 글자를 `--zk`(100% 에서 1px) 비율로 — 터치 누름 높이는 24px 아래로 안 내린다."""
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    flow = "#sessionchat.talk>.sc-body "
    assert flow + ".pill{font-size:calc(var(--zk) * 11.5);padding:calc(var(--zk) * 2) calc(var(--zk) * 8)}" in css
    chip = css.split(flow + ".tm-file{", 1)[1].split("}")[0]
    assert "padding:calc(var(--zk) * 6) calc(var(--zk) * 11)" in chip and "gap:calc(var(--zk) * 4)" in chip
    # 커진 알약의 긴 이름은 줄 폭을 넘을 때만 접는다(첨부 칸 320px 상한은 그림·영상 몫)
    assert "max-width:100%;white-space:normal;overflow-wrap:anywhere" in chip
    assert flow + ".tm-att:has(>.tm-file){width:auto}" in css
    # 같은 무게라 알약 기본 줄보다 뒤여야 누르는 알약 여백(6·11)이 이긴다
    assert css.index(flow + ".pill{") < css.index(flow + ".tm-file{")
    coarse = css.split("@media (pointer:coarse){")[1:]
    tap = flow + ":is(.tm-file,.older .btn,.more200>.btn,.ho>summary){min-height:max(var(--hit),calc(var(--zk) * 44))}"
    assert any(tap in blk for blk in coarse)
    assert flow + "details.turn>summary{min-height:max(var(--hit),var(--rowz))}" in css
    assert flow + "code," + flow + ".ln.other .meta{font-size:var(--fs-meta)}" in css
    assert flow + ".more200>.btn{font-size:calc(var(--zk) * 13.5);min-height:calc(var(--zk) * 34)" in css
