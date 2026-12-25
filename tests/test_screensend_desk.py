"""화면 보내기 — 한 창 여러 칸(이슈 #20110 작업 9, 셸은 #20088). 「지금 화면」은 쓰는 칸이고 창도 그 칸 안에 선다. 레일의 빠른 액션과 셸에 초점이
있을 때의 `p` 는 쓰는 칸으로 간다.

브라우저 장면은 `test_screensend_js` 의 틀로 돈다 — 셸 문서(`desk.render_shell`)와 칸 문서(`ui.page`, 칸 모드)는 진짜고 앱 창은
`display-mode: standalone` 을 덮어 흉내 낸다."""
import re

import pytest

import desk
import ui
from test_decpanel_js import needs_browser
from test_screensend_js import _BODY, run_scene, write_payload

_URL = "/issues?view=made&a=1"
# 창 폭 1180 에서 갈리는 네모 — 칸 문서는 서버가 폭을 옮긴 판을 받는다(`ui.slot_css`)
_PROBE = ('<style>#probe{height:40px;background:rgb(0,0,255)}@media (min-width:1180px){#probe{background:rgb(255,0,0)}}</style>'
          '<div id="probe"></div><input type="text" id="memo">')

_SCENES = r"""
const BAR = '#desk-bars .dbar:not([hidden])';
async function shell(opt = {}) {
  const x = await fresh({ url: A.url, ...opt, init: () => {
    const mm = window.matchMedia.bind(window);
    window.matchMedia = (q) => (/standalone/.test(q) ? { matches: true, media: q, addListener() {}, addEventListener() {}, removeEventListener() {} } : mm(q));
    try { localStorage.setItem('wd.desk.taught', '1'); } catch (e) {}
  } }), { page } = x;
  x.idle = () => page.waitForFunction(() => window.wdDesk && wdDesk.tabs && wdDesk.tabs().length && wdDesk.tabs().every((t) => !t.loading));
  x.front = () => page.evaluate(() => wdDesk.front());
  x.tab = (id) => page.evaluate((i) => wdDesk.tabs().find((t) => t.id === i) || null, id);
  x.frame = async (id) => (await page.$(`#desk-slots iframe[data-id="${id}"]`)).contentFrame();
  x.add = async (url, how = 'link') => { const id = await page.evaluate(([u, h]) => wdDesk.open(u, h), [url, how]); await x.idle(); return id; };
  x.go = (id) => page.click(`#desk-strip [role=tab][data-id="${id}"]`);
  x.pill = (id) => page.evaluate((i) => (document.querySelector(`#desk-strip [data-id="${i}"] .dst`) || {}).textContent || '', id);
  /* 사람이 닫는다 — 물으면 그 글, 안 물었으면 빈 글. 그 탭을 먼저 다 보이게 넘기고 「n ›」 이 ✕ 위에서 걷힌 뒤에 누른다. 넘기기를 `click` 에 맡기면
     ✕ 만 줄 끝에 맞춰 서서, 누름과 뗌 사이에 「1 ›」 이 그 위로 올라와 닫기가 안 눌린다(이슈 #20614) */
  x.shut = async (id) => {
    await page.evaluate((i) => document.querySelector(`#desk-strip [data-id="${i}"]`).scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'instant' }), id);
    await page.waitForFunction((i) => { const b = document.querySelector(`#desk-strip [data-id="${i}"] .x`), q = b.getBoundingClientRect(); return b.contains(document.elementFromPoint(q.left + q.width / 2, q.top + q.height / 2)); }, id);
    await page.click(`#desk-strip [data-id="${id}"] .x`); return page.evaluate(() => (document.querySelector('#desk-ask[open] p') || { textContent: '' }).textContent); };
  x.up = (f) => f.waitForFunction(() => wdScreenSend.isOpen() && !document.querySelector('.ss .spin') && !document.querySelector('.ss-box').getAnimations().length);
  x.isUp = (f) => f.evaluate(() => wdScreenSend.isOpen());
  x.esc = async (f) => { await f.focus('.ss textarea'); await page.keyboard.press('Escape'); };
  x.bar = () => page.evaluate((q) => [...document.querySelectorAll(q + ' .tx')].map((e) => e.textContent).join('|'), BAR);
  x.dial = async () => { await page.click('label.fabmain'); await page.click('.fabact[data-ss-open]'); };
  await x.idle();
  return x;
}
/* 머리 단추 — 그 칸을 찍고 창이 그 칸 안에 선다. 주소에 칸 표시가 없다 */
S.head = async () => {
  const x = await shell(), { page, s } = x, a = await x.front(), f = await x.frame(a);
  await f.click('.topsend'); await x.up(f);
  const pic = await f.evaluate(async () => { const i = document.querySelector('.ss-shot img'); await i.decode(); return [i.naturalWidth / i.naturalHeight, innerWidth / innerHeight]; });
  const top = await page.evaluate(() => [document.querySelectorAll('.ss,.ss-toast').length, innerWidth]), inner = await f.evaluate(() => [innerWidth, document.querySelector('.ss-url').textContent]);
  await f.fill('.ss textarea', '칸에서 보낸다'); await f.click('.ss .ss-pri'); await f.waitForSelector('.ss-toast.on');
  return { pic, top, inner, text: s.posts[0].f.text, n: s.posts.length, hold: await f.evaluate(() => wdScreenSend.hold()), x };
};
/* 셸 창 둘 — 칸 번호는 창마다 t1 부터다. 한 창의 칸에 쓴 글이 다른 창의 같은 번호 칸에 서지 않는다 */
S.twowin = async () => {
  const x = await shell(), { page, ctx } = x, a = await x.front(), f = await x.frame(a); await f.click('.topsend'); await x.up(f); await f.fill('.ss textarea', '첫 창의 글'); await x.esc(f);
  const q = await ctx.newPage(); await q.goto(page.url()); await q.waitForFunction(() => window.wdDesk && wdDesk.tabs && wdDesk.tabs().length && wdDesk.tabs().every((t) => !t.loading));
  const b = await q.evaluate(() => wdDesk.front()), g = await (await q.$(`#desk-slots iframe[data-id="${b}"]`)).contentFrame(); await g.click('.topsend'); await x.up(g);
  return { same: a === b, text: await g.evaluate(() => document.querySelector('.ss textarea').value), x };
};
/* 셸 창이 닫힌 뒤의 칸 글(이슈 #20683) — `other` 는 같은 브라우저의 새 셸 창, `see` 는 그 창의 앞 칸에서 화면 보내기를 연다 */
async function other(x) {
  const q = await x.ctx.newPage(); await q.goto(O + A.url); await q.waitForFunction(() => window.wdDesk && wdDesk.tabs && wdDesk.tabs().length && wdDesk.tabs().every((t) => !t.loading));
  return q;
}
async function see(x, q) { const b = await q.evaluate(() => wdDesk.front()), g = await (await q.$(`#desk-slots iframe[data-id="${b}"]`)).contentFrame(); await g.click('.topsend'); await x.up(g); return g; }
const VAL = (g) => g.evaluate(() => [document.querySelector('.ss textarea').value, (document.querySelector('.ss .kp-line') || { textContent: '' }).textContent]);
const LEFTS = (q) => q.evaluate(() => Object.keys(localStorage).filter((k) => k.includes('ss-left:')).length);
const STOOD = (g) => g.waitForFunction(() => document.querySelector('.ss textarea').value, null, { timeout: 15000 });
S.shellgone = async () => {
  const x = await shell(), f = await x.frame(await x.front()), r = {}; await f.click('.topsend'); await x.up(f); await f.fill('.ss textarea', '닫힌 창의 글'); await x.esc(f); await x.page.close();
  const q = await other(x), g = await see(x, q); await STOOD(g); r.first = await VAL(g); r.lefts = await LEFTS(q);
  await q.reload(); await q.waitForFunction(() => window.wdDesk && wdDesk.tabs && wdDesk.tabs().length && wdDesk.tabs().every((t) => !t.loading));
  const id = await q.evaluate(() => wdDesk.open('/decisions', 'link')); await q.waitForFunction(() => wdDesk.tabs().every((t) => !t.loading));
  const h = await see(x, q); await sleep(6000); r.second = (await VAL(h))[0]; r.moved = id === await q.evaluate(() => wdDesk.front());
  /* 셸 밖 — 창이 닫히면 맨 화면도 받고, 비우면 어디에도 안 남는다 */
  await q.close(); const p = await x.ctx.newPage(); await p.goto(O + '/issues?desk=0&wdslot=1'); await p.click('.topsend'); await x.up(p); await STOOD(p); r.bare = (await VAL(p))[0];
  await p.click('.ss .kp-x'); r.cleared = await VAL(p); r.keys = await p.evaluate(() => Object.keys(localStorage).filter((k) => /ss-(left|draft)/.test(k)).length);
  return { ...r, x };
};
/* 살아 있는 창의 글은 안 온다 — 새로 읽는 사이에도 */
S.shelllive = async () => {
  const x = await shell(), { page } = x, f = await x.frame(await x.front()), r = {}; await f.click('.topsend'); await x.up(f); await f.fill('.ss textarea', '첫 창의 글'); await x.esc(f);
  const q = await other(x), g = await see(x, q); await sleep(800); r.live = (await VAL(g))[0]; await g.click('.ss [data-a=close]');
  await page.reload({ waitUntil: 'commit' }); await g.waitForFunction(() => document.querySelector('.ss').hidden); await g.click('.topsend'); await x.up(g); await sleep(6000); r.reload = (await VAL(g))[0];
  await x.idle(); const k = await see(x, page); r.own = (await VAL(k))[0]; r.lefts = await LEFTS(page);
  /* 복제한 탭은 탭 저장소를 베껴 온다 — 앞 창의 표를 함께 쓰지 않는다 */
  const u = (w) => w.evaluate(() => sessionStorage.getItem('wd-ss-uid')), [w] = await Promise.all([x.ctx.waitForEvent('page'), page.evaluate((h) => { window.open(h); }, page.url())]);
  const was = await u(page); r.copied = await w.waitForFunction((v) => { const n = sessionStorage.getItem('wd-ss-uid'); return n && n !== v; }, was, { timeout: 15000 }).then(() => true, () => false); r.kept = was === await u(page);
  return { ...r, x };
};
/* 보내는 중에 셸 창이 닫혔다 — 갔는지 모르니 그렇게 말한다. 거절된 글은 안 간 것이 분명하다 */
S.shellsend = async () => {
  const x = await shell(), { page, s } = x, f = await x.frame(await x.front()), r = {}, flag = (p) => p.evaluate(() => Object.keys(localStorage).filter((k) => k.includes('ss-left:')).map((k) => !!JSON.parse(localStorage[k]).v.sent));
  const bad = { status: 503, contentType: 'application/json', body: '{"error":"x"}' }; s.answer = { sessionchat: bad, new: bad };
  await f.click('.topsend'); await x.up(f); await f.fill('.ss textarea', '가는 중인 글'); await f.click('.ss .ss-pri'); await f.waitForSelector('.ss [role=alert]'); r.refused = await flag(page);
  let go; s.gate = new Promise((y) => { go = y; }); await sleep(1200); await f.click('.ss .ss-pri'); await f.waitForFunction(() => wdScreenSend.busy()); r.going = await flag(page); await page.close();
  const q = await other(x), g = await see(x, q); await STOOD(g); r.val = await VAL(g); go(); return { ...r, x };
};
/* 치기 시작했으면 안 받는다. 보낸 글과 버린 글도 안 온다 */
S.shelldone = async () => {
  const x = await shell(), { page } = x, a = await x.front(), b = await x.add('/decisions', 'behind'), fa = await x.frame(a), fb = await x.frame(b), r = {};
  await fa.click('.topsend'); await x.up(fa); await fa.fill('.ss textarea', '보낸 글'); r.before = await LEFTS(page); await fa.click('.ss .ss-pri'); await fa.waitForSelector('.ss-toast.on'); r.sent = await LEFTS(page);
  await x.go(b); await fb.click('.topsend'); await x.up(fb); await fb.fill('.ss textarea', '버린 글'); await x.esc(fb); await x.shut(b); await page.click('#desk-ask .btn.danger'); r.shut = await LEFTS(page);
  await x.go(a); await fa.click('.topsend'); await x.up(fa); await fa.fill('.ss textarea', '남은 글'); await x.esc(fa); await page.close();
  const q = await other(x), g = await see(x, q); await g.fill('.ss textarea', '새로 친 글'); await sleep(6000); r.typed = (await VAL(g))[0]; r.lefts = await LEFTS(q);
  return { ...r, x };
};
/* 셸 밖 — 칸 주소를 그냥 열어도, 셸을 끈 주소(`desk=0`)여도 적는 주소는 보통 주소다. 나머지 질의는 글자까지 그대로다 */
S.plain = async () => { const x = await shell(), { page } = x; await page.goto(O + '/issues?wdslot=1&q=a%20b&desk=0&desks=2');
  const path = await page.evaluate(() => wdMark.where().path); await x.open(); await x.type('글'); await page.keyboard.press('Escape');
  return { path, hold: await page.evaluate(() => wdScreenSend.hold()), draft: !!(await x.draft()), x }; };
/* 칸 폭의 미디어 조건 — 화면에 걸린 규칙이 그림에도 그대로 걸린다(칸 폭 944 는 옮긴 문턱 964 밑이다) */
S.media = async () => {
  const x = await shell({ ctx: { viewport: { width: 1000, height: 800 } } }), f = await x.frame(await x.front());
  const r = await f.evaluate(async () => { const e = document.querySelector('#probe'), q = e.getBoundingClientRect(), got = await wdBake(), i = new Image(); i.src = got.url; await i.decode();
    const c = document.createElement('canvas'); c.width = i.naturalWidth; c.height = i.naturalHeight; const g = c.getContext('2d'); g.drawImage(i, 0, 0);
    const k = i.naturalWidth / innerWidth, d = g.getImageData(Math.round((q.left + q.width / 2) * k), Math.round((q.top + 20) * k), 1, 1).data;
    return { live: getComputedStyle(e).backgroundColor, pic: [d[0], d[2]] }; });
  return { ...r, x };
};
/* 빠른 액션 — 다이얼을 닫고 쓰는 칸에서 연다 */
S.fab = async () => {
  const x = await shell(), { page } = x, a = await x.front(), b = await x.add('/decisions'), fa = await x.frame(a), fb = await x.frame(b);
  await x.dial(); await x.up(fb);
  const r = { dial: await page.evaluate(() => document.getElementById('fabtog').checked), a: await x.isUp(fa), b: await x.isUp(fb), bar: await x.bar(), focus: await page.evaluate(() => document.activeElement.dataset.id) === b };
  await fb.fill('.ss textarea', '쓰던 글'); await x.dial(); await sleep(200);      /* 이미 열려 있다 — 다시 찍지 않는다 */
  r.again = await fb.evaluate(() => [wdScreenSend.isOpen(), document.querySelector('.ss textarea').value]);
  await fb.click('.ss [data-a=close]');
  /* 마킹 중이면 끄고 찍는다 — 셸의 `p` 로 연다. 마킹 중에 빠른 액션을 누르면 다이얼이 아니라 셸 틀 자리(「빠른 액션」)를 고른다(이슈 #20485 판 1) */
  await fb.evaluate(() => wdMark.set(true)); await page.focus(`#desk-strip [role=tab][data-id="${b}"]`); await page.keyboard.press('p'); await x.up(fb); r.mark = await fb.evaluate(() => wdMark.on());
  return { ...r, x };
};
/* 받을 수 없는 칸 — 말한다 */
S.cannot = async () => {
  const x = await shell(), { page, s } = x, a = await x.front(), r = {};
  const f = await x.frame(a); await f.evaluate(() => { const d = document.createElement('dialog'); d.id = 'd'; document.body.append(d); d.showModal(); });
  await x.dial(); r.modal = [await x.bar(), await x.isUp(f)];
  await f.evaluate(() => document.getElementById('d').close()); await x.dial(); await x.up(f); r.after = await x.bar(); await f.click('.ss [data-a=close]');
  s.nav = (u) => (u.startsWith('/merge') ? { wait: 1500 } : u.startsWith('/docs') ? { fulfill: { status: 200, contentType: 'text/html', body: '<h1>안내서</h1>' } } : null);
  await page.evaluate(() => wdDesk.open('/merge', 'link')); await sleep(100); await x.dial(); r.loading = await x.bar(); await x.idle(); r.landed = await x.bar();
  const g = await x.add('/docs/guide.html'); await x.dial(); r.plain = await x.bar(); await x.go(a); r.left = await x.bar(); await x.go(g); await x.dial();
  await page.click(BAR + ' button'); r.okay = await x.bar();
  return { ...r, x };
};
/* 셸에 초점이 있을 때의 `p` — 쓰는 칸으로 간다. `p` 가 제 것인 화면이면 빠른 액션이 키를 안 적는다 */
S.key = async () => {
  const x = await shell(), { page } = x, a = await x.front(), b = await x.add('/decisions'), fa = await x.frame(a), fb = await x.frame(b), kbd = () => page.evaluate(() => { const k = document.querySelector('.fabact[data-ss-open] kbd'); return getComputedStyle(k).display !== 'none'; });
  await page.focus(`#desk-strip [role=tab][data-id="${b}"]`); await page.keyboard.press('p'); await x.up(fb);
  const r = { a: await x.isUp(fa), kbd: await kbd() }; await page.keyboard.press('Escape');
  await fb.focus('body'); await fb.evaluate(() => document.activeElement.blur()); await page.keyboard.press('p'); await x.up(fb); r.inside = true; await page.keyboard.press('Escape');
  const c = await x.add('/live/1'); const fc = await x.frame(c); r.nokey = await kbd();
  await page.focus(`#desk-strip [role=tab][data-id="${c}"]`); await page.keyboard.press('p'); await sleep(300); r.own = await x.isUp(fc);
  await x.dial(); await x.up(fc); r.dial = await x.isUp(fc);
  return { ...r, x };
};
/* 쉬게 하기 — 창이 열린 칸은 안 쉰다. 닫은 창에 글만 남은 칸은 쉬고(글은 탭에 있다) 깨우면 돌아온다. 쉬는 채로 닫아도 묻는다 */
S.rest = async () => {
  const x = await shell(), { page } = x, a = await x.front(), b = await x.add('/decisions', 'behind'), c = await x.add('/merge', 'behind'), r = {};
  const fa = await x.frame(a); await fa.click('.topsend'); await x.up(fa);
  await x.go(b); let fb = await x.frame(b); await fb.click('.topsend'); await x.up(fb); r.empty = await fb.evaluate(() => document.querySelector('.ss textarea').value);
  await fb.fill('.ss textarea', '둘째 칸의 글'); await x.esc(fb);
  await x.go(c); await x.go(await x.add('/issues/99', 'behind'));      /* 앞 칸은 원래 안 쉰다 — 셋 다 뒤로 보낸다 */
  for (let n = 1; n < 9; n++) await x.add('/issues/' + n, 'behind');
  const rest = await page.evaluate(() => Object.fromEntries(wdDesk.tabs().map((t) => [t.id, !!t.rest])));
  r.rest = [rest[a], rest[b], rest[c]]; r.pill = [await x.pill(a), await x.pill(b), await x.pill(c)];
  r.ask = await x.shut(b); await page.click('#desk-ask .btn.ghost'); r.still = (await x.tab(b)).rest !== null;
  await x.go(b); await x.idle(); fb = await x.frame(b); r.woken = await x.pill(b); await fb.click('.topsend'); await x.up(fb);
  return { ...r, text: await fb.evaluate(() => document.querySelector('.ss textarea').value), a: await x.isUp(fa), x };
};
/* 글만 남은 칸은 보통 칸처럼 움직인다 — 같은 열쇠 링크와 뒤로가 그 칸 안에서 돈다. 창이 열려 있으면 덮지 않고 새 칸이다 */
S.moves = async () => {
  const x = await shell({ url: '/issues/1' }), { page } = x, a = await x.front(), n = () => page.evaluate(() => wdDesk.tabs().length), r = {};
  let f = await x.frame(a); await f.click('.topsend'); await x.up(f); await f.fill('.ss textarea', '남은 글'); await x.esc(f);
  const at = (u) => page.waitForFunction(([i, q]) => { const t = wdDesk.tabs().find((k) => k.id === i); return t && t.url === q && !t.loading; }, [a, u], { timeout: 5000 }).then(() => true, () => false);
  await page.evaluate(() => wdDesk.open('/issues/2', 'link')); r.link = [await at('/issues/2'), await n()];
  await page.evaluate(() => wdDesk.back()); r.back = [await at('/issues/1'), await n()];
  f = await x.frame(a); await f.click('.topsend'); await x.up(f); r.text = await f.evaluate(() => document.querySelector('.ss textarea').value);
  await page.evaluate(() => wdDesk.open('/issues/3', 'link')); await x.idle(); r.open = [(await x.tab(a)).url, await n(), await x.isUp(f)];
  return { ...r, x };
};
/* 못 보냈다는 알림을 아직 안 본 칸은 쉬게 하지 않고, 관제소가 새로 올라와도 셸이 스스로 새로 읽지 않는다 — 걷히면 간 줄 안다. 502 는 글이 이미
   대화에 담긴 실패라 남은 글도 「쓰는 중」도 없다. 치우거나, 열어 보고 닫으면 새로 읽는다 */
const unseen = async (code, body, see) => {
  const x = await shell(), { page, s } = x, a = await x.front(), b = await x.add('/decisions', 'behind'), fa = await x.frame(a), r = {};
  let go; s.gate = new Promise((k) => { go = k; }); s.answer.sessionchat = { status: code, contentType: 'application/json', body: JSON.stringify(body) };
  await fa.click('.topsend'); await x.up(fa); await fa.fill('.ss textarea', '못 갈 글'); await fa.click('.ss .ss-pri'); await fa.click('.ss [data-a=close]'); await x.go(b); go(); await fa.waitForSelector('.ss-toast.ss-bad.on', { state: 'attached' });
  for (let n = 1; n < 10; n++) await x.add('/issues/' + n, 'behind');
  r.rest = !!(await x.tab(a)).rest; r.others = await page.evaluate(() => wdDesk.tabs().filter((t) => t.rest).length);
  const renewed = (ms) => page.waitForFunction(() => !window.__old && window.wdDesk && wdDesk.tabs && wdDesk.tabs().length, null, { timeout: ms }).then(() => true, () => false);
  await page.evaluate(() => { window.__old = 1; }); s.change = { seq: 1, boot: 'C', kinds: [], iids: [] }; for (let i = 0; i < 90 && s.change; i++) await sleep(100);
  r.early = await renewed(2500); r.bar = await x.bar(); r.pill = await x.pill(a);
  if (r.early) return { ...r, x };
  await x.go(a); r.title = await fa.evaluate(() => document.querySelector('.ss-toast.on .ss-m span').textContent);
  if (see) { await fa.click('.ss-toast [data-a=go]'); await x.up(fa); r.open = await renewed(1500); await fa.click('.ss [data-a=close]'); } else await fa.click('.ss-toast [data-a=hush]');
  r.late = await renewed(5000);
  return { ...r, x };
};
S.unseen503 = () => unseen(503, { error: 'x' }, false);
S.unseen502 = () => unseen(502, { state: 'failed', mid: 'm1', error: 'x' }, false);
S.unseenopen = () => unseen(502, { state: 'failed', mid: 'm1', error: 'x' }, true);
/* 닫기·셸 새로 읽기 — 글을 잃을 때만 묻는다 */
S.lose = async () => {
  const x = await shell(), { page, s } = x, a = await x.front(), b = await x.add('/decisions', 'behind'), c = await x.add('/merge', 'behind'), r = { dialogs: [] };
  page.on('dialog', (d) => { r.dialogs.push(d.type()); d.accept().catch(() => {}); });
  const fa = await x.frame(a); await fa.click('.topsend'); await x.up(fa); await x.go(b); r.empty = [await x.pill(a), await x.shut(a), await x.tab(a)];     /* 창만 열렸고 글이 없다 */
  let fb = await x.frame(b); await fb.click('.topsend'); await x.up(fb); await fb.fill('.ss textarea', '남은 글'); await sleep(150); r.pill = await x.pill(b); await x.esc(fb); await x.go(c);
  await page.evaluate(() => { window.__old = 1; }); s.change = { seq: 1, boot: 'C', kinds: [], iids: [] };      /* 관제소가 새로 올라왔다 — 글은 탭에 있으니 기다리지 않는다 */
  r.renewed = await page.waitForFunction(() => !window.__old && window.wdDesk && wdDesk.tabs && wdDesk.tabs().length, null, { timeout: 12000 }).then(() => true, () => false);
  await x.idle(); await x.go(b); fb = await x.frame(b); await fb.click('.topsend'); await x.up(fb); r.text = await fb.evaluate(() => document.querySelector('.ss textarea').value);
  return { ...r, x };
};
/* 간격마다 스스로 새로 고치는 칸(2초) — 창이 열렸거나 알림이 서 있으면 안 읽는다. 닫은 창에 글만 남았으면 읽고 글은 돌아온다 */
S.every = async () => {
  const x = await shell({ url: '/infra' }), { s } = x, a = await x.front(); let f;
  const n = () => s.navs.filter((u) => u.startsWith('/infra?wdslot')).length, over = async () => { const k = n(); await sleep(2600); return n() - k; }, r = {};
  const open = async () => { await x.idle(); f = await x.frame(a); await f.evaluate(() => { wdScreenSend.press(); }); await x.up(f); };
  r.free = await over(); await open(); r.open = await over();
  await f.fill('.ss textarea', '남길 글'); r.typed = await over(); await x.esc(f); r.text = await over(); r.pill = await x.pill(a);
  await open(); r.kept = await f.evaluate(() => document.querySelector('.ss textarea').value);
  let go; s.gate = new Promise((k) => { go = k; }); await f.click('.ss .ss-pri'); await f.click('.ss [data-a=close]'); r.sending = await over(); go(); s.gate = null;
  await f.waitForSelector('.ss-toast.on'); r.toast = await over();
  await f.evaluate(() => document.querySelector('.ss-toast').removeAttribute('data-fresh-hold')); r.after = await over();
  return { ...r, x };
};
/* 머지 큐는 제 타이머(여기선 1초)로 다시 읽는다 — 초점이 글 칸 밖이어도 창이 열린 동안은 안 읽는다.
   다시 읽기는 이동이 아니라 같은 주소 받기다(목록 칸 갈기, 이슈 #20200 판 1) — 셸이 없는 창만 이동이라 둘 다 센다 */
S.queue = async () => {
  const x = await shell({ url: '/merge' }), a = await x.front(); let got = 0;
  x.page.on('request', (q) => { const u = new URL(q.url()); if (u.pathname === '/merge' && u.searchParams.has('wdslot')) got++; });
  const n = () => got, over = async () => { const k = n(); await sleep(2600); return n() - k; }, r = {};
  r.free = await over(); await x.idle(); const f = await x.frame(a); await f.evaluate(() => { wdScreenSend.press(); }); await x.up(f); await f.focus('.ss-cur'); r.open = await over(); r.still = await x.isUp(f);
  return { ...r, x };
};
/* 새 변경 — 창이 열린 칸은 다시 안 읽는다. 닫으면 글이 남았어도 읽는다 */
S.change = async () => {
  const x = await shell({ url: A.url }), { s } = x, a = await x.front(), r = {}; let f = await x.frame(a);
  await f.click('.topsend'); await x.up(f); await f.fill('.ss textarea', '남길 글'); let k = s.navs.length; s.change = { seq: 6, boot: 'B', kinds: ['issues'], iids: [] };
  for (let i = 0; i < 80 && s.change; i++) await sleep(100); await sleep(3500); r.open = s.navs.length - k; r.still = await x.isUp(f);
  await x.esc(f); for (let i = 0; i < 80 && s.navs.length === k; i++) await sleep(100);
  r.free = s.navs.length - k; await x.idle(); f = await x.frame(a); await f.click('.topsend'); await x.up(f); r.text = await f.evaluate(() => document.querySelector('.ss textarea').value);
  return { ...r, x };
};
/* 보내는 동안 다른 칸으로 — 답은 떠난 칸에 서고, 쓰는 칸의 초점을 안 빼앗고, 돌아와서 본다 */
S.away = async () => {
  const x = await shell({ clock: true }), { page, s } = x, a = await x.front(), b = await x.add('/decisions', 'behind'), fa = await x.frame(a), fb = await x.frame(b), r = {};
  const run = async (ans) => {
    let go; s.gate = new Promise((k) => { go = k; }); s.answer.sessionchat = ans;
    await fa.click('.topsend'); await fa.waitForFunction(() => wdScreenSend.isOpen() && !document.querySelector('.ss .spin')); await page.clock.runFor(1000);
    await fa.fill('.ss textarea', '보내고 옮긴다'); await fa.click('.ss .ss-pri'); await x.go(b); await fb.focus('#memo'); await page.keyboard.type('ab');
    const pill = await x.pill(a); r.foot = await fa.evaluate(() => document.querySelector('.ss-f .ss-kb').textContent); go(); s.gate = null; await fa.waitForFunction(() => !wdScreenSend.busy()); await page.clock.runFor(300); await page.keyboard.type('cd'); return pill;
  };
  r.pill = await run(null); r.typed = await fb.inputValue('#memo');
  await page.clock.runFor(20000); r.waits = await fa.evaluate(() => document.querySelector('.ss-toast').classList.contains('on'));
  await x.go(a); r.back = await fa.evaluate(() => document.querySelector('.ss-toast.on span:not(.msr)').textContent); await page.clock.runFor(11000); r.gone = await fa.evaluate(() => !document.querySelector('.ss-toast.on'));
  await fb.fill('#memo', ''); await run({ status: 503, contentType: 'application/json', body: '{"error":"x"}' }); r.typed2 = await fb.inputValue('#memo');
  await x.go(a); await page.clock.runFor(50); r.err = await fa.evaluate(() => [document.querySelector('.ss [role=alert] b').textContent, document.querySelector('.ss textarea').value, document.querySelector('.ss').contains(document.activeElement)]);
  return { ...r, n: s.posts.length, x };
};
/* 글은 칸의 것이다 — 칸마다 따로고, 닫으면(묻고) 사라진다 */
S.own = async () => {
  const x = await shell(), { page } = x, a = await x.front(), b = await x.add('/decisions', 'behind'), fa = await x.frame(a), fb = await x.frame(b), r = {};
  const write = async (f, t) => { await f.click('.topsend'); await x.up(f); const was = await f.evaluate(() => document.querySelector('.ss textarea').value); if (t) await f.fill('.ss textarea', t); await x.esc(f); return was; };
  r.a = await write(fa, '첫 칸'); await x.go(b); r.b = await write(fb, '둘째 칸'); await x.go(a); r.a2 = await write(fa);
  await fa.evaluate(() => location.reload()); await sleep(300); await x.idle(); const f2 = await x.frame(a); r.reload = [await f2.evaluate(() => [wdScreenSend.hold(), wdScreenSend.kept()]), await write(f2)];
  r.ask = await x.shut(b); await page.click('#desk-ask .btn.danger');
  r.keys = await page.evaluate((i) => Object.keys(sessionStorage).filter((k) => k.startsWith('wd-ss-draft')).map((k) => k.replace(i, 'A')), a);
  return { ...r, x };
};
"""


