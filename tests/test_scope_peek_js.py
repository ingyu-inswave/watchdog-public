"""잠시 보기의 브라우저 쪽(web/scope.js, 이슈 #20179 판 4 작업 8 — r1 판단 26·48, r2 판단 72) — 진짜 브라우저로 잰다.

- 띠가 선 화면(`<html data-peek-word>`)의 목록 링크·같은 화면 보기 바꾸기 링크·GET 폼은 `repo=` 를 잇고, 레일·하단 탭·메뉴 시트·서브탭·띠 자신·
  따라가지 않는 화면 링크는 잇지 않는다. 나중에 갈아 끼운 조각의 행도 잇는다.
- `Esc` 는 지금 주소에서 `repo=` 를 뺀 주소로 간다 — 글 칸 안이나 다른 것이 먼저 받은 Esc 는 건드리지 않는다.
- 고르개에서 고르면 잠시 보기가 끝난다 — 다시 받기 전에 주소의 `repo=` 를 빼고(방문 기록은 그대로), 다 받으면 띠와 표지를 걷고 이은 링크를
  되돌린다. 받지 못해 앞 범위로 되돌리면 주소도 되돌리고 띠는 남는다.
Playwright·node 가 없으면 건너뛴다."""
import json
import subprocess

import pytest

import ui
from test_decpanel_js import PW, needs_browser

pytestmark = needs_browser

_PAGE = r"""<!doctype html><html lang="ko" data-peek="EdgeSquare" data-peek-word="edge"><meta charset="utf-8"><body>
<aside class="drawer"><button class="dscope" data-scope-open data-scope-word="claude" data-scope-token="T">
  <span class="dscn" data-scope-name>claude-home</span></button>
  <div class="dpeek" data-peek-only>이 화면만 EdgeSquare</div><a id="rail" href="/issues">이슈</a></aside>
<div class="top"><h1>이슈</h1><div class="chips wf-seg" data-tabs><a id="made" href="/issues?view=made">만든 순</a></div>
  <span class="ptag" data-peek-only>EdgeSquare · 잠시 보기</span></div>
<div class="chips" data-subnav="/issues"><a id="sub" href="/decisions">결정</a></div>
<div class="pkband" data-peek-band><a id="keep" href="/issues?view=made&repo=edge" data-scope-to="edge" data-scope-url="/scope"
  data-scope-token="T">EdgeSquare로 바꾸기</a><a id="drop" href="/issues?view=made" data-peek-drop>claude-home로 돌아가기</a></div>
<main id="list"><a id="row" href="/issues/5">#5</a><a id="talk" href="/issues/5/talk#end">대화</a>
  <a id="dec" href="/decisions?f=all">결정 전체</a><a id="infra" href="/infra">현황</a><a id="ext" href="https://else.test/issues">밖</a>
  <a id="had" href="/merge?repo=all">전체 줄</a>
  <form id="find" action="/issues" method="get"><input name="q" id="q"></form>
  <form id="post" action="/issues/5/close" method="post"></form></main>
<nav><a id="tab" href="/issues">이슈</a></nav>
<div class="sheet"><a id="sheet" href="/merge">머지 큐</a></div>
<button id="tipb" data-tip="풍선">풍선 단추</button>
<script>__TIP__</script><script>__SRC__</script></body></html>"""

