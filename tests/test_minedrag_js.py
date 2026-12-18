"""「내가 할 일」 탭 가로 보기와 끌어 옮기기(이슈 #20152 판 1 작업 6) — 실제 브라우저에서 web/minedrag.js 를 진짜 판 꼴
(`flow_view.render_list(tab="mine")`, 도구줄 `flow_view.toolbar(lead=mine_view.view_toggle())`)로 돌린다. 옮기기는 가짜 라우트
(`/issues/<id>/move`·`/issues/pin-order`·`/issues/flow`·`/issues/<id>/panel`)가 받는다.

- 「세로 · 가로」는 기기가 기억하고, 목록 폭 900px 밑이면 「가로」가 꺼진 채 세로다.
- 마우스는 행 어디든 누르고 4px 이면 든다 — 아래 네 칸과 그 위 한 줄, 든 행은 비고 판은 `.dnd` 로 30초 갱신을 미룬다.
- 놓으면 `_mineMove`(web/minememo.js) 하나로 `/move` — 칸 밖·Esc·꺼진 칸·그새 바뀜·저장 실패는 제자리.
- 가로에서는 갈래 칸에 바로 놓고, `h`·`l` 이 옆 칸으로 보낸다. 판의 「옮기기」 단추도 같은 길이다.
- 고정 손잡이 끌기는 차례만 바꾼다. 폰은 길게 눌러 들고, 그대로 떼면 시트다. 작업 탭의 길게 누름은 시트 그대로.
Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길). 이름은 모두 지어낸 것이다."""
import json
import os
import subprocess

import flow_view as fv
import mine
import mine_view
import ui
from test_decpanel_js import PW, needs_browser
from test_flow_page import _issue, _rows as _work_rows
from test_mine_view import NOW, _log, _me, _mrows
from test_minememo_js import _SHELL

_LIB = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
const PHONE = { hasTouch: true, isMobile: true };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
/* P.after: 옮긴 뒤 받을 목록(없으면 P.list) · opt.move: 'ok'(기본) | 'stale'(409 그새 바뀜) | 'fail'(500, 글 아님) · opt.page: 여는 쪽 열쇠 · opt.view: 미리 적어 둘 보기 기억 */
async function open(width, extra, opt){
  opt = opt || {};
  const ctx = await b.newContext({ viewport: { width, height: opt.height || 800 }, ...(extra || {}) });
  await ctx.addInitScript(() => { try { if (localStorage.getItem('wd.sfold') === null) localStorage.setItem('wd.sfold', 'block stall new'); } catch (e) {} });   /* 대기 접이는 펴 둔다(이슈 #20361 작업 5) */
  const posts = [], gets = [];
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    const body = req.postData() || '', f = new URLSearchParams(body);
    const json = (status, o) => route.fulfill({ status, contentType: 'text/html; charset=utf-8', body: JSON.stringify(o) });
    const html = (h) => route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: h });
    if (u.pathname === '/webpush/seen') return json(200, { ok: true });
    if (req.method() === 'POST') {
      posts.push({ path: u.pathname, f: Object.fromEntries(f) });
      if (u.pathname === '/issues/pin-order') return route.fulfill({ status: 200, contentType: 'text/plain', body: 'ok' });
      if (/^\/issues\/\d+\/move$/.test(u.pathname)) {
        if (f.get('undo') === '1') return json(200, { ok: true, said: '되돌렸다', stays: 'todo', updated: 'w2' });
        if (opt.move === 'stale') return json(409, { ok: false, stale: true, said: '그새 바뀌었다. 새 목록을 받았다' });
        if (opt.move === 'fail') return route.fulfill({ status: 500, contentType: 'text/html', body: 'boom' });
        return json(200, { ok: true, said: '옮겼다', stays: f.get('to'), updated: 'w1',
          undo: { undo: '1', gal: 'todo', pin: '0', pin_rank: '', lid: 77, was: 'w1' } });
      }
      return json(404, { ok: false, said: '없는 길' });
    }
    gets.push(u.pathname + u.search);
    if (u.pathname === '/issues/flow') return html(P.after && posts.length ? P.after : P.list);
    const pm = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    if (pm) return html(P.panels[pm[1]] || `<div class="wf-panel" data-panel="${pm[1]}"><button type="button" data-wf-close>x</button></div>`);
    if (u.pathname === '/issues') return html(P[opt.page || 'page']);
    return html(`<p>쪽 ${u.pathname}</p>`);
  });
  if (opt.view) await ctx.addInitScript((v) => { try { localStorage.setItem('wd.mine.view', v); } catch (e) {} }, opt.view);
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/issues');
  await page.addStyleTag({ content: '.msr{width:1.2em;overflow:hidden}' });   /* 글꼴이 없어 아이콘 이름 글자가 옆 단추 위로 넘친다(필터 메뉴 단추, 이슈 #20525) */
  await page.waitForTimeout(150);
  return { ctx, page, posts, gets };
}
const sent = (posts, path) => posts.filter((p) => p.path === path).map((p) => p.f);
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.toast');
  return t ? [t.querySelector('span').textContent, [...t.querySelectorAll('button')].map((x) => x.textContent)] : null; });
