"""관제소에 모바일 앱의 폰 잇기(이슈 #20594 판 1) — 짧은 코드, 앱 토큰, 폰의 푸시 길, 앱에서 치운 알림.

흐름은 이렇다. 사람이 웹 화면에서 코드를 받고(`new_code`, 60초·메모리에만) 앱이 그 코드로 `link` 를 부르면 앱 토큰(`wdp_…`)과
잠그는 열쇠(`key`)를 한 번 받는다. 토큰은 DB 에 sha256 16진만 두고(`tooltoken.py` 꼴), 잠그는 열쇠와 팀 서버 허가증은 관제소가 알림을
보낼 때 써야 해서 `app_phone` 행에 원문으로 둔다 — 폰을 끊으면(`off`) 둘 다 비운다. 코드는 한 번 쓰면 사라지고, 틀린 코드·지난 코드·쓴 코드는
부르는 쪽에서 가를 수 없다(`link` 가 모두 None).

`app.push` 설정은 「보낼 폰이 하나라도 있나」의 스위치라 폰이 바뀌는 자리(`set_push`·`off`·`push_results`)마다 같은 트랜잭션에서 맞춘다. 보내기 실패로
죽은 폰(`push_err == "gone"`)은 보낼 대상(`push_targets`)에서 빠지고 `set_push` 가 다시 쓰면 살아난다. 직접 길로 죽었다고 들은 폰 주소는 `addr` 칸에
죽은 표지(`wppush.dead_mark`)로 남고 그 길로는 안 보낸다. `renew` 를 실은 앱이 같은 주소를 다시 알리면 `set_push` 가 참을 내 앱이 새 주소를 받게 한다(판 4). `set_push` 는 콘솔 표지 파일(DB 밖, `marker_path`)도 쓴다 —
`apppush` 는 그 파일이 DB 의 이름표와 같을 때만 사외 서버로 보낸다. 이 모듈은 `console` 을 싣지 않는다.

폰의 알림 길은 셋이다 — 팀 서버 허가증(`permit`), Firebase 키로 직접 보낼 폰 주소(`addr`), 관제소 자기 키로 바로 보낼 웹 푸시 주소(`addr` 의
`wp:…`, 이슈 #20775). 바로 보내기(`direct_on`)를 켠 관제소에 `wp:` 주소를 한 번 알린 폰은 **옮긴 폰**(`moved`)이다. 그 폰은 죽은 표지(`!wp:…`)만
남아도 옮긴 폰이고, 물러서기(`fallback_on`)를 켜지 않은 한 허가증을 적지도 쓰지도 않는다 — 알림이 말없이 팀 서버로 돌아가지 않게.

폰을 QR 로도 잇는다 — `qr_answer` 가 코드와 그림을 한 벌로 낸다. 폰 주소·허가증·QR 글·코드는 비밀이라
로그·예외 글·화면 목록에 싣지 않는다."""
import contextlib
import datetime
import hashlib
import hmac
import os
import re
import secrets
import socket
import sqlite3
import threading
import time
import urllib.parse

import config
import fcm
import notify
import qr
import retract
import sitecfg
import teamapi
import tlsserve
import tracker
import wppush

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
SEEN_TAG_RE = re.compile(r"^(?:[ni][0-9]{1,12}|wd\.(?:dec|talk|chat)\.[0-9]{1,12}|wd\.acct|wd\.watch)\Z")
SEEN_HOW = ("click", "close")
# 앱이 쓰이면서 확인하는 낱말 — 카드의 글은 `app_view.MARKS`
MARK_KINDS = ("open", "drop", "stay", "qr", "names", "rec", "night", "boot", "late", "got")      # `late`·`got` 은 카드의 확인 수에 안 든다

SENT_MARK = "sent"       # 알림을 받을 서버가 받은 때 — `push_results` 만 적는다(폰이 알려도 안 받는다). 폰이 받은 때는 `got` 이다

