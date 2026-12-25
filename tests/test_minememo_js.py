"""「내가 할 일」 탭 메모 펴기·쓰기·끝내기(이슈 #20152 판 1 작업 5) — 실제 브라우저에서 web/minememo.js 를 진짜 판 꼴(`mine_view.render_board`,
`flow_view.render_list(tab="mine")`)로 돌린다. 쓰기 길은 가짜 라우트(`/issues/<id>/log`·`/move`·`/state`·`/issues/flow`)가 받는다.

- 한 행 메모 펴기는 판을 열지 않고 이 쪽에서만, 구획 「메모 펴기」는 기기에 기억한다(`wd.mine.fold`).
- 데스크톱 「메모 쓰기」·`r` 은 펼친 메모 아래 글 칸 — Enter 로 남기고 칸은 열린 채 비운다. 실패하면 글이 남고 빨간 한 줄.
- 「완료」는 정할 것·기다리는 것이면 「완료」·「할 일로 바꾸기」 한 줄, 그 밖은 바로 완료(flow.js 의 JSON 길).
- 30초 갱신이 목록을 갈아도 편 행·편 구획·쓰던 글이 그대로다. 쓰는 중이면 갱신이 미뤄진다.
- 폰은 펼친 일 아래 44px 두 칸, 왼쪽 밀기 완료(10초 뒤 보낸다)·오른쪽 정보, 「메모 쓰기」는 시트, 처음 한 번 안내.
Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길). 이름은 모두 지어낸 것이다."""
import json
import os
import subprocess

import flow_view as fv
import mine
import ui
from helpers import swap_js
from test_decpanel_js import PW, needs_browser
from test_flow_page import _issue, _rows as _work_rows
from test_mine_view import NOW, _log, _me, _mrows

_LIB = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
const PHONE = { hasTouch: true, isMobile: true };
/* opt.log: 'fail'(500, 글 아님) | 'refuse'(ok:false 와 까닭) · opt.page: 여는 쪽 열쇠 */
async function open(width, extra, opt){
  opt = opt || {};
  const ctx = await b.newContext({ viewport: { width, height: 900 }, ...(extra || {}) });
  await ctx.addInitScript(() => { try { if (localStorage.getItem('wd.sfold') === null) localStorage.setItem('wd.sfold', 'block stall new'); } catch (e) {} });   /* 대기 접이는 펴 둔다(이슈 #20361 작업 5) */
  await swapWatch(ctx);
  const posts = [], gets = [];
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    const body = req.postData() || '', f = new URLSearchParams(body);
    const json = (status, o) => route.fulfill({ status, contentType: 'text/html; charset=utf-8', body: JSON.stringify(o) });
    const html = (h) => route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: h });
    if (req.method() === 'POST') {
      posts.push({ path: u.pathname, f: Object.fromEntries(f) });
      if (/^\/issues\/\d+\/log$/.test(u.pathname)) {
        if (f.get('undo') === '1') return json(200, { ok: true, said: '메모를 지웠다' });
        if (opt.log === 'fail') return route.fulfill({ status: 500, contentType: 'text/html', body: 'boom' });
        if (opt.log === 'refuse') return json(400, { ok: false, said: '대괄호로 시작하는 글은 기록 머리라 메모로 못 쓴다' });
        return json(200, { ok: true, said: '메모를 남겼다', lid: 99, undo: { undo: '1', lid: 99 } });
      }
      if (/^\/issues\/\d+\/move$/.test(u.pathname)) {
        if (f.get('undo') === '1') return json(200, { ok: true, said: '되돌렸다', stays: 'decide', updated: 'w2' });
        return json(200, { ok: true, said: '할 일로 옮겼다', stays: 'todo', updated: 'w1',
          undo: { undo: '1', gal: 'decide', pin: '0', pin_rank: '', lid: 77, was: 'w1' } });
      }
      if (/^\/issues\/\d+\/state$/.test(u.pathname)) {
        if (f.get('fmt') === 'json') return json(200, { ok: true, said: '닫았다' });
        return route.fulfill({ status: 302, headers: { location: ORIGIN + '/issues' }, body: '' });
      }
      return json(404, { ok: false, said: '없는 길' });
    }
    gets.push(u.pathname + u.search);
    if (u.pathname === '/issues/flow') return html(P.list);
    const pm = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    if (pm) return html(`<div class="wf-panel" data-panel="${pm[1]}"><div class="wf-pb" data-wf-body><div class="wf-dh">`
      + `<button type="button" data-wf-close>x</button></div><textarea data-wd-compose data-probe="pc"></textarea></div></div>`);
    if (u.pathname === '/issues') return html(P[opt.page || 'page']);
    return html(`<p>쪽 ${u.pathname}</p>`);
  });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/issues');
  await page.waitForTimeout(150);
  return { ctx, page, posts, gets };
}
const memo = (page, n) => page.evaluate((n) => {
  const m = document.getElementById('mb-m-' + n), t = document.querySelector(`[aria-controls="mb-m-${n}"]`);
  return { shown: !!m && !m.hidden && m.getClientRects().length > 0, exp: t ? t.getAttribute('aria-expanded') : null }; }, n);
