"""관제소에 모바일 앱의 폰 잇기(이슈 #20594 판 1) — 짧은 코드, 앱 토큰, 폰의 푸시 길, 앱에서 치운 알림.

흐름은 이렇다. 사람이 웹 화면에서 코드를 받고(`new_code`, 60초·메모리에만) 앱이 그 코드로 `link` 를 부르면 앱 토큰(`wdp_…`)과
잠그는 열쇠(`key`)를 한 번 받는다. 토큰은 DB 에 sha256 16진만 두고(`tooltoken.py` 꼴), 잠그는 열쇠와 팀 서버 허가증은 관제소가 알림을
보낼 때 써야 해서 `app_phone` 행에 원문으로 둔다 — 폰을 끊으면(`off`) 둘 다 비운다. 코드는 한 번 쓰면 사라지고, 틀린 코드·지난 코드·쓴 코드는
부르는 쪽에서 가를 수 없다(`link` 가 모두 None).

`app.push` 설정은 「보낼 폰이 하나라도 있나」의 스위치라 폰이 바뀌는 자리(`set_push`·`off`·`push_results`)마다 같은 트랜잭션에서 맞춘다. 보내기 실패로
죽은 폰(`push_err == "gone"`)은 보낼 대상(`push_targets`)에서 빠지고 `set_push` 가 다시 쓰면 살아난다. `set_push` 는 콘솔 표지 파일(DB 밖, `marker_path`)도 쓴다 —
`apppush` 는 그 파일이 DB 의 이름표와 같을 때만 사외 서버로 보낸다. 이 모듈은 `console` 을 싣지 않는다."""
import contextlib
import datetime
import hashlib
import hmac
import os
import re
import secrets
import socket
import threading
import time

import config
import notify
import retract
import tracker

TOKEN_HEADER = "X-WD-App-Token"
PREFIX = "wdp_"
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"    # 헷갈리는 0 O 1 I L 을 뺐다
CODE_LEN = 8
CODE_TTL = 60            # 초 — 사람이 앱에 옮겨 적는 데 쓰는 짧은 시간이라 안전 막이다(설정으로 안 뺀다)
CODE_MAX = 20            # 메모리에 두는 코드 수 — 넘으면 가장 묵은 것부터 버린다
LABEL_MAX = 40
LABEL_DEFAULT = "폰"
LAST_AT_GAP_SEC = 60     # `last_at` 을 다시 적는 최소 간격 — 요청마다 쓰고 커밋하지 않는다
SEEN_MAX_AHEAD_SEC = 300  # 폰 시계가 이만큼 넘게 앞서면 지금으로 자른다
SEEN_KEEP_DAYS = 14      # 치운 알림 기록을 두는 날수 — 웹 푸시의 「이미 봄」 판정이 보는 창보다 훨씬 길다
SEEN_TAG_RE = re.compile(r"^(?:[ni][0-9]{1,12}|wd\.(?:dec|talk|chat)\.[0-9]{1,12}|wd\.acct)\Z")
SEEN_HOW = ("click", "close")

