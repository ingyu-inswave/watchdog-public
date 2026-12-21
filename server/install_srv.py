"""설치 코드와 팀원이 받을 판(이슈 #20572, 설계서 `2026-12-20-team-install-20569-design.md` 5절).

포털 `/install` 이 로그인한 팀원에게 설치 명령을 만들어 준다. 명령에는 30분짜리 일회용 코드가 들고, 새 PC 의 설치가
`POST /api/v1/install-code` 로 그 코드를 연결 토큰으로 바꾼다. 이 모듈은 코드를 만들고 태우는 일, 팀원이 받을 판을 고르는 일,
포털 화면이 어느 상태인지 가르는 일을 한다. 화면은 `server/install_portal.py`, 끝점은 `server/api.py` 가 든다.

- **코드.** `wdi_` 뒤에 `secrets.token_urlsafe` 를 붙인 글이고 DB 엔 sha256 만 둔다(`install_code.code_hash`, `login_code` 와 같다).
  평문은 `create` 의 반환값 한 번뿐이고 로그에도 안 남긴다. 한 사람이 새로 만들면 그 사람의 안 쓴 옛 코드는 지운다.
- **태우기.** `redeem` 은 코드를 태우는 것과 토큰을 내는 것을 한 트랜잭션에 둔다 — 토큰이 안 나갔는데 코드만 타는 길이 없다.
  없는 코드는 쓰기 잠금을 잡지 않고 거절한다(인증 없는 끝점이 쓰기 줄을 막지 못하게). 거절은 모두 `Invalid` 하나라 무엇이
  틀렸는지 가르지 않는다. 연결 토큰이 이미 열 개면 `conntoken.TooMany` 이고 코드는 타지 않는다.
- **이어짐.** `install_code.joined_at` 은 그 토큰의 첫 `GET /changes` 가 성공한 때다(`mark_joined`). 토큰의 마지막 사용으로 가르면
  토큰만 받고 멈춘 설치도 이어진 것으로 보인다.
- **판.** `info` 는 서버가 도는 판(`own`)과 팀원이 받을 판을 준다. 커밋은 서버 클론의 `.git` 을 파일로 읽는다 — git 을 돌리지
  않으므로 「서버는 아무것도 실행하지 않는다」가 그대로다.
- **상태.** `state` 가 화면이 쓸 사전을 준다. 상태를 고르는 차례는 시안 판단표 1절과 시안 `proto.js` 의 `pick()` 이다."""
import datetime as _dt
import os
import re
import secrets

import config
import tracker

from server import app, conntoken, db, settings

PREFIX = "wdi_"                       # 설치 코드의 접두
LIFE_MIN = 30                         # 코드 수명(분) — 사람이 복사해 붙이고 클론을 기다리므로 login_code 의 60초보다 길다. 안전 막이라 설정이 아니다
RUN_MIN = 10                          # 코드를 쓴 뒤 이 분이 지나도 안 이어지면 「확인할 것」
KEEP_HOURS = 24                       # 이어짐·시간 지남·안 쓴 행을 상태로 보이는 시간
CODE_MAX = 200                        # 받는 코드 글자 수 상한 — 이보다 긴 것은 읽지도 않고 거절
RELEASE_KEY = "install.release"
_SHA_RE = re.compile(r"[0-9a-f]{40}")
_STAMP = "%Y-%m-%dT%H:%M:%S"


class Invalid(Exception):
    """코드를 받을 수 없다 — 없는 코드, 탄 코드, 낡은 코드, 꺼진 사람, 주인 다른 토큰. 어느 쪽인지는 가르지 않는다."""


# ── 시각 ──────────────────────────────────────────────────────────────

def _stamp(now):
    if now is None:
        return tracker._now()
    if isinstance(now, _dt.datetime):
        return now.strftime(_STAMP)
    return str(now)


def _parse(stamp):
    return _dt.datetime.strptime(stamp, _STAMP)


def _shift(stamp, minutes):
    return (_parse(stamp) + _dt.timedelta(minutes=minutes)).strftime(_STAMP)


# ── 판 ────────────────────────────────────────────────────────────────

def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def _sha(text):
    text = (text or "").strip()
    return text if _SHA_RE.fullmatch(text) else None


def _packed(git, name):
    """`packed-refs` 에서 `name` 줄의 커밋 — 바로 다음 줄이 `^` 면(주석 달린 태그) 그 값이 가리키는 커밋이다."""
    text = _read(os.path.join(git, "packed-refs"))
    if text is None:
        return None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(("#", "^")):
            continue
        sha, _, ref = line.partition(" ")
        if ref == name:
            peeled = lines[i + 1] if i + 1 < len(lines) and lines[i + 1].startswith("^") else None
            return _sha(peeled[1:]) if peeled else _sha(sha)
    return None


