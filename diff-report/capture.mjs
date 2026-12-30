// capture shot 의 Playwright 몫 — 인자는 JSON 한 개(argv[2]). 이슈 #731. `cookieStdin` 이면 심을 쿠키 한 건이 표준 입력으로 온다(#20757).
import { readFileSync } from 'fs';
import { createRequire } from 'module';
import { cacheFonts } from './fontcache.mjs';
const require = createRequire(import.meta.url);
const a = JSON.parse(process.argv[2]);
let pw;
try {
  pw = require(a.module);
} catch (e) {
  console.error(`capture shot: Playwright 를 못 실었다(${a.module}): ${e.message.split('\n')[0]}`);
  process.exit(2);
}
// trustSpki — 그 공개키의 인증서만 믿지 않아도 받는다(관제소가 제 화면을 찍을 때, 이슈 #1181).
const browser = await pw.chromium.launch(
  a.trustSpki ? { args: ['--ignore-certificate-errors-spki-list=' + a.trustSpki] } : {});
let missed = false;
try {
  const context = await browser.newContext({ viewport: { width: a.width, height: a.height || 900 } });
  await cacheFonts(context);
  if (a.cookieStdin) await context.addCookies([JSON.parse(readFileSync(0, 'utf-8'))]);
  const page = await context.newPage();
  // 관제소 데스크톱 창의 공장값은 탭 셸이다(이슈 #20433) — 셸로 갈아타면 화면이 iframe 속에 들어가 선택자가 안 맞는다. 화면 하나를 찍는
  // 도구라 갈아타는 부트를 막고, 셸째 찍으려면 주소에 `desk=1` 을 단다.
  if (!/[?&]desk=1(&|#|$)/.test(a.url)) await page.route(/\/assets\/deskboot/, (r) => r.abort());
  await page.goto(a.url, { waitUntil: 'load', timeout: 30000 });
  if (a.waitFor) await page.waitForSelector(a.waitFor, { timeout: 15000 });
  if (a.selector && !a.selectorTimeout && !a.fallbackViewport) {
    // 새 인자 없이 부르는 쪽(세션·확인자)은 종전 그대로 — 기다림과 실패 꼴이 바뀌지 않게
    await page.locator(a.selector).first().screenshot({ path: a.out });
  } else if (a.selector) {
    const t = a.selectorTimeout ? { timeout: a.selectorTimeout } : {};
    try {
      const loc = page.locator(a.selector).first();
      await loc.waitFor({ state: 'visible', ...t });
      await loc.screenshot({ path: a.out, ...t });
    } catch (e) {
      // fallbackViewport — 패널 안 요소처럼 새로 연 화면에 없는 자리는 뷰포트로 대신 찍고 3 으로 알린다
      if (!a.fallbackViewport) throw e;
      missed = true;
      console.error(`capture shot: 선택자가 안 보여 화면을 찍는다 — ${e.message.split('\n')[0]}`);
      await page.screenshot({ path: a.out });
    }
  } else await page.screenshot({ path: a.out, fullPage: !!a.fullPage });
} finally {
  await browser.close();
}
if (missed) process.exit(3);
