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
여기 붙는다.

**지우기는 잘못 넣은 사람만 한다**(이슈 #20104) — 한 번도 로그인하지 않았고 연결 토큰도, 서버에 쓴 기록도, 그 아이디를
가리키는 이슈·결정·할 일도 없는 사람이다(`delete_blockers`). 기록이 붙은 사람을 지우면 일지와 이슈의 아이디가 아무도
아닌 이름이 되므로 지우지 않고 끈다. 나 자신·마지막 켜진 사람·마지막 관리자는 지우지 못한다. 지우기의 일지는
`person` `delete` 이고 `also` 가 지우기 **전** 행을 받는다. 이름 고치기(`rename`)는 표시 이름만 바꾼다 — 아이디 오타는
지우고 다시 넣는다."""
import people
import tracker

from server import askfile, db, relay, share


class LastPersonError(ValueError):
    """GitHub 아이디가 묶인 켜진 사람이 이 사람뿐이다 — 끄면 아무도 포털에 못 들어온다."""


class NotSeenError(ValueError):
    """포털에서 꺼진 사람이나 로그인한 적 없는 아이디를 관리자로 정하려 했다 — 잘못 적은 아이디가 하나뿐인 관리자가 되면
    모두가 관리 화면에서 막히고 포털 안에서는 되돌릴 길이 없다. 셸(`watchdog-server user admin`)은 새 서버의 첫 사람 때문에 받는다."""


class NotFound(LookupError):
    """없는 사람(또는 아이디 없는 씨앗 행)."""


class SelfError(ValueError):
    """나 자신을 지우려 했다."""


class InUseError(ValueError):
    """기록이 붙은 사람을 지우려 했다 — `reasons` 에 까닭 글(사람 말)이 든다. 지우지 말고 끈다."""

    def __init__(self, reasons):
        self.reasons = list(reasons)
        super().__init__("기록이 붙어 지울 수 없다 — " + ", ".join(self.reasons) + ". 대신 끈다")


NAME_MAX = 60       # 표시 이름 글자 수 상한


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
                # 폰 앱 허가증도 끈다 — 조회가 사람 켜짐을 재도(`appapi._lookup`) 다시 켰을 때 옛 허가증이 되살아나지 않게(로그인 세션과 같다)
                conn.execute("UPDATE app_permit SET off_at=?, addr='' WHERE user_id=? AND off_at=''", (tracker._now(), user_id))
                conn.execute("UPDATE app_link SET off_at=? WHERE user_id=? AND off_at=''", (tracker._now(), user_id))     # 앱 받는 링크도 같다
            changed = True
        row = get(conn, user_id)
        if changed and also is not None:
            also(conn, row)
    if changed and flag:
        relay.on_person_off(user_id)
    return row


def clean_name(name, login):
    """표시 이름 → 저장할 꼴. 공백을 한 칸으로 접고, 비면 아이디가 이름이다(`people.add` 와 같다). `NAME_MAX` 를 넘으면 ValueError."""
    out = " ".join(str(name or "").split())
    if len(out) > NAME_MAX:
        raise ValueError(f"이름은 {NAME_MAX}자까지다")
    return out or login


def rename(conn, user_id, name, *, also=None):
    """표시 이름을 고친다 → 바뀐 사람 행. 빈 이름은 아이디로 돌아간다. 없는 사람은 `NotFound`, 너무 길면 ValueError.
    이미 그 이름이면 아무것도 쓰지 않고 훅도 부르지 않는다. 아이디는 고치지 않는다 — 잘못 넣은 아이디는 지우고 다시 넣는다."""
    with db.tx(conn):
        me = get(conn, user_id)
        if me is None:
            raise NotFound(f"사람이 없다: {user_id}")
        want = clean_name(name, me["login"])
        if want == me["name"]:
            return me
        conn.execute("UPDATE user SET name=? WHERE id=?", (want, user_id))
        row = get(conn, user_id)
        if also is not None:
            also(conn, row)
    return row


def delete_blockers(conn, user_id):
    """그 사람을 지우면 안 되는 까닭(사람 말 목록) — 비면 지울 수 있다. 지울 수 있는 사람은 **한 번도 로그인하지 않았고
    연결 토큰(거둔 것 포함)도, 서버에 쓴 기록도, 그 아이디를 가리키는 이슈·결정·할 일도 없는** 사람이다 — 잘못 넣은
    아이디가 그렇다. 기록이 붙은 사람은 지우면 일지·이슈의 아이디가 아무도 아닌 이름이 되므로 지우지 않고 끈다.
    마지막 사람·마지막 관리자·나 자신은 여기서 재지 않는다(`delete` 가 따로 잰다)."""
    me = conn.execute("SELECT id, github_login, github_id, last_login FROM user WHERE id=? AND kind='person'"
                      " AND github_login<>''", (user_id,)).fetchone()
    if me is None:
        return []
    login = me["github_login"]
    out = []
    if me["last_login"] or me["github_id"] is not None:
        out.append("로그인한 적이 있다")
    n = conn.execute("SELECT COUNT(*) FROM conn_token WHERE user_id=?", (user_id,)).fetchone()[0]
    if n:
        out.append(f"연결 토큰 {n}개를 받았다")
    n = conn.execute("SELECT COUNT(*) FROM team_change WHERE by_user=?", (user_id,)).fetchone()[0]
    if n:
        out.append(f"서버에 쓴 기록 {n}건이 있다")
    n = conn.execute(
        "SELECT COUNT(*) FROM issue WHERE assignee=? COLLATE NOCASE OR created_login=? COLLATE NOCASE"
        " OR closed_login=? COLLATE NOCASE", (login, login, login)).fetchone()[0]
    if n:
        out.append(f"이슈 {n}건이 이 아이디를 담당·작성자로 가리킨다")
    n = conn.execute("SELECT COUNT(*) FROM issue_decision WHERE answered_login=? COLLATE NOCASE",
                     (login,)).fetchone()[0]
    n += conn.execute("SELECT COUNT(*) FROM human_todo WHERE done_login=? COLLATE NOCASE", (login,)).fetchone()[0]
    if n:
        out.append(f"결정·할 일 {n}건에 이 아이디가 남았다")
    n = conn.execute("SELECT COUNT(*) FROM ask WHERE from_login=? COLLATE NOCASE OR to_login=? COLLATE NOCASE",
                     (login, login)).fetchone()[0]
    if n:
        out.append(f"팀원 요청 {n}건에 물은 사람이나 받은 사람으로 남았다")
    return out


def delete(conn, user_id, *, me, also=None):
    """사람을 지운다 → 지운 사람 행(지우기 전 값). `me` 는 지우는 사람의 id 다.
    없는 사람은 `NotFound`, 나 자신은 `SelfError`, 기록이 붙은 사람은 `InUseError`(`delete_blockers`), 켜진 마지막 사람은
    `LastPersonError`, 마지막 관리자는 `people.LastAdminError`. 검사와 쓰기가 한 트랜잭션이다.
    `also(conn, row)` 는 지우기 **전** 행을 받는다 — 변경 일지(`person` `delete`)가 여기 붙는다. 그 사람의 미리보기 공유(`share.drop_person`)도 같은 트랜잭션에서 지운다."""
    with db.tx(conn):
        row = get(conn, user_id)
        if row is None:
            raise NotFound(f"사람이 없다: {user_id}")
        if user_id == me:
            raise SelfError("나 자신은 지울 수 없다")
        reasons = delete_blockers(conn, user_id)
        if reasons:
            raise InUseError(reasons)
        if not row["disabled"] and live_count(conn, excluding=user_id) == 0:
            raise LastPersonError("GitHub 아이디가 묶인 켜진 사람이 이 사람뿐이다 — 지우면 아무도 못 들어온다")
        people.guard_last_admin(conn, user_id, "마지막 관리자는 지울 수 없다")
        if also is not None:
            also(conn, row)
        for table in ("login_session", "op_seen", "relay_grant", "app_permit", "app_link"):     # 로그인한 적 없으면 비었지만 남김없이
            conn.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))
        bodies = [r[0] for r in conn.execute("SELECT id FROM ask_file WHERE owner_id=?", (user_id,))]
        for table in ("ask_draft", "ask_file"):                       # 그 사람의 안 나간 글과 올린 파일 줄(본문은 커밋 뒤에 지운다)
            conn.execute(f"DELETE FROM {table} WHERE owner_id=?", (user_id,))
        share.drop_person(conn, user_id)      # 주인이거나 받는 사람인 미리보기 공유(같은 tx 안)
        conn.execute("DELETE FROM user WHERE id=?", (user_id,))
    askfile.remove_bodies(bodies)          # 지운 것이 커밋된 뒤에 — 못 지운 쓰기가 가리키던 본문을 먼저 지우지 않는다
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
