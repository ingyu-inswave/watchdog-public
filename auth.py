"""요청의 「누구」·로그인 세션·CSRF·헤더 토큰 — 팀 콘솔 P3(이슈 #1157)의 핵심 모듈.

콘솔의 `do_GET`·`do_POST` 가 요청마다 `bind_request` 로 「누구」를 심고 `clear` 로 지운다(진입 게이트).
공유 토큰 비교(`_eq`)는 `console._token_ok` 가 별칭으로 쓴다. 팀 모드의 GitHub 로그인 웹 흐름(`oauth_begin`·`oauth_finish`·
`github_exchange`·`safe_next`)은 맨 아래 절이고, 콘솔은 거기서 응답 재료를 받아 쓰기만 한다.

- **출처 주소는 권한을 주지 않는다.** `client_address`·`X-Forwarded-For` 로 사람을 가르는 코드는 없다.
  `audit_ip` 만 XFF 의 마지막 값을 읽고, 그것은 감사 기록용이다.
- **비밀값은 DB 에 해시만 둔다.** 로그인 세션 id(쿠키 값)는 sha256 만 저장한다. CSRF 값은 대조해야
  해서 평문으로 두는데, 세션 id 가 아니라서 그것만으로는 세션을 열지 못한다.
- **개인 모드**: 「누구」는 늘 개인 사람(관리자)이고, 쓰기는 지금처럼 공유 토큰이 막는다.
  **팀 모드**: 쿠키 세션 → 실행기 토큰(`wde_`) → 세션 토큰(`wdt_`, 시킨 사람의 멤버 권한) → 서비스 토큰
  (`wdv_`, 클로드 행) → 아무도 아님. 공유 토큰은 팀 모드에서 아무것도 열지 않고, 개인 사람으로 되돌아가지도 않는다.
  실행기·서비스 토큰이 닿는 경로는 `path_allowed` 가 좁힌다(실행기 끝점은 실행기만, 서비스는 `/api/coord/` 만).
- `people` 을 import 하고 `people` 은 이 모듈을 import 하지 않는다. `console` 도 import 하지 않는다 —
  요청 지역 상태(`_REQ`)는 이 모듈이 갖고(콘솔이 `__main__` 으로 돌아도 두 벌이 안 생기게), 공유 토큰
  원천만 늦게 묶는다.
"""
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import sys
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

import config
import people
import sesstoken
import tracker

COOKIE = "wd_session"
OAUTH_COOKIE = "wd_oauth"           # 로그인 왕복 동안만 사는 단기 쿠키 `<state>|<next>`
OAUTH_SECONDS = 600
SESSION_PREFIX = "wds_"             # 세션 쿠키 값 접두 — 실행기 토큰 `wde_` 와 갈린다
IDLE_SECONDS = 14 * 86400           # 14일 안 쓰면 끊긴다(열린 결정 7)
ABSOLUTE_SECONDS = 30 * 86400       # 만든 지 30일이면 계속 써도 끊긴다
TOUCH_SECONDS = 60                  # last_seen 갱신은 60초에 한 번
_STAMP = "%Y-%m-%dT%H:%M:%S"        # tracker._now() 와 같은 꼴 — 문자열 비교가 곧 시각 비교다
_UA_MAX = 200


@dataclass(frozen=True)
class Principal:
    user_id: "int | None"      # None = 아무도 아님
    role: str                  # 'admin'·'member'·'' — 상한이 적용된 값
    via: str                   # 'shared'·'cookie'·'executor'·'session'·'service'·'none'·'unavailable'
    executor_id: str = ""
    csrf: str = ""             # 쿠키 세션이면 그 세션의 CSRF
    issue_id: "int | None" = None   # 세션 토큰이면 그 세션의 이슈
    id8: str = ""              # 세션 토큰이면 그 세션의 id8(발사 기록 전이면 '')