def _ref(git, name):
    """`refs/…` 이름 하나의 커밋 — 풀어 둔 파일이 먼저, 없으면 `packed-refs` 다."""
    parts = name.split("/")
    if parts[0] != "refs" or any(p in ("", ".", "..") for p in parts):
        return None
    text = _read(os.path.join(git, *parts))
    return _sha(text) if text is not None else _packed(git, name)


def tag_commit(number, tree, own):
    """발행 태그 `r<number>` 의 40자리 커밋 — 서버 클론 `tree/.git` 을 파일로 읽는다(git 을 돌리지 않는다). 차례는 풀어 둔
    `refs/tags/r<n>` → `packed-refs` → `number == own` 일 때만 `HEAD`(서버가 도는 판이 곧 지금 체크아웃이다). `.git` 이
    폴더가 아니거나 못 읽거나 40자리 16진이 아니면 None."""
    git = os.path.join(tree, ".git")
    if not os.path.isdir(git):
        return None
    name = f"refs/tags/r{int(number)}"
    sha = _ref(git, name)
    if sha is not None or number != own:
        return sha
    head = _read(os.path.join(git, "HEAD"))
    if head is None:
        return None
    head = head.strip()
    if head.startswith("ref:"):
        return _ref(git, head[4:].strip())
    return _sha(head)


def info(conn, tree=None):
    """`GET /me` 의 `install` 과 설치 코드 답의 `install` — `{"release", "commit", "own"}`. `own` 은 서버가 도는 발행 번호이고
    `release` 는 팀원이 받을 판 `max(own, 설정 install.release)` 다(서버보다 낮은 번호는 효과가 없다). 서버가 발행본이
    아니면(own 이 0) None. `commit` 은 그 태그의 커밋이고 모르면 None."""
    own = app.version_pair()[1]
    if not own:
        return None
    if tree is None:
        tree = config.WD_DIR
    release = max(own, settings.get(conn, RELEASE_KEY))
    return {"release": release, "commit": tag_commit(release, tree, own), "own": own}


# ── 코드 ──────────────────────────────────────────────────────────────

def create(conn, user_id, label):
    """`user_id` 의 설치 코드를 새로 만든다 → 평문 코드(이 반환값이 평문의 전부다). 이름표(`label`)는 연결 토큰의 이름표 규칙을
    따른다(ValueError). 한 트랜잭션에서 살아 있는 연결 토큰이 이미 열 개면 `conntoken.TooMany`, 아니면 그 사람의 안 쓴 옛
    코드를 지우고 새 행을 넣는다. 쓴 행은 둔다 — 이어진 PC 목록과 상태가 그 행을 읽는다."""
    label = conntoken._clean_label(label)
    code = PREFIX + secrets.token_urlsafe(32)
    now = tracker._now()
    with db.tx(conn):
        who = conn.execute("SELECT 1 FROM user WHERE id=? AND kind='person' AND disabled=0 AND github_login<>''",
                           (user_id,)).fetchone()
        if who is None:
            raise ValueError(f"설치 코드를 낼 수 있는 사람이 아니다: {user_id}")
        live = conn.execute("SELECT COUNT(*) FROM conn_token WHERE user_id=? AND revoked_at=''", (user_id,)).fetchone()[0]
        if live >= conntoken.MAX_PER_PERSON:
            raise conntoken.TooMany(f"살아 있는 연결 토큰이 이미 {conntoken.MAX_PER_PERSON}개다 — 안 쓰는 것을 먼저 폐기해라")
        conn.execute("DELETE FROM install_code WHERE user_id=? AND used_at=''", (user_id,))
        # 아무도 안 쓴 채 상태로 보일 시간(수명 + 보관)을 넘긴 행은 누구 것이든 걷는다 — 표가 자라지 않게
        conn.execute("DELETE FROM install_code WHERE used_at='' AND created < ?",
                     (_shift(now, -(LIFE_MIN + KEEP_HOURS * 60)),))
        conn.execute("INSERT INTO install_code(code_hash, user_id, label, created) VALUES (?, ?, ?, ?)",
                     (conntoken.token_hash(code), user_id, label, now))
    return code


