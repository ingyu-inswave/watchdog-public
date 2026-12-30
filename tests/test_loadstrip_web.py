"""폰 부하 띠(이슈 #20769) — 단계 껍데기(`stageshell.render_shell`)와 칸 문서, 껍데기를 끈 문서를 진짜 브라우저로 잰다.

셈은 test_fabload_js.py, 답 합치기는 test_loadstrip_js.py 가 node 로 잰다. 여기서 보는 것은 화면이다 — 어느 값에서 어디에 서고, 하단 줄이 접히면
어디로 가고, 무엇이 띠 위에 그려지고, 누가 `/menu-counts` 를 묻는가."""
import json
import os
import subprocess

import pytest

import stageshell
import ui
from helpers import inline_assets
from test_menucnt_js import PW, needs_browser

MODES = ("top", "bot", "both", "topfab", "all", "fab", "off")

_LIVE = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const load = (l) => ({ box: '타워', cores: 24, l: [l, l, l], lv: l > 24 ? 'warn' : '', o: [] });
let at = 1;
const b = await chromium.launch();
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 };

/* 문서 하나 — `S.load` 를 /menu-counts 로 낸다. 껍데기의 칸은 `S.cell`(이름)이고, `asks` 에 누가 물었나(shell | cell)를 적는다 */
async function open(name, S, ctxOpts = PHONE, before){
  const ctx = await b.newContext(ctxOpts), asks = [], errs = [];
  await ctx.route('**/*', async (route) => {
    const q = route.request(), u = new URL(q.url()), html = (body) => route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
    if (u.pathname === '/menu-counts') {
      asks.push(q.frame().parentFrame() ? 'cell' : 'shell');
      if (S.fail) return route.abort();
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ at: ++at, n: { '/issues': 12 }, load: S.load }) });
    }
    if (q.resourceType() === 'document') return html(q.frame().parentFrame() ? P[S.cell] : P[name]);
    return route.fulfill({ status: 200, contentType: u.pathname.endsWith('.js') ? 'text/javascript' : 'text/plain', body: '' });
  });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => errs.push(String(e)));
  if (before) await before(page);
  await page.goto(ORIGIN + '/inbox');
  return { ctx, page, errs, asks };
}
/* 가짜 시계 — 1초를 진짜 몇 ms 에 넘긴다. 물음과 답은 진짜 시각으로 오가니, 나간 물음의 답이 들기 전에 시계를 더 넘기면 바쁜 머신에서 칸이
   35초를 답 없이 지난 것이 되어 껍데기가 묻는다(이슈 #20859). 그래서 문서마다 나간 물음을 맨 위 창의 `__open` 에 세고, 0 이 된 뒤에 넘긴다 */
const clocked = async (page) => { await page.clock.install(); await page.addInitScript(() => {
  const f = window.fetch, done = () => { top.__open--; };
  if (window === top) top.__open = 0;
  window.fetch = function () { top.__open++; const p = f.apply(this, arguments); p.then((r) => r.clone().text()).then(done, done); return p; };
}); };
const pass = async (page, secs) => { for (let i = 0; i < secs; i++) {
  await page.clock.runFor(1000);
  do await page.waitForTimeout(5); while (await page.evaluate(() => window.__open));
} };
const settle = (page) => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r)))));
const drawn = (page, l) => page.waitForFunction((v) => [...document.querySelectorAll('.loadstrip')].some((e) => !e.hidden && (e.getAttribute('aria-label') || '').includes(v)), l.toFixed(1));
const look = (page) => page.evaluate(() => {
  const box = (e) => { const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height, b: r.bottom }; };
  const one = (at) => {
    const e = document.querySelector('.loadstrip[data-at=' + at + ']'), c = getComputedStyle(e);
    if (c.display === 'none') return null;
    const ci = [...e.querySelectorAll('.lsc i')], op = (i, p) => Number(getComputedStyle(i, p).opacity);
    const r = box(e), under = document.elementFromPoint(r.x + r.w / 2, r.y + 3);
    return { ...r, z: Number(c.zIndex), pe: c.pointerEvents, line: ci.filter((i) => op(i, '::before') === 1).length, dot: ci.filter((i) => op(i, '::after') === 1).length,
      h1: Number(getComputedStyle(e.querySelector('.ls1')).opacity) ? box(e.querySelector('.ls1')).h : 0, w2: box(e.querySelector('.ls2')).w,
      mine: !!under && e.contains(under), label: e.getAttribute('aria-label'), hide: e.getAttribute('aria-hidden') };
  };
  const nav = document.querySelector('body>nav:not(.sg-faces):not(.faces)');
  return { top: one('top'), bot: one('bot'), nav: box(nav), cells: [...nav.children].map(box), sec: box(document.querySelector('.secbtn')), root: [...document.documentElement.classList].filter((c) => c.startsWith('ls-')).sort(),
    over: localStorage.getItem('wd.fab.over'), vh: innerHeight, running: document.getAnimations().filter((a) => a.effect.target.closest && a.effect.target.closest('.loadstrip')).length,
    dur: ['.lsc i', '.ls1', '.ls2'].map((s) => getComputedStyle(document.querySelector('.loadstrip ' + s), s === '.lsc i' ? '::before' : null).transitionDuration) };
});
const mark = async (page, c, on) => { await page.evaluate(([k, v]) => document.body.classList.toggle(k, v), [c, on]); await settle(page); await page.waitForTimeout(450); return look(page); };

