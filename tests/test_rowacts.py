"""목록 행의 ⋯ 메뉴 정의(이슈 #20619, `rowacts.py`) — rowacts-decisions.md 5절의 「보이는 조건」 표와 행이 싣는 값."""
import os
import re

import pytest

import rowacts

TABLE = [
    # (목록, 사실, 보일 줄)
    ("work", {}, "done pin resv all"),
    ("work", {"give": True}, "done give pin resv all"),
    ("work", {"report": "/issues/5/report/9", "pinned": True}, "done rep pin resv all"),
    ("work", {"closed": True}, "reopen all"),
    ("work", {"closed": True, "report": "/r", "pinned": True}, "reopen rep pin all"),
    ("work", {"closed": True, "give": True}, "reopen all"),                      # 닫힌 이슈는 못 맡긴다
    ("mine", {"give": True}, "done pin resv all"),                               # 「내가 할 일」은 맡기지 않는다
    ("mine", {"weekly": True}, "wend pin resv all"),                             # 매주 하는 일은 이번 차례만 끝낸다
    ("mine", {"weekly": True, "closed": True}, "reopen all"),
    ("made", {}, "done pin resv"),                                               # 만든 순은 행 누름이 이미 시트다
    ("made", {"closed": True, "report": "/r"}, "reopen rep"),
    ("delegate", {"give": True}, "done give pin resv later all"),
    ("delegate", {}, "done pin resv later all"),
    ("delegate", {"dated": True}, "done pin resv all"),                          # 날짜가 걸렸으면 「나중에」가 없다
]


@pytest.mark.parametrize("place,facts,want", TABLE)
def test_lines_shown_for_row_facts(place, facts, want):
    assert " ".join(rowacts.keys(place, **facts)) == want


def test_at_most_six_lines_in_any_list():
    import itertools
    names = ("closed", "weekly", "give", "pinned", "dated")
    for place in rowacts.PLACES:
        for bits in itertools.product((False, True), repeat=len(names)):
            got = rowacts.keys(place, report="/r", **dict(zip(names, bits)))
            assert len([k for k in got if k != "all"]) <= 6
            assert got[0] in ("done", "wend", "reopen")                          # 첫 줄은 늘 같은 자리다 — `.` Enter 로 세션이 뜨지 않게


def test_unknown_place_is_refused():
    with pytest.raises(ValueError):
        rowacts.keys("somewhere")


def test_cell_carries_keys_and_values_only():
    h = rowacts.cell(20609, "delegate", was="open", give=True, size="S", until="2027-01-21")
    assert h.startswith('<details class="rowmenu ra"')
    assert 'data-ra="done give pin resv later all"' in h and 'data-iid="20609"' in h
    assert 'data-was="open"' in h and 'data-size="S"' in h and 'data-until="2027-01-21"' in h
    assert "완료로" not in h and "data-pin" not in h                              # 줄의 글은 쪽에 한 벌, 빈 값은 안 싣는다
    assert 'aria-haspopup="menu" aria-expanded="false"' in h and ">#20609 동작<" in h
    assert len(h) < 700


def test_until_only_when_later_line_shows():
    assert "data-until" not in rowacts.cell(5, "delegate", dated=True, until="2027-01-21")


def test_dragged_cell_says_so():
    h = rowacts.cell(1745, "work", pinned=True, drag=True)
    assert "ra-d" in h and "#1745 동작<span class=\"ra-dg\">, 끌면 차례 바꾸기</span>" in h and 'data-pin="1"' in h


def test_values_are_escaped():
    assert '"><b>' not in rowacts.cell(5, "work", was='"><b>', day='"><b>')


def test_template_holds_every_line_once_in_order():
    h = rowacts.template("tok", "/issues?t=work")
    assert re.findall(r'data-ra-k="(\w+)"', h) == list(rowacts.KEYS)
    assert h.count('role="menu"') == 1 and h.count('role="menuitem"') == len(rowacts.KEYS)
    assert 'name="token" value="tok"' in h and "data-token" not in h       # 쪽의 토큰 자리(`[data-token]`)로 잡히지 않는다
    assert 'data-back="/issues?t=work"' in h
    assert re.search(r'<a data-resv class="mi" role="menuitem" data-ra-k="resv">', h)


def test_icons_are_in_the_subset():
    import pathlib
    have = set((pathlib.Path(rowacts.__file__).parent / "assets/msr-icons.txt").read_text().split())
    assert {x[1] for x in rowacts.LINES} | {"more_horiz"} <= have


def test_give_button_is_named_with_its_number():
    h = rowacts.give_button(2424)
    assert h.startswith('<button type="button" class="ra-g" data-ra-give') and 'aria-label="#2424 맡기기"' in h and h.endswith(">맡기기</button>")


def _web(name):
    with open(os.path.join(os.path.dirname(rowacts.__file__), "web", name), encoding="utf-8") as f:
        return f.read()


def test_swipe_eats_the_click_before_the_menu_hears_it():
    """⋯ 위에서 시작한 밀기 뒤의 누름은 메뉴를 열지 않는다. ⋯ 의 듣개는 문서 잡기 단계라, 먹는 듣개가 같은 문서에 나중에 붙으면 메뉴가 먼저
    듣는다 — 창 잡기 단계에 붙인다."""
    js = _web("swipe.js")
    eat = js[js.index("function eatClick("):]
    eat = eat[:eat.index("\n  }\n")]
    assert "window.addEventListener('click',f,true)" in eat and "document." not in eat


def test_open_memo_keeps_the_cell_on_the_first_line():
    """내가 할 일의 메모를 펴면 행이 길어진다 — ⋯ 의 자리는 행 전체가 아니라 첫 줄이 기준이다(폰에서 메모의 「완료」 단추 위에 겹쳤다)."""
    css = _web("shell.css")
    assert ".mb-row>.rowmenu.ra{grid-row:1/2}" in css
    assert ".mb-row:has(>.mb-memo:not([hidden]))>.rowmenu.ra{top:20px}" in css


def test_dots_never_outgrow_their_button():
    """누르는 칸은 글자 크기를 안 따르니 그림도 칸을 넘지 않는다 — 171% 에서 34px 그림이 32px 칸에 잘렸다."""
    from helpers import css_rule
    css = _web("shell.css")
    assert "width:32px;height:32px" in css_rule(css, ".rowmenu.ra>summary")
    assert "font-size:min(calc(20px * var(--uz, 1)), 32px)" in css_rule(css, ".rowmenu.ra>summary .msr")
