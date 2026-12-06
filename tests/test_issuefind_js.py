"""web/issuefind.js — 이슈 거르기 칸의 행동(이슈 #2344) — node 위 가짜 DOM 으로 실제 스크립트를 돌린다.

이슈 #20007 판 3 부터 칸 일(주소·`data-keepq`·지우기·Esc·수·0건 줄·Enter 의 검색 창)은 공용 모듈(web/filterbox.js)이 하고
issuefind.js 는 이슈 엔진(apply·server·top)이다 — 시험은 실제처럼 모듈을 앞에 함께 싣는다. 나눔 단추는 `data-keepq` 로 고쳐진다.

지키는 것:
- 치고 150ms 쉬면 주소(`replaceState`)·나눔 단추 주소·빠른 등록의 돌아올 자리에 `q` 를 싣고, 상태별은 목록 몸통 조각
  (`…&frag=rows`)을 받아 갈아 낀다. 받은 몸통이 끌기 목록(`data-drag`)이면 갈지 않고 쪽을 새로 연다.
- 차례별은 flow.js 의 조각 갱신(`window._wfRefresh`)을, 만든 순은 madelist.js 의 몸통 맞춤(`window._mvRefresh`)을 부른다.
  `data-keepq` 를 단 링크·고르기 칸 값·숨은 칸은 다른 쿼리를 두고 `q` 만 고친다(이슈 #2344 판 2).
- Enter: 번호 주소 꼴이면 서버(jump)에 맡기고, 번호를 그대로 친 행이 있으면 그 행, 아니면 맨 위 보이는 행, 맞는 것이 없으면
  검색 창을 그 글로 연다(판단 31·39, r1 점검 문항 17). 치고 바로 누른 Enter 는 걸러진 뒤에 고른다.
"""
import json

import ui
from test_sessionchat_js import _node

