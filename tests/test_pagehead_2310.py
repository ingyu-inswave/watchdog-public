"""쪽 머리(이슈 #2310 판 1, 시안 C 판단 1·2·3·17) — 제목 한 줄, 폰은 부제가 아래 줄, 화면 동작은 「더 보기」 판.

꼴은 CSS 질의가 정하므로 규칙 본문을 질의 블록째 읽고, 줄 수·겹침·판 동작은 진짜 브라우저(Playwright)로 잰다. 쪽은 `ui.page` 가
그린 그대로다."""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import ui  # noqa: E402
from helpers import inline_assets  # noqa: E402
from test_shell_2308 import PHONE_TOUCH, PW, _blocks, _decls, _rule, needs_browser  # noqa: E402

HEAD_PHONE = "@media (max-width:1179px) and (pointer:coarse),(max-width:719.98px)"


# ── 마크업 ──────────────────────────────────────────────────────────────

def test_page_without_more_is_byte_identical():
    html = ui.page("제목", "몸", subtitle="가 · 나")
    assert html == ui.page("제목", "몸", subtitle="가 · 나", more="")
    for word in ("topmore", "hasmore", "data-more", ui.TOPMORE_JS_URL, ui.SWIPE_JS_URL):
        assert word not in html, word
    assert '<div class="top"><label class="topmenu"' in html          # 종전 머리 글자 그대로
    assert '</p><button type="button" class="topmark tipdown"' in html


def test_page_more_button():
    html = ui.page("a.md", "몸", subtitle="가 · 나", more="파일 <동작>")
    assert html.count("data-more-open") == 1
    btn = re.search(r'<button type="button" class="topmore tipdown"[^>]*>.*?</button>(?=<button type="button" class="topmark)',
                    html).group(0)
    assert 'data-more-open aria-haspopup="dialog" aria-label="더 보기 — 파일 &lt;동작&gt;"' in btn
    assert ui.tip("더 보기 — 파일 <동작>") in btn and ui.icon("more_horiz") in btn
    assert '<div class="top hasmore">' in html
    at = [html.index(f'<script src="{u}"></script>')
          for u in (ui.SHELL_JS_URL, ui.SHEET_JS_URL, ui.SWIPE_JS_URL, ui.TOPMORE_JS_URL)]
    assert at == sorted(at)                                            # 셸 → 시트 → 밀기 엔진 → 더 보기
    assert '<div class="top hasmore" data-recent="x">' in ui.page("a", "", recent="x", more="동작")


def test_panel_page_has_no_more_button():
    """패널(`chrome=0`)에는 시트 껍데기가 없어 판이 열릴 곳이 없다 — 눌러도 안 열리는 단추를 세우지 않는다."""
    assert ui.page("a", "몸", more="파일 동작", chrome=False) == ui.page("a", "몸", chrome=False)


def test_slot_page_has_no_more_button():
    """칸 모드(이슈 #20088)도 시트 껍데기가 없다 — 칸은 마우스 창에서만 서고 거기서는 동작이 본문에 보인다."""
    ui.set_slot(True)
    try:
        assert ui.page("a", "몸", more="파일 동작") == ui.page("a", "몸")
    finally:
        ui.set_slot(False)


def test_subnav_adjacency_kept():
    html = ui.page("코드", "몸", active="/code", subtitle="가", more="파일 동작")
    top = html.index('<div class="top hasmore">')
    assert re.match(r'<div class="chips[^"]*"[^>]*data-subnav', html[html.index("</div>", top) + len("</div>"):])


# ── 꼴 ──────────────────────────────────────────────────────────────────

def test_head_phone_query():
    """두 줄 머리는 폰과 720px 미만 마우스 창, 「더 보기」 단추는 폰 판정에서만(시트가 서는 폭과 같다)."""
    heads = _blocks(ui.CSS, HEAD_PHONE)
    assert len(heads) == 1
    assert _decls(heads[0], ".top")["flex-wrap"] == "wrap" and _decls(heads[0], ".top>.sub")["text-align"] == "left"
    phone = "".join(_blocks(ui.CSS, PHONE_TOUCH))
    assert _rule(ui.CSS, ".topmore")["display"] == "none"
    for rule in (".topmore{display:flex}", ".top.hasmore{--tr:138px}"):
        assert ui.CSS.count(rule) == 1 and rule in phone, rule


