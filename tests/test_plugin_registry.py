"""플러그인 등록부(이슈 #929 1단계) — 가짜 플러그인으로 찾기·켤 목록·실패 격리를 잰다.

spec 10절 검증의 셋(register 가 던져도 나머지가 뜬다, 바깥 경로에서도 찾는다, 켤 목록에
없으면 안 들어간다)에 더해, 사람이 실제로 부딪힐 입력(목록의 오타, 반쯤 등록, 같은 이름,
가려진 모듈, 빠진 디렉터리)을 잰다. 콘솔에 실리는 진짜 배선은 test_plugin_console.py 몫이다.
"""
import os
import sys

import pytest

import plugin_registry
import routes


class FakeHost:
    """진짜 routes.Registry 둘 + 메뉴 기록기. 페이지 행은 함수 핸들러 한 행으로 감싼다."""

    def __init__(self, menu_error=None, sink_error=None):
        self.tables = {"GET": routes.Registry(), "POST": routes.Registry()}
        self.menus = []
        self.menu_error = menu_error
        self.sinks = {}
        self.sink_error = sink_error
        self.clearers = {}
        self.providers = {}

    def route(self, page, plugin):
        return routes.Route(page.method, page.kind, page.path,
                            lambda handler, u, x: None, resp=page.resp,
                            name=f"{plugin}:{page.path}")

    def check_menu(self, items):
        if self.menu_error:
            raise ValueError(self.menu_error)

    def add_menu(self, items):
        self.menus.extend(items)

    def register_sinks(self, pairs):
        """진짜 수납처처럼 전부 검사한 뒤에만 기록한다. sink_error 가 있으면 묶음째 거절."""
        if self.sink_error:
            raise ValueError(self.sink_error)
        self.sinks.update(pairs)

    def register_clearers(self, pairs):
        self.clearers.update(pairs)

    def host(self):
        return plugin_registry.Host(route=self.route, tables=self.tables,
                                    check_menu=self.check_menu, add_menu=self.add_menu,
                                    register_sinks=self.register_sinks,
                                    register_clearers=self.register_clearers,
                                    providers=self.providers)

    def paths(self, method="GET"):
        return sorted(r.pattern for r in self.tables[method].routes())


@pytest.fixture(autouse=True)
def _import_state(tmp_path):
    """가짜 플러그인이 sys.path·sys.modules 에 남긴 것을 테스트마다 걷는다. 지우는 모듈은
    가짜 플러그인 것(wdplugin_*, tmp_path 아래 파일)뿐이다 — 다른 모듈까지 지우면 다음 import 가
    새 모듈 객체를 만들어 이미 그것을 쥔 모듈과 갈린다."""
    path, mods = list(sys.path), set(sys.modules)
    yield
    sys.path[:] = path
    for k in set(sys.modules) - mods:
        where = getattr(sys.modules[k], "__file__", "") or ""
        if k.startswith("wdplugin_") or where.startswith(str(tmp_path)):
            del sys.modules[k]


def _plugin(root, name, body):
    d = root / name
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(body, encoding="utf-8")
    return d


def _page_plugin(root, name, path):
    return _plugin(root, name, (
        "def page(path, q, token=''):\n"
        "    return 200, 'ok', None\n"
        "def register(reg):\n"
        f"    reg.get({path!r}, page)\n"))


def _load(fake, tmp_path, env=None, configured=None, plugins="plugins"):
    """(이름 → Result, 알림함에 갈 이름들). 알림은 report 에 기록기를 끼워 잰다."""
    res = plugin_registry.load_all(fake.host(), plugins_dir=str(tmp_path / plugins),
                                   env=env or {}, configured=configured)
    sent = []
    plugin_registry.report(res, emit=lambda r, msg, dedup: sent.append((r.name, msg)))
    return {r.name: r for r in res}, sent


