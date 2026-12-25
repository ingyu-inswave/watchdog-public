"""동작 판이 열린 동안(이슈 #20145 작업 4, 판단 40·41·42) — 서버가 그린 진짜 판과 행을 실제 브라우저에서 web/flow.js 로 돌린다.

- 안 낸 글: 기록 칸의 글과 고른 결정 보기는 닫기·Esc·다른 행의 점 셋·들어갔다 오기를 묻지 않고 넘어 이슈마다 이 기기에 남는다
  (글은 web/keep.js 의 `issue-log:<번호>`, 보기는 web/decsend.js 의 `talk:dc:<번호>`, 이슈 #20683). 다시 열면 그대로이고 「기록 쓰기」 줄에 「쓰던 글 있음」이 선다. 기록이 거절되면 그 글이 남는다. 폰 시트의
  고른 보기도 같다.
- 되돌리기: 판에서 누른 완료·보관은 행을 빼고 판을 닫고 10초 「되돌리기」 알림을 세운다. 고정·해제와 상태 바꾸기는 판이 그 행을 따라간다.
  「다음으로」는 폼대로 낸다(되돌리기 없음). 서버가 거절하면 그 글이 알림으로 서고 행과 판이 그대로다. 폰 시트의 완료도 같다.
- 30초 갱신으로 행이 빠지면 판은 남고 머리에 「목록에서 빠졌다」가 선다. 거르기가 빼면 안 낸 글이 있어도 닫는다(글은 남는다).

서버 답은 가짜다(라우트가 보낸 칸을 적고 정해진 꼴로 답한다) — 서버 쪽 답의 꼴은 tests/test_flow_panel.py 가 잰다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import re
import subprocess

import pytest
from helpers import inline_assets, new_issue

import flow
import flow_view as fv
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
const REFUSED = '그새 바뀌었다 — 지금은 「보류」다. 아무것도 바꾸지 않았다.';
async function open(o = {}){
  const ctx = await b.newContext(o.phone ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } : { viewport: { width: 1280, height: 800 } });
  const S = { gone: new Set(), pinned: new Set(), refuse: new Set(o.refuse || []), warn: new Set(o.warn || []) }, log = { gets: [], posts: [] };
  const list = () => '<div class="wf-list" data-pane="list">' + P.order.filter((i) => !S.gone.has(i)).sort((a, c) => S.pinned.has(c) - S.pinned.has(a))
    .map((i) => P.rows[i]).join('') + '</div>';
  await ctx.route('**/*', async (route) => {
    const q = route.request(), u = new URL(q.url());
    if (u.origin !== ORIGIN) return route.abort();
    const html = (body, status = 200) => route.fulfill({ status, contentType: 'text/html; charset=utf-8', body }).catch(() => {});
    const json = (obj, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(obj) }).catch(() => {});
    if (q.method() === 'POST') {
      const f = new URLSearchParams(q.postData() || ''), m = /^\/issues\/(\d+)\/(.+)$/.exec(u.pathname), id = m && +m[1], act = m && m[2];
      log.posts.push([u.pathname, Object.fromEntries(f)]);
      if (f.get('fmt') !== 'json') return html(P.page);                       /* 폼으로 낸 것 — 쪽을 옮긴다 */
      if (S.refuse.has(id)) return json({ ok: false, said: REFUSED }, 409);
      if (S.warn.has(id)) return json({ ok: false, page: true });            /* 닫기 전 경고 — 화면이 같은 폼을 보통으로 낸다 */
      if (act === 'state' && f.get('undo') === '1') { S.gone.delete(id); return json({ ok: true, said: '닫기를 취소했다 — 진행으로 돌아갔다', undo: null, state: 'doing' }); }
      if (act === 'state' && f.get('state') === 'done') {
        S.gone.add(id);
        return json({ ok: true, said: '완료로 닫았다', state: 'done',
                      undo: { undo: '1', state: 'doing', tags: '', rank: '', closed: '9', as: '완료', resv: null, resv_cond: null } });
      }
      if (act === 'state') return json({ ok: true, said: '바꿨다', state: f.get('state'),
                                         undo: f.get('undo_any') === '1' && f.get('exact') !== '1' ? { state: f.get('was'), was: f.get('state'), exact: '1' } : null });
      if (act === 'archive') { S.gone.add(id); return json({ ok: true, archived: true, said: '보관했다', undo: {}, undo_to: `/issues/${id}/unarchive` }); }
      if (act === 'unarchive') { S.gone.delete(id); return json({ ok: true, archived: false, said: '보관을 풀었다', undo: null }); }
      if (act === 'talk/pin') {
        if (f.get('on') === '1') { S.pinned.add(id); return json({ ok: true, pinned: true, ids: [id], ranks: {} }); }
        S.pinned.delete(id); return json({ ok: true, pinned: false, ids: [id], ranks: { [id]: 2 } });
      }
      return json({ error: '모르는 길' }, 404);
    }
    log.gets.push(u.pathname + u.search);
    const m = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    if (m) return html(P.panels[m[1]]);
    if (u.pathname === '/issues') return html(P.page);
    if (u.pathname === '/issues/flow') return html(list());
    if (/^\/issues\/\d+(\/talk)?$/.test(u.pathname)) return html('<!doctype html><meta charset="utf-8"><title>들어간 화면</title><p>들어간 화면</p>');
    return route.fulfill({ status: 204, body: '' }).catch(() => {});      /* 셸이 따로 받는 자산·알림 — 이 시험 밖 */
  });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(ORIGIN + '/issues');
  return { ctx, page, log, S, errs };
}
const PN = '[data-pane=detail] [data-panel]', LOG = PN + ' [data-pl=log]';
async function panel(page, id){
  await page.click(`[data-key="issue-${id}"] [data-nav-main]`);     // 데스크톱 한 번 누름이 판을 연다(이슈 #20255)
  await page.waitForSelector(`[data-pane=detail]:not([hidden]) [data-panel="${id}"]`);
}
const isOpen = (page) => page.evaluate(() => !document.querySelector('[data-pane=detail]').hidden);
const openId = (page) => page.evaluate(() => { const p = document.querySelector('[data-pane=detail]:not([hidden]) [data-panel]'); return p && p.getAttribute('data-panel'); });
const draft = (page) => page.evaluate(() => { const t = document.querySelector('[data-pane=detail] [data-pl=log] textarea'), s = t.closest('details').querySelector('summary');
  return [t.value, s.textContent.includes('쓰던 글 있음')]; });
async function write(page, text){
  await page.evaluate(() => { document.querySelector('[data-pane=detail] [data-pl=log]').open = true; });
  await page.fill(LOG + ' textarea', text);
}
const stored = (page, id) => page.evaluate((id) => { const g = window.wdKeep.get('issue-log:' + id); return g && g.v; }, id);
const picks = (page, id) => page.evaluate((id) => Object.values(JSON.parse(localStorage.getItem('talk:dc:' + id) || '{}')).map((d) => d.sel), id);
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.nx-toast'); return t ? [t.querySelector('span').textContent, !!t.querySelector('button')] : null; });
const shown = (page, id) => page.evaluate((id) => { const r = document.querySelector(`[data-pane=list] [data-key="issue-${id}"]`); return !!r && r.getClientRects().length > 0; }, id);
const sel = (page) => page.evaluate(() => [...document.querySelectorAll('[data-pane=list] .sel[data-key]')].map((r) => r.getAttribute('data-key')));
const first = (page) => page.evaluate(() => document.querySelector('[data-pane=list] [data-key]').getAttribute('data-key'));
const panels = (log) => log.gets.filter((x) => /\/panel$/.test(x)).length;
async function refreshed(page, log){
  const n = log.gets.filter((x) => x === '/issues/flow').length;
  await page.mouse.move(5, 5); await page.evaluate(() => window.wdFresh.refresh());
  while (log.gets.filter((x) => x === '/issues/flow').length === n) await wait(20);
  await wait(150);
}
try {
  /* 안 낸 글 — 닫기·Esc·다른 행·들어갔다 오기 */
  { const { ctx, page, errs } = await open();
    await panel(page, P.plain); await write(page, '쓰던 기록');
    await page.keyboard.press('Escape'); out.escClosed = !(await isOpen(page));
    await panel(page, P.plain); out.esc = await draft(page);
    out.storedLog = await stored(page, P.plain);
    await panel(page, P.other); out.otherClean = await draft(page);
    await panel(page, P.plain); out.other = await draft(page);
    await page.click(PN + ' [data-wf-close]'); await panel(page, P.plain); out.x = await draft(page);
    /* 결정 보기 */
    await panel(page, P.ask); await page.click(PN + ' .dp-opt >> nth=1');
    await page.click(PN + ' [data-wf-close]'); await panel(page, P.ask);
    out.dec = await page.evaluate(() => [...document.querySelectorAll('[data-pane=detail] .dp-opt input')].map((i) => i.checked));
    out.decGo = await page.evaluate(() => document.querySelector('[data-pane=detail] [data-dp-go]').textContent.replace(/\s+/g, ' ').trim());
    /* 거르기가 빼면 글이 있어도 닫는다 — 글은 남는다 */
    await panel(page, P.plain); await write(page, '거르기 앞');
    await page.evaluate((id) => { document.querySelector(`[data-key="issue-${id}"]`).hidden = true; window._wfFollow(); }, P.plain);
    out.filtered = [await isOpen(page), (await stored(page, P.plain)).text];
    await page.evaluate((id) => { document.querySelector(`[data-key="issue-${id}"]`).hidden = false; }, P.plain);
    /* 들어갔다 오기(리뷰 초점 1) */
    await panel(page, P.plain); await write(page, '들어갔다 와도');
    await page.dblclick(`[data-key="issue-${P.plain}"] [data-nav-main]`);   // 데스크톱은 두 번 누름이 들어간다(이슈 #20255)
    await page.waitForSelector('text=들어간 화면'); out.went = new URL(page.url()).pathname;
    await page.goBack(); await page.waitForSelector('[data-pane=list]'); await wait(500);
    if (!(await isOpen(page))) await panel(page, P.plain);
    out.back = await draft(page);
    /* 기록을 냈는데 그 자리에서 그린 답이 왔다(여기 가짜 서버) — 받아진 것이 아니라 글이 남는다. 받아져 지워지는 쪽은 진짜 콘솔로 잰다
       (tests/test_decision_draft_js.py). 고른 보기는 그 이슈 몫이라 어느 쪽이든 남는다 */
    await page.evaluate(() => { document.querySelector('[data-pane=detail] [data-pl=log]').open = true; });
    await page.click(LOG + ' button[type=submit]'); await page.waitForLoadState('load'); await page.waitForSelector('[data-pane=list]');
    await wait(200); out.sent = [await stored(page, P.plain), await picks(page, P.ask)];
    out.errs = errs; await ctx.close(); }

  /* 완료 — 행이 빠지고 판이 닫히고 되돌리기, 되돌리면 행이 돌아온다 */
  { const { ctx, page, log } = await open();
    await panel(page, P.plain); await page.click(PN + ' [data-pl=done] button'); await page.waitForSelector('.nx-toast');
    out.done = { post: log.posts.at(-1), open: await isOpen(page), row: await shown(page, P.plain), toast: await toast(page) };
    await wait(300); out.doneListed = await shown(page, P.plain);
    const n = log.posts.length; await page.click('.nx-toast button');
    while (!(await shown(page, P.plain))) await wait(20);
    out.undone = { post: log.posts.slice(n), toast: await toast(page), open: await isOpen(page) };
    await ctx.close(); }

  /* 보관 */
  { const { ctx, page, log } = await open();
    await panel(page, P.plain); await page.click(PN + ' [data-pl=archive] button'); await page.waitForSelector('.nx-toast');
    out.archive = { post: log.posts.at(-1), open: await isOpen(page), row: await shown(page, P.plain), toast: await toast(page) };
    const n = log.posts.length; await page.click('.nx-toast button');
    while (!(await shown(page, P.plain))) await wait(20);
    out.unarchived = log.posts.slice(n);
    await ctx.close(); }

  /* 상태 바꾸기와 고정 — 판이 그 행을 따라간다 */
  { const { ctx, page, log } = await open();
    await panel(page, P.plain);
    await page.selectOption(PN + ' [data-pl=state] select', 'hold'); const g = panels(log);
    await page.click(PN + ' [data-pl=state] button'); await page.waitForSelector('.nx-toast');
    while (panels(log) === g) await wait(20);
    out.state = { post: log.posts.at(-1), open: await openId(page), sel: await sel(page), toast: await toast(page) };
    let n = log.posts.length; await page.click('.nx-toast button'); while (log.posts.length === n) await wait(20); await wait(200);
    out.stateBack = log.posts.at(-1); out.stateBackToast = await toast(page);
    const h = panels(log);
    await page.click(PN + ' [data-pl=pin] button'); await page.waitForSelector('.nx-toast');
    while (panels(log) === h) await wait(20);
    out.pin = { post: log.posts.at(-1), open: await openId(page), sel: await sel(page), first: await first(page), toast: await toast(page) };
    n = log.posts.length; await page.click('.nx-toast button'); while (log.posts.length === n) await wait(20); await wait(300);
    out.unpin = { post: log.posts.at(-1), open: await openId(page), sel: await sel(page), first: await first(page) };
    /* 「다음으로」는 폼대로 — 되돌리기가 없다 */
    await wait(500);                                    /* 목록을 간 뒤 400ms 는 누름을 먹는다(판단 33) */
    await panel(page, P.other); await page.click(PN + ' [data-pl=next] button'); await page.waitForLoadState('load');
    await page.waitForSelector('[data-pane=list]');
    out.next = { post: log.posts.at(-1), toast: await toast(page) };
    await ctx.close(); }

  /* 서버가 거절하면 그 글이 알림으로 서고 행과 판이 그대로다 */
  { const { ctx, page, log } = await open({ refuse: [P.plain] });
    await panel(page, P.plain); await page.click(PN + ' [data-pl=done] button'); await page.waitForSelector('.nx-toast');
    out.refused = { open: await openId(page), row: await shown(page, P.plain), toast: await toast(page), sel: await sel(page) };
    await ctx.close(); }
  { const { ctx, page, log } = await open({ warn: [P.plain] });
    await panel(page, P.plain); const n = log.posts.length;
    await page.click(PN + ' [data-pl=done] button');
    while (log.posts.length < n + 2) await wait(20);
    await page.waitForLoadState('load');
    out.warned = log.posts.slice(n).map((p) => [p[0], p[1].fmt || '', p[1].end || '']);
    await ctx.close(); }

  /* 30초 갱신으로 행이 빠지면 판이 남고 머리에 「목록에서 빠졌다」 */
  { const { ctx, page, log, S } = await open();
    await panel(page, P.plain); S.gone.add(P.plain); await refreshed(page, log);
    out.left = { open: await openId(page), said: await page.evaluate(() => { const x = document.querySelector('[data-pane=detail] [data-wf-left]');
      return x && x.textContent; }) };
    S.gone.delete(P.plain); await refreshed(page, log);
    out.returned = { open: await openId(page), mark: await page.locator('[data-wf-left]').count(), sel: await sel(page) };
    await ctx.close(); }

  /* 폰 시트 — 고른 보기가 남고, 완료는 되돌리기 알림을 세운다 */
  { const { ctx, page, log, errs } = await open({ phone: 1 });
    const SB = '.sheet.on .sd-body', pop = async (id) => { await page.evaluate((id) => window.esqSwipe.openRow(document.querySelector(`[data-key="issue-${id}"]`)), id);
      await page.waitForSelector(SB); await wait(400); };
    const shut = async () => { await page.click('.sheet.on .sclose'); await wait(500); };
    await pop(P.ask); await page.click(SB + ' .dp-opt >> nth=1'); await shut(); await pop(P.ask);
    out.sheetDec = await page.evaluate((sb) => [...document.querySelectorAll(sb + ' .dp-opt input')].map((i) => i.checked), SB);
    await shut();
    await pop(P.plain); await page.click(`${SB} [data-pl=done], ${SB} :text("완료로 — 이슈를 닫는다")`); await page.waitForSelector('.nx-toast');
    out.sheetDone = { post: log.posts.at(-1), row: await shown(page, P.plain), toast: await toast(page) };
    const n = log.posts.length; await page.click('.nx-toast button');
    while (!(await shown(page, P.plain))) await wait(20);
    out.sheetUndone = log.posts.slice(n);
    out.sheetErrs = errs; await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _sess(conn, iid):
    conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created) VALUES (?,?,?,?)", (iid, "t", f"abcdef{iid:02d}", "2026-10-14T09:00:00"))


@pytest.fixture
def scene(monkeypatch, tmp_path):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    conn = tracker.connect()
    ids = {k: new_issue(conn, k) for k in ("plain", "ask", "other")}
    conn.execute("UPDATE issue SET state='doing' WHERE id IN (?,?)", (ids["plain"], ids["ask"]))
    for k in ("plain", "ask"):
        _sess(conn, ids[k])
    _ask(conn, ids["ask"])
    conn.commit()
    rows = {i: fv._attach_boards(conn, [flow.one(conn, i, now=NOW)])[0] for i in ids.values()}
    conn.close()
    html = {str(i): fv.row_html(r, token="T") for i, r in rows.items()}
    lst = '<div class="wf-list" data-pane="list">' + "".join(html.values()) + "</div>"
    body = re.sub(r'<div class="wf-list lite".*?(?=<aside class="wf-detail")', lambda _m: lst, inline_assets(fv.render_page("T", now=NOW)), count=1, flags=re.S)
    page = body if lst in body else pytest.fail("목록 자리를 못 찾았다")
    (tmp_path / "p.json").write_text(json.dumps({
        **ids, "order": list(ids.values()), "rows": html, "page": page,
        "panels": {str(i): fv.render_panel("T", i, now=NOW)[1] for i in ids.values()}}), encoding="utf-8")
    return ids, tmp_path


@needs_browser
def test_panel_keeps_drafts_and_undoes_what_it_did_in_a_browser(scene):
    ids, tmp = scene
    js = tmp / "s.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    plain, ask, other = ids["plain"], ids["ask"], ids["other"]
    assert got["errs"] == [] and got["sheetErrs"] == []
    # 안 낸 글(판단 40)
    assert got["escClosed"] and got["esc"] == ["쓰던 기록", True] and got["storedLog"] == {"text": "쓰던 기록"}
    assert got["otherClean"] == ["", False] and got["other"] == got["x"] == ["쓰던 기록", True]
    assert got["dec"][1] and sum(got["dec"]) == 1 and got["decGo"] == "고른 대로 답하기"         # decpanel.js 가 되살린 보기를 읽었다
    assert got["filtered"] == [False, "거르기 앞"]
    assert got["went"] == f"/issues/{plain}/talk" and got["back"] == ["들어갔다 와도", True]
    assert got["sent"] == [{"text": "들어갔다 와도"}, [{"opt": "2"}]]
    # 완료(판단 41·42) — 보낸 칸은 끝난 방식과 그릴 때의 상태다
    post = got["done"].pop("post")
    assert post[0] == f"/issues/{plain}/state" and {k: post[1][k] for k in ("state", "end", "was", "fmt", "token")} == {
        "state": "done", "end": "완료", "was": "doing", "fmt": "json", "token": "T"}
    assert got["done"] == {"open": False, "row": False, "toast": [f"#{plain} 완료로 닫았다", True]} and got["doneListed"] is False
    back = got["undone"].pop("post")
    assert [p[0] for p in back] == [f"/issues/{plain}/state"] and back[0][1]["undo"] == "1" and back[0][1]["closed"] == "9"
    assert "resv" not in back[0][1] and back[0][1]["fmt"] == "json"            # 빈 값은 싣지 않는다
    assert got["undone"]["open"] is False and got["undone"]["toast"][1] is False
    # 보관
    assert got["archive"]["post"][0] == f"/issues/{plain}/archive" and got["archive"]["post"][1]["fmt"] == "json"
    assert {k: v for k, v in got["archive"].items() if k != "post"} == {"open": False, "row": False, "toast": [f"#{plain} 보관했다", True]}
    assert [p[0] for p in got["unarchived"]] == [f"/issues/{plain}/unarchive"]
    # 상태 바꾸기 — 판이 남아 다시 받고, 되돌리면 앞 상태로
    assert {k: got["state"]["post"][1][k] for k in ("state", "was", "undo_any", "fmt")} == {
        "state": "hold", "was": "doing", "undo_any": "1", "fmt": "json"}
    assert {k: v for k, v in got["state"].items() if k != "post"} == {"open": str(plain), "sel": [f"issue-{plain}"], "toast": [f"#{plain} 바꿨다", True]}
    assert got["stateBack"][0] == f"/issues/{plain}/state" and {k: got["stateBack"][1][k] for k in ("state", "was", "exact")} == {
        "state": "doing", "was": "hold", "exact": "1"}
    # 고정 — 차례를 주고받는 길로, 판이 고정 구획 맨 앞으로 간 행을 따라간다. 해제의 되돌리기는 차례를 싣는다
    assert got["pin"]["post"] == [f"/issues/{plain}/talk/pin", {"token": "T", "back": "flow", "on": "1", "fmt": "json"}]
    assert {k: v for k, v in got["pin"].items() if k != "post"} == {"open": str(plain), "sel": [f"issue-{plain}"], "first": f"issue-{plain}",
                                                                   "toast": [f"#{plain} 고정했다", True]}
    assert got["unpin"]["post"] == [f"/issues/{plain}/talk/pin", {"token": "T", "on": "0", "fmt": "json"}]
    assert got["unpin"] == {**got["unpin"], "open": str(plain), "sel": [f"issue-{plain}"], "first": f"issue-{plain}"}
    # 다음으로
    assert got["next"]["post"][0] == f"/issues/{other}/next" and "fmt" not in got["next"]["post"][1] and got["next"]["toast"] is None
    assert got["stateBackToast"] == [f"#{plain} 바꿨다", False]           # 서버가 되돌릴 칸을 안 주면 알림만 선다
    # 거절 — 닫기 전 경고는 같은 폼을 보통으로 내어 화면을 거친다
    assert got["warned"] == [[f"/issues/{plain}/state", "json", "완료"], [f"/issues/{plain}/state", "", "완료"]]     # 끝난 방식을 그대로 싣는다(이슈 #20619)
    assert got["refused"] == {"open": str(plain), "row": True, "sel": [f"issue-{plain}"],
                              "toast": [f"#{plain} 그새 바뀌었다 — 지금은 「보류」다. 아무것도 바꾸지 않았다.", False]}
    # 30초 갱신으로 빠진 행
    assert got["left"] == {"open": str(plain), "said": "목록에서 빠졌다"}
    assert got["returned"] == {"open": str(plain), "mark": 0, "sel": [f"issue-{plain}"]}
    # 폰 시트
    assert got["sheetDec"][1] and sum(got["sheetDec"]) == 1
    assert got["sheetDone"]["post"][0] == f"/issues/{plain}/state" and got["sheetDone"]["post"][1]["end"] == "완료"
    assert {k: v for k, v in got["sheetDone"].items() if k != "post"} == {"row": False, "toast": [f"#{plain} 완료로 닫았다", True]}
    assert [p[0] for p in got["sheetUndone"]] == [f"/issues/{plain}/state"]
    assert ask
