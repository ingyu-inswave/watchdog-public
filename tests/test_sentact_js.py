"""web/sentact.js — 보낸 글 옆 그림 하나(취소·멈춤·더 보기)의 누름과 글쇠(이슈 #20705 Task 8). 정본은
`specs/2026-12-24-unsend-20705-mockups/decisions.md` 2·3·6·8절.

DOM 은 `test_talkdrawer_js.py` 의 작은 DOM(잡기·거품 단계)에 빈 곳 몇을 채워 쓴다 — `innerHTML` 읽기, 자손·쉼표·`:not` 고르개, 지운 노드의
초점은 body 로, `stopImmediatePropagation`. 앞쪽은 `api` 대역으로 `sentact.js` 만, 뒤쪽(`_CHAT`)은 `web/sessionchat.js` 를 함께 실어
올리는 중 말풍선과 글 칸까지 잰다. node 가 없으면 건너뛴다."""
import json

import sessionchat_data as sd
import ui
from test_sessionchat_js import SRC, _node
from test_talkdrawer_js import _DOM

_EXT = _DOM.replace("Object.defineProperty(N.prototype, 'innerHTML', {set: function(h){ this.children = [];",
                    "Object.defineProperty(N.prototype, 'innerHTML', {get: function(){ return ser(this); }, set: function(h){ lose(this, true); this.children.forEach(function(c){ c.parentNode = null; }); this.children = [];").replace(
    "n.a[k(p)] = String(v); return true; }});", "n.a[k(p)] = String(v); return true; }, deleteProperty: function(t, p){ delete n.a[k(p)]; return true; }});") + r"""
/* 노드가 문서에서 빠지면 초점은 body 로 간다 */
function lose(n, inner){ var a = doc.activeElement; if (a && n.contains(a) && !(inner && a === n)) doc.activeElement = doc.body; }
function ser(n){
  function tx(s){ return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
  return n.children.map(function(c){
    if (c.text !== null) return tx(c.text);
    var t = c.tagName.toLowerCase(), a = Object.keys(c.a).map(function(k){ return ' ' + k + '="' + String(c.a[k]).replace(/&/g, '&amp;').replace(/"/g, '&quot;') + '"'; }).join('');
    return '<' + t + a + (c.hidden ? ' hidden' : '') + '>' + (/^(input|br|img)$/.test(t) ? '' : ser(c) + '</' + t + '>');
  }).join('');
}
var plainRemove = N.prototype.removeChild;
N.prototype.removeChild = function(c){ lose(c); return plainRemove.call(this, c); };
N.prototype.remove = function(){ if (this.parentNode) this.parentNode.removeChild(this); };
/* 고르개 — 쉼표, 자손(빈칸)과 직속(`>`), `:not(하나)`·`:checked`. 낱개는 `match1` 이 읽는다 */
function one(n, s){
  s = s.replace(/^:scope/, '');
  var nots = [], bare = s.replace(/:not\(([^)]*)\)/g, function(_, x){ nots.push(x); return ''; }).replace(/:checked/, '[checked]').replace(/\^=/g, '^');
  return (!bare || match1(n, bare)) && nots.every(function(x){ return !one(n, x); });
}
function matches(n, s){
  return s.split(',').some(function(p){
    var parts = p.trim().replace(/\s*>\s*/g, ' > ').split(/\s+/);
    return (function go(x, i){
      if (!one(x, parts[i])) return false;
      if (!i) return true;
      if (parts[i - 1] === '>') return !!x.parentNode && go(x.parentNode, i - 2);
      for (var u = x.parentNode; u; u = u.parentNode) if (go(u, i - 1)) return true;
      return false;
    })(n, parts.length - 1);
  });
}
N.prototype.matches = function(s){ return matches(this, s); };
N.prototype.closest = function(s){ for (var x = this; x && x.text === null; x = x.parentNode) if (matches(x, s)) return x; return null; };
N.prototype.querySelectorAll = function(s){ var out = []; (function walk(n){ n.children.forEach(function(c){ if (c.text !== null) return;
  if (matches(c, s)) out.push(c); walk(c); }); })(this); return out; };
N.prototype.scrollIntoView = function(){};
N.prototype.click = function(){ env.clicked = (env.clicked || []).concat([this.getAttribute('href')]); };
Object.defineProperty(N.prototype, 'nextSibling', {get: function(){ var l = this.parentNode ? this.parentNode.children : []; return l[l.indexOf(this) + 1] || null; }});
Object.defineProperty(N.prototype, 'firstChild', {get: function(){ return this.children[0] || null; }});
Object.defineProperty(N.prototype, 'isConnected', {get: function(){ return doc.body.contains(this); }});
Object.defineProperty(N.prototype, 'attributes', {get: function(){ var n = this; return Object.keys(n.a).map(function(k){ return {name: k, value: n.a[k]}; }); }});
Object.defineProperty(N.prototype, 'content', {get: function(){ return this.tagName === 'TEMPLATE' ? this : undefined; }});
N.prototype.dispatchEvent = function(e){ fire(this, e.type, {}); return true; };
['title', 'type', 'name'].forEach(function(k){
  Object.defineProperty(N.prototype, k, {get: function(){ return this.a[k] || ''; }, set: function(v){ this.a[k] = String(v); }}); });
/* 사건 — `stopPropagation` 은 다음 노드부터, `stopImmediatePropagation` 은 같은 노드의 다음 듣개까지 막는다 */
fire = function(t, type, o){
  var e = Object.assign({type: type, target: t, defaultPrevented: false, detail: 0}, o || {}), stop = false, now = false;
  e.preventDefault = function(){ e.defaultPrevented = true; };
  e.stopPropagation = function(){ stop = true; };
  e.stopImmediatePropagation = function(){ stop = now = true; };
  var path = []; for (var x = t; x; x = x.parentNode) path.push(x);
  path.push(doc);
  function run(n, m){ if (stop) return; (n[m][type] || []).slice().forEach(function(f){ if (!now) f.call(n, e); }); }
  for (var i = path.length - 1; i >= 0; i--) run(path[i], 'cap');
  for (var j = 0; j < path.length; j++) run(path[j], 'ls');
  return e;
};
doc.body = new N('body'); doc.documentElement = new N('html'); doc.hidden = false; doc.activeElement = doc.body; doc.visibilityState = 'visible';
doc.dispatchEvent = function(e){ fire(doc.body, e.type, {}); };
doc.createTextNode = function(t){ var n = new N('#text'); n.text = String(t); return n; };
doc.removeEventListener = function(t, f){ [doc.ls, doc.cap].forEach(function(m){ m[t] = (m[t] || []).filter(function(g){ return g !== f; }); }); };
window.CustomEvent = function(t, o){ this.type = t; this.detail = o && o.detail; };
var calm = false, phoneOn = false, narrowOn = false;
fakeDate = function(ms){ return new globalThis.Date(ms === undefined ? clock.t : ms); };
fakeDate.now = function(){ return clock.t; };
window.matchMedia = function(q){ return {matches: /reduce/.test(q) ? calm : q === '(pointer:coarse)' ? phoneOn : phoneOn || narrowOn, addEventListener: function(){}}; };
/* 0ms 는 사건이 끝난 바로 뒤다 — 가짜 시계를 안 돌려도 다음 `flush` 에서 돈다 */
var laterFake = fakeSetTimeout;
fakeSetTimeout = function(f, ms){ return ms ? laterFake(f, ms) : setTimeout(f, 0); };
function fakeSetInterval(f, ms){ var id = -(++clock.n); (function again(){ var t = {id: id, at: clock.t + ms, done: false};
  t.f = function(){ if (t.dead) return; again(); f(); }; clock.q.push(t); })(); return id; }
function fakeClearInterval(id){ clock.q.forEach(function(x){ if (x.id === id) x.done = x.dead = true; }); }
function flush(){ return new Promise(function(r){ setTimeout(r, 0); }); }

/* 서버가 그린 내 말풍선(`sessionchat._look_html` 의 꼴) — {mid, look, line, due, h, text, menu:[열쇠…], notail, foot, cls} */
var ICON = {undo: 'undo', stop: 'stop', more: 'more_horiz'}, NAME = {undo: '보내기 취소', stop: '이 글 멈춤', more: '더 보기 — 이 글'};
function row(o){
  var id = o.mid, more = o.look === 'more';
  return '<div class="ln mine" data-k="m:' + id + '" data-h="' + (o.h || 'h1') + '" data-sid="S" data-mid="' + id + '" data-look="' + o.look + '"'
    + (o.due ? ' data-due="' + o.due + '"' : '') + '><span class="msr">person</span><div><span class="who">나</span><div class="txt">' + (o.text || id) + '</div>'
    + '<div class="sa-line' + (o.cls ? ' ' + o.cls : '') + '">' + (o.due ? '<span class="sa-n" aria-hidden="true"></span>초 뒤 보냄' : o.line || '읽음') + '</div></div>'
    + '<div class="sa-side"><time title="10:00:00">10:00</time><button type="button" class="sa-one" data-sa="' + o.look + '" aria-label="' + NAME[o.look] + '" title="'
    + NAME[o.look] + '"' + (more ? ' aria-haspopup="menu" aria-expanded="false"' : '') + '><span class="msr" aria-hidden="true">' + ICON[o.look] + '</span></button></div>'
    + '<div class="sa-menu" role="menu" aria-label="더 보기 — 이 글"' + (o.notail ? ' data-notail' : '') + ' hidden>' + (o.menu || ['again', 'move']).map(function(k){
      return '<button type="button" role="menuitem" data-sa="' + k + '"' + (k === 'open' ? ' data-href="/x/issues/9"' : '') + '>' + k + '</button>'; }).join('')
    + (o.foot ? '<p class="sa-foot">' + o.foot + '</p>' : '') + '</div></div>';
}
function fragHtml(rows, tail){ return '<div class="sc-frag" data-sa-tail="' + (tail || '') + '"><div class="sc-log">' + rows.map(row).join('') + '</div></div>'; }
var R = null;                                        /* 뿌리 */
function q(s){ return R.querySelector(s); }
function mine(mid){ return q('.ln.mine[data-mid="' + mid + '"]'); }
function btn(mid){ return mine(mid).querySelector('.sa-one'); }
function menu(mid){ return mine(mid).querySelector('.sa-menu'); }
function lineOf(mid){ var l = mine(mid) && mine(mid).querySelector('.sa-line'); return l ? l.textContent : null; }
function said(){ return q('.sa-live').textContent; }
/* 손 — 눌림과 누름, `x`·`y` 는 자리(기본은 그 그림마다 멀리) */
function tap(el, x, y){
  var at = {clientX: x === undefined ? 300 : x, clientY: y === undefined ? 100 : y, detail: 1};
  fire(el, 'pointerdown', at); fire(el, 'mousedown', at); return fire(el, 'click', at);
}
/* 글쇠 — 진짜 브라우저처럼 안 막힌 Enter 는 초점이 있는 단추의 click(detail 0)이 된다. 대상은 늘 지금 초점이다 */
function press(k, o){
  var t = doc.activeElement, e = fire(t, 'keydown', Object.assign({key: k}, o || {}));
  if (k === 'Enter' && !e.defaultPrevented && t.tagName === 'BUTTON') fire(t, 'click', {detail: 0, clientX: 0, clientY: 0});
  return e.defaultPrevented;
}
function up(k){ fire(doc.activeElement, 'keyup', {key: k}); }
"""

_PAGE = r"""
/* `sentact.js` 하나 — `api` 는 부른 것을 적는 대역이다. 답은 시험이 `answer(차례, 상태, 몸)` 으로 준다 */
function page(rows, o){
  o = o || {};
  var top = new N('div'); doc.body.appendChild(top);
  top.innerHTML = '<div class="sc talk"><div class="sc-body">' + fragHtml(rows, o.tail) + '</div><div class="tk-pend"></div><form><textarea></textarea></form></div>';
  R = top.firstElementChild;
  env.posts = []; env.fills = []; env.log = []; env.owed = o.owed || {};
  var ta = q('textarea'); ta.value = o.text || '';
  R.addEventListener('click', function(e){ if (e.defaultPrevented) env.handled = (env.handled || 0) + 1; });
  if (o.before) o.before(ta);
  function send(url, data){ return new Promise(function(res){ env.posts.push({url: url, data: data, res: res}); }); }
  env.api = {post: send, url: function(k){ return '/' + k; }, op: function(k, d, s){ return send('/' + k, Object.assign({sid: s || 'cur'}, d)); },
    give: function(mid){ return send('/give', {mid: mid}); }, kill: function(){ env.log.push('kill'); }, refresh: function(){ env.log.push('refresh'); },
    now: function(){ return clock.t; }, touch: function(){ return phoneOn; }, ta: ta, body: q('.sc-body'), iid: '7', sid: function(){ return 'cur'; },
    owed: function(){ return env.owed; }, owe: function(mid, r){ if (r) env.owed[mid] = r; else delete env.owed[mid]; },
    fill: function(t, f, s, fl, saved){ env.fills.push([t, f, s]); ta.value = window.WDSent.pure.join(t, ta.value); saved(); }, compose: function(){ return {text: ta.value, n: 0}; },
    focus: function(at){ ta.focus(); env.log.push(['focus', at]); }, pend: function(n, k){ env.log.push(['pend', n, k]); return k === 'peek' ? (o.pend || null) : true; }, unpend: function(mid){ env.log.push(['unpend', mid]); },
    dests: function(q){ return send('/dests', {q: q}); }, parts: function(){ return {text: ta.value, files: o.files || [], kf: [], swap: ''}; },
    clearSent: function(s){ env.log.push(['clear', s.text]); ta.value = ''; }, sendOn: function(to, s){ return send('/sendOn', {to: to, text: s.text, files: s.files.length}); },
    line: function(t){ env.log.push(['line', t]); }, lock: function(on){ if (on && env.locked) return false; env.locked = !!on; return true; }, raise: function(){ env.log.push('raise'); }};
  window.WDSent.bind(R, env.api);
  fire(R, 'tk:frag');
}
function answer(i, status, j){ env.posts[i].res({status: status, j: j || {}}); return flush(); }
/* 1초 갱신 — 열쇠 맞추기(`web/sessionchat.js` `merge`)처럼 지문이 다른 줄만 간다. 갈기 직전 `carry` */
function redraw(rows, tail){
  var t = new N('div'); t.innerHTML = fragHtml(rows, tail);
  var log = q('.sc-log'), nf = t.firstElementChild, olds = log.children.slice(), keep = [];
  nf.querySelector('.sc-log').children.slice().forEach(function(n){
    var o = olds.filter(function(x){ return x.getAttribute('data-k') === n.getAttribute('data-k'); })[0], put = n;
    if (o) { if (o.getAttribute('data-h') === n.getAttribute('data-h')) put = o; else window.WDSent.carry(o, n); }
    if (put !== o) log.appendChild(put);
    keep.push(put);
  });
  olds.forEach(function(x){ if (keep.indexOf(x) < 0) log.removeChild(x); });
  log.children = keep;
  q('.sc-frag').setAttribute('data-sa-tail', tail || '');
  fire(R, 'tk:frag');
}
"""

_WRAP = ("(function(setTimeout, clearTimeout, setInterval, clearInterval, Date){\n%s\n})"
         "(fakeSetTimeout, fakeClearTimeout, fakeSetInterval, fakeClearInterval, fakeDate);\n")


def _run(scenario):
    js = ("var window = {};\n" + _EXT + _PAGE
          + _WRAP % (ui.FEEL_JS + "\n" + ui.KBDBASE_JS + "\n" + ui.SENTACT_JS)
          + "(async function(){\n" + scenario + "\n})().then(function(r){ console.log(JSON.stringify(r)); },"
          " function(e){ console.error(e && e.stack || e); process.exit(3); });")
    return _node(js)


# ── 순수 판단 ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _js(expr):
    return _node("var window = {};\n" + ui.SENTACT_JS + f"\nvar P = window.WDSent.pure;\nconsole.log(JSON.stringify({expr}));")


def test_left_seconds():
    """남은 초는 올림이고 때가 지나도 1 이다(서버 `sentact.look` 과 같다). 테의 온 몫은 처음 본 남은 시간이 드는 가장 짧은 설정 값."""
    r = _js("[P.left(5000,0), P.left(5000,1), P.left(5000,4001), P.left(5000,5000), P.left(5000,9000), P.full(4900), P.full(3000), P.full(9000), P.full(30000)]")
    assert r == [5, 5, 1, 1, 1, 5000, 3000, 10000, 30000]


