"""web/callapp.js·web/callaudio.js·web/call.js(이슈 #20871) — 앱과 말하는 다리, 통화의 소리 줄, 통화를 쥐는 맨 위 문서. 가짜 시계, 가짜 망, 가짜 소리 장치로 node 에서 돌린다.
진짜 마이크와 소리는 브라우저에서만 재진다 — 그 몫은 라이브 하네스다. 싣는 자리(맨 위 문서 셋)와 `ui.call_on` 은 끝의 파이썬 시험이 잰다."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import desk
import plugin_registry
import stageshell
import ui

# 가짜 시계 `T.go(ms)` 는 사이사이 약속을 비운다. 망은 `NET.on(주소, 옵션)` 이 답하고, 긴 응답은 `DOWN[k].line(줄)`·`.drop()` 으로 시험이 흘린다.
_HEAD = r"""
var REAL = setImmediate;
function flush(){ return new Promise(function(r){ REAL(function(){ REAL(r); }); }); }
var T = {now: 1e12, list: [], id: 0, go: async function(ms){
  var end = T.now + ms, i;
  await flush();
  for(;;){
    T.list.sort(function(a, b){ return a.at - b.at || a.id - b.id; });
    if(!T.list.length || T.list[0].at > end) break;
    i = T.list.shift(); T.now = Math.max(T.now, i.at); i.f(); await flush();
  }
  T.now = end; await flush();
}};
Date.now = function(){ return T.now; };
setTimeout = function(f, ms){ T.list.push({id: ++T.id, at: T.now + (ms || 0), f: f}); return T.id; };
clearTimeout = function(id){ T.list = T.list.filter(function(x){ return x.id !== id; }); };
function Param(v){ this.value = v; this.log = []; }
Param.prototype = {cancelScheduledValues: function(){}, setValueAtTime: function(v, t){ this.log.push(['set', v, +(t - CTX.t0).toFixed(3)]); this.value = v; },
  linearRampToValueAtTime: function(v, t){ this.log.push(['ramp', v, +(t - CTX.t0).toFixed(3)]); this.value = v; }, exponentialRampToValueAtTime: function(){}};
/* `notes` 는 걸린 음 [높이, 시작, 멎는 때]. `stall(초)` 는 지금부터 그만큼 소리 시계를 세운다 — 폰은 소리 길을 바꾸는 동안 그렇다. `spans` 는 걸린 소리마다의 {k 이름, at, end}(소리 시계) */
var CTX = {t0: 0, played: [], tones: 0, all: [], notes: [], spans: [], was: 0, froze: [0, 0],
  lag: function(){ return CTX.was + Math.min(Math.max(T.now - CTX.froze[0], 0), CTX.froze[1]); }, stall: function(sec){ CTX.was = CTX.lag(); CTX.froze = [T.now, sec * 1000]; }};
/* `HEAR(이름)` 은 신호음이나 말(「.이름」)이 걸릴 때마다 불린다. 신호음은 음의 높이와 길이가 `TON`(진짜 표)의 것과 차례로 맞을 때다 — 대기음은 길이가 달라 안 걸린다 */
var HEAR = function(){}, TON = {}, RUN = [];
function rang(f, sec){
  RUN.push(f + ':' + sec.toFixed(2)); var now = RUN.join(), ks = Object.keys(TON).filter(function(k){ return (TON[k].map(function(n){ return n[0] + ':' + n[2].toFixed(2); }).join() + ',').indexOf(now + ',') === 0; });
  if(!ks.length) RUN = []; else ks.forEach(function(k){ if(TON[k].length === RUN.length){ RUN = []; HEAR(k); } });
}
/* 소리 시계가 `end` 에 닿으면 `me.onended` — 그사이 시계가 섰으면 그만큼 늦다 */
function ends(c, me, end){ me.t = setTimeout(function again(){ var left = end - c.currentTime; if(left > 1e-5) me.t = setTimeout(again, Math.max(1, left * 1000)); else if(me.onended) me.onended(); }, (end - c.currentTime) * 1000); }
/* 지금 나는 소리의 이름(들리지 않는 40Hz 는 뺀다). `ears(ms)` 는 그동안 난 것을 모은다 */
function sounding(){ var t = CTX.all[CTX.all.length - 1].currentTime; return CTX.spans.filter(function(x){ return x.at <= t && t < x.end && x.k !== 40; }).map(function(x){ return x.k; }); }
async function ears(ms){ var got = []; for(; ms > 0; ms -= 20){ sounding().forEach(function(k){ if(got.indexOf(k) < 0) got.push(k); }); await T.go(20); } return got; }
/* 함께 난 두 목소리(말과 대답)의 짝 */
function clash(){ var v = CTX.spans.filter(function(x){ return typeof x.k === 'string' && x.end > x.at; }), got = [];
  v.forEach(function(a, i){ v.slice(i + 1).forEach(function(b){ if(Math.min(a.end, b.end) - Math.max(a.at, b.at) > 1e-3) got.push(a.k + '+' + b.k); }); }); return got; }
function Ctx(){ this.state = 'running'; this.destination = {}; this.gains = []; CTX.all.push(this); }
Ctx.prototype = {
  get currentTime(){ return (T.now - 1e12 - CTX.lag()) / 1000; },
  resume: function(){ this.state = Ctx.stuck ? 'suspended' : 'running'; return Promise.resolve(); },
  suspend: function(){ this.state = 'suspended'; return Promise.resolve(); }, close: function(){ this.state = 'closed'; return Promise.resolve(); },
  createGain: function(){ var g = {gain: new Param(1), connect: function(){}, disconnect: function(){}}; this.gains.push(g); return g; },
  createOscillator: function(){ CTX.tones++; var c = this, n = [0, 0, 0], x = {k: 0, at: 0, end: 1e9}, o = {frequency: {}, onended: null, connect: function(){},
    start: function(at){ n[0] = x.k = o.frequency.value; n[1] = +at.toFixed(2); x.at = at; CTX.notes.push(n); CTX.spans.push(x); },
    stop: function(at){ var first = x.end === 1e9; at = at || c.currentTime; n[2] = +at.toFixed(2); x.end = Math.min(x.end, at); clearTimeout(o.t); ends(c, o, at); if(first) rang(x.k, at - x.at); }}; return o; },
  /* 소리 글자는 「이름:초:푸는 데 드는 ms」 이고 「bad」 면 못 푼다 */
  decodeAudioData: function(b){ var s = Buffer.from(b).toString().split(':');
    return new Promise(function(ok, no){ setTimeout(function(){ s[0] === 'bad' ? no(new Error('x')) : ok({name: s[0], duration: +s[1]}); }, +s[2] || 0); }); },
  createBufferSource: function(){
    var c = this, x = {}, me = {onended: null, connect: function(){}, start: function(at){ me.at = at; CTX.played.push([me.buffer.name, +at.toFixed(2)]); x = {k: me.buffer.name, at: at, end: at + me.buffer.duration}; CTX.spans.push(x);
        ends(c, me, x.end); if(x.k[0] === '.') HEAR(x.k); },
      stop: function(at){ CTX.played.push(['stop ' + me.buffer.name, at ? +at.toFixed(2) : 0]); x.end = Math.min(x.end, at || c.currentTime); clearTimeout(me.t); }};
    return me; }
};
function snd(name, sec, ms){ return Buffer.from(name + ':' + sec + ':' + (ms || 0)).toString('base64'); }
function Doc(parent){
  var w = {listeners: {}, isSecureContext: true, WD_BASE: '/w', location: {}};
  w.parent = parent || w;
  w.addEventListener = function(k, f){ (w.listeners[k] = w.listeners[k] || []).push(f); };
  w.fire = function(k, e){ (w.listeners[k] || []).forEach(function(f){ f(e || {}); }); };
  w.document = {listeners: {}, visibilityState: 'visible', readyState: 'complete', querySelector: function(){ return {getAttribute: function(){ return 'tk'; }}; },
    addEventListener: function(k, f){ (w.document.listeners[k] = w.document.listeners[k] || []).push(f); }};
  w.show = function(v){ w.document.visibilityState = v; (w.document.listeners.visibilitychange || []).forEach(function(f){ f(); }); };
  return w;
}
var STORE = {}, sessionStorage = {getItem: function(k){ return k in STORE ? STORE[k] : null; }, setItem: function(k, v){ STORE[k] = v; }, removeItem: function(k){ delete STORE[k]; }};
var BUZZ = [], NAV = {userAgent: 'x', userAgentData: {mobile: false}, vibrate: function(p){ BUZZ.push(p); }}; Object.defineProperty(globalThis, 'navigator', {value: NAV, configurable: true});
/* 마이크 대역 — 앞 파일의 진짜 `mic` 자리에 앉는다. `MIC.on` 으로 시험이 조각과 크기를 넣는다 */
var MIC = {open: 0, fail: false, mutes: [], ats: [], gate: null}, STUCK = false;      /* STUCK — 비우기가 영영 안 끝나는 기기. `ats` 는 청한 자리, `gate` 가 배열이면 여는 것이 거기 쌓여 기다리고, `as` 는 실제로 연 자리를 정한다 */
/* 앱의 다리 대역 — `sent` 는 쪽이 보낸 말, `tell` 은 앱이 보내는 말(글이면 그대로 넣는다). `load` 앞에 심는다 */
function Bridge(w){ var b = {sent: [], postMessage: function(s){ b.sent.push(JSON.parse(s)); }, tell: function(m){ b.onmessage({data: typeof m === 'string' ? m : JSON.stringify(m)}); }}; w.wdCallApp = b; return b; }
function load(w, real){
  new Function('window', WAIT)(w);
  new Function('window', APP)(w);
  new Function('window', 'document', 'sessionStorage', AUDIO)(w, w.document, sessionStorage);
  if(!real){
    w.WDCallAudio.can = function(){ return true; };
    w.WDCallAudio.context = function(){ return new Ctx(); };
    w.WDCallAudio.mic = function(c, on, at){ MIC.ats.push(at || ''); if(MIC.gate) return new Promise(function(ok){ MIC.gate.push(ok); }).then(function(){ return made(c, on, at); }); return made(c, on, at); };
    function made(c, on, at){ if(MIC.fail === true || MIC.fail && MIC.fail === at) return Promise.reject(new Error('no')); MIC.open++; MIC.on = on;
      return Promise.resolve({at: MIC.as ? MIC.as(at) : at, mute: function(b){ MIC.mutes.push(b); return Promise.resolve(); }, close: function(){ MIC.open--; },
        flush: function(){ if(MIC.rest){ var u = MIC.rest; MIC.rest = null; on.piece(u); } return STUCK ? new Promise(function(){}) : Promise.resolve(); }}); }
  }
  new Function('window', 'document', 'sessionStorage', CALL)(w, w.document, sessionStorage);
  return w;
}
var LOG = [], DOWN = [], ACTS = [], UPS = [];
var NET = {start: function(){ return {call: 'c1'}; }, dead: false, down: 200, up: 200, act: 200};
function reply(code, o){ return {status: code, ok: code < 300, json: function(){ return Promise.resolve(o || {}); }, text: function(){ return Promise.resolve(''); }}; }
fetch = function(url, o){
  return new Promise(function(ok, no){
    if(o.signal) o.signal.addEventListener('abort', function(){ no(new Error('abort')); });
    var path = url.replace('/w/call/', ''), k = path.split('/')[0];
    LOG.push(path);
    if(o.headers['X-Watchdog-Token'] !== 'tk') throw new Error('token');
    if(NET.dead) return no(new Error('net'));
    if(k === 'start'){ var s = NET.start(JSON.parse(o.body)); if(s.login){ s = reply(200); s.redirected = true; return ok(s); } return ok(reply(s.status || (s.error ? 409 : 200), s)); }
    if(k === 'now') return ok(reply(200, NET.now));
    if(k === 'words') return NET.words ? ok(reply(200, NET.words)) : ok(reply(404));
    if(k === 'act'){ var a = JSON.parse(o.body); if(NET.stuck && NET.stuck === a.name) return; if(NET.act === 200) ACTS.push(a); return ok(reply(NET.act, {ok: true})); }
    if(k === 'up'){ UPS.push([+path.split('/')[2], T.now - 1e12]); return NET.hang ? NET.hang.push(function(){ ok(reply(200)); }) : ok(reply(NET.up)); }
    if(NET.down !== 200) return ok(reply(NET.down));
    if(NET.login){ var l = reply(200), one = ['<!doctype html>\n']; l.redirected = true; l.body = {getReader: function(){ return {read: function(){ return Promise.resolve(one.length ? {value: new TextEncoder().encode(one.pop()), done: false} : {done: true}); }}; }}; return ok(l); }
    var wait = null, buf = [], over = false;
    function give(){ if(!wait) return; if(buf.length){ var b = buf.shift(), w1 = wait; wait = null; w1.ok({value: new TextEncoder().encode(b), done: false}); }
      else if(over){ var w2 = wait; wait = null; over === 'end' ? w2.ok({done: true}) : w2.no(new Error('cut')); } }
    if(o.signal) o.signal.addEventListener('abort', function(){ over = 'cut'; give(); });
    DOWN.push({after: +path.split('after=')[1], raw: function(s){ buf.push(s); give(); }, line: function(d){ buf.push(JSON.stringify(d) + '\n'); give(); }, drop: function(){ over = 'end'; give(); }});
    var r = reply(200); r.body = {getReader: function(){ return {read: function(){ return new Promise(function(a, b){ wait = {ok: a, no: b}; give(); }); }}; }};
    ok(r);
  });
};
function D(){ return DOWN[DOWN.length - 1]; }
async function up(o){ var w = load(Doc()); w.seen = []; w.wdCall.on(function(s){ var k = s.s + (s.err ? ':' + s.err : ''); if(w.seen[w.seen.length - 1] !== k) w.seen.push(k); });
  w.wdCall.start(20871, '#20871', o && o.take); await T.go(0); return w; }
function out(o){ console.log(JSON.stringify(o)); }
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 통화 스크립트 동작 검사를 건너뛴다")
    js = ("var WAIT = " + json.dumps(ui.CALLWAIT_JS) + ", APP = " + json.dumps(ui.CALLAPP_JS) + ", AUDIO = " + json.dumps(ui.CALLAUDIO_JS) + ", CALL = " + json.dumps(ui.CALL_JS) + ";\n" + _HEAD
          + "(async function(){\n" + body + "\n})().catch(function(e){ console.error(e); process.exit(1); });")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# ── 조각과 끼어들기 ───────────────────────────────────────────────────────

def test_a_piece_is_length_then_packet_repeated():
    got = _run("var A = load(Doc(), true).WDCallAudio; out(Array.from(A.pack([new Uint8Array([7, 8]), new Uint8Array(300).fill(1)])).slice(0, 7).concat(A.pack([]).length));")
    assert got == [0, 2, 7, 8, 1, 44, 1, 0]


_BARGE = """var b = load(Doc(), true).WDCallAudio.barge(), got = [];
function say(db, n, on){ for(var i = 0; i < n; i++){ var r = b.feed(db, .02, on !== false); if(r) got.push(r + '@' + i); } }
"""


def test_a_quarter_second_of_sound_ducks_the_answer():
    assert _run(_BARGE + "say(-30, 12); out(got.length); ") == 0
    assert _run(_BARGE + "say(-30, 14); out(got);") == ["duck@12"]
    assert _run(_BARGE + "say(-41, 200); out(got);") == []
    assert _run(_BARGE + "say(-30, 7); say(-60, 3); say(-30, 7); out(got);") == ["duck@5"]      # 낱말 사이의 짧은 틈은 이어진 말이다
    assert _run(_BARGE + "say(-30, 7); say(-60, 8); say(-30, 7); out(got);") == []
    assert _run(_BARGE + "say(-30, 50, false); out(got);") == []                                # 대답이 없으면 줄일 것도 없다


def test_ducked_sound_comes_back_by_itself_when_the_server_never_heard_a_voice():
    assert _run(_BARGE + "say(-30, 14); got = []; say(-60, 90); out(got);") == ["back@74"]
    got = _run(_BARGE + "say(-30, 14); got = []; say(-30, 400); out(got);")                     # 이어지는 소음 — 한 번 되돌리면 다시 안 줄인다
    assert [x.split("@")[0] for x in got] == ["back"]
    assert _run(_BARGE + "say(-30, 14); b.calm(); got = []; say(-30, 100); say(-60, 10); say(-30, 20); out(got);") == ["duck@12"]


# ── 대답 소리의 줄 ────────────────────────────────────────────────────────

_PLAYER = """var heard = [], busy = [], said = [], c = new Ctx(), p = load(Doc(), true).WDCallAudio.player(c, {heard: function(i){ heard.push(i.line + '.' + i.i); }, busy: function(b){ busy.push(b); }, aside: function(left){ said.push(+left.toFixed(2)); }});
"""


def test_sentences_play_in_order_without_a_gap_even_if_the_first_decodes_last():
    got = _run(_PLAYER + "p.add(5, 0, 1, snd('a', 1, 300)); p.add(5, 1, 2, snd('b', 2, 10)); await T.go(5000); out({played: CTX.played, heard: heard, busy: busy});")
    assert got == {"played": [["a", 0.32], ["b", 1.32]], "heard": ["5.0", "5.1"], "busy": [True, False]}


def test_a_sound_that_cannot_be_read_does_not_block_the_line():
    got = _run(_PLAYER + "p.add(5, 0, 1, snd('bad', 1)); p.add(5, 1, 2, snd('b', 1)); p.add(5, 2, 3, ''); await T.go(3000); out([CTX.played.map(function(x){ return x[0]; }), heard]);")
    assert got == [["b"], ["5.0", "5.1", "5.2"]]


def test_hush_fades_the_line_in_80ms_and_drops_what_comes_late():
    got = _run(_PLAYER + """p.add(5, 0, 1, snd('a', 2)); p.add(5, 1, 2, snd('b', 2)); await T.go(1020);
        var was = p.hush(5), fade = c.gains[1].gain.log.slice(-1)[0]; p.add(5, 2, 3, snd('c', 1)); await T.go(5000);
        out({was: was, fade: fade, played: CTX.played, heard: heard, busy: busy, again: p.hush(5)});""")
    assert got["was"] == {"i": 0, "part": 0.5} and got["fade"] == ["ramp", 0, 1.1]
    assert [x[0] for x in got["played"]] == ["a", "b", "stop a", "stop b"] and got["played"][2][1] == 1.1
    assert got["heard"] == [] and got["busy"] == [True, False] and got["again"] is None


def test_hush_pulls_the_next_answer_forward():
    got = _run(_PLAYER + "p.add(5, 0, 1, snd('a', 5)); p.add(6, 0, 2, snd('b', 1)); await T.go(1000); p.hush(5); await T.go(3000); out([CTX.played, heard]);")
    assert got == [[["a", 0.02], ["b", 5.02], ["stop a", 1.08], ["stop b", 0], ["b", 1.08]], ["6.0"]]


def test_ducking_is_a_fifth_and_ends_with_the_answer():
    got = _run(_PLAYER + "p.add(5, 0, 1, snd('a', 1)); await T.go(100); p.duck(); var v = c.gains[0].gain.value; await T.go(2000); out([v, c.gains[0].gain.value]);")
    assert got == [0.2, 1]


def test_a_word_set_while_a_sentence_plays_waits_for_it_and_goes_before_the_rest():
    got = _run(_PLAYER + """TON = load(Doc(), true).WDCallAudio.TONES; HEAR = function(k){ busy.push(k); }; p.add(5, 0, 1, snd('a', 2)); p.add(5, 1, 2, snd('b', 1)); await T.go(1000); var was = p.saying(); p.aside('rest', [{name: '.x', duration: 1}]); p.aside('', [{name: '.y', duration: 1}]);
      var s = [was, p.saying(), p.line(), p.busy()]; await T.go(9000); out([s, CTX.spans.filter(function(x){ return x.end > x.at; }).map(function(x){ return [x.k, +x.at.toFixed(2)]; }), heard, busy, said, p.saying()]);""")
    assert got[0] == [False, True, 5, True]
    assert got[1] == [["a", 0.02], [784, 2.02], [523, 2.13], [".x", 2.39], [".y", 3.39], ["b", 4.39]]
    assert got[2] == ["5.0", "5.1"] and got[3] == [True, "rest", ".x", ".y", False] and got[4] == [2.39, 3.39, 0, 0] and got[5] is False, "정해진 말은 대답이 아니다 — 들었다고도 말하는 중이라고도 안 한다"


def test_a_word_alone_is_not_an_answer():
    got = _run(_PLAYER + "p.aside('', [{name: '.x', duration: 1}]); p.add(5, 0, 1, ''); var a = [p.line(), p.busy(), p.saying()]; p.aside('', []); await T.go(3000); out([a, CTX.played, heard, busy, said]);")
    assert got == [[5, False, True], [[".x", 0.02]], ["5.0"], [], [1.02, 0]]


def test_holding_throws_the_word_away_and_one_set_while_held_goes_first():
    got = _run(_PLAYER + """p.aside('mute', [{name: '.x', duration: 2}]); p.add(5, 0, 1, snd('a', 1)); await T.go(1000); p.hold(true); var a = [p.saying(), p.held(), p.line()]; p.aside('', [{name: '.y', duration: 1}]); p.hold(true, true); await T.go(1000); var b = CTX.played.length; CTX.played = []; p.hold(false); await T.go(5000);
      out([a, b, CTX.played.map(function(x){ return x[0]; }), heard, p.held()]);""")
    assert got == [[False, True, 5], 4, [".y", "a"], ["5.0"], False]


def test_waiting_for_the_way_keeps_the_word_and_a_stop_throws_even_a_waiting_one():
    got = _run(_PLAYER + """p.aside('', [{name: '.x', duration: 1}]); await T.go(300); p.hold(true, true); await T.go(200); var a = [p.saying(), clash()]; CTX.played = []; p.hold(false); await T.go(2000); a.push(CTX.played.map(function(x){ return x[0]; }));
      p.hold(true, true); p.aside('', [{name: '.y', duration: 1}]); p.hold(true); var b = p.saying(); CTX.played = []; p.hold(false); await T.go(2000); out([a, b, CTX.played]);""")
    assert got == [[True, [], [".x"]], False, []]


def test_a_stopped_audio_clock_cannot_put_two_voices_on_each_other():
    got = _run(_PLAYER + "p.aside('', [{name: '.x', duration: 1}]); await T.go(500); CTX.stall(.7); p.add(5, 0, 1, snd('a', 1)); await T.go(5000); out([CTX.played, clash(), T.list.length]);")
    assert got == [[[".x", 0.02], ["a", 1.02]], [], 0]


# ── 대기음 ─────────────────────────────────────────────────────────────────

def test_a_held_line_waits_and_starts_the_cut_sentence_over():
    """앱이 쥔 통화는 소리 통로를 못 재운다 — 재우면 60초 뒤 폰이 쪽을 얼린다. 그래서 줄만 세운다."""
    got = _run(_PLAYER + """p.add(1, 0, 1, snd('a', 1)); p.add(1, 1, 2, snd('b', 2)); await T.go(1500); p.hold(true); p.hold(true); p.add(1, 2, 3, snd('c', 1)); p.add(1, 3, 4, ''); await T.go(60000);
      var was = [heard.slice(), p.busy(), p.line(), c.state]; CTX.played = []; p.hold(false); await T.go(5000); out([was, CTX.played.map(function(x){ return x[0]; }), heard, busy]);""")
    assert got == [[["1.0"], False, 1, "running"], ["b", "c"], ["1.0", "1.1", "1.2", "1.3"], [True, False, True, False]]


_HOLD = """var c = new Ctx(), h = load(Doc(), true).WDCallAudio.holder(c); function live(){ var t = c.currentTime; return CTX.notes.filter(function(n){ return n[2] > t + .05; }).length; }
"""


