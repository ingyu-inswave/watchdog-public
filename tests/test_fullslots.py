"""게이트 밖 전체 시험을 줄로 보내는 막이(`fullslots`, 루트 conftest 의 wrapper 훅) 그물."""
import fcntl
import importlib.machinery
import importlib.util
import os
import re
import subprocess
import sys
import textwrap
import types

import pytest

import fullslots

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_GUARD_ENVS = (fullslots.GATE_ENV, fullslots.OUTER_ENV, fullslots.WAIT_ENV,
               fullslots.WORKERS_ENV, "PYTEST_XDIST_WORKER", "PYTEST_XDIST_WORKER_COUNT",
               "WATCHDOG_PCRUN_INSIDE", "WATCHDOG_LINE_TURN")


def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in _GUARD_ENVS}
    env.update(extra)
    return env


def _config(args, cwd, **opts):
    option = types.SimpleNamespace(collectonly=False, keyword="", markexpr="", lf=False, maxprocesses=None)
    for k, v in opts.items():
        setattr(option, k, v)
    return types.SimpleNamespace(args=args, option=option,
                                 invocation_params=types.SimpleNamespace(dir=cwd))


@pytest.fixture
def held_reset(monkeypatch):
    monkeypatch.setattr(fullslots, "_held", None)


@pytest.mark.parametrize("args, cwd, full", [
    (["tests"], ROOT, True),
    (["tests/"], ROOT, True),
    (["."], ROOT, True),
    ([], ROOT, True),                                          # 인자 없음 — 부른 자리(루트)를 모은다
    ([], os.path.join(ROOT, "tests"), True),
    (["tests/", "plugins/"], ROOT, True),
    ([os.path.basename(ROOT)], os.path.dirname(ROOT), True),   # 관제소 디렉터리를 바깥에서 통째로
    (["tests/test_fullslots.py"], ROOT, False),
    (["tests/test_fullslots.py::test_x"], ROOT, False),
    (["tests/test_fullslots.py", "tests/test_tracker.py"], ROOT, False),
    (["plugins"], ROOT, False),                                # 플러그인 시험만 — 관제소 tests/ 가 아니다
    (["tests/plugin_hooks"], ROOT, False),
], ids=["tests", "tests-slash", "dot", "no-args", "no-args-in-tests", "tests-and-plugins", "root-from-outside",
        "one-file", "one-test", "two-files", "plugins", "plugin-hooks"])      # 체크아웃 경로가 든 이름은 다른 워크트리에서 못 잰다
def test_full_run_is_any_path_containing_the_tests_dir(args, cwd, full):
    assert fullslots.is_full_run(args, cwd, ROOT) is full


def test_exemptions_by_env():
    assert fullslots.exempt_reason({}) is None
    assert fullslots.exempt_reason({fullslots.GATE_ENV: "1"}) == "게이트"
    assert fullslots.exempt_reason({"PYTEST_XDIST_WORKER": "gw0"}) == "xdist 워커"
    assert fullslots.exempt_reason({fullslots.OUTER_ENV: "1"}) == "pytest 안의 pytest"


@pytest.mark.parametrize("opts", [{"collectonly": True}, {"keyword": "foo"}, {"markexpr": "slow"}, {"lf": True}])
def test_narrowed_runs_pass(opts, tmp_path, held_reset):
    assert fullslots.guard(_config(["tests"], ROOT, **opts), ROOT, env=_line(tmp_path)) is None and fullslots._held is None


def test_targeted_run_takes_no_lock_but_marks_nested_runs(tmp_path, held_reset):
    env = _line(tmp_path)
    cfg = _config(["tests/test_tracker.py"], ROOT)
    assert fullslots.guard(cfg, ROOT, env=env) is None
    assert cfg.option.maxprocesses is None
    assert env[fullslots.OUTER_ENV] == "1"                      # 이 판이 띄우는 pytest 는 면제
    assert not (tmp_path / "pcrun").exists()


@pytest.mark.parametrize("given, cap, want", [(None, 6, 6), (3, 6, 3), (10, 6, 6)])
def test_cap_workers_only_lowers(given, cap, want):
    opt = types.SimpleNamespace(maxprocesses=given)
    fullslots.cap_workers(opt, cap)
    assert opt.maxprocesses == want


def test_cap_workers_without_xdist_is_a_noop():
    opt = types.SimpleNamespace()
    fullslots.cap_workers(opt, 6)
    assert not hasattr(opt, "maxprocesses")


def test_bad_env_numbers_fall_back_to_defaults():
    assert fullslots._int_env({"X": "abc"}, "X", 2) == 2
    assert fullslots._int_env({"X": "0"}, "X", 2) == 2
    assert fullslots._int_env({"X": "3"}, "X", 2) == 3