ANON = Principal(None, "", "none")
# 주체를 못 가렸다(DB 를 못 열었거나 질의 중 오류 — 잠김 따위). 권한은 ANON 과 같이 없지만(fail-closed), 진입 게이트는
# 이것을 401 이 아니라 503 으로 낸다 — 401 은 실행기에게 「토큰 폐기」라 영구 정지를 부른다(이슈 #1314).
UNAVAILABLE = Principal(None, "", "unavailable")


class Forbidden(Exception):
    """권한 밖 동작 — 호출한 라우트가 403 으로 바꾼다."""


# ── 비교·시각·해시 ──────────────────────────────────────────────────────────

def _eq(provided, token):
    """fail-closed 상수시간 비교 — 어느 쪽이든 비면 False."""
    if not token or not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), token.encode("utf-8"))


def _now():
    """지금(에포크 초). 시험이 갈아 끼운다."""
    return time.time()


def _stamp(epoch):
    return time.strftime(_STAMP, time.localtime(epoch))


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# ── 공유 토큰 원천(늦게 묶음) ───────────────────────────────────────────────

_token_source = None


def set_token_source(fn):
    """공유 토큰을 읽는 함수를 받는다 — 콘솔이 `lambda: _read_token()` 을 넘겨 시험이 `_read_token` 을
    갈아 끼워도 따라오게 한다(`ui.set_token_source` 와 같은 꼴). 안 묶였으면 빈 값 = 늘 거절."""
    global _token_source
    _token_source = fn


def _shared_token():
    return _token_source() if _token_source else ""


# ── 요청의 「누구」 ─────────────────────────────────────────────────────────

def cookie_get(headers, name):
    """요청 `Cookie` 헤더에서 `name` 의 값. 없으면 빈 값."""
    raw = headers.get("Cookie", "") or ""
    for part in raw.split(";"):
        key, _, val = part.strip().partition("=")
        if key == name:
            return val.strip()
    return ""


def _cookie_value(headers):
    return cookie_get(headers, COOKIE)


def _session_principal(conn, cookie):
    """쿠키 세션의 주체. 없음·만료·사람 꺼짐·사람 없음이면 None."""
    if not cookie.startswith(SESSION_PREFIX):
        return None
    digest = _hash(cookie)
    row = conn.execute(
        "SELECT s.*, u.role AS u_role, u.disabled AS u_disabled, u.kind AS u_kind"
        " FROM login_session s JOIN user u ON u.id = s.user_id WHERE s.id_hash=?", (digest,)).fetchone()
    if row is None or not hmac.compare_digest(row["id_hash"], digest):
        return None
    if row["u_disabled"] or row["u_kind"] != "person" or row["u_role"] not in people.ROLES:
        return None
    now = _now()
    if row["created"] < _stamp(now - ABSOLUTE_SECONDS) or row["last_seen"] < _stamp(now - IDLE_SECONDS):
        return None
    if row["last_seen"] < _stamp(now - TOUCH_SECONDS):
        try:
            conn.execute("UPDATE login_session SET last_seen=? WHERE id_hash=?", (_stamp(now), digest))
            conn.commit()
        except sqlite3.Error:               # 갱신 실패가 요청을 막지 않는다 — 다음 요청이 다시 건다
            pass
    return Principal(row["user_id"], row["u_role"], "cookie", csrf=row["csrf"])


def _resolve(headers, conn):
    token = headers.get("X-Watchdog-Token", "") or ""
    if not config.is_team():
        me = people.personal_user(conn)
        if me is None:
            return ANON
        return Principal(me["id"], "admin", "shared" if _eq(token, _shared_token()) else "none")
    cookie = _cookie_value(headers)
    if cookie:
        p = _session_principal(conn, cookie)
        if p is not None:
            return p
    ex = people.executor_by_token(conn, token) if token else None
    if ex is not None:
        return Principal(ex["user_id"], "member", "executor", executor_id=ex["id"])
    if token.startswith(sesstoken.PREFIX):
        return _session_token_principal(conn, token)
    if token.startswith(sesstoken.SERVICE_PREFIX) and _eq(token, sesstoken.service_token()):
        row = people.claude_user(conn)
        if row is not None and not row["disabled"]:
            return Principal(row["id"], "member", "service")
    return ANON


