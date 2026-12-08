"""고정 구획 정렬 손잡이(이슈 #20011, `web/pinsort.js`)를 실제 브라우저에서 — 폰 터치로 손잡이를 끌면 `/issues/pin-order` 로
새 차례가 가고, 손잡이를 잡고 가만히 있어도 길게 누르기 시트가 안 열리며, 데스크톱 마우스 끌기도 같다. Playwright·node 가
없으면 건너뛴다(test_decpanel_js.py 와 같은 길)."""
import json
import os
import subprocess

import pytest
from helpers import inline_assets, new_issue

import flow_view as fv
import tracker
from test_decpanel_js import PW, needs_browser
from test_flow_page import NOW

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(f){ for (let i = 0; i < 80 && !(await f()); i++) await wait(50); }
async function open(opts){
  const ctx = await b.newContext(opts);
  const log = { posts: [] };
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (u.pathname === '/webpush/seen') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}' });   /* 본 때 알림(#20072) — 끌기 저장이 아니다 */
    if (req.method() === 'POST') { log.posts.push({ path: u.pathname, body: req.postData() || '' });
      return route.fulfill({ status: 200, contentType: 'text/plain', body: 'ok' }); }
    const body = u.pathname === '/issues' ? P.page : u.pathname === '/issues/flow' ? P.list : `<p>쪽 ${u.pathname}</p>`;
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
  });
  const page = await ctx.newPage();
  page.on('dialog', (d) => { out.dialog = d.message(); d.dismiss(); });
  await page.goto(ORIGIN + '/issues');
  return { ctx, page, log };
}
const hdl = (iid) => `[data-pinsort] [data-pin-iid="${iid}"] > .drag-h`;
async function centre(page, sel){ await page.locator(sel).scrollIntoViewIfNeeded();
  const r = await page.locator(sel).boundingBox(); return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }; }
const order = (page) => page.evaluate(() => [...document.querySelectorAll('[data-pinsort] [data-pin-iid]')]
  .map((r) => r.getAttribute('data-pin-iid')).join(','));
const sheetOn = (page) => page.evaluate(() => { const s = document.querySelector('.sheet'); return !!s && s.classList.contains('on'); });
try {
  const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
  /* 폰 — 마지막 행 손잡이를 첫 행 위로 끈다 */
  { const { ctx, page, log } = await open(PHONE);
    const cdp = await ctx.newCDPSession(page);
    out.before = await order(page);
    const from = await centre(page, hdl(P.last)), to = await centre(page, hdl(P.first));
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: from.x, y: from.y, id: 1 }] });
    for (let i = 1; i <= 8; i++) {
      const y = Math.round(from.y + (to.y - 20 - from.y) * i / 8);
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: from.x, y, id: 1 }] });
      await wait(30);
    }
    out.dragging = await page.evaluate(() => !!document.querySelector('[data-pinsort].dnd'));
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await until(() => log.posts.length >= 1);
    await until(() => page.evaluate(() => !document.querySelector('[data-pinsort].dnd')));   /* 저장 응답 뒤에 dnd 를 뗀다 */
    out.phone = { order: await order(page), posts: log.posts, sheet: await sheetOn(page),
                  dnd: await page.evaluate(() => !!document.querySelector('[data-pinsort].dnd')) };
    /* 손잡이를 잡고 가만히 — 길게 누르기 시트가 안 열리고 아무것도 안 보낸다 */
    const at = await centre(page, hdl(P.first));
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: at.x, y: at.y, id: 1 }] });
    await wait(900);
    out.holdSheet = await sheetOn(page);
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await wait(200);
    out.holdPosts = log.posts.length;
    /* 끄는 도중 취소(touchCancel → pointercancel) — 보내지 않고 원래 자리 */
    const before2 = await order(page);
    const a = await centre(page, hdl(P.first)), z = await centre(page, hdl(P.last));
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: a.x, y: a.y, id: 1 }] });
    for (let i = 1; i <= 6; i++) {
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: a.x, y: Math.round(a.y + (z.y + 20 - a.y) * i / 6), id: 1 }] });
      await wait(30);
    }
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchCancel', touchPoints: [] });
    await wait(200);
    out.cancel = { same: (await order(page)) === before2, posts: log.posts.length };
    await ctx.close(); }
  /* 데스크톱 마우스 — 첫 행을 끝으로 */
  { const { ctx, page, log } = await open({ viewport: { width: 1280, height: 900 } });
    const from = await centre(page, hdl(P.first)), to = await centre(page, hdl(P.last));
    await page.mouse.move(from.x, from.y); await page.mouse.down();
    await page.mouse.move(from.x, to.y + 20, { steps: 8 }); await page.mouse.up();
    await until(() => log.posts.length >= 1);
    out.desk = { order: await order(page), posts: log.posts, path: new URL(page.url()).pathname };
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture
def _no_sessions(monkeypatch):
    import sessionlist as sl
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


@needs_browser
def test_drag_handle_saves_new_pin_order_in_a_browser(_no_sessions, tmp_path):
    conn = tracker.connect()
    try:
        ids = [new_issue(conn, t) for t in ("첫 고정", "둘째 고정", "셋째 고정")]
        for i in ids:
            tracker.set_pinned(conn, i, 1)
        new_issue(conn, "고정 아님")
    finally:
        conn.close()
    page = inline_assets(fv.render_page("TOK", now=NOW))
    assert "window._pinsort" in page
    lst = fv.render_list_fragment("TOK", now=NOW)
    first, mid, last = ids
    (tmp_path / "p.json").write_text(json.dumps({"page": page, "list": lst, "first": first, "last": last}),
                                     encoding="utf-8")
    js = tmp_path / "pin.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["before"] == f"{first},{mid},{last}"
    assert got["dragging"] is True
    ph = got["phone"]
    assert ph["order"] == f"{last},{first},{mid}" and not ph["sheet"] and not ph["dnd"]
    assert [x["path"] for x in ph["posts"]] == ["/issues/pin-order"]
    assert ph["posts"][0]["body"] == f"token=TOK&ids={last}%2C{first}%2C{mid}"
    assert got["holdSheet"] is False and got["holdPosts"] == 1          # 손잡이 길게 누르기 — 시트·저장 없음
    assert got["cancel"] == {"same": True, "posts": 1}                  # 취소는 저장이 아니다
    d = got["desk"]
    assert d["order"] == f"{mid},{last},{first}" and d["path"] == "/issues"
    assert [x["body"] for x in d["posts"]] == [f"token=TOK&ids={mid}%2C{last}%2C{first}"]
    assert "dialog" not in got