const sent = (posts, path) => posts.filter((p) => p.path === path).map((p) => p.f);
const box = (page, n) => page.evaluate((n) => {
  const t = document.querySelector(`#mb-m-${n} textarea[data-wd-compose]`), e = document.querySelector(`#mb-m-${n} [data-mb-err]`);
  return t ? { val: t.value, shown: t.getClientRects().length > 0, focus: document.activeElement === t,
    err: e && !e.hidden ? e.textContent : null } : null; }, n);
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.toast');
  return t ? [t.querySelector('span').textContent, [...t.querySelectorAll('button')].map((x) => x.textContent)] : null; });
"""


def _browse(tmp_path, body, data):
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    js = tmp_path / "scene.mjs"
    js.write_text(_LIB.replace("__PW__", os.path.join(PW, "index.mjs")) + swap_js() + "try {\n" + body
                  + "\n} finally { await b.close(); }\nconsole.log(JSON.stringify(out));\n", encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# 셸이 그리는 폰 시트 껍데기(ui.page) — web/sheet.js 가 이 넷을 찾는다
_SHELL = ('<aside class="drawer"></aside><nav></nav><div class="sheetscrim" aria-hidden="true"></div>'
          '<div class="sheet" role="dialog" aria-label="화면 이동"></div>')


def _rows():
    """지금 할 것 1(고정), 할 일 2·3·5, 정할 것 4, 기다리는 것 6."""
    return _mrows([_me(1, title="견적서 보내기", pinned=1, pin_rank=1), _me(2, title="회의록 정리"), _me(3, title="자료 정리"),
                   _me(5, title="방문 일정"), _me(4, title="도입 여부", tags=mine.TAG_DECIDE),
                   _me(6, title="회신 대기", tags=mine.TAG_WAIT)],
                  {1: {"logs": [_log(11, "2026-10-13T09:00:00", "견적 금액 확인함")]},
                   2: {"logs": [_log(21, "2026-10-12T09:00:00", "초안 공유함")]}})


def _page(lst, *, mine_js=True):
    """쪽과 같은 차례 — 손맛·흐름·밀기 엔진 뒤에 「내가 할 일」 스크립트, 그 뒤 셸 번들(키 바탕·키 층·시트)."""
    js = ([ui.FEEL_JS, ui.FLOW_JS, ui.SWIPE_JS] + ([ui.MINEMEMO_JS] if mine_js else [])
          + [ui.KBDBASE_JS, ui.KEYS_JS, ui.SHEET_JS, ui.KEEP_JS, ui.FRESH_JS])      # 셸처럼 쓰던 글 조각이 뒤에 선다(이슈 #20683)
    scripts = "".join(f"<script>{s}</script>" for s in js)
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>{ui.CSS}</style>'
            f'<div class="wf-cols">{lst}{fv.FOLD_OPEN_JS}{fv.DETAIL_SLOT}</div>{_SHELL}{scripts}')


def _data(**more):
    lst = fv.render_list(_rows(), token="T", now=NOW, tab="mine")
    assert "data-mine-board" in lst
    return {"page": _page(lst), "list": lst, **more}


_FOLD_JS = r"""
  { const { ctx, page } = await open(1280);
    out.before = await memo(page, 2);
    await page.click('[aria-controls="mb-m-2"]'); await page.waitForTimeout(150);
    out.row = { ...(await memo(page, 2)), pane: await page.$eval('[data-pane=detail]', (p) => p.hidden), other: await memo(page, 3) };
    await page.click('[aria-controls="mb-m-2"]'); await page.waitForTimeout(100);
    out.rowShut = await memo(page, 2);
    await page.click('[aria-controls="mb-m-2"]');                          /* 한 행만 다시 펴 둔다 — 새 쪽에는 이어지지 않는다 */
    await page.click('[data-mb-fold="decide"]');
    const btn = (k) => page.$eval(`[data-mb-fold="${k}"]`, (x) => [x.getAttribute('aria-expanded'), x.textContent.trim()]);
    out.sec = { decide: await memo(page, 4), btn: await btn('decide'), todo: await memo(page, 3), now: await memo(page, 1) };
    await page.click('[data-mb-fold="todo"]');
    out.todo = { rows: [await memo(page, 2), await memo(page, 3), await memo(page, 5)], btn: await btn('todo') };
    await page.click('[data-mb-fold="todo"]');
    out.todoShut = { rows: [await memo(page, 2), await memo(page, 3), await memo(page, 5)], btn: await btn('todo') };
    await page.click('[data-mb-fold="now"]');
    out.key = await page.evaluate(() => JSON.parse(localStorage.getItem('wd.mine.fold')));
    await page.reload(); await page.waitForTimeout(200);
    out.again = { decide: await memo(page, 4), btn: await btn('decide'), now: await memo(page, 1), nowBtn: await btn('now'),
      todo2: await memo(page, 2) };
    await ctx.close(); }
