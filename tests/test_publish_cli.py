"""발행 도구 `bin/publish`(4단계 판 B Task 5, 결정 1083.14, 이슈 #2294 판 A spec 3.7)와 CI 워크플로 원본.

원본 저장소는 `tmp_path` 의 가짜 저장소다 — 관제소 디렉터리에 작은 합성 트리(레인 (1) 의 세
자리 `tests/`·`secret-scrub/tests/`·`diff-report/` 와 일반 플러그인 하나, 프로젝트 플러그인(`pubgate.PROJECT_PLUGINS` 첫 이름),
제외 목록 자리)를 두고 `main` 에 커밋한다. 관제소 디렉터리는 두 꼴이다 — 저장소의 하위 디렉터리(지금 자리,
`tools/watchdog/`)와 저장소 뿌리(작업 레포). 도구는 `--source` 로 그 관제소 디렉터리를 받아 접두를 재고, 발행 클론·원격은
`tmp_path` 의 bare 저장소, 상태 파일·고객사 목록도 `tmp_path` 다. 자식 env 는 빈 HOME·임시 git 설정·
임시 TMPDIR 이라 이 머신의 `~/.watchdog`·원본 저장소·`/tmp` 를 건드리지 않는다.

실제 발행 트리의 레인 (1) 은 수집만 한다(결정 이력 — 전체 실행 약 6분은 `bin/publish --dry-run` 이 잰다).
이 파일도 발행 트리라 게이트 셋에 걸리는 글자를 적지 않는다(고객사 견본은 지어낸 이름을 조각으로 잇는다).
"""
import datetime
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import signal
import site
import subprocess
import sys
import time

import pytest

import pubgate

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLISH = os.path.join(WD, "bin", "publish")
CI_YML = os.path.join(WD, ".github", "workflows", "ci.yml")
CUSTOMER = "Zor" + "ban"            # 지어낸 고객사 이름
PROJ = pubgate.PROJECT_PLUGINS[0]   # 관제소 발행 트리에서 빠지는 프로젝트 플러그인

SYNTH = {
    "README.md": "합성 관제소 트리\n",
    "tests/test_core_ok.py": "def test_core_ok():\n    assert 1 + 1 == 2\n",
    "secret-scrub/tests/test_scrub_ok.py": "def test_scrub_ok():\n    assert True\n",
    "diff-report/test_dr_ok.py": "def test_dr_ok():\n    assert True\n",
    "plugins/alpha/plugin.py": "TEAM_LITERALS = frozenset()\n",
    "plugins/alpha/tests/test_alpha_ok.py": "def test_alpha_ok():\n    assert True\n",
    f"plugins/{PROJ}/plugin.py": "TEAM_LITERALS = frozenset()\n",
    f"plugins/{PROJ}/tests/test_esq_ok.py": (
        "import os\n\n\ndef test_esq_ok():\n"
        f"    assert {PROJ!r} in os.environ['WATCHDOG_TEST_PLUGINS'].split(',')\n"
        "    assert os.path.isfile(os.path.join(os.environ['WATCHDOG_TEST_PLUGIN_PATH'],\n"
        f"                                        {PROJ!r}, 'plugin.py'))\n"),
    f"plugins/{PROJ}/__pycache__/x.cpython-312.pyc": "캐시\n",
    ".github/workflows/ci.yml": "name: ci\n",
    "evidence/e.md": "기록\n",
    "plans/p.md": "계획\n",
    "tests/live/test_live_x.py": "def test_live():\n    assert False\n",
}


def _load_publish():
    """`bin/publish` 를 모듈로 싣는다 — 실으면서 바꾸는 `sys.dont_write_bytecode` 는 되돌린다."""
    keep = sys.dont_write_bytecode
    try:
        loader = importlib.machinery.SourceFileLoader("publish_cli", PUBLISH)
        spec = importlib.util.spec_from_loader("publish_cli", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = keep
    return mod


@pytest.fixture
def env(tmp_path):
    """자식 env — 빈 HOME, 임시 git 설정(신원 하나), 임시 TMPDIR, 없는 site.toml."""
    home = tmp_path / "home"
    home.mkdir()
    gitcfg = tmp_path / "gitconfig"
    gitcfg.write_text("[user]\n\tname = Publish Test\n\temail = pub@example.com\n"
                      "[init]\n\tdefaultBranch = main\n", encoding="utf-8")
    tmpdir = tmp_path / "tmpdir"
    tmpdir.mkdir()
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("WATCHDOG_", "PYTEST_", "GIT_")) and k != "CLAUDECODE"}         # 세션에서 돌려도 시험의 발행은 줄에 안 선다
    # 사용자 site 는 HOME 에서 떼어 둔다 — pytest 가 `~/.local` 에만 있는 머신(노트북 게이트)에서 빈 HOME 이면
    # `bin/publish` 가 띄우는 `python3 -m pytest` 가 "No module named pytest" 로 진다(큐 853 실측).
    e.update(HOME=str(home), GIT_CONFIG_GLOBAL=str(gitcfg), GIT_CONFIG_NOSYSTEM="1",
             TMPDIR=str(tmpdir), XDG_RUNTIME_DIR=str(tmpdir),      # 사용자 systemd 없음 — 시험이 실제 scope 를 안 만든다
             WATCHDOG_SITE=str(tmp_path / "nosite" / "site.toml"),
             PYTHONUSERBASE=os.environ.get("PYTHONUSERBASE") or site.getuserbase())
    return e


def _git(cwd, *args, env=None):
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _write(root, files):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


SUB = "tools/watchdog"      # 하위 디렉터리 꼴의 관제소 접두(지금 자리)


def _claude_home(tmp_path, env, files=SYNTH, branch="main", prefix=SUB):
    """원본 저장소를 만들어 `main` 에 커밋한다 — 관제소 디렉터리는 `prefix`(빈 값이면 저장소 뿌리)."""
    repo = tmp_path / "claude-home"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", branch, env=env)
    _write(repo / prefix if prefix else repo, files)
    _git(repo, "add", "--all", "--", ".", env=env)
    _git(repo, "commit", "-q", "-m", "합성 원본", env=env)
    return repo


def _commit(repo, env, files=None, remove=(), prefix=SUB):
    _write(repo / prefix if prefix else repo, files or {})
    for rel in remove:
        _git(repo, "rm", "-q", "--", f"{prefix}/{rel}" if prefix else rel, env=env)
    _git(repo, "add", "--all", "--", ".", env=env)
    _git(repo, "commit", "-q", "-m", "원본 변경", env=env)
    return _git(repo, "rev-parse", "HEAD", env=env)


def _remote_and_clone(tmp_path, env):
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", str(remote), env=env)
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(remote), str(clone), env=env)
    return remote, clone


def _names(tmp_path, *names):
    f = tmp_path / "customer-names.txt"
    f.write_text("# 지어낸 목록\n" + "".join(n + "\n" for n in names), encoding="utf-8")
    return str(f)


def _publish(tmp_path, env, *args, source=None, path_prefix=None, names=None):
    e = dict(env)
    if path_prefix:
        e["PATH"] = path_prefix + os.pathsep + e["PATH"]
    argv = [sys.executable, PUBLISH, "--source", str(source or tmp_path / "claude-home" / SUB),
            "--customer-names", names or _names(tmp_path, CUSTOMER),
            "--state-file", str(tmp_path / "state" / "publish-last"), *args]
    p = subprocess.run(argv, capture_output=True, text=True, env=e, timeout=300)
    return p.returncode, p.stdout + p.stderr


def _snapshot(*roots):
    """디렉터리들의 (상대경로, 크기, mtime) — 쓰기가 있었는지 대조한다."""
    out = {}
    for root in roots:
        for dp, _, fns in os.walk(root):
            for fn in fns:
                p = os.path.join(dp, fn)
                st = os.lstat(p)
                out[p] = (st.st_size, st.st_mtime_ns)
    return out


def _tree_of(repo, ref="main"):
    return sorted(_git(repo, "ls-tree", "-r", "--name-only", ref).splitlines())


def _file_count(out):
    m = re.search(r"트리 · 관제소 · 파일 (\d+)개 · ", out)
    assert m, out
    return int(m.group(1))


def _git_shim(tmp_path, env, fail=None):
    """PATH 앞에 둘 git 대역 디렉터리 — 호출을 jsonl 로 적고, `-C <자리> <fail>` 이면 rc 1 로 실패한다."""
    real = shutil.which("git", path=env["PATH"])
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    log = tmp_path / "git-calls.jsonl"
    shim = shim_dir / "git"
    shim.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        f"with open({str(log)!r}, 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        f"if {fail!r} and sys.argv[1:2] == ['-C'] and sys.argv[3:4] == [{fail!r}]:\n"
        "    sys.stderr.write('강제 실패\\n')\n"
        "    sys.exit(1)\n"
        f"os.execv({real!r}, [{real!r}] + sys.argv[1:])\n", encoding="utf-8")
    shim.chmod(0o755)
    return str(shim_dir), log


# ── 팀 모드 허용 플러그인 목록 ────────────────────────────────────────────────

def test_publish_gate_allows_general_plugins(tmp_path, env):
    """일반 플러그인(google·meetings·ntfy 꼴)은 발행 트리에 실리고 게이트를 지나간다 — 개인 콘솔을 쓰는 팀원 몫이다.
    무엇을 켤지는 각 관제소의 `config.wanted_plugins` 가 정하고 팀 허용 목록으로는 거르지 않는다(아래 시험)."""
    extra = {f"plugins/{n}/plugin.py": "TEAM_LITERALS = frozenset()\n" for n in ("google", "meetings", "ntfy")}
    _claude_home(tmp_path, env, {**SYNTH, **extra})
    _, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--dry-run", "--repo-dir", str(clone))
    assert rc == 0, out
    assert "게이트 비밀 0 · 게이트 리터럴 0 · 게이트 고객사 0 · 초록" in out


