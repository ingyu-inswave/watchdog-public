"""쪽 머리(이슈 #2310 판 1, 시안 C 판단 1·2·17) — 제목 한 줄, 폰은 부제가 아래 줄. 화면 동작은 머리 「더 보기」 판이었다가
떠 있는 메뉴의 「이 화면」 칸(`ui.page(acts=…)`, 이슈 #20111 판 3)으로 옮겼다 — 판의 꼴과 누른 채 밀기도 여기 브라우저 장면이 잰다.

꼴은 CSS 질의가 정하므로 규칙 본문을 질의 블록째 읽고, 줄 수·겹침·판 동작은 진짜 브라우저(Playwright)로 잰다. 쪽은 `ui.page` 가
그린 그대로다."""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import flow_view  # noqa: E402
import ui  # noqa: E402
from helpers import inline_assets  # noqa: E402
from test_shell_2308 import PHONE_TOUCH, PW, _blocks, _decls, _rule, needs_browser  # noqa: E402

HEAD_PHONE = "@media (max-width:1179px) and (pointer:coarse),(max-width:719.98px)"


# ── 마크업 ──────────────────────────────────────────────────────────────

ACTS = (("one", "하나", "history", "one"), ("three", "셋", "description", "three"), ("two", "둘", "edit", "/two"))


def test_page_without_acts_has_no_here_section():
    html = ui.page("제목", "몸", subtitle="가 · 나")
    assert html == ui.page("제목", "몸", subtitle="가 · 나", acts=())
    for word in ("topmore", "hasmore", "data-more", "fabhere", ui.SWIPE_JS_URL):
        assert word not in html, word
    assert '<div class="top"><label class="topmenu"' in html          # 종전 머리 글자 그대로(햄버거에 `data-pc` 만 붙었다)
    # 부제 뒤는 보는 저장소 이름표·「다른」 칩(이슈 #20179 판 4 작업 7), 그 뒤 감춰 둔 앱 이름표(이슈 #20594 판 2), 그 뒤 마킹
    assert '</p><button type="button" class="topscope"' in html
    assert f'hidden></button>{ui.app_name_html()}<button type="button" class="topmark tipdown"' in html
    assert ui.app_name_html().endswith(" hidden></span>")


def test_acts_leave_the_head_alone():
    """화면 동작은 머리에 단추를 세우지 않는다 — 머리 글자는 acts 가 있든 없든 같다."""
    def top(h):
        i = h.index('<div class="top"')
        return h[i:h.index("</div>", i)]
    assert top(ui.page("a.md", "몸", subtitle="가 · 나", acts=ACTS)) == top(ui.page("a.md", "몸", subtitle="가 · 나"))
    assert '<div class="top" data-recent="x">' in ui.page("a", "", recent="x", acts=ACTS)


def test_panel_page_has_no_acts():
    """패널(`chrome=0`)에는 떠 있는 메뉴가 없다 — 칸이 설 곳이 없다."""
    assert ui.page("a", "몸", acts=ACTS, chrome=False) == ui.page("a", "몸", chrome=False)


def test_slot_page_has_no_acts():
    """칸 모드(이슈 #20088)도 떠 있는 메뉴가 없다 — 칸은 마우스 창에서만 서고 거기서는 동작이 본문에 보인다."""
    ui.set_slot(True)
    try:
        assert ui.page("a", "몸", acts=ACTS) == ui.page("a", "몸")
    finally:
        ui.set_slot(False)


def test_subnav_adjacency_kept():
    html = ui.page("코드", "몸", active="/code", subtitle="가", acts=ACTS)
    top = html.index('<div class="top">')
    assert re.match(r'<div class="chips[^"]*"[^>]*data-subnav', html[html.index("</div>", top) + len("</div>"):])


# ── 꼴 ──────────────────────────────────────────────────────────────────

