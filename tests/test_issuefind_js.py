"""web/issuefind.js — 이슈 거르기 칸의 행동(이슈 #2344) — node 위 가짜 DOM 으로 실제 스크립트를 돌린다.

이슈 #20007 판 3 부터 칸 일(주소·`data-keepq`·지우기·Esc·수·0건 줄·Enter 의 검색 창)은 공용 모듈(web/filterbox.js)이 하고
issuefind.js 는 이슈 엔진(apply·server·top)이다 — 시험은 실제처럼 모듈을 앞에 함께 싣는다. 나눔 단추는 `data-keepq` 로 고쳐진다.

지키는 것:
- 치고 150ms 쉬면 주소(`replaceState`)·`data-keepq` 자리·몸통 밖 폼의 돌아올 자리에 `q` 를 싣는다.
- 차례별은 flow.js 의 조각 갱신(`window._wfRefresh`)을, 만든 순은 madelist.js 의 몸통 맞춤(`window._mvRefresh`)을 부른다.
  `data-keepq` 를 단 링크·고르기 칸 값·숨은 칸은 다른 쿼리를 두고 `q` 만 고친다(이슈 #2344 판 2).
- Enter: 번호 주소 꼴이면 서버(jump)에 맡기고, 번호를 그대로 친 행이 있으면 그 행, 아니면 맨 위 보이는 행, 맞는 것이 없으면
  검색 창을 그 글로 연다(판단 31·39, r1 점검 문항 17). 치고 바로 누른 Enter 는 걸러진 뒤에 고른다.
"""
import json
import re

import ui
from test_sessionchat_js import _node

