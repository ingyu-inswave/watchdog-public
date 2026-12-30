"""받아쓰기 제공자(`sttdoor`, 이슈 #20346). venv 파이썬은 가짜 셸 스크립트이고 whisper 는 올리지 않는다.
venv 자리(`recdoor.VENV_DIR`)는 `isolate.py` 가 tmp 로 덮는다."""
import importlib.util
import os
import shlex
import signal
import subprocess
import sys
import time

import pytest

import plugin_registry
import recdoor
import sttdoor

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_DIR = "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo"


@pytest.fixture
def cache(monkeypatch, tmp_path):
    """허브 캐시 자리를 정하는 환경변수를 비우고 HOME 을 tmp 로 돌린다. 돌려주는 값이 tmp 뿌리다."""
    for key in ("HF_HOME", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "XDG_CACHE_HOME"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return tmp_path


def fake_python(body):
    """venv 파이썬 자리에 셸 스크립트를 깐다. faster-whisper 폴더까지 두어 `tool_ok` 가 참이 된다."""
    venv = recdoor.VENV_DIR
    os.makedirs(os.path.join(venv, "bin"), exist_ok=True)
    os.makedirs(os.path.join(venv, "lib", "python3.12", "site-packages", "faster_whisper"), exist_ok=True)
    py = os.path.join(venv, "bin", "python")
    with open(py, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(py, 0o755)


def emit(text):
    return "printf '%s\\n' " + shlex.quote(text)


def alive(pid):
    """좀비(거둬지기만 남은 것)는 죽은 것으로 본다."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            return f.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except (FileNotFoundError, ProcessLookupError):
        return False


# ── 자리 등록 ────────────────────────────────────────────────────────────────


def test_stt_slot_requires_both_methods():
    assert plugin_registry.PROVIDER_SLOTS["stt"] == ("available", "transcribe")
    reg = plugin_registry.Reg("meetings")
    with pytest.raises(ValueError, match="transcribe"):
        reg.provider("stt", type("Half", (), {"available": staticmethod(lambda: True)}))
    reg.provider("stt", sttdoor.Door)


def test_meetings_plugin_registers_stt():
    # `import plugin` 은 함께 도는 시험에 따라 다른 플러그인의 것을 집는다
    spec = importlib.util.spec_from_file_location("wdplugin_meetings_stt", os.path.join(PLUGIN_DIR, "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    reg = plugin_registry.Reg("meetings")
    plugin.register(reg)
    assert reg.providers["stt"] is sttdoor.Door


def test_console_side_import_does_not_load_the_engine():
    code = "import sys, sttdoor; print('faster_whisper' in sys.modules)"
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([PLUGIN_DIR] + sys.path))
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "False", out.stderr


# ── available ────────────────────────────────────────────────────────────────


def test_unavailable_without_the_tool_even_with_the_model(cache):
    os.makedirs(cache / "home" / ".cache" / "huggingface" / "hub" / MODEL_DIR)
    assert sttdoor.Door.available() is False


def test_unavailable_without_the_model(cache):
    fake_python("exit 0")
    os.makedirs(cache / "home" / ".cache" / "huggingface" / "hub" / "models--x--faster-whisper-small")
    assert sttdoor.Door.available() is False


def test_unavailable_while_installing(cache):
    fake_python("exit 0")
    os.makedirs(cache / "home" / ".cache" / "huggingface" / "hub" / MODEL_DIR)
    open(os.path.join(recdoor.VENV_DIR, ".installing"), "w").close()
    assert sttdoor.Door.available() is False


@pytest.mark.parametrize("env, hub", [
    ({}, "home/.cache/huggingface/hub"),
    ({"XDG_CACHE_HOME": "xdg"}, "xdg/huggingface/hub"),
    ({"HF_HOME": "hfhome", "XDG_CACHE_HOME": "xdg"}, "hfhome/hub"),
    ({"HF_HUB_CACHE": "hubcache", "HF_HOME": "hfhome"}, "hubcache"),
    ({"HUGGINGFACE_HUB_CACHE": "oldcache", "HF_HOME": "hfhome"}, "oldcache"),
])
def test_available_follows_the_hub_cache_env(cache, monkeypatch, env, hub):
    fake_python("exit 0")
    for key, rel in env.items():
        monkeypatch.setenv(key, str(cache / rel))
    assert sttdoor.Door.available() is False
    os.makedirs(cache / hub / MODEL_DIR)
    assert sttdoor.Door.available() is True


# ── transcribe ───────────────────────────────────────────────────────────────


def test_returns_text_and_passes_the_path_as_one_argument(cache, tmp_path):
    seen = tmp_path / "seen"
    seen.mkdir()
    q = shlex.quote(str(seen))
    fake_python(f"printf '%s\\n' \"$@\" > {q}/args\n"
                f"echo \"$HF_HUB_OFFLINE $OMP_WAIT_POLICY\" > {q}/offline\n"
                f"pwd > {q}/cwd\n"
                f"nice > {q}/nice\n" + emit('{"text": "\\uc548\\ub155 하세요"}'))
    path = str(tmp_path / "a b; $(touch pwned).webm")
    assert sttdoor.Door.transcribe(path, 60) == "안녕 하세요"
    assert (seen / "args").read_text().splitlines() == ["-m", "spk.stt_once", path]
    assert (seen / "offline").read_text().strip() == "1 PASSIVE"
    assert (seen / "cwd").read_text().strip() == PLUGIN_DIR
    assert int((seen / "nice").read_text()) == min(os.nice(0) + 10, 19)


def test_silence_is_empty_text(cache):
    fake_python(emit('{"text": ""}'))
    assert sttdoor.Door.transcribe("/x.webm", 60) == ""


def test_result_is_the_last_stdout_line(cache):
    fake_python(emit("downloading...") + "\n" + emit('{"text": "끝"}'))
    assert sttdoor.Door.transcribe("/x.webm", 60) == "끝"


def test_nonzero_exit_says_the_last_stderr_line(cache):
    fake_python("echo 'Traceback (most recent call last):' >&2\n"
                "echo 'ValueError: 소리를 못 열었다' >&2\n"
                "echo >&2\nexit 1")
    with pytest.raises(RuntimeError) as e:
        sttdoor.Door.transcribe("/x.webm", 60)
    assert "ValueError: 소리를 못 열었다" in str(e.value)
    assert "Traceback" not in str(e.value) and "\n" not in str(e.value)


def test_huge_stderr_stays_short_in_the_message(cache):
    fake_python("head -c 3000000 /dev/zero | tr '\\0' 'x' >&2\nexit 5")
    with pytest.raises(RuntimeError) as e:
        sttdoor.Door.transcribe("/x.webm", 60)
    assert len(str(e.value)) < 300 and "종료 코드 5" in str(e.value)


def test_nonzero_exit_without_stderr(cache):
    fake_python("exit 7")
    with pytest.raises(RuntimeError, match="종료 코드 7"):
        sttdoor.Door.transcribe("/x.webm", 60)


def test_broken_recording_is_told_in_plain_words(cache):
    fake_python("echo 'InvalidDataError: /secret/path/2.webm' >&2; exit 3")
    with pytest.raises(RuntimeError) as e:
        sttdoor.Door.transcribe("/x.webm", 60)
    assert str(e.value) == "녹음 파일이 깨져 열 수 없다. 다시 녹음한다"


def test_death_by_signal(cache):
    fake_python("kill -9 $$")
    with pytest.raises(RuntimeError, match="신호 9"):
        sttdoor.Door.transcribe("/x.webm", 60)


@pytest.mark.parametrize("out", ["", "not json", '{"other": 1}', '{"text": 3}', '["text"]'])
def test_broken_stdout(cache, out):
    fake_python(emit(out))
    with pytest.raises(RuntimeError, match="결과를 읽지 못했다"):
        sttdoor.Door.transcribe("/x.webm", 60)


def test_missing_python_is_a_runtime_error(cache):
    with pytest.raises(RuntimeError) as e:
        sttdoor.Door.transcribe("/x.webm", 60)
    assert "\n" not in str(e.value)


def test_timeout_kills_the_grandchild_too(cache, tmp_path):
    mark = tmp_path / "grandchild.pid"
    fake_python(f"sleep 120 &\necho $! > {shlex.quote(str(mark))}\nwait")
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        sttdoor.Door.transcribe("/x.webm", 5)
    assert time.monotonic() - started < 60
    pid = int(mark.read_text())
    try:
        until = time.monotonic() + 10
        while alive(pid) and time.monotonic() < until:
            time.sleep(0.05)
        assert not alive(pid), "시한이 지나도 손자 프로세스가 살아 있다"
    finally:
        if alive(pid):
            os.kill(pid, signal.SIGKILL)


def test_runs_the_real_entry_point(cache, tmp_path):
    """가짜 `faster_whisper` 만 끼우고 `-m spk.stt_once` 가 그 폴더에서 정말 뜨는지 본다."""
    fakes = tmp_path / "fakes"
    fakes.mkdir()
    (fakes / "faster_whisper.py").write_text(
        "class _Seg:\n"
        "    def __init__(self, t, start, end):\n        self.text, self.start, self.end, self.seek = t, start, end, 0\n"
        "def decode_audio(path):\n    return path.ljust(8 * 16000)\n"      # 8초 소리 — 표본 자리에 경로와 빈칸을 싣는다
        "class WhisperModel:\n"
        "    def __init__(self, *a, **k):\n        pass\n"
        "    def transcribe(self, path, **k):\n        return iter([_Seg(' 하나 ', 0.0, 2.0), _Seg(path, 2.0, 8.0)]), None\n",
        encoding="utf-8")
    fake_python(f"PYTHONPATH=\"$PYTHONPATH\":{shlex.quote(str(fakes))} exec {shlex.quote(sys.executable)} \"$@\"")
    assert sttdoor.Door.transcribe("/x/소리.webm", 60) == "하나 /x/소리.webm"
