/* 달력 드래그 라이브 게이트(이슈 #148).

   pytest 는 이 화면의 JS 를 **문자열로만** 잰다 — "블록이 어느 칸에 떨어졌나"
   는 브라우저 없이는 원리적으로 못 본다(칸의 실제 자리·elementFromPoint·
   touch-action 이 전부 렌더 결과다). 이 하네스가 그 자리다.

   돌리는 법은 README 와 같다: 사본 DB + 별도 포트 콘솔. 접이 절(맨 뒤)이
   `python3 -c "import tracker…"` 로 씨앗을 늘리므로 **이 저장소 루트에서** 돌린다.
     DB=$CLAUDE_JOB_DIR/tmp/i148.db
     OPS_SVC_PORT=8198 WATCHDOG_TRACKER_DB=$DB python3 console.py &
     CLAUDE_JOB_DIR=... node plugins/google/live/calendar-drag.mjs                     */
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';

// playwright 는 EdgeSquare e2e 의 것을 싣는다 — `PLAYWRIGHT_MJS` 로 덮는다(이슈 #1051).
const { chromium } = await import(process.env.PLAYWRIGHT_MJS
  || `${process.env.HOME}/git/EdgeSquare/tests/e2e/node_modules/playwright/index.mjs`);
// 기본 호스트는 관제소 주소(`WATCHDOG_OPS`)의 호스트, 없으면 루프백이다(이슈 #1051).
const OPS_HOST = (() => { try { return new URL(process.env.WATCHDOG_OPS).hostname; }
                          catch { return '127.0.0.1'; } })();
const BASE = process.env.I148_BASE || `https://${OPS_HOST}:8198`;
const SHOTS = (process.env.CLAUDE_JOB_DIR || '/tmp') + '/tmp/shots';
const DB = process.env.I148_DB || ((process.env.CLAUDE_JOB_DIR || '/tmp') + '/tmp/i148.db');
if (fs.existsSync(DB) && fs.existsSync(process.env.HOME + '/.watchdog/tracker.db')
    && fs.realpathSync(DB) === fs.realpathSync(process.env.HOME + '/.watchdog/tracker.db'))
  throw new Error('라이브 DB 에는 돌리지 않는다 — 사본을 준다');
const q = (sql) => execFileSync('sqlite3', [DB, sql], {encoding: 'utf8'}).trim();
const idOf = (t) => q(`SELECT id FROM issue WHERE title='${t}'`);
const due = (id) => q(`SELECT ifnull(due,'') FROM issue WHERE id=${id}`);
const promised = (id) => q(`SELECT ifnull(promised,'') FROM issue WHERE id=${id}`);
const msDue = () => q(`SELECT due FROM project_milestone WHERE label='이관 판'`);

const DUEI = idOf('마감 이동 대상'), PROMI = idOf('약속 이동 대상'),
      TAPI = idOf('탭으로 열기');
/* 칸 날짜(#784). `iso(0)` 은 오늘, `iso(n)`(n≥1)은 **월 그리드 안의 n 번째 미래 칸**이다.
   예전엔 오늘+n 으로 셌는데, 달 말에는 그 칸이 이달 그리드 밖이라 `[data-cell]` 을
   30초 기다리다 죽었다(#780 기점 2026-09-28 실측: 10-05 칸). 과거 쪽으로 셀 수는 없다 —
   지난 마감은 오늘 칸으로 굴러(「밀린 마감」) 손잡이 없이 그려진다(calendar_page.py
   `no_handle`). 그래서 이달 그리드에 미래 칸이 모자라면 다음 달 화면(`off=1`)을 쓴다.
   미래 칸이 넉넉한 날엔 `iso(n)` 이 오늘+n 과 같아 예전과 글자까지 같은 날짜를 쓴다.
   그리드는 서버 `calendar_page.month_window` 와 같은 계산이다(월요일 시작, 완전한 주).
   `I148_VOFF=1` 은 다음 달 갈래를 달 말이 아닌 날에 재 보려는 손잡이다.
   날짜 문자열은 **로컬** 날짜다 — toISOString 은 UTC 라 KST 00~09시에 어제가 된다. */
const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const TODAY = new Date(); TODAY.setHours(12, 0, 0, 0);
const gridAll = (off) => {
  const first = new Date(TODAY.getFullYear(), TODAY.getMonth() + off, 1, 12);
  const last = new Date(TODAY.getFullYear(), TODAY.getMonth() + off + 1, 0, 12);
  const d = new Date(first); d.setDate(d.getDate() - ((first.getDay() + 6) % 7));
  const end = new Date(last); end.setDate(end.getDate() + (7 - ((last.getDay() + 6) % 7)));
  const out = [];
  for (; d < end; d.setDate(d.getDate() + 1)) out.push(ymd(d));
  return out;
};
const gridFuture = (off) => gridAll(off).filter((c) => c > ymd(TODAY));
const NEED = 9;                            // 이 하네스가 쓰는 미래 칸 수(iso(1)~iso(9))
const VOFF = process.env.I148_VOFF ? +process.env.I148_VOFF
  : (gridFuture(0).length >= NEED ? 0 : 1);
const FUT = gridFuture(VOFF);
const MONTH = '/plan?view=month' + (VOFF ? `&off=${VOFF}` : '');
/* 다음 달 그리드의 첫 주는 이번 달 마지막 주와 겹치는 일이 많아, 달 말엔 오늘 칸이 다음 달
   화면에도 선다(서버 `_cell` 은 달 밖 칸에도 today 를 붙인다). 화면 번호가 아니라 그리드로 잰다. */
const TODAY_SHOWN = gridAll(VOFF).includes(ymd(TODAY));
const iso = (n) => n === 0 ? ymd(TODAY) : FUT[n - 1];
const TAPDAY = TODAY_SHOWN ? iso(0) : iso(4);   // 탭 절 블록 — 화면에 서는 칸

const results = [];
const check = (n, ok, d) => { results.push(ok);
  console.log((ok ? 'PASS  ' : 'FAIL  ') + n + (d ? '  | ' + d : '')); };

/* 접이 절(맨 뒤)이 늘린 씨앗을 거둔다 — 안 거두면 **두 번째 실행**에서 트레이가
   9건이 되어 `탭으로 열기` 칩이 숨은 쪽(.more)으로 밀리고 6b 의 boundingBox 가
   null 이라 하네스가 죽는다(실측 — 죽은 하네스는 FAIL 0건이라 초록으로 읽힌다).
   `tracker.delete` 로 지운다(맨 DELETE 는 딸린 행을 남긴다). */
function purgeFold() {
  execFileSync('python3', ['-c',
    "import tracker;c=tracker.connect();"
    + "[tracker.delete(c,r[0]) for r in list(c.execute(\"SELECT id FROM issue WHERE title LIKE '접이 %'\"))];"
    + "c.commit();c.close()"],
    {env: {...process.env, WATCHDOG_TRACKER_DB: DB}});
}

