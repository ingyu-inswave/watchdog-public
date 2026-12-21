"""「도구 모두」 차례와 숨김(이슈 #20252) — 사람 설정 `menu.tools` 의 왕복, 메뉴가 그 차례·숨김으로 서는지, 사이트 숨김이 먼저인지,
고치기 화면이 행·숨긴 화면 카드·기본 자리를 그리는지, 저장 요청의 `tools` 칸, JS 순수 함수.

캐시(`ui._MINE`·`ui._TOOLS`)와 사이트 숨김이 바꾸는 모듈 값은 픽스처가 사본으로 갈아 두고 되돌린다."""
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import config  # noqa: E402
import console  # noqa: E402,F401 — 플러그인 메뉴까지 실린 모집단으로 잰다
import hotkeys  # noqa: E402
import menu_days  # noqa: E402
import mymenu  # noqa: E402
import mymenu_page  # noqa: E402
import people  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402

MINE = ["/issues", "/merge"]
ROW = r'<li class="mm-row[^"]*" data-p="([^"]+)"'


@pytest.fixture(autouse=True)
def _restore(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    for name in ("_MINE", "_HOME", "_TOOLS", "MANIFEST", "MANIFEST_URL", "NAV", "HIDDEN", "_HIDDEN_ROWS"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    monkeypatch.setattr(ui, "SUBNAV", dict(ui.SUBNAV))
    monkeypatch.setattr(ui, "DRAWER_EXTRA", dict(ui.DRAWER_EXTRA))
    for name, val in (("_PREV", None), ("_PREV_HOME", ""), ("_PREV_TOOLS", mymenu.KEEP)):
        monkeypatch.setattr(mymenu, name, val)
    st = {"state": "ok", "days": {}, "lo": "2026-11-11", "hi": "2026-12-10", "at": "2026-12-11 09:00", "err": None}
    monkeypatch.setattr(menu_days, "state", lambda log_path, today=None: st)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _group(groups, gpath):
    return [p for g, _l, _i, items in groups if g == gpath for p, _lb, _ic in items]


def _order(**moves):
    """기본 묶음 차례에서 `moves`(경로 → (묶음, 차례))만 옮긴 전체 차례 — 고치기 화면이 보내는 꼴(묶음마다 모든 칸)."""
    groups = {g: [p for p, _lb, _ic in items if p not in ui.NO_FIRST_TIER] for g, _l, _i, items in ui.menu_groups()}
    for p, (g, at) in moves.items():
        for ps in groups.values():
            if p in ps:
                ps.remove(p)
        groups[g].insert(at, p)
    return [[g, ps] for g, ps in groups.items()]


def _tools_rows(conn):
    raw = people.pref_get(conn, mymenu.TOOLS_KEY, None, None)
    return None if raw is None else json.loads(raw)


def _drawer_tool_paths(html):
    """접힌 드로어의 「도구 모두」 안 줄(`tfold`) 경로와 묶음 머리를 화면 차례로."""
    return re.findall(r'class="dsect tfold" data-g="[^"]*">([^<]+)<|class="ditem sub tfold[^"]*" href="([^"]+)"', html)


def _first_rows(html):
    """드로어 첫 단 줄(`sub`·`tfold` 없는 `ditem`) 경로."""
    return re.findall(r'<a class="ditem(?: on)?" href="([^"]+)"', html)


def _drawer_seq(html):
    return [h or p for h, p in _drawer_tool_paths(html)]


# ── 사람 설정 왕복 ────────────────────────────────────────────────────────────

def test_save_and_load_round_trip(conn):
    tools = {"order": _order(**{"/code": ("/issues", 0), "/batch": ("/docs", 0)}), "hide": ["/dashboard"]}
    mymenu.save(conn, MINE, None, tools)
    assert _tools_rows(conn) == tools
    order, hide, _names, _gone = mymenu.load_tools(conn)
    assert order == [(g, ps) for g, ps in tools["order"]] and hide == ["/dashboard"]
    assert ui.tools_hidden() == {"/dashboard"}                       # 저장이 캐시를 갈아 끼운다
    # 다른 프로세스가 띄운 것처럼 캐시를 비우고 데우면 같은 값이다
    ui.set_tools((), ())
    assert mymenu.warm(conn) and ui.tools_hidden() == {"/dashboard"}
    assert _group(ui.tools_groups(), "/docs")[0] == "/batch" and _group(ui.tools_groups(), "/issues")[0] == "/code"
    # KEEP(내 메뉴만 저장)은 행을 그대로 둔다 — 되돌리기 값도 싣지 않는다
    mymenu.save(conn, ["/issues"])
    assert _tools_rows(conn) == tools and mymenu._PREV_TOOLS is mymenu.KEEP
    # None 은 행을 지운다(기본 차례로) — 되돌리기 값은 지우기 전 글
    mymenu.save(conn, ["/issues"], None, None)
    assert _tools_rows(conn) is None and json.loads(mymenu._PREV_TOOLS) == tools
    assert ui.tools_hidden() == frozenset() and ui.tools_groups() == ui.menu_groups()


def test_load_is_lenient(conn):
    for raw in ("{broken", "[]", '{"order": 3, "hide": "x"}', '{"order": [["/issues"], [1, []], ["/docs", ["/docs", 7]]]}'):
        people.pref_set(conn, mymenu.TOOLS_KEY, None, raw)
        order, hide, _names, _gone = mymenu.load_tools(conn)
        assert hide == [] and all(isinstance(g, str) and all(isinstance(p, str) for p in ps) for g, ps in order), raw
    assert mymenu.load_tools(conn) == ([("/docs", ["/docs"])], [], {}, [])


@pytest.mark.parametrize("tools,why", [
    ({"order": [["/nope", ["/plan"]]], "hide": []}, "모르는 묶음"),
    ({"order": [["/issues", ["/plan"]], ["/docs", ["/plan"]]], "hide": []}, "겹친 경로"),
    ({"order": [["/issues", ["/plan"]], ["/issues", []]], "hide": []}, "겹친 묶음"),
    ({"order": [["/issues", ["/zz-none"]]], "hide": []}, "모르는 화면"),
    ({"order": [], "hide": ["/issues"]}, "숨길 수 없는 화면"),
    ({"order": [], "hide": ["/settings"]}, "숨길 수 없는 화면"),
    ({"order": [], "hide": ["/plan", "/plan"]}, "숨김 목록"),
    ({"order": [["/issues"]], "hide": []}, "묶음 꼴"),
    ({"order": [], "hide": [], "x": 1}, "꼴이 아니다"),
    (["/plan"], "꼴이 아니다"),
])
def test_save_is_strict_and_writes_nothing(conn, tools, why):
    with pytest.raises(ValueError, match=why):
        mymenu.save(conn, MINE, None, tools)
    assert people.pref_get(conn, mymenu.KEY, None, None) is None          # 내 메뉴도 안 썼다
    assert _tools_rows(conn) is None


def test_save_route_takes_the_tools_field(conn):
    tools = {"order": [["/issues", ["/plan", "/code"]]], "hide": ["/batch"]}
    f = {"token": ["T"], "n": ["2"], "p": MINE, "tools": [json.dumps(tools)]}
    assert mymenu_page.handle_save(f) == (200, "ok") and _tools_rows(conn) == tools
    assert mymenu_page.handle_save({"token": ["T"], "n": ["2"], "p": MINE}) == (200, "ok") and _tools_rows(conn) == tools
    assert mymenu_page.handle_save({**f, "tools": ["{깨짐"]}) == (400, "「도구 모두」 꼴이 깨졌다")
    assert mymenu_page.handle_save({**f, "tools": ['{"order": [], "hide": ["/issues"]}']}) == (400, "숨길 수 없는 화면: /issues")
    assert mymenu_page.handle_save({**f, "tools": [""]}) == (200, "ok") and _tools_rows(conn) is None


# ── 메뉴가 그 차례·숨김으로 선다 ──────────────────────────────────────────────

def test_drawer_follows_person_order_group_move_and_hide():
    ui.set_mine(MINE)
    base = _drawer_seq(ui.drawer("/issues"))
    assert "/plan" in base and "/batch" in base and "/dashboard" in base
    ui.set_tools(_order(**{"/code": ("/issues", 0), "/batch": ("/docs", 0)}), ["/dashboard"])
    seq = _drawer_seq(ui.drawer("/issues"))
    work = seq[seq.index("업무 묶음") + 1:seq.index("기록 묶음")]
    assert work[:2] == ["/code", "/plan"]       # 첫 단(/issues 와 그 뒤 자동 자리 /talk·/field, 이슈 #20544·#20243 판단 5)을 뺀 차례 — /code 를 맨 앞으로 옮겼다
    assert _first_rows(ui.drawer("/issues")) == ["/issues", "/talk", "/field", "/merge"]
    assert "/decisions" in work and "/sessions" in work                       # 고치기 화면 밖 칸(/sessions)도 제 묶음에 남는다
    rec = seq[seq.index("기록 묶음") + 1:seq.index("챙기기 묶음")]
    assert rec[0] == "/batch"                                                 # 시스템 → 기록 묶음으로 옮겼다
    sysg = seq[seq.index("시스템 묶음") + 1:]
    assert "/batch" not in sysg
    assert "/dashboard" not in seq                                            # 숨긴 화면은 「도구 모두」에 없다
    # 숨김은 메뉴에서만 — 화면 목록(/keys·팔레트·검색)·g 키·주소는 그대로다
    assert "/dashboard" in [p for p, _l, _g, _f in ui.fold_screens()]
    assert "/dashboard" in [p for p, _l, _g in hotkeys.screens()]
    assert "/dashboard" in ui.GROUP
    # 내 메뉴에 고른 화면은 숨겨도 첫 단에 선다(숨김은 「도구 모두」 몫)
    ui.set_tools([], ["/merge"])
    assert [p for p, _l, _i in ui.fold_layout(drop_hidden=True)[0]] == MINE
    # 「도구 모두」에서 숨긴 기술지원은 「이슈」 뒤 자동 자리에도 안 선다(이슈 #20243 판단 5) — 사람이 숨긴 것을 메뉴가 되살리지 않는다
    ui.set_tools([], ["/field"])
    html = ui.drawer("/issues")
    assert _first_rows(html) == [MINE[0], "/talk", *MINE[1:]] and "/field" not in _drawer_seq(html)
    # 대화(이슈 #20544 판단 2)도 같다 — 숨긴 쪽만 안 서고 기술지원은 그대로 선다
    ui.set_tools([], ["/talk"])
    html = ui.drawer("/issues")
    assert _first_rows(html) == [MINE[0], "/field", *MINE[1:]] and "/talk" not in _drawer_seq(html)


def test_new_screen_not_in_order_keeps_its_default_neighbour():
    """차례에 없는 칸(새로 켠 화면 등)은 기본 차례의 앞 칸 바로 뒤에 선다."""
    items = _group(ui.menu_groups(), "/infra")
    at = items.index("/batch")
    ui.set_tools([("/infra", [p for p in reversed(items) if p != "/batch"])], [])
    got = _group(ui.tools_groups(), "/infra")
    assert got.index("/batch") == got.index(items[at - 1]) + 1


def test_site_hide_wins_over_person_order_and_editor():
    ui.apply_hidden(["/dashboard"])
    ui.set_mine(MINE)
    ui.set_tools([("/infra", ["/dashboard", "/batch"])], ["/dashboard"])
    assert "/dashboard" not in _group(ui.tools_groups(), "/infra")
    assert 'href="/dashboard"' not in ui.drawer("/issues")
    html = mymenu_page.render_page("T", {}, "/nonexistent-ops.log")
    assert "/dashboard" not in re.findall(ROW, html)                         # 고치기 화면도 내놓지 않는다
    assert '<ul class="mm-list" data-list="hidden" aria-label="숨긴 화면" hidden>' in html


# ── 고치기 화면 ───────────────────────────────────────────────────────────────

def _render(q=None):
    return mymenu_page.render_page("T", q or {}, "/nonexistent-ops.log")


def _row(html, path):
    at = html.rindex("<li", 0, html.index(f'data-p="{path}"'))
    return html[at:html.index("</li>", at)]


def test_editor_rows_carry_person_and_default_slots():
    ui.set_mine(MINE)
    html = _render()
    assert ' hidden>' in re.search(r'<div class="mm-tfoot"[^>]*>', html).group(0)   # 기본 차례면 「기본 차례로」가 숨는다
    plan = _row(html, "/plan")
    g, i = re.search(r'data-i="(\d+)" data-g="([^"]+)"', plan).group(2, 1)
    assert (g, i) == re.search(r'data-dg="([^"]+)" data-di="(\d+)"', plan).group(1, 2)
    assert f'data-group="/issues" data-gl="업무"' in html
    # 사람 차례 — /batch 를 기록 묶음 맨 앞으로, /dashboard 숨김
    ui.set_tools(_order(**{"/batch": ("/docs", 0)}), ["/dashboard"])
    html = _render()
    assert ' hidden' not in re.search(r'<div class="mm-tfoot"[^>]*>', html).group(0)
    rec = html[html.index('data-group="/docs"'):]
    rec = rec[:rec.index("</ul>")]
    assert re.findall(ROW, rec)[0] == "/batch"
    batch = _row(html, "/batch")
    assert 'data-g="/docs" data-gl="기록"' in batch and 'data-dg="/infra"' in batch
    rest = html[html.index('data-card="rest"'):html.index('data-card="hidden"')]
    hidden = html[html.index('data-card="hidden"'):]
    assert "/dashboard" not in re.findall(ROW, rest) and re.findall(ROW, hidden) == ["/dashboard"]
    assert f'<span class="badge mm-hbadge">1칸</span>' in hidden
    assert f'data-act="show" aria-label="대시보드 도구 모두에 되살리기">{mymenu_page.SHOW_BTN}</button>' in hidden
    assert ' hidden' in re.search(r'<p class="mm-hempty"[^>]*>', html).group(0)
    # 모든 화면은 세 목록 가운데 한 곳에 한 번만
    rows = re.findall(ROW, html)
    assert len(rows) == len(set(rows))


def test_hide_item_only_for_screens_that_can_be_hidden():
    html = _render()
    assert mymenu_page.HIDE_MI in _row(html, "/plan")
    assert mymenu_page.HIDE_MI not in _row(html, "/issues") and mymenu_page.HIDE_MI not in _row(html, "/settings")
    # 같은 행 HTML — 세 목록 어디서든 넣기·빼기·되살리기 단추와 행 메뉴가 다 있고 CSS 가 가른다
    r = _row(html, "/plan")
    assert all(f'data-act="{a}"' in r for a in ("in", "out", "show", "hide", "home")) and 'class="mm-hdl"' in r


def test_css_shows_handles_and_menu_in_the_tool_groups():
    css = ui.MYMENU_CSS
    assert ".mm-list[data-group] .mm-hdl" not in css and ".mm-list[data-group] .rowmenu" not in css
    assert ".mm-list[data-group] [data-act=out]{visibility:hidden}" in css
    assert ".mm-list[data-list=hidden] [data-act=show]{display:inline-flex" in css


def test_toast_carries_previous_tools_only_when_the_save_changed_them(conn):
    mymenu.save(conn, MINE)
    toast = _render({"saved": ["1"]})
    assert "data-prev=" in toast and 'data-prev-tools="' not in toast
    mymenu.save(conn, MINE, None, {"order": [], "hide": ["/batch"]})
    assert 'data-prev-tools=""' in _render({"saved": ["1"]})                 # 전에는 행이 없었다 — 되돌리기가 지운다
    mymenu.save(conn, MINE, None, {"order": [], "hide": ["/plan"]})
    prev = re.search(r'data-prev-tools="([^"]*)"', _render({"saved": ["1"]})).group(1)
    assert json.loads(prev.replace("&quot;", '"')) == {"order": [], "hide": ["/batch"]}


# ── JS 순수 함수 ──────────────────────────────────────────────────────────────

def test_js_body_messages_and_between():
    js = ui.MYMENU_JS
    for text in (mymenu_page.TOOLS_RESET, "data-dg", "data-di", "tools-reset"):
        assert text in js or text in mymenu_page.TOOLS_RESET, text
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    src = ("var W = {}; (new Function('window', %s))(W); var M = W._mymenu;"
           "console.log(JSON.stringify([M.body('t',['/a'],'', '{\"order\":[]}'), M.body('t',['/a'],'', ''), M.body('t',['/a']),"
           " M.msgHide('대시보드').short, M.msgShow('대시보드','시스템').long, M.msgGroup('배치','기록').short,"
           " M.between(null,null), M.between(null,3), M.between(4,null), M.between(2,3)]))" % json.dumps(js))
    p = subprocess.run([node, "-"], input=src, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got[0] == "token=t&n=1&p=%2Fa&home=&tools=%7B%22order%22%3A%5B%5D%7D"
    assert got[1] == "token=t&n=1&p=%2Fa&home=&tools=" and "tools" not in got[2]
    assert got[3] == "대시보드를 숨겼다"
    assert got[4] == "「대시보드」를 「도구 모두」 시스템 묶음으로 되살렸다. 저장 전"
    assert got[5] == "배치를 기록 묶음으로"
    assert got[6:] == [0, 2.5, 4.5, 2.5]


def test_unfolded_drawer_follows_person_order_and_hide():
    """내 메뉴가 비어 펼친 드로어도 사람 차례·숨김을 따른다(이슈 #20252 리뷰). 사람 값이 없으면 종전 그대로다."""
    ui.set_mine(())
    assert not ui.folded()
    base = ui.drawer("/issues")
    ui.set_tools((), ())
    assert ui.drawer("/issues") == base                                       # 사람 값 없음 — 글자 하나까지 같다
    ui.set_tools(_order(**{"/batch": ("/docs", 0)}), ["/dashboard"])
    html = ui.drawer("/issues")
    seq = re.findall(r'class="dsect" data-g="([^"]+)"|class="ditem sub[^"]*" href="([^"]+)"', html)
    seq = [g or p for g, p in seq]
    assert 'href="/dashboard"' not in html                                    # 숨긴 화면은 없다
    heads = re.findall(r'class="dsect" data-g="([^"]+)"', html)              # 머리 data-g 는 묶음의 하단 탭 주소(`group_root`)다
    rec = heads[[g for g, _l, _i in ui.NAV].index("/docs")]
    docs = seq[seq.index(rec) + 1:]
    assert docs[0] == "/batch"                                                # 기록 묶음 맨 앞으로 옮겼다
    infra = seq[seq.index("/infra") + 1:]
    assert "/batch" not in infra


def test_editor_marks_hidden_rows_and_keeps_hide_entries_it_cannot_show():
    """숨긴 채 내 메뉴에 고른 행은 `data-hid`, 행이 없는 저장된 숨김(사이트가 숨긴 화면 등)은 뿌리 `data-hide-keep` 에 남는다."""
    ui.apply_hidden(["/keys"])
    ui.set_mine(["/issues", "/merge", "/batch"])
    ui.set_tools((), ["/batch", "/keys", "/dashboard"])
    html = _render()
    assert 'data-hid="1"' in _row(html, "/batch")                            # 내 메뉴에 선 숨긴 화면 — 빼면 숨긴 화면 카드로 간다
    assert 'data-hid="1"' in _row(html, "/dashboard") and 'data-hid' not in _row(html, "/plan")
    keep = re.search(r'data-hide-keep="([^"]*)"', html).group(1)
    assert json.loads(keep.replace("&quot;", '"')) == ["/keys"]               # 사이트가 숨겨 화면에 없는 숨김
    assert re.findall(ROW, html[html.index('data-card="hidden"'):]) == ["/dashboard"]
