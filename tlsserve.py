"""관제소(8097)·미리보기(8100)가 함께 쓰는 TLS 서버 부품(이슈 #732).

연결마다 **첫 바이트**로 TLS 와 평문을 가른다. TLS 면 핸드셰이크 뒤 원래
핸들러를 돌리고, 평문이면 같은 포트에서 308 로 https 에 돌려보낸다 — 북마크·
지난 알림·기록 문서 속 옛 `http://` 링크가 사는 유일한 길이다.

**판별은 요청 스레드에서 한다**(`finish_request`). accept 루프(`get_request`)
에서 핸드셰이크하면 느린 연결 하나가 accept 전체를 막는다. 리슨 소켓을 통째로
`wrap_socket` 하는 방식(옛 `tests/live/dev-shell-stubs.py` — #748 에서 걷었다, Python 3.14 의
`HTTPSServer`)은 그 이유와, 평문에 308 을 줄 수 없다는 이유로 못 쓴다.

표준 라이브러리와 핵심 `sitecfg`(루프백 판정)만 쓴다. 인증서 발급·갱신은 docs/deploy.md 「인증서」.
"""
import base64
import hashlib
import os
import re
import socket
import socketserver
import ssl
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer

import relayproto
import sitecfg

_MAXLINE = 65536        # http.server 와 같은 한 줄 상한
_MAXHEADERS = 100       # http.client 와 같은 헤더 줄 수 상한
_DRAIN_MAX = 64 * 1024  # 이 이하의 평문 본문은 읽어 버리고 답한다


_PEM_RE = re.compile(rb"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", re.S)
_LEAF = {}      # 인증서 파일 경로(심링크를 풀지 않은 절대 경로 — 갈아 끼울 때 심링크를 새 파일로 돌려도 실은 것을 찾는다) → (지문 43자, 확인 글자) — 이 프로세스가 **실은** 인증서의 것(이슈 #20594 판 2)


def _leaf_mark(pem):
    """PEM(사슬이어도) 첫 인증서의 DER SHA-256 → (base64url 43자, 앞 4바이트 16진 대문자를 넷씩 띄운 확인 글자). 못 읽으면 None."""
    m = _PEM_RE.search(pem or b"")
    if m is None:
        return None
    try:
        der = base64.b64decode(b"".join(m.group(1).split()), validate=True)
    except ValueError:
        return None
    raw = hashlib.sha256(der).digest()
    hx = raw[:4].hex().upper()
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("="), f"{hx[:4]} {hx[4:]}"


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read(1 << 20)
    except OSError:
        return None


def leaf_mark(cert):
    """`make_context(cert, …)` 가 실은 순간의 첫 인증서 지문과 확인 글자 — 이 프로세스가 실은 적이 없으면 None. 파일을 다시 읽지 않는다:
    인증서를 갈아 끼우고 콘솔을 아직 안 껐다 켰으면 지금 쓰는 인증서의 것을 말해야 한다."""
    return _LEAF.get(os.path.abspath(cert))