@pytest.fixture(scope="module")
def scene(tmp_path_factory):
    d = tmp_path_factory.mktemp("ssd")

    def slot_page(title, body, **kw):
        ui.set_slot(True)
        try:
            return ui.page(title, body, chrome=True, **kw)
        finally:
            ui.set_slot(False)

    def slots():
        return {"*": slot_page("이슈", _PROBE + _BODY, active="/issues", fresh="issues"),
                "/infra": slot_page("현황", "<p>현황</p>", active="/infra", refresh=2),
                "/merge": slot_page("머지 큐", f'<div class="mq" data-mqreload="1"></div><div id="mq-panel"></div><script>{ui.MQ_JS}</script>', active="/merge"),
                "/live/1": slot_page("관전", "<p>변경</p>", active="/issues", sendkey=False)}
    with pytest.MonkeyPatch.context() as mp:
        js = write_payload(d, mp, lambda: desk.render_shell("/__target__", stamp=("B", 5), solo=False), _SCENES, slots)
        text = js.read_text(encoding="utf-8").replace("A.url", f"'{_URL}'")
        # 셸은 열린 주소를 그대로 첫 칸에 연다 — 장면마다 주소가 다르다
        text = text.replace("const H = ", "A.html = A.html.replace('/__target__', (opt.url || '').replace(/&/g, '&amp;'));\n  const H = ", 1)
        js.write_text(text, encoding="utf-8")
        yield run_scene((js, d / "p.json"))