def test_the_waiting_tone_repeats_its_measured_notes_and_is_scheduled_only_a_little_ahead():
    got = _run(_HOLD + "h.set('drop'); h.on(true); await T.go(0); var first = CTX.notes.slice(); await T.go(9000); out([first, CTX.notes.map(function(n){ return n.slice(0, 2); })]);")
    assert got[0] == [[784, 0.05, 0.57], [1175, 0.22, 0.94]], "처음에는 한 번 몫만 건다"
    assert got[1] == [[784, 0.05], [1175, 0.22], [784, 4.05], [1175, 4.22], [784, 8.05], [1175, 8.22]]
    got = _run("var H = load(Doc(), true).WDCallAudio.HOLDS; out(Object.keys(H).map(function(k){ return [k, H[k].every, H[k].notes.map(function(n){ return [n[1], n[4]]; })]; }));")
    assert got == [["ring", 4, [[1050, 0.045], [1100, 0.045]]], ["drop", 4, [[784, 0.11], [1175, 0.09]]], ["tick", 2.5, [[1250, 0.14], [1000, 0.14]]],
                   ["song", 6.4, [[f * 3, 0.05] for f in (262, 330, 392, 494, 440, 349, 294, 392)]], ["mute", 8, [[330, 0.05]]]], "엔진이 사람 말로 안 잡는다고 잰 값이다. `mute` 는 마이크가 막혔을 때만 난다"
    got = _run(_HOLD + "h.set('song'); h.on(true); await T.go(0); out(CTX.notes.length);")
    assert got == 2, "긴 가락도 1초 남짓만 걸어 둔다"


def test_the_waiting_tone_dies_within_50ms_and_starts_over_from_its_first_note():
    got = _run(_HOLD + "h.set('song'); h.on(true); await T.go(1700); var g = c.gains[0].gain; h.on(false); var fade = g.log.slice(-1)[0], left = live(), n = CTX.notes.length; await T.go(3000);"
               "var quiet = CTX.notes.length - n; h.on(true); out({fade: fade, left: left, quiet: quiet, again: CTX.notes[n], other: c.gains.length > 1});")
    assert got == {"fade": ["ramp", 0, 1.74], "left": 0, "quiet": 0, "again": [786, 4.75, 6.47], "other": True}
    assert _run(_HOLD + "h.on(true); h.set('nope'); h.on(true); c.state = 'suspended'; h.set('drop'); h.on(true); await T.go(5000); out(CTX.notes.length);") == 0


def test_changing_the_waiting_tone_while_it_sounds_switches_at_once():
    """설정에서 소리를 바꾸거나 상태 줄이 다른 이름을 실어 오면 앞 소리를 걷고 새 소리의 첫 음부터 낸다."""
    got = _run(_HOLD + "h.set('song'); h.on(true); await T.go(1000); var n = CTX.notes.length; h.set('tick'); var old = CTX.notes.slice(0, n).filter(function(x){ return x[2] > c.currentTime + .05; }).length;"
               "await T.go(0); out([old, CTX.notes.slice(n).map(function(x){ return x[0]; })]);")
    assert got == [0, [1250, 1000]]


def test_notes_missed_while_the_clock_stood_are_not_played_in_a_burst():
    """가려진 탭에서 시계가 밀리면 지나간 음을 한꺼번에 내지 않고 지금부터 다시 센다."""
    got = _run(_HOLD + "h.set('tick'); h.on(true); await T.go(0); var n = CTX.notes.length; T.now += 20000; await T.go(300); var t = c.currentTime; out([n, CTX.notes.slice(n).map(function(x){ return [x[0], x[1] >= t - .3]; })]);")
    assert got[0] == 2 and 0 < len(got[1]) <= 2 and all(late for _f, late in got[1]), got


@pytest.mark.parametrize("w, o, want", [
    ({}, {}, True), ({"k": "queue"}, {}, True), ({"k": "wake"}, {}, True),
    ({"k": "ask"}, {}, False), ({"k": "ended"}, {}, False), ({"k": "limit"}, {}, False), ({"k": "fail"}, {}, False), ({"k": "halt"}, {}, False), ({"k": "unk"}, {}, False), ({"k": "done"}, {}, False),
    ({"tone": ""}, {}, False), ({}, {"voice": 5}, False), ({}, {"words": 3}, False), ({}, {"busy": True}, False),
    ({}, {"s": "think"}, False), ({}, {"s": "speak"}, False), ({}, {"s": "relink"}, False), ({}, {"s": "paused"}, False), ({}, {"s": "dial"}, False),
])
def test_when_the_waiting_tone_may_sound(w, o, want):
    w, o = {"k": "work", "tone": "drop", **w}, {"s": "listen", "voice": 0, "words": 0, "busy": False, **o}
    assert _run(f"out(load(Doc(), true).WDCallWait.rings({json.dumps(w)}, {json.dumps(o)}));") is want
    assert _run("out(load(Doc(), true).WDCallWait.rings(null, {s: 'listen'}));") is False


@pytest.mark.parametrize("w, o, want", [
    (None, {}, True), ({"k": "work", "tone": "drop"}, {}, True), ({"k": "ask", "tone": "drop"}, {}, True), ({"k": "work", "tone": ""}, {}, True),
    (None, {"look": {"what": "이슈 목록", "tone": ""}}, False), (None, {"look": None}, False), ({"k": "work", "tone": "drop"}, {"look": None}, False),
    (None, {"voice": 5}, False), (None, {"words": 3}, False), (None, {"busy": True}, False),
    (None, {"s": "listen"}, False), (None, {"s": "speak"}, False), (None, {"s": "relink"}, False), (None, {"s": "paused"}, False), ({"k": "work", "tone": ""}, {"s": "listen"}, False),
])
def test_the_waiting_tone_also_sounds_while_it_looks_something_up(w, o, want):
    o = {"s": "think", "voice": 0, "words": 0, "busy": False, "look": {"what": "이슈 목록", "tone": "drop"}, **o}
    assert _run(f"out(load(Doc(), true).WDCallWait.rings({json.dumps(w)}, {json.dumps(o)}));") is want


_WAIT = """var w = await up(), n = 0; function L(d){ D().line(Object.assign({n: ++n}, d)); } function on(){ var t = (T.now - 1e12) / 1000; return CTX.notes.some(function(x){ return x[2] > t + .05; }); }
  function W(k, o){ L(Object.assign({t: 'wait', k: k, what: '', gone_ms: 0, jobs: 1, still: false, tone: 'drop'}, o)); }
  L({t: 'state', s: 'listen'}); await T.go(10);
"""


def test_the_wait_line_is_kept_with_the_time_it_was_handed():
    got = _run(_WAIT + """var none = w.wdCall.state().wait; W('work', {what: '파일을 읽는 중', gone_ms: 37000, jobs: 2, still: true}); await T.go(0); var s = w.wdCall.state().wait; s.at -= T.now;
        W('ask'); await T.go(0); var k = w.wdCall.state().wait.k; W(''); await T.go(0); var gone = w.wdCall.state().wait; W('work'); await T.go(0); w.wdCall.end(); out([none, s, k, gone, w.wdCall.state().wait]);""")
    assert got == [None, {"k": "work", "what": "파일을 읽는 중", "n": 2, "still": True, "tone": "drop", "at": -37000}, "ask", None, None]


def test_an_activity_stands_three_seconds_and_skips_to_the_newest():
    got = _run(_WAIT + """var got = []; function see(){ got.push(w.wdCall.state().wait.what); } W('work', {what: 'a'}); await T.go(1000); W('work', {what: 'b'}); await T.go(1000); see(); W('work', {what: 'c'}); await T.go(900); see(); await T.go(200); see();
        W('work', {what: 'd'}); await T.go(100); W('work', {what: 'c'}); await T.go(5000); see(); W('work', {what: 'e'}); await T.go(0); see(); W('ask', {what: ''}); await T.go(5000); out([got, w.wdCall.state().wait.k]);""")
    assert got == [["a", "a", "c", "c", "e"], "ask"], "한 낱말이 3초 서고, 지나간 것은 건너뛰고, 다른 상태는 바로 선다"


def test_what_i_stopped_myself_leaves_after_four_seconds():
    got = _run(_WAIT + "W('halt'); await T.go(3900); var a = w.wdCall.state().wait.k; await T.go(200); var b = w.wdCall.state().wait; W('halt'); await T.go(2000); W('work'); await T.go(4000); out([a, b, w.wdCall.state().wait.k]);")
    assert got == ["halt", None, "work"]


def test_the_tone_stops_at_once_for_everything_that_talks_and_comes_back_after_a_second():
    got = _run(_WAIT + """var r = {}; async function back(k){ r[k] = on(); return r; } function first(){ var b = CTX.notes.length; return async function(k){ await T.go(900); r[k + ' soon'] = CTX.notes.length > b; await T.go(300); r[k + ' again'] = on(); }; }
        W('work'); var f = first(); await f('start');
        L({t: 'voice', on: true}); await T.go(0); back('voice'); L({t: 'voice', on: false}); f = first(); await f('voice');
        L({t: 'hear', line: 3, text: '그', done: false}); await T.go(0); back('words'); L({t: 'hear', line: 3, text: '그', done: true}); f = first(); await f('words');
        L({t: 'say', line: 9, i: 0, text: '네', snd: snd('a', 1, 500), last: true, kind: 'wait'}); await T.go(0); back('say'); await T.go(1510); f = first(); await f('say');
        L({t: 'state', s: 'think'}); await T.go(0); back('think'); L({t: 'state', s: 'listen'}); f = first(); await f('think');
        D().drop(); await T.go(0); back('relink'); await T.go(300); f = first(); await f('relink');
        w.wdCall.mute(true); await T.go(0); await T.go(200); back('mute'); W('ask'); await T.go(0); back('ask'); W('work', {tone: ''}); await T.go(3000); back('off'); W('queue'); f = first(); await f('queue');
        w.wdCall.end(); await T.go(0); back('end'); out(r);""")
    assert [k for k, v in got.items() if k.endswith(" soon") and v] == [] and [k for k, v in got.items() if k.endswith(" again") and not v] == []
    assert {k: v for k, v in got.items() if " " not in k} == {"voice": False, "words": False, "say": False, "think": False, "relink": False, "mute": True, "ask": False, "off": False, "end": False}, \
        "음소거하고 기다려도 난다. 대답은 푸는 동안부터 비켜 준다"


_LOOK = _WAIT + """function K(what, o){ L(Object.assign({t: 'look', what: what, tone: 'drop', gone_ms: 0}, o)); } function S(s){ L({t: 'state', s: s}); } function look(){ return w.wdCall.state().look; }
"""


def test_a_look_line_is_held_until_it_is_over():
    got = _run(_LOOK + """var none = look(); S('think'); K('이슈 목록', {gone_ms: 4000}); await T.go(0); var a = look(); a.at -= T.now; K('머지 줄'); await T.go(0); var b = look().what; K(''); await T.go(0); var c = look();
        K('지난 기록'); await T.go(0); D().drop(); await T.go(0); var cut = look(); await T.go(400); var back = look(); w.wdCall.end(); out([none, a, b, c, cut, back && back.what, look()]);""")
    assert got == [None, {"what": "이슈 목록", "tone": "drop", "at": -4000}, "머지 줄", None, None, "지난 기록", None], "끊긴 동안은 모른다. 다시 이으면 놓친 줄만 오니 쥐고 있어야 한다"


def test_the_persons_turn_drops_a_look_whose_end_line_never_came():
    got = _run(_LOOK + """S('think'); K('이슈 목록'); await T.go(0); S('speak'); await T.go(0); var held = look().what; S('listen'); await T.go(0); S('think'); await T.go(0); var next = look();
        w.wdCall.end(); out([held, next]);""")
    assert got == ["이슈 목록", None]


def test_a_reload_finds_the_look_again():
    got = _run(_LOOK + """S('think'); K('이슈 목록'); await T.go(0); w.fire('pagehide'); w = load(Doc()); await T.go(0); L = function(x){ D().line(x); };
        L({n: 1, t: 'state', s: 'listen'}); L({n: 2, t: 'state', s: 'think'}); L({n: 3, t: 'look', what: '이슈 목록', tone: 'drop', gone_ms: 8000}); await T.go(0); var a = look(); a.at -= T.now;
        L({n: 4, t: 'look', what: ''}); await T.go(0); out([a, look()]);""")
    assert got == [{"what": "이슈 목록", "tone": "drop", "at": -8000}, None], "이미 받은 줄도 지금의 상태다"


def test_the_tone_starts_most_of_a_second_after_the_last_word_and_stops_for_the_answer():
    got = _run(_LOOK + """var r = []; S('speak'); L({t: 'say', line: 2, i: 0, text: '잠깐만요, 볼게요.', snd: snd('a', 1, 500), last: false}); K('이슈 목록'); await T.go(0); await T.go(900); r.push(on()); await T.go(620);
        S('think'); await T.go(0); var b = CTX.notes.length; await T.go(700); r.push(CTX.notes.length > b); await T.go(150); r.push(on()); K('머지 줄'); await T.go(0); r.push(on());
        L({t: 'say', line: 2, i: 1, text: '네 건 있어요.', snd: snd('b', 1, 500), last: true}); K(''); await T.go(0); r.push(on()); out(r);""")
    assert got == [False, False, True, True, False], "앞말을 트는 동안은 안 나고, 다 들리고 0.8초 뒤에 나고, 보는 것이 바뀌어도 이어지고, 답이 오면 바로 비킨다"


def test_a_short_gap_between_words_does_not_start_the_tone():
    got = _run(_WAIT + "W('work'); for(var i = 0; i < 6; i++){ L({t: 'voice', on: true}); await T.go(300); L({t: 'voice', on: false}); await T.go(700); } out(CTX.notes.length);")
    assert got == 0


def test_a_hidden_phone_goes_quiet_and_a_reload_finds_the_wait_again():
    got = _run("""NAV.userAgentData.mobile = true;""" + _WAIT + """W('work', {gone_ms: 5000}); await T.go(1200); var a = on(); w.show('hidden'); await T.go(350); var b = on(); w.show('visible'); await T.go(0); w.wdCall.start(20871, 'x'); await T.go(1100); var c = on();
        w.fire('pagehide'); var d = on(); w = load(Doc()); await T.go(0); L = function(x){ D().line(x); }; L({n: 1, t: 'state', s: 'listen'}); L({n: 2, t: 'wait', k: 'work', what: 'x', gone_ms: 8000, jobs: 1, still: false, tone: 'drop'}); await T.go(0);
        var s = w.wdCall.state().wait; await T.go(1100); out([a, b, c, d, s.k, s.at - T.now + 1100, on()]);""")
    assert got == [True, False, True, False, "work", -8000, True], "이미 받은 줄도 지금의 상태다"


def test_a_word_to_wait_is_heard_but_leaves_no_line():
    got = _run(_WAIT + """L({t: 'say', line: 9, i: 0, text: '아직 확인 중이에요.', snd: snd('a', 1), last: false, kind: 'wait'}); L({t: 'say', line: 9, i: 1, text: '둘', snd: snd('b', 2), last: true, kind: 'wait'}); await T.go(200); var s = w.wdCall.state();
        await T.go(1000); var heard = ACTS.filter(function(a){ return a.name === 'heard'; }); w.wdCall.act('stop'); await T.go(100); w.wdCall.end();
        out([s.s, s.lines, CTX.played.map(function(x){ return x[0]; }), heard, ACTS.some(function(a){ return a.name === 'stop'; }), w.wdCall.state().lines]);""")
    assert got == ["speak", [], ["a", "b", "stop b"], [{"name": "heard", "line": 9, "i": 0}], True, []]


def test_a_call_ended_by_voice_raises_no_trouble():
    got = _run(_WAIT + "L({t: 'end', why: 'bye', text: '말씀하신 대로 통화를 끝냈어요'}); await T.go(10); var s = w.wdCall.state(); out([s.on, s.err]);")
    assert got == [False, ""]


# ── 걸기와 끝내기 ─────────────────────────────────────────────────────────

def test_a_call_goes_from_dial_to_off_and_tells_every_change():
    got = _run("""var w = await up(), s0 = w.wdCall.state(); D().line({n: 1, t: 'state', s: 'listen'}); D().line({n: 2, t: 'state', s: 'think'}); await T.go(10);
        D().line({n: 3, t: 'say', line: 9, i: 0, text: '네', snd: snd('a', 1), last: true, kind: 'answer'}); await T.go(100); D().line({n: 4, t: 'state', s: 'listen'}); await T.go(100);
        var mid = w.wdCall.state().s; await T.go(2000); D().line({n: 5, t: 'count', n_hand: 2}); await T.go(1);
        var n = w.wdCall.state().n_hand; w.wdCall.end(); await T.go(10);
        out({s0: [s0.on, s0.s, s0.iid, s0.label], mid: mid, seen: w.seen, n: n, acts: ACTS, mic: MIC.open, end: w.wdCall.state()});""")
    assert got["s0"] == [True, "dial", 20871, "#20871"] and got["n"] == 2
    assert got["mid"] == "speak"                                        # 서버가 듣는 중이라 해도 소리가 나는 동안은 말하는 중이다
    assert got["seen"] == ["dial", "listen", "think", "speak", "listen", "off"]
    assert got["acts"] == [{"name": "heard", "line": 9, "i": 0}, {"name": "end"}] and got["mic"] == 0
    assert got["end"]["on"] is False and got["end"]["err"] == "" and got["end"]["lines"][0]["text"] == "네"


@pytest.mark.parametrize("reply, err", [({"error": "busy", "why": "w", "other": {"device": "폰", "iid": 3, "secs": 60}}, "busy"),
                                        ({"error": "off", "why": "w"}, "engine"), ({"error": "closed", "why": "w"}, "engine")])
def test_a_refused_call_says_why_and_closes_the_mic(reply, err):
    got = _run("NET.start = function(){ return %s; }; var w = await up(); var s = w.wdCall.state(); out([s.on, s.err, s.why, s.other, MIC.open]);" % json.dumps(reply))
    assert got == [False, err, "w", reply.get("other"), 0]


def test_taking_over_carries_the_clock_of_the_other_device():
    got = """var asked = []; NET.start = function(b){ asked.push(b); return b.take ? {call: 'c2'} : {error: 'busy', other: {device: '폰', iid: 3, secs: 60}}; };
        var w = await up(); w.wdCall.start(20871, 'x', true); await T.go(0); out([asked, T.now - w.wdCall.state().t0]);"""
    asked = [{"iid": 20871, "device": "데스크톱", "take": False}, {"iid": 20871, "device": "데스크톱", "take": True}]
    assert _run(got.replace("iid: 3", "iid: 20871")) == [asked, 60000]
    assert _run(got) == [asked, 0]                                      # 다른 이슈의 통화를 끝내고 새로 건 것이면 시계도 새것이다


def test_the_next_call_waits_until_the_old_one_has_ended():
    got = _run("""var w = await up(), log = [], f = fetch; await T.go(100);
        fetch = function(u, o){ var p = u.replace('/w/call/', '').split('/')[0]; log.push(p); if(p !== 'act') return f(u, o);
          return new Promise(function(ok){ setTimeout(function(){ log.push('답'); f(u, o).then(ok); }, 200); }); };
        w.wdCall.start(5, 'x'); await T.go(1000); out([log, w.wdCall.state().iid]);""")
    assert got == [["act", "답", "start", "down"], 5]


def test_dialling_again_after_a_lost_link_ends_the_old_call_first():
    """망이 끊겨 진 통화를 관제소는 더 오래 쥔다 — 「다시 걸기」가 제 옛 통화에 「통화 중」을 받았다(독립 확인이 찾음)."""
    got = _run("""var w = await up(); NET.dead = true; D().drop(); await T.go(40000); var err = w.wdCall.state().err;
        NET.dead = false; LOG = []; ACTS = []; w.wdCall.start(20871, '#20871'); await T.go(100);
        var first = LOG.filter(function(p){ return p.indexOf('act') === 0 || p === 'start'; }).slice(0, 2);
        w.wdCall.end(); await T.go(10); LOG = []; w.wdCall.start(20871, '#20871'); await T.go(100);
        out([err, first, ACTS[0], LOG.filter(function(p){ return p.indexOf('act') === 0; }).length]);""")
    assert got == ["lost", ["act/c1", "start"], {"name": "end"}, 0]


def test_a_mic_that_fails_on_going_on_ends_the_call_at_the_server():
    got = _run("""NAV.userAgentData.mobile = true; var w = await up(); w.show('hidden'); await T.go(100); w.show('visible'); MIC.fail = true; w.wdCall.start(20871); await T.go(500);
        out([w.wdCall.state().err, ACTS[ACTS.length - 1]]);""")
    assert got == ["mic", {"name": "end"}]


def test_a_blocked_mic_never_reaches_the_server():
    assert _run("MIC.fail = true; var w = await up(); out([w.wdCall.state().err, LOG]);") == ["mic", []]


def test_giving_up_while_dialling_ends_the_call_that_starts_late():
    got = _run("""var go; NET.start = function(){ return {call: 'c9'}; }; var f = fetch; fetch = function(u, o){ return u.indexOf('start') < 0 ? f(u, o) : new Promise(function(r){ go = r; }).then(function(){ return f(u, o); }); };
        var w = await up(); w.wdCall.end(); go(); await T.go(10); out([w.wdCall.state().on, LOG, ACTS, MIC.open]);""")
    assert got == [False, ["start", "act/c9"], [{"name": "end"}], 0]


@pytest.mark.parametrize("why, err", [("user", ""), ("idle", ""), ("closed", ""), ("moved", "other"), ("engine", "engine"), ("restart", "lost"), ("net", "lost")])
def test_the_end_line_becomes_the_reason(why, err):
    got = _run("var w = await up(); D().line({n: 1, t: 'end', why: '%s', text: '한 줄'}); await T.go(1000); var s = w.wdCall.state(); out([s.on, s.err, s.why, LOG]);" % why)
    assert got == [False, err, "한 줄", ["start", "down/c1?after=0"]]


# ── 올리기 ────────────────────────────────────────────────────────────────

def test_at_most_four_pieces_fly_and_numbers_run_from_one():
    got = _run("""NET.hang = []; await up(); for(var i = 0; i < 7; i++) MIC.on.piece(new Uint8Array(3)); await T.go(1); var a = UPS.length;
        NET.hang.shift()(); await T.go(1); out([a, UPS.map(function(x){ return x[0]; })]);""")
    assert got == [4, [1, 2, 3, 4, 5]]


def test_pieces_wait_out_a_dead_network_and_go_in_order():
    got = _run("""await up(); D().line({t: 'tick'}); await T.go(1); NET.dead = true; for(var i = 0; i < 6; i++){ MIC.on.piece(new Uint8Array(3)); await T.go(200); } await T.go(5000);
        NET.dead = false; await T.go(3000); out(UPS.map(function(x){ return x[0]; }));""")
    assert got == [1, 2, 3, 4, 5, 6]


def test_blocked_pieces_show_as_a_broken_link_even_while_lines_still_come():
    """올리기만 막히면 내려받기의 산 표시가 계속 와서 「듣는 중」에 머물렀다(독립 확인 2회차)."""
    got = _run("""var w = await up(), see = []; D().line({n: 1, t: 'state', s: 'listen'}); await T.go(1); NET.up = 502;
        async function run(ms){ for(var i = 0; i < ms; i += 1000){ MIC.on.piece(new Uint8Array(3)); if(w.wdCall.state().on) D().line({t: 'tick'}); await T.go(1000); } }
        await run(3000); see.push(w.wdCall.state().s); await run(5000); see.push(w.wdCall.state().s); NET.up = 200; await run(3000); see.push(w.wdCall.state().s);
        NET.up = 502; await run(36000); see.push(w.wdCall.state().s + ':' + w.wdCall.state().err); out(see);""")
    assert got == ["listen", "relink", "listen", "off:lost"]


def test_pieces_older_than_thirty_seconds_are_thrown_away():
    got = _run("""await up(); NET.up = 500; MIC.on.piece(new Uint8Array(3)); for(var i = 0; i < 8; i++){ await T.go(4000); D().line({t: 'tick'}); }
        NET.up = 200; UPS = []; MIC.on.piece(new Uint8Array(3)); await T.go(1000); out(UPS.map(function(x){ return x[0]; }));""")
    assert got == [2]


def test_mute_is_told_and_sends_nothing_itself():
    got = _run("""var w = await up(); w.wdCall.mute(true); w.wdCall.mute(true); await T.go(10); var m = w.wdCall.state().muted; w.wdCall.mute(false); await T.go(10);
        out([m, MIC.mutes, ACTS, UPS, w.wdCall.state().muted]);""")
    assert got == [True, [True, False], [{"name": "mute"}, {"name": "unmute"}], [], False]


# ── 다시 잇기 ─────────────────────────────────────────────────────────────

