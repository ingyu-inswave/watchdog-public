/* 시간 그리드 라이브 게이트(이슈 #148 단계 2, Task 13).

   pytest(tests/test_caldrag_js.py · tests/test_issue149.py)는 CALDRAG_JS 를
   문자열/호출그래프로만 잰다 — "블록이 실제 화면 좌표 어디에 놓였나",
   "읽기전용 블록이 진짜 손잡이가 없어 못 끌리나", "겹친 두 블록이 실제로
   좌우로 갈리나", "데스크톱 마우스에서 드래그 뒤 클릭이 peek 을 새지
   않는가", "터치에서 드래그 뒤 다른 블록 탭이 죽지 않는가" — 이 다섯은
   브라우저 없이는 원리적으로 못 본다. 이 하네스가 그 자리다.

   하네스 관행은 plugins/google/live/calendar-drag.mjs 와 같다: 사본 DB + 별도 포트
   콘솔 + EdgeSquare 저장소의 Playwright. 다른 점 하나 — 이 화면은 좌표
   기반(월 그리드의 날짜 칸이 아니라 분 단위 y 좌표)이라 대상 시각을 화면
   좌표로 환산하는 `yFor()` 가 핵심이다.

   **게이트가 자기 픽스처를 심는다** — 실제 달력 내용은 매일 바뀌므로
   씨앗을 여기서 직접 짓는다(브리프 지시).

   돌리는 법:
     DB=$CLAUDE_JOB_DIR/tmp/i148grid.db
     rm -f "$DB"
     WATCHDOG_TRACKER_DB=$DB python3 -c "import tracker; tracker.connect().close()"
     WATCHDOG_TRACKER_DB=$DB node plugins/google/live/calendar-grid.mjs --seed-only   # (본 파일이 자체 seed() 호출)
     OPS_SVC_PORT=8199 WATCHDOG_TRACKER_DB=$DB python3 console.py &
     CLAUDE_JOB_DIR=... node plugins/google/live/calendar-grid.mjs

   실제로는 이 파일이 시작할 때 스스로 seed() 를 돌리므로(사본 DB 가
   비어 있다고 가정), 위 python 부트스트랩 한 줄 + console 기동만 앞서
   해 두면 된다.

   **이 게이트가 잡은 결함(2026-08-24, Task 13 1라운드) — 터치 드래그가
   원리적으로 안 됐다. 지금은 수리됨(2라운드).** 첫 판에서 폰(터치)
   레인의 1~4 번이 전부 실패했다 — 값이 안 바뀌었다. 원인은
   `touch-action`: 이 저장소의 다른 모든 드래그 하네스(`plan.py` 의 마감·
   기간 마커, `ui.py` 의 정렬 손잡이, `calendar_page.py` 의 월 그리드
   항목)는 CSS 에 **정적으로** `touch-action:none` 을 거는데, `CALDRAG_JS`
   만 `begin()`(문턱 6px 를 넘긴 *뒤*, pointermove 핸들러 안)에서 JS 로
   **동적으로** 걸었다 — Chromium 컴포지터는 스크롤 여부를 touchstart
   시점의 *정적* 값으로 이미 정해 버려서 늦은 조치였다.
   **2라운드 수리**: `cal_grid.CSS` 에 `.blk[data-slot]{touch-action:none}`
   정적 규칙을 추가하고 JS 쪽 동적 대입은 지웠다(`ui.CALDRAG_JS`). 빈 슬롯
   생성('new' 모드)만은 **의도적으로 터치에서 뺐다** — `data-slotcell` 이
   그 날짜 칸 전체를 덮는 조상이라 거길 끌 수 있게 만들면 시간 그리드의
   세로 스크롤이 통째로 죽는다(월 그리드가 #145 에서 이미 밟은 조상
   함정과 같다). 그래서 빈 슬롯 생성은 마우스·펜 전용 손짓으로 남고,
   터치에서 같은 스와이프는 **스크롤로 넘어간다** — 아래 4)번이 두 레인
   에서 서로 다른 것을 잰다. 증적: `evidence/2026-08-24-cal-grid/` —
   `live.log`(1라운드 23/30)·`live-round2.log`(2라운드 30/30)·
   `live-round3.log`(3라운드 33/33) 세 로그로 진행을 남긴다. 캡처는
   회차별로 안 쌓는다 — `shots-before-fix/`(1라운드에서만 다른 두 장,
   결함이 실재했다는 증거)·`shots-after-fix/`(현재 전체 7장)만 남긴다
   (2·3라운드 캡처는 1라운드의 같은 파일과 바이트까지 동일해 중복이었다). */
