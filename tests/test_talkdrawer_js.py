"""web/talkdrawer.js — ＋ 서랍 순서 바꾸기(이슈 #20071 Task 6). 앞부분은 순수 판단(`window.WDTalkDrawer` 의 move·stepMove·toSaved),
뒷부분은 모드(들어가기 — 「순서 바꾸기」 칸·칸 길게 누르기, 끌기·고르기·‹ ›·글쇠, 옮길 때마다 저장, 기본 순서로·되돌리기, 나가기).
정본은 `specs/2026-12-08-talk-mine-20071-mockups/decisions.md` 결정 32~35·10절·12절 22·24~28.

`tests/test_talk_js.py` 의 대역 DOM 은 사건 거품·잡기 단계가 없어, 여기에 작은 DOM 을 따로 둔다(원장 판정 — `test_talkmine_js.py` 의
DOM 에 잡기 단계·`insertBefore`·칸 자리를 더했다). 시계(`setTimeout`·`Date.now`)와 진동(`navigator`)은 스크립트를 감싼 함수의 인자로
가짜를 넘긴다 — node 의 진짜 전역을 덮지 않는다. `root.scApi` 는 부른 것을 적는 대역이다. node 가 없으면 건너뛴다."""
import json

import ui
from test_sessionchat_js import _node

_HEAD = "var window = {};\n" + ui.TALKDRAWER_JS + "\nvar D = window.WDTalkDrawer;\n"


def _js(expr):
    return _node(_HEAD + f"console.log(JSON.stringify({expr}));")


# ── 순수 판단 ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_move_puts_the_key_at_the_place_and_clamps():
    r = _js("[D.move(['a','b','c','d'], 'c', 0), D.move(['a','b','c','d'], 'a', 9), D.move(['a','b'], 'z', 0),"
            " D.move(['a','b','c'], 'b', 1)]")
    assert r == [["c", "a", "b", "d"], ["b", "c", "d", "a"], ["a", "b"], ["a", "b", "c"]]


def test_step_move_one_and_a_row_of_four_stays_at_the_ends():
    nine = ["a", "b", "c", "d", "e", "f", "g", "h", "i"]
    r = _js(f"(function(o){{ return [D.stepMove(o,'a',-1), D.stepMove(o,'a',1), D.stepMove(o,'i',1), D.stepMove(o,'b',4),"
            f" D.stepMove(o,'f',-4), D.stepMove(o,'g',4), D.stepMove(o,'c',-4), D.stepMove(o,'z',1)]; }})({json.dumps(nine)})")
    assert r[0] == nine and r[2] == nine and r[5] == nine and r[6] == nine and r[7] == nine
    assert r[1] == ["b", "a", "c", "d", "e", "f", "g", "h", "i"]
    assert r[3] == ["a", "c", "d", "e", "f", "b", "g", "h", "i"]
    assert r[4] == ["a", "f", "b", "c", "d", "e", "g", "h", "i"]


def test_to_saved_keeps_the_unseen_keys_after_the_visible_order():
    """10절 그대로 — 저장값 `["last","gone","menu","pic"]` 로 그린 차례에서 `pic` 을 맨 앞으로 옮기면 끝에 `gone` 이 남는다."""
    vis = ["last", "menu", "pic", "cam", "file", "sid", "fz", "info", "list"]
    r = _js(f"D.toSaved(D.move({json.dumps(vis)}, 'pic', 0), ['last','gone','menu','pic'])")
    assert r == ["pic", "last", "menu", "cam", "file", "sid", "fz", "info", "list", "gone"]
    assert _js("D.toSaved(['a','b'], ['x','b','edit','y','a'])") == ["a", "b", "x", "y"]
    assert _js("D.toSaved(['a'], [])") == ["a"]


_KNOWN = "['pic','cam','file','sid','fz','info','menu','list','last']"


def test_to_saved_keeps_hidden_known_keys_in_their_saved_place():
    """내 글 0 으로 숨은 「마지막 내 글」·「내 글 목록」(아는 열쇠)은 저장값에서 바로 앞 이웃 뒤 자리를 지킨다(앞 이웃이 없으면 맨 앞).
    모르는 열쇠만 끝으로. 리뷰 재현 — 저장값 `["last","list","pic",…,"menu"]` 에서 「메뉴」를 맨 앞으로 옮겨도 두 칸은 끝으로 밀리지 않는다."""
    saved = ["last", "list", "pic", "cam", "file", "sid", "fz", "info", "menu"]
    vis = ["menu", "pic", "cam", "file", "sid", "fz", "info"]
    assert _js(f"D.toSaved({json.dumps(vis)}, {json.dumps(saved)}, {_KNOWN})") == \
        ["last", "list", "menu", "pic", "cam", "file", "sid", "fz", "info"]
    # 가운데 숨은 칸은 앞 이웃 뒤에, 그 뒤 숨은 칸은 앞서 넣은 숨은 칸 뒤에. 모르는 열쇠는 이웃이 되지 않고 끝에 원래 차례로
    saved2 = ["pic", "gone", "list", "cam", "last", "menu", "old"]
    vis2 = ["cam", "pic", "menu", "file", "sid", "fz", "info"]
    assert _js(f"D.toSaved({json.dumps(vis2)}, {json.dumps(saved2)}, {_KNOWN})") == \
        ["cam", "last", "pic", "list", "menu", "file", "sid", "fz", "info", "gone", "old"]
    # 10절 그대로 — 아는 열쇠 표를 줘도 `gone` 은 끝
    vis3 = ["last", "menu", "pic", "cam", "file", "sid", "fz", "info", "list"]
    assert _js(f"D.toSaved(D.move({json.dumps(vis3)}, 'pic', 0), ['last','gone','menu','pic'], {_KNOWN})") == \
        ["pic", "last", "menu", "cam", "file", "sid", "fz", "info", "list", "gone"]


