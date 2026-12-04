"""사람·실행기·권한 표·사람 설정 — 팀 콘솔 P3(이슈 #1157)의 핵심 모듈.

표(`user`·`executor`·`user_setting`)와 씨앗은 `tracker` 가 만든다. 이 모듈은 그 표를 읽고 쓰는 함수와
권한 표 `PERMS` 만 가진다. 아직 아무도 부르지 않는다(인증 `auth.py` 가 다음 태스크에서 부른다).

- **`auth` 를 import 하지 않는다.** `auth` 가 이 모듈을 import 하므로 되돌아오는 간선이 생긴다.
  주체(`principal`)는 `.user_id`(int | None)와 `.role`('admin' | 'member' | '') 만 가진 객체로 받는다.
- **비밀값은 sha256 만 둔다.** 실행기 토큰 평문은 `executor_new` 가 한 번 돌려주고 끝이다.
- **저장소 키 리터럴·개인 경로·개인 이름을 두지 않는다.** 클로드 행은 `kind = 'claude'` 로 찾고,
  개인 사람은 `kind = 'person'` 의 가장 작은 id 다.
"""
import hashlib
import hmac
import re
import secrets
import sqlite3

import config
import tracker

LOGIN_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")   # GitHub 아이디 꼴
ROLES = ("admin", "member")

TOKEN_PREFIX = "wde_"          # 실행기 토큰. 로그인 세션 토큰 `wds_` 와 접두로 갈린다

class DuplicateError(ValueError):
    """이미 허용 목록에 있는 아이디 — API 가 409 로 낸다."""


class LastAdminError(ValueError):
    """로그인할 수 있는 마지막 관리자를 내리거나 끄려는 시도 — 팀 콘솔에 아무도 관리자로 못 들어오는 상태가 된다(R23)."""


# 권한 — 동작 이름 -> 필요한 최소 역할(상위 설계 5절 표를 데이터로). 라우트마다 역할 문자열을
# 비교하지 않고 `can`(과 `auth.require`)이 이 표 하나만 본다. 표 밖 동작은 KeyError 라 오타를 그물이 잡는다.
PERMS = {
    "view": "member", "issue.write": "member", "decision.answer": "member",
    "log.write": "member", "launch.own": "member", "merge.request": "member",
    "executor.own": "member",            # 자기 실행기 토큰 발급·폐기·기본 고르기
    "settings.own": "member",            # 사람 설정(scope=person) 저장 — 팀 설정(`settings.team`)은 바뀐 칸이 있을 때만 관리자
    "repo.admin": "admin", "project.admin": "admin", "maint.toggle": "admin",
    "merge.halt": "admin", "batch.admin": "admin", "settings.team": "admin",
    "people.admin": "admin", "executor.any": "admin",
    "pool.admin": "admin",               # 무인 계정 풀의 계정 켜고 끄기·문턱(이슈 #1163) — 읽기는 `view`
    # 머지 큐 두 단(이슈 #1161, 하위 설계 4 의 8.1). 진입 검사의 몫이고, 누구 큐·누구 제출인지는
    # `can_personal_queue`·`can_cancel_submission` 이 마저 잰다.
    "merge.own": "member",               # 자기 실행기 개인 큐의 정지·해제·자동 승인·확인 불가 풀기, 제출 방법·지금 제출·자기 제출 취소
    "team_merge.admin": "admin",         # 팀 큐 정지·해제·보류·풀기·확인 불가 풀기·손 승인, 남의 제출 취소, 팀 기본 제출 설정
}


# 사람 설정 키(상위 설계 6절) — `pref_get`/`pref_set` 으로만 읽고 쓰는 키의 전수. 팀 모드에서 사람마다
# `user_setting` 에 갈린다. 그 밖의 `setting` 키(`merge.auto`·`launch.*`·`steward.*`·`owner_propose_at`·`cal.*`·
# 멈춤 키·씨앗 표식)는 팀 설정이다. `defaults.Spec.scope` 가 이 표와 같아야 하고 시험(`test_settings_scope`)이 지킨다.
PERSON_KEYS = (
    "hk.map", "hk.enabled",                                   # 단축키
    "notify.quiet_from", "notify.quiet_to", "notify.quiet_last",   # 조용한 시간
    "notify.mute_kinds", "notify.min_prio",                  # 알림 거르기
    "notify.phone_notice", "notify.digest_at",               # 통지 폰 보류·낮 묶음 시각(#1231, 개인 모드만 쓴다)
    "notify.deliver",                                         # 종류별 받는 방식(#1236, 개인 모드만 쓴다)
    "notify.discord_webhook",                                 # 사람별 발송처(팀 모드만)
    "merge.submit_mode", "merge.submit_schedule",             # 제출 방법·시각(저장소 → 값 JSON, 팀 모드만, #1161 R6)
    "code.server_url",                                        # 내 code-server 주소(팀 모드만, #1246)
    "menu.mine",                                              # 내 메뉴 — 고른 화면 경로 배열 JSON(#1647, 개인 모드만 쓴다)
)

