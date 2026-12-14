"""포털 로그인 — 쿠키 세션과 GitHub 로그인 웹 흐름(이슈 #2294 판 B 3.2, `auth.py` 의 쿠키·OAuth 절에서 옮겼다).

서버의 권한 검사는 하나다 — 「로그인했거나(쿠키) 토큰이 살아 있는(`server/conntoken.py`) **켜진 사람**인가」.
역할(`user.role`)은 여기서 읽지 않는다 — 관리 화면 넷만 포털이 `people_srv.can_admin` 으로 더 가른다(이슈 #20049).
포털 화면은 쿠키 세션과 폼 CSRF 를 거친다.

판 F 에게 공개하는 것: 쿠키 이름 `COOKIE`(`wd_session`)·`OAUTH_COOKIE`(`wd_oauth`)와
`session_ident(headers) -> (user_id, login, id_hash) | None`(`session_user` 는 그 앞 둘). 판 F 의 `/c/` 가 이것으로 사람을 가리고 넘길 요청에서 그 쿠키를
지운다. 로그인 뒤 돌아갈 곳(`safe_next`)은 `/` 로 시작하는 앱 경로면 통과시키므로 `/c/<아이디>/…` 도 받는다 — 기본만
`/` 다(콘솔의 `/issues` 가 서버에는 없다).

- **비밀값은 DB 에 해시만 둔다.** 세션 쿠키 값은 sha256 만 저장한다(`login_session.id_hash`). CSRF 는 대조해야 해서
  평문이지만 그것만으로는 세션을 열지 못한다. GitHub 액세스 토큰은 `github_exchange` 의 지역 변수로만 산다.
- **쓰기는 `tx()` 안이다.** 로그인 세션 만들기·지우기는 서버의 다른 쓰기와 같이 한 트랜잭션이고, 로그아웃은 커밋 뒤
  `relay.on_logout(user_id, 세션 해시)` 를 부른다.
- **가짜 GitHub 로그인(`WATCHDOG_GITHUB_FAKE=1`)** 은 `fake_problem()` 이 빈 값일 때만 쓴다 — 콘솔 쪽 검사
  (`config.github_fake_problem`, 운영 자리 `~/.watchdog/`·`~/.watchdog-server/` 의 DB·사이트 파일이 아님)에 서버의
  바인드·공개 주소·쿠키 `Secure` 를 더 잰다(서버 값은 `config` 의 콘솔 기본과 다르다)."""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

import config
import people
import sitecfg
import tracker
import wdhome

from server import conf, db, journal, relay

COOKIE = "wd_session"
OAUTH_COOKIE = "wd_oauth"           # 로그인 왕복 동안만 사는 단기 쿠키 `<state>|<next>`
OAUTH_SECONDS = 600
LAN_COOKIE = "wd_lanstate"         # 사내 주소 로그인(이슈 #20219 판 2)의 브라우저 state — 일회용 코드를 이 브라우저에 묶는다
SESSION_PREFIX = "wds_"
IDLE_SECONDS = 14 * 86400           # 14일 안 쓰면 끊긴다
ABSOLUTE_SECONDS = 30 * 86400       # 만든 지 30일이면 계속 써도 끊긴다
TOUCH_SECONDS = 60                  # last_seen 갱신은 60초에 한 번
_STAMP = "%Y-%m-%dT%H:%M:%S"        # tracker._now() 와 같은 꼴 — 문자열 비교가 곧 시각 비교다
_UA_MAX = 200
VIA = "web"                         # 로그인이 쓰는 일지 행의 출처(포털과 같다)
CODE_PREFIX = "wdl_"                # 사내 주소 일회용 로그인 코드(이슈 #20219 판 2) — `code_issue` 가 낸다
CODE_SECONDS = 60                   # 코드 수명 — 이 안에 한 번만 쓴다
_CODE_KEEP_SECONDS = 3600           # 이보다 오래된 코드 행은 새 코드를 낼 때 지운다
STATE_RE = re.compile(r"[A-Za-z0-9_-]{32,128}")     # 코드를 묶는 브라우저 state 의 꼴(`fullmatch` 로 잰다)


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


def cookie_get(headers, name):
    """요청 `Cookie` 머리에서 `name` 의 값. 없으면 빈 값."""
    raw = headers.get("Cookie", "") or ""
    for part in raw.split(";"):
        key, _, val = part.strip().partition("=")
        if key == name:
            return val.strip()
    return ""