def test_seconds_and_ring_are_filled_at_the_first_paint():
    """첫 그림에 숫자가 빈 줄(「초 뒤 보냄」)이 안 보인다. 테는 움직임 줄이기면 안 그린다. 다 넘어가면 시계가 선다."""
    r = _run("""page([{mid: 'a', look: 'undo', due: clock.t + 5000}]);
      var o = {first: lineOf('a'), p: btn('a').style['--p']};
      tick(2100); o.later = lineOf('a'); o.p2 = btn('a').style['--p'];
      redraw([{mid: 'a', look: 'stop', h: 'h2', line: '보내는 중'}]); o.idle = clock.q.filter(function(x){ return !x.done && !x.dead; }).length;
      calm = true; redraw([{mid: 'b', look: 'undo', due: clock.t + 3000}]); o.calm = [lineOf('b'), btn('b').style['--p'] === undefined];
      return o;""")
    assert r == {"first": "5초 뒤 보냄", "p": "1.000", "later": "3초 뒤 보냄", "p2": "0.580", "idle": 0, "calm": ["3초 뒤 보냄", True]}


def test_join_before_draft():
    r = _js("[P.join('돌아온 글','쓰던 글'), P.join('돌아온 글',''), P.join('','쓰던 글'), P.join(null,undefined)]")
    assert r == ["돌아온 글\n쓰던 글", "돌아온 글", "쓰던 글", ""]


# ── 누름 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_undo_returns_text_files_and_swap_and_removes_the_bubble():
    """취소는 답을 보고 그린다. 누른 그림이 취소였다고 싣고(`saw`), 돌아온 글·첨부·대신할 글을 글 칸에 넣고 말풍선을 걷는다."""
    r = _run("""page([{mid: 'a', look: 'undo', due: clock.t + 5000}, {mid: 'b', look: 'undo', due: clock.t + 5000}]);
      tap(btn('b')); var o = {post: [env.posts[0].url, env.posts[0].data], wait: [!!mine('b'), btn('b').getAttribute('aria-busy'), env.fills.length]};
      await answer(0, 200, {did: 'cancel', text: '돌아온 글', files: [{id: 3, name: 'a.png', img: 1, x: 9}], swap: 'z1'});
      o.fill = env.fills; o.gone = !mine('b'); o.log = env.log; o.said = said(); o.focus = doc.activeElement === env.api.ta;
      return o;""")
    assert r["post"] == ["/mine/undo", {"mid": "b", "saw": "undo"}] and r["wait"] == [True, "true", 0]
    assert r["fill"] == [["돌아온 글", [{"id": 3, "name": "a.png", "img": True}], "z1"]]
    assert r["gone"] and r["focus"] and ["unpend", "b"] in r["log"] and "refresh" in r["log"]
    assert r["said"] == "보내기를 취소했다. 글은 글 칸에 있다"


def test_empty_did_fills_nothing():
    """`did` 가 비었으면 아무 일도 안 한 것이다 — 답에 글이 실려 와도 글 칸은 그대로다. 이미 답한 글이면 그렇게 말한다."""
    r = _run("""page([{mid: 'a', look: 'stop'}, {mid: 'b', look: 'stop'}]);
      tap(btn('a')); await answer(0, 200, {did: '', late: 'answered', text: '글'}); tick(700);
      tap(btn('b')); await answer(1, 200, {did: '', late: 'moved', moved: {st: 'sent', name: '#9 다른 이슈'}});
      return [env.fills, lineOf('a'), lineOf('b')];""")
    assert r == [[], "답함 · 멈춤은 늦었다", "「#9 다른 이슈」로 옮겼다"]


def test_stop_is_drawn_before_the_answer_and_late_undo_says_so():
    """멈춤은 기다리지 않고 「멈추는 중」과 점 셋이다. 취소를 눌렀는데 이미 읽었으면 「취소는 늦었다 · 멈추는 중」이고 다시 그려도 남는다."""
    r = _run("""page([{mid: 'a', look: 'stop'}, {mid: 'b', look: 'undo', due: clock.t + 200}]);
      tap(btn('a')); var o = {now: [lineOf('a'), btn('a').getAttribute('data-sa'), env.posts[0].data], said: said()};
      await answer(0, 200, {did: 'stop'}); tick(700);
      tap(btn('b')); await answer(1, 200, {did: 'stop', late: 'read'}); o.late = [lineOf('b'), btn('b').getAttribute('data-sa')];
      redraw([{mid: 'a', look: 'more', h: 'h2', line: '멈추는 중'}, {mid: 'b', look: 'more', h: 'h2', line: '멈추는 중'}]); o.kept = [lineOf('a'), lineOf('b')];
      redraw([{mid: 'a', look: 'more', h: 'h3', line: '멈춤 · 여기까지 했다'}, {mid: 'b', look: 'more', h: 'h3', line: '멈춤 · 여기까지 했다'}]); o.end = lineOf('b');
      return o;""")
    assert r["now"] == ["멈추는 중", "more", {"mid": "a"}] and r["said"] == "멈추는 중"
    assert r["late"] == ["취소는 늦었다 · 멈추는 중", "more"]
    assert r["kept"] == ["멈추는 중", "취소는 늦었다 · 멈추는 중"] and r["end"] == "멈춤 · 여기까지 했다"


def test_double_press_ignored():
    """600ms 안의 둘째 누름은 그 자리에 무엇이 와도 안 눌린다 — 멈춘 뒤 온 점 셋도, 취소해 줄이 올라온 뒤의 다른 글 그림도."""
    r = _run("""var o = {}; page([{mid: 'a', look: 'undo', due: clock.t + 5000}, {mid: 'b', look: 'stop'}, {mid: 'c', look: 'undo', due: clock.t + 5000}]);
      tap(btn('b'), 300, 200); tick(300); tap(btn('b'), 300, 200); o.dots = [env.posts.length, menu('b').hidden];
      tick(400); tap(btn('b'), 300, 200); o.open = menu('b').hidden; tap(q('textarea')); tick(700);
      tap(btn('c'), 300, 300); await answer(1, 200, {did: 'cancel', text: 'c'}); tick(300);
      tap(btn('a'), 310, 290); o.moved = env.posts.length;
      tick(400); tap(btn('a'), 310, 290); o.after = env.posts.length;
      return o;""")
    assert r == {"dots": [1, True], "open": False, "moved": 2, "after": 3}


def test_icon_that_just_turned_under_the_hand():
    """누르려던 취소가 막 멈춤으로 바뀌었으면 늦은 취소로 말한다(`saw=undo`). 막 점 셋으로 바뀌었으면 아무 일도 안 한다."""
    r = _run("""var o = {}; page([{mid: 'a', look: 'undo', due: clock.t + 100}, {mid: 'b', look: 'stop'}]);
      redraw([{mid: 'a', look: 'stop', h: 'h2'}, {mid: 'b', look: 'more', h: 'h2', line: '답함'}]); tick(200);
      tap(btn('b'), 0, 0); o.b = [env.posts.length, menu('b').hidden];
      tap(btn('a'), 300, 300); o.a = env.posts[0].data;
      return o;""")
    assert r == {"b": [0, True], "a": {"mid": "a", "saw": "undo"}}


def test_repeat_enter_once():
    """누르고 있는 Enter 는 한 번이다 — 그림이 점 셋으로 바뀌어도, 초점이 글 칸으로 가도 뗄 때까지 삼킨다."""
    r = _run("""var o = {}; page([{mid: 'a', look: 'stop'}, {mid: 'b', look: 'undo', due: clock.t + 9000}]);
      btn('a').focus(); press('Enter'); tick(700); o.rep = [press('Enter', {repeat: true}), press('Enter', {repeat: true})];
      o.n = env.posts.length; o.menu = menu('a').hidden; up('Enter');
      btn('b').focus(); press('Enter'); await answer(1, 200, {did: 'cancel', text: '글'}); tick(700);
      o.inTa = doc.activeElement === env.api.ta; o.eaten = press('Enter', {repeat: true}); up('Enter'); o.free = press('Enter');
      return o;""")
    assert r == {"rep": [True, True], "n": 1, "menu": True, "inTa": True, "eaten": True, "free": False}


def test_unreached_keeps_icon():
    """안 닿으면 그 줄이 빨갛고 그림은 누르던 그대로다. 다시 누르면 다시 간다. 글 칸은 안 건드린다."""
    r = _run("""var o = {}; page([{mid: 'a', look: 'undo', due: clock.t + 60000}, {mid: 'b', look: 'stop', line: '읽음'}]);
      tap(btn('a')); await answer(0, 0); o.a = [lineOf('a'), q('.sa-line').className, btn('a').getAttribute('data-sa'), btn('a').getAttribute('aria-busy'), said()];
      tick(700); tap(btn('a')); o.again = env.posts.length; await answer(1, 200, {did: 'cancel', text: '글'}); o.fill = env.fills.length;
      tick(700); tap(btn('b')); await answer(2, 503); o.b = [lineOf('b'), btn('b').getAttribute('data-sa'), btn('b').textContent];
      tick(700); tap(btn('b')); await answer(3, 409, {error: '세션이 꺼졌다'}); o.why = [lineOf('b'), btn('b').getAttribute('data-sa')];
      return o;""")
    assert r["a"] == ["취소가 안 닿았다 · 다시 누른다", "sa-line bad", "undo", None, "취소가 안 닿았다 · 다시 누른다"]
    assert r["again"] == 2 and r["fill"] == 1
    assert r["b"] == ["멈춤이 안 닿았다 · 다시 누른다", "stop", "stop"] and r["why"] == ["세션이 꺼졌다", "stop"]


def test_lost_answer_of_a_cancel_fetches_the_text_again():
    """취소의 답을 못 받았는데 그 글이 흐름에서 사라졌다 — 서버는 취소했다. 같은 조작을 한 번 더 불러 글을 받아 온다."""
    r = _run("""page([{mid: 'a', look: 'undo', due: clock.t + 5000}]); tap(btn('a')); await answer(0, 0);
      redraw([]); var n = env.posts.length; await answer(1, 200, {did: 'cancel', text: '살린 글'}); redraw([]);
      return [n, env.posts.length, env.fills.map(function(f){ return f[0]; })];""")
    assert r == [2, 2, ["살린 글"]]


# ── 점 셋 메뉴 ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_menu_takes_the_root_tail_at_opening_and_follows_it():
    """세션이 정하는 끝줄은 조각 뿌리의 `data-sa-tail` — 열 때 읽어 흐린 줄 앞에 붙이고, 열린 동안 바뀌면 다시 붙인다. `data-notail` 은 안 붙인다."""
    r = _run("""var rows = [{mid: 'a', look: 'more', foot: '흐린 줄'}, {mid: 'b', look: 'more', notail: 1}], o = {}; page(rows, {tail: 'all'});
      function keys(m){ return menu(m).children.map(function(c){ return c.getAttribute('data-sa') || c.className; }); }
      tap(btn('a')); o.a = keys('a'); o.exp = btn('a').getAttribute('aria-expanded');
      redraw(rows, 'unstop'); o.now = keys('a'); redraw(rows, ''); o.none = keys('a');
      tick(700); redraw(rows, 'all'); tap(btn('b')); o.b = keys('b'); o.shutA = menu('a').hidden;
      tick(700); tap(btn('b')); tick(700); tap(btn('a')); tap(q('[data-tail]'), 300, 180); o.post = env.posts[0].data;
      return o;""")
    assert r["a"] == ["again", "move", "all", "sa-foot"] and r["exp"] == "true"
    assert r["now"] == ["again", "move", "unstop", "sa-foot"] and r["none"] == ["again", "move", "sa-foot"]
    assert r["b"] == ["again", "move"] and r["shutA"] is True
    assert r["post"] == {"mid": "a", "how": "all"}


def test_menu_rows_do_their_own_thing():
    r = _run("""var o = {}, picked = null; page([{mid: 'a', look: 'more', menu: ['again', 'move', 'open', 'resend', 'give', 'kill']}]);
      R.tkSent.pick = function(c){ picked = c.mid; };
      async function go(k){ tap(btn('a')); tap(menu('a').querySelector('[data-sa=' + k + ']'), 300, 200); tick(700); await flush(); return menu('a').hidden; }
      o.shut = [await go('move'), await go('open'), await go('kill')]; o.picked = picked; o.href = env.clicked; o.kill = env.log.slice();
      await go('again'); await answer(0, 200, {did: 'stop', text: '글', files: [], swap: 'a'}); o.again = [env.posts[0].url, env.fills, lineOf('a')];
      await go('resend'); await answer(1, 200, {ok: true}); await go('give'); o.posts = env.posts.slice(1).map(function(p){ return [p.url, p.data]; });
      return o;""")
    assert r["shut"] == [True, True, True] and r["picked"] == "a" and r["href"] == ["/x/issues/9"] and r["kill"] == ["kill"]
    assert r["again"] == ["/mine/take", [["글", [], "a"]], "멈추는 중"]
    assert r["posts"] == [["/resend", {"sid": "S", "mid": "a"}], ["/give", {"mid": "a"}]]


def test_menu_stays_open_on_redraw():
    """1초 갱신이 말풍선을 갈아도 연 메뉴와 고르던 줄이 남는다. 그 글이 사라지면 닫힌다."""
    r = _run("""var o = {}; page([{mid: 'a', look: 'more'}, {mid: 'b', look: 'stop'}], {tail: 'all'});
      btn('a').focus(); press('.'); press('ArrowDown'); o.at = doc.activeElement.getAttribute('data-sa');
      redraw([{mid: 'a', look: 'more', h: 'h2', line: '멈춤'}, {mid: 'b', look: 'stop'}], 'all');
      o.kept = [menu('a').hidden, doc.activeElement === menu('a').querySelector('[data-sa=move]'), btn('a').getAttribute('aria-expanded')];
      press('ArrowDown'); o.tail = doc.activeElement.getAttribute('data-sa');
      redraw([{mid: 'b', look: 'stop'}], 'all'); o.gone = [R.tkSent.isOpen(), doc.activeElement === env.api.ta];
      return o;""")
    assert r == {"at": "move", "kept": [False, True, "true"], "tail": "all", "gone": [False, True]}


def test_menu_row_goes_away_with_its_focus():
    """열린 채 끝줄이 걷히면 초점이 메뉴에 남는다(body 로 빠지지 않는다)."""
    r = _run("""var rows = [{mid: 'a', look: 'more'}]; page(rows, {tail: 'all'}); btn('a').focus(); press('.'); press('End');
      var at = doc.activeElement.getAttribute('data-sa'); redraw(rows, ''); return [at, doc.activeElement === menu('a')];""")
    assert r == ["all", True]


# ── 글쇠 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_up_from_empty_only():
    """빈 글 칸의 ↑ 만 마지막 내 글의 그림으로 간다. 글이 있거나 수정자가 있거나 한글을 조합하는 중이면 글 칸의 것이다."""
    r = _run("""var o = {}, ta; page([{mid: 'a', look: 'more'}, {mid: 'b', look: 'stop'}]); ta = env.api.ta; ta.focus();
      ta.value = '글'; o.text = [press('ArrowUp'), doc.activeElement === ta]; ta.value = '';
      o.mod = [press('ArrowUp', {shiftKey: true}), press('ArrowUp', {isComposing: true}), press('ArrowDown')];
      o.up = [press('ArrowUp'), doc.activeElement === btn('b')]; press('ArrowUp'); o.up2 = doc.activeElement === btn('a');
      press('ArrowUp'); o.top = doc.activeElement === btn('a'); press('ArrowDown'); press('ArrowDown'); o.back = doc.activeElement === ta;
      press('ArrowUp'); press('Escape'); o.esc = doc.activeElement === ta;
      return o;""")
    assert r == {"text": [False, True], "mod": [False, False, False], "up": [True, True], "up2": True, "top": True, "back": True, "esc": True}


def test_slash_list_wins():
    """「/」 목록이 열렸으면 목록의 글쇠다 — 앞 듣개가 먹은 ↑ 는 안 받는다."""
    r = _run("""var list = true; page([{mid: 'a', look: 'stop'}], {before: function(ta){ ta.addEventListener('keydown', function(e){ if (list) e.preventDefault(); }); }});
      var ta = env.api.ta; ta.focus(); press('ArrowUp'); var held = doc.activeElement === ta; list = false; press('ArrowUp');
      return [held, doc.activeElement === btn('a')];""")
    assert r == [True, True]


def test_dot_opens_the_menu_and_esc_closes_only_it():
    """`.` 은 첫 줄에 초점을 준다. Esc 는 메뉴만 닫고 그림으로 돌아오고, 한 번 더면 글 칸이다."""
    r = _run("""var o = {}; page([{mid: 'a', look: 'stop'}]); btn('a').focus(); press('.');
      o.open = [menu('a').hidden, doc.activeElement.getAttribute('data-sa')];
      press('Escape'); o.shut = [menu('a').hidden, doc.activeElement === btn('a')]; press('Escape'); o.ta = doc.activeElement === env.api.ta;
      return o;""")
    assert r == {"open": [False, "again"], "shut": [True, True], "ta": True}


