"""나눠 싣는 목록 엔진(`wdFilter.paged`)과 web/listfind.js(배치·알림 엔진, 이슈 #20007 판 4) — node 위 가짜 DOM 으로 실제 스크립트를
돌린다. 하네스는 `test_filterbox_js` 것을 쓰고 여기서는 조각 갈기(`innerHTML`)와 `fetch` 만 더한다.

지키는 것(계획 `specs/2026-12-07-screen-find-pan4-plan.md` 「공용 계약에 더하는 것」):
- `paged` — 표지(`data-wd-total`·`data-q`)가 지금 글이면 그 수, 아니면 「n건+」. 맞았으면 안 받고, 안 맞은 Enter 는 받고 나서 고른다.
- `eng.url` 이 글자면 그 주소를 싣는다.
- 배치 — 보이는 첫 타일만 `tabindex=0`, Enter 는 타일 머리를 눌러 펼치고 타일에 포커스. 접힌 묶음은 거르는 동안만 편다(이슈 #2310).
- 알림 — 지금 주소의 `q` 를 바꿔 조각을 받고, 늦은 답은 버리고, 실패하면 목록을 둔 채 한 줄을 세운다. 글과 목록이 안 맞은 동안
  「더 보기」를 숨기고, 글이 있으면 거른 것의 안 읽은 수로 「n건 모두 읽음」이다.
"""
import json

import ui
from test_filterbox_js import _HARNESS
from test_sessionchat_js import _node