function reseed() {
  purgeFold();
  execFileSync('sqlite3', [DB,
    `UPDATE issue SET due='${iso(1)}' WHERE id=${DUEI};`
    + `UPDATE issue SET promised='${iso(2)}', due='${iso(9)}' WHERE id=${PROMI};`
    + `UPDATE issue SET due='${TAPDAY}' WHERE id=${TAPI};`
    + `UPDATE project_milestone SET due='${iso(3)}' WHERE label='이관 판';`]);
}

/* 사람처럼 겨눈다 — **목표가 화면 밖이면 가장자리에 대고 기다린다.**
   그 자리가 곧 화면의 계약이다: 블록엔 `touch-action:none` 이 걸려 있어 끄는
   동안 페이지가 스스로 안 굴러가고, 대신 화면이 가장자리 자동 스크롤로 데려온다.
   목표 좌표로 한 번에 쏘면 그 계약을 통째로 안 지나간다.
   문턱(6px)을 넘겨야 드래그로 승격되므로 첫 걸음은 반드시 두 발 이상이다. */
async function aimLoop(page, t, x, step) {
  const vh = page.viewportSize().height;
  /* **화면 맨 아래는 칸이 아니다.** 하단 탭이 fixed 로 깔려 있어 거기서 손을
     떼면 `elementFromPoint` 가 nav 를 집고 드롭이 취소된다(수리 전 실측:
     자동 스크롤은 끝까지 도는데 저장만 안 됐다 — #138 README 가 적어 둔
     하네스 함정과 같은 자리다). 사람도 nav 위쪽을 겨눈다. */
  const NAV = 96;
  for (let i = 0; i < 120; i++) {
    const bb = await t.boundingBox();
    const want = bb ? bb.y + bb.height / 2 : vh / 2;
    if (want > 16 && want < vh - NAV) {
      await step(x, want);
      await page.waitForTimeout(60);
      const b2 = await t.boundingBox();
      if (b2 && Math.abs(b2.y + b2.height / 2 - want) < 3) return;
    } else {
      // 가장자리에 대고 기다린다 — 화면이 자동 스크롤로 목표를 데려온다
      await step(x, want < 0 ? 8 : vh - NAV);
      await page.waitForTimeout(60);
    }
  }
}

async function dragMouse(page, fromSel, toSel) {
  const h = page.locator(fromSel).first(), t = page.locator(toSel).first();
  await h.evaluate((el) => el.scrollIntoView({block: 'center'}));
  await page.waitForTimeout(120);
  const a = await h.boundingBox(), b = await t.boundingBox();
  const x0 = a.x + a.width / 2, y0 = a.y + a.height / 2;
  const x1 = b ? b.x + b.width / 2 : x0;
  await page.mouse.move(x0, y0);
  await page.mouse.down();
  await page.mouse.move(x0 + (x1 - x0) / 2, y0 + 8);   // 문턱 넘기기
  await page.waitForTimeout(60);
  await aimLoop(page, t, x1, (x, y) => page.mouse.move(x, y));
  await page.mouse.up();
  await page.waitForTimeout(1200);
}

/* 폰은 **진짜 터치**로 쏜다(CDP). Playwright 의 tap 은 드래그가 안 되고,
   합성 마우스로 재면 `touch-action` 계약을 통째로 못 본다. */
async function dragTouch(cdp, page, fromSel, toSel) {
  const h = page.locator(fromSel).first(), t = page.locator(toSel).first();
  await h.evaluate((el) => el.scrollIntoView({block: 'center'}));
  await page.waitForTimeout(120);
  const a = await h.boundingBox(), b = await t.boundingBox();
  const x0 = a.x + a.width / 2, y0 = a.y + a.height / 2;
  const x1 = b ? b.x + b.width / 2 : x0;
  const step = (x, y) => cdp.send('Input.dispatchTouchEvent',
    {type: 'touchMove', touchPoints: [{x, y}]});
  await cdp.send('Input.dispatchTouchEvent',
                 {type: 'touchStart', touchPoints: [{x: x0, y: y0}]});
  await step(x0 + (x1 - x0) / 2, y0 + 8);
  await page.waitForTimeout(60);
  await aimLoop(page, t, x1, step);
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  await page.waitForTimeout(1200);
}

/* **문서 꼬리(트레이)로 끌 때**의 조준(이슈 #240 D). `aimLoop` 는 목표 중심이
   `vh-96` 위로 올라오길 기다리는데, 트레이는 페이지 마지막 카드라 끝까지
   굴러도 중심이 그 선 아래 남을 수 있다(데스크톱 실측: 카드 중심 803 vs 선
   804 — 1px 차이). 사람이 하듯 아래 가장자리에 대고 끝까지 내려간 뒤 **카드의
   윗줄**(요약)을 겨눈다 — 카드 어디에 놓아도 같은 타깃이다. */
async function dragTail(page, cdp, touch, fromSel, toSel) {
  const h = page.locator(fromSel).first();
  await h.evaluate((el) => el.scrollIntoView({block: 'center'}));
  await page.waitForTimeout(120);
  const a = await h.boundingBox();
  const x0 = a.x + a.width / 2, y0 = a.y + a.height / 2;
  const step = touch
    ? (x, y) => cdp.send('Input.dispatchTouchEvent',
                         {type: 'touchMove', touchPoints: [{x, y}]})
    : (x, y) => page.mouse.move(x, y);
  if (touch) {
    await cdp.send('Input.dispatchTouchEvent',
                   {type: 'touchStart', touchPoints: [{x: x0, y: y0}]});
  } else { await page.mouse.move(x0, y0); await page.mouse.down(); }
  await step(x0 + 10, y0 + 8);                       // 문턱 넘기기
  await page.waitForTimeout(60);
  const vh = page.viewportSize().height;
  const nh = await page.evaluate(() => {
    const n = document.querySelector('nav');
    return n ? n.getBoundingClientRect().height : 0; });
  for (let i = 0; i < 80; i++) {                     // 가장자리 띠에 대고 기다린다
    await step(x0, vh - nh - 40);
    await page.waitForTimeout(50);
    if (await page.evaluate(() => Math.ceil(scrollY + innerHeight)
                                  >= document.documentElement.scrollHeight)) break;
  }
  const b = await page.locator(toSel).first().boundingBox();
  await step(b.x + b.width / 2, b.y + 20);
  await page.waitForTimeout(80);
  if (touch) {
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  } else { await page.mouse.up(); }
  await page.waitForTimeout(1200);
}

const browser = await chromium.launch();
/* 사본 콘솔 전용 하네스라 인증서 검사를 끈다 — 임시 PKI(README)로 띄운 콘솔도 손대지
   않고 잰다(#784, #780 게이트 3 에서 스크래치 예압으로 우회하던 자리). */
