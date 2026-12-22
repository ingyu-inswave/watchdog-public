"""코드 첫 화면 폰(이슈 #2310 판 1, 시안 C 판단 11·20) — 브랜치 한 건 두 줄, 행 안 단추는 판으로, 「가져오기」는 거르기 칸 옆 하나.

`/o` 와 같은 원격 줄(`codepick._remote_row`)을 쓰므로 `/o` 글자가 그대로인지, 데스크톱 꼴이 폰 질의 밖으로 안 새는지를 마크업으로
보고, 행 높이·판의 줄이 가는 곳·조각이 갈린 뒤·거르는 중은 진짜 브라우저(Playwright)로 잰다."""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import codepick  # noqa: E402
import codeview  # noqa: E402
import fetchstate  # noqa: E402
import helpers  # noqa: E402
import icon_scan  # noqa: E402
import remotebranch  # noqa: E402
import remoteview  # noqa: E402
import ui  # noqa: E402
from helpers import inline_assets  # noqa: E402
from test_code_landing import _body, _card, _grp, _markup, land  # noqa: E402,F401 — 두 저장소 픽스처
from test_shell_2308 import PHONE_TOUCH, PW, _blocks, _decls, needs_browser  # noqa: E402

pytestmark = pytest.mark.usefixtures("code_server_base")

SAME = "feature/same"                                       # 두 저장소에 같은 이름
LONG = "feature/아주-긴-브랜치-이름-" + "long-segment-" * 10 + "끝"


def _rm():
    codeview._BRANCH_MAP_CACHE.clear()
    remotebranch.invalidate()
    return codepick._Remote("edge")


def _two(land):
    """claude 자리에도 팀원 브랜치를 — `feature/same` 은 두 저장소에 다 있다."""
    for pair, start in ((land.e, "origin/develop"), (land.c, "origin/main")):
        helpers.mate_push(pair, SAME, {"s.txt": "1\n"}, "같은 이름", start=start)
        helpers.git(pair.mine, "fetch", "-q", "origin")
    remotebranch.invalidate()


# ── /o 는 그대로 ────────────────────────────────────────────────────────

def test_o_remote_row_keeps_its_markup(land):
    """`/o` 원격 줄은 `.seenc` 의 클래스 하나 말고 종전 글자 그대로다."""
    rm = _rm()
    r = rm.by_name["origin/for-meritz"]
    chg = "/code/edge/origin%2Ffor-meritz/changes"
    tip = "변경 화면 — 본 뒤 올라온 파일부터. 원격 보기는 그대로다"
    head = (f'<div class="row pkrow pkremote" data-ref="origin/for-meritz" data-repo="edge" data-nav="push" data-href="{chg}" '
            f'data-f="for-meritz\x1f팀원\x1f메리츠 화면 고침"><a class="row-main" href="{chg}" title="{tip}">')
    tail = (f'<div class="row-detail pksplit"><span class="fix"><span class="seenc never">아직 안 봄</span> · {rm.got_html(r)} ·&nbsp;</span>'
            '<span class="ell"><span data-fi="1">팀원</span> · <span data-fi="2">메리츠 화면 고침</span></span></div></a>'
            f'<a class="pkside" href="{chg}" title="{tip}">변경 보기</a>')
    form = remoteview.switch_form("edge", r.name, r.sha, "/o", label="원격 보기 바꿔 열기")
    assert 'type="submit">원격 보기 바꿔 열기</button>' in form
    assert codepick._remote_row(rm, r, None) == (
        head + '<div class="row-name"><span data-fi="0">for-meritz</span></div>' + tail + form + "</div>")
    view = {"head_known": True, "cur": {"branch": r.name, "sha": r.sha}}
    assert codepick._remote_row(rm, r, view).endswith(
        f'<a class="btn sm quiet" href="{ui.url("/o/" + remoteview.slug("edge"))}" '
        'title="지금 원격 보기 그대로 code-server 를 연다(바꾸지 않는다)">code-server 에서 열기</a></div>')
    assert "lsheet" not in codepick.render()


