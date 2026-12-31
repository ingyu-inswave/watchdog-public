"""web/graphkit.js(이슈 #20806) — 이슈 그림 화면들이 함께 쓰는 바탕. 진짜 파일을 `web/feel.js`·`web/backlayer.js` 와 함께 node 로 돌린다.

가짜 시계 하나가 타이머, 프레임, `performance.now` 를 함께 움직이고, 가짜 `history` 는 진짜처럼 popstate 를 늦게 쏜다. 그림의 모습과 프레임
값은 여기서 재지 않는다(브라우저 몫). node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui

_ENV = r"""
const G0 = globalThis, set = (k, v) => Object.defineProperty(G0, k, {value: v, configurable: true, writable: true});
/* 시계 */
let clock = 1000, jobs = [], seq = 0;
set('setTimeout', (f, ms = 0, ...a) => { jobs.push({at: clock + (ms || 0), id: ++seq, f: () => f(...a)}); return seq; });
set('clearTimeout', id => { jobs = jobs.filter(j => j.id !== id); });
set('requestAnimationFrame', f => setTimeout(() => f(clock), 16));
set('cancelAnimationFrame', id => clearTimeout(id));
set('performance', {now: () => clock});
const micro = async () => { for (let i = 0; i < 20; i++) await null; };
async function advance(ms) {
  const end = clock + ms;
  await micro();
  for (;;) {
    const j = jobs.filter(j => j.at <= end).sort((a, b) => a.at - b.at || a.id - b.id)[0];
    if (!j) break;
    jobs = jobs.filter(x => x !== j); clock = Math.max(clock, j.at); j.f(); await micro();
  }
  clock = end;
}
/* 사건 — 창과 문서와 요소. 잡기 단계 → 거품 */
class Target {
  constructor() { this.on = []; }
  addEventListener(t, f, o) { this.on.push({t, f, cap: o === true || !!(o && o.capture)}); }
  removeEventListener(t, f) { this.on = this.on.filter(l => !(l.t === t && l.f === f)); }
}
const chain = n => { const out = []; for (let e = n; e; e = e.parent) out.push(e); if (n !== W) { if (!out.includes(D)) out.push(D); out.push(W); } return out; };
function fire(target, type, more = {}) {
  let halt = false, now = false;
  const e = {type, target, timeStamp: clock, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
    stopPropagation() { halt = true; }, stopImmediatePropagation() { halt = now = true; }, ...more};
  const path = chain(target), run = (n, cap) => { for (const l of [...n.on]) if (!now && l.t === type && (n === target || l.cap === cap)) l.f.call(n, e); };
  for (const n of [...path].reverse()) if (!halt && n !== target) run(n, true);
  if (!halt) run(target);
  for (const n of path) if (!halt && n !== target) run(n, false);
  return e;
}
/* 요소 */
const camel = s => s.replace(/-(\w)/g, (_, c) => c.toUpperCase());
class Element0 extends Target {
  constructor(tag) { super(); this.tag = tag; this.attrs = {}; this.children = []; this.style = {setProperty(name, value) { this[name] = value; }}; this.text = ''; this.parent = null; this.value = '';
    const cls = this.cls = new Set(); this.classList = {add: c => cls.add(c), remove: c => cls.delete(c), contains: c => cls.has(c),
      toggle: (c, on) => { (on ?? !cls.has(c)) ? cls.add(c) : cls.delete(c); }}; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'class') for (const c of String(v).split(' ')) this.cls.add(c); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; }
  hasAttribute(k) { return k in this.attrs; }
  toggleAttribute(k, on) { on ? this.attrs[k] = '' : delete this.attrs[k]; }
  get id() { return this.attrs.id || ''; }
  get hidden() { return 'hidden' in this.attrs; }
  set hidden(v) { this.toggleAttribute('hidden', !!v); }
  append(...l) { for (let c of l) { if (typeof c === 'string') { const t = new Element0('#text'); t.text = c; c = t; } if (c.parent) c.remove(); c.parent = this; this.children.push(c); } }
  prepend(c) { this.append(c); this.children.pop(); this.children.unshift(c); }
  replaceChildren(...l) { for (const c of this.children) c.parent = null; this.children = []; this.append(...l); }
  remove() { if (!this.parent) return; if (this.contains(D.activeElement)) D.activeElement = D.body; this.parent.children = this.parent.children.filter(c => c !== this); this.parent = null; }
  contains(n) { for (let e = n; e; e = e.parent) if (e === this) return true; return false; }
  get isConnected() { return D.documentElement.contains(this); }
  get textContent() { return this.text + this.children.map(c => c.textContent).join(''); }
  set textContent(v) { this.replaceChildren(); this.text = v; }
  walk() { return [this, ...this.children.flatMap(c => c.walk())]; }
  all(c) { return this.walk().filter(e => c[0] === '.' ? e.cls.has(c.slice(1)) : e.tag === c); }
  is(sel) { return sel.split(',').some(s => s[0] === '.' ? this.cls.has(s.slice(1)) : s === this.tag); }
  closest(sel) { for (let e = this; e; e = e.parent) if (e.is && e.is(sel)) return e; return null; }
  getBoundingClientRect() { return {left: 0, top: 0, width: 400, height: 800}; }
  focus() { D.activeElement = this; } select() {} setPointerCapture() {} scrollIntoView() {}
  click() { fire(this, 'click'); }
  getContext() { return new Proxy({globalAlpha: 1}, {get: (o, k) => k in o ? o[k] : () => ({data: [0, 0, 0, 255]}), set: (o, k, v) => { o[k] = v; return true; }}); }
  get offsetWidth() { return 320; } get offsetHeight() { return 200; } get scrollHeight() { return 100; } get clientHeight() { return 200; }
}
/* 창 */
const W = new Target(), D = new Target(), tokens = {bg: '#f6f7f9', 'gk-live': '#d06a00', accent: '#0b63ce', 'sel-bg': 'color-mix(in srgb, red 14%, white)'};
let phone = false, watchers = [];
D.documentElement = new Element0('html'); D.body = new Element0('body'); D.documentElement.append(D.body); D.activeElement = D.body;
D.createElement = t => new Element0(t); D.querySelector = () => null;
D.fonts = Object.assign(new Target(), {check: () => true});
set('window', W); set('document', D); W.document = D; W.innerHeight = 800; W.devicePixelRatio = 1;
W.visualViewport = null;
set('matchMedia', q => ({addEventListener() {}, get matches() { return q.includes('coarse') ? phone : false; }})); W.matchMedia = matchMedia;
set('navigator', {vibrate() {}});
set('getComputedStyle', e => ({getPropertyValue: k => tokens[k.slice(2)] || '', fontFamily: 'sans', get color() { return 'color(srgb 0.5 0.25 1)'; }})); W.getComputedStyle = getComputedStyle;
set('MutationObserver', class { constructor(f) { this.f = f; } observe(n, o) { watchers.push({n, o, f: this.f}); } });
const mutate = name => watchers.filter(w => w.o.attributeFilter.includes(name)).forEach(w => w.f());
set('ResizeObserver', class { observe() {} disconnect() {} });
W._kb0 = {takeEsc: e => e.key === 'Escape' && !e.defaultPrevented && !e.isComposing && (e.preventDefault(), true),
  giveBack(layer, opener, fallback) { const a = D.activeElement; if (a !== D.body && !(layer && layer.contains(a))) return; (opener && opener !== D.body && opener.isConnected ? opener : fallback)?.focus(); }};