const mid = (page, sel) => page.$eval(sel, (el) => { el.scrollIntoView({ block: 'nearest' }); const r = el.getBoundingClientRect();
  return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)]; });
/* 행 n 의 제목 글(행 본문 링크 안)을 잡는 자리 */
const grab = (page, n) => mid(page, `[data-mine-iid="${n}"] [data-lp-t]`);
const dock = (page) => page.evaluate(() => { const d = document.querySelector('[data-mb-dock]');
  if (!d) return null;
  const l = d.querySelector('[data-mb-line]');
  return { line: l ? l.textContent : null, live: l ? l.getAttribute('aria-live') : null, bottom: Math.round(d.getBoundingClientRect().bottom),
    cells: [...d.querySelectorAll('[data-mb-drop]')].map((c) => [c.getAttribute('data-mb-drop'), c.textContent, c.classList.contains('off')]) }; });
const lifted = (page) => page.evaluate(() => ({ dnd: !!document.querySelector('[data-mine-board].dnd'),
  lift: [...document.querySelectorAll('.mb-lift[data-mine-iid]')].map((r) => r.getAttribute('data-mine-iid')),
  ghost: !!document.querySelector('.mb-ghost') }));
const mv = (page, n) => page.$eval(`[data-mine-iid="${n}"]`, (r) => JSON.parse(r.getAttribute('data-mv')));
const secOf = (page, n) => page.$eval(`[data-mine-iid="${n}"]`, (r) => r.closest('[data-mb-sec]').getAttribute('data-mb-sec'));
const paneOpen = (page) => page.$eval('[data-pane=detail]', (p) => !p.hidden);
const scrolled = (page) => page.evaluate(() => Math.round(window.scrollY));
/* 마우스로 행 n 을 들고(6px) 놓을 자리(선택자, 아니면 [x, y])까지 옮긴다 — 놓기 전에 then(page) 를 부른다 */
async function carry(page, n, to, then){
  const [x, y] = await grab(page, n);
  await page.mouse.move(x, y); await page.mouse.down();
  await page.mouse.move(x + 3, y + 3, { steps: 2 }); await page.mouse.move(x + 6, y + 4, { steps: 2 });
  const [tx, ty] = typeof to === 'string' ? await page.$eval(to, (el) => { const r = el.getBoundingClientRect();
    return [Math.round(r.left + r.width / 2), Math.round(r.top + Math.min(r.height / 2, 20))]; }) : to;
  await page.mouse.move(tx, ty, { steps: 8 });
  const seen = then ? await then(page) : null;
  await page.mouse.up();
  return seen;
}
/* 폰 — CDP 터치(tests/test_pinsort_js.py 의 꼴) */
async function touch(ctx, page){
  const cdp = await ctx.newCDPSession(page);
  return {
    down: (x, y) => cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y, id: 1 }] }),
    move: (x, y) => cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x, y, id: 1 }] }),
    up: () => cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }),
  };
}
const sheetOn = (page) => page.evaluate(() => { const s = document.querySelector('.sheet'); return !!s && s.classList.contains('on'); });
"""


def _browse(tmp_path, body, data):
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    js = tmp_path / "scene.mjs"
    js.write_text(_LIB.replace("__PW__", os.path.join(PW, "index.mjs")) + "try {\n" + body
                  + "\n} finally { await b.close(); }\nconsole.log(JSON.stringify(out));\n", encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _rows():
    """지금 할 것 1·7(날짜 없는 고정 둘 — 고정 손잡이), 할 일 2·3·5, 정할 것 4, 기다리는 것 6."""
    return _mrows([_me(1, title="견적서 보내기", pinned=1, pin_rank=1), _me(7, title="계약서 검토", pinned=1, pin_rank=2),
                   _me(2, title="회의록 정리"), _me(3, title="자료 정리"), _me(5, title="방문 일정"),
                   _me(4, title="도입 여부", tags=mine.TAG_DECIDE), _me(6, title="회신 대기", tags=mine.TAG_WAIT)],
                  {1: {"logs": [_log(11, "2026-10-13T09:00:00", "견적 금액 확인함")]}})


def _panel(row):
    """판 조각 — 서버 판(`render_panel`)의 「옮기기」 줄(`_move_line`)만 실은 꼴."""
    iid = row["iid"]
    return (f'<div class="wf-panel" data-panel="{iid}"><div class="wf-pb" data-wf-body><div class="wf-dh">'
            f'<button type="button" data-wf-close>x</button></div><div class="wf-ls">{fv._move_line(row, fv._NAV)}</div></div></div>')


def _page(lst, *, mine_tab=True):
    """쪽과 같은 차례 — 도구줄(내가 할 일 탭이면 보기 단추와 처음 한 번 안내), 손맛·흐름·고정 손잡이·밀기 엔진 뒤에 「내가 할 일」 두 스크립트,
    그 뒤 셸 번들(키 바탕·키 층·시트). 작업 탭 쪽도 끌기 스크립트를 싣는다 — 탭 밖에서 길게 누름이 그대로인지 잰다."""
    js = [ui.FEEL_JS, ui.FLOW_JS, ui.PINSORT_JS, ui.SWIPE_JS, ui.MINEMEMO_JS, ui.MINEDRAG_JS, ui.KBDBASE_JS, ui.KEYS_JS, ui.SHEET_JS]
    scripts = "".join(f"<script>{s}</script>" for s in js)
    bar = fv.toolbar("turn", lead=mine_view.view_toggle() if mine_tab else "") + (mine_view.drag_hint() if mine_tab else "")
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>{ui.CSS}</style>'
            f'{bar}<div class="wf-cols">{lst}{fv.FOLD_OPEN_JS}{fv.WSEG_JS}{fv.DETAIL_SLOT}</div>{_SHELL}{scripts}')


def _data(rows=None, **more):
    rows = rows or _rows()
    lst = fv.render_list(rows, token="T", now=NOW, tab="mine")
    assert "data-mine-board" in lst and "data-pinsort" in lst
    panels = {str(r["iid"]): _panel(r) for r in rows if r.get("mb")}
    return {"page": _page(lst), "list": lst, "panels": panels, **more}


_VIEW_JS = r"""
  { const { ctx, page } = await open(1440);
    const lanes = () => page.evaluate(() => ['wait', 'todo', 'decide'].map((k) =>
      Math.round(document.querySelector(`[data-mb-sec="${k}"]`).getBoundingClientRect().top)));
    const btns = () => page.evaluate(() => [...document.querySelectorAll('[data-mb-vw]')].map((x) =>
      [x.textContent.trim(), x.getAttribute('aria-pressed'), x.getAttribute('aria-disabled'), x.getAttribute('title')]));
    out.before = { horiz: await page.$('[data-mine-board].horiz') !== null, lanes: await lanes(), btns: await btns() };
    await page.click('[data-mb-vw="h"]'); await page.waitForTimeout(100);
    out.after = { horiz: await page.$('[data-mine-board].horiz') !== null, lanes: await lanes(), btns: await btns(),
      key: await page.evaluate(() => localStorage.getItem('wd.mine.view')) };
    await page.evaluate(() => window.wdFresh.refresh()); await page.waitForTimeout(1500);    /* 30초 갱신이 목록을 갈아도 가로 */
    out.refreshed = await page.$('[data-mine-board].horiz') !== null;
    await page.reload(); await page.waitForTimeout(200);
    out.again = { horiz: await page.$('[data-mine-board].horiz') !== null, lanes: await lanes() };
    out.hint = await page.evaluate(() => { const h = document.querySelector('[data-mb-drag-hint]');
      return h && !h.hidden ? h.querySelector('span').textContent : null; });
    await page.click('[data-mb-drag-hint-x]');
    out.hintKey = await page.evaluate(() => localStorage.getItem('wd:mine-drag-hint'));
    await page.reload(); await page.waitForTimeout(200);
    out.hintAgain = await page.$eval('[data-mb-drag-hint]', (h) => !h.hidden);
    await ctx.close(); }
  { const { ctx, page } = await open(768, null, { view: 'h' });
    out.narrow = await page.evaluate(() => ({ horiz: !!document.querySelector('[data-mine-board].horiz'),
      h: (({ a, t }) => [a, t])({ a: document.querySelector('[data-mb-vw="h"]').getAttribute('aria-disabled'),
                                    t: document.querySelector('[data-mb-vw="h"]').getAttribute('title') }),
      tops: ['wait', 'todo'].map((k) => Math.round(document.querySelector(`[data-mb-sec="${k}"]`).getBoundingClientRect().top)) }));
    await page.click('[data-mb-vw="h"]', { force: true }); await page.waitForTimeout(100);
    out.narrowClick = await page.$('[data-mine-board].horiz') !== null;
    await ctx.close(); }
  { const { ctx, page } = await open(390, PHONE);
    out.phone = await page.evaluate(() => { const v = document.querySelector('[data-mb-vw]'); return v ? v.getClientRects().length : -1; });
    await ctx.close(); }