def test_publish_tree_plugins_all_enable(tmp_path):
    """실제 발행 트리(원본 HEAD 에서 뜬 것)의 `plugins/*` 이름은 허용 목록(`plugin_registry.TEAM_PLUGINS`) 밖이고,
    `config.wanted_plugins` 는 그 이름을 다 켠다. 목록 상수도 여기서 못 박는다."""
    import config
    import plugin_registry
    src = _source_layout()
    if src is not None:
        tree = tmp_path / "real"
        publish = _load_publish()
        top, prefix, sha = publish.resolve_source(WD, "HEAD")
        publish.build_console_tree(top, sha, prefix, str(tree))
        root = str(tree)
    else:       # 발행본(CI·팀원 클론)에서는 그 트리가 곧 이 디렉터리다
        root = WD
    names = sorted(n for n in os.listdir(os.path.join(root, "plugins"))
                   if os.path.isfile(os.path.join(root, "plugins", n, "plugin.py")))
    assert names and PROJ not in names      # 프로젝트 플러그인은 발행 트리에 없다(143 에는 따로 간다)
    assert pubgate.plugin_dirs_outside_team(root) == names
    assert plugin_registry.TEAM_PLUGINS == (PROJ,)
    assert sorted(config.wanted_plugins({}, ",".join(names + [PROJ]), None)) == sorted(names + [PROJ])


# ── 발행 번호(`release.json` · 태그 `r<n>`) ──────────────────────────────────────

KST = datetime.timezone(datetime.timedelta(hours=9))
PUBLISHED = [".github/workflows/ci.yml", "README.md", "diff-report/test_dr_ok.py", "plugins/alpha/plugin.py",
             "plugins/alpha/tests/test_alpha_ok.py", "release-notes.json", "release.json", "secret-scrub/tests/test_scrub_ok.py",
             "tests/test_core_ok.py"]


def _kst_day(fmt="%Y-%m-%d"):
    return datetime.datetime.now(KST).strftime(fmt)


def _release_of(repo, ref="main"):
    return json.loads(_git(repo, "show", f"{ref}:release.json"))


def _pushes(log):
    return [c for c in (json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()) if "push" in c]


@pytest.mark.parametrize("layout", ["sub", "root"])
def test_publish_numbers_releases(tmp_path, env, layout):
    """관제소 디렉터리가 저장소의 하위 디렉터리인 꼴(지금 자리)과 뿌리인 꼴(작업 레포)에서 같다 — 첫 발행은
    `release.json` 의 number 1 과 태그 `r1`, 다음은 `r2`. 커밋 제목은 `관제소 발행 r<n> — watchdog <SHA 12자리>`,
    push 는 `--atomic origin main refs/tags/r<n>` 한 번이다. `release.json` 의 compat 은 원본 `release.COMPAT`,
    source 는 원본 SHA 40자리, published 는 한국 날짜다. 발행 대상 밖(`specs/`)만 바뀐 원본은 「변경 없음」 — 번호를
    쓰지 않고 게이트·pytest 에 닿지 않는다."""
    import release
    prefix = SUB if layout == "sub" else ""
    home = _claude_home(tmp_path, env, prefix=prefix)
    source = home / prefix if prefix else home
    sha1 = _git(home, "rev-parse", "main")
    remote, clone = _remote_and_clone(tmp_path, env)
    shim_dir, log = _git_shim(tmp_path, env)
    days = {_kst_day()}
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone), source=source, path_prefix=shim_dir)
    days.add(_kst_day())                                        # 자정을 넘긴 실행도 받는다
    assert rc == 0, out
    first = _git(remote, "rev-parse", "main")
    assert _git(remote, "tag", "-l") == "r1" and _git(remote, "rev-parse", "r1^{commit}") == first
    rel = _release_of(remote)
    assert rel == {"number": 1, "compat": release.COMPAT, "source": sha1, "published": rel["published"]}
    assert rel["published"] in days
    assert _git(remote, "log", "-1", "--format=%s", "main") == f"관제소 발행 r1 — watchdog {sha1[:12]}"
    assert f"watchdog {sha1}" in _git(remote, "log", "-1", "--format=%b", "main")
    assert _pushes(log) == [["-C", str(clone), "push", "--atomic", "origin", "main", "refs/tags/r1"]]
    assert _tree_of(remote) == PUBLISHED

    _commit(home, env, {"specs/s.md": "설계 원문\n"}, prefix=prefix)        # 발행 대상 밖만 바뀐 머지
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone), source=source)
    assert rc == 0 and "변경 없음" in out, out
    assert "게이트 비밀" not in out and "pytest core" not in out
    assert _git(remote, "rev-parse", "main") == first and _git(remote, "tag", "-l") == "r1"

    sha2 = _commit(home, env, {"NEW.md": "새 파일\n"}, prefix=prefix)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone), source=source)
    assert rc == 0, out
    second = _git(remote, "rev-parse", "main")
    assert _git(remote, "rev-parse", "main~1") == first
    assert _git(remote, "tag", "-l").splitlines() == ["r1", "r2"]
    assert _git(remote, "rev-parse", "r2^{commit}") == second
    assert _release_of(remote)["number"] == 2 and _release_of(remote)["source"] == sha2
    assert _git(remote, "log", "-1", "--format=%s", "main") == f"관제소 발행 r2 — watchdog {sha2[:12]}"


def test_publish_cleans_its_copy_when_told_to_stop(tmp_path, env):
    """시한에 SIGTERM 을 받아도 임시 사본(`publish-*`)을 지우고 143 으로 끝난다(이슈 #20354)."""
    started = tmp_path / "started"
    _claude_home(tmp_path, env, files={**SYNTH, "tests/test_slow.py": (
        "import os, pathlib, time\n\n\ndef test_slow():\n"
        "    pathlib.Path(os.environ['SLOW_STARTED']).write_text('x')\n    time.sleep(120)\n")})
    p = subprocess.Popen([sys.executable, PUBLISH, "--source", str(tmp_path / "claude-home" / SUB), "--dry-run",
                          "--customer-names", _names(tmp_path, CUSTOMER), "--state-file", str(tmp_path / "state" / "s")],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         env={**env, "SLOW_STARTED": str(started)}, start_new_session=True)

    def copies():
        return [n for n in os.listdir(env["TMPDIR"]) if n.startswith("publish-")]
    try:
        end = time.monotonic() + 90
        while not started.exists() and p.poll() is None and time.monotonic() < end:
            time.sleep(0.1)
        assert started.exists() and copies(), p.communicate(timeout=5)[0] if p.poll() is not None else "시험이 안 떴다"
        os.killpg(p.pid, signal.SIGTERM)          # 머지 워커가 시한에 보내는 꼴(그룹째)
        out, _err = p.communicate(timeout=30)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
    assert p.returncode == 143 and copies() == [], out


