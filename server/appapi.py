"""폰 앱 끝점(이슈 #20594 판 1) — 자기 관제소의 알림을 안드로이드 앱으로 보내는 길의 팀 서버 쪽.

팀 서버는 잠근 글(`s`)을 Firebase 에 넘겨 **허가증이 가리키는 폰 하나**에만 보낸다. 잠근 열쇠는 관제소와 폰만 갖고 있어 서버는
글을 못 읽는다. 끝점은 다섯이다(`/api/app/…`, 계약은 계획서의 「팀 서버」 표).

- **쿠키 끝점**(`me`·`permit`) — 로그인 쿠키에 더해 `Sec-Fetch-Site: none` 과 `X-WD-App: 1` 을 요구한다. 브라우저 화면은
  `Sec-Fetch-Site` 를 바꾸지 못해, 같은 출처의 다른 사람 관제소 화면(`/c/…`)이 이 끝점을 못 부른다. 머리 검사가 로그인보다 앞서
  서서 답이 로그인 여부에 안 달린다(403 `app_only`, 머리가 겹쳐 둘이어도 같다). 로그인이 없으면 401 `login`(쪽 넘김이 아니라 JSON).
- **허가증 끝점**(`send`·`permit/addr`·`permit/off`) — 관제소나 쿠키 없는 폰이 부른다. 허가증(`wdn_…`)만으로 가른다. 서버의
  쪽 넘김·폼 CSRF 검사는 포털 화면 몫이라 이 길에는 걸리지 않고, 걸지도 않는다.
- **허가증**은 `conntoken` 처럼 sha256 만 둔다. 사람이 꺼졌거나 지워졌으면(`user` 와 맞붙여 잰다) 곧바로 401 `permit` 이다.
  사람마다 산 허가증 10개, 넘으면 가장 오래된 것부터 끈다.
- **한도**는 Firebase 를 부르기 **앞**에서 잰다 — 허가증마다 1분 60건(메모리)과 하루 2,000건(`tooltoken.take` 처럼 UPDATE 한 줄).
  Firebase 가 `gone` 을 알리면 그 허가증의 `addr` 을 죽은 표지(`fcm.dead_mark`, 앞 판은 빈 글)로 바꾼다. 새 주소가 `permit/addr` 로 올
  때까지 Firebase 를 부르지 않고 410 이다.
- **죽은 주소를 다시 들고 온 앱**(판 4) — 폰의 Firebase 는 죽은 주소를 산 것으로 들고 있어 앱이 같은 주소를 또 알린다. `permit/addr` 의
  `renew: true` 는 「새 주소를 받을 줄 안다」는 앱의 말이다. 그 앱이 표지와 같은 주소를 알리면 200 `{"gone": true}` 로 답하고 죽은 채로 둔다.
  `renew` 가 없는 옛 앱의 주소는 전처럼 그대로 받는다(거절하면 한때의 `gone` 이 영영 남는다).
- `fcm.Sender` 는 프로세스에 하나(`SENDER`, 접근 토큰 캐시) — 처음 쓸 때 `conf.firebase_key_file()` 로 짓는다. Firebase 를 부르는 동안
  DB 연결은 닫혀 있다.

허가증·폰 주소·잠근 글은 로그와 예외 글에 싣지 않는다(서버 한 줄 로그는 경로만 적는다)."""
import collections
import hashlib
import hmac
import json
import re
import secrets
import threading
import time

import fcm
import tracker

from server import app, conf, db, relay, webauth

