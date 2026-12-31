"""web/talkrec.js — 음성 메시지 녹음과 올리기(이슈 #20347). 앞은 순수 판단(`window.WDTalkRec`), 뒤는 작은 DOM(`test_sentact_js._EXT`)에 가짜
마이크·녹음기·IndexedDB·XHR 을 물려 잰다: 늦게 온 권한, 선 녹음, 지우기와 되돌리기, 응답을 잃은 올리기, 올리는 중 지우기, 다른 창, 키.
진짜 브라우저와 진짜 받아쓰기는 `tests/live/voice-rec.mjs` 몫이다. node 가 없으면 건너뛴다."""
import json

import ui
from test_sentact_js import _EXT
from test_sessionchat_js import _node

_HEAD = "var window = {}; var document = {};\n" + ui.FEEL_JS + "\n" + ui.TALKREC_JS + "\nvar V = window.WDTalkRec;\n"


def _js(expr):
    return _node(_HEAD + f"console.log(JSON.stringify({expr}));")


def test_clock_seconds_and_the_two_line_texts():
    assert _js("[0, 9.9, 37, 120, 178].map(V.clock)") == ["0:00", "0:09", "0:37", "2:00", "2:58"]
    assert _js("[0, 300, 1600, 31499, 125000].map(V.secs)") == [1, 1, 2, 31, 120]
    assert _js("[37.8, 104.9, 105, 119.2, 121].map(V.timeLine)") == [
        {"t": "0:37 / 2:00", "warn": False}, {"t": "1:44 / 2:00", "warn": False}, {"t": "15초 남음", "warn": True},
        {"t": "1초 남음", "warn": True}, {"t": "0초 남음", "warn": True}]
    assert _js("[V.cutLine('off', 31), V.cutLine('cap', 120), V.cutLine('mic', 31), V.cutLine('', 31)]") == [
        "화면 꺼짐 · 0:31", "상한 2:00", "마이크가 끊겼다 · 0:31", "0:31"]


def test_bars_follow_loudness():
    assert _js("[0, 0.001, 0.004, 0.012, 0.04, 0.2, NaN].map(V.bars)") == [0, 0, 1, 2, 3, 4, 0]


def test_late_only_after_twice_the_estimate():
    r = _js("[V.lateText(100000, 40000, 30, 'send'), V.lateText(218000, 40000, 30, 'send'), V.lateText(218000, 40000, 30, 'edit'),"
            " V.lateText(218000, 40000, 0, 'send'), V.lateText(10, 40000, 30, 'send')]")
    assert r == ["", "늦어진다 · 2:58 지남 · 관제소가 바쁘다 · 다 되면 보낸다", "늦어진다 · 2:58 지남 · 관제소가 바쁘다 · 다 되면 글 칸에 넣는다", "", ""]


def test_microphone_errors_map_to_their_line():
    assert _js("['NotAllowedError', 'NotReadableError', 'NotFoundError', 'TypeError', undefined].map(V.micKind)") == [
        "deny", "busy", "none", "start", "start"]
    phone, desk = _js("[V.errText('deny', {phone: true}), V.errText('deny', {phone: false})]")
    assert "설정 > 애플리케이션 > 관제소" in phone["s"] and "주소 줄 왼쪽" in desk["s"] and "키보드의 마이크" in desk["s"]
    web, app = _js("[V.errText('busy', {}), V.errText('busy', {app: true})]")      # 옛 앱은 마이크를 못 열고 같은 까닭을 준다
    assert "새 버전" not in web["s"] and app["s"].endswith("그래도 안 되면 관제소 앱을 새 버전으로 바꾼다.")
    many = _js("V.errText('many', {iids: ['12', '40']})")
    assert many["b"] == "기기에 못 올린 녹음이 3개다" and "#12 · #40" in many["s"] and many["act"] == "push"


def test_device_rules_a_day_and_what_counts():
    r = _js("V.sift([{once: 'a', at: 0}, {once: 'b', at: 100}], V.KEEP_MS + 50)")
    assert [x["once"] for x in r["old"]] == ["a"] and [x["once"] for x in r["keep"]] == ["b"]
    assert _js("[{}, {gone: 1}, {held: 1}, null].map(V.waiting)") == [True, False, False, False]
    assert _js("[1, 2, 3, 20].map(V.backoff)") == [5000, 10000, 20000, 300000]


def test_keys_mean_different_things_on_the_line():
    r = _js("(function(){ var v = {altKey: true, code: 'KeyV'}, ce = {ctrlKey: true, key: 'Enter'}, me = {metaKey: true, key: 'Enter'}, es = {key: 'Escape'};"
            " return [V.keyOf(v, false), V.keyOf(v, true), V.keyOf({altKey: true, shiftKey: true, code: 'KeyV'}, false), V.keyOf({altKey: true, ctrlKey: true, code: 'KeyV'}, false),"
            " V.keyOf(ce, true), V.keyOf(me, true), V.keyOf(ce, false), V.keyOf(es, true), V.keyOf(es, false), V.keyOf({key: 'Enter'}, true)]; })()")
    assert r == ["start", "edit", "", "", "send", "send", "", "del", "", ""]