"""


@needs_browser
def test_fold_row_and_section(tmp_path):
    got = _browse(tmp_path, _FOLD_JS, _data())
    shut, opened = {"shown": False, "exp": "false"}, {"shown": True, "exp": "true"}
    assert got["before"] == shut
    assert got["row"] == {**opened, "pane": True, "other": shut}             # 판은 안 열리고 그 행만
    assert got["rowShut"] == shut
    assert got["sec"] == {"decide": opened, "btn": ["true", "메모 접기"], "todo": shut, "now": opened}
    assert got["todo"] == {"rows": [opened] * 3, "btn": ["true", "메모 접기"]}
    assert got["todoShut"] == {"rows": [shut] * 3, "btn": ["false", "메모 펴기"]}   # 구획 접기는 한 행 펴기도 접는다
    assert got["key"] == {"decide": 1, "todo": 0, "now": 0}
    assert got["again"] == {"decide": opened, "btn": ["true", "메모 접기"], "now": shut, "nowBtn": ["false", "메모 펴기"],
                            "todo2": shut}


_WRITE_JS = r"""
  { const { ctx, page, posts } = await open(1280);
    await page.click('[aria-controls="mb-m-5"]');
    await page.click('#mb-m-5 [data-mb-write]');
    out.first = await box(page, 5);
    await page.keyboard.type('가'); await page.keyboard.press('Shift+Enter'); await page.keyboard.type('나');
    await page.evaluate(() => document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true })));
    out.lines = { ...(await box(page, 5)), posts: posts.length };
    await page.fill('#mb-m-5 textarea[data-wd-compose]', '방문 일정 확정');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.toast');
    await page.waitForTimeout(600);
    out.sent = sent(posts, '/issues/5/log');
    out.after = await box(page, 5);
    out.toast = await toast(page);
    await page.click('.toast button'); await page.waitForTimeout(400);
    out.undo = sent(posts, '/issues/5/log').slice(1);
    out.undoToast = await toast(page);
    await ctx.close(); }
"""


@needs_browser
def test_write_enter_keeps_box(tmp_path):
    got = _browse(tmp_path, _WRITE_JS, _data())
    assert got["first"] == {"val": "", "shown": True, "focus": True, "err": None}
    assert got["lines"] == {"val": "가\n나", "shown": True, "focus": True, "err": None, "posts": 0}   # Shift+Enter·조합 중 Enter 는 안 보낸다
    assert got["sent"] == [{"token": "T", "text": "방문 일정 확정", "fmt": "json"}]
    assert got["after"] == {"val": "", "shown": True, "focus": True, "err": None}                 # 칸은 열린 채 비고 포커스도 그대로
    assert got["toast"] == ["#5 메모를 남겼다", ["되돌리기"]]
    assert got["undo"] == [{"token": "T", "fmt": "json", "undo": "1", "lid": "99"}]
    assert got["undoToast"][0] == "#5 메모를 지웠다"


_FAIL_JS = r"""
  for (const mode of ['fail', 'refuse']) {
    const { ctx, page, posts } = await open(1280, null, { log: mode });
    await page.click('[aria-controls="mb-m-5"]');
    await page.click('#mb-m-5 [data-mb-write]');
    await page.keyboard.type('방문 일정 확정'); await page.keyboard.press('Enter');
    await page.waitForTimeout(500);
    out[mode] = { ...(await box(page, 5)), n: sent(posts, '/issues/5/log').length,
      red: await page.$eval('#mb-m-5 [data-mb-err]', (e) => getComputedStyle(e).color) };
    await page.keyboard.type('!');                                           /* 고치기 시작하면 빨간 줄이 걷힌다 */
    out[mode + 'Typed'] = await box(page, 5);
    await ctx.close(); }
