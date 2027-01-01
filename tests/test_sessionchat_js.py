"""web/sessionchat.js 의 행동(이슈 #769 최종 리뷰 I-2·I-5).

test_sessionchat_panel.py 의 글자 그물은 의도를 적어 두는 자리이고, 행동을 깨고 글자만
남기는 변이는 거기서 살아남는다. 여기서는 node 위에서 가짜 DOM·fetch·타이머 로
스크립트를 실제로 돌려 행동을 잰다(test_ux_r3_iss.py 의 `_node` 선례). node 가 없으면
건너뛴다.
"""
import json
import shutil
import subprocess

import pytest

import sessionchat_data as sd
import ui


# 대화 면이 싣는 차례 — 손맛(`esqFeel`, 모든 문서 머리)·판정(`WDBusy`)·작업 줄(`WDTalkBg`)이 먼저다. `feel.js` 는 `window.esqFeel` 이
# 이미 있으면 물러서서, 시험이 대역(`win.esqFeel`)을 주면 그것이 쓰인다(이슈 #20186)
SRC = ui.FEEL_JS + ui.BUSY_JS + ui.TALKBG_JS + ui.SENTACT_JS + ui.SESSIONCHAT_JS


def _node(js):
    """node 로 JS 한 토막을 돌려 마지막 `console.log` 의 JSON 을 돌려준다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — sessionchat.js 동작 검사를 건너뛴다")
    # 표준 입력으로 넘긴다 — `-e` 인자 하나는 128KB(MAX_ARG_STRLEN)를 못 넘는다(스크립트를 JSON 글로 싣는다)
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# 가짜 브라우저. 스크립트는 `new Function` 의 인자로 가짜를 받는다 — node 의 진짜 전역
# (setTimeout 등)을 덮지 않고, 스크립트가 쓰는 이름만 가짜로 묶는다.
_HARNESS = r"""
function El(tag){
  this.tagName = tag; this.children = []; this.listeners = {};
  /* 사용자 속성 쓰기(`--hold` — web/feel.js 의 길게 누르기 진행)는 받아 둔다 — 열거되지 않게 해 `style` 을 통째로 견주는 시험은 그대로 */
  this.style = {}; Object.defineProperty(this.style, 'setProperty', {value: function(){}});
  Object.defineProperty(this.style, 'removeProperty', {value: function(){}});
  this.dataset = {}; this.value = ''; this.disabled = false; this.sel = {};
  this._text = ''; this._html = ''; this.first = null;
  this.classList = {contains: function(){ return false; }};
}
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
El.prototype.appendChild = function(c){ this.children.push(c); return c; };
/* 열쇠 줄 찾기(`[data-k="…"]`)는 그린 글(`_html`)에서 — 대화 면이 서버 줄이 섰는지 보는 자리(이슈 #2245 Task 12) */
El.prototype.querySelector = function(s){
  if (this.sel[s]) return this.sel[s];
  var m = /^\[data-k="([^"]*)"\]$/.exec(s);
  return m && this._html.indexOf('data-k="' + m[1] + '"') >= 0 ? new El('DIV') : null;
};
El.prototype.removeChild = function(c){ var i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); return c; };
Object.defineProperty(El.prototype, 'textContent', {
  get: function(){ return this._text; },
  set: function(v){ this._text = String(v); this._html = ''; this.children = []; this.first = null; }
});
Object.defineProperty(El.prototype, 'innerHTML', {
  get: function(){ return this._html; },
  set: function(v){ this._html = String(v); this._text = ''; this.children = []; this.first = parseFirst(this._html); }
});
Object.defineProperty(El.prototype, 'firstElementChild', {get: function(){ return this.first; }});
function parseFirst(html){
  var m = /^\s*<([a-zA-Z]+)([^>]*)>/.exec(html);
  if (!m) return null;
  var el = new El(m[1].toUpperCase()), re = /data-([a-z-]+)="([^"]*)"/g, a;
  while ((a = re.exec(m[2]))) el.dataset[a[1]] = el.dataset[a[1].replace(/-(\w)/g, function(_m, c){ return c.toUpperCase(); })] = a[2];      /* 진짜 이름(`lockWhy`)과 옛 시험이 읽는 이름 */
  return el;
}
function frag(live, asked, sent, stamp, block){
  return '<div class="sc-frag" data-stamp="' + (stamp || 's1') + '" data-block="' + (block || 'idle') +
         '" data-live="' + live + '" data-asked="' + (asked === 0 ? 0 : 1) +
         '" data-sent="' + (sent === undefined ? 1000000 : sent) + '"><div class="rows"></div></div>';
}
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){
  return new Promise(function(r){ setImmediate(r); }); }); }
