"""묶음 고치기의 모델(이슈 #20514 판단 38~50) — 묶음 차례·이름·새 묶음·지운 묶음이 「도구 모두」·서브탭·검색 꼬리에 같은 꼴로 선다."""
import re

import pytest

import config
import console
import hotkeys
import mymenu_page
import menu_days
import namesrc
import palette
import tracker
import ui

MINE = ("/issues", "/merge")


@pytest.fixture(autouse=True)
def _restore(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    for n in ("_MINE", "_HOME", "_TOOLS", "_NAMES", "_TABS", "MANIFEST", "MANIFEST_URL", "NAV", "HIDDEN", "_HIDDEN_ROWS"):
        monkeypatch.setattr(ui, n, getattr(ui, n))
    monkeypatch.setattr(ui, "SUBNAV", dict(ui.SUBNAV))
    monkeypatch.setattr(ui, "DRAWER_EXTRA", dict(ui.DRAWER_EXTRA))
    ui.set_mine(MINE)
    ui.set_names({}, {})
    ui.set_tools((), ())


def _keys(groups=None):
    return [g for g, _l, _i, _x in (ui.tools_groups() if groups is None else groups)]


def _paths(key, groups=None):
    return [p for g, _l, _i, items in (ui.tools_groups() if groups is None else groups) if g == key for p, _lb, _ic in items]


def _factory(key):
    return _paths(key, ui.menu_groups())


def _all_once():
    got = [p for _g, _l, _i, items in ui.tools_groups() for p, _lb, _ic in items]
    assert sorted(got) == sorted(p for p, _l, _g in hotkeys.screens())


# ── 묶음 차례·이름 ────────────────────────────────────────────────────────────

def test_group_order_follows_the_saved_order():
    ui.set_tools([("/infra", []), ("/docs", []), ("/issues", []), ("/inbox", [])], ())
    assert _keys() == ["/infra", "/docs", "/issues", "/inbox"]
    assert all(_paths(g) == _factory(g) for g in _keys())


@pytest.mark.parametrize("order, want", [
    (["/infra", "/docs"], ["/issues", "/infra", "/docs", "/inbox"]),         # 앞선 것이 없으면 맨 앞, 있으면 가장 가까운 앞 묶음 뒤
    (["/docs", "/issues"], ["/docs", "/inbox", "/infra", "/issues"]),
    (["+1"], ["/issues", "/docs", "/inbox", "/infra", "+1"]),
])
def test_factory_groups_missing_from_the_order_follow_their_neighbour(order, want):
    ui.set_tools([(g, []) for g in order], (), {"+1": "새것"})
    assert _keys() == want


def test_missing_group_skips_a_gone_neighbour():
    ui.set_tools([("/infra", []), ("/issues", [])], (), None, ["/docs"])     # 챙기기의 앞은 지운 기록이 아니라 업무다
    assert _keys() == ["/infra", "/issues", "/inbox"]


def test_names_and_new_groups():
    ui.set_tools([("+2", ["/repos", "/rules"]), ("/infra", ["/infra"]), ("+7", ["/keys"])], (), {"/infra": "운영", "+2": "저장소 관리"})
    rows = {g: (lb, ic) for g, lb, ic, _x in ui.tools_groups()}
    assert rows["+2"] == ("저장소 관리", "label") and rows["/infra"] == ("운영", "monitoring") and rows["/docs"][0] == "기록"
    assert "+7" not in rows and "/keys" in _paths("/infra")                  # 이름 없는 새 묶음은 없다 — 화면은 제 묶음에
    assert _paths("+2") == ["/repos", "/rules"]
    _all_once()


def test_rename_only_changes_nothing_else():
    ui.set_tools((), (), {"/infra": "운영"})
    assert [(g, i, x) for g, _l, i, x in ui.tools_groups()] == [(g, i, x) for g, _l, i, x in ui.menu_groups()]
    assert "시스템" in [lb for _g, lb, _i, _x in ui.menu_groups()]              # 기본 자리는 공장 꼴 그대로다


# ── 지운 묶음 ─────────────────────────────────────────────────────────────────

def test_screens_of_a_gone_group_follow_the_screen_before_them():
    inbox = _factory("/inbox")
    # 챙기기 묶음을 지우고 첫 화면만 기록에 옮겨 적었다 — 나머지(그 뒤 생긴 화면)는 그 화면 바로 뒤에 차례로 선다
    ui.set_tools([("/issues", []), ("/docs", ["/docs", inbox[0]]), ("/infra", [])], (), None, ["/inbox"])
    assert "/inbox" not in _keys()
    docs = _paths("/docs")
    at = docs.index(inbox[0])
    assert docs[at:at + len(inbox)] == inbox
    _all_once()


def test_screens_of_a_gone_group_with_nothing_before_go_to_the_end_of_the_first_group():
    inbox = _factory("/inbox")
    ui.set_tools([("/infra", []), ("/issues", []), ("/docs", [])], (), None, ["/inbox"])
    assert _keys()[0] == "/infra" and _paths("/infra")[-len(inbox):] == inbox
    _all_once()


def test_gone_everything_is_ignored():
    nav = [g for g, _l, _i in ui.NAV]
    ui.set_tools((), (), None, nav)
    assert _keys() == nav
    ui.set_tools([("+1", [])], (), {"+1": "하나"}, nav)                        # 새 묶음이 서면 지운 것은 지운 것이다
    assert _keys() == ["+1"]
    _all_once()


def test_unknown_factory_keys_are_skipped():
    ui.set_tools([("/", ["/plan"]), ("/docs", [])], (), {"/": "지금"}, ["/zz"])
    assert set(_keys()) == {g for g, _l, _i in ui.NAV} and "/plan" in _paths("/issues")


# ── 셸 값 ─────────────────────────────────────────────────────────────────────

def test_tools_shell_round_trip_and_old_shape():
    ui.set_tools([("/docs", ["/docs"])], ["/live"])
    assert ui.tools_shell() == {"order": [["/docs", ["/docs"]]], "hide": ["/live"]}      # 안 고친 꼴은 칸이 둘이다(지문이 그대로)
    ui.set_tools([("+1", ["/repos"])], (), {"/infra": "운영", "+1": "저장소 관리", "/docs": 3}, ["/inbox", "/docs", 4])
    shell = ui.tools_shell()
    assert list(shell["names"].items()) == [("+1", "저장소 관리"), ("/infra", "운영")] and shell["gone"] == ["/docs", "/inbox"]
    ui.set_tools((), ())
    ui.set_tools(shell["order"], shell["hide"], shell["names"], shell["gone"])
    assert ui.tools_shell() == shell


def test_group_edit_reaches_the_prebuild_worker():
    key = ("/plan", None, True, None)
    ui.set_tools([("+1", ["/repos"])], (), {"+1": "저장소 관리", "/infra": "운영"}, ["/inbox"])
    ctx = console.target_ctx(key)
    want = ui.tools_shell()
    ui.set_tools((), ())
    console.render_target(("/issues", None, True, None), ctx, adopt_shell=True)
    assert ui.tools_shell() == want


# ── 드로어 ────────────────────────────────────────────────────────────────────

def _heads(html):
    return re.findall(r'class="dsect tfold" data-g="([^"]*)">([^<]+)<', html)


def test_folded_drawer_shows_names_order_and_keys(monkeypatch):
    ui.set_tools([("/infra", []), ("+1", ["/repos", "/rules"]), ("/issues", [])], (), {"+1": "저장소 관리", "/infra": "운영"}, ["/inbox"])
    assert _heads(ui.drawer("/plan")) == [("/infra", "운영 묶음"), ("+1", "저장소 관리 묶음"), ("/issues", "업무 묶음"), ("/docs", "기록 묶음")]
    monkeypatch.setattr(config, "BASE_PATH", "/wd")                          # 새 묶음 열쇠는 주소가 아니라 접두가 붙지 않는다
    assert ("+1", "저장소 관리 묶음") in _heads(ui.drawer("/plan"))


def test_empty_group_is_not_in_the_menu():
    ui.set_tools([("+1", [])], (), {"+1": "빈 것"})
    assert "+1" in _keys() and "빈 것" not in ui.drawer("/plan") and "빈 것" not in [g for _p, _l, g, _f in ui.fold_screens()]


def test_unfolded_drawer_keeps_the_factory_groups():
    """내 메뉴가 빈 기본 모양(판단 47) — 묶음 이름·차례·새 묶음·지운 묶음은 쉬고, 공장 묶음 사이의 화면 옮김과 숨김만 따른다."""
    ui.set_mine(())
    base = ui.drawer("/issues")
    ui.set_tools((), (), {"/infra": "운영"}, ["/inbox"])
    assert ui.drawer("/issues") == base
    ui.set_tools([("/infra", []), ("+1", ["/repos"]), ("/docs", ["/batch"])], ["/dashboard"], {"+1": "저장소 관리"}, ["/inbox"])
    got = ui.drawer("/issues")
    ui.set_tools([("/docs", ["/batch"])], ["/dashboard"])
    assert got == ui.drawer("/issues") != base
    assert _keys(ui.tools_groups(factory=True)) == [g for g, _l, _i in ui.NAV]


# ── 서브탭 ────────────────────────────────────────────────────────────────────

def _subnav(active):
    html = ui.subnav(active)
    m = re.search(r'data-subnav="([^"]*)"', html)
    return (m.group(1) if m else None), re.findall(r'<a class="chip[^"]*" href="([^"]+)"', html)


def test_subnav_follows_my_group():
    ui.set_tools([("+1", ["/repos", "/rules", "/sessions", "/merge"])], ["/rules"], {"+1": "저장소 관리"})
    assert _subnav("/rules") == ("+1", ["/repos", "/rules"])                  # 드로어 전용(세션)·첫 단(머지 큐)은 빠지고 숨긴 화면은 남는다
    assert [p for _n, p, _on in ui.subnav_items("/repos")] == ["/repos", "/rules"]
    infra = _subnav("/batch")
    assert infra[0] == "/infra" and not {"/repos", "/rules"} & set(infra[1])
    assert ui.subnav("/issues") == ""                                         # 첫 단 화면에는 없다


def test_subnav_needs_two_siblings():
    ui.set_tools([("+1", ["/repos", "/sessions"])], (), {"+1": "저장소 관리"})
    assert ui.subnav("/repos") == ""


def test_subnav_of_screens_without_a_menu_cell():
    base = _subnav("/usage")
    assert base[0] == "/infra" and len(base[1]) >= 2                          # 토큰 사용량은 공장 묶음(시스템)의 형제를 낸다
    ui.set_tools([("/infra", base[1][::-1])], (), {"/infra": "운영"})
    assert _subnav("/usage") == ("/infra", base[1][::-1])
    ui.set_tools((), (), None, ["/infra"])
    assert ui.subnav("/usage") == "" and _subnav("/projects")[0] == "/issues"


def test_subnav_is_unchanged_without_a_group_edit():
    for active in ("/plan", "/docs", "/inbox", "/batch", "/projects"):
        g = ui.GROUP[active]
        want = [p for p, _l, _i in ui.SUBNAV[g] if p not in MINE]
        assert _subnav(active) == ((g, want) if len(want) >= 2 else (None, [])), active


# ── 묶음 꼬리 ─────────────────────────────────────────────────────────────────

def test_group_label_of():
    ui.set_tools([("+1", ["/repos"])], (), {"+1": "저장소 관리", "/infra": "운영"}, ["/issues"])
    assert ui.group_label_of("/repos") == "저장소 관리" and ui.group_label_of("/batch") == "운영" == ui.group_label_of("/usage")
    assert ui.group_label_of("/projects") == "" and ui.group_label_of("/zz") == ""      # 공장 묶음을 지웠다 / 모르는 주소
    ui.set_mine(())                                                           # 기본 모양은 공장 이름
    assert ui.group_label_of("/repos") == "시스템" == ui.group_label_of("/usage") and ui.group_label_of("/projects") == "업무"


def test_search_tails_carry_my_group_names():
    ui.set_tools([("+1", ["/repos", "/issues"])], (), {"+1": "저장소 관리", "/infra": "운영"}, ["/docs"])
    ui.set_names({"/repos": "저장소들"}, {})
    assert hotkeys.search_only() == [("/usage", "토큰 사용량", "운영")]
    loc = {it.key: it.loc for it in namesrc.screen_items()}
    assert loc["a:/repos"] == loc["a:/repos#공장"] == loc["a:/issues#지금"] == "저장소 관리"
    assert loc["a:/batch"] == loc["a:/usage"] == "운영" and loc["a:/projects"] == "업무"
    conn = tracker.connect()
    try:
        tail = {s["path"]: s["group"] for s in palette.items(conn)["screens"]}
    finally:
        conn.close()
    assert tail["/repos"] == "저장소 관리" and tail["/batch"] == "운영" == tail["/usage"] and tail["/issues"] == ""
    assert {g for _p, _l, g in hotkeys.screens()} == {lb for _g, lb, _i in ui.NAV}       # 기본 모양이 읽는 표는 공장 꼴이다


def test_tails_go_back_to_factory_names_in_the_plain_menu():
    before = {it.key: it.loc for it in namesrc.screen_items()}
    ui.set_tools([("+1", ["/repos"])], (), {"+1": "저장소 관리", "/infra": "운영"}, ["/docs"])
    ui.set_mine(())
    assert {it.key: it.loc for it in namesrc.screen_items()} == before


# ── 고치기 화면은 죽지 않는다(그림은 Task 2) ───────────────────────────────────

def test_editor_page_renders_with_group_edits(monkeypatch):
    st = {"state": "ok", "days": {}, "lo": "2026-11-11", "hi": "2026-12-10", "at": "2026-12-11 09:00", "err": None}
    monkeypatch.setattr(menu_days, "state", lambda log_path, today=None: st)
    ui.set_tools([("+1", ["/repos"]), ("+2", [])], ["/rules"], {"+1": "저장소 관리", "+2": "빈 것", "/infra": "운영"}, ["/inbox"])
    html = mymenu_page.render_page("T", {}, "/nonexistent-ops.log")
    assert 'data-group="+1"' in html and html.count('data-p="/repos"') == 1 and 'data-p="/inbox"' in html
