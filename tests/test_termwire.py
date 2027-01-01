"""터미널 창의 선(`web/termwire.js` 의 `connect`, 이슈 #20898) — node 에서 가짜 콘솔과 가짜 시계로 잰다. 암호는 진짜다(같은 파일의 `pure`).

가짜 콘솔은 받은 것을 모두 적어 둔다. 시계는 시험이 민다(`tick`) — 몇 초 뒤에 무엇을 하나는 걸린 타이머를 읽어 견준다. 진짜 콘솔과 맞는지는
`tests/test_termdoor.py` 의 `test_browser_channel_meets_console` 이 잰다."""
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_HEAD = r"""
const real = {set: setTimeout, now: Date.now};
let clock = 1e12, ids = 0; const timers = new Map();
globalThis.setTimeout = (f, ms = 0) => { timers.set(++ids, {f, due: clock + ms, ms}); return ids; };
globalThis.setInterval = (f, ms) => { timers.set(++ids, {f, due: clock + ms, ms, every: ms}); return ids; };
globalThis.clearTimeout = globalThis.clearInterval = id => { timers.delete(id); };
Date.now = () => clock;
const has = ms => [...timers.values()].some(t => t.ms === ms && !t.every);
const settle = () => new Promise(ok => real.set(ok, 20));
async function until(f, what){ const stop = real.now() + 30000;
  for (;;) { const got = f(); if (got) return got;
    for (const [id, t] of timers) if (t.ms === 0) { timers.delete(id); t.f(); }
    if (real.now() > stop) throw new Error('안 왔다: ' + what + ' ' + JSON.stringify({log, timers: [...timers.values()].map(t => t.ms)})); await new Promise(ok => real.set(ok, 1)); } }
function tick(ms){ const end = clock + ms;
  for (;;) { const next = [...timers].filter(([, t]) => t.due <= end).sort((a, b) => a[1].due - b[1].due)[0];
    if (!next) break;
    const [id, t] = next; clock = Math.max(clock, t.due);
    if (t.every) t.due += t.every; else timers.delete(id);
    t.f(); }
  clock = end; }
const T = require(process.argv[1]), P = T.pure, enc = new TextEncoder(), dec = new TextDecoder();
const e = u => Buffer.from(u).toString('base64'), b = s => new Uint8Array(Buffer.from(s, 'base64'));
globalThis.document = {querySelector: () => ({getAttribute: () => 'tok'})};
let devKey, noDevice = false;
globalThis.indexedDB = {open(){ const rq = {};
  rq.result = {createObjectStore(){}, close(){}, transaction(){ const t = {objectStore: () => ({get(){ const q = {}; queueMicrotask(() => { q.result = noDevice ? undefined : {id: '1', key: devKey}; q.onsuccess(); queueMicrotask(() => t.oncomplete()); }); return q; }})}; return t; }};
  queueMicrotask(() => rq.onsuccess()); return rq; }};
// 가짜 콘솔 — S.dead 면 안 닿는다, S.code 면 open 이 그 코드, S.lose 만큼 답을 잃는다, S.mute 면 첫 글에 답이 없다
const S = {opens: 0, ups: [], downs: [], chans: [], dead: false, code: 0, said: {}, lose: 0, mute: false, seq: 0, at: 0, keep: 30, since: 5, acks: true};
const log = [];
async function push(c, body){ const num = ++c.sent; c.frames.push([num, await P.seal(c.down, num, enc.encode(c.id + '|down'), body)]); c.wake(); }
const sayTo = (c, m) => push(c, enc.encode('j' + JSON.stringify(m)));
function draw(c, at, text){ const d = enc.encode(text), u = new Uint8Array(9 + d.length); u[0] = 111; new DataView(u.buffer).setBigUint64(1, BigInt(at)); u.set(d, 9); return push(c, u); }
const reply = (status, body) => ({status, arrayBuffer: async () => (typeof body === 'string' ? enc.encode(body) : body).slice().buffer});
globalThis.fetch = async (url, o) => {
  if (o.headers['X-Watchdog-Token'] !== 'tok') throw new Error('토큰이 없다');
  if (url === '/term/open') S.opens++;
  if (S.dead) throw new TypeError('fetch failed');
  if (url === '/term/open') {
    if (S.code) return reply(S.code, JSON.stringify(S.said));
    const q = JSON.parse(o.body), p = await P.pair(), n = crypto.getRandomValues(new Uint8Array(32));
    const ks = await P.channelKeys(await p.shared(b(q.pub)), devKey, await P.transcript(b(q.pub), b(q.n), p.pub, n));
    const c = {id: 'c' + S.chans.length, up: ks[0], down: ks[1], sent: 0, got: 0, last: '', frames: [], waiting: [], gone: false};
    c.wake = () => c.waiting.splice(0).forEach(f => f());
    S.chans.push(c);
    return reply(200, JSON.stringify({ch: c.id, pub: e(p.pub), n: e(n)}));
  }
  const m = url.match(/^\/term\/(up|down)\/(c\d+)(?:\?after=(\d+))?$/), c = S.chans[+m[2].slice(1)];
  if (c.gone) return reply(c.gone === true ? 410 : c.gone, JSON.stringify({why: c.why || 'gone'}));
  if (m[1] === 'up') {
    const raw = e(o.body);
    S.ups.push(raw);
    if (raw !== c.last) {
      const [num, body] = await P.open(c.up, o.body, enc.encode(c.id + '|up'));
      if (num !== c.got + 1) throw new Error('번호가 틀렸다');
      c.got = num; c.last = raw;
      const q = JSON.parse(dec.decode(body));
      log.push(q);
      if (q.t === 'attach' && !S.mute) await sayTo(c, {t: 'on', pc: q.pc, host: 'h', since: S.since, fresh: !S.chans[1], seq: S.seq, at: S.at, keep: S.keep});
      if (q.t === 'key' && S.acks) { S.seq = q.n; await sayTo(c, {t: 'ack', n: q.n}); }
    }
    if (S.lose > 0) { S.lose--; throw new TypeError('답을 잃었다'); }
    return reply(200, '{}');
  }
  S.downs.push(+m[3]);
  for (;;) {
    if (o.signal.aborted) throw new DOMException('끊음', 'AbortError');
    if (c.gone) return reply(c.gone === true ? 410 : c.gone, JSON.stringify({why: c.why || 'gone'}));
    const fs = c.frames.filter(f => f[0] > +m[3]);
    if (fs.length) { const out = []; for (const [, f] of fs) { const h = new Uint8Array(4); new DataView(h.buffer).setUint32(0, f.length); out.push(h, f); } return reply(200, new Uint8Array(Buffer.concat(out))); }
    await new Promise(ok => { c.waiting.push(ok); o.signal.addEventListener('abort', ok); });
  }
};
const states = [], msgs = [], outs = [];
function start(opts){ const ch = T.connect({pc: 'here', size: [80, 24], ...opts});
  ch.on('state', s => states.push(s)).on('msg', m => msgs.push(m)).on('out', (at, d, cut) => outs.push([at, dec.decode(d), cut, d instanceof Uint8Array])); return ch; }
const cut = c => { c.gone = true; c.wake(); };
const keysOf = () => log.filter(m => m.t === 'key').map(m => [m.n, m.d]);
const on = (ch, n = 1) => until(() => states.filter(s => s === 'on').length >= n && ch.state() === 'on', 'on');
const attaches = () => log.filter(m => m.t === 'attach');
"""