# 조각은 글자 대신 짓는 함수로 — `FRAG[글자]()` 가 자식 목록을 돌려준다(가짜 DOM 에 HTML 파서가 없다)
_MORE = r"""
var FRAG = {};
Object.defineProperty(El.prototype, 'innerHTML', {get: function(){ return this._html || ''; }, set: function(t){
  var me = this; me.kids = []; me.children = []; me._html = t;
  (FRAG[t] ? FRAG[t]() : []).forEach(function(k){ me.add(k); });
  if (me.tagName === 'TEMPLATE') me.content = me;
}});
Object.defineProperty(El.prototype, 'parentNode', {get: function(){ return this.parentElement; }});
El.prototype.insertBefore = function(n, ref){
  n.parentElement = this; this.children.splice(this.children.indexOf(ref), 0, n); this.kids.splice(this.kids.indexOf(ref), 0, n); return n; };
El.prototype.removeChild = function(n){
  this.children.splice(this.children.indexOf(n), 1); this.kids.splice(this.kids.indexOf(n), 1); n.parentElement = null; return n; };
/* 쉼표로 묶은 선택자 — 하나라도 맞으면(문서 차례는 `all()` 이 지킨다) */
var matches1 = El.prototype.matches;
El.prototype.matches = function(sel){ var me = this; return sel.split(',').some(function(s){ return matches1.call(me, s); }); };
/* classList — 글자 `class` 위에. 선택자 `.x` 는 클래스 하나짜리 원소만 맞으니(하네스 `simple`) 시험은 클래스 이름으로 찾지 않는 원소에만 여럿을 단다 */
Object.defineProperty(El.prototype, 'classList', {get: function(){
  var me = this, cs = function(){ return (me.getAttribute('class') || '').split(/\s+/).filter(Boolean); };
  var put = function(c, on){ var l = cs().filter(function(x){ return x !== c; }); if (on) l.push(c); me.setAttribute('class', l.join(' ')); return on; };
  return {contains: function(c){ return cs().indexOf(c) >= 0; }, add: function(c){ put(c, true); }, remove: function(c){ put(c, false); },
          toggle: function(c, on){ return put(c, on === undefined ? cs().indexOf(c) < 0 : !!on); }};
}});
El.prototype.click = function(){ if (this.tagName === 'SUMMARY') this.parentElement.open = !this.parentElement.open; };
/* web/listfind.js 를 싣는다 — 문서는 boot 이 만든 것. 요청은 W.reqs 에 쌓이고 답은 시험이 고른다 */
function listfind(loc){
  W.reqs = [];
  W.doc.createElement = function(t){ return h(t, {}); };
  new Function('window', 'document', 'location', 'fetch', LF)(W.win, W.doc, loc || {pathname: '/wd/notifications', search: ''},
    function(u, o){ return new Promise(function(res, rej){
      W.reqs.push({u: u, ok: function(t){ res({ok: true, text: function(){ return Promise.resolve(t); }}); },
                   bad: function(s){ res({ok: false, status: s}); }, fail: function(){ rej(new Error('net')); }}); }); });
}
function mark(q, n){ return h('i', {hidden: '', 'data-wd-total': n, 'data-q': q}); }
function row(t, href, ids){ return h('div', {'data-title': t, 'data-ids': ids || ''}, [h('a', {href: href}, [h('span', {'data-wd-name': ''}, [t])])]); }
function tile(t, first){
  return h('article', {'data-title': t, tabindex: first ? '0' : '-1'}, [h('span', {'data-wd-name': ''}, [t]),
    h('details', {'data-nav-space': ''}, [h('summary', {'data-nav-main': ''}, [t])]), h('details', {}, [h('summary', {}, ['스케줄 편집'])])]);
}
function titles(root){ return root.querySelectorAll('[data-title]').filter(function(x){ return !x.hidden; }).map(function(x){ return x.getAttribute('data-title'); }); }
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.FILTERBOX_JS)}, LF = {json.dumps(ui.LISTFIND_JS)};\n" + _HARNESS + _MORE
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e);"
                   " process.exit(3); });")


# ── paged ─────────────────────────────────────────────────────────────────

def test_paged_counts_with_the_mark_only_when_it_is_for_this_text():
    got = _run(r"""
      var root = h('div', {'data-wd-x': ''}, [mark('', ''), row('가 하나', '/1'), row('가 둘', '/2'), row('나', '/3'), fzero('알림이')]);
      boot({nodes: [fbox({'data-wd-lst': '[data-wd-x]', 'data-unit': '알림 묶음'}), root]});
      var asked = [], done = [];
      var e = W.win.wdFilter.paged(W.inp, function(q){ asked.push(q); return new Promise(function(r){ done.push(r); }); });
      W.win.wdFilter.mount(W.inp, e);
      var m = root.querySelector('[data-wd-total]'), r = {};
      r.idle = [e.synced(''), e.synced('가'), e.server('')];
      W.type('가');
      r.local = [W.out.textContent, titles(root)];                 // 곧바로 화면 행만 — 아직 안 센 수
      W.tick();
      r.asked = asked.slice();
      m.setAttribute('data-q', '가'); m.setAttribute('data-wd-total', '1234');
      done[0](); await W.flush();
      r.served = [W.out.textContent, e.synced('가'), e.server('가'), asked.length];
      m.setAttribute('data-wd-total', '');                          // 서버가 못 셌다 — 맞았어도 「n건+」
      r.blank = [e.apply('가'), e.synced('가')];
      m.setAttribute('data-wd-total', '0'); W.type('없');
      r.other = [W.out.textContent, W.zero.hidden];                 // 다른 글의 0 을 쓰지 않는다
      m.setAttribute('data-q', '없');
      W.type('없');
      r.zero = [W.out.textContent, W.zero.hidden, W.zero.querySelector('[data-wd-fzt]').textContent];
      return r;
    """)
    assert got["idle"] == [True, False, None]
    assert got["local"] == ["알림 묶음 2건+", ["가 하나", "가 둘"]]
    assert got["asked"] == ["가"]
    assert got["served"] == ["알림 묶음 1,234건", True, None, 1]
    assert got["blank"] == [{"n": 2, "more": True}, True]
    assert got["other"] == ["알림 묶음 0건+", True]
    assert got["zero"] == ["알림 묶음 0건", False, "「없」에 맞는 알림이 없다"]


def test_paged_top_waits_for_the_server_when_not_synced():
    got = _run(r"""
      var root = h('div', {'data-wd-x': ''}, [mark('', ''), row('가 둘째', '/2')]);
      boot({nodes: [fbox({'data-wd-lst': '[data-wd-x]'}), root]});
      FRAG['가'] = function(){ return [mark('가', '2'), row('가 첫째', '/1'), row('가 둘째', '/2')]; };
      FRAG['없'] = function(){ return [mark('없', '0')]; };
      var go = null, n = 0;
      W.win.wdFilter.mount(W.inp, W.win.wdFilter.paged(W.inp, function(q){ n++; return new Promise(function(r){
        go = function(){ root.innerHTML = q; r(); }; }); }));
      var r = {};
      W.type('가'); W.key('Enter');
      r.wait = [n, W.nav, W.timers.length];                         // 쉬는 시간을 건너뛰어 받는다 — 남은 타이머 없음
      go(); await W.flush();
      r.first = W.nav;
      W.nav = null; W.key('Enter'); r.synced = [n, W.nav];           // 맞았으면 받지 않고 바로
      W.nav = null; W.type('없'); W.key('Enter'); go(); await W.flush();
      r.none = [W.nav, W.sw];                                        // 서버에도 없으면 검색 창
      W.nav = null; W.sw = []; W.type('가'); W.key('Enter'); W.inp.value = '가나'; go(); await W.flush();
      r.moved = [W.nav, W.sw.length];                                // 받는 사이 글을 고쳤으면 아무 데도 안 간다
      return r;
    """)
    assert got["wait"] == [1, None, 0]
    assert got["first"] == "/1"
    assert got["synced"] == [1, "/1"]
    assert got["none"] == [None, [[None, "없"]]]
    assert got["moved"] == [None, 0]


def test_eng_url_string_is_the_address_and_keepq_still_follows():
    got = _run(r"""
      var a = h('a', {'data-keepq': '', href: '/sessions?more=1'});
      boot({nodes: [fbox(), a], search: '?s=abc', hash: '#x'});
      W.win.wdFilter.mount(W.inp, eng(function(){ return {n: 1}; }, {
        url: function(q){ return q ? '/wd/sessions?view=rounds&q=' + W.win.wdFilter.enc(q) : '/wd/sessions'; }}));
      W.type('가 나'); W.tick();
      var r = [W.url, a.getAttribute('href')];
      W.type(''); W.tick();
      return r.concat([W.url, a.getAttribute('href'), W.state]);
    """)
    q = "%EA%B0%80%20%EB%82%98"
    assert got == [f"/wd/sessions?view=rounds&q={q}", f"/sessions?more=1&q={q}", "/wd/sessions", "/sessions?more=1", {"k": 1}]


# ── listfind.js — 배치 ────────────────────────────────────────────────────

def test_batch_tiles_keep_one_tab_stop_and_enter_unfolds_the_top_tile():
    got = _run(r"""
      var grid = h('div', {'data-wd-tiles': ''}, [tile('개시 알림', true), tile('push 오전'), tile('push 오후')]);
      boot({nodes: [h('div', {}, [fbox({'data-wd-lst': '[data-wd-tiles]', 'data-unit': '배치'})]), grid, fzero('배치가')]});
      listfind();
      var ts = grid.children, tab = function(){ return ts.map(function(t){ return t.getAttribute('tabindex'); }); };
      var folds = function(){ return ts.map(function(t){ return !!t.children[1].open + ':' + !!t.children[2].open; }); };
      var r = {};
      W.type('PUSH');
      r.push = [W.out.textContent, titles(grid), tab()];
      r.enter = [W.key('Enter'), folds(), W.focused === ts[1], W.nav, W.sw.length];
      W.key('Enter'); r.again = folds();                             // 또 눌러도 닫지 않는다
      W.type('없는 배치');
      r.none = [W.zero.hidden, tab()];
      W.key('Enter'); r.search = W.sw;
      W.type('');
      r.back = [titles(grid).length, tab()];
      return r;
    """)
    assert got["push"] == ["배치 2건", ["push 오전", "push 오후"], ["-1", "0", "-1"]]
    assert got["enter"] == [True, ["false:false", "true:false", "false:false"], True, None, 0]
    assert got["again"] == ["false:false", "true:false", "false:false"]
    assert got["none"] == [False, ["-1", "-1", "-1"]]
    assert got["search"] == [[None, "없는 배치"]]
    assert got["back"] == [3, ["0", "-1", "-1"]]


def test_batch_folds_open_for_hits_and_go_back_when_the_text_is_cleared():
    """맞는 타일이 든 접이는 펴고 없는 접이와 절은 숨긴다. 지우면 접이가 거르기 전대로 — 사람이 편 것은 편 채로 — 돌아간다."""
    got = _run(r"""
      var more = function(ts){ return h('details', {'class': 'bt-more'}, [h('summary', {}, ['더'])].concat(ts)); };
      var sec = function(kids){ return h('section', {'data-bt-sec': ''}, kids); };
      var m1 = more([tile('나 push'), tile('다')]), m2 = more([tile('라')]), m3 = more([tile('마 push')]);
      var root = h('div', {'data-wd-tiles': ''}, [sec([tile('가', true), m1]), sec([m2]), sec([m3])]), ss = root.children;
      m2.open = true;                                                // 사람이 편 묶음
      boot({nodes: [fbox({'data-wd-lst': '[data-wd-tiles]', 'data-unit': '배치'}), root, fzero('배치가')]});
      listfind();
      var look = function(){ return [[m1, m2, m3].map(function(m){ return (m.hidden ? '숨' : '') + (m.open ? '폄' : '접'); }).join(' '),
        ss.map(function(s){ return s.hidden ? 0 : 1; }).join(''), root.querySelectorAll('[tabindex="0"]').map(function(t){ return t.getAttribute('data-title'); }).join()]; };
      var r = {};
      W.type('push'); r.push = look();
      W.type('가'); r.ga = look();
      W.type('push'); m1.open = false; W.type('나 push'); r.na = look();
      W.type(''); r.back = look();
      W.type('마'); W.type(''); r.twice = look();
      return r;
    """)
    assert got["push"] == ["폄 숨폄 폄", "101", "나 push"]
    assert got["ga"][1:] == ["100", "가"] and got["ga"][0].split()[0].startswith("숨")
    assert got["na"] == ["폄 숨폄 숨폄", "100", "나 push"]
    assert got["back"] == got["twice"] == ["접 폄 접", "111", "가"]


_PLACES = r"""
  /* 자리 판 세계(이슈 #20223 판 1, 시안 r3) — 판 다섯: 관제소(머지 큐 줄 + 탈 타일 + 켜짐 접이) · EdgeSquare(공용 두 갈래 — 머지 큐 줄,
     팀 서버 공용 조각 줄, 판 끝 조각) · 노트북(타일 0, 머지 큐 줄만) · 저장소 밖 · 옛 행(닫힘, 「매뉴얼」 다섯 — 둘은 오랜 꺼짐 접이 안) */
  var more = function(ts){ return h('details', {'class': 'bt-more'}, [h('summary', {}, ['더'])].concat(ts)); };
  var ons = function(ts){ return h('details', {'data-bt-ons': ''}, [h('summary', {}, ['켜짐'])].concat(ts)); };
  var tier = function(kids){ return h('section', {'class': 'bt-tier'}, [h('h3', {}, ['갈래'])].concat(kids)); };
  var line = function(find){ return h('a', {'class': 'bt-mq', href: '/settings', 'data-wd-mq': find}, ['머지 큐 작업']); };
  var team = function(find){ return h('p', {'class': 'bt-team', 'data-wd-mq': find}, [find]); };
  var pnl = function(k, kids, at){
    var d = h('details', Object.assign({'data-bt-sec': '', 'data-place-key': k}, at || {}), [h('summary', {}, [h('h2', {}, [k]), h('span', {'class': 'bt-n'}, ['수 ' + k])])].concat(kids));
    d.open = k !== 'old';                                          // 서버 그림 — 옛 행만 닫힌다
    return d;
  };
  var tabs = h('div', {'class': 'bt-tabs', 'data-bt-tabs': ''}, ['claude', 'edge', 'note', 'personal', 'old'].map(function(k){
    return h('a', {'class': 'tab', 'data-tab': k, 'aria-selected': String(k === 'claude')}, [k, h('span', {'class': 'th', 'data-th': ''})]); }));
  var end = h('div', {'class': 'bt-end', 'data-wd-fhide': ''}, [h('div', {id: 'push-metrics'}, ['push 집계 매뉴얼'])]);
  var P = {
    claude: pnl('claude', [tier([line('claude-home claude 코드 받기 repo.claude.pull'), tile('core_bad', true), ons([tile('core'), more([tile('core 더')])])])], {'class': 'sel'}),
    edge: pnl('edge', [tier([line('EdgeSquare edge 개발 push edge-push'), ons([tile('edge 매일')])]),
                       tier([team('EdgeSquare 야간 풀테스트와 매뉴얼 낡음 스캔은 팀 서버 143 이 돌린다')]), end]),
    note: pnl('note', [tier([line('노트북 note 백업 repo.note.backup')])]),
    personal: pnl('personal', [tier([ons([tile('out push')])])]),
    old: pnl('old', [tier([tile('매뉴얼 낡음 하나'), tile('매뉴얼 낡음 둘'), tile('매뉴얼 낡음 셋'), tile('옛 다른'),
                           more([tile('매뉴얼 낡음 넷'), tile('매뉴얼 낡음 다섯')])])])
  };
  var root = h('div', {'data-wd-tiles': ''}, [P.claude, P.edge, P.note, P.personal, P.old]);
  var KS = ['claude', 'edge', 'note', 'personal', 'old'];
  var start = function(at){
    boot({nodes: [fbox(Object.assign({'data-wd-lst': '[data-wd-tiles]', 'data-unit': '배치'}, at || {})), tabs, root, fzero('배치가')]});
    listfind();
  };
  var th = function(){ return tabs.querySelectorAll('[data-th]').map(function(x){ return x.textContent; }).join(' '); };
  var look = function(){ return {
    out: W.out.textContent, seen: KS.filter(function(k){ return !P[k].hidden; }).join(), open: KS.filter(function(k){ return P[k].open; }).join(),
    th: th(), strip: !tabs.hidden, filt: [root.classList.contains('filtering'), tabs.classList.contains('filtering')],
    tiles: titles(root).join(), lines: root.querySelectorAll('[data-wd-mq]').filter(function(x){ return !x.hidden; }).map(function(x){ return x.getAttribute('data-wd-mq').split(' ')[0]; }).join(),
    tiers: root.querySelectorAll('.bt-tier').map(function(t){ return t.hidden ? 0 : 1; }).join(''), zero: !W.zero.hidden, end: !end.hidden,
    first: root.querySelectorAll('[tabindex="0"]').map(function(t){ return t.getAttribute('data-title'); }).join(),
    sel: KS.filter(function(k){ return P[k].classList.contains('sel'); }).join() + '/' +
         tabs.querySelectorAll('[aria-selected="true"]').map(function(a){ return a.getAttribute('data-tab'); }).join() }; };
