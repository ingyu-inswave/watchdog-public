"""「내가 할 일」 매주 하는 일의 손(이슈 #20152 판 3 작업 7) — 실제 브라우저에서 web/mineweek.js 를 진짜 판 꼴(`flow_view.render_list(tab="mine")`)과
진짜 판 줄(`flow_view._lines_html`·`panel_primary`)로 돌린다. 쓰기 길(`POST /issues/<n>/week`·`/state`)과 목록 다시 받기(`/issues/flow`)·판
(`/issues/<n>/panel`)은 가짜 라우트다. 기기 시각은 `clock.setSystemTime` 으로 2026-12-10(목) 09:10 에서 흐른다, 서버 그림도 같은 때다.

- 데스크톱: 판 바닥 「이번 차례 끝 · 다음 12/17(목)」 → `do=end`·`was`, 알림과 되돌리기(`undo=1`·`snap`·`lid`), 목록 다시 받기 한 번, 행 짚기.
  판의 요일 단추(누른 단추 값이 실린다), 초안 고르개(「바꾸기」를 눌러야 나가고 고를 수 없는 선택지는 안 낸다), 「반복 그만두기」(flow.js 의
  닫기 길 — `end=완료`·10초 되돌리기), 거절·끊김, 매주 행의 메모 쓰기와 쓰던 글(선행 점검 F3), 펼친 메모 「초안 열기」.
- 폰: 길게 눌러 연 시트의 매주 묶음(요일 단추·건너뛰기·맨 끝 24px 떨어진 「반복 그만두기」, 44px), 시트에서 누른 요일이 그 값으로 나가고
  고르개는 복제본이 낸다, 펼친 메모 곁 세 칸, 왼쪽 밀기 「이번 차례 끝」은 바로 저장.
Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길). 이름은 모두 지어낸 것이다."""
import datetime as dt
import json
import os
import subprocess

import flow_view as fv
import mine_view as mv
import ui
from test_decpanel_js import PW, needs_browser
from test_flow_panel import _jobs
from test_minememo_js import _SHELL

NOW = dt.datetime(2026, 12, 10, 9, 10, 0)

_LIB = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
const PHONE = { hasTouch: true, isMobile: true };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const SNAP = '{"due":"2026-12-10","days":"목","job":"","done":"","draft_due":"","draft_at":"","at":"2026-12-10T09:10:00"}';
/* opt.week: 'ok'(기본) | 'stale'(409 그새 바뀜) | 'lost'(끊김) */
async function open(width, extra, opt){
  opt = opt || {};
  const ctx = await b.newContext({ viewport: { width, height: opt.height || 900 }, ...(extra || {}) });
  await ctx.clock.setSystemTime(new Date('2026-12-10T09:10:00'));   /* 흐르는 시계 — 고정하면 flow.js 의 「손이 멈췄나」(`still`)가 안 끝난다 */
  const posts = [], gets = [];
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    const body = req.postData() || '', f = new URLSearchParams(body);
    const json = (status, o) => route.fulfill({ status, contentType: 'text/html; charset=utf-8', body: JSON.stringify(o) });
    const html = (h) => route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: h });
    if (u.pathname === '/webpush/seen') return json(200, { ok: true });
    /* 아이콘 글꼴 — 없으면 아이콘 이름이 글자로 서서 칸 폭 재기가 틀린다(docs/icons.md) */
    if (u.pathname === '/assets/msr.woff2') return route.fulfill({ status: 200, contentType: 'font/woff2', body: fs.readFileSync(P.font) });
    if (req.method() === 'POST') {
      posts.push({ path: u.pathname, f: Object.fromEntries(f) });
      if (/^\/issues\/\d+\/week$/.test(u.pathname)) {
        if (opt.week === 'lost') return route.abort();
        if (f.get('undo') === '1') return json(200, { ok: true, said: '되돌렸다', due: '2026-12-10', sec: 'now', updated: 'w2' });
        if (opt.week === 'stale') return json(409, { ok: false, said: '그새 바뀌었다. 새 목록을 받았다', stale: true });
        const said = { end: '12/10(목) 차례를 끝냈다. 다음은 12/17(목)', skip: '건너뛰었다. 다음은 12/17(목)',
                       day: '요일을 바꿨다. 다음은 12/14(월)', job: '초안 작업을 이었다 — 주간보고 초안' }[f.get('do')] || '?';
        return json(200, { ok: true, said, due: '2026-12-17', sec: 'now', updated: 'w1',
                           undo: { undo: '1', snap: SNAP, lid: f.get('do') === 'end' ? '88' : '', was: 'w1' } });
      }
      if (/^\/issues\/\d+\/state$/.test(u.pathname)) {
        if (f.get('fmt') === 'json') return json(200, { ok: true, said: '닫았다', undo: { state: 'open', undo_close: '1' } });
        return route.fulfill({ status: 302, headers: { location: ORIGIN + '/issues' }, body: '' });
      }
      return json(404, { ok: false, said: '없는 길' });
    }
    gets.push(u.pathname + u.search);
    if (u.pathname === '/issues/flow') return html(P.list);
    const pm = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    if (pm) return html(P.panels[pm[1]] || `<div class="wf-panel" data-panel="${pm[1]}"><button type="button" data-wf-close>x</button></div>`);
    if (u.pathname === '/issues') return html(P.page);
    return html(`<p>쪽 ${u.pathname}</p>`);
  });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/issues');
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(150);
  return { ctx, page, posts, gets };
}
const sent = (posts, path) => posts.filter((p) => p.path === path).map((p) => p.f);
const flows = (gets) => gets.filter((g) => g.startsWith('/issues/flow')).length;
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.toast');
  return t ? [t.querySelector('span').textContent, [...t.querySelectorAll('button')].map((x) => x.textContent)] : null; });
