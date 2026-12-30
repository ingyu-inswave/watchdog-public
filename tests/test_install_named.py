"""이름 있는 벌의 설치·되돌리기(이슈 #20204 판 2 작업 4) — 임시 HOME 에서 `bin/install`·`bin/uninstall` 을 실제로 돌린다.

하네스(가짜 claude·systemctl, 흉내 웹훅·관제소)는 `test_install.py`·`test_uninstall.py` 의 것을 쓴다. 이름 있는 벌은
`WATCHDOG_HOME=<홈>/.watchdog-pub` 와 `--instance pub` 으로 깔고, 같은 HOME 의 기본 벌을 건드리지 않는지 잰다.
"""
import os
import re
import tomllib

import pytest
from test_install import (BASIC, DEPLOY_NAME, FAKE_SYSTEMCTL_LIVE, World, _snapshot,  # noqa: F401
                          stub)
from test_uninstall import FAKE_SYSTEMCTL_UN, _state, _un, _un_ok, _world

# DB 파일 곁의 프로그램이 남기는 표지(`dbdoor.beside`) — 이름이 pid 라 실행마다 다르고, 끝나도 다음 프로그램이 걷을 때까지 남는다(이슈 #20676)
MARKS = r"run/beside/\d+$"
MARK_SKIP = re.compile(r"^\.watchdog(-pub)?/" + MARKS)
NAMED_SKIP = re.compile(r"^\.watchdog(-pub)?/(tracker\.db|" + MARKS + ")")     # 시험 알림이 실행마다 원장에 한 줄을 쓴다


def _root(w):
    return w.home / ".watchdog-pub"


def _named_env(w, **extra):
    return w.env(WATCHDOG_HOME=str(_root(w)), **extra)


def _named_args(w, *extra):
    return (*BASIC, "--instance", "pub", "--webhook-file", str(w.hook_file), *extra)


def _list(w):
    p = w.home / ".config" / "watchdog" / "instances.toml"
    return tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _cmd(w, name="watchdog-pub"):
    return w.home / ".local" / "bin" / name


def _install_default(w, *extra, env=None):
    return w.run_ok(*BASIC, "--webhook-file", str(w.hook_file), *extra, env=env)


# ── 이름 있는 벌 두 번 ───────────────────────────────────────────────

@pytest.fixture(scope="module")
def named(tmp_path_factory, stub):
    w = World(tmp_path_factory.mktemp("named"), stub)
    w.first = w.run_ok(*_named_args(w), env=_named_env(w))
    w.snap1 = _snapshot(w.home, skip=NAMED_SKIP)
    w.second = w.run_ok(*_named_args(w), env=_named_env(w))
    w.snap2 = _snapshot(w.home, skip=NAMED_SKIP)
    return w


def test_named_install_writes_named_site_and_root(named):
    w = named
    site = tomllib.loads((_root(w) / "site.toml").read_text(encoding="utf-8"))
    assert site["instance"]["name"] == "pub"
    assert site["console"]["port"] == 8098
    assert site["paths"]["deploy_dir"] == "~/" + DEPLOY_NAME + "-pub"
    assert not (w.home / ".watchdog").exists(), "이름 있는 벌이 기본 뿌리를 만들었다"
    assert (w.home / (DEPLOY_NAME + "-pub") / "console.py").exists()
    assert not (w.home / DEPLOY_NAME).exists()
    assert (_root(w) / "token").exists() and (_root(w) / "install.json").exists()


def test_named_install_claims_list_line(named):
    w = named
    lst = _list(w)
    assert list(lst) == ["pub"]
    assert lst["pub"] == {"root": str(_root(w)), "deploy_dir": str(w.home / (DEPLOY_NAME + "-pub")), "port": 8098}
    assert "2-1 벌 목록" in w.first.stdout and "벌 목록에 적었다: pub" in w.first.stdout
    assert "벌 목록 — 이미 같다: pub" in w.second.stdout


