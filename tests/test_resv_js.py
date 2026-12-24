"""web/resv.js — 예약 창의 열고 닫기, 고른 것을 따라 바뀌는 글과 잠긴 단추, 보내기와 거절(이슈 #20018 판 4). 서버가 그린 머리 줄과 창을 진짜
브라우저에 싣고 답만 흉내 낸다. Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길).

시각 칸·계정 여유·칸 아래 거절·「다시 열기」·키보드 차례는 이슈 #20485 3-2 다(설계 `specs/2026-12-18-resv-time-design.md` 7절).

움직인 뒤에는 시간을 재서 쉬지 않고 된 것을 기다린다(이슈 #20667). 뒤로 가기로 앞 화면에 가는 것은 문서를 새로 여는 일이라, 바쁜 기계에서
200ms 만 쉬고 주소를 읽으면 넘어가는 중에 걸려 「Execution context was destroyed」로 진다. 답을 늦추는 것도 초가 아니라 `gate()` 로 잡아 둔다."""
import json
import subprocess

import acctroom
import diagnose
import next_view as nv
import ui
from test_decpanel_js import PW, needs_browser
from test_diag_view import snap  # noqa: F401
from test_diagnose import _at, _day, _issue, _pans, _quiet, _until  # noqa: F401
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
  const s = { posts: [], gets: [], win: o.win, answer: o.answer || [], hold: null };
  await ctx.route('**/*', async (route) => {
    const r = route.request(), u = new URL(r.url());
    if (r.method() === 'POST') {
      s.posts.push(Object.fromEntries(new URLSearchParams(r.postData() || '')));
      if (s.hold) await s.hold;
      const a = s.answer.shift();
      return a ? route.fulfill({ status: a.status || 200, contentType: 'text/html', body: JSON.stringify(a.body) }) : route.abort();
    }
    s.gets.push(u.pathname + u.search);
    if (u.searchParams.get('frag') === '1') return route.fulfill({ status: 200, contentType: 'text/html', body: (o.wins || {})[u.searchParams.get('do')] || s.win });
    if (u.pathname.endsWith('/todoline')) return route.fulfill({ status: 200, contentType: 'text/html', body: first });
    return route.fulfill({ status: 200, contentType: 'text/html', body:
      `<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><style>${A.css}</style><div class="card id-head">${first}</div>${o.more || ''}<script>${o.js || A.diag + '</script><script>' + A.js}</script>` });
  });
  await page.goto('http://t/issues'); await page.goto('http://t/issues/1');
  return { ctx, page, s };
}
const st = (p) => p.evaluate(() => { const d = document.querySelector('dialog.rsv'), q = (x) => d && d.querySelector(x), t = (x) => { const e = q(x); if (!e) return null; const c = e.cloneNode(true); c.querySelectorAll('.say').forEach((y) => y.remove()); return c.textContent.replace(/arrow_right_alt/g, '→').trim(); };
  const go = q('[data-rs-go]'), tm = q('input[name=time]'), te = q('[data-rs-err=time]'), ee = q('[data-rs-err=early]'), ch = q('input[name=at]:checked');
  return { open: !!(d && d.open), lab: t('[data-rs-lab]'), dis: go ? go.disabled : null, hid: go ? go.hidden : null, to: t('[data-rs-to]'), say: t('[data-rs-say]'), cond: t('[data-rs-cond]'), day: t('[data-rs-day]'),
    err: t('.rsv-err .t'), state: !!(history.state && history.state.rsv), path: location.pathname, time: tm ? tm.value : null, at: ch ? ch.value : null,
    terr: te && !te.hidden ? te.textContent.replace('priority_high', '').trim() : null, eerr: ee && !ee.hidden ? ee.textContent.replace('priority_high', '').trim() : null,
    again: !!q('.rsv-foot [data-rs-again]'), inv: tm ? tm.getAttribute('aria-invalid') : null }; });
const go = async (p, i = 0) => { await p.locator('a[data-resv]').nth(i).click(); await p.waitForSelector('dialog.rsv .rsv-h h2');
  await p.waitForFunction(() => { const d = document.querySelector('dialog.rsv'), f = d.querySelector('form'); return !d.getAnimations().length && !(f && f._filling); }); };      /* 들어오는 전환이 멎고 칸을 다 채웠다 */
