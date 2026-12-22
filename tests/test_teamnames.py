"""팀에 건 메뉴 이름(이슈 #20622 작업 1) — 키 바꾸기, 사본에서 읽기, 듣는 이름과 메뉴 캐시."""
import json

import pytest

import factory_basket
import hotkeys
import mymenu
import people
import teamnames
import teamset
import tracker
import ui
from server import console_settings

PATHS = ["/merge", "/settings/menu", "/a-b/c", "/a.b", "/a_b", "/한"]
MINE = ["/issues", "/merge", "/batch"]


@pytest.fixture
def conn(monkeypatch):
    for n in ("_PREV", "_PREV_HOME"):
        monkeypatch.setattr(mymenu, n, None if n == "_PREV" else "")
    for n in ("_PREV_TOOLS", "_PREV_NAMES"):
        monkeypatch.setattr(mymenu, n, mymenu.KEEP)
    monkeypatch.setattr(ui, "TAB_LABELS", {})
    teamset._LAST_PRINT[0] = None
    c = tracker.connect()
    yield c
    c.close()


def _team(conn, kind, path, value, mode="default"):
    """팀 사본 행 하나를 그대로 넣는다."""
    tracker.setting_set(conn, teamset.PREFIX + teamnames.key_of(kind, path),
                        json.dumps({"value": value, "mode": mode, "by": "boss", "at": "2026-12-22", "seq": 1}))


def _own(conn, name=None, tab=None, mine=MINE, groups=None):
    people.pref_set(conn, mymenu.KEY, None, json.dumps(list(mine)))
    people.pref_set(conn, mymenu.NAMES_KEY, None, json.dumps({"name": name or {}, "tab": tab or {}}, ensure_ascii=False))
    if groups is not None:
        people.pref_set(conn, mymenu.TOOLS_KEY, None, json.dumps({"order": [], "hide": [], "names": groups}, ensure_ascii=False))


def test_key_round_trip():
    for p in PATHS:
        for kind in ("name", "group"):
            key = teamnames.key_of(kind, p)
            assert console_settings.KEY_RE.fullmatch(key), (p, key)
            assert teamnames.parse(key) == (kind, p)
    assert teamnames.key_of("name", "/merge") == "menu.name.merge"
    assert teamnames.key_of("name", "/a-b/c") == "menu.name.a_2d_b.c"
    assert teamnames.key_of("name", "/a.b") == "menu.name.a_2e_b"
    assert teamnames.key_of("name", "/a_b") == "menu.name.a_5f_b"


def test_key_refuses():
    for p in ("/", "+1", "merge", "/" + "a" * 60, ""):
        assert teamnames.key_of("name", p) is None, p
    for k in ("launch.pace", "menu.name.a_zz_b", "menu.name.", "menu.name._61_", "menu.name.A", "menu.group._110000_"):
        assert teamnames.parse(k) is None, k


def test_heard_order():
    lock, default = {"value": "팀", "mode": "lock"}, {"value": "팀", "mode": "default"}
    assert mymenu.heard("내", lock, "공") == "팀"
    assert mymenu.heard("내", default, "공") == "내"
    assert mymenu.heard("", default, "공") == "팀"
    assert mymenu.heard("", None, "공") == "공"


def test_rows_drop_bad_shape(conn):
    bad = {"/b1": "가" * 13, "/b2": "가\n나", "/b3": " 머지", "/b4": "\u1100\u1161", "/b5": "", "/b7": 3}
    for p, v in bad.items():
        _team(conn, "name", p, v)
    _team(conn, "group", "/infra", "운영 묶음")
    _team(conn, "name", "/b6", "좋음", "")                                    # 풀린 자리 꼴
    tracker.setting_set(conn, teamset.PREFIX + "menu.name.b8", "{깨짐")
    _team(conn, "name", "/zz-unknown", "모르는")                              # 모집단 밖도 낸다
    _team(conn, "group", "/docs", "서재", "lock")
    got = teamnames.rows(conn)
    assert list(got["name"]) == ["/zz-unknown"] and list(got["group"]) == ["/docs"]
    assert got["group"]["/docs"] == {"value": "서재", "mode": "lock", "by": "boss", "at": "2026-12-22"}


def test_warm_puts_heard_names(conn):
    _own(conn)
    _team(conn, "name", "/merge", "머지")
    assert mymenu.warm(conn)
    assert ui.screen_name("/merge", "머지 큐") == "머지" and ui.tab_name("/merge", "머지 큐") == "머지"
    _own(conn, {"/merge": "내 머지"}, {"/merge": "내탭"})
    mymenu.warm(conn)
    assert ui.screen_name("/merge", "머지 큐") == "내 머지" and ui.tab_name("/merge", "머지 큐") == "내탭"
    _team(conn, "name", "/merge", "머지", "lock")
    mymenu.warm(conn)
    assert ui.screen_name("/merge", "머지 큐") == "머지" and ui.tab_name("/merge", "머지 큐") == "머지"
    assert mymenu.team_seats()["name"]["/merge"] == {"value": "머지", "mode": "lock", "by": "boss", "at": "2026-12-22",
                                                     "own": "내 머지", "tab": "내탭"}
    assert mymenu.load_names(conn) == ({"/merge": "내 머지"}, {"/merge": "내탭"})