def test_relink_waits_grow_and_ask_after_the_last_line():
    got = _run("""var w = await up(); D().line({n: 7, t: 'state', s: 'listen'}); await T.go(1); NET.dead = true; LOG = []; var t0 = T.now, at = [], f = fetch;
        fetch = function(u, o){ if(u.indexOf('down') > 0) at.push([T.now - t0, u.split('after=')[1]]); return f(u, o); };
        D().drop(); await T.go(12000); var s = w.wdCall.state().s; NET.dead = false; await T.go(4000); D().line({t: 'tick'}); await T.go(1); out([at, s, w.wdCall.state().s, DOWN.length]);""")
    assert got == [[[300, "7"], [1300, "7"], [3300, "7"], [7300, "7"], [11300, "7"], [15300, "7"]], "relink", "listen", 2]


def test_a_healed_link_does_not_run_out_later():
    got = _run("""var w = await up(); D().drop(); await T.go(400); for(var i = 0; i < 4; i++){ D().line({t: 'tick'}); await T.go(15000); } out([w.wdCall.state().on, DOWN.length]);""")
    assert got == [True, 2]


def test_only_the_goodbye_outlives_the_page_and_pieces_do_not_use_that_room():
    """`keepalive` 는 브라우저가 한 페이지에 64KB 만 준다 — 소리 조각이 그것을 쓰면 HTTP/2(도메인 길)에서 110번째 조각부터 모두 거절됐다."""
    got = _run("""var keep = {}, f = fetch; fetch = function(u, o){ keep[u.split('/')[3]] = !!o.keepalive; return f(u, o); };
        var w = await up(); MIC.on.piece(new Uint8Array(3)); w.wdCall.end(); await T.go(10); out([keep.up, keep.act]);""")
    assert got == [False, True]


@pytest.mark.parametrize("code", [200, 502])
def test_the_answer_to_a_piece_is_read_out(code):
    """안 읽은 답은 연결과 스트림을 쥔 채 남는다 — 통화 하나가 조각을 수천 개 보낸다."""
    got = _run("""var read = 0, sent = 0, f = fetch; await up(); NET.up = %d;
        fetch = function(u, o){ return f(u, o).then(function(r){ if(u.indexOf('/up/') > 0){ sent++; r.text = function(){ read++; return Promise.resolve(''); }; } return r; }); };
        for(var i = 0; i < 3; i++) MIC.on.piece(new Uint8Array(3)); await T.go(50); out([sent, read]);""" % code)
    assert got[0] >= 3 and got[1] == got[0]


def test_thirty_seconds_without_a_link_is_lost():
    got = _run("""var w = await up(); D().line({n: 1, t: 'state', s: 'listen'}); await T.go(1); NET.dead = true; D().drop(); await T.go(29900); var a = w.wdCall.state().s;
        await T.go(200); var s = w.wdCall.state(); out([a, s.on, s.err, MIC.open]);""")
    assert got == ["relink", False, "lost", 0]


def test_a_link_that_only_gives_heads_still_runs_out():
    got = _run("""var w = await up(), f = fetch; D().line({n: 1, t: 'state', s: 'listen'}); await T.go(1);
        fetch = function(u, o){ var p = f(u, o); if(u.indexOf('down') > 0) setTimeout(function(){ D().drop(); }, 5); return p; };
        LOG = []; D().drop(); await T.go(31000); out([w.wdCall.state().err, LOG.length < 14]);""")
    assert got == ["lost", True]


def test_a_silent_link_is_cut_and_a_tick_keeps_it():
    got = _run("""var w = await up(); for(var i = 0; i < 4; i++){ await T.go(15000); D().line({t: 'tick'}); await T.go(1); } var a = DOWN.length; await T.go(22500); out([a, DOWN.length]);""")
    assert got == [1, 2]


def test_a_quiet_call_survives_a_25_second_outage():
    """서버는 붙자마자 `tick` 을 낸다(plugins/call 의 `down`). 그 한 줄로 끊김 시계가 멎는다."""
    got = _run("""var w = await up(); D().line({n: 1, t: 'state', s: 'listen'}); await T.go(1); NET.dead = true; D().drop(); await T.go(25000); NET.dead = false; var k = DOWN.length;
        for(var i = 0; i < 50 && DOWN.length === k; i++) await T.go(100); D().line({t: 'tick'}); for(i = 0; i < 4; i++){ await T.go(15000); D().line({t: 'tick'}); }
        var s = w.wdCall.state(); out([s.on, s.s]);""")
    assert got == [True, "listen"]


def test_a_link_cut_right_after_its_first_tick_is_not_hammered():
    got = _run("""var w = await up(), f = fetch; D().line({n: 1, t: 'state', s: 'listen'}); await T.go(5000);
        fetch = function(u, o){ var p = f(u, o); if(u.indexOf('down') > 0) setTimeout(function(){ D().line({t: 'tick'}); setTimeout(function(){ D().drop(); }, 5); }, 5); return p; };
        LOG = []; D().drop(); await T.go(60000); out(LOG.filter(function(x){ return x.indexOf('down') === 0; }).length);""")
    assert got < 20


def test_an_unknown_call_ends_at_once():
    got = _run("var w = await up(); NET.down = 410; D().drop(); await T.go(400); out([w.wdCall.state().on, w.wdCall.state().err, w.wdCall.state().why]);")
    # 관제소가 모르는 통화는 다시 켠 것이거나 이미 끝난 것이다 — 「30초 동안 다시 잇지 못했다」고 하면 2초 만에 뜨는 거짓말이 된다
    assert got == [False, "lost", "관제소가 다시 켜졌거나 통화가 이미 끝났다."]


def test_a_line_cut_in_half_is_read_when_whole_and_a_repeat_is_ignored():
    got = _run("""var w = await up(), t = JSON.stringify({n: 1, t: 'hear', line: 3, text: '어디까지', done: false}); D().raw(t.slice(0, 20)); await T.go(1); var a = w.wdCall.state().lines.length;
        D().raw(t.slice(20) + '\\n'); D().line({n: 1, t: 'hear', line: 3, text: '옛', done: true}); await T.go(1); out([a, w.wdCall.state().lines.map(function(l){ return [l.who, l.text, l.done]; })]);""")
    assert got == [0, [["me", "어디까지", False]]]


# ── 오간 말 ───────────────────────────────────────────────────────────────

def test_a_cut_answer_keeps_its_text_and_where_it_was_heard():
    got = _run("""var w = await up(); D().line({n: 1, t: 'say', line: 9, i: 0, text: '하나둘셋', snd: snd('a', 1), last: false}); D().line({n: 2, t: 'say', line: 9, i: 1, text: '넷다섯여섯', snd: snd('b', 2), last: true});
        await T.go(2020); D().line({n: 3, t: 'hush', line: 9}); D().line({n: 4, t: 'say', line: 9, i: 2, text: '늦은 말', snd: snd('c', 1), last: true}); await T.go(100);
        var l = w.wdCall.state().lines[0]; out([l.text, l.upto, l.done, CTX.played.length]);""")
    assert got == ["하나둘셋 넷다섯여섯", 8, True, 3]                       # 첫 문장 넷 + 띄어쓰기 + 둘째 문장 다섯의 절반(반올림 셋). 소리는 둘을 틀고 하나를 껐다


def test_stop_is_heard_at_once_and_told_to_the_server():
    got = _run("""var w = await up(); D().line({n: 1, t: 'say', line: 9, i: 0, text: '하나둘셋', snd: snd('a', 4), last: true}); await T.go(1000);
        var r = w.wdCall.act('stop'); var s = w.wdCall.state(); r = await r; out([s.s, s.lines[0].upto > 0, ACTS, r]);""")
    assert got == ["dial", True, [{"name": "stop"}], {"ok": True, "why": ""}]


def test_a_device_that_takes_over_tells_only_what_it_played():
    got = _run("""var w = await up({take: true}), n = 0; for(var k = 1; k <= 30; k++) for(var i = 0; i < 3; i++) D().line({n: ++n, t: 'say', line: k, i: i, text: '가', snd: '', last: i === 2});
        D().line({n: ++n, t: 'say', line: 31, i: 0, text: '가', snd: snd('a', 1), last: false}); D().line({n: ++n, t: 'say', line: 31, i: 1, text: '나', snd: snd('bad', 1), last: true});
        await T.go(3000); out([ACTS, w.wdCall.state().lines[0].said]);""")
    assert got == [[{"name": "heard", "line": 31, "i": 0}, {"name": "heard", "line": 31, "i": 1}], 5]


def test_a_stuck_heard_does_not_hold_back_a_cancel_or_a_stop():
    got = _run("""NET.stuck = 'heard'; var w = await up(); D().line({n: 1, t: 'say', line: 9, i: 0, text: '가', snd: snd('a', 1), last: false}); D().line({n: 2, t: 'say', line: 9, i: 1, text: '나', snd: snd('b', 5), last: true});
        await T.go(1500); w.wdCall.act('drop', {line: 3}); w.wdCall.act('stop'); await T.go(100); var a = ACTS.slice(); NET.stuck = ''; await T.go(9000); out([a, ACTS.slice(2)]);""")
    assert got == [[{"name": "drop", "line": 3}, {"name": "stop"}], [{"name": "heard", "line": 9, "i": 0}]]      # 멎었던 것도 한 번은 간다


def test_a_device_that_takes_over_shows_where_an_answer_was_cut():
    got = _run("""var w = await up({take: true}); D().line({n: 1, t: 'say', line: 9, i: 0, text: '하나둘셋넷', snd: '', last: true}); D().line({n: 2, t: 'hush', line: 9, heard: 2}); await T.go(10); out(w.wdCall.state().lines[0].upto);""")
    assert got == 2


def test_a_stop_that_could_not_go_out_does_not_cut_a_later_answer():
    got = _run("""var w = await up(); D().line({t: 'tick'}); await T.go(1); NET.act = 500; w.wdCall.act('stop'); w.wdCall.act('drop', {line: 4}); await T.go(4000); NET.act = 200; await T.go(1000); out(ACTS);""")
    assert got == [{"name": "drop", "line": 4}]


_TURN = """var w = await up(), N = 0; function line(o){ D().line(Object.assign({n: ++N}, o)); } function turn(o){ line(Object.assign({t: 'turn', line: 3, lines: [3], s: 'hold', mean: [{t: '고친다', k: ''}], heard: '고쳐 줘',
  exact: false, typed: false, due_ms: null, sub: '', why: '', mid: '', of: 0}, o)); } function T1(){ return w.wdCall.state().turns[0]; }
"""


def test_the_latest_snapshot_of_a_turn_covers_the_one_before():
    got = _run(_TURN + """line({t: 'hear', line: 3, text: '고쳐 줘', done: true}); turn({}); await T.go(1); var a = T1(); await T.go(1000); turn({due_ms: 5000}); await T.go(1); var b = T1(); turn({due_ms: -1, exact: true}); await T.go(1);
        var c = T1(); turn({s: 'sent', due_ms: null, mid: 'm7'}); await T.go(1); var d = T1(); out([a.due, b.due - T.now > 4900, b.when === a.when, c.due, c.exact, d.s, d.mid, d.due, d.when > b.when, w.wdCall.state().turns.length, BUZZ]);""")
    assert got == [None, True, True, -1, True, "sent", "m7", None, True, 1, [10]], "맡겨진 순간에만 떨린다"


def test_words_joined_into_one_turn_leave_no_second_bubble():
    got = _run(_TURN + """line({t: 'hear', line: 3, text: '이거', done: true}); turn({s: 'catch', mean: []}); line({t: 'hear', line: 4, text: '고쳐 줘', done: true}); turn({line: 4, lines: [3, 4]}); await T.go(1);
        out(w.wdCall.state().turns.map(function(t){ return [t.line, t.lines]; }));""")
    assert got == [[4, [3, 4]]]


def test_a_mended_meaning_shakes_once_and_a_replay_is_still():
    got = _run(_TURN + """var fix = {mean: [{t: '백업한다', was: '100%로 한다', k: ''}], sub: 'fixed'}; line({t: 'hear', line: 3, text: '고쳐 줘', done: true}); turn({}); turn(fix); turn(Object.assign({due_ms: 5000}, fix)); await T.go(1);
        var a = BUZZ.length, when = T1().when; await T.go(3000); w.fire('pagehide'); var v = load(Doc()), k = N; w = v; await T.go(0); N = 0; line({t: 'hear', line: 3, text: '고쳐 줘', done: true}); turn({}); turn(fix); turn(Object.assign({due_ms: 5000}, fix)); await T.go(1);
        out([a, BUZZ.length, T1().old, T1().when === when, k === N]);""")
    assert got == [1, 1, True, True, True]


@pytest.mark.parametrize("snap, want", [
    ({"due_ms": 3000}, ["hold", 3000]),                      # 세던 것은 남은 만큼
    ({"due_ms": None}, ["hold", 5000]),                      # 되짚는 중이었으면 끝낸 때부터
    ({"due_ms": -1}, ["hold", -1]),
    ({"s": "talkover"}, ["hold", 5000]),
    ({"s": "talkover", "of": 1}, ["redo", 5000]),
    ({"s": "fixing"}, ["fixing", None]),
    ({"s": "held"}, ["over", None]), ({"s": "catch"}, ["over", None]), ({"s": "answer"}, ["answer", None]),
])
def test_after_the_end_the_screen_goes_on_counting(snap, want):
    got = _run(_TURN + f"""line({{t: 'hear', line: 3, text: '고쳐 줘', done: true}}); turn({json.dumps(snap)}); await T.go(1); w.wdCall.end(); var s = w.wdCall.state(), t = s.turns[0];
        out([t.s, t.due > 0 ? Math.round((t.due - T.now) / 10) * 10 : t.due, s.on, s.ended === T.now]);""")
    assert got == [*want, False, True]


def test_an_ended_call_still_takes_a_cancel_and_a_correction():
    got = _run(_TURN + """line({t: 'hear', line: 3, text: '고쳐 줘', done: true}); turn({due_ms: 5000}); await T.go(1); w.wdCall.end(); await T.go(1); ACTS.length = 0;
        var log = [], r = await w.wdCall.act('edit', {line: 3}); log.push([r.ok, T1().s, T1().due]); r = await w.wdCall.act('shut', {line: 3}); log.push([T1().s, T1().due - T.now]);
        r = await w.wdCall.act('write', {line: 3, text: '이것만\\n저것만'}); log.push([T1().s, T1().typed, T1().mean.map(function(m){ return m.t; })]); r = await w.wdCall.act('drop', {line: 3}); log.push([r.ok, T1().s]);
        r = await w.wdCall.act('stop'); log.push(r.ok); NET.act = 410; turn = T1(); r = await w.wdCall.act('drop', {line: 3}); log.push([r.ok, r.gone]); out([log, ACTS.map(function(a){ return a.name; })]);""")
    assert got == [[[True, "fixing", None], ["hold", 5000], ["hold", True, ["이것만", "저것만"]], [True, "drop"], False, [False, True]], ["edit", "shut", "write", "drop"]]


def test_a_call_moved_to_another_device_leaves_the_waiting_words_there():
    got = _run(_TURN + """line({t: 'hear', line: 1, text: '어디까지 했어', done: true}); turn({line: 1, lines: [1], s: 'answer'}); line({t: 'hear', line: 3, text: '고쳐 줘', done: true}); turn({due_ms: 5000}); line({t: 'end', why: 'moved'}); await T.go(1);
        var s = w.wdCall.state(); out([s.err, s.turns.map(function(t){ return t.line; }), s.lines.map(function(l){ return l.line; })]);""")
    assert got == ["other", [1], [1]]


def test_a_noise_ducks_and_unduck_restores():
    got = _run("""var w = await up(); D().line({n: 1, t: 'say', line: 9, i: 0, text: '가', snd: snd('a', 9), last: true}); await T.go(100); for(var i = 0; i < 15; i++) MIC.on.level(-20, .02);
        var g = CTX.all[0].gains[0].gain, a = g.value; D().line({n: 2, t: 'unduck'}); await T.go(1); out([a, g.value]);""")
    assert got == [0.2, 1]


# ── 들었는지와 「지금 보내기」 ──────────────────────────────────────────────

_EAR = """var w = await up(), n = 0; function L(o){ o.n = ++n; D().line(o); } function E(){ var s = w.wdCall.state(); return [s.s, s.voice, s.words, s.miss, !!s.miss_at, !!s.nosay_at]; }
  L({t: 'state', s: 'listen'}); await T.go(1);
"""


def test_the_voice_and_the_text_of_one_utterance():
    got = _run(_EAR + """var see = [E()]; L({t: 'voice', on: true}); await T.go(1); see.push(E()); var at = w.wdCall.state().voice_at; await T.go(700); L({t: 'voice', on: true}); await T.go(1);
        var same = w.wdCall.state().voice_at === at; L({t: 'hear', line: 3, text: '반가', done: false}); await T.go(1); see.push(E()); L({t: 'voice', on: false}); await T.go(1); see.push(E());
        L({t: 'hear', line: 3, text: '반가워', done: true}); L({t: 'state', s: 'think'}); await T.go(1); see.push(E()); out([see, same]);""")
    assert got[0] == [["listen", False, False, 0, False, False], ["listen", True, False, 0, False, False], ["listen", True, True, 0, False, False],
                      ["listen", False, True, 0, False, False], ["think", False, False, 0, False, False]]      # 말이 멎어도 글이 안 끝났으면 받아쓰는 중이다
    assert got[1], "켜진 채 또 온 줄에 4초 시계가 되감긴다"


def test_send_puts_the_last_sound_out_first_and_shows_thinking_at_once():
    got = _run(_EAR + """L({t: 'voice', on: true}); await T.go(1); MIC.on.piece(new Uint8Array(3)); MIC.rest = new Uint8Array(2); LOG = []; var r = w.wdCall.act('send'), a = E(), again = await w.wdCall.act('send'); await T.go(10);
        var b = E(); L({t: 'state', s: 'think'}); await T.go(9000); out({a: a, again: again, log: LOG.filter(function(x){ return x.slice(0, 2) !== 'up' || x.slice(-1) === '2'; }), acts: ACTS, r: await r, b: b, c: E()});""")
    assert got["a"][:3] == ["think", False, False] and got["b"][0] == "think", "답을 기다리지 않고 바로 바뀐다"
    assert got["again"] == {"ok": False, "why": ""} and got["acts"] == [{"name": "send", "seq": 2}] and got["r"]["ok"] is True
    assert got["log"] == ["up/c1/2", "act/c1"], "싸던 소리가 먼저 나간다"
    assert got["c"][0] == "think"


@pytest.mark.parametrize("how, ms", [("var f = fetch; fetch = function(u, o){ return u.indexOf('/act/') > 0 ? Promise.resolve(reply(200, {ok: false, why: ''})) : f(u, o); };", 20),
                                     ("setTimeout(function(){ L({t: 'nosay'}); }, 5);", 20), ("", 6100)])
def test_a_send_that_came_to_nothing_goes_back_to_listening(how, ms):
    got = _run(_EAR + how + "w.wdCall.act('send'); var a = E()[0]; await T.go(%d); out([a, E()]);" % ms)
    assert got[0] == "think" and got[1][0] == "listen" and got[1][5] is ("nosay" in how)


def test_send_does_nothing_unless_it_is_listening():
    got = _run(_EAR + """w.wdCall.mute(true); var a = await w.wdCall.act('send'); w.wdCall.mute(false); L({t: 'state', s: 'think'}); await T.go(10); var b = await w.wdCall.act('send');
        out([a.ok, b.ok, ACTS.map(function(x){ return x.name; })]);""")
    assert got == [False, False, ["mute", "unmute"]]


def test_a_send_that_could_not_go_out_does_not_cut_a_later_word():
    got = _run(_EAR + "D().line({t: 'tick'}); NET.act = 500; w.wdCall.act('send'); w.wdCall.act('drop', {line: 4}); await T.go(7000); NET.act = 200; await T.go(1000); out(ACTS);")
    assert got == [{"name": "drop", "line": 4}]


def test_noise_after_send_does_not_duck_the_answer():
    got = _run(_EAR + """function loud(k){ for(var i = 0; i < k; i++) MIC.on.level(-20, .02); } loud(20); w.wdCall.act('send'); await T.go(1); L({t: 'say', line: 9, i: 0, text: '가', snd: snd('a', 9), last: true}); await T.go(100);
        loud(30); L({t: 'voice', on: true}); L({t: 'miss', secs: 3}); await T.go(1); out([CTX.all[0].gains[0].gain.value, E()[0], E()[4]]);""")
    assert got == [1, "speak", False]


_MISS = _EAR + "async function miss(){ L({t: 'miss', secs: 2}); await T.go(1); var s = w.wdCall.state(); return [s.miss, T.now - s.miss_at < 100, CTX.tones, BUZZ.length]; }"


def test_only_the_second_miss_in_a_row_sounds_and_then_it_rests_for_a_minute():
    got = _run(_MISS + """var see = [await miss()]; await T.go(9000); see.push(await miss()); await T.go(9000); D().line({t: 'tick'}); see.push(await miss());
        for(var i = 0; i < 6; i++){ await T.go(9000); D().line({t: 'tick'}); } see.push(await miss()); out([see, BUZZ]);""")
    assert got == [[[1, True, 0, 0], [2, True, 2, 1], [2, False, 2, 1], [1, True, 2, 1]], [[10, 60, 10]]]


def test_a_written_word_starts_the_count_again():
    got = _run(_MISS + "await miss(); L({t: 'hear', line: 3, text: '네', done: true}); await T.go(5000); out([w.wdCall.state().miss, await miss()]);")
    assert got == [0, [1, True, 0, 0]]


def test_the_second_miss_is_silent_when_the_setting_says_text_only():
    got = _run("NET.start = function(){ return {call: 'c1'}; }; var w = load(Doc()); w.wdCall.start(7, '#7', false, {miss: 'text'}); await T.go(0); D().line({n: 1, t: 'state', s: 'listen'});"
               "D().line({n: 2, t: 'miss', secs: 2}); D().line({n: 3, t: 'miss', secs: 2}); await T.go(1); out([w.wdCall.state().miss, CTX.tones, BUZZ.length]);")
    assert got == [2, 0, 0]


def test_old_lines_after_a_reload_or_a_take_over_say_nothing_again():
    old = "var OLD = [{t: 'voice', on: true}, {t: 'miss', secs: 2}, {t: 'miss', secs: 2}, {t: 'nosay'}, {t: 'voice', on: true}];"
    got = _run(_EAR + old + """OLD.forEach(L); await T.go(1); var was = CTX.tones; w.fire('pagehide'); var v = load(Doc()); await T.go(0); n = 1; OLD.forEach(L); await T.go(1); w = v;
        var a = E(), t = CTX.tones - was; L({t: 'voice', on: true}); await T.go(1); out([was, a, t, E()[1]]);""")
    assert got == [2, ["listen", False, False, 2, False, False], 0, True]
    got = _run("var w = await up({take: true}), n = 0; function L(o){ o.n = ++n; D().line(o); }" + old
               + "OLD.forEach(L); L({t: 'state', s: 'listen'}); await T.go(1); var s = w.wdCall.state(); out([s.voice, s.miss, s.miss_at, s.nosay_at, CTX.tones]);")
    assert got == [False, 0, 0, 0, 0]


def test_the_miss_tone_is_two_low_notes_unlike_the_others():
    t = _run("var T1 = load(Doc(), true).WDCallAudio.TONES; out(T1);")
    assert len(t["miss"]) == 2 and max(n[0] for n in t["miss"]) < 523 and t["miss"][0][0] > t["miss"][1][0]
    assert len(t["lost"]) == 3 and t["slow"][0][0] == t["slow"][1][0]


# ── 가려진 화면과 돌아오기 ─────────────────────────────────────────────────

def test_a_quiet_screen_tells_it_is_alive_every_ten_seconds():
    body = """var w = await up(); %s for(var i = 0; i < 6; i++){ D().line({t: 'tick'}); for(var j = 0; j < 50; j++){ %s await T.go(200); } } out(ACTS);"""
    assert _run(body % ("", "")) == [{"name": "unmute"}] * 6
    assert _run(body % ("w.wdCall.mute(true);", "")) == [{"name": "mute"}] * 7
    assert _run(body % ("", "MIC.on.piece(new Uint8Array(3));")) == []                          # 소리가 올라가면 그것이 산 표시다
    got = _run("NAV.userAgentData.mobile = true;" + body % ("w.show('hidden');", ""))
    assert got == [{"name": "mute", "paused": True}] * 7
    assert _run(body % ("NET.dead = true; await T.go(25000); ACTS = []; NET.dead = false; D().line({t: 'tick'});", ""))[:2] == [{"name": "unmute"}] * 2      # 끊긴 동안 쌓이지 않는다


