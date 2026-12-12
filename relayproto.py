"""사외 길 중계 규약 — 웹소켓 프레임·중계 프레임·서명·머리 거름(이슈 #2294 판 F 3.2~3.5).

서버 허브(`server/relay.py`)와 콘솔 나가는 연결(`relay_client.py`)이 함께 쓰는 공용 모듈이다. 표준 라이브러리만 쓰고
콘솔 모듈(`console`·`issues`·`ui`·`codeview`·`plugin_registry`)과 `server/` 를 import 하지 않는다(그물 `tests/test_relayproto.py`).

- 바깥 층: RFC 6455 의 필요한 부분만(핸드셰이크 accept, 이진·ping·pong·close 프레임, 클라이언트 가림). 확장·조각 메시지는 없다.
- 안쪽 층: 이진 메시지 하나가 중계 프레임 하나 — `[종류 1바이트][스트림 4바이트 big-endian][내용]`, 내용 ≤ `MAX_PAYLOAD`.
- 서명: 연결마다 새 열쇠 `conn_key` 로 요청 머리(메서드·경로·사람·접두·머리 목록·본문 길이)를 HMAC-SHA256 으로 묶는다.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import struct
import threading
import time
import urllib.parse

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # RFC 6455 4.2.2

MAX_PAYLOAD = 64 * 1024        # 중계 프레임 내용 상한(64 KiB)
WINDOW = 512 * 1024            # 스트림마다 방향마다 창
ACK_EVERY = 256 * 1024         # 이만큼 써 넘길 때마다 WINDOW 를 보낸다
MAX_STREAMS = 32               # 한 연결의 동시 스트림
PING_SEC = 25
DEAD_SEC = 60
RESP_HEAD_TIMEOUT = 30

# 중계 프레임 종류(3.2 표). 이름 `WINDOW` 는 창 크기 상수가 쓰므로 종류 8 은 `K_WINDOW` 다.
REQ = 1
REQ_BODY = 2
REQ_END = 3
RESP_HEAD = 4
RESP_BODY = 5
RESP_END = 6
CANCEL = 7
K_WINDOW = 8
KINDS = {REQ: "REQ", REQ_BODY: "REQ_BODY", REQ_END: "REQ_END", RESP_HEAD: "RESP_HEAD",
         RESP_BODY: "RESP_BODY", RESP_END: "RESP_END", CANCEL: "CANCEL", K_WINDOW: "WINDOW"}

# 쪽 이동(`Sec-Fetch-Mode: navigate`) 화면 HTML 의 캐시 머리(이슈 #20060 판 2) — 콘솔 `Handler._send` 가 내고 중계
# (`response_headers`)가 글자 그대로 견준다. 중계는 콘솔 모듈을 import 하지 않으므로 값은 여기 두고 콘솔이 가져간다.
# `no-cache` 는 저장하되 쓸 때마다 묻는다 — 화면 자신의 `no-store` 가 뒤로가기 캐시를 막고 있었다. `Vary` 의 두 낱말은
# 같은 출처 스크립트가 `fetch(…, {cache:'only-if-cached'})` 로 저장된 화면을 꺼내는 길을 막는다(스크립트는 그 값을 못 꾸민다).
NAV_CACHE = "private, no-cache"
NAV_VARY = "Accept-Encoding, Sec-Fetch-Mode, Sec-Fetch-Dest"

OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0x1, 0x2, 0x8, 0x9, 0xA

_CLOSE_REASON_MAX = 123  # 제어 프레임 내용 125 - 코드 2


class ProtocolError(Exception):
    """규약 위반. `code` 는 닫을 때 보낼 웹소켓 close 코드(1002 규약 위반, 1009 너무 큼, 1003 받을 수 없는 종류)."""

    def __init__(self, code, msg=""):
        super().__init__(msg or str(code))
        self.code = code


class Closed(Exception):
    """연결이 닫혔다. `code`·`reason` 은 close 프레임의 값(소켓이 그냥 끊겼으면 1006)."""

    def __init__(self, code=1000, reason=""):
        super().__init__(f"{code} {reason}".strip())
        self.code = code
        self.reason = reason


# ── 핸드셰이크 ──────────────────────────────────────────────

def ws_accept(key):
    """`Sec-WebSocket-Key` → `Sec-WebSocket-Accept`."""
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")


def ws_key():
    """클라이언트 핸드셰이크 키(무작위 16바이트의 base64)."""
    return base64.b64encode(os.urandom(16)).decode("ascii")


def nonce_hex(nbytes):
    """무작위 `nbytes` 바이트의 16진 글(길이 2*nbytes)."""
    return secrets.token_hex(nbytes)


def token_hash(token):
    """연결 토큰 평문 → 서명 열쇠의 밑감(utf-8 바이트 sha256 16진). 서버 `conntoken.token_hash` 와 같은 값이어야 한다."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ── 웹소켓 프레임 ──────────────────────────────────────────

