"""`python3 <스크립트>` 의 대역 — `python3 scriptrun.py <스크립트> [인자…]`(이슈 #20816).

파이썬은 바로 부른 스크립트의 컴파일 결과를 안 남겨서, `pcagent.py`(19만 자)는 부를 때마다 CPU 0.07초를 컴파일에 쓴다. 여기서는 import 와 같은
길로 읽어 `tests/pycshare` 의 나눠 쓰는 자리를 탄다. 스크립트가 보는 `__name__`·`__file__`·`sys.argv`·`sys.path[0]` 은 바로 부른 것과 같고,
스크립트 곁에 `__pycache__` 를 남기지 않는다."""
import importlib.machinery
import os
import sys


def main():
    path = sys.argv[1]
    del sys.argv[0]
    sys.path[0] = os.path.dirname(os.path.realpath(path))
    was, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    code = importlib.machinery.SourceFileLoader("__main__", path).get_code("__main__")
    sys.dont_write_bytecode = was
    names = sys.modules["__main__"].__dict__
    for k in [k for k in names if not k.startswith("__")]:
        del names[k]
    names.update(__file__=path, __doc__=None)
    exec(code, names)       # noqa: S102 — 시험이 준 스크립트다


main()