def test_head_phone_query():
    """두 줄 머리는 폰과 720px 미만 마우스 창이다. 머리 「더 보기」는 걷었다(이슈 #20111 판 3) — 폰 머리 오른쪽 자리는 다른 폭과 같다."""
    heads = _blocks(ui.CSS, HEAD_PHONE)
    assert len(heads) == 1
    assert _decls(heads[0], ".top")["flex-wrap"] == "wrap" and _decls(heads[0], ".top>.sub")["text-align"] == "left"
    assert ".topmore" not in ui.CSS and "hasmore" not in ui.CSS


def test_title_and_subtitle_one_line():
    h1, sub = _rule(ui.CSS, ".top h1"), _rule(ui.CSS, ".top>.sub")
    for d in (h1, sub):
        assert (d["white-space"], d["overflow"], d["text-overflow"], d["min-width"]) == ("nowrap", "hidden", "ellipsis", "0")
    assert (h1["font-size"], h1["font-weight"], h1["line-height"]) == ("max(20px, calc(20px * var(--uzr, 1)))", "600", "1.4")   # 쪽 제목 하한(이슈 #20317 판단 34)
    assert sub["font-size"] == "calc(12px * var(--uz, 1))" and sub["flex"] == "1 1 0"
    assert _rule(ui.CSS, ".sub")["color"] == "var(--muted)"
    # 폭마다 다른 제목 크기가 없다 — 폰 머리의 28px 상한(이슈 #20317 판단 34)만 다르고 그것도 100% 에서는 20px 로 같다
    assert [d for d in re.findall(r"font-size:([^;}]*)", "".join(re.findall(r"\n  \.top h1\{([^}]*)\}", ui.CSS)))] \
        == ["clamp(20px, calc(20px * var(--uzr, 1)), 28px)"]


def test_side_space_is_two_variables():
    """단추 자리는 `--tl`·`--tr` 두 변수다 — 폰 둘째 줄이 같은 값을 되돌려 머리 폭을 다 쓴다."""
    assert ".top{--tl:46px;--tr:92px;" in ui.CSS
    assert not re.search(r"\.top\{[^}]*padding-(left|right):(?!var\()", ui.CSS + ui.TEAM_CSS + ui.DESK_CSS)
    assert ":is(html.team,html.mine) .top{--tl:0px}" in ui.TEAM_CSS


# ── 브라우저 ────────────────────────────────────────────────────────────

LONG_T = "2026-12-03-team-shape-pan-b-server-module-그리고-아주-긴-한글-이름의-설계-문서-최종본.md"
LONG_S = "sample-repository · worktree-i2310-a-very-long-branch-name-for-the-header-subtitle · 26,328 B · 334줄"
BODY = ('<div class="card"><div class="acts" style="padding:24px">'
        '<span class="pad">빈 자리</span><a class="seg" href="/seg">코드</a>'
        '<span><a href="/one" data-pact="one">하나</a></span>'
        '<span><form method="post" action="/rv"><button data-pact="three">셋</button></form></span></div></div>')

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = { head: {} };
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 };
const b = await chromium.launch();
async function open(name, opts, posts){
  const ctx = await b.newContext(opts);
  await ctx.route('**/*', (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (req.method() === 'POST' && posts) posts.push(u.pathname);
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: u.pathname === '/code' ? P[name] : '<p>away</p>' });
  });
  await ctx.addInitScript(() => { try { localStorage.setItem('wd.recent',
    JSON.stringify([{ p: '/issues', t: '이슈' }, { p: '/merge', t: '아주 긴 이름의 최근 화면' }])); } catch (e) {} });
  const page = await ctx.newPage(); await page.goto(ORIGIN + '/code');
  return { ctx, page };
}
function head(){
  const R = (e) => { const r = e.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; };
  const top = document.querySelector('body > .top'), h1 = top.querySelector('h1'), sub = top.querySelector('p.sub');
  const seen = [...top.querySelectorAll('.topmenu,.topmark,.topsend,.topsearch,.recents')]
    .map((e) => [e.className.split(' ')[0], R(e)]).filter((x) => x[1].w > 0);
  const hit = (a, c) => a.w > 0 && c.w > 0 && a.l < c.r - .5 && c.l < a.r - .5 && a.t < c.b - .5 && c.t < a.b - .5;
  const cs = getComputedStyle(top), de = document.documentElement;
  /* 머리 칸끼리 겹침(이슈 #20441) — 잘려 안 보이는 칩은 세지 않고, 보이는 칩은 상자 안에 통째로 있어야 한다 */
  const kids = [...top.children].map((e) => [e.className.split(' ')[0] || e.tagName, R(e)]).filter((x) => x[1].w > 0 && x[1].h > 0), pairs = [];
  kids.forEach((x, i) => kids.slice(i + 1).forEach((y) => { if (hit(x[1], y[1])) pairs.push(x[0] + '×' + y[0]); }));
  const box = top.querySelector('.recents'), bb = box && R(box);
  const chips = box && [...box.querySelectorAll('.rchip')].map((a) => { const r = R(a);
    return r.t >= bb.b ? (a.closest('[inert]') ? 'out' : 'out-but-focusable') : r.r <= bb.r + .5 && !a.closest('[inert]') ? 'in' : 'cut'; });
  return { pairs, chips, h1full: h1.scrollWidth <= h1.clientWidth, over: de.scrollWidth - de.clientWidth, top: R(top), h1: R(h1), sub: sub && R(sub), lh: parseFloat(getComputedStyle(h1).lineHeight),
    subAlign: sub && getComputedStyle(sub).textAlign, seen: Object.fromEntries(seen), side: [cs.paddingLeft, cs.paddingRight],
    hits: seen.filter((x) => hit(x[1], R(h1)) || (sub && hit(x[1], R(sub)))).map((x) => x[0]) };
}
const W = { phone: PHONE, m640: { viewport: { width: 640, height: 800 } }, m900: { viewport: { width: 900, height: 800 } },
            m1280: { viewport: { width: 1280, height: 800 } } };
