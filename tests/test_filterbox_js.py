"""web/filterbox.js — 목록 거르기 칸 공용 모듈(이슈 #20007 판 3)의 행동 — node 위 가짜 DOM 으로 실제 스크립트를 돌린다.

지키는 것(계획 `specs/2026-12-06-screen-find-pan3-plan.md` 「공용 계약」):
- `wdFilter.match` 는 서버 `tracker.filter_match` 와 같은 답이다(낱말 모두·대소문자 무시·번호꼴 낱말은 번호 앞자리, 판단 45).
- 치는 순간 칸 안 수 「{센 것} n건」(서버가 아직 안 셌으면 「n건+」)·지우기 단추·kbd·0건 줄·목록 밖 절 접기·칠하기.
- 150ms 쉬면 주소 `q`(replaceState)와 `[data-keepq]` 를 고치고 서버 맞춤 뒤 수를 다시 센다. `data-wd-nourl` 이면 주소를 안 건드린다.
- Esc 한 번 지우기 · 두 번 칸 나가기. Enter 는 맨 위 행, 없으면 검색 창, `false` 면 아무것도 — 한글 조합 중에는 비킨다.
"""
import json

import tracker
import ui
from test_sessionchat_js import _node

# 가짜 DOM — 모듈이 쓰는 만큼만: 속성·hidden·value·글 마디·부모/형제·간단한 선택자(태그·[속성]·[속성="값"]·:not([속성])·자손).
_HARNESS = r"""
function Text(v){ this.nodeType = 3; this.nodeValue = v; this.parentElement = null; }
function El(tag, at){
  this.nodeType = 1; this.tagName = tag.toUpperCase(); this.at = {}; this.children = []; this.kids = [];
  this.parentElement = null; this.listeners = {}; this._value = '';
  for (var k in (at || {})) this.at[k] = String(at[k]);
  if (this.tagName === 'INPUT' || this.tagName === 'OPTION') this._value = this.at.value || '';
}
El.prototype.getAttribute = function(k){ return Object.prototype.hasOwnProperty.call(this.at, k) ? this.at[k] : null; };
El.prototype.setAttribute = function(k, v){ this.at[k] = String(v); };
El.prototype.hasAttribute = function(k){ return Object.prototype.hasOwnProperty.call(this.at, k); };
El.prototype.removeAttribute = function(k){ delete this.at[k]; };
Object.defineProperty(El.prototype, 'hidden', {get: function(){ return this.hasAttribute('hidden'); },
  set: function(v){ if (v) this.at.hidden = ''; else delete this.at.hidden; }});
Object.defineProperty(El.prototype, 'value', {get: function(){ return this._value; }, set: function(v){ this._value = String(v); }});
Object.defineProperty(El.prototype, 'textContent', {
  get: function(){ return this.kids.map(function(k){ return k.nodeType === 3 ? k.nodeValue : k.textContent; }).join(''); },
  set: function(v){ this.kids = []; this.children = []; this.add(new Text(String(v))); }});
Object.defineProperty(El.prototype, 'nextElementSibling', {get: function(){
  var p = this.parentElement; if (!p) return null; var i = p.children.indexOf(this); return p.children[i + 1] || null; }});
El.prototype.add = function(c){ c.parentElement = this; this.kids.push(c); if (c.nodeType === 1) this.children.push(c); return this; };
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
El.prototype.all = function(){ var out = []; this.children.forEach(function(c){ out.push(c); out = out.concat(c.all()); }); return out; };
function simple(el, s){
  s = s.replace(/\.([a-z-]+)/gi, '[class="$1"]');          // 클래스 하나짜리 원소만 쓴다
  var m = /^([a-z]*)((?:\[[^\]]+\]|:not\(\[[^\]]+\]\))*)$/i.exec(s);
  if (!m) throw new Error('선택자 모름: ' + s);
  if (m[1] && el.tagName !== m[1].toUpperCase()) return false;
  var re = /(:not\()?\[([a-z-]+)(?:="([^"]*)")?\]\)?/gi, a;
  while ((a = re.exec(m[2]))) {
    var ok = el.hasAttribute(a[2]) && (a[3] === undefined || el.getAttribute(a[2]) === a[3]);
    if (a[1] ? ok : !ok) return false;
  }
  return true;
}
El.prototype.matches = function(sel){
  var parts = sel.trim().split(/\s+/), el = this;
  if (!simple(el, parts[parts.length - 1])) return false;
  for (var i = parts.length - 2; i >= 0; i--) {
    for (el = el.parentElement; el && !simple(el, parts[i]); el = el.parentElement);
    if (!el) return false;
  }
  return true;
};
El.prototype.closest = function(sel){ for (var e = this; e; e = e.parentElement) if (e.matches && e.matches(sel)) return e; return null; };
El.prototype.querySelectorAll = function(sel){ return this.all().filter(function(e){ return e.matches(sel); }); };
El.prototype.querySelector = function(sel){ return this.querySelectorAll(sel)[0] || null; };
El.prototype.focus = function(){ W.focused = this; };
El.prototype.blur = function(){ W.blurred = (W.blurred || 0) + 1; if (W.focused === this) W.focused = null; };
/* h('div', {attr}, [자식 …]) — 글은 문자열 자식 */
function h(tag, at, kids){
  var e = new El(tag, at);
  (kids || []).forEach(function(k){ e.add(typeof k === 'string' ? new Text(k) : k); });
  return e;
}
/* 서버 그림과 같은 꼴의 칸(ui.filter_box) — at 은 input 속성 */
function fbox(at, kbd){
  var inp = h('input', Object.assign({type: 'search', 'data-wd-filter': '', 'data-unit': '이슈'}, at || {}));
  var kids = [h('span', {'class': 'msr'}, ['filter_list']), inp, h('output', {'data-wd-fcount': ''}),
              h('button', {type: 'button', 'data-wd-fclear': '', hidden: ''}, ['close'])];
  if (kbd !== false) kids.push(h('kbd', {}, ['f']));
  return h('div', {'class': 'fbox', 'data-wd-fbox': ''}, kids);
}
function fzero(subj){
  return h('div', {'class': 'fbox-zero', 'data-wd-fzero': '', 'data-subj': subj || '이슈가', hidden: ''},
           [h('p', {'data-wd-fzt': ''}), h('a', {'class': 'btn ghost', 'data-sw-q': '', href: '/wd/search?q=', 'data-search': '/wd/search?q='}, ['통합 검색에서 찾기'])]);
}
var W;
function boot(o){
  o = o || {};
  W = {timers: [], tid: 0, url: null, urls: 0, nav: null, sw: [], hl: null};
  var body = h('body', {});
  (o.nodes || []).forEach(function(n){ body.add(n); });
  var doc = {body: body, listeners: {},
    contains: function(n){ for (var e = n; e; e = e.parentElement) if (e === body) return true; return false; },
    querySelector: function(s){ return body.querySelector(s); },
    querySelectorAll: function(s){ return body.querySelectorAll(s); },
    addEventListener: El.prototype.addEventListener,
    createTreeWalker: function(root){
      var ts = [];
      (function walk(e){ e.kids.forEach(function(k){ if (k.nodeType === 3) ts.push(k); else walk(k); }); })(root);
      var i = 0; return {nextNode: function(){ return ts[i++] || null; }};
    }};
  function Rg(){ this.n = null; this.s = 0; this.e = 0; }
  Rg.prototype.setStart = function(n, i){ this.n = n; this.s = i; };
  Rg.prototype.setEnd = function(n, i){ this.e = i; };
  function Hl(){ this.rs = []; }
  Hl.prototype.add = function(r){ this.rs.push(r.n.nodeValue.slice(r.s, r.e)); };
  var win = {document: doc, _sw: o.noSw ? null : {open: function(tab, opt){ W.sw.push([tab, opt.q]); }}};
  if (o.paint) { win.CSS = {highlights: {set: function(k, v){ W.hl = [k, v.rs]; }}}; win.Highlight = Hl; win.Range = Rg; }
  var loc = {pathname: '/issues', search: o.search || '', hash: o.hash || ''};
  Object.defineProperty(loc, 'href', {set: function(u){ W.nav = u; }, get: function(){ return ''; }});
  var hist = {state: {k: 1}, replaceState: function(s, t, u){ W.url = u; W.urls++; W.state = s; }};
  new Function('window', 'document', 'location', 'history', 'setTimeout', 'clearTimeout', SRC)(
    win, doc, loc, hist,
    function(f){ var id = ++W.tid; W.timers.push({id: id, f: f}); return id; },
    function(id){ W.timers = W.timers.filter(function(t){ return t.id !== id; }); });
  W.win = win; W.doc = doc; W.body = body;
  W.inp = body.querySelector('[data-wd-filter]');
  W.out = body.querySelector('[data-wd-fcount]');
  W.clr = body.querySelector('[data-wd-fclear]');
  W.kbd = body.querySelector('kbd');
  W.zero = body.querySelector('[data-wd-fzero]');
  W.type = function(v){ W.inp.value = v; W.inp.listeners.input.forEach(function(f){ f({}); }); };
  W.key = function(k, ex){
    var ev = Object.assign({key: k, defaultPrevented: false}, ex || {});
    ev.preventDefault = function(){ ev.defaultPrevented = true; };
    W.inp.listeners.keydown.forEach(function(f){ f(ev); });
    return ev.defaultPrevented;
  };
  W.tick = function(){ var t = W.timers; W.timers = []; t.forEach(function(x){ x.f(); }); };
  W.flush = function(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); };
  return W;
}
/* 고정 결과 엔진 — apply 가 부른 글을 적고 res(q) 를 돌려준다 */
function eng(res, more){
  var e = {calls: [], apply: function(q){ e.calls.push(q); return res(q); }};
  for (var k in (more || {})) e[k] = more[k];
  return e;
}
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.FILTERBOX_JS)};\n" + _HARNESS
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e);"
                   " process.exit(3); });")


# ① 맞춤 규칙 — (q, 제목, 번호들). 서버 답(`tracker.filter_match`)과 모듈 답이 같아야 한다
_CASES = [
    ("", "아무 제목", [1]),
    ("   ", "아무 제목", [1]),
    ("대화", "대화 면 정돈", [12]),
    ("대화 정돈", "대화 면 정돈", [12]),
    ("정돈 대화", "대화 면 정돈", [12]),               # 낱말 차례는 상관없다
    ("대화 없음", "대화 면 정돈", [12]),               # 낱말 모두(AND)
    ("ABC", "abc 꼴", [3]),                           # 대소문자 무시
    ("abc", "ABC 꼴", [3]),
    ("12", "제목", [123]),                             # 번호 앞자리
    ("#12", "제목", [123]),
    ("23", "제목", [123]),                             # 앞자리가 아니면 안 맞는다
    ("#23", "제목 23", [5]),                           # `#23` 은 글자 그대로 제목에서 찾는다 — 없다
    ("23", "제목 23", [5]),                            # 번호로 못 맞아도 제목 글자로 맞는다
    ("12", "제목", [7, 1204]),                         # 구성원 번호 가운데 하나
    ("12 대화", "대화 면", [123]),
    ("12 대화", "다른 면", [123]),
    ("#", "샵 # 하나", [1]),
    ("#abc", "글 #abc 꼴", [1]),
    ("#abc", "글 abc 꼴", [1]),
    ("a-b", "a-b 꼴", []),
    ("x", "", []),
    ("1", "", []),
    ("1", "", [None, 10]),                             # 빈 번호는 건너뛴다
    ("면  정돈", "대화 면 정돈", [1]),                  # 글 속 여러 공백도 한 칸 나눔
    ("%", "100% 꼴", []),
    ("_", "a_b", []),
    ("12a", "제목 12a", [12]),                         # 숫자만인 낱말이 아니면 번호로 안 본다
    ("12a", "제목", [12]),
]


def test_match_agrees_with_tracker_filter_match():
    want = [tracker.filter_match(q, t, ids) for q, t, ids in _CASES]
    got = _run(f"""
      boot({{}});
      return {json.dumps([[q, ids, t] for q, t, ids in _CASES], ensure_ascii=False)}.map(function(c){{
        return W.win.wdFilter.match(c[0], c[1], c[2]);
      }});
    """)
    assert got == want, [c for c, g, w in zip(_CASES, got, want) if g != w]
    assert True in want and False in want


# 처음 이슈 번호(행의 `data-first`, 이슈 #20134 판단 46) — (q, 제목, 번호들, 처음 번호). 같을 때만 맞고 앞자리는 안 맞는다
_FIRST_CASES = [
    ("20059", "제목", [20060], 20059),
    ("#20059", "제목", [20060], 20059),
    ("2005", "제목", [30000], 20059),                  # 앞자리는 처음 번호 맞춤을 안 탄다
    ("20059", "제목", [20060], None),                  # 일 없는 행
    ("20059 정리", "정리 건", [20060], 20059),         # 낱말 모두 — 둘째 낱말은 제목에서
    ("20059 없는말", "정리 건", [20060], 20059),
    ("20059", "제목", [20060], 200591),
]


def test_match_with_first_agrees_with_tracker_filter_match():
    want = [tracker.filter_match(q, t, ids, first=f) for q, t, ids, f in _FIRST_CASES]
    got = _run(f"""
      boot({{}});
      return {json.dumps([[q, ids, t, f] for q, t, ids, f in _FIRST_CASES], ensure_ascii=False)}.map(function(c){{
        return W.win.wdFilter.match(c[0], c[1], c[2], c[3] == null ? null : String(c[3]));
      }});
    """)
    assert got == want, [c for c, g, w in zip(_FIRST_CASES, got, want) if g != w]
    assert True in want and False in want


def test_basic_engine_reads_data_first_and_lone_number():
    got = _run("""
      boot({});
      var F = W.win.wdFilter;
      return [F.lone('20059'), F.lone(' #20059 '), F.lone('2005 9'), F.lone('abc'), F.lone('020059'), F.lone('')];
    """)
    assert got == ["20059", "20059", "", "", "", ""]


def test_words_for_paint():
    got = _run("boot({}); return [W.win.wdFilter.words(' #12  Abc #x '), W.win.wdFilter.words('')];")
    assert got == [["12", "abc", "#x"], []]


# ② 수 글·0건 줄·지우기 단추·kbd·목록 밖 절
def test_count_zero_clear_kbd_and_fhide():
    got = _run(r"""
      var side = h('section', {'data-wd-fhide': ''}), was = h('section', {'data-wd-fhide': '', hidden: ''});
      boot({nodes: [h('div', {}, [fbox()]), fzero('이슈가'), side, was]});
      var e = eng(function(q){ return {n: q === 'zz' ? 0 : 3}; });
      W.win.wdFilter.mount(W.inp, e);
      var r = {};
      r.idle = [W.out.textContent, W.clr.hidden, W.kbd.hidden, W.zero.hidden];
      W.type('대화');
      r.typed = [W.out.textContent, W.clr.hidden, W.kbd.hidden, W.zero.hidden, side.hidden, was.hidden];
      W.type('zz');
      r.zero = [W.out.textContent, W.zero.hidden, W.zero.querySelector('[data-wd-fzt]').textContent,
                W.zero.querySelector('a').textContent, W.zero.querySelector('a').getAttribute('href'),
                W.zero.querySelector('a').getAttribute('data-sw-q')];
      W.type('a&b');
      r.enc = W.zero.querySelector('a').getAttribute('data-search');
      W.type('');
      r.cleared = [W.out.textContent, W.clr.hidden, W.kbd.hidden, W.zero.hidden, side.hidden, was.hidden];
      r.calls = e.calls;
      return r;
    """)
    assert got["idle"] == ["", True, False, True]
    assert got["typed"] == ["이슈 3건", False, True, True, True, True]
    assert got["zero"] == ["이슈 0건", False, "「zz」에 맞는 이슈가 없다", "통합 검색에서 「zz」 찾기",
                           "/wd/search?q=zz", "zz"]
    assert got["enc"] == "/wd/search?q="                      # 바탕 주소는 처음 것 그대로 남는다
    assert got["cleared"] == ["", True, False, True, False, True]   # 처음부터 숨은 절은 숨은 채
    assert got["calls"] == ["대화", "zz", "a&b", ""]


def test_more_shows_plus_and_hides_zero_until_server_counts():
    got = _run(r"""
      boot({nodes: [fbox(), fzero()]});
      var e = eng(function(q){ return {n: 0, more: true}; });
      W.win.wdFilter.mount(W.inp, e);
      W.type('x');
      return [W.out.textContent, W.zero.hidden];
    """)
    assert got == ["이슈 0건+", True]


def test_count_has_thousands_commas_like_the_list_head():
    """칸 안 수는 천 단위 쉼표 — 목록 머리 줄(「1,094건 · …」)과 같은 꼴(라이브 하네스 ② 의 꼴)."""
    got = _run(r"""
      boot({nodes: [fbox(), fzero()]});
      var n = 1094, more = false;
      W.win.wdFilter.mount(W.inp, eng(function(q){ return {n: n, more: more}; }));
      var r = [];
      W.type('이'); r.push(W.out.textContent);
      n = 1234567; more = true; W.type('이이'); r.push(W.out.textContent);
      n = 999; more = false; W.type('이이이'); r.push(W.out.textContent);
      return r;
    """)
    assert got == ["이슈 1,094건", "이슈 1,234,567건+", "이슈 999건"]


def test_server_runs_after_debounce_and_recounts_dropping_stale():
    got = _run(r"""
      boot({nodes: [fbox()]});
      var pend = [], total = {};
      var e = eng(function(q){ return {n: total[q] === undefined ? 1 : total[q]}; },
        {server: function(q){ return new Promise(function(res){ pend.push(function(){ total[q] = 9; res(); }); }); }});
      W.win.wdFilter.mount(W.inp, e);
      W.type('a'); W.type('ab');
      var r = {timers: W.timers.length, before: W.out.textContent};
      W.tick();                                     // 150ms — 마지막 글만 서버로
      r.pend = pend.length;
      W.type('abc'); W.tick();                       // 새 글이 나가면 앞 응답은 버린다
      pend[0](); await W.flush();
      r.stale = W.out.textContent;
      pend[1](); await W.flush();
      r.fresh = W.out.textContent;
      return r;
    """)
    assert got == {"timers": 1, "before": "이슈 1건", "pend": 1, "stale": "이슈 1건", "fresh": "이슈 9건"}


# ③ Esc 두 번
def test_esc_once_clears_twice_blurs():
    got = _run(r"""
      boot({nodes: [fbox()]});
      W.win.wdFilter.mount(W.inp, eng(function(){ return {n: 1}; }));
      W.type('대화');
      var r = {};
      r.first = [W.key('Escape'), W.inp.value, W.out.textContent, W.clr.hidden, W.blurred || 0];
      r.second = [W.key('Escape'), W.inp.value, W.blurred || 0];
      W.type('가');
      r.ime = [W.key('Escape', {isComposing: true}), W.inp.value];   // 조합 중 Esc 는 입력기 몫
      r.shift = [W.key('Escape', {shiftKey: true}), W.inp.value];    // Shift+Esc 도 칸 몫(Shift 거름은 Enter 만)
      return r;
    """)
    assert got == {"first": [True, "", "", True, 0], "second": [True, "", 1], "ime": [False, "가"], "shift": [True, ""]}


def test_clear_button_empties_and_refocuses():
    got = _run(r"""
      boot({nodes: [fbox()]});
      var e = eng(function(){ return {n: 1}; });
      W.win.wdFilter.mount(W.inp, e);
      W.type('x');
      W.clr.listeners.click[0]({});
      return [W.inp.value, W.clr.hidden, W.focused === W.inp, e.calls];
    """)
    assert got == ["", True, True, ["x", ""]]


# ④ replaceState·data-keepq
def test_address_and_keepq_follow_after_debounce():
    got = _run(r"""
      var a = h('a', {'data-keepq': '', href: '/issues?view=made&state=done&q=old#x'}),
          op = h('option', {'data-keepq': '', value: '/issues?view=made&archived=1'}),
          hid = h('input', {'data-keepq': '', type: 'hidden', value: 'old'}),
          plain = h('a', {href: '/issues?q=keep'});
      boot({nodes: [fbox(), a, h('select', {}, [op]), hid, plain], search: '?view=list&state=open&q=old&frag=rows', hash: '#top'});
      W.win.wdFilter.mount(W.inp, eng(function(){ return {n: 1}; }));
      W.type("it's (1)");
      var r = {early: W.url};
      W.tick();
      r.url = W.url; r.state = W.state;
      r.a = a.getAttribute('href'); r.op = op.value; r.hid = hid.value; r.plain = plain.getAttribute('href');
      W.type(''); W.tick();
      r.cleared = [W.url, a.getAttribute('href'), hid.value];
      return r;
    """)
    assert got["early"] is None                                  # 곧바로는 안 바꾼다(150ms 쉰 뒤)
    assert got["url"] == "/issues?view=list&state=open&q=it%27s%20%281%29#top"
    assert got["state"] == {"k": 1}                              # history.state 는 그대로 둔다
    assert got["a"] == "/issues?view=made&state=done&q=it%27s%20%281%29#x"
    assert got["op"] == "/issues?view=made&archived=1&q=it%27s%20%281%29"
    assert got["hid"] == "it's (1)"
    assert got["plain"] == "/issues?q=keep"
    assert got["cleared"] == ["/issues?view=list&state=open#top", "/issues?view=made&state=done#x", ""]


# ⑤ data-wd-nourl
def test_nourl_leaves_address_and_keepq_alone():
    got = _run(r"""
      var a = h('a', {'data-keepq': '', href: '/x?q=old'});
      boot({nodes: [fbox({'data-wd-nourl': ''}), a]});
      var called = [];
      W.win.wdFilter.mount(W.inp, eng(function(){ return {n: 2}; }, {server: function(q){ called.push(q); return null; }}));
      W.type('대화'); W.tick();
      return [W.urls, a.getAttribute('href'), called, W.out.textContent];
    """)
    assert got == [0, "/x?q=old", ["대화"], "이슈 2건"]


# ⑥ Enter
def test_enter_top_search_window_nothing_and_ime():
    got = _run(r"""
      boot({nodes: [fbox(), fzero()]});
      var top = null;
      W.win.wdFilter.mount(W.inp, eng(function(){ return {n: 1}; }, {top: function(q){ return typeof top === 'function' ? top(q) : top; }}));
      var r = {};
      r.empty = [W.key('Enter'), W.nav, W.sw.length];                 // 빈 칸 — 막기만 한다(폼을 안 보낸다)
      W.type('대화');
      top = '/issues/12';
      r.top = [W.key('Enter'), W.nav];
      W.nav = null; top = null;
      r.search = [W.key('Enter'), W.nav, W.sw];
      W.sw = []; top = false;
      r.nothing = [W.key('Enter'), W.nav, W.sw.length];
      top = '/issues/1';
      r.ime = [W.key('Enter', {isComposing: true}), W.key('Enter', {keyCode: 229}), W.key('Enter', {ctrlKey: true}),
               W.key('Enter', {shiftKey: true}), W.nav];                // Shift+Enter 도 칸이 손대지 않는다
      top = function(){ return Promise.resolve('/issues/7'); };
      r.async = W.key('Enter'); await W.flush(); r.asyncNav = W.nav;
      return r;
    """)
    assert got["empty"] == [True, None, 0]
    assert got["top"] == [True, "/issues/12"]
    assert got["search"] == [True, None, [[None, "대화"]]]
    assert got["nothing"] == [True, None, 0]
    assert got["ime"] == [False, False, False, False, None]
    assert got["async"] is True and got["asyncNav"] == "/issues/7"


def test_enter_without_search_window_follows_zero_link():
    got = _run(r"""
      boot({nodes: [fbox(), fzero()], noSw: true});
      W.win.wdFilter.mount(W.inp, eng(function(q){ return {n: 0}; }));
      W.type('없는 글'); W.key('Enter');
      return W.nav;
    """)
    assert got == "/wd/search?q=%EC%97%86%EB%8A%94%20%EA%B8%80"


def test_zero_link_click_opens_search_window():
    got = _run(r"""
      boot({nodes: [fbox(), fzero()]});
      W.win.wdFilter.mount(W.inp, eng(function(q){ return {n: 0}; }));
      W.type('zz');
      var a = W.zero.querySelector('a'), ev = {target: a, button: 0, defaultPrevented: false};
      ev.preventDefault = function(){ ev.defaultPrevented = true; };
      W.doc.listeners.click.forEach(function(f){ f(ev); });
      var other = {target: W.inp, button: 0, preventDefault: function(){ throw new Error('막으면 안 된다'); }};
      W.doc.listeners.click.forEach(function(f){ f(other); });
      return [ev.defaultPrevented, W.sw];
    """)
    assert got == [True, [[None, "zz"]]]


# 기본 엔진 — data-wd-lst 뿌리 안 [data-title] 행
def test_basic_engine_filters_rows_counts_paints_and_tops():
    got = _run(r"""
      function row(t, ids, href){
        return h('div', {'data-title': t, 'data-ids': ids}, [h('a', {href: href}, [h('span', {'data-wd-name': ''}, [t])])]);
      }
      var list = h('div', {'data-wd-spaces': ''}, [row('개발 대화', '', '/c/1'), row('회의 기록', '', '/c/2'), row('개발 공지', '42', '/c/3')]);
      boot({nodes: [fbox({'data-wd-lst': '[data-wd-spaces]', 'data-unit': '공간'}), fzero('공간이'), list], paint: true});
      var rows = list.querySelectorAll('[data-title]');
      var api = W.win.wdFilter.mount(W.inp);
      var r = {same: W.win.wdFilter.mount(W.inp) === api};
      W.type('개발');
      r.hidden = rows.map(function(x){ return x.hidden; }); r.out = W.out.textContent; r.hl = W.hl;
      r.enter = [W.key('Enter'), W.nav];
      W.type('#4');
      r.num = [rows.map(function(x){ return x.hidden; }), W.out.textContent];
      api.set('없음');
      r.zero = [W.out.textContent, W.zero.hidden, api.q()];
      W.nav = null;
      r.enter0 = [W.key('Enter'), W.nav, W.sw];
      api.set('');
      r.back = [rows.map(function(x){ return x.hidden; }), W.hl];
      return r;
    """)
    assert got["same"] is True
    assert got["hidden"] == [False, True, False] and got["out"] == "공간 2건"
    assert got["hl"] == ["wd-filter", ["개발", "개발"]]
    assert got["enter"] == [True, "/c/1"]
    assert got["num"] == [[True, True, False], "공간 1건"]
    assert got["zero"] == ["공간 0건", False, "없음"]
    assert got["enter0"] == [True, None, [[None, "없음"]]]
    assert got["back"] == [[False, False, False], ["wd-filter", []]]


def test_mount_with_initial_value_counts_without_touching_address():
    got = _run(r"""
      boot({nodes: [fbox({value: '대화'}), fzero()]});
      var e = eng(function(){ return {n: 4}; });
      W.win.wdFilter.mount(W.inp, e);
      return [W.out.textContent, W.clr.hidden, W.kbd.hidden, W.urls, W.timers.length, e.calls];
    """)
    assert got == ["이슈 4건", False, True, 0, 0, ["대화"]]


def test_eng_zero_overrides_neighbour_lookup():
    got = _run(r"""
      var mine = fzero('대화가'), near = fzero('이슈가');
      boot({nodes: [fbox(), near, h('div', {}, [mine])]});
      W.win.wdFilter.mount(W.inp, eng(function(){ return {n: 0}; }, {zero: function(){ return mine; }}));
      W.type('q');
      return [mine.hidden, near.hidden, mine.querySelector('[data-wd-fzt]').textContent];
    """)
    assert got == [False, True, "「q」에 맞는 대화가 없다"]


def test_remount_drops_paint_of_boxes_gone_from_the_document():
    """칸을 새로 그려 다시 붙이면(목록 판·시트) 문서에서 빠진 앞 칸의 칠하기는 버린다 — 떨어진 원소를 계속 칠하지 않는다.
    문서에 남은 칸의 칠하기는 그대로 산다(반대 상태)."""
    got = _run(r"""
      var s1 = h('span', {}, ['ab 하나']), s2 = h('span', {}, ['ab 둘']), s3 = h('span', {}, ['ab 셋']);
      var b1 = fbox(), b2 = fbox(), b3 = fbox();
      boot({nodes: [b1, s1, b2, s2], paint: true});
      function put(b, sp){ var i = b.querySelector('[data-wd-filter]');
        W.win.wdFilter.mount(i, eng(function(){ return {n: 1}; }, {names: function(){ return [sp]; }}));
        return function(v){ i.value = v; i.listeners.input.forEach(function(f){ f({}); }); }; }
      var t1 = put(b1, s1), t2 = put(b2, s2);
      t1('ab'); t2('ab');
      var r = {both: W.hl[1].length};
      W.body.children.splice(W.body.children.indexOf(b1), 1); b1.parentElement = null;   // 앞 칸이 문서에서 빠진다
      W.body.add(b3); W.body.add(s3);
      var t3 = put(b3, s3); t3('ab');
      r.after = W.hl[1].length;                     // b1 의 칠하기는 버렸고 b2·b3 몫만 — 2
      return r;
    """)
    assert got == {"both": 2, "after": 2}


def test_loaded_twice_is_one_module():
    got = _run(r"""
      boot({nodes: [fbox()]});
      var first = W.win.wdFilter;
      new Function('window', 'document', 'location', 'history', 'setTimeout', 'clearTimeout', SRC)(W.win, W.doc, {}, {}, null, null);
      return [W.win.wdFilter === first, W.doc.listeners.click.length];
    """)
    assert got == [True, 1]


# 작업 3 — 화면 엔진이 주소에 안 실을 글(eng.url)과 쉬는 시간 건너뛰기(flush)
def test_eng_url_false_keeps_the_address_and_flush_runs_server_now():
    got = _run(r"""
      var a = h('a', {'data-keepq': '', href: '/x?q=old'});
      boot({nodes: [fbox(), a], search: '?view=list'});
      var served = [];
      var api = W.win.wdFilter.mount(W.inp, eng(function(){ return {n: 1}; }, {
        url: function(q){ return q.charAt(0) !== '#'; },
        server: function(q){ served.push(q); return Promise.resolve(); }}));
      W.type('#12'); W.tick();
      var r = {jump: [W.urls, a.getAttribute('href'), served.slice()]};
      W.type('대화');
      var p = api.flush();                       // 쉬는 시간을 기다리지 않고 곧바로 — 남은 타이머는 지운다
      r.flush = [W.url, served.slice(), W.timers.length, typeof p.then];
      await p;
      return r;
    """)
    assert got["jump"] == [0, "/x?q=old", ["#12"]]           # 주소·data-keepq 는 그대로, 서버 맞춤은 엔진이 정한다
    assert got["flush"] == ["/issues?view=list&q=%EB%8C%80%ED%99%94", ["#12", "대화"], 0, "function"]


def test_count_shows_n_of_total_when_filtering_or_on():
    """전체를 아는 칸(`data-wd-total-all`)은 필터가 걸린 동안 「센 것 n/전체건」 — 칩 필터만 켜져도(`on: true`) 글 없이 선다
    (#20485 판단 91). 처음 붙일 때도 그 수를 낸다(주소 `c=1` 로 그린 칸)."""
    got = _run(r"""
      boot({nodes: [fbox({'data-wd-total-all': '106', 'data-unit': '항목'}), fzero()]});
      var res = {n: 14, on: true};
      W.win.wdFilter.mount(W.inp, eng(function(q){ return res; }));
      var r = [W.out.textContent];
      res = {n: 3}; W.type('모델'); r.push(W.out.textContent);
      res = {n: 106}; W.type(''); r.push(W.out.textContent);
      res = {n: 1234, on: true}; W.type(''); r.push(W.out.textContent);
      return r;
    """)
    assert got == ["항목 14/106건", "항목 3/106건", "", "항목 1,234/106건"]


def test_count_without_total_keeps_plain_shape():
    """전체를 모르는 칸은 「센 것 n건」 꼴 그대로 — 칩 필터가 켜지면(`on: true`) 글 없이도 선다. 처음 붙일 때 글이 없으면 손대지 않는다."""
    got = _run(r"""
      boot({nodes: [fbox(), fzero()]});
      var res = {n: 14, on: true};
      W.win.wdFilter.mount(W.inp, eng(function(q){ return res; }));
      var r = [W.out.textContent];
      W.type('a'); r.push(W.out.textContent);
      W.type(''); r.push(W.out.textContent);
      res = {n: 5}; W.type(''); r.push(W.out.textContent);
      return r;
    """)
    assert got == ["", "이슈 14건", "이슈 14건", ""]
