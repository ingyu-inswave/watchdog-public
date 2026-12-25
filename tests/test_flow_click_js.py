"""차례별 행 누름과 동작 판(이슈 #20145 작업 2 → #20255) — 실제 브라우저에서 web/flow.js 를 진짜 행 꼴(`flow_view.row_html`)로 돌린다.

- 행 링크(`[data-nav-main]`)가 가는 곳 — 산 세션이 있거나 안 끝났고 세션을 띄운 적이 있는 이슈 행(`data-tap="talk"`)은 대화 면, 끝났거나
  세션이 없던 이슈 행은 정보, 답할 결정이 있으면 그 카드, 머지 정지 행은 머지 큐다. 폰은 한 번 누르면, 데스크톱은 두 번 누르면 그리로
  간다(이슈 #20255). Enter·수정 키 누름은 가로채지 않는다. 들어가는 누름 뒤의 남은 누름은 목록에서도 들어간 화면에서도 먹힌다(400ms).
- 동작 판은 부를 때만 선다 — 데스크톱 행 한 번 누름, 키 `→`·`.`·`r`. 닫기 단추·Esc 로 닫는다. 판을 열던 점 셋은 걷었다.
Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길)."""
import json
import os
import subprocess

import flow_view as fv
import ui
from test_decpanel_js import PW, needs_browser
from test_flow_page import NOW, _fact, _issue, _rows, _sess

_LIB = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
const PHONE = { hasTouch: true, isMobile: true };
/* slow: 들어간 쪽의 답이 늦게 오는 시간(ms) */
async function open(width, extra, hash, slow){
  const ctx = await b.newContext({ viewport: { width, height: 900 }, ...(extra || {}) });
  const gets = [];
  await ctx.route('**/*', async (route) => {
    const u = new URL(route.request().url());
    if (u.origin !== ORIGIN) return route.abort();
    gets.push(u.pathname);
    const m = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    if (slow && !m && u.pathname !== '/issues') await new Promise((r) => setTimeout(r, slow));
    const body = m ? (P.panels || {})[m[1]] || `<div class="wf-panel" data-panel="${m[1]}"><p>패널 ${m[1]}</p></div>`
      : u.pathname === '/issues' ? P.page : P.entered || `<p>쪽 ${u.pathname}</p>`;
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body }).catch(() => {});
  });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/issues' + (hash || ''));
  return { ctx, page, gets };
}
const panels = (gets) => gets.filter((g) => g.endsWith('/panel'));
const state = (page) => page.evaluate(() => { const p = document.querySelector('[data-pane=detail]'), a = document.activeElement;
  return { path: location.pathname, panel: p.querySelector('[data-panel]')?.getAttribute('data-panel') ?? null,
    open: !p.hidden, empty: p.innerHTML === '',
    sel: [...document.querySelectorAll('[data-pane=list] .sel')].map((x) => x.getAttribute('data-key')),
    at: a ? a.getAttribute('data-key') || a.getAttribute('data-probe') || a.tagName : null }; });
const go = (k) => `[data-key="${k}"] [data-nav-main]`;
/* 데스크톱 한 번 누름 — 판을 연다(이슈 #20255) */
const call = (page, k) => page.click(go(k));
const stood = (page, n) => page.waitForSelector(`[data-pane=detail]:not([hidden]) [data-panel="${n}"]`, { timeout: 5000 });
const focusRow = (page, k) => page.evaluate((k) => { const r = document.querySelector(`[data-key="${k}"]`); r.tabIndex = -1; r.focus(); }, k);
"""


def _browse(tmp_path, body, data):
    """`_LIB` 뒤에 장면을 이어 돌리고 `out` 을 돌려준다."""
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    js = tmp_path / "scene.mjs"
    js.write_text(_LIB.replace("__PW__", os.path.join(PW, "index.mjs")) + "try {\n" + body
                  + "\n} finally { await b.close(); }\nconsole.log(JSON.stringify(out));\n", encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _page(lst, *js):
    scripts = "".join(f"<script>{s}</script>" for s in js)
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>{ui.CSS}</style>'
            f'<div class="wf-cols">{lst}{fv.DETAIL_SLOT}</div>{scripts}')


def _three():
    """9 는 산 세션 행(대화), 8 은 끝난 이슈 행(정보 — 세션을 띄운 적은 있다), 7 은 세션이 없던 행. 맨 위는 머지 정지 행."""
    rows = _rows([_issue(7, title="일곱"), _issue(8, "done", title="여덟", done_at="2026-10-14T13:00:00"), _issue(9, title="아홉")],
                 sess=[_sess(9, "work", "working", bg="abcd1234")],
                 ffacts={8: {**_fact(8, "done", sess_n=2), "sid8": "88888888"}, 9: {**_fact(9, sess_n=1), "sid8": "abcd1234"}})
    rows = sorted(rows, key=lambda r: r["key"])                  # 7·8·9 차례 그대로(산 세션 행은 구획이 앞이다)
    assert [fv.taps_talk(r) for r in rows] == [False, False, True] and fv.had_session(rows[1])
    return ('<div class="wf-list" data-pane="list">' + fv._halt_row("develop", "", NOW)
            + "".join(fv.row_html(r, token="T") for r in rows) + "</div>")


_SHUT = {"path": "/issues", "panel": None, "open": False, "empty": True, "sel": []}


_CLICK_JS = r"""
  /* 행 본문 링크 높이(이슈 행만) — 판단 30 의 세 높이. 두 줄 꼴은 grid 라 flex 꼴의 gap 이 줄 사이로 새지 않아야 한다 */
  const heights = (page) => page.evaluate(() => [...new Set([...document.querySelectorAll('[data-key^="issue-"] > [data-nav-main]')]
    .map((a) => a.getBoundingClientRect().height))]);
  /* 행 안 보이는 누름 자리 — 행 본문 링크 밖에서 그려진(크기 있는) a·button·summary. 이슈 #20619 부터 ⋯ 하나다(판단 31 의 「행 안 단추 0」을 바꿨다) */
  const shownCtl = (page) => page.evaluate(() => [...document.querySelectorAll('[data-pane=list] [data-key^="issue-"]')]
    .flatMap((r) => [...r.querySelectorAll('a,button,summary')].filter((x) => !x.closest('[data-nav-main]')
      && x.getClientRects().length && x.getBoundingClientRect().width > 0)
      .map((x) => r.getAttribute('data-key') + ' ' + x.querySelector('.ra-n')?.textContent)));
  /* 열면 판도 고른 행도 없다 */
  { const { ctx, page, gets } = await open(1280);
    await page.waitForTimeout(250);
    out.first = { ...(await state(page)), panels: panels(gets).length };
    out.h1280 = await heights(page);
    out.ctl1280 = await shownCtl(page);
    /* 수정 키 누름은 가로채지 않는다 — 창 끝에서 기본 동작이 살아 있었는지 적고 (떠나지 않게) 그때 막는다. 맨 누름은 가로채 판을 연다 */
    await page.evaluate(() => { window.__mod = []; window.addEventListener('click', (e) => {
      window.__mod.push(e.defaultPrevented); e.preventDefault(); }); });
    await page.click(go('issue-8'), { modifiers: ['Control'] });
    await page.click(go('issue-8'), { modifiers: ['Shift'] });
    out.modShut = await state(page);
    await page.click(go('issue-8')); await stood(page, 8);
    out.mod = { prevented: await page.evaluate(() => window.__mod), ...(await state(page)) };
    await ctx.close(); }
  const at = (page) => { const u = new URL(page.url()); return u.pathname + u.hash; };
  const enterOn = (k) => async (p) => {
    for (let i = 0; i < 6; i++) {
      await p.keyboard.press('j');
      if (await p.evaluate((k) => !!document.activeElement.closest(`[data-key="${k}"]`), k)) return p.keyboard.press('Enter'); }
    throw new Error('j 로 ' + k + ' 에 닿지 못했다'); };
  const click = (k) => (p) => p.click(go(k)), tap = (k) => (p) => p.tap(go(k)), dbl = (k) => (p) => p.dblclick(go(k));
  out.go = {};
  for (const [name, width, extra, act, want] of [
    ['infoDbl1280', 1280, null, dbl('issue-8'), '**/issues/8'],
    ['infoDbl1000', 1000, null, dbl('issue-8'), '**/issues/8'],
    ['infoEnter', 1280, null, enterOn('issue-8'), '**/issues/8'],
    ['infoTap', 390, PHONE, tap('issue-8'), '**/issues/8'],
    ['infoNoJs', 1280, { javaScriptEnabled: false }, click('issue-8'), '**/issues/8'],
    ['halt', 1280, null, (p) => p.click('[data-key^="halt-"] [data-nav-main]'), '**/merge'],
    ['talkDbl1280', 1280, null, dbl('issue-9'), '**/issues/9/**'],
    ['talkDbl1000', 1000, null, dbl('issue-9'), '**/issues/9/**'],
    ['talkTap', 390, PHONE, tap('issue-9'), '**/issues/9/**'],
    ['talkNoJs', 390, { ...PHONE, javaScriptEnabled: false }, tap('issue-9'), '**/issues/9/**'],
    ['talkEnter', 1280, null, enterOn('issue-9'), '**/issues/9/**'],
    ['talkEnter1000', 1000, null, enterOn('issue-9'), '**/issues/9/**'],
  ]) {
    const { ctx, page, gets } = await open(width, extra);
    await act(page);
    await page.waitForURL(want, { timeout: 8000 }).catch((e) => { throw new Error(name + ': ' + e.message); });
    /* 두 번 누름은 첫 누름이 판을 부르니 판 요청 수는 세지 않는다 — 나머지는 판 없이 들어간다 */
    out.go[name] = [at(page), name.includes('Dbl') ? null : panels(gets).length];
    await ctx.close(); }
  /* 데스크톱 한 번 누름은 들어가지 않고 그 행의 판을 연다 — 정보 행·대화 행·이슈 없는 행 모두, 1280·1000 */
  out.one = {};
  for (const [name, width, k, n] of [['info1280', 1280, 'issue-8', '8'], ['info1000', 1000, 'issue-8', '8'],
                                     ['talk1280', 1280, 'issue-9', '9'], ['talk1000', 1000, 'issue-9', '9']]) {
    const { ctx, page, gets } = await open(width);
    await page.click(go(k)); await stood(page, n); await page.waitForTimeout(150);
    out.one[name] = { ...(await state(page)), panels: panels(gets) };
    await ctx.close(); }
  for (const [w, extra] of [[1000, null], [800, null], [390, PHONE]]) {
    const { ctx, page } = await open(w, extra);
    out['h' + w] = await heights(page);
    out['ctl' + w] = await shownCtl(page);
    await ctx.close(); }