def test_title_and_subtitle_one_line():
    h1, sub = _rule(ui.CSS, ".top h1"), _rule(ui.CSS, ".top>.sub")
    for d in (h1, sub):
        assert (d["white-space"], d["overflow"], d["text-overflow"], d["min-width"]) == ("nowrap", "hidden", "ellipsis", "0")
    assert (h1["font-size"], h1["font-weight"], h1["line-height"]) == ("20px", "600", "1.4")
    assert sub["font-size"] == "12px" and sub["flex"] == "1 1 0"
    assert _rule(ui.CSS, ".sub")["color"] == "var(--muted)"
    assert "font-size" not in "".join(re.findall(r"\n  \.top h1\{([^}]*)\}", ui.CSS))     # 폭마다 다른 제목 크기가 없다


def test_side_space_is_two_variables():
    """단추 자리는 `--tl`·`--tr` 두 변수다 — 폰 둘째 줄이 같은 값을 되돌려 머리 폭을 다 쓴다."""
    assert ".top{--tl:46px;--tr:92px;" in ui.CSS
    assert not re.search(r"\.top\{[^}]*padding-(left|right):(?!var\()", ui.CSS + ui.TEAM_CSS + ui.DESK_CSS)
    assert ":is(html.team,html.mine) .top{--tl:0px}" in ui.TEAM_CSS


# ── 브라우저 ────────────────────────────────────────────────────────────

LONG_T = "2026-12-03-team-shape-pan-b-server-module-그리고-아주-긴-한글-이름의-설계-문서-최종본.md"
LONG_S = "sample-repository · worktree-i2310-a-very-long-branch-name-for-the-header-subtitle · 26,328 B · 334줄"
BODY = ('<div class="card"><div class="acts" data-more-src="f" style="padding:24px">'
        '<b hidden data-more-t>a.md</b><span hidden data-more-m>main · 12 B</span>'
        '<span class="pad">빈 자리</span><a class="seg" href="/seg">코드</a>'
        '<span data-more-i><a href="/one">하나</a><a href="/two" hidden>둘</a></span>'
        '<span data-more-i><a href="/three">셋</a><form method="post" action="/rv"><button>넷</button></form>'
        '<style>.zz{color:red}</style></span></div></div>')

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
  const seen = [...top.querySelectorAll('.topmenu,.topmore,.topmark,.topsend,.topsearch,.recents')]
    .map((e) => [e.className.split(' ')[0], R(e)]).filter((x) => x[1].w > 0);
  const hit = (a, c) => a.w > 0 && c.w > 0 && a.l < c.r - .5 && c.l < a.r - .5 && a.t < c.b - .5 && c.t < a.b - .5;
  const cs = getComputedStyle(top), de = document.documentElement;
  return { over: de.scrollWidth - de.clientWidth, top: R(top), h1: R(h1), sub: sub && R(sub), lh: parseFloat(getComputedStyle(h1).lineHeight),
    subAlign: sub && getComputedStyle(sub).textAlign, seen: Object.fromEntries(seen), side: [cs.paddingLeft, cs.paddingRight],
    hits: seen.filter((x) => hit(x[1], R(h1)) || (sub && hit(x[1], R(sub)))).map((x) => x[0]) };
}
const W = { phone: PHONE, m640: { viewport: { width: 640, height: 800 } }, m900: { viewport: { width: 900, height: 800 } },
            m1280: { viewport: { width: 1280, height: 800 } } };
const settle = (page) => page.waitForFunction(() => { const s = document.querySelector('.sheet');
  return s.classList.contains('on') && s.getAnimations().length === 0; });