def node(body):
    """`body` 는 async 함수의 몸 — 돌려준 것을 준다."""
    exe = shutil.which("node")
    if not exe:
        pytest.skip("node 없음 — termwire.js 의 채널을 건너뛴다")
    code = _HEAD + """(async () => {
  devKey = await crypto.subtle.importKey('raw', new Uint8Array(32).fill(9), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  const got = await (async () => {""" + body + """})();
  process.stdout.write(JSON.stringify(got), () => process.exit(0));
})().catch(err => { console.error(err); process.exit(1); });"""
    p = subprocess.run([exe, "-e", code, os.path.join(ROOT, "web", "termwire.js")], capture_output=True, text=True, timeout=90)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_opens_types_and_reads():
    got = node("""
      const ch = start({fresh: true}); const was = ch.state();
      ch.key('미리 '); ch.key('친 것');
      await on(ch);
      await until(() => keysOf().length, '글쇠');
      await draw(S.chans[0], 0, '안녕'); await draw(S.chans[0], 6, '!');
      await until(() => outs.length === 2, 'out');
      ch.size(100, 30); ch.touch(); await until(() => log.some(m => m.t === 'touch'), 'touch'); ch.end(); await until(() => log.some(m => m.t === 'end'), 'end');
      await sayTo(S.chans[0], {t: 'soon', left: 300}); await sayTo(S.chans[0], {t: 'end', why: 'user'});
      await until(() => ch.state() === 'stopped', 'stopped');
      ch.key('늦은 글쇠'); tick(600000); await settle();
      return {was, log, outs, states, msgs, opens: S.opens, left: timers.size};""")
    first = got["log"][0]
    assert got["was"] == "joining" and {k: first[k] for k in ("t", "pc", "new", "at", "cols", "rows", "again")} == {
        "t": "attach", "pc": "here", "new": True, "at": None, "cols": 80, "rows": 24, "again": False} and len(first["win"]) == 12
    assert [m for m in got["log"][1:]] == [{"t": "key", "n": 1, "d": "미리 친 것"}, {"t": "size", "cols": 100, "rows": 30}, {"t": "touch"}, {"t": "end"}]
    assert got["outs"] == [[0, "안녕", True, True], [6, "!", False, True]] and got["states"] == ["on", "stopped"]
    assert [m["t"] for m in got["msgs"]] == ["on", "echo", "soon", "soon", "end"] and got["opens"] == 1 and got["left"] == 0


