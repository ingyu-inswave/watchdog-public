"""고른 화면의 본문 첫 칩 줄이 서브탭 자리(`body > .top + .chips`)에 서지 않는다(이슈 #1647 판 3 계획 「설계와 코드 어긋남」 1)."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import decisions  # noqa: E402,F401
import flow_view  # noqa: E402
import ui  # noqa: E402


@pytest.fixture
def mine(monkeypatch):
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    return ui.set_mine


def _after_top(html):
    return re.search(r'aria-hidden="true">search</span></a></div>(<div class="chips[^"]*"[^>]*>)', html).group(1)


def test_chosen_screen_gets_the_holder(mine):
    mine(("/", "/issues"))
    html = ui.page("이슈", flow_view.toolbar("list"), active="/issues")
    assert _after_top(html) == '<div class="chips" data-nosub hidden>'


def test_decisions_filter_chips_follow_the_holder(mine):
    mine(("/", "/decisions"))
    html = ui.page("결정", '<div class="chips"><a href="#">전체</a></div>', active="/decisions")
    assert '<div class="chips" data-nosub hidden></div><div class="chips"><a href="#">전체</a>' in html


def test_folded_screen_with_strip_keeps_it(mine):
    mine(("/", "/issues"))
    assert "data-nosub" not in ui.page("일정", "<p>x</p>", active="/plan")


def test_zero_slots_unchanged(mine):
    assert "data-nosub" not in ui.page("이슈", "<p>x</p>", active="/issues")


def test_css_hides_the_holder():
    assert "html.mine body > .top + .chips[data-nosub]{display:none}" in ui.TEAM_CSS