import { execFileSync } from 'node:child_process';

// playwright 는 EdgeSquare e2e 의 것을 싣는다 — `PLAYWRIGHT_MJS` 로 덮는다(이슈 #1051).
const { chromium } = await import(process.env.PLAYWRIGHT_MJS
  || `${process.env.HOME}/git/EdgeSquare/tests/e2e/node_modules/playwright/index.mjs`);
// 기본 호스트는 관제소 주소(`WATCHDOG_OPS`)의 호스트, 없으면 루프백이다(이슈 #1051).
const OPS_HOST = (() => { try { return new URL(process.env.WATCHDOG_OPS).hostname; }
                          catch { return '127.0.0.1'; } })();
const BASE = process.env.I148G_BASE || `https://${OPS_HOST}:8199`;
const SHOTS = (process.env.CLAUDE_JOB_DIR || '/tmp') + '/tmp/shots';
const DB = process.env.I148G_DB
  || ((process.env.CLAUDE_JOB_DIR || '/tmp') + '/tmp/i148grid.db');
const q = (sql) => execFileSync('sqlite3', [DB, sql], {encoding: 'utf8'}).trim();

const iso = (n) => {                        // 오늘 + n 일
  const d = new Date(); d.setDate(d.getDate() + n);
  return d.toISOString().slice(0, 10);
};
const TODAY = iso(0), TOMORROW = iso(1);
const mm = (h, m) => h * 60 + m;             // 시:분 → 자정 기준 분

const results = [];
const check = (n, ok, d) => { results.push(ok);
  console.log((ok ? 'PASS  ' : 'FAIL  ') + n + (d ? '  | ' + d : '')); };

// ── DB 조회 헬퍼(사본에 직접) ────────────────────────────────────────────
const startAt = (id) => q(`SELECT start_at FROM cal_event WHERE id='${id}'`);
const endAt = (id) => q(`SELECT end_at FROM cal_event WHERE id='${id}'`);
const dirtyOf = (id) => q(`SELECT dirty FROM cal_event WHERE id='${id}'`);
const byTitle = (col, title) =>
  q(`SELECT ${col} FROM cal_event WHERE title='${title}' ORDER BY synced DESC LIMIT 1`);

// ── 씨앗 ─────────────────────────────────────────────────────────────────
// 창은 cal_grid.WORK_OPEN~WORK_CLOSE(09:00~18:00) 고정 — calendar_page 가
// open_min/close_min 을 안 넘긴다. 그래서 전부 그 안에 심는다.
//
// **각 항목은 자기 시간대를 갖는다** — 다른 항목과 겹쳐도(레이아웃만
// 영향받고 열 폭이 좁아질 뿐) 클릭은 `data-slot="<id>"` 로 항상 그 항목을
// 정확히 짚으므로 정확성엔 영향이 없다. 예외는 딱 하나, 9번(겹침) 항목 —
// 그건 "좌우로 갈리는가"를 재는 항목이라 애초에 겹치라고 심는다.
function ev(id, day, cal, title, hs, he, owned) {
  return `INSERT INTO cal_event(id,cal_id,title,start_at,end_at,allday,` +
    `location,body,category,issue_id,owned,etag,dirty,deleted,synced) ` +
    `VALUES('${id}','${cal}','${title}','${day}T${hs}:00+09:00',` +
    `'${day}T${he}:00+09:00',0,'','','',NULL,${owned},'',0,0,datetime('now'));`;
}

