"""대화 면 「새 창으로 열기」(이슈 #2399) — 계약 문자열.

넓은 창은 머리 줄 링크 단추(`a.tk-win`), 좁은 창·폰은 대화 면이 연 보기 설정 판 끝 항목(`a.tk-win1`, 머리 줄 틀
`template.tk-thx` 에 두었다가 `web/talkzoom.js` 가 판에 싣는다 — 이슈 #20317)이다. 둘 다 셸 없는 대화 면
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
    tpl = head[head.index('<template class="tk-thx">'):head.index("</template>")]
    item = re.findall(r'<a [^>]*class="btn ghost tk-win1"[^>]*>', tpl)
    assert len(item) == 1 and 'data-act="newwin"' in item[0] and f'target="wd-talk-{made}"' in item[0]
    assert "role=" not in tpl                                   # 메뉴가 아니라 대화 상자(판) 안 링크다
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
    assert "wdPopout.open(a.href, a.target || '_blank', 'narrow')" in js          # 공용 부품(web/popout.js, 이슈 #20297)
    assert "narrow: [560, 860]" in ui.POPOUT_JS.split("var SIZES = {", 1)[1].split("}", 1)[0]   # 'popup,width=560,height=860'
    assert "e.preventDefault()" in js[js.index("function newWin"):js.index("function newWin") + 900]


def test_css_narrow_swaps_button_for_panel_item():
    """판은 뿌리 밖(몸·셸 시트)에 서서 `#sessionchat` 에 가두지 않는다 — 넓은 창은 숨기고 좁은 창·폰만 보인다."""
    css = ui.TALK_CSS
    assert ".vpanel>.tk-win1,.vpanel>.tk-winsep{display:none}" in css
    narrow = css[css.index("#sessionchat.talk .tk-win{display:none}") - 80:]
    assert "@media (max-width:1023px),(max-width:1179px) and (pointer:coarse)" in narrow[:120]
    assert ".vpanel>.tk-win1{display:flex}" in narrow[:300] and ".vpanel>.tk-winsep{display:block}" in narrow[:300]


def test_talk_head_dock_in_new_window(made):
    """따로 창(셸 없는 대화 면)의 머리 줄에 「다시 붙이기」(이슈 #20297 설계 3.3) — `.top` 이 감춰져 대화 면 자기 단추를 둔다."""
    ui.set_chrome(False)
    try:
        head = _head(_render(made))
    finally:
        ui.set_chrome(True)
    b = re.findall(r'<button [^>]*class="btn ghost tk-dock"[^>]*>', head)
    assert len(b) == 1 and "data-dock hidden" in b[0] and 'aria-label="다시 붙이기"' in b[0]     # 보이는 것은 popout.js 몫(폰은 늘 숨는다)
    assert ui.icon("open_in_browser") in head
    assert "tk-dock" not in _head(_render(made))                # 크롬 화면에는 없다
    ui.set_chrome(False)
    ui.set_secwin(True)
    try:
        assert "tk-dock" not in _head(_render(made))            # 조수 창(secwin=1)에도 없다
    finally:
        ui.set_secwin(False)
        ui.set_chrome(True)


def test_css_dock_button_stays_in_narrow():
    css = ui.TALK_CSS
    assert "#sessionchat.talk .tk-dock{" in css
    narrow = css[css.index("#sessionchat.talk .tk-win{display:none}") - 80:]
    assert ".tk-dock{display:none}" not in narrow[:400]