def test_words_and_feel_values():
    r = _js("[D.T, D.FEEL]")
    assert r[0]["hint"] == "끌어서 옮기거나, 칸을 고른 뒤 ‹ › 로 옮긴다"
    assert r[0]["enter"] == "순서 바꾸기 — 칸을 끌거나 고른 뒤 ‹ › 로 옮긴다"
    assert r[0]["fail"] == "순서를 저장하지 못했다 — 이 화면에서만 바뀌었다"
    assert (r[0]["done"], r[0]["reset"], r[0]["undo"]) == ("완료", "기본 순서로", "되돌리기")
    assert r[1] == {"press": 500, "slop": 8, "buzz": 10, "eat": 450}


# ── 화면 — 작은 DOM(사건은 문서 → 대상 잡기 단계, 대상 → 문서 거품) ───────────────────────────────────────────────────────────

_DOM = r"""
function N(tag){ this.tagName = String(tag).toUpperCase(); this.a = {}; this.children = []; this.parentNode = null; this.ls = {}; this.cap = {};
  this.hidden = false; this.style = {}; this.text = null; }
N.prototype.getAttribute = function(k){ if (k === 'hidden') return this.hidden ? '' : null; return k in this.a ? this.a[k] : null; };
N.prototype.setAttribute = function(k, v){ if (k === 'hidden') { this.hidden = true; return; } this.a[k] = String(v); };
N.prototype.removeAttribute = function(k){ if (k === 'hidden') this.hidden = false; delete this.a[k]; };
N.prototype.hasAttribute = function(k){ return this.getAttribute(k) !== null; };
Object.defineProperty(N.prototype, 'className', {get: function(){ return this.a['class'] || ''; }, set: function(v){ this.a['class'] = v; }});
Object.defineProperty(N.prototype, 'classList', {get: function(){
  var n = this;
  function L(){ return (n.a['class'] || '').split(/\s+/).filter(Boolean); }
  return {contains: function(c){ return L().indexOf(c) >= 0; },
          add: function(c){ var l = L(); if (l.indexOf(c) < 0) l.push(c); n.a['class'] = l.join(' '); },
          remove: function(c){ n.a['class'] = L().filter(function(x){ return x !== c; }).join(' '); }};
}});
Object.defineProperty(N.prototype, 'dataset', {get: function(){
  var n = this;
  function k(p){ return 'data-' + String(p).replace(/[A-Z]/g, function(c){ return '-' + c.toLowerCase(); }); }
  return new Proxy({}, {get: function(t, p){ var v = n.a[k(p)]; return v === undefined ? undefined : v; },
                        set: function(t, p, v){ n.a[k(p)] = String(v); return true; }});
}});
Object.defineProperty(N.prototype, 'textContent', {
  get: function(){ return this.text !== null ? this.text : this.children.map(function(c){ return c.textContent; }).join(''); },
  set: function(v){ this.children = []; var t = new N('#text'); t.text = String(v); t.parentNode = this; this.children.push(t); }});
Object.defineProperty(N.prototype, 'innerHTML', {set: function(h){ this.children = []; parse(this, String(h)); }});
Object.defineProperty(N.prototype, 'firstElementChild', {get: function(){ return this.children.filter(function(c){ return c.text === null; })[0] || null; }});
N.prototype.appendChild = function(c){ if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.children.push(c); return c; };
N.prototype.insertBefore = function(c, ref){
  if (c.parentNode) c.parentNode.removeChild(c);
  var i = ref ? this.children.indexOf(ref) : -1;
  c.parentNode = this;
  if (i < 0) this.children.push(c); else this.children.splice(i, 0, c);
  if (doc.activeElement === c) doc.activeElement = null;         /* 진짜 브라우저처럼 — 옮긴 노드는 초점을 잃는다 */
  return c;
};
N.prototype.removeChild = function(c){ this.children = this.children.filter(function(x){ return x !== c; }); c.parentNode = null; return c; };
N.prototype.contains = function(o){ for (var x = o; x; x = x.parentNode) if (x === this) return true; return false; };
N.prototype.addEventListener = function(t, f, c){ var m = c ? this.cap : this.ls; (m[t] = m[t] || []).push(f); };
N.prototype.focus = function(){ doc.activeElement = this; };
N.prototype.setPointerCapture = function(id){ env.captured.push([this.getAttribute('data-d'), id]); };
N.prototype.matches = function(s){ return match1(this, s); };
N.prototype.closest = function(s){ for (var x = this; x && x.text === null; x = x.parentNode) if (match1(x, s)) return x; return null; };
N.prototype.querySelectorAll = function(s){ var out = []; (function walk(n){ n.children.forEach(function(c){ if (c.text !== null) return;
  if (match1(c, s)) out.push(c); walk(c); }); })(this); return out; };
N.prototype.querySelector = function(s){ return this.querySelectorAll(s)[0] || null; };
/* 칸 자리 — 서랍 안 보이는 칸(숨은 칸·모드 동안 붙박이 칸 빼고)의 차례 i 가 4열 칸(너비 80·높이 70, 서랍 위 끝 400) */
N.prototype.getBoundingClientRect = function(){
  var p = this.parentNode;
  if (p && p.classList.contains('tk-drawer') && this.classList.contains('tk-dt')) {
    var edit = env.root.classList.contains('tk-dedit');
    var vis = p.children.filter(function(c){ return c.text === null && c.classList.contains('tk-dt') && !c.hidden
      && !(edit && c.getAttribute('data-d') === 'edit'); });
    var i = vis.indexOf(this), left = (i % 4) * 80, top = 400 + Math.floor(i / 4) * 70;
    return {left: left, top: top, right: left + 80, bottom: top + 70, width: 80, height: 70};
  }
  return {left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0};
};
/* 하나짜리 고르개 — 꼬리표·#id·.class·[a]·[a=v]·[a="v"] 만 */
function match1(n, s){
  var m, rest = s, tag = /^[a-zA-Z]+/.exec(rest);
  if (tag) { if (n.tagName !== tag[0].toUpperCase()) return false; rest = rest.slice(tag[0].length); }
  while (rest) {
    if ((m = /^#([\w-]+)/.exec(rest))) { if (n.a.id !== m[1]) return false; }
    else if ((m = /^\.([\w-]+)/.exec(rest))) { if (!n.classList.contains(m[1])) return false; }
    else if ((m = /^\[([\w-]+)(=)?(?:"((?:[^"\\]|\\.)*)"|([^\]]*))?\]/.exec(rest))) {
      var v = n.getAttribute(m[1]), want = m[3] !== undefined ? m[3].replace(/\\(.)/g, '$1') : m[4];
      if (v === null) return false;
      if (m[2] === '=' && v !== want) return false;
    } else throw new Error('고르개를 못 읽는다: ' + s);
    rest = rest.slice(m[0].length);
  }
  return true;
}
function parse(root, h){
  var cur = root, re = /<\/([a-z0-9]+)\s*>|<([a-z0-9]+)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*>|([^<]+)/gi, m;
  while ((m = re.exec(h))) {
    if (m[1]) { cur = cur.parentNode || root; continue; }
    if (m[4]) { var t = new N('#text'); t.text = m[4].replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
      t.parentNode = cur; cur.children.push(t); continue; }
    var el = new N(m[2]), ar = /([\w-]+)(?:="([^"]*)")?/g, x;
    while ((x = ar.exec(m[3]))) el.setAttribute(x[1], x[2] === undefined ? '' : x[2].replace(/&quot;/g, '"').replace(/&amp;/g, '&'));
    cur.appendChild(el);
    if (!/^(input|br|img)$/i.test(m[2])) cur = el;
  }
}
/* 사건 — 문서 잡기 → 뿌리에서 대상까지 잡기 → 대상에서 뿌리까지 거품 → 문서 거품. stopPropagation 이면 거기서 끝 */
function fire(t, type, o){
  var e = Object.assign({type: type, target: t, defaultPrevented: false, stopped: false, detail: 0}, o || {});
  e.preventDefault = function(){ e.defaultPrevented = true; };
  e.stopPropagation = function(){ e.stopped = true; };
  var path = []; for (var x = t; x; x = x.parentNode) path.push(x);
  function run(m, self){ (m[type] || []).slice().forEach(function(f){ if (!e.stopped || f.__same) f.call(self, e); }); }
  (doc.cap[type] || []).slice().forEach(function(f){ if (!e.stopped) f(e); });
  for (var i = path.length - 1; i >= 0 && !e.stopped; i--) run(path[i].cap, path[i]);
  for (var j = 0; j < path.length && !e.stopped; j++) run(path[j].ls, path[j]);
  if (!e.stopped) (doc.ls[type] || []).slice().forEach(function(f){ f(e); });
  return e;
}
var doc = {activeElement: null, ls: {}, cap: {}, addEventListener: function(t, f, c){ var m = c ? this.cap : this.ls; (m[t] = m[t] || []).push(f); },
           createElement: function(t){ return new N(t); }, getElementById: function(){ return null; }};
var document = doc;
var env = {captured: []};
window.matchMedia = function(){ return {matches: true}; };
window.ls = {};
window.addEventListener = function(t, f){ (window.ls[t] = window.ls[t] || []).push(f); };
/* 시계 대역 — `tick(ms)` 가 그만큼 흘리며 때가 된 것을 차례로 부른다 */
var clock = {t: 1000, q: [], n: 0};
function fakeSetTimeout(f, ms){ var id = ++clock.n; clock.q.push({id: id, at: clock.t + (ms || 0), f: f, done: false}); return id; }
function fakeClearTimeout(id){ clock.q.forEach(function(x){ if (x.id === id) x.done = true; }); }
function tick(ms){
  var end = clock.t + ms;
  for (;;) {
    var due = clock.q.filter(function(x){ return !x.done && x.at <= end; }).sort(function(a, b){ return a.at - b.at; })[0];
    if (!due) break;
    clock.t = due.at; due.done = true; due.f();
  }
  clock.t = end;
}
var fakeDate = {now: function(){ return clock.t; }};
var buzz = [];
var fakeNav = {vibrate: function(ms){ buzz.push(ms); return true; }};
function flush(){ return new Promise(function(r){ setTimeout(r, 0); }); }

/* 칸 — talkview._drawer_tiles 꼴. 사진·카메라·파일은 label + input, 이슈 정보는 a, 나머지는 단추 */
var NAMES = {pic: '사진', cam: '카메라', file: '파일', sid: '받는 세션', fz: '글자 크기', info: '이슈 정보', menu: '메뉴', list: '내 글 목록',
             last: '마지막 내 글'};
function tile(k, lock){
  var ic = '<span class="msr" aria-hidden="true">x</span>', nm = '<span>' + NAMES[k] + '</span>';
  if (k === 'pic' || k === 'cam' || k === 'file')
    return '<label class="tk-dt" data-d="' + k + '"' + (lock ? ' aria-disabled="true"' : '') + '>' + ic + nm + '<input type="file" hidden></label>';
  if (k === 'info') return '<a class="tk-dt" data-d="info" href="/x/issues/7">' + ic + nm + '</a>';
  if (k === 'sid') return '<button type="button" class="tk-dt" data-d="sid" data-act="sheet">' + ic + nm + '<span class="tk-dn">2회차</span></button>';
  var act = {menu: ' aria-haspopup="menu"', list: ' data-act="mine-list"', last: ' data-act="mine-last"', fz: ' data-fzopen'}[k] || '';
  return '<button type="button" class="tk-dt" data-d="' + k + '"' + act + '>' + ic + nm + '</button>';
}
/* 대화 면 바닥 칸 한 벌 — 손잡이 줄 그릇·경고 줄·오가기 줄·작성 폼(＋·글 칸·안내 줄 그릇·서랍). 서랍은 열려 있다.
   `order` 는 그린 차례, `saved` 는 그릇 `data-order`. 뿌리 거품 click 듣개는 서랍 칸 동작(파일 고르기·메뉴·오가기·시트·서랍 닫기)의
   대역이고 부른 칸을 `env.acts` 에 적는다 */
function page(o){
  o = o || {};
  var order = o.order || ['last', 'menu', 'pic', 'cam', 'file', 'sid', 'fz', 'info', 'list'];
  var saved = o.saved || ['last', 'gone', 'menu', 'pic'];
  var root = new N('div');
  root.innerHTML = '<div id="sessionchat" class="sc talk" data-flow="/x/issues/7/talk/flow">'
    + '<div class="sc-body"><div class="sc-log"></div></div>'
    + '<div class="sc-dockwrap"><div class="tk-dbar" role="group" aria-label="서랍 순서 바꾸기" hidden></div>'
    + '<div class="tk-mwarn" role="status" hidden></div><div class="tk-mnav" role="group" aria-label="내 글" hidden></div>'
    + '<form class="sc-form"><button type="button" class="tk-plus">+</button><textarea name="text"></textarea>'
    + '<div class="tk-dhint" role="status"></div>'
    + '<div class="tk-drawer" id="tk-drawer-7" role="group" data-order="' + JSON.stringify(saved).replace(/"/g, '&quot;')
    + '" data-save="/x/talk/drawer" data-dflt="pic,cam,file,sid,fz,info,menu,list,last">'
    + order.map(function(k){ return tile(k, (o.lock || []).indexOf(k) >= 0); }).join('')
    + '<button type="button" class="tk-dt" data-d="edit" data-act="drawer-edit"><span class="msr" aria-hidden="true">drag_indicator</span>'
    + '<span>순서 바꾸기</span></button></div></form></div></div>';
  var r = root.firstElementChild;
  env.root = r; env.drawer = r.querySelector('.tk-drawer'); env.bar = r.querySelector('.tk-dbar'); env.hint = r.querySelector('.tk-dhint');
  (o.lock || []).forEach(function(k){ var i = env.drawer.querySelector('[data-d=' + k + ']').querySelector('input'); i.disabled = true; });
  env.calls = []; env.posts = []; env.acts = [];
  r.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target.closest('[data-d]') : null;
    if (t) env.acts.push(t.getAttribute('data-d'));
  });
  r.scApi = {
    post: function(url, data){ return new Promise(function(res){ env.posts.push({url: url, data: data, res: res}); }); },
    composeHold: function(on){ env.calls.push(['hold', on]); if (on) r.classList.add('tk-hold'); else r.classList.remove('tk-hold'); },
    state: function(){ return {}; }};
  (o.hide || []).forEach(function(k){ env.drawer.querySelector('[data-d=' + k + ']').hidden = true; });
  window.WDTalkDrawer.bind(r);
  return r;
}
function T(k){ return env.drawer.querySelector('[data-d=' + k + ']'); }
function B(e){ return env.bar.querySelector('[data-e=' + e + ']'); }
function keys(){ return env.drawer.children.filter(function(c){ return c.text === null && c.getAttribute('data-d') && c.getAttribute('data-d') !== 'edit'; })
  .map(function(c){ return c.getAttribute('data-d'); }); }
function pressed(){ return env.drawer.querySelectorAll('[aria-pressed=true]').map(function(c){ return c.getAttribute('data-d'); }); }
function click(el, detail){ return fire(el, 'click', {detail: detail === undefined ? 1 : detail}); }
function key(el, k){ return fire(el, 'keydown', {key: k}); }
function mid(el){ var r = el.getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2}; }
function pdown(el, x, y, o){ return fire(el, 'pointerdown', Object.assign({clientX: x, clientY: y, pointerId: 1, pointerType: 'touch', button: 0}, o || {})); }
function pmove(el, x, y){ return fire(el, 'pointermove', {clientX: x, clientY: y, pointerId: 1, pointerType: 'touch'}); }
function pup(el, x, y){ return fire(el, 'pointerup', {clientX: x, clientY: y, pointerId: 1, pointerType: 'touch'}); }
function answer(i, status){ env.posts[i].res({status: status, j: {}}); }
function sent(i){ return JSON.parse(env.posts[i].data.order); }
function hintText(){ var v = env.hint.querySelector('.tk-dht'); return v ? v.textContent : ''; }
function said(){ var v = env.hint.querySelector('.srlive'); return v ? v.textContent : ''; }
function on(){ return env.root.classList.contains('tk-dedit'); }
"""