# 사람 code-server 주소의 꼴(이슈 #1246) — `http(s)://호스트[:포트][/경로]` 만. 이 값은 그대로 링크(`/o/` 의 302
# Location)가 되므로 `javascript:`·`data:` 같은 스킴이나 따옴표·공백·꺾쇠가 들어오면 안 된다. 실행기 설치
# (`--code-url`), 맥박 받기, 설정 저장 게이트(`defaults`)가 이 하나를 쓴다.
CODE_URL_RE = re.compile(r"https?://(?:[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252})|\[[0-9A-Fa-f:.]{2,45}\])"
                         r"(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~%!$&()*+,;=:@/-]*)?")


def code_url_ok(v):
    """`v` 가 비지 않은 code-server 주소 꼴인가(`CODE_URL_RE` 전체 일치)."""
    return isinstance(v, str) and bool(v) and CODE_URL_RE.fullmatch(v) is not None


# ── 사람 ────────────────────────────────────────────────────────────────────

def personal_user(conn):
    """개인 사람 — `kind='person'` 의 가장 작은 id. 새 DB 의 씨앗이 맨 먼저 넣는 행이다.

    `disabled` 가 지금 모드와 맞는지는 보지 않는다(씨앗은 처음 연 모드로 한 번 정해진다)."""
    return conn.execute("SELECT * FROM user WHERE kind='person' ORDER BY id LIMIT 1").fetchone()


def claude_user(conn):
    """클로드 행 — `kind='claude'`."""
    return conn.execute("SELECT * FROM user WHERE kind='claude' ORDER BY id LIMIT 1").fetchone()


def get(conn, uid):
    return conn.execute("SELECT * FROM user WHERE id=?", (uid,)).fetchone()


def by_github(conn, github_id, login):
    """로그인한 GitHub 계정의 사람 행. 숫자 id 가 묶인 행을 먼저 찾고, 없으면 **아직 숫자 id 가 안
    묶인** 같은 아이디(대소문자 무시)의 행 — 허용 목록에 아이디만 넣어 둔 사람의 첫 로그인이다.
    이미 다른 숫자 id 에 묶인 아이디는 내주지 않는다(아이디를 넘겨받은 남이 그 자리를 못 가지게)."""
    row = None
    if github_id is not None:
        row = conn.execute("SELECT * FROM user WHERE kind='person' AND github_id=?",
                           (github_id,)).fetchone()
    if row is None and login:
        row = conn.execute(
            "SELECT * FROM user WHERE kind='person' AND github_id IS NULL"
            " AND github_login=? COLLATE NOCASE", (login,)).fetchone()
    return row


def bind_github(conn, uid, github_id, login):
    """첫 로그인 때 숫자 id 를 묶고, 아이디가 바뀌었으면 새 아이디로 갱신한다. 숫자 id 나 아이디가
    다른 행의 것이면 ValueError — 남의 자리를 가로채지 못한다. 이미 숫자 id 가 묶인 행을 다른 숫자 id 로
    갈아 끼우는 것도 ValueError(R16 — 묶인 자리는 첫 로그인 한 번으로 굳는다)."""
    mine = conn.execute("SELECT github_id FROM user WHERE id=? AND kind='person'", (uid,)).fetchone()
    if mine is not None and mine["github_id"] is not None and mine["github_id"] != github_id:
        raise ValueError(f"이 사람은 이미 다른 GitHub 계정에 묶여 있다: {uid}")
    other = conn.execute("SELECT id FROM user WHERE github_id=? AND id<>?", (github_id, uid)).fetchone()
    if other is not None:
        raise ValueError(f"이 GitHub 계정은 이미 다른 사람에게 묶여 있다: {github_id}")
    other = conn.execute("SELECT id FROM user WHERE github_login=? COLLATE NOCASE AND id<>?",
                         (login, uid)).fetchone()
    if other is not None:
        raise ValueError(f"이 GitHub 아이디는 이미 다른 사람이 쓴다: {login}")
    cur = conn.execute("UPDATE user SET github_id=?, github_login=? WHERE id=? AND kind='person'",
                       (github_id, login, uid))
    if cur.rowcount == 0:
        conn.rollback()
        raise ValueError(f"사람이 없다: {uid}")
    conn.commit()