def test_focus_survives_merge():
    """그림을 누른 뒤 말풍선이 갈려도 초점은 그 자리에 남는다. Tab 자리는 그림 가운데 하나다."""
    r = _run("""var o = {}; page([{mid: 'a', look: 'stop'}, {mid: 'b', look: 'stop'}]); btn('a').focus(); press('Enter'); up('Enter'); await answer(0, 200, {did: 'stop'});
      var old = btn('a'); redraw([{mid: 'a', look: 'more', h: 'h2', line: '멈추는 중'}, {mid: 'b', look: 'stop'}]);
      o.same = old === btn('a'); o.focus = doc.activeElement === btn('a'); o.tab = [btn('a').getAttribute('tabindex'), btn('b').getAttribute('tabindex')];
      return o;""")
    assert r == {"same": False, "focus": True, "tab": ["0", "-1"]}


# ── 글 칸과 올리는 중 말풍선 — `web/sessionchat.js` 와 함께 ───────────────────────────────────────────────────────────────

_CHAT = r"""
/* 가짜 요청 — 조각 받기(GET)와 조작(POST)은 `calls`, 보내기는 `xhrs`. 저장소는 `ss`(글)·`db`(파일)이고 파일 쪽은 `release()` 때 돈다 */
var calls = [], xhrs = [], ss = {}, db = {}, held = [];
function fetch(url, o){ return new Promise(function(res){ calls.push({url: url, o: o || {}, res: res}); }); }
function reply(c, status, text){ c.res({ok: status < 300, status: status, text: function(){ return Promise.resolve(text); }}); return flush(); }
function loads(){ return calls.filter(function(c){ return !c.o.method; }); }
function posts(){ return calls.filter(function(c){ return c.o.method === 'POST'; }); }
function last(l){ return l[l.length - 1]; }
function body(c){ var o = {}; c.o.body.split('&').forEach(function(x){ var i = x.indexOf('='); o[x.slice(0, i)] = decodeURIComponent(x.slice(i + 1)); }); return o; }
function FormData(){ this.parts = []; }
FormData.prototype.append = function(k, v, n){ this.parts.push([k, n || v]); };
function form(x){ return x.body.parts.filter(function(p){ return ['token', 'sid', 'once', 'again'].indexOf(p[0]) < 0; }).map(function(p){ return p.join('='); }); }
function XMLHttpRequest(){ this.upload = {}; this.aborted = false; xhrs.push(this); }
XMLHttpRequest.prototype = {open: function(){}, setRequestHeader: function(){}, send: function(b){ this.body = b; }, abort: function(){ this.aborted = true; },
  progress: function(n, t){ this.upload.onprogress({loaded: n, total: t, lengthComputable: true}); }, out: function(){ this.upload.onload({}); },
  respond: function(s, j){ this.status = s; this.responseText = JSON.stringify(j); this.onload({}); return flush(); }, fail: function(){ this.onerror({}); return flush(); }};
var URL = {createObjectURL: function(){ return 'blob:x'; }, revokeObjectURL: function(){}};
window.localStorage = {getItem: function(k){ return k in ss ? ss[k] : null; }, setItem: function(k, v){ ss[k] = String(v); }, removeItem: function(k){ delete ss[k]; }};
/* 파일 저장소 — 읽기의 답도 트랜잭션의 끝(`oncomplete`)도 `release()` 때 온다 */
window.indexedDB = {open: function(){
  var n = 0, t = null;
  function end(){ if (!n && t && !t.over) { t.over = true; held.push(function(){ if (t.oncomplete) t.oncomplete(); }); } }
  function got(f){ var g = {}; n++; held.push(function(){ g.result = f(); if (g.onsuccess) g.onsuccess(); n--; end(); }); return g; }
  var rq = {result: {createObjectStore: function(){}, close: function(){}, transaction: function(){ return t = {objectStore: function(){ return {
    put: function(v, k){ db[k] = v; }, 'delete': function(k){ delete db[k]; }, get: function(k){ return got(function(){ return db[k]; }); }, getAllKeys: function(){ return got(function(){ return Object.keys(db); }); }}; }}; }}};
  held.push(function(){ rq.onsuccess(); end(); }); return rq; }};
async function release(){ do { while (held.length) held.shift()(); await flush(); } while (held.length); }
var stampN = 0;
function flow(rows, tail){ return fragHtml(rows, tail).replace('class="sc-frag"', 'class="sc-frag" data-stamp="s' + (++stampN) + '" data-block="idle" data-live="1" data-asked="1"'
  + ' data-wait="1" data-sent="1000" data-from="" data-lock=""' + (env.fragAttr || '')); }
async function show(rows, tail){ await reply(last(loads()), 200, flow(rows, tail)); }
var TA = null;
/* 대화 면 한 벌을 새로 연다 — 저장소는 그대로라 두 번 부르면 새로 읽은 것이다 */
async function open(rows, o){
  o = o || {};
  if (R) doc.body.removeChild(R.parentNode);
  calls = []; xhrs = []; held = []; doc.ls = {}; doc.cap = {};
  var top = new N('div'); doc.body.appendChild(top);
  top.innerHTML = '<div class="sc talk" data-iid="7" data-flow="/issues/7/talk/flow"' + (o.attr || '') + '><div class="sc-midslot"></div><div class="sc-body"></div><div class="tk-pend"></div>'
    + '<form class="sc-form"><input type="hidden" name="token"><select name="sid"></select><textarea name="text"></textarea><input type="file"><div class="sc-prev"></div>'
    + '<div class="sc-err"></div><button type="submit">보내기</button>' + (o.form || '') + '</form></div>';
  R = top.firstElementChild;
  q('input[name=token]').value = 'tok'; q('select').value = 'S'; TA = q('textarea'); TA.value = o.late || '';                     /* late — 스크립트가 오기 전에 친 글 */
  window.scBind(R);
  if (!o.hold) await release();
  await show(rows);
}
function type(t){ TA.value = t; fire(TA, 'input'); }
function pick(names){ var i = q('input[type=file]'); i.files = names.map(function(n){ return {name: n, type: 'image/png', size: 1000}; }); fire(i, 'change'); }
function send(){ fire(q('form'), 'submit'); return last(xhrs); }
function chips(){ return R.scApi.parts().files.map(function(f){ return f.name; }).concat(R.scApi.parts().kf.map(function(f){ return '#' + f.id; })); }
function pendLn(){ return q('.tk-pend').children[0] || null; }
function pb(){ return pendLn().querySelector('.sa-one'); }
function pl(){ return pendLn().querySelector('.sa-line').textContent; }
function mines(){ return R.querySelectorAll('.ln.mine').length; }
function saved(){ return ss['talk:draft:7'] ? JSON.parse(ss['talk:draft:7']) : null; }
"""


def _chat(scenario):
    js = ("var window = {};\n" + _EXT + _CHAT + _WRAP % (ui.KBDBASE_JS + "\n" + SRC)
          + "(async function(){\n" + scenario + "\n})().then(function(r){ console.log(JSON.stringify(r)); },"
          " function(e){ console.error(e && e.stack || e); process.exit(3); });")
    return _node(js)


def test_pending_bubble_becomes_the_held_one():
    """보내기를 누르면 서는 말풍선은 서버 말풍선과 같은 꼴이다. 든 글로 답하면 그 자리에서 이어 세고, 서버 줄이 서면 하나만 남는다 — 초점도 간다."""
    r = _chat("""var o = {}; await open([]); type('글'); pick(['a.png']); var x = send(); o.up = [pl(), pb().getAttribute('data-sa'), TA.value, chips()];
      x.progress(400, 1000); o.pct = pl(); pb().focus(); x.out();
      await x.respond(200, {ok: true, state: 'hold', mid: 'm1', due_ms: clock.t + 5000}); o.hold = [pl(), pendLn().getAttribute('data-look'), doc.activeElement === pb(), mines()];
      tick(1500); o.later = pl();
      await show([{mid: 'm1', look: 'undo', due: clock.t + 3500}]); o.server = [mines(), pendLn(), doc.activeElement === btn('m1'), lineOf('m1'), said()];
      return o;""")
    assert r["up"] == ["올리는 중 0%", "undo", "", []] and r["pct"] == "올리는 중 40%"
    assert r["hold"] == ["5초 뒤 보냄", "undo", True, 1] and r["later"] == "4초 뒤 보냄"
    assert r["server"] == [1, None, True, "4초 뒤 보냄", ""]


def test_pending_attachments_stand_as_the_server_draws_them():
    """올리는 중 말풍선의 첨부는 서버 줄과 같은 칸이다 — 그림이 앞, 파일 알약(이름과 크기)이 뒤, 이미 올라간 첨부도 선다. 막대는 제 파일을 따른다."""
    r = _chat("""var o = {}; await open([]); R.scApi.fill('글', [{id: 5, name: 'old.png', img: true}, {id: 6, name: 'old.txt'}]);
      var i = q('input[type=file]'); i.files = [{name: 'a.txt', type: 'text/plain', size: 3000}, {name: 'b.png', type: 'image/png', size: 1000}]; fire(i, 'change'); var x = send();
      var F = pendLn().querySelector('.files'); o.kinds = F.children.map(function(c){ return c.className; }); o.old = F.querySelector('img').getAttribute('src');
      o.txt = F.children.slice(2).map(function(c){ return c.textContent.replace(/\\s+/g, ' '); });
      x.progress(3000, 4000); o.bars = F.querySelectorAll('i').map(function(b){ return [b.getAttribute('data-i'), b.style.width]; }); return o;""")
    assert r["kinds"] == ["pf", "pf", "pill tm-file", "pill tm-file"] and r["old"] == "/issues/7/file/5/img"
    assert r["txt"] == ["attach_file old.txt", "attach_file a.txt 2KB"]
    assert r["bars"] == [["1", "0%"], ["0", "100%"]]


def test_cancel_during_upload_returns_everything():
    """본문이 다 나가기 전의 취소는 올리기를 끊고 글과 파일을 쓰던 것 앞에 돌려준다. 서버에 묻지 않는다."""
    r = _chat("""var o = {}; await open([]); type('먼저'); pick(['a.png']); var x = send(); type('쓰던 글'); pick(['b.png']);
      tap(pb()); await flush(); o.back = [x.aborted, TA.value, chips(), mines(), posts().length, said()];
      await x.respond(200, {ok: true, mid: 'm1'}); o.late = mines(); return o;""")
    assert r == {"back": [True, "먼저\n쓰던 글", ["a.png", "b.png"], 0, 0, "보내기를 취소했다. 글은 글 칸에 있다"], "late": 0}


def test_cancel_after_the_body_was_sent_asks_the_server():
    """다 나간 뒤의 취소는 끊지 않는다 — 글 칸에도 두면 두 번 간다. 답에 mid 가 오면 서버에 취소를 묻고, 서버가 돌려준 것만 글 칸에 온다."""
    r = _chat("""var o = {}; await open([]); type('글'); pick(['a.png']); var x = send(); x.out(); type('쓰던 글'); tap(pb()); await flush();
      o.wait = [x.aborted, TA.value, pb().getAttribute('aria-busy'), posts().length];
      await x.respond(200, {ok: true, state: 'hold', mid: 'm1', due_ms: clock.t + 5000}); var p = posts()[0]; o.ask = [p.url, body(p).mid, body(p).saw, TA.value];
      await reply(p, 200, JSON.stringify({ok: true, did: 'cancel', text: '글', files: [{id: 5, name: 'a.png', img: true}], swap: ''}));
      o.back = [TA.value, chips(), mines()]; return o;""")
    assert r["wait"] == [False, "쓰던 글", "true", 0]
    assert r["ask"] == ["/issues/7/sessionchat/mine/undo", "m1", "undo", "쓰던 글"]
    assert r["back"] == ["글\n쓰던 글", ["#5"], 0]


def test_cancel_wanted_and_the_send_failed():
    """취소를 누른 글을 관제소가 안 받았으면 글 칸으로 온다. 답을 못 받은 것은 `test_lost_send_asks_with_the_same_key_then_cancels` 다."""
    r = _chat("""await open([]); type('하나'); var x = send(); x.out(); tap(pb()); await x.respond(400, {error: '너무 길다'}); return [TA.value, mines(), said()];""")
    assert r == ["하나", 0, "보내기를 취소했다. 글은 글 칸에 있다"]


def test_unsure_failure_returns_with_swap():
    """들어갔는지 모르는 글을 다시 쓰면 고친 글이 그 글을 대신한다고 함께 간다. 그냥 못 간 글은 새 글이다."""
    r = _chat("""var o = {}; await open([]); type('글'); var x = send(); await x.respond(502, {error: '답이 없다', mid: 'm1', state: 'failed', unsure: true});
      o.bad = [pl(), pb().getAttribute('data-sa'), pendLn().querySelectorAll('[role=menuitem]').map(function(b){ return b.textContent; }), pendLn().querySelector('.sa-foot').textContent];
      tap(pb()); tap(pendLn().querySelector('[data-sa=again]'), 300, 180); await flush(); o.back = [TA.value, mines(), said()];
      type('고친 글'); o.form = form(send());
      await last(xhrs).respond(400, {error: '아니다'}); tick(700); o.why = pl(); tap(pb()); tap(pendLn().querySelector('[data-sa=again]'), 300, 180); await flush(); o.again = form(send());
      return o;""")
    assert r["bad"] == ["들어갔는지 모름 · 답이 없다", "more", ["다시 쓰기", "다른 대화로", "다시 보내기"], "세션이 받았을 수도 있다"]
    assert r["back"] == ["글", 0, "글을 글 칸에 가져왔다"]
    assert r["form"] == ["text=고친 글", "swap=m1"] and r["why"] == "전달 안 됨 · 아니다"
    assert r["again"] == ["text=고친 글", "swap=m1"]


def test_narrow_window_with_a_mouse_is_not_a_phone():
    """폭 320 의 조수 창은 폰 꼴로 그리지만 마우스와 자판을 쓴다 — 취소하면 초점이 글 칸으로 가고, 그림의 이름은 `title` 그대로다."""
    r = _chat("""var o = {}; narrowOn = true; await open([{mid: 'm1', look: 'undo', due: clock.t + 4000}]); o.tip = [btn('m1').getAttribute('title'), btn('m1').getAttribute('data-tip')];
      btn('m1').focus(); tap(btn('m1')); await flush(); await reply(posts()[0], 200, JSON.stringify({ok: true, did: 'cancel', text: '글', files: [], swap: ''}));
      o.at = doc.activeElement === TA; return o;""")
    assert r == {"tip": ["보내기 취소", None], "at": True}


def test_failed_bubble_resends_from_its_menu():
    r = _chat("""var o = {}; await open([]); type('글'); var x = send(); await x.respond(400, {error: '아니다'}); tick(700);
      tap(pb()); o.open = pendLn().querySelector('.sa-menu').hidden; tap(pendLn().querySelector('[data-sa=resend]'), 300, 180); o.n = [xhrs.length, xhrs[1].body === x.body, pl()];
      await xhrs[1].respond(200, {ok: true, state: 'sent', mid: 'm2'}); o.sent = pb().getAttribute('data-sa'); tick(700); tap(pb()); o.stop = [body(posts()[0]).mid, 'saw' in body(posts()[0]), pl()];
      return o;""")
    assert r == {"open": False, "n": [2, True, "보내는 중"], "sent": "stop", "stop": ["m2", False, "멈추는 중"]}


def test_swap_survives_reload_and_goes_with_the_message():
    """「다시 쓰기」의 대신할 글은 쓰던 글과 함께 저장소에 남는다 — 새로 읽어도 싣는다. 보낸 뒤 그 표지는 없어지고 말풍선에는 대신 줄이 선다."""
    r = _chat("""var o = {}, row = {mid: 'm1', look: 'more', text: '앞  글'}; await open([row]);
      tap(btn('m1')); tap(menu('m1').querySelector('[data-sa=again]'), 300, 180); await flush(); o.url = last(posts()).url;
      await reply(last(posts()), 200, JSON.stringify({ok: true, did: 'copy', text: '앞 글', files: [], swap: 'm1'}));
      o.saved = saved().s; o.load = last(loads()).url.indexOf('stamp=') < 0;
      await open([row]); o.ta = TA.value; type('고친 글'); var x = send(); o.form = form(x); o.head = pendLn().querySelector('.sa-swap').textContent; o.keep = saved().s;
      await x.respond(200, {ok: true, state: 'hold', mid: 'm2', due_ms: clock.t + 5000}); o.gone = saved();
      type('새 글'); o.next = form(send()); return o;""")
    assert r["url"] == "/issues/7/sessionchat/mine/take" and r["saved"] == "m1" and r["load"] is True
    assert r["ta"] == "앞 글" and r["form"] == ["text=고친 글", "swap=m1"] and r["head"] == "「앞 글」 대신 이 글을 따른다."
    assert r["keep"] == "m1" and r["gone"] is None and r["next"] == ["text=새 글"]


