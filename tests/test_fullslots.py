"""게이트 밖 전체 시험의 자리 제한(`fullslots`, 루트 conftest 의 wrapper 훅) 그물."""
import os
import subprocess
import sys
import textwrap
import types

import pytest

import fullslots

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_GUARD_ENVS = (fullslots.GATE_ENV, fullslots.OUTER_ENV, fullslots.WAIT_ENV, fullslots.SLOTS_ENV,
               fullslots.WORKERS_ENV, fullslots.DIR_ENV, "PYTEST_XDIST_WORKER", "PYTEST_XDIST_WORKER_COUNT")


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
def test_narrowed_runs_take_no_slot(opts, tmp_path, held_reset):
    env = {fullslots.DIR_ENV: str(tmp_path), fullslots.SLOTS_ENV: "1"}
    held = fullslots.try_acquire(str(tmp_path), 1, "other")
    try:
        assert fullslots.guard(_config(["tests"], ROOT, **opts), ROOT, env=env) is None
    finally:
        held.close()


def test_slots_fill_up_and_free_when_the_holder_closes(tmp_path):
    a = fullslots.try_acquire(str(tmp_path), 2, "/x/wt-a")
    b = fullslots.try_acquire(str(tmp_path), 2, "/x/wt-b")
    assert a and b
    assert fullslots.try_acquire(str(tmp_path), 2, "/x/wt-c") is None
    holders = fullslots._holders(str(tmp_path), 2)
    assert [h.split(" · ")[1] for h in holders] == ["wt-a", "wt-b"]
    assert all(h.startswith(f"pid {os.getpid()} ") for h in holders)
    a.close()                                                   # 쥔 프로세스가 죽은 것과 같다 — 잠금이 풀린다
    c = fullslots.try_acquire(str(tmp_path), 2, "/x/wt-c")
    assert c is not None
    b.close(), c.close()


def test_full_run_with_no_free_slot_is_refused_with_holders_and_way_out(tmp_path, held_reset):
    held = fullslots.try_acquire(str(tmp_path), 1, "/x/i2342-talk")
    env = {fullslots.DIR_ENV: str(tmp_path), fullslots.SLOTS_ENV: "1"}
    try:
        msg = fullslots.guard(_config(["tests/"], ROOT), ROOT, env=env)
    finally:
        held.close()
    assert msg.startswith("[전체 시험 자리 없음]")
    assert "i2342-talk" in msg and "1벌" in msg
    assert "바꾼 곳의 시험 파일만" in msg and fullslots.WAIT_ENV in msg
    assert env[fullslots.OUTER_ENV] == "1"


def test_full_run_with_a_free_slot_holds_it_and_caps_workers(tmp_path, held_reset):
    env = {fullslots.DIR_ENV: str(tmp_path)}
    cfg = _config(["tests"], ROOT, maxprocesses=None)
    assert fullslots.guard(cfg, ROOT, env=env) is None
    assert cfg.option.maxprocesses == fullslots.WORKERS
    assert fullslots._held is not None
    assert fullslots.try_acquire(str(tmp_path), 1, "other") is None   # slot0 을 쥐고 있다
    fullslots._held.close()


def test_targeted_run_takes_no_slot_but_marks_nested_runs(tmp_path, held_reset):
    d = tmp_path / "slots"
    env = {fullslots.DIR_ENV: str(d)}
    cfg = _config(["tests/test_tracker.py"], ROOT)
    assert fullslots.guard(cfg, ROOT, env=env) is None
    assert cfg.option.maxprocesses is None
    assert env[fullslots.OUTER_ENV] == "1"                      # 이 판이 띄우는 pytest 는 면제
    assert not d.exists()


def test_wait_mode_waits_for_a_slot(tmp_path, held_reset, monkeypatch):
    held = fullslots.try_acquire(str(tmp_path), 1, "/x/busy")
    lines, sleeps = [], []

    def fake_sleep(s):
        sleeps.append(s)
        held.close()                                            # 기다리는 동안 앞 판이 끝났다
    monkeypatch.setattr(fullslots.time, "sleep", fake_sleep)
    env = {fullslots.DIR_ENV: str(tmp_path), fullslots.SLOTS_ENV: "1", fullslots.WAIT_ENV: "1"}
    assert fullslots.guard(_config(["tests"], ROOT), ROOT, env=env, out=lines.append) is None
    assert sleeps == [fullslots.WAIT_POLL_SEC]
    assert lines and lines[0].startswith("[전체 시험 자리 대기]")
    fullslots._held.close()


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


def test_real_conftest_refuses_a_full_run_before_collecting(tmp_path):
    """실제 루트 conftest 배선 — 자리를 다 채워 두고 `pytest tests/` 를 띄우면 수집 전에 rc=4 로 끝나고
    안내가 stdout 마지막 쪽에 있다(`| tail -3` 으로 보는 세션)."""
    held = fullslots.try_acquire(str(tmp_path), 1, "/x/holder-wt")
    try:
        p = subprocess.run([sys.executable, "-m", "pytest", "tests/", "-q", "-p", "no:cacheprovider"],
                           cwd=ROOT, capture_output=True, text=True, timeout=120,
                           env=_clean_env(**{fullslots.DIR_ENV: str(tmp_path), fullslots.SLOTS_ENV: "1"}))
    finally:
        held.close()
    assert p.returncode == 4, p.stdout + p.stderr
    tail = "\n".join(p.stdout.strip().splitlines()[-3:])
    assert "[전체 시험 자리 없음]" in p.stdout and "holder-wt" in p.stdout
    assert fullslots.WAIT_ENV in tail
    assert "passed" not in p.stdout and "collected" not in p.stdout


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
    env = _clean_env(**{fullslots.DIR_ENV: str(tmp_path / "slots"), fullslots.WORKERS_ENV: "2",
                        "PYTHONPATH": ROOT})
    p = subprocess.run([sys.executable, "-m", "pytest", "tests/", "-q", "-p", "no:cacheprovider", "-n", "5"],
                       cwd=tree, capture_output=True, text=True, timeout=120, env=env)
    assert p.returncode == 0, p.stdout + p.stderr
    seen = [open(out / f).read() for f in os.listdir(out)]
    assert seen and set(seen) == {"2"}