const focus = (p) => p.evaluate(() => { const a = document.activeElement; return a.name ? a.name + '=' + a.value : a.textContent.trim().replace(/^\w+ /, ''); });
const shut = (p) => p.waitForFunction(() => !document.querySelector('dialog.rsv').open && !(history.state && history.state.rsv));      /* 닫히고 쌓은 기록 칸도 걷혔다 */
const gate = () => { let free; const g = new Promise((ok) => { free = ok; }); g.free = free; return g; };      /* 답을 붙들어 둔다 — `free()` 를 부르면 간다 */

/* 걸기 — 고른 것을 따라 단추와 표가 바뀐다. 지난 날과 빈 날은 잠긴다 */
{ const x = await open(A.plain, { win: A.book, answer: [{ body: { ok: true, said: '예약했다' } }] }), p = x.page; await go(p);
  out.book = [await st(p)]; out.focusIn = await focus(p); out.src = x.s.gets.filter((u) => /frag/.test(u));
  await p.click('label:has-text("한 주 뒤")'); out.book.push(await st(p));
  await p.click('label:has-text("날짜 고르기")');
  await p.fill('input[name=day]', A.week); out.book.push(await st(p)); await p.fill('input[name=day]', A.past); out.book.push(await st(p));
  await p.fill('input[name=day]', A.week); await p.fill('textarea', 'x'); x.s.hold = gate();
  await p.evaluate(() => { const f = document.querySelector('form[data-rs-do=book]'); f.requestSubmit(); f.requestSubmit(); });      /* 두 번 눌러도 한 번 */
  const again = p.waitForResponse((r) => /todoline/.test(r.url())); x.s.hold.free(); await shut(p); await again; await p.waitForFunction(() => document.activeElement.closest('[data-dg]')); out.sent = { focus: await p.evaluate(() => !!document.activeElement.closest('[data-dg]')), posts: x.s.posts, st: await st(p), note: await p.locator('.dg-note .t').textContent() }; await x.ctx.close(); }
/* 변경 — 하나라도 바뀌어야 눌린다 */
{ const x = await open(A.resv, { win: A.edit }), p = x.page; await go(p); out.edit = [await st(p)];
  await p.fill('textarea', '다른 글'); out.edit.push(await st(p)); await p.fill('textarea', ' 이레  지켜보기 '); out.edit.push(await st(p));
  await p.click('label:has-text("4주 뒤")'); out.edit.push(await st(p)); await x.ctx.close(); }
/* 닫기 네 길 — 창만 닫히고 초점이 누른 단추로 돌아온다 */
{ out.close = {};
  for (const [k, f] of [['esc', (p) => p.keyboard.press('Escape')], ['outside', (p) => p.mouse.click(40, 400)], ['x', (p) => p.click('[data-rs-x]')], ['back', (p) => p.evaluate(() => history.back())]]) {
    const x = await open(A.resv, { win: A.edit }), p = x.page; await go(p); await f(p); await shut(p);
    const a = await st(p), w = await focus(p); await p.goBack();      /* 쌓은 칸이 안 남아 한 번에 앞 화면이다. 새 문서가 다 열릴 때까지 기다린다 */
    out.close[k] = [a.open, a.state, a.path, w, (await p.evaluate(() => location.pathname))]; await x.ctx.close(); } }
