"""대화 면 그림 덮개·제자리 재생(이슈 #2245 판 3 Task 5) — `web/talkmedia.js` 동작(node 가짜 DOM).

가짜 DOM(`_MEDIA`)은 이 파일 안에 둔다 — 덮개가 `document.body` 에 달리는지, 문서 잡기 단계에서 도구 줄 접기보다 먼저 받는지,
흐름 뿌리(`#sessionchat`)의 두 손가락(`web/talkzoom.js`)과 부딪히지 않는지를 재려면 부모 사슬과 잡기·거품 차례가 있어야 한다.
도구 줄 접기는 `web/sessionchat.js` 의 뿌리 듣개(`.ln.tool` 누름·Enter/Space)를 흉내 낸 듣개 하나로 센다(`toggles`).
`history.back()` 의 `popstate` 는 브라우저처럼 늦게 온다(`tick()` 으로 흘린다). 덮개 무대는 폭 400·높이 800.
손맛 값은 `decisions.md` 10절 — 넘기기는 폭 50% 또는 튕김(120px/s·60px), 닫기는 높이 25% 또는 튕김."""
import json

import talkview
import ui
from test_sessionchat_js import _node


_MEDIA = r"""
var store = {}, timers = [], docL = [], winL = [], clock = 1000, mq = {reduce: false}, toggles = 0;
var html, body, root, scBody, log, tool, a1, a2, a3, video, vplay, vdur, audio, aplay, aprog, adur, ov;
function El(tag, cls){
  var self = this;
  this.tagName = tag; this.cls = {}; this.attrs = {}; this.children = []; this.parentNode = null; this.L = [];
  this.disabled = false; this.hidden = false; this.textContent = ''; this.st = {}; this._html = '';
  this.clientWidth = 400; this.clientHeight = 800;
  (cls || '').split(' ').forEach(function(c){ if (c) self.cls[c] = 1; });
  this.classList = {
    contains: function(c){ return !!self.cls[c]; },
    add: function(c){ self.cls[c] = 1; },
    remove: function(c){ delete self.cls[c]; },
    toggle: function(c, f){ var on = f === undefined ? !self.cls[c] : !!f; if (on) self.cls[c] = 1; else delete self.cls[c]; return on; }
  };
  this.style = {setProperty: function(k, v){ self.st[k] = v; if (k === '--fz') self.style.fz = v; }};
  if (tag === 'VIDEO' || tag === 'AUDIO') { this.paused = true; this.plays = 0; this.pauses = 0; this.controls = false;
    this.duration = NaN; this.currentTime = 0; }
}
Object.defineProperty(El.prototype, 'innerHTML', {get: function(){ return this._html; },
  set: function(v){ this._html = String(v); this.children = []; }});
El.prototype.appendChild = function(c){ if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.children.push(c); return c; };
El.prototype.removeChild = function(c){ var i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); c.parentNode = null; return c; };
El.prototype.setAttribute = function(k, v){ v = String(v); if (k === 'class') { this.cls = {}; var s = this; v.split(' ').forEach(function(c){ if (c) s.cls[c] = 1; }); } else this.attrs[k] = v; };
El.prototype.getAttribute = function(k){ return k in this.attrs ? this.attrs[k] : null; };
El.prototype.hasAttribute = function(k){ return k in this.attrs; };
El.prototype.removeAttribute = function(k){ delete this.attrs[k]; };
El.prototype.addEventListener = function(t, f, o){ this.L.push({t: t, f: f, o: o}); };
El.prototype.showModal = function(){ this.open = true; this.attrs.open = ''; };
El.prototype.close = function(){ this.open = false; delete this.attrs.open; };
El.prototype.focus = function(){ fDoc.activeElement = this; };
El.prototype.click = function(){ return fire('click', this); };
El.prototype.play = function(){ this.plays++; this.paused = false; return Promise.resolve(); };
El.prototype.pause = function(){ this.pauses++; this.paused = true; };
/* 고르개 — 쉼표로 가른 단순 고르개(`tag`·`#id`·`.a.b`·`[k]`·`[k=v]`)만. 자손 고르개는 던진다 */
function one(el, s){
  s = s.trim();
  if (/\s|>/.test(s)) throw new Error('고르개: ' + s);
  var m, rest = s;
  while (rest) {
    if ((m = /^\.([\w-]+)/.exec(rest))) { if (!el.cls[m[1]]) return false; }
    else if ((m = /^#([\w-]+)/.exec(rest))) { if (el.getAttribute('id') !== m[1]) return false; }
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
El.prototype.querySelectorAll = function(s){
  var out = [];
  (function walk(n){ n.children.forEach(function(c){ if (c.matches(s)) out.push(c); walk(c); }); })(this);
  return out;
};
El.prototype.querySelector = function(s){ return this.querySelectorAll(s)[0] || null; };
El.prototype.contains = function(n){ for (var e = n; e; e = e.parentNode) if (e === this) return true; return false; };
function mk(tag, cls, parent, attrs){
  var e = new El(tag, cls); if (parent) parent.appendChild(e);
  for (var k in (attrs || {})) e.setAttribute(k, attrs[k]);
  return e;
}
/* 그림 칸 하나 — `sessionchat.shots_html` 의 꼴 */
function shot(parent, u, name){
  var a = mk('A', 'tm-shot', parent, {href: u, 'data-shot': u, target: '_blank', rel: 'noopener'});
  mk('IMG', '', a, {loading: 'lazy', src: u, alt: name});
  return a;
}
var fDoc = {
  activeElement: null,
  getElementById: function(id){ return html.querySelector('#' + id); },
  querySelector: function(s){ return html.matches(s) ? html : html.querySelector(s); },
  querySelectorAll: function(s){ return html.querySelectorAll(s); },
  createElement: function(t){ return new El(t.toUpperCase()); },
  addEventListener: function(t, f, o){ docL.push({t: t, f: f, o: o}); }
};
var fStore = {
  getItem: function(k){ return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
  setItem: function(k, v){ store[k] = String(v); }
};
var fNav = {vibrate: function(){ return true; }};
function fSet(f, ms){ timers.push({f: f, ms: ms}); return timers.length; }
function fClear(id){ if (id && timers[id - 1]) timers[id - 1].f = null; }
var fDate = {now: function(){ return clock; }};
function tick(){ var ts = timers.slice(); timers.length = 0; ts.forEach(function(x){ var f = x.f; x.f = null; if (f) f(); }); }
/* 주소 이력 — pushState 는 바로 쌓고, back() 은 늦게(다음 tick) 내리고 popstate 를 창에 쏜다 */
var hist = {stack: [null], state: null, backs: 0,
  pushState: function(s){ this.stack.push(s); this.state = s; },
  back: function(){ hist.backs++; fSet(function(){ if (hist.stack.length < 2) return; hist.stack.pop();
    hist.state = hist.stack[hist.stack.length - 1]; winL.forEach(function(x){ if (x.t === 'popstate') x.f({type: 'popstate', state: hist.state}); }); }); }};
function popBack(){ hist.back(); tick(); }
/* 관찰자 — 실브라우저는 변경 뒤 마이크로태스크에 부른다. 여기서는 `mutate()` 가 켜진 관찰자를 부른다 */
var mos = [];
function FakeMO(cb){ this.cb = cb; this.on = false; this.target = null; mos.push(this); }
FakeMO.prototype.observe = function(t, o){ this.on = true; this.target = t; this.opts = o; };
FakeMO.prototype.disconnect = function(){ this.on = false; };
function mutate(){ mos.forEach(function(m){ if (m.on) m.cb([], m); }); }
var fWin = {localStorage: fStore, navigator: fNav, history: hist, MutationObserver: FakeMO,
  matchMedia: function(q){ return {matches: /reduce/.test(q) && mq.reduce}; },
  addEventListener: function(t, f, o){ winL.push({t: t, f: f, o: o}); }};
/* 이벤트 — 창·문서 잡기 단계 듣개 먼저, 그다음 대상에서 html 까지 거슬러(거품이 없는 이벤트는 대상만), 끝에 문서·창. 문서의 touch* 는
   passive:false 가 아니면 막기가 먹지 않는다. `stopPropagation` 은 그 뒤 차례를 끊는다 */
var PASSIVE_DOC = {wheel: 1, touchstart: 1, touchmove: 1}, NOBUBBLE = {loadedmetadata: 1, durationchange: 1, timeupdate: 1,
  play: 1, pause: 1, ended: 1, cancel: 1};
function capt(o){ return o === true || !!(o && typeof o === 'object' && o.capture); }
function fire(type, target, props){
  var ev = {type: type, target: target, defaultPrevented: false, cancelable: true, button: 0}, stop = false;
  for (var k in (props || {})) ev[k] = props[k];
  ev.stopPropagation = function(){ stop = true; };
  function call(ls, isDoc, capture, atTarget){
    ls.forEach(function(x){
      if (x.t !== type || stop || (!atTarget && capt(x.o) !== capture)) return;
      var passive = x.o && typeof x.o === 'object' && x.o.passive !== undefined ? x.o.passive : (isDoc && PASSIVE_DOC[type]);
      ev.preventDefault = passive ? function(){} : function(){ if (ev.cancelable) ev.defaultPrevented = true; };
      x.f.call(null, ev);
    });
  }
  call(winL, false, true);
  call(docL, true, true);
  if (!stop) call(target.L, false, false, true);
  if (!NOBUBBLE[type]) {
    for (var e = target.parentNode; e && !stop; e = e.parentNode) call(e.L, false, false);
    call(docL, true, false);
    call(winL, false, false);
  }
  return ev.defaultPrevented;
}
/* 손가락 — pts 는 [[x, y], …]. touchend 의 touches 는 남은 손가락 */
function tch(type, target, pts){
  var ts = pts.map(function(p){ return {clientX: p[0], clientY: p[1], target: target}; });
  return fire(type, target, {touches: ts, changedTouches: ts});
}
function stage(){ return ov.querySelector('.tm-ov-stage'); }
function oimg(){ return ov.querySelector('img'); }
function ct(){ return ov.querySelector('.tm-ov-ct').textContent; }
/* 한 손가락 끌기 — (200,400) 에서 dx·dy 만큼, ms 동안 4번 나눠 옮기고 뗀다 */
function drag(dx, dy, ms){
  var s = stage(); tch('touchstart', s, [[200, 400]]);
  for (var i = 1; i <= 4; i++) { clock += ms / 4; tch('touchmove', s, [[200 + dx * i / 4, 400 + dy * i / 4]]); }
  tch('touchend', s, []); clock += 400;
}
function tap(){ var s = stage(); tch('touchstart', s, [[200, 400]]); clock += 40; tch('touchend', s, []); }
function dtap(){ tap(); clock += 120; tap(); clock += 400; }
/* 떨린 톡 — 손가락이 2px·1px 밀렸다가 떨어진다(실기기 톡에 흔히 섞이는 작은 touchmove) */
function jtap(){ var s = stage(); tch('touchstart', s, [[200, 400]]); clock += 20; tch('touchmove', s, [[202, 401]]); clock += 20; tch('touchend', s, []); }
function jdtap(){ jtap(); clock += 120; jtap(); clock += 400; }
function boot(opts){
  opts = opts || {};
  html = mk('HTML'); body = mk('BODY', '', html); fDoc.body = body; fDoc.documentElement = html;
  root = mk('DIV', 'sc talk', body, {id: 'sessionchat', 'data-flow': '/issues/7/talk/flow'});
  var head = mk('HEADER', 'hd', root);
  mk('BUTTON', 'btn ghost tk-fz1', head, {'data-fz': 'pop', 'aria-expanded': 'false'});
  scBody = mk('DIV', 'sc-body', root); scBody.clientHeight = 0;     /* talkzoom 의 읽던 줄 붙들기는 높이 0 이면 물러난다 */
  log = mk('DIV', 'sc-log', scBody);
  tool = mk('DIV', 'ln tool', log, {role: 'button', tabindex: '0'});
  var med = mk('DIV', 'tm-media', tool), two = mk('DIV', 'tm-shots', med);
  a1 = shot(two, '/issues/7/talk/img?sid=s&tid=t1&n=1', 'a.png'); a2 = shot(two, '/issues/7/talk/img?sid=s&tid=t1&n=2', 'b.png');
  var mine = mk('DIV', 'ln mine', log);
  a3 = shot(mine, '/issues/7/file/3/img', 'c.png');
  var att = mk('DIV', 'tm-att', log), vw = mk('DIV', 'tm-video', att);
  video = mk('VIDEO', '', vw, {preload: 'metadata', playsinline: '', src: '/issues/7/file/4/media'});
  vplay = mk('BUTTON', 'tm-play', vw, {type: 'button', 'aria-label': '재생'});
  vdur = mk('SPAN', 'tm-dur', vw); vdur.textContent = '길이 모름';
  /* 음성은 도구 줄 안에 둔다 — 재생 단추가 줄을 접고 펴지 않는지 재는 자리 */
  var tool2 = mk('DIV', 'ln tool', log, {role: 'button', tabindex: '0'}), aw = mk('DIV', 'tm-audio', tool2);
  audio = mk('AUDIO', '', aw, {preload: 'metadata', src: '/issues/7/file/5/media'});
  aplay = mk('BUTTON', 'tm-play', aw, {type: 'button', 'aria-label': '재생'});
  aprog = mk('PROGRESS', 'tm-prog', aw, {max: '1', value: '0'}); aprog.value = 0;
  var sub = mk('SPAN', 'sub', aw); adur = mk('SPAN', 'tm-dur', sub); adur.textContent = '길이 모름';
  /* `web/sessionchat.js` 뿌리 듣개 흉내 — 도구 줄 누름·Enter/Space 는 줄을 접고 편다 */
  root.addEventListener('click', function(e){ if (e.target.closest('.ln.tool')) toggles++; });
  root.addEventListener('keydown', function(e){
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('.ln.tool')) toggles++; });
  var args = ['window', 'document', 'localStorage', 'navigator', 'setTimeout', 'clearTimeout', 'Date'];
  var vals = [fWin, fDoc, fStore, fNav, fSet, fClear, fDate];
  /* `view` — 두 손가락 셈은 공용 `web/view.js` 가 한다(이슈 #20394 판 2, 대화 면은 `talkZoom.step` 으로 받고 막기만). 터치 기기로 싣는다.
     싣는 차례는 `tests/test_talk_zoom.py` `pboot` 과 같다(공용 먼저 — 대화 면이 `wdView` 를 바로 문다) */
  if (opts.view) new Function('window', 'document', 'localStorage', 'matchMedia', 'fetch', 'navigator', 'setTimeout', 'clearTimeout', VIEW_SRC)
    .apply(null, [fWin, fDoc, fStore, function(q){ return {matches: q === '(pointer:coarse)', addEventListener: function(){}}; },
                  function(){ return Promise.resolve({type: 'basic', ok: true, status: 204}); }, fNav, fSet, fClear]);
  if (opts.zoom) new Function(args.join(','), ZOOM_SRC).apply(null, vals);
  new Function(args.join(','), SRC).apply(null, vals);
  talkMedia = fWin.talkMedia;
}
var talkMedia;
function openAt(a){ var p = fire('click', a); ov = body.querySelector('.tm-ov'); return p; }
var SRC = """ + json.dumps(ui.TALKMEDIA_JS) + ";\nvar ZOOM_SRC = " + json.dumps(ui.TALKZOOM_JS) + ";\nvar VIEW_SRC = " + json.dumps(ui.VIEW_JS) + ";\n"


