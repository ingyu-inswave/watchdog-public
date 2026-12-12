"""spec §3 — `ui.page(chrome=False)` 는 드로어·탭·FAB 를 빼고 스크립트는 남긴다. 호출처 205곳은
안 바뀐다: 기본값이 켬이고 요청 컨텍스트(쿼리 `chrome=0`)가 끈다. `Sec-Fetch-Dest` 는 http
오리진에 안 온다 — 신호는 쿼리 하나다."""
import os
import re
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import issues  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole, inline_assets  # noqa: E402

CHROME_MARKS = ('id="mtog"', 'class="scrim"', 'class="drawer"', 'class="topmenu"',
                "<nav>", 'id="fabtog"', 'class="fabmain"', 'class="fabacts"')


@pytest.fixture(autouse=True)
def _chrome_reset():
    ui.set_chrome(True)
    yield
    ui.set_chrome(True)


def test_default_page_keeps_chrome():
    html = ui.page("x", "<p>x</p>", active="/issues")
    for m in CHROME_MARKS:
        assert m in html, m
    assert '<div class="chips" data-subnav="/issues">' in html
    assert ui.PANEL_JS not in html


def test_chrome_false_drops_chrome_keeps_scripts_and_content():
    html = ui.page("x", "<p>x</p>", active="/issues", chrome=False)
    for m in CHROME_MARKS:
        assert m not in html, m
    assert '<div class="chips"' not in html
    shell = inline_assets(html)          # 셸 JS 는 /assets 로 빠졌다(#356)
    for js in (ui.SUBMIT_GUARD_JS, ui.FRAG_JS, ui.CODE_JS, ui.FAB_JS, ui.TIP_JS, ui.PANEL_JS):
        assert js in shell
    assert "<h1>x</h1>" in html and "<p>x</p>" in html
    assert html.index("<h1>x</h1>") < html.index("<p>x</p>")


def test_chrome_context_default_on_and_thread_local():
    assert ui.chrome_on() is True
    ui.set_chrome(False)
    assert ui.chrome_on() is False
    seen = []
    t = threading.Thread(target=lambda: seen.append(ui.chrome_on()))
    t.start()
    t.join()
    assert seen == [True], "다른 스레드로 새면 안 된다(ThreadingHTTPServer)"
    assert 'id="mtog"' not in ui.page("x", "")          # 인자 없으면 컨텍스트를 읽는다
    assert 'id="mtog"' in ui.page("x", "", chrome=True)  # 명시 인자가 이긴다


def test_chrome_false_marks_body_for_css():
    """리뷰 Important 1 — 요소만 걷으면 CSS 가 그 요소를 위해 비워 둔 자리가 남는다.
    표식은 body 클래스 하나고, 크롬 켬·끔은 class 만 다르고 신선도 속성(이슈 #20004)은 같은 `<body>` 다."""
    def body_tag(h):
        # 통짜 검색은 못 쓴다 — CSS 가 `<style>` 로 통째로 실려서 되돌림 규칙의
        # `nochrome` 글자가 chrome 켬 화면에도 늘 들어 있다. 재는 것은 body 태그다.
        return re.search(r"<body[^>]*>", h).group(0)

    assert body_tag(ui.page("x", "", chrome=False)).startswith('<body class="nochrome" data-fresh-seq=')
    assert body_tag(ui.page("x", "", chrome=True)).startswith("<body data-fresh-seq=")


def test_css_reverts_space_reserved_for_chrome():
    """걷은 요소마다 자리 되돌림이 하나씩 있다 — 하단 탭 68px·768px+ 76px·1180px+ 레일
    폭·햄버거 46px. 값까지 재는 이유: 선택자만 있고 값이 예약을 그대로 두면 그물이 거짓
    초록을 낸다. body 쪽 셋은 특이도가 같아 **문서 순서**로 갈리므로 순서도 함께 잰다
    (`.nochrome .top` 은 특이도가 한 겹 높아 순서와 무관하다)."""
    css = ui.CSS
    assert "body.nochrome{padding:10px}" in css
    assert "body.nochrome{padding:18px 24px}" in css
    assert "body.nochrome{padding:20px var(--gut) 36px}" in css
    assert ".nochrome .top{--tl:0px}" in css             # 햄버거 자리는 변수다(이슈 #2310)
    assert css.index("padding:10px 10px 68px") < css.index("body.nochrome{padding:10px}")
    assert (css.index("padding:18px 24px 76px")
            < css.index("body.nochrome{padding:18px 24px}"))
    assert (css.index("calc(var(--rail) + var(--gut))")
            < css.index("body.nochrome{padding:20px var(--gut) 36px}"))
    assert ".nochrome .toast{left:50%}" in css
    assert css.index(".toast{left:calc(50% + var(--rail)/2)") < css.index(".nochrome .toast{left:50%}")