"""


@needs_browser
def test_write_fail_keeps_text(tmp_path):
    got = _browse(tmp_path, _FAIL_JS, _data())
    assert {k: got["fail"][k] for k in ("val", "focus", "err", "n")} == {"val": "방문 일정 확정", "focus": True, "err": "남기지 못했다", "n": 1}
    assert got["refuse"]["val"] == "방문 일정 확정" and got["refuse"]["err"] == "대괄호로 시작하는 글은 기록 머리라 메모로 못 쓴다"
    assert got["fail"]["red"] != "rgb(0, 0, 0)"
    assert got["failTyped"]["err"] is None and got["failTyped"]["val"] == "방문 일정 확정!"


_DONE_JS = r"""
  { const { ctx, page, posts } = await open(1280);
    const choice = (n) => page.evaluate((n) => { const c = document.querySelector(`#mb-m-${n} [data-mb-choice]`);
      return c && c.getClientRects().length ? [...c.querySelectorAll('button')].map((x) => x.textContent.trim()) : null; }, n);
    await page.click('[aria-controls="mb-m-4"]');
    await page.click('#mb-m-4 form[data-pl=done] button');
    await page.waitForTimeout(300);
    out.decide = { choice: await choice(4), posts: posts.length,
      focus: await page.evaluate(() => document.activeElement.textContent.trim()),
      acts: await page.$eval('#mb-m-4 [data-mb-write]', (x) => x.getClientRects().length) };
    await afterSwap(page, () => page.click('#mb-m-4 [data-mb-totodo]'));      /* 옮기기·되돌리기·완료는 목록을 다시 받는다 — 갈린 뒤에 다음 행을 누른다 */
    await page.waitForSelector('.toast');
    out.move = sent(posts, '/issues/4/move');
    out.was = await page.$eval('[data-mine-iid="4"]', (r) => r.getAttribute('data-was'));
    out.moveToast = await toast(page);
    await afterSwap(page, () => page.click('.toast button'));
    out.moveUndo = sent(posts, '/issues/4/move').slice(1);
    /* 기다리는 것 — 한 줄의 「완료」는 폼을 그대로 낸다(flow.js 의 JSON 길) */
    await page.click('[aria-controls="mb-m-6"]');
    await page.click('#mb-m-6 form[data-pl=done] button'); await page.waitForTimeout(200);
    out.wait = await choice(6);
    await afterSwap(page, () => page.click('#mb-m-6 [data-mb-end]'));
    out.waitState = sent(posts, '/issues/6/state');
    /* 할 일 — 한 줄 없이 바로 */
    await page.click('[aria-controls="mb-m-3"]');
    await page.click('#mb-m-3 form[data-pl=done] button'); await page.waitForTimeout(400);
    out.todoState = sent(posts, '/issues/3/state');
    out.todoChoice = await page.$('#mb-m-3 [data-mb-choice]') !== null;
    await ctx.close(); }
