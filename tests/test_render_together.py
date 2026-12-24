"""여러 스레드가 함께 그려도 화면 본문이 혼자 그린 것과 같다(이슈 #20670) — GIL 없는 파이썬에서는 렌더가 정말로 겹쳐 돈다.

모듈 전역에 요청 값을 두고 그리는 자리가 있으면 다른 요청의 값이 섞인다. 지금 파이썬에서도 드물게 나는 결함이라 두 파이썬에서
다 돈다."""
import collections
import difflib
import re
import threading

import pytest

import console
from test_render_target import _clean_thread_locals, env  # noqa: F401 — fixture

PATHS = ("/issues", "/issues?view=mine", "/decisions", "/merge", "/settings", "/batch", "/inbox", "/usage", "/issues/{iid}")
ROUNDS, THREADS = 3, 8
_EPOCH = re.compile(r"\b1[789]\d{8}\b")          # 화면에 박는 지금 시각(초) — 머지 화면의 `data-mpnow`


def _get(lc, path):
    code, body = lc.get(path)
    return code, _EPOCH.sub("T", body)


def test_bodies_do_not_mix(env):  # noqa: F811
    lc, iid = env
    paths = [p.format(iid=iid) for p in PATHS]
    for p in paths:
        _get(lc, p)                                 # 데우기 — 첫 요청이 캐시를 짓는다
    alone = {p: {_get(lc, p) for _ in range(3)} for p in paths}
    steady = [p for p in paths if len(alone[p]) == 1]
    assert len(steady) >= 6, {p: len(v) for p, v in alone.items()}
    bad, lock = collections.defaultdict(list), threading.Lock()

    def run(k):
        for i in range(ROUNDS * len(steady)):
            p = steady[(i * (k + 1) + k) % len(steady)]
            try:
                got = _get(lc, p)
            except Exception as e:  # noqa: BLE001
                got = (type(e).__name__, str(e))
            if got not in alone[p]:
                with lock:
                    bad[p].append(got)
    ts = [threading.Thread(target=run, args=(k,)) for k in range(THREADS)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    for p in list(bad):                             # 그사이 분이 넘어갔으면 뒤에 혼자 그린 것과 같다
        after = {_get(lc, p) for _ in range(2)}
        bad[p] = [g for g in bad[p] if g not in after]
        if not bad[p]:
            del bad[p]
    if bad:
        p, rows = next(iter(bad.items()))
        (code, body), (want, one) = rows[0], next(iter(alone[p]))
        d = list(difflib.unified_diff(one.replace(">", ">\n").splitlines(), str(body).replace(">", ">\n").splitlines(), "혼자", "함께", n=1, lineterm=""))
        pytest.fail(f"{ {k: len(v) for k, v in bad.items()} } 다르다. {p} {want}→{code}\n" + "\n".join(d[:40]))