const _newContext = browser.newContext.bind(browser);
/* 관제소 데스크톱 창의 공장값은 탭 셸이다(이슈 #20433) — 화면 하나를 재는 하네스라 갈아타는 부트를 막는다 */
browser.newContext = async (o = {}) => {
  const c = await _newContext({ ignoreHTTPSErrors: true, ...o });
  await c.route(/\/assets\/deskboot/, (r) => r.abort());
  return c;
};
for (const dev of [
  {name: '데스크톱', tag: 'desktop',
   ctx: {viewport: {width: 1280, height: 900}}},
  {name: '폰', tag: 'phone',
   ctx: {viewport: {width: 390, height: 844}, hasTouch: true, isMobile: true,
         deviceScaleFactor: 2}},
  /* 태블릿(이슈 #285) — 561~1179px 의 **coarse** 구간을 도는 레인이 하나도
     없어서, 폭으로만 숨기던 칸 토글이 768px 터치 기기에서 15×17px 로 서던
     것을 두 레인 모두 놓쳤다(배포 스모크에서야 실측으로 잡혔다). 이 레인이
     그 구간이다 — 특히 '토글이 숨으니 트레이 드롭으로 하라'는 대체 경로
     주장을 이 폭에서 실제로 잰다(독립 리뷰 I-2). */
  {name: '태블릿', tag: 'tablet',
   ctx: {viewport: {width: 768, height: 1024}, hasTouch: true, isMobile: true}},
]) {
  /* 터치 판정은 **이름이 아니라 컨텍스트**다 — 레인이 늘 때 이름 비교를
     안 고쳐 새 터치 레인이 조용히 마우스로 도는 것을 막는다. */
  const touch = !!dev.ctx.hasTouch;
  const ctx = await browser.newContext(dev.ctx);
  const page = await ctx.newPage();
  const cdp = touch ? await ctx.newCDPSession(page) : null;
  const drag = (f, t) => touch ? dragTouch(cdp, page, f, t)
                               : dragMouse(page, f, t);
  const dragToTray = (f) => dragTail(page, cdp, touch, f, '[data-tray-drop]');
  /* **트레이 절은 주 뷰에서 돈다** — 월 뷰엔 트레이가 없다(2026-09-02 사용자
     요청: "월 뷰일 때는 마감 미지정 안 보이게"). 주 창은 이번 주 7칸뿐이라
     `iso(n)` 이 요일에 따라 창 밖으로 나간다 — **목표 칸은 계산하지 말고 화면에서
     고른다**(달력 게이트가 도달일에만 빨개지는 그 함정). */
  const openWeek = async () => {
    await page.goto(BASE + '/plan?view=week', {waitUntil: 'domcontentloaded'});
    return await page.locator('.alllane>div[data-cell]')
      .evaluateAll((els) => els.map((e) => e.dataset.cell));
  };
  let posts = [];
  page.on('dialog', d => d.accept());
  page.on('request', r => {
    if (r.method() === 'POST') posts.push(r.url() + ' ' + r.postData());
  });
  reseed();
  await page.goto(BASE + MONTH, {waitUntil: 'domcontentloaded'});
  await page.screenshot({path: `${SHOTS}/cal-${dev.tag}-00-month.png`,
                         fullPage: true});

  // 0) 그리드 골격
  const cells = await page.locator('[data-cell]').count();
  check(`[${dev.name}] 월 그리드가 완전한 주로 찬다`, cells % 7 === 0 && cells >= 28,
        `칸 ${cells}`);
  check(`[${dev.name}] 오늘 칸이 표시된다`,
        await page.locator(`.cell.today[data-cell="${iso(0)}"]`).count() === (TODAY_SHOWN ? 1 : 0),
        `off=${VOFF} · 오늘 칸 기대 ${TODAY_SHOWN ? 1 : 0}`);

  // 1) 마감(○) 이동 — 이 판의 본체
  posts = [];
  await drag(`[data-caldrag][data-url="/issues/${DUEI}/date"]`,
             `[data-cell="${iso(5)}"]`);
  check(`[${dev.name}] 마감 블록을 끌면 그 칸 날짜로 저장된다`,
        due(DUEI) === iso(5), `due=${due(DUEI)} 기대=${iso(5)}`);
  check(`[${dev.name}] 보낸 것은 절대 날짜다(delta 아님)`,
        posts.length === 1 && posts[0].includes(`date=${iso(5)}`)
        && !posts[0].includes('delta'), posts[0]);
  check(`[${dev.name}] 블록이 새 칸에 그려진다(reload 후)`,
        await page.locator(`[data-cell="${iso(5)}"] [data-url="/issues/${DUEI}/date"]`)
          .count() === 1);
  await page.screenshot({path: `${SHOTS}/cal-${dev.tag}-01-moved.png`,
                         fullPage: true});

  // 2) 약속(●) 이동 — 같은 이슈의 마감은 안 건드린다
  posts = [];
  const due0 = due(PROMI);
  await drag(`[data-caldrag][data-url="/issues/${PROMI}/date"][data-field="promised"]`,
             `[data-cell="${iso(6)}"]`);
  check(`[${dev.name}] 약속만 옮기고 마감은 그대로다`,
        promised(PROMI) === iso(6) && due(PROMI) === due0,
        `promised=${promised(PROMI)} due=${due(PROMI)}`);

  // 3) 마일스톤(◆) 이동 — 절대 갈래가 서버까지 닿는다
  posts = [];
  await drag('[data-caldrag][data-mid]', `[data-cell="${iso(7)}"]`);
  check(`[${dev.name}] 마일스톤도 칸 날짜로 저장된다`, msDue() === iso(7),
        `ms.due=${msDue()} 보냄=${posts[0]}`);

  // 4) 제자리 드롭 — 저장도 reload 도 안 한다
  posts = [];
  const before = due(DUEI);
  await drag(`[data-caldrag][data-url="/issues/${DUEI}/date"]`,
             `[data-cell="${iso(5)}"]`);
  check(`[${dev.name}] 제자리 드롭은 아무것도 안 보낸다`,
        posts.length === 0 && due(DUEI) === before, `POST ${posts.length}건`);

  // 5) 문턱 아래 탭은 링크로 산다
  await page.goto(BASE + MONTH, {waitUntil: 'domcontentloaded'});
  const tapSel = `[data-caldrag][data-url="/issues/${TAPI}/date"]`;
  await page.locator(tapSel).first().evaluate(
    (el) => el.scrollIntoView({block: 'center'}));
  const tb = await page.locator(tapSel).first().boundingBox();
  if (touch) {
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart',
      touchPoints: [{x: tb.x + tb.width / 2, y: tb.y + tb.height / 2}]});
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd',
      touchPoints: []});
  } else {
    await page.mouse.click(tb.x + tb.width / 2, tb.y + tb.height / 2);
  }
  await page.waitForTimeout(1200);
  check(`[${dev.name}] 탭하면 이슈가 열린다(드래그로 안 먹힌다)`,
        page.url().includes(`/issues/${TAPI}`), page.url());

  // 6) 창 밖(달 밖 칸)으로도 옮겨진다 — 지난달 칸은 흐릴 뿐 살아 있다
  await page.goto(BASE + MONTH, {waitUntil: 'domcontentloaded'});
  const outCell = await page.locator('.cell.out[data-cell]').first()
    .getAttribute('data-cell');
  await drag(`[data-caldrag][data-url="/issues/${DUEI}/date"]`,
             `[data-cell="${outCell}"]`);
  check(`[${dev.name}] 달 밖 칸도 드롭 대상이다`, due(DUEI) === outCell,
        `due=${due(DUEI)} 칸=${outCell}`);

  // 6b) **트레이에서 칸으로 올리기** — 이 사슬의 뿌리가 되는 요구(#130).
  //     값이 없던 이슈라 "제자리"라는 개념이 없다: 어느 칸에 놓아도 값이 생긴다.
  execFileSync('sqlite3', [DB, `UPDATE issue SET due='' WHERE id=${TAPI};`]);
  const trayCells = await openWeek();
  const upCell = trayCells[trayCells.length - 1];
  check(`[${dev.name}] 날짜 없는 이슈가 트레이에 선다`,
        await page.locator(`.caltray [data-url="/issues/${TAPI}/date"]`).count() === 1);
  posts = [];
  await drag(`.caltray [data-url="/issues/${TAPI}/date"]`,
             `[data-cell="${upCell}"]`);
  check(`[${dev.name}] 트레이에서 칸으로 올리면 그 날이 마감이 된다`,
        due(TAPI) === upCell, `due=${due(TAPI)} 기대=${upCell} 보냄=${posts[0]}`);
  /* **카드가 아니라 그 항목**을 짚는다 — 트레이엔 다른 미지정 이슈가 남아
     있는 것이 정상이라, 카드 유무로 재면 씨앗이 하나 늘 때마다 빨개진다. */
  check(`[${dev.name}] 올린 뒤엔 트레이에서 사라지고 칸에 선다`,
        await page.locator(`.caltray [data-url="/issues/${TAPI}/date"]`).count() === 0
        && await page.locator(`[data-cell="${upCell}"] [data-url="/issues/${TAPI}/date"]`)
             .count() === 1);
  await page.screenshot({path: `${SHOTS}/cal-${dev.tag}-04-tray.png`,
                         fullPage: true});

  // 6c) **취소는 저장이 아니다**(독립 리뷰 C1). 손을 떼지 않고 포인터가
  //     취소되는 경로 — 수리 전엔 마지막으로 집힌 칸이 그대로 저장됐고,
  //     트레이 칩은 원래 날짜가 없던 이슈라 없던 마감이 생겼다.
  execFileSync('sqlite3', [DB, `UPDATE issue SET due='' WHERE id=${TAPI};`]);
  const ccells = await openWeek();
  posts = [];
  {
    const h = page.locator(`.caltray [data-url="/issues/${TAPI}/date"]`).first();
    await h.evaluate((el) => el.scrollIntoView({block: 'center'}));
    const a = await h.boundingBox();
    const t = await page.locator(`[data-cell="${ccells[ccells.length - 1]}"]`)
      .first().boundingBox();
    const x0 = a.x + a.width / 2, y0 = a.y + a.height / 2;
    if (touch) {
      await cdp.send('Input.dispatchTouchEvent',
                     {type: 'touchStart', touchPoints: [{x: x0, y: y0}]});
      await cdp.send('Input.dispatchTouchEvent', {type: 'touchMove',
        touchPoints: [{x: t.x + t.width / 2, y: t.y + t.height / 2}]});
      await page.waitForTimeout(80);
      // 진짜 취소 — 손을 뗀 게 아니라 제스처를 브라우저가 가져간 것과 같다
      await cdp.send('Input.dispatchTouchEvent', {type: 'touchCancel',
                                                  touchPoints: []});
    } else {
      await page.mouse.move(x0, y0);
      await page.mouse.down();
      await page.mouse.move(t.x + t.width / 2, t.y + t.height / 2);
      await page.waitForTimeout(80);
      await page.evaluate(() => {
        const el = document.querySelector('[data-caldrag]');
        el.dispatchEvent(new PointerEvent('pointercancel',
          {bubbles: true, pointerId: 1}));
      });
      await page.mouse.up();
    }
    await page.waitForTimeout(900);
  }
  check(`[${dev.name}] 취소된 드래그는 아무것도 저장하지 않는다`,
        posts.length === 0 && due(TAPI) === '',
        `POST ${posts.length}건 due='${due(TAPI)}'`);
  check(`[${dev.name}] 취소 뒤 화면도 되돌아온다(고스트·칸 강조·FAB)`,
        await page.evaluate(() =>
          !document.querySelector('.calghost')
          && !document.querySelector('.cell.drop')
          && !document.body.classList.contains('caldragging')));

  // 6d) **달력으로 돌아온다**(독립 리뷰 I2) — 허용목록에 없으면 저장 뒤
  //     /issues 로 튄다. URL 문자열이 아니라 **실제 착지점**을 잰다.
  await page.goto(BASE + `/issues/${TAPI}?back=/plan`,
                  {waitUntil: 'domcontentloaded'});
  const landed = await page.evaluate(() => {
    const f = document.querySelector('form input[name="back"]');
    return f ? f.value : null;
  });
  check(`[${dev.name}] 이슈 상세가 달력을 복귀지로 들고 있다`,
        landed === '/plan', `back=${landed}`);

  // 6e) **블록을 트레이로 끌어 내리면 마감이 빠진다**(이슈 #240 D — 해제 경로 ②).
  //     같은 `data-url` 에 절대 날짜 대신 `clear=1` 이 간다. 트레이가 서 있도록
  //     TAPI 는 비워 둔다(트레이 카드는 비면 안 그린다).
  execFileSync('sqlite3', [DB, `UPDATE issue SET due='' WHERE id=${TAPI};`]);
  {
    const wc = await openWeek();           // 마감을 **주 창 안** 칸으로 세운다
    execFileSync('sqlite3', [DB,
      `UPDATE issue SET due='${wc[3]}' WHERE id=${DUEI};`]);
  }
  await openWeek();
  check(`[${dev.name}] 트레이는 열린 접이 카드이자 드롭 타깃이다`,
        await page.locator('details.caltray[open][data-tray-drop]').count() === 1);
  posts = [];
  await dragToTray(`[data-caldrag][data-url="/issues/${DUEI}/date"]`);
  check(`[${dev.name}] 블록을 트레이로 끌면 마감이 빠진다`, due(DUEI) === '',
        `due='${due(DUEI)}' 보냄=${posts[0]}`);
  check(`[${dev.name}] 보낸 것은 clear=1 이다(날짜가 아니다)`,
        posts.length === 1 && posts[0].includes('field=due') && posts[0].includes('clear=1')
        && !posts[0].includes('date='), posts[0]);
  check(`[${dev.name}] 뺀 뒤엔 트레이에 서고 칸에서 사라진다`,
        await page.locator(`.caltray [data-url="/issues/${DUEI}/date"]`).count() === 1
        && await page.locator(`[data-cell] [data-url="/issues/${DUEI}/date"]`).count() === 0);
  await page.screenshot({path: `${SHOTS}/cal-${dev.tag}-05-tray-clear.png`,
                         fullPage: true});

  // 6f) 트레이 칩을 트레이에 도로 놓는 것은 제자리다 — 아무것도 안 보낸다
  //     (출발값이 '' 인 칩은 트레이의 타깃이 아니다).
  posts = [];
  await dragToTray(`.caltray [data-url="/issues/${DUEI}/date"]`);
  check(`[${dev.name}] 트레이 칩을 트레이에 놓으면 아무것도 안 보낸다`,
        posts.length === 0 && due(DUEI) === '', `POST ${posts.length}건`);

  // 6g) 약속(●) 블록은 트레이의 타깃이 아니다 — 놓아도 아무것도 안 보낸다
  /* 이 절도 트레이가 필요해 주 뷰에서 돈다 — 약속·마일스톤 날짜를 **주 창 안**
     칸으로 옮겨 둔다(씨앗의 d(2)·d(3)은 요일에 따라 창 밖이다). */
  {
    const wc = await openWeek();
    execFileSync('sqlite3', [DB,
      `UPDATE issue SET promised='${wc[2]}' WHERE id=${PROMI};`
      + `UPDATE project_milestone SET due='${wc[3]}' WHERE label='이관 판';`]);
    await openWeek();
  }
  posts = [];
  const prom0 = promised(PROMI);
  await dragToTray(`[data-caldrag][data-url="/issues/${PROMI}/date"][data-field="promised"]`);
  check(`[${dev.name}] 약속 블록은 트레이에 놓아도 아무것도 안 보낸다`,
        posts.length === 0 && promised(PROMI) === prom0, `POST ${posts.length}건`);

  // 6g2) 마일스톤(◆) 블록도 트레이의 타깃이 아니다(리뷰 반영) — field=due 지만
  //      주소가 /projects/<key>/milestone/date 라 clear 를 모른다(400 → alert).
  //      놓아도 아무것도 안 보내고 날짜도 그대로다.
  posts = [];
  const ms0 = msDue();
  await dragToTray('[data-caldrag][data-mid]');
  check(`[${dev.name}] 마일스톤 블록은 트레이에 놓아도 아무것도 안 보낸다`,
        posts.length === 0 && msDue() === ms0,
        `POST ${posts.length}건 ms.due=${msDue()} 기대=${ms0}`);

  // 6h) **접힌 트레이도 드래그가 시작되면 펴진다** — 접힌 채면 드롭 타깃(.trayrow)
  //     이 없다. 펴 준 뒤엔 되돌리지 않는다(결과를 봐야 한다).
  {
    const wc = await openWeek();
    execFileSync('sqlite3', [DB,
      `UPDATE issue SET due='${wc[3]}' WHERE id=${DUEI};`]);
  }
  await openWeek();
  await page.evaluate(() => { document.querySelector('details.caltray').open = false; });
  posts = [];
  await dragToTray(`[data-caldrag][data-url="/issues/${DUEI}/date"]`);
  check(`[${dev.name}] 접힌 트레이도 드래그가 시작되면 펴져 드롭 타깃이 된다`,
        due(DUEI) === '' && posts.length === 1 && posts[0].includes('clear=1'),
        `due='${due(DUEI)}' POST ${posts.length}건`);

  // 6i) **⊘ 한 탭으로 마감이 빠진다**(해제 경로 ①) — 블록 옆 미니 폼.
  //     **터치 기기에선 폭과 무관하게 숨긴다**(이슈 #285): 칸 토글은 이벤트
  //     블록마다 하나라 44px 로 키우면 칸 높이가 통째로 불어나, 키우는 대신
  //     숨기고 해제는 트레이 드롭·상세로 보낸다. 종전엔 숨김 기준이 폭
  //     (≤560px)뿐이라 768px 태블릿이 15×17px 로 샜다 — 터치 레인 둘이
  //     그 사실을 잰다.
  execFileSync('sqlite3', [DB, `UPDATE issue SET due='${iso(5)}' WHERE id=${DUEI};`]);
  await page.goto(BASE + MONTH, {waitUntil: 'domcontentloaded'});
  const unSel = `form.evtog[action="/issues/${DUEI}/date"] button.un`;
  if (touch) {
    /* **새 페이지에서 잰다**(2026-09-02 실측). 이 레인이 길어지면서 태블릿
       페이지의 `(pointer:coarse)` 가 도중에 false 로 떨어졌다(레인 시작 true →
       6i false) — 그러면 이 행이 재는 것이 「터치에서 숨나」가 아니라
       「Chromium 이 아직 터치라고 여기나」가 된다. 같은 컨텍스트의 새 페이지는
       ctx 의 hasTouch 를 다시 받으므로 계약만 남는다. */
    const p2 = await ctx.newPage();
    await p2.goto(BASE + MONTH, {waitUntil: 'domcontentloaded'});
    check(`[${dev.name}] ⊘ 는 터치 월 칸에선 완료 토글과 함께 숨는다`,
          await p2.locator(unSel).count() === 1
          && !(await p2.locator(unSel).first().isVisible()),
          `count=${await p2.locator(unSel).count()} coarse=`
          + await p2.evaluate(() => matchMedia('(pointer:coarse)').matches));
    await p2.close();
  } else {
    const un = page.locator(unSel).first();
    await un.evaluate((el) => el.scrollIntoView({block: 'center'}));
    await un.click();
    await page.waitForTimeout(900);
    check(`[${dev.name}] ⊘ 한 탭으로 마감이 빠지고 달력으로 돌아온다`,
          due(DUEI) === '' && new URL(page.url()).pathname === '/plan',
          `due='${due(DUEI)}' url=${page.url()}`);
    /* 월 뷰엔 트레이가 없으므로(2026-09-02) 여기선 **칸에서 사라졌는지**로
       잰다 — "트레이에 선다" 는 6e 가 주 뷰에서 이미 잰다. */
    check(`[${dev.name}] ⊘ 뒤 블록은 칸에서 사라진다`,
          await page.locator(`[data-cell] [data-url="/issues/${DUEI}/date"]`)
            .count() === 0);
  }

  // 7) 주 뷰에서도 같은 계약 — 대상은 오늘 칸(이번 주 창에 늘 있다). 다음 달 화면을
  //    쓰는 날엔 reseed 가 탭 블록을 다음 달 칸에 두므로 여기서 오늘로 되돌린다(#784).
  reseed();
  execFileSync('sqlite3', [DB, `UPDATE issue SET due='${iso(0)}' WHERE id=${TAPI};`]);
  await page.goto(BASE + '/plan?view=week', {waitUntil: 'domcontentloaded'});
  const wcells = await page.locator('[data-cell]').count();
  check(`[${dev.name}] 주 뷰는 일곱 칸이다`, wcells === 7, `칸 ${wcells}`);
  const wsel = `[data-caldrag][data-url="/issues/${TAPI}/date"]`;
  if (await page.locator(wsel).count()) {
    const target = await page.locator('[data-cell]').last().getAttribute('data-cell');
    await drag(wsel, `[data-cell="${target}"]`);
    check(`[${dev.name}] 주 뷰 드래그도 절대 날짜로 저장된다`,
          due(TAPI) === target, `due=${due(TAPI)} 칸=${target}`);
  } else {
    check(`[${dev.name}] 주 뷰 드래그도 절대 날짜로 저장된다`, false,
          '이번 주 창에 대상 블록이 없다 — 씨앗을 다시 봐라');
  }
  await page.screenshot({path: `${SHOTS}/cal-${dev.tag}-02-week.png`,
                         fullPage: true});
  await ctx.close();
}

