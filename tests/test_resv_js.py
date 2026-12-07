"""web/resv.js — 예약 창의 열고 닫기, 고른 것을 따라 바뀌는 글과 잠긴 단추, 보내기와 거절(이슈 #20018 판 4). 서버가 그린 머리 줄과 창을 진짜
브라우저에 싣고 답만 흉내 낸다. Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길)."""
import json
import subprocess

import diagnose
import next_view as nv
import ui
from test_decpanel_js import PW, needs_browser
from test_diag_view import snap  # noqa: F401
from test_diagnose import NOW, _day, _issue, _pans, _quiet, _until  # noqa: F401
from test_next_view import conn  # noqa: F401
from test_resv_view import _win

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const out = {};
async function open(first, o = {}) {
  const ctx = await b.newContext({ viewport: { width: o.w || 1280, height: 844 }, hasTouch: !!o.w, isMobile: !!o.w });
  const page = await ctx.newPage();
  const s = { posts: [], gets: [], win: o.win, answer: o.answer || [], hold: 0 };
  await ctx.route('**/*', async (route) => {
    const r = route.request(), u = new URL(r.url());
    if (r.method() === 'POST') {
      s.posts.push(Object.fromEntries(new URLSearchParams(r.postData() || '')));
      if (s.hold) await new Promise((ok) => setTimeout(ok, s.hold));
      const a = s.answer.shift();
      return a ? route.fulfill({ status: a.status || 200, contentType: 'text/html', body: JSON.stringify(a.body) }) : route.abort();
    }
    s.gets.push(u.pathname + u.search);
    if (u.searchParams.get('frag') === '1') return route.fulfill({ status: 200, contentType: 'text/html', body: s.win });
    if (u.pathname.endsWith('/todoline')) return route.fulfill({ status: 200, contentType: 'text/html', body: first });
    return route.fulfill({ status: 200, contentType: 'text/html', body:
      `<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><style>${A.css}</style><div class="card id-head">${first}</div>${o.more || ''}<script>${o.js || A.diag + '</script><script>' + A.js}</script>` });
  });
  await page.goto('http://t/issues'); await page.goto('http://t/issues/1');
  return { ctx, page, s };
}
const st = (p) => p.evaluate(() => { const d = document.querySelector('dialog.rsv'), q = (x) => d && d.querySelector(x), t = (x) => { const e = q(x); return e ? e.textContent.replace(/arrow_right_alt/g, '→').trim() : null; };
  return { open: !!(d && d.open), lab: t('[data-rs-lab]'), dis: q('[data-rs-go]') ? q('[data-rs-go]').disabled : null, to: t('[data-rs-to]'), cond: t('[data-rs-cond]'), day: t('[data-rs-day]'),
    err: t('.rsv-err .t'), state: !!(history.state && history.state.rsv), path: location.pathname }; });
const go = async (p, i = 0) => { await p.locator('a[data-resv]').nth(i).click(); await p.waitForSelector('dialog.rsv .rsv-h h2'); await p.waitForTimeout(350); };
const focus = (p) => p.evaluate(() => { const a = document.activeElement; return a.name ? a.name + '=' + a.value : a.textContent.trim().replace(/^\w+ /, ''); });
const shut = (p) => p.waitForFunction(() => !document.querySelector('dialog.rsv').open);

/* 걸기 — 고른 것을 따라 단추와 표가 바뀐다. 지난 날과 빈 날은 잠긴다 */
{ const x = await open(A.plain, { win: A.book, answer: [{ body: { ok: true, said: '예약했다' } }] }), p = x.page; await go(p);
  out.book = [await st(p)]; out.focusIn = await focus(p); out.src = x.s.gets.filter((u) => /frag/.test(u));
  await p.click('label:has-text("한 주 뒤")'); out.book.push(await st(p));
  await p.click('label:has-text("날짜 고르기")');
  await p.fill('input[name=day]', A.week); out.book.push(await st(p)); await p.fill('input[name=day]', A.past); out.book.push(await st(p));
  await p.fill('input[name=day]', A.week); await p.fill('textarea', 'x'); x.s.hold = 150;
  await p.evaluate(() => { const f = document.querySelector('form[data-rs-do=book]'); f.requestSubmit(); f.requestSubmit(); });      /* 두 번 눌러도 한 번 */
  await shut(p); await p.waitForTimeout(100); out.sent = { focus: await p.evaluate(() => !!document.activeElement.closest('[data-dg]')), posts: x.s.posts, st: await st(p), note: await p.locator('.dg-note .t').textContent() }; await x.ctx.close(); }
