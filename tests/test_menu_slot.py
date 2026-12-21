"""메뉴 자리(이슈 #929) — 플러그인 항목은 SUBNAV·GROUP·단축키 공장값·단축키 캐시에 함께 들고,
안 되는 항목은 하나도 안 바꾸고 거절된다. 진짜 표는 사본으로 갈아 끼워 더럽히지 않는다."""
import copy
import sys

import pytest

import hotkeys
import plugin_registry
import ui


@pytest.fixture
def tables(monkeypatch):
    monkeypatch.setattr(ui, "SUBNAV", copy.deepcopy(ui.SUBNAV))
    monkeypatch.setattr(ui, "GROUP", dict(ui.GROUP))
    monkeypatch.setattr(ui, "HOTKEY_DEFAULTS", dict(ui.HOTKEY_DEFAULTS))
    monkeypatch.setattr(ui, "_HK", {"map": dict(ui.hotkeys()), "on": ui.hotkeys_on()})


def _item(path="/x929", after="/live", hotkey="7", group="/issues", label="엑스", icon="label"):
    return plugin_registry.MenuItem(group, path, label, icon, after, hotkey)


def _state():
    return copy.deepcopy(ui.SUBNAV), dict(ui.GROUP), dict(ui.HOTKEY_DEFAULTS), dict(ui.hotkeys())


def test_item_lands_after_its_anchor_with_group_and_hotkey(tables):
    ui.add_menu_items([_item()])
    paths = [p for p, _l, _i in ui.SUBNAV["/issues"]]
    assert paths[paths.index("/live") + 1] == "/x929"
    assert ui.GROUP["/x929"] == "/issues"
    assert ui.HOTKEY_DEFAULTS["/x929"] == "7" and ui.hotkeys()["/x929"] == "7"
    assert ("/x929", "엑스", "업무") in hotkeys.screens()      # 셋째 칸은 그룹 라벨
    assert hotkeys.factory()["/x929"] == "7"


def test_item_without_letter_lands_unassigned(tables):
    """빈 글자는 공장값 없는 칸이다(이슈 #20183) — 둘이 함께 서도 「이미 쓰인다」로 걸리지 않고, `/keys` 저장 검사도
    그 칸의 빈 글자를 미배정 오류로 치지 않는다."""
    ui.add_menu_items([_item(hotkey=""), _item(path="/x930", hotkey="")])
    assert ui.HOTKEY_DEFAULTS["/x929"] == "" and ui.HOTKEY_DEFAULTS["/x930"] == ""
    assert hotkeys.factory()["/x929"] == "" and ui.hotkeys().get("/x929", "") == ""
    assert not [p for p, _why in hotkeys.validate(hotkeys.factory()) if p in ("/x929", "/x930")]


def test_same_item_twice_changes_nothing_the_second_time(tables):
    ui.add_menu_items([_item()])
    before = _state()
    ui.add_menu_items([_item()])
    assert _state() == before


@pytest.mark.parametrize("bad, why", [
    (dict(group="/nowhere"), "그룹이 없다"),
    (dict(after="/nowhere"), "앞 항목"),
    (dict(path="/issues"), "이미 메뉴에"),
    (dict(path="x929"), "/ 로 시작"),
    (dict(hotkey="g"), "단축키"),          # g 는 코드 시작 글자라 허용 밖(hotkeys.HK_RE)
    (dict(hotkey="i"), "단축키"),          # /issues 가 이미 쓴다
    (dict(icon="DB!"), "아이콘"),
    (dict(label=" "), "라벨"),
])
def test_bad_item_is_rejected_and_nothing_changes(tables, bad, why):
    before = _state()
    with pytest.raises(ValueError, match=why):
        ui.add_menu_items([_item(**bad)])
    assert _state() == before


def test_items_go_in_all_or_nothing(tables):
    before = _state()
    with pytest.raises(ValueError, match="단축키"):
        ui.add_menu_items([_item(), _item(path="/y929")])      # 둘째가 같은 글자 1
    assert _state() == before