# 보낼 폰의 조건 — `push_targets` 와 스위치(`_SWITCH_SQL`)가 이 한 글을 같이 쓴다(갈라지면 스위치가 거짓말을 한다).
# 팀 서버 허가증(`permit`)이나 산 폰 주소(`addr` — Firebase 든 `wp:` 든) 중 하나라도 있으면 된다
TARGET_WHERE = f"off_at='' AND (permit<>'' OR (addr<>'' AND substr(addr, 1, 1)<>'{fcm.DEAD}')) AND push_err<>'gone'"
QR_HEAD = "WDAPP1"       # QR 글의 머리 — 앱이 이 머리를 모르면 「앱을 업데이트한다」로 말한다
QR_FIXED = len(f"{QR_HEAD}    ") + CODE_LEN + 43 + 16      # 주소 말고 QR 글에 드는 바이트 — 머리, 빈칸 넷, 코드 8, 지문 43, console_id 16
_WHY = {"loopback": "관제소 주소가 이 PC 안에서만 닿는 주소(루프백)라 폰이 찾아오지 못한다. 폰이 닿는 https 주소를 관제소 주소로 정해야 한다",
        "http": "관제소 주소가 https 가 아니라 앱이 잇지 않는다. https 주소를 관제소 주소로 정해야 한다",
        "long": "관제소 주소가 너무 길어 QR 에 들어가지 않는다. 더 짧은 https 주소를 관제소 주소로 정해야 한다",
        "cert": "이 관제소가 싣고 있는 인증서를 읽지 못해 폰이 확인할 지문을 만들 수 없다. 관제소가 인증서를 싣고 뜬 뒤에 다시 한다"}
SENDER = fcm.Sender(config.FIREBASE_KEY)      # 모듈에 하나 — 접근 토큰 캐시가 한 벌이어야 한다. 시험이 갈아 끼운다
WP_SENDER = wppush.Sender(config.APP_PUSH_KEY)      # 관제소 자기 키의 웹 푸시(이슈 #20775) — 마찬가지로 하나
# 「이 관제소가 폰으로 바로 보내기」와 「바로 보내기가 지면 팀 서버로」 — `defaults.SPECS` 밖이다. 켜고 끄는 일에 키와 신호가 따라야 해서
# 일반 설정 폼이나 팀 값이 켜면 안 된다(`devdoor.SETTING` 과 같다)
DIRECT_KEY = "app.direct"
FALLBACK_KEY = "app.direct_fallback"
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


def _marker_refused(cid):
    """이 프로세스가 표지 파일을 쓰면 안 되나 — **남의 표지는 덮지 않는다**. 이 프로세스의 DB 가 상태 뿌리 자신의 DB(`teamapi.is_live_db`,
    `apppush._own_gate` 가 같은 잣대를 쓴다)가 아니고 그 상태 뿌리에 운영 DB 파일(`teamapi.LIVE_DB`)이 실제로 있고 파일에 이미 다른 이름표가
    적혀 있으면, 상태 뿌리를 산 콘솔과 함께 쓰는 사본 콘솔이라 그 파일은 산 콘솔의 것이다. 덮으면 산 콘솔이 `relink` 로 멎는다. 운영 DB 파일이 없는
    격리된 상태 뿌리의 묵은 표지는 지킬 산 콘솔이 없으니 바꾼다. 표지가 없거나 읽을 수 없거나 같은 글이면 쓴다."""
    if not teamapi.is_live_db(tracker.DB_PATH) and os.path.exists(teamapi.LIVE_DB):
        try:
            with open(marker_path(), encoding="utf-8") as f:
                have = f.read(64).strip()
        except (OSError, ValueError):
            have = ""
        return bool(have) and have != cid
    return False