"""


@needs_browser
def test_done_decide_choice(tmp_path):
    got = _browse(tmp_path, _DONE_JS, _data())
    assert got["decide"] == {"choice": ["check완료", "swap_horiz할 일로 바꾸기"], "posts": 0, "focus": "check완료", "acts": 0}
    assert got["move"] == [{"token": "T", "to": "todo", "was": got["was"], "fmt": "json", "keep_pin": "1"}]
    assert got["moveToast"] == ["#4 할 일로 옮겼다", ["되돌리기"]]
    assert got["moveUndo"] == [{"token": "T", "fmt": "json", "undo": "1", "gal": "decide", "pin": "0", "lid": "77", "was": "w1"}]
    assert got["wait"] == ["check완료", "swap_horiz할 일로 바꾸기"]
    assert len(got["waitState"]) == 1 and got["waitState"][0]["end"] == "완료" and got["waitState"][0]["fmt"] == "json"
    assert len(got["todoState"]) == 1 and got["todoState"][0]["state"] == "done" and got["todoChoice"] is False


_REFRESH_JS = r"""
  { const { ctx, page, gets } = await open(1280);
    await page.click('[data-mb-fold="decide"]');
    await page.click('[aria-controls="mb-m-2"]');
    await page.click('#mb-m-2 [data-mb-write]');
    await page.keyboard.type('쓰는 중');
    await page.evaluate(() => { window.__old = document.querySelector('[data-pane=list]'); });
    await page.evaluate(() => window.wdFresh.refresh());                     /* 30초 갱신과 같은 길 — 쓰는 중이면 갈지 않는다 */
    await page.waitForTimeout(2500);
    out.held = { same: await page.evaluate(() => window.__old === document.querySelector('[data-pane=list]')),
      asked: gets.filter((g) => g.startsWith('/issues/flow')).length };
    await page.evaluate(() => document.activeElement.blur());
    await page.evaluate(() => window.wdFresh.refresh());
    await page.waitForFunction(() => window.__old !== document.querySelector('[data-pane=list]'), null, { timeout: 8000 });
    out.after = { row: await memo(page, 2), box: await box(page, 2), other: await memo(page, 3), decide: await memo(page, 4),
      now: await memo(page, 1) };
    await ctx.close(); }
"""


@needs_browser
def test_refresh_keeps_state(tmp_path):
    got = _browse(tmp_path, _REFRESH_JS, _data())
    assert got["held"] == {"same": True, "asked": 1}
    shut, opened = {"shown": False, "exp": "false"}, {"shown": True, "exp": "true"}
    assert got["after"] == {"row": opened, "box": {"val": "쓰는 중", "shown": True, "focus": False, "err": None},
                            "other": shut, "decide": opened, "now": opened}


_RKEY_JS = r"""
  { const { ctx, page } = await open(1280);
    await page.click('[data-key="issue-3"] [data-nav-main]');
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="3"]');
    out.sel = await page.evaluate(() => [...document.querySelectorAll('[data-pane=list] .sel')].map((x) => x.getAttribute('data-key')));
    await page.keyboard.press('r'); await page.waitForTimeout(200);
    out.mine = { memo: await memo(page, 3), box: await box(page, 3) };
    await ctx.close(); }
  { const { ctx, page } = await open(1280, null, { page: 'work' });
    await page.click('[data-key="issue-7"] [data-nav-main]');
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="7"]');
    await page.keyboard.press('r'); await page.waitForTimeout(200);
    out.work = await page.evaluate(() => document.activeElement.getAttribute('data-probe'));
    await ctx.close(); }
"""


@needs_browser
def test_r_key_writes_selected(tmp_path):
    work = fv.render_list(_work_rows([_issue(7, title="일곱")]), token="T", now=NOW, tab="work")
    got = _browse(tmp_path, _RKEY_JS, _data(work=_page(work)))
    assert got["sel"] == ["issue-3"]
    assert got["mine"] == {"memo": {"shown": True, "exp": "true"}, "box": {"val": "", "shown": True, "focus": True, "err": None}}
    assert got["work"] == "pc"                                               # 작업 탭은 지금처럼 판의 기록 칸


_PHONE_JS = r"""
  { const { ctx, page, posts } = await open(390, PHONE);
    out.hint = await page.evaluate(() => { const h = document.querySelector('[data-mb-hint]'); return h && h.getClientRects().length ? h.textContent : null; });
    await page.tap('[data-mb-hint-x]');
    out.hintGone = { el: await page.$('[data-mb-hint]') === null, key: await page.evaluate(() => localStorage.getItem('wd:mine-hint')) };
    out.cells = await page.evaluate(() => [...document.querySelectorAll('#mb-m-1 [data-mb-write], #mb-m-1 form[data-pl=done] > button')]
      .map((x) => [x.textContent.trim(), Math.round(x.getBoundingClientRect().height)]));
    const swipe = async (n, dx) => {
      const [x, y] = await page.$eval(`[data-key="issue-${n}"] [data-nav-main]`, (a, dx) => { a.scrollIntoView({ block: 'center' });
        const r = a.getBoundingClientRect(); return [dx < 0 ? r.right - 30 : r.left + 40, r.top + r.height / 2]; }, dx);
      await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + dx, y, { steps: 14 }); await page.mouse.up(); };
    await swipe(3, -280);
    await page.waitForTimeout(900);
    out.toast = await toast(page);
    out.early = posts.filter((p) => p.path.endsWith('/state')).length;
    await page.waitForTimeout(10500);
    out.state = sent(posts, '/issues/3/state');
    await swipe(4, -280);
    await page.waitForTimeout(1500);
    out.dec = await page.evaluate(() => { const r = document.querySelector('[data-key="issue-4"]'), c = r.querySelector('[data-mb-choice]');
      return { choice: c && c.getClientRects().length ? [...c.querySelectorAll('button')].map((x) => x.textContent.trim()) : null,
        open: !document.getElementById('mb-m-4').hidden,
        left: Math.round(r.getBoundingClientRect().left - document.querySelector('[data-key="issue-6"]').getBoundingClientRect().left) }; });
    out.decPosts = posts.filter((p) => p.path.startsWith('/issues/4/')).length;
    await swipe(2, 280);
    await page.waitForURL('**/issues/2**', { timeout: 5000 }).catch(() => {});
    out.info = new URL(page.url()).pathname;
    await page.goto(ORIGIN + '/issues'); await page.waitForTimeout(150);      /* 같은 기기로 다시 열면 안내는 없다 */
    out.hintAgain = await page.$('[data-mb-hint]') !== null;
    await ctx.close(); }