def test_only_never_seen_has_the_mark(land):
    rm = _rm()
    assert rm.seen_html("origin/for-meritz") == '<span class="seenc never">아직 안 봄</span>'
    rm.counts["origin/for-meritz"] = "wait"
    assert "never" not in rm.seen_html("origin/for-meritz")


# ── 판이 서는 행 ────────────────────────────────────────────────────────

def test_sheet_rows_are_remote_and_base_only_with_unique_keys(land):
    _two(land)
    html = _markup(_body())
    keys = re.findall(r'data-lsheet="([^"]*)"', html)
    assert sorted(keys) == sorted(["edge:develop", "edge:origin/for-meritz", "edge:origin/feature/x(y)", f"edge:origin/{SAME}",
                                   "claude:main", f"claude:origin/{SAME}"])
    assert len(set(keys)) == len(keys)                                       # 같은 이름 브랜치가 두 저장소에 있어도 하나씩
    # 로컬 줄(2천 개가 넘는다)은 글자가 안 늘었다 — 아이콘도 열쇠도 없이 바로 변경 화면 링크
    other = _grp(_card(html, "edge"), "other")
    assert re.search(r'<a class="row" href="/code/edge/old-x/changes" data-ref="old-x" data-repo="edge" data-f="old-x">'
                     r'<div class="row-main"><div class="row-name"><span data-fi="0">old-x</span></div>', other)
    assert "msr" not in other.split("data-fhead>")[1].split("<details")[0]


def test_sheet_lines_and_icons(land, monkeypatch):
    card = _card(_body(), "edge")
    base = _grp(card, "base")
    assert (f'<a hidden href="/code/edge/develop/tree">{ui.icon("folder_open")}파일 트리</a>') in base
    assert re.search(r'<a class="pkside" href="/code/edge/develop/changes"[^>]*>' + re.escape(ui.icon("difference")) + "변경 보기</a>", base)
    assert base.index("파일 트리</a>") < base.index("변경 보기</a>")
    mates = _grp(card, "mates")
    n = mates.count("data-lsheet=")
    assert n == 2 and mates.count(ui.icon("difference") + "변경 보기</a>") == n
    assert mates.count(ui.icon("swap_horiz") + " 원격 보기 바꿔 열기</button>") == n
    sha = land.shas["for-meritz"]
    monkeypatch.setattr(remoteview, "view_state", lambda key: {
        "exists": True, "head_known": True, "cur": {"branch": "origin/for-meritz", "sha": sha}, "prev": None, "job": None, "failure": None})
    assert ui.icon("open_in_new") + "code-server 에서 열기</a>" in _grp(_card(_body(), "edge"), "mates")
    # 받기 조각도 같은 행이다(갈아 끼운 뒤에도 판이 열린다)
    assert codeview.landing_fragment("edge", {})["group_html"].count("data-lsheet=") == n


def test_css_drawn_icon_is_in_the_font():
    """행 앞 아이콘은 행마다 요소를 더하지 않고 CSS 로 그린다 — 소스 스캔이 CSS 를 안 보므로 이름을 여기서 붙든다."""
    assert re.findall(r'content:"([a-z_0-9]+)"', codeview._LANDING_PHONE) == ["graph_1"]
    assert "graph_1" in icon_scan.manifest_names() and icon_scan.scan_sources().get("graph_1")


# ── 「가져오기」 하나 ─────────────────────────────────────────────────────

def _fetch_all(html):
    m = re.search(r'<div class="card lfindcard"><form method="get".*?</form>(<form method="post" action="/code/fetch" '
                  r'class="lfetch lfall">.*?</form>)</div>', _markup(html), re.S)
    assert m                                                                 # 거르기 폼 밖 형제(폼 안에 폼은 못 선다)
    return m.group(1)


def test_one_fetch_button_next_to_the_filter(land):
    f = _fetch_all(_body())
    assert 'name="repo" value=""' in f and re.search(r'name="back" value="/code" data-lback', f)
    assert "disabled" not in f and _markup(_body()).count("lfall") == 1