def test_swap_stays_with_files_that_are_not_uploaded_yet():
    """글 없이 새 파일만 든 고친 글도 새로 읽으면 대신할 글을 안다 — 파일은 뒤늦게 되살아난다. 파일까지 빼면 표지도 저장소에서 사라진다."""
    r = _chat("""var o = {}; await open([{mid: 'm1', look: 'more'}]); pick(['a.png']); tap(btn('m1')); tap(menu('m1').querySelector('[data-sa=again]'), 300, 180); await flush();
      await reply(last(posts()), 200, JSON.stringify({ok: true, did: 'copy', text: '', files: [], swap: 'm1'})); await release(); o.kept = saved() && saved().s;
      await open([]); o.back = [chips(), R.scApi.parts().swap]; type('글'); type(''); await release(); o.still = [R.scApi.parts().swap, saved() && saved().s];
      R.scApi.clearSent(R.scApi.parts()); o.gone = [R.scApi.parts().swap, saved()]; return o;""")
    assert r == {"kept": "m1", "back": [["a.png"], "m1"], "still": ["m1", "m1"], "gone": ["", None]}


def test_countdown_never_passes_the_setting():
    """화면 시계가 서버보다 늦으면(바쁜 때 조각을 그리는 시간만큼이다) 5초짜리가 「6초 뒤」로 시작했다 — 설정 값을 안 넘는다."""
    r = _chat("""var o = {}; await open([]); type('글'); var x = send(); await x.respond(200, {ok: true, state: 'hold', mid: 'm1', due_ms: clock.t + 5140}); o.a = pl(); tick(300); o.b = pl();
      env.fragAttr = ' data-sig="{&quot;kind&quot;:&quot;idle&quot;,&quot;hold&quot;:5}"'; await open([]); type('글'); x = send(); await x.respond(200, {ok: true, state: 'hold', mid: 'm1', due_ms: clock.t + 6200}); o.late = pl();
      return o;""")
    assert r == {"a": "5초 뒤 보냄", "b": "5초 뒤 보냄", "late": "5초 뒤 보냄"}


def test_swap_cleared_with_text():
    """글 칸을 비우면 대신할 글도 사라진다. 첨부가 남아 있으면 아직 그 글이다."""
    r = _chat("""var o = {}; await open([{mid: 'm1', look: 'more'}]);
      R.scApi.fill('x', []); async function take(files){ tick(700); tap(btn('m1')); tap(menu('m1').querySelector('[data-sa=again]'), 300, 180); await flush();
        await reply(last(posts()), 200, JSON.stringify({ok: true, did: 'copy', text: '앞 글', files: files, swap: 'm1'})); }
      type(''); await take([]); type(''); o.empty = saved(); type('딴 글'); o.form = R.scApi.parts().swap;
      type(''); await take([{id: 5, name: 'a.png', img: 1}]); type(''); o.file = [R.scApi.parts().swap, saved().s];
      R.scApi.fill('고치기 글', []); o.edit = R.scApi.parts().swap; return o;""")
    assert r == {"empty": None, "form": "", "file": ["m1", "m1"], "edit": ""}


def test_returned_files_join_the_ones_not_uploaded_yet():
    """돌아온 첨부(이미 있는 파일)와 아직 안 올린 파일이 함께 남고 보낼 때 함께 간다. 같은 첨부는 한 번이다."""
    r = _chat("""var o = {}; await open([{mid: 'm1', look: 'undo', due: clock.t + 9000}]); type('쓰던 글'); pick(['b.png']);
      tap(btn('m1')); await flush(); await reply(posts()[0], 200, JSON.stringify({ok: true, did: 'cancel', text: '글', files: [{id: 5, name: 'a.png', img: 1}, {id: 6, name: 'c.txt'}], swap: ''}));
      await release(); o.chips = chips(); o.db = db['7'].length; o.gone = mines(); o.form = form(send()); return o;""")
    assert r == {"chips": ["b.png", "#5", "#6"], "db": 1, "gone": 0, "form": ["text=글\n쓰던 글", "img=b.png", "fids=5,6"]}


def test_fill_waits_for_the_saved_files():
    """새로 읽은 직후 저장된 파일이 아직 안 되살아났으면 기다렸다 채운다 — 먼저 그리면 저장된 파일이 지워진다."""
    r = _chat("""var o = {}; db['7'] = [{name: 'old.png', type: 'image/png', size: 9}]; ss['talk:draft:7'] = JSON.stringify({t: '쓰던 글', at: clock.t});
      await open([{mid: 'm1', look: 'undo', due: clock.t + 9000}], {hold: true}); tap(btn('m1')); await flush();
      await reply(posts()[0], 200, JSON.stringify({ok: true, did: 'cancel', text: '글', files: [{id: 5, name: 'a.png'}], swap: ''}));
      o.early = [TA.value, !!db['7']]; await release(); await release(); o.end = [TA.value, chips(), db['7'].length, doc.activeElement === TA]; return o;""")
    assert r == {"early": ["쓰던 글", True], "end": ["글\n쓰던 글", ["old.png", "#5"], 1, True]}


def test_give_from_the_menu_goes_to_the_temp_talk():
    """결정 33 — 점 셋의 「임시 조수에게 보내기」는 `POST /secretary/<조수>/give`(mid)이고, 준 글이 뜨면 그 대화로 넘어간다(결정 31)."""
    r = _chat("""var o = {gone: []}; window.location = {replace: function(u){ o.gone.push(u); }, pathname: '/secretary', search: '', hash: ''};
      await open([{mid: 'm1', look: 'undo', due: clock.t + 90000, menu: ['give']}], {attr: ' data-role="sec" data-sec="7"'});
      btn('m1').focus(); press('.'); press('Enter'); await flush(); o.post = [last(posts()).url, body(last(posts())).mid];
      await reply(last(posts()), 200, JSON.stringify({ok: true, state: 'temp', mid: 'm1'})); env.fragAttr = ' data-given="m1:44"';
      await show([]); return o;""")
    assert r == {"gone": ["/secretary/44"], "post": ["/secretary/7/give", "m1"]}


def test_up_goes_to_the_slash_list_while_it_is_open():
    """「/」 목록이 열린 동안의 ↑ 는 목록의 것이다 — 글 칸이 비어 있지 않으니 그림으로 가지 않는다. 빈 칸이면 간다."""
    r = _chat("""await open([{mid: 'm1', look: 'stop'}]); TA.focus(); type('/'); press('ArrowUp'); var a = doc.activeElement === TA; type(''); press('ArrowUp');
      return [a, doc.activeElement === btn('m1')];""")
    assert r == [True, True]


def test_focus_stays_through_the_real_merge():
    """1초 갱신의 열쇠 맞추기가 말풍선 노드를 갈아도 그림의 초점과 연 메뉴가 남는다."""
    r = _chat("""var o = {}; await open([{mid: 'm1', look: 'stop'}]); btn('m1').focus(); var old = btn('m1');
      await show([{mid: 'm1', look: 'stop', h: 'h2', line: '답하는 중'}]); o.one = [old !== btn('m1'), doc.activeElement === btn('m1')];
      press('.'); press('ArrowDown'); await show([{mid: 'm1', look: 'more', h: 'h3', line: '답함'}], 'all');
      o.menu = [menu('m1').hidden, doc.activeElement === menu('m1').querySelector('[data-sa=move]'), !!menu('m1').querySelector('[data-tail]')]; return o;""")
    assert r == {"one": [True, True], "menu": [False, True, True]}


# ── 답을 잃었을 때(리뷰 1회차) ──────────────────────────────────────────────────────────────────────────────────────

def test_text_comes_back_when_the_row_went_first():
    """서버가 취소해 말풍선이 먼저 걷힌 뒤에 답을 잃었다 — 바뀐 것이 없어 조각이 더 안 온다. 그 자리에서 다시 묻고, 적어 둔 것은 글을 넣은 뒤 지운다."""
    r = _run("""page([{mid: 'a', look: 'undo', due: clock.t + 5000}]); tap(btn('a')); var o = {owed: env.owed.a.op}; redraw([]); o.wait = env.posts.length;
      await answer(0, 0); o.asked = [env.posts.length, env.posts[1].data.saw, !!env.owed.a]; await answer(1, 200, {did: 'cancel', text: '글', files: [{id: 5, name: 'a'}]});
      o.end = [env.fills.length, q('textarea').value, env.owed, said()]; await answer(0, 200, {did: 'cancel', text: '글'}); tick(60000); o.late = [env.posts.length, env.fills.length]; return o;""")
    assert r == {"owed": "undo", "wait": 1, "asked": [2, "undo", True], "end": [1, "글", {}, "보내기를 취소했다. 글은 글 칸에 있다"], "late": [2, 1]}


def test_second_failure_is_asked_again_with_growing_gaps():
    """다시 물은 것도 못 닿으면 1·3·9초로 벌려 묻고 멈춘다. 적어 둔 것은 남아 조각이 다시 오면 또 묻는다. 거절이면 까닭을 말하고 그만둔다."""
    r = _run("""page([{mid: 'a', look: 'undo', due: clock.t + 5000}]); tap(btn('a')); redraw([]); await answer(0, 0); var o = {n: []}, t = clock.t;
      for (var i = 0; i < 3; i++) { await answer(env.posts.length - 1, i % 2 ? 502 : 0); var n = env.posts.length, s = clock.t; while (env.posts.length === n && clock.t - s < 60000) tick(500); o.n.push(clock.t - s); }
      await answer(env.posts.length - 1, 0); var m = env.posts.length; tick(60000); o.rest = env.posts.length - m; redraw([]); o.frag = env.posts.length - m;
      await answer(m, 404, {error: '그 글이 없다'}); tick(60000); o.end = [env.posts.length - m, env.fills.length, env.owed, said()]; return o;""")
    assert r == {"n": [1000, 3000, 9000], "rest": 0, "frag": 1, "end": [1, 0, {}, "그 글이 없다"]}


def test_answer_that_never_comes_is_chased_after_fifteen_seconds():
    """답이 끝내 안 오면 15초 뒤 다시 묻는다. 그 뒤에 온 앞 답은 버린다 — 글은 한 번만 온다."""
    r = _run("""page([{mid: 'a', look: 'undo', due: clock.t + 5000}]); tap(btn('a')); redraw([]); tick(15100); await flush(); var o = {n: env.posts.length};
      await answer(0, 200, {did: 'cancel', text: '글'}); o.old = env.fills.length; await answer(1, 200, {did: 'cancel', text: '글'}); o.now = env.fills.length; return o;""")
    assert r == {"n": 2, "old": 0, "now": 1}


def test_other_tab_does_not_bring_the_same_text():
    """같은 대화를 연 두 창 — 부르는 중인 창이 있으면 그 창이 끝낼 시간을 준다. 답이 왔을 때 적어 둔 것이 이미 없으면 저쪽이 넣은 것이다."""
    r = _run("""var o = {}; page([], {owed: {a: {op: 'undo', at: clock.t, by: 'other'}}}); o.first = env.posts.length; delete env.owed.a; tick(30000); o.gone = env.posts.length;
      page([], {owed: {b: {op: 'undo', at: clock.t, by: 'other'}}}); tick(19000); o.early = env.posts.length; tick(2000); o.took = [env.posts.length, env.posts[0].data.mid];
      delete env.owed.b; await answer(0, 200, {did: 'cancel', text: '글'}); o.fills = env.fills.length; return o;""")
    assert r == {"first": 0, "gone": 0, "early": 0, "took": [1, "b"], "fills": 0}


def test_chase_says_what_happened_instead_of_a_cancel():
    """물었더니 취소가 아니라 멈춤이나 빼기였다 — 글은 안 오고, 그렇게 됐다고 말한다. 취소가 안 닿았던 것이면(서버는 아무것도 안 했다) 그렇다고."""
    r = _run("""var o = [], did = [{did: 'stop'}, {did: 'drop', late: 'read'}, {did: '', late: 'answered'}, {did: '', state: 'sent', text: ''}];
      for (var i = 0; i < 4; i++) { page([], {owed: {a: {op: 'undo', at: clock.t, by: ''}}}); await answer(0, 200, did[i]); o.push([said(), env.fills.length, Object.keys(env.owed).length]); } return o;""")
    assert r == [["멈추는 중", 0, 0], ["취소는 늦었다 · 이 글은 빼라고 보냈다", 0, 0], ["답함 · 멈춤은 늦었다", 0, 0], ["취소가 안 닿았다 · 다시 누른다", 0, 0]]


def test_lost_rewrite_is_asked_as_a_rewrite():
    """「다시 쓰기」의 답을 잃었으면 같은 조작으로 다시 묻는다 — 취소로 물으면 멈추기만 하고 글은 안 온다."""
    r = _run("""page([], {owed: {a: {op: 'again', at: clock.t, born: clock.t, by: ''}}}); var u = env.posts[0].url; await answer(0, 200, {did: 'copy', text: '앞 글', swap: 'a'});
      return [u, env.fills, env.owed];""")
    assert r == ["/mine/take", [["앞 글", [], "a"]], {}]


def test_row_still_there_is_left_to_the_person():
    """그 글이 아직 있으면 서버에 안 닿은 것이다 — 저절로 다시 부르지 않고, 오래되면 적어 둔 것을 지운다."""
    r = _run("""var row = {mid: 'a', look: 'undo', due: clock.t + 90000}; page([row]); tap(btn('a')); await answer(0, 0); var o = [env.posts.length, lineOf('a'), !!env.owed.a];
      redraw([row]); tick(21000); redraw([row]); return o.concat([env.posts.length, env.owed]);""")
    assert r == [1, "취소가 안 닿았다 · 다시 누른다", True, 1, {}]


def test_reload_during_the_cancel_brings_the_text():
    """취소의 답을 기다리다 새로 읽었다 — 떠나는 창이 놓은 것을 새 창이 곧바로 잇는다. 쓰던 글 앞에 한 번 들어가고 저장소에 남는다."""
    r = _chat("""var o = {}, leave = []; window.addEventListener = function(t, f){ if (t === 'pagehide') leave.push(f); }; await open([{mid: 'm1', look: 'undo', due: clock.t + 5000}]);
      type('쓰던 글'); tap(btn('m1')); await flush(); o.owed = Object.keys(JSON.parse(ss['talk:owed:7'])); leave.forEach(function(f){ f(); });
      await open([]); o.asked = posts().length; await reply(posts()[0], 200, JSON.stringify({ok: true, did: 'cancel', text: '글', files: [{id: 5, name: 'a.png', img: 1}], swap: ''}));
      o.back = [TA.value, chips(), saved().t, 'talk:owed:7' in ss]; await open([]); o.again = [posts().length, TA.value]; return o;""")
    assert r == {"owed": ["m1"], "asked": 1, "back": ["글\n쓰던 글", ["#5"], "글\n쓰던 글", False], "again": [0, "글\n쓰던 글"]}


def test_record_goes_only_after_the_draft_is_saved():
    """저장된 파일이 되살아나기 전에 온 답은 기다렸다 넣는다 — 그 사이에는 적어 둔 것을 안 지운다."""
    r = _chat("""var o = {}; await open([{mid: 'm1', look: 'undo', due: clock.t + 9000}], {hold: true}); tap(btn('m1')); await flush();
      await reply(posts()[0], 200, JSON.stringify({ok: true, did: 'cancel', text: '글', files: [], swap: ''})); o.early = [saved(), 'talk:owed:7' in ss];
      await release(); await release(); o.end = [saved().t, 'talk:owed:7' in ss]; return o;""")
    assert r == {"early": [None, True], "end": ["글", False]}


def test_swap_goes_when_the_last_new_file_is_removed():
    """다시 쓰기 → 사진 고르기 → 글 지우기 → 사진 빼기 → 새 글 — 남의 글을 대신한다고 나가지 않는다."""
    r = _chat("""var o = {}; await open([{mid: 'm1', look: 'more'}]); tap(btn('m1')); tap(menu('m1').querySelector('[data-sa=again]'), 300, 180); await flush();
      await reply(last(posts()), 200, JSON.stringify({ok: true, did: 'copy', text: '앞 글', files: [], swap: 'm1'})); pick(['a.png']); type(''); o.file = R.scApi.parts().swap;
      q('.sc-prev .x').onclick(); type('딴 글'); o.form = form(send()); return o;""")
    assert r == {"file": "m1", "form": ["text=딴 글"]}


