"""글로 바꾸는 도구의 설치 명령(`bin/spk-setup`, 이슈 #20594 판 3 Task 5). 바깥 명령(venv·pip·모델 받기·systemctl)은
가짜 실행기로 갈아 끼운다 — 실제로는 아무것도 깔지 않는다. venv 자리는 `isolate.py` 가 tmp 로 돌려 둔 `recdoor.VENV_DIR`."""
import fcntl
import importlib.machinery
import importlib.util
import os
import pwd
import subprocess
import sys

import pytest

import recdoor

_SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "spk-setup")


def _load():
    loader = importlib.machinery.SourceFileLoader("spk_setup", _SCRIPT)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("spk_setup", loader))
    loader.exec_module(mod)
    return mod


class Fake:
    """venv·pip·모델 받기·import 확인 흉내. `fail[단계]` = (rc, 출력) 이나 올릴 예외."""

    def __init__(self):
        self.calls = []             # (단계, argv, env)
        self.fail = {}
        self.systemd_env = None     # None 이면 systemd 사용자 세션이 없다
        self.unit_state = "inactive"
        self.on_unit = lambda: None

    def __call__(self, argv, env=None):
        step = self._step(argv)
        self.calls.append((step, argv, env))
        if step == "userenv":
            return (1, "") if self.systemd_env is None else (0, self.systemd_env)
        if step == "unit":
            self.on_unit()
            return 0, self.unit_state + "\n"
        venv = os.path.dirname(os.path.dirname(argv[0]))
        if step == "venv":
            venv = argv[-1]
            os.makedirs(os.path.join(venv, "bin"), exist_ok=True)
            py = os.path.join(venv, "bin", "python")
            with open(py, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(py, 0o755)
        if step == "probe":
            return (0, "pip") if os.path.isfile(argv[0]) else (127, "")
        if step == "pip":           # 깔다 끊겨도 꾸러미 폴더는 이미 있을 수 있다
            os.makedirs(os.path.join(venv, "lib", "python3.12", "site-packages", "faster_whisper"), exist_ok=True)
        bad = self.fail.get(step)
        if isinstance(bad, BaseException):
            raise bad
        return bad or (0, "")

    @staticmethod
    def _step(argv):
        if argv[0] == "systemctl":
            return "userenv" if "show-environment" in argv else "unit"
        args = [a for a in argv[1:] if a != "-P"]
        if args[:2] == ["-m", "venv"]:
            return "venv"
        if args[:2] == ["-m", "pip"]:
            return "probe" if args[2] == "--version" else "pip"
        return "models" if "load_encoder" in argv[-1] else "check"

    def steps(self):
        return [s for s, _a, _e in self.calls if s not in ("probe", "userenv", "unit")]


@pytest.fixture
def woken(monkeypatch):
    calls = []
    monkeypatch.setattr(recdoor, "wake", lambda: calls.append(1))
    return calls


@pytest.fixture
def setup(monkeypatch, woken):
    mod = _load()
    fake = Fake()
    monkeypatch.setattr(mod, "_run", fake)
    monkeypatch.setattr(mod, "_which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(mod, "_has_module", lambda name: True)
    monkeypatch.setattr(mod, "_free_bytes", lambda path: 100 * 1024 ** 3)
    monkeypatch.setattr(recdoor, "_unit", lambda: "")            # 이 PC 에 깔린 유닛을 보지 않는다
    monkeypatch.setattr(os, "sync", lambda: None)
    mod.fake = fake
    return mod


def _mark():
    return os.path.join(recdoor.VENV_DIR, ".installing")


def test_already_installed_is_noop(setup, woken, capsys):
    assert setup.main([]) == 0
    setup.fake.calls.clear()
    woken.clear()
    assert setup.main([]) == 0
    assert setup.fake.calls == [] and woken == []
    assert "이미 깔려" in capsys.readouterr().out


def test_force_reinstalls_from_scratch(setup):
    assert setup.main([]) == 0
    stale = os.path.join(recdoor.VENV_DIR, "lib", "old")
    os.makedirs(stale)
    setup.fake.calls.clear()
    assert setup.main(["--force"]) == 0
    assert setup.fake.steps() == ["venv", "pip", "models", "check"]
    assert not os.path.exists(stale)


def test_force_failure_says_tool_stays_missing(setup, capsys):
    assert setup.main([]) == 0
    setup.fake.fail["pip"] = (1, "no network")
    assert setup.main(["--force"]) == 1
    assert os.path.exists(_mark()) and not recdoor.tool_ok()
    assert "도구는 없는 것으로" in capsys.readouterr().err


def test_missing_things_are_listed_together(setup, monkeypatch, capsys):
    monkeypatch.setattr(setup, "_which", lambda name: None)
    monkeypatch.setattr(setup, "_has_module", lambda name: name != "ensurepip")
    monkeypatch.setattr(setup, "_free_bytes", lambda path: 2 * 1024 ** 3)
    assert setup.main([]) == 2
    err = capsys.readouterr().err
    assert "sudo apt install ffmpeg python3-venv" in err
    assert "6GB" in err and "2.0GB" in err
    assert setup.fake.calls == [] and not os.path.exists(recdoor.VENV_DIR)


def test_interrupted_install_reads_as_missing_then_resumes(setup, capsys):
    setup.fake.fail["pip"] = KeyboardInterrupt()
    assert setup.main([]) != 0
    assert os.path.exists(_mark()) and not recdoor.tool_ok()     # faster_whisper 폴더가 있어도
    assert "다시 부르면" in capsys.readouterr().err
    setup.fake.fail.clear()
    setup.fake.calls.clear()
    assert setup.main([]) == 0
    assert setup.fake.steps() == ["pip", "models", "check"]      # venv 는 다시 만들지 않는다
    assert recdoor.tool_ok()


def test_venv_without_pip_is_rebuilt(setup):
    os.makedirs(os.path.join(recdoor.VENV_DIR, "bin"))           # venv 를 만들다 끊긴 꼴
    with open(_mark(), "w"):
        pass
    assert setup.main([]) == 0
    assert setup.fake.steps() == ["venv", "pip", "models", "check"]


@pytest.mark.parametrize("step", ["venv", "pip", "models", "check"])
def test_failed_step_keeps_mark(setup, woken, step):
    setup.fake.fail[step] = (1, "boom")
    assert setup.main([]) == 1
    assert os.path.exists(_mark()) and not recdoor.tool_ok() and woken == []


def test_pip_failure_shows_tail_and_rc1(setup, capsys):
    setup.fake.fail["pip"] = (1, "\n".join(f"line-{n:02d}" for n in range(1, 31)))
    assert setup.main([]) == 1
    err = capsys.readouterr().err
    assert "line-30" in err and "line-11" in err and "line-10" not in err


def test_success_removes_mark_and_wakes(setup, woken):
    assert setup.main([]) == 0
    assert not os.path.exists(_mark()) and recdoor.tool_ok() and woken == [1]
    pip = next(a for s, a, _e in setup.fake.calls if s == "pip")
    assert pip[0] == os.path.join(recdoor.VENV_DIR, "bin", "python")
    assert pip[-2:] == ["-r", setup.REQUIREMENTS] and os.path.isfile(setup.REQUIREMENTS)


def test_second_run_while_installing_is_refused(setup, capsys):
    os.makedirs(recdoor.VENV_DIR)
    with open(_mark(), "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert setup.main([]) == 1
    assert setup.fake.calls == [] and "이미 설치 중" in capsys.readouterr().err


def test_models_go_where_the_collector_looks(setup, monkeypatch):
    """수거기는 systemd 가 부른다 — 모델 캐시 자리를 정하는 환경값은 이 셸이 아니라 systemd 사용자 관리자의 것을 쓴다."""
    monkeypatch.setenv("HF_HOME", "/shell/only")
    setup.fake.systemd_env = "PATH=/usr/bin\nXDG_CACHE_HOME=/svc/cache\n"
    assert setup.main([]) == 0
    env = next(e for s, _a, e in setup.fake.calls if s == "models")
    assert "HF_HOME" not in env and env["XDG_CACHE_HOME"] == "/svc/cache"
    assert env["PYTHONPATH"] == setup.MEETINGS_DIR


def test_shell_cache_env_kept_without_systemd(setup, monkeypatch):
    monkeypatch.setenv("HF_HOME", "/shell/only")
    assert setup.main([]) == 0
    assert next(e for s, _a, e in setup.fake.calls if s == "models")["HF_HOME"] == "/shell/only"


def test_named_instance_root_is_used(setup, monkeypatch, tmp_path):
    root = str(tmp_path / "wd-pub")
    monkeypatch.setenv("WATCHDOG_HOME", root)
    monkeypatch.setattr(recdoor, "VENV_DIR", None)
    assert setup.main([]) == 0
    venv = os.path.join(root, "spk-venv")
    assert next(a for s, a, _e in setup.fake.calls if s == "venv")[-1] == venv
    assert next(e for s, _a, e in setup.fake.calls if s == "models")["WATCHDOG_HOME"] == root
    assert recdoor.tool_ok() and os.path.isfile(os.path.join(venv, "bin", "python"))


def _requirements(setup):
    with open(setup.REQUIREMENTS, encoding="utf-8") as f:
        return [line.strip() for line in f]


def test_requirements_carry_pytest_for_the_merge_gate(setup):
    assert "pytest==9.1.1" in _requirements(setup)


def _linked_venv(setup, tmp_path):
    """`spk-venv` 가 다른 벌의 venv 를 가리키는 꼴 — 진짜 자리에 먼저 깔고 바로가기를 건다."""
    assert setup.main([]) == 0
    real = str(tmp_path / "shared-venv")
    os.rename(recdoor.VENV_DIR, real)
    os.symlink(real, recdoor.VENV_DIR)
    setup.fake.calls.clear()
    return real


@pytest.mark.parametrize("broken", [False, True])
def test_symlinked_venv_is_never_deleted(setup, tmp_path, capsys, broken):
    real = _linked_venv(setup, tmp_path)
    if broken:
        os.unlink(os.path.join(real, "bin", "python"))          # pip 이 안 도는 venv
    before = sorted(os.listdir(real))
    assert setup.main([] if broken else ["--force"]) == 1
    assert sorted(os.listdir(real)) == before and os.path.isdir(os.path.join(real, "lib"))
    assert not os.path.exists(os.path.join(real, ".installing"))      # 함께 쓰는 벌의 도구가 없어 보이면 안 된다
    assert setup.fake.steps() == []
    err = capsys.readouterr().err
    assert "바로가기" in err and real in err


def test_symlink_to_empty_dir_installs(setup, tmp_path):
    real = str(tmp_path / "other-disk")
    os.makedirs(real)
    os.symlink(real, recdoor.VENV_DIR)
    assert setup.main([]) == 0 and recdoor.tool_ok()


def test_inner_python_ignores_current_directory(setup):
    assert setup.main([]) == 0
    runs = [a for s, a, _e in setup.fake.calls if s in ("venv", "probe", "pip", "models", "check")]
    assert runs and all(a[1] == "-P" for a in runs)


def test_quoted_systemd_values_are_decoded(setup):
    setup.fake.systemd_env = "XDG_CACHE_HOME=$'/svc/my cache\\'s \\xed\\x95\\x9c\\134'\n"
    assert setup.main([]) == 0
    env = next(e for s, _a, e in setup.fake.calls if s == "models")
    assert env["XDG_CACHE_HOME"] == "/svc/my cache's 한\\"


def test_unreadable_systemd_value_is_unset_and_said(setup, monkeypatch, capsys):
    monkeypatch.setenv("HF_HOME", "/shell/only")
    setup.fake.systemd_env = "HF_HOME=$'/a\\qb'\n"
    assert setup.main([]) == 0
    assert "HF_HOME" not in next(e for s, _a, e in setup.fake.calls if s == "models")
    assert "HF_HOME" in capsys.readouterr().out


def test_disk_is_synced_before_mark_is_removed(setup, monkeypatch):
    seen = []
    monkeypatch.setattr(os, "sync", lambda: seen.append(os.path.exists(_mark())))
    assert setup.main([]) == 0
    assert seen == [True] and not os.path.exists(_mark())


def _me():
    return pwd.getpwuid(os.getuid()).pw_name


def test_permission_error_names_owner(setup, capsys):
    path = os.path.join(recdoor.VENV_DIR, "lib", "x")
    setup.fake.fail["pip"] = (1, f"ERROR: [Errno 13] Permission denied: '{path}'")
    assert setup.main([]) == 1
    err = capsys.readouterr().err
    assert f"주인 {_me()}" in err and "다시 불러도 같습니다" in err
    assert "이어서 끝냅니다" not in err and "네트워크" not in err


def test_permission_error_while_clearing_names_owner(setup, monkeypatch, capsys):
    assert setup.main([]) == 0

    def refuse(path):
        raise PermissionError(13, "Permission denied", "x")

    monkeypatch.setattr(setup.shutil, "rmtree", refuse)
    assert setup.main(["--force"]) == 1
    err = capsys.readouterr().err
    assert f"주인 {_me()}" in err and "다시 불러도 같습니다" in err


@pytest.mark.parametrize("step,net", [("venv", False), ("pip", True), ("models", True), ("check", False)])
def test_download_failures_point_at_network(setup, capsys, step, net):
    setup.fake.fail[step] = (1, "boom")
    assert setup.main([]) == 1
    assert ("네트워크" in capsys.readouterr().err) is net


def test_relative_home_is_a_plain_message(tmp_path):
    # 콘솔 모듈을 싣기 전에 걸러야 해서 따로 띄워 잰다. PATH 를 비워 어느 쪽이든 아무것도 깔지 않는다.
    empty = tmp_path / "cwd"
    empty.mkdir()
    env = dict(os.environ, WATCHDOG_HOME="rel/root", PATH=str(empty), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, _SCRIPT], env=env, cwd=str(empty), capture_output=True, text=True)
    assert p.returncode == 2 and "절대경로" in p.stderr and "Traceback" not in p.stderr
    assert os.listdir(empty) == []


def test_recording_off_is_said_instead_of_promise(setup, monkeypatch, capsys):
    monkeypatch.setattr(recdoor, "can", lambda: {"text": False, "why": "stopped"})
    assert setup.main([]) == 0
    out = capsys.readouterr().out
    assert "「녹음 받기」" in out and "배치 화면" in out and "글이 됩니다" not in out


@pytest.mark.parametrize("interrupted", [False, True])
def test_force_refuses_while_collector_runs(setup, monkeypatch, capsys, interrupted):
    assert setup.main([]) == 0
    if interrupted:
        with open(_mark(), "w"):
            pass
    monkeypatch.setattr(recdoor, "_unit", lambda: "stt-audio-ingest.service")
    setup.fake.unit_state = "activating"
    marked = []
    setup.fake.on_unit = lambda: marked.append(os.path.exists(_mark()))
    setup.fake.calls.clear()
    assert setup.main(["--force"]) == 1
    assert marked == [True]                              # 표식을 둔 뒤에 잰다(그 사이 새로 뜬 수거기는 그냥 끝난다)
    assert setup.fake.steps() == [] and os.path.exists(_mark()) is interrupted
    assert "수거기" in capsys.readouterr().err


def test_force_goes_on_when_collector_is_idle(setup, monkeypatch):
    assert setup.main([]) == 0
    monkeypatch.setattr(recdoor, "_unit", lambda: "stt-audio-ingest.service")
    assert setup.main(["--force"]) == 0
    unit = [a for s, a, _e in setup.fake.calls if s == "unit"]
    assert unit and unit[-1][-1] == "stt-audio-ingest.service"
