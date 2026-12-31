# tests/test_plugin_slots_d.py
"""판 D 의 등록 자리 셋(③ 배치, ⑤ tick, ⑦ 조각). ⑥ 머지 저장소 선언 파일은 P2 #1155 Task 11 이 퇴역시켰다."""
import os
import subprocess
import sys
import textwrap

import pytest

import batch
import config
import plugin_registry
import tick
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _plugin(tmp_path, name, body, extra=None):
    d = tmp_path / "pl" / name
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(textwrap.dedent(body), encoding="utf-8")
    for fname, text in (extra or {}).items():
        (d / fname).write_text(textwrap.dedent(text), encoding="utf-8")
    return tmp_path / "pl"


@pytest.fixture
def clean_tables(monkeypatch):
    monkeypatch.setattr(batch, "CATALOG", dict(batch.CATALOG))
    monkeypatch.setattr(batch, "RUNNERS", dict(batch.RUNNERS))
    monkeypatch.setattr(batch, "GATES", dict(batch.GATES))
    monkeypatch.setattr(batch, "AFTER_LAUNCH", dict(batch.AFTER_LAUNCH))
    monkeypatch.setattr(tick, "TICKS", [])
    monkeypatch.setattr(plugin_registry, "_HEADLESS", {})
    monkeypatch.setattr(plugin_registry, "_APPLIED", set())
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", {s: [] for s in plugin_registry.FRAGMENT_SLOTS})


def test_batch_slot_rejects_key_clash_with_core_catalog(clean_tables):
    reg = plugin_registry.Reg("x")
    reg.batch("issue-triage", {"name": "가짜", "action": "command", "run": "x_run", "seed": []},
              run=lambda: (True, ""))
    with pytest.raises(ValueError, match="배치 키가 이미 있다"):
        batch.check_jobs(reg.batches)


def test_batch_slot_rejects_unpaired_runner_name():
    reg = plugin_registry.Reg("x")
    with pytest.raises(ValueError, match="짝이 아니다"):
        reg.batch("x-job", {"name": "x", "action": "command", "run": "x_run", "seed": []})


def test_reg_batch_trigger_push(clean_tables, conn):
    """`trigger="push"` 항목은 훅 전용이다(P2 결정 6) — 시드를 가질 수 없고, 카탈로그 등록이 그 키의 행을
    만들지 않는다. 넣을 때 플러그인 이름·트리거·지연을 항목에 찍는다(선언 `plugin` 동작이 대조한다)."""
    run = lambda: (True, "")  # noqa: E731
    reg = plugin_registry.Reg("zz")
    with pytest.raises(ValueError, match="seed"):
        reg.batch("zz-hook", {"name": "훅", "action": "command", "run": "zz_hook", "seed": []},
                  run=run, trigger="push", after=900)
    for bad in ({"trigger": "merge"}, {"trigger": "push", "after": -1}, {"after": True},
                {"after": "900"}):
        with pytest.raises(ValueError):
            reg.batch("zz-bad", {"name": "x", "action": "command", "run": "zz_bad"}, run=run, **bad)
    reg.batch("zz-hook", {"name": "훅", "action": "command", "run": "zz_hook"},
              run=run, trigger="push", after=900)
    reg.batch("zz-sched", {"name": "주기", "action": "command", "run": "zz_sched",
                           "seed": [("0", "09:00")]}, run=run)
    items = {k: i for k, i, _f in reg.batches}
    assert {k: (i["plugin"], i["trigger"], i["after"]) for k, i in items.items()} == {
        "zz-hook": ("zz", "push", 900), "zz-sched": ("zz", "schedule", 0)}
    batch.check_jobs(reg.batches)
    batch.add_jobs(reg.batches)
    added = batch.ensure_catalog_jobs(conn, "2026-10-12T07:00:00")
    assert "zz-sched" in added and "zz-hook" not in added
    keys = {j["catalog_key"] for j in tracker.batch_jobs(conn)}
    assert "zz-sched" in keys and "zz-hook" not in keys
    assert batch.ensure_catalog_jobs(conn, "2026-10-12T07:10:00") == []