"""


@needs_browser
def test_view_toggle_and_memory(tmp_path):
    got = _browse(tmp_path, _VIEW_JS, _data())
    assert got["before"]["horiz"] is False and len(set(got["before"]["lanes"])) == 3      # 기본은 세로
    assert got["before"]["btns"] == [["세로", "true", None, None], ["가로", "false", None, None]]
    assert got["after"]["horiz"] is True and len(set(got["after"]["lanes"])) == 1         # 갈래 셋이 나란히
    assert got["after"]["btns"] == [["세로", "false", None, None], ["가로", "true", None, None]]
    assert got["after"]["key"] == "h" and got["refreshed"] is True
    assert got["again"]["horiz"] is True and len(set(got["again"]["lanes"])) == 1
    assert got["hint"] == ("일을 끌어 다른 구획에 놓으면 옮겨진다. 드는 동안 아래에 놓을 칸 넷이 서고 무엇이 바뀌는지 말한다. "
                           "끌지 않고는 동작 판(.)의 「옮기기」. 이 안내는 「?」에서 다시 본다")
    assert got["hintKey"] == "1" and got["hintAgain"] is False
    nar = got["narrow"]
    assert nar["horiz"] is False and nar["h"] == ["true", "창이 좁아 세로로 보인다. 목록 폭 900px 부터 가로"]
    assert nar["tops"][0] != nar["tops"][1] and got["narrowClick"] is False
    assert got["phone"] == 0                                                            # 폰에는 보기 단추가 없다


_DRAG_JS = r"""
  { const { ctx, page, posts, gets } = await open(1440, null, { height: 560 });
    await page.evaluate(() => window.scrollTo(0, 60)); await page.waitForTimeout(50);
    out.y0 = await scrolled(page);
    out.mv = await mv(page, 3);
    out.was = await page.$eval('[data-mine-iid="3"]', (r) => r.getAttribute('data-was'));
    out.during = await carry(page, 3, '[data-mb-drop="now"]', async (p) => ({ dock: await dock(p), lifted: await lifted(p),
      over: await p.$eval('[data-mb-drop="now"]', (c) => c.classList.contains('over')),
      dockLeft: await p.evaluate(() => Math.round(document.querySelector('[data-mb-dock]').getBoundingClientRect().left
        - document.querySelector('[data-pane=list]').getBoundingClientRect().left)) }));
    await page.waitForSelector('.toast'); await page.waitForTimeout(1600);
    out.sent = sent(posts, '/issues/3/move');
    out.y1 = await scrolled(page);
    out.after = { dock: await dock(page), lifted: await lifted(page), pane: await paneOpen(page) };
    out.toast = await toast(page);
    out.flow = gets.filter((g) => g.startsWith('/issues/flow')).length;
    await ctx.close(); }
