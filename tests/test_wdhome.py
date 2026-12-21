"""상태 뿌리 `WATCHDOG_HOME`(이슈 #20204 판 1) — 뿌리 하나를 주면 상태 경로가 그 아래로 가고, 안 주면 지금 자리다."""
import json
import os
import subprocess
import sys

import pytest

import wdhome

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_PROBE = r"""
import json, config, sitecfg
print(json.dumps({
    "token": config.TOKEN_PATH, "search": config.SEARCH_DIR, "retention": config.RETENTION_DIR,
    "agents": config.AGENTS_STATE_PATH, "push": config.PUSH_STATE_PATH, "sweep": config.SWEEP_STATE_PATH,
    "app_id": config.APP_CONSOLE_ID_PATH,
    "tls_cert": config.TLS_CERT, "site": sitecfg.site_path(), "registry_db": config._registry_db_path(),
    "place": config.SEARCH_PLACES.get("watchdog"),
}))
"""


def _probe(env_over):
    # 물려받은 WATCHDOG_* 는 빼고 HOME 을 임시로 — 운영 site.toml 이 기본값을 덮지 않게.
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update(env_over)
    out = subprocess.run([sys.executable, "-c", _PROBE], cwd=WD, env=env, capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_root_default_and_env(monkeypatch, tmp_path):
    monkeypatch.delenv("WATCHDOG_HOME", raising=False)
    assert wdhome.root() == os.path.expanduser("~/.watchdog")
    assert wdhome.is_default()
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "pub"))
    assert wdhome.root() == str(tmp_path / "pub")
    assert wdhome.path("tracker.db") == str(tmp_path / "pub" / "tracker.db")
    assert not wdhome.is_default()
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "pub") + "/")
    assert wdhome.root() == str(tmp_path / "pub")


@pytest.mark.parametrize("bad", ["~/.wd-pub", "wd-pub", "  /x"])
def test_root_rejects_non_absolute(monkeypatch, bad):
    """셸·훅 폴백은 값을 손대지 않고 쓴다 — 여기서만 펼치면 쓰는 쪽과 읽는 쪽이 갈린다(리뷰 I3)."""
    import sitecfg
    monkeypatch.setenv("WATCHDOG_HOME", bad)
    with pytest.raises(ValueError):
        wdhome.root()
    with pytest.raises(sitecfg.SiteError):
        sitecfg._wd_home()


def _script(tmp_path, script, *argv, root=None):
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    if root is not None:
        env["WATCHDOG_HOME"] = str(root)
    return subprocess.run(["bash", os.path.join(WD, script), *argv], env=env, capture_output=True, text=True,
                          timeout=60, stdin=subprocess.DEVNULL, cwd=str(tmp_path))


@pytest.mark.parametrize("script", ["bin/install", "bin/uninstall"])
def test_install_scripts_refuse_named_root_without_name(tmp_path, script):
    """기본 뿌리가 아닌데 벌 이름이 없다(--instance·site·벌 목록 어디에도) — 맨 이름 유닛이 기본 벌 것을 덮는다."""
    r = _script(tmp_path, script, root=tmp_path / "pub")
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "거절" in r.stderr and "[instance] name" in r.stderr
    for n in ("pub", ".watchdog", "watchdog-pub", ".local", ".config"):
        assert not (tmp_path / n).exists(), n


def test_install_refuses_name_on_default_root(tmp_path):
    for root in (None, tmp_path / ".watchdog"):
        r = _script(tmp_path, "bin/install", "--instance", "pub", root=root)
        assert r.returncode == 2, (root, r.stdout, r.stderr)
        assert "기본 뿌리" in r.stderr
        for n in (".watchdog", "watchdog-pub", ".local", ".config"):
            assert not (tmp_path / n).exists(), n


def test_uninstall_refuses_named_site_on_default_root(tmp_path):
    home = tmp_path / "home"            # 루트 conftest 가 tmp_path 에 sessions·index-docs 를 둔다
    (home / ".watchdog").mkdir(parents=True)
    (home / ".watchdog" / "site.toml").write_text('[instance]\nname = "pub"\n', encoding="utf-8")
    r = _script(home, "bin/uninstall", "--yes")
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "기본 뿌리" in r.stderr
    assert sorted(os.listdir(home)) == [".watchdog"]
    assert os.listdir(home / ".watchdog") == ["site.toml"]


# --- bin/deploy-console 의 머리 가드(이슈 #20204 판 2 작업 3) — 아무것도 쓰기 전에 rc 2 ---

def _deploy(tmp_path, *argv, root=None):
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    if root is not None:
        env["WATCHDOG_HOME"] = str(root)
    return subprocess.run(["bash", os.path.join(WD, "bin", "deploy-console"), *argv], env=env, capture_output=True,
                          text=True, timeout=60, stdin=subprocess.DEVNULL, cwd=str(tmp_path))


