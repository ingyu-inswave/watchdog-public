"""「내가 할 일」 한 줄 담기 화면 손(이슈 #20152 판 2 작업 5·6) — 실제 브라우저에서 web/mineline.js 를 진짜 칸 꼴(`mine_view.oneline_form`)과
진짜 판(`flow_view.render_list(tab="mine")`)으로 돌린다. 쓰기 길(`POST /issues/mine-add`)과 목록 다시 받기(`/issues/flow`)는 가짜 라우트다.
기기 날짜는 `clock.setFixedTime` 으로 2026-12-09(수) 10:00 에 둔다.

- 데스크톱: 미리 보기 조각·조각 닫기·기한과 프로젝트 단추·「다른 날」·고를 것·빈 제목·조합 중 Enter·담기와 짚기·되돌리기·실패·30초 갱신·키 n.
- 폰: 빠른 액션 「할 일 담기」 → 시트, 갈래 단추, 44px 누르는 자리, 담기·다시 열기·실패, 빈 탭 단추, 데스크톱 칸은 숨는다.
Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길). 이름은 모두 지어낸 것이다."""
import json
import os
import subprocess

import flow_view as fv
import mine_view
import ui
from test_decpanel_js import PW, needs_browser
from test_flow_page import _issue, _rows as _work_rows
from test_mine_view import NOW, _me, _mrows

NAMES = ["가나은행", "나다생명", "다라카드", "라마은행", "마바보험", "사내", "사아증권", "자차은행"]

_LIB = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
const PHONE = { hasTouch: true, isMobile: true };
/* opt.add: 'fail'(500, 글 아님) | 'refuse'(400 과 까닭) | 기본은 받아짐 · opt.page: 여는 쪽 열쇠 · opt.list: 다시 받을 목록 열쇠 */
async function open(width, extra, opt){
  opt = opt || {};
  const ctx = await b.newContext({ viewport: { width, height: opt.height || 900 }, ...(extra || {}) });
  await ctx.addInitScript(() => { try { if (localStorage.getItem('wd.sfold') === null) localStorage.setItem('wd.sfold', 'block stall new'); } catch (e) {} });   /* 대기 접이는 펴 둔다(이슈 #20361 작업 5) */
  await ctx.clock.setFixedTime(new Date(opt.time || '2026-12-09T10:00:00'));
  const posts = [], gets = [];
  const state = { add: opt.add || 'ok' };
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    const body = req.postData() || '', f = new URLSearchParams(body);
    const json = (status, o) => route.fulfill({ status, contentType: 'text/html; charset=utf-8', body: JSON.stringify(o) });
    const html = (h) => route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: h });
    if (req.method() === 'POST') {
      posts.push({ path: u.pathname, f: Object.fromEntries(f) });
      if (u.pathname === '/issues/mine-add') {
        if (f.get('undo') === '1') return json(200, { ok: true, said: '되돌렸다 — 이슈를 지웠다' });
        if (state.add === 'fail') return route.fulfill({ status: 500, contentType: 'text/html', body: 'boom' });
        if (state.add === 'refuse') return json(400, { ok: false, said: '기한 꼴이 틀렸다 — 아무것도 안 담았다' });
        const wait = f.get('gal') === 'wait';
        return json(200, { ok: true, iid: 77, sec: wait ? 'wait' : 'now', said: wait ? '「기다리는 것」에 담았다' : '「지금 할 것」에 담았다',
          reread: false, undo: { undo: '1', iid: 77, pid: '', lid: 0 }, proj: f.get('proj') || '' });
      }
      return json(404, { ok: false, said: '없는 길' });
    }
    gets.push(u.pathname + u.search);
    if (u.pathname === '/issues/flow') return html(P[opt.list || 'list2']);
    const pm = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    if (pm) return html(`<div class="wf-panel" data-panel="${pm[1]}"><div class="wf-pb" data-wf-body><div class="wf-dh">`
      + `<button type="button" data-wf-close>x</button></div></div></div>`);
    if (u.pathname === '/issues') return html(P[opt.page || 'page']);
    return html(`<p>쪽 ${u.pathname}</p>`);
  });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/issues');
  await page.waitForTimeout(150);
  return { ctx, page, posts, gets, state, clock: ctx.clock };
}
const adds = (posts) => posts.filter((p) => p.path === '/issues/mine-add').map((p) => p.f);
/* 미리 보기 — 펴졌나, 조각 글, 남은 제목, 까닭 줄, 단추 줄 */
const pv = (page, sel) => page.evaluate((sel) => {
  const root = document.querySelector(sel || 'form[data-mol]'), p = root.querySelector('[data-mol-pv]');
  const txt = (x) => x.textContent.replace(/\s+/g, ' ').trim();
  const t = p.querySelector('.mol-t');
  return { shown: !p.hidden && p.getClientRects().length > 0,
    chips: [...p.querySelectorAll('[data-mol-chip]')].map((c) => [c.getAttribute('data-mol-chip'), txt(c).replace(/close$/, '').trim()]),
    title: t ? txt(t) : null, none: !!(t && t.classList.contains('none')),
    lines: [...p.querySelectorAll('.mol-ln')].map(txt),
    rows: [...p.querySelectorAll('.mol-row')].map((r) => [...r.querySelectorAll('button')].map((x) => [txt(x).replace(/^event/, ''), x.getAttribute('aria-pressed')])),
    hint: p.querySelector('.mol-hint') ? txt(p.querySelector('.mol-hint')) : null }; }, sel);