def test_named_install_command_file_not_symlink(named):
    w = named
    cmd = _cmd(w)
    assert cmd.is_file() and not cmd.is_symlink() and os.access(cmd, os.X_OK)
    text = cmd.read_text(encoding="utf-8")
    assert f"export WATCHDOG_HOME={_root(w)}" in text
    assert str(w.home / (DEPLOY_NAME + "-pub") / "bin" / "watchdog") in text
    assert not os.path.lexists(_cmd(w, "watchdog"))
    assert f"7 watchdog 명령 {cmd}" in w.first.stdout


def test_named_install_skips_claude_plugin_registration(named):
    w = named
    calls = w.log("claude.log")
    assert not any(c.startswith(("plugin marketplace add", "plugin install", "plugin update")) for c in calls), calls
    assert "7 세션 쪽 플러그인 — 복사만 한다(이름 있는 벌은 기본 벌 등록을 쓴다)" in w.first.stdout
    assert (w.home / (DEPLOY_NAME + "-pub") / "claude-plugin" / ".claude-plugin" / "plugin.json").exists()


def test_named_install_twice_is_identical(named):
    w = named
    assert w.snap1 == w.snap2, sorted(set(w.snap1.items()) ^ set(w.snap2.items()))[:10]
    out2 = w.second.stdout
    assert "이미 있다(초안과 같다)" in out2
    assert "  이미 같다 — 건드리지 않았다" in out2
    assert w.log("systemctl.log") == []


def test_named_install_dry_run_writes_nothing(tmp_path, stub):
    w = World(tmp_path, stub)
    r = w.run_ok("--dry-run", *_named_args(w), env=_named_env(w))
    assert _snapshot(w.home, skip=None) == {}
    assert "port = 8098" in r.stdout and 'name = "pub"' in r.stdout
    assert "(dry-run) 벌 목록에 적는다: pub" in r.stdout
    assert f"7 watchdog 명령 {_cmd(w)}" in r.stdout and f"{_cmd(w)} 에 WATCHDOG_HOME" in r.stdout


# ── 같은 HOME 의 기본 벌과 함께 ──────────────────────────────────────

def _default_files(w):
    """기본 벌 몫 — site·뿌리·배포 사본·링크(원장은 뺀다)."""
    snap = _snapshot(w.home, skip=re.compile(r"^\.watchdog/tracker\.db"))
    keep = (".watchdog", DEPLOY_NAME, ".local/bin/watchdog")
    return {k: v for k, v in snap.items()
            if any(k == p or k.startswith(p + "/") for p in keep) and not k.startswith(".watchdog-pub")}


def test_named_install_beside_default_with_systemd(tmp_path, stub):
    """기본 벌을 깐 HOME 에 이름 있는 벌을 깐다 — 기본 벌 파일·유닛은 그대로이고 접미 유닛만 더해진다."""
    w = World(tmp_path, stub, systemctl=FAKE_SYSTEMCTL_LIVE)
    env_def = w.env(WATCHDOG_OPS=stub)
    w.run_ok("--yes", "--name", "시험", "--email", "t@example.com", "--webhook-file", str(w.hook_file), env=env_def)
    unit_dir = w.home / ".config" / "systemd" / "user"
    default_units = {p.name: p.read_text(encoding="utf-8") for p in unit_dir.iterdir() if p.is_file()}
    assert "console.service" in default_units
    before = _default_files(w)
    n = len(w.log("systemctl.log"))
    r = w.run_ok("--yes", "--name", "시험", "--email", "t@example.com", "--instance", "pub",
                 "--webhook-file", str(w.hook_file), env=_named_env(w, WATCHDOG_OPS=stub))
    assert _default_files(w) == before
    now = {p.name: p.read_text(encoding="utf-8") for p in unit_dir.iterdir() if p.is_file()}
    for k, v in default_units.items():
        assert now[k] == v, k
    assert "console-pub.service" in now and "console.service" in now
    assert "Environment=WATCHDOG_HOME=%h/.watchdog-pub" in now["console-pub.service"]     # units.home_form
    calls = w.log("systemctl.log")[n:]
    assert "--user enable console-pub.service" in calls and "--user restart console-pub.service" in calls
    assert not any(c.endswith(" console.service") for c in calls), calls
    assert "console-pub.service 를 (재)기동했다" in r.stdout
    assert os.path.islink(_cmd(w, "watchdog")) and _cmd(w).is_file()