# ── 화면에 붙인 것 ─────────────────────────────────────────────────────────────────────────────────
# DB 는 기기 하나(창 여럿이 나눈다)라 시험이 직접 고치면 「다른 창」이 한 일이다. `env.gum` 은 마이크 답(ok·이름·wait), `mics` 는 켠 마이크 장부
_PAGE = r"""
var DB = {}, idbOff = false, xhrs = [], posts = [], mics = [], recs = [], notes = [], cur = null, holds = [], beacons = [], refreshes = 0;
var ss = {}, ls = {}, lockQ = {}, appended = [], TA, LOCK = false, writeOff = false, answer = {}, quits = 0, stopLate = false, href = 'https://x/issues/7/talk';
var winL = {}, waits = [], holders = [];
env.gum = 'ok'; env.devices = [{kind: 'audioinput'}];
function Blob(parts, o){ this.size = parts.reduce(function(a, p){ return a + p.size; }, 0); this.type = o.type; }
function FormData(){ this.parts = {}; } FormData.prototype.append = function(k, v){ this.parts[k] = v; };
function XMLHttpRequest(){ this.upload = {}; xhrs.push(this); }
XMLHttpRequest.prototype = {open: function(m, u){ this.url = u; }, setRequestHeader: function(){}, send: function(b){ this.body = b.parts; },
  abort: function(){ this.aborted = true; this.onabort(); },
  out: function(){ this.upload.onload(); }, respond: function(s, j){ this.out(); this.status = s; this.responseText = JSON.stringify(j); this.onload(); return settle(); },
  fail: function(){ this.onerror(); return settle(); }};
var URLx = function(h){ return new globalThis.URL(h); }; URLx.createObjectURL = function(){ return 'blob:1'; }; URLx.revokeObjectURL = function(){};
function Track(){ this.live = true; this.ls = []; } Track.prototype = {stop: function(){ this.live = false; }, addEventListener: function(t, f){ this.ls.push(f); },
  end: function(){ this.live = false; this.ls.forEach(function(f){ f(); }); }};
function Stream(){ this.t = new Track(); mics.push(this.t); } Stream.prototype.getTracks = function(){ return [this.t]; };
function MediaRecorder(st, o){ if (env.recBad) throw new Error('x'); this.o = o; this.state = 'inactive'; this.size = 1000; recs.push(this); }
MediaRecorder.isTypeSupported = function(){ return !env.noType; };
MediaRecorder.prototype = {start: function(){ this.state = 'recording'; }, stop: function(){ this.state = 'inactive'; if (!stopLate) { var me = this; setTimeout(function(){ me.done(); }, 0); } },
  done: function(){ this.ondataavailable({data: {size: this.size}}); this.onstop(); }};
fakeNav.mediaDevices = {getUserMedia: function(){
    if (env.gum === 'wait') return new Promise(function(ok){ waits.push(function(){ ok(new Stream()); }); });
    if (env.gum !== 'ok') { var e = new Error('x'); e.name = env.gum; return Promise.reject(e); }
    return Promise.resolve(new Stream()); },
  enumerateDevices: function(){ return Promise.resolve(env.devices); }, addEventListener: function(t, f){ env.devchange = f; }};
fakeNav.sendBeacon = function(u, b){ beacons.push([u, String(b)]); return true; };
if (env.locks !== false) fakeNav.locks = {request: function(k, f){ var p = (lockQ[k] || Promise.resolve()).then(f); lockQ[k] = p.catch(function(){}); return p; }};
/* 거래는 다음 틱에 차례로 — 읽고 쓰기가 한 거래다. 넣은 값은 베껴 둔다(구조 복제) */
function copy(v){ return v === undefined ? undefined : Object.assign({}, v); }
window.indexedDB = {open: function(){
  if (idbOff) throw new Error('blocked');
  var rq = {result: {close: function(){}, createObjectStore: function(){}, transaction: function(){
    var tx = {}, ops = [];
    tx.objectStore = function(){ return {
      put: function(v, k){ ops.push(function(){ DB[k] = copy(v); }); if (tx.live) ops.pop()(); },
      'delete': function(k){ ops.push(function(){ delete DB[k]; }); },
      get: function(k){ var g = {}; ops.push(function(){ g.result = copy(DB[k]); tx.live = true; g.onsuccess(); tx.live = false; }); return g; },
      getAll: function(){ var g = {}; ops.push(function(){ g.result = Object.keys(DB).map(function(k){ return copy(DB[k]); }); g.onsuccess(); }); return g; }}; };
    setTimeout(function(){ while (ops.length) ops.shift()(); tx.oncomplete(); }, 0);
    return tx; }}};
  setTimeout(function(){ rq.onsuccess(); }, 0);
  return rq; }};
window.crypto = globalThis.crypto; window.MediaRecorder = MediaRecorder; window.innerWidth = 1280;
window.addEventListener = function(t, f){ (winL[t] = winL[t] || []).push(f); };
function winFire(t, o){ var e = Object.assign({defaultPrevented: false, preventDefault: function(){ e.defaultPrevented = true; }}, o || {}); (winL[t] || []).forEach(function(f){ f(e); }); return e; }
var buzzes = [];
window.esqFeel = {K: {undo: 10000, hold: 500, slop: 8, buzz: 10, buzzBack: 5, micShow: 200, micOut: 80, micLock: 70}, enter: function(){}, buzz: function(ms){ buzzes.push(ms); }};
window.location = {href: href};
window.history = {state: null, replaceState: function(a, b, u){ window.location.href = 'https://x' + u; }};
function store2(o){ return {getItem: function(k){ return k in o ? o[k] : null; }, setItem: function(k, v){ o[k] = String(v); }}; }
var localStorage = store2(ls), sessionStorage = store2(ss);
var performance = {now: function(){ return clock.t; }};
N.prototype.click = function(){ fire(this, 'click', {detail: 1}); };
doc.querySelector = function(s){ return doc.body.querySelector(s); };
doc.getElementById = function(id){ return doc.body.querySelector('#' + id); };
/* 약속·타이머 사슬이 다 풀릴 때까지 */
async function settle(){ for (var i = 0; i < 25; i++) await flush(); }
var ROWS = '', FA = '';
function frag(rows, attrs){ if (rows !== undefined) ROWS = rows; if (attrs !== undefined) FA = attrs;
  q('.sc-body').innerHTML = '<div class="sc-frag" ' + FA + '>' + ROWS + '</div>'; fire(R, 'tk:frag'); return settle(); }
/* 받아쓰는 말풍선(`chatstt_view.lines` 의 꼴)과 음성 임시저장 */
function vm(id, o){ o = o || {}; return '<div class="ln mine vm" id="m-m' + id + '" data-vm="' + id + '" data-st="' + (o.st || 'stt') + '" data-then="' + (o.then || 'send') + '"'
  + (o.once ? ' data-once="' + o.once + '"' : '') + ' data-at="' + (o.at || clock.t) + '"' + (o.eta ? ' data-eta="' + o.eta + '"' : '') + '><div><div class="tk-prem"><span class="st"><span class="vt">받아쓰는 중</span></span>'
  + '<span class="acts"><button data-vact="edit">고치기</button><button data-vact="delete">지우기</button><button data-vact="again">다시</button></span></div></div></div>'; }
function kept(id, o){ o = o || {}; return '<div class="ln mine pre" data-pre="' + id + '" data-voice="29"' + (o.once ? ' data-once="' + o.once + '"' : '') + '><div><div class="txt">화면의 글</div></div></div>'; }
function boot(attrs){
  var top = new N('div'); doc.body.appendChild(top);
  top.innerHTML = '<div id="sessionchat" class="sc talk" data-iid="7" data-voice="1"' + (attrs || '') + '><div class="sc-body"></div><div class="tk-vpend"></div>'
    + '<div class="tk-vrule" role="note" hidden></div><div class="tk-verr" role="alert" hidden></div><div class="tk-vrec" role="group" hidden></div>'
    + '<form class="sc-form"><input type="hidden" name="token"><button type="button" class="btn tk-plus">+</button><textarea></textarea>'
    + '<button type="button" class="btn icon tk-mic" data-act="voice" aria-label="음성 메시지 — Alt+V">mic</button><button type="submit" class="go">보내기</button></form></div>';
  R = top.firstElementChild; TA = q('textarea'); q('input[name=token]').value = 'tok';
  TA.focus();
  R.tkWake = {hold: function(on, who){ holds.push(on); holders.push(who); }};
  R.tkMenu = {note: function(n, o){ notes.push(n.t); cur = o; }, unnote: function(){ notes.push(''); cur = null; }};
  R.tkMine = {quiet: function(){ quits++; }};
  R.scApi = {body: q('.sc-body'), write: function(){ return writeOff ? null : TA; }, state: function(){ return {sid: 'S1'}; }, ready: function(){ return Promise.resolve(); },
    refresh: function(){ refreshes++; }, toEnd: function(){}, lock: function(on){ if (on && LOCK) return false; LOCK = !!on; return true; }, append: function(t){ appended.push(t); },
    post: function(u, d){ var op = u.replace(/^.*sessionchat\//, ''); posts.push([op, d]); var a = answer[op]; a = typeof a === 'function' ? a(d) : a;
      return Promise.resolve(a || {status: 200, j: {ok: true}}); }};
  R.querySelector('.sc-body').innerHTML = '<div class="sc-frag"></div>';
  new Function('window', 'document', 'navigator', 'localStorage', 'sessionStorage', 'performance', 'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date', 'Blob', 'FormData',
               'XMLHttpRequest', 'URL', 'URLSearchParams', SRC)(window, doc, fakeNav, localStorage, sessionStorage, performance, fakeSetTimeout, fakeClearTimeout, fakeSetInterval, fakeClearInterval,
               fakeDate, Blob, FormData, XMLHttpRequest, URLx, URLSearchParams);
  return settle();
}
var S = function(){ return R.tkRec.state; };
function line(){ return q('.tk-vrec').hidden ? null : [q('.tk-vrec').getAttribute('data-s'), q('.v1 b').textContent, q('.v2').textContent]; }
function hit(a){ tick(500); fire(q('[data-vr=' + a + ']'), 'click', {detail: 1}); return settle(); }
function mic(){ tick(500); fire(q('.tk-mic'), 'click', {detail: 1}); return settle(); }
async function rec(sec){ await mic(); tick((sec || 3) * 1000); await settle(); }
function live(){ return mics.filter(function(t){ return t.live; }).length; }
function pend(){ return R.querySelectorAll('.tk-vpend .vm').map(function(e){ return [e.getAttribute('data-st'), e.querySelector('.vt').textContent]; }); }
function pbtn(a){ fire(q('.tk-vpend [data-vact=' + a + ']'), 'click', {detail: 1}); return settle(); }
function fbtn(id, a){ fire(q('[data-vm="' + id + '"] [data-vact=' + a + ']'), 'click', {detail: 1}); return settle(); }
function undo(){ cur.undo(); return settle(); }
function errb(){ return q('.tk-verr').hidden ? null : q('.tk-verr b').textContent; }
function ops(){ return posts.map(function(p){ return p[0] + ':' + (p[1].id || p[1].mid); }); }
function key(k, o){ return fire(doc.activeElement, 'keydown', Object.assign({key: k, code: k}, o || {})); }
function altV(o){ return key('v', Object.assign({altKey: true, code: 'KeyV'}, o || {})); }
function lastx(){ return xhrs[xhrs.length - 1]; }
function once(){ return lastx().body.once; }
function ok(id, more){ return Object.assign({ok: true, state: 'stt', mid: 'm' + id, chat_id: id, eta: 30}, more || {}); }
function shot(){ return {held: holds.length ? holds[holds.length - 1] : false, live: live()}; }
var FREE = {held: false, live: 0};
"""


def _run(body, page=_PAGE):
    return _node("var window = {}; var SRC = " + json.dumps(ui.TALKREC_JS) + ";\n" + _EXT + page + "(async function(){ var out = [], add = out.push; out.push = function(){ return add.apply(out, [].map.call(arguments, function(x){ return x === undefined ? null : JSON.parse(JSON.stringify(x)); })); };\n" + body
                 + "\nconsole.log(JSON.stringify(out)); process.exit(0); })().catch(function(e){ console.error(e && e.stack || e); process.exit(3); });")