const val = (page, sel) => page.$eval((sel || 'form[data-mol]') + ' [data-mol-text]', (x) => ({ v: x.value, focus: document.activeElement === x }));
const errOf = (page, sel) => page.$eval((sel || 'form[data-mol]') + ' [data-mol-err]', (e) => e.hidden ? null : e.textContent.replace(/^report_problem/, ''));
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.toast');
  return t ? [t.querySelector('span').textContent, [...t.querySelectorAll('button')].map((x) => x.textContent)] : null; });
const btnIn = (page, rowLabel, text) => page.evaluate(([rowLabel, text]) => {
  const row = document.querySelector(`[data-mol-pv] .mol-row[aria-label="${rowLabel}"]`);
  const x = [...row.querySelectorAll('button')].find((b) => b.textContent.replace(/^event/, '').trim() === text);
  return !!x; }, [rowLabel, text]);
const press = (page, rowLabel, text, scope) => page.evaluate(([rowLabel, text, scope]) => {
  const row = document.querySelector(`${scope || 'form[data-mol]'} [data-mol-pv] .mol-row[aria-label="${rowLabel}"]`);
  [...row.querySelectorAll('button')].find((b) => b.textContent.replace(/^event/, '').trim() === text).click(); }, [rowLabel, text, scope]);
