"""이슈 #2348 판 1 — 메뉴에서 「대화」는 이슈 바로 뒤다(개인 모드). 팀 모드 메뉴는 그대로다.

세션 목록(`/sessions`)이 개인 모드에서는 `SUBNAV["/issues"]` 의 둘째 칸 「대화」로 서고, 팀 모드에서는 종전처럼
드로어 꼬리(`DRAWER_EXTRA`)에 「세션」으로 남는다. 팀 메뉴가 글자 그대로 같은지는 `test_team_menu_golden.py` 의
골든이 재고, 여기서는 항목 목록으로 짚는다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import config  # noqa: E402
import console  # noqa: F401,E402 — import 가 켠 플러그인의 메뉴를 SUBNAV 에 넣는다
import ui  # noqa: E402


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")


@pytest.fixture
def team(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")


def test_personal_talk_right_after_issues(personal):
    items = ui.drawer_items("/issues", "이슈")
    assert items[1] == ("/sessions", "대화", "forum")
    assert [p for p, *_ in items].count("/sessions") == 1


def test_calendar_after_talk_with_google(personal):
    paths = [p for p, *_ in ui.drawer_items("/issues", "이슈")]
    assert paths[:4] == ["/issues", "/sessions", "/calendar", "/plan"]


def test_team_keeps_sessions_as_drawer_tail(team):
    items = ui.drawer_items("/issues", "이슈")
    assert items[-1] == ("/sessions", "세션", "hourglass_top")
    assert [p for p, *_ in items].count("/sessions") == 1
    assert items[1][0] != "/sessions"


def test_team_subnav_has_no_sessions_row(team):
    assert "/sessions" not in [p for p, *_ in ui._mode_items(ui.SUBNAV["/issues"])]


def test_hotkey_dot_kept():
    assert ui.HOTKEY_DEFAULTS["/sessions"] == "."