const txt = (page, sel) => page.$eval(sel, (x) => x.textContent.replace(/\s+/g, ' ').trim());
const hit = (page, n) => page.waitForFunction((n) => { const r = document.querySelector(`[data-mine-iid="${n}"]`);
  return !!r && r.classList.contains('mb-hit'); }, n, { timeout: 3000 }).then(() => true, () => false);
const panel = async (page, n) => { await page.click(`[data-key="issue-${n}"] [data-lp-t]`);
  await page.waitForSelector(`[data-pane=detail]:not([hidden]) [data-panel="${n}"] [data-wf-foot] form, [data-pane=detail]:not([hidden]) [data-panel="${n}"] [data-wf-foot] a`); };
const box = (page, n) => page.evaluate((n) => {
  const t = document.querySelector(`#mb-m-${n} textarea[data-wd-compose]`);
  return t ? { val: t.value, shown: t.getClientRects().length > 0, focus: document.activeElement === t } : null; }, n);
const mid = (page, sel) => page.$eval(sel, (el) => { el.scrollIntoView({ block: 'center' }); const r = el.getBoundingClientRect();
  return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)]; });
async function touch(ctx, page){
  const cdp = await ctx.newCDPSession(page);
  return {
    down: (x, y) => cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y, id: 1 }] }),
    up: () => cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }),
  };
}
/* 폰 — 행 n 을 길게 눌렀다 그대로 뗀다(web/minedrag.js 가 들었다가 시트를 연다) */
async function hold(ctx, page, n){
  const T = await touch(ctx, page), [x, y] = await mid(page, `[data-mine-iid="${n}"] [data-lp-t]`);
  await T.down(x, y); await wait(750); await T.up(); await wait(700);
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


def _row(iid, title, *, due="", week=None):
    import test_flow
    from test_flow_view import _me
    issue = _me(iid, "open", title=title, due=due)
    (r,) = test_flow._rows([issue])
    if week is not None:
        r["week"] = week
    r["mb"] = mv.item_of(r, NOW.date(), rec=issue)
    return r


def _wk(st=None, job=""):
    """`_attach_week` 가 짓는 꼴 — 매주 목, 이번 차례 12/10(목), 다음 12/17(목)."""
    return {"days": "목", "job": job, "job_name": "주간보고 초안" if job else "", "draft": (st or {}).get("k", ""), "st": st, "lead": 1,
            "was": "w0", "next": "2026-12-17", "jobs": _jobs(), "taken": {"repo.rk.other": 9}, "home": ""}


def _rows():
    """매주 행 6(초안 작업 없음)·7(초안이 왔다, 리포트 5), 그냥 할 일 2."""
    return [_row(6, "주간 보고 올리기", due="2026-12-10", week=_wk()),
            _row(7, "가나은행 주간 점검", due="2026-12-10", week=_wk({"k": "ready", "rid": 5, "at": "08:41", "why": ""}, "repo.rk.weekly")),
            _row(2, "회의록 정리")]


def _panel(row):
    """판 조각 — 서버 판(`render_panel`)의 줄 묶음과 바닥(채운 단추)만 실은 꼴."""
    iid = row["iid"]
    return (f'<div class="wf-panel" data-panel="{iid}"><div class="wf-pb" data-wf-body><div class="wf-dh">'
            f'<button type="button" data-wf-close>x</button></div>'
            f'<div class="wf-ls">{fv._lines_html(row, token="T", phone=False, now=NOW)}</div></div>'
            f'<div class="wf-pf" data-wf-foot>{fv.panel_primary(row, token="T")[1]}</div></div>')


def _page(lst):
    """쪽과 같은 차례 — 손맛·흐름·밀기 엔진 뒤에 「내가 할 일」 스크립트(메모·끌기·매주), 그 뒤 셸 번들(키 바탕·키 층·시트)."""
    js = [ui.FEEL_JS, ui.FLOW_JS, ui.SWIPE_JS, ui.MINEMEMO_JS, ui.MINEDRAG_JS, ui.MINEWEEK_JS, ui.KBDBASE_JS, ui.KEYS_JS, ui.SHEET_JS]
    scripts = "".join(f"<script>{s}</script>" for s in js)
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>{ui.CSS}</style>'
            f'<div class="wf-cols">{lst}{fv.DETAIL_SLOT}</div>{_SHELL}{scripts}')


