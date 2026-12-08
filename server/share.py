"""미리보기 공유 — 주인이 등록한 `/show/<열쇠>/` 하나를 한 사람·팀·로그인 없는 링크에 여는 장부(이슈 #20059 판 4).

표 `relay_share`(서버 DB) 한 행이 공유 하나다. 시각(`expires`·`created`·`last_opened`)은 epoch 초다.

- **종류** `person`(받는 사람 하나, `to_user`)·`team`(켜진 팀원 모두)·`link`(로그인 없이 `link` 값을 아는 사람 — 기한 1·7일, 쓰기 없음).
  `link` 는 `secrets.token_hex(16)` 이고 평문으로 둔다 — 목록에서 주소를 다시 보여야 하고, 7일이면 죽으며, DB 를 읽는 사람은 이미 전부를 읽는다.
- **fail-closed** — 읽기(`for_viewer`·`by_link`·`alive`)는 DB 를 못 열거나 오류가 나면 None·False 다(닫힘 쪽). 주인이 꺼졌거나 받는 사람이
  꺼졌으면 산 공유가 아니다. 공유 열쇠와 링크 값은 어디에도 로그로 남기지 않는다(이 모듈은 아무것도 출력하지 않는다).
- **쓰기**는 부르는 쪽의 `conn`(`db.connect()`)에 `db.tx` 로 한다. `drop_person` 처럼 `people_srv.delete` 의 트랜잭션 **안**에서도 부르는 함수는
  이미 열린 `tx` 를 알아보고 그대로 쓴다(`tx` 는 중첩을 거절한다). 요청마다 부르는 읽기·`touch` 는 `webauth._light_connect()` 로 열고 닫는다.
- 변경 일지(`team_change`)에는 행을 남기지 않는다 — 공유는 서버만 아는 상태다.

`relay` 가 이 모듈을 싣고 `webauth` 가 `relay` 를 싣는다. 그래서 `webauth` 는 `from server import webauth` 꼴로 싣고 **속성은 부를 때만 읽는다**
(`server/relay.py` 머리의 고리 규칙)."""
import contextlib
import re
import secrets
import sqlite3

import relayproto

from server import db, webauth

KIND_PERSON, KIND_TEAM, KIND_LINK = "person", "team", "link"
KINDS = (KIND_PERSON, KIND_TEAM, KIND_LINK)
DAYS = {"person": (1, 7, 30), "team": (1, 7, 30), "link": (1, 7)}
DEFAULT_DAYS = {"person": 7, "team": 7, "link": 1}

KEY_RE = re.compile(r"[0-9a-f]{32}")
LINK_RE = KEY_RE        # 꼴이 같을 뿐 다른 값이다 — 미리보기 열쇠는 콘솔이 짓고 링크 값은 `add` 가 짓는다
PATH_MAX = 300
NAME_MAX = 80
NO_NAME = "이름 없음"
TOUCH_SEC = 60          # 마지막으로 연 시각을 이 초 안에는 다시 쓰지 않는다
DAY_SEC = 86400


class Bad(ValueError):
    """공유를 만들 수 없는 까닭 — 메시지가 사람이 읽을 글이다."""


_COLS = ("s.id AS id, s.owner_id AS owner_id, s.show_key AS show_key, s.path AS path, s.name AS name, s.kind AS kind,"
         " s.to_user AS to_user, s.link AS link, s.can_write AS can_write, s.expires AS expires, s.created AS created,"
         " s.last_opened AS last_opened, o.github_login AS owner_login")
# 주인이 켜진 사람이어야 산 공유다 — 꺼진 사람의 공유는 행이 남아 있어도 안 열린다.
_FROM = "relay_share s JOIN user o ON o.id=s.owner_id AND o.kind='person' AND o.disabled=0"


@contextlib.contextmanager
def _write(conn):
    """쓰기 트랜잭션 — 이미 `db.tx` 안이면 그대로 쓴다(그 바깥이 커밋하고 버린다)."""
    if getattr(conn, "_tx_depth", 0):
        yield conn
    else:
        with db.tx(conn):
            yield conn


def _row(r):
    return dict(r) if r is not None else None


def clean_name(name):
    """목록에 서는 이름 — 제어 문자를 빼고 빈칸을 접고 80자로 자른다. 비면 「이름 없음」."""
    out = " ".join("".join(c for c in str(name or "") if c.isprintable() or c.isspace()).split())[:NAME_MAX]
    return out.strip() or NO_NAME