def _run(scenario):
    js = ("var window = {};\n" + _DOM
          + "(function(setTimeout, clearTimeout, Date, navigator){\n" + ui.TALKDRAWER_JS
          + "\n})(fakeSetTimeout, fakeClearTimeout, fakeDate, fakeNav);\n(async function(){\n" + scenario
          + "\n})().then(function(r){ console.log(JSON.stringify(r)); },"
            " function(e){ console.error(e && e.stack || e); process.exit(3); });")
    return _node(js)


_ORDER = ["last", "menu", "pic", "cam", "file", "sid", "fz", "info", "list"]


def test_enter_by_tile():
    """「순서 바꾸기」 칸(Enter — click detail 0) → 모드. 뿌리 `tk-dedit`, 작성 줄을 빌리고(`composeHold`), 손잡이 줄
    [완료][기본 순서로] … [‹][›], 안내 줄, 알림. 서랍은 열린 채이고 칸 동작(서랍 닫기 포함)은 안 돈다. 초점은 첫 칸."""
    r = _run("""var root = page();
      var e = click(T('edit'), 0);
      var bar = env.bar;
      return {on: on(), hold: env.calls, bar: bar.hidden, texts: [B('done').textContent, B('reset').textContent],
              cls: [B('done').className, B('reset').className], nav: [B('prev').getAttribute('aria-label'), B('next').getAttribute('aria-label'),
              B('prev').getAttribute('aria-disabled'), B('next').getAttribute('aria-disabled')],
              hint: hintText(), said: said(), drawer: env.drawer.hidden, acts: env.acts, stop: e.stopped,
              focus: doc.activeElement && doc.activeElement.getAttribute('data-d'), pressed: pressed(),
              ap: T('menu').getAttribute('aria-pressed')};""")
    assert r["on"] is True and r["hold"] == [["hold", True]] and r["bar"] is False
    assert r["texts"] == ["완료", "기본 순서로"]
    assert "pri" in r["cls"][0].split() and "btn" in r["cls"][1].split()
    assert r["nav"] == ["고른 칸을 앞으로", "고른 칸을 뒤로", "true", "true"]
    assert r["hint"] == "끌어서 옮기거나, 칸을 고른 뒤 ‹ › 로 옮긴다"
    assert r["said"] == "순서 바꾸기 — 칸을 끌거나 고른 뒤 ‹ › 로 옮긴다"
    assert r["drawer"] is False and r["acts"] == [] and r["stop"] is True
    assert r["focus"] == "last" and r["pressed"] == [] and r["ap"] == "false"