/* 폰의 두 손가락·세로 스크롤 계약(#145 가 되돌린 자리) — 에뮬레이션이라
   브라우저 기본 제스처와의 경합을 그대로 재현하진 못한다. 그래도 "블록에서
   시작한 스와이프가 페이지를 굴리지 않는다 / 빈 칸에서 시작한 스와이프는
   굴린다"는 touch-action 배치의 직접 결과라 여기서 잰다. */
{
  const ctx = await browser.newContext(
    {viewport: {width: 390, height: 700}, hasTouch: true, isMobile: true});
  const page = await ctx.newPage();
  const cdp = await ctx.newCDPSession(page);
  page.on('dialog', d => d.accept());
  reseed();
  await page.goto(BASE + MONTH, {waitUntil: 'domcontentloaded'});
  /* 스와이프 한 번의 **스크롤 변화량**을 잰다. 절대 scrollY 가 아니라 변화량인
     이유: 대상을 화면 한가운데로 올린 뒤 재야 가장자리 자동 스크롤 띠 밖에서
     시작할 수 있고(띠 안에서 시작하면 화면이 제 일을 해서 움직인다 — 그건
     `touch-action` 이 새는 것과 다른 사건이다), 그러면 출발 scrollY 가 0 이
     아니다. */
  const swipeDelta = async (loc, {inset = 0, steps = 5} = {}) => {
    await loc.evaluate((el) => el.scrollIntoView({block: 'center'}));
    await page.waitForTimeout(150);
    const y0 = await page.evaluate(() => Math.round(scrollY));
    const b = await loc.boundingBox();
    const x = b.x + b.width / 2;
    const y = inset ? b.y + b.height - inset : b.y + b.height / 2;
    await cdp.send('Input.dispatchTouchEvent',
                   {type: 'touchStart', touchPoints: [{x, y}]});
    for (let i = 1; i <= steps; i++) {
      await cdp.send('Input.dispatchTouchEvent',
        {type: 'touchMove', touchPoints: [{x, y: y - i * 24}]});
      await page.waitForTimeout(40);
    }
    const y1 = await page.evaluate(() => Math.round(scrollY));
    await cdp.send('Input.dispatchTouchEvent',
                   {type: 'touchEnd', touchPoints: []});
    await page.waitForTimeout(400);
    return y1 - y0;
  };
  const tall = await page.evaluate(() => document.body.scrollHeight > innerHeight);
  check('[폰] 달력이 한 화면보다 길다(전제)', tall);
  const onBlock = await swipeDelta(page.locator('[data-caldrag]').first());
  check('[폰] 블록에서 시작한 스와이프는 페이지를 안 굴린다(끄는 중이다)',
        onBlock === 0, `Δ=${onBlock}`);
  await page.goto(BASE + MONTH, {waitUntil: 'domcontentloaded'});
  // 칸 아래 여백 — 블록이 아닌 자리에서 시작하면 페이지는 종전대로 굴러간다.
  // **첫 주 칸**에서 시작한다(#240 D 실측): 셋째 주 칸(nth 20)을 한가운데 올리면
  // 5주짜리 달(문서 876px, 뷰포트 700)에선 그게 이미 최대 스크롤이라 위로
  // 쓸어도 굴러갈 곳이 없어 Δ=0 — touch-action 이 아니라 달의 줄 수가 판정을
  // 뒤집는다(#168 과 같은 날짜 의존). 첫 주 칸이면 scrollY 0 에서 시작한다.
  const onCell = await swipeDelta(page.locator('[data-cell]').nth(3),
                                  {inset: 6});
  check('[폰] 빈 칸에서 시작한 스와이프는 그대로 굴러간다(조상에 안 걸었다)',
        onCell > 0, `Δ=${onCell}`);

  /* 가장자리 자동 스크롤 — **오늘 칸에서 가장 먼 주로**. 블록이 페이지 스크롤을
     안 놓아 주므로, 이 길이 없으면 폰에서 화면 밖 주로는 못 옮긴다(수리 전
     실측: 손가락이 가장자리에 박힌 채 목표가 영영 안 올라왔다).
     출발은 **오늘 칸**이다 — 그리드 첫 칸을 쓰면 달 후반엔 그 칸이 과거라 이슈가
     블록이 아니라 오늘 칸의 「↷ 밀린 마감」 마커로 서고, 잡을 블록이 원리적으로
     없어 30초 타임아웃으로 죽었다(#168, 날짜 의존). 목표는 오늘이 그리드 앞쪽이면
     마지막 칸(아래로 자동 스크롤), 뒤쪽이면 첫 칸(위로) — 어느 날짜에 돌려도
     "출발이 화면 안 · 목표가 화면 밖" 을 유지한다(자동 스크롤은 양방향이다). */
  await page.goto(BASE + '/plan?view=month', {waitUntil: 'domcontentloaded'});
  execFileSync('sqlite3', [DB,
    `UPDATE issue SET due='${iso(0)}' WHERE id=${TAPI};`]);
  await page.goto(BASE + '/plan?view=month', {waitUntil: 'domcontentloaded'});
  const cellDates = await page.locator('[data-cell]').evaluateAll(
    (els) => els.map((e) => e.getAttribute('data-cell')));
  const todayIdx = cellDates.indexOf(iso(0));
  const downward = todayIdx < cellDates.length / 2;
  const farCell = downward ? cellDates[cellDates.length - 1] : cellDates[0];
  /* 전제 "목표가 화면 밖" 을 날짜와 무관하게 만든다 — 폰 높이 그대로면 달 중순엔
     여섯 줄 중 네 줄이 한 화면에 들어와 목표가 이미 보인다(2026-08-28 실측:
     오늘 idx 32/42, 화면밖=false). 이 항목만 뷰포트를 세 줄 남짓으로 낮춘다.
     360 인 이유: 폰 칸은 min-height 84 + gap 2 라 오늘이 2·3행일 때 먼 행과의
     거리가 3행(≈258px)이고, 420 이면 여유가 6px 뿐이라 CSS 가 조금만 줄어도
     그 두 주에서만 다시 빨개진다(리뷰 Minor). */
  const vp = page.viewportSize();
  await page.setViewportSize({width: vp.width, height: 360});
  await page.locator(`[data-cell="${iso(0)}"]`).first()
    .evaluate((el) => el.scrollIntoView({block: 'center'}));
  await page.waitForTimeout(120);
  const far = await page.locator(`[data-cell="${farCell}"]`).first().boundingBox();
  const offscreen = !far || far.y > 360 || far.y + far.height < 0;
  await dragTouch(cdp, page, `[data-caldrag][data-url="/issues/${TAPI}/date"]`,
                  `[data-cell="${farCell}"]`);
  check(`[폰] 화면 밖 ${downward ? '마지막' : '첫'} 주까지 자동 스크롤로 닿는다`,
        offscreen && due(TAPI) === farCell,
        `전제:목표가 화면밖=${offscreen} 오늘idx=${todayIdx}/${cellDates.length} due=${due(TAPI)} 칸=${farCell}`);
  await page.setViewportSize(vp);
  await page.screenshot({path: `${SHOTS}/cal-phone-03-autoscroll.png`,
                        fullPage: true});
  await ctx.close();
}