def _session_token_principal(conn, token):
    """세션 토큰의 주체 — 시킨 사람, 역할은 늘 `member`(관리자가 시킨 일이어도). 토큰이 죽었거나 시킨
    사람이 없거나 꺼졌으면 ANON. 그 세션을 띄운 실행기가 폐기됐거나(주인이 꺼졌거나) 없어도 ANON —
    실행기 폐기는 새어 나간 머신을 끊는 스위치이고 세션 토큰 파일도 그 머신에 있다. 폐기된 실행기는
    맥박을 안 보내 `dies_at` 이 안 생기므로 여기서 막지 않으면 7일까지 산다."""
    row = sesstoken.lookup(conn, token, now=_now())
    if row is None or row["user_id"] is None:
        return ANON
    user = people.get(conn, row["user_id"])
    if user is None or user["disabled"]:
        return ANON
    ex = conn.execute(
        "SELECT 1 FROM executor e JOIN user u ON u.id = e.user_id"
        " WHERE e.id=? AND e.revoked_at='' AND u.disabled=0", (row["executor_id"] or "",)).fetchone()
    if ex is None:
        return ANON
    return Principal(user["id"], "member", "session", executor_id=row["executor_id"] or "",
                     issue_id=row["issue_id"], id8=row["id8"] or "")


EXECUTOR_API = "/api/executor/"
SERVICE_API = "/api/coord/"
# 팀 머지 큐의 bundle 끝점(이슈 #1161, 하위 설계 4) — 실행기 토큰이 닿는 두 번째 자리. 올리기는 끝 슬래시 없는
# `/api/merge/submissions` 이고 내려받기·결과는 그 아래다. `/api/merge/` 전체를 열지 마라 — 팀 모드 `header_ok` 가
# 실행기 토큰에 참이라 지금 있는 `GET /api/merge/<id>` 가 남의 머지 요청까지 실행기 토큰에 답한다.
MERGE_BUNDLE_API = "/api/merge/submissions"


def path_allowed(principal, path):
    """이 주체가 `path`(앱 경로, 접두 없음)에 닿아도 되는가. 실행기 토큰은 실행기 끝점(`/api/executor/…`)과
    머지 bundle 끝점(`/api/merge/submissions`, 그 아래)만,
    서비스 토큰은 `/api/coord/…` 만 닿는다(열린 결정 1·6). 실행기 끝점은 실행기 토큰만 닿는다 — 세션 토큰·쿠키가
    실행기 권한을 갖지 않게(하위 설계 2 의 5.2·13절). 그 밖은 True(권한은 `require` 가 가른다).
    좁혀진 주체의 경로에 `.`·`..` 마디(퍼센트 변형 포함)가 있으면 거절한다."""
    path = (path or "").split("?", 1)[0]
    via = getattr(principal, "via", "")
    if via == "executor":
        bundle = path == MERGE_BUNDLE_API or path.startswith(MERGE_BUNDLE_API + "/")
        return (path.startswith(EXECUTOR_API) or bundle) and _plain(path)
    if via == "service":
        return path.startswith(SERVICE_API) and _plain(path)
    return not path.startswith(EXECUTOR_API)


def _plain(path):
    return not any(urllib.parse.unquote(seg) in (".", "..") for seg in path.split("/"))


