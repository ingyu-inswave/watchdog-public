"""사외 길 콘솔 쪽 — 나가는 웹소켓 연결(이슈 #2294 판 F 3.4·3.7).

콘솔(이 프로세스)이 팀 서버 `[team] url` 으로 **먼저 나가** 웹소켓 하나를 열고, 서버가 그 위로 보내 주는 브라우저 요청
(`REQ`)을 같은 프로세스 안에서 콘솔의 `Handler` 로 처리해 응답을 되돌려 보낸다. 이 파일은 포트를 열지 않는다(리슨·바인드 0 —
`tests/test_relay_client.py::test_no_bind_or_listen`). 서버 모듈(`server/`)은 싣지 않고 `relayproto` 한 벌로 서버와 만난다.

- **스레드** `relay-client` 데몬 하나. 스위치(`relay.enabled`)를 연결이 없을 때 `SWITCH_POLL_SEC`(5초)마다, 산 연결 동안은
  연결마다 딸린 감시 스레드가 `LIVE_POLL_SEC`(2초)마다 읽는다. `wake()` 가 기다림을 깨운다(화면·CLI 끄기가 부른다).
  스레드의 모든 예외는 상태 글로 바뀌고 다음 시도로 간다 — 요청을 받는 쪽과 잠금을 나누지 않는다.
- **스위치·주인** 콘솔 `setting` 의 `relay.enabled`·`relay.owner_login`(`defaults.SPECS` 밖). 읽기는 읽기 전용 sqlite 한 번이라
  `REQ` 마다 읽어도 싸다(캐시 0 — 「2초 넘게 묵히지 않는다」를 가장 단순하게 지킨다).
- **받기** `REQ` 마다 `verify_req` 를 지난 것만 핸들러에 넣는다 — 서명·주인·스트림 번호 증가·요청줄·스위치. 틀리면 그 스트림만
  `CANCEL <사유>` 하고 ops.log 에 한 줄, 한 연결에서 세 번 틀리면 연결을 닫는다. `login`·`prefix` 는 101 머리와, `user_id` 는
  그 연결에서 서명이 맞은 첫 `REQ` 값과 계속 같아야 한다(머리를 새로 만들지 않는다).
- **넣기** 서명이 맞은 요청마다 `socket.socketpair()` 를 만들어 한쪽을 `tlsserve.Server.serve_inproc` 에 `RelayAddr(스트림, 접두, origin)`
  로 넘기고, 다른 쪽에 요청줄·머리·본문을 쓰고 응답을 `http.client.HTTPResponse` 로 읽어 `RESP_*` 로 보낸다. 본문은 창(512 KiB)을
  지켜 흘린다. 스트림 하나가 막혀도 읽기 스레드는 소켓에 쓰지 않으므로 다른 스트림이 서 있지 않는다.
- **상태** `status()` 가 메모리의 상태 하나를 낸다 — `off`·`connecting`·`up`·`down`·`taken`·`waiting_grant`·`token_refused`·
  `upgrade`·`unsupported`. 다시 잇기 간격은 `next_delay` 가 정한다(순수 함수).
- **사내 주소**(이슈 #20219 판 2) 연결 요청에 직접 주소를 싣고, 101 의 사내 주소를 `team.lan_url` 에 두며(바뀔 때만, 머리가
  없거나 빈 값이면 지운다 — `_remember_lan`), 요청마다 서버가 붙인 출처가 이 연결의 도메인·사내 출처면 그 값으로 `RelayAddr.origin` 을 짓는다.

`notify` 는 이 모듈을 **함수 안에서 늦게** 싣는다(`notify._dispatch`, 판 F 작업 9) — 여기서 맨 위에 `notify` 를 싣기 때문이다."""
import http.client
import io
import json
import queue
import random
import re
import socket
import sqlite3
import ssl
import struct
import threading
import time
import urllib.parse

import config
import notify
import relayproto
import sitecfg
import teamapi
import teamver
import tlsserve
import tracker

K_ENABLED = notify.RELAY_ENABLED_KEY      # 정본은 `notify`(알림이 이 모듈 없이 읽는다)
K_OWNER = notify.RELAY_OWNER_KEY
K_LAN = notify.RELAY_LAN_KEY     # 팀 서버의 사내 주소 — 101 의 `X-Watchdog-Relay-Lan` 을 둔다(`defaults.SPECS` 밖)

SWITCH_POLL_SEC = 5.0        # 연결이 없을 때 스위치를 읽는 주기
LIVE_POLL_SEC = 2.0          # 산 연결 동안 감시 스레드가 스위치·토큰을 읽는 주기
OFF_DRAIN_SEC = 5.0          # 스위치를 끈 뒤 받던 요청(끄기 POST 자신 포함)이 끝나기를 기다리는 상한
CONNECT_TIMEOUT = 10         # TCP·TLS 맞잡기 상한
HEAD_TIMEOUT = 15            # 연결 요청에 대한 응답 머리를 기다리는 상한
MAX_BAD_REQ = 3              # 한 연결에서 이만큼 틀리면 연결을 닫는다
BODY_CREDIT_POLL_SEC = 1.0   # 응답 본문을 보내다 창을 기다리는 사이 스트림이 끊겼는지 보는 주기
DOWN_FAILS = 10              # 이만큼 연달아 실패하면 간격을 300초로
SLOW_RETRY_SEC = 300.0

STATES = ("off", "connecting", "up", "down", "taken", "waiting_grant", "token_refused", "upgrade", "unsupported")

_TRUE = ("1", "true", "on", "yes")


def is_on(value):
    """설정 값 하나(`relay.enabled` 등)가 켜짐인가 — 스위치를 읽는 모든 자리(이 모듈·`notify`)의 한 판정."""
    return str(value or "").strip().lower() in _TRUE
_LOGIN_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_CONN_RE = re.compile(r"[0-9a-f]{16}")
_NONCE_RE = re.compile(r"[0-9a-f]{32}")
# 서버가 101 로 주는 접두 `<사이트 접두>/c/<아이디 소문자>` — `</script>` 같은 글이 `ui.base_head` 의 `json.dumps(prefix)` 로 들어가지
# 않게 판을 세우기 전에 꼴을 본다(작업 2 이월).
_PREFIX_RE = re.compile(r"(?:/[A-Za-z0-9._~-]+)*/c/([a-z0-9][a-z0-9-]{0,38})")
_SKIP_REQ_HEADERS = {"host", "connection", "content-length", "transfer-encoding", "keep-alive", "upgrade", "te"}

