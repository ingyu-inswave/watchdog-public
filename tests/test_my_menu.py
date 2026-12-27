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
# 코어 화면만 — 플러그인 상태와 무관. 맨 앞은 옛 「지금」(`/`) 자리였다 — 메뉴에서 빠져(#20145 판 2) 「문서」로 바꿨다.
SIX = ("/docs", "/issues", "/decisions", "/infra", "/merge", "/batch")
TEN = SIX + ("/plan", "/code", "/notifications", "/settings")


@pytest.fixture
def mine(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))          # 끝나면 되돌린다(set_mine 이 바꾸는 셋)
    return ui.set_mine


def _screens():
    return [p for p, _l, _g in hotkeys.screens()]


def _search_only():
    """팔레트 끝에 붙는 메뉴 밖 화면(이슈 #20436 토큰 사용량) — 메뉴 칸이 아니다."""
    return [p for p, _l, _g in hotkeys.search_only()]


def _chosen_rows(kids):
    """드로어 직계 자식 가운데 머리 없는 고른 줄의 경로(`.sub`·`.tfold` 없는 `ditem`)."""
    return [h for _on, h in re.findall(r'<a class="ditem( on)?" href="([^"]+)"', kids)]


def _tab_hrefs(html):
    """하단 탭의 고른 칸 주소 — 늘 서는 「검색」 칸(이슈 #2400)은 뺀다."""
    return re.findall(r'<a href="([^"]+)" class="(?!nsearch)', html)


def _drawn(seq):
    """드로어 첫 단이 그리는 차례 — 내 메뉴에 「이슈」가 있고 「기술지원」이 없으면 그 바로 뒤에 「기술지원」이 선다(`ui.FIELD_AFTER`, 이슈 #20243
    판단 5). 「대화」(`ui.TALK_AFTER`, 이슈 #20544 판단 2)도 같은 자리이고 기술지원 앞이다. 「회의록」이 있으면 그 뒤에 「녹음한 생각」이 선다
    (`ui.THOUGHTS_AFTER`, 이슈 #20744). 저장값과 하단 탭은 그대로다."""
    seq = list(seq)
    if "/issues" in seq:
        at = seq.index("/issues") + 1
        seq[at:at] = [p for p in ("/talk", "/field") if p not in seq]
    if "/meetings" in seq and "/thoughts" not in seq and "/thoughts" in ui.GROUP:   # 회의록 플러그인을 끈 레인에는 없다
        seq.insert(seq.index("/meetings") + 1, "/thoughts")
    return seq


def _team_asset_urls():
    return (ui.TEAM_BOOT_URL, ui.TEAM_CSS_URL, ui.TEAM_MENU_JS_URL)


# ── 판별과 표식 ───────────────────────────────────────────────────────────────

def test_folded_false_with_zero_or_only_disabled(mine):
    for paths in ((), (OFF,)):
        mine(paths)
        assert ui.folded() is False
        html = ui.page("이슈", "<p>b</p>", active="/issues")
        assert html.startswith('<!doctype html><html lang="ko" data-theme=')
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
    assert html.startswith('<!doctype html><html lang="ko" class="mine" data-theme=')
    i_boot, i_shell, i_team = (html.index(ui.TEAM_BOOT_URL), html.index(ui.SHELL_CSS_URL), html.index(ui.TEAM_CSS_URL))
    assert i_boot < i_shell < i_team
    assert ui.TEAM_MENU_JS_URL in html
    # 개인 정체성은 그대로다
    assert 'content="#f6f7f9"' in html
    assert "<title>관제소 · 이슈</title>" in html
    assert f'<link rel="icon" href="{ui.ICON_SVG}">' in html
    bare = ui.page("이슈", "<p>b</p>", active="/issues", chrome=False)
    assert bare.startswith('<!doctype html><html lang="ko" class="mine" data-theme=')
    assert "<aside" not in bare
    assert not any(u in bare for u in _team_asset_urls())


# ── 「도구 모두」 순서와 레일·드로어 ────────────────────────────────────────────

def test_personal_fold_keeps_every_group_head(mine):
    mine(("/docs", "/inbox"))
    first, loose, groups = ui.fold_layout()
    assert [p for p, _l, _i in first] == ["/docs", "/inbox"]
    assert loose == []
    labels = [g[1] for g in groups]
    assert "업무" in labels and "챙기기" in labels and "지금" not in labels
    inbox = next(items for _g, lb, _i, items in groups if lb == "챙기기")
    assert {"/notifications", "/todos"} <= {p for p, _l, _i in inbox}