def test_swap_with_only_new_files_survives_hiding_the_tab():
    """파일만 든 고친 글 — 탭을 숨겼다 보여도 대신할 글을 안다. 다른 창이 지운 글의 표지는 안 남는다."""
    r = _chat("""var o = {}; await open([{mid: 'm1', look: 'more'}]); tap(btn('m1')); tap(menu('m1').querySelector('[data-sa=again]'), 300, 180); await flush();
      await reply(last(posts()), 200, JSON.stringify({ok: true, did: 'copy', text: '앞 글', files: [], swap: 'm1'})); pick(['a.png']); type('');
      function back(){ doc.visibilityState = 'visible'; fire(doc.body, 'visibilitychange'); } back(); o.kept = [R.scApi.parts().swap, chips()]; q('.sc-prev .x').onclick(); back(); o.gone = R.scApi.parts().swap;
      R.scApi.fill('x', []); type(''); return o;""")
    assert r == {"kept": ["m1", ["a.png"]], "gone": ""}


def test_lost_send_asks_with_the_same_key_then_cancels():
    """다 보낸 뒤 취소를 눌렀는데 보내기의 답을 잃었다 — 같은 열쇠로 물어 그 글을 알아낸 뒤 서버에 취소를 보낸다. 물음에는 글도 파일도 없다. 그 사이
    글은 글 칸에 없다."""
    r = _chat("""var o = {}; function key(x){ return x.body.parts.filter(function(p){ return p[0] === 'once' || p[0] === 'again'; }).map(function(p){ return p[1]; }); }
      await open([]); type('글'); pick(['a.png']); var x = send(); o.key = key(x); x.progress(1000, 1000); x.out(); tap(pb()); await x.fail(); o.wait = [TA.value, pl(), pb().getAttribute('aria-busy'), xhrs.length];
      tick(1100); var y = last(xhrs); o.again = [xhrs.length, y.body.parts.map(function(p){ return p[0]; }), key(y)[0] === o.key[0], key(y)[1], key(x).length];
      await y.respond(200, {ok: true, again: true, state: 'hold', mid: 'm1', due_ms: clock.t + 3000}); o.undo = [last(posts()).url, body(last(posts())).mid, TA.value];
      await show([{mid: 'm1', look: 'undo', due: clock.t + 3000}]); o.row = [mines(), TA.value];
      await reply(posts()[0], 200, JSON.stringify({ok: true, did: 'cancel', text: '글', files: [], swap: ''})); o.end = [TA.value, mines()]; o.key = o.key.length; return o;""")
    assert r == {"key": 1, "wait": ["", "올리는 중 100%", "true", 1], "again": [2, ["token", "sid", "once", "again"], True, "1", 1], "undo": ["/issues/7/sessionchat/mine/undo", "m1", ""],
                 "row": [1, ""], "end": ["글", 0]}


def test_send_that_stays_unknown_keeps_its_bubble():
    """두 번 다 답을 못 받았다 — 글을 저절로 글 칸에 넣지 않는다. 말풍선이 「들어갔는지 모름」으로 남고 메뉴에서 사람이 고른다. 올리다 끊긴 것은 안 간 것이다."""
    r = _chat("""var o = {}; await open([]); type('글'); var x = send(); x.out(); tap(pb()); await x.fail(); tick(1100); await last(xhrs).fail(); tick(5000);
      o.lost = [TA.value, pl(), pb().getAttribute('data-sa'), pb().getAttribute('aria-busy'), pendLn().querySelector('.sa-foot').textContent, xhrs.length, said()];
      tap(pb()); tap(pendLn().querySelector('[data-sa=resend]'), 300, 180); await last(xhrs).respond(200, {ok: true, again: true, state: 'sent', mid: 'm1'}); o.sent = [pl(), pb().getAttribute('data-sa'), TA.value];
      await open([]); type('둘'); x = send(); await x.fail(); tick(5000); o.not = [pl(), pendLn().querySelector('.sa-foot').textContent, xhrs.length]; return o;""")
    assert r["lost"] == ["", "들어갔는지 모름 · 관제소에 닿지 못했다", "more", None, "세션이 받았을 수도 있다", 2, "들어갔는지 모름 · 관제소에 닿지 못했다"]
    assert r["sent"] == ["보내는 중", "stop", ""]
    assert r["not"] == ["전달 안 됨 · 관제소에 닿지 못했다", "세션은 아직 이 글을 모른다", 1]


def test_lost_send_without_a_cancel_finds_its_row():
    """취소를 안 눌렀어도 같다 — 중계가 낸 504 뒤에 되물어 그 글의 지금 상태로 이어 간다. 관제소가 까닭을 적은 500 은 되묻지 않는다."""
    r = _chat("""var o = {}; await open([]); type('글'); var x = send(); x.out(); await x.respond(504, {}); o.wait = pl(); tick(1100);
      await last(xhrs).respond(200, {ok: true, again: true, state: 'sent', mid: 'm1'}); await show([{mid: 'm1', look: 'stop', line: '받음'}]); o.one = [mines(), lineOf('m1'), TA.value];
      type('둘'); x = send(); x.out(); await x.respond(500, {error: '저장소 오류'}); tick(5000); o.told = [pl(), xhrs.length]; return o;""")
    assert r == {"wait": "보내는 중", "one": [1, "받음", ""], "told": ["전달 안 됨 · 저장소 오류", 3]}


def test_lost_send_cancelled_elsewhere_comes_back_once():
    """되물었더니 다른 창에서 이미 취소한 글이다 — 글을 돌려준다. 그 창이 넣은 글을 이미 따라왔으면 또 넣지 않고, 다른 대화로 옮긴 글이면 안 돌려준다."""
    r = _chat("""var o = {}; async function run(j, there){ await open([]); type(''); type('글'); var x = send(); x.out(); await x.fail(); if (there) type(there); tick(1100);
        await last(xhrs).respond(200, Object.assign({ok: true, again: true, state: 'withdrawn', mid: 'm1'}, j)); return [TA.value, mines(), posts().length]; }
      o.back = await run({}); o.more = await run({}, '쓰던 글'); o.here = await run({}, '글\\n더 쓴 글'); o.moved = await run({moved: true}); o.saved = saved(); return o;""")
    assert r == {"back": ["글", 0, 0], "more": ["글\n쓰던 글", 0, 0], "here": ["글\n더 쓴 글", 0, 0], "moved": ["", 0, 0], "saved": None}


def test_cancel_during_a_resend_that_already_went():
    """다시 보내는 동안 취소를 눌렀는데 그 글은 이미 다시 갔다 — 간 글에 취소를 묻는다."""
    r = _chat("""var o = {}; await open([]); type('글'); var x = send(); await x.respond(502, {error: '소켓 실패', mid: 'm1', state: 'failed'}); tick(700);
      tap(pb()); tap(pendLn().querySelector('[data-sa=resend]'), 300, 180); await flush(); tick(700); tap(pb()); await flush(); o.busy = pb().getAttribute('aria-busy');
      await reply(last(posts()), 200, JSON.stringify({late: 'resent', mid: 'm2'})); o.ask = [last(posts()).url, body(last(posts())).mid, mines()]; return o;""")
    assert r == {"busy": "true", "ask": ["/issues/7/sessionchat/mine/undo", "m2", 0]}


def test_late_stop_stays_through_the_refresh():
    """「답함 9초 · 멈춤은 늦었다」는 서버의 줄이 와도 남는다 — 서버는 늦은 멈춤을 안 적는다. 다른 글의 줄에는 안 붙는다."""
    r = _run("""page([{mid: 'a', look: 'stop'}, {mid: 'b', look: 'more', line: '답함 3초'}]); tap(btn('a')); await answer(0, 200, {did: '', late: 'answered'}); var o = [lineOf('a')];
      redraw([{mid: 'a', look: 'more', line: '답함 9초', h: 'h2'}, {mid: 'b', look: 'more', line: '답함 3초'}]); o.push(lineOf('a'), lineOf('b'), said());
      redraw([{mid: 'a', look: 'more', line: '답함 9초', h: 'h2'}]); redraw([{mid: 'a', look: 'more', line: '답함 9초', h: 'h3'}]); o.push(lineOf('a')); return o;""")
    assert r == ["답함 · 멈춤은 늦었다", "답함 9초 · 멈춤은 늦었다", "답함 3초", "답함 9초 · 멈춤은 늦었다", "답함 9초 · 멈춤은 늦었다"]


def test_arrow_to_another_message_is_a_first_press():
    """Enter 로 하나를 누르고 ↑ 로 옮겨 곧바로 누른 Enter 는 그 글의 첫 누름이다. 안 옮겼으면 600ms 동안 안 눌린다."""
    r = _run("""page([{mid: 'a', look: 'stop'}, {mid: 'b', look: 'stop'}]); btn('b').focus(); press('Enter'); up('Enter'); press('Enter'); up('Enter'); var n = env.posts.length;
      press('ArrowUp'); press('Enter'); return [n, env.posts.map(function(p){ return p.data.mid; })];""")
    assert r == [1, ["b", "a"]]


def test_failure_under_the_finger_does_not_open_the_menu():
    """취소를 누르려는 순간 못 갔다로 바뀌어 점 셋이 됐다 — 그 누름은 메뉴를 열지 않는다. 600ms 뒤에는 연다."""
    r = _chat("""var o = []; await open([]); type('글'); var x = send(); await x.respond(400, {error: '아니다'}); tap(pb()); o.push(pendLn().querySelector('.sa-menu').hidden);
      tick(700); tap(pb()); o.push(pendLn().querySelector('.sa-menu').hidden); return o;""")
    assert r == [True, False]


def test_held_bubble_without_a_server_row_moves_on():
    """넘길 때가 지났는데 서버 줄이 안 서면 「1초 뒤 보냄」으로 서 있지 않는다 — 넘어간 것으로 보고 멈춤이 된다. 멈춘 뒤의 점 셋은 메뉴를 연다."""
    r = _chat("""var o = {}; window.setInterval = fakeSetInterval; await open([]); type('글'); var x = send(); await x.respond(200, {ok: true, state: 'hold', mid: 'm1', due_ms: clock.t + 5000}); tick(4500); o.held = [pl(), pb().getAttribute('data-sa')];
      tick(3000); o.gone = [pl(), pb().getAttribute('data-sa')]; tap(pb()); await flush(); await reply(last(posts()), 200, JSON.stringify({ok: true, did: 'stop'})); tick(1500); o.stop = [pl(), pb().getAttribute('data-sa')];
      tap(pb()); o.menu = pendLn().querySelector('.sa-menu').hidden; tap(pendLn().querySelector('[data-sa=again]'), 300, 180); await flush(); o.take = [last(posts()).url, body(last(posts())).mid]; return o;""")
    assert r == {"held": ["1초 뒤 보냄", "undo"], "gone": ["보내는 중", "stop"], "stop": ["멈추는 중", "more"], "menu": False, "take": ["/issues/7/sessionchat/mine/take", "m1"]}


def test_press_is_not_lost_when_the_row_changes_under_it():
    """누르고 있는 동안 든 글이 넘어갔다 — 떼고 click 이 온 뒤에 그린다. 눌린 노드가 갈리면 브라우저가 click 을 안 낸다(이슈 #20635 와 같다)."""
    r = _chat("""var o = {}; await open([{mid: 'm1', look: 'undo', due: clock.t + 300}]); var b = btn('m1'); fire(b, 'pointerdown', {clientX: 300, clientY: 100, detail: 1});
      await show([{mid: 'm1', look: 'stop', h: 'h2', line: '받음'}]); o.down = [btn('m1') === b, R.contains(b)]; fire(b, 'pointerup'); await flush(); o.up = btn('m1') === b;
      fire(b, 'click', {clientX: 300, clientY: 100, detail: 1}); o.ask = [posts().length, body(posts()[0]).saw]; await flush(); o.after = btn('m1') === b;
      await open([{mid: 'm1', look: 'undo', due: clock.t + 300}]); b = btn('m1'); fire(b, 'pointerdown', {detail: 1}); await show([{mid: 'm1', look: 'stop', h: 'h2'}]); fire(b, 'pointercancel'); await flush(); o.cancel = btn('m1') === b;
      return o;""")
    assert r == {"down": [True, True], "up": True, "ask": [1, "undo"], "after": False, "cancel": False}


def test_answer_of_the_send_waits_for_the_press():
    """올리는 중 말풍선도 같다 — 누르고 있는 동안 온 답은 뗀 뒤에 그린다. 그 누름은 취소로 간다."""
    r = _chat("""var o = {}; await open([]); type('글'); var x = send(); x.out(); var b = pb(); fire(b, 'pointerdown', {detail: 1}); await x.respond(200, {ok: true, state: 'sent', mid: 'm1'});
      o.down = pb() === b; fire(b, 'pointerup'); fire(b, 'click', {clientX: 300, clientY: 100, detail: 1}); await flush(); o.ask = [posts().length, body(posts()[0]).mid]; return o;""")
    assert r == {"down": True, "ask": [1, "m1"]}


# ── 묻기는 묻기만 한다(리뷰 2회차) ─────────────────────────────────────────────────────────────────────────────────────

def test_chase_asks_and_never_presses():
    """몇 시간 전에 못 닿은 취소 — 그 글이 화면 밖일 뿐 턴은 돌고 있을 수 있다. 저절로 가는 것은 모두 물음(`ask`)이고, 사람이 누른 것은 물음이 아니다."""
    r = _run("""var o = {}, ago = clock.t - 5 * 3600000; page([], {owed: {a: {op: 'undo', at: ago, born: ago, by: ''}}}); o.old = env.posts.map(function(p){ return [p.url, p.data.mid, p.data.ask]; });
      await answer(0, 200, {did: '', state: 'sent', text: ''}); o.end = [env.posts.length, env.fills.length, env.owed];
      page([{mid: 'b', look: 'undo', due: clock.t + 5000}]); tap(btn('b')); redraw([]); await answer(0, 0); o.press = env.posts.map(function(p){ return p.data.ask || 0; }); return o;""")
    assert r == {"old": [["/mine/undo", "a", 1]], "end": [1, 0, {}], "press": [0, 1]}


def test_old_rewrite_record_is_dropped():
    """사흘 전의 「다시 쓰기」가 옛 글을 지금 쓰는 글 앞에 넣지 않는다. 10분 안의 것과 취소는 그대로 잇는다. 묻는 동안 나이는 안 젊어진다."""
    r = _run("""var o = {}; function rec(op, min){ return {op: op, at: clock.t - min * 60000, born: clock.t - min * 60000, by: ''}; }
      page([], {owed: {a: rec('again', 3 * 24 * 60), b: rec('again', 9), c: rec('undo', 3 * 24 * 60)}}); o.asked = env.posts.map(function(p){ return p.data.mid; }); o.left = Object.keys(env.owed);
      page([], {owed: {d: rec('again', 9.9)}}); await answer(0, 0); tick(1100); await answer(1, 0); tick(20000); redraw([]); o.aged = [env.posts.length, env.owed]; return o;""")
    assert r["asked"] == ["b", "c"] and r["left"] == ["b", "c"]
    assert r["aged"][1] == {} and r["aged"][0] <= 3


def test_rewrite_that_did_not_reach_brings_nothing():
    r = _run("""page([], {text: '쓰던 글', owed: {a: {op: 'again', at: clock.t, born: clock.t, by: ''}}}); await answer(0, 200, {did: '', state: 'sent', text: ''});
      return [env.fills.length, q('textarea').value, env.owed, said(), doc.activeElement === q('textarea')];""")
    assert r == [0, "쓰던 글", {}, "다시 쓰기가 안 닿았다 · 다시 누른다", False]


def test_leaving_the_page_keeps_the_age_of_a_rewrite():
    """떠나는 창이 놓은 기록도 누른 때를 그대로 든다."""
    r = _chat("""var leave = []; window.addEventListener = function(t, f){ if (t === 'pagehide') leave.push(f); }; await open([{mid: 'm1', look: 'more'}]); var t0 = clock.t;
      tap(btn('m1')); tap(menu('m1').querySelector('[data-sa=again]'), 300, 180); await flush(); leave.forEach(function(f){ f(); }); var a = JSON.parse(ss['talk:owed:7']).m1;
      clock.t += 11 * 60000; await open([]); return [a.op, a.by, a.born === t0, posts().length, 'talk:owed:7' in ss];""")
    assert r == ["again", "", True, 0, False]


