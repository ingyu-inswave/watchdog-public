"""관제소 라우트 표(이슈 #737) — 경로 → 핸들러 + 메타 네 칸.

`console.Handler` 의 GET·POST 는 수십 갈래 if/elif 사슬이었다. 갈래마다 인증·본문
읽기·상한·응답 형식을 손으로 되풀이하니, 같은 계약의 두 라우트가 403 은 평문·413 은
HTML 로 갈리는 식의 어긋남이 조용히 쌓였다(#737 발견 7). 그래서 **경로를 고르는
일**과 **그 라우트가 무엇을 받고 무엇을 내는지(메타)** 를 한 행에 모은다.

- 콘솔은 이 표를 **먼저** 본다. 못 찾으면 옛 사슬이 그대로 받는다(폴백) — 라우트를
  한 번에 다 옮기지 않아도 되고, 옮긴 갈래만 사슬에서 지운다.
- 행동이 안 바뀌었다는 증거는 `tests/test_route_characterization.py` 의 골든이다.

매칭 우선순위는 **정확 > 접두 > 술어** 이고, 모호함은 만들 수 없게 막는다:
정확 경로 중복·서로 겹치는 접두는 등록에서 거절하고, 술어는 코드라 미리 못 재므로
`resolve` 가 두 개 이상 맞으면 던진다(조용히 첫 행을 고르면 등록 순서가 곧 라우팅이
되어 옛 사슬의 결함을 그대로 옮겨 온다)."""
import dataclasses

import people

KINDS = ("exact", "prefix", "pred")
# auth — 코드가 실제로 하는 그대로다. header: `X-Watchdog-Token` 헤더(CLI·fetch,
# `auth.header_ok`) — 표가 핸들러 **앞에서** 잰다. field: 폼·multipart
# 필드 `token` — 본문을 읽어야 보이므로 핸들러가 잰다. none: 토큰 없음.
AUTHS = ("none", "header", "field")
BODIES = ("none", "form", "json", "raw", "multipart")
RESPS = ("html", "plain", "json")


class AmbiguousRoute(LookupError):
    """술어 두 개 이상이 같은 경로를 받는다 — 등록 순서로 고르지 않는다."""


