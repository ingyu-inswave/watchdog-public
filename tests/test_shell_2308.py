"""관제소 셸 판 1(이슈 #2308 무리 A 판단 1·2·3·15) — 폰 머리 셋, 시트 「최근」 줄, 옅은 빠른 액션, 서브탭 밑줄 한 줄.

화면 꼴은 CSS 질의가 정하므로 규칙 본문을 질의 블록째 읽어 잰다. 리뷰(판 1 머지 전)가 짚은 동작 회귀 — 폰에서 드로어에만
있던 링크·폼에 닿는가, 좁은 마우스 창의 최근 칩, 개인 기본 메뉴의 첫 Tab 정거장 — 는 진짜 브라우저(Playwright)로 계산값과
동작을 잰다(아래 「브라우저로 재는 동작」)."""
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import config  # noqa: E402
import notifications  # noqa: E402
import search  # noqa: E402
import ui  # noqa: E402
import helpers  # noqa: E402
from helpers import LiveConsole, inline_assets  # noqa: E402

PHONE_TOUCH = "@media (max-width:1179px) and (pointer:coarse)"
PHONE_ANY = "@media (max-width:767px),(max-width:1179px) and (pointer:coarse)"


def _blocks(css, query):
    """`query{…}` 블록 본문들(중괄호 짝 맞춤)."""
    out, i = [], 0
    while True:
        i = css.find(query + "{", i)
        if i < 0:
            return out
        j = i + len(query) + 1
        depth, k = 1, j
        while depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        out.append(css[j:k - 1])
        i = k


def _decls(block, selector):
    m = re.search(re.escape(selector) + r"\{([^}]*)\}", block)
    assert m, selector
    return dict(d.split(":", 1) for d in (x.strip() for x in m.group(1).split(";")) if d)


def _rule(css, selector):
    """최상위(질의 밖) 규칙 하나의 선언 — 같은 선택자로 시작하는 첫 줄."""
    m = re.search(r"(?m)^" + re.escape(selector) + r"\{([^}]*)\}", css)
    assert m, selector
    return dict(d.split(":", 1) for d in (x.strip() for x in m.group(1).split(";")) if d)


# ── 판단 1: 폰 머리 = 제목 · 화면 마킹 · 검색 ──────────────────────────────────

def test_hamburger_is_hidden_on_the_touch_phone_but_stays_in_dom():
    """시트가 서는 터치 폭에서 햄버거를 걷는다 — 하단 탭이 같은 드로어·시트를 연다. 단축키·`.mtog` 계약 때문에 DOM 은 남는다."""
    assert any(_decls(b, ".topmenu").get("display") == "none" for b in _blocks(ui.CSS, PHONE_TOUCH) if ".topmenu{" in b)
    html = ui.page("인박스", "<p>x</p>", active="/inbox")
    assert '<label class="topmenu" for="mtog" aria-label="메뉴" data-pc>' in html   # 폰에서 감추는 머리 손잡이 표식(이슈 #20111 판 3)


def test_folded_menu_hides_hamburger_at_every_width():
    """접힌 메뉴(팀·내 메뉴)는 하단 「메뉴」 칸이 드로어 label 이라 문이 둘이었다 — 폭과 무관하게 걷고 포커스 표시를 그 칸에 옮긴다."""
    assert ":is(html.team,html.mine) .topmenu{display:none}" in ui.TEAM_CSS
    assert ":is(html.team,html.mine) .mtog:focus-visible~nav .nmenu{outline:" in ui.TEAM_CSS


def test_recent_chips_hidden_on_phone_and_labelled_on_desktop():
    """칩을 걷는 질의는 시트가 서는 폭과 같다 — 767px 이하 마우스 창은 시트가 없어 칩을 남긴다(리뷰 Minor 1, 계산값은 브라우저 시험)."""
    assert any(_decls(b, ".recents").get("display") == "none" for b in _blocks(ui.CSS, PHONE_TOUCH) if ".recents{" in b)
    assert not any(".recents{" in b for b in _blocks(ui.CSS, PHONE_ANY))
    assert "lb.className='rlbl';lb.textContent='최근'" in ui.RECENT_JS


