"""목록 거르기 칸 공용 도우미(이슈 #20007 판 3) — `ui.filter_box`·`ui.filter_zero` 의 HTML.

지키는 것(계획 `specs/2026-12-06-screen-find-pan3-plan.md` 「공용 계약」):
- 안내 글은 「{무엇} 필터」 한 문형이고 placeholder 와 aria-label 이 같다. 보이는 레이블(`<label>`)은 없다(판단 26).
- 키 세 꼴 — `("f",)` 는 표식 없음, `("f", "/")` 는 `data-wd-find`, `()` 는 `data-wd-nokey`. 단축키를 끄면 kbd·aria-keyshortcuts 가 없다.
- `name` 은 줄 때만 단다(이름이 `q` 면 `/` 가 칸으로 샌다). `url=False` 면 `data-wd-nourl`. `lst` 는 data 속성 선택자만.
- 0건 줄은 숨은 채 서고 검색 쪽 주소를 든다(모듈은 콘솔 경로 글자를 안 든다).
"""
import re

import pytest

import ui


@pytest.fixture
def keys_on(monkeypatch):
    monkeypatch.setattr(ui, "hotkeys_on", lambda: True)


@pytest.fixture
def keys_off(monkeypatch):
    monkeypatch.setattr(ui, "hotkeys_on", lambda: False)


# 칸 안 f 표시(#20485 판단 53) — 읽기 프로그램에는 숨기고(`aria-keyshortcuts` 가 말한다) 툴팁으로 뜻을 단다
KBD = '<kbd aria-hidden="true"' + ui.tip("단축키 f — 이 칸으로") + '>f</kbd>'


def _input(html):
    m = re.search(r"<input [^>]*>", html)
    assert m, html
    return m.group(0)


def test_placeholder_equals_aria_label_and_no_visible_label(keys_on):
    h = ui.filter_box("번호·제목", "이슈")
    inp = _input(h)
    assert 'placeholder="번호·제목 필터"' in inp and 'aria-label="번호·제목 필터"' in inp
    assert "<label" not in h
    assert h.startswith('<div class="fbox" role="search" data-wd-fbox>') and h.endswith("</div>")
    for a in ('type="search"', "data-wd-filter", 'data-unit="이슈"', 'autocomplete="off"', 'spellcheck="false"',
              'enterkeyhint="go"'):
        assert a in inp, a
    assert '<output data-wd-fcount aria-live="polite"></output>' in h


def test_keys_three_shapes(keys_on):
    f = _input(ui.filter_box("a", "b", keys=("f",)))
    assert "data-wd-find" not in f and "data-wd-nokey" not in f and 'aria-keyshortcuts="f"' in f
    fs = ui.filter_box("a", "b", keys=("f", "/"))
    assert "data-wd-find" in _input(fs) and 'aria-keyshortcuts="f /"' in _input(fs)
    assert KBD in fs                                # 힌트는 어느 화면이든 f 하나(결정 이력 2)
    none = ui.filter_box("a", "b", keys=())
    assert "data-wd-nokey" in _input(none) and "aria-keyshortcuts" not in none and "<kbd" not in none
    with pytest.raises(ValueError):
        ui.filter_box("a", "b", keys=("/",))
    with pytest.raises(ValueError):
        ui.filter_box("a", "b", keys=("g",))


def test_hotkeys_off_drops_kbd_and_shortcut(keys_off):
    h = ui.filter_box("a", "b", keys=("f", "/"))
    assert "<kbd" not in h and "aria-keyshortcuts" not in h
    assert "data-wd-find" in h                      # `/` 길은 단축키 켬과 무관한 칸 표식이다


def test_name_only_when_given_and_nourl_and_lst(keys_on):
    assert " name=" not in ui.filter_box("a", "b")
    assert ' name="ref"' in _input(ui.filter_box("a", "b", name="ref"))
    assert "data-wd-nourl" not in ui.filter_box("a", "b")
    assert "data-wd-nourl" in _input(ui.filter_box("a", "b", url=False))
    assert 'data-wd-lst="[data-wd-spaces]"' in ui.filter_box("a", "b", lst="[data-wd-spaces]")
    assert ui.filter_box("a", "b", lst='[data-pane="x"]')
    for bad in (".rows", "div", "[data-a] .x", "[data-a],[data-b]"):
        with pytest.raises(ValueError):
            ui.filter_box("a", "b", lst=bad)
    inp = _input(ui.filter_box("a", "b", attrs=' data-view="turn" '))
    assert inp.endswith(' data-view="turn">')


