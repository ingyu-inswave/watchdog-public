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
  linearRampToValueAtTime: function(v, t){ this.log.push(['ramp', v, +(t - CTX.t0).toFixed(3)]); this.value = v; }};
var CTX = {t0: 0, played: [], tones: 0, all: []};
function Ctx(){ this.state = 'running'; this.destination = {}; this.gains = []; CTX.all.push(this); }
Ctx.prototype = {
  get currentTime(){ return (T.now - 1e12) / 1000; },
  resume: function(){ this.state = Ctx.stuck ? 'suspended' : 'running'; return Promise.resolve(); },
  suspend: function(){ this.state = 'suspended'; return Promise.resolve(); }, close: function(){ this.state = 'closed'; return Promise.resolve(); },
  createGain: function(){ var g = {gain: new Param(1), connect: function(){}, disconnect: function(){}}; this.gains.push(g); return g; },
  createOscillator: function(){ CTX.tones++; return {frequency: {}, connect: function(){}, start: function(){}, stop: function(){}}; },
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
var MIC = {open: 0, fail: false, mutes: []};
function load(w, real){
  new Function('window', 'document', 'sessionStorage', AUDIO)(w, w.document, sessionStorage);
  if(!real){
    w.WDCallAudio.can = function(){ return true; };
    w.WDCallAudio.context = function(){ return new Ctx(); };
    w.WDCallAudio.mic = function(c, on){ if(MIC.fail) return Promise.reject(new Error('no')); MIC.open++; MIC.on = on;
      return Promise.resolve({mute: function(b){ MIC.mutes.push(b); return Promise.resolve(); }, close: function(){ MIC.open--; },
        flush: function(){ if(MIC.rest){ var u = MIC.rest; MIC.rest = null; on.piece(u); } return Promise.resolve(); }}); };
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
    js = ("var AUDIO = " + json.dumps(ui.CALLAUDIO_JS) + ", CALL = " + json.dumps(ui.CALL_JS) + ";\n" + _HEAD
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


def test_a_handed_line_carries_when_and_what_became_of_it():
    got = _run("""var w = await up(); D().line({n: 1, t: 'hear', line: 3, text: '고쳐 줘', done: true}); D().line({n: 2, t: 'hand', line: 3, s: 'hold', due_ms: 5000}); await T.go(1);
        var a = w.wdCall.state().lines[0]; D().line({n: 3, t: 'hand', line: 3, s: 'sent', mid: 77}); await T.go(1); var b = w.wdCall.state().lines[0]; out([a.hand, a.due - T.now > 4900, b.hand, b.due, b.mid]);""")
    assert got == ["hold", True, "sent", 0, 77]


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
