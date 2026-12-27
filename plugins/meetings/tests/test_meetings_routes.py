"""console 라우팅 계층 — 경로별 상한·nav·타일. 핸들러 본체는 test_meetings.py 가 든다."""
import os
import re
import subprocess
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
_ROOT = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _ROOT)   # 핵심 — 플러그인→핵심 import 는 허용

import config
import console
import menu_days
import mymenu
import mymenu_page
import thoughts_page
import ui


def test_upload_path_gets_2mb_others_keep_64kb():
    assert console.post_max_bytes("/meetings/upload") == 2 * 1024 * 1024
    # 변이 가드: 상한 일반화가 기존 라우트를 함께 풀면 안 된다
    for p in ("/memo", "/op", "/claude-run", "/pending", "/meetings/x/rerun"):
        assert console.post_max_bytes(p) == 64 * 1024


def test_parse_post_length_respects_max_override():
    length, too_big = console.parse_post_length(str(100 * 1024))
    assert too_big                                     # 기본 64KB 초과
    length, too_big = console.parse_post_length(
        str(100 * 1024), console.post_max_bytes("/meetings/upload"))
    assert not too_big and length == 100 * 1024        # 업로드 상한 안
    _, too_big = console.parse_post_length(
        str(3 * 1024 * 1024), console.post_max_bytes("/meetings/upload"))
    assert too_big                                     # 2MB 초과는 여전히 거절


def test_meetings_is_a_top_level_tab():
    """회의록은 가장 자주 여는 화면 중 하나라 하단 탭 「기록」이 곧장 데려간다. 서브탭 안으로
    밀려나면 한 탭 더 눌러야 한다. 그룹 키는 `/docs` 이고(판 E, 결정 947.29) 하단 탭은 그 그룹
    서브탭의 첫 칸(`ui.group_root`)으로 간다 — 회의록이 맨 앞 칸이다.
    타일과의 순서 가드는 2026-08-11 재편으로 타일에서 내부 링크가 빠지며
    test_console.py 의 중복-나열 금지 가드로 대체됐다."""
    assert ui.SUBNAV["/docs"][0][0] == "/meetings"
    assert ui.group_root("/docs") == "/meetings"
    assert '<span class="ic msr">mic</span>기록</a>' in ui.nav("/")
    assert '<a href="/meetings" class="">' in ui.nav("/")


# ── 「녹음한 생각」(이슈 #20744) — 회의록 바로 뒤의 메뉴 한 줄 ─────────────────────

@pytest.fixture
def mine(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL", "_TOOLS"):
        monkeypatch.setattr(ui, name, getattr(ui, name))          # 끝나면 되돌린다
    return ui.set_mine


def _chosen(html):
    """드로어 첫 단 줄(`.sub` 없는 `ditem`)."""
    return [h for _on, h in re.findall(r'<a class="ditem( on)?" href="([^"]+)"', html)]


def _all_rows(html):
    """드로어의 화면 줄 전부(「도구 모두」 안 포함)."""
    return re.findall(r'<a class="ditem[^"]*" href="([^"]+)"', html)


def test_thoughts_page_answers_with_its_title(mine):
    route = console.GET_ROUTES.resolve("GET", "/thoughts")
    assert route is not None and route.name.startswith("meetings:")
    html = thoughts_page.page("/thoughts", {}, "T")[1]
    assert "녹음한 생각</title>" in html and re.search(r'<a class="ditem[^"]* on" href="/thoughts"', html)
    assert ui.hotkeys().get("/thoughts", "") == ""      # 낱글자 바로가기는 두지 않는다


def test_thoughts_stands_right_after_meetings(mine):
    """내 메뉴에 「회의록」이 있고 「녹음한 생각」이 없으면 첫 단의 회의록 바로 뒤에 저절로 선다. 저장값과 하단 탭은 그대로다."""
    mine(("/issues", "/meetings", "/docs"))
    rows = _chosen(ui.drawer("/issues"))
    assert rows[rows.index("/meetings") + 1] == "/thoughts" and rows[-2:] == ["/thoughts", "/docs"]
    assert "/thoughts" not in ui._MINE and 'href="/thoughts"' not in ui.nav("/issues")
    assert _all_rows(ui.drawer("/issues")).count("/thoughts") == 1             # 「도구 모두」에 겹쳐 서지 않는다
    # 사람이 넣었으면 그 자리 그대로
    mine(("/thoughts", "/issues", "/meetings"))
    rows = _chosen(ui.drawer("/issues"))
    assert rows[0] == "/thoughts" and rows.count("/thoughts") == 1
    # 회의록이 접힌 묶음 안이면 첫 단에 서지 않고 그 안에서 회의록 바로 뒤다
    mine(("/issues",))
    html = ui.drawer("/issues")
    rows = _all_rows(html)
    assert "/thoughts" not in _chosen(html) and rows[rows.index("/meetings") + 1] == "/thoughts"


def test_hidden_thoughts_does_not_come_back(mine):
    mine(("/issues", "/meetings"))
    ui.set_tools((), ("/thoughts",))
    assert 'href="/thoughts"' not in ui.drawer("/issues")


def test_no_thoughts_without_the_meetings_plugin(tmp_path):
    """회의록 플러그인을 끈 관제소에는 화면도 메뉴 줄도 없다 — 저절로 서는 자리가 글자로만 적혀 있어도 세우지 않는다."""
    code = ("import console, ui\n"
            "ui.set_mine(('/issues', '/meetings'))\n"
            "assert console.GET_ROUTES.resolve('GET', '/thoughts') is None\n"
            "assert '/meetings' not in ui.GROUP and '/thoughts' not in ui.GROUP\n"
            "assert 'href=\"/thoughts\"' not in ui.drawer('/issues')\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(tmp_path), WATCHDOG_PLUGIN_PATH="", WATCHDOG_PLUGINS="",
               WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"))
    p = subprocess.run([sys.executable, "-c", code], cwd=_ROOT, env=env, capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-3000:]


def test_settings_menu_draws_thoughts_as_the_auto_row_after_meetings(mine, monkeypatch, tmp_path):
    """고치기 화면(`/settings/menu`)에서도 회의록 바로 뒤 저절로 행이고, 화면 스크립트가 그 앞 화면을 안다(`data-auto-at`)."""
    monkeypatch.setattr(mymenu, "_PREV", None)
    monkeypatch.setattr(menu_days, "state", lambda log_path, today=None: {
        "state": "ok", "days": {}, "lo": "2026-10-29", "hi": "2026-11-27", "at": "2026-11-28 09:32", "err": None})
    mine(("/issues", "/meetings", "/docs"))
    html = mymenu_page.render_page("T", {}, str(tmp_path / "ops.log"))
    at = html.index('data-list="mine"')
    rows = re.findall(r'data-p="([^"]+)"', html[at:html.index("</ol>", at)])
    assert rows[rows.index("/meetings") + 1] == "/thoughts"
    assert 'data-auto-at="/thoughts:/meetings:회의록"' in html
    assert "저절로 · 회의록 뒤" in html and "내 메뉴에 「회의록」이 있으면 「녹음한 생각」이 그 바로 뒤에 선다" in html