@needs_browser
def test_head_button_bakes_the_slot_and_opens_inside_it(scene):
    r = scene("head")
    assert r["top"] == [0, 1280] and r["inner"][0] < 1280                       # 창은 칸 안에 하나, 셸에는 없다
    assert abs(r["pic"][0] - r["pic"][1]) < 0.01                                # 그림은 칸의 모양이다
    assert r["inner"][1] == _URL                                                # 칸 표시 `wdslot` 이 없다
    assert f"\n화면: {_URL} (이슈)" in r["text"] and "wdslot" not in r["text"]
    assert r["n"] == 1 and r["hold"] is False


@needs_browser
def test_outside_the_shell_the_window_is_as_before(scene):
    r = scene("plain")
    assert r["path"] == "/issues?q=a%20b&desks=2"
    assert r["hold"] is False and r["draft"]                                    # 닫은 창의 글은 탭에 남고 화면을 붙들지 않는다


@needs_browser
def test_slot_picture_uses_the_rules_on_the_screen(scene):
    r = scene("media")
    assert r["live"] == "rgb(0, 0, 255)"
    assert r["pic"][1] > 200 and r["pic"][0] < 60


@needs_browser
def test_quick_action_opens_in_the_slot_in_use(scene):
    r = scene("fab")
    assert (r["dial"], r["a"], r["b"], r["bar"], r["focus"]) == (False, False, True, "", True)
    assert r["again"] == [True, "쓰던 글"] and r["mark"] is False