/* 변경 — 하나라도 바뀌어야 눌린다 */
{ const x = await open(A.resv, { win: A.edit }), p = x.page; await go(p); out.edit = [await st(p)];
  await p.fill('textarea', '다른 글'); out.edit.push(await st(p)); await p.fill('textarea', ' 이레  지켜보기 '); out.edit.push(await st(p));
  await p.click('label:has-text("4주 뒤")'); out.edit.push(await st(p)); await x.ctx.close(); }
/* 닫기 네 길 — 창만 닫히고 초점이 누른 단추로 돌아온다 */
{ out.close = {};
  for (const [k, f] of [['esc', (p) => p.keyboard.press('Escape')], ['outside', (p) => p.mouse.click(40, 400)], ['x', (p) => p.click('[data-rs-x]')], ['back', (p) => p.evaluate(() => history.back())]]) {
    const x = await open(A.resv, { win: A.edit }), p = x.page; await go(p); await f(p); await shut(p); await p.waitForTimeout(80);
    const a = await st(p), w = await focus(p); await p.evaluate(() => history.back()); await p.waitForTimeout(200);      /* 쌓은 칸이 안 남아 한 번에 앞 화면이다 */
    out.close[k] = [a.open, a.state, a.path, w, (await p.evaluate(() => location.pathname))]; await x.ctx.close(); } }
/* 거절은 창 안에 — 고른 것은 그대로이고 다시 열면 지금 값이다 */
{ const x = await open(A.resv, { win: A.edit, answer: [{ status: 409, body: { ok: false, said: '그새 바뀌었다' } }, { status: 400, body: { ok: false, said: '지난 날짜다' } }] }), p = x.page; await go(p);
  await p.click('label:has-text("내일")'); await p.click('[data-rs-go]'); await p.waitForSelector('.rsv-err'); out.refused = await st(p);
  x.s.win = A.edit2; await p.click('.rsv-err [data-rs-again]'); await p.waitForFunction((t) => document.querySelector('[data-rs-to]').textContent.includes(t), A.to2); out.again = await st(p);
  await p.click('label:has-text("4주 뒤")'); await p.click('[data-rs-go]'); await p.waitForSelector('.rsv-err'); out.bad = [(await st(p)).err, await p.locator('.rsv-err [data-rs-again]').count()];
  await p.click('[data-rs-go]'); await p.waitForFunction(() => /보냈는지/.test(document.querySelector('.rsv-err').textContent)); out.lost = await st(p); out.errs = await p.locator('.rsv-err').count(); await x.ctx.close(); }
/* 보내고 바로 닫았다 — 거절도 머리 줄이 말한다 */
{ const x = await open(A.resv, { win: A.edit, answer: [{ status: 409, body: { ok: false, said: '그새 바뀌었다' } }] }), p = x.page; x.s.hold = 600; await go(p);
  await p.click('label:has-text("내일")'); await p.click('[data-rs-go]'); await p.keyboard.press('Escape'); await p.waitForSelector('.dg-note.bad'); out.late = await p.locator('.dg-note .t').textContent(); await x.ctx.close(); }
/* 보내고 바로 닫았는데 닿지 않았다 — 거절이 서는 그 자리에 남는다 */
{ const x = await open(A.resv, { win: A.edit }), p = x.page; x.s.hold = 600; await go(p);
  await p.click('label:has-text("내일")'); await p.click('[data-rs-go]'); await p.keyboard.press('Escape'); await p.waitForTimeout(1200);
  out.lateLost = await p.locator('.dg-note.bad .t').allTextContents(); await x.ctx.close(); }
