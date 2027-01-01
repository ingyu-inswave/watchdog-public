"""web/callaudio.js·web/call.js(이슈 #20871) — 통화의 소리 줄과 통화를 쥐는 맨 위 문서. 가짜 시계, 가짜 망, 가짜 소리 장치로 node 에서 돌린다.
진짜 마이크와 소리는 브라우저에서만 재진다 — 그 몫은 라이브 하네스다. 싣는 자리(맨 위 문서 셋)와 `ui.call_on` 은 끝의 파이썬 시험이 잰다."""
import json
import shutil
import subprocess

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
var CTX = {t0: 0, played: [], tones: 0, all: [], notes: []};      /* `notes` 는 걸린 음 [높이, 시작, 멎는 때] */
function Ctx(){ this.state = 'running'; this.destination = {}; this.gains = []; CTX.all.push(this); }
Ctx.prototype = {
  get currentTime(){ return (T.now - 1e12) / 1000; },
  resume: function(){ this.state = Ctx.stuck ? 'suspended' : 'running'; return Promise.resolve(); },
  suspend: function(){ this.state = 'suspended'; return Promise.resolve(); }, close: function(){ this.state = 'closed'; return Promise.resolve(); },
  createGain: function(){ var g = {gain: new Param(1), connect: function(){}, disconnect: function(){}}; this.gains.push(g); return g; },
  createOscillator: function(){ CTX.tones++; var n = [0, 0, 0], o = {frequency: {}, connect: function(){}, start: function(at){ n[0] = o.frequency.value; n[1] = +at.toFixed(2); CTX.notes.push(n); }, stop: function(at){ n[2] = +at.toFixed(2); }}; return o; },
  /* 소리 글자는 「이름:초:푸는 데 드는 ms」 이고 「bad」 면 못 푼다 */
  decodeAudioData: function(b){ var s = Buffer.from(b).toString().split(':');
    return new Promise(function(ok, no){ setTimeout(function(){ s[0] === 'bad' ? no(new Error('x')) : ok({name: s[0], duration: +s[1]}); }, +s[2] || 0); }); },
  createBufferSource: function(){
    var me = {onended: null, connect: function(){}, start: function(at){ me.at = at; CTX.played.push([me.buffer.name, +at.toFixed(2)]);
        me.t = setTimeout(function(){ if(me.onended) me.onended(); }, (at + me.buffer.duration) * 1000 - (T.now - 1e12)); },
      stop: function(at){ CTX.played.push(['stop ' + me.buffer.name, at ? +at.toFixed(2) : 0]); clearTimeout(me.t); }};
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
var MIC = {open: 0, fail: false, mutes: []}, STUCK = false;      /* STUCK — 비우기가 영영 안 끝나는 기기 */
function load(w, real){
  new Function('window', WAIT)(w);
  new Function('window', 'document', 'sessionStorage', AUDIO)(w, w.document, sessionStorage);
  if(!real){
    w.WDCallAudio.can = function(){ return true; };
    w.WDCallAudio.context = function(){ return new Ctx(); };
    w.WDCallAudio.mic = function(c, on){ if(MIC.fail) return Promise.reject(new Error('no')); MIC.open++; MIC.on = on;
      return Promise.resolve({mute: function(b){ MIC.mutes.push(b); return Promise.resolve(); }, close: function(){ MIC.open--; },
        flush: function(){ if(MIC.rest){ var u = MIC.rest; MIC.rest = null; on.piece(u); } return STUCK ? new Promise(function(){}) : Promise.resolve(); }}); };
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
    if(k === 'start'){ var s = NET.start(JSON.parse(o.body)); return ok(reply(s.error ? 409 : 200, s)); }
    if(k === 'now') return ok(reply(200, NET.now));
    if(k === 'act'){ var a = JSON.parse(o.body); if(NET.stuck && NET.stuck === a.name) return; if(NET.act === 200) ACTS.push(a); return ok(reply(NET.act, {ok: true})); }
    if(k === 'up'){ UPS.push([+path.split('/')[2], T.now - 1e12]); return NET.hang ? NET.hang.push(function(){ ok(reply(200)); }) : ok(reply(NET.up)); }
    if(NET.down !== 200) return ok(reply(NET.down));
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
    js = ("var WAIT = " + json.dumps(ui.CALLWAIT_JS) + ", AUDIO = " + json.dumps(ui.CALLAUDIO_JS) + ", CALL = " + json.dumps(ui.CALL_JS) + ";\n" + _HEAD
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

_PLAYER = """var heard = [], busy = [], c = new Ctx(), p = load(Doc(), true).WDCallAudio.player(c, {heard: function(i){ heard.push(i.line + '.' + i.i); }, busy: function(b){ busy.push(b); }});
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


# ── 대기음 ─────────────────────────────────────────────────────────────────

_HOLD = """var c = new Ctx(), h = load(Doc(), true).WDCallAudio.holder(c); function live(){ var t = c.currentTime; return CTX.notes.filter(function(n){ return n[2] > t + .05; }).length; }
"""


def test_the_waiting_tone_repeats_its_measured_notes_and_is_scheduled_only_a_little_ahead():
    got = _run(_HOLD + "h.set('drop'); h.on(true); await T.go(0); var first = CTX.notes.slice(); await T.go(9000); out([first, CTX.notes.map(function(n){ return n.slice(0, 2); })]);")
    assert got[0] == [[784, 0.05, 0.57], [1175, 0.22, 0.94]], "처음에는 한 번 몫만 건다"
    assert got[1] == [[784, 0.05], [1175, 0.22], [784, 4.05], [1175, 4.22], [784, 8.05], [1175, 8.22]]
    got = _run("var H = load(Doc(), true).WDCallAudio.HOLDS; out(Object.keys(H).map(function(k){ return [k, H[k].every, H[k].notes.map(function(n){ return [n[1], n[4]]; })]; }));")
    assert got == [["ring", 4, [[1050, 0.045], [1100, 0.045]]], ["drop", 4, [[784, 0.11], [1175, 0.09]]], ["tick", 2.5, [[1250, 0.14], [1000, 0.14]]],
                   ["song", 6.4, [[f * 3, 0.05] for f in (262, 330, 392, 494, 440, 349, 294, 392)]]], "엔진이 사람 말로 안 잡는다고 잰 값이다"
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


def test_the_hum_before_a_late_answer_has_no_line_and_the_answer_follows_it():
    """「음,」은 글이 없는 소리다 — 들었다고 알리지 않고, 「말하는 중」도 아니고, 그동안 「멈춤」을 눌러도 다음 「음,」이 난다."""
    got = _run(_EAR + """L({t: 'state', s: 'think'}); L({t: 'hum', snd: snd('hm', .5)}); await T.go(100); var s = E()[0]; w.wdCall.act('stop'); await T.go(10);
        L({t: 'say', line: 9, i: 0, text: '가', snd: snd('a', 1), last: true}); await T.go(2000); L({t: 'hum', snd: snd('hm2', .5)}); await T.go(1000);
        out([s, CTX.played.map(function(x){ return x[0]; }), CTX.played[1][1] - CTX.played[0][1], ACTS.filter(function(x){ return x.name === 'heard'; }).map(function(x){ return x.line; })]);""")
    assert got[0] == "think" and got[1] == ["hm", "a", "hm2"] and got[2] == pytest.approx(0.5) and got[3] == [9]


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