def _run(js):
    return _node(_MEDIA + js)


# ── 덮개 열기 ────────────────────────────────────────────────────────────────

def test_click_opens_overlay_on_body_with_the_pressed_shot():
    """그림 칸 누름 → `dialog.tm-ov` 가 `document.body` 의 자식으로 열리고, 그림은 누른 `data-shot`, 「1 / 3」, 기본 동작(새 탭)은 막힌다."""
    r = _run("boot(); var p = openAt(a1);"
             " console.log(JSON.stringify([p, ov.tagName, ov.parentNode === body, !!ov.open, oimg().src === a1.getAttribute('data-shot'),"
             " ct(), talkMedia.isOpen(), hist.stack.length, root.contains(ov)]));")
    assert r == [True, "DIALOG", True, True, True, "1 / 3", True, 2, False]


def test_click_on_third_shot_counts_three_of_three_and_holds_alt():
    r = _run("boot(); openAt(a3); console.log(JSON.stringify([ct(), oimg().src, oimg().alt,"
             " ov.querySelector('.tm-ov-prev').disabled, ov.querySelector('.tm-ov-next').disabled]));")
    assert r == ["3 / 3", "/issues/7/file/3/img", "c.png", False, True]


def test_overlay_buttons_carry_labels_and_icons():
    """단추 대안 셋 — `aria-label` 「이전 그림」·「다음 그림」·「닫기」, 아이콘은 폰트 이름 그대로."""
    r = _run("boot(); openAt(a1); var b = ['.tm-ov-prev', '.tm-ov-next', '.tm-ov-x'].map(function(s){ var e = ov.querySelector(s);"
             " return [e.tagName, e.getAttribute('aria-label'), e.innerHTML]; });"
             " console.log(JSON.stringify([b, ov.getAttribute('aria-label')]));")
    (prev, nxt, x), label = r
    assert prev[:2] == ["BUTTON", "이전 그림"] and ">chevron_left</span>" in prev[2]
    assert nxt[:2] == ["BUTTON", "다음 그림"] and ">chevron_right</span>" in nxt[2]
    assert x[:2] == ["BUTTON", "닫기"] and ">close</span>" in x[2]
    assert label == "그림 크게 보기"


