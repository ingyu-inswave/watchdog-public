"""`plugin new` — 본보기 만들기와 사이트 설정 고치기(이슈 #20434 판 3).

상태 자리는 시험마다 임시로 돌린다 — 루트 conftest 는 `wdhome` 을 막아 주지 않아서, 안 돌리면 읽기만 해도 운영 사이트 설정을 본다.
`bin/plugin` 을 서브프로세스로 부르는 시험은 사이트 설정·플러그인 경로·상태 뿌리를 모두 임시로 준다."""
import os
import stat
import subprocess
import sys
import tomllib

import pytest

import config
import console
import defaults
import plugin_check
import plugin_kit
import plugin_registry
import routes
import sitecfg
from helpers import LiveConsole

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WATCHDOG_SITE", str(tmp_path / "site.toml"))
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", "")


def _files(root):
    out = set()
    for r, dirs, fs in os.walk(root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        out |= {os.path.relpath(os.path.join(r, f), root) for f in fs}
    return out


def test_scaffold_files(tmp_path):
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    assert d == str(tmp_path / "pl" / "demo")
    assert _files(d) == {"plugin.py", "tests/conftest.py", "tests/test_plugin.py", "README.md", ".gitignore"}
    assert "API = 1" in open(os.path.join(d, "plugin.py"), encoding="utf-8").read()
    assert "__pycache__/" in open(os.path.join(d, ".gitignore"), encoding="utf-8").read()


@pytest.mark.parametrize("name", ["Demo", "config", "gitbench", "1x", "a-b", ""])
def test_scaffold_refuses(tmp_path, name):
    """꼴이 아닌 이름·핵심 모듈 이름·이미 있는 플러그인은 폴더를 만들지 않는다."""
    with pytest.raises(ValueError):
        plugin_kit.scaffold(name, str(tmp_path / "pl"))
    assert not (tmp_path / "pl").exists() or os.listdir(tmp_path / "pl") == []


def test_scaffold_refuses_plugin_found_on_path(tmp_path, monkeypatch):
    other = tmp_path / "other" / "found20434"
    other.mkdir(parents=True)
    (other / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", str(tmp_path / "other"))
    with pytest.raises(ValueError, match="이미"):
        plugin_kit.scaffold("found20434", str(tmp_path / "pl"))


def test_scaffold_never_overwrites(tmp_path):
    d = tmp_path / "pl" / "demo"
    d.mkdir(parents=True)
    (d / "keep.txt").write_text("내 글", encoding="utf-8")
    with pytest.raises(ValueError, match="이미"):
        plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    assert os.listdir(d) == ["keep.txt"] and (d / "keep.txt").read_text(encoding="utf-8") == "내 글"


def test_scaffold_is_in_contract(tmp_path):
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    rep = plugin_check.static(d)
    assert [f for f in rep.findings if f.level in ("막힘", "약속 밖")] == []
    assert rep.slots == {"get": 1, "menu": 1, "tick": 1, "setting": 1}
    assert rep.api == 1


def test_scaffold_loads_in_console_tables(tmp_path, monkeypatch):
    """콘솔 표의 사본에 실어 GET /<이름> 이 200 과 인사말 공장값을 낸다. 상태 자리·DB 는 임시다."""
    import tracker
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "home" / "tracker.db"))
    monkeypatch.setattr(console, "_read_token", lambda: "kit-token")
    monkeypatch.setattr(console, "GET_ROUTES", routes.Registry(console.GET_ROUTES.routes()))
    monkeypatch.setattr(console, "POST_ROUTES", routes.Registry(console.POST_ROUTES.routes()))
    plugin_kit.scaffold("kitdemo20434", str(tmp_path / "pl"))
    path = list(sys.path)
    try:
        res = plugin_registry.load_all(plugin_registry.Host(
            route=console._plugin_route,
            tables={"GET": console.GET_ROUTES, "POST": console.POST_ROUTES},
            check_menu=lambda items: None, add_menu=lambda items: None,
            add_settings=lambda entries: None, check_settings=defaults.check_specs),
            plugins_dir=str(tmp_path / "pl"), env={}, configured=None)
        assert [(r.name, r.state) for r in res] == [("kitdemo20434", "loaded")], [r.reason for r in res]
        with LiveConsole() as lc:
            s, _h, body = lc.request("GET", "/kitdemo20434", {}, b"")
        assert s == 200 and "안녕하세요" in body
    finally:
        sys.path[:] = path
        sys.modules.pop("wdplugin_kitdemo20434", None)


