"""사외 길의 브라우저 쪽(web/scope.js, 이슈 #20179 판 6 작업 2 — r1 판단 52, 결정 20179.19 갈림길 1) — 진짜 브라우저로 잰다.

서버가 `<html data-relay-scope="<낱말>">` 로 사외 길임을 알리면:
- 같은 출처·접두 아래의 모든 링크(레일·하단 탭·메뉴 시트·검색 창·서브탭 포함 — 판단 72 의 「안 붙인다」는 쿠키 길 몫)와 GET 폼에 탭의 `repo=` 를
  잇는다. 바깥·접두 밖·조각만·이미 `repo=` 가 있는 링크, `[data-nocarry]` 는 그대로다. 나중에 끼운 조각도 잇는다.
- 같은 출처 GET `fetch` 에도 잇는다(POST·`Request`·바깥은 그대로).
- 고르면 `POST /scope` 없이 주소의 `repo=` 를 갈고(방문 기록은 그대로) 이은 링크를 새 낱말로 다시 잇는다. 「전체」면 `repo=` 를 빼고 링크를
  되돌린다. 받지 못하면 주소·링크·이름을 되돌린다.
- 「전체」 탭과 쿠키가 있는 길(표지 없음)은 링크도 `fetch` 도 건드리지 않는다.
Playwright·node 가 없으면 건너뛴다."""
import json
import re
import subprocess

import pytest

import ui
from test_decpanel_js import PW, needs_browser

pytestmark = needs_browser

_PAGE = r"""<!doctype html><html lang="ko"__MARK__><meta charset="utf-8"><script>window.WD_BASE='/r/abc';</script><body>
<aside class="drawer"><button class="dscope" data-scope-open data-scope-word="__WORD__" data-scope-token="T">
  <span class="dscn" data-scope-name>EdgeSquare</span></button><a id="rail" href="/r/abc/issues">이슈</a>
  <a id="code" href="/r/abc/code">코드</a><a id="sec" href="/r/abc/secretary">조수</a></aside>
<div class="chips" data-subnav="/issues"><a id="sub" href="/r/abc/decisions">결정</a></div>
<main id="list"><a id="row" href="/r/abc/issues/5">#5</a><a id="talk" href="/r/abc/issues/5/talk#end">대화</a>
  <a id="infra" href="/r/abc/infra">현황</a><a id="code2" href="/r/abc/code/edge/tree">코드 안</a><a id="ext" href="https://else.test/issues">밖</a><a id="out" href="/other/issues">접두 밖</a>
  <a id="had" href="/r/abc/merge?repo=all">전체 줄</a><a id="hash" href="#top">위로</a><a id="js" href="javascript:void(0)">js</a>
  <span data-nocarry><a id="keep" href="/r/abc/keys">그대로</a></span>
  <form id="find" action="/r/abc/issues" method="get"><input name="q" id="q"></form>
  <form id="post" action="/r/abc/issues/5/close" method="post"></form>
  <form id="lfind" class="lfind" action="/r/abc/code" method="get"><input name="q"></form></main>
<nav><a id="tab" href="/r/abc/issues">이슈</a></nav>
<div class="sheet"><a id="sheet" href="/r/abc/merge">머지 큐</a></div>
<div class="sw-layer"><a id="search" href="/r/abc/issues/7">#7</a></div>
<script>__SRC__</script>__PANEL__<script>window.__swGo=(function(){__SWGO__;return go;})();</script></body></html>"""

