"""대화 면(`#sessionchat.talk`, 이슈 #2245 Task 10)에서 web/sessionchat.js 의 행동 — 흐름 받기 주소·앞 회차 커서·처음 자리·
새 줄 칩·끊김·받는 세션 시트·잠금·자판·면을 오갈 때 남기기.

옛 뿌리(`.talk` 아님) 행동은 test_sessionchat_js.py 가 그물이다. 하네스(가짜 DOM·fetch·타이머)는 그 파일 것을 가져다 쓰고,
뿌리 class 에 `talk` 가 있고 `data-flow` 가 흐름 주소인 변형(`bootTalk`)만 여기 둔다. node 가 없으면 건너뛴다.
"""
import json
import re

import sessionchat_data as sd
import ui
from test_sessionchat_js import SRC, _HARNESS, _PAINT, _node

_TALK = _HARNESS + r"""
function bootTalk(src, opts){
  opts = opts || {};
  var w = boot(src, Object.assign({noRoot: true}, opts)), o = w.mk('7', SID), cls = {};
  o.cls = cls;
  o.root.classList = {contains: function(c){ return c === 'talk' || !!cls[c]; },
                      add: function(c){ cls[c] = 1; }, remove: function(c){ delete cls[c]; }};
  o.root.dataset.flow = '/issues/7/talk/flow';
  o.root.sel['[name=sid]'] = o.sel;
  o.mid = new El('DIV'); o.root.sel['.sc-midslot'] = o.mid;
  o.pend = new El('DIV'); o.root.sel['.tk-pend'] = o.pend;
  w.doc.getElementById = function(id){ return id === 'sessionchat' ? o.root : null; };
  if (opts.pre) opts.pre(o);                         // 묶기 전에 자리를 더 둔다(시트 등)
  w.win.scBind(o.root);
  w.one = o;
  /* 올리는 중·실패 말풍선 — `.tk-pend` 의 자식 수, 첫 말풍선의 조작(`undo`·`again`·`resend`). 누름과 메뉴는 `web/sentact.js` 몫이라
     (`tests/test_sentact_js.py`) 여기서는 그것이 부르는 손을 바로 부른다 */
  w.pendCount = function(){ return o.pend.children.length; };
  w.clickPend = function(act){
    var p = (o.pend.children[0].dataset.k || '').replace(/^p:/, '');
    return w.one.root.scApi.pend(p, act);
  };
  return w;
}
function tfrag(stamp, from, lock){ return '<div class="sc-frag" data-stamp="' + stamp + '" data-block="idle" data-live="1"'
  + ' data-asked="1" data-wait="1" data-sent="1000000" data-from="' + (from || '') + '" data-lock="' + (lock || '')
  + '"><div class="sc-log"></div></div>'; }
/* 누른 것처럼 — `closest` 가 그 단추를 돌려주는 대상 */
function press(w, attrs){
  var b = {getAttribute: function(a){ return a in attrs ? attrs[a] : null; }};
  return w.emit(w.one.root, 'click', {target: {closest: function(){ return b; }}});
}
"""

_PANE = _PAINT + r"""
/* 열쇠 맞추기가 도는 대화 면 한 벌 — 흐름 상자(`.sc-body`)가 굴리는 자리다. 높이는 1000 + 흐름 줄마다 100(+ `body.extra` — 늦게
   커지는 내용), 보이는 칸 500 */
function talkPane(opts){
  opts = opts || {};
  var w = boot(SRC, Object.assign({noRoot: true}, opts)), a = w.mk('7', SID), s = {};
  a.root.classList = {contains: function(c){ return c === 'talk'; }, add: function(){}, remove: function(){}};
  a.root.dataset.flow = '/issues/7/talk/flow';
  ['sc-headslot', 'sc-midslot', 'sc-subslot', 'sc-body', 'tk-tabslot'].forEach(function(c){ s[c] = slotOf(c); a.root.sel['.' + c] = s[c]; });
  var chip = new E('button', {'class': 'sc-newc'});
  chip.hidden = true; chip.addEventListener = function(){}; a.root.sel['.sc-newc'] = chip;
  var body = s['sc-body'];
  Object.defineProperty(body, 'scrollHeight', {get: function(){
    var l = body.querySelector('.sc-log'); return 1000 + (l ? l.children.length : 0) * 100 + (body.extra || 0); }});
  body.clientHeight = 500; body.scrollTop = 0;
  w.doc.createElement = function(t){
    if (t !== 'template') { var e = new E(t, {}); e.style = {}; return e; }
    var tp = {content: new E('div', {})};
    Object.defineProperty(tp, 'innerHTML', {set: function(h){ tp.content.innerHTML = h; }}); return tp;
  };
  if (opts.pre) opts.pre(a);
  w.win.scBind(a.root);
  return {w: w, a: a, body: body, chip: chip, tab: s['tk-tabslot']};
}
function tflow(stamp, keys){
  return '<div class="sc-frag" data-stamp="' + stamp + '" data-block="idle" data-live="1" data-asked="1" data-wait="0"'
    + ' data-sent="1000000" data-from=""><div class="sc-tabx" data-k="tab" data-h="' + stamp + '"></div><div class="sc-log" role="log">'
    + keys.map(function(k){ return '<div class="ln" data-k="' + k + '" data-h="1"></div>'; }).join('') + '</div></div>';
}
"""


def _run(scenario, extra=""):
    return _node(f"var SRC = {json.dumps(SRC)};\nvar SID = {json.dumps(sd.SID)}, SID2 = {json.dumps(sd.SID2)};\n"
                 + _TALK + extra + "(async function(){\n" + scenario + "\n})().then(function(r){ console.log(JSON.stringify(r)); },"
                 " function(e){ console.error(e && e.stack || e); process.exit(3); });")


def test_talk_root_fetches_the_flow_url_and_waits():
    r = _run("""var w = bootTalk(SRC); var u1 = w.lastLoad().url;
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      return {u1: u1, u2: w.lastLoad().url};""")
    assert r["u1"].startswith("/issues/7/talk/flow?sid=") and "&wait=1" not in r["u1"]
    assert "stamp=s1" in r["u2"] and r["u2"].endswith("&wait=1")


def test_lost_says_since_the_last_200_and_keeps_send_open():
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      var d = new globalThis.Date(1000000), p = function(n){ return (n < 10 ? '0' : '') + n; };
      var want = p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
      w.tick(5000); w.reply(w.lastLoad(), 304, ''); await flush();
      w.fail(w.lastLoad(), 'Failed to fetch'); await flush();
      return {has: w.one.mid.innerHTML.indexOf(want + ' 뒤로 새 줄을 못 받았다') >= 0, btn: w.one.btn.disabled};""")
    assert r == {"has": True, "btn": False}


def test_lost_line_has_a_reload_button_and_no_alert_box_over_the_flow():
    """판단 40 — 끊기면 지금 줄에 [다시 받기](`data-act="reload"`, `refresh`)가 서고, 대화 면은 기록 위 알림 상자를 안 띄운다.
    대화 탭도 「상태 모름」(점 없이 대화 링크 이름 「대화 — 상태 모름」, #2291), 다시 닿으면 되돌린다. 5초 뒤 기다림 없는 받기
    한 번은 옛 꼴 그대로다."""
    r = _run("""var link = new E('a', {}), p = talkPane({pre: function(a){ a.root.sel['.tk-tabslot'].parentNode = link; }}), w = p.w, o = {};
      w.reply(w.lastLoad(), 200, tflow('s1', ['a'])); await flush();
      o.first = [link.getAttribute('aria-label'), link.getAttribute('title')];
      w.fire(); w.fail(w.lastLoad(), 'Failed to fetch'); await flush();
      var mid = p.a.root.sel['.sc-midslot'], btn = mid.querySelector('[data-act=reload]');
      o.off = [!!btn, btn && btn.textContent, mid.querySelector('.now').getAttribute('data-kind'), !!p.body.querySelector('[role=alert]'),
               p.tab.textContent, p.tab.querySelector('[data-word]').getAttribute('data-word'), link.getAttribute('aria-label'),
               link.getAttribute('title'), w.armed()];
      var n = w.loads().length;
      w.emit(p.a.root, 'click', {target: {closest: function(){ return btn; }}});
      o.reload = [w.loads().length - n, w.lastLoad().url.indexOf('wait=1') < 0];
      w.reply(w.lastLoad(), 200, tflow('s2', ['a'])); await flush();
      o.back = [p.tab.textContent, !!mid.querySelector('[data-act=reload]'), link.getAttribute('aria-label')];
      return o;""", _PANE)
    assert r["first"] == ["대화", "대화"]
    assert r["off"] == [True, "refresh다시 받기", "unknown", False, "", "상태 모름", "대화 — 상태 모름", "대화 — 상태 모름", [5000]]
    assert r["reload"] == [1, True]
    assert r["back"] == ["", False, "대화"]


def test_receiving_chip_follows_the_fragment_and_ended_placeholder_comes_from_data_ph():
    """#2291 — 조각의 받는 세션 칩 줄(`.sc-whox`)은 작성 줄 자리(`.tk-whoslot`)로 가고, 받는 세션이 바뀌어 지문이 바뀌면 칩도
    바뀐다. 종료됨 조각의 `data-ph` 가 입력칸 안내가 되고, 깨워서 종류가 바뀌면(`data-ph` 빈 글) 그 종류의 안내로 돌아간다."""
    r = _run("""var p = talkPane({pre: function(a){ a.form.sel['.tk-whoslot'] = slotOf('tk-whoslot'); }}), w = p.w, o = {};
      var who = p.a.form.sel['.tk-whoslot'], ta = p.a.ta;
      function fr(stamp, block, ph, n){
        return '<div class="sc-frag" data-stamp="' + stamp + '" data-block="' + block + '" data-live="1" data-asked="1"'
          + ' data-wait="0" data-sent="1000000" data-from="" data-lock="" data-ph="' + ph + '"'
          + ' data-ph-n="' + (ph ? '보내면 이어 띄운다' : '') + '">'
          + '<span class="sc-whox" data-k="who" data-h="w' + n + '"><button class="tk-who" data-act="sheet"><span class="n">'
          + n + '회차</span></button></span><div class="sc-log" role="log"></div></div>';
      }
      w.reply(w.lastLoad(), 200, fr('s1', 'gone', '2회차는 10:48 에 꺼졌다 — 보내면 이어 띄운다 · Ctrl+Enter 로 보낸다', 2)); await flush();
      o.gone = [who.textContent, ta.placeholder, !!p.body.querySelector('.sc-whox')];
      w.fire(); w.reply(w.lastLoad(), 200, fr('s2', 'waking', '', 3)); await flush();
      o.wake = [who.textContent, ta.placeholder, !!p.body.querySelector('.sc-whox')];
      /* 폰(판단 32 문턱)은 글쇠 꼬리를 뗀 짧은 안내 */
      var q = talkPane({win: {matchMedia: function(m){ return {matches: m.indexOf('pointer:coarse') >= 0}; }}});
      q.w.reply(q.w.lastLoad(), 200, fr('s1', 'gone', '2회차는 10:48 에 꺼졌다 — 보내면 이어 띄운다 · Ctrl+Enter 로 보낸다', 2));
      await flush();
      o.phone = q.a.ta.placeholder;
      /* 보관 지난 회차 잠금 — 잠겨도 조각의 안내가 이긴다. 지금 줄이 서지 않으니 이 안내만 남는다(#2291 리뷰) */
      var lk = '<div class="sc-frag" data-stamp="s3" data-block="gone" data-live="0" data-asked="1" data-wait="0"'
        + ' data-sent="1000000" data-from="" data-lock="expired" data-ph="1회차는 보관 기간이 지나 이어 띄울 수 없다"'
        + ' data-ph-n="보관 기간이 지났다"><span class="sc-whox" data-k="who" data-h="w1"><button class="tk-who"'
        + ' data-act="sheet"><span class="n">1회차</span></button></span><div class="sc-log" role="log"></div></div>';
      w.fire(); w.reply(w.lastLoad(), 200, lk); await flush();
      o.lock = ta.placeholder;
      q.w.fire(); q.w.reply(q.w.lastLoad(), 200, lk); await flush();
      o.lockPhone = q.a.ta.placeholder;
      return o;""", _PANE)
    assert r["gone"] == ["2회차", "2회차는 10:48 에 꺼졌다 — 보내면 이어 띄운다 · Ctrl+Enter 로 보낸다", False]
    assert r["wake"] == ["3회차", "지금 보내면 관제소가 들고 있다가 앞 글 다음에 넘긴다", False]
    assert r["phone"] == "보내면 이어 띄운다"
    assert r["lock"] == "1회차는 보관 기간이 지나 이어 띄울 수 없다" and r["lockPhone"] == "보관 기간이 지났다"


def test_older_button_sets_from_and_drops_stamp():
    """앞 회차 줄 — 누르면 `from` 이 그 단추의 `data-from` 이 되고, 기다리던 요청을 끊고 stamp 없이 곧바로 받는다.
    그 뒤 받기에도 `from` 은 남는다."""
    r = _run("""var aborted = 0, w = bootTalk(SRC, {win: {AbortController: function(){ this.signal = {};
        this.abort = function(){ aborted++; }; }}});
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      press(w, {'data-act': 'older', 'data-from': '2026-12-01T10:00:00'});
      var u = w.lastLoad().url;
      w.reply(w.lastLoad(), 200, tfrag('s2')); await flush();
      return {u: u, aborted: aborted, next: w.lastLoad().url};""")
    assert "from=2026-12-01T10%3A00%3A00" in r["u"] and "stamp=" not in r["u"] and "wait=1" not in r["u"]
    assert r["aborted"] == 1
    assert "from=2026-12-01T10%3A00%3A00" in r["next"] and "stamp=s2" in r["next"]


def test_before_button_keeps_the_smaller_offset_per_session():
    """잘린 앞부분 단추(`data-before="<sid8>:<위치>"`) — sid8 마다 작은 값만 남겨 `before` 로 싣고 stamp 없이 받는다."""
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      press(w, {'data-act': 'before', 'data-before': 'abcd1234:500'});
      var u1 = w.lastLoad().url;
      w.reply(w.lastLoad(), 200, tfrag('s2')); await flush();
      press(w, {'data-act': 'before', 'data-before': 'abcd1234:900'});
      var same = w.lastLoad().url;
      press(w, {'data-act': 'before', 'data-before': 'abcd1234:100'});
      return {u1: u1, same: same, u2: w.lastLoad().url};""")
    assert "before=abcd1234%3A500" in r["u1"] and "stamp=" not in r["u1"]
    assert "before=abcd1234%3A500" in r["same"]
    assert "before=abcd1234%3A100" in r["u2"] and "stamp=" not in r["u2"]


def test_sheet_switch_keeps_the_flow():
    """받는 세션 시트(판단 23) — 라디오를 고르면 `[name=sid]` 값을 바꾸고 stamp 없이 곧바로 받는다. 흐름은 비우지 않는다."""
    r = _run("""var dlg = {open: false, shown: 0, closed: 0, textContent: '', appendChild: function(){},
        showModal: function(){ this.shown++; this.open = true; }, close: function(){ this.closed++; this.open = false; }};
      var w = bootTalk(SRC, {pre: function(o){ o.root.sel['.tk-sheet'] = dlg; }});
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      press(w, {'data-act': 'sheet'});
      w.emit(w.one.root, 'change', {target: {name: 'tk-sid', value: SID2, getAttribute: function(){ return null; }}});
      return {sid: w.one.sel.value, url: w.lastLoad().url, kept: w.one.body._html.indexOf('sc-frag') >= 0,
              shown: dlg.shown, closed: dlg.closed};""")
    assert r["sid"] == sd.SID2 and r["url"] == f"/issues/7/talk/flow?sid={sd.SID2}"
    assert r["kept"] is True and r["shown"] == 1 and r["closed"] == 1


def test_goto_session_on_the_talk_face_keeps_the_flow_too():
    """판정 C17 — 머리 칸의 [그 세션 보기](`goto-session`)도 시트와 같은 길이다(흐름을 안 비운다)."""
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      press(w, {'data-act': 'goto-session', 'data-sid': SID2});
      return {sid: w.one.sel.value, url: w.lastLoad().url, kept: w.one.body._html.indexOf('sc-frag') >= 0};""")
    assert r == {"sid": sd.SID2, "url": f"/issues/7/talk/flow?sid={sd.SID2}", "kept": True}


def test_only_a_person_choosing_a_session_closes_the_task_panel():
    """이슈 #20124 판단 26 — 사람이 받는 세션을 고르면(시트, [그 세션 보기]) 백그라운드 작업 판에 알린다. 보낸 글을 따라 저절로 바뀐 것은 아니다."""
    r = _run("""var w = bootTalk(SRC), n = 0, o = []; w.win.WDTalkBg.swap = function(){ n++; }; w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.emit(w.one.root, 'change', {target: {name: 'tk-sid', value: SID2, getAttribute: function(){ return null; }}}); o.push(n);
      press(w, {'data-act': 'goto-session', 'data-sid': SID}); o.push(n);
      w.one.ta.value = '글'; w.emit(w.one.form, 'submit');
      w.xhrs[0].respond(200, JSON.stringify({ok: true, mid: 'c1', retarget: {sid: SID2, note: 'x'}})); await flush(); o.push(n, w.one.sel.value === SID2);
      return o;""")
    assert r == [1, 2, 2, True]


def test_new_lines_chip_counts_flow_lines():
    """16절 16 — 맨 아래 48px 안이면 따라 내려가고, 위로 올려 두었으면 「새 줄 n」 칩(n = 새로 선 흐름 줄 수)."""
    r = _run("""var p = talkPane(), w = p.w, o = {};
      w.reply(w.lastLoad(), 200, tflow('s1', ['a', 'b'])); await flush();
      o.first = p.body.scrollTop;
      p.body.scrollTop = 0;
      w.fire(); w.reply(w.lastLoad(), 200, tflow('s2', ['a', 'b', 'c', 'd', 'e'])); await flush();
      o.chip = [p.chip.hidden, p.chip.textContent];
      p.body.scrollTop = 1000;
      w.fire(); w.reply(w.lastLoad(), 200, tflow('s3', ['a', 'b', 'c', 'd', 'e', 'f'])); await flush();
      o.follow = [p.body.scrollTop, p.chip.hidden];
      o.tab = p.tab.children.length === 1 && p.tab.children[0].getAttribute('data-h');
      return o;""", _PANE)
    assert r["first"] == 700                      # 처음 자리는 맨 아래(해시 없음)
    assert r["chip"][0] is False and r["chip"][1].endswith("새 줄 3") and "arrow_downward" in r["chip"][1]
    assert r["follow"] == [1100, True]
    assert r["tab"] == "s3"                       # 조각의 탭 상태(`.sc-tabx`)가 머리 `.tk-tabslot` 으로 간다


def test_late_growth_keeps_the_bottom_until_a_hand_touches_the_flow():
    """이슈 #2293 — 맨 아래에 선 뒤 흐름이 늦게 커지면(썸네일·글꼴) 크기 관찰이 맨 아래로 다시 굴린다. 흐름 위의 손(휠)이
    붙듦을 풀어 그 뒤로는 끌어내리지 않고, 손으로 맨 아래까지 내리면 다시 붙는다."""
    r = _run("""var ros = [];
      function RO(cb){ this.cb = cb; this.on = []; ros.push(this); }
      RO.prototype.observe = function(el){ this.on.push(el); };
      RO.prototype.unobserve = function(el){ this.on = this.on.filter(function(x){ return x !== el; }); };
      RO.prototype.disconnect = function(){ this.on = []; };
      function hands(a){ var b = a.root.sel['.sc-body']; b.listeners = {};
        b.addEventListener = function(t, f){ (b.listeners[t] = b.listeners[t] || []).push(f); }; }
      var p = talkPane({win: {ResizeObserver: RO}, pre: hands}), w = p.w, o = {};
      w.reply(w.lastLoad(), 200, tflow('s1', ['a', 'b'])); await flush();
      o.first = p.body.scrollTop;
      o.watched = ros.length === 1 && ros[0].on.length === 2 && ros[0].on[0] === p.body;
      p.body.extra = 300; ros[0].cb();
      o.grown = p.body.scrollTop;
      w.emit(p.body, 'wheel'); p.body.scrollTop = 600; w.emit(p.body, 'scroll');
      p.body.extra = 600; ros[0].cb();
      o.handUp = p.body.scrollTop;
      p.body.scrollTop = 1300; w.emit(p.body, 'scroll');
      p.body.extra = 900; ros[0].cb();
      o.back = p.body.scrollTop;
      return o;""", _PANE)
    assert r["first"] == 700                      # 처음 자리는 맨 아래(1200 - 500)
    assert r["watched"] is True                   # 흐름 상자와 그 안 조각을 본다
    assert r["grown"] == 1000                     # 300 커지면 따라 내려간다
    assert r["handUp"] == 600                     # 손으로 올렸으면 커져도 그대로
    assert r["back"] == 1600                      # 손으로 맨 아래까지 내리면 다시 붙는다


def test_older_lines_on_top_keep_the_line_in_view():
    """앞 회차를 받으면 위에 붙은 줄 높이만큼 내려 보던 줄을 그대로 둔다 — 새 줄 칩은 세지 않는다."""
    r = _run("""var p = talkPane(), w = p.w;
      w.reply(w.lastLoad(), 200, tflow('s1', ['a', 'b'])); await flush();
      p.body.scrollTop = 0;
      w.emit(p.a.root, 'click', {target: {closest: function(){ return {getAttribute: function(x){
        return {'data-act': 'older', 'data-from': '2026-12-01T10:00:00'}[x] || null; }}; }}});
      w.reply(w.lastLoad(), 200, tflow('s2', ['o1', 'o2', 'a', 'b'])); await flush();
      return {top: p.body.scrollTop, chip: p.chip.hidden};""", _PANE)
    assert r == {"top": 200, "chip": True}


def test_hash_session_anchor_asks_from_s():
    """판단 30 — 주소 해시가 `#s-<sid8>` 인데 첫 조각에 그 이음매가 없으면 `from=s:<sid8>` 로 한 번 더 받는다(stamp 없이)."""
    r = _run("""var w = bootTalk(SRC, {win: {location: {hash: '#s-abcd1234'}}});
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      return {url: w.lastLoad().url, n: w.loads().length};""")
    assert "from=s%3Aabcd1234" in r["url"] and "stamp=" not in r["url"] and r["n"] == 2


def test_lock_swaps_send_for_launch_link_and_back():
    """잠금(판단 26) — 조각의 `data-lock` 이 바뀌면 글 칸·클립을 막고 보내기 단추 대신 띄우기 링크를 보인다. 풀리면 되돌린다.
    인계 중(`data-block="relay"`)이면 안내는 「다음 회차에 보낼 글」이다."""
    r = _run("""var w = bootTalk(SRC), o = {};
      w.reply(w.lastLoad(), 200, tfrag('s1', '', 'none')); await flush();
      var link = w.one.form.children.filter(function(c){ return c.tagName === 'A'; })[0];
      o.locked = [w.one.ta.disabled, w.one.pick.disabled, w.one.btn.hidden, !!link && !link.hidden,
                  link && link.href, link && link.innerHTML.indexOf('세션 띄우기') >= 0];
      w.one.ta.value = '글'; w.emit(w.one.form, 'submit'); o.posts = w.posts().length + w.xhrs.length;
      w.reply(w.lastLoad(), 200, tfrag('s2').replace('data-block="idle"', 'data-block="relay"')); await flush();
      o.open = [w.one.ta.disabled, w.one.pick.disabled, w.one.btn.hidden, link.hidden, w.one.ta.placeholder];
      return o;""")
    assert r["locked"] == [True, True, True, True, "/issues/7#launch", True] and r["posts"] == 0
    assert r["open"] == [False, False, False, True, "다음 회차에 보낼 글"]


def test_other_pc_session_locks_the_composer_with_the_reason():
    """다른 PC 의 세션(이슈 #20676) — 띄우기 링크 없이 까닭만 서고 보내기도 끌어 놓기도 안 간다. 닿지 않게 되면 잠긴 채 까닭 글이 바뀌고,
    이 PC 의 세션으로 바뀌면 모두 풀린다. 세션이 없는 잠금으로 바뀌면 그 안내와 띄우기 링크가 선다."""
    r = _run("""var w = bootTalk(SRC), o = {};
      function away(stamp, pc, why){ return tfrag(stamp, '', 'away').replace(' data-lock=', ' data-at-pc="' + pc + '" data-lock-why="' + why + '" data-ph="보낼 수 없다" data-lock='); }
      function links(){ return w.one.form.children.filter(function(c){ return c.tagName === 'A' && !c.hidden; }).length; }
      function note(){ var n = w.one.form.children.filter(function(c){ return /tk-lock/.test(c.className || ''); })[0]; return n && !n.hidden ? n.textContent : null; }
      function shot(){ return [w.one.ta.disabled, w.one.pick.disabled, w.one.btn.hidden, links(), note()]; }
      w.reply(w.lastLoad(), 200, away('s1', 'w1', '볼 수만 있다')); await flush();
      o.away = shot();
      w.one.ta.value = '글'; w.emit(w.one.form, 'submit'); o.posts = w.posts().length + w.xhrs.length;
      w.reply(w.lastLoad(), 200, away('s2', 'w1', 'w1 이 닿지 않는다')); await flush();
      o.lost = shot();
      w.reply(w.lastLoad(), 200, tfrag('s3', '', 'none')); await flush();
      o.none = shot();
      w.reply(w.lastLoad(), 200, away('s4', 'w1', '볼 수만 있다')); await flush();
      o.again = shot();
      w.reply(w.lastLoad(), 200, tfrag('s5')); await flush();
      o.open = shot();
      return o;""")
    assert r["away"] == [True, True, True, 0, "볼 수만 있다"] and r["posts"] == 0
    assert r["lost"] == [True, True, True, 0, "w1 이 닿지 않는다"]
    assert r["none"] == [True, True, True, 1, "보낼 세션이 없다"]
    assert r["again"] == [True, True, True, 0, "볼 수만 있다"]
    assert r["open"] == [False, False, False, 0, None]