"""


def _browse(tmp_path, body, data):
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    js = tmp_path / "scene.mjs"
    js.write_text(_LIB.replace("__PW__", os.path.join(PW, "index.mjs")) + "try {\n" + body
                  + "\n} finally { await b.close(); }\nconsole.log(JSON.stringify(out));\n", encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_SHELL = ('<aside class="drawer"></aside><nav></nav><div class="sheetscrim" aria-hidden="true"></div>'
          '<div class="sheet" role="dialog" aria-label="화면 이동"></div>')
_NI_STUB = "<script>window.__ni = 0; window.wdSecWin = {newIssue: function(){ window.__ni++; }};</script>"


def _rows(extra=()):
    return _mrows([_me(1, title="견적서 보내기", pinned=1, pin_rank=1), _me(2, title="회의록 정리"), _me(3, title="자료 정리")] + list(extra))


def _page(lst, *, line=True, fab=False):
    """쪽과 같은 차례 — 칸(목록 밖), 목록, 셸 시트, 손맛·흐름·밀기 엔진 뒤에 「내가 할 일」 세 스크립트, 그 뒤 셸 번들(키 바탕·키 층·시트).
    fab 이면 빠른 액션(「이 화면」 칸에 한 줄 담기)과 그 스크립트."""
    js = [ui.FEEL_JS, ui.FLOW_JS, ui.SWIPE_JS, ui.MINEMEMO_JS, ui.MINEDRAG_JS, ui.MINELINE_JS, ui.KBDBASE_JS, ui.KEYS_JS, ui.SHEET_JS]
    if fab:
        js.append(ui.FAB_JS)
    scripts = "".join(f"<script>{s}</script>" for s in js)
    form = mine_view.oneline_form("T", NAMES) if line else ""
    dial = ui.TOGGLES + ui.fab_html(acts=fv.view_acts("turn", "", tab="mine" if line else "work")) if fab else ""
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>{ui.CSS}</style>'
            f'{form}<div class="wf-cols">{lst}{fv.FOLD_OPEN_JS}{fv.WSEG_JS}{fv.DETAIL_SLOT}</div>{_SHELL}{dial}{_NI_STUB}{scripts}')


def _data(**more):
    lst = fv.render_list(_rows(), token="T", now=NOW, tab="mine")
    lst2 = fv.render_list(_rows([_me(77, title="교육 자료 보내기 · 18:00까지", pinned=1, pin_rank=0)]), token="T", now=NOW, tab="mine")
    assert "data-mine-board" in lst and 'data-mine-iid="77"' in lst2
    work = fv.render_list(_work_rows([_issue(7, title="일곱")]), token="T", now=NOW, tab="work")
    return {"page": _page(lst), "list": lst, "list2": lst2, "work": _page(work, line=False), **more}


_READ_JS = r"""
  { const { ctx, page } = await open(1280);
    out.closed = await pv(page);
    await page.click('[data-mol-text]');
    out.empty = await pv(page);
    await page.keyboard.type('#가나은행 ~금 18:00 교육 자료 보내기');
    out.parsed = await pv(page);
    await page.click('[data-mol-chip="due"] .mol-x');
    out.litDue = { pv: await pv(page), val: await val(page) };
    await press(page, '기한', '내일');
    out.tomorrow = { pv: await pv(page), val: await val(page) };
    await page.fill('[data-mol-text]', '전화');
    out.projRow = (await pv(page)).rows[2];                               /* 기한 · 매주 · 프로젝트 */
    await page.click('[data-mol-all]');
    out.projAll = (await pv(page)).rows[2];
    await press(page, '기한', '12/14(월)');
    out.mon = { val: await val(page), pressed: (await pv(page)).rows[0] };
    await press(page, '기한', '12/14(월)');
    out.monOff = (await val(page)).v;
    await press(page, '프로젝트', '자차은행');
    out.proj = { val: (await val(page)).v, chips: (await pv(page)).chips };
    await page.fill('[data-mol-text]', '~10/22 자료');
    out.nextYear = await pv(page);
    await page.fill('[data-mol-text]', '#가나은헹 전화');
    out.like = (await pv(page)).lines;
    await page.click('[data-mol-pv] .mol-ln .mol-b');
    out.liked = (await val(page)).v;
    /* 다른 날 — showPicker 를 세고, 없앤 쪽에서는 날짜 칸에 포커스 */
    await page.evaluate(() => { window.__pk = 0; HTMLInputElement.prototype.showPicker = function(){ window.__pk++; }; });
    await page.click('[data-mol-other]');
    out.picker = await page.evaluate(() => window.__pk);
    await page.evaluate(() => { HTMLInputElement.prototype.showPicker = undefined; });
    await page.click('[data-mol-other]');
    out.pickFocus = await page.evaluate(() => document.activeElement.hasAttribute('data-mol-date'));
    await page.$eval('[data-mol-date]', (d) => { d.value = '2026-12-24'; d.dispatchEvent(new Event('change', { bubbles: true })); });
    out.picked = (await val(page)).v;
    await page.click('[data-mol-text]');
    await page.keyboard.press('Escape');
    out.esc1 = { shown: (await pv(page)).shown, focus: (await val(page)).focus };
    await page.keyboard.press('Escape');
    out.esc2 = (await val(page)).focus;
    await ctx.close(); }