PREFIX = "wdn_"
PATH = "/api/app"
MAX_BYTES = 8 * 1024
PERMIT_MAX = 10                      # 사람마다 산 허가증
LABEL_MAX = 40
ADDR_MAX = 512
S_MAX = 4000
DAY_MAX = 2000                       # 허가증마다 하루
MINUTE_MAX = 60                      # 허가증마다 1분
MINUTE_SEC = 60
PERMIT_LIFE_DAYS = 30                # 끈 허가증 행을 남겨 두는 날수
ADDR_RE = re.compile(rf"[A-Za-z0-9:_-]{{1,{ADDR_MAX}}}")
TTL_MAX = 86400                      # 관제소가 정할 수 있는 가장 긴 보관(초)
C_RE = re.compile(r"[0-9a-fA-F]{16}")
S_RE = re.compile(rf"(?=.{{1,{S_MAX}}}\Z)[A-Za-z0-9+/]+={{0,2}}")      # 맨 끝 `=` 까지 합쳐 4,000자
PERMIT_RE = re.compile(r"wdn_[A-Za-z0-9_-]{1,124}")           # ASCII 만 — 해시 앞에서 모든 글을 거른다
NO_STORE = (("Cache-Control", "no-store"),)

SENDER = None                        # fcm.Sender — 처음 쓸 때 짓는다(시험은 가짜를 끼운다)
_sender_lock = threading.Lock()
_minute = {}                         # 허가증 id → 1분 안의 보낸 때(monotonic) 줄
_minute_lock = threading.Lock()
_clock = time.monotonic              # 시험이 갈아 끼우는 자리


def _sender():
    global SENDER
    with _sender_lock:
        if SENDER is None:
            SENDER = fcm.Sender(conf.firebase_key_file())
        return SENDER


def _today():
    """오늘 날짜 `YYYY-MM-DD`(시험이 갈아 끼우는 자리)."""
    return time.strftime("%Y-%m-%d")


def _hash(permit):
    return hashlib.sha256(permit.encode("ascii")).hexdigest()


def _permit_digest(permit):
    """허가증 글 → sha256 16진, 허가증 꼴(`wdn_` + ASCII 124자까지)이 아니면 None. 해시 앞에서 한 번에 거른다 —
    외톨이 대리 문자 같은 글이 UTF-8 인코딩 오류로 500 이 되지 않게(`_lookup`·`post_permit_off` 가 같이 쓴다)."""
    if not isinstance(permit, str) or PERMIT_RE.fullmatch(permit) is None:
        return None
    return _hash(permit)


def _ok():
    return app.json_response(200, {}, NO_STORE)


def _fail(code, error, message, headers=()):
    return app.ApiError(code, error, message, tuple(headers) + NO_STORE)


# ── 요청 읽기 ─────────────────────────────────────────────────────────

def _body(req):
    """JSON 객체 본문(상한 8 KiB 는 라우트 행이 잰다 — 넘으면 413) → 사전. 꼴이 틀리면 400."""
    raw = req.body()
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise _fail(400, "bad_request", "본문이 JSON 이 아니다") from None
    if not isinstance(obj, dict):
        raise _fail(400, "bad_request", "본문은 JSON 객체여야 한다")
    return obj


def _text(obj, key, rx):
    v = obj.get(key)
    if not isinstance(v, str) or rx.fullmatch(v) is None:
        raise _fail(400, "bad_request", f"{key} 의 꼴이 틀렸다")
    return v


def _label(obj):
    v = obj.get("label", "")
    if not isinstance(v, str):
        raise _fail(400, "bad_request", "label 은 글이다")
    v = " ".join(v.split())
    if len(v) > LABEL_MAX:
        raise _fail(400, "bad_request", f"label 은 {LABEL_MAX}자까지다")
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:                  # 외톨이 대리 문자 — DB 에 못 쓴다
        raise _fail(400, "bad_request", "label 에 쓸 수 없는 글자가 있다") from None
    return v


def _permit_text(obj):
    """본문의 허가증 글 — 글이 아니면 400, 글이면 꼴을 보지 않고 넘긴다(맞지 않는 글은 조회가 401 로 거른다)."""
    v = obj.get("permit")
    if not isinstance(v, str):
        raise _fail(400, "bad_request", "permit 은 글이다")
    return v


# ── 쿠키 끝점의 문 ────────────────────────────────────────────────────

def _app_only(req):
    """`Sec-Fetch-Site: none` 과 `X-WD-App: 1` 이 각각 정확히 한 번씩 왔나 — 아니면 403 `app_only`(로그인보다 먼저)."""
    if req.headers.get_all("Sec-Fetch-Site") != ["none"] or req.headers.get_all("X-WD-App") != ["1"]:
        raise _fail(403, "app_only", "폰 앱에서만 부를 수 있는 끝점이다")