"""


def test_batch_notebook_place_with_only_a_merge_queue_line_stays_while_its_line_matches():
    """「노트북」 꼴(시안 r3 판단 50) — 타일이 0인 판도 그 머지 큐 줄이 맞으면 남는다. 줄 하나는 1건이고 탭마다 맞은 수가 선다."""
    got = _run(_PLACES + r"""
      start();
      var r = {idle: look()};
      W.type('repo.note.backup'); r.note = look();
      W.type('edge-push'); r.edge = look();
      W.type('push'); r.push = look();
      return r;
    """)
    idle = got["idle"]
    assert (idle["out"], idle["seen"], idle["th"].strip(), idle["strip"], idle["filt"]) == ("", "claude,edge,note,personal,old", "", True, [False, False])
    assert got["note"] == {**got["note"], "out": "배치 1건", "seen": "note", "th": "(0) (0) (1) (0) (0)", "strip": True,
                           "filt": [True, True], "tiles": "", "lines": "노트북", "zero": False, "end": False}
    assert got["note"]["tiers"] == "000100"
    assert (got["edge"]["out"], got["edge"]["seen"], got["edge"]["th"], got["edge"]["tiers"]) == ("배치 1건", "edge", "(0) (1) (0) (0) (0)", "010000")
    assert (got["push"]["out"], got["push"]["seen"], got["push"]["th"]) == ("배치 2건", "edge,personal", "(0) (1) (0) (1) (0)")
    assert (got["push"]["tiles"], got["push"]["lines"], got["push"]["first"]) == ("out push", "EdgeSquare", "out push")


def test_batch_manual_finds_the_shared_line_and_stale_rows_and_gives_the_closed_place_back():
    """「매뉴얼」 꼴 — EdgeSquare 공용 조각 줄 + 옛 행 다섯(6건). 닫힌 옛 행 판과 그 안 접이가 펴지고, 지우면 다시 닫힌다.
    판 머리 수(`.bt-n`)는 거르기를 따라 바뀌지 않고(r2 판단 32), 판 끝 조각(push 집계)은 거르는 동안 숨는다(판단 81)."""
    got = _run(_PLACES + r"""
      start();
      var oldMore = P.old.querySelector('details.bt-more'), heads = function(){ return root.querySelectorAll('.bt-n').map(function(x){ return x.textContent; }).join(); };
      var r = {heads: heads()};
      W.type('매뉴얼'); r.hit = look(); r.fold = [oldMore.open, oldMore.hidden]; r.headsHit = heads();
      W.type(''); r.back = look(); r.foldBack = [!!oldMore.open, oldMore.hidden];
      return r;
    """)
    h = got["hit"]
    assert (h["out"], h["seen"], h["open"], h["th"]) == ("배치 6건", "edge,old", "claude,edge,note,personal,old", "(0) (1) (0) (0) (5)")
    assert h["lines"] == "EdgeSquare" and h["tiles"] == "매뉴얼 낡음 하나,매뉴얼 낡음 둘,매뉴얼 낡음 셋,매뉴얼 낡음 넷,매뉴얼 낡음 다섯"
    assert (h["tiers"], h["end"], h["first"]) == ("001001", False, "매뉴얼 낡음 하나")
    assert got["fold"] == [True, False] and got["headsHit"] == got["heads"]
    b = got["back"]
    assert (b["out"], b["seen"], b["open"], b["th"].strip(), b["strip"], b["filt"]) == ("", "claude,edge,note,personal,old", "claude,edge,note,personal", "", True, [False, False])
    assert (b["tiers"], b["end"], b["first"], b["sel"]) == ("111111", True, "core_bad", "claude/claude")
    assert got["foldBack"] == [False, False]


def test_batch_zero_hits_hide_the_tab_strip_and_clearing_keeps_the_chosen_tab():
    """0건이면 탭 줄도 숨는다. 거르기는 고른 판(`.sel`)·탭을 건드리지 않아 지우면 고르던 탭이다(판단 50)."""
    got = _run(_PLACES + r"""
      start();
      P.claude.classList.remove('sel'); P.edge.classList.add('sel');                 // 사람이 EdgeSquare 탭을 골랐다
      tabs.children[0].setAttribute('aria-selected', 'false'); tabs.children[1].setAttribute('aria-selected', 'true');
      var r = {};
      W.type('없는 배치'); r.none = look();
      W.type('core'); r.core = look();
      W.key('Escape'); r.back = look();
      return r;
    """)
    n = got["none"]
    assert (n["out"], n["seen"], n["th"], n["strip"], n["zero"]) == ("배치 0건", "", "(0) (0) (0) (0) (0)", False, True)
    assert (got["core"]["seen"], got["core"]["th"], got["core"]["strip"], got["core"]["sel"]) == ("claude", "(3) (0) (0) (0) (0)", True, "edge/edge")
    assert (got["back"]["seen"], got["back"]["strip"], got["back"]["sel"], got["back"]["th"].strip()) == ("claude,edge,note,personal,old", True, "edge/edge", "")


def test_batch_clearing_hands_the_layout_back_to_the_screen_script():
    """지우면 화면 스크립트(web/batch.js `wdBatchPlaces`)에 판 배치를 돌려준다 — 데스크톱은 고르던 판을 다시 고르고(`select`, 주소는
    안 쓴다), 폰은 거르기 전 열림을 되돌린다. 주소 `?q=` 로 열려 화면 스크립트보다 먼저 거르기 전 열림을 적었으면 폰은 처음 열림
    (`start`)을 다시 한다 — 그때 적은 것은 서버 그림이지 사람이 본 열림이 아니다."""
    got = _run(_PLACES + r"""
      var calls = [], phone = false;
      var hand = function(){ W.win.wdBatchPlaces = {phone: function(){ return phone; }, fixTab: function(){ calls.push('fixTab'); },
        start: function(){ calls.push('start'); }, select: function(k, f, hu){ calls.push(['select', k, f, hu]); }}; };
      var r = {};
      start(); hand();
      W.type('core'); r.during = calls.splice(0); W.type(''); r.desk = calls.splice(0);
      phone = true; W.type('core'); P.claude.open = false; calls.splice(0); W.type(''); r.phone = [calls.splice(0), P.claude.open];
      start({value: 'core'}); hand(); phone = true;                  // 주소 글로 연 폰 — 화면 스크립트보다 거르기가 먼저 돌았다
      W.type('core'); calls.splice(0); W.type(''); r.early = calls.splice(0);
      W.type('core'); calls.splice(0); W.type(''); r.later = calls.splice(0);         // 그 뒤 사람이 다시 거르면 그때 적은 열림이다
      phone = false; start({value: 'core'}); hand();
      W.type('core'); calls.splice(0); W.type(''); r.earlyDesk = calls.splice(0);
      return r;
    """)
    assert got["during"] == ["fixTab"]                              # 거르는 동안 첫 타일은 화면 스크립트 규칙(checkVisibility)으로
    assert got["desk"] == [["select", "claude", False, False], "fixTab"]
    assert got["phone"] == [["fixTab"], True]
    assert got["early"] == ["start", "fixTab"]
    assert got["later"] == ["fixTab"]
    assert got["earlyDesk"] == [["select", "claude", False, False], "fixTab"]


def test_listfind_mounts_address_text_once_and_uses_basic_for_other_lists():
    got = _run(r"""
      var rows = h('div', {'data-wd-meets': ''}, [row('M98 주간 회의 12월 3일', '/m/98', '98'), row('M7 점심', '/m/7', '7')]);
      boot({nodes: [fbox({'data-wd-lst': '[data-wd-meets]', 'data-unit': '회의록', value: '#9'}), rows, fzero('회의록이')]});
      listfind(); listfind();
      var r = {first: [W.out.textContent, titles(rows), W.inp.listeners.input.length]};
      W.type('12월 3일'); W.key('Enter'); r.nav = W.nav;
      return r;
    """)
    assert got["first"] == ["회의록 1건", ["M98 주간 회의 12월 3일"], 1]
    assert got["nav"] == "/m/98"


def test_listfind_without_boxes_or_module_does_nothing():
    assert _run("boot({nodes: [h('p', {})]}); listfind(); return 1;") == 1
    assert _run("boot({nodes: [fbox({'data-wd-lst': '[data-wd-x]'})]}); W.win.wdFilter = null; listfind();"
                " return !!W.inp._wdFilter;") is False


# ── listfind.js — 알림 ────────────────────────────────────────────────────

_NOTIF = r"""
  var root = h('div', {'data-wd-nlist': ''}, [mark('', ''), row('관제소 알림', '/n/1'), row('회의', '/n/2'), fzero('알림이')]);
  var side = h('main', {}, [fbox({'data-wd-lst': '[data-wd-nlist]', 'data-unit': '알림 묶음'}), root]);
  ['가', '가나'].forEach(function(q){ FRAG['조각 ' + q] = function(){ return [mark(q, '7'), row(q + ' 묶음', '/n/9'), fzero('알림이')]; }; });
  FRAG['조각 빈'] = function(){ return [mark('', ''), row('관제소 알림', '/n/1'), row('회의', '/n/2'), fzero('알림이')]; };
  FRAG['로그인'] = function(){ return [h('form', {})]; };
  boot({nodes: [side]});
  listfind({pathname: '/wd/notifications', search: '?kind=deploy&n=100&q=old'});
  var err = function(){ var e = side.querySelector('[data-wd-ferr]'); return e ? [e.getAttribute('role'), e.textContent, e.nextElementSibling === root] : null; };