/* 트레이 접이(이슈 #240 D) — 칩은 TRAY_SHOW(6)건만 보이고 나머지는 미리 그린
   채 숨어 있다가 「전부 펼치기」 한 번에 펴진다. 서버 왕복 없이 클래스 하나로
   되는 일이라 브라우저에서만 잴 수 있다. 씨앗을 늘려야 하므로 맨 뒤에 둔다.
   씨앗엔 size 를 준다 — 크기 게이트(#703) 뒤로 size 없는 create 는 이슈를 안 만들어
   트레이가 비고, 아래 `details.caltray` 를 30초 기다리다 죽는다(#784 실측). */
{
  execFileSync('python3', ['-c',
    "import tracker;c=tracker.connect();"
    + "[tracker.create(c,f'접이 {i}',size='S') for i in range(8)];c.close()"],
    {env: {...process.env, WATCHDOG_TRACKER_DB: DB}});
  const ctx = await browser.newContext({viewport: {width: 1280, height: 900}});
  const page = await ctx.newPage();
  await page.goto(BASE + '/plan?view=week', {waitUntil: 'domcontentloaded'});
  const vis = () => page.locator('.caltray .ev:visible').count();
  const all = await page.locator('.caltray .ev').count();
  const total = +(await page.locator('details.caltray').getAttribute('data-tray-total'));
  check('[접이] 칩은 6건만 보이고 나머지는 그려진 채 숨어 있다',
        await vis() === 6 && all > 6 && total >= all,
        `보임 ${await vis()} / 그림 ${all} / 전체 ${total}`);
  /* 문구는 #760 감사 3회차에서 「전부 펼치기 (N건)」 → 「N건 더 보기」로 바뀌었다
     (calendar_page.py `data-tray-more`). N 은 **그린 칩 중 숨은 수**다 — 전체 수는 잘림
     문구가 따로 말한다(#760 G3-24). 씨앗이 size 없이 비어 이 절이 그 뒤로 한 번도 안
     돌아 옛 기대가 남아 있었다(#784). */
  const moreText = (await page.locator('[data-tray-more]').textContent()).trim();
  check('[접이] 「N건 더 보기」 버튼이 숨은 칩 수를 말한다',
        moreText.includes(`${all - await vis()}건 더 보기`),
        `${moreText} / 전체 ${total} · 보임 ${await vis()}`);
  await page.locator('[data-tray-more]').click();
  await page.waitForTimeout(100);
  check('[접이] 「N건 더 보기」 한 번에 그린 칩이 전부 보이고 버튼은 사라진다',
        await vis() === all && !(await page.locator('[data-tray-more]').isVisible()),
        `보임 ${await vis()} / 그림 ${all}`);
  const heightOpen = await page.evaluate(() => document.documentElement.scrollHeight);
  await page.locator('details.caltray summary').click();
  await page.waitForTimeout(100);
  const heightClosed = await page.evaluate(() => document.documentElement.scrollHeight);
  check('[접이] 요약을 탭하면 접히고 문서가 짧아진다',
        !(await page.locator('details.caltray').evaluate((d) => d.open))
        && heightClosed < heightOpen, `${heightOpen} → ${heightClosed}`);
  await page.screenshot({path: `${SHOTS}/cal-desktop-06-fold.png`, fullPage: true});
  await ctx.close();
  purgeFold();
}