def test_click_on_shot_in_tool_line_does_not_toggle_the_line():
    """도구 줄(`.ln.tool[role=button]`) 안 그림을 누르면 덮개만 열리고 줄은 접히거나 펴지지 않는다(Task 4 넘김 C2)."""
    r = _run("boot(); openAt(a2); console.log(JSON.stringify([toggles, ct()]));")
    assert r == [0, "2 / 3"]


def test_enter_and_space_on_focused_shot_open_overlay_not_the_line():
    """초점 받은 그림 칸에서 Enter·Space → 덮개가 열리고(기본 동작 막음) 도구 줄은 그대로다."""
    for k in ("Enter", " "):
        r = _run(f"boot(); var p = fire('keydown', a1, {{key: {json.dumps(k)}}}); ov = body.querySelector('.tm-ov');"
                 " console.log(JSON.stringify([p, toggles, !!(ov && ov.open), ov && ct()]));")
        assert r == [True, 0, True, "1 / 3"], k


def test_modified_click_keeps_new_tab_and_leaves_the_line():
    """Ctrl·Cmd·Shift 누름은 브라우저 몫(새 탭) — 덮개를 열지 않고 막지도 않지만, 도구 줄도 접지 않는다."""
    r = _run("boot(); var p = fire('click', a1, {ctrlKey: true}); console.log(JSON.stringify([p, !!body.querySelector('.tm-ov'), toggles]));")
    assert r == [False, False, 0]


def test_line_still_toggles_outside_shots():
    """그림 칸 밖 도구 줄 누름은 그대로 접고 편다 — 덮개 듣개가 줄 누름 전체를 먹지 않는다."""
    r = _run("boot(); fire('click', tool); fire('keydown', tool, {key: 'Enter'}); console.log(JSON.stringify(toggles));")
    assert r == 2


def test_tap_inside_tool_media_box_leaves_the_line():
    """최종 리뷰 Minor 6 — 도구 줄 안 미디어 칸(`.tm-media`)의 그림 칸 밖(자리 밖 이름 줄·칸 사이 틈) 누름은 줄을 접지 않는다.
    막지는 않는다(그 안 링크·글 고르기는 산다). 미디어 칸 밖 줄 누름은 그대로 접고 편다."""
    r = _run("boot(); var med = tool.querySelector('.tm-media'), nm = mk('DIV', 'tm-names', med); var sp = mk('SPAN', '', nm);"
             " var p = [fire('click', sp), fire('click', med)]; var a = [toggles, p];"
             " fire('click', tool); a.push(toggles, !!body.querySelector('.tm-ov')); console.log(JSON.stringify(a));")
    assert r == [0, [False, False], 1, False]


# ── 넘기기 ───────────────────────────────────────────────────────────────────

def test_next_prev_buttons_step_and_stop_at_ends():
    r = _run("boot(); openAt(a1); var nx = ov.querySelector('.tm-ov-next'), pv = ov.querySelector('.tm-ov-prev'), a = [];"
             " fire('click', pv); a.push(ct()); fire('click', nx); a.push(ct()); fire('click', nx); a.push(ct(), nx.disabled);"
             " fire('click', nx); a.push(ct(), oimg().src === a3.getAttribute('data-shot')); fire('click', pv); a.push(ct(), pv.disabled);"
             " console.log(JSON.stringify(a));")
    assert r == ["1 / 3", "2 / 3", "3 / 3", True, "3 / 3", True, "2 / 3", False]


def test_arrow_keys_step_while_open():
    r = _run("boot(); openAt(a1); var a = []; a.push(fire('keydown', body, {key: 'ArrowRight'}), ct());"
             " fire('keydown', body, {key: 'ArrowLeft'}); fire('keydown', body, {key: 'ArrowLeft'}); a.push(ct());"
             " console.log(JSON.stringify(a));")
    assert r == [True, "2 / 3", "1 / 3"]


def test_fast_60px_swipe_steps_and_stops_at_ends():
    """가로 60px 를 빠르게(튕김 120px/s 넘게) 밀면 넘긴다 — 왼쪽으로 밀면 다음, 오른쪽으로 밀면 이전. 끝에서는 돌지 않는다."""
    r = _run("boot(); openAt(a1); var a = []; drag(-60, 0, 80); a.push(ct()); drag(-60, 0, 80); a.push(ct());"
             " drag(-60, 0, 80); a.push(ct()); drag(60, 0, 80); a.push(ct()); drag(60, 0, 80); drag(60, 0, 80); a.push(ct());"
             " console.log(JSON.stringify(a));")
    assert r == ["2 / 3", "3 / 3", "3 / 3", "2 / 3", "1 / 3"]


def test_slow_short_swipe_snaps_back_but_half_width_steps():
    """느린 60px(튕김 아님, 폭 400 의 50% 미만)는 제자리로 돌아오고, 느려도 폭 절반(200px) 이상이면 넘긴다(decisions.md 10절)."""
    r = _run("boot(); openAt(a1); var a = []; drag(-60, 0, 2000); a.push(ct(), oimg().style.transform);"
             " drag(-200, 0, 4000); a.push(ct()); console.log(JSON.stringify(a));")
    assert r == ["1 / 3", "translate(0px,0px) scale(1)", "2 / 3"]


def test_mostly_vertical_move_is_not_a_swipe():
    """가로가 세로의 1.5배에 못 미치면 넘기기가 아니다(아래로는 닫기 몫)."""
    r = _run("boot(); openAt(a1); drag(-70, -60, 80); console.log(JSON.stringify([ct(), talkMedia.isOpen()]));")
    assert r == ["1 / 3", True]


# ── 닫기 ─────────────────────────────────────────────────────────────────────

def test_drag_down_100px_fast_closes_and_history_depth_returns():
    r = _run("boot(); var d0 = hist.stack.length; openAt(a1); drag(0, 100, 80); var a = [talkMedia.isOpen(), !!ov.open];"
             " tick(); a.push(hist.stack.length === d0, talkMedia.isOpen()); console.log(JSON.stringify(a));")
    assert r == [False, False, True, False]


def test_slow_short_drag_down_snaps_back():
    """느린 100px(높이 800 의 25% 미만, 튕김 아님)는 닫지 않고 제자리 — 흐리게 한 바탕도 되돌린다."""
    r = _run("boot(); openAt(a1); drag(0, 100, 3000); console.log(JSON.stringify([talkMedia.isOpen(), ov.style.opacity,"
             " oimg().style.transform]));")
    assert r == [True, "", "translate(0px,0px) scale(1)"]


