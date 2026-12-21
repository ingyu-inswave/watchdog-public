"""고치기 화면 서버 HTML(이슈 #1647 설계 6.6) — 두 목록·꺼진 행·세 상태·토스트·접두. JS 동작은 test_mymenu_js.py·라이브 하네스.

시험은 DOM 계약(뿌리·행·목록·단추의 클래스와 data-* 칸 — Task 4 JS 와 라이브 하네스가 읽는 것)과 문구만 잰다. 속성 차례·
그 밖의 짜임은 못 박지 않는다(판 3 사전 점검 F7)."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import config  # noqa: E402
import menu_days  # noqa: E402
import mymenu  # noqa: E402
import mymenu_page  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402

OFF = "/zz-off"
ST_OK = {"state": "ok", "days": {"/docs": 30, "/issues": 29, OFF: 4}, "lo": "2026-10-29", "hi": "2026-11-27",
         "at": "2026-11-28 09:32", "err": None}
ROW = r'<li class="mm-row[^"]*" data-p="([^"]+)"'


@pytest.fixture
def page(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "BASE_PATH", "")
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    monkeypatch.setattr(mymenu, "_PREV", None)
    st = dict(ST_OK)
    monkeypatch.setattr(menu_days, "state", lambda log_path, today=None: st)

    def render(mine=(), q=None, **over):
        ui.set_mine(mine)
        st.update(over)
        return mymenu_page.render_page("T", q or {}, str(tmp_path / "ops.log"))
    return render


def _population():
    """고치기 화면 행 — 모집단 전부. 첫 단계로 못 고르는 화면(`ui.NO_FIRST_TIER`)도 「도구 모두 안」에 꺼진 「넣기」로 선다
    (이슈 #20485 판단 54 — 예전에는 후보에서 뺐다)."""
    return [p for _g, _l, _i, items in ui.menu_groups() for p, _lb, _ic in items]


def _mine(html):
    at = html.index('data-list="mine"')
    return html[at:html.index("</ol>", at)]


def _preview(html):
    at = html.index('class="mm-tabpv"')
    return html[at:html.index("</ol>", at)]


def _row(html, path):
    """`path` 화면 행 하나(여는 태그부터 `</li>` 까지) — `data-p` 는 행만 단다."""
    at = html.rindex("<li", 0, html.index(f'data-p="{path}"'))
    return html[at:html.index("</li>", at)]


def _tag(html, needle):
    """`needle` 이 든 여는 태그 하나."""
    at = html.index(needle)
    return html[html.rindex("<", 0, at):html.index(">", at) + 1]


def test_zero_slots_lights_settings_and_lists_every_screen_once(page):
    html = page()
    assert html.startswith('<!doctype html><html lang="ko" data-theme=')                 # 0칸 — 표식 없음
    assert re.search(r'<a class="ditem sub on" href="/settings"', html)              # 판단 55 뒷절·75 — 설정 줄이 켜진다
    rows = re.findall(ROW, html)
    assert sorted(rows) == sorted(_population()) and len(rows) == len(set(rows))
    rest = html[html.index('data-card="rest"'):]
    assert sorted(re.findall(ROW, rest)) == sorted(_population())
    assert "아직 고른 화면이 없다. 메뉴는 기본 모양 그대로다." in html and 'data-saved="[]"' in html


def test_empty_draft_hides_list_parts_and_shows_empty_state(page):
    html = page()
    for needle in ('class="badge mm-badge"', 'class="mm-tabpv"', 'data-list="mine"', 'class="mm-cfoot"'):
        assert " hidden" in _tag(html, needle), needle
    assert " hidden" not in _tag(html, 'class="mm-empty"')
    assert " hidden" not in _tag(html, 'data-when="fresh"') and " hidden" in _tag(html, 'data-when="cleared"')
    html = page(("/issues",))
    assert " hidden" in _tag(html, 'class="mm-empty"') and " hidden" not in _tag(html, 'data-list="mine"')
    assert " hidden" in _tag(html, 'data-when="fresh"') and " hidden" not in _tag(html, 'data-when="cleared"')
    assert ("폰 하단 탭은 업무·기록·챙기기·시스템이 된다." in html)       # 「지금」은 이슈로 합쳤다(#20145 판 2)


def test_empty_draft_hides_mine_column_head(page):
    """빈 상태에서는 「내 메뉴」 머리에 제목만 선다(시안 render.js) — 열 머리도 배지와 함께 숨는다. 「도구 모두 안」 머리는 그대로."""
    def colh(html, card):
        at = html.index(f'data-card="{card}"')
        return _tag(html[at:], 'class="mm-colh"')
    assert " hidden" in colh(page(), "mine") and " hidden" not in colh(page(), "rest")
    assert " hidden" not in colh(page(("/issues",)), "mine")


def test_chosen_rows_in_saved_order_and_off_row_named_by_path(page):
    html = page(("/issues", OFF, "/docs"))
    assert html.startswith('<!doctype html><html lang="ko" class="mine" data-theme=')
    mine = _mine(html)
    # 이슈가 있고 대화·기술지원이 없으면 둘이 이슈 바로 뒤 저절로 행으로 선다(이슈 #20485 판단 63, 대화는 이슈 #20544 판단 2)
    assert re.findall(r'data-p="([^"]+)"', mine) == ["/issues", "/talk", "/field", OFF, "/docs"]
    off_tag = _tag(mine, f'data-p="{OFF}"')
    off = mine[mine.index(f'data-p="{OFF}"'):]
    assert 'class="mm-row off"' in off_tag and "플러그인 꺼짐" in off and f'<span class="mm-lb">{OFF}</span>' in off
    assert "data-i=" not in off_tag and "data-g=" not in off_tag and "data-gl=" not in off_tag
    on_tag = _tag(mine, 'data-p="/issues"')
    assert 'data-g="/issues"' in on_tag and 'data-gl="업무"' in on_tag and 'data-label="이슈"' in on_tag
    assert re.search(r'data-i="\d+"', on_tag) and 'data-days="29"' in on_tag
    rest = html[html.index('data-card="rest"'):]
    assert 'data-p="/issues"' not in rest and 'data-p="/docs"' not in rest
    assert ">2칸 · 꺼짐 1 · 저절로 2<" in html and 'title="꺼진 화면은 칸 수와 폰 하단 탭에서 세지 않는다"' in html  # 이슈 #20485 판단 63 — 이슈 뒤 저절로 선 대화·기술지원
    assert re.search(r'<a class="ditem sub tfold on" href="/settings/menu"[^>]*data-edit="1"', html)   # 판단 55
    pv = _preview(html)
    assert re.findall(r'<li[^>]*data-pv="([^"]+)"', pv) == ["/issues", "/docs"]            # 꺼진 칸은 건너뛴다
    assert "data-p=" not in pv                                                      # data-p 는 행만 — 한 경로 한 요소
    assert all(html.count(f'data-p="{p}"') == 1 for p in ("/issues", OFF, "/docs"))
    assert "이슈" in pv and "문서" in pv and 'class="mm-mn"' in pv and "메뉴" in pv


def test_stored_root_is_dropped_not_an_off_row(page):
    """옛 「지금」(`/`)이 저장값에 남아 있어도 읽을 때 버린다(#20145 판 2) — 다시 켜질 화면이 아니라 「플러그인 꺼짐」 행이 아니다."""
    c = tracker.connect()
    try:
        tracker.setting_set(c, mymenu.KEY, json.dumps(["/", "/merge"]))
        saved = mymenu.load(c)
    finally:
        c.close()
    assert saved == ["/merge"]
    html = page(tuple(saved))
    assert 'data-p="/"' not in html and 'class="mm-row off"' not in html
    assert re.findall(r'data-p="([^"]+)"', _mine(html)) == ["/merge"]


def test_only_off_row(page):
    html = page((OFF,))
    assert html.startswith('<!doctype html><html lang="ko" data-theme=')                 # 서는 칸 0 — 메뉴는 0칸
    assert ">0칸 · 꺼짐 1<" in html and f'data-p="{OFF}"' in html
    pv = _preview(html)
    assert re.findall(r'<li[^>]*data-pv="([^"]+)"', pv) == [] and 'class="mm-mn"' in pv
    assert " hidden" in _tag(html, 'class="mm-empty"')                                # 초안은 비지 않았다


def test_rest_groups_use_bundle_names_in_menu_order(page):
    html = page(("/issues",))
    heads = re.findall(r'<ul class="mm-list" data-group="[^"]*" data-gl="[^"]*" aria-label="([^"]+)"', html.split("<template")[0])
    assert heads == [f"{glabel} 묶음" for _g, glabel, _i, _items in ui.menu_groups()]
    for gpath, glabel, _i, _items in ui.menu_groups():
        assert f'aria-label="{glabel} 묶음"' in _tag(html, f'data-group="{gpath}"')


def test_emptied_group_keeps_head_and_hidden_list(page):
    """행이 다 빠진 묶음도 머리와 빈 `ul` 을 그린다 — JS 가 행을 돌려놓을 자리. 머리는 서고(이슈 #20514 판단 45) 목록만 숨는다."""
    gpath, _gl, _gi, items = min(ui.menu_groups(), key=lambda g: len(g[3]))
    html = page(tuple(p for p, _lb, _ic in items))
    ul = _tag(html, f'data-group="{gpath}"')
    assert " hidden" in ul
    at = html.index(ul)
    assert html[at + len(ul):].startswith("</ul>")
    box = html[html.rindex('<div class="mm-grp"', 0, at):at]
    assert 'class="mm-ghead"' in box and " hidden>" not in _tag(box, 'class="mm-ghead"')


def test_cut_line_after_fourth_standing(page):
    html = page(("/docs", OFF, "/issues", "/decisions", "/infra", "/merge"))
    seq = re.findall(r'data-p="([^"]+)"|(mm-cut)', _mine(html))
    # 이슈 #20485 판단 58·63 — 이슈 뒤에 저절로 선 기술지원은 하단 탭 칸이 아니라 메뉴 시트 바닥 칸이다. 첫 점선은 하단 탭 넷째 행
    # 바로 뒤이고, 점선 글이 시트 바닥 넷의 이름(저절로 행 포함)을 말한다
    assert [a or b for a, b in seq] == ["/docs", OFF, "/issues", "/talk", "/field", "/decisions", "/infra", "mm-cut", "/merge"]
    assert mymenu_page.CUT + "대화·기술지원·머지 큐" in _mine(html)
    # 이슈가 넷째면 저절로 행은 점선 아래(시트 바닥 칸)다
    seq = re.findall(r'data-p="([^"]+)"|(mm-cut)', _mine(page(("/docs", "/decisions", "/infra", "/issues", "/merge"))))
    assert [a or b for a, b in seq] == ["/docs", "/decisions", "/infra", "/issues", "mm-cut", "/talk", "/field", "/merge"]
    # 서는 칸 넷에 저절로 행 둘 — 저절로 행이 시트 바닥 칸이라 점선이 선다
    html = _mine(page(("/docs", OFF, "/issues", "/decisions", "/infra")))
    seq = re.findall(r'data-p="([^"]+)"|(mm-cut)', html)
    assert [a or b for a, b in seq] == ["/docs", OFF, "/issues", "/talk", "/field", "/decisions", "/infra", "mm-cut"]
    assert mymenu_page.CUT + "대화·기술지원<" in html
    assert "mm-cut" not in _mine(page(("/docs", OFF, "/decisions", "/infra", "/merge")))  # 저절로 행 없이 서는 칸 넷이면 점선 없음


@pytest.mark.parametrize("state,note,cell", [
    ("ok", None, re.compile(r'<span class="mm-days">29일</span>')),
    ("counting", "30일 연 날을 세는 중이다 — 고르기와 저장은 된다",
     re.compile(r'<span class="mm-days lo"[^>]*>—<span class="srlive">세는 중</span></span>')),
    ("failed", "30일 연 날을 세지 못했다 — 숫자 없이도 고르기와 저장은 된다",
     re.compile(r'<span class="mm-days lo"[^>]*>—<span class="srlive">못 셌다</span></span>')),
])
def test_day_states(page, state, note, cell):
    over = {} if state == "ok" else {"state": state, "days": {}, "at": None}
    html = page(("/issues",), **over)
    assert f'data-state="{state}"' in html
    assert cell.search(_row(html, "/issues"))                                       # 숫자 칸 마크업(사전 점검 F16)
    assert "연 날: 2026-10-29~11-27(30일) 가운데 그 화면을 연 날 수" in html
    assert ("· 2026-11-28 09:32 셈" in html) == (state == "ok")
    assert ('class="mm-note' in html) == (note is not None)
    if note:
        assert note in html


def test_zero_days_is_dim(page):
    html = page(("/issues", "/decisions"))
    row = _row(html, "/decisions")
    assert '<span class="mm-days lo">0일</span>' in row and 'data-days="0"' in row[:row.index(">")]


def test_period_crossing_a_year(page):
    html = page(lo="2026-12-06", hi="2027-01-04")
    assert "연 날: 2026-12-06~2027-01-04(30일)" in html


def test_root_contract(page):
    html = page(("/issues",))
    root = _tag(html, '<section class="mm"')
    assert f'data-sug-min="{mymenu_page.SUGGEST_MIN}"' in root and mymenu_page.SUGGEST_MIN == 23
    assert 'data-saved="[&quot;/issues&quot;]"' in root and 'data-state="ok"' in root
    assert "data-nav" not in root                                                   # 읽는 쪽이 없다(사전 점검 F7)


def test_saved_toast_needs_prev(page, monkeypatch):
    toast = '<div class="toast mm-toast"'                                         # CSS 에도 클래스 글자가 있다(F1)
    undo = '<button type="button" data-act="undo"'
    assert toast not in page(("/issues",), q={"saved": ["1"]})                       # 다시 띄운 콘솔 — 직전 값이 없다
    assert toast not in page(("/issues",))
    monkeypatch.setattr(mymenu, "_PREV", [OFF])
    html = page(("/issues",), q={"saved": ["1"]})
    assert toast in html and "내 메뉴를 저장했다" in html and undo in html
    assert json.loads(re.search(r'data-prev="([^"]+)"', html).group(1).replace("&quot;", '"')) == [OFF]
    html = page(("/issues",), q={"saved": ["undo"]})
    assert toast in html and "되돌렸다 — 저장 전 메뉴" in html and undo not in html
    assert 'data-ms="4000"' in _tag(html, toast)


def test_base_path_prefixes_addresses(page, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    html = page(("/issues",))
    assert 'action="/wd/settings/menu/save"' in html and 'data-days-url="/wd/settings/menu/days"' in html
    assert re.search(r'<div class="crumbs"><a href="/wd/settings">설정</a></div>', html)


def test_save_bar_and_noscript(page):
    html = page(("/issues",))
    save = re.search(r'<button[^>]*data-act="save"[^>]*>저장</button>', html).group(0)
    assert 'type="submit"' in save and 'class="btn sm"' in save and " disabled" in save
    form = _tag(html, 'class="mm-save"')
    assert 'method="post"' in form and 'action="/settings/menu/save"' in form
    assert ui.hidden("token", "T") in html
    assert " hidden" in _tag(html, 'data-act="revert"') and " hidden" in _tag(html, 'class="mm-err"')
    assert 'aria-live="polite"' in _tag(html, 'class="mm-stat"') and "저장한 그대로" in html
    assert "이 화면은 JavaScript 가 있어야 고칠 수 있다 — 메뉴는 저장한 그대로 선다." in html
    assert "data-reorder" not in html and f"<style>{ui.MYMENU_CSS}</style>" in html


def test_scripts_rowmenu_then_mymenu(page):
    html = page(("/issues",))
    assert html.index(f"<script>{ui.ROWMENU_JS}</script>") < html.index(f"<script>{ui.MYMENU_JS}</script>")


def test_hotkey_letters_and_menu_items(page):
    html = page(("/issues",))
    row = _row(html, "/issues")
    assert f'<kbd class="mm-hk">g {ui.hotkeys()["/issues"]}</kbd>' in row
    assert ui.MOVE_ITEMS in row and 'aria-label="이슈 옮기기"' in row and 'aria-label="이슈 내 메뉴에서 빼기"' in row
    assert 'aria-label="이슈 내 메뉴에 넣기"' in row and 'data-act="out"' in row and 'data-act="in"' in row


def test_hotkeys_off_leaves_empty_letter_cell(page, monkeypatch):
    monkeypatch.setattr(ui, "_HK", {"map": dict(ui.hotkeys()), "on": False})
    row = _row(page(("/issues",)), "/issues")
    assert '<kbd class="mm-hk"></kbd>' in row


def test_css_contract():
    css = ui.MYMENU_CSS
    sels = [m.group(1) for m in re.finditer(r"([^{}]+)\{[^{}]*touch-action:\s*none", css)]
    assert sels and all(".mm-hdl" in s for s in sels)                               # touch-action:none 은 손잡이만
    assert "(pointer:coarse)" in css and "(max-width:599px)" in css
    assert "text-overflow" not in css                                               # 줄임표 없음(판단 72)
    assert "prefers-reduced-motion" in css
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", re.sub(r"/\*.*?\*/", "", css, flags=re.S))  # 색은 셸 토큰만


def test_sessions_is_not_a_candidate_even_if_saved(page):
    """이슈 #2417 판단 3 — `/sessions` 는 「도구 모두」 전용이라 내 메뉴에 못 넣는다. 저장값에 있어도 「내 메뉴」에 안 선다.
    이슈 #20485 판단 54 로 「도구 모두 안」에는 꺼진 「넣기」 행으로 선다(이름·숨기기·끌기는 다른 행과 같다)."""
    assert any(p == "/sessions" for p, *_ in ui.drawer_items("/issues", "이슈"))     # 모집단에는 있다
    html = page(mine=("/docs", "/issues", "/sessions"))
    rest = html[html.index('data-card="rest"'):]
    assert 'data-p="/sessions"' in rest and 'data-nofirst="1"' in _tag(rest, 'data-p="/sessions"')
    assert 'data-p="/sessions"' not in _mine(html)
    assert 'data-p="/issues"' in _mine(html)


def test_rows_and_group_heads_are_key_items(page):
    """이슈 #20591 — 화면 행과 묶음 머리(새 묶음 틀까지)가 글쇠로 걷는 항목이다. 빠지면 `.` 이 아무 일도 안 하는데 ⋯ 익히기 알림은 `.` 을 권한다.
    Enter 가 누를 것은 이름 단추다."""
    html = page(mine=("/docs", "/issues"))
    items = re.findall(r'<li class="mm-row[^>]*>|<div class="mm-ghead[^>]*>', html)
    assert any("mm-ghead" in t and "{k}" in t for t in items) and any("mm-row" in t for t in items)
    assert [t for t in items if " data-nav-item" not in t] == []
    names = re.findall(r'<button type="button" class="mm-lb"[^>]*>', html)
    assert names and [t for t in names if " data-nav-main" not in t] == []


def test_menu_key_skips_what_is_not_drawn():
    """`.` 은 안 그린 ⋯ 를 열지 않고(숨긴 화면 행 — 열린 채 남으면 방향키가 멈춘다) 메뉴의 보이는 첫 항목에 초점을 준다."""
    fn = ui.KEYS_JS[ui.KEYS_JS.index("function menu()"):]
    fn = fn[:fn.index("\n  }")]
    assert "!d.getClientRects().length" in fn and "firstShown(d," in fn