def test_unknown_key_keeps_the_bubble_and_the_button_sends():
    """물었더니 관제소에 그 글의 기록이 없다 — 넣은 뒤 기록하기 전에 죽었을 수 있다. 저절로 다시 보내지도, 글 칸에 돌려주지도 않는다. 사람이 누른
    「다시 보내기」는 물음 표지 없는 처음 폼이다."""
    r = _chat("""var o = {}; await open([]); type('글'); var x = send(); x.out(); tap(pb()); await x.fail(); tick(1100); await last(xhrs).respond(409, {error: '기록이 없다', unknown: true}); tick(60000);
      o.lost = [TA.value, pl(), pb().getAttribute('data-sa'), pendLn().querySelector('.sa-foot').textContent, xhrs.length, posts().length];
      tap(pb()); tap(pendLn().querySelector('[data-sa=resend]'), 300, 180); var y = last(xhrs); o.press = [y.body === x.body, y.body.parts.filter(function(p){ return p[0] === 'again'; }).length];
      await y.respond(200, {ok: true, state: 'sent', mid: 'm1'}); o.sent = [pl(), pb().getAttribute('data-sa'), TA.value]; return o;""")
    assert r["lost"] == ["", "들어갔는지 모름 · 관제소에 닿지 못했다", "more", "세션이 받았을 수도 있다", 2, 0]
    assert r["press"] == [True, 0] and r["sent"] == ["보내는 중", "stop", ""]


def test_question_that_is_refused_is_not_an_answer_about_the_message():
    """물음이 500 이나 403 으로 거절됐다 — 그 까닭은 물음의 것이지 글의 것이 아니다. 「전달 안 됨」이라 하거나 글을 돌려주면 두 번 간다."""
    r = _chat("""var o = []; for (var i = 0; i < 2; i++) { await open([]); type(''); type('글'); var x = send(); x.out(); tap(pb()); await x.respond(504, {}); tick(1100);
        await last(xhrs).respond(i ? 403 : 500, {error: '아니다'}); o.push([TA.value, pl(), xhrs.length]); } return o;""")
    assert r == [["", "들어갔는지 모름 · HTTP 504", 2]] * 2


def test_refusal_with_a_reason_gives_the_text_back():
    """다 보낸 뒤 취소를 눌렀는데 관제소가 까닭을 적어 거절했다(502, 행 없음) — 안 받은 것이니 묻지 않고 글을 돌려준다. 까닭이 「모른다」면 묻는다."""
    r = _chat("""var o = {}; await open([]); type('글'); var x = send(); x.out(); tap(pb()); await x.respond(502, {error: '세션 목록을 못 읽었다'}); tick(5000); o.back = [TA.value, mines(), xhrs.length, said()];
      type(''); type('둘'); x = send(); x.out(); tap(pb()); await x.respond(502, {error: '답이 없다', unsure: true}); o.wait = [TA.value, pl()]; tick(1100); o.ask = xhrs.length;
      await last(xhrs).respond(409, {error: '기록이 없다', unknown: true}); o.unsure = [TA.value, pl()]; return o;""")
    assert r["back"] == ["글", 0, 1, "보내기를 취소했다. 글은 글 칸에 있다"]
    assert r["wait"] == ["", "보내는 중"] and r["ask"] == 3 and r["unsure"] == ["", "들어갔는지 모름 · 답이 없다"]


_RESEND = """var o = {}; await open([]); type('글'); var x = send(); await x.respond(502, {error: '소켓 실패', mid: 'm1', state: 'failed'}); tick(700);
      tap(pb()); tap(pendLn().querySelector('[data-sa=resend]'), 300, 180); await flush(); function again(){ return posts().map(function(p){ return body(p).again || ''; }); }
      """


def test_lost_resend_is_asked_not_sent():
    """다시 보내기의 답을 잃었다 — 1초 뒤에는 묻기만 한다. 답이 없거나 앞단이 낸 504 나 같다. 기록이 없으면 「들어갔는지 모름」이고, 사람이 누르면 보낸다."""
    r = _chat(_RESEND + """await reply(last(posts()), 504, 'x'); o.wait = [pl(), xhrs.length]; tick(1100); await flush(); o.asked = [again(), body(last(posts())).mid];
      await reply(last(posts()), 409, JSON.stringify({error: '기록이 없다', unknown: true})); tick(5000); await flush(); o.lost = [pl(), TA.value, again().length, xhrs.length];
      tap(pb()); tap(pendLn().querySelector('[data-sa=resend]'), 300, 180); await flush(); o.press = again(); await reply(last(posts()), 200, JSON.stringify({ok: true, state: 'sent', mid: 'm2'})); o.sent = [pl(), pb().getAttribute('data-sa')];
      return o;""")
    assert r["wait"] == ["보내는 중", 1] and r["asked"] == [["", "1"], "m1"]
    assert r["lost"] == ["들어갔는지 모름 · HTTP 504", "", 2, 1]
    assert r["press"] == ["", "1", ""] and r["sent"] == ["보내는 중", "stop"]


def test_lost_resend_that_went_or_failed_says_so():
    r = _chat(_RESEND + """await reply(last(posts()), 504, ''); tick(1100); await flush(); await reply(last(posts()), 200, JSON.stringify({late: 'resent', mid: 'm2'})); o.went = [mines(), TA.value, again()];
      """ + _RESEND.replace("var o = {}; ", "type(''); ").replace("var x", "x") + """await reply(last(posts()), 504, ''); tick(1100); await flush();
      await reply(last(posts()), 200, JSON.stringify({ok: true, again: true, state: 'failed', mid: 'm3', error: '또 실패'})); o.bad = [pl(), pendLn().getAttribute('data-mid'), TA.value]; return o;""")
    assert r == {"went": [0, "", ["", "1"]], "bad": ["전달 안 됨 · 또 실패", "m3", ""]}


def test_failed_menu_action_keeps_the_pictures_large():
    """답한 글의 메뉴 조작이 실패해도 그 줄은 `ok` 를 지닌다 — 첨부 그림의 크기(`web/talk.css` `.sa-line:not(.ok)`)가 거기 달렸다."""
    r = _run("""page([{mid: 'a', look: 'more', line: '답함 9초', cls: 'ok'}, {mid: 'b', look: 'more', line: '읽음'}]); var o = [];
      function cls(m){ return mine(m).querySelector('.sa-line').className; }
      tap(btn('a')); tap(menu('a').querySelector('[data-sa=again]'), 300, 180); await answer(0, 500, {error: '저장소 오류'}); o.push(cls('a'), lineOf('a')); tick(10100); o.push(cls('a'), lineOf('a'));
      tick(700); tap(btn('b'), 600, 400); tap(menu('b').querySelector('[data-sa=again]'), 600, 480); await answer(1, 500, {error: '아니다'}); o.push(cls('b')); return o;""")
    assert r == ["sa-line ok bad", "저장소 오류", "sa-line ok", "답함 9초", "sa-line bad"]


def test_failure_with_a_row_under_the_finger_does_not_open_the_menu():
    """실패 답에 행 번호가 실려 와 그 글을 부르는 이름이 바뀌어도 막 바뀐 그림을 안다. 600ms 뒤에는 연다."""
    r = _chat("""var o = []; await open([]); type('글'); var x = send(); await x.respond(502, {error: '소켓 실패', mid: 'm1', state: 'failed'}); tap(pb()); o.push(pendLn().querySelector('.sa-menu').hidden);
      tick(700); tap(pb()); o.push(pendLn().querySelector('.sa-menu').hidden); return o;""")
    assert r == [True, False]

# 로그인 화면으로 돌려보낸 답도 200 이다(이슈 #20683) — 서버는 그 글을 안 받았다
_LOGIN = """window.wdKeep = {get: function(){ return null; }, set: function(){ return true; }, del: function(){}, own: function(){},
        pure: {away: function(u){ return /\\/login/.test(u); }}};
      var LOGIN = 'https://wd.test/login?next=x';
      function out(c){ c.res({ok: true, status: 200, redirected: true, url: LOGIN, text: function(){ return Promise.resolve('<h1>로그인</h1>'); }}); return flush(); }
"""


def test_login_page_is_not_an_answer_to_a_send():
    """보냈는데 로그인 화면이 왔다 — 안 간 글이다. 취소를 눌렀으면 글 칸으로 오고, 아니면 까닭이 선다. 쓰던 글 저장소에도 남아 있다."""
    r = _chat(_LOGIN + """var o = {}; async function back(x){ x.responseURL = LOGIN; await x.respond(200, {}); }
      await open([]); type('글'); var x = send(); x.out(); await back(x); o.why = [pl(), pendLn().querySelector('.sa-foot').textContent, saved().t];
      await open([]); o.kept = TA.value; x = send(); x.out(); tap(pb()); await back(x); tick(5000); o.back = [TA.value, mines(), xhrs.length, saved().t]; return o;""")
    assert r["why"] == ["전달 안 됨 · 로그인이 풀렸다. 화면을 다시 연다", "세션은 아직 이 글을 모른다", "글"]
    assert r["kept"] == "글" and r["back"] == ["글", 0, 1, "글"]


def test_login_page_is_not_an_answer_to_a_cancel():
    """취소에 로그인 화면이 왔다 — 취소된 것이 아니다. 적어 둔 것이 남아, 다시 들어와 새로 읽으면 그 글이 한 번 온다."""
    r = _chat(_LOGIN + """var o = {}, leave = []; window.addEventListener = function(t, f){ if (t === 'pagehide') leave.push(f); };
      await open([{mid: 'm1', look: 'undo', due: clock.t + 5000}]); tap(btn('m1')); await flush(); await out(posts()[0]);
      o.lost = [TA.value, 'talk:owed:7' in ss]; leave.forEach(function(f){ f(); }); await open([]); await reply(last(posts()), 200, JSON.stringify({ok: true, did: 'cancel', text: '글', files: [], swap: ''}));
      o.back = [TA.value, 'talk:owed:7' in ss]; return o;""")
    assert r == {"lost": ["", True], "back": ["글", False]}


def test_login_page_does_not_empty_the_composer_when_files_are_put_off():
    """파일이 든 글의 임시저장에 로그인 화면이 왔다 — 글과 파일, 대신할 글이 그대로고 까닭이 선다."""
    r = _chat(_LOGIN + """await open([]); R.scApi.fill('글', []); pick(['a.png']); var p = R.scApi.keepCompose(); await flush(); await out(last(posts())); await p;
      return [TA.value, chips(), q('.sc-err').textContent.indexOf('로그인이 풀렸다') > 0];""")
    assert r == ["글", ["a.png"], True]


# ---- 답이 오기 전에 새로 읽었다(이슈 #20714)

_ASKED = """function part(x, k){ var p = x.body.parts.filter(function(y){ return y[0] === k; })[0]; return p ? p[1] : null; }
  async function lost(t){ await open([]); type(t); var x = send(); x.out(); return part(x, 'once'); }
  /* 물음은 multipart 다 — 보내기 주소는 다른 꼴을 400 으로 거절한다 */
  function asked(){ return posts().map(function(c){ var x = {body: c.o.body}; return [c.url, part(x, 'once'), part(x, 'again'), part(x, 'text'), c.o.headers['Content-Type'] || '']; }); }
  """


def test_reload_before_the_answer_asks_and_empties_the_composer():
    """보낸 글의 열쇠는 답이 올 때까지 쓰던 글과 함께 남는다 — 새로 읽으면 그 열쇠로 묻고, 서버가 받은 글이면 글 칸과 저장소를 비운다. 두 번째
    새로 읽기는 묻지 않는다. 못 간 글로 섰거나(`failed`) 다른 대화로 옮겼어도 그 글은 기록에 있다."""
    r = _chat(_ASKED + """var o = {}, k = await lost('글'); o.kept = [saved().t, saved().o === k];
      await open([]); o.before = TA.value; o.ask = asked(); o.same = o.ask[0][1] === k; o.ask[0][1] = '';
      await reply(posts()[0], 200, JSON.stringify({ok: true, again: true, state: 'sent', mid: 'm1'})); o.after = [TA.value, saved()];
      await open([]); o.next = [TA.value, posts().length];
      for (var j of [{state: 'failed', error: '소켓 실패'}, {state: 'withdrawn', moved: true}]) { await lost('둘'); await open([]);
        await reply(posts()[0], 200, JSON.stringify(Object.assign({ok: true, again: true, mid: 'm2'}, j))); o[j.state] = [TA.value, saved()]; }
      return o;""")
    assert r == {"kept": ["글", True], "before": "글", "ask": [["/issues/7/sessionchat", "", "1", None, ""]], "same": True, "after": ["", None],
                 "next": ["", 0], "failed": ["", None], "withdrawn": ["", None]}


def test_reload_keeps_a_text_the_server_does_not_know_and_sends_it_with_the_same_key():
    """서버가 모르는 글과 물음이 안 닿은 글은 글 칸에 남는다. 그대로 누르면 앞 열쇠로 가서, 그새 받아진 글이어도 두 번 안 간다. 답을 기다리는 동안
    눌러도 같다. 고친 글, 파일을 붙인 글, 지우고 다시 쓴 글은 새 글이라 새 열쇠다."""
    r = _chat(_ASKED + """var o = {}, k;
      async function again(answer, act){ k = await lost('글'); await open([]); if (answer) await reply(posts()[0], answer[0], JSON.stringify(answer[1]));
        var ta = TA.value; if (act) act(); var x = send(); return [ta, part(x, 'text'), part(x, 'once') === k]; }
      o.unknown = await again([409, {error: '모른다', unknown: true}]); o.off = await again([0, {}]); o.early = await again(null);
      await reply(posts()[0], 200, JSON.stringify({ok: true, again: true, state: 'sent', mid: 'm1'})); o.one = [TA.value, xhrs.length, mines()];
      o.edit = await again([409, {}], function(){ type('글 더'); }); o.file = await again([409, {}], function(){ pick(['a.png']); });
      o.anew = await again([409, {}], function(){ type(''); type('글'); }); o.keys = saved().o === k;
      return o;""")
    assert r == {"unknown": ["글", "글", True], "off": ["글", "글", True], "early": ["글", "글", True], "one": ["", 1, 1],
                 "edit": ["글", "글 더", False], "file": ["글", "글", False], "anew": ["글", "글", False], "keys": False}


def test_reload_after_a_cancel_elsewhere_keeps_the_text_as_new():
    """다른 창이 취소한 글이다 — 글은 남고 열쇠는 버린다. 앞 열쇠로 보내면 서버는 「취소했다」고만 답하고 안 보낸다."""
    r = _chat(_ASKED + """var k = await lost('글'); await open([]); await reply(posts()[0], 200, JSON.stringify({ok: true, again: true, state: 'withdrawn', mid: 'm1'}));
      var o = [TA.value, 'o' in saved()]; o.push(part(send(), 'once') === k); return o;""")
    assert r == ["글", False, False]


def test_answer_after_reload_leaves_what_was_written_meanwhile():
    """묻는 사이 글을 고쳤거나 파일을 붙였으면 그 몫은 둔다. 받아진 글 그대로에 파일만 붙였으면 글만 비운다."""
    r = _chat(_ASKED + """var o = {}, yes = JSON.stringify({ok: true, again: true, state: 'sent', mid: 'm1'});
      await lost('글'); await open([]); type('글 더'); await reply(posts()[0], 200, yes); o.edit = [TA.value, saved().t, 'o' in saved()];
      await lost('글'); await open([]); pick(['a.png']); await reply(posts()[0], 200, yes); o.file = [TA.value, chips()]; return o;""")
    assert r == {"edit": ["글 더", "글 더", False], "file": ["", ["a.png"]]}


def test_other_window_sends_a_followed_text_with_its_key():
    """다른 창이 보내고 답을 기다리는 글을 이 창이 따라왔다 — 여기서 그대로 눌러도 같은 열쇠다. 그 창이 받아지면 여기서도 비운다."""
    r = _chat(_ASKED + """var ls = {}; window.addEventListener = function(t, f){ if (t === 'storage') ls.f = f; }; await open([]);
      ss['talk:draft:7'] = JSON.stringify({t: '글', at: clock.t, o: 'ab12ab12ab12ab12ab12'}); ls.f({key: 'talk:draft:7'}); var o = [TA.value, posts().length];
      delete ss['talk:draft:7']; ls.f({key: 'talk:draft:7'}); o.push(TA.value);
      ss['talk:draft:7'] = JSON.stringify({t: '글', at: clock.t, o: 'ab12ab12ab12ab12ab12'}); ls.f({key: 'talk:draft:7'}); o.push(part(send(), 'once')); return o;""")
    assert r == ["글", 0, "", "ab12ab12ab12ab12ab12"]