def test_fetch_button_is_off_while_any_repo_is_fetching(land, monkeypatch):
    real = fetchstate.state
    monkeypatch.setattr(fetchstate, "state", lambda k: dict(real(k), state="run") if k == "claude" else real(k))
    assert 'type="submit" data-keep-label="clash" title="가져오기 — origin 에서 지금 받는다. 끝날 때까지 기다린다" disabled aria-busy="true"' in _fetch_all(_body())


# ── 꼴은 폰 질의 안, [data-land] 안 ──────────────────────────────────────────

def test_phone_look_is_scoped_to_the_landing(land, monkeypatch):
    blocks = _blocks(codeview._LANDING_PHONE, PHONE_TOUCH)
    assert len(blocks) == 1 and codeview._LANDING_PHONE == f"<style>{PHONE_TOUCH}{{{blocks[0]}}}</style>"
    for sels in re.findall(r"([^{}]+)\{[^{}]*\}", blocks[0]):
        assert all(s.startswith(("[data-land] ", "body:has([data-typing]) .sheet ")) for s in re.split(r",(?![^(]*\))", sels)), sels
    assert _decls(blocks[0], "[data-land] [data-lsheet]>:not(.row-main)")["display"] == "none"
    # 질의 밖(데스크톱)에서는 모두 받기 단추와 판 아이콘이 안 보인다
    assert ".lfall{display:none}" in codeview._LANDING_STYLE and "[data-lsheet]>:not(.row-main) .msr{display:none}" in codeview._LANDING_STYLE
    assert "lsheet" not in codepick._STYLE_REMOTE and "data-land" not in codepick._STYLE_REMOTE
    html = _body()
    assert html.count(codeview._LANDING_PHONE) == 1 and html.index(codepick._STYLE_REMOTE) < html.index(codeview._LANDING_PHONE)
    monkeypatch.setattr(ui, "chrome_on", lambda: False)                      # 패널엔 시트가 없다 — 행 안 단추가 남는다
    assert codeview._LANDING_PHONE not in _body()


def test_script_order(land):
    html = _body()
    at = [html.index(x) for x in (f'<script src="{ui.SWIPE_JS_URL}">', f"<script>{ui.CODELAND_JS}</script>")]
    assert at == sorted(at) and html.index(f"<script>{ui.CODEFIND_JS}</script>") < at[1]
    assert str(ui.CODELAND_JS) not in codepick.render()


# ── 브라우저 ────────────────────────────────────────────────────────────

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
const b = await chromium.launch();
/* `state(repo, n)` 이 받기 상태 조각의 답이다. 쪽은 `/start` 하나, 떠난 주소는 seen 에 적는다 */
async function open(name, opts, state){
  const ctx = await b.newContext(opts), seen = [], n = {};
  await ctx.route('**/*', (route) => {
    const req = route.request(), u = new URL(req.url()), nav = req.isNavigationRequest();
    if (u.origin !== ORIGIN) return route.fulfill({ status: 200, body: '' });
    if (u.pathname === '/code/fetch-state') { const k = u.searchParams.get('repo'), a = state ? state(k, n[k] = (n[k] || 0) + 1) : { state: 'ok', fetch_no: 0 };
      return route.fulfill(a ? { status: 200, contentType: 'application/json', body: JSON.stringify(a) } : { status: 500, body: '' }); }
    if (!nav) return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
    if (u.pathname !== '/start') seen.push(req.method() + ' ' + decodeURIComponent(u.pathname) + (req.method() === 'POST' ? ' ' + new URLSearchParams(req.postData()).toString() : ''));
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: u.pathname === '/start' ? P[name] : '<p>away</p>' });
  });
  const page = await ctx.newPage(); await page.goto(ORIGIN + '/start');
  return { ctx, page, seen };
}
const opened = (page) => page.waitForFunction(() => { const s = document.querySelector('.sheet');
  return s.classList.contains('on') && s.getAnimations().length === 0; });
