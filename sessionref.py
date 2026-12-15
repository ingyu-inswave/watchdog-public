"""sessionref — 세션 제공자 자리(⑦, 이슈 #961 판 B Task 6).

핵심 화면이 세션 대화로 가는 링크를 걸거나 지난 세션을 찾을 때 부르는 창구다. 세션 색인과
대화 상세 화면은 핵심이 아니라 제공자(지금은 mangru)가 갖는다. 그래서 핵심은 대화 주소의
모양(`/ai/s/…`)도, 색인 DB 의 자리도 모른다 — 제공자에게 묻기만 한다.

제공자는 플러그인이 `reg.provider("sessions", obj)` 로 넣는다(`plugin_registry.PROVIDERS`).
`obj` 는 `METHODS` 의 메서드 여덟을 다 가져야 등록이 된다.

    href(sid) -> str                  대화 화면 주소. 못 걸면 ""
    resolve_refs(prefixes) -> dict    {앞자리: 전체 sid}. 하나에만 걸리는 앞자리만
    resolve_ref(prefix) -> str        앞자리 하나 → 전체 sid. 못 풀면 ""
    exists(sid) -> bool               색인에 그 세션이 있나
    search(text) -> [row]             세션 검색(제목·요약·도구 입력)
    by_id(ids) -> {sid: row}          세션 행 하이드레이션(행에 하위 에이전트 합 `sub_*` 가 든다 — 이슈 #1024)
    label(row) -> str                 행 제목
    index_seen() -> str               색인이 마지막으로 움직인 시각(ISO) 또는 ""

선택 메서드 하나(없어도 등록된다) — `names_by_id(ids) -> dict`. `by_id` 와 같은 꼴(sid 마다 행)이되 하위 에이전트
합(`sub_*`)이 없다. 꼴을 중괄호로 적지 마라 — 이 docstring 에 중괄호 꼴이 셋이 되면 `tests/test_css_hygiene.py` 가
CSS 본문으로 읽고 빨개진다(이슈 #20453). 이름과 링크만 필요한 자리(통합검색 대화 행)가 `names_by_id()` 로 부른다. 합을 세는 데 CPU 가 수십 ms 들어
검색 마감을 넘긴다(이슈 #20443).

제공자가 없으면 `get()` 은 `NULL` 을 낸다. 모든 메서드가 빈 값이라, 세션 배지·발사 줄·
대화 검색 행은 **링크 없이** 그려진다. 콘솔 밖 프로세스(배치 러너·머지 워커·감시)에는
제공자가 등록되지 않으므로 늘 이 갈래다. 죽은 링크(없는 화면으로 가는 404)보다 링크 없음이
정직하다.

제공자의 메서드가 던져도 핵심 화면은 산다 — `get()` 이 낸 감싸개가 예외를 stderr 한 줄로
삼키고 그 메서드의 빈 값을 낸다.
"""
import sys

NAME = "sessions"
METHODS = ("href", "resolve_refs", "resolve_ref", "exists", "search", "by_id",
           "label", "index_seen")


class _Null:
    """제공자가 없을 때의 대역 — 링크도 결과도 없다."""

    def href(self, sid):
        return ""

    def resolve_refs(self, prefixes):
        return {}

    def resolve_ref(self, prefix):
        return ""

    def exists(self, sid):
        return False

    def search(self, text):
        return []

    def by_id(self, ids):
        return {}

    def label(self, row):
        return ""

    def index_seen(self):
        return ""


NULL = _Null()


class _Guard:
    """제공자 메서드를 감싸 예외를 빈 값으로 접는다(제공자 하나의 결함이 화면을 죽이지 않게)."""

    def __init__(self, provider):
        self._provider = provider

    def __getattr__(self, name):
        if name not in METHODS:
            raise AttributeError(name)
        real, empty = getattr(self._provider, name), getattr(NULL, name)

        def call(*args):
            try:
                return real(*args)
            except Exception as e:  # noqa: BLE001 — 제공자 결함은 빈 값으로
                print(f"[sessionref] {name} 실패 — {type(e).__name__}: {e}",
                      file=sys.stderr)
                return empty(*args)
        return call


def get():
    """등록된 세션 제공자(감싼 것) 또는 `NULL`."""
    import plugin_registry          # 늦은 import — plugin_registry 가 이 모듈의 METHODS 를 쓴다
    provider = plugin_registry.PROVIDERS.get(NAME)
    return NULL if provider is None else _Guard(provider)


def names_by_id(ids):
    """세션 행을 합(`sub_*`) 없이 — 제공자에 선택 메서드가 없으면 `by_id` 로 읽는다. 던지면 빈 값이다."""
    import plugin_registry
    fn = plugin_registry.provider_method(NAME, "names_by_id")
    if fn is None:
        return get().by_id(ids) or {}
    try:
        return fn(ids) or {}
    except Exception as e:  # noqa: BLE001 — 제공자 결함은 빈 값으로(`_Guard` 와 같다)
        print(f"[sessionref] names_by_id 실패 — {type(e).__name__}: {e}", file=sys.stderr)
        return {}