/* 월 칸 줄 상한(이슈 #288) — 칸은 `CELL_SHOW` 줄까지만 보이고, 넘치면
   `CELL_SHOW-1` 줄 + 「+N건」 칩이다(2026-09-02 기준 116px/4줄). 이 절이 재는 것은 넷이다: ① 칸이 안 자란다(높이는
   레이아웃 결과라 pytest 가 원리적으로 못 본다) ② 칩 한 번에 **그 칸만** 펴진다
   ③ **접혀 있던 블록이 펴진 뒤 그대로 끌린다** — 접이가 드래그 계약에 구멍을
   내지 않는다는 것이 이 판의 유일한 위험이고, 그걸 보는 자가 이 행이다
   ④ 다시 누르면 되접힌다(칩이 되접는 손잡이도 겸한다 — 독립 리뷰 I3).

   **씨앗은 앞뒤로 거둔다.** 접이 절의 `purgeFold()` 와 같은 이유다(:48) — 중간
   단언에서 throw 하면 뒤 정리가 안 돌아 다음 실행의 칸이 14건이 되고,
   `title='상한 6'` 이 두 행을 돌려줘 selector 가 통째로 깨진다(독립 리뷰 I1). */
function purgeCap() {
  execFileSync('python3', ['-c',
    "import tracker;c=tracker.connect();"
    + "[tracker.delete(c,r[0]) for r in list(c.execute(\"SELECT id FROM issue WHERE title LIKE '상한 %'\"))];"
    + "c.commit();c.close()"],
    {env: {...process.env, WATCHDOG_TRACKER_DB: DB}});
}
{
  purgeCap();
  const capDay = iso(5);
  execFileSync('python3', ['-c',
    "import sys,tracker;c=tracker.connect();"
    + "[tracker.create(c,f'상한 {i}',due=sys.argv[1],size='S') for i in range(7)];"
    /* **둘째 밀집 칸**이 있어야 「그 칸만 펴진다」가 이빨을 가진다 — 칩이 하나뿐이면
       그 단언이 0===0 으로 공허하게 통과한다(자가 점검 실측). */
    + "[tracker.create(c,f'상한 옆 {i}',due=sys.argv[2],size='S') for i in range(5)];c.close()",
    capDay, iso(6)], {env: {...process.env, WATCHDOG_TRACKER_DB: DB}});
  const ctx = await browser.newContext({viewport: {width: 1280, height: 900}});
  try {
    const page = await ctx.newPage();
    await page.goto(BASE + MONTH, {waitUntil: 'domcontentloaded'});
    const cellSel = `[data-cell="${capDay}"]`;
    const shown = () => page.locator(`${cellSel} > .ev:visible, ${cellSel} > .evwrap:visible`)
      .count();
    const drawn = () => page.locator(`${cellSel} .ev`).count();
    const cellH = () => page.locator(cellSel).evaluate(
      (el) => Math.round(el.getBoundingClientRect().height));
    /* 비교 상대는 **같은 줄의 빈 칸**이다 — 그리드 행 높이는 행 안에서 같으므로,
       빈 칸과 높이가 같다는 것이 곧 "이 칸이 줄을 안 밀었다"는 말이다. 빈 칸이
       하나도 없으면 그 줄의 **최소 높이**로 떨어진다(전제가 없다고 빨개지지 않게). */
    const rowH = () => page.locator(cellSel).evaluate((el) => {
      const sib = [...el.parentElement.children].filter((c) => c !== el);
      const empty = sib.filter((c) => !c.querySelector('.ev'));
      const pool = empty.length ? empty : sib;
      return Math.min(...pool.map((c) => Math.round(c.getBoundingClientRect().height)));
    });
    const before = await cellH();
    /* 보이는 줄 수는 `calendar_page.CELL_SHOW - 1`(칩이 한 줄을 먹는다) —
       `CELL_SHOW` 는 칸 높이 `CELL_MIN_PX` 에서 파생되므로, 칸을 키우면 이
       숫자도 함께 움직인다(2026-09-02: 84px/3 → 116px/4). */
    check('[상한] 7건짜리 칸은 3줄 + 칩만 보인다(나머지는 그려진 채 숨는다)',
          await shown() === 3 && await drawn() === 7
          && (await page.locator(`${cellSel} .evmore .mo`).textContent()) === '+4건',
          `보임 ${await shown()} / 그림 ${await drawn()}`);
    check('[상한] 넘친 칸이 줄을 안 민다(같은 줄 빈 칸과 높이가 같다)',
          before === await rowH(), `칸 ${before}px / 이웃 ${await rowH()}px`);
    /* **끌 블록은 화면에서 고른다 — 제목으로 고르지 마라**(독립 리뷰 I2, 그 자리
       실측). '상한 6' 을 이름으로 집었더니 `more=false` 였다: `by_day` 는 종류 →
       `issue_marks` 의 seq(핀·우선순위·손순서) → 제목 순이라, 만든 순서가 곧
       화면 순서가 아니다. 접힌 쪽을 **DOM 에서** 찾아 그 id 를 되읽는다 — 정렬이
       또 바뀌어도 이 절이 재는 것(접힌 블록의 드래그)이 안 흔들린다. */
    const foldedUrl = await page.locator(cellSel).evaluate((cell) => {
      const el = [...cell.querySelectorAll('[data-caldrag]')].find(
        (e) => e.classList.contains('more')
               || (e.parentElement && e.parentElement.classList.contains('more')));
      return el ? el.dataset.url : null;
    });
    check('[상한] 접힌 쪽에 끌 수 있는 블록이 있다(이 절의 전제)', !!foldedUrl,
          `접힌 손잡이 ${foldedUrl || '없음'}`);
    const lastId = (foldedUrl || '').split('/')[2];
    const dragSel = `${cellSel} [data-caldrag][data-url="${foldedUrl}"]`;
    /* 칩은 칸 안에 있다 — 빈 칸 클릭 팝오버(#214)가 이 탭을 "빈 자리"로 읽으면
       펼 때마다 이슈 등록 창이 뜬다(`_ISSUE_JS` 의 `closest('a,button,…')` 이
       막는 자리). 막는 것과 막혔다고 믿는 것은 다르다. */
    await page.locator(`${cellSel} .evmore`).click();
    await page.waitForTimeout(100);
    check('[상한] 칩을 눌러도 이슈 등록 팝오버가 안 뜬다',
          await page.locator('#ci-pop').evaluate((e) => e.style.display) === 'none',
          `display=${await page.locator('#ci-pop').evaluate((e) => e.style.display)}`);
    const openH = await cellH();
    check('[상한] 칩 한 번에 그 칸이 펴진다',
          await shown() === 7 && openH > before, `보임 ${await shown()} / 높이 ${before} → ${openH}`);
    /* **그 칸만**이다 — 클래스가 칸이 아니라 그리드에 붙으면 한 번 눌러 온 달이
       펴진다. 같은 줄의 다른 칩 달린 칸은 접힌 채여야 한다. */
    const others = await page.locator('.calgrid.month .cell .evmore .mo:visible').count();
    check('[상한] 다른 칸은 접힌 채다(클래스는 칸에 붙는다)',
          others === await page.locator('.calgrid.month .cell .evmore').count() - 1,
          `접힌 칩 ${others}`);
    await dragMouse(page, dragSel, `[data-cell="${iso(8)}"]`);
    check('[상한] 접혀 있던 블록도 펴면 그대로 끌린다(드래그 계약에 구멍 없음)',
          due(lastId) === iso(8), `due=${due(lastId)} 칸=${iso(8)}`);
    /* 되접기(독립 리뷰 I3) — 드래그 뒤 화면이 새로 그려지므로 다시 편 뒤에 잰다.
       한 방향이면 펼친 칸이 그 줄 일곱 칸을 키운 채 새로고침 전까지 고정된다. */
    await page.goto(BASE + MONTH, {waitUntil: 'domcontentloaded'});
    const base2 = await cellH();
    await page.locator(`${cellSel} .evmore`).click();
    await page.waitForTimeout(100);
    const open2 = await cellH();
    await page.locator(`${cellSel} .evmore`).click();
    await page.waitForTimeout(100);
    check('[상한] 칩을 다시 누르면 되접히고 칸이 원래 높이로 돌아온다',
          open2 > base2 && await cellH() === base2
          && (await page.locator(`${cellSel} .evmore`).getAttribute('aria-expanded')) === 'false',
          `${base2} → ${open2} → ${await cellH()}px`);
    await page.screenshot({path: `${SHOTS}/cal-desktop-07-cellcap.png`, fullPage: true});
  } finally {
    await ctx.close();
    purgeCap();
  }
}

await browser.close();
/* **행 수를 고정한다**(독립 리뷰 Minor) — 이 하네스는 대상 블록이 상한에 숨으면
   `boundingBox()` 가 null → TypeError 로 **중간에 죽는데, 그때 FAIL 은 0 건이라
   초록으로 읽힌다**(파일 머리 주석이 스스로 경고한 실패 모드다). 죽은 하네스와
   통과한 하네스를 이 한 행이 가른다. */
const EXPECT = 98;
results.push(results.length === EXPECT);
console.log((results.length === EXPECT + 1 ? 'PASS  ' : 'FAIL  ')
  + `검사 ${EXPECT} 행이 다 돌았다  | ${results.length - 1} 행`);
const bad = results.filter(r => !r).length;
console.log(`\n== ${results.length - bad}/${results.length} 통과`);
process.exit(bad ? 1 : 0);