try {
  { /* ① 껍데기 — 칸의 답이 띠에 선다. ⑥ 옛 문서의 설정은 무시. ⑪ 하단 줄 */
    const S = { load: load(53), cell: 'cell:both' }, w = await open('shell:both', S);
    await drawn(w.page, 53); await w.page.waitForTimeout(750);      /* 재는 중에서 넘어온 전환 600ms 뒤 */
    out.shell = await look(w.page);
    const f = w.page.frames().find((x) => x.parentFrame() && x.url().includes('wdstage'));
    out.cell = await f.evaluate(() => [...document.querySelectorAll('.loadstrip')].map((e) => getComputedStyle(e).display));
    out.badge = await w.page.evaluate(() => {      /* 띠가 배지를 덮나 — 색으로는 못 가르니 층으로 본다 */
      const s = document.querySelector('.loadstrip[data-at=bot]'), n = document.querySelector('body>nav:not(.sg-faces)'), z = (e) => Number(getComputedStyle(e).zIndex);
      return { strip: z(s), nav: z(n), sec: z(document.querySelector('.secbtn')), bg: getComputedStyle(n).backgroundImage, line: getComputedStyle(n).borderTopColor };
    });
    for (const k of ['sg-kbd', 'sg-here', 'sg-focus']) { out[k] = await mark(w.page, k, true); out[k + '-off'] = await mark(w.page, k, false); }
    out.same = await w.page.evaluate(() => {      /* 하단 줄을 통째 갈아 끼워도(web/stage.js `remenu`) 새 줄을 따라간다 */
      const n = document.querySelector('body>nav:not(.sg-faces)'), c = document.importNode(n, true); c.style.height = '80px'; n.replaceWith(c); return true; });
    await settle(w.page); await w.page.waitForTimeout(450); out.swapped = await look(w.page);
    await w.page.evaluate(() => wdLoadStrip.take({ v: null, t: null, lost: null }, { load: 'off', breath: '0', at: 1 })); out.oldConf = await look(w.page);
    await w.page.evaluate(() => wdLoadStrip.take({ v: null, t: null, lost: null }, { load: 'bot', breath: '1', at: performance.timeOrigin + 1e6 })); await settle(w.page); out.newConf = await look(w.page);
    out.errs = w.errs; await w.ctx.close(); }

  { /* ⑦ 껍데기는 `wd.fab.over` 를 안 적는다 — 칸이 아무것도 안 하는 문서라 적힌 것이 있으면 껍데기 것이다 */
    const S = { load: load(53), cell: 'bare' }, w = await open('shell:top', S);
    await w.page.evaluate((v) => wdLoadStrip.take({ v, t: Date.now(), lost: null }, null), load(53)); await w.page.waitForTimeout(750);
    out.noWrite = await look(w.page); await w.ctx.close(); }

  for (const cell of ['bare', 'cell:top']) { /* ⑧ 묻는 칸이 없으면 껍데기가 35초 뒤 묻는다, 있으면 0번 */
    const S = { load: load(9.8), cell }, w = await open('shell:top', S, PHONE, clocked);
    const n = async (secs) => { await pass(w.page, secs); return w.asks.filter((x) => x === 'shell').length; };
    if (cell === 'bare') await w.page.evaluate(() => { localStorage.setItem('wd.menucnt', JSON.stringify({ at: 1, n: {}, t: Date.now(), load: { box: '타워', cores: 24, l: [3, 3, 3], lv: '', o: [] } })); });
    const early = await n(30), late = await n(20);
    if (cell === 'bare') await w.page.waitForFunction(() => (document.querySelector('.loadstrip').getAttribute('aria-label') || '').includes('9.8'));
    const seen = await look(w.page);
    /* 이어 못 받으면 못 읽음 — 양 끝 네 칸만 */
    S.fail = true; const l0 = w.asks.length; await n(150); await w.page.waitForTimeout(750); const lost = await look(w.page);
    out['ask:' + cell] = { early, late, label: seen.top.label, lost: lost.top, tried: w.asks.length > l0, shell: w.asks.filter((x) => x === 'shell').length };
    await w.ctx.close(); }

  { /* 바로 연 리포트(이슈 #20769) — 밑의 화면이 「아직 모름」만 한 번 올리고 아무도 안 묻는다. 그 소식은 묻는 중이 아니라 껍데기가 첫 5초에 묻는다 */
    const S = { load: load(9.8), cell: 'bare' }, w = await open('shell:top', S, PHONE, clocked);
    await w.page.evaluate(() => wdLoadStrip.take({ v: null, t: null, lost: null }, { load: 'top', breath: '1', at: 1 }));
    await pass(w.page, 7);
    out.blank = { asks: w.asks.filter((x) => x === 'shell').length }; await w.ctx.close(); }

  for (const m of P.modes) { /* ② 껍데기를 끈 문서의 일곱 값 */
    const w = await open('page:' + m, { load: load(9.8) });
    if (m === 'fab' || m === 'off') { await w.page.waitForFunction(() => wdMenuCnt.load().v); await settle(w.page); } else await drawn(w.page, 9.8);
    out['mode:' + m] = await look(w.page); await w.ctx.close(); }

  { /* ③ 다섯 값과 배지 자리 */
    const S = { load: load(9.8) }, w = await open('page:both', S);
    for (const l of [9.8, 20.8, 24, 25.9, 53]) {
      S.load = load(l); await w.page.evaluate(() => wdMenuCnt.ask(true)); await drawn(w.page, l); await w.page.waitForTimeout(750); out['val:' + l] = await look(w.page); }
    await w.page.screenshot({ path: process.argv[3] + '/over.png' });
    out.up = await look(w.page); out.navhide = await mark(w.page, 'navhide', true); out.navback = await mark(w.page, 'navhide', false);
    out.plain = await w.page.evaluate(() => { document.documentElement.classList.remove('ls-bot'); document.querySelectorAll('.loadstrip').forEach((e) => e.remove());
      const box = (e) => { const r = e.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height, b: r.bottom }; };
      return { cells: [...document.querySelector('body>nav').children].map(box), sec: box(document.querySelector('.secbtn')) }; });
    await w.ctx.close(); }

  for (const [k, o] of [['desk', { viewport: { width: 1280, height: 900 } }], ['narrow', { viewport: { width: 390, height: 844 } }]]) { /* ⑤ */
    const w = await open('page:all', { load: load(53) }, o); await w.page.waitForFunction(() => wdMenuCnt.load().v); await settle(w.page); out[k] = await look(w.page); await w.ctx.close(); }

  { /* ⑩ 전환 */
    let w = await open('page:both', { load: load(9.8) }); await drawn(w.page, 9.8); await w.page.waitForTimeout(750); out.move = await look(w.page); await w.ctx.close();
    w = await open('page:both', { load: load(9.8) }, { ...PHONE, reducedMotion: 'reduce' }); await drawn(w.page, 9.8); await settle(w.page); out.reduced = await look(w.page); await w.ctx.close();
    w = await open('page:still', { load: load(9.8) }); await drawn(w.page, 9.8); await settle(w.page); out.still = await look(w.page); await w.ctx.close(); }

  for (const px of [14, 16, 18, 24]) { /* 큰 글자 — 18px 부터 줄이 6px 내려간다 */
    const w = await open('shell:top', { load: load(53), cell: 'cell:top' }); await drawn(w.page, 53);
    out['big:' + px] = await w.page.evaluate((v) => { const r = document.documentElement; r.style.setProperty('--uz', v / 14); r.toggleAttribute('data-big', v >= 18);
      document.body.classList.add('sg-h', 'sg-f'); document.querySelector('#sg-head .sg-t').textContent = '제목'; document.querySelector('#sg-head .sg-s').textContent = '#1';
      const y = (e) => e.getBoundingClientRect().top, g = document.createRange(); g.selectNodeContents(document.querySelector('#sg-head .sg-t'));
      return { head: y(document.querySelector('#sg-head')), slots: y(document.querySelector('#sg-slots')), text: g.getBoundingClientRect().top }; }, px);
    await w.ctx.close(); }

  { /* 불러오는 막대 — 머리도 면 줄도 없으면 띠에서 2px 띄운다 */
    const w = await open('shell:top', { load: load(53), cell: 'cell:top' }); await drawn(w.page, 53);
    out.bar = await w.page.evaluate(() => { const c = document.body.classList, s = document.querySelector('.sg-slot'), y = () => { s.classList.add('loading'); return s.querySelector('.sg-bar').getBoundingClientRect().top; };
      c.remove('sg-h', 'sg-f', 'sg-sc', 'sg-u'); const bare = y(); c.add('sg-f'); const faces = y(); c.add('sg-focus'); const focus = y(); return { bare, faces, focus }; });
    await w.ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def seen(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    pages = {"modes": MODES, "bare": '<!doctype html><meta charset="utf-8"><body class="stage"><p>드로어가 없는 화면</p></body>'}
    rows = "".join(f'<div style="height:40px">글 {i}</div>' for i in range(60))
    try:
        mp.setattr(ui, "_FAB", ui.fab_shell())
        mp.setattr(ui, "hotkeys_on", lambda: False)
        for m in MODES:
            ui.set_fab(m, "1", "1")
            pages["page:" + m] = ui.page("인박스", rows, active="/inbox")
        ui.set_fab("both", "0", "1")
        pages["page:still"] = ui.page("인박스", rows, active="/inbox")
        for m in ("top", "both"):
            ui.set_fab(m, "1", "1")
            pages["shell:" + m] = stageshell.render_shell("/inbox", stamp=("b", "1"))
            ui.set_stage_slot(True)
            pages["cell:" + m] = ui.page("인박스", rows, active="/inbox")
            ui.set_stage_slot(False)
        pages = {k: inline_assets(v) if isinstance(v, str) else v for k, v in pages.items()}
    finally:
        ui.set_stage_slot(False)
        mp.undo()
    d = tmp_path_factory.mktemp("loadstrip")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    (d / "run.mjs").write_text(_LIVE.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(d / "run.mjs"), str(d / "pages.json"), str(d)], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def near(a, b, by=0.6):
    return abs(a - b) <= by


@needs_browser
def test_the_shell_draws_what_the_cell_received(seen):
    s = seen["shell"]
    assert s["top"]["y"] == 0 and s["top"]["h"] == 6 and s["top"]["w"] == 390 and s["top"]["h1"] == 4
    assert s["root"] == ["ls-bot", "ls-top"]
    assert seen["cell"] == ["none", "none"]
    assert seen["errs"] == []


@needs_browser
@pytest.mark.parametrize("mode,top,bot", [("top", 1, 0), ("bot", 0, 1), ("both", 1, 1), ("topfab", 1, 0), ("all", 1, 1), ("fab", 0, 0), ("off", 0, 0)])
def test_seven_settings_on_a_page_without_the_shell(seen, mode, top, bot):
    s = seen["mode:" + mode]
    assert (s["top"] is not None, s["bot"] is not None) == (bool(top), bool(bot))
    assert s["root"] == ["ls-bot"] * bot + ["ls-top"] * top


@needs_browser
@pytest.mark.parametrize("value,line,dot,h1,w2", [("9.8", 4, 4, 0, 0), ("20.8", 7, 1, 0, 0), ("24", 8, 0, 0, 0),
                                                  ("25.9", 8, 0, 4, (390 + 12) / 8 - 12), ("53", 8, 0, 4, 390)])
def test_five_values_of_the_table(seen, value, line, dot, h1, w2):
    for at in ("top", "bot"):
        s = seen["val:" + value][at]
        assert (s["line"], s["dot"], s["h1"]) == (line, dot, h1), (at, s)
        assert near(s["w2"], w2, 0.1), (at, s["w2"])


@needs_browser
def test_the_strip_takes_no_press(seen):
    for s in (seen["shell"], seen["val:53"], seen["navhide"]):
        for at in ("top", "bot"):
            assert s[at]["pe"] == "none" and s[at]["mine"] is False


@needs_browser
def test_no_strip_on_the_desktop_or_a_narrow_mouse_window(seen):
    for k in ("desk", "narrow"):
        assert seen[k]["top"] is None and seen[k]["bot"] is None and seen[k]["root"] == []


@needs_browser
def test_settings_of_an_older_document_are_ignored(seen):
    assert seen["oldConf"]["root"] == ["ls-bot", "ls-top"]
    assert seen["newConf"]["root"] == ["ls-bot"] and seen["newConf"]["top"] is None
    assert seen["newConf"]["bot"]["label"].startswith("타워 부하 53.0")


@needs_browser
def test_the_shell_never_writes_the_breath_memory(seen):
    assert seen["noWrite"]["top"]["h1"] == 4 and seen["noWrite"]["over"] is None


@needs_browser
def test_the_shell_asks_only_when_no_cell_does(seen):
    quiet, busy = seen["ask:bare"], seen["ask:cell:top"]
    assert quiet["early"] == 0 and quiet["late"] == 1 and quiet["label"] == "타워 부하 9.8, 24코어"
    assert busy["early"] == busy["late"] == busy["shell"] == 0 and busy["label"] == "타워 부하 9.8, 24코어"
    for s in (quiet, busy):      # 답이 끊기면 못 읽음 — 양 끝 네 칸만 남고 점도 없다
        assert s["tried"] and s["lost"]["label"] == "타워 부하 못 읽음" and (s["lost"]["line"], s["lost"]["dot"]) == (4, 0)


@needs_browser
def test_news_without_a_value_does_not_hold_the_shell_back(seen):
    assert seen["blank"]["asks"] == 1


@needs_browser
def test_only_the_first_strip_is_read(seen):
    full = "타워 부하 53.0, 24코어, 주의, 작업 29개쯤이 기다린다"
    s = seen["shell"]
    assert (s["top"]["label"], s["top"]["hide"]) == (full, None) and (s["bot"]["label"], s["bot"]["hide"]) == (None, "true")
    assert seen["mode:bot"]["bot"]["label"] == "타워 부하 9.8, 24코어" and seen["mode:bot"]["bot"]["hide"] is None


@needs_browser
def test_transitions_stop_with_the_setting_and_reduced_motion(seen):
    assert set(",".join(seen["move"]["dur"]).replace(" ", "").split(",")) == {"0.6s"} and seen["move"]["running"] == 0
    for k in ("reduced", "still"):
        assert set(",".join(seen[k]["dur"]).replace(" ", "").split(",")) == {"0s"}, k


@needs_browser
def test_the_bottom_strip_stands_on_the_top_edge_of_the_nav(seen):
    for s in (seen["shell"], seen["val:53"], seen["sg-kbd-off"], seen["sg-here-off"], seen["sg-focus-off"], seen["navback"], seen["swapped"]):
        assert near(s["bot"]["y"], s["nav"]["y"], 0.1) and s["bot"]["h"] == 6
    assert seen["swapped"]["nav"]["h"] == 80


@needs_browser
def test_the_bottom_strip_goes_to_the_floor_when_the_nav_folds(seen):
    for k in ("sg-kbd", "sg-here", "sg-focus", "navhide"):
        assert near(seen[k]["bot"]["b"], seen[k]["vh"], 0.1), (k, seen[k]["bot"])
        assert seen[k]["top"]["y"] == 0


@needs_browser
def test_badges_and_the_end_button_are_above_the_bottom_strip(seen):
    b = seen["badge"]
    assert b["strip"] < b["nav"] < b["sec"]
    assert "6px" in b["bg"] and b["line"] == "rgba(0, 0, 0, 0)"


@needs_browser
def test_nav_cells_stay_where_they_were(seen):
    assert seen["up"]["cells"] == seen["plain"]["cells"] and seen["up"]["sec"] == seen["plain"]["sec"]


@needs_browser
def test_big_text_moves_the_shell_rows_down_by_the_strip(seen):
    for px in ("14", "16"):
        assert (seen["big:" + px]["head"], seen["big:" + px]["slots"]) == (0, 96)
    for px in ("18", "24"):
        assert (seen["big:" + px]["head"], seen["big:" + px]["slots"]) == (6, 102)
    for px in ("14", "18", "24"):
        assert seen["big:" + px]["text"] >= 6, seen["big:" + px]


@needs_browser
def test_the_loading_bar_leaves_the_strip(seen):
    assert seen["bar"] == {"bare": 8, "faces": 40, "focus": 8}
