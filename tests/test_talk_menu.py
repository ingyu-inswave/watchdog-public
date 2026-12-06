"""이슈 #2417 판단 3·28 — 「대화」 칸이 서브탭에서 빠지고 세션 목록(`/sessions`)은 「도구 모두」 전용이 된다.

이슈 #2348 판 1 이 세운 서브탭 둘째 칸 「대화」를 걷는다. 저장된 내 메뉴(`menu.mine`)에 `/sessions` 가 있어도
코드는 그 값을 고치지 않고 첫 단계에서만 건너뛴다(`ui.NO_FIRST_TIER`).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


import console  # noqa: F401,E402 — import 가 켠 플러그인의 메뉴를 SUBNAV 에 넣는다
import ui  # noqa: E402


def test_sessions_is_not_a_subtab_any_more():
    paths = [p for p, *_ in ui.SUBNAV["/issues"]]
    assert paths[:6] == ["/issues", "/plan", "/decisions", "/merge", "/code", "/live"]   # 판단 28(뒤는 플러그인 칸)
    assert "/sessions" not in paths


def test_sessions_stays_in_tools_as_sessions():
    assert ("/sessions", "세션", "hourglass_top") in ui.drawer_items("/issues", "이슈")
    assert ui.HOTKEY_DEFAULTS["/sessions"] == "."


def test_saved_sessions_is_skipped_in_first_tier(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", ("/", "/issues", "/decisions", "/sessions", "/merge"))
    assert "/sessions" not in ui.first_tier()
    first, _loose, groups = ui.fold_layout()
    assert [p for p, *_ in first][:4] == ["/", "/issues", "/decisions", "/merge"]   # 넷째 칸이 머지 큐로 당겨진다
    assert any(p == "/sessions" for *_g, items in groups for p, *_ in items)          # 「도구 모두」에는 남는다
    assert ui._MINE[3] == "/sessions"                                               # 저장값(캐시)은 그대로
