"""차례별 행 누름(이슈 #2344 판 4, #2280 판단 42) — 실제 브라우저에서 web/flow.js 를 진짜 행 꼴(`flow_view.row_html`)로 돌린다.

- 1180px 이상: 마우스 누름 = 그 행의 패널을 열고 행을 고른다(.sel, 주소는 그대로). 두 번 누름·Enter(keys.js 가 행 본문 링크
  `[data-nav-main]` 을 합성 누름) = 행 링크대로 들어간다. 수정 키 누름은 링크대로(가로채지 않는다). 머지 정지 행은 행이 아니라
  머지 큐로 간다.
- 더 좁으면 누름은 링크 그대로다. 행 링크는 폭과 상관없이 하나다 — 산 세션이 있는 이슈 행(`data-tap="talk"`)은 대화 면, 끝난
  세션뿐이거나 없던 이슈 행은 상세(이슈 #20027 → #20090. 그 전에는 넓은 화면에서 대화 행도 상세로 돌렸다).
Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길)."""
import json
import os
import subprocess

import flow_view as fv
import ui
from test_decpanel_js import PW, needs_browser
from test_flow_page import NOW, _fact, _issue, _rows, _sess

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
async function open(width, extra){
  const ctx = await b.newContext({ viewport: { width, height: 900 }, ...(extra || {}) });
  const gets = [];
  await ctx.route('**/*', async (route) => {
    const u = new URL(route.request().url());
    if (u.origin !== ORIGIN) return route.abort();
    gets.push(u.pathname);
    const m = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    const body = m ? `<div class="wf-panel" data-panel="${m[1]}"><p>패널 ${m[1]}</p></div>`
      : u.pathname === '/issues' ? P.page : `<p>쪽 ${u.pathname}</p>`;
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
  });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/issues');
  return { ctx, page, gets };
}
const state = (page) => page.evaluate(() => ({
  path: location.pathname,
  panel: (document.querySelector('[data-pane=detail] [data-panel]') || {}).getAttribute?.('data-panel') ?? null,
  sel: [...document.querySelectorAll('[data-pane=list] .sel')].map((x) => x.getAttribute('data-key')) }));
const go = (k) => `[data-key="${k}"] [data-nav-main]`;
/* 행 본문 링크 높이(이슈 행만) — 판단 30 의 세 높이. 두 줄 꼴은 grid 라 flex 꼴의 gap 이 줄 사이로 새지 않아야 한다 */
const heights = (page) => page.evaluate(() => [...new Set([...document.querySelectorAll('[data-key^="issue-"] > [data-nav-main]')]
  .map((a) => a.getBoundingClientRect().height))]);
/* 행 안 보이는 누름 자리(판단 31 — 행 안 단추 0) — 행 본문 링크 밖에서 그려진(크기 있는) a·button·summary */
const shownCtl = (page) => page.evaluate(() => [...document.querySelectorAll('[data-pane=list] [data-key^="issue-"]')]
  .flatMap((r) => [...r.querySelectorAll('a,button,summary')].filter((x) => !x.closest('[data-nav-main]')
    && x.getClientRects().length && x.getBoundingClientRect().width > 0)
    .map((x) => r.getAttribute('data-key') + ' ' + x.textContent.trim())));