function seed() {
  q('DELETE FROM cal_event; DELETE FROM setting;');
  q(`INSERT INTO setting(key,value,updated) VALUES('cal.work_id','work-cal-1',datetime('now'));`);
  const W = 'work-cal-1';
  const rows = [
    // ── 데스크톱 레인(오늘, view=day&off=0) ──
    ev('grid-d1', TODAY, W, '이동 대상', '09:00', '10:00', 1),      // 1) 09→14 이동
    ev('grid-d2', TODAY, W, '리사이즈-끝', '10:00', '11:00', 1),    // 2) 아래 가장자리 +1h
    ev('grid-d3', TODAY, W, '리사이즈-시작', '11:30', '12:30', 1),  // 3) 위 가장자리 -1h
    // (13:00-14:00 은 비워 둔다 — 4) 빈 슬롯 생성 대상)
    ev('grid-d5', TODAY, W, 'ESC 대상', '15:00', '16:00', 1),       // 5) ESC 취소
    ev('grid-d6', TODAY, W, 'blur 대상', '16:30', '17:30', 1),      // 6) blur 취소
    ev('grid-d7', TODAY, W, '탭 대상', '12:00', '13:00', 1),        // 7) 탭 → peek
    ev('grid-d8', TODAY, 'primary', '남의 일정', '09:30', '10:30', 0), // 8) owned=0
    ev('grid-d9a', TODAY, W, '겹침A', '12:00', '13:00', 1),         // 9) 겹침 split
    ev('grid-d9b', TODAY, W, '겹침B', '12:30', '13:30', 1),
    ev('grid-d11', TODAY, W, '마우스 릴리즈 대상', '17:00', '18:00', 1), // 11) 마우스 레인
    // ── 폰 레인(내일, view=day&off=1) ──
    ev('grid-p1', TOMORROW, W, '이동 대상(폰)', '09:00', '10:00', 1),
    ev('grid-p2', TOMORROW, W, '리사이즈-끝(폰)', '10:00', '11:00', 1),
    ev('grid-p3', TOMORROW, W, '리사이즈-시작(폰)', '11:30', '12:30', 1),
    // (15:30-16:00 비워 둠 — 폰 4) 빈 슬롯 생성 대상)
    ev('grid-p5', TOMORROW, W, 'ESC 대상(폰)', '13:00', '14:00', 1),
    ev('grid-p12a', TOMORROW, W, '터치 드래그 대상', '16:00', '17:00', 1), // 12) 터치 레인
    ev('grid-p12b', TOMORROW, W, '다른 블록', '17:00', '18:00', 1),
  ].join('');
  q(rows);
}
seed();

// ── 좌표 헬퍼 ────────────────────────────────────────────────────────────
async function dayGeom(page) {
  return page.evaluate(() => {
    const day = document.querySelector('[data-day]');
    const sc = day.querySelector('[data-slotcell]');
    const r = day.getBoundingClientRect();
    return {top: r.top, height: r.height, open: +sc.dataset.open,
            close: +sc.dataset.close};
  });
}
async function gridGeom(page) {
  return page.evaluate(() => {
    const r = document.querySelector('[data-slotgrid]').getBoundingClientRect();
    return {top: r.top, bottom: r.bottom};
  });
}
function yFor(geom, min) {
  return geom.top + (min - geom.open) / (geom.close - geom.open) * geom.height;
}
async function dayXCenter(page) {
  return page.evaluate(() => {
    const r = document.querySelector('[data-day]').getBoundingClientRect();
    return r.x + r.width / 2;
  });
}

/* 목표 분을 화면 y 로 — **가장자리 자동 스크롤을 화면이 스스로 지게**
   기다린다(`plugins/google/live/calendar-drag.mjs` 의 aimLoop 와 같은 이유: 목표가
   그리드 상자 밖이면 가장자리에 대고 기다린다). 이 화면의 하루 09~18시
   그리드는 대개 한 화면에 들어오지만, 폰 폭에서 안 들어올 수 있어 필요하다. */
async function aimToMinute(page, moveFn, targetMin, x) {
  for (let i = 0; i < 60; i++) {
    const dg = await dayGeom(page);
    const want = yFor(dg, targetMin);
    const gg = await gridGeom(page);
    if (want > gg.top + 20 && want < gg.bottom - 20) {
      await moveFn(x, want);
      return want;
    }
    await moveFn(x, want < gg.top ? gg.top + 10 : gg.bottom - 10);
  }
  throw new Error('aimToMinute: 목표에 못 닿았다');
}

async function pressBlock(page, sel) {
  const blk = page.locator(sel).first();
  await blk.evaluate((el) => el.scrollIntoView({block: 'center'}));
  await page.waitForTimeout(100);
  const b = await blk.boundingBox();
  return {x: b.x + b.width / 2, y: b.y + b.height / 2};
}
async function pressHandle(page, slotSel, edge) {
  const hnd = page.locator(`${slotSel} .hnd[data-edge="${edge}"]`).first();
  await hnd.evaluate((el) => el.scrollIntoView({block: 'center'}));
  await page.waitForTimeout(100);
  const b = await hnd.boundingBox();
  return {x: b.x + b.width / 2, y: b.y + b.height / 2};
}

