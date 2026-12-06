"""대화 면 「새 창으로 열기」(이슈 #2399) — 계약 문자열.

넓은 창은 머리 줄 링크 단추(`a.tk-win`), 좁은 창·폰은 테마 메뉴 끝 항목(`a.tk-win1`)이다. 둘 다 셸 없는 대화 면
(`/issues/<id>/talk?chrome=0`)을 이름 붙은 창(`wd-talk-<id>`)으로 연다. 이미 새 창(셸 없는 화면)이면 둘 다 없다.
크기를 준 따로 창으로 띄우는 일은 `web/sessionchat.js` 의 `newWin` 이다(라이브 측정은 리포트 증거).
"""
import re

import pytest

import talkview
import tracker
import ui


@pytest.fixture
def made(monkeypatch):
    import commits
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "새 창 시험 이슈", size="S")
    conn.commit()
    conn.close()
    return iid


def _render(iid):
    code, h = talkview.render_page("tok", iid, agents={}, registry=None)
    assert code == 200
    return h


def _head(h):
    return h[h.index('<header class="hd">'):h.index("</header>")]


def test_head_has_button_and_menu_item(made):
    head = _head(_render(made))
    a = re.findall(r'<a [^>]*class="btn ghost tk-win"[^>]*>', head)
    assert len(a) == 1
    assert f'href="/issues/{made}/talk?chrome=0"' in a[0] and f'target="wd-talk-{made}"' in a[0]
    assert 'data-act="newwin"' in a[0] and f'aria-label="{talkview.WIN_LABEL}"' in a[0]
    assert head.index("tk-tl") < head.index("tk-win\"") < head.index("tk-views")
    menu = head[head.index('class="tk-thm"'):]
    item = re.findall(r'<a [^>]*class="btn ghost tk-win1"[^>]*>', menu)
    assert len(item) == 1 and 'role="menuitem"' in item[0] and 'data-act="newwin"' in item[0]
    assert ui.icon("open_in_new") in head                       # 아이콘 그물이 소스에서 이름을 찾는다


def test_new_window_page_has_neither(made):
    ui.set_chrome(False)
    try:
        h = _render(made)
    finally:
        ui.set_chrome(True)
    assert '<body class="nochrome"' in h                       # 뒤에 신선도 속성(data-fresh-*, 이슈 #20004)이 붙는다
    assert 'class="btn ghost tk-win' not in h
    assert 'data-act="newwin"' not in h
    assert 'id="sessionchat"' in h and "sc-form" in h          # 대화 면 그 자체는 그대로 선다


def test_session_view_carries_over():
    assert talkview.win_href(7, "ab12cd34") == "/issues/7/talk?chrome=0&session=ab12cd34"
    assert talkview.win_href(7) == "/issues/7/talk?chrome=0"


def test_js_opens_sized_named_window():
    js = ui.SESSIONCHAT_JS
    assert "act === 'newwin'" in js and "function newWin(e, a)" in js
    assert "'popup,width=560,height=860'" in js
    assert "e.preventDefault()" in js[js.index("function newWin"):js.index("function newWin") + 900]


def test_css_narrow_swaps_button_for_menu_item():
    css = ui.TALK_CSS
    assert "#sessionchat.talk .tk-thm .tk-win1,#sessionchat.talk .tk-thm .tk-winsep{display:none}" in css
    narrow = css[css.index("#sessionchat.talk .tk-win{display:none}") - 80:]
    assert "@media (max-width:1023px),(max-width:1179px) and (pointer:coarse)" in narrow[:120]
    assert "#sessionchat.talk .tk-thm .tk-win1{display:flex}" in narrow[:300]