def test_a_covered_phone_pauses_and_a_press_goes_on():
    got = _run("""NAV.userAgentData.mobile = true; var w = await up(); w.show('hidden'); await T.go(10); var a = [w.wdCall.state().s, MIC.open]; w.show('visible'); await T.go(10); var b = w.wdCall.state().s;
        w.wdCall.start(20871); await T.go(10); out([a, b, w.wdCall.state().s, MIC.open, ACTS, LOG.filter(function(x){ return x === 'start'; }).length]);""")
    assert got == [["paused", 0], "paused", "dial", 1, [{"name": "mute", "paused": True}, {"name": "unmute"}], 1]


def test_a_phone_covered_for_two_minutes_ends_and_a_desktop_does_not():
    body = """var w = await up(); w.show('hidden'); for(var i = 0; i < 13; i++){ await T.go(10000); if(!w.wdCall.state().on) break; D().line({t: 'tick'}); } out([w.wdCall.state().on, i, ACTS[ACTS.length - 1].name]);"""
    assert _run("NAV.userAgentData.mobile = true;" + body) == [False, 11, "end"]
    assert _run(body) == [True, 13, "unmute"]


def test_reload_goes_on_without_ending_and_does_not_replay_what_was_heard():
    got = _run("""var w = await up(); MIC.on.piece(new Uint8Array(2)); var say = function(n, i, name){ return {n: n, t: 'say', line: 9, i: i, text: name, snd: snd(name, 1), last: i === 1}; };
        D().line(say(1, 0, 'a')); D().line(say(2, 1, 'b')); await T.go(1500); w.fire('pagehide'); await T.go(10); var acts = ACTS.slice(), kept = JSON.stringify(STORE); CTX.played = [];
        await T.go(2000); var v = load(Doc()); await T.go(0); var s = v.wdCall.state().s; D().line(say(1, 0, 'a')); D().line(say(2, 1, 'b')); await T.go(100); MIC.on.piece(new Uint8Array(2)); await T.go(10);
        var st = v.wdCall.state(); out({acts: acts, text: kept.indexOf('하나') < 0 && kept.indexOf('"b"') < 0, old: w.wdCall.state().on, s: s, after: D().after, played: CTX.played.map(function(x){ return x[0]; }), line: st.lines[0].text, iid: st.iid,
          ups: UPS.map(function(x){ return x[0]; }), store: STORE});""")
    assert got == {"acts": [{"name": "heard", "line": 9, "i": 0}], "text": True, "old": False, "s": "listen", "after": 0, "played": ["b"], "line": "a b", "iid": 20871,
                   "ups": [1, 2], "store": {}}


def test_reload_keeps_where_an_answer_was_cut():
    got = _run("""var w = await up(), a = {n: 1, t: 'say', line: 9, i: 0, text: '하나둘셋넷다섯', snd: snd('a', 2), last: true}, b = {n: 2, t: 'hush', line: 9}; D().line(a); await T.go(1020); D().line(b); await T.go(10);
        var was = w.wdCall.state().lines[0].upto; w.fire('pagehide'); var v = load(Doc()); await T.go(0); D().line(a); D().line(b); await T.go(10); out([was, v.wdCall.state().lines[0].upto]);""")
    assert got == [4, 4]


def test_coming_back_after_thirty_seconds_or_in_a_copied_window_is_nothing():
    assert _run("var w = await up(); w.fire('pagehide'); await T.go(31000); var v = load(Doc()); await T.go(10); out([v.wdCall.state().on, DOWN.length]);") == [False, 1]
    assert _run("var w = await up(); var v = load(Doc()); await T.go(10); out([v.wdCall.state().on, w.wdCall.state().on, DOWN.length]);") == [False, True, 1]


def test_sound_blocked_after_a_reload_asks_for_a_press():
    got = _run("""var w = await up(); w.fire('pagehide'); Ctx.stuck = true; var v = load(Doc()); await T.go(1000); var a = v.wdCall.state().s; Ctx.stuck = false; v.wdCall.start(20871); await T.go(10); out([a, v.wdCall.state().s]);""")
    assert got[0] == "paused" and got[1] != "paused"


# ── 가장 바깥의 통화 ───────────────────────────────────────────────────────

def test_a_page_inside_a_frame_uses_the_outermost_call():
    got = _run("""var top = load(Doc()), mid = load(Doc(top)), low = load(Doc(mid)); out([!!top.wdCall, !!mid.wdCall, !!low.wdCall, low.WDCallTop() === top.wdCall, top.WDCallTop() === top.wdCall]);""")
    assert got == [True, False, False, True, True]


def test_a_foreign_outer_page_is_skipped_and_the_frame_has_its_own():
    got = _run("""var out0 = Doc(), alien = {parent: out0}; Object.defineProperty(alien, 'wdCall', {get: function(){ throw new Error('cross'); }});
        var w = load(Doc(alien)); var own = !!w.wdCall; out0.wdCall = {x: 1}; out([own, w.WDCallTop() === out0.wdCall, load(Doc(alien)).wdCall === undefined]);""")
    assert got == [True, True, True]


# ── 싣는 자리 ─────────────────────────────────────────────────────────────

class _Prov:
    def __init__(self, ok):
        self.ok = ok

    def available(self):
        if self.ok is None:
            raise RuntimeError("x")
        return self.ok


DOCS = {"page": lambda: ui.page("x", "본문", active="/issues"),
        "stage": lambda: stageshell.render_shell("/issues", stamp=("b", 1)),
        "desk": lambda: desk.render_shell("/issues", stamp=("b", 1), solo=False)}


@pytest.mark.parametrize("kind", sorted(DOCS))
def test_only_a_console_that_can_call_carries_the_script(kind, monkeypatch):
    tag = f'<script src="{ui.addr(ui.CALL_JS_URL)}"></script>'
    for prov in (None, _Prov(False), _Prov(None)):
        monkeypatch.setattr(plugin_registry, "PROVIDERS", {"call": prov} if prov else {})
        assert ui.call_on() is False and tag not in DOCS[kind]()
    monkeypatch.setattr(plugin_registry, "PROVIDERS", {"call": _Prov(True)})
    out = DOCS[kind]()
    assert ui.call_on() is True and out.count(tag) == 1
    first = {"page": ui.SHELL_JS_URL, "stage": ui.STAGE_JS_URL, "desk": ui.DESK_JS_URL}[kind]
    # 껍데기는 칸을 열기 앞에 — 칸 문서가 먼저 서면 제 통화를 만든다
    assert (out.index(tag) < out.index(ui.addr(first))) is (kind != "page")


# ── 글 쓰는 중 신호(이슈 #20877) ──────────────────────────────────────────

def test_a_standing_call_keeps_saying_someone_is_here_every_twenty_seconds():
    """저절로 깔기가 통화를 끊지 않게 — 통화가 서 있는 동안 `window.wdTyping` 을 부르고 끝나면 거둔다. 함수가 없는 문서에서도 통화는 선다."""
    got = _run("""var n = 0, w = load(Doc()); w.wdTyping = function(){ n++; }; w.wdCall.start(20871); await T.go(0); var a = n;
        await T.go(19000); var b = n; await T.go(1500); var c = n; await T.go(20000); var d = n, on = w.wdCall.state().on; w.wdCall.end(); await T.go(120000); out([a, b, c, d, on, n, w.wdCall.state().on]);""")
    assert got == [1, 1, 2, 3, True, 3, False]


def test_a_call_taken_over_after_a_reload_says_it_too():
    got = _run("""var w = await up(); w.fire('pagehide'); var n = 0, d = Doc(); d.wdTyping = function(){ n++; }; var v = load(d); await T.go(0); var a = n;
        await T.go(21000); out([v.wdCall.state().on, a, n]);""")
    assert got == [True, 1, 2]


def test_a_late_answer_starts_the_waiting_tone_at_once_and_the_answer_ends_it():
    """「음,」 대신이다. 찾는 소리와 같은 길로 나고 줄도 낱말도 안 세운다. 첫 문장이 나가면 그 대답에는 다시 안 난다."""
    got = _run(_WAIT + """var r = []; L({t: 'state', s: 'think'}); await T.go(2000); r.push(on()); L({t: 'late', tone: 'drop'}); await T.go(60); r.push(CTX.notes[0][0], on()); var s = w.wdCall.state(); r.push(s.s, s.look, s.lines.length); await T.go(8000); r.push(on());
        L({t: 'say', line: 9, i: 0, text: '가', snd: snd('a', 1), last: false}); await T.go(0); r.push(on()); await T.go(5000); r.push(on()); out(r);""")
    assert got == [False, 784, True, "think", None, 0, True, False, False]


def test_the_late_tone_goes_when_the_thinking_ends_and_not_for_old_or_stray_lines():
    got = _run(_WAIT + """var r = []; function S(s){ L({t: 'state', s: s}); } L({t: 'late', tone: 'drop'}); await T.go(3000); r.push(on()); S('think'); await T.go(3000); r.push(on()); L({t: 'late', tone: 'drop'}); await T.go(100); r.push(on());
        S('listen'); await T.go(0); r.push(on()); S('think'); await T.go(3000); r.push(on()); L({t: 'late', tone: 'drop'}); await T.go(100); L({t: 'voice', on: true}); await T.go(0); r.push(on()); L({t: 'voice', on: false}); await T.go(700); r.push(on()); await T.go(200); r.push(on());
        w.fire('pagehide'); w = load(Doc()); await T.go(0); L = function(x){ D().line(x); }; L({n: 1, t: 'state', s: 'listen'}); L({n: 2, t: 'state', s: 'think'}); L({n: 3, t: 'late', tone: 'drop'}); await T.go(5000); r.push(on()); out(r);""")
    assert got == [False, False, True, False, False, False, False, True, False], "말하다 멎은 틈은 찾을 때처럼 0.8초를 둔다"


# ── 아이디어 통화(이슈 #20896) ─────────────────────────────────────────────

_IDEA = """async function idea(o){ var w = load(Doc()); w.seen = []; w.wdCall.on(function(s){ if(w.seen[w.seen.length - 1] !== s.s) w.seen.push(s.s); });
  NET.start = function(b){ NET.body = b; return {call: 'c1', idea: true}; };
  w.wdCall.start(0, '아이디어 통화', false, {idea: true, cue: (o || {}).cue || 'every'}); await T.go(0); D().line({n: 1, t: 'state', s: 'listen'}); await T.go(0); return w; }
async function stay(ms){ for(; ms > 0; ms -= 4000){ await T.go(Math.min(ms, 4000)); D().line({t: 'tick'}); } await T.go(0); }      /* 방은 4초마다 산 줄을 보낸다 */
function names(){ return ACTS.map(function(a){ return a.why ? a.name + ':' + a.why : a.name; }).filter(function(n){ return n !== 'beat' && n !== 'heard'; }); }
function said(n, t){ D().line({n: n, t: 'hear', line: n, text: t, done: true}); }
function ticks(){ return CTX.notes.filter(function(n){ return n[0] === 1250; }).map(function(n){ return Math.round(n[1]); }); }
"""


def _idea(body):
    return _run(_IDEA + body)


def test_an_idea_call_starts_without_an_issue():
    got = _idea("var w = await idea(), s = w.wdCall.state(); out([NET.body.idea, 'iid' in NET.body, s.idea, s.iid, s.s, s.linked]);")
    assert got == [True, False, True, 0, "listen", True]


def test_ask_sends_what_was_said_and_waits_for_the_answer():
    got = _idea("""var w = await idea(), r = []; w.wdCall.mute(true); await T.go(0);
      var p = w.wdCall.act('ask'); r.push(w.wdCall.state().s); await T.go(0); r.push((await p).ok, 'seq' in ACTS[ACTS.length - 1]);
      D().line({n: 2, t: 'state', s: 'think'}); await T.go(0); r.push((await w.wdCall.act('ask')).ok, (await w.wdCall.act('send')).ok, (await w.wdCall.act('give', {line: 1})).ok); out([r, names()]);""")
    assert got == [["think", True, True, False, False, False], ["mute", "ask"]]


def test_ending_waits_ten_seconds_and_can_go_on():
    got = _idea("""var w = await idea(), r = []; said(2, '배포가 잦다'); await stay(60000);
      w.wdCall.end(); r.push(w.wdCall.state().s); await T.go(0); r.push(MIC.open); D().line({n: 3, t: 'park', left_ms: 10000, how: 'tidy'}); await T.go(4000);
      var s = w.wdCall.state(); r.push(s.s, s.park.how, Math.round((s.park.until - T.now) / 1000));
      w.wdCall.act('back'); await T.go(0); D().line({n: 4, t: 'unpark'}); D().line({n: 5, t: 'state', s: 'listen'}); await T.go(0);
      s = w.wdCall.state(); r.push(s.s, MIC.open, Math.round((T.now - s.t0) / 1000), s.lines.length); out([r, names().slice(names().indexOf('end'))]);""")
    assert got == [["ending", 0, "park", "tidy", 6, "listen", 1, 60, 1], ["end", "back", "unmute"]]      # 쉰 4초는 통화 시간이 아니다


def test_the_end_line_says_where_it_was_kept():
    got = _idea("""var w = await idea(); said(2, '배포가 잦다'); await T.go(5000); w.wdCall.end(); await T.go(0); D().line({n: 3, t: 'park', left_ms: 10000, how: 'short'}); await T.go(10000);
      D().line({n: 4, t: 'end', why: 'user', text: '', idea: 'r1'}); await T.go(0); var s = w.wdCall.state(); out([s.on, s.err, s.rid, s.fin.why, s.fin.how, s.fin.secs, s.lines.length]);""")
    assert got == [False, "", "r1", "user", "short", 5, 1]


def test_the_end_line_says_what_became_of_the_words():
    """회의록 플러그인이 꺼진 통화는 끊긴 소리도 낸다(시안 4.3절)."""
    got = _idea("""var w = await idea(), n, r = []; said(2, '말'); await T.go(0); n = CTX.notes.length; D().line({n: 3, t: 'end', why: 'user', text: '통화를 끝냈어요', idea: '', kept: 'off'}); await T.go(0);
      var s = w.wdCall.state(); out([s.err, s.rid, s.fin.kept, s.why, CTX.notes.length > n]);""")
    assert got == ["", "", "off", "통화를 끝냈어요", True]


def test_calling_someone_else_sends_the_last_sound_before_the_end():
    got = _idea("""var w = await idea(), ord = []; said(2, '말'); await T.go(0); NET.up = 200; NET.hang = []; for(var i = 0; i < 6; i++) MIC.on.piece(new Uint8Array(3)); await T.go(0); MIC.rest = new Uint8Array(4); var a = UPS.length;
      NET.start = function(b){ ord.push('start'); return {call: 'c2'}; }; w.wdCall.start(20871, '#20871'); await T.go(0); ord.push(names().indexOf('end') < 0 ? 'wait' : 'end');
      NET.hang.splice(0).forEach(function(f){ f(); }); NET.hang = null; await T.go(0); await T.go(0); ord.push(names().indexOf('end')); out([a, UPS.map(function(u){ return u[0]; }), ord, MIC.open]);""")
    assert got == [4, [1, 2, 3, 4, 5, 6, 7], ["wait", "start", 0], 1]


def test_a_microphone_whose_last_sound_never_comes_is_closed_in_a_second():
    for end in ("w.wdCall.end()", "w.wdCall.start(20871, '#20871')"):
        got = _idea("""var w = await idea(), r = [], open = MIC.open; said(2, '말'); await T.go(0); STUCK = true; %s; STUCK = false; await T.go(900); r.push(MIC.open); await T.go(200); r.push(MIC.open); out([open, r, names()]);""" % end)
        assert got[0] == 1 and got[2] == ["end"] and got[1][1] == got[1][0] - 1


def test_a_hidden_phone_ends_by_itself_after_two_minutes():
    got = _idea("""NAV.userAgentData.mobile = true; var w = await idea(), r = []; said(2, '말'); await T.go(0); w.show('hidden'); await T.go(1000); r.push(w.wdCall.state().s, MIC.open);
      await stay(119500); r.push(w.wdCall.state().s); out([r, names().filter(function(n, i, a){ return n !== a[i - 1]; })]);""")
    assert got == [["paused", 0, "ending"], ["mute", "end:hidden"]]


def test_a_call_lost_to_the_net_finds_its_place_later():
    got = _idea("""var w = await idea(), r = []; said(2, '말'); await T.go(0); NET.dead = true; D().drop(); await T.go(31000); var s = w.wdCall.state(); r.push(s.on, s.err, s.rid);
      NET.dead = false; await T.go(6000); D().line({n: 3, t: 'end', why: 'net', text: '', idea: 'r9'}); await T.go(0); s = w.wdCall.state(); r.push(s.rid, s.err); out([r, names().slice(-1)]);""")
    assert got == [[False, "lost", "", "r9", "lost"], ["end:net"]]


def test_reloading_says_so_and_keeps_the_ten_seconds():
    got = _idea("""var w = await idea(); said(2, '말'); await T.go(0); w.wdCall.end(); await T.go(0); D().line({n: 3, t: 'park', left_ms: 10000, how: 'tidy'}); await T.go(2000); w.fire('pagehide'); await T.go(0);
      var v = load(Doc()); await T.go(1000); var s = v.wdCall.state(); out([names(), s.idea, s.s, MIC.open, LOG.filter(function(u){ return u === 'start'; }).length]);""")
    assert got == [["end", "leaving"], True, "park", 0, 1]


def test_tick_sounds_while_waiting_and_not_when_muted():
    wait = "D().line({n: 2, t: 'state', s: 'quiet'}); await stay(41000); out(ticks().map(function(t, i, a){ return t - a[0]; }));"
    assert _idea("var w = await idea(); " + wait) == [0, 20, 40]
    assert _idea("var w = await idea({cue: 'once'}); " + wait) == [0]
    assert _idea("var w = await idea({cue: 'off'}); " + wait) == []
    assert _idea("var w = await idea(); w.wdCall.mute(true); " + wait) == []


def test_sounds_asks_the_browser_and_does_not_hang():
    assert _run("var w = load(Doc()), a = w.wdCall.sounds(); await T.go(600); Ctx.stuck = true; var b = w.wdCall.sounds(); Ctx.prototype.resume = function(){ this.state = 'suspended'; return new Promise(function(){}); }; "
                "var c = w.wdCall.sounds(); await T.go(600); out([await a, await c, CTX.all.every(function(x){ return x.state === 'closed'; })]);") == [True, False, True]


def test_calling_from_a_page_leaves_a_mark_and_never_cuts_an_issue_call():
    got = _run("""var w = await up(), r = [], box = {}; globalThis.localStorage = {getItem: function(k){ return box[k] || null; }}; w.document.body = {appendChild: function(a){ a.remove = function(){}; }};
      w.document.createElement = function(){ return {click: function(){ r.push(this.href); }}; };
      globalThis.document = w.document; r.push(w.WDCallIdea(), w.wdCall.state().iid); r.push(w.WDCallIdea(true), w.wdCall.state().on); box['idea:crule'] = '1'; w.WDCallIdea(); out([r, 'idea:from' in STORE]);""")
    assert got == [["busy", 20871, "/w/thoughts/call", "open", False, "/w/thoughts/call?go=1"], True]


# ── 판 2 — 찾은 것과 남긴 글로 거는 통화 ──

_FIND = """function find(n, id, s, o){ D().line(Object.assign({n: n, t: 'find', id: id, s: s, q: 'q' + id}, o || {})); }
var ROW = [{kind: '이슈', title: '#12 제목', href: '/issues/12'}];
function fs(w){ return w.wdCall.state().finds.map(function(f){ return [f.id, f.s, f.rows.length, f.text, f.miss, f.at ? 1 : 0]; }); }
"""


def test_finds_are_kept_by_number_and_never_go_back():
    got = _idea(_FIND + """var w = await idea(), r = []; find(2, 1, 'look'); await T.go(0); r.push(fs(w)); find(3, 1, 'titles', {rows: ROW}); find(4, 2, 'look'); await T.go(0); r.push(fs(w));
      find(5, 1, 'done', {rows: ROW, text: '두 문장'}); find(6, 1, 'look'); find(7, 1, 'titles', {rows: []}); find(8, 2, 'done', {rows: [], miss: '색인'}); find(9, 1, 'done', {rows: [], text: ''}); find(10, 3, '모르는 것'); await T.go(0); r.push(fs(w)); out(r);""")
    assert got == [[[1, "look", 0, "", "", 1]], [[1, "titles", 1, "", "", 1], [2, "look", 0, "", "", 1]], [[1, "done", 1, "두 문장", "", 1], [2, "done", 0, "", "색인", 1]]]


def test_a_reloaded_page_gets_the_finds_again_as_old_news():
    """이미 본 「비슷한 것이 없다」를 새로 고칠 때마다 또 보이지 않는다 — 다시 받은 것의 `at` 은 0 이다."""
    got = _idea(_FIND + """var w = await idea(); find(2, 1, 'done', {rows: ROW}); find(3, 2, 'done', {rows: []}); await T.go(0); w.fire('pagehide'); await T.go(0);
      var v = load(Doc()); await T.go(0); D().line({n: 1, t: 'state', s: 'listen'}); find(2, 1, 'done', {rows: ROW}); find(3, 2, 'done', {rows: []}); find(4, 3, 'done', {rows: []}); await T.go(0); out([fs(v), JSON.stringify(STORE).indexOf('제목')]);""")
    assert got == [[[1, "done", 1, "", "", 0], [2, "done", 0, "", "", 0], [3, "done", 0, "", "", 1]], -1]


def test_what_was_being_looked_for_stops_with_the_call():
    got = _idea(_FIND + """var w = await idea(); find(2, 1, 'titles', {rows: ROW}); find(3, 2, 'look'); await T.go(0); D().line({n: 4, t: 'end', why: 'user', text: '', idea: 'r1', kept: 'item'}); await T.go(0); out(fs(w));""")
    assert got == [[1, "done", 1, "", "", 0]]


_SEED = """var S = {ref: 'r7', kind: 'rec', line: '오늘 13:10 녹음', head: '어 그러니까'}; function seeds(w){ var s = w.wdCall.state(); return [s.from, s.seed && s.seed.line]; }
async function from(o){ var w = load(Doc()); w.wdCall.start(0, '아이디어 통화', false, Object.assign({idea: true, from: 'r7'}, o || {})); await T.go(0); return w; }
"""


def test_a_call_from_a_left_idea_carries_its_number_and_gets_the_words_back():
    got = _idea(_SEED + """var r = [], bodies = []; NET.start = function(b){ bodies.push(b.from || ''); return {call: 'c1', idea: true, seed: S}; }; var w = await from(); D().line({n: 1, t: 'state', s: 'listen'}); await T.go(0); r.push(seeds(w));
      NET.now = {idea: true, iid: 0, seed: S}; w.fire('pagehide'); await T.go(0); r.push(JSON.stringify(STORE).indexOf('그러니까')); var v = load(Doc()); await T.go(0); r.push(seeds(v));
      D().line({n: 2, t: 'end', why: 'user', text: '', idea: '', kept: 'none'}); await T.go(0); r.push(v.wdCall.state().on, seeds(v)); v.wdCall.start(0, 'x', false, {idea: true}); await T.go(0); r.push(seeds(v)[0]); out([r, bodies]);""")
    assert got == [[["r7", "오늘 13:10 녹음"], -1, ["r7", "오늘 13:10 녹음"], False, ["r7", "오늘 13:10 녹음"], "r7"], ["r7", ""]]


def test_the_console_says_why_it_cannot_call_from_there():
    got = _idea(_SEED + "NET.start = function(){ return {error: 'seed', why: '정리하는 중이다'}; }; var w = await from(), s = w.wdCall.state(); out([s.on, s.err, s.why, s.from]);")
    assert got == [False, "seed", "정리하는 중이다", "r7"]
    assert _run("NET.start = function(){ return {error: 'seed', why: 'x'}; }; var w = await up(); out(w.wdCall.state().err);") == "engine"       # 이슈 통화에는 없는 답이다