# ── 쿠키 세션 ─────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Session:
    user_id: int
    login: str
    csrf: str


_SESSION_SQL = ("SELECT s.*, u.disabled AS u_disabled, u.kind AS u_kind, u.github_login AS u_login"
                " FROM login_session s JOIN user u ON u.id = s.user_id WHERE s.id_hash=?")


def _row_live(row, digest, now):
    """세션 행이 산 것인가 — 없음·사람 꺼짐·아이디 없음·절대 만료·미사용 만료면 False. `session`·`session_alive` 가 같이 쓴다."""
    if row is None or not hmac.compare_digest(row["id_hash"], digest):
        return False
    if row["u_disabled"] or row["u_kind"] != "person" or not row["u_login"]:
        return False
    return not (row["created"] < _stamp(now - ABSOLUTE_SECONDS) or row["last_seen"] < _stamp(now - IDLE_SECONDS))


def session(conn, headers):
    """요청의 쿠키 세션 → `Session` 또는 None(없음·만료·사람 꺼짐·아이디 없음). 60초에 한 번 `last_seen` 을 고친다
    — 그 갱신은 그것만의 짧은 쓰기이고, 실패해도 요청을 막지 않는다."""
    cookie = cookie_get(headers, COOKIE)
    if not cookie.startswith(SESSION_PREFIX):
        return None
    digest = _hash(cookie)
    row = conn.execute(_SESSION_SQL, (digest,)).fetchone()
    now = _now()
    if not _row_live(row, digest, now):
        return None
    if row["last_seen"] < _stamp(now - TOUCH_SECONDS):
        try:
            conn.execute("UPDATE login_session SET last_seen=? WHERE id_hash=?", (_stamp(now), digest))
            conn.commit()
        except sqlite3.Error:
            pass
    return Session(row["user_id"], row["u_login"], row["csrf"])


def session_ident(headers):
    """요청의 쿠키 세션 `(user_id, login, id_hash)`, 아니면 None. `id_hash` 는 `login_session.id_hash` 그대로 —
    표 장부가 세션을 가르는 열쇠다. DB 를 못 열어도 None(fail-closed)."""
    cookie = cookie_get(headers, COOKIE)
    if not cookie.startswith(SESSION_PREFIX):
        return None
    try:
        conn = _light_connect()
    except sqlite3.Error:
        return None
    try:
        s = session(conn, headers)
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    return (s.user_id, s.login, _hash(cookie)) if s else None


def session_user(headers):
    """판 F 의 도우미 — 요청의 쿠키 세션 사람 `(user_id, login)`, 아니면 None. DB 를 못 열어도 None(fail-closed)."""
    ident = session_ident(headers)
    return ident[:2] if ident else None


def session_alive(id_hash):
    """그 해시의 세션 행이 아직 산 것인가 — `session` 과 같은 판정이되 `last_seen` 은 고치지 않는다. DB 오류면 None —
    거짓이라 부르는 쪽은 그대로 막고, 죽은 세션(False)과 가르고 싶은 쪽만 본다."""
    try:
        conn = _light_connect()
    except sqlite3.Error:
        return None
    try:
        row = conn.execute(_SESSION_SQL, (id_hash or "",)).fetchone()
        return _row_live(row, id_hash or "", _now())
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _light_connect():
    """읽기·세션 갱신용 가벼운 연결 — 스키마를 다시 돌리는 `db.connect()` 가 아니다. 없는 파일은 만들지 않는다."""
    wdhome.refuse_live_in_test(tracker.DB_PATH, "트래커 DB")   # 이슈 #20411
    uri = "file:" + urllib.parse.quote(tracker.DB_PATH) + "?mode=rw"
    c = sqlite3.connect(uri, uri=True, timeout=tracker.BUSY_TIMEOUT_SEC)
    c.row_factory = sqlite3.Row
    return c


def form_ok(sess, provided):
    """폼 본문의 CSRF 대조 — 쿠키 세션이 있고 값이 그 세션의 CSRF 일 때만."""
    return sess is not None and _eq(provided, sess.csrf)