FREE = {"held": False, "live": 0}
UP, NET = "올리는 중 · 올라갈 때까지 앱을 열어 둔다", "올리지 못했다 — 망이 닿거나 대화 화면을 다시 열면 올린다"
OK_SEND, OK_EDIT = "받아쓰는 중 · 앱을 닫아도 보낸다", "받아쓰는 중 · 다 되면 글 칸에 넣는다"


def test_record_and_send_uploads_once_and_lets_the_microphone_go():
    r = _run("""await boot(); await mic(); out.push(line(), R.classList.contains('tk-rec'), shot(), doc.activeElement === q('[data-vr=send]'), quits, recs[0].o);
      tick(37200); out.push(line()); await hit('send');
      out.push(line(), R.classList.contains('tk-rec'), shot(), xhrs.length, pend(), doc.activeElement === TA);
      var b = lastx().body; out.push([lastx().url, b.token, b.dur, b.then, b.sid, /^[0-9a-f]{32}$/.test(b.once), b.audio.size], Object.keys(DB).length);
      await lastx().respond(200, ok(9)); out.push(pend(), Object.keys(DB).length, refreshes);
      await frag(vm(9, {once: once()})); out.push(pend(), xhrs.length);""")
    assert r[0] == ["rec", "녹음 중", "0:00 / 2:00"] and r[1:5] == [True, {"held": True, "live": 1}, True, 1]
    assert r[5] == {"mimeType": "audio/webm;codecs=opus", "audioBitsPerSecond": 32000}
    assert r[6] == ["rec", "녹음 중", "0:37 / 2:00"]
    assert r[7:12] == [None, False, FREE, 1, [["up", UP]]] and r[12] is True
    assert r[13] == ["/issues/7/sessionchat/voice", "tok", "38", "send", "S1", True, 1000] and r[14] == 1
    assert r[15:18] == [[["ok", OK_SEND]], 0, 1] and r[18:] == [[], 1]


def test_other_walks_ask_first_and_open_panels_close():
    r = _run("""await boot(); var shut = []; R.tkFind = {quiet: function(){ shut.push('fq'); }, closePanel: function(){ shut.push('fp'); }}; R.tkMine.closeList = function(){ shut.push('ml'); };
      out.push(R.tkRec.busy(), notes.length); await mic(); out.push(shut, R.tkRec.busy(), notes.slice()); await hit('del'); out.push(R.tkRec.busy());""")
    assert r == [False, 0, ["fq", "fp", "ml"], True, ["녹음을 보내거나 지운 뒤에 볼 수 있다"], False]


def test_line_buttons_have_names_and_types():
    r = _run("await boot(); await mic(); out = R.querySelectorAll('.tk-vrec button').map(function(b){ return [b.getAttribute('type'), b.getAttribute('aria-label') || b.textContent]; });")
    assert r == [["button", "delete지우기"], ["button", "edit고치기"], ["button", "보내기 — 받아쓰면 바로 보낸다"]]


def test_permission_granted_after_cancel_is_released():
    r = _run("""env.gum = 'wait'; await boot(); await mic(); out.push(line(), q('[data-vr=send]').disabled); await hit('send'); out.push(line()[0]);
      await hit('del'); out.push(line(), notes); waits[0](); await settle(); out.push(live(), recs.length, line());
      await mic(); winFire('pagehide'); waits[1](); await settle(); out.push(live(), line());""")
    assert r[0] == ["ask", "마이크를 여는 중", ""] and r[1:3] == [True, "ask"]
    assert r[3:] == [None, [], 0, 0, None, 0, None]


def test_first_run_rule_shows_once_per_device():
    r = _run("""await boot(); await mic(); out.push(q('.tk-vrule').hidden); await hit('del'); out.push(q('.tk-vrule').hidden, ls['talk:vrule']);
      await mic(); out.push(q('.tk-vrule').hidden);""")
    assert r == [False, True, "1", True]


def test_denied_busy_and_missing_microphone_say_so_and_retry():
    r = _run("""await boot(); for (var n of ['NotAllowedError', 'NotReadableError', 'NotFoundError']) { env.gum = n; await mic(); out.push([errb(), line(), shot().live, ls['talk:vrule'] || null]); }
      env.gum = 'ok'; fire(q('[data-ve=retry]'), 'click'); await settle(); out.push(errb(), line()[0]);
      await hit('del'); env.recBad = true; await mic(); out.push(errb(), line(), shot());
      fire(TA, 'input'); out.push(errb());""")
    assert r[:3] == [["마이크를 쓸 수 없다", None, 0, None], ["다른 앱이 마이크를 쓰고 있다", None, 0, None], ["마이크가 없다", None, 0, None]]
    assert r[3:5] == [None, "rec"] and r[5:] == ["녹음을 시작하지 못했다", None, FREE, None]


def test_stops_by_itself_at_the_cap_and_never_sends():
    r = _run("""await boot(); await mic(); tick(106000); out.push(line()[2], q('.v2').classList.contains('warn')); tick(15000); await settle();
      out.push(line(), shot(), xhrs.length, pend(), winFire('beforeunload').defaultPrevented); await hit('send'); out.push(lastx().body.dur, line());""")
    assert r == ["14초 남음", True, ["cut", "녹음이 섰다", "상한 2:00"], FREE, 0, [], True, "120", None]


def test_hidden_phone_and_lost_track_stop_the_recording():
    r = _run("""phoneOn = true; await boot(); await rec(31); doc.visibilityState = 'hidden'; fire(doc.body, 'visibilitychange'); await settle();
      out.push(line(), shot(), xhrs.length); doc.visibilityState = 'visible'; await hit('del'); await mic(); tick(5000); mics[mics.length - 1].end(); await settle(); out.push(line(), shot());""")
    assert r == [["cut", "녹음이 섰다", "화면 꺼짐 · 0:31"], FREE, 0, ["cut", "녹음이 섰다", "마이크가 끊겼다 · 0:05"], FREE]
    r = _run("""await boot(); await rec(3); doc.visibilityState = 'hidden'; fire(doc.body, 'visibilitychange'); await settle(); out.push(line()[0], live());""")
    assert r == ["rec", 1]          # 데스크톱은 다른 탭을 봐도 녹음한다


def test_stopped_recording_survives_the_app_being_dropped():
    """선 녹음은 기기에 남아 다시 열면 녹음 줄로 돌아온다. 저절로 올리지 않는다. 다른 창이 먼저 지웠으면 보내지 않고 말한다."""
    seed = "DB.aa = {once: 'aa', iid: '7', sid: 'S0', dur: 31, then: 'send', at: 500, blob: {size: 9}, held: 1, why: 'off'};"
    r = _run(seed + """await boot(); out.push(line(), xhrs.length); await hit('send'); out.push(xhrs.length, once(), DB.aa.held || 0); await lastx().respond(200, ok(3)); out.push(Object.keys(DB));""")
    assert r == [["cut", "녹음이 섰다", "화면 꺼짐 · 0:31"], 0, 1, "aa", 0, []]
    r = _run(seed + "await boot(); delete DB.aa; await hit('send'); out.push(xhrs.length, pend(), notes);")
    assert r == [0, [], ["다른 창에서 이미 보냈거나 지운 녹음이다"]]
    r = _run(seed + "await boot(); await hit('del'); out.push(Object.keys(DB), line()); await undo(); out.push(Object.keys(DB), line()[0]);")
    assert r == [[], None, ["aa"], "cut"]


def test_a_recording_is_laid_on_the_device_while_it_runs():
    """폰 껍데기에서 뒤로 가면 대화 칸이 통째로 걷힌다 — stop 사건도 굳히기도 못 온다. 도는 동안 적어 둔 것으로 되살린다(이슈 #20347)."""
    r = _run("""stopLate = true; await boot(); await mic(); tick(1500); recs[0].ondataavailable({data: {size: 500}}); await settle(); tick(2000); await settle(); var k = Object.keys(DB)[0], c = DB[k];
      out.push([c.held, c.why, c.dur, c.blob.size, c.live > 0, c.iid, c.sid, c.then]); recs[0].ondataavailable({data: {size: 700}}); tick(500); winFire('pagehide'); await settle();
      out.push([DB[k].dur, DB[k].blob.size, DB[k].live, live()]);""")
    assert r[0] == [1, "left", 2, 500, True, "7", "S1", "send"] and r[1] == [4, 1200, 0, 0]
    # 보내면 그 자리에 보낼 녹음이 서고, 지우면 사라진다
    r = _run("""await boot(); await mic(); recs[0].ondataavailable({data: {size: 500}}); tick(2100); await settle(); await hit('send'); var k = once(); out.push(Object.keys(DB).length, DB[k].held || 0, DB[k].live || 0);
      await lastx().respond(200, ok(9)); out.push(Object.keys(DB).length); await mic(); recs[1].ondataavailable({data: {size: 500}}); tick(2100); await settle(); out.push(Object.keys(DB).length); await hit('del'); out.push(Object.keys(DB).length);
      await undo(); out.push(Object.keys(DB).length, line()[0]);""")
    assert r == [1, 0, 0, 0, 1, 0, 1, "cut"]