"""


@needs_browser
def test_desktop_click_opens_the_panel_and_double_click_enters(tmp_path):
    """이슈 #20255 — 데스크톱은 한 번 누르면 그 행의 판이 열리고(들어가지 않는다), 두 번 누르면 행 링크대로 간다. 폰 누름·Enter·
    스크립트 없는 누름·머지 정지 행은 한 번에 행 링크대로다. 수정 키 누름은 가로채지 않는다. 처음에는 판이 없다."""
    got = _browse(tmp_path, _CLICK_JS, {"page": _page(_three(), ui.FLOW_JS, ui.KBDBASE_JS, ui.KEYS_JS)})
    assert got["first"] == {**_SHUT, "at": "BODY", "panels": 0}
    assert {k: got["modShut"][k] for k in _SHUT} == _SHUT
    assert got["mod"]["prevented"] == [False, False, True] and got["mod"]["panel"] == "8" and got["mod"]["sel"] == ["issue-8"]
    talk = "/issues/9/talk#s-abcd1234"
    assert got["go"] == {**{k: ["/issues/8", None] for k in ("infoDbl1280", "infoDbl1000")},
                         **{k: ["/issues/8", 0] for k in ("infoEnter", "infoTap", "infoNoJs")}, "halt": ["/merge", 0],
                         **{k: [talk, None] for k in ("talkDbl1280", "talkDbl1000")},
                         **{k: [talk, 0] for k in ("talkTap", "talkNoJs", "talkEnter", "talkEnter1000")}}, got
    for name, n in (("info1280", 8), ("info1000", 8), ("talk1280", 9), ("talk1000", 9)):
        assert got["one"][name] == {"path": "/issues", "panel": str(n), "open": True, "empty": False, "sel": [f"issue-{n}"],
                                    "at": f"issue-{n}", "panels": [f"/issues/{n}/panel"]}, (name, got["one"][name])
    # 행 본문 높이 — 데스크톱 꼴 두 줄 48 하나(이슈 #20284 판단 5) · 목록 폭 900px 밑 두 줄 48(이슈 #20145 판단 10 — 1180px 밑 창은 몸통이
    # 820px 라 목록이 늘 900 밑이다) · 폰 두 줄 48(A3, 이슈 #20361 — 옛 64). 두 줄 꼴(grid)에 틈이 줄 사이로 새면 59·67 이 된다(사본 콘솔 live 실측, 이슈 #2344 판 4).
    # 꼬리 앞 둘째 표지(.wf-mk2)가 꼬리 줄을 부풀리면 48 밖 값(49.4 등)이 선다(이슈 #20284)
    assert got["h1280"] == [48] and got["h1000"] == [48] and got["h800"] == [48] and got["h390"] == [48], got
    # 행마다 ⋯ 하나뿐이다 — 숨은 시트 재료의 단추와 링크가 행 위에 서면 안 된다
    for w in (1280, 1000, 800, 390):
        assert got[f"ctl{w}"] == [f"issue-{n} #{n} 동작" for n in (7, 8, 9)], (w, got)


_TWICE_JS = r"""
  /* 들어간 쪽은 화면 전체가 단추다 — 누름이 닿으면 센다 */
  const hits = (p) => p.evaluate(() => window.__hit);
  const stands = async (p) => { await p.waitForURL('**/issues/8'); await p.waitForFunction(() => document.readyState === 'complete' && window.__hit !== undefined); };
  /* 폰 — 한 번 누름이 들어가고 두 번 누르던 손의 둘째는 먹는다(판단 24 그대로) */
  for (const [name, slow] of [['fast', 0], ['slow', 250]]) {
    const { ctx, page, gets } = await open(390, PHONE, '', slow);
    const bb = await page.locator(go('issue-8')).boundingBox();
    await page.mouse.move(bb.x + 200, bb.y + 20);
    await page.mouse.down(); await page.mouse.up();
    if (slow) await page.waitForTimeout(80); else await stands(page);
    await page.mouse.down({ clickCount: 2 }); await page.mouse.up({ clickCount: 2 });
    await stands(page);
    const now = await hits(page);
    await page.waitForTimeout(900);
    await page.mouse.down(); await page.mouse.up();
    out[name] = { now, later: await hits(page), entered: gets.filter((g) => g === '/issues/8').length };
    await ctx.close(); }
  /* 데스크톱 — 두 번 누름이 들어가고 세 번 누른 손의 셋째는 먹는다(이슈 #20255) */
  for (const [name, slow] of [['deskFast', 0], ['deskSlow', 250]]) {
    const { ctx, page, gets } = await open(1280, null, '', slow);
    const bb = await page.locator(go('issue-8')).boundingBox();
    await page.mouse.move(bb.x + 200, bb.y + 20);
    await page.mouse.down(); await page.mouse.up();
    await page.mouse.down({ clickCount: 2 }); await page.mouse.up({ clickCount: 2 });
    if (slow) await page.waitForTimeout(80); else await stands(page);
    await page.mouse.down({ clickCount: 3 }); await page.mouse.up({ clickCount: 3 });
    await stands(page);
    const now = await hits(page);
    await page.waitForTimeout(900);
    await page.mouse.down(); await page.mouse.up();
    out[name] = { now, later: await hits(page), entered: gets.filter((g) => g === '/issues/8').length };
    await ctx.close(); }
  /* 키보드로 들어갔으면 먹지 않는다 */
  { const { ctx, page } = await open(1280);
    await focusRow(page, 'issue-8'); await page.keyboard.press('Enter');
    await stands(page);
    await page.mouse.click(400, 400);
    out.key = await hits(page);
    await ctx.close(); }