def _login(req, conn):
    """로그인 쿠키로 `Session` 을 돌려준다(앱 머리는 DB 를 열기 전에 `_app_only` 가 이미 쟀다). 로그인이 없으면 401 `login`."""
    sess = webauth.session(conn, req.headers)
    if sess is None:
        raise _fail(401, "login", "로그인이 필요하다")
    return sess


# ── 허가증 ────────────────────────────────────────────────────────────

def _lookup(conn, permit):
    """허가증 글 → 행 `{id, user_id, addr}` 또는 None. 꼴이 틀린 글은 해시 앞에서 None, 맞으면 해시로 찾고 `compare_digest` 로
    다시 대조하며, 꺼진 허가증·꺼진 사람·지워진 사람·아이디 없는 사람은 None(fail-closed)."""
    digest = _permit_digest(permit)
    if digest is None:
        return None
    row = conn.execute(
        "SELECT p.id, p.user_id, p.addr, p.hash FROM app_permit p JOIN user u ON u.id = p.user_id"
        " WHERE p.hash=? AND p.off_at='' AND u.kind='person' AND u.disabled=0 AND u.github_login<>''",
        (digest,)).fetchone()
    if row is None or not hmac.compare_digest(row["hash"], digest):
        return None
    return {"id": row["id"], "user_id": row["user_id"], "addr": row["addr"]}


def _drop_minute(permit_id):
    with _minute_lock:
        _minute.pop(permit_id, None)


def _issue(conn, user_id, addr, label):
    """새 허가증을 낸다 → 평문. 산 허가증이 열 개를 넘게 되면 가장 오래된 것부터 끈다."""
    permit = PREFIX + secrets.token_urlsafe(32)
    now = tracker._now()
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - PERMIT_LIFE_DAYS * 86400))
    dropped = []
    with db.tx(conn):
        conn.execute("DELETE FROM app_permit WHERE off_at<>'' AND off_at<?", (cutoff,))     # 끈 지 오래된 행은 치운다
        while conn.execute("SELECT COUNT(*) FROM app_permit WHERE user_id=? AND off_at=''",
                           (user_id,)).fetchone()[0] >= PERMIT_MAX:
            # 폰 주소가 죽은 행(빈 글이나 죽은 표지)부터, 없으면 가장 오래된 산 행 — 쓸 수 없는 행이 쓸 수 있는 행보다 먼저 자리를 내놓는다
            old = conn.execute("SELECT id FROM app_permit WHERE user_id=? AND off_at='' ORDER BY addr<>'' AND substr(addr, 1, 1)<>?, id LIMIT 1",
                               (user_id, fcm.DEAD)).fetchone()[0]
            conn.execute("UPDATE app_permit SET off_at=?, addr='' WHERE id=?", (now, old))
            dropped.append(old)
        conn.execute("INSERT INTO app_permit(user_id, hash, addr, label, created) VALUES (?, ?, ?, ?, ?)",
                     (user_id, _hash(permit), addr, label, now))
    for pid in dropped:
        _drop_minute(pid)
    return permit


# ── 한도 ──────────────────────────────────────────────────────────────

def _take_minute(permit_id):
    """1분 몫이 남았으면 한 칸 잡고 True(메모리)."""
    now = _clock()
    with _minute_lock:
        q = _minute.setdefault(permit_id, collections.deque())
        while q and q[0] <= now - MINUTE_SEC:
            q.popleft()
        if len(q) >= MINUTE_MAX:
            return False
        q.append(now)
        return True