def test_panel_js_contract_strings():
    js = ui.PANEL_JS
    assert "'chrome'" in js and "'0'" in js
    assert "'click'" in js and "'submit'" in js
    assert "i.type='hidden'" in js and "i.name='chrome'" in js       # GET 폼은 hidden
    assert "f.setAttribute('action'" in js                            # POST 폼은 action 쿼리
    assert "a.target||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey||e.button" in js


def test_keys_js_routes_fixed_navigation_through_panel_off():
    """패널(chrome=0) 안에서 n·/·? 가 chrome 켠 화면으로 튀지 않는다 — PANEL_JS 가 off 를 내놓고
    KEYS_JS 가 그것을 지난다. chrome 켠 화면엔 PANEL_JS 가 없어 그대로 이동한다."""
    assert "window.__off=prevOff?function(u){return prevOff(off(u));}:off;" in ui.PANEL_JS   # 앞의 것(사외 길 범위 잇기)을 이어 부른다
    assert "function go(u){location.href=window.__off?window.__off(u):u;}" in ui.KEYS_JS
    for target in ("'/issues#new'", "'/search'"):     # 새 이슈는 새 이슈 판(#2344 판 3)
        assert f"go(WDB+{target})" in ui.KEYS_JS                      # 접두(`WD_BASE`)를 앞에 붙여 지난다(이슈 #1157)
        assert f"location.href={target}" not in ui.KEYS_JS
    # ? 는 이 화면 키 겹침을 띄우고(#1077) /keys 는 그 안의 맨 링크다 — 링크 클릭은 PANEL_JS 의
    # 'click' 가로채기가 chrome=0 을 실어 준다(위 테스트). 손으로 location 을 바꾸지 않는다.
    assert 'href="\'+WDB+\'/keys"' in ui.KEYS_JS and "location.href='/keys'" not in ui.KEYS_JS


def _post(base, path, **fields):
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(f"{base}{path}", data=data, method="POST")

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            return None

    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def test_live_chrome_query_is_per_request():
    """`?chrome=0` 요청만 chrome 이 빠지고, 다음 요청은 다시 켜진다 — 컨텍스트가 요청마다
    리셋된다(같은 스레드가 재사용돼도)."""
    with LiveConsole() as c:
        s, body = c.get("/issues?chrome=0")
        assert s == 200 and 'id="mtog"' not in body
        assert ui.PANEL_JS in inline_assets(body)
        s, body = c.get("/issues")
        assert s == 200 and 'id="mtog"' in body
        assert ui.PANEL_JS not in inline_assets(body)
        s, body = c.get("/inbox?chrome=1")
        assert s == 200 and 'id="mtog"' in body


def test_live_post_error_page_honors_chrome_query():
    """POST 의 오류 화면(토큰 불일치 403)도 action 쿼리의 chrome=0 을 따른다 — PANEL_JS 가
    POST 폼 action 에 chrome=0 을 잇는 이유."""
    with LiveConsole() as c:
        # 토큰 불일치 403 이든 없는 경로 404 든 둘 다 `_page` 로 그려진다 — 재는 것은 chrome 유무다.
        s, body = _post(c.base, "/issues/1/done?chrome=0", token="wrong")
        assert s in (403, 404) and 'id="mtog"' not in body
        s, body = _post(c.base, "/issues/1/done", token="wrong")
        assert s in (403, 404) and 'id="mtog"' in body


# ── 내비 레일 접기(#717 눈 게이트 1 · B=1) ─────────────────────────────────────