_ENTRY = """var r = [], box = {'idea:crule': '1'}, asked = []; globalThis.localStorage = {getItem: function(k){ return box[k] || null; }};
function seat(w){ w.document.body = {appendChild: function(a){ a.remove = function(){}; }}; w.document.createElement = function(){ return {click: function(){ r.push(this.href); }}; }; globalThis.document = w.document; w.wdCallDial = {ask: function(k, e, f){ asked.push([k, f]); return !w.parked; }}; return w; }
"""


def test_calling_from_a_left_idea_goes_to_the_page_with_its_number():
    got = _run(_ENTRY + """var w = seat(load(Doc())); r.push(w.WDCallIdea({from: 'u-2027 a', line: 'x'})); box = {}; w.WDCallIdea({from: 'r7'}); w.wdIdeaPage = {go: function(g){ r.push(g && g.from); }}; w.WDCallIdea({from: 'r7', line: 'x'}); w.WDCallIdea(); out([r, asked.length]);""")
    assert got == [["/w/thoughts/call?from=u-2027%20a&go=1", "open", "/w/thoughts/call?from=r7", "r7", None], 0]


def test_it_asks_before_cutting_even_an_idea_call_and_waits_for_the_end_to_go_out():
    got = _idea(_ENTRY + """var w = seat(await idea()); said(2, '말'); await T.go(0); r.push(w.WDCallIdea({from: 'r7'}), w.wdCall.state().on, asked[0][0]); await T.go(0); asked[0][1](); r.push(w.wdCall.state().on, r.length); await T.go(0); r.push(names().indexOf('end') >= 0);
      r.push(w.WDCallIdea()); out(r);""")
    assert got == ["busy", True, "from", False, 3, "/w/thoughts/call?from=r7&go=1", True, "/w/thoughts/call?go=1", "open"]


def test_it_asks_before_cutting_an_issue_call_too():
    got = _run(_ENTRY + "var w = seat(await up()); r.push(w.WDCallIdea({from: 'r7'}), w.wdCall.state().iid, asked[0][0]); asked[0][1](); r.push(w.wdCall.state().on); out(r);")
    assert got == ["busy", 20871, "from", "/w/thoughts/call?from=r7&go=1", False]


# ── 앱과 말하는 다리(판 2) — 약속은 plans/2027-01-02-bg-call-20871-pan2-plan.md 의 「앱과 쪽의 약속」이다 ──

_SET = """var SET = {mic: 'phone', touch: 'send', alive: false, ear: 'Buds'};
"""


def test_without_the_bridge_nothing_happens_and_nothing_throws():
    got = _run("""var w = load(Doc()), A = w.WDCallApp; A.say('beat'); A.on(function(){ throw new Error('x'); }); var r = await A.ask({kind: 'issue'});
      out([A.has(), A.now(), r, 'wdCallApp' in w]);""")
    assert got == [False, None, {"ok": False, "why": "old"}, False]


def test_a_pane_document_leaves_the_bridge_alone():
    got = _run("""var w = Doc(Doc()), b = Bridge(w); load(w); w.WDCallApp.say('beat'); var r = await w.WDCallApp.ask({}); out([w.WDCallApp.has(), b.sent, 'onmessage' in b, r.ok]);""")
    assert got == [False, [], False, False]


def test_the_top_document_says_hi_once():
    got = _run("""var w = Doc(), b = Bridge(w); load(w); var first = w.WDCallApp; new Function('window', APP)(w); await T.go(60000); out([w.WDCallApp === first, first.has(), b.sent]);""")
    assert got == [True, True, [{"t": "hi", "v": 1}]]


def test_say_sends_one_object_and_the_kind_cannot_be_overwritten():
    got = _run("""var w = Doc(), b = Bridge(w); load(w); w.WDCallApp.say('face', {s: 'on', muted: true, hand: 2, t: 'x'}); w.WDCallApp.say('beat'); b.postMessage = function(){ throw new Error('gone'); };
      w.WDCallApp.say('beat'); out(b.sent.slice(1));""")
    assert got == [{"t": "face", "s": "on", "muted": True, "hand": 2}, {"t": "beat"}]


def test_ask_is_answered_by_up_and_by_no():
    got = _run(_SET + """var w = Doc(), b = Bridge(w); load(w); var A = w.WDCallApp, heard = []; A.on(function(m){ heard.push(m.t); });
      var p = A.ask({kind: 'issue', iid: 20871, again: false}); b.tell(Object.assign({t: 'up', extra: 1}, SET)); var a = await p, n = A.now();
      var q = A.ask({kind: 'idea'}); b.tell({t: 'no', why: 'rec'}); var c = await q; await T.go(60000); out([b.sent.slice(1), a, n, c, A.now() && A.now().ear, heard]);""")
    assert got[0] == [{"t": "ask", "kind": "issue", "iid": 20871, "again": False}, {"t": "ask", "kind": "idea"}]
    assert got[1] == {"ok": True, "mic": "phone", "touch": "send", "alive": False, "ear": "Buds"}
    assert got[2] == {"mic": "phone", "touch": "send", "alive": False, "ear": "Buds"}
    assert got[3:] == [{"ok": False, "why": "rec"}, "Buds", []], "up·no 는 ask 가 먹는다"


def test_ask_gives_up_after_thirty_seconds():
    got = _run(_SET + """var w = Doc(), b = Bridge(w); load(w); var A = w.WDCallApp, r = null; A.ask({}).then(function(v){ r = v; }); await T.go(29999); var early = r; await T.go(1); var late = r;
      b.tell({t: 'no', why: 'busy'}); var q = A.ask({}); await T.go(1000); b.tell(Object.assign({t: 'up'}, SET)); out([early, late, (await q).ok]);""")
    assert got == [None, {"ok": False, "why": "late"}, True]


def test_a_late_ask_takes_the_call_back_once():
    """앱이 늦게 서면 산 표시가 없어 거짓 「끊김」이 난다 — 늦었다고 정하는 그 자리에서 걸다 만 것이라고 알린다. 늦은 답은 먹는다."""
    got = _run(_SET + """var w = Doc(), b = Bridge(w); load(w); var A = w.WDCallApp, r = null, heard = []; A.on(function(m){ heard.push(m.t); }); A.ask({}).then(function(v){ r = v; });
      await T.go(29999); var before = b.sent.length; await T.go(1); await T.go(60000); b.tell(Object.assign({t: 'up'}, SET)); b.tell({t: 'no', why: 'busy'}); await T.go(0); out([before, r, b.sent.slice(1), heard]);""")
    assert got == [2, {"ok": False, "why": "late"}, [{"t": "ask"}, {"t": "end", "how": "none"}], []]


@pytest.mark.parametrize("reply", ["Object.assign({t: 'up'}, SET)", "{t: 'no', why: 'busy'}"])
def test_an_answer_in_time_sends_no_end(reply):
    got = _run(_SET + """var w = Doc(), b = Bridge(w); load(w); w.WDCallApp.ask({}); await T.go(29999); b.tell(%s); await T.go(60000); out(b.sent.slice(1));""" % reply)
    assert got == [{"t": "ask"}]


def test_an_ask_after_a_late_one_still_stands():
    got = _run(_SET + """var w = Doc(), b = Bridge(w); load(w); var A = w.WDCallApp; var p = A.ask({}); await T.go(30000); var q = A.ask({again: true}); b.tell(Object.assign({t: 'up'}, SET)); await T.go(60000);
      out([(await p).why, (await q).ok, b.sent.slice(1)]);""")
    assert got == ["late", True, [{"t": "ask"}, {"t": "end", "how": "none"}, {"t": "ask", "again": True}]]


def test_two_asks_are_answered_in_order():
    got = _run("""var w = Doc(), b = Bridge(w); load(w); var p = w.WDCallApp.ask({}), q = w.WDCallApp.ask({}); b.tell({t: 'no', why: 'mic'}); b.tell({t: 'no', why: 'phone'}); out([(await p).why, (await q).why]);""")
    assert got == ["mic", "phone"]


def test_what_the_app_says_reaches_every_listener_and_set_changes_now():
    got = _run(_SET + """var w = Doc(), b = Bridge(w); load(w); var A = w.WDCallApp, got = [], two = 0; A.on(function(){ throw new Error('x'); }); A.on(function(m){ got.push(m); }); A.on(function(){ two++; });
      var was = A.now(); b.tell(Object.assign({t: 'set'}, SET)); var one = A.now(); b.tell({t: 'set', mic: 'ear', touch: 'mute', alive: true, ear: '', extra: 1});
      b.tell({t: 'hold', by: 'phone'}); b.tell({t: 'free', by: 'phone'}); b.tell({t: 'tap', open: true}); b.tell({t: 'do', what: 'drop', text: '끊었다'}); b.tell({t: 'dial'});
      out([was, one, A.now(), got.map(function(m){ return m.t; }), got[5], two]);""")
    assert got[0] is None and got[1] == {"mic": "phone", "touch": "send", "alive": False, "ear": "Buds"}
    assert got[2] == {"mic": "ear", "touch": "mute", "alive": True, "ear": ""}
    assert got[3] == ["set", "set", "hold", "free", "tap", "do", "dial"]
    assert got[4] == {"t": "do", "what": "drop", "text": "끊었다"} and got[5] == 7


def test_the_way_of_the_sound_is_kept_and_an_old_app_says_none():
    got = _run(_SET + """var w = Doc(), b = Bridge(w); load(w); var A = w.WDCallApp, got = [], r = []; A.on(function(m){ got.push(m.t); }); function see(){ var n = A.now(); r.push(n && ('way' in n && n.way !== undefined ? n.way : 'x')); }
      b.tell({t: 'way', ear: true}); see(); b.tell(Object.assign({t: 'set'}, SET)); see(); b.tell(Object.assign({t: 'set', way: false}, SET)); see(); b.tell({t: 'way', ear: true}); see(); b.tell(Object.assign({t: 'up', way: false}, SET)); see(); out([r, got]);""")
    assert got == [[None, "x", False, True, False], ["way", "set", "set", "way"]]


def test_broken_words_and_unknown_kinds_are_dropped():
    got = _run("""var w = Doc(), b = Bridge(w); load(w); var got = []; w.WDCallApp.on(function(m){ got.push(m.t); }); var r = null; w.WDCallApp.ask({}).then(function(v){ r = v; });
      ['{', '', 'null', '7', '"set"', '[]', '{}', '{"t":"nope"}', '{"t":"constructor"}', '{"t":"toString"}'].forEach(b.tell); b.onmessage({}); await T.go(0); out([got, r, w.WDCallApp.now()]);""")
    assert got == [[], None, None]


def test_the_bridge_stands_before_the_audio_and_the_call():
    a = ui.CALL_ASSET_JS
    assert a.index("window.WDCallApp=") < a.index("window.WDCallAudio=") < a.index("window.wdCall=")


# ── 마이크 고르기(판 2) ─────────────────────────────────────────────────────

# 장치 대역 — `ASKED` 는 청한 것, `OPEN` 은 연 길, `NAMES` 는 입력 장치의 이름. 이름은 한 번 연 뒤에야 보인다(`SEEN`)
_MICS = """var ASKED = [], OPEN = [], NAMES = ['Default', 'Headset earpiece', 'Speakerphone'], SEEN = false, FAIL = function(){ return ''; };      /* `FAIL(청)` 이 오류 이름을 주면 그 열기는 거절이다 */
NAV.mediaDevices = {
  getUserMedia: function(o){ ASKED.push(o.audio); var why = FAIL(o.audio); if(why) return Promise.reject(Object.assign(new Error('x'), {name: why})); var id = o.audio.deviceId && o.audio.deviceId.exact;
    var t = {label: NAMES[id ? +id.slice(1) : 0], readyState: 'live', enabled: true, getSettings: function(){ return {echoCancellation: o.audio.echoCancellation}; }, stop: function(){ t.readyState = 'ended'; }};
    OPEN.push(t); SEEN = true; return Promise.resolve({getTracks: function(){ return [t]; }, getAudioTracks: function(){ return [t]; }}); },
  enumerateDevices: function(){ return Promise.resolve([{kind: 'audiooutput', label: 'Loud speaker', deviceId: 'o0'}].concat(NAMES.map(function(n, i){ return {kind: 'audioinput', label: SEEN ? n : '', deviceId: 'd' + i}; }))); }
};
var w = load(Doc(), true), A = w.WDCallAudio, c = new Ctx(), ON = {piece: function(){}, level: function(){}, lost: function(){}};
w.AudioWorkletNode = function(){ this.port = {}; this.disconnect = function(){}; };
w.AudioEncoder = function(){ var e = this; e.state = 'unconfigured'; e.configure = function(){ e.state = 'configured'; }; e.close = function(){ e.state = 'closed'; }; e.flush = function(){ return Promise.resolve(); }; };
c.sampleRate = 48000; c.audioWorklet = {addModule: function(){ return Promise.resolve(); }}; c.createMediaStreamSource = function(){ return {connect: function(){}, disconnect: function(){}}; };
async function open(at){ var m = await A.mic(c, ON, at); return {m: m, at: m.info().at, has: 'at' in m.info()}; }
function live(){ return OPEN.filter(function(t){ return t.readyState === 'live'; }).map(function(t){ return t.label; }); }
"""
_PLAIN = {"noiseSuppression": True, "autoGainControl": True, "channelCount": 1}


def _mics(body):
    return _run(_MICS + body)


def test_a_mic_opened_without_a_place_asks_for_what_it_always_did():
    got = _mics("var r = await open(); var s = ASKED.length; r.m.close(); out([ASKED, s, r.has, live()]);")
    assert got == [[{"echoCancellation": True, **_PLAIN}], 1, False, []]


def test_a_mic_opened_without_a_place_carries_no_place():
    assert _mics("var r = await open(), e = await open('ear'); out(['at' in r.m, 'at' in e.m]);") == [False, True]


def test_the_earphone_mic_keeps_echo_cancelling_and_picks_nothing():
    got = _mics("var r = await open('ear'); out([ASKED, r.at, r.m.at]);")
    assert got == [[{"echoCancellation": True, **_PLAIN}], "ear", "ear"]


@pytest.mark.parametrize("at,echo", [("phone", False), ("speaker", True)])
def test_the_phone_mic_is_picked_by_its_name(at, echo):
    got = _mics("SEEN = true; var r = await open('%s'); out([ASKED, r.at, r.m.at, live()]);" % at)
    assert got == [[{"echoCancellation": echo, "deviceId": {"exact": "d2"}, **_PLAIN}], at, at, ["Speakerphone"]]


@pytest.mark.parametrize("at,echo", [("phone", False), ("speaker", True)])
def test_names_not_yet_seen_are_read_by_opening_once_without_echo_cancelling(at, echo):
    got = _mics("var r = await open('%s'); out([ASKED, r.at, OPEN.length, live()]);" % at)
    assert got == [[{"echoCancellation": False, **_PLAIN}, {"echoCancellation": echo, "deviceId": {"exact": "d2"}, **_PLAIN}], at, 2, ["Speakerphone"]]


@pytest.mark.parametrize("how", ["NAMES = ['Default', 'Wired headset']", "SEEN = true; NAMES = []",
                                 "NAV.mediaDevices.enumerateDevices = function(){ return Promise.reject(new Error('no')); }",
                                 "delete NAV.mediaDevices.enumerateDevices"])
def test_with_nothing_to_pick_the_mic_falls_back_to_the_earphone(how):
    got = _mics(how + "; var r = await open('phone'); out([ASKED[ASKED.length - 1], r.at, r.m.at, live().length]);")
    assert got == [{"echoCancellation": True, **_PLAIN}, "ear", "ear", 1]


@pytest.mark.parametrize("at", ["phone", "speaker"])
@pytest.mark.parametrize("name", ["NotReadableError", "OverconstrainedError"])
def test_a_picked_mic_that_will_not_open_falls_back_to_the_earphone(at, name):
    got = _mics("SEEN = true; FAIL = function(a){ return a.deviceId ? '%s' : ''; }; var r = await open('%s'); out([ASKED.length, ASKED[1], r.at, r.m.at, live()]);" % (name, at))
    assert got == [2, {"echoCancellation": True, **_PLAIN}, "ear", "ear", ["Default"]]


def test_the_mic_opened_for_the_names_is_closed_when_the_picked_one_fails():
    got = _mics("FAIL = function(a){ return a.deviceId ? 'NotReadableError' : ''; }; var r = await open('phone'); out([ASKED.length, OPEN.length, r.at, live()]);")
    assert got == [3, 2, "ear", ["Default"]]


@pytest.mark.parametrize("name", ["NotAllowedError", "SecurityError"])
@pytest.mark.parametrize("seen,fail,asked", [("true", "a.deviceId", 1), ("false", "true", 1)])
def test_a_refused_permission_still_refuses(name, seen, fail, asked):
    """`true` 는 이름 읽기부터 막힌 것이다. 어느 쪽이든 한 번만 청한다 — 또 청하면 허용을 묻는 창이 두 번 뜬다."""
    got = _mics("SEEN = %s; " % seen + "FAIL = function(a){ return %s ? '%s' : ''; }; var why = ''; try{ await open('phone'); }catch(x){ why = x.name; } out([why, ASKED.length, live()]);" % (fail, name))
    assert got == [name, asked, []]


# ── 들리지 않는 소리, 풀어 둔 말, 끝남의 음(판 2) ────────────────────────────

def test_the_floor_is_a_forty_hertz_sound_too_small_to_hear():
    got = _run("""var c = new Ctx(), A = load(Doc(), true).WDCallAudio, f = A.floor(c); await T.go(5000); var was = CTX.notes[0].slice(), g = c.gains[0].gain.value; f.stop(); f.stop();
      out([was, g, CTX.notes[0][2], CTX.notes.length]);""")
    assert got == [[40, 0, 0], 0.001, 5, 1]


def test_over_is_the_same_note_three_times():
    got = _run("var A = load(Doc(), true).WDCallAudio; A.tone(new Ctx(), 'over'); out([A.TONES.over, CTX.notes]);")
    assert got == [[[523, 0, 0.1], [523, 0.2, 0.1], [523, 0.4, 0.1]], [[523, 0.01, 0.11], [523, 0.21, 0.31], [523, 0.41, 0.51]]]


# ── 앱이 쥔 통화(판 2) ──────────────────────────────────────────────────────
# `held(설정, 걸 때의 것)` 은 폰 앱이 쥔 통화 하나를 걸어 듣는 중까지 데려간다. 소리 길은 늘 이어폰에 있다(`way: true`) — `way(거짓)` 이 어긋나게 한다. `b` 는 다리, `S` 는 난 소리(음의 이름, 말은 「.이름」), `EV` 는 앱에 한 말과 마이크 열고 닫기의 차례다

_APP = """var BOX = {}; globalThis.localStorage = {getItem: function(k){ return k in BOX ? BOX[k] : null; }, setItem: function(k, v){ BOX[k] = String(v); }, removeItem: function(k){ delete BOX[k]; }};
var b = null, S = [], EV = [], SET = {mic: 'ear', touch: 'mute', alive: true, ear: 'Buds', way: true};
NAV.userAgentData.mobile = true;
NET.words = {cut: snd('.cut', 2), back: snd('.back', 1), card: snd('.card', 2)};
HEAR = function(k){ S.push(k); };
function way(ear){ b.tell({t: 'way', ear: ear}); }
function dress(w){ var A = w.WDCallAudio, mic = A.mic; TON = A.TONES;
  A.mic = function(c, on, at){ return mic(c, on, at).then(function(m){ EV.push('open'); var close = m.close; m.close = function(){ EV.push('close'); close(); }; return m; }); }; return w; }
function page(){ var w = Doc(); b = Bridge(w); var post = b.postMessage; b.postMessage = function(s){ post(s); var m = JSON.parse(s); if(m.t !== 'face') EV.push(m.t + (m.by || m.at || m.how ? ':' + (m.by || m.at || m.how) : '')); }; return dress(load(w)); }
function up(o){ b.tell(Object.assign({t: 'up'}, SET, o || {})); }
function st(){ return W.wdCall.state(); }
function sent(t){ return b.sent.filter(function(m){ return m.t === t; }); }
function acts(){ return ACTS.filter(function(a){ return a.name !== 'beat' && a.name !== 'heard'; }).map(function(a){ return a.name + (a.paused ? ':paused' : ''); }); }
function tell(t, o){ b.tell(Object.assign({t: t}, o || {})); }
function L(o){ D().line(Object.assign({n: ++NO}, o)); }
function answer(line, i, sec, last){ L({t: 'say', line: line, i: i, text: 'x' + i, snd: snd('a' + i, sec), last: !!last, kind: 'answer'}); }
async function stay(ms){ for(; ms > 0; ms -= 4000){ await T.go(Math.min(ms, 4000)); D().line({t: 'tick'}); } await T.go(0); }
var W = null, NO = 0;
async function held(o, more){ W = page(); W.wdCall.start(20871, '#20871', false, more); await T.go(0); up(o); await T.go(0); L({t: 'state', s: 'listen'}); await T.go(0); S = []; EV = []; ACTS = []; return W; }
"""


def _app(body):
    return _run(_APP + body)


_PAUSED = "mute:paused"


def test_the_app_is_asked_in_the_press_and_the_mic_waits_for_its_answer():
    got = _app("""var body; NET.start = function(o){ body = o; return {call: 'c1'}; }; W = page(); W.wdCall.start(20871, '#20871', false, {card: {title: '#20871 실시간 음성 통화'}}); var first = b.sent[1], ats = MIC.ats.slice(); await T.go(20000);
      var wait = [MIC.open, LOG.length, st().app]; up(); await T.go(0); var s = st(); out([first, ats, wait, MIC.ats, body.app, s.app, s.mic, s.ear, s.mic_at === T.now, CTX.notes[0][0], LOG.indexOf('words') > 0, sent('mic')]);""")
    assert got == [{"t": "ask", "again": False, "kind": "issue", "iid": 20871, "who": "아르고", "title": "#20871 실시간 음성 통화", "path": "/w/issues/20871/talk"}, [], [0, 0, False],
                   ["ear"], True, True, "ear", "Buds", True, 40, True, [{"t": "mic", "at": "ear"}]]


@pytest.mark.parametrize("o,ats,mic", [("{mic: 'phone'}", ["phone"], "phone"), ("{ear: ''}", [""], "speaker"), ("{mic: 'phone', ear: ''}", [""], "speaker")])
def test_the_first_mic_is_the_settings_one_only_with_an_earphone(o, ats, mic):
    assert _app("await held(%s); out([MIC.ats, st().mic, sent('mic')]);" % o) == [ats, mic, [{"t": "mic", "at": mic}]]


@pytest.mark.parametrize("why,text", [("rec", "녹음 중이라 걸 수 없다"), ("phone", "다른 통화 중이라 걸 수 없다")])
def test_rec_refuses_the_call(why, text):
    got = _app("W = page(); W.wdCall.start(20871, '#20871'); await T.go(0); tell('no', {why: '%s'}); await T.go(0); var s = st(); out([s.on, s.err, s.why, LOG, MIC.ats, sent('end')]);" % why)
    assert got == [False, "hold", text, [], [], []]


@pytest.mark.parametrize("why", ["old", "busy", "late"])
def test_a_call_the_app_cannot_hold_is_a_plain_call(why):
    got = _app("""var body; NET.start = function(o){ body = o; return {call: 'c1'}; }; W = page(); W.wdCall.start(20871, '#20871'); await T.go(0); %s await T.go(0); var s = st(), n = b.sent.length;
      W.show('hidden'); await T.go(10); out(['app' in body, s.app, s.mic, MIC.ats, st().s, acts().slice(-1), b.sent.length - n, LOG.indexOf('words'), CTX.notes.some(function(x){ return x[0] === 40; })]);"""
               % ("await T.go(30000);" if why == "late" else "tell('no', {why: '%s'});" % why))
    assert got == [False, False, "", [""], "paused", [_PAUSED], 0, -1, False]