def test_value_clear_button_and_kbd_follow_q(keys_on):
    empty = ui.filter_box("a", "b")
    assert 'value=""' in empty
    assert re.search(r"<button [^>]*data-wd-fclear[^>]* hidden>", empty)
    assert KBD in empty
    full = ui.filter_box("a", "b", q='  <x>"  ')
    assert 'value="&lt;x&gt;&quot;"' in full
    btn = re.search(r"<button [^>]*data-wd-fclear[^>]*>", full).group(0)
    assert " hidden" not in btn and 'aria-label="필터 글 지우기"' in btn and ui.tip("필터 글 지우기 (Esc)") in btn
    assert 'type="button"' in btn and ui.icon("filter_list_off") in full and ui.icon("close") not in full     # 어긋남 38
    assert KBD.replace(">f<", " hidden>f<") in full


def test_escapes_what_and_unit(keys_on):
    h = ui.filter_box('<b>', '"x"')
    assert 'placeholder="&lt;b&gt; 필터"' in h and 'data-unit="&quot;x&quot;"' in h


def test_filter_zero_text_and_search_link():
    z = ui.filter_zero("이슈가")
    assert z.startswith('<div class="fbox-zero" data-wd-fzero data-subj="이슈가" hidden>')
    assert "<p data-wd-fzt></p>" in z
    a = re.search(r"<a [^>]*>", z).group(0)
    assert 'class="btn ghost"' in a and "data-sw-q" in a
    assert f'href="{ui.url("/search?q=")}"' in a and f'data-search="{ui.url("/search?q=")}"' in a
    assert "통합 검색에서" in z and 'data-keep-label="next"' in a and ui.icon("search") in z     # 빈 목록 다음 동작 — 아이콘+글자(1-8)


def test_filter_zero_uses_base_prefix(monkeypatch):
    import config
    monkeypatch.setattr(config, "base_path", lambda: "/wd")
    assert 'href="/wd/search?q="' in ui.filter_zero("문서나 절이")


def test_module_registered_and_free_of_console_paths():
    js = ui.FILTERBOX_JS
    assert "window.wdFilter" in js and "if (window.wdFilter) return;" in js
    assert "'/search" not in js and "'/issues" not in js and "fetch(" not in js


# ── 칩 둘(작업 2 — 판단 33·44) ────────────────────────────────────────────────

CHECK = '<span class="msr" aria-hidden="true">check</span>'


def test_filter_chip_on_has_check_and_current_off_is_plain():
    on = ui.filter_chip("진행", "/issues?view=made&st=doing", True, n=1234, keepq=True)
    assert on == ('<a class="chip on" aria-current="true" href="/issues?view=made&amp;st=doing" data-keepq>'
                  f'{CHECK}진행 <span class="mv-n">1,234</span></a>')
    off = ui.filter_chip("모두", "/notifications", False)
    assert off == '<a class="chip" href="/notifications">모두</a>'
    assert 'aria-pressed="true"' in ui.filter_chip("리포트 있음", "/issues", True, attrs='aria-pressed="true"')


def test_filter_chip_and_view_bar_take_base_prefix(monkeypatch):
    import config
    monkeypatch.setattr(config, "base_path", lambda: "/wd")
    assert 'href="/wd/decisions?f=all"' in ui.filter_chip("전체", "/decisions?f=all", False)
    assert 'href="/wd/plan?view=week"' in ui.view_bar([("/plan?view=week", "주", True, "")])


def test_view_bar_row_shape_and_current_seg():
    bar = ui.view_bar([("/a?x=1&y=2", "가", False, 'data-seg="a"'), ("/b", "나", True, 'data-seg="b"')])
    assert bar.startswith('<div class="chips wf-seg" data-tabs data-viewbar role="navigation" aria-label="보기">')      # data-viewbar — 하단 칸이 읽는 보기 줄 표지(#20564)
    assert '<a class="chip" href="/a?x=1&amp;y=2" data-seg="a">가</a>' in bar
    assert f'<a class="chip on" href="/b" data-seg="b" aria-current="page">{CHECK}나</a>' in bar
    assert 'aria-label="갈래"' in ui.view_bar([], label="갈래")


