"""보기 설정 입구와 판(이슈 #20317 작업 4, 시안 판단 10·11·12·15·26·30·39, 4절 뼈대).

입구 셋 — 레일·드로어 바닥 묶음 맨 위 줄(`ui._view_row`), 폰 메뉴 시트 「보는 저장소」 바로 위 줄(`web/sheet.js` `viewHtml`), 판
(`web/view.js` `openPanel`). 마크업·CSS·견본 표는 글자로 재고, 판의 동작(자리·키보드 걷기·실패 줄·꼬리 글·폰 시트 뒤로 가기)은 진짜
브라우저로 잰다(Playwright 가 없으면 건너뛴다)."""
import json
import os
import re
import shutil
import subprocess

import pytest

import config
import hotkeys
import ui
import view
from helpers import inline_assets, media_block

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _drawer(on=True):
    ui.set_hotkeys(hotkeys.factory(), on)
    try:
        return ui.drawer("/")
    finally:
        ui.set_hotkeys(hotkeys.factory(), True)


def _feet(html):
    return html[html.index('<div class="drfeet">'):html.index("</aside>")]


def test_rail_foot_view_row_first(monkeypatch):
    """바닥 묶음 차례: 보기 설정 → 이 화면 단축키 → 레일 접기. 단축키를 꺼도 보기 설정 줄은 선다."""
    monkeypatch.setattr(config, "BASE_PATH", "")
    for on in (True, False):
        f = _feet(_drawer(on))
        assert f.startswith('<div class="drfeet"><button class="drfoot drview"'), on
        assert f.index('class="drfoot drview"') < f.index('<a class="drfoot') < f.index('<button class="dfold"'), on
        assert f.count("data-view-open") == 1, on


