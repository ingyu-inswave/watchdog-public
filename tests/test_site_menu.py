"""이슈 #20203 — 사이트가 정하는 기본 메뉴와 숨길 화면(site.toml `[menu]`).

- 기본 메뉴·첫 화면: DB 저장값(행이 있으면 빈 목록 `"[]"` 이어도) > `[menu] default`·`home` > 코드 기본값(`mymenu.DEFAULT_MENU`·
  `DEFAULT_HOME`). 첫 화면은 `menu.home`·`menu.mine` 두 행이 다 없을 때만 기본값으로 간다.
- 꼴이 틀린 사이트 값은 그 키만 버리고 다음 차례로 간다(콘솔은 선다).
- 숨김: `ui.apply_hidden` 이 모집단(`NAV`·`SUBNAV`·`DRAWER_EXTRA`)에서 걷어 메뉴·검색 쪽이 다 따르고, 주소는 그대로 열린다.
  지금(`/`)·설정(`/settings`)은 숨기지 않는다."""
import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import console  # noqa: E402,F401 — 플러그인 메뉴까지 실린 모집단으로 잰다
import defaults  # noqa: E402
import desk  # noqa: E402
import helpers  # noqa: E402
import hotkeys  # noqa: E402
import mylinks  # noqa: E402
import mymenu  # noqa: E402
import prebuild_worker  # noqa: E402
import sitecfg  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402


