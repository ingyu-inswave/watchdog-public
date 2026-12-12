"""나눠 싣는 목록 엔진(`wdFilter.paged`)과 web/listfind.js(배치·알림 엔진, 이슈 #20007 판 4) — node 위 가짜 DOM 으로 실제 스크립트를
돌린다. 하네스는 `test_filterbox_js` 것을 쓰고 여기서는 조각 갈기(`innerHTML`)와 `fetch` 만 더한다.

지키는 것(계획 `specs/2026-12-07-screen-find-pan4-plan.md` 「공용 계약에 더하는 것」):
- `paged` — 표지(`data-wd-total`·`data-q`)가 지금 글이면 그 수, 아니면 「n건+」. 맞았으면 안 받고, 안 맞은 Enter 는 받고 나서 고른다.
- `eng.url` 이 글자면 그 주소를 싣는다.
- 배치 — 보이는 첫 타일만 `tabindex=0`, Enter 는 타일 머리를 눌러 펼치고 타일에 포커스. 접힌 묶음은 거르는 동안만 편다(이슈 #2310).
- 알림 — 지금 주소의 `q` 를 바꿔 조각을 받고, 늦은 답은 버리고, 실패하면 목록을 둔 채 한 줄을 세운다. 글과 목록이 안 맞은 동안
  「더 보기」를 숨기고, 글이 있으면 「n건 모두 읽음」이다.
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


def test_batch_repo_lines_follow_the_names_of_the_jobs_they_moved():
    """설정 화면 카드로 옮긴 잡(이슈 #20168)은 타일이 없다 — 그 이름을 치면 카드로 잇는 저장소 줄이 남고 0건 줄은 안 선다."""
    got = _run(r"""
      var line = function(rk, find){ return h('a', {'class': 'bt-mq', href: '/settings#merge-' + rk, 'data-wd-mq': find}, [rk]); };
      var a = line('edge', 'EdgeSquare edge 개발 push edge-push'), b = line('wd', '관제소 wd 야간 repo.wd.nightly');
      var lines = h('div', {'data-wd-mqs': ''}, [a, b]);
      var grid = h('div', {'data-wd-tiles': ''}, [tile('개시 알림', true), tile('push 회고')]);
      boot({nodes: [lines, h('div', {}, [fbox({'data-wd-lst': '[data-wd-tiles]', 'data-unit': '배치'})]), grid, fzero('배치가')]});
      listfind();
      var look = function(){ return [a.hidden, b.hidden, lines.hidden, W.out.textContent, W.zero.hidden, titles(grid).join()]; };
      var r = {};
      W.type('edge-push'); r.moved = look();
      W.type('push'); r.both = look();
      W.type('없는 배치'); r.none = look();
      W.type(''); r.back = look();
      return r;
    """)
    assert got["moved"] == [False, True, False, "배치 1건", True, ""]
    assert got["both"] == [False, True, False, "배치 2건", True, "push 회고"]
    assert got["none"] == [True, True, True, "배치 0건", False, ""]
    assert got["back"] == [False, False, False, "", True, "개시 알림,push 회고"]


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
    line = ["status", "거른 목록을 받지 못했다 — 글을 고치면 다시 받는다", True]
    assert got["none"] is None
    assert got["http"] == [line, ["관제소 알림"], "알림 묶음 1건+"]
    assert got["net"] == [line, 1]
    assert got["ok"] == [None, ["가나 묶음"]]
    assert got["wrong"] == [True, 1]
    assert got["synced"] == [None, 4, "알림 묶음 7건"]
    assert got["late"] is None


_NOTIF_HEAD = r"""
  var more = function(){ return h('div', {'data-wd-nmore': ''}, [h('a', {href: '/wd/notifications?n=100', 'data-keepq': ''}, ['더 보기'])]); };
  var all = h('span', {'data-wd-readall': '', 'data-n': '1543'}, ['모두 읽음']);
  var root = h('div', {'data-wd-nlist': ''}, [mark('', ''), row('가 하나', '/n/1'), more(), fzero('알림이')]);
  FRAG['조각 가'] = function(){ return [mark('가', '70'), row('가 하나', '/n/1'), more(), fzero('알림이')]; };
  FRAG['조각 끝'] = function(){ return [mark('가나', '1'), row('가나', '/n/1'), fzero('알림이')]; };
  var start = function(at, nodes){
    boot({nodes: (nodes || [all]).concat([fbox(Object.assign({'data-wd-lst': '[data-wd-nlist]', 'data-unit': '알림 묶음'}, at)), root])});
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
      var r = [all.textContent];
      W.type('가'); r.push(all.textContent);
      W.type('  '); r.push(all.textContent);                               // 공백뿐인 글은 거르기가 아니다
      W.type('없'); r.push(all.textContent);
      W.key('Escape'); r.push(all.textContent);
      return r;
    """)
    assert got == ["모두 읽음", "1,543건 모두 읽음", "모두 읽음", "1,543건 모두 읽음", "모두 읽음"]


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
