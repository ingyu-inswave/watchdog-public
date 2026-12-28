"""요청의 「누구」·쓰기 토큰 검사 — 콘솔 진입 게이트가 요청마다 심고 화면·라우트가 묻는 자리.

콘솔의 `do_GET`·`do_POST` 가 요청마다 `bind_request` 로 「누구」를 심고 `clear` 로 지운다(진입 게이트).
공유 토큰 비교(`_eq`)는 `console._token_ok` 가 별칭으로 쓴다.

- **출처 주소는 권한을 주지 않는다.** `client_address`·`X-Forwarded-For` 로 사람을 가르는 코드는 없다.
- 「누구」는 늘 개인 사람(관리자)이고, 쓰기는 공유 토큰이 막는다. 팀 모드의 쿠키 세션·실행기·세션·서비스 토큰
  갈래는 팀 모드와 함께 걷었다(이슈 #2294) — 쿠키 세션과 GitHub 로그인은 서버 모듈(`server/webauth.py`)이 맡는다.
- `people` 을 import 하고 `people` 은 이 모듈을 import 하지 않는다. `console` 도 import 하지 않는다 —
  요청 지역 상태(`_REQ`)는 이 모듈이 갖고(콘솔이 `__main__` 으로 돌아도 두 벌이 안 생기게), 공유 토큰
  원천만 늦게 묶는다.
"""
import hmac
import sqlite3
import threading
import urllib.parse
from dataclasses import dataclass

import config
import wdhome
import people
import tracker


@dataclass(frozen=True)
class Principal:
    user_id: "int | None"      # None = 아무도 아님
    role: str                  # 'admin'·''
    via: str                   # 'shared'·'none'·'unavailable'


ANON = Principal(None, "", "none")
# 주체를 못 가렸다(DB 를 못 열었거나 질의 중 오류 — 잠김 따위). 권한은 ANON 과 같이 없지만(fail-closed), 진입 게이트는
# 이것을 401 이 아니라 503 으로 낸다(이슈 #1314).
UNAVAILABLE = Principal(None, "", "unavailable")


# ── 비교 ────────────────────────────────────────────────────────────────────

def _eq(provided, token):
    """fail-closed 상수시간 비교 — 어느 쪽이든 비면 False."""
    if not token or not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), token.encode("utf-8"))


# ── 공유 토큰 원천(늦게 묶음) ───────────────────────────────────────────────

_token_source = None


def set_token_source(fn):
    """공유 토큰을 읽는 함수를 받는다 — 콘솔이 `lambda: _read_token()` 을 넘겨 시험이 `_read_token` 을
    갈아 끼워도 따라오게 한다(`ui.set_token_source` 와 같은 꼴). 안 묶였으면 빈 값 = 늘 거절."""
    global _token_source
    _token_source = fn


def _shared_token():
    return _token_source() if _token_source else ""


shared_token = _shared_token        # 토큰에서 파생한 값을 견주는 쪽(`devdoor`)이 쓴다


# ── 요청의 「누구」 ─────────────────────────────────────────────────────────

def _resolve(headers, conn):
    me = people.personal_user(conn)
    if me is None:
        return ANON
    return Principal(me["id"], "admin", "shared" if header_ok(headers) else "none")


def _light_connect():
    """읽기·세션 갱신용 가벼운 연결 — 스키마·이관·씨앗을 다시 돌리는 `tracker.connect()` 가 아니다.
    파일이 없으면 만들지 않고(`mode=rw`) 실패한다."""
    wdhome.refuse_live_in_test(tracker.DB_PATH, "트래커 DB")   # 이슈 #20411
    uri = "file:" + urllib.parse.quote(tracker.DB_PATH) + "?mode=rw"
    c = sqlite3.connect(uri, uri=True, timeout=tracker.BUSY_TIMEOUT_SEC)
    c.row_factory = sqlite3.Row
    return c


light_connect = _light_connect       # 요청 문맥에서 사람 설정을 읽는 쪽(단축키)이 쓴다