async function mouseDragToMinute(page, pt, targetMin) {
  await page.mouse.move(pt.x, pt.y);
  await page.mouse.down();
  await page.mouse.move(pt.x, pt.y + 8);            // 문턱(6px) 넘기기
  await page.waitForTimeout(60);
  await aimToMinute(page, (x, y) => page.mouse.move(x, y), targetMin, pt.x);
  await page.waitForTimeout(60);
  await page.mouse.up();
  await page.waitForTimeout(900);
  await page.waitForLoadState('domcontentloaded').catch(() => {});
}
/* **하네스 함정**(Playwright/CDP 모바일 에뮬레이션, 이 화면 자체의 결함이
   아니다) — `hasTouch+isMobile` 로 스크롤이 필요한 만큼 긴 화면을 열면
   `visualViewport.offsetTop` 이 0 이 아니게 뜬다(주소창을 숨기는 실제 폰
   동작의 헤드리스 재현). **히트테스트는 우리가 보낸 좌표 그대로 맞는다**
   (`touchstart` 의 e.target 은 정확히 손잡이/블록을 짚는다) — 그런데 그
   뒤에 오는 이벤트들의 `e.clientY` 는 **보낸 좌표 + offsetTop** 로 보고된다
   (실측: offsetTop=22px 일 때 8px짜리 리사이즈 손잡이를 겨눈 aim 좌표가
   앱 안에서는 22px 아래로 읽혀 30분 슬롯 하나만큼 밀렸다 — 이동은 우연히
   반올림 경계를 안 넘어 안 드러났을 뿐 같은 어긋남을 안고 있었다). 그래서
   **처음 touchstart 만 보낸 좌표 그대로**(손잡이를 정확히 짚어야 한다) 두고,
   **그 뒤 touchmove 는 전부 `offsetTop` 만큼 빼서** 보낸다 — 앱이 읽을
   `clientY` 가 우리가 겨눈 시각과 맞아떨어지게. */
async function touchDragToMinute(cdp, page, pt, targetMin) {
  const off = await page.evaluate(() => window.visualViewport.offsetTop);
  await cdp.send('Input.dispatchTouchEvent',
                 {type: 'touchStart', touchPoints: [{x: pt.x, y: pt.y}]});
  await cdp.send('Input.dispatchTouchEvent',
    {type: 'touchMove', touchPoints: [{x: pt.x, y: pt.y + 8 - off}]});
  await page.waitForTimeout(60);
  await aimToMinute(page, (x, y) => cdp.send('Input.dispatchTouchEvent',
    {type: 'touchMove', touchPoints: [{x, y: y - off}]}), targetMin, pt.x);
  await page.waitForTimeout(60);
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  await page.waitForTimeout(900);
  await page.waitForLoadState('domcontentloaded').catch(() => {});
}

