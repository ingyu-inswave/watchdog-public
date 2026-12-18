"""목록 화면 필터 엔진 web/rowfind.js(이슈 #20485 6-1 판 2) — node 위 가짜 DOM 으로 공용 칸·착지·이 엔진의 실제 스크립트를 함께 돌린다.
하네스는 `test_filterbox_js`·`test_listfind_js` 것이고 여기서는 `MutationObserver`·초점·자리 재기만 더한다.

지키는 것: 두 벌로 선 행은 1건, 화면이 쓰는 `hidden` 은 안 건드림, 늦게 온 행을 다시 거르되 칸 수 글이 바뀐 것에는 안 돈다, 주소 `at` 의
행은 필터와 상관없이 서고 초점이 떠나면 빠진다, 나눠 싣는 목록은 `q` 만 바꿔 받고 늦은 답을 버린다.
"""
import json

import ui
from test_filterbox_js import _HARNESS
from test_listfind_js import _MORE
from test_sessionchat_js import _node

_ROWS = r"""
El.prototype.contains = function(n){ for (var e = n; e; e = e.parentElement) if (e === this) return true; return false; };
El.prototype.removeEventListener = function(t, f){ this.listeners[t] = (this.listeners[t] || []).filter(function(x){ return x !== f; }); };
El.prototype.getBoundingClientRect = function(){ return {top: 100, bottom: 140}; };
El.prototype.getClientRects = function(){ return this.undrawn ? [] : [1]; };
function fire(el, t, ev){ (el.listeners[t] || []).slice().forEach(function(f){ f(ev || {}); }); }
/* 초점 — 떠나는 원소에서 뿌리까지 focusout, 닿는 원소에 focus */
El.prototype.focus = function(){
  var was = W.focused, me = this; if (was === me) return;
  W.focused = me; W.doc.activeElement = me;
  for (var e = was; e; e = e.parentElement) fire(e, 'focusout', {relatedTarget: me});
  fire(me, 'focus');
};
function rows(o){
  o = o || {};
  boot(o);
  W.reqs = []; W.mo = [];
  W.doc.createElement = function(t){ return h(t, {}); };
  W.doc.activeElement = W.body;
  W.doc.hasFocus = function(){ return true; };
  W.win.addEventListener = function(){};
  W.win.scrollTo = function(){};
  W.win.innerHeight = 800;
  W.win.MutationObserver = function(cb){ this.observe = function(el, opt){ W.mo.push({el: el, opt: opt, cb: cb}); }; };
  W.loc = {pathname: '/wd/todos', search: o.search || '', hash: o.hash || ''};
  W.load = function(){
    [LAND, RF].forEach(function(src){
      new Function('window', 'document', 'location', 'fetch', 'getComputedStyle', src)(W.win, W.doc, W.loc,
        function(u){ return new Promise(function(res, rej){ W.reqs.push({u: u, fail: function(){ rej(new Error('net')); },
          ok: function(t){ res({ok: true, text: function(){ return Promise.resolve(t); }}); }}); }); },
        function(){ return {position: 'static', scrollMarginBottom: '0px'}; });
    });
  };
  W.load();
  return W;
}
/* 뿌리 안 바뀜 하나를 감시자에게 알린다 */
function mutate(added, removed){ W.mo.slice().forEach(function(m){ m.cb([{addedNodes: added || [], removedNodes: removed || []}]); }); }
function rw(title, at, ids, more){
  return h('div', Object.assign({'data-title': title, 'data-at': at || '', 'data-ids': ids || ''}, more || {}), [h('a', {href: '/i/' + at}, [title])]);
}
function seen(sel){ return W.body.querySelectorAll(sel || '[data-title]').filter(function(x){ return !x.hasAttribute('data-wd-fout'); })
  .map(function(x){ return x.getAttribute('data-title'); }); }
function list(kids, at){ return h('div', Object.assign({'data-wd-rows': ''}, at || {}), kids); }
function bar(v, at){ return fbox(Object.assign({'data-wd-lst': '[data-wd-rows]', 'data-unit': '할 일', value: v || ''}, at || {})); }
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.FILTERBOX_JS)}, LAND = {json.dumps(ui.LANDING_JS)}, RF = {json.dumps(ui.ROWFIND_JS)};\n"
                 + _HARNESS + _MORE + _ROWS
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e);"
                   " process.exit(3); });")


def test_rowfind_counts_distinct_at():
    """데스크톱 표와 폰 목록에 두 벌로 선 행은 1건이다. `data-at` 이 없으면 제목으로 센다."""
    got = _run(r"""
      rows({nodes: [bar('', {'data-wd-total-all': '9'}), list([rw('메일 가', 't1'), rw('메일 나', 't2'), rw('메일 가', 't1'), rw('메일 다', ''),
                                                              rw('메일 다', ''), rw('딴 것', 't3', '1234', {hidden: ''})])]});
      W.type('메일');
      var r = [W.out.textContent, seen()];
      W.type('#12'); r.push(W.out.textContent, seen(), W.body.querySelector('[data-at="t3"]').hidden);
      W.type(''); r.push(W.out.textContent, seen().length, W.body.querySelector('[data-at="t3"]').hidden);
      return r;
    """)
    assert got == ["할 일 3/9건", ["메일 가", "메일 나", "메일 가", "메일 다", "메일 다"], "할 일 1/9건", ["딴 것"], True, "", 6, True]


def test_rowfind_hides_empty_groups_and_marks_filtering():
    got = _run(r"""
      var g1 = h('details', {'data-wd-fgroup': 'a'}, [rw('가 첫째', '1')]), g2 = h('details', {'data-wd-fgroup': 'b'}, [rw('나 첫째', '2')]);
      var root = list([g1, g2]);
      rows({nodes: [bar(), root, fzero('할 일이')]});
      function st(){ return [g1.hasAttribute('data-wd-fout'), g2.hasAttribute('data-wd-fout'), root.hasAttribute('data-wd-filtering'), W.zero.hidden]; }
      var r = [st()];
      W.type('가'); r.push(st());
      W.type('없'); r.push(st());
      W.type(''); r.push(st());
      return r;
    """)
    assert got == [[False, False, False, True], [False, True, True, True], [True, True, True, False], [False, False, False, True]]


def test_rowfind_opens_fold_with_matched_row_and_restores_when_cleared():
    """접이(`details[data-wd-fgroup]`) 안 맞은 행은 거르는 동안 보여야 한다 — 열고, 글을 지우면 처음 열림으로. 맞은 행이 없는 접이는 닫힌 채 숨는다."""
    got = _run(r"""
      var d1 = h('details', {'data-wd-fgroup': '', 'data-keep-tab': 'rest'}, [rw('쉬는 가', 'r1')]), d2 = h('details', {'data-wd-fgroup': ''}, [rw('열린 나', 'r2')]);
      d2.open = true; d1.open = false;
      var root = list([rw('움직임 가', 'a1'), d1, d2]);
      rows({nodes: [bar(), root]});
      function st(){ return [d1.open, d2.open, d1.hasAttribute('data-wd-fout'), d2.hasAttribute('data-wd-fout')]; }
      var r = [st()];
      W.type('쉬는'); r.push(st());
      W.type('나'); r.push(st());
      W.type(''); r.push(st());
      return r;
    """)
    assert got == [[False, True, False, False],
                   [True, True, False, True],         # 맞은 행이 든 접이는 열리고, 안 든 접이는 숨는다
                   [True, True, True, False],         # 열린 채로 둔 접이는 그대로 — 닫힌 접이는 맞는 행이 없어 숨고, 연 것은 닫지 않는다
                   [False, True, False, False]]       # 지우면 처음 열림(닫힘)으로


def test_rowfind_names_and_top_use_visible_rows():
    got = _run(r"""
      var b = rw('나 첫째', '2'); b.add(h('b', {'data-wd-name': ''}, ['나 첫째']));
      rows({paint: true, nodes: [bar(), list([rw('가 첫째', '1'), b])]});
      W.type('첫째'); var r = [W.hl[1].length];
      W.type('나'); r.push(W.hl[1]); W.key('Enter'); r.push(W.nav);
      return r;
    """)
    assert got == [2, ["나"], "/i/2"]


def test_rowfind_reruns_when_rows_arrive():
    got = _run(r"""
      var root = list([rw('메일 가', 't1')]);
      rows({nodes: [bar(), root]});
      var r = [W.mo.length, W.mo[0].el === root, W.mo[0].opt];
      var n = rw('메일 나', 't2'), o = rw('딴 것', 't3');
      root.add(n); mutate([n]); r.push(W.timers.length);              // 글이 없으면 할 일이 없다
      W.type('메일'); r.push(W.out.textContent);
      root.add(o); mutate([h('section', {}, [o])]); r.push(W.out.textContent, seen());
      root.removeChild(n); mutate([], [n]); r.push(W.out.textContent);
      return r;
    """)
    assert got == [1, True, {"childList": True, "subtree": True}, 0, "할 일 2건", "할 일 2건", ["메일 가", "메일 나"], "할 일 1건"]


def test_rowfind_ignores_its_own_count_text():
    """칸이 뿌리 안에 서는 화면(할 일) — 칸 안 수·0건 줄의 글이 바뀐 것에 다시 거르면 끝없이 돈다."""
    got = _run(r"""
      rows({nodes: [list([bar(), rw('메일 가', 't1'), fzero('할 일이')])]});
      W.type('메일'); W.tick();
      mutate([new Text('할 일 1건')], [new Text('')]);
      mutate([h('span', {}, ['글'])]);
      return W.timers.length;
    """)
    assert got == 0


def test_rowfind_keeps_at_row():
    got = _run(r"""
      var root = list([rw('메일 가', 'todo-1'), h('details', {'data-wd-fgroup': ''}, [rw('메일 나', 'todo-3')])]), d = root.children[1], x = d.children[0];
      rows({nodes: [bar('zzz'), root, h('button', {})], search: '?q=zzz&at=todo-3'});
      var r = [seen(), x.hasAttribute('data-wd-at'), x.hasAttribute('data-wd-keep'), d.hasAttribute('data-wd-fout'), d.open, W.focused === x, W.out.textContent];
      W.body.children[2].focus();                                      // 초점이 떠났다 — 표시와 봐주기가 함께 걷힌다
      r.push(seen(), x.hasAttribute('data-wd-at'), x.hasAttribute('data-wd-keep'));
      return r;
    """)
    assert got == [["메일 나"], True, True, False, True, True, "할 일 0건", [], False, False]


def test_rowfind_lands_on_the_drawn_copy():
    got = _run(r"""
      var a = rw('가', '7'), b = rw('가', '7'); a.undrawn = true;
      rows({nodes: [bar(), list([a, b])], search: '?at=7'});
      return [a.hasAttribute('data-wd-at'), b.hasAttribute('data-wd-at')];
    """)
    assert got == [False, True]


def test_rowfind_lands_when_the_row_arrives_late():
    got = _run(r"""
      function go(busy){
        var root = list([]), x = rw('메일 나', 'todo-3');
        rows({nodes: [bar('zzz'), root, h('button', {})], search: '?q=zzz&at=todo-3'});
        if (busy) W.body.children[2].focus();
        root.add(x); mutate([x]);
        return [seen(), x.hasAttribute('data-wd-at')];
      }
      return [go(false), go(true)];
    """)
    assert got == [[["메일 나"], True], [["메일 나"], False]]        # 다른 자리에 초점을 둔 사람의 초점은 안 뺏는다


def test_hash_find_focuses_box():
    got = _run(r"""
      rows({nodes: [bar(), list([rw('가', '1')])], hash: '#find'}); var r = [W.focused === W.inp];
      rows({nodes: [bar(), list([rw('가', '1')])]}); r.push(W.focused === W.inp);
      return r;
    """)
    assert got == [True, False]


def test_rowfind_attaches_once_and_again_after_regrow():
    """두 번 실려도 한 벌이고, 뿌리째 새로 선 화면(`wd:regrown`)은 새 칸·새 뿌리에 붙는다."""
    got = _run(r"""
      var fr = h('div', {}, [bar(), list([rw('가', '1'), rw('나', '2')])]);
      rows({nodes: [fr]}); W.load();
      var r = [W.mo.length, (W.inp.listeners.input || []).length, (W.doc.listeners['wd:regrown'] || []).length];
      fr.kids = []; fr.children = []; fr.add(bar('나')); fr.add(list([rw('가', '1'), rw('나', '2')]));
      fire(W.doc, 'wd:regrown');
      r.push(W.mo.length, seen());
      return r;
    """)
    assert got == [1, 1, 1, 2, ["나"]]


_PAGED = r"""
  FRAG['가쪽'] = function(){ return [list([mark('가', '30'), rw('가 먼', '9'), rw('가 첫째', '1')])]; };
  FRAG['나쪽'] = function(){ return [list([mark('나', '1'), rw('나', '2')])]; };
  FRAG['없쪽'] = function(){ return [list([mark('없', '0')])]; };
  FRAG['딴쪽'] = function(){ return [h('form', {}, ['로그인'])]; };
  /* 가짜 DOM 의 innerHTML 은 이름표다 — 받은 뿌리의 안쪽도 이름표로 잇는다 */
  ['가', '나', '없'].forEach(function(q){ FRAG['안' + q] = function(){ return FRAG[q + '쪽']()[0].children.slice(); }; });
  var got0 = El.prototype.querySelector;
  El.prototype.querySelector = function(s){ var e = got0.call(this, s);
    if (e && this.tagName === 'TEMPLATE' && s === '[data-wd-rows]') e._html = '안' + e.children[0].getAttribute('data-q'); return e; };
  var root = list([mark('', '250'), rw('가 첫째', '1'), rw('나', '2')], {'data-wd-paged': ''});
