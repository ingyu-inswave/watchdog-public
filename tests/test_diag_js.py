"""web/diag.js — 닫기와 취소, 다시 받아도 남는 편 상태와 고른 값(이슈 #20018 판 3). 서버가 그린 머리 줄을 진짜 브라우저에 싣고 답만 흉내 낸다.

브라우저 장면은 Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길)."""
import json
import subprocess

import next_view as nv
import tracker
import ui
from test_decpanel_js import PW, needs_browser
from test_diag_view import snap  # noqa: F401
from test_diagnose import _issue, _merge, _pans, _quiet  # noqa: F401
from test_next_view import conn  # noqa: F401

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const out = {};
async function open(first, o = {}) {
  const ctx = await b.newContext({ viewport: { width: o.w || 1280, height: 900 } });
  const page = await ctx.newPage();
  const s = { posts: [], gets: 0, navs: [], line: o.line, answer: o.answer || [] };
  await ctx.route('**/*', async (route) => {
    const r = route.request(), u = new URL(r.url());
    if (r.method() === 'POST') {
      const f = Object.fromEntries(new URLSearchParams(r.postData() || ''));
      s.posts.push(f);
      if (!f.fmt) { s.navs.push(u.pathname); return route.fulfill({ status: 200, contentType: 'text/html', body: '<meta charset=utf-8>경고 화면' }); }
      const a = s.answer.shift();
      return route.fulfill({ status: a.status || 200, contentType: 'text/html', body: JSON.stringify(a.body) });
    }
    if (u.pathname.endsWith('/todoline')) { s.gets++; return route.fulfill({ status: 200, contentType: 'text/html', body: s.line() }); }
    return route.fulfill({ status: 200, contentType: 'text/html', body:
      `<!doctype html><meta charset=utf-8><style>${A.css}</style><div class="card id-head">${first}</div><script>${A.js}</script>` });
  });
  await page.goto('http://t/issues/1');
  return { ctx, page, s };
}
const st = (page) => page.evaluate(() => { const l = document.getElementById('launch'), q = (x) => l.querySelector(x), t = (e) => e ? e.textContent : null;
  return { first: t(q('.dg-f')), open: q('.dg-d').open, lab: t(q('[data-dg-lab]')), dis: q('[data-dg-go]') ? q('[data-dg-go]').disabled : null,
    to: t(q('[data-dg-to]')), pick: (q('input[name=end]:checked') || {}).value || '', note: t(q('.dg-note .t')), bad: !!q('.dg-note.bad'),
    undo: !!q('[data-dg-undo]'), hold: !!document.querySelector('[data-fresh-hold]'), hint: q('.dg-hint') ? !q('.dg-hint').hidden : null }; });
const again = (page) => page.evaluate(() => window.wdDiag.again(document.getElementById('launch').dataset.dg));
const undo = { undo: '1', state: 'doing', tags: 'hold:no-launch', rank: '', closed: '77' };

/* 닫기 → 취소 */
{ const x = await open(A.close, { line: () => A.done, answer: [{ body: { ok: true, said: '절단으로 닫았다', undo } },
                                                                { body: { ok: true, said: '닫기를 취소했다 — 진행으로 돌아갔다', undo: null } }] });
  out.start = await st(x.page);
  await x.page.click('input[value=절단]');
  out.picked = await st(x.page);
  await x.page.click('[data-dg-go]'); await x.page.waitForSelector('[data-dg-undo]');
  await x.page.waitForFunction(() => /끝났다/.test(document.querySelector('.dg-f').textContent));
  out.closed = await st(x.page);
  out.focusUndo = await x.page.evaluate(() => document.activeElement.hasAttribute('data-dg-undo'));
  x.s.line = () => A.close;
  await x.page.click('[data-dg-undo]'); await x.page.waitForSelector('[data-dg-go]');
  await x.page.waitForFunction(() => !document.querySelector('[data-dg-go]').disabled);
  out.undone = await st(x.page); out.posts = x.s.posts; await x.ctx.close(); }
/* 닫기에 두 번 치거나 길게 누른 Enter 는 방금 닫은 것을 풀지 않는다. 1초 뒤의 Enter 는 취소다 */
{ out.enter = {};
  for (const [k, hit] of [['twice', async (p) => { await p.keyboard.press('Enter'); await p.waitForSelector('[data-dg-undo]'); await p.waitForTimeout(80); await p.keyboard.press('Enter'); }],
                          ['held', async (p) => { for (let i = 0; i < 45; i++) { await p.keyboard.down('Enter'); await p.waitForTimeout(30); } await p.keyboard.up('Enter'); }]]) {
    const x = await open(A.close, { line: () => A.done, answer: [{ body: { ok: true, said: '완료로 닫았다', undo } }, { body: { ok: true, said: '닫기를 취소했다', undo: null } }] });
    await x.page.focus('[data-dg-go]'); await hit(x.page); await x.page.waitForTimeout(150);
    const n = x.s.posts.length; await x.page.waitForTimeout(1000); await x.page.focus('[data-dg-undo]'); await x.page.keyboard.press('Enter'); await x.page.waitForTimeout(150);
    out.enter[k] = [n, x.s.posts.length]; await x.ctx.close(); } }
/* 닫은 뒤 받던 조각이 취소한 뒤의 조각보다 늦게 와도 덮지 않는다 */
{ const x = await open(A.close, { line: () => A.close });
  let slow = true;
  await x.ctx.route('**/todoline*', async (route) => { const late = slow; slow = false;
    if (late) await new Promise((ok) => setTimeout(ok, 600));
    return route.fulfill({ status: 200, contentType: 'text/html', body: late ? A.done : A.close }); });
  await x.page.evaluate(() => { const n = document.getElementById('launch').dataset.dg; window.wdDiag.again(n); return window.wdDiag.again(n); });
  await x.page.waitForTimeout(800); out.late = (await st(x.page)).first; await x.ctx.close(); }
