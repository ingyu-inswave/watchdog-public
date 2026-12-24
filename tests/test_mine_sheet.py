"""내 메뉴 폰 시트(이슈 #20677, 결정 20677.2 다안) — 메뉴는 하단 줄 바로 위, 위쪽은 탭 셋이 바꾼다.

진짜 브라우저(터치 390·360·844)로 자리와 손짓을 잰다. 사람이 준 기준: 다섯째~여덟째가 하단 줄에 가장 가깝다 · 누르는 자리 44px ·
설정 기능 다섯은 없애지 않는다. 대화 탭의 받기는 `test_sheet_talk.py`, 이름 바꾸기 줄은 `test_menu_names_surfaces.py` 가 본다.
"""
import json
import os
import shutil
import subprocess

import pytest

import config
import helpers
import ui

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
pytestmark = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), O = 'https://wd.test', out = {};
const b = await chromium.launch();
async function open(name, w, h){
  const ctx = await b.newContext({ viewport: { width: w, height: h }, hasTouch: true, isMobile: true });
  await ctx.route('**/*', (r) => { const u = new URL(r.request().url()).pathname;
    if (u === '/inbox') return r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P[name] });
    /* 아이콘 글꼴을 실어야 폭이 진짜다 — 없으면 아이콘 이름이 글자로 서서 넘친다 */
    return u === '/assets/msr.woff2' ? r.fulfill({ status: 200, contentType: 'font/woff2', path: process.argv[3] }) : r.fulfill({ status: 404, body: '' }); });
  const page = await ctx.newPage(), errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(O + '/inbox');
  await page.evaluate(() => document.fonts.ready); await page.tap('body > nav .nmenu'); await still(page);
  return { ctx, page, errs };
}
const still = (page) => page.waitForFunction(() => { const s = document.querySelector('.sheet'); return s.classList.contains('on') && !s.getAnimations().length; });
const on = (page) => page.$eval('.sheet', (s) => s.classList.contains('on'));
const look = (page) => page.evaluate(() => { const s = document.querySelector('.sheet'), R = (e) => e.getBoundingClientRect(), st = s.querySelector('.smstage');
  const names = (g) => [...g.querySelectorAll('.sgi .sgl')].map((e) => e.textContent), bot = Math.round(R(s).bottom);
  return { tab: s.querySelector('[data-smtab][aria-selected=true]').dataset.smtab, height: Math.round(R(s).height), stage: Math.round(R(st).height),
    foot: [...s.querySelectorAll('.smfoot .sgrid')].map((g) => ({ name: g.getAttribute('aria-label'), cells: names(g), gap: bot - Math.round(R(g).bottom) + 0 })),
    top: [...st.querySelectorAll('.smside')].map((d) => [d.querySelector('small').textContent, names(d)]), rows: [...st.querySelectorAll('.sscope .ssl')].map((e) => e.textContent),
    small: [...s.querySelectorAll('a,button')].filter((e) => R(e).width && (R(e).height < 44 || R(e).width < 44)).map((e) => e.textContent), wide: s.scrollWidth - s.clientWidth,
    stops: [...s.querySelectorAll('[data-smtab]')].filter((e) => e.tabIndex === 0).length }; });