def test_mark_button_title_names_what_it_does(monkeypatch):
    monkeypatch.setattr(ui, "hotkeys_on", lambda: True)
    html = ui.page("인박스", "<p>x</p>", active="/inbox")
    assert 'title="화면 마킹 — 고칠 자리를 찍는다 (m)"' in html
    monkeypatch.setattr(ui, "hotkeys_on", lambda: False)
    assert 'title="화면 마킹 — 고칠 자리를 찍는다"' in ui.page("인박스", "<p>x</p>", active="/inbox")


def test_group_a_core_screens_carry_no_header_subtitle():
    """무리 A 머리 부제(신선도·기간·거르기·질의)는 걷었다 — 같은 말을 본문이 이미 한다."""
    assert '<p class="sub">' not in notifications.render_page("tok", kind="decision")
    assert '<p class="sub">' not in search.render_page("배치")
    # 무리 밖 화면의 부제는 그대로다
    assert '<p class="sub">' in ui.page("코드", "<p>x</p>", active="/code", subtitle="claude-home · main")


def test_collected_tail_and_refresh_line_split_the_old_footer():
    """`collected` 밑줄(무리 밖 화면)은 글자 하나 안 바뀌고, 머리 꼬리 + 새로고침 줄로 나눈 짝이 같은 글을 낸다."""
    assert ui.collected(120, "/assist") == ('<p class="meta">2분 전 수집 · '
                                             '<a href="/assist?fresh=1">새로고침</a></p>')
    assert ui.collected_tail(120) == '<span class="ctail" title="2분 전 수집">2분 전 수집</span>'
    assert ui.collected_tail(7200) == '<span class="ctail" title="2시간 전 수집">2시간 전 수집</span>'
    assert ui.refresh_line("/plan?view=week&off=4") == '<p class="meta"><a href="/plan?view=week&amp;off=4&amp;fresh=1">새로고침</a></p>'
    # SWR 표식은 밑줄에 선다(리뷰 Minor 2) — 폰 꼬리 폭에서 잘리던 「갱신 중…」·「갱신 지연」 실토가 감싸는 줄에서 다 읽힌다
    assert ui.refresh_line("/assist", refreshing=True) == ('<p class="meta"><a href="/assist?fresh=1">새로고침</a>'
                                                          '<span class="busy"> · 갱신 중…</span></p>')
    assert "b.textContent=' · 갱신 지연 — 새로고침으로 확인'" in ui.FRAG_JS and "node.querySelector('.busy')" in ui.FRAG_JS
    assert ui.head_tail("") == ""
    assert ui.head_tail("신호는 즉시") == '<span class="ctail" title="신호는 즉시">신호는 즉시</span>'


# ── 판단 1: 폰 메뉴 시트 맨 위 「최근」 줄 ───────────────────────────────────

def test_sheet_puts_recent_row_right_under_the_head_in_every_sheet():
    js = ui.SHEET_JS
    assert "function recentHtml(){" in js
    # 그룹 시트·전 화면 시트·팀(내 메뉴) 시트 셋 다 머리 바로 뒤
    assert "headHtml(g.icon, g.label, gpath) + recentHtml() +" in js
    assert "headHtml('menu', '전 화면', null) + recentHtml() +" in js
    assert "headHtml('menu', '메뉴', null) + recentHtml() +" in js
    # 내 메뉴 시트만 「최근·대화」 탭의 칩 한 줄에 빠른 이동과 최근이 함께 선다(이슈 #20677) — 그 시트에는 다른 최근 줄이 없다
    assert js.count("LOOSE.concat(recentCells())") == 1
    mine = js[js.index("function mineHtml("):js.index("function stageTo(")]
    assert "LOOSE.concat(recentCells())" in mine and "recentHtml()" not in mine and "LOOSE.map" not in mine
    assert js.count("recentCells()") == 3   # 정의 하나 + recentHtml + 내 메뉴 시트 탭(거르기는 recentCells 그대로)
    assert "var cells = recentCells();" in js


