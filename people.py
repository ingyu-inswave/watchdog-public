"""사람·사람 설정 — 팀 콘솔 P3(이슈 #1157)에서 시작한 모듈.

표(`user`)와 씨앗은 `tracker` 가 만든다. 이 모듈은 사람 행을 읽고 쓰는 함수(서버 모듈 `server/people_srv.py`·
`server/webauth.py` 도 부른다)와 개인 사람 설정(`pref_*`)을 가진다. 권한 표(`PERMS`)·실행기 토큰·팀 모드의 사람별
설정(`user_setting`)은 팀 모드와 함께 걷었다(이슈 #2294).

- **`auth` 를 import 하지 않는다.** `auth` 가 이 모듈을 import 하므로 되돌아오는 간선이 생긴다.
- **저장소 키 리터럴·개인 경로·개인 이름을 두지 않는다.** 클로드 행은 `kind = 'claude'` 로 찾고,
  개인 사람은 `kind = 'person'` 의 가장 작은 id 다.
"""
import re
import sqlite3

import tracker

LOGIN_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")   # GitHub 아이디 꼴
ROLES = ("admin", "member")


class DuplicateError(ValueError):
    """이미 허용 목록에 있는 아이디 — API 가 409 로 낸다."""


class LastAdminError(ValueError):
    """로그인할 수 있는 마지막 관리자를 내리거나 끄려는 시도 — 팀 콘솔에 아무도 관리자로 못 들어오는 상태가 된다(R23)."""


# 사람 설정 키(상위 설계 6절) — `pref_get`/`pref_set` 으로만 읽고 쓰는 키의 전수. 그 밖의 `setting` 키(`merge.auto`·
# `launch.*`·`steward.*`·`owner_propose_at`·`cal.*`·멈춤 키·씨앗 표식)는 콘솔 설정이다. `defaults.Spec.scope` 가 이 표와 같아야 하고 시험(`test_settings_scope`)이 지킨다.
PERSON_KEYS = (
    "hk.map", "hk.enabled",                                   # 단축키
    "talk.voice_read", "talk.voice_rate", "talk.voice_listen",   # 음성 대화의 들려주기(#20349)
    "call.model", "call.talk", "call.voice", "call.pause", "call.barge", "call.result", "call.idle", "call.name", "call.miss",   # 통화(#20871)
    "call.again", "call.wait", "call.hold_tone", "call.hold_say", "call.mute_tone",
    "idea.talk", "idea.wait", "idea.long", "idea.cue", "idea.model", "idea.find", "idea.end",   # 아이디어 통화(#20896)
    "notify.quiet_from", "notify.quiet_to", "notify.quiet_last",   # 조용한 시간
    "notify.mute_kinds", "notify.min_prio",                  # 알림 거르기
    "notify.phone_notice", "notify.digest_at",               # 통지 폰 보류·낮 묶음 시각(#1231)
    "notify.deliver",                                         # 종류별 받는 방식(#1236)
    "notify.lane.ask", "notify.lane.alert", "notify.lane.result", "notify.lane.log",  # 관심사 갈래 받는 방식(#20415)
    "menu.mine",                                              # 내 메뉴 — 고른 화면 경로 배열 JSON(#1647)
    "menu.tools",                                             # 「도구 모두」 차례·숨김(#20252)·묶음 이름·지운 묶음(#20514) JSON
    "links.mine",                                             # 내 링크 목록 JSON(#20434)
    "sessions.cost_view",                                     # 세션 비용 칸 금액·토큰(#20209)
    "usage.period",                                           # 사용량 화면 첫 기간(#20436)
    "settle.fork", "settle.outside", "settle.launch", "settle.screen", "settle.method", "settle.brake_pct",   # 묻지 않고 정하기(#20794)
    "issues.row_title_lines",                                 # 이슈 목록 제목 줄 수(#20284)
    "issues.open_in",                                         # 이슈 목록에서 열기(#20445)
    "river.big_min",                                          # 「최근 2주」의 큰 갈래 크기(#20806)
    "around.entry_min",                                       # 이슈의 「그림으로 보기」를 세울 때(#20806)
    "issues.layout",                                          # 이슈 목록 짜임(#20762)
    "issues.log_fold",                                        # 이슈 기록의 뒷정리 줄(#20621)
    "issues.pulse_quiet_min",                                 # 진행 중 줄의 「출력 없음」 기준(#20699)
    "repo.pick_advance",                                      # 정리 칸 고르는 판의 「고르면 다음 이슈로」(#20179 판 5)
    "view.theme", "view.fz_desk", "view.fz_phone",           # 보기 — 테마·글자 크기 데스크톱·폰(#20317)
    "view.talk_gap", "view.talk_font",                        # 보기 — 대화 줄 간격·글꼴(#20662)
    "mine.proj_order",                                        # 한 줄 담기 프로젝트 단추 차례(#20152 판 2)
    "mine.week_lead",                                         # 매주 하는 일이 「지금 할 것」에 서는 때(#20152 판 3)
    "ask.draft_mode", "ask.draft_from", "ask.draft_model", "ask.draft_effort",     # 답 초안 세션(#20494 판 3)
    "tool.notify",                                            # 바깥 도구 알림을 어디로 받을지(#20434 판 2)
    "newissue.primary", "newissue.after_launch", "newissue.where",   # 새 이슈 창(#20485 판 2)
    "chat.phone_slot",                                        # 폰 하단 오른쪽 끝 단추(#20544)
    "share.recent", "share.often",                            # 공유 화면의 줄 수(#20652)
    "talk.width",                                             # 대화 글 줄 길이(#20662)
    "talk.focus_line",                                        # 집중 보기 아래 줄(#20741)
    "talk.pair", "talk.pair_short",                           # 물음과 답의 짝(#20883)
    "talk.hold_s",                                            # 보내기 취소 시간(#20705)
    "talk.sync", "talk.sync_mb",                              # 쓰던 글을 기기 사이에 잇기(#20783)
    "nav.retap", "pc.list", "pc.sent", "pc.talk",                                              # 켜진 하단 탭을 다시 누르면(#20564)
    "nav.find",                                               # 하단 「검색」 칸을 누르면(#20619)
    "fab.load", "fab.pcs", "fab.breath", "fab.users",         # 폰의 부하(#20679·#20769·#20848)
    "launch.pace", "launch.pace_room",                      # 처리량 단계·자동 높임 문턱(#20511)
    "here.chip", "here.model", "here.effort", "here.scope", "here.web", "here.keep",   # 여기서 묻기(#20628)
)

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