def test_retry_sends_same_bytes():
    got = node("""
      const ch = start(); await on(ch);
      S.lose = 2; ch.key('a');
      await until(() => has(500), '0.5초 뒤'); ch.key('b'); ch.key('c'); tick(500);
      await until(() => has(1000), '1초 뒤'); tick(1000);
      await until(() => keysOf().length === 2, '다음 묶음');
      return {ups: S.ups, keys: keysOf(), states};""")
    assert got["keys"] == [[1, "a"], [2, "bc"]] and got["states"] == ["on"]
    assert got["ups"][1] == got["ups"][2] == got["ups"][3] and len(set(got["ups"])) == 3


def test_big_paste_is_cut_between_letters():
    got = node("""
      const ch = start(); await on(ch);
      ch.key('x'.repeat(16383) + '😀' + 'y'.repeat(20));
      await until(() => keysOf().length === 2, '두 묶음');
      return keysOf();""")
    assert [len(d) for _n, d in got] == [16383, 21] and got[1][1] == "😀" + "y" * 20


def test_keys_while_lost_are_dropped():
    got = node("""
      const ch = start(); await on(ch);
      cut(S.chans[0]); await until(() => ch.state() === 'lost', 'lost');
      ch.key('rm -rf '); ch.touch(); ch.end();
      tick(1000); await on(ch, 2);
      ch.key('ls'); await until(() => keysOf().length, '글쇠'); await settle();
      return {log, states};""")
    assert [m["t"] for m in got["log"]] == ["attach", "attach", "key"] and got["log"][2] == {"t": "key", "n": 1, "d": "ls"}
    assert got["states"] == ["on", "lost", "on"]
    assert [got["log"][i]["again"] for i in (0, 1)] == [False, True] and got["log"][0]["win"] == got["log"][1]["win"] and got["log"][1]["new"] is False


