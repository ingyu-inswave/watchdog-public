/* 달력 세 뷰의 가로 넘침 게이트(이슈 169번).

   pytest 는 이 저장소의 CSS 를 **문자열로만** 잰다. "칸이 내용에 밀려 화면을
   넘기나"는 브라우저 없이는 원리적으로 못 본다 — 그리드 트랙의 자동 최소값도,
   컨테이너 쿼리 문턱도 전부 레이아웃 결과다.

   **이 게이트가 메우는 사각은 뷰가 쿼리 파라미터라는 사실이다.** #167 의 경로
   훑기는 `/calendar` 만 열었고, `?view=week` 는 19경로 목록에 없어 통째로 안
   잡혔다. 실제로 그 사이 주 뷰는 폰에서 문서 폭이 화면의 3.3배였다.

   돌리는 법(다른 하네스와 같은 골격 — 사본 DB + 별도 포트):
     DB=$CLAUDE_JOB_DIR/tmp/i169.db
     rm -f "$DB"
     WATCHDOG_TRACKER_DB=$DB python3 - <<'PY'
     import datetime, tracker
     c = tracker.connect(); t = datetime.date.today()
     d = lambda n: (t + datetime.timedelta(days=n)).isoformat()
     # 긴 제목이 이 결함의 방아쇠다 — 씨앗에 반드시 하나 넣는다
     tracker.create(c, "종일 줄을 미는 아주 긴 제목 — 커스터마이징 키트를 "
                       "Claude 가 직접 운전해 화면·API 개발을 완주한다", due=d(0), size="S")
     tracker.create(c, "짧은 것", due=d(1), size="S")
     tracker.create(c, "calendar-drag-하네스-공백없는긴토막-abcdefghijklmnop", due=d(2), size="S")
     c.close()
     PY
     OPS_SVC_HOST=127.0.0.1 OPS_SVC_PORT=8197 WATCHDOG_TRACKER_DB=$DB python3 console.py &
     CLAUDE_JOB_DIR=/tmp node plugins/google/live/calendar-width.mjs                          */
import { readFileSync } from 'node:fs';

// playwright 는 EdgeSquare e2e 의 것을 싣는다 — `PLAYWRIGHT_MJS` 로 덮는다(이슈 #1051).
const { chromium } = await import(process.env.PLAYWRIGHT_MJS
  || `${process.env.HOME}/git/EdgeSquare/tests/e2e/node_modules/playwright/index.mjs`);
// 기본 호스트는 관제소 주소(`WATCHDOG_OPS`)의 호스트, 없으면 루프백이다(이슈 #1051).
const OPS_HOST = (() => { try { return new URL(process.env.WATCHDOG_OPS).hostname; }
                          catch { return '127.0.0.1'; } })();
const BASE = process.env.I169_BASE || `https://${OPS_HOST}:8197`;
/* 높이 축(이슈 #240 D)의 기준선 — 변경 전 코드가 도는 콘솔에서 잰 폰 390 월 뷰
   문서 높이. 숫자를 여기 박지 않고 증적을 읽는다(측정 상자·데이터 지문이 그
   파일에 함께 있다). */
const BASELINE = JSON.parse(readFileSync(new URL(
  '../../../evidence/2026-09-02-cal-tray/baseline.json', import.meta.url), 'utf8'))
  .lanes['width-harness'];
/* 문턱 양옆을 반드시 함께 든다. 칸 폭은 뷰포트와 **단조가 아니다** — 1599 에서
   129px 이던 칸이 1600 에서 미니달력(14rem)이 켜지며 93px 로 떨어진다. 한쪽만
   재면 그 낙차가 안 보인다(#167 의 `.calshell` 문턱이 같은 자리다). */
/* 칸 기본 높이 — **서버가 정본이다**(`calendar_page.CELL_MIN_PX`). 여기 숫자를
   따로 박으면 상수를 올릴 때 이 게이트만 옛 값을 붙들어 거짓 빨강을 낸다. */
const CELL_MIN = +(await (await fetch(BASE + '/calendar?view=month')).text())
  .match(/min-height:calc\(var\(--cz,1\)\*(\d+)px\)/)[1];
const WIDTHS = [390, 560, 700, 768, 1023, 1180, 1279, 1280, 1399, 1400,
                1599, 1600, 1699, 1920, 2560];