def test_register_raising_disables_only_that_plugin_and_reports(tmp_path):
    _page_plugin(tmp_path / "plugins", "good", "/good")
    _plugin(tmp_path / "plugins", "boom", (
        "def page(path, q, token=''):\n    return 200, 'x', None\n"
        "def register(reg):\n"
        "    reg.get('/boom', page)\n"
        "    raise RuntimeError('일부러')\n"))
    fake = FakeHost()
    res, sent = _load(fake, tmp_path)
    assert res["good"].state == "loaded"
    assert res["boom"].state == "failed" and "일부러" in res["boom"].reason
    assert fake.paths() == ["/good"]          # 반쯤 등록된 /boom 은 없다
    assert [n for n, _m in sent] == ["boom"]


def test_import_failure_disables_plugin_and_drops_its_dir_from_path(tmp_path):
    d = _plugin(tmp_path / "plugins", "noimp", "import no_such_module_929\n")
    fake = FakeHost()
    res, sent = _load(fake, tmp_path)
    assert res["noimp"].state == "failed" and "no_such_module_929" in res["noimp"].reason
    assert str(d) not in sys.path
    assert "wdplugin_noimp" not in sys.modules
    assert [n for n, _m in sent] == ["noimp"]


def test_external_path_plugin_is_found_when_listed(tmp_path):
    (tmp_path / "plugins").mkdir()
    _page_plugin(tmp_path / "ext", "outside", "/outside")
    fake = FakeHost()
    res, sent = _load(fake, tmp_path, env={"WATCHDOG_PLUGIN_PATH": str(tmp_path / "ext"),
                                           "WATCHDOG_PLUGINS": "outside"})
    assert res["outside"].state == "loaded"
    assert res["outside"].path == str(tmp_path / "ext" / "outside")
    assert fake.paths() == ["/outside"] and sent == []


def test_plugin_missing_from_enabled_list_is_not_registered(tmp_path):
    _page_plugin(tmp_path / "plugins", "a", "/a")
    _page_plugin(tmp_path / "plugins", "b", "/b")
    fake = FakeHost()
    res, sent = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "a"})
    assert res["a"].state == "loaded" and res["b"].state == "off"
    assert fake.paths() == ["/a"] and sent == []


def test_default_enables_internal_and_external_plugins(tmp_path):
    _page_plugin(tmp_path / "plugins", "inner", "/inner")
    _page_plugin(tmp_path / "ext", "outer", "/outer")
    fake = FakeHost()
    res, _sent = _load(fake, tmp_path, env={"WATCHDOG_PLUGIN_PATH": str(tmp_path / "ext")})
    assert res["inner"].state == "loaded" and res["outer"].state == "loaded"
    assert sorted(fake.paths()) == ["/inner", "/outer"]


def test_configured_tuple_is_used_when_env_is_absent(tmp_path):
    _page_plugin(tmp_path / "plugins", "a", "/a")
    _page_plugin(tmp_path / "plugins", "b", "/b")
    fake = FakeHost()
    res, _sent = _load(fake, tmp_path, configured=("b",))
    assert res["a"].state == "off" and res["b"].state == "loaded"


def test_empty_env_list_turns_every_plugin_off(tmp_path):
    _page_plugin(tmp_path / "plugins", "a", "/a")
    fake = FakeHost()
    res, sent = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": ""})
    assert res["a"].state == "off" and fake.paths() == [] and sent == []


def test_unknown_name_in_enabled_list_is_reported_not_ignored(tmp_path):
    _page_plugin(tmp_path / "plugins", "edgesquare", "/db")
    fake = FakeHost()
    res, sent = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "edgesqure, edgesquare"})
    assert res["edgesqure"].state == "failed" and "못 찾았다" in res["edgesqure"].reason
    assert res["edgesquare"].state == "loaded"
    assert [n for n, _m in sent] == ["edgesqure"]


def test_route_clash_with_existing_row_fails_the_whole_plugin(tmp_path):
    fake = FakeHost()
    fake.tables["GET"].add(routes.Route("GET", "exact", "/taken", "core_handler"))
    _plugin(tmp_path / "plugins", "clash", (
        "def page(path, q, token=''):\n    return 200, 'x', None\n"
        "def register(reg):\n"
        "    reg.get('/fresh', page)\n"
        "    reg.get('/taken', page)\n"
        "    reg.menu('/issues', '/fresh', 'F', 'label', after='/live', hotkey='9')\n"))
    res, _sent = _load(fake, tmp_path)
    assert res["clash"].state == "failed" and "/taken" in res["clash"].reason
    assert fake.paths() == ["/taken"] and fake.menus == []