@dataclasses.dataclass(frozen=True)
class Route:
    """라우트 한 행.

    `handler` 는 `console.Handler` 의 메서드 이름(문자열) 또는 `(handler, u, ...)`
    를 받는 함수다. 이름으로 두면 테스트가 메서드를 갈아 끼워도 표가 따라간다.
    `max_bytes` 가 None 이면 콘솔 기본 상한(`console.MAX_POST_BYTES`)이다. 인자 없는
    함수도 받는다 — 값의 SOT 가 다른 모듈 상수(`issue_report.MAX_REPORT_BYTES` 등)면
    import 시점에 얼려 두지 말고 **조회 시점에** 읽어야 테스트·운영이 그 상수를 바꿨을
    때 413 문턱이 따라간다. 읽는 쪽은 늘 `limit()` 을 거친다.

    `perm` 은 이 라우트를 부르려면 있어야 하는 권한 동작이다(`people.PERMS` 의 키). 콘솔은 요청 진입의
    한 자리(`console.post_perm` → `auth.require`)에서 이 칸을 읽고, 못 하면 403 이다. 라우트마다 역할
    문자열을 비교하지 않는다. 옛 사슬에 남은 라우트의 권한은 `console.ADMIN_CHAIN` 이 같은 일을 한다."""
    method: str
    kind: str
    pattern: object
    handler: object
    auth: str = "none"
    body: str = "none"
    max_bytes: object = None      # int · None · 인자 없는 함수(→ int)
    resp: str = "html"
    name: str = ""
    perm: str = ""                # 비면 로그인한 누구나. 값이면 `people.PERMS` 의 동작 이름(관리자 전용 등)

    def __post_init__(self):
        if self.method not in ("GET", "POST"):
            raise ValueError(f"method: {self.method!r}")
        if self.kind not in KINDS:
            raise ValueError(f"kind: {self.kind!r}")
        if self.kind == "pred":
            if not callable(self.pattern):
                raise ValueError("pred 라우트의 pattern 은 함수여야 한다")
        elif not (isinstance(self.pattern, str) and self.pattern.startswith("/")):
            raise ValueError(f"pattern: {self.pattern!r}")
        if self.auth not in AUTHS:
            raise ValueError(f"auth: {self.auth!r}")
        if self.body not in BODIES:
            raise ValueError(f"body: {self.body!r}")
        if self.resp not in RESPS:
            raise ValueError(f"resp: {self.resp!r}")
        if self.max_bytes is not None and not callable(self.max_bytes) and (
                isinstance(self.max_bytes, bool)
                or not isinstance(self.max_bytes, int) or self.max_bytes <= 0):
            raise ValueError(f"max_bytes: {self.max_bytes!r}")
        if self.perm and self.perm not in people.PERMS:
            raise ValueError(f"perm: {self.perm!r}")
        if not (isinstance(self.handler, str) or callable(self.handler)):
            raise ValueError(f"handler: {self.handler!r}")

    def limit(self):
        """본문 상한(바이트) — 함수면 지금 불러 읽는다. None 은 '콘솔 기본값'."""
        n = self.max_bytes() if callable(self.max_bytes) else self.max_bytes
        if n is not None and n <= 0:
            raise ValueError(f"{self.label}: max_bytes {n!r}")
        return n

    @property
    def label(self):
        """사람이 읽는 이름 — 오류 문구·테스트 메시지용."""
        if self.name:
            return self.name
        if self.kind == "pred":
            return getattr(self.pattern, "__name__", repr(self.pattern))
        return self.pattern

    def matches(self, path):
        if self.kind == "exact":
            return path == self.pattern
        if self.kind == "prefix":
            return path.startswith(self.pattern)
        return bool(self.pattern(path))


class Registry:
    """라우트 표. `add` 로 채우고 `resolve(method, path)` 로 한 행(없으면 None)."""

    def __init__(self, routes=()):
        self._exact = {}      # (method, path) → Route
        self._prefix = []     # Route — 같은 method 안에서 서로 안 겹친다
        self._pred = []
        for r in routes:
            self.add(r)

    def add(self, route):
        if route.kind == "exact":
            key = (route.method, route.pattern)
            if key in self._exact:
                raise ValueError(f"정확 경로 중복: {route.method} {route.pattern}")
            self._exact[key] = route
        elif route.kind == "prefix":
            for other in self._prefix:
                if other.method != route.method:
                    continue
                # 한쪽이 다른 쪽의 접두면 둘 다 맞는 경로가 생긴다 — "더 긴 쪽이
                # 이긴다" 같은 암묵 규칙을 두지 않고 등록에서 거절한다.
                if (route.pattern.startswith(other.pattern)
                        or other.pattern.startswith(route.pattern)):
                    raise ValueError(f"접두 겹침: {route.method} {route.pattern}"
                                     f" ↔ {other.pattern}")
            self._prefix.append(route)
        else:
            if any(r.method == route.method and r.label == route.label
                   for r in self._pred):
                raise ValueError(f"술어 중복: {route.method} {route.label}")
            self._pred.append(route)
        return route

    def resolve(self, method, path):
        """정확 > 접두 > 술어. 술어가 둘 이상 맞으면 AmbiguousRoute."""
        hit = self._exact.get((method, path))
        if hit is not None:
            return hit
        for r in self._prefix:
            if r.method == method and r.matches(path):
                return r      # 등록이 겹침을 막았으니 맞는 접두는 많아야 하나다
        hits = [r for r in self._pred if r.method == method and r.matches(path)]
        if len(hits) > 1:
            raise AmbiguousRoute(f"{method} {path}: "
                                 + ", ".join(r.label for r in hits))
        return hits[0] if hits else None

    def routes(self):
        """등록된 행 전부(정확 → 접두 → 술어 순)."""
        return list(self._exact.values()) + self._prefix + self._pred
