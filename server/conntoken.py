"""연결 토큰 — 발급·조회·폐기(이슈 #2294 판 B 3.2, `people.executor_new`·`executor_by_token` 꼴).

콘솔이 서버 API(`/api/v1/`)를 부를 때 싣는 `Authorization: Bearer <토큰>` 이다. 토큰은 `wdc_` 뒤에
`secrets.token_urlsafe(32)` 를 붙인 글이고 서버는 sha256 만 둔다(`token_hash`, `auth._hash` 와 같은 꼴 — 토큰 글의
utf-8 바이트 sha256 16진). 판 F 가 서명 열쇠를 이 값에서 끌어내고, 콘솔은 평문 토큰에서 같은 값을 계산한다.

- 포털 「내 연결 토큰」에서 이름표(예 「타워」)를 적고 발급하면 평문을 **그 응답에 한 번만** 보인다. 한 사람이 PC 마다
  따로 가지며 살아 있는 것은 열 개까지다.
- **요청 토큰**(이슈 #20494) — 같은 표·같은 열 개 상한에 들되 `scope='ask'` 이고 접두가 `wda_` 다(연결·기계 토큰은 `wdc_`). `lookup` 은 두 접두를
  받되 접두와 `scope` 가 어긋나면 거절한다. 콘솔의 토큰 파일(`teamapi`·`bin/install`)은 연결 토큰만 받으므로 `wdc_` 검사가 그대로 맞다. 팀원 요청 끝점(`api.endpoint(..., who="ask")`)만 쓰고
  나머지는 403 `ask_only` 다. 「도메인으로 열기」(`relay.grant`·연결 받기)도 못 쓴다.
- 목록은 이름표·만든 때·마지막 사용(1분에 한 번 갱신)·마지막 판(`last_version`)을 보이고 **해시는 싣지 않는다**.
- 폐기는 `revoked_at` 을 박고 곧바로 401 이다. 커밋 뒤 `relay.on_token_revoked(token_id)` 를 부른다.
- 조회는 토큰 해시와 사람 켜짐을 한 질의로 잰다 — 사람이 꺼지면 그 사람의 토큰은 모두 곧바로 닫힌다.

**기계 토큰**(이슈 #20223 판 3) — 사람이 아닌 무인 주체(143 작업 실행기)의 토큰이다. 주체는 `user` 행 `kind='machine'`
(아이디 빈 값, `name` 이 기계 이름 — 예 `143-runner`)이고 같은 `conn_token` 표에 든다. 사람 목록·마지막 사람·관리자 수는
`kind='person'` 만 세므로 기계는 저절로 빠진다. 발급은 관리자만(포털 `/token` 의 「기계 토큰」 절, 셸 `watchdog-server machine
token <이름> --repo <저장소 키>`). 기계 토큰은 팀 주기 작업의 실행기 끝점만 쓴다 — `lookup` 은 `machine=True` 로 부른 곳
(`server/api.py` 의 인증)에서만 기계를 돌려주고, 그 밖(사외 길 `relay`)은 지금처럼 사람만 받는다. **기계 토큰은 저장소 하나에
묶인다**(원칙 ③ 「한 저장소만」을 코드로) — 발급 때 저장소 키를 받아 `conn_token.repo_key` 에 두고, 실행기 끝점은 요청의 저장소나
실행의 작업 저장소가 다르면 403 `repo_mismatch` 다(`server/tjobs.py`). 저장소 칸이 빈 기계 토큰은 어느 저장소도 못 쓴다."""
import datetime as _dt
import hashlib
import hmac
import re
import secrets

import tracker

from server import db, relay

PREFIX = "wdc_"                     # 연결 토큰(`scope` 빈 값)과 기계 토큰
ASK = "ask"                         # 요청 토큰(`conn_token.scope`, 이슈 #20494) — 빈 값이 연결 토큰이다
ASK_PREFIX = "wda_"                 # 요청 토큰의 접두 — 이전 판의 `lookup`(접두는 `wdc_` 여야 한다)에 서버를 되돌려도 요청 토큰이 연결 토큰으로 안 통한다
_PREFIX_OF = {"": PREFIX, ASK: ASK_PREFIX}
MACHINE = "machine"
MACHINE_LOGIN = "machine:"          # 기계 주체의 아이디 자리 — 일지 `by_login`·`op_seen` 이 이 글을 쓴다
MACHINE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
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