_HARNESS = r"""
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); }
function attrs(o){ return function(k){ return Object.prototype.hasOwnProperty.call(o, k) ? o[k] : null; }; }
/* 행 — 서버가 싣는 data-ids·data-title 을 든다. 숨으면(hidden) offsetParent 가 null 이다(진짜 브라우저와 같다) */
function row(id, shown, title, over){
  var a = {'data-key': 'issue-' + id, 'data-ids': String(id), 'data-title': title || ''};
  if (over) a['data-wover'] = '';                 /* 대기 「모두」 줄 뒤에 숨은 채 선 행(서버가 hidden 으로 싣는다) */
  var r = {hidden: !!over, key: 'issue-' + id,
    getAttribute: function(k){ return Object.prototype.hasOwnProperty.call(a, k) ? a[k] : null; },
    hasAttribute: function(k){ return Object.prototype.hasOwnProperty.call(a, k); },
    closest: function(){ return null; }, matches: function(){ return false; },
    querySelectorAll: function(){ return [{getAttribute: function(){ return '/issues/' + id; }}]; }};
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
    focus: function(){}, blur: function(){}, setSelectionRange: function(){}};
  /* 나눔 단추 — 서버 그림처럼 `data-keepq` 를 단 링크(모듈이 q 를 고친다) */
  var segs = ['/issues', '/issues?view=list'].map(function(b){
    var a = {tagName: 'A', href: b, getAttribute: function(k){ return k === 'data-base' ? b : a.href; }, setAttribute: function(k, v){ a.href = v; }};
    return a;
  });
  var back = {value: '/issues?view=list', closest: function(){ return null; }};
  /* 만든 순 거르기 줄의 글 실은 자리 셋 — 링크, 고르기 칸 값, 날짜로 가기 폼의 숨은 칸 */
  var keepq = [{tagName: 'A', h: '/issues?view=made&state=done&q=old', getAttribute: function(){ return this.h; },
                setAttribute: function(k, v){ this.h = v; }},
               {tagName: 'OPTION', value: '/issues?view=made&archived=1'},
               {tagName: 'INPUT', value: 'old'}];
  function mkRoot(q, rows, halts){
    /* 길잡이 링크 — 서버 그림처럼 아이콘 span(글꼴 리거처 'search')이 먼저, 글 span(data-gt)이 뒤 */
    var at = q ? {'data-q': q} : {}, span = {textContent: q ? '본문까지 찾기 — 검색 창에서 「' + q + '」' : ''},
        icon = {textContent: 'search'};
    var guideA = {at: {'data-search': '/search?q='}, getAttribute: function(k){ return this.at[k] || null; },
      setAttribute: function(k, v){ this.at[k] = v; }, span: span, icon: icon,
      querySelector: function(s){ return s === '[data-gt]' ? span : s === 'span' ? icon : null; },
      querySelectorAll: function(s){ return s === 'span' ? [icon, span] : s === '[data-gt]' ? [span] : []; }};
    halts = halts || [];
    var guides = {hidden: !q, children: [guideA], querySelector: function(s){ return s === 'a[data-sw-q]' ? guideA : null; }};
    /* 0건 줄(ui.filter_zero) — 글 자리(data-wd-fzt)를 모듈이 채운다 */
    var fzt = {textContent: ''};
    var fzero = {hidden: true, fzt: fzt, getAttribute: function(k){ return k === 'data-subj' ? '이슈가' : null; },
      querySelector: function(s){ return s === '[data-wd-fzt]' ? fzt : null; }};
    return {rows: rows, halts: halts, at: at, children: [],
      getAttribute: function(k){ return Object.prototype.hasOwnProperty.call(at, k) ? at[k] : null; },
      setAttribute: function(k, v){ at[k] = v; }, removeAttribute: function(k){ delete at[k]; },
      fzero: fzero, guides: guides, guideA: guideA,
      /* 차례별 길잡이 「끝난 이슈까지 만든 순에서 보기 — n건」의 수 자리(서버가 센 글 data-mq)와 대기 「모두」 줄 */
      mn: {hidden: false, getAttribute: function(k){ return k === 'data-mq' ? q : null; }}, wmore: {hidden: false},
      querySelectorAll: function(s){ return s === '[data-key^="halt-"]' ? halts : s === 'details' ? []
        : s === '[data-wmore]' ? [this.wmore] : rows; },
      querySelector: function(s){
        if (s === '[data-wd-fzero]') return this.fzero;
        if (s === '[data-mn]') return this.mn;
        if (s === '[data-guides]') return this.guides;
        var m = /issue-(\d+)/.exec(s); return rows.filter(function(r){ return m && r.key === 'issue-' + m[1]; })[0] || null; },
      replaceWith: function(n){ W.root = n; W.swapped++; },
      matches: function(s){ return s === '[data-pane=ilist]'; },
      hasAttribute: function(a){ return a === 'data-drag' ? !!this.drag : Object.prototype.hasOwnProperty.call(at, a); }};
  }
  W.mkRoot = mkRoot;
  W.root = mkRoot(o.rootQ || '', o.rows || [], o.halts);
  W.guide = o.guide ? {getAttribute: function(){ return '/search?q=x'; }} : null;
  var doc = {listeners: {},
    addEventListener: function(t, f){ this.listeners[t] = f; },
    querySelector: function(s){
      if (s === '[data-wd-filter]') return inp;
      if (s === '[data-pane=list],[data-pane=ilist],[data-pane=made]' || s === '[data-pane=ilist]') return W.root;
      if (s === 'a[data-sw-q]') return W.guide;
      return null;
    },
    querySelectorAll: function(s){
      if (s === 'form input[name=back]') return [back];
      if (s === '[data-keepq]') return segs.concat(keepq);
      return [];
    },
    createElement: function(){ return {set innerHTML(h){ var r = W.mkRoot('', []); r.drag = /DRAG/.test(h); r.html = h; this.content = {firstElementChild: r}; }}; }};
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
        W.pending.push(function(){ if (n === rseq) W.root = W.mkRoot(q, o.filtered(q)); res(); });
      });
    },
    _sw: {open: function(tab, opt){ W.sw = opt.q; }},
    _wfFollow: function(){ W.followed = (W.followed || []).concat([W.root.rows.map(function(x){ return x.hidden; })]); }};
  W.respond = function(){ var p = W.pending; W.pending = []; p.forEach(function(f){ f(); }); };
  W.respondFirst = function(){ var f = W.pending.shift(); if (f) f(); };
  var loc = {pathname: '/issues', search: o.search || '', hash: '', replace: function(u){ W.replaced = u; }};
  Object.defineProperty(loc, 'href', {set: function(u){ W.nav = u; }, get: function(){ return ''; }});
  var hist = {state: null, replaceState: function(s, t, u){ W.url = u; }};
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
  W.segs = segs; W.back = back; W.clr = clr; W.out = out; W.store = store; W.keepq = keepq; W.win = win;
  return W;
}
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.ISSUEFIND_JS)}, FB = {json.dumps(ui.FILTERBOX_JS)};\n" + _HARNESS
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e);"
                   " process.exit(3); });")


def test_typing_on_list_view_updates_address_links_and_swaps_body():
    got = _run(r"""
      var w = boot({view: 'list', search: '?view=list&state=open'});
      w.type('대화 면'); var before = w.calls.length;
      w.tick(); await flush();
      return {before: before, calls: w.calls, url: w.url, segs: w.segs.map(function(a){ return a.href; }),
              back: w.back.value, swapped: w.swapped, clr: w.clr.hidden};
    """)
    assert got["before"] == 0                                        # 150ms 쉬기 전에는 안 받는다
    q = "%EB%8C%80%ED%99%94%20%EB%A9%B4"
    assert got["calls"] == [f"/issues?view=list&state=open&q={q}&frag=rows"]
    assert got["url"] == f"/issues?view=list&state=open&q={q}"
    assert got["segs"] == [f"/issues?q={q}", f"/issues?view=list&q={q}"]
    assert got["back"] == f"/issues?view=list&q={q}"
    assert got["swapped"] == 1 and got["clr"] is False


def test_list_view_body_with_drag_reopens_the_page_instead_of_swapping():
    got = _run(r"""
      var w = boot({view: 'list', search: '?view=list&q=ab', value: 'ab', reply: 'DRAG'});
      w.type(''); w.tick(); await flush();
      return {swapped: w.swapped, replaced: w.replaced, focus: w.store['wd.wfind'] || null};
    """)
    assert got == {"swapped": 0, "replaced": "/issues?view=list", "focus": "1"}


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
      w = boot({view: 'list', search: '?view=list', value: '#12', rootQ: '', rows: []});
      w.enter(); r.jump = w.nav;
      return r;
    """)
    assert got == {"exact": "/issues/12", "top": "/issues/8", "none": [None, "없는말"],
                   "jump": "/issues?view=list&q=%2312"}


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
      w = boot({view: 'list', search: '?view=list&state=open', rows: [row(1, true, '머지 큐')], reply: 'NOTLIST'});
      w.type('대화'); w.enter(); await flush();
      r.list = w.nav;
      return r;
    """)
    q = "%EB%8C%80%ED%99%94"
    assert got == {"turn": f"/issues?q={q}", "list": f"/issues?view=list&state=open&q={q}"}


def test_jump_forms_are_not_written_to_the_address_or_fetched():
    """`#12`·`1.2`·`r 3` 처럼 번호 주소 꼴은 주소에 싣지도, 몸통을 받지도 않는다 — `/issues?q=%2312` 는 서버가 그 대상으로
    302 해서, 새로 고침·뒤로 가기가 목록이 아니라 상세에 떨어졌다(리뷰 Important 3). Enter 만 서버 바로 가기에 맡긴다."""
    got = _run(r"""
      var r = {};
      var w = boot({view: 'list', search: '?view=list'});
      w.type('#12'); w.tick(); await flush();
      r.list = [w.url, w.calls.length];
      w = boot({view: 'turn'});
      w.type('1.2'); w.tick(); await flush();
      r.turn = [w.url, w.refreshed];
      w.enter(); r.enter = w.nav;
      return r;
    """)
    assert got == {"list": [None, 0], "turn": [None, 0], "enter": "/issues?q=1.2"}


def test_typing_filters_the_rows_on_screen_at_once_before_any_fetch():
    """서버 조각은 2~4초 걸린다 — 치는 순간 화면의 행을 같은 규칙(번호 앞자리·제목 낱말 모두, 대소문자 무시)으로 곧바로 거르고
    정지 행·0건 줄·「본문까지 찾기」 줄을 켜고 끈다(판단 4, 프로필 10-29). 받기는 그 뒤 디바운스가 낸다."""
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
      w.type('없는말'); r.none = snap(); r.noneText = w.root.fzero.fzt.textContent;
      w.type(''); r.clear = snap();
      return r;
    """)
    assert got["word"] == {"hid": [False, True, True], "halt": True, "lq": "대화", "guide": False,
                           "text": "본문까지 찾기 — 검색 창에서 「대화」", "href": "/search?q=%EB%8C%80%ED%99%94",
                           "nomatch": True, "gline": False, "out": "이슈 1건", "fetched": 0}
    assert got["num"]["hid"] == [True, False, False] and got["num"]["out"] == "이슈 2건"   # 번호 앞자리 2 → #2·#23
    assert got["words"]["hid"] == [True, True, False]
    assert got["none"]["hid"] == [True, True, True] and got["none"]["nomatch"] is False
    assert got["none"]["gline"] is True and got["none"]["out"] == "이슈 0건"   # 0건 줄 단추가 「본문까지 찾기」 일을 한다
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
    assert got == {"icon": "search", "text": "본문까지 찾기 — 검색 창에서 「없을법한낱말zz」", "q": "없을법한낱말zz",
                   "href": "/search?q=%EC%97%86%EC%9D%84%EB%B2%95%ED%95%9C%EB%82%B1%EB%A7%90zz", "nomatch": False}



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
      w.type('대화'); w.tick(); await flush();
      return {mv: w.mvRefreshed || 0, wf: w.refreshed, calls: w.calls.length, url: w.url,
              keep: [w.keepq[0].h, w.keepq[1].value, w.keepq[2].value], apply: typeof w.win._wfindApply};
    """)
    q = "%EB%8C%80%ED%99%94"
    assert got == {"mv": 1, "wf": 0, "calls": 0, "url": f"/issues?view=made&state=done&q={q}",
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


def test_turn_filter_on_screen_hides_the_stale_made_count_and_reveals_hidden_wait_rows():
    """판단 7·41·40 — 화면 거르기는 「끝난 이슈까지 만든 순에서 보기」의 n 을 못 센다. 서버가 센 글(`data-mq`)과 지금 글이 다르면
    수 자리를 숨기고(서버 맞춤이 채운다) 같으면 보인다. 대기 「모두」 줄 뒤에 숨은 행(`data-wover`)은 거를 때 맞는 것만 서고
    「모두」 줄은 숨는다. 글을 지우면 숨은 행은 다시 숨고 줄이 돌아온다."""
    got = _run(r"""
      var rows = [row(1, true, '대화 가'), row(2, true, '대화 나', true), row(3, true, '머지', true)];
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
    assert got["clear"] == {"hid": [False, True, True], "mn": True, "wmore": False}


