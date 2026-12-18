"""web/flow.js 30초 갱신의 행동(이슈 #1181 리뷰) — node 위 가짜 DOM 으로 실제 스크립트를 돌린다.

지키는 것:
- 갱신이 패널을 다시 받는 **사이에** 사람이 패널에 들어와 쓰기 시작했거나(포커스·바뀐 글) 이미지를 골랐으면
  (`data-unsent="1"`) 받은 패널로 갈지 않는다. 깨끗하면 종전대로 간다(두 상태를 함께 잰다).
- 작성칸 탭은 자리(ptab<id>-N)가 아니라 종류(cp-send·cp-log)로 되살린다 — 세션이 죽어 탭 순서가 바뀌어도
  사람이 고른 「기록」이 「세션에 보내기」로 튀지 않는다.
- 동작 판은 부를 때만 선다(이슈 #20145) — 열자마자 받는 패널은 주소 해시 `#sel=issue-<번호>` 가 가리킨 행의 것뿐이다(마킹의 서버
  캡처가 그 패널을 찍게). 닫혀 있으면 갱신이 패널을 받지 않고, 거르기가 그 행을 숨기면 닫는다.
- 손이 목록에서 막 움직였으면 목록 갈기를 미루고, 갈고 나서 400ms 는 목록의 누름을 먹는다(판단 33).
"""
import json