def _write_marker(cid):
    """표지 파일을 통째로 바꿔 쓴다(임시 파일에 쓰고 옮긴다 — 반쯤 쓴 글을 읽는 쪽이 없다). 권한 600. 썼으면 True.
    남의 표지는 덮지 않고 False 다(`_marker_refused`) — 사본은 표지가 제 것이 아니라 그대로 알림을 안 보낸다."""
    path = marker_path()
    if _marker_refused(cid):
        return False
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
    return True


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
    _menu_phone(True)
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


def set_push(conn, phone_id, server="", permit="", addr="", renew=False, key=""):
    """폰의 푸시 길(팀 서버 주소·허가증, 직접 보낼 폰 주소)을 적고 보내기 실패 표시를 지운다 — 셋을 함께 적고 빈 값은 지운다(빠진 길은 없는 길이다).
    `renew`(앱이 새 주소를 받을 줄 안다)인데 `addr` 가 죽었다고 들은 그 주소면 죽은 표지를 그대로 두고 참을 낸다 — 허가증은 적고, 허가증도 없으면 폰은 죽은
    채다. `renew` 가 없는 옛 앱의 주소는 그대로 받는다(한 번 더 보내 본다). 앞 판은 `push_err='gone'` 만 적고 주소를 글자 그대로 남겼다 — 그 주소도 죽은 것으로 보고 표지로 바꾼다.

    바로 보내기(이슈 #20775)가 꺼져 있으면 `wp:` 주소는 버린다. 켜져 있고 물러서기가 꺼졌으면 `wp:` 주소를 적는 그 트랜잭션에서 허가증을 지운다. 옮긴 폰이
    `wp:` 없이 알리면(옛 앱이거나 새 주소를 못 받았다) 적힌 `wp:` 주소나 그 죽은 표지를 그대로 두고, 허가증은 물러서기를 켰을 때만 적는다. 이때 적힌 것이 죽은
    표지면 `renew` 인 앱에 참을 낸다. 설정과 지금 주소는 쓰기 락을 쥔 뒤에 읽는다 — 그 사이 다른 연결이 끄고 주소를 비워도 `wp:` 주소를 뒤늦게 적지 않는다.
    `key` 는 폰이 그 `wp:` 주소를 받을 때 쓴 공개 키다. 지금 키와 다르면(폰이 알리는 사이 갈렸다) 그 주소로는 못 보내니 안 알린 것으로 친다.

    끊은 폰이면 아무것도 안 한다. 값 검사는 부르는 쪽 몫이다. 행 고침과 스위치는 한 트랜잭션이다 — 잠긴 DB 가 행만 고치고 스위치를 못 쓴 채 끝나지 않는다.

    산 폰이면 DB 를 고친 **뒤에** 콘솔 표지 파일(`marker_path`)을 이 DB 의 이름표로 다시 쓴다 — 앱이 이 관제소에 다시 닿았다는 뜻이라,
    DB 를 옮겨 와 표지가 없던 관제소(`apppush` 가 `relink` 로 막던 것)가 여기서 풀린다. 단 산 콘솔의 표지를 사본 콘솔이 덮지는 않는다
    (`_marker_refused`) — 그때 DB 는 고치고 표지만 그대로 둔다.

    **표지가 새로 쓰이는 때**(쓰기 전에 `marker_ok` 가 거짓이고 쓰기가 거절되지 않을 때) 표지는 이 PC 에 하나뿐이라 DB 를 복사해 온 다른 산 폰의
    길도 한꺼번에 맞아 버린다. 그 폰들이 앱을 연 적 없는 채로 복사본 콘솔에서 울리지 않게 같은 트랜잭션에서 `push_err='held'` 로 붙든다 —
    `apppush._routes` 가 그 행을 폰 자신의 `set_push` 가 지울 때까지 어느 길로도 안 보낸다. 죽은 폰(`gone`)과 길 없는 폰은 건드리지 않는다.
    낱말이 `relink` 와 다른 까닭: `relink` 는 표지를 한순간 못 읽었을 때도 적히고, 그때는 표지가 다시 맞으면 저절로 풀려야 한다.

    **순서는 닫는 쪽으로 진다**: 붙들기와 행 고침을 먼저 커밋하고 표지를 나중에 쓴다. DB 가 못 끝나면 표지는 안 쓰여 그대로 막혀 있고, 표지를 못 쓰면
    예외가 올라 폰은 붙든 채로 둘 다 보내기가 막혀 있다(표지가 안 맞는다). 표지를 먼저 쓰면 DB 가 진 뒤 다른 폰이 붙들리지 않은 채 울릴 수 있다."""
    live = conn.execute("SELECT 1 FROM app_phone WHERE id=? AND off_at=''", (phone_id,)).fetchone() is not None
    cid = console_id(conn) if live else ""
    fresh = live and not marker_ok(conn) and not _marker_refused(cid)
    with tx(conn):
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        if fresh:
            conn.execute(f"UPDATE app_phone SET push_err='held' WHERE id<>? AND {TARGET_WHERE}", (phone_id,))
        on, back = direct_on(conn), fallback_on(conn)
        row = conn.execute("SELECT addr, push_err FROM app_phone WHERE id=? AND off_at=''", (phone_id,)).fetchone()
        had, err = (row["addr"], row["push_err"]) if row else ("", "")
        if wppush.is_wp(addr) and (not on or (key and key != vapid(conn))):
            addr = ""
        if on and wppush.is_wp(had) and not wppush.is_wp(addr):      # 옮긴 폰이 새 주소 없이 알렸다
            addr = mark = had
            gone = fcm.is_dead(had)
        else:
            mark = wppush.dead_mark(addr) if renew and addr else ""
            gone = bool(mark) and (had == mark or (had == addr and err == "gone"))
        if on and wppush.is_wp(addr) and not back:
            server = permit = ""
        conn.execute("UPDATE app_phone SET server=?, permit=?, addr=?, push_at=?, push_err=? WHERE id=? AND off_at=''",
                     (server, permit, mark if gone else addr, _now(), "gone" if gone and not permit else "", phone_id))
        _write_switch(conn)
    if live:
        _write_marker(cid)
    return gone and renew