// ── 1~9 · 11(데스크톱 마우스 레인) ────────────────────────────────────────
async function runCore(page, tag, dayIso, ids, {touch, cdp} = {}) {
  const drag = touch
    ? (pt, min) => touchDragToMinute(cdp, page, pt, min)
    : (pt, min) => mouseDragToMinute(page, pt, min);

  await page.goto(BASE + `/plan?view=day&off=${dayIso === TODAY ? 0 : 1}`,
                  {waitUntil: 'domcontentloaded'});
  check(`[${tag}] 시간 그리드가 뜬다`,
        await page.locator('[data-slotgrid]').count() === 1);
  check(`[${tag}] 일 뷰는 칸이 하나다`,
        await page.locator('[data-day]').count() === 1);
  await page.screenshot({path: `${SHOTS}/grid-${tag}-00.png`, fullPage: true});

  // 1) 09→14 이동 — 길이는 유지된다
  {
    const pt = await pressBlock(page, `[data-slot="${ids.move}"]`);
    await drag(pt, mm(14, 0));
    check(`[${tag}] 09→14시로 끌면 start 가 14:00 이 된다`,
          startAt(ids.move).includes('T14:00:00'), startAt(ids.move));
    check(`[${tag}] dirty=1 이 된다`, dirtyOf(ids.move) === '1');
    check(`[${tag}] 길이(1시간)는 유지된다`,
          endAt(ids.move).includes('T15:00:00'), endAt(ids.move));
  }
  await page.screenshot({path: `${SHOTS}/grid-${tag}-01-moved.png`, fullPage: true});

  // 2) 아래 가장자리 — end 만 바뀐다
  {
    const s0 = startAt(ids.resizeEnd);
    const pt = await pressHandle(page, `[data-slot="${ids.resizeEnd}"]`, 'e');
    await drag(pt, mm(12, 0));
    check(`[${tag}] 아래 가장자리를 끌면 end 만 바뀐다`,
          endAt(ids.resizeEnd).includes('T12:00:00') && startAt(ids.resizeEnd) === s0,
          `start=${startAt(ids.resizeEnd)} end=${endAt(ids.resizeEnd)}`);
  }

  // 3) 위 가장자리 — start 만 바뀐다
  {
    const e0 = endAt(ids.resizeStart);
    const pt = await pressHandle(page, `[data-slot="${ids.resizeStart}"]`, 's');
    await drag(pt, mm(10, 30));
    check(`[${tag}] 위 가장자리를 끌면 start 만 바뀐다`,
          startAt(ids.resizeStart).includes('T10:30:00') && endAt(ids.resizeStart) === e0,
          `start=${startAt(ids.resizeStart)} end=${endAt(ids.resizeStart)}`);
  }

  // 4) 빈 슬롯 — **레인마다 계약이 다르다**(#148 Task 13 2라운드 수리).
  //    `data-slotcell` 은 그 날짜 칸 전체를 덮는 조상이라, 터치에서도 끌 수
  //    있게 만들려면 조상에 touch-action:none 을 걸어야 하는데 그러면 시간
  //    그리드의 세로 스크롤이 죽는다(#145 조상 함정). 그래서 CALDRAG_JS 는
  //    이 손짓을 터치에서 아예 시작하지 않는다 — 마우스·펜: 새 일정이
  //    생긴다 / 터치: 아무것도 안 만들고 페이지가 스크롤로 넘어간다. 한
  //    시나리오를 두 갈래로 재지 않으면 터치 쪽 회귀(조상에 다시 건다)가
  //    "빈 슬롯 생성이 되네" 로 오독되어 초록으로 샌다.
  {
    const beforeIds = new Set(q(`SELECT id FROM cal_event WHERE id LIKE 'local:%'`)
      .split('\n').filter(Boolean));
    const before = beforeIds.size;
    const dg = await dayGeom(page);
    const x = await dayXCenter(page);
    const y0 = yFor(dg, mm(ids.newSlotH, ids.newSlotM));
    if (touch) {
      // **스크롤에 넘어가는지**를 잰다 — 생성이 아니라 스크롤이 계약이다.
      const tall = await page.evaluate(() => document.body.scrollHeight > innerHeight + 4);
      const y0scroll = await page.evaluate(() => Math.round(scrollY));
      await cdp.send('Input.dispatchTouchEvent',
                     {type: 'touchStart', touchPoints: [{x, y: y0}]});
      await page.waitForTimeout(60);
      // 손가락을 위로 끌면(스크롤 표준 방향) 페이지는 아래로 넘어간다 —
      // calendar-drag.mjs 의 swipeDelta 와 같은 방향 규약.
      for (let i = 1; i <= 6; i++) {
        await cdp.send('Input.dispatchTouchEvent',
          {type: 'touchMove', touchPoints: [{x, y: y0 - i * 20}]});
        await page.waitForTimeout(40);
      }
      await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
      await page.waitForTimeout(400);
      const y1scroll = await page.evaluate(() => Math.round(scrollY));
      const afterIds = q(`SELECT id FROM cal_event WHERE id LIKE 'local:%'`)
        .split('\n').filter(Boolean);
      const newIds = afterIds.filter((id) => !beforeIds.has(id));
      check(`[${tag}] 빈 슬롯 스와이프는 아무 일정도 안 만든다(마우스·펜 전용 손짓)`,
            newIds.length === 0, `before=${before} after=${afterIds.length} new=${newIds.length}`);
      check(`[${tag}] 대신 페이지가 스크롤로 넘어간다`,
            tall && (y1scroll - y0scroll) > 0,
            `전제:스크롤여지=${tall} ΔscrollY=${y1scroll - y0scroll}`);
    } else {
      await page.mouse.move(x, y0);
      await page.mouse.down();
      await page.mouse.move(x, y0 + 8);
      await page.waitForTimeout(60);
      await aimToMinute(page, (xx, yy) => page.mouse.move(xx, yy),
                        mm(ids.newSlotH, ids.newSlotM) + 30, x);
      await page.waitForTimeout(60);
      await page.mouse.up();
      await page.waitForTimeout(900);
      await page.waitForLoadState('domcontentloaded').catch(() => {});
      const afterIds = q(`SELECT id FROM cal_event WHERE id LIKE 'local:%'`)
        .split('\n').filter(Boolean);
      const newIds = afterIds.filter((id) => !beforeIds.has(id));
      check(`[${tag}] 빈 슬롯을 끌면 local: 행이 하나 생긴다`,
            newIds.length === 1, `before=${before} after=${afterIds.length} new=${newIds.length}`);
      // **새로 생긴 행 자체를 짚는다** — 개수만 보면 이전 레인(데스크톱)이
      // 이미 만들어 둔 local: 행이 남아 있을 때 "owned=1" 이 그 옛 행을
      // 재고 통과해 버려, 이번 시도가 진짜 아무것도 못 만들었어도 초록으로
      // 읽힌다.
      const owned = newIds.length === 1
        ? q(`SELECT owned FROM cal_event WHERE id='${newIds[0]}'`) : '(없음)';
      check(`[${tag}] 새 로컬 행은 owned=1 이다`, owned === '1', `owned=${owned}`);
    }
  }
  await page.screenshot({path: `${SHOTS}/grid-${tag}-02-newslot.png`, fullPage: true});

  // 5) ESC 취소 — **살아있는 드래그를 취소한 것인지부터 직접 잰다**(관제소
  //    2라운드 리뷰 — "아무것도 안 바뀐다"만으로는 "ESC 가 취소했다"와
  //    "애초에 아무 드래그도 없었다"를 못 가른다. touch-action:none 이
  //    정적으로 걸린 지금은 그럴 리가 없다는 *추론*이 근거였는데, 이
  //    CSS 가 나중에 다시 흐트러지면 이 항목은 "허공에 대고 ESC 를 누르고
  //    통과"로 조용히 퇴화한다. 그래서 Escape 를 누르기 **직전** `.dragging`
  //    클래스로 살아있음을 직접 확인한다.
  {
    const before = [startAt(ids.esc), endAt(ids.esc)].join('|');
    const pt = await pressBlock(page, `[data-slot="${ids.esc}"]`);
    if (touch) {
      await cdp.send('Input.dispatchTouchEvent',
                     {type: 'touchStart', touchPoints: [{x: pt.x, y: pt.y}]});
      await cdp.send('Input.dispatchTouchEvent',
        {type: 'touchMove', touchPoints: [{x: pt.x, y: pt.y + 80}]});
    } else {
      await page.mouse.move(pt.x, pt.y);
      await page.mouse.down();
      await page.mouse.move(pt.x, pt.y + 80);
    }
    await page.waitForTimeout(80);
    const live = await page.locator(`[data-slot="${ids.esc}"].dragging`).count() === 1;
    check(`[${tag}] ESC 를 누르기 전 드래그가 실제로 살아있다(.dragging)`, live);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(200);
    if (touch) {
      await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
    } else {
      await page.mouse.up();
    }
    await page.waitForTimeout(500);
    const after = [startAt(ids.esc), endAt(ids.esc)].join('|');
    check(`[${tag}] 끄는 도중 ESC 는 아무것도 안 바꾼다`, before === after,
          `${before} vs ${after}`);
  }
}