const sheet = (page) => page.evaluate(() => { const s = document.querySelector('.sheet.on'); if (!s) return null;
  const word = (e) => { const k = e.cloneNode(true); k.querySelectorAll('.msr').forEach((x) => x.remove()); return k.textContent.trim(); };
  return { t: word(s.querySelector('.sd-t')), m: s.querySelector('.sd-m').innerText, rows: [...s.querySelectorAll('.sd-lines .sd-line')].map(word),
    ics: [...s.querySelectorAll('.sd-lines .msr')].filter((e) => e.getClientRects().length).map((e) => e.textContent) }; });
const left = async (page, seen) => { for (let n = 0; n < 100 && !seen.length; n++) await page.waitForTimeout(30); return seen.slice(); };
const R = (k) => `[data-lsheet="${k}"] .row-name`;
/* 길게 누르기(이슈 #20169 — 누름은 도착지, 판은 길게) — CDP 진짜 터치로 700ms 누른 뒤 뗀다. 뗀 뒤 시트의 click 삼킴 시한(450ms)을 넘겨
   다음 누름이 먹히지 않게 기다린다 */
async function hold(page, sel){
  const el = page.locator(sel).first(); await el.evaluate((e) => e.scrollIntoView({ block: 'center' }));
  const r = await el.boundingBox(), x = r.x + r.width / 2, y = r.y + r.height / 2, cdp = await page.context().newCDPSession(page);
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] }); await page.waitForTimeout(700);
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }); await page.waitForTimeout(500);
}
function look(){
  const de = document.documentElement, vis = (e) => e.getClientRects().length > 0;
  const rows = [...document.querySelectorAll('[data-land] [data-ref]')].filter(vis);
  const one = (e) => e.getBoundingClientRect().height;
  return { over: de.scrollWidth - de.clientWidth, n: rows.length, h: rows.map((r) => r.getBoundingClientRect().height),
    ctl: rows.flatMap((r) => [...r.querySelectorAll('button,a:not(.row-main)')].filter(vis)).length,
    name: rows.map((r) => one(r.querySelector('.row-name'))), tail: rows.map((r) => one(r.querySelector('.row-detail'))),
    spill: rows.filter((r) => [...r.querySelectorAll('.row-name,.row-name>*,.row-detail')].some((e) => e.getBoundingClientRect().right > r.getBoundingClientRect().right)).length,
    ic: rows.map((r) => getComputedStyle(r, '::before').content), fetch: [...document.querySelectorAll('[action$="/code/fetch"] button')].filter(vis).length,
    never: (() => { const e = document.querySelector('.seenc.never'); return [getComputedStyle(e).color, getComputedStyle(e.parentNode).color]; })(),
    stamp: [...document.querySelectorAll('.lstate .fst')].filter(vis).length, all: vis(document.querySelector('.lfall')),
    box: ['.fbox', '.lfall button'].map((s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }) };
}
try {
  const W = { phone: PHONE, mouse: { viewport: { width: 640, height: 844 } }, desk: { viewport: { width: 1280, height: 800 } } };
  for (const [k, o] of Object.entries(W)) { const { ctx, page } = await open('idle', o); await page.evaluate(() => document.querySelectorAll('[data-ffold]').forEach((d) => { d.open = true; }));
    await page.evaluate(() => document.querySelectorAll('[data-lcount]').forEach((s) => { s.textContent = ' · 이 판 12개 · 미커밋 3개'; }));
    out[k] = await page.evaluate(look); out[k].cut = await page.evaluate(() => [...document.querySelectorAll('[data-ref] .row-detail:has(>.lcut)')].filter((e) => e.getClientRects().length)
      .map((e) => { const c = e.querySelector('.lcut'); return [e.lastElementChild.getBoundingClientRect().right <= e.getBoundingClientRect().right + .5, c.scrollWidth > c.clientWidth, !!e.querySelector('[data-lcount]')]; }));
    await ctx.close(); }
  /* 방금 누른 「가져오기」(제출 가드가 끈 단추)는 상태 읽기가 끝나도 안 켠다 */
  { const { ctx, page } = await open('idle', PHONE); out.guard = await page.evaluate(() => { const b = document.querySelector('.lfall button'); b.disabled = true; b.dataset.guard = '1';
      document.querySelectorAll('[data-fetchpoll]').forEach((el) => document.dispatchEvent(new CustomEvent('wd:fetch-done', { detail: { el } }))); return b.disabled; }); await ctx.close(); }
  /* 판 — 줄마다 어디로 가나. 같은 이름 브랜치는 누른 저장소의 것으로 */
  out.sheets = {};
  for (const k of ['edge:develop', 'edge:origin/for-meritz', 'edge:origin/feature/same', 'claude:origin/feature/same']) {
    const r = { go: [] };
    for (let i = 0; i < 2; i++) { const { ctx, page, seen } = await open('idle', PHONE);
      await hold(page, R(k)); await opened(page); r.s = await sheet(page); r.stay = seen.length;
      await page.locator('.sheet .sd-line').nth(i).tap(); r.go.push(await left(page, seen)); await ctx.close(); }
    /* 누름은 판 없이 그 행의 도착지(기준 줄 = 파일 트리, 팀원 줄 = 변경 화면)로 간다 */
    { const { ctx, page, seen } = await open('idle', PHONE);
      await page.locator(R(k)).scrollIntoViewIfNeeded(); await page.tap(R(k)); r.tap = await left(page, seen); r.tapSheet = await sheet(page).catch(() => null); await ctx.close(); }   /* 떠나는 중이면 쪽이 갈린다 — 시트도 없다 */
    out.sheets[k] = r;
  }
  /* 앞 아이콘 자리(링크 밖)를 눌러도 같은 도착지(엔진 `go`), 로컬 행은 바로 변경 화면 */
  { const { ctx, page, seen } = await open('idle', PHONE), row = page.locator('[data-lsheet="edge:origin/for-meritz"]');
    await row.evaluate((e) => e.scrollIntoView({ block: 'center' })); const r = await row.boundingBox();
    await page.touchscreen.tap(r.x + 16, r.y + r.height / 2); out.icon = await left(page, seen); await ctx.close(); }
  { const { ctx, page, seen } = await open('idle', PHONE); await page.tap('[data-ref="old-x"]'); out.local = await left(page, seen); await ctx.close(); }
  /* 새 탭으로 여는 누름은 안 막는다, 마우스 창과 스크립트 없는 폰은 링크 그대로 */
  { const { ctx, page } = await open('idle', PHONE); const [p2] = await Promise.all([ctx.waitForEvent('page'), page.click(R('edge:origin/for-meritz'), { modifiers: ['Control'] })]);
    out.tab = [!!p2, await sheet(page)]; await ctx.close(); }
  for (const [k, o] of [['mouseRow', { viewport: { width: 640, height: 844 } }], ['nojs', { ...PHONE, javaScriptEnabled: false }]]) {
    const { ctx, page, seen } = await open('idle', o); await page.click(R('edge:origin/for-meritz')); out[k] = await left(page, seen); await ctx.close(); }
  /* 거르는 중 — 칠한 글자가 든 행도 판이 열리고 받기 폼은 친 값으로 돌아온다 */
  { const { ctx, page, seen } = await open('idle', PHONE); await page.fill('[data-wd-filter]', 'meritz'); await page.waitForSelector('[data-lgrid][data-typing]');
    out.typed = await page.evaluate(look); await hold(page, R('edge:origin/for-meritz')); await opened(page); out.typedSheet = await sheet(page); await page.tap('.sheet .sclose');
    await page.waitForFunction(() => !document.querySelector('.sheet.on')); await page.tap('.lfall button'); out.post = await left(page, seen); await ctx.close(); }
  /* 받기 조각이 행을 갈아 끼운 뒤 — 판이 열려 있던 채로도 새 행에서 누르고, 다시 눌러도 열린다 */
  { let go = false; const { ctx, page, seen } = await open('busy', PHONE, (k) => go || k !== 'edge' ? { state: 'ok', fetch_no: k === 'edge' ? 9 : 0, ...(k === 'edge' ? { group_html: P.frag } : {}) } : { state: 'run', fetch_no: 0 });
    const off = () => page.evaluate(() => document.querySelector('.lfall button').disabled);
    await page.waitForTimeout(150); out.busy = [await off()];
    await hold(page, R('edge:origin/for-meritz')); await opened(page); await page.evaluate(() => { window._old = document.querySelector('[data-lsheet="edge:origin/for-meritz"]'); });
    go = true; await page.waitForFunction(() => !window._old.isConnected); out.busy.push(await off());
    await page.locator('.sheet .sd-line').nth(0).tap(); out.swapGo = await left(page, seen); await ctx.close(); }
  { const { ctx, page } = await open('busy', PHONE, (k) => ({ state: 'ok', fetch_no: 9, ...(k === 'edge' ? { group_html: P.frag } : {}) }));
    await page.waitForFunction(() => !document.querySelector('.lfall button').disabled); await hold(page, R('edge:origin/for-meritz')); await opened(page);
    out.swapOpen = (await sheet(page)).t; await ctx.close(); }
  /* 조각 없이 끝난 받기와 상태를 끝내 못 읽은 경우에도 켜진다. 한 저장소가 남았으면 꺼진 채다 */
  { const { ctx, page } = await open('busy', PHONE, () => ({ state: 'ok', fetch_no: 0 }));
    out.plain = await page.waitForFunction(() => !document.querySelector('.lfall button').disabled).then(() => page.evaluate(() => document.querySelector('.lfall button').hasAttribute('aria-busy'))); await ctx.close(); }
  { const { ctx, page } = await open('busy', PHONE, (k) => k === 'edge' ? null : { state: 'ok', fetch_no: 0 });
    out.dead = await page.waitForFunction(() => !document.querySelector('.lfall button').disabled).then(() => true); await ctx.close(); }
  { const { ctx, page } = await open('busy', PHONE, (k) => ({ state: k === 'edge' ? 'ok' : 'run', fetch_no: 0 }));
    await page.waitForTimeout(400); out.half = await page.evaluate(() => document.querySelector('.lfall button').disabled); await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _run(land, tmp_path, monkeypatch):
    """브라우저 한 번에 모든 장면을 돈다."""
    _two(land)
    helpers.mate_push(land.e, LONG, {"l.txt": "1\n"}, "아주 긴 제목 " * 12)
    for i in range(4):
        helpers.mate_push(land.e, f"mate-{i}", {f"{i}.txt": "1\n"}, f"접이 안 {i}")
    g = helpers.git
    g(land.e.mine, "fetch", "-q", "origin")
    g(land.e.mine, "worktree", "add", "-q", "-b", "worktree-" + "wide-" * 12, str(land.e.mine / ".worktrees" / ("wide-" * 12)))
    g(land.e.mine / ".worktrees" / ("wide-" * 12), "commit", "-q", "--allow-empty", "-m", "로컬에서 쓴 아주 긴 커밋 제목 " * 6)
    codeview._BRANCH_MAP_CACHE.clear()
    remotebranch.invalidate()
    monkeypatch.setattr(remotebranch, "OPEN_ROWS", 20)                       # 누를 행이 접이 밖에 있게
    monkeypatch.setattr(remotebranch, "POLL_MS", 60)
    pages = {"idle": inline_assets(_body()), "frag": codeview.landing_fragment("edge", {})["group_html"]}
    real = fetchstate.state
    monkeypatch.setattr(fetchstate, "state", lambda k: dict(real(k), state="run"))
    pages["busy"] = inline_assets(_body())
    (tmp_path / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    js = tmp_path / "land.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "pages.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_in_a_real_browser(land, tmp_path, monkeypatch):
    out = _run(land, tmp_path, monkeypatch)
    _check_rows(out)
    _check_sheets(out["sheets"])
    _check_links(out)
    _check_filter_and_fetch(out)


def _check_rows(out):
    x = out["phone"]
    assert x["over"] == 0 and x["n"] > 10 and x["ctl"] == 0 and x["spill"] == 0
    assert all(64 <= h <= 72 for h in x["h"]), x["h"]
    assert max(x["name"]) <= 24 and max(x["tail"]) <= 20                     # 긴 이름도 한 줄씩
    assert set(x["ic"]) == {'"graph_1"'} and x["never"][0] != x["never"][1]
    assert x["all"] and x["fetch"] == 1 and x["stamp"] == 2                  # 받기 단추 하나, 마지막 받기 글은 저장소마다
    # 로컬 줄 꼬리는 커밋 제목만 줄고 시각과 셈은 다 보인다 — 로컬 줄은 판이 없어 잘린 글을 볼 자리가 없다(리뷰 Important 2)
    assert all(seen for seen, _cut, _n in x["cut"]) and any(cut and n for _seen, cut, n in x["cut"]), x["cut"]
    assert out["guard"] is True
    (fl, ft, fr, fb), (bl, bt, br, bb) = x["box"]
    assert fr <= bl and br <= 390 and abs((ft + fb) - (bt + bb)) <= 2 and bb - bt >= 44
    for w in ("mouse", "desk"):                                             # 마우스 창은 종전 꼴
        y = out[w]
        assert y["over"] == 0 and not y["all"] and y["fetch"] == 2 and y["ctl"] > 10 and set(y["ic"]) == {"none"}, w
        assert y["never"][0] == y["never"][1], w


def _check_sheets(s):
    base, mer = s["edge:develop"], s["edge:origin/for-meritz"]
    assert base["s"]["t"].startswith("develop") and base["s"]["rows"] == ["파일 트리", "변경 보기"] and base["stay"] == 0
    assert base["s"]["ics"] == ["folder_open", "difference"]
    assert base["go"] == [["GET /code/edge/develop/tree"], ["GET /code/edge/develop/changes"]]
    assert base["tap"] == ["GET /code/edge/develop/tree"] and base["tapSheet"] is None       # 누름은 도착지(이슈 #20169)
    assert mer["s"]["t"] == "for-meritz" and mer["s"]["m"].startswith("아직 안 봄 · ") and mer["s"]["ics"] == ["difference", "swap_horiz"]
    for key, name in (("edge", "for-meritz"), ("edge", SAME), ("claude", SAME)):
        x = s[f"{key}:origin/{name}"]
        assert x["s"]["rows"] == ["변경 보기", "원격 보기 바꿔 열기"] and x["stay"] == 0
        assert x["go"][0] == [f"GET /code/{key}/origin/{name}/changes"]
        assert x["tap"] == [f"GET /code/{key}/origin/{name}/changes"] and x["tapSheet"] is None
        assert len(x["go"][1]) == 1 and x["go"][1][0].startswith(f"POST /o/remote-view/{key}/switch ")


def _check_links(out):
    assert out["icon"] == ["GET /code/edge/origin/for-meritz/changes"] and out["local"] == ["GET /code/edge/old-x/changes"]
    assert out["tab"] == [True, None]
    assert out["mouseRow"] == out["nojs"] == ["GET /code/edge/origin/for-meritz/changes"]


def _check_filter_and_fetch(out):
    t = out["typed"]
    assert t["over"] == 0 and t["n"] == 1 and t["ctl"] == 0 and 64 <= t["h"][0] <= 72
    assert out["typedSheet"]["t"] == "for-meritz" and out["typedSheet"]["m"].startswith("EdgeSquare · ")
    assert len(out["post"]) == 1 and out["post"][0].startswith("POST /code/fetch ")
    assert "repo=&" in out["post"][0] and "back=%2Fcode%3Fq%3Dmeritz" in out["post"][0]
    assert out["busy"] == [True, False] and out["swapGo"] == ["GET /code/edge/origin/for-meritz/changes"]
    assert out["swapOpen"] == "for-meritz" and out["plain"] is False and out["dead"] is True and out["half"] is True
