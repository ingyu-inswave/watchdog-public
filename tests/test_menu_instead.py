"""메뉴의 「대신」 등록(이슈 #20686) — 두 플러그인이 같은 자리와 글쇠를 바랄 때 핵심이 한쪽만 세운다.

`reg.menu(..., instead=<대신할 경로>)` 는 바라는 글쇠를 차지하지 않은 채 실리고, 플러그인을 다 싣고 사이트 숨김까지 건 뒤
`ui.settle_instead()`(기동 길은 `mymenu.apply_site_hide`)가 정리한다. 대신할 화면이 서 있으면 대신이 걷히고(주소와 검색은 남는다),
없거나 숨었으면 대신이 서서 글쇠를 받는다. 저장된 자리(내 메뉴·첫 화면·「도구 모두」 차례)는 서는 쪽이 이어받는다.
단계 지도는 숨은 화면도 메뉴 행으로 받으므로(`desk.menu_rows`) 짝을 따로 듣는다(`stages.set_stands`)."""
import json
import re
import sys

import pytest

import console  # noqa: F401 — 플러그인 메뉴까지 실린 모집단으로 잰다
import defaults
import desk
import helpers
import hotkeys
import keys_page
import mymenu
import mymenu_page
import namesrc
import palette
import people
import plugin_registry
import sitecfg
import stages
import stageshell
import tracker
import ui

API, ACCT = "/infra/api", "/infra/claude"
ROWS = {"aa20686": f"    reg.menu('/infra', '{API}', 'API 모델', 'memory', after='/batch', hotkey='q', tab='API', instead='{ACCT}')\n",
        "bb20686": f"    reg.menu('/infra', '{ACCT}', 'Claude 계정', 'person', after='/batch', hotkey='q')\n"}


