"""세션 토큰과 콘솔 머신 서비스 토큰 — 팀 콘솔 P4(이슈 #1159, 하위 설계 2 의 5절).

- **세션 토큰**(`wdt_` + 32바이트): 실행기가 띄운 세션 하나가 팀 콘솔에 말할 때 쓴다. 콘솔이 `launch`·`resume`·
  `session` 일을 내줄 때 만들고, 표 `session_token` 에는 sha256 해시만 둔다. 권한은 시킨 사람의 멤버 권한까지다
  (판정은 `auth._resolve`). 수명은 셋이다 — ① 발급 7일(`expires`) ② 맥박이 그 세션을 `live` 로 보고하는 동안
  살고, 맥박에서 빠지면 10분 뒤(`dies_at`) ③ `issue-close` 가 오면 10분 뒤. 맥박이 아예 안 오는 동안(실행기
  꺼짐)은 「빠짐」이 아니라서 `dies_at` 이 생기지 않는다.
- **서비스 토큰**(`wdv_` + 32바이트, `~/.watchdog/service-token` 0600): 콘솔 머신에 상주하는 데몬이 팀 콘솔에
  말할 때 쓴다(열린 결정 1). 같은 머신 같은 계정 프로세스만 그 파일을 읽는다.

시각 칸은 `auth` 의 로그인 세션과 같은 꼴(`%Y-%m-%dT%H:%M:%S`, 지역 시각)이라 문자열 비교가 곧 시각 비교다.
"""
import hashlib
import hmac
import os
import secrets
import time

import config

PREFIX = "wdt_"
SERVICE_PREFIX = "wdv_"
LIFE_DAYS = 7
GRACE_MIN = 10
# 유예 초 — 운영은 10분, 끝에서 끝 시험(`tests/live/executor-e2e.sh`)만 env 로 줄인다.
GRACE_SEC = config.env_seconds("WATCHDOG_SESSION_TOKEN_GRACE_SEC", GRACE_MIN * 60)
SERVICE_TOKEN_PATH = os.path.expanduser("~/.watchdog/service-token")
_STAMP = "%Y-%m-%dT%H:%M:%S"


def _now():
    """지금(에포크 초). 시험이 갈아 끼운다."""
    return time.time()


def _stamp(epoch):
    return time.strftime(_STAMP, time.localtime(epoch))


def _hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _uid(user_id):
    """`work.requested_by` 는 보통 사람 id 글이다 — 칸에는 정수로 둔다. 빈 값이나 사람 id 가 아닌 출처 글
    (`merge-queue`·`batch:<키>` 등)은 None — 그 토큰은 아무도 아닌 것으로 풀린다(fail-closed)."""
    if isinstance(user_id, int) and not isinstance(user_id, bool):
        return user_id
    text = str(user_id or "").strip()
    return int(text) if text.isdigit() else None


# ── 세션 토큰 ───────────────────────────────────────────────────────────────

def issue(conn, *, work_id, issue_id, user_id, executor_id, now=None):
    """토큰을 하나 만들어 글자를 돌려준다. 글자는 이 한 번뿐이고 DB 에는 해시만 남는다."""
    now = _now() if now is None else now
    token = PREFIX + secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO session_token(hash, work_id, issue_id, user_id, executor_id, id8, issued, expires,"
        " dies_at, revoked) VALUES (?, ?, ?, ?, ?, '', ?, ?, '', 0)",
        (_hash(token), work_id, issue_id, _uid(user_id), executor_id or "",
         _stamp(now), _stamp(now + LIFE_DAYS * 86400)))
    conn.commit()
    return token


def bind_id8(conn, work_id, id8):
    """발사 기록 뒤 그 일의 토큰에 세션 id8 을 묶는다 — 맥박의 `live` 목록이 id8 으로 오기 때문이다."""
    conn.execute("UPDATE session_token SET id8=? WHERE work_id=?", (id8 or "", work_id))
    conn.commit()


