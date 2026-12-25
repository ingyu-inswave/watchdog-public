"""시험 속 진짜 systemd 유닛 막이(이슈 #20710, `tests/unitguard.py`) — 진짜 유닛은 하나도 띄우지 않고 잰다.

막이가 시험을 지게 하는 것은 자식 pytest 로 잰다. 그 시험은 tmp 에 두고 루트 conftest 를 파일로 싣는다(개인 묶음의 conftest 와 같은 꼴)."""
import os
import shutil
import subprocess
import sys
import textwrap

import pytest

import unitguard
import wdhome

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
needs_systemd_run = pytest.mark.skipif(not unitguard._real, reason="systemd-run 이 없는 기계 — 막을 것이 없다")


@pytest.fixture
def real_is_fake(tmp_path):
    """이 기계의 「진짜 systemd-run」을 불린 것만 적는 파일로 바꾼다 — 막이가 새도 진짜 유닛은 안 뜬다."""
    b = tmp_path / "realbin"
    b.mkdir()
    log = tmp_path / "real-calls"
    (b / unitguard.NAME).write_text(f'#!/bin/sh\necho "$@" >> "{log}"\n', encoding="utf-8")
    (b / unitguard.NAME).chmod(0o755)
    return b, log


def _pytest(tmp_path, real_is_fake, body):
    """`body` 를 루트 conftest 아래에서 자식 pytest 로 돌린다 → (종료 코드, 출력, 진짜 systemd-run 이 받은 줄들)."""
    b, log = real_is_fake
    d = tmp_path / "suite"
    d.mkdir()
    (d / "conftest.py").write_text(
        "import importlib.util as u\n"
        f"s = u.spec_from_file_location('watchdog_root_conftest', {os.path.join(WD, 'conftest.py')!r})\n"
        "m = u.module_from_spec(s); s.loader.exec_module(m)\n"
        "globals().update({k: v for k, v in vars(m).items() if not k.startswith('__')})\n", encoding="utf-8")
    (d / "test_x.py").write_text(textwrap.dedent(body), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["PATH"] = f"{b}{os.pathsep}{env['PATH']}"
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--color=no", f"--rootdir={d}",
                        f"--basetemp={tmp_path / 'bt'}", str(d / "test_x.py")],
                       cwd=d, env=env, capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr, log.read_text().splitlines() if log.exists() else []


RUN_DUE = '''
    import batch, claude_run, tracker, usagescan
    def test_fires(monkeypatch):
        monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: True)
        monkeypatch.setattr(batch, "CATALOG", {"usage-scan": batch.CATALOG["usage-scan"]})
        conn = tracker.connect()
        batch.ensure_catalog_jobs(conn, "2026-12-20T00:55")
        conn.commit(); conn.close()
        batch.run_due("2026-12-20T01:51")          # 발사 실패는 배치가 접는다 — 시험 몸만 보면 초록이다
'''


def test_run_due_in_a_test_fails_and_names_the_caller(tmp_path, real_is_fake):
    rc, out, real = _pytest(tmp_path, real_is_fake, RUN_DUE)
    assert rc == 1 and "1 failed" in out and not real, out[-3000:]
    assert "usagescan.py" in out and "run_batch" in out and "test_x.py::test_fires" in out
    assert "--unit=watchdog-usage-scan" in out and "real_systemd" in out


def test_a_child_process_is_caught_too(tmp_path, real_is_fake):
    """셸·자식 파이썬·감싼 명령에서 부른 것도 PATH 겹이 받는다. 부른 쪽이 실패를 무시해도 진다."""
    rc, out, real = _pytest(tmp_path, real_is_fake, '''
        import os, subprocess, sys
        def test_shell():
            subprocess.run("systemd-run --user true", shell=True)
        def test_python():
            code = "import subprocess; subprocess.run(['systemd-run', '--user', '--unit=zz', 'true'])"
            subprocess.run([sys.executable, "-c", code], env=dict(os.environ))
        def test_wrapped():
            subprocess.run(["nice", "systemd-run", "--user", "--scope", "true"])
    ''')
    assert rc == 1 and "3 failed" in out and not real, out[-3000:]
    assert "자식 프로세스:" in out and "--unit=zz" in out


def test_module_fixture_and_quiet_neighbours(tmp_path, real_is_fake):
    """모듈 범위 고정물이 띄운 것은 그 고정물을 쓴 시험에서 지고, 이웃 시험은 그대로 초록이다."""
    rc, out, real = _pytest(tmp_path, real_is_fake, '''
        import subprocess, pytest
        def test_before():
            pass
        @pytest.fixture(scope="module")
        def up():
            try:
                subprocess.run(["systemd-run", "--user", "true"])
            except Exception:
                pass
        def test_uses(up):
            pass
        def test_after():
            pass
    ''')
    assert rc == 1 and "2 passed, 1 error" in out and not real, out[-3000:]


def test_marker_opens_it_and_needs_a_reason(tmp_path, real_is_fake):
    rc, out, real = _pytest(tmp_path, real_is_fake, '''
        import subprocess, pytest
        @pytest.mark.real_systemd("여는 표식을 잰다")
        def test_open():
            subprocess.run(["systemd-run", "--user", "direct"], check=True)
            subprocess.run("systemd-run --user shell", shell=True, check=True)
        def test_closed_again():
            subprocess.run("systemd-run --user leaked", shell=True)
        @pytest.mark.real_systemd()
        def test_no_reason():
            pass
    ''')
    assert "1 passed" in out and "1 failed" in out and "1 error" in out and "까닭" in out, out[-3000:]
    assert rc == 1 and real == ["--user direct", "--user shell"]


def test_a_stub_in_the_test_is_left_alone(tmp_path, monkeypatch):
    """시험이 PATH 앞에 둔 대역 `systemd-run` 은 그대로 돈다."""
    b = tmp_path / "stub"
    b.mkdir()
    (b / unitguard.NAME).write_text("#!/bin/sh\necho stub\n", encoding="utf-8")
    (b / unitguard.NAME).chmod(0o755)
    monkeypatch.setenv("PATH", f"{b}{os.pathsep}{os.environ['PATH']}")
    assert subprocess.run([unitguard.NAME, "--user"], capture_output=True, text=True).stdout == "stub\n"
    assert subprocess.run(f"{unitguard.NAME} --user", shell=True, capture_output=True, text=True).stdout == "stub\n"


@needs_systemd_run
def test_absolute_path_is_the_real_one():
    with pytest.raises(wdhome.LiveStateInTest, match="부른 자리: tests/test_unitguard.py"):
        subprocess.run([unitguard._real, "--user", "true"])
    assert len(unitguard.take()) == 1           # 일부러 부른 기록을 거둔다 — 안 거두면 이 시험이 진다


@needs_systemd_run
def test_path_layer_does_not_pile_up():
    """자식 pytest 는 물려받은 겹을 걷고 제 것을 세운다. `systemd-run` 이 PATH 에 있다는 판별(`systemd_user_ok`)은 그대로다."""
    code = "import conftest, os, shutil; print(os.environ['PATH'].count('watchdog-test-unitguard-'), shutil.which('systemd-run'))"
    p = subprocess.run([sys.executable, "-c", code], cwd=WD, capture_output=True, text=True, timeout=120)
    n, at = p.stdout.split()
    assert n == "1" and at != shutil.which("systemd-run") and "unitguard" in at
