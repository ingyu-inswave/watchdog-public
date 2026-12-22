"""plugin_api — 플러그인이 기대는 약속 창구와 API 판 막이(이슈 #20434 판 3).

판이 안 맞는 플러그인은 그 플러그인만 꺼진다(`load_all`·`_exec_register` 둘 다), API 줄이 없으면 옛날처럼 싣는다.
"""
import json
import os
import re
import sys

import pytest

import defaults
import plugin_api
import plugin_registry
import tracker
from test_plugin_registry import FakeHost, _plugin


@pytest.fixture(autouse=True)
def _import_state(tmp_path):
    """가짜 플러그인이 sys.path·sys.modules 에 남긴 것을 테스트마다 걷는다(test_plugin_registry 와 같은 꼴)."""
    path, mods = list(sys.path), set(sys.modules)
    yield
    sys.path[:] = path
    for k in set(sys.modules) - mods:
        where = getattr(sys.modules[k], "__file__", "") or ""
        if k.startswith("wdplugin_") or where.startswith(str(tmp_path)):
            del sys.modules[k]


@pytest.mark.parametrize("value, ok", [(1, True), (2, False), ("1", False), (True, False), (None, False), (0, False)])
def test_api_problem(value, ok):
    assert (plugin_api.api_problem(value) == "") is ok


def test_api_problem_text_names_both_versions():
    why = plugin_api.api_problem(2)
    assert "계약 판 2" in why and "1" in why


def _marker_plugin(root, name, api_line, marker):
    """register 가 `marker` 파일을 만드는 가짜 플러그인 — 판이 안 맞으면 파일이 없어야 한다."""
    return _plugin(root, name, (
        f"{api_line}\n"
        "def page(path, q, token=''):\n    return 200, 'ok', None\n"
        "def register(reg):\n"
        f"    open({str(marker)!r}, 'w').close()\n"
        f"    reg.get('/{name}', page)\n"))


def test_api_mismatch_disables_only_that_plugin(tmp_path):
    mark = tmp_path / "bad.ran"
    _marker_plugin(tmp_path / "plugins", "bad", "API = 2", mark)
    _marker_plugin(tmp_path / "plugins", "good", "API = 1", tmp_path / "good.ran")
    fake = FakeHost()
    res = {r.name: r for r in plugin_registry.load_all(
        fake.host(), plugins_dir=str(tmp_path / "plugins"), env={}, configured=None)}
    assert res["bad"].state == "failed"
    assert "계약 판 2" in res["bad"].reason and "1" in res["bad"].reason
    assert not mark.exists()
    assert res["good"].state == "loaded"
    assert fake.paths() == ["/good"]


def test_api_bool_is_not_a_version(tmp_path):
    _marker_plugin(tmp_path / "plugins", "boolv", "API = True", tmp_path / "b.ran")
    res = {r.name: r for r in plugin_registry.load_all(
        FakeHost().host(), plugins_dir=str(tmp_path / "plugins"), env={}, configured=None)}
    assert res["boolv"].state == "failed"


def test_api_missing_loads_as_before(tmp_path):
    _marker_plugin(tmp_path / "plugins", "old", "", tmp_path / "old.ran")
    res = {r.name: r for r in plugin_registry.load_all(
        FakeHost().host(), plugins_dir=str(tmp_path / "plugins"), env={}, configured=None)}
    assert res["old"].state == "loaded"
    assert (tmp_path / "old.ran").exists()


def test_api_checked_headless_too(tmp_path):
    d = _marker_plugin(tmp_path / "plugins", "hbad", "API = 2", tmp_path / "h.ran")
    reg, why = plugin_registry._exec_register("hbad", str(d))
    assert reg is None and "계약 판 2" in why
    assert not (tmp_path / "h.ran").exists()
    d = _marker_plugin(tmp_path / "plugins", "hgood", "API = 1", tmp_path / "g.ran")
    reg, why = plugin_registry._exec_register("hgood", str(d))
    assert reg is not None and why is None


def test_setting_reads_registered_and_unregistered(conn):
    spec = plugin_api.Spec("demo.greeting", "plugin_demo", "인사말", "도움말", "text", (), "안녕", re.compile(r"^.{0,80}\Z"))
    assert plugin_api.setting(spec) == "안녕"                  # 표에 행 없음, defaults 에도 없음 → 공장값
    tracker.setting_set(conn, "demo.greeting", "반가워")
    assert plugin_api.setting(spec) == "반가워"
    tracker.setting_set(conn, "demo.greeting", "x" * 81)
    assert plugin_api.setting(spec) == "안녕"                  # validate 못 지나면 공장값


def test_setting_registered_key_goes_through_defaults(conn):
    key = defaults.SPECS[0].key
    assert plugin_api.setting(defaults.spec(key)) == defaults.get(conn, key)