def lookup(conn, token, now=None):
    """토큰의 행(dict). 접두 밖·모르는 값·폐기·발급 7일 지남·`dies_at` 지남이면 None(fail-closed)."""
    if not isinstance(token, str) or not token.startswith(PREFIX) or token == PREFIX:
        return None
    digest = _hash(token)
    row = conn.execute("SELECT * FROM session_token WHERE hash=?", (digest,)).fetchone()
    if row is None or not hmac.compare_digest(row["hash"], digest):
        return None
    stamp = _stamp(_now() if now is None else now)
    if row["revoked"] or not row["expires"] or row["expires"] <= stamp:
        return None
    if row["dies_at"] and row["dies_at"] <= stamp:
        return None
    return dict(row)


def mark_live(conn, id8s, executor_id, now=None):
    """맥박 한 번의 정산. 그 실행기의 토큰 가운데 보고된 id8 은 `dies_at` 을 풀고, 빠진 것은 `dies_at` 이
    비었으면 지금+10분을 단다. 이미 죽은 토큰(`dies_at` 지남)은 다시 보여도 살리지 않는다. 다른 실행기의
    토큰은 건드리지 않는다."""
    now = _now() if now is None else now
    stamp, later = _stamp(now), _stamp(now + GRACE_SEC)
    live = sorted({i for i in (id8s or ()) if i})
    marks = ",".join("?" * len(live))
    if live:
        conn.execute(
            f"UPDATE session_token SET dies_at='' WHERE executor_id=? AND id8 IN ({marks})"
            " AND COALESCE(dies_at, '')<>'' AND dies_at>?", (executor_id, *live, stamp))
    gone = f" AND COALESCE(id8, '') NOT IN ({marks})" if live else ""
    conn.execute(
        "UPDATE session_token SET dies_at=? WHERE executor_id=? AND COALESCE(dies_at, '')=''"
        " AND COALESCE(revoked, 0)=0" + gone, (later, executor_id, *live))
    conn.commit()


def closing(conn, issue_id, now=None):
    """`issue-close` — 그 이슈 토큰을 지금+10분에 죽인다. 세션은 닫힌 뒤에도 잠시 맥박에 `live` 로 보이므로
    `mark_live` 가 `dies_at` 을 풀어도 닫힘이 되살아나지 않게 `expires` 도 같은 시각으로 당긴다. 이미 더
    일찍 죽기로 한 토큰은 늘리지 않는다."""
    now = _now() if now is None else now
    later = _stamp(now + GRACE_SEC)
    conn.execute(
        "UPDATE session_token SET"
        " dies_at=CASE WHEN COALESCE(dies_at, '')='' OR dies_at>? THEN ? ELSE dies_at END,"
        " expires=CASE WHEN expires>? THEN ? ELSE expires END"
        " WHERE issue_id=?", (later, later, later, later, issue_id))
    conn.commit()


# ── 서비스 토큰 ─────────────────────────────────────────────────────────────

def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def service_token(create=False):
    """콘솔 머신 서비스 토큰(`SERVICE_TOKEN_PATH`). 없으면 '' — `create=True` 면 `wdv_…` 로 만든다(0600).
    두 프로세스가 함께 만들려 해도 먼저 만든 쪽 값 하나만 남고, 읽는 쪽이 빈 파일을 보는 틈이 없다 —
    다 쓴 임시 파일을 `os.link` 로 건다(있으면 실패)."""
    path = SERVICE_TOKEN_PATH
    tok = _read(path)
    if tok or not create:
        return tok
    os.makedirs(os.path.dirname(path) or ".", mode=0o700, exist_ok=True)
    tok = SERVICE_PREFIX + secrets.token_urlsafe(32)
    tmp = f"{path}.{os.getpid()}.{secrets.token_hex(4)}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(tok + "\n")
        try:
            os.link(tmp, path)
        except FileExistsError:
            return _read(path)
    finally:
        os.unlink(tmp)
    return tok