def test_scaffold_own_tests_pass(tmp_path):
    """README 가 말하는 대로 본보기 시험을 따로 돌린다 — 관제소 디렉터리는 `WATCHDOG_TREE` 로 준다."""
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_") and k != "PYTEST_CURRENT_TEST"}
    env["WATCHDOG_TREE"] = REPO
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", os.path.join(d, "tests")], cwd=str(tmp_path),
                       env=env, capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stdout[-1500:] + p.stderr[-1500:]
    assert "4 passed" in p.stdout, p.stdout


def test_scaffold_own_tests_exit_with_reason_without_tree(tmp_path):
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env["PATH"] = str(tmp_path / "nobin")          # `watchdog tree` 도 못 찾는다
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", os.path.join(d, "tests")], cwd=str(tmp_path),
                       env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode != 0 and "WATCHDOG_TREE" in (p.stdout + p.stderr)


def _check(new, before, name="demo", parent="/p"):
    assert new is not None
    data = tomllib.loads(new)
    old = tomllib.loads(before or "")
    rest = {k: v for k, v in data.items() if k != "plugins"}
    assert rest == {k: v for k, v in old.items() if k != "plugins"}
    sub = {k: v for k, v in data.get("plugins", {}).items() if k not in ("path", "enabled")}
    assert sub == {k: v for k, v in old.get("plugins", {}).items() if k not in ("path", "enabled")}
    return data.get("plugins", {})


@pytest.mark.parametrize("before, after_path, after_enabled", [
    (None, ["/p"], None),
    ("", ["/p"], None),
    ("[plugins]\nenabled = [\"google\"]\n", ["/p"], ["google", "demo"]),
    ("[plugins]\npath = \"/q\"\n", ["/q", "/p"], None),
    ("# 주석\n[plugins] # 끝 주석\nenabled = []  # 비움\npath = [\"/p\"]\n", ["/p"], ["demo"]),
    ("[team]\nurl = \"https://t\"\n", ["/p"], None),
    ("[plugins.google]\nx = 1\n", ["/p"], None),
    ("[plugins]\npath = [\"/q\", \"/p\"]  # 둘\n[team]\nurl = \"u\"\n", ["/q", "/p"], None),
])
def test_site_add_shapes(before, after_path, after_enabled):
    new, lines = plugin_kit.site_add(before, "demo", "/p")
    plugins = _check(new, before)
    assert plugins["path"] == after_path
    assert plugins.get("enabled") == after_enabled
    if before and "# " in before:
        for ln in before.splitlines():
            if ln.startswith("# ") or "# " in ln:
                assert ln.split("# ", 1)[1] in new      # 주석 글은 남는다
    assert isinstance(lines, list)


def test_site_add_without_enabled_key_never_adds_one():
    """`enabled` 키가 없는 설정에 새로 적으면 다른 플러그인이 꺼진다 — 설계와 다른 점 4."""
    for before in (None, "", "[plugins]\npath = [\"/q\"]\n", "[team]\nurl = \"u\"\n"):
        new, lines = plugin_kit.site_add(before, "demo", "/p")
        assert "enabled" not in tomllib.loads(new).get("plugins", {})
        assert not any("enabled" in ln for ln in lines)


def test_site_add_nothing_to_do_keeps_text():
    before = "[plugins]\npath = [\"/p\"]\nenabled = [\"demo\"]\n"
    new, lines = plugin_kit.site_add(before, "demo", "/p")
    assert new == before and lines == []


def test_site_add_none_is_fresh_lines():
    new, lines = plugin_kit.site_add(None, "demo", "/p")
    assert new == '[plugins]\npath = ["/p"]\n' and lines == ["[plugins]", 'path = ["/p"]']