/* 월도 명시한다 — 빈 `view=` 는 설정 `cal.view`(마지막 뷰)로 열리므로, 라이브
   DB 사본(주 뷰를 쓰는 사람)에 붙이면 '월' 행이 주 뷰를 잰다. `remember=1`
   이 없어 저장은 안 한다. */
const VIEWS = [['월', '?view=month'], ['주', '?view=week'], ['일', '?view=day']];

const results = [];
const check = (n, ok, d) => { results.push(ok);
  console.log((ok ? 'PASS  ' : 'FAIL  ') + n + (d ? '  | ' + d : '')); };
/* 문턱 ±1px 은 재지 않는다. 컨테이너 쿼리가 보는 값과 우리가 재는 값이 같은
   상자여도 브라우저가 어디서 반올림하는지는 계약이 아니다 — 실측으로 안쪽
   70.8px 짜리 칸이 `max-width:70.99px` 에 안 걸렸다. 그 한 폭을 억지로 맞추면
   그물이 브라우저 반올림을 단언하게 되고, 정작 잡아야 할 '문턱이 통째로
   뒤집힌' 회귀는 그대로 통과한다. 건너뛴 것은 **건너뛰었다고 찍는다**. */
const near = (v, t) => Math.abs(v - t) <= 1;
const skipped = [];
const checkT = (n, v, t, got, d) => {
  if (near(v, t)) { skipped.push(n); console.log('SKIP  ' + n + '  | ' + d
    + ` (문턱 ${t}±1 구간)`); return; }
  check(n, got === (v >= t), d);
};