const TABS_W = [768, 1024, 1180, 1280, 1440, 1920];
const R = (e) => { if (!e) return null; const r = e.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; };
const fab = (page) => page.evaluate(() => {
  const q = (s) => document.querySelector(s), R = (e) => { if (!e) return null; const r = e.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; };
  const box = q('.fabacts'), cs = getComputedStyle(box);
  return { on: q('#fabtog').checked, vis: cs.visibility, state: history.state, hint: !q('.fabhint').hidden, vw: innerWidth,
    panel: R(box), main: R(q('label.fabmain')), sec: R(q('.secbtn')), nav: R(q('body > nav')),
    cells: [...box.querySelectorAll('.fabhere .fabact')].map((c) => c.querySelector('.fabn').textContent),
    any: [...box.querySelectorAll('.fabany .fabact')].filter((c) => c.getClientRects().length).map((c) => c.querySelector('.fabn').textContent),
    cellH: Math.min(...[...box.querySelectorAll('.fabcells .fabact')].filter((c) => c.getClientRects().length).map((c) => c.getBoundingClientRect().height)) };
});
/* 굴리지 않는 누른 채 밀기 — 손가락을 ＋ 에서 누르고(판이 바로 펴진다) 칸 한가운데까지 끌어 뗀다 */
const slide = (page, sel) => page.evaluate((sel) => {
  const m = document.querySelector('label.fabmain'), a = m.getBoundingClientRect(), o = { bubbles: true, isPrimary: true, pointerId: 7, pointerType: 'touch' };
  m.dispatchEvent(new PointerEvent('pointerdown', { ...o, clientX: a.left + 20, clientY: a.top + 20 }));
  return new Promise((ok) => setTimeout(() => {
    const c = document.querySelector(sel).getBoundingClientRect(), x = c.left + c.width / 2, y = c.top + c.height / 2;
    document.dispatchEvent(new PointerEvent('pointermove', { ...o, clientX: a.left + 10, clientY: a.top - 20 }));
    document.dispatchEvent(new PointerEvent('pointermove', { ...o, clientX: x, clientY: y }));
    const hov = document.querySelector(sel).classList.contains('hov');
    document.dispatchEvent(new PointerEvent('pointerup', { ...o, clientX: x, clientY: y }));
    ok(hov);
  }, 350));
}, sel);
try {
  for (const w of TABS_W) { const { ctx, page } = await open('tabs', { viewport: { width: w, height: 800 } });
    await page.waitForTimeout(100); out.head['tabs_' + w] = await page.evaluate(head); await ctx.close(); }
  for (const name of Object.keys(P)) for (const [k, o] of Object.entries(W)) {
    const { ctx, page } = await open(name, o); out.head[name + '_' + k] = await page.evaluate(head); await ctx.close(); }
  /* 폰 떠 있는 메뉴(이슈 #20111 판 3) — 탭으로 펴고 닫기, 뒤로 가기, 칸 누름, 누른 채 밀기 */
  const posts = [], { ctx, page } = await open('long', PHONE, posts);
  out.fab = { closed: await fab(page) };
  await page.tap('label.fabmain'); await page.waitForTimeout(400); out.fab.open = await fab(page);
  await page.tap('label.fabmain'); await page.waitForTimeout(400); out.fab.shut = await fab(page);
  await page.tap('label.fabmain'); await page.waitForTimeout(400); await page.goBack(); await page.waitForTimeout(300);
  out.fab.back = { ...(await fab(page)), url: page.url() };
  await page.tap('label.fabmain'); await page.waitForTimeout(400);
  await page.tap('.fabhere [data-fk="two"]'); await page.waitForURL('**/two'); out.fab.two = true;
  await page.goBack(); await page.waitForURL('**/code'); await page.waitForTimeout(200);
  out.fab.hintAfter = (await fab(page)).hint === false && await page.evaluate(() => localStorage.getItem('wd.fab.hint'));
  out.fab.hov = await slide(page, '.fabhere [data-fk="three"]'); await page.waitForURL('**/rv'); out.fab.posts = posts.filter((p) => p === '/rv');
  await page.goto(ORIGIN + '/code'); await page.waitForTimeout(200);
  out.fab.stay = await page.evaluate(() => {   /* 그냥 떼면 펴진 채, 판 밖에서 떼면 닫힌다 */
    const m = document.querySelector('label.fabmain'), a = m.getBoundingClientRect(), o = { bubbles: true, isPrimary: true, pointerId: 8, pointerType: 'touch' };
    m.dispatchEvent(new PointerEvent('pointerdown', { ...o, clientX: a.left + 20, clientY: a.top + 20 }));
    document.dispatchEvent(new PointerEvent('pointerup', { ...o, clientX: a.left + 20, clientY: a.top + 20 }));
    const stay = document.getElementById('fabtog').checked;
    m.dispatchEvent(new PointerEvent('pointerdown', { ...o, pointerId: 9, clientX: a.left + 20, clientY: a.top + 20 }));
    document.dispatchEvent(new PointerEvent('pointermove', { ...o, pointerId: 9, clientX: 20, clientY: 300 }));
    document.dispatchEvent(new PointerEvent('pointerup', { ...o, pointerId: 9, clientX: 20, clientY: 300 }));
    return { stay, away: document.getElementById('fabtog').checked };
  });
  await ctx.close();
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """브라우저 한 번에 모든 장면을 돈다 — 시험들이 결과를 나눠 읽는다."""
    mp = pytest.MonkeyPatch()
    try:
        for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
            mp.setattr(ui, name, getattr(ui, name))
        ui.set_mine(())
        kw = {"active": "/code", "subtitle": LONG_S, "acts": ACTS}
        pages = {"long": ui.page(LONG_T, BODY, **kw), "short": ui.page("코드", BODY, active="/code", subtitle="가 · 나"),
                 "nosub": ui.page("코드", BODY, active="/code"), "panel": ui.page(LONG_T, BODY, chrome=False, **kw)}
        # 이슈 화면 머리 — 탭 넷과 「안 정함」, 최근 칩이 한 줄에 선다(이슈 #20441)
        pages["tabs"] = ui.page("이슈", BODY, active="/code", subtitle="고정 7 · 내 차례 0 · 진행 중 7 · 예약 5",
                                head_tabs=flow_view.tabs_html({}, "work"), head_end=flow_view.unpicked_link(None, 12, "", 2))
        ui.set_mine(("/", "/issues", "/code"))
        pages["mine"] = ui.page(LONG_T, BODY, **kw)
        ui.set_mine(())
        pages = {k: inline_assets(v) for k, v in pages.items()}
    finally:
        mp.undo()
    ui.set_slot(True)                                                  # 한 창 여러 칸의 칸(이슈 #20088)
    try:
        pages["slot"] = inline_assets(ui.page(LONG_T, BODY, active="/code", subtitle=LONG_S, acts=ACTS))
    finally:
        ui.set_slot(False)
    d = tmp_path_factory.mktemp("head2310")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    js = d / "head.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(d / "pages.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
@pytest.mark.parametrize("w", ["phone", "m640", "m900", "m1280"])
@pytest.mark.parametrize("name", ["long", "short", "nosub", "panel", "mine"])
def test_title_stays_on_one_line_and_nothing_overlaps(run, name, w):
    m = run["head"][f"{name}_{w}"]
    assert m["over"] == 0 and m["hits"] == []
    assert abs(m["h1"]["h"] - m["lh"]) < 1 and m["h1"]["w"] > 30
    if m["sub"]:
        assert m["sub"]["h"] < 24                                      # 부제도 한 줄


@needs_browser
@pytest.mark.parametrize("w", [768, 1024, 1180, 1280, 1440, 1920])
def test_tabbed_head_keeps_the_title_and_drops_chips_whole(run, w):
    """탭이 선 머리(이슈 #20441) — 자리가 모자라면 최근 칩이 통째로 빠지고(키보드에서도 빠진다) 제목은 다 보이며 어느 칸도 안 겹친다."""
    m = run["head"][f"tabs_{w}"]
    assert m["over"] == 0 and m["pairs"] == [] and m["h1full"] and m["h1"]["w"] > 30
    assert set(m["chips"]) <= {"in", "out"} and m["chips"] == sorted(m["chips"])      # 앞 칩부터 남는다
    if w == 1920:
        assert m["chips"] == ["in"]                                   # 「이슈」 칩은 지금 화면 이름과 같아 안 선다
    if w == 1024:
        assert "out" in m["chips"]                                     # 모자란 폭을 실제로 잰다 — 1180 은 검색 칸을 걷어(이슈 #20278) 자리가 넉넉하다


@needs_browser
@pytest.mark.parametrize("name", ["long", "short", "panel", "mine"])
def test_subtitle_takes_its_own_row_only_on_the_phone_head(run, name):
    """폰과 720px 미만 마우스 창 — 부제가 단추 아래 줄에서 머리 폭을 다 쓰고 왼쪽 맞춤이다. 그 위 폭은 제목과 같은 줄."""
    for w in ("phone", "m640"):
        m = run["head"][f"{name}_{w}"]
        # 폰 머리에는 단추가 없다(이슈 #20111 판 4 결정 45) — 그때는 제목 아래 줄이다
        assert m["sub"]["t"] >= max([x["b"] for x in m["seen"].values()] + [m["h1"]["b"]]) and m["subAlign"] == "left"
        assert (w == "phone") == (not m["seen"])
        assert abs(m["sub"]["l"] - m["top"]["l"]) < 1 and abs(m["sub"]["r"] - m["top"]["r"]) < 1
    for w in ("m900", "m1280"):
        m = run["head"][f"{name}_{w}"]
        assert m["top"]["h"] <= 42 and m["sub"]["t"] < m["h1"]["b"]


@needs_browser
def test_slot_head_keeps_the_whole_subtitle(run):
    """칸은 머리 왼쪽 자리(햄버거)를 비운다 — 폰 꼴 부제가 그 값을 되돌리다 화면 밖으로 나가지 않는다(리뷰 Important 1)."""
    m = run["head"]["slot_m640"]
    assert m["side"][0] == "0px" and abs(m["sub"]["l"] - m["top"]["l"]) < 1 and m["over"] == 0
    assert run["head"]["slot_m900"]["side"][0] == "0px"


@needs_browser
def test_no_subtitle_leaves_no_second_row(run):
    assert [run["head"][f"nosub_{w}"]["top"]["h"] for w in ("phone", "m640", "m900", "m1280")] == [38, 38, 38, 42]


@needs_browser
def test_side_space_matches_the_buttons(run):
    """여백 계산값 — 화면 동작(`acts`)이 있어도 폰 머리에 단추가 늘지 않는다(이슈 #20111 판 3). 폰 머리는 오른쪽 단추를 다 걷어
    자리도 비운다(판 4 결정 45). 마우스 화면은 조수 머리 단추(`.topsec`) 몫만큼 오른쪽이 넓다(이슈 #20278 — 폭마다 같은 「그림 +
    조수」 72px 와 틈 8px). 검색은 돋보기 하나라 패널도 92px 다. 패널에는 조수 단추가 없다."""
    side = {k: m["side"] for k, m in run["head"].items()}
    assert side["short_phone"] == side["panel_phone"] == side["long_phone"] == side["mine_phone"] == ["0px", "0px"]
    assert side["panel_m640"] == ["0px", "92px"]
    assert side["mine_m900"] == ["0px", "172px"]
    assert side["long_m640"] == side["long_m900"] == ["46px", "172px"]
    assert side["long_m1280"] == ["0px", "172px"] and side["panel_m1280"] == ["0px", "92px"]


@needs_browser
def test_phone_floating_menu_shape(run):
    """두 단추 꼴(시안 4.0) — 조수 단추는 하단 줄 오른쪽 끝 56x48, ＋ 는 48x48 로 오른쪽 8·하단 줄에서 12px 위. 판은 폭 328, 오른쪽
    8, 여는 단추에서 8px 위이고 칸 높이 60. 절은 「어디서나」(내 메뉴가 없으면 「검색」까지 — 맨위로는 칸 뒤 `.fabrare`, 이슈 #20679)와 「이 화면」(acts 차례)."""
    f = run["fab"]
    c, o = f["closed"], f["open"]
    assert (c["on"], c["vis"]) == (False, "hidden")
    assert (c["sec"]["w"], c["sec"]["h"]) == (56, 48) and abs(c["vw"] - c["sec"]["r"] - 4) < 1
    assert (c["main"]["w"], c["main"]["h"]) == (48, 48) and abs(c["vw"] - c["main"]["r"] - 8) < 1
    assert abs(c["nav"]["t"] - c["main"]["b"] - 12) < 1.5
    assert (o["on"], o["vis"], o["state"], o["hint"]) == (True, "visible", {"fab": 1}, True)
    assert abs(o["panel"]["w"] - 328) < 1 and abs(o["vw"] - o["panel"]["r"] - 8) < 1 and abs(o["main"]["t"] - o["panel"]["b"] - 8) < 1
    # DOM 차례다 — 저장소 칸은 메뉴 시트로 옮겼고(이슈 #20679) 인박스 칸은 여기서 CSS 가 감춘다
    assert [x.strip() for x in o["any"]] == ["저장소 전체", "새 이슈", "새 대화", "인박스에 던지기", "화면 보내기", "통합 검색"]      # 보이는 칸만 잰다
    assert o["cells"] == ["둘", "셋", "하나"]      # 첫째가 오른쪽 끝이다(이슈 #20679)
    assert o["cellH"] >= 60


@needs_browser
def test_phone_floating_menu_hands(run):
    """누름 — ＋ 다시 누르면 닫고 기록 칸을 걷는다, 기기의 뒤로는 판만 닫는다, 칸은 판을 닫고 그 일을 한다(주소 칸·본문을 대신
    누르는 칸), 누른 채 밀어 칸 위에서 떼면 그 칸, 그냥 떼면 펴진 채, 판 밖에서 떼면 닫는다. 처음 안내는 칸을 누르면 다시 안 선다."""
    f = run["fab"]
    assert (f["shut"]["on"], f["shut"]["state"]) == (False, None)
    assert f["back"]["on"] is False and f["back"]["url"].endswith("/code")
    assert f["two"] is True and f["hintAfter"] == "1"
    assert f["hov"] is True and f["posts"] == ["/rv"]                  # 본문의 폼 단추가 한 번 눌린다
    assert f["stay"] == {"stay": True, "away": False}