def resolve(headers, *, conn=None):
    """요청 헤더로 「누구」를 가른다. `conn` 이 없으면 가벼운 연결을 열었다 닫는다 — DB 를 못 열거나
    질의가 실패하면(잠김·표 없음) UNAVAILABLE(권한 없음, 진입 게이트가 503 으로 낸다)."""
    if conn is not None:
        return _resolve(headers, conn)
    try:
        own = _light_connect()
    except sqlite3.Error:
        return UNAVAILABLE
    try:
        return _resolve(headers, own)
    except sqlite3.Error:
        return UNAVAILABLE
    finally:
        own.close()


# ── 요청 지역 상태 ──────────────────────────────────────────────────────────
# 콘솔이 `__main__` 으로 돌 때 `import console` 이 두 번째 모듈 사본을 만들 수 있어, 요청의 「누구」는
# 콘솔 쪽 변수가 아니라 여기 하나에 둔다. keep-alive 로 한 스레드가 여러 요청을 받으므로 요청마다 갈아 낀다.

_REQ = threading.local()


def bind(principal, *, caller=""):
    """이 스레드의 지금 요청 주체를 심는다. `caller` 는 요청이 스스로 밝힌 호출자 표식(`CALLER_HEADER`)."""
    _REQ.principal = principal
    _REQ.resolver = None
    _REQ.caller = caller


def bind_lazy(resolver, *, caller=""):
    """주체를 `current()` 가 처음 불릴 때 `resolver()` 로 푼다 — 아무도 안 물으면 DB 를 안 연다."""
    _REQ.principal = None
    _REQ.resolver = resolver
    _REQ.caller = caller


def bind_request(headers):
    """요청 진입에서 한 번 부른다. 주체는 늦게 푼다 — 응답 대부분이 주체를 묻지 않으니 요청마다 DB 를 열 까닭이 없다."""
    caller = (headers.get(CALLER_HEADER, "") or "").strip().lower()
    bind_lazy(lambda: resolve(headers), caller=caller)


def clear():
    _REQ.principal = None
    _REQ.resolver = None
    _REQ.caller = ""
    _REQ.token = None


def bind_page_token(token):
    """이 스레드가 그리는 화면의 쓰기 토큰을 덮는다 — 미리 짓기(`console.render_target`, 이슈 #20060 판 3)가 콘솔이 잰
    값을 심는다. `None` 이면 덮지 않는다(공유 토큰 원천을 읽는다). 검사(`form_ok`·`header_ok`)는 이 값을 보지 않는다."""
    _REQ.token = token


def current():
    """지금 요청의 주체 — `bind*` 로 심은 값, 안 심었으면 ANON."""
    p = getattr(_REQ, "principal", None)
    if p is None:
        resolver = getattr(_REQ, "resolver", None)
        if resolver is not None:
            p = _REQ.principal = resolver()
    return p or ANON


# 세션이 띄운 CLI(`bin/console`)가 스스로 붙이는 호출자 표식(이슈 #1491). 세션과 사람 화면이 같은 공유 토큰을 써서
# 토큰으로는 둘이 안 갈리므로, 사람 화면 전용 길(완료 전이)이 세션 호출을 거절할 단서가 이것뿐이다.
# **권한이 아니라 신고다** — 붙이면 좁아질 뿐 넓어지는 것은 없고, 공유 토큰을 손으로 실은 curl 은 못 막는다.
CALLER_HEADER = "X-Watchdog-Caller"
CALLER_SESSION = "session"


def session_caller():
    """지금 요청이 클로드 세션에서 왔나 — 호출자 표식이 `session` 이다(`bin/console`). 사람 화면 전용 길이
    「세션은 정본 CLI 로」를 강제할 때 쓴다(이슈 #1491)."""
    return getattr(_REQ, "caller", "") == CALLER_SESSION


def acting_user():
    """사람 칸(`*_by` 정수 칸)에 적을 지금 요청의 사람 id — 개인 콘솔은 늘 None 이다. `current()` 가 개인 사람의 진짜
    id 를 내지만(R10) 새 정수 칸은 NULL 로 둔다는 규칙이라 여기서 접는다. 부르는 자리를 남겨 두는 것은 판 C 의 팀
    동기화가 사람을 심을 자리라서다."""
    return None