def test_prefix_route_clash_with_core_prefix_fails_only_that_plugin(tmp_path):
    """접두 자리(판 B Task 7)의 검사는 `routes.Registry.add` 의 접두 겹침 거절이다. 핵심 접두 안쪽을
    덮는 것, 핵심 접두를 감싸는 것, 경로 하나짜리(`/`·끝 `/` 없는 접두)는 그 플러그인만 끈다 —
    같은 플러그인의 다른 등록(정확 경로)도 반쯤 들어가지 않는다."""
    fake = FakeHost()
    fake.tables["GET"].add(routes.Route("GET", "prefix", "/core/",
                                        lambda handler, u, x: None, name="core:/core/"))
    root = tmp_path / "plugins"
    page = "def page(path, q, token=''):\n    return 200, 'ok', None\n"
    _plugin(root, "inner", page + ("def register(reg):\n"
                                   "    reg.get('/inner', page)\n"
                                   "    reg.prefix('/core/sub/', page)\n"))
    _plugin(root, "same", page + "def register(reg):\n    reg.prefix('/core/', page)\n")
    _plugin(root, "bare", page + "def register(reg):\n    reg.prefix('/co', page)\n")
    _plugin(root, "root", page + "def register(reg):\n    reg.prefix('/', page)\n")
    _plugin(root, "fine", page + "def register(reg):\n    reg.prefix('/fine/', page)\n")
    res, sent = _load(fake, tmp_path)
    assert {n: r.state for n, r in res.items()} == {
        "inner": "failed", "same": "failed", "bare": "failed", "root": "failed",
        "fine": "loaded"}
    for name in ("inner", "same"):
        assert "접두 겹침" in res[name].reason and "/core/" in res[name].reason
    assert "/ 로 끝나" in res["bare"].reason and "/ 로 끝나" in res["root"].reason
    assert sorted(n for n, _ in sent) == ["bare", "inner", "root", "same"]
    assert fake.paths() == ["/core/", "/fine/"]
    assert fake.tables["GET"].resolve("GET", "/fine/a/b").name == "fine:/fine/"


def test_menu_check_failure_fails_the_whole_plugin(tmp_path):
    _page_plugin(tmp_path / "plugins", "m", "/m")
    fake = FakeHost(menu_error="단축키 글자가 이미 쓰인다")
    res, _sent = _load(fake, tmp_path)
    assert res["m"].state == "failed" and "단축키" in res["m"].reason
    assert fake.paths() == []


def test_module_shadowed_by_another_file_fails_the_plugin(tmp_path):
    other = tmp_path / "core_like"
    other.mkdir()
    (other / "shadow929.py").write_text("WHO = 'core'\n", encoding="utf-8")
    sys.path.insert(0, str(other))
    d = _plugin(tmp_path / "plugins", "sh", "import shadow929\ndef register(reg):\n    pass\n")
    (d / "shadow929.py").write_text("WHO = 'plugin'\n", encoding="utf-8")
    fake = FakeHost()
    res, _sent = _load(fake, tmp_path)
    assert res["sh"].state == "failed" and "가린다" in res["sh"].reason


def test_missing_plugins_dir_is_reported(tmp_path):
    fake = FakeHost()
    res, sent = _load(fake, tmp_path, plugins="no-such-dir")
    assert res[""].state == "failed" and "no-such-dir" in res[""].reason
    assert len(sent) == 1


