"""펼침 칸 동작과 30초 갱신 지키기(이슈 #20284 2회차 R1 · R2-11·12·14, 판단 20) — 실제 브라우저에서 web/flow.js 를 서버가 그린 진짜 쪽
(`flow_view.render_page`, 목록 자리만 `render_list`)으로 돌린다.

- 끝남 탭의 행 끝 펼침 칸(`.wf-xp`) 누름은 펼친 자리(`.wf-rel`)를 여닫고, 판도 행 링크도 부르지 않는다. 작업 탭의 칸은 숨어 있어 → 와 손잡이(`_wfRel`)로 편다(이슈 #20762). 「남겨 둔 것 n건」(`.wf-rel-fold`)은 둘째 층.
- 30초 갱신(`refreshList`)이 목록을 갈아 끼워도 펼친 자리와 읽던 자리(첫 보이는 행의 화면 위치)가 남는다. 새 문서는 접혀 있다.
- 자식 행(`kid-<부모>-<번호>`) 한 번 누름의 판은 `data-panel-iid` 의 이슈다. 「봤음」 뒤 꼬리의 「안 본 리포트」 값은 이웃 가운뎃점 하나와 함께 빠진다.
- 화면 거르기가 부모 행을 숨기면 펼친 자리도 숨고, 자식 행은 제 번호로 걸리지 않는다. 폰 칸 위 길게 누름 뒤 click 은 칸을 토글하지 않는다.
Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길)."""
import json
import os
import re
import subprocess

import pytest
from helpers import inline_assets

import flow_view as fv
import sessionlist as sl
from test_decpanel_js import PW, needs_browser
from test_flow_page import NOW, _issue, _rows, _sess
from test_flow_pin import _pinned
from test_flow_rel import _brief, _kid

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
/* st.list — 목록 조각(`/issues/flow`)으로 낼 것(base·shift·other), st.slow — 조각 답을 늦추는 ms */
async function open(o = {}){
  const ctx = await b.newContext(o.phone ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }
                                         : { viewport: { width: 1280, height: 700 } });
  const st = { list: 'base', slow: 0, gets: [], posts: [] };
  await ctx.addInitScript(() => { try { if (localStorage.getItem('wd.sfold') === null) localStorage.setItem('wd.sfold', 'fresh pins'); } catch (e) {} });   /* 접힌 묶음은 펴 둔다 */
  await ctx.route('**/*', async (route) => {
    const q = route.request(), u = new URL(q.url());
    if (u.origin !== ORIGIN) return route.abort();
    const html = (body) => route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body }).catch(() => {});
    if (q.method() === 'POST') {
      if (u.pathname.startsWith('/issues/')) st.posts.push(u.pathname);   /* 웹 푸시 등 셸의 POST 는 세지 않는다 */
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, said: '봤음으로 적었다', prev: '' }) }).catch(() => {});
    }
    st.gets.push(u.pathname + u.search);
    const m = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    if (m) return html(P.panels[m[1]] || `<div class="wf-panel" data-panel="${m[1]}"><p>판 ${m[1]}</p></div>`);
    if (u.pathname === '/issues/flow') { if (st.slow) await wait(st.slow); return html(P.lists[u.searchParams.get('t') === 'done' ? 'done' : st.list]); }
    return u.pathname === '/issues' ? html(u.searchParams.get('t') === 'done' ? P.done : P.page) : route.fulfill({ status: 404, body: '' }).catch(() => {});
  });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(ORIGIN + '/issues' + (o.done ? '?t=done' : ''));
  await page.waitForTimeout(150);
  return { ctx, page, st, errs };
}
const XP = (k) => `[data-pane=list] [data-key="${k}"] .wf-xp`;
/* 작업 탭의 행을 편다 — 칸이 숨어 있어 키가 부르는 손잡이로 */
const flip = (page, k) => page.evaluate((k) => window._wfRel.toggle(document.querySelector(`[data-pane=list] [data-key="${k}"]`)), k);
/* 펼친 자리의 상태 — 칸 aria-expanded, 자리 hidden, 보이나, 둘째 층 */
const rel = (page, iid) => page.evaluate((iid) => {
  const a = document.querySelector(`[data-pane=list] [data-rel-of="${iid}"]`), row = a && a.previousElementSibling,
        c = row && row.querySelector('.wf-xp'), f = a && a.querySelector('.wf-rel-fold'), l = f && f.nextElementSibling;
  return { exp: c ? c.getAttribute('aria-expanded') : null, hidden: a ? a.hidden : null, shown: !!a && a.getClientRects().length > 0,
           fold: f ? f.getAttribute('aria-expanded') : null, left: l ? !l.hidden : null };
}, iid);
const shut = (page) => page.evaluate(() => { const p = document.querySelector('[data-pane=detail]');
  return { open: !p.hidden, panel: p.querySelector('[data-panel]')?.getAttribute('data-panel') ?? null,
           sel: [...document.querySelectorAll('[data-pane=list] .sel')].map((x) => x.getAttribute('data-key')) }; });
const swapped = (page, act) => page.evaluate(async (act) => {
  const old = document.querySelector('[data-pane=list]');
  const done = new Promise((r) => document.addEventListener('wf:swapped', r, { once: true }));
  if (act === 'refresh') window._wfRefresh(); else window.wdFresh.refresh();
  await done;
  return document.querySelector('[data-pane=list]') !== old;
}, act);
/* 꼬리 — 글, 값 열쇠 차례 */
const tail = (page, k) => page.evaluate((k) => { const s = document.querySelector(`[data-pane=list] [data-key="${k}"] .wf-st`);
  return s && { text: s.textContent, keys: [...s.querySelectorAll('.wf-v')].map((v) => v.getAttribute('data-v')),
           m1: [...s.querySelectorAll('.wf-v.m1')].map((v) => v.getAttribute('data-v')) }; }, k);