"""


@needs_browser
def test_desktop_preview_chips_buttons(tmp_path):
    got = _browse(tmp_path, _READ_JS, _data())
    assert got["closed"]["shown"] is False
    assert got["empty"]["shown"] is True and got["empty"]["hint"].startswith("그냥 치고 Enter 를 누르면 할 일이 된다.")
    p = got["parsed"]
    assert p["chips"] == [["due", "12/11(금) 까지 · 모레"], ["proj", "가나은행"]]
    assert p["title"] == "교육 자료 보내기 · 18:00까지"
    assert got["litDue"]["pv"]["chips"] == [["proj", "가나은행"]]
    assert got["litDue"]["pv"]["title"] == "~금 18:00 교육 자료 보내기" and got["litDue"]["val"]["focus"] is True
    assert got["tomorrow"]["pv"]["chips"][0] == ["due", "12/10(목) 까지 · 내일"]
    assert got["tomorrow"]["pv"]["title"] == "~금 18:00 교육 자료 보내기" and got["tomorrow"]["val"]["focus"] is True
    assert [x[0] for x in got["projRow"]] == NAMES[:6] + ["모두 8"]
    assert [x[0] for x in got["projAll"]] == NAMES
    assert "~12/14" in got["mon"]["val"]["v"] and got["mon"]["val"]["focus"] is True
    assert [x for x in got["mon"]["pressed"] if x[1] == "true"] == [["12/14(월)", "true"]]
    assert got["monOff"] == "전화"
    assert got["proj"]["val"] == "전화 #자차은행 " and got["proj"]["chips"] == [["proj", "자차은행"]]
    assert got["nextYear"]["chips"] == [["due", "2027년 10/22(금) 까지"]]
    assert "올해 10/22 은 지났다. 내년으로 읽었다" in got["nextYear"]["lines"]
    assert any(x.startswith("비슷한 이름 「가나은행」이 있다") for x in got["like"])
    assert got["liked"] == "#가나은행 전화 "
    assert got["picker"] == 1 and got["pickFocus"] is True
    assert "~12/24" in got["picked"]
    assert got["esc1"] == {"shown": False, "focus": True} and got["esc2"] is False


@needs_browser
def test_next_year_chip_is_warn(tmp_path):
    body = r"""
  { const { ctx, page } = await open(1280);
    await page.click('[data-mol-text]'); await page.keyboard.type('~10/22 자료');
    out.warn = await page.$eval('[data-mol-chip="due"]', (c) => c.classList.contains('warn'));
    await page.fill('[data-mol-text]', '~12/22 자료');
    out.plain = await page.$eval('[data-mol-chip="due"]', (c) => c.classList.contains('warn'));
    await ctx.close(); }
"""
    got = _browse(tmp_path, body, _data())
    assert got == {"warn": True, "plain": False}


_ADD_JS = r"""
  { const { ctx, page, posts, gets } = await open(1280);
    await page.click('[data-mol-text]');
    await page.keyboard.type('#사 전화'); await page.keyboard.press('Enter'); await page.waitForTimeout(150);
    out.pick = { n: adds(posts).length, lines: (await pv(page)).lines, shown: (await pv(page)).shown };
    await page.click('[data-mol-pick] .mol-b');
    out.picked = (await val(page)).v;
    await page.fill('[data-mol-text]', '~금'); await page.keyboard.press('Enter'); await page.waitForTimeout(150);
    out.blank = { n: adds(posts).length, pv: await pv(page) };
    await page.fill('[data-mol-text]', '조합 중 글');
    await page.$eval('[data-mol-text]', (x) => {
      x.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true }));
      x.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', keyCode: 229, bubbles: true, cancelable: true })); });
    await page.waitForTimeout(150);
    out.compose = adds(posts).length;
    await page.fill('[data-mol-text]', '#가나은행 ~금 18:00 교육 자료 보내기');
    const g0 = gets.filter((g) => g.startsWith('/issues/flow')).length;
    await page.keyboard.press('Enter');
    await page.waitForSelector('[data-mine-iid="77"]', { timeout: 8000 });
    await page.waitForTimeout(150);
    out.sent = adds(posts);
    out.after = { val: await val(page), toast: await toast(page), flow: gets.filter((g) => g.startsWith('/issues/flow')).length - g0,
      hit: await page.$eval('[data-mine-iid="77"]', (r) => r.classList.contains('mb-hit')), gal: await page.$eval('[data-mol-gal]', (s) => s.value),
      shown: (await pv(page)).shown };
    await page.waitForTimeout(2300);
    out.hitGone = await page.$eval('[data-mine-iid="77"]', (r) => !r.classList.contains('mb-hit'));
    await page.click('.toast button');
    await page.waitForTimeout(300);
    out.undo = { sent: adds(posts).slice(-1)[0], toast: await toast(page) };
    await ctx.close(); }