// ── 데스크톱 전용: 6·7·8·9·11 ──────────────────────────────────────────
async function runDesktopOnly(page) {
  // 6) blur(창 밖으로) 뒤 focus(돌아옴) — 아무 값도 안 바뀐다
  {
    const before = [startAt('grid-d6'), endAt('grid-d6')].join('|');
    const pt = await pressBlock(page, '[data-slot="grid-d6"]');
    await page.mouse.move(pt.x, pt.y);
    await page.mouse.down();
    await page.mouse.move(pt.x, pt.y + 80);
    await page.waitForTimeout(80);
    await page.evaluate(() => window.dispatchEvent(new Event('blur')));
    await page.waitForTimeout(200);
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await page.mouse.up();
    await page.waitForTimeout(500);
    const after = [startAt('grid-d6'), endAt('grid-d6')].join('|');
    check('[데스크톱] 창 밖으로 나갔다 돌아와도 아무것도 안 바뀐다',
          before === after, `${before} vs ${after}`);
  }

  // 7) 탭 — peek 이 뜨고 값은 안 바뀐다
  {
    const before = [startAt('grid-d7'), endAt('grid-d7')].join('|');
    const blk = page.locator('[data-slot="grid-d7"]').first();
    await blk.evaluate((el) => el.scrollIntoView({block: 'center'}));
    const b = await blk.boundingBox();
    await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
    await page.waitForTimeout(300);
    check('[데스크톱] 블록을 탭하면 peek 이 뜬다',
          await page.locator('.peek').count() === 1);
    // **탭한 그 일정을 보여주는지**도 짚는다(관제소 2라운드 리뷰, 선택
    // 항목) — 화면에 일정이 하나뿐이면 이 검사가 없어도 위험은 낮지만,
    // 한 줄로 되는 확인이라 넣는다.
    check('[데스크톱] peek 은 탭한 그 일정(제목)을 보여준다',
          (await page.locator('.peek b').textContent()) === '탭 대상');
    const after = [startAt('grid-d7'), endAt('grid-d7')].join('|');
    check('[데스크톱] 탭은 값을 안 바꾼다', before === after);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(150);
  }

  // 8) owned=0 — data-slot 자체가 없다 · 손잡이가 없다 · 끌어도 안 움직인다
  {
    check('[데스크톱] 남의 일정엔 data-slot 이 없다(끌 근거 자체가 없다)',
          await page.locator('[data-slot="grid-d8"]').count() === 0);
    const hndCount = await page.evaluate(() =>
      document.querySelectorAll('.blk.ro .hnd').length);
    check('[데스크톱] 읽기전용 블록엔 손잡이가 없다', hndCount === 0,
          `hnd=${hndCount}`);
    const before = byTitle('start_at', '남의 일정');
    const el = page.locator('.blk.ro').first();
    const bx = await el.boundingBox();
    let posted = false;
    const onReq = (r) => { if (r.method() === 'POST') posted = true; };
    page.on('request', onReq);
    await page.mouse.move(bx.x + bx.width / 2, bx.y + bx.height / 2);
    await page.mouse.down();
    await page.mouse.move(bx.x + bx.width / 2, bx.y + bx.height / 2 + 80);
    await page.waitForTimeout(150);
    await page.mouse.up();
    await page.waitForTimeout(400);
    page.off('request', onReq);
    const after = byTitle('start_at', '남의 일정');
    check('[데스크톱] 남의 일정은 끌어도 안 움직인다(POST 도 없다)',
          before === after && !posted, `before=${before} after=${after} posted=${posted}`);
  }

  // 9) 겹친 두 블록 — 둘 다 보이고, 좌우로 갈린다(x 가 안 겹친다)
  {
    const a = page.locator('[data-slot="grid-d9a"]').first();
    const b = page.locator('[data-slot="grid-d9b"]').first();
    check('[데스크톱] 겹친 두 블록이 둘 다 존재한다',
          await a.count() === 1 && await b.count() === 1);
    const ba = await a.boundingBox(), bb = await b.boundingBox();
    const noOverlapX = ba.x + ba.width <= bb.x + 1 || bb.x + bb.width <= ba.x + 1;
    check('[데스크톱] 겹친 두 블록은 좌우로 갈려 겹치지 않는다', noOverlapX,
          `a=[${ba.x},${ba.x + ba.width}] b=[${bb.x},${bb.x + bb.width}]`);
  }
  await page.screenshot({path: `${SHOTS}/grid-desktop-03-overlap.png`, fullPage: true});

  // 11) **마우스 레인 전용 버그**(#148 독립 리뷰가 닫은 자리) — 실제로 끌었다
  //     놓은 자리 위라도, 데스크톱은 mouseup 뒤 합성 click 이 뒤따라서
  //     PEEK_JS 가 그 click 을 "탭"으로 오인해 peek 을 새로 연다. 고침은
  //     drop() 의 swallowNextClick() — 문자열 그물(test_issue149.py)은 그
  //     함수가 있는지만 보지, 실제로 peek 이 안 뜨는지는 못 본다.
  //
  //     **/calendar/event/move 를 일부러 막는다** — 정상 저장이 성공하면
  //     save() 가 location.reload() 를 불러 문서를 통째로 새로 그리고,
  //     그러면 peek 유무 판정이 "리로드 전에 열렸었는가"가 아니라 "리로드
  //     후 새 문서에 아무 것도 안 열려 있다"는 자명한 사실만 재게 된다
  //     (게이트가 자기 발등을 찍는 레이스). fetch 를 중단시켜 리로드
  //     자체가 안 일어나게 고정한 채로 재야 이 판정이 의미가 있다.
  {
    await page.route('**/calendar/event/move', (route) => route.abort());
    try {
      const pt = await pressBlock(page, '[data-slot="grid-d11"]');
      await page.mouse.move(pt.x, pt.y);
      await page.mouse.down();
      await page.mouse.move(pt.x, pt.y + 8);          // 문턱 넘기기 → live
      await page.waitForTimeout(60);
      await page.mouse.move(pt.x, pt.y + 16);
      await page.waitForTimeout(60);
      await page.mouse.move(pt.x, pt.y);               // 그 자리 위로 되돌아온다
      await page.waitForTimeout(60);
      await page.mouse.up();                           // 놓는다 — 그 자리 위
      await page.waitForTimeout(300);
      check('[데스크톱] 드래그 뒤 그 자리에 놓아도 peek 은 안 뜬다(합성 클릭 삼킴)',
            await page.locator('.peek').count() === 0);
    } finally {
      await page.unroute('**/calendar/event/move');
    }
  }
  await page.goto(BASE + '/plan?view=day&off=0', {waitUntil: 'domcontentloaded'});
}