def test_publish_no_change_skips_gates_and_pytest(tmp_path, env, monkeypatch, capsys):
    """`--push` 는 「변경 없음」을 게이트·pytest 앞에서 가른다 — 발행 대상 밖(`specs/`·`.watchdog/`·`.githooks/`)만
    바뀐 원본은 게이트도 pytest 실행기도 부르지 않고 0 으로 끝난다. 대조군: 발행 대상이 바뀌면 둘 다 불리고 `r2` 가 선다.
    도구를 이 프로세스에 싣고 실행기(`_pytest`)를 가짜로 바꿔 호출 수를 잰다."""
    home = _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    first = _git(remote, "rev-parse", "main")
    for k in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(k)
    for k in ("HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "TMPDIR", "WATCHDOG_SITE"):
        monkeypatch.setenv(k, env[k])
    publish = _load_publish()
    calls = {"gates": 0, "pytest": 0}
    real_gates = publish.run_gates

    def gates(*a, **kw):
        calls["gates"] += 1
        return real_gates(*a, **kw)

    def fake_pytest(name, cwd, targets, e, work, idx):
        calls["pytest"] += 1
        return True, f"pytest {name} · 초록 · 가짜"

    monkeypatch.setattr(publish, "run_gates", gates)
    monkeypatch.setattr(publish, "_pytest", fake_pytest)
    argv = ["--push", "--source", str(home / SUB), "--repo-dir", str(clone),
            "--customer-names", _names(tmp_path, CUSTOMER),
            "--state-file", str(tmp_path / "state" / "publish-last")]
    _commit(home, env, {"specs/s.md": "설계\n", ".watchdog/repo.toml": "x = 1\n", ".githooks/pre-commit": "#!/bin/sh\n"})
    assert publish.main(argv) == 0
    out = capsys.readouterr().out
    assert "변경 없음" in out and calls == {"gates": 0, "pytest": 0}, (calls, out)
    assert _git(remote, "rev-parse", "main") == first and _git(remote, "tag", "-l") == "r1"

    _commit(home, env, {"NEW.md": "새 파일\n"})
    assert publish.main(argv) == 0
    out = capsys.readouterr().out
    assert calls["gates"] == 1 and calls["pytest"] >= 1, (calls, out)
    assert _git(remote, "tag", "-l").splitlines() == ["r1", "r2"]


def test_publish_stops_when_remote_has_tag(tmp_path, env):
    """원격에 이번 번호의 태그 `r<n>` 이 이미 있으면 원격 보호처럼 아무것도 쓰지 않고 멈춘다(rc 3) — 게이트·pytest
    전에 멈추고, 클론(태그 포함)·원격·상태 파일이 그대로다."""
    home = _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    first = _git(remote, "rev-parse", "main")
    _git(remote, "tag", "r2", first)                    # 이 도구 밖에서 단 태그
    state = tmp_path / "state" / "publish-last"
    state_before = state.read_text()
    _commit(home, env, {"NEW.md": "새 파일\n"})
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 3, out
    assert "멈춤 ·" in out and "r2" in out and "pytest core" not in out
    assert _git(remote, "rev-parse", "main") == first == _git(clone, "rev-parse", "main")
    assert _git(remote, "tag", "-l").splitlines() == ["r1", "r2"]
    assert _git(clone, "tag", "-l") == "r1" and _git(clone, "status", "--porcelain") == ""
    assert state.read_text() == state_before


def test_publish_tag_removed_when_push_fails(tmp_path, env):
    """push 가 실패하면 클론을 되돌리면서 만든 태그도 지운다 — 다음 실행이 같은 번호(`r1`)로 다시 간다."""
    _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    hook = remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 3 and "push 실패" in out, out
    assert _git(clone, "tag", "-l") == "" and _git(remote, "for-each-ref") == ""
    hook.unlink()
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0 and "태그 · r1" in out, out
    assert _git(remote, "tag", "-l") == "r1"


def test_publish_old_args_are_gone(tmp_path, env):
    """날짜 꼴 판 태그의 `--tag` 와 옛 원본 인자 `--claude-home` 은 걷었다 — 둘 다 인자 오류(rc 2)다."""
    home = _claude_home(tmp_path, env)
    _, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--push", "--tag", "--repo-dir", str(clone))
    assert rc == 2 and "--tag" in out, out
    p = subprocess.run([sys.executable, PUBLISH, "--dry-run", "--claude-home", str(home)],
                       capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 2 and "--claude-home" in p.stderr, p.stderr
    assert _git(clone, "for-each-ref") == ""


def test_publish_reads_previous_number_from_clone_head(tmp_path, env):
    """번호는 발행 클론 HEAD 의 `release.json` 의 number + 1 이다 — 파일이 없는 옛 발행 위(첫 공개 발행)는 0 에서,
    깨졌거나 정수가 아니어도 0 에서 센다(원격에 그 번호의 태그가 있으면 태그 겹침 멈춤이 막는다)."""
    publish = _load_publish()
    _, clone = _remote_and_clone(tmp_path, env)
    assert publish.previous_number(str(clone)) == 0              # 커밋 없음
    _write(clone, {"a.txt": "옛 발행\n"})
    _git(clone, "add", "--all", "--", ".", env=env)
    _git(clone, "commit", "-q", "-m", "옛", env=env)
    assert publish.previous_number(str(clone)) == 0              # release.json 없음
    for text, want in (("{깨짐", 0), (json.dumps({"number": 41}), 41), (json.dumps({"number": "9"}), 0)):
        _write(clone, {"release.json": text})
        _git(clone, "add", "--all", "--", ".", env=env)
        _git(clone, "commit", "-q", "-m", "x", env=env)
        assert publish.previous_number(str(clone)) == want, text
    assert publish.previous_number(None) == 0


def test_publish_compat_comes_from_published_source(tmp_path):
    """`release.json` 의 compat 은 발행하는 원본 트리의 `release.COMPAT` 이다(이 도구를 돌린 체크아웃이 아니라) —
    트리에 `release.py` 가 없으면 도구 옆의 값이다. 읽기는 AST 로만 한다(싣지 않는다)."""
    import release
    publish = _load_publish()
    tree = tmp_path / "tree"
    tree.mkdir()
    assert publish.source_compat(str(tree)) == release.COMPAT
    (tree / "release.py").write_text("import os\nCOMPAT = 7\nraise SystemExit('싣지 마라')\n", encoding="utf-8")
    assert publish.source_compat(str(tree)) == 7
    data = publish.write_release(str(tree), 3, "b" * 40, datetime.date(2026, 12, 4))
    assert data == {"number": 3, "compat": 7, "source": "b" * 40, "published": "2026-12-04"}
    assert json.loads((tree / "release.json").read_text(encoding="utf-8")) == data
    assert release.number(str(tree)) == 3

# ── 업데이트 기록(`release-notes.json`, 이슈 #20312) ─────────────────────────────────

def _tracker(tmp_path):
    """임시 tracker — 기록이 읽는 두 표만(`issue`, `merge_request`). 라이브 DB 와 떨어진 파일이다."""
    import sqlite3
    path = tmp_path / "tracker.db"
    db = sqlite3.connect(path)
    db.executescript("CREATE TABLE issue(id INTEGER PRIMARY KEY, title TEXT);"
                     "CREATE TABLE merge_request(id INTEGER PRIMARY KEY, issue_id INTEGER, repo TEXT, state TEXT,"
                     " detail TEXT, pan INTEGER);")
    db.commit()
    db.close()
    return path


def _merge(repo, env, db, issue, files, title=None, pan=0, q=None, prefix=SUB):
    """`--no-ff` 머지 커밋 하나(제목 `[#N] 머지: …`) — `q` 면 tracker 에 머지된 행(머지 sha 짧은 꼴)을, `title` 이면
    이슈 제목을 적는다. 머지 sha 전체를 돌려준다."""
    import sqlite3
    _git(repo, "checkout", "-q", "-b", f"b{issue}", env=env)
    _commit(repo, env, files, prefix=prefix)
    _git(repo, "checkout", "-q", "main", env=env)
    _git(repo, "merge", "-q", "--no-ff", "-m", f"[#{issue}] 머지: b{issue} — 관제소 머지 큐", f"b{issue}", env=env)
    full = _git(repo, "rev-parse", "HEAD", env=env)
    c = sqlite3.connect(db)
    if title is not None:
        c.execute("INSERT OR REPLACE INTO issue VALUES (?, ?)", (issue, title))
    if q is not None:
        short = _git(repo, "rev-parse", "--short", "HEAD", env=env)
        c.execute("INSERT INTO merge_request VALUES (?, ?, 'watchdog', 'merged', ?, ?)", (q, issue, f"{short} 머지", pan))
    c.commit()
    c.close()
    return full


def _notes_of(repo, ref="main"):
    return json.loads(_git(repo, "show", f"{ref}:release-notes.json"))


def test_publish_release_notes_records_merges_and_hides_titles(tmp_path, env):
    """발행마다 기록 파일 앞에 그 발행 하나가 선다 — 지난 발행 원본부터 이번 원본까지의 첫 부모 머지 커밋(새것이 앞)에
    tracker 의 판·큐 번호·이슈 제목. 고객사 이름이나 이 머신의 신원 값(여기선 git 메일)이 든 제목은 「(제목 가림)」이고,
    tracker 행이 없는 머지는 커밋 제목의 이슈 번호만 싣는다. 걸러 쓴 기록은 발행 게이트를 지나고, tracker 는 읽기만 한다."""
    home = _claude_home(tmp_path, env)
    db = _tracker(tmp_path)
    e = {**env, "WATCHDOG_TRACKER_DB": str(db)}
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, e, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    first_parent = _git(home, "rev-parse", "main")
    [r1] = _notes_of(remote)                         # 첫 발행 — 지난 원본이 없어 머지 목록은 빈다
    assert r1 == {"rel": 1, "source": first_parent, "published": _release_of(remote)["published"], "merges": []}
    m1 = _merge(home, env, db, 101, {"a.md": "가\n"}, title=f"{CUSTOMER} 현장 요청 반영", pan=1, q=501)
    m2 = _merge(home, env, db, 102, {"b.md": "나\n"}, title="pub@example.com 계정 알림 손질", q=502)
    m3 = _merge(home, env, db, 103, {"c.md": "다\n"}, title="업데이트 기록 파일", pan=2, q=503)
    m4 = _merge(home, env, db, 104, {"d.md": "라\n"})                                 # tracker 행 없음
    before = (os.stat(db).st_size, os.stat(db).st_mtime_ns)
    rc, out = _publish(tmp_path, e, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    assert "게이트 비밀 0 · 게이트 리터럴 0 · 게이트 고객사 0 · 초록" in out
    assert "업데이트 기록 · release-notes.json · 머지 4건 · 제목 3건(가림 2) · 발행 2개 몫" in out
    notes = _notes_of(remote)
    assert [r["rel"] for r in notes] == [2, 1] and notes[1]["source"] == first_parent
    assert notes[0]["source"] == m4 and notes[0]["published"] == _release_of(remote)["published"]
    got = [{k: v for k, v in m.items() if k != "at"} for m in notes[0]["merges"]]
    assert got == [
        {"issue": 104, "pan": None, "sha8": m4[:8], "q": None},
        {"issue": 103, "pan": 2, "sha8": m3[:8], "q": 503, "title": "업데이트 기록 파일"},
        {"issue": 102, "pan": 0, "sha8": m2[:8], "q": 502, "title": "(제목 가림)"},
        {"issue": 101, "pan": 1, "sha8": m1[:8], "q": 501, "title": "(제목 가림)"},
    ]
    assert all(datetime.datetime.fromisoformat(m["at"]).tzinfo for m in notes[0]["merges"])
    text = _git(remote, "show", "main:release-notes.json")
    assert CUSTOMER not in text and "pub@example.com" not in text
    assert (os.stat(db).st_size, os.stat(db).st_mtime_ns) == before


def test_publish_release_notes_without_customer_list_drop_titles(tmp_path, env):
    """고객사 목록이 비면 거르기가 고객사를 못 재므로 제목을 싣지 않는다 — 이슈 번호·판·sha 만."""
    home = _claude_home(tmp_path, env)
    db = _tracker(tmp_path)
    e = {**env, "WATCHDOG_TRACKER_DB": str(db)}
    remote, clone = _remote_and_clone(tmp_path, env)
    empty = tmp_path / "empty-names.txt"
    empty.write_text("# 비워 둠\n", encoding="utf-8")
    rc, out = _publish(tmp_path, e, "--push", "--repo-dir", str(clone), names=str(empty))
    assert rc == 0, out
    m1 = _merge(home, env, db, 201, {"a.md": "가\n"}, title="평범한 제목", pan=3, q=601)
    rc, out = _publish(tmp_path, e, "--push", "--repo-dir", str(clone), names=str(empty))
    assert rc == 0, out
    assert "업데이트 기록에 이슈 제목을 싣지 않는다" in out
    [m] = _notes_of(remote)[0]["merges"]
    assert {k: v for k, v in m.items() if k != "at"} == {"issue": 201, "pan": 3, "sha8": m1[:8], "q": 601}


def test_publish_notes_only_change_is_no_change(tmp_path, env):
    """발행 대상 밖(`specs/`)만 바꾼 머지는 콘솔 트리가 같고 기록만 달라질 자리다 — 「변경 없음」으로 끝나 빈 발행을
    만들지 않는다. 그 머지는 다음 발행의 기록에 실린다."""
    home = _claude_home(tmp_path, env)
    db = _tracker(tmp_path)
    e = {**env, "WATCHDOG_TRACKER_DB": str(db)}
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, e, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    first = _git(remote, "rev-parse", "main")
    ms = _merge(home, env, db, 301, {"specs/s.md": "설계\n"}, title="설계서만", q=701)
    rc, out = _publish(tmp_path, e, "--push", "--repo-dir", str(clone))
    assert rc == 0 and "변경 없음" in out, out
    assert _git(remote, "rev-parse", "main") == first and _git(remote, "tag", "-l") == "r1"
    mn = _merge(home, env, db, 302, {"NEW.md": "새 파일\n"}, title="새 파일", q=702)
    rc, out = _publish(tmp_path, e, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    assert [m["sha8"] for m in _notes_of(remote)[0]["merges"]] == [mn[:8], ms[:8]]


def test_same_as_previous_ignores_notes_file(tmp_path):
    """「변경 없음」 가르기는 `release.json` 과 `release-notes.json` 만 뺀다 — 대조군: 다른 파일이 다르면 다르다."""
    publish = _load_publish()
    for other, want in ((None, True), ("NEW.md", False)):
        tree, prev = tmp_path / f"t-{want}", tmp_path / f"p-{want}"
        for root, notes in ((tree, "[]\n"), (prev, '[{"rel": 1}]\n')):
            _write(root, {"README.md": "같다\n", "release.json": f'{{"number": {len(notes)}}}\n',
                          "release-notes.json": notes})
        if other:
            _write(tree, {other: "새\n"})
        assert publish.same_as_previous(str(tree), str(prev)) is want


def test_release_notes_keep_thirty_releases(tmp_path, env):
    """기록은 최근 30 발행 몫이다 — 지난 발행본의 기록(30개)을 이어 받아 앞에 이번 발행을 더하고 가장 오래된 하나를
    떨군다. 지난 기록에 같은 번호가 있으면(되살린 실행) 이번 것으로 바꾼다."""
    publish = _load_publish()
    home = _claude_home(tmp_path, env)
    src = _git(home, "rev-parse", "main")
    clone = tmp_path / "prev-clone"
    old = [{"rel": n, "source": src, "published": "2026-12-01", "merges": []} for n in range(30, 0, -1)]
    _write(clone, {"release.json": json.dumps({"number": 30, "source": src}),
                   "release-notes.json": json.dumps(old)})
    _git(tmp_path, "init", "-q", str(clone), env=env)
    _git(clone, "add", "-A", env=env)
    _git(clone, "commit", "-q", "-m", "r30", env=env)
    tree = tmp_path / "tree"
    tree.mkdir()
    names = _names(tmp_path, CUSTOMER)
    notes = publish.build_notes(str(home), str(clone), src, 31, "2026-12-11", str(tree), names,
                                str(tmp_path / "no-tracker.db"))
    assert len(notes) == publish.NOTES_KEEP == 30
    assert [r["rel"] for r in notes] == list(range(31, 1, -1))
    assert notes[0] == {"rel": 31, "source": src, "published": "2026-12-11", "merges": []}
    again = publish.build_notes(str(home), str(clone), src, 30, "2026-12-11", str(tree), names,
                                str(tmp_path / "no-tracker.db"))
    assert [r["rel"] for r in again][:2] == [30, 29] and len(again) == 30


# ── 쓰기 없는 --dry-run ───────────────────────────────────────────────────────

def test_publish_dry_run_writes_nothing(tmp_path, env):
    """--dry-run 은 트리·게이트·pytest 를 돌고 요약만 찍는다 — 원본, 클론, 원격, 상태 파일, TMPDIR 어디에도
    남는 것이 없다. 원본 main 이 아닌 브랜치에 있어도 main 의 SHA 를 뜬다."""
    home = _claude_home(tmp_path, env)
    sha = _git(home, "rev-parse", "main")
    _git(home, "switch", "-q", "-c", "side", env=env)
    _commit(home, env, {"README.md": "브랜치 변경\n"})
    remote, clone = _remote_and_clone(tmp_path, env)
    before = _snapshot(home, remote, clone, tmp_path / "home")
    rc, out = _publish(tmp_path, env, "--dry-run", "--repo-dir", str(clone))
    assert rc == 0, out
    assert f"main = {sha[:12]}" in out
    # 합성 트리 — 제외 목록·프로젝트 플러그인·캐시를 뺀 파일 수 + 발행 번호 파일(release.json)·업데이트 기록(release-notes.json)
    assert re.search(r"트리 · 관제소 · 파일 9개 · ", out), out
    assert "발행 번호 · r1" in out
    assert "게이트 비밀 0 · 게이트 리터럴 0 · 게이트 고객사 0 · 초록" in out
    assert re.search(r"pytest core · 초록 · 3 passed", out), out
    assert re.search(r"pytest diff-report · 초록 · 1 passed", out), out
    assert "판정 · 초록 (--dry-run" in out
    assert _snapshot(home, remote, clone, tmp_path / "home") == before
    assert not (tmp_path / "state").exists()
    assert os.listdir(env["TMPDIR"]) == []
    assert _git(home, "status", "--porcelain") == ""


def test_publish_dry_run_stops_on_customer_name(tmp_path, env):
    """고객사 이름 그물이 걸리면 빨강이고 pytest 를 건너뛴다 — 출력에 그 이름이 실리지 않는다."""
    _claude_home(tmp_path, env, {**SYNTH, "docs/x.md": f"{CUSTOMER} 사이트\n"})
    rc, out = _publish(tmp_path, env, "--dry-run")
    assert rc == 1, out
    assert "customer · docs/x.md:1" in out and "게이트 고객사 1" in out
    assert "pytest · 건너뜀(게이트 빨강)" in out
    assert out.strip().splitlines()[-1].endswith("이유: 게이트 고객사 1"), out      # 0 인 게이트 칸은 이유에 안 든다
    assert CUSTOMER not in out.replace(str(tmp_path), "")


PLUGIN_JSON = "claude-plugin/.claude-plugin/plugin.json"


def test_publish_stamps_plugin_version(tmp_path, env):
    """결정 1103.3 — 발행본의 세션 쪽 플러그인 매니페스트 version 은 `0.<발행 날짜(한국)>.<발행 번호>` 다(spec 3.7 —
    셋째 칸이 원본 커밋 수였다). 원본 트리(작업 트리와 커밋)는 `0.0.0-dev` 그대로고, 다른 칸은 그대로 실리며, 스테이지
    목록 대조도 지나간다."""
    man = {"name": "watchdog", "version": "0.0.0-dev", "description": "합성", "author": {"name": "watchdog"}}
    home = _claude_home(tmp_path, env, {**SYNTH, PLUGIN_JSON: json.dumps(man) + "\n"})
    _commit(home, env, {"NEW.md": "둘째 커밋\n"})
    assert _git(home, "rev-list", "--count", "main") == "2"     # 커밋 수(2)가 아니라 발행 번호(1)가 실린다
    days = {_kst_day("%Y%m%d")}
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--dry-run")
    days.add(_kst_day("%Y%m%d"))                                # 자정을 넘긴 실행도 받는다
    assert rc == 0, out
    m = re.search(r"플러그인 버전 · watchdog (0\.(\d{8})\.(\d+))", out)
    assert m and m.group(2) in days and m.group(3) == "1", out
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    days.add(_kst_day("%Y%m%d"))
    assert rc == 0, out
    published = json.loads(_git(remote, "show", f"main:{PLUGIN_JSON}"))
    ver = published.pop("version")
    day, n = re.fullmatch(r"0\.(\d{8})\.(\d+)", ver).groups()
    assert day in days and n == "1" and _release_of(remote)["number"] == 1
    assert published == {k: v for k, v in man.items() if k != "version"}
    assert json.loads((home / "tools" / "watchdog" / PLUGIN_JSON).read_text())["version"] == "0.0.0-dev"
    assert json.loads(_git(home, "show", f"main:tools/watchdog/{PLUGIN_JSON}"))["version"] == "0.0.0-dev"
    assert _git(home, "status", "--porcelain") == "" and _git(clone, "status", "--porcelain") == ""


def test_publish_keeps_plugin_version_when_plugin_unchanged(tmp_path, env):
    """판 E 리뷰 — 플러그인이 지난 발행본과 version 칸만 빼고 같으면 그 버전을 그대로 싣는다. 관제소 밖 커밋만 늘어난
    재발행은 「변경 없음」(rc 0)이고, 플러그인 내용이 바뀌면 새 발행 번호로 새 버전을 찍는다."""
    man = {"name": "watchdog", "version": "0.0.0-dev", "description": "합성"}
    skill = "claude-plugin/skills/s/SKILL.md"
    home = _claude_home(tmp_path, env, {**SYNTH, PLUGIN_JSON: json.dumps(man) + "\n", skill: "본문\n"})
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    first = json.loads(_git(remote, "show", f"main:{PLUGIN_JSON}"))["version"]
    assert re.fullmatch(r"0\.\d{8}\.1", first), first
    assert "새로 찍음(지난 발행본에 없음)" in out

    (home / "OUTSIDE.md").write_text("관제소 밖\n", encoding="utf-8")      # 원본 커밋만 는다
    _git(home, "add", "--", "OUTSIDE.md", env=env)
    _git(home, "commit", "-q", "-m", "밖", env=env)
    pushed = _git(remote, "rev-parse", "main")
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    assert f"플러그인 버전 · watchdog {first} · 지난 발행본과 같은 내용" in out and "변경 없음" in out
    assert _git(remote, "rev-parse", "main") == pushed

    _commit(home, env, {skill: "본문 바뀜\n"})
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    second = json.loads(_git(remote, "show", f"main:{PLUGIN_JSON}"))["version"]
    assert re.fullmatch(r"0\.\d{8}\.2", second) and second != first, (first, second)
    assert _release_of(remote)["number"] == 2
    assert f"새로 찍음(지난 발행본 {first})" in out


# ── 첫 발행과 원격 보호 ───────────────────────────────────────────────────────

def test_publish_first_then_second_passes_guard(tmp_path, env):
    """빈 원격에 첫 발행 → 트리 그대로 push 하고 상태 파일을 쓴다. 원격이 그대로면 둘째 발행도 원격 보호를
    지나가고, 원본에서 지운 파일은 발행본에서도 지워진다."""
    home = _claude_home(tmp_path, env)
    sha1 = _git(home, "rev-parse", "main")
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    assert "원격 main 비어 있음(첫 발행)" in out
    pushed = _git(remote, "rev-parse", "main")
    assert (tmp_path / "state" / "publish-last").read_text().strip() == pushed
    assert _tree_of(remote) == PUBLISHED
    msg = _git(remote, "log", "-1", "--format=%B", "main")
    assert msg.splitlines()[0] == f"관제소 발행 r1 — watchdog {sha1[:12]}"
    assert f"watchdog {sha1}" in msg and "파일 9개" in msg
    assert "게이트 비밀 0" in msg and "게이트 고객사 0" in msg and "pytest core · 초록" in msg

    sha2 = _commit(home, env, {"NEW.md": "새 파일\n"}, remove=["README.md"])
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    assert f"원격 main = 로컬 main = 마지막 발행({pushed[:12]})" in out
    second = _git(remote, "rev-parse", "main")
    assert _git(remote, "rev-parse", "main~1") == pushed
    assert (tmp_path / "state" / "publish-last").read_text().strip() == second
    files = _tree_of(remote)
    assert "NEW.md" in files and "README.md" not in files
    assert _git(remote, "log", "-1", "--format=%s", "main") == f"관제소 발행 r2 — watchdog {sha2[:12]}"
    assert _git(clone, "status", "--porcelain") == ""


@pytest.mark.parametrize("how", ["someone-pushed", "state-mismatch"])
def test_publish_refuses_when_remote_moved(tmp_path, env, how):
    """원격 main 이 이 도구가 마지막으로 push 한 커밋이 아니면 멈추고, 클론·원격·상태 파일이 그대로다."""
    home = _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    state = tmp_path / "state" / "publish-last"
    if how == "someone-pushed":
        other = tmp_path / "other"
        _git(tmp_path, "clone", "-q", str(remote), str(other), env=env)
        (other / "HAND.md").write_text("손 커밋\n", encoding="utf-8")
        _git(other, "add", "--", "HAND.md", env=env)
        _git(other, "commit", "-q", "-m", "남의 커밋", env=env)
        _git(other, "push", "-q", "origin", "main", env=env)
    else:
        state.write_text("0" * 40 + "\n", encoding="utf-8")
    remote_before = _git(remote, "rev-parse", "main")
    state_before = state.read_text()
    clone_main = _git(clone, "rev-parse", "main")
    clone_files = _snapshot(clone)
    clone_files = {k: v for k, v in clone_files.items() if f"{os.sep}.git{os.sep}" not in k}
    _commit(home, env, {"NEW.md": "새 파일\n"})
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 3, out
    assert "멈춤 ·" in out and "사람이 원격을 보고 정한다" in out
    assert _git(remote, "rev-parse", "main") == remote_before
    assert _git(clone, "rev-parse", "main") == clone_main
    assert _git(clone, "status", "--porcelain") == ""
    after = {k: v for k, v in _snapshot(clone).items() if f"{os.sep}.git{os.sep}" not in k}
    assert after == clone_files
    assert state.read_text() == state_before


def test_publish_state_write_failure_is_told_apart(tmp_path, env):
    """push 는 됐는데 상태 파일만 못 쓰면(#1085 재리뷰 Minor ①) rc 4 와 「push 됨 · 상태 파일만 실패」, 그 SHA,
    손으로 고칠 한 줄을 찍고 클론은 되돌리지 않는다(로컬 = 원격). 다음 실행은 원격 보호에서 멈추되 같은 단서를
    주고, 안내대로 상태 파일을 고치면 지나간다."""
    home = _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    blocker = tmp_path / "blocker"
    blocker.write_text("디렉터리 자리에 놓인 파일\n", encoding="utf-8")
    state = blocker / "publish-last"                   # 부모가 파일이라 쓰기가 실패한다(root 도 같다)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone), "--state-file", str(state))
    assert rc == 4, out
    pushed = _git(remote, "rev-parse", "main")
    assert f"push 됨 · 상태 파일만 실패 — origin main = {pushed}" in out
    assert f"echo {pushed} > {state}" in out
    assert "클론 되돌림" not in out
    assert _git(clone, "rev-parse", "main") == pushed and _git(clone, "status", "--porcelain") == ""

    blocker.unlink()
    blocker.mkdir()
    _commit(home, env, {"NEW.md": "새 파일\n"})
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone), "--state-file", str(state))
    assert rc == 3, out
    assert "push 됨 · 상태 파일만" in out and f"echo {pushed} > {state}" in out
    assert _git(remote, "rev-parse", "main") == pushed

    state.write_text(pushed + "\n", encoding="utf-8")
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone), "--state-file", str(state))
    assert rc == 0, out
    assert _git(remote, "rev-parse", "main~1") == pushed
    assert state.read_text().strip() == _git(remote, "rev-parse", "main")