def test_a_missing_permission_is_asked_by_the_page_and_then_the_app_once_more():
    got = _app("""W = page(); W.wdCall.start(20871, '#20871'); await T.go(0); tell('no', {why: 'mic'}); await T.go(0); var mid = [MIC.ats.slice(), LOG.length, sent('ask').length]; up(); await T.go(0);
      out([mid, st().app, st().mic, sent('mic'), MIC.open]);""")
    assert got == [[[""], 0, 2], True, "ear", [{"t": "mic", "at": "ear"}], 1]
    assert _app("W = page(); W.wdCall.start(20871); await T.go(0); MIC.fail = true; tell('no', {why: 'mic'}); await T.go(0); out([st().err, sent('end'), sent('ask').length]);") == ["mic", [], 1]
    assert _app("W = page(); W.wdCall.start(20871); await T.go(0); tell('no', {why: 'mic'}); await T.go(0); tell('no', {why: 'rec'}); await T.go(0); out([st().err, MIC.open, LOG]);") == ["hold", 0, []]


_SEEN = "W = page(); var seen = []; W.wdCall.on(function(s){ if(s.on) seen.push([s.asking, s.app]); }); W.wdCall.start(20871, '#20871'); await T.go(0); "


def test_the_first_word_of_a_call_already_says_the_app_is_being_asked():
    """안내는 `asking` 이 아니면 바로 선다(web/talkcall.js). 답 전에 한 번이라도 거짓이면 앱이 쥘 통화에 「화면이 켜져 있는 동안만」이 선다."""
    got = _app(_SEEN + "var wait = seen.slice(); up(); await T.go(0); out([wait, seen.slice(wait.length)]);")
    assert got[0] and set(map(tuple, got[0])) == {(True, False)} and set(map(tuple, got[1])) == {(False, True)}


def test_a_missing_permission_keeps_the_question_open_until_the_second_answer():
    got = _app(_SEEN + "tell('no', {why: 'mic'}); await T.go(0); var wait = seen.slice(); up(); await T.go(0); out([wait, seen.slice(wait.length)]);")
    assert set(map(tuple, got[0])) == {(True, False)} and set(map(tuple, got[1])) == {(False, True)}
    assert _app(_SEEN + "tell('no', {why: 'mic'}); await T.go(0); tell('no', {why: 'mic'}); await T.go(0); out([st().on, st().asking, st().app]);") == [True, False, False]
    for why in ("old", "busy"):
        assert _app(_SEEN + "tell('no', {why: '%s'}); await T.go(0); out([st().on, st().asking, st().app]);" % why) == [True, False, False]


def test_a_call_without_a_bridge_is_never_asking():
    assert _run("var w = Doc(); load(w); var seen = []; w.wdCall.on(function(s){ if(s.on) seen.push(s.asking); }); w.wdCall.start(20871, '#20871'); await T.go(0); out([seen.length > 0, seen.indexOf(true)]);") == [True, -1]


def test_giving_up_while_the_app_is_asked_takes_the_ask_back():
    got = _app("""W = page(); W.wdCall.start(20871); await T.go(0); W.wdCall.end(); await T.go(0); up(); await T.go(20000); out([st().on, b.sent.slice(2), MIC.ats, LOG]);""")
    assert got == [False, [{"t": "end", "how": "none"}], [], []]
    got = _app("""NET.start = function(){ return {error: 'off', why: 'w'}; }; W = page(); W.wdCall.start(20871); await T.go(0); up(); await T.go(0); out([st().err, sent('end')]);""")
    assert got == ["engine", [{"t": "end", "how": "none"}]]
    got = _app("""var f = fetch; fetch = function(u, o){ return u.indexOf('start') < 0 ? f(u, o) : new Promise(function(){}); }; W = page(); W.wdCall.start(20871); await T.go(0); up(); await T.go(0); W.fire('pagehide'); out([sent('end'), STORE]);""")
    assert got == [[{"t": "end", "how": "none"}], {}], "걸던 쪽이 새로 실리면 이을 통화가 없다 — 안 알리면 앱이 30초 뒤에 거짓 끊김을 낸다"


# ── 가려짐과 1분 ──

def test_held_call_goes_on_when_hidden():
    got = _app("""await held(); W.show('hidden'); await stay(300000); MIC.on.piece(new Uint8Array(3)); await T.go(0); var s = st(); out([s.s, MIC.open, CTX.all[0].state, UPS.length, acts().indexOf('mute:paused')]);""")
    assert got == ["listen", 1, "running", 1, -1]


def test_plain_call_still_pauses_when_hidden():
    got = _run("""NAV.userAgentData.mobile = true; var w = await up(); w.show('hidden'); await T.go(400); var s = w.wdCall.state(); out([s.s, s.by, MIC.open, CTX.all[0].state, s.app, s.mic, s.hold, s.hold_at, s.broke_at, s.ear, LOG.indexOf('words')]);""")
    assert got == ["paused", "hidden", 0, "suspended", False, "", "", 0, 0, "", -1]


def test_a_call_answered_while_hidden_goes_on():
    got = _app("""W = page(); W.wdCall.start(20871); await T.go(0); W.show('hidden'); up(); await T.go(0); L({t: 'state', s: 'listen'}); await T.go(0); CTX.all[0].state = 'suspended'; CTX.all[0].onstatechange(); out([st().s, MIC.open, CTX.all[0].state]);""")
    assert got == ["listen", 1, "running"]


def test_minute_says_one_thing():
    run = "await held(%s); %s W.show('hidden'); await T.go(0); var once = S.splice(0); await stay(59000); var early = S.splice(0); await stay(67000); out([once, early, S]);"
    assert _app(run % ("", "")) == [["tick"], [], ["tick", "tick"]]
    off = "NET.start = function(){ return {call: 'c1', mute_tone: 'off'}; }; " + run
    assert _app(off % ("", "W.wdCall.mute(true); await T.go(2000); S = [];")) == [["mute"], [], ["mute", "mute"]], "음소거의 소리를 끈 사람에게는 1분마다 음 하나"
    assert _app(run % ("", "W.wdCall.mute(true); await T.go(2000); S = [];")) == [["mute"], [], []], "음소거의 소리가 나는 동안 1분 알림은 쉰다"
    mine = "W.wdCall.mute(true); S = []; L({t: 'wait', k: 'ask', what: '', jobs: 1, tone: ''}); await T.go(0);"
    assert _app(run % ("", mine)) == [[".card"], [], [".card", ".card"]], "내 차례가 음소거를 이긴다"
    assert _app(run % ("{alive: false}", "")) == [["tick"], [], []]


def test_the_minute_is_silent_while_something_else_is_going_on():
    run = "await held(); %s W.show('hidden'); await T.go(0); S = []; await stay(130000); out(S);"
    for busy in ("L({t: 'voice', on: true});", "L({t: 'hear', line: 3, text: '그러니까', done: false});", "L({t: 'state', s: 'think'});",
                 "L({t: 'wait', k: 'work', what: '', jobs: 1, tone: 'drop'});", "tell('hold', {by: 'phone'});", "tell('hold', {by: 'rec'});", "answer(9, 0, 200, true);"):
        assert _app(run % busy) == [], busy
    got = _app("await held(); W.show('hidden'); await T.go(0); S = []; NET.dead = true; D().drop(); await T.go(110000); out(S);")
    assert got == ["rest", ".cut"], "잇는 중에는 끊겼다는 말 하나뿐이다"
    assert _app("await held(); W.show('hidden'); await T.go(0); S = []; await stay(40000); answer(9, 0, 10, true); await stay(50000); var early = S.slice(); await stay(24000); out([early, S]);") == [[], ["tick"]]
    assert _app("await held(); W.show('hidden'); await T.go(0); W.show('visible'); S = []; await stay(130000); out(S);") == []


def test_hiding_in_the_middle_of_an_answer_says_nothing():
    assert _app("await held(); answer(9, 0, 5, true); await T.go(100); W.show('hidden'); await T.go(1000); out(S);") == []


# ── 멎었다가 잇기 ──

def test_hold_keeps_the_floor_and_closes_the_mic():
    got = _app("""await held(); tell('hold', {by: 'phone'}); await T.go(0); var s = st(), now = [s.s, s.hold, T.now - s.hold_at, s.by, MIC.open, EV.slice(), S.slice(), acts()]; W.show('hidden'); await stay(600000);
      var f = CTX.notes.filter(function(x){ return x[0] === 40; }); out([now, st().s, st().on, CTX.all[0].state, f.length, f[0][2], S, ACTS[ACTS.length - 1]]);""")
    assert got[0] == ["paused", "phone", 0, "", 0, ["close", "quiet:phone"], ["rest"], [_PAUSED]]
    assert got[1:6] == ["paused", True, "running", 1, 0], "10분이 지나도 안 끝나고, 통로는 안 재우고, 들리지 않는 소리는 안 멎는다"
    assert got[6] == ["rest"] and got[7] == {"name": "mute", "paused": True}


@pytest.mark.parametrize("by,tone", [("rec", ["rest"]), ("ear", [])])
def test_what_is_heard_when_it_stops(by, tone):
    assert _app("await held(); tell('hold', {by: '%s'}); await T.go(0); out([S, sent('quiet'), st().hold]);" % by) == [tone, [{"t": "quiet", "by": by}], by]


def test_free_goes_on_by_itself_and_says_so():
    got = _app("""await held(); tell('hold', {by: 'rec'}); await stay(8000); S = []; EV = []; ACTS = []; tell('free', {by: 'rec'}); await T.go(0); var s = st(); out([s.s, s.hold, s.hold_at, MIC.open, EV, S, acts()]);""")
    assert got == ["listen", "", 0, 1, ["open", "mic:ear"], ["link", ".back"], ["unmute"]]


def test_two_holds():
    got = _app("""await held(); tell('hold', {by: 'ear'}); await stay(4000); var r = []; function see(){ var s = st(); r.push([s.hold, T.now - s.hold_at, MIC.open]); } see(); tell('hold', {by: 'phone'}); await stay(8000); see();
      tell('free', {by: 'phone'}); await T.go(0); see(); await stay(4000); tell('free', {by: 'phone'}); await T.go(0); see(); tell('free', {by: 'ear'}); await T.go(0); out([r, st().hold, MIC.open, sent('quiet').map(function(m){ return m.by; }), S]);""")
    assert got == [[["ear", 4000, 0], ["phone", 8000, 0], ["ear", 0, 0], ["ear", 4000, 0]], "", 1, ["ear", "phone"], ["link", ".back"]]


def test_back_while_muted():
    got = _app("""await held(); W.wdCall.mute(true); await T.go(0); tell('hold', {by: 'phone'}); await T.go(0); S = []; MIC.mutes = []; ACTS = []; await stay(4000); tell('free', {by: 'phone'}); await T.go(0); out([st().muted, MIC.mutes, acts(), S]);""")
    assert got == [True, [True], ["mute"], ["link", ".back"]]
    got = _app("""await held(); tell('hold', {by: 'phone'}); await T.go(0); W.wdCall.mute(true); await T.go(0); S = []; var mid = acts(); ACTS = []; tell('free', {by: 'phone'}); await T.go(0); out([mid, MIC.mutes, acts(), S]);""")
    assert got == [[_PAUSED, _PAUSED], [True], ["mute"], ["link", ".back"]], "멎은 동안 켠 음소거도 이어진 뒤에 그대로다"


def test_an_answer_cut_by_a_hold_starts_from_the_cut_sentence():
    got = _app("""await held(); L({t: 'state', s: 'speak'}); answer(9, 0, 1); answer(9, 1, 3); await T.go(2000); tell('hold', {by: 'phone'}); answer(9, 2, 1, true); await stay(20000); var mid = [st().s, st().lines[0].upto]; CTX.played = []; tell('free', {by: 'phone'}); await T.go(0);
      var soon = CTX.played.filter(function(x){ return x[1] <= CTX.all[0].currentTime + .5; }).map(function(x){ return x[0]; }); await stay(9000); out([mid, soon, CTX.played.map(function(x){ return x[0]; }), ACTS.filter(function(a){ return a.name === 'heard'; }).map(function(a){ return a.i; })]);""")
    assert got == [["paused", None], [".back"], [".back", "a1", "a2"], [0, 1, 2]], "「다시 이어졌어요.」를 다 말한 뒤에 끊긴 문장부터"


def test_a_mic_that_opens_after_a_hold_is_closed_and_quiet_waits_for_it():
    got = _app("""await held(); tell('hold', {by: 'phone'}); await T.go(3000); MIC.gate = []; EV = []; S = []; ACTS = []; tell('free', {by: 'phone'}); await T.go(0); tell('hold', {by: 'rec'}); await T.go(0); var mid = EV.slice(); MIC.gate[0](); await T.go(0);
      var was = [MIC.open, EV.slice(), acts(), S.slice()]; MIC.gate = null; tell('free', {by: 'rec'}); await T.go(0); out([mid, was, MIC.open, st().s]);""")
    assert got == [[], [0, ["open", "close", "quiet:rec"], [_PAUSED], ["rest"]], 1, "listen"]


def test_a_quick_free_keeps_only_the_last_opening():
    got = _app("""await held(); MIC.gate = []; tell('hold', {by: 'rec'}); await T.go(0); tell('free', {by: 'rec'}); await T.go(0); tell('hold', {by: 'rec'}); await T.go(0); tell('free', {by: 'rec'}); await T.go(0); S = [];
      MIC.gate[1](); await T.go(0); MIC.gate[0](); await T.go(0); out([MIC.gate.length, MIC.open, S, st().s]);""")
    assert got == [2, 1, ["link", ".back"], "listen"]


def test_a_mic_that_opens_after_the_end_is_closed():
    got = _app("""await held(); tell('hold', {by: 'phone'}); await T.go(0); MIC.gate = []; tell('free', {by: 'phone'}); await T.go(0); W.wdCall.end(); MIC.gate[0](); await T.go(1000); out([MIC.open, st().on, sent('mic').length, sent('end')]);""")
    assert got == [0, False, 1, [{"t": "end", "how": "over"}]]


def test_a_hold_while_dialling_is_told_once_the_call_stands():
    got = _app("""var go, f = fetch; fetch = function(u, o){ return u.indexOf('start') < 0 ? f(u, o) : new Promise(function(r){ go = r; }).then(function(){ return f(u, o); }); }; W = page(); W.wdCall.start(20871); await T.go(0); up(); await T.go(0); tell('hold', {by: 'phone'}); await T.go(0);
      var a = [st().s, MIC.open]; go(); await T.go(0); a.push(st().s, acts()); MIC.fail = true; tell('free', {by: 'phone'}); MIC.fail = false; await T.go(0); out([a, st().on, MIC.open]);""")
    assert got == [["paused", 0, "paused", [_PAUSED]], True, 1]


def test_the_mic_cut_once_more_after_a_phone_call_is_opened_without_a_word():
    got = _app("""await held(); tell('hold', {by: 'phone'}); await T.go(0); tell('free', {by: 'phone'}); await T.go(500); S = []; EV = []; answer(9, 0, 3, true); await T.go(2000); CTX.played = []; MIC.open--; MIC.on.lost(); await T.go(0); out([S, EV, MIC.open, st().s, CTX.played]);""")
    assert got == [[], ["open", "mic:ear"], 1, "speak", []], "나던 대답도 안 끊긴다"


def test_pressing_go_on_does_nothing_to_a_held_pause():
    assert _app("await held(); tell('hold', {by: 'phone'}); await T.go(0); ACTS = []; W.wdCall.start(20871); await T.go(0); out([st().s, MIC.open, acts()]);") == ["paused", 0, []]


def test_ending_during_a_hold():
    got = _app("""await held(); tell('hold', {by: 'phone'}); await T.go(0); S = []; tell('do', {what: 'end'}); await T.go(0); tell('free', {by: 'phone'}); await T.go(5000); out([st().on, st().err, MIC.open, sent('end'), S, acts().slice(-1)]);""")
    assert got == [False, "", 0, [{"t": "end", "how": "over"}], ["over"], ["end"]]


# ── 이어폰 터치 ──

def test_tap_mutes_with_a_tone_alone():
    got = _app("await held(); tell('tap', {open: false}); await T.go(0); var a = [st().muted, S.splice(0), acts(), MIC.mutes.slice()]; await T.go(2000); tell('tap', {open: false}); await T.go(0); out([a, st().muted, S, MIC.ats.length]);")
    assert got == [[True, ["mute"], ["mute"], [True]], False, ["unmute"], 1]


def test_tap_reopens_before_it_answers():
    got = _app("""await held(); L({t: 'state', s: 'speak'}); answer(9, 0, 1); answer(9, 1, 3, true); await T.go(2000); MIC.gate = []; CTX.played = []; tell('tap', {open: true}); await T.go(1600); var mid = [EV.slice(), S.slice(), st().muted, CTX.played.map(function(x){ return x[0]; })]; CTX.played = [];
      MIC.gate[0](); await T.go(0); var then = [EV, S.slice()]; await T.go(1500); out([mid, then, CTX.played.map(function(x){ return x[0]; }), CTX.all[0].gains.some(function(g){ return g.gain.log.some(function(x){ return x[1] === .2; }); })]);""")
    assert got[0] == [["close"], [], True, ["stop a1"]]
    assert got[1] == [["close", "open", "mic:ear"], ["mute"]]
    assert got[2] == ["a1"] and got[3] is False, "대답은 낮추지 않고 멎었다가 끊긴 문장부터"


def test_the_second_half_of_a_touch_only_reopens():
    got = _app("await held(); tell('tap', {open: true, dup: true}); await T.go(0); out([EV, S, st().muted, acts()]);")
    assert got == [["close", "open", "mic:ear"], [], False, []]


@pytest.mark.parametrize("busy", ["tell('hold', {by: 'phone'}); await T.go(0); MIC.gate = []; tell('free', {by: 'phone'});", "MIC.gate = []; W.wdCall.pick('phone');",
                                  "MIC.gate = []; MIC.open--; MIC.on.lost();", "MIC.gate = []; tell('tap', {open: true, dup: true});"])
@pytest.mark.parametrize("tap", ["{open: false}", "{open: true}", "{open: true, dup: true}"])
def test_a_tap_while_the_page_itself_opens_the_mic_is_dropped(busy, tap):
    """앱은 쪽이 스스로 닫고 여는 것이 500ms 를 넘으면 터치와 못 가른다."""
    got = _app("await held(); %s await T.go(1000); var n = MIC.ats.length; tell('tap', %s); await T.go(0); var mid = MIC.ats.length - n; MIC.gate.forEach(function(f){ f(); }); await T.go(0); out([st().muted, mid, MIC.open]);" % (busy, tap))
    assert got == [False, 0, 1]


def test_a_tap_while_the_call_is_opening_its_first_mic_is_dropped():
    got = _app("W = page(); MIC.gate = []; W.wdCall.start(20871); await T.go(0); up(); await T.go(0); tell('tap', {open: true}); await T.go(0); MIC.gate[0](); await T.go(0); out([st().muted, MIC.ats.length, MIC.open, S]);")
    assert got == [False, 1, 1, []]


def test_every_opening_is_told_before_anything_is_heard():
    got = _app("""await held(); HEAR = function(k){ if(k[0] !== '.') EV.push('tone:' + k); }; tell('tap', {open: true}); await T.go(0); tell('hold', {by: 'rec'}); await T.go(0); tell('free', {by: 'rec'}); await T.go(0);
      MIC.open--; MIC.on.lost(); await T.go(3000); W.wdCall.pick('phone'); await T.go(1000); out(EV);""")
    assert got == ["close", "open", "mic:ear", "tone:mute", "close", "tone:rest", "quiet:rec", "open", "mic:ear", "tone:link", "open", "mic:ear", "close", "open", "mic:phone", "pick", "tone:link"]


def test_tap_that_sends_or_stops():
    send = "{touch: 'send'}"
    assert _app("await held(%s); L({t: 'voice', on: true}); await T.go(0); tell('tap', {open: false}); await T.go(0); out([st().s, acts(), S]);" % send) == ["think", ["send"], ["tick"]]
    got = _app("await held(%s); L({t: 'state', s: 'speak'}); answer(9, 0, 9, true); await T.go(1000); tell('tap', {open: false}); await T.go(0); out([acts(), S, st().lines[0].upto !== null]);" % send)
    assert got == [["stop"], [], True], "대답이 멎는 것이 답이다"
    assert _app("await held(%s); tell('tap', {open: false}); await T.go(0); W.wdCall.mute(true); await T.go(2000); S = []; L({t: 'voice', on: true}); tell('tap', {open: false}); await T.go(0); out([S, acts()]);" % send) == [["mute"], ["mute"]]
    assert _app("await held(%s); tell('tap', {open: false}); await T.go(0); out([S, acts()]);" % send) == [["tick"], []]
    got = _app("await held(%s); L({t: 'voice', on: true}); await T.go(0); MIC.rest = new Uint8Array(4); tell('tap', {open: true}); await T.go(0); out([UPS.length, ACTS[0], EV, S]);" % send)
    assert got == [1, {"name": "send", "seq": 1}, ["close", "open", "mic:ear"], ["tick"]], "닫기 앞에 싸던 소리를 보낸다"


def test_tap_switched_off_only_reopens():
    assert _app("await held({touch: 'off'}); tell('tap', {open: false}); await T.go(0); var n = MIC.ats.length; tell('tap', {open: true}); await T.go(0); out([n, MIC.ats.length, S, st().muted]);") == [1, 2, [], False]


def test_tap_while_held_is_nothing_and_while_relinking_it_works():
    assert _app("await held(); tell('hold', {by: 'rec'}); await T.go(0); S = []; tell('tap', {open: false}); tell('tap', {open: true}); await T.go(0); out([S, st().muted, MIC.open]);") == [[], False, 0]
    assert _app("await held(); NET.dead = true; D().drop(); await T.go(3000); S = []; tell('tap', {open: false}); await T.go(0); out([st().s, st().muted, S]);") == ["relink", True, ["mute"]]
    assert _app("await held({touch: 'send'}); NET.dead = true; D().drop(); await T.go(3000); S = []; tell('tap', {open: false}); await T.go(0); out(S);") == ["rest", ".cut"]


def test_a_refused_page_names_the_same_reason_as_the_notification():
    """403 은 화면의 쓰기 토큰이 낡은 것이고, 로그인 화면으로 돌려보낸 답(200)은 로그인이 풀린 것이다. 「30초 동안 다시 잇지 못했다」도 「관제소에 닿지 못했다」도 아니다. 글은 다른 화면이 쓰는 것이다."""
    for js, text in (("NET.down = 403;", OLD), ("NET.login = true;", OUT)):
        assert _app("await held(); %s D().drop(); await T.go(5000); out([st().on, st().err, st().why]);" % js) == [False, "lost", text]
    got = _app("NET.start = function(){ return {status: 403, error: '토큰 불일치'}; }; W = page(); W.wdCall.start(20871); await T.go(0); up(); await T.go(0); out([st().err, st().why, sent('end')]);")
    assert got == ["lost", OLD, [{"t": "end", "how": "none"}]]
    web = Path(ui.__file__).with_name("web")
    assert "'" + OLD + "'" in (web / "stuck.js").read_text(encoding="utf-8") and "'" + OUT + "'" in (web / "sessionchat.js").read_text(encoding="utf-8")


def test_a_call_the_app_does_not_hold_names_the_true_reason_too():
    """폰 Chrome 과 데스크톱도 같다. 403 은 다시 이어 보지 않았으니 「30초 동안 다시 잇지 못했다」가 거짓말이다."""
    for js, text in (("NET.down = 403;", OLD), ("NET.login = true;", OUT)):
        assert _run("var w = await up(); %s D().drop(); await T.go(5000); var s = w.wdCall.state(); out([s.on, s.err, s.why]);" % js) == [False, "lost", text]


@pytest.mark.parametrize("reply,text", [("{status: 403, error: '토큰 불일치'}", "OLD"), ("{login: true}", "OUT")])
def test_a_refused_start_names_the_true_reason_in_both_kinds_of_call(reply, text):
    text = {"OLD": OLD, "OUT": OUT}[text]
    start = "NET.start = function(){ return %s; }; " % reply
    assert _run(start + "var w = await up(), s = w.wdCall.state(); out([s.on, s.err, s.why]);") == [False, "lost", text]
    assert _app(start + "W = page(); W.wdCall.start(20871); await T.go(0); up(); await T.go(0); out([st().on, st().err, st().why]);") == [False, "lost", text]


# ── 쪽이 없어진 통화 ── 앱이 죽거나 최근 앱에서 치워지면 관제소는 2분쯤 그 방을 쥔다. 다음 걸기가 대신 끝낸다