_JS = r"""
import { chromium } from '__PW__';
const ORIGIN = 'https://h', out = {};
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const PAGES = __PAGES__;
async function open(kind, path){
  const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
  const log = { gets: [], posts: [], refs: [] };
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    log.refs.push([req.method(), u.pathname + u.search, (req.headers().referer || '').replace(ORIGIN, '')]);
    if (req.method() === 'POST') { log.posts.push(u.pathname + u.search); return route.fulfill({ status: 409, body: '' }); }
    log.gets.push(u.pathname + u.search);
    /* 경로마다 다른 문서(고침 2 — Referer 로 정한 화면) — `<종류>:<경로>` 가 있으면 그것 */
    const body = PAGES[kind + ':' + u.pathname] || PAGES[kind];
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
  });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + path);
  return { ctx, page, log };
}
const hrefs = (page) => page.evaluate(() => {
  const o = {}; document.querySelectorAll('a[id]').forEach((a) => { o[a.id] = a.getAttribute('href'); }); return o; });
const forms = (page) => page.evaluate(() => [...document.querySelectorAll('form')].map((f) => f.id + ':' + [...f.querySelectorAll('input[name=repo]')].map((i) => i.value).join(',')));
const wforms = (page) => page.evaluate(() => [...document.querySelectorAll('form')].map((f) => f.id + ':' + [...f.querySelectorAll('input[name=wdscope]')].map((i) => i.value).join(',')));
const here = (page) => page.evaluate(() => location.pathname + location.search + location.hash);
/* 같은 출처 받기 넷 — GET 글 주소·GET URL·POST·Request·바깥 접두 — 뒤 받은 주소를 기록에서 읽는다 */
const fetches = (page) => page.evaluate(async () => {
  await fetch('/r/abc/menu-counts', { cache: 'no-store' });
  await fetch(new URL('/r/abc/statusbar?pane=x', location.href));
  await fetch('/r/abc/scope', { method: 'POST', body: 'repo=x' });
  await fetch(new Request('/r/abc/fresh?since=1'));
  await fetch('/r/abc/merge?repo=all');
  await fetch('/other/x');
  return !!window.fetch.wdRelay;
});
try {
  /* 사외 길 — 처음 그린 것·나중에 끼운 조각·받기 */
  { const { ctx, page, log } = await open('relay', '/r/abc/issues?repo=edge');
    out.first = await hrefs(page);
    out.forms = await forms(page);
    out.wforms = await wforms(page);
    await page.evaluate(() => { document.getElementById('list').insertAdjacentHTML('beforeend', '<div><a id="late" href="/r/abc/issues/9">#9</a></div>'); });
    await wait(50);
    out.late = (await hrefs(page)).late;
    log.gets.length = 0;
    out.wrapped = await fetches(page);
    out.gets = log.gets.slice(); out.posts = log.posts.slice();
    await ctx.close(); }
  /* 사외 길 「전체」 탭 — 잇지 않는다(감싸기는 선다) */
  { const { ctx, page, log } = await open('relayAll', '/r/abc/issues');
    out.allHrefs = await hrefs(page);
    log.gets.length = 0;
    out.allWrapped = await fetches(page);
    out.allGets = log.gets.slice();
    await ctx.close(); }
  /* 쿠키가 있는 길 — 표지가 없으면 넓히지 않고 감싸지도 않는다 */
  { const { ctx, page, log } = await open('cookie', '/r/abc/issues');
    out.cookieHrefs = await hrefs(page);
    out.cookieForms = await forms(page);
    out.cookieWforms = await wforms(page);
    log.gets.length = 0;
    out.cookieWrapped = await fetches(page);
    out.cookieGets = log.gets.slice();
    await ctx.close(); }
  /* 사외 길에서 고름 — 주소를 갈고 다시 받는다, POST 는 없다 */
  { const { ctx, page, log } = await open('relay', '/r/abc/issues?view=made&repo=edge#x');
    const n0 = await page.evaluate(() => history.length);
    await page.evaluate(() => { window.wdFresh = { refresh: () => { window.__at = location.search;
      return fetch('/r/abc/issues?view=made&frag=1').then(() => true); } }; });
    log.gets.length = 0;
    await page.evaluate(() => window.wdScope.change('none', '저장소 없음'));
    await wait(200);
    out.pick = await page.evaluate(() => ({ url: location.pathname + location.search + location.hash, at: window.__at,
      mark: document.documentElement.getAttribute('data-relay-scope'), name: document.querySelector('[data-scope-name]').textContent,
      word: document.querySelector('.dscope').getAttribute('data-scope-word') }));
    out.pickHrefs = await hrefs(page);
    out.pickForms = await forms(page);
    out.pickGets = log.gets.slice(); out.pickPosts = log.posts.slice();
    out.pickLen = (await page.evaluate(() => history.length)) - n0;
    /* 「전체」로 — `repo=` 를 빼고 링크를 되돌린다 */
    await page.evaluate(() => window.wdScope.change('all', '전체'));
    await wait(200);
    out.toAll = await page.evaluate(() => ({ url: location.pathname + location.search, mark: document.documentElement.getAttribute('data-relay-scope') }));
    out.toAllHrefs = await hrefs(page);
    out.toAllForms = await forms(page);
    /* 고침 2 N-1 — 「전체」로 바꾼 뒤 다른 화면에 갔다가 뒤로 오면, 다시 받는 주소에 `repo=all` 이 있다(낡은 Referer 를 안 본다) */
    log.gets.length = 0;
    await page.click('#infra'); await page.waitForURL('**/infra*');
    await page.goBack(); await page.waitForURL('**/issues*');
    out.backGets = log.gets.slice();
    out.backUrl = await here(page);
    await ctx.close(); }
  /* 고침 2 N-2 — Referer 로 범위를 정한 화면(`data-relay-fill`)은 실리자마자 제 주소에 적고, 그 화면의 POST 는 그 주소를 Referer 로 싣는다.
     코드 화면(SKIP)은 `wdscope=` 로 적고, 그 안에서 한 번 더 옮긴 요청의 Referer 에도 남는다 */
  { const { ctx, page, log } = await open('fill', '/r/abc/infra');
    out.fillUrl = await here(page);
    out.fillMark = await page.evaluate(() => document.documentElement.hasAttribute('data-relay-fill'));
    out.fillLen = await page.evaluate(() => history.length);
    log.refs.length = 0;
    await page.evaluate(() => fetch('/r/abc/merge/auto', { method: 'POST', body: 'to=1' }));
    out.fillPostRef = log.refs.slice();
    await page.goto(ORIGIN + '/r/abc/code');
    out.codeUrl = await here(page);
    out.codeHrefs = await hrefs(page);
    out.codeWforms = await wforms(page);
    log.refs.length = 0;
    await page.click('#code2'); await page.waitForURL('**/code/edge/**');
    out.code2 = log.refs.slice();
    await ctx.close(); }
  /* 쿠키 길 — 표지가 없으면 적지 않는다(`data-relay-fill` 만 와도) */
  { const { ctx, page } = await open('cookieFill', '/r/abc/infra');
    out.cookieFillUrl = await here(page);
    out.cookieFillLen = await page.evaluate(() => history.length);
    await ctx.close(); }
  /* 스크립트 이동 — 검색 창 결과 열기(web/searchwin.js 의 `go` 그대로)는 `__off` 를 지나 탭 범위를 잇는다 */
  for (const [kind, path, key] of [['relay', '/r/abc/issues?repo=edge', 'swRelay'], ['cookie', '/r/abc/issues', 'swCookie'],
                                   ['panel', '/r/abc/issues?repo=edge&chrome=0', 'swPanel']]) {
    const { ctx, page, log } = await open(kind, path);
    log.gets.length = 0;
    out[key + 'Off'] = await page.evaluate(() => window.__off ? [window.__off('/r/abc/issues/7'), window.__off('/r/abc/code?repo=watchdog'),
      window.__off('/r/abc/secretary')] : null);
    await page.evaluate(() => window.__swGo('/r/abc/issues/7'));
    await page.waitForURL('**/issues/7*');
    out[key] = log.gets.slice();
    await ctx.close();
  }
  /* 다른 칸을 따라간다·셸 문서를 맞춘다(판 6 작업 3) — 사외 길도 `POST /scope` 없이 그 문서 주소의 `repo=` 를 갈고 링크를 다시 잇는다.
     따라간 칸은 본문을 다시 받고, 셸 맞추기(mirror)는 받지 않는다 */
  { const { ctx, page, log } = await open('relay', '/r/abc/issues?repo=edge');
    await page.evaluate(() => { window.__ref = 0; window.wdFresh = { refresh: () => { window.__ref++; return Promise.resolve(true); } }; });
    await page.evaluate(() => window.wdScope.follow('watchdog', '관제소'));
    await wait(150);
    const look = () => page.evaluate(() => ({ url: location.pathname + location.search, mark: document.documentElement.getAttribute('data-relay-scope'),
      name: document.querySelector('[data-scope-name]').textContent, rail: document.getElementById('rail').getAttribute('href'), ref: window.__ref }));
    out.follow = await look();
    await page.evaluate(() => window.wdScope.mirror('all', '전체'));
    await wait(150);
    out.mirror = await look();
    out.followPosts = log.posts.slice();
    await ctx.close(); }
  /* 폰 — 고르개 판은 상세 시트라 기록 칸 하나를 쌓고(`{esqSheet:1}`), 닫으면 그 칸을 뒤로 걷는다(web/sheet.js `rewind`). 주소 갈기는 그 칸에 떨어지므로
     걷힌 뒤 내려앉은 칸에 다시 적어야 한다 */
  { const { ctx, page } = await open('relay', '/r/abc/issues?repo=edge');
    await page.evaluate(() => { window.wdFresh = { refresh: () => Promise.resolve(true) }; history.pushState({ esqSheet: 1 }, ''); });
    await page.evaluate(() => { window.wdScope.change('all', '전체'); history.back(); });
    await wait(300);
    out.sheetPick = await here(page);
    await ctx.close(); }
  /* 받지 못하면 되돌린다 */
  { const { ctx, page, log } = await open('relay', '/r/abc/issues?repo=edge');
    await page.evaluate(() => { window.wdFresh = { refresh: () => Promise.resolve(false) }; });
    await page.evaluate(() => window.wdScope.change('none', '저장소 없음'));
    await wait(200);
    out.fail = await page.evaluate(() => ({ url: location.pathname + location.search, mark: document.documentElement.getAttribute('data-relay-scope'),
      name: document.querySelector('[data-scope-name]').textContent, word: document.querySelector('.dscope').getAttribute('data-scope-word'),
      line: (document.querySelector('.scp-line') || {}).textContent || null, rail: document.getElementById('rail').getAttribute('href') }));
    out.failPosts = log.posts.slice();
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _sw_go():
    """검색 창이 결과를 여는 함수 원문(web/searchwin.js `go`) — 꼴이 바뀌면 여기서 빨갛다."""
    m = re.search(r"function go\(h\)\{[^\n]*\}", str(ui.SEARCHWIN_JS))
    assert m and "window.__off" in m.group(0)
    return m.group(0)


def _pages():
    src = ui.SCOPE_JS.replace("</script", "<\\/script")
    panel = "<script>" + str(ui.PANEL_JS).replace("</script", "<\\/script") + "</script>"
    def page(mark, word, extra=""):
        return (_PAGE.replace("__MARK__", mark).replace("__WORD__", word).replace("__SRC__", src)
                .replace("__PANEL__", extra).replace("__SWGO__", _sw_go()))
    return {"relay": page(' data-relay-scope="edge"', "edge"), "relayAll": page(' data-relay-scope="all"', "all"),
            "cookie": page("", "edge"), "panel": page(' data-relay-scope="edge"', "edge", panel),
            "fill": page(' data-relay-scope="edge" data-relay-fill', "edge"), "cookieFill": page(" data-relay-fill", "edge")}


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    """장면 전부를 한 번 돈다 — 시험마다 브라우저를 다시 띄우지 않는다."""
    js = tmp_path_factory.mktemp("relayjs") / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs").replace("__PAGES__", json.dumps(_pages())), encoding="utf-8")
    p = subprocess.run(["node", str(js)], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


H = "https://h/r/abc"


def test_relay_carries_every_same_origin_link_including_navigation(got):
    f = got["first"]
    # 메뉴로 가는 길(레일·하단 탭·메뉴 시트·검색 창·서브탭)도 잇는다 — 쿠키가 없으니 안 이으면 「전체」로 돌아간다
    assert (f["rail"], f["tab"], f["sheet"], f["search"], f["sub"]) == (
        f"{H}/issues?repo=edge", f"{H}/issues?repo=edge", f"{H}/merge?repo=edge", f"{H}/issues/7?repo=edge", f"{H}/decisions?repo=edge")
    assert f["row"] == f"{H}/issues/5?repo=edge" and f["talk"] == f"{H}/issues/5/talk?repo=edge#end"
    assert f["infra"] == f"{H}/infra?repo=edge"                               # 따라가지 않는 화면도 — 거기서 메뉴로 옮겨도 남는다
    assert got["late"] == f"{H}/issues/9?repo=edge"                            # 나중에 끼운 조각
    # 바깥·접두 밖·이미 범위가 있는 것·조각만·javascript:·일부러 뺀 자리는 그대로
    assert (f["ext"], f["out"], f["had"], f["hash"], f["js"], f["keep"]) == (
        "https://else.test/issues", "/other/issues", "/r/abc/merge?repo=all", "#top", "javascript:void(0)", "/r/abc/keys")
    assert got["forms"] == ["find:edge", "post:", "lfind:"]                    # GET 폼만 숨은 칸 — 코드 찾기 폼에는 `repo` 를 안 넣는다
    assert got["wforms"] == ["find:", "post:", "lfind:edge"]                   # 코드 찾기 폼은 `wdscope` 로(고침 2)


def test_relay_carries_same_origin_get_fetches(got):
    assert got["wrapped"] is True
    assert got["gets"] == ["/r/abc/menu-counts?repo=edge", "/r/abc/statusbar?pane=x&repo=edge",
                           "/r/abc/fresh?since=1",                            # Request 는 그대로
                           "/r/abc/merge?repo=all", "/other/x"]               # 이미 범위가 있는 것·접두 밖은 그대로
    assert got["posts"] == ["/r/abc/scope"]                                    # POST 는 주소를 안 바꾼다


def test_relay_all_tab_carries_nothing(got):
    a = got["allHrefs"]
    assert (a["rail"], a["row"], a["infra"]) == ("/r/abc/issues", "/r/abc/issues/5", "/r/abc/infra")
    assert got["allWrapped"] is True                                           # 고르면 그 뒤로 잇는다 — 감싸기는 선다
    assert got["allGets"] == ["/r/abc/menu-counts", "/r/abc/statusbar?pane=x", "/r/abc/fresh?since=1", "/r/abc/merge?repo=all", "/other/x"]


def test_cookie_path_does_not_widen_or_wrap(got):
    c = got["cookieHrefs"]
    assert (c["rail"], c["tab"], c["sheet"], c["row"], c["infra"]) == (
        "/r/abc/issues", "/r/abc/issues", "/r/abc/merge", "/r/abc/issues/5", "/r/abc/infra")
    assert got["cookieForms"] == ["find:", "post:", "lfind:"]
    assert got["cookieWforms"] == ["find:", "post:", "lfind:"]
    assert got["cookieWrapped"] is False
    assert got["cookieGets"] == ["/r/abc/menu-counts", "/r/abc/statusbar?pane=x", "/r/abc/fresh?since=1", "/r/abc/merge?repo=all", "/other/x"]


def test_relay_pick_rewrites_the_address_and_recarries(got):
    pick = got["pick"]
    assert got["pickPosts"] == []                                              # 쿠키가 안 남으니 묻지 않는다
    assert pick["url"] == "/r/abc/issues?view=made&repo=none#x" and got["pickLen"] == 0
    assert pick["at"] == "?view=made&repo=none"                                # 다시 받기 전에 주소를 갈았다
    assert pick["mark"] == "none" and pick["name"] == "저장소 없음" and pick["word"] == "none"
    assert "/r/abc/issues?view=made&frag=1&repo=none" in got["pickGets"]       # 조각 받기도 새 낱말
    h = got["pickHrefs"]
    assert (h["rail"], h["row"], h["had"]) == (f"{H}/issues?repo=none", f"{H}/issues/5?repo=none", "/r/abc/merge?repo=all")
    assert got["pickForms"] == ["find:none", "post:", "lfind:"]


def test_relay_pick_all_writes_repo_all_and_restores_links(got):
    """고침 2 N-1 — 「전체」는 주소에 `repo=all` 로 적는다(빼면 「Referer 를 보라」와 갈리지 않아 뒤로 가기의 낡은 Referer 가 지운 범위를 되살린다).
    링크는 잇지 않는다 — 나가는 요청의 Referer 가 `repo=all` 을 든다."""
    assert got["toAll"] == {"url": "/r/abc/issues?view=made&repo=all", "mark": "all"}
    h = got["toAllHrefs"]
    assert (h["rail"], h["row"], h["sheet"], h["code"]) == ("/r/abc/issues", "/r/abc/issues/5", "/r/abc/merge", "/r/abc/code")
    assert got["toAllForms"] == ["find:", "post:", "lfind:"]


def test_relay_back_to_an_all_page_asks_with_repo_all(got):
    assert got["backGets"][-1] == "/r/abc/issues?view=made&repo=all"
    assert got["backUrl"] == "/r/abc/issues?view=made&repo=all#x"


def test_relay_failed_pick_puts_the_tab_back(got):
    f = got["fail"]
    assert got["failPosts"] == []
    assert (f["url"], f["mark"], f["name"], f["word"]) == ("/r/abc/issues?repo=edge", "edge", "EdgeSquare", "edge")
    assert f["rail"] == f"{H}/issues?repo=edge"
    assert f["line"] and "받지 못해" in f["line"]


def test_relay_skips_routes_that_read_repo_otherwise(got):
    """`/code`(코드 랜딩 `?repo=<키>` → 그 저장소 302·모르면 404)·`/secretary`(그 저장소 조수)는 `repo=` 가 다른 뜻이다 — `repo=` 는 잇지 않고
    탭 범위는 따로 이름 `wdscope=` 로 잇는다(고침 2 N-2)."""
    f = got["first"]
    assert (f["code"], f["sec"], f["code2"]) == (f"{H}/code?wdscope=edge", f"{H}/secretary?wdscope=edge", f"{H}/code/edge/tree?wdscope=edge")
    assert got["pickHrefs"]["code"] == f"{H}/code?wdscope=none"
    assert got["cookieHrefs"]["code"] == "/r/abc/code"


def test_relay_page_opened_by_referer_writes_its_scope(got):
    """고침 2 N-2 — 서버가 Referer 로 범위를 정했다고 알린 화면(`data-relay-fill`)은 실리자마자 그 범위를 제 주소에 적는다(방문 기록은 그대로). 그 화면의
    POST 는 그 주소를 Referer 로 싣는다 — 되돌려 보내기가 탭 범위를 잇는다."""
    assert got["fillUrl"] == "/r/abc/infra?repo=edge" and got["fillMark"] is False
    assert got["fillLen"] == got["cookieFillLen"]                              # 적기는 방문 기록을 늘리지 않는다(같은 걸음의 쿠키 길과 같다)
    assert got["fillPostRef"] == [["POST", "/r/abc/merge/auto", "/r/abc/infra?repo=edge"]]


def test_relay_code_screen_keeps_the_scope_on_a_second_move(got):
    """코드 화면(SKIP)은 `wdscope=` 로 적고 링크·폼도 `wdscope=` 를 잇는다. 그 안에서 한 번 더 옮긴 요청에도, 그 요청의 Referer 에도 남는다."""
    assert got["codeUrl"] == "/r/abc/code?wdscope=edge"
    c = got["codeHrefs"]
    assert (c["code2"], c["rail"], c["code"]) == (f"{H}/code/edge/tree?wdscope=edge", f"{H}/issues?repo=edge", f"{H}/code?wdscope=edge")
    assert got["codeWforms"] == ["find:", "post:", "lfind:edge"]
    assert got["code2"][0] == ["GET", "/r/abc/code/edge/tree?wdscope=edge", "/r/abc/code?wdscope=edge"]


def test_cookie_path_never_writes_the_address(got):
    assert got["cookieFillUrl"] == "/r/abc/infra"


def test_relay_script_navigation_carries_the_tab_scope(got):
    """검색 창 Enter(결과 열기)가 착지하는 주소에 탭의 낱말이 있다. `__off` 는 다른 뜻인 경로와 이미 범위가 있는 주소를 그대로 둔다."""
    assert got["swRelay"] == ["/r/abc/issues/7?repo=edge"]
    assert got["swRelayOff"] == ["https://h/r/abc/issues/7?repo=edge", "https://h/r/abc/code?repo=watchdog&wdscope=edge",
                                 "https://h/r/abc/secretary?wdscope=edge"]


def test_relay_panel_off_chains_the_scope_carry(got):
    """패널 문서(web/panel.js)는 `chrome=0` 을 잇고, 앞서 선 탭 범위 잇기를 이어 부른다 — 덮지 않는다."""
    assert got["swPanel"] == ["/r/abc/issues/7?chrome=0&repo=edge"]
    assert got["swPanelOff"][0] == "https://h/r/abc/issues/7?chrome=0&repo=edge"


def test_cookie_path_script_navigation_is_unchanged(got):
    assert got["swCookieOff"] is None and got["swCookie"] == ["/r/abc/issues/7"]


def test_relay_follow_and_shell_mirror_never_post(got):
    """한 창 여러 칸(판 6 작업 3) — 사외 길의 칸 따라가기와 셸 맞추기도 `POST /scope`(409) 없이 그 문서 주소가 기억이다. 따라간 칸은 본문을 다시 받고
    셸 맞추기는 받지 않는다."""
    assert got["followPosts"] == []
    assert got["follow"] == {"url": "/r/abc/issues?repo=watchdog", "mark": "watchdog", "name": "관제소", "rail": f"{H}/issues?repo=watchdog", "ref": 1}
    assert got["mirror"] == {"url": "/r/abc/issues?repo=all", "mark": "all", "name": "전체", "rail": "/r/abc/issues", "ref": 1}


def test_relay_pick_on_the_phone_sheet_survives_its_history_step(got):
    """폰 고르개(상세 시트)는 닫을 때 제 기록 칸을 뒤로 걷는다 — 그 칸에 적힌 주소는 사라지므로 내려앉은 칸에 다시 적는다(고침 2)."""
    assert got["sheetPick"] == "/r/abc/issues?repo=all"