/* 진단이 없는 화면에서도 말하되 쪽을 다시 열지 않는다 — 닿지 않는 쪽을 다시 열면 보던 화면까지 잃는다 */
{ const x = await open('', { win: A.edit, more: A.links + '<script>window.wdFresh={toast:function(t){window.toast=t}}</script>', js: A.js }), p = x.page; x.s.hold = 600; await go(p);
  const n = x.s.gets.filter((u) => u === '/issues/1').length; await p.click('label:has-text("내일")'); await p.click('[data-rs-go]'); await p.keyboard.press('Escape');
  await p.waitForTimeout(1200); out.listLost = [await p.evaluate(() => typeof window.toast === 'string' ? window.toast : null), x.s.gets.filter((u) => u === '/issues/1').length - n]; await x.ctx.close(); }
/* 08:00 에 막힌 오늘 예약 — 날짜를 둔 채 조건만 고쳐 보낸다(브라우저의 날짜 검사도 지난다) */
{ const x = await open(A.resv, { win: A.held, answer: [{ body: { ok: true, said: '바꿨다' } }] }), p = x.page; await go(p); out.held = [await st(p)];
  await p.fill('textarea', '다른 글'); out.held.push(await st(p)); if (!out.held[1].dis) await p.click('[data-rs-go]'); await p.waitForTimeout(600); out.heldSent = x.s.posts; await x.ctx.close(); }
/* 함께 기다리는 판이 더 이르다 */
{ const x = await open(A.resv, { win: A.two }), p = x.page; await go(p); await p.click('label:has-text("한 주 뒤")'); out.other = await st(p); await x.ctx.close(); }
/* 진단이 없는 화면 — 받는 쪽이 있으면 알리기만 하고 없으면 쪽을 다시 연다. 행 메뉴에서 열었으면 메뉴 단추로 돌아온다 */
{ const menu = `<details class="rowmenu"><summary>메뉴</summary><div class="rmenu">${A.links}</div></details>`;
  for (const heard of [true, false]) {
    const x = await open('', { win: A.edit, more: menu + (heard ? "<script>document.addEventListener('wd:diag',function(e){e.preventDefault();window.heard=[e.detail.said,document.querySelector('dialog.rsv').open]})</script>" : ''), js: A.js, answer: [{ body: { ok: true, said: '취소했다' } }] }), p = x.page;
    await p.click('summary'); await go(p); const menuOpen = await p.evaluate(() => document.querySelector('details').open);
    if (heard) { await p.keyboard.press('Escape'); await shut(p); out.menu = [menuOpen, await focus(p)]; await p.click('summary'); await go(p); }
    const n = x.s.gets.filter((u) => u === '/issues/1').length; await p.click('.rsv-cx'); await p.waitForTimeout(900);
    out[heard ? 'heard' : 'reload'] = [x.s.posts[0].act, await p.evaluate(() => window.heard || null), x.s.gets.filter((u) => u === '/issues/1').length - n]; await x.ctx.close(); } }
/* 폰 — 아래 시트이고 넘치지 않으며 손가락 크기다 */
{ const x = await open(A.resv, { win: A.edit, w: 390 }), p = x.page; await go(p);
  out.phone = await p.evaluate(() => { const d = document.querySelector('dialog.rsv'), r = d.getBoundingClientRect(), h = (s) => Math.round(d.querySelector(s).getBoundingClientRect().height);
    return { bottom: Math.round(innerHeight - r.bottom), width: r.width, tall: r.height <= innerHeight * .92 + 1, wide: [d.scrollWidth - d.clientWidth, document.documentElement.scrollWidth - innerWidth],
             sizes: [h('.opts label') >= 56, h('[data-rs-go]') >= 44, h('.rsv-cx') >= 44, h('[data-rs-x]') >= 44] }; });
  await x.ctx.close(); }
