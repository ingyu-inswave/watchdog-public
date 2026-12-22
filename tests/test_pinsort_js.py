"""고정 구획 정렬 손잡이(이슈 #20011, `web/pinsort.js`)를 실제 브라우저에서 — 폰 터치로 손잡이를 끌면 `/issues/pin-order` 로
새 차례가 가고, 손잡이를 잡고 가만히 있어도 길게 누르기 시트가 안 열리며, 데스크톱 마우스 끌기도 같다. Playwright·node 가
없으면 건너뛴다(test_decpanel_js.py 와 같은 길)."""
import itertools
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
  const log = { posts: [], active: 0, maxActive: 0, delay: 0, fail: false, dialogs: 0, server: P.order0, gets: 0, flowDelay: 0 };
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (u.pathname === '/webpush/seen') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}' });   /* 본 때 알림(#20072) — 끌기 저장이 아니다 */
    if (req.method() === 'POST') { log.posts.push({ path: u.pathname, body: req.postData() || '' });
      log.active++; log.maxActive = Math.max(log.maxActive, log.active);
      if (log.delay) await wait(log.delay);                   /* 응답을 늦춰 요청이 겹칠 틈을 만든다 */
      if (log.server && !log.fail) log.server = decodeURIComponent((req.postData() || '').split('ids=')[1] || '');
      log.active--;
      return route.fulfill({ status: log.fail ? 500 : 200, contentType: 'text/plain', body: log.fail ? 'err' : 'ok' }); }
    if (u.pathname === '/issues/flow' && log.server) {        /* 서버 본뜨기 — 닿은 때 저장된 차례의 조각을 늦게 돌려준다 */
      const snap = P.lists[log.server]; log.gets++;
      await wait(log.flowDelay);
      return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: snap });
    }
    const body = u.pathname === '/issues' ? P.page : u.pathname === '/issues/flow' ? P.list : `<p>쪽 ${u.pathname}</p>`;
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
  });
  const page = await ctx.newPage();
  page.on('dialog', (d) => { out.dialog = d.message(); log.dialogs++; d.dismiss(); });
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
  /* 키보드 — `_pinsort.move`(위·끝)와 Alt+↑↓ 키 길(이슈 #20361 작업 8) */
  { const { ctx, page, log } = await open({ viewport: { width: 1280, height: 900 } });
    const mv = (iid, dir) => page.evaluate(([i, d]) => window._pinsort.move(document.querySelector(`[data-pinsort] [data-pin-iid="${i}"]`), d), [iid, dir]);
    const rest = () => page.evaluate(() => [...document.querySelectorAll('[data-title]')].filter((r) => !r.closest('[data-pinsort]'))
      .map((r) => r.getAttribute('data-key')).join(','));
    const focusedPin = () => page.evaluate(() => { const a = document.activeElement, r = a && a.closest && a.closest('[data-pinsort] [data-pin-iid]');
      return r ? r.getAttribute('data-pin-iid') : null; });
    const ids = () => log.posts.map((x) => decodeURIComponent(x.body.split('ids=')[1]));
    const k = out.keys = {};
    const rest0 = await rest();
    await mv(P.mid, 'up'); await until(() => log.posts.length >= 1);
    k.up = [await order(page), ids()];
    await mv(P.mid, 'up'); await wait(300);                              /* 이미 맨 위 — 아무 일 없다 */
    k.edge = [await order(page), log.posts.length];
    await mv(P.mid, 'bottom'); await until(() => log.posts.length >= 2);
    k.bottom = [await order(page), ids()];
    await page.locator(`[data-pinsort] [data-pin-iid="${P.first}"] [data-nav-main]`).focus();
    await page.keyboard.press('Alt+ArrowDown'); await until(() => log.posts.length >= 3);
    k.altDown = [await order(page), log.posts.length, await focusedPin()];
    await page.keyboard.press('Alt+Shift+ArrowUp'); await until(() => log.posts.length >= 4);
    k.altTop = [await order(page), log.posts.length, await focusedPin()];
    await page.keyboard.press('Alt+ArrowUp'); await wait(300);            /* 맨 위에서 더 위로 — 아무 일 없다 */
    k.altEdge = [await order(page), log.posts.length];
    await until(() => page.evaluate(() => !document.querySelector('[data-pinsort].dnd')));
    k.dnd = await page.evaluate(() => !!document.querySelector('[data-pinsort].dnd'));
    k.restSame = (await rest()) === rest0;
    await ctx.close(); }
  /* 키 반복 — 늦은 응답 사이에 연달아 옮겨도 저장은 겹치지 않고 마지막 요청이 화면의 최종 차례다(이슈 #20361 고침 1) */
  { const { ctx, page, log } = await open({ viewport: { width: 1280, height: 900 } });
    log.delay = 200;
    await page.evaluate(([f, m, l]) => { const mv = (i, d) => window._pinsort.move(document.querySelector(`[data-pinsort] [data-pin-iid="${i}"]`), d);
      mv(l, 'up'); mv(l, 'top'); mv(f, 'bottom'); }, [P.first, P.mid, P.last]);
    const screen = await order(page);
    await until(() => log.posts.length >= 2);
    await until(() => page.evaluate(() => !document.querySelector('[data-pinsort].dnd')));
    await wait(300);
    out.burst = { screen, posts: log.posts.map((x) => decodeURIComponent(x.body.split('ids=')[1])), maxActive: log.maxActive,
                  dnd: await page.evaluate(() => !!document.querySelector('[data-pinsort].dnd')) };
    await ctx.close(); }
  /* 늦은 목록 받기 — 첫 저장 뒤·둘째 이동 전에 떠난 받기(그때 서버는 중간 차례)가 둘째 저장이 끝난 뒤 닿아도 화면을 중간 차례로 덮지
     않는다(이슈 #20361 라이브 하네스가 잰 Alt+↑ 뒤 이어 친 Alt+Shift+↓) */
  { const { ctx, page, log } = await open({ viewport: { width: 1280, height: 900 } });
    log.delay = 80; log.flowDelay = 500;
    const mv = (i, d) => page.evaluate(([i, d]) => window._pinsort.move(document.querySelector(`[data-pinsort] [data-pin-iid="${i}"]`), d), [i, d]);
    await mv(P.mid, 'up');
    await until(() => page.evaluate(() => !document.querySelector('[data-pinsort].dnd')));
    page.evaluate(() => { window._wfRefresh(); });           /* 30초 조각처럼 저장 사이에 떠난 받기 — 서버는 중간 차례 */
    await wait(60);
    await mv(P.mid, 'bottom');
    const screen = await order(page);
    await until(() => page.evaluate(() => !document.querySelector('[data-pinsort].dnd')));
    await wait(1400);                                        /* 늦은 받기·저장 뒤 받기가 다 닿는다 */
    out.late = { screen, after: await order(page), server: log.server, gets: log.gets };
    await ctx.close(); }
  /* 막는 이슈 밑 줄(`[data-under]`, 이슈 #20619) — 고정 행 사이에 낀 줄은 제 위 행과 한 덩이로 움직인다. 키와 끌기 둘 다, 보내는 차례는 고정 번호만 */
  { const { ctx, page, log } = await open({ viewport: { width: 1280, height: 900 } });
    log.server = null;                                       /* 저장 뒤 받기가 끼운 줄을 지우지 않게 */
    await page.evaluate(([f]) => { window._wfRefreshSoft = null; const r = document.querySelector(`[data-pinsort] [data-pin-iid="${f}"]`);
      let at = r.nextElementSibling; while (at && at.hasAttribute('data-rel-of')) at = at.nextElementSibling;
      for (const k of ['u1', 'u2']) { const u = document.createElement('div'); u.className = 'wf-row kid wf-under'; u.setAttribute('data-under', ''); u.setAttribute('data-key', k);
        u.style.height = '32px'; r.parentNode.insertBefore(u, at); } }, [P.first]);
    const seq = () => page.evaluate(() => [...document.querySelectorAll('[data-pinsort] > :not([data-rel-of])')].map((r) => r.getAttribute('data-pin-iid') || r.getAttribute('data-key')).join(','));
    const mv = (i, d) => page.evaluate(([i, d]) => window._pinsort.move(document.querySelector(`[data-pinsort] [data-pin-iid="${i}"]`), d), [i, d]);
    const idle = () => until(() => page.evaluate(() => !document.querySelector('[data-pinsort].dnd')));
    out.under = { before: await seq() };
    await mv(P.first, 'down'); await idle(); out.under.down = await seq();
    await mv(P.last, 'up'); await idle(); out.under.over = await seq();
    await page.locator(`[data-pinsort] [data-pin-iid="${P.first}"]`).hover();
    const h = await page.locator(hdl(P.first)).boundingBox(), top = await page.locator(`[data-pinsort] [data-pin-iid="${P.mid}"]`).boundingBox();
    await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2); await page.mouse.down();
    await page.mouse.move(h.x + h.width / 2, top.y + 4, { steps: 6 }); await page.mouse.up(); await idle();
    out.under.drag = await seq(); out.under.last = decodeURIComponent(log.posts[log.posts.length - 1].body.split('ids=')[1]);
    await ctx.close(); }
  /* 저장 실패 — 줄 선 요청까지 한 번만 알리고 새로고침한다 */
  { const { ctx, page, log } = await open({ viewport: { width: 1280, height: 900 } });
    log.delay = 200; log.fail = true;
    await page.evaluate(([f, m, l]) => { const mv = (i, d) => window._pinsort.move(document.querySelector(`[data-pinsort] [data-pin-iid="${i}"]`), d);
      mv(l, 'up'); mv(l, 'top'); mv(f, 'bottom'); }, [P.first, P.mid, P.last]);
    await until(() => log.dialogs >= 1);
    await wait(600);
    out.failBurst = { dialogs: log.dialogs, posts: log.posts.length };
    delete out.dialog;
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
    lists = {}                                                   # 서버 본뜨기 — 저장된 차례마다 그 차례의 조각
    conn = tracker.connect()
    try:
        for perm in itertools.permutations(ids):
            assert tracker.pin_order(conn, list(perm))
            lists[",".join(map(str, perm))] = fv.render_list_fragment("TOK", now=NOW)
        assert tracker.pin_order(conn, ids)
    finally:
        conn.close()
    (tmp_path / "p.json").write_text(json.dumps({"page": page, "list": lst, "first": first, "mid": mid, "last": last,
                                                 "lists": lists, "order0": f"{first},{mid},{last}"}),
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
    # 키보드 길 — 순서 바뀐 때만 저장하고 끝에서는 아무 일 없다, 묶음 밖 행은 그대로, 초점은 옮긴 행에 남는다
    k = got["keys"]
    assert k["up"] == [f"{mid},{first},{last}", [f"{mid},{first},{last}"]]
    assert k["edge"] == [f"{mid},{first},{last}", 1]
    assert k["bottom"] == [f"{first},{last},{mid}", [f"{mid},{first},{last}", f"{first},{last},{mid}"]]
    assert k["altDown"] == [f"{last},{first},{mid}", 3, str(first)]
    assert k["altTop"] == [f"{first},{last},{mid}", 4, str(first)]
    assert k["altEdge"] == [f"{first},{last},{mid}", 4]
    assert k["dnd"] is False and k["restSame"] is True

    # 키 반복 — 저장은 한 번에 하나(겹침 0), 앞 차례들은 건너뛰고 마지막 요청이 화면의 최종 차례
    bst = got["burst"]
    assert bst["screen"] == f"{last},{mid},{first}" and bst["maxActive"] == 1 and bst["dnd"] is False
    assert len(bst["posts"]) == 2 and bst["posts"][-1] == bst["screen"]
    assert bst["posts"][0] == f"{first},{last},{mid}"                   # 첫 요청은 첫 이동 직후 차례
    u = got["under"]                                                     # 밑 줄은 늘 제 위 행 바로 뒤다
    assert u["before"] == f"{first},u1,u2,{mid},{last}" and u["down"] == f"{mid},{first},u1,u2,{last}"
    assert u["over"] == f"{mid},{last},{first},u1,u2" and u["drag"] == f"{first},u1,u2,{mid},{last}" and u["last"] == f"{first},{mid},{last}"
    # 늦은 받기 — 저장 사이에 떠나 둘째 저장 뒤 닿은 중간 차례 조각이 화면을 덮지 않는다, 화면·서버 차례가 같다
    lt = got["late"]
    assert lt["screen"] == f"{first},{last},{mid}" and lt["server"] == lt["screen"]
    assert lt["after"] == lt["screen"] and lt["gets"] >= 2
    # 저장 실패 — 알림 한 번, 줄 선 요청은 안 나간다
    assert got["failBurst"] == {"dialogs": 1, "posts": 1}