def _live_code(conn, code, now):
    """아직 쓸 수 있는 코드의 행(켜진 사람의 것) 또는 None — 읽기만 한다."""
    if not isinstance(code, str) or not code.startswith(PREFIX) or len(code) > CODE_MAX or not code.isascii():
        return None                                     # 코드는 늘 ASCII 다 — 짝 잃은 서로게이트가 해시에서 터져 500 이 되지 않게
    return conn.execute(
        "SELECT i.code_hash, i.user_id, i.label, u.github_login FROM install_code i JOIN user u ON u.id=i.user_id"
        " WHERE i.code_hash=? AND i.used_at='' AND i.created > ? AND u.kind='person' AND u.disabled=0 AND u.github_login<>''",
        (conntoken.token_hash(code), _shift(now, -LIFE_MIN))).fetchone()


def _own_token(conn, bearer):
    """함께 온 `Authorization` 의 살아 있는 연결 토큰 — 모르는 것·폐기된 것·요청 토큰·기계 토큰은 없는 것(None)이다."""
    if not isinstance(bearer, str) or not bearer:
        return None
    row = conntoken.lookup(conn, bearer)
    return row if row is not None and row["kind"] == "person" and row["scope"] == "" else None


def redeem(conn, code, bearer=None):
    """코드를 토큰으로 바꾼다 → `{"token"(새로 냈을 때만), "login", "install"}`. 코드를 못 받으면 `Invalid`, 그 사이 연결 토큰이
    열 개로 찼으면 `conntoken.TooMany`(코드는 안 탄다). `bearer` 가 살아 있는 연결 토큰이면 새로 내지 않고 코드를 그 토큰에
    잇는다 — 그 토큰의 주인이 코드의 주인과 다르면 `Invalid` 이고 코드는 안 탄다. 없는 코드는 쓰기 잠금 없이 거절하고, 맞는
    코드는 잠금 안에서 다시 보고 `UPDATE … WHERE used_at=''` 의 rowcount 로 태운다(동시에 두 요청이 와도 하나만 이긴다)."""
    now = tracker._now()
    if _live_code(conn, code, now) is None:
        raise Invalid()
    with db.tx(conn):
        row = _live_code(conn, code, now)
        if row is None:
            raise Invalid()
        own = _own_token(conn, bearer)
        if own is not None and own["user_id"] != row["user_id"]:
            raise Invalid()
        burnt = conn.execute("UPDATE install_code SET used_at=? WHERE code_hash=? AND used_at=''",
                             (now, row["code_hash"]))
        if burnt.rowcount != 1:
            raise Invalid()
        if own is not None:
            token_id, token = own["id"], None
        else:
            token_id, token = conntoken.issue_in_tx(conn, row["user_id"], row["label"])   # 열 개면 TooMany — 코드 태운 것도 되돌린다
        conn.execute("UPDATE install_code SET token_id=? WHERE code_hash=?", (token_id, row["code_hash"]))
        out = {"login": row["github_login"], "install": info(conn)}
    if token is not None:
        out = {"token": token, **out}
    return out


def mark_joined(conn, token_id):
    """이 토큰으로 처음 `GET /changes` 가 성공했다 — 이 토큰에 이은 코드 가운데 `joined_at` 이 빈 행에 지금을 적는다. 적을 행이
    없으면(대부분의 호출) 쓰기 잠금을 안 잡는다. 적었으면 True."""
    if conn.execute("SELECT 1 FROM install_code WHERE token_id=? AND joined_at=''", (token_id,)).fetchone() is None:
        return False
    try:
        with db.tx(conn):
            cur = conn.execute("UPDATE install_code SET joined_at=? WHERE token_id=? AND joined_at=''",
                               (tracker._now(), token_id))
    except db.DbBusy:
        return False                      # 받기(`/changes`)를 이 한 줄 때문에 거절하지 않는다 — 다음 받기가 적는다
    return cur.rowcount > 0


# ── 상태 ──────────────────────────────────────────────────────────────

def _release_of(version):
    """토큰의 `last_version`(`<호환>.<발행>`)에서 발행 번호 — 꼴이 아니면 None."""
    _, _, tail = str(version or "").partition(".")
    return int(tail) if tail.isdecimal() else None


def _more_than_a_day(now, stamp):
    return _parse(now) - _parse(stamp) > _dt.timedelta(hours=KEEP_HOURS)


