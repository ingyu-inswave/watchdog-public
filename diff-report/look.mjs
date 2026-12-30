// capture look 의 Playwright 몫(이슈 #20827) — 결정 카드에 단 주소를 폰 폭으로 열어 빈 화면이나 깨진 자리가 있나 본다. 인자는 JSON 한 개
// (argv[2]), 통과 쿠키가 있으면 표준 입력 한 건. 표준 출력에 주소마다 {url, verdict, why, notes, shot} 의 JSON 배열을 낸다.
// verdict 는 `ok`(보인다)·`bad`(사람이 못 보거나 일부가 비었다)·`unknown`(못 열어 봤다 — 올리는 것을 막지 않는다) 셋이다.
import { readFileSync } from 'fs';
import { createRequire } from 'module';
import { cacheFonts } from './fontcache.mjs';
const require = createRequire(import.meta.url);
const a = JSON.parse(process.argv[2]);
let pw;
try { pw = require(a.module); } catch (e) {
  console.error(`capture look: Playwright 를 못 실었다(${a.module}): ${e.message.split('\n')[0]}`);
  process.exit(2);
}
const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, ignoreHTTPSErrors: true,
  userAgent: 'Mozilla/5.0 (Linux; Android 16; SM-S931N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36' };
const TALL = 6000;        // 이 높이까지만 훑고 찍는다
const INK = 40;           // 바탕색과 다른 점이 이보다 적으면 빈 화면이다(글자 하나가 예순 점을 넘는다)
const FRAME_MIN = 60;     // 이보다 작은 iframe 은 안 잰다(계측용 숨은 칸)
const RETRY = 5000;       // 비어 보이면 이만큼까지 되풀이해 잰다 — 늦게 그리는 화면이 있다
const EACH = 45000;       // 주소 하나의 시한 — 스크립트가 안 끝나는 문서가 다른 주소의 판정까지 붙들지 않는다
const short = (u) => { try { const x = new URL(u); return (x.pathname.split('/').slice(-2).join('/') || x.host).slice(-80); } catch { return u.slice(0, 80); } };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function still(empty) { for (const end = Date.now() + RETRY; ;) { if (!await empty()) return false; if (Date.now() > end) return true; await wait(800); } }

function inside(host) {   // 폰이 도메인으로 볼 때 못 닿는 자리 — 사내 IP, 루프백, 그리고 설정이 준 이름
  const h = host.toLowerCase().replace(/^\[|\]$/g, '');
  return h === 'localhost' || h.endsWith('.localhost') || h === '::1' || /^(10|127)\./.test(h) || /^192\.168\./.test(h)
    || /^172\.(1[6-9]|2\d|3[01])\./.test(h) || (a.internal || []).includes(h);
}

const browser = await pw.chromium.launch();
const gauge = await (await browser.newContext()).newPage();   // 캡처의 점을 세는 빈 쪽
async function ink(png) {   // 가장 많은 색(바탕)과 다른 점의 수
  return gauge.evaluate(async (b64) => {
    const img = new Image(); img.src = 'data:image/png;base64,' + b64; await img.decode();
    const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
    const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(img, 0, 0);
    const d = g.getImageData(0, 0, c.width, c.height).data, seen = new Map();
    for (let i = 0; i < d.length; i += 4) { const k = (d[i] << 16) | (d[i + 1] << 8) | d[i + 2]; seen.set(k, (seen.get(k) || 0) + 1); }
    const [bg] = [...seen].reduce((x, y) => (y[1] > x[1] ? y : x));
    let n = 0;
    for (const [k, v] of seen) if (Math.abs((k >> 16) - (bg >> 16)) + Math.abs(((k >> 8) & 255) - ((bg >> 8) & 255)) + Math.abs((k & 255) - (bg & 255)) > 12) n += v;
    return n;
  }, png.toString('base64'));
}