"""


def test_notif_load_swaps_the_list_and_drops_stale_answers():
    got = _run(_NOTIF + r"""
      var r = {};
      W.type('가'); W.tick();
      W.type('가나'); W.tick();
      r.urls = W.reqs.map(function(x){ return x.u; });
      W.reqs[0].ok('조각 가'); await W.flush();
      r.stale = [root.querySelector('[data-wd-total]').getAttribute('data-q'), W.out.textContent];
      W.reqs[1].ok('조각 가나'); await W.flush();
      r.fresh = [titles(root), W.out.textContent];
      W.type(''); W.tick(); W.reqs[2].ok('조각 빈'); await W.flush();
      r.cleared = [W.reqs[2].u, titles(root), W.out.textContent];
      W.type('가'); W.tick(); W.type(''); W.tick();                     // 지우면 이미 맞은 목록 — 안 받고, 늦은 답도 안 낀다
      W.reqs[3].ok('조각 가'); await W.flush();
      r.late = [W.reqs.length, titles(root)];
      return r;
    """)
    base = "/wd/notifications?kind=deploy&n=100"
    assert got["urls"] == [f"{base}&q=%EA%B0%80&frag=list", f"{base}&q=%EA%B0%80%EB%82%98&frag=list"]
    assert got["stale"] == ["", "알림 묶음 0건+"]
    assert got["fresh"] == [["가나 묶음"], "알림 묶음 7건"]
    assert got["cleared"] == [f"{base}&frag=list", ["관제소 알림", "회의"], ""]
    assert got["late"] == [4, ["관제소 알림", "회의"]]


def test_notif_failure_keeps_the_list_and_says_so_until_it_is_right_again():
    got = _run(_NOTIF + r"""
      var r = {none: err()};
      W.type('관제소'); W.tick(); W.reqs[0].bad(500); await W.flush();
      r.http = [err(), titles(root), W.out.textContent];
      W.type('가'); W.tick(); W.reqs[1].fail(); await W.flush();
      r.net = [err(), side.querySelectorAll('[data-wd-ferr]').length];
      W.type('가나'); W.tick(); W.reqs[2].ok('조각 가나'); await W.flush();
      r.ok = [err(), titles(root)];
      W.type('가'); W.tick(); W.reqs[3].ok('로그인'); await W.flush();     // 표지 없는 200(다른 쪽이 왔다)도 실패다
      r.wrong = [!!err(), root.querySelectorAll('[data-title]').length];
      W.type('가나'); W.tick();                                          // 지금 목록이 그 글이면 받지 않고 줄만 걷는다
      r.synced = [err(), W.reqs.length, W.out.textContent];
      W.type('가'); W.tick(); W.type('가나'); W.tick(); W.reqs[4].fail(); await W.flush();
      r.late = err();                                                   // 떠난 글의 실패는 말하지 않는다
      return r;
    """)
    line = ["status", "필터 결과 목록을 받지 못했다 — 글을 고치면 다시 받는다", True]
    assert got["none"] is None
    assert got["http"] == [line, ["관제소 알림"], "알림 묶음 1건+"]
    assert got["net"] == [line, 1]
    assert got["ok"] == [None, ["가나 묶음"]]
    assert got["wrong"] == [True, 1]
    assert got["synced"] == [None, 4, "알림 묶음 7건"]
    assert got["late"] is None


_NOTIF_HEAD = r"""
  var more = function(){ return h('div', {'data-wd-nmore': ''}, [h('a', {href: '/wd/notifications?n=100', 'data-keepq': ''}, ['더 보기'])]); };
  var all = h('span', {'data-wd-readall': '', 'data-n': '1543'}, ['모두 읽음']), allB = h('button', {}, [all]);
  var unread = function(n){ return h('i', {'data-wd-unread': n}, []); };
  FRAG['조각 셈'] = function(){ return [mark('가', '70'), row('가 하나', '/n/1'), fzero('알림이'), unread('1234')]; };
  FRAG['조각 없음'] = function(){ return [mark('없', '0'), fzero('알림이'), unread('0')]; };
  var root = h('div', {'data-wd-nlist': ''}, [mark('', ''), row('가 하나', '/n/1'), more(), fzero('알림이')]);
  FRAG['조각 가'] = function(){ return [mark('가', '70'), row('가 하나', '/n/1'), more(), fzero('알림이')]; };
  FRAG['조각 끝'] = function(){ return [mark('가나', '1'), row('가나', '/n/1'), fzero('알림이')]; };
  var start = function(at, nodes){
    boot({nodes: (nodes || [allB]).concat([fbox(Object.assign({'data-wd-lst': '[data-wd-nlist]', 'data-unit': '알림 묶음'}, at)), root])});
    listfind();
  };
  var hid = function(){ var m = root.querySelector('[data-wd-nmore]'); return m ? m.hidden : null; };