def _light_connect():
    """읽기·세션 갱신용 가벼운 연결 — 스키마·이관·씨앗을 다시 돌리는 `tracker.connect()` 가 아니다.
    파일이 없으면 만들지 않고(`mode=rw`) 실패한다."""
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
    """요청 진입에서 한 번 부른다. 팀 모드는 게이트가 바로 쓰므로 지금 풀고, 개인 모드는 늦게 푼다
    (개인 모드 응답은 주체를 묻지 않으니 요청마다 DB 를 열 까닭이 없다)."""
    caller = (headers.get(CALLER_HEADER, "") or "").strip().lower()
    if config.is_team():
        bind(resolve(headers), caller=caller)
    else:
        bind_lazy(lambda: resolve(headers), caller=caller)


def clear():
    _REQ.principal = None
    _REQ.resolver = None
    _REQ.caller = ""


def current():
    """지금 요청의 주체 — `bind*` 로 심은 값, 안 심었으면 ANON."""
    p = getattr(_REQ, "principal", None)
    if p is None:
        resolver = getattr(_REQ, "resolver", None)
        if resolver is not None:
            p = _REQ.principal = resolver()
    return p or ANON


# 세션이 띄운 CLI(`bin/console`)가 스스로 붙이는 호출자 표식(이슈 #1491). 개인 모드는 세션과 사람 화면이 같은 공유
# 토큰을 써서 토큰으로는 둘이 안 갈리므로, 사람 화면 전용 길(완료 전이)이 세션 호출을 거절할 단서가 이것뿐이다.
# **권한이 아니라 신고다** — 붙이면 좁아질 뿐 넓어지는 것은 없고, 공유 토큰을 손으로 실은 curl 은 못 막는다
# (팀 모드는 세션 토큰 `via=session` 이 같은 몫을 암호로 한다).
CALLER_HEADER = "X-Watchdog-Caller"
CALLER_SESSION = "session"


def session_caller():
    """지금 요청이 클로드 세션에서 왔나 — 세션 토큰으로 풀렸거나(팀 모드) 호출자 표식이 `session` 이다(개인 모드
    `bin/console`). 사람 화면 전용 길이 「세션은 정본 CLI 로」를 강제할 때 쓴다(이슈 #1491)."""
    if getattr(_REQ, "caller", "") == CALLER_SESSION:
        return True
    return config.is_team() and current().via == "session"


def acting_user():
    """사람 칸에 적을 지금 요청의 사람 id — **팀 모드의 로그인한 사람만**이다. 개인 모드는 `current()` 가
    개인 사람의 진짜 id 를 내지만(R10) 새 정수 칸은 NULL 로 둔다는 규칙이라 여기서 None 으로 접는다."""
    if not config.is_team():
        return None
    return current().user_id


def page_token():
    """화면이 폼·fetch 에 싣는 쓰기 토큰 — 개인은 공유 토큰, 팀은 이 세션의 CSRF."""
    if not config.is_team():
        return _shared_token()
    return current().csrf


def form_ok(provided):
    """폼 본문의 쓰기 토큰 대조. 팀 모드는 쿠키 세션이면 그 세션의 CSRF 를 받고, 세션 토큰으로 풀린 요청은 본문
    토큰 없이 받는다 — 세션 토큰은 헤더로 오고 브라우저가 저절로 싣지 않아 CSRF 대상이 아니다(실행기가 띄운 세션의
    CLI 가 폼 라우트를 친다, 이슈 #1159 Task 11). 실행기·서비스 토큰은 넣지 않는다(닿는 경로는 `path_allowed` 가
    좁히지만 여기서도 막는다)."""
    if not config.is_team():
        return _eq(provided, _shared_token())
    p = current()
    if p.via == "session":
        return True
    return p.via == "cookie" and _eq(provided, p.csrf)