def _data():
    rows = _rows()
    lst = fv.render_list(rows, token="T", now=NOW, tab="mine")
    assert "data-mine-board" in lst and lst.count("data-mw-row") == 2
    return {"page": _page(lst), "list": lst, "panels": {str(r["iid"]): _panel(r) for r in rows},
            "font": os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "msr.woff2")}


_END_JS = r"""
  { const { ctx, page, posts, gets } = await open(1280);
    await panel(page, 6);
    out.foot = await txt(page, '[data-pane=detail] [data-wf-foot]');
    const before = flows(gets);
    await page.click('[data-pane=detail] [data-wf-foot] form[data-pl=wend] button');
    await page.waitForSelector('.toast');
    out.hit = await hit(page, 6);
    await page.waitForTimeout(300);
    out.sent = sent(posts, '/issues/6/week');
    out.toast = await toast(page);
    out.flows = flows(gets) - before;
    await page.click('.toast button'); await page.waitForTimeout(600);
    out.undo = sent(posts, '/issues/6/week').slice(1);
    out.undoToast = await toast(page);
    await ctx.close(); }
"""


@needs_browser
def test_end_from_panel_and_undo(tmp_path):
    got = _browse(tmp_path, _END_JS, _data())
    assert got["foot"] == "check 이번 차례 끝 · 다음 12/17(목)"
    assert got["sent"] == [{"token": "T", "back": "/issues", "do": "end", "was": "w0", "fmt": "json"}]
    assert got["toast"] == ["#6 12/10(목) 차례를 끝냈다. 다음은 12/17(목)", ["되돌리기"]]
    assert got["flows"] == 1 and got["hit"] is True                       # 목록 다시 받기 한 번, 받은 뒤 그 행을 짚는다
    snap = '{"due":"2026-12-10","days":"목","job":"","done":"","draft_due":"","draft_at":"","at":"2026-12-10T09:10:00"}'
    assert got["undo"] == [{"token": "T", "fmt": "json", "undo": "1", "snap": snap, "lid": "88", "was": "w1"}]
    assert got["undoToast"][0] == "#6 되돌렸다"