def test_recent_row_reuses_the_existing_filters():
    body = re.search(r"function recentCells\(\)\{(.*?)\n  \}", ui.SHEET_JS, re.S).group(1)
    for f in ("LOOSE.forEach", "if (TEAM) for (var fp in FIRST)", "if (MINE) PICKS.forEach"):
        assert f in body
    row = re.search(r"function recentHtml\(\)\{(.*?)\n  \}", ui.SHEET_JS, re.S).group(1)
    assert "if (!cells.length) return '';" in row          # 없으면 머리도 없다
    assert 'class="srec srecent"' in row                    # 가로 넘김 줄 — `.srec` 손짓 예외를 그대로 받는다


# ── 판단 3: 빠른 액션 ───────────────────────────────────────────────────────

def test_fab_is_named_quick_action_with_dial_head_and_divider():
    html = ui.page("인박스", "<p>x</p>", active="/inbox")
    dial = re.search(r'<div class="fab" [^>]*><div class="fabacts">(.*?)</div><label class="fabmain"', html).group(1)
    order = [m.group(0) for m in re.finditer(r'class="fab(?:head|sep)"|>새 이슈<|인박스에 던지기|화면 보내기|맨위로', dial)]
    assert order == ['class="fabhead"', ">새 이슈<", "인박스에 던지기", "화면 보내기", 'class="fabsep"', "맨위로"]
    assert '<span class="fabhead" aria-hidden="true">빠른 액션</span>' in dial
    assert '<hr class="fabsep" aria-hidden="true">' in dial
    # ＋ 둘레의 부하(이슈 #20679) — 숨 테·고리·낱말은 빈 채로 서고 폰에서만 web/fabload.js 가 채운다
    main = re.search(r'<label class="fabmain" for="fabtog" aria-label="빠른 액션" title="빠른 액션">(.*?)</label>', html).group(1)
    assert re.sub(r'<svg class="fabring".*?</svg>', "<ring>", main) == (
        '<span class="fabhalo" aria-hidden="true"></span><ring><span class="msr" aria-hidden="true">add</span>'
        '<span class="fabword" aria-hidden="true" hidden></span><span class="fablbl" aria-hidden="true">빠른 액션</span>')
    # 동작·차례·링크는 그대로
    assert dial.index('/issues#new') < dial.index('href="/inbox"') < dial.index('class="fabact fabtop" href="#"')
    assert 'class="fab"' not in ui.page("x", "<p>x</p>", chrome=False) and 'class="fabgauge"' not in ui.page("x", "<p>x</p>", chrome=False)     # 패널에는 FAB 이 없다(종전 그대로)


def test_fab_light_style_and_rail_label():
    d = _rule(ui.CSS, ".fabmain")
    assert d["background"] == "var(--sel-bg)" and d["color"] == "var(--text)"   # 고른 칸 바탕 위 글자는 --text(이슈 #20317 판단 17)
    assert d["border-radius"] == "16px" and "box-shadow" not in d
    assert _rule(ui.CSS, ".fablbl") == {"display": "none"}
    rail = _blocks(ui.CSS, "@media (min-width:1180px)")
    assert any(".fablbl{display:inline" in b for b in rail)
    assert any("html.navfold .fablbl{display:none}" in b for b in rail)
    assert "#" not in "".join(_rule(ui.CSS, s).get("background", "") for s in (".fabmain", ".fabhead"))


# ── 판단 15: 폰 서브탭 밑줄 한 줄 ─────────────────────────────────────────────

def test_current_subtab_has_aria_current_page():
    out = ui.subnav("/notifications")
    assert out.count('aria-current="page"') == 1
    assert '<a class="chip on" href="/notifications" aria-current="page">알림</a>' in out
    assert 'href="/inbox">인박스</a>' in out                  # 이웃 칸은 표식 없음
    assert 'data-subnav="/inbox"' in out                       # swipe.js 계약 그대로