_HARNESS = r"""
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); }
function attrs(o){ return function(k){ return Object.prototype.hasOwnProperty.call(o, k) ? o[k] : null; }; }
/* 행 — 서버가 싣는 data-ids·data-title 을 든다. 숨으면(hidden) offsetParent 가 null 이다(진짜 브라우저와 같다) */
function row(id, shown, title, over, extra, sameTab){
  /* 여섯째 인자 — 'same' 층의 `data-same` 값(이 탭의 행이면 'tab', 아니면 '') */
  /* 다섯째 인자 — 글이면 목록 밖 층 이름('same'·'xtab'·'xbody'), 객체면 그 밖의 서버 표식(data-first·data-under …) */
  var layer = typeof extra === 'string' ? extra : null, more = extra && typeof extra === 'object' ? extra : null;
  var a = {'data-key': 'issue-' + id, 'data-ids': String(id), 'data-title': title || ''};
  var lay = layer ? {hidden: false, kind: layer, hasAttribute: function(k){ return k === 'data-' + layer; },
    getAttribute: function(k){ return k !== 'data-' + layer ? null : layer === 'same' ? (sameTab === undefined ? 'tab' : sameTab) : ''; }} : null;   /* 서버 조각의 두 탭 가로지르는 층(`data-same`·`data-xtab`) 안 행 */
  Object.keys(more || {}).forEach(function(k){ a[k] = more[k]; });     /* 그 밖의 서버 표식(data-other·data-under) */
  var r = {hidden: !!over, key: 'issue-' + id,
    getAttribute: function(k){ return Object.prototype.hasOwnProperty.call(a, k) ? a[k] : null; },
    hasAttribute: function(k){ return Object.prototype.hasOwnProperty.call(a, k); },
    closest: function(s){ return lay && s === '[data-same],[data-xtab],[data-xname],[data-xbody],[data-xpart]' ? lay : null; }, layer: lay, matches: function(){ return false; },
    /* 본문 링크 — 서버 그림처럼 href 만 든다. 차례별 본문 링크의 `data-nav-main` 은 `link-main` 표식이 있을 때만(다른 열쇠는 null) */
    querySelectorAll: function(){
      var ln = {getAttribute: function(k){ return k === 'href' ? (a['link-href'] || '/issues/' + id) : k === 'data-nav-main' && 'link-main' in a ? '' : null; },
                closest: function(s){ return lay && s === '[data-xname],[data-xbody]' && layer === 'xbody' ? lay : null; }};
      return [ln];
    }};
  Object.defineProperty(r, 'offsetParent', {get: function(){ return r.hidden || !shown ? null : {}; }});
  return r;
}
function halt(){ return {hidden: false, key: 'halt-A'}; }
function boot(o){
  var W = {timers: [], tid: 0, calls: [], url: null, nav: null, replaced: null, swapped: 0, sw: null, refreshed: 0};
  var clr = {hidden: true, listeners: {}, addEventListener: function(t, f){ this.listeners[t] = f; }};
  var out = {textContent: ''};
  /* 칸 상자(ui.filter_box) — 모듈이 수 자리·지우기 단추를 여기서 찾는다 */
  var box = {querySelector: function(s){ return s === '[data-wd-fclear]' ? clr : s === '[data-wd-fcount]' ? out : null; }};
  var inp = {value: o.value || '', listeners: {},
    getAttribute: attrs({'data-view': o.view, 'data-unit': '이슈',
                         'data-jump': '(?:^#?([0-9]{1,9})\\.([0-9]{1,9})$)|(?:^#([0-9]{1,9})$)'}),
    hasAttribute: function(){ return false; },
    addEventListener: function(t, f){ this.listeners[t] = f; },
    closest: function(s){ return s === '[data-wd-fbox]' ? box : null; }, parentElement: box,
    focus: function(){ W.focused = (W.focused || 0) + 1; }, blur: function(){}, setSelectionRange: function(){}};
  /* 폰의 접히는 찾기 줄(이슈 #20645) — 서버 그림의 `data-wf-fold` 를 o.fold 로 준다(접지 않는 화면은 o.fold 를 안 준다) */
  var fold = o.fold === undefined ? null : {at: {'data-wf-fold': o.fold},
    getAttribute: function(k){ return this.at[k]; }, setAttribute: function(k, v){ this.at[k] = v; }};
  W.fold = fold; W.inp = inp;
  /* 칸 끝의 닫기 단추 누름 */
  W.clickFold = function(){ var t = {closest: function(s){ return s === '[data-wf-fold] [data-wd-fclear],[data-wf-fclose]' ? t : null; }};
    doc.listeners.click({target: t, defaultPrevented: false, button: 0, preventDefault: function(){}}); };
  /* 나눔 단추 — 서버 그림처럼 `data-keepq` 를 단 링크(모듈이 q 를 고친다) */
  var segs = ['/issues', '/issues?view=made'].map(function(b){
    var a = {tagName: 'A', href: b, getAttribute: function(k){ return k === 'data-base' ? b : a.href; }, setAttribute: function(k, v){ a.href = v; }};
    return a;
  });
  var back = {value: '/issues?view=made', closest: function(){ return null; }};
  /* 만든 순 거르기 줄의 글 실은 자리 셋 — 링크, 고르기 칸 값, 날짜로 가기 폼의 숨은 칸 */
  var keepq = [{tagName: 'A', h: '/issues?view=made&state=done&q=old', getAttribute: function(){ return this.h; },
                setAttribute: function(k, v){ this.h = v; }},
               {tagName: 'OPTION', value: '/issues?view=made&archived=1'},
               {tagName: 'INPUT', value: 'old'}];
  function mkRoot(q, rows, halts){
    /* 길잡이 링크 — 서버 그림처럼 아이콘 span(글꼴 리거처 'search')이 먼저, 글 span(data-gt)이 뒤 */
    var at = q ? {'data-q': q} : {}, span = {textContent: q ? '통합 검색에서 더 찾기 — 「' + q + '」' : ''},
        icon = {textContent: 'search'};
    var guideA = {at: {'data-search': '/search?q='}, getAttribute: function(k){ return this.at[k] || null; },
      setAttribute: function(k, v){ this.at[k] = v; }, span: span, icon: icon,
      querySelector: function(s){ return s === '[data-gt]' ? span : s === 'span' ? icon : null; },
      querySelectorAll: function(s){ return s === 'span' ? [icon, span] : s === '[data-gt]' ? [span] : []; }};
    halts = halts || [];
    /* 일 상태 한 줄 자리(`guide` 의 `data-wline`)와 서버가 싣는 `data-works` — 시험이 o.works(JSON 글)·o.wline(서버가 지은 줄)을 준다 */
    var wl = {hidden: true, textContent: '', at: {}, getAttribute: function(k){ return this.at[k] === undefined ? null : this.at[k]; },
              setAttribute: function(k, v){ this.at[k] = v; }};
    if (o.wline) { wl.hidden = false; wl.textContent = o.wline[0]; wl.at['data-wq'] = o.wline[1]; }
    if (o.works) at['data-works'] = o.works;
    W.wl = wl;
    var guides = {hidden: !q, at: {}, getAttribute: function(k){ return this.at[k] === undefined ? null : this.at[k]; },
                  setAttribute: function(k, v){ this.at[k] = v; }, children: [guideA], querySelector: function(s){ return s === 'a[data-sw-q]' ? guideA : null; }};
    /* 0건 줄(ui.filter_zero) — 글 자리(data-wd-fzt)를 모듈이 채운다 */
    var fzt = {textContent: ''};
    var fzero = {hidden: true, fzt: fzt, getAttribute: function(k){ return k === 'data-subj' ? '이슈가' : null; },
      querySelector: function(s){ return s === '[data-wd-fzt]' ? fzt : null; }};
    return {rows: rows, halts: halts, at: at, children: [],
      getAttribute: function(k){ return Object.prototype.hasOwnProperty.call(at, k) ? at[k] : null; },
      setAttribute: function(k, v){ at[k] = v; }, removeAttribute: function(k){ delete at[k]; },
      fzero: fzero, guides: guides, guideA: guideA,
      /* 「받는 중」 줄(이슈 #20685) — 스크립트가 맨 앞에 끼운 html */
      busy: null, insertAdjacentHTML: function(w, h){ var me = this; this.busy = {html: h, remove: function(){ me.busy = null; }}; },
      /* 차례별 길잡이 「끝난 이슈까지 만든 순에서 보기 — n건」의 수 자리(서버가 센 글 data-mq)와 대기 「모두」 줄 */
      mn: {hidden: false, getAttribute: function(k){ return k === 'data-mq' ? q : null; }}, wmore: {hidden: false},
      querySelectorAll: function(s){ return s === '[data-key^="halt-"]' ? halts : s === 'details' ? []
        : s === '[data-wmore]' ? [this.wmore]
        : s === '[data-unsent-box]' ? (this.boxes || [])      /* 보내기 전 묶음(이슈 #20525 판 2) — 시험이 단다 */
        : s === '[data-sfbox],[data-sf]' ? (this.folds || [])      /* 막힘·대기 칸 접이 상자와 단추(이슈 #20361 작업 8) — 시험이 단다 */
        : s === '[data-under-n]' ? (this.undern || [])      /* 막힘 칸 덧말(이슈 #20619) — 시험이 단다 */
        : s === '[data-sfq]' ? (this.folds || []).filter(function(x){ return x.hasAttribute('data-sfq'); }) : rows; },
      querySelector: function(s){
        if (s === '[data-wd-fzero]') return this.fzero;
        if (s === '[data-wline]') return wl;
        if (s === '[data-wf-busy]') return this.busy;
        if (s === '[data-mn]') return this.mn;
        if (s === '[data-guides]') return this.guides;
        if (s === '[data-same] [data-key]') return rows.filter(function(r){ return r.layer && r.layer.kind === 'same'; })[0] || null;
        var m = /issue-(\d+)/.exec(s); return rows.filter(function(r){ return m && r.key === 'issue-' + m[1]; })[0] || null; },
      replaceWith: function(n){ W.root = n; W.swapped++; },
      hasAttribute: function(a){ return Object.prototype.hasOwnProperty.call(at, a); }};
  }
  W.mkRoot = mkRoot;
  W.root = mkRoot(o.rootQ || '', o.rows || [], o.halts);
  W.guide = o.guide ? {getAttribute: function(){ return '/search?q=x'; }} : null;
  var doc = {listeners: {}, body: {appendChild: function(){}}, dispatchEvent: function(){},
    createElement: function(){ return {remove: function(){}, click: function(){ W.nav = this.href; }}; },      /* 링크를 지어 누른다(검색 창의 끝 줄) */
    /* 같은 종류의 듣개가 여럿이면 다 부른다(진짜 문서처럼) */
    addEventListener: function(t, f){ var p = this.listeners[t]; this.listeners[t] = p ? function(e){ p(e); f(e); } : f; },
    querySelector: function(s){
      if (s === '[data-wd-filter]') return inp;
      if (s === '[data-wd-fline][data-wf-fold]') return fold;
      if (s === '[data-pane=list],[data-pane=made]') return W.root;
      if (s === 'a[data-sw-q]') return W.guide;
      return null;
    },
    querySelectorAll: function(s){
      if (s === 'form input[name=back]') return [back];
      if (s === '[data-keepq]') return segs.concat(keepq);
      return [];
    }};
  /* 차례별 갱신 — flow.js refreshList 처럼 늦게 오고(W.respond), 더 새 요청이 나갔으면 옛 응답은 목록을 안 바꾼다.
     받으면 그때 칸의 글로 거른 목록(o.filtered(q))을 끼운다. o.filtered 가 없으면 곧바로 끝나고 목록은 그대로다 */
  var rseq = 0;
  W.pending = [];
  var win = {_mvRefresh: function(){ W.mvRefreshed = (W.mvRefreshed || 0) + 1; return Promise.resolve(); },
    _wfRefresh: function(){
      W.refreshed++;
      if (!o.filtered) return Promise.resolve();
      var n = ++rseq, q = inp.value.trim();
      return new Promise(function(res){
        W.pending.push(function(){
          var node = n === rseq ? W.mkRoot(q, o.filtered(q)) : null;
          if (node && win._wfindKeep(W.root, node)) W.root = node;      /* flow.js 와 같이 갈기 직전에 묻는다(이슈 #20685) */
          res();
        });
      });
    },
    _sw: {open: function(tab, opt){ W.sw = opt.q; }},
    _wfFollow: function(){ W.followed = (W.followed || []).concat([W.root.rows.map(function(x){ return x.hidden; })]); }};
  W.respond = function(){ var p = W.pending; W.pending = []; p.forEach(function(f){ f(); }); };
  W.respondFirst = function(){ var f = W.pending.shift(); if (f) f(); };
  var loc = {pathname: '/issues', search: o.search || '', hash: '', replace: function(u){ W.replaced = u; }};
  Object.defineProperty(loc, 'href', {set: function(u){ W.nav = u; }, get: function(){ return ''; }});
  var hist = {state: null, replaceState: function(s, t, u){ W.url = u; var i = u.indexOf('?'); loc.search = i < 0 ? '' : u.slice(i); }};   /* 진짜 브라우저처럼 주소가 따라간다 */
  function fetch(url){ W.calls.push(url); return Promise.resolve({ok: true, text: function(){ return Promise.resolve(o.reply || 'ROOT'); }}); }
  var store = {};
  var ss = {getItem: function(k){ return store[k] || null; }, setItem: function(k, v){ store[k] = v; }, removeItem: function(k){ delete store[k]; }};
  new Function('window', 'document', 'location', 'history', 'fetch', 'setTimeout', 'clearTimeout', 'sessionStorage', FB + '\n' + SRC)(
    win, doc, loc, hist, fetch,
    function(f){ var id = ++W.tid; W.timers.push({id: id, f: f}); return id; },
    function(id){ W.timers = W.timers.filter(function(t){ return t.id !== id; }); }, ss);
  W.type = function(v){ inp.value = v; inp.listeners.input(); };
  W.enter = function(){ inp.listeners.keydown({key: 'Enter', preventDefault: function(){}}); };
  W.tick = function(){ var t = W.timers; W.timers = []; t.forEach(function(x){ x.f(); }); };
  W.doc = doc;
  W.segs = segs; W.back = back; W.clr = clr; W.out = out; W.store = store; W.keepq = keepq; W.win = win;
  return W;
}
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.ISSUEFIND_JS)}, FB = {json.dumps(ui.FILTERBOX_JS)};\n" + _HARNESS
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e);"
                   " process.exit(3); });")


def test_turn_view_typing_calls_the_flow_refresh():
    got = _run(r"""
      var w = boot({view: 'turn'});
      w.type('ab'); w.tick(); await flush();
      return {refreshed: w.refreshed, calls: w.calls.length, url: w.url};
    """)
    assert got == {"refreshed": 1, "calls": 0, "url": "/issues?q=ab"}


def test_enter_picks_exact_number_then_top_visible_then_search():
    got = _run(r"""
      var r = {};
      var w = boot({view: 'turn', value: '12', rootQ: '12', rows: [row(1200, true), row(12, false)]});
      w.enter(); r.exact = w.nav;
      w = boot({view: 'turn', value: '대화', rootQ: '대화', rows: [row(7, false, '대화 가'), row(8, true, '대화 나')]});
      w.enter(); r.top = w.nav;
      w = boot({view: 'turn', value: '없는말', rootQ: '없는말', rows: []});
      w.enter(); r.none = [w.nav, w.sw];
      w = boot({view: 'made', search: '?view=made', value: '#12', rootQ: '', rows: []});
      w.enter(); r.jump = w.nav;
      return r;
    """)
    assert got == {"exact": "/issues/12", "top": "/issues/8", "none": [None, "없는말"],
                   "jump": "/issues?view=made&q=%2312"}


def test_enter_right_after_typing_waits_for_the_filtered_list():
    """치고 150ms 안에 누른 Enter — 디바운스 타이머를 지우고 한 번만 받으며, 받은(걸러진) 목록에서 고른다. 타이머가 살아 남으면
    두 번째 받기가 나가 첫 응답이 버려지고 걸러지기 전 목록에서 골랐다(리뷰 Important 1)."""
    got = _run(r"""
      var w = boot({view: 'turn', rows: [row(1, true, '머지 큐')],          // 화면에는 맞는 행이 없다(서버만 아는 행)
                    filtered: function(q){ return q === '대화' ? [row(2, true, '대화 면')] : []; }});
      w.type('대화');                                   // 목록은 아직 걸러지지 않았다(data-q 없음, 타이머 대기)
      w.enter(); var early = w.nav;
      w.tick();                                         // 디바운스 타이머가 살아 있으면 여기서 또 받는다
      w.respondFirst(); await flush();                  // 첫 응답이 먼저 온다 — 고르기는 이 뒤에 일어난다
      w.respond(); await flush();
      return {early: early, refreshed: w.refreshed, nav: w.nav};
    """)
    assert got == {"early": None, "refreshed": 1, "nav": "/issues/2"}


def test_enter_does_not_pick_from_a_list_that_is_not_filtered_by_the_text():
    """받기가 목록을 그 글로 바꾸지 못했으면(갱신이 건너뛰었다·실패) 옛 목록에서 고르지 않고 그 글을 실은 쪽으로 간다."""
    got = _run(r"""
      var w = boot({view: 'turn', rows: [row(1, true, '머지 큐')]});   // 갱신이 목록을 안 바꾼다
      w.type('대화'); w.enter(); await flush();
      var r = {turn: w.nav};
      w = boot({view: 'made', search: '?view=made&state=open', rows: [row(1, true, '머지 큐')]});
      w.type('대화'); w.enter(); await flush();
      r.made = w.nav;
      return r;
    """)
    q = "%EB%8C%80%ED%99%94"
    assert got == {"turn": f"/issues?q={q}", "made": f"/issues?view=made&state=open&q={q}"}


def test_jump_forms_are_not_written_to_the_address_or_fetched():
    """`#12`·`1.2`·`r 3` 처럼 번호 주소 꼴은 주소에 싣지도, 몸통을 받지도 않는다 — `/issues?q=%2312` 는 서버가 그 대상으로
    302 해서, 새로 고침·뒤로 가기가 목록이 아니라 상세에 떨어졌다(리뷰 Important 3). Enter 만 서버 바로 가기에 맡긴다."""
    got = _run(r"""
      var r = {};
      var w = boot({view: 'made', search: '?view=made'});
      w.type('#12'); w.tick(); await flush();
      r.made = [w.url, w.mvRefreshed || 0];
      w = boot({view: 'turn'});
      w.type('1.2'); w.tick(); await flush();
      r.turn = [w.url, w.refreshed];
      w.enter(); r.enter = w.nav;
      return r;
    """)
    assert got == {"made": [None, 0], "turn": [None, 0], "enter": "/issues?q=1.2"}


def test_the_jump_card_hides_while_the_text_is_not_the_one_it_was_built_for():
    """「바로 가기」 카드는 서버가 그 글로 지은 후보다 — 「12」 카드가 「123」 을 치는 동안 남으면 다른 번호로 가는 줄이 선다(이슈 #20619)."""
    got = _run(r"""
      var w = boot({view: 'made', search: '?view=made&q=12', value: '12', rootQ: '12', rows: [row(12, true, '머지 큐')]}), seen = [];
      var card = {hidden: false}, was = w.root.querySelector;
      w.root.querySelector = function(s){ return s === '#jump' ? card : was.call(this, s); };
      ['123', '12', ''].forEach(function(t){ w.type(t); seen.push(card.hidden); });
      return seen;
    """)
    assert got == [True, False, True]


def test_typing_filters_the_rows_on_screen_at_once_before_any_fetch():
    """서버 조각은 2~4초 걸린다 — 치는 순간 화면의 행을 같은 규칙(번호 앞자리·제목 낱말 모두, 대소문자 무시)으로 곧바로 거르고
    정지 행·0건 줄·「통합 검색에서 더 찾기」 줄을 켜고 끈다(판단 4, 프로필 10-29). 받기는 그 뒤 디바운스가 낸다."""
    got = _run(r"""
      var rows = [row(1, true, '대화 면 고치기'), row(2, true, '머지 큐 손보기'), row(23, true, '무관한 ABC')];
      var w = boot({view: 'turn', rows: rows, halts: [halt()]}), r = {};
      function snap(){ var R = w.root; return {hid: R.rows.map(function(x){ return x.hidden; }), halt: R.halts[0].hidden,
        lq: R.getAttribute('data-lq'), guide: R.guides.hidden, text: R.guideA.span.textContent,
        href: R.guideA.getAttribute('href'), nomatch: R.fzero.hidden, gline: !!R.guideA.hidden, out: w.out.textContent,
        fetched: w.refreshed + w.calls.length}; }
      w.type('대화'); r.word = snap();
      w.type('2'); r.num = snap();
      w.type('abc 무관'); r.words = snap();
      w.type('없는말'); r.wait = snap();                          // 서버 답이 아직 — 「없다」고 하지 않는다(이슈 #20645)
      w.root.setAttribute('data-q', '없는말'); w.type('없는말'); r.none = snap(); r.noneText = w.root.fzero.fzt.textContent;
      w.type(''); r.clear = snap();
      return r;
    """)
    assert got["word"] == {"hid": [False, True, True], "halt": True, "lq": "대화", "guide": False,
                           "text": "통합 검색에서 더 찾기 — 「대화」", "href": "/search?q=%EB%8C%80%ED%99%94",
                           "nomatch": True, "gline": False, "out": "이슈 1건", "fetched": 0}
    assert got["num"]["hid"] == [True, False, False] and got["num"]["out"] == "이슈 2건"   # 번호 앞자리 2 → #2·#23
    assert got["words"]["hid"] == [True, True, False]
    assert got["wait"]["hid"] == [True, True, True] and got["wait"]["out"] == "이슈 0건+"
    assert got["wait"]["nomatch"] is True and got["wait"]["gline"] is False and got["wait"]["guide"] is False   # 통합 검색으로 가는 줄은 선다
    assert got["none"]["hid"] == [True, True, True] and got["none"]["nomatch"] is False
    assert got["none"]["gline"] is True and got["none"]["out"] == "이슈 0건"   # 0건 줄 단추가 「통합 검색에서 더 찾기」 일을 한다
    assert got["noneText"] == "「없는말」에 맞는 이슈가 없다"
    assert got["clear"]["hid"] == [False, False, False] and got["clear"]["halt"] is False
    assert got["clear"]["guide"] is True and got["clear"]["lq"] is None and got["clear"]["fetched"] == 0
    assert got["clear"]["out"] == "" and got["clear"]["nomatch"] is True


def test_enter_right_after_typing_picks_from_the_rows_filtered_on_screen():
    """서버 결과가 아직 없어도 화면에서 그 글로 거른 행이 있으면 Enter 가 곧바로 그 맨 위 행으로 간다 — 숨긴(안 맞는) 행은
    고르지 않는다."""
    got = _run(r"""
      var w = boot({view: 'turn', rows: [row(1, true, '머지 큐'), row(2, true, '대화 면')]});
      w.type('대화'); w.enter();
      return {nav: w.nav, refreshed: w.refreshed};
    """)
    assert got == {"nav": "/issues/2", "refreshed": 0}


def test_instant_filter_counts_the_visible_tab_rows_and_the_same_number_row():
    """치는 순간 거르기는 보이는 탭 행만 거른다(#20145 판 3, 16절) — 서버 조각의 앞 「번호가 같은 이슈」 층(`data-same`)과 끝
    「다른 탭에서 n」 층(`data-xtab`)은 앞 글의 것이라 글이 바뀌면 숨기고, 그 글로 서버가 받은 조각에서만 선다. 센 수에는
    보이는 「번호가 같은 이슈」 행이 들고(이슈 #20659) 다른 탭 층은 안 든다.
    (「번호가 같은 이슈」 행이 고친 글에도 맞으면 서는 것은 `test_same_number_row_stays_while_the_edited_text_still_matches_it`.)"""
    got = _run(r"""
      var r = {};
      var tab = row(1, true, '머지 큐 손보기'), other = row(2, true, '머지 큐 기술지원', false, 'xtab');
      var same = row(3, true, '셋째 이슈', false, 'same');
      var w = boot({view: 'turn', rows: [same, tab, other]});            // 목록 뿌리는 아직 그 글로 걸러진 적이 없다(옛 조각)
      w.type('머지');
      r.stale = {out: w.out.textContent, tab: tab.hidden, other: other.hidden, otherLayer: other.layer.hidden, same: same.hidden, sameLayer: same.layer.hidden};
      w.type('');
      r.cleared = {other: other.hidden, otherLayer: other.layer.hidden};
      tab = row(1, true, '머지 큐 손보기'); other = row(2, true, '머지 큐 기술지원', false, 'xtab'); same = row(3, true, '셋째 이슈', false, 'same');
      w = boot({view: 'turn', value: '머지', rootQ: '머지', rows: [same, tab, other]});   // 서버가 그 글로 걸러 준 조각
      r.fresh = {out: w.out.textContent, tab: tab.hidden, other: other.hidden, otherLayer: other.layer.hidden, same: same.hidden, sameLayer: same.layer.hidden};
      w.type('머지 큐');                                                  // 글이 더 바뀌면 다시 옛 조각이다 — 서버 조각이 올 때까지 숨는다
      r.next = {out: w.out.textContent, other: other.hidden, otherLayer: other.layer.hidden, same: same.hidden};
      return r;
    """)
    assert got["stale"] == {"out": "이슈 1건", "tab": False, "other": True, "otherLayer": True, "same": True, "sameLayer": True}
    assert got["cleared"] == {"other": True, "otherLayer": True}
    assert got["fresh"] == {"out": "이슈 2건", "tab": False, "other": False, "otherLayer": False, "same": False, "sameLayer": False}
    assert got["next"] == {"out": "이슈 1건", "other": True, "otherLayer": True, "same": True}


def test_zero_tab_rows_with_visible_layer_rows_keep_the_count_but_not_the_zero_line():
    """지금 탭에 맞는 행이 0이어도 「다른 탭에서 n」 층에 보이는 행이 있으면 — 수는 지금 탭 행 그대로
    「이슈 0건」이지만 0건 줄(「…에 맞는 이슈가 없다」)은 켜지 않고 길잡이 「통합 검색에서 더 찾기」 줄도 숨기지 않는다(#20145 판 3 리뷰).
    층에도 보이는 행이 없으면 0건 줄이 선다."""
    got = _run(r"""
      var r = {};
      var tab = row(1, true, '다른 제목'), other = row(2, true, '머지 큐 기술지원', false, 'xtab');
      var w = boot({view: 'turn', value: '머지', rootQ: '머지', rows: [tab, other]});   // 서버가 그 글로 걸러 준 조각
      w.type('머지');
      r.layer = {out: w.out.textContent, zero: w.root.fzero.hidden, other: other.hidden, guide: w.root.guideA.hidden};
      tab = row(1, true, '다른 제목');
      w = boot({view: 'turn', value: '머지', rootQ: '머지', rows: [tab]});
      w.type('머지');
      r.none = {out: w.out.textContent, zero: w.root.fzero.hidden};
      return r;
    """)
    assert got["layer"] == {"out": "이슈 0건", "zero": True, "other": False, "guide": False}
    assert got["none"] == {"out": "이슈 0건", "zero": False}


def test_same_number_row_stays_while_the_edited_text_still_matches_it():
    """번호로 거른 뒤 글을 고치면 — 「번호가 같은 이슈」 층(`data-same`)의 행은 서버 조각이 올 때까지도 고친 글에 맞으면 선다(서버도 그
    행을 어딘가에 싣는다 — 번호 앞자리·제목 낱말이 맞으니까). 안 맞으면 숨는다. 이 탭의 행이면 수에도 든다(이슈 #20659). 다른
    탭·조수·기술지원 행(`data-same` 값이 비었다)은 새 조각에서 수 밖의 층으로 가니, 그 글로 받은 조각에서만 센다.
    「다른 탭에서 n」 층은 머리의 n 이 옛 글의 수라 그대로 숨는다."""
    got = _run(r"""
      var r = {};
      var tab = row(3, true, '비슷한 제목'), same = row(12, true, '사슬 표시 이슈', false, 'same'), x = row(125, true, '다른 탭', false, 'xtab');
      var w = boot({view: 'turn', value: '12', rootQ: '12', rows: [same, tab, x]});   // 서버가 '12' 로 걸러 준 조각
      w.type('1');
      r.prefix = {out: w.out.textContent, same: same.hidden, sameLayer: same.layer.hidden, x: x.hidden};
      w.type('12 사슬');
      r.word = {same: same.hidden, sameLayer: same.layer.hidden};
      w.type('13');
      r.off = {out: w.out.textContent, same: same.hidden, sameLayer: same.layer.hidden, zero: w.root.fzero.hidden};
      same = row(12, true, '조수 창 이슈', false, 'same', '');
      w = boot({view: 'turn', value: '12', rootQ: '12', rows: [same]});   // 이 탭의 행이 아니다
      w.type('12'); r.away = {out: w.out.textContent, zero: w.root.fzero.hidden};
      w.type('1'); r.awayPrefix = {out: w.out.textContent, same: same.hidden};
      return r;
    """)
    assert got["away"] == {"out": "이슈 1건", "zero": True}
    assert got["awayPrefix"] == {"out": "이슈 0건+", "same": False}
    assert got["prefix"] == {"out": "이슈 1건", "same": False, "sameLayer": False, "x": True}   # 탭 행 3 은 '1' 에 안 맞는다
    assert got["word"] == {"same": False, "sameLayer": False}
    assert got["off"] == {"out": "이슈 0건+", "same": True, "sameLayer": True, "zero": True}   # 서버 답이 오기 전이라 0건 줄은 아직이다(이슈 #20645)


def test_reapply_after_a_swap_hides_layers_of_an_older_text_and_keeps_current_ones():
    """조각 갱신(flow.js)이 앞 글('abc')의 조각을 갈아 끼웠는데 칸은 벌써 'abcd' 다 — 갈아 낀 뒤 부르는 `_wfindApply` 가 그 조각의
    두 탭 층(뿌리 `data-q` 가 지금 글이 아님)을 숨긴다. 글이 같으면('abc') 층은 선다. 글이 비어도 돈다(층만 숨기고 행은 다시 편다)."""
    got = _run(r"""
      function made(q){ var t = row(1, true, 'abc 가'), s = row(3, true, 'abc 3', false, 'same'), x = row(2, true, 'abc 나', false, 'xtab');
        return {t: t, s: s, x: x, root: w.mkRoot(q, [s, t, x])}; }
      var w = boot({view: 'turn', value: 'abcd'}), r = {}, m = made('abc');
      w.root = m.root; w.win._wfindApply();                      // 글은 'abcd', 갈아 낀 조각은 'abc' 의 것
      r.older = {same: m.s.layer.hidden, xtab: m.x.layer.hidden, sameRow: m.s.hidden, tab: m.t.hidden};
      w = boot({view: 'turn', value: 'abc'}); m = made('abc');
      w.root = m.root; w.win._wfindApply();
      r.same = {same: m.s.layer.hidden, xtab: m.x.layer.hidden, tab: m.t.hidden};
      w = boot({view: 'turn', value: ''}); m = made('abc');
      w.root = m.root; w.win._wfindApply();
      r.empty = {same: m.s.layer.hidden, xtab: m.x.layer.hidden, tab: m.t.hidden, lq: m.root.getAttribute('data-lq')};
      return r;
    """)
    assert got["older"] == {"same": True, "xtab": True, "sameRow": True, "tab": True}   # 'abcd' 에 'abc 가' 는 안 맞는다
    assert got["same"] == {"same": False, "xtab": False, "tab": False}
    assert got["empty"] == {"same": True, "xtab": True, "tab": False, "lq": None}


def test_enter_goes_to_the_same_number_layer_row_when_the_server_fragment_has_one():
    """번호를 친 Enter — 서버 조각에 「번호가 같은 이슈」 층(`data-same`)이 있으면 그 행으로 간다(`topIssue`, 판단 28). 사슬 행은
    표시 이슈 번호가 친 번호와 달라 `data-key` 정확 일치로는 못 찾고, 층 앞이 아닌 행이 앞에 서 있어도 층이 이긴다."""
    got = _run(r"""
      var tab = row(3, true, '12 와 비슷한 제목'), same = row(15, true, '사슬 표시 이슈', false, 'same');   // 15 는 12 를 구성원으로 든 사슬
      var w = boot({view: 'turn', value: '12', rootQ: '12', rows: [tab, same]});
      w.enter();
      var r = {nav: w.nav};
      w = boot({view: 'turn', value: '12', rootQ: '12', rows: [row(3, true, '12 와 비슷한 제목')]});    // 층이 없으면 맨 위 보이는 행
      w.enter(); r.plain = w.nav;
      return r;
    """)
    assert got == {"nav": "/issues/15", "plain": "/issues/3"}


def test_local_filter_rewrites_the_one_guide_line_after_a_server_filtered_list():
    """서버가 「이슈 화면」으로 거른 목록 위에서 글을 바꿔 치면 길잡이 줄은 하나이고 지금 글을 그대로(대소문자도) 말한다 —
    아이콘 span 에 글을 써 넣어 아이콘 글꼴로 커다란 「…ZZ」 줄과 옛 글 줄이 나란히 섰다(사본 콘솔 실측, 리뷰)."""
    got = _run(r"""
      var w = boot({view: 'turn', rootQ: '이슈 화면', rows: [row(1, true, '이슈 화면 찾기')]});
      w.type('없을법한낱말zz');
      var a = w.root.guideA;
      return {icon: a.icon.textContent, text: a.span.textContent, q: a.getAttribute('data-sw-q'),
              href: a.getAttribute('href'), nomatch: w.root.fzero.hidden};
    """)
    assert got == {"icon": "search", "text": "통합 검색에서 더 찾기 — 「없을법한낱말zz」", "q": "없을법한낱말zz",
                   "href": "/search?q=%EC%97%86%EC%9D%84%EB%B2%95%ED%95%9C%EB%82%B1%EB%A7%90zz", "nomatch": True}



def test_typing_asks_the_flow_panel_to_follow_after_filtering_the_rows_on_screen():
    """화면 거르기가 행을 숨긴 **뒤에** flow.js 의 `window._wfFollow` 를 부른다 — 고른 행이 숨었으면 상세 칸이 곧바로 따라온다
    (이슈 #2368). 번호 주소 꼴은 목록을 안 거르니 부르지 않는다."""
    got = _run(r"""
      var rows = [row(1, true, '대화 면 고치기'), row(2, true, '머지 큐 손보기')];
      var w = boot({view: 'turn', rows: rows});
      w.type('머지'); w.type('#12');
      return w.followed;
    """)
    assert got == [[True, False]]


def test_made_view_typing_calls_the_made_refresh_and_keeps_other_queries():
    """만든 순(이슈 #2344 판 2) — 치고 쉬면 madelist.js 의 몸통 맞춤을 부르고(직접 받지 않는다), 주소와 `data-keepq` 자리는 다른
    쿼리(상태·보관)를 둔 채 `q` 만 고친다. 덧붙인 행에 화면 거르기를 다시 거는 손잡이(`_wfindApply`)를 낸다."""
    got = _run(r"""
      var w = boot({view: 'made', search: '?view=made&state=done'});
      w.type('대화'); var before = w.mvRefreshed || 0;
      w.tick(); await flush();
      return {before: before, mv: w.mvRefreshed || 0, wf: w.refreshed, calls: w.calls.length, url: w.url,
              segs: w.segs.map(function(a){ return a.href; }), back: w.back.value, clr: w.clr.hidden,
              keep: [w.keepq[0].h, w.keepq[1].value, w.keepq[2].value], apply: typeof w.win._wfindApply};
    """)
    q = "%EB%8C%80%ED%99%94"
    assert got == {"before": 0, "mv": 1, "wf": 0, "calls": 0, "url": f"/issues?view=made&state=done&q={q}",     # 150ms 쉬기 전에는 안 받는다
                   "segs": [f"/issues?q={q}", f"/issues?view=made&q={q}"], "back": f"/issues?view=made&q={q}", "clr": False,
                   "keep": [f"/issues?view=made&state=done&q={q}", f"/issues?view=made&archived=1&q={q}", "대화"],
                   "apply": "function"}


def test_made_view_jump_form_is_not_fetched():
    got = _run(r"""
      var w = boot({view: 'made', search: '?view=made'});
      w.type('#12'); w.tick(); await flush();
      var r = {url: w.url, mv: w.mvRefreshed || 0};
      w.enter(); r.enter = w.nav;
      return r;
    """)
    assert got == {"url": None, "mv": 0, "enter": "/issues?view=made&q=%2312"}


def test_turn_filter_on_screen_hides_the_stale_made_count_and_the_wait_more_line():
    """판단 7·41·40 — 화면 거르기는 「끝난 이슈까지 만든 순에서 보기」의 n 을 못 센다. 서버가 센 글(`data-mq`)과 지금 글이 다르면
    수 자리를 숨기고(서버 맞춤이 채운다) 같으면 보인다. 거르는 동안 대기 「모두」 줄은 숨고 맞는 행만 선다. 글을 지우면 행과
    줄이 다 돌아온다 — 20건 뒤 행도 접이 「n건 더」 안에 있을 뿐 행 자체는 숨지 않는다(이슈 #20681)."""
    got = _run(r"""
      var rows = [row(1, true, '대화 가'), row(2, true, '대화 나'), row(3, true, '머지')];
      var w = boot({view: 'turn', rows: rows, rootQ: '대화'}), r = {};
      function snap(){ var R = w.root; return {hid: R.rows.map(function(x){ return x.hidden; }), mn: R.mn.hidden,
        wmore: R.wmore.hidden}; }
      w.type('대화'); r.same = snap();
      w.type('대화 나'); r.other = snap();
      w.type(''); r.clear = snap();
      return r;
    """)
    assert got["same"] == {"hid": [False, False, True], "mn": False, "wmore": True}
    assert got["other"] == {"hid": [True, False, True], "mn": True, "wmore": True}
    assert got["clear"] == {"hid": [False, False, False], "mn": True, "wmore": False}


def test_count_uses_server_total_for_the_same_text_else_screen_count_plus():
    """판단 45 — 더 받는 목록(만든 순)의 칸 안 수는 서버 몸통 뿌리의 `data-wd-total`(그 글로 센 전체 수)을 그 뿌리의
    `data-q` 가 지금 글과 같을 때만 쓰고, 아니면 화면 수 + 「+」. 차례별은 화면 수 그대로다. 만든 순도 그 글의 0건이면 0건 줄을
    켜고(판단 29), 뿌리에 `data-wd-nozero`(「내 요청」 칩을 못 읽은 몸통)가 서면 켜지 않는다."""
    got = _run(r"""
      var r = {};
      var w = boot({view: 'made', rootQ: '대화', rows: [row(1, true, '대화 가')]});
      w.root.setAttribute('data-wd-total', '240');
      w.type('대화'); r.same = w.out.textContent;
      w.type('대화 가'); r.other = w.out.textContent;
      w = boot({view: 'made', rootQ: '없는', rows: []});
      w.root.setAttribute('data-wd-total', '0');
      w.type('없는'); r.made0 = [w.out.textContent, w.root.fzero.hidden];
      w = boot({view: 'made', rootQ: '끝난', rows: []});
      w.root.setAttribute('data-wd-total', '0'); w.root.setAttribute('data-wd-nozero', '');
      w.type('끝난'); r.madeNo = [w.out.textContent, w.root.fzero.hidden];
      w = boot({view: 'turn', rows: [row(1, true, '대화 가'), row(2, true, '대화 나')]});
      w.type('대화'); r.turn = w.out.textContent;
      return r;
    """)
    assert got == {"same": "이슈 240건", "other": "이슈 1건+", "made0": ["이슈 0건", False], "madeNo": ["이슈 0건", True],
                   "turn": "이슈 2건"}


def test_names_are_the_name_spots_of_the_rows_left_on_screen():
    """칠하기 자리(이슈 #20007 판 3) — 이슈 엔진의 `names` 는 걸려 남은(숨지 않은) 행 안 `[data-wd-name]` 만 돌려준다. 모듈이 그
    원소의 글에서 걸린 낱말을 `wd-filter`(--mark-bg)로 칠한다. 숨은 행의 이름은 칠하지 않는다."""
    spy = "\nvar _m = window.wdFilter.mount; window.wdFilter.mount = function(i, e){ window._eng = e; return _m(i, e); };"
    got = _node(f"var SRC = {json.dumps(ui.ISSUEFIND_JS)}, FB = {json.dumps(ui.FILTERBOX_JS + spy)};\n" + _HARNESS + r"""
      (async function(){
        var rows = [row(1, true, '대화 면 고치기'), row(2, true, '머지 큐 손보기'), row(3, true, '대화 목록')];
        rows.forEach(function(x, i){ x.nm = {id: i + 1};
          x.querySelectorAll = function(s){ return s === '[data-wd-name]' ? [x.nm] : []; }; });
        var w = boot({view: 'turn', rows: rows}), r = {};
        w.type('대화');
        r.word = w.win._eng.names().map(function(e){ return e.id; });
        w.type('');
        r.clear = w.win._eng.names().map(function(e){ return e.id; });
        return r;
      })().then(function(r){ console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e); process.exit(3); });""")
    assert got == {"word": [1, 3], "clear": [1, 2, 3]}


def test_names_add_the_first_fragment_when_the_box_holds_the_first_number():
    """판단 46·58 — 칸 글이 행이 든 일의 처음 이슈 번호(`data-first`, 글자 그대로 같을 때 — 앞 `#` 있어도)면 구성원 행 꼬리 값 「처음 이슈 #N」
    (`.wf-v[data-v="first"]`, 이슈 #20284)도 칠할 자리다. 처음 이슈 행 자신의 값·앞자리만 맞는 번호·앞 0 붙은 번호·구성원 번호에는 안 더한다."""
    import flow_view
    work = {"first": 20059, "first_state": "done", "first_closed": "", "end": None, "blocking": [20134],
            "left": [], "size": 3, "start": ""}
    member = dict(flow_view.tail_values({"iid": 20134, "work": work, "bucket": "wait"}))["first"]
    assert member == "처음 이슈 #20059"                                    # 칠하기가 고르는 머리(`FIRST_FRAG`)와 서버 글이 같다
    assert "first" not in dict(flow_view.tail_values({"iid": 20059, "work": work, "bucket": "wait"}))   # 처음 이슈 행엔 그 값이 없다
    spy = "\nvar _m = window.wdFilter.mount; window.wdFilter.mount = function(i, e){ window._eng = e; return _m(i, e); };"
    got = _node(f"var SRC = {json.dumps(ui.ISSUEFIND_JS)}, FB = {json.dumps(ui.FILTERBOX_JS + spy)};\n"
                f"var FRAG = {json.dumps(member, ensure_ascii=False)};\n" + _HARNESS + r"""
      (async function(){
        var rows = [row(20059, true, '처음', false, {'data-first': '20059'}), row(20134, true, '막는 것', false, {'data-first': '20059'}),
                    row(7, true, '혼자 20059 아님')];
        var frags = ['', FRAG, ''];
        rows.forEach(function(x, i){ x.nm = {id: 'n' + x.key}; x.wk = {id: 'w' + x.key, textContent: frags[i]};
          x.querySelectorAll = function(s){ return s === '[data-wd-name]' ? [x.nm] : s === '.wf-v[data-v="first"]' && x.wk.textContent ? [x.wk] : []; }; });
        var w = boot({view: 'turn', rows: rows}), r = {};
        function ids(q){ return w.win._eng.names(q).map(function(e){ return e.id; }); }
        w.type('20059'); r.first = ids('20059'); r.hash = ids('#20059');
        r.prefix = ids('2005'); r.zero = ids('020059'); r.member = ids('20134'); r.none = ids('');
        return r;
      })().then(function(r){ console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e); process.exit(3); });""")
    assert got["first"] == ["nissue-20059", "nissue-20134", "wissue-20134", "nissue-7"]
    assert got["hash"] == got["first"]
    assert "wissue-20134" not in got["prefix"] + got["zero"] + got["member"] + got["none"]
    assert "wissue-20059" not in got["first"]                              # 처음 이슈 행 제 조각은 칠할 자리가 아니다(제 번호는 제목 칸)


def test_bucket_recount_skips_the_row_below_its_blocker():
    """이슈 #20619 — 막는 이슈 밑 줄(`data-under`)은 거르는 동안 보여도 묶음 수에 안 든다(서버 `flow_view.bucket_counts` 와 같은 셈).
    결정 칸이 세는 행(`data-other`)도 그대로 빠진다. 글을 지우면 서버가 센 처음 값으로 돌아간다."""
    got = _run(r"""
      var rows = [row(7, true, '처음 일 닫힘', false, {'data-under': ''}), row(8, true, '처음 일 막는 것'),
                  row(9, true, '처음 일 결정', false, {'data-other': ''}), row(10, true, '무관')];
      var w = boot({view: 'turn', rows: rows}), r = {};
      var pill = {textContent: '2', at: {}, hasAttribute: function(k){ return k in this.at; },
                  getAttribute: function(k){ return this.at[k]; }, setAttribute: function(k, v){ this.at[k] = v; }};
      var sec = {tagName: 'SECTION', hidden: false, hasAttribute: function(){ return false; },
                 querySelectorAll: function(s){ return s === '[data-title]' ? rows : []; },
                 querySelector: function(s){ return s === 'h2 .pill' ? pill : null; }};
      w.root.children = [sec];
      w.type('처음 일'); r.typed = {pill: pill.textContent, hid: rows.map(function(x){ return x.hidden; }), sec: sec.hidden};
      w.type(''); r.clear = pill.textContent;
      return r;
    """)
    assert got["typed"] == {"pill": "1", "hid": [False, False, False, True], "sec": False}     # 셋이 보이고 #8 하나만 센다
    assert got["clear"] == "2"


# ── 거르기 칸 처음 번호 맞춤과 일 상태 한 줄(이슈 #20134 판단 46·56) ─────────────────────────────────────────────────

_BRIEF = {"first": 20059, "first_state": "done", "first_closed": "2026-12-10T09:00:00", "start": "2026-12-09T10:00:00", "end": None,
          "blocking": [20134], "left": [20150], "size": 6, "ids": [20059, 20134, 20150, 20151, 20152, 20153], "blocks": False}


def _works(b=_BRIEF):
    import flow_view as fv
    attr, _line = fv.work_filter("", [b])
    import html
    import re
    return html.unescape(re.search(r"data-works='([^']*)'", attr).group(1))


def test_first_number_filters_the_whole_work_and_the_line_matches_the_server():
    import workspan
    got = _run(r"""
      var rows = [row(20059, true, '처음', false, {'data-first': '20059'}), row(20134, true, '막는 것', false, {'data-first': '20059'}),
                  row(20150, true, '남겨 둠', false, {'data-first': '20059'}), row(7, true, '혼자')];
      var w = boot({view: 'turn', rows: rows, works: %s});
      var r = {};
      w.type('20059'); r.hidden = rows.map(function(x){ return x.hidden; }); r.line = [w.wl.textContent, w.wl.hidden];
      w.type('2005'); r.prefix = [rows.map(function(x){ return x.hidden; }), w.wl.hidden];   // 앞자리 — 처음 번호 맞춤도 한 줄도 없다
      w.type('20134'); r.member = [rows.map(function(x){ return x.hidden; }), w.wl.hidden];  // 구성원 번호 — 한 줄이 안 선다
      w.type('20059 막는'); r.words = [rows.map(function(x){ return x.hidden; }), w.wl.hidden];
      w.type(''); r.clear = [rows.map(function(x){ return x.hidden; }), w.wl.hidden];
      return r;
    """ % json.dumps(_works(), ensure_ascii=False))
    assert got["hidden"] == [False, False, False, True]
    assert got["line"] == [workspan.filter_line(_BRIEF, 3), False]        # 서버 글과 한 글자도 다르지 않다
    assert got["prefix"] == [[False, True, True, True], True]              # 2005 는 20059 행만(번호 앞자리) — 구성원을 끌고 오지 않는다
    assert got["member"] == [[True, False, True, True], True]              # 20134 는 제 행만 — 처음 이슈 행도 한 줄도 없다
    assert got["words"][1] is True                                         # 낱말이 둘이면 한 줄은 안 선다
    assert got["clear"] == [[False, False, False, False], True]


def test_server_line_for_a_work_with_no_listed_row_stays_until_the_text_changes():
    """목록에 그 일의 행이 하나도 없으면 `data-works` 에 없다 — 서버가 지은 줄(`data-wq` 가 지금 글)을 그 글인 동안만 둔다."""
    got = _run(r"""
      var w = boot({view: 'turn', value: '20093', rootQ: '20093', rows: [], wline: ['#20093 · 일 끝남 12-10 09:59 · 이 일 5건 가운데 목록에 0건', '20093']});
      var r = {};
      w.type('20093'); r.same = [w.wl.textContent, w.wl.hidden];
      w.type('200931'); r.other = [w.wl.textContent, w.wl.hidden];
      return r;
    """)
    assert got["same"] == ["#20093 · 일 끝남 12-10 09:59 · 이 일 5건 가운데 목록에 0건", False]
    assert got["other"] == ["", True]


def test_hash_first_number_filters_and_shows_the_line_but_other_hash_numbers_stay_jumps():
    """판단 46 「앞 `#` 있어도」 — `#N` 의 N 이 목록 행의 `data-first` 와 같으면 화면이 그 일을 거르고 한 줄을 낸다(맨 숫자 N 과 같은 글).
    그 밖의 `#번호`(구성원 번호·목록에 없는 번호)는 지금처럼 목록을 그대로 두는 번호 바로 가기다. Enter 는 어느 쪽이든 번호 바로 가기."""
    import workspan
    got = _run(r"""
      function mk(){
        var rows = [row(20059, true, '처음', false, {'data-first': '20059'}), row(20134, true, '막는 것', false, {'data-first': '20059'}),
                    row(20150, true, '남겨 둠', false, {'data-first': '20059'}), row(7, true, '혼자')];
        return {rows: rows, w: boot({view: 'turn', rows: rows, works: %s})};
      }
      function hid(m){ return m.rows.map(function(x){ return x.hidden; }); }
      var r = {}, m = mk();
      m.w.type('#20059'); r.first = [hid(m), m.w.wl.textContent, m.w.wl.hidden];
      m.w.tick(); await flush();
      r.first_after_tick = [m.w.calls.length, m.w.refreshed, m.w.url];          // 서버 맞춤·주소 싣기는 번호 바로 가기 그대로(없다)
      m.w.enter(); r.first_enter = m.w.nav;
      m = mk(); m.w.type('20059'); r.bare = m.w.wl.textContent;
      m = mk(); m.w.type('#20134'); r.member = [hid(m), m.w.wl.hidden];          // 구성원 번호 — 순수 바로 가기
      m.w.enter(); r.member_enter = m.w.nav;
      m = mk(); m.w.type('#99999'); r.none = [hid(m), m.w.wl.hidden];            // 목록에 없는 번호
      return r;
    """ % json.dumps(_works(), ensure_ascii=False))
    line = workspan.filter_line(_BRIEF, 3)
    assert got["first"] == [[False, False, False, True], line, False]
    assert got["bare"] == line
    assert got["first_after_tick"] == [0, 0, None]
    assert got["first_enter"] == "/issues?q=%2320059"
    assert got["member"] == [[False, False, False, False], True] and got["member_enter"] == "/issues?q=%2320134"
    assert got["none"] == [[False, False, False, False], True]


# ── 거를 때 접이·나눔 칸 펴기와 진행 알약(이슈 #20361 작업 8) ──────────────────────────────────────────────────────────
_FOLD_EL = r"""
function fel(at, hidden){
  var a = Object.assign({}, at);
  return {hidden: !!hidden, at: a, hasAttribute: function(k){ return k in a; }, getAttribute: function(k){ return k in a ? a[k] : null; },
          setAttribute: function(k, v){ a[k] = String(v); }, removeAttribute: function(k){ delete a[k]; }};
}
function section(rows, pill){
  return {tagName: 'SECTION', hidden: false, hasAttribute: function(){ return false; },
          querySelectorAll: function(s){ return s === '[data-title]' ? rows : []; },
          querySelector: function(s){ return s === 'h2 .pill' ? pill : null; }};
}
function pillEl(t){ return {textContent: t, at: {}, hasAttribute: function(k){ return k in this.at; },
  getAttribute: function(k){ return this.at[k]; }, setAttribute: function(k, v){ this.at[k] = v; }}; }
"""


def _run_f(scenario):
    return _run(_FOLD_EL + scenario)


def test_typing_opens_closed_fold_boxes_and_clearing_restores_through_wffolds():
    """접힌 `data-sfbox` 안 맞는 행 → 거르는 동안 상자가 보이고 접이 단추는 숨는다. 글을 지우면 처음 `hidden`
    으로 돌리고, 서버가 편 채 그린 `data-sfq` 를 떼고 `_wfFolds` 를 부른다(기억은 그쪽 몫 — 이 파일은 localStorage 를 안 건드린다)."""
    got = _run_f(r"""
      var rows = [row(7, true, '막힘 abc'), row(8, true, '대기 abc'), row(9, true, '무관')];
      var box = fel({'data-sfbox': ''}, true), btn = fel({'data-sf': 'block', 'data-sfq': ''}), open = fel({'data-sfbox': ''}, false);
      var w = boot({view: 'turn', rows: rows}), r = {}, folds = [];
      w.root.folds = [box, btn, open];
      w.win._wfFolds = function(root){ folds.push([root === w.root, btn.hasAttribute('data-sfq')]); };
      w.type('abc');
      r.typed = {box: box.hidden, btn: btn.hidden, open: open.hidden, folds: folds.length, sf0: box.at['data-sf0'], open0: open.at['data-sf0']};
      w.type('abcd');                                      // 계속 치는 동안은 처음 값을 덮어쓰지 않는다
      r.typedAgain = [box.at['data-sf0'], folds.length];
      w.type('');
      r.clear = {box: box.hidden, btn: btn.hidden, open: open.hidden, sfq: btn.hasAttribute('data-sfq'),
                 sf0: box.hasAttribute('data-sf0'), folds: folds};
      return r;
    """)
    assert got["typed"] == {"box": False, "btn": True, "open": False, "folds": 0, "sf0": "1", "open0": "0"}
    assert got["typedAgain"] == ["1", 0]
    assert got["clear"] == {"box": True, "btn": False, "open": False, "sfq": False, "sf0": False, "folds": [[True, False]]}


def test_block_head_more_note_hides_until_the_server_counts_it():
    """막힘 칸 덧말 「막는 이슈 밑에 n건 더」의 n 은 서버가 센 수다 — 치는 동안은 숨고, 그 글로 거른 목록이 오거나 글을 지우면 다시 선다."""
    got = _run_f(r"""
      var w = boot({view: 'turn', rows: [row(7, true, 'abc')], rootQ: 'abc'}), note = fel({}), r = [];
      w.root.undern = [note];
      w.type('abc'); r.push(note.hidden);
      w.type('ab'); r.push(note.hidden);
      w.type(''); r.push(note.hidden);
      return r;
    """)
    assert got == [False, True, False]


def test_section_pills_match_the_server_counts_in_every_layout():
    """치는 순간의 칸 수가 서버가 그 글로 센 수(`flow_view.bucket_counts`)와 같다 — 서버가 그린 목록의 행 표식(`data-other`·`data-under`·`data-pin-iid`)을
    그대로 넣고, 모든 행에 맞는 글과 몇 행에만 맞는 글로 잰다."""
    import flow_view as fv
    from test_flow_view import NOW, _layout_rows, _slot, _slot_ids
    rows = _layout_rows()
    for r in rows:
        r["title"] = "가지 하나" if r["iid"] in (1, 21, 5, 22, 9, 12, 24, 27) else "나무 둘"
    for lay in fv.LAYOUTS:
        for q in ("하나", "가지 하나", "나무"):
            h = fv.render_list(rows, token="T", now=NOW, layout=lay)
            secs = []
            for sid in _slot_ids(h):
                divs = re.findall(r'<div class="wf-row([^>]*data-key="issue-(\d+)"[^>]*)>', _slot(h, sid))
                secs.append([sid, [[int(n), re.search(r'data-title="([^"]*)"', a).group(1),
                                    {k: "" for k in ("data-other", "data-under", "data-pin-iid") if f" {k}" in a}] for a, n in divs]])
            got = _run_f("var SECS = " + json.dumps(secs) + ", Q = " + json.dumps(q) + r""";
              var all = [], pills = {}, secs = SECS.map(function(s){
                var rs = s[1].map(function(x){ return row(x[0], true, x[1], false, x[2]); }), p = pills[s[0]] = pillEl('0');
                all = all.concat(rs);
                return {tagName: 'SECTION', hidden: false, hasAttribute: function(){ return false; },
                  querySelectorAll: function(q){ return q === '[data-title]' ? rs : []; }, querySelector: function(q){ return q === 'h2 .pill' ? p : null; }};
              });
              var w = boot({view: 'turn', rows: all}), r = {};
              w.root.children = secs; w.type(Q);
              Object.keys(pills).forEach(function(k){ r[k] = +pills[k].textContent; });
              return r;
            """)
            want = fv.bucket_counts([r for r in rows if q in r["title"]], filtering=True, layout=lay)
            assert {("done" if k == "unseen" else k): v for k, v in got.items()} == {k: want[k] for k in want if k in got or k == "done"}, (lay, q)
            assert not any(v for k, v in want.items() if k not in got and k != "done")


def test_body_layer_rows_show_only_for_the_server_text_and_are_not_counted():
    got = _run(r"""
      var tab = row(1, true, '다른 제목'), b = row(7, true, '본문 이슈', false, 'xbody');
      var w = boot({view: 'made', value: '잘린다', rootQ: '잘린다', rows: [tab, b]});
      w.root.at['data-wd-total'] = '0';
      w.type('잘린다');
      var r = {out: w.out.textContent, zero: w.root.fzero.hidden, b: b.hidden};
      w.type('잘린다 더');
      r.changed = {b: b.hidden, lay: b.layer.hidden};
      return r;
    """)
    assert got == {"out": "이슈 0건", "zero": True, "b": False, "changed": {"b": True, "lay": True}}


def test_near_layer_total_is_added_to_the_count_only_for_the_server_text():
    """제목 층(`data-xname`, 이슈 #20645)의 전체 수는 칸 안 수에 든다 — 만든 순은 표의 전체 수에 더한다. 글이 바뀌면 빠진다."""
    got = _run(r"""
      function near(w){
        var qs = w.root.querySelector, sec = {hidden: false, getAttribute: function(k){ return k === 'data-xname' ? '25' : null; }};
        w.root.querySelector = function(s){ return s === '[data-xname]' ? sec : qs.call(w.root, s); };
        return sec;
      }
      var r = {};
      ['turn', 'made'].forEach(function(v){
        var w = boot({view: v, value: '필터', rootQ: '필터', rows: [row(1, true, '필터 칸')]});
        if (v === 'made') w.root.at['data-wd-total'] = '3';
        near(w); w.type('필터'); r[v] = w.out.textContent;
        w.type('필터 칸'); r[v + '2'] = w.out.textContent;
      });
      return r;
    """)
    assert got == {"turn": "이슈 26건", "turn2": "이슈 1건", "made": "이슈 28건", "made2": "이슈 1건+"}


def test_said_row_kept_for_the_server_text_and_filtered_by_its_line_while_typing():
    got = _run(r"""
      var s = row(1, true, '필터 칸', false, {'data-said': '폰에서 칩이 잘린다!'});
      var w = boot({view: 'turn', value: '필터 손', rootQ: '필터 손', rows: [s]});   // 서버가 내 글 전체로 맞춘 행
      w.type('필터 손'); var r = {fresh: s.hidden};
      w.type('필터 잘린다'); r.line = s.hidden;
      w.type('필터 없는말'); r.off = s.hidden;
      return r;
    """)
    assert got == {"fresh": False, "line": False, "off": True}


def test_enter_goes_to_the_first_body_row_when_no_list_row_is_visible():
    got = _run(r"""
      var b = row(7, true, '본문 이슈', false, 'xbody');
      var w = boot({view: 'turn', value: '잘린다', rootQ: '잘린다', rows: [b]});
      w.type('잘린다'); w.enter();
      return {nav: w.nav, sw: w.sw};
    """)
    assert got == {"nav": "/issues/7", "sw": None}            # 같은 꼴: test_enter_goes_to_the_same_number_layer_row_…


def test_enter_goes_to_a_talk_href_of_the_first_body_row():
    got = _run(r"""
      var b = row(7, true, '본문 이슈', false, {'link-href': '/issues/7/talk'});
      var lay = {hidden: false, kind: 'xbody', hasAttribute: function(k){ return k === 'data-xbody'; }};
      b.layer = lay; b.closest = function(s){ return s === '[data-same],[data-xtab],[data-xname],[data-xbody],[data-xpart]' ? lay : null; };
      b.querySelectorAll = function(){ return [{getAttribute: function(k){ return k === 'href' ? '/issues/7/talk' : null; },
                                                closest: function(s){ return s === '[data-xname],[data-xbody]' ? lay : null; }}]; };
      var w = boot({view: 'turn', value: '잘린다', rootQ: '잘린다', rows: [b]});
      w.type('잘린다'); w.enter();
      return {nav: w.nav, sw: w.sw};
    """)
    assert got == {"nav": "/issues/7/talk", "sw": None}


def test_enter_skips_the_part_layer_and_opens_the_search_window():
    """낱말 일부만 맞는 이슈는 추측이다 — Enter 가 그리로 뛰지 않고 전처럼 통합 검색 창을 연다(이슈 #20645 리뷰)."""
    got = _run(r"""
      var b = row(7, true, '일부 이슈', false, {'link-href': '/issues/7'});
      var lay = {hidden: false, kind: 'xpart', hasAttribute: function(k){ return k === 'data-xpart'; }};
      b.layer = lay; b.closest = function(s){ return s === '[data-same],[data-xtab],[data-xname],[data-xbody],[data-xpart]' || s === '[data-xpart]' ? lay : null; };
      var w = boot({view: 'turn', value: '일부 낱말', rootQ: '일부 낱말', rows: [b]});
      w.type('일부 낱말'); w.enter();
      return {nav: w.nav, sw: w.sw};
    """)
    assert got == {"nav": None, "sw": "일부 낱말"}


def test_enter_goes_to_a_talk_href_of_a_list_row_with_nav_main_and_not_without():
    got = _run(r"""
      var a = row(3, true, '목록 이슈', false, {'link-href': '/issues/3/talk', 'link-main': ''});
      var w = boot({view: 'turn', value: '목록', rootQ: '목록', rows: [a]});
      w.type('목록'); w.enter();
      var r = {main: w.nav};
      var c = row(4, true, '목록 이슈', false, {'link-href': '/issues/4/talk'});
      var w2 = boot({view: 'turn', value: '목록', rootQ: '목록', rows: [c]});
      w2.type('목록'); w2.enter();
      r.plain = {nav: w2.nav, sw: w2.sw};
      return r;
    """)
    assert got == {"main": "/issues/3/talk", "plain": {"nav": None, "sw": "목록"}}


def test_chip_alone_is_a_filter_state_with_a_count_and_layers():
    """「내 요청」 칩만 켜진 목록(이슈 #20525 판 2) — 글이 비어도 목록 밖 층이 선 채이고 칸 안에 수가 선다. 정지 행·「모두」 줄은 안 서고, 보내기 전
    묶음은 글을 치면 숨고 지우면 돌아온다. 칩이 꺼진 목록은 종전 그대로다(층이 숨고 수가 없다)."""
    got = _run(r"""
      function go(asked){
        var lay = row(9, true, '끝난 것', false, 'xtab'), w = boot({view: 'turn', search: asked ? '?asked=1' : '', rows: [row(1, true, '가나'), row(2, true, '다라'), lay], halts: [halt()]});
        var box = {hidden: false}, seen = [];
        w.root.boxes = [box];
        if (asked) w.root.at['data-asked'] = '1';
        function snap(){ seen.push([w.out.textContent, w.root.rows.map(function(x){ return !x.hidden; }), !box.hidden, !w.root.halts[0].hidden, !w.root.wmore.hidden, !w.root.fzero.hidden]); }
        w.type('가'); snap(); w.type(''); snap();
        return seen;
      }
      return {on: go(true), off: go(false)};
    """)
    assert got["on"] == [["이슈 1건", [True, False, False], False, False, False, False], ["이슈 2건", [True, True, True], True, False, False, False]]
    assert got["off"] == [["이슈 1건", [True, False, False], False, False, False, False], ["", [True, True, False], True, True, True, False]]


def test_chip_toggle_asks_once_with_the_text_and_goes_back_when_the_list_did_not_come():
    """켜면 쉬는 시간을 건너뛰어 지금 글과 함께 한 번 받는다. 목록이 안 갈렸으면(못 받음) 주소와 링크를 되돌린다."""
    got = _run(r"""
      var w = boot({view: 'turn', rows: [row(1, true, '가나')]}), urls = [];
      w.type('가');
      w.doc.listeners['wd:fmenu']({detail: {key: 'asked', on: true}});
      var r = {url: w.url, refreshed: w.refreshed, timers: w.timers.length, busy: w.root.at['aria-busy']};
      await flush();
      r.back = w.url; r.seg = w.segs[0].href; r.busyAfter = w.root.at['aria-busy'] || null;
      w.doc.listeners['wd:fmenu']({detail: {key: 'other', on: true}}); r.other = w.refreshed;
      return r;
    """)
    assert got == {"url": "/issues?asked=1&q=%EA%B0%80", "refreshed": 1, "timers": 0, "busy": "true", "back": "/issues?q=%EA%B0%80",
                   "seg": "/issues?q=%EA%B0%80", "busyAfter": None, "other": 1}


# ── 폰의 필터 접기(이슈 #20619 §4 → #20645) — 찾기 줄의 `data-wf-fold` 를 바꾸고 CSS 가 줄을 감춘다 ─────────────

def test_close_and_clear_fold_the_line_on_phone_only():
    """지우기나 닫기 한 번에 줄까지 사라진다 — 폰만. 데스크톱은 칸이 늘 서 있어 커서도 그대로다."""
    got = _run(r"""
      var out = [];
      [true, false].forEach(function(phone){
        var w = boot({view: 'turn', fold: 'open'});
        w.win.matchMedia = function(){ return {matches: phone}; };
        w.clickFold(); out.push(w.fold.at['data-wf-fold']);
      });
      return out;
    """)
    assert got == ["closed", "open"]


def test_fold_never_hides_a_filter_in_use():
    got = _run(r"""
      var phone = function(w){ w.win.matchMedia = function(){ return {matches: true}; }; return w; };
      var w = phone(boot({view: 'turn', fold: 'open'}));
      w.type('ab'); w.clickFold(); var typed = w.fold.at['data-wf-fold'];
      var a = phone(boot({view: 'turn', fold: 'closed'}));
      a.doc.listeners['wd:fmenu']({detail: {key: 'asked', on: true}});
      var asked = a.fold.at['data-wf-fold'];
      a.clickFold(); var stays = a.fold.at['data-wf-fold'];
      var v = boot({view: 'turn', fold: 'closed', value: '되살린 글'});
      return {typed: typed, asked: asked, stays: stays, restored: v.fold.at['data-wf-fold']};
    """)
    assert got == {"typed": "open", "asked": "open", "stays": "open", "restored": "open"}


def test_key_layer_opens_the_fold():
    """`f`(web/keys.js `focusFind`)는 접힌 칸이 안 보이니 `window._wfUnfold` 로 먼저 편다."""
    got = _run(r"""
      var w = boot({view: 'turn', fold: 'closed'});
      w.win._wfUnfold({}); var other = w.fold.at['data-wf-fold'];
      w.win._wfUnfold(w.inp); var mine = w.fold.at['data-wf-fold'];
      return {other: other, mine: mine};
    """)
    assert got == {"other": "closed", "mine": "open"}


def test_no_fold_line_leaves_the_field_alone():
    got = _run(r"""
      var w = boot({view: 'turn'});
      w.type('ab'); w.win._wfUnfold(w.inp);
      return {value: w.inp.value};
    """)
    assert got == {"value": "ab"}


def test_the_list_tells_the_search_window_what_it_is():
    """검색 창의 「화면 안」 이 부르는 손잡이(이슈 #20646 3절) — 「내 요청」 칩과 잠시 보는 저장소는 주소대로, 번호만 친 글은 찾지 않는다
    (바로 가기 몫 — 서버 `searchstream._here` 와 같은 갈래)."""
    got = _run("""
    var a = boot({view: 'turn'}).win._wfHere, b = boot({view: 'made', search: '?view=made&asked=1&repo=a%2Fb'}).win._wfHere;
    return [a.name, a.asked(), a.repo(), b.asked(), b.repo(),
            ['12', '#12', '1.2', '1 #2', '감사', '감사 12', '12a'].map(function(q){ return a.finds(q); })];""")
    assert got == ["이슈 목록", False, "", True, "a/b", [False, False, False, False, True, True, True]]


def test_last_line_lands_where_the_count_is_the_same():
    """「이슈 목록에서 n건 보기」 의 n 은 만든 순 「전체」 의 수다. 거기가 아니면(차례별은 행을 세고, 상태·리포트·날짜 필터는 좁힌다) 그 필터 없는
    만든 순으로 가고, 거기면 그 자리에서 칸에 넣는다. 보던 저장소와 「내 요청」 은 잇는다."""
    got = _run("""
    async function go(view, search, fold){
      var W = boot({view: view, search: search, fold: fold}); W.win._wfHere.apply('감사 로그&');
      var r = [W.nav, W.inp.value, W.fold && W.fold.at['data-wf-fold']]; W.tick(); await flush(); r.push(W.mvRefreshed || 0, W.url); return r;
    }
    return [await go('turn', '?t=mine&asked=1&repo=a%2Fb', 'closed'), await go('made', '?view=made&repo=edge', 'closed'),
            await go('made', '?view=made&order=asc'), await go('made', '?view=made&state=open&report=1'), await go('made', '?view=made&from=2026-12-01'),
            await go('made', '?view=made&archived=1&asked=1'), await go('made', '?view=made&order=done')];""")
    q = "q=%EA%B0%90%EC%82%AC%20%EB%A1%9C%EA%B7%B8%26"
    turn, plain, asc, state, day, arch, done = got
    def query(u):
        assert u.startswith("/issues?"), u
        return sorted(u.split("?", 1)[1].replace("+", "%20").split("&"))
    assert query(turn[0]) == sorted(["view=made", q, "asked=1", "repo=a%2Fb"]) and turn[1] == "" and turn[3] == 0, turn
    assert plain[:4] == [None, "감사 로그&", "open", 1] and "repo=edge" in plain[4] and "q=" in plain[4], plain
    assert asc[0] is None and asc[1] == "감사 로그&", asc
    for x in (state, day, done):
        assert query(x[0]) == sorted(["view=made", q]) and x[1] == "", x
    assert query(arch[0]) == sorted(["view=made", q, "asked=1"]), arch


_PLAIN = r"""
  function all(){ return [row(1, true, '배포 순서'), row(2, true, '로그인'), row(3, true, '검색')]; }
  function start(o){
    var w = boot(Object.assign({view: 'turn', rows: all(), filtered: function(q){ return q ? [row(1, true, '배포 순서')] : all(); }}, o || {}));
    w.first = w.root;
    return w;
  }
  async function filter(w, q){ w.type(q); w.tick(); await flush(); w.respond(); await flush(); }
  function now(w){ return {first: w.root === w.first, q: w.root.at['data-q'] || '', busy: !!w.root.busy,
    shown: w.root.rows.filter(function(x){ return !x.hidden; }).map(function(x){ return x.key; })}; }
"""
_ALL = ["issue-1", "issue-2", "issue-3"]


def test_clearing_puts_the_unfiltered_list_back_before_the_server_answers():
    """서버가 거른 목록으로 갈린 뒤 글을 지우면 거르기 전 목록이 곧바로 선다(이슈 #20685). 거르지 않은 새 목록은 평소처럼 받는다."""
    got = _run(_PLAIN + r"""
      var w = start(), r = {};
      await filter(w, '배포'); r.filtered = now(w);
      w.type(''); r.cleared = now(w); r.asked = w.refreshed;
      w.tick(); await flush(); r.asked2 = w.refreshed;
      w.respond(); await flush(); r.fresh = now(w);
      await filter(w, '배포'); w.type(''); r.again = now(w).shown;      /* 새 목록으로 다시 든다 */
      return r;
    """)
    assert got["filtered"] == {"first": False, "q": "배포", "busy": False, "shown": ["issue-1"]}
    assert got["cleared"] == {"first": True, "q": "", "busy": False, "shown": _ALL}
    assert (got["asked"], got["asked2"]) == (1, 2)
    assert got["fresh"] == {"first": False, "q": "", "busy": False, "shown": _ALL}
    assert got["again"] == _ALL


def test_a_late_filtered_list_does_not_replace_the_list_after_clearing():
    """글을 지운 뒤에 닿은 앞 글의 목록은 끼우지 않는다 — 끼우면 되돌린 목록이 다시 빈다."""
    got = _run(_PLAIN + r"""
      var w = start();
      w.type('배포'); w.tick(); await flush();
      w.type(''); w.respond(); await flush();
      return now(w);
    """)
    assert got == {"first": True, "q": "", "busy": False, "shown": _ALL}


def test_without_a_kept_list_clearing_says_it_is_loading_until_the_answer_or_failure():
    """주소 `q` 로 연 쪽은 든 목록이 없다 — 「받는 중」 줄이 서고, 글을 다시 치면 걷힌다. 못 받고 끝나면 줄을 다시 세우지 않는다."""
    got = _run(_PLAIN + r"""
      var o = {value: '배포', rootQ: '배포', rows: [row(1, true, '배포 순서')]}, w = start(o), r = {};
      r.open = now(w).busy;
      w.type(''); r.cleared = now(w).busy; r.text = w.root.busy.html;
      w.type('배'); r.typed = now(w).busy;
      w.type(''); w.tick(); await flush(); w.respond(); await flush(); r.fresh = now(w);
      delete o.filtered; w = boot({view: 'turn', value: '배포', rootQ: '배포', rows: [row(1, true, '배포 순서')]});   /* 받기가 목록을 못 간다 */
      w.type(''); r.wait = !!w.root.busy; w.root.busy.remove();      /* flow.js `setStale` 이 걷는다 */
      w.tick(); await flush(); r.lost = !!w.root.busy;
      return r;
    """)
    assert (got["open"], got["cleared"], got["typed"]) == (False, True, False)
    assert 'role="status"' in got["text"] and "받는 중" in got["text"]
    assert got["fresh"]["busy"] is False and got["fresh"]["shown"] == _ALL
    assert (got["wait"], got["lost"]) == (True, False)


def test_a_kept_list_of_another_scope_or_layout_is_not_used():
    """보는 저장소나 짜임이 바뀌었으면 든 목록은 딴 목록이다 — 되돌리지 않고 「받는 중」 줄을 세운다."""
    got = _run(_PLAIN + r"""
      var r = {}, w = start();
      await filter(w, '배포'); w.win._wfindDrop(); w.type(''); r.scope = now(w);
      w = start(); await filter(w, '배포'); w.root.setAttribute('data-layout', 'pins'); w.type(''); r.layout = now(w);
      return r;
    """)
    for k in ("scope", "layout"):
        assert (got[k]["first"], got[k]["busy"], got[k]["q"]) == (False, True, "배포"), k


def test_a_row_finished_while_filtered_does_not_come_back_on_clearing():
    """거른 채 완료해 목록에서 빠진 행은 되돌린 목록에도 없다 — 누르는 순간 화면이 그 행을 먼저 떼어도(flow.js) 그렇다. 거르기에 안 맞던
    행과 다른 글로 거르며 빠진 행은 그대로 남는다."""
    got = _run(_PLAIN + r"""
      var w = start(), two = [row(1, true, '배포 순서'), row(3, true, '배포 검색')], out = [];
      w.first.rows.forEach(function(x){ x.nextElementSibling = null; x.remove = function(){ out.push(x.key); }; });
      w.type('배포');
      w.win._wfindKeep(w.root, w.root = w.mkRoot('배포', two));
      w.root = w.mkRoot('배포', [two[1]]);                           /* 완료를 눌러 화면이 떼어 낸 뒤 */
      w.win._wfindKeep(w.root, w.mkRoot('배포', [two[1]]));
      var r = {done: out.slice()};
      w.win._wfindKeep(w.root, w.mkRoot('로그인', [row(2, true, '로그인')])); r.other = out.length;
      return r;
    """)
    assert got == {"done": ["issue-1"], "other": 1}