_LINES_JS = r"""
  { const { ctx, page, posts } = await open(1280);
    await panel(page, 6);
    await page.click('[data-pane=detail] form[data-pl=wdays] button[value="월"]');
    await page.waitForSelector('.toast'); await page.waitForTimeout(800);
    out.day = sent(posts, '/issues/6/week');
    out.dayToast = await toast(page);
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="6"] form[data-pl=wjob]');
    const sel = '[data-pane=detail] form[data-pl=wjob] select';
    out.off = await page.$$eval(sel + ' option', (os) => os.filter((o) => o.disabled).map((o) => o.value));
    await page.$eval(sel, (s) => { s.selectedIndex = [...s.options].findIndex((o) => o.value === 'repo.rk.monthly'); });
    await page.click('[data-pane=detail] form[data-pl=wjob] button[type=submit]'); await page.waitForTimeout(400);
    out.offPosts = sent(posts, '/issues/6/week').length;                    /* 고를 수 없는 선택지 — 안 낸다 */
    await page.selectOption(sel, 'repo.rk.weekly'); await page.waitForTimeout(400);
    out.pickPosts = sent(posts, '/issues/6/week').length;                   /* 고르기만으로는 안 나간다 */
    await page.click('[data-pane=detail] form[data-pl=wjob] button[type=submit]');
    await page.waitForTimeout(800);
    out.job = sent(posts, '/issues/6/week').slice(1);
    out.jobToast = await toast(page);
    await page.waitForSelector('[data-pane=detail]:not([hidden]) [data-panel="6"] form[data-pl=wstop]');
    await page.click('[data-pane=detail] form[data-pl=wstop] button');
    await page.waitForSelector('.toast'); await page.waitForTimeout(800);
    out.stop = sent(posts, '/issues/6/state');
    out.stopToast = await toast(page);
    out.stopWeek = sent(posts, '/issues/6/week').length;
    await ctx.close(); }
"""


@needs_browser
def test_panel_days_job_and_stop(tmp_path):
    got = _browse(tmp_path, _LINES_JS, _data())
    assert got["day"] == [{"token": "T", "back": "/issues", "do": "day", "was": "w0", "day": "월", "fmt": "json"}]   # 누른 단추 값이 실린다
    assert got["dayToast"] == ["#6 요일을 바꿨다. 다음은 12/14(월)", ["되돌리기"]]
    assert got["off"] == ["repo.rk.monthly", "repo.rk.other"] and got["offPosts"] == 1 and got["pickPosts"] == 1
    assert got["job"] == [{"token": "T", "back": "/issues", "do": "job", "was": "w0", "job": "repo.rk.weekly", "fmt": "json"}]
    assert got["jobToast"][0] == "#6 초안 작업을 이었다 — 주간보고 초안"
    # 「반복 그만두기」는 flow.js 의 닫기 길 — 완료와 같이 `end=완료`·그릴 때 상태, 되돌리기 알림
    assert got["stop"] == [{"token": "T", "back": "/issues", "state": "done", "fmt": "json", "end": "완료", "was": "open"}]
    assert got["stopToast"] == ["#6 닫았다", ["되돌리기"]] and got["stopWeek"] == 2


_FOCUS_JS = r"""
  { const { ctx, page, posts } = await open(1280);
    await panel(page, 6);
    const at = () => page.evaluate(() => { const a = document.activeElement, d = document.querySelector('[data-pane=detail]'), pl = a && a.closest('[data-pl]');
      return { inPanel: !!d && d.contains(a), pl: pl ? pl.getAttribute('data-pl') : null, v: (a && a.value) || '' }; });
    await page.focus('[data-pane=detail] form[data-pl=wdays] button[value="월"]');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.toast'); await page.waitForTimeout(1200);
    out.day = await at();
    await page.focus('[data-pane=detail] form[data-pl=wskip] button');
    await page.keyboard.press(' ');
    await page.waitForTimeout(1200);
    out.skip = await at();
    out.sent = sent(posts, '/issues/6/week').map((f) => [f.do, f.day || '']);
    await ctx.close(); }
"""


@needs_browser
def test_keyboard_write_keeps_focus_in_panel(tmp_path):
    """판에서 키보드로 낸 매주 줄 — 판을 다시 받은 뒤에도 포커스가 같은 줄의 같은 단추에 남는다(`body` 로 떨어지지 않는다, flow.js `stay`)."""
    got = _browse(tmp_path, _FOCUS_JS, _data())
    assert got["sent"] == [["day", "월"], ["skip", ""]]
    assert got["day"] == {"inPanel": True, "pl": "wdays", "v": "월"}
    assert got["skip"] == {"inPanel": True, "pl": "wskip", "v": ""}


