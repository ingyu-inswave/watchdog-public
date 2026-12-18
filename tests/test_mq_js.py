"""web/mq.js 의 순수 함수(이슈 #2413 판 2 Task 5·6) — 주소 조각 열쇠(`key`), 판단 21 고르기(`pick`), 갱신 미룸(`busy`).

node 위에서 `window`·`document` 를 빈 값을 주는 최소 가짜로 두고 스크립트를 실은 뒤 `window.esqMq` 를 부른다
(`tests/test_decpanel_js.py` 와 같은 방식). node 가 없으면 건너뛴다. DOM 연결(판·시트·둘째 걸음·되돌리기)은
`tests/test_merge_queue.py` 의 글자 그물과 라이브 점검기(`tests/live/merge-queue-r1.mjs`)가 잰다."""
import json
import os
import shutil
import subprocess

import pytest

import merge_worker
import tracker
import ui
import helpers  # noqa: E402
from helpers import LiveConsole
from test_decpanel_js import PW, needs_browser


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — mq.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
var noop = function(){};
var document = {addEventListener: noop, querySelector: function(){ return null; },
                querySelectorAll: function(){ return []; }, getElementById: function(){ return null; },
                documentElement: {}, readyState: 'complete'};
var location = {hash: '', pathname: '/merge', search: ''};
var history = {replaceState: noop};
var window = {addEventListener: noop, matchMedia: function(){ return {matches: false, addEventListener: noop}; }};
var ResizeObserver = function(){ this.observe = noop; };
var MutationObserver = function(){ this.observe = noop; };
var setInterval = function(){ return 0; };
"""


def _call(expr):
    src = str(ui.MQ_JS)
    return _node(_HARNESS + src + "\nvar M = window.esqMq;\nconsole.log(JSON.stringify(" + expr + "));")


def test_mq_key_accepts_row_and_lane_keys_only():
    got = _call("['#mq12', '#lane-edge', '#lane-%ED%95%9C', '#x', '', '#mq', 'mq7', '#%E0%A4%A'].map(M.key)")
    assert got == ["mq12", "lane-edge", "", "", "", "", "mq7", ""]


def test_mq_pick_falls_back_by_rule_21():
    cases = [
        # 주소 행이 목록에 있으면 그것
        {"hash": "#mq5", "ids": ["lane-edge", "mq5", "mq9"], "needs": "mq9", "halt": "lane-edge", "first": "lane-edge"},
        # 주소 행이 없으면(사라졌거나 숨김) 손댈 것 첫 행
        {"hash": "#mq5", "ids": ["lane-edge", "mq9"], "needs": "mq9", "halt": "lane-edge", "first": "lane-edge"},
        # 손댈 것이 없으면 정지한 줄
        {"hash": "", "ids": ["lane-edge", "lane-claude"], "needs": "", "halt": "lane-claude", "first": "lane-edge"},
        # 그것도 없으면 줄 절 첫 행
        {"hash": "#junk", "ids": ["lane-edge"], "needs": "", "halt": "", "first": "lane-edge"},
        # 아무것도 없으면 빈 글
        {"hash": "", "ids": [], "needs": "", "halt": "", "first": ""},
    ]
    assert _call(f"{json.dumps(cases)}.map(M.pick)") == ["mq5", "mq9", "lane-claude", "lane-edge", ""]


def test_mq_busy_blocks_reload():
    got = _call("[M.busy({cf:false,pend:0,editing:false}), M.busy({cf:true,pend:0,editing:false}),"
                " M.busy({cf:false,pend:0,editing:true}), M.busy({cf:false,pend:2,editing:false})]")
    assert got == [False, True, True, True]


def test_mq_busy_counts_pending_undo():
    assert _call("M.busy({cf:false, pend:1, editing:false})") is True


# ── 정지 행(이슈 #20115 결정 4) — 실제 브라우저 ────────────────────────────────

_HALT_JS = r"""
import { chromium } from '__PW__';
const [BASE, FAIL] = process.argv.slice(2), out = {};
const b = await chromium.launch();
const wait = ms => new Promise(r => setTimeout(r, ms));
const st = pg => pg.evaluate(() => ({ for: (document.querySelector('#mq-panel .mq-sh') || {dataset: {}}).dataset.mqfor || '', hash: location.hash,
  sel: [...document.querySelectorAll('.mq-item.is-sel')].map(e => e.id), act: (document.activeElement.closest('.mq-item') || {}).id || '',
  n: (document.querySelector('[data-sec="needs"] .n') || {}).textContent }));