def test_subtab_aria_current_is_true_on_a_sub_page():
    """하위 화면은 묶음 칸을 켜되 그 칸이 지금 쪽은 아니다 — `aria-current="true"`(리뷰 Minor 6). 같은 주소면 `"page"`."""
    try:
        ui.set_request_path("/notifications/x")
        out = ui.subnav("/notifications")
        assert '<a class="chip on" href="/notifications" aria-current="true">알림</a>' in out
        assert 'aria-current="page"' not in out
        ui.set_request_path("/notifications")
        assert '<a class="chip on" href="/notifications" aria-current="page">알림</a>' in ui.subnav("/notifications")
    finally:
        ui.set_request_path(None)
    assert '<a class="chip on" href="/notifications" aria-current="page">알림</a>' in ui.subnav("/notifications")


def test_subtab_aria_current_through_the_routes():
    """라우트를 지나가며 — console 이 요청 경로를 심는다(`ui.set_request_path`). `/settings/menu` 는 「설정」 칸을 켜는 하위 화면이다."""
    with LiveConsole() as con:
        _st, sub = con.get("/settings/menu")
        _st, exact = con.get("/notifications")
    assert '<a class="chip on" href="/settings" aria-current="true">' in sub
    assert 'aria-current="page"' not in sub.split('<div class="chips"', 1)[1].split("</div>", 1)[0]
    assert '<a class="chip on" href="/notifications" aria-current="page">알림</a>' in exact


@pytest.fixture
def mine(monkeypatch):
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    return ui.set_mine


def test_folded_subtab_has_aria_current_too(mine):
    mine(("/", "/issues", "/decisions", "/infra"))
    out = ui.subnav("/assist")
    assert '<a class="chip on" href="/assist" aria-current="page">비서</a>' in out
    assert out.count('aria-current="page"') == 1


def test_phone_subtab_is_one_underlined_44px_scrolling_line():
    """알약 두 줄(걷거나 감싸기) 대신 44px 밑줄 탭 한 줄, 가로로 넘긴다. 폰에서 서브탭을 걷는 규칙은 더 없다."""
    sel = "body:not(.nochrome) > .top + .chips"
    blocks = _blocks(ui.CSS, PHONE_ANY)
    row = next(_decls(b, sel) for b in blocks if sel + "{" in b)
    assert row["flex-wrap"] == "nowrap" and row["overflow-x"] == "auto"
    assert row["border-bottom"] == "1px solid var(--border)"
    chip = next(_decls(b, sel + " .chip") for b in blocks if sel + " .chip{" in b)
    assert chip["min-height"] == "44px" and chip["border-radius"] == "0"
    on = next(_decls(b, sel + " .chip.on") for b in blocks if sel + " .chip.on{" in b)
    assert on["border-bottom-color"] == "var(--accent)"
    assert sel + "{display:none}" not in ui.CSS


def test_phone_subtab_fades_its_right_32px():
    """넘치는 폰 서브탭은 오른쪽 끝 32px 를 흐린다(이슈 #20243 판단 57) — 가림막이라 새 색이 없고, 끝까지 넘기면 마지막 칸이 흐림 밖에
    서도록 같은 폭의 오른쪽 여백을 둔다. 빈 자리 표지·본문 필터 칩에는 안 걸리게 `[data-subnav]` 로 좁힌다."""
    sel = "body:not(.nochrome) > .top + .chips[data-subnav]"
    row = next(_decls(b, sel) for b in _blocks(ui.CSS, PHONE_ANY) if sel + "{" in b)
    assert row["padding-right"] == "32px"
    assert row["mask-image"] == row["-webkit-mask-image"] == "linear-gradient(to left,transparent,#000 32px)"


def test_delegate_subtab_shows_on_phone_with_swipe_contract():
    """맡길 거리도 같은 줄이 보인다 — swipe.js 가 읽는 `data-subnav`·이웃 칩·인접 형제는 그대로. 옛 「지금」 묶음이 이슈로
    합쳐져(#20145 판 2 판단 21) 칩 줄은 이슈 묶음(`data-subnav="/issues"`)이고 「지금」 칩은 없다."""
    html = ui.page("맡길 거리", "<p>x</p>", active="/delegate")
    row = re.search(r'</a></div>(<div class="chips" data-subnav="/issues">.*?</div>)', html).group(1)   # `.top` 바로 뒤
    assert '<a class="chip" href="/issues">이슈</a>' in row and 'href="/">' not in row
    assert '<a class="chip on" href="/delegate" aria-current="page">맡길 거리</a>' in row


