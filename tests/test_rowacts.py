"""목록 행의 ⋯ 메뉴 정의(이슈 #20619, `rowacts.py`) — rowacts-decisions.md 5절의 「보이는 조건」 표와 행이 싣는 값."""
import json
import os
import re
import subprocess

import pytest

import rowacts
from test_decpanel_js import PW, needs_browser
from test_flow_panel_js import scene  # noqa: F401 — 진짜 이슈 목록 쪽을 짓는 픽스처

TABLE = [
    # (목록, 사실, 보일 줄)
    ("work", {}, "done pin resv all"),
    ("work", {"give": True}, "done give pin resv all"),
    ("work", {"report": "/issues/5/report/9", "pinned": True}, "done rep pin resv all"),
    ("work", {"closed": True}, "reopen all"),
    ("work", {"closed": True, "report": "/r", "pinned": True}, "reopen rep pin all"),
    ("work", {"closed": True, "give": True}, "reopen all"),                      # 닫힌 이슈는 못 맡긴다
    ("mine", {"give": True}, "done pin resv all"),                               # 「내가 할 일」은 맡기지 않는다
    ("mine", {"weekly": True}, "wend pin resv all"),                             # 매주 하는 일은 이번 차례만 끝낸다
    ("mine", {"weekly": True, "closed": True}, "reopen all"),
    ("made", {}, "done pin resv"),                                               # 만든 순은 행 누름이 이미 시트다
    ("made", {"closed": True, "report": "/r"}, "reopen rep"),
    ("delegate", {"give": True}, "done give pin resv later all"),
    ("delegate", {}, "done pin resv later all"),
    ("delegate", {"dated": True}, "done pin resv all"),                          # 날짜가 걸렸으면 「나중에」가 없다
]


@pytest.mark.parametrize("place,facts,want", TABLE)
def test_lines_shown_for_row_facts(place, facts, want):
    assert " ".join(rowacts.keys(place, **facts)) == want


def test_at_most_six_lines_in_any_list():
    import itertools
    names = ("closed", "weekly", "give", "pinned", "dated")
    for place in rowacts.PLACES:
        for bits in itertools.product((False, True), repeat=len(names)):
            got = rowacts.keys(place, report="/r", **dict(zip(names, bits)))
            assert len([k for k in got if k != "all"]) <= 6
            assert got[0] in ("done", "wend", "reopen")                          # 첫 줄은 늘 같은 자리다 — `.` Enter 로 세션이 뜨지 않게


def test_unknown_place_is_refused():
    with pytest.raises(ValueError):
        rowacts.keys("somewhere")


def test_cell_carries_keys_and_values_only():
    h = rowacts.cell(20609, "delegate", was="open", give=True, size="S", until="2027-01-21")
    assert h.startswith('<details class="rowmenu ra"')
    assert 'data-ra="done give pin resv later all"' in h and 'data-iid="20609"' in h
    assert 'data-was="open"' in h and 'data-size="S"' in h and 'data-until="2027-01-21"' in h
    assert "완료로" not in h and "data-pin" not in h                              # 줄의 글은 쪽에 한 벌, 빈 값은 안 싣는다
    assert 'aria-haspopup="menu" aria-expanded="false"' in h and ">#20609 동작<" in h
    assert len(h) < 700


def test_until_only_when_later_line_shows():
    assert "data-until" not in rowacts.cell(5, "delegate", dated=True, until="2027-01-21")


def test_dragged_cell_says_so():
    h = rowacts.cell(1745, "work", pinned=True, drag=True)
    assert "ra-d" in h and "#1745 동작<span class=\"ra-dg\">, 끌면 차례 바꾸기</span>" in h and 'data-pin="1"' in h


def test_values_are_escaped():
    assert '"><b>' not in rowacts.cell(5, "work", was='"><b>', day='"><b>')


def test_template_holds_every_line_once_in_order():
    h = rowacts.template("tok", "/issues?t=work")
    assert re.findall(r'data-ra-k="(\w+)"', h) == list(rowacts.KEYS)
    assert h.count('role="menu"') == 1 and h.count('role="menuitem"') == len(rowacts.KEYS)
    assert 'name="token" value="tok"' in h and "data-token" not in h       # 쪽의 토큰 자리(`[data-token]`)로 잡히지 않는다
    assert 'data-back="/issues?t=work"' in h
    assert re.search(r'<a data-resv class="mi" role="menuitem" data-ra-k="resv">', h)


def test_icons_are_in_the_subset():
    import pathlib
    have = set((pathlib.Path(rowacts.__file__).parent / "assets/msr-icons.txt").read_text().split())
    assert {x[1] for x in rowacts.LINES} | {"more_horiz"} <= have


def test_give_button_is_named_with_its_number():
    h = rowacts.give_button(2424)
    assert h.startswith('<button type="button" class="ra-g" data-ra-give') and 'aria-label="#2424 맡기기"' in h and h.endswith(">맡기기</button>")


def _web(name):
    with open(os.path.join(os.path.dirname(rowacts.__file__), "web", name), encoding="utf-8") as f:
        return f.read()


def test_swipe_eats_the_click_before_the_menu_hears_it():
    """⋯ 위에서 시작한 밀기 뒤의 누름은 메뉴를 열지 않는다. ⋯ 의 듣개는 문서 잡기 단계라, 먹는 듣개가 같은 문서에 나중에 붙으면 메뉴가 먼저
    듣는다 — 창 잡기 단계에 붙인다."""
    js = _web("swipe.js")
    eat = js[js.index("function eatClick("):]
    eat = eat[:eat.index("\n  }\n")]
    assert "window.addEventListener('click',f,true)" in eat and "document." not in eat