def test_rail_order_and_heads(mine, monkeypatch):
    monkeypatch.setattr(ui, "EXT_LINKS", [("code", "code-server", "/o")])
    mine(SIX)
    kids = _drawer_children(ui.drawer("/plan"))
    rows = re.findall(r'<a class="ditem(?: on)?" href="([^"]+)"[^>]*>(.*?)</a>', kids)
    assert [p for p, _b in rows] == _drawn(SIX)
    assert all(body.startswith('<span class="msr"') for _p, body in rows)
    i_tools = kids.index('class="dtools"')
    assert all(kids.index(f'href="{p}"') < i_tools for p in _drawn(SIX))
    heads = re.findall(r'<div class="dsect tfold"(?: data-g="[^"]*"| data-ext)?>([^<]+)</div>', kids)
    assert heads == ["업무 묶음", "기록 묶음", "챙기기 묶음", "시스템 묶음", "바로가기"]
    assert not re.search(r'<div class="dsect tfold"[^>]*>[^<]*<span', kids)       # 머리 안에 아이콘 없음
    tools = re.findall(r'<a class="ditem sub tfold(?: on)?" href="([^"]+)"', kids)
    assert sorted(tools) == sorted([p for p in _screens() if p not in _drawn(SIX)] + ["/search", "/o", "/settings/menu"])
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
        assert html.endswith('<span class="ic msr">menu</span><span class="ntl">메뉴</span></label></nav>')
        assert ">업무<" not in html and ">기록<" not in html
    mine(SIX)
    for active in ("/merge", "/plan", "/settings/menu"):
        assert '<label class="nmenu on"' in ui.nav(active), active
    for active in ("/issues", "/nope", "/search"):
        assert '<label class="nmenu on"' not in ui.nav(active), active
    assert '<a href="/issues" class="on"' in ui.nav("/issues")      # 보기가 있는 칸은 뒤에 data-views 가 붙는다(#20564)


def test_bottom_tab_uses_short_tab_label(mine, monkeypatch):
    """이슈 #20191 — 메뉴 등록의 짧은 이름(`reg.menu(..., tab=)`)은 하단 탭 칸에만 선다. 드로어·서브탭은 원래 이름이고,
    칸 글(`span.ntl`, 이슈 #20485)의 `title` 은 메뉴 이름이다 — 짧은 이름이 없는 칸은 글과 `title` 이 같다."""
    import plugin_registry
    for name in ("SUBNAV", "GROUP", "HOTKEY_DEFAULTS", "TAB_LABELS"):
        monkeypatch.setattr(ui, name, type(getattr(ui, name))(getattr(ui, name)))
    monkeypatch.setattr(ui, "_HK", {"map": dict(ui._HK["map"]), "on": ui._HK["on"]})
    ui.add_menu_items([plugin_registry.MenuItem("/infra", "/zz-acct", "Claude 계정", "person", "/batch", "8",
                                                tab="계정")])
    mine(("/issues", "/zz-acct"))
    html = ui.nav("/nope")
    assert '<a href="/zz-acct" class=""><span class="ic msr">person</span><span class="ntl" title="Claude 계정">계정</span></a>' in html
    assert re.search(r'<a href="/issues" class="" data-views="[^"]*" aria-haspopup="menu" aria-description="[^"]*">'
                     r'<span class="ic msr">sync</span><span class="ntl" title="이슈">이슈</span></a>', html)   # 짧은 이름 없는 칸(보기 칸이라 data-views 가 붙는다, #20564)
    assert '<span class="dlb" title="Claude 계정">Claude 계정</span></a>' in ui.drawer("/nope")   # 드로어는 원래 이름
    assert ui.tab_label("/issues", "이슈") == "이슈"