/* 칸이 붙은 거절은 그 칸 아래 — 단추는 남는다. 그 밖의 거절은 띠 + 「다시 열기」 주 단추(걸기 단추는 걷힌다), 다시 열면 지금 값이다 */
{ const x = await open(A.resv, { win: A.edit, answer: [{ status: 400, body: { ok: false, said: '시각이 이르다', field: 'time' } }, { status: 409, body: { ok: false, said: '그새 바뀌었다' } }, { status: 400, body: { ok: false, said: '지난 날짜다' } }] }), p = x.page; await go(p);
  await p.click('label:has-text("내일")'); await p.click('[data-rs-go]'); await p.waitForFunction(() => !document.querySelector('[data-rs-err=time]').hidden); out.field = await st(p);
  out.fieldFocus = await focus(p); await p.click('[data-rs-go]'); await p.waitForSelector('.rsv-err'); out.refused = await st(p); out.againFocus = await p.evaluate(() => document.activeElement.hasAttribute('data-rs-again'));
  x.s.win = A.edit2; await p.click('.rsv-foot [data-rs-again]'); await p.waitForFunction((t) => document.querySelector('[data-rs-to]') && document.querySelector('[data-rs-to]').textContent.includes(t), A.to2); out.again = await st(p);
  await p.click('label:has-text("4주 뒤")'); await p.click('[data-rs-go]'); await p.waitForSelector('.rsv-err'); out.bad = [(await st(p)).err, await p.locator('.rsv-foot [data-rs-again]').count()];
  await p.click('.rsv-foot [data-rs-again]'); await p.waitForFunction((t) => !document.querySelector('.rsv-err') && document.querySelector('[data-rs-to]').textContent.includes(t), A.to2);
  await p.click('label:has-text("4주 뒤")'); await p.click('[data-rs-go]'); await p.waitForFunction(() => /보냈는지/.test((document.querySelector('.rsv-err') || {}).textContent || '')); out.lost = await st(p); out.errs = await p.locator('.rsv-err').count(); await x.ctx.close(); }
/* 시각 칸 — 떠날 때 HH:MM, 못 읽는 꼴은 칸 아래 빨간 줄과 잠긴 단추, 위·아래 키 10분, 계정 여유를 고른 채 고치면 정한 때로 옮긴다 */
{ const x = await open(A.plain, { win: A.room }), p = x.page; await go(p); out.room = [await st(p)];
  await p.fill('input[name=time]', '2330'); out.room.push(await st(p)); await p.keyboard.press('Tab'); out.room.push(await st(p));
  await p.fill('input[name=time]', '25:00'); out.room.push(await st(p)); await p.locator('input[name=time]').blur(); out.room.push(await st(p));
  await p.fill('input[name=time]', '1830'); await p.locator('input[name=time]').blur(); await p.focus('input[name=time]');
  await p.keyboard.press('ArrowUp'); await p.keyboard.press('ArrowUp'); out.keys = [(await st(p)).time];
  await p.fill('input[name=time]', '23:50'); await p.keyboard.press('ArrowUp'); out.keys.push((await st(p)).time); await p.keyboard.press('ArrowDown'); out.keys.push((await st(p)).time);
  await p.click('details.rsv-early summary'); await p.fill('input[name=early]', '#5 판 2, 큐 7'); out.early = await st(p);
  await p.fill('input[name=early]', '아무 글'); await p.locator('input[name=early]').blur(); out.early2 = await st(p); await x.ctx.close(); }
/* 키보드 차례(판단 26) — 처음 초점은 고른 줄, Tab 은 「더 일찍」→ 먼저 잴 것 → 단추, Shift+Tab 은 시각 → 설정에서 바꾸기 */
{ const x = await open(A.plain, { win: A.book }), p = x.page; await go(p); const tag = () => p.evaluate(() => { const a = document.activeElement; return a.tagName + (a.name ? ':' + a.name : a.className ? '.' + a.className.split(' ')[0] : ''); });
  out.tab = [await tag()]; for (let i = 0; i < 3; i++) { await p.keyboard.press('Tab'); out.tab.push(await tag()); }
  await p.keyboard.press('Shift+Tab'); await p.keyboard.press('Shift+Tab'); await p.keyboard.press('Shift+Tab'); out.tab.push(await tag()); await p.keyboard.press('Shift+Tab'); out.tab.push(await tag());
  await p.keyboard.press('Shift+Tab'); out.tab.push(await tag()); await x.ctx.close(); }
/* 보내고 바로 닫았다 — 거절도 머리 줄이 말한다 */
{ const x = await open(A.resv, { win: A.edit, answer: [{ status: 409, body: { ok: false, said: '그새 바뀌었다' } }] }), p = x.page; x.s.hold = gate(); await go(p);
  await p.click('label:has-text("내일")'); await p.click('[data-rs-go]'); await p.keyboard.press('Escape'); await shut(p); x.s.hold.free(); await p.waitForSelector('.dg-note.bad'); out.late = await p.locator('.dg-note .t').textContent(); await x.ctx.close(); }