def test_publish_refuses_dirty_clone(tmp_path, env):
    """클론에 미커밋 변경이 있으면 pytest 전에 멈춘다."""
    _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    (clone / "stray.txt").write_text("손 변경\n", encoding="utf-8")
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 3, out
    assert "미커밋 변경" in out and "pytest core" not in out
    assert _git(remote, "for-each-ref") == ""


def test_publish_refuses_clone_without_identity(tmp_path, env):
    """클론에서 커밋 신원이 서지 않으면 pytest 전에 멈춘다 — 커밋 단계에서야 알면 긴 pytest 를 버린다."""
    _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    bare = tmp_path / "gitconfig-noid"
    bare.write_text("[user]\n\tuseConfigOnly = true\n[init]\n\tdefaultBranch = main\n", encoding="utf-8")
    rc, out = _publish(tmp_path, {**env, "GIT_CONFIG_GLOBAL": str(bare)}, "--push", "--repo-dir", str(clone))
    assert rc == 3, out
    assert "커밋 신원이 없다" in out and "pytest core" not in out
    assert _git(remote, "for-each-ref") == "" and _git(clone, "status", "--porcelain") == ""


def test_publish_needs_repo_dir(tmp_path, env):
    """발행 클론 자리가 없으면(site.toml 에도) 멈춘다 — --dry-run 은 돈다(위 테스트)."""
    _claude_home(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--push")
    assert rc == 2 and "repo_dir" in out, out


def test_publish_console_real_run_requires_push(tmp_path, env):
    """관제소 대상의 실제 실행은 --push 를 요구한다 — 커밋만 하고 멈추면 다음 실행이 원격 보호에 걸려 도구
    안에서 되살릴 길이 없다(결정 이력 판 B). 아무것도 읽거나 쓰기 전에 거절한다."""
    _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--repo-dir", str(clone))
    assert rc == 2, out
    assert "--push" in out and "--dry-run" in out and "pytest" not in out
    assert _git(remote, "for-each-ref") == "" and _git(clone, "status", "--porcelain") == ""


def test_publish_plugin_name_must_be_project_plugin(tmp_path, env):
    """`--plugin` 은 `pubgate.PROJECT_PLUGINS` 중 하나만 받는다 — 일반 팀 플러그인이나 없는 이름은 거절."""
    _claude_home(tmp_path, env)
    proj = _project(tmp_path, env)
    for name in ("alpha", "nope"):
        rc, out = _publish(tmp_path, env, "--plugin", name, "--to", str(proj), "--issue", "7", "--dry-run")
        assert rc == 2, out
        assert "프로젝트 플러그인" in out and "트리 ·" not in out


def test_publish_missing_customer_list_says_skipped(tmp_path, env):
    """고객사 이름 목록이 없으면 요약과 커밋 본문이 진짜 0 이 아니라 「고객사 건너뜀(목록 없음)」이다."""
    _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    missing = str(tmp_path / "no-such-names.txt")
    rc, out = _publish(tmp_path, env, "--dry-run", names=missing)
    assert rc == 0, out
    assert "게이트 고객사 건너뜀(목록 없음)" in out and "게이트 고객사 0" not in out
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone), names=missing)
    assert rc == 0, out
    msg = _git(remote, "log", "-1", "--format=%B", "main")
    assert "게이트 고객사 건너뜀(목록 없음)" in msg and "게이트 고객사 0" not in msg