def header_ok(headers, *, conn=None):
    """헤더 토큰(`X-Watchdog-Token`) 쓰기 검사.

    개인 모드는 공유 토큰 대조 그대로다. 팀 모드는 둘 중 하나만 연다 — ① 실행기·세션·서비스 토큰으로
    풀린 요청(닿는 경로는 `path_allowed` 가 좁힌다), ② 쿠키 세션이 풀렸고 헤더 값이 **그 세션의** CSRF 인
    요청(브라우저 fetch 는 화면이 받은 페이지 토큰 = 이 CSRF 를 헤더로 보낸다). 쿠키 없이 헤더만 오면 CSRF 와
    같아도 거절이고, 공유 토큰은 팀 모드에서 아무것도 열지 않는다. 빈 값은 늘 거절(`_eq` 가 fail-closed)."""
    if not config.is_team():
        return _eq(headers.get("X-Watchdog-Token", ""), _shared_token())
    p = resolve(headers, conn=conn)
    if p.via in ("executor", "session", "service"):
        return True
    return p.via == "cookie" and _eq(headers.get("X-Watchdog-Token", ""), p.csrf)


def require(action):
    """지금 주체가 `action` 을 못 하면 Forbidden. 표 밖 동작은 KeyError(`people.can`).
    개인 모드는 늘 통과한다 — 그 사람은 늘 관리자이니 주체를 풀 까닭이 없고(DB 를 안 연다), 오타만 잡는다."""
    if not config.is_team():
        people.PERMS[action]
        return
    if not people.can(current(), action):
        raise Forbidden(action)


# ── 로그인 세션 ─────────────────────────────────────────────────────────────

