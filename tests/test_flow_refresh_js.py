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
      return null;
    },
    getElementById: function(id){ return pane.radios.filter(function(r){ return r.id === id; })[0] || null; },
    createElement: function(t){
      return {set innerHTML(h){ this.content = {firstElementChild: makeList(h)}; }};
    }};
  doc.body = {closest: function(){ return null; }};
  doc.activeElement = doc.body;
  function row(key){
    var r = {key: key, classList: Cls(), offsetParent: {}, isConnected: true,
      getAttribute: function(a){ return a === 'data-key' ? key : null; },
      hasAttribute: function(){ return true; },
      closest: function(){ return r; }};
    return r;
  }
  function makeList(h){
    var keys = h.replace(/^LIST:/, '').split(','), rows = keys.map(row), l;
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
  var pane = {hidden: true, radios: [], panes: [], fields: [], unsent: false, html: '',
    parentElement: {setAttribute: function(){}, removeAttribute: function(){}},
    contains: function(el){ return !!el && el.owner === pane; },
    querySelector: function(s){
      if (s === '[data-unsent="1"]') return pane.unsent ? {} : null;
      var m = /^\.cpane\[data-tab="([^"]+)"\]$/.exec(s);
      if (m) return pane.panes.filter(function(p){ return p.tab === m[1]; })[0] || null;
      m = /^\.cpane\.(cp-[a-z]+)$/.exec(s);
      if (m) return pane.panes.filter(function(p){ return p.className.indexOf(m[1]) >= 0; })[0] || null;
      return null;
    },
    querySelectorAll: function(s){
      if (s === 'input[type=radio][id]:checked') return pane.radios.filter(function(r){ return r.checked; });
      if (/^textarea,/.test(s)) return pane.fields;
      return [];
    }};
  Object.defineProperty(pane, 'innerHTML', {get: function(){ return pane.html; }, set: function(h){
    W.swaps++; pane.html = h; pane.unsent = false;
    var m = /^PANEL:(\d+):(.*)$/.exec(h), id = m[1];
    pane.radios = []; pane.panes = [];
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
  function fetch(url){ return new Promise(function(res){ W.calls.push({url: url, res: res}); }); }
  W.reply = function(c, text){ c.res({ok: true, status: 200, text: function(){ return Promise.resolve(text); }}); };
  W.last = function(re){ return W.calls.filter(function(c){ return re.test(c.url); }).pop(); };
  var win = {addEventListener: function(){}, matchMedia: function(){ return {matches: true, addEventListener: function(){}}; }};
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
    dirty = js[js.index("function dirty(){"):js.index("var stale")]
    assert "#sessionchat" not in dirty and "data-scrolled" not in dirty and ".confirm" not in dirty
    assert "data-unsent" in dirty