def add(conn, login, *, role="member", name=""):
    """허용 목록에 사람을 넣는다(숫자 id 는 첫 로그인이 묶는다). 새 id 를 돌려준다.
    아이디가 꼴 밖이거나 역할이 `ROLES` 밖이거나 같은 아이디(대소문자 무시)가 있으면 ValueError.
    이름을 안 주면 아이디가 이름이다."""
    if not isinstance(login, str) or not LOGIN_RE.fullmatch(login):
        raise ValueError(f"GitHub 아이디 꼴이 아니다: {login!r}")
    if role not in ROLES:
        raise ValueError(f"역할은 {ROLES} 중 하나여야 한다: {role!r}")
    if conn.execute("SELECT 1 FROM user WHERE github_login=? COLLATE NOCASE", (login,)).fetchone():
        raise DuplicateError(f"이미 허용 목록에 있다: {login}")
    cur = conn.execute(
        "INSERT INTO user(kind, github_login, name, role, created) VALUES ('person', ?, ?, ?, ?)",
        (login, name or login, role, tracker._now()))
    conn.commit()
    return cur.lastrowid


def by_login(conn, login):
    """GitHub 아이디(대소문자 무시)의 사람 행. 없으면 None."""
    if not isinstance(login, str) or not login:
        return None
    return conn.execute("SELECT * FROM user WHERE kind='person' AND github_login=? COLLATE NOCASE",
                        (login,)).fetchone()


def login_admin_count(conn, *, excluding=None):
    """팀 모드에서 관리자로 **로그인할 수 있는** 사람 수 — 꺼지지 않았고 GitHub 아이디가 있는 관리자.

    GitHub 아이디가 없는 행(개인 모드 씨앗 「나」)은 팀 모드에서 로그인할 길이 없으니 세지 않는다.
    `excluding` 은 세기에서 뺄 사람 id."""
    return conn.execute(
        "SELECT COUNT(*) FROM user WHERE kind='person' AND role='admin' AND disabled=0"
        " AND github_login<>'' AND id IS NOT ?", (excluding,)).fetchone()[0]


def _guard_last_admin(conn, uid, what):
    """`uid` 가 로그인할 수 있는 관리자이고 그 말고는 없으면 LastAdminError(R23)."""
    me = conn.execute("SELECT role, disabled, github_login FROM user WHERE id=? AND kind='person'",
                      (uid,)).fetchone()
    if me is None or me["role"] != "admin" or me["disabled"] or not me["github_login"]:
        return
    if login_admin_count(conn, excluding=uid) == 0:
        raise LastAdminError(f"{what} — 로그인할 수 있는 관리자가 이 사람뿐이다: {me['github_login']}")