def test_publish_empty_customer_list_says_skipped_and_still_publishes(tmp_path, env):
    """목록 파일이 있되 이름이 0개여도 발행은 막지 않고(건너뜀은 경고) 요약만 「고객사 건너뜀(목록 비어 있음)」이다(#1961)."""
    _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    empty = tmp_path / "empty-names.txt"
    empty.write_text("# 비워 둠\n\n", encoding="utf-8")
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone), names=str(empty))
    assert rc == 0, out
    assert "게이트 고객사 건너뜀(목록 비어 있음)" in out and "게이트 고객사 0" not in out
    msg = _git(remote, "log", "-1", "--format=%B", "main")
    assert "게이트 고객사 건너뜀(목록 비어 있음)" in msg


# ── 테스트가 트리에 남긴 것 · 실패 뒤 되돌리기 · 변경 없음 ─────────────────────────

LITTERING = {
    **SYNTH,
    ".gitignore": "__pycache__/\n*.pyc\n",
    "tests/helpermod.py": "VALUE = 1\n",
    "tests/test_core_litter.py": (
        "import os\nimport subprocess\nimport sys\n\n\n"
        "def test_litter():\n"
        "    here = os.path.dirname(os.path.abspath(__file__))\n"
        "    with open(os.path.join(here, '..', 'LEFTOVER.txt'), 'w') as f:\n"
        "        f.write('x')\n"
        "    env = {k: v for k, v in os.environ.items() if k != 'PYTHONDONTWRITEBYTECODE'}\n"
        "    subprocess.run([sys.executable, '-c', 'import helpermod'], cwd=here, env=env, check=True)\n"
        "    assert any(n.endswith('.pyc') for n in os.listdir(os.path.join(here, '__pycache__')))\n"),
}


