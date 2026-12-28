"""직접 주소의 문(이슈 #20757) — 등록한 기기만 직접 주소(8097)와 미리보기(8100)를 연다. 기기 표, 코드, 쿠키, 표, 통과 쿠키, 판정을 여기 한 곳이 든다.

문 앞에 서는 값은 셋이다. 기기 쿠키(`wdd_…`, DB 에는 sha256 만 — 끊으면 다음 요청부터 막힌다), 통과 쿠키(`wds_<만료>_<서명>`, 공유 토큰을 읽을 수 있는
쪽만 만들고 저장하지 않는다), 표(32자, 쿠키가 안 실리는 격리 문서의 주소에 붙는다). 둘은 같은 이름의 쿠키에 실리고 값의 머리로 가른다.

`who` 는 문이 꺼져 있어도 부른다 — `last_at` 이 적혀야 `ready` 가 켜기를 허락한다. 쿠키 꼴이 어떻게 틀려도 예외 없이 「등록 안 함」이고, 표를 못 읽으면
`sqlite3.Error` 를 그대로 올린다(부르는 쪽이 503 으로 낸다 — 열어 주지 않는다). 코드는 콘솔 메모리에만 있다. 쿠키·코드·표의 값은 로그와 예외 글에 싣지 않는다."""
import contextlib
import datetime
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from dataclasses import dataclass

import applink  # 코드의 글자와 길이를 폰 잇기와 함께 쓴다
import auth
import config
import relayproto
import sitecfg
import tlsserve
import tracker
import wdhome

SETTING = "door.on"                 # `defaults.SPECS` 밖 — 일반 설정 폼으로 켜지면 등록한 기기 없이 스스로 잠긴다
TURNED = "door.turned"              # 토큰을 바꾼 때 — 값이나 지문은 적지 않는다
UNTURNED = "토큰을 아직 바꾸지 않았습니다. 전에 직접 주소를 연 사람은 그 화면에 실렸던 토큰으로 문을 지날 수 있습니다."
TURN_CMD = "watchdog door rotate --yes"
DEVICE_PREFIX, PASS_PREFIX = "wdd_", "wds_"
CODE_TTL = 300                      # 아래 넷은 안전 막이라 코드 상수다(설정으로 안 뺀다)
PASS_TTL = 24 * 3600
TICKET_SLOT = 12 * 3600             # 지금 칸과 바로 앞 칸을 받는다 — 여는 도중에 끊기지 않게
COOKIE_MAX_AGE = 400 * 24 * 3600
CODE_MAX = 20                       # 메모리에 두는 코드 수 — 넘으면 가장 묵은 것부터 버린다
LAST_AT_GAP_SEC = 600
TOUCH_WAIT_MS = 200                 # 마지막 쓴 때를 적으려고 화면을 세우지 않는다 — 못 적으면 다음 요청이 적는다
CACHE_SEC = 2                       # `active()` 는 요청마다 불린다
LABEL_MAX = 40
LABEL_DEFAULT = "기기"
RENEW_SEC = 24 * 3600              # 쿠키의 남은 기한을 늘리는 틈 — 콘솔 메모리에만 있어 다시 뜨면 한 번 더 늘린다

_DEVICE_RE = re.compile(r"wdd_[A-Za-z0-9_-]{43}")           # `token_urlsafe(32)`
_PASS_RE = re.compile(r"wds_([0-9]{1,12})_([0-9a-f]{32})")
_ASSET_RE = re.compile(r"/assets/[A-Za-z0-9._-]+\.(?:png|svg|woff2)")
_APP_RE = re.compile(r"/api/app/([A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*)")
_TOOL_RE = re.compile(r"/api/tool/v1/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*")

_clock = time.monotonic             # 캐시의 시계(시험이 갈아 끼운다)
_cache = None                       # (DB 경로, 켬, 읽은 때)
_gen = 0                            # `set_on` 이 올린다 — 그 전에 읽기 시작한 `active()` 가 옛 값을 캐시에 되쓰지 않게
_RENEWED = {}                       # 기기 번호 → 쿠키를 마지막으로 늘린 때(값은 두지 않는다)
_CODES = {}                         # 코드 → 만료(epoch 초). 순서가 곧 만든 순서다
_LOCK = threading.Lock()


