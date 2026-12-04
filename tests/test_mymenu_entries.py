"""내 메뉴 고치기 화면의 입구 둘(이슈 #1647 판단 9 ①④, 설계 6.4 끝·6.8) — 설정 카드와 검색 이름 색인 항목. 팀 모드엔 둘 다 없다."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import config  # noqa: E402
import mymenu_page  # noqa: E402
import namesrc  # noqa: E402
import palette  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402

ITEM_KEY = "a:/settings/menu"


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(config, "BASE_PATH", "")
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    return ui.set_mine


def test_card_on_top_in_zero_slots(personal):
    html = settings_page.render_page("T")
    card = settings_page._my_menu_card()
    assert card and html.index(card) < html.index('action="/settings/save"')
    assert f'{ui.icon("edit")} 내 메뉴</span>' in card and "고른 화면이 없다 — 메뉴는 기본 모양이다" in card
    assert '<p class="meta"><a href="/settings/menu">내 메뉴 고치기</a></p>' in card


def test_card_names_standing_rows(personal):
    personal(("/issues", "/zz-off", "/"))
    assert "고른 화면 2칸 — 이슈 · 지금" in settings_page._my_menu_card()


def test_card_link_prefixed(personal, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    assert '<a href="/wd/settings/menu">' in settings_page._my_menu_card()


def test_no_card_in_team_mode(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert settings_page._my_menu_card() == ""


@pytest.mark.parametrize("mine", [(), ("/issues", "/")])
def test_name_index_item_in_personal(personal, mine):
    personal(mine)
    items = {it.key: it for it in namesrc.screen_items()}
    it = items[ITEM_KEY]
    assert (it.kind, it.sub, it.name, it.path, it.loc, it.href) == ("act", "screen", "내 메뉴", mymenu_page.PATH, "설정",
                                                                    mymenu_page.PATH)
    conn = tracker.connect()          # 루트 conftest 의 autouse 가 임시 DB 로 돌려 둔다(조정 F2 — items 는 conn 을 받는다)
    try:
        screens = palette.items(conn)["screens"]
    finally:
        conn.close()
    assert all(s.get("path") != mymenu_page.PATH for s in screens)   # 팔레트 화면 목록(개인 골든)에는 없다


def test_no_name_index_item_in_team(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert ITEM_KEY not in {it.key for it in namesrc.screen_items()}