def test_site_add_refuses_string_enabled():
    new, lines = plugin_kit.site_add("[plugins]\nenabled = \"google,meetings\"\n", "demo", "/p")
    assert new is None
    assert 'path = ["/p"]' in lines and any("google,meetings,demo" in ln for ln in lines)


def test_site_add_refuses_multiline_array():
    before = "[plugins]\nenabled = [\n  \"a\",\n]\n"
    new, lines = plugin_kit.site_add(before, "demo", "/p")
    assert new is None and any("enabled" in ln and "demo" in ln for ln in lines)


def test_site_add_refuses_broken_toml():
    new, lines = plugin_kit.site_add("[plugins\n", "demo", "/p")
    assert new is None and 'path = ["/p"]' in lines


def test_site_add_refuses_dotted_key_it_cannot_edit():
    new, _lines = plugin_kit.site_add("plugins.enabled = [\"a\"]\n", "demo", "/p")
    assert new is None


def test_apply_mode_600(tmp_path):
    site = tmp_path / "site.toml"
    site.write_text("# 내 글\n[team]\nurl = \"u\"\n", encoding="utf-8")
    os.chmod(site, 0o644)
    ok, lines = plugin_kit.apply(str(site), "demo", "/p")
    assert ok and lines
    assert stat.S_IMODE(os.stat(site).st_mode) == 0o600
    text = site.read_text(encoding="utf-8")
    assert text.startswith("# 내 글\n") and tomllib.loads(text)["plugins"]["path"] == ["/p"]
    assert not [f for f in os.listdir(tmp_path) if f.startswith(".site.toml")]       # 임시 파일이 남지 않는다


def test_apply_creates_missing_site(tmp_path):
    site = tmp_path / "sub" / "site.toml"
    ok, _ = plugin_kit.apply(str(site), "demo", "/p")
    assert ok and tomllib.loads(site.read_text(encoding="utf-8")) == {"plugins": {"path": ["/p"]}}
    assert stat.S_IMODE(os.stat(site).st_mode) == 0o600


def test_apply_leaves_uneditable_site(tmp_path):
    site = tmp_path / "site.toml"
    before = "[plugins]\nenabled = \"google\"\n"
    site.write_text(before, encoding="utf-8")
    ok, lines = plugin_kit.apply(str(site), "demo", "/p")
    assert not ok and lines and site.read_text(encoding="utf-8") == before


def _bin_plugin(tmp_path, *args, stdin=subprocess.DEVNULL):
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update(WATCHDOG_SITE=str(tmp_path / "site.toml"), WATCHDOG_PLUGIN_PATH="",
               WATCHDOG_HOME=str(tmp_path / "home"), PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, os.path.join(REPO, "bin", "plugin"), *args], cwd=str(tmp_path), env=env,
                          stdin=stdin, capture_output=True, text=True, timeout=120)


def test_new_without_tty_prints_lines_only(tmp_path):
    site = tmp_path / "site.toml"
    site.write_text("[team]\nurl = \"u\"\n", encoding="utf-8")
    p = _bin_plugin(tmp_path, "new", "demo", "--dir", str(tmp_path / "pl"))
    assert p.returncode == 0, p.stderr
    assert "[plugins]" in p.stdout and str(tmp_path / "pl") in p.stdout
    assert site.read_text(encoding="utf-8") == "[team]\nurl = \"u\"\n"
    assert (tmp_path / "pl" / "demo" / "plugin.py").is_file()


def test_new_refuses_existing_folder(tmp_path):
    (tmp_path / "pl" / "demo").mkdir(parents=True)
    p = _bin_plugin(tmp_path, "new", "demo", "--dir", str(tmp_path / "pl"))
    assert p.returncode == 1 and "이미" in (p.stdout + p.stderr)


def _stub_systemctl(tmp_path, monkeypatch):
    bindir = tmp_path / "stubbin"
    bindir.mkdir()
    log = tmp_path / "systemctl.log"
    sc = bindir / "systemctl"
    sc.write_text(f"#!/bin/sh\necho \"$@\" >> {log}\n", encoding="utf-8")
    sc.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    return log