def issue(conn, user_id, label, scope=""):
    """`user_id` 의 토큰을 새로 낸다 → `(토큰 id, 평문 토큰)`. 평문은 이 한 번뿐이다. 켜진 사람(아이디 있음)만 되고,
    살아 있는 토큰이 이미 열 개면 `TooMany`(요청 토큰도 같은 열 개에 든다). `scope` 는 빈 값(연결 토큰)이거나 `ASK`(요청 토큰,
    팀원 요청 끝점만 쓴다) — 다른 값은 ValueError."""
    label = _clean_label(label)
    if scope not in ("", ASK):
        raise ValueError(f"모르는 토큰 갈래다: {scope!r}")
    with db.tx(conn):
        return issue_in_tx(conn, user_id, label, scope)


def issue_in_tx(conn, user_id, label, scope=""):
    """`issue` 의 안쪽 — 부르는 쪽의 `db.tx()` 안에서 토큰을 낸다. 설치 코드를 태우는 것과 토큰을 만드는 것이 한 트랜잭션이어야
    해서(`install_srv.redeem`) 갈라 두었다. 검사와 오류는 `issue` 와 같다."""
    label = _clean_label(label)
    if scope not in ("", ASK):
        raise ValueError(f"모르는 토큰 갈래다: {scope!r}")
    token = _PREFIX_OF[scope] + secrets.token_urlsafe(32)
    who = conn.execute("SELECT 1 FROM user WHERE id=? AND kind='person' AND disabled=0 AND github_login<>''",
                       (user_id,)).fetchone()
    if who is None:
        raise ValueError(f"토큰을 낼 수 있는 사람이 아니다: {user_id}")
    live = conn.execute("SELECT COUNT(*) FROM conn_token WHERE user_id=? AND revoked_at=''",
                        (user_id,)).fetchone()[0]
    if live >= MAX_PER_PERSON:
        raise TooMany(f"살아 있는 연결 토큰이 이미 {MAX_PER_PERSON}개다 — 안 쓰는 것을 먼저 거둬라")
    cur = conn.execute("INSERT INTO conn_token(user_id, label, token_hash, created, scope) VALUES (?, ?, ?, ?, ?)",
                       (user_id, label, token_hash(token), tracker._now(), scope))
    return cur.lastrowid, token


