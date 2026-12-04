"""이슈 #2348 판 1 — 메뉴에서 「대화」는 이슈 바로 뒤다.

세션 목록(`/sessions`)이 `SUBNAV["/issues"]` 의 둘째 칸 「대화」로 선다(팀 모드는 이슈 #2294 판 B 가 걷었다).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


import console  # noqa: F401,E402 — import 가 켠 플러그인의 메뉴를 SUBNAV 에 넣는다
import ui  # noqa: E402


def test_talk_right_after_issues():
    items = ui.drawer_items("/issues", "이슈")
    assert items[1] == ("/sessions", "대화", "forum")
    assert [p for p, *_ in items].count("/sessions") == 1


def test_calendar_after_talk_with_google():
    paths = [p for p, *_ in ui.drawer_items("/issues", "이슈")]
    assert paths[:4] == ["/issues", "/sessions", "/calendar", "/plan"]


def test_hotkey_dot_kept():
    assert ui.HOTKEY_DEFAULTS["/sessions"] == "."