def check_target(key, path):
    """열쇠와 첫 경로의 꼴 — 틀리면 `Bad`. 확인 화면도 링크를 짓기 전에 이것으로 잰다(주소로 온 글이다)."""
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        raise Bad("미리보기 열쇠 꼴이 아니다")
    if not isinstance(path, str) or len(path) > PATH_MAX:
        raise Bad(f"경로는 {PATH_MAX}자까지다")
    if any(not (0x21 <= ord(c) <= 0x7e) for c in path):
        raise Bad("경로에 공백·제어 문자·영문 밖 글자를 쓸 수 없다")
    prefix = f"/show/{key}/"
    if not relayproto.under_prefix(prefix + path, prefix):
        raise Bad("경로가 미리보기 앞부분을 벗어난다")


def _live_person(conn, user_id):
    return conn.execute("SELECT 1 FROM user WHERE id=? AND kind='person' AND github_login<>'' AND disabled=0",
                        (user_id,)).fetchone() is not None


def add(conn, owner_id, *, key, path, name, kind, to_user, days, write, now):
    """공유 하나를 더한다 → 행(dict, `owner_login`·`replaced` 포함). 꼴 밖이면 `Bad`.

    같은 주인·열쇠·종류·받는 사람의 행이 이미 있으면 새 행을 만들고 옛 행을 지운다(기한과 쓰기를 고치는 길) — 지운 번호는
    `replaced`. 기한 지난 행은 모두 지운다. 주인도 받는 사람처럼 켜진 사람이어야 한다 — 세션을 확인하고 폼을 읽는 사이에 꺼진 주인의
    행이 남으면 다시 켤 때 되살아난다."""
    check_target(key, path)
    if kind not in KINDS:
        raise Bad("공유 종류는 사람·팀·링크 중 하나다")
    if isinstance(days, bool) or not isinstance(days, int) or days not in DAYS[kind]:
        raise Bad("기한은 " + "·".join(f"{d}일" for d in DAYS[kind]) + " 중 하나다")
    if write and kind == KIND_LINK:
        raise Bad("로그인 없는 링크는 쓰기를 허용할 수 없다")
    now = int(now)
    link = None
    if kind == KIND_PERSON:
        if isinstance(to_user, bool) or not isinstance(to_user, int):
            raise Bad("받는 사람을 골라야 한다")
        if to_user == owner_id:
            raise Bad("나 자신에게는 공유할 수 없다")
    else:
        to_user = None
        if kind == KIND_LINK:
            link = secrets.token_hex(16)
    with _write(conn):                                # 두 사람 다 쓰기 잠금을 쥔 채 잰다 — 재고 쓰는 사이에 꺼지지 않는다
        if not _live_person(conn, owner_id):
            raise Bad("공유하는 사람이 없거나 꺼져 있다")
        if kind == KIND_PERSON and not _live_person(conn, to_user):
            raise Bad("받는 사람이 없거나 꺼져 있다")
        conn.execute("DELETE FROM relay_share WHERE expires<=?", (now,))
        replaced = [r[0] for r in conn.execute(
            "SELECT id FROM relay_share WHERE owner_id=? AND show_key=? AND kind=? AND to_user IS ?"
            " ORDER BY id", (owner_id, key, kind, to_user))]
        if replaced:
            conn.execute("DELETE FROM relay_share WHERE owner_id=? AND show_key=? AND kind=? AND to_user IS ?",
                         (owner_id, key, kind, to_user))
        cur = conn.execute(
            "INSERT INTO relay_share(owner_id, show_key, path, name, kind, to_user, link, can_write, expires, created)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (owner_id, key, path, clean_name(name), kind, to_user, link, 1 if write else 0, now + days * DAY_SEC, now))
        row = _row(conn.execute(f"SELECT {_COLS} FROM relay_share s LEFT JOIN user o ON o.id=s.owner_id"
                                " WHERE s.id=?", (cur.lastrowid,)).fetchone())
    row["replaced"] = replaced
    return row


def _read(sql, args):
    """요청마다 부르는 읽기 — 가벼운 연결로 열고, 어떤 DB 오류든 None(닫힘 쪽)이다."""
    try:
        conn = webauth._light_connect()
    except sqlite3.Error:
        return None
    try:
        return conn.execute(sql, args).fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def for_viewer(owner_login, key, viewer_id, now):
    """주인(`owner_login`, 대소문자 무시)의 그 열쇠 미리보기를 `viewer_id` 가 열 수 있는 공유 한 행 — 없으면 None.
    사람·팀 공유만 본다(링크는 `by_link`). 여럿이면 쓰기 되는 것, 늦게 끝나는 것 먼저."""
    if not (isinstance(owner_login, str) and owner_login and isinstance(key, str) and KEY_RE.fullmatch(key)):
        return None
    if isinstance(viewer_id, bool) or not isinstance(viewer_id, int):
        return None
    return _row(_read(
        f"SELECT {_COLS} FROM {_FROM}"
        " JOIN user v ON v.id=? AND v.kind='person' AND v.disabled=0"
        " WHERE o.github_login=? COLLATE NOCASE AND s.show_key=? AND s.expires>?"
        " AND (s.kind='team' OR (s.kind='person' AND s.to_user=v.id))"
        " ORDER BY s.can_write DESC, s.expires DESC, s.id DESC LIMIT 1",
        (viewer_id, owner_login, key, int(now))))


def by_link(link, now):
    """로그인 없는 링크 값의 산 공유 한 행 — 없거나 꼴 밖이거나 링크 종류가 아니면 None."""
    if not isinstance(link, str) or not LINK_RE.fullmatch(link):
        return None
    return _row(_read(f"SELECT {_COLS} FROM {_FROM} WHERE s.link=? AND s.kind='link' AND s.expires>?",
                      (link, int(now))))


def alive(share_id, now):
    """그 번호의 공유가 아직 산 것인가 — 행이 있고, 기한 안이고, 주인이 켜져 있고, 사람 공유면 받는 사람도 켜져 있다."""
    if isinstance(share_id, bool) or not isinstance(share_id, int):
        return False
    row = _read(
        "SELECT 1 FROM relay_share s JOIN user o ON o.id=s.owner_id AND o.kind='person' AND o.disabled=0"
        " WHERE s.id=? AND s.expires>?"
        " AND (s.kind<>'person' OR EXISTS (SELECT 1 FROM user r WHERE r.id=s.to_user AND r.disabled=0))",
        (share_id, int(now)))
    return row is not None


def list_for(conn, owner_id, now):
    """내가 낸 산 공유 목록(dict) — 새것부터. 받는 사람의 `to_login`·`to_name` 을 붙인다(사람 공유가 아니면 None)."""
    return [dict(r) for r in conn.execute(
        f"SELECT {_COLS}, t.github_login AS to_login, t.name AS to_name FROM relay_share s"
        " LEFT JOIN user o ON o.id=s.owner_id LEFT JOIN user t ON t.id=s.to_user"
        " WHERE s.owner_id=? AND s.expires>? ORDER BY s.id DESC", (owner_id, int(now)))]


def remove(conn, owner_id, share_id):
    """내 공유 하나를 지운다 → 지운 행. 남의 것·없는 번호는 None 이고 아무것도 안 지운다."""
    with _write(conn):
        row = _row(conn.execute(f"SELECT {_COLS} FROM relay_share s LEFT JOIN user o ON o.id=s.owner_id"
                                " WHERE s.id=? AND s.owner_id=?", (share_id, owner_id)).fetchone())
        if row is not None:
            conn.execute("DELETE FROM relay_share WHERE id=?", (share_id,))
    return row


def drop_person(conn, user_id):
    """그 사람이 주인이거나 받는 사람인 공유를 모두 지운다 → 지운 번호(작은 순). 팀·링크는 주인일 때만 걸린다.
    `people_srv.delete` 의 트랜잭션 안에서도, 혼자서도 부른다."""
    with _write(conn):
        ids = [r[0] for r in conn.execute(
            "SELECT id FROM relay_share WHERE owner_id=? OR to_user=? ORDER BY id", (user_id, user_id))]
        if ids:
            conn.execute("DELETE FROM relay_share WHERE owner_id=? OR to_user=?", (user_id, user_id))
    return ids


def touch(share_id, now):
    """마지막으로 연 시각을 `now` 로 쓴다 — 60초 안이면 쓰지 않는다. DB 오류는 삼킨다(기록이 응답을 막지 않는다)."""
    if isinstance(share_id, bool) or not isinstance(share_id, int):
        return
    try:
        conn = webauth._light_connect()
    except sqlite3.Error:
        return
    try:
        conn.execute("UPDATE relay_share SET last_opened=? WHERE id=? AND last_opened<=?",
                     (int(now), share_id, int(now) - TOUCH_SEC))
        conn.commit()
    except sqlite3.Error:
        pass
    finally:
        conn.close()