# ── 거절 — 아무것도 쓰지 않는다 ──────────────────────────────────────

def _refused(w, args, env, *needles):
    before = _snapshot(w.home, skip=None)
    r = w.run(*args, env=env)
    assert r.returncode == 2, r.stdout + r.stderr
    for s in needles:
        assert s in r.stderr, (s, r.stderr)
    assert _snapshot(w.home, skip=None) == before
    return r


def test_named_install_refusals(tmp_path, stub):
    w = World(tmp_path, stub)
    hook = ("--webhook-file", str(w.hook_file))
    # 다른 뿌리인데 이름이 없다
    _refused(w, (*BASIC, *hook), _named_env(w), "[instance] name", "--instance")
    # 기본 뿌리에 이름
    _refused(w, (*BASIC, "--instance", "pub", *hook), w.env(), "기본 뿌리")
    # 꼴이 틀린 이름
    _refused(w, (*BASIC, "--instance", "Pub", *hook), _named_env(w), "벌 이름")
    # 목록의 pub 과 같은 포트를 적은 site 의 pub2
    lst = w.home / ".config" / "watchdog" / "instances.toml"
    lst.parent.mkdir(parents=True)
    lst.write_text(f'[pub]\nroot = "{_root(w)}"\ndeploy_dir = "{w.home / "elsewhere"}"\nport = 8098\n', encoding="utf-8")
    r2 = w.home / ".watchdog-pub2"
    r2.mkdir()
    (r2 / "site.toml").write_text('[instance]\nname = "pub2"\n\n[console]\nport = 8098\n\n[paths]\n'
                                  f'deploy_dir = "~/{DEPLOY_NAME}-pub2"\n', encoding="utf-8")
    _refused(w, (*BASIC, "--instance", "pub2", *hook), w.env(WATCHDOG_HOME=str(r2)), "포트 8098")
    # 있는 site 의 이름과 다른 --instance
    _refused(w, (*BASIC, "--instance", "other", *hook), w.env(WATCHDOG_HOME=str(r2)), "--instance(other)")
    # 있는 site 에 이름이 없는데 --instance 로 이름을 준다 — site 가 정본이다
    r3 = w.home / ".watchdog-pub3"
    r3.mkdir()
    (r3 / "site.toml").write_text(f'[paths]\ndeploy_dir = "~/{DEPLOY_NAME}-pub3"\n', encoding="utf-8")
    _refused(w, (*BASIC, "--instance", "pub3", *hook), w.env(WATCHDOG_HOME=str(r3)), "[instance] name")
    assert w.log("claude.log") == []


# ── 걷기 ─────────────────────────────────────────────────────────────