def test_plugin_batch_jobs_appear_in_catalog_and_runners(tmp_path, clean_tables):
    root = _plugin(tmp_path, "zz", '''
        def _run():
            return True, "ran"
        def register(reg):
            reg.batch("zz-check", {"name": "zz 검사", "action": "command", "run": "zz_check",
                                   "seed": [("0", "09:00")]}, run=_run)
    ''')
    env = {"WATCHDOG_PLUGINS": "zz", "WATCHDOG_PLUGIN_PATH": str(root)}
    done = plugin_registry.load_headless(("batch",), env=env, plugins_dir=str(tmp_path / "none"))
    assert done == [("zz", "batch")]
    assert batch.CATALOG["zz-check"]["run"] == "zz_check"
    assert batch.RUNNERS["zz_check"]() == (True, "ran")
    # 두 번째 부름은 아무것도 다시 넣지 않는다(프로세스당 한 번)
    assert plugin_registry.load_headless(("batch", "sinks"), env=env,
                                         plugins_dir=str(tmp_path / "none")) == [("zz", "sinks")]


def test_tick_slot_runs_registered_fn_and_isolates_failure(tmp_path, clean_tables, capsys):
    seen = []
    tick.add([("a", lambda now: seen.append(now)), ("b", lambda now: 1 / 0), ("c", seen.append)])
    out = tick.run(now=123)
    assert [(n, ok) for n, ok, _ in out] == [("a", True), ("b", False), ("c", True)]
    assert seen == [123, 123]
    assert "[tick] b 실패" in capsys.readouterr().err


def test_tick_slot_accepts_only_watch_period():
    with pytest.raises(ValueError, match="300초만"):
        plugin_registry.Reg("x").tick("t", lambda now: None, period_sec=60)


def test_fragment_slot_isolates_failure(clean_tables):
    plugin_registry.FRAGMENTS["infra.row"].extend(
        [("a", lambda host: f"<i>{host}</i>"), ("b", lambda host: 1 / 0)])
    assert plugin_registry.render_fragments("infra.row", host="h") == "<i>h</i>"
    assert plugin_registry.render_fragments("infra.hub", host="h") == ""
    with pytest.raises(ValueError, match="모르는 조각 자리"):
        plugin_registry.Reg("x").fragment("nope", lambda: "")


@pytest.mark.parametrize("env", [{}, {"WATCHDOG_PLUGINS": ""}, {"WATCHDOG_PLUGINS": "webpush"},
                                 {"WATCHDOG_PLUGINS": "edgesquare,nope"}])
def test_config_and_registry_agree_on_enabled_dirs(env):
    env = dict(env, WATCHDOG_PLUGIN_PATH=os.environ.get("WATCHDOG_PLUGIN_PATH", ""))
    found, want = plugin_registry._find_enabled(env, None, ..., [])
    assert config.enabled_plugin_dirs(env) == {n: found[n] for n in want if n in found}


