"""`plugin check` — 읽기 점검(`static`)과 따로 띄운 프로세스로 실어 보는 `--run`(이슈 #20434 판 3).

플러그인 폴더는 `tmp_path` 에 글로 만든다. 지금 프로세스의 상태 자리는 임시로 돌려 놓는다 — 루트 conftest 는
`wdhome` 을 막아 주지 않아서, 안 돌리면 읽기만 해도 운영 사이트 설정을 본다."""
import os
import subprocess
import sys

import pytest

import config
import plugin_api
import plugin_check
import plugin_registry

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GOOD = ("import plugin_api\nAPI = 1\n"
        "def _p(path, q, token=''):\n    return 200, plugin_api.page('x', '<p>x</p>'), None\n"
        "def register(reg):\n    reg.get('/x20434', _p)\n"
        "    reg.menu('/infra', '/x20434', 'x', 'build', after=None, hotkey='')\n")


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("WATCHDOG_SITE", raising=False)


def mk(tmp_path, src, name="mine20434", extra=None):
    d = tmp_path / "plugins" / name
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(src, encoding="utf-8")
    for fn, body in (extra or {}).items():
        (d / fn).write_text(body, encoding="utf-8")
    return str(d)


def levels(rep, level):
    return [f.text for f in rep.findings if f.level == level]


def test_static_good(tmp_path):
    rep = plugin_check.static(mk(tmp_path, GOOD))
    assert levels(rep, "막힘") == [] and levels(rep, "약속 밖") == []
    assert rep.slots == {"get": 1, "menu": 1}
    assert rep.api == 1 and rep.name == "mine20434"


def test_static_out_of_contract(tmp_path):
    src = ("import plugin_api\nimport config\nimport sitecfg\nAPI = 1\n"
           "def register(reg):\n    reg.batch('x')\n    reg.fragment('infra.row', f)\n"
           "    reg.fragment('dashboard.section', f)\n    v = sitecfg.get('a')\n    w = sitecfg.section('b')\n")
    rep = plugin_check.static(mk(tmp_path, src))
    out = levels(rep, "약속 밖")
    assert len(out) == 4, out
    assert levels(rep, "막힘") == []
    assert any("batch" in t for t in out) and any("infra.row" in t for t in out)
    assert any("config" in t for t in out) and any("sitecfg.get" in t for t in out)
    assert rep.slots["fragment:dashboard.section"] == 1


def test_static_follows_param_name(tmp_path):
    rep = plugin_check.static(mk(tmp_path, "def register(r):\n    r.get('/x', None)\n    reg.batch(1)\n"))
    assert rep.slots == {"get": 1}
    assert levels(rep, "약속 밖") == []


def test_static_syntax_error(tmp_path):
    rep = plugin_check.static(mk(tmp_path, "API = 1\ndef register(reg):\n    reg.get(\n"))
    blocked = levels(rep, "막힘")
    assert len(blocked) == 1 and "plugin.py:3" in blocked[0]


def test_static_no_register(tmp_path):
    rep = plugin_check.static(mk(tmp_path, "API = 1\n"))
    assert any("register" in t for t in levels(rep, "막힘"))


def test_static_no_plugin_py(tmp_path):
    d = tmp_path / "plugins" / "empty20434"
    d.mkdir(parents=True)
    rep = plugin_check.static(str(d))
    assert any("plugin.py" in t for t in levels(rep, "막힘"))


@pytest.mark.parametrize("line, level", [("API = 2", "막힘"), ("API = True", "막힘"), ("", "알림"), ("API = N", "알림")])
def test_static_api(tmp_path, line, level):
    rep = plugin_check.static(mk(tmp_path, f"{line}\ndef register(reg):\n    reg.get('/x', None)\n"))
    api_lines = [t for t in levels(rep, level) if "API" in t or "판" in t]
    assert api_lines, rep.findings
    if level == "알림":
        assert levels(rep, "막힘") == []


def test_static_shadow_core_module(tmp_path):
    rep = plugin_check.static(mk(tmp_path, GOOD, extra={"config.py": "X = 1\n"}))
    assert any("config" in t for t in levels(rep, "막힘"))