def test_escape_close_button_and_back_all_close_with_history_depth_kept():
    r = _run("boot(); var d0 = hist.stack.length, a = [];"
             " openAt(a1); a.push(fire('keydown', body, {key: 'Escape'}), talkMedia.isOpen()); tick(); a.push(hist.stack.length === d0);"
             " openAt(a2); fire('click', ov.querySelector('.tm-ov-x')); a.push(talkMedia.isOpen()); tick(); a.push(hist.stack.length === d0);"
             " openAt(a3); popBack(); a.push(talkMedia.isOpen(), !!ov.open, hist.stack.length === d0, hist.backs);"
             " console.log(JSON.stringify(a));")
    assert r == [True, False, True, False, True, False, False, True, 3]


def test_native_cancel_closes_once():
    """모달 `<dialog>` 의 Esc 기본 동작(`cancel`)도 같은 닫기 길 — 이력은 한 번만 되돌린다."""
    r = _run("boot(); var d0 = hist.stack.length; openAt(a1); var p = fire('cancel', ov); fire('keydown', body, {key: 'Escape'});"
             " tick(); console.log(JSON.stringify([p, talkMedia.isOpen(), hist.backs, hist.stack.length === d0]));")
    assert r == [True, False, 1, True]


def test_reopen_before_late_popstate_stays_open():
    """[닫기] 뒤 늦게 오는 popstate 보다 먼저 다시 열면, 그 popstate 가 새 덮개를 닫지 않는다."""
    r = _run("boot(); openAt(a1); fire('click', ov.querySelector('.tm-ov-x')); openAt(a2); tick();"
             " console.log(JSON.stringify([talkMedia.isOpen(), ct()]));")
    assert r == [True, "2 / 3"]


def test_close_returns_focus_to_the_opener():
    r = _run("boot(); openAt(a2); var inside = ov.contains(fDoc.activeElement); fire('keydown', body, {key: 'Escape'});"
             " console.log(JSON.stringify([inside, fDoc.activeElement === a2]));")
    assert r == [True, True]


# ── 키우기 ───────────────────────────────────────────────────────────────────

def test_double_tap_zooms_to_2_and_back_and_single_finger_pans_when_zoomed():
    r = _run("boot(); openAt(a1); var a = []; dtap(); a.push(oimg().style.transform);"
             " drag(-150, 30, 80); a.push(ct(), oimg().style.transform, talkMedia.isOpen());"
             " dtap(); a.push(oimg().style.transform); console.log(JSON.stringify(a));")
    assert r == ["translate(0px,0px) scale(2)", "1 / 3", "translate(-150px,30px) scale(2)", True,
                 "translate(0px,0px) scale(1)"]


def test_two_taps_further_apart_than_300ms_do_not_zoom():
    r = _run("boot(); openAt(a1); tap(); clock += 400; tap(); console.log(JSON.stringify(oimg().style.transform));")
    assert r == "translate(0px,0px) scale(1)"


def test_pinch_spread_zooms_within_1_to_4():
    r = _run("boot(); openAt(a1); var s = stage(), a = []; tch('touchstart', s, [[150, 400], [250, 400]]);"
             " a.push(tch('touchmove', s, [[100, 400], [300, 400]]), oimg().style.transform);"
             " tch('touchmove', s, [[0, 400], [1000, 400]]); a.push(oimg().style.transform);"
             " tch('touchmove', s, [[190, 400], [210, 400]]); a.push(oimg().style.transform);"
             " tch('touchend', s, []); a.push(oimg().style.transform); console.log(JSON.stringify(a));")
    assert r == [True, "translate(0px,0px) scale(2)", "translate(0px,0px) scale(4)", "translate(0px,0px) scale(1)",
                 "translate(0px,0px) scale(1)"]


def test_pinch_on_overlay_leaves_talk_fz():
    """덮개 위 두 손가락은 글자 크기(`talkZoom` — 관제소 보기 값)를 바꾸지 않는다 — 공용 셈(`web/view.js`)이 덮개(`.tm-ov`) 안
    손가락을 빼서다. 같은 하네스에서 흐름 위 두 손가락은 글자를 바꾼다(그물이 살아 있다는 대조 — 셈이 `talkzoom.js` 에서 `view.js` 로
    옮겨 간 뒤 이 하네스가 `view.js` 를 안 실어 대조가 죽었던 것을 #20396 이 되살렸다)."""
    r = _run("boot({zoom: true, view: true}); var z = fWin.talkZoom, a = [z.get()]; openAt(a1); var s = stage();"
             " tch('touchstart', s, [[150, 400], [250, 400]]); tch('touchmove', s, [[100, 400], [300, 400]]);"
             " tch('touchmove', s, [[0, 400], [400, 400]]); tch('touchend', s, []);"
             " a.push(z.get(), oimg().style.transform);"
             " fire('keydown', body, {key: 'Escape'}); tick();"
             " tch('touchstart', scBody, [[150, 400], [250, 400]]); tch('touchmove', scBody, [[100, 400], [300, 400]]);"
             " a.push(z.get()); console.log(JSON.stringify(a));")
    assert r == [14, 14, "translate(0px,0px) scale(4)", 16]


def test_reduced_motion_turns_transition_off():
    """움직임 줄이기면 전환 0(`transition:none`) — 아니면 300ms M3 standard 곡선."""
    r = _run("boot(); openAt(a1); dtap(); var a = [oimg().style.transition]; fire('keydown', body, {key: 'Escape'}); tick();"
             " mq.reduce = true; openAt(a1); dtap(); a.push(oimg().style.transition); drag(-60, 0, 2000); a.push(oimg().style.transition);"
             " console.log(JSON.stringify(a));")
    assert r == ["transform 300ms cubic-bezier(0.2,0,0,1)", "none", "none"]


# ── 1초 갱신 ─────────────────────────────────────────────────────────────────

def test_overlay_survives_flow_swap():
    """열린 채로 흐름 뿌리 안을 갈아 끼워도(1초 갱신) 관찰자가 부르기 전에는 덮개가 열려 있고 같은 그림·같은 「n / m」이다."""
    r = _run("boot(); openAt(a1); fire('click', ov.querySelector('.tm-ov-next')); var before = [ct(), oimg().src];"
             " scBody.innerHTML = ''; var l2 = mk('DIV', 'sc-log', scBody); shot(l2, '/issues/7/file/9/img', 'z.png');"
             " var a = [talkMedia.isOpen(), !!ov.open, ov.parentNode === body, ct() === before[0], oimg().src === before[1]];"
             " fire('click', ov.querySelector('.tm-ov-next')); a.push(ct(), oimg().src === a3.getAttribute('data-shot'));"
             " console.log(JSON.stringify(a));")
    assert r == [True, True, True, True, True, "3 / 3", True]


def test_new_shots_while_open_grow_only_the_total():
    """decisions.md 16절 #27 — 덮개가 열린 동안 갱신으로 새 그림이 오면 처음 보는 주소만 목록 뒤에 붙고 「n / m」의 m 만 바뀐다.
    보던 그림·n·키운 배율은 그대로(Review Focus 3, 튀지 않는다). 흐름에서 빠진 그림(a3)도 목록에 남는다. 이미 든 주소는 다시 안 붙는다."""
    r = _run("boot(); openAt(a1); fire('click', ov.querySelector('.tm-ov-next')); dtap();"
             " var a = [ct(), oimg().style.transform, mos.length === 1 && mos[0].target === root];"
             " scBody.innerHTML = ''; var l2 = mk('DIV', 'sc-log', scBody);"
             " shot(l2, a2.getAttribute('data-shot'), 'b.png'); shot(l2, '/issues/7/file/9/img', 'z.png');"
             " shot(l2, '/issues/7/talk/img?sid=s&tid=t9&n=1', 'y.png'); shot(l2, '/issues/7/file/9/img', 'z.png');"
             " mutate();"
             " a.push(ct(), oimg().src === a2.getAttribute('data-shot'), oimg().style.transform, talkMedia.isOpen());"
             " mutate(); a.push(ct());"
             " var nx = ov.querySelector('.tm-ov-next');"
             " fire('click', nx); a.push(ct(), oimg().src === a3.getAttribute('data-shot'));"
             " fire('click', nx); a.push(ct(), oimg().src);"
             " fire('click', nx); a.push(ct(), oimg().src, nx.disabled);"
             " console.log(JSON.stringify(a));")
    assert r == ["2 / 3", "translate(0px,0px) scale(2)", True,
                 "2 / 5", True, "translate(0px,0px) scale(2)", True,
                 "2 / 5",
                 "3 / 5", True,
                 "4 / 5", "/issues/7/file/9/img",
                 "5 / 5", "/issues/7/talk/img?sid=s&tid=t9&n=1", True]