def test_longpress_500ms_enters_and_lifts():
    """아무 칸 500ms 길게 누르기 → 모드에 들어가 그 칸을 든다(진동 10ms, 고름). 끌어 첫 자리에 놓으면 그 자리, 놓을 때 한 번 저장 —
    저장값의 보이지 않는 열쇠(`gone`)는 끝에 남는다. 알림 「「메뉴」 1번째로 옮겼다」."""
    r = _run("""var root = page(), m = mid(T('menu')), out = {};
      pdown(T('menu'), m.x, m.y);
      tick(499); out.early = on();
      tick(1); out.on = on(); out.lift = T('menu').classList.contains('tk-dlift'); out.buzz = buzz.slice(); out.pressed = pressed();
      out.cap = env.captured.slice(0, 1);
      var a = mid(T('last'));
      pmove(T('menu'), a.x + 2, a.y); out.mid = keys(); out.posts0 = env.posts.length;
      out.tf = !!T('menu').style.transform;
      pup(T('menu'), a.x + 2, a.y);
      out.keys = keys(); out.lift2 = T('menu').classList.contains('tk-dlift'); out.tf2 = T('menu').style.transform || '';
      out.posts = env.posts.length; out.url = env.posts[0].url; out.sent = sent(0); out.said = said(); out.pressed2 = pressed();
      return out;""")
    assert r["early"] is False and r["on"] is True and r["lift"] is True and r["buzz"] == [10] and r["pressed"] == ["menu"]
    assert r["cap"] == [["menu", 1]]
    assert r["mid"][:2] == ["menu", "last"] and r["posts0"] == 0 and r["tf"] is True
    assert r["keys"] == ["menu", "last", "pic", "cam", "file", "sid", "fz", "info", "list"]
    assert r["lift2"] is False and r["tf2"] == ""
    assert r["posts"] == 1 and r["url"] == "/x/talk/drawer"
    assert r["sent"] == ["menu", "last", "pic", "cam", "file", "sid", "fz", "info", "list", "gone"]
    assert r["said"] == "「메뉴」 1번째로 옮겼다" and r["pressed2"] == ["menu"]