def test_static_same_name_elsewhere(tmp_path, monkeypatch):
    d = mk(tmp_path, GOOD)
    monkeypatch.setattr(config, "found_plugin_dirs", lambda *a, **k: {"mine20434": "/elsewhere/mine20434"})
    rep = plugin_check.static(d)
    assert any("/elsewhere/mine20434" in t for t in levels(rep, "막힘"))


def test_static_bad_name(tmp_path):
    rep = plugin_check.static(mk(tmp_path, GOOD, name="Bad-name"))
    assert any("Bad-name" in t for t in levels(rep, "막힘"))


def test_static_no_git(tmp_path):
    rep = plugin_check.static(mk(tmp_path, GOOD))
    assert any("git 저장소가 아니다" in t for t in levels(rep, "알림"))
    assert rep.commit == ""


def test_static_reads_git_commit(tmp_path):
    d = mk(tmp_path, GOOD)
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@x"}
    subprocess.run(["git", "-C", d, "init", "-q"], check=True, env=env)
    subprocess.run(["git", "-C", d, "add", "plugin.py"], check=True, env=env)
    subprocess.run(["git", "-C", d, "commit", "-qm", "첫 커밋"], check=True, env=env)
    rep = plugin_check.static(d)
    assert "첫 커밋" in rep.commit
    assert not any("git 저장소가 아니다" in t for t in levels(rep, "알림"))


def test_render_has_trust_line(tmp_path):
    d = mk(tmp_path, GOOD)
    text = plugin_check.render(plugin_check.static(d))
    assert plugin_check.TRUST_LINE in text and d in text
    ran = plugin_check.render(plugin_check.static(d), None, ran=True)
    assert ran != text


def test_render_shows_run_finding(tmp_path):
    rep = plugin_check.static(mk(tmp_path, GOOD))
    text = plugin_check.render(rep, plugin_check.Finding("막힘", "까닭 하나 20434"), ran=True)
    assert "까닭 하나 20434" in text


# --- --run: 따로 띄운 프로세스 ---------------------------------------------------------------

def test_run_loads_good(tmp_path):
    assert plugin_check.run(mk(tmp_path, GOOD)) is None


def test_run_route_collision(tmp_path):
    f = plugin_check.run(mk(tmp_path, "def register(reg):\n    reg.get('/issues', lambda p, q, token='': (200, 'x', None))\n"))
    assert f is not None and f.level == "막힘" and "/issues" in f.text


def test_run_route_collision_same_path_twice(tmp_path):
    f = plugin_check.run(mk(tmp_path, "f = lambda p, q, token='': (200, 'x', None)\ndef register(reg):\n"
                                       "    reg.get('/x20434', f)\n    reg.get('/x20434', f)\n"))
    assert f is not None and f.level == "막힘" and "/x20434" in f.text


def test_run_missing_library(tmp_path):
    f = plugin_check.run(mk(tmp_path, "import nosuchlib20434\ndef register(reg):\n    pass\n"))
    assert f is not None and "없는 라이브러리: nosuchlib20434" in f.text


def test_run_exit(tmp_path):
    f = plugin_check.run(mk(tmp_path, "import sys\ndef register(reg):\n    sys.exit(3)\n"))
    assert f is not None and f.level == "막힘"


def test_run_hang_reports_and_leaves_live_home_clean(tmp_path):
    real = os.path.expanduser("~/.watchdog/plugin-held.json")
    before = os.stat(real).st_mtime_ns if os.path.exists(real) else None
    f = plugin_check.run(mk(tmp_path, "import time\ndef register(reg):\n    time.sleep(60)\n", name="hang20434"), limit=60)
    assert f is not None and f.level == "막힘" and "멈춤" in f.text
    after = os.stat(real).st_mtime_ns if os.path.exists(real) else None
    assert before == after
    if after is not None:
        assert "hang20434" not in open(real, encoding="utf-8").read()


def test_run_bad_name_reports_registry_reason(tmp_path):
    f = plugin_check.run(mk(tmp_path, GOOD, name="Bad-name"))
    assert f is not None and f.level == "막힘" and "못 찾았다" in f.text


def test_run_no_row_for_name(tmp_path, monkeypatch):
    done = subprocess.CompletedProcess([], 0, stdout="", stderr="")
    monkeypatch.setattr(plugin_check.subprocess, "run", lambda *a, **k: done)
    f = plugin_check.run(mk(tmp_path, GOOD))
    assert f is not None and "관제소가 이 이름의 플러그인을 찾지 못했다" in f.text