def test_menu_tab_label_checked_and_passed():
    """`reg.menu` 의 `tab` 은 MenuItem 으로 가고(빈 값이 기본), 공백만인 짧은 이름은 검사가 막는다(이슈 #20191)."""
    import plugin_registry
    reg = plugin_registry.Reg("zz")
    reg.menu("/infra", "/zz-t", "긴 이름", "person", after="/batch", hotkey="8")
    reg.menu("/infra", "/zz-u", "긴 이름", "person", after="/batch", hotkey="7", tab="짧")
    assert [m.tab for m in reg.menus] == ["", "짧"]
    ui.check_menu_items([plugin_registry.MenuItem("/infra", "/zz-t", "긴 이름", "person", "/batch", "8", tab="짧")])
    with pytest.raises(ValueError, match="하단 탭 이름"):
        ui.check_menu_items([plugin_registry.MenuItem("/infra", "/zz-t", "긴 이름", "person", "/batch", "8", tab="  ")])


def test_bottom_tab_cells_wrap_to_at_most_two_lines():
    """접힌 메뉴의 하단 탭 칸 글(`span.ntl`)은 두 줄까지 접고 그 뒤만 말줄임한다(이슈 #20485 판단 57 — #20191 의 한 줄 말줄임을 바꿨다).
    칸 높이는 두 줄에서 묶이고, 칸마다 같은 폭(`min-width:0;overflow:hidden`) 규칙은 그대로다. 짧은 이름 상한 4자가 360·390 칸에서 한 줄인지는
    브라우저 하네스(`tests/live/menu-names.mjs`)가 잰다."""
    import mymenu
    css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "team.css"),
               encoding="utf-8").read()
    assert ":is(html.team,html.mine) nav a,:is(html.team,html.mine) nav .nmenu{position:relative;min-width:0;overflow:hidden}" in css
    rule = re.search(r":is\(html\.team,html\.mine\) nav \.ntl\{[^}]*\}", css).group(0)
    assert "-webkit-line-clamp:2" in rule and "line-height:1.25" in rule and "overflow:hidden" in rule
    assert "nav .nmenu{white-space:nowrap;text-overflow:ellipsis}" not in css       # #20191 의 한 줄 규칙은 걷었다
    assert mymenu.TAB_MAX == 4


def test_bottom_tabs_have_one_tap_search_before_menu(mine):
    """이슈 #2400 — 「검색」 칸이 「메뉴」 바로 앞에 늘 서고, 머리 돋보기와 같은 `data-swopen` 이라 창을 연다."""
    for paths in (("/issues",), SIX):
        mine(paths)
        html = ui.nav("/nope")
        assert html.endswith('<a href="/search" class="nsearch" data-swopen><span class="ic msr">search</span><span class="ntl">검색</span></a>'
                             '<label class="nmenu" for="mtog"><span class="ic msr">menu</span><span class="ntl">메뉴</span></label></nav>')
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
    # 칩이 서는 줄은 펼친 메뉴와 같은 표지(`data-subnav`, 묶음 경로)를 단다 — 메뉴 숫자가 「기술지원」 칩에 수를 달고 폰 줄이 오른쪽을
    # 흐린다(이슈 #20243 판단 5·57). 「지금」 묶음(`"/"`)은 없어 web/swipe.js 넘기기에는 닿지 않는다. 칩 없는 화면은 빈 글 그대로다.
    assert ui.subnav("/plan").startswith('<div class="chips" data-subnav="/issues">')
    assert ui.subnav("/settings").startswith(f'<div class="chips" data-subnav="{ui.GROUP["/settings"]}">')
    for active in ("/", "/issues", "/merge", "/docs"):
        assert "data-subnav" not in ui.subnav(active)
    assert 'data-subnav="/"' not in "".join(ui.subnav(p) for p in ui.GROUP)


# 사용자 관제소의 실제 내 메뉴(라이브 `setting.menu.mine`, 2026-12-11 읽기 전용으로 읽었다) — 플러그인 화면(`/infra/claude`·`/db`·`/meetings`)은
# 시험 자식에 없어 그릴 때 건너뛴다
LIVE_MINE = ("/issues", "/decisions", "/merge", "/infra/claude", "/assist", "/settings", "/infra", "/dashboard", "/db",
             "/gitbench", "/meetings", "/docs")


