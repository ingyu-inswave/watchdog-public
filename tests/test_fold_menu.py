"""접힌 메뉴 자산과 개인 메뉴의 바탕(이슈 #1346 설계 5.3·#1647) — 팀 모드 메뉴 시험에서 개인 몫만 남겼다(이슈 #2294).

접힌 메뉴 자산(`ui.TEAM_*`, `web/sheet.js`, `web/searchwin.js`)은 개인 내 메뉴(`html.mine`)가 쓰므로 그 계약을 그대로 잰다.
개인 화면 글자는 `test_personal_menu_golden.py` 가 잰다. 다른 시험이 `_drawer_children`·`_selectors` 를 가져다 쓴다.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import config  # noqa: E402
import ui  # noqa: E402


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    yield


def _drawer_children(html):
    """`aside.drawer` 의 직계 자식 여는 태그들(머리 `.dhead` 안은 뺀다)."""
    body = html.split('<aside class="drawer">', 1)[1].rsplit("</aside>", 1)[0]
    body = body.split("</label></div>", 1)[1]          # 머리(.dhead) 끝
    return body


def _selectors(css):                       # 괄호 밖 쉼표로만 가른다 — :is(a,b) 는 한 선택자다
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out = []
    for m in re.finditer(r"([^{}]+)\{", css):
        s = m.group(1).strip()
        if s.startswith("@"):
            continue
        depth, cur = 0, ""
        for ch in s:
            depth += (ch == "(") - (ch == ")")
            if ch == "," and depth == 0:
                out.append(cur.strip()); cur = ""
            else:
                cur += ch
        out.append(cur.strip())
    return out


def test_personal_first_tier_is_empty(personal):
    assert ui.first_tier() == ()


def test_personal_app_shortcuts_unchanged(personal):
    assert [s["url"] for s in ui.manifest("")["shortcuts"]] == ["/secretary", "/issues", "/docs", "/inbox"]   # 조수가 첫 칸(#20111)


def test_no_team_marker_in_personal_html(personal):
    html = ui.page("이슈", "<p>b</p>", active="/issues")
    assert html.startswith('<!doctype html><html lang="ko" data-theme=')
    for u in (ui.TEAM_CSS_URL, ui.TEAM_BOOT_URL, ui.TEAM_MENU_JS_URL):
        assert u not in html
    assert "도구 모두" not in html and "dme" not in html


def test_team_assets_rules_all_under_team_marker():
    """팀 CSS 의 모든 선택자는 `html.team` 으로 시작한다(스펙 5.2 측정 2 의 정신 — 이 파일이 어디 실려도 개인 화면에 안 닿는다)."""
    sels = _selectors(ui.TEAM_CSS)  # 설계 #1647 8절 「일부러 고치는 시험」
    heads = (":is(html.team,html.mine)", "html.mine")  # 설계 #1647 8절 「일부러 고치는 시험」
    assert sels and all(x.startswith(heads) for x in sels), [x for x in sels if not x.startswith(heads)]  # 설계 #1647 8절 「일부러 고치는 시험」
    assert "if(!H.classList.contains('team')&&!H.classList.contains('mine'))return;" in ui.TEAM_MENU_JS  # 설계 #1647 8절 「일부러 고치는 시험」
    assert "contains('mine')" in ui.TEAM_BOOT_JS and "wd.navtools" in ui.TEAM_BOOT_JS  # 설계 #1647 8절 「일부러 고치는 시험」


def test_palette_js_team_empty_input():
    """팀 모드 빈 입력의 화면 묶음은 첫 단계 넷 + 새 이슈다(결정 7). 팔레트 창은 #1409 에서 검색 창의 「동작」이 됐다 —
    같은 규칙이 창(`web/searchwin.js` `screenRows`)에 있다. 첫 단계 표시(`first`)는 서버가 0층 화면 목록에 싣는다."""
    import os
    with open(os.path.join(os.path.dirname(ui.__file__), "web", "searchwin.js"), encoding="utf-8") as f:
        js = f.read()
    assert "var cl = document.documentElement.classList, team = cl.contains('team') || cl.contains('mine'), out = [];" in js  # 설계 #1647 8절 「일부러 고치는 시험」
    assert "if (empty && team && !s.first) return;" in js
    assert "key: 'a:#new', title: '새 이슈'" in js


def test_sheet_team_branch_contract():
    js = ui.SHEET_JS
    assert "var MINE = document.documentElement.classList.contains('mine');" in js  # 설계 #1647 8절 「일부러 고치는 시험」
    assert "var TEAM = document.documentElement.classList.contains('team') || MINE;" in js  # 설계 #1647 8절 「일부러 고치는 시험」
    # 시트를 여는 세 길 — 「메뉴」 칸, 띠 위로 쓸기(sdStart open), 칸 길게 누르기
    assert "if (t.closest('body > nav .nmenu') && openMenu())" in js
    assert "var html = TEAM ? menuHtml() : (g ? groupHtml(g) : allHtml());" in js
    assert "if (TEAM) { openMenu(href || ''); return; }" in js      # 길게 누른 칸 주소를 싣는다(이슈 #20485 판단 28)
    assert "e.target.closest(TEAM ? 'body > nav a[href],body > nav .nmenu' : 'body > nav a[href]')" in js
    # 켜진 첫 단계 칸 다시 누르기는 가로채지 않는다 — 팀 갈래가 openHere 보다 먼저 돌아간다
    i_team = js.index("if (TEAM) {\n      /* 팀: 켜진 첫 단계 칸을 다시 누르면")
    assert i_team < js.index("if (openHere()) { e.preventDefault(); haptic(8); }")
    # 빠른 이동 거르기 — 고정 칸(data-quick, 첫 단계 제외)과 최근 칩(seen)
    assert "if (FIRST[href]) return;" in js and "if (el.hasAttribute('data-quick')) LOOSE.push(rec);" in js
    assert "if (TEAM) for (var fp in FIRST) seen[fp] = 1;" in js
    # 팀 시트 「빠른 이동」 머리에는 아이콘이 없다(결정 51), 묶음 머리도 글자만
    assert "'<div class=\"ssect\">빠른 이동</div>'" in js
    assert "'<div class=\"ssect\">' + esc(g.label) + '</div>'" in js


def test_sheet_personal_branches_unchanged():
    """개인 갈래의 손맛 값과 문장은 그대로다(결정 12 — 손맛 값 문턱 6px · 닫기 26~64px). 하단 탭 길게 누르기는 이슈 #20186 에서
    430ms → 모든 자리 한 값 `esqFeel.K.hold`(500ms)이고, 누르는 동안 `esqFeel.hold(` 진행이 찬다(발동은 지금 타이머)."""
    js = ui.SHEET_JS
    assert "}, esqFeel.K.hold), H: esqFeel.hold(a) };" in js
    assert "430" not in js
    assert "Math.max(26, Math.min(64, room * 0.45))" in js
    assert "if (Math.abs(dx) < 6 && Math.abs(dy) < 6) return;" in js
    assert "if (openHere()) { e.preventDefault(); haptic(8); }" in js


def test_tools_fold_needs_boot_so_no_script_leaves_rail_open():
    """「도구 모두」 접기는 부트가 html.tjs 를 붙인 뒤에만 — 스크립트가 없으면 단추를 숨기고 레일은 펼친 채다."""
    assert "add('tjs')" in ui.TEAM_BOOT_JS
    assert ":is(html.team,html.mine).tjs:not(.navtools) aside.drawer>.tfold:not(.on){display:none}" in ui.TEAM_CSS  # 설계 #1647 8절 「일부러 고치는 시험」
    assert ":is(html.team,html.mine):not(.tjs) .dtools{display:none}" in ui.TEAM_CSS  # 설계 #1647 8절 「일부러 고치는 시험」
    assert ":is(html.team,html.mine):not(.navtools) aside.drawer>.tfold" not in ui.TEAM_CSS  # 설계 #1647 8절 「일부러 고치는 시험」
