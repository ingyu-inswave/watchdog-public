/* 달력 빈 칸 이슈 등록 라이브 게이트(이슈 #214) — calendar-drag.mjs 계열.

   pytest 는 팝오버 JS 를 문자열로만 잰다 — "빈 칸 클릭이 팝오버를 띄우고
   저장이 그 칸 날짜로 들어가나"는 브라우저 없이는 못 본다. 돌리는 법은
   README 와 같다: 사본 DB + 별도 포트 콘솔.
     DB=$CLAUDE_JOB_DIR/tmp/i214.db
     OPS_SVC_PORT=8198 WATCHDOG_TRACKER_DB=$DB python3 console.py &
     I148_BASE=https://127.0.0.1:8198 I148_DB=$DB node plugins/google/live/calendar-issue.mjs */
import { execFileSync } from 'node:child_process';

// playwright 는 EdgeSquare e2e 의 것을 싣는다 — `PLAYWRIGHT_MJS` 로 덮는다(이슈 #1051).
const { chromium } = await import(process.env.PLAYWRIGHT_MJS
  || `${process.env.HOME}/git/EdgeSquare/tests/e2e/node_modules/playwright/index.mjs`);
// 기본 호스트는 관제소 주소(`WATCHDOG_OPS`)의 호스트, 없으면 루프백이다(이슈 #1051).
const OPS_HOST = (() => { try { return new URL(process.env.WATCHDOG_OPS).hostname; }
                          catch { return '127.0.0.1'; } })();
const BASE = process.env.I148_BASE || `https://${OPS_HOST}:8198`;
const SHOTS = (process.env.CLAUDE_JOB_DIR || '/tmp') + '/tmp/shots';
const DB = process.env.I148_DB || ((process.env.CLAUDE_JOB_DIR || '/tmp') + '/tmp/i214.db');
const q = (sql) => execFileSync('sqlite3', [DB, sql], {encoding: 'utf8'}).trim();
/* KST 로 산출한다 — toISOString(UTC)은 KST 00~09시에 하루 전 날짜를 내
   폰 레인의 [data-day=오늘] 이 없어 크래시한다(독립 리뷰 I4). */
const kst = (n) => new Date(Date.now() + n * 86400000)
  .toLocaleDateString('sv-SE', {timeZone: 'Asia/Seoul'});

const results = [];
const check = (n, ok, d) => { results.push(ok);
  console.log((ok ? 'PASS  ' : 'FAIL  ') + n + (d ? '  | ' + d : '')); };

const browser = await chromium.launch();

/* [데스크톱] 월 그리드 빈 칸 클릭 → 팝오버 → 등록 → due 가 그 칸 날짜다. */
{
  const ctx = await browser.newContext({viewport: {width: 1280, height: 900}});
  /* 관제소 데스크톱 창의 공장값은 탭 셸이다(이슈 #20433) — 화면 하나를 재는 하네스라 갈아타는 부트를 막는다 */
  await ctx.route(/\/assets\/deskboot/, (r) => r.abort());
  const page = await ctx.newPage();
  await page.goto(BASE + '/plan', {waitUntil: 'domcontentloaded'});
  /* 대상 칸은 하드코딩 오프셋이 아니라 DOM 의 실제 [data-cell] 에서 고른다 —
     달이 일요일로 끝나는 달 말엔 오늘+3 칸이 창에 없다(독립 리뷰 I4).
     마지막 칸은 항상 존재하고 달 말미라 일정 블록도 대개 비어 있다. */
  const cellDates = await page.locator('[data-cell]').evaluateAll(
    (els) => els.map((e) => e.getAttribute('data-cell')));
  const day = cellDates[cellDates.length - 1];
  const cell = page.locator(`[data-cell="${day}"]`).first();
  await cell.evaluate((el) => el.scrollIntoView({block: 'center'}));
  await page.waitForTimeout(120);
  const b = await cell.boundingBox();
  /* 날짜 숫자(.dnum 링크)를 피해 칸 아래쪽 빈 자리를 클릭한다 — 사람도
     그 자리를 누른다(위쪽은 링크·일정 블록 몫). */
  await page.mouse.click(b.x + b.width / 2, b.y + b.height - 8);
  await page.waitForTimeout(200);
  const popped = await page.locator('#ci-pop').isVisible();
  await page.screenshot({path: `${SHOTS}/cal-issue-desktop-pop.png`});
  await page.fill('#ci-title', '달력 데스크톱 등록');
  await page.click('#ci-save');
  await page.waitForLoadState('domcontentloaded');
  await page.waitForTimeout(300);
  const row = q(`SELECT ifnull(due,'') FROM issue WHERE title='달력 데스크톱 등록'`);
  check('[데스크톱] 월 칸 클릭 등록 — 팝오버가 뜨고 due 가 칸 날짜다',
        popped && row === day, `팝오버=${popped} due=${row} 칸=${day}`);
  await ctx.close();
}

/* [폰] 주 뷰 시간 칸 탭 → 팝오버 → 등록 → 이슈 + 그 슬롯 일정(issue_id 연결).
   시간 그리드의 드래그 생성은 터치 전용 제외(#148 Task 13)라, 탭 등록이
   폰에서 시간 슬롯을 쓰는 유일한 길이다 — #214 요건의 핵심 재현. */
{
  const ctx = await browser.newContext(
    {viewport: {width: 390, height: 844}, hasTouch: true, isMobile: true,
     deviceScaleFactor: 2});
  const page = await ctx.newPage();
  await page.goto(BASE + '/plan?view=week', {waitUntil: 'domcontentloaded'});
  const day = kst(0);
  const col = page.locator(`[data-day="${day}"]`).first();
  await col.evaluate((el) => el.scrollIntoView({block: 'center'}));
  await page.waitForTimeout(150);
  const b = await col.boundingBox();
  await page.touchscreen.tap(b.x + b.width / 2, b.y + b.height * 0.5);
  await page.waitForTimeout(250);
  const popped = await page.locator('#ci-pop').isVisible();
  const when = popped
    ? await page.locator('#ci-when').textContent() : '(팝오버 없음)';
  await page.screenshot({path: `${SHOTS}/cal-issue-phone-pop.png`});
  await page.fill('#ci-title', '달력 폰 시간 등록');
  await page.click('#ci-save');
  await page.waitForLoadState('domcontentloaded');
  await page.waitForTimeout(300);
  const iid = q(`SELECT id FROM issue WHERE title='달력 폰 시간 등록'`);
  const due = iid ? q(`SELECT ifnull(due,'') FROM issue WHERE id=${iid}`) : '';
  const ev = iid ? q(`SELECT count(*) FROM cal_event WHERE issue_id=${iid}`) : '0';
  check('[폰] 시간 칸 탭 등록 — due 는 그 날, 슬롯 일정이 이슈에 연결된다',
        popped && due === day && ev === '1',
        `팝오버=${popped}(${(when || '').trim()}) due=${due} 일정=${ev}건`);
  await ctx.close();
}

await browser.close();
const bad = results.filter(r => !r).length;
console.log(`\n== ${results.length - bad}/${results.length} 통과`);
process.exit(bad ? 1 : 0);