def test_pointercancel_puts_the_tile_back_without_saving():
    """취소는 놓기가 아니다(이슈 #149) — 끌던 중 `pointercancel` 이면 들기 전 차례로 되돌리고 저장하지 않는다. 모드는 남는다."""
    r = _run("""var root = page(), out = {};
      click(T('edit')); var m = mid(T('fz')), a = mid(T('last'));
      pdown(T('fz'), m.x, m.y); pmove(T('fz'), a.x, a.y); out.mid = keys()[0];
      fire(T('fz'), 'pointercancel', {pointerId: 1});
      out.back = [keys(), env.posts.length, on(), T('fz').classList.contains('tk-dlift'), T('fz').style.transform || ''];
      var c = click(T('fz')); out.eat = c.stopped && pressed().length === 1;
      return out;""")
    assert r["mid"] == "fz"
    assert r["back"] == [_ORDER, 0, True, False, ""]
    assert r["eat"] is True


def test_longpress_cancel_on_8px():
    """길게 누르는 동안 8px 넘게 움직이면 취소 — 모드에 안 들고 진동도 없다. 4px 흔들림은 그대로 길게 누르기."""
    r = _run("""var root = page(), m = mid(T('fz')), out = {};
      pdown(T('fz'), m.x, m.y); tick(200); pmove(T('fz'), m.x + 9, m.y); tick(600);
      out.cancel = [on(), buzz.length];
      pup(T('fz'), m.x + 9, m.y);
      pdown(T('fz'), m.x, m.y); tick(200); pmove(T('fz'), m.x + 4, m.y + 4); tick(300);
      out.keep = [on(), buzz.length];
      return out;""")
    assert r["cancel"] == [False, 0]
    assert r["keep"] == [True, 1]