def guard_last_admin(conn, uid, what):
    """`uid` 가 로그인할 수 있는 관리자이고 그 말고는 없으면 LastAdminError(R23). 부르는 쪽이 쓰기 트랜잭션을 연다."""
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


def put_role(conn, uid, role):
    """`set_role` 의 검사와 쓰기만 — 트랜잭션은 부르는 쪽이 연다(서버의 `tx()` 안, `server/people_srv.py`)."""
    if role not in ROLES:
        raise ValueError(f"역할은 {ROLES} 중 하나여야 한다: {role!r}")
    if role != "admin":
        guard_last_admin(conn, uid, "마지막 관리자는 내릴 수 없다")
    cur = conn.execute("UPDATE user SET role=? WHERE id=? AND kind='person'", (role, uid))
    if cur.rowcount == 0:
        raise ValueError(f"사람이 없다: {uid}")


def set_role(conn, uid, role):
    """역할을 바꾼다. 로그인할 수 있는 마지막 관리자를 멤버로 내리는 것은 LastAdminError(R23)."""
    _begin(conn)
    try:
        put_role(conn, uid, role)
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
            guard_last_admin(conn, uid, "마지막 관리자는 끌 수 없다")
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

def is_admin(row):
    """사람 행(`role` 칸을 가진 것)이 관리자인가. 역할 문자열 비교는 이 파일 밖에 두지 않는다 —
    「받을 사람 고르기」처럼 **사람 집합**을 가를 때 쓴다."""
    return row["role"] == "admin"


# ── 사람 설정 ───────────────────────────────────────────────────────────────
# 개인 콘솔의 사람 설정은 `setting` 표 하나다(사람을 가리지 않는다). `user` 인자는 부르는 쪽 꼴을 지키려고 받기만 한다
# (팀 모드의 사람별 `user_setting` 갈래는 이슈 #2294 에서 걷었다 — 표는 지우지 않는다).

def pref_get(conn, key, user, default=""):
    """사람 설정 읽기 — `setting` 표."""
    return tracker.setting_get(conn, key, default)


def pref_clear(conn, key, user):
    """사람 설정 지우기 — 행을 없애 읽는 쪽이 기본값으로 돌아간다(빈 값을 적는 것과 다르다: `notify.digest_at` 은
    빈 값이 「끔」이다)."""
    conn.execute("DELETE FROM setting WHERE key=?", (key,))
    conn.commit()


def pref_set(conn, key, user, value):
    """사람 설정 쓰기 — `setting` 표."""
    tracker.setting_set(conn, key, value)