function boot(src, opts){
  opts = opts || {};
  var W = {calls: [], timers: [], tid: 0, clock: 1000000};
  /* 뿌리 한 벌(뿌리·세션 고르기·본문·폼과 그 칸들) — 흐름 패널처럼 뿌리를 여럿 묶는 시험이 더 만든다 */
  function mk(iid, sid){
    var o = {root: new El('DIV'), sel: new El('SELECT'), body: new El('DIV'), form: new El('FORM'),
             ta: new El('TEXTAREA'), pick: new El('INPUT'), prev: new El('DIV'), err: new El('DIV'),
             btn: new El('BUTTON'), tok: new El('INPUT')};
    o.root.dataset.iid = iid; o.sel.value = sid; o.tok.value = 'tok'; o.btn._html = '보내기';
    o.root.sel = {'[name=sid]': o.sel, '.sc-body': o.body, 'form.sc-form': o.form};
    o.form.sel = {'textarea[name=text]': o.ta, 'input[type=file]': o.pick, '.sc-prev': o.prev,
                  '.sc-err': o.err, 'button[type=submit]': o.btn, 'input[name=token]': o.tok};
    return o;
  }
  var one = mk('7', opts.sid || SID);
  if (opts.phDock) { one.root.dataset.phDock = opts.phDock; one.ta.placeholder = '긴 안내'; }
  var root = one.root, sel = one.sel, body = one.body, form = one.form, ta = one.ta, pick = one.pick,
      prev = one.prev, err = one.err, btn = one.btn;
  var doc = {hidden: false, listeners: {},
    getElementById: function(id){ return id === 'sessionchat' && !opts.noRoot ? root : null; },
    addEventListener: El.prototype.addEventListener,
    removeEventListener: function(t, f){
      this.listeners[t] = (this.listeners[t] || []).filter(function(g){ return g !== f; }); },
    createElement: function(t){ return new El(t.toUpperCase()); },
    createTextNode: function(t){ return {text: t}; }};
  function fetch(url, o){
    return new Promise(function(res, rej){ W.calls.push({url: url, o: o || {}, res: res, rej: rej, done: false}); });
  }
  function st(fn, ms){ W.timers.push({id: ++W.tid, fn: fn, ms: ms, at: W.clock + ms, live: true}); return W.tid; }
  function ct(id){ W.timers.forEach(function(t){ if (t.id === id) t.live = false; }); }
  function FD(){ this.parts = []; }
  FD.prototype.append = function(k, v, n){ this.parts.push([k, n || v]); };
  var U = {createObjectURL: function(){ return 'blob:x'; }, revokeObjectURL: function(){}};
  function USP(x){ this.x = x; }
  /* 가짜 XMLHttpRequest — 대화 면 보내기(올리는 중 막대). 만든 차례로 `W.xhrs` 에 쌓이고, 시험이 `progress`·`respond`·`fail` 로
     끝을 낸다. `abort` 는 끊긴 표지만 단다(브라우저처럼 onload·onerror 는 안 부른다) */
  W.xhrs = [];
  function XHR(){ this.upload = {}; this.headers = {}; this.aborted = false; this.status = 0; this.responseText = ''; W.xhrs.push(this); }
  XHR.prototype.open = function(m, u){ this.method = m; this.url = u; };
  XHR.prototype.setRequestHeader = function(k, v){ this.headers[k] = v; };
  XHR.prototype.send = function(b){ this.body = b; };
  XHR.prototype.abort = function(){ this.aborted = true; if (this.onabort) this.onabort({}); };
  XHR.prototype.progress = function(loaded, total){
    if (this.upload.onprogress) this.upload.onprogress({loaded: loaded, total: total, lengthComputable: true}); };
  XHR.prototype.respond = function(status, text){ this.status = status; this.responseText = text; if (this.onload) this.onload({}); };
  XHR.prototype.fail = function(){ this.status = 0; if (this.onerror) this.onerror({}); };
  W.win = opts.win || {}; W.mk = mk;
  W.doc = doc; W.root = root; W.sel = sel; W.body = body; W.form = form; W.ta = ta;
  W.pick = pick; W.prev = prev; W.err = err; W.btn = btn;
  W.loads = function(){ return W.calls.filter(function(c){ return !c.o.method; }); };
  W.posts = function(){ return W.calls.filter(function(c){ return c.o.method === 'POST'; }); };
  W.lastLoad = function(){ var l = W.loads(); return l[l.length - 1]; };
  W.reply = function(c, status, text){
    c.done = true;
    c.res({ok: status >= 200 && status < 300, status: status,
           text: function(){ return Promise.resolve(text); },
           json: function(){ return Promise.resolve(JSON.parse(text)); }});
  };
  W.fail = function(c, msg){ c.done = true; c.rej(new Error(msg)); };
  W.armed = function(){ return W.timers.filter(function(t){ return t.live; }).map(function(t){ return t.ms; }); };
  W.fire = function(){ W.timers.filter(function(t){ return t.live; }).forEach(function(t){ t.live = false; t.fn(); }); };
  W.emit = function(el, type, ev){
    ev = ev || {}; ev.defaultPrevented = false;
    ev.preventDefault = function(){ ev.defaultPrevented = true; };
    (el.listeners[type] || []).forEach(function(f){ f(ev); });
    return ev;
  };
  W.tick = function(ms){ W.clock += ms; };           // 가짜 시계를 밀어 시간이 흐른 것처럼 한다
  W.show = function(hidden){ doc.hidden = hidden; W.emit(doc, 'visibilitychange'); };
  /* 가짜 시계 — Date.now() 는 W.clock, new Date(ms) 는 진짜 Date(시각 글을 만드는 초 세기용) */
  function D(ms){ return new globalThis.Date(ms === undefined ? W.clock : ms); }
  D.now = function(){ return W.clock; };
  new Function('document', 'fetch', 'setTimeout', 'clearTimeout', 'Date', 'FormData',
               'URL', 'URLSearchParams', 'window', 'XMLHttpRequest', src)(doc, fetch, st, ct, D, FD, U, USP, W.win, XHR);
  return W;
}
"""


def _run(scenario):
    """시나리오(async 함수 몸통, `w = boot(SRC)` 로 시작해 `return {...}`)를 돌린다."""
    return _node(f"var SRC = {json.dumps(SRC)};\n"
                 f"var SID = {json.dumps(sd.SID)}, SID2 = {json.dumps(sd.SID2)};\n"
                 + _HARNESS
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e);"
                   " process.exit(3); });")


def test_second_submit_while_sending_does_not_post_again():
    """최종 리뷰 I-5 (a) — 보내는 동안 버튼을 잠근다. 두 번째 제출(폼·Ctrl+Enter)은 fetch 를
    다시 부르지 않고, 답이 오면 잠금이 풀린다."""
    got = _run(r"""
      var w = boot(SRC), r = {};
      w.reply(w.lastLoad(), 200, frag(0, 1)); await flush();
      w.ta.value = '안녕';
      var ev = w.emit(w.form, 'submit');
      r.first = [w.posts().length, w.btn.disabled, ev.defaultPrevented];
      w.emit(w.form, 'submit');
      w.emit(w.ta, 'keydown', {key: 'Enter', ctrlKey: true});
      r.whilePending = w.posts().length;
      w.reply(w.posts()[0], 200, JSON.stringify({ok: true, mode: 'session', mid: 'm1', chat_id: 1}));
      await flush();
      r.after = [w.btn.disabled, w.btn.innerHTML];
      w.ta.value = '또';
      w.emit(w.ta, 'keydown', {key: 'Enter', ctrlKey: true});
      r.next = w.posts().length;
      return r;
    """)
    assert got["first"] == [1, True, True]
    assert got["whilePending"] == 1
    assert got["after"] == [False, "보내기"]
    assert got["next"] == 2


def test_reply_with_mid_clears_the_input_even_when_resume_failed():
    """최종 리뷰 I-5 (b) — 응답에 mid 가 있으면 우편은 들어갔다. 글과 미리보기를 비운다 —
    이어 깨우기만 실패한 502(mid 를 싣는다)도 같다(다시 보내면 중복이다). mid 가 없는 실패는
    쓰던 글과 이미지를 그대로 두고 사유를 보인다."""
    got = _run(r"""
      var w = boot(SRC), r = {};
      w.reply(w.lastLoad(), 200, frag(0, 1)); await flush();
      function stage(){
        w.ta.value = '글';
        w.pick.files = [{name: 'a.png', type: 'image/png'}, {name: 'b.heic', type: ''}];
        w.emit(w.pick, 'change');
      }
      stage();
      r.chips = w.prev.children.length;
      w.emit(w.form, 'submit');
      r.parts = w.posts()[0].o.body.parts.map(function(p){ return p[0] + '=' + p[1]; });
      w.reply(w.posts()[0], 400, JSON.stringify({error: '보낼 수 없다'})); await flush();
      r.kept = [w.ta.value, w.prev.children.length, w.err.textContent];
      var loads = w.loads().length;
      w.emit(w.form, 'submit');
      w.reply(w.posts()[1], 502, JSON.stringify({ok: false, mode: 'resume', mid: 'm2', chat_id: 2,
                                                  note: '이어 깨우기 실패 — 우편은 남는다'}));
      await flush();
      r.after502 = [w.ta.value, w.prev.children.length, w.err.textContent, w.loads().length - loads];
      stage();
      w.emit(w.form, 'submit');
      w.reply(w.posts()[2], 200, JSON.stringify({ok: true, mode: 'session', mid: 'm3', chat_id: 3}));
      await flush();
      r.after200 = [w.ta.value, w.prev.children.length, w.err.textContent];
      return r;
    """)
    assert got["chips"] == 2
    assert got["parts"] == ["token=tok", f"sid={sd.SID}", "text=글", "img=a.png", "img=b.heic"]
    assert got["kept"] == ["글", 2, "보낼 수 없다"]
    assert got["after502"] == ["", 0, "이어 깨우기 실패 — 우편은 남는다", 1]
    assert got["after200"] == ["", 0, ""]


def test_failed_load_retries_and_success_clears_only_its_own_message():
    """최종 리뷰 I-5 (c) — 조각 받기가 실패하면(HTTP 오류든 네트워크든) 5초 뒤 다시 받는다.
    다시 받아 성공하면 그 실패 문구만 지운다 — 보내기가 남긴 사유는 그대로 둔다."""
    got = _run(r"""
      var w = boot(SRC), r = {};
      w.reply(w.lastLoad(), 500, 'boom'); await flush();
      r.fail = [w.err.textContent, w.armed()];
      var n = w.loads().length;
      w.fire();
      r.retried = w.loads().length - n;
      w.reply(w.lastLoad(), 200, frag(0, 1)); await flush();
      r.cleared = [w.err.textContent, w.armed()];
      w.show(false);
      w.fail(w.lastLoad(), 'Failed to fetch'); await flush();
      r.net = [w.err.textContent, w.armed()];
      w.fire();
      w.reply(w.lastLoad(), 200, frag(0, 1)); await flush();
      w.ta.value = '안녕';
      w.emit(w.form, 'submit');
      w.reply(w.posts()[0], 400, JSON.stringify({error: '보낼 수 없다'})); await flush();
      w.show(false);
      w.reply(w.lastLoad(), 200, frag(0, 1)); await flush();
      r.sendKept = w.err.textContent;
      return r;
    """)
    assert got["fail"] == ["HTTP 500", [5000]]
    assert got["retried"] == 1
    assert got["cleared"] == ["", []]
    assert got["net"] == ["Failed to fetch", [5000]]
    assert got["sendKept"] == "보낼 수 없다"


def test_changed_fragment_is_looked_at_once_more_until_it_settles():
    """라이브 확인 4회차 실측(2026-09-26) — 세션이 우편을 받고 4초 만에 답을 끝냈다. 전달 뒤 첫 응답은
    도구 호출이라 data-awaiting 은 거기서 0 이 됐고, 세션 목록 캐시(8초)는 그 4초를 working 으로 한 번도
    못 봤다. 그래서 끝맺는 글 바로 앞의 조각에서 주기가 멈췄다. 지난번과 글자가 다른 조각은 표지가
    모두 0 이어도 5초 뒤 한 번 더 받고, 같은 조각이 오면 멈춘다. 처음 받은 조각과 세션을 바꾼 뒤의 첫
    조각은 견줄 앞 조각이 없어 「바뀜」이 아니다."""
    got = _run(r"""
      var w = boot(SRC), r = {};
      var quiet = function(txt){
        return frag(0, 1).replace('<div class="rows"></div>', '<div class="rows">' + txt + '</div>');
      };
      w.reply(w.lastLoad(), 200, quiet('도구 1회')); await flush();
      r.first = w.armed();
      w.show(false);                                     // 다시 받을 까닭 — 탭이 다시 보인다
      w.reply(w.lastLoad(), 200, quiet('도구 2회')); await flush();
      r.changed = w.armed();
      w.fire();
      w.reply(w.lastLoad(), 200, quiet('도구 2회 · 끝맺는 글')); await flush();
      r.stillChanging = w.armed();
      w.fire();
      w.reply(w.lastLoad(), 200, quiet('도구 2회 · 끝맺는 글')); await flush();
      r.settled = w.armed();
      w.sel.value = SID2; w.emit(w.sel, 'change');
      w.reply(w.lastLoad(), 200, quiet('다른 세션')); await flush();
      r.switched = w.armed();
      return r;
    """)
    assert got["first"] == []
    assert got["changed"] == [5000]
    assert got["stillChanging"] == [5000]
    assert got["settled"] == []
    assert got["switched"] == []


def test_live_fragment_polls_every_five_seconds_and_sends_its_stamp():
    r = _run("""
      var w = boot(SRC);
      w.reply(w.lastLoad(), 200, frag(1, 1, 1000000, 'a:1:idle')); await flush();
      var armed1 = w.armed().slice();
      w.fire(); await flush();
      return {armed1: armed1, url: w.lastLoad().url};
    """)
    assert r["armed1"] == [5000] and "stamp=a%3A1%3Aidle" in r["url"]


def test_not_modified_keeps_the_body():
    """304 는 오류가 아니다 — 본문도 stamp 도 그대로, 오류 줄도 비어 있고 5초 주기가 이어진다.
    304 분기가 없으면 catch 가 「HTTP 304」를 오류 줄에 적으므로 그 줄로 가른다."""
    r = _run("""
      var w = boot(SRC);
      w.reply(w.lastLoad(), 200, frag(1, 1, 1000000, 'a:1:idle')); await flush();
      w.body._html = w.body._html.replace('<div class="rows">', '<div class="rows" data-kept="1">');
      w.fire(); await flush();
      w.reply(w.lastLoad(), 304, ''); await flush();
      var out = {kept: w.body._html.indexOf('data-kept') > 0, armed: w.armed(), err: w.err.textContent};
      w.fire(); await flush();
      out.url = w.lastLoad().url;
      return out;
    """)
    assert r["kept"] is True and r["armed"] == [5000] and r["err"] == ""
    assert "stamp=a%3A1%3Aidle" in r["url"]


def test_idle_dead_fragment_stops_polling_unless_recently_sent():
    """보낸 지 120초 안이면 죽은 세션도 5초 주기를 잇는다. 같은 조각이 다시 와도(바뀜 아님) 이 창만으로
    돌고, 창 밖(200초)이면 같은 조각이 두 번 오는 순간 멈춘다."""
    r = _run("""
      var w = boot(SRC), o = {};
      w.reply(w.lastLoad(), 200, frag(0, 1, 30)); await flush();
      o.first = w.armed().slice();
      w.fire(); await flush();
      w.reply(w.lastLoad(), 200, frag(0, 1, 30)); await flush();
      o.sameInWindow = w.armed().slice();
      w.fire(); await flush();
      w.reply(w.lastLoad(), 200, frag(0, 1, 200)); await flush();
      o.differs = w.armed().slice();
      w.fire(); await flush();
      w.reply(w.lastLoad(), 200, frag(0, 1, 200)); await flush();
      o.outside = w.armed().slice();
      return o;
    """)
    assert r["first"] == [5000] and r["sameInWindow"] == [5000]
    assert r["differs"] == [5000] and r["outside"] == []


def test_send_window_closes_while_the_stamp_stays_the_same():
    """data-sent 는 그린 때의 값이다. 304 만 이어지는 동안에도 시간은 흐르니, 30초 전에 보냈던 죽은
    세션은 100초 뒤의 304 에서 130초가 되어 5초 주기를 멈춘다."""
    r = _run("""
      var w = boot(SRC), o = {};
      w.reply(w.lastLoad(), 200, frag(0, 1, 30)); await flush();
      o.first = w.armed().slice();
      w.tick(100000);
      w.fire(); await flush();
      w.reply(w.lastLoad(), 304, ''); await flush();
      o.after = w.armed().slice();
      return o;
    """)
    assert r["first"] == [5000] and r["after"] == []


def test_unasked_fragment_reloads_in_five_seconds():
    r = _run("""
      var w = boot(SRC);
      w.reply(w.lastLoad(), 200, frag(0, 0)); await flush();
      return {armed: w.armed()};
    """)
    assert r["armed"] == [5000]


def test_send_reloads_now_then_at_two_and_five_seconds():
    r = _run("""
      var w = boot(SRC);
      w.reply(w.lastLoad(), 200, frag(1, 1)); await flush();
      w.ta.value = '글';
      w.emit(w.form, 'submit');
      await flush();
      w.reply(w.posts()[0], 200, JSON.stringify({ok: true, mode: 'socket', mid: 'c12345678'})); await flush();
      var n1 = w.loads().length;
      w.reply(w.lastLoad(), 200, frag(1, 1, 1)); await flush();
      return {n1: n1, armed: w.armed(), cleared: w.ta.value === ''};
    """)
    assert r["n1"] == 2 and r["cleared"] and r["armed"] == [2000]


def test_bind_takes_any_number_of_roots_once_each():
    """이슈 #1181 — 흐름 패널은 /issues 가 미리 실은 스크립트의 `scBind` 로 뿌리를 묶는다. 뿌리마다 한 번만 묶이고
    (다시 불러도 다시 받지 않는다), 페이지에 `#sessionchat` 이 없으면 처음엔 아무것도 받지 않는다."""
    got = _run(r"""
      var w = boot(SRC, {noRoot: true}), r = {};
      r.boot = w.loads().length;
      var a = w.mk('8', SID), b = w.mk('9', SID2);
      w.win.scBind(a.root); w.win.scBind(a.root); w.win.scBind(b.root);
      r.loads = w.loads().map(function(c){ return c.url.split('?')[0]; });
      r.ready = [a.root.dataset.ready, b.root.dataset.ready];
      return r;
    """)
    assert got["boot"] == 0
    assert got["loads"] == ["/issues/8/sessionchat", "/issues/9/sessionchat"]
    assert got["ready"] == ["1", "1"]


def test_detached_root_stops_polling_and_drops_its_listener():
    """30초 갱신이 패널을 갈아 끼우면 옛 뿌리는 문서에서 떨어진다 — 그 뿌리는 5초 주기를 다시 걸지 않고 문서의
    visibilitychange 리스너도 걷는다(안 걷으면 패널을 바꿀 때마다 주기와 리스너가 하나씩 쌓인다)."""
    got = _run(r"""
      var w = boot(SRC, {noRoot: true}), r = {};
      var a = w.mk('8', SID);
      a.root.isConnected = true;
      w.win.scBind(a.root);
      w.reply(w.lastLoad(), 200, frag(1, 1)); await flush();
      r.armed = w.armed();
      r.listeners = (w.doc.listeners.visibilitychange || []).length;
      a.root.isConnected = false;
      var n = w.loads().length;
      w.fire(); await flush();
      r.after = [w.loads().length - n, w.armed().length, (w.doc.listeners.visibilitychange || []).length];
      return r;
    """)
    assert got["armed"] == [5000] and got["listeners"] == 1
    assert got["after"] == [0, 0, 0]


def test_pending_images_mark_the_root_unsent():
    """흐름 패널 30초 갱신 보호(flow.js dirty)가 보는 표식 — 이미지를 고르면 `data-unsent=1`, 지우면 빈 값."""
    got = _run(r"""
      var w = boot(SRC), r = {};
      w.pick.files = [{name: 'a.png', type: 'image/png'}];
      w.emit(w.pick, 'change');
      r.on = w.root.dataset.unsent;
      w.prev.children[0].children[1].onclick();
      r.off = w.root.dataset.unsent;
      return r;
    """)
    assert got == {"on": "1", "off": ""}


def test_dock_uses_the_short_placeholder_only_below_1180():
    """폰 붙박이 줄(이슈 #1181 리뷰) — 390 폭에서 긴 안내가 잘렸다. 뿌리에 data-ph-dock 이 있으면 1180px 미만
    (`(max-width:1179px)`, shell.css 와 같은 문턱)에서만 짧은 안내를 쓰고, 폭이 넘나들면 따라 바꾼다. data-ph-dock 이
    없는 뿌리(흐름 패널)는 늘 긴 안내다."""
    got = _run(r"""
      var mq = {matches: true, ls: [], addEventListener: function(t, f){ this.ls.push(f); }}, asked = [];
      var win = {matchMedia: function(q){ asked.push(q); return mq; }};
      var w = boot(SRC, {phDock: '세션에 보낼 글', win: win}), r = {};
      r.narrow = w.ta.placeholder;
      mq.matches = false; mq.ls.forEach(function(f){ f(); });
      r.wide = w.ta.placeholder;
      mq.matches = true; mq.ls.forEach(function(f){ f(); });
      r.back = w.ta.placeholder;
      r.asked = asked;
      var plain = boot(SRC, {win: win});
      r.plain = [plain.ta.placeholder === undefined, asked.filter(function(q){ return /width/.test(q); }).length];
      return r;
    """)
    assert got["narrow"] == "세션에 보낼 글" and got["wide"] == "긴 안내" and got["back"] == "세션에 보낼 글"
    assert [q for q in got["asked"] if "width" in q] == ["(max-width:1179px)"]      # 나머지 하나는 움직임 줄이기(이슈 #20026)
    assert got["plain"] == [True, 1]


# ── 이슈 #2112 판 1 — 열쇠 맞추기·기다리는 요청·초 세기 ──────────────────────────────

_TREE = r"""
function N(k, h, a){ a = a || {}; this.k = k; this.h = h; this.children = []; this.parent = null; this.open = !!a.open; }
N.prototype.getAttribute = function(x){ return x === 'data-k' ? this.k : x === 'data-h' ? this.h : null; };
N.prototype.remove = function(){ if (this.parent) { var c = this.parent.children; c.splice(c.indexOf(this), 1); this.parent = null; } };
N.prototype.insertBefore = function(n, at){ n.remove(); var i = at ? this.children.indexOf(at) : -1;
  this.children.splice(i < 0 ? this.children.length : i, 0, n); n.parent = this; return n; };
Object.defineProperty(N.prototype, 'firstChild', {get: function(){ return this.children[0] || null; }});
Object.defineProperty(N.prototype, 'nextSibling', {get: function(){ var c = this.parent.children; return c[c.indexOf(this) + 1] || null; }});
function tree(s){ var r = new N('root'); s.forEach(function(x){ r.insertBefore(new N(x[0], x[1], x[2]), null); }); return r; }
function keys(r){ return r.children.map(function(c){ return c.k + ':' + c.h + (c.open ? '+' : ''); }); }
"""


def test_merge_keeps_same_rows_replaces_changed_and_counts_new():
    r = _run(_TREE + """var w = boot(SRC), old = tree([['m:a','1'],['t:b','1'],['t:c','1']]), a = old.children[0];
      var n = w.win.scMerge(old, tree([['m:a','1'],['t:b','2'],['e:p','1']]));
      return {keys: keys(old), same: old.children[0] === a, added: n};""")
    assert r == {"keys": ["m:a:1", "t:b:2", "e:p:1"], "same": True, "added": 1}


def test_merge_carries_open_state():
    r = _run(_TREE + """var w = boot(SRC), old = tree([['u:p1','1',{open:true}]]);
      w.win.scMerge(old, tree([['u:p1','2']])); return {keys: keys(old)};""")
    assert r == {"keys": ["u:p1:2+"]}


_DIV = r"""
function D(k, h, cls){ var s = {}; (cls || []).forEach(function(c){ s[c] = 1; });
  this.k = k; this.h = h; this.children = []; this.parent = null; this.attrs = {};
  this.classList = {contains: function(c){ return !!s[c]; }, add: function(c){ s[c] = 1; }, remove: function(c){ delete s[c]; }};
  this.cls = function(){ return Object.keys(s).sort().join(' '); }; }
D.prototype = Object.create(N.prototype);
D.prototype.setAttribute = function(x, v){ this.attrs[x] = v; };
D.prototype.getAttribute = function(x){ return x === 'data-k' ? this.k : x === 'data-h' ? this.h : (x in this.attrs ? this.attrs[x] : null); };
function divs(s){ var r = new N('root'); s.forEach(function(x){ r.insertBefore(new D(x[0], x[1], x[2]), null); }); return r; }
"""


def test_merge_carries_tool_row_open_class_onto_the_new_node():
    """I4 J7 — 펼쳐 둔 도구 줄은 결과가 와 지문이 바뀌어도(노드가 갈려도) 펼친 채다(`.open`·`aria-expanded`, 반목표
    「1초 갱신이 펼친 줄을 지우지 않는다」). 접힌 줄은 접힌 채다. 도구 줄은 `div` 라 `open` 속성이 없다."""
    r = _run(_TREE + _DIV + """var w = boot(SRC);
      var old = divs([['t:a','1',['ln','tool','run','open']], ['t:b','1',['ln','tool','run']]]);
      w.win.scMerge(old, divs([['t:a','2',['ln','tool']], ['t:b','2',['ln','tool']]]));
      return old.children.map(function(c){ return [c.k, c.h, c.cls(), c.getAttribute('aria-expanded')]; });""")
    assert r == [["t:a", "2", "ln open tool", "true"], ["t:b", "2", "ln tool", "false"]]


def test_merge_survives_duplicate_keys():
    r = _run(_TREE + """var w = boot(SRC), old = tree([['x','1'],['x','1'],['y','1']]);
      w.win.scMerge(old, tree([['x','1'],['x','1'],['y','1']])); return {keys: keys(old)};""")
    assert r == {"keys": ["x:1", "x:1", "y:1"]}


def test_wait_fragment_reissues_at_once_and_hidden_tab_aborts():
    r = _run("""var aborted = 0, w = boot(SRC, {win: {AbortController: function(){ this.signal = {};
        this.abort = function(){ aborted++; }; }}});
      w.reply(w.lastLoad(), 200, frag(1, 1, undefined, 's1').replace('data-live', 'data-wait="1" data-live'));
      await flush(); var u1 = w.lastLoad().url; w.reply(w.lastLoad(), 304, ''); await flush();
      var u2 = w.lastLoad().url; w.show(true);
      return {u1: u1, u2: u2, aborted: aborted, polls: w.armed().filter(function(ms){ return ms === 5000; }).length};""")
    assert r["u1"].endswith("&wait=1") and "stamp=s1" in r["u1"] and r["u2"].endswith("&wait=1")
    assert r["aborted"] == 1 and r["polls"] == 0


_WAITING = r"""
  var aborted = 0, w = boot(SRC, {win: {AbortController: function(){ this.signal = {};
    this.abort = function(){ aborted++; }; }}});
  var waitFrag = function(stamp, wait){
    return frag(1, 1, undefined, stamp).replace('data-live', 'data-wait="' + (wait === undefined ? 1 : wait) + '" data-live');
  };
"""


def test_failed_wait_polls_once_in_five_seconds_then_waits_again():
    """기다리는 요청이 실패하면 기다리지 않고 5초 뒤 폴링 한 번, 그 답이 `data-wait="1"` 이면 다시 기다린다.
    자리가 없어 `data-wait="0"` 으로 온 조각(상한 넘김·팀 모드)은 5초 폴링으로 내려간다."""
    r = _run(_WAITING + r"""
      var o = {};
      w.reply(w.lastLoad(), 200, waitFrag('s1')); await flush();
      w.fail(w.lastLoad(), 'Failed to fetch'); await flush();
      o.failed = w.armed();
      w.fire(); await flush();
      o.retry = w.lastLoad().url;
      w.reply(w.lastLoad(), 200, waitFrag('s2')); await flush();
      o.back = w.lastLoad().url;
      w.reply(w.lastLoad(), 200, waitFrag('s3', 0)); await flush();
      o.full = [w.lastLoad().url, w.armed()];
      return o;
    """)
    assert r["failed"] == [5000]
    assert "wait=1" not in r["retry"] and "stamp=s1" in r["retry"]
    assert r["back"].endswith("&wait=1") and "stamp=s2" in r["back"]
    assert r["full"][0] == r["back"] and r["full"][1] == [5000]


def test_send_while_waiting_aborts_and_waits_again_at_once():
    """보낸 뒤(mid) 기다리는 중이면 그 요청을 끊고 곧바로 다시 건다 — 2초·5초 폴링 계획은 쓰지 않는다."""
    r = _run(_WAITING + r"""
      w.reply(w.lastLoad(), 200, waitFrag('s1')); await flush();
      var n = w.loads().length;
      w.ta.value = '글'; w.emit(w.form, 'submit');
      w.reply(w.posts()[0], 200, JSON.stringify({ok: true, mode: 'socket', mid: 'c1'})); await flush();
      return {aborted: aborted, more: w.loads().length - n, url: w.lastLoad().url, armed: w.armed()};
    """)
    assert r["aborted"] == 1 and r["more"] == 1 and r["url"].endswith("&wait=1")
    assert r["armed"] == [25000]                                            # 걸린 요청의 시간 제한 하나뿐(이슈 #20026)


def test_goto_session_switches_the_select_and_loads_that_session_at_once():
    """R19 — 머리의 다른 세션 줄 [그 세션 보기](`data-act="goto-session"`, `data-sid`)는 고르기 상자를 그 세션으로 바꾸고
    기다리던 요청을 끊고 그 세션 조각을 곧바로 받는다(stamp 없이)."""
    r = _run(_WAITING + r"""
      w.reply(w.lastLoad(), 200, waitFrag('s1')); await flush();
      var btn = {getAttribute: function(a){ return {'data-act': 'goto-session', 'data-sid': SID2}[a] || null; }};
      var ev = w.emit(w.root, 'click', {target: {closest: function(){ return btn; }}});
      return {sel: w.sel.value, aborted: aborted, url: w.lastLoad().url, prevented: ev.defaultPrevented};
    """)
    assert r["sel"] == sd.SID2 and r["aborted"] == 1
    assert r["url"] == f"/issues/7/sessionchat?sid={sd.SID2}"


def test_ticks_count_once_right_after_a_draw():
    """R20 — 서버는 초 칸을 빈 채로 보내고 시작 시각만 `data-t0` 로 준다. JS 가 그리자마자 한 번 세고(칸이 비어
    보이지 않게) 그 뒤 1초마다 센다. 떨어진 뿌리의 주기는 걷는다."""
    r = _run(r"""
      var ivs = [], cleared = [];
      var win = {setInterval: function(f, ms){ ivs.push({f: f, ms: ms}); return ivs.length; },
                 clearInterval: function(id){ cleared.push(id); }};
      var w = boot(SRC, {win: win, noRoot: true}), a = w.mk('8', SID);
      var t0 = String(w.clock - 3000), up = {t: '', getAttribute: function(x){ return {'data-t0': t0, 'data-tk': 'up'}[x]; }};
      Object.defineProperty(up, 'textContent', {get: function(){ return this.t; }, set: function(v){ this.t = v; }});
      a.root.querySelectorAll = function(s){ return s === '[data-tk]' ? [up] : []; };
      a.root.isConnected = true;
      w.win.scBind(a.root);
      var o = {before: up.t};
      w.reply(w.lastLoad(), 200, frag(1, 1)); await flush();
      o.drawn = up.t;
      w.tick(22000); ivs[0].f();
      o.later = up.t;
      a.root.isConnected = false; ivs[0].f();
      o.iv = ivs.map(function(x){ return x.ms; }); o.cleared = cleared;
      return o;
    """)
    assert r == {"before": "", "drawn": "3.0초", "later": "25초", "iv": [1000], "cleared": [1]}


def test_head_due_counts_right_after_a_draw_without_a_card():
    """R20b — 머리의 다른 세션 줄 마감(`data-tk="due"`, 카드 밖)도 그리자마자 센다. 남았으면 「마감까지 <b>N분</b>」, 지나면
    「<b>마감 지남</b> · HH:MM」 + 그 칸에 `late`. 둘레에 카드(`.cq`)가 없어도 넘어지지 않는다."""
    r = _run(r"""
      var w = boot(SRC, {noRoot: true}), a = w.mk('8', SID), o = {};
      function due(t0){
        var cls = {};
        return {innerHTML: '', classList: {add: function(c){ cls[c] = 1; }, contains: function(c){ return !!cls[c]; }},
                closest: function(){ return null; },
                getAttribute: function(x){ return {'data-t0': String(t0), 'data-tk': 'due'}[x]; }};
      }
      var soon = due(w.clock + 28 * 60000 + 500), past = due(w.clock - 1000);
      a.root.querySelectorAll = function(s){ return s === '[data-tk]' ? [soon, past] : []; };
      w.win.scBind(a.root);
      w.reply(w.lastLoad(), 200, frag(1, 1)); await flush();
      var d = new Date(w.clock - 1000), z = function(n){ return (n < 10 ? '0' : '') + n; };
      return {soon: soon.innerHTML, past: past.innerHTML, late: [soon.classList.contains('late'), past.classList.contains('late')],
              hm: z(d.getHours()) + ':' + z(d.getMinutes())};
    """)
    assert r["soon"] == "마감까지 <b>28분</b>"
    assert r["past"] == f"<b>마감 지남</b> · {r['hm']}" and r["late"] == [False, True]


# ── 리뷰 Important 1·2(Task 10) — 카드 상태가 다른 카드로 새지 않고, 맨 아래로 내리면 표지가 걷힌다 ──────────

_MINI = r"""
/* 작은 가짜 DOM — 단순 선택자(태그·.클래스·[속성]·[속성=값]) 하나만 맞춘다 */
function E(tag, at, kids){
  this.tagName = tag.toUpperCase(); this.at = at || {}; this.children = []; this.parent = null; this.hidden = !!this.at.hidden;
  if (tag === 'details') this.open = false;
  var self = this;
  this.classList = {contains: function(c){ return (' ' + (self.at['class'] || '') + ' ').indexOf(' ' + c + ' ') >= 0; },
                    add: function(){}, remove: function(){}};
  (kids || []).forEach(function(k){ self.insertBefore(k, null); });
}
E.prototype.getAttribute = function(x){ return x in this.at ? String(this.at[x]) : null; };
E.prototype.setAttribute = function(x, v){ this.at[x] = String(v); };
E.prototype.remove = function(){ if (this.parent) { var c = this.parent.children; c.splice(c.indexOf(this), 1); this.parent = null; } };
E.prototype.insertBefore = function(n, at){ n.remove(); var i = at ? this.children.indexOf(at) : -1;
  this.children.splice(i < 0 ? this.children.length : i, 0, n); n.parent = this; return n; };
Object.defineProperty(E.prototype, 'firstChild', {get: function(){ return this.children[0] || null; }});
Object.defineProperty(E.prototype, 'nextSibling', {get: function(){ var c = this.parent.children; return c[c.indexOf(this) + 1] || null; }});
E.prototype.matches = function(s){
  var m = /^([a-z]*)((?:\.[\w-]+|\[[\w-]+(?:=(?:"[^"]*"|[^\]]*))?\])*)$/.exec(s), el = this;
  if (!m) throw new Error('선택자: ' + s);
  if (m[1] && el.tagName !== m[1].toUpperCase()) return false;
  var re = /\.([\w-]+)|\[([\w-]+)(?:=(?:"([^"]*)"|([^\]]*)))?\]/g, p;
  while ((p = re.exec(m[2]))) {
    if (p[1] && !el.classList.contains(p[1])) return false;
    if (p[2]) { var v = el.getAttribute(p[2]), want = p[3] !== undefined ? p[3] : p[4];
      if (v === null || (want !== undefined && v !== want)) return false; }
  }
  return true;
};
E.prototype.querySelectorAll = function(s){
  var out = [];
  (function walk(n){ n.children.forEach(function(c){ if (c.matches(s)) out.push(c); walk(c); }); })(this);
  return out;
};
E.prototype.querySelector = function(s){ return this.querySelectorAll(s)[0] || null; };
function card(tid, h, qi){
  function tab(i){ return new E('button', {role: 'tab', 'data-qi': i, 'aria-selected': i === qi ? 'true' : 'false'}); }
  function pane(i){ return new E('div', {'class': 'qpane', 'data-qi': i, hidden: i !== qi}); }
  return new E('div', {'class': 'sc-mid', 'data-k': 'mid', 'data-h': h}, [
    new E('div', {'class': 'cq', 'data-tid': tid}, [tab('0'), tab('1'), pane('0'), pane('1')])]);
}
function seen(root){ var c = root.children[0]; return [c.querySelector('[role=tab][aria-selected=true]').getAttribute('data-qi'),
  c.querySelectorAll('.qpane').map(function(p){ return p.hidden; })]; }
"""


def test_carry_moves_the_seen_question_only_within_the_same_card():
    """리뷰 Important 1 — 지금 줄 자리의 열쇠는 늘 `mid` 라 다른 카드(다른 세션·새 질문)로 바뀌어도 carry 가 불린다. 보는
    물음(과 카드 안 스크롤)은 같은 카드(`.cq[data-tid]`)일 때만 옮긴다 — 다른 카드가 둘째 물음으로 열리면 첫 물음을 놓친다."""
    r = _run(_MINI + r"""
      var w = boot(SRC), o = {};
      var a = new E('div', {}, [card('c:t1', 'h1', '1')]);
      w.win.scMerge(a, new E('div', {}, [card('c:t1', 'h2', '0')]));
      o.same = seen(a);
      var b = new E('div', {}, [card('c:t1', 'h1', '1')]);
      w.win.scMerge(b, new E('div', {}, [card('c:t2', 'h3', '0')]));
      o.other = seen(b);
      return o;
    """)
    assert r == {"same": ["1", [True, False]], "other": ["0", [False, True]]}


def test_switching_session_clears_the_head_and_card_slots():
    """리뷰 Important 1 — 세션을 바꾸면 옛 세션의 머리 칸과 지금 줄 자리를 걷고 「불러오는 중」을 둔다. 새 세션 첫 조각이
    옛 세션 카드와 맞춰지지(상태가 옮겨지지) 않는다."""
    r = _run(r"""
      var w = boot(SRC, {noRoot: true}), a = w.mk('8', SID), head = new El('SPAN'), mid = new El('DIV');
      head._html = '<div class="sc-headx">옛</div>'; mid._html = '<div class="sc-mid">옛 카드</div>';
      a.root.sel['.sc-headslot'] = head; a.root.sel['.sc-midslot'] = mid;
      w.win.scBind(a.root);
      w.reply(w.lastLoad(), 200, frag(1, 1)); await flush();
      a.sel.value = SID2; w.emit(a.sel, 'change');
      return {head: head._html + head._text, mid: mid._html.indexOf('data-kind="loading"') > 0, url: w.lastLoad().url};
    """)
    assert r == {"head": "", "mid": True, "url": f"/issues/8/sessionchat?sid={sd.SID2}"}


def test_scrolling_back_to_the_end_clears_the_scrolled_mark_and_the_chip():
    """리뷰 Important 2 — 위로 올려 둔 동안 단 `data-scrolled="1"` 과 「새 줄」 칩은 손으로 맨 아래까지 내리면 걷힌다.
    안 걷으면 쉬는 세션(304 만 옴)이나 끝난 세션(다시 안 받음)에서 흐름 패널 30초 갱신이 영영 멈춘다."""
    r = _run(r"""
      var w = boot(SRC, {noRoot: true}), a = w.mk('8', SID), dock = new El('DIV'), chip = new El('BUTTON'), o = {};
      var bottom = 2000;
      a.body.getBoundingClientRect = function(){ return {top: 100, bottom: bottom, height: bottom - 100}; };
      dock.getBoundingClientRect = function(){ return {top: 700, bottom: 800, height: 100}; };
      chip.hidden = true;
      a.root.sel['.sc-dockwrap'] = dock; a.root.sel['.sc-newc'] = chip; a.body.sel['.sc-log'] = {};
      w.doc.scrollingElement = {scrollTop: 0};
      w.win.innerHeight = 800;
      w.win.scBind(a.root);
      w.reply(w.lastLoad(), 200, frag(1, 1, undefined, 's1')); await flush();
      w.fire(); w.reply(w.lastLoad(), 200, frag(1, 1, undefined, 's2')); await flush();
      chip.hidden = false;                                  // 새 줄이 왔다는 칩
      o.up = [a.root.dataset.scrolled, chip.hidden];
      w.emit(w.doc, 'scroll'); o.stillUp = [a.root.dataset.scrolled, chip.hidden];
      bottom = 720;                                         // 손으로 끝까지 내렸다(붙박이 위 끝 + 20px)
      w.emit(w.doc, 'scroll'); o.end = [a.root.dataset.scrolled === undefined, chip.hidden];
      return o;
    """)
    assert r == {"up": ["1", False], "stillUp": ["1", False], "end": [True, True]}


# ── 판 1 미룬 Minor(판 2 Task 1b) — 패널 자리 옮기기·새 꼴 판별·첫 조각 실패·모델 줄 자리 ──────────────────

_PAINT = _MINI + r"""
/* 조각을 풀어 보는 가짜 — `<태그 속성="값" 불리언>` 덩이와 그 사이 글을 읽는다(글은 차례대로 `seq` 에, 엔티티는 푼다 —
   브라우저처럼). 빈 요소(input·br·img)는 닫는 태그가 없다. `template.content` 와 본문·자리가 이 가짜 노드를 쓴다 */
function unent(s){ return s.replace(/&(quot|amp|lt|gt|#39);/g, function(_, e){ return {quot: '"', amp: '&', lt: '<', gt: '>', '#39': "'"}[e]; }); }
function parseHtml(html){
  var top = new E('div', {}), stack = [top], re = /<(\/?)([a-zA-Z0-9]+)([^>]*)>/g, m, last = 0;
  top.seq = [];
  while ((m = re.exec(html))) {
    var cur = stack[stack.length - 1], txt = html.slice(last, m.index);
    if (txt) cur.seq.push(unent(txt));
    last = re.lastIndex;
    if (m[1]) { stack.pop(); continue; }
    var at = {}, ar = /([\w-]+)(?:="([^"]*)")?/g, a;
    while ((a = ar.exec(m[3]))) at[a[1]] = a[2] === undefined ? '' : unent(a[2]);
    var el = new E(m[2], at);
    el.seq = []; el.hidden = 'hidden' in at; el.disabled = 'disabled' in at;
    if (el.tagName === 'INPUT') { el.name = at.name || ''; el.value = at.value || ''; el.type = at.type || 'text'; el.checked = 'checked' in at; }
    cur.insertBefore(el, null); cur.seq.push(el);
    if (!/^(input|br|img|hr)$/i.test(m[2])) stack.push(el);
  }
  if (html.slice(last)) stack[stack.length - 1].seq.push(unent(html.slice(last)));
  return top;
}
Object.defineProperty(E.prototype, 'firstElementChild', {get: function(){ return this.children[0] || null; }});
Object.defineProperty(E.prototype, 'attributes', {get: function(){
  var s = this; return Object.keys(s.at).map(function(k){ return {name: k, value: s.at[k]}; }); }});
Object.defineProperty(E.prototype, 'dataset', {get: function(){
  var s = this, o = {}; Object.keys(s.at).forEach(function(k){ if (k.indexOf('data-') === 0) o[k.slice(5)] = s.at[k]; }); return o; }});
/* 글 — 풀어 둔 차례(`seq`)대로. 그 뒤에 들어온 아이는 맨 앞에 넣었으면 앞에, 아니면 끝에 */
Object.defineProperty(E.prototype, 'textContent', {get: function(){
    var s = this, seq = s.seq || [], out = '';
    seq.forEach(function(x){ out += typeof x === 'string' ? x : (x.parent === s ? x.textContent : ''); });
    s.children.forEach(function(c, i){ if (seq.indexOf(c) < 0) out = i ? out + c.textContent : c.textContent + out; });
    return out; },
  set: function(v){ this.children.slice().forEach(function(c){ c.remove(); }); this.seq = v === '' ? [] : [String(v)]; }});
Object.defineProperty(E.prototype, 'innerHTML', {set: function(h){
  var s = this, top = parseHtml(h); s.children.slice().forEach(function(c){ c.remove(); });
  top.children.slice().forEach(function(c){ s.insertBefore(c, null); }); s.seq = top.seq; }});
E.prototype.appendChild = function(n){ return this.insertBefore(n, null); };
E.prototype.closest = function(s){
  var parts = s.split(',').map(function(x){ return x.trim(); });
  for (var n = this; n && n.matches; n = n.parent) if (parts.some(function(p){ return n.matches(p); })) return n;
  return null;
};
function slotOf(cls){ return new E('div', {'class': cls}); }
/* 조각 한 장 — 머리 칸·기록·지금 줄·모델 줄 */
function pane(mid, sub, stamp){
  return '<div class="sc-frag" data-stamp="' + (stamp || 's1') + '" data-block="idle" data-live="1" data-asked="1" data-sent="1000000"'
    + ' data-wait="0"><div class="sc-headx" data-k="head" data-h="H"></div><div class="sc-log" role="log"></div>'
    + '<div class="sc-mid" data-k="mid" data-h="' + mid + '"></div><div class="sc-subx" data-k="sub" data-h="' + sub + '"></div></div>';
}
/* 뿌리를 가짜 자리·본문과 함께 묶는다 */
function paneBoot(){
  var w = boot(SRC, {noRoot: true}), a = w.mk('8', SID);
  var head = slotOf('sc-headslot'), mid = slotOf('sc-midslot'), subs = slotOf('sc-subslot'), body = slotOf('sc-body');
  a.root.sel['.sc-headslot'] = head; a.root.sel['.sc-midslot'] = mid; a.root.sel['.sc-subslot'] = subs; a.root.sel['.sc-body'] = body;
  w.doc.createElement = function(t){
    if (t !== 'template') return new El(t.toUpperCase());
    var tp = {content: new E('div', {})};            // 진짜 template 처럼 content 가 처음부터 있다
    Object.defineProperty(tp, 'innerHTML', {set: function(h){ tp.content.innerHTML = h; }}); return tp;
  };
  w.win.scBind(a.root);
  return {w: w, a: a, head: head, mid: mid, subs: subs, body: body};
}
async function draw(p, html, again){
  var w = p.w;
  if (again) w.fire();
  w.reply(w.lastLoad(), 200, html); await flush();
}
"""


def test_wait_off_fragment_never_sends_wait():
    """변이 J11 — `data-wait="0"`(상한 넘김·팀 모드·산 행 없음)으로 온 조각 뒤에는 다음 `load` 의 url 에 `wait=1` 이 없다."""
    r = _run(_WAITING + r"""
      w.reply(w.lastLoad(), 200, waitFrag('s1')); await flush();
      var on = w.lastLoad().url;
      w.reply(w.lastLoad(), 200, waitFrag('s2', 0)); await flush();
      w.fire();
      return {on: on, off: w.lastLoad().url, n: w.loads().length};
    """)
    assert r["on"].endswith("&wait=1") and r["n"] == 3
    assert "wait=1" not in r["off"] and "stamp=s2" in r["off"]


def test_slot_keeps_the_node_when_the_hash_is_the_same():
    """변이 J13 — 같은 열쇠·같은 지문의 `.sc-mid` 를 두 번 그리면 자리의 노드가 그대로다(초점·스크린리더 알림이 안 흔들린다).
    지문이 다르면 새 노드로 바뀐다."""
    r = _run(_PAINT + r"""
      var p = paneBoot(), o = {};
      await draw(p, pane('M1', 'S1', 's1'));
      var first = p.mid.firstElementChild;
      await draw(p, pane('M1', 'S1', 's2'), true);
      o.same = p.mid.firstElementChild === first;
      await draw(p, pane('M2', 'S1', 's3'), true);
      o.changed = [p.mid.firstElementChild !== first, p.mid.firstElementChild.getAttribute('data-h')];
      o.one = p.mid.children.length;
      return o;
    """)
    assert r == {"same": True, "changed": [True, "M2"], "one": 1}


def test_sub_line_lives_in_its_own_slot():
    """모델 줄(`.sc-subx`)만 지문이 바뀐 두 조각 — `.sc-midslot` 노드는 그대로이고 `.sc-subslot` 만 바뀐다. 첫 조각은 둘 다
    자리에 들어가 있다(본문에는 남지 않는다)."""
    r = _run(_PAINT + r"""
      var p = paneBoot(), o = {};
      await draw(p, pane('M1', 'S1', 's1'));
      var mid = p.mid.firstElementChild, sub = p.subs.firstElementChild;
      o.placed = [!!mid && mid.getAttribute('data-k'), !!sub && sub.getAttribute('data-k')];
      o.left = p.body.querySelectorAll('[data-k=sub]').length + p.body.querySelectorAll('[data-k=mid]').length;
      await draw(p, pane('M1', 'S2', 's2'), true);
      o.mid = p.mid.firstElementChild === mid;
      o.sub = [p.subs.firstElementChild !== sub, p.subs.firstElementChild.getAttribute('data-h'), p.subs.children.length];
      return o;
    """)
    assert r == {"placed": ["mid", "sub"], "left": 0, "mid": True, "sub": [True, "S2", 1]}


def test_due_tick_marks_the_card_late():
    """변이 J17 — 마감(`data-tk="due"`)이 지난 칸이 든 `.cq` 에 1초 틱이 `late` 를 단다(카드 둘레가 마감 지남을 안다)."""
    r = _run(r"""
      var ivs = [], win = {setInterval: function(f, ms){ ivs.push(f); return ivs.length; }, clearInterval: function(){}};
      var w = boot(SRC, {win: win, noRoot: true}), a = w.mk('8', SID), cls = {}, due = {};
      var t0 = w.clock + 5000;
      var card = {classList: {add: function(c){ cls[c] = 1; }, contains: function(c){ return !!cls[c]; }}};
      var el = {innerHTML: '', classList: {add: function(c){ due[c] = 1; }},
                closest: function(s){ return s === '.cq' ? card : null; },
                getAttribute: function(x){ return {'data-t0': String(t0), 'data-tk': 'due'}[x]; }};
      a.root.querySelectorAll = function(s){ return s === '[data-tk]' ? [el] : []; };
      w.win.scBind(a.root);
      w.reply(w.lastLoad(), 200, frag(1, 1)); await flush();
      var o = {before: [!!cls.late, !!due.late, el.innerHTML]};
      w.tick(6000); ivs[0]();
      o.after = [!!cls.late, !!due.late, el.innerHTML.indexOf('마감 지남') >= 0];
      return o;
    """)
    assert r == {"before": [False, False, "마감까지 <b>5초</b>"], "after": [True, True, True]}


def test_first_fragment_failure_after_switch_shows_off_line():
    """세션을 바꾼 뒤 첫 조각이 실패하면(그린 기록이 없다) 지금 줄 자리가 「불러오는 중」에 머물지 않고 「상태 모름」이 된다.
    다시 닿으면 걷혀 옛 노드가 돌아온다."""
    r = _run(r"""
      var w = boot(SRC, {noRoot: true}), a = w.mk('8', SID), mid = new El('DIV'), o = {};
      a.root.sel['.sc-midslot'] = mid;
      w.win.scBind(a.root);
      w.reply(w.lastLoad(), 200, frag(1, 1)); await flush();
      a.sel.value = SID2; w.emit(a.sel, 'change');
      o.loading = mid._html.indexOf('data-kind="loading"') > 0;
      w.reply(w.lastLoad(), 500, 'boom'); await flush();
      o.off = mid.firstElementChild && mid.firstElementChild.dataset.kind;
      o.err = a.err.textContent;
      w.fire(); w.reply(w.lastLoad(), 200, frag(1, 1)); await flush();
      o.back = mid.children[0] && mid.children[0].dataset.kind;
      return o;
    """)
    assert r["loading"] is True and r["off"] == "unknown" and "HTTP 500" in r["err"]
    assert r["back"] == "loading"                       # 걷힌 자리는 옛 노드(불러오는 중) — 다음 조각이 자리를 바꾼다


def test_new_form_is_told_by_parsing_not_by_the_attribute_text():
    """새 꼴(`.sc-log` 가 든 조각)은 글자 모양이 아니라 풀어 본 뒤 `.sc-log` 가 있는가로 가른다 — 클래스가 하나 더 붙어도 합쳐 넣고
    (조각 노드가 그대로), `.sc-log` 없는 옛 꼴은 통째로 갈아 끼운다."""
    r = _run(_PAINT + r"""
      var p = paneBoot(), o = {};
      await draw(p, pane('M1', 'S1', 's1'));
      var fr = p.body.children[0];
      await draw(p, pane('M1', 'S1', 's2').replace('class="sc-log"', 'class="sc-log x"'), true);
      o.reordered = [p.body.children[0] === fr, fr.getAttribute('data-stamp')];
      await draw(p, '<div class="sc-frag" data-stamp="s3"><div class="rows"></div></div>', true);
      o.old = [p.body.children[0] !== fr, p.body.children[0].getAttribute('data-stamp')];
      return o;
    """)
    assert r == {"reordered": [True, "s2"], "old": [True, "s3"]}


# ── 이슈 #2112 판 2 Task 10 — 조작: 멈춤·끄기 확인·카드 답·다시 보내기·거두기·알림 줄·작성칸 접기 ─────────────────────

_OPS = _PAINT + r"""
/* 패널 한 벌 — 붙박이 자리 넷(알림 줄·확인 칸·지금 줄·모델 줄)과 접힌 작성칸 단추 */
function opsBoot(){
  var w = boot(SRC, {noRoot: true}), a = w.mk('8', SID), s = {};
  ['sc-headslot', 'sc-midslot', 'sc-subslot', 'sc-body', 'sc-noteslot', 'sc-confirmslot'].forEach(function(c){
    s[c] = slotOf(c); a.root.sel['.' + c] = s[c]; });
  var unfold = new E('button', {'class': 'sc-unfold', 'data-act': 'unfold'});
  unfold.hidden = true; a.root.sel['.sc-unfold'] = unfold;
  w.doc.createElement = function(t){
    if (t !== 'template') { var e = new E(t, {}); e.style = {}; return e; }
    var tp = {content: new E('div', {})};
    Object.defineProperty(tp, 'innerHTML', {set: function(h){ tp.content.innerHTML = h; }}); return tp;
  };
  w.win.scBind(a.root);
  return {w: w, a: a, mid: s['sc-midslot'], subs: s['sc-subslot'], body: s['sc-body'], note: s['sc-noteslot'],
          conf: s['sc-confirmslot'], unfold: unfold};
}
function fr(o){
  o = o || {};
  return '<div class="sc-frag" data-stamp="' + (o.stamp || 'busy|1') + '" data-block="' + (o.block || 'busy') + '" data-live="1"'
    + ' data-asked="1" data-sent="1000000" data-wait="0"><div class="sc-headx" data-k="head" data-h="H"></div>'
    + '<div class="sc-log" role="log">' + (o.log || '') + '</div><div class="sc-mid" data-k="mid" data-h="' + (o.h || 'M1') + '">'
    + (o.mid || '') + '</div><div class="sc-subx" data-k="sub" data-h="' + (o.sub || 'S') + '">' + (o.subText || '') + '</div></div>';
}
/* 다음 조각을 그린다 — 걸린 요청이 없으면(이미 답한 뒤 주기를 기다리는 중) 주기를 당겨 요청을 내고 답한다 */
async function show(p, html){ if (p.w.lastLoad().done) p.w.fire(); p.w.reply(p.w.lastLoad(), 200, html); await flush(); }
function click(p, el){ if (!el) throw new Error('누를 것이 없다'); return p.w.emit(p.a.root, 'click', {target: el}); }
function form(c){
  var o = {};
  String(c.o.body).split('&').forEach(function(kv){ var i = kv.indexOf('=');
    o[decodeURIComponent(kv.slice(0, i))] = decodeURIComponent(kv.slice(i + 1)); });
  return o;
}
var BUSY = '<div class="now" data-kind="busy"><span class="acts"><button class="btn" type="button" data-act="stop">멈춤</button></span></div>';
var STOPPING = '<div class="now" data-kind="busy"><span class="acts"><button class="btn" type="button" data-act="unstop">멈춤 취소</button>'
  + '<button class="btn risk" type="button" data-act="kill">세션 끄기</button></span></div>';
function killdata(unread, gate){
  return '<span class="sc-killdata" hidden data-unread="' + JSON.stringify(unread).replace(/"/g, '&quot;') + '" data-tool="Bash"'
    + ' data-gate="' + (gate === undefined ? 1 : gate) + '"></span>';
}
/* 질문 카드(서버 `_card_html` 꼴) — qs: [{multi, labels}], act: 답 단추 */
function card(tid, qs, act){
  var many = qs.length > 1, h = '<div class="cq" data-tid="c:' + tid + '" role="group"><div class="cq-head">';
  if (many) h += '<div class="qtabs" role="tablist">' + qs.map(function(x, i){
    return '<button class="qt" type="button" role="tab" data-act="qgo" data-qi="' + i + '" aria-selected="' + (i ? 'false' : 'true')
      + '"><span>' + (i + 1) + '. H' + i + '</span></button>'; }).join('') + '</div>';
  h += '</div>';
  qs.forEach(function(x, i){
    var typ = x.multi ? 'checkbox' : 'radio', nm = 'name="cq-' + tid + '-' + i + '" data-q="' + i + '"';
    h += '<div class="qpane" data-qi="' + i + '"' + (many && i ? ' hidden' : '') + '>';
    x.labels.forEach(function(l){ h += '<label class="opt"><input type="' + typ + '" ' + nm + ' value="' + l + '"><span><b>' + l + '</b></span></label>'; });
    if (x.multi) h += '<label class="opt"><input type="checkbox" ' + nm + ' value="__none"><span><b>하나도 안 고름</b></span></label>';
    h += '<label class="opt"><input type="' + typ + '" ' + nm + ' value="__other"><span><b>다른 답</b>'
      + '<input class="other" type="text" maxlength="500" data-q="' + i + '" hidden></span></label></div>';
  });
  return h + '<div class="cq-act"><span class="meta"><span class="pick">보기를 고르면 「답 보내기」가 열린다</span></span><span class="btns">'
    + '<button class="btn pri" type="button" data-act="' + (act || 'answer') + '" disabled>답 보내기</button></span></div></div>';
}
function inp(p, qi, v){ return p.mid.querySelector('input[data-q="' + qi + '"][value="' + v + '"]'); }
function other(p, qi){ return p.mid.querySelector('input.other[data-q="' + qi + '"]'); }
function answerBtn(p){ return p.mid.querySelector('[data-act=answer]') || p.mid.querySelector('[data-act=answer-kill]'); }
/* 사람이 누른 것처럼 — 하나 고름은 같은 이름 다른 보기가 풀리고, 여러 개 고름은 그 칸만 바뀐다. 바뀜 이벤트는 뿌리로 오른다 */
function choose(p, el, on){
  if (el.type === 'radio') { p.mid.querySelectorAll('input[name="' + el.name + '"]').forEach(function(x){ x.checked = false; }); el.checked = true; }
  else el.checked = on === undefined ? !el.checked : on;
  p.w.emit(p.a.root, 'change', {target: el});
}
function typeOther(p, qi, text){ var o = other(p, qi); o.value = text; p.w.emit(p.a.root, 'input', {target: o}); }
"""


def test_stop_posts_and_late_unstop_shows_a_note():
    """[멈춤] → `POST …/sessionchat/stop`(폼 토큰·sid, urlencoded, JSON 받음). [멈춤 취소] → `…/stop/cancel`, 응답 `late stopped` 면
    알림 줄 「「멈춤 취소」가 늦었다 — 턴은 <at> 에 이미 섰다 …」(F5 — 서버가 준 로컬 시각 그대로). 알림 줄은 띄운 뒤 첫 조각이
    기준 상태를 잡고, 그 뒤 조각의 `data-stamp` 앞부분(상태)이 바뀌면 걷힌다."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      await show(p, fr({mid: BUSY}));
      click(p, p.mid.querySelector('[data-act=stop]'));
      var c = w.posts()[0];
      o.stop = [c.url, form(c), c.o.headers.Accept, c.o.headers['Content-Type']];
      var n = w.loads().length;
      w.reply(c, 200, JSON.stringify({ok: true, id: 3})); await flush();
      o.reloaded = w.loads().length - n;
      o.quiet = p.note.textContent;
      await show(p, fr({mid: STOPPING, h: 'M2', stamp: 'busy|2'}));
      click(p, p.mid.querySelector('[data-act=unstop]'));
      var u = w.posts()[1];
      o.unstop = u.url;
      w.reply(u, 200, JSON.stringify({ok: true, late: 'stopped', at: '11:20:05'})); await flush();
      o.note = p.note.textContent;
      await show(p, fr({mid: BUSY, h: 'M3', stamp: 'busy|3'}));
      o.kept = p.note.textContent === o.note;
      await show(p, fr({mid: '', h: 'M4', stamp: 'idle|4', block: 'idle'}));
      o.gone = [p.note.textContent, p.note.children.length];
      return o;
    """)
    assert r["stop"][0] == "/issues/8/sessionchat/stop"
    assert r["stop"][1] == {"token": "tok", "sid": sd.SID}
    assert r["stop"][2:] == ["application/json", "application/x-www-form-urlencoded"]
    assert r["reloaded"] == 1 and r["quiet"] == ""
    assert r["unstop"] == "/issues/8/sessionchat/stop/cancel"
    assert "「멈춤 취소」가 늦었다 — 턴은 11:20:05 에 이미 섰다. 이어 가려면 글을 보낸다" in r["note"]
    assert r["kept"] is True and r["gone"] == ["", 0]


def test_kill_confirm_lists_unread_and_folds_the_composer():
    """[세션 끄기] → 확인 칸(`.sc-confirmslot .confirm`, 시안 `confirmKill`) — 내용은 지금 줄 조각의 `.sc-killdata`(안 읽은 글·도는
    도구). 확인 칸이 선 동안 작성칸은 접히고 「글 쓰기」 단추가 선다(결정 17·21). [취소] → 확인 칸 없음·작성칸 펴짐, 요청 없음.
    [세션 끄기](확인) → `POST …/kill`."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      await show(p, fr({mid: STOPPING + killdata([{mid: 'c1', who: '', text: '안 읽은 글'}, {mid: '', who: '다른 세션', text: '남의 글'}])}));
      o.before = [p.a.form.hidden, p.unfold.hidden];
      click(p, p.mid.querySelector('[data-act=kill]'));
      var cf = p.conf.querySelector('.confirm');
      o.open = [!!cf, cf && cf.textContent, cf && cf.querySelectorAll('q').map(function(q){ return q.textContent; }),
                p.a.form.hidden, p.unfold.hidden, p.unfold.textContent];
      click(p, p.conf.querySelector('[data-act=kill-cancel]'));
      o.closed = [p.conf.children.length, p.a.form.hidden, p.unfold.hidden, w.posts().length];
      click(p, p.mid.querySelector('[data-act=kill]'));
      click(p, p.conf.querySelector('[data-act=kill-go]'));
      o.go = [w.posts().length && w.posts()[0].url, p.conf.children.length, p.a.form.hidden];
      return o;
    """)
    assert r["before"] == [False, True]
    ok, text, qs, hidden, unfold_hidden, unfold_text = r["open"]
    assert ok and "세션을 끈다." in text and "지금 도는 Bash 은 결과 없이 끊긴다." in text
    assert "아직 안 읽은 글 2건이 사라진다: " in text and "다른 세션 " in text and "지금 보이는 것 기준" in text
    assert qs == ["안 읽은 글", "남의 글"]
    assert hidden is True and unfold_hidden is False and "글 쓰기" in unfold_text and "카드와" not in unfold_text
    assert r["closed"] == [0, False, True, 0]
    assert r["go"] == ["/issues/8/sessionchat/kill", 0, False]


def test_stop_without_a_gate_goes_to_the_kill_confirm():
    """결정 42 — 멈춤 문이 없는 세션은 `stop` 응답이 `nogate` 다. 곧바로 끄기 확인 칸이 서고 첫 줄이 까닭(시안 nohookStop 글)이다.
    안 읽은 글이 없으면 「없다」고 적는다."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w;
      await show(p, fr({mid: BUSY + killdata([], 0)}));
      click(p, p.mid.querySelector('[data-act=stop]'));
      w.reply(w.posts()[0], 200, JSON.stringify({ok: false, nogate: true})); await flush();
      var cf = p.conf.querySelector('.confirm');
      return {lis: cf ? cf.querySelectorAll('li').map(function(l){ return l.textContent; }) : null, note: p.note.textContent};
    """)
    assert r["lis"][0].startswith("이 세션은 「다음 도구 전 멈춤」을 못 받는다(관제소 밖에서 띄웠거나 이 기능 전에 떴다)")
    assert r["lis"][2].startswith("아직 안 읽은 글은 없다") and r["note"] == ""


def test_card_answer_sends_picks_in_click_order():
    """여러 개 고름 물음에서 「다」 다음 「가」를 고르고 [답 보내기] → `POST …/card` 의 `picks` 가 고른 차례(`labels == ["다","가"]`).
    고르기 전엔 단추가 닫혀 있다. 「하나도 안 고름」은 다른 보기와 서로 푼다. 카드가 선 동안 작성칸은 「카드와 따로 글 쓰기」로
    접히고, 누르면 펴진다."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      await show(p, fr({block: 'card', stamp: 'card|1', mid: card('t1', [{multi: true, labels: ['가', '나', '다']}])}));
      o.fold = [p.a.form.hidden, p.unfold.hidden, p.unfold.textContent];
      o.before = answerBtn(p).disabled;
      choose(p, inp(p, 0, '다'), true); choose(p, inp(p, 0, '가'), true);
      o.ready = [answerBtn(p).disabled, p.mid.querySelector('.pick').textContent];
      choose(p, inp(p, 0, '__none'), true);
      o.none = ['가', '나', '다', '__none'].map(function(v){ return inp(p, 0, v).checked; });
      o.noneOpen = answerBtn(p).disabled;
      choose(p, inp(p, 0, '나'), true);
      o.back = ['가', '나', '다', '__none'].map(function(v){ return inp(p, 0, v).checked; });
      choose(p, inp(p, 0, '나'), false); choose(p, inp(p, 0, '다'), true); choose(p, inp(p, 0, '가'), true);
      click(p, answerBtn(p));
      var c = w.posts()[0];
      o.url = c.url; o.picks = JSON.parse(form(c).picks);
      w.reply(c, 200, JSON.stringify({ok: true, state: 'answered'})); await flush();
      click(p, p.unfold);
      o.unfolded = [p.a.form.hidden, p.unfold.hidden];
      return o;
    """)
    assert r["fold"] == [True, False, "edit_note카드와 따로 글 쓰기"]
    assert r["before"] is True
    assert r["ready"] == [False, "고른 답: 다, 가"]
    assert r["url"] == "/issues/8/sessionchat/card"
    assert r["picks"] == {"0": {"labels": ["다", "가"]}}
    assert r["none"] == [False, False, False, True] and r["noneOpen"] is False
    assert r["back"] == [False, True, False, False]
    assert r["unfolded"] == [False, True]


def test_card_answer_late_keeps_the_pick_and_says_who():
    """먼저 답한 카드(결정 59) — `card` 응답 `late answered` 면 알림 줄에 누가(터미널 | 다른 화면) 언제 답했는지와 여기서 고른 답을
    적고, 고른 보기는 그대로 둔다(단추도 다시 열린다)."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      await show(p, fr({block: 'card', stamp: 'card|1', mid: card('t2', [{labels: ['A', 'B']}])}));
      choose(p, inp(p, 0, 'B'));
      click(p, answerBtn(p));
      o.inflight = answerBtn(p).disabled;
      /* 답을 기다리는 동안 조각이 와 카드 노드가 갈려도 단추는 닫힌 채다(두 번 누름) */
      await show(p, fr({block: 'card', stamp: 'card|1b', h: 'M0', mid: card('t2', [{labels: ['A', 'B']}])}));
      o.inflight2 = [answerBtn(p).disabled, inp(p, 0, 'B').checked];
      w.reply(w.posts()[0], 200, JSON.stringify({late: 'answered', by: 'terminal', at: '13:58:09'})); await flush();
      o.term = [p.note.textContent, inp(p, 0, 'B').checked, answerBtn(p).disabled];
      /* 터미널이 답해 세션이 이미 작업 중이다 — 띄운 직후 조각은 그 사건을 담고 오니 기준만 잡고 걷지 않는다 */
      await show(p, fr({block: 'card', stamp: 'busy|2', h: 'M1', mid: card('t2', [{labels: ['A', 'B']}])}));
      o.stays = p.note.textContent === o.term[0];
      click(p, answerBtn(p));
      w.reply(w.posts()[1], 200, JSON.stringify({late: 'answered', by: 'panel', at: '13:58:10'})); await flush();
      o.panel = p.note.textContent;
      return o;
    """)
    assert r["inflight"] is True and r["inflight2"] == [True, True] and r["stays"] is True
    note, kept, closed = r["term"]
    assert "이 카드는 터미널에서 13:58:09 에 먼저 답했다 — 여기서 고른 「B」는 보내지 않았다" in note
    assert kept is True and closed is False
    assert "이 카드는 다른 화면에서 13:58:10 에 먼저 답했다" in r["panel"]


def test_op_error_shows_the_server_text():
    """R2·R8 — 오류는 `(코드, {"error": 글})` 이다. 4xx 는 서버 글을 알림 줄에 그대로 싣는다(JS 가 글을 따로 박지 않는다)."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w;
      await show(p, fr({block: 'card', stamp: 'card|1', mid: card('t3', [{labels: ['A']}])}));
      choose(p, inp(p, 0, 'A'));
      click(p, answerBtn(p));
      var n = w.loads().length;
      w.reply(w.posts()[0], 409, JSON.stringify({error: '서버가 쓴 <글>'})); await flush();
      return {note: p.note.textContent, loads: w.loads().length - n};
    """)
    assert "서버가 쓴 <글>" in r["note"] and r["loads"] == 0


def test_unreachable_op_keeps_the_now_line():
    """안 닿음(fetch 예외·5xx, 결정 59) — 지금 줄 노드는 그대로 두고 알림 줄 「모두 멈춤 요청이 관제소에 닿지 못했다 — 세션은 하던 대로
    일한다. 「멈춤」을 다시 누른다」. 다시 받지 않는다. 단추는 다시 열린다."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      await show(p, fr({mid: BUSY}));
      var node = p.mid.firstElementChild, n = w.loads().length;
      click(p, p.mid.querySelector('[data-act=stop]'));
      w.fail(w.posts()[0], 'Failed to fetch'); await flush();
      o.fail = [p.note.textContent, p.mid.firstElementChild === node, w.loads().length - n,
                p.mid.querySelector('[data-act=stop]').disabled];
      click(p, p.mid.querySelector('[data-act=stop]'));
      w.reply(w.posts()[1], 502, JSON.stringify({error: '등록부를 못 읽었다'})); await flush();
      o.bad = [p.note.textContent, w.loads().length - n];
      return o;
    """)
    note, same, loads, disabled = r["fail"]
    assert "모두 멈춤 요청이 관제소에 닿지 못했다 — 세션은 하던 대로 일한다. 「모두 멈춤」을 다시 누른다" in note
    assert same is True and loads == 0 and disabled is False
    assert "멈춤 요청이 관제소에 닿지 못했다" in r["bad"][0] and r["bad"][1] == 0


def _mine(h, step, gloss="관제소가 들고 있다 — 앞 글을 세션이 읽으면 넘긴다"):
    return (f'<div class="ln mine" data-k="m:c1" data-h="{h}"><div class="lad">{step}</div><div class="gloss">{gloss}'
            '<button class="btn" type="button" data-act="withdraw" data-mid="c1">취소</button></div></div>')


def test_withdraw_late_prefixes_the_gloss():
    """[취소] → `POST …/withdraw`(`mid`). 응답 `late delivered` 면 그 `m:<mid>` 줄 뜻 줄 머리에 「취소하지 못했다 — 이미 세션에
    넘어갔다(<at>). 」(결정 59) — 줄이 다시 그려져도 붙고, 그 글 사다리가 「답함」이 되면 걷힌다."""
    sent = _mine("L1", '<span class="st cur">보냄</span>')
    recv = _mine("L2", '<span class="st cur">받음</span>', gloss="세션 큐에 있다")
    ans = _mine("L3", '<span class="st cur ok">답함</span>', gloss="세션이 읽었다")
    r = _run(_OPS + f"var SENT = {json.dumps(sent)}, RECV = {json.dumps(recv)}, ANS = {json.dumps(ans)};" + r"""
      var p = opsBoot(), w = p.w, o = {};
      function gloss(){ return p.body.querySelector('.ln.mine[data-k="m:c1"]').querySelector('.gloss').textContent; }
      await show(p, fr({log: SENT, mid: BUSY}));
      click(p, p.body.querySelector('[data-act=withdraw]'));
      var c = w.posts()[0];
      o.req = [c.url, form(c).mid];
      w.reply(c, 200, JSON.stringify({late: 'delivered', at: '13:52:14'})); await flush();
      await show(p, fr({log: SENT, mid: BUSY, stamp: 'busy|2'}));         /* 같은 줄(같은 지문) — 노드째 남고 머리는 하나 */
      o.first = gloss();
      await show(p, fr({log: RECV, mid: BUSY, stamp: 'busy|3'}));
      o.again = gloss();
      await show(p, fr({log: ANS, mid: BUSY, stamp: 'busy|4'}));
      o.ans = gloss();
      return o;
    """)
    assert r["req"] == ["/issues/8/sessionchat/withdraw", "c1"]
    head = "취소하지 못했다 — 이미 세션에 넘어갔다(13:52:14)."
    assert r["first"].startswith(head) and r["first"].count("취소하지 못했다") == 1
    assert r["again"].startswith(head + " 세션 큐에 있다") and r["again"].count("취소하지 못했다") == 1
    assert "취소하지 못했다" not in r["ans"]


def test_withdraw_on_a_failed_row_says_there_is_nothing_to_withdraw():
    """Task 7 넘김 — 취소가 `{"late":"failed"}`(그 글이 이미 전달 안 됨)면 넘어지지 않고 알림 줄로 취소할 것이 없다고 말한다.
    뜻 줄 머리는 붙이지 않는다. [다시 보내기](`POST …/resend`, `mid`)가 502 + `mid` 면 닿은 것이다 — 서버 글을 싣고 다시 받는다."""
    sent = _mine("L1", '<span class="st cur">보냄</span>')
    lost = ('<div class="ln mine" data-k="m:c1" data-h="L9"><div class="lad2 bad"><span class="why">끊김</span>'
            '<button class="btn" type="button" data-act="resend" data-mid="c1">다시 보내기</button></div></div>')
    r = _run(_OPS + f"var SENT = {json.dumps(sent)}, LOST = {json.dumps(lost)};" + r"""
      var p = opsBoot(), w = p.w, o = {};
      await show(p, fr({log: SENT, mid: BUSY}));
      click(p, p.body.querySelector('[data-act=withdraw]'));
      w.reply(w.posts()[0], 200, JSON.stringify({late: 'failed', at: '13:52:20'})); await flush();
      o.failed = p.note.textContent;
      o.gloss = p.body.querySelector('.gloss').textContent;
      /* 다시 보내기의 소켓이 실패했다(502 + mid) — 닿기는 했다. 새 글은 기록에 「전달 안 됨」으로 서니 서버 글을 싣고 다시 받는다 */
      await show(p, fr({log: LOST, mid: BUSY, stamp: 'busy|2'}));
      var n = w.loads().length;
      click(p, p.body.querySelector('[data-act=resend]'));
      var c = w.posts()[1];
      o.resend = [c.url, form(c).mid];
      w.reply(c, 502, JSON.stringify({error: '소켓에 못 넣었다: 끊김', mid: 'c8', state: 'failed'})); await flush();
      o.resent = [p.note.textContent, w.loads().length - n];
      return o;
    """)
    assert "취소할 것이 없다 — 이 글은 이미 전달 안 됨이다(13:52:20)" in r["failed"]
    assert "취소하지 못했다" not in r["gloss"]
    assert r["resend"] == ["/issues/8/sessionchat/resend", "c1"]
    assert "소켓에 못 넣었다: 끊김" in r["resent"][0] and "닿지 못했다" not in r["resent"][0] and r["resent"][1] == 1


def test_card_picks_survive_a_node_swap_and_reopen_the_button():
    """Task 9b 넘김 — `.sc-killdata` 가 바뀌어 카드 노드가 갈려도(지문 안) 고른 보기·「다른 답」 글이 남고, 「다른 답」 칸이 열리고,
    닫혀 그려진 단추가 다시 열린다. 고른 차례(`pickOrder`)도 남는다."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      var qs = [{labels: ['A', 'B']}, {multi: true, labels: ['X', 'Y']}];
      await show(p, fr({block: 'card', stamp: 'card|1', h: 'M1', mid: card('t5', qs) + killdata([])}));
      choose(p, inp(p, 0, 'B'));
      o.half = [answerBtn(p).disabled, p.mid.querySelector('.pick').textContent];
      choose(p, inp(p, 1, 'Y'), true); choose(p, inp(p, 1, '__other'), true);
      o.emptyOther = answerBtn(p).disabled;
      typeOther(p, 1, 'zz');
      o.ready = answerBtn(p).disabled;
      choose(p, inp(p, 1, 'X'), true);
      var old = p.mid.firstElementChild;
      await show(p, fr({block: 'card', stamp: 'card|2', h: 'M2', mid: card('t5', qs) + killdata([{mid: 'c9', text: '새 글'}])}));
      o.swapped = p.mid.firstElementChild !== old;
      o.kept = [inp(p, 0, 'B').checked, inp(p, 1, 'Y').checked, inp(p, 1, 'X').checked, inp(p, 1, '__other').checked,
                other(p, 1).value, other(p, 1).hidden, answerBtn(p).disabled];
      click(p, answerBtn(p));
      o.picks = JSON.parse(form(w.posts()[0]).picks);
      return o;
    """)
    assert r["half"][0] is True and "물음 2개 중 1개 답함 — 남은 물음 2. H1" in r["half"][1]
    assert r["emptyOther"] is True and r["ready"] is False
    assert r["swapped"] is True
    assert r["kept"] == [True, True, True, True, "zz", False, False]
    assert r["picks"] == {"0": {"labels": ["B"]}, "1": {"labels": ["Y", "X"], "other": "zz"}}


def test_kill_answer_that_could_not_kill_puts_the_answer_in_the_composer():
    """훅 없는 카드(결정 41) — [끄고 답 보내기] → 확인 칸(`card`, 고른 답 글) → [끄고 답 보내기](확인) → `POST …/kill-answer`(picks).
    409 `keep`(10초 안에 안 꺼짐)이면 그 글을 작성칸에 넣고 펴고, 오류 줄에 서버 글 「못 보냈다 — 세션이 아직 꺼지지 않았다」."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      await show(p, fr({block: 'card', stamp: 'card|1', mid: card('t6', [{labels: ['A (Recommended)', 'B']}], 'answer-kill') + killdata([])}));
      choose(p, inp(p, 0, 'A (Recommended)'));
      click(p, answerBtn(p));
      var cf = p.conf.querySelector('.confirm');
      o.confirm = [cf && cf.textContent, w.posts().length, p.unfold.textContent];
      click(p, p.conf.querySelector('[data-act=kill-go]'));
      var c = w.posts()[0];
      o.req = [c.url, JSON.parse(form(c).picks)];
      w.reply(c, 409, JSON.stringify({error: '못 보냈다 — 세션이 아직 꺼지지 않았다', keep: '질문 카드 「H」에 대한 사용자 답:\n- q → A'}));
      await flush();
      o.after = [p.a.ta.value, p.a.err.textContent, p.a.form.hidden, p.unfold.hidden, p.conf.children.length];
      return o;
    """)
    text, posts, unfold = r["confirm"]
    assert "세션을 끄고 답을 새 글로 보낸다." in text and "고른 답 「A」 는 세션을 이어 띄워 새 글로 넣는다" in text
    assert posts == 0 and "카드와 따로 글 쓰기" in unfold
    assert r["req"] == ["/issues/8/sessionchat/kill-answer", {"0": {"labels": ["A (Recommended)"]}}]
    assert r["after"] == ["질문 카드 「H」에 대한 사용자 답:\n- q → A", "못 보냈다 — 세션이 아직 꺼지지 않았다", False, True, 0]


@pytest.mark.parametrize("act", ["answer", "answer-kill"])
def test_a_card_answer_is_kept_until_it_is_taken(act):
    """고르던 답은 카드마다 기기에 남는다(이슈 #20683) — 거절이면 남고 받아지면 없다. 끄고 답 보내기도 같다."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {}, box = {}, K = 'card:c:t6';
      w.win.wdKeep = {get: function(n){ return box[n] || null; }, set: function(n, v){ box[n] = {v: v, at: 1}; return true; }, del: function(n){ delete box[n]; }, own: function(){}, line: function(){ return {remove: function(){}}; },
        pure: {away: function(u){ return /\/login/.test(u); }}};
      await show(p, fr({block: 'card', stamp: 'card|1', mid: card('t6', [{labels: ['A (Recommended)', 'B']}], __ACT__) + killdata([])}));
      choose(p, inp(p, 0, 'A (Recommended)'));
      o.kept = box[K] && box[K].v;
      var send = async function(code, j){
        click(p, answerBtn(p));
        var go = p.conf.querySelector('[data-act=kill-go]'); if (go) click(p, go);
        var c = w.posts().slice(-1)[0]; w.reply(c, code, JSON.stringify(j)); await flush();
      };
      await send(500, {error: '안 된다'}); o.refused = !!box[K];
      /* 로그인이 풀렸다 — 돌려보내진 로그인 화면도 200 이다 */
      click(p, answerBtn(p)); var go = p.conf.querySelector('[data-act=kill-go]'); if (go) click(p, go);
      w.posts().slice(-1)[0].res({ok: true, status: 200, redirected: true, url: 'http://a/login?next=x', text: function(){ return Promise.resolve('<h1>로그인</h1>'); }}); await flush(); o.login = !!box[K];
      await send(200, {ok: true, mid: 3}); o.taken = !!box[K];
      o.posts = w.posts().length;
      return o;
    """.replace("__ACT__", repr(act)))
    assert r == {"kept": {"o": {}, "p": {"0": ["A (Recommended)"]}}, "refused": True, "login": True, "taken": False, "posts": 3}

def test_card_node_swap_keeps_focus_and_caret_in_the_other_answer():
    """합격 측정 D1(T9a 잔여) — 「다른 답」에 쓰는 중 카드 노드가 갈리면(다른 패널이 보내 안 읽은 글이 바뀜) 초점이 BODY 로 갔다.
    새 노드의 같은 칸으로 초점과 고른 범위를 옮긴다. 보기(라디오)에 초점이 있었으면 같은 이름·값의 새 보기로."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      E.prototype.contains = function(x){ for (var n = x; n; n = n.parent) if (n === this) return true; return false; };
      /* 브라우저처럼 — 숨은(`hidden`) 칸이나 숨은 조상 안의 칸에는 초점이 가지 않는다(D1 재측정: 카드 노드의 「다른 답」은 그릴 때 숨어 있다) */
      E.prototype.focus = function(){ for (var n = this; n; n = n.parent) if (n.hidden) return; w.doc.activeElement = this; };
      E.prototype.setSelectionRange = function(a, b){ this.selectionStart = a; this.selectionEnd = b; };
      var C = card('t9', [{labels: ['A (Recommended)', 'B']}]);
      await show(p, fr({block: 'card', stamp: 'card|1', mid: C + killdata([])}));
      choose(p, inp(p, 0, '__other'));
      typeOther(p, 0, 'abc');
      var old = other(p, 0);
      old.selectionStart = 1; old.selectionEnd = 2; w.doc.activeElement = old;
      await show(p, fr({block: 'card', stamp: 'card|2', h: 'M2', mid: C + killdata([{mid: 'c1', who: '', text: '옆 패널 글'}])}));
      var neu = other(p, 0);
      o.other = [neu !== old, w.doc.activeElement === neu, neu.value, neu.selectionStart, neu.selectionEnd];
      var radio = inp(p, 0, 'B');
      choose(p, radio); w.doc.activeElement = radio;
      await show(p, fr({block: 'card', stamp: 'card|3', h: 'M3', mid: C + killdata([])}));
      var nr = inp(p, 0, 'B');
      o.radio = [nr !== radio, w.doc.activeElement === nr, nr.checked];
      return o;
    """)
    assert r == {"other": [True, True, "abc", 1, 2], "radio": [True, True, True]}


def test_kill_answer_keep_lands_for_any_refusal_without_eating_a_draft_or_another_session():
    """최종 리뷰 I1·T10 — 끈 뒤 보내기가 거절된 `keep` 은 상태 코드와 상관없이(502 도) 작성칸에 남긴다. 쓰던 글이 있으면 지우지 않고
    그 뒤에 덧붙인다. 조작이 도는 동안 세션을 바꿨으면 돌아온 결과는 버린다 — 옛 세션의 답 글이 새 세션 작성칸에 앉지 않는다."""
    r = _run(_OPS + r"""
      var o = {}, KEEP = '질문 카드 「H」에 대한 사용자 답:\n- q → A';
      async function go(p, status, before, switchTo){
        await show(p, fr({block: 'card', stamp: 'card|1', mid: card('t6', [{labels: ['A (Recommended)', 'B']}], 'answer-kill') + killdata([])}));
        choose(p, inp(p, 0, 'A (Recommended)'));
        click(p, answerBtn(p));
        click(p, p.conf.querySelector('[data-act=kill-go]'));
        p.a.ta.value = before;
        if (switchTo) { p.a.sel.value = switchTo; p.w.emit(p.a.sel, 'change'); }
        p.w.reply(p.w.posts()[0], status, JSON.stringify({error: '세션 목록을 못 물어봤다: ssh 끊김', keep: KEEP}));
        await flush();
        return [p.a.ta.value, p.a.err.textContent, p.note.textContent];
      }
      o.bad = await go(opsBoot(), 502, '');
      o.draft = await go(opsBoot(), 409, '쓰던 글');
      o.moved = await go(opsBoot(), 502, '', SID2);
      return o;
    """)
    keep = "질문 카드 「H」에 대한 사용자 답:\n- q → A"
    assert r["bad"] == [keep, "세션 목록을 못 물어봤다: ssh 끊김", ""]
    assert r["draft"][0] == "쓰던 글\n\n" + keep
    assert r["moved"] == ["", "", ""]


def test_send_that_unstops_says_so_and_waking_changes_the_placeholder():
    """「멈추는 중」([멈춤 취소]가 선 지금 줄)에 보내 응답이 `unstopped` 면 알림 줄 「멈춤을 풀고 이 글을 지금 턴에 넣었다 — …」.
    `data-block="waking"` 이면 작성칸 안내가 시안 `phText('wake')`(결정 25)."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      /* 쉬는 중 + 멈춤 표식(「멈춤으로 섰다」)에 보낸 글은 새 턴을 연다 — 「지금 턴에 넣었다」가 아니다 */
      await show(p, fr({mid: '<div class="now" data-kind="idle"></div>', stamp: 'idle|1', block: 'idle'}));
      p.a.ta.value = '이어 가';
      w.emit(p.a.form, 'submit');
      w.reply(w.posts()[0], 200, JSON.stringify({ok: true, state: 'sent', mode: 'socket', mid: 'c4', unstopped: true})); await flush();
      o.idle = p.note.textContent;
      await show(p, fr({mid: STOPPING, h: 'M2', stamp: 'busy|2'}));
      p.a.ta.value = '고쳐 줘';
      w.emit(p.a.form, 'submit');
      w.reply(w.posts()[1], 200, JSON.stringify({ok: true, state: 'sent', mode: 'socket', mid: 'c5', unstopped: true})); await flush();
      o.note = p.note.textContent;
      await show(p, fr({mid: '', h: 'M9', stamp: 'waking|1', block: 'waking'}));
      o.ph = p.a.ta.placeholder;
      return o;
    """)
    assert r["idle"] == ""
    assert "멈춤을 풀고 이 글을 지금 턴에 넣었다 — 세션이 다음 도구 전에 읽는다" in r["note"]
    assert r["ph"] == "지금 보내면 관제소가 들고 있다가 앞 글 다음에 넘긴다"


def test_lost_fragment_also_clears_the_sub_line_until_it_is_back():
    """판 2 Task 1b 미룸 — 못 불러옴(「상태 모름」)이면 모델 줄도 걷고, 다시 닿으면 옛 노드를 되돌린다."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      await show(p, fr({mid: BUSY, sub: 'S1', subText: '컨텍스트 9%'}));
      var sub = p.subs.firstElementChild;
      w.fire(); w.fail(w.lastLoad(), 'Failed to fetch'); await flush();
      o.off = [p.subs.children.length, p.mid.firstElementChild.getAttribute('data-kind')];
      w.fire(); await show(p, fr({mid: BUSY, sub: 'S1', subText: '컨텍스트 9%', stamp: 'busy|2'}));
      o.back = [p.subs.firstElementChild === sub, p.subs.children.length];
      return o;
    """)
    assert r == {"off": [0, "unknown"], "back": [True, 1]}


def test_answered_card_keeps_its_button_shut_until_the_card_goes():
    """리뷰 Important 1 — 답이 받아진 카드(200 + 늦음 없음, 또는 늦은 답이 새 글로 간 `mid`)는 그 카드가 그려져 있는 동안 단추를 닫아 둔다.
    훅이 `allow` 행을 읽기 전까지 같은 카드가 남는데, 다시 열면 두 번째 POST 가 `late answered by panel` 을 받아 「다른 화면에서 먼저
    답했다 — 보내지 않았다」라는 거짓 알림 줄이 선다. 카드가 붙박이에서 사라지면 그 표시를 걷는다(같은 tid 가 다시 서면 다시 연다)."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      var c1 = card('t7', [{labels: ['A', 'B']}]);
      await show(p, fr({block: 'card', stamp: 'card|1', mid: c1}));
      choose(p, inp(p, 0, 'A'));
      click(p, answerBtn(p));
      w.reply(w.posts()[0], 200, JSON.stringify({ok: true, state: 'answered'})); await flush();
      o.after = answerBtn(p).disabled;
      click(p, answerBtn(p));
      o.posts = w.posts().length;
      await show(p, fr({block: 'card', stamp: 'card|2', h: 'M2', mid: c1}));         /* 훅이 아직 안 읽었다 — 같은 카드 */
      o.redrawn = [answerBtn(p).disabled, inp(p, 0, 'A').checked];
      await show(p, fr({block: 'busy', stamp: 'busy|3', h: 'M3', mid: BUSY}));       /* 카드가 내려갔다 */
      await show(p, fr({block: 'card', stamp: 'card|4', h: 'M4', mid: c1}));
      choose(p, inp(p, 0, 'B'));
      o.again = answerBtn(p).disabled;
      /* 늦은 답이 새 글로 섰다(mid) — 소켓이 실패한 502 라도 그 글은 기록에 「전달 안 됨」으로 서니 같은 꼴로 닫힌다 */
      click(p, answerBtn(p));
      w.reply(w.posts()[1], 502, JSON.stringify({error: '소켓에 못 넣었다', mid: 'c9', state: 'failed', as: 'message'})); await flush();
      o.message = answerBtn(p).disabled;
      return o;
    """)
    assert r == {"after": True, "posts": 1, "redrawn": [True, True], "again": False, "message": True}


def test_body_read_failure_unlocks_the_ops_with_the_not_reached_note():
    """리뷰 Important 2 — 응답 몸통 읽기가 끊겨(`r.text()` 거절) 실패해도 조작이 잠긴 채 남지 않는다. 안 닿음 알림 줄이 서고 다음 조작이
    나간다."""
    r = _run(_OPS + r"""
      var p = opsBoot(), w = p.w, o = {};
      await show(p, fr({mid: BUSY}));
      click(p, p.mid.querySelector('[data-act=stop]'));
      var c = w.posts()[0];
      c.done = true;
      c.res({ok: true, status: 200, text: function(){ return Promise.reject(new Error('body cut')); }});
      await flush(); await flush();
      o.note = p.note.textContent;
      click(p, p.mid.querySelector('[data-act=stop]'));
      o.posts = w.posts().length;
      return o;
    """)
    assert "멈춤 요청이 관제소에 닿지 못했다" in r["note"] and r["posts"] == 2


# ── 이슈 #20026 — 연결 확인(25초·30초·탭에 돌아옴)과 서버 시계로 고친 판정 ─────────────────────────────────────────────

_CONN = _PAINT + r"""
/* 대화 면 한 벌 — 시계를 실제처럼 흘린다(`go`): 제한 타이머와 1초 주기를 때가 된 차례로 부른다. 끊은 요청은 브라우저처럼 AbortError 로
   거절된다. 서버 시계는 화면 시계보다 37초 느리다(`srv`) */
var GAP = 37000, ivs = [], aborted = 0;
function cbBoot(opts){
  opts = opts || {};
  var win = {setInterval: function(f, ms){ ivs.push({f: f, ms: ms, at: w ? w.clock + ms : 1000000 + ms}); return ivs.length; }, clearInterval: function(){}};
  win.AbortController = function(){
    var c = this; c.signal = {};
    c.abort = function(){ w.calls.forEach(function(x){ if (x.o.signal === c.signal && !x.done) { aborted++; x.done = true; x.rej(new Error('AbortError')); } }); };
  };
  var w = null; w = boot(SRC, {noRoot: true, win: win});
  var a = w.mk('7', SID), s = {}, p = {w: w, a: a, extra: []};
  if (!opts.old) a.root.classList = {contains: function(c){ return c === 'talk'; }, add: function(){}, remove: function(){}};
  a.root.dataset.flow = '/issues/7/talk/flow';
  ['sc-headslot', 'sc-midslot', 'sc-subslot', 'sc-body', 'tk-bgslot'].forEach(function(c){ s[c] = slotOf(c); a.root.sel['.' + c] = s[c]; });
  p.mid = s['sc-midslot']; p.subs = s['sc-subslot']; p.body = s['sc-body']; p.bgslot = s['tk-bgslot'];
  p.subw = a.root.sel['.tk-subw'] = new E('span', {'class': 'tk-subw'});
  p.dot = a.root.sel['.tk-dot'] = new E('i', {'class': 'tk-dot mk open'});
  a.root.querySelectorAll = function(q){ return q === '[data-tk]' ? p.mid.querySelectorAll(q).concat(p.extra) : []; };
  w.doc.createElement = function(t){
    if (t !== 'template') { var e = new E(t, {}); e.style = {}; return e; }
    var tp = {content: new E('div', {})};
    Object.defineProperty(tp, 'innerHTML', {set: function(h){ tp.content.innerHTML = h; }}); return tp;
  };
  a.root.isConnected = true;
  if (opts.pre) opts.pre(p, win);
  w.win.scBind(a.root);
  p.srv = function(){ return w.clock - GAP; };
  /* 초 흘리기 — 실제 차례대로(같은 때면 타이머 먼저) */
  p.go = async function(sec){
    var end = w.clock + Math.round(sec * 1000);
    for (;;) {
      var t = w.timers.filter(function(x){ return x.live; }).concat(ivs).sort(function(x, y){ return x.at - y.at; })[0];
      if (!t || t.at > end) break;
      w.clock = Math.max(w.clock, t.at);
      if (t.f) { t.at += t.ms; t.f(); } else { t.live = false; t.fn(); }
      await flush();
    }
    w.clock = end;
  };
  p.ans = async function(html){ w.reply(w.lastLoad(), html ? 200 : 304, html || ''); await flush(); };
  p.open = function(){ return w.loads().filter(function(c){ return !c.done; }).length; };      /* 답을 기다리는 요청 수 — 둘이면 주기가 두 벌이다 */
  p.waits = function(){ return /wait=1/.test(w.lastLoad().url); };
  p.now = function(){ var n = p.mid.querySelector('.now'), t = function(q){ var x = n && n.querySelector(q); return x ? x.textContent : ''; };
    return [t('.k').replace(/^[a-z_]+/, ''), t('.d'), t('.sec')]; };
  return p;
}
/* 조각 — 신호는 지금(서버 시계)에서 몇 초 전인지로 적는다(`row: 5`). 지금 줄 이름·글은 서버가 그린 꼴이다 */
function cf(p, o){
  o = o || {};
  var n = p.srv(), ago = function(v){ return v === null || v === undefined ? null : n - v * 1000; }, k = o.kind || 'busy';
  var g = {kind: k, sub: o.sub || '', turn: ago(o.turn), row: ago(o.row), ended: ago(o.ended),
           tools: (o.tools || []).map(function(t){ return {id: t[0], name: t[1], t0: ago(t[2])}; })};
  if (o.subs) g.subs = {n: o.subs[0], sig: ago(o.subs[1]), tool: null};
  if (o.bg) { g.bg = o.bg.map(function(x){ return Object.assign({mono: false, brief: '', by: null, doing: '', wait: null}, x, {t0: ago(x.t0)}); }); g.ends = o.ends || {}; }
  var mid = o.mid !== undefined ? o.mid : '<div class="now" data-kind="' + k + '"><span class="k ' + (o.tone || 'ok') + '"><span class="msr">progress_activity</span>'
    + (o.word || '작업 중') + '</span><span class="d">' + (o.d || '<span class="txt">생각하는 중 — 다음 도구나 답을 쓴다</span>') + '</span>'
    + (o.sec || '') + '</div>';
  return '<div class="sc-frag" data-stamp="' + (o.stamp || 's1') + '" data-block="' + k + '" data-live="' + (o.live === undefined ? 1 : o.live)
    + '" data-asked="1" data-sent="1000000" data-wait="' + (o.wait === undefined ? 1 : o.wait) + '" data-lock="" data-now="' + n + '" data-sig="'
    + JSON.stringify(g).replace(/"/g, '&quot;') + '"><div class="sc-log" role="log">' + (o.log || '') + '</div>'
    + '<div class="sc-mid" data-k="mid" data-h="' + (o.h || 'M1') + '">' + mid + '</div></div>';
}
"""


def test_no_answer_freezes_at_25_reasks_without_waiting_and_is_lost_at_30():
    """응답 없이 24·25·30초(판단 3·9, decisions 4.1). 초는 25초 자리에서 서고, 그때 걸린 요청을 끊고 기다리지 않는 요청으로 다시 묻고, 5초
    안에 안 오면 「상태 모름」이다. 우리가 끊은 요청(AbortError)은 실패가 아니라 25초에는 「상태 모름」이 안 선다. 걸린 요청은 늘 하나다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w, o = {}, at = function(){ return [p.subw.textContent, p.now()[0], p.waits(), w.loads().length, p.open()]; };
      await p.ans(cf(p, {row: 2, turn: 20}));
      o.t0 = at();
      await p.go(24); o.t24 = at(); o.ab24 = aborted;
      await p.go(1.5); o.t25 = at(); o.ab25 = aborted;
      await p.go(3.5); o.t29 = at();
      await p.go(1.5); o.t30 = at();
      await p.ans(cf(p, {row: 1, turn: 50, stamp: 's2'}));
      o.back = at();
      return o;
    """)
    assert r["t0"] == ["작업 중 · 20초 · #7", "작업 중", True, 2, 1]
    assert r["t24"] == ["작업 중 · 44초 · #7", "작업 중", True, 2, 1] and r["ab24"] == 0
    assert r["t25"] == ["작업 중 · 45초 · #7", "작업 중", False, 3, 1] and r["ab25"] == 1
    assert r["t29"] == ["작업 중 · 45초 · #7", "작업 중", False, 3, 1]
    assert r["t30"] == ["상태 모름 · #7", "상태 모름", False, 3, 1]          # 마지막 요청은 다음 받기까지 살려 둔다
    assert r["back"] == ["작업 중 · 50초 · #7", "작업 중", True, 4, 1]       # 늦게 온 답을 받고 곧바로 다시 기다린다


def test_lost_request_is_replaced_in_ten_seconds():
    """끊긴 동안 건 요청이 죽은 연결에 걸리면 10초 안에 바꿔 건다 — 25초를 다 주면 길이 돌아와도 그동안 「상태 모름」에 머문다
    (사본 콘솔 실측: 길을 연 뒤 20초가 지나도 안 돌아왔다). 바꿔 건 요청도 기다리지 않는 요청이고 걸린 것은 늘 하나다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w, o = {};
      await p.ans(cf(p, {row: 2, turn: 20}));
      await p.go(36); var a = w.lastLoad(); o.lost = p.subw.textContent;      /* 30초에 끊기고 35초에 다시 건 요청 */
      await p.go(11); o.next = [w.lastLoad() !== a, p.waits(), p.open()];
      await p.ans(); o.ok = p.now()[0];
      return o;
    """)
    assert r["lost"] == "상태 모름 · #7"
    assert r["next"] == [True, False, 1]
    assert r["ok"] == "작업 중"                             # 마지막 줄에서 49초 — 아직 60초 안이다


def test_slow_body_is_not_cut_once_the_headers_came():
    """응답 머리가 왔으면 서버는 답했다 — 본문에 25초를 새로 준다. 탭에 돌아온 첫 요청의 본문이 12초 걸려도 다 받고(앞 제한이면 10초마다
    끊고 처음부터 받아 못 나온다), 끊긴 동안 온 것도 같다. 머리만 오고 멎은 길은 끊긴다."""
    r = _run(_CONN + r"""
      function head(c){ var b = {}; c.res({ok: true, status: 200, text: function(){ return new Promise(function(res, rej){ b.res = function(h){ c.done = true; res(h); }; }); }}); return b; }
      var p = cbBoot(), w = p.w, o = {}, n, b;
      await p.ans(cf(p, {row: 2, turn: 20}));
      w.show(true); await p.go(40); w.show(false); await flush();
      n = w.loads().length;
      await p.go(3); b = head(w.lastLoad()); await flush();
      await p.go(12); o.body = [p.now()[0], w.loads().length - n];
      b.res(cf(p, {row: 1, turn: 70, stamp: 's2'})); await flush(); o.done = p.now()[0];
      await p.go(36.5); o.lost = [p.now()[0], w.loads().length]; b = head(w.lastLoad()); await flush();      /* 끊긴 동안 머리가 왔다 */
      n = w.loads().length;
      await p.go(12); o.body2 = w.loads().length - n;
      b.res(cf(p, {row: 1, turn: 90, stamp: 's3'})); await flush(); o.done2 = p.now()[0];
      head(w.lastLoad()); await flush();                                                                      /* 머리만 오고 멎었다 */
      await p.go(24); o.t24 = p.now()[0];
      await p.go(2); o.t26 = [p.now()[0], p.open()]; o.still = [];
      for (var i = 0, c = null; i < 70; i++) {                         /* 큰 본문만 멎는 길 — 다시 묻는 요청마다 머리는 온다 */
        if (w.lastLoad() !== c) { c = w.lastLoad(); head(c); await flush(); }
        await p.go(1); if (o.still.indexOf(p.now()[0]) < 0) o.still.push(p.now()[0]);
      }
      return o;
    """)
    assert r["body"] == ["불러오는 중", 0] and r["done"] == "작업 중"
    assert r["lost"][0] == "상태 모름" and r["body2"] == 0 and r["done2"] == "작업 중"
    assert r["t24"] == "작업 중" and r["t26"] == ["상태 모름", 1] and r["still"] == ["상태 모름"]


def test_lost_keeps_one_loop_and_drops_the_old_answer():
    """끊긴 뒤에도 주기는 한 벌이다 — 5초 뒤 다시 묻고(앞 요청은 끊는다), 끊긴 요청의 늦은 답은 `seq` 로 버린다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w, o = {opens: []};
      w.win.AbortController = null;                        /* 끊지 못하는 브라우저 — 늦은 답이 실제로 온다 */
      await p.ans(cf(p, {row: 2, turn: 20}));
      var first = w.lastLoad();
      await p.go(31);
      var second = w.lastLoad();
      w.reply(first, 200, cf(p, {kind: 'idle', word: '쉬는 중', tone: 'idle', stamp: 'old', h: 'X'})); await flush();
      o.old = p.subw.textContent;
      await p.go(5);
      o.next = [w.lastLoad() !== second, p.waits()];
      w.reply(second, 200, cf(p, {kind: 'idle', word: '쉬는 중', tone: 'idle', stamp: 'old', h: 'X'})); await flush();
      o.old2 = p.subw.textContent;
      var n = w.loads().length;
      await p.go(120);
      o.per2min = w.loads().length - n;
      await p.ans(); o.ok = [p.subw.textContent.split(' · ')[0], p.now()[0], w.timers.filter(function(t){ return t.live; }).length];
      return o;
    """)
    assert r["old"] == r["old2"] == "상태 모름 · #7"
    assert r["next"] == [True, False]
    assert r["per2min"] <= 12                              # 두 벌이면 두 배로 는다
    assert r["ok"] == ["조용함 2분 38초", "조용함", 1]      # 304 로 다시 닿았다 — 신호는 그대로라 조용함이고 걸린 타이머는 새 요청의 제한 하나


def test_304_and_a_refused_wait_slot_both_count_as_an_answer():
    """304 는 본문 없이 「이어져 있다」만 새로 한다. 기다림 자리가 차서 `data-wait="0"` 으로 온 200 도 응답이고 5초 폴링으로 내려간다 — 폴링
    사이의 5초는 끊김으로 안 센다. 폴링 요청이 안 오면 마지막 응답부터 30초에 끊긴다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w, o = {};
      await p.ans(cf(p, {row: 0, turn: 0}));
      await p.go(20); await p.ans();
      await p.go(20); o.at40 = [p.subw.textContent, aborted]; await p.ans();
      await p.ans(cf(p, {row: 0, turn: 40, wait: 0, stamp: 's2'}));
      for (var i = 0; i < 8; i++) { await p.go(5); await p.ans(); }
      o.poll = [p.subw.textContent, p.waits(), aborted];
      await p.go(24.5); o.before = [p.subw.textContent, aborted];
      await p.go(6); o.lost = p.subw.textContent;
      return o;
    """)
    assert r["at40"] == ["작업 중 · 40초 · #7", 0]
    assert r["poll"] == ["작업 중 · 1분 20초 · #7", False, 0]
    assert r["before"] == ["조용함 1분 4초 · #7", 0]
    assert r["lost"] == "상태 모름 · #7"


def test_return_to_the_tab_holds_then_loading_then_lost():
    """decisions 4.6 — 숨은 동안은 세지 않는다. 돌아온 직후는 떠날 때의 글과 초, 1초가 넘으면 「불러오는 중」, 5초가 넘으면 「상태 모름」.
    첫 요청은 기다리지 않는 요청이다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w, o = {}, at = function(){ return [p.subw.textContent].concat(p.now()); };
      await p.ans(cf(p, {row: 2, turn: 20}));
      await p.go(10);
      w.show(true); await flush(); o.hidden = [aborted, p.open(), w.timers.filter(function(t){ return t.live; }).length];
      await p.go(600); o.away = [p.subw.textContent, w.loads().length];
      w.show(false); await flush();
      o.now = at(); o.req = [p.waits(), p.open()];
      await p.go(0.9); o.s09 = p.subw.textContent;
      await p.go(0.2); o.s1 = at();
      await p.go(3.8); o.s49 = p.subw.textContent;
      await p.go(0.2); o.s5 = at().slice(0, 2);
      await p.ans(); o.back = [at(), p.waits(), p.open()];
      return o;
    """)
    assert r["hidden"] == [1, 0, 0]
    assert r["away"] == ["작업 중 · 30초 · #7", 2]                        # 숨은 동안 끊김도 요청도 없다
    assert r["now"] == ["작업 중 · 30초 · #7", "작업 중", "생각하는 중 — 다음 도구나 답을 쓴다", "턴 30초"] and r["req"] == [False, 1]
    assert r["s09"] == "작업 중 · 30초 · #7"
    assert r["s1"] == ["불러오는 중 · #7", "불러오는 중", "기록과 상태를 받는 중", ""]
    assert r["s49"] == "불러오는 중 · #7" and r["s5"] == ["상태 모름 · #7", "상태 모름"]
    assert r["back"] == [["조용함 10분 17초 · #7", "조용함", "새 줄이 없다 — 연결은 이어져 있다", "10분 17초 · 턴 10분 35초"], True, 1]


def test_quick_answer_after_return_never_flashes_unknown():
    """대개 첫 응답이 곧 온다 — 떠날 때 글에서 새 글로 바로 간다. 숨은 사이 실패한 요청(잠든 폰의 폴링)도 「상태 모름」을 남기지 않는다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w, o = {};
      await p.ans(cf(p, {row: 2, turn: 20, wait: 0}));
      await p.go(5);                                       /* 폴링 요청이 걸린 채 숨는다 */
      w.show(true); w.fail(w.lastLoad(), 'Failed to fetch'); await flush();
      o.hidden = p.subw.textContent;
      await p.go(900); w.show(false); await flush();
      o.now = p.subw.textContent;
      await p.go(0.3); await p.ans(cf(p, {row: 1, turn: 60, stamp: 's2'}));
      o.ans = p.subw.textContent; await p.go(2.7); o.later = p.subw.textContent;
      return o;
    """)
    assert r == {"hidden": "작업 중 · 25초 · #7", "now": "작업 중 · 25초 · #7", "ans": "작업 중 · 1분 · #7", "later": "작업 중 · 1분 2초 · #7"}


def test_replacing_a_waiting_request_gives_the_new_one_its_full_time():
    """서버는 기다리는 요청을 20초 붙든다. 18초째에 보내기·커서가 요청을 바꿨는데 앞 응답부터 재면 멀쩡한 연결이 7초 뒤에 끊긴다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w, o = {};
      await p.ans(cf(p, {row: 0, turn: 0, log: '<div class="ln" data-k="older" data-h="1"></div>'}));
      await p.go(18);
      var b = {getAttribute: function(x){ return {'data-act': 'reload'}[x] || null; }};
      w.emit(p.a.root, 'click', {target: {closest: function(){ return b; }}});
      o.re = [aborted, p.waits(), p.open()];
      await p.go(19.5); o.n = [w.loads().length, p.subw.textContent];
      return o;
    """)
    assert r["re"] == [1, True, 1]
    assert r["n"] == [3, "작업 중 · 37초 · #7"]


def test_stopped_polling_is_not_silence_from_the_server():
    """종료된 세션(폴링 갈래)은 더 묻지 않는다 — 묻지 않는 동안을 응답 없음으로 세면 가만히 둔 화면이 「상태 모름」이 된다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w;
      await p.ans(cf(p, {kind: 'gone', word: '종료됨', tone: 'idle', d: '<span class="txt">10:00:00 에 꺼졌다</span>', live: 0, wait: 0}));
      await p.go(300);
      return [p.subw.textContent, p.now(), w.loads().length];
    """)
    assert r == ["종료됨 · #7", ["종료됨", "10:00:00 에 꺼졌다", ""], 1]


def test_first_fragment_that_never_comes_is_lost_at_30_too():
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w, o = {};
      o.t0 = p.subw.textContent;
      await p.go(24); o.t24 = [p.subw.textContent, w.loads().length];
      await p.go(7); o.t31 = [p.subw.textContent, w.loads().length, p.open()];
      return o;
    """)
    assert r == {"t0": "불러오는 중 · #7", "t24": ["불러오는 중 · #7", 1], "t31": ["상태 모름 · #7", 2, 1]}


def test_sleep_without_a_hidden_event_reasks_instead_of_flashing_unknown():
    """노트북을 덮었다 열면 탭은 안 숨은 채 타이머만 멈췄다 — 깨어난 첫 초에 시계로 알아채고 다시 묻는다(떠날 때 글로 선 채)."""
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w, o = {};
      await p.ans(cf(p, {row: 2, turn: 20}));
      await p.go(5);
      w.timers.forEach(function(t){ t.at += 3600000; }); ivs.forEach(function(t){ t.at += 3600000; }); w.clock += 3600000;
      await p.go(1); o.woke = [p.subw.textContent, p.waits(), w.loads().length, p.open()];
      await p.ans(); o.ok = p.subw.textContent.split(' · ')[0];
      return o;
    """)
    assert r["woke"] == ["작업 중 · 45초 · #7", False, 3, 1]                 # 확인된 데까지(마지막 응답에서 25초)만 센 채 선다
    assert r["ok"].startswith("조용함")


def test_seconds_use_the_server_clock_and_deadlines_never_freeze():
    """`data-t0` 는 서버 시각이다 — 화면 시계가 37초 빠르면 걸린 시간도 마감도 37초씩 어긋났다. 걸린 시간은 25초 자리에서 서고 마감은
    끊긴 뒤에도 다가온다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w, o = {}, cls = {};
      function cell(tk, t0){ var c = new E('span', {'data-tk': tk, 'data-t0': t0}); c.closest = function(){ return null; };
        Object.defineProperty(c, 'innerHTML', {get: function(){ return this.h || ''; }, set: function(v){ this.h = v; }}); return c; }
      var up = cell('up', p.srv() - 12000), due = cell('due', p.srv() + 50000); p.extra = [up, due];
      var at = function(){ return [up.textContent, due.innerHTML.replace(/<.?b>/g, '')]; };
      await p.ans(cf(p, {row: 2, turn: 20}));
      o.t0 = at(); await p.go(20); o.t20 = at(); await p.go(8); o.t28 = at(); await p.go(13); o.t41 = at().concat(p.subw.textContent);
      await p.go(10); o.t51 = due.innerHTML.indexOf('마감 지남') >= 0;
      return o;
    """)
    assert r == {"t0": ["12초", "마감까지 50초"], "t20": ["32초", "마감까지 30초"], "t28": ["37초", "마감까지 22초"],
                 "t41": ["37초", "마감까지 9초", "상태 모름 · #7"], "t51": True}


def test_now_line_follows_the_judgment_and_comes_back():
    """데스크톱 지금 줄(4.2 표) — 새 조각 없이 시간만 흘러도 「조용함」이 되고, 새 신호가 오면 돌아온다. 지문이 같은 노드는 그대로다.
    옛 뿌리(대화 면이 아닌 패널)도 같다."""
    r = _run(_CONN + r"""
      var out = [];
      for (var old of [false, true]) {
        ivs = []; var p = cbBoot({old: old}), w = p.w, o = {};
        await p.ans(cf(p, {row: 55, turn: 100}));
        var n = p.mid.querySelector('.now');
        o.a = p.now().concat(n.querySelector('.k').getAttribute('class'));
        await p.go(6); o.b = p.now().concat(n.querySelector('.k').getAttribute('class'));
        await p.ans(cf(p, {row: 0, turn: 106, stamp: 's2'}));
        o.c = p.now(); o.same = p.mid.querySelector('.now') === n;
        await p.ans(cf(p, {row: 0, ended: 0, turn: 106, subs: [2, 3], stamp: 's3'}));
        o.d = p.now(); out.push(o);
      }
      return out;
    """)
    assert r[0] == r[1] == {
        "a": ["작업 중", "생각하는 중 — 다음 도구나 답을 쓴다", "턴 1분 40초", "k ok"],
        "b": ["조용함", "새 줄이 없다 — 연결은 이어져 있다", "1분 1초 · 턴 1분 46초", "k ink"],
        "c": ["작업 중", "생각하는 중 — 다음 도구나 답을 쓴다", "턴 1분 46초"], "same": True,
        "d": ["작업 중", "하위 작업 2개를 기다리는 중", "하위 작업 0초"]}


def test_now_line_names_the_oldest_running_tool():
    """도구 둘이 함께 돌면 세는 것은 먼저 부른 쪽이다. 서버의 지금 줄은 나중 것을 싣고 온다 — 명령은 흐름의 그 도구 줄에서 읽는다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), t = p.srv(), row = function(id, n, c){ return '<div class="ln tool run" data-k="t:' + id + '" data-h="1"><span class="tn">' + n
        + '</span><code class="cmd">' + c + '</code></div>'; };
      var d = '<span class="tn">Read</span><code class="cmd">b.py</code>', sec = function(ago){
        return '<span class="sec"><b data-tk="up" data-t0="' + (t - ago * 1000) + '"></b></span>'; };
      await p.ans(cf(p, {row: 3, turn: 60, tools: [['a', 'Bash', 30], ['b', 'Read', 3]], d: d, sec: sec(3), log: row('a', 'Bash', 'pytest -q') + row('b', 'Read', 'b.py')}));
      var two = p.now();
      await p.ans(cf(p, {row: 0, turn: 60, tools: [['b', 'Read', 3]], d: d, sec: sec(3), h: 'M2', stamp: 's2'}));
      return [two, p.now(), p.subw.textContent];
    """)
    assert r == [["작업 중", "Bashpytest -q", "30초 · 턴 1분"], ["작업 중", "Readb.py", "3초 · 턴 1분"], "작업 중 · 1분 · #7"]


def test_panels_on_one_page_judge_on_their_own():
    """한 쪽에 패널이 둘이면 연결과 판정도 둘이다 — 한쪽이 끊겨도 다른 쪽은 그대로다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), q = cbBoot();                      /* 주기는 `ivs` 에 함께 쌓이지만 시계는 저마다 흐른다 */
      var mine = ivs.slice(); await p.ans(cf(p, {row: 0, turn: 0})); await q.ans(cf(q, {row: 0, turn: 0}));
      ivs = [mine[0]]; await p.go(31);
      ivs = [mine[1]]; await q.go(20); await q.ans(); await q.go(11);
      return [p.subw.textContent, q.subw.textContent];
    """)
    assert r == ["상태 모름 · #7", "작업 중 · 31초 · #7"]


# ── 이슈 #20026 — 상태 점과 움직임(`marks`·`motion`), 흐름 끝줄, 도는 줄의 글, 화면 읽기 ──────────────────────────────────

_MARKS = _CONN + r"""
/* 폰·움직임 줄이기를 시험이 고르는 화면 — `animate` 는 건 움직임을 `anims` 에 쌓고 시각은 가짜 시계다. 흐름 상자는 높이 500 이고 끝까지
   `p.gap` 만큼 남았다 */
var anims = [], inner = [];
function mb(opts){
  opts = opts || {};
  var mq = {phone: {matches: opts.phone !== false, ls: []}, rm: {matches: !!opts.rm, ls: []}};
  Object.keys(mq).forEach(function(k){ mq[k].addEventListener = function(t, f){ this.ls.push(f); };
    mq[k].removeEventListener = function(t, f){ this.ls = this.ls.filter(function(g){ return g !== f; }); }; });
  var live = new E('div', {'class': 'sc-live', role: 'status'}), heard = [];
  Object.defineProperty(live, 'textContent', {set: function(v){ heard.push(v); }});
  var p = cbBoot({pre: function(p, win){
    win.matchMedia = function(q){ return /reduced/.test(q) ? mq.rm : mq.phone; };
    p.a.root.sel['.sc-live'] = live;
    p.w.doc.timeline = {}; Object.defineProperty(p.w.doc.timeline, 'currentTime', {get: function(){ return p.w.clock - 1000000; }});
    p.gap = 0; p.body.clientHeight = 500; p.body.scrollHeight = 1500;
    Object.defineProperty(p.body, 'scrollTop', {get: function(){ return 1000 - p.gap; }, set: function(v){ p.gap = Math.max(0, 1000 - v); }});
    p.body.addEventListener = function(t, f){ if (t === 'scroll') p.onscroll = f; };
  }});
  E.prototype.animate = function(kf, opt){
    var a = {el: this, opt: opt, n: opt.iterations, startTime: null, dead: false, cancel: function(){ a.dead = true; },
             effect: {updateTiming: function(t){ a.n = t.iterations; }}};
    if (opt.pseudoElement === '::after') anims.push(a); else inner.push(a);       /* 한 자리에 테 둘 — 세는 것은 바깥 테다 */
    if (kf.some(function(k){ return Object.keys(k).some(function(x){ return !/^(opacity|offset|easing)$/.test(x); }); })) throw new Error('opacity 밖');
    return a;
  };
  p.mq = mq; p.heard = heard;
  p.set = function(k, v){ mq[k].matches = v; mq[k].ls.slice().forEach(function(f){ f({}); }); };
  p.scroll = function(g){ p.gap = g; p.onscroll(); };
  /* 지금 도는 움직임 — [자리, 시작, 되풀이 수] */
  p.run = function(){ var t = p.w.doc.timeline.currentTime;
    return anims.filter(function(a){ return !a.dead && t < a.startTime + a.n * a.opt.duration; }).map(function(a){
      var ln = a.el.closest('.ln'), at = a.el.closest('.tk-tail') ? 'tail' : ln ? 'row:' + ln.getAttribute('data-k') : a.el.closest('.now') ? 'now' : a.el === p.dot ? 'head' : '?';
      return [at, a.startTime, a.n]; }); };
  p.where = function(){ return p.run().map(function(x){ return x.slice(0, 2); }); };
  p.mk = function(el){ var m = el && el.querySelector('.mk'); return m ? m.getAttribute('class') : null; };
  p.tail = function(){ var t = p.body.querySelector('.tk-tail'); return t && !t.hidden ? [t.textContent, p.mk(t), t.getAttribute('class')] : null; };
  p.row = function(id){ var d = p.body.querySelector('[data-k="t:' + id + '"]').querySelector('.dur'), s = d.children[0];
    return [d.textContent, p.mk(d), s ? s.getAttribute('class') : '']; };
  return p;
}
function trow(id, h, cls, dur){ return '<div class="ln tool ' + (cls === undefined ? 'run' : cls) + '" data-k="t:' + id + '" data-h="' + (h || 1)
  + '"><span class="tn">Bash</span><code class="cmd">c</code><span class="dur">' + (dur || '도는 중') + '</span></div>'; }
"""


def test_phone_flow_end_carries_the_mark_and_only_one_place_moves():
    """폰 — 도구가 없으면 `.sc-log` 바로 뒤 끝줄에, 도구가 돌면 받는 세션의 맨 아래 도는 줄에 점이 선다(둘이 함께 서지 않는다). 줄이 갈려
    노드가 바뀌어도, 올려 읽어 머리로 자리가 옮겨도 움직임은 하나이고 시작 시각이 같다. 안 움직이는 머리 점은 점과 테로 서 있다."""
    r = _run(_MARKS + r"""
      var p = mb(), o = {}, SAY = '<div class="ln say" data-k="m1" data-h="1"></div>';
      await p.ans(cf(p, {row: 1, turn: 30, log: SAY}));
      o.think = [p.tail(), p.body.querySelector('.sc-log').nextSibling === p.body.querySelector('.tk-tail'), p.dot.getAttribute('class'), p.run()];
      await p.go(3);
      /* 다른 세션의 도는 줄(x)이 더 아래에 있다 — 받는 세션의 것이 아니라 점이 안 선다 */
      var tools = [['a', 'Bash', 1], ['b', 'Bash', 1]], rows = function(h){ return SAY + trow('a', h) + trow('b', h) + trow('x', h); };
      await p.ans(cf(p, {row: 1, turn: 33, tools: tools, log: rows(1), stamp: 's2'}));
      o.tool = [p.tail(), p.row('a'), p.row('b'), p.row('x'), p.where()];
      var was = p.body.querySelector('[data-k="t:b"]');
      await p.ans(cf(p, {row: 0, turn: 33, tools: tools, log: rows(2), stamp: 's3'}));
      o.swap = [p.body.querySelector('[data-k="t:b"]') !== was, p.where()];
      p.scroll(23); o.at23 = p.where();
      p.scroll(24); o.up = [p.where(), p.dot.getAttribute('class'), p.row('b')];
      p.scroll(0); o.down = [p.where(), p.dot.getAttribute('class')];
      await p.ans(cf(p, {row: 0, turn: 33, log: SAY, stamp: 's4'}));
      o.again = [p.tail()[0], p.where(), p.body.querySelectorAll('.tk-tail').length];
      o.pair = anims.length > 4 && inner.length === anims.length && anims.every(function(a, i){ var b = inner[i];       /* 두 테는 한 몸이다 */
        return a.el === b.el && a.startTime === b.startTime && a.n === b.n && a.dead === b.dead; });
      return o;
    """)
    assert r["think"] == [["생각하는 중", "mk ok", "tk-tail"], True, "tk-dot mk ok ring", [["tail", 0, 30]]]   # 신호 60초까지 서른 번
    assert r["tool"] == [None, ["도는 중", None, ""], ["도는 중", "mk ok", "rn"], ["도는 중", None, ""], [["row:t:b", 0]]]
    assert r["swap"] == [True, [["row:t:b", 0]]] and r["at23"] == [["row:t:b", 0]]
    assert r["up"] == [[["head", 0]], "tk-dot mk ok", ["도는 중", "mk ok ring", "rn"]]
    assert r["down"] == [[["row:t:b", 0]], "tk-dot mk ok ring"]
    assert r["again"] == ["생각하는 중", [["tail", 0]], 1] and r["pair"] is True


def test_call_row_takes_the_moving_mark_and_gives_it_back():
    """통화 줄이 맡긴 일의 기다림을 보이는 동안(이슈 #20871, `scApi.mark`) 움직이는 점은 그 칸 하나이고 흐름 끝의 점은 선 채로 둔다. 도구 하나가
    오래 돌면 되풀이하지 않고, 상태를 모르면 빈 고리로 멎고, 칸이 비키면 흐름 끝으로 돌아간다."""
    r = _run(_MARKS + r"""
      var p = mb(), o = {}, d = new E('i', {'class': 'mk'}), api = p.a.root.scApi, see = function(){ return [p.where().map(function(x){ return x[0]; }), d.getAttribute('class'), p.tail()[1]]; };
      await p.ans(cf(p, {row: 1, turn: 30, log: '<div class="ln say" data-k="m1" data-h="1"></div>'}));
      o.before = see();
      api.mark(d, 'go'); o.go = see();
      api.mark(d, 'still'); await p.go(2.1); o.still = see();
      api.mark(d, 'open'); o.open = see();
      api.mark(null, ''); o.back = see();
      return o;
    """)
    assert r["before"] == [["tail"], "mk", "mk ok"]
    assert r["go"] == [["?"], "mk ok", "mk ok ring"]
    assert r["still"] == [[], "mk ok", "mk ok ring"]
    assert r["open"] == [[], "mk open", "mk ok ring"]
    assert r["back"] == [["tail"], "mk open", "mk ok"]


def test_motion_ends_by_itself_and_stops_at_once_when_quiet_lost_hidden_or_detached():
    """움직임은 신호 60초에서 저절로 선다 — 되풀이 수로 걸어 두어 스크립트가 멈춰 있어도 그때의 맥박까지만 돈다. 응답 25초는 1초 주기가
    보고 도는 맥박까지로 줄인다. 조용함·끊김·
    숨은 탭·문서에서 떨어진 뿌리는 바로 걷는다."""
    r = _run(_MARKS + r"""
      var o = {}, p = mb();
      await p.ans(cf(p, {row: 50, turn: 60}));
      o.lease = p.run();                                                 /* 남은 10초 = 다섯 번 */
      p.w.clock += 10000; o.alone = p.run(); p.w.clock -= 10000;         /* 타이머가 안 돌아도 선다 */
      await p.go(10.5); o.quiet = [p.run(), p.tail(), p.dot.getAttribute('class')];
      await p.ans(cf(p, {row: 0, turn: 70, stamp: 's2'})); o.woke = p.run()[0][0];
      await p.go(5); p.w.show(true); await flush(); o.hidden = p.run();
      p.w.show(false); await flush(); o.back = [p.run(), p.tail()[1]];
      await p.ans(cf(p, {row: 0, turn: 76, stamp: 's3'})); o.ans = p.run().length;
      p.w.fail(p.w.lastLoad(), 'x'); await flush(); o.lost = [p.run(), p.tail(), p.dot.getAttribute('class')];
      await p.go(5); await p.ans(cf(p, {row: 0, turn: 81, stamp: 's4'})); o.re = p.run().length;
      p.a.root.isConnected = false; await p.go(1); o.gone = [p.run(), p.mq.rm.ls.length];
      anims = []; ivs = []; p = mb();
      await p.ans(cf(p, {row: 0, turn: 0})); await p.go(24.9); o.t249 = p.run();
      await p.go(0.5); o.late = [p.run(), p.tail()[1]];                  /* 25초에 돌던 맥박은 마친다 */
      await p.go(0.7); o.late2 = p.run();
      return o;
    """)
    assert r["lease"] == [["tail", 0, 5]] and r["alone"] == []
    assert r["quiet"] == [[], ["새 줄이 없다 — 연결은 이어져 있다", "mk ink open", "tk-tail tk-q"], "tk-dot mk ink open"]
    assert r["woke"] == "tail" and r["hidden"] == [] and r["back"] == [[], "mk ok"] and r["ans"] == 1
    assert r["lost"] == [[], None, "tk-dot mk open"] and r["re"] == 1
    assert r["gone"] == [[], 0]
    assert r["t249"] == [["tail", 0, 30]] and r["late"] == [[["tail", 0, 13]], "mk ok"] and r["late2"] == []


def test_unchanged_answers_do_not_touch_the_running_motion():
    """새 줄이 없는 동안은 응답(304)이 와도 걸린 움직임을 고치지 않는다 — 고치면 그때마다 스타일을 다시 계산한다(합격선 0, 독립 확인 1회차).
    새 줄이 오면 그만큼 늘린다."""
    r = _run(_MARKS + r"""
      var o = {}, p = mb(), n = 0;
      await p.ans(cf(p, {row: 0, turn: 5}));
      anims.forEach(function(a){ var f = a.effect.updateTiming; a.effect.updateTiming = function(x){ n++; return f.call(this, x); }; });
      var k = anims.length;
      await p.go(20); await p.ans(); await p.go(20); await p.ans(); await p.go(15);
      o.still = [n, anims.length - k, p.run()];
      await p.ans(cf(p, {row: 0, turn: 60, stamp: 's2'})); o.more = [n > 0, p.run()[0][2] > 30];
      return o;
    """)
    assert r["still"] == [0, 0, [["tail", 0, 30]]]
    assert r["more"] == [True, True]


def test_confirm_pulse_follows_the_judgment_after_the_answer_at_most_once_in_20s():
    """긴 도구(1분 뒤)는 서버가 답할 때 한 번만 번진다 — 304 에도 번지고, 5초 폴링이어도 20초에 한 번이고, 응답 없이 시간만 흐르면 안 번진다.
    응답이 새 신호를 싣고 왔으면 되풀이 움직임이고, 조용함이 된 응답이면 안 번진다(응답을 얹은 판정이 정한다)."""
    r = _run(_MARKS + r"""
      var o = {}, p = mb(), long = function(x){ return cf(p, Object.assign({row: 100, turn: 120, tools: [['a', 'Bash', 100]], log: trow('a')}, x)); };
      var poll = async function(n){ for (var i = 0; i < n; i++) { await p.go(5); await p.ans(); } };
      await p.ans(long());
      o.first = [p.run(), p.row('a')[1], p.dot.getAttribute('class')];
      await p.go(3); o.rest = [p.run(), anims.length];
      await p.go(16.9); await p.ans(); o.t20 = [p.run()[0][2], anims.length];        /* 19.9초 — 304. 조금 일찍 와도 건너뛰지 않는다 */
      await p.go(23); o.silent = anims.length;                                       /* 20초가 지났어도 답이 없으면 안 번진다 */
      await p.ans(long({wait: 0, stamp: 's2'})); var n0 = anims.length;
      await poll(8); o.poll = anims.length - n0;                                     /* 40초 동안 여덟 번 답했다 */
      p.scroll(300); await poll(4); o.head = anims[anims.length - 1].el === p.dot;   /* 올려 읽는 중이면 머리 점이 번진다 */
      p.scroll(0); await p.go(5);
      await p.ans(long({row: 1, stamp: 's3'})); o.move = p.run()[0][2] > 1;
      anims = []; ivs = []; p = mb(); await p.ans(long({row: 590, tools: [['a', 'Bash', 590]]})); o.near = anims.length;
      await p.go(19.5); await p.ans(); o.quiet = [anims.length, p.row('a')];
      return o;
    """)
    assert r["first"] == [[["row:t:a", 0, 1]], "mk ok", "tk-dot mk ok"]
    assert r["rest"] == [[], 1] and r["t20"] == [1, 2] and r["silent"] == 2
    assert r["poll"] == 2 and r["head"] is True and r["move"] is True
    assert r["near"] == 1 and r["quiet"] == [1, ["도는 중", "mk ink open", "rn tk-q"]]


def test_reduced_motion_is_zero_animation_and_follows_the_setting_while_open():
    """움직임 줄이기 — 건 움직임 0 이고 세 모양(선 점과 테·찬 점·빈 고리)으로 같은 뜻이다. 연 채로 기기 설정이 바뀌면 곧바로 따른다."""
    r = _run(_MARKS + r"""
      var p = mb({rm: true}), o = {};
      await p.ans(cf(p, {row: 1, turn: 30})); o.prog = [p.tail()[1], p.dot.getAttribute('class')];
      await p.ans(cf(p, {row: 90, turn: 100, tools: [['a', 'Bash', 90]], log: trow('a'), stamp: 's2'})); o.alive = p.row('a')[1];
      await p.ans(cf(p, {row: 90, turn: 100, stamp: 's3'})); o.open = p.tail()[1];
      await p.ans(cf(p, {row: 1, turn: 30, stamp: 's4'}));
      o.n = anims.length;
      p.set('rm', false); o.on = [p.run().length, p.tail()[1]];
      p.set('rm', true); o.off = [p.run().length, p.tail()[1]];
      return o;
    """)
    assert r == {"prog": ["mk ok ring", "tk-dot mk ok ring"], "alive": "mk ok", "open": "mk ink open", "n": 0,
                 "on": [1, "mk ok"], "off": [0, "mk ok ring"]}


def test_wide_window_moves_the_now_line_and_keeps_the_flow_plain():
    """넓은 창 — 지금 줄의 아이콘 자리에 점이 서고 거기만 움직인다. 끝줄과 도구 줄의 점은 없고, 조용하면 도는 줄도 초록이 아니다. 이름이 바뀌어
    점의 노드가 갈려도 박자는 이어진다. 쉬는 중·불러오는 중은 아이콘이다. 폭이 폰으로 바뀌면 자리를 옮긴다."""
    r = _run(_MARKS + r"""
      var p = mb({phone: false}), o = {}, T = {tools: [['a', 'Bash', 1]], log: trow('a')}, n = function(){ return p.mid.querySelector('.now').querySelector('.k'); };
      await p.ans(cf(p, Object.assign({row: 1, turn: 30}, T)));
      o.work = [p.mk(n()), n().querySelectorAll('.msr').length, p.tail(), p.row('a'), p.where()];
      await p.go(1);
      await p.ans(cf(p, Object.assign({row: 1, turn: 31, sub: 'stop', word: '멈추는 중', stamp: 's2', h: 'M2'}, T)));
      o.stop = [n().textContent, p.where()];
      p.set('phone', true); o.phone = [p.where(), p.mk(n())];
      p.set('phone', false);
      await p.ans(cf(p, {row: 700, turn: 800, tools: [['a', 'Bash', 700]], log: trow('a'), stamp: 's3', h: 'M3'}));
      o.quiet = [p.mk(n()), p.row('a'), p.run()];
      p.w.show(true); p.w.show(false); await p.go(1.2); o.load = [n().textContent, p.mk(n()), p.row('a')];
      await p.ans(cf(p, {kind: 'idle', tone: 'idle', word: '쉬는 중', stamp: 's4', h: 'M4'}));
      o.idle = [n().textContent, p.mk(n()), p.run()];
      return o;
    """)
    assert r["work"] == ["mk ok", 0, None, ["도는 중", None, ""], [["now", 0]]]
    assert r["stop"] == ["멈추는 중", [["now", 0]]]
    assert r["phone"] == [[["row:t:a", 0]], "mk ok ring"]
    assert r["quiet"] == ["mk ink open", ["도는 중", None, "tk-q"], []]
    assert r["load"] == ["sync불러오는 중", None, ["불러오는 중", None, "off"]]
    assert r["idle"] == ["progress_activity쉬는 중", None, []]                 # 시험 조각의 아이콘 이름 — 서버가 그린 것을 그대로 둔다


def test_lost_tool_rows_say_unknown_and_come_back():
    """끊기면 머리·바닥·도구 줄이 한 말을 한다(판단 11) — 다른 세션의 도는 줄도 「상태 모름」이다. 304 로 다시 닿으면 노드 그대로 되돌린다.
    받는 세션을 바꾼 직후의 「불러오는 중」은 그려 둔 흐름을 안 건드린다."""
    r = _run(_MARKS + r"""
      var p = mb(), o = {};
      await p.ans(cf(p, {row: 1, turn: 30, tools: [['a', 'Bash', 1]], log: trow('a') + trow('x') + trow('e', 1, '', '3초')}));
      var row = p.body.querySelector('[data-k="t:a"]'), all = function(){ return [p.row('a'), p.row('x'), p.row('e')]; };
      p.w.fail(p.w.lastLoad(), 'x'); await flush(); o.lost = all(); o.ph = p.a.ta.placeholder;
      await p.go(5); await p.ans(); o.back = [all(), p.body.querySelector('[data-k="t:a"]') === row];
      p.w.emit(p.a.sel, 'change'); o.sw = [p.row('a'), p.subw.textContent];
      return o;
    """)
    off = ["상태 모름", None, "off"]
    assert r["lost"] == [off, off, ["3초", None, ""]] and r["ph"] == "상태를 모른 채 보낸다"
    assert r["back"] == [[["도는 중", "mk ok", "rn"], ["도는 중", None, ""], ["3초", None, ""]], True]
    assert r["sw"] == [["도는 중", None, ""], "불러오는 중 · #7"]


def test_folded_batch_row_hands_the_motion_to_the_header():
    """묶음 보기는 배치 세션의 줄을 숨긴다(판단 58) — 거기 단 점은 안 보이니 머리 점이 움직인다."""
    r = _run(_MARKS + r"""
      var p = mb();
      await p.ans(cf(p, {row: 1, turn: 30, tools: [['a', 'Bash', 1]], log: trow('a').replace('<div ', '<div data-fold="aaaa1111" ')}));
      return [p.row('a'), p.where()];
    """)
    assert r == [["도는 중", None, ""], [["head", 0]]]


def test_composer_hint_follows_the_judgment():
    """판단 12 — 조용함·상태 모름·턴이 끝난 하위 작업은 판정의 안내, 그 밖은 지금 줄 종류의 안내 그대로다."""
    r = _run(_MARKS + r"""
      var p = mb(), o = [], ph = function(){ o.push(p.a.ta.placeholder); };
      await p.ans(cf(p, {row: 55, turn: 60})); ph();
      await p.go(6); ph();
      await p.ans(cf(p, {row: 0, turn: 66, ended: 0, subs: [2, 3], stamp: 's2'})); ph();
      await p.ans(cf(p, {row: 0, turn: 0, stamp: 's3'})); ph();
      return o;
    """)
    assert r == ["도구 뒤에 끼어 읽힌다", "세션이 움직이면 읽는다", "보내면 바로 읽는다", "도구 뒤에 끼어 읽힌다"]


def test_screen_reader_hears_only_a_changed_first_word():
    """첫 낱말이 바뀔 때만 한 번 읽는다 — 초, 점과 테에서 찬 점으로 바뀌는 것, 확인 맥박, 도구가 바뀌는 것은 안 읽는다."""
    r = _run(_MARKS + r"""
      var p = mb(), wait = async function(n){ for (var i = 0; i < n; i++) { await p.go(20); await p.ans(); } };
      await p.ans(cf(p, {row: 0, turn: 0}));
      await p.go(5); await p.ans(cf(p, {row: 0, turn: 5, stamp: 's2', tools: [['a', 'Bash', 0]], log: trow('a')}));
      await wait(5);                                                                /* 1분 40초 — 찬 점과 확인 맥박 */
      await p.ans(cf(p, {row: 0, turn: 105, stamp: 's3'}));
      await wait(4);                                                                /* 조용함 */
      await p.ans(cf(p, {row: 0, turn: 185, stamp: 's4'}));
      p.w.fail(p.w.lastLoad(), 'x'); await flush(); await p.go(5);
      await p.ans(cf(p, {kind: 'idle', tone: 'idle', word: '쉬는 중', stamp: 's5', h: 'M9'}));
      return p.heard;
    """)
    assert r == ["작업 중", "조용함 — 새 줄이 없다", "작업 중", "상태 모름", "쉬는 중"]


def test_subtitle_marks_the_first_word_and_wraps_the_context_apart():
    """첫 낱말(과 거기 붙는 시간)만 굵고 색이 있다. 「컨텍스트 N%」는 제 덩이라 CSS 가 통째로 뺄 수 있다(판단 20)."""
    r = _run(_MARKS + r"""
      var p = mb(), o = [], b = function(){ var x = p.subw.querySelector('b'); o.push(x.textContent, x.getAttribute('class')); };
      p.subs.innerHTML = '<div class="sc-sl"><span class="sl-u">컨텍스트 9%</span></div>';
      await p.ans(cf(p, {row: 1, turn: 109})); o.push(p.subw.textContent, p.subw.querySelector('.cx').textContent); b();
      await p.ans(cf(p, {row: 74, turn: 180, stamp: 's2'})); b();
      return o;
    """)
    assert r == ["작업 중 · 1분 49초 · #7 · 컨텍스트 9%", " · 컨텍스트 9%", "작업 중", "ok", "조용함 1분 14초", "ink"]


# ── 이슈 #20124 — 백그라운드 작업 줄(폰 끝줄 단추와 데스크톱 작업 줄) ────────────────────────────────────────────────────

_BG = _MARKS + r"""
/* 시안 「세 종류가 섞였다」 — 하위 작업 slow 가 명령 slp 를 띄우고 기다린다 */
var MIX = [{id: 'cnt', kind: 'shell', name: '숫자를 천천히 센다', t0: 90}, {id: 'tick', kind: 'monitor', name: '째깍 지켜보기', t0: 82},
           {id: 'slow', kind: 'agent', name: '느린 하위 작업', t0: 75}, {id: 'slp', kind: 'shell', name: 'sleep 200', t0: 61, by: 'slow'}];
var ONE = [{id: 'b', kind: 'shell', name: 'bash bake.sh after', mono: true, t0: 131}];
function bgb(opts){
  var p = mb(opts);
  p.bgt = function(){ return p.body.querySelector('.tk-bgt'); };
  p.bgl = function(){ return p.bgslot.querySelector('.tk-bgl'); };
  /* 보이는 줄 — [글 칸들, 점, 첫 그림 이름] */
  function seen(b){ if (!b || b.hidden) return null; var i = b.querySelector('.msr');
    return [b.children.filter(function(c){ return !c.matches('.msr') && !c.matches('.ic'); }).map(function(c){ return c.textContent; }), p.mk(b), i ? i.textContent : '']; }
  p.ph = function(){ return seen(p.bgt()); };
  p.dk = function(){ return seen(p.bgl()); };
  p.wait = function(bg, x){ return cf(p, Object.assign({kind: 'shell', row: 0, turn: 40, ended: 0, bg: bg}, x)); };
  return p;
}
"""


def test_phone_tail_names_what_the_session_waits_for():
    """판단 1·21 — 기다리는 동안 끝줄은 단추 한 줄이고 거기에만 점이 서서 움직인다. 옛 끝줄은 없다."""
    r = _run(_BG + r"""
      var p = bgb(), o = {}, b;
      await p.ans(p.wait(MIX)); b = p.bgt();
      o.mix = p.ph(); o.run = p.where(); o.tails = p.body.querySelectorAll('.tk-tail').filter(function(x){ return !x.hidden; }).length;
      o.at = p.body.querySelector('.sc-log').nextSibling === b;
      o.attr = [b.tagName].concat(['class', 'type', 'data-bgo', 'aria-haspopup', 'aria-expanded', 'title'].map(function(a){ return b.getAttribute(a); }));
      o.head = p.subw.textContent; o.desk = p.dk();
      b.setAttribute('aria-expanded', 'true');                                   /* 판이 열렸다 — 다시 그려도 그대로다 */
      await p.go(1); await p.ans(p.wait(ONE, {stamp: 's2'}));
      o.one = [p.ph(), p.bgt() === b, b.getAttribute('aria-expanded'), b.getAttribute('title'), b.querySelector('.nm').getAttribute('class')];
      return o;
    """)
    assert r["mix"] == [["기다리는 중 ·", "느린 하위 작업", "외 2개"], "mk ok", "expand_less"]
    assert r["run"] == [["tail", 0]] and r["tails"] == 1 and r["at"] is True
    assert r["attr"] == ["BUTTON", "tk-tail tk-bgt", "button", "", "dialog", "false", "느린 하위 작업"]
    assert r["head"] == "작업 중 · 백그라운드 작업 3개 · #7" and r["desk"] is None
    assert r["one"] == [[["기다리는 중 ·", "bash bake.sh after"], "mk ok", "expand_less"], True, "true", "bash bake.sh after", "nm mono"]


def test_phone_line_stands_below_the_state_line_while_the_session_works():
    """판단 3·22 — 도구를 돌거나 생각하거나 질문 카드가 선 동안은 상태 줄이 그대로이고 그 아래 「백그라운드 · 이름」이 점 없이 선다.
    앞에서 부른 하위 작업을 기다리면 도구 줄이 남고 점은 끝줄에만 선다."""
    r = _run(_BG + r"""
      var p = bgb(), o = {}, T = {tools: [['a', 'Bash', 1]], log: trow('a')}, next = function(){ return p.body.querySelector('.sc-log').nextSibling; };
      await p.ans(cf(p, Object.assign({row: 1, turn: 30, bg: MIX}, T)));
      o.tool = [p.row('a'), p.ph(), p.where()];
      await p.ans(cf(p, {row: 0, turn: 30, bg: MIX.slice(2), stamp: 's2'}));
      o.think = [next().textContent, next().nextSibling === p.bgt(), p.ph(), p.where()];
      await p.ans(cf(p, {row: 0, turn: 30, bg: MIX.slice(2), stamp: 's3', h: 'M2', mid: '<div class="cq" data-tid="q"></div>'}));
      o.card = [p.ph(), p.subw.textContent];
      await p.ans(cf(p, {row: 2, turn: 30, tools: [['g', 'Agent', 2]], log: trow('g'), subs: [1, 1], bg: MIX.slice(2, 3), stamp: 's4', h: 'M3'}));
      o.fore = [p.row('g'), p.ph(), p.where().map(function(x){ return x[0]; })];
      return o;
    """)
    assert r["tool"] == [["도는 중", "mk ok", "rn"], [["백그라운드 ·", "느린 하위 작업", "외 2개"], None, "hourglass_top"], [["row:t:a", 0]]]
    line = [["백그라운드 ·", "느린 하위 작업"], None, "group"]
    assert r["think"] == ["생각하는 중", True, line, [["tail", 0]]]
    assert r["card"] == [line, "답 기다림 · #7"]
    assert r["fore"] == [["도는 중", None, ""], [["기다리는 중 ·", "느린 하위 작업"], "mk ok", "expand_less"], ["tail"]]


def test_desktop_line_lists_the_names_and_counts_one():
    """판단 8 — 넓은 창은 바닥 칸의 작업 줄 하나다. 여럿이면 수와 이름 전부, 하나면 돈 시간이고 초는 그 칸만 바뀐다(속을 갈면 누르던
    단추의 누름이 사라진다). 점과 움직임은 지금 줄에만 있다."""
    r = _run(_BG + r"""
      var p = bgb({phone: false}), o = {}, b, nm, n = function(){ return p.mid.querySelector('.now').querySelector('.k'); };
      await p.ans(p.wait(MIX)); b = p.bgl();
      o.mix = [p.dk(), p.ph(), p.now(), p.where()];
      o.attr = [b.tagName].concat(['class', 'type', 'data-bgo', 'aria-haspopup', 'aria-expanded'].map(function(a){ return b.getAttribute(a); }));
      await p.ans(p.wait(ONE, {stamp: 's2'})); nm = b.querySelector('.nm');
      o.one = [p.dk(), b.querySelector('.tm').getAttribute('aria-hidden'), nm.querySelectorAll('.mono').length];
      await p.go(3); o.later = [p.dk()[0][2], b === p.bgl(), nm === b.querySelector('.nm')];
      p.set('phone', true); o.phone = [p.dk(), !!p.ph()];
      p.set('phone', false); o.back = [!!p.dk(), p.ph(), b === p.bgl(), p.bgslot.children.length];
      await p.ans(cf(p, {row: 0, turn: 5, bg: MIX.slice(2), tools: [['a', 'Bash', 1]], log: trow('a'), stamp: 's3'}));
      o.tool = [p.dk(), p.mk(n())];
      return o;
    """)
    names = "느린 하위 작업, 째깍 지켜보기, 숫자를 천천히 센다"
    assert r["mix"] == [[["백그라운드 작업 3개", names, ""], None, "hourglass_top"], None,
                        ["작업 중", "아래 작업이 끝나기를 기다리는 중", "기다린 지 0초"], [["now", 0]]]
    assert r["attr"] == ["BUTTON", "tk-bgl", "button", "", "dialog", "false"]
    assert r["one"] == [[["백그라운드 작업", "bash bake.sh after", "2분 11초"], None, "build"], "true", 1]
    assert r["later"] == ["2분 14초", True, True]
    assert r["phone"] == [None, True] and r["back"] == [True, None, True, 1]
    assert r["tool"] == [[["하위 작업", "느린 하위 작업", "1분 15초"], None, "group"], "mk ok"]


def test_no_line_when_lost_off_empty_or_unknown():
    """판단 18 — 끊김, 꺼짐, 도는 것이 없음, 목록을 모름이면 줄이 없다. 기다리는데 목록을 모르면 옛 글이 옛 자리에 선다.
    다시 닿으면 같은 노드가 돌아온다. 받는 세션을 바꾸면 옛 세션의 줄이 걷힌다."""
    r = _run(_BG + r"""
      var out = [];
      for (var phone of [true, false]) {
        ivs = []; var p = bgb({phone: phone}), o = {}, v = phone ? p.ph : p.dk, at = phone ? p.bgt : p.bgl, b;
        var old = function(){ var t = p.body.querySelector('.tx'); t = t && t.parent; return t && !t.hidden ? t.textContent : null; };
        await p.ans(p.wait(MIX)); b = at(); o.on = [!!v(), old()];
        p.w.fail(p.w.lastLoad(), 'x'); await flush(); o.lost = [v(), old()];
        await p.go(5); await p.ans(); o.back = [!!v(), at() === b];
        await p.ans(p.wait([], {stamp: 's2'})); o.empty = [v(), old()];
        await p.ans(p.wait(null, {stamp: 's3'})); o.unknown = [v(), old()];
        await p.ans(p.wait(MIX, {stamp: 's4'})); o.again = [at() === b, old()];
        p.w.emit(p.a.sel, 'change'); o.sw = v();
        await p.ans(p.wait(MIX, {stamp: 's5'})); await p.ans(cf(p, {kind: 'gone', tone: 'idle', word: '종료됨', bg: [], stamp: 's6', h: 'M9'})); o.gone = v();
        out.push(o);
      }
      return out;
    """)
    for o, text in zip(r, ("백그라운드 작업이 끝나기를 기다리는 중", None), strict=True):
        assert o == {"on": [True, None], "lost": [None, None], "back": [True, True], "empty": [None, text], "unknown": [None, text],
                     "again": [True, None], "sw": None, "gone": None}


def test_line_does_not_redraw_and_the_mark_stays_one():
    """조각이 같은 목록을 다시 실어 와도 속을 안 간다 — 점의 노드와 움직임이 그대로다. 조용해지면 점만 빈 고리가 된다."""
    r = _run(_BG + r"""
      var p = bgb(), o = {}, m;
      await p.ans(p.wait(MIX)); m = p.bgt().querySelector('.mk');
      await p.go(5); await p.ans(p.wait(MIX.map(function(x){ return Object.assign({}, x, {t0: x.t0 + 5}); }), {row: 5, ended: 5, stamp: 's2'}));
      o.same = [p.bgt().querySelector('.mk') === m, anims.length, p.where()];
      p.scroll(300); o.up = [p.where(), p.mk(p.bgt())]; p.scroll(0);
      await p.ans(p.wait(ONE, {row: 1870, ended: 1870, stamp: 's3'}));
      o.quiet = [p.ph(), p.subw.textContent, p.run()];
      return o;
    """)
    assert r["same"] == [True, 1, [["tail", 0]]]
    assert r["up"] == [[["head", 0]], "mk ok ring"]
    assert r["quiet"] == [[["기다리는 중 ·", "bash bake.sh after"], "mk ink open", "expand_less"], "조용함 · 백그라운드 작업 2분 11초 · #7", []]


def test_one_waiting_text_and_one_moving_dot_whatever_the_state():
    """도는 작업을 아는 채로 탭에 돌아오거나, 깨우거나, 회차가 넘어가거나, 멈추는 동안 — 흐름 끝의 「기다리는 중」은 하나까지이고 움직이는 점도
    하나까지다. 탭에 돌아와 답을 기다리는 1~5초에는 떠날 때의 앞말을 지키고 점만 빈 고리다."""
    r = _run(_BG + r"""
      var out = [];
      for (var phone of [true, false]) {
        ivs = []; anims = [];
        var p = bgb({phone: phone}), o = {}, b = phone ? p.ph : p.dk, max = [0, 0];
        var at = function(){
          var t = phone ? p.body.querySelectorAll('.tk-tail') : [p.mid.querySelector('.now'), p.bgl()];
          max = [Math.max(max[0], t.filter(function(x){ return !x.hidden && /기다리는 중/.test(x.textContent); }).length), Math.max(max[1], p.run().length)];
          var l = b(); return [l && l[0][0], l && l[1], p.run().length];
        };
        var st = async function(x){ await p.ans(cf(p, Object.assign({row: 0, turn: 5, bg: MIX, stamp: 's' + p.w.calls.length, h: 'M' + p.w.calls.length}, x))); return at(); };
        await p.ans(p.wait(MIX)); o.wait = at();
        p.w.show(true); await flush(); await p.go(60); p.w.show(false); await flush(); o.hold = at();
        await p.go(1.2); o.load = at(); await p.go(3); o.load4 = at();
        await p.ans(); o.ans = at();
        o.waking = await st({kind: 'waking', word: '깨우는 중', d: '<span class="txt">이어 띄우는 중</span>'});
        o.relay = await st({kind: 'relay', word: '다음 회차 뜨는 중', d: '<span class="txt">다음 회차를 기다리는 중</span>'});
        o.stop = await st({sub: 'stop', word: '멈추는 중', tools: [['a', 'Bash', 1]], log: trow('a')});
        o.stopw = await st({sub: 'stop', word: '멈추는 중', ended: 0, turn: 9, subs: [1, 1]});
        p.w.show(true); await flush(); await p.go(9); p.w.show(false); await flush(); await p.go(1.2); o.loadw = at();
        await p.go(4); o.lost = at();
        o.max = max; out.push(o);
      }
      return out;
    """)
    ph, dk = r
    assert ph["wait"] == ph["ans"] == ["기다리는 중 ·", "mk ok", 1] and ph["hold"][0] == "기다리는 중 ·"
    assert ph["load"] == ph["load4"] == ph["loadw"] == ["기다리는 중 ·", "mk open", 0]
    for k in ("waking", "relay", "stop"):
        assert ph[k][:2] == ["백그라운드 ·", None], k
    assert ph["stopw"][:2] == ["기다리는 중 ·", "mk ok"] and ph["lost"] == [None, None, 0]
    assert all(dk[k][0] == "백그라운드 작업 3개" for k in dk if k not in ("lost", "max")) and dk["lost"] == [None, None, 0]
    assert ph["max"] == dk["max"] == [1, 1]


def test_state_event_follows_the_task_count():
    """열린 모델 시트는 `tk:state` 로 다시 그린다 — 작업이 시작하거나 끝나 수가 바뀌면 그 사건이 난다. 초만 흐르면 안 난다."""
    r = _run(_BG + r"""
      var n = 0, p = bgb(); p.w.win.CustomEvent = function(t){ this.type = t; }; p.a.root.dispatchEvent = function(e){ if (e.type === 'tk:state') n++; };
      var o = [], see = async function(bg, s){ var k = n; await p.ans(p.wait(bg, {stamp: s})); o.push([n - k, p.a.root.scApi.state().bgN]); };
      await p.ans(p.wait(MIX)); await see(MIX, 's2'); await see(MIX.slice(1), 's3'); await see(ONE, 's4'); await see(ONE, 's5');
      var k = n; await p.go(3); o.push(n - k);
      return o;
    """)
    assert r == [[0, 3], [1, 2], [1, 1], [0, 1], 0]


def test_panel_hears_every_look():
    """판은 초를 스스로 안 센다 — `look` 마다 받는 세션, 목록, 끝, 서버 시계를 받고, 끊기면 시계가 선다. 목록을 모르면 null 이다."""
    r = _run(_BG + r"""
      var p = bgb(), o = {}, got = [], at = p.srv();
      p.w.win.WDTalkBg.look = function(st){ got.push(st); };
      var last = function(){ var s = got[got.length - 1]; return [s.sid === SID, s.items && s.items.length, s.ends, Math.round((s.t - at) / 1000), s.lost, s.gone]; };
      await p.ans(p.wait(MIX, {ends: {z: {status: 'completed', code: 0, at: 1}}})); o.on = last(); o.root = got[0].root === p.a.root;
      await p.go(3); o.tick = last();
      p.w.fail(p.w.lastLoad(), 'x'); await flush(); await p.go(2); o.lost = last();
      await p.go(3); await p.ans(p.wait(null, {stamp: 's2'})); o.unknown = last().slice(1, 3);
      await p.ans(cf(p, {kind: 'gone', tone: 'idle', word: '종료됨', bg: [], stamp: 's3', h: 'M9'})); o.gone = [last()[1], last()[5]];
      return o;
    """)
    ends = {"z": {"status": "completed", "code": 0, "at": 1}}
    assert r["root"] is True and r["on"] == [True, 4, ends, 0, False, False] and r["tick"] == [True, 4, ends, 3, False, False]
    assert r["lost"] == [True, 4, ends, 3, True, False]
    assert r["unknown"] == [None, None] and r["gone"] == [0, True]


def test_model_sheet_counts_the_same_tasks_as_the_line():
    """모델 시트의 「백그라운드 작업 N개」는 줄의 수와 같다 — 셸과 지켜보기도 세고, 산 하위 작업이 띄운 것은 안 센다(판단 5). 목록을 모르면
    (`sig.bg` 가 없다) 하위 작업 수로 센다."""
    r = _run(_BG + "window = {};\n" + ui.TALKMENU_JS + r"""
      var p = bgb({phone: false}), o = {}, M = window.WDTalkMenu, sh = function(id, by){ return {id: id, kind: 'shell', name: id, t0: 9, by: by}; };
      var ag = {id: 'g', kind: 'agent', name: 'g', t0: 5};
      var cut = async function(bg, x){
        await p.ans(p.wait(bg, Object.assign({stamp: 's' + p.w.calls.length}, x)));
        var s = p.a.root.scApi.state(), l = p.dk(); return [M.cutWhat(s.tools, s.bgN, s.shell), l && l[0][0]]; };
      o.mixed = await cut([sh('a'), sh('b'), ag], {subs: [1, 1]});
      o.owned = await cut([sh('a'), sh('b', 'g'), ag], {subs: [1, 1]});
      o.shells = await cut([sh('a'), sh('b')]);
      o.empty = await cut([], {subs: [1, 1]});
      o.unknown = [await cut(null, {subs: [2, 1]}), await cut(null)];
      return o;
    """)
    assert r["mixed"] == ["백그라운드 작업 3개", "백그라운드 작업 3개"]
    assert r["owned"] == r["shells"] == ["백그라운드 작업 2개", "백그라운드 작업 2개"]
    assert r["empty"] == ["백그라운드 작업", None]
    assert r["unknown"] == [["백그라운드 작업 2개", None], ["백그라운드 작업", None]]


def test_fit_asks_stage_kbd():
    """자판 판정은 폰 단계 껍데기에 묻는다(이슈 #20200 판 3 정한 것 6) — 칸 iframe 안에서는 `innerHeight` 와 `visualViewport.height` 가
    같아 자판을 못 잰다. 위층 창이 껍데기(`parent.wdStage.kbd` 가 함수)면 `fit()` 은 그 답으로 `kbd` 를 달고 뗀다. 껍데기가 아니면
    (위층 창이 저 자신 — 끈 폰, `wdStage` 에 `kbd` 가 없는 창 — 데스크톱 칸, 위층 창이 없음) 지금처럼 `innerHeight − vv.height > 120`."""
    r = _run(_CONN + r"""
    function kb(parent, ih, vh){
      var cls = {talk: 1}, vl = {}, out = {};
      var p = cbBoot({pre: function(p, win){
        p.a.root.classList = {contains: function(c){ return !!cls[c]; }, add: function(c){ cls[c] = 1; }, remove: function(c){ delete cls[c]; }};
        win.innerHeight = ih;
        win.visualViewport = {height: vh, offsetTop: 0, scale: 1, addEventListener: function(t, f){ vl[t] = f; }};
        if (parent === 'self') win.parent = win;
        else if (parent === 'selfStage') { win.parent = win; win.wdStage = {go: function(){}}; }
        else if (parent) win.parent = parent;
      }});
      out.first = !!cls.kbd;
      p.flip = function(){ vl.resize(); return !!cls.kbd; };
      out.p = p;
      return out;
    }
    var o = {}, st = {open: true}, shell = {wdStage: {kbd: function(){ return st.open; }}};
    /* 껍데기 칸 — 둘이 같아도(iframe 안) 껍데기가 자판이라 답하면 단다, 아니라 하면 뗀다 */
    var a = kb(shell, 400, 400);
    o.shellOpen = a.first;
    st.open = false; o.shellShut = a.p.flip();
    st.open = true; o.shellAgain = a.p.flip();
    /* 껍데기 답이 높이 차와 거꾸로여도 껍데기를 따른다 */
    st.open = false; o.shellWins = kb(shell, 800, 400).first;
    /* 껍데기가 아닌 창 — 지금처럼 높이 차 */
    o.self = [kb('self', 800, 400).first, kb('self', 800, 700).first];
    o.selfStage = [kb('selfStage', 800, 400).first, kb('selfStage', 800, 700).first];
    o.none = [kb(null, 800, 400).first, kb(null, 800, 700).first];
    o.noKbd = [kb({wdStage: {how: function(){ return 'open'; }}}, 800, 400).first, kb({wdStage: {}}, 800, 700).first];
    var thrower = {}; Object.defineProperty(thrower, 'wdStage', {get: function(){ throw new Error('cross-origin'); }});
    o.cross = [kb(thrower, 800, 400).first, kb(thrower, 800, 700).first];
    return o;
    """)
    assert r == {"shellOpen": True, "shellShut": False, "shellAgain": True, "shellWins": False,
                 "self": [True, False], "selfStage": [True, False], "none": [True, False], "noKbd": [True, False],
                 "cross": [True, False]}, r


# ── 새 세션으로 넘어가기(이슈 #20300) — 소스 대조 ─────────────────────────────────────────────────────────────

def _fn_src(name):
    """`web/sessionchat.js` 맨 위 순수 함수 하나의 글 — 중괄호를 세어 끝까지 자른다."""
    s = ui.SESSIONCHAT_JS
    i = s.index("function " + name + "(")
    j, depth = s.index("{", i), 0
    for k in range(j, len(s)):
        depth += {"{": 1, "}": -1}.get(s[k], 0)
        if depth == 0:
            return s[i:k + 1]
    raise AssertionError(name)


def test_send_timing_first_focus_splits_by_entrance():
    """보내는 때 메뉴 첫 초점(세션 결정) — Ctrl+Shift+Enter 는 「임시저장」(#20289 판단 18), 펼침 칸·서랍 칸·길게 누르기는 보이는
    「지금 …」 줄(#20300 판단 36). 조수 대화의 일하는 중은 키로 열면 바닥 「보내고 기다리기」 그대로다."""
    src = _fn_src("lpFirst")
    r = _node(src + """
      console.log(JSON.stringify([lpFirst(false, 'busy', 'keys'), lpFirst(false, 'idle', 'open'), lpFirst(false, 'busy', 'open'),
                                  lpFirst(false, 'idle', ''), lpFirst(true, 'busy', 'keys'), lpFirst(true, 'idle', 'keys'),
                                  lpFirst(true, 'busy', '')]));""")
    assert r == ["[data-when=kept]", "[data-when=now]", "[data-when=now]", None, "[data-when=after]", "[data-when=kept]", None]
    s = ui.SESSIONCHAT_JS
    assert "whenOpen('keys')" in s                     # Ctrl+Shift+Enter
    assert s.count("whenOpen('open')") == 2            # 펼침 칸·서랍 칸
    assert "lpSet(true, 'open')" in s                  # 길게 누르기


def test_relay_confirm_disables_send_before_anything_else():
    """확인 칸이 선 동안(판단 7·9) — 보내기는 확인 단추로 초점만 옮기고, 보내기 단추·펼침 칸에 `aria-disabled`·`tk-off` 를 단다."""
    send = _fn_src("send")
    body = send[send.index("{") + 1:]
    assert body.index("relayOn") < body.index("btn.disabled")
    assert "relayFocus()" in body[:body.index("btn.disabled")]
    sync = _fn_src("relaySync")
    assert "'aria-disabled'" in sync and "tk-off" in sync and "chev" in sync
    s = ui.SESSIONCHAT_JS
    sub = s[s.index("form.addEventListener('submit'"):]
    assert sub.index("relayOn") < sub.index("stopOn")     # 폰 [멈춤] 꼴도 확인 칸 동안 안 돈다
    assert "relayConfirm:" in s and "confirmSlot:" in s



def test_relay_confirm_redraws_after_code_changes_and_keeps_esc():
    """리뷰 1회차 Minor 1·5·6 — 글 칸을 코드로 바꾸는 길(보낸 것 걷기·고치기 채우기)이 확인 칸을 다시 그리고, 조수 창의 글 칸 Esc
    (`blurOut`)는 확인 칸 동안 비켜 talkrelay.js 가 닫게 둔다. 길게 누르기 메뉴 여는 길(`how`)은 글자다."""
    assert "relayDraw()" in _fn_src("sentClear") and "relayDraw()" in _fn_src("composeFill")
    s = ui.SESSIONCHAT_JS
    blur = s[s.index("if (secwin && ta && ta.addEventListener)"):]
    blur = blur[:blur.index("w.blurOut()")]
    assert "relayOn" in blur
    assert "lpPress(!!" not in s and "lpPress(e && e.type === 'keydown' ? 'keys' : '')" in s
    doc_s = s[s.index("Ctrl+S 는 대화 면 어디서나 임시저장이다"):]
    doc_s = doc_s[:doc_s.index("schedSend('kept', '')")]
    assert "if (relayOn) { relayFocus(); return; }" in doc_s     # 글 칸 밖 Ctrl+S 도 확인 칸 동안 임시저장하지 않는다(main 합침)


def test_relay_row_in_the_send_timing_menu_opens_the_confirm():
    """보내는 때 메뉴 맨 위 「새 세션으로 넘어가기」(`data-lp="relay"`)는 보내지 않고 확인 칸을 연다 — 다른 `data-lp`(조수 메뉴 닫기)
    갈래보다 먼저 가른다. 열 때 줄이 서는지는 `WDTalkRelay` 가 판단한다(`can`)."""
    s = ui.SESSIONCHAT_JS
    click = s[s.index("bar.lp.addEventListener('click'"):]
    click = click[:click.index("bar.lp.addEventListener('keydown'")]
    assert click.index("lp === 'relay'") < click.index("lp === 'other'")
    assert "tkRelay.open(" in click
    assert "relayRow()" in _fn_src("lpSet")
    row = _fn_src("relayRow")
    assert "[data-lp=relay]" in row and "tkRelay.can()" in row and "tkRelay.sendDim()" in row


# ── 이슈 #20289 사용성 시험 답(결정 20289.6) — Ctrl+S 는 대화 면 어디서나 임시저장 ─────────────────────────────────────────


def test_ctrl_s_outside_the_compose_keeps_instead_of_browser_save():
    """글 칸 밖(흐름을 누른 뒤)에서 누른 Ctrl+S 가 브라우저 「페이지 저장」으로 새지 않는다 — 빈 글 칸이면 「보낼 글을 먼저 쓴다」,
    글이 있으면 임시저장(`when=kept`) POST 하나. 글 칸 안에서 누르면 글 칸 keydown 이 받아 POST 는 한 번뿐이다."""
    r = _run(_CONN + r"""
      var p = cbBoot(), w = p.w, a = p.a, o = {};
      await p.ans(cf(p, {row: 2, turn: 20}));
      var key = function(el){ return w.emit(el, 'keydown', {ctrlKey: true, code: 'KeyS', key: 's', target: el}); };
      var kept = function(){ return w.posts().filter(function(c){ return c.o.body.parts.some(function(x){ return x[0] === 'when' && x[1] === 'kept'; }); }).length; };
      var e1 = key(w.doc); await flush();
      o.empty = [e1.defaultPrevented, a.err.textContent, kept()];
      a.ta.value = '회의 전에 볼 말';
      var e2 = key(w.doc); await flush();
      o.text = [e2.defaultPrevented, kept()];
      var e3 = w.emit(w.doc, 'keydown', {ctrlKey: true, shiftKey: true, code: 'KeyS', key: 'S', target: w.doc});
      o.shift = e3.defaultPrevented;
      return o;
    """)
    assert r["empty"] == [True, "보낼 글을 먼저 쓴다", 0]
    assert r["text"] == [True, 1]
    assert r["shift"] is False          # Ctrl+Shift+S 같은 다른 조합은 건드리지 않는다