def test_named_uninstall_leaves_default(tmp_path, stub):
    """기본 벌과 이름 있는 벌을 깐 HOME — 이름 있는 벌을 걷으면 그 벌 몫만 사라진다."""
    w = _world(tmp_path, stub, FAKE_SYSTEMCTL_UN)
    w.run_ok("--yes", "--name", "시험", "--email", "t@example.com", "--webhook-file", str(w.hook_file),
             env=w.env(WATCHDOG_OPS=stub))
    w.run_ok("--yes", "--name", "시험", "--email", "t@example.com", "--instance", "pub",
             "--webhook-file", str(w.hook_file), env=_named_env(w, WATCHDOG_OPS=stub))
    unit_dir = w.home / ".config" / "systemd" / "user"
    all_units = sorted(p.name for p in unit_dir.iterdir() if p.is_file())
    pub_units = [u for u in all_units if re.search(r"-pub\.(service|timer|path)$", u)]
    default_units = {u: (unit_dir / u).read_text(encoding="utf-8") for u in all_units if u not in pub_units}
    assert "console-pub.service" in pub_units and "console.service" in default_units
    before = _default_files(w)
    mk, pl = _state(w, "marketplaces.json"), _state(w, "plugins.json")
    assert mk and pl
    n_claude = len(w.log("claude.log"))

    # dry-run — 아무것도 안 바뀐다
    snap = _snapshot(w.home, skip=None)
    r = _un_ok(w, "--dry-run", "--yes", env=_named_env(w))
    assert _snapshot(w.home, skip=None) == snap
    assert "(dry-run) 벌 목록에서 뺀다: pub" in r.stdout

    n_sys = len(w.log("systemctl.log"))
    r = _un_ok(w, "--yes", env=_named_env(w))
    out = r.stdout
    now = sorted(p.name for p in unit_dir.iterdir() if p.is_file())
    assert now == sorted(default_units), now
    for u, text in default_units.items():
        assert (unit_dir / u).read_text(encoding="utf-8") == text, u
    calls = w.log("systemctl.log")[n_sys:]
    assert "--user stop console-pub.service" in calls
    assert not any(c.endswith(" console.service") for c in calls), calls
    assert not os.path.lexists(_cmd(w))
    assert _list(w) == {}
    assert not (w.home / (DEPLOY_NAME + "-pub")).exists()
    assert _default_files(w) == before
    assert os.path.islink(_cmd(w, "watchdog"))
    assert _state(w, "marketplaces.json") == mk and _state(w, "plugins.json") == pl
    assert not any(c.startswith(("plugin uninstall", "plugin marketplace remove"))
                   for c in w.log("claude.log")[n_claude:])
    assert "4 세션 쪽 플러그인 — 건너뜀(이름 있는 벌은 기본 벌 등록을 쓴다)" in out
    assert "벌 목록에서 뺐다: pub" in out
    assert (_root(w) / "site.toml").exists(), "--yes 는 데이터를 남긴다"

    # 두 번째 — 바꿀 것이 없다
    snap = _snapshot(w.home, skip=MARK_SKIP)
    r = _un_ok(w, "--yes", env=_named_env(w))
    assert _snapshot(w.home, skip=MARK_SKIP) == snap
    assert "벌 목록 — 이미 없다: pub" in r.stdout


def test_named_uninstall_keeps_foreign_command_file(tmp_path, stub):
    w = _world(tmp_path, stub)
    w.run_ok(*_named_args(w), env=_named_env(w))
    cmd = _cmd(w)
    cmd.write_text("#!/bin/sh\necho 사람이 둔 것\n", encoding="utf-8")
    r = _un_ok(w, "--no-systemd", "--yes", env=_named_env(w))
    assert cmd.read_text(encoding="utf-8") == "#!/bin/sh\necho 사람이 둔 것\n"
    assert "지우지 않는다" in r.stdout


def test_named_uninstall_refusals(tmp_path, stub):
    w = _world(tmp_path, stub)
    root = _root(w)
    # 다른 뿌리 + 이름을 모른다(site·목록 둘 다 없다)
    r = _un(w, "--yes", env=_named_env(w))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "걷을 벌을 모른다" in r.stderr
    assert not root.exists()
    # 기본 뿌리에 이름 있는 site
    (w.home / ".watchdog").mkdir()
    (w.home / ".watchdog" / "site.toml").write_text('[instance]\nname = "pub"\n', encoding="utf-8")
    before = _snapshot(w.home, skip=None)
    r = _un(w, "--yes", env=w.env())
    assert r.returncode == 2, r.stdout + r.stderr
    assert "기본 뿌리" in r.stderr
    assert _snapshot(w.home, skip=None) == before


# ── 리뷰 수리(Important 1·2, Minor 1·4) ───────────────────────────────

def _units(w):
    d = w.home / ".config" / "systemd" / "user"
    return {p.name: p.read_text(encoding="utf-8") for p in d.iterdir() if p.is_file()} if d.is_dir() else {}