@needs_browser
def test_quick_action_says_when_the_slot_cannot_take_it(scene):
    r = scene("cannot")
    assert r["modal"] == ["이 칸에 다른 창이 떠 있다. 그 창을 닫고 다시 누른다.", False] and r["after"] == ""
    assert r["loading"] == "칸을 아직 여는 중이다. 다 열리면 다시 누른다." and r["landed"] == ""
    assert r["plain"] == "이 칸의 화면은 보낼 수 없다. 관제소 화면이 열린 칸에서 누른다." and r["left"] == r["okay"] == ""


@needs_browser
def test_p_in_the_shell_goes_to_the_slot_in_use(scene):
    r = scene("key")
    assert r["a"] is False and r["kbd"] and r["inside"]
    assert r["nokey"] is False and r["own"] is False and r["dial"]              # 그 글자가 제 것인 화면 — 빠른 액션은 그대로 연다


_ASK = "쓰던 글이 있는 칸이다 — 닫으면 그 글이 사라진다"


@needs_browser
def test_resting_keeps_the_window_and_brings_the_text_back(scene):
    r = scene("rest")
    assert r["rest"] == [False, True, True]                                     # 창이 열린 칸 · 글만 남은 칸 · 빈 칸
    assert "쓰는 중" not in r["pill"][0] and "쓰는 중" in r["pill"][1] and "쉬는 중" in r["pill"][2]     # 잃을 글이 있는 칸만 말한다
    assert r["ask"] == _ASK and r["still"] and "쓰는 중" in r["woken"]
    assert r["empty"] == "" and r["text"] == "둘째 칸의 글" and r["a"]


