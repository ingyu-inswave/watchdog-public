"""폰 ＋ 단추의 부하(이슈 #20679·#20769·#20848) — 고리, 낱말, 숨, 「부하 넘침」, PC 여럿의 판 줄을 진짜 브라우저로 잰다.

판정(크기·문턱·낱말)은 `tests/test_fabload_js.py` 가 node 로 잰다. 여기서 보는 것은 화면이다 — 무엇이 보이고, 손가락 밑에 무엇이 있고, 무엇이
멈추고, 어느 문서가 `wd.fab.over` 를 적는가."""
import json
import os
import subprocess

import pytest

import ui
from helpers import inline_assets
from test_menucnt_js import PW, needs_browser

_LIVE = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const load = (l, o) => ({ box: '타워', cores: 24, l: [l, l, l], lv: l > 24 ? 'warn' : '', o: o || [] });
const MEM = [['mem', '메모리', '92%', 'warn']], HOT = [['temp', '온도', '91°', 'stop']];
let at = 1;
const b = await chromium.launch();
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 };

/* 문서 하나 — `S.load` 를 /menu-counts 로 낸다. S.hang 이면 답하지 않는다. 그 외 주소는 `pages` 의 이름 */
async function open(name, ctxOpts, S, hooks){
  const ctx = await b.newContext(ctxOpts);
  await ctx.route('**/*', async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname === '/menu-counts') {
      if (S.hang) return;
      const body = { at: ++at, n: {}, b: {} };
      if (S.load) body.load = S.load;
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
    }
    if (u.pathname === '/inbox') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P[name] });
    if (u.pathname === '/outer') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: S.outer });
    if (u.pathname.endsWith('.js')) return route.fulfill({ status: 200, contentType: 'text/javascript', body: '' });
    return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>x</p>' });
  });
  if (hooks && hooks.init) await ctx.addInitScript(hooks.init);
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(String(e)));
  await page.goto(ORIGIN + ((hooks && hooks.path) || '/inbox'));
  return { ctx, page, errs };
}
const settle = (page) => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
const applied = (page) => page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().v && document.querySelector('.fab.fl-on'));
/* 다음 답을 받아 그릴 때까지 */
async function again(page, S, load){
  S.load = load;
  await page.evaluate(() => wdMenuCnt.ask(true));
  await page.waitForFunction((l) => { const v = wdMenuCnt.load().v; return v && v.l && v.l[0] === l; }, load.l[0]);
  await settle(page);
}
const look = (page) => page.evaluate(() => {
  const $ = (s) => document.querySelector(s), cs = (s) => getComputedStyle($(s)), vis = (s) => { const e = $(s); return !!e && getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0; };
  const fab = $('.fab'), main = $('.fabmain'), w = $('.fabword'), v = $('.fabring .v'), before = getComputedStyle(main, '::before');
  const probe = document.createElement('i'); document.body.append(probe);
  const tone = (n) => { probe.style.color = 'var(' + n + ')'; return getComputedStyle(probe).color; };
  const out = { cls: [...fab.classList].filter((c) => c.startsWith('fl-')).sort(),
    ring: vis('.fabring'), word: vis('.fabword') ? w.textContent : '', wordCls: w.className,
    stroke: cs('.fabring .v').stroke, warn: tone('--warn'), muted: tone('--muted'), control: tone('--control-border'), danger: tone('--danger'),
    offset: v.style.strokeDashoffset, rim: before.content === 'none' ? 'none' : before.boxShadow, border: getComputedStyle(main).borderTopColor,
    dash: cs('.fabring .t').strokeDasharray, vop: cs('.fabring .v').opacity,
    aria: main.getAttribute('aria-label'), tog: $('#fabtog').getAttribute('aria-label'), title: main.title,
    over: localStorage.getItem('wd.fab.over'), anims: document.getAnimations().filter((a) => a.animationName === 'fab-br').length,
    all: document.getAnimations().filter((a) => a.playState === 'running').length };
  probe.remove();
  return out;
});
const stored = (page) => page.evaluate(() => localStorage.getItem('wd.fab.over'));

