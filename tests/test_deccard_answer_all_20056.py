"""대화 결정 카드에서 여럿을 다 고른 뒤 한 번에 보내기(이슈 #20056 판단 6~29·34·35) — 진짜 브라우저와 진짜 콘솔 라우트로 잰다.

시험마다 이슈 하나를 심고 장면(`_JS` 의 `S`) 하나를 돈다. 카드 조각과 답 끝점은 시험 콘솔(`LiveConsole`)의 것이라 화면과 서버가 같은 칸을 쓰는지도
함께 잰다 — 나간 답은 트래커에서 읽는다. 시계는 멈춰 두고 손으로 돌린다. 하나짜리 카드의 길은 tests/test_deccard_close_20050.py, 순수 함수와 글은
tests/test_deccard_js.py, 서버가 그리는 처음 꼴은 tests/test_decision_panel.py 가 잰다. 결정 글은 모두 지어냈다."""
import json
import os
import subprocess
import urllib.parse

import pytest

import batch
import decisions
import issues
import tracker
import ui
from test_deccard_2403 import conn, live  # noqa: F401 — fixture
from test_decision_minor_2403p3 import PW, needs_browser

pytestmark = needs_browser

NONE = "기본값(답 없으면): 없음 — 기다린다"
R1 = f"[주간 제언] 알림 간격 — 1) 5분마다 묶는다 — 급하지 않은 소식은 늦어도 5분이다. 문자 발송은 밖이다 (권장, 잇따라 오는 것을 덮는다) 2) 30분마다 묶는다 · {NONE}"
R2 = f"밤 알림 — 1) 아침에 모은다 (권장, 밤에 안 연다) 2) 바로 보낸다 · {NONE}"
R3 = f"묶음 글 — 1) 건수와 급한 것 하나 (권장, 잠금 화면에서 끝난다) 2) 건수만 · {NONE}"
DF = "목록 차례 — 1) 고친 차례 2) 만든 차례 · 기본값(답 없으면): 1"
NO = "사진 이름 — 1) 날짜로 짓는다 2) 사람으로 짓는다"
BU = f"옮길 범위 — 1) 원본 크기: A 그대로 (권장) / B 줄인다 · 2) 휴지통: A 옮긴다 / B 두고 간다 (권장) · {NONE}"
BD = "옮길 때 — 1) 언제: A 밤에 / B 낮에 · 2) 누가: A 세션이 / B 사람이 · 기본값(답 없으면): 1) A 2) B"

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), D = P.ids, A = P.base + `/issues/${P.iid}`;
const b = await chromium.launch(), wait = (ms) => new Promise((r) => setTimeout(r, ms));
const errors = [];
async function open(hash = '#dec') {
  const ctx = await b.newContext({ viewport: { width: 390, height: 724 } });
  const log = { posts: [], bad: null, gets: 0 };
  await ctx.route('**/talk', async (route) => {                          /* 껍데기만 줄인 대화 화면 — 카드 조각은 콘솔이 그린 그대로 */
    const card = await (await fetch(A + '/talk/deccard')).text();
    await route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P.page.replace('__CARD__', () => card) });
  });
  /* bad: {결정: 까닭} — 그 결정만 빼고 진짜 끝점에 보낸 뒤 실패를 끼운다 */
  await ctx.route('**/decisions/answers', async (route) => {
    if (log.cut) return route.abort();
    if (!log.bad) return route.continue();
    const q = new URLSearchParams(route.request().postData()), out = new URLSearchParams();
    for (const [n, v] of q) if (!(n === 'd' && log.bad[v]) && !Object.keys(log.bad).some((d) => n.startsWith(`d${d}_`))) out.append(n, v);
    const r = out.has('d') ? await route.fetch({ postData: out.toString() }) : null, j = r ? await r.json() : { ok: [], fail: [] };
    for (const d of q.getAll('d')) if (log.bad[d]) j.fail.push({ id: +d, why: log.bad[d] });
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(j) });
  });
  const page = await ctx.newPage(); await page.clock.install();
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('request', (r) => { const u = new URL(r.url()); if (/talk\/deccard$/.test(u.pathname)) log.gets++; if (r.method() === 'POST') log.posts.push([u.pathname, /multipart/.test(r.headers()['content-type'] || '') ? 'img' : r.postData() || '']); });
  await page.addInitScript(() => { window.__b = []; window.__n = 0; window.__no = []; const nb = navigator.sendBeacon.bind(navigator);
    navigator.sendBeacon = (u, body) => { if (window.__real) return window.__real.push(nb(u, body)) && window.__real[window.__real.length - 1]; if (window.__no.includes(++window.__n)) return false; window.__b.push([new URL(u, location.href).pathname, String(body)]); return true; };
    window._keyActs = { used() {} };
    /* __pend: 페이지가 건 요청 중 아직 안 끝난 수. 기다림을 벽시계가 아니라 이 수로 판정한다(이슈 #20160). 화면이 그 답을 다 읽고
       뒤 처리(다음 요청 걸기 포함 — 열림 확인 GET 뒤 저장 POST)를 마친 다음 매크로태스크에서 내린다. 가짜 시계가 못 잡는
       MessageChannel 로 미룬다 — 그 사이 새 요청은 이미 수를 올렸다. 화면이 끊으면(signal) 바로 내린다.
       리다이렉트 답을 기다리는 keepalive POST(하나짜리 답 — `redirect: 'follow'` 를 적어 건다)는 route 가 걸린 컨텍스트에서 답이 영영
       안 온다(Playwright, route 없으면 4ms — 실측) — 그것은 __ka 에 주소만 적고 시험 쪽 요청 기록(log.posts)에 닿을 때까지만 기다린다.
       JSON 으로 답하는 keepalive POST(보낼 답·제안 받기)는 끝까지 센다 */
    window.__pend = 0; window.__ka = []; const done = () => { window.__pend--; };
    const later = () => new Promise((ok) => { const ch = new MessageChannel(); ch.port1.onmessage = () => ok(); ch.port2.postMessage(0); });
    window.__f = []; const f = window.fetch; window.fetch = (u, o) => { if (o && o.method === 'POST') window.__f.push([new URL(u, location.href).pathname, !!o.keepalive]);
      if (o && o.method === 'POST' && o.keepalive && o.redirect === 'follow') { window.__ka.push(new URL(u, location.href).pathname); return f(u, o); }
      window.__pend++; let once = false; const end = () => { if (!once) { once = true; done(); } };
      if (o && o.signal) o.signal.addEventListener('abort', end, { once: true });
      const p = f(u, o);
      p.then(async (r) => {                       /* 화면의 then 보다 먼저 선다 — 본문 읽기를 가로채 그 끝을 안다 */
        let used = null;
        for (const m of ['text', 'json', 'arrayBuffer', 'blob']) { const g = r[m].bind(r); r[m] = () => (used = g()); }
        await r.clone().arrayBuffer().catch(() => {}); await later();
        if (used) { await used.catch(() => {}); await later(); }
      }).catch(() => later()).then(end, end);
      return p; };
    const xs = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function (b) { window.__pend++; this.addEventListener('loadend', () => later().then(done), { once: true }); return xs.call(this, b); };
    window.__hide = (on) => { Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => on ? 'hidden' : 'visible' }); document.dispatchEvent(new Event('visibilitychange')); }; });
  const load = async (h) => { await page.goto('about:blank'); await page.goto(A + '/talk' + h); if (h) await page.waitForSelector('#deccard:not([hidden])'); await wait(80); };
  await load(hash);
  await page.clock.pauseAt(new Date(Date.now() + 60000));
  const st = () => page.evaluate(() => {
    const c = document.querySelector('#deccard'), vis = (e) => !!e && !e.closest('[hidden]'), on = vis(c), $ = (s) => on ? [...c.querySelectorAll(s)].filter(vis) : [];
    const txt = (e) => { if (!e) return ''; const k = e.cloneNode(true); k.querySelectorAll('.msr').forEach((x) => x.remove()); return k.textContent.replace(/\s+/g, ' ').trim(); };
    const a = $('article')[0], band = document.querySelector('a.tk-dec');
    return { on, rev: $('[data-dc-rev]').length > 0, did: a ? +a.dataset.did : 0, left: on ? c.getAttribute('aria-label').replace(/\D/g, '') : '',
             word: on && !c.classList.contains('many') && a ? txt(a.querySelector('.dc-w')).split('건 · ')[1] || '' : '', now: txt($('[data-dc-say]')[0]), folds: $('[data-dc-fold]').length,
             pos: txt($('.pos')[0]), bulk: txt($('[data-dc-all]')[0]), sum: txt($('[data-dc-sum]')[0]), send: txt($('[data-dc-sendall]')[0]), what: txt($('[data-dc-what]')[0]),
             step: $('[data-dc-step]').length, go: $('[data-dc-go]').map((x) => x.getAttribute('aria-label') + (x.disabled ? ' (잠김)' : ''))[0] || '', wipe: $('[data-dc-wipe]').length,
             one: !!c && c.classList.contains('many'), label: c ? c.getAttribute('aria-label') : '',
             rows: $('.dc-rv:not(.stay) .dc-rr').map(txt), stay: $('.dc-rv.stay .dc-rr').map(txt), msg: txt($('[data-dc-msg]')[0]), text: on ? c.querySelector('[data-dc-text]').value : '',
             picks: c ? [...c.querySelectorAll('article input:checked')].map((x) => x.name + '=' + x.value) : [],
             outs: [...document.querySelectorAll('.dc-out')].map((x) => txt(x.querySelector('.t'))), btns: [...document.querySelectorAll('.dc-out')].map((x) => [...x.querySelectorAll('button')].map(txt)),
             band: band && !band.hidden ? txt(band) : '', end: txt(document.querySelector('.dc-doneline .t')), beacons: window.__b, focus: document.activeElement.className };
  });
  const hit = (s, n = 0) => page.evaluate(([s, n]) => { const x = [...document.querySelectorAll(s)].filter((e) => !e.closest('[hidden]'))[n]; if (x) x.click(); return !!x; }, [s, n]);
  const opt = (i, f, v) => hit(`input[name="d${D[i]}_${f}"][value="${v}"]`);
  /* 요청이 다 돌아올 때까지(벽시계 15초 상한) 기다린 뒤 화면이 그 답을 그릴 틈 — 부하에서 답이 늦으면 「저장됨」 2초 시한이
     시계를 돌린 뒤에야 걸려 줄이 남았다(이슈 #20160) */
  const busy = async () => { const [n, ka] = await page.evaluate(() => [window.__pend, window.__ka]);
    return n > 0 || ka.some((u) => log.posts.filter((x) => x[0] === u).length < ka.filter((v) => v === u).length); };
  const settle = async () => { for (let i = 0; i < 300 && await busy(); i++) await wait(50); await wait(90); };
  const run = async (ms) => { await page.clock.runFor(ms); await settle(); };
  const pick = async (i, f, v) => { await opt(i, f, v); await run(700); };
  const tap = async (s) => { await hit(s); await run(700); };
  return { ctx, page, log, st, hit, opt, run, pick, tap, load, settle };
}
const ALL = '[data-dc-all]', STEP = '[data-dc-step]', SEND = '[data-dc-sendall]', SUM = '[data-dc-sum]';
const S = {
  async each(r) {                                  /* 하나씩 골라 한 번에 — 저절로 다음, 둘째 누름 막기, 되돌리기, 요청 하나 */
    const t = await open(); r.first = await t.st();
    await t.opt(0, 'opt', 1); await t.run(150); r.dwell = await t.st();
    await t.run(60); r.auto = await t.st();
    await t.opt(1, 'opt', 2); r.fast = await t.st();                       /* 첫 누름 뒤 600ms 안 — 다음 결정에 닿지 않는다 */
    await t.run(500); await t.pick(1, 'opt', 1); await t.opt(2, 'opt', 1); await t.run(250); r.review = await t.st();
    await t.hit(SEND); r.fastSend = (await t.st()).outs.length;
    await t.run(500); await t.hit(SEND); await t.hit(SEND); r.sent = await t.st(); r.before = t.log.posts.length;
    await t.hit('[data-dc-undo]'); r.undo = await t.st(); await t.run(11000); r.undoPosts = t.log.posts.length;
    await t.tap(SEND); await t.run(10000); await t.run(2100); r.end = await t.st(); r.posts = t.log.posts; return t;
  },
  async fill(r) {                                  /* 제안대로 고르기 — 손댄 것은 두고, 채운 것만 비우고, 접고 새로 고쳐도 그대로, 떠나도 안 나간다 */
    const t = await open(); r.first = await t.st();
    await t.pick(0, 'opt', 2); await t.hit(`[data-dc-pg="1"]`); await t.pick(2, 'b0', 1); r.mine = await t.st();
    await t.hit(ALL); await t.hit(ALL); r.filled = await t.st(); await t.run(700);
    await t.load(''); r.folded = await t.st();
    await t.page.evaluate(() => { window.dispatchEvent(new Event('pagehide')); }); await t.run(12000);
    r.left = [t.log.posts.length, (await t.st()).beacons.length];
    await t.page.evaluate(() => document.querySelector('a.tk-dec').click()); await wait(200); r.reopened = await t.st();
    await t.run(700); await t.tap(SUM); r.back = await t.st();
    await t.tap(ALL); r.cleared = await t.st(); await t.tap(ALL); r.again = await t.st();
    await t.hit('[data-dc-fold]'); r.fold2 = await t.st(); await t.run(12000);
    await t.page.evaluate(() => document.querySelector('a.tk-dec').click()); await wait(200); await t.run(700); await t.tap(SUM);
    await t.hit(SEND); r.sent = await t.st(); await t.run(10100); await t.run(2100); r.end = await t.st(); r.posts = t.log.posts; return t;
  },
  async repick(r) {                                /* 채워진 보기를 사람이 다시 누르면 사람이 고른 것 · 보낼 답에서 온 장은 보낼 답으로 · 이 장 비우기 */
    const t = await open(); await t.tap(ALL); r.filled = await t.st();
    await t.hit(`[data-dc-to="${D[1]}"]`); r.page = await t.st(); await t.pick(1, 'opt', 1); r.back = await t.st();
    await t.tap(ALL); r.cleared = await t.st();
    await t.hit(`[data-dc-to="${D[1]}"]`); await t.page.fill('[data-dc-text]', '덧붙일 글'); r.typed = await t.st();
    await t.hit('[data-dc-wipe]'); r.wiped = await t.st(); r.store = await t.page.evaluate((k) => localStorage.getItem(k), 'talk:dc:' + P.iid);
    await t.tap(STEP); r.next = await t.st(); return t;
  },
  async one(r) {                                   /* 하나만 남으면 하나짜리로(기본값 미리 고름), 다시 여럿이 되면 손대지 않은 것은 비운다 */
    const t = await open(); await t.pick(0, 'opt', 2); await t.tap(SUM); r.review = await t.st();
    await t.hit(SEND); r.solo = await t.st(); await t.hit('[data-dc-go]'); r.fast = (await t.st()).outs.length;
    await t.run(700); await t.hit('[data-dc-undo]'); r.many = await t.st();
    await t.run(700); await t.tap(SEND); await t.tap('[data-dc-go]'); r.both = await t.st();
    await t.hit('[data-dc-undo]', 1); r.kept = await t.st(); await t.run(700); await t.hit('[data-dc-undo]'); r.kept2 = await t.st(); return t;
  },
  async fail(r) {                                  /* 일부 실패 — 된 것은 저장됨, 안 된 것만 까닭과 함께 보낼 답에 다시 선다 */
    const t = await open(); await t.tap(ALL); t.log.bad = { [D[1]]: '저장소가 바쁘다', [D[2]]: '저장소가 바쁘다' };
    await t.hit(SEND); await t.run(700); await t.hit('[data-dc-now]'); await t.settle(); r.half = await t.st();
    await t.run(2100); await t.hit('[data-dc-reopen]'); r.reopen = await t.st();
    await t.hit(`[data-dc-to="${D[1]}"]`); r.page = await t.st(); await t.tap(STEP);
    t.log.bad = { [D[2]]: '저장소가 바쁘다' }; await t.hit(SEND); await t.run(10100); await t.run(2100); r.two = await t.st();
    await t.hit('[data-dc-reopen]'); r.last = await t.st(); t.log.bad = null; await t.hit('[data-dc-go]'); await t.run(10100); await t.run(2100); r.end = await t.st(); return t;
  },
  async gone(r) {                                  /* 고르는 사이 다른 곳에서 답했다 — 실패가 아니라 노란 줄, 덮지 않는다 */
    const t = await open(); await t.tap(ALL);
    await fetch(`${P.base}/decisions/${D[1]}/answer`, { method: 'POST', body: new URLSearchParams({ token: 'tok', opt: '2' }), redirect: 'manual' });
    await t.hit(SEND); await t.run(700); await t.hit('[data-dc-now]'); await t.settle(); r.st = await t.st(); await t.run(2100); r.end = await t.st();
    await t.hit('[data-dc-close]'); r.closed = (await t.st()).outs; return t;
  },
  async elsewhere(r) {                             /* 보낼 답을 보는 중 하나만 남는다 — 그 장의 하나짜리로 옮기고, 바뀐 자리의 빠른 누름은 막는다 */
    const t = await open(); await t.pick(0, 'opt', 1); await t.tap(SUM); await t.tap(SEND); await t.pick(1, 'opt', 2); await t.pick(2, 'opt', 2); r.review = await t.st();
    await fetch(`${P.base}/decisions/${D[1]}/answer`, { method: 'POST', body: new URLSearchParams({ token: 'tok', opt: '1' }), redirect: 'manual' });
    await t.run(8000); await t.run(2100); r.st = await t.st(); await t.hit('[data-dc-go]'); r.outs = (await t.st()).outs.length;
    r.posts = t.log.posts.length; await t.run(12000); r.later = t.log.posts.length; return t;
  },
  async parked(r) {                                /* 밀어 둔 결정 — 「다음」·일괄·수에서 빠지고, 화살표로 가서 고르면 같이 나간다 */
    const t = await open(); r.first = await t.st(); await t.pick(0, 'opt', 1); r.skip = await t.st(); await t.pick(2, 'opt', 2); r.review = await t.st();
    await t.hit('[data-dc-pg="-1"]'); await t.hit('[data-dc-pg="-1"]'); r.page = await t.st(); await t.pick(1, 'opt', 2); await t.tap(SUM); r.with = await t.st();
    await t.hit(`[data-dc-to="${D[1]}"]`); await t.hit('[data-dc-wipe]'); await t.tap(STEP); await t.hit(SEND); r.sent = await t.st();
    await t.run(10100); await t.run(2100); r.end = await t.st(); return t;
  },
  async parkedsolo(r) {                            /* 밀어 두지 않은 것이 하나 — 여럿이 아니다. 골라 둔 밀어 둔 결정이 같이 나가지 않는다 */
    const t = await open('#dec-' + D[1]); await t.pick(1, 'opt', 1); r.parked = await t.st(); await t.hit('[data-dc-pg="-1"]'); r.main = await t.st();
    await t.hit('[data-dc-go]'); await t.run(10100); await t.run(2100); r.end = await t.st(); r.posts = t.log.posts; return t;
  },
  async image(r) {                                 /* 그림 답은 저마다 바로, 나머지는 한 줄로 10초 · 일괄은 그림·글을 덮지 않는다 */
    const t = await open(); const pic = { name: 'a.png', mimeType: 'image/png', buffer: Buffer.from(P.png, 'base64') };
    await t.page.setInputFiles('[data-dc-pick]:not([capture])', pic); await t.opt(0, 'opt', 2); await t.run(700); r.stay = await t.st();
    await t.tap(ALL); r.review = await t.st(); await t.hit(SEND); await wait(400); r.sent = await t.st(); r.soon = t.log.posts.map((x) => [x[0], x[1] === 'img']);
    await t.run(10100); await t.run(2100); r.end = await t.st(); r.posts = t.log.posts.map((x) => [x[0], x[1] === 'img' ? 'img' : x[1]]); return t;
  },
  async over(r) {                                  /* 그림 상한을 넘은 결정은 안 보내는 쪽에 까닭과 함께 — 나머지만 나간다 */
    const t = await open(); await t.page.setInputFiles('[data-dc-pick]:not([capture])', [...Array(21)].map((_, i) => ({ name: i + '.png', mimeType: 'image/png', buffer: Buffer.from('x') })));
    await t.tap(ALL); r.review = await t.st(); await t.hit(SEND); await t.run(10100); r.posts = t.log.posts.map((x) => x[1]); return t;
  },
  async keys(r) {                                  /* 숫자·d·Ctrl+Enter·화살표 — 여럿이면 고르고 넘기기까지, 보낼 답에서만 나간다 */
    const t = await open(), k = async (x) => { await t.page.keyboard.press(x); await t.run(700); };
    await k('2'); r.num = await t.st(); await k('d'); r.d = await t.st(); await k('Control+Enter'); r.ctrl = await t.st();
    await t.page.focus(`input[name="d${D[2]}_opt"][value="1"]`); await t.page.keyboard.press('ArrowDown'); await t.run(700); r.arrow = await t.st();
    await k('Control+Enter'); r.review = await t.st(); await k('1'); await k('d'); r.idle = await t.st();
    await k('Control+Enter'); r.sent = await t.st(); r.posts = t.log.posts.length; return t;
  },
  async ask(r) {                                   /* 접은 화면에서 빈 글로 대화 보내기를 눌렀다(이슈 #20825) — 카드를 펴고, 이어진 둘째 누름은 답을 보내지 않는다 */
    const t = await open(), ask = () => t.page.evaluate(() => document.getElementById('sessionchat').dcApi.ask());
    r.openAsk = await ask(); await t.hit('[data-dc-fold]'); r.untouched = await t.st(); r.took0 = await ask(); await t.settle(); await t.run(700);
    await t.pick(0, 'opt', 1); r.picked = await t.st(); await t.hit('[data-dc-fold]'); r.folded = await t.st();
    r.took = await ask(); await t.settle(); await t.hit('[data-dc-go]'); r.fast = await t.st(); await t.run(700);
    await t.hit('[data-dc-go]'); r.sent = await t.st(); r.pend = await ask(); await t.run(10100); await t.run(2100); r.end = await t.st(); r.posts = t.log.posts; return t;
  },
  async bundle(r) {                                /* 하나뿐인 묶음 — 제안으로 채우면 보낼 답을 거치고, 손으로 다 고르면 그 장에서 바로 */
    const t = await open(); r.first = await t.st(); await t.tap(ALL); r.review = await t.st(); await t.tap(ALL); r.cleared = await t.st();
    await t.page.keyboard.press('d'); await t.run(700); r.d = await t.st(); r.none = t.log.posts.length;
    await t.hit(`[data-dc-to="${D[0]}"]`); await t.page.keyboard.press('d'); await t.run(700); r.page = await t.st(); await t.pick(0, 'b0', 1); r.half = await t.st(); await t.pick(0, 'b1', 1); r.hand = await t.st();
    await t.hit('[data-dc-go]'); r.sent = await t.st(); await t.run(10100); r.posts = t.log.posts; return t;
  },
  async bundlesend(r) { const t = await open(); r.first = await t.st(); await t.tap(ALL); await t.hit(SEND); r.sent = await t.st(); await t.run(10100); r.posts = t.log.posts; return t; },
  async leave(r) {                                 /* 보낸 뒤 떠남 — 줄이 쥔 요청을 beacon 으로, 60,000자를 넘으면 결정 단위로 나눈다 */
    const t = await open();
    for (let i = 0; i < 3; i++) { await t.page.fill('[data-dc-text]', String(i).repeat(25000)); await t.tap(STEP); }
    r.review = (await t.st()).send; await t.hit(SEND); await t.page.evaluate(() => { for (let i = 0; i < 2; i++) window.dispatchEvent(new Event('pagehide')); });
    await t.run(12000); r.st = await t.st(); r.posts = t.log.posts.length; return t;
  },
  async syncrev(r) {                               /* 보낼 답을 보는 중 앞 답이 저장돼 뒤에서 조각을 다시 받는다 — 장이 함께 서지 않는다 */
    const t = await open(); await t.pick(0, 'opt', 1); await t.tap(SUM); await t.tap(SEND); await t.pick(1, 'opt', 2); await t.tap(SUM); r.before = await t.st();
    await t.page.focus(`[data-dc-to="${D[1]}"]`); await t.run(8000); await t.run(2100); await t.run(500); r.after = await t.st(); r.state = await t.page.getAttribute(`article[data-did="${D[0]}"]`, 'data-state');
    r.kept = await t.page.evaluate(() => document.activeElement.getAttribute('data-dc-to')); return t;
  },
  async syncpage(r) {                              /* 장을 보는 중 뒤에서 조각을 다시 받는다 — 굴린 자리와 초점이 그대로 */
    const t = await open(); await t.pick(0, 'opt', 1); await t.tap(SUM); await t.tap(SEND);
    const look = () => t.page.evaluate(() => [document.querySelector('.dc-cards').scrollTop, document.activeElement.getAttribute('data-dc-pg') || document.activeElement.name || '']);
    const roll = () => t.page.evaluate(() => { const c = document.querySelector('.dc-cards'); c.style.flex = 'none'; c.style.height = '90px'; c.scrollTop = 70; });
    await roll(); await t.page.focus('[data-dc-pg="1"]'); r.before = await look(); const g0 = t.log.gets; await t.run(9500); await t.run(2100); await t.run(100); r.synced = t.log.gets - g0; r.after = await look(); r.st = await t.st();
    await t.page.focus(`input[name="d${D[1]}_opt"]`); return t;
  },
  async flip(r) {                                  /* 뒤에서 하나만 남으면 「다음」이 그 자리에서 보내기가 된다 — 이미 내려오던 누름이 아무도 안 고른 기본값을 보내지 않는다 */
    const t = await open(); await t.pick(0, 'opt', 1); await t.tap(SUM); await t.tap(SEND); r.many = await t.st();
    await fetch(`${P.base}/decisions/${D[2]}/answer`, { method: 'POST', body: new URLSearchParams({ token: 'tok', opt: '2' }), redirect: 'manual' });
    await t.run(9500); await t.run(2100); r.solo = await t.st(); await t.hit('[data-dc-go]'); r.fast = (await t.st()).outs.length;
    await t.run(700); await t.hit('[data-dc-go]'); r.slow = (await t.st()).outs; return t;
  },
  async refused(r) {                               /* beacon 은 나가는 중인 것을 모두 더해 64KB 다 — 안 받은 몫은 문서가 살아 있을 때 보통 요청으로 */
    const t = await open(); for (let i = 0; i < 3; i++) { await t.page.fill('[data-dc-text]', String(i).repeat(25000)); await t.tap(STEP); }
    await t.hit(SEND); await t.page.evaluate(() => { window.__no = [2]; window.__hide(true); }); await wait(250); r.st = await t.st();
    r.f = await t.page.evaluate(() => window.__f); r.posts = t.log.posts.map((x) => [x[0], new URLSearchParams(x[1]).getAll('d')]); return t;
  },
  async real(r) {                                  /* 흉내 없이 — 진짜 브라우저가 둘째 beacon 을 안 받고, 셋 다 서버에 닿는다 */
    const t = await open(); for (let i = 0; i < 3; i++) { await t.page.fill('[data-dc-text]', String(i).repeat(25000)); await t.tap(STEP); }
    await t.hit(SEND); await t.page.evaluate(() => { window.__real = []; window.__hide(true); }); await wait(600); r.took = await t.page.evaluate(() => window.__real); return t;
  },
  async refusedcut(r) {                            /* 그 요청마저 끊기면 그 답은 안 나간 것 — 고른 것과 글이 남아 돌아와 다시 보낸다. 떠나는 중(pagehide)이면 보통 요청을 걸지 않는다 */
    for (const how of ['hide', 'pagehide']) {
      const t = await open(); for (let i = 0; i < 3; i++) { await t.page.fill('[data-dc-text]', how + String(i).repeat(25000)); await t.tap(STEP); }
      t.log.cut = true; await t.hit(SEND); await t.page.evaluate((h) => { window.__no = [2]; if (h === 'hide') window.__hide(true); else window.dispatchEvent(new Event('pagehide')); }, how); await wait(250);
      const x = r[how] = { st: await t.st(), posts: t.log.posts.length }; x.store = await t.page.evaluate((k) => Object.keys(JSON.parse(localStorage.getItem(k) || '{}')), 'talk:dc:' + P.iid);
      t.log.cut = false; await t.run(700); await t.hit('[data-dc-reopen]'); x.again = await t.st();
      if (how === 'pagehide') { await t.hit(x.again.rev ? SEND : '[data-dc-go]'); await t.run(10100); await wait(200); x.sent = t.log.posts.map((p) => p[0]); return t; }
      await t.ctx.close();
    }
  },
  async refusedone(r) {                            /* 하나짜리의 글 답도 떠날 때는 열린 결정에만 답하는 길로 — 늦게 닿아도 남의 답을 덮지 않는다 */
    const t = await open(); await t.page.fill('[data-dc-text]', '내 글'); await t.hit('[data-dc-go]');
    await fetch(`${P.base}/decisions/${D[0]}/answer`, { method: 'POST', body: new URLSearchParams({ token: 'tok', opt: '2' }), redirect: 'manual' });
    await t.page.evaluate(() => { window.__no = [1]; window.__hide(true); }); await wait(250); r.st = await t.st(); r.posts = t.log.posts.map((x) => x[0]); return t;
  },
  async leaveone(r) { const t = await open(); await t.page.fill('[data-dc-text]', '내 글'); await t.hit('[data-dc-go]'); await t.page.evaluate(() => window.__hide(true)); r.st = await t.st(); return t; },
  async drift(r) {                                 /* 다른 곳에서 답함(이슈 #20252) — 흐름 조각의 `data-decs` 가 바뀌면 접힌 띠·펴진 카드가 맞춘다 · 답한 장에서도 접는다 */
    const t = await open('');
    const frag = (ids) => t.page.evaluate((ids) => { const root = document.getElementById('sessionchat'); let f = root.querySelector('.sc-frag');
      if (!f) { f = document.createElement('div'); f.className = 'sc-frag'; root.appendChild(f); }
      f.setAttribute('data-decs', ids.join(',')); root.dispatchEvent(new CustomEvent('tk:frag')); }, ids);
    const ans = (i) => fetch(`${P.base}/decisions/${D[i]}/answer`, { method: 'POST', body: new URLSearchParams({ token: 'tok', opt: '1' }), redirect: 'manual' });
    const cur = () => t.page.evaluate(() => { const a = [...document.querySelectorAll('#deccard article.dc-d')].find((x) => !x.hidden); return a ? [+a.dataset.did, a.getAttribute('data-state')] : null; });
    await frag(D); await wait(300); r.start = await t.st(); r.gets0 = t.log.gets;
    await ans(0); await frag([D[1], D[2]]); await wait(500); r.folded = await t.st(); r.gets1 = t.log.gets;
    await t.page.evaluate(() => document.querySelector('a.tk-dec').click()); await wait(400); await t.run(700); r.open = await t.st();
    r.cur0 = await cur();
    await ans(1); await frag([D[2]]); await wait(500); r.cur = await cur(); r.after = await t.st();
    await t.run(700);                              /* 하나만 남아 「다음」이 보내기로 바뀌면 둘째 누름 막기(600ms)가 선다 — 그 뒤에 누른다 */
    r.hit = await t.hit('[data-dc-fold]'); await wait(200); r.closed = await t.st(); return t;
  },
  async misc(r) {                                  /* 글 긁기는 고른 것이 아니다 · 알림 단추로 온 보기는 고른 채 머문다 · 질문 카드가 와도 고른 답이 있으면 카드를 둔다 */
    const t = await open(); const box = await t.page.locator(`.dc-opt:has(input[name="d${D[0]}_opt"][value="1"]) b`).boundingBox();
    await t.page.mouse.move(box.x + 4, box.y + 6); await t.page.mouse.down(); await t.page.mouse.move(box.x + 60, box.y + 6); await t.page.mouse.up(); await t.run(700); r.drag = await t.st();
    await t.load(`#dec-${D[1]}-o2`); await t.run(700); r.hash = await t.st();
    await t.page.evaluate(() => { document.querySelector('.sc-midslot').innerHTML = '<div class="cq"></div>'; }); await wait(60); r.cq = await t.st();
    r.note = await t.page.locator('[data-dc-qnote]:visible').count(); await t.tap(SUM); r.note2 = await t.page.locator('[data-dc-qnote]:visible').count(); return t;
  },
};
const r = {};
try { const t = await S[process.argv[3]](r); await t.ctx.close(); } finally { await b.close(); }
console.log(JSON.stringify(Object.assign(r, { errors })));
"""
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


class _Seed:
    def __init__(self, conn, live, tmp_path, told):  # noqa: F811
        self.conn, self.live, self.tmp, self.told = conn, live, tmp_path, told

    def run(self, scene, texts, parked=(), wait=False):
        c = self.conn
        self.iid = iid = tracker.create(c, "여럿을 묻는 이슈", size="S")
        self.ids = []
        for t in texts:
            text = f"{tracker.DECISION_PREFIX} {t}"
            self.ids.append(issues.decision_from_log(c, iid, tracker.add_log(c, iid, text), text))
        for i in parked:
            tracker.defer_decision(c, self.ids[i], True)
        if wait:
            tracker.add_issue_tag(c, iid, tracker.WAIT_DECISION_TAG)
        c.commit()
        band = ('<a class="tk-dec" href="#dec" data-dec=""><span class="tk-decn">남은 결정<span class="tk-decd"></span></span></a>')
        page = (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>{ui.CSS}{ui.TALK_CSS}</style>'
                f'<div id="sessionchat" class="sc talk" data-iid="{iid}">{band}<div class="sc-dockwrap"><div class="sc-midslot"></div>'
                f'<div class="sc-decslot">__CARD__</div></div></div><script>{ui.DECSEND_JS}</script><script>{ui.DECCARD_JS}</script>')
        (self.tmp / "p.json").write_text(json.dumps({"iid": iid, "ids": self.ids, "base": self.live.base, "page": page, "png": PNG}), encoding="utf-8")
        js = self.tmp / "t.mjs"
        js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
        p = subprocess.run(["node", str(js), str(self.tmp / "p.json"), scene], capture_output=True, text=True, timeout=180)
        assert p.returncode == 0, p.stderr
        r = json.loads(p.stdout.strip().splitlines()[-1])
        assert r.pop("errors") == []
        return r

    def got(self):
        """[(상태, 고른 번호 또는 답 글)…] — 결정 차례."""
        rows = [tracker.get_decision(self.conn, d) for d in self.ids]
        return [None if x["state"] == "open" else x["answer_opt"] or x["answer"] for x in rows]

    def answers(self):
        return f"/issues/{self.iid}/decisions/answers"


@pytest.fixture
def seed(conn, live, tmp_path, monkeypatch):  # noqa: F811
    told = []
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: told.append((a, k)) or ("", ""))
    return _Seed(conn, live, tmp_path, told)


def _q(body):
    return urllib.parse.parse_qs(body)


def test_pick_each_then_send_once(seed):
    """판단 6·9·18·20·23·24·26·28 — 세 번 고르면 보낼 답, 한 번 누르면 요청 하나. 보내기 전에는 아무것도 나가지 않는다."""
    r = seed.run("each", [R1, R2, DF], wait=True)
    a, b, c = seed.ids
    f = r["first"]
    assert f["picks"] == [] and f["did"] == a and f["step"] == 1 and f["go"] == "" and f["one"] and f["word"] == ""
    assert (f["bulk"], f["sum"], f["label"]) == ("제안대로 3건 고르기", "3건 중 0건 골랐다보낼 답 보기", "결정 카드 — 남은 3건")
    # 고른 줄을 0.2초 보이고 다음 장으로. 그 자리의 둘째 누름은 다음 결정에 닿지 않는다
    assert r["dwell"]["did"] == a and r["dwell"]["picks"] == [f"d{a}_opt=1"]
    assert r["auto"]["did"] == b and r["auto"]["focus"] == "dc-d" and r["fast"]["did"] == b and r["fast"]["picks"] == [f"d{a}_opt=1"]
    v = r["review"]
    assert v["rev"] and v["pos"] == "보낼 답" and v["send"] == "답 3건 보내기" and v["stay"] == [] and v["bulk"] == "" and v["step"] == 0 and v["go"] == ""
    # 물음(갈래 머리말만 뗀다)·답·결과 전문
    assert v["rows"][0] == f"{seed.iid}.1 알림 간격제안5분마다 묶는다급하지 않은 소식은 늦어도 5분이다. 문자 발송은 밖이다"
    assert v["what"] == "다 답하면 세션이 이어 뜬다. 10초 안에 되돌릴 수 있다"
    assert r["fastSend"] == 0 and r["before"] == 0
    s = r["sent"]
    assert not s["on"] and s["outs"] == ["제안대로 3건 답함 10초 뒤 보냄"] and s["btns"] == [["되돌리기", "지금 보내기"]]
    assert r["undo"]["rev"] and r["undo"]["rows"] == v["rows"] and r["undo"]["outs"] == [] and r["undoPosts"] == 0
    ((path, body),) = r["posts"]
    assert path == seed.answers() and _q(body)["d"] == [str(a), str(b), str(c)]
    assert seed.got() == [1, 1, 1] and len(seed.told) == 1
    assert r["end"]["end"] == "결정 3건 답함 — 새 세션이 이어 뜬다" and r["end"]["beacons"] == []


def test_fill_keeps_touched_answers_and_survives_fold_and_reload(seed):
    """판단 13~17 — 일괄은 빈 물음만 채우고 안 나간다. 비우기는 채운 것만. 접거나 새로 고치거나 떠나도 고른 것은 남고 나간 것은 0이다."""
    r = seed.run("fill", [R1, NO, BU, DF])
    a, n, b, d = seed.ids
    assert r["first"]["bulk"] == "제안대로 3건 고르기" and r["mine"]["bulk"] == "제안대로 2건 고르기"
    assert r["mine"]["did"] == b                                                  # 물음이 여럿인 결정은 골라도 머문다
    f, want = r["filled"], [f"d{a}_opt=2", f"d{b}_b0=1", f"d{b}_b1=1", f"d{d}_opt=1"]
    assert f["rev"] and f["picks"] == want and f["bulk"] == "채운 2건 비우기" and f["send"] == "고른 3건만 보내기"      # 빠른 두 번 누름이 비우지 않는다
    i = seed.iid
    assert f["rows"] == [f"{i}.1 알림 간격직접30분마다 묶는다", f"{i}.3 옮길 범위직접1) 원본 크기: 줄인다제안2) 휴지통: 두고 간다", f"{i}.4 목록 차례제안고친 차례"]
    assert f["stay"] == [f"{i}.2 사진 이름아직 안 골랐다 — 세션 제안이 없다"]
    # 새로 고친 뒤 — 접힌 띠가 말하고, 떠나도 나가지 않고, 다시 펴면 안 고른 첫 결정이다
    assert not r["folded"]["on"] and r["folded"]["picks"] == want and r["folded"]["band"] == "남은 결정 4건 · 고른 3건은 아직 안 보냈다"
    assert r["left"] == [0, 0]
    assert r["reopened"]["did"] == n and r["reopened"]["sum"].startswith("4건 중 3건 골랐다")
    assert r["back"]["bulk"] == "채운 2건 비우기" and r["cleared"]["picks"] == [f"d{a}_opt=2", f"d{b}_b0=1"]
    assert r["cleared"]["bulk"] == "제안대로 2건 고르기" and r["again"]["picks"] == want
    assert r["fold2"]["band"].endswith("고른 3건은 아직 안 보냈다")
    # 일부만 보내면 남은 하나의 장으로 — 하나짜리 꼴
    s = r["sent"]
    assert s["outs"] == ["고른 3건 답함 10초 뒤 보냄"] and s["did"] == n and not s["one"] and s["step"] == 0 and s["left"] == "1"
    ((path, _body),) = r["posts"]
    assert path == seed.answers() and seed.got() == [2, None, "1) 원본 크기: B 줄인다 · 2) 휴지통: B 두고 간다", 1] and len(seed.told) == 1


def test_repicked_answer_is_the_persons_and_review_rows_return_to_review(seed):
    """판단 10·12·17 — 채워진 보기를 그대로 다시 눌러도 사람이 고른 것이다. 행을 눌러 간 장은 고르거나 「다음」이면 보낼 답으로 돌아온다."""
    r = seed.run("repick", [R1, R2, R3])
    a, b, c = seed.ids
    assert r["filled"]["bulk"] == "채운 3건 비우기" and r["page"]["did"] == b
    assert r["back"]["rev"] and r["back"]["bulk"] == "채운 2건 비우기"
    assert r["cleared"]["picks"] == [f"d{b}_opt=1"] and r["cleared"]["send"] == "고른 1건만 보내기"
    assert r["typed"]["wipe"] == 1 and r["typed"]["did"] == b
    assert (r["wiped"]["did"], r["wiped"]["picks"], r["wiped"]["text"], r["wiped"]["wipe"]) == (b, [], "", 0) and r["store"] is None
    assert r["next"]["rev"] and r["next"]["send"] == "보낼 답이 없다" and len(r["next"]["stay"]) == 3


def test_one_left_becomes_the_single_form_and_untouched_default_is_cleared_again(seed):
    """판단 7·8, 문항 4 — 하나 남으면 기본값을 미리 고른 하나짜리, 되돌려 다시 여럿이면 손대지 않은 것은 비운다. 보낸 뒤의 것은 남긴다."""
    r = seed.run("one", [R1, DF], wait=True)
    a, d = seed.ids
    assert r["review"]["stay"] == [f"{seed.iid}.2 목록 차례아직 안 골랐다"] and r["review"]["what"].startswith("나머지 1건까지 답해야 세션이 이어 뜬다")
    s = r["solo"]
    assert (s["did"], s["go"], s["step"], s["one"], s["word"]) == (d, "제안대로 답하기", 0, False, "답하면 세션이 이어 뜬다")
    assert f"d{d}_opt=1" in s["picks"] and s["bulk"] == "" and r["fast"] == 1
    assert r["many"]["rev"] and r["many"]["picks"] == [f"d{a}_opt=2"] and r["many"]["send"] == "고른 1건만 보내기"
    assert r["both"]["outs"] == [f"결정 {seed.iid}.1 고른 대로 답함 9초 뒤 보냄", f"결정 {seed.iid}.2 제안대로 답함 10초 뒤 보냄"]
    assert (r["kept"]["did"], r["kept"]["rev"]) == (d, False)                      # 그 장에서 보낸 것은 그 장으로
    assert r["kept2"]["rev"] and r["kept2"]["picks"] == [f"d{a}_opt=2", f"d{d}_opt=1"]
    assert seed.got() == [None, None]


def test_empty_chat_send_opens_the_folded_card(seed):
    """이슈 #20825 — 세션이 끝난 이슈의 결정 하나: 보내기 곁이 새 세션이 뜬다고 말하고, 접으면 띠가 안 보냈다고 말한다. 접은 화면에서 빈 글로
    대화 보내기를 누르면 카드가 펴지고, 그 누름은 답을 보내지 않는다."""
    r = seed.run("ask", [R1], wait=True)
    assert r["openAsk"] is False and r["took0"] is True and r["took"] is True and r["pend"] is False
    assert "아직 안 보냄" not in r["untouched"]["band"] and r["folded"]["band"].endswith("남은 결정 1건 · 아직 안 보냄")
    assert r["picked"]["now"].startswith("보낼 답") and r["picked"]["now"].endswith("세션이 끝났어도 보내면 새 세션이 이어 뜬다")
    assert r["fast"]["on"] and r["fast"]["outs"] == [] and r["fast"]["go"] == "제안대로 답하기"
    assert not r["sent"]["on"] and r["sent"]["outs"] == [f"결정 {seed.iid}.1 제안대로 답함 10초 뒤 보냄"]
    assert len(r["posts"]) == 1 and seed.got() == [1] and r["end"]["end"] == "결정 1건 답함 — 새 세션이 이어 뜬다"


def test_partial_failure_leaves_only_the_failed_with_its_reason(seed):
    """판단 27 — 된 것은 저장됨, 같은 까닭은 한 줄. 둘이 남으면 보낼 답의 그 행에, 하나가 남으면 그 장에 까닭과 다시 보내기."""
    r = seed.run("fail", [R1, R2, R3])
    a, b, c = seed.ids
    i = seed.iid
    h = r["half"]["outs"]
    assert h[0].startswith("제안대로 1건 저장됨") and h[1:] == [f"결정 {i}.2 · {i}.3 못 보냈다 — 저장소가 바쁘다"]
    v = r["reopen"]
    assert v["rev"] and v["outs"] == [] and [x.endswith("못 보냈다 — 저장소가 바쁘다") for x in v["rows"]] == [True, True] and v["send"] == "답 2건 보내기"
    assert (r["page"]["did"], r["page"]["step"], r["page"]["go"]) == (b, 1, "") and "저장소가 바쁘다" in r["page"]["msg"] and "답함" in r["page"]["sum"]
    assert r["two"]["outs"] == [f"결정 {i}.3 「묶음 글」 못 보냈다 — 저장소가 바쁘다"]
    z = r["last"]
    assert (z["did"], z["go"], z["step"]) == (c, "다시 보내기 — 제안대로 답하기", 0) and "저장소가 바쁘다" in z["msg"] and z["picks"] == [f"d{c}_opt=1"]
    assert seed.got() == [1, 1, 1] and r["end"]["outs"] == []


def test_answered_elsewhere_is_a_yellow_line_and_is_not_overwritten(seed):
    r = seed.run("gone", [R1, R2, R3])
    i = seed.iid
    assert f"결정 {i}.2 「밤 알림」 다른 곳에서 이미 답했다 — 보내지 않았다" in r["st"]["outs"] and not any("못 보냈다" in x for x in r["st"]["outs"])
    assert len(r["end"]["outs"]) == 1 and r["closed"] == [] and seed.got() == [1, 2, 1]


def test_answered_elsewhere_updates_the_folded_strip_and_the_open_card(seed):
    """이슈 #20252 — 다른 기기에서 답하면 흐름 조각의 열린 결정 id(`data-decs`)가 바뀌고, 카드가 그것과 어긋나면 다시 받아 맞춘다. 같으면
    받지 않는다. 접힌 띠는 남은 수로, 펴진 카드의 보던 장은 답한 장으로 바뀐다. 답한 장에는 답 줄이 없지만 접기 줄은 남아 접을 수 있다(이슈 #20562)."""
    r = seed.run("drift", [R1, R2, R3])
    a, b, _c = seed.ids
    assert "남은 결정 3건" in r["start"]["band"] and not r["start"]["on"]
    assert r["gets1"] == r["gets0"] + 1                                  # 어긋날 때만 다시 받는다
    assert not r["folded"]["on"] and "남은 결정 2건 · 3건 중 1건 답함" in r["folded"]["band"]
    assert r["open"]["on"] and r["open"]["folds"] == 1 and r["cur0"] == [b, "open"]
    assert r["cur"] == [b, "answered"] and "남은 결정 1건" in r["after"]["band"]
    assert (r["after"]["now"], r["after"]["folds"], r["after"]["go"]) == ("답한 결정이다", 1, "") and r["hit"] and not r["closed"]["on"]
    assert seed.got()[:2] == [1, 1]


def test_review_turns_into_the_single_page_when_only_one_remains(seed):
    """문항 14 — 보낼 답을 보는 중 다른 곳에서 답해져 하나만 남으면 그 장의 하나짜리로 옮긴다. 고른 답은 그대로이고 저절로 나가지 않는다."""
    r = seed.run("elsewhere", [R1, R2, R3])
    c = seed.ids[2]
    assert r["review"]["rev"] and r["review"]["send"] == "답 2건 보내기"
    assert (r["st"]["did"], r["st"]["rev"], r["st"]["go"], r["st"]["step"]) == (c, False, "고른 대로 답하기", 0) and f"d{c}_opt=2" in r["st"]["picks"]
    assert r["outs"] == 0 and r["later"] == r["posts"] == 1 and seed.got() == [1, 1, None]


def test_parked_decisions_stay_out_unless_picked(seed):
    """판단 10·11·20·21 — 「다음」과 일괄은 밀어 둔 결정을 건너뛰고, 화살표로 가서 고르면 같이 나간다. 안 고르면 그대로 둔다."""
    r = seed.run("parked", [R1, R2, R3], parked=(1,), wait=True)
    a, p, c = seed.ids
    i = seed.iid
    assert r["first"]["bulk"] == "제안대로 2건 고르기" and r["first"]["sum"].startswith("2건 중 0건") and r["skip"]["did"] == c
    assert r["review"]["send"] == "고른 2건만 보내기" and r["review"]["stay"] == [f"{i}.2 밤 알림밀어 둔 결정 — 그대로 둔다"]
    assert r["review"]["what"].startswith("밀어 둔 1건까지 답해야 세션이 이어 뜬다")
    assert r["page"]["did"] == p and r["page"]["step"] == 1 and r["with"]["send"] == "답 3건 보내기" and len(r["with"]["rows"]) == 3
    assert not r["sent"]["on"] and r["sent"]["outs"] == ["고른 2건 답함 10초 뒤 보냄"] and seed.got() == [1, None, 2]


def test_parked_beside_a_single_decision_goes_one_by_one(seed):
    """판단 21·35, 문항 14 — 밀어 두지 않은 것이 하나면 하나짜리다. 머리가 밀어 둔 결정을 말하고, 골라 둔 밀어 둔 결정은 같이 안 나간다."""
    r = seed.run("parkedsolo", [DF, R2], parked=(1,), wait=True)
    a, p = seed.ids
    assert (r["parked"]["did"], r["parked"]["go"], r["parked"]["step"]) == (p, "제안대로 답하기", 0)          # 골라도 저절로 넘어가지 않는다
    assert r["main"]["word"] == "밀어 둔 1건도 답해야 이어 뜬다" and r["main"]["left"] == "2" and r["main"]["go"] == "제안대로 답하기"
    ((path, body),) = r["posts"]
    assert path.endswith("/decisions/accept-proposals") and _q(body)["d"] == [f"{a}:1"] and seed.got() == [1, None]
    assert r["end"]["did"] == p and r["end"]["word"] == "답하면 세션이 이어 뜬다"


def test_image_answers_go_alone_at_once_and_the_rest_in_one_request(seed):
    """판단 9·16·18·25 — 그림을 붙인 장은 골라도 머물고, 일괄이 덮지 않는다. 그림 답은 바로 자기 `/answer` 로, 나머지는 한 줄로 10초."""
    r = seed.run("image", [R1, R2, R3])
    a, b, c = seed.ids
    assert r["stay"]["did"] == a and r["stay"]["bulk"] == "제안대로 2건 고르기"
    v = r["review"]
    assert v["rows"][0].endswith("직접30분마다 묶는다그림 1장") and v["send"] == "답 3건 보내기"
    assert v["what"].endswith(f"파일을 붙인 답({seed.iid}.1)은 바로 올리고, 나머지 2건은 10초 안에 되돌릴 수 있다")
    assert r["soon"] == [[f"/decisions/{a}/answer", True]] and any(x == "제안대로 2건 답함 10초 뒤 보냄" for x in r["sent"]["outs"])
    assert [x[0] for x in r["posts"]] == [f"/decisions/{a}/answer", seed.answers()] and _q(r["posts"][1][1])["d"] == [str(b), str(c)]
    assert seed.got() == [2, 1, 1]


def test_over_limit_images_stay_behind_with_the_reason(seed):
    """문항 22 — 상한을 넘은 결정은 「안 보내는 결정」에 막는 글로 서고 건수에 세지 않는다."""
    r = seed.run("over", [R1, R2])
    assert r["review"]["send"] == "고른 1건만 보내기" and r["review"]["stay"] == [f"{seed.iid}.1 알림 간격한 번에 20개까지 보낸다 — 1개를 빼야 답이 나간다"]
    assert [_q(x)["d"] for x in r["posts"]] == [[str(seed.ids[1])]] and seed.got() == [None, 1]


def test_keys_pick_and_move_but_only_review_sends(seed):
    """판단 9·29 — 숫자는 고르고 다음으로, d 는 묶음의 제안을 모두 고르고 머문다. 화살표로 보기를 옮기면 머문다. Ctrl+Enter 는 다음, 보낼 답에서 보내기."""
    r = seed.run("keys", [R1, BU, R3])
    a, b, c = seed.ids
    assert r["num"]["did"] == b and r["num"]["picks"] == [f"d{a}_opt=2"]
    assert r["d"]["did"] == b and r["d"]["picks"][1:] == [f"d{b}_b0=0", f"d{b}_b1=1"] and r["ctrl"]["did"] == c
    assert r["arrow"]["did"] == c and r["arrow"]["picks"][-1] == f"d{c}_opt=2"
    assert r["review"]["rev"] and r["review"]["bulk"] == "" and r["idle"]["rows"] == r["review"]["rows"] and r["idle"]["outs"] == []
    assert r["sent"]["outs"] == ["고른 3건 답함 10초 뒤 보냄"] and r["posts"] == 0


def test_lone_bundle_filled_by_the_machine_passes_review(seed):
    """판단 22·29 — 하나뿐인 묶음 결정도 제안으로 채우면 보낼 답을 거친다(d 키도). 물음을 다 손으로 고르면 그 장에서 바로 보낸다."""
    r = seed.run("bundle", [BU])
    d = seed.ids[0]
    f = r["first"]
    assert (f["bulk"], f["one"], f["go"]) == ("제안대로 고르기", False, "물음 2개 중 0개 골랐다 (잠김)")
    v = r["review"]
    assert v["rev"] and v["bulk"] == "채운 것 비우기" and v["send"] == "답 1건 보내기" and v["rows"] == [f"{seed.iid}.1 옮길 범위제안1) 원본 크기: 그대로제안2) 휴지통: 두고 간다"]
    assert (r["cleared"]["did"], r["cleared"]["picks"], r["cleared"]["bulk"]) == (d, [], "제안대로 고르기")
    assert r["d"]["rev"] and r["none"] == 0
    assert r["page"]["step"] == 1 and r["page"]["sum"].startswith("물음 2개 다 골랐다") and r["half"]["step"] == 1
    assert (r["hand"]["step"], r["hand"]["go"]) == (0, "고른 대로 답하기 (물음 2)") and not r["sent"]["on"]
    ((path, _b),) = r["posts"]
    assert path == f"/decisions/{d}/answer" and seed.got() == ["1) 원본 크기: B 줄인다 · 2) 휴지통: B 두고 간다"]


def test_lone_bundle_sent_from_review_uses_the_answers_request(seed):
    r = seed.run("bundlesend", [BU])
    assert r["sent"]["outs"] == [f"결정 {seed.iid}.1 제안대로 답함 10초 뒤 보냄"]
    assert [x[0] for x in r["posts"]] == [seed.answers()] and seed.got() == ["1) 원본 크기: A 그대로 · 2) 휴지통: B 두고 간다"]


def test_leaving_beacons_only_what_was_sent_and_splits_long_bodies(seed):
    """구현 계약 「떠날 때」 — 10초를 세는 줄의 요청만 beacon 으로 나가고, 60,000자를 넘으면 결정 단위로 나뉜다. 끝점이 그대로 받는다."""
    r = seed.run("leave", [R1, R2, R3])
    bs = r["st"]["beacons"]
    assert r["review"] == "답 3건 보내기" and r["posts"] == 0 and [p for p, _ in bs] == [seed.answers()] * 2 and all(len(x) < 60000 for _, x in bs)
    for _p, body in bs:
        assert decisions.handle_answers(seed.iid, _q(body))[1]["fail"] == []
    assert [len(x) for x in seed.got()] == [25000] * 3


def test_background_sync_keeps_review_alone(seed):
    """보낼 답을 보는 중 앞 답이 저장돼 조각을 다시 받아도 결정 장이 그 위에 함께 서지 않고, 초점이 있던 행도 그대로다."""
    r = seed.run("syncrev", [R1, R2, R3, NO])
    b = seed.ids[1]
    assert r["before"]["rev"] and r["before"]["did"] == 0 and r["state"] == "answered"
    assert r["after"]["rev"] and r["after"]["did"] == 0 and r["after"]["rows"] == r["before"]["rows"] and r["kept"] == str(b)


def test_background_sync_keeps_the_page_scroll_and_focus(seed):
    r = seed.run("syncpage", [R1, R2, R3, NO])
    assert r["synced"] >= 1 and r["before"] == [70, "1"] and r["after"] == r["before"] and r["st"]["did"] == seed.ids[1]


def test_button_that_turns_into_send_by_itself_ignores_a_tap_on_its_way(seed):
    """뒤에서 하나만 남아 「다음」이 보내기가 되면 600ms 는 누름을 받지 않는다 — 미리 고른 기본값은 아무도 고르지 않았다. 그 뒤에는 나간다."""
    r = seed.run("flip", [R1, DF, R3])
    d = seed.ids[1]
    assert r["many"]["did"] == d and r["many"]["step"] == 1
    assert (r["solo"]["did"], r["solo"]["step"], r["solo"]["go"]) == (d, 0, "제안대로 답하기") and r["fast"] == 0
    assert r["slow"] == [f"결정 {seed.iid}.2 제안대로 답함 10초 뒤 보냄"]


def test_refused_beacon_goes_by_a_plain_request_and_waits_for_its_result(seed):
    """beacon 상한 64KB 는 하나가 아니라 나가는 중인 것의 합이다 — 거절된 몫은 keepalive 없는 요청으로 보내고 결과를 보고 줄을 걷는다."""
    r = seed.run("refused", [R1, R2, R3])
    a, b, c = seed.ids
    assert len(r["st"]["beacons"]) == 1 and r["f"] == [[seed.answers(), False]] and r["posts"] == [[seed.answers(), [str(c)]]]
    assert r["st"]["outs"][0].startswith("고른 2건 화면을 떠날 때 보냈다") and "저장됨" in r["st"]["outs"][1] and len(r["st"]["outs"]) == 2
    assert seed.got() == [None, None, "2" * 25000]                    # beacon 은 흉내라 서버에 닿지 않는다


def test_the_browsers_own_beacon_limit_loses_nothing(seed):
    """진짜 `sendBeacon` — 50KB 를 받은 뒤 25KB 를 안 받는다(합이 64KB 를 넘는다). 그래도 세 답이 모두 닿는다."""
    r = seed.run("real", [R1, R2, R3])
    assert r["took"] == [True, False] and seed.got() == ["0" * 25000, "1" * 25000, "2" * 25000]


def test_answers_that_could_not_be_handed_over_are_kept(seed):
    """브라우저가 안 받은 답은 고른 것과 글이 남는다. 받은 답도 닿았는지는 못 들으니 기기의 초안은 두고, 답한 결정으로 보일 때 지운다(이슈
    #20683) — 화면에는 남은 것 하나만 선다."""
    r = seed.run("refusedcut", [R1, R2, R3])
    c = seed.ids[2]
    for how, posts in (("hide", 1), ("pagehide", 0)):
        x = r[how]
        assert x["posts"] == posts and x["store"] == [str(d) for d in seed.ids] and "못 보냈다" in x["st"]["outs"][1]
        assert (x["again"]["did"], x["again"]["text"]) == (c, how + "2" * 25000)
    assert len(r["pagehide"]["sent"]) == 1 and seed.got()[2] == "pagehide" + "2" * 25000


def test_leaving_never_overwrites_a_later_answer(seed):
    """하나짜리의 글 답도 떠날 때는 `answers` 로 나간다 — `/answer` 는 열린 결정인지 보지 않아 늦게 닿으면 남의 답을 덮는다."""
    r = seed.run("refusedone", [R1])
    assert r["posts"] == [seed.answers()] and seed.got() == [2] and "이미 답했다" in r["st"]["outs"][0]
    r = seed.run("leaveone", [R1])
    ((path, body),) = r["st"]["beacons"]
    assert path == seed.answers() and _q(body) == {"token": ["tok"], "d": [str(seed.ids[0])], f"d{seed.ids[0]}_text": ["내 글"]}


def test_default_bundle_is_empty_among_many(seed):
    """판단 8 — 기본값이 있는 묶음도 여럿 사이에서는 비운 채 시작한다."""
    r = seed.run("bundlesend", [BD, DF])
    assert r["first"]["picks"] == [] and r["first"]["bulk"] == "제안대로 2건 고르기"
    assert r["sent"]["outs"] == ["제안대로 2건 답함 10초 뒤 보냄"] and seed.got() == ["1) 언제: A 밤에 · 2) 누가: B 사람이", 1]


def test_scratching_text_hash_preselect_and_question_card(seed):
    """손맛 8px · 대응표 — 글을 긁은 것은 고른 것이 아니고, 알림 단추로 온 보기는 골라 둔 채 머물고, 질문 카드가 와도 고른 답이 있으면 카드를 둔다."""
    r = seed.run("misc", [R1, R2])
    a, b = seed.ids
    assert r["drag"]["picks"] == [] and r["drag"]["did"] == a
    assert (r["hash"]["did"], r["hash"]["picks"]) == (b, [f"d{b}_opt=2"]) and r["hash"]["sum"].startswith("2건 중 1건 골랐다")
    assert r["cq"]["on"] and r["note"] == 1 and r["note2"] == 1 and seed.got() == [None, None]