def push_results(conn, results):
    """보낸 결과를 폰 행에 적는다 — `(폰 번호, 보낼 때 쓴 허가증, 보낼 때 쓴 폰 주소, 오류 낱말[, 직접 길이 그 주소가 죽었다고 들었나])` 묶음, 빈 낱말이
    성공이다(길이 허가증뿐이면 주소는 빈 글). 죽었다고 들은 주소는 낱말과 상관없이 죽은 표지로 바꾼다 — 허가증 길이 되거나 다른 까닭으로 졌어도 그 주소는 죽었다.
    성공은 `push_err` 를 지우고 `push_at` 을 적고, 보낸 때를 `app_mark` 의 `sent` 에 적는다(어느 길이든 — 길이 그새 바뀌었어도 간 것은 간 것이다). 죽은 폰(`gone`)이 있으면 스위치도 같은 트랜잭션에서 맞춘다. 그 사이 길(허가증·주소 짝)이
    바뀌었거나 끊겼거나 이미 죽은 폰, 붙든 폰(`held` — `set_push` 가 푸는 것이라 늦은 답이 덮지 않는다)은 건드리지 않는다 — 옛 길에 온 답이 새로 이은 폰을 죽이거나, 늦은 답이 죽은 폰을 스위치 모르게 살리지
    않는다. 커밋은 부르는 쪽(`tx`)."""
    for phone_id, permit, addr, word, *dead in results:
        conn.execute("UPDATE app_phone SET push_err=?, push_at=CASE WHEN ?='' THEN ? ELSE push_at END "
                     f"WHERE id=? AND permit=? AND addr=? AND {TARGET_WHERE} AND push_err<>'held'",
                     (word, word, _now(), phone_id, permit, addr))
        if not word:
            _mark(conn, phone_id, SENT_MARK, _now())
        if any(dead):
            conn.execute("UPDATE app_phone SET addr=? WHERE id=? AND permit=? AND addr=? AND off_at='' AND push_err<>'held'",
                         (wppush.dead_mark(addr), phone_id, permit, addr))
    if any(r[3] == "gone" for r in results):
        _write_switch(conn)