def test_same_name_in_two_roots_keeps_the_first_and_reports_the_second(tmp_path):
    _page_plugin(tmp_path / "plugins", "dup", "/inner")
    _page_plugin(tmp_path / "ext", "dup", "/outer")
    fake = FakeHost()
    res = plugin_registry.load_all(
        fake.host(), plugins_dir=str(tmp_path / "plugins"),
        env={"WATCHDOG_PLUGIN_PATH": str(tmp_path / "ext"), "WATCHDOG_PLUGINS": "dup"},
        configured=None)
    states = sorted((r.name, r.state, r.path) for r in res)
    assert ("dup", "loaded", str(tmp_path / "plugins" / "dup")) in states
    assert ("dup", "failed", str(tmp_path / "ext" / "dup")) in states
    assert fake.paths() == ["/inner"]


def test_plugin_without_register_and_bad_page_args_fail(tmp_path):
    _plugin(tmp_path / "plugins", "noreg", "X = 1\n")
    _plugin(tmp_path / "plugins", "badpath", (
        "def register(reg):\n    reg.get('db', lambda p, q, token='': (200, '', None))\n"))
    fake = FakeHost()
    res, _sent = _load(fake, tmp_path)
    assert res["noreg"].state == "failed" and "register" in res["noreg"].reason
    assert res["badpath"].state == "failed" and "/ 로 시작" in res["badpath"].reason


def test_report_survives_a_broken_inbox_and_keys_one_note_per_plugin_a_day(tmp_path):
    _plugin(tmp_path / "plugins", "boom", "def register(reg):\n    raise RuntimeError('x')\n")
    _plugin(tmp_path / "plugins", "bang", "def register(reg):\n    raise RuntimeError('y')\n")
    res = plugin_registry.load_all(FakeHost().host(), plugins_dir=str(tmp_path / "plugins"),
                                   env={}, configured=None)
    keys = []

    def broken_emit(r, msg, dedup):
        keys.append(dedup)
        raise OSError("알림함 잠김")

    plugin_registry.report(res, emit=broken_emit, today="2026-10-07")   # 던지지 않는다
    assert keys == ["plugin-fail:bang:2026-10-07", "plugin-fail:boom:2026-10-07"]


def test_load_all_only_writes_stderr_and_report_uses_notify_emit(tmp_path, monkeypatch, capsys):
    import notify
    calls = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: calls.append((kind, title, kw)))
    _plugin(tmp_path / "plugins", "boom", "def register(reg):\n    raise RuntimeError('일부러')\n")
    res = plugin_registry.load_all(FakeHost().host(), plugins_dir=str(tmp_path / "plugins"),
                                   env={}, configured=None)
    assert calls == []                                   # import 시점에는 알리지 않는다
    assert "플러그인 꺼짐: boom" in capsys.readouterr().err
    plugin_registry.report(res, today="2026-10-07")
    (kind, title, kw), = calls
    assert (kind, title) == ("other", "플러그인 꺼짐: boom")
    assert "일부러" in kw["body"] and kw["prio"] == 4
    assert kw["dedup"] == "plugin-fail:boom:2026-10-07"
    assert kw["lane"] == "alert" and kw["about"] == "boom" and kw["gist"]        # 스스로 꺼진 것은 이상 갈래(이슈 #20415 판 3)


def test_sink_registration_goes_through_host_after_checks(tmp_path):
    _plugin(tmp_path / "plugins", "p1",
            "def register(reg):\n    reg.sink('x', lambda n: True)\n")
    fake = FakeHost()
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "p1"})
    assert res["p1"].state == "loaded" and "x" in fake.sinks


def test_sink_clash_fails_only_that_plugin(tmp_path):
    _plugin(tmp_path / "plugins", "p1",
            "def register(reg):\n    reg.sink('discord', lambda n: True)\n")
    fake = FakeHost(sink_error="겹침")
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "p1"})
    assert res["p1"].state == "failed" and "겹침" in res["p1"].reason
    assert "wdplugin_p1" not in sys.modules
    assert str(tmp_path / "plugins" / "p1") not in sys.path


def test_two_sinks_with_batch_rejected_records_nothing(tmp_path):
    _plugin(tmp_path / "plugins", "p1", (
        "def register(reg):\n"
        "    reg.sink('a', lambda n: True)\n"
        "    reg.sink('b', lambda n: True)\n"))
    fake = FakeHost(sink_error="겹침")
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "p1"})
    assert res["p1"].state == "failed" and fake.sinks == {}