# 보낼 폰의 조건 — `push_targets` 와 스위치(`_SWITCH_SQL`)가 이 한 글을 같이 쓴다(갈라지면 스위치가 거짓말을 한다)
TARGET_WHERE = "off_at='' AND permit<>'' AND push_err<>'gone'"
# 스위치를 한 문장으로 쓴다 — 보낼 폰이 있나를 읽는 것과 적는 것이 한 문장이라 사이에 다른 연결이 끼지 못한다
_SWITCH_SQL = ("INSERT INTO setting(key,value,updated) "
               f"SELECT 'app.push', CASE WHEN EXISTS(SELECT 1 FROM app_phone WHERE {TARGET_WHERE}) THEN '1' ELSE '' END, ? "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated")
# 거두기 시작점이 비어 있으면 첫 폰이 서는 자리에서 적는다 — 쓸기(`retract.sweep`)에 맡기면 첫 쓸기 앞에 폰으로 나간 알림은 PC 에서
# 답해도 영영 안 거둬진다(웹 푸시를 켠 적 없는 관제소의 첫 폰)
_CLEAR_FROM_SQL = ("INSERT INTO setting(key,value,updated) "
                   "SELECT ?, (SELECT COALESCE(MAX(id),0) FROM notification), ? "
                   f"WHERE EXISTS(SELECT 1 FROM app_phone WHERE {TARGET_WHERE}) "
                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated WHERE setting.value=''")

_CODES = {}              # 코드 → 만료(epoch 초). 순서가 곧 만든 순서다
_LOCK = threading.Lock()


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


@contextlib.contextmanager
def tx(conn):
    """블록이 끝나면 커밋하고, 안에서든 커밋에서든 지면 되돌린 뒤 예외를 그대로 올린다 — 행 고침만 남은 트랜잭션을 열어 둔 채 나가지 않는다."""
    try:
        yield
        conn.commit()
    except BaseException:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001 — 처음 예외를 가리지 않는다
            pass
        raise


def _hash(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _stale(last_at):
    """저장된 `last_at` 이 비었거나 읽을 수 없거나 60초보다 묵었나."""
    try:
        return (datetime.datetime.now() - datetime.datetime.fromisoformat(last_at)).total_seconds() >= LAST_AT_GAP_SEC
    except (TypeError, ValueError):
        return True


def console_id(conn):
    """이 관제소의 이름표(16진 16자) — 설정 `app.console_id`. 없으면 만들어 적는다. 동시에 만들어도 먼저 적은 하나만 남는다
    (`INSERT OR IGNORE` 뒤에 다시 읽는다)."""
    cur = tracker.setting_get(conn, "app.console_id")
    if cur:
        return cur
    conn.execute("INSERT OR IGNORE INTO setting(key,value,updated) VALUES('app.console_id',?,?)",
                 (secrets.token_hex(8), _now()))
    conn.commit()
    return tracker.setting_get(conn, "app.console_id")


def marker_path():
    """콘솔 표지 파일의 자리 — 상태 뿌리 아래 `app-console-id`(`config.APP_CONSOLE_ID_PATH`)."""
    return config.APP_CONSOLE_ID_PATH


def marker_ok(conn):
    """이 DB 가 이 PC 의 관제소 것임을 DB 밖 표지가 보증하나 — 표지 파일의 글이 DB 의 `app.console_id` 와 같을 때만 참. 파일이 없거나 못 읽거나
    다른 콘솔의 것이거나 DB 에 이름표가 없으면 거짓이다(DB 만 옮겨 온 것으로 본다). 이름표를 새로 만들지 않는다."""
    cid = tracker.setting_get(conn, "app.console_id")
    if not cid:
        return False
    try:
        with open(marker_path(), encoding="utf-8") as f:
            have = f.read(64).strip()
    except (OSError, ValueError):
        return False
    return hmac.compare_digest(have.encode("utf-8"), cid.encode("utf-8"))


def _write_marker(cid):
    """표지 파일을 통째로 바꿔 쓴다(임시 파일에 쓰고 옮긴다 — 반쯤 쓴 글을 읽는 쪽이 없다). 권한 600."""
    path = marker_path()
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(cid + "\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def new_code(now=None):
    """폰 잇기 코드 하나 — 8자, 60초, 메모리에 20개까지(넘으면 가장 묵은 것이 죽는다). `now` 는 epoch 초(시험이 준다)."""
    now = time.time() if now is None else now
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
    with _LOCK:
        for k in [k for k, exp in _CODES.items() if exp <= now]:
            del _CODES[k]
        while len(_CODES) >= CODE_MAX:
            del _CODES[next(iter(_CODES))]
        _CODES[code] = now + CODE_TTL
    return code


def _take_code(code, now):
    """코드가 살아 있으면 지우고 (코드, 만료) — 한 번 쓰면 사라진다. 아니면 None."""
    if not isinstance(code, str):
        return None
    code = code.strip().upper()
    with _LOCK:
        exp = _CODES.pop(code, None)
    return (code, exp) if exp is not None and exp > now else None


def _put_back(code, exp):
    """잇다가 DB 쓰기가 졌을 때 코드를 원래 만료 그대로 돌려놓는다(사람이 다시 입력하지 않게)."""
    with _LOCK:
        _CODES[code] = exp
        while len(_CODES) > CODE_MAX:
            del _CODES[next(iter(_CODES))]


def _clean_label(label):
    """이름표 — 외로운 서로게이트(UTF-8 로 못 쓴다)와 NUL·제어 문자를 뺀다. 40자, 비면 「폰」."""
    s = label if isinstance(label, str) else ""
    s = s.encode("utf-8", "ignore").decode("utf-8")
    s = re.sub(r"[\x00-\x1f\x7f]", "", s).strip()
    return s[:LABEL_MAX].strip() or LABEL_DEFAULT


def link(conn, code, label, now=None):
    """코드로 폰을 잇는다 → 계약의 201 본문. 코드가 틀렸거나 지났거나 이미 썼으면 None(셋을 가르지 않는다).
    토큰 원문과 잠그는 열쇠는 이 답에만 실린다. DB 쓰기가 지면 코드를 원래 만료 그대로 되살리고 예외를 올린다."""
    now = time.time() if now is None else now
    label = _clean_label(label)                   # 코드를 태우기 전에 — 꼴 문제로 코드가 죽지 않게
    taken = _take_code(code, now)
    if taken is None:
        return None
    try:
        cid = console_id(conn)                    # 폰 행을 넣기 전에 — 이 뒤에는 쓰기가 INSERT 하나만 남는다
        name, webpush = socket.gethostname(), "webpush" in notify.enabled_sinks()      # 커밋 뒤에는 질 것이 없게 — 토큰을 못 받은 폰이 안 남는다
        token = PREFIX + secrets.token_urlsafe(32)
        key = secrets.token_urlsafe(32)           # 43자
        with tx(conn):
            conn.execute("INSERT INTO app_phone(label,hash,seal_key,created) VALUES(?,?,?,?)", (label, _hash(token), key, _now()))
    except BaseException:
        _put_back(*taken)
        raise
    return {"v": 1, "token": token, "key": key, "console_id": cid, "name": name, "webpush": webpush}


def who(conn, raw):
    """앱 토큰 원문이 산 폰의 것이면 그 행, 아니면 None. `wdp_` 로 안 시작하면 DB 를 열지 않는다. `last_at` 은 60초에 한 번만 적는다."""
    if not isinstance(raw, str) or not raw.startswith(PREFIX) or not raw.isascii():
        return None
    h = _hash(raw)
    row = conn.execute("SELECT * FROM app_phone WHERE hash=? AND off_at=''", (h,)).fetchone()
    if row is None or not hmac.compare_digest(row["hash"], h):
        return None
    if _stale(row["last_at"]):
        conn.execute("UPDATE app_phone SET last_at=? WHERE id=?", (_now(), row["id"]))
        conn.commit()
    return row


def set_push(conn, phone_id, server, permit):
    """폰의 푸시 길(팀 서버 주소·허가증)을 적고 보내기 실패 표시를 지운다. 끊은 폰이면 아무것도 안 한다. 값 검사는 부르는 쪽 몫이다.
    행 고침과 스위치는 한 트랜잭션이다 — 잠긴 DB 가 행만 고치고 스위치를 못 쓴 채 끝나지 않는다.

    산 폰이면 DB 를 고치기 **전에** 콘솔 표지 파일(`marker_path`)을 이 DB 의 이름표로 다시 쓴다 — 앱이 이 관제소에 다시 닿았다는 뜻이라,
    DB 를 옮겨 와 표지가 없던 관제소(`apppush` 가 `relink` 로 막던 것)가 여기서 풀린다. 파일을 못 쓰면 예외가 올라 DB 는 그대로다."""
    if conn.execute("SELECT 1 FROM app_phone WHERE id=? AND off_at=''", (phone_id,)).fetchone() is not None:
        _write_marker(console_id(conn))
    with tx(conn):
        conn.execute("UPDATE app_phone SET server=?, permit=?, push_at=?, push_err='' WHERE id=? AND off_at=''",
                     (server, permit, _now(), phone_id))
        _write_switch(conn)


def push_results(conn, results):
    """보낸 결과를 폰 행에 적는다 — `(폰 번호, 보낼 때 쓴 허가증, 오류 낱말)` 묶음, 빈 낱말이 성공이다. 성공은 `push_err` 를 지우고 `push_at` 을
    적는다. 죽은 폰(`gone`)이 있으면 스위치도 같은 트랜잭션에서 맞춘다. 그 사이 허가증이 바뀌었거나 끊겼거나 이미 죽은 폰은 건드리지
    않는다 — 옛 허가증에 온 답이 새로 이은 폰을 죽이거나, 늦은 답이 죽은 폰을 스위치 모르게 살리지 않는다. 커밋은 부르는 쪽(`tx`)."""
    for phone_id, permit, word in results:
        conn.execute("UPDATE app_phone SET push_err=?, push_at=CASE WHEN ?='' THEN ? ELSE push_at END "
                     f"WHERE id=? AND permit=? AND {TARGET_WHERE}", (word, word, _now(), phone_id, permit))
    if any(word == "gone" for _, _, word in results):
        _write_switch(conn)


def off(conn, phone_id):
    """폰을 끊는다 — 끊은 때를 적고 허가증과 잠그는 열쇠를 비운다. 산 폰이 아니었으면 False. 행 고침과 스위치는 한 트랜잭션이다."""
    with tx(conn):
        cur = conn.execute("UPDATE app_phone SET off_at=?, permit='', seal_key='' WHERE id=? AND off_at=''", (_now(), phone_id))
        _write_switch(conn)
    return cur.rowcount == 1


def phones(conn):
    """산 폰 목록(설정 화면용) — 토큰 해시·허가증·잠그는 열쇠는 안 낸다. `push` 는 `on`(보냄)·`none`(허가증 없음)·`dead`(폰 주소가 죽음),
    `push_err` 는 마지막 보내기 실패 낱말(비면 정상)이라 화면이 까닭을 말할 수 있다."""
    out = []
    for r in conn.execute("SELECT id,label,created,last_at,permit,push_at,push_err FROM app_phone WHERE off_at='' ORDER BY id"):
        push = "dead" if r["push_err"] == "gone" else ("on" if r["permit"] else "none")
        out.append({"id": r["id"], "label": r["label"], "created": r["created"], "last_at": r["last_at"],
                    "push": push, "push_at": r["push_at"], "push_err": r["push_err"]})
    return out


def push_targets(conn):
    """알림을 보낼 폰 — 산 폰 가운데 허가증이 있고 폰 주소가 죽지 않은 것."""
    return conn.execute(f"SELECT * FROM app_phone WHERE {TARGET_WHERE} ORDER BY id").fetchall()


def _write_switch(conn):
    """스위치를 한 문장으로 쓴다(커밋은 부르는 쪽 — 같은 트랜잭션 안에서 행 고침과 함께 선다)."""
    conn.execute(_SWITCH_SQL, (_now(),))
    conn.execute(_CLEAR_FROM_SQL, (retract.FROM_KEY, _now()))


def sync_switch(conn):
    """설정 `app.push` 를 보낼 폰이 있으면 `"1"`, 없으면 `""` 로 맞춘다 — 알림 쪽이 이 스위치 하나만 읽는다."""
    _write_switch(conn)
    conn.commit()


def _seen_at(raw, now):
    """폰이 적은 때 → 지역 시각 ISO(초). 읽을 수 없으면 None, 지금보다 5분 넘게 앞이면 지금으로 자른다."""
    if not isinstance(raw, str):
        return None
    try:
        at = datetime.datetime.fromisoformat(raw.strip())
        if at.tzinfo is not None:
            at = at.astimezone().replace(tzinfo=None)      # 0001·9999 년 끝에서 넘칠 수 있다
        if at > now + datetime.timedelta(seconds=SEEN_MAX_AHEAD_SEC):
            at = now
        return at.replace(microsecond=0).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def seen(conn, items):
    """앱에서 눌렀거나 치운 알림을 `app_seen` 에 적는다 — 표지마다 가장 늦은 때만 남는다. 꼴이 틀린 항목은 건너뛴다. 적은(꼴이 맞은) 수를 돌려준다.
    묵은 기록(`SEEN_KEEP_DAYS` 일 전)은 이때 함께 지운다."""
    now = datetime.datetime.now()
    n = 0
    for it in items if isinstance(items, list) else ():
        if not isinstance(it, dict):
            continue
        tag, how = it.get("tag"), it.get("how")
        at = _seen_at(it.get("at"), now)
        if not isinstance(tag, str) or not SEEN_TAG_RE.match(tag) or how not in SEEN_HOW or at is None:
            continue
        conn.execute("INSERT INTO app_seen(tag,how,at) VALUES(?,?,?) ON CONFLICT(tag) DO UPDATE SET how=excluded.how, at=excluded.at "
                     "WHERE excluded.at>app_seen.at", (tag, how, at))
        n += 1
    cut = (now - datetime.timedelta(days=SEEN_KEEP_DAYS)).replace(microsecond=0).isoformat()
    conn.execute("DELETE FROM app_seen WHERE at<?", (cut,))
    conn.commit()
    return n