@pytest.mark.parametrize("seq, want", [(0, [[1, "p"], [1, "p"], [2, "q"]]), (1, [[1, "p"], [2, "q"]])], ids=["안 쳤으면 같은 번호로 다시", "쳤으면 버린다"])
def test_unanswered_batch_follows_the_holder(seq, want):
    got = node(f"""
      const ch = start(); await on(ch);
      S.acks = false; ch.key('p'); await until(() => keysOf().length === 1, '첫 묶음');
      cut(S.chans[0]); await until(() => ch.state() === 'lost', 'lost');
      S.acks = true; S.seq = {seq}; tick(1000); await on(ch, 2);
      ch.key('q'); await until(() => keysOf().some(k => k[1] === 'q'), '다음'); await settle();
      return keysOf();""")
    assert got == want


def test_several_unanswered_batches_resume_in_the_middle():
    got = node("""
      const ch = start(); await on(ch);
      S.acks = false; ch.key('p'); await until(() => keysOf().length === 1, '첫 묶음'); ch.key('q'); await until(() => keysOf().length === 2, '둘째 묶음');
      cut(S.chans[0]); await until(() => ch.state() === 'lost', 'lost');
      S.acks = true; S.seq = 1; tick(1000); await on(ch, 2);
      ch.key('r'); await until(() => keysOf().some(k => k[1] === 'r'), '다음'); await settle();
      return keysOf();""")
    assert got == [[1, "p"], [2, "q"], [2, "q"], [3, "r"]]


def test_keys_queued_behind_a_lost_answer_are_dropped():
    """답을 기다리는 동안 친 것도 끊긴 동안 친 것이다."""
    got = node("""
      const ch = start(); await on(ch);
      S.lose = 3; ch.key('p'); await until(() => has(500), '0.5초 뒤'); ch.key('q'); tick(500); await until(() => has(1000), '1초 뒤'); tick(1000);
      await until(() => ch.state() === 'lost', 'lost'); tick(1000); await on(ch, 2);
      ch.key('z'); await until(() => keysOf().some(k => k[1] === 'z'), '다음'); await settle();
      return keysOf();""")
    assert got == [[1, "p"], [2, "z"]]


def test_reconnect_waits_1_2_5_10_10():
    got = node("""
      S.keep = 1;
      const ch = start(); await on(ch);
      S.dead = true; cut(S.chans[0]); await until(() => ch.state() === 'lost', 'lost');
      const waits = [];
      while (ch.state() === 'lost') {
        const was = S.opens, t = await until(() => ch.state() !== 'lost' ? {} : [...timers.values()].find(t => [1000, 2000, 5000, 10000].includes(t.ms) && t.due > clock), '쉼');
        if (!t.ms) break;
        waits.push(t.ms); tick(t.ms);
        await until(() => S.opens > was, '다시 이음'); await settle();
      }
      const was = S.opens; tick(600000); await settle();
      return {waits, states, more: S.opens - was, left: timers.size};""")
    assert got["waits"] == [1000, 2000, 5000, 10000, 10000, 10000, 10000, 10000] and got["states"] == ["on", "lost", "stopped"]
    assert got["more"] == 0 and got["left"] == 0


def test_hidden_stops_listening_but_beats():
    got = node("""
      const ch = start(); await on(ch);
      await until(() => S.downs.length >= 2, '듣는 중');
      ch.hide(true); await settle();
      const was = S.downs.length;
      await draw(S.chans[0], 0, 'x');
      tick(60000); await until(() => log.filter(m => m.t === 'beat').length === 1, 'beat'); tick(60000); await until(() => log.filter(m => m.t === 'beat').length === 2, 'beat 둘');
      await settle();
      const hid = [S.downs.length - was, outs.length];
      ch.hide(false); await until(() => outs.length === 1, '다시 들음'); tick(60000); await settle();
      return {hid, beats: log.filter(m => m.t === 'beat').length, states};""")
    assert got == {"hid": [0, 0], "beats": 2, "states": ["on"]}