CLIENT = None
ON_TURN_OFF = None       # 이 모듈이 스스로 스위치를 끈 뒤 부를 함수 — 콘솔이 건다(`console._domain_sync`). 알림 프로세스도 싣는 모듈이라 화면 모듈을 import 하지 않는다


# ── 순수 함수 ──────────────────────────────────────────────

def next_delay(attempt, *, code, error, alive_sec, fails, rand):
    """다음 시도까지 기다릴 초 — `None` 이면 멈춘다(사람이 바꿀 때까지).

    응답 코드가 정하는 값이 먼저다: 401 멈춤(토큰 파일이 바뀌거나 다시 켤 때까지)·426 멈춤(콘솔 재기동까지)·409 `relay_taken` 300·
    403 `relay_off` 600·403 `relay_not_allowed` 30·404(옛 서버) 600. 그 밖(못 닿음·끊김)은 1·2·4·…·60초에 ±20% 흔들림
    (`rand` 0~1 이 0.8~1.2 배로), 60초를 넘게 산 연결이 끊긴 것이면 처음(1초)부터, 연달아 10번 실패(`fails`)면 300초다."""
    if code in (401, 426):
        return None
    if code == 409 and error == "relay_taken":
        return 300.0
    if code == 403 and error == "relay_off":
        return 600.0
    if code == 403 and error == "relay_not_allowed":
        return 30.0
    if code == 404:
        return 600.0
    if alive_sec > 60:
        attempt, fails = 0, 0
    if fails >= DOWN_FAILS:
        return SLOW_RETRY_SEC
    base = float(min(60, 2 ** max(0, attempt)))
    return base * (0.8 + 0.4 * min(1.0, max(0.0, rand)))


def _table_code(code, error):
    """`next_delay` 가 응답 코드로 간격을 정해 주는 코드인가(401·426·404·409 relay_taken·403 relay_off/relay_not_allowed)."""
    return (code in (401, 426, 404) or (code == 409 and error == "relay_taken")
            or (code == 403 and error in ("relay_off", "relay_not_allowed")))


def verify_req(link, req, stream, last_stream, owner, switch_on):
    """`REQ` 하나를 핸들러에 넣어도 되나 → 빈 값이면 통과, 아니면 `CANCEL` 사유.

    `link` 는 이 연결의 `{"conn_id", "key", "login", "prefix", "user_id"}`(`user_id` 는 아직 못 봤으면 `None`). 사유: `bad_sig`(서명이
    틀리거나 칸이 모자람) · `bad_owner`(`login`·`prefix` 가 101 머리와 다르거나 `login` 이 주인(`owner`)과 다르거나 `user_id` 가 이 연결의
    첫 값과 다름) · `replay`(스트림 번호가 이 연결에서 본 것 이하) · `bad_target`(메서드·요청줄·머리·본문 길이 꼴) · `off`(스위치 꺼짐)."""
    try:
        f = dict(conn_id=link["conn_id"], stream=stream, method=req["method"], target=req["target"],
                 user_id=req["user_id"], login=req["login"], prefix=req["prefix"], body=req["body"],
                 headers=req["headers"])
        sig = req["sig"]
        key = link["key"]
    except (KeyError, TypeError):
        return "bad_sig"
    if not relayproto.verify(key, sig, **f):
        return "bad_sig"
    seen = link.get("user_id")
    if (f["login"] != link["login"] or f["prefix"] != link["prefix"] or f["login"].lower() != (owner or "").lower()
            or (seen is not None and f["user_id"] != seen)):
        return "bad_owner"
    if stream <= last_stream:
        return "replay"
    if relayproto.body_len(f["body"]) == -1 or not relayproto.req_clean(f["method"], f["target"], f["headers"]):
        return "bad_target"
    if not switch_on:
        return "off"
    return ""


def outside_base(conn=None, *, owner=None):
    """사외 주소의 뿌리 — `[team] url` + `/c/` + `relay.owner_login` 소문자. 하나라도 없으면 빈 값.

    어느 프로세스든 읽는다(알림 링크를 지을 때 — 중계 스레드의 메모리가 아니다). `owner` 를 주면 그 값을 쓰고(설정을 이미 읽은
    부르는 쪽 — `notify._outside_pair`), `conn` 이 있으면 그 연결로, 둘 다 없으면 콘솔 DB 를 읽기 전용으로 읽는다."""
    base = (teamapi.url() or "").rstrip("/")
    if owner is not None:
        pass
    elif conn is not None:
        owner = tracker.setting_get(conn, K_OWNER, "")
    else:
        owner = _read_switch()[1]
    owner = (owner or "").strip().lower()
    return f"{base}/c/{owner}" if base and owner else ""


def domain():
    """「도메인으로 열기」가 켜져 있을 때의 도메인 주소(`outside_base`) — 꺼져 있거나 주소가 안 서면 빈 값. 지금 이어져 있는지는 안 본다."""
    on, owner = _read_switch()
    return outside_base(owner=owner) if on else ""


def _origin(u):
    """서버 주소(`urlsplit` 결과)의 바깥 origin `scheme://호스트[:포트]` — netloc 이 아니라 호스트·포트로 짓는다(주소에
    사용자 정보 `user:pw@` 가 섞여 있어도 응답 글로 새지 않게)."""
    host = u.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    return f"{u.scheme}://{host}" + (f":{u.port}" if u.port else "")


# ── 설정 읽기·쓰기 ────────────────────────────────────────

def _db_path():
    return tracker.DB_PATH


def _read_switch():
    """`(켜짐, 주인 아이디)` — 읽기 전용 sqlite 한 번. DB 가 없거나 못 열면 `(False, "")`(닫힌 쪽)."""
    try:
        c = tracker.connect_ro(_db_path(), busy=2)
        try:
            rows = dict(c.execute("SELECT key, value FROM setting WHERE key IN (?, ?)", (K_ENABLED, K_OWNER)).fetchall())
        finally:
            c.close()
    except sqlite3.Error:
        return False, ""
    return is_on(rows.get(K_ENABLED)), str(rows.get(K_OWNER, "")).strip()