def test_typing_while_the_pc_drops_keeps_focus_and_files():
    """쓰는 중에 그 PC 가 끊기면 글 칸은 읽기만 되고 초점을 쥔 채다(이슈 #20676) — 못 쓰는 칸은 초점을 잃어 다음 글쇠가 화면의 단축키로 간다. 붙여넣기는
    안 붙고, 끊기기 앞에 연 파일 고르개로 고른 것은 남는다. 돌아오면 그대로 쓴다."""
    r = _run("""var w = bootTalk(SRC), o = {}, ta = w.one.ta;
      function away(stamp){ return tfrag(stamp, '', 'away').replace(' data-lock=', ' data-at-pc="w1" data-lock-why="안 닿는다" data-lock='); }
      function shot(){ return [ta.disabled, ta.readOnly === true, ta.value]; }
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      ta.value = '쓰던 글'; w.doc.activeElement = ta;
      w.reply(w.lastLoad(), 200, away('s2')); await flush();
      o.held = shot();
      var ev = w.emit(ta, 'paste', {clipboardData: {files: [{name: 'a.png', type: 'image/png', size: 1}], getData: function(){ return ''; }}});
      w.emit(ta, 'keydown', {key: 'Enter', ctrlKey: true});
      o.sent = w.posts().length + w.xhrs.length;
      w.doc.activeElement = null;
      w.reply(w.lastLoad(), 200, away('s3')); await flush();
      o.left = shot();
      w.reply(w.lastLoad(), 200, tfrag('s4')); await flush();
      o.open = shot();
      w.emit(w.one.form, 'submit');
      o.sent2 = [w.xhrs.length, w.xhrs[0].body.parts.filter(function(p){ return p[0] === 'img'; }).length];
      return o;""")
    assert r["held"] == r["left"] == [False, True, "쓰던 글"] and r["sent"] == 0
    assert r["open"] == [False, False, "쓰던 글"] and r["sent2"] == [1, 0]


def test_relay_confirm_holds_the_composer_and_stage_placeholder():
    """새 세션으로 넘어가기(이슈 #20300 판단 7·9) — 확인 칸이 선 동안(`scApi.relayConfirm`) 보내기는 POST 없이 확인 단추로 초점만 옮기고
    (`tkRelay.focusGo`), 보내기 단추는 `aria-disabled`·`tk-off`, 글 칸 안내는 확인 칸이 준 글이다. 걷히면 되돌린다. 넘기는 단계
    (`data-block="frelay"`) 동안 안내는 「다음 회차에 보낼 글」. 보낼 글 셋(`parts`)과 보낸 것만 걷기(`clearSent`)."""
    r = _bar_run("""var w = bootTalk(SRC, {pre: function(o){ bar(o, {}); o.ta.placeholder = '세션에 보낼 글'; }}), o = {}, go = 0, api = w.one.root.scApi;
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.one.root.tkRelay = {focusGo: function(){ go++; }, close: function(){}};
      api.relayConfirm(true, '3회차의 첫 글 — 안 써도 된다');
      w.one.ta.value = '첫 글'; w.emit(w.one.form, 'submit');
      o.on = [w.posts().length + w.xhrs.length, go, w.one.btn.getAttribute('aria-disabled'), w.one.btn.classList.contains('tk-off'),
              w.one.ta.placeholder];
      /* Ctrl+S(임시저장)도 확인 칸 동안은 걸지 않고 확인 단추로 초점만(리뷰 1회차 Minor 1) */
      var ks = w.emit(w.one.ta, 'keydown', {key: 's', code: 'KeyS', ctrlKey: true});
      o.ctrlS = [w.posts().length + w.xhrs.length, go, ks.defaultPrevented, w.one.ta.value];
      o.parts = api.parts();
      api.relayConfirm(false);
      o.off = [w.one.btn.getAttribute('aria-disabled'), w.one.btn.classList.contains('tk-off'), w.one.ta.placeholder];
      api.clearSent({text: '첫 글', files: [], kf: [], swap: ''}); o.cleared = w.one.ta.value;
      w.reply(w.lastLoad(), 200, tfrag('s2').replace('data-block="idle"', 'data-block="frelay"')); await flush();
      o.stage = w.one.ta.placeholder;
      return o;""")
    assert r["on"] == [0, 1, "true", True, "3회차의 첫 글 — 안 써도 된다"]
    assert r["ctrlS"] == [0, 2, True, "첫 글"]
    assert r["parts"] == {"text": "첫 글", "files": [], "kf": [], "swap": ""}
    assert r["off"] == [None, False, "세션에 보낼 글"] and r["cleared"] == ""
    assert r["stage"] == "다음 회차에 보낼 글"


def test_keyboard_fits_the_root_to_the_visual_viewport():
    """판단 39 — `visualViewport` 의 높이·위치에 뿌리를 맞추고, 자판 몫(`innerHeight - vv.height`)이 120 을 넘으면 `kbd`."""
    r = _run("""var ls = {}, vv = {height: 500, offsetTop: 30, addEventListener: function(t, f){ ls[t] = f; }};
      var w = bootTalk(SRC, {win: {visualViewport: vv, innerHeight: 844}}), o = {};
      o.open = [w.one.root.style.height, w.one.root.style.transform, !!w.one.cls.kbd];
      vv.height = 800; vv.offsetTop = 0; ls.resize();
      o.shut = [w.one.root.style.height, w.one.root.style.transform, !!w.one.cls.kbd, typeof ls.scroll];
      return o;""")
    assert r["open"] == ["500px", "translateY(30px)", True]
    assert r["shut"] == ["800px", "", False, "function"]


def test_scroll_place_is_saved_on_pagehide_and_its_window_comes_back():
    """16절 29 — `pagehide` 때 `talk:<iid>` 에 흐름 자리(맨 아래인가·맨 위 줄 열쇠)와 편 줄 열쇠, 커서를 쓴다. 다시 열면 그
    커서로 받는다. sessionStorage 가 던져도 넘어지지 않는다."""
    r = _run("""var store = {}, ls = {};
      var ss = {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = v; }};
      var win = {sessionStorage: ss, addEventListener: function(t, f){ ls[t] = f; }};
      var w = bootTalk(SRC, {win: win});
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      press(w, {'data-act': 'older', 'data-from': '2026-12-01T10:00:00'});
      w.reply(w.lastLoad(), 200, tfrag('s2')); await flush();
      ls.pagehide();
      var saved = JSON.parse(store['talk:7']);
      var again = bootTalk(SRC, {win: {sessionStorage: ss}});
      var bad = bootTalk(SRC, {win: {get sessionStorage(){ throw new Error('막힘'); }, addEventListener: function(t, f){ ls[t] = f; }}});
      bad.reply(bad.lastLoad(), 200, tfrag('s1')); await flush(); ls.pagehide();
      return {from: saved.from, open: saved.open, url: again.lastLoad().url, bad: bad.loads().length};""")
    assert r["from"] == "2026-12-01T10:00:00" and r["open"] == []
    assert "from=2026-12-01T10%3A00%3A00" in r["url"]
    assert r["bad"] == 2


def test_team_talk_face_without_a_form_still_loads_the_flow():
    """팀 모드 대화 면은 폼도 숨은 `sid` 칸도 없다(보기만, 판정 C18) — 그래도 묶여 흐름을 받고(빈 sid 면 서버가 기본 받는
    세션을 고른다), 끊기면 지금 줄이 「상태 모름」이 된다."""
    r = _run("""var w = bootTalk(SRC, {pre: function(o){ delete o.root.sel['form.sc-form']; delete o.root.sel['[name=sid]']; }});
      var u1 = w.lastLoad() && w.lastLoad().url;
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      var u2 = w.lastLoad().url;
      w.fail(w.lastLoad(), 'Failed to fetch'); await flush();
      return {u1: u1, u2: u2, off: w.one.mid.innerHTML.indexOf('상태 모름') > 0};""")
    assert r["u1"] == "/issues/7/talk/flow?sid=" and "stamp=s1" in r["u2"] and r["off"] is True


def test_saved_open_lines_come_back_after_the_first_fragment():
    """16절 29 — 다시 연 면의 첫 조각 뒤 남긴 편 줄(`details`)을 다시 펴고 남긴 자리(맨 아래)로 간다. 다른 `?session=` 꼴로
    남긴 자리는 안 쓴다."""
    r = _run("""var store = {'talk:7': JSON.stringify({session: '', bottom: true, open: ['d1'], from: '', before: {}})};
      var ss = {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = v; }};
      var p = talkPane({win: {sessionStorage: ss}}), w = p.w;
      var html = tflow('s1', ['a']).replace('</div></div>', '</div><details class="ln fold" data-k="d1" data-h="1"></details></div>');
      w.reply(w.lastLoad(), 200, html); await flush();
      var d = p.body.querySelector('[data-k=d1]');
      store['talk:7'] = JSON.stringify({session: 'abcd1234', open: ['d1']});
      var q = talkPane({win: {sessionStorage: ss}});
      q.w.reply(q.w.lastLoad(), 200, html); await flush();
      return {open: d.open, top: p.body.scrollTop, other: q.body.querySelector('[data-k=d1]').open};""", _PANE)
    assert r == {"open": True, "top": 700, "other": False}


# ── 도구 보기 세 방식·묶음·배치 세션 펼침·글쇠 o(Task 11, 판단 4·8·47·57·58) ───────────────────────────────────────

_VIEW = r"""
/* 머리 손잡이 가짜 — 세 칸(`[data-act=view-set]`)과 좁은 창 단추(`.tk-view1` 의 아이콘 `.msr`) */
function attrEl(tag, at){ var x = new El(tag); x.at = at || {};
  x.getAttribute = function(a){ return a in this.at ? this.at[a] : null; };
  x.setAttribute = function(a, v){ this.at[a] = String(v); }; return x; }
function heads(o){
  o.segs = ['b', 'l', 'a'].map(function(v){ return attrEl('BUTTON', {'data-act': 'view-set', 'data-v': v}); });
  o.one = attrEl('BUTTON', {'data-act': 'view'}); o.ic = new El('SPAN'); o.one.sel['.msr'] = o.ic;
  o.root.sel['.tk-view1'] = o.one;
  o.root.querySelectorAll = function(s){ return s === '[data-act=view-set]' ? o.segs : []; };
}
function mem(init){ var store = init || {};
  return {store: store, ls: {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = v; }}}; }
function tvs(o){ return Object.keys(o.cls).filter(function(c){ return c.indexOf('tv-') === 0; }).sort(); }
function shot(o){ return [tvs(o), o.segs.map(function(s){ return s.getAttribute('aria-pressed'); }), o.ic.textContent, o.one.title,
  o.one.getAttribute('aria-label')]; }
"""


def test_view_cycle_persists_per_device():
    r = _run("""var store = {}, w = bootTalk(SRC, {win: {localStorage: {getItem: function(k){ return store[k] || null; },
        setItem: function(k, v){ store[k] = v; }}}});
      w.win.talkView.cycle(); w.win.talkView.cycle(); return {v: store['talk:view']};""")
    assert r == {"v": "a"}


def test_view_set_marks_the_root_and_both_handles():
    """판단 4·47·57 — 기기에 남긴 값(`talk:view`)으로 시작해 뿌리 class 하나(`tv-b`·`tv-l`·`tv-a`)를 단다. 세 칸은
    `aria-pressed`, 좁은 창 단추는 지금 방식 아이콘 하나 + `title`·`aria-label` 「도구 보기: X」(#2291). 칸을 누르면 그 값,
    단추는 다음."""
    r = _run("""var m = mem({'talk:view': 'a'}), w = bootTalk(SRC, {win: {localStorage: m.ls}, pre: heads}), o = w.one, r = {};
      r.boot = shot(o);
      press(w, {'data-act': 'view-set', 'data-v': 'l'}); r.set = shot(o).concat([m.store['talk:view']]);
      press(w, {'data-act': 'view'}); r.cyc = shot(o).concat([m.store['talk:view']]);
      w.win.talkView.set('zz'); r.bad = tvs(o);
      w.win.talkView.set('b'); r.api = [tvs(o), m.store['talk:view']];
      return r;""", _VIEW)
    assert r["boot"] == [["tv-a"], ["false", "false", "true"], "unfold_more", "도구 보기: 전부 펼침 — 누르면 묶음", "도구 보기: 전부 펼침 — 누르면 묶음"]
    assert r["set"] == [["tv-l"], ["false", "true", "false"], "density_small", "도구 보기: 줄마다 — 누르면 전부 펼침", "도구 보기: 줄마다 — 누르면 전부 펼침", "l"]
    assert r["cyc"] == [["tv-a"], ["false", "false", "true"], "unfold_more", "도구 보기: 전부 펼침 — 누르면 묶음", "도구 보기: 전부 펼침 — 누르면 묶음", "a"]
    assert r["bad"] == ["tv-a"]
    assert r["api"] == [["tv-b"], "b"]


def test_view_defaults_to_bundle_when_storage_is_empty_bad_or_blocked():
    """저장소가 없거나 모르는 값이거나 던져도 묶음(`b`)으로 시작하고, 돌리기도 넘어지지 않는다."""
    r = _run("""var a = bootTalk(SRC, {pre: heads}), b = bootTalk(SRC, {win: {localStorage: mem({'talk:view': 'zz'}).ls}, pre: heads});
      var c = bootTalk(SRC, {win: {get localStorage(){ throw new Error('막힘'); }}, pre: heads});
      var o = [tvs(a.one), tvs(b.one), tvs(c.one)];
      c.win.talkView.cycle(); o.push(tvs(c.one));
      return o;""", _VIEW)
    assert r == [["tv-b"], ["tv-b"], ["tv-b"], ["tv-l"]]


_BUNDLE = r"""
/* 묶음 한 벌 — `.tb` 와 그 머리 `.tg`(열쇠 없음, `aria-expanded` 는 머리가 든다) */
function bundle(k, h, cls){ var tb = new D(k, h, cls), tg = new D('', '', ['tg']);
  tg.parentNode = tb; tb.tg = tg; tb.querySelector = function(s){ return s === '.tg' ? tg : null; }; return tb; }
"""


def test_bundle_open_survives_merge():
    """Task 7 리뷰 넘김 1 — 편 묶음(`.tb.open`)은 줄이 더 붙어 지문이 바뀌어도(노드가 갈려도) 편 채다. 머리 `.tg` 의
    `aria-expanded` 도 따른다. 접힌 묶음은 접힌 채다."""
    from test_sessionchat_js import _DIV, _TREE
    r = _run(_TREE + _DIV + _BUNDLE + """var w = boot(SRC), old = new N('root'), neu = new N('root');
      old.insertBefore(bundle('b:t1', '1', ['tb', 'open']), null); old.insertBefore(bundle('b:t2', '1', ['tb']), null);
      neu.insertBefore(bundle('b:t1', '2', ['tb']), null); neu.insertBefore(bundle('b:t2', '2', ['tb']), null);
      w.win.scMerge(old, neu);
      return old.children.map(function(c){ return [c.k, c.h, c.cls(), c.tg.getAttribute('aria-expanded')]; });""")
    assert r == [["b:t1", "2", "open tb", "true"], ["b:t2", "2", "tb", "false"]]


def test_bundle_head_toggles_only_that_bundle_and_remembers_nothing():
    """판단 8 — 묶음 머리 누름·Enter·Space 는 그 묶음의 `open` 만 바꾼다(`aria-expanded` 는 머리). 보기 방식은 그대로, 기기에
    남기지 않는다."""
    from test_sessionchat_js import _DIV, _TREE
    r = _run(_TREE + _DIV + _BUNDLE + """var m = mem(), w = bootTalk(SRC, {win: {localStorage: m.ls}}), tb = bundle('b:t1', '1', ['tb']), o = {};
      w.emit(w.one.root, 'click', {target: {closest: function(){ return tb.tg; }}});
      o.click = [tb.cls(), tb.tg.getAttribute('aria-expanded')];
      var e1 = w.emit(w.one.root, 'keydown', {key: 'Enter', target: tb.tg});
      o.enter = [tb.cls(), tb.tg.getAttribute('aria-expanded'), e1.defaultPrevented];
      var e2 = w.emit(w.one.root, 'keydown', {key: ' ', target: tb.tg});
      o.space = [tb.cls(), e2.defaultPrevented];
      o.view = [tvs(w.one), Object.keys(m.store)];
      return o;""", _VIEW)
    assert r["click"] == ["open tb", "true"]
    assert r["enter"] == ["tb", "false", True]
    assert r["space"] == ["open tb", True]
    assert r["view"] == [["tv-b"], []]


_SFOLD = r"""
/* 배치 세션 이음매 하나와 그 세션 줄 하나 — 이음매 지문 `h` 가 바뀌면(살아 있는 셈) 노드가 갈린다 */
function sfoldFrag(stamp, h){
  return '<div class="sc-frag" data-stamp="' + stamp + '" data-block="idle" data-live="1" data-asked="1" data-wait="0"'
    + ' data-sent="1000000" data-from=""><div class="sc-log" role="log">'
    + '<div class="seam sfold" data-k="s:0000000a" data-h="' + h + '" role="button" tabindex="0" aria-expanded="false"></div>'
    + '<div class="ln tool" data-k="t:1" data-h="1" data-fold="0000000a"></div></div></div>';
}
function unfoldStyle(p){ return p.a.root.children.filter(function(c){ return c.id === 'tk-unfold'; })[0]; }
"""

_HIDE = ".talk.tv-b#sessionchat .sc-log>[data-fold]"


def test_batch_session_unfold_rewrites_one_style_and_survives_the_repaint():
    """판단 58 — 묶음 보기는 배치 세션 줄(`[data-fold]`)을 숨기고, 접힌 이음매를 누르면 그 sid8 만 `<style id="tk-unfold">` 규칙
    에서 뺀다(줄 노드는 안 건드린다). 이음매 셈이 바뀌어 노드가 갈려도 편 채(`aria-expanded`), 다시 누르면 접는다. 줄마다
    보기에서는 접지 않고 누름도 아무 일 없다. 펼침은 면을 떠날 때 남기지 않는다(기억 안 함)."""
    r = _run("""var store = {}, ls = {}, o = {};
      var ss = {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = v; }};
      var p = talkPane({win: {sessionStorage: ss, addEventListener: function(t, f){ ls[t] = f; }}}), w = p.w;
      w.reply(w.lastLoad(), 200, sfoldFrag('s1', '1')); await flush();
      var st = unfoldStyle(p), seam = p.body.querySelector('.seam'), line = p.body.querySelector('[data-k="t:1"]');
      function hit(x){ w.emit(p.a.root, 'click', {target: {closest: function(){ return x; }}}); }
      o.first = [st.textContent, seam.getAttribute('aria-expanded')];
      hit(seam); o.open = [st.textContent, seam.getAttribute('aria-expanded')];
      w.fire(); w.reply(w.lastLoad(), 200, sfoldFrag('s2', '2')); await flush();
      var seam2 = p.body.querySelector('.seam');
      o.repaint = [seam2 !== seam, seam2.getAttribute('aria-expanded'), st.textContent, p.body.querySelector('[data-k="t:1"]') === line,
                   Object.keys(line.at).sort()];
      ls.pagehide(); o.saved = JSON.parse(store['talk:7']).open;
      hit(seam2); o.shut = [st.textContent, seam2.getAttribute('aria-expanded')];
      w.win.talkView.set('l'); o.line = [seam2.getAttribute('aria-expanded')];
      hit(seam2); o.line.push(st.textContent);
      o.styles = p.a.root.children.filter(function(c){ return c.id === 'tk-unfold'; }).length;
      return o;""", _PANE + _SFOLD)
    assert r["first"] == [_HIDE + "{display:none}", "false"]
    assert r["open"] == [_HIDE + ':not([data-fold="0000000a"]){display:none}', "true"]
    assert r["repaint"] == [True, "true", _HIDE + ':not([data-fold="0000000a"]){display:none}', True,
                            ["class", "data-fold", "data-h", "data-k"]]
    assert r["saved"] == []
    assert r["shut"] == [_HIDE + "{display:none}", "false"]
    assert r["line"] == ["true", _HIDE + "{display:none}"]
    assert r["styles"] == 1


def test_o_key_cycles_the_tool_view_and_is_listed():
    """글쇠 `o` — 대화 면(`window.talkView` 가 있을 때)만 막고 돌린다(코드 화면의 `o` 는 그대로 annot.js 몫). 도움말 겹침은
    대화 면 뿌리(`.sc.talk`, 판정 C14)가 있을 때만, /keys 표에 한 행."""
    import keys_page
    src = ui.KEYS_JS
    assert "case 'o':if(window.talkView){e.preventDefault();talkView.cycle();}break;" in src
    # ? 겹침은 키 표 하나에서 그린다(#2345 판단 18) — 대화 면의 o 줄은 대화 면 뿌리가 있을 때만. 현황 PC 탭(#20228)의
    # o 줄도 그 화면 뿌리일 때만, 저장소 고르는 판(#20179 판 5)의 o 줄은 그 판이 섰을 때만, 이슈 둘레(#20806)의 o 줄은 그 그림일 때만, 살펴보고 만들기(#20897)의 o 줄은 그 쪽일 때만 —
    # 모두 화면 한정이라 한 화면에 겹쳐 뜨지 않는다
    import keytable
    assert sorted(r.when for r in keytable.ROWS if r.keys == ("o",)) == ["#ar-root", "#im", "#sec-pc", ".sc.talk", "[data-pcs]", "[data-rp]"]
    assert "#sessionchat.talk" not in src
    # 키 표 하나(#2345 판단 18) — 키 칸의 「대화 면」 꼬리는 줄의 자리(where)로 옮겼다
    # 12항 1 — 글 속 화살표를 말로
    assert any(k == "<kbd>o</kbd>" and d.endswith(" — 대화 면의 도구 보기를 묶음, 줄마다, 전부 펼침 순으로 바꾼다. 기기마다 기억한다. 단축키를 켰을 때만")
               for k, d in keys_page.FIXED)


def test_inner_fold_stays_open_when_its_line_is_replaced():
    """Task 7 리뷰 넘김 3 — 「커밋 n건」 줄에 커밋이 붙어 지문이 바뀌어도 안쪽 접이(줄 열쇠를 딴 `data-k`)는 편 채다."""
    from test_sessionchat_js import _MINI
    r = _run(_MINI + """var w = boot(SRC);
      function line(h){ return new E('div', {'class': 'ln hist', 'data-k': 'h:commits:a', 'data-h': h},
        [new E('details', {'class': 'more', 'data-k': 'h:commits:a:more'})]); }
      var old = new E('div', {}, [line('1')]); old.children[0].children[0].open = true;
      w.win.scMerge(old, new E('div', {}, [line('2')]));
      return [old.children[0].getAttribute('data-h'), old.children[0].children[0].open];""")
    assert r == ["2", True]


_IO = r"""
/* 가짜 관찰자 — 지켜보는 줄을 적어 두고, 시험이 `ioFire()` 로 「보인다」를 알린다 */
var IOS = [];
function FakeIO(cb){ this.cb = cb; this.on = []; IOS.push(this); }
FakeIO.prototype.observe = function(el){ this.on.push(el); };
FakeIO.prototype.unobserve = function(el){ this.on = this.on.filter(function(x){ return x !== el; }); };
FakeIO.prototype.disconnect = function(){ this.on = []; };
function watched(){ return IOS.reduce(function(n, o){ return n + o.on.length; }, 0); }
function ioFire(){ IOS.forEach(function(o){ o.cb(o.on.map(function(el){ return {target: el, isIntersecting: true}; })); }); }
/* 이음매 자리 — `data-top` 이 상자 위 끝에서 그 줄 머리까지(흐름 상자는 0) */
E.prototype.getBoundingClientRect = function(){ var t = +(this.at['data-top'] || 0); return {top: t, bottom: t + 10, height: 10}; };
function olderLine(f){ return '<div class="older" data-k="older" data-h="' + f + '"><button class="btn ghost" type="button"'
  + ' data-act="older" data-from="' + f + '">앞</button></div>'; }
"""


def test_hash_anchor_lands_on_the_seam_before_older_lines_load_by_themselves():
    """리뷰 Important 1 — 해시 이음매를 찾는 받기(`from=s:<sid8>`) 동안은 흐름이 맨 위라 앞 회차 줄이 보인다. 관찰자를 그 전에
    켜면 그 줄이 커서를 바꿔 이음매 조각을 버리고 맨 아래로 간다. 처음 자리를 잡은 뒤에만 그 줄을 지켜본다."""
    r = _run("""var p = talkPane({win: {location: {hash: '#s-abcd1234'}, IntersectionObserver: FakeIO}}), w = p.w, o = {};
      w.reply(w.lastLoad(), 200, tflow('s1', ['a']).replace('<div class="sc-log" role="log">',
        '<div class="sc-log" role="log">' + olderLine('2026-12-01T10:00:00'))); await flush();
      var c = w.lastLoad();
      o.anchor = [c.url.indexOf('from=s%3Aabcd1234') > 0, watched()];
      ioFire();
      o.still = w.lastLoad() === c;
      w.reply(c, 200, tflow('s2', ['a']).replace('<div class="sc-log" role="log">', '<div class="sc-log" role="log">'
        + olderLine('2026-11-30T10:00:00') + '<div class="seam" id="s-abcd1234" data-k="s:abcd1234" data-h="1" data-top="300"></div>'));
      await flush();
      o.after = [p.body.scrollTop, watched()];
      return o;""", _PANE + _IO)
    assert r["anchor"] == [True, 0]                 # 이음매를 찾는 동안은 앞 회차 줄을 안 지켜본다
    assert r["still"] is True                       # 그래서 이음매 받기가 그대로 산다
    assert r["after"] == [300, 1]                   # 이음매로 가고, 그 뒤에야 지켜본다


def test_open_sheet_is_not_replaced_by_the_one_second_update():
    """리뷰 Minor 2(controller 가 Important 로 — GC 「열린 시트」) — 시트가 열린 동안 상태 글이 바뀐 조각이 와도 시트 몸통 노드를
    그대로 둔다(고르던 라디오의 초점이 안 빠진다). 몸통은 흐름에도 남지 않는다. 닫은 뒤 오는 조각은 바꾼다."""
    r = _run("""var dlg = new E('dialog', {}), o = {};
      dlg.showModal = function(){ this.open = true; }; dlg.close = function(){ this.open = false; };
      var p = talkPane({pre: function(a){ a.root.sel['.tk-sheet'] = dlg; }}), w = p.w;
      function sh(stamp, word){ return tflow(stamp, ['a']).replace('<div class="sc-log"', '<div class="sc-sheetx" data-k="sheet" data-h="'
        + word + '"><label class="r"><input type="radio" name="tk-sid" value="x"><span class="stw">' + word + '</span></label></div>'
        + '<div class="sc-log"'); }
      w.reply(w.lastLoad(), 200, sh('s1', '쉬는 중')); await flush();
      var first = dlg.children[0];
      w.emit(p.a.root, 'click', {target: {closest: function(){ return {getAttribute: function(x){ return x === 'data-act' ? 'sheet' : null; }}; }}});
      w.fire(); w.reply(w.lastLoad(), 200, sh('s2', '작업 중')); await flush();
      o.open = [dlg.open, dlg.children[0] === first, dlg.children.length, !!p.body.querySelector('.sc-sheetx')];
      dlg.close();
      w.fire(); w.reply(w.lastLoad(), 200, sh('s3', '쉬는 중 ')); await flush();
      o.shut = [dlg.children[0] !== first, dlg.children[0].getAttribute('data-h')];
      return o;""", _PANE + _IO)
    assert r["open"] == [True, True, 1, False]
    assert r["shut"] == [True, "쉬는 중 "]