@pytest.fixture(autouse=True)
def _restore(monkeypatch):
    """숨김은 모듈 값을 제자리에서 바꾼다 — 사본으로 갈아 두고 시험 뒤 되돌린다."""
    for name in ("_MINE", "_HOME", "MANIFEST", "MANIFEST_URL", "NAV", "HIDDEN", "_HIDDEN_ROWS"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    monkeypatch.setattr(ui, "SUBNAV", dict(ui.SUBNAV))
    monkeypatch.setattr(ui, "DRAWER_EXTRA", dict(ui.DRAWER_EXTRA))
    monkeypatch.setattr(mymenu, "_PREV", None)
    monkeypatch.setattr(mymenu, "_PREV_HOME", "")
    monkeypatch.setattr(mymenu, "_WARNED", set())


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def site(tmp_path, monkeypatch):
    """`[menu]` 절 글을 받아 사이트 설정으로 깐다."""
    def put(text):
        p = tmp_path / "site.toml"
        p.write_text(text, encoding="utf-8")
        monkeypatch.setenv("WATCHDOG_SITE", str(p))
        sitecfg.reset_for_tests()
    return put


def _paths(rows):
    return [r[0] for r in rows]


# ── 기본 메뉴·첫 화면 ──

def test_no_row_no_site_is_the_code_default(conn):
    assert mymenu.DEFAULT_MENU == ("/issues", "/decisions", "/merge", "/infra", "/dashboard")
    assert "/" not in mymenu.DEFAULT_MENU and mymenu.DEFAULT_HOME == "/issues"
    assert mymenu.load(conn) == list(mymenu.DEFAULT_MENU)
    assert mymenu.load_home(conn) == "/issues"
    assert mymenu.warm(conn)
    assert ui._MINE == mymenu.DEFAULT_MENU and ui._HOME == "/issues"
    assert ui.folded() and ui.home_path() == "/issues"


def test_no_row_takes_the_site_default_and_home(conn, site):
    site('[menu]\ndefault = ["/merge", "/issues", "/zz-off"]\nhome = "/merge"\n')
    assert mymenu.load(conn) == ["/merge", "/issues", "/zz-off"]      # 모르는 경로는 저장값처럼 남긴다
    assert mymenu.load_home(conn) == "/merge"
    assert mymenu.warm(conn) and ui.home_path() == "/merge"
    assert _paths(ui.fold_layout()[0]) == ["/merge", "/issues"]       # 모집단 밖 칸은 그릴 때 건너뛴다


def test_site_home_empty_means_no_first_screen(conn, site):
    site('[menu]\nhome = ""\n')
    assert mymenu.load_home(conn) == ""
    assert mymenu.load(conn) == list(mymenu.DEFAULT_MENU)             # 키마다 따로 떨어진다


def test_saved_row_wins_even_when_empty(conn, site):
    site('[menu]\ndefault = ["/merge"]\nhome = "/merge"\n')
    mymenu.save(conn, [], home="")                                    # 「모두 빼기」 뒤 저장
    assert tracker.setting_get(conn, mymenu.KEY) == "[]"
    assert mymenu.load(conn) == [] and mymenu.load_home(conn) == ""
    assert mymenu.warm(conn) and ui._MINE == () and not ui.folded() and ui.home_path() == "/issues"   # 지금은 이슈로 합쳤다(#20145 판 2)


def test_saved_menu_without_home_is_not_overridden(conn, site):
    """내 메뉴만 행이 있으면(첫 화면 행 없음) 첫 화면을 고르지 않은 것이다 — 기본 첫 화면이 덮지 않는다."""
    site('[menu]\nhome = "/issues"\n')
    tracker.setting_set(conn, mymenu.KEY, json.dumps(["/issues", "/plan"]))
    assert mymenu.load(conn) == ["/issues", "/plan"] and mymenu.load_home(conn) == ""


def test_saved_home_row_wins(conn, site):
    site('[menu]\nhome = "/merge"\n')
    tracker.setting_set(conn, mymenu.HOME_KEY, "/decisions")
    assert mymenu.load_home(conn) == "/decisions"


@pytest.mark.parametrize("text", [
    '[menu]\ndefault = "/issues"\nhome = 3\nhide = "/keys"\n',
    '[menu]\ndefault = ["/issues", 3]\nhome = "issues"\nhide = [1]\n',
    '[menu]\ndefault = {a = 1}\nhome = ["/issues"]\nhide = {a = 1}\n',
])
def test_bad_site_values_fall_back_with_a_warning(conn, site, capsys, text):
    site(text)
    assert mymenu.load(conn) == list(mymenu.DEFAULT_MENU)
    assert mymenu.load_home(conn) == mymenu.DEFAULT_HOME
    assert mymenu.site_hide() == []
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 3 and all(ln.startswith("[menu] site.toml 의 [menu] ") for ln in lines)
    assert {ln.split()[4] for ln in lines} == {"default", "home", "hide"}


def test_warning_is_printed_once(conn, site, capsys):
    site('[menu]\ndefault = "/issues"\n')
    mymenu.load(conn)
    mymenu.load(conn)
    assert len(capsys.readouterr().err.splitlines()) == 1


def test_save_works_from_the_default_menu(conn):
    """행 없는 첫 저장 — 받는 경로에 지금 메뉴(기본값)가 든다. 되돌리기 값도 기본 메뉴·기본 첫 화면이다. 첫 화면을 안 보내면
    지금 첫 화면(기본값)을 남은 칸일 때만 이어 쓴다 — 저장한 사람이 보던 꼴 그대로다."""
    got = mymenu.save(conn, ["/merge", "/issues"])
    assert got == ["/merge", "/issues"] and (mymenu._PREV, mymenu._PREV_HOME) == (list(mymenu.DEFAULT_MENU), "/issues")
    assert tracker.setting_get(conn, mymenu.HOME_KEY) == "/issues"
    mymenu.save(conn, ["/merge"])
    assert mymenu.load_home(conn) == ""          # 첫 화면이 빠진 내 메뉴 — 행은 빈 값이고 기본값으로 돌아가지 않는다


# ── 숨김 ──

def test_empty_hide_is_a_no_op():
    nav, url, drawer = ui.NAV, ui.MANIFEST_URL, ui.drawer("/issues")
    subnav = dict(ui.SUBNAV)
    assert ui.apply_hidden([]) == [] and ui.apply_hidden(None) == []
    mymenu.apply_site_hide()                     # 사이트 설정 없음
    assert ui.NAV is nav and ui.SUBNAV == subnav and ui.MANIFEST_URL == url and ui.drawer("/issues") == drawer
    assert ui.HIDDEN == frozenset() and ui.hidden_rows() == []


@pytest.mark.parametrize("on, hidden", [("claude", False), ("both", False), ("api", True)])
def test_claude_account_menu_is_hidden_without_claude(conn, monkeypatch, tmp_path, on, hidden):
    helpers.fake_driver(monkeypatch, tmp_path)
    defaults.put(conn, "driver.on", on)
    mymenu.apply_site_hide()
    assert ("/infra/claude" in ui.HIDDEN) is hidden


def test_hide_removes_a_screen_from_every_menu():
    assert "/dashboard" in _paths(hotkeys.screens())
    ui.apply_hidden(["/dashboard"])
    assert "/dashboard" not in _paths(hotkeys.screens())
    assert "/dashboard" not in [p for p, _l, _g in hotkeys.slots()]                 # /keys 표·g 키 칸
    assert all("/dashboard" not in _paths(items) for _g, _l, _i, items in ui.menu_groups())
    first, _loose, groups = ui.fold_layout()
    assert "/dashboard" not in _paths(first) + [p for *_x, items in groups for p in _paths(items)]
    assert 'href="/dashboard"' not in ui.drawer("/issues")                          # 펼친 드로어
    ui.set_mine(["/issues", "/dashboard", "/merge"])
    assert _paths(ui.fold_layout()[0]) == ["/issues", "/merge"]                     # 저장된 숨긴 칸은 그릴 때 건너뛴다
    assert 'href="/dashboard"' not in ui.drawer("/issues") + ui.nav("/issues")      # 접힌 드로어·하단 탭
    assert all(s["url"] != "/dashboard" for s in ui.MANIFEST["shortcuts"])
    assert "/infra" in _paths(ui.NAV)                                               # 묶음은 남은 칸으로 선다


def test_hidden_screen_keeps_its_address_and_shell():
    ui.apply_hidden(["/keys"])
    assert ("/keys", "단축키", "keyboard") in ui.hidden_rows()
    assert "/keys" in _paths(desk.menu_rows())                                      # 데스크톱 셸 허용 목록
    assert ui.subnav("/keys") == ui.NOSUB                                           # 켜질 칸이 없다
    with LiveConsole() as lc:
        st, body = lc.get("/keys")
    assert st == 200
    assert 'class="ditem sub" href="/keys"' not in body and 'href="/keys" data-hk' not in body


def test_hiding_every_item_drops_the_group():
    items = _paths(ui.SUBNAV["/inbox"])          # 플러그인 칸(비서)까지 — 켠 플러그인마다 다르다
    ui.apply_hidden(items)
    assert "/inbox" not in _paths(ui.NAV) and "/inbox" not in ui.SUBNAV
    assert "챙기기" not in ui.nav("/issues")
    assert set(items) <= set(_paths(ui.hidden_rows()))
    assert ui.GROUP["/inbox"] == "/inbox"                                           # 주소의 켜짐 묶음은 그대로


def test_hiding_a_plain_group_drops_its_single_link(monkeypatch):
    monkeypatch.setattr(ui, "NAV", ui.NAV + (("/zz-plain", "맨 묶음", "inbox"),))
    assert "/zz-plain" in _paths(hotkeys.screens())
    ui.apply_hidden(["/zz-plain"])
    assert "/zz-plain" not in _paths(ui.NAV) and ("/zz-plain", "맨 묶음", "inbox") in ui.hidden_rows()


def test_now_and_settings_cannot_be_hidden(capsys, site):
    assert ui.apply_hidden(["/", "/issues", "/settings", "/batch"]) == ["/", "/issues", "/settings"]
    assert "/issues" in _paths(ui.NAV) and "/settings" in _paths(hotkeys.screens())   # 지금은 이슈로 합쳤다(#20145 판 2)
    assert "/batch" not in _paths(hotkeys.screens())
    site('[menu]\nhide = ["/settings"]\n')
    mymenu.apply_site_hide()
    err = capsys.readouterr().err
    assert "숨길 수 없는" in err and "/settings" in err


def test_hide_is_idempotent():
    ui.apply_hidden(["/batch", "/retention"])
    nav, subnav, rows, url = ui.NAV, dict(ui.SUBNAV), ui.hidden_rows(), ui.MANIFEST_URL
    ui.apply_hidden(["/batch", "/retention"])
    ui.apply_hidden(["/retention"])
    assert (ui.NAV, ui.SUBNAV, ui.hidden_rows(), ui.MANIFEST_URL) == (nav, subnav, rows, url)


def test_site_hide_reads_the_section(site):
    site('[menu]\nhide = ["/batch", "/batch", "/zz-off"]\n')
    assert mymenu.site_hide() == ["/batch", "/zz-off"]
    mymenu.apply_site_hide()
    assert "/batch" not in _paths(hotkeys.screens()) and "/zz-off" in ui.HIDDEN    # 꺼진 플러그인 화면도 받아 둔다


def test_registering_a_hidden_screen_again_is_skipped():
    """`__main__` 콘솔의 두 번째 `import console` 이 등록을 다시 돌아도 숨긴 칸을 되살리거나 「이미 메뉴에 있다」로 걸리지 않는다."""
    ui.apply_hidden(["/dashboard"])
    it = types.SimpleNamespace(group="/infra", path="/dashboard", label="대시보드", icon="data_saver_off",
                               hotkey="9", after="/infra", tab="")
    ui.check_menu_items([it])
    ui.add_menu_items([it])
    assert "/dashboard" not in _paths(hotkeys.screens())


def test_saved_hidden_path_still_saves(conn):
    tracker.setting_set(conn, mymenu.KEY, json.dumps(["/issues", "/batch"]))
    ui.apply_hidden(["/batch"])
    assert mymenu.save(conn, ["/batch", "/issues"]) == ["/batch", "/issues"]       # 지금 저장값에 든 경로는 받는다
    ui.apply_hidden(["/retention"])
    with pytest.raises(ValueError, match="모르는 화면"):
        mymenu.save(conn, ["/issues", "/retention"])                               # 숨긴 화면은 새로 고르지 못한다


# ── 기동 차례 ──

def test_warm_order_hides_before_warming(monkeypatch):
    calls = []
    monkeypatch.setattr(mymenu, "apply_site_hide", lambda: calls.append("hide"))
    monkeypatch.setattr(mylinks, "warm", lambda: calls.append("mylinks"))
    monkeypatch.setattr(hotkeys, "warm", lambda: calls.append("hotkeys"))
    monkeypatch.setattr(mymenu, "warm", lambda: calls.append("mymenu"))
    prebuild_worker.warm()
    assert calls == ["hide", "mylinks", "hotkeys", "mymenu"]


def test_console_main_hides_before_warming(monkeypatch, _no_console_threads):
    from test_indexer import _run_main
    calls = _no_console_threads                  # 기동이 띄운 스레드 이름이 쌓이는 목록에 같이 적는다
    monkeypatch.setattr(console.mymenu, "apply_site_hide", lambda: calls.append("hide"))
    monkeypatch.setattr(console.mymenu, "warm", lambda: calls.append("mymenu"))
    _run_main(monkeypatch)                       # 단축키 데우기는 이 도구가 막는다
    assert calls.count("hide") == 1 and calls[0] == "hide"                          # 색인기·짓기보다 먼저
    assert calls.index("hide") < calls.index("search-indexer") < calls.index("mymenu")
