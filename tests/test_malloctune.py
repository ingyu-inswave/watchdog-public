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