"""


@needs_browser
def test_drag_todo_to_now(tmp_path):
    got = _browse(tmp_path, _DRAG_JS, _data())
    d = got["during"]
    assert d["dock"]["line"] == got["mv"]["now"]["preview"] and d["dock"]["live"] == "polite"
    assert [c[0] for c in d["dock"]["cells"]] == ["now", "wait", "todo", "decide"]
    assert [c[1] for c in d["dock"]["cells"]] == ["지금 할 것2건", "기다리는 것1건", "할 일여기 있다", "정할 것1건"]
    assert [c[2] for c in d["dock"]["cells"]] == [False, False, True, False]            # 지금 칸은 꺼진 「여기 있다」
    assert d["dock"]["bottom"] == 560 and d["dockLeft"] == 0                             # 목록 영역의 창 아래에 붙는다
    assert d["lifted"] == {"dnd": True, "lift": ["3"], "ghost": True} and d["over"] is True
    assert got["sent"] == [{"token": "T", "to": "now", "was": got["was"], "fmt": "json"}]
    assert got["y1"] == got["y0"] == 60                                                  # 놓은 뒤 굴리지 않는다
    assert got["after"] == {"dock": None, "lifted": {"dnd": False, "lift": [], "ghost": False}, "pane": False}
    assert got["toast"][1] == ["되돌리기"] and got["toast"][0].startswith("#3 옮겼다")
    assert got["flow"] >= 1                                                              # 목록을 다시 받는다


_LAND_JS = r"""
  { const { ctx, page } = await open(1440, null, { height: 560 });
    await carry(page, 3, '[data-mb-drop="now"]');                                          /* 옮긴 뒤 목록에서 3 은 지금 할 것 — 보인다 */
    await page.waitForFunction(() => document.querySelector('[data-mine-iid="3"]').closest('[data-mb-sec]').getAttribute('data-mb-sec') === 'now',
      null, { timeout: 8000 });
    await page.waitForTimeout(200);
    out.flash = { hit: await page.$eval('[data-mine-iid="3"]', (r) => r.classList.contains('mb-hit')), toast: (await toast(page))[0] };
    await page.waitForTimeout(2300);
    out.flashGone = await page.$eval('[data-mine-iid="3"]', (r) => r.classList.contains('mb-hit'));
    await ctx.close(); }
  { const { ctx, page } = await open(1440, null, { height: 560, move: 'ok' });
    await carry(page, 2, '[data-mb-drop="decide"]');                                       /* 옮긴 뒤 목록에서 2 는 정할 것 — 화면 아래 밖 */
    await page.waitForFunction(() => document.querySelector('[data-mine-iid="2"]').closest('[data-mb-sec]').getAttribute('data-mb-sec') === 'decide',
      null, { timeout: 8000 });
    await page.waitForTimeout(300);
    out.away = { toast: await toast(page), hit: await page.$eval('[data-mine-iid="2"]', (r) => r.classList.contains('mb-hit')), y: await scrolled(page) };
    await ctx.close(); }