def lookup(conn, token, *, machine=False):
    """토큰 → `{"id", "user_id", "login", "label", "token_hash", "kind", "repo", "scope"}` 또는 None(`scope` 는 빈 값이 연결 토큰,
    `ASK` 가 요청 토큰, 기계 토큰은 빈 값). 빈 값·접두 밖(`wdc_`·`wda_` 가 아닌 것, 접두와 `scope` 가 어긋난 것 포함)·모르는 토큰·폐기된 것·
    주인이 꺼진(또는 아이디 없는) 것은 None(fail-closed). `machine` 이면 켜진 기계 주체의 토큰도 받는다 — 그때 `login` 은
    `machine:<이름>`, `kind` 는 `machine`, `repo` 는 그 토큰이 묶인 저장소 키다(사람 토큰은 빈 값)."""
    if not isinstance(token, str):
        return None
    prefix = next((p for p in (PREFIX, ASK_PREFIX) if token.startswith(p)), None)
    if prefix is None or token == prefix:
        return None
    digest = token_hash(token)
    row = conn.execute(
        "SELECT t.id, t.user_id, u.kind, u.github_login, u.name, t.label, t.token_hash, t.repo_key, t.scope FROM conn_token t"
        " JOIN user u ON u.id = t.user_id"
        " WHERE t.token_hash=? AND t.revoked_at='' AND u.disabled=0"
        " AND ((u.kind='person' AND u.github_login<>'') OR (? AND u.kind='machine' AND u.name<>''))",
        (digest, 1 if machine else 0)).fetchone()
    if row is None or not hmac.compare_digest(row["token_hash"], digest):
        return None
    is_machine = row["kind"] == MACHINE
    if _PREFIX_OF.get("" if is_machine else row["scope"]) != prefix:      # 접두와 갈래가 어긋나면 fail-closed
        return None
    return {"id": row["id"], "user_id": row["user_id"], "kind": row["kind"],
            "login": MACHINE_LOGIN + row["name"] if is_machine else row["github_login"],
            "label": row["label"], "token_hash": row["token_hash"], "repo": row["repo_key"] if is_machine else "",
            "scope": "" if is_machine else row["scope"]}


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
    sql = ("SELECT id, label, created, last_used, last_version, revoked_at, scope FROM conn_token WHERE user_id=?"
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


# ── 기계 토큰(이슈 #20223 판 3) ──────────────────────────────────────

def _machine_name(name):
    name = str(name or "").strip()
    if not MACHINE_NAME_RE.fullmatch(name):
        raise ValueError("기계 이름은 소문자·숫자·._- 로 1~40자다(예: 143-runner)")
    return name


def machine_repo(repo):
    """기계 토큰이 묶일 저장소 키 — `tracker.PROJECT_KEY_RE` 꼴이 아니면 ValueError. 서버에 그 저장소가 있는지는 보지 않는다
    (등록 끝점이 404 로 잰다)."""
    repo = str(repo or "").strip()
    if not tracker.PROJECT_KEY_RE.fullmatch(repo):
        raise ValueError("저장소 키는 영문·숫자·- 로 2~32자다(예: edge) — 기계 토큰은 저장소 하나에 묶인다")
    return repo


def machine_issue(conn, name, repo):
    """기계 `name` 의 저장소 `repo` 전용 토큰을 새로 낸다 → `(토큰 id, 평문 토큰)`. 그 이름의 기계 주체가 없으면 만든다. 평문은
    이 한 번뿐이고, 살아 있는 토큰이 이미 `MAX_PER_PERSON` 개면 `TooMany`. 관리자인지는 부르는 쪽(포털·셸)이 잰다."""
    name = _machine_name(name)
    repo = machine_repo(repo)
    token = PREFIX + secrets.token_urlsafe(32)
    now = tracker._now()
    with db.tx(conn):
        row = conn.execute("SELECT id, disabled FROM user WHERE kind=? AND name=?", (MACHINE, name)).fetchone()
        if row is None:
            uid = conn.execute("INSERT INTO user(kind, github_login, name, role, disabled, created)"
                               " VALUES (?, '', ?, 'member', 0, ?)", (MACHINE, name, now)).lastrowid
        else:
            uid = row["id"]
            if row["disabled"]:
                raise ValueError(f"꺼진 기계다: {name}")
        live = conn.execute("SELECT COUNT(*) FROM conn_token WHERE user_id=? AND revoked_at=''", (uid,)).fetchone()[0]
        if live >= MAX_PER_PERSON:
            raise TooMany(f"이 기계의 살아 있는 토큰이 이미 {MAX_PER_PERSON}개다 — 안 쓰는 것을 먼저 거둬라")
        tid = conn.execute("INSERT INTO conn_token(user_id, label, token_hash, created, repo_key) VALUES (?, ?, ?, ?, ?)",
                           (uid, name, token_hash(token), now, repo)).lastrowid
    return tid, token


def machine_tokens(conn):
    """살아 있는 기계 토큰 목록(기계 이름·토큰 id 순) — **해시와 평문은 싣지 않는다**."""
    return [dict(r) for r in conn.execute(
        "SELECT t.id, u.name AS machine, t.repo_key AS repo, t.created, t.last_used, t.last_version FROM conn_token t"
        " JOIN user u ON u.id=t.user_id WHERE u.kind=? AND t.revoked_at='' ORDER BY u.name, t.id", (MACHINE,))]


def machine_revoke(conn, token_id):
    """기계 토큰 `token_id` 를 폐기한다 — 처음 폐기했으면 True, 사람 토큰·없는 것·이미 폐기된 것은 False."""
    with db.tx(conn):
        cur = conn.execute("UPDATE conn_token SET revoked_at=? WHERE id=? AND revoked_at=''"
                           " AND user_id IN (SELECT id FROM user WHERE kind=?)", (tracker._now(), token_id, MACHINE))
    return cur.rowcount > 0