"""


@needs_browser
def test_the_press_left_after_entering_is_swallowed(tmp_path):
    """판단 24 → 이슈 #20255 — 들어가는 누름 뒤의 남은 누름(폰은 두 번 누르던 손의 둘째, 데스크톱은 세 번 누른 손의 셋째)은 들어간
    화면의 단추에 닿지 않고(web/entered.js), 답이 늦어 아직 목록이면 같은 곳을 또 열지 않는다(web/flow.js). 그 뒤의 누름과 키보드로
    들어간 뒤의 누름은 그대로 닿는다."""
    entered = (f'<!doctype html><meta charset="utf-8"><script>{ui.ENTERED_JS}</script><body><button style="position:fixed;inset:0" '
               'onclick="window.__hit++">보내기</button><script>window.__hit=0</script></body>')
    got = _browse(tmp_path, _TWICE_JS, {"page": _page(_three(), ui.FLOW_JS, ui.KBDBASE_JS, ui.KEYS_JS), "entered": entered})
    for k in ("fast", "slow", "deskFast", "deskSlow"):
        assert got[k] == {"now": 0, "later": 1, "entered": 1}, (k, got)
    assert got["key"] == 1


def test_the_press_guard_stands_in_the_head_before_the_body():
    """본문 끝의 셸 번들에 두면 본문이 그려지고 번들이 돌기까지의 누름을 놓친다 — 크롬 화면은 내비 접기 부트, 앱 창의 칸은 칸 스크립트에 붙는다."""
    for url in (ui.NAVFOLD_BOOT_URL, ui.SLOT_JS_URL):
        assert ui.ENTERED_JS.encode() in ui.shell_asset(url[len("/assets/"):])[0]
    html = ui.page("t", "<p>x</p>", chrome=True)
    assert html.index(ui.NAVFOLD_BOOT_URL) < html.index("<body")


_PANEL_JS = r"""
  const rects = (page) => page.evaluate(() => JSON.stringify([...document.querySelectorAll('[data-pane=list] [data-key], [data-pane=list] [data-nav-main]')]
    .map((r) => { const b = r.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; })));
  for (const width of [1280, 800]) {
    const { ctx, page, gets } = await open(width);
    const was = await rects(page), r = out['w' + width] = {};
    await call(page, 'issue-8'); await stood(page, 8);
    r.open = await state(page);
    r.box = await page.$eval('[data-pane=detail]', (p) => { const b = p.getBoundingClientRect(); return [b.width, innerWidth - b.right, getComputedStyle(p).position]; });
    r.still = (await rects(page)) === was;
    r.over = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    await page.waitForTimeout(600);
    await call(page, 'issue-8'); await page.waitForTimeout(150); r.again = await state(page);     /* 판이 연 행을 또 눌러도 닫지 않는다 */
    await call(page, 'issue-7'); await stood(page, 7); r.other = await state(page);
    await page.click('[data-pane=detail] [data-wf-close]'); r.x = await state(page);
    r.stillShut = (await rects(page)) === was;
    r.panels = panels(gets);
    r.dots = await page.$$('[data-wf-dots]').then((x) => x.length);
    await ctx.close(); }
  /* 판이 둘째 누름 자리를 덮어도 두 번 누름은 들어간다 — 행 오른쪽(판 360px 밑, ⋯ 왼쪽)을 두 번 누른다. 첫 누름 뒤 판이 서기를 기다린다 */
  for (const width of [1280, 1000]) {
    const { ctx, page } = await open(width);
    const bb = await page.locator(go('issue-8')).boundingBox(), x = bb.x + bb.width - 70, y = bb.y + bb.height / 2;
    await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.up(); await stood(page, 8);
    const under = await page.evaluate(([x, y]) => { const p = document.querySelector('[data-pane=detail]'), b = p.getBoundingClientRect();
      return x >= b.left && x <= b.right && y >= b.top && y <= b.bottom; }, [x, y]);
    await page.mouse.down({ clickCount: 2 }); await page.mouse.up({ clickCount: 2 });
    await page.waitForURL('**/issues/8', { timeout: 3000 }).catch(() => {});
    out['cover' + width] = { under, at: new URL(page.url()).pathname };
    await ctx.close(); }
  /* 판으로 손을 옮기면 기다리지 않고 판이 누름을 받는다 — 한 번 누름 직후(500ms 안) 판의 「더」 접이를 누른다 */
  { const { ctx, page } = await open(1280);
    await call(page, 'issue-8'); await stood(page, 8);
    const sb = await page.locator('[data-pane=detail] details.rowmenu > summary').boundingBox();
    const t0 = Date.now();
    await page.mouse.move(sb.x + sb.width / 2, sb.y + sb.height / 2, { steps: 4 });
    await page.mouse.down(); await page.mouse.up();
    out.slip = { ms: Date.now() - t0, opened: await page.$eval('[data-pane=detail] details.rowmenu', (d) => d.open), ...(await state(page)) };
    await ctx.close(); }
  /* 폰 — 판이 없다 */
  { const { ctx, page, gets } = await open(390, PHONE, '#sel=issue-8');
    await page.waitForTimeout(200);
    out.phone = { ...(await state(page)), panels: panels(gets).length };
    await ctx.close(); }
  { const { ctx, page } = await open(1280, null, '#sel=issue-8'); await stood(page, 8); out.sel = await state(page); await ctx.close(); }
"""


def _panel(n, inner=""):
    return (f'<div class="wf-panel" data-panel="{n}"><div class="wf-dh">#{n}{fv.PANEL_X}</div>{inner}'
            f'<div data-nav-item data-probe="line{n}"><a data-nav-main href="/issues/{n}#launch">띄우기</a>'
            f'<details class="rowmenu"><summary>더</summary><div class="rmenu"><button>보관</button></div></details></div>'
            f'<form><textarea data-wd-compose data-probe="log{n}"></textarea><button data-probe="send{n}">기록</button></form></div>')


_BOARD = ('<section class="wf-dec" data-dp-root data-probe="board"><form class="dp" data-dkey="d7">'
          '<input type="radio" name="d1_opt" value="1" data-probe="option"></form>'
          '<button type="button" data-dp-go data-dkey="d7">답하기</button></section>')


@needs_browser
def test_click_opens_the_panel_over_the_list_without_moving_it(tmp_path):
    """판단 5·7 → 이슈 #20255 — 행 한 번 누름이 판을 열고 다른 행 누름이 바꾸며, 판이 연 행을 또 눌러도 닫지 않는다(닫기는 닫기 단추·
    Esc). 판은 360px 로 화면 오른쪽 끝에서 목록을 덮고, 행의 자리와 크기는 그대로다. 800px 마우스 창에서도 열린다. 닫힌 판은 숨고
    비며 포커스는 그 행으로 돌아온다. 판이 둘째 누름 자리를 덮어도 두 번 누름은 들어가고, 판으로 손을 옮기면 곧바로 판이 누름을
    받는다. 점 셋은 없다."""
    got = _browse(tmp_path, _PANEL_JS, {"page": _page(_three(), ui.FLOW_JS, ui.KBDBASE_JS, ui.KEYS_JS),
                                        "panels": {str(n): _panel(n) for n in (7, 8, 9)}})

    def on(n):
        return {"path": "/issues", "panel": str(n), "open": True, "empty": False, "sel": [f"issue-{n}"], "at": f"issue-{n}"}
    for w in ("w1280", "w800"):
        r = got[w]
        assert r["open"] == on(8) and r["again"] == on(8) and r["other"] == on(7) and r["dots"] == 0, r
        assert r["x"] == {**_SHUT, "at": "issue-7"} and r["panels"] == ["/issues/8/panel", "/issues/7/panel"], r
        assert r["box"] == [360, 0, "fixed"] and r["still"] and r["stillShut"] and r["over"] <= 0, r
    assert got["cover1280"] == {"under": True, "at": "/issues/8"} and got["cover1000"] == {"under": True, "at": "/issues/8"}, got
    assert got["slip"]["opened"] is True and got["slip"]["ms"] < 500 and got["slip"]["panel"] == "8", got["slip"]
    assert got["phone"] == {**_SHUT, "at": "BODY", "panels": 0}
    assert got["sel"]["panel"] == "8" and got["sel"]["sel"] == ["issue-8"] and got["sel"]["open"]


_KEY_JS = r"""
  const press = async (page, k, n) => { await page.keyboard.press(k); if (n) await stood(page, n); await page.waitForTimeout(120); return state(page); };
  { const { ctx, page, gets } = await open(1280);
    await focusRow(page, 'issue-7');
    out.focusOnly = await press(page, 'j');                      /* 포커스만으로는 안 열린다 */
    out.panels0 = panels(gets).length;
    await press(page, '.', 8);                                   /* 판은 . 가 연다 — 닫힌 판의 → 는 들어가기다(이슈 #20252 판 4) */
    out.left = await press(page, 'ArrowLeft');                   /* 목록의 그 행, 판은 남는다 */
    out.right = await press(page, 'ArrowRight');                 /* 판이 열려 있으면 → 는 판으로 — 결정이 없으면 첫 줄 */
    await press(page, 'ArrowLeft');
    out.follow = await press(page, 'k', 7);                      /* 열려 있으면 j·k 를 따라온다 */
    out.board = await press(page, 'ArrowRight');                 /* 결정이 있으면 결정 판 뿌리 */
    out.boardLeft = await press(page, 'ArrowLeft');
    out.dot = await press(page, '.');                            /* 결정이 있어도 동작 줄 */
    out.esc = await press(page, 'Escape');                       /* 판 안 Esc — 닫고 그 행으로 */
    out.dotShut = await press(page, '.', 7);                     /* 닫혀 있으면 열고 들어간다 */
    await press(page, 'ArrowLeft');
    out.escRow = await press(page, 'Escape');
    out.r = await press(page, 'r', 7);                           /* 고른 행의 판을 열고 기록 칸 */
    out.escField = await press(page, 'Escape');
    await press(page, 'r', 7); await page.focus('[data-probe="send7"]');
    out.leftBtn = await press(page, 'ArrowLeft');                /* 판 안의 다른 칸(단추)에서도 */
    await page.keyboard.press('Enter'); await page.waitForURL((u) => /^\/issues\/\d+/.test(u.pathname));
    out.enter = new URL(page.url()).pathname;                    /* 판이 열려 있어도 행 링크 */
    await ctx.close(); }
  /* 판을 부르고 곧바로 다음 행에서 → — 앞 행의 판으로 들어가지 않는다 */
  { const { ctx, page } = await open(1280);
    await focusRow(page, 'issue-7'); await press(page, '.', 7); await press(page, 'ArrowLeft');
    await page.keyboard.press('j'); out.fast = await press(page, 'ArrowRight', 8);
    await ctx.close(); }
  /* 판이 닫혀 있으면 → 는 Enter 와 같은 곳(행 링크)으로 들어간다 — 판을 부르지 않는다(이슈 #20252 판 4) */
  out.shut = {};
  for (const k of ['issue-8', 'issue-9']) {
    const { ctx, page, gets } = await open(1280);
    await focusRow(page, k); await page.keyboard.press('ArrowRight');
    await page.waitForURL((u) => u.pathname !== '/issues');
    const u = new URL(page.url()); out.shut[k] = [u.pathname + u.hash, panels(gets).length];
    await ctx.close(); }
  /* 고른 행이 없으면 r 은 지금 글 */
  { const { ctx, page } = await open(1280);
    out.rNone = await press(page, 'r');
    out.rText = await page.textContent('.hkline');
    await ctx.close(); }