_REFUSE_JS = r"""
  for (const mode of ['stale', 'lost']) {
    const { ctx, page, gets } = await open(1280, null, { week: mode });
    await panel(page, 6);
    const before = flows(gets);
    await page.click('[data-pane=detail] [data-wf-foot] form[data-pl=wend] button');
    await page.waitForSelector('.toast'); await page.waitForTimeout(700);
    out[mode] = { toast: await toast(page), flows: flows(gets) - before };
    await ctx.close(); }
"""


@needs_browser
def test_refuse_and_lost(tmp_path):
    got = _browse(tmp_path, _REFUSE_JS, _data())
    assert got["stale"] == {"toast": ["#6 그새 바뀌었다. 새 목록을 받았다", []], "flows": 1}
    assert got["lost"] == {"toast": ["#6 보냈는지 모른다 — 목록을 다시 받았다", []], "flows": 1}


_MEMO_JS = r"""
  { const { ctx, page } = await open(1280);
    await page.click('#mb-m-6 [data-mb-write]');
    out.open = await box(page, 6);
    await page.keyboard.type('초안 검토 중');
    await page.evaluate(() => window._wfRefresh()); await page.waitForTimeout(400);
    out.kept = await box(page, 6);
    out.side = await page.$$eval('#mb-m-7 .mb-act > *', (xs) => xs.map((x) => x.textContent.replace(/\s+/g, ' ').trim()));
    await page.click('#mb-m-7 a.mw-go');
    await page.waitForURL('**/issues/7/report/5', { timeout: 4000 }).catch(() => {});
    out.went = new URL(page.url()).pathname;
    await ctx.close(); }
"""


@needs_browser
def test_weekly_memo_write_and_draft_link(tmp_path):
    got = _browse(tmp_path, _MEMO_JS, _data())
    assert got["open"] == {"val": "", "shown": True, "focus": True}           # 매주 행에도 메모 쓰기가 열린다(「완료」 폼이 없어도)
    assert got["kept"]["val"] == "초안 검토 중" and got["kept"]["shown"] is True  # 목록을 갈아도 쓰던 글이 되살아난다(선행 점검 F3)
    assert got["side"] == ["description 초안 열기", "edit_note 메모 쓰기", "check 이번 차례 끝"]
    assert got["went"] == "/issues/7/report/5"


_SHEET_JS = r"""
  { const { ctx, page, posts } = await open(390, PHONE, { height: 844 });
    await hold(ctx, page, 6);
    out.on = await sheetOn(page);
    out.sheet = await page.evaluate(() => {
      const s = document.querySelector('.sheet'), r = (x) => x.getBoundingClientRect();
      const vis = (x) => x.getClientRects().length > 0;
      const items = [...s.querySelectorAll('.sd-acts > *')].filter(vis);
      const stop = s.querySelector('form[data-pl=wstop]');
      let prev = stop.previousElementSibling;
      while (prev && (prev.tagName === 'HR' || !vis(prev))) prev = prev.previousElementSibling;
      const hits = [...s.querySelectorAll('form[data-pl=wdays] button, form[data-pl=wskip] button, form[data-pl=wstop] button')];
      return { days: [...s.querySelectorAll('form[data-pl=wdays] button')].map((x) => [x.textContent, x.getAttribute('aria-pressed')]),
        skip: s.querySelector('form[data-pl=wskip]').textContent.replace(/\s+/g, ' ').trim(),
        stop: stop.textContent.replace(/\s+/g, ' ').trim(), last: items[items.length - 1] === stop,
        gap: Math.round(r(stop).top - r(prev).bottom),
        small: hits.filter((x) => r(x).height < 44 || r(x).width < 44).map((x) => x.textContent.trim()) };
    });
    await page.tap('.sheet form[data-pl=wdays] button[value="수"]');
    await page.waitForSelector('.toast'); await page.waitForTimeout(900);
    out.day = sent(posts, '/issues/6/week');
    out.shut = !(await sheetOn(page));
    await hold(ctx, page, 6);
    await page.selectOption('.sheet form[data-pl=wjob] select', 'repo.rk.tue');
    await page.tap('.sheet form[data-pl=wjob] button[type=submit]');
    await page.waitForTimeout(900);
    out.job = sent(posts, '/issues/6/week').slice(1);
    out.jobToast = await toast(page);
    await ctx.close(); }
"""