"""


def test_paged_root_swaps_the_server_list_and_drops_late_answers():
    got = _run(_PAGED + r"""
      rows({nodes: [bar('', {'data-wd-total-all': '250'}), root, fzero('요청이')], search: '?all=1&page=3&at=5'});
      var r = {};
      W.type('가'); r.local = [W.out.textContent, seen()]; W.tick();
      r.asked = [W.reqs.length, W.reqs[0].u, W.url];
      W.type('나'); W.tick();
      W.reqs[0].ok('가쪽'); await W.flush(); r.late = seen();               // 옛 답 — 버린다
      W.reqs[1].ok('나쪽'); await W.flush(); r.na = [W.out.textContent, seen()];
      W.type('가'); W.tick(); W.reqs[2].ok('가쪽'); await W.flush();
      r.ga = [W.out.textContent, seen()];
      mutate(root.children); W.tick(); r.still = W.reqs.length;             // 갈아 낀 목록을 감시자가 알려도 다시 받지 않는다
      W.type('없'); W.tick(); W.reqs[3].ok('없쪽'); await W.flush(); r.zero = [W.out.textContent, W.zero.hidden];
      return r;
    """)
    assert got["local"] == ["할 일 1/250건+", ["가 첫째"]]
    assert got["asked"] == [1, "/wd/todos?all=1&q=%EA%B0%80", "/wd/todos?all=1&q=%EA%B0%80"]      # 옛 쪽 자리(`page`·`at`)는 뗀다
    assert got["late"] == ["나"]
    assert got["na"] == ["할 일 1/250건", ["나"]]
    assert got["ga"] == ["할 일 30/250건", ["가 먼", "가 첫째"]]
    assert got["still"] == 3
    assert got["zero"] == ["할 일 0/250건", False]


def test_paged_emptied_box_refuses_a_late_filtered_list():
    """30초 갱신이 옛 `q` 로 나간 사이 칸을 비웠다 — 늦게 온 거른 목록이 빈 칸 옆에 남지 않게 빈 글로 다시 받는다. 목록을 갈면 `wd:refilled` 로 알린다."""
    got = _run(_PAGED + r"""
      FRAG['빈쪽'] = function(){ return [list([mark('', '250'), rw('가 첫째', '1'), rw('나', '2')])]; };
      FRAG['안'] = function(){ return FRAG['빈쪽']()[0].children.slice(); };
      rows({nodes: [bar('', {'data-wd-total-all': '250'}), root, fzero('요청이')], search: '?all=1'});
      var told = []; W.doc.dispatchEvent = function(e){ told.push(e.type); };
      root.children.slice().forEach(function(c){ root.removeChild(c); });
      var late = [mark('가', '30'), rw('가 먼', '9')]; late.forEach(function(c){ root.add(c); });
      mutate(late); W.tick();
      var r = {asked: W.reqs.map(function(q){ return q.u; })};
      W.reqs[0].ok('빈쪽'); await W.flush(); r.seen = seen(); r.told = told;
      mutate(root.children); W.tick(); r.still = W.reqs.length;
      return r;
    """)
    assert got == {"asked": ["/wd/todos?all=1"], "seen": ["가 첫째", "나"], "told": ["wd:refilled"], "still": 1}


def test_paged_failure_keeps_the_list_and_says_one_line():
    got = _run(_PAGED + r"""
      rows({nodes: [bar(), root, fzero('요청이')]});
      function line(){ var e = W.body.querySelector('[data-wd-ferr]'); return e ? e.textContent : null; }
      var r = [];
      W.type('가'); W.tick(); W.reqs[0].fail(); await W.flush(); r.push(line(), seen(), W.zero.hidden);
      W.type('나'); W.tick(); W.reqs[1].ok('딴쪽'); await W.flush(); r.push(line(), seen());
      W.type(''); W.tick(); r.push(W.reqs.length, line());                   // 목록이 이미 그 글이다
      return r;
    """)
    line = "목록을 받지 못했다 — 글을 고치면 다시 받는다"
    assert got == [line, ["가 첫째"], True, line, ["나"], 2, None]


def test_rowfind_refreshes_total_from_list_marker():
    """맡길 거리 — 목록 조각을 다시 받으면 조각이 실은 `data-wd-total-n` 으로 칸의 분모를 고친다(렌더 때 값이 굳지 않는다)."""
    got = _run(r"""
      var m1 = h('i', {'data-wd-total-n': '5', hidden: ''}), root = list([m1, rw('메일 가', 't1'), rw('메일 나', 't2')]);
      rows({nodes: [bar('', {'data-wd-total-all': '5'}), root]});
      W.type('메일'); var r = [W.out.textContent];
      var m2 = h('i', {'data-wd-total-n': '7', hidden: ''}), n = rw('메일 다', 't3');
      root.removeChild(m1); root.add(m2); root.add(n); mutate([m2, n], [m1]);
      r.push(W.out.textContent);
      return r;
    """)
    assert got == ["할 일 2/5건", "할 일 3/7건"]


def test_rowfind_never_submits_hidden_rows():
    """필터가 숨긴 행 안의 입력은 제출에 안 실린다(이슈 #20485 I2) — 정체 재고처럼 한 폼에 체크 행이 여럿인 화면에서 안 보이는 이슈가
    일괄 닫기에 실려 나가지 않게. 숨긴 입력만 막고(`disabled`) 글을 지우면 되돌린다 — 화면이 이미 막은 입력은 건드리지 않는다."""
    got = _run(r"""
      var a = h('input', {type: 'checkbox', name: 'sids', value: '1'}), b = h('input', {type: 'checkbox', name: 'sids', value: '2'});
      var c = h('input', {type: 'checkbox', name: 'sids', value: '3'}); c.disabled = true;
      var root = list([h('form', {}, [rw('메일 가', 't1', '', {}), rw('딴 것', 't2'), rw('딴 둘', 't3')])]);
      var rs = root.querySelectorAll('[data-title]'); rs[0].add(a); rs[1].add(b); rs[2].add(c);
      rows({nodes: [bar(), root]});
      function st(){ return [!!a.disabled, !!b.disabled, !!c.disabled]; }
      var r = [st()];
      W.type('메일'); r.push(st());
      W.type('딴'); r.push(st());
      W.type(''); r.push(st());
      return r;
    """)
    assert got == [[False, False, True], [False, True, True], [True, False, True], [False, False, True]]


def test_rowfind_bulk_form_follows_visible_rows():
    """한 이슈의 할 일 여럿을 한 폼으로 보내는 「모두 했다」(`data-wd-bulk`) — 숨은 행의 id(`data-wd-for`)는 안 실리고 수 글(`data-wd-n`)이
    보이는 행 수로 바뀌며, 둘 미만이면 폼째 숨는다. 글을 지우면 원래대로."""
    got = _run(r"""
      var ids = ['t1', 't2', 't3'].map(function(k){ return h('input', {type: 'hidden', name: 'id', value: k, 'data-wd-for': k}); });
      var n = h('span', {'data-wd-n': ''}, ['3']);
      var form = h('form', {'data-wd-bulk': ''}, ids.concat([h('button', {}, [n])]));
      var root = list([h('div', {}, [rw('메일 가', 't1'), form]), rw('메일 나', 't2'), rw('딴 것', 't3')]);
      rows({nodes: [bar(), root]});
      function st(){ return [ids.map(function(i){ return i.disabled ? 0 : 1; }).join(''), n.textContent, form.hasAttribute('data-wd-fout')]; }
      var r = [st()];
      W.type('메일'); r.push(st());
      W.type('메일 가'); r.push(st());
      W.type(''); r.push(st());
      return r;
    """)
    assert got == [["111", "3", False], ["110", "2", False], ["100", "1", True], ["111", "3", False]]


def test_reorder_drag_is_off_while_the_list_is_filtered():
    """거른 동안(`data-wd-filtering`)은 예측 큐 끌기가 시작하지 않고 이유를 읽어 준다 — 숨은 행은 좌표가 0 이라 놓은 자리가 어긋난다(이슈 #20485
    Minor 8). 글을 지우면 되돌아온다."""
    got = _node(f"""
      var SRC = {json.dumps(ui.REORDER_JS)}, noop = function(){{}}, calls = {{cap: 0, prevent: 0, say: []}}, filtering = true;
      var row = {{classList: {{add: noop, remove: noop}}, previousElementSibling: null, nextElementSibling: null, dataset: {{}}}};
      var handlers = {{}};
      var list = {{querySelector: function(){{ return null; }}, querySelectorAll: function(){{ return []; }}, hasAttribute: function(){{ return false; }},
        addEventListener: function(t, f){{ handlers[t] = f; }}, classList: {{add: noop, remove: noop}}, dataset: {{token: 't'}},
        closest: function(s){{ return filtering && s === '[data-wd-filtering]' ? {{}} : null; }},
        setPointerCapture: function(){{ calls.cap++; }}}};
      row.parentNode = list;
      var live = {{setAttribute: noop, className: '', set textContent(v){{ if (v) calls.say.push(v); }}}};
      var document = {{querySelector: function(s){{ return s === '[data-reorder]' ? list : null; }}, addEventListener: noop,
        createElement: function(){{ return live; }}, body: {{appendChild: noop}}}};
      var window = {{addEventListener: noop, WD_BASE: ''}}, sessionStorage = {{getItem: function(){{ return null; }}, removeItem: noop}};
      new Function('document', 'window', 'sessionStorage', SRC)(document, window, sessionStorage);
      function down(){{ handlers.pointerdown({{button: 0, isPrimary: true, pointerId: 1, clientY: 5, preventDefault: function(){{ calls.prevent++; }},
        target: {{closest: function(s){{ return s === '.drag-h' ? {{closest: function(){{ return row; }}}} : null; }}}}}}); }}
      down();
      var r = [calls.cap, calls.prevent];
      filtering = false; down(); r.push(calls.cap, calls.prevent);
      setTimeout(function(){{ r.push(calls.say); console.log(JSON.stringify(r)); }}, 80);
    """)
    assert got == [0, 0, 1, 1, ["필터를 지우면 끌 수 있다"]]