_KILLED = "await held(); b = W = null; T.list = []; STORE = {}; LOG = []; ACTS = []; "      # 웹뷰가 통째로 없어졌다 — `pagehide` 도 `sessionStorage` 도 없다
_REDIAL = "W = page(); W.wdCall.start(20871, '#20871'); await T.go(0); "


def _ends(log):
    return [x for x in log if x == "start" or x.startswith("act/")]


def test_calling_again_after_the_app_was_killed_ends_the_call_it_left():
    got = _app("NET.start = function(){ NET.no = (NET.no || 0) + 1; return {call: 'c' + NET.no}; }; " + _KILLED + _REDIAL + "var before = LOG.slice(); up(); await T.go(0); out([before, LOG, ACTS[0], st().on, BOX]);")
    assert got[0] == [], "앱이 쥐었다고 하기 전에는 다른 창의 산 통화일 수 있다"
    assert _ends(got[1])[:2] == ["act/c1", "start"] and got[2]["name"] == "end" and got[3] is True
    assert got[4] == {"wd:call/w:held": "c2"}


@pytest.mark.parametrize("end", ["W.wdCall.end();", "L({t: 'end', why: 'user', text: ''});", "L({t: 'end', why: 'moved', text: ''});", "L({t: 'end', why: 'restart', text: ''});",
                                 "tell('do', {what: 'end'});", "tell('do', {what: 'drop', text: 'x'});", "MIC.fail = true; MIC.on.lost();"])
def test_an_ended_call_leaves_nothing_behind(end):
    got = _app("await held(); var was = Object.keys(BOX).length; %s await T.go(5000); var left = Object.assign({}, BOX); LOG = []; MIC.fail = false; %s up(); await T.go(0); out([was, left, LOG]);" % (end, _REDIAL))
    assert got[:2] == [1, {}] and _ends(got[2])[0] == "start"


def test_a_call_lost_to_the_net_is_ended_by_the_next_one_even_from_a_new_app():
    got = _app("await held(); NET.dead = true; D().drop(); await T.go(130000); var err = st().err; NET.dead = false; " + _KILLED.replace("await held(); ", "") + _REDIAL + "up(); await T.go(0); out([err, LOG]);")
    assert got[0] == "lost" and _ends(got[1])[:2] == ["act/c1", "start"]
    got = _app("await held(); NET.dead = true; D().drop(); await T.go(130000); NET.dead = false; LOG = []; W.wdCall.start(20871, '#20871'); await T.go(0); up(); await T.go(0); out(LOG);")
    assert _ends(got)[:2] == ["act/c1", "start"] and _ends(got).count("act/c1") == 1, "한 번만 끝낸다"


def test_a_call_taken_over_elsewhere_is_not_ended_by_what_was_left():
    """그사이 컴퓨터가 옮겨 받은 통화는 번호가 다르다 — 옛 번호에만 끝내라고 하고, 걸기는 여느 때처럼 「통화 중」을 듣는다."""
    got = _app(_KILLED + "NET.act = 410; NET.start = function(){ return {error: 'busy', other: {device: '데스크톱', iid: 20871, secs: 60}}; }; " + _REDIAL + "up(); await T.go(0); out([LOG, st().err, st().other.device]);")
    assert _ends(got[0]) == ["act/c1", "start"] and got[1:] == ["busy", "데스크톱"]


def test_a_server_that_does_not_answer_the_end_cannot_hold_the_next_call_back():
    got = _app(_KILLED + "NET.stuck = 'end'; " + _REDIAL + "up(); await T.go(2900); var a = LOG.indexOf('start'); await T.go(200); out([a, LOG.indexOf('start') > 0, st().on]);")
    assert got == [-1, True, True]


def test_a_call_the_app_does_not_hold_neither_writes_nor_reads_what_was_left():
    got = _app("BOX['wd:call/w:held'] = 'c0'; var w = await up0(); await T.go(0); var on = w.wdCall.state().on; w.wdCall.end(); await T.go(0); out([on, LOG, BOX]);".replace("up0()", "(async function(){ var w = load(Doc()); w.wdCall.start(20871, '#20871'); await T.go(0); return w; })()"))
    assert got[0] is True and _ends(got[1]) == ["start", "act/c1"] and got[2] == {"wd:call/w:held": "c0"}
    for why in ("busy", "old"):
        got = _app("BOX['wd:call/w:held'] = 'c0'; " + _REDIAL + "tell('no', {why: '%s'}); await T.go(0); out([st().on, LOG, BOX]);" % why)
        assert got[0] is True and _ends(got[1]) == ["start"] and got[2] == {"wd:call/w:held": "c0"}


def test_a_reload_the_app_no_longer_holds_forgets_the_call():
    for why in ("busy", "rec"):
        assert _app(_AGAIN % ("", "") + "var was = Object.keys(BOX).length; await T.go(0); tell('no', {why: '%s'}); await T.go(0); out([was, BOX]);" % why) == [1, {}]


def test_a_browser_that_refuses_localstorage_still_calls():
    bad = "globalThis.localStorage = {getItem: function(){ throw new Error('x'); }, setItem: function(){ throw new Error('x'); }, removeItem: function(){ throw new Error('x'); }}; "
    got = _app(bad + "await held(); var on = st().on; W.wdCall.end(); await T.go(0); var off = st().on; await held(); out([on, off, st().on, st().app]);")
    assert got == [True, False, True, True]


def test_button_mute_has_no_words():
    got = _app("await held(); W.wdCall.mute(true); await T.go(3000); tell('do', {what: 'mute'}); await T.go(0); out([S, st().muted, acts()]);")
    assert got == [["mute", "unmute"], False, ["mute", "unmute"]]


def test_without_the_words_only_tones_are_heard():
    got = _app("NET.words = null; await held(); tell('tap', {open: false}); await T.go(0); tell('hold', {by: 'rec'}); await T.go(0); tell('free', {by: 'rec'}); await T.go(0); out([S, st().s, st().muted]);")
    assert got == [["mute", "rest", "link"], "listen", True]


# ── 소리 길 ── 마이크가 열려도 소리는 아직 폰으로 난다(갤럭시에서 0.5~0.74초). `way(참거짓)` 은 앱이 알린 듣는 장치가 이어폰인가다

_TAPPED = "way(false); var quiet = await ears(500); tell('tap', {open: true}); "      # 앱은 0.5초 뒤에 터치인지 가른다


def test_nothing_is_heard_while_the_phone_would_play_it_when_dialling():
    got = _app("""W = page(); var ok = null; W.wdCall.start(20871, '#20871').then(function(v){ ok = v; }); await T.go(0); up({way: false}); await T.go(0); L({t: 'state', s: 'speak'}); answer(9, 0, 1, true); L({t: 'tone', k: 'slow'}); var a = await ears(900); var s = [ok, st().s, MIC.open];
      tell('tap', {open: true}); await T.go(0); way(true); await T.go(40); out([a, s, MIC.ats.length, st().muted, sounding()]);""")
    assert got == [[], [True, "speak", 1], 1, False, ["a0"]], "걸기는 기다리지 않고 말만 기다린다"


def test_a_touch_is_answered_after_the_way_is_back_on_the_ear():
    got = _app("await held(); " + _TAPPED + """quiet = quiet.concat(await ears(800)); var m = st().muted; way(true); var a = await ears(200); await T.go(3000); way(false); quiet = quiet.concat(await ears(500)); tell('tap', {open: true}); quiet = quiet.concat(await ears(800)); way(true);
      out([quiet, m, a, await ears(200), st().muted]);""")
    assert got == [[], True, [330], [587], False], "할 일은 그 자리에서, 답은 길이 선 뒤에"


def test_the_waiting_tone_stops_with_the_way():
    got = _app("""await held(); L({t: 'wait', k: 'work', what: '', jobs: 1, tone: 'song'}); await T.go(3000); var a = await ears(1000); way(false); await T.go(60); var v = await ears(1000); way(true); await T.go(1200); out([a.length > 0, v, (await ears(1000)).length > 0]);""")
    assert got == [True, [], True]


def test_a_touch_in_the_middle_of_an_answer_is_answered_first_and_the_sentence_starts_over():
    got = _app("await held(); L({t: 'state', s: 'speak'}); answer(9, 0, 1); answer(9, 1, 4, true); await T.go(2000); " + _TAPPED + """quiet = quiet.concat(await ears(900)); var n = CTX.spans.length; way(true); await T.go(6000);
      out([quiet, CTX.spans.slice(n).filter(function(x){ return x.end > x.at; }).map(function(x){ return [x.k, +(x.end - x.at).toFixed(2)]; }).slice(0, 2), st().muted]);""")
    assert got == [[], [[330, 0.09], ["a1", 4]], True]


@pytest.mark.parametrize("tap, want", [("", []), ("tell('tap', {open: false});", ["mute"])])
def test_a_way_that_comes_back_waits_for_the_touch_the_app_is_still_judging(tap, want):
    got = _app("await held(); answer(9, 0, 4, true); await T.go(1000); S = []; way(false); var a = await ears(200); way(true); a = a.concat(await ears(300)); %s a = a.concat(await ears(80)); await T.go(400); var n = CTX.spans.map(function(x){ return x.k; }); out([a, S, n.slice(-1), sounding()]);" % tap)
    assert got == [[], want, ["a0"], ["a0"]]


def test_a_button_pressed_while_the_way_is_off_is_answered_when_it_is_back():
    got = _app("await held(); way(false); await T.go(100); W.wdCall.mute(true); var a = await ears(400); way(true); var m = st().muted; out([a, m, await ears(300)]);")
    assert got == [[], True, [330]]


def test_a_way_that_never_comes_back_is_given_up_after_three_seconds():
    got = _app("await held(); answer(9, 0, 9, true); await T.go(1000); " + _TAPPED + "quiet = quiet.concat(await ears(2900)); await T.go(400); var a = [S.slice(), sounding()]; await T.go(300); a.push(sounding()); way(true); await T.go(100); way(false); await T.go(100); out([quiet, a, await ears(400)]);")
    assert got == [[], [["mute"], ["a0"], ["a0"]], []], "안 돌아오는 동안은 더 안 막고, 한 번 돌아오면 다음에 어긋날 때 다시 막는다"
    got = _app("await held(); answer(9, 0, 9, true); await T.go(1000); way(false); var a = await ears(2900); await T.go(200); var v = sounding(); tell('tap', {open: true}); a = a.concat(await ears(2900)); out([a, v]);")
    assert got == [[], ["a0"]], "터치가 아니어도 3초이고, 다시 연 마이크는 처음부터 센다"


def test_an_app_that_does_not_know_the_way_is_given_most_of_a_second():
    got = _app("await held({way: undefined}); answer(9, 0, 2, true); var a = await ears(880); await T.go(60); var v = sounding(); await T.go(3000); S = []; tell('tap', {open: true}); a = a.concat(await ears(880)); await T.go(60); out([a, v, S]);")
    assert got == [[], ["a0"], ["mute"]]
    got = _app("await held({way: undefined, mic: 'phone'}); tell('tap', {open: true}); await T.go(40); var a = S.slice(); await T.go(500); await held({way: undefined, ear: ''}); answer(9, 0, 2, true); await T.go(40); out([a, sounding()]);")
    assert got == [["mute"], ["a0"]], "폰의 마이크와 스피커에는 기다릴 길이 없다"


def test_the_phone_mic_does_not_wait_for_the_ear():
    got = _app("await held({mic: 'phone', way: false}); answer(9, 0, 5, true); await T.go(40); var a = sounding(); W.wdCall.pick('ear'); await T.go(400); var v = [st().mic, await ears(500)]; way(true); await T.go(20); out([a, v, S]);")
    assert got == [["a0"], ["ear", []], ["link"]]


def test_an_answer_the_mic_did_not_stop_is_stopped_by_the_way():
    got = _app("await held(); answer(9, 0, 9, true); await T.go(1000); MIC.open--; MIC.gate = []; MIC.on.lost(); await T.go(100); var a = sounding(); way(false); var v = await ears(500); MIC.gate[0](); v = v.concat(await ears(500)); way(true); await T.go(40); out([a, v, sounding(), S]);")
    assert got == [["a0"], [], ["a0"], []]


def test_a_hold_an_end_or_another_opening_drops_the_wait_for_the_way():
    wait = "await held(); answer(9, 0, 9, true); await T.go(1000); " + _TAPPED + "await T.go(1000); "
    got = _app(wait + "tell('hold', {by: 'phone'}); var a = await ears(8000); way(true); a = a.concat(await ears(1000)); S = []; tell('free', {by: 'phone'}); await T.go(40); var v = S.slice(); await T.go(3000); out([a, v, sounding(), st().muted]);")
    assert got == [[], ["link", ".back"], ["a0"], True]
    got = _app(wait + "W.wdCall.end(); var a = await ears(5000), n = T.list.length; way(true); await T.go(100); await held(); way(false); var v = await ears(2000); out([a, n, st().on, v, S]);")
    assert got == [[], 0, True, [], []]
    got = _app(wait + "MIC.open--; MIC.on.lost(); var a = await ears(2900); await T.go(400); out([a, sounding()]);")
    assert got == [[], ["a0"]], "다시 연 마이크부터 3초다"


def test_dropping_the_earphone_lets_nothing_out_of_the_phone():
    got = _app("await held(); answer(9, 0, 9, true); await T.go(1000); way(false); await T.go(50); tell('hold', {by: 'ear'}); tell('set', Object.assign({}, SET, {ear: '', way: false})); var a = await ears(9000); W.wdCall.pick('speaker'); await T.go(3000); out([a, S, sounding(), st().s]);")
    assert got == [[], ["link", ".back"], ["a0"], "speak"]


def test_ending_an_idea_call_while_the_way_is_off_does_not_hold_what_is_said_after():
    got = _app("""NET.start = function(){ return {call: 'c1', idea: true}; }; W = page(); W.wdCall.start(0, '아이디어 통화', false, {idea: true}); await T.go(0); up(); await T.go(0); L({t: 'state', s: 'quiet'}); way(false); W.wdCall.end(); await T.go(0); L({t: 'park', left_ms: 10000, how: 'tidy'}); answer(9, 0, 1, true); await T.go(40); out(sounding());""")
    assert got == ["a0"], "마이크가 닫혔다 — 소리는 통화 길로 안 간다"


def test_a_reload_keeps_the_answer_until_the_app_answers_whatever_the_way_says():
    got = _app(_AGAIN % ("", "") + "answer(9, 0, 9, true); way(false); var a = await ears(4000); way(true); a = a.concat(await ears(2000)); up(); await T.go(40); out([a, sounding()]);")
    assert got == [[], ["a0"]]


# ── 한 번에 한 목소리 ──

def test_words_and_answers_do_not_meet_when_the_audio_clock_stands_still():
    got = _app("""await held(); answer(9, 0, 3, true); await T.go(500); tell('hold', {by: 'phone'}); await T.go(4000); CTX.stall(.7); tell('free', {by: 'phone'}); await T.go(8000); out([S, clash(), CTX.spans.filter(function(x){ return typeof x.k === 'string'; }).map(function(x){ return x.k; })]);""")
    assert got == [["rest", "link", ".back"], [], ["a0", ".back", "a0"]]


def test_an_answer_that_comes_during_the_words_waits_for_them():
    got = _app("await held(); L({t: 'wait', k: 'ask', what: '', jobs: 1, tone: ''}); await T.go(0); W.show('hidden'); await T.go(500); answer(9, 0, 1, true); await T.go(6000); out([clash(), CTX.played]);")
    assert got == [[], [[".card", 0.02], ["a0", 2.02]]]


def test_the_cut_is_told_between_two_sentences():
    got = _app("await held(); answer(9, 0, 4); answer(9, 1, 2, true); await T.go(500); NET.dead = true; D().drop(); await T.go(12000); out([clash(), CTX.spans.filter(function(x){ return typeof x.k === 'string' && x.end > x.at; }).map(function(x){ return x.k; })]);")
    assert got == [[], ["a0", ".cut", "a1"]]


# ── 음소거의 소리 ── 켤 때의 음(330Hz)을 길고 작게 되풀이한다. `low()` 는 그 음이 걸린 때들이다

_LOW = "function low(from){ return CTX.spans.filter(function(x){ return x.k === 330 && x.end - x.at > .3 && x.at >= (from - 1e12) / 1000; }).map(function(x){ return Math.round(x.at - (from - 1e12) / 1000); }); } "


@pytest.mark.parametrize("tone, want", [("undefined", [4, 12, 20, 28]), ("'8'", [4, 12, 20, 28]), ("'30'", [4, 34]), ("'off'", [])])
def test_a_muted_call_keeps_saying_so(tone, want):
    got = _app(_LOW + "NET.start = function(){ return {call: 'c1', mute_tone: %s}; }; await held(); var t = T.now; W.wdCall.mute(true); await stay(%d); out([S, low(t)]);" % (tone, 35000 if want == [4, 34] else 32000))
    assert got == [["mute"], want]


@pytest.mark.parametrize("stop, go", [("W.wdCall.mute(false);", "W.wdCall.mute(true);"), ("tell('hold', {by: 'phone'});", "tell('free', {by: 'phone'});"), ("answer(9, 0, 9, true);", "await T.go(9000);"), ("L({t: 'state', s: 'speak'});", "L({t: 'state', s: 'listen'});"),
                                      ("way(false);", "way(true);"), ("NET.dead = true; D().drop();", "NET.dead = false; W.fire('online'); await T.go(0); D().line({t: 'tick'});")])
def test_the_muted_sound_stops_for_everything_else_and_comes_back_four_seconds_later(stop, go):
    got = _app(_LOW + "await held(); W.wdCall.mute(true); await T.go(4200); var was = sounding(); %s await T.go(0); await T.go(60); var a = sounding().indexOf(330), t = T.now; %s await T.go(0); await T.go(3900); var b = low(t + 60); await T.go(7000); out([was, a, b, low(t).length > 0]);" % (stop, go))
    assert got == [[330], -1, [], True]


def test_the_muted_sound_ends_with_the_call_and_only_an_app_call_has_it():
    assert _app(_LOW + "await held(); W.wdCall.mute(true); await T.go(4200); W.wdCall.end(); await T.go(0); var t = T.now + 60; await T.go(60); var a = sounding().indexOf(330); await T.go(30000); out([a, low(t), T.list.length]);") == [-1, [], 0]
    assert _run(_LOW + "NET.start = function(){ return {call: 'c1', mute_tone: '8'}; }; var w = await up(), t = T.now; w.wdCall.mute(true); await T.go(20000); out([low(t), CTX.notes.length]);") == [[], 1]


def test_a_reload_keeps_the_muted_sound_i_chose():
    got = _app(_LOW + "NET.start = function(){ return {call: 'c1', mute_tone: '30'}; }; " + _AGAIN % ("", "W.wdCall.mute(true);") + "up(); await T.go(0); D().line({t: 'tick'}); var t = T.now; await stay(36000); out(low(t));")
    assert got == [4, 34]


def test_two_quick_presses_are_both_heard():
    """말이 없어져 음이 하나뿐인 답이다 — 2초 안에 다시 켠 음소거도 난다."""
    assert _app("await held(); for(var i = 0; i < 3; i++){ tell('tap', {open: false}); await T.go(700); } out([S, st().muted]);") == [["mute", "unmute", "mute"], True]


# ── 망과 끝 ──

def test_relink_gives_up_at_two_minutes_only_when_held():
    got = _app("""await held(); NET.dead = true; D().drop(); var t0 = T.now; await T.go(500); var at = st().broke_at - t0; await T.go(118000); var mid = [st().s, S.slice()]; await T.go(2000); var s = st(); out([at, mid, s.on, s.err, s.why, sent('end'), S.length, MIC.open]);""")
    assert got == [0, ["relink", ["rest", ".cut"]], False, "lost", "2분 동안 다시 잇지 못했다", [{"t": "end", "how": "lost", "text": "2분 동안 다시 잇지 못했다"}], 2, 0]


def test_a_short_cut_is_not_heard_and_a_long_one_is_told_twice():
    assert _app("await held(); D().drop(); await T.go(400); D().line({t: 'tick'}); await T.go(0); out([S, st().broke_at]);") == [[], 0]
    got = _app("await held(); NET.dead = true; D().drop(); await T.go(20000); NET.dead = false; await T.go(4000); D().line({t: 'tick'}); await T.go(3000); out([S, st().s, sent('face').map(function(m){ return m.s; })]);")
    assert got == [["rest", ".cut", "link", ".back"], "listen", ["on", "relink", "on"]]


@pytest.mark.parametrize("line", ["", "D().line({t: 'tick'});"])
def test_a_flapping_line_is_told_once(line):
    """머리만, 또는 첫 줄까지만 주고 끊는 길이 두 마디를 2분 동안 되풀이했다(리뷰가 찾음)."""
    got = _app("""await held(); var f = fetch, flap = true; fetch = function(u, o){ var p = f(u, o); if(flap && u.indexOf('down') > 0) setTimeout(function(){ %s setTimeout(function(){ D().drop(); }, 5); }, 5); return p; };
      D().drop(); await T.go(60000); var mid = S.splice(0); flap = false; await T.go(5000); D().line({t: 'tick'}); await T.go(3000); await stay(20000); out([mid, S, st().s]);""" % line)
    assert got == [["rest", ".cut"], ["link", ".back"], "listen"]


def test_a_line_back_for_less_than_three_seconds_is_not_back():
    got = _app("await held(); NET.dead = true; D().drop(); await T.go(10000); NET.dead = false; await T.go(4000); D().line({t: 'tick'}); var at = T.now; await T.go(0); S = []; W.wdCall.mute(true); await T.go(0); var mid = S.splice(0); await T.go(3000); out([mid, S]);")
    assert got == [["mute"], ["link", ".back"]]


@pytest.mark.parametrize("sec", [1, 9])
def test_an_answer_that_begins_before_back_is_said_takes_its_place(sec):
    """대답이 나기 시작했으면 이어졌다는 말과 음을 버린다 — 두 목소리가 겹치지 않는다. 그 뒤에 또 끊기면 다시 말한다."""
    got = _app("""await held(); NET.dead = true; D().drop(); await T.go(20000); NET.dead = false; await T.go(4000); S = []; D().line({t: 'tick'}); await T.go(500); answer(9, 0, %d, true); await T.go(4000); await stay(12000);
      var mid = S.splice(0), ran = CTX.played.map(function(x){ return x[0]; }); NET.dead = true; D().drop(); await T.go(10000); out([mid, ran, S]);""" % sec)
    assert got == [[], [".cut", "a0"], ["rest", ".cut"]]


# `put(초)` 는 말하면서(조각을 올리면서) 흐르는 시간이다. 내려받기는 멀쩡하다
_PUT = "async function put(sec){ for(var i = 0; i < sec; i++){ MIC.on.piece(new Uint8Array(3)); D().line({t: 'tick'}); await T.go(1000); } } "


def test_stalled_uploads_are_told_too():
    got = _app(_PUT + "await held(); NET.up = 502; await put(4); var early = [st().s, S.slice()]; await put(20); var mid = [st().s, S.splice(0)]; NET.up = 200; await put(6); out([early, mid, st().s, S]);")
    assert got == [["listen", []], ["relink", ["rest", ".cut"]], "listen", ["link", ".back"]]
    got = _app(_PUT + "await held(); NET.up = 502; await put(10); NET.dead = true; D().drop(); await T.go(10000); NET.dead = false; NET.up = 502; await T.go(4000); await put(5); var mid = S.splice(0); NET.up = 200; await put(6); out([mid, S]);")
    assert got == [["rest", ".cut"], ["link", ".back"]], "두 쪽이 다 돌아와야 이어진 것이다"
    got = _run(_PUT + "var w = await up(), n = CTX.tones; NET.up = 502; await put(10); var s = w.wdCall.state().s; NET.up = 200; await put(6); out([s, CTX.tones - n]);")
    assert got == ["relink", 0], "앱이 안 쥔 통화는 지금처럼 조용하다"


def test_a_send_touch_during_stalled_uploads_does_not_say_it_listens():
    got = _app(_PUT + "await held({touch: 'send'}); L({t: 'voice', on: true}); NET.up = 502; await put(10); S = []; tell('tap', {open: false}); await T.go(0); out([st().s, S, acts().indexOf('send')]);")
    assert got == ["relink", ["rest", ".cut"], -1]


