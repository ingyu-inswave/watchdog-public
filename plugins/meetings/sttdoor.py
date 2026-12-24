"""받아쓰기 제공자(제공자 자리 `stt`, 이슈 #20346) — 계약은 `plugin_registry.PROVIDER_SLOTS` 의 주석.

whisper 는 콘솔 프로세스에 싣지 않는다. venv(`spk-venv`) 파이썬으로 `spk/stt_once.py` 를 낮은 우선순위의 하위 프로세스로
띄우고 결과 한 줄을 읽는다. 하위 프로세스는 제 프로세스 묶음을 가져, 시한이 지나면 그것이 낳은 것까지 함께 죽인다.
stdout·stderr 는 파이프가 아니라 임시 파일로 받고 끝부분만 읽는다(메모리에 쌓이지 않고, 남은 자손이 파이프를 물고 있어도
기다리지 않는다)."""
import glob
import json
import os
import signal
import subprocess
import tempfile

import recdoor
from spk.stt_once import BAD_AUDIO
from spk.transcribe import MODEL

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
NICE = "10"
OUT_TAIL = 1 << 20      # stdout 에서 읽는 끝부분(바이트) — 결과는 마지막 한 줄이다
ERR_TAIL = 4096         # stderr 에서 읽는 끝부분(바이트)
WHY_MAX = 200           # 사람에게 보이는 까닭에 싣는 stderr 한 줄의 길이


def _hub_cache():
    """모델이 놓이는 허브 캐시 — huggingface_hub 가 환경변수를 보는 차례를 따른다."""
    hub = os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE")
    if not hub:
        home = os.environ.get("HF_HOME") or os.path.join(
            os.environ.get("XDG_CACHE_HOME") or os.path.join("~", ".cache"), "huggingface")
        hub = os.path.join(home, "hub")
    return os.path.expanduser(os.path.expandvars(hub))


def _tail(f, limit):
    f.seek(max(0, f.seek(0, os.SEEK_END) - limit))
    return f.read().decode("utf-8", "replace")


def _last_line(text):
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def _kill_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)     # `start_new_session` 이라 묶음 번호가 곧 pid 다
    except ProcessLookupError:
        pass
    proc.wait()


def _run(argv, env, out, err, timeout):
    try:
        proc = subprocess.Popen(argv, cwd=PLUGIN_DIR, env=env, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=err, start_new_session=True)
    except OSError as e:
        raise RuntimeError(f"띄우지 못했다: {e.strerror or e}") from e
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        raise TimeoutError(f"받아쓰기가 {timeout:g}초 안에 안 끝났다") from None
    except BaseException:
        _kill_group(proc)
        raise


class Door:
    @staticmethod
    def available():
        """도구(`recdoor.tool_ok`)와 모델 폴더가 있나. 파일만 본다."""
        name = f"models--*faster-whisper-{MODEL}"
        return recdoor.tool_ok() and bool(glob.glob(os.path.join(glob.escape(_hub_cache()), name)))

    @staticmethod
    def transcribe(path, timeout):
        """소리 파일 → 글. 말이 없으면 빈 글. 시한이면 `TimeoutError`, 그 밖에 못 하면 `RuntimeError` — 글은
        「받아쓰기에 실패했다 — 」 뒤에 붙여 읽는 까닭이다."""
        argv = ["nice", "-n", NICE, os.path.join(recdoor.venv_dir(), "bin", "python"),
                "-m", "spk.stt_once", os.path.abspath(path)]
        # PASSIVE — 붐비는 기계에서 OpenMP 스레드가 서로를 기다리며 헛도는 것을 막는다(8스레드 실측, 부하 평균 60~90: 10초 말에
        # CPU 97~428초 → 38~55초)
        env = dict(os.environ, HF_HUB_OFFLINE="1", PYTHONPATH=PLUGIN_DIR, OMP_WAIT_POLICY="PASSIVE")
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            code = _run(argv, env, out, err, timeout)
            if code < 0:
                raise RuntimeError(f"신호 {-code} 로 끊겼다")
            if code == BAD_AUDIO:
                raise RuntimeError("녹음 파일이 깨져 열 수 없다. 다시 녹음한다")
            if code:
                why = _last_line(_tail(err, ERR_TAIL))[:WHY_MAX]
                raise RuntimeError(f"종료 코드 {code}" + (f": {why}" if why else ""))
            try:
                text = json.loads(_last_line(_tail(out, OUT_TAIL)))["text"]
            except (ValueError, KeyError, TypeError):
                text = None
        if not isinstance(text, str):
            raise RuntimeError("결과를 읽지 못했다")
        return text