def test_a_recording_running_in_another_window_is_not_taken():
    seed = "clock.t = 100000; DB.aa = {once: 'aa', iid: '7', sid: 'S0', dur: 31, then: 'send', at: 500, blob: {size: 9}, held: 1, why: 'left', live: 99000};"
    ahead = seed.replace("live: 99000", "live: 900000")          # 시계가 뒤로 갔다 — 앞선 때를 「녹음 중」으로 읽고 기다리지 않는다
    assert _run(ahead + "await boot(); out.push(line()[0]);") == ["cut"]
    r = _run(seed + "await boot(); out.push(line()); DB.aa.live = 101000; tick(4500); await settle(); out.push(line()); tick(2000); await settle(); out.push(line());")
    assert r == [None, None, ["cut", "녹음이 섰다", "화면을 떠났다 · 0:31"]]
    r = _run(seed + "await boot(); delete DB.aa; tick(9000); await settle(); out.push(line());")       # 그 창이 보냈거나 지웠다
    assert r == [None]


def test_delete_can_be_undone_for_ten_seconds():
    r = _run("""await boot(); await rec(12); await hit('del'); out.push(line(), shot(), notes.slice(), cur.ms); await undo(); out.push(line(), xhrs.length);
      await hit('del'); var c = cur; tick(10001); c.undo(); await settle(); out.push(line(), notes[notes.length - 1], Object.keys(DB));""")
    assert r[:4] == [None, FREE, ["녹음을 지웠다"], 10000]
    assert r[4:] == [["cut", "녹음이 섰다", "0:13"], 0, None, "이미 지웠다", []]


def test_late_or_missing_stop_event_keeps_the_sound():
    r = _run("""stopLate = true; await boot(); await rec(5); recs[0].ondataavailable({data: {size: 500}}); await hit('send'); out.push(xhrs.length, winFire('beforeunload').defaultPrevented);
      await mic(); out.push(line()[0]); tick(2001); await settle(); out.push(xhrs.length, xhrs[0].body.audio.size); recs[0].done(); await settle(); out.push(xhrs.length, line()[0]);""")
    assert r == [0, True, "rec", 1, 500, 1, "rec"]
    r = _run("""stopLate = true; await boot(); await rec(5); await hit('del'); await undo(); out.push(line()[0], live()); recs[0].done(); await settle(); await hit('send'); out.push(xhrs.length);""")
    assert r == ["cut", 0, 1]


def test_no_sound_at_all_is_not_silent():
    r = _run("await boot(); await mic(); recs[0].size = 0; await hit('send'); out.push(xhrs.length, errb(), pend(), winFire('beforeunload').defaultPrevented);")
    assert r == [0, "녹음된 소리가 없다", [], False]


def test_failed_upload_stays_and_retries_with_the_same_key():
    r = _run("""await boot(); await rec(); await hit('send'); var k = once(); await lastx().fail(); out.push(pend(), Object.keys(DB).length);
      winFire('online'); await settle(); out.push(xhrs.length, once() === k, pend()[0][0]); winFire('online'); await settle(); out.push(xhrs.length);
      await lastx().respond(200, ok(9, {again: true})); out.push(pend()[0][0], Object.keys(DB)); winFire('online'); await settle(); out.push(xhrs.length);""")
    assert r == [[["bad", NET]], 1, 2, True, "up", 2, "ok", [], 2]


def test_login_page_is_not_success_and_refusal_shows_its_reason():
    r = _run("""await boot(); await rec(); await hit('send'); lastx().out(); lastx().status = 200; lastx().responseText = '<html>'; lastx().onload(); await settle(); out.push(pend(), Object.keys(DB).length);
      await pbtn('push'); await lastx().respond(409, {error: '닫힌 이슈다'}); out.push(pend()); tick(600000); await frag(''); out.push(xhrs.length);""")
    assert r == [[["bad", NET]], 1, [["bad", "올리지 못했다 — 닫힌 이슈다"]], 2]


def test_stale_session_hint_is_dropped_once():
    r = _run("""await boot(); await rec(); await hit('send'); await lastx().respond(400, {error: '이 이슈의 세션이 아니다'}); out.push(xhrs.length, lastx().body.sid);
      await lastx().respond(400, {error: '소리가 아니다'}); out.push(xhrs.length, pend());""")
    assert r == [2, "", 2, [["bad", "올리지 못했다 — 소리가 아니다"]]]


def test_a_fresh_fragment_retries_after_a_net_failure_with_backoff():
    r = _run("""await boot(); await rec(); await hit('send'); await lastx().fail(); await frag(''); out.push(xhrs.length); tick(5001); await frag(''); out.push(xhrs.length);
      await lastx().fail(); tick(5001); await frag(''); out.push(xhrs.length); tick(5001); await frag(''); out.push(xhrs.length);""")
    assert r == [1, 2, 2, 3]


def test_lost_response_the_row_in_the_flow_clears_the_device_copy():
    """응답을 잃었어도 흐름에 같은 열쇠가 서면 기기의 녹음을 지운다 — 다시 올라가 새 행이 되지 않는다. 고치기면 그 행을 글 칸으로 가져온다."""
    r = _run("""await boot(); await rec(); await hit('edit'); var k = once(); await lastx().fail(); await frag(vm(9, {once: k, then: 'edit'})); out.push(pend(), Object.keys(DB));
      winFire('online'); tick(60000); await frag(''); out.push(xhrs.length); answer['keep/take'] = {status: 200, j: {ok: true, text: '받아쓴 글'}};
      await frag(kept(9, {once: k})); out.push(appended, ops(), notes[notes.length - 1], LOCK);""")
    assert r == [[], [], 1, ["받아쓴 글"], ["keep/take:9"], "음성 0:29 받아씀 · 고친 뒤 보낸다", False]
    r = _run("""await boot(); await rec(); await hit('send'); await frag(vm(9, {once: once()})); out.push(xhrs[0].aborted, pend(), Object.keys(DB)); winFire('online'); await settle(); out.push(xhrs.length);""")
    assert r == [True, [], [], 1]          # 올리는 중에 이미 섰다


def test_records_left_on_the_device_go_up_on_open():
    r = _run("""var D = 86400000; clock.t = 5 * D; ['a', 'b', 'c', 'd', 'e'].forEach(function(k, i){ DB[k] = {once: k, iid: i === 1 ? '40' : '7', dur: 3, then: 'send', at: clock.t - 1000, blob: {size: 5}}; });
      DB.c.at = clock.t - D - 1; DB.d.gone = 1; DB.e.gone = 1; DB.e.tried = 1; await boot();
      out.push(xhrs.map(function(x){ return x.body.once; }), Object.keys(DB).sort(), DB.e.blob === undefined, pend().length, notes);""")
    assert r == [["a"], ["a", "b", "e"], True, 1, ["하루가 지난 못 보낸 녹음 1개를 지웠다"]]


def test_deleting_while_uploading_never_sends_it():
    # 몸통이 덜 나갔다 — 끊는다. 되돌리면 다시 올린다
    r = _run("""await boot(); await rec(); await hit('send'); await pbtn('delete'); out.push(xhrs[0].aborted, pend(), notes); await undo(); out.push(xhrs.length, pend()[0][0]);
      await lastx().respond(200, ok(9)); out.push(ops(), pend()[0][0], Object.keys(DB));""")
    assert r == [True, [], ["녹음을 지웠다"], 2, "up", ["voice/undo:9"], "ok", []]
    # 다 나간 뒤 지웠다 — 답이 오면 그 행을 지운다. 10초가 지나면 기기에서도 사라진다
    r = _run("""await boot(); await rec(); await hit('send'); lastx().out(); await pbtn('delete'); out.push(!!xhrs[0].aborted, ops()); await lastx().respond(200, ok(9)); out.push(ops(), pend());
      await frag(vm(9, {once: once()})); out.push(ops(), q('[data-vm="9"]').hidden); tick(10001); await settle(); out.push(Object.keys(DB)); winFire('online'); await settle(); out.push(xhrs.length);""")
    assert r == [False, [], ["voice/drop:9"], [], ["voice/drop:9"], True, [], 1]
    # 답을 잃었다 — 흐름에 그 열쇠가 서는 순간 지운다. 10초 뒤 기기에는 열쇠만 남는다
    r = _run("""await boot(); await rec(); await hit('send'); lastx().out(); var k = once(); await pbtn('delete'); await lastx().fail(); tick(10001); await settle(); out.push(Object.keys(DB[k]).sort(), pend());
      await frag(vm(9, {once: k})); await frag(); out.push(ops(), q('[data-vm="9"]').hidden, xhrs.length);""")
    assert r == [["at", "gone", "iid", "once", "tried"], [], ["voice/drop:undefined", "voice/drop:9"], True, 1]
    r = _run("""await boot(); await rec(); await hit('send'); lastx().out(); var k = once(); await pbtn('delete'); await lastx().fail(); out.push(posts.length, posts[0][0], posts[0][1].once === k);""")
    assert r == [1, "voice/drop", True]          # 답을 잃은 그 자리에서 열쇠로 알린다