def lan_url(conn=None):
    """`team.lan_url`(팀 서버의 사내 주소) — 없거나 못 읽으면 `""`. `conn` 이 없으면 읽기 전용 sqlite 한 번(`_read_switch` 와 같은 꼴)."""
    try:
        if conn is not None:
            row = conn.execute("SELECT value FROM setting WHERE key=?", (K_LAN,)).fetchone()
        else:
            c = tracker.connect_ro(_db_path(), busy=2)
            try:
                row = c.execute("SELECT value FROM setting WHERE key=?", (K_LAN,)).fetchone()
            finally:
                c.close()
    except sqlite3.Error:
        return ""
    return str(row[0]) if row and row[0] is not None else ""


def _remember_lan(value):
    """101 의 사내 주소 머리(`value`, 날 글 — 없으면 `None`)를 `team.lan_url` 에 맞춘다. 연결이 선 101 에서만 부른다 — 101 이
    없는 날(도메인이 안 닿는 날)은 아무것도 안 바뀐다.

    - `clean_base` 를 지난 값이 지금 값과 다르면 쓴다.
    - 머리가 없거나 빈 값이면 칸을 지운다(이미 비었으면 안 연다) — 서버가 「사내 주소가 없다」고 말한 것이다(`[server] lan_url`
      을 비운 서버, 되돌린 옛 서버 모두). 칸을 두면 콘솔이 사내 재기·사내 링크를 계속 낸다.
    - 비지 않았지만 꼴이 틀린 값이면 아무것도 안 한다.

    DB 오류는 삼킨다 — 연결을 막지 않는다."""
    raw = value.strip() if isinstance(value, str) else ""
    clean = relayproto.clean_base(raw) if raw else ""
    if raw and (not clean or clean == lan_url()):
        return
    if not raw and not lan_url():
        return
    try:
        conn = tracker.connect(_db_path())
        try:
            if clean:
                tracker.setting_set(conn, K_LAN, clean)
            else:
                conn.execute("DELETE FROM setting WHERE key=?", (K_LAN,))
                conn.commit()
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        pass


# ── 사내 주소 로그인(이슈 #20219 판 2) ────────────────────────────────
# 직접 주소로 연 콘솔이 팀 서버에서 일회용 로그인 코드를 받아 브라우저를 사내 주소 `/auth/code` 로 보낸다.
LAN_LOGIN_PATH = "/lan-login"
LAN_RELAYED_TEXT = "사내 주소 로그인은 직접 주소로 연 화면에서만 받는다."
LAN_BAD_TEXT = "주소의 state·next 꼴이 틀리다."
LAN_UNKNOWN_TEXT = "사내 주소를 아직 모른다 — 「도메인으로 열기」가 켜져 팀 서버에 이어진 적이 있어야 한다."
LAN_OLD_SERVER_TEXT = "팀 서버가 사내 주소 로그인을 모른다(옛 버전) — 서버를 올려야 한다."
# 서버의 404 `lan_off` — 옛 판이 아니라 팀 서버에 사내 주소가 없다는 뜻이다. 콘솔은 `team.lan_url` 을 지우지 않으니
# 서버가 사내 주소를 끈 뒤에도 콘솔이 옛 주소를 들고 여기에 닿는다.
LAN_OFF_TEXT = "팀 서버에 사내 주소가 꺼져 있다 — 팀 서버 사이트 설정에 사내 주소(lan_url)를 넣어야 한다."
_LAN_STATE_RE = re.compile(r"[A-Za-z0-9_-]{32,128}")
_LAN_NEXT_RE = re.compile(r"/[\x21-\x7e]{0,1023}")


def lan_login_target(state, nxt):
    """`/lan-login` 의 답 → `(302, 사내 주소)` 또는 `(코드, 사람 글)`. 꼴 검사 → 사내 주소 → 팀 서버 코드 받기 차례다 —
    꼴이 틀리거나 사내 주소를 모르면 팀 서버를 부르지 않는다."""
    if not (isinstance(state, str) and _LAN_STATE_RE.fullmatch(state)
            and isinstance(nxt, str) and _LAN_NEXT_RE.fullmatch(nxt)):
        return 400, LAN_BAD_TEXT
    lan = lan_url()
    if not lan:
        return 409, LAN_UNKNOWN_TEXT
    try:
        code, body, _h = teamapi.call("POST", "/login-code", json={"state": state}, timeout=10)
    except teamapi.NotConfigured:
        return 409, LAN_UNKNOWN_TEXT
    body = body if isinstance(body, dict) else {}
    c = body.get("code")
    if code == 200 and isinstance(c, str) and c.startswith("wdl_"):
        return 302, lan + "/auth/code?" + urllib.parse.urlencode({"code": c, "next": nxt})
    error, message = str(body.get("error") or ""), str(body.get("message") or "")
    if code == 0:
        return 502, "팀 서버에 닿지 않는다 — " + message
    if code == 404 and error == "lan_off":
        return 502, LAN_OFF_TEXT
    if code == 404:
        return 502, LAN_OLD_SERVER_TEXT
    return 502, f"팀 서버가 코드를 내주지 않았다({code} {error}) — {message}"


def _turn_off():
    """스위치를 끈다(주인이 바뀐 것을 안 때) — 못 쓰면 던진다."""
    conn = tracker.connect(_db_path())
    try:
        tracker.setting_set(conn, K_ENABLED, "0")
    finally:
        conn.close()
    if ON_TURN_OFF is not None:
        ON_TURN_OFF()


def _token_fp():
    """토큰 파일의 지문 — 읽을 수 없거나 비었으면 `None`. 바뀌었나만 가르는 값이다."""
    try:
        tok = teamapi.read_token()
    except OSError:
        return None
    return relayproto.token_hash(tok) if tok else None


# ── 연결 ──────────────────────────────────────────────────

