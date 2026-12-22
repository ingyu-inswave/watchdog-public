"""메뉴 화면 이름 바꾸기(이슈 #20485 판 3 4-5 판 A) — 이름 푸는 함수와 그것을 지나는 자리(계획 「이름이 서는 자리」)."""
import ast
import pathlib
import re

import pytest

import console  # noqa: F401 — 켠 플러그인의 메뉴가 모집단에 든다
import desk
import docs_page
import hotkeys
import settings_page
import stages
import ui

ROOT = pathlib.Path(__file__).resolve().parents[1]
MINE = ["/issues", "/decisions", "/merge", "/infra", "/batch"]
NAMES = {"/decisions": "결정할 것", "/retention": "보관 자리", "/sessions": "대화 목록", "/batch": "배치 작업"}


@pytest.fixture
def named(monkeypatch):
    for n in ("_NAMES", "_TABS", "_MINE", "_HOME", "_TOOLS", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, n, getattr(ui, n))
    monkeypatch.setattr(ui, "TAB_LABELS", dict(ui.TAB_LABELS))

    def put(name=None, tab=None, mine=MINE):
        ui.set_mine(list(mine))
        ui.set_names(name or {}, tab or {})
    return put


def test_resolver_precedence(named):
    ui.TAB_LABELS["/batch"] = "배"
    named({"/batch": "배치 작업", "/merge": "머지 큐 기다리는 요청"}, {"/merge": "머지"})
    assert ui.screen_name("/batch", "배치") == "배치 작업" and ui.screen_name("/plan", "일정") == "일정"
    assert ui.tab_name("/merge", "머지 큐") == "머지"          # 내 짧은 이름 > 내 이름
    assert ui.tab_name("/batch", "배치") == "배치 작업"        # 내 이름 > 공장 짧은 이름(판단 7·67)
    ui.set_names({}, {})
    assert ui.tab_name("/batch", "배치") == "배" and ui.tab_name("/plan", "일정") == "일정"


def test_factory_name_ignores_my_names(named):
    named({"/merge": "머지 대기열"})
    assert ui.factory_name("/merge") == "머지 큐" and ui.factory_name("/sessions") == "세션"
    assert ui.factory_name("/zz-off") is None and ui.factory_names()["/decisions"] == "결정"


def test_set_names_keeps_strings_only(named):
    ui.set_names({"/a": "에이", "/b": 3, 4: "x"}, {"/a": "에", "/c": None})
    assert ui.names_shell() == {"name": {"/a": "에이"}, "tab": {"/a": "에"}}


def test_every_menu_surface_draws_my_name(named):
    named(NAMES, {"/merge": "머지"})
    drawer = ui.drawer("/issues")
    assert all(n in drawer for n in NAMES.values())
    assert re.search(r'href="/merge"[^>]*>.*?머지(?! 큐)', ui.nav("/issues"))
    assert "보관 자리" in ui.subnav("/dashboard")
    assert ("보관 자리", "/retention", False) in ui.subnav_items("/dashboard")
    assert ("/decisions", "결정할 것") in [(p, l) for p, l, _g in hotkeys.screens()]
    assert ("/decisions", "결정할 것") in [(p, l) for p, l, _g, _f in ui.fold_screens()]
    assert ("/decisions", "결정할 것", "call_split") in desk.menu_rows()
    assert "배치 작업" in console._screen_rows()
    assert "결정할 것" in settings_page._my_menu_card()
    assert docs_page.origin_of("https://h/decisions") == ("/decisions", "결정할 것")
    # 폰 단계 껍데기 — 지도(`stage_map`)는 경로만 들어 이름이 없다. 이름은 뒤로 단추의 부모 이름(`stages.of(…).parent_label`)에 선다
    assert stages.of("/ai/s/abc", desk.menu_rows()).parent_label == "대화 목록"
    assert "결정할 것" in [s["name"] for s in ui.manifest("")["shortcuts"]]


def test_default_shape_keeps_my_screen_names_and_factory_groups(named):
    named(NAMES, mine=[])
    assert not ui.folded()
    assert "결정할 것" in ui.drawer("/issues") and "업무" in ui.nav("/issues")


def test_page_title_follows_only_the_factory_title(named):
    named(NAMES)
    assert re.search(r"<h1>결정할 것</h1>", ui.page("결정", "<p>x</p>", active="/decisions"))
    assert re.search(r"<h1>결정 3건</h1>", ui.page("결정 3건", "<p>x</p>", active="/decisions"))


def test_hidden_rows_and_menu_ver(named, monkeypatch):
    monkeypatch.setattr(ui, "_HIDDEN_ROWS", (("/repos", "저장소", "source"),))
    named({"/repos": "저장소 목록"})
    assert ui.hidden_rows() == [("/repos", "저장소 목록", "source")]
    v1 = ui.menu_ver()
    ui.set_names({"/repos": "저장소 목록"}, {"/issues": "일"})
    assert ui.menu_ver() != v1


def test_menu_ver_follows_stored_tools_only(named):
    """「도구 모두」 저장값(#20514)도 메뉴 판에 든다 — 폰 단계 껍데기가 새 묶음을 받는다. 저장값이 없으면 종전 값 그대로다."""
    import hashlib
    named()
    bare = ui.menu_ver()
    assert bare == hashlib.sha256(("\n".join(ui.first_tier()) + "\nretap=" + ui._NAV_RETAP + "\nfind=" + ui._NAV_FIND).encode()).hexdigest()[:8]
    seen = {bare}
    for args in (((("/issues", ("/repos",)),), ()), ((), ("/live",)), ((), (), {"/issues": "일"}), ((), (), {}, ("/inbox",))):
        ui.set_tools(*args)
        seen.add(ui.menu_ver())
    assert len(seen) == 5
    ui.set_tools((), ())
    assert ui.menu_ver() == bare


def test_prebuilt_pages_carry_my_names(named):
    named(NAMES, {"/merge": "머지"})
    key = ("/issues", None, True, None)
    ctx = console.target_ctx(key)
    assert ctx["shell"]["names"] == ui.names_shell()
    ui.set_names({}, {})
    console.render_target(key, ctx, adopt_shell=True)
    assert ui.names_shell() == ctx["shell"]["names"]


RAW = {"SUBNAV", "DRAWER_EXTRA", "_HIDDEN_ROWS", "TAB_LABELS"}
RAW_OK = {"console.py": "_core_screens 는 경로만 읽는다", "icon_scan.py": "아이콘 열만 읽는다",
          "mymenu.py": "sweep_factory_names 는 공장 짧은 이름이 있는지만 본다(이슈 #20509)",
          "factory_issue.py": "place 는 경로가 어느 표에 있는지만 본다(이슈 #20509)"}


def test_raw_menu_tables_are_read_only_where_the_resolver_runs():
    """라벨 표를 `ui.` 밖에서 바로 읽는 코드가 늘면 이름 푸는 함수를 건너뛴 자리다 — 늘리려면 여기 까닭을 적는다."""
    hits = set()
    for p in list(ROOT.glob("*.py")) + [q for q in ROOT.glob("plugins/*/*.py")]:
        tree = ast.parse(p.read_text(encoding="utf-8"))
        if any(isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "ui" and n.attr in RAW
               for n in ast.walk(tree)):
            hits.add(str(p.relative_to(ROOT)))
    assert hits == set(RAW_OK)