def test_click_after_longpress_is_eaten():
    """길게 누르기·끌기 뒤 손을 뗀 click 은 450ms 안이면 먹는다 — 모드 밖이어도(Esc 로 나온 뒤) 칸 동작이 안 돈다."""
    r = _run("""var root = page(), m = mid(T('menu')), out = {};
      pdown(T('menu'), m.x, m.y); tick(500); pup(T('menu'), m.x, m.y);
      var e = click(T('menu')); out.eat = [e.defaultPrevented, e.stopped, pressed(), env.acts.slice()];
      tick(451); click(T('menu')); out.after = pressed();
      pdown(T('fz'), mid(T('fz')).x, mid(T('fz')).y); tick(100); var f = mid(T('fz'));
      pmove(T('fz'), f.x + 20, f.y); pup(T('fz'), f.x + 20, f.y);
      key(T('fz'), 'Escape'); fire(env.root.querySelector('.sc-body'), 'keydown', {key: 'Escape'});
      out.off = on();
      click(T('fz')); out.outside = env.acts.slice();
      tick(451); click(T('fz')); out.later = env.acts.slice();
      return out;""")
    assert r["eat"] == [True, True, ["menu"], []]
    assert r["after"] == []
    assert r["off"] is False and r["outside"] == [] and r["later"] == ["fz"]


def test_mode_blocks_file_pickers():
    """모드 동안 서랍 파일 셋 `input` 은 `disabled`, label click 기본 동작도 막는다. 나가면 원래 값 — 잠긴 칸은 잠긴 채."""
    r = _run("""var root = page({lock: ['cam']}), out = {};
      var ins = function(){ return ['pic', 'cam', 'file'].map(function(k){ return !!T(k).querySelector('input').disabled; }); };
      out.before = ins();
      click(T('edit'));
      out.mode = ins();
      var e = click(T('pic')); out.click = [e.defaultPrevented, env.acts.slice()];
      click(B('done'));
      out.after = ins();
      return out;""")
    assert r["before"] == [False, True, False]
    assert r["mode"] == [True, True, True]
    assert r["click"] == [True, []]
    assert r["after"] == [False, True, False]


def test_mode_tile_click_does_nothing():
    """모드 동안 칸 click 은 칸 동작(메뉴·오가기·시트·이슈 정보 링크)을 돌리지 않고 고르기만 한다 — 「메뉴」 칸 자신의 듣개도 안 돈다."""
    r = _run("""var root = page(), out = {}, own = [];
      T('menu').addEventListener('click', function(){ own.push('menu'); });
      click(T('edit'));
      var e = click(T('menu')); out.menu = [own.slice(), env.acts.slice(), pressed(), said(), e.defaultPrevented];
      out.nav = [B('prev').getAttribute('aria-disabled'), B('next').getAttribute('aria-disabled')];
      click(T('menu')); out.again = [pressed(), T('menu').getAttribute('aria-pressed')];
      var a = click(T('info')); out.info = [a.defaultPrevented, env.acts.slice(), pressed()];
      click(T('last')); out.first = [pressed(), B('prev').getAttribute('aria-disabled'), B('next').getAttribute('aria-disabled')];
      click(T('list')); out.end = [B('prev').getAttribute('aria-disabled'), B('next').getAttribute('aria-disabled')];
      out.posts = env.posts.length;
      return out;""")
    assert r["menu"] == [[], [], ["menu"], "「메뉴」 골랐다", True]
    assert r["nav"] == ["false", "false"]
    assert r["again"] == [[], "false"]
    assert r["info"] == [True, [], ["info"]]
    assert r["first"] == [["last"], "true", "false"]
    assert r["end"] == ["false", "true"]
    assert r["posts"] == 0


def test_select_and_arrows_post_once_each():
    """고른 칸을 손잡이 줄 ‹ › 로 한 칸씩 — 누를 때마다 POST 한 번(토큰은 `scApi.post` 몫, 몸은 `order`=JSON). 쉬는 ‹ 는 아무 일 없다."""
    r = _run("""var root = page(), out = {};
      click(T('edit')); click(T('fz'));
      click(B('prev')); out.p1 = [keys(), env.posts.length, said()];
      answer(0, 200); await flush();
      click(B('next')); out.p2 = [keys(), env.posts.length, said()];
      answer(1, 200); await flush();
      click(T('fz')); click(T('last')); click(B('prev'));
      out.idle = [keys(), env.posts.length];
      out.sent = [sent(0), sent(1)];
      return out;""")
    assert r["p1"] == [["last", "menu", "pic", "cam", "file", "fz", "sid", "info", "list"], 1, "「글자 크기」 6번째로 옮겼다"]
    assert r["p2"] == [_ORDER, 2, "「글자 크기」 7번째로 옮겼다"]
    assert r["idle"] == [_ORDER, 2]
    assert r["sent"][0][-1] == "gone" and r["sent"][1] == _ORDER + ["gone"]


