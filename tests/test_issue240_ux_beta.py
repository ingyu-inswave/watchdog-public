"""이슈 #240 E3 UX 감사 구현 그물 — β 묶음(E3-1·8·14·22·24; 달력 E3-2·3·13 은 google 플러그인).

감사 표(docs/ux-audit-2026-09.md)의 행이 계약이다. 여기서 재는 것은 렌더
문자열·스타일시트 규칙이고, 픽셀(44px·둘째 줄·간격)은 라이브 게이트
`tests/live/ux-beta.mjs` 와 증적 `evidence/2026-09-02-ux-beta/` 가 잰다."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import inbox              # noqa: E402
import issues             # noqa: E402
import tracker            # noqa: E402
import ui                 # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _block(css, head):
    """`head{` 로 시작하는 블록 본문 — 중괄호 깊이로 끝을 찾는다."""
    i = css.index(head)
    j = css.index("{", i) + 1
    depth = 1
    k = j
    while depth:
        depth += {"{": 1, "}": -1}.get(css[k], 0)
        k += 1
    return css[j:k - 1]


# ── E3-1 태그 칩 접이 — 6개 + 「N개 더」 ────────────────────────────────────

def _tags_page(conn, n, **kw):
    for i in range(n):
        tracker.create(conn, f"표본 {i}", tags=f"t{i:02d}", size="M")
    return issues._filter_chips(conn, None, kw.get("tag"), None, None)


def test_e3_1_seven_tags_fold_the_seventh(conn):
    html = _tags_page(conn, 7)
    assert 'class="fold-inline tagmore"' in html
    assert "<summary data-more-n=\"1\">1개 더</summary>" in html   # 넘침 표식(이슈 #20278 단추 규칙)
    # 필터 링크는 접이 안팎이 같은 꼴이다
    assert html.count('href="/issues?tag=t0') == 7
    assert 'href="/issues?tag=t06"' in html.split("tagmore")[1]


def test_e3_1_six_tags_have_no_fold(conn):
    html = _tags_page(conn, 6)
    assert "tagmore" not in html and "개 더" not in html
    assert html.count('href="/issues?tag=t0') == 6


def test_e3_1_active_tag_behind_the_fold_opens_it(conn):
    html = _tags_page(conn, 9, tag="t08")
    assert '<details class="fold-inline tagmore" open>' in html
    html2 = _tags_page(conn, 9, tag="t01")
    assert '<details class="fold-inline tagmore">' in html2


def test_e3_1_show_count_is_six():
    assert issues.TAG_SHOW == 6


# ── E3-8 목록 행 완료 버튼 44px · 폰 메뉴 첫 항목 ───────────────────────────

def test_e3_8_quickdone_button_is_44_and_kept_off_the_link():
    css = ui.CSS
    b = _block(css, ".row form.quickdone .btn{")
    assert "min-width:44px" in b and "min-height:44px" in b
    # 선택자 목록은 늘 수 있다 — 이 규칙은 판정 칸이 붙는 행(이슈 #707)을 위해
    # `.row.rowform>form.quickdone` 을 함께 갖는다. 재는 것은 선언(자라지도
    # 눌리지도 않고 링크에서 34px 떨어진다)이지 선택자 모양이 아니다.
    assert re.search(r"\.row form\.quickdone[^{}]*\{flex:none;margin-left:34px\}",
                     css)                                   # + gap 10 = 44
    # 폰에선 종전대로 숨긴다(⋯ 메뉴가 진다)
    assert "@media (max-width:700px){.row form.quickdone{display:none}}" in css


def test_e3_8_phone_menu_first_item_is_done():
    conn = tracker.connect()          # render_issues_page 가 여는 그 DB(conftest)
    tracker.create(conn, "열린 것", size="M")
    tracker.create(conn, "진행 것", state="doing", size="M")
    tracker.create(conn, "끝난 것", state="done", size="M")
    conn.close()
    # 행 메뉴만 — 도구줄 ⋯(이슈 #2344)도 같은 `.rmenu` 를 쓴다. 완료 행은 기본 목록이 아니라 「완료」 거르기에 선다
    # (기본 목록은 「완료」 줄 하나 — 이슈 #2344 판단 35)
    def firsts(html):
        menus = html[html.index('data-pane="ilist"'):].split('<div class="rmenu">')[1:]
        return [re.search(r'class="mi">\s*([^<]+)</button>', m).group(1).strip() for m in menus]
    # 미완 행 둘은 「완료로」가 첫 항목, 완료 행은 완료가 빠져 「열림으로」
    assert sorted(firsts(issues.render_issues_page("TOK"))) == ["완료로", "완료로"]
    assert firsts(issues.render_issues_page("TOK", state="done")) == ["열림으로"]


def test_e3_8_quickdone_form_still_posts_state_with_token():
    conn = tracker.connect()
    iid = tracker.create(conn, "x", size="M")
    conn.close()
    html = issues.render_issues_page("TOK")
    form = html[html.index('class="quickdone"') - 80:html.index('class="quickdone"') + 400]
    assert f'action="/issues/{iid}/state"' in form
    assert 'name="token" value="TOK"' in form and 'name="state" value="done"' in form


# E3-2·3·13(달력)은 판 G 가 google 플러그인으로 옮겼다 —
# `plugins/google/tests/test_issue240_ux_beta_google.py`.


# ── E3-14 /issues 폰 — 빠른등록 접이 + 칩 줄 가로 스크롤 ────────────────────

def test_e3_14_issues_page_has_no_folded_quick_add():
    """상태별 쪽의 접힌 빠른등록은 새 이슈 판으로 갈음했다(이슈 #2344 판 3, 대응표: 빠른등록 → 새 이슈 판) — 폰 첫 화면을
    밀지 않는다는 E3-14 의 뜻은 판이 닫힌 채 서는 것으로 지킨다(`#new`·누름에만 선다). 홈의 펼친 카드(`quick_form`)는 옛 「지금」
    화면과 함께 걷었다(이슈 #20235)."""
    html = issues.render_issues_page("TOK")
    assert "quickfold" not in html
    assert '<form id="new" class="ni"' in html and 'class="ni on"' not in html   # 판은 닫힌 채 낸다


def test_e3_14_state_chips_row_scrolls_on_phone():
    html = issues.render_issues_page("TOK")
    assert '<div class="chips scrollx">' in html
    phone = _block(ui.CSS, "@media (max-width:700px){\n  .chips.scrollx{")
    assert "flex-wrap:nowrap" in phone and "overflow-x:auto" in phone


# ── E3-22 빠른등록 버튼 라벨 ────────────────────────────────────────────────

def test_e3_22_quick_buttons_keep_words_whole():
    html = inbox.throw_form("TOK")          # 빠른등록(`issues.quick_form`)은 걷었고(이슈 #20235) 같은 단추 줄은 던지기 상자가 쓴다
    assert '<div class="btns qbtns">' in html
    css = ui.CSS
    q = _block(css, ".qbtns .btn{")
    assert "white-space:nowrap" in q and "word-break:keep-all" in q
    assert "@media (max-width:700px){.qbtns .btn:first-child{flex-basis:100%}}" in css


# ── E3-24 상세줄 인라인 링크 터치 패딩 ──────────────────────────────────────

def test_e3_24_row_detail_links_get_coarse_padding_only():
    css = ui.CSS
    coarse = _block(css, "@media (pointer:coarse){")
    assert ".row-detail a{display:inline-block;padding:6px 3px;margin:-4px -3px}" in coarse
    # 데스크톱 규칙은 그대로(줄 높이를 안 건드리는 inline padding)
    assert ".row-detail a{padding:4px 0}" in css
    # α 의 44px 블록은 손대지 않았다
    assert ".btn,button.pill,a.pill,.chip,details>summary,.rowmenu>summary{min-height:44px}" in coarse