const browser = await chromium.launch();
for (const w of WIDTHS) {
  const ctx = await browser.newContext({ viewport: { width: w, height: 1000 } });
  const page = await ctx.newPage();
  for (const [label, q] of VIEWS) {
    await page.goto(BASE + '/calendar' + q, { waitUntil: 'networkidle' });
    await page.waitForTimeout(150);
    const m = await page.evaluate(() => {
      const de = document.documentElement;
      const lane = document.querySelector('.alllane');
      const cells = lane ? [...lane.children]
        .map(c => +c.getBoundingClientRect().width.toFixed(1)) : [];
      /* 컨테이너 쿼리는 **content box** 를 잰다(`container-type:inline-size`
         기본값). 칸에 `padding:.1rem` 이 있어 테두리 상자와 3.2px 어긋나므로,
         문턱 판정은 CSS 와 같은 상자로 해야 한다 — 안 맞추면 문턱 바로 위
         한두 폭에서만 빨개지는 유령 실패가 난다(실측 100.8px). */
      const inner = lane && lane.firstElementChild
        ? +(lane.firstElementChild.clientWidth
            - parseFloat(getComputedStyle(lane.firstElementChild).paddingLeft)
            - parseFloat(getComputedStyle(lane.firstElementChild).paddingRight)
           ).toFixed(1) : null;
      const ev = lane && lane.querySelector('.ev');
      const t = lane && lane.querySelector('.ev .t');
      const head = [...document.querySelectorAll('.tdhead b')]
        .map(b => Math.round(b.getBoundingClientRect().left));
      const day = [...document.querySelectorAll('.tday')]
        .map(b => Math.round(b.getBoundingClientRect().left));
      /* 셸·본판·트레이 폭도 함께 낸다 — 넘침 한 줄만으로는 **깨진 페이지가
         초록으로 지나간다**(`scrollWidth - clientWidth` 는 500 응답에도 0 이고
         `goto` 는 안 던진다). 이슈 #172 리뷰 I2·I3. */
      const box = s => { const e = document.querySelector(s);
        return e ? Math.round(e.getBoundingClientRect().width) : null; };
      const trayEl = document.querySelector('details.caltray');
      return {
        over: de.scrollWidth - de.clientWidth,
        height: de.scrollHeight,
        blocks: document.querySelectorAll('.calmain .ev').length,
        monthCells: [...document.querySelectorAll('.calgrid.month .cell')]
          .map(c => Math.round(c.getBoundingClientRect().height)),
        trayTotal: trayEl ? +trayEl.getAttribute('data-tray-total') : 0,
        shell: box('.calshell'), main: box('.calmain'), tray: box('.caltray'),
        cells, spread: cells.length ? Math.max(...cells) - Math.min(...cells) : 0,
        inner,
        wrap: ev ? getComputedStyle(ev).whiteSpace : null,
        tShown: t ? getComputedStyle(t).display !== 'none' : null,
        head, day,
      };
    });
    /* **기준선은 0 이다.** 한동안 '월 뷰 대비'로 재던 자리다 — 세 뷰 공통의
       선재 결함(`.calmain` 이 트랙보다 넓다)이 남아 있어 절대 문턱을 박으면
       그물이 그 달에 담긴 제목 길이에 따라 빨개졌다 파래졌다 했다(같은 날
       실측으로 25px → 104px). **이슈 172번이 그 뿌리를 닫아 되돌렸다** —
       `.calshell` 의 트랙이 `1fr`(=`minmax(auto,1fr)`)이라 트레이 칩의
       min-content 가 트랙 하한이 되고 `.calmain` 이 거기 늘어나던 자리였고,
       `minmax(0,1fr)` 로 열었다. 데이터가 늘어도 이 값은 안 움직인다.
       **다시 완화하지 마라** — 완화하는 순간 그물이 재는 것이 '넘치나'가 아니라
       '월 뷰보다 더 넘치나'로 바뀌어, 세 뷰가 함께 넘치는 회귀는 통째로 통과한다
       (169번 판이 172번을 못 본 이유가 정확히 그것이다). `scrollWidth`·
       `clientWidth` 는 정수라 서브픽셀이 1px 로 튈 여지가 원리적으로 남지만
       (실측 45행 × 2 데이터셋에서 0), **1px 이 뜨면 문턱을 1 로 여는 게 아니라
       원인을 찾아라** — 폰에선 그 1px 도 고무줄 스크롤로 보이고, 검출력은
       이 결함이 104px 라 어차피 안 준다. */
    check(`[${w}] ${label} 뷰 가로 넘침이 없다`, m.over <= 0, `넘침 ${m.over}px`);
    /* **넘침 0 은 화면이 그려졌다는 뜻이 아니다.** 월 뷰는 종일 줄이 없어 아래
       네 행을 통째로 건너뛰므로(`continue`), 이 행이 없으면 `/calendar` 가 깨져도
       월 뷰 15행이 전부 PASS 로 찍힌다 — 이 저장소가 이미 못 박은 "증거 없음은
       통과가 아니다". 그리고 이 판이 고친 불변식은 넘침이 아니라 **항목이 트랙에
       드는가**다: 수리 뒤 실패 모드가 '페이지가 넘친다'(보임)에서 '본판 안에서
       조용히 잘린다'(안 보임)로 뒤집혔고, 뒤엣것을 보는 자가 이 행뿐이다.
       트레이는 마감 미지정이 0 건이면 카드를 안 그리므로 없을 수 있다 — 없으면
       없다고 찍고 넘어간다(행 자체는 늘 돈다). */
    check(`[${w}] ${label} 뷰가 실제로 그려졌다`, m.shell !== null,
          `.calshell ${m.shell === null ? '없음' : m.shell + 'px'}`);
    check(`[${w}] ${label} 뷰 본판·트레이가 트랙에 든다`,
          m.shell !== null && m.main !== null && m.main <= m.shell + 1
          && (m.tray === null || m.tray <= m.shell + 1),
          `shell ${m.shell} / main ${m.main} / tray ${m.tray === null ? '없음' : m.tray}`);
    /* 높이 축(이슈 #240 D) — 폰 390 월 뷰의 문서 높이가 **변경 전 기준선보다
       작다**(트레이가 12건 칩 카드에서 6건 접이로). 회귀는 옛 슬롯 A/B 다:
       같은 데이터에서만 성립하므로 지문(본판 블록 수·트레이 전체 수)이 기준선과
       다르면 **비교하지 않고 건너뛴 사실을 찍는다** — 다른 데이터의 높이는 어느
       방향으로든 아무것도 말하지 않는다. 기본 씨앗은 트레이가 없어 늘 건너뛴다;
       라이브 DB 사본(`cp ~/.watchdog/tracker.db …`)으로 돌려야 이 행이 돈다. */
    /* **높이 축을 기준선이 아니라 불변식으로 잰다**(2026-09-02, 독립 리뷰 I1).
       종전 행은 `#240 D` 의 기준선 파일과 **데이터 지문**(본판 블록 수 + 트레이
       전체 수)이 같을 때만 돌았는데, 월 뷰에서 트레이를 뺀 뒤 `trayTotal` 이
       구조적으로 늘 0 이고 기준선은 14 라 **어떤 DB 로 돌려도 SKIP** 이 된다 —
       이 판이 바꾼 바로 그 축의 그물이 fail-open 으로 죽는다.

       그래서 재는 것을 바꾼다: 문서 높이(데이터에 딸린 값)가 아니라 **칸이
       상한을 지키는가**(코드에 딸린 값)다. 칸 하나가 `min-height` 를 넘으면 그
       줄의 일곱 칸이 함께 자라 문서가 길어지므로, 이 불변식이 깨지는 것이 곧
       그 회귀다. 기준선 파일도, 같은 DB 도 필요 없다 — 어떤 데이터로도 돈다.
       (옛 A/B 수치는 `evidence/2026-09-02-cal-cap/` 에 남아 있다.) */
    if (label === '월') {
      const cap = Math.max(0, ...m.monthCells);
      check(`[${w}] 월 칸이 상한을 지킨다(어느 칸도 기본 높이를 안 넘는다)`,
            m.monthCells.length > 0 && cap <= CELL_MIN,
            `가장 높은 칸 ${cap}px / 상한 ${CELL_MIN}px · 칸 ${m.monthCells.length}개`);
      check(`[${w}] 월 뷰엔 마감 미지정 트레이가 없다`, m.tray === null,
            m.tray === null ? '없음' : `${m.tray}px`);
    }
    if (!m.cells.length) continue;
    check(`[${w}] ${label} 뷰 종일 칸이 균등하다`, m.spread <= 2,
          `칸 ${m.cells.join('/')}`);
    const cell = m.inner;   // CSS 와 같은 상자(content box)로 잰다
    /* **어느 폭에서도 줄바꿈하지 않는다.** 한때 「칸 100px 이상에서만 줄바꿈」을
       재던 자리다 — 그 규칙(`@container calday (min-width:100px){…white-space:
       normal}`)은 #207(이슈 #189 8항, 2026-08-27)이 걷었는데(종일 레인이 여러
       줄로 자라면 시간 그리드가 밀린다) 이 행은 그대로 남아 넓은 칸 전부에서
       빨갛게 떴다(#240 D 가 변경 전 코드로도 같은 FAIL 집합을 확인). 계약은
       이제 `cal_grid.CSS` 의 주석과 `plugins/google/tests/test_calendar_page.py` 「종일 레인
       제목은 한 줄 말줄임」 이 말하는 **한 줄 + 말줄임**이다 — 문턱 없이 전 폭. */
    check(`[${w}] ${label} 뷰 제목은 어느 폭에서도 줄바꿈하지 않는다`,
          m.wrap === 'nowrap', `칸(안쪽) ${cell} wrap=${m.wrap}`);
    checkT(`[${w}] ${label} 뷰 제목은 칸 71px 이상에서만`, cell, 71,
           m.tShown, `칸(안쪽) ${cell} 제목=${m.tShown}`);
    if (m.head.length && m.day.length) {
      const gap = Math.max(...m.head.map((x, i) => Math.abs(x - m.day[i])));
      check(`[${w}] ${label} 뷰 요일 머리줄이 시간 칸과 맞는다`, gap <= 2,
            `최대 어긋남 ${gap}px`);
    }
  }
  await ctx.close();
}
await browser.close();
/* **행 수를 고정한다.** 검사가 조용히 줄어드는 두 길(페이지가 안 그려져
   `continue` · 뷰 목록이 빠짐)을 사람 눈이 아니라 그물이 붙들게 한다 —
   README 의 통과 기준 숫자가 그 눈이었다(이슈 #172 리뷰 I2).
   폭마다 뷰 3개 × 공통 3행(넘침·그려짐·트랙) + 주·일 뷰만 종일 줄 4행
   + **월 뷰만 2행**(칸 상한 불변식 · 트레이 부재, 2026-09-02).
   `+1` 은 없다 — #240 D 의 「390 월 뷰 높이 축」 한 행이 기준선 지문과 함께
   물러난 자리다(독립 리뷰 I1: 트레이를 뺀 뒤 그 지문이 구조적으로 안 맞아
   어떤 DB 로도 SKIP 이었다). 그 자리를 위 2행이 받는다. */
const EXPECT = WIDTHS.length * (VIEWS.length * 3 + 2 * 4 + 2);
const ran = results.length + skipped.length;
check(`검사 ${EXPECT} 행이 다 돌았다`, ran === EXPECT, `${ran} 행`);
const bad = results.filter(x => !x).length;
console.log(`\n== ${results.length - bad}/${results.length} 통과`
  + (skipped.length ? ` · 문턱 ±1 구간이라 건너뜀 ${skipped.length}건` : ''));
process.exit(bad ? 1 : 0);