def test_page_head_tabs_only_when_given():
    """제목 줄 탭 자리(이슈 #20145 판단 24 → #20243 판 3 에 걷었다가 #20152 판 1 이 작업·내가 할 일 두 탭으로 다시 세웠다) — 안 주면
    `<h1>` 바로 뒤가 부제다(바이트 그대로). 주면 `<h1>` 바로 뒤에 선다."""
    assert '<h1>이슈</h1><p class="sub">' in ui.page("이슈", "<p>b</p>", subtitle="내 차례 1")
    assert ui.page("이슈", "<p>b</p>", subtitle="한") == ui.page("이슈", "<p>b</p>", subtitle="한", head_tabs="")
    assert '<h1>이슈</h1><nav class="wf-tabs">탭</nav><p class="sub">' in ui.page(
        "이슈", "<p>b</p>", subtitle="내 차례 1", head_tabs='<nav class="wf-tabs">탭</nav>')


def test_current_tab_is_scrolled_into_view_at_load():
    js = ui.SHEET_JS
    tail = js[js.rindex("(function(){"):]
    assert "document.querySelector('body > .top + .chips')" in tail
    assert "row.scrollLeft +=" in tail and "scrollIntoView" not in tail   # 페이지를 끌고 가지 않는다


# ── 브라우저로 재는 동작(리뷰 Important · Minor 1 · Minor 3) ─────────────────────────────────────────

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

# 드로어 바로가기 둘 — 콘솔 안 code-server 선택 창(`/o`, 새 탭)과 바깥 주소. 바깥 주소는 브라우저가 나가지 않게 막는다.
EXT = [("code", "code-server", "/o"), ("build", "빌드", "https://esq.invalid/team/build")]

_SHELL_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 };
const out = {};
const b = await chromium.launch();
/* 화면 하나를 가짜 출처에 띄운다 — `/inbox` 는 파이썬이 그린 쪽, POST 는 받아 적고, 그 밖 GET 은 빈 쪽, 바깥 출처는 막는다 */
async function open(name, opts, seed){
  const ctx = await b.newContext(opts);
  const posts = [];
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (req.method() === 'POST') { posts.push({ path: u.pathname, body: req.postData() || '' });
      return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>ok</p>' }); }
    if (u.pathname === '/inbox') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P[name] });
    return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>away</p>' });
  });
  if (seed) await ctx.addInitScript(seed);
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/inbox');
  return { ctx, page, posts };
}
/* 드로어의 링크·폼과, 열린 시트·하단 탭에서 보이는 링크·폼 */
function sides(){
  const vis = (el) => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const form = (f) => ({ action: f.getAttribute('action'), method: f.method, fields: [...new FormData(f).entries()],
    button: !!f.querySelector('button[type=submit]') && vis(f.querySelector('button[type=submit]')) });
  const d = document.querySelector('aside.drawer'), s = document.querySelector('.sheet');
  return {
    open: s.classList.contains('on'),
    drawer: { links: [...d.querySelectorAll('a[href]')].map((a) => ({ href: a.getAttribute('href'), blank: a.target === '_blank', ren: a.classList.contains('dren') })),
              forms: [...d.querySelectorAll('form')].map(form) },
    sheet: { links: [...s.querySelectorAll('a[href]')].filter(vis).map((a) => ({ href: a.getAttribute('href'),
               blank: a.target === '_blank', rel: a.rel })),
             forms: [...s.querySelectorAll('form')].map(form) },
    nav: [...document.querySelectorAll('body > nav a[href]')].filter(vis).map((a) => a.getAttribute('href')),
    hamburger: getComputedStyle(document.querySelector('.topmenu')).display,
  };
}
/* 새 탭으로 여는 링크를 눌러 열린 탭의 주소 — 링크가 없으면 null(그물이 「안 닿는다」로 따로 말한다) */
async function popup(page, sel){
  if (!(await page.$(sel))) return null;
  const [pop] = await Promise.all([page.waitForEvent('popup'), page.tap(sel)]);
  await pop.waitForLoadState(); return pop.url();
}
const settle = (page) => page.waitForFunction(() => { const s = document.querySelector('.sheet');
  return s.classList.contains('on') && s.getAnimations().length === 0; });