// ── 폰(터치) 전용: 12 ──────────────────────────────────────────────────
async function runTouchOnly(page, cdp) {
  // 12) **터치 레인 전용 회귀**(#148 이 시도한 첫 판이 만든 자리) — 11번을
  //     고친 첫 시도는 pointerType 을 안 가리고 무조건 swallowNextClick() 을
  //     걸어, 터치에서 드래그를 하나 끝낸 뒤 **다른** 블록을 탭해도 peek 이
  //     안 열렸다(합성 클릭이 없는 터치까지 다음 클릭을 통째로 삼켰다).
  //     지금 배선은 `if(e.pointerType!=='touch')swallowNextClick()` 로
  //     되어 있어야 한다 — 11번과 정반대 방향으로 실패하므로 두 레인을
  //     같이 안 돌리면 한쪽이 깨져도 초록으로 읽힌다.
  await page.route('**/calendar/event/move', (route) => route.abort());
  try {
    const pt = await pressBlock(page, '[data-slot="grid-p12a"]');
    await cdp.send('Input.dispatchTouchEvent',
                   {type: 'touchStart', touchPoints: [{x: pt.x, y: pt.y}]});
    await cdp.send('Input.dispatchTouchEvent',
      {type: 'touchMove', touchPoints: [{x: pt.x, y: pt.y + 40}]});
    await page.waitForTimeout(80);
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
    await page.waitForTimeout(150);
    // 곧바로 **다른** 블록을 탭한다
    const blk2 = page.locator('[data-slot="grid-p12b"]').first();
    await blk2.evaluate((el) => el.scrollIntoView({block: 'center'}));
    const b2 = await blk2.boundingBox();
    await cdp.send('Input.dispatchTouchEvent',
      {type: 'touchStart', touchPoints: [{x: b2.x + b2.width / 2, y: b2.y + b2.height / 2}]});
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
    await page.waitForTimeout(300);
    check('[폰] 터치 드래그 직후 다른 블록 탭은 peek 이 뜬다',
          await page.locator('.peek').count() === 1);
  } finally {
    await page.unroute('**/calendar/event/move');
  }
}