def test_new_shot_on_the_last_image_turns_next_on():
    """끝 그림(「3 / 3」, [다음] 꺼짐)을 보는 중 새 그림이 오면 「3 / 4」가 되고 [다음] 이 켜진다 — 보던 그림은 그대로."""
    r = _run("boot(); openAt(a3); var nx = ov.querySelector('.tm-ov-next'); var a = [ct(), nx.disabled];"
             " shot(log, '/issues/7/file/8/img', 'n.png'); mutate();"
             " a.push(ct(), nx.disabled, oimg().src); console.log(JSON.stringify(a));")
    assert r == ["3 / 3", True, "3 / 4", False, "/issues/7/file/3/img"]


def test_closed_overlay_stops_watching_and_reopen_collects_fresh():
    """닫으면 관찰을 끊는다 — 닫힌 뒤 변경은 덮개를 건드리지 않고, 다시 열면 그때 흐름에서 새로 모은다."""
    r = _run("boot(); openAt(a1); fire('keydown', body, {key: 'Escape'}); tick();"
             " var a = [mos.filter(function(m){ return m.on; }).length];"
             " shot(log, '/issues/7/file/8/img', 'n.png'); mutate(); a.push(ct());"
             " openAt(a1); a.push(ct(), mos.filter(function(m){ return m.on; }).length);"
             " console.log(JSON.stringify(a));")
    assert r == [0, "1 / 3", "1 / 4", 1]


def test_api_open_close_is_open():
    r = _run("boot(); var a = [talkMedia.isOpen()]; talkMedia.open(1); ov = body.querySelector('.tm-ov'); a.push(talkMedia.isOpen(), ct());"
             " talkMedia.close(); a.push(talkMedia.isOpen()); tick(); a.push(hist.stack.length);"
             " console.log(JSON.stringify(a));")
    assert r == [False, True, "2 / 3", False, 1]


def test_one_overlay_element_is_reused():
    r = _run("boot(); openAt(a1); fire('keydown', body, {key: 'Escape'}); tick(); openAt(a2);"
             " console.log(JSON.stringify(body.querySelectorAll('.tm-ov').length));")
    assert r == 1


# ── 제자리 재생 ───────────────────────────────────────────────────────────────

def test_video_play_turns_on_controls_and_plays_in_place():
    r = _run("boot(); var p = fire('click', vplay); console.log(JSON.stringify([p, video.controls, video.plays,"
             " video.parentNode.classList.contains('tm-on'), !!body.querySelector('.tm-ov')]));")
    assert r == [True, True, 1, True, False]


def test_loadedmetadata_writes_m_ss():
    r = _run("boot(); video.duration = 75.4; fire('loadedmetadata', video); var a = [vdur.textContent];"
             " audio.duration = 3725; fire('durationchange', audio); a.push(adur.textContent);"
             " audio.duration = Infinity; fire('durationchange', audio); a.push(adur.textContent);"
             " console.log(JSON.stringify(a));")
    assert r == ["1:15", "62:05", "62:05"]


def test_progress_uses_the_written_length_when_the_file_has_none():
    """브라우저가 녹음한 webm 은 길이가 무한이다(이슈 #20347) — 서버가 적은 `data-len` 초로 채우고, 끝나면 꽉 찬다."""
    r = _run("boot(); var a = []; audio.duration = Infinity; audio.currentTime = 10; fire('timeupdate', audio); a.push(aprog.value);"
             " aprog.parentNode.setAttribute('data-len', '40'); fire('timeupdate', audio); a.push(aprog.value); audio.currentTime = 41;"
             " fire('timeupdate', audio); a.push(aprog.value); audio.currentTime = 39.6; fire('timeupdate', audio); fire('ended', audio); a.push(aprog.value);"
             " console.log(JSON.stringify(a));")
    assert r == [0, 0.25, 1, 1]


def test_audio_play_pause_alternate_and_progress_follows_time():
    """음성 [재생] 은 재생·일시 정지를 번갈아 — 단추 이름과 아이콘이 따라가고, 도구 줄은 접지 않는다. timeupdate → 진행 막대."""
    r = _run("boot(); var a = []; fire('click', aplay); a.push(audio.plays, audio.pauses, aplay.getAttribute('aria-label'),"
             " /pause/.test(aplay.innerHTML)); audio.duration = 40; audio.currentTime = 10; fire('timeupdate', audio); a.push(aprog.value);"
             " fire('click', aplay); a.push(audio.plays, audio.pauses, aplay.getAttribute('aria-label'), /play_arrow/.test(aplay.innerHTML), toggles);"
             " fire('click', aplay); audio.paused = true; fire('ended', audio); a.push(aplay.getAttribute('aria-label'));"
             " console.log(JSON.stringify(a));")
    assert r == [1, 0, "일시 정지", True, 0.25, 1, 1, "재생", True, 0, "재생"]


# ── 싣기·계약 ─────────────────────────────────────────────────────────────────

def test_talk_page_loads_the_script_after_zoom():
    import inspect
    src = inspect.getsource(talkview.render_page)
    assert "ui.TALKZOOM_JS}</script><script>{ui.TALKMEDIA_JS}</script>" in src


def test_script_builds_no_console_address_and_keeps_fz_out():
    js = ui.TALKMEDIA_JS
    assert "/issues" not in js and "talk:fz" not in js and "data-frag" not in js and "talkZoom" not in js
    assert "pushState({tm: 1}" in js


def test_overlay_css_uses_tokens_only():
    """덮개 CSS 는 사진 바탕 토큰을 쓰고 hex 를 쓰지 않는다(판단 16 — 토큰은 셸 CSS 에만). 덮개 규칙은 이슈 #2403 판 2 로 셸
    CSS 로 옮겼다(결정 화면 기록 보기·정보 면 기록의 답 그림 줄도 연다) — 대화 면 CSS 에는 남지 않는다."""
    import re
    talk = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    assert re.search(r"#[0-9a-fA-F]{3,8}\b(?![\w-])", talk.replace("#sessionchat", "")) is None
    assert ".tm-ov{" not in talk
    shell = re.sub(r"/\*.*?\*/", "", ui.CSS, flags=re.S)
    css = shell[shell.index(".tm-ov{"):]
    css = css[:css.index("@media (prefers-reduced-motion:reduce)")]
    assert re.search(r"#[0-9a-fA-F]{3,8}\b(?![\w-])", css) is None
    assert ".tm-ov::backdrop{background:transparent}" in css           # 끄는 동안 흐린 덮개 뒤로 흐름이 비친다
    ov = css.split(".tm-ov{")[1].split("}")[0]
    assert "background:var(--photo-bg)" in ov and "position:fixed" in ov
    assert ".tm-ov-stage{" in css and "touch-action:none" in css.split(".tm-ov-stage{")[1].split("}")[0]
    assert "min-height:44px" in css.split(".tm-ov button{")[1].split("}")[0]


# ── 고침 1(리뷰 판정) ────────────────────────────────────────────────────────

def test_jittery_double_tap_while_zoomed_returns_to_1():
    """키운 상태에서 손가락이 2px 떨린 두 번 톡도 1배로 돌아온다 — 끌기는 방향을 잠그지 않고, 떼는 순간 8px 안이면 톡이다
    (리뷰 Important 1). 배율 1에서 떨린 두 번 톡은 2배."""
    r = _run("boot(); openAt(a1); jdtap(); var a = [oimg().style.transform]; jdtap(); a.push(oimg().style.transform);"
             " console.log(JSON.stringify(a));")
    assert r == ["translate(0px,0px) scale(2)", "translate(0px,0px) scale(1)"]


