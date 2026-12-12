import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui


def test_nav_is_at_most_five_tabs():
    """폰 하단 탭바는 5칸이 상한 — 늘리려면 그룹을 다시 짜야 한다. 「지금」(`/`)은 이슈로 합쳐 빠졌다(#20145 판 2)."""
    assert len(ui.NAV) <= 5
    assert [p for p, _, _ in ui.NAV] == ["/issues", "/docs",
                                         "/inbox", "/infra"]


def test_every_subnav_path_has_group():
    """GROUP 에 없는 경로는 어떤 탭도 안 켜져 '어디에 있는지' 표시가 사라진다."""
    for group, items in ui.SUBNAV.items():
        for path, _label, _ic in items:
            assert path in ui.GROUP, path
            assert ui.GROUP[path] == group


def test_every_nav_path_maps_to_itself():
    for path, _label, _icon in ui.NAV:
        assert ui.GROUP.get(path) == path


def test_subnav_first_item_is_group_root():
    """하단 탭을 눌렀을 때 가는 곳(`ui.group_root`)은 그 그룹 서브탭의 첫 칸이다(판 E) —
    플러그인이 맨 앞에 넣은 화면이면 그 화면이다. 하단 탭의 href 도 그것이다."""
    for group, items in ui.SUBNAV.items():
        assert ui.group_root(group) == items[0][0]
        assert f'<a href="{items[0][0]}"' in ui.nav("/")
    assert ui.group_root("/") == "/"            # 서브탭 없는 그룹은 제 경로


def test_menu_item_after_none_goes_first():
    """`after=None` 은 「맨 앞」이다 — 회의록이 그룹 「기록」의 첫 칸으로 서는 길(판 E)."""
    import plugin_registry
    it = plugin_registry.MenuItem("/infra", "/zz-first", "맨앞", "mic", None, "8")
    subnav, keys, todo = ui._menu_plan([it])
    assert subnav["/infra"][0] == ("/zz-first", "맨앞", "mic")
    assert subnav["/infra"][1:] == ui.SUBNAV["/infra"]
    assert keys["/zz-first"] == "8" and todo == [it]


def test_rail_goes_to_docs_when_no_meetings_item(monkeypatch):
    """회의록 항목이 없으면(meetings 를 끈 설치) 하단 탭 「기록」은 `/docs` 로 간다."""
    monkeypatch.setitem(ui.SUBNAV, "/docs", (("/docs", "문서", "description"),))
    assert ui.group_root("/docs") == "/docs"
    html = ui.nav("/docs")
    assert '<a href="/docs" class="on">' in html and 'href="/meetings"' not in html
    # 대조: 회의록 항목이 맨 앞이면 같은 탭이 `/meetings` 로 간다 — href 가 그룹 키 그대로면 여기서 갈린다.
    monkeypatch.setitem(ui.SUBNAV, "/docs", (("/meetings", "회의록", "mic"), ("/docs", "문서", "description")))
    assert '<a href="/meetings" class="on">' in ui.nav("/docs")


def test_subnav_marks_current():
    html = ui.subnav("/docs")
    assert 'href="/docs"' in html
    assert 'href="/meetings"' in html
    assert "chip on" in html


def test_subnav_empty_for_groupless_page(monkeypatch):
    # 옛 「지금」 그룹(`/`)엔 google 이 실리면 오늘이 붙어 서브탭이 섰다(이슈 #1214) — 서브탭 없는 꼴은 그 줄을 빼고 잰다
    monkeypatch.delitem(ui.SUBNAV, "/", raising=False)
    assert ui.subnav("/") == ""


def test_assist_group_has_notifications_tab():
    """알림함은 인박스 그룹의 서브탭이다(이슈 #134·#354) — 비서가 하단탭에서
    내려오며(#354) 알림과 같은 그룹(/inbox)에 그대로 남았다."""
    out = ui.subnav("/assist")
    assert 'href="/notifications"' in out and ">알림<" in out
    # 같은 그룹이면 같은 칸들이 뜨되, 켜지는 칸만 다르다.
    on_page = ui.subnav("/notifications")
    assert 'href="/assist"' in on_page and 'href="/notifications"' in on_page
    assert 'class="chip on" href="/notifications"' in on_page
    assert 'class="chip on" href="/assist"' in out


def test_page_highlights_group_tab_for_subpage():
    """/docs 를 보고 있으면 하단은 '기록' 탭이 켜져야 한다."""
    html = ui.page("문서", "<p>x</p>", active="/docs")
    assert '<a href="/meetings" class="on">' in html


def test_page_shows_subnav_above_body():
    html = ui.page("문서", "<p>MARKER</p>", active="/docs")
    assert html.index("chips") < html.index("MARKER")


def test_page_unknown_active_does_not_crash():
    html = ui.page("x", "<p>x</p>", active="/nowhere")
    assert "<nav>" in html
    # 재는 자리는 **렌더된 크롬**(드로어~하단 탭)이다. 통짜 검색은 못 쓴다 —
    # `SHEET_JS` 가 시트 항목을 켤 때 쓸 `class="on"` 을 소스 문자열로 들고
    # 있어서 어느 화면에서나 매치된다(이슈 #522).
    chrome = html[html.index('<aside class="drawer">'):html.index("</nav>")]
    assert 'class="on"' not in chrome


def test_no_duplicate_path_inside_one_subnav_group():
    """한 그룹 안에 같은 경로가 두 번 들어가면 서브탭 칩도 드로어 항목도 두 벌
    선다(독립 리뷰 Minor). 그룹 *간* 중복은 test_every_subnav_path_has_group
    이 이미 잡는데 그룹 *안* 만 사각이었다 — dedupe 를 렌더에 넣는 대신
    데이터 쪽에서 막는다(렌더가 삼키면 설정 오류가 조용해지고, dedupe 를 안
    하는 subnav() 칩과 드로어가 서로 다른 말을 하게 된다)."""
    for group, items in ui.SUBNAV.items():
        paths = [p for p, _label, _ic in items]
        assert len(set(paths)) == len(paths), (group, paths)