"""


@needs_browser
def test_landing_flash_or_offscreen(tmp_path):
    """r2 판단 38 — 놓은 뒤 굴리지 않는다. 옮긴 일이 보이면 2초 짚고, 화면 밖이면 알림 끝이 말한다(되돌리기는 그대로)."""
    after = _mrows([_me(1, title="견적서 보내기", pinned=1, pin_rank=1), _me(7, title="계약서 검토", pinned=1, pin_rank=2),
                    _me(3, title="자료 정리", pinned=1, pin_rank=3), _me(2, title="회의록 정리", tags=mine.TAG_DECIDE),
                    _me(5, title="방문 일정"), _me(4, title="도입 여부", tags=mine.TAG_DECIDE),
                    _me(6, title="회신 대기", tags=mine.TAG_WAIT)] + [_me(20 + i, title=f"정리 {i}") for i in range(8)])
    got = _browse(tmp_path, _LAND_JS, _data(after=fv.render_list(after, token="T", now=NOW, tab="mine")))
    assert got["flash"] == {"hit": True, "toast": "#3 옮겼다"} and got["flashGone"] is False
    assert got["away"] == {"toast": ["#2 옮겼다 — 지금 화면 밖", ["되돌리기"]], "hit": False, "y": 0}


_CLICK_JS = r"""
  { const { ctx, page } = await open(1440);
    const [x, y] = await grab(page, 3);
    await page.mouse.move(x, y); await page.mouse.down();
    await page.mouse.move(x + 20, y, { steps: 4 });                                     /* 들었다 — 같은 행 위에서 놓는다 */
    out.mid = await lifted(page);
    await page.mouse.up(); await page.waitForTimeout(700);
    out.dragged = { pane: await paneOpen(page), toast: await toast(page) };
    await page.mouse.move(x, y); await page.mouse.down();
    await page.mouse.move(x + 3, y, { steps: 2 });                                      /* 4px 안 — 한 번 누름 */
    out.small = await lifted(page);
    await page.mouse.up();
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="3"]', { timeout: 4000 }).catch(() => {});
    out.clicked = await paneOpen(page);
    /* 판이 열린 채 들면 판이 닫힌다 */
    const [x2, y2] = await grab(page, 5);
    await page.mouse.move(x2, y2); await page.mouse.down(); await page.mouse.move(x2, y2 + 10, { steps: 3 });
    out.liftClosesPane = await paneOpen(page);
    await page.keyboard.press('Escape'); await page.mouse.up();
    await ctx.close(); }