def test_zoomed_pan_and_pinch_stay_inside_the_stage():
    """키운 그림은 무대 밖으로 나가지 않는다 — 무대 400×800 에 그림 400×800 을 2배면 가로 ±200·세로 ±400 까지, 집어 1.5배로
    줄이면 ±100·±200 으로 다시 묶인다(리뷰 Minor 5)."""
    r = _run("boot(); openAt(a1); dtap(); drag(-5000, 5000, 80); var a = [oimg().style.transform]; var s = stage();"
             " tch('touchstart', s, [[100, 400], [300, 400]]); tch('touchmove', s, [[125, 400], [275, 400]]); a.push(oimg().style.transform);"
             " console.log(JSON.stringify(a));")
    assert r == ["translate(-200px,400px) scale(2)", "translate(-100px,200px) scale(1.5)"]


def test_shell_keys_do_not_fire_while_overlay_is_open():
    """덮개가 떠 있는 동안 문서 잡기 단계에 먼저 달린 셸 글쇠 듣개(`keys.js` Shift 두 번·`searchwin.js` 바로 열기)에 글쇠가
    닿지 않는다 — Esc·←·→ 는 덮개가 받고, Tab 과 덮개 단추의 Enter 는 그대로 산다. 닫은 뒤엔 셸이 다시 받는다(리뷰 Minor 2)."""
    r = _run("var shell = []; fDoc.addEventListener('keydown', function(e){ shell.push('d:' + e.key); }, true);"
             " fDoc.addEventListener('keyup', function(e){ shell.push('u:' + e.key); }, true);"
             " boot(); openAt(a1); fire('keydown', body, {key: 'Shift'}); fire('keyup', body, {key: 'Shift'}); fire('keydown', body, {key: 'j'});"
             " var a = [shell.length, fire('keydown', body, {key: 'ArrowRight'}), ct(), fire('keydown', ov.querySelector('.tm-ov-next'), {key: 'Enter'})];"
             " fire('keydown', body, {key: 'Tab'}); a.push(shell.slice());"
             " fire('keydown', body, {key: 'Escape'}); a.push(talkMedia.isOpen(), shell.length); fire('keydown', body, {key: 'j'}); a.push(shell.slice(1));"
             " console.log(JSON.stringify(a));")
    assert r == [0, True, "2 / 3", False, ["d:Tab"], False, 1, ["d:j"]]


def test_opening_overlay_closes_the_font_panel_so_one_escape_closes_one_thing():
    """흐름 글자 크기 뜬 칸이 열린 채 그림을 누르면 덮개가 그 칸을 그 칸의 단추로 닫는다 — Esc 한 번은 덮개 하나만 닫는다
    (리뷰 Minor 3)."""
    r = _run("boot({zoom: true}); var pop = root.querySelector('.tk-fz1'); pop.click(); var a = [!!root.cls.fzpop];"
             " openAt(a1); a.push(!!root.cls.fzpop, pop.getAttribute('aria-expanded'), talkMedia.isOpen());"
             " fire('keydown', body, {key: 'Escape'}); a.push(talkMedia.isOpen(), !!root.cls.fzpop); console.log(JSON.stringify(a));")
    assert r == [True, False, "false", True, False, False]


def test_modified_enter_on_shot_keeps_the_browser_default():
    """초점 받은 그림 칸 위 Ctrl·Cmd·Shift·Alt + Enter 는 브라우저 몫(새 탭) — 덮개를 열지 않고 막지 않으며 줄도 접지 않는다
    (리뷰 Minor 7). 마우스 수정 누름도 넷 모두 같다."""
    for mod in ("ctrlKey", "metaKey", "shiftKey", "altKey"):
        r = _run(f"boot(); var a = [fire('keydown', a1, {{key: 'Enter', {mod}: true}}), fire('click', a1, {{{mod}: true}})];"
                 " a.push(!!body.querySelector('.tm-ov'), toggles); console.log(JSON.stringify(a));")
        assert r == [False, False, False, 0], mod


# ── 마우스 키우기(이슈 #2331) ────────────────────────────────────────────────

_RECT = "stage().getBoundingClientRect = function(){ return {left: 0, top: 0, width: 400, height: 800}; };"


def test_wheel_zooms_around_the_cursor_within_1_to_4_and_blocks_page_zoom():
    """휠은 커서 자리 기준으로 키운다 — 무대 400×800 의 (300,400) 은 가운데에서 오른쪽 100 이라 4배면 이동 100−4·100 = −300.
    아래로 굴리면 1배로 돌아오고 가운데로 선다. 휠은 막아 브라우저 확대·스크롤이 일지 않는다."""
    r = _run("boot(); openAt(a1); " + _RECT + " var s = stage(), a = [];"
             " a.push(fire('wheel', s, {deltaY: -1000, deltaMode: 0, clientX: 300, clientY: 400}), oimg().style.transform);"
             " fire('wheel', s, {deltaY: 3000, deltaMode: 0, clientX: 300, clientY: 400}); a.push(oimg().style.transform);"
             " fire('wheel', s, {deltaY: 3000, deltaMode: 0, clientX: 300, clientY: 400}); a.push(oimg().style.transform);"
             " console.log(JSON.stringify(a));")
    assert r == [True, "translate(-300px,0px) scale(4)", "translate(0px,0px) scale(1)", "translate(0px,0px) scale(1)"]


def test_wheel_lines_count_as_16px_steps():
    """줄 단위 휠(`deltaMode` 1)은 16px 로 친다 — 한 칸(−3줄 = −48px)은 e^(0.096) ≈ 1.1배."""
    r = _run("boot(); openAt(a1); fire('wheel', stage(), {deltaY: -3, deltaMode: 1, clientX: 200, clientY: 400});"
             " console.log(JSON.stringify(ov.querySelector('.tm-ov-zpct').textContent));")
    assert r == "110%"


def test_double_click_toggles_2x_at_the_cursor():
    r = _run("boot(); openAt(a1); " + _RECT + " var s = stage(), a = [];"
             " a.push(fire('dblclick', s, {clientX: 300, clientY: 400}), oimg().style.transform);"
             " fire('dblclick', s, {clientX: 10, clientY: 10}); a.push(oimg().style.transform); console.log(JSON.stringify(a));")
    assert r == [True, "translate(-100px,0px) scale(2)", "translate(0px,0px) scale(1)"]


def test_mouse_drag_pans_only_when_zoomed_and_stops_at_mouseup():
    """키운 상태에서 끌면 옮긴다(무대 밖으로는 안 나간다). 1배 끌기는 아무것도 안 하고 막지도 않는다. 뗀 뒤 움직임은 무시."""
    r = _run("boot(); openAt(a1); var s = stage(), a = [];"
             " a.push(fire('mousedown', s, {clientX: 200, clientY: 400, button: 0})); fire('mousemove', body, {clientX: 100, clientY: 300});"
             " a.push(oimg().style.transform);"
             " fire('dblclick', s, {clientX: 200, clientY: 400}); a.push(fire('mousedown', s, {clientX: 200, clientY: 400, button: 0}), !!s.cls['tm-grab']);"
             " fire('mousemove', body, {clientX: 150, clientY: 430}); a.push(oimg().style.transform);"
             " fire('mousemove', body, {clientX: -5000, clientY: 5000}); a.push(oimg().style.transform);"
             " fire('mouseup', body, {}); fire('mousemove', body, {clientX: 0, clientY: 0}); a.push(oimg().style.transform, !!s.cls['tm-grab']);"
             " console.log(JSON.stringify(a));")
    assert r == [False, "translate(0px,0px) scale(1)", True, True, "translate(-50px,30px) scale(2)",
                 "translate(-200px,400px) scale(2)", "translate(-200px,400px) scale(2)", False]