def test_same_plugin_registering_one_sink_name_twice_fails_early(tmp_path):
    _plugin(tmp_path / "plugins", "p1", (
        "def register(reg):\n"
        "    reg.sink('a', lambda n: True)\n"
        "    reg.sink('a', lambda n: False)\n"))
    fake = FakeHost()
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "p1"})
    assert res["p1"].state == "failed" and "겹친다" in res["p1"].reason and fake.sinks == {}


# ── 거두기 함수(이슈 #2354) — 발송처와 같은 자리에서 넣는다 ─────────────────────────────

def test_sink_clear_goes_through_host_with_its_sink(tmp_path):
    _plugin(tmp_path / "plugins", "p1", (
        "def register(reg):\n"
        "    reg.sink('x', lambda n: True)\n"
        "    reg.sink_clear('x', lambda seq: True)\n"))
    fake = FakeHost()
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "p1"})
    assert res["p1"].state == "loaded" and set(fake.clearers) == {"x"}


def test_sink_clear_for_a_sink_the_plugin_did_not_register_fails_the_plugin(tmp_path):
    """거두기 함수의 이름은 같은 플러그인이 먼저 등록한 발송처 이름이어야 한다 — 남의 발송처를 거두면 안 된다."""
    _plugin(tmp_path / "plugins", "p1", (
        "def register(reg):\n"
        "    reg.sink('x', lambda n: True)\n"
        "    reg.sink_clear('discord', lambda seq: True)\n"))
    fake = FakeHost()
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "p1"})
    assert res["p1"].state == "failed" and "discord" in res["p1"].reason
    assert fake.sinks == {} and fake.clearers == {}


def test_sink_clash_registers_no_clearer(tmp_path):
    _plugin(tmp_path / "plugins", "p1", (
        "def register(reg):\n"
        "    reg.sink('discord', lambda n: True)\n"
        "    reg.sink_clear('discord', lambda seq: True)\n"))
    fake = FakeHost(sink_error="겹침")
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "p1"})
    assert res["p1"].state == "failed" and fake.clearers == {}


def test_sink_clear_rejects_non_function_and_twice(tmp_path):
    reg = plugin_registry.Reg("p")
    reg.sink("x", lambda n: True)
    with pytest.raises(ValueError):
        reg.sink_clear("x", "nope")
    reg.sink_clear("x", lambda seq: True)
    with pytest.raises(ValueError, match="겹친다"):
        reg.sink_clear("x", lambda seq: False)


# ── 해소 판정(이슈 #2355) — 플러그인이 dedup 접두의 판정을 등록한다 ──────────────────────────────

def test_notify_resolver_goes_through_host(tmp_path):
    import notify
    _plugin(tmp_path / "plugins", "p1", (
        "def judge(row, now):\n    return True\n"
        "def register(reg):\n"
        "    reg.notify_resolver('p1-x:', judge)\n"))
    fake = FakeHost()
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "p1"})
    assert res["p1"].state == "loaded"
    assert notify.resolver_for("p1-x:1") is sys.modules["wdplugin_p1"].judge


def test_notify_resolver_clash_fails_the_plugin(tmp_path, monkeypatch):
    import notify
    """접두가 겹치면 그 플러그인을 끄고, 발송처·거두기 함수도 하나도 안 남는다(검사를 넣기 전에 한다)."""
    monkeypatch.setattr(notify, "_RESOLVERS", {"p1-x:": print})
    _plugin(tmp_path / "plugins", "p1", (
        "def register(reg):\n"
        "    reg.sink('x', lambda n: True)\n"
        "    reg.sink_clear('x', lambda seq: True)\n"
        "    reg.notify_resolver('p1-x:', lambda row, now: True)\n"))
    fake = FakeHost()
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "p1"})
    assert res["p1"].state == "failed" and "겹침" in res["p1"].reason
    assert notify.resolver_for("p1-x:1") is print
    assert fake.sinks == {} and fake.clearers == {}