"""


@needs_browser
def test_desktop_add_land_undo(tmp_path):
    got = _browse(tmp_path, _ADD_JS, _data())
    assert got["pick"]["n"] == 0 and got["pick"]["shown"] is True
    assert got["pick"]["lines"][0].startswith("「#사」에 맞는 프로젝트가 여럿이다. 고르면 담을 수 있다")
    assert got["picked"] == "#사내 전화 "
    assert got["blank"]["n"] == 0 and got["blank"]["pv"]["none"] is True and got["blank"]["pv"]["title"] == "제목이 아직 없다"
    assert got["compose"] == 0
    assert len(got["sent"]) == 1
    s = got["sent"][0]
    assert s["seen"] == "1" and s["title"] == "교육 자료 보내기 · 18:00까지" and s["due"] == "2026-12-11"
    assert s["proj"] == "가나은행" and s["gal"] == "todo" and s["fmt"] == "json" and s["token"] == "T"
    assert s["text"] == "#가나은행 ~금 18:00 교육 자료 보내기" and "proj_new" not in s and "lit" not in s
    a = got["after"]
    assert a["val"] == {"v": "", "focus": True} and a["gal"] == "todo"
    assert a["toast"] == ["#77 「지금 할 것」에 담았다", ["되돌리기"]]
    assert a["flow"] >= 1 and a["hit"] is True and got["hitGone"] is True
    assert got["undo"]["sent"] == {"token": "T", "fmt": "json", "undo": "1", "iid": "77", "lid": "0"}
    assert got["undo"]["toast"][0] == "#77 되돌렸다 — 이슈를 지웠다"


_FAIL_JS = r"""
  { const { ctx, page, posts, state } = await open(1280, null, { add: 'fail' });
    await page.selectOption('[data-mol-gal]', 'decide');
    await page.click('[data-mol-text]');
    await page.keyboard.type('#가나은행 ~금 18:00 교육 자료 보내기');
    await page.click('[data-mol-chip="due"] .mol-x');
    await page.keyboard.press('Enter'); await page.waitForTimeout(300);
    out.fail = { val: (await val(page)).v, err: await errOf(page), gal: await page.$eval('[data-mol-gal]', (s) => s.value),
      pv: await pv(page), sent: adds(posts).slice(-1)[0] };
    state.add = 'refuse';
    await page.click('.mol-add'); await page.waitForTimeout(300);
    out.refuse = await errOf(page);
    state.add = 'ok';
    await page.keyboard.press('Enter');
    await page.waitForSelector('[data-mine-iid="77"]', { timeout: 8000 });
    out.ok = { err: await errOf(page), n: adds(posts).length };
    await ctx.close(); }
"""


@needs_browser
def test_desktop_fail_keeps_text(tmp_path):
    got = _browse(tmp_path, _FAIL_JS, _data())
    f = got["fail"]
    assert f["val"] == "#가나은행 ~금 18:00 교육 자료 보내기" and f["gal"] == "decide"
    assert f["err"] == "담지 못했다. 친 글은 그대로 있다"
    assert f["pv"]["chips"] == [["proj", "가나은행"]] and f["pv"]["title"] == "~금 18:00 교육 자료 보내기"
    assert f["sent"]["lit"] == "~금" and f["sent"]["gal"] == "decide" and "due" not in f["sent"]
    assert got["refuse"] == "기한 꼴이 틀렸다 — 아무것도 안 담았다"
    assert got["ok"] == {"err": None, "n": 3}


_KEEP_JS = r"""
  { const { ctx, page } = await open(1280, null, { list: 'list' });
    await page.click('[data-mol-text]');
    await page.keyboard.type('#가나은행 ~금 전화');
    await page.click('[data-mol-chip="due"] .mol-x');
    await page.mouse.click(640, 880);                                   /* 덮개(미리 보기) 밖 — 칸 밖 누름 */
    out.blur = (await pv(page)).shown;
    await page.evaluate(() => window._wfRefresh());
    await page.waitForTimeout(300);
    await page.click('[data-mol-text]');
    out.after = { val: (await val(page)).v, pv: await pv(page) };
    await ctx.close(); }
"""


@needs_browser
def test_refresh_keeps_line(tmp_path):
    got = _browse(tmp_path, _KEEP_JS, _data())
    assert got["blur"] is False
    assert got["after"]["val"] == "#가나은행 ~금 전화"
    assert got["after"]["pv"]["chips"] == [["proj", "가나은행"]] and got["after"]["pv"]["title"] == "~금 전화"


_NKEY_JS = r"""
  { const { ctx, page } = await open(1280);
    await page.click('[data-key="issue-3"] [data-nav-main]');
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="3"]');
    await page.keyboard.press('n'); await page.waitForTimeout(150);
    out.mine = { line: (await val(page)).focus, ni: await page.evaluate(() => window.__ni) };
    await ctx.close(); }
  { const { ctx, page } = await open(1280, null, { page: 'work' });
    await page.click('[data-key="issue-7"] [data-nav-main]');
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="7"]');
    await page.keyboard.press('n'); await page.waitForTimeout(150);
    out.work = await page.evaluate(() => window.__ni);
    await ctx.close(); }
