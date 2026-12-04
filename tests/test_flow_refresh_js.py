"""web/flow.js 30초 갱신의 행동(이슈 #1181 리뷰) — node 위 가짜 DOM 으로 실제 스크립트를 돌린다.

지키는 것 셋:
- 갱신이 패널을 다시 받는 **사이에** 사람이 패널에 들어와 쓰기 시작했거나(포커스·바뀐 글) 이미지를 골랐으면
  (`data-unsent="1"`) 받은 패널로 갈지 않는다. 깨끗하면 종전대로 간다(두 상태를 함께 잰다).
- 작성칸 탭은 자리(ptab<id>-N)가 아니라 종류(cp-send·cp-log)로 되살린다 — 세션이 죽어 탭 순서가 바뀌어도
  사람이 고른 「기록」이 「세션에 보내기」로 튀지 않는다.
- 주소 해시 `#sel=issue-<번호>` 가 첫 행 대신 그 행의 패널을 연다(마킹의 서버 캡처가 그 패널을 찍게).
"""
import json

import ui
from test_sessionchat_js import _node

_HARNESS = r"""
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); }
function Cls(){ var s = {}; return {add: function(c){ s[c] = 1; }, remove: function(c){ delete s[c]; }, contains: function(c){ return !!s[c]; }}; }
function boot(o){
  o = o || {};
  var W = {calls: [], swaps: 0, intervals: [], timers: []};
  var doc = {readyState: 'complete', visibilityState: 'visible', activeElement: null, listeners: {},
    addEventListener: function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); },
    querySelector: function(s){
      if (s === '[data-pane=list]') return W.list;
      if (s === '[data-pane=detail]') return pane;
      if (o.openFold && s.indexOf('[data-pane=list] details[open]') === 0) return {};   /* 목록 안 접이가 열려 있다 */
      return null;
    },
    getElementById: function(id){ return pane.radios.filter(function(r){ return r.id === id; })[0] || null; },
    createElement: function(t){
      return {set innerHTML(h){ this.content = {firstElementChild: makeList(h)}; }};
    }};
  doc.body = {closest: function(){ return null; }};
  doc.activeElement = doc.body;
  function row(key){
    /* 숨으면(hidden — 화면 거르기) offsetParent 가 null 이고 closest('[hidden]') 이 그 행이다(진짜 브라우저와 같다) */
    var r = {key: key, hidden: false, classList: Cls(), isConnected: true,
      getAttribute: function(a){ return a === 'data-key' ? key : null; },
      hasAttribute: function(){ return true; },
      closest: function(s){ return s === '[hidden]' ? (r.hidden ? r : null) : r; }};
    Object.defineProperty(r, 'offsetParent', {get: function(){ return r.hidden ? null : {}; }});
    return r;
  }
  function makeList(h){
    var keys = h.replace(/^LIST:/, '').split(',').filter(Boolean), rows = keys.map(row), l;
    l = {rows: rows,
      querySelector: function(s){
        if (s === '.sel[data-key]') return rows.filter(function(r){ return r.classList.contains('sel'); })[0] || null;
        var m = /^\[data-key="([^"]+)"\]$/.exec(s);
        if (m) return rows.filter(function(r){ return r.key === m[1]; })[0] || null;
        return null;
      },
      querySelectorAll: function(s){
        if (s === '.sel') return rows.filter(function(r){ return r.classList.contains('sel'); });
        return rows;
      },
      contains: function(r){ return rows.indexOf(r) >= 0; },
      matches: function(s){ return s === '[data-pane=list]'; },
      getAttribute: function(){ return null; },
      replaceWith: function(n){ W.list = n; }};
    return l;
  }
  /* 패널 — 서버 조각 대신 'PANEL:<종류>,<종류>' 를 받아 작성칸 탭 라디오·pane·글 칸을 짓는다(composer_tabs 와 같은 꼴) */
  var pane = {hidden: true, radios: [], panes: [], fields: [], unsent: false, html: '', decForms: [], decMark: {mark: 'dirty'},
    parentElement: {setAttribute: function(){}, removeAttribute: function(){}},
    contains: function(el){ return !!el && el.owner === pane; },
    querySelector: function(s){
      if (s === '[data-unsent="1"]') return pane.unsent ? {} : null;
      /* 결정 판에서 고른 것을 바꿨다(decpanel.js) — 표지만(decDirty) 또는 결정 판 가짜 폼(decForms)의 표지 */
      if (s === '[data-dirty]') return pane.decDirty || pane.decForms.some(function(f){ return f.dirty; }) ? {} : null;
      var m = /^\.cpane\[data-tab="([^"]+)"\]$/.exec(s);
      if (m) return pane.panes.filter(function(p){ return p.tab === m[1]; })[0] || null;
      m = /^\.cpane\.(cp-[a-z]+)$/.exec(s);
      if (m) return pane.panes.filter(function(p){ return p.className.indexOf(m[1]) >= 0; })[0] || null;
      return null;
    },
    querySelectorAll: function(s){
      if (s === 'input[type=radio][id]:checked') return pane.radios.filter(function(r){ return r.checked; });
      if (s === 'form[data-dkey]') return pane.decForms;
      /* 표지 — 판 표지만(decDirty → pane.decMark, 답한 판 뿌리가 품는 것)과 결정 판 가짜 폼의 표지 */
      if (s === '[data-dirty]') return (pane.decDirty ? [pane.decMark] : []).concat(pane.decForms.filter(function(f){ return f.dirty; }));
      if (s === '[data-unsent="1"]') return pane.unsent ? [{}] : [];
      if (/^textarea,/.test(s)) return pane.fields;
      return [];
    }};
  Object.defineProperty(pane, 'innerHTML', {get: function(){ return pane.html; }, set: function(h){
    W.swaps++; pane.html = h; pane.unsent = false; pane.decDirty = false; pane.decForms = [];
    var m = /^PANEL:(\d+):(.*)$/.exec(h), id = m && m[1];
    pane.radios = []; pane.panes = []; pane.fields = [];
    if (!m) return;                                     /* 패널 조각이 아닌 글(이슈 없는 세션·빈 고름 안내) */
    m[2].split(',').forEach(function(kind, i){
      var r = {id: 'ptab' + id + '-' + (i + 1), className: 'ctab', owner: pane, _c: i === 0};
      Object.defineProperty(r, 'checked', {get: function(){ return r._c; }, set: function(v){
        if (v) pane.radios.forEach(function(x){ x._c = false; });
        r._c = !!v; }});
      pane.radios.push(r);
      pane.panes.push({tab: r.id, className: 'cpane cp' + (i + 1) + ' cp-' + kind, getAttribute: function(){ return r.id; }});
    });
    pane.fields = [{owner: pane, value: '', defaultValue: '', closest: function(){ return this; }, tagName: 'TEXTAREA'}];
  }});
  W.list = makeList(o.rows || 'LIST:issue-7,issue-8');
  W.pane = pane; W.doc = doc;
  W.checkedKind = function(){
    var r = pane.radios.filter(function(x){ return x.checked; })[0];
    var p = r && pane.panes.filter(function(q){ return q.tab === r.id; })[0];
    return p ? /cp-([a-z]+)/.exec(p.className)[1] : null;
  };
  function fetch(url){ return new Promise(function(res, rej){ W.calls.push({url: url, res: res, rej: rej}); }); }
  W.reply = function(c, text, status){ status = status || 200;
    c.res({ok: status < 300, status: status, text: function(){ return Promise.resolve(text); }}); };
  W.fail = function(c){ c.rej(new Error('net')); };          /* 연결이 끊겼다 */
  W.last = function(re){ return W.calls.filter(function(c){ return re.test(c.url); }).pop(); };
  var win = {addEventListener: function(){}, matchMedia: function(){ return {matches: true, addEventListener: function(){}}; }};
  W.win = win;
  new Function('window', 'document', 'location', 'fetch', 'setTimeout', 'clearTimeout', 'setInterval', SRC)(
    win, doc, {search: '', hash: o.hash || ''}, fetch,
    function(f){ W.timers.push(f); return W.timers.length; }, function(){},
    function(f){ W.intervals.push(f); return 1; });
  W.runTimers = function(){ var t = W.timers; W.timers = []; t.forEach(function(f){ f(); }); };
  return W;
}
/* 첫 패널을 띄우고 30초 갱신 한 번을 패널 요청이 나간 데까지 돌린다 → 그 패널 요청 */
async function refreshUntilPanelRequest(w, kinds){
  w.runTimers(); await flush();
  w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
  w.intervals[0](); await flush();
  w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7,issue-8'); await flush();
  return w.last(/\/panel$/);
}
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.FLOW_JS)};\n" + _HARNESS
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e);"
                   " process.exit(3); });")


def test_refresh_does_not_swap_a_panel_that_became_dirty_while_loading():
    got = _run(r"""
      var r = {};
      async function one(dirty){
        var w = boot(), c = await refreshUntilPanelRequest(w);
        var before = w.swaps, panelCalls = w.calls.filter(function(x){ return /\/panel$/.test(x.url); }).length;
        if (dirty === 'focus') w.doc.activeElement = w.pane.fields[0];
        if (dirty === 'typed') w.pane.fields[0].value = '쓰는 중';
        if (dirty === 'image') w.pane.unsent = true;
        w.reply(c, 'PANEL:7:send,log'); await flush();
        return [panelCalls, w.swaps - before];
      }
      r.clean = await one('');
      r.focus = await one('focus');
      r.typed = await one('typed');
      r.image = await one('image');
      return r;
    """)
    # 패널 요청은 두 번(처음·갱신) 나갔다. 깨끗하면 갈고(1), 그 사이 더러워졌으면 안 간다(0).
    assert got == {"clean": [2, 1], "focus": [2, 0], "typed": [2, 0], "image": [2, 0]}


def test_refresh_restores_the_composer_tab_by_kind_not_position():
    got = _run(r"""
      var w = boot(), r = {};
      var c = await refreshUntilPanelRequest(w);
      /* 사람이 「기록」(둘째 자리, cp-log)을 골랐다. 그 사이 세션이 죽어 새 패널은 기록이 첫 자리다 */
      w.doc.getElementById('ptab7-2').checked = true;
      w.reply(c, 'PANEL:7:log,send'); await flush();
      r.dead = w.checkedKind();
      /* 반대로 세션에 보내기를 보던 중 세션이 다시 살아 순서가 바뀌어도 그 탭이다 */
      w.doc.getElementById('ptab7-2').checked = true;     // 지금 둘째 = send
      w.intervals[0](); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7,issue-8'); await flush();
      w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
      r.alive = w.checkedKind();
      return r;
    """)
    assert got == {"dead": "log", "alive": "send"}


def test_sel_query_opens_that_rows_panel_instead_of_the_first():
    got = _run(r"""
      var r = {};
      var w = boot({hash: '#sel=issue-8'}); w.runTimers(); await flush();
      r.sel = w.calls.map(function(c){ return c.url; });
      var w2 = boot(); w2.runTimers(); await flush();
      r.plain = w2.calls.map(function(c){ return c.url; });
      var w3 = boot({hash: '#sel=issue-99'}); w3.runTimers(); await flush();
      r.missing = w3.calls.map(function(c){ return c.url; });
      return r;
    """)
    assert got == {"sel": ["/issues/8/panel"], "plain": ["/issues/7/panel"], "missing": ["/issues/7/panel"]}


def test_panel_dirty_check_has_no_session_chat_branch():
    """흐름 패널에는 세션 대화가 없다(이슈 #2245 — 대화 면이 맡는다) — 30초 갱신의 「손댄 것」 검사에 `#sessionchat` 갈래가
    없다(위로 올린 스크롤·확인 칸·고른 보기 표지는 대화 면 몫이다). 안 낸 글·`data-unsent` 검사는 위 시험이 잰다."""
    js = ui.FLOW_JS
    dirty = js[js.index("function dirty(except){"):js.index("var stale")]
    assert "#sessionchat" not in dirty and "data-scrolled" not in dirty and ".confirm" not in dirty
    assert "data-unsent" in dirty


def test_filter_refresh_is_forced_past_an_open_fold():
    """거르기 칸의 받기(`window._wfRefresh`)는 목록 안 접이가 열려 있어도 목록을 바꾼다 — 30초 갱신은 그때 건너뛰지만, 거르기가
    건너뛰면 치는 글이 아무 일도 안 하고 Enter 가 걸러지기 전 목록에서 골랐다(리뷰 Important 2)."""
    got = _run(r"""
      var w = boot({openFold: true}), r = {};
      w.runTimers(); await flush();
      w.intervals[0](); await flush();
      r.interval = w.calls.filter(function(c){ return /\/issues\/flow/.test(c.url); }).length;
      var p = w.win._wfRefresh(); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-9'); await p;
      r.forced = w.list.rows.map(function(x){ return x.key; });
      return r;
    """)
    assert got == {"interval": 0, "forced": ["issue-9"]}


_FOLLOW = r"""
  async function ready(){
    var w = boot(); w.runTimers(); await flush();
    w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
    return w;
  }
  function sel(w){ return w.list.rows.filter(function(x){ return x.classList.contains('sel'); }).map(function(x){ return x.key; }); }
  function panels(w){ return w.calls.filter(function(c){ return /\/panel$/.test(c.url); }).map(function(c){ return c.url; }); }
  function nosel(w){ return /data-nosel/.test(w.pane.html) && w.pane.html.indexOf('고른 이슈가 없다 — 거른 목록에서 행을 고르면 여기 선다') >= 0; }
  async function filtered(w, rows){
    var p = w.win._wfRefresh(); await flush();
    w.reply(w.last(/\/issues\/flow$/), rows); await p; await flush();
  }
"""


def test_filter_that_drops_the_selected_row_moves_selection_and_panel_to_the_first_hit():
    """키보드 층 판단 36 앞 절(이슈 #2368) — 거르기 칸의 받기가 고른 행(7)을 뺀 목록을 끼우면 고름과 상세 칸이 걸린 첫 행(8)으로
    간다. 고른 행이 남아 있으면 그대로다(패널을 다시 받지 않는다)."""
    got = _run(_FOLLOW + r"""
      var r = {}, w = await ready();
      await filtered(w, 'LIST:issue-7,issue-9');
      r.kept = {sel: sel(w), panels: panels(w)};
      await filtered(w, 'LIST:issue-8,issue-9');
      r.moved = {sel: sel(w), panels: panels(w)};
      w.reply(w.last(/\/panel$/), 'PANEL:8:send,log'); await flush();
      r.html = w.pane.html;
      return r;
    """)
    assert got["kept"] == {"sel": ["issue-7"], "panels": ["/issues/7/panel"]}
    assert got["moved"] == {"sel": ["issue-8"], "panels": ["/issues/7/panel", "/issues/8/panel"]}
    assert got["html"] == "PANEL:8:send,log"


def test_filter_with_no_hits_leaves_only_the_no_selection_line_in_the_panel():
    """0건이면 상세 칸에 「고른 이슈가 없다 — 거른 목록에서 행을 고르면 여기 선다」 한 줄만 — 글 칸·결정 답 단추가 없다. 고름도
    풀려, 거르기를 풀면 걸린 첫 행의 패널이 다시 선다."""
    got = _run(_FOLLOW + r"""
      var r = {}, w = await ready();
      await filtered(w, 'LIST:');
      r.none = {nosel: nosel(w), fields: w.pane.fields.length, radios: w.pane.radios.length, sel: sel(w), panels: panels(w)};
      await filtered(w, 'LIST:issue-7,issue-8');
      r.back = {sel: sel(w), panels: panels(w)};
      return r;
    """)
    assert got["none"] == {"nosel": True, "fields": 0, "radios": 0, "sel": [], "panels": ["/issues/7/panel"]}
    assert got["back"] == {"sel": ["issue-7"], "panels": ["/issues/7/panel", "/issues/7/panel"]}


def test_screen_filter_hiding_the_selected_row_follows_at_once():
    """화면 거르기(issuefind.js localFilter)가 고른 행을 숨기고 `window._wfFollow` 를 부르면 서버 조각을 기다리지 않고 따라온다 —
    숨은 행은 걸린 행이 아니다. 모두 숨으면 안내 한 줄."""
    got = _run(_FOLLOW + r"""
      var r = {}, w = await ready();
      w.list.rows[0].hidden = true; w.win._wfFollow(); await flush();
      r.one = {sel: sel(w), panels: panels(w)};
      w.list.rows[1].hidden = true; w.win._wfFollow(); await flush();
      r.none = {nosel: nosel(w), sel: sel(w)};
      return r;
    """)
    assert got["one"] == {"sel": ["issue-8"], "panels": ["/issues/7/panel", "/issues/8/panel"]}
    assert got["none"] == {"nosel": True, "sel": []}


def test_filter_does_not_throw_away_unsent_text_in_the_panel():
    """패널 작성칸에 안 낸 글이 있으면 거르기가 고른 행을 빼도 패널을 갈지 않는다 — 글을 지우지 않는다(30초 갱신과 같은 지킴)."""
    got = _run(_FOLLOW + r"""
      var w = await ready();
      w.pane.fields[0].value = '쓰는 중';
      await filtered(w, 'LIST:issue-8');
      return {panels: panels(w), html: w.pane.html, typed: w.pane.fields[0].value};
    """)
    assert got == {"panels": ["/issues/7/panel"], "html": "PANEL:7:send,log", "typed": "쓰는 중"}


# ── 패널 결정 판(이슈 #2344 판 4, #2280 판단 83·85) ─────────────────────────

def test_refresh_keeps_a_panel_whose_decision_board_was_touched_or_is_sending():
    """30초 갱신은 결정 판에서 고른 것을 바꾼 패널(`[data-dirty]`, decpanel.js)과 판에서 낸 답이 10초 유예 중인 패널
    (`esqSwipe.pending()`)을 갈지 않는다 — 고른 보기를 잃거나, 접힌 판을 갈아 되돌리기가 판을 못 되살린다. 깨끗하면 간다."""
    got = _run(r"""
      var r = {};
      async function one(state){
        var w = boot(), c = await refreshUntilPanelRequest(w), before = w.swaps;
        if (state === 'touched') w.pane.decDirty = true;
        w.win.esqSwipe = {pending: function(){ return state === 'pending'; }};
        w.reply(c, 'PANEL:7:send,log'); await flush();
        return w.swaps - before;
      }
      r.clean = await one('');
      r.touched = await one('touched');
      r.pending = await one('pending');
      return r;
    """)
    assert got == {"clean": 1, "touched": 0, "pending": 0}


def test_answered_from_the_panel_board_refetches_panel_and_list():
    """decpanel.js 가 패널 판의 답이 받아졌다고 부르면(`_wfAnswered(판 뿌리)`) 고른 행의 패널을 다시 받아 간다 — 판에서 고른
    표지(dirty)가 있어도 간다(답이 나갔다). 목록도 한 번 받고, 그 받기는 패널을 또 받지 않는다. 뿌리가 패널 밖(폰 시트의
    원본 행)이면 목록만 받는다."""
    got = _run(r"""
      function n(w, re){ return w.calls.filter(function(c){ return re.test(c.url); }).length; }
      async function ready(){
        var w = boot(); w.runTimers(); await flush();
        w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
        return w;
      }
      /* 답한 판의 뿌리 — 판의 고른 표지(decMark)를 품는다 */
      function root(w){ return {owner: w.pane, contains: function(el){ return el === w.pane.decMark; }}; }
      var r = {}, w = await ready();
      w.pane.decDirty = true;
      var p0 = n(w, /\/panel$/), l0 = n(w, /\/issues\/flow$/);
      w.win._wfAnswered(root(w)); await flush();
      w.reply(w.last(/\/panel$/), 'PANEL:7:log'); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7,issue-8'); await flush();
      r.mine = {panels: n(w, /\/panel$/) - p0, lists: n(w, /\/issues\/flow$/) - l0, html: w.pane.html,
                sel: w.list.rows.filter(function(x){ return x.classList.contains('sel'); }).map(function(x){ return x.key; })};
      var w2 = await ready(), p2 = n(w2, /\/panel$/);
      w2.win._wfAnswered({owner: null}); await flush();
      r.elsewhere = {panels: n(w2, /\/panel$/) - p2, lists: n(w2, /\/issues\/flow$/)};
      return r;
    """)
    assert got["mine"] == {"panels": 1, "lists": 1, "html": "PANEL:7:log", "sel": ["issue-7"]}
    assert got["elsewhere"] == {"panels": 0, "lists": 1}


def test_answer_link_inside_the_panel_focuses_the_decision_board():
    """패널 상태 줄의 「답하기」(`…#idec`)는 상세로 가지 않고 그 패널 결정 판의 고른 보기에 포커스를 준다(목록 행의 것과 같다).
    폼 칸에는 tabindex 를 달지 않는다(Tab 순서에서 빠지지 않게)."""
    got = _run(r"""
      var w = boot(); w.runTimers(); await flush();
      w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
      var focused = null, tabbed = false;
      var radio = {matches: function(s){ return /input/.test(s); }, hasAttribute: function(){ return false; },
                   setAttribute: function(){ tabbed = true; }, focus: function(){ focused = 'radio'; },
                   scrollIntoView: function(){}};
      var form = {querySelector: function(s){ return /:checked/.test(s) ? radio : null; }};
      var q = w.pane.querySelector;
      w.pane.querySelector = function(s){ return s === 'form[data-dkey]' ? form : q(s); };
      var a = {owner: w.pane}, prevented = false;
      var ev = {target: {closest: function(s){ return s === 'a[href$="#idec"]' ? a : null; }}, button: 0,
                preventDefault: function(){ prevented = true; }};
      w.doc.listeners.click.forEach(function(f){ f(ev); }); await flush();
      return {prevented: prevented, focused: focused, tabbed: tabbed, panels: w.calls.length};
    """)
    assert got == {"prevented": True, "focused": "radio", "tabbed": False, "panels": 1}


_BOARD = r"""
  function board(k){
    var root = {lines: [], btn: {disabled: false},
      querySelector: function(s){ return s === '.rp-gone' && root.lines.length ? {} : null; },
      querySelectorAll: function(s){ return s === '[data-dp-go]' ? [root.btn] : []; }};
    var f = {dirty: true, parentNode: root, getAttribute: function(a){ return a === 'data-dkey' ? k : null; },
      insertAdjacentHTML: function(where, h){ root.lines.push([where, h]); },
      removeAttribute: function(a){ if (a === 'data-dirty') f.dirty = false; }};
    return f;
  }
  /* 30초 갱신 한 번 — 패널 요청의 응답은 answer(w, 요청) 가 낸다 */
  async function cycle(w, answer){
    w.intervals[0](); await flush();
    w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7,issue-8'); await flush();
    answer(w, w.last(/\/panel$/)); await flush(); await flush();
  }
  function text(t, status){ return function(w, c){ w.reply(c, t, status); }; }
  function broken(w, c){ w.fail(c); }
  /* 첫 패널을 띄우고 판을 손댄 채(dirty) — focusOnly 면 판은 깨끗하고 패널 안 단추·보기에 포커스만(글 칸이면 갱신 자체를
     건너뛴다) — 갱신 두 번 */
  async function one(answer, focusOnly){
    var w = boot(); w.runTimers(); await flush();
    w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
    var f = board('dec-7'); w.pane.decForms = [f];
    if (focusOnly) { f.dirty = false; w.doc.activeElement = {owner: w.pane, closest: function(){ return null; }}; }
    var before = w.swaps;
    await cycle(w, answer);
    var r = {swapped: w.swaps - before, html: w.pane.html, lines: f.parentNode.lines.length,
             locked: f.parentNode.btn.disabled, dirty: f.dirty};
    if (focusOnly) w.doc.activeElement = w.doc.body;
    await cycle(w, answer);
    r.nextSwapped = w.swaps - before;
    return r;
  }
  /* 성한 패널 조각 — 판이 빠진 것(그새 답했다)과 판이 그대로인 것 */
  var PANEL = '<div class="wf-panel" data-panel="7"><h2>#7</h2><p>열린 결정 없음</p></div>';
  var STILL = '<div class="wf-panel" data-panel="7"><form class="dp" data-dkey="dec-7"></form></div>';
"""


def test_touched_board_answered_elsewhere_gets_the_line_and_a_locked_button():
    """판단 85 — 판에서 고른 것을 바꿔(data-dirty) 30초 갱신이 패널을 갈지 않아도 패널은 받아 본다. 받은 성한 조각에 그 판의 열쇠
    (`data-dkey="dec-7"`)가 없으면(그 사이 다른 곳에서 답했다) 판 위에 「이미 답했다 — 다른 곳에서」 한 줄, 주 단추 잠금, 고른 표지를
    떼어 다음 갱신이 패널을 간다. 열쇠가 그대로면 아무것도 안 하고 판을 지킨다(두 상태)."""
    got = _run(_BOARD + r"""
      var w = boot(); w.runTimers(); await flush();
      w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
      var f = board('dec-7'); w.pane.decForms = [f];
      await cycle(w, text(PANEL));
      return {gone: await one(text(PANEL)), line: f.parentNode.lines, still: await one(text(STILL))};
    """)
    assert got["gone"] == {"swapped": 0, "html": "PANEL:7:send,log", "lines": 1, "locked": True, "dirty": False,
                           "nextSwapped": 1}
    assert got["line"] == [["beforebegin", '<p class="rp-gone" role="status">이미 답했다 — 다른 곳에서</p>']]
    assert got["still"] == {"swapped": 0, "html": "PANEL:7:send,log", "lines": 0, "locked": False, "dirty": True,
                            "nextSwapped": 0}


def test_kept_panel_survives_a_failed_refresh():
    """지키는 패널(판을 손댔거나 패널에 포커스가 있다)은 갱신의 패널 받기가 끊겨도(fetch 거절) 「상세를 불러오지 못했다」 상자로
    갈지 않는다 — 안 낸 글·고른 보기를 잃지 않는다. 지킬 것이 없는 패널은 종전대로 그 상자(두 상태)."""
    got = _run(_BOARD + r"""
      var r = {dirty: await one(broken), focus: await one(broken, true)};
      var w = boot(); w.runTimers(); await flush();
      w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
      await cycle(w, broken);
      r.clean = /상세를 불러오지 못했다/.test(w.pane.html);
      return r;
    """)
    assert got["dirty"] == {"swapped": 0, "html": "PANEL:7:send,log", "lines": 0, "locked": False, "dirty": True,
                            "nextSwapped": 0}
    assert {k: got["focus"][k] for k in ("swapped", "html", "lines", "locked")} == {
        "swapped": 0, "html": "PANEL:7:send,log", "lines": 0, "locked": False}
    assert got["clean"] is True


def test_error_or_alert_response_does_not_count_as_answered_elsewhere():
    """갈지 않는 패널에 온 것이 성한 패널 조각이 아니면(5xx, `flow_view._panel_fail` 경고 상자 — 200 으로 온다) 결정이 그새
    답해졌다고 보지 않는다 — 줄·잠금 없고 고른 표지도 그대로다. 성한 조각일 때만 잠근다(위 시험)."""
    got = _run(_BOARD + r"""
      var FAIL = '<div class="wf-panel" data-panel="7"><div class="alert"><b>상세를 만들 수 없다</b>깨짐</div></div>';
      return {e502: await one(text('<h1>502 Bad Gateway</h1>', 502)), e500panel: await one(text(PANEL, 500)),
              alert: await one(text(FAIL))};
    """)
    keep = {"swapped": 0, "html": "PANEL:7:send,log", "lines": 0, "locked": False, "dirty": True, "nextSwapped": 0}
    assert got == {"e502": keep, "e500panel": keep, "alert": keep}


def test_answered_board_keeps_unsent_compose_text_and_only_locks_the_board():
    """리뷰 I2 — 패널 판의 답이 받아졌을 때(`_wfAnswered(판 뿌리)`) 판 밖 작성칸에 쓰던 글이 있거나 판 밖 칸에 포커스가 있으면
    패널을 갈지 않는다(쓰던 글이 지워지지 않는다). 패널은 받아 보고, 받은 조각에 그 판이 없으면 판만 「이미 답했다」로 잠근다.
    판 안의 고른 표지(data-dirty)는 답으로 나갔으니 재지 않는다 — 작성칸이 비면 종전대로 패널을 간다(세 상태)."""
    got = _run(_BOARD + r"""
      function n(w, re){ return w.calls.filter(function(c){ return re.test(c.url); }).length; }
      async function one(state){
        var w = boot(); w.runTimers(); await flush();
        w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
        var f = board('dec-7'); w.pane.decForms = [f];
        var root = {owner: w.pane, contains: function(el){ return el === f; }};
        if (state === 'text') w.pane.fields[0].value = '쓰던 글';
        if (state === 'focus') w.doc.activeElement = {owner: w.pane, closest: function(){ return null; }};
        var p0 = n(w, /\/panel$/), before = w.swaps;
        w.win._wfAnswered(root); await flush();
        w.reply(w.last(/\/panel$/), PANEL); await flush();
        w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7,issue-8'); await flush(); await flush();
        return {panels: n(w, /\/panel$/) - p0, swapped: w.swaps - before, text: (w.pane.fields[0] || {}).value,
                lines: f.parentNode.lines.length, locked: f.parentNode.btn.disabled};
      }
      return {text: await one('text'), focus: await one('focus'), clean: await one('')};
    """)
    assert got["text"] == {"panels": 1, "swapped": 0, "text": "쓰던 글", "lines": 1, "locked": True}
    assert got["focus"] == {"panels": 1, "swapped": 0, "text": "", "lines": 1, "locked": True}
    assert got["clean"]["panels"] == 1 and got["clean"]["swapped"] == 1