"""


@needs_browser
def test_drag_click_suppressed(tmp_path):
    got = _browse(tmp_path, _CLICK_JS, _data())
    assert got["mid"]["lift"] == ["3"]
    assert got["dragged"]["pane"] is False and got["dragged"]["toast"][0] == "칸 밖에서 놓아 그대로다"
    assert got["small"]["lift"] == [] and got["clicked"] is True
    assert got["liftClosesPane"] is False


_OUTSIDE_JS = r"""
  { const { ctx, page, posts } = await open(1440);
    await carry(page, 3, [700, 10]);
    await page.waitForTimeout(300);
    out.outside = { toast: await toast(page), posts: posts.length, lifted: await lifted(page), sec: await secOf(page, 3) };
    const [x, y] = await grab(page, 2);
    await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x, y + 30, { steps: 4 });
    out.escMid = await lifted(page);
    await page.keyboard.press('Escape'); await page.waitForTimeout(100);
    out.esc = { toast: await toast(page), dock: await dock(page), lifted: await lifted(page) };
    await page.mouse.up(); await page.waitForTimeout(300);
    out.escPosts = posts.length; out.escPane = await paneOpen(page);
    /* 같은 행 위에서 Esc 뒤 떼도 판이 안 열린다 — 떼는 누름이 행 링크에 닿는 자리(최종 리뷰 6) */
    const [x3, y3] = await grab(page, 5);
    await page.mouse.move(x3, y3); await page.mouse.down(); await page.mouse.move(x3 + 8, y3, { steps: 3 });
    out.escSameMid = await lifted(page);
    await page.keyboard.press('Escape'); await page.waitForTimeout(600); await page.mouse.up();   /* 누른 채 잠시 — 먹는 창(80ms)보다 길게 */
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="5"]', { timeout: 1500 }).catch(() => {});
    out.escSamePane = await paneOpen(page);
    await ctx.close(); }
"""


@needs_browser
def test_drop_outside_and_esc(tmp_path):
    got = _browse(tmp_path, _OUTSIDE_JS, _data())
    assert got["outside"] == {"toast": ["칸 밖에서 놓아 그대로다", []], "posts": 0,
                              "lifted": {"dnd": False, "lift": [], "ghost": False}, "sec": "todo"}
    assert got["escMid"]["lift"] == ["2"]
    assert got["esc"] == {"toast": ["그만뒀다. 그대로다", []], "dock": None, "lifted": {"dnd": False, "lift": [], "ghost": False}}
    assert got["escPosts"] == 0 and got["escPane"] is False
    assert got["escSameMid"]["lift"] == ["5"] and got["escSamePane"] is False


_REFUSE_JS = r"""
  { const { ctx, page, posts, gets } = await open(1440, null, { move: P.mode });
    const n0 = gets.filter((g) => g.startsWith('/issues/flow')).length;
    await carry(page, 3, '[data-mb-drop="decide"]');
    await page.waitForSelector('.toast'); await page.waitForTimeout(1500);
    out.got = { toast: await toast(page), sent: sent(posts, '/issues/3/move').map((f) => f.to), sec: await secOf(page, 3),
      lifted: await lifted(page), flow: gets.filter((g) => g.startsWith('/issues/flow')).length - n0 };
    await ctx.close(); }
"""


@needs_browser
def test_stale_refusal(tmp_path):
    got = _browse(tmp_path, _REFUSE_JS, _data(mode="stale"))["got"]
    assert got["toast"] == ["#3 그새 바뀌었다. 새 목록을 받았다", []] and got["sent"] == ["decide"]
    assert got["sec"] == "todo" and got["lifted"] == {"dnd": False, "lift": [], "ghost": False}
    assert got["flow"] >= 1                                                              # 새 목록을 받았다


@needs_browser
def test_save_fail(tmp_path):
    got = _browse(tmp_path, _REFUSE_JS, _data(mode="fail"))["got"]
    assert got["toast"] == ["#3 을 옮기지 못했다. 아무것도 바뀌지 않았다", []]
    assert got["sec"] == "todo" and got["lifted"]["lift"] == [] and got["flow"] == 0


_OFF_JS = r"""
  { const { ctx, page, posts } = await open(1440);
    out.mv = await mv(page, 3);
    out.line = await carry(page, 3, '[data-mb-drop="todo"]', async (p) => (await dock(p)).line);
    await page.waitForTimeout(500);
    out.after = { posts: posts.length, toast: await toast(page), lifted: await lifted(page) };
    await ctx.close(); }
"""


@needs_browser
def test_off_cell(tmp_path):
    got = _browse(tmp_path, _OFF_JS, _data())
    assert got["mv"]["todo"]["off"] is True and got["line"] == got["mv"]["todo"]["preview"] == "여기 있다"
    assert got["after"] == {"posts": 0, "toast": None, "lifted": {"dnd": False, "lift": [], "ghost": False}}


_HORIZ_JS = r"""
  { const { ctx, page, posts } = await open(1440, null, { view: 'h' });
    out.horiz = await page.$('[data-mine-board].horiz') !== null;
    out.over = await carry(page, 3, '[data-mb-sec="decide"]', async (p) => ({
      line: (await dock(p)).line, col: await p.$eval('[data-mb-sec="decide"]', (s) => s.classList.contains('over')) }));
    await page.waitForSelector('.toast'); await page.waitForTimeout(1500);
    out.drop = sent(posts, '/issues/3/move').map((f) => f.to);
    out.decidePreview = (await mv(page, 3)).decide.preview;
    await page.click('[data-key="issue-2"] [data-lp-t]');
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="2"]');
    await page.keyboard.press('l'); await page.waitForTimeout(1500);
    await page.keyboard.press('h'); await page.waitForTimeout(1500);
    out.keys = sent(posts, '/issues/2/move').map((f) => f.to);
    await ctx.close(); }
  { const { ctx, page, posts } = await open(1440);                                        /* 세로에서는 h·l 이 아무것도 안 한다 */
    await page.click('[data-key="issue-2"] [data-lp-t]');
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="2"]');
    await page.keyboard.press('l'); await page.waitForTimeout(600);
    out.vert = posts.length;
    await ctx.close(); }
