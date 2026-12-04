"""google 플러그인 tests 의 공용 도우미(판 G, #1022) — `esq_helpers` 꼴.

플러그인 `tests/` 에는 conftest 를 둘 수 없어(핵심 테스트의 모듈 이름을 가로챈다) 모듈로 둔다.
옮겨 온 테스트 파일은 머리에서 이것을 먼저 import 한다 — 플러그인 디렉터리(평면 이름 `chat` 등),
관제소 루트(핵심 모듈), 핵심 `tests/`(`helpers.LiveConsole`)를 sys.path 에 얹는다. 파일 하나만
돌려도(`pytest plugins/google/tests/test_chat_console.py`) 같은 이름이 잡힌다."""
import os
import sys

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WD = os.path.dirname(os.path.dirname(PLUGIN_DIR))           # tools/watchdog
CORE_TESTS = os.path.join(WD, "tests")
for _p in (CORE_TESTS, WD, PLUGIN_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def register():
    """`plugin.py` 를 새 이름으로 싣고 `register(reg)` 를 돌린 `Reg` — 등록부에 넣지 않는다.
    무엇을 어느 자리에 거는지(배선)를 재거나, 콘솔 HTTP 를 거치지 않고 페이지 함수를 부를 때 쓴다."""
    import importlib.util

    import plugin_registry
    spec = importlib.util.spec_from_file_location(
        "wdplugin_test_google_reg", os.path.join(PLUGIN_DIR, "plugin.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    reg = plugin_registry.Reg("google")
    mod.register(reg)
    return reg


def page_fn(method, path):
    """등록된 페이지 함수 하나(정확 행) — 없으면 LookupError."""
    for p in register().pages:
        if p.method == method and p.path == path:
            return p.fn
    raise LookupError(f"{method} {path}")


def fragment(name, q=None, fresh=False, token=""):
    """옛 `console.fragment_response(name, q, fresh)` 꼴 — 등록된 `/fragment/<name>` 페이지 함수를 불러
    `(code, body)` 를 낸다. 없는 이름은 핵심 사슬처럼 404 화면이다(판 G 이사 커밋 3)."""
    import ui
    path = f"/fragment/{name}"
    q = dict(q or {})
    if fresh:
        q["fresh"] = ["1"]
    try:
        fn = page_fn("GET", path)
    except LookupError:
        return 404, ui.not_found_page(path)
    code, body = fn(path, q, token=token)[:2]
    return code, body


def add_jobs():
    """`gjobs.JOBS` 를 핵심 배치 표 넷에 넣는다 — `esq_helpers.add_jobs` 와 같은 꼴(등록부를 거치지
    않는다). 루트 conftest 의 `_isolate_batch_tables` 가 테스트마다 표를 핵심 기준으로 돌린다."""
    import batch
    import gjobs
    batch.check_jobs(gjobs.JOBS)
    batch.add_jobs(gjobs.JOBS)
