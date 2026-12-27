"""유닛 템플릿 렌더 엔진 `units.py` 와 `bin/units`(이슈 #1053, 3단계 판 D).

임시 트리에서 잰다 — `tmp_path` 에 핵심 자리(`config.WD_DIR` 를 monkeypatch)와 `plugins/<이름>/plugin.py`·
`systemd/*.in` 을 짓고 `plugins_dir=` 와 env 로 고른다. 진짜 `~/.config/systemd/user` 와 진짜 systemctl 에
닿지 않는다 — 설치 쪽은 `unit_dir=` 에 임시 디렉터리를, systemctl 자리에 받은 인자를 적는 가짜 함수를 준다.
`config` 의 상수(`CLI_ROOT`, `DEPLOY_DIR`, `TLS_*`, `CONSOLE_BIND`)는 import 때 정해지므로 값 쪽은 자식
프로세스에서 임시 site 와 임시 HOME 으로 싣는다(`test_site.py` 와 같은 꼴).

테스트 값의 IP 는 문서용 대역 192.0.2.0/24, 홈 경로는 `tmp_path` 만 쓴다."""
import glob
import json
import os
import subprocess
import sys

import pytest

import config
import units

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(WD, "bin", "units")
SCRUB_PREFIXES = ("WATCHDOG_", "OPS_SVC_", "ESQ_CS_", "PYTEST_")


def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(SCRUB_PREFIXES)}
    env.update(extra)
    return env


def _child_values(tmp_path, site_text):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    site = tmp_path / "site.toml"
    site.write_text(site_text, encoding="utf-8")
    code = "import json, units; print(json.dumps(units.values()))"
    p = subprocess.run([sys.executable, "-c", code], cwd=WD, capture_output=True, text=True, timeout=120,
                       env=_clean_env(HOME=str(home), WATCHDOG_SITE=str(site), WATCHDOG_PLUGIN_PATH=""))
    assert p.returncode == 0, p.stderr
    return home, json.loads(p.stdout)