def test_zoom_buttons_step_by_1_5_show_percent_and_disable_at_ends():
    r = _run("boot(); openAt(a1); var zo = ov.querySelector('.tm-ov-zout'), zi = ov.querySelector('.tm-ov-zin'),"
             " zp = ov.querySelector('.tm-ov-zpct'), a = [zp.textContent, zo.disabled, zi.disabled, zo.getAttribute('aria-label'),"
             " zi.getAttribute('aria-label')]; zi.click(); a.push(zp.textContent, zo.disabled, !!stage().cls['tm-big']);"
             " zi.click(); zi.click(); zi.click(); a.push(zp.textContent, zi.disabled); zo.click(); a.push(zp.textContent);"
             " zp.click(); a.push(zp.textContent, zo.disabled, oimg().style.transform, !!stage().cls['tm-big']);"
             " console.log(JSON.stringify(a));")
    assert r == ["100%", True, False, "작게", "크게", "150%", False, True, "400%", True, "267%", "100%", True,
                 "translate(0px,0px) scale(1)", False]


def test_plus_minus_zero_keys_zoom_and_ctrl_keys_stay_the_browsers():
    r = _run("boot(); openAt(a1); var zp = ov.querySelector('.tm-ov-zpct'), a = [];"
             " a.push(fire('keydown', body, {key: '+'}), zp.textContent); fire('keydown', body, {key: '='}); a.push(zp.textContent);"
             " fire('keydown', body, {key: '-'}); a.push(zp.textContent); fire('keydown', body, {key: '0'}); a.push(zp.textContent);"
             " a.push(fire('keydown', body, {key: '+', ctrlKey: true}), zp.textContent); console.log(JSON.stringify(a));")
    assert r == [True, "150%", "225%", "150%", "100%", False, "100%"]


def test_next_image_resets_zoom_label_and_ends_a_drag():
    r = _run("boot(); openAt(a1); var s = stage(); fire('dblclick', s, {clientX: 200, clientY: 400});"
             " fire('mousedown', s, {clientX: 200, clientY: 400, button: 0}); fire('keydown', body, {key: 'ArrowRight'});"
             " fire('mousemove', body, {clientX: 0, clientY: 0});"
             " console.log(JSON.stringify([ct(), ov.querySelector('.tm-ov-zpct').textContent, oimg().style.transform, !!s.cls['tm-grab']]));")
    assert r == ["2 / 3", "100%", "translate(0px,0px) scale(1)", False]


def test_desktop_css_caps_flow_shots_and_shows_zoom_buttons_only_on_wide_or_fine():
    """넓은 창·정밀 포인터에서만 흐름 그림을 높이 320px 로 묶고(리포트 대표는 제외) 배율 단추를 세운다 — 폰은 그대로."""
    import re
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    assert "#sessionchat.talk .tm-shot img{display:block;max-width:100%;height:auto;border-radius:6px}" in css
    shell = re.sub(r"/\*.*?\*/", "", ui.CSS, flags=re.S)      # 덮개 규칙은 셸 CSS(이슈 #2403 판 2)
    assert ".tm-ov-zoom{display:none" in shell
    wide = [b for b in (css + shell).split("@media (min-width:1180px),(pointer:fine){")[1:]]
    blob = "".join(w.split("\n}")[0] for w in wide)
    assert "#sessionchat.talk .tm-shot img:not(.tm-rep){width:auto;max-height:320px}" in blob
    assert ".tm-ov-zoom{display:flex}" in blob


# ── 긴 캡처 폭 맞춤(이슈 #2403 판 3 Task C, 2회차 판단 26) ─────────────────────────────

_TALL = ("var im = oimg(); im.naturalWidth = 352; im.naturalHeight = 2400; fire('load', im);")


def test_fit_width_decides_from_natural_and_stage_sizes():
    """순수 함수 `fitWidth(nw, nh, W, H)` — 맞춰 넣은 폭이 무대 폭의 절반 밑일 때만 폭 맞춤. 폭은 무대 폭·720px·원래 폭 중 작은 값.
    폰 캡처(1080×2400)는 폰(390×700)에서는 맞춰 넣기 그대로(폭 315 ≥ 195), 데스크톱(1280×700)에서는 720px 폭 맞춤. 352×2400 은 폰에서도
    폭 맞춤이고 원래 폭(352)보다 키우지 않는다. 가로 그림·무대 안에 다 드는 작은 그림·정확히 절반은 아니다."""
    r = _run("boot(); var f = talkMedia.fitWidth; console.log(JSON.stringify(["
             " f(352, 2400, 390, 700), f(1080, 2400, 390, 700), f(1080, 2400, 1280, 700), f(1080, 2400, 600, 1000),"
             " f(1920, 1080, 390, 700), f(100, 300, 1280, 800), f(400, 1600, 400, 800), f(399, 1600, 400, 800),"
             " f(0, 100, 400, 800), f(352, 2400, 0, 0)]));")
    assert r == [{"w": 352, "h": 2400}, None, {"w": 720, "h": 1600}, None,
                 None, None, None, {"w": 399, "h": 1600}, None, None]


def test_tall_capture_opens_fit_width_from_the_top():
    """무대 400×800 에 352×2400 — 맞춰 넣으면 폭 117px(무대 절반 200 밑)이라 폭 맞춤: 그림 352×2400 을 깔고 위 끝부터(가운데
    선 그림을 (2400−800)/2 = 800 내린다) 보인다. 배율 글은 100%(폭 맞춤이 1배)."""
    r = _run("boot(); openAt(a1); " + _TALL + " console.log(JSON.stringify([!!stage().cls['tm-tall'], oimg().style.width,"
             " oimg().style.height, oimg().style.transform, ov.querySelector('.tm-ov-zpct').textContent]));")
    assert r == [True, "352px", "2400px", "translate(0px,800px) scale(1)", "100%"]


def test_tall_drag_down_scrolls_instead_of_closing_and_up_scrolls_within_bounds():
    """폭 맞춤이면 아래로 끌어도 닫히지 않는다(위 끝이라 그대로) — 위로 천천히 300 끌면 300 굴러간다. 끝 너머로는 안 나간다.
    닫기는 Esc·[닫기]·뒤로 가기로 그대로."""
    r = _run("boot(); openAt(a1); " + _TALL + " var a = [];"
             " drag(0, 300, 80); a.push(talkMedia.isOpen(), oimg().style.transform, ov.style.opacity);"
             " drag(0, -300, 4000); a.push(oimg().style.transform);"
             " drag(0, -5000, 4000); a.push(oimg().style.transform);"
             " fire('keydown', body, {key: 'Escape'}); tick(); a.push(talkMedia.isOpen(), hist.stack.length);"
             " console.log(JSON.stringify(a));")
    assert r == [True, "translate(0px,800px) scale(1)", "", "translate(0px,500px) scale(1)",
                 "translate(0px,-800px) scale(1)", False, 1]


def test_tall_fast_flick_glides_further():
    """빠르게 튕기면 떼는 속도 × 0.3초만큼 더 미끄러진다 — 위로 100px 를 80ms 에(1250px/s) 끌면 100 + 375 = 475 굴러간다."""
    r = _run("boot(); openAt(a1); " + _TALL + " drag(0, -100, 80); console.log(JSON.stringify(oimg().style.transform));")
    assert r == "translate(0px,325px) scale(1)"


def test_tall_zoom_out_with_0_returns_to_fit_width_and_keeps_the_height():
    """폭 맞춤에서 키운 뒤 0 이면 폭 맞춤(1배)으로 돌아오고 보던 높이에 머문다 — 500 에서 + 로 1.5배면 750, 0 이면 다시 500."""
    r = _run("boot(); openAt(a1); " + _TALL + " drag(0, -300, 4000); var a = [];"
             " fire('keydown', body, {key: '+'}); a.push(oimg().style.transform);"
             " fire('keydown', body, {key: '0'}); a.push(oimg().style.transform, ov.querySelector('.tm-ov-zout').disabled);"
             " console.log(JSON.stringify(a));")
    assert r == ["translate(0px,750px) scale(1.5)", "translate(0px,500px) scale(1)", True]