def make_context(cert, key):
    """서버 컨텍스트 — TLS 1.2 이상, ALPN `http/1.1`. 파일이 없거나 짝이 안
    맞으면 `OSError`(`ssl.SSLError` 포함)를 그대로 올린다. 실은 인증서의 지문을 `leaf_mark` 가 말하도록 적어 둔다."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.set_alpn_protocols(["http/1.1"])
    before = _read(cert)
    ctx.load_cert_chain(cert, key)      # 짝이 안 맞으면 여기서 KEY_VALUES_MISMATCH
    # 읽는 사이에 파일이 바뀌었으면 어느 것을 실었는지 모른다 — 적지 않는다(지문이 틀린 QR 보다 못 만드는 것이 낫다)
    _LEAF[os.path.abspath(cert)] = _leaf_mark(before) if _read(cert) == before else None
    return ctx


def load_context_or_exit(cert, key, who):
    """`make_context` 가 실패하면 기동을 거부한다 — 토큰이 없을 때(`console.main`
    첫 줄)와 같은 관례다. 조용한 평문 폴백은 두지 않는다: 링크·앱이 전부 https 를
    가리키는데 평문으로 뜨면 '떠 있는데 아무도 못 닿는' 상태가 밖에서 안 보인다."""
    try:
        return make_context(cert, key)
    except OSError as e:
        sys.exit(f"{who}: TLS 인증서를 못 읽었다({e.__class__.__name__}: {e}) — "
                 f"{cert} · {key} — docs/deploy.md 「인증서」")


def plain_bind(host, cert):
    """루프백 바인드이고 인증서 파일이 없는가 — 콘솔이 평문으로 뜨는 조건(`context_for_bind`)이자, 배포(`bin/deploy-console`)가
    TLS 검사(인증서·옛 링크 308·미리보기 TLS)를 건너뛰는 조건이다. 두 곳이 한 줄을 읽어야 어긋나지 않는다.
    직접 주소를 앞문이 가졌으면(`[console] redirect`) 루프백에 묶였어도 밖에서 온다 — 평문으로 안 뜬다."""
    return sitecfg.is_loopback(host) and not os.path.exists(cert) and not sitecfg.console_redirect()


def context_for_bind(host, cert, key, who):
    """바인드 규칙(이슈 #1050) — 루프백 바인드이고 인증서 파일이 없으면 None(평문으로 뜬다).
    그 밖은 `load_context_or_exit` 그대로다. 루프백이어도 인증서가 **있는데** 못 실으면 거부한다
    (조용한 평문 폴백 금지, #732). 루프백 평문은 이 머신 안에서만 닿으니 「떠 있는데 아무도 못
    닿는」 상태가 없다 — 팀 설치의 첫 기동이 인증서 없이 뜨는 길이다."""
    if plain_bind(host, cert):
        return None
    return load_context_or_exit(cert, key, who)


def cert_not_after(path):
    """인증서 만료 시각(epoch 초) — 못 읽으면 None(이슈 #732).

    `openssl x509 -enddate` 의 `notAfter=Dec 23 04:00:00 2028 GMT` 를 표준
    라이브러리 `ssl.cert_time_to_seconds` 로 읽는다(그 함수가 이 형식의 정본이다).
    배포 게이트(`cert_problem`)와 감시기의 tls_cert 점검이 함께 쓴다."""
    try:
        p = subprocess.run(["openssl", "x509", "-enddate", "-noout", "-in", path],
                           capture_output=True, text=True, timeout=15)
    except (subprocess.TimeoutExpired, OSError):
        return None
    out = p.stdout.strip() if p.returncode == 0 else ""
    if not out.startswith("notAfter="):
        return None
    try:
        return ssl.cert_time_to_seconds(out[len("notAfter="):])
    except ValueError:
        return None


def cert_problem(cert, key, now, min_valid_sec):
    """배포 게이트용(`bin/deploy-console`) — 문제가 없으면 None, 있으면 한 줄 사유.

    재는 것 셋(spec 3.8): 둘 다 읽히나 · 짝이 맞나(`load_cert_chain` 이 짝을
    대조한다) · `min_valid_sec` 뒤에도 유효한가."""
    try:
        make_context(cert, key)
    except OSError as e:
        return f"인증서·키를 못 싣는다({e.__class__.__name__}: {e})"
    not_after = cert_not_after(cert)
    if not_after is None:
        return f"만료일을 못 읽었다({cert})"
    if not_after - now < min_valid_sec:
        return f"{int(min_valid_sec // 3600)}시간 안에 만료된다({cert})"
    return None


class RelayAddr(tuple):
    """사외 길 중계 요청의 `client_address` — 튜플 `("relay", stream)` 에 `.stream`·`.prefix`·`.origin` 을 단다.
    `origin` 은 사외 길의 바깥 origin(`https://<서버 호스트>`, 빈 값이면 모른다) — 콘솔이 저장된 글 속 관제소 절대 주소를
    사외 절대 주소로 바꿀 때 접두 앞에 붙인다(사외 링크 설계 3.2).

    네트워크에서는 만들어지지 않는다(프로세스 안 코드, `serve_inproc` 호출자만 만든다).
    그래서 핸들러는 `isinstance(client_address, RelayAddr)` 로 중계로 온 요청을 가른다.
    `relay_client` 를 싣지 않고 `Handler` 가 닿도록 이 모듈에 둔다."""

    def __new__(cls, stream, prefix, origin=""):
        self = super().__new__(cls, ("relay", int(stream)))
        self.prefix = str(prefix)
        self.origin = str(origin or "")
        return self

    @property
    def stream(self):
        return self[1]


def relay_prefix(handler):
    """요청 핸들러가 사외 길(중계)로 온 요청이면 그 접두를, 아니면 `None`. 출처 주소를 읽는 자리는 이 파일뿐이라
    (`tests/test_auth_nets.py` 의 그물) 콘솔 핸들러는 `client_address` 를 직접 만지지 않고 이 함수로 묻는다."""
    addr = getattr(handler, "client_address", None)
    return addr.prefix if isinstance(addr, RelayAddr) else None


def relay_origin(handler):
    """`relay_prefix` 의 짝 — 사외 길 요청이면 바깥 origin(모르면 빈 값), 아니면 빈 값."""
    addr = getattr(handler, "client_address", None)
    return addr.origin if isinstance(addr, RelayAddr) else ""


def relay_ticket(handler):
    """사외 길 요청이 표 주소로 왔으면 그 표(`X-Watchdog-Relay-Ticket`, 이슈 #20059 판 1), 아니면 빈 값. 머리는 서버가 서명한
    중계 요청에만 싣는다(브라우저가 보낸 `X-Watchdog-Relay-*` 는 서버가 지운다). 그래서 `RelayAddr` 로 온 요청에서만 믿고
    꼴(`relayproto.TICKET_RE`)이 맞을 때만 준다 — 사내 요청은 같은 머리를 꾸며 실어도 빈 값이다(CORS 가 거기서 안 열린다)."""
    if not isinstance(getattr(handler, "client_address", None), RelayAddr):
        return ""
    headers = getattr(handler, "headers", None)
    value = headers.get(relayproto.H_TICKET) if headers is not None else None
    return value if isinstance(value, str) and relayproto.TICKET_RE.fullmatch(value) else ""


def relay_viewer(handler):
    """사외 길 요청의 보는 사람(`X-Watchdog-Relay-Viewer` — 로그인 세션과 앞부분의 해시, 이슈 #20059 판 2), 아니면 빈 값.
    `relay_ticket` 과 같은 꼴이다 — `RelayAddr` 로 온 요청에서만 믿고 꼴(`relayproto.TICKET_RE`)이 맞을 때만 준다."""
    if not isinstance(getattr(handler, "client_address", None), RelayAddr):
        return ""
    headers = getattr(handler, "headers", None)
    value = headers.get(relayproto.H_VIEWER) if headers is not None else None
    return value if isinstance(value, str) and relayproto.TICKET_RE.fullmatch(value) else ""


def relay_guest(handler):
    """사외 길 요청이 손님의 것인가(`X-Watchdog-Relay-Guest: 1` — 주인이 공유한 것을 남이 연다, 이슈 #20059 판 4).
    `relay_ticket` 과 같이 `RelayAddr` 로 온 요청에서만 믿는다 — 사내 요청은 같은 머리를 실어도 False 다."""
    if not isinstance(getattr(handler, "client_address", None), RelayAddr):
        return False
    headers = getattr(handler, "headers", None)
    return headers is not None and headers.get(relayproto.H_GUEST) == "1"


def relay_guest_malformed(handler):
    """사외 길 요청에 손님 머리가 있는데 `1` 한 줄이 아닌가(다른 값·빈 값·두 줄). 서버는 그렇게 보내지 않는다 — 주인으로 보지 않고
    거절하라는 뜻이다(`console.Handler._guest_refused`). 사내 요청은 늘 False 다."""
    if not isinstance(getattr(handler, "client_address", None), RelayAddr):
        return False
    return handler.headers.get_all(relayproto.H_GUEST, ["1"]) != ["1"]


def _has_ctl(b):
    return any(c < 0x20 or c == 0x7F for c in b)


class Server(ThreadingHTTPServer):
    """`ssl_ctx=None` 이면 `ThreadingHTTPServer` 와 똑같다(테스트·로컬 실험).

    `log(method, target, code)` 는 평문 요청에 답할 때마다 불린다 — console 은
    ops.log 에 적는다. 옛 링크가 얼마나 쓰이는지 재는 유일한 자리다. 400 이면
    검증 안 된 바이트를 로그로 넘기지 않게 `("?", "", 400)` 만 넘긴다."""
    sniff_timeout = 10      # 첫 바이트·핸드셰이크·평문 요청 읽기의 제한 시간(초)

    def __init__(self, addr, handler, ssl_ctx=None, log=None, redirect=""):
        self.ssl_ctx = ssl_ctx
        self.redirect_log = log
        super().__init__(addr, handler)
        # 목적지는 **바인드 주소**로 짓는다 — Host 헤더를 되울리면 그 값을 보낸
        # 쪽이 목적지를 고른다. OPS_SVC_BASE 로 고정하면 여분 포트 워크트리
        # 콘솔의 평문 요청이 운영 콘솔로 새어 간다. 루프백에 묶이고 직접 주소를 앞문이
        # 가졌으면 사이트 설정이 적은 그 주소다(`config.redirect_origin`, 이슈 #20676).
        host, port = self.server_address[:2]
        self.https_origin = (redirect or f"https://{host}:{port}").encode("ascii")

    def finish_request(self, request, client_address):
        if self.ssl_ctx is None:
            return super().finish_request(request, client_address)
        try:
            # TLS 는 한 응답을 여러 기록으로 나눠 쓴다. Nagle 과 상대의 지연 ACK 가
            # 겹치면 응답마다 첫 바이트가 약 40ms 멈춘다(이슈 #749 실측 40.7ms → 0.2ms).
            request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass                    # 이미 끊긴 소켓 — 아래 recv 가 조용히 닫는다
        request.settimeout(self.sniff_timeout)
        try:
            first = request.recv(1, socket.MSG_PEEK)
        except OSError:
            return                  # 제한 시간 안에 아무것도 안 왔다 — 조용히 닫는다
        if not first:
            return                  # 보내기 전에 끊었다
        if first != b"\x16":        # TLS 핸드셰이크 레코드가 아니면 평문이다
            self._redirect(request)
            return
        try:
            tls = self.ssl_ctx.wrap_socket(request, server_side=True)
        except OSError as e:        # ssl.SSLError 포함 — 모르는 CA·쓰레기 바이트
            # 폰이 왜 안 붙는지 물을 때 답할 자리다(journal).
            print(f"[tls] {client_address[0]} 핸드셰이크 실패"
                  f"({e.__class__.__name__}): {e}", file=sys.stderr, flush=True)
            return
        # `wrap_socket` 은 원래 소켓을 detach 한다(CPython 3.13 ssl.py) — 뒤에서
        # socketserver 가 닫는 것은 빈 껍데기라 TLS 소켓은 여기서 닫는다. 그냥
        # 닫지 않고 `unwrap()`으로 닫는 이유는 RFC 8446 이다 — TLS 는 close_notify
        # 로 닫아야 하는데 `SSLSocket.shutdown()`은 상속받은 raw 소켓 shutdown이라
        # SSL 레코드가 아니라 TCP half-close 뿐이었다. curl 처럼 엄격한 클라이언트는
        # Content-Length 없는 응답(console.py 의 302 다수가 이 모양이다)의 본문을
        # 다 받고도 close_notify 가 없으면 "unexpected eof"로 실패한다(2026-09-23
        # 실측: curl 8.14.1/OpenSSL 3.5.3 이 close_notify 없는 응답에서 rc 56 으로
        # 끝났다). 상대가 답례 close_notify 를 안 보내도 요청 스레드가 기다리며
        # 막히면 안 되니 짧은 timeout 안에서만 보낸다.
        try:
            tls.settimeout(None)    # 핸들러가 자기 timeout 을 가지면 setup() 이 다시 건다
            super().finish_request(tls, client_address)
        except (ConnectionError, ssl.SSLError):
            # 요청 없이 끊는 연결(브라우저 예비 연결 등)은 TLS 에선 BrokenPipe·
            # ConnectionReset·SSLEOFError 로 올라온다 — 평문이면 빈 읽기로 조용히 끝날
            # 일이라 traceback 을 journal 에 남기지 않는다(2026-09-23 실측 20/20).
            # 핸들러 자신의 버그(그 밖의 예외)는 그대로 handle_error 로 간다.
            pass
        finally:
            try:
                tls.settimeout(0.5)
                tls.unwrap()         # close_notify 발신(+가능하면 상대 응답 대기)
            except (OSError, ValueError):
                # 이미 끊겼으면 OSError, `_sslobj`가 이미 비었으면(예: 중복 unwrap)
                # ValueError(ssl.py `SSLSocket.unwrap`) — 어느 쪽이든 상대가 답례를
                # 안 해도 조용히 넘어간다. 모든 TLS 연결이 이 finally 를 지난다.
                pass
            tls.close()

    def serve_inproc(self, sock, addr):
        """소켓쌍 한쪽 `sock` 의 요청을 TLS 판별(첫 바이트 엿보기·308) 없이 핸들러에 바로 넣는다.

        리슨 소켓을 새로 열지 않는다 — 사외 길 중계(`relay_client`)가 중계로 받은 요청
        하나를 소켓쌍으로 이어 이 서버의 `Handler` 에 넣는 길이다. `addr` 는 `RelayAddr`
        여야 한다(핸들러가 `client_address` 로 중계 요청임을 안다). 새 데몬 스레드에서 돌고
        그 스레드를 돌려준다. 끝나면 `sock` 을 닫는다. 유닉스 소켓이라 `TCP_NODELAY` 는 안 건다."""
        if not isinstance(addr, RelayAddr):
            raise TypeError(f"addr 는 RelayAddr 여야 한다: {type(addr).__name__}")

        def run():
            try:
                socketserver.BaseServer.finish_request(self, sock, addr)
            except ConnectionError:
                # 받는 쪽(사외 길 브라우저 — 중계가 떠남을 알면 소켓쌍을 닫는다)이 먼저 끊었다. TLS 길(`finish_request`)과
                # 같이 traceback 을 journal 에 남기지 않는다(이슈 #20014). 핸들러 자신의 버그는 아래로 간다.
                pass
            except Exception:       # socketserver.process_request_thread 와 같은 처리
                self.handle_error(sock, addr)
            finally:
                self.shutdown_request(sock)

        t = threading.Thread(target=run, name="relay-inproc", daemon=True)
        t.start()
        return t

    def _redirect(self, sock):
        """평문 요청 하나에 308(또는 400)로 답한다. 핸들러는 돌지 않는다."""
        try:
            rf = sock.makefile("rb")
            line = rf.readline(_MAXLINE + 1)
            req = line.rstrip(b"\r\n")
            parts = req.split(b" ")
            code, target = 400, b""
            # origin-form(`/…`)만 받는다 — absolute-form·`*`·제어 문자는 400.
            if (len(line) <= _MAXLINE and len(parts) == 3 and not _has_ctl(req)
                    and parts[1].startswith(b"/") and parts[2].startswith(b"HTTP/")):
                code, target = 308, parts[1]
            clen = 0
            for _ in range(_MAXHEADERS):
                h = rf.readline(_MAXLINE + 1)
                if h in (b"\r\n", b"\n", b""):
                    break
                name, _, value = h.partition(b":")
                if name.strip().lower() == b"content-length":
                    try:
                        clen = int(value.strip())
                    except ValueError:
                        clen = 0
            # 안 읽고 닫으면 커널이 RST 를 보내 클라이언트가 308 을 못 볼 수 있다.
            if 0 < clen <= _DRAIN_MAX:
                rf.read(clen)
            if code == 308:
                head = (b"HTTP/1.1 308 Permanent Redirect\r\nLocation: "
                        + self.https_origin + target + b"\r\n")
            else:
                head = b"HTTP/1.1 400 Bad Request\r\n"
            sock.sendall(head + b"Content-Length: 0\r\nConnection: close\r\n\r\n")
            if self.redirect_log is not None:
                method = parts[0].decode("latin-1") if code == 308 else "?"
                self.redirect_log(method, target.decode("latin-1"), code)
        except OSError:
            pass                    # 제한 시간·끊김 — 답할 상대가 없다
