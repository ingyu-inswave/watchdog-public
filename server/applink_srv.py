"""앱 받는 링크(이슈 #20594 판 5, 설계서 `2026-12-23-mobile-app-p5-20594-design.md` 3절) — 팀 서버에 로그인하지 않는 사람에게 앱 파일을 건네는 7일짜리 주소.

포털에 로그인한 사람이 만들고, 받는 사람은 로그인 없이 `/app/l/<열쇠>` 를 연다. 링크가 여는 것은 지금 주는 앱 파일 하나뿐이다.

- **열쇠**는 `wdl_` 뒤에 `secrets.token_urlsafe(24)` 를 붙인 글이고 표 `app_link` 엔 sha256 만 둔다. 평문은 `create` 의 반환값 한 번뿐이다.
  예외 글에도 싣지 않고, 요청 로그는 `app.log_path` 가 지운다.
- **산 링크**는 끄지 않았고(`off_at`) 기한(`expires`)이 남았고 만든 사람이 켜져 있는 것이다. 한 사람이 10개까지 만들고, 넘으면 오래된 것을 말없이
  끄지 않고 `TooMany` 다 — 이미 건넨 링크가 까닭 없이 죽지 않게. 사람을 끄면(`people_srv.set_disabled`) 그 사람의 링크도 꺼져, 다시 켜도 안 산다.
- **`n`·`last_at`** 은 앱 파일을 처음부터 내려받은 수와 때다(`used`). 화면을 연 것과 끊긴 받기를 이은 것은 세지 않는다(`server/appget.py`).

일지에 싣지 않는다. 시각은 `tracker._now()` 글이다."""
import hashlib
import hmac
import re
import secrets
import time

import tracker

from server import db

PREFIX = "wdl_"
KEY_RE = re.compile(r"wdl_[A-Za-z0-9_-]{32}")      # token_urlsafe(24) 는 32자다. ASCII 만 — 해시 앞에서 거른다
LIFE_DAYS = 7                                      # 링크 수명(안전 막이라 설정이 아니다)
MAX_PER_PERSON = 10                                # 사람마다 산 링크
KEEP_DAYS = 30                                     # 죽은 행을 남겨 두는 날수
LABEL_MAX = 40


class TooMany(ValueError):
    """산 링크가 이미 `MAX_PER_PERSON` 개다."""


def _hash(key):
    return hashlib.sha256(key.encode("ascii")).hexdigest()


def _days(n):
    """지금에서 `n` 날 뒤(음수면 앞)의 시각 글 — `tracker._now()` 와 같은 꼴."""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + n * 86400))


def clean_label(label):
    """이름표 → 저장할 꼴. 공백을 한 칸으로 접는다. 비어도 된다. `LABEL_MAX` 를 넘거나 DB 에 못 쓰는 글자면 ValueError."""
    out = " ".join(str(label or "").split())
    if len(out) > LABEL_MAX:
        raise ValueError(f"이름표는 {LABEL_MAX}자까지다")
    try:
        out.encode("utf-8")
    except UnicodeEncodeError:                     # 외톨이 대리 문자
        raise ValueError("이름표에 쓸 수 없는 글자가 있다") from None
    return out


def create(conn, user_id, label=""):
    """`user_id` 의 링크를 새로 만든다 → `(링크 id, 평문 열쇠)`. 평문은 이 한 번뿐이다. 켜진 사람(아이디 있음)만 되고(ValueError), 산 링크가 이미
    열 개면 `TooMany`. 죽은 지 30일 지난 행은 누구 것이든 여기서 지운다."""
    label = clean_label(label)
    key = PREFIX + secrets.token_urlsafe(24)
    now, cutoff = tracker._now(), _days(-KEEP_DAYS)
    with db.tx(conn):
        if conn.execute("SELECT 1 FROM user WHERE id=? AND kind='person' AND disabled=0 AND github_login<>''",
                        (user_id,)).fetchone() is None:
            raise ValueError(f"링크를 만들 수 있는 사람이 아니다: {user_id}")
        conn.execute("DELETE FROM app_link WHERE expires<? OR (off_at<>'' AND off_at<?)", (cutoff, cutoff))
        live = conn.execute("SELECT COUNT(*) FROM app_link WHERE user_id=? AND off_at='' AND expires>?",
                            (user_id, now)).fetchone()[0]
        if live >= MAX_PER_PERSON:
            raise TooMany(f"산 링크가 이미 {MAX_PER_PERSON}개다 — 안 쓰는 것을 먼저 꺼라")
        lid = conn.execute("INSERT INTO app_link(user_id, hash, label, created, expires) VALUES (?, ?, ?, ?, ?)",
                           (user_id, _hash(key), label, now, _days(LIFE_DAYS))).lastrowid
    return lid, key


def live_links(conn, user_id):
    """그 사람의 산 링크 `[{id, label, created, expires, last_at, n}]` — 새것부터. 열쇠는 DB 에 없어 다시 보일 수 없다."""
    return [dict(r) for r in conn.execute(
        "SELECT id, label, created, expires, last_at, n FROM app_link WHERE user_id=? AND off_at='' AND expires>?"
        " ORDER BY id DESC", (user_id, tracker._now()))]


def off(conn, user_id, link_id):
    """자기 링크를 끈다 → 껐으면 True. 남의 것, 없는 것, 이미 꺼진 것은 False 이고 아무것도 안 쓴다."""
    with db.tx(conn):
        cur = conn.execute("UPDATE app_link SET off_at=? WHERE id=? AND user_id=? AND off_at=''",
                           (tracker._now(), link_id, user_id))
    return cur.rowcount == 1


def lookup(conn, key):
    """열쇠 글 → 산 링크 `{id, user_id, label, created, expires, login, name}` 또는 None. 꼴이 틀린 것, 모르는 것, 기한이 지난 것, 꺼진 것, 만든
    사람이 꺼졌거나 지워진 것이 모두 None 이다(어느 쪽인지 가르지 않는다)."""
    if not isinstance(key, str) or KEY_RE.fullmatch(key) is None:
        return None
    digest = _hash(key)
    row = conn.execute(
        "SELECT l.id, l.user_id, l.label, l.created, l.expires, l.hash, u.github_login AS login, u.name AS name"
        " FROM app_link l JOIN user u ON u.id = l.user_id"
        " WHERE l.hash=? AND l.off_at='' AND l.expires>? AND u.kind='person' AND u.disabled=0 AND u.github_login<>''",
        (digest, tracker._now())).fetchone()
    if row is None or not hmac.compare_digest(row["hash"], digest):
        return None
    return {k: row[k] for k in ("id", "user_id", "label", "created", "expires", "login", "name")}


def used(conn, link_id):
    """앱 파일을 처음부터 내려받기 시작했다 — 수와 때를 적는다. DB 가 바쁘면 이 한 줄 때문에 내려받기를 막지 않고 넘긴다."""
    try:
        with db.tx(conn):
            conn.execute("UPDATE app_link SET n=n+1, last_at=? WHERE id=?", (tracker._now(), link_id))
    except db.DbBusy:
        pass