@needs_browser
def test_phone_sheet_week_lines(tmp_path):
    got = _browse(tmp_path, _SHEET_JS, _data())
    assert got["on"] is True
    s = got["sheet"]
    assert s["days"] == [["월", "false"], ["화", "false"], ["수", "false"], ["목", "true"], ["금", "false"]]
    assert s["skip"] == "arrow_right_alt 이번은 건너뛰기"
    assert s["stop"] == "stop_circle 반복 그만두기 — 이슈를 닫는다" and s["last"] is True and s["gap"] == 24
    assert s["small"] == []                                                       # 누르는 자리 44px 이상
    # 시트에서 누른 요일은 원래 폼의 같은 단추로 넘어가 그 값으로 나간다(공통 엔진의 순번 대응)
    assert got["day"] == [{"token": "T", "back": "/issues", "do": "day", "was": "w0", "day": "수", "fmt": "json"}] and got["shut"] is True
    # 고르개는 시트의 복제본이 제 값으로 낸다 — 같은 길(mineweek.js)
    assert got["job"] == [{"token": "T", "back": "/issues", "do": "job", "was": "w0", "job": "repo.rk.tue", "fmt": "json"}]
    assert got["jobToast"][0] == "#6 초안 작업을 이었다 — 주간보고 초안"


_PHONE_JS = r"""
  { const { ctx, page, posts } = await open(390, PHONE, { height: 844 });
    out.cells = await page.evaluate(() => {
      const a = document.querySelector('#mb-m-7 .mb-act'), ar = a.getBoundingClientRect();
      const cs = [...a.children].map((x) => { const r = x.getBoundingClientRect(); return { t: x.textContent.replace(/\s+/g, ' ').trim(),
        top: Math.round(r.top), h: Math.round(r.height), in: r.left >= ar.left - 1 && r.right <= ar.right + 1 }; });
      return { cs, over: a.scrollWidth - a.clientWidth, page: document.documentElement.scrollWidth - window.innerWidth };
    });
    await page.setViewportSize({ width: 360, height: 844 });                   /* 좁은 폰에서도 한 줄에 든다 */
    out.narrow = await page.evaluate(() => { const a = document.querySelector('#mb-m-7 .mb-act');
      return [a.scrollWidth - a.clientWidth, new Set([...a.children].map((x) => Math.round(x.getBoundingClientRect().top))).size]; });
    await page.setViewportSize({ width: 390, height: 844 });
    const [x, y] = await page.$eval('[data-key="issue-6"] [data-nav-main]', (a) => { a.scrollIntoView({ block: 'center' });
      const r = a.getBoundingClientRect(); return [r.right - 30, r.top + r.height / 2]; });
    await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x - 280, y, { steps: 14 });
    out.band = await page.evaluate(() => { const g = document.querySelector('.sw-bg'); return g ? g.textContent.trim() : null; });
    await page.mouse.up();
    await page.waitForTimeout(900);
    out.early = sent(posts, '/issues/6/week');
    out.state = sent(posts, '/issues/6/state').length;
    out.toast = await toast(page);
    await ctx.close(); }
"""


@needs_browser
def test_phone_memo_cells_and_swipe(tmp_path):
    got = _browse(tmp_path, _PHONE_JS, _data())
    c = got["cells"]
    assert [x["t"] for x in c["cs"]] == ["description 초안 열기", "edit_note 메모 쓰기", "check 이번 차례 끝"]
    assert len({x["top"] for x in c["cs"]}) == 1 and all(x["h"] >= 44 and x["in"] for x in c["cs"])   # 한 줄에 폭을 나눈다
    assert c["over"] <= 0 and c["page"] <= 0 and got["narrow"] == [0, 1]
    assert got["band"] == "check 이번 차례 끝"
    # 놓으면 바로 저장(10초 기다리지 않는다) — 이슈는 닫지 않는다
    assert got["early"] == [{"token": "T", "back": "/issues", "do": "end", "was": "w0", "fmt": "json"}] and got["state"] == 0
    assert got["toast"] == ["#6 12/10(목) 차례를 끝냈다. 다음은 12/17(목)", ["되돌리기"]]
