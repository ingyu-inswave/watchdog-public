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
    # 판단 28(뒤는 플러그인 칸, 둘째는 #20544 대화, 셋째는 #20243 기술지원, 「내 요청」 뒤 「팀원 요청」은 #20494 판 2)
    assert paths[:10] == ["/issues", "/talk", "/field", "/plan", "/decisions", "/requests", "/asks", "/merge", "/code", "/live"]
    assert "/sessions" not in paths


def test_sessions_stays_in_tools_as_sessions():
    assert ("/sessions", "세션", "hourglass_top") in ui.drawer_items("/issues", "이슈")
    assert ui.HOTKEY_DEFAULTS["/sessions"] == "."


def test_saved_sessions_is_skipped_in_first_tier(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", ("/docs", "/issues", "/decisions", "/sessions", "/merge"))   # 옛 `/` 는 메뉴에서 빠졌다(#20145 판 2)
    assert "/sessions" not in ui.first_tier()
    first, _loose, groups = ui.fold_layout()
    assert [p for p, *_ in first][:4] == ["/docs", "/issues", "/decisions", "/merge"]   # 넷째 칸이 머지 큐로 당겨진다
    assert any(p == "/sessions" for *_g, items in groups for p, *_ in items)          # 「도구 모두」에는 남는다
    assert ui._MINE[3] == "/sessions"                                               # 저장값(캐시)은 그대로


import datetime  # noqa: E402
import re  # noqa: E402

import chatsched_view  # noqa: E402
import talkview  # noqa: E402

_FACTS = {"pinned": False, "coord": False, "pm": "", "pe": "", "dm": "", "de": "", "rounds": 2}


def test_relay_row_after_relaunch():
    """⋮ 「새 세션으로 넘어가기」(이슈 #20300) — 「다시 띄우기」 줄 바로 뒤, 숨은 채로(JS 가 산 세션일 때 켠다). 조정 이슈는 없다."""
    m = talkview._menu_html(7, None, token="t", facts=_FACTS)
    acts = re.findall(r'data-act="([a-z-]+)"', m)
    assert acts[acts.index("relaunch") + 1] == "relay-now"
    row = re.search(r'<button [^>]*data-act="relay-now"[^>]*>.*?</button>', m)[0]
    assert " hidden" in row and ui.icon("forward") in row and "새 세션으로 넘어가기" in row and '<span class="dim tk-mrel"></span>' in row
    m = talkview._menu_html(7, {"n": 6}, token="t", facts=_FACTS)             # 받는 세션 회차를 알면 덧글 처음 값을 그린다
    assert '<span class="dim tk-mrel">6회차를 끄고 7회차로</span>' in m
    assert 'data-act="relay-now"' not in talkview._menu_html(7, None, token="t", facts=dict(_FACTS, coord=True))


def test_send_when_menu_relay_row():
    now = datetime.datetime(2026, 12, 11, 10, 0)
    m = chatsched_view.menu_html("compose", now=now, relay=True)
    first = re.search(r'<[a-z]+ [^>]*role="menuitem"[^>]*>', m)[0]
    assert 'data-lp="relay"' in first and "data-when" not in first
    assert "새 세션으로" in m[:m.index('data-lp="relay"')] and "새 세션으로 넘어가기" in m and '<span class="tk-lprn"></span>' in m
    assert '<span class="tk-lprn">쓴 글은 7회차 첫 글로</span>' in chatsched_view.menu_html("compose", now=now, relay=True, relay_n=6)
    assert '<span class="tk-lprn">쓴 글은 3회차 첫 글로</span>' in talkview._sec_when_html(now, relay_n=2)
    assert 'data-lp="relay"' not in chatsched_view.menu_html("compose", now=now)
    assert 'data-lp="relay"' not in chatsched_view.menu_html("compose", now=now, relay=False)
    assert 'data-lp="relay"' not in chatsched_view.menu_html("pre", now=now, relay=True)
    sec = talkview._sec_when_html(now)
    first = re.search(r'<[a-z]+ [^>]*role="menuitem"[^>]*>', sec)[0]
    assert 'data-lp="relay"' in first and "data-in" not in first
    assert 'data-lp="relay"' in talkview._send_when_html(now) and 'data-lp="relay"' not in talkview._send_when_html(now, relay=False)