def test_notify_resolver_rejects_bad_prefix_non_function_and_twice():
    reg = plugin_registry.Reg("p")
    for bad in ("", 3, None):
        with pytest.raises(ValueError):
            reg.notify_resolver(bad, lambda row, now: True)
    with pytest.raises(ValueError):
        reg.notify_resolver("p-x:", "nope")
    reg.notify_resolver("p-x:", lambda row, now: True)
    with pytest.raises(ValueError, match="겹친다"):
        reg.notify_resolver("p-x:", lambda row, now: False)


def test_tick_loads_resolvers_headless(tmp_path, monkeypatch):
    """tick 이 싣는 화면 밖 종류에 해소 판정이 든다 — 거두기 쓸기(`retract.sweep`)가 tick 프로세스에서 돈다."""
    import notify
    import tick
    assert "resolvers" in tick.HEADLESS and "resolvers" in plugin_registry.HEADLESS_KINDS
    monkeypatch.setattr(plugin_registry, "_HEADLESS", {})
    monkeypatch.setattr(plugin_registry, "_APPLIED", set())
    _plugin(tmp_path / "ext", "p1", (
        "def judge(row, now):\n    return True\n"
        "def register(reg):\n"
        "    reg.notify_resolver('p1-x:', judge)\n"))
    env = {"WATCHDOG_PLUGINS": "p1", "WATCHDOG_PLUGIN_PATH": str(tmp_path / "ext")}
    done = plugin_registry.load_headless(("resolvers",), env=env, plugins_dir=str(tmp_path / "none"))
    assert done == [("p1", "resolvers")]
    assert notify.resolver_for("p1-x:1") is sys.modules["wdplugin_p1"].judge


def test_headless_resolver_clash_fails_only_the_resolvers_kind(tmp_path, monkeypatch):
    """화면 밖 적재에서 접두가 겹치면 `resolvers` 종류만 실패로 남고 표는 그대로다 — 발송처는 제 종류로 따로 든다."""
    import notify
    monkeypatch.setattr(plugin_registry, "_HEADLESS", {})
    monkeypatch.setattr(plugin_registry, "_APPLIED", set())
    monkeypatch.setattr(plugin_registry, "HEADLESS_FAILED", {})
    monkeypatch.setattr(notify, "_RESOLVERS", {"p1-x:": print})
    _plugin(tmp_path / "ext", "p1", (
        "def register(reg):\n"
        "    reg.notify_resolver('p1-x:', lambda row, now: True)\n"))
    env = {"WATCHDOG_PLUGINS": "p1", "WATCHDOG_PLUGIN_PATH": str(tmp_path / "ext")}
    assert plugin_registry.load_headless(("resolvers",), env=env, plugins_dir=str(tmp_path / "none")) == []
    assert ("p1", "resolvers") in plugin_registry.HEADLESS_FAILED
    assert notify._RESOLVERS == {"p1-x:": print}


# 세션 제공자 한 벌(sessionref.METHODS 여덟) — 가짜 플러그인 본문에 그대로 싣는다.
_PROVIDER_SRC = (
    "class P:\n"
    "    def href(self, sid): return '/x/' + sid\n"
    "    def resolve_refs(self, prefixes): return {}\n"
    "    def resolve_ref(self, prefix): return ''\n"
    "    def exists(self, sid): return False\n"
    "    def search(self, text): return []\n"
    "    def by_id(self, ids): return {}\n"
    "    def label(self, row): return ''\n"
    "    def index_seen(self): return ''\n")