"""


@needs_browser
def test_n_key_goes_to_line(tmp_path):
    got = _browse(tmp_path, _NKEY_JS, _data())
    assert got["mine"] == {"line": True, "ni": 0}
    assert got["work"] == 1


_MIDNIGHT_JS = r"""
  { const { ctx, page, posts, clock } = await open(1280, null, { time: '2026-12-09T23:59:50' });
    await page.click('[data-mol-text]');
    await page.keyboard.type('~내일 전화');
    out.before = (await pv(page)).chips;
    await clock.setFixedTime(new Date('2026-12-10T00:00:05'));           /* 자정을 넘겨 Enter */
    await page.keyboard.press('Enter');
    await page.waitForSelector('[data-mine-iid="77"]', { timeout: 8000 });
    out.sent = adds(posts).slice(-1)[0];
    await ctx.close(); }
  { const { ctx, page, posts, clock } = await open(1280, null, { time: '2026-12-09T23:59:50' });
    await page.click('[data-mol-text]');
    await page.keyboard.type('회신 확인');
    out.btns = (await pv(page)).rows[0].map((x) => x[0]);
    await clock.setFixedTime(new Date('2026-12-10T00:00:05'));           /* 자정 앞에 그린 「내일」 단추를 자정 뒤에 누른다 */
    await press(page, '기한', '내일');
    out.btnVal = (await val(page)).v;
    out.btnChip = (await pv(page)).chips;
    await page.keyboard.press('Enter');
    await page.waitForSelector('[data-mine-iid="77"]', { timeout: 8000 });
    out.btnSent = adds(posts).slice(-1)[0];
    await ctx.close(); }
"""


@needs_browser
def test_seen_date_wins_past_midnight(tmp_path):
    """자정을 넘겨 담아도 사람이 본 날짜가 간다(1회차 11절 3) — 담기와 기한 단추 모두 마지막으로 그린 날로 읽는다."""
    got = _browse(tmp_path, _MIDNIGHT_JS, _data())
    assert got["before"] == [["due", "12/10(목) 까지 · 내일"]]
    assert got["sent"]["due"] == "2026-12-10" and got["sent"]["seen"] == "1" and got["sent"]["title"] == "전화"
    assert got["btns"][:2] == ["오늘", "내일"]
    assert got["btnVal"] == "회신 확인 ~12/10 "                           # 그린 날의 「내일」 날짜 꼴로 들어간다
    assert got["btnChip"] == [["due", "12/10(목) 까지 · 오늘"]]
    assert got["btnSent"]["due"] == "2026-12-10"


_NEWPROJ_JS = r"""
  { const { ctx, page } = await open(1280);
    await page.click('[data-mol-text]');
    await page.keyboard.type('#새곳 전화');
    out.first = (await pv(page)).chips;
    await page.keyboard.press('Enter');
    await page.waitForSelector('[data-mine-iid="77"]', { timeout: 8000 });
    await page.keyboard.type('#새곳 회신');
    out.next = (await pv(page)).chips;
    out.names = await page.$eval('form[data-mol]', (f) => JSON.parse(f.getAttribute('data-mol-proj')));
    await ctx.close(); }
