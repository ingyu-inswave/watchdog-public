"""개인 모드 「내 메뉴」 접힌 메뉴(이슈 #1647 설계 6.1·6.4·6.5) — 판별 `ui.folded()`·표식 `class="mine"`·레일·드로어·
하단 탭·서브탭, 그리고 메뉴에서 파생한 입구(`/keys`·`/infra` 화면 카드·검색 창 빈 입력·앱 바로가기).

캐시 `ui._MINE` 은 `ui.set_mine` 으로 심고 시험이 끝나면 되돌린다(픽스처 `mine`). 고른 것이 없거나 팀 모드일 때 출력이
그대로인지는 골든 둘(`test_personal_menu_golden.py`·`test_fold_menu.py`)이 글자로 잰다.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import config  # noqa: E402
import console  # noqa: E402
import hotkeys  # noqa: E402
import keys_page  # noqa: E402
import mymenu  # noqa: E402
import palette  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from test_fold_menu import _drawer_children  # noqa: E402

OFF = "/zz-off"                                                     # 꺼진 플러그인 화면 대역(모집단 밖)
SIX = ("/", "/issues", "/decisions", "/infra", "/merge", "/batch")  # 코어 화면만 — 플러그인 상태와 무관
TEN = SIX + ("/plan", "/code", "/notifications", "/settings")


@pytest.fixture
def mine(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))          # 끝나면 되돌린다(set_mine 이 바꾸는 셋)
    return ui.set_mine


def _screens():
    return [p for p, _l, _g in hotkeys.screens()]


def _chosen_rows(kids):
    """드로어 직계 자식 가운데 머리 없는 고른 줄의 경로(`.sub`·`.tfold` 없는 `ditem`)."""
    return [h for _on, h in re.findall(r'<a class="ditem( on)?" href="([^"]+)"', kids)]


def _tab_hrefs(html):
    """하단 탭의 고른 칸 주소 — 늘 서는 「검색」 칸(이슈 #2400)은 뺀다."""
    return re.findall(r'<a href="([^"]+)" class="(?!nsearch)', html)


def _team_asset_urls():
    return (ui.TEAM_BOOT_URL, ui.TEAM_CSS_URL, ui.TEAM_MENU_JS_URL)


# ── 판별과 표식 ───────────────────────────────────────────────────────────────

def test_folded_false_with_zero_or_only_disabled(mine):
    for paths in ((), (OFF,)):
        mine(paths)
        assert ui.folded() is False
        html = ui.page("이슈", "<p>b</p>", active="/issues")
        assert html.startswith('<!doctype html><html lang="ko"><meta')
        assert not any(u in html for u in _team_asset_urls())


@pytest.mark.parametrize("active", ["/", "/issues", "/settings", "/search", "", "/nope"])
@pytest.mark.parametrize("chrome", [True, False])
def test_unknown_only_mine_is_byte_identical_to_zero(mine, active, chrome):
    mine(())
    zero = ui.page("화면", "<p>b</p>", active=active, chrome=chrome)
    mine((OFF, "/search", "ext:code"))
    assert ui.page("화면", "<p>b</p>", active=active, chrome=chrome) == zero


def test_folded_marks_mine_and_loads_team_assets(mine):
    mine(("/issues",))
    assert ui.folded() is True
    html = ui.page("이슈", "<p>b</p>", active="/issues")
    assert html.startswith('<!doctype html><html lang="ko" class="mine">')
    i_boot, i_shell, i_team = (html.index(ui.TEAM_BOOT_URL), html.index(ui.SHELL_CSS_URL), html.index(ui.TEAM_CSS_URL))
    assert i_boot < i_shell < i_team
    assert ui.TEAM_MENU_JS_URL in html
    # 개인 정체성은 그대로다
    assert 'content="#f6f7f9"' in html
    assert "<title>관제소 · 이슈</title>" in html
    assert f'<link rel="icon" href="{ui.ICON_SVG}">' in html
    bare = ui.page("이슈", "<p>b</p>", active="/issues", chrome=False)
    assert bare.startswith('<!doctype html><html lang="ko" class="mine">')
    assert "<aside" not in bare
    assert not any(u in bare for u in _team_asset_urls())


# ── 「도구 모두」 순서와 레일·드로어 ────────────────────────────────────────────

def test_personal_fold_keeps_every_group_head(mine):
    mine(("/", "/inbox"))
    first, loose, groups = ui.fold_layout()
    assert [p for p, _l, _i in first] == ["/", "/inbox"]
    assert loose == []
    labels = [g[1] for g in groups]
    assert "지금" in labels and "인박스" in labels
    inbox = next(items for _g, lb, _i, items in groups if lb == "인박스")
    assert {"/notifications", "/todos"} <= {p for p, _l, _i in inbox}


def test_rail_order_and_heads(mine, monkeypatch):
    monkeypatch.setattr(ui, "EXT_LINKS", [("code", "code-server", "/o")])
    mine(SIX)
    kids = _drawer_children(ui.drawer("/plan"))
    rows = re.findall(r'<a class="ditem(?: on)?" href="([^"]+)"[^>]*>(.*?)</a>', kids)
    assert [p for p, _b in rows] == list(SIX)
    assert all(body.startswith('<span class="msr"') for _p, body in rows)
    i_tools = kids.index('class="dtools"')
    assert all(kids.index(f'href="{p}"') < i_tools for p in SIX)
    heads = re.findall(r'<div class="dsect tfold"(?: data-g="[^"]*")?>([^<]+)</div>', kids)
    assert heads == ["지금 묶음", "작업 묶음", "기록 묶음", "인박스 묶음", "시스템 묶음", "바로가기"]
    assert not re.search(r'<div class="dsect tfold"[^>]*>[^<]*<span', kids)       # 머리 안에 아이콘 없음
    tools = re.findall(r'<a class="ditem sub tfold(?: on)?" href="([^"]+)"', kids)
    assert sorted(tools) == sorted([p for p in _screens() if p not in SIX] + ["/search", "/o", "/settings/menu"])
    # 화면 칸(a.ditem) 가운데 끝 줄 — 그 뒤 레일 바닥 줄(`a.drfoot`, #2345 판단 20)은 화면 칸이 아니다.
    last = re.findall(r'<a class="ditem[^"]*"[^>]*>.*?</a>', kids)[-1]
    assert 'href="/settings/menu" data-edit="1"' in last
    assert re.findall(r"<a [^>]*>.*?</a>", kids)[-1].startswith('<a class="drfoot')
    assert ui.icon("edit") in last and "내 메뉴 고치기" in last
    # 팀 로그인 줄(`dme`)은 없고, 숫자(`mcnt` 와 그 숨은 글)는 HTML 이 아니라 브라우저(web/menucnt.js)가 붙인다(이슈 #20115)
    for absent in ("dme", "mcnt", "srlive"):
        assert absent not in kids


def test_mine_rows_keep_hotkey_badges(mine, monkeypatch):
    monkeypatch.setattr(ui, "_HK", {"map": hotkeys.factory(), "on": True})
    mine(SIX)
    html = ui.drawer("/plan")
    lettered = [(p, ch) for p, ch in hotkeys.factory().items() if p in SIX and ch]
    assert lettered
    for p, ch in lettered:
        assert re.search(rf'href="{re.escape(p)}"[^>]*data-hk="{re.escape(ch)}"', html), p


def test_edit_row_is_lit_on_its_own_page(mine):
    mine(SIX)
    kids = _drawer_children(ui.drawer("/settings/menu"))
    assert '<a class="ditem sub tfold on" href="/settings/menu" data-edit="1">' in kids


# ── 하단 탭·서브탭 ────────────────────────────────────────────────────────────

def test_bottom_tabs(mine):
    for paths, want in ((("/issues",), ["/issues"]), (SIX[:3], list(SIX[:3])), (SIX, list(SIX[:4]))):
        mine(paths)
        html = ui.nav("/nope")
        assert _tab_hrefs(html) == want
        assert html.endswith('<span class="ic msr">menu</span>메뉴</label></nav>')
        assert ">작업<" not in html and ">기록<" not in html
    mine(SIX)
    for active in ("/merge", "/plan", "/settings/menu"):
        assert '<label class="nmenu on"' in ui.nav(active), active
    for active in ("/issues", "/nope", "/search"):
        assert '<label class="nmenu on"' not in ui.nav(active), active
    assert '<a href="/issues" class="on">' in ui.nav("/issues")


def test_bottom_tabs_have_one_tap_search_before_menu(mine):
    """이슈 #2400 — 「검색」 칸이 「메뉴」 바로 앞에 늘 서고, 머리 돋보기와 같은 `data-swopen` 이라 창을 연다."""
    for paths in (("/issues",), SIX):
        mine(paths)
        html = ui.nav("/nope")
        assert html.endswith('<a href="/search" class="nsearch" data-swopen><span class="ic msr">search</span>검색</a>'
                             '<label class="nmenu" for="mtog"><span class="ic msr">menu</span>메뉴</label></nav>')
        assert html.count('href="/search"') == 1
    mine(SIX)
    assert '<a href="/search" class="nsearch on" data-swopen>' in ui.nav("/search")
    assert 'class="nsearch on"' not in ui.nav("/issues")


def test_fifth_chosen_screen_lights_menu_cell(mine):
    mine(SIX)
    html = ui.page("머지 큐", "<p>b</p>", active="/merge")
    assert '<label class="nmenu on"' in html
    assert '<a class="ditem on" href="/merge"' in _drawer_children(html)
    assert ui.subnav("/merge") == ""


def test_subnav_rule(mine):
    mine(SIX)
    assert ui.subnav("/") == ""
    assert ui.subnav("/issues") == ""
    plan = re.findall(r'href="([^"]+)"', ui.subnav("/plan"))
    assert "/plan" in plan and "/code" in plan
    assert not {"/issues", "/decisions", "/merge"} & set(plan)
    settings = re.findall(r'href="([^"]+)"', ui.subnav("/settings"))
    assert settings and not {"/infra", "/batch"} & set(settings)
    for active in ("/", "/issues", "/plan", "/settings", "/merge", "/docs"):
        assert "data-subnav" not in ui.subnav(active)


# ── 걸러 내기와 접두 ──────────────────────────────────────────────────────────

def test_disabled_path_is_skipped_everywhere(mine):
    mine((OFF, "/issues", "/decisions"))
    assert _chosen_rows(_drawer_children(ui.drawer("/plan"))) == ["/issues", "/decisions"]
    assert _tab_hrefs(ui.nav("/plan")) == ["/issues", "/decisions"]
    assert OFF not in ui.page("계획", "<p>b</p>", active="/plan")


def test_junk_paths_never_stand(mine):
    mine(("/search", "ext:code", "/issues"))
    kids = _drawer_children(ui.drawer("/plan"))
    assert _chosen_rows(kids) == ["/issues"]
    assert kids.count('href="/search"') == 1


def test_base_path_prefixes_mine_rows(mine, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    mine(SIX)
    kids = _drawer_children(ui.drawer("/plan"))
    assert '<a class="ditem" href="/wd/issues"' in kids
    assert 'href="/wd/settings/menu" data-edit="1"' in kids
    assert '<a href="/wd/"' in ui.nav("/plan")


# ── 메뉴에서 파생한 입구(`/keys`·`/infra` 화면 카드·검색 창 빈 입력·앱 바로가기) ────────────────

def _keys_html():
    return keys_page.render_page("T", errors=(), values=hotkeys.factory(), enabled=True)


def _slot_names(html):
    return re.findall(r'<input type="text" maxlength="1" [^>]*name="(hk[^"]*)"', html)


def test_keys_page_mine(mine):
    mine(SIX)
    html = _keys_html()
    assert html.count('<details class="kfold">') == 1
    head, tail = html.split('<details class="kfold">', 1)
    assert _slot_names(head) == [hotkeys.form_name(p) for p in SIX]
    assert sorted(_slot_names(head) + _slot_names(tail)) == sorted(hotkeys.form_name(p) for p, _l, _g in hotkeys.slots())
    assert "<summary>도구 모두</summary>" in tail


def test_screen_tiles_mine(mine):
    mine(SIX)
    html = console.screen_tiles()
    first_row = re.search(r'<div class="chips">(.*?)</div>', html).group(1)
    assert re.findall(r'href="([^"]+)"', first_row) == list(SIX)
    assert sorted(re.findall(r'<a class="chip" href="([^"]+)"', html)) == sorted(_screens())
    assert "지금</div>" in html
    assert "묶음</div>" not in html


def test_palette_first_mine(mine):
    mine(SIX)
    c = tracker.connect()
    try:
        screens = palette.items(c)["screens"]
    finally:
        c.close()
    head, rest = screens[:6], screens[6:]
    assert [s["path"] for s in head] == list(SIX)
    assert all(s.get("first") is True and s["group"] == "" for s in head)
    assert all("first" not in s for s in rest)
    groups = {s["group"] for s in rest}
    assert "작업" in groups and not any(g.endswith("묶음") for g in groups)
    assert sorted(s["path"] for s in screens) == sorted(_screens())


def test_zero_mine_entries_unchanged(mine):
    mine(())
    assert "kfold" not in _keys_html()
    c = tracker.connect()
    try:
        screens = palette.items(c)["screens"]
    finally:
        c.close()
    assert not any("first" in s for s in screens)
    assert [s["path"] for s in screens] == _screens()
    tiles = console.screen_tiles()
    assert tiles.split('<span class="card-title">화면</span></div>', 1)[1].startswith('<div class="meta">')


def _shortcut_urls(m):
    return [s["url"] for s in m["shortcuts"]]


def test_manifest_mine(mine):
    mine(SIX)
    m = ui.manifest("")
    assert _shortcut_urls(m) == ["/issues", "/decisions", "/infra", "/merge"]
    assert [s["name"] for s in m["shortcuts"]] == ["이슈", "결정", "현황", "머지 큐"]
    mine((OFF, "/plan"))
    assert _shortcut_urls(ui.manifest("")) == ["/plan"]
    mine(())
    assert _shortcut_urls(ui.manifest("")) == ["/issues", "/docs", "/inbox", "/infra"]


def test_manifest_mine_with_base(mine):
    mine(SIX)
    assert ui.manifest("/wd")["shortcuts"][0]["url"] == "/wd/issues"


def test_only_root_chosen(mine):
    mine(("/",))
    assert ui.manifest("")["shortcuts"] == []
    html = ui.nav("/")
    assert _tab_hrefs(html) == ["/"]
    assert html.endswith('<span class="ic msr">menu</span>메뉴</label></nav>')
    assert ui.subnav("/") == ""


def _asset_json(url):
    data, _ctype, _etag = ui.shell_asset(url.rsplit("/", 1)[1])
    return json.loads(data.decode())


def test_set_mine_rebuilds_manifest_asset(mine):
    mine(())
    old = ui.MANIFEST_URL
    mine(SIX)
    assert ui.MANIFEST_URL != old
    assert _shortcut_urls(_asset_json(ui.MANIFEST_URL)) == ["/issues", "/decisions", "/infra", "/merge"]
    assert f'<link rel="manifest" href="{ui.MANIFEST_URL}">' in ui.page("이슈", "<p>b</p>", active="/issues")
    mine(())
    assert ui.MANIFEST_URL == old                                   # 내용주소라 되돌아온다


def test_set_mine_keeps_old_manifest_asset(mine):
    mine(())
    old = ui.MANIFEST_URL
    mine(SIX)
    assert ui.shell_asset(old.rsplit("/", 1)[1]) is not None


def test_import_manifest_is_zero_mine_manifest(mine):
    """import 때 지은 manifest 와 0칸 `set_mine` 이 같은 자산이다 — JSON 꼴이 한 곳에만 있다(배포 게이트가 두드리는 주소)."""
    url = ui.MANIFEST_URL
    mine(())
    assert ui.MANIFEST_URL == url


def test_mymenu_save_rebuilds_manifest(mine, monkeypatch):
    monkeypatch.setattr(mymenu, "_PREV", None)
    c = tracker.connect()
    try:
        mymenu.save(c, list(SIX))
    finally:
        c.close()
    assert _shortcut_urls(ui.MANIFEST) == ["/issues", "/decisions", "/infra", "/merge"]
