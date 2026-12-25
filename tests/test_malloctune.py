"""스레드별 C 메모리 구역 묶기(이슈 #2168) — 진짜 glibc 에서 구역 수로 잰다."""
import os
import subprocess
import sys

import pytest

import malloctune

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 스레드 24개가 동시에 살아 512바이트 넘는 블록(파이썬이 glibc 에 맡기는 크기)을 쥔 채 구역 수를 센다
PROBE = """
import ctypes, sys, threading
import malloctune
print("ret", malloctune.apply() if sys.argv[1] == "on" else None)
gate, done = threading.Barrier(25), threading.Event()
def work():
    keep = [bytearray(4000) for _ in range(50)]
    gate.wait(); done.wait()
ts = [threading.Thread(target=work) for _ in range(24)]
[t.start() for t in ts]
gate.wait()
c = ctypes.CDLL(None)
c.open_memstream.restype = ctypes.c_void_p
c.malloc_info.argtypes = [ctypes.c_int, ctypes.c_void_p]
c.fclose.argtypes = [ctypes.c_void_p]
buf, n = ctypes.c_void_p(), ctypes.c_size_t()
fp = c.open_memstream(ctypes.byref(buf), ctypes.byref(n))
c.malloc_info(0, fp); c.fclose(fp)
print("arenas", ctypes.string_at(buf, n.value).count(b"<heap nr="))
done.set()
"""


def _probe(mode, **env):
    base = {k: v for k, v in os.environ.items() if k != "MALLOC_ARENA_MAX"}
    out = subprocess.run([sys.executable, "-c", PROBE, mode], cwd=ROOT, env={**base, "PYTHONPATH": ROOT, **env},
                         capture_output=True, text=True, timeout=60, check=True).stdout.split()
    return out[1], int(out[3])


@pytest.mark.skipif(not sys.platform.startswith("linux") or not malloctune.is_glibc(), reason="glibc 에서만 잰다")
def test_arena_count_is_capped_under_many_threads():
    _ret, loose = _probe("off")
    ret, tight = _probe("on")
    assert loose > malloctune.ARENA_MAX            # 대조 — 묶지 않으면 스레드마다 구역이 늘어난다
    assert (ret, tight) == ("True", malloctune.ARENA_MAX)


def test_user_environment_wins(monkeypatch):
    monkeypatch.setenv("MALLOC_ARENA_MAX", "8")
    monkeypatch.setattr(malloctune.ctypes, "CDLL", lambda *_a: pytest.fail("환경변수가 있으면 건드리지 않는다"))
    assert malloctune.apply() is False


def test_no_glibc_is_a_quiet_no(monkeypatch):
    monkeypatch.delenv("MALLOC_ARENA_MAX", raising=False)
    monkeypatch.setattr(malloctune, "is_glibc", lambda: False)
    assert malloctune.apply() is False


def test_trim_runs_once_per_period_and_never_raises(monkeypatch):
    """비운 자리 돌려주기(이슈 #20670) — 색인을 자주 다시 지어도 정한 간격에 한 번만 훑는다."""
    calls = []

    class Lib:
        def malloc_trim(self, pad):
            calls.append(pad)
            return 1
    monkeypatch.setattr(malloctune, "_trimmed_at", None)
    monkeypatch.setattr(malloctune, "is_glibc", lambda: True)
    monkeypatch.setattr(malloctune.ctypes, "CDLL", lambda *_a: Lib())
    every = malloctune.TRIM_EVERY_SEC
    assert [malloctune.trim(t) for t in (0, 1, every - 1, every, every + 1)] == [True, False, False, True, False]
    assert calls == [0, 0]
    monkeypatch.setattr(malloctune.ctypes, "CDLL", lambda *_a: object())     # 그 함수가 없는 자리
    assert malloctune.trim(every * 3) is False
    monkeypatch.setattr(malloctune, "is_glibc", lambda: False)
    assert malloctune.trim(every * 9) is False


def test_sweep_starts_only_without_gil(monkeypatch):
    """순환 쓰레기 거두기 스레드는 GIL 없는 파이썬에서만 뜬다(이슈 #20670)."""
    started = []
    monkeypatch.setattr(malloctune.threading, "Thread",
                        lambda **k: type("T", (), {"start": lambda self: started.append(k["name"])})())
    monkeypatch.setattr(malloctune.sys, "_is_gil_enabled", lambda: True, raising=False)
    assert malloctune.start_sweep() is None and started == []
    monkeypatch.setattr(malloctune.sys, "_is_gil_enabled", lambda: False, raising=False)
    assert malloctune.start_sweep() is not None and started == ["gc-sweep"]


def test_sweep_collects_then_trims(monkeypatch):
    done = []

    def wait(sec):
        done.append(sec)
        if len(done) > 5:
            raise KeyboardInterrupt
    monkeypatch.setattr(malloctune.gc, "collect", lambda: done.append("gc"))
    monkeypatch.setattr(malloctune, "trim", lambda: done.append("trim"))
    with pytest.raises(KeyboardInterrupt):
        malloctune._sweep_loop(wait)
    every = malloctune.SWEEP_EVERY_SEC
    assert done == [every, "gc", "trim", every, "gc", "trim", every][:len(done)]