_JS = r"""
import { chromium } from '__PW__';
const ORIGIN = 'https://h', out = {};
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const PAGE = __PAGE__;
async function open(path){
  const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
  const log = { gets: [], posts: [] };
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (req.method() === 'POST') { log.posts.push(u.pathname + ' ' + (req.postData() || '')); return route.fulfill({ status: 204, body: '' }); }
    log.gets.push(u.pathname + u.search);
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: PAGE });
  });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + path);
  return { ctx, page, log };
}
const hrefs = (page) => page.evaluate(() => {
  const o = {}; document.querySelectorAll('a[id]').forEach((a) => { o[a.id] = a.getAttribute('href'); }); return o; });
try {
  /* 잇기 — 처음 그린 것과 나중에 끼운 조각 */
  { const { ctx, page } = await open('/issues?repo=edge');
    out.first = await hrefs(page);
    out.form = await page.evaluate(() => [...document.querySelectorAll('form')].map((f) => f.id + ':' + [...f.querySelectorAll('input[name=repo]')].map((i) => i.value).join(',')));
    await page.evaluate(() => { document.getElementById('list').insertAdjacentHTML('beforeend', '<div><a id="late" href="/issues/9">#9</a></div>'); });
    await wait(50);
    out.late = (await hrefs(page)).late;
    await ctx.close(); }
  /* Esc — 글 칸 안은 그대로, 밖은 repo= 를 뺀 주소로 */
  { const { ctx, page, log } = await open('/issues?view=made&repo=edge');
    await page.focus('#q'); await page.keyboard.press('Escape'); await wait(100);
    out.escInField = log.gets.slice();
    await page.evaluate(() => document.activeElement.blur());
    await page.keyboard.press('Escape'); await page.waitForURL('**/issues?view=made');
    out.escOut = log.gets.slice();
    await ctx.close(); }
  /* 다른 것이 먼저 받은 Esc 는 건드리지 않는다 */
  { const { ctx, page, log } = await open('/issues?repo=edge');
    await page.evaluate(() => document.addEventListener('keydown', (e) => { if (e.key === 'Escape') e.preventDefault(); }));
    await page.keyboard.press('Escape'); await wait(100);
    out.escTaken = log.gets.slice();
    await ctx.close(); }
  /* 풍선이 선 단추의 Esc 는 풍선이 먼저 먹는다(리뷰 Minor 2) — 한 번은 풍선만 닫고, 다음 Esc 가 잠시 보기를 푼다 */
  { const { ctx, page, log } = await open('/issues?repo=edge');
    await page.evaluate(() => document.addEventListener('keydown', (e) => { window.__prevented = e.defaultPrevented; }));
    await page.focus('#tipb'); await page.keyboard.press('Escape'); await wait(100);
    out.escTip1 = log.gets.slice();
    out.tipPrevented = await page.evaluate(() => window.__prevented);
    await page.keyboard.press('Escape'); await page.waitForURL('**/issues');
    out.escTip2 = log.gets.slice();
    await ctx.close(); }
  /* 마우스로 눌러 초점만 남은 단추는 풍선이 없다 — 첫 Esc 가 잠시 보기를 푼다 */
  { const { ctx, page, log } = await open('/issues?repo=edge');
    await page.click('#tipb'); await page.keyboard.press('Escape'); await page.waitForURL('**/issues');
    out.escTipMouse = log.gets.slice();
    await ctx.close(); }
  /* 고르개에서 고름 — 받으면 띠를 걷고 링크를 되돌린다 */
  { const { ctx, page, log } = await open('/issues?view=made&repo=edge');
    const n0 = await page.evaluate(() => history.length);
    await page.evaluate(() => { window.wdFresh = { refresh: () => { window.__at = location.search; return Promise.resolve(true); } }; });
    await page.evaluate(() => window.wdScope.change('none', '저장소 없음'));
    await wait(150);
    out.pick = await page.evaluate(() => ({ search: location.search, at: window.__at, peek: document.documentElement.getAttribute('data-peek'),
      band: !!document.querySelector('[data-peek-band]'), only: document.querySelectorAll('[data-peek-only]').length,
      repoInputs: document.querySelectorAll('input[name=repo]').length, name: document.querySelector('[data-scope-name]').textContent }));
    out.pickHrefs = await hrefs(page);
    out.pickLen = (await page.evaluate(() => history.length)) - n0;
    out.pickPosts = log.posts.slice();
    await ctx.close(); }
  /* 받지 못해 되돌림 — 주소도 되돌리고 띠는 남는다 */
  { const { ctx, page, log } = await open('/issues?view=made&repo=edge');
    await page.evaluate(() => { window.wdFresh = { refresh: () => Promise.resolve(false) }; });
    await page.evaluate(() => window.wdScope.change('none', '저장소 없음'));
    await wait(150);
    out.fail = await page.evaluate(() => ({ search: location.search, band: !!document.querySelector('[data-peek-band]'),
      row: document.getElementById('row').getAttribute('href') }));
    out.failPosts = log.posts.slice();
    await ctx.close(); }
  /* 기억한 범위를 다시 고르면 잠시 보기를 끝낸다(돌아가기와 같다) */
  { const { ctx, page, log } = await open('/issues?repo=edge');
    await page.evaluate(() => window.wdScope.change('claude', 'claude-home'));
    await page.waitForURL('**/issues');
    out.same = { gets: log.gets.slice(), posts: log.posts.slice() };
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    """장면 전부를 한 번 돈다 — 시험마다 브라우저를 다시 띄우지 않는다."""
    tmp_path = tmp_path_factory.mktemp("peekjs")
    page = (_PAGE.replace("__SRC__", ui.SCOPE_JS.replace("</script", "<\\/script"))
            .replace("__TIP__", ui.TIP_JS.replace("</script", "<\\/script")))
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs").replace("__PAGE__", json.dumps(page)), encoding="utf-8")
    p = subprocess.run(["node", str(js)], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_peek_carries_list_links_and_view_switches_but_not_navigation(got):
    f = got["first"]
    assert f["row"] == "https://h/issues/5?repo=edge" and f["talk"] == "https://h/issues/5/talk?repo=edge#end"
    assert f["dec"] == "https://h/decisions?f=all&repo=edge" and f["made"] == "https://h/issues?view=made&repo=edge"
    assert got["late"] == "https://h/issues/9?repo=edge"                       # 나중에 끼운 조각의 행
    # 메뉴로 가는 길·띠·따라가지 않는 화면·바깥·이미 범위가 있는 링크는 그대로
    assert (f["rail"], f["tab"], f["sheet"], f["sub"]) == ("/issues", "/issues", "/merge", "/decisions")
    assert (f["keep"], f["drop"]) == ("/issues?view=made&repo=edge", "/issues?view=made")
    assert (f["infra"], f["ext"], f["had"]) == ("/infra", "https://else.test/issues", "/merge?repo=all")
    assert got["form"] == ["find:edge", "post:"]                               # GET 폼만 숨은 칸


def test_escape_drops_the_peek_unless_someone_else_took_it(got):
    assert got["escInField"] == ["/issues?view=made&repo=edge"]                 # 글 칸 안 Esc 는 칸의 몫
    assert got["escOut"] == ["/issues?view=made&repo=edge", "/issues?view=made"]
    assert got["escTaken"] == ["/issues?repo=edge"]
    assert got["escTip1"] == ["/issues?repo=edge"] and got["escTip2"] == ["/issues?repo=edge", "/issues"]
    assert got["escTipMouse"] == ["/issues?repo=edge", "/issues"]             # 풍선이 안 선 단추(마우스 초점)는 첫 Esc 를 먹지 않는다
    assert got["tipPrevented"] is False          # 풍선 닫기는 표지만 단다 — 뒤의 Esc 손잡이(행 돌아가기·판 닫기)는 그대로 돈다


def test_number_answer_grace_escape_is_taken_by_the_key_layer():
    """숫자 답 유예 중의 Esc 는 유예를 되돌리는 일이다(web/keys.js) — 먹었다고 알려 잠시 보기 Esc 가 비켜 간다(리뷰 Minor 2)."""
    assert "if(pend){e.preventDefault();disarm();return;}" in ui.KEYS_JS


def test_picking_during_a_peek_ends_it_before_the_refetch(got):
    pick = got["pick"]
    assert got["pickPosts"] == ["/scope repo=none&token=T"]
    assert pick["at"] == "?view=made" and pick["search"] == "?view=made"      # 다시 받기는 새 범위(쿠키)를 받는다
    assert pick["peek"] is None and not pick["band"] and pick["only"] == 0 and pick["repoInputs"] == 0
    assert pick["name"] == "저장소 없음" and got["pickLen"] == 0                 # 방문 기록은 늘지 않는다
    assert got["pickHrefs"]["row"] == "/issues/5" and got["pickHrefs"]["made"] == "/issues?view=made"


def test_failed_pick_during_a_peek_puts_the_peek_back(got):
    assert got["failPosts"] == ["/scope repo=none&token=T", "/scope repo=claude&token=T"]
    assert got["fail"] == {"search": "?view=made&repo=edge", "band": True, "row": "https://h/issues/5?repo=edge"}


def test_picking_the_remembered_scope_during_a_peek_goes_back(got):
    assert got["same"] == {"gets": ["/issues?repo=edge", "/issues"], "posts": []}


# ── 폰 고르개(상세 시트) 위에서 잠시 보기를 끝낸다(판 6 작업 3 고침 — 작업 2 고침 2 걱정 2) ──────────────────
# 폰은 판이 셸 상세 시트(web/sheet.js)라 기록 칸 하나(`{esqSheet:1}`)를 쌓는다. 고르면 시트를 닫고(그 칸을 `history.back()` 으로 걷는다 — 비동기)
# 잠시 보기를 끝내며 주소의 `repo=` 를 뺀다(replaceState). 뺀 주소가 걷히는 칸에 떨어지면 내려앉은 칸은 옛 잠시 보기 주소 그대로다.
_PHONE_JS = r"""
import { chromium } from '__PW__';
const ORIGIN = 'https://h', out = {};
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const PAGE = __PAGE__, PICKER = __PICKER__;
try {
  for (const [key, st] of [['ok', true], ['fail', false]]) {
    const ctx = await b.newContext({ viewport: { width: 390, height: 800 }, isMobile: true, hasTouch: true });
    const posts = [];
    await ctx.route('**/*', async (route) => {
      const req = route.request(), u = new URL(req.url());
      if (u.origin !== ORIGIN) return route.abort();
      if (req.method() === 'POST') { posts.push(req.postData() || ''); return route.fulfill({ status: 204, body: '' }); }
      if (u.pathname === '/scope/picker') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: PICKER });
      return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: PAGE });
    });
    const page = await ctx.newPage();
    await page.goto(ORIGIN + '/issues?view=made&repo=edge');
    await page.evaluate((st) => { window.wdFresh = { refresh: () => new Promise((r) => setTimeout(() => r(st), 120)) }; }, st);
    const n0 = await page.evaluate(() => history.length);
    await page.tap('.dscope');
    await page.waitForSelector('.sheet.on .scp-o');
    out[key + 'Open'] = await page.evaluate(() => !!(history.state && history.state.esqSheet));
    await page.tap('.sheet .scp-o[data-scope-word="none"]');
    await wait(700);
    out[key] = await page.evaluate(() => ({ search: location.search, sheet: !!(history.state && history.state.esqSheet),
      open: document.querySelector('.sheet').classList.contains('on'), band: !!document.querySelector('[data-peek-band]') }));
    out[key + 'Len'] = (await page.evaluate(() => history.length)) - n0;
    out[key + 'Posts'] = posts.slice();
    await ctx.close();
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""