def test_new_apply_refuses_when_run_fails(tmp_path, monkeypatch, capsys):
    log = _stub_systemctl(tmp_path, monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: plugin_check.Finding("막힘", "대역이 막는다"))
    rc = plugin_kit.main(["new", "demo", "--dir", str(tmp_path / "pl"), "--yes"])
    assert rc == 1
    assert not (tmp_path / "site.toml").exists() and not log.exists()
    assert "대역이 막는다" in capsys.readouterr().out


def test_new_apply_writes_and_restarts(tmp_path, monkeypatch, capsys):
    log = _stub_systemctl(tmp_path, monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: None)
    rc = plugin_kit.main(["new", "demo", "--dir", str(tmp_path / "pl"), "--yes"])
    assert rc == 0
    assert tomllib.loads((tmp_path / "site.toml").read_text(encoding="utf-8")) == {
        "plugins": {"path": [str(tmp_path / "pl")]}}
    assert log.read_text(encoding="utf-8").strip() == "--user restart console"
    assert "다시 띄웠다" in capsys.readouterr().out


def test_new_restart_failure_prints_manual_line(tmp_path, monkeypatch, capsys):
    bindir = tmp_path / "stubbin"
    bindir.mkdir()
    sc = bindir / "systemctl"
    sc.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    sc.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: None)
    rc = plugin_kit.main(["new", "demo", "--dir", str(tmp_path / "pl"), "--yes"])
    out = capsys.readouterr().out
    assert rc == 0 and "systemctl --user restart console" in out and (tmp_path / "site.toml").exists()