def test_check_only_checks(tables):
    before = _state()
    ui.check_menu_items([_item()])
    assert _state() == before


def test_plugin_row_into_nav_group_without_subnav_seeds_head_row(tables, monkeypatch):
    """서브탭 없는 NAV 그룹에 플러그인이 줄을 넣으면 그룹 대표 줄을 먼저 세운다(이슈 #1214 D14). 그런 코어 그룹이던
    「지금」(`/`)이 메뉴에서 빠져(#20145 판 2) 가짜 그룹 하나를 NAV 에 넣고 잰다."""
    monkeypatch.setattr(ui, "NAV", ui.NAV + (("/zz", "지지", "inbox"),))
    ui.GROUP["/zz"] = "/zz"
    sub, keys, _todo = ui._menu_plan([_item(group="/zz", path="/x", label="엑스", icon="today", after="/zz", hotkey="7")])
    assert sub["/zz"] == (("/zz", "지지", "inbox"), ("/x", "엑스", "today")) and keys["/x"] == "7"


def test_unknown_group_still_rejected(tables):
    with pytest.raises(ValueError, match="그룹이 없다"):
        ui._menu_plan([_item(group="/nowhere", path="/y", label="y", icon="today", after=None, hotkey="8")])


@pytest.mark.parametrize("menu_key, link_key, state", [("7", "7", "failed"), ("7", "8", "loaded"), ("", "", "loaded")])
def test_one_plugin_sharing_a_letter_between_menu_and_link_fails_alone(tables, monkeypatch, tmp_path, menu_key, link_key, state):
    """메뉴 검사와 바로가기 검사는 각각 이 플러그인을 넣기 전 표와 견준다(이슈 #20434) — 한 플러그인이 둘에 같은 글자를 주면 둘 다
    통과하고 넣는 자리에서 던져 콘솔이 안 떴다. 진짜 `ui` 검사로 잰다: 그 플러그인만 꺼지고 아무것도 안 남는다."""
    monkeypatch.setattr(ui, "EXT_LINKS", list(ui.EXT_LINKS))
    monkeypatch.setattr(ui, "EXT_HOTKEY_DEFAULTS", dict(ui.EXT_HOTKEY_DEFAULTS))
    monkeypatch.setattr(sys, "path", list(sys.path))
    for name, body in {
        "aa20434": f"    reg.menu('/issues', '/x929', '엑스', 'label', after='/live', hotkey={menu_key!r})\n"
                   f"    reg.link('x929', '엑스 링크', 'http://127.0.0.1:9/', hotkey={link_key!r})\n",
        "bb20434": "    reg.link('y929', '와이 링크', 'http://127.0.0.1:9/')\n"}.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "plugin.py").write_text("def register(reg):\n" + body, encoding="utf-8")
    host = plugin_registry.Host(route=None, tables={}, check_menu=ui.check_menu_items, add_menu=ui.add_menu_items,
                                check_links=ui.check_ext_links, add_links=ui.add_ext_links)
    try:
        aa, bb = plugin_registry.load_all(host, plugins_dir=str(tmp_path), env={"WATCHDOG_PLUGIN_PATH": ""}, configured=None)
    finally:
        for name in ("aa20434", "bb20434"):
            sys.modules.pop("wdplugin_" + name, None)
    assert (aa.state, bb.state) == (state, "loaded")
    left = ("/x929" in ui.GROUP, "/x929" in ui.HOTKEY_DEFAULTS, "x929" in [i for i, _l, _u in ui.EXT_LINKS])
    assert left == ((True,) * 3 if state == "loaded" else (False,) * 3)
    assert "y929" in [i for i, _l, _u in ui.EXT_LINKS]
    if state == "failed":
        assert "'7'" in aa.reason and "메뉴" in aa.reason and "바로가기" in aa.reason
