"""이슈 #2313 — 드로어 전용 화면(DRAWER_EXTRA, 지금은 `/sessions` 와 `/show`)은 서브탭 줄을 내지 않는다.

서브탭에서 뺀 화면(이슈 #1420 판단 5)에 형제 칩만 늘어놓으면 켜진 칸 없는 줄이 「여기가 어디」를 거짓말한다.
빈 자리 표지(`NOSUB`)를 내 본문 첫 `.chips` 가 서브탭으로 걷히지 않게 한다.
"""
import pytest

import ui


def _drawer_only():
    return [p for items in ui.DRAWER_EXTRA.values() for p, _l, _i in items]


def test_sessions_is_drawer_only():
    assert "/sessions" in _drawer_only()


@pytest.mark.parametrize("path", _drawer_only())
def test_drawer_only_screen_has_no_subnav_row(path):
    html = ui.subnav(path)
    assert 'class="chip' not in html.replace('class="chips', ""), html
    assert html == ui.NOSUB


@pytest.mark.parametrize("path", _drawer_only())
def test_drawer_only_screen_team_mode_has_no_subnav_row(path, monkeypatch):
    monkeypatch.setattr(ui, "folded", lambda: True)
    assert ui.subnav(path) == ui.NOSUB


def test_sibling_screen_keeps_subnav_with_active_chip():
    group = ui.GROUP["/sessions"]
    sibling = ui.SUBNAV[group][0][0]
    html = ui.subnav(sibling)
    assert 'class="chip on"' in html and 'data-subnav=' in html