class DoorUnknown(Exception):
    """문이 켜졌는지 한 번도 읽지 못했다."""


@dataclass(frozen=True)
class Device:
    id: int                         # 통과 쿠키는 0
    label: str
    kind: str                       # 'device' | 'pass'

    @property
    def key(self):
        """`ticket` 에 주는 기기 열쇠. 통과 쿠키는 만료를 표에서 되짚을 수 없어 하나다."""
        return f"dev:{self.id}" if self.kind == "device" else "pass"


def reset_for_tests():
    global _cache, _gen
    with _LOCK:
        _cache = None
        _gen += 1
        _CODES.clear()
        _RENEWED.clear()


# ── 켜짐 ──────────────────────────────────────────────────────────────────

def can_stand():
    """문이 설 수 있는 관제소인가 — 루프백에만 묶인 곳(팀원 관제소, 사본 콘솔)은 그 PC 밖에서 닿지 않는다. 앞문(`[console] redirect`)이 있으면 루프백이어도
    밖에서 온다. `WATCHDOG_DOOR=1` 은 시험이 루프백에 세우는 자리다."""
    return (os.environ.get("WATCHDOG_DOOR") == "1" or not sitecfg.is_loopback(config.CONSOLE_BIND)
            or bool(config.CONSOLE_REDIRECT))


def active():
    """문이 켜져 있나. DB 를 못 읽으면 마지막으로 읽은 값이고, 읽은 적이 없으면 `DoorUnknown` 이다."""
    global _cache
    if not can_stand():
        return False
    gen = _gen                      # 캐시보다 먼저 읽는다
    path, now, hit = tracker.DB_PATH, _clock(), _cache
    if hit is not None and hit[0] != path:
        hit = None
    if hit is not None and now - hit[2] < CACHE_SEC:
        return hit[1]
    try:
        conn = auth.light_connect()
        try:
            on = tracker.setting_get(conn, SETTING) == "1"
        finally:
            conn.close()
    except sqlite3.Error:
        if hit is not None:
            return hit[1]
        raise DoorUnknown("문의 설정을 읽지 못했다") from None
    with _LOCK:
        if gen == _gen:
            _cache = (path, on, now)
        elif _cache is not None and _cache[0] == path:
            on = _cache[1]          # 읽는 사이에 켜거나 껐다 — 방금 쓴 값이 맞다
    return on


def ready(conn):
    """켜도 되면 빈 글, 아니면 사람이 읽을 까닭. 등록한 뒤 쓴 적이 있는 기기가 있어야 한다 — 쿠키가 안 실리는 브라우저만 등록하고 켜면 스스로 잠긴다."""
    rows = devices(conn)
    if not rows:
        return "아직 등록한 기기가 없습니다. 쓰는 기기를 먼저 등록해 주세요."
    if not any(r["last_at"] for r in rows):
        return "등록한 뒤 접속한 기기가 아직 없습니다. 등록한 기기에서 관제소 화면을 한 번 열어 주세요."
    return ""


def set_on(conn, on):
    global _cache, _gen
    conn.execute("BEGIN IMMEDIATE")     # 보고 적는 사이에 다른 창이 마지막 기기를 끊으면 0대로 켜져 스스로 잠긴다
    try:
        why = ready(conn) if on else ""
        if why:
            raise ValueError(why)
        tracker.setting_set(conn, SETTING, "1" if on else "0")      # 여기서 확정된다
    except BaseException:
        conn.rollback()
        raise
    with _LOCK:
        _gen += 1
        _cache = (tracker.DB_PATH, bool(on), float("-inf"))     # 다음 물음은 DB 를 다시 읽고, 못 읽으면 방금 쓴 값이다


def mark_turned(conn):
    tracker.setting_set(conn, TURNED, _iso(time.time()))


def unturned(conn):
    """이 관제소에서 토큰을 바꾼 적이 없나. 문이 생기기 전의 화면에는 토큰 파일의 값이 실려 나갔고, 그 값은 바꿀 때까지 문을 지난다."""
    return not tracker.setting_get(conn, TURNED)


def turn_note(conn):
    """터미널에 찍을 한 줄, 알릴 것이 없으면 빈 글."""
    return f"{UNTURNED} 바꾸려면: {TURN_CMD}" if unturned(conn) else ""