"""


@needs_browser
def test_new_project_joins_page_list(tmp_path):
    """새 프로젝트로 담은 뒤에는 그 이름이 쪽 안 목록에 들어 다음 미리 보기가 「새 프로젝트」라 하지 않는다(리뷰 Minor 5)."""
    got = _browse(tmp_path, _NEWPROJ_JS, _data())
    assert got["first"] == [["proj", "새 프로젝트 새곳"]]
    assert got["next"] == [["proj", "새곳"]]
    assert got["names"][0] == "새곳" and got["names"][1:] == NAMES


# ── 매주(판 3 작업 7, 계획이 정한 것 12) ──

_WEEK_JS = r"""
  { const { ctx, page } = await open(1280);
    await page.click('[data-mol-text]');
    const row = async (label) => (await pv(page)).rows.find((r, i) => i === { '기한': 0, '매주': 1 }[label]);
    out.blank = await row('매주');
    await press(page, '매주', '목');
    out.thu = { val: (await val(page)).v, chips: (await pv(page)).chips, week: await row('매주'), due: await row('기한') };
    await press(page, '매주', '월');
    out.mon = { val: (await val(page)).v, chips: (await pv(page)).chips };
    await press(page, '매주', '목');
    await press(page, '매주', '월');
    out.off = { val: (await val(page)).v, chips: (await pv(page)).chips };
    await page.fill('[data-mol-text]', '~매주목 보고');
    await press(page, '기한', '12/11(금)');                                        /* 날짜 단추는 매주 조각을 그 날짜로 바꾼다 */
    out.toDate = { val: (await val(page)).v, chips: (await pv(page)).chips };
    await page.fill('[data-mol-text]', '~매주 토 점검');
    out.sat = { week: await row('매주'), chips: (await pv(page)).chips };
    await ctx.close(); }
  { const { ctx, page, posts } = await open(1280);
    await page.click('[data-mol-text]');
    await page.keyboard.type('~매주 목 주간 보고'); await page.keyboard.press('Enter');
    await page.waitForSelector('[data-mine-iid="77"]', { timeout: 8000 });
    out.sent = adds(posts).slice(-1)[0];
    await ctx.close(); }
"""


@needs_browser
def test_week_buttons_and_add(tmp_path):
    """「매주」 줄 — 빈 칸에서 「목」이면 `~매주목 `, 조각 「매주 목 · 다음 12/10(목)」, 걸린 동안 기한 날짜 단추는 눌린 꼴이 아니다. 「월」이면
    `~매주월목 `, 다시 둘 다 누르면 매주 조각이 빠진다. 날짜 단추는 매주 조각을 바꾼다. 토·일은 글에 걸렸을 때만 단추가 선다. 담으면 `rec` 이 간다.
    기준은 2026-12-09(수)."""
    got = _browse(tmp_path, _WEEK_JS, _data())
    off = lambda days: [[d, "false"] for d in days]                       # noqa: E731
    assert got["blank"] == off("월화수목금")
    t = got["thu"]
    assert t["val"] == "~매주목 " and t["chips"] == [["due", "매주 목 · 다음 12/10(목)"]]
    assert t["week"] == off("월화수") + [["목", "true"], ["금", "false"]]
    assert [x for x in t["due"] if x[1] == "true"] == []                    # 「내일」(12/10)이어도 눌린 꼴이 아니다
    assert got["mon"] == {"val": "~매주월목 ", "chips": [["due", "매주 월·목 · 다음 12/10(목)"]]}
    assert got["off"] == {"val": "", "chips": []}
    assert got["toDate"] == {"val": "~12/11 보고 ", "chips": [["due", "12/11(금) 까지 · 모레"]]}
    assert got["sat"] == {"week": off("월화수목금") + [["토", "true"]], "chips": [["due", "매주 토 · 다음 12/12(토)"]]}
    s = got["sent"]
    assert (s["rec"], s["due"], s["title"], s["text"]) == ("목", "2026-12-10", "주간 보고", "~매주 목 주간 보고")


# ── 폰 ──

_PHONE_JS = r"""
  { const { ctx, page, posts } = await open(390, PHONE, { page: 'phone', height: 844 });
    out.deskHidden = await page.$eval('form[data-mol]', (f) => f.offsetParent === null);
    await page.tap('label.fabmain'); await page.waitForTimeout(300);
    out.cell = await page.evaluate(() => {
      const rows = [...document.querySelectorAll('.fabhere .fabcells > *')];
      const c = document.querySelector('.fabhere [data-fk="oneline"]'), r = c.getBoundingClientRect();
      const lastRow = rows.slice(-4).map((x) => x.getAttribute('data-fk'));
      return { name: c.textContent.replace(/^add/, ''), last: lastRow[3], right: Math.max(...rows.map((x) => Math.round(x.getBoundingClientRect().right))) === Math.round(r.right) };
    });
    await page.tap('.fabhere [data-fk="oneline"]');
    await page.waitForSelector('[data-mol-sheet] [data-mol-text]', { timeout: 4000 });
    await page.waitForTimeout(300);
    const S = '[data-mol-sheet]';
    out.sheet = { title: await page.$eval('.sheet .sd-t', (x) => x.textContent), focus: (await val(page, S)).focus,
      pv: (await pv(page, S)).shown };
    await page.tap('[data-mol-gal-b="wait"]');
    out.gal = await page.$$eval('[data-mol-gal-b]', (xs) => xs.map((x) => [x.textContent, x.getAttribute('aria-pressed')]));
    await page.fill(S + ' [data-mol-text]', '#가나은행 ~내일 회신 확인');
    out.rows = (await pv(page, S)).rows;
    out.tall = await page.evaluate(() => [...document.querySelectorAll('[data-mol-sheet] :is(.mol-b,.mol-x,.mol-gb,[data-mol-send],[data-mol-text])')]
      .map((x) => Math.round(x.getBoundingClientRect().height)).filter((h) => h > 0));
    await page.tap('.sheet .sclose'); await page.waitForTimeout(500);
    out.shut = await page.evaluate(() => !window.esqSheet.isOpen());
    await page.evaluate(() => window._mineLineOpen()); await page.waitForTimeout(400);
    out.again = { val: (await val(page, S)).v, gal: await page.$eval('[data-mol-gal-b="wait"]', (x) => x.getAttribute('aria-pressed')),
      chips: (await pv(page, S)).chips };
    await page.fill(S + ' [data-mol-text]', '~내일 회신 확인');
    await page.tap('[data-mol-send]');
    await page.waitForSelector('[data-mine-iid="77"]', { timeout: 8000 });
    await page.waitForTimeout(300);
    out.sent = adds(posts).slice(-1)[0];
    out.done = { sheet: await page.evaluate(() => !window.esqSheet.isOpen()), toast: await toast(page),
      hit: await page.$eval('[data-mine-iid="77"]', (r) => r.classList.contains('mb-hit')) };
    await ctx.close(); }
  { const { ctx, page } = await open(390, PHONE, { page: 'phone', add: 'fail', height: 844 });
    await page.evaluate(() => window._mineLineOpen()); await page.waitForTimeout(400);
    await page.fill('[data-mol-sheet] [data-mol-text]', '회신 확인');
    await page.tap('[data-mol-send]'); await page.waitForTimeout(400);
    out.fail = { open: await page.evaluate(() => window.esqSheet.isOpen()), err: await errOf(page, '[data-mol-sheet]'),
      val: (await val(page, '[data-mol-sheet]')).v };
    await ctx.close(); }
  { const { ctx, page } = await open(390, PHONE, { page: 'empty', height: 844 });
    await page.tap('.wf-empty [data-mol-open]');
    await page.waitForSelector('[data-mol-sheet]', { timeout: 4000 });
    out.empty = await page.$eval('.sheet .sd-t', (x) => x.textContent);
    await ctx.close(); }
