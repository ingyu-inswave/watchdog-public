"""시험 속 「나눠 쓰는 값을 고치지 않는다」 그물(이슈 #20673) — 루트 `conftest.py` 가 싣자마자 `install()` 을 부른다.

`cache.read_json`(과 그것을 읽는 `cache.load`·`repos.trusts`)은 안 바뀐 큰 파일의 푼 값을 다음 화면에 그대로 준다. 부른 쪽이 그 값을 고치면
고침이 다음 화면에 새어 드는데, 시험의 자료는 작아서(`cache.KEEP_MIN` 아래) 기억에 안 담기고 새는 것도 안 보인다. 그래서 시험에서는 늘 못
고치는 사전과 목록으로 준다. 고치려 하면 `SharedJsonChanged` 를 던지고 부른 자리를 적는다 — `except Exception` 으로 접어도 시험 끝에 기록이 남아 진다.

읽기, 견주기, 베끼기(`dict(r)`, `{**r}`, `list(rows)`, `copy.deepcopy`), JSON 으로 쓰기는 보통 값과 같다. 베낀 것은 고쳐도 된다."""
import copy
import traceback

import cache

_FRAMES = 4
_rows = []
_real = cache.read_json


class SharedJsonChanged(TypeError):
    """`cache.read_json` 이 준 값을 고치려 했다 — 부른 쪽에서 베낀 뒤 고친다."""


def _refuse(self, *_a, **_kw):
    at = " < ".join(f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno}({f.name})" for f in reversed(traceback.extract_stack(limit=_FRAMES + 1)[:-1]))
    _rows.append(at)
    raise SharedJsonChanged(f"캐시에서 읽은 값을 고치려 했다 — 다음 화면도 같은 객체를 받는다. 베낀 뒤 고친다(이슈 #20673): {at}")


def _closed(base, names):
    def plain(self, memo):
        return base((copy.deepcopy(k, memo), copy.deepcopy(v, memo)) for k, v in self.items()) if base is dict else [copy.deepcopy(v, memo) for v in self]
    return type(f"Frozen{base.__name__.title()}", (base,), {
        **dict.fromkeys(names, _refuse), "__deepcopy__": plain, "__copy__": lambda self: base(self), "__reduce_ex__": lambda self, _p: (base, (base(self),))})


FrozenDict = _closed(dict, ("__setitem__", "__delitem__", "__ior__", "update", "setdefault", "pop", "popitem", "clear"))
FrozenList = _closed(list, ("__setitem__", "__delitem__", "__iadd__", "__imul__", "append", "extend", "insert", "remove", "pop", "sort", "reverse", "clear"))


def freeze(v):
    if isinstance(v, dict):
        return FrozenDict((k, freeze(x)) for k, x in v.items())
    return FrozenList(map(freeze, v)) if isinstance(v, list) else v


def install():
    cache.read_json = lambda path: freeze(_real(path))


def take():
    """그새 고치려 한 자리들을 꺼내고 비운다."""
    rows = _rows[:]
    _rows.clear()
    return rows


def message(rows):
    return "캐시에서 읽은 값을 고치려 했다 — 부른 쪽에서 베낀 뒤 고친다(`cache.read_json`, 이슈 #20673):\n" + "\n".join(rows)