def _left_behind(conn, user_id, code):
    """이어진 코드보다 앞에서 멈춘 설치가 남긴 토큰이 있나 — 같은 이름표이고 어떤 코드로도 이어진 적 없는 살아 있는 토큰.
    이름표가 다른 토큰은 다른 PC 가 웹훅을 묻는 중일 수 있어 세지 않는다(폐기하라고 하면 그 설치가 깨진다)."""
    return conn.execute(
        "SELECT 1 FROM conn_token t WHERE t.user_id=? AND t.revoked_at='' AND t.scope='' AND t.id<>? AND t.label=?"
        " AND EXISTS (SELECT 1 FROM install_code i WHERE i.token_id=t.id)"
        " AND NOT EXISTS (SELECT 1 FROM install_code i WHERE i.token_id=t.id AND i.joined_at<>'') LIMIT 1",
        (user_id, code["token_id"], code["label"])).fetchone() is not None


def state(conn, user_id, now=None):
    """포털 `/install` 이 쓸 사전 — `{"state", "label", "created", "ends", "left_min", "used_at", "joined_at", "version",
    "live_tokens", "pcs", "left"}`. `state` 는 `first`·`full`·`live`·`livefull`·`installing`·`pending`·`joined`·`joinedleft`·
    `expired` 중 하나다(서버가 발행본이 아닌 `norelease` 는 부르는 쪽이 먼저 가른다). 가장 나중에 만든 코드가 기준이다.
    `label`·`created` 와 아래 시각은 그 코드의 것이고 코드가 없으면 빈 글이다. `version` 은 그 토큰의 마지막 판의 발행 번호(모르면
    None), `live_tokens` 는 살아 있는 연결 토큰 수, `left` 는 더 만들 수 있는 수, `pcs` 는 이어진 살아 있는 PC 의
    `[{"label", "version"}]` 이다(요청 토큰은 뺀다. 설치 코드가 이은 토큰은 `joined_at`, `/token` 에서 발급한 토큰은 `last_used` 가 있는 것 —
    판단표 4절 12). 시각은 `tracker._now()` 글이고 `now` 는 시험이 서버 시계를 갈아 끼우는 자리(글이나 datetime)다."""
    now = _stamp(now)
    live_tokens = conn.execute("SELECT COUNT(*) FROM conn_token WHERE user_id=? AND revoked_at=''", (user_id,)).fetchone()[0]
    full = live_tokens >= conntoken.MAX_PER_PERSON
    pcs = [{"label": r["label"], "version": _release_of(r["last_version"])} for r in conn.execute(
        "SELECT t.label, t.last_version FROM conn_token t WHERE t.user_id=? AND t.revoked_at=''"
        " AND t.scope='' AND CASE WHEN EXISTS (SELECT 1 FROM install_code i WHERE i.token_id=t.id)"
        " THEN EXISTS (SELECT 1 FROM install_code i WHERE i.token_id=t.id AND i.joined_at<>'') ELSE t.last_used<>'' END"
        " ORDER BY t.id", (user_id,))]
    out = {"state": "first", "label": "", "created": "", "ends": "", "left_min": 0, "used_at": "", "joined_at": "",
           "version": None, "live_tokens": live_tokens, "pcs": pcs, "left": max(0, conntoken.MAX_PER_PERSON - live_tokens)}
    code = conn.execute("SELECT label, created, used_at, token_id, joined_at FROM install_code WHERE user_id=?"
                        " ORDER BY created DESC, rowid DESC LIMIT 1", (user_id,)).fetchone()
    if code is None:
        out["state"] = "full" if full else "first"
        return out
    token = conn.execute("SELECT revoked_at, last_version FROM conn_token WHERE id=?", (code["token_id"],)).fetchone() \
        if code["token_id"] is not None else None
    ends = _shift(code["created"], LIFE_MIN)
    left = (_parse(ends) - _parse(now)).total_seconds()
    out.update(label=code["label"], created=code["created"], ends=ends, left_min=max(0, int(-(-left // 60))),
               used_at=code["used_at"], joined_at=code["joined_at"],
               version=_release_of(token["last_version"]) if token is not None else None)
    if code["used_at"] and (token is None or token["revoked_at"]):
        st = "first"                                    # 토큰이 폐기됐다 — 그 명령은 끝난 일이다
    elif code["joined_at"]:
        if _more_than_a_day(now, code["joined_at"]):
            st = "first"
        else:
            st = "joinedleft" if _left_behind(conn, user_id, code) else "joined"
    elif code["used_at"]:
        run = _parse(now) - _parse(code["used_at"])
        st = "installing" if run <= _dt.timedelta(minutes=RUN_MIN) else "pending"
    elif ends > now:
        st = "live"
    else:
        st = "first" if _more_than_a_day(now, ends) else "expired"
    if full and st == "live":
        st = "livefull"
    if full and st in ("first", "expired"):
        st = "full"
    out["state"] = st
    return out