def test_wrapper_runs_before_xdist_so_the_worker_cap_holds(tmp_path):
    """wrapper 훅이 xdist 의 tryfirst `pytest_cmdline_main`(워커 목록을 만든다)보다 먼저 돈다 — `-n 5` 에 상한 2 면
    워커는 2개다. 루트 conftest 와 같은 훅을 단 작은 트리로 잰다."""
    pytest.importorskip("xdist")
    tree = tmp_path / "tree"
    (tree / "tests").mkdir(parents=True)
    (tree / "pytest.ini").write_text("[pytest]\n")
    (tree / "conftest.py").write_text(textwrap.dedent("""
        import os, pytest
        @pytest.hookimpl(wrapper=True)
        def pytest_cmdline_main(config):
            import fullslots
            fullslots.check(config, os.path.dirname(os.path.abspath(__file__)))
            return (yield)
    """))
    out = tmp_path / "seen"
    out.mkdir()
    (tree / "tests" / "test_w.py").write_text(textwrap.dedent(f"""
        import os
        def test_w():
            open(os.path.join({str(out)!r}, os.environ["PYTEST_XDIST_WORKER"]), "w").write(
                os.environ["PYTEST_XDIST_WORKER_COUNT"])
    """))
    env = _clean_env(**{fullslots.WORKERS_ENV: "2", fullslots.WAIT_ENV: "1", "PYTHONPATH": ROOT}, **_line(tmp_path))
    p = subprocess.run([sys.executable, "-m", "pytest", "tests/", "-q", "-p", "no:cacheprovider", "-n", "5"],
                       cwd=tree, capture_output=True, text=True, timeout=120, env=env)
    assert p.returncode == 0, p.stdout + p.stderr
    seen = [open(out / f).read() for f in os.listdir(out)]
    assert seen and set(seen) == {"2"}


# ── 무거운 시험 한 줄(이슈 #20701) ──

PCRUN_SLOTS = "WATCHDOG_PCRUN_SLOTS"


def _line(tmp_path, **extra):
    """잠금 자리가 임시 자리인 env."""
    return {PCRUN_SLOTS: str(tmp_path / "pcrun"), **extra}


def _heavy_free(tmp_path, mode):
    with open(tmp_path / "pcrun" / "heavy.lock", "a+") as f:
        try:
            fcntl.flock(f, mode | fcntl.LOCK_NB)
        except OSError:
            return False
    return True


def test_a_bare_full_run_is_refused_and_told_where_to_go(tmp_path, held_reset):
    env = _line(tmp_path)
    cfg = _config(["tests"], ROOT)
    msg = fullslots.guard(cfg, ROOT, env=env)
    assert msg.startswith("[전체 시험 자리 없음]")
    assert "bin/pc-run claude-test" in msg and fullslots.WAIT_ENV in msg and "바꾼 곳" in msg
    assert cfg.option.maxprocesses is None
    assert not (tmp_path / "pcrun").exists()                    # 잠금은 안 본다


def test_waiting_takes_the_heavy_lock_alone(tmp_path, held_reset, monkeypatch):
    env = _line(tmp_path, **{fullslots.WAIT_ENV: "1"})
    other = fullslots._try_heavy(fullslots.heavy_path(env))     # 자리가 아직 없으면 만든다
    lines, sleeps = [], []

    def fake_sleep(s):
        sleeps.append(s)
        other.close()
    monkeypatch.setattr(fullslots.time, "sleep", fake_sleep)
    cfg = _config(["tests"], ROOT)
    assert fullslots.guard(cfg, ROOT, env=env, out=lines.append) is None
    assert sleeps == [fullslots.WAIT_POLL_SEC]
    assert lines and lines[0].startswith("[전체 시험 자리 대기]")
    assert cfg.option.maxprocesses == fullslots.WORKERS
    assert not _heavy_free(tmp_path, fcntl.LOCK_SH)             # 혼자 쥔 채 돈다
    fullslots._held.close()
    assert _heavy_free(tmp_path, fcntl.LOCK_EX)


@pytest.mark.parametrize("mark", ["WATCHDOG_PCRUN_INSIDE", "WATCHDOG_LINE_TURN"])
def test_inside_pcrun_passes(tmp_path, held_reset, mark):
    """`pc-run` 이 돌리는 실행과 차례를 받고 도는 발행은 이미 `heavy.lock` 을 쥔 쪽 아래다 — 그대로 지나고 워커 상한만 건다."""
    env, cfg = _line(tmp_path, **{mark: "1"}), _config(["tests"], ROOT)
    held = fullslots._try_heavy(fullslots.heavy_path(env))
    try:
        assert fullslots.guard(cfg, ROOT, env=env) is None
        assert fullslots._held is None and cfg.option.maxprocesses == fullslots.WORKERS
    finally:
        held.close()


@pytest.mark.parametrize("override", [True, False], ids=["override", "home"])
def test_the_lock_is_the_one_pcrun_uses(tmp_path, override):
    env = _clean_env()
    env.pop(PCRUN_SLOTS, None)
    env.update({PCRUN_SLOTS: str(tmp_path / "s")} if override else {"WATCHDOG_HOME": str(tmp_path / "home")})
    code = ("import os, fullslots, pcrun\n"
            "print(pcrun.heavy_path()); print(fullslots.heavy_path(os.environ))")
    p = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60, env=env)
    assert p.returncode == 0, p.stderr
    a, b = p.stdout.split()
    assert a == b and a.startswith(str(tmp_path))