def _write_all(wfile, data):
    """`wfile.write` 가 일부만 쓰고 개수를 돌려주는 날 소켓 파일이어도 끝까지 쓴다."""
    view = memoryview(data)
    while len(view):
        n = wfile.write(view)
        if n is None:  # 버퍼 파일(BufferedWriter 등)은 다 받아 들이고 None 을 줄 수 있다
            return
        view = view[n:]


def write_frame(wfile, opcode, payload, *, mask):
    """FIN=1 프레임 하나를 쓴다. `mask` 면 무작위 가림 열쇠로 내용을 가린다(클라이언트 → 서버는 의무)."""
    n = len(payload)
    head = bytearray([0x80 | opcode])
    flag = 0x80 if mask else 0
    if n < 126:
        head.append(flag | n)
    elif n < 65536:
        head.append(flag | 126)
        head += struct.pack(">H", n)
    else:
        head.append(flag | 127)
        head += struct.pack(">Q", n)
    if mask:
        key = os.urandom(4)
        head += key
        payload = _xor_mask(payload, key)
    _write_all(wfile, bytes(head) + bytes(payload))


def _xor_mask(data, key):
    if not data:
        return b""
    n = len(data)
    # 4바이트 열쇠를 길이만큼 펴서 정수 xor 한 번으로 가린다(바이트 루프보다 훨씬 빠르다)
    stream = (key * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(stream, "big")).to_bytes(n, "big")


def _read_exact(rfile, n):
    buf = b""
    while len(buf) < n:
        chunk = rfile.read(n - len(buf))
        if not chunk:
            raise Closed(1006, "eof")
        buf += chunk
    return buf


def read_frame(rfile, *, expect_masked, max_len=MAX_PAYLOAD + 5):
    """프레임 하나를 읽어 `(opcode, 가림을 벗긴 내용)` 을 낸다.

    조각(FIN=0 또는 opcode 0)·예약 비트·가림 규칙 위반·긴 제어 프레임은 `ProtocolError(1002)`, 내용이 `max_len` 을 넘으면
    내용을 읽기 전에 `ProtocolError(1009)`. 스트림이 끊기면 `Closed(1006)`."""
    b0, b1 = _read_exact(rfile, 2)
    opcode = b0 & 0x0F
    if not b0 & 0x80 or opcode == 0:
        raise ProtocolError(1002, "fragmented message")
    if b0 & 0x70:
        raise ProtocolError(1002, "reserved bits")
    masked = bool(b1 & 0x80)
    if masked != expect_masked:
        raise ProtocolError(1002, "mask rule violated")
    n = b1 & 0x7F
    if n == 126:
        (n,) = struct.unpack(">H", _read_exact(rfile, 2))
    elif n == 127:
        (n,) = struct.unpack(">Q", _read_exact(rfile, 8))
    if opcode >= 0x8 and n > 125:
        raise ProtocolError(1002, "control frame too long")
    if n > max_len:
        raise ProtocolError(1009, "frame too large")
    key = _read_exact(rfile, 4) if masked else b""
    payload = _read_exact(rfile, n) if n else b""
    if masked:
        payload = _xor_mask(payload, key)
    return opcode, payload


# ── 중계 프레임 ────────────────────────────────────────────

def encode(kind, stream, payload=b""):
    """중계 프레임 → 이진 메시지. 모르는 종류·범위 밖 스트림·`MAX_PAYLOAD` 초과는 `ValueError`."""
    if kind not in KINDS:
        raise ValueError(f"모르는 종류: {kind}")
    if not 0 <= stream <= 0xFFFFFFFF:
        raise ValueError(f"스트림 번호가 범위 밖: {stream}")
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"내용이 {MAX_PAYLOAD}바이트를 넘는다: {len(payload)}")
    return struct.pack(">BI", kind, stream) + bytes(payload)