def test_provider_registration_goes_through_checks(tmp_path):
    """제공자(⑦)도 「받기만 하고 검사를 다 지나야 넣는다」. 모르는 자리, 메서드가 빠진
    객체, 이미 찬 자리, 뒤 검사(라우트 충돌)에 걸린 플러그인은 아무것도 안 넣는다."""
    import sessionref
    root = tmp_path / "plugins"
    _plugin(root, "good", _PROVIDER_SRC + "def register(reg):\n    reg.provider('sessions', P())\n")
    _plugin(root, "slot", _PROVIDER_SRC + "def register(reg):\n    reg.provider('nope', P())\n")
    _plugin(root, "thin", "class T:\n    def href(self, sid): return ''\n"
                          "def register(reg):\n    reg.provider('sessions', T())\n")
    _plugin(root, "late", _PROVIDER_SRC + (
        "def page(path, q, token=''):\n    return 200, 'ok', None\n"
        "def register(reg):\n"
        "    reg.provider('sessions', P())\n"
        "    reg.get('/taken', page)\n"))
    fake = FakeHost()
    fake.tables["GET"].add(routes.Route("GET", "exact", "/taken",
                                        lambda handler, u, x: None, name="core:/taken"))
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "late,slot,thin"})
    assert {n: r.state for n, r in res.items()} == {
        "late": "failed", "slot": "failed", "thin": "failed", "good": "off"}
    assert "모르는 제공자 자리" in res["slot"].reason
    assert "메서드가 없다" in res["thin"].reason and "search" in res["thin"].reason
    assert fake.providers == {}, "뒤 검사에 걸린 플러그인의 제공자가 남았다"

    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "good"})
    assert res["good"].state == "loaded"
    assert set(fake.providers) == {sessionref.NAME}
    assert fake.providers[sessionref.NAME].href("s1") == "/x/s1"

    # 이미 찬 자리 — 두 번째 플러그인은 꺼지고 먼저 넣은 것이 남는다.
    first = fake.providers[sessionref.NAME]
    _plugin(root, "again", _PROVIDER_SRC + "def register(reg):\n    reg.provider('sessions', P())\n")
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "again"})
    assert res["again"].state == "failed" and "차지했다" in res["again"].reason
    assert fake.providers[sessionref.NAME] is first


def test_same_plugin_registering_one_provider_twice_fails_early():
    reg = plugin_registry.Reg("p1")
    obj = type("P", (), {m: (lambda self, *a: None) for m in plugin_registry.PROVIDER_SLOTS["sessions"]})()
    reg.provider("sessions", obj)
    with pytest.raises(ValueError, match="겹친다"):
        reg.provider("sessions", obj)


def test_host_default_provider_table_is_the_module_table():
    """콘솔의 Host 는 providers 를 안 넘긴다 — 기본이 `PROVIDERS` 여야 `sessionref.get()` 이 본다."""
    h = plugin_registry.Host(route=None, tables={}, check_menu=None, add_menu=None)
    assert h.providers is plugin_registry.PROVIDERS


def test_prepare_paths_adds_enabled_plugin_dirs(tmp_path):
    _plugin(tmp_path, "p1", "def register(reg):\n    pass\n")
    _plugin(tmp_path, "p2", "def register(reg):\n    pass\n")
    got = plugin_registry.prepare_paths(env={"WATCHDOG_PLUGINS": "p1"},
                                        plugins_dir=str(tmp_path))
    assert got == [str(tmp_path / "p1")] and sys.path[-1] == got[0]


_VIEW_BODY = (
    "def r(token, q, today=None):\n    return 'x'\n"
    "def register(reg):\n")


def test_view_registration_lands_in_after_order(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin_registry, "SCREEN_VIEWS", {"/plan": []})
    _plugin(tmp_path / "plugins", "cal", _VIEW_BODY + (
        "    reg.view('/plan', 'week', '주', r)\n"
        "    reg.view('/plan', 'month', '월', r)\n"
        "    reg.view('/plan', 'day', '일', r, after='week')\n"))
    res, _sent = _load(FakeHost(), tmp_path)
    assert res["cal"].state == "loaded"
    got = plugin_registry.screen_views("/plan")
    assert [(v.plugin, v.key, v.label) for v in got] == [("cal", "week", "주"), ("cal", "day", "일"), ("cal", "month", "월")]
    assert plugin_registry.screen_views("/nope") == []