def page_token():
    """화면이 폼·fetch 에 싣는 쓰기 토큰. 이 스레드에 심은 값(`bind_page_token`)이 있으면 그것이고, 문이 설 수 있는 관제소면 공유 토큰에서
    파생한 화면용 토큰(이슈 #20757 — 공유 토큰은 문을 지나는 값이라 화면에 싣지 않는다), 그 밖은 공유 토큰이다.
    표로 온 요청(쿠키 없이 표만 든 요청, 이슈 #20059)과 공개 주소라서만 문을 지난 요청에는 빈 값이다. 표로 온 사외 응답은 CORS `*` 로 나가
    표를 가진 누구나 읽는다. 격리 머리 없는 응답은 `console.Handler._send_bytes` 가 따로 접는다."""
    if config.any_ticket() or config.public_only():
        return ""
    t = getattr(_REQ, "token", None)
    if t is not None:
        return t
    token = _shared_token()         # 한 번만 읽는다 — 두 번 읽으면 첫 읽기만 진 순간 화면에 토큰 파일의 값이 실린다
    return _derived(token) if _door_stands() else token


def _door_stands():
    import devdoor                  # `devdoor` 가 이 모듈을 import 해 늦게 부른다
    return devdoor.can_stand()


def _derived(token):
    import devdoor
    return devdoor.page_token(token)


def _write_ok(provided):
    token = _shared_token()
    return _eq(provided, token) or (_door_stands() and _eq(provided, _derived(token)))


def form_ok(provided):
    """폼 본문의 쓰기 토큰 대조 — 공유 토큰이나 화면용 토큰."""
    return _write_ok(provided)


def header_ok(headers, *, conn=None):
    """헤더 토큰(`X-Watchdog-Token`) 쓰기 검사 — 공유 토큰이나 화면용 토큰. 빈 값은 늘 거절(`_eq` 가 fail-closed).
    `conn` 은 부르는 쪽 꼴을 지키려고 받기만 한다."""
    return _write_ok(headers.get("X-Watchdog-Token", ""))


def file_token_ok(headers):
    """머리의 토큰이 토큰 파일의 값 그대로인가 — 직접 주소의 문(이슈 #20757)이 통과로 치는 것. 화면용 토큰은 화면을 연 적 있는 누구나 가졌으니 아니다."""
    return _eq(headers.get("X-Watchdog-Token", ""), _shared_token())


# ── 돌아갈 곳 ───────────────────────────────────────────────────────────────

DEFAULT_NEXT = "/issues"
_NEXT_MAX = 512


def safe_next(raw):
    """돌아갈 곳(`back`·`next` 값). **콘솔 안 경로만** 통과 — 아니면 `/issues`. 값은 접두 없는 앱 경로이고, 접두는
    `console.Handler.send_header` 가 `Location` 에 붙인다. 막는 것: `/` 로 안 시작, `//` 시작, 백슬래시, 제어 문자·공백·DEL·ASCII 밖
    (Location 에 줄바꿈·탭이 실리는 헤더 주입과 `/\\evil` 같은 브라우저 정규화 우회). 스킴은 `/` 로 시작하는
    값에 들 수 없다. 경로 마디가 통째로 `.`·`..` 이면(`%2e` 퍼센트 변형 포함 — 브라우저가 같은 점 마디로 읽는다)
    `Location: <접두>/../x` 가 접두 밖으로 나가므로 거절한다. `.github`·`..foo` 같은 점 파일 마디는 통과."""
    if not isinstance(raw, str) or not raw.startswith("/") or raw.startswith("//") or len(raw) > _NEXT_MAX:
        return DEFAULT_NEXT
    if any(not (0x21 <= ord(c) <= 0x7E) or c == "\\" for c in raw):
        return DEFAULT_NEXT
    path = raw.split("?", 1)[0].split("#", 1)[0]
    if any(urllib.parse.unquote(seg) in (".", "..") for seg in path.split("/")):
        return DEFAULT_NEXT
    return raw