def _lan_dial_target(host, port):
    """이름 잇기가 실패했을 때 대신 맺을 `(사내 호스트, 포트)` — 사내 주소를 모르거나 `host` 와 같으면 `None`."""
    try:
        parts = urllib.parse.urlsplit(lan_url())
        lan_host, lan_port = parts.hostname, parts.port
    except ValueError:
        return None
    if not lan_host or lan_host == host:
        return None
    return lan_host, lan_port or port


def _default_connect(scheme, host, port):
    """TCP(+TLS) 를 맺은 소켓. `https` 는 시스템 신뢰 저장소로 서버 이름을 확인한다.
    이름으로 TCP 가 안 닿으면 `team.lan_url` 의 IP 로 잇고 이름 확인은 도메인으로 한다(이슈 #20219 판 2 — 바깥 DNS 가
    끊긴 날 사내 주소의 `/c/` 가 503 이 되지 않게). TCP 단계 실패만 물러서고 TLS 단계 실패는 물러서지 않는다 — 물러서기는
    `teamapi.dial` 한 자리이고 `/lan-login` 의 코드 받기(`teamapi` 의 https 연결)도 같은 것을 쓴다."""
    raw = teamapi.dial((host, port), CONNECT_TIMEOUT, fallback=_lan_dial_target if scheme == "https" else None)
    try:
        raw.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if scheme != "https":
            return raw
        ctx = ssl.create_default_context()
        ctx.set_alpn_protocols(["http/1.1"])
        return ctx.wrap_socket(raw, server_hostname=host)
    except BaseException:
        raw.close()
        raise


def _read_head(sock):
    buf = bytearray()
    while not buf.endswith(b"\r\n\r\n"):
        ch = sock.recv(1)
        if not ch:
            raise ConnectionError("서버가 응답을 다 주기 전에 끊었다")
        buf += ch
        if len(buf) > 16384:
            raise ValueError("서버 응답 머리가 너무 크다")
    return bytes(buf[:-4])


def _parse_response(head):
    first, _, rest = head.partition(b"\r\n")
    parts = first.decode("latin-1").split(" ", 2)
    if len(parts) < 2 or not parts[0].startswith("HTTP/") or not parts[1].isdigit():
        raise ValueError(f"서버 응답 첫 줄이 이상하다: {first[:80]!r}")
    return int(parts[1]), http.client.parse_headers(io.BytesIO(rest + b"\r\n\r\n"))


def _read_exact(sock, n):
    buf = b""
    while len(buf) < n:
        ch = sock.recv(n - len(buf))
        if not ch:
            break
        buf += ch
    return buf


def _json_body(sock, headers):
    try:
        n = min(65536, max(0, int(headers.get("Content-Length") or 0)))
    except ValueError:
        n = 0
    raw = _read_exact(sock, n) if n else b""
    try:
        d = json.loads(raw)
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


# ── 스트림 하나 ───────────────────────────────────────────