try {
  /* 넓은 화면 — 첫 행 패널이 선 뒤 둘째 행을 누르면 그 패널·고름, 주소 그대로 */
  { const { ctx, page } = await open(1280);
    await page.waitForSelector('[data-pane=detail] [data-panel="7"]');
    out.first = await state(page);
    out.h1280 = await heights(page);
    out.ctl1280 = await shownCtl(page);
    await page.click(go('issue-8'));
    await page.waitForSelector('[data-pane=detail] [data-panel="8"]');
    out.click = await state(page);
    /* 수정 키 누름은 가로채지 않는다 — 창 끝에서 기본 동작이 살아 있었는지 적고 (새 탭을 안 띄우게) 그때 막는다 */
    await page.evaluate(() => { window.__mod = []; window.addEventListener('click', (e) => {
      window.__mod.push(e.defaultPrevented); e.preventDefault(); }); });
    await page.click(go('issue-8'), { modifiers: ['Control'] });
    await page.click(go('issue-8'), { modifiers: ['Shift'] });
    out.mod = { prevented: await page.evaluate(() => window.__mod), ...(await state(page)) };
    await ctx.close(); }
  { const { ctx, page } = await open(1280);
    await page.waitForSelector('[data-pane=detail] [data-panel="7"]');
    await page.dblclick(go('issue-8'));
    await page.waitForURL('**/issues/8');
    out.dbl = new URL(page.url()).pathname;
    await ctx.close(); }
  /* j 로 다음 행 — 패널이 따라간다(구현자 몫 「데스크톱 이슈 행 누름」). Enter — 키 층(kbdbase.js·keys.js)이 고른 행의
     본문 링크를 합성 누름(detail 0)으로 누른다 → 상세 */
  { const { ctx, page } = await open(1280);
    await page.waitForSelector('[data-pane=detail] [data-panel="7"]');
    await page.keyboard.press('j');
    await page.waitForSelector('[data-pane=detail] [data-panel="8"]');
    out.j = await state(page);
    await page.keyboard.press('Enter');
    await page.waitForURL('**/issues/8');
    out.enter = new URL(page.url()).pathname;
    await ctx.close(); }
  { const { ctx, page } = await open(1280);
    await page.waitForSelector('[data-pane=detail] [data-panel="7"]');
    await page.click('[data-key^="halt-"] [data-nav-main]');
    await page.waitForURL('**/merge');
    out.halt = new URL(page.url()).pathname;
    await ctx.close(); }
  /* 좁은 화면 — 세션 없던 행의 누름은 링크 그대로 상세, 패널 요청 없음 */
  { const { ctx, page, gets } = await open(1000);
    out.h1000 = await heights(page);
    out.ctl1000 = await shownCtl(page);
    await page.click(go('issue-8'));
    await page.waitForURL('**/issues/8');
    out.narrow = { path: new URL(page.url()).pathname, panels: gets.filter((g) => g.endsWith('/panel')).length };
    await ctx.close(); }
  /* 산 세션이 있는 행(#20027 → #20090) — 좁은 화면 누름·Enter, 넓은 화면 두 번 누름·Enter·Ctrl 누름이 다 대화다.
     스크립트가 돌기 전 누름(JS 끔)도 폰에서 대화다 */
  const at = (page) => { const u = new URL(page.url()); return u.pathname + u.hash; };
  const enter9 = async (p) => {
    for (let i = 0; i < 6; i++) {
      await p.keyboard.press('j');
      if (await p.evaluate(() => !!document.activeElement.closest('[data-key="issue-9"]'))) return p.keyboard.press('Enter'); }
    throw new Error('j 로 issue-9 에 닿지 못했다'); };
  for (const [name, width, extra, act] of [
    ['talkTap', 390, { hasTouch: true, isMobile: true }, (p) => p.tap(go('issue-9'))],
    ['talkNoJs', 390, { hasTouch: true, isMobile: true, javaScriptEnabled: false }, (p) => p.tap(go('issue-9'))],
    ['talkNarrow', 1000, null, (p) => p.click(go('issue-9'))],
    ['talkNarrowEnter', 1000, null, enter9],
    ['talkDbl', 1280, null, (p) => p.dblclick(go('issue-9'))],
    ['talkEnter', 1280, null, enter9],
  ]) {
    const { ctx, page } = await open(width, extra);
    await act(page);
    await page.waitForURL('**/issues/9**', { timeout: 8000 }).catch((e) => { throw new Error(name + ': ' + e.message); });
    out[name] = at(page);
    await ctx.close(); }
  { const { ctx, page } = await open(1280);
    await page.evaluate(() => window.addEventListener('click', (e) => e.preventDefault()));
    await page.click(go('issue-9'), { modifiers: ['Control'] });
    const href = () => page.getAttribute(go('issue-9'), 'href');
    out.ctrlHref = await href();
    /* 창을 좁혀도 주소는 그대로다 — 폭마다 돌리지 않는다(#20090) */
    await page.setViewportSize({ width: 1000, height: 900 });
    await page.click(go('issue-9'), { modifiers: ['Control'] });
    out.backHref = await href();
    await ctx.close(); }
  /* 폰(1179↓·coarse) — 두 줄 64px */
  { const { ctx, page } = await open(390, { hasTouch: true, isMobile: true });
    out.h390 = await heights(page);
    out.ctl390 = await shownCtl(page);
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_wide_click_opens_panel_double_click_and_enter_open_detail(tmp_path):
    """9 는 산 세션 행(대화), 8 은 세션이 끝난 행(정보 — 세션을 띄운 적은 있다), 7 은 세션이 없던 행."""
    rows = _rows([_issue(7, title="일곱"), _issue(8, title="여덟"), _issue(9, title="아홉")], dcounts={7: 1, 8: 1, 9: 1},
                 sess=[_sess(9, "work", "working", bg="abcd1234")],
                 ffacts={8: {**_fact(8, sess_n=2), "sid8": "88888888"}, 9: {**_fact(9, sess_n=1), "sid8": "abcd1234"}})
    rows = sorted(rows, key=lambda r: r["key"])                  # 7·8·9 차례 그대로(산 세션 행은 구획이 앞이다)
    assert [fv.taps_talk(r) for r in rows] == [False, False, True] and fv.had_session(rows[1])
    lst = ('<div data-pane="list">' + fv._halt_row("develop", "", NOW)
           + "".join(fv.row_html(r, token="T") for r in rows) + "</div>")
    scripts = "".join(f"<script>{s}</script>" for s in (ui.FLOW_JS, ui.KBDBASE_JS, ui.KEYS_JS))
    page = (f'<!doctype html><meta charset="utf-8"><style>{ui.CSS}</style>'
            f'<div>{lst}<div data-pane="detail" hidden></div></div>{scripts}')
    (tmp_path / "p.json").write_text(json.dumps({"page": page}), encoding="utf-8")
    js = tmp_path / "click.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["first"] == {"path": "/issues", "panel": "7", "sel": ["issue-7"]}
    assert got["click"] == {"path": "/issues", "panel": "8", "sel": ["issue-8"]}     # 누름 = 패널·고름, 상세 아님
    assert got["mod"] == {"prevented": [False, False], "path": "/issues", "panel": "8", "sel": ["issue-8"]}
    assert got["dbl"] == "/issues/8"
    assert got["j"] == {"path": "/issues", "panel": "8", "sel": ["issue-8"]}
    assert got["enter"] == "/issues/8"
    assert got["halt"] == "/merge"
    assert got["narrow"] == {"path": "/issues/8", "panels": 0}
    talk = "/issues/9/talk#s-abcd1234"
    assert [got[k] for k in ("talkTap", "talkNoJs", "talkNarrow", "talkNarrowEnter", "talkDbl", "talkEnter",
                             "ctrlHref", "backHref")] == [talk] * 8, got
    # 행 본문 높이(판단 30) — 한 줄 40 · 마우스 좁은 창 두 줄 48 · 폰 두 줄 64. 두 줄 꼴(grid)에 flex 꼴의 gap 12px 이 줄 사이로
    # 새면 59·67 이 된다(사본 콘솔 live 실측으로 잡혔다, 이슈 #2344 판 4)
    assert got["h1280"] == [40] and got["h1000"] == [48] and got["h390"] == [64], got
    # 숨은 원본(.wf-a 의 행 동작 a.btn 등)이 셸의 a.btn{display:inline-flex}(특이도 0,1,1)에 이겨 행 위에 서면 안 된다(live 실측)
    assert got["ctl1280"] == [] and got["ctl1000"] == [] and got["ctl390"] == [], got


_ARROW_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
try {
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.route('**/*', async (route) => {
    const u = new URL(route.request().url());
    if (u.origin !== ORIGIN) return route.abort();
    const m = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    const body = m ? P.panels[m[1]] : u.pathname === '/issues' ? P.page : `<p>쪽 ${u.pathname}</p>`;
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
  });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/issues');
  const where = () => page.evaluate(() => { const a = document.activeElement;
    return a ? (a.getAttribute('data-probe') || a.tagName) : null; });
  /* 결정 판이 있는 패널 — → 는 판(고를 보기)으로 */
  await page.waitForSelector('[data-pane=detail] [data-panel="7"]');
  await page.focus('[data-key="issue-7"] [data-nav-main]');
  await page.keyboard.press('ArrowRight');
  out.board = await where();
  /* 판 뿌리에서 ← — 목록의 고른 행으로(보기를 바꾸지 않는다) */
  await page.keyboard.press('ArrowLeft');
  out.back = await page.evaluate(() => ({ key: document.activeElement.getAttribute('data-key'),
    picked: !!document.querySelector('[data-pane=detail] input[type=radio]:checked') }));
  /* 판이 없는 패널 — → 는 종전대로 패널 첫 항목 */
  await page.keyboard.press('j');
  await page.waitForSelector('[data-pane=detail] [data-panel="8"]');
  await page.keyboard.press('ArrowRight');
  out.plain = await where();
  await ctx.close();
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_arrow_right_from_a_row_enters_the_panel_decision_board(tmp_path):
    """목록 행의 → (keys.js `across`) — 이슈 화면 패널에는 `.drow` 가 없다. 패널에 공유 결정 판(`[data-dp-root]`)이 있으면
    flow.js `_wfFocusDecision` 이 판 뿌리로 들이고(보기가 아니다 — 라디오 위 ← 는 고른 보기를 바꾼다), 판 뿌리의 ← 는 목록의
    고른 행으로 돌아온다. 판이 없으면 종전대로 패널 첫 항목(두 상태)."""
    rows = _rows([_issue(7, title="일곱"), _issue(8, title="여덟")], dcounts={7: 1, 8: 1})
    lst = '<div data-pane="list">' + "".join(fv.row_html(r, token="T") for r in rows) + "</div>"
    scripts = "".join(f"<script>{s}</script>" for s in (ui.DECSEND_JS, ui.DECPANEL_JS, ui.FLOW_JS, ui.KBDBASE_JS, ui.KEYS_JS))
    page = (f'<!doctype html><meta charset="utf-8"><style>{ui.CSS}</style>'
            f'<div>{lst}<div data-pane="detail" hidden></div></div>{scripts}')
    first = '<a data-nav-item data-probe="first" href="/issues/{0}">#{0}</a>'
    panels = {
        "7": ('<div class="wf-panel" data-panel="7">' + first.format(7)
              + '<section class="wf-dec" data-dp-root data-probe="board"><form class="dp" data-dkey="d7">'
              '<input type="radio" name="d1_opt" value="1" data-probe="option"></form>'
              '<button type="button" data-dp-go data-dkey="d7">답하기</button></section></div>'),
        "8": '<div class="wf-panel" data-panel="8">' + first.format(8) + '</div>',
    }
    (tmp_path / "p.json").write_text(json.dumps({"page": page, "panels": panels}), encoding="utf-8")
    js = tmp_path / "arrow.mjs"
    js.write_text(_ARROW_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got == {"board": "board", "back": {"key": "issue-7", "picked": False}, "plain": "first"}


_FIND_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
try {
  for (const width of [390, 1280]) for (const q of ['일곱', '여덟', '아홉']) {
    const ctx = await b.newContext({ viewport: { width, height: 900 } });
    await ctx.route('**/*', (route) => {
      const u = new URL(route.request().url());
      if (u.origin !== ORIGIN) return route.abort();
      return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: u.pathname === '/issues' ? P.page : '<p>쪽</p>' });
    });
    const page = await ctx.newPage();
    await page.goto(ORIGIN + '/issues');
    await page.fill('[data-wd-filter]', q);
    await page.press('[data-wd-filter]', 'Enter');
    await page.waitForURL((u) => /^\/issues\/\d+/.test(u.pathname), { timeout: 8000 });
    const u = new URL(page.url());
    out[width + ' ' + q] = u.pathname + u.hash;
    await ctx.close();
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_filter_enter_goes_where_the_row_goes(tmp_path):
    """거르기 칸 Enter(이슈 #20027 리뷰) — 누르면 대화인 행은 본문 링크가 `/talk` 라, 주소 글로 찾으면 숨은 행 동작(`#launch`, 결정이
    사슬의 다른 이슈에 있으면 그 이슈의 `#idec`)이 잡혔다. 두 폭 모두 행 누름과 같은 곳이다 — 산 세션 행(8)은 대화, 끝난 세션뿐인
    행(7)과 세션 없던 행(9)은 이슈 상세(이슈 #20090)."""
    chain = [{"id": 6, "state": "doing", "done_at": None}, {"id": 7, "state": "doing", "done_at": None}]
    rows = _rows([dict(_issue(7, "doing", title="일곱"), _members=chain), _issue(8, title="여덟"), _issue(9, title="아홉")],
                 dcounts={6: 1}, sess=[_sess(8, "work", "working", bg="bbbb1234")],
                 ffacts={7: {**_fact(7, "doing", sess_n=1), "sid8": "abcd1234"},
                                         8: {**_fact(8, sess_n=1), "sid8": "bbbb1234"}, 9: _fact(9)})
    assert "/issues/6#idec" in "".join(fv.row_html(r, token="T") for r in rows)       # 잡히면 안 되는 링크가 실제로 있다
    scripts = "".join(f"<script>{s}</script>" for s in (ui.FLOW_JS, ui.FILTERBOX_JS, ui.ISSUEFIND_JS))
    page = (f'<!doctype html><meta charset="utf-8"><style>{ui.CSS}</style>{fv.toolbar("turn")}'
            f'<div>{fv.render_list(rows, token="T", now=NOW)}<div data-pane="detail" hidden></div></div>{scripts}')
    (tmp_path / "p.json").write_text(json.dumps({"page": page}), encoding="utf-8")
    js = tmp_path / "find.mjs"
    js.write_text(_FIND_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout.strip().splitlines()[-1]) == {
        "390 일곱": "/issues/7", "390 여덟": "/issues/8/talk#s-bbbb1234", "390 아홉": "/issues/9",
        "1280 일곱": "/issues/7", "1280 여덟": "/issues/8/talk#s-bbbb1234", "1280 아홉": "/issues/9"}


# ── 누르면 대화로 바뀌었다는 한 번 알림(이슈 #20027, 앞은 #2417 판단 11) ─────────────────────────

def test_render_page_carries_the_hidden_talk_hint(monkeypatch):
    monkeypatch.setattr(fv, "_build", lambda now: ([], [], ""))
    monkeypatch.setattr(fv, "_halts", lambda: [])
    monkeypatch.setattr(fv, "_sink_band", lambda: "")
    page = fv.render_page("T")
    hint = (f'<div class="wf-hint" data-talk-hint hidden>{ui.icon("forum")}<span>{fv.TALK_HINT}</span>'
            '<button type="button" data-hint-x>알았다</button></div>')
    assert hint in page
    assert fv.TALK_HINT == "세션이 살아 있는 이슈는 누르면 대화가 열린다 — 정보는 대화 머리를 누르거나 행을 오른쪽으로 민다"
    assert page.index('<div class="wf-bar">') < page.index("data-talk-hint") < page.index('<div class="wf-cols">')
    # 30초 조각(목록 뿌리) 밖이라 갱신이 다시 그리지 않는다
    assert "data-talk-hint" not in fv.render_list([], token="T")
    assert f"'{fv.HINT_KEY}'" in ui.FLOW_JS and fv.HINT_KEY == "wd:tap-talk-hint2"


_HINT_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
async function open(opts, broken){
  const ctx = await b.newContext(opts);
  const errs = [];
  if (broken) await ctx.addInitScript(() => {
    const no = () => { throw new Error('storage blocked'); };
    Storage.prototype.getItem = no; Storage.prototype.setItem = no; });
  await ctx.route('**/*', (route) => {
    const u = new URL(route.request().url());
    if (u.origin !== ORIGIN) return route.abort();
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8',
      body: u.pathname === '/issues' ? P.page : '<p>쪽</p>' });
  });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => errs.push(String(e)));
  await page.goto(ORIGIN + '/issues');
  await page.waitForTimeout(50);
  return { ctx, page, errs };
}
const shown = (page) => page.evaluate(() => { const h = document.querySelector('[data-talk-hint]');
  return !!h && !h.hidden && h.getBoundingClientRect().height > 0; });
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
try {
  { const { ctx, page, errs } = await open(PHONE);
    out.first = await shown(page);
    await page.click('[data-hint-x]');
    out.afterX = await shown(page);
    out.stored = await page.evaluate(() => localStorage.getItem('wd:tap-talk-hint2'));
    await page.reload(); await page.waitForTimeout(50);
    out.again = await shown(page);
    out.errs = errs;
    await ctx.close(); }
  { const { ctx, page, errs } = await open({ viewport: { width: 1280, height: 900 } });
    out.desk = await shown(page);
    out.deskErrs = errs;
    await ctx.close(); }
  { const { ctx, page, errs } = await open(PHONE, true);
    out.brokenFirst = await shown(page);
    await page.click('[data-hint-x]');
    out.brokenX = await shown(page);
    out.brokenErrs = errs;
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_talk_hint_shows_once_on_phone_and_remembers_dismiss(tmp_path):
    """폰 판정에서만 한 번 보이고, 「알았다」가 열쇠 하나(`wd:tap-talk-hint2`)에 '1' 을 적어 다시 열어도 안 뜬다. 데스크톱은 숨은
    채. 저장소가 던지면 알림은 보이고 닫으면 그 쪽에서만 숨는다 — 오류 없이."""
    rows = _rows([_issue(7, title="일곱")])
    lst = '<div data-pane="list">' + "".join(fv.row_html(r, token="T") for r in rows) + "</div>"
    hint = (f'<div class="wf-hint" data-talk-hint hidden>{ui.icon("forum")}<span>{fv.TALK_HINT}</span>'
            '<button type="button" data-hint-x>알았다</button></div>')
    scripts = "".join(f"<script>{s}</script>" for s in (ui.FLOW_JS, ui.KBDBASE_JS, ui.KEYS_JS))
    page = (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<style>{ui.CSS}</style>{hint}<div>{lst}<div data-pane="detail" hidden></div></div>{scripts}')
    (tmp_path / "p.json").write_text(json.dumps({"page": page}), encoding="utf-8")
    js = tmp_path / "hint.mjs"
    js.write_text(_HINT_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["first"] is True and got["afterX"] is False and got["stored"] == "1" and got["again"] is False
    assert got["desk"] is False
    assert got["brokenFirst"] is True and got["brokenX"] is False
    assert got["errs"] == [] and got["deskErrs"] == [] and got["brokenErrs"] == []
