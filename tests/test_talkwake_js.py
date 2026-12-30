"""web/talkwake.js — 대화 면을 보는 동안 폰 화면 켜 두기(이슈 #20125). node 가짜 DOM 과 가짜 `navigator.wakeLock` 으로 잡고 푸는 때, 칸이
말하는 상태, 기기 기억을 잰다. 실제 브라우저에서 화면을 옮겨 다니며 재는 것은 `tests/live/talk-wake.mjs` 다."""
import json

import ui
from test_sessionchat_js import _node

# 잠금 장부 `env.locks`(청할 때마다 하나, `held` 로 지금 쥔 수를 센다). `env.mode` 는 다음 청의 답 — ok · deny · wait(`env.settle()` 이 푼다)
_ENV = r"""
var flush = function(){ return new Promise(function(r){ setImmediate(r); }); };
function Bus(){ this.l = {}; }
Bus.prototype.addEventListener = function(t, f){ (this.l[t] = this.l[t] || []).push(f); };
Bus.prototype.fire = function(t, e){ (this.l[t] || []).slice().forEach(function(f){ f(e || {}); }); };
var env = {locks: [], calls: 0, mode: 'ok', waits: [], store: {}, broken: false};
function Lock(){ Bus.call(this); this.released = false; env.locks.push(this); }
Lock.prototype = Object.create(Bus.prototype);
Lock.prototype.release = function(){ if (!this.released) { this.released = true; this.fire('release'); } return Promise.resolve(); };
function held(){ return env.locks.filter(function(l){ return !l.released; }).length; }
var note = {textContent: ''};
var tile = new Bus();
tile.attrs = {}; tile.hidden = true;
tile.querySelector = function(){ return note; };
tile.setAttribute = function(k, v){ this.attrs[k] = v; };
tile.contains = function(x){ return x === tile; };
var root = {classList: {contains: function(c){ return c === 'talk'; }}, querySelector: function(){ return tile; }};
var doc = new Bus(); doc.visibilityState = 'visible'; doc.getElementById = function(){ return root; };
var mq = new Bus(); mq.matches = true;
var win = new Bus(); win.matchMedia = function(q){ env.query = q; return mq; };
var ls = {getItem: function(k){ if (env.broken) throw new Error('x'); return k in env.store ? env.store[k] : null; },
          setItem: function(k, v){ if (env.broken) throw new Error('x'); env.store[k] = v; }};
var nav = {wakeLock: {request: function(t){
  env.calls++; env.type = t;
  if (env.mode === 'deny') return Promise.reject(new Error('NotAllowedError'));
  if (env.mode === 'wait') return new Promise(function(ok){ env.waits.push(function(){ ok(new Lock()); }); });
  return Promise.resolve(new Lock());
}}};
function st(){ return [held(), note.textContent, tile.attrs['aria-checked'], tile.hidden]; }
/* 누름은 칸에서 문서로 올라간다 */
function tap(x){ if (x === tile) tile.fire('click', {target: tile}); doc.fire('click', {target: x || {}}); return flush(); }
function vis(v){ doc.visibilityState = v; doc.fire('visibilitychange'); return flush(); }
function boot(){
  (new Function('window', 'document', 'navigator', 'localStorage', SRC))(win, doc, nav, ls);
  return flush();
}
"""


def _run(body):
    return _node("var SRC = " + json.dumps(ui.TALKWAKE_JS) + ";\n" + _ENV + "(async function(){ var out = [];\n" + body
                 + "\nconsole.log(JSON.stringify(out)); })().catch(function(e){ console.error(e); process.exit(1); });")


ON, OFF, NO = [1, "켜짐", "true", False], [0, "꺼짐", "false", False], [0, "기기가 막음", "false", False]


def test_default_on_and_the_tile_toggles_and_remembers():
    r = _run("await boot(); out.push(st(), env.type); await tap(tile); out.push(st(), env.store['talk:wake']);"
             "await tap(tile); out.push(st(), env.store['talk:wake'], env.calls);")
    assert r == [ON, "screen", OFF, "0", ON, "1", 2]


def test_saved_off_asks_nothing():
    assert _run("env.store['talk:wake'] = '0'; await boot(); await tap(null); out.push(st(), env.calls);") == [OFF, 0]


def test_takes_again_when_visible_and_lets_go_when_leaving():
    """앱을 내리면 풀리고 돌아오면 다시 잡는다. 떠나면(뒤로 가기 캐시) 풀고 되살아나면 다시 잡는다 — 되살아날 때 visibilitychange 가
    pageshow 보다 먼저 와도 하나만 쥔다."""
    r = _run("await boot(); await env.locks[0].release(); doc.visibilityState = 'hidden'; await vis('hidden'); out.push(held());"
             "await vis('visible'); out.push(st());"
             "win.fire('pagehide'); await vis('hidden'); out.push(held());"
             "await vis('visible'); out.push(held()); win.fire('pageshow'); await flush(); out.push(st(), env.calls);")
    assert r == [0, ON, 0, 0, ON, 3]