@pytest.fixture(autouse=True)
def _restore(monkeypatch):
    for name in ("NAV", "HIDDEN", "_HIDDEN_ROWS", "STANDS", "_STOOD_DOWN"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    for name in ("SUBNAV", "DRAWER_EXTRA", "GROUP", "HOTKEY_DEFAULTS", "TAB_LABELS", "_INSTEAD"):
        monkeypatch.setattr(ui, name, dict(getattr(ui, name)))
    monkeypatch.setattr(ui, "_HK", {"map": dict(ui.hotkeys()), "on": True, "promo": True})
    monkeypatch.setattr(stages, "_STANDS", stages._STANDS)
    for name, value in (("_PREV", None), ("_PREV_HOME", ""), ("_PREV_TOOLS", mymenu.KEEP), ("_PREV_NAMES", mymenu.KEEP),
                        ("_WARNED", set())):
        monkeypatch.setattr(mymenu, name, value)
    monkeypatch.setattr(plugin_registry, "MENU_OWNER", dict(plugin_registry.MENU_OWNER))
    monkeypatch.setattr(sys, "path", list(sys.path))


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def load(tmp_path):
    """가짜 플러그인을 진짜 싣기 길로 싣는다. 이름 차례라 대신(`aa…`)이 계정(`bb…`)보다 먼저다."""
    def put(*names):
        root = tmp_path / "plugins"
        for name in names:
            (root / name).mkdir(parents=True, exist_ok=True)
            (root / name / "plugin.py").write_text("def register(reg):\n" + ROWS[name], encoding="utf-8")
        host = plugin_registry.Host(route=None, tables={}, check_menu=ui.check_menu_items, add_menu=ui.add_menu_items)
        try:
            got = plugin_registry.load_all(host, plugins_dir=str(root), env={"WATCHDOG_PLUGIN_PATH": ""}, configured=None)
        finally:
            for name in names:
                sys.modules.pop("wdplugin_" + name, None)
        assert [r.state for r in got] == ["loaded"] * len(names), got
    return put


@pytest.fixture
def both(load):
    load("aa20686", "bb20686")
    mymenu.apply_site_hide()


@pytest.fixture
def api_only(load):
    load("aa20686")
    mymenu.apply_site_hide()


@pytest.fixture
def api_driver(load, conn, monkeypatch, tmp_path):
    """둘 다 실렸지만 설정 「구동기」가 API 뿐이라 계정 화면이 숨는다."""
    load("aa20686", "bb20686")
    helpers.fake_driver(monkeypatch, tmp_path)
    defaults.put(conn, "driver.on", "api")
    mymenu.apply_site_hide()


def _screens():
    return [p for p, _l, _g in hotkeys.screens()]


def _found(conn, path):
    """검색 창과 팔레트가 그 화면을 내는 수."""
    return ([s["path"] for s in palette.items(conn)["screens"]].count(path),
            [i.key for i in namesrc.screen_items()].count(f"a:{path}"))


def _put(conn, key, value):
    people.pref_set(conn, key, None, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
    conn.commit()
    assert mymenu.warm(conn)


# ── 갈래 넷 ──

def test_both_loaded_keeps_the_account_screen(both, conn):
    assert ACCT in _screens() and API not in _screens()
    assert ui.STANDS == {API: ACCT}
    assert hotkeys.factory()[ACCT] == "q" and ui.hotkeys()[ACCT] == "q" and not ui.hotkeys().get(API)
    label = ui.group_label_of(API)
    assert label and hotkeys.search_only() == [("/usage", "토큰 사용량", ui.group_label_of("/usage")), (API, "API 모델", label)]
    assert _found(conn, API) == (1, 1) and _found(conn, ACCT) == (1, 1)
    rows = desk.menu_rows()
    assert (API, "API 모델", "memory") in rows                         # 데스크톱 셸은 숨은 쪽 주소도 칸으로 연다
    st = stages.of(API, rows)
    assert (st.level, st.parent, st.parent_label, st.name) == (2, ACCT, "Claude 계정", "API 모델")
    assert stages.chain(API, rows) == (ACCT, API)
    assert stages.usage_parent(rows) == (ACCT, "Claude 계정")


def test_api_alone_takes_the_seat_and_the_letter(api_only, conn):
    assert API in _screens() and ui.STANDS == {ACCT: API}
    assert hotkeys.factory()[API] == "q" and ui.hotkeys()[API] == "q"
    assert hotkeys.load(conn)[0][API] == "q"
    assert API not in [p for p, _l, _g in hotkeys.search_only()] and _found(conn, API) == (1, 1)
    rows = desk.menu_rows()
    assert stages.of(API, rows).level == 1
    assert stages.usage_parent(rows) == (API, "API 모델")
    assert f'href="{API}" data-hk="q"' in ui.drawer("/issues")


def test_without_claude_the_api_screen_stands(api_driver, conn):
    assert API in _screens() and ACCT not in _screens() and ui.STANDS == {ACCT: API}
    assert hotkeys.factory()[API] == "q" and ui.hotkeys()[API] == "q" and ACCT not in ui.hotkeys()
    assert hotkeys.validate(hotkeys.factory()) == []
    assert _found(conn, ACCT) == (0, 0) and _found(conn, API) == (1, 1)
    rows = desk.menu_rows()
    assert ACCT in [p for p, _l, _i in rows]                           # 숨은 쪽도 주소는 열린다
    assert (stages.of(ACCT, rows).level, stages.of(ACCT, rows).parent) == (2, API)
    assert stages.usage_parent(rows) == (API, "API 모델")


def test_without_an_instead_nothing_changes(conn, monkeypatch):
    monkeypatch.setattr(ui, "_INSTEAD", {})

    def shot():
        rows = desk.menu_rows()
        return (json.dumps(stages.table(rows, stageshell.tab_roots()), ensure_ascii=False), hotkeys.screens(), hotkeys.search_only(),
                keys_page.render_page("tok"), ui.drawer("/issues"), ui.nav("/issues"), rows, dict(ui.HOTKEY_DEFAULTS), ui.hotkeys(),
                ui.MANIFEST_URL, ui.menu_ver())
    before = shot()
    ui.settle_instead()
    assert ui.STANDS == {} and shot() == before


# ── 정리의 성질 ──

@pytest.mark.parametrize("case", ["both", "api_only", "api_driver"])
def test_settling_twice_is_the_same(case, request, conn):
    request.getfixturevalue(case)
    hotkeys.warm(conn)

    def shot():
        return (ui.NAV, dict(ui.SUBNAV), ui.HIDDEN, ui.hidden_rows(), dict(ui.STANDS), dict(stages._STANDS), dict(ui.HOTKEY_DEFAULTS),
                dict(ui.hotkeys()), hotkeys.search_only(), ui.MANIFEST_URL)
    before = shot()
    ui.settle_instead()
    mymenu.apply_site_hide()
    assert shot() == before


@pytest.mark.parametrize("case", ["both", "api_only", "api_driver"])
def test_registering_again_after_settling_changes_nothing(case, request):
    """운영 콘솔은 `__main__` 이라 `import console` 이 등록을 한 번 더 돈다 — 정리 뒤에 돌아도 되살리거나 꺼지지 않는다."""
    request.getfixturevalue(case)
    before = (dict(ui.SUBNAV), dict(ui.HOTKEY_DEFAULTS), dict(ui.hotkeys()))
    items = [plugin_registry.MenuItem("/infra", API, "API 모델", "memory", "/batch", "q", "API", ACCT)]
    if case != "api_only":
        items.append(plugin_registry.MenuItem("/infra", ACCT, "Claude 계정", "person", "/batch", "q"))
    for it in items:
        ui.check_menu_items([it])
        ui.add_menu_items([it])
    assert (dict(ui.SUBNAV), dict(ui.HOTKEY_DEFAULTS), dict(ui.hotkeys())) == before


@pytest.mark.parametrize("names", [("aa20686", "bb20686"), ("aa20686",)])
def test_site_hide_wins(load, names, tmp_path, monkeypatch, conn):
    site = tmp_path / "site.toml"
    site.write_text(f'[menu]\nhide = ["{API}"]\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    load(*names)
    mymenu.apply_site_hide()
    assert API not in _screens() and _found(conn, API) == (0, 0)       # 사이트가 숨긴 화면은 검색에도 없다
    assert (ACCT in _screens()) is (len(names) == 2)
    assert ui.STANDS == ({API: ACCT} if len(names) == 2 else {})


def test_a_taken_letter_leaves_the_stand_in_blank(load):
    ui.add_menu_items([plugin_registry.MenuItem("/infra", "/zz-q", "엑스", "label", "/batch", "q")])
    load("aa20686")
    mymenu.apply_site_hide()
    assert API in _screens() and hotkeys.factory()[API] == "" and hotkeys.factory()["/zz-q"] == "q"


@pytest.mark.parametrize("more", [dict(instead="infra/claude"), dict(instead=API), dict(instead=None), dict(hotkey="g")])
def test_bad_instead_is_refused(more):
    row = dict(group="/infra", path=API, label="API 모델", icon="memory", after="/batch", hotkey="q", instead=ACCT)
    with pytest.raises(ValueError, match=API):
        ui.check_menu_items([plugin_registry.MenuItem(**{**row, **more})])


# ── 단계 지도 — 서버와 브라우저 표가 같다 ──

def _info(m, url):
    """껍데기 스크립트 `P.mapInfo` 와 같은 차례의 해석."""
    p = re.split(r"[?#]", url)[0] or "/"
    if p in m["roots"]:
        return 1, "", m["roots"][p]
    for pat, level, parent, tab in m["rules"]:
        hit = re.search(pat, p)
        if hit:
            return level, parent.replace("$1", hit.group(1) if hit.groups() else ""), tab
    best = max((r for r in m["roots"] if r != "/" and p.startswith(r + "/")), key=len, default=None)
    return (2, best, m["roots"][best]) if best else tuple(m["other"])


@pytest.mark.parametrize("case", ["both", "api_only", "api_driver"])
@pytest.mark.parametrize("seat", [API, ACCT])
def test_the_browser_table_agrees_with_of(case, seat, request, conn):
    request.getfixturevalue(case)
    _put(conn, mymenu.KEY, ["/issues", seat])                          # 하단 탭 뿌리에 그 자리를 세운다
    rows, m = desk.menu_rows(), stageshell.stage_map()
    stand = API if case != "both" else ACCT
    assert stand in m["tabs"]
    for path in [p for p, _l, _i in rows] + [API, ACCT, API + "/x", ACCT + "/x/y", "/infra/apix", "/usage", "/infra/zz"]:
        st, chain = stages.of(path, rows), stages.chain(path, rows)
        assert _info(m, path + "?q=1#f") == (st.level, st.parent, chain[0] if chain[0] in m["tabs"] else "menu"), path


# ── 저장된 자리 ──

@pytest.mark.parametrize("case, saved, want", [
    ("api_only", ["/issues", ACCT], ["/issues", API]),
    ("api_driver", ["/issues", ACCT], ["/issues", API]),
    ("both", ["/issues", API], ["/issues", ACCT]),
    ("both", [API, "/issues", ACCT], [ACCT, "/issues"]),
    ("api_only", [API, "/issues", ACCT], [API, "/issues"])])
def test_a_saved_seat_goes_to_the_one_that_stands(case, saved, want, request, conn):
    request.getfixturevalue(case)
    _put(conn, mymenu.KEY, saved)
    assert [p for p, _l, _i in ui._mine_first()] == want
    assert ui._MINE == tuple(saved)                                    # 저장값은 그대로 — 되돌아가면 제 화면이 다시 선다


def _render(tmp_path):
    return mymenu_page.render_page("tok", {}, str(tmp_path / "none.log"))


@pytest.mark.parametrize("case, old, new", [("api_only", ACCT, API), ("api_driver", ACCT, API), ("both", API, ACCT)])
def test_the_editor_shows_and_keeps_the_seat(case, old, new, request, conn, tmp_path):
    """고치기 화면이 서는 쪽을 「플러그인 꺼짐」으로 세우지 않고, 그대로 저장해도 자리·첫 화면·「도구 모두」 차례가 남는다."""
    request.getfixturevalue(case)
    _put(conn, mymenu.HOME_KEY, old)
    _put(conn, mymenu.KEY, ["/issues", old])
    assert ui.home_path() == new
    html = _render(tmp_path)
    assert "플러그인 꺼짐" not in html
    assert f'data-saved="{ui.esc(json.dumps(["/issues", new]))}"' in html and f'data-home="{new}"' in html
    assert mymenu_page.handle_save({"p": ["/issues", new], "n": ["2"], "home": [new]}) == (200, "ok")
    assert mymenu.load(conn) == ["/issues", new] and ui.home_path() == new
    # 저장 뒤 「되돌리기」는 옛 글을 그대로 보낸다
    assert mymenu_page.handle_save({"p": ["/issues", old], "n": ["2"], "home": [old]}) == (200, "ok")
    assert ui.home_path() == new
    # 첫 화면 칸이 없는 저장(옛 화면)도 이어받은 첫 화면을 풀지 않는다
    mymenu.save(conn, ["/issues", new])
    assert mymenu.load_home(conn) == new


@pytest.mark.parametrize("case, old, new", [("api_only", ACCT, API), ("both", API, ACCT)])
def test_the_tools_seat_follows_too(case, old, new, request, conn):
    request.getfixturevalue(case)
    _put(conn, mymenu.TOOLS_KEY, {"order": [["/docs", [old, "/docs"]]], "hide": []})
    docs = next(items for g, _l, _i, items in ui.tools_groups() if g == "/docs")
    paths = [x[0] for x in docs]
    assert paths.index(new) + 1 == paths.index("/docs")                # 저장된 그 자리(다른 칸은 제 규칙대로 선다)
    assert sum(x[0] == new for _g, _l, _i, items in ui.tools_groups() for x in items) == 1


def test_tab_slots_count_the_seat(api_only):
    """이름 겹침 검사의 앞 넷(하단 탭 칸)은 그려지는 넷과 같다."""
    assert mymenu.tab_slots(["/issues", ACCT, "/merge", "/decisions", "/infra"]) == ["/issues", API, "/merge", "/decisions"]


# ── 조각 자리 ──

def test_fragment_slots_are_open():
    assert {"accounts.section", "usage.real", "usage.told"} <= set(plugin_registry.FRAGMENT_SLOTS)
    reg = plugin_registry.Reg("x")
    reg.fragment("accounts.section", lambda token: None)
    reg.fragment("usage.real", lambda since, until, iid, label: "")
    reg.fragment("usage.told", lambda conn, bgs: set())
