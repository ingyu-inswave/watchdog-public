"""시험 파일의 고쳐 쓴 단언을 나눠 쓴다(이슈 #20816) — 루트 conftest 가 켠다.

pytest 는 시험 파일을 실을 때 단언을 고쳐 쓰고 `__pycache__` 에 둔다. 머지 게이트는 늘 새 워크트리라 그것이 없고, 한 묶음의 xdist 워커 넷이
같은 파일을 동시에 처음 만나 넷 다 고쳐 쓴다. `tests/pycshare` 의 자리에 원본 글의 지문으로 적어 두면 워크트리가 바뀌어도 한 번이다.
pytest 가 `__pycache__` 를 읽고 쓰는 길은 그대로다. pytest 의 속 함수가 없거나 꼴이 다르면 아무것도 안 한다."""
import _imp
import contextlib
import importlib.util
import inspect
import marshal
import os
import sys
import time

import pytest

_SITE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pycshare", "sitecustomize.py")


def _share():
    """`tests/pycshare/sitecustomize.py` — xdist 워커는 뜰 때 이미 실었고, 아니면 여기서 실어 이 프로세스의 남은 import 도 나눠 쓴다."""
    have = sys.modules.get("sitecustomize")
    if have is not None and getattr(have, "__file__", "") == _SITE:
        return have
    spec = importlib.util.spec_from_file_location("_pycshare", _SITE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


KEEP_SEC = 3 * 86400        # 이보다 묵은 것은 지운다 — 커밋마다 고친 파일의 새 지문이 쌓인다. 한 벌이 180MB 다


def tidy(place, now=None):
    """묵은 것을 지운다. 판마다 한 프로세스만 부른다(xdist 워커는 안 부른다). 지운 것이 아직 쓰이는 글이면 한 번 더 컴파일할 뿐이다."""
    old = (time.time() if now is None else now) - KEEP_SEC
    with contextlib.suppress(OSError), os.scandir(place) as it:
        for e in it:
            with contextlib.suppress(OSError):
                if e.stat(follow_symlinks=False).st_mtime < old:
                    os.unlink(e.path)


def install():
    try:
        from _pytest.assertion import rewrite
        real, share = rewrite._rewrite_test, _share()
        place = share.place()
        if not place or list(inspect.signature(real).parameters) != ["fn", "config"]:
            return
    except Exception:       # noqa: BLE001 — 지름길이 안 서면 없는 것과 같다
        return
    if not os.environ.get("PYTEST_XDIST_WORKER"):
        tidy(place)
    head = f"{place}/{sys.implementation.cache_tag}-pytest{pytest.__version__}"

    def _rewrite_test(fn, config):
        stat, data = os.stat(fn), fn.read_bytes()
        if config.getini("enable_assertion_pass_hook"):
            return real(fn, config)
        kept = f"{head}-{_imp.source_hash(20816, data).hex()}-{len(data)}"
        code = share.read(kept, str(fn))
        if code is None:
            stat, code = real(fn, config)
            if stat.st_size == len(data):       # 읽는 사이에 파일이 바뀌었으면 적지 않는다
                share.write(kept, code)
        return stat, code
    rewrite._rewrite_test = _rewrite_test