/* 주소와 기록 */
const loc = {pathname: '/console/issues/7/around', search: '?a=1', hash: ''};
const place = url => { const m = /^([^?#]*)(\?[^#]*)?(#.*)?$/.exec(url); loc.pathname = m[1]; loc.search = m[2] || ''; loc.hash = m[3] || ''; };
const full = () => loc.pathname + loc.search + loc.hash;
const H = {es: [{url: '/before', state: null}, {url: full(), state: {keep: 5}}], i: 1,
  get state() { return H.es[H.i].state; },
  pushState(s, _, url) { H.es.length = H.i + 1; H.es.push({state: s, url: url || full()}); H.i++; place(H.es[H.i].url); },
  replaceState(s, _, url) { H.es[H.i] = {state: s, url: url || full()}; place(H.es[H.i].url); },
  go(n) { setTimeout(() => { const was = loc.hash; H.i += n; place(H.es[H.i].url); fire(W, 'popstate', {state: H.state}); if (loc.hash !== was) fire(W, 'hashchange'); }); }, back() { H.go(-1); }};
set('location', loc); set('history', H); W.location = loc; W.history = H;
const urls = () => H.es.slice(1, H.i + 1).map(e => e.url + (e.state && e.state.bk ? ' bk' + e.state.bk : ''));
"""

_TOOLS = r"""
const GK = window.GK, G = GK.G, K = window.esqFeel.K;
const N = (id, o = {}) => ({id, t: '이슈 ' + id, s: 'done', b: '2026-12-23T18:02:11', d: '2026-12-23T22:27:00', n: 3, hub: 0, end: '완료', up: null, all: 0, left: 0, kids: 0, items: 0, ...o});
const root = new Element0('div'); D.body.append(root);
const stage = (F, o = {}) => GK.Stage(F.host, {bounds: {x0: -1000, y0: -1000, x1: 1000, y1: 1000}, min: .1, max: 8, draw() {}, ...o});
const pt = (id, x, y, more) => ({pointerId: id, pointerType: 'touch', clientX: x, clientY: y, button: 0, ...more});
const key = (n, k, more) => fire(n, 'keydown', {key: k, ...more});
"""


def _run(body, pre=""):
    """body 는 async 함수 몸이고 `return` 한 값을 낸다. pre 는 바탕을 싣기 전에 돈다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — graphkit.js 동작 검사를 건너뛴다")
    js = "\n;\n".join([_ENV, pre, str(ui.FEEL_JS), str(ui.BACKLAYER_JS), str(ui.GRAPHKIT_JS), _TOOLS,
                       "(async function(){" + body + "})().then(v => { console.log(JSON.stringify(v ?? null)); process.exit(0); },"
                       " e => { console.error(e); process.exit(1); });"])
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


# ── 자료 ─────────────────────────────────────────────────────────────
def test_store_merges_by_number_and_newer_wins():
    got = _run("""G.put({nodes: [N(7), N(9, {t: '옛 제목', n: 1})]}); G.put({nodes: [N(9, {t: '새 제목', n: 4, up: [7, '이슈 7'], all: 6, left: 2, kids: 3, items: 1, hub: 1})]});
      return [G.has(7), G.has('9'), G.has(8), G.title(7), G.title(9), G.deg(9), G.up(9), G.up(7), [G.all(9), G.left(9), G.kids(9), G.items(9)], G.hub(9), G.hub(7)];""")
    assert got == [True, True, False, "이슈 7", "새 제목", 4, [7, "이슈 7"], None, [6, 2, 3, 1], True, False]


def test_state_words_follow_the_console_and_the_page_can_change_them():
    import tracker
    got = _run("""G.put({nodes: ['open', 'doing', 'hold', 'done'].map((s, i) => N(i + 1, {s}))}); const read = () => [1, 2, 3, 4].map(k => G.word(k));
      const a = read(), icons = [1, 2, 3, 4].map(k => G.icon(k).textContent); G.words = {open: '가', doing: '나', hold: '다', done: '라'}; return [a, read(), icons];""")
    assert got[0] == [tracker.STATE_LABEL[s] for s in ("open", "doing", "hold", "done")]
    assert got[1] == ["가", "나", "다", "라"] and len(set(got[2])) == 4


def test_times_are_local_and_open_issues_count_to_now():
    got = _run("""Date.now = () => new Date('2026-12-24T18:02:11').getTime(); G.put({nodes: [N(1), N(2, {s: 'doing', d: null})]});
      return [G.when(G.born(1)), G.when(null), G.span(1), G.span(2), G.done(2), G.ago(G.now - 3e4), G.ago(G.now - 3 * 864e5), G.len(5 * 6e4), G.len(0), G.born(1) === new Date(2026, 11, 23, 18, 2, 11).getTime()];""")
    assert got == ["12-23 18:02", "", "4시간", "1일", None, "방금", "3일 전", "5분", "1분", True]


# ── 색과 글자 크기 ───────────────────────────────────────────────────
def test_theme_change_repaints_once_and_unrelated_class_change_does_not():
    got = _run("""const F = GK.frame(root, {label: '그림'}); let drawn = 0, told = []; stage(F, {draw() { drawn++; }}); await advance(500); GK.onTheme(T => told.push(T.live));
      const a = drawn; D.documentElement.classList.add('bk-open'); mutate('class'); await advance(500); const b = drawn;
      tokens['gk-live'] = '#ffb454'; tokens.bg = '#0f1216'; mutate('data-theme'); await advance(500);
      return [a > 0, b === a, drawn > b, told, GK.theme().dark, watchers[0].o.attributeFilter.sort()];""")
    assert got == [True, True, True, ["#ffb454"], True, ["class", "data-scheme", "data-theme", "style"]]


def test_mixed_token_reaches_the_canvas_as_a_plain_colour():
    assert _run("return [GK.theme().selBg, GK.theme().live, GK.theme().accent];") == ["rgb(128,64,255)", "#d06a00", "#0b63ce"]


def test_uz_is_a_cached_number_dropped_by_the_observer():
    got = _run("const a = GK.uz(); tokens.uz = '1.286'; const b = GK.uz(); let n = 0; GK.onTheme(() => n++); mutate('style'); return [a, b, GK.uz(), n, GK.font(14, 600)];")
    assert got == [1, 1, 1.286, 1, "600 14px sans"]


def test_ramp_keeps_its_ends_and_lifts_the_dark_end_when_the_ground_swallows_it():
    got = _run("""const read = bg => { tokens.bg = bg; mutate('data-theme'); return [GK.ramp(0), GK.ramp(1)]; }; const light = [GK.ramp(0), GK.ramp(1)];
      return [light, read('#0f1216'), read('#2e3440')];""")
    assert got[0] == ["rgb(27,63,94)", "rgb(255,255,255)"] and got[1] == ["rgb(74,125,166)", "rgb(255,255,255)"]
    assert got[2][0] != "rgb(74,125,166)" and got[2][1] == "rgb(255,255,255)"


# ── 주소 ─────────────────────────────────────────────────────────────
def test_set_touches_only_the_hash_and_keeps_state_path_and_query():
    got = _run("""GK.state.set({c: [1.5, -2, 0.8], t: '7.9', o: null}); const a = [full(), H.state, H.es.length]; GK.state.set({t: null, o: 'p7'}); const v = GK.state.get(); GK.state.set({c: null, o: null});
      return [a, v, full(), H.state];""")
    assert got == [["/console/issues/7/around?a=1#c=1.5,-2,0.8&t=7.9", {"keep": 5}, 2], {"c": [1.5, -2, 0.8], "o": "p7"},
                   "/console/issues/7/around?a=1", {"keep": 5}]


def test_broken_camera_in_the_address_is_dropped():
    assert _run("const f = h => { loc.hash = h; return GK.state.get(); }; return [f('#c=1,2'), f('#c=1,x,3'), f('#c=1,2,0'), f('#c=1,2,3&feel=1'), f('#%&o=%zz')];") \
        == [{}, {}, {}, {"c": [1, 2, 3], "feel": "1"}, {"o": "%zz"}]


def test_on_fires_for_back_and_hand_edits_but_not_for_our_own_writes():
    got = _run("""const seen = []; GK.state.on(v => seen.push([full(), v])); GK.state.set({t: 'a'}); GK.state.push('/console/issues/9/around', {o: 'b'}, {around: 1});
      const pushed = [full(), H.state, H.es.length]; await advance(50); const quiet = seen.length; H.back(); await advance(50); const n = seen.length; loc.hash = '#t=z'; fire(W, 'hashchange'); return [pushed, quiet, n, seen];""")
    assert got[0] == ["/console/issues/9/around#o=b", {"around": 1}, 3]
    assert got[1:3] == [0, 1]
    assert got[3] == [["/console/issues/7/around?a=1#t=a", {"t": "a"}], ["/console/issues/7/around?a=1#t=z", {"t": "z"}]]


def test_forward_onto_the_card_entry_does_not_bring_old_values_back():
    got = _run("phone = true;" + _CARD + """const seen = []; GK.state.on(v => seen.push(v)); GK.state.set({o: 'a'}); GK.card(7, opt); GK.state.set({o: 'b'}); H.back(); await advance(50);
      GK.state.set({o: 'c'}); H.go(1); await advance(100); return [seen, GK.state.get(), urls(), GK.card.k];""")
    assert got == [[], {"o": "c"}, ["/console/issues/7/around?a=1#o=c"], -1]           # 카드 칸에 남은 옛 값(o=b)은 안 온다


def test_an_address_typed_by_hand_while_the_card_is_open_is_not_overwritten():
    """카드가 떠 있는 동안 적은 값은 카드 밑의 칸에 옮겨 적는다. 사람이 주소를 고쳐 생긴 칸은 그 칸이 아니다."""
    got = _run("phone = true;" + _CARD + """const seen = []; GK.state.set({o: 'a'}); GK.card(7, opt); GK.state.on(v => seen.push(v)); GK.state.set({o: 'b'});
      H.pushState(null, '', '/console/issues/7/around?a=1#o=typed'); fire(W, 'popstate', {state: null}); fire(W, 'hashchange'); await advance(50); return [seen, full()];""")
    assert got == [[{"o": "typed"}], "/console/issues/7/around?a=1#o=typed"]


# ── 손짓 ─────────────────────────────────────────────────────────────
_STAGE = "phone = true; const F = GK.frame(root, {label: '그림'}); const taps = []; const S = stage(F, {hit: (x, y, tol) => 7, onTap: (k, p) => taps.push([k, p.x, p.y])}); await advance(300); S.jump([0, 0, 1]); await advance(300);"


def test_edge_press_belongs_to_the_shell():
    got = _run(_STAGE + """const go = async more => { fire(S.host, 'pointerdown', pt(1, 10, 300, more)); for (let i = 1; i < 8; i++) { fire(S.host, 'pointermove', pt(1, 10 + i * 10, 300)); await advance(16); }
      fire(S.host, 'pointerup', pt(1, 80, 300)); await advance(900); return Math.round(S.cam.x); }; return [await go({wdStageEdge: true}), taps.length, await go({}) < -50];""")
    assert got == [0, 0, True]


# 껍데기가 ev.wdStageEdge 를 단 누름(왼쪽 띠)
_EDGE = _STAGE + """const edge = {wdStageEdge: true}, count = () => taps.splice(0).length, at = () => [Math.round(S.cam.x), Math.round(S.cam.y)];
  const down = (id, x, more) => fire(S.host, 'pointerdown', pt(id, x, 300, more)), up = (id, x) => fire(S.host, 'pointerup', pt(id, x, 300));
  const move = (id, x, y = 300) => fire(S.host, 'pointermove', pt(id, x, y));"""


def test_a_still_press_in_the_back_band_is_a_tap():
    got = _run(_EDGE + """down(1, 24, edge); up(1, 24); const still = taps.splice(0);
      down(2, 24, edge); move(2, 31); up(2, 31); return [still, count()];""")
    assert got == [[[7, 24, 300]], 1]


def test_a_band_press_that_moves_is_nothing_for_the_picture():
    """껍데기는 8px 부터 그 누름을 뒤로 끌기로 잡는다(web/stage.js `lock`) — 처음 자리로 돌아와도 그림의 누름이 아니다."""
    got = _run(_EDGE + """const out = [];
      for (const [dx, dy] of [[8, 0], [120, 0], [0, -8], [0, 100]]) {
        down(1, 14, edge); move(1, 14 + dx, 300 + dy); await advance(120); move(1, 14); up(1, 14); await advance(900); out.push([count(), ...at()]);
      }
      down(1, 14, edge); up(1, 14); return [out, count()];""")
    assert got == [[[0, 0, 0]] * 4, 1]


def test_a_band_press_leaves_no_trap_for_the_next_press():
    """다른 손가락이 오면 띠의 누름은 버린다 — 두 손가락이어도, 떼기를 끝내 못 받아도 다음 누름은 혼자다."""
    got = _run(_EDGE + """const out = {};
      down(1, 14, edge); down(2, 200); move(2, 150); await advance(120); up(2, 150); up(1, 14); await advance(900); out.two = [count(), at()[0]];
      down(3, 14, edge); await advance(900); down(4, 200); up(4, 200); up(3, 14); out.unfinished = taps.splice(0).map(t => t[1]);
      down(5, 14, edge); fire(S.host, 'pointercancel', pt(5, 14, 300)); out.cancelled = count(); down(6, 200); up(6, 200); out.after = count(); return out;""")
    assert got == {"two": [0, 42], "unfinished": [200], "cancelled": 0, "after": 1}


def test_a_band_press_on_a_moving_picture_only_stops_it():
    got = _run(_EDGE + """down(1, 300); for (let i = 1; i < 6; i++) { await advance(16); move(1, 300 - i * 20); } up(1, 200); await advance(50);
      down(2, 14, edge); const x = S.cam.x; up(2, 14); await advance(900); return [count(), S.cam.x === x];""")
    assert got == [0, True]


def test_tap_and_drag_part_at_eight_pixels():
    got = _run(_STAGE + """const press = async d => { fire(S.host, 'pointerdown', pt(1, 200, 300)); fire(S.host, 'pointermove', pt(1, 200 + d, 300)); await advance(120); fire(S.host, 'pointerup', pt(1, 200 + d, 300)); await advance(900); };
      await press(7); const a = [taps.length, S.cam.x]; await press(40); return [a, taps.length, Math.round(S.cam.x)];""")
    assert got == [[1, 0], 1, -32]                                     # 문턱 8px 만 뺀 만큼 따라온다


# 누른 손가락 밑에 단추 하나가 선 뒤 — 브라우저는 손가락을 뗀 다음 그 자리에 있는 것으로 mousedown·mouseup·click 을 보낸다
_UNDER = _STAGE + """const button = new Element0('button'); F.tools.append(button); const got = []; for (const t of ['mousedown', 'mouseup', 'click']) button.addEventListener(t, () => got.push(t));
      const down = (id, more) => fire(S.host, 'pointerdown', pt(id, 200, 300, more)), up = (id, more) => fire(S.host, 'pointerup', pt(id, 200, 300, more));
      const after = (at, id, more) => { const m = fire(at, 'mousedown', {detail: 1}); if (!m.defaultPrevented) at.focus(); fire(at, 'mouseup', {detail: 1}); return fire(at, 'click', {detail: 1, pointerId: id, ...more}); };
      const press = id => { fire(button, 'pointerdown', pt(id, 200, 300)); fire(button, 'pointerup', pt(id, 200, 300)); after(button, id); };
      const clear = () => got.splice(0).join(' ');"""


def test_the_click_of_a_picture_press_does_not_reach_what_appeared_under_the_finger():
    got = _run(_UNDER + """let heard = 0; W.addEventListener('click', () => heard++, true);
      down(1); up(1); const c = after(button, 1); const first = [clear(), c.defaultPrevented, heard, D.activeElement === S.host, taps.length];
      const told = inDoc; await advance(100); press(2); return [first, told, clear()];""",
               pre="let inDoc = 0; D.addEventListener('click', () => inDoc++, true);")
    # 창의 잡기 듣개(폰 껍데기)는 누름을 듣고, 문서의 잡기 듣개(링크를 다시 누르는 backlayer)는 못 듣는다. 곧 이은 진짜 누름은 산다
    assert got == [["", True, 1, True, 1], 0, "mousedown mouseup click"]


def test_the_click_of_a_band_tap_does_not_reach_what_appeared_under_the_finger():
    got = _run(_UNDER + """down(1, {wdStageEdge: true}); up(1); after(button, 1); return [clear(), taps.length];""")
    assert got == ["", 1]


def test_a_picture_press_without_a_click_leaves_no_trap():
    got = _run(_UNDER + """const out = {};
      down(1); await advance(900); up(1); press(2); out.long = clear();
      down(3); for (let i = 1; i < 6; i++) { fire(S.host, 'pointermove', pt(3, 200 + i * 20, 300)); await advance(16); } fire(S.host, 'pointerup', pt(3, 300, 300)); press(4); out.drag = clear();
      down(5); down(6); up(5); up(6); press(7); out.two = clear();
      down(8); fire(S.host, 'pointercancel', pt(8, 200, 300)); after(button, 8); out.cancelled = clear();
      down(10); up(10); button.click(); fire(button, 'click', {detail: 0, pointerId: -1}); out.keys = clear();
      after(S.host, 10); after(button, 11); out.used = clear(); return out;""")
    whole = "mousedown mouseup click"
    assert got == {"long": whole, "drag": whole, "two": whole, "cancelled": whole, "keys": "click click", "used": whole}


def test_the_click_on_the_picture_itself_and_the_mouse_are_left_alone():
    got = _run(_UNDER + """const own = []; S.host.addEventListener('click', e => own.push(e.defaultPrevented)); down(1); up(1); after(S.host, 1);
      const mouse = {pointerType: 'mouse'}; down(1, mouse); up(1, mouse); after(button, 1); return [own, clear()];""")
    assert got == [[False], "mousedown mouseup click"]


def test_pinch_keeps_the_place_under_the_fingers():
    got = _run(_STAGE + """const at = S.toWorld(150, 300); fire(S.host, 'pointerdown', pt(1, 100, 300)); fire(S.host, 'pointerdown', pt(2, 200, 300));
      fire(S.host, 'pointermove', pt(1, 90, 340)); fire(S.host, 'pointermove', pt(2, 290, 340)); await advance(40); const p = S.toScreen(...at), k = S.cam.k;
      fire(S.host, 'pointerup', pt(1, 90, 340)); fire(S.host, 'pointerup', pt(2, 290, 340)); await advance(900); return [p.map(Math.round), +k.toFixed(3), +S.cam.k.toFixed(3), taps.length];""")
    assert got == [[190, 340], 2, 2, 0]


def test_cancel_ends_the_drag_without_tap_or_fling():
    got = _run(_STAGE + """fire(S.host, 'pointerdown', pt(1, 200, 300)); fire(S.host, 'pointercancel', pt(1, 200, 300)); const taps0 = taps.length;
      fire(S.host, 'pointerdown', pt(1, 200, 300)); for (let i = 1; i < 6; i++) { fire(S.host, 'pointermove', pt(1, 200, 300 + i * 20)); await advance(16); } fire(S.host, 'pointercancel', pt(1, 200, 400));
      const y = S.cam.y; await advance(900); return [taps0, S.cam.y === y, y < -80, S.host.classList.contains('gk-drag')];""")
    assert got == [0, True, True, False]


def test_a_fling_goes_on_after_the_finger_leaves_and_then_stops():
    got = _run(_STAGE + """fire(S.host, 'pointerdown', pt(1, 300, 300)); for (let i = 1; i < 6; i++) { await advance(16); fire(S.host, 'pointermove', pt(1, 300 - i * 20, 300)); }
      fire(S.host, 'pointerup', pt(1, 200, 300)); const lifted = S.cam.x; await advance(100); const soon = S.cam.x; await advance(3000); const rest = S.cam.x; await advance(1000);
      return [soon > lifted + 5, rest > soon, S.cam.x === rest, S.isMoving(), taps.length];""")
    assert got == [True, True, True, False, 0]


def test_no_frame_is_asked_for_while_nothing_moves():
    got = _run(_STAGE + """await advance(3000); const raf = requestAnimationFrame; let asked = 0; set('requestAnimationFrame', f => { asked++; return raf(f); });
      await advance(3000); const still = asked; S.repaintOver(); await advance(3000); const once = asked; await advance(3000); return [still, once > still, asked === once];""")
    assert got == [0, True, True]


@pytest.mark.parametrize("bits,dropped", [
    (3, "S.repaint(); await advance(16); stay(240);"),    # 멎은 채 그리던 장을, 한 번에 그리는 움직임이 버린다
    (30, "stay(40); S.repaint(); await advance(16);"),    # 움직이며 그리던 장을, 멎은 뒤에 버린다
])
def test_a_picture_dropped_half_drawn_is_drawn_again(bits, dropped):
    """바탕은 여러 프레임에 나눠 그리고, 「그림이 바뀌었다」는 표시는 그리기 시작할 때 내린다. 다 못 그린 장을 버리면서 표시를 안 되돌리면
    카메라가 제자리인 한 아무도 다시 그리지 않아 앞 그림이 남는다(찾기로 다른 두 주에 간 뒤 앞 두 주의 점이 바탕에 남았다)."""
    got = _run("""const ctxOf = new Map(), plain = Element0.prototype.getContext; Element0.prototype.getContext = function () { const c = plain.call(this); ctxOf.set(this, c); return c; };
      let pic = 'A', bits = %d; const F = GK.frame(root, {label: '그림'}), S = stage(F, {draw: function* (ctx) { const now = pic, n = bits; for (let i = 0; i < n; i++) yield; ctx.pic = now; }});
      const shown = () => ctxOf.get(F.host.all('canvas').find(c => c.style.zIndex === 1)).pic, stay = ms => S.fly({...S.cam}, ms); await advance(500);
      const first = shown(), cam = {...S.cam}; pic = 'B'; bits = 30; %s const half = shown(); await advance(2000);
      return [first, half, shown(), S.cam.x === cam.x && S.cam.y === cam.y && S.cam.k === cam.k];""" % (bits, dropped))
    assert got == ["A", "A", "B", True]


def test_a_stage_without_draw_makes_no_base_canvases():
    """`over` 만으로 그리는 화면(「이슈 둘레」)에 빈 바탕 판을 두면 폰에서 수십 MB 를 쥔다. 판이 없어도 `over` 는 바로 그려지고, 멎으면
    프레임을 안 청하고, 다시 그리라는 말(`repaint`·잃은 그림판 되살림)은 `over` 에 닿는다. 바탕을 그리는 화면은 그대로 넷이다."""
    got = _run("""const F = GK.frame(root, {label: '그림'}); let drawn = 0, rested = 0;
      const count = () => F.host.all('canvas').length, S = stage(F, {draw: undefined, over() { drawn++; }, onRest() { rested++; }});
      const made = [count(), drawn]; await advance(3000); const raf = requestAnimationFrame; let asked = 0; set('requestAnimationFrame', f => { asked++; return raf(f); });
      await advance(3000); const still = asked; const before = drawn; S.repaint(); await advance(3000); const again = [drawn - before, asked < 20];
      fire(F.host.all('canvas')[0], 'contextrestored'); await advance(3000); const restored = drawn - before; const rests = rested; S.zoomBy(2); await advance(3000);
      const moved = [S.cam.k > 0, rested > rests, S.measure().px]; S.destroy(); const left = count(); stage(F, {over() {}}); return [made, still, again, restored, moved, left, count()];""")
    assert got == [[1, 1], 0, [1, True], 2, [True, True, 0], 0, 4]


def test_ctrl_wheel_and_trackpad_pinch_zoom_even_where_the_wheel_pans():
    got = _run("""const F = GK.frame(root, {label: '그림'}), S = stage(F, {wheel: 'pan'}); await advance(300); S.jump([0, 0, 1]); const wheel = more => fire(S.host, 'wheel', {clientX: 200, clientY: 400, deltaX: 0, deltaY: -20, deltaMode: 0, ...more});
      wheel({}); const pan = [S.cam.k, S.cam.y]; const stopped = wheel({ctrlKey: true}).defaultPrevented; const k1 = S.cam.k; fire(S.host, 'gesturestart', {clientX: 200, clientY: 400});
      fire(S.host, 'gesturechange', {clientX: 200, clientY: 400, scale: 1.5}); return [pan, stopped, +k1.toFixed(3), +(S.cam.k / k1).toFixed(3)];""")
    assert got == [[1, -20], True, 1.221, 1.5]


# ── 찾기 ─────────────────────────────────────────────────────────────
_FIND = """const asks = [], chosen = []; const F = GK.frame(root, {label: '그림', find: q => new Promise((ok, no) => asks.push({q, ok, no})), onFind: n => chosen.push([n, urls()])});
  const box = () => D.body.all('.gk-find')[0], input = () => box().all('input')[0], rows = () => box().all('li').map(l => l.textContent), note = () => { const n = box().all('.gk-note')[0]; return n.hidden ? '' : n.textContent; };
  const type = async (q, ms = 200) => { input().value = q; fire(input(), 'input'); await advance(ms); };"""


def test_find_waits_and_ignores_answers_out_of_order():
    got = _run(_FIND + """F.find(); await type('가', 100); await type('가나', 199); const early = asks.length; await advance(1); await type('가나다'); const qs = asks.map(a => a.q);
      asks[1].ok([[3, '셋', 'done']]); await advance(1); asks[0].ok([[2, '둘', 'open']]); await advance(1); return [early, qs, rows()];""")
    assert got[:2] == [0, ["가나", "가나다"]]
    assert len(got[2]) == 1 and got[2][0].endswith("#3셋")


def test_find_says_searching_late_empty_and_failed_with_retry():
    got = _run(_FIND + """F.find(); await type('가'); await advance(249); const a = note(); await advance(1); const b = note(); asks[0].ok([]); await advance(1); const c = note();
      await type('나'); asks[1].no(new Error('끊김')); await advance(1); const d = note(); box().all('button')[0].click(); asks[2] ? 0 : await advance(1); asks[2].ok([[4, '넷', 'hold']]); await advance(1); return [a, b, c, d, asks[2].q, rows().length, note()];""")
    assert got == ["", "찾는 중", "찾은 이슈 없음", "못 찾았다 다시 찾기", "나", 1, ""]


def test_enter_waits_for_its_own_answer_and_not_while_composing():
    got = _run(_FIND + """F.find(); await type('가'); asks[0].ok([[2, '둘', 'open'], [5, '다섯', 'done']]); await advance(1); key(input(), 'Enter', {isComposing: true}); const a = chosen.length;
      await type('가나', 0); key(input(), 'Enter'); await advance(1); const b = [chosen.length, asks.length]; asks[1].ok([[8, '여덟', 'done']]); await advance(50); return [a, b, chosen.map(c => c[0]), D.activeElement === F.host, !!box()];""")
    assert got == [0, [0, 2], [8], True, False]


def test_phone_find_sheet_keeps_one_entry_and_leaves_it_before_choosing():
    got = _run("phone = true;" + _FIND + """F.find(); const open = urls(); H.back(); await advance(50); const closed = [!!box(), urls()]; F.find(); await type('가'); asks[0].ok([[2, '둘', 'open']]); await advance(1);
      fire(box().all('li')[0], 'click'); await advance(50); return [open, closed, chosen];""")
    here = "/console/issues/7/around?a=1"
    assert got == [[here, here + " bk1"], [False, [here]], [[2, [here]]]]


# ── 카드 ─────────────────────────────────────────────────────────────
_CARD = """G.put({nodes: [N(7, {up: [3, '셋'], all: 6, kids: 2, left: 4, items: 1}), N(9, {s: 'doing', d: null})]}); GK.href = n => '/console/issues/' + n;
  const F = GK.frame(root, {label: '그림', find: async () => []}); let closed = 0; const picks = [], card = () => D.body.all('.gk-card')[0]; const opt = {onClose: () => closed++, onPick: n => picks.push(n)};"""


def test_card_reads_the_node_and_links_with_the_page_address():
    got = _run(_CARD + """GK.card(7, opt); const text = card().textContent; card().all('.gk-pick')[0].click();
      const said = D.body.all('.gk-live')[0].textContent; return [text, card().all('.gk-go')[0].getAttribute('href'), picks, said];""")
    for part in ("#7", "어디서 나왔나#3 셋", "모두 6건 (바로 이어진 것 2건) 4건 남음", "달린 이슈1건", "12-23 22:27 끝남 (4시간)"):
        assert part in got[0], part
    assert got[1:3] == ["/console/issues/7", [3]] and got[3].startswith("#7 이슈 7, 완료")


def test_a_pull_on_the_card_is_kept_from_the_browser_so_the_next_press_is_not_swallowed():
    """막지 않은 빠른 손짓을 크롬은 관성으로 보고, 뒤이은 첫 누름을 삼킨다. 손떨림만큼 움직인 것은 누름이니 안 막는다."""
    got = _run("phone = true;" + _CARD + """GK.card(7, opt); const at = y => ({pointerId: 1, pointerType: 'touch', isPrimary: true, button: 0, clientX: 50, clientY: y});
      const move = y => { fire(card(), 'pointermove', at(y)); return fire(card(), 'touchmove', {cancelable: true}).defaultPrevented; };
      const idle = move(100); fire(card(), 'pointerdown', at(100)); const shake = move(103), pulled = move(160); fire(card(), 'pointerup', at(160)); return [idle, shake, pulled, move(200)];""")
    assert got == [False, False, True, False]


def test_esc_closes_only_the_top_layer_and_gives_focus_back():
    got = _run(_CARD + """GK.card(7, opt); F.host.focus(); F.find(); const e1 = key(D.activeElement, 'Escape'); const a = [GK.card.k, D.body.all('.gk-find').length, D.activeElement === F.host, e1.defaultPrevented];
      key(F.host, 'Escape'); const b = [GK.card.k, closed]; const e3 = key(F.host, 'Escape'); return [a, b, e3.defaultPrevented];""")
    assert got == [[7, 0, True, True], [-1, 1], False]


def test_back_closes_the_card_and_keeps_what_was_written_meanwhile():
    got = _run("phone = true;" + _CARD + """const seen = []; GK.state.on(v => seen.push(v)); GK.state.set({o: 'a'}); GK.card(7, {...opt, onClose: () => { closed++; GK.state.set({t: '1'}); }}); const open = urls();
      GK.state.set({o: 'b', c: [1, 2, 3]}); H.back(); await advance(50); return [open.length, GK.card.k, closed, urls(), seen, H.state];""")
    here = "/console/issues/7/around?a=1"
    assert got == [2, -1, 1, [here + "#o=b&c=1,2,3&t=1"], [], {"keep": 5}]


def test_leave_unwinds_the_card_before_the_screen_pushes():
    got = _run("phone = true;" + _CARD + """GK.card(7, opt); GK.leave(() => { GK.state.push('/console/issues/9/around', {}, {around: 1}); GK.card(9, opt); }); await advance(50); const a = urls();
      H.back(); await advance(50); const b = [urls(), GK.card.k]; H.back(); await advance(50); return [a, b, urls()];""")
    a, b = "/console/issues/7/around?a=1", "/console/issues/9/around"
    assert got == [[a, b, b + " bk1"], [[a, b], -1], [a]]


def test_leave_runs_at_once_when_nothing_is_open():
    assert _run(_CARD + "let ran = 0; GK.leave(() => ran++); GK.card(7, opt); GK.leave(() => ran++); return [ran, GK.card.k];") == [2, -1]


# ── 자리 찾기 ────────────────────────────────────────────────────────
def test_nearest_answers_within_the_reach_only():
    got = _run("""const P = {11: [0, 0], 12: [10, 0], 13: [500, 400]}, ix = GK.index(P);
      return [ix.nearest(4, 0, 5), ix.nearest(7, 0, 5), ix.nearest(5, 30, 8), ix.nearest(500, 405, 5), ix.nearest(500, 405.1, 5), ix.nearest(-900, 9e5, 20), ix.nearest(4, 0, 50, k => k !== 11), ix.nearest(4, 0, 50, () => false)];""")
    assert got == [11, 12, -1, 13, -1, -1, 12, -1]


def test_nearest_takes_the_later_of_two_points_on_one_spot():
    """겹친 점은 나중에 그린 것이 위에 보인다 — 누른 것도 그것이다."""
    assert _run("const P = {5: [3, 3], 6: [3, 3], 9: [90, 90]}; return [GK.index(P, [5, 6, 9]).nearest(3, 3, 4), GK.index(P, [6, 5, 9]).nearest(3, 3, 4)];") == [6, 5]


def test_box_takes_its_edges_and_skips_numbers_without_a_place():
    got = _run("""const P = []; P[20801] = [0, 0]; P[20802] = [10, 10]; P[20803] = [10.1, 10]; const ix = GK.index(P, [20801, 20802, 20803, 77]), sorted = l => l.sort((a, b) => a - b);
      return [sorted(ix.within({x0: 0, y0: 0, x1: 10, y1: 10})), sorted(ix.within({x0: -9e9, y0: -9e9, x1: 9e9, y1: 9e9})), ix.within({x0: 20, y0: 0, x1: 30, y1: 10}), sorted(GK.index(P).within({x0: 0, y0: 0, x1: 20, y1: 20}))];""")
    assert got == [[20801, 20802], [20801, 20802, 20803], [], [20801, 20802, 20803]]


def test_an_index_without_points_answers_nothing():
    assert _run("const ix = GK.index({}); return [ix.nearest(0, 0, 100), ix.within({x0: -9, y0: -9, x1: 9, y1: 9}), GK.index({1: [0, 0]}, []).nearest(0, 0, 9)];") == [-1, [], -1]


def test_a_tap_on_a_big_picture_looks_at_a_handful_of_points():
    """전체 지도(점 3,400개)도 같은 것을 쓴다. 시간은 기계마다 달라 들여다본 점의 수로 잰다."""
    got = _run("""let looks = 0; const P = {}, n = 3400; let seed = 7; const rnd = () => (seed = seed * 48271 % 2147483647) / 2147483647;
      for (let k = 1; k <= n; k++) { const x = rnd() * 4000, y = rnd() * 3000; P[k] = Object.defineProperty([x, y], 0, {get() { looks++; return x; }}); }
      const ix = GK.index(P); let wrong = 0, most = 0;
      for (let i = 0; i < 200; i++) { const x = rnd() * 4000, y = rnd() * 3000; looks = 0; const k = ix.nearest(x, y, 40); most = Math.max(most, looks);
        let best = -1, d = 1600; for (let q = 1; q <= n; q++) { const s = (P[q][0] - x) ** 2 + (P[q][1] - y) ** 2; if (s <= d) { d = s; best = q; } } if (best !== k) wrong++; }
      return [wrong, most];""")
    assert got[0] == 0 and got[1] < 60


def test_bounds_of_none_one_and_some():
    got = _run("const P = {1: [5, -7], 2: [9, 3], 3: [-1, 0]}; return [GK.bounds({}), GK.bounds(P, []), GK.bounds(P, [1]), GK.bounds(P, [1, 2, 404]), GK.bounds(P)];")
    unit = {"x0": 0, "y0": 0, "x1": 1, "y1": 1}
    assert got == [unit, unit, {"x0": 5, "y0": -7, "x1": 5, "y1": -7}, {"x0": 5, "y0": -7, "x1": 9, "y1": 3}, {"x0": -1, "y0": -7, "x1": 9, "y1": 3}]


def test_step_goes_to_the_next_point_that_way():
    got = _run("""const P = {1: [0, 0], 2: [10, 0], 3: [30, 0], 4: [-10, 2], 5: [0, -10], 6: [1, 10], 7: [100, 130]}, go = (k, ks) => ['left', 'right', 'up', 'down'].map(d => GK.step(k, d, P, ks));
      return [go(1), go(3), go(1, [1, 3, 5]), GK.step(404, 'left', P)];""")
    assert got == [[4, 2, 5, 6], [2, -1, -1, 7], [-1, 3, 5, -1], -1]


def test_step_prefers_the_point_in_line_over_a_nearer_one_aside():
    assert _run("return [GK.step(1, 'right', {1: [0, 0], 2: [10, 10], 3: [25, 0]}), GK.step(1, 'right', {1: [0, 0], 2: [10, 13]})];") == [3, -1]


# ── 화면의 층 ────────────────────────────────────────────────────────
_PILE = _CARD + """const log = [], seen = []; GK.state.on(v => seen.push(v));
  const day = GK.layer({stay: true, onClose() { log.push('day'); GK.state.set({d: null}); }});
  const openDay = d => { day.open(); GK.state.set({d}); }, pick = i => { GK.card(i, {onClose() { log.push('card'); GK.state.set({i: null}); }}); GK.state.set({i}); };
  const now = () => [day.isOpen(), GK.card.k, GK.state.get()], base = '/console/issues/7/around?a=1', tail = () => urls().map(u => u.replace(base, ''));"""
_BK = "phone = true;" + _PILE


def test_back_takes_the_card_then_the_layer_and_cleans_each_entry():
    got = _run(_BK + """GK.state.set({c: [0, 0, 1]}); openDay('12-24'); pick(7); GK.state.set({c: [1, 2, 3]}); const open = tail();
      H.back(); await advance(50); const a = [now(), tail()]; H.back(); await advance(50); return [open, a, [now(), tail()], log, seen, H.state, H.i];""")
    c = {"c": [1, 2, 3]}
    assert got == [["#c=0,0,1", "#c=0,0,1&d=12-24 bk1", "#c=1,2,3&d=12-24&i=7 bk2"], [[True, -1, {**c, "d": "12-24"}], ["#c=0,0,1", "#c=1,2,3&d=12-24 bk1"]],
                   [[False, -1, c], ["#c=1,2,3"]], ["card", "day"], [], {"keep": 5}, 1]


def test_a_layer_opened_under_the_card_still_closes_after_it():
    """찾기로 고른 이슈의 카드가 떠 있을 때 날을 벌린다 — 뒤로는 그래도 카드부터다."""
    got = _run(_BK + """pick(7); await advance(50); openDay('12-24'); await advance(50); const open = [now(), tail().length, log.length]; H.back(); await advance(50); const a = [now(), tail()];
      H.back(); await advance(50); return [open, a, now(), tail(), log, seen];""")
    assert got == [[[True, 7, {"i": "7", "d": "12-24"}], 3, 0], [[True, -1, {"d": "12-24"}], ["", "#d=12-24 bk1"]], [False, -1, {}], [""], ["card", "day"], []]


def test_another_day_in_the_open_layer_adds_no_entry():
    got = _run(_BK + "openDay('12-24'); openDay('12-25'); await advance(50); const open = [tail(), log.length]; H.back(); await advance(50); return [open, now(), tail(), log];")
    assert got == [[["", "#d=12-25 bk1"], 0], [False, -1, {}], [""], ["day"]]


def test_closing_the_layer_closes_the_card_over_it():
    got = _run(_BK + "openDay('12-24'); pick(7); day.close(); const at = now(); await advance(50); return [at, tail(), log, seen, H.i];")
    assert got == [[False, -1, {}], [""], ["card", "day"], [], 1]


def test_two_steps_back_at_once_close_both():
    got = _run(_BK + "openDay('12-24'); pick(7); H.go(-2); await advance(50); return [now(), tail(), log, seen];")
    assert got == [[False, -1, {}], [""], ["card", "day"], []]


@pytest.mark.parametrize("small", [True, False])
def test_esc_takes_one_layer_at_a_time(small):
    got = _run(f"phone = {json.dumps(small)};" + _PILE + """openDay('12-24'); pick(7); F.find(); const steps = [], esc = async () => { const e = key(F.host, 'Escape'); await advance(50); steps.push([D.body.all('.gk-find').length, GK.card.k, day.isOpen(), e.defaultPrevented]); };
      await esc(); await esc(); await esc(); await esc(); return [steps, tail(), log, seen];""")
    assert got == [[[0, 7, True, True], [0, -1, True, True], [0, -1, False, True], [0, -1, False, False]], [""], ["card", "day"], []]


def test_a_modal_dialog_above_keeps_its_esc():
    got = _run(_PILE + "openDay('12-24'); D.querySelector = s => s === 'dialog:modal' ? {} : null; const e = key(F.host, 'Escape'); return [day.isOpen(), e.defaultPrevented];")
    assert got == [True, False]


def test_the_desktop_pushes_no_entry_for_a_layer():
    assert _run(_PILE + "openDay('12-24'); pick(7); await advance(50); return tail();") == ["#d=12-24&i=7"]


@pytest.mark.parametrize("stay", [True, False])
def test_a_link_press_keeps_card_and_layer_only_with_stay(stay):
    """설계 4.4 — 「이슈 열기」로 떠났다 돌아오면 고른 것이 주소에 남아 있어야 한다. 가짜 closest 는 a[href] 를 몰라 대상에 직접 단다."""
    got = _run(f"phone = true; const stay = {json.dumps(stay)};" + _CARD
               + """const day = GK.layer({stay, onClose() { GK.state.set({d: null}); }}); day.open(); GK.state.set({d: '12-24'});
      GK.card(7, {stay, onClose() { GK.state.set({i: null}); }}); GK.state.set({i: 7}); await advance(50);
      const a = GK.el('a', {href: '/x'}); a.closest = () => a; D.body.append(a);
      fire(a, 'click', {button: 0}); await advance(50); return [day.isOpen(), GK.card.k, GK.state.get()];""")
    assert got == ([True, 7, {"d": "12-24", "i": "7"}] if stay else [False, -1, {}])


def test_closing_a_half_drawn_card_leaves_the_layer_under_it():
    """카드를 그리다 예외가 나면 번호만 서고 더미에는 안 오른다 — 그 카드를 닫아도 밑의 층은 남는다."""
    got = _run(_PILE + "openDay('12-24'); try { GK.card(7, {rows: [null]}); } catch {}"
               " const k = GK.card.k; GK.card.close(); return [k, GK.card.k, day.isOpen(), log];")
    assert got == [7, -1, True, []]


def test_leave_takes_the_layers_with_it():
    got = _run(_BK + "openDay('12-24'); pick(7); let at = null; GK.leave(() => { at = tail(); GK.state.push('/console/x', {}, null); }); const sync = at; await advance(50); return [sync, at, urls().length, log];")
    assert got == [None, [""], 2, ["card", "day"]]


def test_focus_in_the_closed_layer_goes_back_to_where_it_was_opened():
    got = _run("""const F = GK.frame(root, {label: '그림'}), button = GK.el('button'), list = GK.el('div', {}, GK.el('button')); root.append(button, list); button.focus(); const open = GK.layer({el: list}); open.open();
      list.children[0].focus(); open.close(); const a = D.activeElement === button; F.host.focus(); open.open(); button.focus(); open.close(); return [a, D.activeElement === button];""")
    assert got == [True, True]


_NAVIGATION = "W.navigation = {get currentEntry() { return {index: H.i}; }};"      # 있는 브라우저에서는 어느 칸 위에 섰는지를 이것으로 안다
_RELOADED = "H.es.push({url: full() + '#d=12-24', state: {bk: 1}}, {url: full() + '#d=12-24&i=7', state: {bk: 2}}); H.i = 3; place(H.es[3].url);"
_RESTORE = "const s0 = GK.state.get(); openDay(s0.d); pick(+s0.i); fire(W, 'pageshow');"


def test_a_layer_without_a_box_leaves_the_focus_where_it_is():
    """상자가 없는 층(화면의 상태 하나)은 초점을 가진 적이 없다 — 닫으며 그림으로 옮기면 손대지 않은 그림에 초점 고리가 선다."""
    got = _run("""const F = GK.frame(root, {label: '그림'}), button = GK.el('button'); root.append(button); const open = GK.layer({});
      open.open(); open.close(); const a = D.activeElement === D.body; button.focus(); open.open(); D.activeElement = D.body; open.close(); return [a, D.activeElement === D.body];""")
    assert got == [True, True]


def test_reload_with_both_open_takes_the_entries_over():
    got = _run(_BK + _RESTORE + """await advance(50); const open = [now(), tail().length, H.es.length]; H.back(); await advance(50); const a = [now(), tail()]; H.back(); await advance(50); return [open, a, now(), tail(), seen];""", _RELOADED)
    assert got == [[[True, 7, {"d": "12-24", "i": "7"}], 3, 4], [[True, -1, {"d": "12-24"}], ["", "#d=12-24 bk1"]], [False, -1, {}], [""], []]


_COLD = "const ua = {hasBeenActive: false}; navigator.userActivation = ua; H.es[1].url += '#d=12-24&i=7'; place(H.es[1].url);"


def test_an_address_that_opens_both_waits_for_the_first_press_to_push():
    """누름 없이 쌓은 칸은 안드로이드 Chrome 이 건너뛴다(web/backlayer.js). 끌기만 한 누름에는 click 이 없다."""
    got = _run(_BK + _RESTORE + """await advance(50); const before = [now().slice(0, 2), tail().length]; fire(F.host, 'pointerup', pt(1, 5, 5)); const still = tail().length;
      ua.hasBeenActive = true; fire(F.host, 'pointerup', pt(1, 5, 5)); const after = tail().length; H.back(); await advance(50); const a = [now(), tail()]; H.back(); await advance(50); return [before, still, after, a, now(), tail(), seen];""", _COLD)
    both = "#d=12-24&i=7"
    assert got == [[[True, 7], 1], 1, 3, [[True, -1, {"d": "12-24"}], [both, "#d=12-24 bk1"]], [False, -1, {}], [""], []]


def test_a_card_opened_by_key_seats_the_waiting_layer_first():
    got = _run(_BK + """openDay('12-24'); await advance(50); const before = tail().length; ua.hasBeenActive = true; pick(7); await advance(50); const open = tail().length; H.back(); await advance(50);
      return [before, open, now().slice(0, 2), log];""", "const ua = {hasBeenActive: false}; navigator.userActivation = ua;")
    assert got == [1, 3, [True, -1], ["card"]]


def test_a_new_place_written_under_an_open_layer_reaches_the_entry_below():
    """벌린 날이 끝 날을 넘으면 화면은 `replace` 로 옆 두 주의 주소를 적는다 — 닫은 뒤 밑의 칸이 옛 두 주면 안 된다."""
    got = _run(_BK + "openDay('12-24'); GK.state.replace('/console/issues/7/around?from=3', {d: '12-10'}); H.back(); await advance(50); return [now(), urls(), seen, H.state];")
    assert got == [[False, -1, {}], ["/console/issues/7/around?from=3"], [], {"keep": 5}]


def test_a_new_place_reaches_the_entry_below_after_a_reload_too():
    got = _run(_BK + _RESTORE + "GK.state.replace('/console/issues/7/around?from=3', GK.state.get()); H.back(); await advance(50); H.back(); await advance(50); return [now(), urls(), seen];",
               _NAVIGATION + _RELOADED)
    assert got == [[False, -1, {}], ["/console/issues/7/around?from=3"], []]


@pytest.mark.parametrize("pre", ["", "nav"])
def test_an_address_typed_over_open_layers_wins(pre):
    """닫히는 층이 제 값을 걷느라 적는 것이 사람이 친 주소를 고치지 않는다."""
    got = _run(_BK + """openDay('12-24'); pick(7); H.pushState(null, '', base + '#d=12-20&i=9'); fire(W, 'popstate', {state: null}); fire(W, 'hashchange'); await advance(50);
      return [log, seen, tail().pop()];""", _NAVIGATION if pre else "")
    assert got == [["card", "day"], [{"d": "12-20", "i": "9"}], "#d=12-20&i=9"]


def test_an_address_typed_after_a_reload_wins_too():
    got = _run(_BK + _RESTORE + "H.pushState(null, '', base + '#d=12-20'); fire(W, 'popstate', {state: null}); fire(W, 'hashchange'); await advance(50); return [seen, tail().pop()];", _NAVIGATION + _RELOADED)
    assert got == [[{"d": "12-20"}], "#d=12-20"]


# ── 선과 점 ──────────────────────────────────────────────────────────
# `calls` 는 그리는 판에, `inked` 는 미리 그리는 점 한 장에 닿은 말이다. 뷰에는 `w`·`h` 를 두지 않는다 — 밖을 가리는 것은 `box` 다.
_DRAW = r"""
const calls = [], inked = [], sheets = [];
const recorder = log => new Proxy({globalAlpha: 1}, {get: (o, k) => k in o ? o[k] : (...a) => { log.push([k, ...a]); }, set: (o, k, v) => { o[k] = v; log.push(['=' + k, v]); return true; }});
D.createElement = t => { const e = new Element0(t); if (t === 'canvas') { const c = recorder(inked); e.getContext = () => c; sheets.push(e); } return e; };
const ctx = recorder(calls), view = (more = {}) => ({kx: 1, ky: 1, ox: 0, oy: 0, dpr: 1, box: {x0: 0, y0: 0, x1: 100, y1: 100}, T: GK.theme(), ...more});
const run = it => { let yields = 0; while (!it.next().done) yields++; return yields; };
const took = (log, name) => log.filter(c => c[0] === name).map(c => c.slice(1));
const made = () => took(inked, 'arc').length;
"""


def _draw(body):
    return _run(_DRAW + body)


def test_lines_skip_what_misses_the_box_and_numbers_without_a_place():
    got = _draw("""const P = {1: [10, 10], 2: [50, 50], 3: [200, 10], 4: [300, 80], 5: [-40, 50], 6: [-9, 90], 7: [10, -5], 8: [90, -70], 10: [20, 140], 11: [80, 101]};
      const pairs = [[1, 2], [1, 3], [3, 4], [5, 6], [7, 8], [10, 11], [1, 404], [404, 1], [5, 3]];
      run(GK.lines(ctx, view({kx: 2, ky: 3, ox: 5, oy: 7}), pairs, P));
      const from = took(calls, 'moveTo'), to = took(calls, 'lineTo');
      return from.map((p, i) => [p, to[i]]);""")
    assert got == [[[25, 37], [105, 157]], [[25, 37], [405, 37]], [[-75, 157], [405, 37]]]


def test_lines_take_colour_width_and_filter():
    got = _draw("""const P = {1: [10, 10], 2: [50, 50], 3: [20, 80]}, pairs = [[1, 2], [2, 3]], styles = () => [took(calls, '=strokeStyle'), took(calls, '=lineWidth'), took(calls, 'stroke').length];
      run(GK.lines(ctx, view(), pairs, P)); const plain = styles(); calls.length = 0;
      run(GK.lines(ctx, view(), pairs, P, {color: '#123456', width: .8, ok: e => e[1] === 3})); const own = styles();
      const light = [GK.theme().line, GK.theme().strong]; tokens.bg = '#0f1216'; mutate('data-theme');
      return [plain, own, light, [GK.theme().line, GK.theme().strong]];""")
    plain, own, light, dark = got
    assert plain == [[["rgba(38,112,168,.17)"]], [[1]], 2]
    assert own == [[["#123456"]], [[0.8]], 1]
    assert light == ["rgba(38,112,168,.17)", "rgba(16,38,58,.72)"] and dark == ["rgba(104,170,222,.17)", "rgba(206,228,246,.62)"]


def test_dots_skip_what_misses_the_box_and_numbers_without_a_place():
    """반지름만큼 걸친 점은 찍는다. 3 은 오른쪽으로 7(반지름 5 + 2) 안, 4 는 그 밖이다."""
    got = _draw("""const P = {1: [10, 10], 2: [-8, 50], 3: [107, 50], 4: [107.5, 50], 5: [50, -8], 6: [50, 108], 7: [50, 50], 8: [99, 99]}, asked = [];
      run(GK.dots(ctx, view(), [1, 2, 3, 4, 404, 5, 6, 7, 8], P, {r: k => { asked.push(k); return k === 7 ? 0 : 5; }}));
      return [took(calls, 'drawImage').map(a => [a[5] + a[7] / 2, a[6] + a[8] / 2]), asked.includes(404)];""")
    assert got == [[[10, 10], [107, 50], [99, 99]], False]


def test_dots_put_screen_places_and_draw_big_ones_directly():
    """점 한 장에는 반지름이 기기 px 로 40 까지만 둔다. 그보다 큰 점은 그리는 판에 바로 그린다."""
    got = _draw("""const P = {1: [10, 10], 2: [20, 30]};
      run(GK.dots(ctx, view({kx: 2, ky: 3, ox: 5, oy: 7, dpr: 2}), [1, 2], P, {r: k => k === 1 ? 20 : 21, line: '#000001', lineWidth: 2}));
      const stamped = took(calls, 'drawImage').map(a => [a[5] + a[7] / 2, a[6] + a[8] / 2, a[3] / a[7]]);
      return [stamped, took(calls, 'arc').map(a => a.slice(0, 3)), took(calls, '=strokeStyle'), took(calls, '=lineWidth'), made()];""")
    assert got == [[[25, 37, 2]], [[45, 97, 21]], [["#000001"]], [[2]], 1]


def test_dots_take_their_colours_and_rim():
    got = _draw("""const P = {1: [10, 10], 2: [20, 20]}, ink = () => { const out = [took(inked, '=fillStyle'), took(inked, '=strokeStyle'), took(inked, '=lineWidth')]; inked.length = 0; return out; };
      run(GK.dots(ctx, view(), [1, 2], P, {r: () => 9, t: k => k - 1})); const byT = ink();
      run(GK.dots(ctx, view(), [1], P, {r: () => 9, fill: () => '#abcdef', line: '#000001', lineWidth: 2})); const own = ink();
      run(GK.dots(ctx, view(), [2], P, {r: () => 9, fill: () => '#abcdef', lineWidth: 0})); const bare = ink();
      run(GK.dots(ctx, view(), [2], P, {r: () => 2, fill: () => '#abcdef', lineWidth: 2})); const small = ink();
      return [byT, [GK.ramp(0), GK.ramp(1), GK.theme().rim], own, bare, small[2]];""")
    by_t, look, own, bare, small = got
    assert by_t[0] == [[look[0]], [look[1]]] and by_t[1] == [[look[2]], [look[2]]] and by_t[2] == [[1], [1]]
    assert own == [[["#abcdef"]], [["#000001"]], [[2]]]
    assert bare == [[["#abcdef"]], [], []]
    assert small == [[0.8]]   # 반지름 2 의 테두리는 0.4 배를 안 넘는다


@pytest.mark.parametrize("count,yields", [(249, 0), (250, 1), (5000, 20)])
def test_lines_yield_every_250(count, yields):
    assert _draw("""const P = {1: [10, 10], 2: [50, 50]};
      return run(GK.lines(ctx, view(), Array.from({length: %d}, () => [1, 2]), P));""" % count) == yields


@pytest.mark.parametrize("count,yields", [(500, 0), (501, 1), (3000, 5)])
def test_dots_yield_between_every_500(count, yields):
    got = _draw("""const P = {}, ks = [];
      for (let k = 1; k <= %d; k++) { P[k] = [k %% 100, 50]; ks.push(k); }
      const n = run(GK.dots(ctx, view(), ks, P, {r: () => 3}));
      return [n, took(calls, 'drawImage').length];""" % count)
    assert got == [yields, count]


def test_a_dot_is_drawn_once_and_again_for_another_size_or_pixel_ratio():
    """크기는 지름을 기기 px 로 반올림한 칸이다 — 5 와 5.1 은 한 칸이다."""
    got = _draw("""const P = {1: [10, 10]}, after = (r, dpr) => { run(GK.dots(ctx, view({dpr}), [1], P, {r: () => r})); return made(); };
      return [after(5, 1), after(5, 1), after(5.1, 1), after(6, 1), after(5, 2), after(2.5, 2), after(5, 2), after(5, 1), sheets.length];""")
    assert got == [1, 1, 1, 2, 3, 4, 4, 4, 1]


def test_a_theme_change_empties_the_sheet():
    """점의 색이 안 바뀌는 바뀜(강조색만)에도 장을 비운다 — 옛 색의 점이 자리를 쥐지 않는다."""
    got = _draw("""const P = {1: [10, 10]}, draw = () => run(GK.dots(ctx, view(), [1], P, {r: () => 5})), state = () => [made(), took(inked, 'clearRect').length];
      draw(); const first = state(); tokens.accent = '#ff0000'; mutate('data-theme'); draw(); const accent = state(), was = GK.theme().rim;
      tokens.bg = '#0f1216'; mutate('data-theme'); inked.length = 0; draw();
      return [first, accent, was, took(inked, '=strokeStyle'), took(inked, '=fillStyle'), GK.ramp(0)];""")
    assert got[:2] == [[1, 0], [2, 1]]
    assert got[2] == "#12283b" and got[3] == [["#0a0d11"]] and got[4] == [[got[5]]]


def test_zooming_keeps_one_sheet_and_every_stamp_comes_from_its_own_dot():
    """찍을 때마다, 떠 가는 네모가 그 점(색)을 장에 마지막으로 그린 자리인지 본다. 한 장을 찍는 사이에 장이 비워져도 그렇다.
    장과 그리는 판이 한 기록에 적게 해서 앞뒤 차례까지 잰다."""
    got = _draw("""const P = {}, ks = []; for (let k = 1; k <= 60; k++) { P[k] = [k, 50]; ks.push(k); }
      const both = recorder(inked), color = k => 'rgb(' + k + ',0,0)', wrong = [];
      for (let step = 1; step <= 80; step++) run(GK.dots(both, view({dpr: 2}), ks, P, {r: () => step / 4, fill: color}));
      let at = new Map(), arc = null, stamps = 0, emptied = 0;   /* at: 색 → 장 위의 자리 */
      for (const [name, ...a] of inked) {
        if (name === 'clearRect') { at = new Map(); emptied++; }
        if (name === 'arc') arc = a;
        if (name === '=fillStyle') at.set(a[0], arc);
        if (name !== 'drawImage') continue;
        const [, sx, sy, w, h] = a, [x, y, r] = at.get(color(ks[stamps++ % 60])) || [];
        if (!(sx + w / 2 === x && sy + h / 2 === y && r * 2 <= w && sx >= 0 && sy >= 0 && sx + w <= 1024 && sy + h <= 1024)) wrong.push([stamps, sx, sy, x, y]);
      }
      return [sheets.length, sheets[0].width, sheets[0].height, emptied > 1, stamps, wrong.slice(0, 3)];""")
    assert got == [1, 1024, 1024, True, 80 * 60, []]


def test_a_sheet_that_lost_its_context_is_drawn_again():
    """브라우저가 2d 문맥을 잃었다 되찾으면 장이 빈다. 다 그려 둔 것으로 알고 있으면 점이 다시는 안 보인다."""
    got = _draw("""const P = {1: [10, 10]}, draw = () => { run(GK.dots(ctx, view(), [1], P, {r: () => 5})); return made(); };
      const before = [draw(), draw()]; fire(sheets[0], 'contextrestored');
      return [before, draw(), draw(), sheets.length];""")
    assert got == [[1, 1], 2, 2, 1]


def test_the_ease_curve_ends_exactly_at_its_ends():
    """끝에서 1에 조금 못 미치면 「아직 움직인다」를 영영 말하게 된다(이슈 #20806 판 3)."""
    got = _run("const e = W.GK.ease; return [e(-1), e(0), e(1), e(2), e(.5) > .5 && e(.5) < 1, e(.999999) <= 1];")
    assert got == [0, 0, 1, 1, True, True]


_UNDER_PLUS = """const F = GK.frame(root, {label: '그림'}); F.main.getBoundingClientRect = () => ({left: 0, top: 0, right: 400, bottom: 800, width: 400, height: 800});
      const fab = new Element0('label'); fab.getBoundingClientRect = () => ({left: 332, right: 380, top: 700, bottom: 748, width: 48, height: 48});
      Element0.prototype.querySelectorAll = function (s) { return this.walk().filter(e => e !== this && e.is(s)); };
      /* 카드는 아직 화면 밑에 있다(300px 아래). 「이슈 열기」의 높이는 goTop 이다 — 멎으면 그만큼 올라온다 */
      let goTop = 0; const plain = Element0.prototype.getBoundingClientRect;
      Element0.prototype.getBoundingClientRect = function () { return this.cls.has('gk-card') ? {left: 0, right: 400, top: 900, bottom: 1100, width: 400, height: 200}
        : this.cls.has('gk-go') ? {left: 16, right: 384, top: goTop + 300, bottom: goTop + 348, width: 368, height: 48} : this.tag === 'button' ? {left: 0, right: 0, top: 0, bottom: 0, width: 0, height: 0} : plain.call(this); };
      D.querySelector = s => s === '.fabmain' ? fab : null; G.put({nodes: [N(7)]}); const card = () => D.body.all('.gk-card')[0], pad = async top => { goTop = top; GK.card(7, {}); await advance(300); return card().style.paddingRight; };"""


def _pane(phone, lying):
    return (f"phone = {phone}; const media = matchMedia; set('matchMedia', q => q.includes('landscape') ? {{matches: {lying}, addEventListener() {{}}}} : media(q));"
            " W.matchMedia = matchMedia;")


@pytest.mark.parametrize("phone, lying, want", [("true", "true", ["76px", "76px"]), ("true", "false", ["", "76px"]), ("false", "false", ["", ""])],
                         ids=["lying", "upright", "desk"])
def test_nothing_to_press_on_a_card_lies_under_the_plus_button_of_a_phone(phone, lying, want):
    """콘솔의 ＋ 가 카드의 오른쪽 아래 위에 뜬다 — 누를 것이 그 밑이면 겹치는 폭과 8px 만큼 안쪽을 비운다. 세운 폰에서 안 덮이는 카드와 데스크톱은 그대로다."""
    assert _run(_UNDER_PLUS + "return [await pad(600), await pad(690)];", _pane(phone, lying)) == want


def test_a_long_card_on_an_upright_phone_is_clear_of_the_plus_button_wherever_it_is_rolled():
    """굴러가는 카드는 어느 줄이든 ＋ 밑을 지난다. 같은 카드가 짧아지면 다시 온 폭을 쓴다."""
    got = _run(_UNDER_PLUS + """let high = 900; Object.defineProperty(Element0.prototype, 'scrollHeight', {configurable: true, get() { return high; }});
      const long = await pad(600), marked = card().hasAttribute('data-clear'), room = card().style['--gk-clear']; high = 100; return [long, marked, await pad(600), card().hasAttribute('data-clear'), room];""", _pane("true", "false"))
    assert got == ["76px", True, "", False, "76px"]   # 손잡이 줄은 이 폭만큼 되돌아와 가운데를 지킨다


# ── 그림 위의 글과 단추 줄 ──────────────────────────────────────────

_ROW = """const F = GK.frame(root, {label: '그림'}), put = (e, o) => { for (const k in o) Object.defineProperty(e, k, {configurable: true, get: o[k]}); };
  let left = 0, bare = []; put(F.cap, {offsetLeft: () => 16, offsetWidth: () => 392, offsetTop: () => 14});
  put(F.tools, {offsetTop: () => 8, offsetHeight: () => 32, offsetLeft: () => { bare.push(F.main.hasAttribute('data-bare')); return left; }});
  const stand = (x, ...more) => { left = x; return [F.below(F.cap, ...more), F.cap.style.top, F.cap.hasAttribute('data-low')]; };"""


def test_text_over_the_picture_steps_below_the_buttons_it_touches():
    """좁은 창, 옆에 연 창, 큰 글자에서는 단추 줄이 그림 위의 글에 닿는다. 글이 줄 밑으로 내려서고, 자리가 나면 제자리로 온다."""
    got = _run(_ROW + "return [stand(416), stand(415), stand(416)];")
    assert got == [[0, "", False], [34, "48px", True], [0, "", False]]


def test_text_stays_where_there_is_no_row_of_buttons_beside_it():
    """폰의 단추 줄은 아래에 있고, 못 읽은 화면에는 단추 줄이 없다."""
    assert _run("phone = true;" + _ROW + "return stand(100);") == [0, "", False]
    assert _run(_ROW + "F.tools.hidden = true; return stand(0);") == [0, "", False]


def test_the_text_can_be_measured_as_if_no_card_stood():
    """카드가 서면 단추 줄이 왼쪽으로 온다. 그림을 세우는 셈은 카드가 없을 때의 줄로 잰다 — 카드를 띄운 채 창이 바뀌어도 같은 그림이 서게."""
    got = _run(_ROW + "stand(100); const asIs = [...bare]; bare = []; stand(100, true); return [asIs.includes(true), bare.every(Boolean) && bare.length > 0, F.main.hasAttribute('data-bare')];")
    assert got == [False, True, False]