const browser = await chromium.launch();

// ── 데스크톱 레인 ──
{
  const ctx = await browser.newContext({viewport: {width: 1280, height: 900}});
  /* 관제소 데스크톱 창의 공장값은 탭 셸이다(이슈 #20433) — 화면 하나를 재는 하네스라 갈아타는 부트를 막는다 */
  await ctx.route(/\/assets\/deskboot/, (r) => r.abort());
  const page = await ctx.newPage();
  page.on('dialog', (d) => d.accept());
  await runCore(page, 'desktop', TODAY, {
    move: 'grid-d1', resizeEnd: 'grid-d2', resizeStart: 'grid-d3',
    newSlotH: 13, newSlotM: 0, esc: 'grid-d5',
  });
  await runDesktopOnly(page);
  await ctx.close();
}

// ── 폰 레인(터치) ──
{
  const ctx = await browser.newContext(
    {viewport: {width: 390, height: 844}, hasTouch: true, isMobile: true,
     deviceScaleFactor: 2});
  const page = await ctx.newPage();
  const cdp = await ctx.newCDPSession(page);
  page.on('dialog', (d) => d.accept());
  await runCore(page, 'phone', TOMORROW, {
    move: 'grid-p1', resizeEnd: 'grid-p2', resizeStart: 'grid-p3',
    newSlotH: 15, newSlotM: 30, esc: 'grid-p5',
  }, {touch: true, cdp});
  await runTouchOnly(page, cdp);
  await ctx.close();
}

await browser.close();
const bad = results.filter((r) => !r).length;
console.log(`\n== ${results.length - bad}/${results.length} 통과`);
process.exit(bad ? 1 : 0);