"""


@needs_browser
def test_horiz_drop_on_column_and_hl(tmp_path):
    got = _browse(tmp_path, _HORIZ_JS, _data())
    assert got["horiz"] is True
    assert got["over"] == {"line": got["decidePreview"], "col": True}
    assert got["drop"] == ["decide"]
    assert got["keys"] == ["decide", "wait"]                                             # l 은 오른쪽(정할 것), h 는 왼쪽(기다리는 것)
    assert got["vert"] == 0


_PANEL_JS = r"""
  { const { ctx, page, posts } = await open(1440);
    await page.click('[data-key="issue-3"] [data-lp-t]');
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="3"] [data-mine-to]');
    out.btns = await page.$$eval('[data-pane=detail] [data-mine-to]', (bs) => bs.map((b) => [b.textContent, b.getAttribute('aria-pressed')]));
    await page.click('[data-pane=detail] [data-mine-to="todo"]'); await page.waitForTimeout(300);   /* 지금 칸 — 그대로 */
    out.here = posts.length;
    await page.click('[data-pane=detail] [data-mine-to="decide"]');
    await page.waitForSelector('.toast'); await page.waitForTimeout(1500);
    out.sent = sent(posts, '/issues/3/move');
    out.was = await page.$eval('[data-mine-iid="3"]', (r) => r.getAttribute('data-was'));
    await page.keyboard.press('Escape'); await page.waitForTimeout(200);
    await page.$eval('[data-key="issue-5"]', (r) => { r.setAttribute('tabindex', '-1'); r.focus(); });   /* j·k 로 온 행과 같은 자리 */
    await page.keyboard.press('.');
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="5"] [data-mine-to]');
    await page.waitForTimeout(200);
    out.dot = await page.evaluate(() => { const a = document.activeElement;
      return [a.getAttribute('data-mine-to'), a.getAttribute('aria-pressed'), !!a.closest('[data-pane=detail]')]; });
    await ctx.close(); }
"""


@needs_browser
def test_panel_move_buttons(tmp_path):
    got = _browse(tmp_path, _PANEL_JS, _data())
    assert got["btns"] == [["지금 할 것", "false"], ["기다리는 것", "false"], ["할 일", "true"], ["정할 것", "false"]]
    assert got["here"] == 0
    assert got["sent"] == [{"token": "T", "to": "decide", "was": got["was"], "fmt": "json"}]
    assert got["dot"] == ["todo", "true", True]                                         # . 로 연 판 — 지금 칸 단추에 포커스


_PIN_JS = r"""
  { const { ctx, page, posts } = await open(1440);
    const hdl = (n) => `[data-pinsort] [data-pin-iid="${n}"] > .drag-h`;
    const [x, y] = await mid(page, hdl(7)), [, y1] = await mid(page, hdl(1));
    await page.mouse.move(x, y); await page.mouse.down();
    await page.mouse.move(x, y - 6, { steps: 2 }); await page.mouse.move(x, y1 - 12, { steps: 6 });
    out.mid = { dock: await dock(page), lifted: await lifted(page) };
    await page.mouse.up(); await page.waitForTimeout(500);
    out.paths = posts.map((p) => p.path);
    await ctx.close(); }