"""


@needs_browser
def test_phone_two_cells_and_swipe(tmp_path):
    got = _browse(tmp_path, _PHONE_JS, _data())
    assert got["hint"] == "길게 누른 채 움직이면 다른 칸으로 옮기고, 그대로 떼면 동작이 나온다. 왼쪽으로 밀면 완료, 오른쪽은 정보알았다"
    assert got["hintGone"] == {"el": True, "key": "1"}
    assert [c[0] for c in got["cells"]] == ["edit_note 메모 쓰기", "check 완료"] and all(c[1] >= 44 for c in got["cells"])
    assert got["toast"] and got["toast"][1] == ["되돌리기"] and got["early"] == 0      # 밀면 10초 알림부터
    assert len(got["state"]) == 1 and got["state"][0]["end"] == "완료" and got["state"][0]["state"] == "done"
    assert got["dec"]["choice"] == ["check완료", "swap_horiz할 일로 바꾸기"] and got["dec"]["open"] is True
    assert got["dec"]["left"] == 0 and got["decPosts"] == 0                    # 정할 것은 닫지 않고 행이 제자리로
    assert got["info"] == "/issues/2"
    assert got["hintAgain"] is False


_SHEET_JS = r"""
  { const { ctx, page, posts } = await open(390, PHONE);
    await page.tap('#mb-m-1 [data-mb-write]');
    await page.waitForTimeout(400);
    out.sheet = await page.evaluate(() => { const s = document.querySelector('.sheet'), a = document.activeElement;
      return { on: s.classList.contains('on'), focus: a.tagName === 'TEXTAREA' && s.contains(a), compose: a.hasAttribute('data-wd-compose'),
        title: (s.querySelector('[data-mb-sheet]') || {}).getAttribute?.('data-mb-sheet') ?? null }; });
    await page.keyboard.type('전화함');
    await page.tap('.sheet [data-mb-send]');
    await page.waitForSelector('.toast'); await page.waitForTimeout(500);
    out.sent = sent(posts, '/issues/1/log');
    out.shut = await page.evaluate(() => !document.querySelector('.sheet').classList.contains('on'));
    out.toast = await toast(page);
    out.rowBox = await page.$('#mb-m-1 textarea') !== null;
    await ctx.close(); }