def test_filter_zero_with_q_is_shown_and_filled_like_the_module():
    z = ui.filter_zero("이슈가", q=" a b~ ")
    assert z.startswith('<div class="fbox-zero" data-wd-fzero data-subj="이슈가"><p data-wd-fzt>「a b~」에 맞는 이슈가 없다</p>')
    assert 'data-sw-q="a b~" href="/search?q=a%20b%7E" data-search="/search?q="' in z
    assert "통합 검색에서 「a b~」 찾기" in z and " hidden" not in z
    assert "&lt;i&gt;" in ui.filter_zero("대화가", q="<i>") and "<i>" not in ui.filter_zero("대화가", q="<i>")


# ── 필터 메뉴·칩·n/전체(#20485 6-1, 판단 75~79·83·85~91) ─────────────────────────

def test_box_without_menu_has_no_left_icon():
    h = ui.filter_box("번호·제목", "이슈")
    assert ui.icon("filter_list") not in h and "data-wd-fmenu" not in h


def test_box_with_menu_draws_button_menu_and_chip():
    menu = (("필터", (ui.FMenuItem("c", "공장값과 다름", "", 14, True),)),
            ("이동", (ui.FMenuItem("toc", "절로 가기", "toc", None, None),)))
    h = ui.filter_box("설정", "항목", menu=menu, total=106, pact=True)
    assert h.startswith('<div class="fbox-line" data-wd-fline>')
    assert 'class="fbtn on" data-wd-fmenu aria-haspopup="menu" aria-expanded="false"' in h
    assert 'aria-label="필터 메뉴 — 켜진 필터 1: 공장값과 다름"' in h
    assert 'role="menuitemcheckbox" aria-checked="true" data-fkey="c"' in h
    assert 'role="menuitem" data-fkey="toc"' in h and ui.icon("toc") in h
    assert 'data-wd-fchip="c" aria-label="공장값과 다름 필터 끄기"' in h and ui.icon("clear") in h
    assert 'data-wd-total-all="106"' in h and 'data-pact="find"' in h
    off = ui.filter_box("설정", "항목", menu=(("필터", (ui.FMenuItem("c", "공장값과 다름", "", 14, False),)),))
    assert 'class="fbtn" data-wd-fmenu' in off and 'aria-label="필터 메뉴"' in off
    assert re.search(r'data-wd-fchip="c"[^>]* hidden>', off)


def test_find_act_shape():
    assert ui._check_acts((ui.FIND_ACT,)) == (("find", "필터 칸", "filter_list", "find"),)


def test_menu_shape_order_groups_and_count(keys_on):
    """단추 → 메뉴(묶음마다 머리) → 칸 몸 차례, 칩은 칸 뒤. 항목 뒤 수는 천 단위 쉼표, 켜고 끄는 항목은 앞 체크 칸."""
    menu = (("필터", (ui.FMenuItem("c", "공장값과 다름", "", 1234, False),)),
            ("이동", (ui.FMenuItem("toc", "절로 가기", "toc", None, None),)))
    h = ui.filter_box("설정", "항목", menu=menu)
    assert h.index("data-wd-fmenu") < h.index('class="fmenu"') < h.index("data-wd-filter") < h.index("data-wd-fchip")
    assert '<div class="fmenu" role="menu" aria-label="필터 메뉴" hidden>' in h
    assert '<div role="group" aria-label="필터"><p class="fmenu-h" aria-hidden="true">필터</p>' in h
    assert '<div role="group" aria-label="이동"><p class="fmenu-h" aria-hidden="true">이동</p>' in h
    item = re.search(r'<button type="button" role="menuitemcheckbox"[^>]*>.*?</button>', h).group(0)
    assert 'aria-checked="false"' in item and "1,234" in item and ui.icon("check") in item
    act = re.search(r'<button type="button" role="menuitem" [^>]*>.*?</button>', h).group(0)
    assert ui.icon("check") not in act
    btn = re.search(r'<button type="button" class="fbtn"[^>]*>.*?</button>', h).group(0)
    assert ui.icon("filter_list") in btn and ui.icon("expand_more") in btn and ui.tip("필터 메뉴") in btn
    assert h.endswith("</div>") and h.count('class="fbox"') == 1
    assert ui.icon("filter_list") not in h.split('class="fbtn"')[0]


def test_aria_label_in_attrs_wins(keys_on):
    inp = _input(ui.filter_box("설정", "항목", attrs='aria-label="설정 이름·설명·키 필터"'))
    assert inp.count("aria-label=") == 1 and 'aria-label="설정 이름·설명·키 필터"' in inp
    assert 'placeholder="설정 필터"' in inp