try {
  /* 개인 기본 메뉴 — 켜진 하단 탭을 다시 누르면 그 묶음 시트, 「전 화면」이 모든 칸·바로가기 */
  { const { ctx, page } = await open('personal', PHONE);
    await page.tap('body > nav a.on'); await settle(page);
    await page.tap('.sheet [data-all]'); await settle(page);
    out.personal = await page.evaluate(sides);
    out.personalPopup = await popup(page, '.sheet a[target=_blank][href="/o"]'); out.personalStayed = page.url();
    await ctx.close(); }
  /* 내 메뉴(접힌 메뉴) — 하단 「메뉴」 칸 */
  { const { ctx, page } = await open('mine', PHONE);
    await page.tap('body > nav .nmenu'); await settle(page);
    out.mine = await page.evaluate(sides);
    /* 위쪽은 탭 셋이 바꾼다(이슈 #20677) — 탭마다 보이는 링크·폼을 모은다. 바닥 메뉴 칸은 탭과 상관없이 늘 보인다 */
    out.mineTabs = { tools: out.mine.sheet.links.map((x) => x.href) };
    for (const t of ['talk', 'fn']) { await page.tap('.sheet [data-smtab="' + t + '"]'); const s = await page.evaluate(sides);
      out.mineTabs[t] = s.sheet.links.map((x) => x.href);
      out.mine.sheet.links.push(...s.sheet.links); out.mine.sheet.forms.push(...s.sheet.forms); }
    await ctx.close(); }
  /* Minor 1 — 최근 칩: 700px 마우스 창은 남고, 폰(터치)은 걷는다(시트 맨 위 「최근」 줄이 대신한다) */
  const seed = () => { try { if (!sessionStorage.getItem('seeded')) { sessionStorage.setItem('seeded', '1');
    localStorage.setItem('wd.recent', JSON.stringify([{ p: '/issues', t: '이슈' }, { p: '/merge', t: '머지 큐' }])); } } catch (e) {} };
  for (const [key, opts] of [['mouse700', { viewport: { width: 700, height: 800 } }], ['phone', PHONE]]) {
    const { ctx, page } = await open('personal', opts, seed);
    out['recents_' + key] = await page.evaluate(() => { const r = document.querySelector('.top .recents');
      return r ? { display: getComputedStyle(r).display, chips: r.querySelectorAll('.rchip').length } : null; });
    if (key === 'phone') { await page.tap('body > nav a.on'); await settle(page);
      out.recentRow = await page.$$eval('.sheet .srecent a', (as) => as.map((a) => a.getAttribute('href'))); }
    await ctx.close();
  }
  /* Minor 3 — 개인 기본 메뉴의 폰: 첫 Tab 정거장(드로어 토글)이 보이는가 */
  { const { ctx, page } = await open('personal', PHONE);
    await page.keyboard.press('Tab');
    out.focus = await page.evaluate(() => { const n = document.querySelector('body > nav'), cs = getComputedStyle(n);
      return { id: document.activeElement && document.activeElement.id, outline: cs.outlineStyle, width: cs.outlineWidth,
               topmenu: getComputedStyle(document.querySelector('.topmenu')).display }; });
    await page.keyboard.press('Space');
    out.focusOpens = await page.evaluate(() => document.getElementById('mtog').checked);
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _render_modes(monkeypatch):
    """세 모드의 `/inbox` 쪽 — 자산(CSS·JS)은 본문에 끼워 브라우저가 따로 받지 않게 한다."""
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(ui, "EXT_LINKS", list(EXT))
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    ui.set_mine(())
    pages = {"personal": ui.page("인박스", "<p>x</p>", active="/inbox")}
    ui.set_mine(("/", "/issues", "/decisions", "/merge", "/infra", "/inbox"))
    pages["mine"] = ui.page("인박스", "<p>x</p>", active="/inbox")
    ui.set_mine(())
    assert 'class="mine"' in pages["mine"]
    return {k: inline_assets(v) for k, v in pages.items()}


@pytest.fixture(scope="module")
def browser_run(tmp_path_factory):
    """브라우저 한 번에 모든 장면을 돈다(장면마다 띄우면 수십 초) — 결과 사전을 시험들이 나눠 읽는다."""
    mp = pytest.MonkeyPatch()
    try:
        pages = _render_modes(mp)
    finally:
        mp.undo()
    d = tmp_path_factory.mktemp("shell2308")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    js = d / "shell.mjs"
    js.write_text(_SHELL_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(d / "pages.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _unreached(run, ren=True):
    """드로어의 링크·폼 가운데 폰에서 안 닿는 것 — 시트에 보이는 링크(바깥 링크는 새 탭 그대로)·하단 탭·시트 폼과 대조한다.
    `ren=False` 면 레일 지금 줄의 이름 바꾸기 입구(`a.dren`)는 빼고 잰다 — 기본 모양 시트에는 그 줄이 없다(이슈 #20485 판단 28·71, 터치엔
    `.dren` 을 그리지 않는다). 내 메뉴 시트는 같은 주소의 「이름 바꾸기」 줄로 닿아야 한다."""
    sheet = {(x["href"], x["blank"]) for x in run["sheet"]["links"]}
    nav = set(run["nav"])
    miss = [x for x in run["drawer"]["links"]
            if (x["href"], x["blank"]) not in sheet and (x["blank"] or x["href"] not in nav) and (ren or not x.get("ren"))]
    forms = [{k: f[k] for k in ("action", "method", "fields")} for f in run["sheet"]["forms"] if f["button"]]
    miss += [f for f in run["drawer"]["forms"] if {k: f[k] for k in ("action", "method", "fields")} not in forms]
    return miss


@needs_browser
@pytest.mark.parametrize("mode", ["personal", "mine"])
def test_every_drawer_link_and_form_is_reachable_from_the_phone_sheet(browser_run, mode):
    """폰(터치, 390)에서는 햄버거가 없고 하단 탭이 드로어 대신 메뉴 시트를 연다 — 그러니 드로어의 모든 링크와 폼이 시트(또는
    하단 탭)에서 닿아야 한다(리뷰 Important). 바깥 바로가기는 드로어처럼 새 탭(`rel=noopener`)으로 연다."""
    run = browser_run[mode]
    assert run["open"] and run["hamburger"] == "none"
    assert len(run["drawer"]["links"]) >= 15                     # 그물이 비지 않았다
    assert {x["href"] for x in run["drawer"]["links"] if x["blank"]} == {u for _i, _l, u in EXT}
    assert _unreached(run, ren=mode == "mine") == []
    for x in run["sheet"]["links"]:
        if x["blank"]:
            assert "noopener" in x["rel"].split(), x


@needs_browser
def test_sheet_shortcut_opens_a_new_tab_and_keeps_the_page(browser_run):
    assert browser_run["personalPopup"] == "https://wd.test/o"
    assert browser_run["personalStayed"] == "https://wd.test/inbox"


@needs_browser
def test_recent_chips_stay_in_a_narrow_mouse_window(browser_run):
    """767px 이하 마우스 창에는 시트가 없다 — 머리 최근 칩이 남아야 최근 화면으로 간다(리뷰 Minor 1). 폰은 걷고 시트 「최근」 줄이 싣는다."""
    assert browser_run["recents_mouse700"] == {"display": "flex", "chips": 2}
    assert browser_run["recents_phone"]["display"] == "none"
    assert browser_run["recentRow"] == ["/issues", "/merge"]


@needs_browser
def test_first_tab_stop_is_visible_on_the_personal_phone(browser_run):
    """개인 기본 메뉴의 폰 — 햄버거가 없으니 드로어 토글의 포커스 표시가 하단 탭 띠에 선다(리뷰 Minor 3)."""
    f = browser_run["focus"]
    assert f["id"] == "mtog" and f["topmenu"] == "none"
    assert f["outline"] == "solid" and f["width"] == "2px"
    assert browser_run["focusOpens"] is True