def test_team_name_same_as_factory_keeps_factory_tab(conn, monkeypatch):
    monkeypatch.setattr(ui, "TAB_LABELS", {"/merge": "짧은"})
    _own(conn)
    _team(conn, "name", "/merge", "머지 큐", "lock")
    mymenu.warm(conn)
    assert ui.names_shell()["name"] == {} and ui.tab_name("/merge", "머지 큐") == "짧은"


def test_group_name_stands_when_menu_empty(conn):
    _own(conn, mine=[], groups={"/infra": "내시스템"})
    _team(conn, "group", "/issues", "일감")
    _team(conn, "group", "/infra", "기반", "lock")
    mymenu.warm(conn)
    assert not ui.folded()
    drawer = ui.drawer("/issues")
    assert " 일감</div>" in drawer and " 기반</div>" in drawer and "내시스템" not in drawer
    bar = ui.nav("/issues")
    assert "</span>일감</a>" in bar and "</span>기반</a>" in bar
    assert ui.group_label_of("/merge") == "일감" and ui.group_label_of("/batch") == "기반"
    assert {g for p, _l, g in hotkeys.screens() if p == "/merge"} == {"일감"}
    assert "일감" in [s["name"] for s in ui.MANIFEST["shortcuts"]]
    assert [lb for _g, lb, _i in ui.NAV][0] == "업무"                          # 공장 표는 그대로


def test_group_name_stands_when_menu_folded(conn):
    _own(conn)
    _team(conn, "group", "/infra", "기반")
    mymenu.warm(conn)
    assert ui.folded() and ui.group_label_of("/repos") == "기반" and "기반 묶음" in ui.drawer("/issues")
    assert mymenu.team_seats()["group"]["/infra"]["own"] == ""


def test_menu_ver_moves_with_team_name(conn):
    _own(conn)
    mymenu.warm(conn)
    bare = ui.menu_ver()
    assert "team" not in ui.tools_shell()
    _team(conn, "name", "/merge", "머지")
    mymenu.warm(conn)
    named = ui.menu_ver()
    assert named != bare
    _team(conn, "group", "/infra", "기반")
    mymenu.warm(conn)
    assert ui.menu_ver() != named and ui.tools_shell()["team"] == {"/infra": "기반"}


def test_save_keeps_team_name_heard(conn):
    _own(conn, {"/merge": "내 머지"})                                          # 잠긴 칸은 저장이 저장값을 그대로 둔다(작업 2)
    _team(conn, "name", "/merge", "머지", "lock")
    mymenu.save(conn, list(MINE), None, mymenu.KEEP, {"name": {"/merge": "내 머지"}})
    assert ui.screen_name("/merge", "머지 큐") == "머지"
    assert mymenu.team_seats()["name"]["/merge"]["own"] == "내 머지"


def test_sweep_keeps_factory_choice_under_team_value(conn):
    _own(conn, {"/merge": "머지 큐"}, groups={"/infra": "시스템"})
    _team(conn, "name", "/merge", "머지")
    _team(conn, "group", "/infra", "기반")
    assert mymenu.sweep_factory_names(conn) == 0
    mymenu.warm(conn)                                                          # 다시 띄워도 고른 공장 이름이 선다
    assert ui.screen_name("/merge", "머지 큐") == "머지 큐" and ui.group_label_of("/repos") == "시스템"
    teamset.forget(conn)
    assert mymenu.sweep_factory_names(conn) == 2


def test_forget_brings_own_name_back(conn):
    _own(conn, {"/merge": "내 머지"})
    _team(conn, "name", "/merge", "머지", "lock")
    _team(conn, "name", "/batch", "일괄")
    teamset.warm(conn)
    assert ui.screen_name("/merge", "머지 큐") == "머지" and ui.screen_name("/batch", "배치") == "일괄"
    teamset.forget(conn)
    teamset.warm(conn)
    assert ui.screen_name("/merge", "머지 큐") == "내 머지" and ui.screen_name("/batch", "배치") == "배치"
    assert mymenu.team_seats() == {"name": {}, "group": {}}


def test_factory_basket_reads_own_name_under_team_value(conn):
    _own(conn, {"/merge": "내 머지"})
    _team(conn, "name", "/merge", "머지", "lock")
    _team(conn, "name", "/batch", "일괄")
    _team(conn, "group", "/infra", "기반")
    mymenu.warm(conn)
    assert factory_basket.current_of(conn, "name", "/merge") == "내 머지"
    assert factory_basket.current_of(conn, "name", "/batch") == "배치"
    assert factory_basket.current_of(conn, "group", "/infra") == "시스템"


def test_old_settings_rows_ignore_menu_keys(conn):
    _team(conn, "name", "/merge", "머지")
    _team(conn, "group", "/infra", "기반")
    assert not [k for k in teamset.rows(conn) if k.startswith("menu.name") or k.startswith("menu.group")]
