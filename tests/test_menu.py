"""이슈 #140 — 좌상단 메뉴 드로어 · 이슈 #143 — 빠른 액션 FAB(스피드 다이얼).

드로어의 계약은 '전 화면 수록'이다 — NAV·SUBNAV 에 실린 경로가 하나라도
빠지면 "드로어만 보면 된다"는 약속이 깨진다. 그래서 목록을 하드코딩하지
않고 NAV·SUBNAV 를 순회해 전수 대조한다.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui
from helpers import inline_assets, module_sources, web_js_files


def _drawer_hrefs(html):
    return re.findall(r'class="ditem[^"]*" href="([^"]+)"', html)


def test_drawer_covers_every_nav_and_subnav_path():
    hrefs = set(_drawer_hrefs(ui.drawer("/")))
    for path, _label, _icon in ui.NAV:
        assert path in hrefs, path
    for items in ui.SUBNAV.values():
        for path, _label, _ic in items:
            assert path in hrefs, path


def test_drawer_includes_merge_queue():
    """드로어의 "전 화면" 계약 — /merge 가 실려야 한다.

    판 1(#130 2항)이 /merge 를 SUBNAV 로 올린 뒤엔 이 항목이 DRAWER_EXTRA 가
    아니라 SUBNAV 에서 온다(중복은 dedupe 가 접는다). 라벨이 두 곳에서 갈리면
    이 단언이 먼저 깨진다 — 그래서 둘 다 화면 제목과 같은 "머지 큐" 다."""
    html = ui.drawer("/")
    assert 'href="/merge"' in html
    assert "머지 큐" in html


def test_field_cell_follows_issues():
    """서브탭 「기술지원」(`/field`, 이슈 #20243 판단 5)은 「이슈」와 「대화」(이슈 #20544 판단 2) 뒤다 — 단축키 공장 글자는 없다(소문자·숫자가 다 찼다).
    기술지원 화면은 그 칸을 켠다."""
    import fieldstart
    assert [p for p, _l, _i in ui.SUBNAV["/issues"]][:3] == ["/issues", "/talk", "/field"]
    assert ui.SUBNAV["/issues"][2] == ("/field", "기술지원", "support_agent")
    assert ui.HOTKEY_DEFAULTS["/field"] == "" and ui.GROUP["/field"] == "/issues"
    assert 'href="/field" aria-current' in ui.subnav("/field")
    src = open(fieldstart.__file__, encoding="utf-8").read()
    assert 'active="/issues"' not in src and src.count('active="/field"') == 3


def test_drawer_includes_search():
    assert 'href="/search"' in ui.drawer("/")


def test_drawer_no_duplicate_paths():
    hrefs = _drawer_hrefs(ui.drawer("/"))
    assert len(hrefs) == len(set(hrefs)), hrefs


def test_drawer_extra_duplicate_of_subnav_is_dropped(monkeypatch):
    """DRAWER_EXTRA 가 SUBNAV 에 이미 있는 경로를 들어도 드로어·`/keys`·홈 타일
    셋 다 한 번만 선다 — `drawer_items()` 의 `x[0] not in seen` 이 그 자리다.

    **픽스처가 DRAWER_EXTRA 쪽을 겹치게 만든다.** 이 자리의 옛 테스트는 SUBNAV 만
    바꿔(/merge 를 뺐다 다시 넣었다) 재는 것이 dedupe 가 아니었다 — `x[0] not in
    seen` 을 지워도 초록이었다(#748 실측). 실제 DRAWER_EXTRA 는 `/dev` 를 걷은 뒤
    비어 있으므로 실제 값으로는 이 계약을 잴 수 없다."""
    import console
    import hotkeys
    monkeypatch.setattr(ui, "DRAWER_EXTRA",
                        {"/issues": (("/merge", "머지 큐 겹침", "account_tree"),)})
    html = ui.drawer("/")
    assert _drawer_hrefs(html).count("/merge") == 1
    assert "머지 큐 겹침" not in html
    assert [p for p, _l, _g in hotkeys.screens()].count("/merge") == 1
    assert console.screen_tiles().count('href="/merge"') == 1


def test_drawer_extra_on_subnavless_group_not_dropped(monkeypatch):
    """서브탭 없는 그룹에 붙은 DRAWER_EXTRA 가 무증상 탈락하면 안 된다(리뷰
    I-2) — 그룹 대표 링크도 함께 절 안에 서야 한다. 그런 코어 그룹이던 「지금」(`/`)이 메뉴에서 빠져(#20145 판 2)
    가짜 그룹 하나를 NAV 에 넣고 잰다."""
    monkeypatch.setattr(ui, "NAV", ui.NAV + (("/zz", "지지", "inbox"),))
    extra = dict(ui.DRAWER_EXTRA)
    extra["/zz"] = (("/x", "엑스", "label"),)
    monkeypatch.setattr(ui, "DRAWER_EXTRA", extra)
    hrefs = _drawer_hrefs(ui.drawer("/zz"))
    assert "/x" in hrefs
    assert "/zz" in hrefs


def test_drawer_extra_item_reaches_drawer_keys_and_tiles(monkeypatch):
    """드로어 전용 화면은 드로어·`/keys` 등재표·홈 화면 타일 셋에 함께 선다 — 셋이
    `ui.drawer_items()` 하나를 돈다(이슈 #412 M4). 서브탭 있는 그룹이면 그 그룹의
    서브탭 뒤에 붙는다.

    실제 DRAWER_EXTRA 는 `/dev` 를 걷은 뒤(#748) 비어 있어, 실제 값을 도는 단언은
    이 계약을 못 잰다. 그래서 픽스처로 잰다 — 셋 중 하나가 SUBNAV 만 돌도록
    바뀌면 여기서 빨개진다."""
    import console
    import hotkeys
    monkeypatch.setattr(ui, "DRAWER_EXTRA",
                        {"/issues": (("/x-extra", "엑스트라", "label"),)})
    hrefs = _drawer_hrefs(ui.drawer("/"))
    assert "/x-extra" in hrefs
    last_sub = ui.SUBNAV["/issues"][-1][0]
    assert last_sub in hrefs
    assert hrefs.index("/x-extra") == hrefs.index(last_sub) + 1
    assert ("/x-extra", "엑스트라", "업무") in hotkeys.screens()
    assert 'href="/x-extra"' in console.screen_tiles()


def test_drawer_marks_current_path():
    # 그룹 하위 항목은 `sub` 클래스(이슈 #189 2항 — 레벨 구분)를 함께 단다.
    html = ui.drawer("/plan")
    assert 'class="ditem sub on" href="/plan"' in html
    assert 'on" href="/issues"' not in html


def test_drawer_ext_links():
    """외부 바로가기(이슈 #189 9항) — 드로어 말미에 새 탭 링크로 선다."""
    html = ui.drawer("/")
    for _id, _label, url in ui.EXT_LINKS:
        assert f'href="{url}" target="_blank"' in html


def test_drawer_group_order_follows_nav():
    """드로어 그룹 순서 = 하단 탭 순서(ESQD-141 — 두 목록의 순서가 갈리면
    손가락 기억이 어긋난다)."""
    html = ui.drawer("/")
    pos = [html.index(f'href="{p}"') for p, _l, _i in ui.NAV]
    assert pos == sorted(pos)


def test_page_checkbox_precedes_scrim_and_drawer():
    """`~` 는 뒤따르는 형제만 잡는다 — 체크박스가 scrim·drawer 앞이어야
    CSS 토글이 동작한다(순서가 무너지면 메뉴가 조용히 안 열린다)."""
    html = ui.page("x", "<p>x</p>", active="/")
    assert (html.index('id="mtog"')
            < html.index('class="scrim"')
            < html.index('class="drawer"'))


def test_page_has_menu_button_wired_to_checkbox():
    html = ui.page("x", "<p>x</p>", active="/")
    assert 'class="topmenu" for="mtog"' in html
    # 닫는 길 둘: 스크림 탭 + 드로어 머리의 닫기 — 둘 다 label[for=mtog]
    assert html.count('for="mtog"') >= 3


def test_page_keeps_bottom_nav():
    """하단 5탭은 유지가 기본(이슈 #140 판정 — 제거는 눈 확인 라운드에서)."""
    html = ui.page("x", "<p>x</p>", active="/")
    assert "<nav>" in html


def test_page_has_fab_speed_dial():
    """이슈 #143 — FAB 토글·본체·액션·JS 가 전 화면 셸에 실린다."""
    html = ui.page("x", "<p>x</p>", active="/")
    assert 'id="fabtog"' in html
    assert 'class="fabmain"' in html
    assert 'class="fabacts"' in html
    assert ui.FAB_JS in inline_assets(html)


def test_fab_checkbox_precedes_dial():
    """`~` 는 뒤따르는 형제만 잡는다 — fabtog 가 스크림·다이얼보다 앞이어야
    체크박스 토글이 동작한다(무너지면 다이얼이 조용히 안 열린다)."""
    html = ui.page("x", "<p>x</p>", active="/")
    assert (html.index('id="fabtog"')
            < html.index('class="fabscrim"')
            < html.index('<div class="fab" '))


def test_fab_dial_sits_right_after_the_toggles_in_tab_order():
    """이슈 #953 — DOM 순서가 곧 Tab 순서다. 다이얼이 본문·하단 탭 뒤(문서 맨 끝)에 있으면 Space 로
    열어도 항목까지 Tab 을 문서 길이만큼 눌러야 한다(실측 /issues 156회). 토글 바로 뒤, 서랍·머리·
    본문보다 앞이어야 다이얼을 연 뒤 Tab 한 번에 첫 항목이다."""
    html = ui.page("x", "<p>본문</p>", active="/")
    dial = html.index('<div class="fab" ')
    assert html.index('id="fabtog"') < dial
    assert dial < html.index('<aside class="drawer">') < html.index('<div class="top"')
    assert dial < html.index("<p>본문</p>") < html.index("<nav>")
    # 토글과 다이얼 사이에 Tab 이 서는 것이 끼면 안 된다(스크림은 label 이라 Tab 에 안 선다)
    between = html[html.index('id="fabtog"'):dial]
    assert not re.search(r"<(a|button|select|textarea)\b|<input\b(?![^>]*id=\"fabtog\")", between)


def test_fab_checkbox_is_fixed_in_viewport():
    """fabtog 는 position:fixed 여야 한다(눈 확인 라운드 실측, 2026-08-21) —
    label 탭이 체크박스에 포커스를 주면 브라우저가 그 위치로 스크롤하는데,
    absolute 로 문서 맨 위에 있으면 FAB 탭이 곧 의도치 않은 "맨위로"가 된다.
    Playwright 재현: 탭 직후 scrollY 900→0, activeElement=fabtog."""
    assert re.search(r"\.fabtog\{position:fixed", ui.CSS)


def test_fab_totop_merged_no_standalone_button():
    """맨위로는 FAB 액션으로 통합(#143 사용자 확정) — 단독 버튼은 없어야 한다.
    JS 없는 기반은 href="#" 네이티브 점프다."""
    html = ui.page("x", "<p>x</p>", active="/")
    assert 'class="totop"' not in html
    assert re.search(r'<a class="fabact fabtop" href="#">', html)
    assert "vertical_align_top" in html


def test_fab_quick_action_links():
    """빠른 액션은 링크라 JS 없이도 동작한다 — 새 이슈(빠른등록 폼이 상단인
    /issues)·인박스에 던지기(/inbox).

    **옛 두 번째 칸은 `/claude-run`("세션 발사")이었다** — 이슈 #354 가 그
    경로를 `/inbox` 로 302 시키면서, 전 화면에 뜨는 버튼이 발사 폼도 없는
    조각 목록에 사람을 떨궜다(코드리뷰 라운드 2, Important-2). 목적지도
    라벨도 진짜 행선지로 고쳤다 — 리다이렉트를 안 태우는 것은 `/pending`
    이 세운 관례다. 발사는 이슈·조각 **상세**에서 해 고정 주소가 없다."""
    html = ui.page("x", "<p>x</p>", active="/")
    acts = re.search(r'<div class="fabacts">(.*?)<label class="fabmain"', html, re.S).group(1)
    assert 'href="/issues#new" data-wd-new' in acts      # 새 이슈 판(#2344 판 3) — 이슈 화면 위에 판이 선다
    assert 'href="/inbox"' in acts
    assert "인박스에 던지기" in acts
    # 새 대화(이슈 #20544 판단 3) — 새 이슈 바로 옆이고, 링크라 JS 없이도 /talk 로 간다(`#new` 가 글 칸에 커서를 둔다)
    assert re.search(r'data-wd-new>[^<]*<span class="msr"[^>]*>note_add</span><span class="fabn">새 이슈</span></a>'
                     r'<a class="fabact" href="/talk#new" data-newtalk><span class="msr"[^>]*>add_comment</span><span class="fabn">새 대화</span></a>', acts)
    assert 'data-ss-open=".topsend"' in acts             # 화면 보내기는 이 화면을 찍는 일이라 주소가 없다(#20110)
    assert '/claude-run' not in html, "전 화면 FAB 가 접힌 화면을 가리킨다"


# ── 코드리뷰 라운드 2(2026-09-05) — Important-2: 접힌 화면으로 나가는 링크 ──


def test_no_screen_links_to_a_folded_path():
    """`console.ABSORBED` 의 **키**(302 로 접힌 옛 주소)를 가리키는 `href` 가
    한 줄이라도 있으면 RED.

    이슈 #354 가 여섯 화면을 접으면서 그 화면들을 가리키던 링크는 그대로
    남았다 — 누르면 302 를 타고 **약속과 다른 화면**에 떨어진다. 리뷰가 센
    실제 잔존은 7개였고 최악은 전 화면에 뜨는 FAB 「세션 발사」였다
    (`/claude-run` → `/inbox`: 발사 폼이 없는 조각 목록). 한 건씩 고치는 것만
    으론 다음 것을 못 막아 그물로 고정한다.

    **면제는 없다.** 접힌 주소로 보내야 하는 링크가 있다면 그건 링크가 아니라
    그 화면을 되살려야 한다는 신호다 — 리다이렉트를 안 태우고 진짜 행선지로
    직행하는 것이 `/pending` 이 세운 이 저장소의 관례다."""
    import console
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    files = [(os.path.relpath(p, root).replace(os.sep, "/"), p)
             for p in module_sources()]
    # web/*.js(이슈 #735) — ui.py 에서 옮긴 셸 스크립트도 링크를 만든다.
    files += [("web/" + p.name, str(p)) for p in web_js_files()]
    bad = []
    for fn, path in files:
        lines = open(path, encoding="utf-8").read().split("\n")
        for i, ln in enumerate(lines, 1):
            for m in re.finditer(r'href="(/[A-Za-z0-9_./-]*)"', ln):
                if m.group(1) in console.ABSORBED:
                    bad.append(f"{fn}:{i} → {m.group(1)}"
                               f" (302 → {console.ABSORBED[m.group(1)]})")
    assert not bad, "접힌 화면으로 나가는 링크:\n  " + "\n  ".join(bad)