def decode(msg):
    """이진 메시지 → `(종류, 스트림, 내용)`. 머리가 짧거나 모르는 종류면 `ProtocolError(1002)`, 내용이 크면 1009."""
    if len(msg) < 5:
        raise ProtocolError(1002, "relay frame too short")
    kind, stream = struct.unpack(">BI", msg[:5])
    if kind not in KINDS:
        raise ProtocolError(1002, f"unknown kind {kind}")
    if len(msg) - 5 > MAX_PAYLOAD:
        raise ProtocolError(1009, "relay payload too large")
    return kind, stream, bytes(msg[5:])


# ── 채널 ───────────────────────────────────────────────────

class Channel:
    """웹소켓 위의 중계 프레임 송수신. `client=True` 면 보낼 때 가리고 받는 프레임은 가림이 없어야 한다(서버는 반대).

    `send` 는 스레드 안전하다(보내기 잠금 하나). `recv` 는 한 스레드만 부른다. 소켓 닫기는 부른 쪽 몫이다 —
    `close()` 는 close 프레임만 보낸다."""

    def __init__(self, sock, *, client):
        self.sock = sock
        self.client = client
        self._r = sock.makefile("rb")
        self._lock = threading.Lock()
        self.last_rx = time.monotonic()
        self.closed = False

    def _send_raw(self, opcode, payload):
        with self._lock:
            try:
                write_frame(_SockWriter(self.sock), opcode, payload, mask=self.client)
            except OSError as e:
                self.closed = True
                raise Closed(1006, f"send failed: {e}") from e

    def send(self, kind, stream, payload=b""):
        if self.closed:
            raise Closed(1006, "channel closed")
        self._send_raw(OP_BINARY, encode(kind, stream, payload))

    def ping(self):
        if self.closed:
            raise Closed(1006, "channel closed")
        self._send_raw(OP_PING, b"")

    def close(self, code=1000, reason=""):
        """close 프레임을 보내고 닫힘으로 적는다(되풀이해도 한 번만 보낸다, 보내기 실패는 삼킨다)."""
        with self._lock:
            if self.closed:
                return
            self.closed = True
            cut = reason.encode("utf-8")[:_CLOSE_REASON_MAX].decode("utf-8", "ignore")  # 글자 중간을 자르지 않는다
            body = struct.pack(">H", code) + cut.encode("utf-8")
            try:
                write_frame(_SockWriter(self.sock), OP_CLOSE, body, mask=self.client)
            except OSError:
                pass

    def recv(self):
        """다음 중계 프레임 `(종류, 스트림, 내용)`. ping 에는 pong 으로 답하고 pong 은 `last_rx` 만 고친다.

        close 를 받으면 답례 close 뒤 `Closed`. 규약 위반(텍스트 프레임·조각·가림 위반·큰 프레임·모르는 종류)은 코드를 실어
        닫고 `Closed(코드)` 를 올린다."""
        while True:
            try:
                opcode, payload = read_frame(self._r, expect_masked=not self.client)
            except ProtocolError as e:
                self.close(e.code, str(e))
                raise Closed(e.code, str(e)) from e
            except TimeoutError:
                raise
            except (OSError, ValueError) as e:  # 끊김·TLS 오류·닫힌 파일
                self.closed = True
                raise Closed(1006, str(e)) from e
            except Closed:
                self.closed = True
                raise
            self.last_rx = time.monotonic()
            if opcode == OP_BINARY:
                try:
                    return decode(payload)
                except ProtocolError as e:
                    self.close(e.code, str(e))
                    raise Closed(e.code, str(e)) from e
            if opcode == OP_PING:
                self._send_raw(OP_PONG, payload)
                continue
            if opcode == OP_PONG:
                continue
            if opcode == OP_CLOSE:
                code, reason = 1005, ""
                if len(payload) >= 2:
                    (code,) = struct.unpack(">H", payload[:2])
                    reason = payload[2:].decode("utf-8", "replace")
                self.close(code if 1000 <= code <= 4999 and code not in (1004, 1005, 1006, 1015) else 1000)
                raise Closed(code, reason)
            # 텍스트(0x1)와 모르는 opcode — 받을 수 없는 종류
            self.close(1003, "binary only")
            raise Closed(1003, "binary only")