/* 보내고 바로 닫았는데 닿지 않았다 — 거절이 서는 그 자리에 남는다 */
{ const x = await open(A.resv, { win: A.edit }), p = x.page; x.s.hold = gate(); await go(p);
  await p.click('label:has-text("내일")'); await p.click('[data-rs-go]'); await p.keyboard.press('Escape'); await shut(p); x.s.hold.free(); await p.waitForSelector('.dg-note.bad');
  out.lateLost = await p.locator('.dg-note.bad .t').allTextContents(); await x.ctx.close(); }
/* 진단이 없는 화면에서도 말하되 쪽을 다시 열지 않는다 — 닿지 않는 쪽을 다시 열면 보던 화면까지 잃는다 */
{ const x = await open('', { win: A.edit, more: A.links + '<script>window.wdFresh={toast:function(t){window.toast=t}}</script>', js: A.js }), p = x.page; x.s.hold = gate(); await go(p);
  const n = x.s.gets.filter((u) => u === '/issues/1').length; await p.click('label:has-text("내일")'); await p.click('[data-rs-go]'); await p.keyboard.press('Escape'); await shut(p); x.s.hold.free();
  await p.waitForFunction(() => window.toast); await p.waitForTimeout(300); out.listLost = [await p.evaluate(() => typeof window.toast === 'string' ? window.toast : null), x.s.gets.filter((u) => u === '/issues/1').length - n]; await x.ctx.close(); }
/* 08:00 에 막힌 오늘 예약 — 날짜를 둔 채 조건만 고쳐 보낸다(브라우저의 날짜 검사도 지난다) */
{ const x = await open(A.resv, { win: A.held, answer: [{ body: { ok: true, said: '바꿨다' } }] }), p = x.page; await go(p); out.held = [await st(p)];
  await p.fill('textarea', '다른 글'); out.held.push(await st(p)); if (!out.held[1].dis) { await p.click('[data-rs-go]'); await shut(p); } out.heldSent = x.s.posts; await x.ctx.close(); }
/* 함께 기다리는 판이 더 이르다 */
{ const x = await open(A.resv, { win: A.two }), p = x.page; await go(p); await p.click('label:has-text("한 주 뒤")'); out.other = await st(p); await x.ctx.close(); }
/* 진단이 없는 화면 — 받는 쪽이 있으면 알리기만 하고 없으면 쪽을 다시 연다. 행 메뉴에서 열었으면 메뉴 단추로 돌아온다 */
{ const menu = `<details class="rowmenu"><summary>메뉴</summary><div class="rmenu">${A.links}</div></details>`;
  for (const heard of [true, false]) {
    const x = await open('', { win: A.edit, wins: { cancel: A.cancel }, more: menu + (heard ? "<script>document.addEventListener('wd:diag',function(e){e.preventDefault();window.heard=[e.detail.said,document.querySelector('dialog.rsv').open]})</script>" : ''), js: A.js, answer: [{ body: { ok: true, said: '취소했다' } }] }), p = x.page;
    await p.click('summary'); await go(p); const menuOpen = await p.evaluate(() => document.querySelector('details').open);
    if (heard) { await p.keyboard.press('Escape'); await shut(p); out.menu = [menuOpen, await focus(p)]; await p.click('summary'); await go(p); }
    if (heard) { await p.click('.rsv-cx'); await p.waitForSelector('form[data-rs-do=cancel]'); await p.keyboard.press('Escape'); await shut(p); out.menuCx = await focus(p); await p.click('summary'); await go(p); }
    const n = x.s.gets.filter((u) => u === '/issues/1').length; await p.click('.rsv-cx'); await p.waitForSelector('form[data-rs-do=cancel]'); const reload = heard ? null : p.waitForEvent('load'); await p.click('[data-rs-go]');
    if (heard) { await p.waitForFunction(() => window.heard); await p.waitForTimeout(300); } else await reload;      /* 알린 화면은 다시 열지 않으니 잠깐 더 본다 */
    out[heard ? 'heard' : 'reload'] = [x.s.posts[0].act, await p.evaluate(() => window.heard || null), x.s.gets.filter((u) => u === '/issues/1').length - n]; await x.ctx.close(); } }