def test_real_conftest_refuses_a_full_run_before_collecting(tmp_path):
    """실제 루트 conftest 배선 — 수집 전에 rc=4 로 끝나고 안내가 stdout 마지막 쪽에 있다(`| tail -3` 으로 보는 세션)."""
    p = subprocess.run([sys.executable, "-m", "pytest", "tests/", "-q", "-p", "no:cacheprovider"],
                       cwd=ROOT, capture_output=True, text=True, timeout=120, env=_clean_env(**_line(tmp_path)))
    assert p.returncode == 4, p.stdout + p.stderr
    assert "bin/pc-run claude-test" in p.stdout
    assert fullslots.WAIT_ENV in "\n".join(p.stdout.strip().splitlines()[-3:])
    assert "passed" not in p.stdout and "collected" not in p.stdout


def test_publish_pytest_runs_with_its_turn(tmp_path, monkeypatch):
    """발행은 차례를 받은 `main-check` 가 `heavy.lock` 을 혼자 쥔 채 부른다 — 발행본의 전체 시험이 줄에 막히면 발행이 빨강이 된다."""
    monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
    loader = importlib.machinery.SourceFileLoader("publish_for_fullslots", os.path.join(ROOT, "bin", "publish"))
    pub = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(pub)
    seen = []

    def fake_run(argv, **kw):
        seen.append(kw["env"])
        return types.SimpleNamespace(returncode=0, stdout="1 passed in 0.1s", stderr="")
    monkeypatch.setattr(pub.subprocess, "run", fake_run)
    ok, line = pub._pytest("core", str(tmp_path), ["tests/"], {}, str(tmp_path / "w"), 0)
    assert ok, line
    assert seen[0][fullslots.TURN_ENV] == "1"


def test_the_turn_mark_of_a_publish_does_not_reach_the_tests():
    """발행 도구는 표지를 걸고 pytest 를 띄운다. 그 밑의 시험은 표지를 못 본다 — 보면 발행본에서만 진다(이슈 #20723)."""
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-n", "1",
                        "tests/test_maincheck.py::test_green_in_the_line_leaves_publishing_for_its_own_turn"],
                       cwd=ROOT, env={**os.environ, fullslots.TURN_ENV: "1"}, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0 and "1 passed" in p.stdout, p.stdout[-1500:]


# ── 세션의 시험은 게이트보다 뒤에 선다(이슈 #20816) ──────────────────

SESSION_CG = "/user.slice/user-1000.slice/session-7.scope"
MANAGER_CG = "/user.slice/user-1000.slice/user" + "@1000.service"     # 붙여 쓰면 리터럴 그물이 메일 주소로 읽는다


def _moves(env, cg=SESSION_CG, rc=0):
    ran = []
    return fullslots.step_aside(env, run=lambda argv: (ran.append(argv), rc)[1], cgroup=cg), ran


def test_a_session_run_moves_itself_to_the_low_slice():
    moved, (weight, start) = _moves({"CLAUDECODE": "1"})      # 가중치가 먼저다 — 빈 칸은 100 이라 게이트를 앞선다
    assert moved and start[0] == "busctl" and str(os.getpid()) in start and fullslots.LOW_SLICE in start
    assert weight[-2:] == [fullslots.LOW_SLICE, f"CPUWeight={fullslots.LOW_WEIGHT}"]


@pytest.mark.parametrize("env, cg", [
    ({}, SESSION_CG),
    ({"CLAUDECODE": "1", fullslots.LOW_ENV: "0"}, SESSION_CG),
    ({"CLAUDECODE": "1", fullslots.GATE_ENV: "1"}, SESSION_CG),
    ({"CLAUDECODE": "1", fullslots.OUTER_ENV: "1"}, SESSION_CG),
    ({"CLAUDECODE": "1", "PYTEST_XDIST_WORKER": "gw0"}, SESSION_CG),
    ({"CLAUDECODE": "1"}, MANAGER_CG + "/esqgate.slice/run-r1.scope"),
    ({"CLAUDECODE": "1"}, MANAGER_CG + "/wdlow.slice/wdlow-i7.scope"),
    ({"CLAUDECODE": "1"}, ""),
], ids=["person", "turned-off", "gate", "nested", "worker", "gate-slice", "lowered-issue", "unknown"])
def test_everything_else_stays_where_it_is(env, cg):
    assert _moves(env, cg) == (False, [])


def test_a_machine_that_cannot_move_runs_in_place():
    assert _moves({"CLAUDECODE": "1"}, rc=1)[0] is False

    def missing(argv):
        raise FileNotFoundError(argv[0])
    assert fullslots.step_aside({"CLAUDECODE": "1"}, run=missing, cgroup=SESSION_CG) is False


def test_the_low_slice_stands_behind_the_gate():
    import claude_run
    import inspect
    gate = int(re.search(r"CPUWeight=(\d+)", inspect.getsource(claude_run.low_prio_prefix)).group(1))
    assert 0 < fullslots.LOW_WEIGHT < gate