@needs_browser
def test_slot_with_left_text_moves_like_any_slot(scene):
    r = scene("moves")
    assert r["link"] == r["back"] == [True, 1] and r["text"] == "남은 글"
    assert r["open"] == ["/issues/1", 2, True]


@needs_browser
@pytest.mark.parametrize("name", ["unseen503", "unseen502", "unseenopen"])
def test_an_unseen_failure_is_not_taken_away(scene, name):
    r = scene(name)
    assert r["rest"] is False and r["others"] >= 2
    assert r["early"] is False and "「이슈」 칸의 못 보낸 알림을 확인하면 새로 읽는다" in r["bar"]     # 어느 칸인지까지 말한다
    assert ("쓰는 중" in r["pill"]) is (name == "unseen503")
    assert r["title"] == ("보내지 못했다" if name == "unseen503" else "#2393 세션이 아직 읽지 못한다")
    assert r.get("open", False) is False and r["late"]


@needs_browser
def test_the_shell_asks_only_when_text_would_be_lost(scene):
    r = scene("lose")
    assert r["empty"] == ["", "", None]                                         # 빈 창은 묻지 않고 닫힌다
    assert "쓰는 중" in r["pill"]
    assert r["renewed"] and r["dialogs"] == [] and r["text"] == "남은 글"