const isOn = (page) => page.evaluate(() => document.querySelector('.sheet').classList.contains('on'));
try {
  for (const name of Object.keys(P)) for (const [k, o] of Object.entries(W)) {
    const { ctx, page } = await open(name, o); out.head[name + '_' + k] = await page.evaluate(head); await ctx.close(); }
  const posts = [], { ctx, page } = await open('long', PHONE, posts);
  await page.tap('[data-more-src] .pad'); await page.waitForTimeout(150); out.tapBody = await isOn(page);
  /* 길게 누르기(엔진 T.hold 500ms) — 떼지 않고 기다린다 */
  await page.evaluate(() => { const e = document.querySelector('[data-more-src] .seg'), r = e.getBoundingClientRect();
    e.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, isPrimary: true, pointerId: 5, pointerType: 'touch',
                                                      clientX: r.left + 3, clientY: r.top + 3 })); });
  await page.waitForTimeout(700); out.holdBody = await isOn(page);
  const openIt = async () => { await page.tap('[data-more-open]'); await settle(page); };
  await page.goto(ORIGIN + '/code'); await openIt();
  out.sheet = await page.evaluate(() => { const s = document.querySelector('.sheet'), t = s.querySelector('.sd-t');
    const rows = [...s.querySelectorAll('.sd-acts.sd-lines > *')];
    return { label: s.getAttribute('aria-label'), title: t.textContent, titleShown: !t.hidden && t.getBoundingClientRect().height > 0,
      meta: s.querySelector('.sd-m').textContent, rows: rows.map((r) => r.textContent),
      minH: Math.min(...rows.map((r) => r.getBoundingClientRect().height)) }; });
  out.hit = await page.evaluate(() => { const e = document.querySelector('.topmore'), c = getComputedStyle(e, '::before');
    return [parseFloat(c.width), parseFloat(c.height)]; });
  await page.tap('.sheet .sd-line:text-is("넷")'); await page.waitForURL('**/rv'); out.posts = posts;
  await page.goto(ORIGIN + '/code'); await openIt();
  await page.tap('.sheet .sd-line:text-is("둘")'); await page.waitForURL('**/two'); out.two = true;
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
        kw = {"active": "/code", "subtitle": LONG_S, "more": "파일 동작"}
        pages = {"long": ui.page(LONG_T, BODY, **kw), "short": ui.page("코드", BODY, active="/code", subtitle="가 · 나"),
                 "nosub": ui.page("코드", BODY, active="/code"), "panel": ui.page(LONG_T, BODY, chrome=False, **kw)}
        ui.set_mine(("/", "/issues", "/code"))
        pages["mine"] = ui.page(LONG_T, BODY, **kw)
        ui.set_mine(())
        pages = {k: inline_assets(v) for k, v in pages.items()}
    finally:
        mp.undo()
    ui.set_slot(True)                                                  # 한 창 여러 칸의 칸(이슈 #20088)
    try:
        pages["slot"] = inline_assets(ui.page(LONG_T, BODY, active="/code", subtitle=LONG_S, more="파일 동작"))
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
@pytest.mark.parametrize("name", ["long", "short", "panel", "mine"])
def test_subtitle_takes_its_own_row_only_on_the_phone_head(run, name):
    """폰과 720px 미만 마우스 창 — 부제가 단추 아래 줄에서 머리 폭을 다 쓰고 왼쪽 맞춤이다. 그 위 폭은 제목과 같은 줄."""
    for w in ("phone", "m640"):
        m = run["head"][f"{name}_{w}"]
        assert m["sub"]["t"] >= max(x["b"] for x in m["seen"].values()) and m["subAlign"] == "left"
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
    """여백 계산값은 종전과 같고 폰의 `hasmore` 만 단추 하나(46px)를 더 비운다. 「더 보기」는 폰에서만 보인다."""
    side = {k: m["side"] for k, m in run["head"].items()}
    assert side["short_phone"] == side["panel_phone"] == side["panel_m640"] == side["mine_m900"] == ["0px", "92px"]
    assert side["long_phone"] == side["mine_phone"] == ["0px", "138px"]
    assert side["long_m640"] == side["long_m900"] == ["46px", "92px"]
    assert side["long_m1280"] == side["panel_m1280"] == ["0px", "294px"]
    assert {k for k, m in run["head"].items() if "topmore" in m["seen"]} == {"long_phone", "mine_phone"}


@needs_browser
def test_more_button_opens_the_sheet_with_every_action_in_order(run):
    s = run["sheet"]
    assert (s["title"], s["meta"], s["label"]) == ("a.md", "main · 12 B", "파일 동작")
    assert s["titleShown"]                                             # 출처의 `hidden` 이 판 제목까지 숨기지 않는다
    assert s["rows"] == ["하나", "둘", "셋", "넷"] and s["minH"] >= 44   # 문서 순서, hidden 도, <style> 은 줄이 아니다
    assert min(run["hit"]) >= 44                                       # 단추는 38px 이지만 누르는 자리는 44px 이상
    assert run["two"] is True and run["posts"].count("/rv") == 1       # 원래 링크·폼이 한 번 눌린다(셸이 보내는 POST 는 뺀다)


@needs_browser
def test_only_the_button_opens_the_sheet(run):
    """판의 출처(`[data-more-src]`)는 목록 행이 아니다 — 그 자리를 누르거나 안의 링크를 길게 눌러도 판이 안 열린다."""
    assert run["tapBody"] is False and run["holdBody"] is False