def test_freed_while_uploads_are_stalled_does_not_say_it_is_back():
    got = _app(_PUT + "await held(); NET.up = 502; await put(4); tell('hold', {by: 'rec'}); await T.go(3000); S = []; tell('free', {by: 'rec'}); await T.go(0); out([st().s, S]);")
    assert got == ["relink", ["rest", ".cut"]]


def test_pieces_that_never_land_also_wait_two_minutes():
    run = """%s NET.up = 502; var t0 = T.now; for(var i = 0; i < 200 && w.wdCall.state().on; i++){ MIC.on.piece(new Uint8Array(3)); D().line({t: 'tick'}); await T.go(1000); } out([Math.round((T.now - t0) / 10000), w.wdCall.state().why]);"""
    assert _app(run % "var w = await held();") == [12, "2분 동안 다시 잇지 못했다"]
    assert _run(run % "var w = await up();") == [3, "내 말이 관제소에 닿지 않는다."]


def test_a_cut_line_during_a_hold_is_silent_and_back_is_said_once():
    got = _app("""await held(); tell('hold', {by: 'phone'}); await T.go(0); S = []; NET.dead = true; D().drop(); await T.go(10000); var mid = [st().s, st().hold, st().broke_at > 0, S.slice()]; NET.dead = false; await T.go(4000); D().line({t: 'tick'}); await T.go(0); mid.push(S.slice());
      tell('free', {by: 'phone'}); await T.go(0); out([mid, S]);""")
    assert got == [["paused", "phone", True, [], []], ["link", ".back"]]


def test_freed_while_the_line_is_still_cut_does_not_say_it_is_back():
    got = _app("""await held(); tell('hold', {by: 'phone'}); await T.go(0); S = []; NET.dead = true; D().drop(); await T.go(10000); tell('free', {by: 'phone'}); await T.go(0); var mid = [S.slice(), st().s, MIC.open]; NET.dead = false; await T.go(4000); D().line({t: 'tick'}); await T.go(3000); out([mid, S.slice(2), st().s]);""")
    assert got == [[["rest", ".cut"], "relink", 1], ["link", ".back"], "listen"]
    got = _app("""await held(); NET.dead = true; D().drop(); await T.go(10000); S = []; tell('hold', {by: 'phone'}); await T.go(3000); tell('free', {by: 'phone'}); await T.go(0); var mid = S.slice(); NET.dead = false; await T.go(4000); D().line({t: 'tick'}); await T.go(3000); out([mid, S.slice(mid.length)]);""")
    assert got == [["rest"], ["link", ".back"]], "이미 끊겼다고 했으면 또 말하지 않는다"


def test_a_line_that_stays_dead_through_a_hold_ends_the_call():
    got = _app("await held(); tell('hold', {by: 'phone'}); await T.go(0); S = []; NET.dead = true; D().drop(); await T.go(121000); out([st().on, S, sent('end').map(function(m){ return m.how; })]);")
    assert got == [False, [], ["lost"]]


def test_pieces_left_from_before_a_long_hold_do_not_end_the_call():
    got = _app("""await held(); NET.up = 502; MIC.on.piece(new Uint8Array(3)); await T.go(1000); tell('hold', {by: 'phone'}); await stay(300000); var mid = st().broke_at; tell('free', {by: 'phone'}); await T.go(0); MIC.on.piece(new Uint8Array(3)); await T.go(0); out([mid, st().on]);""")
    assert got == [0, True]


OLD, OUT = "화면이 오래돼 받지 않았다. 화면을 다시 연다", "로그인이 풀렸다. 화면을 다시 연다"


@pytest.mark.parametrize("end,text", [("L({t: 'end', why: 'restart', text: ''});", "관제소가 다시 켜졌다"), ("L({t: 'end', why: 'engine', text: '통화 엔진이 준비되지 않아요'});", "통화 엔진이 멎었다"),
                                      ("L({t: 'end', why: 'long', text: '한 시간이 되어 통화를 끝냈어요'});", "한 시간이 되어 끝났다"), ("L({t: 'end', why: 'closed', text: '이슈가 닫혀 통화를 끝냈어요'});", "이슈가 닫혀 통화를 끝냈어요"),
                                      ("MIC.fail = true; MIC.on.lost();", "마이크를 못 열었다"), ("NET.down = 403; D().drop();", OLD),
                                      ("NET.login = true; D().drop();", OUT)])
def test_lost_is_left_to_the_app(end, text):
    got = _app("await held(); %s await T.go(5000); out([st().on, S, sent('end'), sent('beat').length]);" % end)
    assert got == [False, [], [{"t": "end", "how": "lost", "text": text}], 0]


@pytest.mark.parametrize("end", ["W.wdCall.end();", "L({t: 'end', why: 'idle', text: 'x'});", "L({t: 'end', why: 'bye', text: 'x'});", "L({t: 'end', why: 'moved', text: 'x'});", "tell('do', {what: 'end'});"])
def test_an_end_i_know_of_is_three_same_notes(end):
    assert _app("await held(); %s await T.go(5000); out([st().on, S, sent('end')]);" % end) == [False, ["over"], [{"t": "end", "how": "over"}]]


def test_ending_in_the_middle_of_a_pick_is_still_heard():
    got = _app("await held(); W.wdCall.pick('phone'); await T.go(100); var was = CTX.all[0].state; W.wdCall.end(); await T.go(600); var mid = CTX.all[0].state; await T.go(3000); out([was, S, mid, CTX.all[0].state, MIC.open]);")
    assert got == ["suspended", ["over"], "running", "closed", 0]


def test_drop_is_not_answered():
    got = _app("await held(); tell('hold', {by: 'ear'}); await T.go(0); ACTS = []; tell('do', {what: 'drop', text: '이어폰이 2분 넘게 끊겨 있었다'}); await T.go(5000); var s = st(); out([s.on, s.err, s.why, S, sent('end'), acts(), MIC.open]);")
    assert got == [False, "lost", "이어폰이 2분 넘게 끊겨 있었다", [], [], ["end"], 0]


def test_no_timer_outlives_the_call():
    got = _app("""var r = []; for(var how of ["W.wdCall.end()", "tell('do', {what: 'drop', text: 'x'})", "W.fire('pagehide')"]){ STORE = {}; await held(); W.show('hidden'); tell('tap', {open: true}); await T.go(0); W.wdCall.pick('phone'); await T.go(100); eval(how); await T.go(1500);
      var n = b.sent.length; S = []; await T.go(300000); r.push([T.list.length, b.sent.length - n, S.length, MIC.open]); } out(r);""")
    assert got == [[0, 0, 0, 0]] * 3


def test_the_app_hears_a_beat_every_ten_seconds_and_a_face_only_when_it_changes():
    got = _app("""await held(); b.sent = []; await stay(30000); var beats = sent('beat').length, faces = sent('face').length; W.wdCall.mute(true); L({t: 'count', n_hand: 2}); L({t: 'state', s: 'think'}); L({t: 'wait', k: 'ask', what: '', jobs: 1, tone: ''}); await T.go(0); out([beats, faces, sent('face')]);""")
    assert got == [3, 0, [{"t": "face", "s": "on", "muted": True, "hand": 0}, {"t": "face", "s": "on", "muted": True, "hand": 2}, {"t": "face", "s": "mine", "muted": True, "hand": 2}]]


# ── 마이크 바꾸기 ──

def test_pick_naps_the_sound_and_tells_the_app():
    got = _app("""await held(); var c = CTX.all[0], nap = []; ['suspend', 'resume'].forEach(function(k){ c[k] = function(){ nap.push(k + MIC.open); return Ctx.prototype[k].call(c); }; }); W.wdCall.pick('phone'); await T.go(100); var mid = c.state; await T.go(900); var s = st();
      out([mid, nap, MIC.ats, s.mic, s.mic_no, T.now - s.mic_at < 1000, sent('pick'), S]);""")
    assert got == ["suspended", ["suspend0", "resume1"], ["ear", "phone"], "phone", 0, True, [{"t": "pick", "mic": "phone"}], ["link"]]
    assert _app("await held(); W.wdCall.pick('speaker'); await T.go(1000); out([st().mic, sent('pick'), sent('mic').pop(), S]);") == ["speaker", [], {"t": "mic", "at": "speaker"}, ["link"]]


@pytest.mark.parametrize("fail", ["MIC.fail = 'phone';", "MIC.as = function(at){ return at === 'phone' ? 'ear' : at; };"])
def test_pick_falls_back(fail):
    got = _app("await held(); %s W.wdCall.pick('phone'); await T.go(2000); var s = st(); tell('set', SET); await T.go(2000); out([s.mic, T.now - s.mic_no < 5000, MIC.open, sent('pick'), S, s.s, CTX.all[0].state, MIC.ats.length]);" % fail)
    assert got[:7] == ["ear", True, 1, [], [], "listen", "running"] and got[7] <= 3, "못 바꾼 것을 되풀이하지 않는다"


def test_a_failed_pick_goes_back_to_the_mic_it_had():
    got = _app("await held({mic: 'phone'}); MIC.as = function(at){ return at === 'speaker' ? 'ear' : at; }; W.wdCall.pick('speaker'); await T.go(3000); out([MIC.ats, st().mic, st().mic_no > 0, S, MIC.open]);")
    assert got == [["phone", "speaker", "phone"], "phone", True, [], 1]


def test_picking_the_place_in_use_only_tells_the_choice():
    got = _app("await held(); W.wdCall.pick('ear'); await T.go(1000); out([EV, MIC.ats.length, S, st().mic, T.now - st().mic_at]);")
    assert got == [["pick"], 1, [], "ear", 1000]


def test_the_apps_own_echo_of_a_pick_moves_nothing():
    got = _app("await held(); W.wdCall.pick('phone'); await T.go(1000); tell('set', Object.assign({}, SET, {alive: false})); tell('set', Object.assign({}, SET, {mic: 'phone'})); await T.go(1000); var n = MIC.ats.length; tell('set', SET); await T.go(1000); out([n, MIC.ats, st().mic]);")
    assert got == [2, ["ear", "phone", "ear"], "ear"], "앱 설정에서 바꾼 것은 통화 중에도 바로 바뀐다"


def test_a_new_earphone_takes_the_call_unless_the_speaker_was_picked():
    got = _app("await held({ear: '', mic: 'phone'}); tell('set', Object.assign({}, SET, {mic: 'phone'})); await T.go(1000); out([MIC.ats, st().mic, st().ear, S, sent('pick')]);")
    assert got == [["", "phone"], "phone", "Buds", ["link"], []]
    got = _app("await held(); W.wdCall.pick('speaker'); await T.go(1000); tell('set', Object.assign({}, SET, {ear: ''})); tell('set', SET); await T.go(1000); out([MIC.ats, st().mic]);")
    assert got == [["ear", "speaker"], "speaker"]
    assert _app("await held(); tell('hold', {by: 'ear'}); tell('set', Object.assign({}, SET, {ear: ''})); await T.go(1000); out([MIC.ats, MIC.open]);") == [["ear"], 0], "빠진 이어폰을 스피커로 잇지 않는다"


def test_an_earphone_that_comes_during_a_pick_is_looked_at_after_it():
    got = _app("await held({ear: ''}); MIC.gate = []; W.wdCall.pick('speaker'); await T.go(500); tell('set', SET); await T.go(0); MIC.gate.forEach(function(f){ f(); }); await T.go(1000); out([st().mic, MIC.open]);")
    assert got == ["speaker", 1]
    got = _app("await held(); MIC.gate = []; W.wdCall.pick('phone'); await T.go(500); tell('set', Object.assign({}, SET, {ear: 'Other'})); await T.go(500); MIC.gate.forEach(function(f){ f(); }); MIC.gate = null; await T.go(1000); out([st().mic, MIC.open, MIC.ats, sent('pick').length]);")
    assert got == ["phone", 1, ["ear", "phone"], 1]


@pytest.mark.parametrize("press", ["W.wdCall.pick('speaker');", "tell('do', {what: 'speaker'});"])
def test_speaker_clears_the_lost_earphone(press):
    got = _app("await held(); tell('hold', {by: 'ear'}); tell('set', Object.assign({}, SET, {ear: ''})); await T.go(0); %s await T.go(0); tell('free', {by: 'ear'}); await T.go(1000); out([MIC.ats, st().mic, st().hold, S, sent('pick')]);" % press)
    assert got == [["ear", "speaker"], "speaker", "", ["link", ".back"], []]
    got = _app("await held(); tell('hold', {by: 'ear'}); tell('hold', {by: 'phone'}); await T.go(0); %s await T.go(0); var mid = [st().hold, MIC.open]; tell('free', {by: 'ear'}); tell('free', {by: 'phone'}); await T.go(1000); out([mid, MIC.ats, st().mic]);" % press)
    assert got == [["phone", 0], ["ear", "speaker"], "speaker"]


def test_a_hold_in_the_middle_of_a_pick_wakes_the_sound_and_the_pick_stands():
    got = _app("await held(); W.wdCall.pick('phone'); await T.go(100); tell('hold', {by: 'rec'}); await T.go(1000); var mid = [CTX.all[0].state, MIC.open, S.slice(), sent('quiet').length]; tell('free', {by: 'rec'}); await T.go(0); out([mid, st().mic, sent('pick'), S.slice(1)]);")
    assert got == [["running", 0, ["rest"], 1], "phone", [{"t": "pick", "mic": "phone"}], ["link", ".back"]]


def test_pick_is_nothing_to_a_plain_call():
    assert _run("var w = await up(); w.wdCall.pick('speaker'); await T.go(1000); out([MIC.ats, w.wdCall.state().mic]);") == [[""], ""]


# ── 새로 고침, 아이디어 통화, 앱이 거는 것 ──

_AGAIN = "await held(%s); %s await T.go(0); W.fire('pagehide'); var gone = b.sent.slice(-1)[0].t; EV = []; S = []; ACTS = []; W = page(); tell('set', SET); await T.go(0); "      # 앱은 `hi` 에 `set` 을 먼저 답하고 `up` 은 그 뒤다


def test_reload_asks_again():
    got = _app(_AGAIN % ("", "") + "var first = b.sent[1], wait = MIC.ats.length; await T.go(0); up(); await T.go(0); D().line({t: 'tick'}); await T.go(1000); var s = st(); out([gone, first, wait, s.app, s.s, MIC.open, S, acts(), CTX.all[1].state, sent('face')]);")
    assert got[0] != "end"
    assert got[1] == {"t": "ask", "again": True, "kind": "issue", "iid": 20871, "who": "아르고", "title": "#20871", "path": "/w/issues/20871/talk"}
    assert got[2:9] == [1, True, "listen", 1, [], ["unmute"], "running"]
    assert got[9] == [{"t": "face", "s": "on", "muted": False, "hand": 0}], "앱은 옛 문서의 얼굴을 쥐고 있다 — 처음 값과 같아도 한 번 보낸다"


def test_reload_keeps_the_speaker_and_waits_two_minutes():
    got = _app(_AGAIN % ("", "W.wdCall.pick('speaker'); await T.go(1000);") + "NET.dead = true; await T.go(0); up(); await T.go(100000); out([st().s, st().mic, MIC.ats.slice(-1)]);")
    assert got == ["relink", "speaker", ["speaker"]]


def test_reload_while_held_stays_held_without_a_sound():
    got = _app(_AGAIN % ("", "tell('hold', {by: 'phone'});") + """answer(9, 0, 3, true); await T.go(0); up(); tell('hold', {by: 'phone'}); await T.go(1000); var mid = [st().s, st().hold, MIC.open, S.slice(), CTX.played.length]; tell('free', {by: 'phone'}); await T.go(3000);
      tell('hold', {by: 'phone'}); await T.go(0); out([mid, S, CTX.played.map(function(x){ return x[0]; }).slice(0, 2)]);""")
    assert got == [["paused", "phone", 0, [], 0], ["link", ".back", "rest"], [".back", "a0"]]


def test_a_reload_opens_no_mic_and_says_nothing_before_the_app_answers():
    """`set` 을 듣고 자리를 옮기려다 녹음 중인 마이크를 열었다(리뷰가 찾음)."""
    for more in ("", "W.wdCall.pick('phone'); await T.go(1000);"):
        got = _app(_AGAIN % ("", more + "tell('hold', {by: 'rec'});") + "await T.go(2000); var mid = [EV.slice(), S.slice(), CTX.all[1].state]; up(); tell('hold', {by: 'rec'}); await T.go(2000); out([mid, MIC.open, S]);")
        assert got == [[["hi", "ask"], [], "running"], 0, []]
    got = _app(_AGAIN % ("", "") + "await T.go(2000); up(); await T.go(2000); out([EV, S]);")
    assert got == [["hi", "ask", "open", "mic:ear"], []]


def test_reload_that_the_app_no_longer_holds_is_a_plain_call():
    got = _app(_AGAIN % ("", "") + "await T.go(0); tell('no', {why: 'busy'}); await T.go(0); D().line({t: 'tick'}); await T.go(1000); var a = [st().app, st().s, MIC.open, MIC.ats.slice(-1)]; W.show('hidden'); await T.go(0); out([a, st().s]);")
    assert got == [[False, "listen", 1, [""]], "paused"]
    got = _app(_AGAIN % ("", "") + "await T.go(0); tell('no', {why: 'rec'}); await T.go(0); out([st().on, st().err, st().why, MIC.open, acts(), sent('end')]);")
    assert got == [False, "hold", "녹음 중이라 걸 수 없다", 0, ["end"], []]


def test_idea_call_is_held_too():
    idea = """NET.start = function(o){ NET.body = o; return {call: 'c1', idea: true}; }; W = page(); W.wdCall.start(0, '아이디어 통화', false, {idea: true, cue: '%s'}); await T.go(0); var ask = b.sent[1]; up(); await T.go(0); L({t: 'state', s: 'quiet'}); await T.go(0); S = []; EV = [];"""
    got = _app(idea % "every" + "await T.go(3000); W.show('hidden'); await stay(118000); out([ask.kind, ask.title, ask.path, NET.body.app, st().s, S]);")
    assert got == ["idea", "아이디어 통화", "/w/thoughts/call", True, "quiet", ["tick"] * 7], "제 「똑」을 내니 1분 것을 또 내지 않는다"
    assert _app(idea % "off" + "W.show('hidden'); await stay(64000); out(S);") == ["tick", "tick"]
    got = _app(idea % "every" + """W.wdCall.end(); await T.go(0); var a = [sent('face').slice(-1)[0].s, sent('end').length, MIC.open]; L({t: 'park', left_ms: 10000, how: 'tidy'}); await T.go(1000); tell('hold', {by: 'phone'}); tell('free', {by: 'phone'}); await T.go(0); a.push(st().s, MIC.open);
      await T.go(9000); S = []; L({t: 'end', why: 'user', text: '', idea: 'r1'}); await T.go(0); out([a, sent('end'), S]);""")
    assert got == [["ending", 0, 0, "park", 0], [{"t": "end", "how": "over"}], ["over"]]


def test_an_idea_call_taken_back_during_a_hold_waits_for_it():
    got = _app("""NET.start = function(o){ return {call: 'c1', idea: true}; }; W = page(); W.wdCall.start(0, '아이디어 통화', false, {idea: true}); await T.go(0); up(); await T.go(0); L({t: 'state', s: 'quiet'}); W.wdCall.end(); await T.go(0); L({t: 'park', left_ms: 10000, how: 'tidy'}); await T.go(0);
      tell('hold', {by: 'phone'}); await T.go(0); S = []; W.wdCall.act('back'); await T.go(0); L({t: 'unpark'}); await T.go(0); var mid = [st().s, MIC.open]; tell('free', {by: 'phone'}); await T.go(0); var soon = S.slice(); await T.go(2000); out([mid, st().s, MIC.open, soon, S.slice(soon.length)]);""")
    assert got == [["paused", 0], "quiet", 1, ["link", ".back"], ["tick"]], "「똑」은 하던 말이 끝난 뒤에 낸다"


def test_what_is_said_after_a_hold_ends_in_the_ten_seconds_is_heard():
    got = _app("""NET.start = function(o){ return {call: 'c1', idea: true}; }; W = page(); W.wdCall.start(0, '아이디어 통화', false, {idea: true}); await T.go(0); up(); await T.go(0); L({t: 'state', s: 'quiet'}); W.wdCall.end(); await T.go(0); L({t: 'park', left_ms: 10000, how: 'tidy'}); await T.go(0);
      tell('hold', {by: 'phone'}); tell('hold', {by: 'rec'}); answer(9, 0, 1, true); await T.go(0); tell('free', {by: 'phone'}); await T.go(100); var mid = CTX.played.length; tell('free', {by: 'rec'}); await T.go(100); out([mid, CTX.played.map(function(x){ return x[0]; }), MIC.open]);""")
    assert got == [0, ["a0"], 0]
    got = _app("""NET.start = function(o){ return {call: 'c1', idea: true}; }; W = page(); W.wdCall.start(0, '아이디어 통화', false, {idea: true}); await T.go(0); up(); await T.go(0); L({t: 'state', s: 'quiet'}); tell('hold', {by: 'phone'}); await T.go(0); W.wdCall.end(); await T.go(0);
      L({t: 'park', left_ms: 10000, how: 'tidy'}); tell('free', {by: 'phone'}); answer(9, 0, 1, true); await T.go(100); out([CTX.played.map(function(x){ return x[0]; }), MIC.open]);""")
    assert got == [["a0"], 0]


def test_a_hold_in_the_ending_stops_the_clock_that_would_let_the_queue_go():
    """끝내는 중에 온 멎음은 줄을 세워 둔다. 길을 기다리던 시계가 남아 줄을 풀지 않는다."""
    got = _app("""NET.start = function(o){ return {call: 'c1', idea: true}; }; W = page(); W.wdCall.start(0, '아이디어 통화', false, {idea: true}); await T.go(0); up(); await T.go(0); L({t: 'state', s: 'quiet'}); tell('tap', {open: true}); await T.go(0);
      W.wdCall.end(); tell('hold', {by: 'phone'}); L({t: 'park', left_ms: 10000, how: 'tidy'}); answer(9, 0, 1, true); await T.go(4000); var mid = CTX.played.length; tell('free', {by: 'phone'}); await T.go(100); out([mid, CTX.played.map(function(x){ return x[0]; })]);""")
    assert got == [0, ["a0"]], "대답은 풀린 뒤에 난다"


def test_a_pressed_notification_is_handed_to_the_bar():
    assert _app("await held(); var n = []; tell('do', {what: 'open'}); W.wdCallBar = {open: function(p){ n.push(p === undefined ? '' : p); }}; tell('do', {what: 'open'}); tell('do', {what: 'open', path: '/issues/9#c1'}); await T.go(0); out([n, st().on]);") == [["", "/issues/9#c1"], True]


def test_the_address_of_a_pressed_notification_is_followed_after_the_call_ended_too():
    assert _app("await held(); var n = []; W.wdCallBar = {open: function(p){ n.push(p); }}; W.wdCall.end(); await T.go(0); tell('do', {what: 'open', path: '/issues/9'}); tell('do', {what: 'mute'}); out([n, st().on]);") == [["/issues/9"], False]


def test_it_says_while_the_app_is_being_asked():
    assert _app("W = page(); W.wdCall.start(20871, '#20871'); await T.go(0); var a = st().asking; up(); await T.go(0); out([a, st().asking, st().app]);") == [True, False, True]


def test_the_settings_the_app_sent_show_without_a_call():
    """걸기 전의 쪽은 앱이 설정을 보냈는지로 안내의 글을 고른다 — 쪽이 그려진 뒤에 와도 듣개가 안다."""
    got = _app("""W = page(); var seen = []; W.wdCall.on(function(s){ seen.push(s.appset); }); var a = st().appset; tell('set', SET); out([a, st().appset, st().on, seen]);""")
    assert got == [False, True, False, [True]]


def test_dial_presses_the_call_button_of_the_page():
    got = _app("""W = page(); tell('dial'); var n = 0, find = W.document.querySelector; W.document.querySelector = function(q){ return q === '#sessionchat' ? {tkCall: {toggle: function(){ n++; W.wdCall.start(20871); }}} : find(q); }; tell('dial'); tell('dial'); await T.go(0); out([n, sent('ask').length]);""")
    assert got == [1, 1], "이미 통화 중이면 끝내 버리므로 안 누른다"