def test_named_first_cannot_take_default_draft_deploy_dir(tmp_path, stub):
    """리뷰 실험 (i) 앞쪽 — 기본 site 가 아직 없을 때 이름 있는 벌이 기본 벌 초안 배포 자리(홈 아래 watchdog)를 적으면
    아무것도 쓰기 전에 거절한다. 그대로 두면 나중의 기본 벌 설치가 같은 자리에 깔린다."""
    w = World(tmp_path, stub)
    _root(w).mkdir()
    (_root(w) / "site.toml").write_text(f'[instance]\nname = "pub"\n\n[console]\nport = 8098\n\n[paths]\n'
                                        f'deploy_dir = "~/{DEPLOY_NAME}"\n', encoding="utf-8")
    _refused(w, (*BASIC, "--instance", "pub", "--webhook-file", str(w.hook_file)), _named_env(w), "기본 벌")


def test_named_uninstall_refuses_deploy_dir_of_default(tmp_path, stub):
    """리뷰 실험 (i) — 이름 있는 벌의 site 배포 자리가 기본 벌 배포 자리와 같은 HOME(고치기 전 판이 허락하던 꼴)에서
    그 벌을 걷으면 rc 2 로 서고 기본 벌 유닛·배포 사본·벌 목록은 그대로다."""
    w = _world(tmp_path, stub, FAKE_SYSTEMCTL_UN)
    w.run_ok("--yes", "--name", "시험", "--email", "t@example.com", "--webhook-file", str(w.hook_file),
             env=w.env(WATCHDOG_OPS=stub))
    w.run_ok("--yes", "--name", "시험", "--email", "t@example.com", "--instance", "pub",
             "--webhook-file", str(w.hook_file), env=_named_env(w, WATCHDOG_OPS=stub))
    site = _root(w) / "site.toml"
    site.write_text(site.read_text(encoding="utf-8").replace(f'"~/{DEPLOY_NAME}-pub"', f'"~/{DEPLOY_NAME}"'),
                    encoding="utf-8")
    assert f'deploy_dir = "~/{DEPLOY_NAME}"\n' in site.read_text(encoding="utf-8")
    units = _units(w)
    assert "console.service" in units and "console-pub.service" in units
    before = _snapshot(w.home, skip=None)
    n = len(w.log("systemctl.log"))
    for args in (("--yes",), ("--dry-run", "--yes")):
        r = _un(w, *args, env=_named_env(w))
        assert r.returncode == 2, r.stdout + r.stderr
        assert "기본 벌" in r.stderr and "아무것도 바꾸지 않았다" in r.stderr
        assert _snapshot(w.home, skip=None) == before
    assert w.log("systemctl.log")[n:] == []
    assert _units(w) == units and (w.home / DEPLOY_NAME / "console.py").exists()


def _named_with_units(tmp_path, stub):
    w = _world(tmp_path, stub, FAKE_SYSTEMCTL_UN)
    w.run_ok("--yes", "--name", "시험", "--email", "t@example.com", "--instance", "pub",
             "--webhook-file", str(w.hook_file), env=_named_env(w, WATCHDOG_OPS=stub))
    assert "console-pub.service" in _units(w) and list(_list(w)) == ["pub"]
    (_root(w) / "site.toml").unlink()
    return w


def test_named_uninstall_without_site_uses_list_deploy_dir(tmp_path, stub):
    """리뷰 실험 (ii) — site.toml 을 지운 이름 있는 벌을 걷으면 벌 목록 줄의 배포 자리로 유닛·명령 파일·배포 사본을 걷고
    그다음에 줄을 뺀다. 유닛이 도는데 줄만 사라진 상태가 남지 않는다."""
    w = _named_with_units(tmp_path, stub)
    r = _un_ok(w, "--yes", env=_named_env(w))
    assert "(벌 목록의 줄)" in r.stdout
    assert not any(n.endswith(("-pub.service", "-pub.timer", "-pub.path")) for n in _units(w)), _units(w)
    assert "--user stop console-pub.service" in w.log("systemctl.log")
    assert not os.path.lexists(_cmd(w))
    assert not (w.home / (DEPLOY_NAME + "-pub")).exists()
    assert _list(w) == {}
    assert "벌 목록에서 뺐다: pub" in r.stdout


