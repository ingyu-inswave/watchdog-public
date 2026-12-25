"""스레드별 C 메모리 구역(glibc arena) 수를 묶는다(이슈 #2168).

콘솔은 요청마다 스레드를 새로 띄운다. glibc 는 겹쳐 도는 스레드에 구역(64MB 꼴)을 따로 주고(기본 상한 코어 × 8 — 24코어면
192개), 요청이 끝나 비운 자리를 구역마다 쥔 채 운영체제에 돌려주지 않는다. 라이브 콘솔은 켠 지 84분에 구역 43개로
1.2GB 를 쥐고 있었다. 구역을 둘로 묶으면 비운 자리를 다음 요청이 다시 쓴다.

유닛 파일의 `MALLOC_ARENA_MAX` 가 아니라 코드로 거는 것은 유닛 설치가 사람 손이라 배포만으로 닿지 않기 때문이다. 같은
환경변수를 준 자리에서는 그 값을 따르고 아무것도 하지 않는다. 이미 생긴 구역은 줄지 않으니 첫 스레드보다 먼저 부른다.

구역을 묶어도 비운 자리는 구역 안에 남는다. 사본 콘솔에서 20분 뒤 100MB 를 넘었다(이슈 #20670). 이름 색인을 새로 내건 뒤
`trim()` 이 그 자리를 운영체제에 돌려준다.

GIL 없는 파이썬(이슈 #20670)의 GC 는 새 객체가 산 객체의 4분의 1을 넘고 메모리도 10% 늘어야 돈다. 객체가 수백만 개인 콘솔에서는
한참 안 돈다. `sqlite3.Connection` 은 문장 캐시와 서로 물고 있어 `close()` 를 불러도 GC 가 돌아야 SQLite 의 메모리와 파일 손잡이가 풀린다.
그래서 25분에 닫은 연결 185개가 160MB 를 쥐고 남았다. `start_sweep()` 이 그 파이썬에서만 1분마다 거둔다.
"""
import ctypes
import gc
import os
import sys
import threading
import time

ARENA_MAX = 2
_M_ARENA_MAX = -8            # malloc.h


def is_glibc():
    try:
        return os.confstr("CS_GNU_LIBC_VERSION") is not None
    except (AttributeError, ValueError, OSError):
        return False


def apply():
    """묶었으면 True. 환경변수로 정해 둔 자리와 glibc 가 아닌 자리(맥, musl)는 False."""
    if os.environ.get("MALLOC_ARENA_MAX") or not is_glibc():
        return False
    try:
        return ctypes.CDLL(None).mallopt(_M_ARENA_MAX, ARENA_MAX) == 1
    except (OSError, AttributeError):
        return False


TRIM_EVERY_SEC = 600         # 색인은 이슈가 바뀔 때마다 다시 짓는다 — 그때마다 구역을 훑지 않는다
_trimmed_at = None


def trim(now=None):
    """glibc 가 비운 채 쥔 자리를 돌려준다. `TRIM_EVERY_SEC` 에 한 번만 하고, 돌려줬으면 True. 던지지 않는다."""
    global _trimmed_at
    now = time.monotonic() if now is None else now
    if _trimmed_at is not None and now - _trimmed_at < TRIM_EVERY_SEC:
        return False
    if not is_glibc():
        return False
    _trimmed_at = now
    try:
        return ctypes.CDLL(None).malloc_trim(0) == 1
    except (OSError, AttributeError):
        return False


SWEEP_EVERY_SEC = 60         # 한 번에 약 0.1초(그동안 모든 스레드가 선다)


def _sweep_loop(wait=time.sleep):
    while True:
        wait(SWEEP_EVERY_SEC)
        gc.collect()
        trim()


def start_sweep():
    """GIL 없는 파이썬이면 순환 쓰레기를 거두는 데몬 스레드를 띄운다. 보통 파이썬은 GC 가 자주 돌아 필요 없다 — None."""
    if getattr(sys, "_is_gil_enabled", lambda: True)():
        return None
    th = threading.Thread(target=_sweep_loop, name="gc-sweep", daemon=True)
    th.start()
    return th