/* 폰 — 아래 시트이고 넘치지 않으며 손가락 크기다 */
{ const x = await open(A.resv, { win: A.edit, w: 390 }), p = x.page; await go(p);
  out.phone = await p.evaluate(() => { const d = document.querySelector('dialog.rsv'), r = d.getBoundingClientRect(), h = (s) => Math.round(d.querySelector(s).getBoundingClientRect().height);
    const rows = [...d.querySelectorAll('.opts>label')].map((l) => Math.round(l.getBoundingClientRect().height));
    return { bottom: Math.round(innerHeight - r.bottom), width: r.width, tall: r.height <= innerHeight * .92 + 1, wide: [d.scrollWidth - d.clientWidth, document.documentElement.scrollWidth - innerWidth],
             sizes: [Math.min(...rows) >= 56, h('[data-rs-go]') >= 44, h('.rsv-cx') >= 44, h('[data-rs-x]') >= 44, h('input[name=time]') >= 44, h('.rsv-early summary') >= 44, h('.rsv-set') >= 44],
             keys: getComputedStyle(d.querySelector('.rsv-time .kb')).display }; });
  await x.ctx.close(); }
/* 1280 데스크톱 — 줄은 32px 대, 시각 칸 36px, 키 안내가 보인다 */
{ const x = await open(A.plain, { win: A.room }), p = x.page; await go(p);
  out.desk = await p.evaluate(() => { const d = document.querySelector('dialog.rsv'), h = (s) => Math.round(d.querySelector(s).getBoundingClientRect().height);
    return { w: Math.round(d.getBoundingClientRect().width), time: h('input[name=time]'), keys: getComputedStyle(d.querySelector('.rsv-time .kb')).display, wide: d.scrollWidth - d.clientWidth }; });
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
            "cancel": _win(conn, resv, "cancel"),
            "held": _win(conn, _issue(conn, state="doing", body=_pans(_until(0))), "edit", now=_at(9, 30)),
            "links": nv.resv_links(resv, "resv", back="/issues", cls="mi"), "week": _day(7), "past": _day(-1)}
    acctroom.publish([{"name": "fin03", "weekly_pct": 97, "resets_at": None, "active": True}])     # 여유 없음 — 걸기 창이 계정 여유를 골라 둔다
    args["room"] = _win(conn, plain, "book")
    (tmp_path / "p.json").write_text(json.dumps(args), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    at = diagnose.at_text                                    # 브라우저가 짓는 날짜 글은 서버의 글과 같다

    first, week, pick, past = got["book"]
    assert (first["lab"], first["to"], first["dis"], first["state"]) == (f"{at(_day(1))} 예약", f"없음 →에서{at(_day(1))}", False, True)
    assert first["say"] == f"{at(_day(1))} 부터 10분 안에 뜬다. 그때도 사용량을 못 읽으면 여유를 보지 않고 띄운다."
    assert (week["lab"], week["to"]) == (f"{at(_day(7))} 예약", f"없음 →에서{at(_day(7))}") and pick["day"] == f"{at(_day(7))} · 그날 예약 1건"
    assert (past["lab"], past["dis"], past["to"]) == ("지난 시각이다 — 시각을 고친다", True, f"없음 →에서{at(_day(-1))}")
    assert got["focusIn"] == f"at={_day(1)}" and got["src"][0] == f"/issues/{plain}/resv?do=book&frag=1"
    assert got["sent"]["posts"] == [{"token": "T", "act": "book", "was": "", "back": "", "at": "pick", "time": "08:00", "day": _day(7),
                                     "early": "", "cond": "x", "fmt": "json"}]
    assert got["sent"]["focus"] and got["sent"]["note"] == "예약했다" and not got["sent"]["st"]["open"] and not got["sent"]["st"]["state"]

    same, cond, back, moved = got["edit"]
    assert [x["dis"] for x in got["edit"]] == [True, False, True, False]
    assert (same["lab"], same["to"], same["cond"]) == ("바꾼 것이 없다", f"{at(_day(6))} 그대로", "그대로")
    assert (cond["lab"], cond["cond"]) == ("먼저 잴 것 바꾸기", "적은 글로 바뀐다") and back["cond"] == "그대로"
    assert (moved["lab"], moved["to"]) == (f"{at(_day(28))} 예약", f"{at(_day(6))} →에서{at(_day(28))}")

    assert got["close"] == {k: [False, False, "/issues/1", "예약 변경", "/issues"] for k in ("esc", "outside", "x", "back")}
    f = got["field"]                                         # 칸 아래 거절 — 단추는 남고 초점은 그 칸
    assert (f["terr"], f["inv"], f["dis"], f["hid"], f["err"], got["fieldFocus"]) == ("시각이 이르다", "true", False, False, None, "time=08:00")
    r = got["refused"]                                       # 그 밖의 거절 — 걸기 단추를 걷고 「다시 열기」가 초점을 받는다
    assert (r["open"], r["err"], r["hid"], r["again"], got["againFocus"]) == (True, "그새 바뀌었다", True, True, True)
    assert got["again"]["err"] is None and got["again"]["to"] == f"{at(_day(9))} 그대로" and not got["again"]["hid"] and got["bad"] == ["지난 날짜다", 1]
    lost = "보냈는지 모른다 — 다시 열어 지금 예약을 본다"
    assert got["lost"]["open"] and got["lost"]["err"] == lost and got["lost"]["hid"] and got["errs"] == 1 and got["late"] == "그새 바뀌었다"
    assert (got["lateLost"], got["listLost"]) == ([lost], [f"#{resv} {lost}", 0])
    assert [(x["lab"], x["dis"]) for x in got["held"]] == [("바꾼 것이 없다", True), ("먼저 잴 것 바꾸기", False)]
    assert [(x["at"], x["day"], x["cond"]) for x in got["heldSent"]] == [("pick", _day(0), "다른 글")]
    assert got["other"]["to"] == f"{at(_day(3))} →에서{at(_day(5))} · 판 2" and got["other"]["lab"] == f"{at(_day(7))} 예약"
    assert got["menu"] == [False, "메뉴"] and got["menuCx"] == "메뉴"      # 창 안에서 취소 창으로 옮겨도 닫으면 처음 연 자리로
    assert got["heard"] == ["cancel", ["취소했다", False], 0] and got["reload"] == ["cancel", None, 1]

    # 시각 칸과 계정 여유(이슈 #20485 3-2)
    first, typing, left, bad, bad_left = got["room"]
    assert (first["at"], first["lab"], first["dis"]) == ("room", "계정 여유가 돌아오면 예약", False)
    assert first["say"] == "쓴 양이 90% 밑이 되면(초기화나 계정 전환) 10분 안에 뜬다."
    assert (typing["at"], typing["terr"]) == ("room", None)                        # 치는 동안은 그대로
    assert (left["time"], left["at"], left["lab"]) == ("23:30", _day(0), f"{at(_day(0), '23:30')} 예약")      # 떠나면 HH:MM 과 오늘로
    assert (bad["terr"], bad["lab"], bad["dis"]) == (None, "시각 꼴을 고친다", True)
    assert (bad_left["terr"], bad_left["inv"]) == ("시각 꼴이 아니다 — 18:30 이나 1830 처럼 쓴다", "true")
    assert got["keys"] == ["18:50", "23:50", "23:40"]
    e = got["early"]
    assert e["eerr"] is None and e["say"] == (f"{at(_day(0), '23:40')} 부터 10분 안에 뜬다. 그 전이라도 다음이 모두 끝나면 5분 안에 뜬다: "
                                             "#5 판 2 착지 · 큐 7 머지. 그때 90% 이상 썼으면 여유가 돌아올 때까지 미룬다.")
    assert (got["early2"]["eerr"], got["early2"]["lab"], got["early2"]["dis"]) == (
        "꼴을 못 읽었다 — #번호, #번호 판 k, 큐 번호 가운데 하나씩", "조건 꼴을 고친다", True)
    assert got["tab"] == ["INPUT:at", "SUMMARY", "TEXTAREA:cond", "BUTTON.btn", "INPUT:at", "INPUT:time", "A.rsv-set"]

    assert got["phone"] == {"bottom": 0, "width": 390, "tall": True, "wide": [0, 0], "sizes": [True] * 7, "keys": "none"}
    assert got["desk"] == {"w": 420, "time": 36, "keys": "inline", "wide": 0}