def off(conn, phone_id):
    """폰을 끊는다 — 끊은 때를 적고 허가증·폰 주소·잠그는 열쇠를 비우고, 그 폰이 알린 파일 목록을 지우고(`phonefiles.forget`), 알림에서
    누르고 아직 안 넘어간 답을 버리고(`phoneanswer.drop`), 한눈 알림을 켠 줄(`glance_phone`)을 지운다. 산 폰이 아니었으면 False. 모두 한 트랜잭션이다."""
    import phoneanswer     # 지연 — 결정 모듈을 끌고 온다
    import phonefiles      # 지연 — 그 모듈이 이 모듈을 싣는다
    with tx(conn):
        cur = conn.execute("UPDATE app_phone SET off_at=?, permit='', addr='', seal_key='' WHERE id=? AND off_at=''", (_now(), phone_id))
        if cur.rowcount == 1:
            phonefiles.forget(conn, phone_id)
            phoneanswer.drop(conn, phone_id)
            conn.execute("DELETE FROM glance_phone WHERE phone_id=?", (phone_id,))
        _write_switch(conn)
    _menu_sync(conn)
    return cur.rowcount == 1


def _menu_phone(on):
    """이은 폰이 있나를 메뉴에 알린다 — 「폰 녹음」 칸(`ui.APP_REC`)은 하나라도 있을 때만 선다(이슈 #20594 판 4)."""
    import ui      # 지연 — 알림을 보내는 배치 프로세스가 이 모듈을 실을 때 화면 모듈까지 싣지 않는다
    ui.set_app_phone(on)


def _menu_sync(conn):
    _menu_phone(conn.execute("SELECT 1 FROM app_phone WHERE off_at='' LIMIT 1").fetchone() is not None)


def warm_menu():
    """콘솔 기동(과 미리 짓기)이 내 메뉴를 읽기 전에 한 번 — 모집단이 먼저 서야 한다. 못 읽으면 칸이 없는 채로 뜬다."""
    try:
        conn = tracker.connect()
        try:
            _menu_sync(conn)
        finally:
            conn.close()
    except sqlite3.Error:
        pass