def test_child_env_strips_live_state_and_points_home_to_temp(tmp_path, monkeypatch):
    for k in ("WATCHDOG_TRACKER_DB", "WATCHDOG_TOKEN_FILE", "WATCHDOG_USAGE_DB", "WATCHDOG_TOKEN"):
        monkeypatch.setenv(k, "/live/" + k)
    monkeypatch.setenv("WATCHDOG_PLUGINS", "")
    d = mk(tmp_path, GOOD)
    env = plugin_check._child_env(d, str(tmp_path / "temphome"))
    for k in ("WATCHDOG_TRACKER_DB", "WATCHDOG_TOKEN_FILE", "WATCHDOG_USAGE_DB", "WATCHDOG_TOKEN"):
        assert k not in env
    assert env["WATCHDOG_HOME"] == str(tmp_path / "temphome")
    assert "mine20434" in env["WATCHDOG_PLUGINS"].split(",")
    assert os.path.dirname(d) in env["WATCHDOG_PLUGIN_PATH"].split(os.pathsep)


def test_run_leaves_nothing_in_temp_dir(tmp_path, monkeypatch):
    """실어 보기가 끝나면 임시 폴더에 아무것도 안 남는다(이슈 #20354). 자식은 `os._exit` 로 끝나 정리가 안 돌아서, 캐시가 자식의
    「라이브」 자리(`home/cache`)면 pytest 아래 `cache` 가 만든 `watchdog-cache-pytest-*` 가 남았다."""
    t = tmp_path / "t"
    t.mkdir()
    monkeypatch.setenv("TMPDIR", str(t))
    monkeypatch.setattr(plugin_check.tempfile, "tempdir", str(t))
    monkeypatch.delenv("WATCHDOG_CACHE_DIR", raising=False)      # 시험이 자식을 띄우던 꼴 그대로
    monkeypatch.setenv("WATCHDOG_PLUGINS", "")
    assert plugin_check.run(mk(tmp_path, GOOD)) is None
    assert os.listdir(t) == []


def test_run_removes_temp_home_after_timeout(tmp_path, monkeypatch):
    homes = []
    real = plugin_check.tempfile.mkdtemp

    def spy(*a, **k):
        homes.append(real(*a, **k))
        return homes[-1]

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("x", 1)

    monkeypatch.setattr(plugin_check.tempfile, "mkdtemp", spy)
    monkeypatch.setattr(plugin_check.subprocess, "run", boom)
    assert plugin_check.run(mk(tmp_path, GOOD), limit=1).level == "막힘"
    assert len(homes) == 1 and not os.path.exists(homes[0])


def test_run_limit_kills_child(tmp_path):
    f = plugin_check.run(mk(tmp_path, GOOD), limit=0.01)
    assert f is not None and "초 안에 끝나지 않았다" in f.text


# --- 명령 -------------------------------------------------------------------------------

def _cli(*args, tmp_path):
    env = {**os.environ, "WATCHDOG_HOME": str(tmp_path / "home")}
    env.pop("WATCHDOG_SITE", None)
    return subprocess.run([sys.executable, os.path.join(REPO, "bin", "plugin"), *args],
                          capture_output=True, text=True, env=env, timeout=60)


def test_cli_exit_codes(tmp_path):
    good = mk(tmp_path, GOOD)
    bad = mk(tmp_path, GOOD.replace("API = 1", "API = 2"), name="bad20434")
    r = _cli("check", good, tmp_path=tmp_path)
    assert r.returncode == 0, r.stderr
    assert plugin_check.TRUST_LINE in r.stdout
    assert _cli("check", bad, tmp_path=tmp_path).returncode == 1
    assert _cli(tmp_path=tmp_path).returncode == 2
    assert _cli("check", tmp_path=tmp_path).returncode == 2


def test_cli_run_flag(tmp_path):
    r = _cli("check", mk(tmp_path, GOOD), "--run", tmp_path=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr


def test_promised_tables_are_used():
    # 점검이 읽는 표가 약속 창구의 것 그대로다 — 따로 적지 않는다
    assert plugin_check.PROMISED_REG is plugin_api.PROMISED_REG
    assert plugin_registry.NAME_RE is plugin_api.NAME_RE