def test_leaving_right_after_deleting_tells_the_server_by_the_key():
    """몸통이 다 나간 뒤 지우고 답을 받기 전에 화면을 닫거나 앱을 내렸다 — 행 번호를 모르니 열쇠로 지운다(이슈 #20347)."""
    r = _run("""await boot(); await rec(); await hit('send'); lastx().out(); var k = once(); await pbtn('delete'); out.push(beacons.length, ops()); winFire('pagehide');
      out.push(beacons.length, beacons[0][0], beacons[0][1] === 'token=tok&once=' + k); winFire('pagehide'); out.push(beacons.length);""")
    assert r == [0, [], 1, "/issues/7/sessionchat/voice/drop", True, 1]
    # 앱을 내렸다 돌아와 되돌린다 — 서버가 앞질러 막은 올리기는 한 번 더 올린다
    r = _run("""phoneOn = true; await boot(); await rec(); await hit('send'); lastx().out(); await pbtn('delete'); doc.visibilityState = 'hidden'; fire(doc.body, 'visibilitychange'); await settle(); out.push(beacons.length);
      await lastx().respond(409, {error: '지운 녹음이다', gone: true}); out.push(pend()); doc.visibilityState = 'visible'; await undo(); out.push(xhrs.length); await lastx().respond(409, {error: '지운 녹음이다', gone: true});
      out.push(xhrs.length); await lastx().respond(200, ok(9)); out.push(pend()[0][0], Object.keys(DB));""")
    assert r == [1, [], 2, 3, "ok", []]
    # 서버가 이미 지움을 받았거나, 올린 적이 없으면 부르지 않는다
    r = _run("""await boot(); await rec(); await hit('send'); lastx().out(); await pbtn('delete'); await lastx().respond(200, ok(9)); winFire('pagehide'); out.push(beacons.length, ops());""")
    assert r == [0, ["voice/drop:9"]]
    # 지운다고 알리고 답을 못 받은 채 떠났다 — 번호로 한 번 더
    r = _run("""answer['voice/drop'] = new Promise(function(){}); await boot(); await frag(vm(9)); await fbtn(9, 'delete'); winFire('pagehide'); winFire('pagehide'); out.push(beacons);""")
    assert r == [[["/issues/7/sessionchat/voice/drop", "token=tok&id=9"]]]


def test_undo_after_the_server_row_was_dropped_brings_it_back():
    r = _run("""await boot(); await rec(); await hit('send'); lastx().out(); await pbtn('delete'); await lastx().respond(200, ok(9)); await undo(); out.push(xhrs.length);
      await lastx().respond(200, ok(9, {again: true})); out.push(ops(), pend()[0][0], Object.keys(DB));""")
    assert r == [2, ["voice/drop:9", "voice/undo:9"], "ok", []]
    # 되돌리는 사이 서버가 지움을 끝냈다 — 소리는 기기에 있으니 새로 올린다
    r = _run("""await boot(); await rec(); await hit('send'); lastx().out(); await pbtn('delete'); await lastx().respond(200, ok(9)); await undo();
      answer['voice/undo'] = function(d){ return d.id === 9 ? {status: 409, j: {gone: true}} : null; };
      await lastx().respond(200, ok(9, {again: true})); out.push(xhrs.length, Object.keys(DB).length); await lastx().respond(200, ok(12)); out.push(pend()[0][0], Object.keys(DB));""")
    assert r == [3, 1, "ok", []]


def test_drop_too_late_says_so_and_does_not_loop():
    r = _run("""answer['voice/drop'] = {status: 409, j: {error: '늦었다', late: 'sent'}}; await boot(); await rec(); await hit('send'); lastx().out(); await pbtn('delete');
      await lastx().respond(200, ok(9)); out.push(notes[notes.length - 1]); await frag(vm(9, {once: once()})); await frag(); out.push(ops(), q('[data-vm="9"]').hidden);""")
    assert r == ["지우기 전에 관제소가 이미 받아썼다 — 흐름에서 지운다", ["voice/drop:9"], False]


def test_recording_deleted_elsewhere_while_the_answer_was_lost_is_not_sent_again():
    """답을 잃은 사이 다른 기기가 그 행을 지웠다 — 서버가 `deleted` 로 거절하면 기기 것도 지우고 되풀이하지 않는다. 지웠다 되돌린 녹음은 그렇다고 싣는다."""
    r = _run("""await boot(); await rec(); await hit('send'); lastx().out(); await lastx().fail(); out.push(pend()[0][0]); winFire('online'); await settle(); out.push(xhrs.length, lastx().body.undone || '');
      await lastx().respond(409, {error: '지운 녹음', deleted: true}); out.push(pend(), Object.keys(DB), notes[notes.length - 1]); winFire('online'); await settle(); out.push(xhrs.length);""")
    assert r == ["bad", 2, "", [], [], "다른 화면에서 지웠거나 글 칸으로 가져간 녹음이라 다시 올리지 않았다", 2]
    r = _run("""await boot(); await rec(); await hit('send'); await pbtn('delete'); await undo(); out.push(xhrs[0].body.undone || '', lastx().body.undone);""")
    assert r == ["", "1"]


def test_message_the_server_refuses_to_send_can_come_out_as_text():
    """닫힌 이슈처럼 보내기를 거절당한 녹음은 [고치기]로 글을 꺼낸다. 망이 끊긴 것뿐이면 그 단추가 없다."""
    r = _run("""await boot(); await rec(); await hit('send'); await lastx().fail(); out.push(!!q('.tk-vpend [data-vact=edit]')); await pbtn('push');
      await lastx().respond(409, {error: '이슈가 닫혔다'}); out.push(pend()); await pbtn('edit'); out.push(lastx().body.then); await lastx().respond(200, ok(9)); out.push(pend()[0], Object.keys(DB));
      await frag(kept(9)); out.push(ops());""")
    assert r == [False, [["bad", "올리지 못했다 — 이슈가 닫혔다"]], "edit", ["ok", "받아쓰는 중 · 다 되면 글 칸에 넣는다"], [], ["keep/take:9"]]


def test_keys_typed_in_another_field_or_menu_are_not_for_the_recording():
    r = _run("""await boot(); await rec(); var d = new N('div'); d.innerHTML = '<input id="o1"><div role="menu"><button id="o2" role="menuitem"></button></div>'; R.appendChild(d);
      for (var id of ['#o1', '#o2']) for (var k of [['Enter', {ctrlKey: true}], ['Escape', {}]]) { fire(q(id), 'keydown', Object.assign({key: k[0], code: k[0]}, k[1])); fire(q(id), 'keyup', {key: k[0], code: k[0]}); await settle(); out.push(line()[0], xhrs.length); }
      tick(500); key('Escape'); await settle(); out.push(line());""")
    assert r == ["rec", 0] * 4 + [None]


def test_another_tab_finished_or_deleted_it():
    r = _run("""await boot(); await rec(); await hit('send'); var k = once(); await lastx().fail(); delete DB[k]; winFire('online'); await settle(); out.push(xhrs.length, pend());""")
    assert r == [1, []]
    r = _run("""await boot(); await rec(); await hit('send'); DB[once()].gone = 1; await lastx().respond(200, ok(9)); out.push(ops(), pend());""")
    assert r == [["voice/drop:9"], []]
    # 앞 탭이 올리는 동안(잠금)은 올리지 않고 기다린다
    r = _run("""var free; DB.a = {once: 'a', iid: '7', dur: 3, then: 'send', at: 900, blob: {size: 5}}; fakeNav.locks.request('watchdog-voice:a', function(){ return new Promise(function(ok){ free = ok; }); });
      await boot(); out.push(xhrs.length, pend()[0][0]); delete DB.a; free(); await settle(); out.push(xhrs.length, pend());""")
    assert r == [0, "up", 0, []]