def test_tall_double_tap_and_pinch_zoom_and_come_back_to_the_same_height():
    """폭 맞춤의 두 번 톡은 2배 ↔ 1배(보던 높이 그대로), 두 손가락도 1~4배이고 놓으면 1배 밑은 1배로 — 높이는 그대로."""
    r = _run("boot(); openAt(a1); " + _TALL + " drag(0, -300, 4000); var a = []; dtap(); a.push(oimg().style.transform);"
             " dtap(); a.push(oimg().style.transform); var s = stage();"
             " tch('touchstart', s, [[150, 400], [250, 400]]); tch('touchmove', s, [[100, 400], [300, 400]]); a.push(oimg().style.transform);"
             " tch('touchmove', s, [[195, 400], [205, 400]]); tch('touchend', s, []); a.push(oimg().style.transform);"
             " console.log(JSON.stringify(a));")
    assert r == ["translate(0px,1000px) scale(2)", "translate(0px,500px) scale(1)", "translate(0px,1000px) scale(2)",
                 "translate(0px,500px) scale(1)"]


def test_tall_swipe_still_steps_and_next_image_drops_fit_width():
    """폭 맞춤에서도 좌우 넘기기는 산다 — 다음 그림으로 가면 폭 맞춤을 풀고(그 그림이 불러와지면 다시 잰다) 가운데 1배."""
    r = _run("boot(); openAt(a1); " + _TALL + " drag(-250, 0, 80);"
             " console.log(JSON.stringify([ct(), !!stage().cls['tm-tall'], oimg().style.width, oimg().style.transform]));")
    assert r == ["2 / 3", False, "", "translate(0px,0px) scale(1)"]


def test_tall_wheel_and_keys_scroll_and_ctrl_wheel_zooms():
    """폭 맞춤의 휠은 굴리기(아래로 100 → 위로 100 올라간다), Ctrl+휠은 키우기. 자판 ↓ 는 48px, End·Home 은 끝까지, 쪽은 80%.
    마우스 끌기도 1배에서 굴린다."""
    r = _run("boot(); openAt(a1); " + _TALL + " var s = stage(), a = [];"
             " a.push(fire('wheel', s, {deltaY: 100, deltaMode: 0, clientX: 200, clientY: 400}), oimg().style.transform);"
             " fire('keydown', body, {key: 'ArrowDown'}); a.push(oimg().style.transform);"
             " fire('keydown', body, {key: 'PageDown'}); a.push(oimg().style.transform);"
             " fire('keydown', body, {key: 'End'}); a.push(oimg().style.transform);"
             " fire('keydown', body, {key: 'Home'}); a.push(oimg().style.transform);"
             " a.push(fire('mousedown', s, {clientX: 200, clientY: 400, button: 0})); fire('mousemove', body, {clientX: 200, clientY: 300});"
             " fire('mouseup', body, {}); a.push(oimg().style.transform);"
             " fire('wheel', s, {deltaY: -100, deltaMode: 0, clientX: 200, clientY: 400, ctrlKey: true});"
             " a.push(ov.querySelector('.tm-ov-zpct').textContent); console.log(JSON.stringify(a));")
    assert r == [True, "translate(0px,700px) scale(1)", "translate(0px,652px) scale(1)", "translate(0px,12px) scale(1)",
                 "translate(0px,-800px) scale(1)", "translate(0px,800px) scale(1)", True, "translate(0px,700px) scale(1)", "122%"]


def test_ordinary_image_load_keeps_zoom_and_up_down_keys_do_nothing():
    """폭 맞춤이 아닌 그림은 불러와져도 키운 배율이 산다(그림이 늦게 와도 튀지 않는다). ↑·↓ 는 폭 맞춤에서만 굴린다."""
    r = _run("boot(); openAt(a1); dtap(); var im = oimg(); im.naturalWidth = 400; im.naturalHeight = 300; fire('load', im);"
             " var a = [oimg().style.transform, !!stage().cls['tm-tall']]; a.push(fire('keydown', body, {key: 'ArrowDown'}), oimg().style.transform);"
             " console.log(JSON.stringify(a));")
    assert r == ["translate(0px,0px) scale(2)", False, False, "translate(0px,0px) scale(2)"]


def test_footer_hint_line_and_its_css_shows_only_on_phone():
    """덮개 아래 줄 가운데 쪽지 「두 번 눌러 키우기 · 두 손가락으로 키우기」 — 넓은 창·정밀 포인터 묶음이 끈다(폰에서만). 폭 맞춤
    그림은 최대 폭·높이 묶음을 푼다."""
    import re
    r = _run("boot(); openAt(a1); var f = ov.querySelector('.tm-ov-foot');"
             " console.log(JSON.stringify(f.children.map(function(c){ return Object.keys(c.cls).join(' '); }).concat([ov.querySelector('.tm-ov-hint').textContent])));")
    assert r == ["tm-ov-prev", "tm-ov-hint", "tm-ov-next", "두 번 눌러 키우기 · 두 손가락으로 키우기"]
    shell = re.sub(r"/\*.*?\*/", "", ui.CSS, flags=re.S)
    assert ".tm-ov-stage.tm-tall img{max-width:none;max-height:none}" in shell
    assert ".tm-ov-hint{flex:1;" in shell and "font-size:var(--fs-meta,12px)" in shell.split(".tm-ov-hint{")[1].split("}")[0]
    wide = "".join(b.split("\n}")[0] for b in shell.split("@media (min-width:1180px),(pointer:fine){")[1:])
    assert ".tm-ov-hint{display:none}" in wide


# ── 못 받은 그림(이슈 #20064) ────────────────────────────────────────────────

def test_failed_shot_retries_once_then_becomes_retry_cell():
    """그림이 실패하면 2초 뒤 한 번 주소 끝 `r=1` 로 다시 받고, 또 실패하면 칸이 「다시 받기」가 된다. 그 칸을 누르면 덮개 대신
    `r=2` 로 다시 받고, 받으면 칸이 그림으로 돌아온다."""
    r = _run("boot(); var im = a1.querySelector('img'); fire('error', im);"
             " var s0 = [timers.length, timers[0].ms, a1.classList.contains('tm-fail')]; tick();"
             " var s1 = [im.getAttribute('src'), a1.classList.contains('tm-fail')]; fire('error', im);"
             " var x = a1.querySelector('.tm-failx');"
             " var s2 = [a1.classList.contains('tm-fail'), !!x, x && x._html.indexOf('다시 받기') >= 0, a1.getAttribute('aria-label')];"
             " var p = fire('click', a1);"
             " var s3 = [p, !!body.querySelector('.tm-ov'), im.getAttribute('src'), a1.classList.contains('tm-fail'), !!a1.querySelector('.tm-failx')];"
             " fire('error', im); var s4 = a1.classList.contains('tm-fail'); fire('load', im);"
             " var s5 = [a1.classList.contains('tm-fail'), !!a1.querySelector('.tm-failx')];"
             " console.log(JSON.stringify([s0, s1, s2, s3, s4, s5]));")
    assert r == [[1, 2000, False],
                 ["/issues/7/talk/img?sid=s&tid=t1&n=1&r=1", False],
                 [True, True, True, "그림을 못 받았다 — 다시 받기"],
                 [True, False, "/issues/7/talk/img?sid=s&tid=t1&n=1&r=2", False, False],
                 True,
                 [False, False]]


def test_failed_shot_enter_retries_and_other_shots_still_open_overlay():
    """실패 칸의 Enter 는 덮개를 열지 않고 다시 받는다(쿼리 없는 첨부 주소는 `?r=`). 다른 칸은 그대로 덮개를 연다."""
    r = _run("boot(); var im = a3.querySelector('img'); fire('error', im); tick(); fire('error', im);"
             " a3.focus(); var p = fire('keydown', a3, {key: 'Enter'});"
             " var s = [p, !!body.querySelector('.tm-ov'), im.getAttribute('src')]; openAt(a1);"
             " console.log(JSON.stringify([s, talkMedia.isOpen()]));")
    assert r == [[True, False, "/issues/7/file/3/img?r=2"], True]