def _begin(conn):
    """검사와 쓰기를 한 쓰기 트랜잭션으로 묶는다 — 마지막 관리자 검사가 동시 요청에 뚫리지 않게
    (두 관리자를 두 요청이 동시에 내리면 둘 다 「다른 관리자가 있다」고 읽는다)."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def set_role(conn, uid, role):
    """역할을 바꾼다. 로그인할 수 있는 마지막 관리자를 멤버로 내리는 것은 LastAdminError(R23)."""
    if role not in ROLES:
        raise ValueError(f"역할은 {ROLES} 중 하나여야 한다: {role!r}")
    _begin(conn)
    try:
        if role != "admin":
            _guard_last_admin(conn, uid, "마지막 관리자는 멤버로 내릴 수 없다")
        cur = conn.execute("UPDATE user SET role=? WHERE id=? AND kind='person'", (role, uid))
        if cur.rowcount == 0:
            raise ValueError(f"사람이 없다: {uid}")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def set_disabled(conn, uid, flag):
    """사람을 끄거나 켠다. 로그인할 수 있는 마지막 관리자를 끄는 것은 LastAdminError(R23).

    끌 때 그 사람의 로그인 세션 행을 지운다(R15) — 다시 켜도 옛 쿠키가 되살아나지 않는다.
    다시 켠 사람은 GitHub 로 새로 로그인한다."""
    _begin(conn)
    try:
        if flag:
            _guard_last_admin(conn, uid, "마지막 관리자는 끌 수 없다")
        cur = conn.execute("UPDATE user SET disabled=? WHERE id=? AND kind='person'",
                           (1 if flag else 0, uid))
        if cur.rowcount == 0:
            raise ValueError(f"사람이 없다: {uid}")
        if flag:
            conn.execute("DELETE FROM login_session WHERE user_id=?", (uid,))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def list_people(conn, *, include_disabled=True):
    """사람(`kind='person'`)만 id 순으로. 클로드 행은 안 든다(`claude_user`)."""
    sql = "SELECT * FROM user WHERE kind='person'"
    if not include_disabled:
        sql += " AND disabled=0"
    return conn.execute(sql + " ORDER BY id").fetchall()


# ── 실행기 ──────────────────────────────────────────────────────────────────

def _hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _fold(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def executor_new(conn, uid, name):
    """주인 `uid` 의 실행기를 만들고 `(executor_id, 평문 토큰)` 을 돌려준다 — 평문은 이 한 번뿐이고
    DB 에는 sha256 만 남는다. id 는 `<주인 아이디>-<이름>` 을 `[a-z0-9-]` 로 접은 값이고, 겹치면
    `-2`·`-3`…(주인 아이디가 없는 사람은 `user<id>`)."""
    owner = conn.execute("SELECT * FROM user WHERE id=? AND kind='person'", (uid,)).fetchone()
    if owner is None:
        raise ValueError(f"사람이 없다: {uid}")
    base = "-".join(p for p in (_fold(owner["github_login"]) or f"user{uid}", _fold(name)) if p)
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    n = 1
    while True:
        eid = base if n == 1 else f"{base}-{n}"
        try:
            conn.execute(
                "INSERT INTO executor(id, user_id, name, token_hash, created) VALUES (?, ?, ?, ?, ?)",
                (eid, uid, name, _hash(token), tracker._now()))
            break
        except sqlite3.IntegrityError:        # id 가 PK — 겹치면 다음 번호(동시 발급도 같은 길로 풀린다)
            n += 1
    conn.commit()
    return eid, token


def executor_revoke(conn, executor_id, *, by):
    """실행기를 폐기한다(`revoked_at` 박기). 처음 폐기했으면 True, 없거나 이미 폐기됐으면 False —
    이미 박힌 시각은 덮지 않는다. `by`(폐기한 사람)는 호출자의 감사 기록 몫이라 표에는 칸이 없다."""
    cur = conn.execute("UPDATE executor SET revoked_at=? WHERE id=? AND revoked_at=''",
                       (tracker._now(), executor_id))
    if cur.rowcount > 0:       # 폐기된 실행기가 누군가의 기본으로 남지 않게
        conn.execute("UPDATE user SET default_executor='' WHERE default_executor=?", (executor_id,))
    conn.commit()
    return cur.rowcount > 0


def executor_by_token(conn, token):
    """토큰의 실행기 행. 빈 값·접두 밖·모르는 토큰·폐기된 것·주인이 꺼진 것은 None(fail-closed).
    씨앗 실행기는 토큰 해시가 비어 있어 어떤 값으로도 열리지 않는다."""
    if not isinstance(token, str) or not token.startswith(TOKEN_PREFIX) or token == TOKEN_PREFIX:
        return None
    digest = _hash(token)
    row = conn.execute(
        "SELECT e.* FROM executor e JOIN user u ON u.id = e.user_id"
        " WHERE e.token_hash=? AND e.token_hash<>'' AND e.revoked_at='' AND u.disabled=0",
        (digest,)).fetchone()
    if row is None or not hmac.compare_digest(row["token_hash"], digest):
        return None
    return row


def executor_get(conn, executor_id):
    return conn.execute("SELECT * FROM executor WHERE id=?", (executor_id,)).fetchone()


def list_executors(conn, *, owner=None):
    """실행기 목록(id 순) — `owner` 가 사람 id 면 그 사람 것만, 없으면 전부. **토큰 해시 칸은 싣지 않는다**
    (토큰 평문은 발급 응답 한 번뿐이고, 목록은 어떤 꼴로도 토큰을 내지 않는다). 주인의 아이디·이름과 그
    주인의 기본 실행기 여부(`is_default`)를 함께 준다."""
    sql = ("SELECT e.id, e.user_id, e.name, e.created, e.revoked_at, e.last_beat,"
           " u.github_login AS owner_login, u.name AS owner_name,"
           " (u.default_executor = e.id) AS is_default"
           " FROM executor e JOIN user u ON u.id = e.user_id")
    args = ()
    if owner is not None:
        sql += " WHERE e.user_id=?"
        args = (owner,)
    return conn.execute(sql + " ORDER BY e.id", args).fetchall()


def can_use_executor(principal, executor_row):
    """실행기는 주인만 쓴다 — 관리자도 남의 것은 못 쓴다(상위 설계 5절). 폐기된 것도 못 쓴다."""
    uid = getattr(principal, "user_id", None)
    if uid is None or executor_row is None:
        return False
    return executor_row["user_id"] == uid and executor_row["revoked_at"] == ""


def set_default_executor(conn, uid, executor_id):
    """`uid` 의 기본 실행기를 고른다. 비운 값("")은 기본 없음. 자기 것이고 폐기 안 된 것만 된다."""
    if executor_id:
        row = conn.execute("SELECT 1 FROM executor WHERE id=? AND user_id=? AND revoked_at=''",
                           (executor_id, uid)).fetchone()
        if row is None:
            raise ValueError(f"고를 수 있는 실행기가 아니다: {executor_id!r}")
    cur = conn.execute("UPDATE user SET default_executor=? WHERE id=? AND kind='person'",
                       (executor_id or "", uid))
    conn.commit()
    if cur.rowcount == 0:
        raise ValueError(f"사람이 없다: {uid}")


# ── 권한 ────────────────────────────────────────────────────────────────────

def is_admin(row):
    """사람 행(`role` 칸을 가진 것)이 관리자인가. 역할 문자열 비교는 이 파일 밖에 두지 않는다 —
    「받을 사람 고르기」처럼 동작이 아니라 **사람 집합**을 가를 때 쓴다(동작 검사는 `can`/`auth.require`)."""
    return row["role"] == "admin"


def can(principal, action):
    """주체가 `action` 을 해도 되는가. 개인 모드는 늘 True(그 사람은 늘 관리자). `PERMS` 밖 동작은
    개인 모드에서도 KeyError — 오타가 개인 모드 시험을 조용히 통과하지 않게."""
    need = PERMS[action]
    if not config.is_team():
        return True
    role = getattr(principal, "role", "")
    if need == "admin":
        return role == "admin"
    return role in ROLES


# 개인 큐 동작(하위 설계 4 의 8.1 표 첫 두 줄과 셋째 줄의 제출 몫). 주인은 모두, 관리자는 남의 큐에 `halt` 만,
# 세션 토큰은 `SESSION_QUEUE_ACTIONS` 만 제 세션의 실행기에. 표 밖 동작은 KeyError — `can` 과 같은 그물이다.
PERSONAL_QUEUE_ACTIONS = frozenset({
    "request", "cancel", "retry", "dismiss",                 # 머지 요청, 요청 취소, `failed` 재시도·치우기
    "halt", "unhalt", "auto", "uncertain_clear",             # 정지·정지 해제, 자동 승인, 확인 불가 풀기
    "submit", "submit_cancel",                               # 「지금 제출」, 자기 제출 취소
})
SESSION_QUEUE_ACTIONS = frozenset({"request", "submit"})    # 세션은 개인 큐 요청과 자기 실행기의 「지금 제출」까지
_NEW_WORK_ACTIONS = frozenset({"request", "submit"})         # 실행기에 새 일을 싣는 동작 — 폐기된 실행기엔 안 된다


def can_personal_queue(principal, executor_row, action):
    """주체가 `executor_row` 실행기의 개인 큐에 `action` 을 해도 되는가(하위 설계 4 의 8.1, 대상 검사).

    개인 모드는 늘 True(`can` 과 같다 — 그 사람은 늘 관리자다). 팀 모드는
    - 주인이면 모두 된다. 다만 폐기된 실행기에 새 일(`request`·`submit`)은 안 된다(`can_use_executor` 와 같은 까닭).
    - 관리자는 남의 큐에 `halt` 만 된다 — 이상한 제출을 쏟아내는 실행기를 세우는 몫이고, 푸는 것은 주인이다.
    - 세션 토큰은 `request`·`submit` 만, 그 세션을 띄운 실행기일 때만 된다(역할 상한이 멤버다).
    - 실행기·서비스 토큰은 사람 몫의 큐 동작을 하지 않는다."""
    if action not in PERSONAL_QUEUE_ACTIONS:
        raise KeyError(action)
    if not config.is_team():
        return True
    uid = getattr(principal, "user_id", None)
    via = getattr(principal, "via", "")
    if uid is None or executor_row is None or via in ("executor", "service"):
        return False
    owner = executor_row["user_id"] == uid
    if action in _NEW_WORK_ACTIONS and executor_row["revoked_at"] != "":
        return False
    if via == "session":
        return (action in SESSION_QUEUE_ACTIONS and owner
                and executor_row["id"] == getattr(principal, "executor_id", ""))
    if owner:
        return getattr(principal, "role", "") in ROLES
    return action == "halt" and getattr(principal, "role", "") == "admin"


def can_cancel_submission(principal, sub_row):
    """주체가 팀 큐 제출 `sub_row` 를 취소해도 되는가(하위 설계 4 의 8.1 셋째 줄). 착지 전(열린 제출,
    `tracker.SUB_OPEN_STATES`)에만 — 제출자 본인이나 관리자. 세션·실행기·서비스 토큰은 안 된다(세션은 요청과
    「지금 제출」까지다). 개인 모드는 늘 True(그 사람은 늘 관리자다)."""
    if not config.is_team():
        return True
    uid = getattr(principal, "user_id", None)
    if uid is None or sub_row is None or getattr(principal, "via", "") in ("session", "executor", "service"):
        return False
    if sub_row["state"] not in tracker.SUB_OPEN_STATES:
        return False
    role = getattr(principal, "role", "")
    return role == "admin" or (role in ROLES and sub_row["requested_by"] == uid)


def can_regate_submission(principal, sub_row):
    """주체가 팀 큐 제출 `sub_row` 의 확인 불가 게이트를 다시 눌러도 되는가(하위 설계 4 의 7.3 「제출자와 관리자가 다시
    누른다」, 룰링 T15b — 8.1 의 「팀 큐 확인 불가 풀기는 관리자」보다 앞선다, 게이트 하나만). 열린 제출의 제출자 본인이나
    관리자. 세션·실행기·서비스 토큰은 안 된다(세션은 요청과 「지금 제출」까지). 개인 모드는 늘 True."""
    return can_cancel_submission(principal, sub_row)


# ── 사람 설정 ───────────────────────────────────────────────────────────────

def _uid(user):
    """`user` 는 사람 id 나 `.user_id` 를 가진 주체다."""
    return getattr(user, "user_id", user)


def pref_get(conn, key, user, default=""):
    """사람 설정 읽기. 개인 모드는 `setting` 표(사람을 가리지 않는다), 팀 모드는 `user_setting`.
    팀 모드에서 사람이 없으면(None) 기본값."""
    if not config.is_team():
        return tracker.setting_get(conn, key, default)
    uid = _uid(user)
    if uid is None:
        return default
    row = conn.execute("SELECT value FROM user_setting WHERE user_id=? AND key=?", (uid, key)).fetchone()
    return row["value"] if row else default


def pref_clear(conn, key, user):
    """사람 설정 지우기 — 행을 없애 읽는 쪽이 기본값으로 돌아간다(빈 값을 적는 것과 다르다: `notify.digest_at` 은
    빈 값이 「끔」이다). 개인 모드는 `setting` 표, 팀 모드는 그 사람의 `user_setting`. 팀 모드에서 사람이 없으면
    ValueError."""
    if not config.is_team():
        conn.execute("DELETE FROM setting WHERE key=?", (key,))
        conn.commit()
        return
    uid = _uid(user)
    if uid is None:
        raise ValueError("팀 모드의 사람 설정에는 사람이 있어야 한다")
    conn.execute("DELETE FROM user_setting WHERE user_id=? AND key=?", (uid, key))
    conn.commit()


def pref_set(conn, key, user, value):
    """사람 설정 쓰기. 팀 모드에서 사람이 없으면 ValueError."""
    if not config.is_team():
        tracker.setting_set(conn, key, value)
        return
    uid = _uid(user)
    if uid is None:
        raise ValueError("팀 모드의 사람 설정에는 사람이 있어야 한다")
    now = tracker._now()
    conn.execute(
        "INSERT INTO user_setting(user_id, key, value, updated) VALUES (?, ?, ?, ?)"
        " ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value, updated=excluded.updated",
        (uid, key, str(value), now))
    conn.commit()