try {
  { /* 넘음 — 고리, 숨 세 번, 기억. 같은 저장소에서 다시 열면 숨 쉬지 않는다 */
    const S = { load: load(51.6) }, { ctx, page, errs } = await open('all', PHONE, S);
    await applied(page); await page.waitForTimeout(700);      /* 첫 답의 전환(600ms)이 끝난 뒤 */
    out.over = await look(page);
    out.halo = await page.evaluate(() => document.getAnimations().filter((a) => a.animationName === 'fab-br').map((a) => a.effect.getTiming()).map((t) => [t.iterations, t.duration])[0] || null);
    await page.evaluate(() => document.getAnimations().forEach((a) => a.finish())); await settle(page);
    out.after = await look(page);
    await page.tap('.fabmain'); await page.waitForFunction(() => document.querySelector('#fabtog').checked); await settle(page);
    out.open = await look(page);
    await page.evaluate(() => { const t = document.querySelector('#fabtog'); t.checked = false; t.dispatchEvent(new Event('change')); }); await settle(page);
    out.closed = await look(page);
    await again(page, S, load(96.5)); await page.waitForTimeout(700);
    out.four = await look(page);
    const p2 = await ctx.newPage(); await p2.goto(ORIGIN + '/inbox'); await applied(p2); await settle(p2);
    out.second = await look(p2);
    out.errs = errs; await ctx.close(); }

  { /* 낮음 — 회색, 열린 둘레, 아무것도 안 움직인다. 그 뒤 메모리 주의, 온도 위험 */
    const S = { load: load(3.1) }, { ctx, page } = await open('all', PHONE, S);
    await applied(page); await settle(page); await page.waitForTimeout(700);
    out.low = await look(page);
    await again(page, S, load(3.1, MEM)); await page.waitForTimeout(700); out.mem = await look(page);
    await again(page, S, load(3.2, HOT)); out.temp = await look(page);
    await ctx.close(); }

  { /* 값 없음 — 답이 안 온다 */
    const S = { hang: true }, { ctx, page } = await open('all', PHONE, S);
    await page.waitForSelector('.fab.fl-none', { state: 'attached' }); await settle(page);
    out.wait = await look(page); await ctx.close(); }

  { /* 서버가 못 읽었다 */
    const S = { load: { box: '타워', fail: ['못 읽음', '수집기 응답 없음'], o: [] } }, { ctx, page } = await open('all', PHONE, S);
    await page.waitForFunction(() => wdMenuCnt.load().v && document.querySelector('.fab.fl-none')); await settle(page);
    out.fail = await look(page); await ctx.close(); }

  for (const mode of ['off', 'fab']) { /* 설정 */
    const S = { load: load(51.6, MEM) }, { ctx, page } = await open(mode, PHONE, S);
    await page.waitForFunction(() => wdMenuCnt.load().v); await settle(page);
    out[mode] = await look(page);
    await ctx.close(); }

  { /* 숨은 동안 넘었다 — 다시 보일 때 쉰다. 그 사이 내려오면 안 쉰다 */
    const S = { load: load(3.1) }, { ctx, page } = await open('all', PHONE, S);
    await applied(page);
    await page.evaluate(() => document.body.classList.add('navhide'));
    await again(page, S, load(51.6)); out.deferHidden = await look(page);
    await page.evaluate(() => document.body.classList.remove('navhide')); await settle(page);
    out.deferShown = await look(page);
    await ctx.close();
    /* 숨은 채 넘고 그대로 다른 화면으로 — 다음 화면의 ＋ 가 한 번만 쉰다 */
    const O = { load: load(3.1) }, o = await open('all', PHONE, O);
    await applied(o.page);
    await o.page.evaluate(() => document.body.classList.add('navhide')); await again(o.page, O, load(51.6));
    for (const k of ['owed', 'owedOnce']) { await o.page.goto(ORIGIN + '/inbox'); await applied(o.page); await settle(o.page); out[k] = await look(o.page); }
    await o.ctx.close();
    const T = { load: load(3.1) }, t = await open('all', PHONE, T);
    await applied(t.page);
    await t.page.evaluate(() => document.body.classList.add('navhide'));
    await again(t.page, T, load(51.6)); await again(t.page, T, load(3.2));
    await t.page.evaluate(() => document.body.classList.remove('navhide')); await settle(t.page);
    out.deferDown = await look(t.page);
    await t.ctx.close(); }

  { /* 판이 펴진 동안 넘었다 — 닫으면 쉰다 */
    const S = { load: load(3.1) }, { ctx, page } = await open('all', PHONE, S);
    await applied(page);
    await page.tap('.fabmain'); await page.waitForFunction(() => document.querySelector('#fabtog').checked);
    await again(page, S, load(51.6)); out.panelHeld = await look(page);
    await page.tap('.fabmain'); await page.waitForFunction(() => !document.querySelector('#fabtog').checked); await settle(page);
    out.panelShut = await look(page);
    await ctx.close(); }

  for (const [name, opts] of [['desk', { viewport: { width: 1280, height: 800 } }], ['narrow', { viewport: { width: 800, height: 800 } }]]) {
    const S = { load: load(51.6, MEM) }, { ctx, page } = await open('all', opts, S);
    await page.waitForFunction(() => wdMenuCnt.load().v); await settle(page);
    await page.evaluate(() => document.body.classList.add('navhide')); await page.waitForTimeout(400);
    out[name] = await page.evaluate(() => ({
      hidden: ['.fabhalo', '.fabring', '.fabword'].map((s) => getComputedStyle(document.querySelector(s)).display),
      aria: document.querySelector('.fabmain').getAttribute('aria-label'), tog: document.querySelector('#fabtog').getAttribute('aria-label'),
      cls: [...document.querySelector('.fab').classList].filter((c) => c.startsWith('fl-')), over: localStorage.getItem('wd.fab.over') }));
    await ctx.close(); }

  { /* 움직임 줄이기 */
    const S = { load: load(51.6) }, { ctx, page } = await open('all', { ...PHONE, reducedMotion: 'reduce' }, S);
    await applied(page); await settle(page);
    out.reduced = await look(page); await ctx.close(); }

  /* 안 그려진 문서(폭 0 칸, 가린 칸)는 기억을 적지 않는다. 보이는 칸은 적는다 */
  for (const [name, css] of [['zero', 'width:0;height:0;border:0'], ['hiddenFrame', 'visibility:hidden;width:390px;height:600px'], ['seen', 'width:390px;height:600px']]) {
    const S = { load: load(51.6), outer: '<!doctype html><meta name="viewport" content="width=device-width"><iframe src="/inbox" style="' + css + '"></iframe>' };
    const { ctx, page } = await open('all', PHONE, S, { path: '/outer' });
    let f;
    for (let i = 0; i < 100 && !(f = page.frames().find((x) => x.url().endsWith('/inbox'))); i++) await page.waitForTimeout(20);
    await f.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().v && window.wdFabLoad);
    await page.waitForTimeout(200);
    out[name] = { over: await stored(page), breathe: await f.evaluate(() => document.querySelector('.fab').classList.contains('fl-breathe')) };
    await ctx.close(); }

  { /* 대화 — ＋ 가 숨은 화면이라 숨을 안 쓴다 */
    const S = { load: load(51.6) }, { ctx, page } = await open('talk', PHONE, S);
    await page.waitForFunction(() => wdMenuCnt.load().v && document.querySelector('.fab.fl-on')); await settle(page);
    out.talk = await look(page); out.talkMain = await page.evaluate(() => document.querySelector('.fabmain').getClientRects().length);
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def seen(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(ui, "_FAB", ui.fab_shell())
        mp.setattr(ui, "hotkeys_on", lambda: False)
        rows = "".join(f'<div id="row{i}" style="height:40px">글 {i}</div>' for i in range(60))
        pages = {}
        for name in ("all", "fab", "off"):
            ui.set_fab(name, "1", "1")
            pages[name] = ui.page("인박스", rows, active="/inbox")
        ui.set_fab("all", "1", "1")
        pages["talk"] = ui.page("대화", f'<style>{ui.TALK_CSS}</style><div id="sessionchat" class="talk"><div style="flex:1"></div>'
                                       '<div class="sc-dockwrap" style="height:96px">작성 줄</div></div>', active="/talk")
        pages = {k: inline_assets(v) for k, v in pages.items()}
    finally:
        mp.undo()
    d = tmp_path_factory.mktemp("fabload")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    (d / "run.mjs").write_text(_LIVE.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(d / "run.mjs"), str(d / "pages.json")], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _px(shadow):
    return float(shadow.split("px")[3]) if shadow != "none" else 0.0      # 「색 x y blur spread inset」


def test_markup_carries_the_settings_and_the_drawing_nodes(monkeypatch):
    monkeypatch.setattr(ui, "_FAB", ui.fab_shell())
    ui.set_fab("fab", "0", "1")
    html = ui.fab_html()
    assert '<div class="fab" data-load="fab" data-breath="0" data-users="1" data-pcs="side">' in html
    main = html[html.index('<label class="fabmain"'):html.index("</label>", html.index('<label class="fabmain"'))]
    for part in ('class="fabhalo" aria-hidden="true"', 'class="fabring" viewBox="0 0 48 48" aria-hidden="true"',
                 'class="fabword" aria-hidden="true" hidden'):
        assert part in main
    assert "fabgauge" not in html


@needs_browser
def test_over_load_closes_the_ring_in_warning_colour_and_names_it(seen):
    o = seen["over"]
    assert seen["errs"] == []
    assert o["cls"] == ["fl-breathe", "fl-on", "fl-over", "fl-ring"] and o["ring"] and o["word"] == ""
    assert o["stroke"] == o["warn"] and float(o["offset"].rstrip("px")) == 0
    assert round(_px(o["rim"]), 1) == 10.4 and o["border"] == "rgba(0, 0, 0, 0)"
    assert o["aria"] == o["tog"] == o["title"] == "빠른 액션"      # 띠가 함께 서면 수는 띠의 이름이 말한다
    assert int(o["over"]) > 0
    assert round(_px(seen["four"]["rim"])) == 13


@needs_browser
def test_it_breathes_three_times_once_and_then_stands_still(seen):
    assert seen["halo"] == [3, 2000]
    assert seen["after"]["cls"] == ["fl-on", "fl-over", "fl-ring"] and seen["after"]["anims"] == 0 and seen["after"]["all"] == 0
    assert "fl-breathe" not in seen["second"]["cls"] and seen["second"]["anims"] == 0   # 방금 다른 화면에서 봤다
    assert "fl-breathe" not in seen["closed"]["cls"]


@needs_browser
def test_open_panel_shows_the_plain_cross_button(seen):
    o = seen["open"]
    assert not o["ring"] and o["word"] == "" and o["rim"] == "none" and o["border"] == o["control"]
    assert seen["closed"]["ring"]


@needs_browser
def test_low_load_is_grey_open_and_idle(seen):
    o = seen["low"]
    assert o["cls"] == ["fl-on", "fl-ring"] and o["stroke"] == o["muted"] and float(o["offset"].rstrip("px")) == 88
    assert _px(o["rim"]) == 0 and o["all"] == 0 and o["over"] is None


@needs_browser
def test_another_value_speaks_with_a_word_not_with_the_ring(seen):
    m, t = seen["mem"], seen["temp"]
    assert m["word"] == "메모리" and m["stroke"] == m["muted"] and "fl-over" not in m["cls"]
    assert m["aria"] == "빠른 액션 — 메모리 주의" and t["aria"] == "빠른 액션 — 온도 위험"
    assert t["word"] == "온도" and "fl-stop" in t["wordCls"]


@needs_browser
def test_without_a_value_the_ring_is_dashed(seen):
    w, f = seen["wait"], seen["fail"]
    assert w["cls"] == ["fl-none", "fl-on", "fl-ring"] and w["dash"] != "none" and w["vop"] == "0" and w["word"] == ""
    assert w["aria"] == "빠른 액션"
    assert f["word"] == "못 읽음" and f["aria"] == "빠른 액션 — 부하 못 읽음"


@needs_browser
def test_off_is_the_old_button_and_fab_keeps_the_full_name(seen):
    off = seen["off"]
    assert not off["ring"] and off["word"] == "" and off["cls"] == [] and off["rim"] == "none" and off["over"] is None
    assert off["aria"] == off["tog"] == "빠른 액션" and off["border"] == off["control"]
    f = seen["fab"]
    assert f["ring"] and f["word"] == "메모리"
    assert f["aria"] == f["title"] == "빠른 액션 — 부하 51.6, 24코어, 주의, 작업 28개쯤이 기다린다. 메모리 92% 주의"


@needs_browser
def test_a_breath_waits_until_the_button_is_back(seen):
    assert "fl-breathe" not in seen["deferHidden"]["cls"] and "fl-breathe" in seen["deferShown"]["cls"]
    assert "fl-breathe" not in seen["deferDown"]["cls"]
    assert "fl-breathe" in seen["owed"]["cls"] and "fl-breathe" not in seen["owedOnce"]["cls"]
    assert "fl-breathe" not in seen["panelHeld"]["cls"] and "fl-breathe" in seen["panelShut"]["cls"]


@needs_browser
@pytest.mark.parametrize("name", ["desk", "narrow"])
def test_desktop_and_narrow_mouse_window_are_unchanged(seen, name):
    d = seen[name]
    assert d["hidden"] == ["none"] * 3 and d["aria"] == d["tog"] == "빠른 액션" and d["cls"] == [] and d["over"] is None


@needs_browser
def test_reduced_motion_keeps_the_picture_without_moving(seen):
    r = seen["reduced"]
    assert r["cls"] == ["fl-on", "fl-over", "fl-ring"] and r["all"] == 0 and r["ring"]


@needs_browser
def test_a_document_that_is_not_drawn_does_not_spend_the_breath(seen):
    assert seen["zero"] == {"over": None, "breathe": False}
    assert seen["hiddenFrame"] == {"over": None, "breathe": False}
    assert seen["seen"]["over"] is not None and seen["seen"]["breathe"]


@needs_browser
def test_on_the_talk_screen_the_button_is_hidden_and_does_not_breathe(seen):
    assert seen["talkMain"] == 0 and "fl-breathe" not in seen["talk"]["cls"]


# ── ＋ 판의 부하 줄과 많이 쓰는 것, 안내(Task 5) ──
_PANEL = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const load = (l, o, box) => ({ box: box || '타워', cores: 24, l: [l, l + 2, l], lv: l > 24 ? 'warn' : '', o: o || [] });
const MEM = [['mem', '메모리', '92%', 'warn']], TOP = [{ kind: 'issue', n: 2636, t: '<b>"x', cpu: 7.7 }, { kind: 'free', n: null, t: '이슈 없는 세션', cpu: 1.2 }];
const READY = { state: 'ready', use: 23.5, top: TOP }, BUSY = { state: 'measuring', use: null, top: [] };
let at = 1;
const b = await chromium.launch();
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 };
/* S.load 는 /menu-counts, S.users 는 /issues/load?users=1 의 답(null 이면 500), S.asked 는 물은 때 */
async function open(name, S, o){
  o = o || {}; S.asked = [];
  const ctx = await b.newContext({ ...PHONE, ...(o.ctx || {}) });
  await ctx.route('**/*', async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname.endsWith('/menu-counts')) {
      if (S.hang) return;
      if (S.gate) await S.gate;
      const body = { at: ++at, n: {}, b: {} };
      if (S.load) body.load = S.load;
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
    }
    if (u.pathname.endsWith('/issues/load')) {
      S.asked.push(u.search);
      return S.users ? route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(S.users) }) : route.fulfill({ status: 500, body: '' });
    }
    if (u.pathname === '/inbox' || (S.infra && u.pathname === '/infra')) return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P[name] });
    if (u.pathname.endsWith('.js')) return route.fulfill({ status: 200, contentType: 'text/javascript', body: '' });
    return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>x</p>' });
  });
  if (!o.fresh) await ctx.addInitScript(() => { for (const k of ['wd.fab.hint', 'wd.fab.moved', 'wd.load.strip']) localStorage.setItem(k, '1'); });
  /* 물은 때를 쪽의 시계로 적는다 — 가짜 시계도 진짜 시간만큼 함께 흘러, 바쁜 기계에서는 밖에서 센 횟수로 사이를 못 잰다 */
  await ctx.addInitScript(() => { const f = window.fetch; window.__at = []; window.fetch = function(u){ if (String(u).includes('/issues/load')) window.__at.push(Date.now()); return f.apply(this, arguments); }; });
  const page = await ctx.newPage();
  if (o.clock) await page.clock.install();
  S.errs = []; page.on('pageerror', (e) => S.errs.push(String(e)));
  await page.goto(ORIGIN + '/inbox');
  if (!S.hang && !S.gate) await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().t);
  return { ctx, page };
}
const tapOpen = async (page) => { await page.tap('.fabmain'); await page.waitForFunction(() => document.querySelector('#fabtog').checked); };
async function again(page, S, l){
  S.load = l;
  await page.evaluate(() => wdMenuCnt.ask(true));
  await page.waitForFunction((x) => { const v = wdMenuCnt.load().v; return v && v.l && v.l[0] === x; }, l.l[0]);
}
const see = (page) => page.evaluate(() => {
  const $ = (s) => document.querySelector(s), vis = (e) => !!e && e.getClientRects().length > 0, t = (e) => e.innerText.replace(/\s+/g, ' ').trim();
  const box = $('.fabacts'), row = $('.fabload-row'), us = $('.fabload-users');
  return { h: box.offsetHeight, on: $('#fabtog').checked, row: vis(row) ? t($('.fabld-1')) : '', sub: vis(row) ? t($('.fabld-2')) : '', aria: row ? row.getAttribute('aria-label') : '',
    href: row ? row.getAttribute('href') : '', o: [...document.querySelectorAll('.fabld-o')].filter(vis).map((e) => [t(e.lastChild), e.className.replace('fabld-o', '').trim(), vis(e.firstChild)]),
    users: vis(us), uh: vis(us) ? $('.fabld-list').offsetHeight : 0, head: vis(us) ? t($('.fabld-uh')) : '', list: vis(us) ? t($('.fabld-list')) : '',
    iss: [...document.querySelectorAll('a.fabact.fabload-iss')].map((a) => [a.getAttribute('href'), a.getAttribute('aria-label'), a.querySelectorAll('b').length, a.offsetHeight]),
    hint: vis($('.fabhint')) ? [...document.querySelectorAll('.fabhint [data-h]')].filter(vis).map(t) : [],
    order: [...box.children].filter((e) => /fabhint|fabload|fabany|fabhere/.test(e.className)).map((e) => e.className.replace('fabsec ', '')),
    bar: vis($('.fabld-bar')) ? $('.fabld-bar').className : '', scroll: [box.scrollTop, box.scrollHeight - box.clientHeight], top: box.getBoundingClientRect().top,
    wide: box.scrollWidth - box.clientWidth, cut: [...document.querySelectorAll('.fabld-1,.fabld-2>span,.fabld-1>b')].some((e) => e.scrollWidth > e.clientWidth + 1),
    state: history.state };
});
const P0 = { bubbles: true, isPrimary: true, pointerId: 7, pointerType: 'touch' };
const down = (page) => page.evaluate((o) => { const m = document.querySelector('label.fabmain'), a = m.getBoundingClientRect(); m.dispatchEvent(new PointerEvent('pointerdown', { ...o, clientX: a.left + 20, clientY: a.top + 20 })); }, P0);
const move = (page, sel) => page.evaluate(([o, sel]) => { const c = document.querySelector(sel).getBoundingClientRect(), p = { ...o, clientX: c.left + c.width / 2, clientY: c.top + c.height / 2 };
  document.dispatchEvent(new PointerEvent('pointermove', p)); const e = document.querySelector('.fabacts .hov'); return e ? e.className + '|' + Math.round(e.getBoundingClientRect().top) : ''; }, [P0, sel]);