def _take_day(conn, permit_id):
    """하루 몫이 남았으면 한 칸 잡고 True, 몫이 찼으면 False. UPDATE 한 줄이라 동시 요청에도 몫을 안 넘는다(`tooltoken.take` 와 같은 꼴).
    그 사이 허가증이 꺼졌으면(찾기와 세기 사이) 401 `permit` 이다."""
    today = _today()
    cur = conn.execute(
        "UPDATE app_permit SET n = CASE WHEN day=? THEN n+1 ELSE 1 END, day=?, last_at=?"
        " WHERE id=? AND off_at='' AND (day<>? OR n<?)", (today, today, tracker._now(), permit_id, today, DAY_MAX))
    conn.commit()
    if cur.rowcount == 1:
        return True
    if conn.execute("SELECT 1 FROM app_permit WHERE id=? AND off_at=''", (permit_id,)).fetchone() is None:
        raise _fail(401, "permit", "허가증이 맞지 않는다")
    return False


# ── 끝점 ──────────────────────────────────────────────────────────────

def get_me(req):
    """`GET /api/app/me` ★ — 앱이 자기 관제소 주소(`base`)와 이 서버의 사정을 읽는다."""
    _app_only(req)
    conn = db.connect()
    try:
        sess = _login(req, conn)
        known = relay.grant_of(conn, sess.user_id) is not None
        online = relay.enabled(conn) and relay.HUB.get(sess.user_id) is not None
    finally:
        conn.close()
    base = f"{conf.public_url()}/c/{sess.login.lower()}"
    return app.json_response(200, {"login": sess.login, "base": base, "online": bool(online), "known": known,
                                   "push": bool(_sender().ready())}, NO_STORE)


def post_permit(req):
    """`POST /api/app/permit` ★ — 이 폰의 허가증을 새로 낸다(평문은 이 답 한 번뿐)."""
    _app_only(req)
    obj = _body(req)
    addr, label = _text(obj, "addr", ADDR_RE), _label(obj)
    conn = db.connect()
    try:
        sess = _login(req, conn)
        permit = _issue(conn, sess.user_id, addr, label)
    finally:
        conn.close()
    return app.json_response(201, {"permit": permit}, NO_STORE)


def post_permit_addr(req):
    """`POST /api/app/permit/addr` — 폰의 Firebase 주소가 바뀌었다. 죽은 표지도 여기서 풀린다. `renew` 를 실은 앱이 죽은 그 주소를 다시
    알리면 아무것도 안 고치고 `{"gone": true}` 다 — 앱이 새 주소를 받아 다시 부른다."""
    obj = _body(req)
    permit, addr, renew = _permit_text(obj), _text(obj, "addr", ADDR_RE), obj.get("renew", False)
    if not isinstance(renew, bool):
        raise _fail(400, "bad_request", "renew 는 true/false 다")
    conn = db.connect()
    try:
        row = _lookup(conn, permit)
        if row is None:
            raise _fail(401, "permit", "허가증이 맞지 않는다")
        with db.tx(conn):
            gone = renew and conn.execute("SELECT 1 FROM app_permit WHERE id=? AND addr=?",
                                          (row["id"], fcm.dead_mark(addr))).fetchone() is not None
            if not gone:
                conn.execute("UPDATE app_permit SET addr=? WHERE id=? AND off_at=''", (addr, row["id"]))
    finally:
        conn.close()
    return app.json_response(200, {"gone": True}, NO_STORE) if gone else _ok()


def post_permit_off(req):
    """`POST /api/app/permit/off` — 허가증을 끈다. 없는 허가증도 200 이다."""
    permit = _permit_text(_body(req))
    digest = _permit_digest(permit)
    pid = None
    if digest is not None:
        conn = db.connect()
        try:
            # 읽고 나서, 산 행이 있을 때만 쓰기 잠금을 연다(안에서 다시 본다) — 모르는 사람이 보낸 헛 허가증이 쓰기 줄에 서지 않게
            if conn.execute("SELECT 1 FROM app_permit WHERE hash=? AND off_at=''", (digest,)).fetchone() is not None:
                with db.tx(conn):
                    row = conn.execute("SELECT id FROM app_permit WHERE hash=? AND off_at=''", (digest,)).fetchone()
                    if row is not None:
                        pid = row["id"]
                        conn.execute("UPDATE app_permit SET off_at=?, addr='' WHERE id=?", (tracker._now(), pid))
        finally:
            conn.close()
    if pid is not None:
        _drop_minute(pid)
    return _ok()


