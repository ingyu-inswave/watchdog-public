"""동작 판의 채운 단추와 진단(이슈 #20145 작업 3, 1회차 4.3절) — 서버가 그린 진짜 판과 행을 실제 브라우저에서 web/flow.js 로 돌린다.

맨 아래 채운 단추는 하나다: 밀어 두지 않은 결정의 「답하기」, 편 밀어 둔 결정의 「답하기」, 300ms 안에 온 진단의 단추, 행이 가는 곳. 30초 갱신이
판을 갈아도 굴린 자리·펴 둔 접이·선 진단은 남는다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import re
import subprocess

import pytest
from helpers import inline_assets, new_issue, swap_js

import flow
import flow_view as fv
import issues
import next_view
import sessionlist as sl
import tracker
from test_decpanel_js import PW, needs_browser
from test_flow_lines import _ask
from test_flow_page import NOW

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
/* 늦추지 않은 진단은 「전환 안에 온 것」이다 — web/flow.js 의 300ms 를 실제 시계로 재면 느린 기계에서는 늘 늦은 것이 된다(이슈 #20816). 그 문턱을 넓힌
   쪽을 주고, 300ms 자체는 `late` 를 준 장면이 원래 쪽으로 잰다 */
const QUICK = P.page.replace(/var FAST = 300;/, 'var FAST = 1e9;');
if (QUICK === P.page) throw new Error('web/flow.js 에 FAST = 300 이 없다');
/* o: {late 진단이 오는 ms, fail 진단을 처음 몇 번 실패시키나, phone} */
async function open(o = {}){
  const ctx = await b.newContext(o.phone ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } : { viewport: { width: 1280, height: 700 } });
  const log = { gets: [], posts: [] };
  let fails = o.fail || 0;
  await ctx.route('**/*', async (route) => {
    const q = route.request(), u = new URL(q.url());
    if (u.origin !== ORIGIN) return route.abort();
    const html = (body, status = 200) => route.fulfill({ status, contentType: 'text/html; charset=utf-8', body }).catch(() => {});
    if (q.method() === 'POST') {
      log.posts.push([u.pathname, q.postData()]);
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(P.closed) });
    }
    log.gets.push(u.pathname + u.search);
    let m = /^\/issues\/(\d+)\/(panel|diag)$/.exec(u.pathname);
    if (m && m[2] === 'diag') { if (o.late) await wait(o.late); return fails-- > 0 ? html('x', 500) : html(P.diags[m[1]]); }
    if (m) return html(P.panels[m[1]]);
    return u.pathname === '/issues' ? html(o.late ? P.page : QUICK) : u.pathname === '/issues/flow' ? html(P.list) : html('', 404);
  });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(ORIGIN + '/issues');
  return { ctx, page, log, errs };
}
async function panel(page, id){
  await page.click(`[data-key="issue-${id}"] [data-nav-main]`);     // 데스크톱 한 번 누름이 판을 연다(이슈 #20255)
  await page.mouse.move(5, 5);     // 손을 옮긴다 — 첫 누름 뒤 500ms 동안 판이 누름을 지나 보내다 옮기면 곧 받는다(elementFromPoint 를 잰다)
  await page.waitForSelector(`[data-pane=detail]:not([hidden]) [data-panel="${id}"]`);
}
/* 지금 보이는 것 — 바닥의 단추 글, 줄의 열쇠 차례(진단의 단추는 diag), 채운 단추의 갈래 */
const look = (page, sel) => page.evaluate((sel) => {
  const root = document.querySelector(sel), vis = (x) => x.getClientRects().length > 0 && getComputedStyle(x).visibility !== 'hidden';
  const txt = (x) => { const c = x.cloneNode(true); c.querySelectorAll('.msr').forEach((i) => i.remove()); return c.textContent.replace(/\s+/g, ' ').trim(); };
  const R = (root.closest('.sheet') || root).getBoundingClientRect(), btns = [...root.querySelectorAll('a,button')].filter(vis);
  const low = (x) => { const r = x.getBoundingClientRect(), top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return r.bottom <= R.bottom + 1 && R.bottom - r.bottom < 40 && !!top && x.contains(top); };
  const ls = root.querySelector('.wf-ls, .sd-acts');
  return { pri: root.getAttribute('data-pri'), foot: btns.filter(low).map(txt),
    keys: [...ls.children].filter(vis).map((x) => x.hasAttribute('data-wf-dgl') ? (x.querySelector('a,button') ? 'diag' : '') : x.getAttribute('data-pl') || '')
      .filter(Boolean) };
}, sel);
const PN = '[data-pane=detail] [data-panel]';
const said = (page) => page.evaluate(() => document.querySelector('[data-pane=detail] [data-wf-diag]').textContent.replace(/\s+/g, ' ').trim());
try {
  { const { ctx, page, log, errs } = await open();
    await panel(page, P.stall); await page.waitForSelector(PN + '[data-pri=diag]');
    out.fast = await look(page, PN); out.diagUrl = log.gets.filter((x) => /diag/.test(x));
    /* 펴 둔 기록 칸·굴린 자리·선 진단은 판을 다시 받아도 남는다. 펴 둔 기록 칸은 갱신을 막지 않는다 */
    await page.evaluate(() => { document.querySelector('[data-wf-fold=log]').open = true; document.activeElement.blur(); });
    await page.evaluate(() => { document.querySelector('[data-wf-body]').scrollTop = 120; window.__pn = document.querySelector('[data-panel]');
      document.querySelector('[data-pane=detail] [data-wf-diag]').__old = 1; });
    await page.mouse.move(5, 5); await page.evaluate(() => window.wdFresh.refresh());
    await page.waitForFunction(() => document.querySelector('[data-panel]') !== window.__pn);
    out.kept = { ...(await page.evaluate(() => ({ log: document.querySelector('[data-wf-fold=log]').open, top: document.querySelector('[data-wf-body]').scrollTop,
      diag: !!document.querySelector('[data-pane=detail] [data-wf-diag]').__old }))), ...(await look(page, PN)) };
    out.errs = errs; await ctx.close(); }
  { const { ctx, page, log } = await open();
    await panel(page, P.shut); await page.waitForSelector(PN + '[data-pri=diag]'); await page.mouse.move(5, 5);
    /* 진단에서 닫으면 「취소」가 판에 남고, 목록을 다시 받아도 판을 갈지 않는다 */
    await page.check(PN + ' [data-wf-diag] input[name=end][value="완료"]');
    await page.click(PN + ' [data-dg-go]'); await page.waitForSelector('[data-dg-undo]');
    await page.evaluate(() => { document.activeElement.blur(); window.__pn = document.querySelector('[data-panel]'); });
    const g = log.gets.length; await page.evaluate(() => window.wdFresh.refresh()); await wait(400);
    out.closed = { post: log.posts[0], undo: await page.locator('[data-dg-undo]').count(), list: log.gets.slice(g).includes('/issues/flow'),
      same: await page.evaluate(() => document.querySelector('[data-panel]') === window.__pn), toast: await page.locator('.fr-toast, .nx-toast').count() };
    await ctx.close(); }
  { const { ctx, page } = await open();
    await panel(page, P.dead); await page.waitForSelector('[data-wf-dgl] .dg-foot'); out.dead = await look(page, PN); await ctx.close(); }
  { const { ctx, page } = await open({ late: 700 });
    await panel(page, P.stall); await wait(100); out.waiting = await look(page, PN);
    await page.waitForSelector('[data-wf-dgl] .dg-foot'); out.late = await look(page, PN); await ctx.close(); }
  { const { ctx, page } = await open({ fail: 1 });
    await panel(page, P.stall); await page.waitForSelector('[data-wf-again]');
    out.failed = { said: await said(page), ...(await look(page, PN)) };
    await page.click('[data-wf-again]'); await page.waitForSelector('[data-wf-dgl] .dg-foot'); out.again = await look(page, PN); await ctx.close(); }
  /* 밀어 둔 결정 — 접혀 있으면 행이 가는 곳, 펴면 「답하기」가 바닥에 서고 「대화 열기」는 줄로 간다 */
  { const { ctx, page } = await open();
    await panel(page, P.parked); out.parked = await look(page, PN);
    await page.click(PN + ' .dp-dfr > summary'); await page.waitForSelector(PN + '[data-pri=dfr]'); out.unfolded = await look(page, PN);
    await page.click(PN + ' .dp-dfr > summary'); await page.waitForFunction(() => !document.querySelector('[data-panel]').hasAttribute('data-pri'));
    out.refolded = await look(page, PN); await ctx.close(); }
  /* 열린 결정 — 「답하기」는 끝까지 굴려도 바닥에 있고, 결정 뿌리 안이라 누르면 보낸다 */
  { const { ctx, page } = await open();
    await panel(page, P.ask); out.ask = await look(page, PN);
    await page.evaluate(() => { const b = document.querySelector('[data-wf-body]'); b.scrollTop = b.scrollHeight; });
    out.askEnd = await look(page, PN);
    await page.evaluate(() => { document.querySelector('[data-wf-body]').scrollTop = 0; });
    await page.click(PN + ' .dp-opt >> nth=1'); await page.click(PN + ' [data-dp-go]'); await wait(100);
    out.sent = await page.textContent('.nx-toast span');
    await ctx.close(); }
  /* 키 — . 은 행의 ⋯ 메뉴 첫 줄(이슈 #20619 — 판은 안 연다)이고 Esc 는 ⋯ 로 돌아온다, r 은 접힌 기록 칸을 펴고 들어간다. 줄 사이는 j 가 걷는다 */
  { const { ctx, page } = await open();
    const row = (id) => page.evaluate((id) => { const r = document.querySelector(`[data-key="issue-${id}"]`); r.tabIndex = -1; r.focus(); }, id);
    const at = () => page.evaluate(() => { const a = document.activeElement; return (a.closest('[data-pl]') || a).getAttribute('data-pl') || a.getAttribute('name') || a.tagName; });
    await row(P.plain); await page.keyboard.press('.'); await page.waitForSelector('.ra[open] .rmenu'); await wait(200);
    out.dot = await page.evaluate((pn) => [document.activeElement.getAttribute('data-ra-k'), !!document.querySelector(pn)], PN);
    await page.keyboard.press('Escape');
    out.dotShut = await page.evaluate(() => [document.activeElement.matches('.ra>summary'), document.querySelectorAll('.ra[open]').length]);
    /* → 는 판이 열려 있을 때 판으로(닫혀 있으면 행 링크로 들어간다 — 이슈 #20252 판 4) — ← 로 행에 돌아와 판을 둔 채 → */
    await page.click(`[data-key="issue-${P.plain}"] [data-nav-main]`); await page.waitForSelector(PN);
    await page.keyboard.press('ArrowRight'); out.right = [await at()];
    for (let i = 0; i < 2; i++) { await page.keyboard.press('j'); out.right.push(await at()); }
    await page.keyboard.press('ArrowLeft'); await page.keyboard.press('ArrowRight'); out.right.push(await at());
    await page.keyboard.press('Escape'); await page.keyboard.press('r'); await page.waitForSelector(PN);
    out.r = await page.evaluate(() => [document.activeElement.hasAttribute('data-wd-compose'), document.querySelector('[data-wf-fold=log]').open]);
    /* 검색 창의 「이 행」 — 숨은 시트 줄에서 모은다. 고르는 줄은 보기마다 하나다 */
    await page.keyboard.press('Escape'); await row(P.plain);
    out.acts = await page.evaluate(() => window._palette.collect(document.activeElement).filter((x) => x._grp === '이 행').map((x) => x.title));
    out.run = await page.evaluate(() => new Promise((done) => { document.addEventListener('submit', (e) => { e.preventDefault();
      done([e.target.getAttribute('action').replace(/\d+/, 'N'), e.target.elements.state.value]); });
      window._palette.run(window._palette.collect(document.activeElement).find((x) => /^상태 — 보류/.test(x.title))._act); }));
    await ctx.close(); }
  /* 폰 시트 — 같은 줄에서 기록 쓰기만 없다. 밀어 둔 결정을 펴면 「답하기」가 시트 바닥에 서고, 닫으면 진단을 뗀다 */
  { const { ctx, page } = await open({ phone: 1 });
    const SB = '.sheet.on .sd-body', pop = (id) => page.evaluate((id) => window.esqSwipe.openRow(document.querySelector(`[data-key="issue-${id}"]`)), id);
    await pop(P.stall); await page.waitForSelector(SB + '[data-pri=diag]'); await wait(500); out.sheet = await look(page, SB);
    await page.click('.sheet.on .sclose'); await wait(600); out.sheetGone = await page.locator('.sheet [data-dg]').count();
    await pop(P.parked); await wait(400); out.sheetParked = await look(page, SB);
    await page.click(SB + ' .dp-dfr > summary'); await page.waitForSelector(SB + '[data-pri=dfr]'); out.sheetUnfolded = await look(page, SB);
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _sess(conn, iid):
    conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created) VALUES (?,?,?,?)", (iid, "t", f"abcdef{iid:02d}", "2026-10-14T09:00:00"))


@pytest.fixture
def scene(monkeypatch, tmp_path):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    conn = tracker.connect()
    ids = {k: new_issue(conn, k) for k in ("stall", "shut", "dead", "parked", "ask", "plain")}
    conn.execute("UPDATE issue SET state='doing' WHERE id IN (?,?,?)", (ids["stall"], ids["shut"], ids["dead"]))
    conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated) VALUES (?,?,?,?,?,?,?,?,?)",
                 (ids["shut"], "", "feat-x", "develop", "", "merged", "", "2026-10-14T10:00:00", "2026-10-14T10:30:00"))
    for k in ("stall", "shut", "dead", "parked", "ask"):
        _sess(conn, ids[k])
    tracker.defer_decision(conn, _ask(conn, ids["parked"]), True)
    _ask(conn, ids["ask"])
    conn.commit()
    rows = [fv._attach_boards(conn, [flow.one(conn, i, now=NOW)])[0] for i in ids.values()]
    assert [fv.wants_diag(r) for r in rows] == [True, True, True, False, False, False]
    facts = issues.repo_facts

    def diag(k):
        """`dead` 만 등록되지 않은 저장소라 띄우기가 잠긴다 — 나머지는 저장소를 안 잰다."""
        monkeypatch.setattr(issues, "repo_facts", facts if k == "dead" else lambda conn, row, rows=None: (None, []))
        return next_view.render_diag_for(conn, ids[k], token="T", registry=([], ""), on="flow")
    diags = {str(ids[k]): diag(k) for k in ("stall", "shut", "dead")}
    monkeypatch.setattr(issues, "repo_facts", facts)
    conn.close()
    lst = '<div class="wf-list" data-pane="list">' + "".join(fv.row_html(r, token="T") for r in rows) + "</div>"
    body = re.sub(r'<div class="wf-list lite".*?(?=<aside class="wf-detail")', lambda _m: lst, inline_assets(fv.render_page("T", now=NOW)), count=1, flags=re.S)
    page = body if lst in body else pytest.fail("목록 자리를 못 찾았다")
    (tmp_path / "p.json").write_text(json.dumps({
        **ids, "list": lst, "page": page, "diags": diags, "panels": {str(i): fv.render_panel("T", i, now=NOW)[1] for i in ids.values()},
        "closed": {"ok": True, "said": "완료로 닫았다", "state": "done", "undo": {"undo": "1", "state": "doing", "was": "done"}}}), encoding="utf-8")
    return ids, tmp_path


@needs_browser
def test_filled_button_diagnosis_and_folds_in_a_browser(scene):
    ids, tmp = scene
    js = tmp / "s.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["errs"] == []
    rest = ["lower", "pin", "asker", "next", "recheck", "archive", "state", "edit", "log", "done"]
    # 「낮추기」는 세션 줄 묶음 끝(이슈 #20268). 「내 목록으로」·「세션이 연 이슈로」 줄은 「고정」 바로 뒤(이슈 #20259 판 C 판단 9)
    # 300ms 안에 온 진단 — 그 단추가 채운 단추고 「대화 열기」는 줄로 선다. 같은 일을 하는 「다시 띄우기」 줄은 없다
    assert got["fast"]["pri"] == "diag" and got["fast"]["keys"] == ["talk", "info", *rest]
    assert "대화 열기" not in got["fast"]["foot"] and any("띄우기" in x for x in got["fast"]["foot"]), got["fast"]
    assert got["diagUrl"][0] == f"/issues/{ids['stall']}/diag?on=flow"
    assert got["kept"] == {"log": True, "top": 120, "diag": True, **got["fast"]}
    assert re.match(rf"/issues/{ids['shut']}/state", got["closed"].pop("post")[0])
    assert got["closed"] == {"undo": 1, "list": True, "same": True, "toast": 0}
    # 받는 동안과 늦게 온 뒤 — 채운 단추는 그대로 「대화 열기」, 진단의 단추는 세션 묶음 첫 줄
    assert got["waiting"] == {"pri": None, "foot": ["대화 열기"], "keys": ["info", "launch", *rest]}
    assert got["late"] == {"pri": None, "foot": ["대화 열기"], "keys": ["info", "diag", *rest]}
    assert got["dead"] == got["late"]                                # 못 띄우는 저장소 — 잠긴 단추는 채운 단추가 되지 않고 까닭과 함께 줄로 선다
    assert got["failed"] == {"said": "진단을 읽지 못했다refresh 다시 받기", **got["waiting"]} and got["again"] == got["late"]
    # 밀어 둔 결정
    lines = ["info", "launch", *rest]
    assert got["parked"] == {"pri": None, "foot": ["대화 열기"], "keys": lines} == got["refolded"]
    assert got["unfolded"]["pri"] == "dfr" and got["unfolded"]["keys"] == ["talk", *lines]
    assert len(got["unfolded"]["foot"]) == 1 and "골랐다" in got["unfolded"]["foot"][0]
    # 열린 결정
    assert got["ask"]["pri"] == "answer" and got["ask"]["keys"] == ["talk", *lines] and got["ask"]["foot"] == ["물음 1개 중 0개 골랐다"] == got["askEnd"]["foot"]
    assert got["sent"].startswith(f"#{ids['ask']} 고른 대로 답했다")
    # 키와 검색 창
    assert got["dot"] == ["done", False] and got["dotShut"] == [True, 0]
    assert got["right"] == ["launch", "pin", "asker", "launch"] and got["r"] == [True, True]
    # j 는 「고정」 다음 줄 — 옮기기 줄(판단 9)
    head = [x.split(" (")[0] for x in got["acts"]][:7]
    # 옮기기 줄(판단 9)은 덧글 「아래 접힌 구획」을 이름에 안 붙인다(`.g`)
    # ⋯ 메뉴의 줄이 메뉴 차례로 맨 앞이고 판의 나머지 줄이 그 뒤다(이슈 #20619)
    assert head[:6] == ["완료로", "고정", "다시 챙길 날", "띄우기", "세션이 연 이슈로", "다음으로"] and head[6].startswith("보관 — ")
    names = [x.split(" (")[0] for x in got["acts"]]
    assert sum(x.startswith("보관 — ") for x in names) == 5 and [x for x in names if x.startswith("상태 — ")] == ["상태 — 진행", "상태 — 보류"]
    assert len([x for x in names if x.startswith(("완료로", "고정", "다시 챙길 날"))]) == 3 and "정보 열기" in names and "바꾸기" not in names and "값 고치기" in names
    assert got["run"] == ["/issues/N/state", "hold"]
    # 폰 시트
    phone = [k for k in rest if k != "log"]
    assert got["sheet"]["pri"] == "diag" and got["sheet"]["keys"] == ["talk", "info", *phone] and got["sheetGone"] == 0
    assert got["sheet"]["foot"] == got["fast"]["foot"]
    assert got["sheetParked"] == {"pri": None, "foot": ["대화 열기"], "keys": ["info", "launch", *phone]}
    assert got["sheetUnfolded"]["keys"] == ["talk", "info", "launch", *phone] and got["sheetUnfolded"]["foot"] == got["unfolded"]["foot"]


# ── 「봤음」 뒤 그 탭의 「안 봄으로」(이슈 #20145 판 2 작업 7, 계획 Review Focus 4) ─────────────────────────────────────
# 서버는 두 상태 — 안 본 리포트가 있음(before: 판에 「봤음」, 행에 표지), 봤음(after: 판에 숨긴 「안 봄으로」). POST 가 상태를 바꾼다.
_SEEN_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {}, ID = P.iid;
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
/*__SWAP__*/
async function open(o = {}){
  const ctx = await b.newContext(o.phone ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } : { viewport: { width: 1280, height: 700 } });
  await swapWatch(ctx);
  const st = { s: o.state || 'before', posts: [] }, D = o.D || P;           /* D — 장면(홑 이슈 P, 사슬 P.chain) */
  await ctx.route('**/*', async (route) => {
    const q = route.request(), u = new URL(q.url());
    if (u.origin !== ORIGIN) return route.abort();
    const html = (body) => route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body }).catch(() => {});
    if (q.method() === 'POST') {
      const f = new URLSearchParams(q.postData() || ''), undo = f.get('undo') === '1';
      st.posts.push({ path: u.pathname, undo: f.get('undo'), prev: f.get('prev'), fmt: f.get('fmt') });
      st.s = undo ? 'before' : 'after';
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(undo ? P.unseenJson : P.seenJson) });
    }
    if (u.pathname === `/issues/${D.iid}/panel`) return html(D.panel[st.s]);
    return u.pathname === '/issues' ? html(D.page[st.s]) : u.pathname === '/issues/flow' ? html(D.list[st.s]) : html('', 404);
  });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(ORIGIN + '/issues');
  return { ctx, page, st, errs };
}
const PN = '[data-pane=detail] [data-panel]';
/* 판·시트 안 「봤음」·「안 봄으로」 줄 — 보이나, prev 칸, 보낼 곳 */
const lines = (page, sel) => page.evaluate((sel) => {
  const box = document.querySelector(sel), one = (k) => { const f = box.querySelector(`form[data-pl=${k}]`);
    return f ? { shown: f.getClientRects().length > 0, prev: (f.querySelector('input[name=prev]') || {}).value ?? null,
                 action: new URL(f.action).pathname } : null; };
  return { seen: one('seen'), unseen: one('unseen') };
}, sel);
const store = (page) => page.evaluate((id) => sessionStorage.getItem('wd:seen:' + id), ID);
const mark = (page) => page.locator(`[data-pane=list] [data-key="issue-${ID}"] .wf-unseen`).count();
async function panel(page, id = ID){
  await page.click(`[data-key="issue-${id}"] [data-nav-main]`);     // 데스크톱 한 번 누름이 판을 연다(이슈 #20255)
  await page.mouse.move(5, 5);     // 손을 옮긴다 — 첫 누름 뒤 500ms 동안 판이 누름을 지나 보내다 옮기면 곧 받는다(elementFromPoint 를 잰다)
  await page.waitForSelector(`${PN}[data-panel="${id}"]`);
}
const shownUnseen = (page) => page.waitForFunction(() => { const f = document.querySelector('[data-pane=detail] form[data-pl=unseen]'); return f && f.getClientRects().length > 0; });
const saidUndone = (page) => page.waitForFunction(() => /안 본 것으로/.test((document.querySelector('.nx-toast span') || {}).textContent || ''));
try {
  { const { ctx, page, st, errs } = await open();
    await panel(page);
    out.before = { ...(await lines(page, PN)), mark: await mark(page) };
    await page.click(PN + ' form[data-pl=seen] button');
    await page.waitForSelector('.nx-toast'); out.toast = await page.textContent('.nx-toast span');
    out.toastUndo = await page.locator('.nx-toast button').count();
    await page.waitForFunction(() => { const f = document.querySelector('[data-pane=detail] form[data-pl=unseen]'); return f && f.getClientRects().length > 0; });
    out.after = { ...(await lines(page, PN)), mark: await mark(page), store: JSON.parse(await store(page)) };
    /* 10초 알림이 걷힌 뒤 — 판을 닫고 다시 열어도 그 탭에서는 「안 봄으로」가 선다 */
    await page.waitForSelector('.nx-toast', { state: 'detached', timeout: 15000 });
    await page.keyboard.press('Escape'); await page.mouse.move(5, 5); await panel(page);
    out.later = await lines(page, PN);
    await page.click(PN + ' form[data-pl=unseen] button');
    await page.waitForFunction(() => /안 본 것으로/.test((document.querySelector('.nx-toast span') || {}).textContent || ''));
    out.undone = { post: st.posts[1], store: await store(page), toast: await page.textContent('.nx-toast span') };
    await page.waitForSelector(PN + ' form[data-pl=seen]');
    out.back = { ...(await lines(page, PN)), mark: await mark(page) };
    out.first = st.posts[0]; out.errs = errs; await ctx.close(); }
  /* 다른 탭 — 서버는 봤음 상태여도 그 탭에 열쇠가 없으니 숨은 채다 */
  { const { ctx, page, errs } = await open({ state: 'after' });
    await panel(page); out.other = await lines(page, PN); out.otherErrs = errs; await ctx.close(); }
  /* 사슬(구성원 둘 다 안 봄) — 첫 구성원을 본 뒤 판에는 다음 구성원의 「봤음」과 첫 구성원의 「안 봄으로」가 함께 선다(리뷰 1회차) */
  { const C = P.chain, { ctx, page, st, errs } = await open({ D: C });
    await panel(page, C.iid); out.cBefore = await lines(page, PN);
    await page.click(PN + ' form[data-pl=seen] button'); await shownUnseen(page);
    out.cAfter = { ...(await lines(page, PN)), store: JSON.parse(await page.evaluate((id) => sessionStorage.getItem('wd:seen:' + id), C.iid)) };
    await page.click(PN + ' form[data-pl=unseen] button'); await saidUndone(page);
    await page.waitForFunction(() => { const f = document.querySelector('[data-pane=detail] form[data-pl=unseen]'); return f && !f.getClientRects().length; });
    out.cBack = { ...(await lines(page, PN)), store: await page.evaluate((id) => sessionStorage.getItem('wd:seen:' + id), C.iid) };
    out.cPosts = st.posts; out.cErrs = errs; await ctx.close(); }
  /* 열쇠의 보낼 곳이 다른 출처이거나 「봤음」 길이 아니면 버리고 서버가 그린 폼의 주소로 보낸다 */
  { const { ctx, page, st, errs } = await open({ state: 'after' });
    out.badTo = [];
    for (const to of ['https://evil.test/issues/' + ID + '/seen', '/merge/1/approve', 'javascript:alert(1)']) {
      await page.evaluate(([id, to]) => sessionStorage.setItem('wd:seen:' + id, JSON.stringify({ prev: '2026-10-14T09:30:00', to })), [ID, to]);
      await panel(page); await shownUnseen(page);
      const seen = await lines(page, PN), n = st.posts.length;
      /* 되돌리기가 목록을 다시 받는다 — 갈린 뒤에 다음 바퀴의 행을 누른다 */
      await afterSwap(page, async () => { await page.click(PN + ' form[data-pl=unseen] button'); await saidUndone(page); });
      out.badTo.push({ action: seen.unseen.action, post: st.posts[n] });
      await page.evaluate(() => document.querySelector('.nx-toast').remove());
      await page.keyboard.press('Escape'); await page.mouse.move(5, 5);
      st.s = 'after';
    }
    out.badErrs = errs; await ctx.close(); }
  /* 폰 시트(390) — 열쇠가 없으면 숨고, 있으면 펴진다. 누르면 열쇠의 prev 를 보낸다(원본 행 폼이 아니라) */
  { const { ctx, page, st, errs } = await open({ phone: 1, state: 'after' });
    const SB = '.sheet.on .sd-body', pop = () => page.evaluate((id) => window.esqSwipe.openRow(document.querySelector(`[data-key="issue-${id}"]`)), ID);
    await pop(); await page.waitForSelector(SB); await wait(400); out.sheetNo = await lines(page, SB);
    await page.click('.sheet.on .sclose'); await wait(500);
    await page.evaluate((id) => sessionStorage.setItem('wd:seen:' + id, JSON.stringify({ prev: '2026-10-14T09:30:00', to: location.origin + '/issues/' + id + '/seen' })), ID);
    await pop(); await page.waitForSelector(SB); await wait(400); out.sheetYes = await lines(page, SB);
    out.sheetBox = await page.evaluate((sb) => { const f = document.querySelector(sb + ' form[data-pl=unseen]'), r = f.getBoundingClientRect();
      return { h: Math.round(r.height), over: document.documentElement.scrollWidth > innerWidth }; }, SB);
    await page.click(SB + ' form[data-pl=unseen] button');
    await page.waitForFunction(() => /안 본 것으로/.test((document.querySelector('.nx-toast span') || {}).textContent || ''));
    out.sheetPost = st.posts[0]; out.sheetStore = await store(page); out.phoneErrs = errs; await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture
def seen_scene(monkeypatch, tmp_path):
    import datetime as dt

    import next_action
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    conn = tracker.connect()
    iid = new_issue(conn, "리포트 단 이슈")
    _sess(conn, iid)
    tracker.add_report(conn, iid, "1차 구현", 1, at=(NOW - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S"))
    conn.commit()

    # 접힌 행 — 닫힌 앞 판 ca 가 열린 cb 의 행에 접힌다. 둘 다 리포트가 있고 안 봤다
    # (맨 앞의 처음 이슈는 일이 안 끝나 제 행으로 떨어져 나간다, 이슈 #20657 — ca 는 가운데다)
    c0, ca, cb = new_issue(conn, "처음"), new_issue(conn, "앞 판"), new_issue(conn, "뒤 판")
    for up, down in ((c0, ca), (ca, cb)):
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (up, down))
    conn.execute("UPDATE issue SET state='done', done_at=? WHERE id IN (?,?)", (NOW.strftime("%Y-%m-%dT%H:%M:%S"), c0, ca))
    for i in (ca, cb):
        tracker.add_report(conn, i, "구현", 1, at=(NOW - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S"))
    conn.commit()

    def state(rid=iid):
        rows = [flow.one(conn, rid, now=NOW)]
        fv._attach_unseen(conn, rows, NOW)
        lst = '<div class="wf-list" data-pane="list">' + fv.row_html(rows[0], token="T") + "</div>"
        body = re.sub(r'<div class="wf-list lite".*?(?=<aside class="wf-detail")', lambda _m: lst,
                      inline_assets(fv.render_page("T", now=NOW)), count=1, flags=re.S)
        assert lst in body, "목록 자리를 못 찾았다"
        return lst, body, fv.render_panel("T", rid, now=NOW)[1]
    before, cbefore = state(), state(cb)
    me, at = next_action.reader(conn), NOW.strftime("%Y-%m-%dT%H:%M:%S")
    tracker.seen_set(conn, iid, me, at)
    tracker.seen_set(conn, ca, me, at)                       # 사슬은 첫 구성원만 봤다
    after, cafter = state(), state(cb)
    conn.close()
    assert f'action="/issues/{cb}/seen"' in cafter[2] and 'data-pl="unseen"' in cafter[2]
    assert 'data-pl="seen"' in before[2] and 'data-pl="unseen"' in after[2] and "wf-unseen" in before[0] and "wf-unseen" not in after[0]
    prev = "2026-10-14T09:30:00"
    (tmp_path / "p.json").write_text(json.dumps({
        "iid": iid,
        "list": {"before": before[0], "after": after[0]}, "page": {"before": before[1], "after": after[1]},
        "panel": {"before": before[2], "after": after[2]},
        "chain": {"iid": cb, "members": [ca, cb], "list": {"before": cbefore[0], "after": cafter[0]},
                  "page": {"before": cbefore[1], "after": cafter[1]}, "panel": {"before": cbefore[2], "after": cafter[2]}},
        "seenJson": {"ok": True, "prev": prev, "said": next_view.SEEN_SAID["seen"], "undo": {"undo": "1", "prev": prev}},
        "unseenJson": {"ok": True, "said": next_view.SEEN_SAID["unseen"]}}), encoding="utf-8")
    return iid, prev, tmp_path, (ca, cb)


@needs_browser
def test_seen_then_tab_shows_unseen_line(seen_scene):
    iid, prev, tmp, (ca, cb) = seen_scene
    js = tmp / "seen.mjs"
    js.write_text(_SEEN_JS.replace("__PW__", os.path.join(PW, "index.mjs")).replace("/*__SWAP__*/", swap_js()), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["errs"] == got["otherErrs"] == got["phoneErrs"] == []
    to = f"/issues/{iid}/seen"
    # 안 본 리포트가 있는 판 — 「봤음」이 서고 「안 봄으로」는 숨은 채다. 행에는 표지
    hid = {"shown": False, "prev": "", "action": to}
    assert got["before"] == {"seen": {"shown": True, "prev": None, "action": to}, "unseen": hid, "mark": 1}
    assert got["first"] == {"path": to, "undo": None, "prev": None, "fmt": "json"}
    assert got["toast"] == f"#{iid} 봤음으로 적었다" and got["toastUndo"] == 1
    # 받아진 뒤 — 판을 다시 받아 숨긴 「안 봄으로」가 펴지고 prev 가 찬다. 표지는 서버 판정(after)대로 없다
    assert got["after"]["seen"] is None and got["after"]["unseen"] == {"shown": True, "prev": prev, "action": to}
    assert got["after"]["mark"] == 0 and got["after"]["store"]["prev"] == prev and got["after"]["store"]["to"].endswith(to)
    # 10초 알림이 걷힌 뒤에도 그 탭의 판에서 되돌릴 수 있다(Review Focus 4)
    assert got["later"] == {"seen": None, "unseen": {"shown": True, "prev": prev, "action": to}}
    assert got["undone"]["post"] == {"path": to, "undo": "1", "prev": prev, "fmt": "json"}
    assert got["undone"]["store"] is None and got["undone"]["toast"] == f"#{iid} 안 본 것으로 되돌렸다"
    assert got["back"] == {"seen": {"shown": True, "prev": None, "action": to}, "unseen": hid, "mark": 1}
    # 다른 탭(빈 sessionStorage) — 숨은 채
    assert got["other"] == {"seen": None, "unseen": hid}
    # 사슬 — 첫 구성원 ca 를 본 뒤: 다음 구성원 cb 의 「봤음」과 ca 를 되돌리는 「안 봄으로」가 함께 선다. 되돌리면 ca 로 간다
    assert got["cErrs"] == [] and got["cBefore"]["seen"]["action"] == f"/issues/{ca}/seen" and got["cBefore"]["unseen"]["shown"] is False
    assert got["cAfter"]["seen"] == {"shown": True, "prev": None, "action": f"/issues/{cb}/seen"}
    assert got["cAfter"]["unseen"] == {"shown": True, "prev": prev, "action": f"/issues/{ca}/seen"}
    assert got["cAfter"]["store"] == {"prev": prev, "to": f"https://wd.test/issues/{ca}/seen"}
    assert got["cPosts"] == [{"path": f"/issues/{ca}/seen", "undo": None, "prev": None, "fmt": "json"},
                             {"path": f"/issues/{ca}/seen", "undo": "1", "prev": prev, "fmt": "json"}]
    assert got["cBack"]["seen"]["action"] == f"/issues/{ca}/seen" and got["cBack"]["unseen"]["shown"] is False and got["cBack"]["store"] is None
    # 열쇠의 보낼 곳이 다른 출처·다른 길이면 버린다 — 서버가 그린 폼의 주소(이 행의 「봤음」 길)로 보낸다
    assert got["badErrs"] == [] and len(got["badTo"]) == 3
    assert all(x == {"action": to, "post": {"path": to, "undo": "1", "prev": prev, "fmt": "json"}} for x in got["badTo"]), got["badTo"]
    # 폰 시트 — 같은 줄, 같은 규칙(엔진이 복제본의 hidden 을 떼도 숨는다)
    assert got["sheetNo"]["unseen"]["shown"] is False and got["sheetYes"]["unseen"] == {"shown": True, "prev": prev, "action": to}
    assert got["sheetBox"]["h"] >= 44 and got["sheetBox"]["over"] is False
    assert got["sheetPost"] == {"path": to, "undo": "1", "prev": prev, "fmt": "json"} and got["sheetStore"] is None