"""


@needs_browser
def test_phone_write_sheet(tmp_path):
    got = _browse(tmp_path, _SHEET_JS, _data())
    assert got["sheet"] == {"on": True, "focus": True, "compose": True, "title": "1"}
    assert got["sent"] == [{"token": "T", "text": "전화함", "fmt": "json"}]
    assert got["shut"] is True and got["toast"] == ["#1 메모를 남겼다", ["되돌리기"]]
    assert got["rowBox"] is False                                            # 폰은 행 안에 글 칸을 열지 않는다


_KEEP_JS = r"""
  const PHONEV = { hasTouch: true, isMobile: true };
  const restored = (page, n) => page.evaluate((n) => { const l = document.querySelector(`#mb-m-${n} .kp-line`);
    return l ? l.textContent : null; }, n);
  const reload = async (page) => { await page.reload(); await page.waitForTimeout(250); };
  const write = async (page, n, text) => { await page.click(`[aria-controls="mb-m-${n}"]`); await page.click(`#mb-m-${n} [data-mb-write]`);
    await page.keyboard.type(text); };
  { const { ctx, page, posts } = await open(1280);
    await write(page, 5, '방문 일정 확정');
    await reload(page);
    out.back = { box: await box(page, 5), line: await restored(page, 5), memo: await memo(page, 5) };
    await page.focus('#mb-m-5 textarea'); await page.keyboard.press('Enter'); await page.waitForTimeout(500);
    await reload(page);
    out.sent = { n: sent(posts, '/issues/5/log').length, box: await box(page, 5) };
    await write(page, 3, '비울 글');
    await reload(page);
    await page.click('#mb-m-3 .kp-x'); await page.waitForTimeout(100);
    out.clear = await box(page, 3);
    await reload(page);
    out.cleared = await box(page, 3);
    await ctx.close(); }
  { const { ctx, page } = await open(1280, null, { log: 'fail' });
    await write(page, 2, '못 간 글');
    await page.keyboard.press('Enter'); await page.waitForTimeout(500);
    await reload(page);
    out.failed = await box(page, 2);
    await ctx.close(); }
  { const { ctx, page } = await open(1280);                                 /* 두 창 — 한쪽에서 보내면 손대지 않은 칸은 빈다 */
    await write(page, 3, '두 창');
    const other = await ctx.newPage(); await other.goto(ORIGIN + '/issues'); await other.waitForTimeout(250);
    out.twin = await box(other, 3);
    await page.focus('#mb-m-3 textarea'); await page.keyboard.press('Enter'); await page.waitForTimeout(600);
    out.twinAfter = await box(other, 3);
    await ctx.close(); }
  { const { ctx, page } = await open(390, PHONEV);
    const sheetVal = () => page.evaluate(() => { const t = document.querySelector('[data-mb-sheet] textarea');
      return t ? [t.value, !!document.querySelector('[data-mb-sheet] .kp-line')] : null; });
    const openSheet = () => page.evaluate(() => window._mineWrite(document.querySelector('[data-mine-iid="1"]')));
    await openSheet(); await page.keyboard.type('전화 메모');
    await reload(page);
    out.rowBoxAfter = await page.$('#mb-m-1 textarea') !== null;
    await openSheet(); await page.waitForTimeout(300);
    out.sheetBack = await sheetVal();
    await page.click('[data-mb-send]'); await page.waitForTimeout(500);
    await reload(page);
    await openSheet(); await page.waitForTimeout(300);
    out.sheetSent = await sheetVal();
    await ctx.close(); }
"""


@needs_browser
def test_memo_draft_survives_leaving_and_goes_when_sent(tmp_path):
    """할 일 메모(이슈 #20683) — 쓰던 글은 화면을 다시 실어도 남고, 받아지면 지워지고, 실패하면 남는다."""
    got = _browse(tmp_path, _KEEP_JS, _data())
    assert got["back"]["box"]["val"] == "방문 일정 확정" and got["back"]["memo"]["shown"] is True
    assert got["back"]["line"].startswith("이어 쓰는 중 · ") and got["back"]["line"].endswith("비우기")
    assert got["sent"] == {"n": 1, "box": None}
    assert got["clear"]["val"] == "" and got["cleared"] is None
    assert got["failed"]["val"] == "못 간 글"
    assert got["twin"]["val"] == "두 창" and got["twinAfter"]["val"] == ""
    assert got["rowBoxAfter"] is False                                      # 폰은 행 안에 글 칸을 되세우지 않는다
    assert got["sheetBack"] == ["전화 메모", True] and got["sheetSent"] == ["", False]


def test_keytable_r_mentions_mine_tab():
    import keytable
    row = [r for r in keytable.ROWS if r.keys == ("r",) and r.grp == "찾기와 글 칸"
           and "web/herask.js" not in r.by]          # 「여기서 묻기」 판의 r 은 따로 선 줄이다(#20628)
    assert len(row) == 1 and "내가 할 일 탭에서는 고른 행의 메모" in row[0].more