def test_setting_select_outside_options_falls_back(conn):
    spec = plugin_api.Spec("demo.mode", "plugin_demo", "방식", "도움말", "select", (("a", "가"), ("b", "나")), "a", None)
    tracker.setting_set(conn, "demo.mode", "b")
    assert plugin_api.setting(spec) == "b"
    tracker.setting_set(conn, "demo.mode", "zzz")
    assert plugin_api.setting(spec) == "a"


def test_setting_int_range_and_empty_range(conn):
    spec = plugin_api.Spec("demo.n", "plugin_demo", "수", "도움말", "int", (), 5, range(1, 10))
    assert plugin_api.setting(spec) == 5
    tracker.setting_set(conn, "demo.n", "7")
    assert plugin_api.setting(spec) == 7
    tracker.setting_set(conn, "demo.n", "99")
    assert plugin_api.setting(spec) == 5                       # 폭 밖 → 공장값
    empty = plugin_api.Spec("demo.m", "plugin_demo", "수", "도움말", "int", ((2, "둘"), (4, "넷")), 2, range(0))
    tracker.setting_set(conn, "demo.m", "4")
    assert plugin_api.setting(empty) == 4                      # 빈 폭은 선택지로 잰다(defaults 와 같다)
    tracker.setting_set(conn, "demo.m", "3")
    assert plugin_api.setting(empty) == 2


def test_setting_bool(conn):
    spec = plugin_api.Spec("demo.on", "plugin_demo", "켬", "도움말", "bool", (), "1", lambda raw: str(raw) == "1")
    assert plugin_api.setting(spec) is True
    tracker.setting_set(conn, "demo.on", "0")
    assert plugin_api.setting(spec) is False


@pytest.fixture
def wd_home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    return tmp_path / "wd"


def test_data_dir_is_under_watchdog_home(wd_home):
    p = plugin_api.data_dir("demo")
    assert p == os.path.join(str(wd_home), "plugins", "demo") and os.path.isdir(p)
    assert plugin_api.data_dir("demo") == p                    # 두 번째도 같다


@pytest.mark.parametrize("bad", ["../x", "Demo", "", "a/b", "1a", None])
def test_data_dir_rejects_bad_name(wd_home, bad):
    with pytest.raises(ValueError):
        plugin_api.data_dir(bad)
    assert not (wd_home / "plugins").exists()


def test_registry_name_re_is_plugin_api_name_re():
    assert plugin_registry.NAME_RE is plugin_api.NAME_RE


def test_section_is_sitecfg_section(monkeypatch):
    import sitecfg
    monkeypatch.setattr(sitecfg, "get", lambda dotted, default=None: {"a": 1} if dotted == "plugins.demo" else default)
    assert plugin_api.section("demo") == {"a": 1}
    assert plugin_api.section("nope") == {}


def test_page_wraps_shell():
    html = plugin_api.page("제목", "<p>x</p>")
    assert "<p>x</p>" in html and "<title>" in html


def test_top_level_imports_are_light():
    """plugin_registry 가 이 모듈을 싣는다 — 무거운 핵심 모듈은 함수 안에서만."""
    import ast
    with open(plugin_api.__file__, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    top = {n.names[0].name.split(".")[0] for n in tree.body if isinstance(n, ast.Import)}
    top |= {n.module.split(".")[0] for n in tree.body if isinstance(n, ast.ImportFrom)}
    assert top <= {"os", "re", "sitecfg", "wdhome"}


def test_setting_not_registered_follows_team_order(conn):
    """5분 일(배치 tick)에는 플러그인 칸이 설정 표에 안 실린다(이슈 #20575) — 그래도 화면과 같은 차례(잠금·내 값·팀 기본값·공장값)로 읽는다."""
    spec = plugin_api.Spec("demo.team", "plugin_demo", "칸", "도움말", "select", (("a", "가"), ("b", "나"), ("c", "다")), "a", None)
    with pytest.raises(KeyError):
        defaults.spec(spec.key)

    def team(value, mode):
        tracker.setting_set(conn, defaults.TEAM_PREFIX + spec.key, json.dumps({"value": value, "mode": mode, "by": "x", "at": "t", "seq": 1}))
    team("b", "default")
    assert plugin_api.setting(spec) == "b"                     # 팀 기본값
    tracker.setting_set(conn, spec.key, "c")
    assert plugin_api.setting(spec) == "c"                     # 내 값이 팀 기본값을 이긴다
    team("b", "lock")
    assert plugin_api.setting(spec) == "b"                     # 잠금이 내 값을 이긴다
    team("없는 값", "lock")
    assert plugin_api.setting(spec) == "c"                     # 꼴 밖의 팀 값은 없는 것과 같다