"""


def test_notif_more_link_hides_until_the_list_is_for_the_typed_text():
    got = _run(_NOTIF_HEAD + r"""
      start({});
      var r = {idle: hid()};
      W.type('가'); r.typed = hid();
      W.type(''); r.back = hid();                                        // 받기 전에 지우면 목록은 이미 그 글이다
      W.type('가'); W.tick(); r.waiting = hid();
      W.reqs[0].ok('조각 가'); await W.flush(); r.served = hid();
      W.type('가나'); r.next = hid();
      W.tick(); W.reqs[1].bad(500); await W.flush(); r.failed = hid();      // 못 받았으면 옛 글의 다음 쪽을 열지 않는다
      W.type('가'); r.again = hid();
      W.type('가나'); W.tick(); W.reqs[2].ok('조각 끝'); await W.flush(); r.last = [hid(), W.out.textContent];
      return r;
    """)
    assert got == {"idle": False, "typed": True, "back": False, "waiting": True, "served": False, "next": True, "failed": True,
                   "again": False, "last": [None, "알림 묶음 1건"]}


def test_notif_read_all_names_its_target_count_only_while_filtering():
    got = _run(_NOTIF_HEAD + r"""
      start({});
      var r = [], say = function(){ r.push([all.textContent, !!allB.disabled]); };
      say();
      W.type('가'); say();                                                  // 목록이 아직 안 맞았다 — 수를 모르고 못 누른다
      W.tick(); W.reqs[0].ok('조각 셈'); await W.flush(); say();
      W.type('없'); W.tick(); W.reqs[1].ok('조각 없음'); await W.flush(); say();
      return r;
    """)
    assert got == [["모두 읽음", False], ["모두 읽음", True], ["1,234건 모두 읽음", False], ["0건 모두 읽음", True]]


def test_notif_read_all_ignores_blank_text():
    got = _run(_NOTIF_HEAD + r"""
      start({});
      W.type('  ');
      return [all.textContent, !!allB.disabled];
    """)
    assert got == ["모두 읽음", False]


def test_notif_opens_with_address_text_and_works_without_the_read_all_button():
    got = _run(_NOTIF_HEAD + r"""
      root.innerHTML = '조각 가';
      start({value: '가'}, []);                                           // 안 읽은 것이 없으면 단추가 없다
      var r = [hid(), W.out.textContent, W.reqs.length];
      W.type('가나'); r.push(hid());
      return r;
    """)
    assert got == [False, "알림 묶음 70건", 0, True]


def test_notif_swap_keeps_what_the_person_opened_and_the_focus():
    """조각은 1초 넘게 걸린다 — 그 사이 편 묶음과 연 「⋯」 메뉴가 저절로 닫히면 안 된다(판 4 리뷰). 새 조각에 없는 묶음은 버린다."""
    got = _run(_NOTIF_HEAD + r"""
      var fold = function(iid, t){ return h('details', {'data-iid': iid, 'data-title': t, 'class': 'ngrp'}, [t]); };
      var head = function(iid, t){ return h('div', {'data-iid': iid, 'data-title': t, 'class': 'ngrp'},
                                            [h('details', {'class': 'rowmenu'}, ['메뉴'])]); };
      var at = function(iid){ return root.querySelector('[data-iid="' + iid + '"]'); };
      root = h('div', {'data-wd-nlist': ''}, [mark('', ''), fold('1', '가 하나'), fold('2', '가 둘'), head('3', '가 셋'), fold('4', '가 넷'), fzero('알림이')]);
      FRAG['새 조각'] = function(){ return [mark('가', '3'), fold('1', '가 하나'), fold('2', '가 둘'), head('3', '가 셋'), fzero('알림이')]; };
      var calls = [];
      start({});
      W.win._focusKeep = {key: function(n){ calls.push(n === root); return 'k'; }, restore: function(n, k){ calls.push([n === root, k, at('1').open]); }};
      W.type('가');
      at('1').open = true; at('4').open = true; at('3').querySelector('details.rowmenu').open = true;
      var was = at('1');
      W.tick(); W.reqs[0].ok('새 조각'); await W.flush();
      return [at('1') !== was, !!at('1').open, !!at('2').open, !!at('3').querySelector('details.rowmenu').open, at('4'), calls];
    """)
    assert got == [True, True, False, True, None, [True, [True, "k", True]]]


def test_listfind_has_no_console_path_text():
    js = ui.LISTFIND_JS
    for p in ("/notifications", "/batch", "/meetings", "/issues", "/search"):
        assert p not in js, p


# ── 착지(이슈 #20485 6-1, 판단 31·58) ─────────────────────────────────────────

def test_tiles_land_on_at_tile():
    """주소 `at` 의 타일이 든 판을 고른 판으로 하고(`wdBatchPlaces` 가 있으면 그것으로, 없으면 판 탭 누르기), 필터가 가렸어도 보이게 한 뒤
    표시·초점(`wdLand.mark`)을 준다. 다른 타일에는 아무것도 안 한다."""
    got = _run(r"""
      function keyed(t, key){ var e = tile(t); e.at['data-key'] = key; return e; }
      function place(k, kids){ return h('details', {'data-bt-sec': '', 'data-place-key': k}, kids); }
      var t1 = keyed('가 배치', 'job-3'), t7 = keyed('나 배치', 'job-7'), t8 = keyed('다 배치', 'job-8');
      var p1 = place('claude', [t1]), p2 = place('edge', [h('details', {'class': 'bt-more'}, [t7, t8])]);
      var tab = function(k){ var a = h('a', {'class': 'tab', 'data-tab': k}, [k]); a.clicks = 0; a.click = function(){ a.clicks++; }; return a; };
      var tabs = h('nav', {'data-bt-tabs': ''}, [tab('claude'), tab('edge')]);
      var root = h('div', {'data-wd-tiles': ''}, [p1, p2]);
      var start = function(search, places){
        W = null;
        boot({nodes: [fbox({'data-wd-lst': '[data-wd-tiles]', 'data-unit': '배치'}), tabs, root, fzero('배치가')], search: search});
        var marks = [], calls = [];
        W.win.wdLand = {mark: function(el){ marks.push(el.getAttribute('data-key')); }};
        if (places) W.win.wdBatchPlaces = {phone: function(){ return places === 'phone'; },
          select: function(k){ calls.push(['select', k]); }, openOnly: function(k){ calls.push(['only', k]); }, fixTab: function(){}};
        listfind({pathname: '/batch', search: search});
        return {marks: marks, calls: calls};
      };
      var r = {};
      var a = start('?at=job-7', 'desk');
      r.desk = [a.marks, a.calls, p2.open || false];
      a = start('?at=job-7', 'phone');
      r.phone = [a.marks, a.calls];
      a = start('?at=job-7', null);
      r.tab = [a.marks, tabs.children.map(function(x){ return x.clicks; })];
      // 필터가 그 타일을 가려도(글이 안 맞음) 보인다
      a = start('?q=%EA%B0%80&at=job-8', 'desk');          // 「가」 — 가 배치만 맞는다
      r.filtered = [a.marks, t8.hidden, t7.hidden, t1.hidden];
      a = start('', 'desk'); r.none = [a.marks, a.calls];
      a = start('?at=job-99', 'desk'); r.missing = [a.marks, a.calls];
      return r;
    """)
    assert got["desk"] == [["job-7"], [["select", "edge"]], True]
    assert got["phone"] == [["job-7"], [["only", "edge"]]]
    assert got["tab"] == [["job-7"], [0, 1]]
    assert got["filtered"][0] == ["job-8"] and got["filtered"][1] is False and got["filtered"][3] is False
    assert got["none"] == [[], []] and got["missing"] == [[], []]
