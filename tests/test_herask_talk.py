"""「여기서 묻기」의 이슈 대화 면(이슈 #20628 작업 7) — 어디에 서고 어디에 안 서나, 입구 둘, 세션으로 글이 갈 길이 없는 것.

굴린 자리와 초점은 브라우저가 있어야 재므로 `tests/live/herask.mjs` 의 `talk…` 시험이 본다."""
import re

import pytest

import talkdrawer
import talkview
import tracker
import ui

ENTRY = 'data-pact="ask"'


@pytest.fixture
def page(monkeypatch):
    import commits
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "구동기 고르기", size="S")
    tracker.add_decision(conn, iid, title="무엇으로 할까", body="OpenCode 로 할지 고른다", options=["한다", "안 한다"])
    conn.commit()

    def draw(secwin=False, chrome=True, iwin=False):
        try:
            ui.set_secwin(secwin)
            ui.set_iwin(iwin)
            ui.set_chrome(chrome and not secwin and not iwin)
            code, body = talkview.render_page("tok", iid, agents={}, registry=None)
        finally:
            ui.set_secwin(False)
            ui.set_iwin(False)
            ui.set_chrome(True)
        assert code == 200
        return body
    return draw


@pytest.mark.parametrize("mode", [{}, {"chrome": False}, {"iwin": True}], ids=["대화 면", "따로 창", "이슈 창"])
def test_flow_and_decision_card_are_read_here(page, mode):
    body = page(**mode)
    assert '<div class="sc-body" data-ask="talk"></div>' in body and '<div class="sc-decslot" data-ask="talk">' in body
    assert body.count('data-ask="') == 2, "바닥 칸과 머리에서는 고르지 않는다"
    assert 'data-here-face="talk"' in body and 'data-token="tok"' in body
    assert body.count(ENTRY) == 2, "입구는 머리 ⋯ 메뉴 한 줄과 ＋ 서랍 칸 하나다"


def test_secretary_window_has_none_of_it(page):
    body = page(secwin=True)
    assert not re.search(r'data-ask="|data-here-face|(src|href)="[^"]*herask|' + ENTRY, body)
    assert 'data-d="ask"' not in body


def test_entries_say_the_one_name(page):
    body = page()
    menu = body[body.index('id="tk-menu"'):]
    row = re.search(r'<button[^>]*data-pact="ask"[^>]*>.*?</button>', menu)[0]
    assert ui.icon("dictionary") in row and '<span class="l">여기서 묻기</span>' in row and "<kbd>q</kbd>" in row and 'role="menuitem"' in row
    tile = re.search(r'<button[^>]*data-d="ask"[^>]*>.*?</button>', body)[0]
    assert ui.icon("dictionary") in tile and "<span>여기서 묻기</span>" in tile and ENTRY in tile
    assert talkdrawer.TILES[-4:] == ("ask", "to", "voice", "vtalk"), "쓰던 칸의 자리를 안 바꾼다 — 새 칸은 뒤에 붙는다"


def test_menu_letter_hides_when_shortcuts_are_off(page, monkeypatch):
    monkeypatch.setattr(ui, "hotkeys_on", lambda: False)
    assert "<kbd>q</kbd>" not in page()


def test_adapter_never_sends_to_the_session():
    """대화 면 어댑터가 대화 면 스크립트에서 부르는 것은 자리 지키기 하나다 — 보내기·글 칸 채우기 길을 부르지 않는다."""
    js = re.sub(r"/\*.*?\*/", "", ui.HERASK_JS, flags=re.S)
    assert set(re.findall(r"scApi\.(\w+)", js)) == {"reading"}
    assert "sessionchat/" not in js and "/sessionchat'" not in js and ".submit(" not in js and "requestSubmit" not in js