def test_view_rejects_bad_screen_reserved_key_and_non_function():
    reg = plugin_registry.Reg("x")
    ok = lambda token, q, today=None: ""
    for args in (("/nope", "week", "주", ok), ("/plan", "gantt", "간트", ok),
                 ("/plan", "Week", "주", ok), ("/plan", "week", "", ok), ("/plan", "week", "주", "notfn")):
        with pytest.raises(ValueError):
            reg.view(*args)
    reg.view("/plan", "week", "주", ok)
    with pytest.raises(ValueError):
        reg.view("/plan", "week", "주2", ok)          # 같은 플러그인 안 겹침


def test_view_key_clash_fails_only_the_second_plugin(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin_registry, "SCREEN_VIEWS", {"/plan": []})
    _plugin(tmp_path / "plugins", "a1", _VIEW_BODY + "    reg.view('/plan', 'week', '주', r)\n")
    _plugin(tmp_path / "plugins", "b2", _VIEW_BODY + (
        "    reg.view('/plan', 'day', '일', r)\n    reg.view('/plan', 'week', '주', r)\n"))
    res, _sent = _load(FakeHost(), tmp_path)
    assert (res["a1"].state, res["b2"].state) == ("loaded", "failed")
    assert [v.key for v in plugin_registry.screen_views("/plan")] == ["week"]   # b2 의 day 도 안 든다


def test_view_after_unknown_key_fails_the_plugin(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin_registry, "SCREEN_VIEWS", {"/plan": []})
    _plugin(tmp_path / "plugins", "c3", _VIEW_BODY + "    reg.view('/plan', 'day', '일', r, after='week')\n")
    res, _sent = _load(FakeHost(), tmp_path)
    assert res["c3"].state == "failed" and plugin_registry.screen_views("/plan") == []


# ── 타이머 자리(이슈 #20223 판 2) ─────────────────────────────────────────

def test_timer_registration_goes_through_host_after_checks(tmp_path, monkeypatch):
    # 진짜 플러그인(google·meetings·edgesquare)이 이미 실은 표와 섞이지 않게 빈 표로 시작한다.
    monkeypatch.setattr(plugin_registry, "TIMERS", [])
    _plugin(tmp_path / "plugins", "p1",
            "def register(reg):\n    reg.timer('p1-job', '일감', owner='p1')\n")
    fake = FakeHost()
    host = fake.host()
    res = plugin_registry.load_all(host, plugins_dir=str(tmp_path / "plugins"),
                                   env={"WATCHDOG_PLUGINS": "p1"}, configured=None)
    assert [r.state for r in res] == ["loaded"]
    assert host.timers == [("p1", "p1-job", "일감", "user", "p1")]


def test_timer_clash_with_core_or_other_plugin_fails_only_that_plugin(tmp_path):
    _plugin(tmp_path / "plugins", "p1", "def register(reg):\n    reg.timer('shared', 'a')\n")
    _plugin(tmp_path / "plugins", "p2", "def register(reg):\n    reg.timer('shared', 'b')\n")
    _plugin(tmp_path / "plugins", "p3", "def register(reg):\n    reg.timer('batch', 'c')\n")
    fake = FakeHost()
    res, _ = _load(fake, tmp_path, env={"WATCHDOG_PLUGINS": "p1,p2,p3"})
    assert res["p1"].state == "loaded" and res["p2"].state != "loaded" and res["p3"].state != "loaded"


def test_timers_load_headless_adds_to_module_table(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin_registry, "_HEADLESS", {})
    monkeypatch.setattr(plugin_registry, "_APPLIED", set())
    monkeypatch.setattr(plugin_registry, "TIMERS", [])   # 진짜 플러그인이 이미 실은 표와 섞이지 않게
    _plugin(tmp_path / "ext", "p1", "def register(reg):\n    reg.timer('p1-job', '일감')\n")
    env = {"WATCHDOG_PLUGINS": "p1", "WATCHDOG_PLUGIN_PATH": str(tmp_path / "ext")}
    done = plugin_registry.load_headless(("timers",), env=env, plugins_dir=str(tmp_path / "none"))
    assert done == [("p1", "timers")]
    assert plugin_registry.TIMERS == [("p1", "p1-job", "일감", "user", None)]