@needs_browser
def test_self_refreshing_slot_waits_for_the_window(scene):
    r = scene("every")
    assert (r["open"], r["typed"], r["sending"], r["toast"]) == (0, 0, 0, 0)
    assert r["free"] >= 1 and r["text"] >= 1 and r["after"] >= 1                # 글만 남은 칸은 멈추지 않는다
    assert r["kept"] == "남길 글" and "쓰는 중" in r["pill"]


@needs_browser
def test_merge_queue_reload_waits_for_the_window(scene):
    r = scene("queue")
    assert r["free"] >= 1 and r["open"] == 0 and r["still"]


@needs_browser
def test_new_change_waits_for_the_window(scene):
    r = scene("change")
    assert (r["open"], r["still"]) == (0, True) and r["free"] >= 1 and r["text"] == "남길 글"


@needs_browser
def test_moving_to_another_slot_while_sending_keeps_the_answer(scene):
    r = scene("away")
    assert r["foot"].startswith("창을 닫거나 다른 칸으로 옮겨도 된다.")
    assert "쓰는 중" in r["pill"] and r["typed"] == r["typed2"] == "abcd"          # 답이 와도 쓰는 칸의 초점은 그대로다
    assert r["waits"] and r["back"] == "#2393 세션에 보냈다" and r["gone"]         # 10초는 본 때부터 센다
    assert r["err"] == ["보내지 못했다", "보내고 옮긴다", True] and r["n"] == 2