# ── 코드와 등록 ──────────────────────────────────────────────────────────

def new_code(now=None):
    now = time.time() if now is None else now
    code = "".join(secrets.choice(applink.CODE_ALPHABET) for _ in range(applink.CODE_LEN))
    with _LOCK:
        for k in [k for k, exp in _CODES.items() if exp <= now]:
            del _CODES[k]
        while len(_CODES) >= CODE_MAX:
            del _CODES[next(iter(_CODES))]
        _CODES[code] = now + CODE_TTL
    return code


def _take_code(typed, now):
    """산 코드면 지우고 (코드, 만료), 아니면 None. 찾기와 지우기가 한 잠금 안이라 한 코드로 둘이 와도 하나만 받는다."""
    if not isinstance(typed, str):
        return None
    raw = re.sub(r"[\s-]", "", typed).upper().encode("utf-8", "replace")     # 화면은 `K7MW-3QXA` 꼴로 보인다
    with _LOCK:
        for code, exp in _CODES.items():
            if hmac.compare_digest(code.encode("ascii"), raw):
                del _CODES[code]
                return (code, exp) if exp > now else None
    return None


def _iso(now):
    return datetime.datetime.fromtimestamp(now).isoformat(timespec="seconds")


def _hash(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _clean_label(label):
    s = label if isinstance(label, str) else ""
    # 제어·방향·보이지 않는 글자(C 로 시작하는 갈래, 외로운 서로게이트도 든다)와 줄 가름 — 문이 꺼진 동안 누구나 적는 글이 `watchdog door list` 로 터미널에 찍힌다
    s = "".join(c for c in s if unicodedata.category(c)[0] != "C" and c not in "\u2028\u2029").strip()
    return s[:LABEL_MAX].strip() or LABEL_DEFAULT


def _insert(conn, label, now):
    value = DEVICE_PREFIX + secrets.token_urlsafe(32)
    with conn:
        conn.execute("INSERT INTO door_device(label,hash,created) VALUES(?,?,?)", (_clean_label(label), _hash(value), _iso(now)))
    return value


def register(conn, code, label, *, now=None):
    """코드로 등록해 쿠키 값을 낸다. 틀린·지난·쓴 코드는 모두 None. DB 쓰기가 지면 코드를 되살리고 예외를 올린다."""
    now = time.time() if now is None else now
    taken = _take_code(code, now)
    if taken is None:
        return None
    try:
        return _insert(conn, label, now)
    except BaseException:
        with _LOCK:
            _CODES[taken[0]] = taken[1]
        raise


def register_open(conn, label):
    """코드 없이 등록 — 문이 꺼져 있을 때만 부른다(부르는 쪽이 가른다)."""
    return _insert(conn, label, time.time())


def devices(conn):
    rows = conn.execute("SELECT id,label,created,last_at FROM door_device WHERE off_at='' ORDER BY id").fetchall()
    return [{"id": r["id"], "label": r["label"], "created": r["created"], "last_at": r["last_at"]} for r in rows]


def off(conn, device_id):
    if not isinstance(device_id, int) or not 0 < device_id < 2 ** 63:       # sqlite 의 정수 밖이면 묶기에서 던진다
        return False
    with conn:
        cur = conn.execute("UPDATE door_device SET off_at=? WHERE id=? AND off_at=''", (_iso(time.time()), device_id))
    return cur.rowcount > 0


# ── 토큰에서 파생한 것 ──────────────────────────────────────────────────────

def _shared_token():
    """통과 쿠키를 견줄 공유 토큰. 토큰 원천을 묶지 않는 프로세스(8100)는 파일을 읽는다. 못 읽으면 빈 값(통과 없음)."""
    token = auth.shared_token()
    if token:
        return token
    wdhome.refuse_live_in_test(config.TOKEN_PATH, "토큰 파일")
    try:
        with open(config.TOKEN_PATH, encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, UnicodeError):
        return ""


def _sign(token, message):
    return hmac.new(token.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


def file_token_ok(headers):
    """머리의 토큰이 토큰 파일의 값 그대로인가. 토큰 원천을 묶지 않는 프로세스(8100)에서도 재야 해서 `auth.file_token_ok` 와 따로 둔다."""
    token, sent = _shared_token(), headers.get("X-Watchdog-Token", "")
    return bool(token and sent) and hmac.compare_digest(sent.encode("utf-8"), token.encode("utf-8"))


def page_token(token):
    """화면에 싣는 토큰. 쓰기 라우트는 받지만 문은 통과로 치지 않는다."""
    return _sign(token, "wd-page-1") if token else ""


def session_pass(token, now=None):
    if not token:
        return ""
    until = str(int(time.time() if now is None else now) + PASS_TTL)
    return f"{PASS_PREFIX}{until}_{_sign(token, f'wd-door-pass|{until}')[:32]}"


def _ticket_at(token, key, prefix, slot):
    return _sign(token, f"wd-door-ticket|{key}|{slot}|{prefix}")[:32]


def pass_cookie(token, now=None):
    """`POST /api/door/pass` 의 답 — 토큰 파일의 값을 가진 쪽(헤드리스 브라우저)이 심을 통과 쿠키의 이름, 값, 만료(epoch 초)."""
    value = session_pass(token, now)
    match = _PASS_RE.fullmatch(value)
    return {"name": _cookie_name(), "value": value, "expires": int(match.group(1))}


def local_pass_cookie():
    """이 PC 의 토큰 파일로 지은 통과 쿠키(`pass_cookie` 꼴), 토큰을 못 읽으면 None — 콘솔에 묻지 않고 제 화면을 찍는 쪽(`capture shot`)이 쓴다."""
    token = _shared_token()
    return pass_cookie(token) if token else None


def ticket(token, device_key, prefix, now=None):
    if not token:
        return ""
    key = "pass" if device_key.startswith("pass") else device_key
    return _ticket_at(token, key, prefix, int(time.time() if now is None else now) // TICKET_SLOT)


def ticket_owner(conn, token, value, prefix, now=None):
    """표를 낸 산 기기(또는 통과 쿠키). 아니면 None."""
    if not token or not isinstance(value, str) or not relayproto.TICKET_RE.fullmatch(value):
        return None
    slot = int(time.time() if now is None else now) // TICKET_SLOT

    def made_for(key):
        return any(hmac.compare_digest(_ticket_at(token, key, prefix, s), value) for s in (slot, slot - 1))

    if made_for("pass"):
        return Device(0, "", "pass")
    for row in devices(conn):
        if made_for(f"dev:{row['id']}"):
            return Device(row["id"], row["label"], "device")
    return None


# ── 요청의 판정 ────────────────────────────────────────────────────────────

def _cookie_name():
    return f"wd_dev_{config.CONSOLE_PORT}"          # 다른 프로세스(8100)에서도 콘솔 포트다 — 같은 쿠키를 본다


def cookie(value, *, clear=False):
    """`Set-Cookie` 값. `Secure` 는 콘솔이 평문으로 뜨는 곳에서만 뺀다."""
    secure = "" if tlsserve.plain_bind(config.CONSOLE_BIND, config.TLS_CERT) else " Secure;"
    return (f"{_cookie_name()}={'' if clear else value}; Path=/; HttpOnly;{secure} SameSite=Lax; "
            f"Max-Age={0 if clear else COOKIE_MAX_AGE}")


def _cookie_value(headers):
    """기기 쿠키의 값. `Cookie` 줄이 둘이거나 같은 이름이 둘이면 어느 것인지 모르니 없는 것으로 본다(브라우저는 한 줄만 보낸다)."""
    get_all = getattr(headers, "get_all", None)
    if get_all is not None:
        lines = get_all("Cookie") or []
    else:
        lines = [headers.get("Cookie") or ""]
    if len(lines) != 1:
        return ""
    name = _cookie_name()
    found = [val for key, sep, val in (p.strip().partition("=") for p in str(lines[0]).split(";")) if sep and key == name]
    return found[0] if len(found) == 1 else ""


def _pass_owner(match, now):
    token = _shared_token()
    until, mac = match.group(1), match.group(2)
    if not token or not hmac.compare_digest(_sign(token, f"wd-door-pass|{until}")[:32], mac) or int(until) <= now:
        return None
    return Device(0, "", "pass")


def _touch(conn, row, now):
    """`last_at` 을 10분에 한 번 적는다. 쓰기가 져도(잠긴 DB) 산 기기를 돌려보내지 않는다."""
    try:
        if now - datetime.datetime.fromisoformat(row["last_at"]).timestamp() < LAST_AT_GAP_SEC:
            return
    except (TypeError, ValueError):
        pass
    wait = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute(f"PRAGMA busy_timeout={TOUCH_WAIT_MS}")
    try:
        with conn:
            conn.execute("UPDATE door_device SET last_at=? WHERE id=?", (_iso(now), row["id"]))
    except sqlite3.Error:
        with contextlib.suppress(sqlite3.Error):
            conn.rollback()
    finally:
        conn.execute(f"PRAGMA busy_timeout={wait}")


def carries(headers):
    """기기나 통과 쿠키의 꼴을 갖춘 값이 실렸나 — 부르는 쪽이 DB 를 열지 정한다. 산 기기인지는 `who` 가 가린다."""
    value = _cookie_value(headers)
    return bool(_DEVICE_RE.fullmatch(value) or _PASS_RE.fullmatch(value))


def renewal(headers, device, now=None):
    """쿠키의 기한을 하루에 한 번 늘리는 `Set-Cookie` 값, 늘릴 때가 아니면 빈 글. 통과 쿠키는 늘리지 않는다."""
    now = time.time() if now is None else now
    value = _cookie_value(headers)
    if device is None or device.kind != "device" or not _DEVICE_RE.fullmatch(value):
        return ""
    with _LOCK:
        if 0 <= now - _RENEWED.get(device.id, float("-inf")) < RENEW_SEC:
            return ""
        _RENEWED[device.id] = now
    return cookie(value)


def who(conn, headers, now=None):
    """요청의 쿠키가 가리키는 산 기기나 통과 쿠키, 아니면 None. 기기 쿠키가 아니면 DB 를 읽지 않는다.

    `conn` 은 이 물음만 쓰는 짧은 연결이어야 한다 — `_touch` 가 그 연결에서 확정하거나 되돌려, 처리기와 나눠 쓰면 하다 만 쓰기가 함께 확정되거나 사라진다."""
    now = time.time() if now is None else now
    value = _cookie_value(headers)
    match = _PASS_RE.fullmatch(value)
    if match:
        return _pass_owner(match, now)
    if not _DEVICE_RE.fullmatch(value):
        return None
    digest = _hash(value)
    row = conn.execute("SELECT id,label,hash,last_at FROM door_device WHERE hash=? AND off_at=''", (digest,)).fetchone()
    if row is None or not hmac.compare_digest(row["hash"], digest):
        return None
    _touch(conn, row, now)
    return Device(row["id"], row["label"], "device")


# ── 경로와 이름 ────────────────────────────────────────────────────────────

def public_path(raw_path):
    """등록 없이 여는 주소인가. 풀지 않은 경로를 글자 그대로 견준다 — `%61`, `..`, `//` 는 어느 것도 맞지 않는다."""
    path = raw_path.split("?", 1)[0]
    return path in ("/device", "/favicon.ico", "/relay/up") or bool(_ASSET_RE.fullmatch(path))


def own_token_path(raw_path):
    """제 토큰을 스스로 재는 문(폰 앱, 바깥 도구)인가. `code`·`qr` 은 화면에서 부르는 것이라 문을 지나야 한다."""
    path = raw_path.split("?", 1)[0]
    app = _APP_RE.fullmatch(path)
    if app:
        return app.group(1) not in ("code", "qr")
    return bool(_TOOL_RE.fullmatch(path))


_BROWSERS = (("Edge", ("Edg/", "EdgA/", "EdgiOS/")), ("Samsung Internet", ("SamsungBrowser/",)),
             ("Firefox", ("Firefox/", "FxiOS/")), ("Chrome", ("Chrome/", "CriOS/")), ("Safari", ("Safari/",)))
_SYSTEMS = (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"), ("CrOS", "ChromeOS"),
            ("Mac OS X", "macOS"), ("Linux", "Linux"))     # 순서 — Android 글에는 Linux 가, iPhone 글에는 Mac OS X 가 함께 든다


def default_label(user_agent):
    ua = user_agent if isinstance(user_agent, str) else ""
    browser = next((name for name, marks in _BROWSERS if any(m in ua for m in marks)), "")
    system = next((name for mark, name in _SYSTEMS if mark in ua), "")
    return " · ".join(p for p in (browser, system) if p) or LABEL_DEFAULT