class _SockWriter:
    """`write_frame` 이 쓰는 최소 파일꼴 — `sendall` 로 끝까지 보낸다."""

    __slots__ = ("sock",)

    def __init__(self, sock):
        self.sock = sock

    def write(self, data):
        self.sock.sendall(data)
        return len(data)


# ── 흐름 조절 ──────────────────────────────────────────────

class Credit:
    """보내는 쪽 창. `take` 는 `n` 바이트 몫이 날 때까지 기다리고, `give` 가 받는 쪽의 `WINDOW` 증가분을 더한다."""

    def __init__(self, initial=WINDOW):
        self._avail = initial
        self._cancelled = False
        self._cv = threading.Condition()

    def take(self, n, timeout):
        """`n` 바이트를 얻으면 True. 시간이 다 되거나 `cancel` 됐으면 False(못 얻으면 아무것도 빼지 않는다)."""
        deadline = time.monotonic() + timeout
        with self._cv:
            while True:
                if self._cancelled:
                    return False
                if self._avail >= n:
                    self._avail -= n
                    return True
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._cv.wait(left)

    def give(self, n):
        with self._cv:
            self._avail += n
            self._cv.notify_all()

    def cancel(self):
        """기다리는 쪽을 모두 깨워 False 를 받게 한다(이후 `take` 도 False)."""
        with self._cv:
            self._cancelled = True
            self._cv.notify_all()


class Acker:
    """받는 쪽 확인. 써 넘긴 바이트를 `consumed` 로 쌓다가 `every` 가 차면 보낼 `WINDOW` 증가분을 낸다."""

    def __init__(self, every=ACK_EVERY):
        self.every = every
        self._pending = 0
        self._lock = threading.Lock()

    def consumed(self, n):
        with self._lock:
            self._pending += n
            if self._pending < self.every:
                return 0
            out, self._pending = self._pending, 0
            return out


# ── 서명 ───────────────────────────────────────────────────

def conn_key(token_hash_hex, conn_id, server_nonce, console_nonce):
    msg = "|".join(("wd-relay-v1", conn_id, server_nonce, console_nonce)).encode("ascii")
    return hmac.new(token_hash_hex.encode("ascii"), msg, hashlib.sha256).digest()


def _canonical(*, conn_id, stream, method, target, user_id, login, prefix, body, headers):
    hj = json.dumps(headers, separators=(",", ":"), ensure_ascii=False)
    return "\n".join(["wd-relay-v1", conn_id, str(stream), method, target, str(user_id), login, prefix,
                      body, hashlib.sha256(hj.encode("utf-8")).hexdigest()]).encode("utf-8")