def test_hidden_window_still_joins_and_comes_back_at_once():
    got = node("""
      const ch = start(); ch.hide(true); await on(ch);
      cut(S.chans[0]); tick(60000); await until(() => ch.state() === 'lost', 'beat 가 410');
      const was = S.opens; ch.hide(false); await until(() => S.opens > was, '안 쉬고 이음'); await on(ch, 2);
      return states;""")
    assert got == ["on", "lost", "on"]


def test_gap_in_numbers_reconnects():
    got = node("""
      const ch = start(); await on(ch);
      await draw(S.chans[0], 0, 'ab'); await until(() => outs.length, 'out');
      S.chans[0].sent++; await draw(S.chans[0], 2, 'cd');
      await until(() => ch.state() === 'lost', 'lost');
      S.at = 9; tick(1000); await on(ch, 2);
      await draw(S.chans[1], 9, 'zz'); await until(() => outs.length === 2, 'out');
      return {at: attaches().map(m => m.at), outs: outs.map(o => o.slice(0, 3))};""")
    assert got == {"at": [None, 2], "outs": [[0, "ab", True], [9, "zz", True]]}


def test_new_connect_starts_from_a_clear_screen():
    """새로 부른 `connect` 는 앞 창이 그린 자리를 안 잇는다 — 그사이 셸이 바뀌었으면 두 셸의 글이 한 화면에 붙는다. 저절로 다시 잇는 것만 자리를 잇는다."""
    got = node("""
      S.at = 7; const ch = start({at: 7}); await on(ch);
      await draw(S.chans[0], 7, 'ab'); await draw(S.chans[0], 9, 'cd'); await until(() => outs.length === 2, 'out');
      cut(S.chans[0]); await until(() => ch.state() === 'lost', 'lost');
      S.at = 11; tick(1000); await on(ch, 2); await draw(S.chans[1], 11, 'ef'); await until(() => outs.length === 3, 'out');
      return {at: attaches().map(m => m.at), outs: outs.map(o => o.slice(0, 3))};""")
    assert got == {"at": [None, 11], "outs": [[7, "ab", True], [9, "cd", False], [11, "ef", False]]}


def test_every_on_takes_back_echo_and_soon():
    """지킴이는 막 붙은 창에 「되울림 켜짐, 닫기 예고 없음」에서 달라진 것만 말한다 — 앞 연결에서 들은 것이 화면에 남지 않게 채널이 거둔다."""
    got = node("""
      const ch = start(); ch.on('state', s => msgs.push({s})); await on(ch);
      await sayTo(S.chans[0], {t: 'echo', on: false}); await sayTo(S.chans[0], {t: 'soon', left: 300}); await until(() => msgs.length >= 3 && msgs.at(-1).left === 300, '예고');
      cut(S.chans[0]); await until(() => ch.state() === 'lost', 'lost'); tick(1000); await on(ch, 2);
      return msgs.map(m => m.t === 'on' ? {t: 'on'} : m);""")
    fresh = [{"t": "on"}, {"t": "echo", "on": True}, {"t": "soon", "left": None}, {"s": "on"}]
    assert got == fresh + [{"t": "echo", "on": False}, {"t": "soon", "left": 300}, {"s": "lost"}] + fresh