let ctx = await b.newContext({ viewport: { width: 1280, height: 900 } }), pg = await ctx.newPage();
await pg.goto(BASE + '/merge'); await wait(300);
out.first = await st(pg);
await pg.evaluate(() => document.getElementById('halt-edge').focus());
await pg.keyboard.press('j'); await wait(150);
out.j = await st(pg);
await pg.keyboard.press('k'); await wait(150);
out.k = await st(pg);
await pg.locator('#' + FAIL + ' > .mq-row').click(); await wait(100);
await pg.locator('#halt-edge > .mq-row').click(); await wait(100);
out.click = await st(pg);
/* 조각 받기 — 정지 행 단추에 초점이 있어도 자리가 갈리고 초점과 고른 것이 남는다 */
await pg.evaluate(() => { document.querySelector('.mp-slot').dataset.old = '1'; document.dispatchEvent(new Event('visibilitychange')); });
await pg.waitForFunction(() => !document.querySelector('.mp-slot').dataset.old, null, { timeout: 8000 });
await wait(100);
out.swap = await st(pg);
out.resume = await pg.locator('#mq-panel form[action*="/merge/resume"]').count();
/* 실패 행 내리기 유예 — 머리 수는 그 행만 빼고 정지 행은 남는다 */
await pg.locator('#' + FAIL + ' > .mq-row').click(); await wait(100);
await pg.locator('#mq-panel form[data-mqundo] button').click(); await wait(600);
out.pend = await st(pg);
await ctx.close();
ctx = await b.newContext({ viewport: { width: 390, height: 800 }, hasTouch: true, isMobile: true }); pg = await ctx.newPage();
await pg.goto(BASE + '/merge'); await wait(300);
await pg.locator('#halt-edge > .mq-row').tap();
await pg.waitForSelector('.sheet.on .mq-sh', { timeout: 5000 }); await wait(400);
out.sheet = await pg.evaluate(() => ({ for: document.querySelector('.sheet.on .mq-sh').dataset.mqfor, hash: location.hash }));
await pg.keyboard.press('Escape'); await wait(700);
out.closed = await st(pg);
await b.close();
console.log(JSON.stringify(out));
"""


@needs_browser
def test_halt_row_opens_its_lane_in_a_browser(tmp_path):
    """정지 행을 누르거나 j/k 로 걸으면 그 저장소 줄(`lane-edge`)이 판·시트에 선다. 기본 고르기(판단 21)도 같은 줄이고, 4초
    조각이 자리를 갈아도 초점·고른 것이 남고, 내리기 유예 중인 행만 머리 수에서 빠진다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "실패 감", size="M")
        rid = tracker.merge_req_create(conn, iid, "i9-f", "초록")
        tracker.merge_req_mark(conn, rid, "failed", "게이트 종료코드 1")
        tracker.setting_set(conn, merge_worker.halt_key("edge"), "2026-12-08T18:16:00 · 큐 1 게이트 red")
    finally:
        conn.close()
    js = tmp_path / "halt.mjs"
    js.write_text(_HALT_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as lc:
        p = subprocess.run(["node", str(js), lc.base, f"mq{rid}"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    both = ["lane-edge", "halt-edge"]
    assert got["first"] == {"for": "lane-edge", "hash": "", "sel": both, "act": "", "n": "2"}
    assert (got["j"]["for"], got["j"]["act"], got["j"]["sel"]) == (f"mq{rid}", f"mq{rid}", [f"mq{rid}"])
    assert (got["k"]["for"], got["k"]["act"], got["k"]["hash"]) == ("lane-edge", "halt-edge", "#lane-edge")
    for at in ("click", "swap"):
        assert got[at] == {"for": "lane-edge", "hash": "#lane-edge", "sel": both, "act": "halt-edge", "n": "2"}, at
    assert got["resume"] == 1
    assert got["pend"]["n"] == "1" and got["pend"]["for"] == "lane-edge"
    assert got["sheet"] == {"for": "lane-edge", "hash": "#lane-edge"}
    assert (got["closed"]["hash"], got["closed"]["act"], got["closed"]["sel"]) == ("", "halt-edge", [])


# ── 30초 갈기(이슈 #20200 판 1 작업 4) — 문서를 다시 싣지 않고 목록 칸(.mq-col)만 간다 ─────────────────────
# init 이 서는 가짜 판 — `.mq[data-mqreload]`·`#mq-panel`·`.mq-col` 만 답한다. 타이머 하나·창 사건은 손으로 부른다
_TICK = r"""
var noop = function(){}, tickFn = null, off = 0, real = Date.now;
Date.now = function(){ return real() + off; };
var G = {bars: [], defer: null, grows: [], reloads: 0, events: [], observed: [], active: null, cf: null, resolve: null, mode: 'ok', winL: {}};
function cl(){ return {toggle: noop, contains: function(){ return false; }, add: noop, remove: noop}; }
var col = {id: 'col1'};
var root = {classList: cl(), clientWidth: 1200, hasAttribute: function(k){ return k === 'data-mqreload'; },
            getAttribute: function(k){ return k === 'data-mqreload' ? '30' : null; },
            querySelector: function(s){ return s === '.mq-col' ? col : null; }, querySelectorAll: function(){ return []; }};
var panel = {hidden: true, style: {}, querySelectorAll: function(){ return []; }, querySelector: function(){ return null; }, focus: noop};
var document = {addEventListener: function(k, f){ (G['doc_' + k] = G['doc_' + k] || []).push(f); },
                querySelector: function(s){ return s === '.mq' ? root : (s.indexOf('mq-cf.is-on') >= 0 ? G.cf : null); },
                querySelectorAll: function(){ return []; }, getElementById: function(id){ return id === 'mq-panel' ? panel : null; },
                documentElement: {classList: cl()}, readyState: 'complete', visibilityState: 'visible',
                dispatchEvent: function(e){ G.events.push(e.type); }};
Object.defineProperty(document, 'activeElement', {get: function(){ return G.active; }});
var location = {hash: '', pathname: '/merge', search: '', reload: function(){ G.reloads++; }};
var history = {replaceState: noop};
var sessionStorage = {setItem: noop, getItem: function(){ return null; }};
var window = {addEventListener: function(k, f){ (G.winL[k] = G.winL[k] || []).push(f); },
              matchMedia: function(){ return {matches: false, addEventListener: noop}; },
              esqSwipe: {defer: function(f, opts){ G.defer = opts; }},
              wdFresh: {leaving: function(){ return false; }, bar: function(w){ G.bars.push(w); }, regrow: function(sel, forced, renew){
                G.grows.push(sel + (forced ? '!' : '') + (renew ? '+' : ''));
                if (G.mode === 'hold') return G.holdP || (G.holdP = new Promise(function(r){ G.resolve = r; }));   // 셸처럼 받는 중 받기 하나
                if (G.mode === 'ok') col = {id: 'col' + (G.grows.length + 1)};
                return Promise.resolve(G.mode === 'ok'); }}};
var ResizeObserver = function(){ this.observe = function(el){ G.observed.push(el.id || 'mq'); }; this.unobserve = noop; };
var MutationObserver = function(){ this.observe = noop; };
window.ResizeObserver = ResizeObserver;
var setInterval = function(f){ tickFn = f; return 1; };
// 내리기 제출 — 10초 되돌리기 유예에 들어간다(pend). G.defer 의 onSent·onUndo·onFail 로 끝낸다
function dismiss(id){ var f = {matches: function(s){ return s === 'form[data-mqundo]'; }, closest: function(s){ return s === '.mq' ? root : null; },
  getAttribute: function(){ return '/merge/' + id + '/dismiss'; }, dataset: {mqundo: '내렸다'}};
  G.doc_submit.forEach(function(h){ h({target: f, preventDefault: noop}); }); }
function show(p){ (G.winL.pageshow || []).forEach(function(f){ f({persisted: p}); }); }
var flush = function(){ return new Promise(function(r){ setImmediate(r); }); };
"""


def _tick(steps):
    return _node(_TICK + str(ui.MQ_JS) + "\n(async function(){ var o = {};\n" + steps
                 + "\nconsole.log(JSON.stringify(o)); })();")


def _old_link(search, hash_):
    """옛 `?all=1#mq<번호>` 링크로 init — 그 행이 이 쪽에 없으면 `at=` 을 단 주소로 다시 연다(이슈 #20252). 가짜 판에는 행이 없다."""
    loc = ("location = {hash: %s, pathname: '/merge', search: %s, reload: noop, replace: function(u){ G.replaced = u; }};\n"
           % (json.dumps(hash_), json.dumps(search)))
    return _node(_TICK + loc + str(ui.MQ_JS) + "\nconsole.log(JSON.stringify({r: G.replaced || null, "
                 "hooked: window.wdFresh.refresh !== undefined}));")


def test_mq_old_all_link_goes_to_its_page():
    assert _old_link("?all=1", "#mq77") == {"r": "/merge?all=1&at=77#mq77", "hooked": False}
    for search, hash_ in (("?all=1&at=77", "#mq77"), ("?all=1&page=2", "#mq77"), ("", "#mq77"), ("?all=1", "#lane-edge"),
                          ("?all=1", "")):
        assert _old_link(search, hash_)["r"] is None, (search, hash_)        # 이미 쪽을 정했거나 전부 보기가 아니다


def test_mq_tick_regrows_instead_of_reload():
    """30초가 지난 틱은 문서를 다시 싣지 않고 `.mq-col` 하나만 간다 — `#mq-panel` 은 산다. 간 뒤 시각을 새로 재고
    `mp:swapped` 로 고른 행·판을 다시 맞추고 새 칸을 지켜본다. 셸 받기(`wdFresh.refresh`)도 같은 갈기다."""
    o = _tick("""
        o.hooked = window.wdFresh.refresh !== undefined;
        tickFn(); await flush(); o.early = G.grows.length;
        off = 31000; tickFn(); await flush(); await flush();
        o.grows = G.grows.slice(); o.reloads = G.reloads; o.events = G.events.slice(); o.observed = G.observed.slice();
        tickFn(); await flush(); o.again = G.grows.length;                  // 막 갈았다 — 30초를 다시 센다
        await window.wdFresh.refresh('back', true); o.viaFresh = G.grows.slice(-1)[0];
        await window.wdFresh.refresh('scope', true); o.viaScope = G.grows.slice(-1)[0];
    """)
    assert o["hooked"] is True and o["early"] == 0
    assert o["grows"] == [".mq-col"] and o["reloads"] == 0
    assert o["events"] == ["mp:swapped"]
    assert o["observed"][-1] == "col2"                                      # 새 칸을 지켜본다
    assert o["again"] == 1
    assert o["viaFresh"] == ".mq-col!"
    assert o["viaScope"] == ".mq-col!+"          # 보는 저장소를 바꾼 뒤 — 받는 중인 옛 범위 받기를 끊고 새로(renew, 작업 7 리뷰 Minor 1)


def test_mq_tick_skips_like_before_and_never_overlaps():
    """확인 상자(`cfOpen`)·글 칸 초점(편집)이면 30초 틱처럼 건너뛰고, 받는 중이면 겹쳐 받지 않는다. 실패도 다시 싣지 않는다."""
    o = _tick("""
        off = 31000;
        G.cf = {}; tickFn(); await flush(); o.cf = G.grows.length; G.cf = null;
        G.active = {matches: function(s){ return s.indexOf('textarea') >= 0; }}; tickFn(); await flush(); o.edit = G.grows.length;
        G.active = null; G.mode = 'hold'; tickFn(); tickFn(); await flush(); o.held = G.grows.length;
        G.resolve(false); await flush(); await flush();
        G.mode = 'fail'; off = 62000; tickFn(); await flush(); await flush();
        o.failed = G.grows.length; o.reloads = G.reloads; o.events = G.events.length;
        tickFn(); await flush(); o.backoff = G.grows.length;                // 실패 뒤에도 1초마다 두드리지 않는다
    """)
    assert o == {"cf": 0, "edit": 0, "held": 1, "failed": 2, "reloads": 0, "events": 0, "backoff": 2}


def test_mq_pageshow_resets_t0():
    """뒤로가기 캐시에서 되살아난 직후의 1초 틱은 아무것도 받지 않는다 — 되살아난 그림은 셸 신선도가 받는다."""
    o = _tick("""
        off = 40000; show(true); tickFn(); await flush(); o.restored = G.grows.length;
        show(false); tickFn(); await flush(); o.notPersisted = G.grows.length;
        off = 71000; tickFn(); await flush(); o.later = G.grows.length;
    """)
    assert o == {"restored": 0, "notPersisted": 0, "later": 1}


_GROW_JS = r"""
import { chromium } from '__PW__';
const [BASE, DID] = process.argv.slice(2), out = {errors: []};
const b = await chromium.launch();
const wait = ms => new Promise(r => setTimeout(r, ms));
const pg = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
pg.on('pageerror', e => out.errors.push(String(e)));
await pg.goto(BASE + '/merge'); await wait(300);
await pg.evaluate(() => { window.__mark = 1; window.__panel = document.getElementById('mq-panel'); window.__col = document.querySelector('.mq-col'); });
out.mq = await pg.evaluate(async () => ({ ok: await wdFresh.refresh('t', false), mark: window.__mark,
  panel: document.getElementById('mq-panel') === window.__panel, col: document.querySelector('.mq-col') !== window.__col,
  cols: document.querySelectorAll('.mq-col').length, tpl: document.querySelectorAll('.mq-col template.mq-sheet').length,
  filled: !!document.querySelector('#mq-panel .mq-sh') }));
await pg.route(u => new URL(u).pathname === '/merge', r => r.abort());
out.fail = await pg.evaluate(async () => { const a = await wdFresh.refresh('t'), c = await wdFresh.refresh('t');
  return { a, c, stale: document.querySelectorAll('.fresh-stale').length, inCol: !!document.querySelector('.mq-col > .fresh-stale'), mark: window.__mark }; });
await pg.unrouteAll();
out.back = await pg.evaluate(async () => ({ ok: await wdFresh.refresh('t'), stale: document.querySelectorAll('.fresh-stale').length }));
/* 누른 받기(forced) — 폼 든 접이(mq-fold)를 편 채, 그리고 확인 상자를 연 채로도 칸을 간다(리뷰 I1) */
await pg.evaluate(() => { const d = document.querySelector('.mq-col details.mq-fold'); d.open = true; window.__col = document.querySelector('.mq-col'); });
await pg.evaluate(() => wdFresh.check('bar', true));
await pg.waitForFunction(() => document.querySelector('.mq-col') !== window.__col, null, { timeout: 5000 });
out.fold = await pg.evaluate(() => ({ mark: window.__mark, cols: document.querySelectorAll('.mq-col').length, bar: !!document.querySelector('.fr-bar') }));
await pg.locator('#mq-panel [data-mqcf-go]').first().click(); await wait(100);
out.cfOpen = await pg.evaluate(() => !!document.querySelector('#mq-panel .mq-cf.is-on'));
await pg.evaluate(() => { window.__col = document.querySelector('.mq-col'); return wdFresh.refresh('t', false); });
out.cfPlain = await pg.evaluate(() => document.querySelector('.mq-col') === window.__col);
await pg.evaluate(() => wdFresh.check('bar', true));
await pg.waitForFunction(() => document.querySelector('.mq-col') !== window.__col, null, { timeout: 5000 });
out.cf = await pg.evaluate(() => ({ mark: window.__mark, panel: document.getElementById('mq-panel') === window.__panel }));
await pg.goto(BASE + '/decisions?f=all#d' + DID); await wait(300);
out.hash = await pg.evaluate(() => ({ open: !!document.querySelector('#d' + location.hash.slice(2) + ' details.more[open]') }));
await pg.evaluate(() => { window.__mark = 3; window.__root = document.querySelector('[data-fresh-root]'); });
await pg.evaluate(() => wdFresh.check('push')); await wait(400);
out.hashPush = await pg.evaluate(() => ({ same: document.querySelector('[data-fresh-root]') === window.__root, bar: !!document.querySelector('.fr-bar') }));
await pg.locator('.fr-bar button').click();
await pg.waitForFunction(() => document.querySelector('[data-fresh-root]') !== window.__root, null, { timeout: 5000 });
out.hashBar = await pg.evaluate(() => ({ mark: window.__mark, bar: !!document.querySelector('.fr-bar'),
  open: !!document.querySelector('#d' + location.hash.slice(2) + ' details.more[open]') }));
await pg.goto(BASE + '/decisions'); await wait(300);
await pg.evaluate(() => { window.__mark = 2; window.__root = document.querySelector('[data-fresh-root]'); });
await pg.evaluate(() => wdFresh.check('back', false, true));
await pg.waitForFunction(() => document.querySelector('[data-fresh-root]') !== window.__root, null, { timeout: 5000 });
out.dec = await pg.evaluate(() => ({ mark: window.__mark, roots: document.querySelectorAll('[data-fresh-root]').length,
  chips: !!document.querySelector('[data-fresh-root] > .chips'), row: !!document.querySelector('[data-fresh-root] .dl-row') }));
await b.close();
console.log(JSON.stringify(out));
"""


@needs_browser
def test_regrow_in_a_browser_keeps_the_document(tmp_path):
    """실제 브라우저 — 머지 큐 받기는 `.mq-col` 만 갈고(`#mq-panel` 은 같은 원소, 고른 것을 다시 싣는다), 받기가 두 번 끊겨도
    경고 하나만 칸 안에 서고 다시 싣지 않는다. 결정 화면은 되살아난 뒤 받기(`check('back')`)가 뿌리만 간다(이슈 #20200 판 1)."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "갈기 감", size="M")
        rid = tracker.merge_req_create(conn, iid, "i9-g", "초록")
        tracker.merge_req_mark(conn, rid, "failed", "게이트 종료코드 1")
        did = tracker.add_decision(conn, iid, title="갈기 질문", body="b", options=["가", "나"], default_opt=1)   # 제안이 있어야 답 폼 든 접이가 선다
    finally:
        conn.close()
    js = tmp_path / "grow.mjs"
    js.write_text(_GROW_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as lc:
        p = subprocess.run(["node", str(js), lc.base, str(did)], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["errors"] == []
    assert got["mq"] == {"ok": True, "mark": 1, "panel": True, "col": True, "cols": 1, "tpl": got["mq"]["tpl"], "filled": True}
    assert got["mq"]["tpl"] >= 1
    assert got["fail"] == {"a": False, "c": False, "stale": 1, "inCol": True, "mark": 1}
    assert got["back"] == {"ok": True, "stale": 0}
    assert got["dec"] == {"mark": 2, "roots": 1, "chips": True, "row": True}
    # 누른 받기(리뷰 I1) — 편 접이·연 확인 상자를 넘어 간다. 누르지 않은 받기는 확인 상자에서 건너뛴다
    assert got["fold"] == {"mark": 1, "cols": 1, "bar": False}
    assert got["cfOpen"] is True and got["cfPlain"] is True
    assert got["cf"] == {"mark": 1, "panel": True}
    # `#d<번호>` 로 연 결정 화면 — 밀려온 변경은 줄로 미루고, 줄을 누르면 뿌리를 간 뒤 그 접이를 다시 편다
    assert got["hash"] == {"open": True}
    assert got["hashPush"] == {"same": True, "bar": True}
    assert got["hashBar"] == {"mark": 3, "bar": False, "open": True}


def test_mq_pressed_refresh_swaps_past_confirm_box_and_editing():
    """사람이 누른 받기(forced)는 옛 다시 싣기처럼 확인 상자·편집·폰 시트를 넘어 `.mq-col` 을 간다(리뷰 I1). 누르지 않은 받기는 그대로 건너뛴다."""
    o = _tick("""
        G.cf = {}; o.plainCf = await window.wdFresh.refresh('push', false); o.n0 = G.grows.length;
        o.cf = await window.wdFresh.refresh('bar', true); G.cf = null;
        G.active = {matches: function(s){ return s.indexOf('textarea') >= 0; }};
        o.edit = await window.wdFresh.refresh('bar', true); G.active = null;
        o.grows = G.grows.slice(); o.events = G.events.length; o.reloads = G.reloads;
    """)
    assert o == {"plainCf": False, "n0": 0, "cf": True, "edit": True, "grows": [".mq-col!", ".mq-col!"], "events": 2, "reloads": 0}


def test_mq_pressed_refresh_upgrades_the_fetch_in_flight():
    """30초 틱이 받는 중에 누른 받기가 오면 겹쳐 받지 않고 그 받기를 forced 로 올린다(리뷰 M1 — `growing` 에서 forced 를 버리지 않는다)."""
    o = _tick("""
        off = 31000; G.mode = 'hold'; tickFn(); await flush();
        var p = window.wdFresh.refresh('bar', true); o.grows = G.grows.slice();
        G.resolve(true); o.r = await p;
    """)
    assert o == {"grows": [".mq-col", ".mq-col!"], "r": True}


def test_mq_pressed_refresh_waits_for_a_send_then_fetches():
    """내리기를 보내는 중(pendN>0)이면 누른 받기는 줄을 세워 둔 채 미루고, 보내기가 끝나면 그때 받는다 — 누른 줄이 받지도 않고 사라지지 않는다."""
    o = _tick("""
        dismiss(5); o.pend = window.esqMq.now().pend;
        o.r = await window.wdFresh.refresh('bar', true); o.bars = G.bars.slice(); o.grows = G.grows.length;
        o.again = await window.wdFresh.refresh('bar', false); o.bars2 = G.bars.length;      // 줄의 한가함 받기도 줄을 다시 세운다
        G.defer.onSent(); await flush(); await flush();
        o.after = G.grows.slice(); o.events = G.events.slice();
        dismiss(6); G.defer.onUndo(); await flush(); o.undone = G.grows.length;               // 기다리는 누름이 없으면 받지 않는다
    """)
    # 미룸은 'later' — 실패(False)와 가른다(보는 저장소를 바꾼 뒤의 받기가 미룸을 실패로 읽고 되돌리지 않게, 이슈 #20179 판 4)
    assert o == {"pend": 1, "r": "later", "bars": ["bar"], "grows": 0, "again": "later", "bars2": 2,
                 "after": [".mq-col!"], "events": ["mp:swapped"], "undone": 1}


def test_mq_pressed_refresh_rides_the_replacing_fetch():
    """셸이 오래 멈춘 받기를 끊고 새로 받으면(다른 약속) 머지 큐는 새 받기를 탄다 — 끊긴 받기가 끝나도 쥔 자리를 놓지 않고,
    새 받기가 끝나면 놓는다. 칸 맞추기(mp:swapped)는 한 번이다(마지막 리뷰)."""
    o = _tick("""
        var res = [], calls = [];
        window.wdFresh.regrow = function(sel, forced){ calls.push(forced ? '!' : '.');
          return new Promise(function(r){ res.push(r); }); };
        off = 31000; tickFn(); await flush();
        var p = window.wdFresh.refresh('bar', true); o.calls = calls.slice();
        res[0](false); await flush(); await flush();
        tickFn(); off = 62000; tickFn(); await flush(); o.held = calls.length;          // 새 받기가 아직 쥐고 있다
        col = {id: 'col9'}; res[1](true); o.r = await p; await flush();
        o.events = G.events.slice(); o.observed = G.observed.slice(-1)[0];
        off = 93000; tickFn(); await flush(); o.after = calls.length;                   // 놓았다 — 다음 틱은 받는다
    """)
    assert o == {"calls": [".", "!"], "held": 2, "r": True, "events": ["mp:swapped"], "observed": "col9", "after": 3}


def test_mq_ignores_filtered_rows_and_the_filter_box_in_refresh():
    """필터가 숨긴 행(`data-wd-fout`)은 j/k·고른 것 패널에 안 닿고, 필터 칸에 치는 글·초점은 30초 갈기를 막지 않는다(이슈 #20485 Minor 1·I1).
    동작은 브라우저 하네스로 재고(보고서), 여기는 두 줄이 빠지지 않게 문장만 짚는다 — `vis` 와 `editing` 둘뿐이다."""
    src = ui.MQ_JS
    assert "!el.closest('[data-wd-fout]')" in src.split("function vis(el)", 1)[1].split("\n", 1)[0]
    assert "a.closest('[data-wd-fbar]')" in src.split("function editing()", 1)[1].split("function pendN", 1)[0]
