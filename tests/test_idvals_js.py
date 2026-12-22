"""꼬리 줄에서 값 바꾸기(web/idvals.js, 이슈 #20621 판 2) — 진짜 브라우저와 진짜 콘솔 라우트로 잰다. 마우스는 폭 1280, 폰은
390×844 터치다(`phone`).

장면(`_JS` 의 `S`)마다 이슈 하나를 심고 한 번 돈다. 쓴 것은 트래커에서 읽는다. 겹치는 저장은 요청을 문(`gate`)에 세워 재현한다 —
시간을 재지 않는다. 서버의 답은 tests/test_issue_side_set.py·test_state_close.py·test_repo_pick.py 가, 판의 속은 tests/test_issue_vals.py 가
잰다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import subprocess

import pytest

import helpers
import issues
import team_fixture
import teamschema
import tracker
from test_decpanel_js import PW, needs_browser
from test_idhead_js import live  # noqa: F401 — 바깥을 막은 진짜 콘솔
from test_repo_pick import w  # noqa: F401 — 저장소 다섯을 세우는 fixture

pytestmark = needs_browser
HOME = os.path.expanduser("~")                      # `w` 가 시험 동안 바꾼다 — 브라우저는 진짜 자리에 있다
SHOTS = os.environ.get("IDVALS_SHOTS", "")          # 눈으로 볼 때만 — 폴더를 주면 장면마다 찍는다


_JS = r"""
import { chromium } from '__PW__';
const [scene, base, iid, shots] = process.argv.slice(2);
const URL_ = `${base}/issues/${iid}`;
const b = await chromium.launch();
const errs = [], posts = [];
async function open(where = '', view = { width: 1280, height: 800 }, touch = false) {
  const ctx = await b.newContext({ viewport: view, ...(touch ? { hasTouch: true, isMobile: true } : {}) });
  const p = await ctx.newPage();
  p.on('pageerror', e => errs.push(String(e)));
  p.on('request', r => { if (r.method() === 'POST' && r.url().includes('/issues/')) posts.push([new URL(r.url()).pathname.replace(/^\/issues\/\d+/, ''), Object.fromEntries(new URLSearchParams(r.postData() || ''))]); });
  await p.goto(URL_ + where);
  await p.waitForFunction(() => document.readyState === 'complete' && window.wdVals, null, { timeout: 8000 });
  await p.waitForTimeout(50);
  return p;
}
/* 폰 — `back` 이면 뒤로 갈 앞 화면(/keys)이 있다 */
async function phone(where = '', view = { width: 390, height: 844 }) {
  const ctx = await b.newContext({ viewport: view, hasTouch: true, isMobile: true, deviceScaleFactor: 2 }), p = await ctx.newPage();
  p.on('pageerror', e => errs.push(String(e)));
  p.on('request', r => { if (r.method() === 'POST' && r.url().includes('/issues/')) posts.push([new URL(r.url()).pathname.replace(/^\/issues\/\d+/, ''), Object.fromEntries(new URLSearchParams(r.postData() || ''))]); });
  await p.goto(base + '/keys'); await p.goto(URL_ + where);
  await p.waitForFunction(() => document.readyState === 'complete' && window.wdVals && window.esqSheet, null, { timeout: 8000 });
  await p.waitForTimeout(50);
  return p;
}
const SR = name => `.sheet.on>.ivs .vo:has(.n:text-is("${name}"))`;
const SET = k => `#iset summary[data-v-open="${k}"]`;
/* 시트의 꼴 — 제목, 보이는 판, 설정 줄이 보이나 */
const sheet = p => p.evaluate(() => { const s = document.querySelector('.sheet'), on = s.classList.contains('on'), see = e => !!e && e.getClientRects().length > 0;
  if (!on) return null;
  const head = [...s.querySelectorAll(':scope>.shead')].filter(see);
  return { title: head.map(h => h.querySelector('b').textContent).join('|'), panel: see(s.querySelector(':scope>.ivs')) ? s.querySelector(':scope>.ivs .vp-in').getAttribute('data-vp-key') : null, set: see(s.querySelector('#iset .k')), back: see(s.querySelector('.iv-bk')) }; });
const shut = p => p.waitForFunction(() => !document.querySelector('.sheet.on') && !document.querySelector('.sheet #iset,.sheet .id-mpanel') && !(history.state && history.state.esqSheet));
const inPanel = (p, k) => p.waitForFunction(k => { const e = document.querySelector('.sheet.on>.ivs .vp-in'); return e && e.getAttribute('data-vp-key') === k; }, k);
const inSet = p => p.waitForFunction(() => { const k = document.querySelector('.sheet.on>#iset .k'); return k && k.getClientRects().length > 0; });
const rowWord = (p, k) => p.evaluate(s => document.querySelector(s + ' .v').innerText.replace(/\s+/g, ' ').trim(), SET(k));
const rowBecomes = (p, k, t) => p.waitForFunction(([s, t]) => { const e = document.querySelector(s); return !e.hasAttribute('aria-busy') && e.querySelector('.v').innerText.replace(/\s+/g, ' ').trim() === t; }, [SET(k), t]);
const settled = p => p.waitForFunction(() => !document.querySelector('.sheet').getAnimations().some(a => a.playState === 'running'));
const path = p => new URL(p.url()).pathname;
const snap = async (p, n) => { if (shots) { await p.waitForTimeout(350); await p.screenshot({ path: `${shots}/${scene}-${n}.png` }); } };
const V = k => `.id-tail .ivb[data-v-open="${k}"]`;
const ROW = name => `.ivp .vo:has(.n:text-is("${name}"))`;
/* 꼬리 줄 값의 보이는 글 — 아이콘 이름은 뺀다 */
const word = (p, k) => p.evaluate(s => { const c = document.querySelector(s).cloneNode(true); c.querySelectorAll('.msr,.ivk').forEach(m => m.remove()); return c.textContent.trim(); }, V(k));
const becomes = (p, k, t) => p.waitForFunction(([s, t]) => { const e = document.querySelector(s); if (!e || e.hasAttribute('aria-busy')) return false; const c = e.cloneNode(true); c.querySelectorAll('.msr,.ivk').forEach(m => m.remove()); return c.textContent.trim() === t; }, [V(k), t]);
/* 지금 초점 — 값이면 그 열쇠, 판의 줄이면 줄 이름 */
const focus = p => p.evaluate(() => { const a = document.activeElement; return a.getAttribute('data-v-open') || (a.querySelector && a.querySelector('.n') || {}).textContent || a.name || a.className || a.tagName; });
const pop = p => p.evaluate(() => { const e = document.querySelector('.ivp'); return e ? (e.querySelector('.vp-in') || { getAttribute() { return '?'; } }).getAttribute('data-vp-key') : null; });
const box = p => p.evaluate(() => { const e = document.querySelector('.ivp'), r = e.getBoundingClientRect(), a = document.querySelector('.id-tail [aria-expanded=true]').getBoundingClientRect();
  return { w: Math.round(r.width), in: r.left >= 0 && r.right <= innerWidth - 16 + .5 && r.top >= 0 && r.bottom <= innerHeight, below: r.top >= a.bottom, above: r.bottom <= a.top, scrolls: e.scrollHeight > e.clientHeight + 1 }; });