import flow_view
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
      if (o.dom && s.charAt(0) === '#') return o.dom.ids[s.slice(1)] || null;
      if (o.dom && s === '[data-wsegs] [data-wseg=resv]') return o.dom.seg.resv;
      if (s === '[data-pane=list]') return W.list;
      if (s === '[data-pane=detail]') return pane;
      if (s === '[data-wd-filter]') return 'filter' in o ? {value: o.filter} : null;
      if (s === 'a[data-unl]') return W.unl || null;                 /* 요약 줄 끝 「안 정함 n · 어긋남 m」 링크(o.unl 이 있을 때만) */
      if (o.openFold && s.indexOf('[data-pane=list] details[open]') === 0) return {};   /* 목록 안 접이가 열려 있다 */
      return null;
    },
    querySelectorAll: function(s){ if (o.dom) return o.dom.root.querySelectorAll(s); return s === 'a[data-wtab]' ? W.tabEls : []; },   /* 제목 줄 탭(o.dom 은 접이·나눔 가짜 뿌리 — 문서가 곧 뿌리)(o.tabs 가 있을 때만) */
    getElementById: function(id){ if (o.dom && o.dom.ids[id]) return o.dom.ids[id]; return pane.radios.filter(function(r){ return r.id === id; })[0] || null; },
    createElement: function(t){
      if (t !== 'template') return El(t);              /* 경고 상자 같은 보통 요소 */
      return {set innerHTML(h){ this.content = {firstElementChild: makeList(h)}; }};
    },
    createTextNode: function(t){ return {text: String(t)}; }};
  /* 보통 요소 — 자식·속성·글·눌림 처리기만 든다(목록 받기 실패 경고가 쓴다) */
  function El(t){
    var e = {tagName: t.toUpperCase(), children: [], attrs: {}, className: '', textContent: '', on: {}, removed: false,
      appendChild: function(c){ e.children.push(c); return c; },
      setAttribute: function(a, v){ e.attrs[a] = String(v); },
      getAttribute: function(a){ return a in e.attrs ? e.attrs[a] : null; },
      addEventListener: function(k, f){ e.on[k] = f; },
      remove: function(){ e.removed = true; }};
    return e;
  }
  /* 목록 뿌리의 부모의 부모 — 실패 경고는 목록 칸 앞에 선다(목록 뿌리는 갱신마다 갈리니 그 밖에) */
  W.inserted = [];
  var cols = {parentElement: {insertBefore: function(n){ W.inserted.push(n); }}};
  doc.body = {closest: function(){ return null; }};
  doc.activeElement = doc.body;
  function row(key){
    /* 숨으면(hidden — 화면 거르기) offsetParent 가 null 이고 closest('[hidden]') 이 그 행이다(진짜 브라우저와 같다) */
    var r = {key: key, hidden: false, classList: Cls(), isConnected: true,
      getAttribute: function(a){ return a === 'data-key' ? key : null; },
      hasAttribute: function(){ return true; }, focus: function(){ doc.activeElement = r; },
      closest: function(s){ return s === '[hidden]' ? (r.hidden ? r : null) : /data-key/.test(s) ? r : null; }};
    Object.defineProperty(r, 'offsetParent', {get: function(){ return r.hidden ? null : {}; }});
    return r;
  }
  function makeList(h){
    /* 목록 뿌리가 아닌 조각(서버의 경고 상자 — 200 으로 온다) */
    if (/^<div class="alert"/.test(h)) return {matches: function(){ return false; }, textContent: h.replace(/<[^>]+>/g, '')};
    /* 'LIST:<열쇠>,… TAB:<탭> TABS:<json> UN:<수> MIS:<수>' — TAB·TABS 는 뿌리 속성 data-tab·data-tabcount(이슈 #20145 판 3 → #20152 판 1), UN·MIS 는 data-unpicked·data-mis(빈칸 없는 글) */
    var parts = h.split(' '), at = {};
    parts.slice(1).forEach(function(p){ var i = p.indexOf(':'); at[{TAB: 'data-tab', TABS: 'data-tabcount', UN: 'data-unpicked', MIS: 'data-mis'}[p.slice(0, i)]] = p.slice(i + 1); });
    var keys = parts[0].replace(/^LIST:/, '').split(',').filter(Boolean), rows = keys.map(row), l;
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
      getAttribute: function(a){ return a in at ? at[a] : null; }, parentElement: cols,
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
  /* 제목 줄 탭(o.tabs = {work: 처음 수, …} — 키 차례대로 탭) — 서버 꼴(flow_view.tabs_html)의 뼈대: 탭 줄(`data-badtip`·`data-todayword`)
     안 a[data-wtab], 수 칸은 [data-tn] 이 든 html 조각(스크립트가 insertAdjacentHTML 로 붙인다) */
  W.tabEls = [];
  if (o.tabs) {
    W.nav = El('nav');
    W.nav.attrs['data-badtip'] = '문제 {n} — 탭을 누르면 빨간 행';
    W.nav.attrs['data-todayword'] = '오늘 ';
    W.tabEls = Object.keys(o.tabs).map(function(k){
      var a = El('a');
      a.attrs['data-wtab'] = k;
      a.parentNode = W.nav;
      a.focus = function(){ doc.activeElement = a; };
      a.closest = function(s){ return s === 'a[data-wtab]' ? a : s === '[data-badtip]' ? W.nav : null; };
      a.querySelector = function(s){
        return s === '[data-tn]' ? a.children.filter(function(c){ return !c.removed && /\sdata-tn\b/.test(c.html || ''); })[0] || null : null; };
      a.insertAdjacentHTML = function(where, h){ if (where === 'beforeend') a.appendChild({html: h, remove: function(){ this.removed = true; }}); };
      if (o.tabs[k]) a.insertAdjacentHTML('beforeend', '<span class="wf-tn" data-tn>' + o.tabs[k] + '</span>');
      return a;
    });
    W.nav.querySelectorAll = function(s){ return s === 'a[data-wtab]' ? W.tabEls : []; };
    /* 탭마다 지금 수 칸의 html — 없으면 null */
    W.tabs = function(){
      var out = {};
      W.tabEls.forEach(function(a){ var tn = a.querySelector('[data-tn]'); out[a.attrs['data-wtab']] = tn ? tn.html : null; });
      return out;
    };
  }
  /* 머리 링크(o.unl = {pre: 앞 낱말, text: 처음 글, hidden}) — 서버 꼴(flow_view.unpicked_link)의 뼈대: 속성 data-unl 이 앞 낱말, 글은 [data-unl-t] 칸 */
  if (o.unl) {
    W.unl = El('a');
    W.unl.attrs['data-unl'] = o.unl.pre || '';
    W.unl.hidden = !!o.unl.hidden;
    W.unlT = El('span');
    W.unlT.textContent = o.unl.text || '';
    W.unl.querySelector = function(s){ return s === '[data-unl-t]' ? W.unlT : null; };
  }
  W.key = function(k){
    var hit = false, ev = {key: k, preventDefault: function(){ hit = true; }, stopPropagation: function(){}};
    (doc.listeners.keydown || []).concat(win.listeners.keydown || []).forEach(function(f){ f(ev); });
    return hit;
  };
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
  var win = {listeners: {}, addEventListener: function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); },
    matchMedia: function(){ return {matches: !!o.phone, addEventListener: function(){}}; }};
  W.win = win;
  new Function('window', 'document', 'location', 'fetch', 'setTimeout', 'clearTimeout', 'setInterval', SRC)(
    win, doc, {search: o.search || '', hash: o.hash || ''}, fetch,
    function(f){ W.timers.push(f); return W.timers.length; }, function(){},
    function(f){ W.intervals.push(f); return 1; });
  W.runTimers = function(){ var t = W.timers; W.timers = []; t.forEach(function(f){ f(); }); };
  /* 화면을 열고 i 번째 행의 동작 판을 부른다(점 셋·키와 같은 손잡이) */
  W.call = function(i){ W.runTimers(); win._wfPanel.open(W.list.rows[i || 0]); };
  /* 목록 안에서 온 사건 하나 — 막혔으면 true */
  W.fire = function(type, detail){
    var hit = false, stop = false, r = W.list.rows[0], ev = {type: type, detail: detail, button: 0, target: r,
      preventDefault: function(){ hit = true; }, stopPropagation: function(){ stop = true; }};
    (win.listeners[type] || []).concat(doc.listeners[type] || []).forEach(function(f){ if (!stop) f(ev); });
    return hit;
  };
  return W;
}
/* 첫 행의 판을 부르고 30초 갱신 한 번을 패널 요청이 나간 데까지 돌린다 → 그 패널 요청 */
async function refreshUntilPanelRequest(w, kinds){
  w.call(); await flush();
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


def test_only_the_sel_hash_opens_a_panel_by_itself():
    got = _run(r"""
      async function urls(o){ var w = boot(o); w.runTimers(); await flush();
        return [w.calls.map(function(c){ return c.url; }), w.win._wfPanel.isOpen(), w.win._wfPanel.key()]; }
      return {sel: await urls({hash: '#sel=issue-8'}), plain: await urls(), missing: await urls({hash: '#sel=issue-99'}),
              phone: await urls({hash: '#sel=issue-8', phone: true})};
    """)
    shut = [[], False, ""]
    assert got == {"sel": [["/issues/8/panel"], True, "issue-8"], "plain": shut, "missing": shut, "phone": shut}


def test_refresh_leaves_a_closed_panel_alone():
    """판이 닫혀 있으면 30초 갱신은 목록만 받는다. 닫는 사이에 온 패널 조각은 버린다 — 닫은 판이 되살아나지 않는다."""
    got = _run(r"""
      var w = boot(), r = {};
      w.runTimers(); w.intervals[0](); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7,issue-8'); await flush();
      r.shut = w.calls.map(function(c){ return c.url; });
      w.call(); await flush();
      var c = w.last(/\/panel$/);
      w.win._wfPanel.close(true);
      w.reply(c, 'PANEL:7:send,log'); await flush();
      r.late = [w.pane.hidden, w.pane.html, w.win._wfPanel.isOpen(), w.doc.activeElement === w.list.rows[0],
                w.list.rows[0].classList.contains('sel')];
      return r;
    """)
    assert got == {"shut": ["/issues/flow"], "late": [True, "", False, True, False]}


def test_a_row_that_left_the_list_keeps_its_panel_and_is_marked_again_when_it_returns():
    """판단 41 — 30초 갱신으로 행이 사라져도 판은 남는다(남이 한 일로 읽던 것이 사라지지 않는다). 돌아오면 다시 그 행이 고른 행이다."""
    got = _run(r"""
      var w = boot(), r = {};
      w.call(); await flush(); w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
      async function turn(rows){ w.intervals[0](); await flush(); w.reply(w.last(/\/issues\/flow$/), rows); await flush();
        return [w.pane.html, w.win._wfPanel.key(), w.list.rows.filter(function(x){ return x.classList.contains('sel'); }).map(function(x){ return x.key; })]; }
      r.gone = await turn('LIST:issue-8');
      r.back = await turn('LIST:issue-8,issue-7');
      return r;
    """)
    assert got == {"gone": ["PANEL:7:send,log", "issue-7", []], "back": ["PANEL:7:send,log", "issue-7", ["issue-7"]]}


def test_list_swap_waits_for_the_hand_and_then_swallows_presses():
    """판단 33 — 목록 위에서 마우스나 손가락이 1초 안에 움직였으면 갈기를 미룬다. 멈추면 갈고, 계속 움직여도 5초면 간다. 갈고 나서
    400ms 는 목록의 누름(가운데 단추도)을 먹되 키보드가 낸 누름(detail 0)은 먹지 않는다. 거르기 칸의 받기는 미루지 않는다."""
    got = _run(r"""
      var T = 1e6; Date.now = function(){ return T; };
      function keys(w){ return w.list.rows.map(function(x){ return x.key; }).join(); }
      async function arrive(w){ w.intervals[0](); await flush(); w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-9'); await flush(); }
      async function pass(w, ms, type){ for (var t = 0; t < ms; t += 100) { T += 100; if (type) w.fire(type); w.runTimers(); await flush(); } }
      var r = {}, w = boot(); w.runTimers();
      await arrive(w); r.idle = keys(w);
      r.eat = [w.fire('click', 1), w.fire('auxclick', 1), w.fire('click', 0)];
      T += 399; r.eat.push(w.fire('click', 1)); T += 1; r.eat.push(w.fire('click', 1));
      for (var type of ['pointermove', 'touchmove']) {
        w = boot(); w.runTimers(); w.fire(type); T += 900;
        await arrive(w); var now = keys(w); await pass(w, 300); r[type] = [now, keys(w)]; }
      w = boot(); w.runTimers(); w.fire('pointermove');
      await arrive(w); await pass(w, 4500, 'pointermove'); r.moving = keys(w); await pass(w, 1000, 'pointermove'); r.cap = keys(w);
      w = boot(); w.runTimers(); w.fire('pointermove');
      var p = w.win._wfRefresh(); await flush(); w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-9'); await p;
      r.forced = keys(w);
      return r;
    """)
    was = "issue-7,issue-8"
    assert got == {"idle": "issue-9", "eat": [True, True, False, True, False], "pointermove": [was, "issue-9"], "touchmove": [was, "issue-9"],
                   "moving": was, "cap": "issue-9", "forced": "issue-9"}


def test_panel_dirty_check_has_no_session_chat_branch():
    """흐름 패널에는 세션 대화가 없다(이슈 #2245 — 대화 면이 맡는다) — 30초 갱신의 「손댄 것」 검사에 `#sessionchat` 갈래가
    없다(위로 올린 스크롤·확인 칸·고른 보기 표지는 대화 면 몫이다). 안 낸 글·`data-unsent` 검사는 위 시험이 잰다."""
    js = ui.FLOW_JS
    dirty = js[js.index("function dirty(except){"):js.index("function setStale(")]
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


def test_forced_fresh_refresh_passes_an_open_menu_but_a_plain_one_waits():
    """셸 받기 손잡이(`wdFresh.refresh(why, forced)`)가 forced 를 잇는다(이슈 #20179 판 4 리뷰 고침 1회차) — 보는 저장소를 바꾼 뒤의 받기
    (web/scope.js 가 forced 로 부른다)는 열린 접이·행 메뉴가 있어도 목록을 갈고 참을 돌려준다. 비강제 받기(미는 변경)와 30초 갱신은 그때
    건너뛰고, 손잡이는 미룸(`'later'`)을 돌려준다 — 성공으로 읽히지 않게."""
    got = _run(r"""
      var w = boot({openFold: true}), r = {};
      w.runTimers(); await flush();
      w.intervals[0](); await flush();
      r.tick = w.calls.filter(function(c){ return /\/issues\/flow/.test(c.url); }).length;
      var p = w.win.wdFresh.refresh('push', false); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-5'); r.plain = await p;
      r.after_plain = w.list.rows.map(function(x){ return x.key; });
      p = w.win.wdFresh.refresh('scope', true); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-9'); r.forced = await p;
      r.rows = w.list.rows.map(function(x){ return x.key; });
      return r;
    """)
    assert got["tick"] == 0 and got["plain"] == "later" and "issue-5" not in got["after_plain"]
    assert got["forced"] is True and got["rows"] == ["issue-9"]


def test_list_swap_reapplies_the_in_page_filter_on_the_new_root():
    """조각 갱신이 목록 뿌리를 갈아 낀 **직후** 지금 글로 화면 거르기를 다시 건다(`_wfindApply`, 이슈 #20145 판 3) — 받는 사이 글이
    더 바뀌어도 앞 글의 서버 층이 새 뿌리에 남지 않게. 갈아 끼우기 전에 부르면 옛 뿌리에 거는 것이다."""
    got = _run(r"""
      var w = boot({}), r = {};
      w.win._wfindApply = function(){ r.at = w.list.rows.map(function(x){ return x.key; }); r.n = (r.n || 0) + 1; };
      var p = w.win._wfRefresh(); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-9'); await p;
      return r;
    """)
    assert got == {"at": ["issue-9"], "n": 1}


_FOLLOW = r"""
  async function ready(){
    var w = boot(); w.call(); await flush();
    w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
    return w;
  }
  function panels(w){ return w.calls.filter(function(c){ return /\/panel$/.test(c.url); }).map(function(c){ return c.url; }); }
  function now(w){ return {open: w.win._wfPanel.isOpen(), hidden: w.pane.hidden, html: w.pane.html, panels: panels(w),
    sel: w.list.rows.filter(function(x){ return x.classList.contains('sel'); }).map(function(x){ return x.key; })}; }
  async function filtered(w, rows){
    var p = w.win._wfRefresh(); await flush();
    w.reply(w.last(/\/issues\/flow$/), rows); await p; await flush();
  }
"""


def test_filter_that_drops_the_row_closes_its_panel():
    """판단 41 — 거르기가 판을 연 행을 빼면(서버 조각) 또는 숨기면(issuefind.js localFilter → `window._wfFollow`) 판을 닫는다. 다른
    행으로 옮기지 않는다. 행이 남아 있으면 그대로다. 거르기를 풀어도 저절로 열리지 않는다."""
    got = _run(_FOLLOW + r"""
      var r = {}, w = await ready();
      await filtered(w, 'LIST:issue-7,issue-9'); r.kept = now(w);
      await filtered(w, 'LIST:issue-8,issue-9'); r.dropped = now(w);
      await filtered(w, 'LIST:issue-7,issue-8'); r.back = now(w);
      w = await ready(); w.list.rows[1].hidden = true; w.win._wfFollow(); r.otherHid = now(w);
      w.list.rows[0].hidden = true; w.win._wfFollow(); r.hid = now(w);
      return r;
    """)
    on = {"open": True, "hidden": False, "html": "PANEL:7:send,log", "panels": ["/issues/7/panel"], "sel": ["issue-7"]}
    off = {"open": False, "hidden": True, "html": "", "panels": ["/issues/7/panel"], "sel": []}
    assert got == {"kept": on, "dropped": off, "back": off, "otherHid": on, "hid": off}


def test_filter_closes_the_panel_even_with_unsent_text():
    """판단 40·41 — 안 낸 글은 그 탭에 적혀 있으니(`wd:pd:<번호>`, 되살리기는 tests/test_flow_undo_js.py) 거르기가 판을 연 행을 빼면 글이
    있어도 묻지 않고 닫는다."""
    got = _run(_FOLLOW + r"""
      var w = await ready();
      w.pane.fields[0].value = '쓰는 중';
      await filtered(w, 'LIST:issue-8');
      return {panels: panels(w), html: w.pane.html, hidden: w.pane.hidden};
    """)
    assert got == {"panels": ["/issues/7/panel"], "html": "", "hidden": True}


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
        var w = boot(); w.call(); await flush();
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
    var w = boot(); w.call(); await flush();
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
      var w = boot(); w.call(); await flush();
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
      var w = boot(); w.call(); await flush();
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
    got = _run((_BOARD + r"""
      var FAIL = __FAIL__;
      return {e502: await one(text('<h1>502 Bad Gateway</h1>', 502)), e500panel: await one(text(PANEL, 500)),
              alert: await one(text(FAIL))};
    """).replace("__FAIL__", json.dumps(flow_view._panel_fail(7, "상세를 만들 수 없다", "깨짐"), ensure_ascii=False)))
    keep = {"swapped": 0, "html": "PANEL:7:send,log", "lines": 0, "locked": False, "dirty": True, "nextSwapped": 0}
    assert got == {"e502": keep, "e500panel": keep, "alert": keep}


def test_answered_board_keeps_unsent_compose_text_and_only_locks_the_board():
    """리뷰 I2 — 패널 판의 답이 받아졌을 때(`_wfAnswered(판 뿌리)`) 판 밖 작성칸에 쓰던 글이 있거나 판 밖 칸에 포커스가 있으면
    패널을 갈지 않는다(쓰던 글이 지워지지 않는다). 패널은 받아 보고, 받은 조각에 그 판이 없으면 판만 「이미 답했다」로 잠근다.
    판 안의 고른 표지(data-dirty)는 답으로 나갔으니 재지 않는다 — 작성칸이 비면 종전대로 패널을 간다(세 상태)."""
    got = _run(_BOARD + r"""
      function n(w, re){ return w.calls.filter(function(c){ return re.test(c.url); }).length; }
      async function one(state){
        var w = boot(); w.call(); await flush();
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


def test_fresh_hook_refreshes_in_place_and_keeps_the_open_panel():
    """미는 변경(이슈 #20004, web/fresh.js 가 부르는 `wdFresh.refresh`) — 맨 `/issues` 는 reload 하지 않고 30초 갱신과 같은
    길로 목록과 고른 행의 패널을 다시 받는다. 고른 행이 첫 행이 아니어도(주소에 없다) 그 행이 고른 채 남는다."""
    got = _run(r"""
      var w = boot({hash: '#sel=issue-8'}); w.runTimers(); await flush();
      w.reply(w.last(/\/panel$/), 'PANEL:8:send,log'); await flush();
      var r = {hook: typeof (w.win.wdFresh && w.win.wdFresh.refresh)};
      var n = w.calls.length;
      w.win.wdFresh.refresh('push'); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7,issue-8'); await flush();
      r.urls = w.calls.slice(n).map(function(c){ return c.url; });
      r.sel = w.list.rows.filter(function(x){ return x.classList.contains('sel'); }).map(function(x){ return x.key; });
      return r;
    """)
    assert got == {"hook": "function", "urls": ["/issues/flow", "/issues/8/panel"], "sel": ["issue-8"]}


def test_failed_refresh_keeps_the_list_and_shows_time_retry_and_reason():
    """판단 31 — 목록 받기가 끊기거나(연결·5xx) 목록이 아닌 조각(경고 상자)이 오면 목록은 그대로 두고, 목록 칸 앞에 경고 한 장:
    「새 목록을 받지 못했다 — 아래는 HH:MM 에 받은 목록이다」(마지막으로 받은 시각 — 쪽 첫 그림도 한 번) + 「다시 받기」 + 「까닭」
    접이(원문). 다시 실패하면 같은 장을 고치고(겹쳐 쌓지 않는다), 받으면 걷는다."""
    got = _run(r"""
      var RD = Date, T = [8, 11];
      Date = function(){ return new RD(2026, 11, 6, T[0], T[1], 0); }; Date.now = RD.now;
      function txt(e){ return (e.textContent || e.text || '') + (e.children || []).map(txt).join(''); }   /* 글 마디(createTextNode)는 text */
      function find(e, tag){ if (e.tagName === tag) return e;
        for (var i = 0; i < (e.children || []).length; i++) { var f = find(e.children[i], tag); if (f) return f; } return null; }
      function card(w){ var e = w.inserted[w.inserted.length - 1];
        return {n: w.inserted.length, removed: e.removed, role: e.getAttribute('role'), text: txt(e),
                head: txt(e.children[0]), why: txt(find(e, 'DETAILS')), btn: txt(find(e, 'BUTTON')),
                icon: txt(find(e, 'SPAN'))}; }
      var w = boot(), r = {};
      w.call(); await flush();
      w.reply(w.last(/\/panel$/), 'PANEL:7:send,log'); await flush();
      var first = w.list;
      w.intervals[0](); await flush();
      w.fail(w.last(/\/issues\/flow$/)); await flush();
      r.net = card(w); r.kept = w.list === first;
      T = [8, 20];
      w.intervals[0](); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7'); await flush();
      r.okRemoved = w.inserted[0].removed;
      w.intervals[0](); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'oops', 500); await flush();
      r.e500 = card(w);
      var calls = w.calls.length;
      find(w.inserted[1], 'BUTTON').on.click(); await flush();
      r.retried = w.calls.length > calls && /\/issues\/flow$/.test(w.calls[w.calls.length - 1].url);
      w.reply(w.last(/\/issues\/flow$/), '<div class="alert"><b>차례별 보기를 새로 받지 못했다</b>db 잠김</div>'); await flush();
      r.alert = card(w);
      w.intervals[0](); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7'); await flush();
      r.last = card(w);
      return r;
    """)
    head = "새 목록을 받지 못했다 — 아래는 {} 에 받은 목록이다refresh다시 받기"
    assert got["net"]["head"] == "report_problem" + head.format("08:11") and got["net"]["role"] == "alert"
    assert got["net"]["why"] == "까닭연결 실패 (net)" and got["net"]["btn"] == "refresh다시 받기" and got["kept"] is True
    assert got["okRemoved"] is True
    assert got["e500"]["n"] == 2 and got["e500"]["head"].endswith(head.format("08:20"))     # 마지막 받은 시각
    assert got["e500"]["why"] == "까닭응답 500" and got["e500"]["removed"] is False
    assert got["retried"] is True
    assert got["alert"]["n"] == 2 and got["alert"]["why"] == "까닭차례별 보기를 새로 받지 못했다db 잠김"   # 같은 장을 고친다
    assert got["last"]["removed"] is True and "30초 뒤" not in json.dumps(got, ensure_ascii=False)


def test_refresh_redraws_tab_counts_from_the_fragment():
    """제목 줄 탭(이슈 #20145 판 3 작업 3 → #20152 판 1 탭 둘) — 30초 조각 뿌리의 `data-tabcount` 로 탭 옆 수와 문제 표지를 고친다. 0 이면
    수 칸이 사라지고, 문제가 있으면 수 앞에 채운 경고(`msr msr--fill`, 읽지 않는다)와 nav 의 `data-badtip` 올림 글."""
    got = _run(r"""
      var w = boot({tabs: {work: 1, mine: 0}}), r = {};
      r.before = w.tabs();
      w.intervals[0](); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7 TAB:work TABS:{"work":[2,1],"mine":[0,0]}'); await flush();
      r.after = w.tabs();
      w.intervals[0](); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7 TAB:work TABS:{"work":[3,0],"mine":[0,0]}'); await flush();
      r.again = w.tabs();
      w.intervals[0](); await flush();
      w.reply(w.last(/\/issues\/flow$/), '<div class="alert"><b>못 받았다</b></div>'); await flush();
      r.kept = w.tabs();
      return r;
    """)
    tn = '<span class="wf-tn" data-tn>{}</span>'.format
    assert got["before"] == {"work": tn(1), "mine": None}
    # 서버 `tab_num` 과 같은 꼴이다(앞 빈칸만 다르다 — 링크가 flex 라 보이는 사이는 gap 이다)
    assert got["after"] == {"work": flow_view.tab_num({"n": 2, "bad": 1}), "mine": None}
    assert got["after"]["work"] == ('<span class="wf-tn" data-tn title="문제 1 — 탭을 누르면 빨간 행">'
                                    '<span class="msr msr--fill" aria-hidden="true">warning</span>2</span>')
    assert got["again"] == {"work": tn(3), "mine": None}
    assert tn(3) == flow_view.tab_num({"n": 3, "bad": 0})
    assert got["kept"] == got["again"]                     # 목록이 아닌 조각은 탭도 그대로


def test_refresh_redraws_mine_tab_today_count():
    """「내가 할 일」 탭(이슈 #20152 판 1) — 조각의 수가 3 이면 그 탭 칸이 「오늘 3」으로 다시 지어진다(서버 `tab_num` 과 같은 꼴, 「오늘 」은
    탭 줄 `data-todayword`). 0 이면 칸이 없다."""
    got = _run(r"""
      var w = boot({tabs: {work: 0, mine: 0}}), r = {};
      w.intervals[0](); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7 TAB:work TABS:{"work":[0,0],"mine":[3,0]}'); await flush();
      r.after = w.tabs();
      w.intervals[0](); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-7 TAB:work TABS:{"work":[1,0],"mine":[0,0]}'); await flush();
      r.zero = w.tabs();
      return r;
    """)
    assert got["after"] == {"work": None, "mine": flow_view.tab_num({"n": 3, "bad": 0}, today=True)}
    assert got["after"]["mine"] == '<span class="wf-tn" data-tn><span class="wf-tnw">오늘 </span>3</span>'
    assert got["zero"] == {"work": flow_view.tab_num({"n": 1, "bad": 0}), "mine": None}


def test_fragment_url_keeps_the_tab():
    """조각 주소가 지금 탭을 싣는다(#20145 판 3 작업 2 리뷰 → #20152 판 1) — 목록 뿌리 `data-tab="mine"` 이면 `t=mine`, 작업이면 안 싣는다.
    거르기 글과 함께면 `?q=…&t=mine`. 걷은 기술지원 탭(#20243 판 3)의 옛 뿌리 `data-tab="field"` 는 `t` 를 안 싣는다. 안 실으면
    `/issues?t=mine` 이 30초 뒤나 거르기 첫 글자에 작업 탭으로 돌아간다."""
    got = _run(r"""
      var r = {};
      var w = boot({rows: 'LIST:issue-7 TAB:field'}); w.intervals[0](); await flush();
      r.old = w.calls[w.calls.length - 1].url;
      w = boot({rows: 'LIST:issue-7'}); w.intervals[0](); await flush();
      r.plain = w.calls[w.calls.length - 1].url;
      w = boot({rows: 'LIST:issue-7', filter: '현장 2'}); w.win._wfRefresh(); await flush();
      r.q = w.calls[w.calls.length - 1].url;
      w = boot({rows: 'LIST:issue-7 TAB:mine'}); w.intervals[0](); await flush();
      r.mine = w.calls[w.calls.length - 1].url;
      w = boot({rows: 'LIST:issue-7 TAB:mine', filter: '현장'}); w.win._wfRefresh(); await flush();
      r.mineq = w.calls[w.calls.length - 1].url;
      return r;
    """)
    assert got == {"old": "/issues/flow", "plain": "/issues/flow", "q": "/issues/flow?q=%ED%98%84%EC%9E%A5%202",
                   "mine": "/issues/flow?t=mine", "mineq": "/issues/flow?q=%ED%98%84%EC%9E%A5&t=mine"}


def test_arrow_keys_walk_the_tabs_and_stop_at_the_ends():
    """탭에 포커스가 있으면 ← → 가 탭 사이를 옮긴다(판단 30 — 새 키 없음). 끝에서는 멈추고 키를 먹는다. Enter 는 링크 그대로라
    스크립트가 손대지 않는다. 포커스가 탭 밖이면 키를 건드리지 않는다(본문 ← → 는 지금처럼 키 층의 보기 바꾸기)."""
    got = _run(r"""
      var w = boot({tabs: {work: 1, mine: 0}}), t = w.tabEls, r = {};
      function at(){ return t.indexOf(w.doc.activeElement); }
      t[0].focus();
      r.right = [w.key('ArrowRight'), at()];
      r.end = [w.key('ArrowRight'), at()];
      r.left = [w.key('ArrowLeft'), at()];
      r.enter = w.key('Enter');
      w.doc.activeElement = w.doc.body;
      r.body = w.key('ArrowRight');
      return r;
    """)
    assert got == {"right": [True, 1], "end": [True, 1], "left": [True, 0], "enter": False, "body": False}


def test_fragment_url_keeps_the_peek():
    """조각 주소가 지금 주소의 잠시 보기(`repo=`, 이슈 #20179 판 4)를 잇는다 — 30초 갱신과 거르기 칸 받기 둘 다. 안 이으면 잠시 본
    범위가 30초 뒤 기억한 범위로 돌아간다. 빈 `repo=` 는 잠시 보기가 아니라 싣지 않는다. 값은 주소에 있던 글 그대로 싣는다."""
    got = _run(r"""
      var r = {};
      var w = boot({rows: 'LIST:issue-7', search: '?repo=edge'}); w.intervals[0](); await flush();
      r.work = w.calls[w.calls.length - 1].url;
      w = boot({rows: 'LIST:issue-7', filter: '현장', search: '?repo=edge-vapid'}); w.win._wfRefresh(); await flush();
      r.q = w.calls[w.calls.length - 1].url;
      w = boot({rows: 'LIST:issue-7', search: '?repo=&x=1'}); w.intervals[0](); await flush();
      r.blank = w.calls[w.calls.length - 1].url;
      w = boot({rows: 'LIST:issue-7', search: '?norepo=1&xrepo=edge'}); w.intervals[0](); await flush();
      r.other = w.calls[w.calls.length - 1].url;
      return r;
    """)
    assert got == {"work": "/issues/flow?repo=edge", "q": "/issues/flow?q=%ED%98%84%EC%9E%A5&repo=edge-vapid",
                   "blank": "/issues/flow", "other": "/issues/flow"}


def test_fragment_url_keeps_the_chip():
    """조각 주소가 주소의 「내 요청」 칩(`asked=1`, 이슈 #20525 판 2)을 잇는다 — 안 이으면 30초 갱신이 칩을 끈 목록으로 갈아 버린다. `1` 밖의 값은
    꺼짐이다. 거르기 칸은 번호 주소 꼴 글 대신 빈 글을 실어 받을 수 있다."""
    got = _run(r"""
      var r = {};
      var w = boot({rows: 'LIST:issue-7', search: '?asked=1'}); w.intervals[0](); await flush();
      r.on = w.calls[w.calls.length - 1].url;
      w = boot({rows: 'LIST:issue-7', filter: '현장', search: '?q=x&asked=1&repo=edge'}); w.win._wfRefresh(); await flush();
      r.q = w.calls[w.calls.length - 1].url;
      w = boot({rows: 'LIST:issue-7', filter: '#12', search: '?asked=1'}); w.win._wfRefresh(''); await flush();
      r.jump = w.calls[w.calls.length - 1].url;
      w = boot({rows: 'LIST:issue-7', search: '?asked=10&xasked=1'}); w.intervals[0](); await flush();
      r.other = w.calls[w.calls.length - 1].url;
      return r;
    """)
    assert got == {"on": "/issues/flow?asked=1", "q": "/issues/flow?q=%ED%98%84%EC%9E%A5&repo=edge&asked=1", "jump": "/issues/flow?asked=1",
                   "other": "/issues/flow"}


def test_refresh_redraws_the_head_unpicked_link():
    """머리 링크 「안 정함 n · 어긋남 m」(이슈 #20179 판 5 작업 2) — 30초 조각 뿌리의 `data-unpicked`·`data-mis` 로 글을 갈고, 둘 다 0 이면 숨기고
    다시 생기면 켠다. 앞 낱말 「전체」는 링크의 `data-unl` 그대로. 속성이 하나라도 없으면(못 센 조각) 링크는 그대로다."""
    got = _run(r"""
      var w = boot({unl: {pre: '', text: '안 정함 19'}}), r = {};
      function go(h){ w.intervals[0](); return flush().then(function(){ w.reply(w.last(/\/issues\/flow$/), h); return flush(); }); }
      await go('LIST:issue-7 UN:19 MIS:4');
      r.mis = [w.unlT.textContent, w.unl.hidden];
      await go('LIST:issue-7 UN:1234 MIS:0');
      r.thousands = [w.unlT.textContent, w.unl.hidden];
      await go('LIST:issue-7 UN:0 MIS:3');
      r.misOnly = [w.unlT.textContent, w.unl.hidden];
      await go('LIST:issue-7 UN:0 MIS:0');
      r.gone = [w.unlT.textContent, w.unl.hidden];
      await go('LIST:issue-7 UN:5 MIS:0');
      r.back = [w.unlT.textContent, w.unl.hidden];
      await go('LIST:issue-7 UN:9');                       /* 어긋남을 못 센 조각 */
      r.half = [w.unlT.textContent, w.unl.hidden];
      await go('LIST:issue-7');                            /* 두 수 다 없는 조각 */
      r.none = [w.unlT.textContent, w.unl.hidden];
      var v = boot({unl: {pre: '전체 ', text: '전체 안 정함 19'}});
      w = v;
      await go('LIST:issue-7 UN:20 MIS:2');
      r.pre = [v.unlT.textContent, v.unl.hidden];
      var x = boot({});                                    /* 링크가 없는 화면(폰 머리·「안 정함」을 보는 중) */
      x.intervals[0](); await flush(); x.reply(x.last(/\/issues\/flow$/), 'LIST:issue-7 UN:3 MIS:1'); await flush();
      r.noLink = x.unl === undefined;
      return r;
    """)
    assert got["mis"] == ["안 정함 19 · 어긋남 4", False]
    assert got["thousands"] == ["안 정함 1,234", False]
    assert got["misOnly"] == ["안 정함 0 · 어긋남 3", False]
    assert got["gone"] == ["안 정함 0", True]                      # 숨는다(서버가 둘 다 0 으로 세운 숨은 링크와 같은 글)
    assert got["back"] == ["안 정함 5", False]
    assert got["half"] == got["none"] == ["안 정함 5", False]
    assert got["pre"] == ["전체 안 정함 20 · 어긋남 2", False] and got["noLink"] is True


# ── 대기 칸 접이·나눔의 기기 기억(이슈 #20361 작업 5) ───────────────────────────
# 가짜 뿌리 — 접이 단추 셋(`[data-sf]`, 상자는 `aria-controls` 의 `#id`)과 나눔 단추 둘(`[data-wsegs] [data-wseg]`). `flow.js` 가 쓰는 선택자만 답한다.
_FOLD_DOM = r"""
function foldDom(o){
  o = o || {};
  var all = [];
  function el(attrs, extra){
    var e = {attrs: attrs, hidden: !!(extra && extra.hidden), cls: {}, isEl: true,
      getAttribute: function(a){ return a in e.attrs ? e.attrs[a] : null; },
      setAttribute: function(a, v){ e.attrs[a] = String(v); },
      removeAttribute: function(a){ delete e.attrs[a]; },
      hasAttribute: function(a){ return a in e.attrs; },
      classList: {toggle: function(c, on){ if (on) e.cls[c] = 1; else delete e.cls[c]; }, contains: function(c){ return !!e.cls[c]; }},
      closest: function(s){
        if (s === '[data-sf]') return e.kind === 'sf' ? e : null;
        if (s === '[data-wsegs] [data-wseg]') return e.kind === 'seg' ? e : null;
        if (s === '[data-wsegs]') return e.kind === 'seg' ? tabs : e === tabs ? tabs : null;
        return null;
      }};
    all.push(e);
    return e;
  }
  var sf = {}, boxes = {};
  ['block', 'stall', 'new'].forEach(function(k){
    var q = o.q;
    sf[k] = el({'data-sf': k, 'aria-expanded': q ? 'true' : 'false', 'aria-controls': 'wf-sf-' + k}); sf[k].kind = 'sf';
    if (q) sf[k].attrs['data-sfq'] = '';
    boxes[k] = el({id: 'wf-sf-' + k}, {hidden: !q});
  });
  var tabs = el({'data-wsegs': ''}), wait = el({id: 'wf-p-wait'}), resv = el({id: 'wf-g-resv'}, {hidden: true});
  var seg = {wait: el({'data-wseg': 'wait', 'aria-controls': 'wf-p-wait', 'aria-selected': 'true'}), resv: el({'data-wseg': 'resv', 'aria-controls': 'wf-g-resv', 'aria-selected': 'false', tabindex: '-1'})};
  seg.wait.cls.on = 1; seg.wait.kind = seg.resv.kind = 'seg';
  tabs.querySelectorAll = function(s){ return s === '[data-wseg]' ? [seg.wait, seg.resv] : []; };
  var ids = {}; all.forEach(function(e){ if (e.attrs.id) ids[e.attrs.id] = e; });
  var root = {querySelectorAll: function(s){
      if (s === '[data-sf]') return [sf.block, sf.stall, sf.new];
      if (s === '[data-wsegs]') return o.noSeg ? [] : [tabs];
      return [];
    },
    querySelector: function(s){ return s.charAt(0) === '#' ? ids[s.slice(1)] || null : null; }};
  return {root: root, sf: sf, boxes: boxes, seg: seg, wait: wait, resv: resv, ids: ids,
    state: function(){ return {open: ['block', 'stall', 'new'].filter(function(k){ return sf[k].attrs['aria-expanded'] === 'true' && !boxes[k].hidden; }),
      shut: ['block', 'stall', 'new'].filter(function(k){ return sf[k].attrs['aria-expanded'] === 'false' && boxes[k].hidden; }),
      seg: seg.resv.cls.on ? 'resv' : 'wait', resvHidden: resv.hidden, waitHidden: wait.hidden,
      tab: [seg.wait.attrs.tabindex === undefined, seg.resv.attrs.tabindex === undefined], sel: [seg.wait.attrs['aria-selected'], seg.resv.attrs['aria-selected']]}; }};
}
function memory(init){
  var m = Object.assign({}, init || {});
  return {m: m, getItem: function(k){ return k in m ? m[k] : null; }, setItem: function(k, v){ m[k] = String(v); }, removeItem: function(k){ delete m[k]; }};
}
/* 문서의 `#id` 찾기를 이 가짜 뿌리로 이어 준다 — 누름 받기는 문서에서 상자·칸을 찾는다 */
function bind(w, d){ var orig = w.doc.querySelector; w.doc.querySelector = function(s){ return s.charAt(0) === '#' ? d.ids[s.slice(1)] || null : orig.call(w.doc, s); }; }
function press(w, el){ var ev = {type: 'click', target: el, defaultPrevented: false}; (w.doc.listeners.click || []).forEach(function(f){ f(ev); }); }
"""


def _run_folds(scenario, src=None):
    return _node(f"var SRC = {json.dumps(src if src is not None else ui.FLOW_JS)};\n" + _HARNESS + _FOLD_DOM
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e);"
                   " process.exit(3); });")


def test_folds_memory_is_applied_after_a_list_swap():
    """기억 「block new」인 채 30초 갈이가 뿌리를 바꾸면 `_wfFolds` 가 새 뿌리에 두 상자를 열고 멈춤은 닫아 둔다. 경로 접두가 서면 열쇠에 접두가 붙는다."""
    got = _run_folds(r"""
      var w = boot(), r = {}, d = foldDom(), seen = [];
      w.win.localStorage = memory({'wd.sfold': 'block new', 'wd.sfold/watchdog': 'stall'});
      var orig = w.win._wfFolds;
      w.win._wfFolds = function(root){ seen.push(root === w.list); orig(d.root); };
      w.runTimers(); w.intervals[0](); await flush();
      w.reply(w.last(/\/issues\/flow$/), 'LIST:issue-9'); await flush();
      r.seen = seen; r.state = d.state();
      return r;
    """)
    assert got["seen"] == [True]
    assert got["state"]["open"] == ["block", "new"] and got["state"]["shut"] == ["stall"] and got["state"]["seg"] == "wait"
    based = _run_folds(r"""
      var w = boot(), d = foldDom();
      w.win.localStorage = memory({'wd.sfold': 'block new', 'wd.sfold/watchdog': 'stall'});
      w.win._wfFolds(d.root);
      return d.state();
    """, src=str(ui.FLOW_JS.based("/watchdog")))
    assert based["open"] == ["stall"] and based["shut"] == ["block", "new"]


def test_fold_press_toggles_and_remembers():
    """접이 누름 → 상자와 `aria-expanded` 가 뒤집히고 기억에 열쇠가 들고 빠진다. 서버가 편 채 그린 접이(`data-sfq`)는 뒤집되 기억을 안 고치고 갈이도 안 닫는다."""
    got = _run_folds(r"""
      var w = boot(), r = {}, d = foldDom();
      w.win.localStorage = memory(); bind(w, d);
      var L = w.win.localStorage;
      press(w, d.sf.block); press(w, d.sf.new);
      r.opened = [d.state().open, L.getItem('wd.sfold')];
      press(w, d.sf.block);
      r.closedBlock = [d.state().open, L.getItem('wd.sfold')];
      press(w, d.sf.new);
      r.empty = [d.state().open, L.getItem('wd.sfold')];
      var f = foldDom({q: true}); bind(w, f);
      press(w, f.sf.stall);
      r.filterShut = [f.state().shut, L.getItem('wd.sfold')];
      L.setItem('wd.sfold', 'block'); w.win._wfFolds(f.root);
      r.filterKept = f.state().shut;                       /* 기억이 block 이어도 거르는 중 접이는 안 닫는다·안 연다(막힘은 이미 편 채) */
      return r;
    """)
    assert got["opened"] == [["block", "new"], "block new"]
    assert got["closedBlock"] == [["new"], "new"]
    assert got["empty"] == [[], None]
    assert got["filterShut"] == [["stall"], None]
    assert got["filterKept"] == ["stall"]


def test_wseg_press_remembers_resv_and_survives_a_swap():
    """나눔 「예약」 누름 → `wd.wseg == "resv"` 와 칸·알약·tabindex 가 바뀌고, 갈이 뒤 새 뿌리도 예약 칸이 보인다. 「대기」를 다시 누르면 기억이 빠진다."""
    got = _run_folds(r"""
      var w = boot(), r = {}, d = foldDom();
      w.win.localStorage = memory(); bind(w, d);
      press(w, d.seg.resv);
      r.resv = [d.state(), w.win.localStorage.getItem('wd.wseg')];
      var n = foldDom();                                   /* 갈이로 온 새 뿌리 — 서버는 대기 칸을 골라 보냈다 */
      w.win._wfFolds(n.root);
      r.swapped = n.state();
      press(w, d.seg.wait);
      r.back = [d.state().seg, d.state().resvHidden, w.win.localStorage.getItem('wd.wseg')];
      var m = foldDom({noSeg: true}); w.win._wfFolds(m.root);           /* 예약이 없는 뿌리 — 아무 일 없다 */
      r.noSeg = m.state().seg;
      return r;
    """)
    st = {"open": [], "shut": ["block", "stall", "new"], "seg": "resv", "resvHidden": False, "waitHidden": True, "tab": [False, True], "sel": ["false", "true"]}
    assert got["resv"] == [st, "resv"] and got["swapped"] == st
    assert got["back"] == ["wait", True, None] and got["noSeg"] == "wait"


def test_arrow_keys_pick_the_other_wseg_cell_and_move_focus_and_stop_at_the_ends():
    """나눔 단추에 포커스가 있으면 ← → 가 옆 칸을 누른 것처럼 고르고(`aria-selected`·`tabindex` 로빙) 포커스도 옮긴다. 끝에서는 멈춘 채 키를 먹는다.
    포커스가 나눔 밖이면 손대지 않는다(본문 ← → 는 키 층의 보기 바꾸기). 고른 칸은 기억(`wd.wseg`)에도 든다 — 누른 것과 같다."""
    got = _run_folds(r"""
      var w = boot(), r = {}, d = foldDom();
      w.win.localStorage = memory(); bind(w, d);
      ['wait', 'resv'].forEach(function(k){
        d.seg[k].click = function(){ press(w, d.seg[k]); };
        d.seg[k].focus = function(){ w.doc.activeElement = d.seg[k]; };
      });
      w.doc.activeElement = d.seg.wait;
      r.right = [w.key('ArrowRight'), d.state().seg, w.doc.activeElement === d.seg.resv, d.state().tab, w.win.localStorage.getItem('wd.wseg')];
      r.end = [w.key('ArrowRight'), d.state().seg, w.doc.activeElement === d.seg.resv];
      r.left = [w.key('ArrowLeft'), d.state().seg, w.doc.activeElement === d.seg.wait, d.state().tab, w.win.localStorage.getItem('wd.wseg')];
      r.start = [w.key('ArrowLeft'), d.state().seg];
      w.doc.activeElement = w.doc.body;
      r.body = w.key('ArrowRight');
      return r;
    """)
    assert got["right"] == [True, "resv", True, [False, True], "resv"]
    assert got["end"] == [True, "resv", True]
    assert got["left"] == [True, "wait", True, [True, False], None]
    assert got["start"] == [True, "wait"] and got["body"] is False


def test_hash_wf_g_resv_selects_the_resv_cell_without_remembering_it():
    """`/issues#wf-g-resv` 로 열면 예약 칸을 고르고 그 구획으로 스크롤한다 — 기억(`wd.wseg`)은 안 바꾼다. 30초 갈이가 뿌리를 바꿔도 예약 칸이 서고,
    사람이 「대기」를 누르면 그 뒤 갈이는 대기 칸이다. 해시가 다르면 아무 일 없다."""
    got = _run_folds(r"""
      var r = {}, d = foldDom(), scrolled = 0;
      d.resv.scrollIntoView = function(){ scrolled++; };
      var w = boot({dom: d, hash: '#wf-g-resv'});
      r.opened = [d.state().seg, d.state().resvHidden, d.state().waitHidden, scrolled];
      w.win.localStorage = memory(); bind(w, d);
      var n = foldDom(); w.win._wfFolds(n.root);
      r.swapped = n.state().seg;
      press(w, d.seg.wait);
      var m = foldDom(); w.win._wfFolds(m.root);
      r.afterWait = [d.state().seg, m.state().seg, w.win.localStorage.getItem('wd.wseg')];
      var d2 = foldDom(); boot({dom: d2, hash: '#sel=issue-7'});
      r.other = d2.state().seg;
      return r;
    """)
    assert got["opened"] == ["resv", False, True, 1] and got["swapped"] == "resv"
    assert got["afterWait"] == ["wait", "wait", None] and got["other"] == "wait"