def test_rail_view_row_icon_and_label(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    f = _feet(_drawer())
    row = f[f.index("<button class=\"drfoot drview\""):f.index("</button>") + 9]
    assert ui.icon("tune") in row and '<span class="lb">보기 설정</span>' in row
    assert '<span class="dvv" data-view-sum>100% · 기본</span>' in row
    assert 'aria-haspopup="dialog"' in row and 'aria-expanded="false"' in row and 'type="button"' in row
    # 접힌 레일은 아이콘만 — 툴팁이 값을 잇는다(판단 39)
    assert 'title="보기 설정 — 100% · 기본 (관제소 전체)"' in row and 'data-tip="보기 설정 — 100% · 기본 (관제소 전체)"' in row
    assert ">report_problem</span>" in row                       # 남기기 실패 표시(판단 26) — CSS 가 `vbad` 일 때만 보인다
    assert "ditem" not in row                                    # 화면 칸이 아니다(글자 표·표지·폰 시트가 a.ditem 을 센다)


def test_rail_view_row_shows_the_bound_value(monkeypatch):
    """꼬리 글은 이 요청의 보기 값(데스크톱 크기)이다 — 스크립트가 실리기 전에도 지금 값이 보인다."""
    monkeypatch.setattr(config, "BASE_PATH", "")
    ui.bind_request_view({"theme": "term-dark", "fz_desk": 16, "fz_phone": 20, "at": "", "unset": ()})
    try:
        assert '<span class="dvv" data-view-sum>114% · 터미널 어두움</span>' in _feet(_drawer())
    finally:
        ui.clear_request_view()


def test_menu_sheet_row_above_scope():
    """폰 메뉴 시트 — 보는 저장소 줄이 서는 자리마다 그 바로 앞에 보기 설정 줄이 선다. 세 시트는 바닥 두 줄(`footRows`), 내 메뉴 시트는
    「보기·고치기」 탭(`stageHtml`, 이슈 #20677)이다."""
    js = ui.SHEET_JS
    assert js.count("footRows()") == 4 and js.count("scopeHtml()") == 3          # footRows: 정의 하나 + 부르는 곳 셋 · scopeHtml: 정의 하나 + footRows 안 + 내 메뉴 탭
    assert "if (smTab === 'fn') return viewHtml() + scopeHtml() + renHtml(" in js
    assert "function footRows(){ return viewHtml() + scopeHtml(); }" in js
    body = js[js.index("function viewHtml(){"):js.index("function footRows")]
    for s in ('class="sscope sview', "data-view-open", 'aria-haspopup="dialog"', "ic('tune')", "보기 설정", "data-view-sum",
              "v.sum()", "ic('chevron_right')", "report_problem"):
        assert s in body, s


def test_drawer_order_below_1180():
    """1180 밑 마우스 창 드로어에 보기 설정·단축키 줄이 서고, 레일 접기는 숨은 그대로다(1180 블록만 켠다). 터치 폰엔 없다."""
    css = ui.CSS
    desk = css.index("@media (min-width:1180px){")
    assert "\n.drfoot{display:none}" in css[:desk] and "\n.dfold{display:none}" in css[:desk]
    block = media_block(css, "@media (max-width:1179px) and (pointer:fine){")
    assert ".drfoot{display:flex" in block and ".dfold" not in block
    assert css.index("@media (max-width:1179px) and (pointer:fine){") > css.index("\n.drfoot{display:none}")


def test_icons_held():
    held = set(open(os.path.join(ROOT, "assets", "msr-icons.txt"), encoding="utf-8").read().split())
    used = {"tune", "report_problem", "chevron_right", "chevron_left", "close", "remove", "add", "check"}
    assert used <= held, used - held
    for name in used - {"tune", "chevron_right"}:
        assert f"'{name}'" in ui.VIEW_JS or f">{name}<" in ui.VIEW_JS, name


def _palette(css, head):
    i = css.index(head)
    body = css[i + len(head):css.index("}", i)]
    return {k: v.strip() for k, v in re.findall(r"(--[\w-]+):\s*([^;]+)", body)}


def test_swatches_match_palettes():
    """견본 표(`.vsw[data-sw=…]`)는 팔레트의 --surface·--text·--accent 그대로다 — 팔레트를 고치면 여기서 빨개진다."""
    css = ui.CSS
    want = {"light": _palette(css, ":root{"), "dark": _palette(css, ":root[data-scheme=dark]{")}
    for v, _n in view.THEMES[1:]:
        want[v] = _palette(css, f":root[data-theme={v}]{{")
    for k, p in want.items():
        sw = _palette(css, f".vsw[data-sw={k}]{{")
        assert (sw["--sb"], sw["--st"], sw["--sa"]) == (p["--surface"], p["--text"], p["--accent"]), k
    # 판은 테마 열 개를 다 그린다 — 기본은 밝음·어두움 두 칸
    assert "swatch('light') + swatch('dark')" in ui.VIEW_JS


# ── 진짜 브라우저 ─────────────────────────────────────────────────────────────

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

_LIVE = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
let saveStatus = 204, saves = [];   // 남았다는 답은 빈 204 하나다(`settings_page.LIVE_MARKER`)
const b = await chromium.launch();
async function open(name, opts){
  const ctx = await b.newContext(opts);
  await ctx.route('**/*', (route) => { const u = new URL(route.request().url()), r = route.request();
    if (u.pathname === '/settings/save') { saves.push(r.postData()); return route.fulfill({ status: saveStatus, body: '' }); }
    if (u.pathname === '/inbox') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P[name] });
    return route.fulfill({ status: 404, body: '' }); });
  const page = await ctx.newPage(); await page.goto(ORIGIN + '/inbox');
  return { ctx, page };
}
const focused = (page) => page.evaluate(() => { const a = document.activeElement;
  return { label: a.getAttribute('aria-label') || a.textContent.trim(), checked: a.getAttribute('aria-checked'), cls: a.className }; });
/* 드로어가 다 미끄러져 들어올 때까지 — 들어오는 첫 그림에는 아직 visibility:hidden 이라 포커스를 못 받는다 */
const still = (page) => page.waitForFunction(() => !document.querySelector('aside.drawer').getAnimations().length);
const sum = (page) => page.$$eval('[data-view-sum]', (els) => els.map((e) => e.textContent));
const geo = (page) => page.evaluate(() => { const p = document.querySelector('.vpop'), r = document.querySelector('.drview');
  if (!p) return null; const a = p.getBoundingClientRect(), o = r.getBoundingClientRect(), d = document.querySelector('aside.drawer');
  return { left: Math.round(a.left), top: Math.round(a.top), bottom: Math.round(a.bottom), rowBottom: Math.round(o.bottom), side: d.offsetLeft + d.offsetWidth, rowW: Math.round(o.width),
           role: p.getAttribute('role'), name: p.getAttribute('aria-label') }; });