def test_publish_pytest_litter_is_not_published(tmp_path, env):
    """pytest 는 트리의 사본에서 돈다 — 테스트가 트리에 쓴 파일과 자식 python 이 남긴 `__pycache__` 가
    발행본에 실리지 않고, 스테이지 목록 대조도 지나간다(트리 `.gitignore` 가 `.pyc` 를 빼도)."""
    _claude_home(tmp_path, env, LITTERING)
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--dry-run")
    assert rc == 0, out
    n = _file_count(out)
    assert re.search(r"pytest core · 초록 · 4 passed", out), out
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    files = _tree_of(remote)
    assert "LEFTOVER.txt" not in files and not [f for f in files if f.endswith(".pyc")]
    assert len(files) == n == _file_count(out)
    assert (tmp_path / "state" / "publish-last").read_text().strip() == _git(remote, "rev-parse", "main")
    assert _git(clone, "status", "--porcelain") == ""


@pytest.mark.parametrize("fail", ["commit", "push"])
def test_publish_failure_after_replace_restores_clone(tmp_path, env, fail):
    """클론 내용을 바꾼 뒤의 실패(커밋·push)는 클론을 이 실행 전 HEAD 로 되돌린다 — 클론이 깨끗하고 상태
    파일·원격이 그대로라 다음 실행이 막히지 않는다. 첫 발행(빈 클론)과 둘째 발행 둘 다."""
    home = _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    shim_dir, _ = _git_shim(tmp_path, env, fail=fail)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone), path_prefix=shim_dir)
    assert rc == 3, out
    assert "클론 되돌림 · 빈 main" in out
    assert _git(clone, "status", "--porcelain", "--ignored") == ""
    assert subprocess.run(["git", "-C", str(clone), "rev-parse", "--verify", "-q", "main"],
                          capture_output=True).returncode != 0
    assert _git(remote, "for-each-ref") == "" and not (tmp_path / "state").exists()

    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    first = _git(remote, "rev-parse", "main")
    _commit(home, env, {"NEW.md": "새 파일\n"})
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone), path_prefix=shim_dir)
    assert rc == 3, out
    assert f"클론 되돌림 · {first[:12]}" in out
    assert _git(clone, "status", "--porcelain", "--ignored") == ""
    assert _git(clone, "rev-parse", "main") == first == _git(remote, "rev-parse", "main")
    assert (tmp_path / "state" / "publish-last").read_text().strip() == first

    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    assert _git(remote, "rev-parse", "main~1") == first


def test_restore_clone_resets_even_when_tag_delete_fails(tmp_path, env, capsys):
    """태그 지우기가 실패해도(태그를 만들기 전에 실패한 실행) 클론은 이 실행 전 HEAD 로 돌아간다 — 태그 단계 실패가
    reset·clean 을 건너뛰게 하지 않는다. 실패는 경고 한 줄로 알린다."""
    pub = _load_publish()
    repo = tmp_path / "clone"
    _git(tmp_path, "init", "-q", str(repo), env=env)
    _write(repo, {"a.txt": "1\n"})
    _git(repo, "add", "a.txt", env=env)
    _git(repo, "commit", "-q", "-m", "a", env=env)
    orig = _git(repo, "rev-parse", "HEAD")
    _write(repo, {"a.txt": "2\n"})
    _git(repo, "commit", "-q", "-am", "b", env=env)
    _write(repo, {"litter.txt": "x\n"})
    pub.restore_clone(str(repo), orig, tag="v-never-made")
    out = capsys.readouterr().out
    assert _git(repo, "rev-parse", "HEAD") == orig
    assert _git(repo, "status", "--porcelain", "--ignored") == ""
    assert "git tag" in out


def test_publish_same_tree_twice_is_no_change(tmp_path, env):
    """같은 원본을 두 번 발행하면 둘째는 원격 보호를 지나 「변경 없음」으로 rc 0 — 빈 커밋을 만들지 않는다."""
    _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    first = _git(remote, "rev-parse", "main")
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    assert f"원격 main = 로컬 main = 마지막 발행({first[:12]})" in out and "변경 없음" in out
    assert _git(remote, "rev-parse", "main") == first == _git(clone, "rev-parse", "main")
    assert (tmp_path / "state" / "publish-last").read_text().strip() == first
    assert _git(clone, "status", "--porcelain") == ""


def test_publish_project_plugin_only_change_is_no_change(tmp_path, env):
    """프로젝트 플러그인은 발행 트리에 없고 그 트리 해시를 싣던 `PLUGIN_TREES` 도 걷었다(spec 3.7 — 읽는 쪽이 143
    반영뿐이었다). 그래서 프로젝트 플러그인만 바꾼 원본은 「변경 없음」이고 번호를 쓰지 않는다."""
    home = _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0, out
    first = _git(remote, "rev-parse", "main")
    assert "PLUGIN_TREES" not in _tree_of(remote) and "PLUGIN_TREES" not in out
    _commit(home, env, {f"plugins/{PROJ}/plugin.py": "TEAM_LITERALS = frozenset()\nX = 2\n"})
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 0 and "변경 없음" in out, out
    assert _git(remote, "rev-parse", "main") == first and _git(remote, "tag", "-l") == "r1"
    assert not any(f.startswith(f"plugins/{PROJ}/") for f in _tree_of(remote))


# ── force 없음 ────────────────────────────────────────────────────────────────

def test_publish_never_force_pushes(tmp_path, env):
    """정적: 도구 글에 덮어쓰는 push 의 인자가 없다. 동적: push 는 `git push --atomic origin main refs/tags/r<n>` 한
    번뿐이다."""
    text = open(PUBLISH, encoding="utf-8").read()
    for bad in ("--force", "--force-with-lease", '"-f"', "'-f'", "+main", "+refs/", "--mirror",
                "--delete", "push.default"):
        assert bad not in text, bad

    shim_dir, log = _git_shim(tmp_path, env)
    _claude_home(tmp_path, env)
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone), path_prefix=shim_dir)
    assert rc == 0, out
    calls = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()]
    pushes = [c for c in calls if "push" in c]
    assert pushes == [["-C", str(clone), "push", "--atomic", "origin", "main", "refs/tags/r1"]]


# ── 발행 트리의 pytest ────────────────────────────────────────────────────────