_PICKER = ('<div data-scope-picker data-scope-current="claude"><button type="button" class="scp-o" data-scope-word="none" data-scope-name="저장소 없음">'
           '저장소 없음</button><button type="button" class="scp-o on" data-scope-word="claude" data-scope-name="claude-home">claude-home</button></div>')


def test_phone_sheet_pick_during_a_peek_leaves_the_address_unpeeked(tmp_path):
    """쿠키 길·폰 390 — 잠시 보기 화면에서 시트 고르개로 고르면 시트가 걷힌 뒤 내려앉은 칸의 주소에서도 `repo=` 가 빠져 있다(사외 길 `relaySet` 과
    같은 꼴로 다시 적는다). 받지 못해 되돌리면 그 칸에 잠시 보기 주소가 돌아오고 띠도 남는다. 방문 기록은 늘지 않는다."""
    page = (_PAGE.replace("<body>", '<body><div class="sheetscrim"></div>')
            .replace("__SRC__", ui.SCOPE_JS.replace("</script", "<\\/script"))
            .replace("<script>__TIP__</script>", "<script>" + ui.SHEET_JS.replace("</script", "<\\/script") + "</script>"))
    js = tmp_path / "phone.mjs"
    js.write_text(_PHONE_JS.replace("__PW__", PW + "/index.mjs").replace("__PAGE__", json.dumps(page))
                  .replace("__PICKER__", json.dumps(_PICKER)), encoding="utf-8")
    p = subprocess.run(["node", str(js)], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["okOpen"] is True and got["failOpen"] is True                     # 시트가 기록 칸을 쌓은 위에서 고른다
    assert got["okPosts"] == ["repo=none&token=T"]
    assert got["ok"] == {"search": "?view=made", "sheet": False, "open": False, "band": False} and got["okLen"] == 1
    assert got["failPosts"] == ["repo=none&token=T", "repo=claude&token=T"]
    assert got["fail"] == {"search": "?view=made&repo=edge", "sheet": False, "open": False, "band": True}