def post_send(req):
    """`POST /api/app/send` — 잠근 글 한 건을 허가증이 가리키는 폰으로 보낸다. 차례: 본문 꼴(400) → 허가증(401) → 죽은 주소(410) →
    한도(429) → Firebase. Firebase 를 부를 때는 DB 연결을 닫은 뒤다. `ttl`(맡아 두는 초)과 `fold`(겹치는 표지)는 없어도 되고 `fcm.Sender.send` 에
    그대로 넘긴다(이슈 #20791). 이 둘을 모르는 앞 판의 서버는 버리고 전처럼 보낸다."""
    obj = _body(req)
    permit = _permit_text(obj)
    c, s = _text(obj, "c", C_RE), _text(obj, "s", S_RE)
    high = obj.get("high", False)
    if not isinstance(high, bool):
        raise _fail(400, "bad_request", "high 는 true/false 다")
    kept = {}
    if "ttl" in obj:
        if type(obj["ttl"]) is not int or not 0 < obj["ttl"] <= TTL_MAX:
            raise _fail(400, "bad_request", f"ttl 은 1부터 {TTL_MAX} 까지의 초다")
        kept["ttl"] = obj["ttl"]
    if "fold" in obj:
        kept["fold"] = _text(obj, "fold", fcm.FOLD_RE)
    conn = db.connect()
    try:
        row = _lookup(conn, permit)
        if row is None:
            raise _fail(401, "permit", "허가증이 맞지 않는다")
        if not row["addr"] or fcm.is_dead(row["addr"]):
            raise _fail(410, "gone", "폰 푸시 주소가 죽었다 — 앱을 열어 새 주소를 보내야 한다")
        if not _take_minute(row["id"]) or not _take_day(conn, row["id"]):
            raise _fail(429, "limit", "보내기 한도를 넘었다", headers=(("Retry-After", str(MINUTE_SEC)),))
    finally:
        conn.close()
    try:
        _sender().send(row["addr"], {"c": c, "s": s}, high=high, **kept)
    except fcm.FcmError as e:
        code = e.code
    else:
        return _ok()
    if code == "gone":
        _mark_gone(row["id"], row["addr"])
        raise _fail(410, "gone", "폰 푸시 주소가 죽었다 — 앱을 열어 새 주소를 보내야 한다")
    if code in ("no_key", "key"):
        raise _fail(503, "no_key", "이 서버는 폰 알림을 보낼 수 없다 — Firebase 키가 없거나 쓸 수 없다")
    if code == "limit":
        raise _fail(429, "limit", "Firebase 가 한도를 알렸다", headers=(("Retry-After", str(MINUTE_SEC)),))
    raise _fail(502, "push", "Firebase 로 보내지 못했다")


def _mark_gone(permit_id, addr):
    """그 주소가 아직 그대로일 때만 죽은 표지를 박는다 — 그 사이 새 주소가 왔으면 건드리지 않는다."""
    conn = db.connect()
    try:
        with db.tx(conn):
            conn.execute("UPDATE app_permit SET addr=? WHERE id=? AND addr=?", (fcm.dead_mark(addr), permit_id, addr))
    finally:
        conn.close()


def routes():
    """서버 라우트 표에 더할 행 — `app.default_routes` 가 싣는다. 본문은 모두 8 KiB 까지."""
    R = app.Route
    return [
        R("GET", f"{PATH}/me", get_me, max_bytes=MAX_BYTES, name="app-me"),
        R("POST", f"{PATH}/permit", post_permit, max_bytes=MAX_BYTES, name="app-permit"),
        R("POST", f"{PATH}/permit/addr", post_permit_addr, max_bytes=MAX_BYTES, name="app-permit-addr"),
        R("POST", f"{PATH}/permit/off", post_permit_off, max_bytes=MAX_BYTES, name="app-permit-off"),
        R("POST", f"{PATH}/send", post_send, max_bytes=MAX_BYTES, name="app-send"),
    ]