@needs_browser
def test_two_shell_windows_do_not_share_slot_text(scene):
    r = scene("twowin")
    assert r["same"] and r["text"] == ""


@needs_browser
def test_text_outlives_its_shell_window(scene):
    """셸 창을 닫아도 남고, 받은 글은 한 번만 선다."""
    r = scene("shellgone")
    assert r["first"][0] == "닫힌 창의 글" and re.match(r"이어 쓰는 중 · \d\d-\d\d \d\d:\d\d · 비우기$", r["first"][1])
    assert r["lefts"] == 1 and r["moved"] and r["second"] == ""
    assert r["bare"] == "닫힌 창의 글" and r["cleared"] == ["", ""] and r["keys"] == 0


@needs_browser
def test_live_shell_windows_keep_their_own_text(scene):
    r = scene("shelllive")
    assert (r["live"], r["reload"], r["own"], r["lefts"]) == ("", "", "첫 창의 글", 1)
    assert r["copied"] and r["kept"]


@needs_browser
def test_sent_and_discarded_text_does_not_come_back(scene):
    r = scene("shelldone")
    assert (r["before"], r["sent"], r["shut"]) == (1, 0, 0)
    assert r["typed"] == "새로 친 글" and r["lefts"] == 2


@needs_browser
def test_text_left_while_sending_says_it_may_have_gone(scene):
    r = scene("shellsend")
    assert (r["refused"], r["going"]) == ([False], [True])
    assert r["val"][0] == "가는 중인 글" and "보내졌는지 모른다" in r["val"][1]


@needs_browser
def test_text_belongs_to_its_slot(scene):
    r = scene("own")
    assert (r["a"], r["b"], r["a2"]) == ("", "", "첫 칸") and r["reload"] == [[False, True], "첫 칸"]
    assert r["ask"] == _ASK and r["keys"] == ["wd-ss-draft:A"]


def test_shell_draws_the_entry_with_its_key():
    html = desk.render_shell("/issues", stamp=("B", 5))
    dial = re.search(r'<div class="fabacts">(.*?)<label class="fabmain"', html, re.S).group(1)
    assert 'data-ss-open=".topsend"' in dial and "<kbd>p</kbd>" in dial
    assert ui.SCREENSEND_JS_URL not in html                                     # 창은 칸이 싣는다