def _plugin(root, name, unit_files):
    d = root / name
    (d / "systemd").mkdir(parents=True)
    (d / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    for fn, text in unit_files.items():
        (d / "systemd" / fn).write_text(text, encoding="utf-8")
    return d


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """핵심 자리 하나, 플러그인 둘(alpha, beta). 바깥 플러그인 경로는 없다."""
    core = tmp_path / "core"
    (core / "systemd").mkdir(parents=True)
    (core / "systemd" / "tick.service.in").write_text("ExecStart=@WD_DIR@/tick.py\n", encoding="utf-8")
    (core / "systemd" / "tick.timer.in").write_text("[Timer]\nOnCalendar=*:0/5\n", encoding="utf-8")
    (core / "systemd" / "README").write_text("템플릿이 아니다\n", encoding="utf-8")
    monkeypatch.setattr(config, "WD_DIR", str(core))
    plugins = tmp_path / "plugins"
    _plugin(plugins, "alpha", {"alpha-sync.service.in": "ExecStart=@DEPLOY_DIR@/a.py\n",
                               "alpha-sync.timer.in": "[Timer]\n"})
    _plugin(plugins, "beta", {"beta.service.in": "ExecStart=/usr/bin/true\n"})
    return {"core": core, "plugins": str(plugins), "env": {"WATCHDOG_PLUGIN_PATH": ""}}


# ── 값과 %h 꼴 ──────────────────────────────────────────────────────────────

def test_render_fills_placeholders(tmp_path):
    home = tmp_path / "home"
    site = (f'[paths]\ncli_bin = "{home}/src/wd/bin"\ndeploy_dir = "~/dep/"\n'
            f'[tls]\ncert = "~/.watchdog/tls/a.crt"\nkey = "{home}/k.key"\n'
            '[console]\nbind = "192.0.2.10"\n')
    _home, vals = _child_values(tmp_path, site)
    assert vals == {"WD_DIR": "%h/src/wd", "DEPLOY_DIR": "%h/dep",
                    "TLS_CERT": "%h/.watchdog/tls/a.crt", "TLS_KEY": "%h/k.key",
                    "CONSOLE_BIND": "192.0.2.10", "PYTHON": "/usr/bin/python3", "PATH_ENV": "",
                    "WD_HOME": "%h/.watchdog"}
    assert set(vals) == set(units.NAMES)
    text = ("A=@WD_DIR@ B=@DEPLOY_DIR@-personal C=@TLS_CERT@ D=@TLS_KEY@ E=@CONSOLE_BIND@ F=@PYTHON@"
            " f=user@example.com\n")
    assert units.render_text(text, vals) == (
        "A=%h/src/wd B=%h/dep-personal C=%h/.watchdog/tls/a.crt D=%h/k.key E=192.0.2.10 F=/usr/bin/python3"
        " f=user@example.com\n")


def test_home_paths_render_as_percent_h(tmp_path):
    home = str(tmp_path / "u")
    assert units.home_form(home, home) == "%h"
    assert units.home_form(home + "/", home) == "%h"
    assert units.home_form(home + "/a/b/", home) == "%h/a/b"
    assert units.home_form(home + "/a", home + "/") == "%h/a"
    assert units.home_form("~/x/y", home) == "%h/x/y"
    assert units.home_form("~", home) == "%h"
    # 글자 접두가 아니라 경로 조각 — 홈 `<tmp>/u` 에 대해 `<tmp>/ux` 는 홈 밖이다.
    other = str(tmp_path / "ux" / "a")
    assert units.home_form(other, home) == other
    assert units.home_form("/usr/bin/python3", home) == "/usr/bin/python3"


def test_deploy_dir_falls_back_to_wd_dir(tmp_path):
    home = tmp_path / "home"
    _h, vals = _child_values(tmp_path, f'[paths]\ncli_bin = "{home}/src/wd/bin"\n')
    assert vals["DEPLOY_DIR"] == vals["WD_DIR"] == "%h/src/wd"
    # 사이트 설정이 없으면 둘 다 이 관제소 디렉터리 자체다.
    _h, vals = _child_values(tmp_path, "")
    assert vals["DEPLOY_DIR"] == vals["WD_DIR"] == units.home_form(WD, str(home))
    assert vals["DEPLOY_DIR"]


# ── 유닛 Python 경로(이슈 #1165, 팀 콘솔 P7 A1) ──────────────────────────────

PATH_LINE = "Environment=PATH=%h/.local/bin:/usr/bin:/bin"


def _child_render_real(tmp_path, site_text):
    """진짜 핵심 템플릿을 임시 site 로 렌더 → {유닛 이름: 글}. 개인 플러그인 경로는 비운다."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    site = tmp_path / "site.toml"
    site.write_text(site_text, encoding="utf-8")
    code = "import json, units; print(json.dumps({n: t for n, (_o, t) in units.render().items()}))"
    p = subprocess.run([sys.executable, "-c", code], cwd=WD, capture_output=True, text=True, timeout=120,
                       env=_clean_env(HOME=str(home), WATCHDOG_SITE=str(site), WATCHDOG_PLUGIN_PATH=""))
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


OLD_RENDER_COMMIT = "68a497878"      # A1 이전 — 템플릿에 `/usr/bin/python3` 가 글자로 있던 마지막 판

# 그 판 뒤에 줄을 **더하기만** 한 템플릿 — 옛 렌더의 줄이 새 렌더에 같은 순서로 다 있어야 한다.
GREW_SINCE_OLD = {
    "systemd/talk-index.service.in": "이슈 #1382 — 본문 색인 타이머 백업 `ExecStart=-… indexer.py once`",
    "systemd/talk-index.timer.in": "이슈 #1382 — 그 백업을 적은 주석 한 줄",
    "systemd/merge-worker.service.in": "이슈 #1456 — 저장소별 게이트 시한과 drain 상한을 적은 주석 세 줄",
}


def _is_subsequence(old, new):
    it = iter(new)
    return all(line in it for line in old)


def _old_template(rel):
    p = subprocess.run(["git", "show", f"{OLD_RENDER_COMMIT}:tools/watchdog/{rel}"], cwd=WD,
                       capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        pytest.skip(f"옛 판 {OLD_RENDER_COMMIT} 을 읽을 수 없다(얕은 복제?): {p.stderr.strip()}")
    return p.stdout


def test_units_python_default_is_usr_bin_python3(tmp_path):
    """site 에 값이 없으면 그린 유닛은 옛 렌더와 글자 그대로 같다(PATH 줄도 없다) — 개인 모드는 안 바뀐다."""
    home, vals = _child_values(tmp_path, "")
    got = _child_render_real(tmp_path, "")
    assert vals["PYTHON"] == "/usr/bin/python3" and vals["PATH_ENV"] == ""
    checked = 0
    for fn in sorted(glob.glob(os.path.join(WD, "systemd", "*.in")) + glob.glob(os.path.join(WD, "plugins", "*", "systemd", "*.in"))):
        rel = os.path.relpath(fn, WD)
        name = os.path.basename(fn)[:-len(units.SUFFIX)]
        assert name in got, name
        want = units.render_text(_old_template(rel), vals)
        if rel in GREW_SINCE_OLD:
            assert _is_subsequence(want.splitlines(), got[name].splitlines()), name
        else:
            assert got[name] == want, name
        assert "PATH=" not in got[name] and "@" not in got[name].replace("user@", ""), name
        checked += 1
    assert checked >= 13
    assert "ExecStart=/usr/bin/python3 " in got["console.service"]


@pytest.mark.parametrize("body", ['python = ""\n', 'python = "   "\n', 'python = "/usr/bin/python3"\n'])
def test_units_python_blank_or_default_value_is_default(tmp_path, body):
    got = _child_render_real(tmp_path, "[console]\n" + body)
    assert "ExecStart=/usr/bin/python3 " in got["console.service"]
    assert not [n for n, t in got.items() if "PATH=" in t]


def test_units_python_from_site(tmp_path):
    got = _child_render_real(tmp_path, '[console]\npython = "/usr/bin/python3.11"\n')
    seen = []
    for n, t in got.items():
        for ln in t.splitlines():
            if ln.startswith("ExecStart=") and "python" in os.path.basename(ln.split()[0]):
                seen.append((n, ln))
                # `-` 는 실패를 유닛 실패로 올리지 않는 systemd 접두(talk-index 의 색인 백업)
                assert ln.replace("ExecStart=-", "ExecStart=", 1).startswith("ExecStart=/usr/bin/python3.11 "), (n, ln)
    assert {n for n, _ in seen} >= {"console.service", "watchdog.service", "talk-index.service",
                                    "merge-worker.service", "calsync.service"}
    assert not [n for n, t in got.items() if "ExecStart=/usr/bin/python3 " in t]
    # 기본이 아니면 서비스 유닛마다 PATH 줄이 한 번(주석과 함께) 실리고, timer 에는 없다.
    for n, t in got.items():
        assert t.count(PATH_LINE + "\n") == (1 if n.endswith(".service") else 0), n
    assert units.PATH_ENV_TEXT.splitlines()[0] in got["merge-worker.service"]


def test_units_python_home_path_renders_percent_h(tmp_path):
    home = tmp_path / "home"
    got = _child_render_real(tmp_path, f'[console]\npython = "{home}/.local/bin/python3.11"\n')
    assert "ExecStart=%h/.local/bin/python3.11 " in got["console.service"]


# ── 렌더 ─────────────────────────────────────────────────────────────────────

def test_render_drops_sole_empty_placeholder_line():
    vals = {"PATH_ENV": "", "X": "x"}
    assert units.render_text("[Service]\n@PATH_ENV@\nA=@X@\n", vals) == "[Service]\nA=x\n"
    assert units.render_text("[Service]\n@PATH_ENV@\nA=@X@\n", {"PATH_ENV": "P=1", "X": "x"}) == \
        "[Service]\nP=1\nA=x\n"
    # 줄 안의 빈 값은 줄을 지우지 않는다.
    assert units.render_text("A=@PATH_ENV@\n", vals) == "A=\n"


def test_render_rejects_unknown_placeholder(tmp_path, tree):
    vals = dict.fromkeys(units.NAMES, "v")
    with pytest.raises(units.UnitError) as e:
        units.render_text("[Service]\nExecStart=@NOPE@ x.py\n", vals, where="x.service.in")
    assert "x.service.in:2" in str(e.value) and "@NOPE@" in str(e.value)
    # 소문자·메일 꼴은 자리표시자가 아니다.
    assert units.render_text("a@b@c user@example.com\n", vals) == "a@b@c user@example.com\n"
    (tree["core"] / "systemd" / "bad.service.in").write_text("X=1\nY=@NOPE@\n", encoding="utf-8")
    with pytest.raises(units.UnitError) as e:
        units.render(env=tree["env"], plugins_dir=tree["plugins"])
    assert "bad.service.in:2" in str(e.value) and "@NOPE@" in str(e.value)


def test_units_follow_enabled_plugins(tree):
    allp = units.render(env=tree["env"], plugins_dir=tree["plugins"])
    assert [(n, o) for n, (o, _t) in allp.items()] == [
        ("alpha-sync.service", "alpha"), ("alpha-sync.timer", "alpha"), ("beta.service", "beta"),
        ("tick.service", "core"), ("tick.timer", "core")]
    off = units.render(env={**tree["env"], "WATCHDOG_PLUGINS": "beta"}, plugins_dir=tree["plugins"])
    assert sorted(off) == ["beta.service", "tick.service", "tick.timer"]
    none = units.templates(env={**tree["env"], "WATCHDOG_PLUGINS": ""}, plugins_dir=tree["plugins"])
    assert [(o, n) for o, n, _p in none] == [("core", "tick.service"), ("core", "tick.timer")]


def test_unit_name_clash_refuses(tree):
    (tree["core"] / "systemd" / "beta.service.in").write_text("[Service]\n", encoding="utf-8")
    with pytest.raises(units.UnitError) as e:
        units.templates(env=tree["env"], plugins_dir=tree["plugins"])
    assert "beta.service" in str(e.value) and "core" in str(e.value)
    # 겹치는 플러그인을 끄면 풀린다.
    got = units.templates(env={**tree["env"], "WATCHDOG_PLUGINS": "alpha"}, plugins_dir=tree["plugins"])
    assert ("core", "beta.service") in [(o, n) for o, n, _p in got]


# ── 대조와 설치 ─────────────────────────────────────────────────────────────

class FakeSystemctl:
    def __init__(self, enabled=(), active=()):
        self.calls = []
        self.enabled = set(enabled)
        self.active = set(active)

    def __call__(self, args):
        self.calls.append(list(args))
        if args[0] == "is-enabled":
            return (0, "enabled\n") if args[1] in self.enabled else (1, "disabled\n")
        if args[0] == "is-active":
            return (0, "active\n") if args[1] in self.active else (3, "inactive\n")
        if args[0] in ("enable", "reenable"):
            self.enabled.add(args[1])
        if args[0] == "start":
            self.active.add(args[1])
        return 0, ""


def test_check_reports_missing_changed_symlink_and_disabled_timer(tmp_path):
    unit_dir = tmp_path / "user"
    unit_dir.mkdir()
    rendered = {n: ("core", f"[Unit]\nDescription={n}\n") for n in
                ("a.service", "b.service", "c.service", "d.timer", "e.service", "f.timer")}
    (unit_dir / "b.service").write_text("[Unit]\nDescription=old\n", encoding="utf-8")
    outside = tmp_path / "repo" / "c.service"
    outside.parent.mkdir()
    outside.write_text(rendered["c.service"][1], encoding="utf-8")   # 내용은 같다 — 그래도 심링크는 실패
    (unit_dir / "c.service").symlink_to(outside)
    for n in ("d.timer", "e.service", "f.timer"):
        (unit_dir / n).write_text(rendered[n][1], encoding="utf-8")
    fake = FakeSystemctl(enabled={"f.timer"})
    fails = units.check(rendered, unit_dir=str(unit_dir), systemctl=fake)
    assert len(fails) == 4, fails
    assert "a.service" in fails[0] and "없다" in fails[0]
    assert "b.service" in fails[1] and "다르다" in fails[1]
    assert "c.service" in fails[2] and "심링크" in fails[2]
    assert "d.timer" in fails[3] and "enable" in fails[3]
    assert all(c[0] == "is-enabled" for c in fake.calls)            # 읽기 동사만
    fake.enabled.add("d.timer")
    (unit_dir / "a.service").write_text(rendered["a.service"][1], encoding="utf-8")
    (unit_dir / "b.service").write_text(rendered["b.service"][1], encoding="utf-8")
    (unit_dir / "c.service").unlink()
    (unit_dir / "c.service").write_text(rendered["c.service"][1], encoding="utf-8")
    assert units.check(rendered, unit_dir=str(unit_dir), systemctl=fake) == []


def test_install_replaces_symlink_reenables_and_reloads(tmp_path):
    unit_dir = tmp_path / "user"
    wants = unit_dir / "timers.target.wants"
    wants.mkdir(parents=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "sync.timer").write_text("[Timer]\nOnCalendar=daily\n", encoding="utf-8")
    (unit_dir / "sync.timer").symlink_to(repo / "sync.timer")
    (wants / "sync.timer").symlink_to(repo / "sync.timer")              # 밖을 가리키는 wants 링크
    (unit_dir / "keep.timer").write_text("[Timer]\n", encoding="utf-8")
    (wants / "keep.timer").symlink_to(unit_dir / "keep.timer")          # 안을 가리킨다 — 그대로
    rendered = {"sync.timer": ("alpha", "[Timer]\nOnCalendar=daily\n"),
                "sync.service": ("alpha", "[Service]\nExecStart=/usr/bin/true\n"),
                "keep.timer": ("core", "[Timer]\n"),
                "new.timer": ("core", "[Timer]\nOnBootSec=1min\n")}
    plan = units.plan_install(rendered, unit_dir=str(unit_dir))
    assert [(n, k) for n, k, _d in plan] == [("new.timer", "new"), ("sync.service", "new"),
                                             ("sync.timer", "symlink")]
    fake = FakeSystemctl(enabled={"keep.timer"}, active={"keep.timer", "sync.timer"})
    done = units.install(rendered, unit_dir=str(unit_dir), systemctl=fake)
    assert fake.calls.count(["daemon-reload"]) == 1
    assert ["reenable", "sync.timer"] in fake.calls
    assert ["enable", "new.timer"] in fake.calls
    assert not any(c[0] in ("reenable", "enable") and c[1] == "keep.timer" for c in fake.calls)
    assert [c for c in fake.calls if c[0] in ("restart", "start")] == [["start", "new.timer"]]
    assert fake.calls.index(["daemon-reload"]) < fake.calls.index(["reenable", "sync.timer"])
    assert not (unit_dir / "sync.timer").is_symlink()
    assert (unit_dir / "sync.timer").read_text(encoding="utf-8") == rendered["sync.timer"][1]
    assert (repo / "sync.timer").read_text(encoding="utf-8") == rendered["sync.timer"][1]
    assert (unit_dir / "new.timer").read_text(encoding="utf-8") == rendered["new.timer"][1]
    assert "reenable sync.timer" in done and "daemon-reload" in done
    assert not [p for p in os.listdir(unit_dir) if p.startswith(".")]   # 임시 파일이 안 남는다
    assert units.plan_install(rendered, unit_dir=str(unit_dir)) == []


def test_install_starts_timers_that_are_not_running(tmp_path):
    """`enable` 은 다음 부팅의 timers.target 에 걸 뿐이라 새 설치의 timer 가 재부팅 전까지 inactive 였다(#1262).
    새로 켠 timer, 켜져 있지만 멈춘 timer 는 `start` 하고, 이미 도는 timer 와 service 는 건드리지 않는다."""
    unit_dir = tmp_path / "user"
    rendered = {"fresh.timer": ("core", "[Timer]\nOnBootSec=2min\n"),
                "fresh.service": ("core", "[Service]\nExecStart=/usr/bin/true\n"),
                "stopped.timer": ("core", "[Timer]\nOnCalendar=daily\n"),
                "running.timer": ("core", "[Timer]\nOnCalendar=*:0/10\n")}
    fake = FakeSystemctl(enabled={"stopped.timer", "running.timer"}, active={"running.timer"})
    done = units.install(rendered, unit_dir=str(unit_dir), systemctl=fake)
    starts = [c for c in fake.calls if c[0] in ("start", "restart")]
    assert starts == [["start", "fresh.timer"], ["start", "stopped.timer"]]
    assert fake.calls.index(["enable", "fresh.timer"]) < fake.calls.index(["start", "fresh.timer"])
    assert "start fresh.timer" in done and "start stopped.timer" in done
    assert fake.active == {"fresh.timer", "stopped.timer", "running.timer"}
    fake.calls.clear()
    units.install(rendered, unit_dir=str(unit_dir), systemctl=fake)       # 다시 쳐도 아무것도 안 켠다
    assert not [c for c in fake.calls if c[0] in ("enable", "reenable", "start", "restart")]


def test_install_stops_when_start_fails(tmp_path):
    class Failing(FakeSystemctl):
        def __call__(self, args):
            rc, out = super().__call__(args)
            return (1, "") if args[0] == "start" else (rc, out)

    with pytest.raises(units.UnitError, match="start fresh.timer"):
        units.install({"fresh.timer": ("core", "[Timer]\nOnBootSec=2min\n")},
                      unit_dir=str(tmp_path / "user"), systemctl=Failing())


# ── CLI ─────────────────────────────────────────────────────────────────────

def _cli(tmp_path, *args, home=None):
    """임시 HOME, 사이트 설정 없음, 바깥 플러그인 경로에 임시 플러그인 `unitprobe` 하나."""
    home = home or tmp_path / "home"
    home.mkdir(exist_ok=True)
    extra = tmp_path / "extra"
    if not extra.exists():
        _plugin(extra, "unitprobe", {"unitprobe.service.in": "ExecStart=@WD_DIR@/probe.py\n"})
    env = _clean_env(HOME=str(home), WATCHDOG_SITE=str(tmp_path / "nosite.toml"),
                     WATCHDOG_PLUGIN_PATH=str(extra))
    return subprocess.run([sys.executable, BIN, *args], cwd=WD, env=env, capture_output=True, text=True,
                          timeout=120)


def test_install_without_yes_writes_nothing(tmp_path):
    home = tmp_path / "home"
    p = _cli(tmp_path, "install", home=home)
    assert p.returncode == 0, p.stderr
    assert "new\tunitprobe.service" in p.stdout
    assert "--yes" in p.stdout
    assert not (home / ".config").exists()
    r = _cli(tmp_path, "render", home=home)
    assert r.returncode == 0, r.stderr
    assert "unitprobe\tunitprobe.service" in r.stdout.splitlines()
    c = _cli(tmp_path, "check", home=home)
    assert c.returncode == 1
    assert "unitprobe.service" in c.stderr and "install --yes" in c.stderr
    assert not (home / ".config").exists()


def test_render_out_refuses_nonempty_dir(tmp_path):
    full = tmp_path / "full"
    full.mkdir()
    (full / "keep.txt").write_text("x\n", encoding="utf-8")
    p = _cli(tmp_path, "render", "--out", str(full))
    assert p.returncode == 1 and "비어 있지 않다" in p.stderr
    assert os.listdir(full) == ["keep.txt"]
    out = tmp_path / "out"
    p = _cli(tmp_path, "render", "--out", str(out))
    assert p.returncode == 0, p.stderr
    # 임시 HOME 밖의 관제소 디렉터리라 `%h` 꼴이 아니라 절대 경로 그대로다.
    assert (out / "unitprobe.service").read_text(encoding="utf-8") == f"ExecStart={WD}/probe.py\n"
    assert "unitprobe.service" in os.listdir(out) and "유닛" in p.stdout


# ── 꺼진 플러그인의 남은 유닛(이슈 #20187) ─────────────────────────────────────

def test_stale_finds_only_our_units_of_disabled_plugins(tree, tmp_path):
    """플러그인을 켜고 깐 뒤 끄면 그 유닛이 남는다 — 렌더 글과 같거나 배포 자리를 가리키는 일반 파일만 「우리 것」이다."""
    env_on = tree["env"]
    env_off = {**tree["env"], "WATCHDOG_PLUGINS": "beta"}               # alpha 를 껐다
    unit_dir = tmp_path / "user"
    unit_dir.mkdir()
    full = units.render(env=env_on, plugins_dir=tree["plugins"])
    for name, (_o, text) in full.items():                                 # 켠 채 깐 상태
        (unit_dir / name).write_text(text, encoding="utf-8")
    off = units.render(env=env_off, plugins_dir=tree["plugins"])
    got = units.stale(off, env=env_off, plugins_dir=tree["plugins"], unit_dir=str(unit_dir))
    # alpha-sync.service 는 배포 자리를 가리키고 alpha-sync.timer 는 렌더 글과 같다 — 둘 다 걷는다.
    assert got == [("alpha", "alpha-sync.service"), ("alpha", "alpha-sync.timer")]
    # 남이 고친 같은 이름(배포 자리도 렌더 글도 아님)과 심링크는 건드리지 않는다.
    (unit_dir / "alpha-sync.timer").write_text("[Timer]\nOnCalendar=daily\n", encoding="utf-8")
    (unit_dir / "alpha-sync.service").unlink()
    (unit_dir / "alpha-sync.service").symlink_to(unit_dir / "tick.service")
    assert units.stale(off, env=env_off, plugins_dir=tree["plugins"], unit_dir=str(unit_dir)) == []
    # 켠 채면 남은 것이 없다.
    assert units.stale(full, env=env_on, plugins_dir=tree["plugins"], unit_dir=str(unit_dir)) == []


def test_install_retires_stale_units_before_reload(tree, tmp_path):
    unit_dir = tmp_path / "user"
    unit_dir.mkdir()
    (unit_dir / "alpha-sync.timer").write_text("[Timer]\n", encoding="utf-8")
    rendered = {"tick.timer": ("core", "[Timer]\n")}
    fake = FakeSystemctl(enabled={"tick.timer"}, active={"tick.timer"})
    done = units.install(rendered, unit_dir=str(unit_dir), systemctl=fake,
                         retire=[("alpha", "alpha-sync.timer")])
    assert not (unit_dir / "alpha-sync.timer").exists()
    assert fake.calls.index(["disable", "--now", "alpha-sync.timer"]) < fake.calls.index(["daemon-reload"])
    assert "걷었다 alpha-sync.timer (꺼진 플러그인 alpha)" in done
    # 끄기가 실패하면 파일을 지우지 않고 멈춘다.
    (unit_dir / "alpha-sync.timer").write_text("[Timer]\n", encoding="utf-8")

    def broken(args):
        return (1, "") if args[0] == "disable" else fake(args)
    with pytest.raises(units.UnitError):
        units.install(rendered, unit_dir=str(unit_dir), systemctl=broken, retire=[("alpha", "alpha-sync.timer")])
    assert (unit_dir / "alpha-sync.timer").exists()


# ── 벌 접미와 `@WD_HOME@`(이슈 #20204 판 2) ─────────────────────────────────────

BASE_COMMIT = "a463ce78"             # 판 2 앞 — 템플릿에 `%h/.watchdog/jira-cred` 가 글자로 있던 마지막 판
JIRA_CRED_TEMPLATES = ("systemd/console.service.in", "systemd/batch.service.in", "systemd/merge-worker.service.in")


def _base_template(rel):
    p = subprocess.run(["git", "show", f"{BASE_COMMIT}:{rel}"], cwd=WD, capture_output=True, text=True,
                       encoding="utf-8")
    if p.returncode != 0:
        pytest.skip(f"판 {BASE_COMMIT} 을 읽을 수 없다(얕은 복제?): {p.stderr.strip()}")
    return p.stdout


def _repo_templates():
    return sorted(glob.glob(os.path.join(WD, "systemd", "*.in"))
                  + glob.glob(os.path.join(WD, "plugins", "*", "systemd", "*.in")))


def test_default_instance_renders_byte_identical_to_base(tmp_path):
    """기본 벌은 글자 그대로다 — 판 2 앞 템플릿을 지금 엔진·기본 벌 값으로 렌더한 글 == 지금 템플릿의 렌더.
    `@WD_HOME@` 은 기본 뿌리에서 `%h/.watchdog` 이 되어 깔린 유닛에 어긋남이 안 생긴다."""
    _home, vals = _child_values(tmp_path, "")
    assert vals["WD_HOME"] == "%h/.watchdog"
    got = _child_render_real(tmp_path, "")
    checked = 0
    for fn in _repo_templates():
        rel = os.path.relpath(fn, WD)
        name = os.path.basename(fn)[:-len(units.SUFFIX)]
        assert got[name] == units.render_text(_base_template(rel), vals), name
        assert "WATCHDOG_HOME" not in got[name], name
        checked += 1
    assert checked >= 13
    for rel in JIRA_CRED_TEMPLATES:
        name = os.path.basename(rel)[:-len(units.SUFFIX)]
        assert "EnvironmentFile=-%h/.watchdog/jira-cred\n" in got[name], name


def _child_render_env(tmp_path, **extra):
    code = "import json, units; print(json.dumps({n: t for n, (_o, t) in units.render().items()}))"
    p = subprocess.run([sys.executable, "-c", code], cwd=WD, capture_output=True, text=True, timeout=120,
                       env=_clean_env(WATCHDOG_PLUGINS="google,meetings", WATCHDOG_PLUGIN_PATH="", **extra))
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_named_instance_renders_suffixed_units(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    root = tmp_path / "pub"
    root.mkdir()
    (root / "site.toml").write_text('[instance]\nname = "pub"\n', encoding="utf-8")
    base = _child_render_env(tmp_path, HOME=str(home), WATCHDOG_SITE=str(tmp_path / "nosite.toml"))
    got = _child_render_env(tmp_path, HOME=str(home), WATCHDOG_HOME=str(root))
    assert set(got) == {config.instances.unit_name(n, "pub") for n in base}
    assert {"console-pub.service", "batch-pub.timer", "stt-ingest-pub.path", "calsync-pub.timer"} <= set(got)
    assert "Unit=batch-pub.service\n" in got["batch-pub.timer"]
    assert "Unit=stt-ingest-pub.service\n" in got["stt-ingest-pub.path"]
    for n in ("stt-ingest-pub.service", "stt-audio-ingest-pub.service"):
        assert "After=console-pub.service\n" in got[n], n
    con = got["console-pub.service"]
    assert "After=network-online.target\n" in con and "Wants=network-online.target\n" in con
    env_line = f"Environment=WATCHDOG_HOME={root}"
    for n, t in got.items():
        lines = t.splitlines()
        if n.endswith(".service"):
            assert lines.count(env_line) == 1, n
            assert lines[lines.index("[Service]") + 1] == env_line, n
        else:
            assert "WATCHDOG_HOME" not in t, n
        assert "%h/.watchdog" not in t, n
    for rel in JIRA_CRED_TEMPLATES:
        n = config.instances.unit_name(os.path.basename(rel)[:-len(units.SUFFIX)], "pub")
        assert f"EnvironmentFile=-{root}/jira-cred\n" in got[n], n


def _service_tree(tree):
    """`tree` 의 `.service` 템플릿에 `[Service]` 절을 단다 — 이름 있는 벌 렌더는 그 줄 다음에 뿌리를 넣는다."""
    for p in [str(tree["core"] / "systemd" / "tick.service.in"),
              *glob.glob(os.path.join(tree["plugins"], "*", "systemd", "*.service.in"))]:
        with open(p, encoding="utf-8") as f:
            text = f.read()
        with open(p, "w", encoding="utf-8") as f:
            f.write("[Service]\n" + text)
    return tree


def test_named_render_needs_service_section(tree, tmp_path):
    with pytest.raises(units.UnitError, match=r"\[Service\]"):
        units.render(env=tree["env"], plugins_dir=tree["plugins"], instance="pub", root=str(tmp_path / "pub"))
    # 기본 벌은 그대로 렌더한다(절이 없어도).
    assert "tick.service" in units.render(env=tree["env"], plugins_dir=tree["plugins"], instance="")


def test_named_render_renames_partners_only(tree, tmp_path):
    _service_tree(tree)
    (tree["core"] / "systemd" / "tick.timer.in").write_text(
        "[Unit]\n# Unit=tick.service 주석은 그대로\nAfter=network-online.target  tick.service\n"
        "[Timer]\nUnit=tick.service\n", encoding="utf-8")
    root = str(tmp_path / "pub")
    got = units.render(env=tree["env"], plugins_dir=tree["plugins"], instance="pub", root=root)
    assert sorted(got) == ["alpha-sync-pub.service", "alpha-sync-pub.timer", "beta-pub.service",
                           "tick-pub.service", "tick-pub.timer"]
    assert got["tick-pub.timer"][1] == ("[Unit]\n# Unit=tick.service 주석은 그대로\n"
                                        "After=network-online.target  tick-pub.service\n[Timer]\nUnit=tick-pub.service\n")
    # 기본 벌 렌더는 손대지 않는다.
    plain = units.render(env=tree["env"], plugins_dir=tree["plugins"], instance="")
    assert plain["tick.timer"][1].count("tick.service") == 3 and "WATCHDOG_HOME" not in plain["tick.service"][1]
    assert got["tick-pub.service"] == ("core", plain["tick.service"][1].replace(
        "[Service]\n", f"[Service]\nEnvironment=WATCHDOG_HOME={root}\n"))


def test_named_render_refuses_root_systemd_cannot_hold(tree, tmp_path):
    _service_tree(tree)
    with pytest.raises(units.UnitError, match="WATCHDOG_HOME"):
        units.render(env=tree["env"], plugins_dir=tree["plugins"], instance="pub", root=str(tmp_path / "a b"))


def _lay(unit_dir, rendered):
    for name, (_o, text) in rendered.items():
        (unit_dir / name).write_text(text, encoding="utf-8")


def test_stale_looks_only_at_own_instance_names(tree, tmp_path):
    _service_tree(tree)
    home = str(tmp_path / "home")
    root = str(tmp_path / "pub")
    env_on = tree["env"]
    env_off = {**tree["env"], "WATCHDOG_PLUGINS": "beta"}               # alpha 를 껐다
    unit_dir = tmp_path / "user"
    unit_dir.mkdir()
    kw = dict(plugins_dir=tree["plugins"], home=home)
    d_on = units.render(env=env_on, instance="", **kw)
    n_on = units.render(env=env_on, instance="pub", root=root, **kw)
    _lay(unit_dir, d_on)
    _lay(unit_dir, n_on)
    ud = str(unit_dir)
    # 켠 채면 어느 벌도 남은 것이 없다 — 기본 벌은 `alpha-sync-pub.*` 를, 이름 있는 벌은 맨 이름을 세지 않는다.
    assert units.stale(d_on, env=env_on, unit_dir=ud, instance="", **kw) == []
    assert units.stale(n_on, env=env_on, unit_dir=ud, instance="pub", root=root, **kw) == []
    d_off = units.render(env=env_off, instance="", **kw)
    n_off = units.render(env=env_off, instance="pub", root=root, **kw)
    assert units.stale(d_off, env=env_off, unit_dir=ud, instance="", **kw) == [
        ("alpha", "alpha-sync.service"), ("alpha", "alpha-sync.timer")]
    assert units.stale(n_off, env=env_off, unit_dir=ud, instance="pub", root=root, **kw) == [
        ("alpha", "alpha-sync-pub.service"), ("alpha", "alpha-sync-pub.timer")]
    # 이름 있는 벌 몫이 없으면 맨 이름이 남아 있어도 이름 있는 벌은 셀 것이 없다.
    for n in ("alpha-sync-pub.service", "alpha-sync-pub.timer"):
        (unit_dir / n).unlink()
    assert units.stale(n_off, env=env_off, unit_dir=ud, instance="pub", root=root, **kw) == []


def test_stale_named_marks_own_root_line(tree, tmp_path):
    """이름 있는 벌의 「우리 것」 표식에 `Environment=WATCHDOG_HOME=<뿌리>` 줄이 든다 — 옛 판이라 글이 달라도 센다."""
    _service_tree(tree)
    root = str(tmp_path / "pub")
    unit_dir = tmp_path / "user"
    unit_dir.mkdir()
    (unit_dir / "alpha-sync-pub.service").write_text(
        f"[Service]\nEnvironment=WATCHDOG_HOME={root}\nExecStart=/옛/자리/a.py\n", encoding="utf-8")
    (unit_dir / "beta-pub.service").write_text("[Service]\nExecStart=/남의/것\n", encoding="utf-8")
    kw = dict(env={**tree["env"], "WATCHDOG_PLUGINS": ""}, plugins_dir=tree["plugins"], instance="pub", root=root)
    assert units.stale(units.render(**kw), unit_dir=str(unit_dir), **kw) == [("alpha", "alpha-sync-pub.service")]
    # 다른 뿌리의 표식(`…/pub2`)은 이 벌 것이 아니다.
    (unit_dir / "alpha-sync-pub.service").write_text(
        f"[Service]\nEnvironment=WATCHDOG_HOME={root}2\nExecStart=/옛/자리/a.py\n", encoding="utf-8")
    assert units.stale(units.render(**kw), unit_dir=str(unit_dir), **kw) == []


def test_instance_problem_root_and_name(tree, tmp_path):
    home = str(tmp_path / "home")
    kw = dict(env=tree["env"], plugins_dir=tree["plugins"], entries={}, home=home)
    dflt = os.path.join(home, ".watchdog")
    assert units.instance_problem(instance="", root=dflt, **kw) == []
    why = units.instance_problem(instance="", root=str(tmp_path / "pub"), **kw)
    assert len(why) == 1 and "벌 이름" in why[0]
    why = units.instance_problem(instance="pub", root=dflt, **kw)
    assert len(why) == 1 and "기본 뿌리" in why[0]
    assert units.instance_problem(instance="pub", root=str(tmp_path / "pub"), **kw) == []


def test_instance_problem_unit_clash(tree, tmp_path):
    home = str(tmp_path / "home")
    (tree["core"] / "systemd" / "watchdog.service.in").write_text("[Service]\n", encoding="utf-8")
    # 지금 렌더에 안 실려도(꺼진 플러그인 gamma) 템플릿이면 겹침이다.
    _plugin(tmp_path / "plugins", "gamma", {"watchdog-executor.service.in": "[Service]\n"})
    env = {**tree["env"], "WATCHDOG_PLUGINS": "alpha,beta"}
    why = units.instance_problem(env=env, plugins_dir=tree["plugins"], instance="executor",
                                 root=str(tmp_path / "x"), entries={}, home=home)
    assert any("watchdog-executor.service" in w for w in why), why
    # 목록의 다른 벌과 접미 이름이 같으면 겹침(템플릿 x + 벌 b-a == 템플릿 x-b + 벌 a).
    (tree["core"] / "systemd" / "x.service.in").write_text("[Service]\n", encoding="utf-8")
    (tree["core"] / "systemd" / "x-b.service.in").write_text("[Service]\n", encoding="utf-8")
    other = {"b-a": {"root": str(tmp_path / "ba"), "deploy_dir": str(tmp_path / "ba-dep"), "port": 8099}}
    why = units.instance_problem(env=env, plugins_dir=tree["plugins"], instance="a", root=str(tmp_path / "a"),
                                 entries=other, home=home)
    assert any("x-b-a.service" in w and "b-a" in w for w in why), why


def test_instance_problem_reads_list_and_refuses_broken(tree, tmp_path):
    home = tmp_path / "home"
    lst = home / ".config" / "watchdog" / "instances.toml"
    lst.parent.mkdir(parents=True)
    lst.write_text("[pub\n", encoding="utf-8")
    why = units.instance_problem(env=tree["env"], plugins_dir=tree["plugins"], instance="pub",
                                 root=str(tmp_path / "pub"), home=str(home))
    assert len(why) == 1 and "벌 목록" in why[0]
    # 기본 벌은 목록을 읽지 않는다(깨져 있어도 통과).
    assert units.instance_problem(env=tree["env"], plugins_dir=tree["plugins"], instance="",
                                  root=str(home / ".watchdog"), home=str(home)) == []


def test_foreign_refuses_unmarked_same_name(tree, tmp_path):
    _service_tree(tree)
    root = str(tmp_path / "pub")
    unit_dir = tmp_path / "user"
    unit_dir.mkdir()
    ud = str(unit_dir)
    rendered = units.render(env=tree["env"], plugins_dir=tree["plugins"], instance="pub", root=root)
    assert units.foreign(rendered, unit_dir=ud, instance="pub", root=root) == []         # 빈 자리
    _lay(unit_dir, rendered)
    assert units.foreign(rendered, unit_dir=ud, instance="pub", root=root) == []         # 같은 글
    (unit_dir / "tick-pub.service").write_text(
        f"[Service]\nEnvironment=WATCHDOG_HOME={root}\nExecStart=/옛/tick.py\n", encoding="utf-8")
    (unit_dir / "tick-pub.timer").write_text("[Timer]\nOnCalendar=daily\n", encoding="utf-8")
    # 표식 있는 옛 판과, 짝 서비스가 이 벌 것인 옛 timer 는 덮어도 된다.
    assert units.foreign(rendered, unit_dir=ud, instance="pub", root=root) == []
    (unit_dir / "tick-pub.service").write_text("[Service]\nExecStart=/남의/tick\n", encoding="utf-8")
    why = units.foreign(rendered, unit_dir=ud, instance="pub", root=root)
    assert [w.split()[0] for w in why] == [str(unit_dir / "tick-pub.service"), str(unit_dir / "tick-pub.timer")]
    # 심링크도 표식이 없으면 남의 것이다.
    (unit_dir / "beta-pub.service").unlink()
    (unit_dir / "beta-pub.service").symlink_to(unit_dir / "tick-pub.service")
    assert any(w.startswith(str(unit_dir / "beta-pub.service")) for w in
               units.foreign(rendered, unit_dir=ud, instance="pub", root=root))
    # 기본 벌은 따지지 않는다.
    assert units.foreign(rendered, unit_dir=ud, instance="", root=root) == []


def _cli_named(tmp_path, *args, site_text='[instance]\nname = "pub"\n', root=None):
    """임시 HOME, 뿌리 `<tmp>/pub`(site 는 그 아래), 바깥 플러그인 경로에 `[Service]` 가 있는 `unitprobe` 하나."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    root = root or tmp_path / "pub"
    root.mkdir(parents=True, exist_ok=True)
    (root / "site.toml").write_text(site_text, encoding="utf-8")
    extra = tmp_path / "extra-named"
    if not extra.exists():
        _plugin(extra, "unitprobe", {"unitprobe.service.in": "[Service]\nExecStart=@WD_DIR@/probe.py\n"})
    env = _clean_env(HOME=str(home), WATCHDOG_HOME=str(root), WATCHDOG_PLUGIN_PATH=str(extra))
    return subprocess.run([sys.executable, BIN, *args], cwd=WD, env=env, capture_output=True, text=True,
                          timeout=120)


@pytest.mark.parametrize("verb", ["render", "check", "install"])
def test_cli_refuses_other_root_without_name(tmp_path, verb):
    p = _cli_named(tmp_path, verb, site_text="")
    assert p.returncode == 2, (p.stdout, p.stderr)
    assert "실패:" in p.stderr and "벌 이름" in p.stderr
    assert not (tmp_path / "home" / ".config" / "systemd").exists()


def test_cli_refuses_name_on_default_root(tmp_path):
    p = _cli_named(tmp_path, "render", root=tmp_path / "home" / ".watchdog")
    assert p.returncode == 2 and "기본 뿌리" in p.stderr, (p.stdout, p.stderr)


def test_cli_named_render_and_foreign_install(tmp_path):
    p = _cli_named(tmp_path, "render")
    assert p.returncode == 0, p.stderr
    assert "unitprobe\tunitprobe-pub.service" in p.stdout.splitlines()
    assert "unitprobe\tunitprobe.service" not in p.stdout.splitlines()
    p = _cli_named(tmp_path, "install")                                   # 계획만 — 쓰지 않는다
    assert p.returncode == 0, p.stderr
    assert "new\tunitprobe-pub.service" in p.stdout
    unit_dir = tmp_path / "home" / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True)
    theirs = "[Service]\nExecStart=/남의/probe\n"
    (unit_dir / "unitprobe-pub.service").write_text(theirs, encoding="utf-8")
    p = _cli_named(tmp_path, "install")
    assert p.returncode == 2, (p.stdout, p.stderr)
    assert "unitprobe-pub.service" in p.stderr and "실패:" in p.stderr
    assert (unit_dir / "unitprobe-pub.service").read_text(encoding="utf-8") == theirs


# ── 화면에서 끈 타이머(이슈 #20223 판 2 Task 2) ────────────────────────────

def _off_tree(tmp_path, names=("calsync", "watchdog")):
    """둘 다 파일은 렌더와 같고, 가짜 systemctl 에서 둘 다 disabled 인 timer 한 쌍."""
    unit_dir = tmp_path / "user"
    unit_dir.mkdir()
    rendered = {f"{n}.timer": ("core", f"[Timer]\nOnCalendar=daily\n# {n}\n") for n in names}
    for n, (_o, t) in rendered.items():
        (unit_dir / n).write_text(t, encoding="utf-8")
    return unit_dir, rendered


def test_check_skips_enable_question_for_off_timer(tmp_path):
    unit_dir, rendered = _off_tree(tmp_path)
    fake = FakeSystemctl(enabled={"watchdog.timer"})                 # calsync 만 disabled
    assert len(units.check(rendered, unit_dir=str(unit_dir), systemctl=fake)) == 1          # off 없음 — 배포가 멈춘다
    fake.calls.clear()
    assert units.check(rendered, unit_dir=str(unit_dir), systemctl=fake, off={"calsync"}) == []
    assert ["is-enabled", "calsync.timer"] not in fake.calls          # 묻지도 않는다


def test_check_never_forgives_engine_timer_even_if_off(tmp_path):
    unit_dir, rendered = _off_tree(tmp_path)
    fake = FakeSystemctl(enabled={"calsync.timer"})                  # watchdog(엔진)이 disabled
    fails = units.check(rendered, unit_dir=str(unit_dir), systemctl=fake, off={"watchdog"})
    assert len(fails) == 1 and "watchdog.timer" in fails[0]


def test_check_off_timer_still_fails_on_file_drift(tmp_path):
    unit_dir, rendered = _off_tree(tmp_path)
    (unit_dir / "calsync.timer").write_text("[Timer]\nOnCalendar=weekly\n", encoding="utf-8")
    fake = FakeSystemctl(enabled={"watchdog.timer"})
    fails = units.check(rendered, unit_dir=str(unit_dir), systemctl=fake, off={"calsync"})
    assert len(fails) == 1 and "calsync.timer" in fails[0] and "다르다" in fails[0]


def test_install_writes_off_timer_file_but_never_enables_or_starts_it(tmp_path):
    unit_dir = tmp_path / "user"
    rendered = {"calsync.timer": ("core", "[Timer]\nOnCalendar=daily\n"),
                "other.timer": ("core", "[Timer]\nOnCalendar=daily\n"),
                "watchdog.timer": ("core", "[Timer]\nOnBootSec=2min\n")}
    fake = FakeSystemctl()
    done = units.install(rendered, unit_dir=str(unit_dir), systemctl=fake, off={"calsync", "watchdog"})
    assert (unit_dir / "calsync.timer").read_text(encoding="utf-8") == rendered["calsync.timer"][1]   # 파일은 쓴다
    touched = [c for c in fake.calls if c[0] in ("enable", "reenable", "start") and c[1] == "calsync.timer"]
    assert touched == [] and not any("calsync" in d and d.split()[0] in ("enable", "start", "reenable") for d in done)
    assert ["enable", "other.timer"] in fake.calls and ["start", "other.timer"] in fake.calls
    assert ["enable", "watchdog.timer"] in fake.calls and ["start", "watchdog.timer"] in fake.calls   # 엔진은 off 여도 켠다


def test_off_timers_lists_rendered_off_only_without_engine():
    rendered = {"calsync.timer": ("core", ""), "calsync.service": ("core", ""), "watchdog.timer": ("core", ""),
                "mangru-pull.timer": ("core", "")}
    assert units.off_timers(rendered, {"calsync", "watchdog", "gone"}) == ["calsync"]


def test_named_instance_matches_off_record_by_bare_name(tmp_path, monkeypatch):
    # 끈 기록의 이름은 맨 이름이고 이름 있는 벌의 timer 파일은 `<맨 이름>-<벌>.timer` 다(이슈 #20204)
    monkeypatch.setattr(config, "INSTANCE", "pub")
    unit_dir = tmp_path / "user"
    rendered = {"calsync-pub.timer": ("core", "[Timer]\nOnCalendar=daily\n"),
                "other-pub.timer": ("core", "[Timer]\nOnCalendar=daily\n"),
                "watchdog-pub.timer": ("core", "[Timer]\nOnBootSec=2min\n")}
    fake = FakeSystemctl()
    units.install(rendered, unit_dir=str(unit_dir), systemctl=fake, off={"calsync", "watchdog"})
    assert not any(c[0] in ("enable", "reenable", "start") and c[1] == "calsync-pub.timer" for c in fake.calls)
    assert ["enable", "other-pub.timer"] in fake.calls and ["start", "watchdog-pub.timer"] in fake.calls   # 엔진은 off 여도 켠다
    assert units.off_unit_files(rendered, {"calsync", "watchdog"}) == ["calsync-pub.timer"]
    monkeypatch.setattr(config, "INSTANCE", "")
    assert units.off_unit_files({"calsync.timer": ("core", ""), "x-pub.timer": ("core", "")}, {"calsync", "x"}) == ["calsync.timer"]


def test_place_writes_but_never_turns_on(tmp_path):
    did = []
    done = units.place({"a.timer": ("core", "x\n"), "a.service": ("core", "y\n")}, str(tmp_path / "u"), lambda a: did.append(a) or (0, ""))
    assert did == [["daemon-reload"]] and (tmp_path / "u/a.timer").read_text() == "x\n" and done[-1] == "daemon-reload"


def test_render_takes_the_values_of_another_pc():
    got = units.render(over={"DEPLOY_DIR": "%h/딴자리"})["console.service"][1]
    assert "%h/딴자리/console.py" in got
    with pytest.raises(units.UnitError, match="모르는"):
        units.render(over={"BIND": "x"})
