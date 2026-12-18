"""목록 거르기 칸 공용 도우미(이슈 #20007 판 3) — `ui.filter_box`·`ui.filter_zero` 의 HTML.

지키는 것(계획 `specs/2026-12-06-screen-find-pan3-plan.md` 「공용 계약」):
- 안내 글은 「{무엇} 거르기」 한 문형이고 placeholder 와 aria-label 이 같다. 보이는 레이블(`<label>`)은 없다(판단 26).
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


def _input(html):
    m = re.search(r"<input [^>]*>", html)
    assert m, html
    return m.group(0)


def test_placeholder_equals_aria_label_and_no_visible_label(keys_on):
    h = ui.filter_box("번호·제목", "이슈")
    inp = _input(h)
    assert 'placeholder="번호·제목 거르기"' in inp and 'aria-label="번호·제목 거르기"' in inp
    assert "<label" not in h
    assert h.startswith('<div class="fbox" role="search" data-wd-fbox>') and h.endswith("</div>")
    assert ui.icon("filter_list") in h
    for a in ('type="search"', "data-wd-filter", 'data-unit="이슈"', 'autocomplete="off"', 'spellcheck="false"',
              'enterkeyhint="go"'):
        assert a in inp, a
    assert '<output data-wd-fcount aria-live="polite"></output>' in h


def test_keys_three_shapes(keys_on):
    f = _input(ui.filter_box("a", "b", keys=("f",)))
    assert "data-wd-find" not in f and "data-wd-nokey" not in f and 'aria-keyshortcuts="f"' in f
    fs = ui.filter_box("a", "b", keys=("f", "/"))
    assert "data-wd-find" in _input(fs) and 'aria-keyshortcuts="f /"' in _input(fs)
    assert "<kbd>f</kbd>" in fs                     # 힌트는 어느 화면이든 f 하나(결정 이력 2)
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
    assert "<kbd>f</kbd>" in empty
    full = ui.filter_box("a", "b", q='  <x>"  ')
    assert 'value="&lt;x&gt;&quot;"' in full
    btn = re.search(r"<button [^>]*data-wd-fclear[^>]*>", full).group(0)
    assert " hidden" not in btn and 'aria-label="거르기 지우기"' in btn and ui.tip("거르기 지우기 (Esc)") in btn
    assert 'type="button"' in btn and ui.icon("filter_list_off") in full and ui.icon("close") not in full     # 어긋남 38
    assert "<kbd hidden>f</kbd>" in full


def test_escapes_what_and_unit(keys_on):
    h = ui.filter_box('<b>', '"x"')
    assert 'placeholder="&lt;b&gt; 거르기"' in h and 'data-unit="&quot;x&quot;"' in h


def test_filter_zero_text_and_search_link():
    z = ui.filter_zero("이슈가")
    assert z.startswith('<div class="fbox-zero" data-wd-fzero data-subj="이슈가" hidden>')
    assert "<p data-wd-fzt></p>" in z
    a = re.search(r"<a [^>]*>", z).group(0)
    assert 'class="btn ghost"' in a and "data-sw-q" in a
    assert f'href="{ui.url("/search?q=")}"' in a and f'data-search="{ui.url("/search?q=")}"' in a
    assert "검색 창에서" in z and 'data-keep-label="next"' in a and ui.icon("search") in z     # 빈 목록 다음 동작 — 아이콘+글자(1-8)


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
    assert bar.startswith('<div class="chips wf-seg" data-tabs role="navigation" aria-label="보기">')
    assert '<a class="chip" href="/a?x=1&amp;y=2" data-seg="a">가</a>' in bar
    assert f'<a class="chip on" href="/b" data-seg="b" aria-current="page">{CHECK}나</a>' in bar
    assert 'aria-label="갈래"' in ui.view_bar([], label="갈래")


def test_filter_zero_with_q_is_shown_and_filled_like_the_module():
    z = ui.filter_zero("이슈가", q=" a b~ ")
    assert z.startswith('<div class="fbox-zero" data-wd-fzero data-subj="이슈가"><p data-wd-fzt>「a b~」에 맞는 이슈가 없다</p>')
    assert 'data-sw-q="a b~" href="/search?q=a%20b%7E" data-search="/search?q="' in z
    assert "검색 창에서 「a b~」 찾기" in z and " hidden" not in z
    assert "&lt;i&gt;" in ui.filter_zero("대화가", q="<i>") and "<i>" not in ui.filter_zero("대화가", q="<i>")