def test_keys_left_right_up_down():
    """모드 안 칸에서 ← → 한 칸, ↑ ↓ 네 칸(끝이면 그대로), Enter·Space 고르기(뒤따르는 click 은 다시 고르지 않는다). 옮긴 칸에 초점이
    남는다. 기본 차례에서 「메뉴」 ← 두 번 → 5번째."""
    r = _run("""var root = page({order: ['pic','cam','file','sid','fz','info','menu','list','last'], saved: []}), out = {};
      click(T('edit'), 0);
      var e = key(T('menu'), 'ArrowLeft'); answer(0, 200); await flush(); key(T('menu'), 'ArrowLeft'); answer(1, 200); await flush();
      out.left = [keys(), said(), e.defaultPrevented, doc.activeElement && doc.activeElement.getAttribute('data-d'), pressed()];
      key(T('menu'), 'ArrowRight'); answer(2, 200); await flush(); out.right = keys().indexOf('menu');
      key(T('menu'), 'ArrowUp'); answer(3, 200); await flush(); out.up = keys().indexOf('menu');
      key(T('menu'), 'ArrowUp'); out.upEnd = [keys().indexOf('menu'), env.posts.length];
      key(T('menu'), 'ArrowDown'); answer(4, 200); await flush(); out.down = keys().indexOf('menu');
      key(T('pic'), 'Enter'); var c = click(T('pic'), 0); out.enter = [pressed(), c.defaultPrevented];
      key(T('pic'), ' '); out.space = pressed();
      out.posts = env.posts.length;
      return out;""")
    assert r["left"][0] == ["pic", "cam", "file", "sid", "menu", "fz", "info", "list", "last"]
    assert r["left"][1] == "「메뉴」 5번째로 옮겼다" and r["left"][2] is True and r["left"][3] == "menu" and r["left"][4] == ["menu"]
    assert r["right"] == 5 and r["up"] == 1 and r["upEnd"] == [1, 4] and r["down"] == 5
    assert r["enter"] == [["pic"], True] and r["space"] == []
    assert r["posts"] == 5


def test_save_coalesces():
    """앞 요청이 끝나기 전에 두 번 더 옮기면, 앞 요청이 끝난 뒤 마지막 값으로 한 번만 보낸다."""
    r = _run("""var root = page(), out = {};
      click(T('edit')); click(T('sid'));
      click(B('prev')); click(B('prev')); click(B('prev'));
      out.n0 = env.posts.length;
      answer(0, 200); await flush(); await flush();
      out.n1 = env.posts.length; out.last = sent(1); out.keys = keys();
      answer(1, 200); await flush();
      out.n2 = env.posts.length;
      return out;""")
    assert r["n0"] == 1 and r["n1"] == 2 and r["n2"] == 2
    assert r["keys"] == ["last", "menu", "sid", "pic", "cam", "file", "fz", "info", "list"]
    assert r["last"] == r["keys"] + ["gone"]


def test_save_fail_warns_and_keeps_order():
    """저장 실패 — 화면 차례는 그대로, 안내 줄 자리에 경고(`warning_amber`·경고 꼴·글). 다음 옮기기에서 다시 보내고 되면 경고가 걷힌다."""
    r = _run("""var root = page(), out = {};
      click(T('edit')); click(T('pic'));
      click(B('prev')); answer(0, 500); await flush();
      out.fail = [keys(), env.hint.classList.contains('warn'), hintText(), env.hint.querySelector('.msr') && env.hint.querySelector('.msr').textContent,
                  said()];
      click(B('prev')); out.n = env.posts.length; out.again = sent(1);
      answer(1, 200); await flush();
      out.ok = [env.hint.classList.contains('warn'), hintText()];
      return out;""")
    assert r["fail"] == [["last", "pic", "menu", "cam", "file", "sid", "fz", "info", "list"], True,
                         "순서를 저장하지 못했다 — 이 화면에서만 바뀌었다", "warning_amber", "순서를 저장하지 못했다 — 이 화면에서만 바뀌었다"]
    assert r["n"] == 2 and r["again"] == ["pic", "last", "menu", "cam", "file", "sid", "fz", "info", "list", "gone"]
    assert r["ok"] == [False, "끌어서 옮기거나, 칸을 고른 뒤 ‹ › 로 옮긴다"]


def test_default_then_undo():
    """「기본 순서로」 → 기본 차례(그릇 `data-dflt`)로 저장하고 단추 글이 「되돌리기」. 누르면 바로 전 차례로 저장하고 「기본 순서로」.
    기본으로 돌린 뒤 다른 칸을 옮기면 「기본 순서로」로 돌아온다."""
    r = _run("""var root = page(), out = {};
      click(T('edit'));
      click(B('reset')); answer(0, 200); await flush();
      out.dflt = [keys(), B('reset').textContent, sent(0)];
      click(B('reset')); answer(1, 200); await flush();
      out.undo = [keys(), B('reset').textContent, sent(1)];
      click(B('reset')); answer(2, 200); await flush();
      click(T('menu')); click(B('next')); answer(3, 200); await flush();
      out.moved = B('reset').textContent;
      click(B('reset')); answer(4, 200); await flush(); click(B('done')); click(T('edit'));
      out.exit = B('reset').textContent;
      return out;""")
    dflt = ["pic", "cam", "file", "sid", "fz", "info", "menu", "list", "last"]
    assert r["dflt"] == [dflt, "되돌리기", dflt + ["gone"]]
    assert r["undo"] == [_ORDER, "기본 순서로", _ORDER + ["gone"]]
    assert r["moved"] == "기본 순서로" and r["exit"] == "기본 순서로"


