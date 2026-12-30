"""시험이 띄운 파이썬들이 컴파일 결과를 나눠 쓴다(이슈 #20816). 루트 conftest 가 이 폴더를 `PYTHONPATH` 에 넣는다.

배포·설치·발행·옮기기 시험은 관제소 트리의 사본에서 진짜 스크립트를 돌린다. 사본에는 `__pycache__` 가 없어 `import console` 마다 관제소
전체를 다시 컴파일했다 — 배포 한 번에 세 번, CPU 24초(12-29 실측). 여기서는 원본 글의 지문이 열쇠라 자리가 달라도 같은 글이면 한 번만
컴파일한다. 파이썬이 `__pycache__` 를 읽고 쓰는 길은 그대로고, 거기 없어 컴파일하려는 때만 끼어든다. 못 읽거나 못 쓰면 그냥 컴파일한다."""
import os
import sys

_SMALL = 2000       # 이보다 작은 글은 컴파일이 파일 읽기만큼 빠르다


def read(kept, path):
    """적어 둔 코드 — 없거나 못 읽으면 None. 파일 자리는 부른 쪽 것으로 고친다(파이썬이 `__pycache__` 를 읽을 때 하는 일과 같다)."""
    import _imp
    import marshal
    try:
        with open(kept, "rb") as f:
            code = marshal.loads(f.read())
        _imp._fix_co_filename(code, path)
        return code
    except (OSError, ValueError, EOFError, TypeError):
        return None


def write(kept, code):
    import marshal
    tmp = f"{kept}.{os.getpid()}.tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(marshal.dumps(code))
        os.replace(tmp, kept)
    except (OSError, ValueError):
        pass


def _install(place):
    import _imp
    from importlib import _bootstrap_external as ext
    real = ext.SourceLoader.source_to_code
    head = f"{place}/{sys.implementation.cache_tag}-{sys.flags.optimize}"

    def source_to_code(self, data, path, *a, **kw):
        if a or kw or type(data) is not bytes or len(data) < _SMALL:
            return real(self, data, path, *a, **kw)
        kept = f"{head}-{_imp.source_hash(20816, data).hex()}-{len(data)}"
        code = read(kept, path)
        if code is None:
            code = real(self, data, path)
            write(kept, code)
        return code
    ext.SourceLoader.source_to_code = source_to_code


def place():
    """나눠 쓰는 자리 — 없으면 만든다. 남이 만들어 둔 자리면 빈 글이다(읽은 것을 그대로 실행한다). 환경변수로 받지 않는 까닭: 샌드박스 시험은
    자식의 환경에서 `WATCHDOG_*` 를 지운다."""
    p = f"/var/tmp/watchdog-test-pyc-{os.getuid()}"
    os.makedirs(p, mode=0o700, exist_ok=True)
    st = os.lstat(p)
    return p if st.st_uid == os.getuid() and not st.st_mode & 0o022 and not os.path.islink(p) else ""


try:
    if _p := place():
        _install(_p)
except Exception:       # noqa: BLE001 — 지름길이 안 서면 없는 것과 같다
    pass