def test_pending_bubble_survives_repaint_and_leaves_when_the_server_line_lands():
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.one.ta.value = '사진 간다'; w.emit(w.one.form, 'submit');
      var x = w.xhrs[0], before = w.pendCount();
      w.reply(w.lastLoad(), 200, tfrag('s2')); await flush();
      var still = w.pendCount();
      x.respond(200, JSON.stringify({ok: true, mid: 'c0000000e', state: 'sent'})); await flush();
      w.reply(w.lastLoad(), 200, tfrag('s3').replace('<div class="sc-log">',
        '<div class="sc-log"><div class="ln mine" data-k="m:c0000000e" data-h="1"></div>')); await flush();
      return {ta: w.one.ta.value, before: before, still: still, after: w.pendCount()};""")
    assert r == {"ta": "", "before": 1, "still": 1, "after": 0}


def test_withdraw_puts_text_back():
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.one.ta.value = '돌아올 글'; w.emit(w.one.form, 'submit'); w.xhrs[0].fail(); await flush();
      w.clickPend('again'); return {ta: w.one.ta.value, n: w.pendCount()};""")
    assert r == {"ta": "돌아올 글", "n": 0}



_FILES = r"""
var MB = 1048576;
function pics(){ return [{name: 'a.jpg', type: 'image/jpeg', size: 3.5 * MB}, {name: 'b.jpg', type: 'image/jpeg', size: 3.5 * MB}]; }
function pickFiles(w, list){ w.one.pick.files = list; w.emit(w.one.pick, 'change'); }
/* 가짜 sessionStorage·IndexedDB — 쓴 것을 `ss`·`db` 에 남긴다 */
function store(ss){ return {getItem: function(k){ return k in ss ? ss[k] : null; }, setItem: function(k, v){ ss[k] = String(v); },
  removeItem: function(k){ delete ss[k]; }}; }
function idb(db){
  return {open: function(){
    var rq = {}, conn = {createObjectStore: function(){}, close: function(){}, transaction: function(){
      var t = {objectStore: function(){ return {put: function(v, k){ db[k] = v; }, 'delete': function(k){ delete db[k]; },
        getAllKeys: function(){ var q = {}; setImmediate(function(){ q.result = Object.keys(db); if (q.onsuccess) q.onsuccess(); }); return q; },
        get: function(k){ var q = {}; setImmediate(function(){ q.result = db[k]; if (q.onsuccess) q.onsuccess(); }); return q; }}; }};
      return t; }};
    rq.result = conn; setImmediate(function(){ if (rq.onsuccess) rq.onsuccess(); }); return rq;
  }};
}
"""


def test_chips_show_preview_or_size_with_a_remove_button_and_a_total():
    """판단 35 — 고른 파일마다 칩(그림은 미리보기, 그 밖은 `description` + 크기, [빼기] 숨은 글 「빼기」) + 끝에 「n개 · 합계 x.xMB」.
    [빼기]를 누르면 그 파일만 빠진다."""
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      pickFiles(w, [{name: 'a.jpg', type: 'image/jpeg', size: 3.5 * MB}, {name: 'r.pdf', type: 'application/pdf', size: MB}]);
      var kids = w.one.prev.children, o = {};
      o.n = kids.length;
      o.img = kids[0].children[0].tagName;
      o.doc = kids[1].children[0].innerHTML;
      o.x = [kids[0].children[1].title, kids[0].children[1].innerHTML.indexOf('빼기') >= 0];
      o.sum = kids[2].textContent;
      kids[0].children[1].onclick();
      o.left = [w.one.prev.children.length, w.one.prev.children[1].textContent];
      return o;""", _FILES)
    assert r["n"] == 3 and r["img"] == "IMG"
    assert "description" in r["doc"] and "1.0MB" in r["doc"]
    assert r["x"] == ["빼기", True]
    assert r["sum"] == "2개 · 합계 4.5MB"
    assert r["left"] == [2, "1개 · 합계 1.0MB"]


def test_send_posts_by_xhr_and_shows_the_upload_bubble_at_once():
    """판단 36 — 보내기는 XMLHttpRequest 로 같은 POST(`Accept: application/json`). 누르는 즉시 `.tk-pend` 에 말풍선(열쇠 `p:<n>`,
    「올리는 중 0%」, 그림마다 막대, 취소 그림), 입력칸과 칩은 곧바로 빈다. fetch POST 는 없다."""
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.one.ta.value = '오류 화면'; pickFiles(w, pics()); w.emit(w.one.form, 'submit');
      var x = w.xhrs[0], b = w.one.pend.children[0];
      var o = {req: [x.method, x.url, x.headers.Accept], parts: x.body.parts.map(function(p){ return p[0] + '=' + p[1]; }),
               posts: w.posts().length, ta: w.one.ta.value, prev: w.one.prev.children.length, k: b.dataset.k, cls: b.className,
               up: b.innerHTML.indexOf('올리는 중 <span class="tk-upn">0</span>%') >= 0,
               bars: b.innerHTML.split('class="bar"').length - 1, abort: b.innerHTML.indexOf('data-sa="undo"') >= 0,
               txt: b.innerHTML.indexOf('오류 화면') >= 0};
      x.progress(4 * MB, 7 * MB + 1000);
      x.respond(200, JSON.stringify({ok: true, mid: 'c1', state: 'sent'})); await flush();
      o.sent = [w.pendCount(), b.innerHTML.indexOf('<div class="sa-line">보내는 중</div>') >= 0, b.innerHTML.indexOf('data-sa="stop"') >= 0,
                b.innerHTML.split('width:100%').length - 1];
      return o;""", _FILES)
    assert r["req"] == ["POST", "/issues/7/sessionchat", "application/json"]
    assert re.fullmatch("once=[0-9a-f]{20}", r["parts"].pop(3))                  # 답을 못 받으면 같은 열쇠로 되묻는다(이슈 #20705)
    assert r["parts"] == ["token=tok", f"sid={sd.SID}", "text=오류 화면", "img=a.jpg", "img=b.jpg"]
    assert r["posts"] == 0 and r["ta"] == "" and r["prev"] == 0
    assert r["k"] == "p:1" and r["cls"] == "ln mine pend"
    assert r["up"] and r["bars"] == 2 and r["abort"] and r["txt"]
    assert r["sent"] == [1, True, True, 2]


def test_failure_without_mid_offers_resend_with_the_same_form_and_withdraw():
    """판단 37 — mid 없는 실패(4xx·5xx·네트워크)는 그 말풍선이 「전달 안 됨 · {까닭}」 + 점 셋(다시 쓰기·다른 대화로·다시 보내기, 테두리 `--danger` 는
    `bad`). 다시 보내기는 같은 FormData 를 새 요청으로 올린다. 1초 갱신이 와도 말풍선은 남는다."""
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.one.ta.value = '글'; pickFiles(w, pics()); w.emit(w.one.form, 'submit');
      w.xhrs[0].respond(400, JSON.stringify({error: '파일이 너무 크다'})); await flush();
      var b = w.one.pend.children[0], o = {};
      o.bad = [b.className, b.innerHTML.indexOf('<div class="sa-line bad">전달 안 됨 · 파일이 너무 크다</div>') >= 0,
               b.innerHTML.indexOf('role="menuitem" data-sa="resend"') >= 0, b.innerHTML.indexOf('role="menuitem" data-sa="again"') >= 0,
               b.innerHTML.indexOf('class="bar"') < 0];
      w.reply(w.lastLoad(), 200, tfrag('s2')); await flush();
      o.kept = w.pendCount();
      w.xhrs[0].fail();
      w.clickPend('resend');
      o.again = [w.xhrs.length, w.xhrs[1].body === w.xhrs[0].body, b.className, b.innerHTML.indexOf('data-sa="undo"') >= 0];
      w.xhrs[1].fail(); await flush();
      o.net = b.innerHTML.indexOf('<div class="sa-line bad">전달 안 됨 · 관제소에 닿지 못했다</div>') >= 0;
      return o;""", _FILES)
    assert r["bad"] == ["ln mine pend bad", True, True, True, True]
    assert r["kept"] == 1
    assert r["again"] == [2, True, "ln mine pend", True]
    assert r["net"] is True


def test_abort_returns_text_and_files_in_front_of_what_was_typed_since():
    """올리기 그만 — 요청을 끊고 말풍선을 걷고 글·파일을 입력칸으로 되돌린다. 그 사이 쓴 글이 있으면 되돌린 글 뒤에 줄바꿈으로
    붙는다. 끊은 요청의 늦은 응답은 무시한다."""
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.one.ta.value = '먼저 글'; pickFiles(w, pics()); w.emit(w.one.form, 'submit');
      w.one.ta.value = '새 글';
      w.clickPend('undo');
      var o = {aborted: w.xhrs[0].aborted, n: w.pendCount(), ta: w.one.ta.value, chips: w.one.prev.children.length};
      w.xhrs[0].respond(200, JSON.stringify({ok: true, mid: 'c2'})); await flush();
      o.late = w.pendCount();
      return o;""", _FILES)
    assert r == {"aborted": True, "n": 0, "ta": "먼저 글\n새 글", "chips": 3, "late": 0}


def test_failed_with_mid_waits_for_the_server_line_and_retarget_goes_to_the_note_line():
    """502 `state:"failed"` 도 mid 가 있으면 그 글은 기록에 섰다 — 말풍선은 「전달 안 됨」(`bad`)으로 섰다가 그 줄이 설 때 걷힌다
    (「전달 안 됨」을 두 번 안 그린다). `retarget` 이 있으면 알림 줄에 그 `note`."""
    r = _run("""var ns; var w = bootTalk(SRC, {pre: function(o){ ns = new El('DIV'); o.root.sel['.sc-noteslot'] = ns; }});
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.one.ta.value = '다음 회차에'; w.emit(w.one.form, 'submit');
      w.xhrs[0].respond(502, JSON.stringify({error: '다음 회차가 아직 안 떴다', mid: 'c3', state: 'failed'})); await flush();
      var o = {bad: w.one.pend.children[0].className, n: w.pendCount()};
      w.one.ta.value = '둘째'; w.emit(w.one.form, 'submit');
      w.xhrs[1].respond(200, JSON.stringify({ok: true, mid: 'c4', retarget: {sid: SID2, note: '3회차로 보냈다'}})); await flush();
      o.note = ns.innerHTML.indexOf('3회차로 보냈다') >= 0;
      w.reply(w.lastLoad(), 200, tfrag('s3').replace('<div class="sc-log">',
        '<div class="sc-log"><div class="ln mine" data-k="m:c3" data-h="1"></div><div class="ln mine" data-k="m:c4" data-h="1"></div>'));
      await flush();
      o.after = w.pendCount();
      return o;""", _FILES)
    assert r == {"bad": "ln mine pend bad", "n": 1, "note": True, "after": 0}


