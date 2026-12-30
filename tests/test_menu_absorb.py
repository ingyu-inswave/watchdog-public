"""이슈 #2348 판 2 — 메뉴 층. 메뉴에서 「최근 처리」·「프로젝트」가 빠진다.

두 칸은 `ui.SUBNAV` 에 없어 드로어·레일·서브탭·`hotkeys.screens()` 에 서지 않는다. 최근 처리(`/recent`)는 처리된 순으로
302 하고(`console.ABSORBED`), 프로젝트(`/projects`)는 주소가 산다 — 검색 창의 화면 행과 프로젝트 상세 머리의
「모든 프로젝트」 줄로 들어간다. 놓은 글자 `a`·`o` 는 다른 칸에 다시 주지 않는다(`test_keys`).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import console  # noqa: E402 — import 가 켠 플러그인의 메뉴를 SUBNAV 에 넣는다
import hotkeys  # noqa: E402
import namesrc  # noqa: E402
import projects  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402


def test_menu_drops_recent_and_projects():
    paths = [p for p, *_ in ui.drawer_items("/issues", "이슈")]
    assert "/recent" not in paths and "/projects" not in paths
    assert not {"/recent", "/projects"} & {p for p, _l, _g in hotkeys.screens()}
    sub = ui.subnav("/issues")
    assert 'href="/recent"' not in sub and 'href="/projects"' not in sub


def test_saved_menu_and_keys_with_removed_screens_load_quietly(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", ("/recent", "/projects", "/chat", "/issues"))
    assert [p for p, *_ in ui._mine_first()] == ["/issues"]
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps({"/recent": "a", "/projects": "o", "/chat": "z"}))
        m, _on = hotkeys.load(conn)
    finally:
        conn.close()
    assert "/recent" not in m and "/projects" not in m and "/chat" not in m
    assert not ({"a", "o", "z"} & set(m.values()))


def test_projects_reachable_from_search_window():
    it = {i.key: i for i in namesrc.screen_items()}["a:/projects"]
    assert (it.name, it.href, it.loc) == ("고객과 프로젝트", "/projects", "업무")


def test_project_detail_head_links_all_projects():
    conn = tracker.connect()
    tracker.project_create(conn, "pj", "프젝")          # tests/test_issue124.py:43 꼴
    conn.close()
    html = projects.render_project_detail("tok", "pj")
    assert 'href="/projects">' in html and "모든 프로젝트" in html


def test_menu_drops_calendar_and_keeps_plan_third():
    """달력이 빠진 뒤 일정은 넷째 칸이다 — 둘째는 대화(이슈 #20544 판단 2), 셋째는 기술지원(이슈 #20243 판단 5)이 섰다."""
    paths = [p for p, *_ in ui.drawer_items("/issues", "이슈")]
    assert "/calendar" not in paths and paths[:5] == ["/issues", "/talk", "/field", "/plan", "/decisions"]
    assert ui.HOTKEY_DEFAULTS["/plan"] == "p" and "c" not in hotkeys.factory().values()


def test_saved_calendar_slot_and_letter_load_quietly(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", ("/calendar", "/plan"))
    assert [p for p, *_ in ui._mine_first()] == ["/plan"]
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps({"/calendar": "c"}))
        m, _on = hotkeys.load(conn)
    finally:
        conn.close()
    assert "/calendar" not in m and "c" not in m.values()


def test_roadmap_is_gone_everywhere():
    import importlib.util
    import plugin_registry
    assert importlib.util.find_spec("roadmap") is None and importlib.util.find_spec("roadmap_cal") is None
    assert "/roadmap" not in ui.GROUP and "/roadmap" not in ui.HOTKEY_DEFAULTS
    assert "r" not in hotkeys.factory().values()
    assert not hasattr(ui, "TRACKDRAG_JS") and "roadmap.calendar" not in plugin_registry.FRAGMENT_SLOTS
    assert not os.path.exists(os.path.join(os.path.dirname(ui.__file__), "web", "trackdrag.js"))


def test_saved_roadmap_slot_and_letter_load_quietly(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", ("/roadmap", "/issues"))
    assert [p for p, *_ in ui._mine_first()] == ["/issues"]
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps({"/roadmap": "r"}))
        m, _on = hotkeys.load(conn)
    finally:
        conn.close()
    assert "/roadmap" not in m and "r" not in m.values()


def test_today_redirects_to_issues_dropping_query(monkeypatch):
    """옛 `/today` 는 질의째 버리고 이슈(`/issues`)로 302 한다(#2348 판 4, 판단 10 → #20145 판 2 — 「지금」을 이슈로 합쳤다)."""
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as live:
        code, loc, _b = live.get_raw("/today?added=12&fresh=1")
    assert code == 302 and loc == "/issues"
    assert console.ABSORBED["/today"] == "/issues"


def test_saved_today_entry_is_dropped(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", ("/", "/today", "/issues"))
    assert "/today" not in [p for p, *_ in ui._mine_first()]
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps({"/today": ";"}))
        m, _on = hotkeys.load(conn)
    finally:
        conn.close()
    assert "/today" not in m and ";" not in m.values()
    assert "/today" not in ui.GROUP and "/today" not in ui.HOTKEY_DEFAULTS
    assert ";" not in hotkeys.factory().values()
