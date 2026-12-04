"""연결 토큰 — 발급·조회·폐기(이슈 #2294 판 B 3.2, `people.executor_new`·`executor_by_token` 꼴).

콘솔이 서버 API(`/api/v1/`)를 부를 때 싣는 `Authorization: Bearer <토큰>` 이다. 토큰은 `wdc_` 뒤에
`secrets.token_urlsafe(32)` 를 붙인 글이고 서버는 sha256 만 둔다(`token_hash`, `auth._hash` 와 같은 꼴 — 토큰 글의
utf-8 바이트 sha256 16진). 판 F 가 서명 열쇠를 이 값에서 끌어내고, 콘솔은 평문 토큰에서 같은 값을 계산한다.

- 포털 「내 연결 토큰」에서 이름표(예 「타워」)를 적고 발급하면 평문을 **그 응답에 한 번만** 보인다. 한 사람이 PC 마다
  따로 가지며 살아 있는 것은 열 개까지다.
- 목록은 이름표·만든 때·마지막 사용(1분에 한 번 갱신)·마지막 판(`last_version`)을 보이고 **해시는 싣지 않는다**.
- 폐기는 `revoked_at` 을 박고 곧바로 401 이다. 커밋 뒤 `relay.on_token_revoked(token_id)` 를 부른다.
- 조회는 토큰 해시와 사람 켜짐을 한 질의로 잰다 — 사람이 꺼지면 그 사람의 토큰은 모두 곧바로 닫힌다."""
import datetime as _dt
import hashlib
import hmac
import secrets

import tracker

from server import db, relay

PREFIX = "wdc_"
MAX_PER_PERSON = 10
LABEL_MAX = 40
TOUCH_SECONDS = 60
VERSION_MAX = 32


class TooMany(ValueError):
    """살아 있는 토큰이 이미 `MAX_PER_PERSON` 개다."""


def token_hash(token):
    """토큰 글의 utf-8 바이트 sha256 16진 — `auth._hash` 와 같은 꼴."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _clean_label(label):
    label = " ".join(str(label or "").split())
    if not label:
        raise ValueError("이름표가 비었다 — 토큰을 쓸 PC 이름을 적어라(예: 타워)")
    if len(label) > LABEL_MAX:
        raise ValueError(f"이름표는 {LABEL_MAX}자까지다")
    return label


def issue(conn, user_id, label):
    """`user_id` 의 토큰을 새로 낸다 → `(토큰 id, 평문 토큰)`. 평문은 이 한 번뿐이다. 켜진 사람(아이디 있음)만 되고,
    살아 있는 토큰이 이미 열 개면 `TooMany`."""
    label = _clean_label(label)
    token = PREFIX + secrets.token_urlsafe(32)
    with db.tx(conn):
        who = conn.execute("SELECT 1 FROM user WHERE id=? AND kind='person' AND disabled=0 AND github_login<>''",
                           (user_id,)).fetchone()
        if who is None:
            raise ValueError(f"토큰을 낼 수 있는 사람이 아니다: {user_id}")
        live = conn.execute("SELECT COUNT(*) FROM conn_token WHERE user_id=? AND revoked_at=''",
                            (user_id,)).fetchone()[0]
        if live >= MAX_PER_PERSON:
            raise TooMany(f"살아 있는 연결 토큰이 이미 {MAX_PER_PERSON}개다 — 안 쓰는 것을 먼저 거둬라")
        cur = conn.execute("INSERT INTO conn_token(user_id, label, token_hash, created) VALUES (?, ?, ?, ?)",
                           (user_id, label, token_hash(token), tracker._now()))
        tid = cur.lastrowid
    return tid, token


def lookup(conn, token):
    """토큰 → `{"id", "user_id", "login", "label", "token_hash"}` 또는 None. 빈 값·접두 밖·모르는 토큰·폐기된 것·
    주인이 꺼진(또는 아이디 없는) 것은 None(fail-closed)."""
    if not isinstance(token, str) or not token.startswith(PREFIX) or token == PREFIX:
        return None
    digest = token_hash(token)
    row = conn.execute(
        "SELECT t.id, t.user_id, u.github_login AS login, t.label, t.token_hash FROM conn_token t"
        " JOIN user u ON u.id = t.user_id"
        " WHERE t.token_hash=? AND t.revoked_at='' AND u.disabled=0 AND u.kind='person' AND u.github_login<>''",
        (digest,)).fetchone()
    if row is None or not hmac.compare_digest(row["token_hash"], digest):
        return None
    return dict(row)


def touch(conn, token_id, version=""):
    """인증 뒤 한 번 — `last_version` 은 바뀌면 적고, `last_used` 는 1분에 한 번 고친다. 그것만의 짧은 쓰기다."""
    version = str(version or "")[:VERSION_MAX]
    row = conn.execute("SELECT last_used, last_version FROM conn_token WHERE id=?", (token_id,)).fetchone()
    if row is None:
        return
    now = tracker._now()
    stale = not row["last_used"] or row["last_used"] < _minus(now, TOUCH_SECONDS)
    if not stale and row["last_version"] == version:
        return
    with db.tx(conn):
        conn.execute("UPDATE conn_token SET last_used=?, last_version=? WHERE id=?",
                     (now if stale else row["last_used"], version, token_id))


def _minus(stamp, seconds):
    t = _dt.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S") - _dt.timedelta(seconds=seconds)
    return t.strftime("%Y-%m-%dT%H:%M:%S")


def list_for(conn, user_id, *, include_revoked=False):
    """그 사람의 토큰 목록(id 순) — **해시와 평문은 싣지 않는다**."""
    sql = ("SELECT id, label, created, last_used, last_version, revoked_at FROM conn_token WHERE user_id=?"
           + ("" if include_revoked else " AND revoked_at=''") + " ORDER BY id")
    return [dict(r) for r in conn.execute(sql, (user_id,))]


def revoke(conn, user_id, token_id):
    """`user_id` 의 토큰 `token_id` 를 폐기한다 — 처음 폐기했으면 True(커밋 뒤 `relay.on_token_revoked`), 남의 것·없는
    것·이미 폐기된 것은 False. 박힌 시각은 덮지 않는다."""
    with db.tx(conn):
        cur = conn.execute("UPDATE conn_token SET revoked_at=? WHERE id=? AND user_id=? AND revoked_at=''",
                           (tracker._now(), token_id, user_id))
    if cur.rowcount > 0:
        relay.on_token_revoked(token_id)
        return True
    return False