async function look(url, k, out) {
  const bad = (s) => { out.verdict = 'bad'; if (!out.why.includes(s)) out.why.push(s); };
  const note = (s) => { if (!out.notes.includes(s)) out.notes.push(s); };
  const ctx = await browser.newContext(PHONE);
  try {
    await cacheFonts(ctx);
    if (a.cookie && new URL(a.cookie.url).origin === new URL(url).origin) await ctx.addCookies([a.cookie]);
    await ctx.addCookies([{ name: 'wd_stage', value: '0', url: new URL(url).origin + '/' }]);   // 폰 껍데기로 갈아타지 않고 그 문서를 잰다
    const page = await ctx.newPage(), here = new Set([new URL(url).origin]), lost = new Map();
    const lose = (u, type, why) => { if (!/\/favicon\.ico$/.test(u)) lost.set(u.split('#')[0], { type, why }); };
    await page.route('**/*', (r) => {
      const q = r.request(), u = new URL(q.url());
      if (q.isNavigationRequest() && q.frame() === page.mainFrame()) { here.add(u.origin); return r.continue(); }
      if (/^https?:$/.test(u.protocol) && !here.has(u.origin) && inside(u.hostname)) {
        lose(q.url(), q.resourceType(), `사내 주소(${u.host})라 폰에서 도메인으로는 안 열린다`);
        return r.abort();
      }
      return r.fallback();      // 글꼴은 `cacheFonts` 가 답한다
    });
    page.on('response', (r) => {
      if (r.request().isNavigationRequest() && r.frame() === page.mainFrame()) here.add(new URL(r.url()).origin);   // 302 로 옮겨 간 서버
      if (r.status() >= 400) lose(r.url(), r.request().resourceType(), `HTTP ${r.status()}`);
    });
    page.on('requestfailed', (r) => { const u = r.url().split('#')[0]; if (!lost.has(u) && r.failure()?.errorText !== 'net::ERR_ABORTED') lose(u, r.resourceType(), r.failure()?.errorText || '실패'); });
    page.on('pageerror', (e) => note(`스크립트 오류: ${String(e.message || e).split('\n')[0].slice(0, 160)}`));
    let res;
    try { res = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 20000 }); } catch (e) {
      const m = e.message.split('\n')[0];
      if (/Download is starting/.test(m)) return out;            // 내려받는 형식(PDF 등)
      out.verdict = 'unknown'; out.why.push(m.replace(/^page\.goto: /, '').slice(0, 160)); return out;
    }
    const code = res ? res.status() : 200;
    if (code === 401 || code === 403) { out.verdict = 'unknown'; out.why.push(`HTTP ${code} — 들어갈 자격이 없다`); return out; }
    if (code >= 400) { bad(`문서가 HTTP ${code} 다 — ${(await page.evaluate(() => document.body?.innerText || '').catch(() => '')).trim().replace(/\s+/g, ' ').slice(0, 160)}`); return out; }
    if (res && !/html/i.test(res.headers()['content-type'] || 'text/html')) return out;   // 그림·글 파일은 그대로 보인다
    await page.waitForLoadState('load', { timeout: 10000 }).catch(() => {});
    await page.waitForLoadState('networkidle', { timeout: 3000 }).catch(() => {});
    await page.evaluate(async (tall) => {                         // 늦게 싣는 그림과 칸을 깨운다
      const el = document.scrollingElement || document.documentElement;
      for (let y = 0; y < Math.min(el.scrollHeight, tall); y += 700) { scrollTo(0, y); await new Promise((r) => setTimeout(r, 60)); }
      scrollTo(0, 0);
    }, TALL).catch(() => {});
    await wait(400);
    const snap = async () => {
      const h = await page.evaluate(() => document.documentElement.scrollHeight).catch(() => 844);
      return h > TALL ? page.screenshot({ fullPage: true, clip: { x: 0, y: 0, width: 390, height: TALL } }) : page.screenshot({ fullPage: true });
    };
    let shot;
    if (await still(async () => await ink(shot = await snap()) < INK)) bad('화면이 비었다 — 글도 그림도 안 보인다');
    out.drawn = true;
    if (a.out) { out.shot = `${a.out}/look-${k + 1}.png`; (await import('fs')).writeFileSync(out.shot, shot); }
    if (out.verdict === 'ok') for (const f of page.frames()) {
      if (f === page.mainFrame()) continue;
      const el = await f.frameElement().catch(() => null), box = el && await el.boundingBox().catch(() => null);
      if (!box || box.width < FRAME_MIN || box.height < FRAME_MIN || !await el.isVisible().catch(() => false)) continue;
      const src = (await el.getAttribute('src').catch(() => '')) || '', full = src && new URL(src, f.parentFrame().url()).href.split('#')[0];
      const name = `iframe ${src ? short(full) : '(주소 없음)'}`, gone = full && lost.get(full);
      if (gone) { bad(`${name} 이 안 열린다 — ${gone.why}`); continue; }
      // 글이 있으면 찬 것이다 — 틀이 수십 개인 시안에서 모두 찍으면 시한을 넘긴다. 글이 없는 틀만 찍어서 잰다
      const words = () => f.evaluate(() => !!document.body && !!document.body.innerText.trim()).catch(() => true);
      const pics = () => f.evaluate(() => !!document.querySelector('img,svg,canvas,video,iframe')).catch(() => true);
      const empty = async () => {
        if (await words()) return false;
        await el.scrollIntoViewIfNeeded({ timeout: 1000 }).catch(() => {});
        await f.waitForLoadState('load', { timeout: 5000 }).catch(() => {});
        const s = await el.screenshot({ timeout: 2500 }).catch(() => null);
        if (!s) return false;                                  // 접힌 자리의 틀은 못 찍는다
        // 테두리만 그려진 틀도 비었다 — 안쪽에 그림이 하나도 없으면 테두리만큼의 점은 봐준다
        return await ink(s) < (await pics() ? INK : 8 * (box.width + box.height));
      };
      if (await still(empty)) bad(`${name} 이 비었다${src ? '' : ' — 격리 문서에서는 contentDocument 가 null 이라 바깥 문서가 틀 안에 글을 못 쓴다, srcdoc 로 넣는다'}`);
    }
    for (const f of page.frames()) {
      const imgs = await f.evaluate(() => [...document.images].filter((i) => (i.currentSrc || i.src) && i.complete && !i.naturalWidth
        && i.checkVisibility({ opacityProperty: true, visibilityProperty: true })).map((i) => i.currentSrc || i.src)).catch(() => []);
      for (const s of [...new Set(imgs)].slice(0, 5)) bad(`그림 ${short(s)} 이 깨졌다 — ${lost.get(s.split('#')[0])?.why || '그림으로 못 읽는다'}`);
      const own = await f.evaluate((o) => [...document.querySelectorAll('img,iframe,script,video,source')].map((e) => e.getAttribute('src') || '')
        .filter((s) => s.startsWith(o + '/')).length, new URL(url).origin).catch(() => 0);
      if (own) note(`관제소 주소를 통째로 적은 자리가 ${own}곳이다 — 상대 주소로 적어야 도메인에서도 열린다`);
    }
    for (const [u, { type, why }] of lost) if (!['document', 'image'].includes(type)) note(`${short(u)} 를 못 받았다 — ${why}`);
    out.notes = out.notes.slice(0, 6);
    return out;
  } catch (e) {
    if (out.verdict !== 'bad') { out.verdict = 'unknown'; out.why = [String(e.message || e).split('\n')[0].slice(0, 160)]; }
    return out;
  } finally { await ctx.close().catch(() => {}); }
}