def test_refused_says_so_and_the_next_tap_asks_once():
    """거절되면 켜짐이라고 하지 않는다. 스스로 되풀이해 청하지 않고 누를 때마다 한 번 청한다. 막힌 채 칸을 누르면 끈다."""
    r = _run("env.mode = 'deny'; await boot(); await flush(); out.push(st(), env.calls); await tap(null); out.push(env.calls);"
             "env.mode = 'ok'; await tap(null); out.push(st(), env.calls); await tap(null); out.push(env.calls);")
    assert r == [NO, 1, 2, ON, 3, 3]
    r = _run("env.mode = 'deny'; await boot(); await tap(tile); out.push(st(), env.store['talk:wake'], env.calls);"
             "await tap(null); out.push(env.calls);")
    assert r == [OFF, "0", 1, 1]


def test_taken_away_while_watching_says_so():
    assert _run("await boot(); env.locks[0].release(); await flush(); out.push(st(), env.calls);") == [NO, 1]


def test_turned_off_or_left_while_asking_keeps_nothing():
    r = _run("env.mode = 'wait'; await boot(); out.push(st()); await tap(tile); env.waits[0](); await flush(); await flush(); out.push(st(), env.calls);")
    assert r == [OFF, OFF, 1]
    r = _run("env.mode = 'wait'; await boot(); win.fire('pagehide'); win.fire('pageshow'); env.waits[0](); await flush(); await flush();"
             "out.push(st(), env.calls);")
    assert r == [ON, 1]


def test_unsupported_browser_says_so():
    r = _run("delete nav.wakeLock; await boot(); await tap(tile); out.push(st(), tile.attrs['aria-disabled'], env.store);")
    assert r == [[0, "지원 안 함", "false", False], "true", {}]


def test_desktop_hides_the_tile_and_asks_nothing():
    """좁은 데스크톱 창도 서랍은 서지만 칸은 숨고 잡지 않는다 — 컴퓨터 화면 잠금을 막지 않는다."""
    r = _run("mq.matches = false; await boot(); out.push(tile.hidden, env.calls, env.query); mq.matches = true; mq.fire('change'); await flush();"
             "out.push(st());")
    assert r == [True, 0, "(max-width:1179px) and (pointer:coarse)", ON]


def test_other_window_and_broken_storage():
    r = _run("await boot(); env.store['talk:wake'] = '0'; win.fire('storage', {key: 'talk:wake'}); await flush(); out.push(st());")
    assert r == [OFF]
    assert _run("env.broken = true; await boot(); out.push(st()); await tap(tile); out.push(st()); await tap(tile); out.push(st());") == [ON, OFF, ON]


def test_hold_takes_it_even_when_turned_off_and_gives_back_the_saved_choice():
    """녹음 중 잡기(이슈 #20347) — 사람이 꺼 두었어도 잡고, 놓으면 꺼진 채로 돌아간다. 저장값은 그대로다. 켜 두었으면 놓아도 계속 쥔다."""
    r = _run("env.store['talk:wake'] = '0'; await boot(); root.tkWake.hold(true); await flush(); out.push(st()); root.tkWake.hold(true); await flush();"
             "root.tkWake.hold(false); await flush(); out.push(st(), env.store['talk:wake'], env.calls);")
    assert r == [ON, OFF, "0", 1]
    assert _run("await boot(); root.tkWake.hold(true); await flush(); root.tkWake.hold(false); await flush(); out.push(st(), env.calls);") == [ON, 1]
    # 청하는 동안 놓았다 — 늦게 온 잠금을 쥐지 않는다. 데스크톱은 잡지 않는다
    r = _run("env.store['talk:wake'] = '0'; env.mode = 'wait'; await boot(); root.tkWake.hold(true); root.tkWake.hold(false); env.waits[0](); await flush(); await flush(); out.push(st());")
    assert r == [OFF]
    assert _run("mq.matches = false; await boot(); root.tkWake.hold(true); await flush(); out.push(env.calls);") == [0]


def test_two_owners_hold_and_both_must_let_go():
    """음성 대화 안에서 녹음이 끝나도(이슈 #20349) 음성 대화가 잡은 것은 남는다. 이름이 없는 옛 부르기도 한 몫이고, 두 번 놓아도 남의 것은 안 풀린다."""
    r = _run("env.store['talk:wake'] = '0'; await boot(); var h = root.tkWake.hold; h(true, 'voice'); h(true, 'rec'); await flush(); out.push(st()); h(false, 'rec'); h(false, 'rec'); await flush(); out.push(st());"
             "h(true); h(false, 'voice'); await flush(); out.push(st()); h(false); await flush(); out.push(st(), env.calls);")
    assert r == [ON, ON, ON, OFF, 1]
    assert _run("env.store['talk:wake'] = '0'; await boot(); root.tkWake.hold(true, 'constructor'); await flush(); out.push(st());") == [ON]