def _source_layout():
    """(저장소 뿌리) — 이 관제소 디렉터리가 원본(지금 자리의 하위 디렉터리든 작업 레포의 뿌리든)의 git 체크아웃일
    때만. 발행본(CI·팀원 클론)은 뿌리에 `release.json` 이 있어 None 이다(원본에는 그 파일이 없다)."""
    if os.path.exists(os.path.join(WD, "release.json")):
        return None
    p = subprocess.run(["git", "-C", WD, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def test_publish_tree_pytest_green(tmp_path, env):
    """실제 발행 트리(원본 HEAD 에서 뜬 것)에서 레인 (1) 이 수집 오류 없이 모이고, 합성 트리에서 빨강이면
    발행이 멈춘다(아무것도 쓰지 않는다). 실제 트리 전체 실행은 `bin/publish --dry-run` 이 잰다."""
    if _source_layout() is not None:
        publish = _load_publish()
        tree = tmp_path / "real"
        top, prefix, sha = publish.resolve_source(WD, "HEAD")
        publish.build_console_tree(top, sha, prefix, str(tree))
        assert not (tree / "plugins" / PROJ).exists()
        assert not (tree / "tests" / "live").exists()
        for r in pubgate.lane1_runs(str(tree)):
            p = subprocess.run([sys.executable, "-m", "pytest", *r.targets, "--collect-only", "-q",
                                "-p", "no:cacheprovider"],
                               cwd=r.cwd, env={**env, **r.env}, capture_output=True, text=True,
                               timeout=300)
            tail = (p.stdout + p.stderr).strip().splitlines()[-1:]
            assert p.returncode == 0, (r.name, tail, p.stdout[-2000:])
            assert re.search(r"\d+ tests? collected", p.stdout), (r.name, tail)
            assert "error" not in tail[0].lower(), (r.name, tail)

    _claude_home(tmp_path, env, {**SYNTH, "tests/test_core_bad.py": "def test_bad():\n    assert 0\n"})
    remote, clone = _remote_and_clone(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--push", "--repo-dir", str(clone))
    assert rc == 1, out
    assert "pytest core · 빨강" in out and "FAILED tests/test_core_bad.py::test_bad" in out
    assert "판정 · 빨강 — 아무것도 쓰지 않았다" in out
    # 마지막 줄 하나로 이유가 읽힌다 — 머지 뒤 작업 로그는 출력 꼬리만 남긴다(이슈 #2379)
    last = out.strip().splitlines()[-1]
    assert last.endswith("이유: pytest core tests/test_core_bad.py::test_bad"), last
    assert _git(remote, "for-each-ref") == ""
    assert not (tmp_path / "state").exists() or list((tmp_path / "state").iterdir()) == []


# ── 플러그인 대상 ─────────────────────────────────────────────────────────────

def _project(tmp_path, env):
    proj = tmp_path / "project"
    proj.mkdir()
    _git(proj, "init", "-q", "-b", "work", env=env)
    _write(proj, {"app.txt": "앱\n", f"tools/watchdog-plugins/{PROJ}/old.py": "옛 파일\n"})
    _git(proj, "add", "--all", "--", ".", env=env)
    _git(proj, "commit", "-q", "-m", "프로젝트", env=env)
    (proj / "staged.txt").write_text("남의 스테이지\n", encoding="utf-8")
    _git(proj, "add", "--", "staged.txt", env=env)
    return proj


def test_publish_plugin_target(tmp_path, env):
    """플러그인 대상 — --dry-run 은 프로젝트를 안 건드리고, 실제 발행은 `tools/watchdog-plugins/<이름>/`
    만 바꿔 `[#N]` 커밋 하나를 만든다(브랜치·push 없음, 남의 스테이지는 그대로). 레인 (2) 는 바깥 플러그인
    경로로 그 플러그인을 켠다."""
    home = _claude_home(tmp_path, env)
    sha = _git(home, "rev-parse", "main")
    proj = _project(tmp_path, env)
    head = _git(proj, "rev-parse", "HEAD")
    before = _snapshot(proj)
    rc, out = _publish(tmp_path, env, "--plugin", PROJ, "--to", str(proj), "--issue", "7",
                       "--dry-run")
    assert rc == 0, out
    assert re.search(rf"트리 · 플러그인 {PROJ} · 파일 2개 · ", out), out
    assert f"pytest plugin-{PROJ} · 초록 · 1 passed" in out
    assert _snapshot(proj) == before

    rc, out = _publish(tmp_path, env, "--plugin", PROJ, "--to", str(proj), "--issue", "7")
    assert rc == 0, out
    assert _git(proj, "rev-parse", "HEAD~1") == head
    assert _git(proj, "symbolic-ref", "--short", "HEAD") == "work"
    assert _git(proj, "log", "-1", "--format=%s") == f"[#7] 관제소 {PROJ} 플러그인 발행 — watchdog {sha[:12]}"
    assert f"watchdog {sha}" in _git(proj, "log", "-1", "--format=%b")
    changed = sorted(_git(proj, "show", "--name-only", "--format=", "HEAD").splitlines())
    assert changed == [f"tools/watchdog-plugins/{PROJ}/{f}"
                       for f in ("old.py", "plugin.py", "tests/test_esq_ok.py")]
    assert _git(proj, "diff", "--cached", "--name-only") == "staged.txt"
    assert _git(proj, "remote") == ""


def test_publish_plugin_pytest_litter_is_not_published(tmp_path, env):
    """플러그인 대상도 pytest 는 사본에서 돈다(#1085 재리뷰 Minor ③) — 플러그인 테스트가 제 디렉터리에 쓴 파일과
    자식 python 이 남긴 `__pycache__`, 레인 (2) 의 임시 conftest 가 `tools/watchdog-plugins/<이름>/` 에 실리지
    않고, 스테이지 목록 대조도 지나간다(플러그인 `.gitignore` 가 `.pyc` 를 빼도)."""
    litter = {
        **SYNTH,
        f"plugins/{PROJ}/.gitignore": "__pycache__/\n*.pyc\n",
        f"plugins/{PROJ}/tests/helpermod.py": "VALUE = 1\n",
        f"plugins/{PROJ}/tests/test_esq_litter.py": (
            "import os\nimport subprocess\nimport sys\n\n\n"
            "def test_litter():\n"
            "    here = os.path.dirname(os.path.abspath(__file__))\n"
            "    with open(os.path.join(here, '..', 'LEFTOVER.txt'), 'w') as f:\n"
            "        f.write('x')\n"
            "    env = {k: v for k, v in os.environ.items() if k != 'PYTHONDONTWRITEBYTECODE'}\n"
            "    subprocess.run([sys.executable, '-c', 'import helpermod'], cwd=here, env=env, check=True)\n"
            "    assert any(n.endswith('.pyc') for n in os.listdir(os.path.join(here, '__pycache__')))\n"),
    }
    _claude_home(tmp_path, env, litter)
    proj = _project(tmp_path, env)
    rc, out = _publish(tmp_path, env, "--plugin", PROJ, "--to", str(proj), "--issue", "7")
    assert rc == 0, out
    assert f"pytest plugin-{PROJ} · 초록 · 2 passed" in out
    sub = f"tools/watchdog-plugins/{PROJ}"
    committed = sorted(_git(proj, "ls-tree", "-r", "--name-only", "HEAD", "--", sub).splitlines())
    assert committed == [f"{sub}/{f}" for f in (".gitignore", "plugin.py", "tests/helpermod.py",
                                                 "tests/test_esq_litter.py", "tests/test_esq_ok.py")]
    on_disk = sorted(os.path.relpath(os.path.join(dp, fn), proj).replace(os.sep, "/")
                     for dp, _, fns in os.walk(proj / sub) for fn in fns)
    assert on_disk == committed
    assert _git(proj, "status", "--porcelain", "--ignored", "--", sub) == ""


# ── 배포 사본에 release.json 옮기기 ─────────────────────────────────────────────

def _deploy_fence(name):
    text = open(os.path.join(WD, "bin", "deploy-console"), encoding="utf-8").read()
    lines = text.splitlines()
    begin = [i for i, s in enumerate(lines) if s.startswith(f"# >>> {name}")]
    end = [i for i, s in enumerate(lines) if s.startswith(f"# <<< {name}")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], name
    return "\n".join(lines[begin[0] + 1:end[0]])


@pytest.mark.parametrize("published", [True, False], ids=["발행 트리", "원본 트리"])
def test_deploy_copies_release_json(tmp_path, published):
    """`deploy-console`(과 그 울타리를 싣는 `bin/install`)은 발행 트리의 `release.json` 을 최상위 고정 파일로 배포
    사본에 옮긴다 — 배포 사본에서 `release.number` 가 그 번호를 읽는다. 원본 트리에는 그 파일이 없고 그대로 돈다."""
    import release
    src, dst = tmp_path / "src", tmp_path / "dst"
    _write(src, {"a.py": "A = 1\n", "conftest.py": "", "CLAUDE.md": "본문\n", "assets/x.txt": "x\n",
                 "docs/d.md": "문서\n", "prompts/p.md": "지시\n"})
    if published:
        _write(src, {"release.json": json.dumps({"number": 5, "compat": release.COMPAT}) + "\n"})
    dst.mkdir()
    script = "\n".join(["set -euo pipefail", f"cd {str(src)!r}", f"DST={str(dst)!r}",
                        _deploy_fence("deploy-files"), "static_assets=(assets/x.txt)", _deploy_fence("core-copy")])
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert (dst / "CLAUDE.md").is_file() and (dst / "a.py").is_file() and not (dst / "conftest.py").exists()
    assert (dst / "release.json").exists() == published
    assert release.number(str(dst)) == (5 if published else 0)
    install = open(os.path.join(WD, "bin", "install"), encoding="utf-8").read()
    assert '_differ "$DST" "${files[@]}" "${top_files[@]}" "${static_assets[@]}"' in install    # 드리프트도 같은 목록


# ── CI 워크플로 ───────────────────────────────────────────────────────────────

def test_ci_workflow_runs_same_lane(monkeypatch):
    """워크플로는 `pubgate.py --ci .` 와 `pubgate.py --pytest .` 를 돌고, `--pytest` 는 `lane1_runs` 의 묶음
    그대로(cwd·대상·env) pytest 를 부른다 — `bin/claude-test`·`bin/publish` 와 같은 목록이다."""
    text = open(CI_YML, encoding="utf-8").read()
    runs = re.findall(r"^\s*(?:- )?run: (.+)$", text, re.M)
    assert runs == ["python3 -m pip install pytest==8.3.5 Pygments==2.18.0 Pillow==11.3.0",
                    "sudo apt-get update -q && sudo apt-get install -y -q ripgrep && /usr/bin/rg --version",
                    "python3 pubgate.py --ci .", "python3 pubgate.py --pytest ."]
    assert re.search(r"^\s*runs-on: ubuntu-24\.04$", text, re.M)
    assert re.search(r"^\s*TZ: Asia/Seoul$", text, re.M)
    assert re.findall(r"uses: (\S+)", text) == ["actions/checkout@v4", "actions/setup-python@v5"]
    assert 'python-version: "3.12"' in text
    assert re.search(r"branches: \[main\]", text) and "workflow_dispatch" in text
    assert "git config" not in text
    # 공개 레포에서만 돈다(작업 레포는 비공개 — 머지마다 돌면 무료 실행 시간을 넘는다), 새 발행이 앞 실행을 끊는다(spec 3.7)
    assert re.search(r"^  gate:\n    if: \$\{\{ !github\.event\.repository\.private \}\}$", text, re.M), text
    assert re.search(r"^concurrency:\n  group: ci-\$\{\{ github\.ref \}\}\n  cancel-in-progress: true$", text, re.M), text

    calls = []

    def fake_run(argv, cwd=None, env=None, **kw):
        calls.append((cwd, argv, env))
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(pubgate.subprocess, "run", fake_run)
    assert pubgate.main(["--pytest", WD]) == 0
    want = pubgate.lane1_runs(WD)
    assert [c[0] for c in calls] == [r.cwd for r in want]
    for (cwd, argv, e), r in zip(calls, want):
        i = argv.index("pytest")
        assert argv[:i + 1] == [sys.executable, "-m", "pytest"]
        assert argv[i + 1:i + 1 + len(r.targets)] == r.targets
        for k, v in r.env.items():
            assert k in e and (v == e[k] or k == "WATCHDOG_SITE"), k

    publish = _load_publish()
    seen = []
    monkeypatch.setattr(publish, "_pytest",
                        lambda name, cwd, targets, env, work, idx: seen.append((name, cwd, targets))
                        or (True, f"pytest {name} · 초록"))
    monkeypatch.setattr(publish, "say", lambda msg: None)
    assert publish.run_lane1(WD, "/nonexistent")[0]
    assert seen == [(r.name, r.cwd, r.targets) for r in want]


def test_red_reason_names_first_failure_timeout_and_gate():
    """판정 줄의 이유 — 첫 실패 이름, 타임아웃, 0 이 아닌 게이트 칸만(이슈 #2379, 12-04 15:34 는 타임아웃이었다)."""
    publish = _load_publish()
    assert publish.red_reason([
        "pytest core · 빨강 · 2 failed, 10 passed in 3.0s · 첫 실패 tests/test_a.py::t 외 1건",
        "pytest diff-report · 초록 · 637 passed in 41.82s",
        "pytest scrub · 빨강 · 타임아웃(1800초)"]) == \
        "pytest core tests/test_a.py::t 외 1건; pytest scrub 타임아웃(1800초)"
    assert publish.red_reason(["게이트 비밀 0", "게이트 리터럴 2", "게이트 고객사 건너뜀(목록 없음)"]) == "게이트 리터럴 2"
    assert publish.red_reason([]) == "이유 줄 없음"


def _fake_pytest_run(monkeypatch, publish, stdout, stderr="", rc=0):
    """`_pytest` 가 부르는 자식을 가짜로 — 부른 인자를 모은다. 낮은 우선순위 접두는 빈 목록이다(접두는 제 시험이 잰다)."""
    import claude_run
    monkeypatch.setattr(claude_run, "low_prio_prefix", lambda: [])
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, rc, stdout, stderr)

    monkeypatch.setattr(publish.subprocess, "run", fake_run)
    return calls


def test_core_lane_runs_in_parallel_within_worker_cap(tmp_path, monkeypatch):
    """core 는 `fullslots.WORKERS` 워커로 나눠 돈다 — 한 프로세스로는 약 30분이라 한도(1800초)에 걸렸다(이슈 #20016).
    짧은 diff-report 와 플러그인 레인은 그대로 직렬이고, xdist 가 없는 기계는 core 도 직렬이다."""
    import fullslots
    publish = _load_publish()
    calls = _fake_pytest_run(monkeypatch, publish, "1 passed in 0.01s\n")
    monkeypatch.setattr(publish.importlib.util, "find_spec", lambda name: object())
    for i, name in enumerate(("core", "diff-report", f"plugin-{PROJ}")):
        assert publish._pytest(name, str(tmp_path), ["tests/"], {}, str(tmp_path), i)[0]
    core, *rest = calls
    assert core[core.index("-n") + 1] == str(fullslots.WORKERS)
    assert all("-n" not in argv for argv in rest)

    monkeypatch.setattr(publish.importlib.util, "find_spec", lambda name: None)
    assert publish._pytest("core", str(tmp_path), ["tests/"], {}, str(tmp_path), 3)[0]
    assert "-n" not in calls[-1]


def test_pytest_runs_at_low_priority(tmp_path, monkeypatch):
    """발행의 시험은 머지 게이트와 같은 낮은 우선순위 접두로 돈다(이슈 #20121). 접두가 없는 기계는 시험만 돈다."""
    import claude_run
    publish = _load_publish()
    calls = _fake_pytest_run(monkeypatch, publish, "1 passed in 0.01s\n")
    for prefix in (["low", "--"], []):
        monkeypatch.setattr(claude_run, "low_prio_prefix", lambda p=prefix: list(p))
        assert publish._pytest("core", str(tmp_path), ["tests/"], {}, str(tmp_path), 0)[0]
        assert calls[-1][:len(prefix) + 3] == [*prefix, sys.executable, "-m", "pytest"]


def test_lanes_share_the_time_the_caller_gave(tmp_path, monkeypatch, capsys):
    """`--tests-within` 은 모든 레인이 나눠 쓰는 시한이다(이슈 #20689). 안 주면 레인마다 안전 상수다."""
    import types
    publish = _load_publish()
    now, given = [1000.0], []
    monkeypatch.setattr(publish, "time", types.SimpleNamespace(monotonic=lambda: now[0]))

    def lanes(_a):
        for i, took in enumerate((500, 400, 0)):
            def run(argv, took=took, **kw):
                given.append(kw["timeout"])
                now[0] += took
                return subprocess.CompletedProcess(argv, 0, "1 passed in 0.01s\n", "")
            with monkeypatch.context() as m:
                m.setattr(publish.subprocess, "run", run)
                publish._pytest("diff-report", str(tmp_path), ["t"], {}, str(tmp_path), i)
        return 0
    monkeypatch.setattr(publish, "run", lanes)
    assert publish.main(["--dry-run", "--tests-within", "800"]) == 0
    assert given == [800, 300, 1]
    given.clear()
    assert publish.main(["--dry-run"]) == 0
    assert given == [publish.PYTEST_TIMEOUT_SEC] * 3
    with pytest.raises(SystemExit):
        publish.main(["--dry-run", "--tests-within", "0"])


def test_pytest_line_carries_summary_not_server_noise(tmp_path, monkeypatch):
    """결과 줄은 pytest 요약(건수와 걸린 시간)이다 — 시험이 stderr 로 흘린 서버 로그가 끝에 와도(이슈 #20016)."""
    publish = _load_publish()
    _fake_pytest_run(monkeypatch, publish, "....\n10 passed, 2 skipped in 301.50s (0:05:01)\n",
                     "2026-12-06T22:43:25 GET /c/alice/x -> raw\n")
    ok, line = publish._pytest("core", str(tmp_path), ["tests/"], {}, str(tmp_path), 0)
    assert ok and line == "pytest core · 초록 · 10 passed, 2 skipped in 301.50s (0:05:01)"


def test_red_lines_keep_the_error_text(tmp_path, monkeypatch, capsys):
    """진 시험 줄에 오류 원문이 남는다 — pytest 짧은 요약이 80칸에서 자르거나(이름이 길면) 이유를 뺀 것도(이슈 #20463)."""
    publish = _load_publish()
    long = "tests/test_b.py::test_other_failures[a b-" + "x" * 80 + "]"
    _fake_pytest_run(monkeypatch, publish, "\n".join([
        "==================================== ERRORS ====================================",
        "_________________ ERROR at setup of test_gate ________________",
        "    conn = open_db()",
        "E   sqlite3.OperationalError: database is locked",
        "=================================== FAILURES ===================================",
        "_ " + long.split("::")[1] + " _",
        ">   assert 1 == 2",
        "E   AssertionError: assert 1 == 2",
        "=========================== short test summary info ============================",
        "ERROR tests/test_a.py::test_gate - sq...",
        "FAILED " + long,
        "1 failed, 9 passed, 1 error in 3.00s", ""]), rc=1)
    ok, line = publish._pytest("core", str(tmp_path), ["tests/"], {}, str(tmp_path), 0)
    out = capsys.readouterr().out
    assert not ok
    assert "ERROR tests/test_a.py::test_gate - sqlite3.OperationalError: database is locked" in out
    assert f"FAILED {long} - AssertionError: assert 1 == 2" in out
    assert line.endswith("첫 실패 tests/test_a.py::test_gate 외 1건")


_SHAKY = ("import os\nimport pytest\nHERE = os.path.dirname(os.path.abspath(__file__))\n"
          "@pytest.mark.parametrize('n', range(%d))\ndef test_shaky(n):\n    seen = os.path.join(HERE, f'seen{n}')\n"
          "    first = not os.path.exists(seen)\n    open(seen, 'w').close()\n    assert not first\n"
          "def test_fine():\n    pass\n")


@pytest.mark.parametrize("count,ok,told", [
    (2, True, "재실행 초록(흔들림 2건)"),                      # 혼자 돌리면 통과한다
    (4, False, "첫 실패 test_s.py::test_shaky[0] 외 3건"),    # 상한(3)을 넘으면 다시 돌지 않는다
])
def test_shaky_tests_are_run_once_more_alone(tmp_path, capsys, monkeypatch, count, ok, told):
    """이슈 #20687 — 12-24 부하 80 에서 8건이 흔들려 발행이 막혔다. 머지 게이트처럼 진 시험만 혼자 한 번 더 돈다."""
    publish = _load_publish()
    monkeypatch.setattr("claude_run.low_prio_prefix", lambda: [])       # 진짜 scope 를 안 만든다(이슈 #20710)
    (tmp_path / "test_s.py").write_text(_SHAKY % count, encoding="utf-8")
    got, line = publish._pytest("diff-report", str(tmp_path), ["test_s.py"], {}, str(tmp_path / "w"), 0)
    out = capsys.readouterr().out
    assert got is ok and told in line and ("· 초록 ·" in line) is ok
    assert ("흔들림 · diff-report test_s.py::test_shaky[0]" in out) is ok and ("FAILED " in out) is not ok


def test_a_test_that_fails_again_alone_stays_red(tmp_path, capsys, monkeypatch):
    publish = _load_publish()
    monkeypatch.setattr("claude_run.low_prio_prefix", lambda: [])       # 진짜 scope 를 안 만든다(이슈 #20710)
    (tmp_path / "test_s.py").write_text("def test_bad():\n    assert 1 == 2\ndef test_fine():\n    pass\n", encoding="utf-8")
    got, line = publish._pytest("diff-report", str(tmp_path), ["test_s.py"], {}, str(tmp_path / "w"), 0)
    assert got is False and "재실행도 빨강 · 첫 실패 test_s.py::test_bad" in line and "FAILED test_s.py::test_bad" in capsys.readouterr().out
    assert publish.red_reason([line]) == "pytest diff-report test_s.py::test_bad"


def test_a_session_publish_takes_a_turn_of_this_machine(tmp_path, monkeypatch):
    """세션이 부른 발행의 전체 시험도 무거운 시험 줄에 선다(이슈 #2669) — 줄 밖에서 돌아 머지 게이트와 네 번 겹쳤다. 차례를 이미 받은 자리와 시험
    안, 사람의 터미널, git 저장소의 뿌리가 아닌 자리는 그대로 돈다."""
    publish = _load_publish()
    wd = tmp_path / "wd"
    (wd / ".git").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    me = {"CLAUDECODE": "1"}
    got = publish.line_argv(["--dry-run", "--repo-dir", "clone", "--site=s.toml", "--ref", "main"], me, str(wd))
    assert got[1:] == [f"{wd}/bin/pc-run", "publish", "--only-here", "--label", "발행 시험 main", "--", "--dry-run", "--repo-dir", f"{tmp_path}/clone",
                       f"--site={tmp_path}/s.toml", "--ref", "main"]
    for env in ({}, *({**me, k: "1"} for k in ("WATCHDOG_LINE_TURN", "WATCHDOG_PCRUN_INSIDE", "WATCHDOG_GATE_RUN", "PYTEST_CURRENT_TEST"))):
        assert publish.line_argv(["--dry-run"], env, str(wd)) is None, env
    assert publish.line_argv(["--dry-run"], me, str(tmp_path)) is None