def test_named_uninstall_keeps_list_line_while_units_remain(tmp_path, stub):
    """--no-systemd 로 걷어 유닛이 남으면 목록 줄도 남긴다 — 다음 설치가 그 포트를 다시 내주지 않고 다시 걷을 길이 남는다."""
    w = _named_with_units(tmp_path, stub)
    r = _un_ok(w, "--no-systemd", "--yes", env=_named_env(w))
    assert "console-pub.service" in _units(w)
    assert list(_list(w)) == ["pub"]
    assert "줄을 남겼다: pub" in r.stdout
    _un_ok(w, "--yes", env=_named_env(w))                          # 고쳐 다시 — 이제 걷힌다
    assert "console-pub.service" not in _units(w) and _list(w) == {}


def test_named_uninstall_keeps_list_line_when_deploy_dir_untrusted(tmp_path, stub):
    """목록 줄의 배포 자리를 못 믿으면(배포 사본 표식이 없다) 유닛을 건드리지 않고 줄도 남긴다."""
    w = _named_with_units(tmp_path, stub)
    (w.home / (DEPLOY_NAME + "-pub") / "console.py").unlink()     # 표식 지움 — 배포 자리를 믿지 않는다
    r = _un_ok(w, "--yes", env=_named_env(w))
    assert "console-pub.service" in _units(w)
    assert list(_list(w)) == ["pub"] and "줄을 남겼다: pub" in r.stdout


def test_named_uninstall_broken_list_refuses_before_anything(tmp_path, stub):
    """깨진 벌 목록은 1 확인에서 rc 2 다 — 유닛·명령 파일·배포 사본을 걷은 뒤에 6-1 에서 서지 않는다(리뷰 Minor 4)."""
    w = _world(tmp_path, stub, FAKE_SYSTEMCTL_UN)
    w.run_ok("--yes", "--name", "시험", "--email", "t@example.com", "--instance", "pub",
             "--webhook-file", str(w.hook_file), env=_named_env(w, WATCHDOG_OPS=stub))
    (w.home / ".config" / "watchdog" / "instances.toml").write_text("[pub\n", encoding="utf-8")
    before = _snapshot(w.home, skip=None)
    n = len(w.log("systemctl.log"))
    r = _un(w, "--yes", env=_named_env(w))
    assert r.returncode == 2 and "거절:" in r.stderr, r.stdout + r.stderr
    assert _snapshot(w.home, skip=None) == before and w.log("systemctl.log")[n:] == []


def test_named_install_accepts_string_port_in_site(tmp_path, stub):
    """있는 site 의 `port = "8099"` — config 가 받는 꼴이라 설치도 받고 목록에 정수로 적는다(리뷰 Minor 1)."""
    w = World(tmp_path, stub)
    _root(w).mkdir()
    (_root(w) / "site.toml").write_text(f'[instance]\nname = "pub"\n\n[console]\nport = "8099"\n\n[paths]\n'
                                        f'deploy_dir = "~/{DEPLOY_NAME}-pub"\n', encoding="utf-8")
    w.run_ok(*_named_args(w), env=_named_env(w))
    assert _list(w)["pub"]["port"] == 8099


def test_default_install_broken_site_keeps_old_error(tmp_path, stub):
    """기본 벌의 깨진 site.toml 은 옛 길 그대로 — rc 1 「사이트 설정이 깨졌다 — 고친 뒤 다시 돌려라」(벌 가드의 rc 2 거절이
    아니다, 리뷰 Minor 1)."""
    w = World(tmp_path, stub)
    (w.home / ".watchdog").mkdir()
    (w.home / ".watchdog" / "site.toml").write_text("[console\nbroken", encoding="utf-8")
    r = w.run(*BASIC, "--webhook-file", str(w.hook_file), env=w.env())
    assert r.returncode == 1, r.stdout + r.stderr
    assert "사이트 설정이 깨졌다" in r.stderr and "고친 뒤 다시 돌려라" in r.stderr and "거절:" not in r.stderr