@pytest.mark.parametrize("how", ["S.chans[0].wake()", "ch.key('x')"], ids=["듣다가", "치다가"])
def test_domain_turned_off_midway_stops_the_window(how):
    """콘솔이 `up`·`down` 에서 403 `domain` 을 주면 그만둔다. 되풀이해 잇지 않는다."""
    got = node("""
      const ch = start(); await on(ch); await until(() => S.chans[0].waiting.length, '듣는 중');
      S.chans[0].gone = 403; S.chans[0].why = 'domain'; """ + how + """;
      await until(() => ch.state() !== 'on', '그만둠'); tick(600000); await settle();
      return {state: ch.state(), last: msgs.at(-1), opens: S.opens, left: timers.size};""")
    assert got == {"state": "stopped", "last": {"t": "fail", "why": "domain"}, "opens": 1, "left": 0}


def test_torn_frame_reconnects():
    got = node("""
      const ch = start(); await on(ch);
      S.chans[0].frames.push([S.chans[0].sent + 1, new Uint8Array(40)]); S.chans[0].wake();
      await until(() => ch.state() === 'lost', 'lost'); tick(1000); await on(ch, 2);
      return outs;""")
    assert got == []


@pytest.mark.parametrize("how", ["S.dead = true", "S.mute = true"], ids=["관제소가 안 닿음", "답이 없음"])
def test_first_join_gives_up_at_15s(how):
    got = node(how + """;
      const ch = start(); const t0 = clock; ch.key('x');
      while (ch.state() === 'joining') { await settle(); tick(500); }
      const at = clock - t0, was = S.opens; tick(600000); await settle();
      return {at, states, more: S.opens - was, left: timers.size};""")
    assert 15000 <= got["at"] <= 15500 and got["states"] == ["unreach"] and got["more"] == got["left"] == 0


@pytest.mark.parametrize("m, state", [({"t": "taken", "by": "폰"}, "stopped"), ({"t": "end", "why": "unreach"}, "unreach"), ({"t": "full", "pc": "a", "quiet": 9}, "stopped"),
                                      ({"t": "fail", "why": "pc"}, "stopped")])
def test_last_words_stop_for_good(m, state):
    got = node(f"""
      const ch = start(); await on(ch);
      await sayTo(S.chans[0], {json.dumps(m)}); await until(() => ch.state() !== 'on', '끝');
      tick(600000); await settle();
      return {{state: ch.state(), last: msgs.at(-1), opens: S.opens}};""")
    assert got == {"state": state, "last": m, "opens": 1}


@pytest.mark.parametrize("code, said, want", [(403, {"why": "device"}, {"t": "fail", "why": "device"}), (403, {"why": "domain"}, {"t": "fail", "why": "domain"}),
                                              (403, {"error": "토큰 불일치"}, {"t": "fail", "why": "token"}), (404, {}, {"t": "end", "why": "off"})])
def test_refusals_are_told_not_retried(code, said, want):
    got = node(f"""
      S.code = {code}; S.said = {json.dumps(said)};
      const ch = start(); await until(() => ch.state() === 'stopped', '그만둠');
      tick(600000); await settle(); return {{msgs, opens: S.opens}};""")
    assert got == {"msgs": [want], "opens": 1}


def test_no_device_and_off_midway():
    got = node("""
      noDevice = true; const a = start(); await until(() => a.state() === 'stopped', '허락 전');
      noDevice = false; const c = start(); await on(c);
      S.chans[0].gone = 404; S.chans[0].wake(); await until(() => c.state() === 'stopped', '꺼짐');
      return {msgs: msgs.filter(m => m.t === 'fail' || m.t === 'end'), opens: S.opens};""")
    assert got == {"msgs": [{"t": "fail", "why": "device"}, {"t": "end", "why": "off"}], "opens": 1}


def test_close_is_quiet_and_final():
    got = node("""
      const ch = start(); await on(ch);
      ch.close(); await draw(S.chans[0], 0, 'x'); ch.key('y'); tick(600000); await settle();
      return {states, outs, keys: keysOf(), opens: S.opens, left: timers.size};""")
    assert got == {"states": ["on"], "outs": [], "keys": [], "opens": 1, "left": 0}