/* 그새 바뀐 상태 */
{ const x = await open(A.close, { line: () => A.held, answer: [{ status: 409, body: { ok: false, said: '그새 바뀌었다 — 지금은 「보류」다' } }] });
  await x.page.click('[data-dg-go]'); await x.page.waitForSelector('.dg-note.bad');
  await x.page.waitForFunction(() => /보류/.test(document.querySelector('.dg-f').textContent));
  out.stale = await st(x.page); await x.ctx.close(); }
/* 판 밖 등록 경고 — 폼을 보통으로 보낸다 */
{ const x = await open(A.close, { line: () => A.close, answer: [{ body: { ok: false, page: true } }] });
  await x.page.click('[data-dg-go]'); await x.page.waitForFunction(() => /경고 화면/.test(document.body.textContent));
  out.page = x.s.posts.map((p) => ('fmt' in p ? 'json' : 'form') + ' ' + p.end); await x.ctx.close(); }
/* 머지 뒤 안 닫힘 — 고르기 전 잠김, 조각이 바뀌어도 고른 값과 접은 것이 남는다 */
{ const x = await open(A.merged, { line: () => A.merged });
  out.locked = await st(x.page);
  await x.page.click('input[value=인계]'); await again(x.page); await again(x.page);
  out.kept = await st(x.page); out.focusKept = await x.page.evaluate(() => document.activeElement.value);
  await x.page.click('summary.dg-t'); await again(x.page); out.folded = (await st(x.page)).open;
  await x.page.reload(); out.foldedReload = (await st(x.page)).open;
  /* 갈래가 바뀌면 새로 어긋난 것이라 다시 편다 */
  x.s.line = () => A.close; await again(x.page); out.otherKind = (await st(x.page)).open;
  await x.ctx.close(); }
/* 폰 — 고치는 자리가 결론과 근거 사이에 서고 가로로 넘치지 않는다 */
{ const x = await open(A.merged, { line: () => A.merged, w: 390 });
  out.phone = await x.page.evaluate(() => { const y = (q) => document.querySelector(q).getBoundingClientRect().top;
    return { order: y('.dg-t') < y('.dg-close') && y('.dg-close') < y('.go') && y('.go') < y('.dg-ev'),
             wide: document.documentElement.scrollWidth - innerWidth }; });
  await x.ctx.close(); }
{ const x = await open(A.done, { line: () => A.done });
  out.doneHeight = await x.page.evaluate(() => document.getElementById('launch').offsetHeight); await x.ctx.close(); }
console.log(JSON.stringify(out));
await b.close();
"""


@needs_browser
def test_close_undo_and_kept_state_in_a_real_browser(conn, tmp_path):  # noqa: F811
    def line(iid):
        return nv.render_head_for(conn, iid, token="T", registry=((), ""))[0]

    a = _issue(conn, state="doing", body=_pans("끝남 08ee24e271"), rounds=1)
    m = _issue(conn, state="doing", rounds=1, age_h=30)
    _merge(conn, m, "merged", age_h=20)
    args = {"css": ui.CSS, "js": ui.DIAG_JS, "close": line(a), "merged": line(m).replace(f'data-dg="{m}"', f'data-dg="{a}"').replace(
        f'data-dg-go="{m}"', f'data-dg-go="{a}"').replace(f'data-dg-hint="{m}"', f'data-dg-hint="{a}"')}
    tracker.update(conn, a, state="hold")
    args["held"] = line(a)
    tracker.update(conn, a, state="done", end_kind="절단")
    args["done"] = line(a)
    (tmp_path / "p.json").write_text(json.dumps(args), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["start"]["open"] and got["start"]["lab"] == "완료로 닫기" and not got["start"]["dis"]
    assert (got["picked"]["lab"], got["picked"]["to"]) == ("절단으로 닫기", "닫힘(절단)")
    assert got["closed"]["note"] == "절단으로 닫았다" and got["closed"]["undo"] and got["closed"]["hold"] and not got["closed"]["bad"]
    assert got["focusUndo"] is True
    assert got["undone"]["note"].startswith("닫기를 취소했다") and not got["undone"]["undo"] and not got["undone"]["hold"]
    close, undo = got["posts"]
    assert close == {"token": "T", "state": "done", "was": "doing", "back": "/issues", "end": "절단", "fmt": "json"}
    assert undo == {"undo": "1", "state": "doing", "tags": "hold:no-launch", "rank": "", "closed": "77", "token": "T", "fmt": "json"}
    assert got["enter"] == {"twice": [1, 2], "held": [1, 2]} and got["late"] == got["start"]["first"]
    assert got["stale"]["bad"] and "그새 바뀌었다" in got["stale"]["note"] and got["stale"]["hold"]
    assert got["page"] == ["json 완료", "form 완료"]
    assert got["locked"]["dis"] and got["locked"]["hint"] and got["locked"]["lab"] == "닫기"
    assert got["kept"]["pick"] == "인계" and not got["kept"]["dis"] and got["kept"]["lab"] == "인계로 닫기" and not got["kept"]["hint"]
    assert got["focusKept"] == "인계" and got["folded"] is False and got["foldedReload"] is False and got["otherKind"] is True
    assert got["phone"] == {"order": True, "wide": 0} and got["doneHeight"] == 48