/* 손가락 하나로 끈다(CDP — 브라우저가 스크롤로 가져가는 것까지 진짜다) */
async function drag(page, ctx, sel, dy){
  const c = await ctx.newCDPSession(page), q = await (await page.$(sel)).boundingBox(), x = q.x + q.width / 2, y = q.y + Math.min(q.height / 2, 30);
  await c.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] });
  for (let i = 1; i <= 10; i++) { await c.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x, y: y + dy * i / 10 }] }); await page.waitForTimeout(16); }
  await c.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  await page.waitForTimeout(500);
}
const jobs = {
  async tabs(){ const { ctx, page, errs } = await open('m12', 390, 844), r = { tools: await look(page) };
    for (const t of ['talk', 'fn', 'tools']) { await page.tap('[data-smtab=' + t + ']'); r[t + '2'] = await look(page); }
    await page.focus('[data-smtab=tools]'); await page.keyboard.press('ArrowLeft'); r.left = [(await look(page)).tab, await page.evaluate(() => document.activeElement.dataset.smtab)];
    await page.keyboard.press('ArrowRight'); r.right = (await look(page)).tab;
    await page.tap('.smx'); await page.waitForFunction(() => !document.querySelector('.sheet').classList.contains('on')); r.closed = !(await on(page));
    r.errs = errs; await ctx.close(); return r; },
  async over(){ const { ctx, page } = await open('many', 390, 844), r = await look(page); await ctx.close(); return r; },
  async few(){ const { ctx, page } = await open('four', 390, 844), r = await look(page); await ctx.close(); return r; },
  async low(){ const { ctx, page } = await open('m12', 844, 390), r = await look(page); await ctx.close(); return r; },
  async small(){ const { ctx, page } = await open('m12', 360, 560), r = await look(page);
    /* 굴린 위쪽 칸을 아래로 끌면 되굴러 갈 뿐 닫히지 않는다 */
    await page.$eval('.smstage', (e) => { e.scrollTop = 60; }); r.scrolled = await page.$eval('.smstage', (e) => e.scrollTop);
    await drag(page, ctx, '.smstage', 40); r.keeps = await on(page); r.back = await page.$eval('.smstage', (e) => e.scrollTop); await ctx.close(); return r; },
  async foot(){ const { ctx, page } = await open('m12', 390, 844), r = {};
    await drag(page, ctx, '.smfoot .sgrid:last-child .sgi', 20); r.shortKeeps = await on(page); r.stay = page.url();
    await drag(page, ctx, '.smfoot .sgrid:last-child .sgi', 160); r.longCloses = !(await on(page)); r.stay2 = page.url(); await ctx.close(); return r; },
};
try { await Promise.all(Object.keys(jobs).map(async (k) => { out[k] = await jobs[k](); })); } finally { await b.close(); }
console.log(JSON.stringify(out));
"""
# 하단 탭 넷(이슈 뒤 대화·지원은 서버가 저절로 세운다) 다음이 다섯째~여덟째다
TWELVE = ("/infra/claude", "/merge", "/decisions", "/issues", "/infra", "/dashboard", "/gitbench", "/dbbench", "/code", "/docs", "/batch", "/settings", "/keys", "/todos")
MANY = TWELVE + ("/inbox", "/repos", "/rules", "/retention", "/notifications", "/update", "/plan", "/delegate")


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(config, "BASE_PATH", "")
        for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
            mp.setattr(ui, name, getattr(ui, name))
        pages = {}
        for key, want in (("m12", TWELVE), ("many", MANY), ("four", TWELVE[:3])):
            ui.set_mine(want)
            pages[key] = helpers.inline_assets(ui.page("인박스", "<p>x</p>", active="/inbox"))
    finally:
        mp.undo()
    d = tmp_path_factory.mktemp("minesheet")
    (d / "p.json").write_text(json.dumps(pages), encoding="utf-8")
    (d / "run.mjs").write_text(_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    p = subprocess.run(["node", str(d / "run.mjs"), str(d / "p.json"), os.path.join(ROOT, "assets", "msr.woff2")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


NEAR = ["대화", "기술지원", "대시보드", "Git"]
FARS = ["DB", "코드", "문서", "배치", "설정", "단축키", "할 일"]


def test_picked_menus_sit_right_above_the_bottom_bar(live):
    """다섯째~여덟째가 맨 아래, 아홉째부터가 그 바로 위 — 시트 바닥에서 8px, 59px(예전 216·372px)."""
    f = live["tabs"]["tools"]["foot"]
    assert [(g["name"], g["cells"]) for g in f] == [("내 메뉴 — 아홉째부터", FARS), ("내 메뉴 — 다섯째~여덟째", NEAR)]
    assert abs(f[1]["gap"] - 8) <= 4 and abs(f[0]["gap"] - 60) <= 4


def test_tabs_swap_only_the_upper_part(live):
    """탭을 바꿔도 시트 높이와 바닥이 그대로다 — 메뉴 칸이 움직이면 엄지가 외운 자리가 어긋난다."""
    t = live["tabs"]
    assert [t[k]["tab"] for k in ("tools", "talk2", "fn2", "tools2")] == ["tools", "talk", "fn", "tools"]
    assert len({(t[k]["height"], json.dumps(t[k]["foot"])) for k in ("tools", "talk2", "fn2", "tools2")}) == 1
    assert t["tools"]["height"] <= 460                                       # 고른 시안 449px(예전 565px)
    assert t["tools"]["top"] == t["tools2"]["top"] and t["talk2"]["top"] == t["fn2"]["top"] == []
    assert t["fn2"]["rows"] == ["보기 설정", "보는 저장소", "「인박스」 이름 바꾸기", "내 메뉴 고치기"]      # 설정은 하나도 안 없앴다
    assert t["closed"] is True and t["errs"] == []


def test_arrow_keys_move_between_tabs(live):
    t = live["tabs"]
    assert t["left"] == ["fn", "fn"] and t["right"] == "tools"               # 처음에서 왼쪽은 끝으로, 포커스가 따라간다
    assert {t[k]["stops"] for k in ("tools", "talk2", "fn2", "tools2")} == {1}


def test_press_targets_and_width(live):
    looks = [live["tabs"][k] for k in ("tools", "talk2", "fn2")] + [live[k] for k in ("over", "few", "low", "small")]
    assert [x["small"] for x in looks] == [[]] * 7 and [x["wide"] for x in looks] == [0] * 7


def test_more_than_three_far_rows_spill_into_the_tools_tab(live):
    """바닥은 아홉째부터 열두 칸(세 줄)까지다 — 넘친 칸은 「도구 모두」 맨 위 「내 메뉴」 줄로 가고 사라지지 않는다."""
    o = live["over"]
    assert [len(g["cells"]) for g in o["foot"]] == [12, 4]
    assert o["top"][0][0] == "내 메뉴" and len(o["top"][0][1]) >= 1
    seen = [n for g in o["foot"] for n in g["cells"]] + [n for _l, ns in o["top"] for n in ns]
    assert len(seen) == len(set(seen))
    assert set(FARS) <= set(seen)


def test_only_four_picks_leave_no_far_group(live):
    assert all(len(g["cells"]) <= 4 for g in live["few"]["foot"]) and live["few"]["height"] < live["tabs"]["tools"]["height"]


def test_low_screen_keeps_the_nearest_row_and_moves_the_rest_up(live):
    """눕힌 폰(높이 390) — 바닥은 다섯째~여덟째 한 줄, 아홉째부터는 「도구 모두」 맨 위."""
    o = live["low"]
    assert [g["cells"] for g in o["foot"]] == [NEAR] and o["top"][0] == ["내 메뉴", FARS]
    assert o["stage"] >= 96


def test_dragging_a_scrolled_upper_part_scrolls_it_back(live):
    s = live["small"]
    assert s["scrolled"] > 0 and s["back"] < s["scrolled"] and s["keeps"] is True


def test_dragging_the_menu_cells_down_closes_without_navigating(live):
    f = live["foot"]
    assert f["shortKeeps"] is True and f["longCloses"] is True
    assert {f["stay"], f["stay2"]} == {"https://wd.test/inbox"}