"""


@needs_browser
def test_pin_handle_not_move(tmp_path):
    got = _browse(tmp_path, _PIN_JS, _data())
    assert got["mid"] == {"dock": None, "lifted": {"dnd": False, "lift": [], "ghost": False}}
    assert got["paths"] == ["/issues/pin-order"]


_PHONE_JS = r"""
  /* 길게 누르면 들리고 아래 네 칸, 그대로 떼면 시트 */
  { const { ctx, page, posts } = await open(390, PHONE, { height: 844 });
    const T = await touch(ctx, page);
    const [x, y] = await grab(page, 3);
    await T.down(x, y); await wait(750);
    out.held = { dock: await dock(page), lifted: await lifted(page), sheet: await sheetOn(page),
      ghostAbove: await page.evaluate((y) => { const g = document.querySelector('.mb-ghost'); return g ? Math.round(y - g.getBoundingClientRect().bottom) : null; }, y) };
    await T.up(); await wait(700);
    out.tap = { sheet: await sheetOn(page), dock: await dock(page), lifted: await lifted(page), posts: posts.length,
      path: new URL(page.url()).pathname };
    await ctx.close(); }
  /* 들고 움직여 「기다리는 것」 칸에 놓는다 */
  { const { ctx, page, posts } = await open(390, PHONE, { height: 844 });
    const T = await touch(ctx, page);
    const [x, y] = await grab(page, 3);
    await T.down(x, y); await wait(750);
    const [tx, ty] = await page.$eval('[data-mb-drop="wait"]', (c) => { const r = c.getBoundingClientRect(); return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)]; });
    for (let i = 1; i <= 10; i++) { await T.move(Math.round(x + (tx - x) * i / 10), Math.round(y + (ty - y) * i / 10)); await wait(30); }
    out.overLine = (await dock(page)).line;
    out.waitPreview = (await mv(page, 3)).wait.preview;
    await T.up(); await wait(1500);
    out.drag = { sent: sent(posts, '/issues/3/move').map((f) => f.to), sheet: await sheetOn(page), lifted: await lifted(page),
      path: new URL(page.url()).pathname };
    await ctx.close(); }
  /* 바로 쓸면 목록이 굴러간다 — 들지 않는다 */
  { const { ctx, page } = await open(390, PHONE, { height: 600 });
    const T = await touch(ctx, page);
    await page.evaluate(() => window.scrollTo(0, 0));
    const [x, y] = await grab(page, 5);
    await T.down(x, y);
    for (let i = 1; i <= 8; i++) { await T.move(x, y - i * 30); await wait(16); }
    out.flickMid = await dock(page);
    await T.up(); await wait(400);
    out.flick = { y: await scrolled(page), dock: await dock(page), lifted: await lifted(page) };
    await ctx.close(); }
  /* 작업 탭 — 길게 누름은 시트만 */
  { const { ctx, page } = await open(390, PHONE, { height: 844, page: 'work' });
    const T = await touch(ctx, page);
    const [x, y] = await mid(page, '[data-key="issue-8"] [data-lp-t]');
    await T.down(x, y); await wait(750);
    out.work = { dock: await dock(page), sheet: await sheetOn(page) };
    await T.up();
    await ctx.close(); }
"""


@needs_browser
def test_phone_hold_drag(tmp_path):
    work = fv.render_list(_work_rows([_issue(8, title="여덟")]), token="T", now=NOW, tab="work")
    got = _browse(tmp_path, _PHONE_JS, _data(work=_page(work, mine_tab=False)))
    h = got["held"]
    assert h["dock"] and [c[0] for c in h["dock"]["cells"]] == ["now", "wait", "todo", "decide"]
    assert [c[1] for c in h["dock"]["cells"]] == ["지금 할 것2건", "기다리는 것1건", "할 일여기 있다", "정할 것1건"]
    assert h["dock"]["bottom"] == 844 and h["lifted"]["lift"] == ["3"] and h["sheet"] is False
    assert h["ghostAbove"] >= 24                                                         # 그림자는 손가락 위
    assert got["tap"] == {"sheet": True, "dock": None, "lifted": {"dnd": False, "lift": [], "ghost": False}, "posts": 0,
                          "path": "/issues"}
    assert got["overLine"] == got["waitPreview"]
    assert got["drag"] == {"sent": ["wait"], "sheet": False, "lifted": {"dnd": False, "lift": [], "ghost": False}, "path": "/issues"}
    assert got["flickMid"] is None and got["flick"]["y"] > 0 and got["flick"]["dock"] is None
    assert got["work"] == {"dock": None, "sheet": True}


def test_keytable_h_l_and_drag_line():
    import keytable
    hl = [r for r in keytable.ROWS if r.keys == ("h", "l")]
    assert len(hl) == 1 and hl[0].when == "[data-mine-board].horiz"
    drag = [r for r in keytable.ROWS if "끌어 다른 구획에 놓으면 옮긴다 · 끌지 않고는 판의 옮기기" in r.d]
    assert len(drag) == 1 and drag[0].when == "[data-mine-board]"
    # h·l 을 쓰는 다른 줄은 같은 화면에 서지 않는다 — 계보 카드(`#lineage`)는 이슈 상세에만 있다
    for r in keytable.ROWS:
        if r is not hl[0] and ({"h", "l"} & set(r.keys)):
            assert r.when != hl[0].when and "[data-mine-board]" not in r.when, r