def test_new_asks_on_tty_and_no_means_no(tmp_path, monkeypatch, capsys):
    log = _stub_systemctl(tmp_path, monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: pytest.fail("묻고 아니라면 돌리지 않는다"))
    monkeypatch.setattr(plugin_kit, "_is_tty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    rc = plugin_kit.main(["new", "demo", "--dir", str(tmp_path / "pl")])
    assert rc == 0 and not (tmp_path / "site.toml").exists() and not log.exists()


def test_scaffold_loads_in_real_run_check(tmp_path):
    """따로 띄운 프로세스가 진짜 콘솔 표(메뉴 그룹·설정 그룹 포함)에 실어 본다."""
    d = plugin_kit.scaffold("kitrun20434", str(tmp_path / "pl"))
    assert plugin_check.run(d) is None


def test_scaffold_named_like_core_screen_is_blocked_by_run_check(tmp_path):
    """이름이 핵심 화면 주소와 겹치면(`/field`) `--run` 이 막힘으로 말한다 — 그래서 `new` 는 적지 않는다(설계와 다른 점 6)."""
    d = plugin_kit.scaffold("field", str(tmp_path / "pl"))
    found = plugin_check.run(d)
    assert found is not None and found.level == "막힘" and "/field" in found.text


def test_new_apply_refuses_core_screen_name_end_to_end(tmp_path, monkeypatch, capsys):
    log = _stub_systemctl(tmp_path, monkeypatch)
    rc = plugin_kit.main(["new", "field", "--dir", str(tmp_path / "pl"), "--yes"])
    assert rc == 1 and not (tmp_path / "site.toml").exists() and not log.exists()
    assert "/field" in capsys.readouterr().out


@pytest.mark.parametrize("en", ["5", "[1, 2]", "true", "{a = 1}"])
def test_site_add_stuck_odd_enabled_shows_lines_and_reason(en):
    """enabled 가 문자열 목록도 쉼표 글도 아니면 글로 못 고친다 — 그래도 넣을 줄(path 와 enabled 할 일)을 보인다."""
    before = f"[plugins]\npath = [\"/p\"]\nenabled = {en}\n"
    new, lines = plugin_kit.site_add(before, "demo", "/p")
    assert new is None
    assert any("enabled" in ln and "demo" in ln for ln in lines)


def test_new_stuck_prints_lines_without_contradiction(tmp_path, capsys):
    (tmp_path / "site.toml").write_text("[plugins]\npath = [\"/p\"]\nenabled = 5\n", encoding="utf-8")
    rc = plugin_kit.main(["new", "demo", "--dir", str(tmp_path / "pl")])
    out = capsys.readouterr().out
    assert rc == 0 and "이미 적혀 있다" not in out and "사람이" in out and "enabled" in out
    assert (tmp_path / "site.toml").read_text(encoding="utf-8").endswith("enabled = 5\n")


def test_scaffold_beat_guard_in_generated_plugin(tmp_path, monkeypatch):
    """본보기의 `_last_beat` 는 NaN·무한·터무니없는 값에 None 을 준다 — 본보기 자체 시험이 화면까지 잰다(별도 시험)."""
    import importlib.util
    d = plugin_kit.scaffold("beatguard20434", str(tmp_path / "pl"))
    spec = importlib.util.spec_from_file_location("beatguard_mod", os.path.join(d, "plugin.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for raw in ('{"at": NaN}', '{"at": 1e300}', '{"at": true}', '{"at": -1}'):
        with open(mod._beat_file(), "w", encoding="utf-8") as f:
            f.write(raw)
        assert mod._last_beat() is None, raw
    with open(mod._beat_file(), "w", encoding="utf-8") as f:
        f.write('{"at": 1700000000}')
    assert mod._last_beat() == 1700000000


# ── plugin enable — 이미 만든 폴더를 켠다(이슈 #20434 판 4) ─────────────────────────────────────────

def _fake_restart(monkeypatch):
    calls = []
    monkeypatch.setattr(plugin_kit, "_restart", lambda: calls.append(1))
    return calls


def test_enable_yes_runs_check_then_writes_and_restarts(tmp_path, monkeypatch, capsys):
    calls = _fake_restart(monkeypatch)
    ran = []
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: ran.append(d))
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    rc = plugin_kit.main(["enable", d, "--yes"])
    assert rc == 0, capsys.readouterr().out
    assert ran == [d] and calls == [1]
    assert tomllib.loads((tmp_path / "site.toml").read_text(encoding="utf-8")) == {
        "plugins": {"path": [str(tmp_path / "pl")]}}


def test_enable_refuses_when_parent_holds_other_unlisted_plugins(tmp_path, monkeypatch, capsys):
    """부모 폴더에 켜기로 하지 않은 다른 플러그인이 있고 `enabled` 목록이 없으면 — 경로를 더하는 순간 그것들이 실린다."""
    calls = _fake_restart(monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: pytest.fail("거절이면 돌리지 않는다"))
    plugin_kit.scaffold("other", str(tmp_path / "pl"))
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    assert plugin_kit.main(["enable", d, "--yes"]) == 1
    out = capsys.readouterr().out
    assert "켜지 않았다" in out and "other" in out and not (tmp_path / "site.toml").exists() and calls == []


def test_enable_allows_neighbors_when_enabled_list_or_path_already_set(tmp_path, monkeypatch, capsys):
    _fake_restart(monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: None)
    plugin_kit.scaffold("other", str(tmp_path / "pl"))
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    (tmp_path / "site.toml").write_text('[plugins]\nenabled = ["other"]\n', encoding="utf-8")   # 목록 밖은 안 실린다
    assert plugin_kit.main(["enable", d, "--yes"]) == 0, capsys.readouterr().out
    (tmp_path / "site.toml").write_text(f'[plugins]\npath = ["{tmp_path / "pl"}"]\n', encoding="utf-8")   # 이미 경로에 있다
    assert plugin_kit.main(["enable", d, "--yes"]) == 0, capsys.readouterr().out


def test_enable_ignores_marked_neighbors_that_stay_off(tmp_path, monkeypatch, capsys):
    """`OFF_BY_DEFAULT` 가 든 이웃은 경로를 더해도 안 실린다(#20632). 제 절이 `enabled = true` 면 실리니 그때는 막는다."""
    _fake_restart(monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: None)
    other = plugin_kit.scaffold("other", str(tmp_path / "pl"))
    open(os.path.join(other, "OFF_BY_DEFAULT"), "w").close()
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    (tmp_path / "site.toml").write_text("[plugins.other]\nenabled = true\n", encoding="utf-8")
    assert plugin_kit.main(["enable", d, "--yes"]) == 1 and "other" in capsys.readouterr().out
    (tmp_path / "site.toml").unlink()
    assert plugin_kit.main(["enable", d, "--yes"]) == 0, capsys.readouterr().out


def _state(tmp_path):
    """적힌 사이트 설정으로 본 `demo` 의 실제 상태 — 콘솔이 쓰는 고르기(`config.wanted_plugins`)를 그대로 부른다."""
    sitecfg.reset_for_tests()
    found = {"demo": str(tmp_path / "pl" / "demo")}
    listed = sitecfg.get("plugins.enabled")
    return "demo" in config.wanted_plugins(found, None, listed)


def _marked_demo(tmp_path, monkeypatch):
    _fake_restart(monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: None)
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    open(os.path.join(d, "OFF_BY_DEFAULT"), "w").close()
    return d


@pytest.mark.parametrize("before", [
    None,
    "",
    "[plugins]\npath = [\"{pl}\"]\n",                                       # 적을 것이 절 하나뿐
    "[plugins.demo]\nx = 1\n",                                                 # 절은 있고 enabled 가 없다
    "[plugins.demo]\nenabled = false  # 꺼 둠\nx = 1\n[team]\nurl = \"u\"\n",     # 껐다가 다시 켠다
    "[plugins]\npath = [\"{pl}\"]\n[plugins.demo]\nenabled = false\n",
])
def test_enable_marked_without_list_writes_own_section(tmp_path, monkeypatch, capsys, before):
    d = _marked_demo(tmp_path, monkeypatch)
    site = tmp_path / "site.toml"
    if before is not None:
        site.write_text(before.format(pl=tmp_path / "pl"), encoding="utf-8")
        assert not _state(tmp_path)
    assert plugin_kit.main(["enable", d, "--yes"]) == 0, capsys.readouterr().out
    out = capsys.readouterr().out
    assert "[plugins.demo]" in out and "enabled = true" in out                   # 미리보기 줄
    data = tomllib.loads(site.read_text(encoding="utf-8"))["plugins"]
    assert data["demo"]["enabled"] is True and "enabled" not in data and data["path"] == [str(tmp_path / "pl")]
    old = tomllib.loads((before or "").format(pl=tmp_path / "pl")).get("plugins", {}).get("demo", {})
    assert data["demo"] == {**old, "enabled": True}
    assert _state(tmp_path)
    # 다시 켜기는 아무것도 안 바꾼다
    text = site.read_text(encoding="utf-8")
    assert plugin_kit.main(["enable", d, "--yes"]) == 0 and site.read_text(encoding="utf-8") == text
    # 적힌 줄을 false 로 돌리면 다시 꺼진다
    site.write_text(text.replace("enabled = true", "enabled = false"), encoding="utf-8")
    assert not _state(tmp_path)


def test_enable_marked_with_list_only_adds_to_the_list(tmp_path, monkeypatch, capsys):
    d = _marked_demo(tmp_path, monkeypatch)
    site = tmp_path / "site.toml"
    site.write_text("[plugins]\nenabled = [\"google\"]\n", encoding="utf-8")
    assert plugin_kit.main(["enable", d, "--yes"]) == 0, capsys.readouterr().out
    assert "[plugins.demo]" not in capsys.readouterr().out
    data = tomllib.loads(site.read_text(encoding="utf-8"))["plugins"]
    assert data["enabled"] == ["google", "demo"] and "demo" not in data and _state(tmp_path)
    # 목록에서 빼면 꺼진다 — 절을 함께 적었으면 여기서 안 꺼졌다
    site.write_text(site.read_text(encoding="utf-8").replace(', "demo"', ""), encoding="utf-8")
    assert not _state(tmp_path)


def test_enable_unmarked_without_list_writes_no_section(tmp_path, monkeypatch, capsys):
    _fake_restart(monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: None)
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    assert plugin_kit.main(["enable", d, "--yes"]) == 0, capsys.readouterr().out
    assert "[plugins.demo]" not in capsys.readouterr().out
    assert tomllib.loads((tmp_path / "site.toml").read_text(encoding="utf-8"))["plugins"] == {
        "path": [str(tmp_path / "pl")]}
    assert _state(tmp_path)


@pytest.mark.parametrize("before", [
    "[plugins\n",                                        # 깨진 TOML
    "plugins.demo.enabled = false\n",                    # 점 키 — 절을 새로 못 연다
    "[plugins]\ndemo = {{ enabled = false }}\n",         # 인라인 표
    "[plugins]\ndemo = 3\n",                             # 절 자리에 다른 값
])
def test_site_add_marked_shows_section_when_it_cannot_edit(tmp_path, monkeypatch, before):
    _marked_demo(tmp_path, monkeypatch)
    new, lines = plugin_kit.site_add(before.format(), "demo", str(tmp_path / "pl"))
    assert new is None and "[plugins.demo]" in lines and "enabled = true" in lines


def test_enable_without_tty_prints_lines_only(tmp_path, monkeypatch, capsys):
    calls = _fake_restart(monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: pytest.fail("묻지 않았으면 돌리지 않는다"))
    monkeypatch.setattr(plugin_kit, "_is_tty", lambda: False)
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    rc = plugin_kit.main(["enable", d])
    out = capsys.readouterr().out
    assert rc == 0 and "[plugins]" in out and str(tmp_path / "pl") in out
    assert not (tmp_path / "site.toml").exists() and calls == []


def test_enable_asks_on_tty_and_no_means_no(tmp_path, monkeypatch):
    calls = _fake_restart(monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: pytest.fail("묻고 아니라면 돌리지 않는다"))
    monkeypatch.setattr(plugin_kit, "_is_tty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    assert plugin_kit.main(["enable", d]) == 0
    assert not (tmp_path / "site.toml").exists() and calls == []


def test_enable_refuses_when_run_fails(tmp_path, monkeypatch, capsys):
    calls = _fake_restart(monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: plugin_check.Finding("막힘", "대역이 막는다"))
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    assert plugin_kit.main(["enable", d, "--yes"]) == 1
    assert not (tmp_path / "site.toml").exists() and calls == []
    assert "대역이 막는다" in capsys.readouterr().out


def test_enable_refuses_folder_without_plugin_py(tmp_path, monkeypatch, capsys):
    calls = _fake_restart(monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: pytest.fail("막힘이면 돌리지 않는다"))
    d = tmp_path / "pl" / "demo"
    d.mkdir(parents=True)
    assert plugin_kit.main(["enable", str(d), "--yes"]) == 1
    assert "plugin.py" in capsys.readouterr().out
    assert not (tmp_path / "site.toml").exists() and calls == []


def test_enable_refuses_core_module_name(tmp_path, monkeypatch, capsys):
    calls = _fake_restart(monkeypatch)
    monkeypatch.setattr(plugin_check, "run", lambda d, **kw: pytest.fail("핵심 모듈 이름이면 돌리지 않는다"))
    d = tmp_path / "pl" / "config"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text("API = 1\n\ndef register(reg):\n    pass\n", encoding="utf-8")
    assert plugin_kit.main(["enable", str(d), "--yes"]) == 1
    out = capsys.readouterr()
    assert "핵심 모듈" in out.out + out.err
    assert not (tmp_path / "site.toml").exists() and calls == []


def test_enable_usage_error_is_2(tmp_path):
    p = _bin_plugin(tmp_path, "enable")
    assert p.returncode == 2


def test_enable_subprocess_without_tty_writes_nothing(tmp_path):
    d = plugin_kit.scaffold("demo", str(tmp_path / "pl"))
    p = _bin_plugin(tmp_path, "enable", d)
    assert p.returncode == 0, p.stderr
    assert "[plugins]" in p.stdout and not (tmp_path / "site.toml").exists()