def phones(conn):
    """산 폰 목록(설정 화면용) — 토큰 해시·허가증·폰 주소·잠그는 열쇠는 안 낸다. `push` 는 `on`(보냄: 허가증이 있거나, 폰 주소가 있고 이 관제소에 키가 있다)·`none`(보낼 길 없음)·`dead`(폰 주소가 죽음),
    `marks` 는 앱이 쓰면서 확인한 것(`{낱말: {"first", "last"}}`),
    `push_err` 는 마지막 보내기 실패 낱말(비면 정상)이라 화면이 까닭을 말할 수 있다. `has_addr` 는 산 폰 주소를 알렸나(주소 자체는 안 낸다) — 주소만 있고
    이 관제소에 키가 없는 폰은 `push` 가 `none` 이고 아직 한 번도 안 보냈으면 `push_err` 도 비어, 이것이 없으면 「주소를 안 알렸다」와 가를 수 없다. `way` 는 알림이 갈 길 — `own`(이 관제소가 직접: 키가 있고 폰 주소가
    있다), `wp`(이 관제소가 자기 키로 바로: `wp:` 주소가 살아 있고 `vapid` 가 있다), `server`(팀 서버 허가증), 모두 아니면 빈 글.

    `moved` 는 옮긴 폰인가다(`wp:` 주소가 죽었어도 참). 옮긴 폰의 허가증은 물러서기를 켰을 때만 길로 친다. 키를 못 읽어 보낼 길이 없으면 아직 안 보냈어도 `push_err` 를
    `no_key` 로 채워 낸다(행에는 안 적는다). `sent_at`·`got_at` 은 마지막으로 보낸 때와 폰이 받은 때이고 `marks` 에는 안 넣는다."""
    own, wp_ok, back = own_push(), bool(vapid(conn)), fallback_on(conn)
    got = {}
    for r in conn.execute("SELECT phone_id,k,first_at,last_at FROM app_mark"):
        got.setdefault(r["phone_id"], {})[r["k"]] = {"first": r["first_at"], "last": r["last_at"]}
    out = []
    for r in conn.execute("SELECT id,label,created,last_at,permit,addr,push_at,push_err FROM app_phone WHERE off_at='' ORDER BY id"):
        # 주소만 있는 폰은 이 관제소에 키가 있어야 보낼 길이 있다 — 키가 없으면 길 없는 폰과 같은 낱말이다
        addr = bool(r["addr"]) and not fcm.is_dead(r["addr"])
        moved, err, ticks = wppush.is_wp(r["addr"]), r["push_err"], got.get(r["id"], {})
        if moved:
            way = "wp" if addr and wp_ok else ("server" if r["permit"] and back else "")
        else:
            way = "own" if own and addr else ("server" if r["permit"] else "")
        push = "dead" if err == "gone" or (moved and not addr and not way) else ("on" if way else "none")
        if moved and push == "none":
            err = err or "no_key"
        sent, came = (ticks.pop(k, {}).get("last", "") for k in (SENT_MARK, "got"))
        out.append({"id": r["id"], "label": r["label"], "created": r["created"], "last_at": r["last_at"],
                    "push": push, "way": way, "has_addr": addr, "push_at": r["push_at"], "push_err": err,
                    "moved": moved, "sent_at": sent, "got_at": came, "marks": ticks})
    return out


def push_targets(conn):
    """알림을 보낼 폰 — 산 폰 가운데 허가증이나 폰 주소가 있고 그 주소가 죽지 않은 것."""
    return conn.execute(f"SELECT * FROM app_phone WHERE {TARGET_WHERE} ORDER BY id").fetchall()


def own_push():
    """이 관제소가 폰에 직접 보낼 키를 가졌나 — 키 파일이 있고 네 칸이 찼다. 네트워크는 기다리지 않는다."""
    return SENDER.ready()


def direct_on(conn):
    """「이 관제소가 폰으로 바로 보내기」가 켜졌나 — 설정만 본다. 키 파일이 없어도 참이라, 키를 잃은 관제소가 말없이 팀 서버로 돌아가지 않는다."""
    return tracker.setting_get(conn, DIRECT_KEY) == "1"


def stayed(conn, phone_id, addr):
    """폰이 방금 알린 것(`addr` 는 그 주소)이 옮긴 폰의 길을 못 바꿨나 — 새 `wp:` 주소가 없고 물러서기도 꺼져 허가증까지 버렸다. 앱이 이것을 모르면
    알림이 안 오는데 켜졌다고 말한다."""
    if wppush.is_wp(addr) or fallback_on(conn) or not direct_on(conn):
        return False
    row = conn.execute("SELECT addr FROM app_phone WHERE id=? AND off_at=''", (phone_id,)).fetchone()
    return row is not None and wppush.is_wp(row["addr"])


def fallback_on(conn):
    """바로 보내기가 지면 팀 서버로 돌리나 — 바로 보내기와 함께 켜졌을 때만 참이다."""
    return direct_on(conn) and tracker.setting_get(conn, FALLBACK_KEY) == "1"


def vapid(conn):
    """앱에 줄 공개 키 — 바로 보내기가 켜졌고 키를 읽을 수 있을 때만, 아니면 빈 글. 꺼진 관제소는 키 파일을 만지지 않는다."""
    return WP_SENDER.public() if direct_on(conn) else ""


