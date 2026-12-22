"""이슈 #240 E3 UX 감사 구현 그물 — β 묶음(E3-14·22·24; 달력 E3-2·3·13 은 google 플러그인, 태그 칩 접이 E3-1 과 행 완료 단추 E3-8 은 상태별 목록과 함께 걷었다).

감사 표(docs/ux-audit-2026-09.md)의 행이 계약이다. 여기서 재는 것은 렌더
문자열·스타일시트 규칙이고, 픽셀(44px·둘째 줄·간격)은 라이브 게이트
`tests/live/ux-beta.mjs` 와 증적 `evidence/2026-09-02-ux-beta/` 가 잰다."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flow_view          # noqa: E402
import inbox              # noqa: E402
import ui                 # noqa: E402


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


# E3-2·3·13(달력)은 판 G 가 google 플러그인으로 옮겼다 —
# `plugins/google/tests/test_issue240_ux_beta_google.py`.


# ── E3-14 /issues 폰 — 빠른등록 접이 ─────────────────────────────────────

def test_e3_14_issues_page_has_no_folded_quick_add():
    """접힌 빠른등록은 새 이슈 판으로 갈음했다(이슈 #2344 판 3, 대응표: 빠른등록 → 새 이슈 판) — 폰 첫 화면을
    밀지 않는다는 E3-14 의 뜻은 판이 닫힌 채 서는 것으로 지킨다(`#new`·누름에만 선다). 홈의 펼친 카드(`quick_form`)는 옛 「지금」
    화면과 함께 걷었다(이슈 #20235). `/issues` 첫 화면은 작업 화면이다(이슈 #20619)."""
    html = flow_view.render_page("TOK")
    assert "quickfold" not in html
    assert '<form id="new" class="ni"' in html and 'class="ni on"' not in html   # 판은 닫힌 채 낸다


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