def test_field_stands_right_after_issues_in_a_personal_menu(mine):
    """내 메뉴에 「이슈」만 있고 「기술지원」이 없으면 드로어(레일·폰 메뉴 시트) 첫 단의 「이슈」 바로 뒤에 「기술지원」이 선다(이슈 #20243
    판단 5, 판 3 리뷰 Important 1) — 「도구 모두」 안은 접혀 수가 안 보인다. 저장값·하단 탭·고치기 화면의 저장값은 그대로다."""
    mine(LIVE_MINE)
    kids = _drawer_children(ui.drawer("/issues"))
    rows = _chosen_rows(kids)
    standing = [p for p in LIVE_MINE if p in ui.GROUP]
    assert rows == _drawn(standing) and rows[:3] == ["/issues", "/talk", "/field"]      # 대화(이슈 #20544 판단 2)가 기술지원 앞이다
    assert f'<a class="ditem" href="/field">{ui.icon("support_agent")} <span class="dlb" title="기술지원">기술지원</span></a>' in kids           # 메뉴 숫자가 칸을 찾는 꼴(a.ditem, tfold 아님)
    assert 'class="ditem sub tfold" href="/field"' not in kids                                     # 「도구 모두」에 겹쳐 서지 않는다
    assert _tab_hrefs(ui.nav("/issues")) == standing[:4]                                            # 하단 탭은 사람이 고른 앞 넷
    assert ui._MINE == LIVE_MINE and "/field" not in ui.first_tier()
    # 기술지원 화면 — 드로어 칸이 켜지고 「메뉴」 칸이 켜진다. 서브탭 줄은 메뉴 숫자와 폰 흐림이 찾는 표지(`data-subnav`)를 단다
    html = ui.page("기술지원", "<p>x</p>", active="/field")
    assert '<a class="ditem on" href="/field">' in html and '<label class="nmenu on"' in html
    sub = ui.subnav("/field")
    assert sub.startswith('<div class="chips" data-subnav="/issues">') and 'class="chip on" href="/field"' in sub
    assert '<div class="top' in html and re.search(r'</div><div class="chips" data-subnav="/issues">', html)
    # 이슈 화면은 첫 단이라 서브탭이 없다 — 수는 드로어 칸이 말한다
    assert ui.subnav("/issues") == ""


def test_field_keeps_the_place_the_person_gave_it(mine):
    """사람이 내 메뉴에 「기술지원」을 넣었으면 그 자리 그대로다 — 「이슈」 뒤로 옮기지 않는다. 「이슈」가 없는 내 메뉴에는 세우지 않는다."""
    mine(("/issues", "/decisions", "/merge", "/field"))
    assert _chosen_rows(_drawer_children(ui.drawer("/plan"))) == ["/issues", "/talk", "/decisions", "/merge", "/field"]
    assert _tab_hrefs(ui.nav("/plan")) == ["/issues", "/decisions", "/merge", "/field"]
    mine(("/docs", "/decisions"))
    kids = _drawer_children(ui.drawer("/plan"))
    assert _chosen_rows(kids) == ["/docs", "/decisions"] and 'class="ditem sub tfold" href="/field"' in kids


def test_talk_stands_right_after_issues_before_field(mine):
    """「대화」(`/talk`, 이슈 #20544 판단 2)는 내 메뉴에 없어도 첫 단 「이슈」 바로 뒤에 저절로 서고 기술지원이 있으면 그 앞이다. 사람이 내 메뉴에
    넣었으면 그 자리 그대로, 「이슈」가 없는 내 메뉴에는 안 선다. 저장값과 하단 탭은 그대로다."""
    mine(LIVE_MINE)
    kids = _drawer_children(ui.drawer("/issues"))
    assert _chosen_rows(kids)[:3] == ["/issues", "/talk", "/field"]
    assert f'<a class="ditem" href="/talk">{ui.icon("chat_bubble")} <span class="dlb" title="대화">대화</span></a>' in kids and 'class="ditem sub tfold" href="/talk"' not in kids
    assert "/talk" not in ui._MINE and "/talk" not in _tab_hrefs(ui.nav("/issues"))
    mine(("/issues", "/decisions", "/talk"))
    assert _chosen_rows(_drawer_children(ui.drawer("/plan"))) == ["/issues", "/field", "/decisions", "/talk"]
    mine(("/docs", "/decisions"))
    assert 'class="ditem sub tfold" href="/talk"' in _drawer_children(ui.drawer("/plan"))
    # 대화 화면은 그 칸을 켠다 — 서브탭 줄도 「이슈」 묶음이다
    mine(LIVE_MINE)
    assert ui.GROUP["/talk"] == "/issues" and ui.HOTKEY_DEFAULTS["/talk"] == ""
    assert '<a class="ditem on" href="/talk">' in ui.page("대화", "<p>x</p>", active="/talk")