const up = (page) => page.evaluate((o) => document.dispatchEvent(new PointerEvent('pointerup', o)), P0);

try {
  { /* 손이 닿은 때 쌓은 칸은 브라우저가 뒤로 가기에서 건너뛴다(앱이 나간다) — 처음이든 두 번째든 떼는 순간 쌓는다 */
    const S = { load: load(3), users: READY }, { ctx, page } = await open('all', S);
    await page.evaluate(() => { let up = false; window.addEventListener('pointerdown', () => { up = false; }, true); window.addEventListener('pointerup', () => { up = true; }, true);
      window.__p = []; const f = history.pushState; history.pushState = function(){ window.__p.push(up); return f.apply(this, arguments); }; });
    out.first = [];
    for (let i = 1; i <= 2; i++) {
      await tapOpen(page); await page.waitForFunction((n) => window.__p.length === n, i); const st = await page.evaluate(() => history.state);
      await page.goBack(); await page.waitForFunction(() => !document.querySelector('#fabtog').checked);
      out.first.push([st, await page.evaluate(() => location.pathname)]);
    }
    out.firstUp = await page.evaluate(() => window.__p); await ctx.close();
  }
  { /* 바쁜 폰 — 손을 뗀 뒤 0.7초 늦게 온 click 이 방금 편 판을 닫지 않는다. 글쇠의 click 은 그대로 듣는다 */
    const S = { load: load(3), users: READY }, { ctx, page } = await open('all', S);
    out.late = await page.evaluate(async () => {
      const m = document.querySelector('label.fabmain'), t = document.querySelector('#fabtog'), a = m.getBoundingClientRect(), o = { bubbles: true, cancelable: true, isPrimary: true, pointerId: 9, pointerType: 'touch', clientX: a.left + 20, clientY: a.top + 20 };
      m.dispatchEvent(new PointerEvent('pointerdown', o)); m.dispatchEvent(new PointerEvent('pointerup', o)); await new Promise((r) => setTimeout(r, 700));
      m.dispatchEvent(new MouseEvent('click', { ...o, detail: 1 })); const after = t.checked;
      m.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 0 })); return [after, t.checked];
    });
    await ctx.close();
  }
  { /* 폭 360 의 폰, 이름을 안 정한 기계 — 막대가 먼저 줄고 이름은 안 잘린다 */
    const S = { load: load(55.1, [], '이 머신'), users: READY }, { ctx, page } = await open('all', S, { ctx: { viewport: { width: 360, height: 690 } } });
    await tapOpen(page); out.slim = await see(page);
    /* 1px 도 안 되게 모자라도 말줄임이 선다 — scrollWidth 는 반올림이라 글의 폭을 소수로 잰다 */
    out.slim.room = await page.evaluate(() => { const b = document.querySelector('.fabld-1>b'), r = document.createRange(); r.selectNodeContents(b); return b.getBoundingClientRect().width - r.getBoundingClientRect().width; });
    await ctx.close();
  }
  { /* 넘은 채 편다 — 그 뒤 내려와도, 다시 넘어도 높이가 같다. 한 번 받으면 다시 안 묻는다 */
    const S = { load: load(51.6), users: READY }, { ctx, page } = await open('all', S, { clock: true });
    await tapOpen(page); out.overFirst = await see(page);
    await page.waitForSelector('.fabload-iss'); out.over = await see(page);
    await again(page, S, load(9.8)); out.overDown = await see(page);
    await again(page, S, load(51.7, MEM)); out.overMem = await see(page);
    await page.clock.runFor(20000); out.askedReady = S.asked.slice();
    await page.goBack(); await page.waitForFunction(() => !document.querySelector('#fabtog').checked);
    out.backUrl = page.url(); out.back = await see(page); out.errs = S.errs;
    await ctx.close(); }
  { /* 안 넘은 채 편 뒤 넘는다. 미는 중에도 */
    const S = { load: load(9.8, MEM), users: READY }, { ctx, page } = await open('all', S);
    await down(page); await page.waitForTimeout(350); out.low = await see(page);
    out.hov1 = await move(page, '.fabload-row');
    await again(page, S, load(51.6)); out.lowOver = await see(page);
    out.hov2 = await move(page, '.fabload-row');
    await again(page, S, load(9.9, [['temp', '온도', '91°', 'stop'], ...MEM])); out.lowMore = await see(page);
    out.askedLow = S.asked.length;
    await up(page); await page.waitForURL('**/infra#cpu'); out.slid = page.url();
    await ctx.close(); }
  for (const [how, at] of [['tap', '/infra'], ['slide', '/infra'], ['stage', '/infra?wdstage=1']]) { /* 현황에서 누르면 같은 화면 안의 자리로 간다. 뒤로 한 번이면 앞 화면이다 */
    const S = { load: load(51.6), users: READY, infra: true }, { ctx, page } = await open('all', S);
    await page.goto(ORIGIN + at); if (how === 'stage') await page.evaluate(() => document.querySelector('.fabtog') && document.addEventListener('click', (e) => { const a = e.target.closest('.fabload-row'); if (a) a.search = '?wdstage=1'; }, true)); await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().v);
    if (how !== 'slide') { await tapOpen(page); await page.waitForTimeout(350); await page.tap('.fabload-row'); }
    else { await down(page); await page.waitForTimeout(350); await move(page, '.fabload-row'); await up(page); }
    await page.waitForTimeout(500); const w = [page.url().replace(ORIGIN, ''), (await see(page)).on];
    await page.goBack(); await page.waitForTimeout(300); w.push(page.url().replace(ORIGIN, ''));
    out['infra-' + how] = w; await ctx.close(); }
  { /* 이슈 줄로 밀어서 뗀다 */
    const S = { load: load(51.6), users: READY }, { ctx, page } = await open('all', S);
    await down(page); await page.waitForSelector('.fabload-iss'); await page.waitForTimeout(350);
    await move(page, '.fabload-iss'); await up(page); await page.waitForURL('**/issues/2636'); out.slidIss = page.url();
    await page.goBack(); await page.waitForURL('**/inbox'); out.returned = (await see(page)).on;
    await ctx.close(); }
  { /* 하나, 빈 목록 */
    for (const [k, top] of [['one', TOP.slice(0, 1)], ['empty', []]]) {
      const S = { load: load(51.6), users: { ...READY, top } }, { ctx, page } = await open('all', S);
      await tapOpen(page); await page.waitForFunction(() => !document.querySelector('.fabld-wait')); out[k] = await see(page); await ctx.close(); } }
  { /* 재는 중이 이어진다, 답이 실패한다 — 다섯 번에 멈춘다 */
    for (const [k, users] of [['busy', BUSY], ['bad', null]]) {
      const S = { load: load(51.6), users }, { ctx, page } = await open('all', S, { clock: true });
      await tapOpen(page); await page.waitForFunction(() => !!document.querySelector('.fabld-wait'));
      out[k + 'First'] = await see(page);
      for (let i = 0; i < 120 && S.asked.length < 5; i++) { await page.waitForTimeout(60); await page.clock.runFor(500); }
      await page.waitForFunction(() => !document.querySelector('.fabld-wait')); await page.clock.runFor(20000);
      out[k + 'At'] = await page.evaluate(() => __at); out[k + 'N'] = S.asked.length; out[k] = await see(page); await ctx.close(); } }
  { /* 재는 중에 닫으면 멈춘다. 다시 펴면 새로 묻는다 */
    const S = { load: load(51.6), users: BUSY }, { ctx, page } = await open('all', S, { clock: true });
    await tapOpen(page); for (let j = 0; j < 100 && !S.asked.length; j++) await page.waitForTimeout(20);
    await page.waitForTimeout(60);
    await page.tap('.fabmain'); await page.waitForFunction(() => !document.querySelector('#fabtog').checked);
    out.shutAt = S.asked.length; await page.clock.runFor(20000); out.shutN = S.asked.length;
    S.users = READY; await tapOpen(page); await page.waitForSelector('.fabload-iss'); out.reopenN = S.asked.length;
    await ctx.close(); }
  { /* 설정 — 많이 쓰는 것 끔, 부하 표시 끔 */
    const S = { load: load(51.6), users: READY }, { ctx, page } = await open('nousers', S);
    await tapOpen(page); await page.waitForTimeout(300); out.nousers = await see(page); out.nousersN = S.asked.length; await ctx.close();
    const T = { load: load(9.8), users: READY }, t = await open('off', T, { fresh: true });
    await tapOpen(t.page); out.off = await see(t.page);
    await again(t.page, T, load(12.1)); out.offNext = await see(t.page); await t.ctx.close(); }
  { /* 답에 load 가 없다(옛 서버), 답이 안 온다, 못 읽는다 */
    const S = { users: READY }, { ctx, page } = await open('all', S, { fresh: true });
    await tapOpen(page); out.none = await see(page); await ctx.close();
    const T = { hang: true }, t = await open('all', T); await tapOpen(t.page); out.wait = await see(t.page); await t.ctx.close();
    const F = { load: { box: '타워', fail: ['못 읽음', '수집기 응답 없음, 마지막 값 03:41'], o: MEM } }, f = await open('all', F); await tapOpen(f.page); out.fail = await see(f.page); await f.ctx.close(); }
  { /* 첫 답 앞에 편 판 — 답이 오면 다른 PC 의 줄이 선다(이슈 #20676) */
    let go; const gate = new Promise((r) => { go = r; });
    const S = { load: { ...load(9.8), pcs: [{ n: 'w1', l: 1.5, c: 8, lv: '', o: [] }, { n: 'w2', why: '닿지 않는다' }] }, gate, users: READY };
    const { ctx, page } = await open('all', S);
    const rows = () => page.evaluate(() => [...document.querySelectorAll('.fabload a.fabload-row')].map((a) => [a.getAttribute('href'), a.innerText.replace(/\s+/g, ' ').trim()]));
    await tapOpen(page); out.farEarly = await rows(); go();
    await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().v); await page.waitForTimeout(100); out.farLate = await rows();
    await page.evaluate(() => wdMenuCnt.ask(true)); await page.waitForTimeout(200); out.farAgain = await rows(); await ctx.close(); }
  { /* 안내(고리만) — 처음엔 두 줄, 한 칸 누르면 둘 다 적는다. 앞의 것만 본 사람은 고리 줄만. 띠의 열쇠는 안 보고 안 적는다 */
    const S = { load: load(9.8, null, '사무실 PC'), users: READY }, { ctx, page } = await open('fab', S, { fresh: true });
    await tapOpen(page); out.hint = await see(page);
    out.hintMoved = await page.evaluate(() => { const e = document.querySelector('.fabhint [data-h="moved"]'); return [e.hidden, e.textContent]; });
    await page.tap('.fabload-row'); await page.waitForURL('**/infra#cpu');
    out.keys = await page.evaluate(() => ['wd.fab.hint', 'wd.fab.moved', 'wd.load.strip'].map((k) => localStorage.getItem(k)));
    await page.goto(ORIGIN + '/inbox'); await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().v); await tapOpen(page); out.hintAgain = await see(page);
    await page.evaluate(() => localStorage.removeItem('wd.fab.moved')); await page.tap('.fabmain'); await tapOpen(page); out.hintRing = await see(page);
    await ctx.close(); }
  { /* 안내(띠) — 고리 안내를 이미 본 사람에게도 한 번 선다 */
    const S = { load: load(9.8), users: READY }, { ctx, page } = await open('top', S, { fresh: true });
    await page.evaluate(() => { localStorage.setItem('wd.fab.hint', '1'); localStorage.setItem('wd.fab.moved', '1'); });
    await tapOpen(page); out.strip = await see(page);
    await page.tap('.fabload-row'); await page.waitForURL('**/infra#cpu');
    out.stripKey = await page.evaluate(() => localStorage.getItem('wd.load.strip'));
    await page.goto(ORIGIN + '/inbox'); await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().v); await tapOpen(page); out.stripAgain = await see(page);
    await ctx.close(); }
  { /* 작은 폰에서 긴 판 — 바닥이 보이게 열린다 */
    const S = { load: load(51.6, [['temp', '온도', '91°', 'stop'], ['disk', '디스크 /', '87%', 'warn'], ...MEM, ['cpu', 'CPU', '못 읽음', 'off']]), users: READY };
    const { ctx, page } = await open('all', S, { fresh: true, ctx: { viewport: { width: 360, height: 640 } } });
    await tapOpen(page); await page.waitForSelector('.fabload-iss'); out.small = await see(page); await ctx.close(); }
  { /* 데스크톱 — 부하 줄도 안내도 없고 묻지 않는다 */
    const S = { load: load(51.6), users: READY }, { ctx, page } = await open('all', S, { fresh: true, ctx: { viewport: { width: 1280, height: 800 }, hasTouch: false, isMobile: false } });
    await page.click('.fabmain'); await page.waitForTimeout(200); out.desk = await see(page); out.deskN = S.asked.length; await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def panel(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(ui, "_FAB", ui.fab_shell())
        mp.setattr(ui, "hotkeys_on", lambda: False)
        # 아이콘 폰트를 안 싣는 시험이라 이름 글자(`check_circle`)가 칸을 넘친다 — 폭을 재려면 아이콘 폭으로 묶는다
        rows = '<style>.fabacts .msr{max-width:1.2em;overflow:hidden}</style>' + "".join(f'<div style="height:40px">글 {i}</div>' for i in range(60))
        acts = [(f"k{i}", f"칸 {i}", ic, f"/k{i}") for i, ic in enumerate(("edit", "flag", "tune", "chat", "push_pin", "more_horiz", "check_circle"))]
        pages = {}
        for name, args in (("all", ("all", "1", "1")), ("nousers", ("all", "1", "0")), ("off", ("off", "1", "1")), ("fab", ("fab", "1", "1")),
                           ("top", ("top", "1", "1"))):
            ui.set_fab(*args)
            pages[name] = inline_assets(ui.page("인박스", rows, active="/inbox", acts=acts))
    finally:
        mp.undo()
    d = tmp_path_factory.mktemp("fabpanel")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    (d / "run.mjs").write_text(_PANEL.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(d / "run.mjs"), str(d / "pages.json")], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_panel_stands_the_load_row_then_the_users_on_top(panel):
    o = panel["over"]
    assert panel["errs"] == []
    assert o["order"] == ["fabhint", "fabload", "fabany", "fabhere"]
    assert o["row"] == "타워 부하 priority_high 51.6 / 24코어 주의" and o["sub"] == "작업 28개쯤이 차례를 기다린다 · 내려가는 중"
    assert o["href"] == "/infra#cpu" and o["aria"] == "타워 부하 51.6, 24코어, 주의, 작업 28개쯤이 기다린다. 내려가는 중. 누르면 현황 성능"
    assert o["head"] == "많이 쓰는 것 둘이 8.9 / 전체 23.5코어"
    assert [i[0] for i in o["iss"]] == ["/issues/2636", "/infra#cpu"] and [i[3] for i in o["iss"]] == [44, 44]
    assert o["wide"] == 0 and not o["cut"]


@needs_browser
def test_the_back_step_is_left_when_the_finger_lifts(panel):
    assert panel["firstUp"] == [True, True] and panel["first"] == [[{"fab": 1}, "/inbox"]] * 2


@needs_browser
def test_a_late_click_does_not_shut_the_panel_it_opened(panel):
    assert panel["late"] == [True, False]


@needs_browser
def test_a_slim_phone_shows_the_whole_box_name(panel):
    d = panel["slim"]
    assert d["row"].startswith("이 머신 부하") and d["bar"] and d["room"] >= 0 and d["wide"] <= 0


@needs_browser
def test_a_title_is_drawn_as_letters(panel):
    o = panel["over"]
    assert '<b>"x' in o["list"] and o["iss"][0][1] == '#2636 <b>"x, 7.7코어' and o["iss"][0][2] == 0


@needs_browser
def test_height_is_held_while_the_load_crosses_the_line(panel):
    first = panel["overFirst"]
    assert first["users"] and first["uh"] == 88
    assert first["h"] == panel["over"]["h"] == panel["overDown"]["h"] == panel["overMem"]["h"]
    down = panel["overDown"]
    assert down["row"] == "타워 부하 9.8 / 24코어" and down["sub"].startswith("14코어쯤 비어 있다") and down["users"]
    assert panel["overMem"]["o"] == []                       # 편 뒤에 생긴 주의는 줄을 더하지 않는다
    assert "메모리 92% 주의" in panel["overMem"]["aria"]


@needs_browser
def test_height_and_the_cell_under_the_finger_stay_while_sliding(panel):
    low, over, more = panel["low"], panel["lowOver"], panel["lowMore"]
    assert low["h"] == over["h"] == more["h"] and not over["users"] and panel["askedLow"] == 0
    assert low["o"] == [["메모리 92% 주의", "warn", True]] and low["sub"].startswith("부하는 안 넘었지만 메모리가 주의다")
    assert over["o"] == [["메모리 지금은 주의가 아니다", "", False]]      # 풀린 줄은 자리를 지키되 묵은 경고를 말하지 않는다
    assert more["o"] == [["메모리 92% 주의", "warn", True]]
    assert "fabload-row" in panel["hov1"] and panel["hov1"] == panel["hov2"]


@needs_browser
def test_slide_and_release_opens_the_row_under_the_finger(panel):
    assert panel["infra-tap"] == panel["infra-slide"] == ["/infra#cpu", False, "/inbox"]      # 조각만 바꾸니 기록 칸이 안 는다
    assert panel["infra-stage"] == ["/infra?wdstage=1#cpu", False, "/inbox"]      # 단계 칸 주소에는 셸 표지가 붙는다
    assert panel["slid"].endswith("/infra#cpu") and panel["slidIss"].endswith("/issues/2636")
    assert panel["returned"] is False


@needs_browser
def test_back_closes_only_the_panel(panel):
    assert panel["backUrl"].endswith("/inbox") and panel["back"]["on"] is False and not panel["back"]["state"]


@needs_browser
def test_one_or_no_user_keeps_the_reserved_height(panel):
    one, empty = panel["one"], panel["empty"]
    assert one["h"] == empty["h"] == panel["over"]["h"] and len(one["iss"]) == 1 and empty["iss"] == []
    assert one["head"] == "많이 쓰는 것 7.7 / 전체 23.5코어"
    assert empty["head"] == "많이 쓰는 것" and empty["list"].startswith("0.3코어 넘게 쓰는 이슈나 세션이 없다")


@needs_browser
@pytest.mark.parametrize("name", ["busy", "bad"])
def test_it_asks_five_times_two_seconds_apart_and_gives_up(panel, name):
    assert panel[name + "First"]["list"].endswith("많이 쓰는 것을 재는 중")
    at = panel[name + "At"]
    assert panel[name + "N"] == len(at) == 5 and all(b - a >= 2000 for a, b in zip(at, at[1:]))
    assert panel[name]["list"] == "누가 쓰는지 못 읽었다. 위 줄을 누르면 성능이다" and panel[name]["h"] == panel["over"]["h"]


@needs_browser
def test_asking_stops_with_an_answer_or_a_closed_panel(panel):
    assert panel["askedReady"] == ["?users=1"]
    assert panel["shutN"] == panel["shutAt"] and panel["reopenN"] == panel["shutN"] + 1


@needs_browser
def test_settings_drop_the_users_or_only_the_button(panel):
    assert panel["nousersN"] == 0 and not panel["nousers"]["users"] and panel["nousers"]["row"]
    off = panel["off"]
    assert off["row"] == "타워 부하 9.8 / 24코어" and off["hint"] == ["누른 채 밀어서 떼도 된다."]
    assert panel["offNext"]["row"] == "타워 부하 12.1 / 24코어"


@needs_browser
def test_without_a_value_the_row_says_why_or_is_absent(panel):
    assert panel["none"]["row"] == "" and panel["none"]["hint"] == ["누른 채 밀어서 떼도 된다."]
    assert panel["wait"]["row"] == "부하 재는 중" and panel["wait"]["sub"] == "값을 받는 중이다" and "none" in panel["wait"]["bar"]
    f = panel["fail"]
    assert f["row"] == "타워 부하 못 읽음" and f["sub"] == "수집기 응답 없음, 마지막 값 03:41" and f["o"][0][0] == "메모리 92% 주의" and not f["cut"]


@needs_browser
def test_first_use_hints_name_the_box_and_go_away_after_one_press(panel):
    assert panel["hint"]["hint"] == ["누른 채 밀어서 떼도 된다.", "＋ 둘레가 사무실 PC 부하다. 다 차면 코어 수만큼 일하는 중이다."]
    assert panel["hintMoved"] == [True, "저장소와 인박스는 「메뉴」로 옮겼다."]      # 내 메뉴를 안 고른 콘솔은 두 칸이 남아 옮긴 말이 없다
    assert panel["keys"] == ["1", "1", None] and panel["hintAgain"]["hint"] == []
    assert panel["hintRing"]["hint"] == ["＋ 둘레가 사무실 PC 부하다. 다 차면 코어 수만큼 일하는 중이다."]
    assert panel["strip"]["hint"] == ["맨 위 띠가 타워 부하다. 여덟 칸이 다 차면 코어 24개가 다 일한다. 넘으면 칸이 이어져 두꺼워지고, 그 아랫줄이 차례를 기다리는 작업이다."]
    assert panel["stripKey"] == "1" and panel["stripAgain"]["hint"] == []


@needs_browser
def test_a_long_panel_opens_at_the_thumb_side(panel):
    s = panel["small"]
    assert s["scroll"][1] > 0 and abs(s["scroll"][0] - s["scroll"][1]) <= 1 and s["top"] >= 8
    assert s["o"][3] == ["CPU 못 읽음", "off", False] and s["wide"] == 0
    assert panel["over"]["scroll"] == [0, 0]


@needs_browser
def test_a_panel_opened_before_the_first_answer_gets_the_other_pcs(panel):
    assert len(panel["farEarly"]) == 1
    assert [h.rsplit("/", 1)[1] for h, _ in panel["farLate"]] == ["infra#cpu", "infra?pc=w1", "infra?pc=w2"]
    assert "모름" in panel["farLate"][2][1] and panel["farAgain"] == panel["farLate"]


@needs_browser
def test_desktop_pills_have_neither_row_nor_hint(panel):
    d = panel["desk"]
    assert d["on"] and d["row"] == "" and d["hint"] == [] and not d["users"] and panel["deskN"] == 0


# ── PC 여럿의 ＋ 판(이슈 #20848) — 자리 글, 시험만 받는 PC, 처음 안내 ─────────────────────────────
_MANY = _PANEL[:_PANEL.index("try {\n  { /* 손이")] + r"""
const lg = (o) => ({ n: 'lg', l: 0.4, c: 8, lv: '', o: [['메모리', '50%', ''], ['디스크', '96%', 'stop']], s: 1, run: 1, ...(o || {}) });
const OFF = { n: 'x1', why: '빼 둠 — 18:00 까지', out: 1, run: 1 };
const many = (l, pcs) => ({ ...load(l), pcs });
const form = (page, v) => page.evaluate((x) => document.querySelector('.fab').setAttribute('data-pcs', x), v);
const rows = (page) => page.evaluate(() => [...document.querySelectorAll('.fabload a.fabload-row')].map((a) => {
  const t = (s) => { const e = a.querySelector(s); return e ? e.textContent : null; };
  return { at: t('.fabld-at'), sub: t('.fabld-2'), head: a.querySelector('.fabld-1').innerText.replace(/\s+/g, ' ').trim(), bar: a.querySelector('.fabld-bar').className,
    aria: a.getAttribute('aria-label'), parts: [...a.querySelector('.fabld-t').children].map((e) => e.className.split(' ')[0]) };
}));
const keys = (page) => page.evaluate(() => ['wd.load.strip', 'wd.load.pcs'].map((k) => localStorage.getItem(k)));
const reload = async (page, v) => { await page.goto(ORIGIN + '/inbox'); await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().v); await form(page, v); await tapOpen(page); };
try {
  for (const v of ['side', 'one']) { /* 나란히 두 대와 빼 둔 PC, 그리고 「관제소 PC 만」 */
    const S = { load: many(9.8, [lg(), OFF]), users: READY }, { ctx, page } = await open('all', S, { fresh: true });
    await form(page, v);
    out[v + 'Taken'] = await page.evaluate(() => { const L = window.wdLoadStrip, f = L.take; let got; L.take = (i, c) => { got = c; f(i, c); }; wdFabLoad.paint(); L.take = f; return got.pcs; });
    await tapOpen(page); out[v] = await rows(page); out[v + 'Hint'] = (await see(page)).hint;
    await page.tap('.fabload-row'); await page.waitForURL('**/infra#cpu'); out[v + 'Keys'] = await keys(page);
    await reload(page, v); out[v + 'Again'] = (await see(page)).hint;
    if (v === 'one') { /* 한 대의 안내를 먼저 본 뒤 PC 가 늘면 그때 선다 */
      await page.tap('.fabmain'); await form(page, 'side'); await tapOpen(page); out.grown = (await see(page)).hint; }
    out[v + 'Errs'] = S.errs; await ctx.close(); }
  { /* 편 채로 값이 바뀐다 — 줄과 자리 글의 유무는 그대로, 글만 고친다 */
    const S = { load: many(9.8, [lg()]), users: READY }, { ctx, page } = await open('all', S);
    await form(page, 'side'); await tapOpen(page);
    S.load = many(9.9, [{ n: 'lg', why: 'PC 가 답이 없다', s: 1, run: 1 }]); await again(page, S, S.load); await page.waitForTimeout(50); out.unread = await rows(page);
    S.load = many(10.1, []); await again(page, S, S.load); await page.waitForTimeout(50); out.removed = await rows(page);
    await ctx.close(); }
  { /* 한 대일 때 편 판에는 나중에 PC 가 늘어도 자리 글이 안 선다 */
    const S = { load: load(9.8), users: READY }, { ctx, page } = await open('all', S);
    await form(page, 'side'); await tapOpen(page);
    S.load = many(9.9, [lg()]); await again(page, S, S.load); await page.waitForTimeout(50); out.grew = await rows(page);
    await ctx.close(); }
  { /* 첫 답 앞에 편 판 — 다른 PC 의 줄을 짓는 때 자리 글도 선다 */
    let go; const gate = new Promise((r) => { go = r; });
    const S = { load: many(9.8, [lg()]), gate, users: READY }, { ctx, page } = await open('all', S);
    await form(page, 'lay'); await tapOpen(page); out.early = await rows(page); go();
    await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().v); await page.waitForTimeout(100); out.late = await rows(page);
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def several(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(ui, "_FAB", ui.fab_shell())
        mp.setattr(ui, "hotkeys_on", lambda: False)
        ui.set_fab("all", "1", "1")
        pages = {"all": inline_assets(ui.page("인박스", "<p>x</p>", active="/inbox"))}
    finally:
        mp.undo()
    d = tmp_path_factory.mktemp("fabmany")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    (d / "run.mjs").write_text(_MANY.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(d / "run.mjs"), str(d / "pages.json")], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_each_row_says_where_its_pc_stands_in_the_strip(several):
    o = several
    assert o["sideErrs"] == [] and o["sideTaken"] == "side"
    tower, lg, off = o["side"]
    assert tower["at"] == "띠의 오른쪽과 ＋ 둘레, 한 칸 6코어" and tower["parts"] == ["fabld-1", "fabld-at", "fabld-2"]
    assert lg["at"] == "띠의 왼쪽, 한 칸 2코어" and lg["parts"] == ["fabld-1", "fabld-at", "fabld-2"]
    assert lg["sub"] == "디스크 96% 위험 · 7코어쯤 비어 있다 · 무거운 시험만 받는 PC"
    assert tower["aria"] == "타워 부하 9.8, 24코어. 띠의 오른쪽과 ＋ 둘레, 한 칸 6코어. 내려가는 중. 누르면 현황 성능"
    assert lg["aria"] == "lg 부하 0.4 / 8코어, 띠의 왼쪽, 한 칸 2코어, 디스크 96% 위험 · 7코어쯤 비어 있다 · 무거운 시험만 받는 PC. 누르면 현황 성능"
    # 빼 둔 PC 는 띠에 없어 자리 글도 막대도 없다
    assert off["at"] is None and off["parts"] == ["fabld-1", "fabld-2"] and off["bar"] == "fabld-bar gone"
    assert off["head"].startswith("x1 ") and off["head"].endswith("빼 둠 — 18:00 까지") and off["sub"] == "일을 안 받아 띠에 서지 않는다"


@needs_browser
def test_the_guide_for_several_pcs_is_remembered_on_its_own(several):
    o = several
    assert o["sideHint"][-1] == ("맨 위와 맨 아래 띠는 PC 마다 한 구역이다. 왼쪽이 lg, 오른쪽이 타워 부하다. 칸이 다 차면 그 PC 의 코어가 다 일하고, "
                                 "넘으면 이어져 두꺼워진다. 빗금은 못 읽은 PC 다. ＋ 둘레는 타워만 말한다.")
    assert o["sideKeys"] == ["1", "1"] and o["sideAgain"] == []
    # 「관제소 PC 만」이면 지금 글과 지금 열쇠 그대로다. 그 뒤 나란히가 서면 새 안내가 한 번 선다
    assert "여덟 칸" in o["oneHint"][-1] and o["oneKeys"] == ["1", None] and o["oneAgain"] == []
    assert o["grown"] == [o["sideHint"][-1]]


@needs_browser
def test_one_pc_in_the_strip_leaves_the_panel_as_it_was(several):
    o = several
    assert o["oneErrs"] == [] and o["oneTaken"] == "one"
    assert [r["at"] for r in o["one"]] == [None] * 3
    assert o["one"][0]["aria"] == "타워 부하 9.8, 24코어. 내려가는 중. 누르면 현황 성능"
    assert [r["at"] for r in o["grew"]] == [None]


@needs_browser
def test_an_open_panel_keeps_its_place_lines_and_only_changes_the_words(several):
    tower, lg = several["unread"]
    assert tower["at"] == "띠의 오른쪽과 ＋ 둘레, 한 칸 6코어" and lg["at"] == "띠의 왼쪽, 빗금은 못 읽었다는 뜻이다"
    assert "띠의 왼쪽, 빗금은 못 읽었다는 뜻이다, PC 가 답이 없다. " in lg["aria"]
    tower, lg = several["removed"]
    assert (tower["at"], lg["at"], lg["sub"]) == ("", "", "이제 목록에 없다")


@needs_browser
def test_a_panel_opened_before_the_first_answer_gets_the_place_lines_with_the_rows(several):
    assert [r["at"] for r in several["early"]] == [None]
    assert [r["at"] for r in several["late"]] == ["띠의 위 겹과 ＋ 둘레, 한 칸 3코어", "띠의 아래 겹, 한 칸 1코어"]


# ── 띠가 서는 값의 ＋ — 고리 없이 낱말(이슈 #20769) ──────────────────────────────────────────────────
_NOTE = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const load = (l, o) => ({ box: '타워', cores: 24, l: [l, l, l], lv: l > 30 ? 'stop' : l > 24 ? 'warn' : '', o: o || [] });
const DISK = [['disk', '디스크 /', '87%', 'warn']], FAIL = { box: '타워', fail: ['못 읽음', '수집기 응답 없음'], o: [] };
let at = 1;
const b = await chromium.launch();
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
async function open(name, S, o){
  const ctx = await b.newContext({ ...PHONE, ...(o || {}) });
  await ctx.route('**/*', async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname === '/menu-counts') {
      if (S.hang) return;
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ at: ++at, n: {}, b: {}, load: S.load }) });
    }
    if (u.pathname === '/inbox') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P[name] });
    if (u.pathname.endsWith('.js')) return route.fulfill({ status: 200, contentType: 'text/javascript', body: '' });
    return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>x</p>' });
  });
  const page = await ctx.newPage();
  await page.clock.install();
  const errs = []; page.on('pageerror', (e) => errs.push(String(e)));
  await page.goto(ORIGIN + '/inbox');
  if (!S.hang) await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().v && document.querySelector('.fab.fl-on'));
  return { ctx, page, errs };
}
/* 답 하나를 받아 그릴 때까지 — 낮은 값과 같은 값은 받은 때(`t`)로 가른다 */
async function send(page, S, l){
  S.load = l;
  const t = await page.evaluate(() => wdMenuCnt.load().t || 0);
  await page.clock.runFor(10);
  await page.evaluate(() => wdMenuCnt.ask(true));
  await page.waitForFunction((x) => wdMenuCnt.load().t > x, t);
}
const see = (page) => page.evaluate(() => {
  const fab = document.querySelector('.fab'), main = document.querySelector('.fabmain'), w = fab.querySelector('.fabword');
  const before = getComputedStyle(main, '::before'), probe = document.createElement('i'); document.body.append(probe); probe.style.color = 'var(--control-border)';
  const control = getComputedStyle(probe).color; probe.remove();
  const vis = (s) => getComputedStyle(fab.querySelector(s)).display !== 'none';
  return { word: getComputedStyle(w).display !== 'none' && w.getClientRects().length ? w.textContent : '', cls: w.className, ringCls: fab.classList.contains('fl-ring'),
    ring: vis('.fabring'), halo: vis('.fabhalo'), rim: before.content === 'none' ? 'none' : before.boxShadow, border: getComputedStyle(main).borderTopColor, control,
    anims: document.getAnimations().filter((a) => a.animationName === 'fab-br').length, aria: main.getAttribute('aria-label'), title: main.title,
    tog: document.querySelector('#fabtog').getAttribute('aria-label') };
});
const hide = (page, on) => page.evaluate((v) => document.body.classList.toggle('navhide', v), on);
const panel = async (page, on) => { await page.tap('.fabmain'); await page.waitForFunction((v) => document.querySelector('#fabtog').checked === v, on); };
try {
  { /* 낮음 → 디스크 → 넘음 → 6초 */
    const S = { load: load(3.1) }, { ctx, page, errs } = await open('top', S);
    out.low = await see(page);
    await send(page, S, load(3.1, DISK)); out.disk = await see(page);
    await send(page, S, load(26.0, DISK)); out.note = await see(page);
    await page.clock.runFor(4000); out.note4 = await see(page);
    await page.clock.runFor(2500); out.noteEnd = await see(page);
    await send(page, S, load(3.1, DISK)); await send(page, S, load(26.0, DISK)); out.again = await see(page);
    out.errs = errs; await ctx.close(); }
  { /* 6초 안에 내려오거나 끊기면 바로 걷힌다 */
    const S = { load: load(3.1) }, { ctx, page } = await open('bot', S);
    await send(page, S, load(51.6)); out.stop = await see(page);
    await send(page, S, load(3.2)); out.down = await see(page);
    await ctx.close();
    const T = { load: load(3.1) }, t = await open('both', T);
    await send(t.page, T, load(26.0)); out.both = await see(t.page);
    await send(t.page, T, FAIL); out.cut = await see(t.page);
    await t.ctx.close(); }
  { /* ＋ 가 숨은 화면에서 넘으면 다음 화면에서 한 번 */
    const S = { load: load(3.1) }, { ctx, page } = await open('top', S);
    await hide(page, true); await send(page, S, load(26.0)); out.hidden = await see(page);
    await page.goto(ORIGIN + '/inbox'); await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().v); await page.clock.runFor(100); out.owed = await see(page);
    await page.goto(ORIGIN + '/inbox'); await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().v); await page.clock.runFor(100); out.owedOnce = await see(page);
    await ctx.close(); }
  { /* 낱말이 선 채로 판을 펴면 닫을 때 처음부터 */
    const S = { load: load(3.1) }, { ctx, page } = await open('top', S);
    await send(page, S, load(26.0)); await page.clock.runFor(4000);
    await panel(page, true); await page.clock.runFor(5000); await panel(page, false); await page.clock.runFor(100); out.reshown = await see(page);
    await page.clock.runFor(4000); out.reshown4 = await see(page);
    await page.clock.runFor(2500); out.reshownEnd = await see(page);
    await ctx.close(); }
  for (const [key, name, opts] of [['mute', 'mute'], ['reduced', 'top', { reducedMotion: 'reduce' }], ['topfab', 'topfab'], ['all', 'all']]) {
    const S = { load: load(3.1) }, { ctx, page } = await open(name, S, opts);
    await send(page, S, load(26.0)); out[key] = await see(page);
    if (name === 'all' || name === 'topfab') { await send(page, S, load(26.1, DISK)); out[key + 'Disk'] = await see(page); }
    await ctx.close(); }
  for (const [key, S] of [['wait', { hang: true }], ['fail', { load: FAIL }]]) {
    const { ctx, page } = await open('top', S);
    await page.waitForSelector('.fab.fl-none', { state: 'attached' }); out[key] = await see(page); await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def noted(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(ui, "_FAB", ui.fab_shell())
        mp.setattr(ui, "hotkeys_on", lambda: False)
        pages = {}
        for name, mode, breath in (("top", "top", "1"), ("bot", "bot", "1"), ("both", "both", "1"), ("topfab", "topfab", "1"), ("all", "all", "1"),
                                   ("mute", "top", "0")):
            ui.set_fab(mode, breath, "1")
            pages[name] = inline_assets(ui.page("인박스", "<p>x</p>", active="/inbox"))
    finally:
        mp.undo()
    d = tmp_path_factory.mktemp("fabnote")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    (d / "run.mjs").write_text(_NOTE.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(d / "run.mjs"), str(d / "pages.json")], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _plain(o):
    """고리도 숨도 두꺼운 테도 없는 지금의 ＋."""
    return not (o["ringCls"] or o["ring"] or o["halo"] or o["anims"]) and o["rim"] == "none" and o["border"] == o["control"]


def _names(o, want):
    return o["aria"] == o["tog"] == o["title"] == want


@needs_browser
def test_a_strip_value_leaves_the_button_plain_and_names_only_the_word(noted):
    assert noted["errs"] == []
    assert _plain(noted["low"]) and noted["low"]["word"] == "" and _names(noted["low"], "빠른 액션")
    assert _plain(noted["disk"]) and noted["disk"]["word"] == "디스크" and _names(noted["disk"], "빠른 액션 — 디스크 주의")
    assert noted["wait"]["word"] == "" and _names(noted["wait"], "빠른 액션")
    assert noted["fail"]["word"] == "못 읽음" and _names(noted["fail"], "빠른 액션 — 부하 못 읽음")


@needs_browser
def test_over_load_stands_a_word_for_six_seconds_and_gives_the_old_one_back(noted):
    n = noted["note"]
    assert _plain(n) and n["word"] == "부하 넘침" and n["cls"] == "fabword" and _names(n, "빠른 액션 — 부하 넘침")
    assert noted["note4"]["word"] == "부하 넘침"
    assert noted["noteEnd"]["word"] == "디스크" and _names(noted["noteEnd"], "빠른 액션 — 디스크 주의")
    assert noted["again"]["word"] == "디스크"                    # 10분 안에 다시 넘었다
    assert noted["stop"]["word"] == "부하 넘침" and noted["stop"]["cls"] == "fabword fl-stop"


@needs_browser
def test_the_word_goes_at_once_when_the_load_drops_or_the_value_is_gone(noted):
    assert noted["down"]["word"] == "" and _names(noted["down"], "빠른 액션")
    assert noted["both"]["word"] == "부하 넘침"
    assert noted["cut"]["word"] == "못 읽음" and _names(noted["cut"], "빠른 액션 — 부하 못 읽음")


@needs_browser
def test_the_word_waits_for_the_button_and_stands_again_after_the_panel(noted):
    assert noted["hidden"]["word"] != "부하 넘침"
    assert noted["owed"]["word"] == "부하 넘침" and noted["owedOnce"]["word"] == ""
    assert noted["reshown"]["word"] == "부하 넘침" and noted["reshown4"]["word"] == "부하 넘침" and noted["reshownEnd"]["word"] == ""


@needs_browser
def test_breath_off_drops_the_word_and_reduced_motion_keeps_it(noted):
    assert noted["mute"]["word"] == "" and _names(noted["mute"], "빠른 액션")
    assert noted["reduced"]["word"] == "부하 넘침"


@needs_browser
@pytest.mark.parametrize("name", ["topfab", "all"])
def test_a_ring_value_breathes_and_has_no_over_word(noted, name):
    o, d = noted[name], noted[name + "Disk"]
    assert o["ringCls"] and o["ring"] and o["anims"] == 1 and o["word"] == "" and _names(o, "빠른 액션")
    assert d["word"] == "디스크" and _names(d, "빠른 액션 — 디스크 주의")


# ── 칸의 차례(이슈 #20679 Task 6, 설계 7절) — 화면 좌표로 읽는다. 첫째가 오른쪽 아래고 왼쪽으로, 넷이 차면 윗줄 오른쪽부터다 ──────────
_ORDER = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const b = await chromium.launch();
async function open(page_, o){
  const ctx = await b.newContext(o.desk ? { viewport: { width: 1280, height: 800 } } : { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
  await ctx.route('**/*', async (r) => {
    const u = new URL(r.request().url());
    if (u.pathname === '/issues') return r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P[page_] });
    if (u.pathname === '/menu-counts') return r.fulfill({ status: 200, contentType: 'application/json',
      body: JSON.stringify({ at: 1, n: { '/issues': 1 }, b: {}, s: 'edge', nm: { watchdog: '관제소' },      /* 범위별 수는 그 칸의 수가 온 답에만 든다 */
      bby: o.red ? { '/issues': { watchdog: 2 } } : {} }) });
    if (u.pathname === '/scope/picker') return r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8',
      body: '<div class="scp"><button type="button" class="scp-o" data-scope-word="all" data-scope-name="전체">전체</button></div>' });
    return r.fulfill({ status: 200, contentType: 'text/javascript', body: '' });
  });
  await ctx.addInitScript(() => { localStorage.setItem('wd.fab.hint', '1'); localStorage.setItem('wd.fab.moved', '1'); });
  if (o.app) await ctx.addInitScript(() => { window.wdNative = { v: 1, rec: true, many: true, news: true }; });
  const page = await ctx.newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(String(e)));
  await page.goto(ORIGIN + '/issues');
  return { ctx, page, errs };
}
const openPanel = async (page, desk) => {
  /* 아래로 읽는 동안(navhide)은 ＋ 가 숨는다 — 위로 조금 올려 다시 세운 것과 같게 */
  await page.waitForTimeout(150); await page.evaluate(() => document.body.classList.remove('navhide')); await page.waitForTimeout(350);
  if (desk) await page.click('.fabmain'); else await page.tap('.fabmain');
  await page.waitForFunction(() => document.querySelector('#fabtog').checked); await page.waitForTimeout(350);
};
const shut = async (page) => { await page.evaluate(() => { const t = document.querySelector('#fabtog'); t.checked = false; t.dispatchEvent(new Event('change')); }); await page.waitForTimeout(100); };
const read = (page) => page.evaluate(() => {
  const vis = (e) => getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0;
  const name = (e) => e.querySelector('.fabn').innerText.trim().replace(/\s+/g, ' ');
  const cells = (s) => [...document.querySelectorAll(s)].filter(vis).map((e) => ({ n: name(e), r: e.getBoundingClientRect() }))
    .sort((a, b) => (Math.round(b.r.bottom) - Math.round(a.r.bottom)) || (b.r.right - a.r.right));
  const any = cells('.fabany .fabcells>.fabact'), here = cells('.fabhere .fabcells>.fabact');
  const rare = [...document.querySelectorAll('.fabrare>.fabact')].filter(vis).map((e) => ({ n: name(e), aria: e.getAttribute('aria-label'), r: e.getBoundingClientRect() }));
  const box = document.querySelector('.fabany .fabcells'), br = box && getComputedStyle(box).display !== 'contents' ? box.getBoundingClientRect() : null;
  const bottom = any.filter((c) => Math.round(c.r.bottom) === Math.round(any[0].r.bottom));
  return { any: any.map((c) => c.n), here: here.map((c) => c.n), rare: rare.map((c) => c.n), aria: rare.map((c) => c.aria),
    rareH: rare.map((c) => c.r.height), rareW: rare.map((c) => c.r.width), rareGap: rare.slice(1).map((c, i) => c.r.left - rare[i].r.right),
    anyW: any.map((c) => c.r.width), rightGap: br ? br.right - any[0].r.right : null, between: bottom.slice(1).map((c, i) => bottom[i].r.left - c.r.right),
    pills: [...document.querySelectorAll('.fabacts .fabact')].filter(vis).sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top).map(name),
    checked: document.querySelector('#fabtog').checked };
});
try {
  for (const name of ['yes', 'no', 'none']) for (const app of [false, true]) {
    const { ctx, page, errs } = await open(name, { app });
    await openPanel(page); const o = out[name + (app ? '-app' : '')] = await read(page);
    await shut(page); await page.evaluate(() => window.scrollTo(0, 300)); await openPanel(page); o.shallow = (await read(page)).rare;
    await shut(page); await page.evaluate(() => window.scrollTo(0, 440)); await openPanel(page); o.deep = (await read(page)).rare;
    await page.evaluate(() => window.scrollTo(0, 420)); await page.waitForTimeout(120); const h = await read(page); o.held = h.rare; o.heldOpen = h.checked;
    o.errs = errs; await ctx.close();
  }
  /* 메뉴 시트 — 내 메뉴를 고른 콘솔은 「메뉴」 칸, 안 고른 콘솔은 켜진 하단 칸을 다시 눌러 연다 */
  for (const [name, red] of [['yes', true], ['yes', false], ['none', true]]) {
    const { ctx, page, errs } = await open(name, { red });
    await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().t);
    if (name === 'yes') { await page.tap('body > nav .nmenu'); await page.tap('.sheet [data-smtab="fn"]'); }
    else await page.tap('body > nav a.on');
    const row = '.sheet [data-scope-open]';
    await page.waitForSelector(row); await page.waitForTimeout(350);
    const o = out['sheet-' + name + (red ? '-red' : '')] = await page.evaluate((s) => {
      const b = document.querySelector(s), probe = document.createElement('i'); probe.style.color = 'var(--danger)'; document.body.append(probe);
      return { hot: b.classList.contains('hot'), name: b.querySelector('[data-scope-name]').textContent, otxt: b.querySelector('[data-scope-otxt]').textContent,
        icons: [...b.querySelectorAll(':scope>.msr')].map((i) => getComputedStyle(i).color), danger: getComputedStyle(probe).color };
    }, row);
    await page.tap(row); await page.waitForSelector('.scp-o');
    o.picker = await page.evaluate(() => [...document.querySelectorAll('.scp-o')].map((e) => e.textContent)); o.errs = errs;
    await ctx.close();
  }
  /* 처음 안내의 셋째 줄은 옮긴 콘솔에서만, 남은 저장소 칸은 판을 닫고 고르개를 연다 */
  for (const name of ['yes', 'none']) {
    const { ctx, page, errs } = await open(name, { red: true });
    await page.waitForFunction(() => window.wdMenuCnt && wdMenuCnt.load().t);
    await page.evaluate(() => localStorage.removeItem('wd.fab.moved')); await openPanel(page);
    const o = out['moved-' + name] = await page.evaluate(() => ({ moved: !document.querySelector('.fabhint [data-h="moved"]').hidden,
      inbox: getComputedStyle(document.querySelector('.fabinbox')).display, hot: !!document.querySelector('.fabscope.hot') }));
    if (name === 'none') {
      await page.tap('.fabscope'); await page.waitForSelector('.scp-o'); await page.waitForTimeout(350);
      o.open = await page.evaluate(() => document.getElementById('fabtog').checked);
      await page.goBack({ waitUntil: 'commit' }).catch(() => {}); await page.waitForTimeout(400);
      o.back = await page.evaluate(() => [location.pathname, [...document.querySelectorAll('.scp-o')].filter((e) => e.getBoundingClientRect().height && getComputedStyle(e).visibility === 'visible').length]);
    }
    o.errs = errs; await ctx.close();
  }
  for (const name of ['yes', 'none']) {
    const { ctx, page } = await open(name, { desk: true });
    await openPanel(page, true); out['desk-' + name] = await read(page); await ctx.close();
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def order(tmp_path_factory):
    import flow_view as fv
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(ui, "_FAB", ui.fab_shell())
        mp.setattr(ui, "hotkeys_on", lambda: False)
        rows = '<style>.fabacts .msr{max-width:1.2em;overflow:hidden}</style>' + "".join(f'<div style="height:40px">글 {i}</div>' for i in range(80))
        pages = {}
        for name, mine in (("yes", ("/issues", "/decisions")), ("no", ("/decisions", "/merge")), ("none", ())):
            mp.setattr(ui, "_MINE", mine)
            acts = fv.view_acts("turn", "", tab="work")
            pages[name] = inline_assets(ui.page("이슈", rows, active="/issues", acts=acts, act_on=fv.view_on("turn", acts)))
    finally:
        mp.undo()
    d = tmp_path_factory.mktemp("faborder")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    (d / "run.mjs").write_text(_ORDER.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(d / "run.mjs"), str(d / "pages.json")], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HERE_FULL = ["작업", "만든 순", "맡길 거리", "막힌 이슈", "필터 칸", "모두 펼치기", "더 보기"]


@needs_browser
@pytest.mark.parametrize("name", ["yes", "yes-app", "no", "no-app", "none", "none-app"])
def test_cells_stand_in_use_order(order, name):
    o, (console, _, app) = order[name], name.partition("-")
    assert o["errs"] == []
    # 저장소와 인박스는 메뉴 시트가 맡는다. 하단에 「메뉴」 칸이 없는 콘솔(내 메뉴를 안 고름)만 두 칸이 남는다
    names = ["저장소" if n.startswith("저장소") else n for n in o["any"]]
    assert names == ["새 대화", "화면 보내기", "새 이슈"] + ["폰 녹음"] * bool(app) + ["통합 검색", "저장소", "인박스에 던지기"] * (console == "none")
    assert o["here"] == (_HERE_FULL[2:] if console == "yes" else _HERE_FULL)
    # 숨은 앱 칸은 빈 자리를 남기지 않는다 — 아랫줄은 오른쪽 끝부터 빈틈 없이 차고 칸 폭이 같다
    assert abs(o["rightGap"]) < 1 and all(abs(g - 4) < 1 for g in o["between"]) and max(o["anyW"]) - min(o["anyW"]) < 1
    assert o["rare"] == (["관제소", "앱 설정"] if app else []) and (not app or o["aria"][0] == "관제소 바꾸기")
    assert all(h >= 44 for h in o["rareH"]) and all(abs(g - 8) < 1 for g in o["rareGap"])
    # 맨위로는 화면 높이(844)의 절반 넘게 내렸을 때만이고, 판을 펴는 순간 정해 닫을 때까지 안 바꾼다
    assert "맨위로" not in o["shallow"] and o["deep"][0] == "맨위로" and o["held"] == o["deep"] and o["heldOpen"]


@needs_browser
@pytest.mark.parametrize("name", ["desk-yes", "desk-none"])
def test_desktop_pill_order_is_unchanged(order, name):
    assert order[name]["pills"] == ["새 이슈", "새 대화", "인박스에 던지기", "화면 보내기", "맨위로"]


@needs_browser
@pytest.mark.parametrize("name", ["sheet-yes-red", "sheet-yes", "sheet-none-red"])
def test_menu_sheet_takes_the_scope_picker_and_the_red_mark(order, name):
    """＋ 판에서 뺀 「저장소」 칸의 몫 — 시트의 「보는 저장소」 줄이 고르개를 열고 이름을 칠하며, 다른 저장소의 문제는 그 줄의 아이콘이 빨갛게 말한다."""
    o, red = order[name], name.endswith("-red")
    assert o["errs"] == [] and o["picker"] == ["전체"] and o["name"] and o["hot"] is red
    assert (o["icons"][0] == o["danger"]) is red and o["icons"][-1] != o["danger"]


@needs_browser
def test_scope_and_inbox_cells_stay_where_there_is_no_menu_cell(order):
    """내 메뉴를 안 고른 콘솔은 하단에 「메뉴」 칸이 없다 — 저장소·인박스 칸이 ＋ 판에 남고, 옮겼다는 안내도 안 낸다."""
    yes, none = order["moved-yes"], order["moved-none"]
    assert yes == {"moved": True, "inbox": "none", "hot": False, "errs": []}
    assert (none["moved"], none["hot"], none["open"], none["errs"]) == (False, True, False, []) and none["inbox"] != "none"
    assert none["back"] == ["/issues", 0]        # 뒤로 한 번은 고르개만 닫는다


def test_the_right_edge_gauge_is_gone():
    """오른쪽 눈금(이슈 #20679)은 어느 설정에서도 없다(이슈 #20769) — 마크업에도 CSS 에도."""
    web = os.path.join(os.path.dirname(ui.__file__), "web")
    for name in sorted(os.listdir(web)):
        if name.endswith((".css", ".js")):
            with open(os.path.join(web, name), encoding="utf-8") as f:
                assert "fabgauge" not in f.read(), name
    assert "fabgauge" not in ui.fab_html()