def login_start(conn, user_id, *, ip, ua):
    """로그인 세션을 만든다 → `(쿠키 값, csrf)`. 쿠키 평문은 이 한 번뿐이고 DB 엔 sha256 만 남는다.
    부르는 쪽의 `tx()` 안에서 부른다(안의 commit 은 그 끝으로 미뤄진다)."""
    cookie = SESSION_PREFIX + secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    stamp = _stamp(_now())
    conn.execute(
        "INSERT INTO login_session(id_hash, user_id, csrf, created, last_seen, ip, ua)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (_hash(cookie), user_id, csrf, stamp, stamp, (ip or "")[:64], (ua or "")[:_UA_MAX]))
    conn.execute("UPDATE user SET last_login=? WHERE id=?", (stamp, user_id))
    return cookie, csrf


def code_issue(conn, user_id, token_id, state):
    """사내 주소 일회용 로그인 코드를 낸다 → 평문 코드(`CODE_PREFIX` 로 시작). 평문은 이 반환값 한 번뿐이고 DB 엔 코드와
    `state` 의 sha256 만 남는다. 자기 `db.tx` 안에서 한 시간 넘은 코드 행을 지우고 한 행을 쓴다 — 일지에는 남기지 않는다
    (`conn_token`·`relay_grant` 처럼 동기화 대상이 아니다). `state` 의 꼴(`STATE_RE`)은 부르는 쪽이 먼저 잰다."""
    code = CODE_PREFIX + secrets.token_urlsafe(32)
    now = int(_now())
    with db.tx(conn):
        conn.execute("DELETE FROM login_code WHERE created < ?", (now - _CODE_KEEP_SECONDS,))
        conn.execute("INSERT INTO login_code(code_hash, user_id, token_id, state_hash, created) VALUES (?, ?, ?, ?, ?)",
                     (_hash(code), user_id, token_id, _hash(state), now))
    return code


def logout(conn, cookie_value):
    """그 쿠키의 세션을 지운다 → 그 세션의 사람 id(없던 세션이면 None). 커밋 뒤 `relay.on_logout` 을 부른다."""
    digest = _hash(cookie_value or "")
    with db.tx(conn):
        row = conn.execute("SELECT user_id FROM login_session WHERE id_hash=?", (digest,)).fetchone()
        conn.execute("DELETE FROM login_session WHERE id_hash=?", (digest,))
    uid = row["user_id"] if row is not None else None
    if uid is not None:
        relay.on_logout(uid, digest)
    return uid


def expire(conn, now=None):
    """죽은 세션 행을 지우고 센다 — 14일 미사용·30일 절대·꺼졌거나 없는 사람."""
    now = _now() if now is None else now
    with db.tx(conn):
        cur = conn.execute(
            "DELETE FROM login_session WHERE created < ? OR last_seen < ? OR user_id NOT IN"
            " (SELECT id FROM user WHERE disabled=0 AND kind='person' AND github_login<>'')",
            (_stamp(now - ABSOLUTE_SECONDS), _stamp(now - IDLE_SECONDS)))
    return cur.rowcount


def set_cookie_header(value, *, clear=False):
    """`Set-Cookie` 값. 경로는 역프록시 접두 아래로 좁힌다. `Secure` 는 요청이 아니라 서버 사이트 설정이 정한다."""
    out = f"{COOKIE}={value}; Path={conf.base_path()}/; HttpOnly; SameSite=Lax"
    if conf.cookie_secure():
        out += "; Secure"
    if clear:
        out += "; Max-Age=0"
    return out


def audit_ip(headers, client_ip):
    """감사 기록용 출처 주소 — `X-Forwarded-For` 의 마지막 값, 없으면 소켓 주소. 기록용으로만 쓴다."""
    last = (headers.get("X-Forwarded-For", "") or "").split(",")[-1].strip()
    return last or client_ip


# ── GitHub 로그인 웹 흐름 ─────────────────────────────────────────────
# GitHub App 사용자 인증이다 — scope 를 안 요청한다. 사람의 액세스 토큰은 `github_exchange` 안의 지역 변수로만
# 살고 `/user` 한 번 읽은 뒤 버린다(저장·로그·반환 0).

AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
TOKEN_URL = "https://github.com/login/oauth/access_token"
USER_URL = "https://api.github.com/user"
HTTP_TIMEOUT = 10
DEFAULT_NEXT = "/"
_NEXT_MAX = 1024            # 공유 확인 화면의 질의가 든다 — 한글 이름 40자가 360자, 한글 파일 이름은 글자마다 15자다
LOGIN_ERRORS = ("not-allowed", "github")
_LOG_LOGIN_BAD = re.compile(r"[^A-Za-z0-9_.-]")
FAKE_GITHUB_USER = {"id": 4242424242, "login": "tester", "name": "Tester"}


class GithubError(Exception):
    """GitHub 쪽 실패 — 메시지에 토큰·코드·비밀값을 담지 않는다."""


def safe_next(raw):
    """로그인 뒤 돌아갈 곳. **서버 안 앱 경로만** 통과 — 아니면 `/`. 값은 접두 없는 앱 경로이고 접두는 응답의
    `Location` 이 붙인다. 막는 것: `/` 로 안 시작, `//` 시작, 백슬래시, 제어 문자·공백·DEL·ASCII 밖(헤더 주입과
    `/\\evil` 같은 브라우저 정규화 우회), 통째로 `.`·`..` 인 경로 마디(`%2e` 변형 포함 — 접두 밖으로 나간다).
    `/c/<아이디>/…`(판 F 의 사람 콘솔 자리)는 보통 앱 경로라 통과한다."""
    if not isinstance(raw, str) or not raw.startswith("/") or raw.startswith("//") or len(raw) > _NEXT_MAX:
        return DEFAULT_NEXT
    if any(not (0x21 <= ord(c) <= 0x7E) or c == "\\" for c in raw):
        return DEFAULT_NEXT
    path = raw.split("?", 1)[0].split("#", 1)[0]
    if any(urllib.parse.unquote(seg) in (".", "..") for seg in path.split("/")):
        return DEFAULT_NEXT
    return raw


def client_id():
    return str(sitecfg.get("auth.github.client_id") or "")


def secret_file():
    """GitHub 앱 비밀값 파일(0600) — 사이트 `[auth.github] secret_file`, 없으면 서버 상태 디렉터리 아래."""
    v = sitecfg.get("auth.github.secret_file")
    return os.path.expanduser(str(v)) if v else os.path.join(conf.state_dir(), "github-login-secret")


def redirect_uri():
    """GitHub 앱에 등록한 콜백 주소 — 서버 사이트의 공개 주소(접두 포함) 아래."""
    return conf.public_url() + "/auth/github/callback"


def github_authorize_url(state, redirect):
    q = urllib.parse.urlencode({"client_id": client_id(), "redirect_uri": redirect, "state": state})
    return f"{AUTHORIZE_URL}?{q}"


def _app_secret():
    try:
        with open(secret_file(), encoding="utf-8") as f:
            secret = f.read().strip()
    except OSError:
        raise GithubError("앱 비밀값 파일을 못 읽는다") from None
    if not secret:
        raise GithubError("앱 비밀값이 비었다")
    return secret


def fake_problem():
    """가짜 GitHub 로그인을 켜면 안 되는 사유 — 괜찮거나 꺼져 있으면 빈 값. 콘솔 검사(운영 DB·사이트 파일 —
    `~/.watchdog/` 과 `~/.watchdog-server/` 둘 다)에 서버의 바인드·공개 주소·쿠키 `Secure` 를 더 잰다."""
    if not config.github_fake_on():
        return ""
    why = config.github_fake_problem()
    if why:
        return why
    if not sitecfg.is_loopback(conf.bind()):
        return f"서버가 루프백이 아닌 곳({conf.bind()!r})에 바인드했다"
    host = urllib.parse.urlsplit(conf.public_url()).hostname or ""
    if not sitecfg.is_loopback(host):
        return f"서버 공개 주소({conf.public_url()!r})의 호스트가 루프백이 아니다"
    if conf.cookie_secure():
        return "서버 로그인 쿠키에 Secure 를 붙이는 설정이다(서버 사이트 [console] cookie_secure = false 로)"
    return ""


def github_exchange(code, redirect, *, urlopen=urllib.request.urlopen):
    """인가 코드를 GitHub 계정으로 → `{"id": int, "login": str, "name": str}`. 받은 액세스 토큰은 지역 변수로만 산다.
    `WATCHDOG_GITHUB_FAKE=1` 이면 시험용 고정 응답이다 — `fake_problem()` 이 사유를 내면 쓰지 않고 GithubError."""
    if config.github_fake_on():
        why = fake_problem()
        if why:
            raise GithubError(f"WATCHDOG_GITHUB_FAKE 는 사본 서버에서만 켠다 — {why}")
        return dict(FAKE_GITHUB_USER)
    body = urllib.parse.urlencode({
        "client_id": client_id(), "client_secret": _app_secret(),
        "code": code, "redirect_uri": redirect}).encode()
    req = urllib.request.Request(
        TOKEN_URL, data=body, method="POST",
        headers={"Accept": "application/json", "User-Agent": "watchdog-server"})
    with urlopen(req, timeout=HTTP_TIMEOUT) as r:
        reply = json.loads(r.read().decode("utf-8"))
    token = reply.get("access_token") if isinstance(reply, dict) else None
    if not isinstance(token, str) or not token:
        raise GithubError("액세스 토큰을 못 받았다")
    req = urllib.request.Request(
        USER_URL, method="GET",
        headers={"Accept": "application/json", "User-Agent": "watchdog-server",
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
    """`wd_oauth` 의 `Set-Cookie`. 세션 쿠키와 같은 경로·`Secure` 규칙이고 수명은 10분. `SameSite=Lax` 여야
    GitHub 에서 돌아오는 최상위 이동에 실린다."""
    out = f"{OAUTH_COOKIE}={value}; Path={conf.base_path()}/; HttpOnly; SameSite=Lax"
    if conf.cookie_secure():
        out += "; Secure"
    return out + ("; Max-Age=0" if clear else f"; Max-Age={OAUTH_SECONDS}")


def lanstate_cookie_header(value, *, clear=False):
    """`wd_lanstate` 의 `Set-Cookie` — `oauth_cookie_header` 와 같은 꼴(경로·`Secure`·`SameSite=Lax`, 수명 10분).
    `SameSite=Lax` 여야 콘솔 직접 주소에서 돌아오는 최상위 이동(`/auth/code`)에 실린다."""
    out = f"{LAN_COOKIE}={value}; Path={conf.base_path()}/; HttpOnly; SameSite=Lax"
    if conf.cookie_secure():
        out += "; Secure"
    return out + ("; Max-Age=0" if clear else f"; Max-Age={OAUTH_SECONDS}")


def oauth_begin(raw_next):
    """로그인 시작 → `(GitHub 로 보낼 주소, wd_oauth Set-Cookie)`. 클라이언트 ID 가 없으면 GithubError.

    가짜 GitHub 로그인이 켜졌고 막을 사유가 없으면(`fake_problem()` 빈 값 — 루프백 사본 서버) GitHub 대신 이 서버의
    콜백 앱 경로로 바로 보낸다. 사본 서버에는 등록된 GitHub 앱이 없어 브라우저가 GitHub 를 거쳐 돌아올 수 없기
    때문이다 — state 쿠키 대조와 `oauth_finish`(사람 목록 검사·세션 발급)는 진짜 길 그대로다."""
    fake = config.github_fake_on() and not fake_problem()
    if not fake and not client_id():
        raise GithubError("GitHub 앱 클라이언트 ID 가 설정되지 않았다")
    state = secrets.token_urlsafe(32)
    value = urllib.parse.quote(f"{state}|{safe_next(raw_next)}", safe="/|")
    if fake:
        return ("/auth/github/callback?" + urllib.parse.urlencode({"code": "fake", "state": state}),
                oauth_cookie_header(value))
    return github_authorize_url(state, redirect_uri()), oauth_cookie_header(value)


@dataclass(frozen=True)
class LoginResult:
    status: int                  # 302 · 403
    location: str                # 앱 경로(접두 없음)
    cookies: tuple               # Set-Cookie 값들
    rejected_login: str = ""     # 사람 목록에서 거절된 GitHub 아이디(로그용 — 아이디만)


def _login_error(code, *extra):
    return LoginResult(302, f"/login?err={code}", (oauth_cookie_header("", clear=True),) + extra)


def oauth_finish(conn, *, code, state, oauth_cookie, ip, ua):
    """콜백 처리. `state` 를 쿠키의 것과 상수시간으로 대조한 뒤에야 GitHub 를 부른다. 사람 목록(켜진 사람, GitHub
    아이디가 묶였거나 아직 숫자 id 가 안 묶인 같은 아이디)에 없는 계정은 `/login?err=not-allowed` 다."""
    raw = urllib.parse.unquote(oauth_cookie or "")
    cookie_state, _, cookie_next = raw.partition("|")
    if not _eq(state, cookie_state):
        return LoginResult(403, "", (oauth_cookie_header("", clear=True),))
    if not code:
        return _login_error("github")
    try:
        who = github_exchange(code, redirect_uri())
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 로그인 실패 하나다. 클래스 이름만 남긴다
        print(f"[webauth] github exchange failed: {type(e).__name__}", file=sys.stderr, flush=True)
        return _login_error("github")
    session_cookie = None
    try:
        with db.tx(conn):
            row = people.by_github(conn, who["id"], who["login"])
            if row is not None and not row["disabled"]:
                people.bind_github(conn, row["id"], who["id"], who["login"])
                if row["github_login"] != who["login"]:
                    # 첫 로그인의 정본 꼴이나 GitHub 에서 바꾼 아이디 — 일지에 없는 변경은 없다(2.4). 같으면 안 쓴다.
                    journal.Journal(conn, user_id=row["id"], login=who["login"], via=VIA).add(
                        "person", "upsert", who["login"], fields=["login"],
                        data=journal.person_row(conn, who["login"]))
                session_cookie, _csrf = login_start(conn, row["id"], ip=ip, ua=ua)
    except (ValueError, db.Abort):
        session_cookie = None
    if session_cookie is None:
        res = _login_error("not-allowed")
        return LoginResult(res.status, res.location, res.cookies, _LOG_LOGIN_BAD.sub("?", who["login"])[:64])
    return LoginResult(302, safe_next(cookie_next),
                       (set_cookie_header(session_cookie), oauth_cookie_header("", clear=True)))


_CODE_OWNER_SQL = ("SELECT 1 FROM conn_token t JOIN user u ON u.id = t.user_id"
                   " WHERE t.id=? AND t.user_id=? AND t.revoked_at='' AND u.disabled=0 AND u.kind='person'"
                   " AND u.github_login<>''")      # `conntoken.lookup` 과 같은 조건을 토큰 id·사람 id 로


def code_finish(conn, *, code, state_cookie, nxt, ip, ua):
    """사내 주소 일회용 코드(`code_issue`)를 받아 로그인 세션을 연다 → `LoginResult`. 성공은 302 `safe_next(nxt)` 에
    (세션 쿠키, `wd_lanstate` 지움), 실패는 403 에 (`wd_lanstate` 지움)이다.

    차례: 꼴(`CODE_PREFIX`) → 첫 `db.tx` 에서 행을 찾고 `used_at=0` 인 것만 태운다(rowcount 1 이 아니면 실패 — 이
    트랜잭션은 커밋되므로 뒤의 검사가 틀려도 코드는 탄 채다. 틀린 시도 한 번이 코드를 버린다) → 수명 `CODE_SECONDS` →
    브라우저의 `wd_lanstate` 가 코드를 낸 때의 state 와 같은가(로그인 CSRF) → 그 토큰이 아직 살아 있고 주인이 켜진
    사람인가(60초 안에 폐기된 토큰을 막는다), 「도메인으로 열기」 스위치가 켜졌고 그 토큰이 아직 그 사람의 허용 토큰인가
    (발급 때와 같은 판정), 그리고 `login_start` 를 둘째 `db.tx` 하나에서."""
    fail = LoginResult(403, "", (lanstate_cookie_header("", clear=True),))
    if not isinstance(code, str) or not code.startswith(CODE_PREFIX) or code == CODE_PREFIX:
        return fail
    digest = _hash(code)
    now = int(_now())
    with db.tx(conn):
        row = conn.execute("SELECT user_id, token_id, state_hash, created FROM login_code WHERE code_hash=?",
                           (digest,)).fetchone()
        burned = row is not None and conn.execute(
            "UPDATE login_code SET used_at=? WHERE code_hash=? AND used_at=0", (now, digest)).rowcount == 1
    if not burned:
        return fail
    if not 0 <= now - row["created"] <= CODE_SECONDS:
        return fail
    if not state_cookie or not _eq(_hash(state_cookie), row["state_hash"]):
        return fail
    with db.tx(conn):              # 주인·허용 확인과 세션 쓰기를 한 쓰기 잠금 안에 — 그 사이 폐기가 끼지 못한다
        if conn.execute(_CODE_OWNER_SQL, (row["token_id"], row["user_id"])).fetchone() is None:
            return fail
        # 발급 때(`POST /login-code`)와 같은 판정 — 스위치가 꺼졌거나 그 토큰이 더는 그 사람의 허용 토큰이 아니면 거절
        if not relay.enabled(conn, fresh=True) or relay.grant_of(conn, row["user_id"]) != row["token_id"]:
            return fail
        session_cookie, _csrf = login_start(conn, row["user_id"], ip=ip, ua=ua)
    return LoginResult(302, safe_next(nxt),
                       (set_cookie_header(session_cookie), lanstate_cookie_header("", clear=True)))