const said = (p, t) => p.waitForFunction(t => { const e = document.querySelector('.nx-toast span'); return e && e.textContent.startsWith(t); }, t);
const toast = p => p.evaluate(() => { const t = document.querySelector('.nx-toast'); return t ? [t.querySelector('span').textContent, !!t.querySelector('button')] : null; });
const msg = p => p.evaluate(() => { const m = document.querySelector('[data-iv-msg]'); return m.hidden ? null : [m.querySelector('.t').textContent, [...m.querySelectorAll('.btn')].map(x => x.textContent.trim()).filter(Boolean)]; });
const told = p => p.waitForFunction(() => !document.querySelector('[data-iv-msg]').hidden);
/* 저장이 다 끝났다 — 꼬리 줄에 없는 값(태그·날짜)은 설정 줄이 말한다. 까닭 줄은 다시 그리기 전에 선다 */
const calm = p => p.waitForFunction(() => !document.querySelector('.id-tail [aria-busy],#iset summary[aria-busy]'));
const held = p => p.evaluate(() => !!document.querySelector('[data-fresh-hold]'));
/* 다른 창이 바꾼다 — 이 화면은 모른다 */
const other = (p, path, form) => p.request.post(URL_ + path, { form: { token: 'tok', ...form }, maxRedirects: 0 });
/* 화면을 다시 받는 요청(자리 다시 그리기)을 `open()` 할 때까지 세워 둔다. `fail` 이면 그때 끊는다 */
async function gateRedraw(p, fail) {
  let open, hit; const go = new Promise(r => { open = r; }), came = new Promise(r => { hit = r; }); let first = true;
  await p.route(u => u.pathname.endsWith('/issues/' + iid), async r => { if (first && r.request().method() === 'GET' && r.request().resourceType() === 'fetch') { first = false; hit(); await go; if (fail) return r.abort(); } await r.continue(); });
  return { open, came };
}
/* 다시 받기를 막는 친 글이 있나 — web/fresh.js 가 그대로 센다 */
const dirty = p => p.evaluate(() => [...document.querySelectorAll('input,textarea,select')].some(e => !e.closest('[data-fresh-ignore]') && wdFresh.pure.dirty(e)));
const tagBox = (p, at) => p.evaluate(at => { const n = document.querySelector(at + ' [data-vp-draft]'); return [document.querySelector(at + ' input[name=tags]').value, n && n.textContent]; }, at);
/* 문 — 이 주소로 가는 첫 저장을 `open()` 할 때까지 세워 둔다 */
async function gate(p, path) {
  let open, hit; const go = new Promise(r => { open = r; }), came = new Promise(r => { hit = r; }); let first = true;
  await p.route('**/issues/*' + path, async r => { if (first && r.request().method() === 'POST') { first = false; hit(); await go; } await r.continue(); });
  return { open, came };
}
const S = {
  /* 값마다 판이 열리고, 같은 값·바깥 누름이 닫는다 */
  async opens() {
    const p = await open(), out = { start: [await pop(p), await held(p)], boxes: {}, focus: {} };
    out.keys = await p.evaluate(() => [...document.querySelectorAll('.id-tail .ivb[data-v-open]')].map(e => e.getAttribute('data-v-open')));
    for (const k of out.keys) {
      await p.click(V(k));
      const x = await box(p); out.boxes[k] = [await pop(p), x.w, x.in];
      out.focus[k] = await focus(p);
      await snap(p, k);
    }
    await p.keyboard.press('Escape');
    await p.click(V('prio'));
    out.on = await p.evaluate(() => [document.querySelector('.ivp').getAttribute('role'), document.querySelector('.ivp').getAttribute('aria-label'), document.querySelector('.id-tail').hasAttribute('data-fresh-hold'), document.querySelectorAll('.id-tail [aria-expanded=true]').length]);
    await p.click(V('prio')); out.same = [await pop(p), await held(p), await p.getAttribute(V('prio'), 'aria-expanded')];
    await p.click(V('prio')); await p.click('.id-hrow .card-title'); out.outside = [await pop(p), await held(p)];
    await p.click(V('prio')); await p.click(V('size')); out.next = await pop(p);
    await p.click('.ivp .vo[aria-selected=true]'); out.current = [await pop(p), await focus(p), posts.length];
    return out;
  },
  /* 자리 — 아래가 모자라면 위로, 둘 다 모자라면 줄여서 안에서 구른다. 오른쪽 끝은 16px 안 */
  async place() {
    const p = await open('', { width: 760, height: 800 }), out = {};
    const at = async (h, y) => { await p.setViewportSize({ width: 760, height: h }); await p.evaluate(([s, y]) => { document.body.style.paddingBottom = '2000px'; const r = document.querySelector(s).getBoundingClientRect(); window.scrollBy({ top: r.top - y, behavior: 'instant' }); }, [V('state'), y]); };
    await p.click(V('proj')); out.down = await box(p); await p.keyboard.press('Escape');
    await p.evaluate(() => { document.body.style.paddingTop = '900px'; });
    await at(800, 700); await p.click(V('state')); out.up = await box(p); await snap(p, 'up'); await p.keyboard.press('Escape');
    await at(420, 200); await p.click(V('state')); out.tight = await box(p); await snap(p, 'tight');
    await p.setViewportSize({ width: 760, height: 800 }); await p.waitForFunction(() => { const e = document.querySelector('.ivp'); return e.scrollHeight <= e.clientHeight + 1; });
    return out;
  },
  /* 글쇠 — 옮기는 것만으로는 저장하지 않는다 */
  async keys() {
    const p = await open(), out = { open: {} }, press = k => p.keyboard.press(k);
    for (const k of ['Enter', 'Space', 'ArrowDown']) { await p.focus(V('prio')); await press(k); out.open[k] = [await pop(p), await focus(p)]; await press('Escape'); }
    out.esc = [await pop(p), await focus(p)];
    await press('Enter'); const go = []; for (const k of ['ArrowDown', 'ArrowDown', 'ArrowUp', 'Home', 'End', 'ArrowUp']) { await press(k); go.push(await focus(p)); } out.go = go;
    await press('Tab'); out.tab = [await pop(p), await focus(p)];
    await press('Enter'); await press('Shift+Tab'); out.back = [await pop(p), await focus(p)];
    /* 못 띄우는 저장소의 잠긴 줄은 건너뛴다 */
    await p.focus(V('repo')); await press('Enter'); const seen = []; for (let i = 0; i < 4; i++) { seen.push(await focus(p)); await press('ArrowDown'); } out.repo = seen;
    await press('Escape');
    /* 열린 동안만 화면 글쇠가 쉰다 */
    await p.focus(V('prio')); await press('Enter');
    for (const k of ['r', 'd', ';', '?', 'n', 'x']) await press(k);
    out.quiet = await p.evaluate(() => [!!document.querySelector('.ivp'), !!document.querySelector('dialog[open]'), !!document.querySelector('.hk-hint,.khint,[data-hint]'), document.activeElement.closest('.ivp') !== null]);
    await press('Escape'); await press('r');
    out.r = await p.evaluate(() => !!document.activeElement.closest('.composer'));
    /* 눌러 둔 Enter 가 열자마자 고르지 않는다 */
    await p.focus(V('prio')); await p.keyboard.down('Enter'); await p.keyboard.down('Enter'); await p.keyboard.down('Enter'); await p.keyboard.up('Enter');
    out.repeat = await pop(p);
    out.posts = posts.length;
    return out;
  },
  /* 고르면 한 번 보내고, 그 자리에서 도는 표시, 10초 되돌리기, 본문 편집 폼의 같은 칸 */
  async pick() {
    const p = await open(), out = {}, g = await gate(p, '/set');
    await p.evaluate(() => { document.querySelector('.pane.edit [name=title]').value = '치던 제목'; window._same = 1; });
    await p.click(V('prio')); await p.click(ROW('높음')); await g.came;
    out.busy = await p.evaluate(s => { const e = document.querySelector(s); return [e.querySelector('.ivx').textContent, e.getAttribute('aria-busy'), !!e.querySelector('.msr.spin'), !!document.querySelector('.ivp')]; }, V('prio'));
    await snap(p, 'busy');
    await p.click(V('prio'), { force: true }); out.shut = await pop(p);
    g.open(); await said(p, '우선순위를 높음으로'); await becomes(p, 'prio', '높음'); await snap(p, 'saved');
    out.toast = await toast(p); out.focus = await focus(p);
    const edit = () => p.evaluate(() => { const f = document.querySelector('.pane.edit form'); return [f.elements.title.value, f.elements.prio.value]; });
    out.edit = await edit();
    await p.click('.nx-toast button'); await said(p, '우선순위를 보통으로 되돌렸다'); await becomes(p, 'prio', '보통');
    out.undone = [await toast(p), await edit(), await p.evaluate(() => window._same)];
    out.posts = posts;
    return out;
  },
  async size() {
    const p = await open();
    await p.click(V('size')); await p.click(ROW('M 하루')); await said(p, '크기를'); await becomes(p, 'size', 'M 하루');
    return { toast: await toast(p) };
  },
  async owner() {
    const p = await open(), out = {};
    await p.click(V('owner')); out.go = await p.evaluate(() => document.querySelectorAll('.ivp .d.go').length);
    await p.click(ROW('클로드')); await said(p, '담당을'); await becomes(p, 'owner', '클로드');
    out.toast = await toast(p);
    return out;
  },
  /* 그새 바뀐 값 — 덮지 않고 지금 값과 「그래도」 */
  async stale() {
    const p = await open(), out = {};
    await other(p, '/set', { set: 'prio', prio: 'high' });
    await p.click(V('prio')); await p.click(ROW('낮음')); await told(p); await becomes(p, 'prio', '높음'); await snap(p, 'msg');
    out.msg = await msg(p); out.toast = await toast(p); out.hold = await held(p); out.focus = await focus(p);
    await p.click('[data-iv-msg] .btn:has-text("그래도")'); await said(p, '우선순위를 낮음으로'); await becomes(p, 'prio', '낮음');
    out.forced = [await msg(p), (await toast(p))[1]];
    out.posts = posts;
    return out;
  },
  async same() {
    const p = await open(), out = {};
    await other(p, '/set', { set: 'prio', prio: 'high' });
    await p.click(V('prio')); await p.click(ROW('높음')); await said(p, '이미'); await becomes(p, 'prio', '높음');
    out.toast = await toast(p); out.msg = await msg(p);
    /* 상태도 같은 꼴이다 */
    await other(p, '/state', { state: 'hold' });
    await p.click(V('state')); await p.click(ROW('진행')); await told(p); await becomes(p, 'state', '보류');
    out.state = await msg(p);
    await p.click('[data-iv-msg] [aria-label="닫기"]'); out.closed = [await msg(p), await held(p), await focus(p)];
    return out;
  },
  /* 답이 없는 저장 — 모른다고 말하고 바꾸기 전 값을 보인다 */
  async lost() {
    const p = await open(), out = {};
    await p.route('**/issues/*/set', r => r.abort(), { times: 1 });
    await p.click(V('prio')); await p.click(ROW('높음')); await told(p); await calm(p); await snap(p, 'msg');
    out.msg = await msg(p); out.word = await word(p, 'prio'); out.toast = await toast(p);
    out.stays = await p.evaluate(() => { wdFresh.check('push', false, true); return document.querySelector('[data-iv-msg]').hidden; });
    await p.click('[data-iv-msg] .btn:has-text("다시 저장")'); await said(p, '우선순위를 높음으로'); await becomes(p, 'prio', '높음');
    out.again = [await msg(p), (await toast(p))[1]];
    /* 저장은 됐는데 답만 잃었다 — 다시 저장하면 이미 그 값이라고 말한다 */
    await p.route('**/issues/*/set', async r => { await r.fetch(); await r.abort(); }, { times: 1 });
    await p.click(V('prio')); await p.click(ROW('낮음')); await told(p); await calm(p); out.before = await word(p, 'prio');
    await p.click('[data-iv-msg] .btn:has-text("다시 저장")'); await said(p, '이미'); await becomes(p, 'prio', '낮음');
    out.known = await toast(p);
    return out;
  },
  /* 닫으면 다시 챙길 날 줄이 걷히고 되돌리면 돌아온다 */
  async recheck() {
    const p = await open(), n = () => p.locator('.rc-line').count(), seen = [await n()];
    await p.click(V('state')); await p.click(ROW('완료로 닫기')); await said(p, '완료로 닫았다'); await becomes(p, 'state', '닫힘'); await calm(p); seen.push(await n());
    await p.click('.nx-toast button'); await said(p, '닫기를 취소했다'); await calm(p); seen.push(await n());
    return { seen };
  },
  /* 판 밖 등록 물음이 남은 닫기 — 화면을 옮기지 않는다 */
  async ask() {
    const p = await open(), out = {};
    await p.click(V('state')); await p.click(ROW('완료로 닫기')); await told(p); await calm(p); await snap(p, 'msg');
    out.msg = await msg(p); out.word = await word(p, 'state'); out.url = p.url(); out.href = await p.getAttribute('[data-iv-msg] a.btn', 'href');
    await p.click('[data-iv-msg] .btn:has-text("그래도 닫기")'); await said(p, '완료로 닫았다'); await becomes(p, 'state', '닫힘');
    out.posts = posts.map(x => [x[0], x[1].state, x[1].end, x[1].was, x[1].confirm_register || '']);
    await p.click('.nx-toast button'); await said(p, '닫기를 취소했다');
    return out;
  },
  /* DB 가 쓰기를 막는 이슈 */
  async refused() {
    const p = await open(), out = {};
    await p.click(V('prio')); await p.click(ROW('높음')); await told(p); await calm(p); await snap(p, 'msg');
    out.msg = await msg(p); out.word = await word(p, 'prio'); out.toast = await toast(p);
    await p.click(V('size')); await p.click(ROW('L 이틀+')); await p.waitForFunction(() => document.querySelector('[data-iv-msg] .t')); await calm(p);
    out.rows = await p.evaluate(() => document.querySelectorAll('[data-iv-msg] .iv-m').length); out.size = await word(p, 'size');
    return out;
  },
  /* 판을 연 채 화면이 스스로 다시 받을 때 */
  async fresh() {
    const p = await open(), out = {};
    await p.evaluate(() => { window._same = 1; });
    await p.click(V('prio')); await p.keyboard.press('ArrowDown'); out.at = await focus(p);
    await p.evaluate(() => { window._here = document.activeElement; wdFresh.check('push', false, true); });
    await p.waitForFunction(() => document.querySelector('.fr-bar'));
    /* 다른 저장이 꼬리 줄을 다시 그려도 판과 고르던 줄은 그대로다 */
    await p.evaluate(() => wdParts.redraw(['tail']));
    out.kept = [await pop(p), await focus(p), await p.evaluate(() => [window._same, window._here === document.activeElement, document.querySelector('.id-tail').hasAttribute('data-fresh-hold'), document.querySelector('.id-tail [data-v-open=prio]').getAttribute('aria-expanded')])];
    await p.keyboard.press('Escape'); out.after = [await held(p), await focus(p)];
    return out;
  },
  /* 저장이 도는 동안 다른 값, 같은 값 */
  async both() {
    const p = await open(), out = {}, g = await gate(p, '/set');
    await p.click(V('prio')); await p.dblclick(ROW('높음')); await g.came;
    await p.click(V('prio'), { force: true }); out.same = await pop(p);
    await p.click(V('owner')); await p.click(ROW('클로드'));
    await p.click(V('state')); await p.click(ROW('보류'));
    await p.click(V('size')); out.third = await pop(p);      /* 앞 저장이 끝나 꼬리 줄이 다시 그려져도 열어 둔 판은 산다 */
    out.sent = posts.length;
    out.busy = await p.evaluate(() => [...document.querySelectorAll('.id-tail [aria-busy]')].map(e => e.getAttribute('data-v-open')));
    g.open(); await becomes(p, 'state', '보류'); await calm(p);
    out.words = [await word(p, 'prio'), await word(p, 'owner'), await word(p, 'state'), await pop(p), await msg(p)];
    out.posts = posts.map(x => [x[0], x[1].prio || x[1].owner || x[1].state, x[1].seen || x[1].was]);
    return out;
  },
  /* 앞 저장이 함께 바꾼 값(팀 담당)을 잇달아 고른다 — 가드는 다시 그린 판의 것이다 */
  async chain() {
    const p = await open(), out = {}, g = await gate(p, '/set');
    await p.click(V('owner')); await p.click(ROW('직접')); await g.came;
    await p.click(V('assignee')); await p.click(ROW('bob'));
    g.open(); await becomes(p, 'assignee', 'bob');
    out.msg = await msg(p); out.seen = posts.map(x => x[1].seen);
    return out;
  },
  /* 한 저장이 막혀도 뒤 저장의 성공이 그 까닭을 지우지 않는다. 새로 고르면 지운다 */
  async keepwhy() {
    const p = await open(), out = {}, g = await gate(p, '/set');
    await other(p, '/set', { set: 'prio', prio: 'high' });
    await p.click(V('prio')); await p.click(ROW('낮음')); await g.came;
    await p.click(V('size')); await p.click(ROW('S 반나절'));
    g.open(); await becomes(p, 'size', 'S 반나절'); out.kept = (await msg(p))[0];
    const h = await gate(p, '/set'); await p.click(V('size')); await p.click(ROW('M 하루')); await h.came; out.cleared = await msg(p); h.open(); await becomes(p, 'size', 'M 하루');
    return out;
  },
  async state() {
    const p = await open(), out = {};
    await p.click(V('state')); await p.click(ROW('절단으로 닫기')); await said(p, '절단으로 닫았다'); await becomes(p, 'state', '닫힘');
    out.closed = await p.evaluate(() => [!!document.querySelector('.id-done form:not([hidden])'), document.querySelector('.pane.edit form [name=state]').value]);
    await p.click(V('state')); out.again = await p.evaluate(() => document.querySelector('.ivp .vg').textContent); await p.keyboard.press('Escape');
    await p.click('.nx-toast button'); await said(p, '닫기를 취소했다'); await becomes(p, 'state', '진행');
    return out;
  },
  /* 인계로 닫기 — 저장하지 않고 후속 등록 칸의 제목으로 */
  async hand() {
    const p = await open(), out = {};
    const box = () => p.evaluate(() => document.querySelector('details.logw').open);      /* 접힌 칸을 편다(결정 10) */
    out.box = [await box()];
    await p.click(V('state')); await p.click(ROW('인계로 닫기'));
    out.box.push(await box());
    out.at = await p.evaluate(() => { const a = document.activeElement, r = a.getBoundingClientRect(); return [a.name, !!a.closest('.cp-follow'), r.top >= 0 && r.bottom <= innerHeight, !!document.querySelector('.ivp')]; });
    out.posts = posts.length;
    return out;
  },
  /* 프로젝트 — 찾기, 하나, 여럿 */
  async projs() {
    const p = await open(), out = {};
    await p.click(V('proj')); out.find = await p.evaluate(() => document.activeElement.hasAttribute('data-vp-find'));
    const left = () => p.evaluate(() => [...document.querySelectorAll('.ivp [data-vp-one] [role=listbox] .vo')].filter(e => e.getClientRects().length).map(e => e.querySelector('.n').textContent));
    await p.keyboard.type('없는것'); out.none = [await left(), await p.isVisible('.ivp [data-vp-none]')];
    await p.fill('.ivp [data-vp-find]', '일감 7'); out.left = await left();
    await p.keyboard.press('r'); await p.keyboard.press('Backspace'); out.typed = await p.inputValue('.ivp [data-vp-find]');
    await p.keyboard.press('Enter'); await said(p, '프로젝트를'); await becomes(p, 'proj', '일감 7');
    await p.click(V('proj')); await p.click('.ivp [data-vp-more]');
    out.many = await p.evaluate(() => [document.querySelector('.ivp [data-vp-one]').hidden, document.querySelectorAll('.ivp [data-vp-many] .vo[aria-selected=true]').length, document.activeElement.closest('.ivp') !== null]);
    await snap(p, 'many');
    await p.click('.ivp [data-vp-many] .vo:has(.n:text-is("일감 2"))'); out.open = await pop(p);
    out.mark = await p.evaluate(() => [...document.querySelectorAll('.ivp [data-vp-many] .vo[aria-selected=true]')].map(e => e.firstElementChild.textContent));
    await p.click('.ivp [data-vp-save]'); await said(p, '프로젝트를'); await calm(p); out.two = await word(p, 'proj');
    await p.click(V('proj')); out.first = await p.evaluate(() => document.querySelector('.ivp [data-vp-many]').hidden);
    await p.click('.ivp [data-vp-save]'); out.nochange = [await pop(p), posts.length];
    return out;
  },
  /* 저장소 — 주소 조각과 「바꾸기」, 저장과 되돌리기 */
  async repo() {
    let p = await open('#irepo'), out = {};
    await p.waitForSelector('.ivp'); out.hash = [await pop(p), p.url().endsWith('/issues/' + iid), await p.evaluate(() => document.getElementById('irepo').matches(':target'))];
    await p.click(ROW('관제소')); await said(p, '#'); await becomes(p, 'repo', '관제소'); out.toast = await toast(p); out.focus = await focus(p);
    out.tags = await p.evaluate(() => document.querySelector('.pane.edit [name=tags]').value);
    await p.click('.nx-toast button'); await becomes(p, 'repo', 'Alpha');
    p = await open('#irepo-row'); await p.waitForSelector('.ivp'); out.row = await pop(p);
    p = await open('#irepo', { width: 820, height: 800 }); await p.waitForSelector('.ivp'); out.narrow = [await pop(p), await p.evaluate(() => getComputedStyle(document.getElementById('irepo')).display)];
    p = await open('#ival'); await p.waitForFunction(() => document.activeElement.getAttribute('data-v-open') === 'state'); out.ival = [await pop(p), await focus(p)];
    out.posts = posts.map(x => [x[0], x[1].key, x[1].was, x[1].undo || '']);
    return out;
  },
  /* ⋯ 접이의 「바꾸기」 — ⋯ 를 닫고 꼬리 줄에서 연다. 못 띄우는 지금 저장소는 잠긴 줄이라 초점은 고를 수 있는 첫 줄이다 */
  async change() {
    const p = await open(), out = {};
    await p.click('#imore>summary'); await p.evaluate(() => { document.querySelector('.id-mpanel .lfold').open = true; });
    await p.click('.id-mpanel a[href="#irepo-row"]');
    out.link = [await pop(p), await p.evaluate(() => document.getElementById('imore').open), p.url().includes('#'), await focus(p)];
    await p.keyboard.press('Escape'); out.back = await focus(p);
    return out;
  },
  /* 어긋남 줄의 「맞다」 — 판이 새 글로 바뀌고 열린 채다 */
  async confirm() {
    const p = await open(), out = {};
    await p.click(V('repo')); await p.click('.ivp form[data-repo-confirm] button'); await said(p, '제목은 다르지만');
    await p.waitForFunction(() => !document.querySelector('.ivp form[data-repo-confirm]'));
    out.pop = await pop(p); out.inside = await p.evaluate(() => !!document.activeElement.closest('.ivp'));
    return out;
  },
  /* 폰 꼬리 줄 → 시트. 뒤로 가기는 시트만 닫고, 이슈 화면의 기록은 그대로다 */
  async tailSheet() {
    const p = await phone(), out = { keys: {} };
    const len = await p.evaluate(() => history.length);
    for (const k of await p.evaluate(() => [...document.querySelectorAll('.id-tail .ivb[data-v-open]')].filter(e => e.getClientRects().length).map(e => e.getAttribute('data-v-open')))) {
      await p.tap(V(k)); await inPanel(p, k); await settled(p);
      out.keys[k] = [(await sheet(p)).title, await p.evaluate(() => Math.min(...[...document.querySelectorAll('.sheet .ivs .vo')].map(e => e.getBoundingClientRect().height)) >= 48), await p.evaluate(() => document.activeElement.matches('input')), await focus(p)];
      await snap(p, k);
      await p.tap('.sheet .sclose:visible'); await shut(p);
    }
    await p.tap(V('prio')); await inPanel(p, 'prio'); await settled(p);
    out.open = [await held(p), await p.getAttribute(V('prio'), 'aria-expanded'), await pop(p), (await sheet(p)).back, await p.getAttribute('.sheet', 'aria-label'), await p.evaluate(() => history.length) - len];
    out.small = await p.evaluate(() => [...document.querySelectorAll('.sheet button')].filter(e => e.getClientRects().length && Math.round(Math.min(e.getBoundingClientRect().height, e.getBoundingClientRect().width)) < 44).map(e => e.outerHTML.slice(0, 80)));
    out.over = await p.evaluate(() => { const s = document.querySelector('.sheet'); return [s.scrollWidth - s.clientWidth, s.getBoundingClientRect().bottom <= innerHeight + .5]; });
    await p.goBack(); await shut(p); out.back = [path(p), await held(p), await focus(p), await p.getAttribute(V('prio'), 'aria-expanded')];
    await p.tap(V('prio')); await inPanel(p, 'prio'); await p.keyboard.press('Escape'); await shut(p); out.esc = [path(p), await held(p), await focus(p)];
    /* 막을 누른 손가락이 그 밑의 값을 열지 않는다 */
    await p.tap(V('prio')); await inPanel(p, 'prio'); await settled(p);
    const t = await p.evaluate(s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, document.querySelector('.sheet').getBoundingClientRect().y]; }, V('size'));
    await p.touchscreen.tap(t[0], t[1]); await shut(p); await p.waitForTimeout(100); out.scrim = [t[1] < t[2], await sheet(p), await held(p)];
    await p.tap(V('prio')); await inPanel(p, 'prio'); await p.tap(SR('높음')); await said(p, '우선순위를 높음으로'); await shut(p); await becomes(p, 'prio', '높음'); await snap(p, 'saved');
    out.pick = [await toast(p), await focus(p), await held(p), posts.length];
    await p.tap('.nx-toast button'); await becomes(p, 'prio', '보통');
    await p.goBack(); out.left = path(p);
    return out;
  },
  /* 폰 설정 시트 → 판 → 뒤로 → 설정 → 뒤로 → 이슈 → 뒤로 → 앞 화면 */
  async setSheet() {
    const p = await phone(), out = {};
    await p.evaluate(() => { document.querySelector('.pane.edit [name=title]').value = '치던 제목'; });
    await p.tap('.id-set'); await inSet(p); await settled(p); out.start = await sheet(p); await snap(p, 'set');
    await p.evaluate(() => { document.querySelector('.sheet').scrollTop = 60; }); const y = await p.evaluate(() => document.querySelector('.sheet').scrollTop);
    await p.tap(SET('proj')); await inPanel(p, 'proj'); await settled(p); out.panel = [await sheet(p), await p.evaluate(() => document.activeElement.matches('input')), await p.evaluate(s => document.querySelector(s).parentNode.open, SET('proj'))]; await snap(p, 'proj');
    await p.tap('.sheet .ivs [data-vp-more]'); out.many = await p.evaluate(() => [document.activeElement.matches('input'), !!document.activeElement.closest('.ivs')]);
    await p.goBack(); await inSet(p); out.back = [await sheet(p), await p.evaluate(() => document.querySelector('.sheet').scrollTop) === y, await focus(p), path(p)];
    await p.tap(SET('prio')); await inPanel(p, 'prio'); await p.tap('.sheet .iv-bk'); await inSet(p); out.arrow = await sheet(p);
    await p.tap(SET('prio')); await inPanel(p, 'prio'); await p.keyboard.press('Escape'); await inSet(p); out.esc = await sheet(p);
    const g = await gate(p, '/set');
    await p.tap(SET('prio')); await inPanel(p, 'prio'); await p.tap(SR('높음')); await g.came; await inSet(p);
    out.busy = await p.evaluate(s => { const e = document.querySelector(s); return [e.getAttribute('aria-busy'), !!e.querySelector('.v .spin'), e.querySelector('.v').textContent.includes('높음')]; }, SET('prio'));
    await p.tap(SET('prio'), { force: true }); out.shut = (await sheet(p)).panel;
    g.open(); await said(p, '우선순위를 높음으로'); await rowBecomes(p, 'prio', '높음'); await snap(p, 'saved');
    out.saved = [await sheet(p), await toast(p), await focus(p), await word(p, 'prio'), await p.evaluate(() => { const f = document.querySelector('.pane.edit form').elements; return [f.title.value, f.prio.value]; })];
    await p.waitForFunction(() => { const t = document.querySelector('.nx-toast'), c = t && getComputedStyle(t);
      return t && !t.getAnimations({ subtree: true }).some(a => a.playState === 'running') && ['none', 'matrix(1, 0, 0, 1, 0, 0)'].includes(c.transform) && c.opacity === '1'; });
    out.hit = await p.evaluate(() => { const t = document.querySelector('.nx-toast button'), r = t.getBoundingClientRect(); return [document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === t, r.height >= 44 && r.width >= 44]; });
    await p.tap('.nx-toast button'); await said(p, '우선순위를 보통으로 되돌렸다'); await rowBecomes(p, 'prio', '보통'); out.undone = [await sheet(p), await p.evaluate(() => document.querySelector('.pane.edit form').elements.prio.value)];
    await p.goBack(); await shut(p); out.closed = [path(p), await held(p), await focus(p), await p.evaluate(() => document.getElementById('iset').parentNode.className)];
    await p.tap('.id-set'); await inSet(p); await p.tap(SET('size')); await inPanel(p, 'size'); await p.tap('.sheet .sclose:visible'); await shut(p); out.x = [path(p), await held(p), await p.evaluate(() => document.querySelectorAll('#iset').length)];
    await p.tap('.id-set'); await inSet(p); out.again = await sheet(p); await p.goBack(); await shut(p);
    await p.goBack(); out.left = path(p); out.posts = posts.length;
    return out;
  },
  /* 못 바꾼 까닭 — 설정 시트가 열려 있으면 시트 맨 위에도 선다 */
  async setWhy() {
    const p = await phone(), out = {}, inn = '.sheet>[data-iv-msg]';
    await p.tap('.id-set'); await inSet(p); await other(p, '/set', { set: 'prio', prio: 'high' });
    await p.tap(SET('prio')); await inPanel(p, 'prio'); await p.tap(SR('낮음')); await told(p); await rowBecomes(p, 'prio', '높음'); await snap(p, 'msg');
    out.in = await p.evaluate(s => { const e = document.querySelector(s), i = document.querySelector('.sheet>#iset'); return [e.querySelector('.t').textContent, e.getBoundingClientRect().bottom <= i.getBoundingClientRect().top, e.getClientRects().length]; }, inn);
    out.page = await msg(p);
    await p.goBack(); await shut(p); out.after = await msg(p); await snap(p, 'page');
    await p.tap('.id-set'); await inSet(p); out.reopen = await p.evaluate(s => document.querySelector(s).querySelectorAll('.iv-m').length, inn);
    await p.tap(inn + ' .btn:has-text("그래도")'); await said(p, '우선순위를 낮음으로'); await rowBecomes(p, 'prio', '낮음');
    out.forced = [await p.evaluate(s => document.querySelector(s).hidden, inn), await msg(p), (await sheet(p)).title];
    return out;
  },
  /* 답하러 가기 — 시트를 걷고 그 물음으로 */
  async setAsk() {
    const p = await phone(), out = {};
    await p.tap('.id-set'); await inSet(p); await p.tap(SET('state')); await inPanel(p, 'state'); await p.tap(SR('완료로 닫기')); await told(p); await calm(p); await inSet(p);
    await p.tap('.sheet>[data-iv-msg] .btn:has-text("답하러 가기")'); await shut(p); await p.waitForFunction(() => location.hash === '#idec');
    await p.waitForTimeout(150);
    out.at = await p.evaluate(() => { const r = document.getElementById('idec').getBoundingClientRect(); return r.top < innerHeight && r.bottom > 0; }); out.path = path(p);
    return out;
  },
  async handSheet() {
    const p = await phone(), out = {};
    const at = () => p.evaluate(() => { const a = document.activeElement, r = a.getBoundingClientRect(); return [a.name, !!a.closest('.cp-follow'), r.top >= 0 && r.bottom <= innerHeight]; });
    const there = () => p.waitForFunction(() => document.activeElement.name === 'title' && document.activeElement.closest('.cp-follow'));
    await p.tap(V('state')); await inPanel(p, 'state'); await p.tap(SR('인계로 닫기')); await shut(p); await there(); await p.waitForTimeout(150); out.tail = await at();
    await p.evaluate(() => { document.activeElement.blur(); document.querySelector('details.logw').open = false; window.scrollTo(0, 0); });
    await p.tap('.id-set'); await inSet(p); await p.tap(SET('state')); await inPanel(p, 'state'); await p.tap(SR('인계로 닫기')); await shut(p); await there(); await p.waitForTimeout(150); out.set = await at();
    out.posts = posts.length; await p.goBack(); out.left = path(p);
    return out;
  },
  /* 돌린 화면과 넓어진 창 */
  async turn() {
    const p = await phone(), out = {}, size = (w, h) => p.setViewportSize({ width: w, height: h });
    await p.tap(V('prio')); await inPanel(p, 'prio'); await size(844, 390); await p.waitForTimeout(100); await settled(p);
    out.land = [(await sheet(p)).panel, await p.evaluate(() => { const r = document.querySelector('.sheet').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight + .5; })]; await snap(p, 'land');
    await size(1280, 800); await shut(p); out.wide = [await held(p), await p.getAttribute(V('prio'), 'aria-expanded'), path(p)];
    await p.click(V('prio')); out.float = await pop(p);
    await size(390, 844); await p.waitForFunction(() => !document.querySelector('.ivp')); out.narrow = await held(p);
    await p.tap('.id-set'); await inSet(p); await p.tap(SET('tags')); await inPanel(p, 'tags'); await p.fill('.sheet .ivs input[name=tags]', '친 글');
    await size(844, 390); await p.waitForTimeout(100); out.typed = [(await sheet(p)).panel, await p.inputValue('.sheet .ivs input[name=tags]')];
    await size(1280, 800); await shut(p); out.home = await p.evaluate(() => [document.getElementById('iset').parentNode.className, document.querySelectorAll('#iset').length, document.querySelector('#iset summary[data-v-open=kind]').getClientRects().length > 0]); out.held = await held(p);
    await size(390, 844); await p.tap('.id-set'); await inSet(p); out.again = await sheet(p); await p.goBack(); await shut(p);
    await p.goBack(); out.left = path(p);
    return out;
  },
  /* 저장소로 오는 길 — 주소 조각, ⋯ 시트의 「바꾸기」 */
  async repoSheet() {
    let p = await phone('#irepo'), out = {};
    await inPanel(p, 'repo'); await settled(p); out.hash = [(await sheet(p)).title, p.url().endsWith('/issues/' + iid), await p.evaluate(() => getComputedStyle(document.getElementById('irepo')).display)]; await snap(p, 'repo');
    await p.goBack(); await shut(p); out.back = path(p); await p.goBack(); out.left = path(p);
    p = await phone('#irepo-row'); await inPanel(p, 'repo'); out.row = (await sheet(p)).title;
    p = await phone(); await p.tap('label.fabmain'); await p.waitForTimeout(350); await p.tap('.fabact[data-fk=more]'); await p.waitForSelector('.sheet.on>.id-mpanel'); await p.tap('.sheet .lfold>summary'); await p.waitForTimeout(400);
    await p.tap('.sheet a[href="#irepo"]:visible'); await inPanel(p, 'repo'); out.more = await sheet(p);
    await p.goBack(); await p.waitForFunction(() => document.querySelector('.sheet.on>.id-mpanel').getClientRects().length > 0); out.moreBack = (await sheet(p)).title;
    await p.tap('.sheet a[href="#irepo"]:visible'); await inPanel(p, 'repo'); await p.tap(SR('Alpha')); await said(p, '#'); await becomes(p, 'repo', 'Alpha'); out.picked = await sheet(p);
    await p.goBack(); await shut(p); out.end = [path(p), await p.evaluate(() => document.querySelector('.id-mpanel').parentNode.id)];
    await p.goBack(); out.gone = path(p);
    return out;
  },
  /* 넓은 터치 창(1000~1179)도 폰이다(이슈 #20621 결정 19) — 설정은 쪽에 안 서고 시트로 뜬다 */
  async wideTouch() {
    const p = await phone('#irepo-row', { width: 1100, height: 800 }), out = {};
    await inPanel(p, 'repo'); await settled(p); out.hash = [(await sheet(p)).title, (await sheet(p)).back, p.url().endsWith('/issues/' + iid)]; await snap(p, 'repo'); await p.tap('.sheet .sclose:visible'); await shut(p);
    out.more = await p.isVisible('#imore>summary');
    const rows = () => p.evaluate(() => [...document.querySelectorAll('#iset summary[data-v-open]')].filter(e => e.getClientRects().length).map(e => e.getAttribute('data-v-open')));
    out.page = await rows(); await p.tap('.id-set'); await inSet(p); await settled(p); out.rows = await rows(); await snap(p, 'set');
    await p.tap(SET('proj')); await inPanel(p, 'proj'); out.proj = (await sheet(p)).back; await p.goBack(); await inSet(p);
    await p.tap(SET('kind')); await inPanel(p, 'kind'); await p.tap(SR('긴급')); await said(p, '부류를'); await inSet(p); await rowBecomes(p, 'kind', '긴급');
    await p.goBack(); await shut(p); out.home = await p.evaluate(() => document.getElementById('iset').parentNode.className); out.at = path(p);
    return out;
  },
  /* 옆 칸의 줄(마우스) — 그 줄 아래에 320px */
  async side() {
    const p = await open(), out = { box: {} };
    out.rows = await p.evaluate(() => [...document.querySelectorAll('#iset summary[data-v-open]')].filter(e => e.getClientRects().length).map(e => e.getAttribute('data-v-open')));
    for (const k of out.rows) {
      await p.click(SET(k));
      out.box[k] = [await pop(p), ...await p.evaluate(s => { const r = document.querySelector('.ivp').getBoundingClientRect(), a = document.querySelector(s), q = a.getBoundingClientRect(); return [Math.round(r.width), r.top >= q.bottom || r.bottom <= q.top, r.right <= innerWidth - 16 + .5, a.getAttribute('aria-expanded'), a.parentNode.open]; }, SET(k)), await focus(p)];
      await snap(p, k); if (k !== 'dates') await p.keyboard.press('Escape');
    }
    await p.click(SET('dates')); out.toggle = await pop(p);
    await p.focus(SET('kind')); await p.keyboard.press('Enter'); out.enter = await pop(p); await p.keyboard.press('Escape'); out.esc = [await pop(p), await focus(p), await held(p)];
    await p.keyboard.press('ArrowDown'); out.down = await pop(p); await p.keyboard.press('Escape');
    const g = await gate(p, '/set'); await p.click(SET('kind')); await p.click(ROW('긴급')); await g.came;
    out.busy = await p.evaluate(s => { const e = document.querySelector(s); return [e.getAttribute('aria-busy'), !!e.querySelector('.v .spin')]; }, SET('kind')); await p.click(SET('kind'), { force: true }); out.shut = await pop(p);
    g.open(); await said(p, '부류를'); await rowBecomes(p, 'kind', '긴급'); out.focus = await focus(p);
    await p.click('.nx-toast button'); await rowBecomes(p, 'kind', '일반');
    await p.click(SET('tags')); await p.fill('.ivp input[name=tags]', 'a,c'); await p.keyboard.press('Enter'); await said(p, '태그를'); await rowBecomes(p, 'tags', '#a #c'); out.tags = await p.evaluate(() => document.querySelector('.pane.edit form').elements.tags.value);
    await p.click(SET('dates')); await p.fill('.ivp input[name=due]', '2030-01-02'); await p.click('.ivp .vf button'); await said(p, '마감을'); await rowBecomes(p, 'dates', '마감 2030-01-02 · 약속일 없음');
    /* 좁은 마우스 창 — 설정 칸은 CSS 시트이고 판은 그 위에 뜬다 */
    await p.setViewportSize({ width: 600, height: 800 }); await p.click('.id-set'); await p.waitForFunction(() => document.getElementById('iset').matches(':target')); await p.click(SET('kind'));
    out.narrow = [await pop(p), await p.evaluate(() => { const e = document.querySelector('.ivp'), r = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + 20)); })]; await snap(p, 'narrow');
    return out;
  },
  /* 409 뒤에도 친 글이 남는다 */
  async typed() {
    const out = {};
    for (const [w, go, at] of [['desk', async p => p.click(SET('tags')), '.ivp'], ['phone', async p => { if (!await sheet(p)) { await p.tap('.id-set'); await inSet(p); } await p.tap(SET('tags')); await inPanel(p, 'tags'); }, '.sheet .ivs']]) {
      const p = w === 'desk' ? await open() : await phone(), x = `mine-${w}`;
      await go(p); await other(p, '/set', { set: 'tags', tags: w + '-남' });
      await p.fill(at + ' input[name=tags]', x); await p.locator(at + ' .vf button').click(); await told(p); await calm(p); await rowBecomes(p, 'tags', '#' + w + '-남');
      out[w] = [(await msg(p))]; await go(p); await snap(p, w);
      out[w].push(await p.inputValue(at + ' input[name=tags]'), await p.evaluate(s => (document.querySelector(s + ' [data-vp-draft]') || {}).textContent, at));
      await p.locator(at + ' .vf button').click(); await said(p, '태그를'); await rowBecomes(p, 'tags', '#' + x); await go(p);
      out[w].push(await p.inputValue(at + ' input[name=tags]'), await p.evaluate(s => !!document.querySelector(s + ' [data-vp-draft]'), at), await msg(p));
    }
    const p = await open(); await p.click(SET('dates')); await other(p, '/set', { set: 'due', due: '2030-05-05' }); await p.fill('.ivp input[name=due]', '2030-01-02'); await p.click('.ivp .vf button'); await told(p); await rowBecomes(p, 'dates', '마감 2030-05-05 · 약속일 없음');
    out.dates = (await msg(p))[0]; await p.click(SET('dates')); out.kept = await p.inputValue('.ivp input[name=due]');
    return out;
  },
  /* 기다리던 저장의 값을 그새 남이 바꿨다 — 덮지 않는다 */
  async third() {
    const p = await open(), out = {}, g = await gate(p, '/set');
    await p.click(V('prio')); await p.click(ROW('높음')); await g.came;
    await p.click(V('size')); await p.click(ROW('S 반나절')); await other(p, '/set', { set: 'size', size: 'L' });
    g.open(); await told(p); await becomes(p, 'size', 'L 이틀+'); await becomes(p, 'prio', '높음');
    out.msg = await msg(p); out.seen = posts.map(x => x[1].seen);
    return out;
  },
  /* 앞 저장이 함께 채운 값도 그새 남이 바꿨으면 덮지 않는다 */
  async thirdChain() {
    const p = await open(), out = {}, g = await gate(p, '/set');
    await p.click(V('owner')); await p.click(ROW('직접')); await g.came;
    await p.click(V('assignee')); await p.click(ROW('bob')); await other(p, '/set', { set: 'assignee', assignee: 'carol' });
    g.open(); await told(p); await becomes(p, 'assignee', 'carol'); out.msg = await msg(p); out.seen = posts.map(x => x[1].seen);
    return out;
  },
  /* 알림이 섰고 자리는 아직 다시 그려지지 않았을 때 누른 「되돌리기」 — 버리지 않고 뒤에 세운다. 다시 그리기가 실패해도 같다 */
  async undoEarly() {
    const out = {};
    for (const how of ['drawn', 'failed']) {
      const p = await open(), from = posts.length, g = await gateRedraw(p, how === 'failed');
      await p.click(V('prio')); await p.click(ROW('높음')); await said(p, '우선순위를 높음으로'); await g.came;
      await p.click('.nx-toast button'); await p.evaluate(() => new Promise(r => setTimeout(r, 0)));
      const busy = () => p.evaluate(s => { const e = document.querySelector(s); return [e.querySelector('.ivx').textContent, e.getAttribute('aria-busy'), e.querySelectorAll('.spin').length]; }, V('prio'));
      out[how] = [await busy(), posts.length - from];
      await p.click(V('prio'), { force: true }); out[how].push(await pop(p));
      const u = await gate(p, '/set'); g.open(); await u.came; out[how].push(await busy());      /* 앞 저장의 마무리가 뒤 저장의 표시를 걷지 않는다 */
      u.open(); await said(p, '우선순위를 보통으로 되돌렸다'); await becomes(p, 'prio', '보통'); await calm(p);
      out[how].push(await p.evaluate(s => document.querySelector(s).querySelectorAll('.spin').length, V('prio')), posts.length - from, await msg(p));
    }
    return out;
  },
  /* 까닭 줄의 「그래도」도 같다. 두 번 눌러도 한 번만 간다 */
  async forceEarly() {
    const p = await open(), out = {};
    await other(p, '/set', { set: 'prio', prio: 'high' });
    const g = await gateRedraw(p); await p.click(V('prio')); await p.click(ROW('낮음')); await told(p); await g.came;
    await p.dblclick('[data-iv-msg] .btn:has-text("그래도")'); out.word = await word(p, 'prio');
    g.open(); await said(p, '우선순위를 낮음으로'); await becomes(p, 'prio', '낮음'); out.posts = posts.length; out.msg = await msg(p);
    return out;
  },
  /* 저장소 되돌리기도 그새 남이 바꾼 값을 덮지 않는다 */
  async repoUndo() {
    const p = await open(), out = {};
    await p.click(V('repo')); await p.click(ROW('관제소')); await said(p, '#'); await becomes(p, 'repo', '관제소');
    out.other = (await other(p, '/repo', { key: 'aa-fork', token: await p.inputValue('#iset form.kvform [name=token]') })).status();
    await p.click('.nx-toast button'); await told(p); await becomes(p, 'repo', 'Alpha-fork');
    out.msg = await msg(p); out.undo = posts[1][1];
    return out;
  },
  /* 태그 칸에 치다 닫았다 — 글은 남고, 닫힌 시트의 칸이 다시 받기를 막지 않는다. `shuts` 는 시트를 닫는 길 */
  async leftSheet() {
    const out = {};
    for (const [how, shuts] of [['back', async p => { await p.goBack(); await inSet(p); await p.goBack(); }], ['x', p => p.tap('.sheet .sclose:visible')]]) {
      const p = await phone();
      await p.tap('.id-set'); await inSet(p); await p.tap(SET('tags')); await inPanel(p, 'tags'); await settled(p);
      await p.fill('.sheet .ivs input[name=tags]', 'a,b,쓰다 만'); const typing = await dirty(p);
      if (how === 'x') await p.evaluate(() => { const s = document.querySelector('.sheet'); window._down = []; new MutationObserver(() => { if (!s.classList.contains('on')) _down.push((s.querySelector('.ivs input[name=tags]') || {}).value); }).observe(s, { attributes: true, attributeFilter: ['class'] }); });
      await shuts(p); await shut(p);
      out[how] = [typing, await dirty(p), await held(p), how === 'x' ? await p.evaluate(() => _down[0]) : null];
      await p.tap('.id-set'); await inSet(p); await p.tap(SET('tags')); await inPanel(p, 'tags'); await settled(p);
      out[how].push(await tagBox(p, '.sheet .ivs')); await snap(p, how);
      await p.locator('.sheet .ivs .vf button').click(); await said(p, '태그를'); await rowBecomes(p, 'tags', '#a #b #쓰다 만'); await p.goBack(); await shut(p); out[how].push(await dirty(p));
      await other(p, '/set', { set: 'tags', tags: 'a,b' });
    }
    return out;
  },
  /* 마우스 — 바깥을 눌러 닫아도 남는다. 처음 글로 돌려놓고 닫으면 안 남는다. 그새 값이 바뀌었으면 말한다 */
  async leftPop() {
    const p = await open(), out = {}, typeIt = async t => { await p.click(SET('tags')); await p.fill('.ivp input[name=tags]', t); await p.click('.id-hrow .card-title'); };
    const again = async () => { await p.click(SET('tags')); const x = await tagBox(p, '.ivp'); await p.keyboard.press('Escape'); return x; };
    await typeIt('a,b,c'); out.shut = [await pop(p), posts.length]; out.kept = await again();
    await other(p, '/set', { set: 'tags', tags: 'a,b,z' }); await p.click(V('prio')); await p.click(ROW('높음')); await becomes(p, 'prio', '높음');
    out.moved = await again();
    await typeIt('a,b,z'); out.same = await again();
    await p.click(SET('dates')); await p.fill('.ivp input[name=promised]', '2030-01-02'); await p.click('.id-hrow .card-title');
    await p.click(SET('dates')); out.dates = await p.evaluate(() => [document.querySelector('.ivp input[name=due]').value, document.querySelector('.ivp input[name=promised]').value]);
    return out;
  },
  /* 막힌 글을 다시 보내 보니 이미 그 값이다 — 남은 글을 지운다 */
  async draftSame() {
    const p = await open(), out = {};
    await p.route('**/issues/*/set', r => r.abort(), { times: 1 });
    await p.click(SET('tags')); await p.fill('.ivp input[name=tags]', 'a,q'); await p.click('.ivp .vf button'); await told(p); await calm(p);
    await other(p, '/set', { set: 'tags', tags: 'a,q' });
    await p.click('[data-iv-msg] .btn:has-text("다시 저장")'); await said(p, '이미'); await rowBecomes(p, 'tags', '#a #q');
    await other(p, '/set', { set: 'tags', tags: 'b' }); await p.click(V('prio')); await p.click(ROW('높음')); await becomes(p, 'prio', '높음');
    await p.click(SET('tags')); out.box = await tagBox(p, '.ivp');
    return out;
  },
  /* 부류의 거절 글은 화면의 부류 값과 같은 꼴이다 */
  async kindStale() {
    const p = await open(), out = {};
    await other(p, '/set', { set: 'kind', kind: 'urgent' });
    await p.click(SET('kind')); await p.click(ROW('기한')); await told(p); await rowBecomes(p, 'kind', '긴급'); out.msg = await msg(p);
    return out;
  },
  /* 셸 시트가 없는 터치 문서 — 설정이 CSS 시트로 뜨고 줄이 다 선다. 꼬리 줄에 없는 프로젝트와 팀 담당도 여기서 고친다 */
  async noShell() {
    const out = {};
    for (const q of ['?wdiw=1', '?chrome=0']) {
      const p = await open(q, { width: 700, height: 900 }, true);
      await p.tap('.id-set'); await p.waitForFunction(() => document.getElementById('iset').matches(':target'));
      out[q] = [await p.evaluate(() => !!(window.esqSheet && window.esqSwipe && esqSwipe.phone())), await p.evaluate(() => [...document.querySelectorAll('#iset summary[data-v-open]')].filter(e => e.getClientRects().length).map(e => e.getAttribute('data-v-open')))];
      await p.tap(SET('proj')); await p.waitForSelector('.ivp'); await p.tap(ROW('일감 1')); await said(p, '프로젝트를'); await rowBecomes(p, 'proj', '일감 1'); await snap(p, 'rows');
      await other(p, '/set', { set: 'projects', project_ids: '' });
    }
    return out;
  },
  /* 저장소를 바꾸는 동안 옛 글로 친 태그 — 저장소를 되돌려 놓지 않는다. 태그에서 저장소를 바꾼 뒤 고른 저장소는 저장된다 */
  async tagRepo() {
    const p = await open(), out = {}, g = await gate(p, '/repo');
    await p.click(V('repo')); await p.click(ROW('관제소')); await g.came;
    await p.click(SET('tags')); await p.fill('.ivp input[name=tags]', 'x,repo:aa'); await p.click('.ivp .vf button');
    g.open(); await told(p); await calm(p); await becomes(p, 'repo', '관제소'); out.msg = await msg(p);
    await p.click('[data-iv-msg] [aria-label="닫기"]');
    const h = await gate(p, '/set'); await p.click(SET('tags')); await p.fill('.ivp input[name=tags]', 'x,repo:aa'); await p.click('.ivp .vf button'); await h.came;
    await p.click(V('repo')); await p.click(ROW('Alpha-fork')); h.open(); await becomes(p, 'repo', 'Alpha-fork'); await calm(p); out.after = await msg(p); out.was = posts.filter(x => x[0] === '/repo').map(x => x[1].was);
    return out;
  },
};
const out = await S[scene]();
out.errs = errs;
console.log(JSON.stringify(out));
await b.close();
"""


def _run(live, scene, iid, tmp_path):  # noqa: F811
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    p = subprocess.run(["node", str(js), scene, live.base, str(iid), SHOTS], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "HOME": HOME})
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got.pop("errs") == []
    return got


def _issue(conn, **kw):
    iid = tracker.create(conn, kw.pop("title", "값을 바꾸는 이슈"), size=kw.pop("size", "M"), body="본문 한 줄")
    tracker.update(conn, iid, **{"tags": "a,b", "prio": "normal", "owner": "me", **kw})
    return iid


def _projects(conn, n=9):
    now = tracker._now()
    for i in range(1, n + 1):
        conn.execute("INSERT INTO project(key, name, created, updated) VALUES(?,?,?,?)", (f"p{i}", f"일감 {i}", now, now))
    conn.commit()


def _seen(**kw):
    return json.dumps(kw, ensure_ascii=False)


def test_every_value_opens_a_panel_under_it_and_closes(live, w, tmp_path):  # noqa: F811
    _projects(w)
    got = _run(live, "opens", _issue(w, tags="repo:aa"), tmp_path)
    assert got["start"] == [None, False] and got["keys"] == ["state", "size", "prio", "owner", "repo", "proj"]
    assert got["boxes"] == {k: [k, 352, True] for k in got["keys"]}
    assert got["focus"]["prio"] == "보통" and got["focus"]["size"] == "M 하루" and got["focus"]["repo"] == "Alpha"
    assert got["on"] == ["dialog", "우선순위 고르기", True, 1]
    assert got["same"] == [None, False, "false"] and got["outside"] == [None, False] and got["next"] == "size"
    assert got["current"] == [None, "size", 0]                                   # 지금 값을 고르면 닫기만 한다


def test_panel_stays_inside_the_window(live, conn, tmp_path):  # noqa: F811
    _projects(conn, 3)
    got = _run(live, "place", _issue(conn), tmp_path)
    assert got["down"]["in"] and got["down"]["below"]
    assert got["up"]["in"] and got["up"]["above"] and not got["up"]["scrolls"]
    assert got["tight"]["in"] and got["tight"]["scrolls"]


def test_keys_move_without_saving_and_screen_keys_rest_while_open(live, w, tmp_path):  # noqa: F811
    got = _run(live, "keys", _issue(w, tags="repo:aa"), tmp_path)
    assert got["open"] == {k: ["prio", "보통"] for k in ("Enter", "Space", "ArrowDown")} and got["esc"] == [None, "prio"]
    assert got["go"] == ["낮음", "높음", "낮음", "높음", "낮음", "보통"]
    assert got["tab"] == [None, "owner"] and got["back"] == [None, "owner"]
    assert got["repo"][0] == "Alpha" and "꺼진것" not in got["repo"] and "새것" not in got["repo"] and len(set(got["repo"])) == 4
    assert got["quiet"] == [True, False, False, True] and got["r"] is True
    assert got["repeat"] == "prio" and got["posts"] == 0


def test_picking_saves_in_place_and_undo_puts_it_back(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn)
    got = _run(live, "pick", iid, tmp_path)
    assert got["busy"] == ["높음", "true", True, False] and got["shut"] is None      # 저장하는 동안은 안 눌린다
    assert got["toast"] == ["우선순위를 높음으로 바꿨다", True] and got["focus"] == "prio" and got["edit"] == ["치던 제목", "high"]
    assert got["undone"] == [["우선순위를 보통으로 되돌렸다", False], ["치던 제목", "normal"], 1]
    first, undo = got["posts"]
    assert first[0] == "/set" and (first[1]["set"], first[1]["prio"], first[1]["fmt"], first[1]["token"]) == ("prio", "high", "json", "tok")
    assert json.loads(first[1]["seen"]) == {"prio": "normal"} and json.loads(undo[1]["was"]) == {"prio": "high"} and "seen" not in undo[1]
    assert tracker.get(conn, iid)["prio"] == "normal"


def test_first_size_has_no_undo_and_says_so(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn, size="S")
    conn.execute("UPDATE issue SET size='' WHERE id=?", (iid,))
    conn.commit()
    got = _run(live, "size", iid, tmp_path)
    assert got["toast"] == ["크기를 M 하루로 바꿨다. 비울 수는 없으니 틀렸으면 다시 고른다", False]


def test_owner_claude_says_a_session_will_start(live, w, tmp_path):  # noqa: F811
    got = _run(live, "owner", _issue(w, tags="repo:aa"), tmp_path)
    assert got["go"] == 1 and got["toast"] == ["담당을 클로드로 바꿨다. 자리가 나면 세션이 뜬다", True]


def test_changed_elsewhere_is_not_overwritten_until_asked(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn)
    got = _run(live, "stale", iid, tmp_path)
    assert got["msg"] == ["바꾸지 않았다. 그새 다른 곳에서 우선순위가 「높음」으로 바뀌었다", ["그래도 「낮음」으로"]]
    assert got["toast"] is None and got["hold"] is True and got["focus"] == "prio"
    assert got["forced"] == [None, True] and [json.loads(p[1]["seen"]) for p in got["posts"]] == [{"prio": "normal"}, {"prio": "high"}]
    assert tracker.get(conn, iid)["prio"] == "low"


def test_same_value_from_elsewhere_is_only_a_notice(live, conn, tmp_path):  # noqa: F811
    got = _run(live, "same", _issue(conn), tmp_path)
    assert got["toast"] == ["이미 「높음」이다", False] and got["msg"] is None
    assert got["state"] == ["바꾸지 않았다. 그새 다른 곳에서 상태가 「보류」로 바뀌었다", ["그래도 바꾸기"]]
    assert got["closed"] == [None, False, "state"]


def test_unanswered_save_says_unknown_and_shows_the_old_value(live, conn, tmp_path):  # noqa: F811
    """Review Focus 1."""
    iid = _issue(conn)
    got = _run(live, "lost", iid, tmp_path)
    assert got["msg"] == ["저장했는지 모른다. 서버가 답하지 않았다. 지금 보이는 값은 바꾸기 전 것이다", ["다시 저장"]]
    assert got["word"] == "보통" and got["toast"] is None and got["stays"] is False and got["again"] == [None, True]
    assert got["before"] == "높음" and got["known"] == ["이미 「낮음」이다", False] and tracker.get(conn, iid)["prio"] == "low"


def test_closing_with_an_open_register_question_stays_here(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn, state="doing")
    ask = "[결정 필요] [판 밖 등록] 다른 화면도 깨졌다 — 1) 지금 등록 2) 기록만 남긴다 · 기본값(답 없으면): 2"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, ask), ask)
    got = _run(live, "ask", iid, tmp_path)
    text, acts = got["msg"]
    assert text.startswith("닫지 않았다. 판 밖 등록 물음 1건이 답 없이 남았다 「") and "다른 화면도 깨졌다" in text
    assert text.endswith("」. 이대로 닫으면 등록되지 않은 채 묻힌다") and acts == ["답하러 가기", "그래도 닫기"]
    assert got["word"] == "진행" and got["url"].endswith(f"/issues/{iid}") and got["href"] == "#idec"
    assert got["posts"] == [["/state", "done", "완료", "doing", ""], ["/state", "done", "완료", "doing", "1"]]
    assert tracker.get(conn, iid)["state"] == "doing"


def test_write_blocked_by_the_db_tells_why(live, conn, tmp_path):  # noqa: F811
    """Review Focus 4 — 팀을 떠난 콘솔의 팀 이슈."""
    team_fixture.joined(conn)
    team_fixture.team_issue(conn, 150, title="팀 일", size="S", owner="me")
    teamschema.install(conn, team_fixture.RANGES, readonly=True)
    conn.commit()
    got = _run(live, "refused", 150, tmp_path)
    assert teamschema.READONLY_MSG in got["msg"][0] and got["msg"][1] == [] and got["word"] == "보통" and got["toast"] is None
    assert got["rows"] == 1 and got["size"] == "S 반나절"                         # 새로 고르면 앞 까닭은 지운다


def test_open_panel_survives_fresh_changes(live, conn, tmp_path):  # noqa: F811
    """Review Focus 2."""
    got = _run(live, "fresh", _issue(conn), tmp_path)
    assert got["at"] == "낮음" and got["kept"] == ["prio", "낮음", [1, True, True, "true"]] and got["after"] == [False, "prio"]


def test_saves_in_flight_do_not_break_each_other(live, conn, tmp_path):  # noqa: F811
    """Review Focus 5 — 같은 값은 한 번만 가고, 다른 값은 앞 저장이 끝난 뒤 차례로 간다."""
    iid = _issue(conn)
    got = _run(live, "both", iid, tmp_path)
    assert got["same"] is None and got["third"] == "size" and got["sent"] == 1 and got["busy"] == ["state", "prio", "owner"]
    assert got["words"] == ["높음", "클로드", "보류", "size", None]
    assert [p[:2] for p in got["posts"]] == [["/set", "high"], ["/set", "claude"], ["/state", "hold"]]
    assert [json.loads(p[2]) for p in got["posts"][:2]] == [{"prio": "normal"}, {"owner": "me"}] and got["posts"][2][2] == "open"
    row = tracker.get(conn, iid)
    assert (row["prio"], row["owner"], row["state"]) == ("high", "claude", "hold")


def test_later_save_reads_its_guard_after_the_first_redraw(live, conn, tmp_path):  # noqa: F811
    _team_of(conn, "alice", "bob")
    got = _run(live, "chain", 150, tmp_path)
    assert got["msg"] is None and [json.loads(s) for s in got["seen"]] == [{"owner": ""}, {"assignee": "alice"}]
    assert tracker.get(conn, 150)["assignee"] == "bob"


def test_reason_stays_until_the_next_pick(live, conn, tmp_path):  # noqa: F811
    got = _run(live, "keepwhy", _issue(conn), tmp_path)
    assert "우선순위가 「높음」으로" in got["kept"] and got["cleared"] is None


def test_state_closes_and_undo_brings_it_back(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn, state="doing")
    got = _run(live, "state", iid, tmp_path)
    assert got["closed"] == [False, "done"] and got["again"] == "다시 열기" and tracker.get(conn, iid)["state"] == "doing"


def test_closing_takes_the_recheck_line_away(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn)
    tracker.recheck_set(conn, iid, "2099-12-30", tracker.today_str(), "다시 본다")
    assert _run(live, "recheck", iid, tmp_path)["seen"] == [1, 0, 1]


def test_handing_over_opens_the_followup_box(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn)
    got = _run(live, "hand", iid, tmp_path)
    assert got["box"] == [False, True] and got["at"] == ["title", True, True, False] and got["posts"] == 0 and tracker.get(conn, iid)["state"] == "open"


def test_projects_find_one_or_many(live, conn, tmp_path):  # noqa: F811
    _projects(conn)
    iid = _issue(conn)
    got = _run(live, "projs", iid, tmp_path)
    assert got["find"] is True and got["none"] == [[], True] and got["left"] == ["일감 7"] and got["typed"] == "일감 7"
    assert got["many"] == [True, 1, True] and got["open"] == "proj" and got["mark"] == ["check", "check"]
    assert got["two"].endswith("외 1개") and got["first"] is False and got["nochange"] == [None, 2]
    assert {p["name"] for p in tracker.projects_of_issue(conn, iid)} == {"일감 2", "일감 7"}


def test_repo_links_and_fragments_open_the_repo_panel(live, w, tmp_path):  # noqa: F811
    iid = _issue(w, tags="repo:aa")
    got = _run(live, "repo", iid, tmp_path)
    assert got["hash"] == ["repo", True, False] and got["toast"][1] is True and "관제소" in got["toast"][0] and got["focus"] == "repo"
    assert "repo:bb" in got["tags"] and got["row"] == "repo" and got["narrow"] == ["repo", "none"]
    assert got["ival"] == [None, "state"]
    assert got["posts"] == [["/repo", "bb", "aa", ""], ["/repo", "aa", "bb", "1"]]
    assert "repo:aa" in tracker.get(w, iid)["tags"]


def test_change_link_in_the_more_box_opens_the_repo_panel(live, w, tmp_path):  # noqa: F811
    got = _run(live, "change", _issue(w, tags="repo:nt", state="done"), tmp_path)     # 끝난 이슈 — 띄우기 접이가 ⋯ 안이고 거기 「바꾸기」가 선다
    assert got["link"][:3] == ["repo", False, False] and got["link"][3] != "새것" and got["back"] == "repo"


def test_confirming_the_tag_refreshes_the_open_panel(live, w, tmp_path):  # noqa: F811
    iid = _issue(w, title="[Alpha-fork] 제목이 다른 저장소를 부른다", tags="repo:bb")
    got = _run(live, "confirm", iid, tmp_path)
    assert got == {"pop": "repo", "inside": True}


def test_phone_tail_value_opens_a_sheet_and_back_only_closes_it(live, w, tmp_path):  # noqa: F811
    iid = _issue(w, tags="repo:aa")
    got = _run(live, "tailSheet", iid, tmp_path)
    here = f"/issues/{iid}"
    assert got["keys"] == {"state": ["상태", True, False, "열림"], "size": ["크기", True, False, "M 하루"], "prio": ["우선순위", True, False, "보통"],
                           "owner": ["담당", True, False, "직접"], "repo": ["저장소", True, False, "Alpha"]}
    assert got["open"] == [True, "true", None, False, "우선순위 고르기", 1] and got["small"] == [] and got["over"] == [0, True]
    assert got["back"] == [here, False, "prio", "false"] and got["esc"] == [here, False, "prio"] and got["scrim"] == [True, None, False]
    assert got["pick"] == [["우선순위를 높음으로 바꿨다", True], "prio", False, 1] and got["left"] == "/keys"


def test_settings_row_steps_into_the_panel_and_comes_back(live, conn, tmp_path):  # noqa: F811
    _projects(conn)
    iid = _issue(conn)
    got = _run(live, "setSheet", iid, tmp_path)
    here, rows = f"/issues/{iid}", {"title": "설정", "panel": None, "set": True, "back": False}
    assert got["start"] == rows and got["panel"] == [{"title": "프로젝트", "panel": "proj", "set": False, "back": True}, False, False]
    assert got["many"] == [False, True]                                          # 자판은 저절로 안 올라온다
    assert got["back"] == [rows, True, "proj", here] and got["arrow"] == rows and got["esc"] == rows
    assert got["busy"] == ["true", True, True] and got["shut"] is None
    assert got["saved"] == [rows, ["우선순위를 높음으로 바꿨다", True], "prio", "높음", ["치던 제목", "high"]] and got["hit"] == [True, True]
    assert got["undone"] == [rows, "normal"] and got["closed"] == [here, False, "id-set", "id-side"]
    assert got["x"] == [here, False, 1] and got["again"] == rows and got["left"] == "/keys" and got["posts"] == 2


def test_reason_also_stands_on_top_of_the_settings_sheet(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn)
    got = _run(live, "setWhy", iid, tmp_path)
    text = "바꾸지 않았다. 그새 다른 곳에서 우선순위가 「높음」으로 바뀌었다"
    assert got["in"] == [text, True, 1] and got["page"] == got["after"] == [text, ["그래도 「낮음」으로"]] and got["reopen"] == 1
    assert got["forced"] == [True, None, "설정"] and tracker.get(conn, iid)["prio"] == "low"


def test_going_to_answer_clears_the_settings_sheet(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn, state="doing")
    ask = "[결정 필요] [판 밖 등록] 다른 화면도 깨졌다 — 1) 지금 등록 2) 기록만 남긴다 · 기본값(답 없으면): 2"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, ask), ask)
    assert _run(live, "setAsk", iid, tmp_path) == {"at": True, "path": f"/issues/{iid}"}


def test_handing_over_from_a_sheet_lands_on_the_followup_title(live, conn, tmp_path):  # noqa: F811
    got = _run(live, "handSheet", _issue(conn), tmp_path)
    assert got["tail"] == got["set"] == ["title", True, True] and got["posts"] == 0 and got["left"] == "/keys"


def test_rotation_and_width_changes_lose_nothing(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn)
    got = _run(live, "turn", iid, tmp_path)
    assert got["land"] == ["prio", True] and got["wide"] == [False, "false", f"/issues/{iid}"] and got["float"] == "prio" and got["narrow"] is False
    assert got["typed"] == ["tags", "친 글"] and got["home"] == ["id-side", 1, True] and got["held"] is False
    assert got["again"]["title"] == "설정" and got["again"]["panel"] is None and got["left"] == "/keys"


def test_phone_repo_links_open_the_panel_as_a_sheet(live, w, tmp_path):  # noqa: F811
    iid = _issue(w, tags="repo:nt", state="done")
    got = _run(live, "repoSheet", iid, tmp_path)
    here = f"/issues/{iid}"
    assert got["hash"] == ["저장소", True, "none"] and got["back"] == here and got["left"] == "/keys" and got["row"] == "저장소"
    assert got["more"] == {"title": "저장소", "panel": "repo", "set": False, "back": True} and got["moreBack"] == "더 보기"
    assert got["picked"]["title"] == "더 보기" and got["end"] == [here, "imore"] and got["gone"] == "/keys"
    assert "repo:aa" in tracker.get(w, iid)["tags"]


def test_wide_touch_window_keeps_settings_in_the_sheet(live, w, tmp_path):  # noqa: F811
    _projects(w, 2)
    iid = _issue(w, tags="repo:aa")
    got = _run(live, "wideTouch", iid, tmp_path)
    assert got["hash"] == ["저장소", False, True] and got["more"] is False       # 폰은 ⋯ 이 「이 화면」 칸이다
    assert got["page"] == [] and got["rows"] == ["state", "prio", "size", "kind", "owner", "repo", "tags", "proj", "dates"]
    assert got["proj"] is True and got["home"] == "id-side" and got["at"] == f"/issues/{iid}"
    assert tracker.get(w, iid)["kind"] == "urgent"


def test_side_rows_open_the_same_panel_under_the_row(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn)
    got = _run(live, "side", iid, tmp_path)
    assert got["rows"] == ["kind", "tags", "dates"]
    assert {k: v[:6] for k, v in got["box"].items()} == {k: [k, 320, True, True, "true", False] for k in got["rows"]}
    assert [got["box"][k][6] for k in got["rows"]] == ["일반", "tags", "due"]
    assert got["toggle"] is None and got["enter"] == "kind" and got["esc"] == [None, "kind", False] and got["down"] == "kind"
    assert got["busy"] == ["true", True] and got["shut"] is None and got["focus"] == "kind" and got["tags"] == "a,c"
    assert got["narrow"] == ["kind", True]
    row = tracker.get(conn, iid)
    assert (row["kind"], row["tags"], row["due"]) == ("normal", "a,c", "2030-01-02")


def test_typed_text_survives_a_refused_save(live, conn, tmp_path):  # noqa: F811
    got = _run(live, "typed", _issue(conn), tmp_path)
    for k in ("desk", "phone"):
        said, text, note, saved, left, why = got[k]
        assert said == [f"바꾸지 않았다. 그새 다른 곳에서 태그가 「{k}-남」으로 바뀌었다", ["그래도 바꾸기"]]
        assert text == f"mine-{k}" and note == f"저장하지 못한 글이다. 지금 값은 「{k}-남」이다" and saved == f"mine-{k}" and left is False and why is None
    assert got["dates"].startswith("바꾸지 않았다. 그새 다른 곳에서 마감·약속일이") and got["kept"] == "2030-01-02"


def test_queued_save_never_overwrites_a_third_party(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn)
    got = _run(live, "third", iid, tmp_path)
    assert got["msg"] == ["바꾸지 않았다. 그새 다른 곳에서 크기가 「L 이틀+」로 바뀌었다", ["그래도 「S 반나절」로"]]
    assert [json.loads(s) for s in got["seen"]] == [{"prio": "normal"}, {"size": "M"}]
    assert (tracker.get(conn, iid)["prio"], tracker.get(conn, iid)["size"]) == ("high", "L")


def _team_of(conn, *logins):
    team_fixture.joined(conn)
    for login in logins:
        conn.execute("INSERT INTO team_person(login, disabled, updated) VALUES(?, 0, '2026-12-05T10:00:00')", (login,))
    team_fixture.team_issue(conn, 150, title="팀 일", size="S", assignee="")
    conn.commit()


def test_own_save_moves_the_guard_only_by_what_it_caused(live, conn, tmp_path):  # noqa: F811
    """담당을 정하면 빈 팀 담당이 함께 채워진다. 그새 남이 팀 담당을 정했으면 채우지 않으니 가드도 그대로다."""
    _team_of(conn, "alice", "bob", "carol")
    got = _run(live, "thirdChain", 150, tmp_path)
    assert "팀 담당이 「carol」로 바뀌었다" in got["msg"][0] and tracker.get(conn, 150)["assignee"] == "carol"
    assert [json.loads(s) for s in got["seen"]] == [{"owner": ""}, {"assignee": ""}]


def test_old_tag_text_does_not_put_the_repo_back(live, w, tmp_path):  # noqa: F811
    iid = _issue(w, tags="repo:aa")
    got = _run(live, "tagRepo", iid, tmp_path)
    assert got["msg"][0].startswith("바꾸지 않았다.") and "repo:bb" in got["msg"][0]
    assert got["after"] is None and got["was"] == ["aa", "aa"] and tracker.get(w, iid)["tags"] == "x,repo:aa-fork"


def test_undo_pressed_before_the_redraw_is_queued(live, conn, tmp_path):  # noqa: F811
    """알림이 선 뒤 자리를 다시 그리기 전에 누른 되돌리기도 듣는다. 앞 저장의 마무리가 뒤 저장의 표시를 지우지 않는다."""
    iid = _issue(conn)
    got = _run(live, "undoEarly", iid, tmp_path)
    for how in ("drawn", "failed"):
        assert got[how] == [["보통", "true", 1], 1, None, ["보통", "true", 1], 0, 2, None], how
    assert tracker.get(conn, iid)["prio"] == "normal"


def test_forcing_before_the_redraw_is_queued_once(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn)
    got = _run(live, "forceEarly", iid, tmp_path)
    assert got == {"word": "낮음", "posts": 2, "msg": None} and tracker.get(conn, iid)["prio"] == "low"


def test_repo_undo_never_overwrites_a_third_party(live, w, tmp_path):  # noqa: F811
    iid = _issue(w, tags="repo:aa")
    got = _run(live, "repoUndo", iid, tmp_path)
    assert got["msg"] == ["되돌리지 않았다. 그새 다른 곳에서 저장소가 「Alpha-fork」로 바뀌었다", []]
    assert got["other"] in (200, 302) and got["undo"]["was"] == "bb" and tracker.get(w, iid)["tags"] == "repo:aa-fork"


def test_text_left_in_a_closed_sheet_is_kept_and_does_not_stop_refresh(live, conn, tmp_path):  # noqa: F811
    got = _run(live, "leftSheet", _issue(conn), tmp_path)
    kept = ["a,b,쓰다 만", "저장하지 않은 글이다"]
    assert got == {"back": [True, False, False, None, kept, False], "x": [True, False, False, "a,b,쓰다 만", kept, False]}      # 내려가는 동안 글이 보인다


def test_text_left_in_a_closed_panel_is_kept(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn)
    got = _run(live, "leftPop", iid, tmp_path)
    assert got["shut"] == [None, 0] and got["kept"] == ["a,b,c", "저장하지 않은 글이다"]
    assert got["moved"] == ["a,b,c", "저장하지 않은 글이다. 쓰는 사이 값이 「a, b, z」로 바뀌었다"]
    assert got["same"] == ["a,b,z", None] and got["dates"] == ["", "2030-01-02"] and tracker.get(conn, iid)["promised"] is None


def test_draft_goes_away_when_the_value_is_already_that(live, conn, tmp_path):  # noqa: F811
    assert _run(live, "draftSame", _issue(conn), tmp_path) == {"box": ["b", None]}


def test_kind_refusal_reads_like_the_row(live, conn, tmp_path):  # noqa: F811
    got = _run(live, "kindStale", _issue(conn), tmp_path)
    assert got["msg"] == ["바꾸지 않았다. 그새 다른 곳에서 부류가 「긴급」으로 바뀌었다", ["그래도 「기한」으로"]]


def test_touch_document_without_the_shell_sheet_can_still_change_the_project(live, conn, tmp_path):  # noqa: F811
    _team_of(conn, "alice")
    _projects(conn, 2)
    got = _run(live, "noShell", 150, tmp_path)
    rows = ["state", "prio", "size", "kind", "owner", "repo", "tags", "assignee", "proj", "dates"]
    assert got == {q: [False, rows] for q in ("?wdiw=1", "?chrome=0")}