class _Stream:
    """서명이 맞은 `REQ` 하나 — 소켓쌍을 만들어 핸들러에 넣고 응답을 서버로 되돌려 보낸다."""

    def __init__(self, link, sid, req):
        self.link, self.id = link, sid
        self.method, self.target = req["method"], req["target"]
        self.headers = req["headers"]
        self.origin = self._pick_origin()
        self.expect = relayproto.body_len(req["body"])  # None = 본문 없음
        self.received = 0
        self.unread = 0                                # 받았지만 아직 핸들러 소켓에 쓰지 않은 본문 바이트
        self.req_done = False
        self.q = queue.Queue()
        self.credit = relayproto.Credit()              # 콘솔 → 서버 응답 본문 창
        self.acker = relayproto.Acker()                # 서버 → 콘솔 요청 본문 확인
        self.dead = threading.Event()
        self._lk = threading.Lock()
        self.a, self.b = socket.socketpair()

    def _pick_origin(self):
        """서버가 붙인 요청 출처(마지막 `X-Watchdog-Relay-Origin`)가 이 연결의 도메인 출처나 사내 출처면 그 값, 아니면 도메인 출처."""
        sent = None
        for k, v in self.headers:
            if k.lower() == relayproto.H_ORIGIN.lower():
                sent = v
        link = self.link
        if sent and (sent == link.origin or (link.lan_origin and sent == link.lan_origin)):
            return sent
        return link.origin

    # 읽기 스레드가 부른다 — 소켓에 쓰지 않는다(막히면 다른 스트림이 선다)
    def feed(self, data):
        with self._lk:
            self.received += len(data)
            self.unread += len(data)
            bad = (self.expect is None or self.received > self.expect or self.unread > relayproto.WINDOW)
        if bad:
            return False
        self.q.put(data)
        return True

    def end(self):
        if (self.expect or 0) != self.received:
            return False
        self.req_done = True
        self.q.put(None)
        return True

    def abort(self):
        """이 스트림을 놓는다 — 기다리는 스레드를 깨우고 소켓쌍을 닫는다(되풀이해도 된다)."""
        self.dead.set()
        self.credit.cancel()
        self.q.put(None)
        for s in (self.a, self.b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def start(self):
        threading.Thread(target=self._main, name=f"relay-stream-{self.id}", daemon=True).start()

    def _request_bytes(self):
        lines = [f"{self.method} {self.target} HTTP/1.1", "Host: relay", "Connection: close"]
        for k, v in self.headers:
            if k.lower() not in _SKIP_REQ_HEADERS:
                lines.append(f"{k}: {v}")
        if self.expect is not None:
            lines.append(f"Content-Length: {self.expect}")
        return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")

    def _write_body(self):
        """읽기 스레드가 넣어 준 본문을 핸들러 소켓에 쓴다 — 쓴 만큼 서버에 `WINDOW` 로 알린다."""
        try:
            while True:
                data = self.q.get()
                if data is None or self.dead.is_set():
                    break
                self.a.sendall(data)
                with self._lk:
                    self.unread -= len(data)
                inc = self.acker.consumed(len(data))
                if inc:
                    self.link.send(relayproto.K_WINDOW, self.id, struct.pack(">I", inc))
            if not self.dead.is_set():
                self.a.shutdown(socket.SHUT_WR)
        except (OSError, relayproto.Closed):
            pass

    def _main(self):
        link, sid = self.link, self.id
        try:
            link.client.srv.serve_inproc(self.b, tlsserve.RelayAddr(sid, link.prefix, self.origin))
            self.a.sendall(self._request_bytes())         # 머리가 먼저다 — 본문 쓰기 스레드는 그 뒤에 시작한다(REQ_END 가 먼저 닿아도 머리 앞에서 쓰기를 닫지 않게)
            threading.Thread(target=self._write_body, name=f"relay-body-{sid}", daemon=True).start()
            resp = http.client.HTTPResponse(self.a, method=self.method)
            resp.begin()
            head = {"status": resp.status, "reason": resp.reason or "", "headers": [[k, v] for k, v in resp.getheaders()]}
            payload = json.dumps(head, ensure_ascii=False).encode("utf-8")
            if len(payload) > relayproto.MAX_PAYLOAD:
                raise ValueError("응답 머리가 너무 크다")
            link.send(relayproto.RESP_HEAD, sid, payload)
            while True:
                data = resp.read1(relayproto.MAX_PAYLOAD)
                if not data:
                    break
                while not self.credit.take(len(data), BODY_CREDIT_POLL_SEC):
                    if self.dead.is_set() or link.closed_reason:
                        return
                link.send(relayproto.RESP_BODY, sid, data)
            link.send(relayproto.RESP_END, sid)
            if self.expect is not None and self.received < self.expect:    # 본문을 다 받기 전에 답이 끝났다 — 서버가 본문을 더 보내지 않게
                link.cancel(sid, "early_response")
        except (OSError, relayproto.Closed, http.client.HTTPException, ValueError) as e:
            if not self.dead.is_set():
                link.client._note(f"스트림 {sid} 핸들러 실패 {e.__class__.__name__}: {e}")
                link.cancel(sid, "handler_failed")
        except Exception:  # noqa: BLE001 — 스트림 하나의 예외가 연결을 죽이지 않는다
            link.client._note(f"스트림 {sid} 예상 밖 예외")
            if not self.dead.is_set():
                link.cancel(sid, "internal")
        finally:
            self.abort()
            link.drop(self)
            for s in (self.a, self.b):
                try:
                    s.close()
                except OSError:
                    pass


# ── 산 연결 ───────────────────────────────────────────────

class _Link:
    """101 로 선 연결 하나 — 읽기 루프와 스트림 표."""

    def __init__(self, client, sock, chan, *, conn_id, key, login, prefix):
        self.client, self.sock, self.chan = client, sock, chan
        self.conn_id, self.key, self.login, self.prefix = conn_id, key, login, prefix
        self.user_id = None
        self.outside = ""
        self.origin = ""          # 사외 길의 바깥 origin(`https://<서버 호스트>`) — 요청마다 `RelayAddr.origin` 으로 넘긴다
        self.lan_origin = ""      # 101 이 알려 준 사내 주소의 origin — 요청 출처가 이 값이면 그 요청의 `RelayAddr.origin` 이 된다
        self.last_stream = 0
        self.bad = 0
        self.streams = {}
        self.closed_reason = ""
        self.done = threading.Event()
        self._lk = threading.Lock()

    def info(self):
        return {"conn_id": self.conn_id, "key": self.key, "login": self.login, "prefix": self.prefix,
                "user_id": self.user_id}

    # 보내기 — 스트림 스레드들이 부른다
    def send(self, kind, sid, payload=b""):
        self.chan.send(kind, sid, payload)

    def cancel(self, sid, why):
        """서버에 `CANCEL` 을 보내고 그 스트림을 놓는다(보내기가 실패해도 삼킨다)."""
        try:
            self.chan.send(relayproto.CANCEL, sid, json.dumps({"why": why}).encode("utf-8"))
        except relayproto.Closed:
            pass
        with self._lk:
            st = self.streams.pop(sid, None)
        if st is not None:
            st.abort()

    def drop(self, st):
        with self._lk:
            if self.streams.get(st.id) is st:
                del self.streams[st.id]

    # 닫기
    def close(self, why, code=1000):
        """연결을 닫는다(되풀이해도 된다). close 프레임은 최대 1초만 시도하고 `shutdown` 으로 읽기 루프를 깨운다."""
        with self._lk:
            if self.closed_reason:
                return
            self.closed_reason = why
        t = threading.Thread(target=self._send_close, args=(code, why), daemon=True)
        t.start()
        t.join(1.0)
        try:
            self.sock.shutdown(socket.SHUT_RDWR)       # close 전에 shutdown — 막힌 recv·send 가 깨어난다
        except OSError:
            pass
        self.client._poke()

    def drain_close(self, why, grace=None):
        """받던 요청이 끝나기를 `grace`(기본 `OFF_DRAIN_SEC`)까지 기다렸다가 닫는다 — 스위치를 끌 때(이슈 #20014).

        사외 화면에서 끄기를 누르면 그 POST 자신이 이 연결의 스트림이라, 곧바로 닫으면 끄기 답이 502 로 끝났다. 기다리는 동안
        새 요청은 `_on_req` 가 스위치를 다시 읽어 `CANCEL off` 로 거절한다(서버가 503 으로 안내한다). 긴 대기(`wait=1`, 최대 20초)
        처럼 끝나지 않는 스트림은 상한에서 끊는다."""
        deadline = time.monotonic() + (OFF_DRAIN_SEC if grace is None else grace)
        while time.monotonic() < deadline and not self.done.is_set():
            with self._lk:
                if not self.streams:
                    break
            self.done.wait(0.05)
        self.close(why)

    def _send_close(self, code, why):
        try:
            self.chan.close(code, why)
        except Exception:  # noqa: BLE001
            pass

    def _finish(self):
        with self._lk:
            if not self.closed_reason:
                self.closed_reason = "ended"
            why = self.closed_reason
            live = list(self.streams.values())
            self.streams.clear()
        # 연결이 닫히면 받던 요청이 모두 끊긴다 — 그 사실이 기록에 없으면 사외 길 브라우저의 실패를 콘솔 기록으로 가를 수 없다(이슈 #20064)
        self.client._note(f"도메인 길 연결이 닫혔다({why}) — 받던 요청 {len(live)}건을 끊었다")
        for st in live:
            st.abort()
        try:
            self.sock.close()
        except OSError:
            pass
        self.done.set()
        self.client._poke()

    # 읽기 루프 — 이 스레드가 소켓에 쓰는 것은 `CANCEL`·pong 뿐이다
    def run(self):
        try:
            while True:
                kind, sid, payload = self.chan.recv()
                self._on_frame(kind, sid, payload)
        except relayproto.Closed:
            pass
        except Exception:  # noqa: BLE001 — 읽기 루프의 마지막 그물
            self.client._note("읽기 루프 예상 밖 예외")
        finally:
            self._finish()

    def _violation(self, msg):
        self.chan.close(1002, msg)
        raise relayproto.Closed(1002, msg)

    def _on_frame(self, kind, sid, payload):
        if kind == relayproto.REQ:
            return self._on_req(sid, payload)
        if kind in (relayproto.RESP_HEAD, relayproto.RESP_BODY, relayproto.RESP_END):
            self._violation("콘솔 → 서버 종류가 거꾸로 왔다")
        with self._lk:
            st = self.streams.get(sid)
        if st is None:                                   # 이미 놓은 스트림의 늦은 프레임
            return
        if kind == relayproto.REQ_BODY:
            if not st.feed(payload):
                self.cancel(sid, "bad_body")
        elif kind == relayproto.REQ_END:
            if not st.end():
                self.cancel(sid, "bad_body")
        elif kind == relayproto.K_WINDOW:
            if len(payload) != 4:
                self._violation("WINDOW 내용이 4바이트가 아니다")
            st.credit.give(struct.unpack(">I", payload)[0])
        elif kind == relayproto.CANCEL:
            with self._lk:
                self.streams.pop(sid, None)
            st.abort()

    def _on_req(self, sid, payload):
        try:
            req = json.loads(payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            req = None
        on, owner = self.client._switch()
        ok = isinstance(req, dict) and req.get("v") == 1
        why = verify_req(self.info(), req, sid, self.last_stream, owner, on) if ok else "bad_sig"
        if not why and len(self.streams) >= relayproto.MAX_STREAMS:
            why = "busy"
        if why:
            self.client._note(f"요청 거절 {why} stream={sid}")
            try:
                self.chan.send(relayproto.CANCEL, sid, json.dumps({"why": why}).encode("utf-8"))
            except relayproto.Closed:
                return
            if why not in ("off", "busy"):
                self.bad += 1
                if self.bad >= MAX_BAD_REQ:
                    self.close("bad_requests", 1008)
            return
        self.last_stream = sid
        if self.user_id is None:
            self.user_id = req["user_id"]
        st = _Stream(self, sid, req)
        with self._lk:
            self.streams[sid] = st
        st.start()


# ── 클라이언트 ─────────────────────────────────────────────

class RelayClient:
    def __init__(self, srv, *, connect=None, clock=time.monotonic, sleep=None, log=None):
        self.srv = srv
        self._connect = connect or _default_connect
        self._clock = clock
        self._sleep = sleep                            # 주면 기다림 전부를 이 함수가 대신한다(깨우기는 시험 몫)
        self._log = log
        self._lock = threading.Lock()                  # 상태 사전만 지킨다
        self._cv = threading.Condition()
        self._gen = 0
        self._stop = threading.Event()
        self._halt = None                              # ("token", 지문) · ("upgrade", 까닭 글)
        self._fails = 0
        self._not_before = 0.0
        self._link = None
        self.ticks = 0
        self.thread = None
        self._st = {"state": "off", "since": time.time(), "outside_url": "", "reason": "", "next_try": None, "holder": ""}

    # 상태
    def status(self):
        with self._lock:
            return dict(self._st)

    def _set(self, state, *, reason="", next_try=None, holder="", outside_url=""):
        with self._lock:
            if self._st["state"] != state:
                self._st["since"] = time.time()
            self._st.update(state=state, reason=reason, next_try=next_try, holder=holder, outside_url=outside_url)

    def _note(self, msg):
        if self._log is not None:
            try:
                self._log(msg)
            except Exception:  # noqa: BLE001 — 로그가 연결을 죽이지 않는다
                pass

    # 기다림 — `wake()` 가 깨운다. 세대 번호를 **읽기 전에** 잡아 읽기와 기다림 사이의 깨우기를 놓치지 않는다
    def _gen_now(self):
        with self._cv:
            return self._gen

    def _poke(self):
        with self._cv:
            self._cv.notify_all()

    def wake(self):
        """기다림을 깨운다 — 끄기·켜기 뒤 다음 주기를 기다리지 않게."""
        with self._cv:
            self._gen += 1
            self._cv.notify_all()

    def _wait(self, sec, gen, done=None):
        if self._sleep is not None:
            self._sleep(sec)
            return
        with self._cv:
            self._cv.wait_for(lambda: self._gen != gen or self._stop.is_set() or (done is not None and done.is_set()),
                              timeout=max(0.0, sec))

    def _switch(self):
        return _read_switch()

    # 스레드
    def start(self):
        self.thread = threading.Thread(target=self._loop, name="relay-client", daemon=True)
        self.thread.start()
        return self

    def stop(self, timeout=5.0):
        """스레드를 멈추고 산 연결을 닫는다(시험·종료용)."""
        self._stop.set()
        link = self._link
        if link is not None:
            link.close("stop")
        self.wake()
        if self.thread is not None:
            self.thread.join(timeout)

    def _loop(self):
        while not self._stop.is_set():
            gen = self._gen_now()
            try:
                self._tick(gen)
            except Exception as e:  # noqa: BLE001 — 스레드는 어떤 예외로도 죽지 않는다
                self._set("down", reason=f"중계 스레드 예상 밖 오류: {e.__class__.__name__}: {e}")
                self._wait(SWITCH_POLL_SEC, gen)
            self.ticks += 1

    def _tick(self, gen):
        on, owner = self._switch()
        if not on or not owner:
            if self._halt is not None and self._halt[0] == "token":
                self._halt = None                      # 다시 켬이 토큰 멈춤을 푼다
            self._fails, self._not_before = 0, 0.0
            self._set("off", reason="" if not on else "주인 아이디(relay.owner_login)가 비었다")
            self._wait(SWITCH_POLL_SEC, gen)
            return
        if self._halt is not None:
            if self._halt[0] == "token" and _token_fp() != self._halt[1]:
                self._halt = None                      # 토큰 파일이 바뀌었다 — 다시 시도한다
            else:
                if self._halt[0] == "upgrade":
                    self._set("upgrade", reason=self._halt[1])     # 껐다 켜도 멈춤은 남는다 — `off` 로 덮인 글을 되돌린다(이슈 #20123)
                self._wait(SWITCH_POLL_SEC, gen)
                return
        now = self._clock()
        if now < self._not_before:
            self._wait(min(SWITCH_POLL_SEC, self._not_before - now), gen)
            return
        self._attempt(owner)

    # 한 번의 시도
    def _fail(self, state, reason, *, code=0, error="", alive=0.0, holder="", fp=None):
        """실패를 상태 글로 바꾸고 다음 시도 시각을 정한다. 멈춤이면 `_halt` 를 세운다."""
        if alive > 60 or _table_code(code, error):     # 오래 산 연결이 끊겼거나 서버가 표의 코드로 또렷이 답했다 — 연달은 실패가 아니다
            self._fails = 0                            # (502·503 같은 표 밖 코드는 못 닿음과 같이 연달은 실패로 센다)
        self._fails += 1
        delay = next_delay(self._fails - 1, code=code, error=error, alive_sec=alive, fails=self._fails, rand=random.random())
        if delay is None:
            self._halt = ("upgrade", reason) if code == 426 else ("token", fp)
            self._not_before = 0.0
            self._set(state, reason=reason, holder=holder)
            return
        self._not_before = self._clock() + delay
        self._set(state, reason=reason, holder=holder, next_try=time.time() + delay)

    def _attempt(self, owner):
        self._set("connecting")
        try:
            token = teamapi.read_token()
        except OSError:
            token = ""
        if not token:
            self._halt = ("token", None)
            self._set("token_refused", reason="연결 토큰 파일이 없거나 비었다 — 토큰 파일을 고친 뒤 다시 잇는다")
            return
        fp = relayproto.token_hash(token)
        base = teamapi.url()
        u = urllib.parse.urlsplit(base) if base else None
        if u is None or not u.hostname:
            return self._fail("down", "[team] url 이 비었다")
        if u.scheme == "https":
            port = u.port or 443
        elif u.scheme == "http" and sitecfg.is_loopback(u.hostname):
            port = u.port or 80
        else:
            return self._fail("down", f"서버 주소가 https 가 아니다({base}) — 루프백 말고는 평문으로 잇지 않는다")
        if teamapi.is_copy(_db_path()):
            # 운영 DB 를 떠 간 사본에는 켜짐 설정이 그대로 있고 토큰 파일도 같다. 이으면 서버가 산 콘솔의 연결을 닫고 바꿔 폰이 사본에
            # 닿는다(2026-12-07 실측 — 폰의 알림 탭과 수신 기록이 시험용 사본 콘솔로 갔다, 이슈 #2406)
            return self._fail("down", "사본 DB 로 뜬 콘솔이다 — 산 콘솔의 도메인 연결을 빼앗지 않게 잇지 않는다")
        where = f"{u.hostname}:{port}"
        try:
            sock = self._connect(u.scheme, u.hostname, port)
        except (OSError, ValueError) as e:
            return self._fail("down", f"이 PC 에서 {where} 에 닿지 않는다({e.__class__.__name__}: {e})")
        try:
            outcome = self._handshake(sock, u, port, token, owner)
        except (OSError, ValueError, http.client.HTTPException) as e:
            _close_quiet(sock)
            return self._fail("down", f"{where} 와 맞잡지 못했다({e.__class__.__name__}: {e})")
        if outcome is None:                            # 주인이 달라 끄고 닫았다(소켓은 이미 닫힘)
            return
        if isinstance(outcome, _Link):
            return self._serve(outcome, token, u, where)
        code, error, body = outcome
        self._rejected(code, error, body, fp, where)

    def _rejected(self, code, error, body, fp, where):
        msg = str(body.get("message") or "")
        if code == 401:
            self._fail("token_refused", msg or "서버가 연결 토큰을 받지 않는다(폐기됐거나 없다)", code=code, error=error, fp=fp)
        elif code == 426:
            self._fail("upgrade", msg or "콘솔을 새 버전으로 갱신해야 한다", code=code, error=error)
        elif code == 409 and error == "relay_taken":
            label = str(body.get("label") or "")
            self._fail("taken", f"다른 PC({label})가 도메인 주소를 쓰고 있다", code=code, error=error, holder=label)
        elif code == 403 and error == "relay_off":
            self._fail("down", "팀 서버의 「도메인으로 열기」 스위치가 꺼져 있다", code=code, error=error)
        elif code == 403 and error == "relay_not_allowed":
            self._fail("waiting_grant", "포털에서 이 PC 의 「도메인으로 열기」를 허용하면 이어진다", code=code, error=error)
        elif code == 404:
            self._fail("unsupported", f"{where} 의 서버가 「도메인으로 열기」를 모른다(옛 버전)", code=code, error=error)
        else:
            self._fail("down", f"서버가 {code} {error} 로 답했다 — {msg}".rstrip(" —"), code=code, error=error)

    def _handshake(self, sock, u, port, token, owner):
        """연결 요청을 보내고 답을 읽는다 → `_Link`(101) · `(코드, 오류, 본문)`(거절) · `None`(주인이 달라 닫음)."""
        sock.settimeout(HEAD_TIMEOUT)
        ws_key, nonce = relayproto.ws_key(), relayproto.nonce_hex(16)
        name = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
        host = name if port == (443 if u.scheme == "https" else 80) else f"{name}:{port}"
        lines = [f"GET {u.path.rstrip('/')}/relay/v1/connect HTTP/1.1", f"Host: {host}", "Upgrade: websocket",
                 "Connection: Upgrade", f"Sec-WebSocket-Key: {ws_key}", "Sec-WebSocket-Version: 13",
                 f"Authorization: Bearer {token}", f"X-Watchdog-Relay-Nonce: {nonce}"]
        lines += [f"{k}: {v}" for k, v in teamver.headers().items()]
        direct = relayproto.clean_base(config.OPS_SVC_BASE)
        if direct:
            lines.append(f"{relayproto.H_DIRECT}: {direct}")
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
        status, hdrs = _parse_response(_read_head(sock))
        if status != 101:
            body = _json_body(sock, hdrs)
            _close_quiet(sock)
            return status, str(body.get("error") or ""), body
        if hdrs.get("Sec-WebSocket-Accept") != relayproto.ws_accept(ws_key):
            raise ValueError("Sec-WebSocket-Accept 가 맞지 않는다")
        conn_id = hdrs.get("X-Watchdog-Relay-Conn") or ""
        server_nonce = hdrs.get("X-Watchdog-Relay-Nonce") or ""
        login = hdrs.get("X-Watchdog-Relay-Login") or ""
        prefix = hdrs.get("X-Watchdog-Relay-Prefix") or ""
        m = _PREFIX_RE.fullmatch(prefix)
        if not (_CONN_RE.fullmatch(conn_id) and _NONCE_RE.fullmatch(server_nonce) and _LOGIN_RE.fullmatch(login)
                and m and m.group(1) == login.lower()):
            raise ValueError("101 머리의 꼴이 틀리다(연결·난수·아이디·접두)")
        sock.settimeout(None)
        chan = relayproto.Channel(sock, client=True)
        if login.lower() != owner.lower():
            self._owner_changed(sock, chan, owner, login)
            return None
        raw_lan = hdrs.get(relayproto.H_LAN)
        _remember_lan(raw_lan)
        lan = relayproto.clean_base(raw_lan or "")
        key = relayproto.conn_key(relayproto.token_hash(token), conn_id, server_nonce, nonce)
        link = _Link(self, sock, chan, conn_id=conn_id, key=key, login=login, prefix=prefix)
        link.origin = _origin(u)
        link.lan_origin = relayproto.origin_of(lan)
        link.outside = link.origin + prefix
        return link

    def _owner_changed(self, sock, chan, owner, login):
        """토큰 주인이 `relay.owner_login` 과 다르다 — 닫고 스위치를 끄고 알림 한 건. 옛 주인의 콘솔을 다른 사람 길로 열지 않는다."""
        t = threading.Thread(target=lambda: chan.close(1000, "owner_changed"), daemon=True)
        t.start()
        t.join(1.0)
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        _close_quiet(sock)
        try:
            _turn_off()
        except Exception as e:  # noqa: BLE001 — 못 껐으면 다음 주기에 같은 길로 다시 걸려 끈다
            self._note(f"스위치를 끄지 못했다: {e}")
        try:
            notify.emit("other", "도메인으로 열기를 껐다 — 토큰 주인이 바뀌었다",
                        body=f"설정한 주인은 {owner} 인데 연결 토큰은 {login} 의 것이다. 도메인으로 열기를 끄고 연결을 닫았다. "
                             "데스크톱에서 누른 링크는 직접 주소 앱으로 열린다. 직접 주소가 닿는 기기에서 그래도 도메인 앱으로 가면 "
                             "그 기기에서 install-console-app 을 다시 돌린다.",
                        # 스스로 껐다 — 설정의 도메인으로 열기 카드로 보낸다(이슈 #20415 판 3)
                        url=f"{config.OPS_SVC_BASE}/settings#relay-card", lane="alert",
                        about="도메인으로 열기", gist="토큰 주인이 바뀌어 스스로 껐다")
        except Exception:  # noqa: BLE001 — 알림이 연결을 죽이지 않는다
            pass
        self._fails, self._not_before = 0, 0.0
        self._set("off", reason=f"토큰 주인이 바뀌었다({owner} → {login}) — 도메인으로 열기를 껐다")

    def _serve(self, link, token, u, where):
        """산 연결 — 읽기 루프를 이 스레드가 돌고 감시 스레드가 스위치·토큰·ping 을 본다."""
        self._link = link
        self._set("up", outside_url=link.outside)
        t0 = self._clock()
        # 견줄 지문은 맞잡을 때 쓴 토큰의 것이다 — 여기서 파일을 다시 읽으면 그 사이의 바뀜을 영영 못 본다(이슈 #20816)
        threading.Thread(target=self._monitor, args=(link, relayproto.token_hash(token)), name="relay-monitor",
                         daemon=True).start()
        try:
            link.run()
        finally:
            self._link = None
        alive = self._clock() - t0
        why = link.closed_reason
        if why in ("off", "token_changed", "stop"):
            self._not_before = 0.0                     # 우리가 끊었다 — 실패가 아니다. 켜져 있으면 곧바로 다시 본다
            self._set("off" if why == "off" else "connecting")
            return
        self._fail("down", f"{where} 와의 연결이 끊겼다({why})", alive=alive)

    def _monitor(self, link, fp):
        last_ping = self._clock()
        while not link.done.is_set() and not self._stop.is_set():
            gen = self._gen_now()
            on, owner = self._switch()
            if not on or owner.lower() != link.login.lower():
                return link.drain_close("off")
            if _token_fp() != fp:
                return link.close("token_changed")
            if time.monotonic() - link.chan.last_rx > relayproto.DEAD_SEC:
                return link.close("dead")
            if self._clock() - last_ping >= relayproto.PING_SEC:
                last_ping = self._clock()
                try:
                    link.chan.ping()
                except relayproto.Closed:
                    return link.close("ping_failed")
            self._wait(LIVE_POLL_SEC, gen, link.done)


def _close_quiet(sock):
    try:
        sock.close()
    except OSError:
        pass


def start(srv, *, connect=None, clock=time.monotonic, sleep=None, log=None):
    """중계 스레드를 띄운다(`console.main` 이 서버를 만든 뒤 부른다). 이미 있으면 그것을 멈추고 바꾼다."""
    global CLIENT
    old, CLIENT = CLIENT, RelayClient(srv, connect=connect, clock=clock, sleep=sleep, log=log)
    if old is not None:
        old.stop(1.0)
    return CLIENT.start()