def test_card_draft_and_the_text_brought_back_do_not_touch_each_other():
    """질문 카드의 남긴 답(`card:<tid>`, wdKeep)과 되가져온 글(`talk:draft:`)은 저장소가 다르다 — 취소한 글이 와도 카드의 초안을 안 지우고, 받아진
    뒤 쓰던 글이 되살아나지 않는다."""
    r = _chat(_LOGIN + """var o = {}, dels = []; window.wdKeep.del = function(k){ dels.push(k); };
      await open([{mid: 'm1', look: 'undo', due: clock.t + 5000}]); type('쓰던 글'); tap(btn('m1')); await flush();
      await reply(posts()[0], 200, JSON.stringify({ok: true, did: 'cancel', text: '글', files: [], swap: ''})); o.back = [TA.value, dels];
      var x = send(); await x.respond(200, {ok: true, state: 'sent', mid: 'm2'}); o.sent = [TA.value, saved()]; await open([]); o.again = TA.value; return o;""")
    assert r == {"back": ["글\n쓰던 글", []], "sent": ["", None], "again": ""}


# ── 어느 대화로 옮길까(Task 9) ─────────────────────────────────────────────────────────────────────────────────────
_PK = r"""
var DESTS = {rows: [{iid: 3, name: '조수 · 관제소', word: '쉬는 중', kind: 'sec'}, {iid: 9, name: '#9 일', word: '작업 중', kind: 'talk'}], found: true};
function dlg(){ return q('.sa-pk'); }
function names(){ return R.querySelectorAll('.sa-pk .sa-nm').map(function(x){ return x.textContent; }); }
function cur(){ var c = R.querySelectorAll('.sa-pk [role=option]').filter(function(x){ return x.getAttribute('aria-selected') === 'true'; })[0]; return c ? c.getAttribute('data-to') : null; }
function why(){ var w = q('.sa-why'); return w && !w.hidden ? w.textContent : ''; }
function none(){ var n = q('.sa-none'); return n ? n.textContent : ''; }
function find(){ return q('.sa-find'); }
function byUrl(u){ return env.posts.map(function(p, i){ return [p, i]; }).filter(function(x){ return x[0].url === u; }); }
/* 점 셋 → 다른 대화로, 그리고 목록이 선다. 연 뒤 600ms 를 넘긴다 */
async function opened(mid){ tap(btn(mid)); await flush(); tap(menu(mid).querySelector('[data-sa=move]')); await answer(env.posts.length - 1, 200, DESTS); tick(700); }
"""


def _pick(scenario):
    return _run(_PK + scenario)


def test_picker_keys():
    """치는 창 — 데스크톱은 찾기 칸에 초점이 서고 ↑↓ 로 줄을 옮겨 Enter 로 고른다. Esc 는 창만 닫고 초점이 연 자리로 간다. 조합 중 Enter 는
    고르지 않는다."""
    r = _pick("""var o = {}; page([{mid: 'm1', look: 'more', text: '앞 글'}]); await opened('m1'); o.open = [doc.activeElement === find(), names(), cur(), q('.sa-pk b').textContent];
      press('ArrowDown'); o.down = cur(); press('ArrowDown'); o.end = cur(); press('ArrowUp'); o.up = cur();
      press('Escape'); o.esc = [dlg(), doc.activeElement === btn('m1')];
      await opened('m1'); press('Enter', {isComposing: true}); o.ime = byUrl('/mine/move').length; press('ArrowDown'); press('Enter');
      o.sent = byUrl('/mine/move').map(function(x){ return x[0].data; }); return o;""")
    assert r["open"] == [True, ["조수 · 관제소", "#9 일"], "3", "어느 대화로 옮길까"]
    assert (r["down"], r["end"], r["up"]) == ("9", "9", "3")
    assert r["esc"] == [None, True]
    assert r["ime"] == 0 and r["sent"] == [{"mid": "m1", "to": 9}]


def test_picker_error_stays_open():
    """거절은 창 안에 선다 — 창이 안 닫히고 다시 고를 수 있다. 닿지 않은 것은 갔는지 모른다고 말한다."""
    r = _pick("""var o = {}; page([{mid: 'm1', look: 'more', text: '앞 글'}]); await opened('m1'); press('Enter');
      await answer(byUrl('/mine/move')[0][1], 409, {error: '그 대화가 닫혔다'}); o.no = [!!dlg(), why(), mine('m1') !== null];
      press('Enter'); await answer(byUrl('/mine/move')[1][1], 0); o.lost = [!!dlg(), why()];
      press('Enter'); await answer(byUrl('/mine/move')[2][1], 200, {ok: true, to: 3, name: '조수 · 관제소', did: 'cancel', late: ''}); o.ok = [dlg(), said()]; return o;""")
    assert r["no"] == [True, "못 옮겼다. 그 대화가 닫혔다. 글은 여기 그대로 있다", True]
    assert r["lost"] == [True, "답이 안 왔다. 옮겼을 수도 있다 — 같은 대화를 다시 눌러도 두 번 안 간다"]
    assert r["ok"] == [None, "「조수 · 관제소」로 옮긴다"]


def test_picker_states_and_late_answers():
    """읽는 중, 찾은 것 없음, 못 읽음 — 하나씩 다음 동작이 있다. 치는 동안에는 묻지 않고, 먼저 낸 물음의 늦은 답은 버린다."""
    r = _pick("""var o = {}; page([{mid: 'm1', look: 'more'}]); tap(btn('m1')); tap(menu('m1').querySelector('[data-sa=move]')); o.reading = none(); await answer(0, 500, {});
      o.unread = [none(), q('.sa-pk [data-pk=retry]').textContent]; tick(700); tap(q('.sa-pk [data-pk=retry]'), 10, 10); await answer(1, 200, DESTS); o.back = names().length;
      var f = find(); f.value = '2'; fire(f, 'input'); tick(100); f.value = '20'; fire(f, 'input'); o.wait = byUrl('/dests').length; tick(300);
      o.asked = byUrl('/dests').map(function(x){ return x[0].data.q; }); f.value = '207'; fire(f, 'input'); tick(300);
      await answer(3, 200, {rows: [], found: false}); await answer(2, 200, DESTS); o.empty = [none(), names(), q('.sa-pk [data-pk=clear]').textContent];
      tap(q('.sa-pk [data-pk=clear]'), 10, 10); o.cleared = [find().value, byUrl('/dests').length]; return o;""")
    assert r["reading"] == "대화를 읽는 중"
    assert r["unread"] == ["대화 목록을 못 읽었다", "다시 읽기"] and r["back"] == 2
    assert r["wait"] == 2 and r["asked"] == ["", "", "20"]
    assert r["empty"] == ["맞는 대화가 없다", [], "찾은 말 지우기"] and r["cleared"] == ["", 5]


def test_picker_enter_before_the_answer_waits_for_it():
    """친 글의 답이 오기 전에 누른 Enter 는 옛 목록을 안 고르고 새 목록의 첫 줄을 고른다."""
    r = _pick("""page([{mid: 'm1', look: 'more'}]); await opened('m1'); var f = find(); f.value = '9'; fire(f, 'input'); press('Enter'); var before = byUrl('/mine/move').length;
      tick(300); await answer(1, 200, {rows: [DESTS.rows[1]]}); return [before, byUrl('/mine/move').map(function(x){ return x[0].data.to; })];""")
    assert r == [0, [9]]


def test_picker_opening_tap_and_double_tap():
    """연 누름의 둘째 누름은 줄을 고르지 않고, 줄을 두 번 눌러도 한 번 간다. 600ms 안의 뒤 막 누름은 창을 안 닫는다."""
    r = _pick("""var o = {}; page([{mid: 'm1', look: 'more'}]); tap(btn('m1')); tap(menu('m1').querySelector('[data-sa=move]'), 50, 50); await answer(0, 200, DESTS);
      var row = R.querySelectorAll('.sa-pk [role=option]')[0]; tap(row, 400, 400); tap(q('.sa-scr'), 400, 10); o.early = [byUrl('/mine/move').length, !!dlg()];
      tick(700); tap(row, 400, 400); tap(row, 400, 400); o.once = byUrl('/mine/move').length; tap(q('.sa-scr'), 400, 10); o.shut = dlg(); return o;""")
    assert r == {"early": [0, True], "once": 1, "shut": None}


def test_picker_closed_then_refused_says_on_the_row():
    """답을 기다리다 창을 닫아도 거절은 말한다 — 그 글의 줄에."""
    r = _pick("""page([{mid: 'm1', look: 'more'}]); await opened('m1'); press('Enter'); press('Escape'); await answer(1, 409, {error: '그 대화가 닫혔다'});
      return [dlg(), lineOf('m1')];""")
    assert r == [None, "못 옮겼다. 그 대화가 닫혔다. 글은 여기 그대로 있다"]


def test_picker_says_when_work_here_goes_on():
    """여기 일을 못 세운 채 옮겼으면(`copy`) 옮긴 줄 끝에 그렇게 선다."""
    r = _pick("""page([{mid: 'm1', look: 'more'}]); await opened('m1'); press('Enter');
      await answer(1, 200, {ok: true, to: 3, name: '조수 · 관제소', did: 'copy', late: ''}); redraw([{mid: 'm1', look: 'more', h: 'h2', line: '「조수 · 관제소」로 옮겼다'}]);
      return lineOf('m1');""")
    assert r == "「조수 · 관제소」로 옮겼다 · 여기 일은 못 세웠다"


def test_picker_composer_goes_and_clears_only_on_ok():
    """글 칸의 글 — 거절이면 그대로 두고 「못 보냈다」, 받아들여졌을 때만 비운다. 창을 닫은 뒤의 거절은 글 칸 안내 줄에."""
    r = _pick("""var o = {}; page([], {text: '쓰던 글'}); R.tkSent.pick({}); await answer(0, 200, DESTS); o.title = [q('.sa-pk b').textContent, q('.sa-what').textContent]; tick(700);
      press('Enter'); await answer(1, 409, {error: '받을 세션이 없다 — 이 이슈에 세션이 없다.'}); o.no = [why(), env.api.ta.value]; press('Enter'); press('Escape');
      await answer(2, 409, {error: '닫혔다'}); o.closed = env.log.filter(function(x){ return x[0] === 'line'; }).map(function(x){ return x[1]; });
      R.tkSent.pick({}); await answer(3, 200, DESTS); tick(700); press('Enter'); await answer(4, 200, {ok: true, to: 3, name: '조수 · 관제소', did: 'cancel', late: ''});
      o.ok = [dlg(), env.api.ta.value, byUrl('/sendOn').length, doc.activeElement === env.api.ta]; return o;""")
    assert r["title"][0] == "어느 대화로 보낼까" and "「쓰던 글」" in r["title"][1] and "글 칸의 글이 그 대화로 간다" in r["title"][1]
    assert r["no"] == ["못 보냈다. 받을 세션이 없다 — 이 이슈에 세션이 없다. 글은 여기 그대로 있다", "쓰던 글"]
    assert r["closed"] == ["못 보냈다. 닫혔다. 글은 여기 그대로 있다"]
    assert r["ok"] == [None, "", 3, True]


def test_picker_phone_has_no_keyboard_at_opening():
    """폰은 여는 순간 찾기 칸에 초점을 안 준다(자판) — 창에 초점이 서고, 시트를 높인다."""
    r = _pick("""phoneOn = true; page([{mid: 'm1', look: 'more'}]); await opened('m1'); return [doc.activeElement === dlg(), env.log.indexOf('raise') >= 0];""")
    assert r == [True, True]


def test_failed_bubble_moves_without_touching_the_composer():
    """못 간 말풍선(서버 줄 없음)은 그 글과 파일을 읽어 보낸다 — 닫으면 말풍선이 그대로고, 받아들여지면 걷힌다. 글 칸의 쓰던 글은 그대로."""
    r = _chat("""var o = {}; await open([]); type('못 간 글'); pick(['a.png']); var x = send(); await x.respond(409, {error: '세션이 꺼졌다'}); type('쓰던 글');
      R.tkSent.pick({mid: '', p: '1', row: pendLn()}); o.what = q('.sa-what').textContent; press('Escape'); o.kept = [!!pendLn(), TA.value];
      R.tkSent.pick({mid: '', p: '1', row: pendLn()}); await reply(last(calls.filter(function(c){ return c.url.indexOf('/talk/dests') >= 0; })), 200, JSON.stringify({rows: [{iid: 3, name: 'n', word: '쉬는 중', kind: 'sec'}]}));
      tick(700); var before = xhrs.length; press('Enter'); var c = last(calls); o.url = c.url; o.body = form({body: c.o.body});
      await reply(c, 200, JSON.stringify({ok: true, to: 3, name: 'n', did: 'cancel', late: ''})); o.after = [pendLn(), TA.value, saved() && saved().t]; return o;""")
    assert "「못 간 글」 파일 1개" in r["what"] and r["kept"] == [True, "쓰던 글"]
    assert r["url"].endswith("/issues/7/sessionchat/mine/move") and r["body"] == ["to=3", "text=못 간 글", "img=a.png"]
    assert r["after"] == [None, "쓰던 글", "쓰던 글"]


def test_tile_dim_when_empty():
    """글 칸이 비면 서랍 칸과 메뉴 줄이 흐리다(`aria-disabled`) — 눌러도 창이 안 뜨고 안내 줄이 선다. 쓰면 살아나고 누르면 창이 뜬다."""
    r = _chat("""var o = {}; await open([], {form: '<button type="button" class="tk-plus">+</button><div class="tk-drawer" hidden><button type="button" class="tk-dt" data-d="to" data-pkopen aria-disabled="true">다른 대화로</button></div>'
        + '<div class="tk-lp" hidden><button type="button" role="menuitem" data-lp="to">다른 대화로 보내기</button></div>'});
      var t = q('[data-d=to]'), w = q('[data-lp=to]'); function dis(){ return [t.getAttribute('aria-disabled'), w.getAttribute('aria-disabled')]; }
      fire(t, 'click'); o.empty = [q('.sa-pk'), q('.sc-err').textContent, dis()];
      type('글'); o.full = dis(); fire(t, 'click'); o.pick = [!!q('.sa-pk'), q('.sa-pk b').textContent]; press('Escape'); o.back = doc.activeElement.getAttribute('class'); fire(w, 'click'); o.row = !!q('.sa-pk'); press('Escape');
      type(''); o.again = dis(); return o;""")
    assert r["empty"][0] is None and r["empty"][1] == "보낼 글을 먼저 쓴다" and r["empty"][2][0] == "true"
    assert r["full"] == ["false", "false"] and r["pick"] == [True, "어느 대화로 보낼까"] and r["row"] is True
    assert r["again"] == ["true", "true"]
    assert r["back"] == "tk-plus"                 # 서랍에서 연 창은 ＋ 로 돌아간다


def test_picker_reopened_while_still_moving_does_not_send_twice():
    """답을 기다리다 창을 닫고 다시 열어 골라도 같은 글은 두 번 안 간다 — 글 칸의 글은 서버가 두 번 누름을 못 가른다. 답이 온 뒤에는 다시 된다."""
    r = _pick("""var o = {}; page([], {text: '쓰던 글'}); R.tkSent.pick({}); await answer(0, 200, DESTS); tick(700); press('Enter'); press('Escape');
      R.tkSent.pick({}); await answer(2, 200, DESTS); tick(700); press('Enter'); o.sent = byUrl('/sendOn').length; o.why = why(); press('Escape');
      await answer(1, 409, {error: '닫혔다'}); R.tkSent.pick({}); await answer(3, 200, DESTS); tick(700); press('Enter'); o.after = byUrl('/sendOn').length; return o;""")
    assert r["sent"] == 1 and r["why"] == "못 보냈다. 앞서 고른 것을 아직 옮기는 중이다. 글은 여기 그대로 있다" and r["after"] == 2


# ── 옮기는 글은 한 길로만 간다(리뷰 I-1) ──────────────────────────────────────────────────────────────────────────────
_LOCK = _PK + r"""
var FORM = {form: '<button type="button" class="tk-lpchev">v</button><button type="button" class="tk-plus">+</button><div class="tk-drawer" hidden><button type="button" class="tk-dt" data-d="to" data-pkopen>다른 대화로</button></div>'};
function err(){ return q('.sc-err').textContent; }
function off(){ var b = q('button[type=submit]'); return [b.getAttribute('aria-disabled'), b.classList.contains('tk-off')]; }
function url(s){ return calls.filter(function(c){ return c.url.indexOf(s) >= 0; }); }
function sched(){ return posts().filter(function(c){ return /\/sessionchat$/.test(c.url); }); }
/* 창을 열어 첫 줄을 고르고 곧바로 닫는다 */
async function choose(ctx){ R.tkSent.pick(ctx || {}); await reply(last(url('/talk/dests')), 200, JSON.stringify(DESTS)); tick(700); press('Enter'); press('Escape'); return last(url('/mine/move')); }
"""