try {
  const input = a.cookieStdin ? JSON.parse(readFileSync(0, 'utf-8')) : null;
  a.cookie = input;
  const got = new Array(a.urls.length); let next = 0;
  await Promise.all([0, 1, 2, 3, 4].map(async () => { while (next < a.urls.length) {
    const k = next++;
    const out = { url: a.urls[k], verdict: 'ok', why: [], notes: [], shot: '' };
    const late = await Promise.race([look(a.urls[k], k, out), wait(EACH).then(() => null)]);
    // 시한을 넘겨도 그때까지 잰 것은 쓴다 — 겉 화면이 보이는 것까지 봤으면(`drawn`) 못 연 것이 아니다
    got[k] = late || { ...out, ...(out.drawn || out.verdict === 'bad' ? { notes: [...out.notes, `${EACH / 1000}초 안에 틀을 다 못 쟀다`] } : { verdict: 'unknown', why: [`${EACH / 1000}초 안에 다 못 열었다`] }) }; } }));
  await new Promise((r) => process.stdout.write(JSON.stringify(got) + '\n', r));
} finally {
  await Promise.race([browser.close(), wait(5000)]);      // 멈춘 문서가 닫기까지 붙들면 끝낸다 — 끝날 때 Playwright 가 브라우저를 죽인다
  process.exit();
}
