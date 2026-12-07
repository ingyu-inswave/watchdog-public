"""서버의 사람 — 목록·넣기·끄고 켜기·관리자 정하기·마지막 사람과 마지막 관리자 보호(이슈 #2294 판 B 3.2, #20049).

역할(`user.role`)은 포털의 관리 화면 넷만 가른다(이슈 #20049 가 판 B 결정 10 을 뒤집었다) — `can_admin`. API·사외 길·
연결 토큰은 여전히 「켜진 사람인가」 하나다. **관리자가 한 명도 없으면 켜진 사람 모두가 관리자 일을 한다** — 역할을 안
쓰던 서버를 올린 직후나 새로 세운 서버에서 아무도 못 들어가는 순간이 없게 하려는 것이다. 첫 관리자를 정하면 그때부터
갈리고, 마지막 관리자는 내리거나 끌 수 없어(`people.guard_last_admin`) 그 상태로 돌아가지 않는다. 관리자가 없는 동안은
**GitHub 아이디가 묶인 켜진 사람이 하나뿐이면 끌 수 없다**가 지킨다. 목록은 `kind='person' AND github_login<>''` 만 보인다 — `init` 이 끈 씨앗
사람(아이디 없음)과 클로드 행은 안 보인다.

**`people.set_disabled`·`set_role` 을 부르지 않는다.** 그 함수들은 안에서 `people._begin`(BEGIN IMMEDIATE)을 열어
`tx()` 안에서는 「트랜잭션 안의 트랜잭션」이다. 대신 `tx()` 안에서 검사와 쓰기를 한다(역할은 `people.put_role`, 끄기는 날 SQL) — 검사와
쓰기가 한 쓰기 트랜잭션이라 두 요청이 동시에 마지막 둘을 꺼도 하나는 거절된다. 끄면 그 사람의 로그인 세션을 지우고
(다시 켜도 옛 쿠키가 살아나지 않는다), 연결 토큰은 조회(`conntoken.lookup`)가 사람 켜짐을 함께 재므로 곧바로 401 이다.
커밋 뒤 `relay.on_person_off(user_id)` 를 부른다.

`also` 인자는 같은 트랜잭션 안에서 바뀐 사람 행을 받아 더 쓸 함수다 — 다음 작업의 변경 일지(`person` `upsert`)가
여기 붙는다."""
import people

from server import db, relay


class LastPersonError(ValueError):
    """GitHub 아이디가 묶인 켜진 사람이 이 사람뿐이다 — 끄면 아무도 포털에 못 들어온다."""


class NotSeenError(ValueError):
    """포털에서 꺼진 사람이나 로그인한 적 없는 아이디를 관리자로 정하려 했다 — 잘못 적은 아이디가 하나뿐인 관리자가 되면
    모두가 관리 화면에서 막히고 포털 안에서는 되돌릴 길이 없다. 셸(`watchdog-server user admin`)은 새 서버의 첫 사람 때문에 받는다."""


class NotFound(LookupError):
    """없는 사람(또는 아이디 없는 씨앗 행)."""


_COLS = "id, github_login AS login, name, role, disabled, created, last_login"


def _person(row):
    """사람 행 → 화면과 CLI 가 쓰는 dict. 역할 글 대신 `admin`(참·거짓)을 싣는다."""
    out = dict(row)
    out["admin"] = people.is_admin(row)
    del out["role"]
    return out


def list_people(conn):
    """포털 사람 목록 — 아이디가 있는 사람만 id 순. 토큰·세션 값은 싣지 않는다."""
    return [_person(r) for r in conn.execute(
        f"SELECT {_COLS} FROM user WHERE kind='person' AND github_login<>'' ORDER BY id")]


def get(conn, user_id):
    r = conn.execute(f"SELECT {_COLS} FROM user WHERE id=? AND kind='person' AND github_login<>''",
                     (user_id,)).fetchone()
    return _person(r) if r is not None else None


def by_login(conn, login):
    r = people.by_login(conn, login)
    return get(conn, r["id"]) if r is not None and r["github_login"] else None


def can_be_named(person):
    """포털에서 관리자로 정할 수 있는 사람인가 — 켜져 있고 한 번은 로그인했다."""
    return bool(person["last_login"]) and not person["disabled"]


def admin_logins(conn):
    """로그인할 수 있는 관리자(켜졌고 아이디가 있는)의 아이디, id 순. 비면 아직 아무도 정하지 않았다."""
    return [p["login"] for p in list_people(conn) if p["admin"] and not p["disabled"]]


def can_admin(conn, user_id):
    """그 사람이 관리 화면(팀 레포·프로젝트·설정·사람)을 쓰나 — 켜진 관리자이거나, 관리자가 한 명도 없을 때의 켜진 사람."""
    me = get(conn, user_id)
    if me is None or me["disabled"]:
        return False
    return me["admin"] or people.login_admin_count(conn) == 0


def add(conn, login, *, name="", admin=False, also=None):
    """사람을 넣는다(숫자 id 는 첫 로그인이 묶는다) → 새 사람 행. `admin` 이면 관리자로 넣는다. 꼴 밖 아이디는 ValueError, 같은 아이디(대소문자 무시)가
    있으면 `people.DuplicateError`."""
    with db.tx(conn):
        uid = people.add(conn, login, name=name, role="admin" if admin else "member")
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
    """사람을 끄거나 켠다 → 바뀐 사람 행. 마지막 켜진 사람을 끄면 `LastPersonError`, 마지막 관리자를 끄면
    `people.LastAdminError`, 없는 사람은 `NotFound`.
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
            if want:
                people.guard_last_admin(conn, user_id, "마지막 관리자는 끌 수 없다")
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


def set_admin(conn, user_id, flag, *, seen_only=False, also=None):
    """관리자로 정하거나 내린다 → 바뀐 사람 행. 마지막 관리자를 내리면 `people.LastAdminError`, 없는 사람은 `NotFound`.
    `seen_only` 면 켜져 있고 한 번은 로그인한 사람만 관리자로 정한다(`NotSeenError`) — 포털이 쓴다.
    이미 그 상태면 아무것도 쓰지 않고 훅도 부르지 않는다. 로그인 세션과 연결 토큰은 그대로다(다음 요청부터 새 역할로 잰다)."""
    with db.tx(conn):
        me = get(conn, user_id)
        if me is None:
            raise NotFound(f"사람이 없다: {user_id}")
        if me["admin"] == bool(flag):
            return me
        if flag and seen_only and not can_be_named(me):
            raise NotSeenError("켜져 있고 한 번은 로그인한 사람만 관리자로 정할 수 있다 — "
                               f"{me['login']} 은(는) {'꺼져 있다' if me['disabled'] else '아직 로그인한 적이 없다'}")
        people.put_role(conn, user_id, "admin" if flag else "member")
        row = get(conn, user_id)
        if also is not None:
            also(conn, row)
    return row