def test_composer_is_locked_while_its_text_moves():
    """고르고 창을 닫으면 글이 글 칸에 남아 취소된 듯 보인다 — 답이 올 때까지 보내기도 임시저장도 안 나가고, 단추가 흐리고 안내 줄이 말한다."""
    r = _chat(_LOCK + """var o = {}; await open([], FORM); type('옮길 글'); var c = await choose();
      o.held = [dlg(), TA.value, err(), off(), q('.tk-lpchev').getAttribute('aria-disabled')]; send(); press('s', {ctrlKey: true}); await R.scApi.keepCompose();
      fire(q('[data-d=to]'), 'click'); o.sent = [xhrs.length, sched().length, dlg(), err()];
      await reply(c, 200, JSON.stringify({ok: true, to: 3, name: 'n', did: 'cancel', late: ''})); o.done = [TA.value, err(), off()]; type('다음 글'); send(); o.next = xhrs.length; return o;""")
    assert r["held"] == [None, "옮길 글", "다른 대화로 보내는 중이다", ["true", True], "true"]
    assert r["sent"] == [0, 0, None, "다른 대화로 보내는 중이다"]
    assert r["done"] == ["", "", [None, False]] and r["next"] == 1


def test_composer_lock_is_released_on_every_ending():
    """거절, 답 없는 5xx, 닿지 않음, 답이 끝내 안 옴(15초), 그새 걷힌 대화 — 어느 끝에서도 보내기가 다시 된다."""
    r = _chat(_LOCK + """var o = {}; async function run(k, end){ await open([], FORM); type('글 ' + k); var c = await choose(); o[k] = [off()[1]]; await end(c); await flush();
        o[k].push(off()[1], TA.value, err()); send(); o[k].push(xhrs.length); type(''); }
      await run('refused', function(c){ return reply(c, 409, JSON.stringify({error: '그 대화가 닫혔다'})); });
      await run('broken', function(c){ return reply(c, 502, 'x'); });
      await run('silent', function(){ tick(15100); return flush(); });
      return o;""")
    lost = "답이 안 왔다. 갔을 수도 있다 — 이 대화를 보고 다시 누른다. 글은 여기 그대로 있다"
    assert r["refused"] == [True, False, "글 refused", "못 보냈다. 그 대화가 닫혔다. 글은 여기 그대로 있다", 1]
    assert r["broken"] == [True, False, "글 broken", lost, 1] and r["silent"] == [True, False, "글 silent", lost, 1]


def test_composer_lock_is_released_when_the_send_throws_or_the_page_goes():
    """보내는 일이 던지거나 대화가 걷힌 뒤에 답이 와도 잠금은 풀린다."""
    r = _pick("""var o = []; page([], {text: '글'}); env.api.sendOn = function(){ throw new Error('x'); }; R.tkSent.pick({}); await answer(0, 200, DESTS); tick(700); press('Enter'); await flush(); o.push(env.locked, why().slice(0, 7));
      page([], {text: '글'}); R.tkSent.pick({}); await answer(0, 200, DESTS); tick(700); press('Enter'); o.push(env.locked); R.parentNode.removeChild(R); await answer(1, 0); o.push(env.locked); return o;""")
    assert r == [False, "답이 안 왔다", True, False]


def test_choosing_waits_for_a_save_that_is_running():
    """임시저장을 거는 동안에는 창이 안 열리고, 먼저 연 창에서 골라도 안 간다 — 끝나면 된다."""
    r = _chat(_LOCK + """var o = {}; await open([], FORM); type('글'); R.tkSent.pick({}); await reply(last(url('/talk/dests')), 200, JSON.stringify(DESTS)); tick(700);
      R.scApi.keepCompose(); press('Enter'); o.open = [url('/mine/move').length, why()]; press('Escape'); fire(q('[data-d=to]'), 'click'); o.shut = [dlg(), err()];
      await reply(last(sched()), 400, JSON.stringify({error: '안 된다'})); fire(q('[data-d=to]'), 'click'); o.after = !!dlg(); return o;""")
    assert r["open"] == [0, "못 보냈다. 앞서 누른 것의 답을 기다리는 중이다. 글은 여기 그대로 있다"]
    assert r["shut"] == [None, "앞서 누른 것의 답을 기다리는 중이다"] and r["after"] is True


def test_composer_taken_by_another_way_blocks_send_and_move():
    """넘어가기와 일반 대화의 글 칸(`scApi.lock`)이 글을 내보내는 동안에도 보내기와 옮기기가 안 나간다. 놓으면 된다."""
    r = _chat(_LOCK + """var o = []; await open([], FORM); type('글'); o.push(R.scApi.lock(true), R.scApi.lock(true)); send(); o.push(xhrs.length, err()); fire(q('[data-d=to]'), 'click'); o.push(dlg());
      R.scApi.lock(false); o.push(err()); send(); o.push(xhrs.length); return o;""")
    assert r == [True, False, 0, "앞서 누른 것의 답을 기다리는 중이다", None, "", 1]


_BAD = _LOCK + """var o = {}; await open([]); type('못 간 글'); var x = send(); await x.respond(409, {error: '세션이 꺼졌다'}); tick(700); """


def test_failed_bubble_is_held_while_it_moves():
    """못 간 말풍선을 옮기는 동안 — 그 줄이 말하고, 메뉴가 안 열리고, 다시 보내기와 다시 쓰기가 안 먹는다. 옮겨지면 걷힌다."""
    r = _chat(_BAD + """tap(pb()); o.rows = pendLn().querySelectorAll('[role=menuitem]').length; tap(pb(), 300, 100); tick(700); pb().focus(); var c = await choose({mid: '', p: '1', row: pendLn()});
      o.held = [pl(), pb().getAttribute('aria-busy'), pendLn().querySelectorAll('[role=menuitem]').length]; o.foc = doc.activeElement === pb(); tap(pb()); R.scApi.pend('1', 'resend'); R.scApi.pend('1', 'again');
      o.one = [xhrs.length, TA.value]; await reply(c, 200, JSON.stringify({ok: true, to: 3, name: 'n', did: 'cancel', late: ''})); o.gone = pendLn(); return o;""")
    assert r["rows"] == 3 and r["held"] == ["다른 대화로 옮기는 중", "true", 0]
    assert r["one"] == [1, ""] and r["gone"] is None and r["foc"] is True


def test_failed_bubble_is_free_again_after_a_refusal():
    """거절이나 잃은 답이면 말풍선이 앞 꼴로 돌아와 다시 보낼 수 있다."""
    r = _chat(_BAD + """var c = await choose({mid: '', p: '1', row: pendLn()}); await reply(c, 409, JSON.stringify({error: '닫혔다'})); o.no = [pl(), err(), pendLn().querySelectorAll('[role=menuitem]').length];
      c = await choose({mid: '', p: '1', row: pendLn()}); tick(15100); await flush(); o.lost = pl(); R.scApi.pend('1', 'resend'); o.sent = xhrs.length; return o;""")
    assert r["no"] == ["전달 안 됨 · 세션이 꺼졌다", "못 보냈다. 닫혔다. 글은 여기 그대로 있다", 3]
    assert r["lost"] == "전달 안 됨 · 세션이 꺼졌다" and r["sent"] == 2


def test_failed_server_row_is_not_resent_while_it_moves():
    """서버의 못 간 글도 옮기는 답을 기다리는 동안 다시 보내기가 안 나간다. 답이 온 뒤에는 된다."""
    r = _pick("""var o = []; function re(){ tap(btn('m1')); tap(menu('m1').querySelector('[data-sa=resend]'), 50, 50); tick(700); return byUrl('/resend').length; }
      page([{mid: 'm1', look: 'more', menu: ['again', 'move', 'resend']}]); await opened('m1'); press('Enter'); press('Escape'); o.push(re(), lineOf('m1'));
      await answer(1, 409, {error: '닫혔다'}); o.push(re()); return o;""")
    assert r == [0, "앞서 고른 것을 아직 옮기는 중이다", 1]


# ── 보지 않은 대화를 고르지 않는다(리뷰 I-2) ──────────────────────────────────────────────────────────────────────────
_SENT = "function to(){ return byUrl('/mine/move').map(function(x){ return x[0].data.to; }); }\n"


def test_enter_before_the_list_chooses_nothing():
    """창을 연 Enter 의 둘째 누름과 「대화를 읽는 중」의 Enter 는 버린다 — 목록이 와도 첫 줄이 안 나간다."""
    r = _pick(_SENT + """var o = []; page([{mid: 'm1', look: 'more'}]); R.tkSent.pick({mid: 'm1', row: mine('m1')}); tick(200); press('Enter'); tick(500); await answer(0, 200, DESTS); o.push(to().length); press('Escape');
      R.tkSent.pick({mid: 'm1', row: mine('m1')}); tick(700); press('Enter'); await answer(1, 200, DESTS); o.push(to().length); press('Enter'); o.push(to()); return o;""")
    assert r == [0, 0, [3]]


def test_typing_inside_the_guard_does_not_pierce_it():
    """친 글이 있어도 연 뒤 600ms 안의 Enter 는 버린다."""
    r = _pick(_SENT + """page([{mid: 'm1', look: 'more'}]); R.tkSent.pick({mid: 'm1', row: mine('m1')}); var f = find(); f.value = '9'; fire(f, 'input'); press('Enter'); tick(700); await answer(1, 200, DESTS); return to().length;""")
    assert r == 0


def test_arrow_in_the_old_list_sends_that_row():
    """친 뒤 옛 목록에서 ↓ 로 고른 줄은 새 목록이 오기 전의 Enter 로 그 줄이 간다. Enter 뒤에 ↓ 를 누르면 기다리던 고르기는 없던 것이 된다."""
    r = _pick(_SENT + """var o = []; page([{mid: 'm1', look: 'more'}]); await opened('m1'); var f = find(); f.value = '관'; fire(f, 'input'); press('ArrowDown'); o.push(cur()); press('Enter'); o.push(to());
      await answer(1, 409, {error: 'x'}); tick(300); await answer(2, 200, {rows: [DESTS.rows[0]]}); o.push(to().length);
      f.value = '관제'; fire(f, 'input'); press('Enter'); press('ArrowDown'); tick(300); await answer(3, 200, DESTS); o.push(to().length); return o;""")
    assert r == ["9", [9], 1, 1]


def test_arrowed_row_stays_chosen_when_the_list_is_replaced():
    """↑↓ 로 고른 줄은 새 목록에서도 고른 채다. 새 목록에 없으면 아무 줄도 안 고른 것이고, Enter 는 아무것도 안 한다."""
    r = _pick(_SENT + """var o = []; page([{mid: 'm1', look: 'more'}]); await opened('m1'); var f = find(); f.value = '#'; fire(f, 'input'); press('ArrowDown'); tick(300);
      await answer(1, 200, {rows: [{iid: 5, name: '새', word: '', kind: 'talk'}, DESTS.rows[1], DESTS.rows[0]]}); o.push(cur()); f.value = '#5'; fire(f, 'input'); press('ArrowDown'); o.push(cur()); tick(300);
      await answer(2, 200, {rows: [DESTS.rows[1]]}); o.push(cur(), find().getAttribute('aria-activedescendant')); press('Enter'); o.push(to().length); press('ArrowDown'); o.push(cur()); press('Enter'); o.push(to()); return o;""")
    assert r == ["9", "3", None, None, 0, "9", [9]]


def test_refusal_forgets_an_enter_that_was_waiting():
    """기다리던 Enter 는 그 사이 누른 줄이 나가면 잊는다 — 거절된 뒤 목록이 와서 다른 대화로 나가지 않는다."""
    r = _pick(_SENT + """page([{mid: 'm1', look: 'more'}]); await opened('m1'); var f = find(); f.value = '9'; fire(f, 'input'); press('Enter'); tap(R.querySelectorAll('.sa-pk [role=option]')[0], 400, 400);
      await answer(1, 409, {error: 'x'}); tick(300); await answer(2, 200, {rows: [DESTS.rows[1]]}); return to();""")
    assert r == [3]


# ── 말과 초점(리뷰 m1~m6) ─────────────────────────────────────────────────────────────────────────────────────────────
def test_refused_file_says_which_and_why():
    r = _pick("""page([], {text: '글', files: [{name: 'a.png'}]}); R.tkSent.pick({}); await answer(0, 200, DESTS); tick(700); press('Enter');
      await answer(1, 400, {error: '파일을 받지 못했다', files: [{name: 'a.png', reason: '너무 크다'}, {name: 'b.txt', reason: '비었다'}]}); return why();""")
    assert r == "못 보냈다. 파일을 받지 못했다 — a.png: 너무 크다 · b.txt: 비었다. 글은 여기 그대로 있다"


def test_moved_line_says_both_and_forgets_the_former_move():
    """여기 일을 못 세웠고 앞 대화에도 갔으면 둘 다 말한다. 다시 옮기면 앞 옮기기의 말은 지운다 — 같은 줄이 다시 와도."""
    r = _pick("""var o = []; async function go(j){ await opened('m1'); press('Enter'); await answer(env.posts.length - 1, 200, Object.assign({ok: true, to: 3, name: 'n'}, j)); }
      function line(h){ redraw([{mid: 'm1', look: 'more', h: h, line: '「n」로 옮겼다'}]); o.push(lineOf('m1')); }
      page([{mid: 'm1', look: 'more'}]); await go({did: 'copy', late: 'moved'}); line('h2'); await go({did: 'copy', late: ''}); line('h2'); await go({did: 'cancel', late: ''}); line('h2'); line('h3');
      await go({did: 'copy', late: 'answered'}); line('h4'); return o;""")
    assert r == ["「n」로 옮겼다 · 여기 일은 못 세웠다 · 앞서 옮긴 대화에도 갔다", "「n」로 옮겼다 · 여기 일은 못 세웠다", "「n」로 옮겼다", "「n」로 옮겼다", "「n」로 옮겼다"]


def test_unsure_bubble_says_the_session_may_have_it():
    r = _pick("""var o = []; [true, false].forEach(function(u){ page([], {pend: {state: 'bad', mid: '', text: '글', kf: [], files: [], unsure: u}}); R.tkSent.pick({mid: '', p: '1'}); o.push(q('.sa-what').textContent); }); return o;""")
    assert r == ["「글」여기 세션이 받았을 수도 있다", "「글」"]


def test_focus_moves_to_the_find_field_before_the_list_goes():
    """줄에 초점이 있을 때 목록이 갈리면 초점이 body 로 떨어지지 않는다 — 찾기 칸으로, 폰은 창으로."""
    r = _pick("""var o = []; for (var i = 0; i < 2; i++) { phoneOn = !!i; page([{mid: 'm1', look: 'more'}]); await opened('m1'); var f = find(); f.value = '9'; fire(f, 'input'); R.querySelectorAll('.sa-pk [role=option]')[1].focus();
      tick(300); await answer(1, 200, DESTS); o.push(doc.activeElement === (i ? dlg() : f)); press('Escape'); } return o;""")
    assert r == [True, True]


def test_phone_back_closes_only_the_picker():
    """창을 `wdBack.modal` 에 맡긴다 — 뒤로가 창을 닫으면(`close`) 창만 걷히고 글은 그대로다."""
    r = _pick("""var o = [], got = []; window.wdBack = {modal: function(d){ got.push(d); }, panel: function(){}}; page([], {text: '쓰던 글'}); R.tkSent.pick({}); await answer(0, 200, DESTS);
      o.push(got.length === 1 && got[0] === dlg()); fire(got[0], 'close'); o.push(dlg(), env.api.ta.value); delete window.wdBack; return o;""")
    assert r == [True, None, "쓰던 글"]


def test_opening_the_drawer_raises_the_sheet():
    r = _chat("""var n = 0; window.parent = {wdSecWin: {raise: function(){ n++; }}}; await open([], {form: '<button type="button" class="tk-plus"><span class="msr">add</span></button><div class="tk-drawer" hidden></div>'});
      var o = [n]; fire(q('.tk-plus'), 'click'); o.push(n, q('.tk-drawer').hidden); fire(q('.tk-plus'), 'click'); o.push(n); return o;""")
    assert r == [0, 1, False, 1]


def test_conversation_behind_is_out_of_reach_while_the_picker_is_open():
    """창이 떠 있는 동안 뒤의 대화와 글 칸은 `inert` 다. 말하는 칸(`.sa-live`)은 두고, 닫으면 풀린다. 남이 단 것은 안 건드린다."""
    r = _pick("""var o = []; function st(){ return ['.sc-body', 'form', '.sa-live', '.sa-pkw', '.tk-pend'].map(function(s){ var x = q(s); return !!x && x.getAttribute('inert') !== null; }); }
      page([{mid: 'm1', look: 'more'}]); q('.tk-pend').setAttribute('inert', ''); await opened('m1'); o.push(st(), dlg().getAttribute('aria-modal')); press('Escape'); o.push(st(), doc.activeElement === btn('m1')); return o;""")
    assert r == [[True, True, False, False, True], "true", [False, False, False, False, True], True]