# ── 걸러 내기와 접두 ──────────────────────────────────────────────────────────

def test_disabled_path_is_skipped_everywhere(mine):
    mine((OFF, "/issues", "/decisions"))
    assert _chosen_rows(_drawer_children(ui.drawer("/plan"))) == ["/issues", "/talk", "/field", "/decisions"]
    assert _tab_hrefs(ui.nav("/plan")) == ["/issues", "/decisions"]          # 하단 탭은 저장값 그대로
    assert OFF not in ui.page("계획", "<p>b</p>", active="/plan")


def test_junk_paths_never_stand(mine):
    mine(("/search", "ext:code", "/issues"))
    kids = _drawer_children(ui.drawer("/plan"))
    assert _chosen_rows(kids) == ["/issues", "/talk", "/field"]
    assert kids.count('href="/search"') == 1


def test_base_path_prefixes_mine_rows(mine, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    mine(SIX)
    kids = _drawer_children(ui.drawer("/plan"))
    assert '<a class="ditem" href="/wd/issues"' in kids
    assert 'href="/wd/settings/menu" data-edit="1"' in kids
    assert '<a href="/wd/docs"' in ui.nav("/plan")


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
    assert "업무</div>" in html and "지금</div>" not in html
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
    assert "업무" in groups and not any(g.endswith("묶음") for g in groups)
    assert sorted(s["path"] for s in screens) == sorted(_screens() + _search_only())


def test_zero_mine_entries_unchanged(mine):
    mine(())
    assert "kfold" not in _keys_html()
    c = tracker.connect()
    try:
        screens = palette.items(c)["screens"]
    finally:
        c.close()
    assert not any("first" in s for s in screens)
    assert [s["path"] for s in screens] == _screens() + _search_only()
    tiles = console.screen_tiles()
    assert tiles.split('<span class="card-title">화면</span></div>', 1)[1].startswith('<div class="meta">')


def _shortcut_urls(m):
    return [s["url"] for s in m["shortcuts"]]


def test_manifest_mine(mine):
    mine(SIX)
    m = ui.manifest("")
    # 첫 칸은 조수, 그 뒤 지금 차례에서 셋(이슈 #20111 판 3 시안 결정 39)
    assert _shortcut_urls(m) == ["/secretary", "/docs", "/issues", "/decisions"]
    assert [s["name"] for s in m["shortcuts"]] == ["조수", "문서", "이슈", "결정"]
    mine((OFF, "/plan"))
    assert _shortcut_urls(ui.manifest("")) == ["/secretary", "/plan"]
    mine(())
    assert _shortcut_urls(ui.manifest("")) == ["/secretary", "/issues", "/docs", "/inbox"]
    mine(("/issues", "/secretary", "/plan"))
    assert _shortcut_urls(ui.manifest("")) == ["/secretary", "/issues", "/plan"]       # 내 메뉴에 조수가 있어도 한 번만


def test_manifest_mine_with_base(mine):
    mine(SIX)
    assert ui.manifest("/wd")["shortcuts"][1]["url"] == "/wd/docs"


def test_root_alone_in_mine_is_zero_mine(mine):
    """옛 「지금」(`/`)은 메뉴에서 빠졌다(#20145 판 2) — 캐시에 그것 하나만 남아도 서는 칸이 없어 0칸(지금 메뉴)과 같다."""
    mine(())
    zero = (ui.manifest("")["shortcuts"], ui.nav("/issues"), ui.folded())
    mine(("/",))
    assert (ui.manifest("")["shortcuts"], ui.nav("/issues"), ui.folded()) == zero
    assert '<a href="/"' not in ui.nav("/issues")


def _asset_json(url):
    data, _ctype, _etag = ui.shell_asset(url.rsplit("/", 1)[1])
    return json.loads(data.decode())


def test_set_mine_rebuilds_manifest_asset(mine):
    mine(())
    old = ui.MANIFEST_URL
    mine(SIX)
    assert ui.MANIFEST_URL != old
    assert _shortcut_urls(_asset_json(ui.MANIFEST_URL)) == ["/secretary", "/docs", "/issues", "/decisions"]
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
    assert _shortcut_urls(ui.MANIFEST) == ["/secretary", "/docs", "/issues", "/decisions"]