def test_nav_rail_has_a_fold_handle_remembered_in_the_browser():
    """손잡이 하나(데스크톱 레일에만), 상태는 `html.navfold` + localStorage `wd.navfold`.
    부트 자산이 스타일시트 **앞**에 서야 페이지마다 번쩍이지 않는다 — 번쩍이면 「기억」이
    아니다. 패널(chrome=0)엔 레일이 없어 부트도 없다. 스크립트가 죽으면 클래스가 안
    붙어 펼친 기본으로 산다(폰 드로어는 `.dfold{display:none}` 기본 그대로)."""
    import ui
    html = ui.page("t", "<p>x</p>")
    assert 'class="dfold"' in html and 'type="button"' in html.split('class="dfold"')[1][:40]
    assert html.index(ui.NAVFOLD_BOOT_URL) < html.index(ui.SHELL_CSS_URL)
    assert ui.NAVFOLD_BOOT_URL not in ui.page("t", "<p>x</p>", chrome=False)
    got = ui.shell_asset(ui.NAVFOLD_BOOT_URL[len("/assets/"):])
    assert got is not None and b"wd.navfold" in got[0] and b"navfold" in got[0]
    # 셸 묶음에 토글 조각이 실린다 — 같은 키를 읽고 쓴다.
    assert ui.NAVFOLD_JS in ui.SHELL_JS_PARTS and "wd.navfold" in ui.NAVFOLD_JS
    assert "classList.toggle('navfold')" in ui.NAVFOLD_JS
    # CSS: 기본 숨김은 1180px 블록 앞, 접힘 폭은 `html.navfold` 로 `:root` 세 블록을 이긴다.
    desktop = ui.CSS.index("@media (min-width:1180px){")
    assert ui.CSS.index("\n.dfold{display:none}") < desktop
    assert ui.CSS.index("html.navfold{--rail:") > desktop
    # 접힌 레일의 머리는 보는 저장소 고르개 아이콘 하나(이슈 #20179 판 4 판단 78) — 두 줄 이름·펼침 화살표·「다른 저장소」 줄을 접는다
    assert "html.navfold .dscope>.dsc2,html.navfold .dscope>.dsc2+.msr,html.navfold .dothers,html.navfold .dpeek{display:none}" in ui.CSS
    # 아이콘 없는 항목(바로가기 외부 링크)은 접힘 때 글리프를 빌려 빈 클릭 영역이 안 남는다.
    assert "html.navfold a.ditem:not(:has(.msr))::before{content:'open_in_new'" in ui.CSS


# ── 손맛 모듈 싣기(이슈 #20186 설계 2.4) ──────────────────────────────────────

def _head(html):
    return html[:html.index("<body")]


def test_page_head_loads_feel_sync_and_motion_defer():
    """`feel.js` 는 머리에 동기로(본문 인라인 엔진이 읽자마자 `esqFeel` 을 쓴다), Motion 은 머리에 `defer` 로 — 화면을 옮길
    때마다 206KB 를 막고 실행하지 않는다. 패널(`chrome=False`)·칸(`wdslot=1`) 문서도 같다."""
    feel = f'<script src="{ui.FEEL_JS_URL}"></script>'
    motion = f'<script src="{ui.MOTION_JS_URL}" defer></script>'
    assert re.fullmatch(r"/assets/feel\.[0-9a-f]{12}\.js", ui.FEEL_JS_URL)
    assert re.fullmatch(r"/assets/motion\.[0-9a-f]{12}\.js", ui.MOTION_JS_URL)
    body = f"<p>x</p><script>{ui.SWIPE_JS}</script>"
    docs = [ui.page("x", body), ui.page("x", body, chrome=False)]
    ui.set_slot(True)
    try:
        docs.append(ui.page("x", body))
    finally:
        ui.set_slot(False)
    for html in docs:
        head = _head(html)
        assert head.count(feel) == 1 and head.count(motion) == 1, head[:400]
        assert html.count(ui.FEEL_JS_URL) == 1 and html.count(ui.MOTION_JS_URL) == 1
        assert html.index(feel) < html.index(ui.SWIPE_JS)       # 인라인 엔진보다 앞
    assert 'class="slot"' in docs[2]
    got = ui.shell_asset(ui.FEEL_JS_URL[len("/assets/"):])
    assert got is not None and got[0] == ui.FEEL_JS.encode() and got[1].startswith("text/javascript")