def sign(key, **f):
    d = hmac.new(key, _canonical(**f), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(d).rstrip(b"=").decode("ascii")


def _fields_typed(f):
    """와이어에서 풀린 칸의 형 — 번호는 int(bool 아님), 나머지 글 칸은 str, 머리 목록은 list. 칸 이름도 정확히 아홉이어야 한다."""
    if set(f) != {"conn_id", "stream", "method", "target", "user_id", "login", "prefix", "body", "headers"}:
        return False
    return (all(isinstance(f[n], int) and not isinstance(f[n], bool) for n in ("stream", "user_id"))
            and all(isinstance(f[n], str) for n in ("conn_id", "method", "target", "login", "prefix", "body"))
            and isinstance(f["headers"], list))


def verify(key, sig, **f):
    """서명이 맞으면 True. 와이어에서 온 값이라 비ASCII 글·형이 틀린 칸·빠진 칸도 예외 없이 False 다."""
    if not isinstance(sig, str) or not _fields_typed(f):
        return False
    try:
        want = sign(key, **f).encode("ascii")
        return hmac.compare_digest(want, sig.encode("utf-8"))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


# ── 머리 거름(3.5) ─────────────────────────────────────────

# 출처 주소 머리는 읽는 곳이 아니라 지우는 목록에만 든다 — 브라우저가 실어 보낸 값을 콘솔이 출처로 믿지 않게 중계에서 떼어
# 낸다. `tests/test_auth_nets.py` 의 출처 주소 그물은 이 이름 하나(`DROP_SOURCE_ADDR_HEADER`)를 이름 단 예외로 둔다(이슈 #20014).
DROP_SOURCE_ADDR_HEADER = "x-real-ip"
REQ_DROP = {"cookie", "authorization", "forwarded", DROP_SOURCE_ADDR_HEADER, "host", "connection", "keep-alive",
            "te", "upgrade", "transfer-encoding"}
REQ_DROP_PREFIX = ("proxy-", "x-forwarded-", "x-watchdog-relay-")
# 보고 머리 셋(`nel`·`report-to`·`reporting-endpoints`)은 응답 하나가 아니라 **출처 전체**에 남는다 — 포털과 모든 사람의 콘솔이 한
# 출처라, 한 콘솔이 심으면 그 브라우저가 나중에 연 남의 주소(표가 든 주소까지)를 그 콘솔이 고른 곳에 보고한다. `x-accel-*` 는 앞단
# nginx 를 부린다 — `X-Accel-Redirect` 면 nginx 가 응답을 통째로 갈아 서버가 붙인 격리 줄이 사라진다. 예외(`-buffering`)도 두지
# 않는다: 콘솔은 안 내고 nginx 는 `proxy_buffering off` 다.
RESP_DROP = {"set-cookie", "service-worker-allowed", "clear-site-data", "strict-transport-security",
             "alt-svc", "connection", "keep-alive", "transfer-encoding", "nel", "report-to", "reporting-endpoints"}
RESP_DROP_PREFIX = ("x-accel-",)


def request_headers(pairs, *, guest=False):
    """브라우저 요청 머리 → 콘솔로 넘길 머리(포털 쿠키·인증·hop-by-hop·중계 머리를 지운다). `guest`(공유로 온 손님, 이슈 #20059
    판 4)면 `Referer` 도 지운다 — 손님이 자기 콘솔에서 눌러 왔으면 그 화면 주소와 질의가 든다."""
    hop = {t.strip().lower() for k, v in pairs if k.lower() == "connection" for t in v.split(",")}
    return [[k, v] for k, v in pairs
            if (lk := k.lower()) not in REQ_DROP and lk not in hop and not lk.startswith(REQ_DROP_PREFIX)
            and not (guest and lk == "referer")]


def _nav_page(pairs):
    """콘솔이 쪽 이동 화면 머리를 **글자 그대로** 낸 HTML 인가 — `Content-Type: text/html…` 이고 `Cache-Control` 이 정확히
    `NAV_CACHE`, `Vary` 가 정확히 `NAV_VARY` 한 줄씩이다(이슈 #20060 판 2). 조금이라도 다르면 아니다."""
    def vals(name):
        return [v for k, v in pairs if k.lower() == name]
    ct = vals("content-type")
    return (len(ct) == 1 and ct[0].strip().lower().startswith("text/html")
            and vals("cache-control") == [NAV_CACHE] and vals("vary") == [NAV_VARY])


_SHOW_CACHE_RE = re.compile(r"private, max-age=([0-9]{1,6})")


def _show_private_cache(pairs, app_path):
    """`/show/` 응답이 `Cache-Control: private, max-age=<0~TICKET_TTL_SEC>` 한 줄을 **글자 그대로** 냈나(이슈 #20059 판 2)."""
    if not app_path.startswith("/show/"):
        return False
    vals = [v for k, v in pairs if k.lower() == "cache-control"]
    m = len(vals) == 1 and _SHOW_CACHE_RE.fullmatch(vals[0])
    return bool(m) and int(m.group(1)) <= TICKET_TTL_SEC


def response_headers(pairs, app_path):
    """콘솔 응답 머리 → 브라우저로 넘길 머리. `/assets/` 밖은 `Cache-Control: no-store` 로 덮는다.

    예외 하나(이슈 #20060 판 2): 콘솔이 쪽 이동 화면 머리(`NAV_CACHE` + `NAV_VARY`)를 정확히 그 값으로 낸 HTML 은 그대로
    넘긴다 — 뒤로가기 캐시로 되살아나게. 덮던 까닭(같은 출처 다른 앱이 브라우저 캐시에서 콘솔 화면을 꺼내 읽기, 사외 길 설계
    3.5)은 `Vary` 의 `Sec-Fetch-Mode`·`Sec-Fetch-Dest` 가 막는다(스크립트의 `fetch` 는 그 값을 꾸밀 수 없다).
    다른 하나(이슈 #20059 판 2): `/show/` 의 응답이 `private, max-age=<0~표 수명>` 한 줄이면 그대로 넘긴다 — 주인 브라우저만 쓰는
    사설 캐시라 격리 자원이 매번 다시 오지 않게."""
    out = [[k, v] for k, v in pairs if (lk := k.lower()) not in RESP_DROP and not lk.startswith(RESP_DROP_PREFIX)]
    if not app_path.startswith("/assets/") and not _nav_page(out) and not _show_private_cache(out, app_path):
        out = [p for p in out if p[0].lower() != "cache-control"] + [["Cache-Control", "no-store"]]
    return out


def ticket_response_headers(pairs, app_path, *, guest):
    """표 주소로 온 요청에 넘길 응답 머리 — `response_headers` 결과에 격리 줄(`SANDBOX`)을 더한다(이슈 #20059 판 4).

    **주인의 표에도 붙인다.** 표 주소는 쿠키 없이 열려 남의 화면에 틀로 뜰 수 있고, 보는 사람은 그 콘솔을 믿지 않는다 — 고친 콘솔이
    CSP 를 빼먹으면 보는 사람의 출처(포털과 자기 콘솔)에서 스크립트가 돈다. 콘솔이 낸 CSP 는 안 지운다 — 브라우저는 여러 줄을 모두
    지켜, 한 줄을 더하면 좁아지기만 한다. 격리 경로 넷이 내는 `sandbox` 는 이 줄과 같거나 더 좁아 주인이 잃는 것은 없다.
    `guest`(공유로 온 사람)면 `Cache-Control` 이 언제나 `no-store` 다 — 주인의 사설 캐시 규칙은 그대로다."""
    out = response_headers(pairs, app_path)
    if guest:
        out = [p for p in out if p[0].lower() != "cache-control"] + [["Cache-Control", "no-store"]]
    return out + [["Content-Security-Policy", SANDBOX]]


def target_ok(method, target):
    """콘솔이 받을 요청줄인가 — 메서드는 GET·POST, 경로는 `/` 로 시작하고 `//` 로 시작하지 않으며 제어 문자가 없다."""
    if method not in ("GET", "POST"):
        return False
    if not isinstance(target, str) or not target.startswith("/") or target.startswith("//"):
        return False
    return not any(ord(c) < 32 or 0x7F <= ord(c) < 0xA0 for c in target)


_BODY_RE = re.compile(r"length:(\d{1,12})")
_HDR_NAME_RE = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")


def req_clean(method, target, headers):
    """요청줄·머리로 그대로 쓸 수 있나 — `target_ok` 에 더해 공백(요청줄을 깬다)과 latin-1 밖 글자, 머리 이름·값 꼴.

    콘솔(`relay_client.verify_req`)과 서버(`server/relay.py` `_pass`)가 **같은 이 함수**를 부른다. 콘솔은 어긋난 요청을 한 연결에서 세 번
    받으면 연결을 닫으므로, 서버가 이보다 넓게 넘기면 로그인 없는 손님이 주인의 연결을 끊는다(이슈 #20059 판 4). 여기를 좁히면 옛
    서버가 넘긴 요청을 새 콘솔이 세고, 넓히면 새 서버가 넘긴 요청을 옛 콘솔이 센다."""
    if not target_ok(method, target):
        return False
    if any(c.isspace() for c in target):
        return False
    try:
        target.encode("latin-1")
    except UnicodeEncodeError:
        return False
    for h in headers:
        if not (isinstance(h, list) and len(h) == 2 and all(isinstance(x, str) for x in h)):
            return False
        k, v = h
        if not _HDR_NAME_RE.fullmatch(k) or any(c in v for c in "\r\n\0"):
            return False
        try:
            v.encode("latin-1")
        except UnicodeEncodeError:
            return False
    return True


def body_len(body):
    """서명된 `body` 글 → `None`(본문 없음) · 길이 · `-1`(꼴이 틀림 — 12자리를 넘는 길이 포함). `req_clean` 처럼 양쪽이 함께 쓴다."""
    if body == "none":
        return None
    m = _BODY_RE.fullmatch(body) if isinstance(body, str) else None
    return int(m.group(1)) if m else -1


# ── 격리 경로와 표 주소(이슈 #20059 판 1) ───────────────────────
# 문지기는 로그인한 브라우저의 "격리 경로" 이동 요청을 표 주소 `/c/<id>/~<표>/…` 로 돌려보낸다. 아래는 그 경로를 가르고
# 표 주소를 풀고 앞부분 밖으로 새지 않는지 재는 순수 함수다(서버 `relay.py` 와 콘솔 `tlsserve.py` 가 함께 읽는다).

TICKET_RE = re.compile(r"[0-9a-f]{32}")
TICKET_TTL_SEC = 12 * 3600     # 표 하나의 수명
TICKET_MAX_STREAMS = 24        # 연결 하나에서 표로 온 요청이 동시에 쥘 스트림(`MAX_STREAMS` 32 중)
TICKET_WAIT_SEC = 10.0         # 스트림 자리를 기다리는 한도
H_TICKET = "X-Watchdog-Relay-Ticket"
H_VIEWER = "X-Watchdog-Relay-Viewer"

# 손님 길(이슈 #20059 판 4) — 주인이 공유한 `/show/<열쇠>/` 하나를 남이 연다
H_GUEST = "X-Watchdog-Relay-Guest"   # 손님의 요청이면 `1`(서명된 머리)
GUEST_MAX_STREAMS = 12         # 연결 하나에서 손님이 동시에 쥘 스트림(`TICKET_MAX_STREAMS` 24 중 — 나머지는 주인 몫)
STATE_SUB = "__show/state"     # `/show/<열쇠>/` 아래 대리의 쿠키 상태 끝점 — 보기만 허용된 손님도 `POST` 하는 한 자리
# 격리 문서의 `sandbox` 한 벌 — 콘솔(`isolate.csp`)과 서버(`ticket_response_headers`)가 같은 글자를 쓴다. `allow-same-origin` 을
# 넣지 않는다(까닭은 `isolate.py` 머리).
SANDBOX = "sandbox allow-scripts allow-forms allow-modals allow-downloads allow-popups"

# 사내 주소(이슈 #20219 판 2) — 셋 다 `x-watchdog-relay-` 로 시작해 브라우저가 실어 오면 `request_headers` 가 지운다
H_ORIGIN = "X-Watchdog-Relay-Origin"   # 요청마다 서버 → 콘솔: 이 요청이 들어온 출처(사내 주소냐 공개 주소냐)
H_LAN = "X-Watchdog-Relay-Lan"         # 중계 101 응답에 서버 → 콘솔: 서버의 사내 주소
H_DIRECT = "X-Watchdog-Relay-Direct"   # 연결 요청에 콘솔 → 서버
BASE_MAX = 256                         # `clean_base` 가 받는 주소 길이 상한


def clean_base(value):
    """받을 수 있는 절대 주소면 끝 `/` 를 뗀 값, 아니면 `""`. 받는 꼴: `str`, `BASE_MAX` 자 이하, ASCII 출력 글자(0x21-0x7E)만,
    스킴 `http`·`https`, 호스트 있음, 사용자 정보·질의·조각 없음. 글자 검사는 `urlsplit` **앞**에 원래 글에 한다 — `urlsplit` 은
    `\\r`·`\\n`·탭을 말없이 지워 뒤에서 보면 놓친다. `\\` 도 받지 않는다(브라우저는 `/` 로 읽어 갈래가 갈린다)."""
    if not isinstance(value, str) or not value or len(value) > BASE_MAX:
        return ""
    if any(not 0x21 <= ord(c) <= 0x7E for c in value) or any(c in value for c in "?#\\"):
        return ""
    try:
        u = urllib.parse.urlsplit(value)
        u.port                                 # 포트 꼴이 틀리면 ValueError
    except ValueError:
        return ""
    if u.scheme not in ("http", "https") or not u.hostname or "@" in u.netloc:
        return ""
    if u.username is not None or u.password is not None or u.query or u.fragment:
        return ""
    return value.rstrip("/")


def origin_of(url):
    """주소 → 바깥 origin `scheme://호스트[:포트]`(IPv6 는 `[…]`, 사용자 정보는 버린다). 빈 값이거나 스킴·호스트가 안 서면 `""`.
    `relay_client._origin` 과 같은 규칙이다 — 주소에 적힌 포트는 기본 포트여도 그대로 둔다."""
    if not url or not isinstance(url, str):
        return ""
    try:
        u = urllib.parse.urlsplit(url)
        port = u.port
    except ValueError:
        return ""
    host = u.hostname or ""
    if not u.scheme or not host:
        return ""
    if ":" in host:
        host = f"[{host}]"
    return f"{u.scheme}://{host}" + (f":{port}" if port else "")

_SHA40_RE = re.compile(r"[0-9a-f]{40}")


def _seg_ok(seg, allow_slash=False):
    """앞부분 마디 하나를 한 번 풀어 낸 값이 `.`·`..` 가 아니고 `\\`·NUL 이 없고(`allow_slash` 가 아니면 `/` 도 없으면) True.
    `allow_slash` 면 푼 값을 `/` 로 나눈 조각마다 `.`·`..`·빈 값이 아니어야 한다(`..%2F..` 같은 ref 를 막는다)."""
    val = urllib.parse.unquote(seg)
    if val in (".", "..") or "\\" in val or "\x00" in val:
        return False
    if not allow_slash:
        return "/" not in val
    return all(part not in ("", ".", "..") for part in val.split("/"))


def _num_ok(seg):
    return seg.isascii() and seg.isdecimal()


def isolated_prefix(app_path):
    """질의를 뗀 앱 경로가 격리 경로 넷(`/code/<저장소>/<ref>/preview/`·`/issues/<n>/report/<m>/a/`·`/show/<키>/`·
    `/screen/<이름>/<sha40>/`) 중 하나 아래면 그 앞부분(끝 `/` 포함)을, 아니면 None. 앞부분 마디는 비어 있으면 안 되고,
    한 번 풀어 낸 값이 `.`·`..` 이거나 `\\`·NUL 을 품으면 안 된다. `/` 는 `/code/` 의 ref 마디만 `%2F` 로 품을 수 있다."""
    parts = app_path.split("?", 1)[0].split("/")
    if parts[0] != "":
        return None
    n = 0                                   # 앞부분을 이루는 마디 수(맨 앞 빈 마디 포함)
    if (len(parts) > 4 and parts[1] == "code" and parts[2] and parts[3] and parts[4] == "preview"
            and _seg_ok(parts[2]) and _seg_ok(parts[3], allow_slash=True)):
        n = 5
    elif (len(parts) > 5 and parts[1] == "issues" and _num_ok(parts[2]) and parts[3] == "report"
          and _num_ok(parts[4]) and parts[5] == "a"):
        n = 6
    elif len(parts) > 2 and parts[1] == "show" and parts[2] and _seg_ok(parts[2]):
        n = 3
    elif (len(parts) > 3 and parts[1] == "screen" and parts[2] and _seg_ok(parts[2])
          and _SHA40_RE.fullmatch(parts[3])):
        n = 4
    if not n or len(parts) <= n:            # 앞부분 뒤에 `/` 가 하나는 더 있어야 한다
        return None
    return "/".join(parts[:n]) + "/"


def split_ticket(tail):
    """`/~<표>/<나머지>` → `(표, "/<나머지>")`. `~` 로 시작하지 않거나 표 꼴이 아니면 None. 나머지가 없으면 `/`,
    표 바로 뒤가 질의면 `/` 를 끼워 `/?x=1` 로 돌려준다."""
    if not isinstance(tail, str) or not tail.startswith("/~"):
        return None
    m = re.fullmatch(r"([^/?]*)(.*)", tail[2:], re.S)
    ticket, rest = m.group(1), m.group(2)
    if not TICKET_RE.fullmatch(ticket):
        return None
    return ticket, rest if rest.startswith("/") else "/" + rest


def under_prefix(app_path, prefix):
    """`app_path` 가 `prefix` 로 글자 그대로 시작하고, 그 뒤 마디마다 한 번 풀어 낸 값에 `/`·`\\` 가 없고 `.`·`..` 도
    아니면 True(표 주소의 앞부분 밖으로 새는 길을 막는다). 질의는 떼고 잰다."""
    path = app_path.split("?", 1)[0]
    if not path.startswith(prefix):
        return False
    for seg in path[len(prefix):].split("/"):
        val = urllib.parse.unquote(seg)
        if "/" in val or "\\" in val or val in (".", ".."):
            return False
    return True