console.log(JSON.stringify(out));
await b.close();
"""


@needs_browser
def test_reservation_window_in_a_real_browser(conn, tmp_path):  # noqa: F811
    def line(iid):
        return nv.render_head_for(conn, iid, token="T", registry=((), ""))[0]

    plain = _issue(conn)
    resv = _issue(conn, state="doing", body=_pans(_until(6)), rounds=1)
    edit = _win(conn, resv, "edit")
    two = _issue(conn, state="doing", body=_pans(_until(3), _until(5)))
    later = _issue(conn, state="doing", body=_pans(_until(9)))
    _issue(conn, state="doing", body=_pans(_until(7)))
    args = {"css": ui.CSS, "diag": ui.DIAG_JS, "js": ui.RESV_JS, "plain": line(plain), "resv": line(resv), "book": _win(conn, plain, "book"),
            "edit": edit, "edit2": _win(conn, later, "edit"), "to2": diagnose.at_text(_day(9)), "two": _win(conn, two, "edit"),
            "held": _win(conn, _issue(conn, state="doing", body=_pans(_until(0))), "edit", now=NOW.replace(hour=9)),
            "links": nv.resv_links(resv, "resv", back="/issues", cls="mi"), "week": _day(7), "past": _day(-1)}
    (tmp_path / "p.json").write_text(json.dumps(args), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    at = diagnose.at_text                                    # 브라우저가 짓는 날짜 글은 서버의 글과 같다

    first, week, pick, past = got["book"]
    assert (first["lab"], first["to"], first["dis"], first["state"]) == (f"{at(_day(1))} 예약", f"없음 →에서{at(_day(1))}", False, True)
    assert (week["lab"], week["to"]) == (f"{at(_day(7))} 예약", f"없음 →에서{at(_day(7))}") and pick["day"] == f"{at(_day(7))} · 그날 예약 1건"
    assert (past["lab"], past["dis"], past["to"]) == ("날짜를 고른다", True, "없음 →에서아직 안 고름")
    assert got["focusIn"] == f"at={_day(1)}" and got["src"][0] == f"/issues/{plain}/resv?do=book&frag=1"
    assert got["sent"]["posts"] == [{"token": "T", "act": "book", "was": "", "back": "", "at": "pick", "day": _day(7), "cond": "x", "fmt": "json"}]
    assert got["sent"]["focus"] and got["sent"]["note"] == "예약했다" and not got["sent"]["st"]["open"] and not got["sent"]["st"]["state"]

    same, cond, back, moved = got["edit"]
    assert [x["dis"] for x in got["edit"]] == [True, False, True, False]
    assert (same["lab"], same["to"], same["cond"]) == ("바꾼 것이 없다", f"{at(_day(6))} 그대로", "그대로")
    assert (cond["lab"], cond["cond"]) == ("먼저 잴 것 바꾸기", "적은 글로 바뀐다") and back["cond"] == "그대로"
    assert (moved["lab"], moved["to"]) == (f"{at(_day(28))} 예약", f"{at(_day(6))} →에서{at(_day(28))}")

    assert got["close"] == {k: [False, False, "/issues/1", "예약 변경", "/issues"] for k in ("esc", "outside", "x", "back")}
    assert got["refused"]["open"] and got["refused"]["err"] == "그새 바뀌었다" and got["refused"]["lab"] == f"{at(_day(1))} 예약" and not got["refused"]["dis"]
    assert got["again"]["err"] is None and got["again"]["to"] == f"{at(_day(9))} 그대로" and got["bad"] == ["지난 날짜다", 0]
    assert got["lost"]["open"] and not got["lost"]["dis"] and got["errs"] == 1 and got["late"] == "그새 바뀌었다"
    lost = "보냈는지 모른다 — 다시 열어 지금 예약을 본다"
    assert (got["lateLost"], got["listLost"]) == ([lost], [f"#{resv} {lost}", 0])
    assert [(x["lab"], x["dis"]) for x in got["held"]] == [("바꾼 것이 없다", True), ("먼저 잴 것 바꾸기", False)]
    assert [(x["at"], x["day"], x["cond"]) for x in got["heldSent"]] == [("pick", _day(0), "다른 글")]
    assert got["other"]["to"] == f"{at(_day(3))} →에서{at(_day(5))} · 판 2" and got["other"]["lab"] == f"{at(_day(7))} 예약"
    assert got["menu"] == [False, "메뉴"] and got["heard"] == ["cancel", ["취소했다", False], 0] and got["reload"] == ["cancel", None, 1]
    assert got["phone"] == {"bottom": 0, "width": 390, "tall": True, "wide": [0, 0], "sizes": [True] * 4}