def test_escapes_menu_labels():
    h = ui.filter_box("a", "b", menu=(("<g>", (ui.FMenuItem("k", "<x>", "", None, True),)),))
    assert "<x>" not in h and "&lt;x&gt;" in h and "&lt;g&gt;" in h
    assert "data-wd-total-all" not in h and "data-pact" not in h


def test_assets_registered():
    assert "window.wdFMenu" in ui.FBOXMENU_JS and "if (window.wdFMenu) return;" in ui.FBOXMENU_JS
    assert "window.wdLand" in ui.LANDING_JS and "if (window.wdLand) return;" in ui.LANDING_JS


def test_css_touch_area_leaves_the_tooltip_pseudo_alone():
    """필터 단추의 누르는 자리(판단 85)는 `::before` — `::after` 는 툴팁(`[data-tip]::after`)이 쓴다. 오른쪽 여백 규칙은 괄호까지 맞아야
    산다(브라우저는 깨진 선택자를 말없이 버린다)."""
    assert ".fbox>.fbtn::before{" in ui.CSS and ".fbtn::after" not in ui.CSS
    assert ".fbox:not(:has(>button[data-wd-fclear]:not([hidden]))){padding-right:12px}" in ui.CSS


def test_find_attrs_and_row_find_bar():
    """목록 화면 행 속성과 칸 한 줄(#20485 판 2, web/rowfind.js 짝)."""
    assert ui.find_attrs("메일 <발송>", (12,), "todo-3") == ' data-title="메일 &lt;발송&gt;" data-ids="12" data-at="todo-3"'
    assert ui.find_attrs("가", (1, None, "", 2)) == ' data-title="가" data-ids="1 2"' and ui.find_attrs("") == ""
    h = ui.row_find_bar("사유·이슈 번호·제목", "할 일", q="가", total=432)
    assert h.startswith('<div class="fbox-bar" data-wd-fbar>') and h.endswith("</div>")
    for part in ('data-wd-lst="[data-wd-rows]"', 'data-pact="find"', 'placeholder="사유·이슈 번호·제목 필터"', 'data-unit="할 일"',
                 'data-wd-total-all="432"', ' value="가"'):
        assert part in h, part
    assert "data-wd-total-all" not in ui.row_find_bar("가", "나")


def test_rowfind_scripts_order_and_no_console_paths():
    s = ui.ROWFIND_SCRIPTS
    assert s.index(ui.FILTERBOX_JS) < s.index(ui.LANDING_JS) < s.index(ui.ROWFIND_JS) and s.count("<script>") == 3
    assert "</script" not in ui.ROWFIND_JS and "WD_BASE" not in ui.ROWFIND_JS


def test_filtered_first_row_drops_its_divider():
    """카드 첫 행이 필터로 가려지면 남은 첫 행의 구분선이 카드 위 테두리와 두 겹으로 선다(Task 11 캡처 — 관전 목록)."""
    assert ".card>.rows:first-child>.row[data-wd-fout]~.row:not(.row:not([data-wd-fout])~.row){border-top:0}" in ui.CSS


def test_open_filter_menu_hides_its_tip():
    """메뉴가 열린 동안 「필터 메뉴」 툴팁이 윗줄 탭 이름을 덮지 않는다."""
    assert ".fbox>.fbtn[aria-expanded=true]::after{display:none}" in ui.CSS


def test_keys_filter_box_keeps_gap_to_card():
    """단축키 화면의 필터 칸은 감싸개(`.fbox-bar`, 아래 8px)에 든다 — 맨 칸은 아래 카드에 맞붙었다."""
    import keys_page
    h = keys_page.render_page("t")
    assert re.search(r'<div class="fbox-bar">\s*<div class="fbox', h)


def test_todos_band_fades_when_it_scrolls():
    """할 일 띠는 칸에 폭을 내주면 가로로 구른다 — 끝을 흐려 「접어 둠」이 글자 가운데서 잘려 보이지 않게."""
    ul = re.search(r"\.td-band>ul\{display:flex[^}]*\}", ui.TODOS_CSS).group(0)
    assert "mask-image:linear-gradient(to right,#000 calc(100% - 24px),transparent)" in ul and "padding:0 24px 0 4px" in ul


def test_settings_card_text_breaks_by_word():
    """설정 카드 머리글이 낱말 가운데서 꺾이지 않고(「코/드」), 이름 옆 수는 다음 줄로 넘어가도 들여 서지 않는다."""
    css = ui.SETTINGS_CSS
    assert ".set-main :is(.meta,.set-lead){word-break:keep-all;overflow-wrap:anywhere}" in css
    assert ".set-cnt{margin-left" not in css