def test_unlanded_bubble_leaves_after_the_linger_window():
    """mid 를 받고도 그 줄이 흐름에 안 서는 보기(`?session=` 에서 다른 세션으로 넘긴 글)는 30초 뒤 걷는다."""
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.one.ta.value = '글'; w.emit(w.one.form, 'submit');
      w.xhrs[0].respond(200, JSON.stringify({ok: true, mid: 'c5'})); await flush();
      w.tick(29000); w.reply(w.lastLoad(), 200, tfrag('s2')); await flush();
      var before = w.pendCount();
      w.tick(2000); w.reply(w.lastLoad(), 200, tfrag('s3')); await flush();
      return [before, w.pendCount()];""", _FILES)
    assert r == [1, 0]


def test_draft_text_and_files_survive_leaving_the_face_and_clear_on_send():
    """16절 29 → 이슈 #20252 — 글은 기기 저장소 `localStorage` `talk:draft:<iid>`(입력마다 `{t, at}`), 고른 파일은 IndexedDB(`File`
    배열, 열쇠 iid). 다시 열면(새 창이어도 — 기기 저장소라) 둘 다 돌아온다. 보낸 글은 받아질(mid) 때까지 저장소에 남고(실패하면 창을
    바꿔도 남는다, 리뷰 2), 받아지면 지운다."""
    r = _run("""var ls = {'talk:draft:7': JSON.stringify({t: '쓰던 글', at: 1000000})}, db = {'7': pics()};
      var w = bootTalk(SRC, {win: {localStorage: store(ls), sessionStorage: store({}), indexedDB: idb(db)}}); await flush(); await flush();
      var o = {ta: w.one.ta.value, chips: w.one.prev.children.length};
      w.one.ta.value = '쓰던 글 더'; w.emit(w.one.ta, 'input');
      o.saved = JSON.parse(ls['talk:draft:7']).t;
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.emit(w.one.form, 'submit'); await flush(); await flush();
      o.pending = [w.one.ta.value, JSON.parse(ls['talk:draft:7']).t, '7' in db];
      w.xhrs[0].respond(200, JSON.stringify({ok: true, mid: 'c5'})); await flush();
      o.cleared = ['talk:draft:7' in ls, '7' in db];
      return o;""", _FILES)
    assert r == {"ta": "쓰던 글", "chips": 3, "saved": "쓰던 글 더", "pending": ["", "쓰던 글 더", False],
                 "cleared": [False, False]}


def test_failed_send_keeps_the_draft_and_later_writing_wins():
    """리뷰 2 — 관제소에 못 닿은 보내기(mid 없음)는 저장소 글을 지우지 않는다(새 창이 되살린다). 받아졌을 때 저장소 글이 그새 쓴 다른
    글이면 그 글은 두고, 거둔 글은 글 칸으로 돌아와 다시 저장된다."""
    r = _run("""var ls = {}, w = bootTalk(SRC, {win: {localStorage: store(ls), sessionStorage: store({})}}), o = {};
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.one.ta.value = '못 간 글'; w.emit(w.one.ta, 'input'); w.emit(w.one.form, 'submit'); await flush();
      w.xhrs[0].fail(); await flush();
      o.failed = JSON.parse(ls['talk:draft:7']).t;
      w.one.ta.value = '새 글'; w.emit(w.one.ta, 'input'); w.emit(w.one.form, 'submit'); await flush();
      w.one.ta.value = '그 뒤 쓴 글'; w.emit(w.one.ta, 'input');
      w.xhrs[1].respond(200, JSON.stringify({ok: true, mid: 'c6'})); await flush();
      o.kept = JSON.parse(ls['talk:draft:7']).t;
      return o;""", _FILES)
    assert r == {"failed": "못 간 글", "kept": "그 뒤 쓴 글"}


def test_window_follows_another_windows_draft_change_unless_edited_here():
    """리뷰 1(b) — 다른 창(폰 앱이 알림으로 연 새 창)이 쓰던 글을 보내 지우면, 이 창 글 칸이 마지막으로 맞춘 글 그대로일 때 따라 비운다
    (`storage` 이벤트와 다시 보일 때). 이 창에서 고친 글이 있으면 그대로 둔다 — 옛 창이 한 글자로 다시 저장해 두 번 나가지 않게."""
    r = _run("""var ls = {'talk:draft:7': JSON.stringify({t: '보낼 글', at: 1000000})}, L = {};
      var w = bootTalk(SRC, {win: {localStorage: store(ls), sessionStorage: store({}), addEventListener: function(t, f){ L[t] = f; }}});
      var o = {start: w.one.ta.value};
      delete ls['talk:draft:7']; L.storage({key: 'talk:draft:7'});
      o.cleared = w.one.ta.value;
      ls['talk:draft:7'] = JSON.stringify({t: '다른 창 글', at: 1000000}); L.storage({key: 'talk:draft:7'});
      o.follow = w.one.ta.value;
      w.one.ta.value = '여기서 고침';                                  /* input 전 — 맞춘 뒤 이 창에서 바뀐 글 */
      delete ls['talk:draft:7']; L.storage({key: 'talk:draft:7'});
      o.mine = w.one.ta.value;
      L.storage({key: 'talk:view'});
      return o;""", _FILES)
    assert r == {"start": "보낼 글", "cleared": "", "follow": "다른 창 글", "mine": "여기서 고침"}


def test_old_tab_draft_moves_to_device_storage_once():
    """이슈 #20252 — 옛 탭 저장소(sessionStorage)의 맨 글은 처음 열 때 기기 저장소로 한 번 옮기고 탭 쪽은 지운다. 기기 저장소를 못 쓰면
    (던짐) 탭 저장소에 남는다 — 글을 잃지 않는다."""
    r = _run("""var ls = {}, ss = {'talk:draft:7': '탭에 쓰던 글'};
      var w = bootTalk(SRC, {win: {localStorage: store(ls), sessionStorage: store(ss)}}); await flush();
      var o = {ta: w.one.ta.value, ls: JSON.parse(ls['talk:draft:7']).t, ss: 'talk:draft:7' in ss};
      var ss2 = {'talk:draft:7': '막힌 기기'};
      var b = bootTalk(SRC, {win: {get localStorage(){ throw new Error('막힘'); }, sessionStorage: store(ss2)}}); await flush();
      o.blocked = [b.one.ta.value, ss2['talk:draft:7']];
      return o;""", _FILES)
    assert r == {"ta": "탭에 쓰던 글", "ls": "탭에 쓰던 글", "ss": False, "blocked": ["막힌 기기", "막힌 기기"]}


def test_draft_prune_drops_old_empty_and_overflow():
    """이슈 #20252 — 쓰던 글은 `DRAFT_DAYS`(14) 일 지난 것·빈 글을 버리고, 남은 것이 `DRAFT_MAX`(40) 를 넘으면 오래된 것부터 버린다.
    다른 열쇠는 보지 않는다. 옛 맨 글(JSON 아님)은 막 쓴 것으로 읽는다."""
    r = _run("""var S = bootTalk(SRC).win.scSec, D = 86400000, now = 100 * D, es = [];
      es.push(['talk:draft:1', S.pack('새 글', now - D)]);
      es.push(['talk:draft:2', S.pack('묵은 글', now - 15 * D)]);
      es.push(['talk:draft:3', S.pack('  ', now)]);
      es.push(['talk:draft:4', '옛 맨 글']);
      es.push(['talk:7', S.pack('다른 열쇠', 0)]);
      var many = [];
      for (var i = 0; i < 45; i++) many.push(['talk:draft:' + (100 + i), S.pack('글', now - i * 1000)]);
      return {drop: S.prune(es, now), over: S.prune(many, now), old: S.unpack('옛 맨 글', 5), nul: S.unpack(null, 5)};""", _FILES)
    assert r["drop"] == ["talk:draft:2", "talk:draft:3"]
    assert r["over"] == [f"talk:draft:{100 + i}" for i in range(40, 45)]
    assert r["old"] == {"t": "옛 맨 글", "at": 5, "f": []} and r["nul"] is None


def test_new_window_prunes_stale_drafts_of_other_issues():
    """처음 열 때 기기 저장소의 묵은 쓰던 글(다른 이슈 것도)을 버린다 — 저장소가 끝없이 자라지 않게(이슈 #20252). 대역 시계는 1000000 이다."""
    r = _run("""var D = 86400000, ls = {'talk:draft:3': JSON.stringify({t: '묵은 글', at: 1000000 - 20 * D}),
                 'talk:draft:4': JSON.stringify({t: '새 글', at: 1000000}), 'talk:view': 'a'};
      var st = store(ls);
      st.key = function(i){ return Object.keys(ls)[i]; };
      Object.defineProperty(st, 'length', {get: function(){ return Object.keys(ls).length; }});
      bootTalk(SRC, {win: {localStorage: st, sessionStorage: store({})}}); await flush();
      return Object.keys(ls).sort();""", _FILES)
    assert r == ["talk:draft:4", "talk:view"]


_SIDF = r"""
/* 받는 세션을 싣는 흐름 조각 — 서버가 고른 받는 세션(`data-sid`) */
function sfrag(stamp, s, lock){ return tfrag(stamp, '', lock).replace(' data-lock=', ' data-sid="' + s + '" data-lock='); }
function sentSid(x){ return x.body.parts.filter(function(p){ return p[0] === 'sid'; })[0][1]; }
"""


def test_unpicked_target_follows_the_fragment_when_a_session_appears():
    """최종 리뷰 I1 장면 A — 세션 없이 연 면(숨은 칸 `sid=""`)에 세션이 뜨면 1초 갱신 조각의 `data-sid` 를 따른다. 보내기와
    조작(멈춤)이 그 세션으로 간다(400 「세션 ID 꼴이 아니다」가 아니다). 고른 적이 없으니 흐름은 빈 sid 로 받는다(서버가 고른다)."""
    r = _run("""var w = bootTalk(SRC, {sid: ''}), o = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', '', 'none')); await flush();
      o.u1 = w.lastLoad().url;
      w.reply(w.lastLoad(), 200, sfrag('s2', SID2, '')); await flush();
      o.sel = w.one.sel.value;
      o.u2 = w.lastLoad().url;
      w.one.ta.value = '새 세션에'; w.emit(w.one.form, 'submit');
      o.sent = sentSid(w.xhrs[0]);
      press(w, {'data-act': 'stop'});
      o.stop = w.posts()[0].o.body.split('&').filter(function(x){ return /^sid=/.test(x); })[0];
      return o;""", _SIDF)
    assert r["u1"].startswith("/issues/7/talk/flow?sid=&") and r["u2"].startswith("/issues/7/talk/flow?sid=&")
    assert r["sel"] == sd.SID2 and r["sent"] == sd.SID2 and r["stop"] == f"sid={sd.SID2}"


def test_retarget_moves_the_target_to_the_new_generation():
    """최종 리뷰 I1 장면 B — 인계 중 보낸 글의 응답이 `retarget.sid` 를 주면 받는 세션을 그 세션으로 바꾼다(설계 6.7). 다음 글은
    새 세대로 간다. 알림 줄의 `note` 는 바꾼 뒤에도 남는다."""
    r = _run("""var ns; var w = bootTalk(SRC, {pre: function(o){ ns = new El('DIV'); o.root.sel['.sc-noteslot'] = ns; }}), o = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', SID, '')); await flush();
      w.one.ta.value = '첫 글'; w.emit(w.one.form, 'submit');
      o.first = sentSid(w.xhrs[0]);
      w.xhrs[0].respond(200, JSON.stringify({ok: true, mid: 'c7', state: 'sent',
                                             retarget: {sid: SID2, note: '인계 중 — 2회차로 보낸다'}})); await flush();
      o.sel = w.one.sel.value;
      o.note = ns.innerHTML.indexOf('2회차로 보낸다') >= 0;
      w.one.ta.value = '둘째 글'; w.emit(w.one.form, 'submit');
      o.second = sentSid(w.xhrs[1]);
      return o;""", _SIDF)
    assert r == {"first": sd.SID, "sel": sd.SID2, "note": True, "second": sd.SID2}


def test_sheet_pick_wins_over_the_fragment_sid():
    """고친 뒤 양 상태 — 사람이 시트로 고른 받는 세션(옛 세대도)은 1초 갱신 조각의 `data-sid` 가 바꾸지 않는다. 흐름도 그 sid 로
    받는다. 지금 받는 세션을 그대로 골라도 고른 것이 된다."""
    r = _run("""var dlg = {open: false, textContent: '', appendChild: function(){},
        showModal: function(){ this.open = true; }, close: function(){ this.open = false; }}, o = {};
      var w = bootTalk(SRC, {pre: function(o){ o.root.sel['.tk-sheet'] = dlg; }});
      w.reply(w.lastLoad(), 200, sfrag('s1', SID, '')); await flush();
      w.emit(w.one.root, 'change', {target: {name: 'tk-sid', value: SID, getAttribute: function(){ return null; }}});
      o.same = w.lastLoad().url;
      w.reply(w.lastLoad(), 200, sfrag('s2', SID2, '')); await flush();
      o.kept = [w.one.sel.value, w.lastLoad().url.indexOf('?sid=' + SID + '&') >= 0];
      w.one.ta.value = '옛 세대에'; w.emit(w.one.form, 'submit');
      o.sent = sentSid(w.xhrs[0]);
      return o;""", _SIDF)
    assert r["same"] == f"/issues/7/talk/flow?sid={sd.SID}"
    assert r["kept"] == [sd.SID, True] and r["sent"] == sd.SID


def test_failed_with_mid_turns_red_stays_and_resends_by_mid():
    """최종 리뷰 I3 — 502 `failed` + mid(인계 중 새 세대 소켓 없음)는 곧바로 「전달 안 됨 · 까닭」 + 점 셋(다시 보내기·다시 쓰기). 그 실이
    대화를 안 그려 서버 줄이 안 서도 30초 뒤에 걷히지 않는다. [다시 보내기]는 같은 FormData 를 다시 올리지 않고 #2112 `resend`
    (그 글을 쓴 sid·mid)로 보낸다. 다시 보낸 글이 받히면 그 새 mid 의 줄이 설 때 걷힌다."""
    r = _run("""var w = bootTalk(SRC), o = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', SID, '')); await flush();
      w.one.ta.value = '다음 회차에'; w.emit(w.one.form, 'submit');
      w.xhrs[0].respond(502, JSON.stringify({error: '다음 회차가 아직 안 떴다', mid: 'c3', state: 'failed'})); await flush();
      var b = w.one.pend.children[0];
      o.bad = [b.className, b.innerHTML.indexOf('<div class="sa-line bad">전달 안 됨 · 다음 회차가 아직 안 떴다</div>') >= 0,
               b.innerHTML.indexOf('role="menuitem" data-sa="resend"') >= 0, b.innerHTML.indexOf('role="menuitem" data-sa="again"') >= 0];
      w.tick(31000); w.reply(w.lastLoad(), 200, sfrag('s2', SID, '')); await flush();
      o.kept = w.pendCount();
      w.clickPend('resend');
      var post = w.posts()[w.posts().length - 1];
      o.resend = [post.o.method, post.url, post.o.body.indexOf('sid=' + SID) >= 0, post.o.body.indexOf('mid=c3') >= 0,
                  w.xhrs.length, b.className, b.innerHTML.indexOf('data-sa="undo"') >= 0];
      w.reply(post, 200, JSON.stringify({ok: true, state: 'sent', mid: 'c8'})); await flush();
      o.sent = [w.pendCount(), b.className];
      w.reply(w.lastLoad(), 200, sfrag('s3', SID, '').replace('<div class="sc-log">',
        '<div class="sc-log"><div class="ln mine" data-k="m:c8" data-h="1"></div>')); await flush();
      o.after = w.pendCount();
      return o;""", _SIDF)
    assert r["bad"] == ["ln mine pend bad", True, True, True]
    assert r["kept"] == 1
    assert r["resend"] == ["POST", "/issues/7/sessionchat/resend", True, True, 1, "ln mine pend", True]
    assert r["sent"] == [1, "ln mine pend"]
    assert r["after"] == 0


def test_failed_bubble_resends_to_the_sid_the_server_wrote_the_row_under():
    """인계 중 소켓 보내기 실패는 행을 새 세대 sid 로 쓰고 응답 `sid` 로 알린다 — [다시 보내기]는 보낸 sid 가 아니라 그 sid 로
    `resend` 한다(보낸 sid 로는 「그 글이 없다」 409)."""
    r = _run("""var w = bootTalk(SRC);
      w.reply(w.lastLoad(), 200, sfrag('s1', SID, '')); await flush();
      w.one.ta.value = '인계 중'; w.emit(w.one.form, 'submit');
      w.xhrs[0].respond(502, JSON.stringify({error: '세션에 못 보냈다: 끊김', mid: 'c9', state: 'failed', sid: SID2})); await flush();
      w.clickPend('resend');
      var post = w.posts()[w.posts().length - 1];
      return {url: post.url, sid: post.o.body.split('&').filter(function(x){ return /^sid=/.test(x); })[0],
              mid: post.o.body.indexOf('mid=c9') >= 0, recv: w.one.sel.value};""", _SIDF)
    assert r == {"url": "/issues/7/sessionchat/resend", "sid": f"sid={sd.SID2}", "mid": True, "recv": sd.SID}


def test_tool_all_fetches_the_tool_url_from_data_flow():
    """[다 보기](설계 6.5) — 주소는 뿌리 `data-flow` 끝 `/flow` 를 `/tool` 로 바꾸고 `data-call` 을 첫 `:` 에서 갈라 싣는다."""
    r = _run("""var w = bootTalk(SRC);
      press(w, {'data-act': 'tool-all', 'data-call': SID + ':toolu_1'});
      return {url: w.lastLoad().url, want: '/issues/7/talk/tool?sid=' + encodeURIComponent(SID) + '&tid=toolu_1'};""")
    assert r["url"] == r["want"]


_ALL = r"""
/* 가짜 노드의 class 달기를 적는다(사전 점검 P6) — 공용 `_MINI` 의 `classList.add/remove` 는 빈 함수라 이 시험에서만 덮는다.
   생성자의 `this.classList = …` 대입은 원형의 setter 가 받아 버린다 */
Object.defineProperty(E.prototype, 'classList', {configurable: true, set: function(){}, get: function(){
  var s = this;
  function list(){ return (s.at['class'] || '').split(/\s+/).filter(Boolean); }
  return {contains: function(c){ return list().indexOf(c) >= 0; },
          add: function(c){ var l = list(); if (l.indexOf(c) < 0) l.push(c); s.at['class'] = l.join(' '); },
          remove: function(c){ s.at['class'] = list().filter(function(x){ return x !== c; }).join(' '); }};
}});
/* 결과가 200줄을 넘는 도구 줄 하나 — 지문 `h` 가 바뀌면(도장이 바뀐 갱신) 줄 노드가 갈린다 */
function allFrag(stamp, h, call){
  return '<div class="sc-frag" data-stamp="' + stamp + '" data-block="idle" data-live="1" data-asked="1" data-wait="0"'
    + ' data-sent="1000000" data-from=""><div class="sc-log" role="log">'
    + '<div class="ln tool" data-k="t:toolu_1" data-h="' + h + '" role="button" aria-expanded="false"><div class="out">'
    + '<div class="blk res"><span class="lb2">결과</span><pre class="hl rows">a</pre><pre class="hl rows x200">b</pre>'
    + '<span class="meta more200">나머지 1줄 · <button type="button" class="btn sm ghost" data-act="tool-all" data-call="'
    + (call === undefined ? SID + ':toolu_1' : call) + '">다 보기</button></span></div></div></div></div></div>';
}
function allState(p){
  var ln = p.body.querySelector('[data-k="t:toolu_1"]'), res = ln.querySelector('.blk.res'), box = res.querySelectorAll('.tk-all');
  return {ln: ln, res: res.classList.contains('all'), n: box.length, text: box.length ? box[0].textContent : null,
          pre: box.length ? box[0].querySelectorAll('pre').length : 0,
          fail: ln.querySelectorAll('.more200').map(function(m){ return m.querySelectorAll('.meta').length; })[0]};
}
"""


def test_tool_all_survives_line_replacement():
    """판 2 Review Focus 4 — [다 보기]로 받은 전문은 그 줄 `.blk.res` 에 class `all` 과 `.tk-all` 하나로 서고, 같은 열쇠·다른 지문의
    조각이 줄 노드를 갈아도 다시 선다. 단추 누름은 도구 줄을 접고 펴지 않는다(단추가 `.ln.tool[role=button]` 안이다). 받기에
    실패하면 단추 옆 「전문을 못 받았다」가 하나만 서고, 다시 누르면 또 받는다. 받는 동안 다시 눌러도 한 번만 받는다."""
    r = _run("""var p = talkPane(), w = p.w, o = {};
      w.reply(w.lastLoad(), 200, allFrag('s1', '1')); await flush();
      var s = allState(p), btn = s.ln.querySelector('[data-act=tool-all]');
      function hit(){ w.emit(p.a.root, 'click', {target: btn}); }
      hit(); o.url = w.lastLoad().url;
      o.row = [s.ln.classList.contains('open'), s.ln.getAttribute('aria-expanded')];
      w.fail(w.lastLoad(), 'Failed to fetch'); await flush();
      hit(); w.reply(w.lastLoad(), 500, 'boom'); await flush();
      s = allState(p); o.failed = [s.fail, s.res, s.n];
      hit(); var n = w.loads().length;
      hit(); o.busy = w.loads().length - n;
      w.reply(w.lastLoad(), 200, '<pre class="hl rows all">X</pre>'); await flush();
      s = allState(p); o.first = [s.res, s.n, s.text, s.pre];
      var ln1 = s.ln;
      w.fire(); w.reply(w.lastLoad(), 200, allFrag('s2', '2')); await flush();
      s = allState(p); o.after = [s.ln !== ln1, s.res, s.n, s.text, s.pre];
      w.fire(); w.reply(w.lastLoad(), 200, allFrag('s3', '2')); await flush();
      s = allState(p); o.same = [s.res, s.n, s.text];
      return o;""", _PANE + _ALL)
    assert r["url"] == "/issues/7/talk/tool?sid=" + sd.SID + "&tid=toolu_1"
    assert r["row"] == [False, "false"]
    assert r["failed"] == [1, False, 0]
    assert r["busy"] == 0
    assert r["first"] == [True, 1, "X", 1]
    assert r["after"] == [True, True, 1, "X", 1]
    assert r["same"] == [True, 1, "X"]


def test_tool_all_without_a_sid_or_flow_url_says_it_failed():
    """Task 6 고침 1 — `data-call` 에 sid 가 없거나(`:` 앞이 빔·`:` 없음) 뿌리 `data-flow` 가 `/flow` 로 끝나지 않으면 받지 않고
    실패 글 「전문을 못 받았다」 하나를 세운다(조용히 아무 일 없지 않게)."""
    r = _run("""var o = {};
      async function one(call, flow){
        var p = talkPane(), w = p.w;
        w.reply(w.lastLoad(), 200, allFrag('s1', '1', call)); await flush();
        if (flow !== undefined) p.a.root.dataset.flow = flow;
        var s = allState(p), btn = s.ln.querySelector('[data-act=tool-all]'), n = w.loads().length;
        w.emit(p.a.root, 'click', {target: btn}); w.emit(p.a.root, 'click', {target: btn}); await flush();
        s = allState(p);
        return [w.loads().length - n, s.fail, s.res];
      }
      o.colon = await one(':toolu_1');
      o.bare = await one('toolu_1');
      o.flow = await one(undefined, '/issues/7/talk/state');
      return o;""", _PANE + _ALL)
    assert r == {"colon": [0, 1, False], "bare": [0, 1, False], "flow": [0, 1, False]}


def _seams_flow():
    """이음매 둘(지난 회차 `11112222` · 마지막 회차 `abcd1234`)과 줄 셋이 든 첫 조각"""
    return ("""tflow('s1', ['a']).replace('<div class="sc-log" role="log">', '<div class="sc-log" role="log">'"""
            """ + '<div class="seam" id="s-11112222" data-k="s:11112222" data-h="1" data-top="200"></div>'"""
            """ + '<div class="ln" data-k="b" data-h="1"></div>'"""
            """ + '<div class="seam" id="s-abcd1234" data-k="s:abcd1234" data-h="1" data-top="300"></div>')""")


def test_hash_of_the_newest_session_opens_at_the_bottom():
    """이슈 #2377 — 세션 링크·권한 알림(옛 「지금」 화면도)은 지금 회차 해시(`#s-<sid8>`)를 싣는다. 그 이음매가 흐름의 마지막 회차면
    회차 첫머리가 아니라 맨 아래에서 연다(첫머리에 서면 방금 일어난 줄이 화면 밖에 남는다)."""
    r = _run("""var p = talkPane({win: {location: {hash: '#s-abcd1234'}, IntersectionObserver: FakeIO}}), w = p.w;
      w.reply(w.lastLoad(), 200, """ + _seams_flow() + """); await flush();
      return [p.body.scrollTop, p.body.scrollHeight - p.body.clientHeight];""", _PANE + _IO)
    assert r[0] == r[1] and r[0] > 300               # 맨 아래(이음매 자리 300 이 아니다)


def test_hash_of_an_older_session_still_lands_on_its_seam():
    """이슈 #2377 이 남긴 갈래 — 지난 회차 해시는 그대로 그 회차 이음매로 간다(회차를 짚어 보는 링크다)."""
    r = _run("""var p = talkPane({win: {location: {hash: '#s-11112222'}, IntersectionObserver: FakeIO}}), w = p.w;
      w.reply(w.lastLoad(), 200, """ + _seams_flow() + """); await flush();
      return p.body.scrollTop;""", _PANE + _IO)
    assert r == 200


# ── 폰 메신저 꼴(이슈 #2395) — 부제 먹이기·보내기⇄멈춤·길게 누르기의 보내는 때 ─────────────────────────────────────

_BAR = r"""
/* 대역 요소 — 속성·class 를 쥔다(El 은 둘 다 반쪽이다) */
function at(el, cls){
  var a = {}, c = {}; (cls || '').split(' ').filter(Boolean).forEach(function(x){ c[x] = 1; });
  el.getAttribute = function(k){ return k in a ? a[k] : null; };
  el.setAttribute = function(k, v){ a[k] = String(v); if (k === 'class') { c = {}; String(v).split(' ').forEach(function(x){ if (x) c[x] = 1; }); } };
  el.removeAttribute = function(k){ delete a[k]; };
  el.hasAttribute = function(k){ return k in a; };
  el.classList = {contains: function(x){ return !!c[x]; }, add: function(x){ c[x] = 1; }, remove: function(x){ delete c[x]; }};
  return el;
}
/* 숨은 지금 줄 — 종류 `kind`, 이름 칸 글 `word`(색 `tone`), 턴 걸린 시간 `el`, [멈춤] 단추가 있나 `stop` */
function nowLine(o, kind, word, tone, el, stop){
  var n = at(new El('DIV')), k = at(new El('SPAN'), 'k ' + tone), sec = new El('SPAN');
  n.setAttribute('data-kind', kind);
  k.childNodes = [{nodeType: 1, classList: {contains: function(x){ return x === 'msr'; }}, childNodes: [{nodeType: 3, nodeValue: 'progress_activity'}]},
                  {nodeType: 3, nodeValue: word}];
  sec.querySelectorAll = function(){ return el ? [{textContent: '1.2초'}, {textContent: el}] : []; };
  n.sel = {'.k': k, '.sec': sec};
  if (stop) n.sel['[data-act=stop]'] = new El('BUTTON');
  o.mid.sel = {'.now': n};
  if (kind === 'busy') o.mid.sel['.now[data-kind=busy]'] = n;
  return n;
}
function bar(o, opts){
  o.subw = new El('SPAN'); o.dot = at(new El('I'), 'tk-dot idle');
  o.root.sel['.tk-subw'] = o.subw; o.root.sel['.tk-dot'] = o.dot;
  var sub = new El('DIV'), sl = new El('DIV');
  sl.querySelectorAll = function(){ return (opts.sl || []).map(function(t){ return {textContent: t}; }); };
  sub.sel = {'.sc-sl': sl}; o.root.sel['.sc-subslot'] = sub;
  at(o.btn); o.btn.setAttribute('data-tip', '이 세션에 글과 파일을 보낸다'); o.btn.setAttribute('title', '이 세션에 글과 파일을 보낸다');
  o.btn._html = '<span class="msr" aria-hidden="true">send</span> <span class="sc-lab">보내기</span>';
  if (opts.lp) { o.lp = new El('DIV'); o.lp.hidden = true; o.form.sel['.tk-lp'] = o.lp; }
}
var PHONE = {matchMedia: function(){ return {matches: true, addEventListener: function(){}}; }};
"""


def _bar_run(scenario):
    return _run(scenario, extra=_BAR)


def test_stop_mode_needs_a_busy_session_and_an_empty_composer():
    r = _bar_run("""var w = bootTalk(SRC), b = w.win.scBar;
      return {stop: [b.stopMode(true, true, false, 0, false), b.stopMode(true, true, true, 0, false), b.stopMode(true, true, false, 1, false),
                     b.stopMode(true, false, false, 0, false), b.stopMode(false, true, false, 0, false), b.stopMode(true, true, false, 0, true)]};""")
    assert r["stop"] == [True, False, False, False, False, False]


def test_subtitle_follows_the_judgment_and_the_context_share():
    """부제는 숨은 지금 줄의 글이 아니라 판정(`WDBusy.judge`, 이슈 #20026)에서 온다. 늦은 카드가 지금 줄 자리를 차지하면 종류가 무엇이든
    「답 기다림」이다."""
    r = _bar_run("""El.prototype.getAttribute = function(){ return null; };      /* 조각 뿌리의 `data-ph-n` 을 읽는다 */
      var w = bootTalk(SRC, {win: PHONE, pre: function(o){
        bar(o, {sl: ['Opus 5.5 high', '컨텍스트 9%', '7일 93%']}); nowLine(o, 'busy', '작업 중', 'ok', '3분 2초', true); }});
      w.reply(w.lastLoad(), 200, tfrag('s1').replace('data-block="idle"', 'data-block="busy"')); await flush();
      var o = w.one, txt = function(){ return o.subw.innerHTML.replace(/<[^>]*>/g, ''); }, busy = [txt(), o.dot.getAttribute('class')];
      o.mid.sel = {'.cq': new El('DIV')};                 /* 카드가 지금 줄 자리를 차지했다 */
      w.reply(w.lastLoad(), 304, ''); await flush();     /* 응답마다 다시 판정한다 */
      return {busy: busy, card: [txt(), o.dot.getAttribute('class')]};""")
    assert r["busy"] == ["작업 중 · #7 · 컨텍스트 9%", "tk-dot mk ok"]     # 신호(`data-sig`) 없는 조각 — 시간은 안 지어낸다
    assert r["card"] == ["답 기다림 · #7 · 컨텍스트 9%", "tk-dot mk warn"]


def test_send_button_turns_to_stop_while_busy_and_back_when_typing_and_its_tap_stops():
    r = _bar_run("""var w = bootTalk(SRC, {win: PHONE, pre: function(o){ bar(o, {}); nowLine(o, 'busy', '작업 중', 'ok', '1분', true); }});
      var o = w.one, b = o.btn, stop = [b.innerHTML, b.classList.contains('tk-stopbtn'), b.getAttribute('aria-label')];
      var ev = w.emit(o.form, 'submit', {type: 'submit'}), posted = w.posts().map(function(c){ return c.url; });
      o.ta.value = '그건 건드리지 마'; w.emit(o.ta, 'input');
      var typed = [b.innerHTML, b.classList.contains('tk-stopbtn'), b.getAttribute('data-tip')];
      return {stop: stop, prevented: ev.defaultPrevented, posted: posted, typed: typed};""")
    assert "stop" in r["stop"][0] and "멈춤" in r["stop"][0] and r["stop"][1] is True
    assert r["stop"][2] == "모두 멈춤 — 도는 도구가 끝나면 세운다"
    assert r["prevented"] is True and r["posted"] == ["/issues/7/sessionchat/stop"]      # 지금 줄 [멈춤]과 같은 조작
    assert "send" in r["typed"][0] and "보내기" in r["typed"][0] and r["typed"][1] is False
    assert r["typed"][2] == "이 세션에 글과 파일을 보낸다"                                 # 툴팁도 되돌린다


def test_no_stop_mode_when_not_busy_or_already_stopping_or_on_a_wide_screen():
    r = _bar_run("""
      var idle = bootTalk(SRC, {win: PHONE, pre: function(o){ bar(o, {}); nowLine(o, 'idle', '쉬는 중', 'idle', '', false); }});
      var stopping = bootTalk(SRC, {win: PHONE, pre: function(o){ bar(o, {}); nowLine(o, 'busy', '멈추는 중', 'ok', '1분', false); }});
      var wide = bootTalk(SRC, {pre: function(o){ bar(o, {}); nowLine(o, 'busy', '작업 중', 'ok', '1분', true); }});
      return [idle, stopping, wide].map(function(w){ return w.one.btn.classList.contains('tk-stopbtn'); });""")
    assert r == [False, False, False]


_LP = r"""
/* 그 ms 로 건 산 타이머만 부른다(다른 타이머 — 흐름 받기 — 는 그대로) */
function fireMs(w, ms){ w.timers.filter(function(t){ return t.live && t.ms === ms; }).forEach(function(t){ t.live = false; t.fn(); }); }
function ptr(w, el, t){ return w.emit(el, t, {button: 0, clientX: 5, clientY: 5, stopPropagation: function(){}}); }
function clk(w, el){ return w.emit(el, 'click', {stopPropagation: function(){}}); }
/* 대역 `esqFeel`(web/feel.js 이슈 #20186) — `press` 가 받은 것을 적고, 발동(`onFire`)·취소(`onCancel`)는 시험이 부른다 */
function feelStub(){
  var S = {K: {hold: 500, eatLong: 1000}, pressed: [], buzzed: [], entered: [], left: []};
  S.press = function(el, o){ S.pressed.push({el: el, o: o}); return function(){}; };
  S.buzz = function(ms){ S.buzzed.push(ms === undefined ? null : ms); };
  S.enter = function(el){ S.entered.push(el); return Promise.resolve(); };
  S.leave = function(el){ S.left.push(el); return Promise.resolve(); };
  return S;
}
function pressOf(w, o){ var l = w.win.esqFeel.pressed.filter(function(p){ return p.el === o.btn; }); return l[l.length - 1]; }
/* 길게 누르기 — 누름(press 시작) → 다 참(onFire) → 뗌 */
function longPress(w, o){
  var p = pressOf(w, o);
  ptr(w, o.btn, 'pointerdown'); p.o.onStart(); p.o.onFire(); var open = !o.lp.hidden; ptr(w, o.btn, 'pointerup'); return open;
}
/* 짧은 누름 — 다 차기 전에 뗌(onCancel) */
function tapPress(w, o){ var p = pressOf(w, o); ptr(w, o.btn, 'pointerdown'); p.o.onStart(); ptr(w, o.btn, 'pointerup'); p.o.onCancel(); }
"""


def test_no_lp_constants():
    """이슈 #20186 — 보내기 길게 누르기의 시계·움직임 문턱은 `esqFeel.press`(Motion press 진행, `K.hold` 500ms·직선 8px)가
    정한다. 엔진 머리의 옛 상수(450ms·축별 10px)와 직접 진동이 남지 않는다."""
    src = ui.SESSIONCHAT_JS
    assert "LP_MS" not in src and "LP_MOVE" not in src and "LP_EAT_MS" not in src
    assert "navigator.vibrate" not in src
    assert "window.Motion" not in src and "Motion." not in src


def test_send_hold_fires_through_feel_press():
    """보내기 단추는 `esqFeel.press` 로 묶이고(시간은 안 넘긴다 — `K.hold` 500ms), 다 차면(`onFire`) 진동하고 메뉴가 스프링으로
    든다. 일하는 중이 아니거나 보낼 글이 없으면 다 차도 메뉴가 안 뜬다. 데스크톱(폰 판정 아님)에서도 묶인다."""
    r = _run("""var F = feelStub();
      var w = bootTalk(SRC, {win: {esqFeel: F}, pre: function(o){ bar(o, {lp: true}); nowLine(o, 'busy', '작업 중', 'ok', '1분', true); }});
      var o = w.one, p = pressOf(w, o);
      var bound = {n: F.pressed.length, el: !!p && p.el === o.btn, ms: p ? (p.o.ms === undefined ? null : p.o.ms) : -1,
                   fns: p ? [typeof p.o.onStart, typeof p.o.onFire, typeof p.o.onCancel] : []};
      p.o.onStart(); p.o.onFire();
      var empty = [o.lp.hidden, F.buzzed.length, F.entered.length];       /* 보낼 글이 없다 — 안 뜬다 */
      o.ta.value = '끝나면 이것도';
      p.o.onStart(); p.o.onFire();
      var open = [o.lp.hidden, F.buzzed.length, F.entered.length === 1 && F.entered[0] === o.lp];
      var eat = clk(w, o.btn).defaultPrevented;                           /* 놓은 손의 click 은 보내지 않는다 */
      return {bound: bound, empty: empty, open: open, eat: eat, xhrs: w.xhrs.length};""", extra=_BAR + _LP)
    assert r["bound"] == {"n": 1, "el": True, "ms": None, "fns": ["function", "function", "function"]}
    assert r["empty"] == [True, 0, 0]
    assert r["open"] == [False, 1, True]
    assert r["eat"] is True and r["xhrs"] == 0


def test_send_hold_marks_the_ring_only_when_the_menu_can_open():
    """진행 테(`--hold`)는 메뉴가 뜰 수 있는 누름에만 보인다 — `onStart` 가 그때의 판정으로 `tk-lpon` 을 달고 뗀다(CSS 가 그것 없는
    `holding` 의 테·눌림을 끈다)."""
    r = _run("""var F = feelStub();
      var w = bootTalk(SRC, {win: {esqFeel: F}, pre: function(o){ bar(o, {lp: true}); nowLine(o, 'busy', '작업 중', 'ok', '1분', true); }});
      var o = w.one, p = pressOf(w, o), on = function(){ return o.btn.classList.contains('tk-lpon'); };
      p.o.onStart(); var empty = on(); p.o.onCancel();
      o.ta.value = '이것도'; p.o.onStart(); var typed = on(); p.o.onCancel();
      o.ta.value = ''; p.o.onStart(); var again = on();
      return [empty, typed, again];""", extra=_BAR + _LP)
    assert r == [False, True, False]


def test_send_menu_leaves_with_feel_then_hides():
    """메뉴 닫기는 `esqFeel.leave` 뒤에 숨긴다(들고 남 — 지우는 것은 부르는 쪽 몫). 나가는 동안 다시 누른 항목은 보내지 않는다."""
    r = _run("""var F = feelStub();
      var w = bootTalk(SRC, {win: {esqFeel: F}, pre: function(o){ bar(o, {lp: true}); nowLine(o, 'busy', '작업 중', 'ok', '1분', true); }});
      var o = w.one, p = pressOf(w, o);
      o.ta.value = '이 턴 끝나면';
      p.o.onStart(); p.o.onFire();
      var item = {target: {closest: function(){ return {getAttribute: function(a){ return a === 'data-when' ? 'after' : null; }}; }}};
      w.emit(o.lp, 'click', item);
      var leaving = [o.lp.hidden, F.left.length === 1 && F.left[0] === o.lp, w.xhrs.length];
      w.emit(o.lp, 'click', item);                                       /* 나가는 동안의 두 번째 누름 */
      await flush();
      return {leaving: leaving, after: [o.lp.hidden, w.xhrs.length, F.left.length]};""", extra=_BAR + _LP)
    assert r["leaving"] == [False, True, 1]
    assert r["after"] == [True, 1, 1]


def test_send_hold_with_the_real_feel_module_fires_at_500ms():
    """대역 없이 진짜 `web/feel.js`(Motion 없는 대체 경로 — 포인터 시계)가 앞에 실린 차례로 — 500ms 에 메뉴가 뜨고 옛 450ms 에는
    안 뜬다. 움직임 줄이기 문맥(`PHONE` 대역의 matchMedia 는 다 맞음)이라 진행은 `holding` class 만 선다."""
    r = _run("""var w = bootTalk(SRC, {win: PHONE, pre: function(o){ bar(o, {lp: true}); nowLine(o, 'busy', '작업 중', 'ok', '1분', true); }});
      var o = w.one; o.ta.value = '끝나면 이것도'; w.emit(o.ta, 'input');
      ptr(w, o.btn, 'pointerdown');
      var holding = o.btn.classList.contains('holding'), at450 = w.timers.filter(function(t){ return t.live && t.ms === 450; }).length;
      fireMs(w, 500);
      var open = !o.lp.hidden, after = o.btn.classList.contains('holding');
      ptr(w, o.btn, 'pointerup');
      return {feel: !!w.win.esqFeel && w.win.esqFeel.K.hold, holding: holding, at450: at450, open: open, after: after,
              eat: clk(w, o.btn).defaultPrevented};""", extra=_BAR + _LP)
    assert r == {"feel": 500, "holding": True, "at450": 0, "open": True, "after": False, "eat": True}


def test_long_press_without_a_click_does_not_swallow_the_next_tap():
    """리뷰 I2 — 메뉴를 연 뒤 click 없이 끝난 길게 누르기(Android 길게 누름·메뉴 위로 끌어 뗌)는 먹기 표지를 남겨 다음 짧은
    누름을 말없이 삼켰다. 새 누름(pointerdown)이 표지를 내리고, 누름 없이 와도(키보드) 뗀 뒤 1초면 내려간다. 길게 누른 바로
    그 손의 click 은 여전히 먹는다."""
    r = _run("""var w = bootTalk(SRC, {win: {esqFeel: feelStub()}, pre: function(o){ bar(o, {lp: true}); nowLine(o, 'busy', '작업 중', 'ok', '1분', true); }});
      var o = w.one; o.ta.value = '끝나면 이것도';
      var opened = longPress(w, o);
      tapPress(w, o);
      var tap = clk(w, o.btn).defaultPrevented;
      longPress(w, o);
      var armed = w.timers.filter(function(t){ return t.live && t.ms === 1000; }).length;
      fireMs(w, 1000);
      var key = clk(w, o.btn).defaultPrevented;
      longPress(w, o);
      var eat = clk(w, o.btn).defaultPrevented;
      var left = w.timers.filter(function(t){ return t.live && t.ms === 1000; }).length;   /* 먹은 click 이 1초 타이머를 걷었다 */
      return {opened: opened, tap: tap, armed: armed, key: key, eat: eat, left: left};""", extra=_BAR + _LP)
    assert r == {"opened": True, "tap": False, "armed": 1, "key": False, "eat": True, "left": 0}


def test_send_button_does_not_turn_to_stop_right_after_a_send():
    """리뷰 I3 — 보내기가 칸을 비우는 순간 단추가 [멈춤]이 되면 폰의 두 번 누름이 보내고 곧바로 멈춘다. 보낸 뒤 1.5초가 지나고
    그 뒤 흐름 조각이 설 때까지(늦은 쪽) [멈춤]이 아니고, 그 사이 빈 칸 누름은 전처럼 「보낼 글이나 파일이 없다」다."""
    r = _run("""El.prototype.getAttribute = function(){ return null; };      /* 조각 뿌리의 `data-ph-n` 을 읽는다 */
      var w = bootTalk(SRC, {win: PHONE, pre: function(o){ bar(o, {}); nowLine(o, 'busy', '작업 중', 'ok', '1분', true); }});
      var o = w.one, b = o.btn, st = function(){ return b.classList.contains('tk-stopbtn'); };
      var before = st();
      o.ta.value = '이것도 해 줘'; w.emit(o.ta, 'input');
      w.emit(o.form, 'submit', {type: 'submit'});
      var sent = [w.xhrs.length, st()];
      var tap = w.emit(o.form, 'submit', {type: 'submit'});
      var second = [w.posts().map(function(c){ return c.url; }), w.xhrs.length, o.err.textContent, st()];
      w.tick(1600); w.emit(o.ta, 'input');
      var timeOnly = st();                                       /* 1.5초는 지났지만 보낸 뒤 조각이 아직 안 섰다 */
      w.reply(w.lastLoad(), 200, tfrag('s2')); await flush();
      var both = st();
      /* 조각이 먼저 서고 시간이 늦게 차는 꼴 */
      o.ta.value = '하나 더'; w.emit(o.ta, 'input'); w.emit(o.form, 'submit', {type: 'submit'});
      w.tick(200); w.fire();                                     /* 다음 흐름 받기를 건다 */
      w.reply(w.lastLoad(), 200, tfrag('s3')); await flush();
      var fragOnly = st();
      w.tick(1400); w.emit(o.ta, 'input');
      return {before: before, sent: sent, tapPrevented: tap.defaultPrevented, second: second, timeOnly: timeOnly,
              both: both, fragOnly: fragOnly, later: st()};""", extra=_BAR)
    assert r["before"] is True                                   # 보내기 전 빈 칸은 [멈춤] 그대로(이 갈래의 꼴)
    assert r["sent"] == [1, False]
    assert r["second"] == [[], 1, "보낼 글이나 파일이 없다", False] and r["tapPrevented"] is True
    assert r["timeOnly"] is False and r["both"] is True
    assert r["fragOnly"] is False and r["later"] is True


def test_empty_send_opens_the_decision_card_that_waits():
    """이슈 #20825 — 글이 비었을 때 남은 결정이 있으면 그 카드를 편다. 펼 카드가 없으면 전처럼 까닭 한 줄이고, 글이 있으면 글이 나간다."""
    r = _run("""var w = bootTalk(SRC, {win: PHONE, pre: function(o){ bar(o, {}); }}), o = w.one, n = 0, has = true;
      o.root.dcApi = {ask: function(){ n++; return has; }};
      w.emit(o.form, 'submit', {type: 'submit'});
      var opened = [n, o.err.textContent, w.xhrs.length];
      has = false; w.emit(o.form, 'submit', {type: 'submit'});
      var none = [n, o.err.textContent, w.xhrs.length];
      o.ta.value = '글'; w.emit(o.ta, 'input'); w.emit(o.form, 'submit', {type: 'submit'});
      return {opened: opened, none: none, text: [n, w.xhrs.length]};""", extra=_BAR)
    assert r == {"opened": [1, "", 0], "none": [2, "보낼 글이나 파일이 없다", 0], "text": [2, 1]}


def test_long_press_menu_sends_the_same_form_with_when():
    r = _bar_run("""var w = bootTalk(SRC, {pre: function(o){ bar(o, {lp: true}); nowLine(o, 'busy', '작업 중', 'ok', '1분', true); }});
      var o = w.one;
      o.ta.value = '이 턴 끝나면 이것도';
      w.emit(o.lp, 'click', {target: {closest: function(){ return {getAttribute: function(a){ return a === 'data-when' ? 'after' : null; }}; }}});
      var x = w.xhrs[0];
      await flush();                                     /* 닫기는 `esqFeel.leave` 뒤에 숨긴다 */
      return {url: x && x.url, parts: x ? x.body.parts : [], hidden: o.lp.hidden};""")
    assert r["url"] == "/issues/7/sessionchat"
    assert ["when", "after"] in r["parts"] and ["text", "이 턴 끝나면 이것도"] in r["parts"]
    assert r["hidden"] is True


def test_after_answer_keeps_the_pending_bubble_like_held_and_shows_the_stop_note():
    r = _run("""var w = bootTalk(SRC); var o = w.one;
      o.ta.value = '멈추고 보내기'; w.emit(o.form, 'submit', {type: 'submit'});
      w.xhrs[0].respond(200, JSON.stringify({ok: true, state: 'after', mode: 'socket', mid: 'm9', chat_id: 3,
                                             stop_note: '멈춤을 못 걸었다 — 세션이 이미 쉬는 중이다'}));
      return {n: w.pendCount(), err: o.err.textContent, cls: o.pend.children[0].className};""")
    assert r["n"] == 1 and "bad" not in r["cls"]          # 서버 줄(m:m9)이 설 때까지 보낸 말풍선으로 남는다
    assert r["err"] == "멈춤을 못 걸었다 — 세션이 이미 쉬는 중이다"


# ── 대화 ⋮ 메뉴 붙이기(이슈 #20061 작업 7) — `root.scApi`·`web/talkmenu.js` 의 `bind` ───────────────────────────────────

def test_talk_root_exposes_the_menu_api():
    r = _run("""var w = bootTalk(SRC); var a = w.one.root.scApi;
      return {keys: Object.keys(a).sort(), view: w.win.talkView.get()};""")
    assert r == {"keys": ["append", "atEnd", "below", "body", "busy", "clearSent", "compose", "composeHold", "confirmSlot", "earlier", "fill", "flow", "focus", "fold",
                          "from", "hasty", "keepCompose", "kill", "lock", "mark", "op", "parts", "pend", "pends", "post", "press", "reading", "ready", "refit", "refresh",
                          "relayConfirm", "shown", "stand", "standing", "state", "sway", "toEnd", "toLine", "unfold", "unsent", "write"],
                 "view": "b"}


def test_talk_api_handles_for_stepping_through_my_messages():
    """#20071 Task 4 — 오가기(`web/talkmine.js`)가 쓰는 손잡이. `from` 은 앞 회차 커서를 바꾸고 stamp 없이 곧바로 받고, `earlier` 는 그
    세션의 잘린 앞부분 단추를 한 걸음 누르고(단추가 없거나 이미 그 자리면 거짓), `unfold` 는 배치 세션을 편다(다시 불러도 접지 않는다), `composeHold` 는
    뿌리 `tk-hold`, `toLine` 은 그 줄을 흐름 위 끝에서 `off` 아래에, `toEnd` 는 맨 아래로. 조각을 그릴 때마다 `tk:frag` 를 낸다."""
    r = _run("""var evs = [], cls = {}, o = {};
      var p = talkPane({win: {CustomEvent: function(t){ this.type = t; }}, pre: function(a){
        a.root.dispatchEvent = function(e){ evs.push(e.type); return true; };
        a.root.classList = {contains: function(c){ return c === 'talk' || !!cls[c]; }, add: function(c){ cls[c] = 1; },
                            remove: function(c){ delete cls[c]; }}; }}), w = p.w, api = p.a.root.scApi;
      var cut = '<div class="seam" data-k="s:abcd1234" data-h="1"><button data-act="before" data-before="abcd1234:500"></button></div>';
      w.reply(w.lastLoad(), 200, tflow('s1', ['m:x']).replace('<div class="sc-log" role="log">', '<div class="sc-log" role="log">' + cut));
      await flush();
      o.frags = evs.filter(function(t){ return t === 'tk:frag'; }).length;
      o.body = api.body === p.body;
      api.from('s:abcd1234'); o.from = w.lastLoad().url;
      w.reply(w.lastLoad(), 200, tflow('s2', ['m:x']).replace('<div class="sc-log" role="log">', '<div class="sc-log" role="log">' + cut));
      await flush();
      o.frags2 = evs.filter(function(t){ return t === 'tk:frag'; }).length;
      o.earlier = [api.earlier('abcd1234'), w.lastLoad().url, api.earlier('ffffffff'), api.earlier('abcd1234')];
      api.unfold('0000000a'); api.unfold('0000000a');
      var st = p.a.root.children.filter(function(c){ return c.id === 'tk-unfold'; })[0];
      o.unfold = st.textContent;
      api.composeHold(true); o.hold = !!cls['tk-hold']; api.composeHold(false); o.unhold = !!cls['tk-hold'];
      var ln = p.body.querySelector('[data-k="m:x"]');
      p.body.getBoundingClientRect = function(){ return {top: 10}; }; ln.getBoundingClientRect = function(){ return {top: 310}; };
      var t0 = p.body.scrollTop; o.line = [api.toLine(ln, 16), p.body.scrollTop - t0];
      api.toEnd(); o.end = p.body.scrollHeight - p.body.scrollTop - p.body.clientHeight;
      return o;""", _PANE)
    assert r["frags"] == 1 and r["frags2"] == 2 and r["body"] is True
    assert "from=s%3Aabcd1234" in r["from"] and "stamp=" not in r["from"]
    assert r["earlier"][0] is True and "before=abcd1234%3A500" in r["earlier"][1] and r["earlier"][2] is False
    assert r["earlier"][3] is False                     # 같은 자리를 거듭 누르지 않는다 — 받기를 안 걸었으니 거짓
    assert r["unfold"] == _HIDE + ':not([data-fold="0000000a"]){display:none}'
    assert (r["hold"], r["unhold"]) == (True, False)
    assert r["line"] == [True, 284] and r["end"] <= 0


def test_talk_api_pends_lists_sending_bubbles_with_their_mid_once_known():
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      var api = w.one.root.scApi, out = {};
      w.one.ta.value = '사진 간다'; w.emit(w.one.form, 'submit');
      out.up = api.pends();
      w.xhrs[0].respond(200, JSON.stringify({ok: true, mid: 'c0000000e', state: 'sent'})); await flush();
      out.sent = api.pends();
      return out;""")
    assert r["up"] == [{"mid": "", "text": "사진 간다", "files": []}]
    assert r["sent"] == [{"mid": "c0000000e", "text": "사진 간다", "files": []}]


def test_menu_api_op_posts_with_the_receiving_session():
    r = _run("""var w = bootTalk(SRC); w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      w.one.root.scApi.op('model', {how: 'swap', model: 'sonnet', effort: 'high'}); await flush();
      var ps = w.posts(), p = ps[ps.length - 1]; return {url: p.url, body: String(p.o.body)};""")
    assert r["url"] == "/issues/7/sessionchat/model"
    assert "sid=" in r["body"] and "how=swap" in r["body"] and "model=sonnet" in r["body"]


_MENU = _BAR + r"""
/* ⋮ 메뉴 대역 — 뿌리에 `.tk-menu`(뿌리 사실 `d`)·`.tk-noteslot`, 메뉴 안 줄마다 `[data-act=…]` 와 그 안 글 칸 */
function menuFake(o, d){
  var m = at(new El('DIV')); m.hidden = true; m.focused = 0;
  m.focus = function(){ m.focused++; };
  m.dataset = Object.assign({iid: '7', pinned: '0', coord: '0', pm: '', pe: '', dm: '', de: '', rounds: '1',
    models: JSON.stringify({levels: ['low', 'medium', 'high', 'xhigh', 'max'], pick: 'claude', instead: 'opus', labels: {claude: 'Claude'},
      rows: ['Opus', 'Sonnet', 'Fable'].map(function(n){ return [n.toLowerCase(), n, 'claude', ['low', 'medium', 'high', 'xhigh', 'max']]; })})}, d || {});
  var all = [];
  function row(act, kids, hidden){
    var b = at(new El('BUTTON'), 'tk-mi'); b.setAttribute('data-act', act); b.hidden = !!hidden;
    b.focus = function(){ o.focusedAct = act; };
    kids.forEach(function(k){ b.sel[k] = k === '.msr' ? at(new El('SPAN'), 'msr') : new El('SPAN'); });
    m.sel['[data-act=' + act + ']'] = b; all.push(b); return b;
  }
  o.pin = row('pin', ['.msr', '.l']); o.model = row('model', ['.tk-mcur', '.tk-mnext']); o.rel = row('relaunch', ['.l', '.tk-mround'], true);
  o.find = row('find', []); o.sheetRow = row('sheet', [], true); o.vs = row('viewset', ['.tk-mvs']); o.kill = row('kill', [], true);
  m.querySelectorAll = function(s){ return s === '.tk-mi' ? all.slice() : []; };
  o.hr3 = new El('HR'); o.hr3.hidden = true; m.sel['hr.tk-mg3'] = o.hr3;
  o.launchf = new El('FORM'); o.sent = [];
  o.launchf.submit = function(){ o.sent.push('submit'); };
  o.launchf.requestSubmit = function(){ o.sent.push('requestSubmit'); };
  m.sel['form.tk-launchf'] = o.launchf;
  o.menu = m; o.root.sel['.tk-menu'] = m;
  o.noteslot = new El('DIV'); o.root.sel['.tk-noteslot'] = o.noteslot;
  /* 폰 ⋮ 손잡이는 ＋ 서랍 「메뉴」 칸(이슈 #20071 결정 18) — 서랍은 폼 안, ＋ 는 그 서랍을 여닫는다 */
  o.more = at(new El('BUTTON'), 'tk-dt'); o.more.setAttribute('data-d', 'menu');
  o.more.focus = function(){ o.focusedAct = 'more'; }; o.more.contains = function(t){ return t === o.more; };
  o.drawer = at(new El('DIV'), 'tk-drawer'); o.drawer.hidden = true;
  o.drawer.contains = function(t){ return t === o.drawer || t === o.more; };
  o.drawer.sel['[data-d=menu]'] = o.more;
  o.plus = at(new El('BUTTON'), 'tk-plus'); o.plus.sel['.msr'] = new El('SPAN');
  o.plus.focus = function(){ o.focusedAct = 'plus'; }; o.plus.contains = function(t){ return t === o.plus; };
  o.form.sel['.tk-drawer'] = o.drawer; o.form.sel['.tk-plus'] = o.plus;
  o.root.sel['.tk-plus'] = o.plus; o.root.sel['[data-d=menu]'] = o.more;
}
/* 뿌리 사실이 붙은 흐름 조각 — 받는 세션 상태 `block`, 서버가 받는 띄우기 갈래 `rl`, 이슈에 산 세션 `il` */
function mfrag(stamp, block, rl, il){
  return '<div class="sc-frag" data-stamp="' + stamp + '" data-block="' + block + '" data-live="0" data-asked="1" data-wait="1"'
    + ' data-sent="1000000" data-from="" data-lock="" data-opts="1" data-relaunch="' + (rl || '') + '" data-ilive="' + (il ? 1 : 0)
    + '" data-sm="" data-se=""><div class="sc-log"></div></div>';
}
function bootMenu(d, opts){
  opts = opts || {};
  var w = bootTalk(SRC + TM, Object.assign({}, opts, {pre: function(o){ menuFake(o, d); if (opts.pre) opts.pre(o); }}));
  w.win.WDTalkMenu.bind(w.one.root);
  return w;
}
/* 알림 줄 단추 누름 — `data-tn` 이 그 단추 */
function tapNote(w, tn){
  var b = {getAttribute: function(a){ return a === 'data-tn' ? tn : null; }};
  return w.emit(w.one.noteslot, 'click', {target: {closest: function(){ return b; }}});
}
function txt(el){ return String(el.innerHTML || el.textContent || '').replace(/<[^>]*>/g, ''); }
"""


_TM = ui.MODELPICK_JS + "\n" + ui.TALKMENU_JS      # 페이지가 싣는 차례


def _menu_run(scenario):
    return _run(scenario, extra=f"var TM = {json.dumps(_TM)};\n" + _MENU)


def test_ended_session_the_server_accepts_shows_relaunch_and_no_kill():
    """5절 마지막 행(이월 7·8) — 끝난 세션은 대화 면 지금 줄이 `gone` 이다(세션 목록의 `Verdict("wait","relaunch")` 는 이 면에 안 온다).
    메뉴는 그것을 `off` 로 읽어 서버가 받는 갈래(`data-relaunch`)일 때만 「다시 띄우기 n회차」를 세우고 끄기는 숨긴다. 이슈에 산 세션이
    있으면(`data-ilive`) 회차가 없어도 「띄우기」는 안 선다(이월 4·6). 쉬는 세션은 끄기와 그 선이 선다."""
    r = _menu_run("""var w = bootMenu({rounds: '2'}), o = w.one, M = w.win.WDTalkMenu, out = {};
      w.reply(w.lastLoad(), 200, mfrag('s1', 'gone', 'next')); await flush();
      var st = o.root.scApi.state(); o.root.tkMenu.sync();
      out.gone = [M.cls(st), st.relaunch, o.rel.hidden, txt(o.rel.sel['.l']), o.rel.sel['.tk-mround'].textContent, o.kill.hidden, o.hr3.hidden,
                  o.sheetRow.hidden];
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s2', 'gone', '')); await flush(); o.root.tkMenu.sync();
      out.refused = o.rel.hidden;
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s3', 'none', 'launch', true)); await flush(); o.root.tkMenu.sync();
      out.liveElsewhere = o.rel.hidden;
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s4', 'none', 'launch')); await flush(); o.root.tkMenu.sync();
      out.fresh = [o.rel.hidden, txt(o.rel.sel['.l'])];
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s5', 'idle', '')); await flush(); o.root.tkMenu.sync();
      out.idle = [o.rel.hidden, o.kill.hidden, o.hr3.hidden];
      return out;""")
    assert r["gone"] == ["off", "next", False, "다시 띄우기", "3회차", True, True, False]
    assert r["refused"] is True
    assert r["liveElsewhere"] is True
    assert r["fresh"] == [False, "띄우기"]
    assert r["idle"] == [True, False, False]


def test_model_row_rests_with_the_state_word_while_waking():
    """깨우는 중·불러오는 중·상태 모름 — 모델 줄은 쉬고(`aria-disabled`) 오른쪽에 상태 낱말이다. 쉬는 세션은 다시 열리고 다음 회차
    예약을 둘째 줄에 보인다. 꺼진 세션은 다음에 뜰 모델(예약)이다."""
    r = _menu_run("""var w = bootMenu({pm: 'sonnet', pe: 'high'}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, mfrag('s1', 'waking', '')); await flush(); o.root.tkMenu.sync();
      out.rest = [o.model.getAttribute('aria-disabled'), o.model.sel['.tk-mcur'].textContent, o.model.sel['.tk-mnext'].textContent];
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s2', 'idle', '')); await flush(); o.root.tkMenu.sync();
      out.idle = [o.model.getAttribute('aria-disabled'), o.model.sel['.tk-mnext'].textContent];
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s3', 'gone', 'next')); await flush(); o.root.tkMenu.sync();
      out.off = o.model.sel['.tk-mcur'].textContent;
      return out;""")
    assert r["rest"] == ["true", "깨우는 중", ""]
    assert r["idle"] == [None, "다음 회차 Sonnet high"]
    assert r["off"] == "Sonnet high"


def test_other_pc_session_rests_the_menu_rows_and_names_the_reason_on_top():
    """다른 PC 의 세션(이슈 #20676) — 끄기와 모델 줄은 숨지 않고 쉬며 까닭이 메뉴 맨 위에 선다. 누르면 아무것도 안 간다. 이 PC 의 세션이면 앞과 같다."""
    r = _menu_run("""var top = null, w = bootMenu({}, {pre: function(o){ o.menu.insertBefore = function(n){ top = n; }; }}), o = w.one, out = {};
      function shot(){ return [o.kill.hidden, o.kill.getAttribute('aria-disabled'), o.model.getAttribute('aria-disabled'), top && !top.hidden ? top.textContent : null]; }
      w.reply(w.lastLoad(), 200, mfrag('s0', 'idle', '')); await flush(); o.root.tkMenu.sync();
      out.here = shot();
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s1', 'idle', '').replace('data-lock=""', 'data-at-pc="w1" data-lock="away" data-lock-why="볼 수만 있다"'));
      await flush(); o.root.tkMenu.sync();
      out.away = shot();
      press(w, {'data-act': 'kill'}); await flush(); out.posts = w.posts().length;
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s2', 'idle', '')); await flush(); o.root.tkMenu.sync();
      out.back = shot();
      return out;""")
    assert r["here"] == r["back"] == [False, None, None, None]
    assert r["away"] == [False, "true", "true", "볼 수만 있다"] and r["posts"] == 0


def test_model_row_names_the_reserved_round_as_it_will_run():
    """기본 구동기가 안 받는 모델을 예약했으면 ⋮ 줄도 시트처럼 실제로 뜨는 모델을 말한다(이슈 #20644)."""
    r = _menu_run("""var w = bootMenu({pm: 'p/big', pe: 'high', models: JSON.stringify({levels: ['low', 'high'], pick: 'claude', instead: 'opus',
        labels: {claude: 'Claude', api: 'API'}, rows: [['opus', 'Opus', 'claude', ['low', 'high']], ['p/big', 'p/big', 'api', ['low', 'high']]]})}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, mfrag('s1', 'idle', '')); await flush(); o.root.tkMenu.sync();
      out.idle = o.model.sel['.tk-mnext'].textContent;
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s2', 'gone', 'next')); await flush(); o.root.tkMenu.sync();
      out.off = o.model.sel['.tk-mcur'].textContent;
      return out;""")
    assert r == {"idle": "다음 회차 Opus high", "off": "Opus high"}


def test_pin_saves_then_offers_undo_that_keeps_the_rank():
    """결정 5·23, 판정 14 — 고정은 바로 저장하고 메뉴 줄이 「고정 해제」·채운 핀이 된다. 알림 줄 [되돌리기]는 600ms 막기를 지나고,
    한 건이고 이 이슈인 해제만 되돌리기가 서며 그때 풀린 차례(`rank`)를 싣는다. 사슬 여럿을 풀면 되돌리기가 없다."""
    r = _menu_run("""var w = bootMenu(), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, mfrag('s1', 'idle', '')); await flush();
      press(w, {'data-act': 'pin'}); await flush();
      var p = w.posts()[0]; out.on = [p.url, String(p.o.body)];
      w.reply(p, 200, JSON.stringify({ok: true, pinned: true, ids: [7], ranks: {}})); await flush();
      out.pinned = [o.menu.dataset.pinned, o.pin.getAttribute('aria-checked'), txt(o.pin.sel['.l']), o.pin.sel['.msr'].classList.contains('msr--fill'),
                    txt(o.noteslot), o.noteslot.innerHTML.indexOf('data-tn="undo"') >= 0, w.armed().indexOf(4000) >= 0];
      tapNote(w, 'undo'); await flush();
      out.guarded = w.posts().length;
      w.tick(700); tapNote(w, 'undo'); await flush();
      p = w.posts()[1]; out.off = String(p.o.body);
      w.reply(p, 200, JSON.stringify({ok: true, pinned: false, ids: [7], ranks: {'7': 3}})); await flush();
      out.unpinned = [o.pin.getAttribute('aria-checked'), txt(o.pin.sel['.l']), txt(o.noteslot)];
      w.tick(700); tapNote(w, 'undo'); await flush();
      p = w.posts()[2]; out.back = String(p.o.body);
      w.reply(p, 200, JSON.stringify({ok: true, pinned: true, ids: [7], ranks: {}})); await flush();
      w.tick(700); press(w, {'data-act': 'pin'}); await flush();
      w.reply(w.posts()[3], 200, JSON.stringify({ok: true, pinned: false, ids: [5, 7], ranks: {'5': 1, '7': 2}})); await flush();
      out.chain = [txt(o.noteslot), o.noteslot.innerHTML.indexOf('data-tn=') >= 0];
      return out;""")
    assert r["on"] == ["/issues/7/talk/pin", "token=tok&on=1"]
    assert r["pinned"] == ["1", "true", "고정 해제", True, "push_pin고정했다. 이슈 목록 맨 위에 둔다.되돌리기", True, True]
    assert r["guarded"] == 1
    assert r["off"] == "token=tok&on=0"
    assert r["unpinned"] == ["false", "이슈 고정", "push_pin고정을 풀었다.되돌리기"]
    assert r["back"] == "token=tok&on=1&rank=3"
    assert r["chain"] == ["push_pin사슬의 고정 2건을 풀었다.", False]


def test_pin_failures_say_what_happened():
    """안 닿음(0·5xx)은 붉은 줄과 [다시](같은 누름), 4xx 는 서버 글, 되돌리기 실패는 「되돌리지 못했다 — …」(판정 14)."""
    r = _menu_run("""var w = bootMenu(), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, mfrag('s1', 'idle', '')); await flush();
      press(w, {'data-act': 'pin'}); await flush();
      w.fail(w.posts()[0], 'Failed to fetch'); await flush();
      out.net = [txt(o.noteslot), o.noteslot.innerHTML.indexOf('data-tn="retry"') >= 0, o.menu.dataset.pinned, w.armed().indexOf(4000) >= 0];
      w.tick(700); tapNote(w, 'retry'); await flush();
      out.retry = String(w.posts()[1].o.body);
      w.reply(w.posts()[1], 404, JSON.stringify({error: '없는 이슈다'})); await flush();
      out.err = txt(o.noteslot);
      w.tick(700); press(w, {'data-act': 'pin'}); await flush();
      w.reply(w.posts()[2], 200, JSON.stringify({ok: true, pinned: true, ids: [7], ranks: {}})); await flush();
      w.tick(700); tapNote(w, 'undo'); await flush();
      w.reply(w.posts()[3], 500, JSON.stringify({error: '쓰다 실패'})); await flush();
      out.undo = txt(o.noteslot);
      return out;""")
    assert r["net"] == ["report_problem고정을 못 했다 — 관제소에 닿지 않았다. 고정 상태는 그대로다.다시", True, "0", False]
    assert r["retry"] == "token=tok&on=1"
    assert r["err"] == "report_problem없는 이슈다"
    assert r["undo"] == "report_problem되돌리지 못했다 — 쓰다 실패"


def test_relaunch_sends_the_pc_the_button_named():
    """「w1 에 다시 띄우기」는 그 이름을 폼에 싣고, 다른 PC 를 말하지 않은 단추는 칸을 만들지 않는다(이슈 #20676)."""
    r = _menu_run("""var w = bootMenu({rounds: '1'}), o = w.one, out = {}, named = function(){ return o.launchf.children.map(function(x){ return x.name + '=' + x.value; }); };
      w.reply(w.lastLoad(), 200, mfrag('s1', 'gone', 'next')); await flush(); o.root.tkMenu.sync();
      press(w, {'data-act': 'relaunch'}); out.here = [o.rel.sel['.l'].textContent, named()];
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s2', 'gone', 'next').replace('data-relaunch=', 'data-relaunch-pc="w1" data-relaunch=')); await flush(); o.root.tkMenu.sync();
      w.tick(700); press(w, {'data-act': 'relaunch'}); out.w1 = [o.rel.sel['.l'].textContent, named(), o.sent.length];
      return out;""")
    assert r == {"here": ["다시 띄우기", []], "w1": ["w1 에 다시 띄우기", ["pc=w1"], 2]}


def test_relaunch_submits_the_hidden_form_once_and_find_opens_the_page_search():
    """다시 띄우기는 숨은 폼을 `requestSubmit` 으로 보낸다(이월 2) — 600ms 안 둘째 누름은 막는다. 찾기는 검색 창 「화면 안」 탭이고, 창이
    없으면 줄이 숨는다. 조정 이슈는 바닥 모델 손잡이를 눌러도 시트를 안 연다(이월 3). 쉬는 모델 줄도 안 연다."""
    r = _menu_run("""var opened = [], w = bootMenu({rounds: '1'}, {win: {_sw: {open: function(t){ opened.push(t); }}}}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, mfrag('s1', 'gone', 'next')); await flush(); o.root.tkMenu.sync();
      press(w, {'data-act': 'relaunch'}); press(w, {'data-act': 'relaunch'});
      out.once = o.sent.slice();
      w.tick(700); press(w, {'data-act': 'relaunch'});
      out.twice = o.sent.length;
      press(w, {'data-act': 'find'});
      out.find = [opened, o.find.hidden];
      var hits = [];
      o.root.tkMenu.openModel = function(){ hits.push('m'); }; o.root.tkMenu.openView = function(){ hits.push('v'); };
      press(w, {'data-act': 'model'}); press(w, {'data-act': 'viewset'});
      var w2 = bootMenu({coord: '1'}), o2 = w2.one;
      o2.root.tkMenu.openModel = function(){ hits.push('coord'); };
      w2.reply(w2.lastLoad(), 200, mfrag('s1', 'idle', '')); await flush(); o2.root.tkMenu.sync();
      press(w2, {'data-act': 'model'});
      var w3 = bootMenu(), o3 = w3.one;
      o3.root.tkMenu.openModel = function(){ hits.push('rest'); };
      w3.reply(w3.lastLoad(), 200, mfrag('s1', 'waking', '')); await flush();
      press(w3, {'data-act': 'model'});
      out.hooks = hits; out.noFind = o2.find.hidden;
      return out;""")
    assert r["once"] == ["requestSubmit"]
    assert r["twice"] == 2
    assert r["find"] == [["page"], False]
    assert r["hooks"] == ["m", "v"]
    assert r["noFind"] is True


def test_more_button_focus_follows_how_the_menu_was_opened():
    """10절 — 손가락·마우스로 열면(`detail > 0`) 초점은 메뉴 그릇, 자판으로 열면(`detail === 0`) 보이는 첫 줄. 쉬는 줄(`aria-disabled`)을
    누르면 메뉴가 닫히지 않는다."""
    r = _menu_run("""var w = bootMenu(), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, mfrag('s1', 'waking', '')); await flush();
      w.emit(o.more, 'click', {detail: 1});
      out.tap = [o.menu.hidden, o.menu.focused, o.more.getAttribute('aria-expanded')];
      var dis = {getAttribute: function(a){ return a === 'aria-disabled' ? 'true' : null; }};
      w.emit(o.menu, 'click', {target: {closest: function(){ return dis; }}});
      out.disabledKeepsOpen = o.menu.hidden;
      w.emit(o.more, 'click', {detail: 1});
      out.closed = [o.menu.hidden, o.more.getAttribute('aria-expanded')];
      o.focusedAct = '';
      w.emit(o.more, 'click', {detail: 0});
      out.key = [o.menu.hidden, o.focusedAct];
      return out;""")
    assert r["tap"] == [False, 1, "true"]
    assert r["disabledKeepsOpen"] is False
    assert r["closed"] == [True, "false"]
    assert r["key"] == [False, "pin"]


def test_drawer_menu_tile_closes_the_drawer_opens_the_menu_and_esc_returns_to_plus():
    """#20071 결정 18·16절 4 — 서랍 「메뉴」 칸을 누르면 서랍을 닫고 메뉴를 연다(칸에 `aria-expanded`, 첫 초점 규칙 그대로 — 손가락이면
    메뉴 그릇, 자판이면 첫 줄). Esc 로 닫으면 초점은 ＋(칸은 닫힌 서랍 안이다). 순서 바꾸기 모드(뿌리 `tk-dedit`) 동안은 열지 않는다."""
    r = _menu_run("""var w = bootMenu(), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, mfrag('s1', 'idle', '')); await flush();
      w.emit(o.plus, 'click');
      out.drawer = [o.drawer.hidden, o.plus.getAttribute('aria-expanded')];
      w.emit(o.more, 'click', {detail: 1});
      out.tap = [o.drawer.hidden, o.plus.getAttribute('aria-expanded'), o.menu.hidden, o.menu.focused, o.more.getAttribute('aria-expanded')];
      var stop = false; o.focusedAct = '';
      w.emit(w.doc, 'keydown', {key: 'Escape', stopPropagation: function(){ stop = true; }});
      out.esc = [o.menu.hidden, o.more.getAttribute('aria-expanded'), o.focusedAct, stop];
      w.emit(o.plus, 'click'); o.focusedAct = '';
      w.emit(o.more, 'click', {detail: 0});
      out.key = [o.drawer.hidden, o.menu.hidden, o.focusedAct];
      w.emit(w.doc, 'keydown', {key: 'Escape', stopPropagation: function(){}});
      o.cls['tk-dedit'] = 1;
      w.emit(o.plus, 'click');
      w.emit(o.more, 'click', {detail: 1});
      /* 대역 DOM 의 emit 은 거품이 없어 서랍 click 위임(고른 뒤 닫기)을 따로 부른다. 순서 바꾸기 모드 동안은 칸 누름·바깥 누름·Esc 가
         서랍을 닫지 않는다(모드는 web/talkdrawer.js 가 맡는다 — 끌기·고르기·나가기는 tests/test_talkdrawer_js.py) */
      w.emit(o.drawer, 'click', {target: {closest: function(){ return o.more; }}});
      w.emit(w.doc, 'pointerdown', {target: o.root});
      var held = false;
      w.emit(w.doc, 'keydown', {key: 'Escape', stopPropagation: function(){ held = true; }});
      out.edit = [o.menu.hidden, o.more.getAttribute('aria-expanded'), o.drawer.hidden, held];
      return out;""")
    assert r["drawer"] == [False, "true"]
    assert r["tap"] == [True, "false", False, 1, "true"]
    assert r["esc"] == [True, "false", "plus", True]
    assert r["key"] == [True, False, "pin"]
    assert r["edit"] == [True, "false", False, False]


# ── 모델 시트·보기 설정 시트(이슈 #20061 작업 8) — 셸 시트(`esqSheet`, 폰)와 뜬 칸(`.tk-msheet`, 데스크톱) ─────────────────────

_SHEET = _MENU + r"""
/* 셸 시트 대역 — 연 글·바꿔 낀 글·닫기를 적고, 닫히면 `onClose` 를 부른다 */
function shellFake(){
  var S = {log: [], on: false, html: '', cb: null};
  S.open = function(h, o){ S.log.push('open:' + o.label); S.on = true; S.html = h; S.cb = o.onClose; return true; };
  S.swap = function(h){ S.log.push('swap'); S.html = h; return true; };
  S.close = function(){ S.log.push('close'); S.on = false; var c = S.cb; S.cb = null; if (c) c(); };
  S.isOpen = function(){ return S.on; };
  return S;
}
var PH = function(){ return {matches: true, addEventListener: function(){}}; };
/* 폰 폭이면 sessionchat.js 가 조각 뿌리의 `data-ph-n` 을 `getAttribute` 로 읽는다 — 대역 조각(dataset 만 쥔다)에 그 손을 준다 */
if (!El.prototype.getAttribute) El.prototype.getAttribute = function(k){
  var m = /^data-(.+)$/.exec(k); return m && m[1] in this.dataset ? this.dataset[m[1]] : null; };
/* 뿌리 사실 + 세션 모델(`sm`·`se`)·저장 옵션(`opts`)이 붙은 흐름 조각 */
function sfrag(stamp, block, x){
  x = x || {};
  return '<div class="sc-frag" data-stamp="' + stamp + '" data-block="' + block + '" data-live="1" data-asked="1" data-wait="1"'
    + ' data-sent="1000000" data-from="" data-lock="" data-opts="' + (x.opts === undefined ? '1' : x.opts) + '" data-relaunch="'
    + (x.rl || '') + '" data-ilive="0" data-sm="' + (x.sm === undefined ? 'opus' : x.sm) + '" data-se="' + (x.se === undefined ? 'high' : x.se)
    + '"><div class="sc-log"></div></div>';
}
/* 뜬 칸·데스크톱 ⋮·바닥 모델 손잡이 대역을 더한 메뉴 */
function bootSheet(d, opts){
  opts = opts || {};
  return bootMenu(d, Object.assign({}, opts, {pre: function(o){
    o.box = at(new El('DIV')); o.box.hidden = true; o.root.sel['.tk-msheet'] = o.box;
    o.dmore = at(new El('BUTTON'), 'tk-dmore'); o.dmore.focus = function(){ o.focusedAct = 'dmore'; };
    o.dmore.getBoundingClientRect = function(){ return {top: 8, bottom: 48, left: 1200, right: 1240}; };
    o.root.sel['.tk-dmore'] = o.dmore;
    o.menu.sel['.tk-mvs'] = o.vs.sel['.tk-mvs'];       /* 메뉴 안 「보기 설정」 값 칸(진짜 DOM 은 자손을 찾는다) */
    o.slm = at(new El('BUTTON'), 'sl-m'); o.slm.setAttribute('data-act', 'model'); o.slm.focus = function(){ o.focusedAct = 'slm'; };
    o.slm.getBoundingClientRect = function(){ return {top: 760, bottom: 784, left: 100, right: 220}; };
    if (opts.win && opts.win.winLink) { o.win = at(new El('A'), 'tk-win'); o.win.setAttribute('href', opts.win.winLink); o.root.sel['.tk-win'] = o.win; }
    if (opts.pre) opts.pre(o);
  }}));
}
/* 시트 안 누름(문서 듣개) — `closest('[data-tm]')` 가 그 칸 */
function tapTm(w, attrs){
  var b = {getAttribute: function(a){ return a in attrs ? attrs[a] : null; }, disabled: !!attrs.disabled};
  return w.emit(w.doc, 'click', {target: {closest: function(s){ return s === '[data-tm]' ? b : null; }}});
}
/* 시트 밖 누름 — 아무 칸도 아니다 */
function tapOut(w){ return w.emit(w.doc, 'click', {target: {closest: function(){ return null; }}}); }
function pressEl(w, el){ return w.emit(w.one.root, 'click', {target: {closest: function(){ return el; }}}); }
function body(p){ return decodeURIComponent(String(p.o.body)); }
"""


def _sheet_run(scenario):
    return _run(scenario, extra=f"var TM = {json.dumps(_TM)};\n" + _SHEET)


def test_model_sheet_stays_shut_without_the_server_table():
    """모델 표(`data-models`)가 없는 옛 조각에서는 모델 줄을 눌러도 시트를 안 연다(이슈 #20644)."""
    r = _sheet_run("""var S = shellFake(), w = bootSheet({models: ''}, {win: {matchMedia: PH, esqSheet: S}});
      w.reply(w.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      press(w, {'data-act': 'model'});
      return S.log;""")
    assert r == []


def test_phone_model_sheet_cuts_now_in_the_shell_sheet_and_hands_focus_back():
    """폰은 셸 시트에 연다(제목 「모델 바꾸기」). 첫 값은 지금 모델(`sm`·`se`), 라디오를 고르면 같은 시트를 바꿔 끼운다. 「끊고 지금」은
    받는 세션 조작 `model` 에 `how=cut`·`was` 를 싣고, 200 이면 시트를 닫고 ⋮ 로 초점을 돌리고 알림 줄(되돌리기 없음)·메뉴의 예약 값·
    다시 받기."""
    r = _sheet_run("""var S = shellFake(), w = bootSheet({}, {win: {matchMedia: PH, esqSheet: S}}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', 'busy')); await flush();
      press(w, {'data-act': 'model'});
      out.open = [S.log.slice(), S.html.indexOf('data-tm="m" data-v="opus" aria-checked="true"') >= 0,
                  S.html.indexOf('data-tm="now" disabled') >= 0, S.html.indexOf('하던 일이 결과 없이 끊긴다') >= 0];
      tapTm(w, {'data-tm': 'm', 'data-v': 'sonnet'});
      out.pick = [S.log.slice(-1)[0], S.html.indexOf('data-tm="m" data-v="sonnet" aria-checked="true"') >= 0,
                  S.html.indexOf('끊고 지금 Sonnet high로') >= 0];
      var loads = w.loads().length;
      tapTm(w, {'data-tm': 'now'}); tapTm(w, {'data-tm': 'now'}); await flush();
      var ps = w.posts(); out.post = [ps.length, ps[0].url, body(ps[0])];
      w.reply(ps[0], 200, JSON.stringify({ok: true, how: 'cut', label: 'Sonnet high', prev: {model: '', effort: ''}, mid: 'm1'})); await flush();
      out.after = [S.on, o.focusedAct, txt(o.noteslot), o.noteslot.innerHTML.indexOf('data-tn=') >= 0, o.menu.dataset.pm, o.menu.dataset.pe,
                   w.loads().length > loads];
      return out;""")
    assert r["open"] == [["open:모델 바꾸기"], True, True, True]
    assert r["pick"] == ["swap", True, True]
    assert r["post"][0] == 1 and r["post"][1] == "/issues/7/sessionchat/model"
    assert "how=cut&model=sonnet&effort=high&was=Opus high" in r["post"][2]
    # 폰은 ⋮ 손잡이(서랍 「메뉴」 칸)가 닫힌 서랍 안이라 초점은 ＋ 로 돌아간다(#20071 12절 13)
    assert r["after"] == [False, "plus", "checkSonnet high로 바꿨다. 하던 일을 잇는 중이다.", False, "sonnet", "high", True]


def test_idle_swap_offers_undo_that_restores_session_options_and_says_when_the_session_already_woke():
    """쉬는 중 「… 바꾸기」는 받는 세션 조작 `how=swap`. 되돌리기는 이슈 전 값(빈 값 포함)과 세션 저장 옵션 전 값(`fm`·`fe`)을 싣는다.
    서버가 세션이 이미 떴다고(`session: live`) 하면 그 말을 덧붙인다."""
    r = _sheet_run("""var S = shellFake(), w = bootSheet({}, {win: {matchMedia: PH, esqSheet: S}}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      press(w, {'data-act': 'model'});
      tapTm(w, {'data-tm': 'm', 'data-v': 'sonnet'});
      out.btn = S.html.indexOf('data-tm="set">Sonnet high로 바꾸기<') >= 0;
      tapTm(w, {'data-tm': 'set'}); await flush();
      var p = w.posts()[0]; out.set = [p.url, body(p)];
      w.reply(p, 200, JSON.stringify({ok: true, how: 'swap', label: 'Sonnet high', prev: {model: '', effort: ''},
                                      flags_prev: {model: 'opus', effort: ''}})); await flush();
      out.note = [S.on, txt(o.noteslot), o.noteslot.innerHTML.indexOf('data-tn="undo"') >= 0];
      w.tick(700); tapNote(w, 'undo'); await flush();
      p = w.posts()[1]; out.undo = [p.url, body(p)];
      w.reply(p, 200, JSON.stringify({ok: true, session: 'live'})); await flush();
      out.back = [txt(o.noteslot), o.menu.dataset.pm, o.menu.dataset.pe];
      return out;""")
    assert r["btn"] is True
    assert r["set"][0] == "/issues/7/sessionchat/model" and "how=swap&model=sonnet&effort=high" in r["set"][1]
    assert r["note"] == [False, "checkSonnet high로 바꿨다. 다음 글부터 이 모델이 답한다.되돌리기", True]
    assert r["undo"][0] == "/issues/7/talk/model-undo"
    assert r["undo"][1].startswith("token=tok&model=&effort=&sid=") and r["undo"][1].endswith("&fm=opus&fe=")
    assert r["back"] == ["check되돌렸다. 모델은 정하지 않음. 세션은 이미 새 모델로 떴다 — 지금 세션 모델은 그대로다.", "", ""]


def test_pressing_swap_while_the_session_started_keeps_the_sheet_and_the_pick():
    """빈칸 1 — 「바꾸기」를 눌렀는데 서버가 작업 중을 보면(409 late busy) 시트를 닫지 않고 고른 값 그대로 작업 중 꼴로 다시 그리고
    「그새」 줄을 세운다. 나를 기다림(late waiting)은 다음 회차만, 터미널 세션(409 terminal)은 터미널 글과 다음 회차만이다(판정 5)."""
    r = _sheet_run("""var S = shellFake(), w = bootSheet({}, {win: {matchMedia: PH, esqSheet: S}}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      press(w, {'data-act': 'model'}); tapTm(w, {'data-tm': 'm', 'data-v': 'sonnet'});
      tapTm(w, {'data-tm': 'set'}); await flush();
      w.reply(w.posts()[0], 409, JSON.stringify({late: 'busy'})); await flush();
      out.moved = [S.on, S.html.indexOf('<div class="tm-moved" role="alert">') >= 0, S.html.indexOf('data-tm="now"') >= 0,
                   S.html.indexOf('data-tm="m" data-v="sonnet" aria-checked="true"') >= 0, txt(o.noteslot)];
      w.tick(700); tapTm(w, {'data-tm': 'now'}); await flush();
      w.reply(w.posts()[1], 409, JSON.stringify({late: 'waiting'})); await flush();
      out.wait = [S.on, S.html.indexOf('data-tm="now"') >= 0, S.html.indexOf('나를 기다리는 동안') >= 0,
                  S.html.indexOf('tm-moved') >= 0];       /* 「그새 일을 시작했다」 줄은 기다림 꼴로 바뀌면 걷힌다 */
      w.tick(700); tapTm(w, {'data-tm': 'reserve'}); await flush();
      w.reply(w.posts()[2], 409, JSON.stringify({error: '이 세션은 터미널에서 연 것이라 여기서 모델을 바꾸지 못한다', terminal: true})); await flush();
      out.term = [S.on, S.html.indexOf('이 세션은 터미널에서 연 것이라') >= 0];
      return out;""")
    assert r["moved"] == [True, True, True, True, ""]
    assert r["wait"] == [True, False, True, False]
    assert r["term"] == [True, True]


def test_model_change_failures_say_what_happened():
    """판정 5 — 안 닿음(0)만 「못 바꿨다」와 [다시](같은 시트를 고른 값 그대로 연다). HTTP 오류는 서버 글이고, 끈 뒤 옵션을 못 고친
    502 는 그 서버 글(「세션은 꺼졌고 …」)이다. 끊고 바꿨는데 이어 띄우지 못했으면(`changed`, `mid` 없음) 「…로 바꿨다. 이어 띄우지
    못했다 — 서버 글」, `mid` 가 있으면 알림 줄 없이 다시 받기만(사다리가 말한다)."""
    r = _sheet_run("""var S = shellFake(), w = bootSheet({}, {win: {matchMedia: PH, esqSheet: S}}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', 'busy')); await flush();
      press(w, {'data-act': 'model'}); tapTm(w, {'data-tm': 'm', 'data-v': 'sonnet'});
      tapTm(w, {'data-tm': 'now'}); await flush();
      w.fail(w.posts()[0], 'Failed to fetch'); await flush();
      out.net = [S.on, txt(o.noteslot), o.noteslot.innerHTML.indexOf('data-tn="retry"') >= 0];
      w.tick(700); tapNote(w, 'retry');
      out.retry = [S.on, S.html.indexOf('data-tm="m" data-v="sonnet" aria-checked="true"') >= 0];
      w.tick(700); tapTm(w, {'data-tm': 'now'}); await flush();
      w.reply(w.posts()[1], 502, JSON.stringify({error: '세션은 꺼졌고 모델은 못 바꿨다 — 다음에 보내는 글이 전 모델로 깨운다.', killed: true}));
      await flush();
      out.killed = [S.on, txt(o.noteslot)];
      press(w, {'data-act': 'model'}); tapTm(w, {'data-tm': 'm', 'data-v': 'sonnet'});
      w.tick(700); tapTm(w, {'data-tm': 'now'}); await flush();
      w.reply(w.posts()[2], 409, JSON.stringify({error: '다른 세션이 산다', how: 'cut', label: 'Sonnet high', changed: true})); await flush();
      out.changed = [txt(o.noteslot), o.menu.dataset.pm];
      press(w, {'data-act': 'model'}); tapTm(w, {'data-tm': 'm', 'data-v': 'fable'});
      w.tick(700); tapTm(w, {'data-tm': 'now'}); await flush();
      var loads = w.loads().length;
      w.reply(w.posts()[3], 502, JSON.stringify({ok: false, mid: 'm9', note: '이어 깨우기 실패', changed: true})); await flush();
      out.mid = [txt(o.noteslot), w.loads().length > loads, o.menu.dataset.pm];
      return out;""")
    assert r["net"] == [False, "report_problem모델을 못 바꿨다 — 관제소에 닿지 않았다. 모델과 세션은 그대로다.다시", True]
    assert r["retry"] == [True, True]
    assert r["killed"] == [False, "report_problem세션은 꺼졌고 모델은 못 바꿨다 — 다음에 보내는 글이 전 모델로 깨운다."]
    assert r["changed"] == ["report_problemSonnet high로 바꿨다. 이어 띄우지 못했다 — 다른 세션이 산다", "sonnet"]
    assert r["mid"] == ["", True, "fable"]


def test_reserve_writes_the_issue_value_and_picking_the_current_model_writes_it_too():
    """「다음 회차부터 …」는 이슈 값만(`talk/model`) — 되돌리기는 전 값을 되살리고 「다음 회차는 …」. 예약이 있을 때 지금 모델을 다시
    고르면 단추가 「다음 회차도 …」가 되고 지금 모델 값을 그대로 쓴다(빈칸 11) — 예약을 지우면 다음 회차가 지금 모델이 아니라
    마지막 발사분 모델로 뜰 수 있어서다(머지 전 리뷰 Important 2)."""
    r = _sheet_run("""var S = shellFake(), w = bootSheet({pm: 'sonnet', pe: 'high'}, {win: {matchMedia: PH, esqSheet: S}}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', 'busy')); await flush();
      press(w, {'data-act': 'model'});
      out.label = S.html.indexOf('data-tm="reserve">다음 회차도 Opus high로<') >= 0;
      tapTm(w, {'data-tm': 'reserve'}); await flush();
      var p = w.posts()[0]; out.clear = [p.url, body(p)];
      w.reply(p, 200, JSON.stringify({ok: true, label: 'Opus high', prev: {model: 'sonnet', effort: 'high'}})); await flush();
      out.cleared = [txt(o.noteslot), o.menu.dataset.pm];
      press(w, {'data-act': 'model'}); tapTm(w, {'data-tm': 'm', 'data-v': 'fable'}); tapTm(w, {'data-tm': 'e', 'data-v': 'low'});
      w.tick(700); tapTm(w, {'data-tm': 'reserve'}); await flush();
      p = w.posts()[1]; out.set = body(p);
      w.reply(p, 200, JSON.stringify({ok: true, label: 'Fable low', prev: {model: '', effort: ''}})); await flush();
      out.note = txt(o.noteslot);
      w.tick(700); tapNote(w, 'undo'); await flush();
      p = w.posts()[2]; out.undo = body(p);
      w.reply(p, 200, JSON.stringify({ok: true, session: 'none'})); await flush();
      out.back = [txt(o.noteslot), o.menu.dataset.pm];
      return out;""")
    assert r["label"] is True
    assert r["clear"] == ["/issues/7/talk/model", "token=tok&model=opus&effort=high"]
    assert r["cleared"] == ["check다음 회차도 Opus high.되돌리기", "opus"]
    assert r["set"] == "token=tok&model=fable&effort=low"
    assert r["note"] == "check다음 회차부터 Fable low.되돌리기"
    assert r["undo"] == "token=tok&model=&effort="
    assert r["back"] == ["check되돌렸다. 다음 회차는 정하지 않음.", ""]


def test_desktop_bottom_handle_opens_a_box_above_it_that_redraws_on_state_and_closes_back_to_the_handle():
    """결정 20 — 데스크톱 바닥 「Opus high」 손잡이를 누르면 그 바로 위에 뜬 칸(`.tk-msheet`). 상태가 바뀌면(`tk:state`) 고른 값 그대로
    다시 그린다(빈칸 1). Esc 로 닫으면 손잡이로 초점을 돌리고, 바깥 누름은 닫기만 한다. 메뉴 줄로 열면 데스크톱 ⋮ 아래다(이월 9).
    조정 이슈는 열지 않는다(이월 3)."""
    r = _sheet_run("""var w = bootSheet(), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      pressEl(w, o.slm);
      out.open = [o.box.hidden, o.box.getAttribute('data-at'), o.box.style.bottom, o.box.style.left, o.slm.getAttribute('aria-expanded'),
                  o.box.innerHTML.indexOf('data-tm="set"') >= 0, o.box.classList.contains('in')];
      tapTm(w, {'data-tm': 'm', 'data-v': 'sonnet'});
      w.fire(); w.reply(w.lastLoad(), 200, sfrag('s2', 'busy')); await flush();
      w.emit(o.root, 'tk:state');
      out.redrawn = [o.box.innerHTML.indexOf('data-tm="now"') >= 0, o.box.innerHTML.indexOf('data-tm="m" data-v="sonnet" aria-checked="true"') >= 0];
      var escStop = false;
      w.emit(w.doc, 'keydown', {key: 'Escape', stopPropagation: function(){ escStop = true; }});
      out.esc = [o.box.hidden, o.focusedAct, o.slm.getAttribute('aria-expanded'), escStop];
      press(w, {'data-act': 'model'});
      out.menuRow = [o.box.hidden, o.box.getAttribute('data-at'), o.box.style.top, o.box.style.right];
      o.focusedAct = ''; tapOut(w);
      out.out = [o.box.hidden, o.focusedAct];
      var w2 = bootSheet({coord: '1'}), o2 = w2.one;
      w2.reply(w2.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      pressEl(w2, o2.slm); o2.root.tkMenu.openModel(o2.slm);
      out.coord = o2.box.hidden;
      return out;""")
    assert r["open"] == [False, "up", "48px", "100px", "true", True, True]
    assert r["redrawn"] == [True, True]
    assert r["esc"] == [True, "slm", "false", True]   # 셸 단축키 Esc 가 같이 돌지 않는다
    assert r["menuRow"] == [False, "down", "56px", "40px"]
    assert r["out"] == [True, ""]          # 바깥 누름은 누른 자리가 초점을 가진다
    assert r["coord"] is True


def test_view_sheet_sets_view_zoom_theme_and_opens_the_new_window_like_the_header_button():
    """결정 7 — 도구 줄 보기(`talkView.set`)·글자 크기(`talkZoom.step`/`set(14)`)·테마(`talkTheme.set`). 바뀌면 시트를 다시 그리고
    메뉴 「보기 설정」 값을 고친다. 새 창은 머리 줄 단추와 같은 따로 창(공용 부품 `wdPopout.open` 좁게, 이슈 #20297)이고 시트를 닫는다(판정 16).
    테마는 보기 설정 판과 같은 견본 라디오 줄(`wdView.themeRows` — 여기서는 대역)이고 누르거나 화살표로 고른다(이슈 #20317 판단 13)."""
    r = _sheet_run("""var calls = [], fz = 16, th = 'default', used = [];
      var win = {winLink: '/issues/7/talk?chrome=0',
                 talkZoom: {get: function(){ return fz; }, set: function(v){ calls.push('set:' + v); fz = v; },
                            step: function(d){ calls.push('step:' + d); fz += 2 * d; }},
                 talkTheme: {THEMES: {'default': '기본', 'term-dark': '터미널 어두움'}, get: function(){ return th; },
                             set: function(v){ calls.push('th:' + v); th = v; }},
                 wdView: {THEMES: [['default', '기본', ''], ['term-dark', '터미널 어두움', ''], ['term-hc', '고대비 어두움', '']],
                          usedTheme: function(v){ used.push(v); },
                          themeRows: function(cur, attr){ return this.THEMES.map(function(t){
                            return '<button role="radio" aria-checked="' + (t[0] === cur) + '" ' + attr(t[0]) + '>' + t[1] + '</button>'; }).join(''); }},
                 open: function(u, n, f){ calls.push([u, n, f]); return {focus: function(){}}; },
                 wdPopout: {open: function(u, n, s){ calls.push([u, n, s]); return {win: {focus: function(){}}, how: 'opened'}; }}};
      var w = bootSheet({}, {win: win}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      press(w, {'data-act': 'viewset'});
      out.open = [o.box.hidden, o.box.innerHTML.indexOf('>114%<') >= 0, o.box.innerHTML.indexOf('aria-checked="true" data-tm="th" data-v="default"') >= 0,
                  o.box.innerHTML.indexOf('target="wd-talk-7"') >= 0];
      tapTm(w, {'data-tm': 'v', 'data-v': 'l'});
      out.view = [w.win.talkView.get(), o.box.innerHTML.indexOf('data-tm="v" data-v="l" aria-checked="true"') >= 0, o.vs.sel['.tk-mvs'].textContent];
      tapTm(w, {'data-tm': 'z', 'data-v': '1'}); tapTm(w, {'data-tm': 'z', 'data-v': '0'});
      out.zoom = o.box.innerHTML.indexOf('>100%<') >= 0;
      tapTm(w, {'data-tm': 'th', 'data-v': 'term-dark'});
      out.theme = o.box.innerHTML.indexOf('aria-checked="true" data-tm="th" data-v="term-dark"') >= 0;
      w.emit(w.doc, 'keydown', {key: 'ArrowDown', target: {getAttribute: function(a){ return {'data-tm': 'th', 'data-v': 'term-dark'}[a] || null; }}});
      out.arrow = o.box.innerHTML.indexOf('aria-checked="true" data-tm="th" data-v="term-hc"') >= 0;
      /* Home·End — 보기 설정 판(`web/view.js`)의 라디오 묶음과 같다: 첫 줄·끝 줄 */
      w.emit(w.doc, 'keydown', {key: 'Home', target: {getAttribute: function(a){ return {'data-tm': 'th', 'data-v': 'term-hc'}[a] || null; }}});
      out.home = o.box.innerHTML.indexOf('aria-checked="true" data-tm="th" data-v="default"') >= 0;
      w.emit(w.doc, 'keydown', {key: 'End', target: {getAttribute: function(a){ return {'data-tm': 'th', 'data-v': 'default'}[a] || null; }}});
      out.end = o.box.innerHTML.indexOf('aria-checked="true" data-tm="th" data-v="term-hc"') >= 0;
      w.emit(w.doc, 'keydown', {key: 'End', target: {getAttribute: function(a){ return {'data-tm': 'v', 'data-v': 'b'}[a] || null; }}});
      out.endv = w.win.talkView.get();
      var ev = tapTm(w, {'data-tm': 'win', href: '/issues/7/talk?chrome=0', target: 'wd-talk-7'});
      out.win = [ev.defaultPrevented, o.box.hidden];
      out.calls = calls; out.used = used;
      return out;""")
    assert r["open"] == [False, True, True, True]
    assert r["view"] == ["l", True, "줄마다 · 114%"]
    assert r["zoom"] is True and r["theme"] is True and r["arrow"] is True
    assert r["home"] is True and r["end"] is True and r["endv"] == "l", "Home·End 는 테마 라디오에만"
    assert r["win"] == [True, True]
    assert r["used"] == ["term-dark", "term-hc", "default", "term-hc"], "테마를 사람이 고를 때마다(누름·화살표·Home·End) 고른 날을 적는다(이슈 #20279 판단 75)"
    assert r["calls"] == ["step:1", "set:14", "th:term-dark", "th:term-hc", "th:default", "th:term-hc",
                          ["/issues/7/talk?chrome=0", "wd-talk-7", "narrow"]]


# ── 조수 대화(이슈 #20111 판 3 작업 8) — 보내는 때 메뉴·폰 보내기 자리·서랍 줄·말풍선 조작·닫힌 임시 조수·준 뒤 넘어가기·열람 ─────────

_SEC = _BAR + _LP + r"""
El.prototype.getAttribute = El.prototype.getAttribute || function(){ return null; };   /* 조각 뿌리의 `data-ph-n` 을 읽는다 */
var DOCREF = null;
function sstore(init){
  var d = Object.assign({}, init || {});
  return {d: d, getItem: function(k){ return k in d ? d[k] : null; }, setItem: function(k, v){ d[k] = String(v); },
          removeItem: function(k){ delete d[k]; }};
}
/* `web/secretary.js` 대역 — 판(`state`)·받을 때 부를 것(`on`)·누름 기록 */
function secFake(b){
  var S = {b: b, fns: [], calls: [], asks: 0};
  S.state = function(){ return S.b; }; S.on = function(f){ S.fns.push(f); };
  S.press = function(how){ S.calls.push(['press', how]); }; S.pick = function(how){ S.calls.push(['pick', how]); };
  S.ask = function(){ S.asks++; };
  S.set = function(nb){ S.b = nb; S.fns.forEach(function(f){ f(nb); }); };
  return S;
}
function board(o){
  return Object.assign({at: 1, name: '조수', sec: {id: 7, word: '쉬는 중', since: null, tail: '', url: '/secretary/7'},
                        temps: [], see: 0, full: false, busy: false}, o || {});
}
function fbtn(o, store, sel, name){
  var b = at(new El('BUTTON')); b.name = name; b.focus = function(){ DOCREF.activeElement = b; };
  store.sel[sel] = b; o.rows[name] = b; return b;
}
/* 조수 꼴 보내는 때 메뉴(`talkview._sec_when_html`) 대역 */
function secMenu(o){
  var lp = at(new El('DIV')); lp.hidden = true; o.lp = lp; o.form.sel['.tk-lp'] = lp; o.rows = {};
  var x = at(new El('DIV')); x.hidden = true; lp.sel['.tk-lpx'] = x; o.lpx = x;
  var why = at(new El('P')); why.hidden = true; lp.sel['.tk-lpwhy'] = why; o.why = why;
  fbtn(o, lp, '[data-when=stop]', 'stop'); fbtn(o, lp, '[data-when=now]', 'now'); fbtn(o, lp, '[data-lp=other]', 'other');
  fbtn(o, lp, '[data-when=temp]', 'temp'); fbtn(o, lp, '[data-when=after]', 'after');
  o.rows.other.setAttribute('data-lp', 'other');
}
function sfrag(stamp, block, attrs){
  return '<div class="sc-frag" data-stamp="' + stamp + '" data-block="' + block + '" data-live="1" data-asked="1" data-wait="1"'
    + ' data-sent="1000000" data-from="" ' + (attrs || 'data-lock=""') + '><div class="sc-log"></div></div>';
}
function secBoot(role, opts){
  opts = opts || {};
  var S = secFake(opts.board === undefined ? board() : opts.board), store = opts.shared || sstore(opts.store), L = {href: '', replaced: []};   /* shared: 두 창이 나눠 쓰는 저장소 */
  L.replace = function(u){ L.replaced.push(u); };
  var win = Object.assign({}, opts.phone ? PHONE : {}, {sessionStorage: store, location: L, esqFeel: feelStub()});   /* 보내기 길게 누르기는 esqFeel.press(이슈 #20186) */
  if (!opts.noSec && !opts.late) win.wdSec = S;
  win.ls = {}; win.addEventListener = function(t, f){ (win.ls[t] = win.ls[t] || []).push(f); };
  var w = bootTalk(SRC, {win: win, pre: function(o){
    if (role) { o.root.dataset.role = role; o.root.dataset.sec = opts.secN || '7'; o.root.dataset.tname = '임시 조수'; }
    bar(o, {lp: role !== 'sec'});
    if (role === 'sec') secMenu(o);
    if (opts.pre) opts.pre(o);
  }});
  DOCREF = w.doc; w.S = S; w.store = store; w.L = L;
  return w;
}
function choose(w, when){
  return w.emit(w.one.lp, 'click', {target: {closest: function(s){
    return s === '[data-when]' ? {getAttribute: function(a){ return a === 'data-when' ? when : null; }} : null; }}});
}
function parts(x){ var o = {}; (x ? x.body.parts : []).forEach(function(p){ o[p[0]] = p[1]; }); return o; }
"""


def _sec_run(scenario):
    return _run(scenario, extra=_SEC)


def test_menu_opens_on_tap_when_turn():
    """결정 25·27 — 조수가 턴을 도는 중(`o.turn`)이면 짧게 눌러도, Ctrl+Enter 도, 길게 눌러도 메뉴가 서고 글은 고를 때까지 안 나간다.
    열리면 보내기에 위쪽 화살표, 연 뒤 600ms 안의 둘째 누름은 메뉴를 안 닫는다. 고르면 같은 폼에 `when` 을 싣는다."""
    r = _sec_run("""var w = secBoot('sec'), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', 'busy')); await flush();
      o.ta.value = '이것도 봐 줘';
      w.emit(o.form, 'submit', {type: 'submit'});
      out.tap = [o.lp.hidden, w.xhrs.length, o.btn.innerHTML.indexOf('tk-up') >= 0, o.btn.getAttribute('aria-expanded')];
      w.emit(o.form, 'submit', {type: 'submit'});                      /* 600ms 안의 둘째 누름 */
      out.twice = o.lp.hidden;
      w.tick(700); w.emit(o.form, 'submit', {type: 'submit'}); await flush();   /* 닫기는 esqFeel.leave 뒤에 숨긴다 */
      out.closed = [o.lp.hidden, o.btn.innerHTML.indexOf('tk-up') >= 0];
      w.emit(o.ta, 'keydown', {type: 'keydown', key: 'Enter', ctrlKey: true});
      out.key = [o.lp.hidden, w.xhrs.length];
      w.tick(700); w.emit(o.ta, 'keydown', {type: 'keydown', key: 'Enter', ctrlKey: true});
      out.long = longPress(w, o);
      choose(w, 'after'); await flush();
      var p = parts(w.xhrs[0]);
      out.sent = [w.xhrs.length, p.when, p.text, o.lp.hidden, 'once' in p];
      return out;""")
    assert r["tap"] == [False, 0, True, "true"]
    assert r["twice"] is False
    assert r["closed"] == [True, False]
    assert r["key"] == [False, 0]
    assert r["long"] is True
    assert r["sent"] == [1, "after", "이것도 봐 줘", True, True]          # 열쇠는 어느 때로 보내든 싣는다(이슈 #20705)


def test_menu_not_opened_when_unknown():
    """Review Focus 4 — 세션 등록부를 못 읽어 상태 모름이면(턴인지 모른다) 보내기는 메뉴 없이 바로 나간다. 쉬는 중, 턴은 끝나고
    백그라운드 작업만 도는 중(`shell`)도 바로 나간다."""
    r = _sec_run("""var out = {};
      async function one(block){
        var w = secBoot('sec'), o = w.one;
        w.reply(w.lastLoad(), 200, sfrag('s1', block)); await flush();
        o.ta.value = '상태를 모를 때'; w.emit(o.form, 'submit', {type: 'submit'});
        return [o.lp.hidden, w.xhrs.length, 'when' in parts(w.xhrs[0])];
      }
      out.unknown = await one('unknown'); out.idle = await one('idle'); out.shell = await one('shell');
      return out;""")
    assert r == {"unknown": [True, 1, False], "idle": [True, 1, False], "shell": [True, 1, False]}


def test_menu_not_opened_on_plain_issue():
    """결정 26 끝 — 다른 이슈의 대화는 지금 그대로다: 일하는 중에 짧게 누르면 바로 보내고(길게 눌러야 세 줄 메뉴), 보내기에 화살표가
    없고, 조수 판이 있어도 글 칸 안내는 조수 꼴이 아니다."""
    r = _sec_run("""var w = secBoot('', {board: board({busy: true, full: true})}), o = w.one;
      nowLine(o, 'busy', '작업 중', 'ok', '1분', true);
      w.reply(w.lastLoad(), 200, sfrag('s1', 'busy')); await flush();
      var ph = o.ta.placeholder;
      o.ta.value = '그냥 보낸다'; w.emit(o.form, 'submit', {type: 'submit'});
      return {lp: o.lp.hidden, n: w.xhrs.length, when: 'when' in parts(w.xhrs[0]), up: o.btn.innerHTML.indexOf('tk-up') >= 0,
              ph: ph, exp: o.btn.getAttribute('aria-expanded')};""")
    assert (r["lp"], r["n"], r["when"], r["up"], r["exp"]) == (True, 1, False, False, None)
    assert r["ph"] not in ("부탁을 쓴다", "지금 보내면 차례를 기다린다", "보내면 깨어난다", "이 부탁에 덧붙일 말")


def test_menu_rows_and_first_focus():
    """결정 26·27 — Ctrl+Enter 로 열면 첫 초점이 바닥 「보내고 기다리기」, 위 화살표 한 번이 「임시 조수에게 보내기」, 한 번 더가
    「다른 방법」. 「다른 방법」을 누르면 「지금 끼워 넣기」·「멈추고 보내기」가 펴지고 그 자리에 「다른 방법」은 없다. 다시 열면 접혀 있다.
    「임시 조수에게 보내기」는 `when=temp` 에 맡기기 열쇠(16~32자 16진)를 싣는다."""
    r = _sec_run("""var w = secBoot('sec'), o = w.one, out = {}, f = function(){ return w.doc.activeElement && w.doc.activeElement.name; };
      w.reply(w.lastLoad(), 200, sfrag('s1', 'busy')); await flush();
      o.ta.value = '맡길 일'; w.emit(o.ta, 'keydown', {type: 'keydown', key: 'Enter', ctrlKey: true});
      out.first = f();
      w.emit(o.lp, 'keydown', {key: 'ArrowUp'}); out.up1 = f();
      w.emit(o.lp, 'keydown', {key: 'ArrowUp'}); out.up2 = f();
      w.emit(o.lp, 'keydown', {key: 'ArrowDown'}); out.down = f();
      out.folded = [o.lpx.hidden, o.rows.other.hidden, o.rows.other.getAttribute('aria-expanded')];
      w.emit(o.lp, 'click', {target: {closest: function(s){ return s === '[data-lp]' ? o.rows.other : null; }}});
      out.open = [o.lpx.hidden, o.rows.other.hidden, f()];
      w.emit(o.lp, 'keydown', {key: 'ArrowUp'}); out.top = f();
      w.emit(o.lp, 'keydown', {key: 'ArrowUp'}); out.topStays = f();
      w.emit(w.doc, 'keydown', {key: 'Escape', stopPropagation: function(){}}); await flush();
      out.esc = o.lp.hidden;
      w.tick(700); w.emit(o.ta, 'keydown', {type: 'keydown', key: 'Enter', ctrlKey: true});
      out.again = [o.lp.hidden, o.lpx.hidden, o.rows.other.hidden];
      choose(w, 'temp');
      var p = parts(w.xhrs[0]);
      out.temp = [p.when, /^[0-9a-f]{16,32}$/.test(p.once || '')];
      return out;""")
    assert r["first"] == "after" and r["up1"] == "temp" and r["up2"] == "other" and r["down"] == "temp"
    assert r["folded"] == [True, False, "false"]
    assert r["open"] == [False, True, "now"]
    assert r["top"] == "stop" and r["topStays"] == "stop"
    assert r["esc"] is True
    assert r["again"] == [False, True, False]
    assert r["temp"] == ["temp", True]


def test_full_hides_temp_row():
    """결정 23 — 임시 조수 셋이 찼으면 메뉴에 「임시 조수에게 보내기」가 빠지고 그 자리에 까닭 글이 선다. 글 칸 안내도 「지금 보내면
    차례를 기다린다」라 쓰기 전에 안다. 위 화살표는 빠진 줄을 건너뛴다. 연 동안 판이 바뀌어도 메뉴는 그대로다(결정 29)."""
    r = _sec_run("""var w = secBoot('sec', {board: board({busy: true, full: true})}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', 'busy')); await flush();
      out.ph = o.ta.placeholder;
      o.ta.value = '하나 더'; w.emit(o.ta, 'keydown', {type: 'keydown', key: 'Enter', ctrlKey: true});
      out.rows = [o.rows.temp.hidden, o.why.hidden];
      w.emit(o.lp, 'keydown', {key: 'ArrowUp'}); out.up = w.doc.activeElement.name;
      w.S.set(board({busy: true, full: false}));
      out.held = [o.rows.temp.hidden, o.why.hidden];
      out.ph2 = o.ta.placeholder;
      return out;""")
    assert r["ph"] == "지금 보내면 차례를 기다린다"
    assert r["rows"] == [True, False] and r["up"] == "other"
    assert r["held"] == [True, False]
    assert r["ph2"] == "부탁을 쓴다"


def test_placeholders_for_secretary_and_temp():
    """시안 10절 — 조수 「부탁을 쓴다」, 조수 종료됨 「보내면 깨어난다」, 임시 조수 「이 부탁에 덧붙일 말」. 판정의 안내를 이긴다."""
    r = _sec_run("""var out = {};
      async function one(role, block){
        var w = secBoot(role), o = w.one;
        w.reply(w.lastLoad(), 200, sfrag('s1', block)); await flush();
        return o.ta.placeholder;
      }
      out.idle = await one('sec', 'idle'); out.busy = await one('sec', 'busy'); out.gone = await one('sec', 'gone');
      out.temp = await one('temp', 'busy');
      return out;""")
    assert r == {"idle": "부탁을 쓴다", "busy": "부탁을 쓴다", "gone": "보내면 깨어난다", "temp": "이 부탁에 덧붙일 말"}


def test_phone_send_is_back_when_empty():
    """결정 59 — 폰의 조수·임시 조수 대화는 글 칸과 붙인 파일이 비면 보내기 자리가 돌아가기다(화살표와 갈 곳 이름, `wd.sec.from` —
    없으면 「이슈」와 이슈 목록). 누르면 보내지 않고 그 주소로 간다. 글을 치면 보내기다. 데스크톱 빈 칸은 「보낼 글이나 파일이 없다」."""
    r = _sec_run("""var out = {};
      var w = secBoot('sec', {phone: true, store: {'wd.sec.from': JSON.stringify({url: '/issues/12', name: '#12'})}}), o = w.one;
      w.reply(w.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      out.back = [o.btn.classList.contains('tk-bkbtn'), o.btn.innerHTML.indexOf('arrow_back') >= 0, o.btn.innerHTML.indexOf('#12') >= 0,
                  o.btn.getAttribute('aria-label')];
      var ev = w.emit(o.form, 'submit', {type: 'submit'});
      out.tap = [ev.defaultPrevented, w.L.href, w.xhrs.length, w.posts().length];
      o.ta.value = '글'; w.emit(o.ta, 'input');
      out.typed = [o.btn.classList.contains('tk-bkbtn'), o.btn.innerHTML.indexOf('send') >= 0, o.btn.getAttribute('title'),
                   o.btn.getAttribute('aria-label')];
      var t = secBoot('temp', {phone: true}), q = t.one;
      t.reply(t.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      t.emit(q.form, 'submit', {type: 'submit'});
      out.temp = [q.btn.getAttribute('aria-label'), t.L.href];
      var d = secBoot('sec'), e = d.one;
      d.reply(d.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      d.emit(e.form, 'submit', {type: 'submit'});
      out.desk = [e.btn.classList.contains('tk-bkbtn'), e.err.textContent, d.L.href];
      return out;""")
    assert r["back"] == [True, True, True, "돌아가기 · #12"]
    assert r["tap"] == [True, "/issues/12", 0, 0]
    assert r["typed"] == [False, True, "이 세션에 글과 파일을 보낸다", None]       # 처음 속성으로 되돌린다(없던 aria-label 은 없다)
    assert r["temp"] == ["돌아가기 · 이슈", "/issues"]
    assert r["desk"] == [False, "보낼 글이나 파일이 없다", ""]


def test_phone_send_blank_draft_is_back():
    """결정 59 — 줄바꿈·빈칸만 든 글 칸은 빈 칸이다(폰에서 실수로 친 줄바꿈 하나). 보내기 자리는 돌아가기이고 누르면 그 주소로 간다."""
    r = _sec_run("""var out = {};
      var w = secBoot('sec', {phone: true, store: {'wd.sec.from': JSON.stringify({url: '/issues/12', name: '#12'})}}), o = w.one;
      w.reply(w.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      o.ta.value = '\\n  \\n'; w.emit(o.ta, 'input');
      out.look = [o.btn.classList.contains('tk-bkbtn'), o.btn.getAttribute('aria-label')];
      var ev = w.emit(o.form, 'submit', {type: 'submit'});
      out.tap = [ev.defaultPrevented, w.L.href, w.xhrs.length, w.posts().length, o.err.textContent];
      return out;""")
    assert r["look"] == [True, "돌아가기 · #12"]
    assert r["tap"] == [True, "/issues/12", 0, 0, ""]


def test_sent_check_1s_noop():
    """결정 59·10절 — 폰에서 보낸 직후 1초는 그 자리가 체크(「보냈다」)이고 눌러도 아무 일이 없다(이은 누름이 화면을 떠나게 하지
    않는다). 1초가 지나면 돌아가기다."""
    r = _sec_run("""var w = secBoot('sec', {phone: true}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      o.ta.value = '고마워'; w.emit(o.ta, 'input');
      w.emit(o.form, 'submit', {type: 'submit'});
      out.sent = [w.xhrs.length, o.btn.classList.contains('tk-sentbtn'), o.btn.getAttribute('aria-label'), o.btn.innerHTML.indexOf('check') >= 0];
      w.tick(500);
      var ev = w.emit(o.form, 'submit', {type: 'submit'});
      out.tap = [ev.defaultPrevented, w.xhrs.length, w.L.href, o.err.textContent];
      w.tick(600); fireMs(w, 1020);
      out.after = [o.btn.classList.contains('tk-sentbtn'), o.btn.classList.contains('tk-bkbtn')];
      return out;""")
    assert r["sent"] == [1, True, "보냈다", True]
    assert r["tap"] == [True, 1, "", ""]
    assert r["after"] == [False, True]


def test_no_stop_swap_on_secretary():
    """결정 30 — 조수·임시 조수 대화의 폰 보내기는 일하는 중에도 멈춤으로 바뀌지 않는다(빈 칸이면 돌아가기). 다른 이슈 대화는 그대로
    바뀐다."""
    r = _sec_run("""var out = {};
      ['sec', 'temp', ''].forEach(function(role){
        var w = secBoot(role, {phone: true, pre: function(o){ nowLine(o, 'busy', '작업 중', 'ok', '1분', true); }}), o = w.one;
        w.emit(o.form, 'submit', {type: 'submit'});
        out[role || 'plain'] = [o.btn.classList.contains('tk-stopbtn'), o.btn.classList.contains('tk-bkbtn'),
                                w.posts().map(function(c){ return c.url; })];
      });
      return out;""")
    assert r["sec"] == [False, True, []] and r["temp"] == [False, True, []]
    assert r["plain"] == [True, False, ["/issues/7/sessionchat/stop"]]


def test_closed_temp_moves_draft():
    """결정 35 — 임시 조수가 닫히면(조각 `data-lock="closed"`) 쓰던 글은 조수 초안(`talk:draft:<조수>`)으로 옮긴다 — 거기 글이 있으면
    빈 줄 하나 뒤에 덧붙인다. 글 칸 자리에 끝난 대화 한 줄이 서고 저절로 보내지 않는다. 보낸 글이 409 `closed` 로 돌아와도 같은 길이다.
    사진은 붙일 수 있는 수(20)만 옮기고 넘는 것은 남는다."""
    r = _sec_run("""var out = {};
      var w = secBoot('temp', {secN: '5', store: {'talk:draft:5': '쓰던 글\\n', 'talk:draft:7': '덧붙일 말'}, pre: function(o){
        o.closed = at(new El('DIV')); o.closed.hidden = true; o.root.sel['.tk-closed'] = o.closed; }}), o = w.one;
      o.ta.value = '덧붙일 말';
      w.reply(w.lastLoad(), 200, sfrag('s1', 'idle', 'data-lock="closed"')); await flush();
      var U = function(v){ var d = w.win.scSec.unpack(v, 0); return d ? d.t : v; };   /* 쓰던 글은 {t, at} 꼴(이슈 #20252) */
      out.moved = [U(w.store.d['talk:draft:5']), 'talk:draft:7' in w.store.d, o.ta.value, o.ta.disabled, o.btn.hidden,
                   o.cls['tk-closedon'] === 1, o.closed.hidden, w.posts().length, w.xhrs.length];
      var t = secBoot('temp', {secN: '5'}), q = t.one;
      t.reply(t.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      q.ta.value = '닫히는 순간 보낸 글'; t.emit(q.form, 'submit', {type: 'submit'});
      t.xhrs[0].respond(409, JSON.stringify({error: '이 임시 조수는 끝났다', closed: 1, sec: 5}));
      out.late = [U(t.store.d['talk:draft:5']), t.pendCount(), q.cls['tk-closedon'] === 1, q.ta.disabled];
      var S = t.win.scSec;
      out.join = [S.join('', '새 글'), S.join('앞 글  \\n', '새 글')];
      out.take = [S.take(0, 3), S.take(18, 5), S.take(20, 1), S.take(25, 1)];
      out.word = ['idle', 'card', 'gone', 'none', 'unknown', 'busy', 'waking'].map(function(k){ return S.fold({kind: k}); });
      out.lost = S.fold({kind: 'busy', lost: true});
      return out;""")
    assert r["moved"] == ["쓰던 글\n\n덧붙일 말", False, "", True, True, True, False, 0, 0]
    assert r["late"] == ["닫히는 순간 보낸 글", 0, True, True]
    assert r["join"] == ["새 글", "앞 글\n\n새 글"]
    assert r["take"] == [3, 2, 0, 0]
    assert r["word"] == ["idle", "wait", "gone", "gone", "unknown", "", ""] and r["lost"] == "unknown"


def test_closed_temp_moves_the_draft_once_across_two_windows():
    """리뷰 1(a) — 같은 임시 조수 대화를 연 창이 둘이면 둘 다 닫힘을 받는다. 먼저 받은 창이 저장소 글(정본)을 조수 초안에 옮기고 지우면,
    뒤 창은 옮길 글이 없어 칸만 비운다 — 조수 초안이 「S\n\nT\n\nT」 가 되지 않는다."""
    r = _sec_run("""var st = sstore({'talk:draft:5': '조수 글', 'talk:draft:7': JSON.stringify({t: '쓰던 글', at: 1000000})});
      var a = secBoot('temp', {secN: '5', shared: st}), b = secBoot('temp', {secN: '5', shared: st});
      var U = function(v){ var d = a.win.scSec.unpack(v, 0); return d ? d.t : v; };
      var o = {start: [a.one.ta.value, b.one.ta.value]};
      a.reply(a.lastLoad(), 200, sfrag('s1', 'idle', 'data-lock="closed"')); await flush();
      b.reply(b.lastLoad(), 200, sfrag('s1', 'idle', 'data-lock="closed"')); await flush();
      o.sec = U(st.d['talk:draft:5']); o.left = 'talk:draft:7' in st.d; o.fields = [a.one.ta.value, b.one.ta.value];
      return o;""")
    assert r == {"start": ["쓰던 글", "쓰던 글"], "sec": "조수 글\n\n쓰던 글", "left": False, "fields": ["", ""]}


def test_temp_fold_line_follows_the_state():
    """결정 36 — 임시 조수 대화 끝줄은 일하는 중이 아니면 상태 글(쉼·답 기다림·결과 없이 끝남)과 「부탁 접기」, 상태 모름은 단추만이고
    일하는 중이면 없다. 누르면 `POST /secretary/<그 임시 조수>/fold`."""
    r = _sec_run("""var out = {};
      var w = secBoot('temp', {pre: function(o){
        o.fold = at(new El('DIV')); o.fold.hidden = true; o.root.sel['.tk-tfold'] = o.fold; o.tw = {};
        ['idle', 'wait', 'gone'].forEach(function(k){ var t = new El('SPAN'); t.hidden = true; o.fold.sel['[data-w=' + k + ']'] = t; o.tw[k] = t; });
      }}), o = w.one;
      function seen(){ return [o.fold.hidden].concat(['idle', 'wait', 'gone'].filter(function(k){ return !o.tw[k].hidden; })); }
      var blocks = ['idle', 'busy', 'card', 'gone', 'unknown'];
      for (var i = 0; i < blocks.length; i++) {
        if (i) w.fire();
        w.reply(w.lastLoad(), 200, sfrag('s' + i, blocks[i])); await flush();
        out[blocks[i]] = seen();
      }
      press(w, {'data-act': 'fold'}); await flush();
      out.post = w.posts().map(function(c){ return c.url; });
      return out;""")
    assert r["idle"] == [False, "idle"] and r["busy"] == [True] and r["card"] == [False, "wait"]
    assert r["gone"] == [False, "gone"] and r["unknown"] == [False]
    assert r["post"] == ["/secretary/7/fold"]


def test_given_moves_only_when_front_and_empty():
    """결정 31 — 이 기기에서 임시 조수에게 준 글의 행이 `given` 이 되는 순간(조각 `data-given="mid:자식"`), 조수 대화가 앞에 보이고
    글 칸이 비었으면 `/secretary/<자식>` 으로 `location.replace`. 다음 글을 쓰고 있거나 가려졌으면 넘어가지 않는다. 다른 기기가 준
    글은 따라가지 않는다."""
    r = _sec_run("""var out = {};
      async function give(w){
        var o = w.one;
        w.reply(w.lastLoad(), 200, sfrag('s1', 'busy')); await flush();
        o.ta.value = '디스크 정리'; w.emit(o.form, 'submit', {type: 'submit'}); choose(w, 'temp');
        w.xhrs[0].respond(200, JSON.stringify({ok: true, state: 'temp', mode: 'socket', mid: 'm1', chat_id: 3}));
        await flush();
      }
      var w = secBoot('sec'); await give(w);
      w.fire(); w.reply(w.lastLoad(), 200, sfrag('s2', 'busy', 'data-lock="" data-given="m0:40"')); await flush();
      out.other = w.L.replaced.slice();
      w.fire(); w.reply(w.lastLoad(), 200, sfrag('s3', 'busy', 'data-lock="" data-given="m1:42 m0:40"')); await flush();
      out.front = w.L.replaced.slice();
      var t = secBoot('sec'); await give(t);
      t.one.ta.value = '다음 부탁';
      t.fire(); t.reply(t.lastLoad(), 200, sfrag('s2', 'busy', 'data-lock="" data-given="m1:42"')); await flush();
      out.typing = t.L.replaced.slice();
      var h = secBoot('sec'); await give(h);
      h.doc.visibilityState = 'hidden';
      h.fire(); h.reply(h.lastLoad(), 200, sfrag('s2', 'busy', 'data-lock="" data-given="m1:42"')); await flush();
      out.hidden = h.L.replaced.slice();
      return out;""")
    assert r["other"] == []
    assert r["front"] == ["/secretary/42"]
    assert r["typing"] == [] and r["hidden"] == []


def test_pass_button_posts_to_the_secretary():
    """결정 34 — 떴는지 모를 때의 「조수에게 넘기기」(`data-act="pass"`)는 `POST /secretary/<조수>/pass`(mid)이고, 답이 오면 흐름을 다시
    받고 조수 판을 다시 묻는다. 「임시 조수에게 보내기」는 점 셋의 줄이다(`tests/test_sentact_js.py` `test_give_from_the_menu_goes_to_the_temp_talk`)."""
    r = _sec_run("""var w = secBoot('sec'), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, sfrag('s1', 'busy')); await flush();
      press(w, {'data-act': 'pass', 'data-mid': 'm5'}); await flush();
      var p = w.posts()[0];
      out.pass = [p.url, String(p.o.body)];
      var n = w.loads().length;
      w.reply(p, 200, JSON.stringify({ok: true, state: 'temp', mid: 'm5', chat_id: 4})); await flush();
      out.after = [w.loads().length > n, w.S.asks];
      press(w, {'data-act': 'pass', 'data-mid': 'bad mid'});
      out.bad = w.posts().length;
      return out;""")
    assert r["pass"] == ["/secretary/7/pass", "token=tok&mid=m5"]
    assert r["after"] == [True, 1]
    assert r["bad"] == 1


def test_drawer_row_plus_count_and_picker_follow_the_board():
    """결정 4·5 — 다른 이슈 대화: 서랍 맨 아래 「조수」 줄의 오른쪽 글은 6절 낱말이나 「볼 것 n」(작업 중이면 초록 점), 판이 없으면 상태
    모름, 조수가 없으면 시작 전. ＋ 에는 볼 것 수만 붙고, 줄을 누르면 조수 누름 규칙(`wdSec.press('drawer')`). 조수 대화: 안 끝난 임시
    조수가 있을 때만 「대화 고르기」가 서고(서랍·데스크톱 머리), 폰 부제가 「임시 조수 n」을 글로 말한다. 돌아가기 줄은 갈 곳 이름이다."""
    r = _sec_run("""var out = {};
      function drawer(o){
        o.drawer = at(new El('DIV')); o.form.sel['.tk-drawer'] = o.drawer;
        o.srow = at(new El('BUTTON')); o.drawer.sel['.tk-srow'] = o.srow; o.r = at(new El('SPAN')); o.srow.sel['.r'] = o.r;
        o.plus = at(new El('BUTTON')); o.plus.setAttribute('aria-label', '첨부와 도구'); o.form.sel['.tk-plus'] = o.plus;
        o.pcnt = at(new El('SPAN')); o.pcnt.hidden = true; o.plus.sel['.tk-pcnt'] = o.pcnt;
        o.pk1 = at(new El('BUTTON')); o.pk1.hidden = true; o.drawer.sel['.pk1'] = o.pk1;
        o.bkn = new El('B'); o.drawer.sel['.tk-bkn'] = o.bkn;
        o.leave = at(new El('BUTTON')); o.drawer.sel['[data-act=sec-leave]'] = o.leave;
        o.hpick = at(new El('BUTTON')); o.hpick.hidden = true; o.root.sel['.tk-secpick'] = o.hpick;
      }
      var w = secBoot('', {board: board({see: 2}), pre: drawer}), o = w.one;
      out.see = [o.r.textContent || o.r.innerHTML, o.r.className, o.pcnt.hidden, o.pcnt.textContent, o.plus.getAttribute('aria-label')];
      w.S.set(board({busy: true, sec: {id: 7, word: '작업 중', url: '/secretary/7'}}));
      out.busy = [o.r.innerHTML, o.r.className, o.pcnt.hidden, o.plus.getAttribute('aria-label')];
      w.S.set(null); out.none = o.r.innerHTML;
      w.S.set(board({sec: null})); out.notYet = o.r.innerHTML;
      press(w, {'data-act': 'sec'}); out.press = w.S.calls.slice();
      var s = secBoot('sec', {phone: true, board: board({temps: [{id: 8}, {id: 9}]}),
                              store: {'wd.sec.from': JSON.stringify({url: '/decisions', name: '결정'})}, pre: drawer}), q = s.one;
      s.reply(s.lastLoad(), 200, sfrag('s1', 'idle')); await flush();
      out.sec = [q.pk1.hidden, q.hpick.hidden, q.bkn.textContent, q.leave.getAttribute('aria-label'),
                 q.subw.innerHTML.replace(/<[^>]*>/g, '')];
      s.S.set(board());
      out.secNone = [q.pk1.hidden, q.hpick.hidden, q.subw.innerHTML.indexOf('임시 조수') >= 0];
      press(s, {'data-act': 'sec-pick'}); out.pick = s.S.calls.slice();
      return out;""")
    assert r["see"] == ["볼 것 2", "r hot", False, "2", "첨부와 도구, 조수 볼 것 2"]
    assert r["busy"] == ['<i class="mk ok" aria-hidden="true"></i>작업 중', "r ok", True, "첨부와 도구"]
    assert r["none"] == "상태 모름" and r["notYet"] == "시작 전"
    assert r["press"] == [["press", "drawer"]]
    assert r["sec"][:4] == [False, False, "결정", "돌아가기 · 결정, 쓰던 글은 남는다"]
    assert r["sec"][4].endswith("#7 · 임시 조수 2")
    assert r["secNone"] == [True, True, False]
    assert r["pick"] == [["pick", "click"]]


def test_seen_post_on_new_lines():
    """시안 7절 — 조수 대화를 보는 동안 새 줄이 오면 `POST /secretary/<n>/seen`(처음 그린 조각은 페이지 GET 이 이미 적었다). 가려진
    창은 본 것이 아니다. 다른 이슈 대화는 적지 않는다."""
    r = _run("""var out = {};
      async function pane(role, vis){
        var p = talkPane({pre: function(a){ if (role) { a.root.dataset.role = role; a.root.dataset.sec = '7'; } }}), w = p.w;
        w.reply(w.lastLoad(), 200, tflow('s1', ['a'])); await flush();
        var n0 = w.posts().length;
        if (vis) w.doc.visibilityState = vis;
        w.fire(); w.reply(w.lastLoad(), 200, tflow('s2', ['a', 'b'])); await flush();
        w.fire(); w.reply(w.lastLoad(), 200, tflow('s3', ['a', 'b'])); await flush();       /* 새 줄 없음 */
        return [n0].concat(w.posts().map(function(c){ return c.url; }));
      }
      out.sec = await pane('sec'); out.temp = await pane('temp'); out.hidden = await pane('sec', 'hidden'); out.plain = await pane('');
      return out;""", _PANE)
    assert r["sec"] == [0, "/secretary/7/seen"] and r["temp"] == [0, "/secretary/7/seen"]
    assert r["hidden"] == [0] and r["plain"] == [0]


def test_board_hook_waits_for_the_secretary_script():
    """실제 페이지 차례 — 대화 면 인라인 `sessionchat.js` 가 셸 번들의 `secretary.js` 보다 먼저 돈다. 묶을 때 `wdSec` 이 없으면 그것이
    실리며 내는 `wd:sec`(또는 문서 다 읽음)에 판을 받기 시작해 서랍 「조수」 줄·＋ 수·「대화 고르기」·폰 부제가 칠해진다. 한 번만 묶는다."""
    r = _sec_run("""var out = {};
      function drawer(o){
        o.drawer = at(new El('DIV')); o.form.sel['.tk-drawer'] = o.drawer;
        o.srow = at(new El('BUTTON')); o.drawer.sel['.tk-srow'] = o.srow; o.r = at(new El('SPAN')); o.srow.sel['.r'] = o.r;
        o.plus = at(new El('BUTTON')); o.form.sel['.tk-plus'] = o.plus;
        o.pcnt = at(new El('SPAN')); o.pcnt.hidden = true; o.plus.sel['.tk-pcnt'] = o.pcnt;
      }
      var w = secBoot('', {late: true, board: board({see: 3}), pre: drawer}), o = w.one;
      out.before = [o.r.innerHTML, o.pcnt.hidden, (w.win.ls['wd:sec'] || []).length];
      w.win.wdSec = w.S;
      (w.win.ls['wd:sec'] || []).forEach(function(f){ f({}); });
      out.after = [o.r.innerHTML, o.pcnt.hidden, o.pcnt.textContent, w.S.fns.length];
      w.emit(w.doc, 'DOMContentLoaded');                                  /* 두 번째 기회는 다시 묶지 않는다 */
      w.S.set(board({busy: true, sec: {id: 7, word: '작업 중', url: '/secretary/7'}}));
      out.later = [o.r.innerHTML, w.S.fns.length];
      var d = secBoot('', {late: true, board: board(), pre: drawer});
      d.win.wdSec = d.S; d.emit(d.doc, 'DOMContentLoaded');
      out.dcl = [d.one.r.innerHTML, d.S.fns.length];
      return out;""")
    assert r["before"] == ["상태 모름", True, 1]
    assert r["after"] == ["볼 것 3", False, "3", 1]
    assert r["later"] == ['<i class="mk ok" aria-hidden="true"></i>작업 중', 1]
    assert r["dcl"] == ["쉬는 중", 1]


def test_seen_beacon_while_looking_and_stops_when_idle_hidden_or_gone():
    """보는 중 신호(이슈 #20173) — 묶자마자 한 번, 그 뒤 15초마다 `sendBeacon` 으로 `…/talk/seen` 에 토큰을 싣는다. 5분 손이 안 닿았거나
    탭이 숨었으면 안 보낸다. 손이 닿거나 탭에 돌아오면 다시 보낸다(돌아오면 곧). 뿌리가 떨어지면 주기·리스너를 걷는다.
    `sendBeacon` 이 없는 창(다른 시험의 가짜 창)에는 주기도 리스너도 안 단다."""
    r = _run("""var ivs = [], beacons = [], o = {};
      var win = {navigator: {sendBeacon: function(u, b){ beacons.push([u, b.x]); return true; }},
                 setInterval: function(f, ms){ ivs.push({f: f, ms: ms}); return ivs.length; }, clearInterval: function(){}};
      var w = bootTalk(SRC, {win: win}), beat = ivs.filter(function(x){ return x.ms === 15000; });
      o.boot = [beat.length, beacons.slice()];
      beat[0].f(); o.tick = beacons.length;
      w.tick(300000); beat[0].f(); o.idle = beacons.length;
      w.emit(w.doc, 'keydown', {}); beat[0].f(); o.typed = beacons.length;
      w.show(true); beat[0].f(); o.hidden = beacons.length;
      w.show(false); o.back = beacons.length;
      var n = function(t){ return (w.doc.listeners[t] || []).length; }, had = ['keydown', 'pointerdown', 'wheel', 'touchstart'].map(n);
      w.one.root.isConnected = false; beat[0].f();
      o.gone = [beacons.length, ['keydown', 'pointerdown', 'wheel', 'touchstart'].map(function(t, i){ return had[i] - n(t); })];
      var plain = bootTalk(SRC);
      o.plain = (plain.doc.listeners.wheel || []).length;
      return o;""")
    assert r["boot"] == [1, [["/issues/7/talk/seen", "token=tok"]]]
    assert r["tick"] == 2 and r["idle"] == 2 and r["typed"] == 3 and r["hidden"] == 3 and r["back"] == 4
    assert r["gone"] == [4, [1, 1, 1, 1]]                # 단 넷을 다 걷었다
    assert r["plain"] == 0


# 조수 창 모드(이슈 #20243 작업 6) — 부모 창 대역(`wdSecWin`)과 패널 스크립트(`web/panel.js`)를 함께 싣는다. 패널은 진짜 URL 로
# 같은 가짜 문서에 잡기 단계 누름을 거는데, 가짜 문서는 단계를 모르므로 그 손을 맨 앞으로 옮긴다(잡기가 거품보다 먼저다)
_SECWIN = r"""
function winBoot(on){
  var calls = [], par = {wdSecWin: {blurOut: function(){ calls.push('blur'); }, raise: function(){ calls.push('raise'); },
                                    follow: function(u){ calls.push('follow:' + u); }}};
  var w = bootTalk(SRC, {win: {parent: par, location: {origin: 'https://h'}}, pre: function(o){ if (on) o.root.dataset.secwin = '1'; }});
  new Function('document', 'location', 'URL', 'window', PANEL)(w.doc, {href: 'https://h/secretary/5?chrome=0&secwin=1', origin: 'https://h'}, URL, {});
  w.doc.listeners.click.unshift(w.doc.listeners.click.pop());
  w.calls2 = calls;
  w.link = function(href){
    var at = {href: href}, a = {getAttribute: function(k){ return k in at ? at[k] : null; }, setAttribute: function(k, v){ at[k] = String(v); }};
    return w.emit(w.doc, 'click', {target: {closest: function(){ return a; }}}).defaultPrevented;
  };
  return w;
}
"""


def _win_run(body):
    return _run(body, f"var PANEL = {json.dumps(ui.PANEL_JS)};\n" + _SECWIN)


def test_secwin_hands_esc_links_and_focus_to_the_parent_and_asks_a_compact_flow():
    """창 모드 표지(`data-secwin`)가 있으면 글 칸 Esc 는 `blurOut` 한 번, 글 칸 초점은 `raise`, `/secretary` 밖 같은 출처 링크는 기본
    이동을 막고 `follow(창 질의를 뗀 주소)`. `/secretary` 링크·조각·다른 출처는 창 안에 둔다. 흐름 받기 주소는 `?` 하나에 창 질의로
    끝난다."""
    r = _win_run("""var w = winBoot(true), o = {};
      o.u1 = w.lastLoad().url;
      o.esc = w.emit(w.one.ta, 'keydown', {key: 'Escape'}).defaultPrevented;
      w.emit(w.one.ta, 'keydown', {key: 'a'});
      w.emit(w.one.ta, 'focus');
      o.links = [w.link('/issues/12'), w.link('/issues/12?x=1&secwin=1#info'), w.link('/secretary/9'), w.link('/secretary'),
                 w.link('#top'), w.link('https://elsewhere/x'), w.link('https://h/code?p=a')];
      o.calls = w.calls2;
      w.reply(w.lastLoad(), 200, tfrag('s1')); await flush();
      o.u2 = w.lastLoad().url;
      return o;""")
    assert r["u1"].startswith("/issues/7/talk/flow?sid=") and r["u1"].count("?") == 1 and r["u1"].endswith("&chrome=0&secwin=1")
    assert r["u2"].count("?") == 1 and "&chrome=0&secwin=1&stamp=s1" in r["u2"]
    assert r["esc"] is True
    assert r["links"] == [True, True, False, False, False, False, True]
    assert r["calls"] == ["blur", "raise", "follow:/issues/12", "follow:/issues/12?x=1#info", "follow:/code?p=a"]


def test_secwin_keeps_window_mode_on_secretary_moves():
    """창 안 `/secretary…` 이동은 창 모드를 잇는다(이슈 #20243 작업 6 리뷰 I1) — 링크 누름 뒤 iframe 이 갈 주소에 `chrome=0` 과 `secwin=1`
    이 함께 있고, `__off`(대화 면 `goTo`·조수 `nav` 가 지나는 길)도 같다. 경로 접두 밑에서도 같고, 창 밖 패널 문서는 `secwin` 을 안 단다.
    `/secretary` 밖 주소에는 안 단다. 조합 중 Esc 는 `blurOut` 을 부르지 않는다."""
    r = _win_run("""var w = winBoot(true), o = {};
      function hrefAfter(href){
        var at = {href: href}, a = {getAttribute: function(k){ return k in at ? at[k] : null; }, setAttribute: function(k, v){ at[k] = String(v); }};
        var ev = w.emit(w.doc, 'click', {target: {closest: function(){ return a; }}});
        return [ev.defaultPrevented, at.href];
      }
      o.link = hrefAfter('/secretary/9'); o.home = hrefAfter('/secretary');
      o.ime = [w.emit(w.one.ta, 'keydown', {key: 'Escape', keyCode: 229}).defaultPrevented,
               w.emit(w.one.ta, 'keydown', {key: 'Escape', isComposing: true}).defaultPrevented, w.calls2.slice()];
      function offOf(href, here, base){
        var win = {WD_BASE: base || ''}, doc = {addEventListener: function(){}};
        new Function('document', 'location', 'URL', 'window', PANEL)(doc, {href: here, origin: 'https://h'}, URL, win);
        return win.__off(href);
      }
      o.off = [offOf('/secretary/9', 'https://h/secretary/5?chrome=0&secwin=1'),
               offOf('/issues/3', 'https://h/secretary/5?chrome=0&secwin=1'),
               offOf('/wd/secretary/9#x', 'https://h/wd/secretary/5?chrome=0&secwin=1', '/wd'),
               offOf('/secretary/9', 'https://h/wd/secretary/5?chrome=0&secwin=1', '/wd'),
               offOf('/secretary/9', 'https://h/issues/5/talk?chrome=0')];
      return o;""")
    assert r["link"] == [False, "/secretary/9?chrome=0&secwin=1"]
    assert r["home"] == [False, "/secretary?chrome=0&secwin=1"]
    assert r["ime"] == [False, False, []]                       # 조합 중 Esc(229·isComposing)는 창 밖으로 안 샌다(리뷰 M5)
    assert r["off"] == ["/secretary/9?chrome=0&secwin=1", "/issues/3?chrome=0", "/wd/secretary/9?chrome=0&secwin=1#x",
                        "/secretary/9?chrome=0", "/secretary/9?chrome=0"]


def test_secwin_secretary_links_replace_inside_the_frame():
    """창 안에 두는 `/secretary…` 링크는 기본 이동(push)을 막고 iframe 주소를 바꿔 끼운다(9-10 리뷰 M2) — push 면 탭 기록에 iframe 칸이
    쌓여 바깥 뒤로 가기가 창 속을 되돌린다. 같은 문서의 조각 링크와 다른 출처는 손대지 않는다."""
    r = _win_run("""var reps = [];
      var w = bootTalk(SRC, {win: {URL: URL, parent: {wdSecWin: {follow: function(){}}},
                                   location: {origin: 'https://h', pathname: '/secretary/5', search: '?chrome=0&secwin=1',
                                              replace: function(u){ reps.push(u); }}},
                             pre: function(o){ o.root.dataset.secwin = '1'; }});
      function click(href){
        var a = {href: new URL(href, 'https://h/secretary/5').href, getAttribute: function(k){ return k === 'href' ? href : null; }};
        return w.emit(w.doc, 'click', {target: {closest: function(){ return a; }}}).defaultPrevented;
      }
      return [click('/secretary/9?chrome=0&secwin=1'), click('/secretary/5?chrome=0&secwin=1#x'), click('https://elsewhere/secretary/1'), reps];""")
    assert r == [True, False, False, ["/secretary/9?chrome=0&secwin=1"]]


def test_without_secwin_nothing_is_handed_and_the_flow_url_is_plain():
    """표지가 없으면(보통 대화 면·패널) Esc·링크·초점 어느 것도 부모를 부르지 않고 흐름 주소에 창 질의를 잇지 않는다. 글 칸 Esc 는
    대화 면이 받아(흐름 상자로, 이슈 #20252 판 4) 막히지만 부모는 부르지 않는다."""
    r = _win_run("""var w = winBoot(false), o = {};
      o.u1 = w.lastLoad().url;
      o.esc = w.emit(w.one.ta, 'keydown', {key: 'Escape'}).defaultPrevented;
      w.emit(w.one.ta, 'focus');
      o.link = w.link('/issues/12');
      o.calls = w.calls2;
      return o;""")
    assert "secwin" not in r["u1"] and "chrome" not in r["u1"]
    assert r == dict(r, esc=True, link=False, calls=[])