def login_start(conn, user_id, *, ip, ua):
    """로그인 세션을 만든다. `(쿠키 값, csrf)` — 쿠키 값 평문은 이 한 번뿐이고 DB 엔 sha256 만 남는다."""
    cookie = SESSION_PREFIX + secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    stamp = _stamp(_now())
    conn.execute(
        "INSERT INTO login_session(id_hash, user_id, csrf, created, last_seen, ip, ua)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (_hash(cookie), user_id, csrf, stamp, stamp, (ip or "")[:64], (ua or "")[:_UA_MAX]))
    conn.execute("UPDATE user SET last_login=? WHERE id=?", (stamp, user_id))
    conn.commit()
    return cookie, csrf


def logout(conn, cookie_value):
    conn.execute("DELETE FROM login_session WHERE id_hash=?", (_hash(cookie_value or ""),))
    conn.commit()


def set_cookie_header(value, *, clear=False):
    """`Set-Cookie` 값. 경로는 역프록시 접두 아래로 좁힌다. `Secure` 는 요청이 아니라 설정이 정한다."""
    out = f"{COOKIE}={value}; Path={config.BASE_PATH}/; HttpOnly; SameSite=Lax"
    if config.COOKIE_SECURE:
        out += "; Secure"
    if clear:
        out += "; Max-Age=0"
    return out


def audit_ip(headers, client_ip):
    """감사 기록용 출처 주소 — `X-Forwarded-For` 의 마지막 값(가장 가까운 프록시가 붙인 값), 없으면
    소켓 주소. **기록용으로만** 쓴다. 이 값으로 인증·권한을 가르지 않는다."""
    last = (headers.get("X-Forwarded-For", "") or "").split(",")[-1].strip()
    return last or client_ip


def expire(conn, now=None):
    """죽은 세션 행을 지우고 센다 — 14일 미사용·30일 절대·꺼졌거나 없는 사람. 하루 한 번(remind.py).
    `resolve` 가 조회 때 같은 규칙을 이미 적용하므로 이것은 행을 치우는 정리일 뿐이다."""
    now = _now() if now is None else now
    cur = conn.execute(
        "DELETE FROM login_session WHERE created < ? OR last_seen < ? OR user_id NOT IN"
        " (SELECT id FROM user WHERE disabled=0 AND kind='person')",
        (_stamp(now - ABSOLUTE_SECONDS), _stamp(now - IDLE_SECONDS)))
    conn.commit()
    return cur.rowcount


# ── GitHub 로그인 웹 흐름(팀 모드) ──────────────────────────────────────────
# GitHub App 사용자 인증이다 — scope 를 안 요청한다. 사람의 액세스 토큰은 `github_exchange` 안의 지역
# 변수로만 살고 `/user` 한 번 읽은 뒤 버린다(저장·로그·반환 0).

AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
TOKEN_URL = "https://github.com/login/oauth/access_token"
USER_URL = "https://api.github.com/user"
HTTP_TIMEOUT = 10
DEFAULT_NEXT = "/issues"
_NEXT_MAX = 512
LOGIN_ERRORS = ("not-allowed", "github")
_LOG_LOGIN_BAD = re.compile(r"[^A-Za-z0-9_.-]")


class GithubError(Exception):
    """GitHub 쪽 실패 — 메시지에 토큰·코드·비밀값을 담지 않는다."""


def safe_next(raw):
    """로그인 뒤 돌아갈 곳. **콘솔 안 경로만** 통과 — 아니면 `/issues`. 값은 접두 없는 앱 경로이고, 접두는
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


def redirect_uri():
    """GitHub 앱에 등록한 콜백 주소 — 역프록시 접두를 품은 공개 주소(site.toml `console.url`)."""
    return config.OPS_SVC_BASE.rstrip("/") + "/auth/github/callback"


def github_authorize_url(state, redirect_uri):
    q = urllib.parse.urlencode({"client_id": config.GITHUB_LOGIN["client_id"],
                                "redirect_uri": redirect_uri, "state": state})
    return f"{AUTHORIZE_URL}?{q}"


def _app_secret():
    try:
        with open(config.GITHUB_LOGIN["secret_file"], encoding="utf-8") as f:
            secret = f.read().strip()
    except OSError:
        raise GithubError("앱 비밀값 파일을 못 읽는다") from None
    if not secret:
        raise GithubError("앱 비밀값이 비었다")
    return secret


# 시험 전용 길(`WATCHDOG_GITHUB_FAKE=1`) — GitHub 를 부르지 않고 이 계정을 돌려준다. 사본 콘솔에서 사람 하나를
# `bin/user add tester` 로 만든 뒤 로그인 한 바퀴를 도는 데 쓴다. 루프백 바인드·루프백 공개 주소·비보안 쿠키·운영 DB/설정 아님을 모두 만족할 때만 켜진다(`config.github_fake_problem`).
FAKE_GITHUB_USER = {"id": 4242424242, "login": "tester", "name": "Tester"}


def github_exchange(code, redirect_uri, *, urlopen=urllib.request.urlopen):
    """인가 코드를 GitHub 계정으로 바꾼다 → `{"id": int, "login": str, "name": str}`.
    받은 액세스 토큰은 이 함수의 지역 변수로만 산다 — `/user` 를 한 번 읽고 버린다.

    `WATCHDOG_GITHUB_FAKE=1` 이면 시험용 고정 응답이다. 시작 검사를 비껴 이 함수만 불려도(import 한 시험·CLI)
    `github_fake_problem` 이 사유를 내면 쓰지 않고 `GithubError` 다 — 그 검사는 설정이 사본 콘솔 꼴인지만 잰다."""
    if config.github_fake_on():
        why = config.github_fake_problem()
        if why:
            raise GithubError(f"WATCHDOG_GITHUB_FAKE 는 사본 콘솔에서만 켠다 — {why}")
        return dict(FAKE_GITHUB_USER)
    body = urllib.parse.urlencode({
        "client_id": config.GITHUB_LOGIN["client_id"], "client_secret": _app_secret(),
        "code": code, "redirect_uri": redirect_uri}).encode()
    req = urllib.request.Request(
        TOKEN_URL, data=body, method="POST",
        headers={"Accept": "application/json", "User-Agent": "watchdog-console"})
    with urlopen(req, timeout=HTTP_TIMEOUT) as r:
        reply = json.loads(r.read().decode("utf-8"))
    token = reply.get("access_token") if isinstance(reply, dict) else None
    if not isinstance(token, str) or not token:
        raise GithubError("액세스 토큰을 못 받았다")
    req = urllib.request.Request(
        USER_URL, method="GET",
        headers={"Accept": "application/json", "User-Agent": "watchdog-console",
                 "Authorization": f"Bearer {token}"})
    with urlopen(req, timeout=HTTP_TIMEOUT) as r:
        user = json.loads(r.read().decode("utf-8"))
    if not isinstance(user, dict):
        raise GithubError("사용자 응답 꼴이 아니다")
    uid, login, name = user.get("id"), user.get("login"), user.get("name")
    if isinstance(uid, bool) or not isinstance(uid, int) or not isinstance(login, str) or not login:
        raise GithubError("사용자 응답에 id·login 이 없다")
    return {"id": uid, "login": login, "name": name if isinstance(name, str) else ""}


def oauth_cookie_header(value, *, clear=False):
    """`wd_oauth` 의 `Set-Cookie`. 세션 쿠키와 같은 경로·`Secure` 규칙이고 수명은 10분.
    `SameSite=Lax` 여야 한다 — GitHub 에서 돌아오는 최상위 이동에 실려야 콜백이 읽는다."""
    out = f"{OAUTH_COOKIE}={value}; Path={config.BASE_PATH}/; HttpOnly; SameSite=Lax"
    if config.COOKIE_SECURE:
        out += "; Secure"
    return out + ("; Max-Age=0" if clear else f"; Max-Age={OAUTH_SECONDS}")


def oauth_begin(raw_next):
    """로그인 시작 → `(GitHub 로 보낼 주소, wd_oauth Set-Cookie)`. 클라이언트 ID 가 없으면 GithubError."""
    if not config.GITHUB_LOGIN["client_id"]:
        raise GithubError("GitHub 앱 클라이언트 ID 가 설정되지 않았다")
    state = secrets.token_urlsafe(32)
    value = urllib.parse.quote(f"{state}|{safe_next(raw_next)}", safe="/|")
    return github_authorize_url(state, redirect_uri()), oauth_cookie_header(value)


@dataclass(frozen=True)
class LoginResult:
    status: int                  # 302 · 403
    location: str                # 앱 경로(접두 없음) — 접두는 `Handler.send_header` 가 붙인다
    cookies: tuple               # Set-Cookie 값들
    rejected_login: str = ""     # 허용 목록에서 거절된 GitHub 아이디(로그용 — 아이디만)


def _login_error(code, *extra):
    return LoginResult(302, f"/login?err={code}", (oauth_cookie_header("", clear=True),) + extra)


def oauth_finish(conn, *, code, state, oauth_cookie, ip, ua):
    """콜백 처리. `state` 를 쿠키의 것과 상수시간으로 대조한 뒤에야 GitHub 를 부른다."""
    raw = urllib.parse.unquote(oauth_cookie or "")
    cookie_state, _, cookie_next = raw.partition("|")        # 첫 `|` 에서만 쪼갠다
    if not _eq(state, cookie_state):
        return LoginResult(403, "", (oauth_cookie_header("", clear=True),))
    if not code:                                              # 사람이 GitHub 에서 거절했다
        return _login_error("github")
    try:
        who = github_exchange(code, redirect_uri())
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 로그인 실패 하나다. 클래스 이름만 남긴다
        print(f"[auth] github exchange failed: {type(e).__name__}", file=sys.stderr, flush=True)
        return _login_error("github")
    row = people.by_github(conn, who["id"], who["login"])
    if row is not None and not row["disabled"]:
        try:
            people.bind_github(conn, row["id"], who["id"], who["login"])
        except ValueError:
            row = None
    else:
        row = None
    if row is None:
        res = _login_error("not-allowed")
        return LoginResult(res.status, res.location, res.cookies,
                           _LOG_LOGIN_BAD.sub("?", who["login"])[:64])
    session, _csrf = login_start(conn, row["id"], ip=ip, ua=ua)
    return LoginResult(302, safe_next(cookie_next),
                       (set_cookie_header(session), oauth_cookie_header("", clear=True)))
