"""서버의 사람 — 목록·넣기·끄고 켜기·마지막 사람 보호(이슈 #2294 판 B 3.2).

역할은 하나로 접었다(결정 10) — 서버의 권한은 「켜진 사람인가」 하나이고 `user.role` 칸은 남지만 읽지 않는다.
그래서 콘솔의 「마지막 관리자는 내릴 수 없다」(`people._guard_last_admin`)는 여기서 **「GitHub 아이디가 묶인 켜진
사람이 하나뿐이면 끌 수 없다」**가 된다. 목록은 `kind='person' AND github_login<>''` 만 보인다 — `init` 이 끈 씨앗
사람(아이디 없음)과 클로드 행은 안 보인다.

**끄고 켜기는 `people.set_disabled` 를 부르지 않는다.** 그 함수는 안에서 `people._begin`(BEGIN IMMEDIATE)을 열어
`tx()` 안에서는 「트랜잭션 안의 트랜잭션」이다. 대신 `tx()` 안에서 마지막 사람 검사와 쓰기를 날 SQL 로 한다 — 검사와
쓰기가 한 쓰기 트랜잭션이라 두 요청이 동시에 마지막 둘을 꺼도 하나는 거절된다. 끄면 그 사람의 로그인 세션을 지우고
(다시 켜도 옛 쿠키가 살아나지 않는다), 연결 토큰은 조회(`conntoken.lookup`)가 사람 켜짐을 함께 재므로 곧바로 401 이다.
커밋 뒤 `relay.on_person_off(user_id)` 를 부른다.

`also` 인자는 같은 트랜잭션 안에서 바뀐 사람 행을 받아 더 쓸 함수다 — 다음 작업의 변경 일지(`person` `upsert`)가
여기 붙는다."""
import people

from server import db, relay


class LastPersonError(ValueError):
    """GitHub 아이디가 묶인 켜진 사람이 이 사람뿐이다 — 끄면 아무도 포털에 못 들어온다."""


class NotFound(LookupError):
    """없는 사람(또는 아이디 없는 씨앗 행)."""


def list_people(conn):
    """포털 사람 목록 — 아이디가 있는 사람만 id 순. 토큰·세션 값은 싣지 않는다."""
    return [dict(r) for r in conn.execute(
        "SELECT id, github_login AS login, name, disabled, created, last_login FROM user"
        " WHERE kind='person' AND github_login<>'' ORDER BY id")]


def get(conn, user_id):
    r = conn.execute("SELECT id, github_login AS login, name, disabled, created, last_login FROM user"
                     " WHERE id=? AND kind='person' AND github_login<>''", (user_id,)).fetchone()
    return dict(r) if r is not None else None


def by_login(conn, login):
    r = people.by_login(conn, login)
    return get(conn, r["id"]) if r is not None and r["github_login"] else None


def add(conn, login, *, name="", also=None):
    """사람을 넣는다(숫자 id 는 첫 로그인이 묶는다) → 새 사람 행. 꼴 밖 아이디는 ValueError, 같은 아이디(대소문자 무시)가
    있으면 `people.DuplicateError`."""
    with db.tx(conn):
        uid = people.add(conn, login, name=name)
        row = get(conn, uid)
        if also is not None:
            also(conn, row)
    return row


def live_count(conn, *, excluding=None):
    """GitHub 아이디가 묶인 켜진 사람 수 — `excluding` 은 세기에서 뺄 사람 id."""
    return conn.execute(
        "SELECT COUNT(*) FROM user WHERE kind='person' AND disabled=0 AND github_login<>'' AND id IS NOT ?",
        (excluding,)).fetchone()[0]


def set_disabled(conn, user_id, flag, *, also=None):
    """사람을 끄거나 켠다 → 바뀐 사람 행. 마지막 켜진 사람을 끄면 `LastPersonError`, 없는 사람은 `NotFound`.
    이미 그 상태면 아무것도 쓰지 않고 훅도 부르지 않는다."""
    changed = False
    with db.tx(conn):
        me = conn.execute("SELECT id, disabled FROM user WHERE id=? AND kind='person' AND github_login<>''",
                          (user_id,)).fetchone()
        if me is None:
            raise NotFound(f"사람이 없다: {user_id}")
        want = 1 if flag else 0
        if me["disabled"] != want:
            if want and live_count(conn, excluding=user_id) == 0:
                raise LastPersonError("GitHub 아이디가 묶인 켜진 사람이 이 사람뿐이다 — 끄면 아무도 못 들어온다")
            conn.execute("UPDATE user SET disabled=? WHERE id=?", (want, user_id))
            if want:
                conn.execute("DELETE FROM login_session WHERE user_id=?", (user_id,))
            changed = True
        row = get(conn, user_id)
        if changed and also is not None:
            also(conn, row)
    if changed and flag:
        relay.on_person_off(user_id)
    return row