def _site(tmp_path, fname, *, name=None, port=8098, deploy="watchdog-pub"):
    lines = []
    if name:
        lines += ["[instance]", f'name = "{name}"']
    lines += ["[console]", f"port = {port}", "[paths]", f'deploy_dir = "{tmp_path / deploy}"']
    p = tmp_path / fname
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def _nothing_written(tmp_path):
    for n in ("pub", ".watchdog", "watchdog-pub", ".local", "bin"):
        assert not (tmp_path / n).exists(), n


def test_deploy_named_root_needs_site(tmp_path):
    r = _deploy(tmp_path, root=tmp_path / "pub")
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "--site" in r.stderr and "거절" in r.stderr
    _nothing_written(tmp_path)


def test_deploy_named_root_site_without_name(tmp_path):
    site = _site(tmp_path, "s.toml")
    r = _deploy(tmp_path, "--site", str(site), root=tmp_path / "pub")
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "[instance] name" in r.stderr
    _nothing_written(tmp_path)


def test_deploy_default_root_refuses_named_site(tmp_path):
    site = _site(tmp_path, "s.toml", name="pub")
    for root in (None, tmp_path / ".watchdog"):
        r = _deploy(tmp_path, "--site", str(site), root=root)
        assert r.returncode == 2, (root, r.stdout, r.stderr)
        assert "기본 뿌리" in r.stderr
        _nothing_written(tmp_path)


def test_deploy_named_port_clash_refused(tmp_path):
    lst = tmp_path / ".config" / "watchdog" / "instances.toml"
    lst.parent.mkdir(parents=True)
    lst.write_text(f'[pub]\nroot = "{tmp_path / ".watchdog-pub"}"\ndeploy_dir = "{tmp_path / "watchdog-pub"}"\n'
                   "port = 8098\n", encoding="utf-8")
    before = lst.read_bytes()
    site = _site(tmp_path, "s2.toml", name="pub2", port=8098, deploy="watchdog-pub2")
    r = _deploy(tmp_path, "--site", str(site), root=tmp_path / ".watchdog-pub2")
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "포트" in r.stderr
    assert lst.read_bytes() == before
    for n in (".watchdog-pub2", "watchdog-pub2", ".watchdog", ".local", "bin"):
        assert not (tmp_path / n).exists(), n


def test_state_paths_follow_root(tmp_path):
    root = tmp_path / "second"
    v = _probe({"WATCHDOG_HOME": str(root), "HOME": str(tmp_path / "home")})
    for k in ("token", "search", "retention", "agents", "push", "sweep", "app_id", "tls_cert", "site", "registry_db",
              "place"):
        assert v[k].startswith(str(root)), (k, v[k])


def test_default_root_unchanged(tmp_path):
    home = tmp_path / "home"
    v = _probe({"HOME": str(home)})
    base = str(home / ".watchdog")
    assert v["token"] == os.path.join(base, "token")
    assert v["site"] == os.path.join(base, "site.toml")
    assert v["registry_db"] == os.path.join(base, "tracker.db")
    assert v["app_id"] == os.path.join(base, "app-console-id")
    assert v["tls_cert"] == os.path.join(base, "tls", "console.crt")


def test_single_env_overrides_win(tmp_path):
    v = _probe({"WATCHDOG_HOME": str(tmp_path / "r"), "HOME": str(tmp_path / "home"),
                "WATCHDOG_TOKEN_FILE": str(tmp_path / "tok"), "WATCHDOG_SITE": str(tmp_path / "s.toml")})
    assert v["token"] == str(tmp_path / "tok")
    assert v["site"] == str(tmp_path / "s.toml")


def test_conftest_drops_inherited_root():
    # 루트 conftest 가 import 전에 지운다 — 이름 있는 벌의 머지 워커가 물려준 값이 시험에 새지 않는다.
    assert "WATCHDOG_HOME" not in os.environ


def test_conftest_drop_runs_before_imports():
    src = open(os.path.join(WD, "conftest.py"), encoding="utf-8").read()
    drop = src.index('os.environ.pop("WATCHDOG_HOME", None)')
    first_local = min(i for i in (src.find("\nimport batch"), src.find("\nimport config"),
                                  src.find("\nfrom tests"), src.find("\nimport tracker")) if i >= 0)
    assert drop < first_local


def test_live_guard_counts_named_root(monkeypatch, tmp_path):
    """사본 콘솔 가드(`github_fake_problem`)는 지금 뿌리의 DB·site.toml 도 운영으로 본다."""
    import config
    root = tmp_path / "pub"
    root.mkdir()
    monkeypatch.setenv("WATCHDOG_HOME", str(root))
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(root / "tracker.db"))
    monkeypatch.setattr(config, "github_fake_on", lambda: True)
    monkeypatch.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://127.0.0.1:1")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    assert "운영 DB" in config.github_fake_problem()
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "copy.db"))
    monkeypatch.setenv("WATCHDOG_SITE", str(root / "site.toml"))
    assert "운영 site.toml" in config.github_fake_problem()