def cert_mark():
    """(지문 43자, 확인 글자) — 이 콘솔 프로세스가 TLS 를 실을 때 읽어 둔 첫 인증서의 것. 인증서를 안 실었거나(평문·사외 길만 열었거나)
    다른 프로세스면 None. 파일을 지금 다시 읽지 않는다 — 갈아 끼우고 아직 안 껐다 켰으면 폰이 만날 인증서는 실려 있는 쪽이다."""
    return tlsserve.leaf_mark(config.TLS_CERT)


def join_info():
    """폰을 QR 로 잇는 데 쓸 값 — `{"url", "mark", "print"}`, 못 쓰면 `{"why": "loopback"|"http"|"long"|"cert"}`(앞의 것부터 가린다).
    주소는 `config.OPS_SVC_BASE` 에서 끝 `/` 를 뗀 것이고 https 만 된다."""
    url = (config.OPS_SVC_BASE or "").rstrip("/")
    try:
        p = urllib.parse.urlsplit(url)
        host = p.hostname
    except ValueError:
        return {"why": "http"}
    if sitecfg.is_loopback(host):
        return {"why": "loopback"}
    if p.scheme != "https":
        return {"why": "http"}
    if not qr.fits(QR_FIXED + len(url.encode("utf-8"))):          # 그림을 못 그릴 길이는 코드를 만들기 전에 가른다
        return {"why": "long"}
    mark = cert_mark()
    if mark is None:
        return {"why": "cert"}
    return {"url": url, "mark": mark[0], "print": mark[1]}


def qr_answer(conn):
    """`POST /api/app/qr` 의 답 → `(HTTP 코드, 본문)`. 잇을 수 있으면 코드를 만들어 `WDAPP1 <주소> <코드> <지문> <console_id>` 글의 QR 을 싣고
    (코드·글은 이 답에만 — 아무 데도 적지 않는다), 못 이으면 코드를 만들지 않고 409 와 까닭."""
    info = join_info()
    if "why" in info:
        return 409, {"error": info["why"], "message": _WHY[info["why"]]}
    cid = console_id(conn)
    code = new_code()
    try:
        svg = qr.svg(f"{QR_HEAD} {info['url']} {code} {info['mark']} {cid}")
    except BaseException:
        with _LOCK:
            _CODES.pop(code, None)             # 그림을 못 그렸으면 코드도 쓸 곳이 없다 — 20칸 자리를 차지하지 않게
        raise
    return 200, {"code": code, "ttl": CODE_TTL, "url": info["url"], "print": info["print"], "svg": svg}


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


def _mark(conn, phone_id, k, at):
    """확인한 것 한 행 — 처음 때는 가장 이른 것, 마지막 때는 가장 늦은 것이 남는다. 커밋은 부르는 쪽."""
    conn.execute("INSERT INTO app_mark(phone_id,k,first_at,last_at) VALUES(?,?,?,?) ON CONFLICT(phone_id,k) "
                 "DO UPDATE SET first_at=min(first_at,excluded.first_at), last_at=max(last_at,excluded.last_at)", (phone_id, k, at, at))


def marks(conn, phone_id, items):
    """앱이 쓰이면서 확인한 것을 `app_mark` 에 적는다 — 폰과 낱말마다 한 행이고, 처음 때는 가장 이른 것, 마지막 때는 가장 늦은 것이 남는다.
    모르는 낱말(앱이 먼저 새 낱말을 보낼 수 있다)과 꼴이 틀린 항목은 건너뛴다. 적은 수를 돌려준다. 시각 규칙은 `seen` 과 같다."""
    now = datetime.datetime.now()
    n = 0
    for it in items:
        if not isinstance(it, dict):
            continue
        k, at = it.get("k"), _seen_at(it.get("at"), now)
        if not isinstance(k, str) or k not in MARK_KINDS or at is None:
            continue
        _mark(conn, phone_id, k, at)
        n += 1
    conn.commit()
    return n