try {
  /* ── 데스크톱, 끝남 탭: 칸 토글·둘째 층·자식 행 판 ── */
  { const { ctx, page, st, errs } = await open({ done: true });
    out.start = await rel(page, 5);
    await page.click(XP('issue-5'));
    out.opened = { ...(await rel(page, 5)), path: new URL(page.url()).pathname, ...(await shut(page)) };
    await page.waitForTimeout(600);                         /* 두 번 누름 창이 지난 뒤 — 판·들어가기가 서지 않는다 */
    out.openedLater = { path: new URL(page.url()).pathname, ...(await shut(page)), panels: st.gets.filter((g) => g.split('?')[0].endsWith('/panel')).length };
    await page.click(XP('issue-5'));
    out.closed = { ...(await rel(page, 5)), path: new URL(page.url()).pathname, ...(await shut(page)) };
    /* 손잡이 — 값을 돌려준다 */
    out.api = await page.evaluate(() => { const r = document.querySelector('[data-key="issue-5"]'), W = window._wfRel;
      return [W.toggle(r), W.openKeys(), W.toggle(r, true), W.toggle(r, false), W.openKeys(),
              W.toggle(document.querySelector('[data-key="issue-6"]'))]; });
    await page.waitForTimeout(600);
    /* 둘째 층 */
    await page.click(XP('issue-5'));
    await page.click('[data-rel-of="5"] .wf-rel-fold');
    out.fold = await rel(page, 5);
    await page.click('[data-rel-of="5"] .wf-rel-fold');
    out.unfold = await rel(page, 5);
    await page.waitForTimeout(600);
    /* 자식 행 한 번 누름 — 그 이슈의 판 */
    await page.click('[data-key="kid-5-7"] [data-nav-main]');
    await page.mouse.move(5, 5);
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="7"]', { timeout: 5000 });
    out.kid = { ...(await shut(page)), panels: st.gets.filter((g) => g.split('?')[0].endsWith('/panel')) };
    await page.waitForTimeout(600);
    await page.click('[data-key="issue-8"] [data-nav-main]');
    await page.mouse.move(5, 5);
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="8"]', { timeout: 5000 });
    out.row = { ...(await shut(page)), panels: st.gets.filter((g) => g.split('?')[0].endsWith('/panel')) };
    /* 칸에 초점이 있어도 그 행이다 */
    await page.keyboard.press('Escape');
    await page.evaluate(() => window._wfRel.toggle(document.querySelector('[data-key="issue-5"]'), false));
    await page.focus(XP('issue-5')); await page.keyboard.press('ArrowRight'); await page.waitForTimeout(80);
    out.cell = { rel: await rel(page, 5), cell: await page.evaluate(() => !!document.activeElement.matches('[data-rel] > button[aria-controls]')) };
    out.errs1 = errs; await ctx.close(); }

  /* ── 끝난 하위 이슈(이슈 #20564) — 제자리에서 펴지고 접히며, 30초 갱신이 층마다 여닫힘을 지킨다 ── */
  { const { ctx, page, errs } = await open();
    const done = (iid) => page.evaluate((iid) => { const f = document.querySelector(`[data-pane=list] [data-rel-of="${iid}"] [data-fold=done]`), l = f.nextElementSibling;
      return [f.getAttribute('aria-expanded'), [...l.querySelectorAll('.wf-row.kid')].filter((x) => x.getClientRects().length).map((x) => x.dataset.key)]; }, iid);
    await flip(page, 'issue-5');
    out.done = [await done(5)];
    await page.click('[data-rel-of="5"] [data-fold=done]');
    out.done.push(await done(5), new URL(page.url()).pathname, (await rel(page, 5)).fold);
    await flip(page, 'issue-200');
    out.done.push(await done(200));                          /* 끝난 것뿐인 행 — 한 번 누름에 다 보인다 */
    await page.click('[data-rel-of="200"] [data-fold=done]');
    out.done.push(await done(200), await page.evaluate(() => window._wfRel.openKeys()));
    await swapped(page, 'refresh');
    out.done.push(await done(5), await done(200), errs);
    await ctx.close(); }

  /* ── 데스크톱: 30초 갱신이 펼침을 지키고, 새 문서는 접혀 있다 ── */
  { const { ctx, page, errs } = await open();
    await flip(page, 'issue-5'); await page.waitForTimeout(600);
    await flip(page, 'issue-30');
    await page.click('[data-rel-of="5"] .wf-rel-fold');
    out.before = { five: await rel(page, 5), thirty: await rel(page, 30), keys: await page.evaluate(() => window._wfRel.openKeys()) };
    out.swap1 = await swapped(page, 'refresh');
    out.regrown = { five: await rel(page, 5), thirty: await rel(page, 30) };
    out.swap2 = await swapped(page, 'fresh');                /* 셸의 갱신(`wdFresh.refresh`)도 같은 길 */
    out.regrown2 = { five: await rel(page, 5), thirty: await rel(page, 30) };
    await page.reload(); await page.waitForTimeout(150);
    out.reloaded = { five: await rel(page, 5), thirty: await rel(page, 30) };
    out.errs2 = errs; await ctx.close(); }

  /* ── 데스크톱: 읽던 자리 닻(판단 20) ── */
  { const { ctx, page, st, errs } = await open();
    await page.evaluate(() => window.scrollTo(0, 900));
    await page.waitForTimeout(100);
    const anchor = () => page.evaluate(() => {
      const r = [...document.querySelectorAll('[data-pane=list] [data-nav-item][data-key]')]
        .find((x) => x.getClientRects().length && x.getBoundingClientRect().bottom > 0);
      return { key: r.getAttribute('data-key'), top: r.getBoundingClientRect().top, y: window.scrollY };
    });
    const topOf = (k) => page.evaluate((k) => document.querySelector(`[data-pane=list] [data-key="${k}"]`).getBoundingClientRect().top, k);
    out.a0 = await anchor();
    st.list = 'shift';                                      /* 위에 120px 가 더 선다 */
    out.aswap = await swapped(page, 'refresh');
    out.a1 = { top: await topOf(out.a0.key), y: await page.evaluate(() => window.scrollY) };
    st.list = 'other';                                      /* 닻 행이 사라진 목록 — 굴린 자리를 건드리지 않는다 */
    const y1 = await page.evaluate(() => window.scrollY);
    await swapped(page, 'refresh');
    out.a2 = { y0: y1, y: await page.evaluate(() => window.scrollY) };
    out.errs3 = errs; await ctx.close(); }

  /* ── 데스크톱: 「봤음」 뒤 꼬리 값 지우기 ── */
  { const { ctx, page, st, errs } = await open();
    st.slow = 20000;                                        /* 뒤따르는 목록 받기가 표지를 되살리기 전에 잰다 */
    const marks = (page) => page.evaluate(() => ['issue-9', 'pins-9'].map((k) => (document.querySelector(`[data-pane=list] [data-key="${k}"] [data-unseen]`) || {}).textContent ?? null));
    await flip(page, 'issue-5'); await page.waitForTimeout(600);
    out.t7before = { row: await tail(page, 'issue-7'), kid: await tail(page, 'kid-5-7') };
    out.t9before = await marks(page);
    out.t8before = { row: await tail(page, 'issue-8'), kid: await tail(page, 'kid-30-8') };
    /* #7 은 자식 행이 연 판에서, #8 은 목록 행이 연 판에서 — 어느 쪽이든 목록 행과 자식 행 복사본이 함께 맞는다 */
    await page.click('[data-key="kid-5-7"] [data-nav-main]'); await page.mouse.move(5, 5);
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="7"]');
    await page.click('[data-pane=detail] form[data-pl=seen] button');
    await page.waitForFunction(() => /#7/.test((document.querySelector('.nx-toast span') || {}).textContent || ''));
    out.t7 = { row: await tail(page, 'issue-7'), kid: await tail(page, 'kid-5-7') };
    await page.waitForTimeout(600);
    await page.click('[data-key="issue-8"] [data-nav-main]'); await page.mouse.move(5, 5);
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="8"]');
    await page.click('[data-pane=detail] form[data-pl=seen] button');
    await page.waitForFunction(() => /#8/.test([...document.querySelectorAll('.nx-toast span')].map((x) => x.textContent).join(' ')));
    out.t8 = { row: await tail(page, 'issue-8'), kid: await tail(page, 'kid-30-8') };
    /* 두 번 선 끝난 이슈 — 아래 묶음의 줄이 연 판에서 보내도 두 줄의 표지가 함께 빠진다 */
    await page.waitForTimeout(600);
    await page.click('[data-key="pins-9"] [data-nav-main]'); await page.mouse.move(5, 5);
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="9"]');
    out.t9sel = (await shut(page)).sel;
    await page.click('[data-pane=detail] form[data-pl=seen] button');
    await page.waitForFunction(() => /#9/.test([...document.querySelectorAll('.nx-toast span')].map((x) => x.textContent).join(' ')));
    out.t9 = await marks(page);
    out.posts = st.posts; out.errs4 = errs; await ctx.close(); }

  /* ── 데스크톱: 화면 거르기와 펼친 자리, Enter 는 자식 행으로 가지 않는다 ── */
  { const { ctx, page, errs } = await open();
    await flip(page, 'issue-5'); await page.waitForTimeout(600);
    const kidShown = () => page.evaluate(() => [...document.querySelectorAll('[data-pane=list] .wf-row.kid')]
      .filter((x) => x.getClientRects().length).map((x) => x.getAttribute('data-key')));
    await page.fill('[data-wd-filter]', '8');
    await page.waitForTimeout(500);
    out.f8 = { five: await rel(page, 5), thirty: await rel(page, 30), kids: await kidShown() };
    await page.fill('[data-wd-filter]', '7');
    await page.waitForTimeout(500);
    out.f7 = { five: await rel(page, 5), kids: await kidShown(),
               row7: await page.evaluate(() => !document.querySelector('[data-key="issue-7"]').hidden) };
    await page.fill('[data-wd-filter]', '');
    await page.waitForTimeout(500);
    out.f0 = { five: await rel(page, 5), thirty: await rel(page, 30), kids: await kidShown() };
    /* 자식 #11 은 목록 행이 없다 — Enter 가 숨은 자식 행으로 가지 않는다 */
    await page.fill('[data-wd-filter]', '11');
    await page.waitForTimeout(400);
    await page.press('[data-wd-filter]', 'Enter');
    await page.waitForTimeout(1200);
    const u = new URL(page.url()); out.enter11 = u.pathname + u.search;
    out.errs5 = errs; await ctx.close(); }

  /* ── 데스크톱: 펼침 방향키(고친 사실 1) — 칸 있는 행에서 할 일이 있을 때만 가로챈다, j·k 는 보이는 자식 행만 ── */
  { const { ctx, page, errs } = await open();
    const at = () => page.evaluate(() => { const a = document.activeElement, r = a && a.closest && a.closest('[data-nav-item][data-key]');
      return r ? r.getAttribute('data-key') : (a && a.closest && a.closest('[data-pane=detail]') ? 'detail' : null); });
    const focusOn = (k) => page.evaluate((k) => document.querySelector(`[data-pane=list] [data-key="${k}"] [data-nav-main]`).focus(), k);
    const press = async (key) => { await page.keyboard.press(key); await page.waitForTimeout(80); };
    await focusOn('issue-5');
    await press('ArrowRight');
    out.r1 = { rel: await rel(page, 5), at: await at(), ...(await shut(page)) };
    await press('ArrowRight');
    out.r2 = { rel: await rel(page, 5), at: await at(), ...(await shut(page)) };
    await press('ArrowLeft');
    out.l1 = { rel: await rel(page, 5), at: await at(), ...(await shut(page)) };
    await press('ArrowLeft');
    out.l2 = { rel: await rel(page, 5), at: await at(), ...(await shut(page)) };
    await press('ArrowLeft');                               /* 접힌 행의 ← — 할 일이 없다, 지금 동작(목록 ← 는 아무것도) */
    out.l3 = { rel: await rel(page, 5), at: await at(), ...(await shut(page)) };
    await press('ArrowRight');
    /* j·k — 펼친 #5 의 보이는 자식 셋을 지나고 숨은 둘째 층(#20·#21)·접힌 #30 의 자식은 건너뛴다 */
    await focusOn('issue-7');
    out.walkJ = [await at()];
    for (let i = 0; i < 6; i++) { await press('j'); out.walkJ.push(await at()); }   /* 접이 단추는 걸음이 아니다 */
    out.walkK = [];
    for (let i = 0; i < 6; i++) { await press('k'); out.walkK.push(await at()); }
    /* 자식 행에 초점을 둔 채 부모를 접으면 초점이 부모 행으로 온다(숨은 자리에 초점이 남지 않는다) */
    await focusOn('kid-5-7');
    out.foldIn = { ret: await page.evaluate(() => window._wfRel.toggle(document.querySelector('[data-pane=list] [data-key="issue-5"]'), false)),
                 at: await at(), rel: await rel(page, 5) };
    out.errs7 = errs; await ctx.close(); }

  /* ── 데스크톱: 칸 없는 행·자식 행의 → 는 펼침이 가로채지 않고 지금 갈래(across)로 — 판이 닫혀 있으면 그 행 주 링크로 들어가고
     (#20252 판 4), 판이 열려 있으면 판 안으로 ── */
  { const { ctx, page, errs } = await open();
    await page.evaluate(() => document.querySelector('[data-pane=list] [data-key="issue-8"] [data-nav-main]').focus());
    await page.keyboard.press('ArrowRight');
    await page.waitForURL(/\/issues\/8(?:[?#]|$)/, { timeout: 5000 });
    out.plainGo = new URL(page.url()).pathname;
    out.errs8a = errs; await ctx.close(); }
  { const { ctx, page, errs } = await open();
    const at = () => page.evaluate(() => { const a = document.activeElement;
      return a && a.closest && a.closest('[data-pane=detail]') ? 'detail' : (a && a.closest && a.closest('[data-key]') || {}).getAttribute?.('data-key') ?? null; });
    await page.click('[data-key="issue-8"] [data-nav-main]'); await page.mouse.move(5, 5);
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="8"]', { timeout: 5000 });
    await page.evaluate(() => document.querySelector('[data-pane=list] [data-key="issue-8"] [data-nav-main]').focus());
    await page.keyboard.press('ArrowRight'); await page.waitForTimeout(150);
    out.plain = { at: await at(), ...(await shut(page)) };
    await page.evaluate(() => window._wfRel.toggle(document.querySelector('[data-pane=list] [data-key="issue-5"]'), true));
    await page.click('[data-key="kid-5-7"] [data-nav-main]'); await page.mouse.move(5, 5);
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="7"]', { timeout: 5000 });
    await page.evaluate(() => document.querySelector('[data-pane=list] [data-key="kid-5-7"] [data-nav-main]').focus());
    await page.keyboard.press('ArrowRight'); await page.waitForTimeout(150);
    out.kidRight = { at: await at(), rel: await rel(page, 5), ...(await shut(page)) };
    out.errs8 = errs; await ctx.close(); }

  /* ── 데스크톱: 펼친 부모를 끝냄으로 내면 펼친 자리도 함께 숨는다 ── */
  { const { ctx, page, st, errs } = await open();
    st.slow = 20000;                                        /* 뒤따르는 목록 받기 전에 잰다 */
    await page.evaluate(() => window._wfRel.toggle(document.querySelector('[data-pane=list] [data-key="issue-5"]'), true));
    out.leave0 = await rel(page, 5);
    await page.evaluate(() => document.querySelector('[data-pane=list] [data-key="issue-5"] form[data-pl=done]').requestSubmit());
    await page.waitForFunction(() => document.querySelector('[data-pane=list] [data-key="issue-5"]').hidden, null, { timeout: 5000 });
    out.leave = { ...(await rel(page, 5)), posts: st.posts,
                  kids: await page.evaluate(() => [...document.querySelectorAll('[data-pane=list] [data-rel-of="5"] [data-nav-item]')]
                    .filter((x) => x.getClientRects().length).length) };
    out.errs9 = errs; await ctx.close(); }

  /* ── 폰, 끝남 탭: 칸 누름은 펼침, 칸 위 길게 누름은 시트이고 그 뒤 click 은 먹는다, 시트 머리에 꼬리 글이 없다 ── */
  { const { ctx, page, errs } = await open({ phone: true, done: true });
    const fire = (type, k) => page.evaluate(([type, k]) => {
      const c = document.querySelector(`[data-pane=list] [data-key="${k}"] .wf-xp`), r = c.getBoundingClientRect();
      const o = { bubbles: true, cancelable: true, composed: true, pointerId: 7, pointerType: 'touch', isPrimary: true, button: 0,
                  clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 };
      c.dispatchEvent(type === 'click' ? new MouseEvent('click', { ...o, detail: 1 }) : new PointerEvent(type, o));
    }, [type, k]);
    await fire('pointerdown', 'issue-5');
    await page.waitForSelector('.sheet.on', { timeout: 3000 });
    await fire('pointerup', 'issue-5');
    await fire('click', 'issue-5');
    out.lp = { five: await rel(page, 5), sdm: await page.locator('.sheet .sd-m').count(),
               title: await page.evaluate(() => (document.querySelector('.sheet.on .sd-t, .sheet.on h2') || {}).textContent || '') };
    await page.click('.sheet.on .sclose'); await page.waitForTimeout(700);
    await page.tap(XP('issue-5'));
    await page.waitForTimeout(200);
    out.tap = { five: await rel(page, 5), path: new URL(page.url()).pathname };
    out.errs6 = errs; await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _scene():
    """부모 #5(자식 #7 목록 행·#11 목록 밖, 막는 것 #12, 남겨 둔 것 #20·#21)·#30(자식 #31·#8), 안 본 리포트 #7(까닭 · 표지 · 덧말)·#8(끝 값),
    굴릴 거리 행 40개(#200~). 목록 조각 셋 — base(첫 쪽과 같다), shift(위에 120px 덧), other(shift 와 같은 높이, 겹치는 열쇠 없음)."""
    fill = [_issue(200 + i, title=f"굴림 {i}") for i in range(40)]          # 번호가 11 로 시작하지 않는다(Enter 장면)
    rows = _rows([_issue(5), _issue(7, "doing"), _issue(8), _issue(30), _pinned(9, 1, "done", done_at="2026-10-14T13:00:00"), *fill], sess=[_sess(7, "work", "working")],
                 kids={5: [_kid(7, sess_n=1), _kid(11), _kid(13, "done")], 200: [_kid(14, "done")], 30: [_kid(31), _kid(8)]})
    for r in rows:
        if r.get("iid") == 5:
            r["work"] = _brief(5, blocking=(5, 12), left=(20, 21))
        if r.get("iid") == 7:
            r["unseen"], r["note"] = [7], ["덧말 하나"]
        if r.get("iid") in (8, 9):
            r["unseen"] = [r["iid"]]
    base = fv.render_list(rows, token="T", now=NOW, mirror=fv.DoneMirror([r for r in rows if r.get("iid") == 9], 1, 1))
    shut = _rows([_issue(n, "done", done_at=f"2026-10-14T{n:02d}:00:00") for n in (5, 8, 11)], kids={5: [_kid(7, sess_n=1), _kid(11), _kid(13, "done")]})
    next(r for r in shut if r["iid"] == 5)["work"] = _brief(5, blocking=(12,), left=(20, 21))
    done = fv.render_list(shut, token="T", now=NOW, tab="done")
    assert 'data-key="pins-9"' in base and 'class="wf-xp"' in done
    assert base.startswith('<div class="wf-list') and 'data-key="kid-5-7"' in base and 'data-rel-of="30"' in base
    head = base[:base.index(">") + 1]
    shift = head + '<div style="height:120px" data-probe-fill></div>' + base[len(head):]
    other = shift.replace('data-key="', 'data-key="o')              # 같은 높이, 겹치는 열쇠 없음
    # 대기 행은 접이 안(기본 접힘)이라 기기 기억으로 펴 둔다 — 목록 바꿔치기가 첫 그림 스크립트도 지우니 목록 뒤에 다시 싣는다(이슈 #20361 작업 5)
    def whole(lst, **kw):
        return re.sub(r'<div class="wf-list lite".*?(?=<aside class="wf-detail")', lambda _m: lst + fv.FOLD_OPEN_JS,
                      inline_assets(fv.render_page("T", now=NOW, **kw)), count=1, flags=re.S)
    page, dpage = whole(base), whole(done, t="done")
    assert base in page and done in dpage, "목록 자리를 못 찾았다"

    def seen_panel(n):
        return (f'<div class="wf-panel" data-panel="{n}"><div class="wf-pb" data-wf-body><div class="wf-dh">{fv.PANEL_X}</div>'
                f'<form data-pl="seen" action="/issues/{n}/seen" method="post"><input type="hidden" name="token" value="T">'
                f'<button type="submit">봤음</button></form></div><div class="wf-pf" data-wf-foot></div></div>')
    return {"page": page, "done": dpage, "lists": {"base": base, "shift": shift, "other": other, "done": done},
            "panels": {str(n): seen_panel(n) for n in (7, 8, 9)}}


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    if not (os.path.isdir(PW)):
        pytest.skip("Playwright·node 없음")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
        data = _scene()
    tmp = tmp_path_factory.mktemp("rel")
    (tmp / "p.json").write_text(json.dumps(data), encoding="utf-8")
    js = tmp / "s.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_SHUT = {"open": False, "panel": None, "sel": []}


@needs_browser
def test_toggle_expands_and_marks(got):
    assert got["start"] == {"exp": "false", "hidden": True, "shown": False, "fold": "false", "left": False}
    o = got["opened"]
    assert (o["exp"], o["hidden"], o["shown"], o["path"]) == ("true", False, True, "/issues")
    assert {k: o[k] for k in _SHUT} == _SHUT                               # 판(한 번 누름)이 서지 않는다
    assert got["openedLater"] == {"path": "/issues", **_SHUT, "panels": 0}
    c = got["closed"]
    assert (c["exp"], c["hidden"], c["path"]) == ("false", True, "/issues")
    # toggle → 열림 true, openKeys 에 그 행, toggle(r,true) 그대로 true, toggle(r,false) false, 빈 목록, 펼칠 것 없는 행은 false
    assert got["api"] == [True, ["issue-5"], True, False, [], False]
    assert got["errs1"] == []


@needs_browser
def test_fold_second_layer(got):
    assert got["fold"]["exp"] == "true" and got["fold"]["fold"] == "true" and got["fold"]["left"] is True
    assert got["unfold"]["fold"] == "false" and got["unfold"]["left"] is False and got["unfold"]["exp"] == "true"


@needs_browser
def test_done_kids_unfold_in_place(got):
    shut5, open5, path, left, open200, shut200, keys, after5, after200, errs = got["done"]
    assert shut5 == ["false", []] and open5 == ["true", ["kid-5-13"]]
    assert path == "/issues" and left == "false"                    # 다른 화면으로 가지 않고, 옆 층도 안 건드린다
    assert open200 == ["true", ["kid-200-14"]] and shut200 == ["false", []]
    assert sorted(keys) == ["issue-200", "issue-5", "issue-5 done"]
    assert after5 == open5 and after200 == shut200 and errs == []


@needs_browser
def test_regrow_restores_open_rows(got):
    b = got["before"]
    assert b["five"]["exp"] == "true" and b["thirty"]["exp"] == "true" and b["five"]["fold"] == "true"
    assert sorted(b["keys"]) == ["issue-30", "issue-5", "issue-5 left"]
    assert got["swap1"] is True and got["swap2"] is True
    for g in (got["regrown"], got["regrown2"]):
        assert g["five"] == {"exp": "true", "hidden": False, "shown": True, "fold": "true", "left": True}
        assert g["thirty"]["exp"] == "true" and g["thirty"]["shown"] is True
    r = got["reloaded"]
    assert r["five"]["exp"] == "false" and r["five"]["hidden"] is True and r["thirty"]["hidden"] is True
    assert got["errs2"] == []


@needs_browser
def test_regrow_keeps_anchor(got):
    a0, a1 = got["a0"], got["a1"]
    assert got["aswap"] is True and a0["y"] > 0
    assert abs(a1["top"] - a0["top"]) <= 1 and abs(a1["y"] - (a0["y"] + 120)) <= 1      # 위에 선 120px 만큼 굴렸다
    assert got["a2"]["y"] == got["a2"]["y0"]                                              # 닻 행이 없으면 그대로
    assert got["errs3"] == []


@needs_browser
def test_kid_row_panel_id(got):
    k = got["kid"]
    assert k["open"] and k["panel"] == "7" and k["sel"] == ["kid-5-7"] and k["panels"] == ["/issues/7/panel?own=1"]   # 자식 행은 그 이슈 자신의 판(own=1)
    r = got["row"]
    assert r["panel"] == "8" and r["sel"] == ["issue-8"] and r["panels"][-1] == "/issues/8/panel"


@needs_browser
def test_unmark_new_tail(got):
    """「봤음」이 받아지면 그 이슈의 표지가 목록에서 바로 빠진다 — 자식 행의 꼬리 값과, 두 번 선 끝난 이슈의 두 줄(이슈 #20762)."""
    b7, b8 = got["t7before"]["kid"], got["t8before"]["kid"]
    assert b7["keys"] == ["why", "unseen", "note"] and b8["keys"][-1] == "unseen"
    assert got["posts"] == ["/issues/7/seen", "/issues/8/seen", "/issues/9/seen"]
    t = got["t7"]["kid"]
    assert t["keys"] == ["why", "note"]
    assert fv.UNSEEN_WORD not in t["text"] and " · " not in t["text"]                # 가운뎃점은 CSS 라 글에 없다(이슈 #20361 판단 8)
    assert b7["m1"] == ["unseen"] and t["m1"] == ["note"]                           # 까닭(「일하는 중」)은 폰에서 빠지니 안 본 리포트가 첫 값 — 지우면 덧말이 이어받는다
    t8 = got["t8"]["kid"]
    assert t8["keys"] == b8["keys"][:-1] and fv.UNSEEN_WORD not in t8["text"] and " · " not in t8["text"]
    assert b8["m1"] == ["unseen"] and t8["m1"] == []                                # 끝 값이던 첫 보이는 값을 지우면 이어받을 값이 없다(남은 값은 다 xm)
    assert len(got["t9before"]) == 2 and all(fv.UNSEEN_WORD in x for x in got["t9before"])
    assert got["t9sel"] == ["pins-9"] and got["t9"] == [None, None]
    assert got["errs4"] == []


@needs_browser
def test_filter_hides_rel(got):
    f8 = got["f8"]
    assert f8["five"]["exp"] == "true" and f8["five"]["hidden"] is True and f8["kids"] == []
    f7 = got["f7"]
    assert f7["row7"] is True and f7["five"]["hidden"] is True and f7["kids"] == []        # 자식 행은 제 번호로 걸리지 않는다
    f0 = got["f0"]
    assert f0["five"]["shown"] is True and f0["five"]["exp"] == "true" and "kid-5-7" in f0["kids"]
    assert f0["thirty"]["hidden"] is True                                                 # 접힌 자리는 접힌 채
    assert not got["enter11"].startswith("/issues/11"), got["enter11"]
    assert got["errs5"] == []


@needs_browser
def test_longpress_click_eaten_on_cell(got):
    lp = got["lp"]
    assert lp["five"]["exp"] == "false" and lp["five"]["hidden"] is True
    assert lp["sdm"] == 0                                                                 # 복제된 시트에 꼬리 글이 서지 않는다
    assert got["tap"]["five"]["exp"] == "true" and got["tap"]["five"]["shown"] is True and got["tap"]["path"] == "/issues"
    assert got["errs6"] == []


# ── 펼침 방향키(Task 7, 고친 사실 1) — 칸 있는 행에서 펼침 할 일이 있을 때만 가로채고 그 밖은 지금 동작 ──

@needs_browser
def test_right_expands_then_first_kid(got):
    r1 = got["r1"]
    assert (r1["rel"]["exp"], r1["rel"]["shown"], r1["at"]) == ("true", True, "issue-5")   # 펼침 — 초점 그대로
    assert {k: r1[k] for k in _SHUT} == _SHUT                                             # 판으로 들어가지 않는다
    r2 = got["r2"]
    assert r2["at"] == "kid-5-12" and r2["rel"]["exp"] == "true" and {k: r2[k] for k in _SHUT} == _SHUT
    assert got["cell"]["rel"]["exp"] == "true" and got["cell"]["cell"] is True            # 칸에 초점이 있어도 그 행, 초점은 칸에 남는다
    assert got["errs7"] == []


@needs_browser
def test_left_kid_to_parent_then_collapse(got):
    l1 = got["l1"]
    assert l1["at"] == "issue-5" and l1["rel"]["exp"] == "true" and l1["rel"]["shown"] is True
    l2 = got["l2"]
    assert l2["at"] == "issue-5" and l2["rel"]["exp"] == "false" and l2["rel"]["hidden"] is True
    l3 = got["l3"]                                                                        # 접힌 행의 ← 는 지금 갈래 — 아무 일도 없다
    assert l3["at"] == "issue-5" and l3["rel"]["exp"] == "false" and {k: l3[k] for k in _SHUT} == _SHUT


@needs_browser
def test_right_without_cell_unchanged(got):
    assert got["plainGo"] == "/issues/8" and got["errs8a"] == []                          # 판이 닫혀 있으면 그 행 주 링크로(#20252 판 4)
    p = got["plain"]                                                                      # 판이 열려 있으면 판 안으로(across)
    assert p["open"] and p["panel"] == "8" and p["at"] == "detail"
    k = got["kidRight"]                                                                   # 자식 행의 → 도 지금 갈래 — 그 이슈의 판 안으로
    assert k["open"] and k["panel"] == "7" and k["sel"] == ["kid-5-7"] and k["at"] == "detail" and k["rel"]["exp"] == "true"
    assert got["errs8"] == []


@needs_browser
def test_jk_walks_visible_kids(got):
    assert got["walkJ"] == ["issue-7", "issue-5", "kid-5-12", "kid-5-7", "kid-5-11", "issue-8", "issue-30"]
    assert got["walkK"] == ["issue-8", "kid-5-11", "kid-5-7", "kid-5-12", "issue-5", "issue-7"]


@needs_browser
def test_collapse_with_focus_inside_returns_to_parent(got):
    f = got["foldIn"]
    assert f["ret"] is False and f["at"] == "issue-5" and f["rel"]["hidden"] is True


@needs_browser
def test_leave_hides_open_rel(got):
    assert got["leave0"]["shown"] is True
    lv = got["leave"]
    assert lv["posts"] == ["/issues/5/state"]
    assert lv["hidden"] is True and lv["shown"] is False and lv["kids"] == 0              # 자식 행이 다른 부모 밑에 남지 않는다
    assert got["errs9"] == []


_PIN_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const b = await chromium.launch();
try {
  const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
  const posts = []; let ids = '5,30';                                   /* 서버에 저장된 고정 차례 */
  await ctx.route('**/*', async (route) => {
    const q = route.request(), u = new URL(q.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (q.method() === 'POST') { if (u.pathname.startsWith('/issues/')) posts.push(u.pathname);
      if (u.pathname === '/issues/pin-order') ids = new URLSearchParams(q.postData()).get('ids'); return route.fulfill({ status: 200, contentType: 'text/plain', body: 'ok' }); }
    /* 저장 뒤의 받기는 저장된 차례를 준다 — 늘 처음 차례를 주면 부하로 늦은 판에서 끌어 놓은 차례가 되돌아간 채 재진다 */
    if (u.pathname === '/issues/flow') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P.lists[ids] });
    if (u.pathname === '/issues') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P.page });
    return route.fulfill({ status: 404, body: '' });
  });
  await ctx.addInitScript(() => localStorage.setItem('wd.sfold', 'pins'));
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => { errs.push('dialog ' + d.message()); d.dismiss(); });
  await page.goto(ORIGIN + '/issues'); await page.waitForTimeout(150);
  /* 고정 구획 차례 — 행 열쇠와 자리(rel-of) */
  const seq = () => page.evaluate(() => [...document.querySelectorAll('[data-pinsort] > *')]
    .map((x) => x.getAttribute('data-key') || (x.hasAttribute('data-rel-of') ? 'rel-' + x.getAttribute('data-rel-of') : null)).filter(Boolean));
  const state = () => page.evaluate(() => Object.fromEntries([5, 30].map((n) => { const a = document.querySelector(`[data-rel-of="${n}"]`);
    return [n, { shown: !a.hidden, after: a.previousElementSibling.getAttribute('data-key'),
                 exp: document.querySelector(`[data-key="issue-${n}"] .wf-xp`).getAttribute('aria-expanded') }]; })));
  /* 칸 누름 — 이 쪽에는 아이콘 폰트가 안 실려 칸 안 아이콘 이름 글자가 칸을 넓히고, 올린 행의 손잡이(칸 뒤 32px 자리)가 그 위에
     겹친다. 실제 콘솔에서는 칸 32px·손잡이 32~48px 로 안 겹친다(받아들임 측정 「32x48@0」) — 그래서 칸 자체를 누른다 */
  const xp = (n) => page.evaluate((n) => document.querySelector(`[data-pinsort] [data-key="issue-${n}"] .wf-xp`).click(), n);
  /* 접힌 묶음은 첫 그림부터 펴져 있어야 한다 — 닫힌 채면 30초 갱신이 펴 줄 때까지 끌기가 기다린다(이슈 #20829) */
  out.open = await page.evaluate(() => document.querySelector('[data-key="issue-5"]').offsetHeight > 0);
  await xp(5);
  out.before = { seq: await seq(), st: await state() };
  /* 손잡이로 #5 를 #30 아래로 끈다 */
  const drag = async (toKey, below, cancel) => {
    await page.hover('[data-key="issue-5"]');
    const h = await page.locator('[data-key="issue-5"] > .drag-h').boundingBox();
    const t = await page.locator(`[data-key="${toKey}"]`).boundingBox();
    await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2); await page.mouse.down();
    await page.mouse.move(h.x + h.width / 2, below ? t.y + t.height + 40 : t.y + 2, { steps: 8 });
    if (cancel) await page.evaluate(() => document.dispatchEvent(new PointerEvent('pointercancel', { pointerId: 1, isPrimary: true })));
    await page.mouse.up();
    await page.waitForFunction(() => !document.querySelector('[data-pinsort].dnd'));      /* 저장의 답까지 — `dnd` 는 답이 와야 떨어진다 */
  };
  await drag('issue-30', true, false);
  out.down = { seq: await seq(), st: await state(), posts: [...posts] };
  await xp(5);       /* 접고 */
  await xp(5);       /* 다시 편다 — 제 자리가 열려야 한다 */
  out.reopen = await state();
  await drag('issue-30', false, false);                                  /* 맨 앞으로 되돌린다(행 앞에 넣는 갈래) */
  out.up = { seq: await seq(), st: await state() };
  out.errs = errs; await ctx.close();
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_pin_drag_moves_row_with_its_rel(tmp_path):
    """고정 행을 손잡이로 끌면 펼친 자리(`[data-rel-of]`)가 행과 한 덩이로 옮는다 — 행만 옮기면 자리가 이웃 행 뒤에 남아 그 행 칸이
    남의 관련 이슈를 연다(전체 리뷰 Important, 이슈 #20284). 뒤로 끄는 갈래(맨 끝)와 앞으로 끄는 갈래(행 앞) 둘 다."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
        def listed(a, b):                                    # 고정 차례 a·b 는 #5·#30 의 순위
            return fv.render_list(_rows([_pinned(5, a, "done", done_at="2026-10-14T13:00:00"), _pinned(30, b, "done", done_at="2026-10-14T12:00:00"),
                                         *[_issue(200 + i, title=f"굴림 {i}") for i in range(5)]], kids={5: [_kid(7)], 30: [_kid(31)]}), token="T")
        lists = {"5,30": listed(1, 2), "30,5": listed(2, 1)}
        lst = lists["5,30"]
        page = re.sub(r'<div class="wf-list lite".*?(?=<aside class="wf-detail")', lambda _m: lst + fv.FOLD_OPEN_JS,
                      inline_assets(fv.render_page("T", now=NOW)), count=1, flags=re.S)
    assert 'data-pinsort' in lst and 'data-rel-of="5"' in lst and 'data-rel-of="30"' in lst
    (tmp_path / "p.json").write_text(json.dumps({"page": page, "lists": lists}), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_PIN_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["open"] is True, "고정한 묶음이 접힌 채 그려졌다"
    assert got["before"]["seq"] == ["issue-5", "rel-5", "issue-30", "rel-30"], got
    assert lists["30,5"].index('data-key="issue-30"') < lists["30,5"].index('data-key="issue-5"')
    assert got["down"]["seq"] == ["issue-30", "rel-30", "issue-5", "rel-5"], got
    assert got["down"]["posts"] == ["/issues/pin-order"], got
    assert got["down"]["st"][ "5"] == {"shown": True, "after": "issue-5", "exp": "true"}, got
    assert got["down"]["st"]["30"] == {"shown": False, "after": "issue-30", "exp": "false"}, got
    assert got["reopen"]["5"] == {"shown": True, "after": "issue-5", "exp": "true"}, got
    assert got["reopen"]["30"]["shown"] is False and got["reopen"]["30"]["exp"] == "false", got
    assert got["up"]["seq"] == ["issue-5", "rel-5", "issue-30", "rel-30"], got
    assert got["errs"] == [], got