try {
  { const { ctx, page } = await open('desk', { viewport: { width: 1280, height: 800 } });
    const d = out.desk = {};
    d.sum0 = await sum(page);
    await page.focus('.drview'); await page.keyboard.press('Enter');
    d.geo = await geo(page);
    d.expanded = await page.getAttribute('.drview', 'aria-expanded');
    d.walk = [await focused(page)];
    for (const k of ['Tab', 'Tab', 'Tab', 'Tab', 'Tab', 'Tab', 'Tab', 'ArrowDown']) { await page.keyboard.press(k); d.walk.push(await focused(page)); }
    d.themeAfterDown = await page.getAttribute('html', 'data-theme');
    d.sumAfterDown = await sum(page);
    await page.keyboard.press('End'); d.walk.push(await focused(page));
    await page.keyboard.press('Home'); d.walk.push(await focused(page));
    d.radios = await page.$$eval('.vpop [data-vtheme]', (els) => els.map((e) => [e.getAttribute('aria-label'), e.getAttribute('aria-checked'), e.tabIndex]));
    d.buttons = await page.$$eval('.vpop [data-vstep]', (els) => els.map((e) => e.getAttribute('aria-label')));
    d.dev = await page.textContent('.vpop [data-vdev]');
    d.link = await page.getAttribute('.vpop a.vgo', 'href');
    d.vstatHidden = await page.$eval('.vpop [data-vstat]', (e) => e.hidden);
    await page.keyboard.press('Escape');
    d.afterEsc = { pop: await page.$('.vpop') !== null, focus: await focused(page), expanded: await page.getAttribute('.drview', 'aria-expanded') };
    /* 크기 — 크게 누르면 114%, 백분율은 기본으로 */
    await page.click('.drview'); await page.click('.vpop [data-vstep="1"]');
    d.bigger = { sum: await sum(page), pct: await page.textContent('.vpop [data-vpct]'), fz: await page.evaluate(() => document.documentElement.style.getPropertyValue('--fz')) };
    await page.click('.vpop [data-vpct]'); d.reset = await page.textContent('.vpop [data-vpct]');
    /* 판 밖 누름은 닫는다 */
    await page.mouse.click(900, 400); d.outside = await page.$('.vpop') !== null;
    /* 남기기 실패(판단 26) — 상태 줄·「다시 남기기」·줄 꼬리 표시, 다시 남기면 걷힌다 */
    saveStatus = 500; await page.click('.drview'); await page.click('.vpop [data-vtheme="term-paper"]');
    await page.waitForFunction(() => !document.querySelector('.vpop [data-vstat]').hidden);
    d.fail = { text: await page.textContent('.vpop [data-vstat]'), role: await page.getAttribute('.vpop [data-vstat]', 'role'), bad: await page.$eval('.drview', (e) => e.classList.contains('vbad')),
               icon: await page.$eval('.drview .dvbad', (e) => getComputedStyle(e).display) };
    saveStatus = 204; await page.click('.vpop [data-vretry]');
    await page.waitForFunction(() => document.querySelector('.vpop [data-vstat]').hidden);
    d.retried = await page.$eval('.drview', (e) => e.classList.contains('vbad'));
    d.retrySave = saves[saves.length - 1];
    await page.keyboard.press('Escape');
    /* 접힌 레일(판단 39) — 아이콘만 남는 줄, 판은 접힌 레일 오른쪽 */
    await page.click('.dfold');
    await page.click('.drview'); d.fold = await geo(page);
    d.foldTip = await page.getAttribute('.drview', 'title');
    /* 폭이 1180 밑으로 — 연 줄이 닫힌 드로어에 숨으면 판을 닫고 포커스를 메뉴 토글로 */
    await page.setViewportSize({ width: 900, height: 800 });
    await page.waitForFunction(() => !document.querySelector('.vpop'));
    d.narrowed = await page.evaluate(() => document.activeElement && document.activeElement.id);
    await ctx.close(); }
  { const { ctx, page } = await open('desk', { viewport: { width: 768, height: 800 } });
    const w = out.drawer = {};
    await page.click('label.topmenu'); await still(page);
    w.rows = await page.$$eval('.drfeet > *', (els) => els.map((e) => [e.className, getComputedStyle(e).display]));
    await page.focus('.drview'); await page.keyboard.press('Enter');
    w.geo = await geo(page); w.first = await focused(page);
    await page.keyboard.press('Escape'); w.esc1 = { pop: await page.$('.vpop') !== null, focus: await focused(page),
                                                    drawer: await page.$eval('#mtog', (e) => e.checked) };
    await page.keyboard.press('Escape'); w.esc2 = await page.$eval('#mtog', (e) => e.checked);
    /* 판이 열린 채 드로어가 닫히면(메뉴 토글을 키로 끈다) 판도 닫고 포커스는 body 가 아니라 메뉴 토글로 */
    await page.click('label.topmenu'); await still(page); await page.focus('.drview'); await page.keyboard.press('Enter');
    await page.focus('#mtog'); await page.keyboard.press('Space');
    w.shut = { pop: await page.$('.vpop') !== null, drawer: await page.$eval('#mtog', (e) => e.checked),
               focus: await page.evaluate(() => document.activeElement && document.activeElement.id) };
    await ctx.close(); }
  { const { ctx, page } = await open('mine', { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    const ph = out.phone = {};
    const settled = () => page.waitForFunction(() => document.querySelector('.sheet.on') && !document.querySelector('.sheet').getAnimations().length);
    await page.tap('body > nav .nmenu'); await settled();
    ph.shut = await page.$('.sheet .sview') !== null;                     // 「보기·고치기」 탭을 눌러야 줄이 선다(이슈 #20677)
    await page.tap('.sheet [data-smtab="fn"]');
    ph.next = await page.$eval('.sheet .sview', (e) => [e.textContent, e.nextElementSibling && e.nextElementSibling.matches('.sscope[data-scope-open]')]);
    await page.tap('.sheet .sview');
    await page.waitForSelector('.sheet [data-vpanel]');
    ph.label = await page.getAttribute('.sheet', 'aria-label');
    ph.dev = await page.textContent('.sheet [data-vdev]');
    ph.cols = await page.$eval('.sheet .vthl:not(.vfnl)', (e) => getComputedStyle(e).gridTemplateColumns.split(' ').length);
    ph.radios = await page.$$eval('.sheet [data-vtheme]', (els) => els.length);
    await page.tap('.sheet [data-vtheme="term-dark"]');
    ph.theme = await page.getAttribute('html', 'data-theme');
    ph.sum = await page.textContent('.sheet [data-vdev]');
    await page.goBack(); await page.waitForSelector('.sheet .sview');
    ph.back = { on: await page.$eval('.sheet', (e) => e.classList.contains('on')), panel: await page.$('.sheet [data-vpanel]') !== null,
                sum: await page.textContent('.sheet .sview [data-view-sum]'), tab: await page.getAttribute('.sheet [data-smtab="fn"]', 'aria-selected') };
    await page.tap('.sheet .sview'); await page.waitForSelector('.sheet [data-vpanel]');
    await page.tap('.sheet [data-vback]'); await page.waitForSelector('.sheet .sview');
    ph.backBtn = await page.$('.sheet [data-vpanel]') !== null;
    await ctx.close(); }
  /* 다른 단추가 부르는 길(작업 6 대화 면 머리 단추) — `openPanel(단추, 판 끝 글)`, 단추 아래 자리, 단추의 `aria-expanded`, 단추 위
     누름은 판 밖 누름이 아니다(다시 누름 닫기는 단추의 제 듣개가 `opener()` 로 정한다) */
  { const { ctx, page } = await open('desk', { viewport: { width: 1280, height: 800 } });
    const o = out.other = {};
    await page.evaluate(() => { const b = document.createElement('button'); b.id = 'tb'; b.textContent = 'T';
      b.setAttribute('aria-expanded', 'false'); b.style.cssText = 'position:fixed;left:600px;top:100px;width:40px;height:32px';
      document.body.appendChild(b);
      b.addEventListener('click', () => { if (wdView.opener() === b) wdView.closePanel(); else wdView.openPanel(b, '<a class="xtail" href="#x">끝</a>'); }); });
    await page.click('#tb');
    o.open = await page.evaluate(() => { const p = document.querySelector('.vpop'), v = p && p.querySelector('.vpanel'), r = p.getBoundingClientRect();
      return { last: v.lastElementChild.className, expanded: document.getElementById('tb').getAttribute('aria-expanded'),
               opener: wdView.opener() === document.getElementById('tb'), left: Math.round(r.left), top: Math.round(r.top) }; });
    await page.click('#tb');
    o.again = await page.evaluate(() => ({ pop: !!document.querySelector('.vpop'), expanded: document.getElementById('tb').getAttribute('aria-expanded'),
                                           focus: document.activeElement && document.activeElement.id, opener: wdView.opener() }));
    await ctx.close(); }
} finally { await b.close(); }
out.saves = saves;
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(config, "BASE_PATH", "")
        mp.setattr(ui, "_page_token", lambda: "tok")     # 빈 토큰이면 남기기가 안 나간다 — 이 머신의 진짜 토큰에 기대지 않는다
        for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
            mp.setattr(ui, name, getattr(ui, name))
        mp.setattr(ui, "hotkeys_on", lambda: True)
        ui.set_mine(())
        pages = {"desk": ui.page("인박스", "<p>x</p>", active="/inbox")}
        ui.set_mine(("/issues", "/decisions", "/docs", "/infra", "/merge"))
        pages["mine"] = ui.page("인박스", "<p>x</p>", active="/inbox")
        pages = {k: inline_assets(v) for k, v in pages.items()}
    finally:
        mp.undo()
    d = tmp_path_factory.mktemp("viewentry")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    (d / "run.mjs").write_text(_LIVE.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(d / "run.mjs"), str(d / "pages.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_panel_render(live):
    d = live["desk"]
    assert d["sum0"] == ["100% · 기본"]
    assert d["geo"]["role"] == "dialog" and d["geo"]["name"] == "보기 설정" and d["expanded"] == "true"
    assert d["buttons"] == ["글자 작게", "글자 크기 100%, 누르면 기본 크기로", "글자 크게"]
    names = [r[0] for r in d["radios"]]
    assert names == ["기본 — 기기 밝기 따름"] + [n for _v, n in view.THEMES[1:]]
    assert [r[1] for r in d["radios"]] == ["true"] + ["false"] * 9 and [r[2] for r in d["radios"]] == [0] + [-1] * 9
    assert d["dev"] == "글자 크기 — 데스크톱 · 모든 화면"
    assert d["link"] == "/settings#sec-g-view" and d["vstatHidden"] is True
    # 레일 오른쪽 8px(1280 레일 240px), 연 줄과 바닥을 맞춘다(판단 10)
    assert d["geo"]["left"] == d["geo"]["side"] + 8 == 248
    # — 판이 그 자리보다 길면 창 위 8px 에서 시작한다(이슈 #20662 로 줄 간격과 글꼴 칸이 늘었다)
    assert abs(d["geo"]["bottom"] - d["geo"]["rowBottom"]) <= 1 or d["geo"]["top"] == 8


@needs_browser
def test_panel_keyboard(live):
    """15절 걷기 — Enter → 작게 → 백분율 → 크게 → 줄 간격 셋 → 고른 글꼴 → 고른 테마 → ↓ 다음 테마를 건다 → End → Home → Esc 닫고 연 줄로."""
    d = live["desk"]
    assert [(w["label"], w["checked"]) for w in d["walk"]] == [
        ("글자 작게", None), ("글자 크기 100%, 누르면 기본 크기로", None), ("글자 크게", None),
        ("줄 간격 좁게", None), ("줄 간격 넓게 3/5, 누르면 기본 간격으로", None), ("줄 간격 넓게", None), ("프리텐다드check", "true"),
        ("기본 — 기기 밝기 따름", "true"), ("터미널 어두움", "true"), ("차가운 회청", "true"), ("기본 — 기기 밝기 따름", "true")]
    assert d["themeAfterDown"] == "term-dark"
    assert d["afterEsc"]["pop"] is False and d["afterEsc"]["expanded"] == "false"
    assert "drview" in d["afterEsc"]["focus"]["cls"]
    assert d["bigger"] == {"sum": ["114% · 기본"], "pct": "114%", "fz": "16px"} and d["reset"] == "100%"
    assert d["outside"] is False
    # 드로어(768 마우스) — 판은 드로어 오른쪽, Esc 는 판 → 드로어 차례로 닫는다(판단 11)
    w = live["drawer"]
    assert w["geo"]["left"] == w["geo"]["side"] + 8 == 308 and w["first"]["label"] == "글자 작게"     # 드로어 300px
    assert w["esc1"]["pop"] is False and "drview" in w["esc1"]["focus"]["cls"] and w["esc1"]["drawer"] is True
    assert w["esc2"] is False
    assert w["shut"] == {"pop": False, "drawer": False, "focus": "mtog"}
    assert d["narrowed"] == "mtog"


@needs_browser
def test_panel_failure_line(live):
    f = live["desk"]["fail"]
    assert "이 기기에는 걸었다. 관제소에 남기지 못해 다른 기기는 지금 값 그대로다." in f["text"] and "다시 남기기" in f["text"]
    assert f["bad"] is True and f["icon"] != "none" and f["role"] == "alert"       # 나타나면 읽힌다
    assert live["desk"]["retried"] is False
    assert "token=" in live["desk"]["retrySave"] and "view_theme=term-paper" in live["desk"]["retrySave"]
    assert "_live=1" in live["desk"]["retrySave"]


@needs_browser
def test_summary_updates(live):
    d = live["desk"]
    assert d["sumAfterDown"] == ["100% · 터미널 어두움"]
    # 접힌 레일(판단 39) — 아이콘만 남는 줄, 판은 접힌 레일 오른쪽(56 + 8), 툴팁이 값을 잇는다
    assert d["fold"]["left"] == d["fold"]["side"] + 8 == 64 and d["fold"]["rowW"] <= 48
    assert d["foldTip"] == "보기 설정 — 100% · 바랜 미색 밝음 (관제소 전체)"


@needs_browser
def test_panel_opened_by_another_button(live):
    """작업 6 — 대화 면 머리 단추 길: 판 끝에 부른 쪽 글을 싣고, 판은 단추 아래(왼쪽 맞춤, 4px), 단추의 `aria-expanded` 를 맞춘다. 같은
    단추를 다시 누르면 판 밖 누름 닫기가 먼저 닫아 다시 열리는 일 없이 단추 듣개가 닫고, 포커스는 그 단추로 돌아온다."""
    o = live["other"]
    assert o["open"] == {"last": "xtail", "expanded": "true", "opener": True, "left": 600, "top": 136}
    assert o["again"] == {"pop": False, "expanded": "false", "focus": "tb", "opener": None}


@needs_browser
def test_drawer_rows_below_1180(live):
    rows = live["drawer"]["rows"]
    assert [c for c, _d in rows] == ["drfoot drview", "drfoot", "dfold"]
    assert [x for _c, x in rows] == ["flex", "flex", "none"]


@needs_browser
def test_phone_sheet(live):
    """폰(판단 12, 자리는 이슈 #20677) — 메뉴 시트 「보기·고치기」 탭의 「보는 저장소」 바로 위 줄, 누르면 같은 시트 자리에 판, 뒤로 가기·「‹」가 메뉴로 돌아온다. 테마는 두 줄 격자."""
    ph = live["phone"]
    assert ph["shut"] is False
    assert ph["next"][1] is True and "보기 설정" in ph["next"][0] and "100% · 기본" in ph["next"][0]
    assert ph["label"] == "보기 설정" and ph["dev"] == "글자 크기 — 폰 · 모든 화면"
    assert ph["cols"] == 2 and ph["radios"] == 10 and ph["theme"] == "term-dark"
    assert ph["back"] == {"on": True, "panel": False, "sum": "100% · 터미널 어두움", "tab": "true"}      # 돌아오면 같은 탭이다
    assert ph["backBtn"] is False