def test_open_memo_keeps_the_cell_on_the_first_line():
    """내가 할 일의 메모를 펴면 행이 길어진다 — ⋯ 의 자리는 행 전체가 아니라 첫 줄이 기준이다(폰에서 메모의 「완료」 단추 위에 겹쳤다)."""
    css = _web("shell.css")
    assert ".mb-row>.rowmenu.ra{grid-row:1/2}" in css
    assert ".mb-row:has(>.mb-memo:not([hidden]))>.rowmenu.ra{top:20px}" in css


def test_dots_never_outgrow_their_button():
    """누르는 칸은 글자 크기를 안 따르니 그림도 칸을 넘지 않는다 — 171% 에서 34px 그림이 32px 칸에 잘렸다."""
    from helpers import css_rule
    css = _web("shell.css")
    assert "width:32px;height:32px" in css_rule(css, ".rowmenu.ra>summary")
    assert "font-size:min(calc(20px * var(--uz, 1)), 32px)" in css_rule(css, ".rowmenu.ra>summary .msr")


# ── 화면 마크로 고르는 중의 ⋯(이슈 #20773) ──
_MARK_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const b = await chromium.launch(), wait = (ms) => new Promise((r) => setTimeout(r, ms));
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }, DESK = { viewport: { width: 1280, height: 700 } };
async function one(name, how){
  const phone = name === 'phone', ctx = await b.newContext(phone ? PHONE : DESK), errs = [];
  await ctx.route('**/*', (route) => new URL(route.request().url()).pathname === '/issues'
    ? route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P.page }) : route.fulfill({ status: 404, body: '' }));
  const page = await ctx.newPage(); page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(ORIGIN + '/issues');
  if (name === 'key') {                                    /* 행 링크에 초점을 두고 Enter — 이슈 창이 듣는 길(web/issuewin.js) */
    await page.evaluate(() => document.querySelector('[data-pane=list]').setAttribute('data-open-in', 'pane'));     // 픽스처가 간 목록에는 없는 표시
    await page.addScriptTag({ path: process.argv[3] });
    if (how === 'pick') await page.evaluate(() => wdMark.set(true));
    await page.focus(`[data-key="issue-${P.plain}"] a[data-nav-main]`); await page.keyboard.press('Enter'); await wait(400);
    out['key ' + how] = await page.evaluate(() => ({ win: wdIssueWin.isOpen(), places: ((JSON.parse(localStorage.getItem('wd.mark') || '{}').mark || {}).places || []).length }));
    return ctx.close();
  }
  const s = page.locator(`details.ra[data-iid="${P.plain}"] > summary`);
  await s.evaluate((x) => x.scrollIntoView({ block: 'center' }));
  if (how !== 'plain') { await page.evaluate(() => wdMark.set(true)); await page.waitForFunction(() => wdMark.on()); }
  const q = await s.boundingBox(), x = q.x + q.width / 2, y = q.y + q.height / 2;
  if (phone) { await page.touchscreen.tap(x, y); if (how === 'twice') { await wait(60); await page.touchscreen.tap(x, y); } } else await page.mouse.click(x, y);
  await wait(400);
  out[name + ' ' + how] = await page.evaluate(() => ({ sheet: !!document.querySelector('.sheetscrim.on'), menu: document.querySelectorAll('details.ra .rmenu').length,
    open: document.querySelectorAll('details.ra[open]').length, on: wdMark.on(), places: ((JSON.parse(localStorage.getItem('wd.mark') || '{}').mark || {}).places || []).length }));
  if (errs.length) out.errs = errs;
  await ctx.close();
}
try { await Promise.all([['phone', 'pick'], ['phone', 'twice'], ['phone', 'plain'], ['desk', 'pick'], ['desk', 'plain'], ['key', 'pick'], ['key', 'plain']].map((a) => one(...a))); }
finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_picking_a_place_on_the_dots_only_picks(scene):  # noqa: F811
    """화면 마크로 고르는 중에 ⋯ 를 누르면 자리만 고른다 — 두 듣개가 다 문서 잡기 단계라, ⋯ 의 것이 먼저 붙으면 마크가 막기 전에 시트를 연다.
    고르기를 끝낸 두 번 누름의 둘째도 시트를 열지 않는다. 고르지 않을 때는 그대로 연다.
    데스크톱에서 Tab·Enter 로 행을 골라도 이슈 창은 열리지 않는다(창 잡기 단계의 듣개라 마크보다 먼저 듣는다)."""
    _ids, tmp = scene
    js = tmp / "m.mjs"
    js.write_text(_MARK_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp / "p.json"), os.path.join(os.path.dirname(rowacts.__file__), "web", "issuewin.js")],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    picked = {"sheet": False, "menu": 0, "open": 0, "on": False, "places": 1}
    assert json.loads(p.stdout.strip().splitlines()[-1]) == {
        "phone pick": picked, "phone twice": picked, "desk pick": picked,
        "key pick": {"win": False, "places": 1}, "key plain": {"win": True, "places": 0},
        "phone plain": {"sheet": True, "menu": 0, "open": 0, "on": False, "places": 0},
        "desk plain": {"sheet": False, "menu": 1, "open": 1, "on": False, "places": 0}}
