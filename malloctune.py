"""스레드별 C 메모리 구역(glibc arena) 수를 묶는다(이슈 #2168).

콘솔은 요청마다 스레드를 새로 띄운다. glibc 는 겹쳐 도는 스레드에 구역(64MB 꼴)을 따로 주고(기본 상한 코어 × 8 — 24코어면
192개), 요청이 끝나 비운 자리를 구역마다 쥔 채 운영체제에 돌려주지 않는다. 라이브 콘솔은 켠 지 84분에 구역 43개로
1.2GB 를 쥐고 있었다. 구역을 둘로 묶으면 비운 자리를 다음 요청이 다시 쓴다.

유닛 파일의 `MALLOC_ARENA_MAX` 가 아니라 코드로 거는 것은 유닛 설치가 사람 손이라 배포만으로 닿지 않기 때문이다. 같은
환경변수를 준 자리에서는 그 값을 따르고 아무것도 하지 않는다. 이미 생긴 구역은 줄지 않으니 첫 스레드보다 먼저 부른다.
"""
import ctypes
import os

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