def test_count_uses_server_total_for_the_same_text_else_screen_count_plus():
    """판단 45 — 더 받는 목록(만든 순·상태별)의 칸 안 수는 서버 몸통 뿌리의 `data-wd-total`(그 글로 센 전체 수)을 그 뿌리의
    `data-q` 가 지금 글과 같을 때만 쓰고, 아니면 화면 수 + 「+」. 차례별은 화면 수 그대로다. 상태별도 그 글의 0건이면 0건 줄을
    켜고(판단 29), 뿌리에 `data-wd-nozero`(완료만 걸림·요건 거르기 — 서버 빈 카드 몫)가 서면 켜지 않는다."""
    got = _run(r"""
      var r = {};
      var w = boot({view: 'made', rootQ: '대화', rows: [row(1, true, '대화 가')]});
      w.root.setAttribute('data-wd-total', '240');
      w.type('대화'); r.same = w.out.textContent;
      w.type('대화 가'); r.other = w.out.textContent;
      w = boot({view: 'list', rootQ: '없는', rows: []});
      w.root.setAttribute('data-wd-total', '0');
      w.type('없는'); r.list0 = [w.out.textContent, w.root.fzero.hidden];
      w = boot({view: 'list', rootQ: '끝난', rows: []});
      w.root.setAttribute('data-wd-total', '0'); w.root.setAttribute('data-wd-nozero', '');
      w.type('끝난'); r.listNo = [w.out.textContent, w.root.fzero.hidden];
      w = boot({view: 'turn', rows: [row(1, true, '대화 가'), row(2, true, '대화 나')]});
      w.type('대화'); r.turn = w.out.textContent;
      return r;
    """)
    assert got == {"same": "이슈 240건", "other": "이슈 1건+", "list0": ["이슈 0건", False], "listNo": ["이슈 0건", True],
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