"""


@needs_browser
def test_phone_quick_action_sheet(tmp_path):
    lst = fv.render_list(_rows(), token="T", now=NOW, tab="mine")
    empty = fv.render_list([], token="T", now=NOW, tab="mine")
    assert "data-mol-open" in empty
    got = _browse(tmp_path, _PHONE_JS, _data(phone=_page(lst, fab=True), empty=_page(empty, fab=True)))
    assert got["deskHidden"] is True
    assert got["cell"] == {"name": "할 일 담기", "last": "oneline", "right": True}
    assert got["sheet"] == {"title": "할 일 담기", "focus": True, "pv": True}
    assert got["gal"] == [["할 일", "false"], ["정할 것", "false"], ["기다리는 것", "true"]]
    assert [x[0] for x in got["rows"][1]] == list("월화수목금")                  # 기한 아래 「매주」 줄(판 3)
    assert [x[0] for x in got["rows"][2]] == NAMES[:3] + ["모두 8"]
    assert got["tall"] and min(got["tall"]) >= 44, got["tall"]
    assert got["shut"] is True
    assert got["again"] == {"val": "#가나은행 ~내일 회신 확인", "gal": "true",
                            "chips": [["due", "12/10(목) 까지 · 내일"], ["proj", "가나은행"]]}
    assert got["sent"]["gal"] == "wait" and got["sent"]["due"] == "2026-12-10" and got["sent"]["title"] == "회신 확인"
    assert got["done"]["sheet"] is True and got["done"]["hit"] is True
    assert got["done"]["toast"] == ["#77 「기다리는 것」에 담았다", ["되돌리기"]]
    assert got["fail"] == {"open": True, "err": "담지 못했다. 친 글은 그대로 있다", "val": "회신 확인"}
    assert got["empty"] == "할 일 담기"