def test_without_indexeddb_it_runs_from_memory_and_asks_before_leaving():
    r = _run("""idbOff = true; await boot(); await rec(); await hit('send'); out.push(xhrs.length, winFire('beforeunload').defaultPrevented); await lastx().fail(); out.push(pend());
      await pbtn('push'); await lastx().respond(200, ok(9)); out.push(pend(), winFire('beforeunload').defaultPrevented);""")
    assert r == [1, True, [["bad", "올리지 못했다 — 망이 닿으면 올린다 · 이 화면을 닫으면 사라진다"]], [["ok", OK_SEND]], False]


def test_three_waiting_or_fifty_unsent_block_the_start():
    r = _run("""['a', 'b', 'c'].forEach(function(k, i){ DB[k] = {once: k, iid: i ? '40' : '7', dur: 3, then: 'send', at: 900, blob: {size: 5}}; }); await boot(); await lastx().fail();
      await mic(); out.push(errb(), q('.tk-vet span').textContent, line(), mics.length); fire(q('[data-ve=push]'), 'click'); await settle(); out.push(xhrs.length, lastx().url);""")
    assert r == ["기기에 못 올린 녹음이 3개다", "올라가면 녹음할 수 있다. 다른 대화에도 있다: #40", None, 0, 4, "/issues/40/sessionchat/voice"]
    r = _run("""await boot(); await frag('', 'data-vfull="1"'); await mic(); out.push(errb(), line(), mics.length); await frag('', ''); out.push(errb());""")
    assert r == ["보내기 전 글이 50통이라 더 녹음할 수 없다", None, 0, None]


def test_entry_hides_when_it_cannot_record():
    r = _run("""await boot(); var m = q('.tk-mic'); out.push(m.hidden); writeOff = true; await frag(''); out.push(m.hidden, altV().defaultPrevented); writeOff = false; await frag('', 'data-card="hold"'); out.push(m.hidden);
      await frag('', ''); out.push(m.hidden); env.devices = [{kind: 'videoinput'}]; env.devchange(); await settle(); out.push(m.hidden); env.devices = []; env.devchange(); await settle(); out.push(m.hidden);""")
    assert r == [False, True, False, True, False, True, False]
    assert _run("env.noType = true; await boot(); out.push(q('.tk-mic').hidden);") == [True]


def test_keys_and_a_held_key_does_not_leak_into_the_composer():
    r = _run("""var sub = 0; await boot(); TA.addEventListener('keydown', function(e){ if (e.key === 'Enter') sub++; });
      out.push(altV({isComposing: true}).defaultPrevented, altV().defaultPrevented); await settle(); out.push(line()[0]);
      altV({repeat: true}); await settle(); out.push(line()[0]); fire(doc.body, 'keyup', {key: 'v', code: 'KeyV'}); tick(3000);
      key('Enter', {ctrlKey: true}); key('Enter', {ctrlKey: true, repeat: true}); await settle(); out.push(line(), xhrs.length, lastx().body.then, doc.activeElement === TA, sub);
      key('Enter', {ctrlKey: true, repeat: true}); out.push(sub); fire(TA, 'keyup', {key: 'Enter', code: 'Enter'}); key('Enter', {ctrlKey: true}); out.push(sub);
      altV(); await settle(); tick(2000); fire(doc.body, 'keyup', {key: 'v', code: 'KeyV'}); altV(); await settle(); out.push(line(), lastx().body.then);
      fire(doc.body, 'keyup', {key: 'v', code: 'KeyV'}); altV(); await settle(); key('Escape'); await settle(); out.push(line(), notes[notes.length - 1], live());""")
    assert r == [False, True, "rec", "rec", None, 1, "send", True, 0, 0, 1, None, "edit", None, "녹음을 지웠다", 0]


def test_double_taps_do_not_hit_what_replaced_the_button():
    r = _run("""var sub = 0; await boot(); q('.go').addEventListener('click', function(){ sub++; }); await mic(); fire(q('[data-vr=send]'), 'click', {detail: 1}); await settle(); out.push(line()[0]);
      await hit('send'); fire(q('.go'), 'click', {detail: 2}); out.push(sub); tick(500); fire(q('.go'), 'click', {detail: 1}); out.push(sub);""")
    assert r == ["rec", 0, 1]


def test_flow_delete_tells_the_server_at_once_and_undo_brings_it_back():
    r = _run("""DB.k = {once: 'k', iid: '40', dur: 3, then: 'send', at: 900, blob: {size: 5}}; await boot(); await frag(vm(9, {once: 'zz'})); await fbtn(9, 'delete');
      out.push(ops(), q('[data-vm="9"]').hidden, notes); await frag(); out.push(q('[data-vm="9"]').hidden); await undo(); out.push(ops(), q('[data-vm="9"]').hidden, notes[notes.length - 1]);""")
    assert r == [["voice/drop:9"], True, ["녹음을 지웠다"], True, ["voice/drop:9", "voice/undo:9"], False, ""]
    r = _run("""answer['voice/drop'] = {status: 0, j: {}}; await boot(); await frag(vm(9)); await fbtn(9, 'delete'); out.push(q('[data-vm="9"]').hidden, notes);""")
    assert r == [False, ["지우지 못했다 — 관제소에 닿지 않았다"]]


def test_failed_row_is_deleted_after_the_grace_or_on_leaving():
    r = _run("""await boot(); await frag(vm(9, {st: 'failed'}) + vm(10, {st: 'failed'})); await fbtn(9, 'delete'); out.push(ops(), q('[data-vm="9"]').hidden); await undo(); tick(11000); await settle(); out.push(ops(), q('[data-vm="9"]').hidden);
      await fbtn(9, 'delete'); tick(10001); await settle(); out.push(ops()); await fbtn(10, 'delete'); var c = cur; winFire('pagehide'); await settle(); out.push(beacons, ops().length); c.undo(); out.push(notes[notes.length - 1]);""")
    assert r == [[], True, [], False, ["voice/delete:9"], [["/issues/7/sessionchat/voice/delete", "token=tok&id=10"]], 1, "이미 지웠다"]


def test_edit_pulls_the_text_once_and_survives_a_lost_answer():
    r = _run("""await boot(); await frag(vm(9)); await fbtn(9, 'edit'); await frag(kept(9)); out.push(ops(), appended); await frag(kept(9)); out.push(ops().length);""")
    assert r == [["voice/edit:9", "keep/take:9"], [], 2]
    # 가져온 답을 잃었고 행은 이미 없어졌다 — 화면에 있던 글로 붙인다
    r = _run("""answer['keep/take'] = {status: 0, j: {}}; await boot(); await frag(vm(9)); await fbtn(9, 'edit'); await frag(kept(9)); out.push(appended.slice(), LOCK); await frag(''); out.push(appended, LOCK); await frag(''); out.push(appended.length);""")
    assert r == [[], False, ["화면의 글"], False, 1]
    # 다른 창이 먼저 가져갔다 · 글 칸이 잠겼다 — 붙이지 않는다
    r = _run("""answer['keep/take'] = {status: 409, j: {gone: true}}; await boot(); await frag(vm(9)); await fbtn(9, 'edit'); writeOff = true; await frag(kept(9)); out.push(ops()); writeOff = false; await frag(kept(9)); out.push(ops(), appended);""")
    assert r == [["voice/edit:9"], ["voice/edit:9", "keep/take:9"], []]


def test_edit_text_waits_while_recording():
    r = _run("""await boot(); await frag(vm(9)); await fbtn(9, 'edit'); await mic(); await frag(kept(9)); out.push(ops()); await hit('del'); out.push(ops());""")
    assert r == [["voice/edit:9"], ["voice/edit:9", "keep/take:9"]]


def test_late_text_ticks_only_while_a_row_is_there():
    r = _run("""await boot(); await frag(vm(9, {eta: 30, at: 1000})); out.push(q('.vt').textContent, clock.q.filter(function(x){ return !x.done; }).length); tick(61000); out.push(q('.vt').textContent, q('.st').classList.contains('warn'));
      await frag(''); out.push(clock.q.filter(function(x){ return !x.done; }).length);""")
    assert r == ["받아쓰는 중", 1, "늦어진다 · 1:01 지남 · 관제소가 바쁘다 · 다 되면 보낸다", True, 0]


def test_shortcut_starts_even_when_the_first_flow_came_before_the_script():
    """흐름의 첫 조각이 스크립트보다 먼저 서면 `tk:frag` 를 못 듣는다 — 조각이 이미 있으면 곧장 시작한다(확인자가 24번 가운데 21번 못 본 결함)."""
    page = _PAGE.replace('<div class="sc-frag"></div>', '<div class="sc-frag" data-stamp="s1"></div>')
    r = _run("window.location.href = 'https://x/issues/7/talk?voice=1'; await boot(); out.push(line()[0], recs.length); await frag(''); out.push(recs.length);", page)
    assert r == ["rec", 1, 1]
    assert _run("await boot(); out.push(line());", page) == [None]