"""

_NOKEY_JS = r"""
  /* 단축키를 꺼도(키 자산 없음) Esc 는 판을 닫고 행의 Enter 는 들어간다 */
  for (const width of [1280, 800]) {
    const { ctx, page } = await open(width);
    await call(page, 'issue-8'); await stood(page, 8);
    await page.keyboard.press('Escape'); const esc = await state(page);
    await page.keyboard.press('Enter'); await page.waitForURL('**/issues/8');
    out['w' + width] = [esc, new URL(page.url()).pathname];
    await ctx.close(); }
"""


@needs_browser
def test_keys_open_enter_and_leave_the_panel(tmp_path):
    """`.` 는 동작 줄, `r` 은 기록 칸으로 — 판이 닫혀 있으면 열고 들어간다. `→` 는 판이 열려 있으면 결정 판 뿌리(없으면 첫 줄)이고,
    닫혀 있으면 Enter 와 같은 곳(행 링크)으로 들어간다(이슈 #20252 판 4). `←` 는 판을 둔 채 그 행으로, `Esc` 는 판 안팎 어디서든 닫고
    그 행으로, `Enter` 는 판이 열려 있어도 행 링크다."""
    lst, pans = _three(), {"7": _panel(7, _BOARD), "8": _panel(8), "9": _panel(9)}
    got = _browse(tmp_path, _KEY_JS, {"page": _page(lst, ui.DECSEND_JS, ui.DECPANEL_JS, ui.FLOW_JS, ui.KBDBASE_JS, ui.KEYS_JS),
                                      "panels": pans})
    for k, n, where in (("focusOnly", None, "issue-8"), ("right", "8", "line8"), ("left", "8", "issue-8"), ("follow", "7", "issue-7"),
                        ("board", "7", "board"), ("boardLeft", "7", "issue-7"), ("dot", "7", "line7"), ("esc", None, "issue-7"),
                        ("dotShut", "7", "line7"), ("escRow", None, "issue-7"), ("r", "7", "log7"), ("escField", None, "issue-7"),
                        ("leftBtn", "7", "issue-7"), ("fast", "8", "line8"), ("rNone", None, "BODY")):
        g = got[k]
        assert (g["panel"], g["open"], g["at"], g["sel"]) == (n, n is not None, where, [f"issue-{n}"] if n else []), (k, g)
    assert got["panels0"] == 0 and got["enter"] == "/issues/7"
    assert got["shut"] == {"issue-8": ["/issues/8", 0], "issue-9": ["/issues/9/talk#s-abcd1234", 0]}
    assert "이 화면에 지금 보이는 글 칸이 없다" in got["rText"]
    got = _browse(tmp_path, _NOKEY_JS, {"page": _page(lst, ui.FLOW_JS, ui.KBDBASE_JS), "panels": pans})
    for w in ("w1280", "w800"):
        esc, path = got[w]
        assert (esc["open"], esc["empty"], esc["at"], path) == (False, True, "issue-8", "/issues/8"), got


_FIND_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
try {
  for (const width of [390, 1280]) for (const q of ['일곱', '여덟', '아홉', '열째']) {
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
    """거르기 칸 Enter(이슈 #20027 리뷰) — 누르면 대화인 행은 본문 링크가 `/talk` 라, 주소 글로 찾으면 숨은 줄(`#launch` 등)이 잡혔다. 두 폭 모두 행 누름과 같은 곳이다(이슈 #20145) — 결정이 사슬의 다른 이슈(6)에
    있는 행(7)은 그 이슈의 결정 카드, 산 세션 행(8)과 세션이 멈춘 안 끝난 행(10)은 대화, 세션 없던 행(9)은 이슈 상세."""
    chain = [{"id": 6, "state": "doing", "done_at": None}, {"id": 7, "state": "doing", "done_at": None}]
    rows = _rows([dict(_issue(7, "doing", title="일곱"), _members=chain), _issue(8, title="여덟"), _issue(9, title="아홉"),
                  _issue(10, title="열째")],
                 dcounts={6: 1}, sess=[_sess(8, "work", "working", bg="bbbb1234")],
                 ffacts={7: {**_fact(7, "doing", sess_n=1), "sid8": "abcd1234"},
                                         8: {**_fact(8, sess_n=1), "sid8": "bbbb1234"}, 9: _fact(9),
                                         10: {**_fact(10, sess_n=1), "sid8": "cccc1234"}})
    assert "/issues/9#launch" in "".join(fv.row_html(r, token="T") for r in rows)     # 잡히면 안 되는 링크가 실제로 있다
    scripts = "".join(f"<script>{s}</script>" for s in (ui.FLOW_JS, ui.FILTERBOX_JS, ui.ISSUEFIND_JS))
    page = (f'<!doctype html><meta charset="utf-8"><style>{ui.CSS}</style>{fv.toolbar("turn")}'
            f'<div>{fv.render_list(rows, token="T", now=NOW)}<div data-pane="detail" hidden></div></div>{scripts}')
    (tmp_path / "p.json").write_text(json.dumps({"page": page}), encoding="utf-8")
    js = tmp_path / "find.mjs"
    js.write_text(_FIND_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    want = {"일곱": "/issues/6/talk#dec", "여덟": "/issues/8/talk#s-bbbb1234", "아홉": "/issues/9",
            "열째": "/issues/10/talk#s-cccc1234"}
    assert json.loads(p.stdout.strip().splitlines()[-1]) == {f"{w} {q}": to for w in (390, 1280) for q, to in want.items()}


# ── 누르면 대화로 바뀌었다는 한 번 알림(이슈 #20027, 앞은 #2417 판단 11) ─────────────────────────

def test_render_page_carries_the_hidden_talk_hint(monkeypatch):
    monkeypatch.setattr(fv, "_build", lambda now: ([], [], "", {}, {}))
    monkeypatch.setattr(fv, "_halts", lambda: [])
    monkeypatch.setattr(fv, "_sink_band", lambda: "")
    page = fv.render_page("T")
    assert fv.talk_hint() in page and fv.TALK_HINT in fv.talk_hint()
    assert fv.talk_hint().startswith('<div class="wf-hint" data-talk-hint hidden><span><span class="wf-how">')
    assert fv.talk_hint().endswith('</span><button type="button" data-hint-x>알았다</button></div>')
    assert fv.TALK_HINT == "세션을 띄운 이슈는 누르면 대화가, 아직 안 띄웠거나 닫힌 이슈는 정보가 열린다."
    assert page.index('<div class="wf-bar">') < page.index("data-talk-hint") < page.index('<div class="wf-cols">')
    # 30초 조각(목록 뿌리) 밖이라 갱신이 다시 그리지 않는다
    assert "data-talk-hint" not in fv.render_list([], token="T")
    assert f"'{fv.HINT_KEY}'" in ui.FLOW_JS and fv.HINT_KEY == "wd:row-values-hint3" and f"'{fv.HINT_KEY_DESK}'" in ui.FLOW_JS


_HINT_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
async function open(opts, broken, pre){
  const ctx = await b.newContext(opts);
  const errs = [];
  if (pre) await ctx.addInitScript((k) => { try { localStorage.setItem(k, '1'); } catch (e) { /* 막힘 */ } }, pre);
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
    out.phoneHow = await page.evaluate(() => [...document.querySelectorAll('[data-talk-hint] .wf-hp, [data-talk-hint] .wf-hd')]
      .filter((e) => e.getBoundingClientRect().width > 0).map((e) => e.className));
    await page.click('[data-hint-x]');
    out.afterX = await shown(page);
    out.stored = await page.evaluate(() => localStorage.getItem('wd:row-values-hint3'));
    out.oldKey = await page.evaluate(() => localStorage.getItem('wd:tap-talk-hint2'));
    await page.reload(); await page.waitForTimeout(50);
    out.again = await shown(page);
    out.errs = errs;
    await ctx.close(); }
  { const { ctx, page, errs } = await open({ viewport: { width: 1280, height: 900 } });
    out.desk = await shown(page);
    out.deskHow = await page.evaluate(() => [...document.querySelectorAll('[data-talk-hint] .wf-hp, [data-talk-hint] .wf-hd')]
      .filter((e) => e.getBoundingClientRect().width > 0).map((e) => e.className));
    await page.click('[data-hint-x]');
    out.deskX = await shown(page);
    out.deskStored = await page.evaluate(() => [localStorage.getItem('wd:row-values-hint-desk2'), localStorage.getItem('wd:row-values-hint3')]);
    await page.reload(); await page.waitForTimeout(50);
    out.deskAgain = await shown(page);
    out.deskText = await page.evaluate(() => document.querySelector('[data-talk-hint] .wf-hd').textContent);
    out.deskErrs = errs;
    await ctx.close(); }
  /* 옛 안내(#20145 `wd:one-list-hint`, #20255 `wd:row-press-hint`)를 닫은 사람 — 글이 바뀌어(#20284) 폰·데스크톱 다 한 번 더 뜬다 */
  { const { ctx, page } = await open({ viewport: { width: 1280, height: 900 } }, false, 'wd:row-press-hint');
    out.deskOld = await shown(page); await ctx.close(); }
  { const { ctx, page } = await open(PHONE, false, 'wd:one-list-hint');
    out.phoneOld = await shown(page); await ctx.close(); }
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
def test_hint_shows_once_on_phone_and_desktop_and_remembers_dismiss(tmp_path):
    """폰과 데스크톱에 한 번 보이고, 「알았다」가 그 폭의 열쇠(폰 `wd:row-values-hint3`, 데스크톱 `wd:row-values-hint-desk2` — 앞 안내의
    `wd:tap-talk-hint2` 와 다르다)에 '1' 을 적어 다시 열어도 안 뜬다. 옛 안내(#20145·#20255 열쇠)를 닫은 사람에게 글이 바뀌어(이슈 #20284)
    폰·데스크톱 다 한 번 더 뜬다. 누르는 법은 폭에 맞는 하나만 보인다. 저장소가 던지면 알림은 보이고 닫으면 그 쪽에서만 숨는다 — 오류 없이."""
    rows = _rows([_issue(7, title="일곱")])
    lst = '<div data-pane="list">' + "".join(fv.row_html(r, token="T") for r in rows) + "</div>"
    hint = fv.talk_hint()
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
    assert got["oldKey"] is None and got["phoneHow"] == ["wf-hp"]
    assert got["desk"] is True and got["deskHow"] == ["wf-hd"] and got["deskX"] is False and got["deskAgain"] is False
    assert got["deskStored"] == ["1", None] and got["deskText"] == fv.HINT_DESK
    assert got["deskOld"] is True and got["phoneOld"] is True
    assert got["brokenFirst"] is True and got["brokenX"] is False
    assert got["errs"] == [] and got["deskErrs"] == [] and got["brokenErrs"] == []


# ── 마지막 탭 기억과 오가는 길(이슈 #20145 판 3 작업 5, r2 8.3·8.4·판단 29 → #20152 판 1 탭 둘 — 작업·내가 할 일) ─────────

_TAB_HEAD = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
/* 그려진 작업 목록을 센다 — 그리기 바로 앞의 rAF 마다 보이는 작업 목록이 있으면 탭 저장소의 수를 올린다(쪽을 바꿔도 남는다) */
const PAINT = () => { const tick = () => { const l = document.querySelector('[data-pane=list][data-tab=work]');
  if (l && getComputedStyle(l).visibility === 'visible' && l.getBoundingClientRect().height > 0)
    try { sessionStorage.setItem('painted', String(+(sessionStorage.getItem('painted') || 0) + 1)); } catch (e) {}
  requestAnimationFrame(tick); }; requestAnimationFrame(tick); };
async function open(o){
  o = o || {};
  const ctx = await b.newContext({ viewport: { width: o.width || 1280, height: 900 }, ...(o.extra || {}) });
  const gets = [], errs = [];
  if (o.broken) await ctx.addInitScript(() => { const no = () => { throw new Error('storage blocked'); };
    Storage.prototype.getItem = no; Storage.prototype.setItem = no; Storage.prototype.removeItem = no; });
  else await ctx.addInitScript(PAINT);
  /* 대기 행은 접이(`wf-sf`, 기본 접힘) 안에 서니 기기 기억으로 펴 둔다 — 행을 눌러 보는 시험이다(이슈 #20361 작업 5) */
  await ctx.addInitScript(() => { try { if (localStorage.getItem('wd.sfold') === null) localStorage.setItem('wd.sfold', 'block stall new'); } catch (e) {} });
  await ctx.route('**/*', async (route) => {
    const u = new URL(route.request().url());
    if (u.origin !== ORIGIN) return route.abort();
    const m = /^\/issues\/(\d+)\/panel$/.exec(u.pathname), mineT = u.searchParams.get('t') === 'mine', doneT = u.searchParams.get('t') === 'done';
    if (u.pathname === '/issues') { gets.push(u.search); if (mineT && o.slow) await new Promise((r) => setTimeout(r, o.slow)); }
    const body = m ? (P.panels[m[1]] || `<div class="wf-panel" data-panel="${m[1]}"><p>패널 ${m[1]}</p></div>`)
      : u.pathname === '/issues' ? (mineT ? P.mine : doneT && P.done ? P.done : (o.work || P.work)) : '<p>쪽</p>';
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body }).catch(() => {});
  });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => errs.push(String(e)));
  if (o.mem) {
    await page.goto(ORIGIN + '/blank');
    await page.evaluate(([k, v]) => localStorage.setItem(k, v), [o.memKey || 'wd.itab', o.mem]);
  }
  await page.goto(ORIGIN + (o.at || '/issues'));
  return { ctx, page, gets, errs };
}
const where = (page) => { const u = new URL(page.url()); return u.pathname + u.search + u.hash; };
const look = (page) => page.evaluate(() => { const p = document.querySelector('[data-pane=detail]');
  return { tab: document.querySelector('[data-pane=list]').getAttribute('data-tab'), open: !p.hidden,
    panel: p.querySelector('[data-panel]')?.getAttribute('data-panel') ?? null, y: Math.round(scrollY),
    mem: localStorage.getItem('wd.itab'), painted: +(sessionStorage.getItem('painted') || 0) }; });
const tabIs = (t) => (u) => u.pathname === '/issues' && (u.searchParams.get('t') === 'mine') === (t === 'mine');
"""
_TAB_JS = _TAB_HEAD + r"""
try {
  /* 기억한 탭 — 기억이 「내가 할 일」이고 맨 /issues(거르기 글 실음)로 들어오면 작업 목록이 한 번도 그려지지 않고 ?t=mine 로 바뀐다 */
  { const { ctx, page, gets, errs } = await open({ mem: 'mine', at: '/issues?q=%EC%9D%BC', slow: 600 });
    await page.waitForURL(tabIs('mine'), { timeout: 8000 }); await page.waitForTimeout(150);
    out.remembered = { at: where(page), ...(await look(page)), gets, errs }; await ctx.close(); }
  /* 맞대 보기 — 기억이 없으면 작업 목록이 그려진다(위 셈이 빈 셈이 아니다). 기억은 안 적는다 */
  { const { ctx, page, gets } = await open({ at: '/issues' }); await page.waitForTimeout(300);
    out.none = { at: where(page), ...(await look(page)), gets }; await ctx.close(); }
  { const { ctx, page, gets } = await open({ mem: 'work' }); await page.waitForTimeout(300);
    out.work = { at: where(page), ...(await look(page)), gets }; await ctx.close(); }
  /* 주소가 기억을 이긴다 — t 가 있으면 그 탭이고 기억을 덮는다 */
  { const { ctx, page, gets } = await open({ mem: 'mine', at: '/issues?t=work' }); await page.waitForTimeout(300);
    out.urlWork = { at: where(page), ...(await look(page)), gets }; await ctx.close(); }
  { const { ctx, page } = await open({ mem: 'work', at: '/issues?t=mine' }); await page.waitForTimeout(300);
    out.urlMine = { at: where(page), ...(await look(page)) }; await ctx.close(); }
  /* 탭을 바꾸면 — 판이 닫히고 맨 위, 쓰던 글은 남는다. 작업 탭으로 돌아올 때 기억 때문에 되튀지 않는다 */
  { const { ctx, page, gets } = await open({});
    await page.click('[data-key="issue-8"] [data-nav-main]');
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="8"]', { timeout: 5000 });
    await page.click('[data-pane=detail] [data-pl=log] > summary');
    await page.fill('[data-pane=detail] [data-pl=log] textarea', '쓰던 글');
    await page.evaluate(() => scrollTo(0, 600));
    out.before = { ...(await look(page)), draft: await page.evaluate(() => window.wdKeep.get('issue-log:8')) };
    await page.click('a[data-wtab=mine]');
    await page.waitForURL(tabIs('mine'), { timeout: 8000 }); await page.waitForTimeout(150);
    out.switched = { at: where(page), ...(await look(page)), draft: await page.evaluate(() => window.wdKeep.get('issue-log:8')) };
    await page.click('a[data-wtab=work]');
    await page.waitForURL(tabIs('work'), { timeout: 8000 }); await page.waitForTimeout(400);
    out.back = { at: where(page), ...(await look(page)), gets };
    await ctx.close(); }
  /* 브라우저 뒤로 가기·새로 고침은 떠난 주소 그대로다 — 기억이 「내가 할 일」이어도 맨 /issues 에서 되튀지 않는다 */
  { const { ctx, page, gets } = await open({});
    await page.click('a[data-wtab=mine]'); await page.waitForURL(tabIs('mine'), { timeout: 8000 });
    await page.goBack(); await page.waitForURL(tabIs('work'), { timeout: 8000 }); await page.waitForTimeout(400);
    out.hist = { at: where(page), ...(await look(page)) };
    await page.evaluate(() => localStorage.setItem('wd.itab', 'mine'));
    await page.reload(); await page.waitForTimeout(400);
    out.reload = { at: where(page), ...(await look(page)), gets };
    await ctx.close(); }
  /* #sel=issue-N 은 그 이슈가 든 탭을 열고 판을 연다 — 기억보다 앞선다 */
  for (const [name, at, mem] of [['selMine', '/issues#sel=issue-2319', null], ['selWork', '/issues?t=mine#sel=issue-8', 'mine'],
                                 ['selUnknown', '/issues#sel=issue-555', null]]) {
    const { ctx, page, gets } = await open(mem ? { mem, at } : { at });
    if (name !== 'selUnknown') await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel]', { timeout: 8000 });
    await page.waitForTimeout(300);
    out[name] = { at: where(page), ...(await look(page)), gets };
    await ctx.close(); }
  /* 탭 줄의 번호가 쪽마다 어긋나도(미리 지은 맨 /issues 는 10분까지 낡는다) 한 번만 건너간다 */
  { const { ctx, page, gets } = await open({ at: '/issues#sel=issue-9999', work: P.stale }); await page.waitForTimeout(800);
    out.stale = { at: where(page), gets }; await ctx.close(); }
  /* 사외 길 — 열쇠에 경로 접두가 붙는다. 접두 없는 열쇠의 기억은 이 콘솔 것이 아니다 */
  { const { ctx, page } = await open({ mem: 'mine', work: P.based }); await page.waitForTimeout(300);
    out.basedOther = where(page); await ctx.close(); }
  { const { ctx, page } = await open({ mem: 'mine', memKey: 'wd.itab/r/x', work: P.based });
    await page.waitForURL(tabIs('mine'), { timeout: 8000 }); out.based = where(page); await ctx.close(); }
  /* 막힌 저장소 — 오류 없이 주소대로 선다 */
  { const { ctx, page, errs } = await open({ broken: true }); await page.waitForTimeout(300);
    out.broken = { at: where(page), errs }; await ctx.close(); }
  /* j/k(판단 29) — 거르는 동안은 끝 「내가 할 일 탭에서 n」 층 행까지 걷고 끝에서 멈춘다. 탭은 저절로 안 바뀐다 */
  { const { ctx, page } = await open({ work: P.filtered }); const seen = [];
    for (let i = 0; i < 6; i++) { await page.keyboard.press('j');
      seen.push(await page.evaluate(() => document.activeElement.closest('[data-key]')?.getAttribute('data-key') ?? null)); }
    out.jk = { seen, at: where(page) }; await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _tab_rows():
    """작업 7·8 과 「내가 할 일」 2319(담당 직접, 세션 없음)."""
    import test_flow_view as tfv
    return _rows([_issue(7, title="일곱"), _issue(8, title="여덟"), tfv._me(2319, title="현장 일곱")])


def _tab_page(rows, tab, *, q="", head="", mines=None, base=""):
    """쪽과 같은 차례 — 머리 줄 탭, 탭 맞춤 스크립트, 목록과 판 자리, 스크립트들. 아래는 스크롤할 자리다."""
    nav = fv.tabs_html(fv.tab_counts(rows), tab, mines=fv.mine_ids(rows) if mines is None else mines, dones=fv.done_ids(rows))
    scripts = (f"<script>{ui.FLOW_JS.based(base)}</script>" + "".join(f"<script>{s}</script>" for s in (ui.KBDBASE_JS, ui.KEYS_JS, ui.FRESH_JS, ui.KEEP_JS)))
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">{head}<style>{ui.CSS}</style>'
            f'{nav}{fv.tab_fit()}<div class="wf-cols">{fv.render_list(rows, token="T", now=NOW, tab=tab, q=q)}{fv.FOLD_OPEN_JS}{fv.DETAIL_SLOT}</div>'
            f'<div style="height:3000px"></div>{scripts}')


def _browse_tab(tmp_path, data):
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    js = tmp_path / "tab.mjs"
    js.write_text(_TAB_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_last_tab_is_remembered_and_the_ways_back_keep_the_tab(tmp_path):
    """작업 5(r2 8.3·8.4·16절, 판단 29 → #20152 판 1 탭 둘) — 기억(`wd.itab` + `WD_BASE`)이 「내가 할 일」이면 맨 `/issues` 는 작업 목록을
    한 번도 안 그리고 `?t=mine`(거르기 글을 지킨다)로 바뀐다. 주소의 `t` 가 기억을 이기고 덮는다. 탭을 바꾸면 판이 닫히고 맨 위, 쓰던 글은 남는다.
    뒤로 가기·새로 고침은 떠난 주소 그대로다. `#sel=issue-N` 은 그 이슈가 든 탭을 열고 판을 연다. j/k 는 보이는 행만 걷는다."""
    rows = _tab_rows()
    assert [fv.tab_of(r) for r in rows if r["iid"] == 2319] == ["mine"]
    panels = {"8": f'<div class="wf-panel" data-panel="8"><div class="wf-dh">#8{fv.PANEL_X}</div>{fv._log_line("T", 8, False, "")}</div>'}
    work = _tab_page(rows, "work")
    data = {"work": work, "mine": _tab_page(rows, "mine"), "panels": panels,
            "stale": _tab_page(rows, "work", mines=[2319, 9999]),
            "based": work.replace("<style>", "<script>window.WD_BASE='/r/x'</script><style>", 1),
            "filtered": _tab_page(rows, "work", q="일곱")}
    got = _browse_tab(tmp_path, data)
    r = got["remembered"]
    assert (r["at"], r["tab"], r["mem"], r["errs"]) == ("/issues?t=mine&q=%EC%9D%BC", "mine", "mine", []), r
    assert r["painted"] == 0 and r["gets"] == ["?q=%EC%9D%BC", "?t=mine&q=%EC%9D%BC"], r
    assert got["none"]["painted"] > 0 and (got["none"]["at"], got["none"]["mem"], got["none"]["gets"]) == ("/issues", None, [""])
    assert (got["work"]["at"], got["work"]["mem"], got["work"]["gets"]) == ("/issues", "work", [""])
    assert (got["urlWork"]["at"], got["urlWork"]["tab"], got["urlWork"]["mem"]) == ("/issues?t=work", "work", "work")
    assert (got["urlMine"]["tab"], got["urlMine"]["mem"]) == ("mine", "mine")
    b, s, k = got["before"], got["switched"], got["back"]
    assert (b["open"], b["panel"]) == (True, "8") and b["y"] > 0 and b["draft"]["v"] == {"text": "쓰던 글"}, b
    assert (s["at"], s["tab"], s["open"], s["panel"], s["y"], s["mem"]) == ("/issues?t=mine", "mine", False, None, 0, "mine"), s
    assert s["draft"] == b["draft"]
    assert (k["at"], k["tab"], k["mem"], k["y"]) == ("/issues", "work", "work", 0) and k["gets"] == ["", "?t=mine", ""], k
    assert (got["hist"]["at"], got["hist"]["tab"], got["hist"]["mem"]) == ("/issues", "work", "work"), got["hist"]
    assert (got["reload"]["at"], got["reload"]["tab"]) == ("/issues", "work") and "?t=mine" not in got["reload"]["gets"][2:], got
    sf, sw, su = got["selMine"], got["selWork"], got["selUnknown"]
    assert (sf["at"], sf["tab"], sf["open"], sf["panel"], sf["mem"]) == ("/issues?t=mine#sel=issue-2319", "mine", True, "2319", "mine"), sf
    assert (sw["at"], sw["tab"], sw["open"], sw["panel"], sw["mem"]) == ("/issues#sel=issue-8", "work", True, "8", "work"), sw
    assert (su["at"], su["tab"], su["open"], su["gets"]) == ("/issues#sel=issue-555", "work", False, [""]), su
    assert got["stale"]["gets"] == ["", "?t=mine"] and got["stale"]["at"] == "/issues?t=mine#sel=issue-9999", got["stale"]
    assert got["basedOther"] == "/issues" and got["based"] == "/issues?t=mine"
    assert got["broken"] == {"at": "/issues", "errs": []}
    jk = got["jk"]
    assert jk["at"] == "/issues" and "issue-2319" in jk["seen"] and jk["seen"][-1] == "issue-2319", jk
    assert jk["seen"].index("issue-7") < jk["seen"].index("issue-2319")


_TAB_MINE_JS = _TAB_HEAD + r"""
try {
  /* 기억이 「내가 할 일」이고 맨 /issues 를 새로 열면 ?t=mine 으로 바뀐다(작업 목록을 그리지 않는다) */
  { const { ctx, page, gets, errs } = await open({ mem: 'mine' });
    await page.waitForURL((u) => u.searchParams.get('t') === 'mine', { timeout: 8000 }); await page.waitForTimeout(150);
    out.remembered = { at: where(page), ...(await look(page)), gets, errs }; await ctx.close(); }
  /* #sel=issue-N 이 「내가 할 일」 행이면(data-mineids) 그 탭 주소로 — 기억보다 앞선다 */
  { const { ctx, page, gets } = await open({ at: '/issues#sel=issue-5' });
    await page.waitForURL((u) => u.searchParams.get('t') === 'mine', { timeout: 8000 }); await page.waitForTimeout(300);
    out.sel = { at: where(page), ...(await look(page)), gets }; await ctx.close(); }
  /* 주소 t=work 가 기억(mine)을 이기고 덮는다 */
  { const { ctx, page } = await open({ mem: 'mine', at: '/issues?t=work' }); await page.waitForTimeout(300);
    out.urlWork = { at: where(page), ...(await look(page)) }; await ctx.close(); }
  /* 주소 t=mine 이면 기억이 mine 이 된다 */
  { const { ctx, page } = await open({ mem: 'work', at: '/issues?t=mine' }); await page.waitForTimeout(300);
    out.urlMine = { at: where(page), ...(await look(page)) }; await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_tab_fit_knows_the_mine_tab(tmp_path):
    """탭 맞춤(이슈 #20152 판 1 작업 2) — 기억 `mine` 이고 맨 `/issues` 를 새로 열면 `?t=mine`, `#sel=issue-5` 이고 탭 줄 `data-mineids="5"`
    면 `?t=mine#sel=issue-5`, 주소 `t=work` 면 기억이 `work` 로 덮인다."""
    import test_flow_view as tfv
    rows = _rows([_issue(7, title="일곱"), tfv._me(5, title="직접 다섯"), _issue(2319, title="현장", tags="기술지원")])
    assert fv.mine_ids(rows) == [5]
    data = {"work": _tab_page(rows, "work"), "mine": _tab_page(rows, "mine"), "panels": {}}
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    js = tmp_path / "tab.mjs"
    js.write_text(_TAB_MINE_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    r = got["remembered"]
    assert (r["at"], r["tab"], r["mem"], r["painted"], r["errs"]) == ("/issues?t=mine", "mine", "mine", 0, []), r
    assert r["gets"] == ["", "?t=mine"], r
    s = got["sel"]
    assert (s["at"], s["tab"], s["mem"]) == ("/issues?t=mine#sel=issue-5", "mine", "mine"), s
    assert (got["urlWork"]["at"], got["urlWork"]["tab"], got["urlWork"]["mem"]) == ("/issues?t=work", "work", "work")
    assert (got["urlMine"]["at"], got["urlMine"]["tab"], got["urlMine"]["mem"]) == ("/issues?t=mine", "mine", "mine")


_TAB_DONE_JS = _TAB_HEAD + r"""
try {
  /* 기억이 「끝남」이고 맨 /issues 를 새로 열면 ?t=done 으로 바뀐다(작업 목록을 그리지 않는다) */
  { const { ctx, page, gets, errs } = await open({ mem: 'done' });
    await page.waitForURL((u) => u.searchParams.get('t') === 'done', { timeout: 8000 }); await page.waitForTimeout(150);
    out.remembered = { at: where(page), ...(await look(page)), gets, errs }; await ctx.close(); }
  /* #sel=issue-N 이 「끝남」 행이면(data-doneids) 그 탭 주소로 — 기억보다 앞선다 */
  { const { ctx, page } = await open({ at: '/issues#sel=issue-9', mem: 'mine' });
    await page.waitForURL((u) => u.searchParams.get('t') === 'done', { timeout: 8000 }); await page.waitForTimeout(300);
    out.sel = { at: where(page), ...(await look(page)) }; await ctx.close(); }
  /* 맨 /issues#wf-g-done 은 기억과 상관없이 ?t=done 이고 해시는 지운다 — 기억이 work 여도, 없어도, mine 이어도 */
  for (const [name, mem] of [['hashWork', 'work'], ['hashNone', null], ['hashMine', 'mine']]) {
    const { ctx, page } = await open(mem ? { mem, at: '/issues#wf-g-done' } : { at: '/issues#wf-g-done' });
    await page.waitForURL((u) => u.searchParams.get('t') === 'done', { timeout: 8000 }); await page.waitForTimeout(300);
    out[name] = { at: where(page), ...(await look(page)) }; await ctx.close(); }
  /* 작업 탭 구획 해시(알림 링크 #wf-g-me 따위)는 기억(done·mine)을 따르지 않고 작업 탭에 선다, 기억은 그대로 */
  for (const [name, mem] of [['secDone', 'done'], ['secMine', 'mine']]) {
    const { ctx, page } = await open({ mem, at: '/issues#wf-g-me' }); await page.waitForTimeout(400);
    out[name] = { at: where(page), ...(await look(page)) }; await ctx.close(); }
  /* 주소 t=done 이 기억(mine)을 이기고 덮는다. 그 쪽의 조각 주소(fq)는 t=done 을 싣는다 */
  { const { ctx, page } = await open({ mem: 'mine', at: '/issues?t=done' }); const flows = [];
    page.on('request', (r) => { const u = new URL(r.url()); if (u.pathname === '/issues/flow') flows.push(u.search); });
    await page.waitForTimeout(300);
    await page.evaluate(() => window._wfRefresh && window._wfRefresh()); await page.waitForTimeout(500);
    out.urlDone = { at: where(page), ...(await look(page)), flows }; await ctx.close(); }
  /* 걷은 기억(field)은 지우고 끝남 기억은 남긴다 */
  { const { ctx, page } = await open({ mem: 'done', at: '/issues?t=done' }); await page.waitForTimeout(300);
    out.keepMem = (await look(page)).mem; await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_tab_fit_knows_the_done_tab(tmp_path):
    """탭 맞춤(이슈 #20361 4절·7.1) — 기억 `done` 이고 맨 `/issues` 를 새로 열면 `?t=done`, `#sel=issue-9` 이고 탭 줄 `data-doneids="9"` 면 기억이
    무엇이든 `?t=done#sel=issue-9`, 맨 `/issues#wf-g-done` 은 기억과 상관없이 `?t=done`(해시 없음), 주소 `t=done` 이면 기억이 `done` 으로 덮이고
    조각 주소(`fq`)가 `t=done` 을 싣는다."""
    import test_flow_view as tfv
    rows = _rows([_issue(7, title="일곱"), _issue(9, "done", title="아홉", done_at="2026-10-14T10:00:00"), tfv._me(5, title="직접 다섯")])
    assert fv.done_ids(rows) == [9] and fv.mine_ids(rows) == [5] and fv.list_tab(next(r for r in rows if r["iid"] == 9)) == "done"
    data = {"work": _tab_page(rows, "work"), "mine": _tab_page(rows, "mine"), "done": _tab_page(rows, "done"), "panels": {}}
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    js = tmp_path / "tab.mjs"
    js.write_text(_TAB_DONE_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    r = got["remembered"]
    assert (r["at"], r["tab"], r["mem"], r["painted"], r["errs"]) == ("/issues?t=done", "done", "done", 0, []), r
    assert r["gets"] == ["", "?t=done"], r
    assert (got["sel"]["at"], got["sel"]["tab"], got["sel"]["mem"]) == ("/issues?t=done#sel=issue-9", "done", "done"), got["sel"]
    for k in ("hashWork", "hashNone", "hashMine"):
        assert (got[k]["at"], got[k]["tab"], got[k]["mem"]) == ("/issues?t=done", "done", "done"), (k, got[k])
    for k, mem in (("secDone", "done"), ("secMine", "mine")):
        assert (got[k]["at"], got[k]["tab"], got[k]["mem"]) == ("/issues#wf-g-me", "work", mem), (k, got[k])
    u = got["urlDone"]
    assert (u["at"], u["tab"], u["mem"]) == ("/issues?t=done", "done", "done") and u["flows"] and all("t=done" in f for f in u["flows"]), u
    assert got["keepMem"] == "done"


# ── 걷은 기술지원 탭의 기억(이슈 #20243 판 3 작업 13 — #20145 판 3 작업 5 의 `wd.itab`, #20152 판 1 탭 둘) ─────────

_OLDTAB_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
async function open(o){
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  const gets = [], errs = [];
  await ctx.route('**/*', async (route) => {
    const u = new URL(route.request().url());
    if (u.origin !== ORIGIN) return route.abort();
    if (u.pathname === '/issues') gets.push(u.search);
    const body = u.pathname === '/issues' ? (o.page || P.page) : '<p>쪽</p>';
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body }).catch(() => {});
  });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => errs.push(String(e)));
  await page.goto(ORIGIN + '/blank');
  await page.evaluate((kv) => { kv.forEach(([k, v]) => localStorage.setItem(k, v)); sessionStorage.setItem('wd.itab.hop', '#sel=issue-1'); },
                      o.mem || []);
  await page.goto(ORIGIN + (o.at || '/issues'));
  await page.waitForTimeout(300);
  return { ctx, page, gets, errs };
}
const look = (page) => page.evaluate(() => ({ at: location.pathname + location.search + location.hash,
  mem: localStorage.getItem('wd.itab'), based: localStorage.getItem('wd.itab/r/x'), hop: sessionStorage.getItem('wd.itab.hop'),
  shown: getComputedStyle(document.querySelector('[data-pane=list]')).visibility,
  keys: [...document.querySelectorAll('[data-pane=list] [data-nav-item]')].map((x) => x.getAttribute('data-key')) }));
try {
  /* 기억이 기술지원인 기기 — 맨 /issues 가 기술지원 목록으로 튀지 않고 작업 목록을 그리며 그 기억을 지운다 */
  { const { ctx, page, gets, errs } = await open({ mem: [['wd.itab', 'field']] });
    out.field = { ...(await look(page)), gets, errs }; await ctx.close(); }
  /* 사외 길 — 열쇠에 경로 접두가 붙은 기억은 그 콘솔이 지운다 */
  { const { ctx, page, errs } = await open({ mem: [['wd.itab/r/x', 'field']], page: P.based });
    out.based = { ...(await look(page)), errs }; await ctx.close(); }
  /* j/k(판단 29) — 거르는 동안은 끝 「조수·기술지원에서 n」 층 행까지 걷고 끝에서 멈춘다 */
  { const { ctx, page } = await open({ page: P.filtered }); const seen = [];
    for (let i = 0; i < 6; i++) { await page.keyboard.press('j');
      seen.push(await page.evaluate(() => document.activeElement.closest('[data-key]')?.getAttribute('data-key') ?? null)); }
    out.jk = { seen }; await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _oldtab_page(rows, *, q="", base=""):
    """쪽과 같은 차례(`_tab_page`, 작업 탭) — 머리 줄 탭 둘과 탭 맞춤 스크립트가 선다."""
    return _tab_page(rows, "work", q=q, base=base)


@needs_browser
def test_old_tab_memory_dropped(tmp_path):
    """판 3 착지 뒤 `localStorage['wd.itab']='field'` 가 남은 기기(Review Focus 5) — 맨 `/issues` 는 기술지원 쪽으로 튀지 않고(주소를
    바꾸지 않는다 — `/issues` 받기가 한 번뿐이다) 작업 목록을 그리며, 실릴 때 그 기억(사외 길은 경로 접두 열쇠)을 지운다(#20152 판 1 — 지금
    탭 `work`·`mine` 기억만 남는다). 건너간 해시 열쇠는 탭 맞춤이 건너가지 않을 때 지운다. j/k 는 거르는 동안 끝 층 행까지 걷는다."""
    rows = _rows([_issue(7, title="일곱"), _issue(8, title="여덟"), _issue(2319, title="현장 일곱", tags="기술지원")])
    page = _oldtab_page(rows)
    data = {"page": page, "based": _oldtab_page(rows, base="/r/x"),
            "filtered": _oldtab_page(rows, q="일곱")}
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    js = tmp_path / "oldtab.mjs"
    js.write_text(_OLDTAB_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    f = got["field"]
    assert (f["at"], f["mem"], f["hop"], f["shown"], f["gets"], f["errs"]) == ("/issues", None, None, "visible", [""], []), f
    assert sorted(k for k in f["keys"] if k.startswith("issue-")) == ["issue-7", "issue-8"], f
    assert (got["based"]["based"], got["based"]["at"], got["based"]["errs"]) == (None, "/issues", []), got["based"]
    jk = got["jk"]
    assert "issue-2319" in jk["seen"] and jk["seen"][-1] == "issue-2319", jk
    assert jk["seen"].index("issue-7") < jk["seen"].index("issue-2319")


# ── 거르기 끝 층의 조수 행 누름(이슈 #20243 판 3 작업 12) ─────────────────────────────

_SEC_JS = r"""
  /* 창 손 대역 — 조수 창을 짓는 문서인 꼴(host)과 연 열쇠를 적는 open */
  const stub = "window.wdSecWin = {host: () => true, open: (how, o) => { window.__opened = [how, o.repo]; return true; }};";
  { const { ctx, page, gets } = await open(1280);
    await page.evaluate(stub);
    await page.click(go('issue-8'));
    await page.waitForTimeout(300);
    out.sec = { ...(await state(page)), opened: await page.evaluate(() => window.__opened || null), panels: panels(gets) };
    /* 임시 조수 행은 열쇠가 없다 — 숨긴 창 행이라 한 번 누름이 판 없이 그 대화로 간다(판 3 리뷰 Minor 1) */
    await page.click(go('issue-9'));
    await page.waitForURL((u) => u.pathname === '/issues/9/talk', { timeout: 5000 });
    out.temp = { path: new URL(page.url()).pathname };
    await ctx.close(); }
  /* 창을 짓는 문서가 없으면(창 모드 문서) 조수 행은 링크대로 그 대화로 간다 */
  { const { ctx, page } = await open(1280);
    await page.click(go('issue-8'));
    await page.waitForURL((u) => u.pathname === '/issues/8/talk', { timeout: 5000 });
    out.nowin = { path: new URL(page.url()).pathname };
    await ctx.close(); }
"""


@needs_browser
def test_hidden_layer_secretary_row_opens_the_window(tmp_path):
    """거르기 끝 층(`flow_view.HIDDEN_HEAD`)의 조수 행(`data-sec-repo`)은 한 번 누르면 조수 창을 그 열쇠로 연다(판 없음, 쪽 그대로).
    임시 조수 행은 열쇠가 없어 보통 행처럼 판·두 번 누름이 대화다. 창 손이 없으면 조수 행도 판을 연다."""
    rows = _rows([_issue(7, title="현장 작업"), _issue(8, title="[조수] 현장", tags="조수,repo:edge"),
                  _issue(9, title="현장 임시", tags="임시조수")],
                 sess=[_sess(n, "wait", "ask", bg=f"{n}bcd1234") for n in (7, 8, 9)])
    lst = fv.render_list(rows, token="T", now=NOW, q="현장")
    assert 'data-sec-open="8" data-sec-repo="edge"' in lst and 'data-sec-open="9"' in lst
    got = _browse(tmp_path, _SEC_JS, {"page": _page(lst, ui.FLOW_JS)})
    assert got["sec"]["opened"] == ["click", "edge"] and got["sec"]["panels"] == [] and got["sec"]["path"] == "/issues", got
    assert got["temp"] == {"path": "/issues/9/talk"}, got
    assert got["nowin"] == {"path": "/issues/8/talk"}, got


_NARROW_JS = r"""
  /* 좁은 꼴 행 — 꼬리 끝 글이 보이나(잘린 오른쪽이나 셋째 줄 밑이면 안 보인다), 행 본문 높이 */
  const look = (page) => page.evaluate(() => Object.fromEntries([...document.querySelectorAll('[data-key^="issue-"]')].map((r) => {
    const a = r.querySelector('[data-nav-main]').getBoundingClientRect(), st = r.querySelector('.wf-st'), sb = st.getBoundingClientRect();
    const rg = document.createRange(), txt = [...st.querySelectorAll('*'), st].flatMap((e) => [...e.childNodes])
      .filter((n) => n.nodeType === 3 && /\d+일째/.test(n.textContent))[0];
    let tail = null;
    if (txt) { const i = txt.textContent.search(/\d+일째/); rg.setStart(txt, i); rg.setEnd(txt, txt.textContent.length);
      const b = rg.getBoundingClientRect(); tail = b.right <= sb.right + 0.5 && b.bottom <= sb.bottom + 0.5 && b.width > 0; }
    return [r.getAttribute('data-key'), { h: Math.round(a.height * 100) / 100, tail, lines: Math.round(sb.height / 18) }]; })));
  for (const [name, w, extra] of [['phone', 390, PHONE], ['w768', 768, null]]) {
    const { ctx, page } = await open(w, extra);
    out[name] = await look(page);
    /* 꼬리가 폭을 넘는 최근 끝남 후속 줄 행 — 라이브 사본에서 93 이 된 경우(받아들임 측정 규칙 3) */
    await page.evaluate(() => { const st = document.querySelector('[data-key="issue-1"] .wf-st');
      st.append(' · 끝남 배포 확인 기다림 길게 길게 길게 길게 길게 길게 길게 길게 길게'); });
    out[name + 'Long'] = (await look(page))['issue-1'];
    await ctx.close(); }
"""


@needs_browser
def test_narrow_recheck_row_keeps_days_and_followup_row_height(tmp_path):
    """좁은 꼴(이슈 #20284) — 까닭이 챙길 차례뿐인 행은 꼬리가 두 줄로 가도 「n일째」가 보인다(이슈 #20147 판단 7 「앞뒤는 남고 가운데만
    준다」 — 기다리는 것이 둘째 줄로 간다). 폰의 최근 끝남 후속 줄 행은 75 이하(2.3절 — 틈은 제목 밑 하나)."""
    import datetime as dt
    import test_recheck_flow as trf
    from test_flow_page import _closed
    rc = trf._rows([trf.rc_issue(9, at="2026-12-01", since="2026-10-20",
                                 note="제품 담당 확인 회신 기다림 길게 길게 길게 — 담당자 휴가 뒤 다시")])
    assert rc[0]["rc_only"] and "50일째" in fv.row_tail(rc[0])
    done = _rows([_closed(1), _issue(2)], followups={1: [(2, "부모 연결")]}, ffacts={1: _fact(1, "done", rep_n=1), 2: _fact(2)})
    assert fv._has_fu(next(r for r in done if r["iid"] == 1))
    lst = ('<div class="wf-list lite" data-pane="list"><section class="wf-b"><div class="wf-bl">'
           + "".join(fv.row_html(r, token="T") for r in rc + done) + "</div></section></div>")
    got = _browse(tmp_path, _NARROW_JS, {"page": _page(lst, ui.FLOW_JS)})
    for w in ("phone", "w768"):
        assert got[w]["issue-9"]["tail"] is True, (w, got[w])
    # A3 둘째 줄 꼴(이슈 #20361 판단 5) — 꼬리는 한 줄(높이 18)에 가두고 넘친 값은 길게 누름 값 표에 둔다, 폰도 768 창도 행은 48
    assert (got["phone"]["issue-9"]["lines"], got["phone"]["issue-9"]["h"]) == (1, 48), got
    assert (got["w768"]["issue-9"]["lines"], got["w768"]["issue-9"]["h"]) == (1, 48), got
    assert got["phone"]["issue-1"]["h"] == 48, got
    # 꼬리가 폭을 넘어도 후속 줄 행은 세 줄 그대로 — 꼬리는 한 줄 말줄임이다(2.3절 「3줄」, 넘친 값은 길게 누름 값 표)
    assert (got["phoneLong"]["lines"], got["phoneLong"]["h"]) == (1, got["phone"]["issue-1"]["h"]), got
    assert got["w768Long"]["lines"] == 1, got