def test_exit_by_done_esc_outside():
    """나가기 — 「완료」(초점은 「순서 바꾸기」 칸), Esc(문서 잡기 단계에서 먹는다), 서랍·손잡이 줄 바깥 누름, 면 떠남. 작성 줄이 돌아오고
    손잡이 줄은 숨고 고름은 걷히고 서랍은 열린 채. 손잡이 줄·안내 줄 안 누름은 나가지 않는다."""
    r = _run("""var root = page(), out = {};
      click(T('edit')); click(T('pic')); click(B('done'));
      out.done = [on(), env.calls.slice(), env.bar.hidden, env.drawer.hidden, doc.activeElement && doc.activeElement.getAttribute('data-d'),
                  T('pic').getAttribute('aria-pressed')];
      click(T('edit'));
      var e = fire(env.root.querySelector('.sc-body'), 'keydown', {key: 'Escape'});
      out.esc = [on(), e.stopped, e.defaultPrevented, env.drawer.hidden];
      click(T('edit'));
      pdown(B('next'), 0, 0); pdown(env.hint, 0, 0); pdown(T('cam'), 1, 401); pup(T('cam'), 1, 401);
      out.inside = on();
      pdown(env.root.querySelector('.sc-body'), 0, 0);
      out.out = [on(), env.drawer.hidden];
      click(T('edit')); (window.ls.pagehide || []).forEach(function(f){ f({}); });
      out.leave = on();
      var k = fire(env.root.querySelector('.sc-body'), 'keydown', {key: 'Escape'}); out.idleEsc = k.stopped;
      return out;""")
    assert r["done"] == [False, [["hold", True], ["hold", False]], True, False, "edit", None]
    assert r["esc"] == [False, True, True, False]
    assert r["inside"] is True
    assert r["out"] == [False, False]
    assert r["leave"] is False and r["idleEsc"] is False


_HID_SAVED = ["last", "list", "pic", "cam", "file", "sid", "fz", "info", "menu"]


def test_hidden_mine_tiles_are_not_moved_and_keep_their_saved_place():
    """내 글 0 인 면(두 칸이 `hidden` 으로 그려진다) — 모드의 차례·걸음·‹ ›·끌기는 보이는 칸만 센다. ↓(네 칸)는 보이는 칸 네 개를 건너고
    숨은 칸은 고를 수도 들 수도 없다. 저장값에서 두 칸은 제자리(앞 이웃 뒤)를 지키고, DOM 에서도 그 자리에 서 있어 다시 보이면 빈틈
    없이 제자리다."""
    r = _run("""var root = page({order: %s, saved: %s, hide: ['last', 'list']}), out = {};
      click(T('edit'), 0);
      key(T('pic'), 'ArrowDown'); answer(0, 200); await flush();
      out.down = [keys().filter(function(k){ return !T(k).hidden; }), sent(0), keys()];
      click(T('menu')); click(B('prev')); click(B('prev')); click(B('prev')); click(B('prev')); click(B('prev')); click(B('prev'));
      answer(1, 200); await flush(); await flush();
      out.front = [keys().filter(function(k){ return !T(k).hidden; }), sent(env.posts.length - 1), keys(), B('prev').getAttribute('aria-disabled')];
      var lp = pdown(T('last'), 1, 1); tick(600);
      out.hiddenPress = [on(), T('last').getAttribute('aria-pressed'), pressed()];
      return out;""" % (json.dumps(_HID_SAVED), json.dumps(_HID_SAVED)))
    assert r["down"][0] == ["cam", "file", "sid", "fz", "pic", "info", "menu"]
    assert r["down"][1] == ["last", "list", "cam", "file", "sid", "fz", "pic", "info", "menu"]
    assert r["down"][2] == r["down"][1]
    assert r["front"][0] == ["menu", "cam", "file", "sid", "fz", "pic", "info"]
    assert r["front"][1] == ["last", "list", "menu", "cam", "file", "sid", "fz", "pic", "info"]
    assert r["front"][2] == r["front"][1] and r["front"][3] == "true"
    assert r["hiddenPress"] == [True, "false", ["menu"]]


def test_default_with_hidden_tiles_saves_the_default_and_undo_restores_their_place():
    """숨은 칸이 있는 면에서 「기본 순서로」 — 보이는 칸은 기본 차례, 숨은 아는 칸은 저장값에서 빠져 서버가 기본 자리(끝)에 그린다.
    「되돌리기」는 바로 전 저장값 그대로(숨은 칸의 자리 포함)."""
    r = _run("""var root = page({order: %s, saved: %s, hide: ['last', 'list']}), out = {};
      click(T('edit'), 0);
      click(B('reset')); answer(0, 200); await flush();
      out.dflt = [sent(0), keys()];
      click(B('reset')); answer(1, 200); await flush();
      out.undo = [sent(1), keys()];
      return out;""" % (json.dumps(_HID_SAVED), json.dumps(_HID_SAVED)))
    assert r["dflt"][0] == ["pic", "cam", "file", "sid", "fz", "info", "menu"]
    assert r["dflt"][1] == ["pic", "cam", "file", "sid", "fz", "info", "menu", "list", "last"]
    assert r["undo"] == [_HID_SAVED, _HID_SAVED]


def test_page_has_the_hint_and_bar_slots_and_the_script(monkeypatch):
    """talkview — 손잡이 줄 그릇은 경고 줄 앞(작성 줄 자리, 숨김), 안내 줄 그릇은 폼 안 서랍 바로 앞, 스크립트는 `TALKMINE_JS` 뒤."""
    import commits
    import talkview
    import tracker
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "서랍", size="S")
    code, page = talkview.render_page("tok", iid, agents={}, registry=None)
    assert code == 200
    assert ('<div class="tk-dbar" role="group" aria-label="서랍 순서 바꾸기" hidden></div><div class="tk-mwarn" role="status" hidden>'
            in page)
    assert '<div class="tk-dhint" role="status"></div><div class="tk-drawer"' in page
    assert page.index(f"<script>{ui.TALKMINE_JS}</script>") < page.index(f"<script>{ui.TALKDRAWER_JS}</script>")