def test_shortcut_address_starts_once():
    r = _run("""window.location.href = 'https://x/issues/7/talk?a=1&voice=1#end'; await boot(); out.push(window.location.href, line()); await frag(''); out.push(line()[0]); await hit('del'); await frag(''); out.push(line());""")
    assert r == ["https://x/issues/7/talk?a=1#end", None, "rec", None]


# ── 녹음 줄 없이 녹음하기(이슈 #20349) ── 음성 대화가 `root.tkRec.open(o)` 로 연다. 마이크·기기 보관·올리기는 녹음 줄과 같은 길이다
_OPEN = r"""var log = [], H = null, loud = 0.2;
  window.AudioContext = function(){ this.state = env.ctx || 'running'; this.close = function(){ return Promise.resolve(); }; this.resume = function(){ return Promise.resolve(); }; this.createMediaStreamSource = function(){ return {connect: function(){}}; };
    this.createAnalyser = function(){ return {getFloatTimeDomainData: function(b){ for (var i = 0; i < b.length; i++) b[i] = loud; }}; }; };
  function open(more){ H = R.tkRec.open(Object.assign({ready: function(){ log.push('ready'); }, level: function(db){ log.db = db; }, ended: function(w){ log.push('ended ' + w); }, fail: function(k){ log.push('fail ' + k); }}, more || {})); return settle(); }
"""


def test_open_records_without_the_line_and_send_goes_the_same_way():
    r = _run(_OPEN + """await boot(); await open(); out.push(log.slice(), line(), R.classList.contains('tk-rec'), shot(), holders, q('.tk-vrule').hidden, q('.tk-verr').hidden, R.tkRec.start(), R.tkRec.open({}));
      tick(200); out.push(Math.round(log.db)); loud = 0; tick(100); out.push(log.db); tick(4700); H.send(); await settle();
      out.push(line(), shot(), once() === H.once, lastx().body.then, lastx().body.dur, lastx().body.sid, pend(), log.length); await lastx().respond(200, ok(9)); out.push(pend()[0][0], Object.keys(DB), S().open);""")
    assert r[:9] == [["ready"], None, False, {"held": True, "live": 1}, ["rec"], True, True, False, None]
    assert r[9:11] == [-14, -100]
    assert r[11:] == [None, FREE, True, "send", "5", "S1", [["up", UP]], 1, "ok", [], 0]


def test_open_drop_leaves_nothing_behind():
    r = _run(_OPEN + """await boot(); await open(); recs[0].ondataavailable({data: {size: 500}}); tick(2100); await settle(); out.push(Object.keys(DB).length); H.drop(); await settle();
      out.push(Object.keys(DB).length, xhrs.length, pend(), notes, line(), errb(), shot()); await mic(); out.push(line()[0]);""")
    assert r == [1, 0, 0, [], [], None, None, FREE, "rec"]
    # 권한을 묻는 동안 버렸다 — 늦게 온 마이크를 곧바로 놓는다. 소리가 안 모인 채 버려도 말이 없다
    r = _run(_OPEN + "env.gum = 'wait'; await boot(); await open(); H.drop(); waits[0](); await settle(); out.push(log, live(), !!S().cur); env.gum = 'ok'; await open(); recs[0].size = 0; H.drop(); await settle(); out.push(errb(), live());")
    assert r == [[], 0, False, None, 0]


def test_open_tells_why_it_ended_and_park_gives_the_usual_line():
    r = _run(_OPEN + """await boot(); await open({ended: function(w){ log.push(w); if (w === 'cap') H.send(); }}); tick(121000); await settle(); out.push(log.slice(), lastx().body.dur, live());
      phoneOn = true; log.length = 0; await open({ended: function(w){ log.push(w); if (w === 'off') H.park(); }}); tick(3000); doc.visibilityState = 'hidden'; fire(doc.body, 'visibilitychange'); await settle(); doc.visibilityState = 'visible';
      out.push(log.slice(), line(), R.classList.contains('tk-rec'), live(), xhrs.length, Object.keys(DB).filter(function(k){ return DB[k].held; }).length); await hit('del'); out.push(log.slice(), line()); await undo(); out.push(line()[0]);
      await hit('send'); out.push(log.slice(), xhrs.length, once() === H.once);""")
    assert r[:3] == [["ready", "cap"], "120", 0]
    assert r[3:] == [["ready", "off"], ["cut", "녹음이 섰다", "화면 꺼짐 · 0:03"], True, 0, 1, 1, ["ready", "off", "del"], None, "cut", ["ready", "off", "del", "send"], 2, True]


def test_open_failures_show_the_error_line_and_tell_the_caller():
    r = _run(_OPEN + """await boot(); env.gum = 'NotAllowedError'; await open(); out.push(log.slice(), errb(), !!S().cur, line()); env.gum = 'ok'; env.recBad = true; await open(); out.push(log.slice(), errb(), live());
      env.recBad = false; await frag('', 'data-vfull="1"'); out.push(R.tkRec.open({}), errb()); await frag('', ''); writeOff = true; out.push(R.tkRec.open({}));""")
    assert r == [["fail deny"], "마이크를 쓸 수 없다", False, None, ["fail deny", "fail start"], "녹음을 시작하지 못했다", 0, None, "보내기 전 글이 50통이라 더 녹음할 수 없다", None]
    r = _run(_OPEN + "phoneOn = true; env.gum = 'wait'; await boot(); await open(); doc.visibilityState = 'hidden'; waits[0](); await settle(); out.push(log, live(), notes);")
    assert r == [["fail hidden"], 0, []]


def test_open_level_is_unknown_when_the_meter_does_not_run():
    """소리 재기가 서 있으면 0 이 아니라 「모른다」다 — 조용하다고 읽어 말을 버리지 않는다."""
    assert _run(_OPEN + "env.ctx = 'suspended'; await boot(); await open(); tick(200); out.push(log.db); delete window.AudioContext; H.drop(); await open(); log.db = 1; tick(200); out.push(log.db);") == [None, None]


def test_leaving_the_page_while_open_lets_the_microphone_go_and_keeps_what_was_said():
    r = _run(_OPEN + "await boot(); await open({ended: function(w){ log.push(w); H.park(); }}); recs[0].ondataavailable({data: {size: 500}}); tick(1000); winFire('pagehide'); await settle(); out.push(log, live(), line()[0], Object.keys(DB).length);")
    assert r == [["ready", "left"], 0, "cut", 1]
    r = _run(_OPEN + "await boot(); await open({ended: function(w){ H.drop(); }}); recs[0].ondataavailable({data: {size: 500}}); tick(1000); winFire('pagehide'); await settle(); out.push(live(), line(), Object.keys(DB).length);")
    assert r == [0, None, 0]


def test_the_voice_talk_answers_for_the_message_keys_while_it_is_on():
    """음성 대화가 켜져 있으면 Alt+V·마이크 단추·오류 줄 [다시 시도]는 「말하기」다. 열린 녹음에 녹음 줄의 키가 듣지 않는다. 찾기와 내 글 오가기는 음성 대화를 끝내고 선다."""
    r = _run(_OPEN + """await boot(); var talks = 0, on = true; R.tkVoice = {on: function(){ return on; }, talk: function(){ talks++; return true; }, end: function(){ on = false; }};
      altV(); fire(doc.activeElement, 'keyup', {key: 'v', code: 'KeyV'}); await mic(); out.push(talks, mics.length); await open(); key('Enter', {ctrlKey: true}); key('Escape'); altV(); await settle(); out.push(talks, line(), live(), xhrs.length);
      H.drop(); out.push(R.tkRec.busy(), on, notes);""")
    assert r == [2, 0, 3, None, 1, 0, False, False, []]


# ── 마이크를 누르고 있기(이슈 #20870) ─────────────────────────────────────────────────────────────────
_HOLD = _OPEN + r"""phoneOn = true; var box0 = {left: 280, top: 700, right: 324, bottom: 744, width: 44, height: 44};
  N.prototype.getBoundingClientRect = function(){ return this.tagName === 'FORM' ? {left: 16, top: 700, right: 374, bottom: 744, width: 358, height: 44} : box0; };
  function at(t, x, y, o){ fire(q('.tk-mic'), t, Object.assign({pointerId: 1, pointerType: 'touch', isPrimary: true, button: 0, clientX: 300 + (x || 0), clientY: 720 + (y || 0)}, o || {})); return settle(); }
  function over(){ var e = q('.tk-vhold'); return e ? [e.querySelector('b').textContent, e.querySelector('.vo').textContent] : null; }
  async function press(ms){ await at('pointerdown'); tick(ms); await settle(); }
  async function up(x, y){ await at('pointerup', x, y); fire(q('.tk-mic'), 'click', {detail: 1}); return settle(); }
"""