@pytest.mark.parametrize("plugins", [None, "Bad,ok"])
def test_config_and_registry_agree_on_enabled_dirs_with_uppercase_dir(tmp_path, plugins):
    """넷째 환경 「대문자 디렉터리」 — 등록부(`discover`)는 `[a-z][a-z0-9_]*` 가 아닌 이름을 버린다.
    `config.enabled_plugin_dirs` 가 같은 정규식으로 거르지 않으면 두 쪽이 다른 집합을 고른다
    (판 D 미룬 지적 ④). 디렉터리가 필요해 위의 env 매개변수로는 못 만든다."""
    root = tmp_path / "ext"
    for name in ("Bad", "ok"):
        (root / name).mkdir(parents=True)
        (root / name / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    env = {"WATCHDOG_PLUGIN_PATH": str(root)}
    if plugins is not None:
        env["WATCHDOG_PLUGINS"] = plugins
    empty = str(tmp_path / "none")
    found, want = plugin_registry._find_enabled(env, empty, ..., [])
    got = config.enabled_plugin_dirs(env, empty)
    assert got == {n: found[n] for n in want if n in found} == {"ok": str(root / "ok")}


@pytest.mark.parametrize("raw, enabled, section, want", [
    (None, None, False, ["a"]),            # 목록이 없으면 표식 든 것만 빠진다
    (None, None, True, ["a", "off"]),      # 제 절의 enabled = true
    (None, ["a"], False, ["a"]),
    (None, ["a", "off"], False, ["a", "off"]),
    (None, ["a"], True, ["a", "off"]),     # 목록에 없어도 제 절이 켠다
    ("off", None, False, ["off"]),         # 환경변수가 있으면 그것만 본다
    ("", None, True, []),
])
def test_marked_plugin_stays_off_until_asked(tmp_path, monkeypatch, raw, enabled, section, want):
    """`OFF_BY_DEFAULT` 파일이 든 플러그인은 사람이 켜기 전에는 안 실린다(#20632) — 두 쪽(`config`·등록부)이 같다."""
    root = tmp_path / "ext"
    for name in ("a", "off"):
        (root / name).mkdir(parents=True)
        (root / name / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    (root / "off" / config.OFF_MARK).write_text("", encoding="utf-8")
    site = tmp_path / "site.toml"
    site.write_text("[plugins.off]\nenabled = true\n" if section else "", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    monkeypatch.setattr(config, "PLUGINS_ENABLED", enabled)
    env = {"WATCHDOG_PLUGIN_PATH": str(root)}
    if raw is not None:
        env["WATCHDOG_PLUGINS"] = raw
    empty = str(tmp_path / "none")
    found, names = plugin_registry._find_enabled(env, empty, ..., [])
    assert [n for n in names if n in found] == want
    assert list(config.enabled_plugin_dirs(env, empty)) == want


def test_headless_skips_plugin_that_failed_in_load_all(tmp_path, clean_tables):
    """콘솔 `load_all` 이 끈 플러그인이 같은 프로세스의 지연 등록(`load_headless`)으로 다시 들어와
    반쪽 등록되지 않는다(판 D 미룬 지적 ③) — 메뉴 검사에서 꺼진 플러그인의 tick 이 표에 안 든다."""
    root = _plugin(tmp_path, "zz", '''
        def register(reg):
            reg.menu("work", "/zz", "zz", "x", after="/nope", hotkey="z")
            reg.tick("zz_tick", lambda now: None)
    ''')
    env = {"WATCHDOG_PLUGINS": "zz", "WATCHDOG_PLUGIN_PATH": str(root)}

    def no_menu(items):
        if items:
            raise ValueError("메뉴 자리가 없다")
    host = plugin_registry.Host(route=lambda page, plugin: None, tables={},
                                check_menu=no_menu, add_menu=lambda items: None, providers={})
    res = plugin_registry.load_all(host, plugins_dir=str(tmp_path / "none"), env=env)
    assert [r.state for r in res if r.name == "zz"] == ["failed"]
    assert plugin_registry.load_headless(("ticks",), env=env, plugins_dir=str(tmp_path / "none")) == []
    assert "zz_tick" not in dict(tick.TICKS)


def test_config_ignores_plugin_merge_repos_file(tmp_path):
    """퇴역한 플러그인 선언 파일(`merge_repos.py`)이 다시 놓여도 머지 행이 되지 않는다(P2 #1155 Task 11) —
    diff-report 처럼 config.py 를 sys.path 없이 경로로 싣는 길에서 잰다. 등록 표는 없는 DB 자리라 행은 0 이다."""
    d = tmp_path / "ext" / "zz_rows"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    (d / "merge_repos.py").write_text('MERGE_REPOS = {"zrow": {"path": "/nonexistent/z"}}\n',
                                      encoding="utf-8")
    env = dict(os.environ, WATCHDOG_PLUGIN_PATH=str(tmp_path / "ext"), WATCHDOG_PLUGINS="zz_rows",
               WATCHDOG_TRACKER_DB=str(tmp_path / "없음.db"))
    code = ("import importlib.util,sys;s=importlib.util.spec_from_file_location('c',sys.argv[1]);"
            "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
            "print(sorted(m.MERGE_REPOS), repr(m.MERGE_REPO_DEFAULT))")
    out = subprocess.run([sys.executable, "-I", "-c", code, os.path.join(WD, "config.py")],
                         capture_output=True, text=True, timeout=30, cwd="/", env=env)
    assert out.stdout.strip() == "[] ''", out.stderr


def test_batch_module_aliases_itself_when_run_as_main():
    src = open(os.path.join(WD, "batch.py"), encoding="utf-8").read()
    head = src[:src.index("\nimport json")]      # 별칭은 다른 import 보다 앞이어야 한다
    assert '_sys.modules.setdefault("batch", _sys.modules[__name__])' in head


# 핵심 다섯(판 G 이사 커밋 3 이 google 잡 다섯을 `plugins/google/gjobs.py` 로 옮겼다 · 보류 재고는 이슈 #1325 ·
# 판 깨우기는 이슈 #1779).
CORE_JOBS = {"cut-gate-effect", "hold-review", "issue-triage", "issue-steward", "pan-wake", "dispose-digest", "dispose-release", "dispose-sample", "retention-measure",
             "usage-scan", "usage-share", "secretary-renew", "secretary-swap", "console-copy", "stale-sweep", "tmp-sweep", "stray-procs", "map-layout", "map-names"}


def _catalog_in_child(tmp_path, plugins, **extra):
    """배치 timer 와 같은 길(`_ensure_plugin_jobs`)을 자식 프로세스에서 타고 카탈로그 키를 센다."""
    env = dict(os.environ, WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"), **extra)
    if plugins is None:
        env.pop("WATCHDOG_PLUGINS", None)
    else:
        env["WATCHDOG_PLUGINS"] = plugins
    code = ("import batch,json;batch._ensure_plugin_jobs();"
            "print(json.dumps(sorted(batch.CATALOG)))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         timeout=60, cwd=WD, env=env)
    assert out.returncode == 0, out.stderr
    assert "플러그인 잡 적재 실패" not in out.stderr and "등록 실패" not in out.stderr, out.stderr
    import json
    return set(json.loads(out.stdout))


def test_each_test_starts_from_core_batch_tables():
    """루트 conftest 의 `_isolate_batch_tables` — 콘솔 `load_all` 이 표에 넣은 플러그인 잡은
    테스트에서 안 보이고, 지연 등록은 「이미 했다」다(실행 순서에 따라 갈리지 않게)."""
    import console  # noqa: F401 — import 때 load_all 이 진짜 표에 잡을 넣는다
    assert set(batch.CATALOG) == CORE_JOBS
    assert set(batch.RUNNERS) == {"hold_review", "issue_triage", "pan_wake", "dispose_digest", "dispose_release", "dispose_sample",
                                  "retention_measure", "usage_scan", "usage_share", "secretary_renew", "secretary_swap", "console_copy", "stale_sweep", "tmp_sweep", "stray_procs", "map_layout", "map_names"}
    assert set(batch.GATES) == {"steward_has_work", "effect_every_4_weeks"}
    assert set(batch.AFTER_LAUNCH) == {"steward_open_lease"}
    assert batch._PLUGIN_JOBS_LOADED is True



def test_tick_and_fragment_additions_stay_in_their_test_a():
    """`_isolate_batch_tables` 의 tick·조각 몫(판 D Task 5) — 이 테스트가 더한 것은 다음 테스트
    (`…_b`, 바로 아래)에서 안 보인다. 두 테스트는 파일 순서로 붙어 돈다."""
    plugin_registry.FRAGMENTS["infra.row"].append(("leak", lambda **kw: "LEAK"))
    tick.TICKS.append(("leak", lambda now: None))
    assert "LEAK" in plugin_registry.render_fragments("infra.row", host="")


def test_tick_and_fragment_additions_stay_in_their_test_b():
    assert all(p != "leak" for p, _fn in plugin_registry.FRAGMENTS["infra.row"])
    assert "leak" not in dict(tick.TICKS)

def _child(tmp_path, code, **extra):
    """새 프로세스에서 `code` 를 돈다 — 지연 등록(`_PLUGIN_JOBS_LOADED`)이 아직 안 돈 상태다.
    루트 conftest 는 테스트 프로세스에서 그 깃발을 「이미 했다」로 두므로, 부르는 자리(`run_due`·
    `render_page`)가 실제로 잡을 싣는지는 여기서만 잰다. HOME 을 임시로 돌려 라이브
    `~/.watchdog` 와 발송처를 안 건드린다."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home), WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"),
               WATCHDOG_RELAY_SSH="")
    env.pop("WATCHDOG_PLUGINS", None)
    env.update(extra)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         timeout=60, cwd=WD, env=env)
    assert out.returncode == 0, out.stderr
    assert "플러그인 잡 적재 실패" not in out.stderr, out.stderr
    return out.stdout



# 지연 등록 셋(카탈로그·run_due·render_page)은 `tmp_path` 의 가짜 플러그인(`zz`, 배치 잡 하나)으로 잰다(4단계
# 판 A) — 관제소 레인엔 실제 잡을 드는 플러그인이 없다. 실제 프로젝트 플러그인의 잡 일곱과 콘솔 배선은
# 그 플러그인 tests/ 의 `test_esq_batch_wiring.py` 가 잰다.
_ZZ_BATCH = '''
    def _run():
        return True, "ran"
    def register(reg):
        reg.batch("zz-check", {"name": "zz 검사", "action": "command", "run": "zz_check",
                               "seed": [("0", "09:00")]}, run=_run)
'''


def _zz_env(tmp_path):
    return {"WATCHDOG_PLUGIN_PATH": str(_plugin(tmp_path, "zz", _ZZ_BATCH)),
            "WATCHDOG_PLUGINS": "zz"}


def test_catalog_has_core_jobs_only_when_plugins_off(tmp_path):
    assert _catalog_in_child(tmp_path, "") == CORE_JOBS
    on = _catalog_in_child(tmp_path, "zz", WATCHDOG_PLUGIN_PATH=_zz_env(tmp_path)["WATCHDOG_PLUGIN_PATH"])
    assert on == CORE_JOBS | {"zz-check"}


def test_run_due_loads_plugin_jobs_in_a_fresh_process(tmp_path):
    """배치 timer 의 길 — `run_due` 가 첫머리에서 플러그인 잡을 싣는다. 이 호출이 빠지면
    timer 는 플러그인 잡을 조용히 영영 안 띄운다(잡 행조차 안 선다)."""
    import json
    keys = set(json.loads(_child(tmp_path, (
        "import batch,json,tracker;batch.run_due('2026-10-12T10:00:00');"
        "c=tracker.connect();print(json.dumps([j['catalog_key'] for j in tracker.batch_jobs(c)]))"),
        **_zz_env(tmp_path))))
    assert CORE_JOBS - {"stray-procs"} < keys and "zz-check" in keys, keys       # 그것은 첫 작업자가 이어질 때 선다


def test_render_page_loads_plugin_jobs_in_a_fresh_process(tmp_path):
    """콘솔 밖에서 `/batch` 를 그려도(또는 콘솔 `load_all` 이 플러그인을 실패로 껐어도) 화면이
    플러그인 잡을 안다 — `render_page` 의 지연 등록이 「잡 추가」 고르기에 그 잡을 넣는다."""
    html = _child(tmp_path, "import batch;print(batch.render_page('t', now='2026-10-12T10:00:00'))",
                  **_zz_env(tmp_path))
    assert 'value="zz-check"' in html and 'value="issue-triage"' in html