def test_what_letting_go_means():
    assert _js("[V.letUp(499, 499, false), V.letUp(500, 500, false), V.letUp(3000, 200, false), V.letUp(3000, -1, false), V.letUp(100, 100, true)]") == ["show", "send", "show", "show", "toss"]
    assert _js("[V.drift(0, 0), V.drift(-79, 0), V.drift(-80, 0), V.drift(0, -69), V.drift(0, -70), V.drift(-75, -72), V.drift(60, 40)]") == ["", "", "out", "", "lock", "", ""]


def test_a_short_tap_keeps_recording_hands_free():
    """짧게 누르면 누른 순간부터의 녹음이 그대로 녹음 줄로 이어진다 — 뒤따르는 click 이 둘째 녹음을 열지 않는다. 첫 녹음 규칙도 선다."""
    r = _run(_HOLD + """await boot(); await press(150); out.push(over(), line(), live()); await up(); out.push(line(), recs.length, live(), q('.tk-vrule').hidden, xhrs.length);
      tick(3000); out.push(line()[2]); await hit('send'); out.push(xhrs.length, lastx().body.dur, S().cur); await press(150); await up(); out.push(q('.tk-vrule').hidden);""")
    assert r == [None, None, 1, ["rec", "녹음 중", "0:00 / 2:00"], 1, 1, False, 0, "0:03 / 2:00", 1, "4", None, True]


def test_holding_covers_the_row_and_letting_go_sends():
    r = _run(_HOLD + """await boot(); TA.value = '쓰던 글'; await press(250); out.push(over(), R.classList.contains('tk-rec'), !!q('.tk-vlock'), q('.tk-mic').classList.contains('tk-von'));
      tick(3000); out.push(over()[0], q('.tk-vhold').querySelectorAll('i.on').length); await up(); out.push(over(), !!q('.tk-vlock'), q('.tk-mic').classList.contains('tk-von'), line(), xhrs.length, lastx().body.then, lastx().body.dur, shot(), TA.value, recs.length);""")
    assert r == [["0:00", "밀어서 취소"], False, True, True, "0:03", 4, None, False, False, None, 1, "send", "3", FREE, "쓰던 글", 1]


def test_sliding_left_deletes_with_undo_and_can_be_taken_back():
    r = _run(_HOLD + """await boot(); await press(1500); await at('pointermove', -90); out.push(over()[1]); await at('pointermove', -10); out.push(over()[1]); await at('pointermove', -90); await up(-90);
      out.push(over(), line(), xhrs.length, notes, live()); await undo(); out.push(line()); tick(500); await hit('send'); out.push(xhrs.length, lastx().body.dur);""")
    assert r == ["떼면 취소", "밀어서 취소", None, None, 0, ["녹음을 지웠다"], 0, ["cut", "녹음이 섰다", "0:02"], 1, "2"]


def test_sliding_up_locks_and_lifting_later_does_nothing():
    r = _run(_HOLD + """await boot(); await press(800); await at('pointermove', 0, -75); out.push(line(), over(), live()); tick(2000); await up(0, -75); out.push(line(), xhrs.length, recs.length);""")
    assert r == [["rec", "녹음 중", "0:00 / 2:00"], None, 1, ["rec", "녹음 중", "0:02 / 2:00"], 0, 1]


def test_a_broken_gesture_never_sends():
    """권한 물음·단추가 사라짐은 사람이 뗀 것이 아니다. 마이크가 아직 안 열렸거나 막 열렸을 때 떼도 보내지 않는다."""
    for ev in ("pointercancel", "lostpointercapture"):
        assert _run(_HOLD + f"await boot(); await press(2000); await at('{ev}'); out.push(line()[0], xhrs.length, live());") == ["rec", 0, 1]
    r = _run(_HOLD + """env.gum = 'wait'; await boot(); await press(3000); await up(); out.push(line()[0], recs.length); waits[0](); await settle(); out.push(line()[0], xhrs.length, live());""")
    assert r == ["ask", 0, "rec", 0, 1]
    r = _run(_HOLD + """env.gum = 'NotAllowedError'; await boot(); await press(300); out.push(over(), errb()); await up(); out.push(line(), !!S().cur);""")
    assert r[:3] == [None, "마이크를 쓸 수 없다", None]


def test_the_phone_buzzes_when_the_meaning_changes():
    """떼면 보내게 된 때, 취소 자리에 들고 난 때, 잠긴 때 — 손가락이 마이크를 가려 눈으로 못 보는 순간이다. 짧게 누른 것은 울리지 않는다."""
    r = _run(_HOLD + """await boot(); await press(150); await up(); out.push(buzzes.length); await hit('del'); tick(500); await press(600); out.push(buzzes.splice(0)); await at('pointermove', -90); await at('pointermove', -20); out.push(buzzes.splice(0));
      await at('pointermove', 0, -75); out.push(buzzes.splice(0));""")
    assert r == [0, [10], [10, 5], [10]]


def test_on_a_phone_the_label_drops_the_keyboard_shortcut():
    look = "await boot(); out.push(q('.tk-mic').getAttribute('aria-label'));"
    assert _run(_HOLD + look) == ["음성 메시지"]
    assert _run(look) == ["음성 메시지 — Alt+V"]


def test_the_cap_and_a_dark_screen_stop_a_held_recording_without_sending():
    r = _run(_HOLD + """await boot(); await press(121000); out.push(line(), over(), xhrs.length); await up(); out.push(xhrs.length, line()[0]);""")
    assert r == [["cut", "녹음이 섰다", "상한 2:00"], None, 0, 0, "cut"]
    r = _run(_HOLD + """await boot(); await press(2000); doc.visibilityState = 'hidden'; fire(doc.body, 'visibilitychange'); await settle(); out.push(line()[0], over(), xhrs.length, live());""")
    assert r == ["cut", None, 0, 0]


def test_a_double_press_on_edit_does_not_open_a_new_recording():
    """폰에서는 「고치기」가 걷힌 자리에 마이크가 선다 — 거듭 누른 둘째 누름이 모르는 녹음을 켜면 안 된다."""
    r = _run(_HOLD + """await boot(); await press(150); await up(); tick(3000); await hit('edit'); tick(150); await press(80); await up(); out.push(recs.length, live(), !!S().cur); tick(500); await press(100); await up(); out.push(recs.length);""")
    assert r == [1, 0, False, 2]


def test_a_mic_hidden_while_held_never_sends():
    """글 칸이 잠기거나 작성 줄이 가려져도 브라우저는 손짓을 끊지 않는다 — 떼는 때에 단추가 보이나를 본다."""
    r = _run(_HOLD + """await boot(); await press(2000); q('.tk-mic').getClientRects = function(){ return []; }; await up(); out.push(line()[0], xhrs.length, live());""")
    assert r == ["rec", 0, 1]


def test_a_blocked_microphone_is_asked_once_per_tap():
    r = _run(_HOLD + """env.gum = 'NotAllowedError'; var asks = 0, g = fakeNav.mediaDevices.getUserMedia; fakeNav.mediaDevices.getUserMedia = function(){ asks++; return g.apply(this, arguments); };
      await boot(); await press(100); await up(); out.push(asks, errb()); await press(100); await up(); out.push(asks);""")
    assert r == [1, "마이크를 쓸 수 없다", 2]


def test_mouse_and_second_finger_go_the_old_way():
    r = _run(_HOLD + """phoneOn = false; await boot(); await at('pointerdown', 0, 0, {pointerType: 'mouse'}); out.push(recs.length); await at('pointerdown', 0, 0, {isPrimary: false, pointerId: 2}); out.push(recs.length); await mic(); out.push(line()[0], recs.length);""")
    assert r == [0, 0, "rec", 1]


def test_a_mouse_holds_in_the_narrow_secretary_window():
    r = _run(_HOLD + """phoneOn = false; narrowOn = true; await boot(); await at('pointerdown', 0, 0, {pointerType: 'mouse'}); tick(3000); await settle(); out.push(over()[1]); await up(); out.push(xhrs.length, line());""")
    assert r == ["밀어서 취소", 1, None]


def test_recording_says_someone_is_here_and_stops_saying_it():
    """저절로 깔기가 녹음을 끊지 않게(이슈 #20877) — 녹음하는 동안만 `window.wdTyping` 을 부른다(20초 간격은 그 함수가 지킨다)."""
    r = _run("""var n = 0; await boot(); window.wdTyping = function(){ n++; }; await mic(); tick(1000); await settle(); out.push(n > 0);
      await hit('del'); var was = n; tick(30000); await settle(); out.push(n === was);""")
    assert r == [True, True]
