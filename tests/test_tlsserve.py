"""tlsserve — 첫 바이트로 TLS/평문을 가르는 서버 부품(이슈 #732 spec 3.2·6절).

인증서는 `tls_pki` 픽스처(conftest)가 임시 디렉터리에 굽는다 — 키는 저장소에
들어가지 않는다."""
import http.server
import socket
import ssl
import threading
import time
import urllib.request

import pytest

import tlsserve


class Hello(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"hello"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class NoLength(http.server.BaseHTTPRequestHandler):
    """Content-Length 없이 답한다 — console.py 의 302 리다이렉트 다수가 이
    모양이다(이슈 #732 finding 2). 본문 끝은 연결을 닫아야 알 수 있다."""
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"no-length-body")

    def log_message(self, *a):
        pass


class NoDelayProbe(http.server.BaseHTTPRequestHandler):
    """서버 쪽 소켓의 TCP_NODELAY 값을 본문에 싣는다(이슈 #749 code-find [15])."""
    def do_GET(self):
        v = self.connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)
        body = b"1" if v else b"0"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def serve(tls_pki):
    made = []

    def _serve(tls=True, log=None):
        ctx = tlsserve.make_context(tls_pki["cert"], tls_pki["key"]) if tls else None
        srv = tlsserve.Server(("127.0.0.1", 0), Hello, ssl_ctx=ctx, log=log)
        srv.sniff_timeout = 2           # 운영 10초 — 테스트가 닫힐 때 기다리는 상한
        t = threading.Thread(target=srv.serve_forever,
                             kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        made.append((srv, t))
        return srv
    yield _serve
    for srv, t in made:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=5)


def _get_tls(tls_pki, port, path="/"):
    ctx = ssl.create_default_context(cafile=tls_pki["ca"])
    with urllib.request.urlopen(f"https://127.0.0.1:{port}{path}",
                                timeout=5, context=ctx) as r:
        return r.status, r.read()


def _raw(port, data):
    """평문 바이트를 보내고 서버가 닫을 때까지 받는다."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(data)
        out = b""
        while True:
            chunk = s.recv(4096)
            if not chunk:
                return out
            out += chunk


def test_plain_mode_is_the_old_server(serve):
    srv = serve(tls=False)
    with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/",
                                timeout=5) as r:
        assert (r.status, r.read()) == (200, b"hello")


def test_tls_request_is_served(serve, tls_pki):
    srv = serve()
    assert _get_tls(tls_pki, srv.server_address[1], "/x") == (200, b"hello")


def test_tls_responses_are_not_held_by_nagle(tls_pki):
    """TLS 로 감싼 응답이 Nagle 과 지연 ACK 에 걸려 요청마다 첫 바이트가 약 40ms
    멈췄다(#732 뒤, 이슈 #749 — 미리보기 엔진의 새 연결 113건이 3초 창을 넘겼다).
    서버 쪽 소켓에 TCP_NODELAY 가 서 있어야 한다."""
    ctx = tlsserve.make_context(tls_pki["cert"], tls_pki["key"])
    srv = tlsserve.Server(("127.0.0.1", 0), NoDelayProbe, ssl_ctx=ctx)
    srv.sniff_timeout = 2
    t = threading.Thread(target=srv.serve_forever,
                         kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    try:
        assert _get_tls(tls_pki, srv.server_address[1]) == (200, b"1")
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=5)


def test_plain_get_is_308_to_the_bind_origin_not_the_host_header(serve):
    got = []
    srv = serve(log=lambda m, p, c: got.append((m, p, c)))
    port = srv.server_address[1]
    resp = _raw(port, b"GET /issues/732?arg=hub HTTP/1.1\r\n"
                      b"Host: evil.example:1\r\n\r\n")
    head = resp.split(b"\r\n\r\n")[0].decode()
    assert head.startswith("HTTP/1.1 308")
    assert f"Location: https://127.0.0.1:{port}/issues/732?arg=hub" in head
    assert "evil" not in head
    assert got == [("GET", "/issues/732?arg=hub", 308)]


def test_308_keeps_the_target_bytes_as_sent(serve):
    """미리보기 URL 은 `%2F` 와 `?w2xPath=` 가 살아야 같은 화면이 뜬다 — 풀거나
    다시 인코딩하지 않는다."""
    srv = serve()
    port = srv.server_address[1]
    target = b"/p/edge/abc/websquare/a%2Fb.html?w2xPath=%2Fui%2Fx.xml&n=1"
    resp = _raw(port, b"GET " + target + b" HTTP/1.1\r\n\r\n")
    assert f"Location: https://127.0.0.1:{port}".encode() + target in resp


def test_malformed_plain_requests_are_400_and_not_logged_raw(serve):
    got = []
    srv = serve(log=lambda m, p, c: got.append((m, p, c)))
    port = srv.server_address[1]
    for bad in (b"GET http://x/ HTTP/1.1\r\nHost: x\r\n\r\n",   # absolute-form
                b"OPTIONS * HTTP/1.1\r\n\r\n",
                b"GET /a\x1bb HTTP/1.1\r\n\r\n"):                # 제어 문자
        assert _raw(port, bad).startswith(b"HTTP/1.1 400"), bad
    assert got == [("?", "", 400)] * 3


def test_plain_post_is_308_after_draining_the_body(serve):
    srv = serve()
    resp = _raw(srv.server_address[1],
                b"POST /op HTTP/1.1\r\nContent-Length: 5000\r\n\r\n" + b"x" * 5000)
    assert resp.startswith(b"HTTP/1.1 308")


def test_plain_post_drains_a_body_bigger_than_the_readahead_buffer(tls_pki):
    """5000 바이트는 `BufferedReader` 의 8KiB read-ahead 안에 다 들어와 드레인을
    지워도 위 테스트가 초록이었다(이슈 #732 리뷰 1라운드 finding 1, 변이로 확인).
    read-ahead 보다 큰 본문을 보내 커널 소켓 버퍼에 진짜로 남는 나머지가 있는지
    를 잰다(spec §3.2-4) — `_redirect` 를 직접 불러 소켓 페어의 반대쪽에 아무것도
    안 남는지 본다. 남으면 닫을 때 커널이 RST 를 보내 클라이언트가 308 을 놓친다."""
    srv = tlsserve.Server(("127.0.0.1", 0), Hello,
                          ssl_ctx=tlsserve.make_context(tls_pki["cert"], tls_pki["key"]))
    try:
        a, b = socket.socketpair()
        try:
            a.sendall(b"POST /op HTTP/1.1\r\nContent-Length: 60000\r\n\r\n" + b"x" * 60000)
            srv._redirect(b)
            assert a.recv(4096).startswith(b"HTTP/1.1 308")
            b.setblocking(False)
            with pytest.raises(BlockingIOError):
                b.recv(1)            # 다 읽었으면 커널에 더 받을 것이 없다
        finally:
            a.close()
            b.close()
    finally:
        srv.server_close()


def test_idle_connection_does_not_block_others(serve, tls_pki):
    """accept 루프에서 핸드셰이크하면 아무것도 안 보내는 연결 하나가 서버 전체를
    막는다 — 판별이 요청 스레드에 있다는 것을 잰다."""
    srv = serve()
    port = srv.server_address[1]
    idle = socket.create_connection(("127.0.0.1", port), timeout=5)
    try:
        t0 = time.monotonic()
        assert _get_tls(tls_pki, port)[0] == 200
        assert time.monotonic() - t0 < 1.5
    finally:
        idle.close()


def test_half_sent_plain_request_does_not_block_others(serve, tls_pki):
    """요청 줄을 반만 보내고 멈춘 평문 연결도 자기 스레드만 붙잡는다."""
    srv = serve()
    port = srv.server_address[1]
    slow = socket.create_connection(("127.0.0.1", port), timeout=5)
    try:
        slow.sendall(b"GET /issues HT")
        t0 = time.monotonic()
        assert _get_tls(tls_pki, port)[0] == 200
        assert time.monotonic() - t0 < 1.5
    finally:
        slow.close()


def test_garbage_after_0x16_leaves_the_server_alive(serve, tls_pki, capsys):
    srv = serve()
    port = srv.server_address[1]
    try:
        _raw(port, b"\x16garbage-not-tls" * 10)
    except ConnectionResetError:
        pass                        # 끊는 것이 정상 — 재는 것은 서버가 사는지다
    assert _get_tls(tls_pki, port)[0] == 200
    assert "핸드셰이크 실패" in capsys.readouterr().err


def test_untrusting_client_fails_and_the_server_lives(serve, tls_pki):
    srv = serve()
    port = srv.server_address[1]
    with pytest.raises(OSError):    # urllib.error.URLError(SSLCertVerificationError)
        urllib.request.urlopen(f"https://127.0.0.1:{port}/", timeout=5,
                               context=ssl.create_default_context())
    assert _get_tls(tls_pki, port)[0] == 200


def test_alpn_is_http11_and_tls_at_least_12(serve, tls_pki):
    srv = serve()
    ctx = ssl.create_default_context(cafile=tls_pki["ca"])
    ctx.set_alpn_protocols(["h2", "http/1.1"])      # Chrome 처럼 h2 를 먼저 낸다
    with socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=5) as raw:
        with ctx.wrap_socket(raw, server_hostname="127.0.0.1") as s:
            assert s.selected_alpn_protocol() == "http/1.1"
            assert s.version() in ("TLSv1.2", "TLSv1.3")


def test_load_context_or_exit_refuses_missing_or_mismatched(tls_pki, tmp_path):
    with pytest.raises(SystemExit) as e:
        tlsserve.load_context_or_exit(str(tmp_path / "none.crt"),
                                      str(tmp_path / "none.key"), "console")
    assert "console" in str(e.value) and "docs/deploy.md" in str(e.value)
    with pytest.raises(SystemExit):
        tlsserve.load_context_or_exit(tls_pki["cert"], tls_pki["other_key"], "console")
    ctx = tlsserve.load_context_or_exit(tls_pki["cert"], tls_pki["key"], "console")
    assert ctx.minimum_version == ssl.TLSVersion.TLSv1_2


def test_tls_connection_closed_without_a_request_leaves_no_traceback(serve, tls_pki, capsys):
    """브라우저는 예비 연결을 맺고 요청 없이 닫는다. TLS 에선 그게 읽기·세션 티켓
    쓰기의 BrokenPipe·ConnectionReset 으로 올라와 연결마다 traceback 이 journal 에
    쌓였다(2026-09-23 실측 20/20). 평문이면 빈 읽기로 조용히 끝날 일이다."""
    srv = serve()
    port = srv.server_address[1]
    ctx = ssl.create_default_context(cafile=tls_pki["ca"])
    for _ in range(5):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            with ctx.wrap_socket(raw, server_hostname="127.0.0.1"):
                pass
    assert _get_tls(tls_pki, port)[0] == 200
    srv.shutdown()
    srv.server_close()              # 요청 스레드가 다 끝나야 stderr 를 잴 수 있다
    assert "Exception occurred" not in capsys.readouterr().err


def test_tls_close_sends_close_notify_so_a_strict_client_sees_a_clean_eof(tls_pki):
    """Content-Length 없는 응답(console.py 의 302 다수가 이 모양이다)은
    클라이언트가 연결이 닫혀야 본문 끝을 안다. `SSLSocket.shutdown()` 은
    상속받은 raw 소켓 shutdown이라 TLS 레코드가 아니라 TCP half-close 뿐이라
    close_notify 가 안 나갔다(이슈 #732 리뷰 1라운드 finding 2, 2026-09-23
    실측: curl 8.14.1/OpenSSL 3.5.3 이 close_notify 없는 응답에서 rc 56
    ("unexpected eof while reading")으로 끝났다). `suppress_ragged_eofs=False`
    엄격 클라이언트로 재면 close_notify
    없는 닫힘이 `ssl.SSLEOFError` 로 드러난다 — 이 그물은 그게 안 나는지 잰다."""
    ctx_srv = tlsserve.make_context(tls_pki["cert"], tls_pki["key"])
    srv = tlsserve.Server(("127.0.0.1", 0), NoLength, ssl_ctx=ctx_srv)
    t = threading.Thread(target=srv.serve_forever,
                         kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    try:
        port = srv.server_address[1]
        ctx = ssl.create_default_context(cafile=tls_pki["ca"])
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            with ctx.wrap_socket(raw, server_hostname="127.0.0.1",
                                 suppress_ragged_eofs=False) as tls:
                tls.sendall(b"GET / HTTP/1.0\r\n\r\n")
                out = b""
                while True:
                    chunk = tls.recv(4096)
                    if not chunk:
                        break
                    out += chunk
                assert b"no-length-body" in out
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=5)


def test_idle_plaintext_connection_is_closed_within_the_sniff_timeout(serve):
    """spec 3.2-3 의 첫 번째 제한 시간(`request.settimeout(self.sniff_timeout)`,
    첫 바이트 엿보기) — 이게 빠지면 아무것도 안 보내는 연결의 `recv`가 무한정
    블록해 **그 연결 자신**이 영영 안 닫힌다. `test_idle_connection_does_not_
    block_others`는 *다른* 연결이 안 막히는지만 보므로 이 결함을 못 잡는다(리뷰
    M-3). 여기서는 idle 연결 자신이 sniff_timeout 안에 닫히는지(빈 바이트=EOF)를
    잰다."""
    srv = serve()
    srv.sniff_timeout = 0.3         # 운영 10초 — 테스트는 짧게
    port = srv.server_address[1]
    idle = socket.create_connection(("127.0.0.1", port), timeout=5)
    try:
        t0 = time.monotonic()
        assert idle.recv(1) == b""      # 서버가 제한 시간 안에 닫았다 → EOF
        assert time.monotonic() - t0 < 2.0
    finally:
        idle.close()


def test_stalled_tls_handshake_times_out_without_a_traceback(serve, tls_pki, capsys):
    """spec 3.2-3 의 두 번째 제한 시간 — 첫 바이트가 `0x16`(TLS 레코드)이면 같은
    `sniff_timeout` 아래서 `wrap_socket` 한다. 핸드셰이크가 그 뒤로 이어지지
    않고 멈추면 `TimeoutError`(`OSError` 하위)로 죽어야 하고, 그 예외는
    `except OSError` 가 조용히 삼켜 stderr 에 한 줄(`핸드셰이크 실패`)만 남아야
    한다. `except OSError` 가 `except ssl.SSLError` 로 좁아지면(리뷰 M-3)
    `TimeoutError`는 `ssl.SSLError`가 아니라서 안 잡히고, `socketserver`의 기본
    `handle_error`가 traceback 을 stderr 에 찍는다 — `test_garbage_after_0x16_
    leaves_the_server_alive`는 **즉시** 쓰레기 바이트를 보내 `ssl.SSLError`로
    죽으므로(연결이 살아 있다) 그 좁힘을 못 잡는다."""
    srv = serve()
    srv.sniff_timeout = 0.3
    port = srv.server_address[1]
    stalled = socket.create_connection(("127.0.0.1", port), timeout=5)
    try:
        stalled.sendall(b"\x16")        # TLS 레코드 시작 바이트만 — 핸드셰이크는 안 잇는다
        t0 = time.monotonic()
        assert stalled.recv(1) == b""   # 서버가 제한 시간 안에 닫았다(핸드셰이크 시간 초과)
        assert time.monotonic() - t0 < 2.0
    finally:
        stalled.close()
    assert _get_tls(tls_pki, port)[0] == 200   # 서버는 살아 있다
    err = capsys.readouterr().err
    assert "핸드셰이크 실패" in err, err
    assert "Traceback" not in err and "Exception occurred" not in err, err


def test_slow_request_after_a_completed_handshake_is_not_capped_by_sniff_timeout(serve, tls_pki):
    """spec 3.2-3 의 세 번째 제한 시간 장치(`tls.settimeout(None)`, tlsserve.py:116)
    — 핸드셰이크가 **성공**하면 제한 시간을 `None`(무제한)으로 되돌린다.
    `sniff_timeout` 은 "핸드셰이크까지"만 재는 값이지 그 뒤 요청 읽기·쓰기의
    상한이 아니다 — 느린 클라이언트·긴 응답·스트림이 전부 이걸로 산다(핸들러
    자신의 `timeout` 이 `None` 이면 `StreamRequestHandler.setup` 도 다시 안 건다).
    핸드셰이크만 마치고 `sniff_timeout` 의 3배를 잔 **뒤에** 요청을 보내도 200 을
    받아야 한다 — 이 줄이 빠지면 소켓이 `sniff_timeout` 에 그대로 묶여 있어
    서버가 요청을 읽다가 먼저 시간 초과로 닫는다(controller ruling, 리뷰 M-3)."""
    srv = serve()
    srv.sniff_timeout = 0.3
    port = srv.server_address[1]
    ctx = ssl.create_default_context(cafile=tls_pki["ca"])   # 신뢰 CA — 핸드셰이크는 끝까지 성공한다
    with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
        with ctx.wrap_socket(raw, server_hostname="127.0.0.1") as tls:
            time.sleep(srv.sniff_timeout * 3)   # 제한 시간을 한참 넘겨 기다린 뒤에야 보낸다
            tls.sendall(b"GET / HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
            resp = b""
            while True:
                chunk = tls.recv(4096)
                if not chunk:
                    break
                resp += chunk
    assert b"200" in resp.split(b"\r\n", 1)[0], resp
    assert b"hello" in resp, resp


def test_cert_problem_names_each_failure_and_passes_a_good_pair(tls_pki, tmp_path):
    """배포 게이트(bin/deploy-console)가 재는 셋 — 읽히나·짝이 맞나·충분히 남았나."""
    now = time.time()
    assert tlsserve.cert_problem(tls_pki["cert"], tls_pki["key"], now, 86400) is None
    assert "못 싣는다" in tlsserve.cert_problem(
        str(tmp_path / "x.crt"), str(tmp_path / "x.key"), now, 86400)
    assert "못 싣는다" in tlsserve.cert_problem(
        tls_pki["cert"], tls_pki["other_key"], now, 86400)
    # 픽스처 leaf 는 이틀짜리 — 닷새를 요구하면 만료 쪽으로 걸린다
    assert "만료" in tlsserve.cert_problem(tls_pki["cert"], tls_pki["key"], now, 5 * 86400)


def test_cert_not_after_reads_the_openssl_enddate(tls_pki):
    """판 C Task 1 이 collectors 에서 옮겼다(`tlsserve → collectors` 간선 삭제)."""
    got = tlsserve.cert_not_after(tls_pki["cert"])     # 픽스처 leaf 는 이틀짜리
    assert got is not None and 86400 < got - time.time() <= 2 * 86400 + 60
    assert tlsserve.cert_not_after("/nonexistent/none.crt") is None


# ---- 프로세스 안 넣기 `serve_inproc`(이슈 #2294 판 F 작업 3) ----

class InprocProbe(http.server.BaseHTTPRequestHandler):
    """GET 은 고정 본문, POST 는 본문 되울림, /stream 은 Content-Length 없이 세 조각 쓰고 닫기."""
    seen = []

    def do_GET(self):
        InprocProbe.seen.append(self.client_address)
        if self.path == "/stream":
            self.send_response(200)
            self.end_headers()
            for piece in (b"aa", b"bb", b"cc"):
                self.wfile.write(piece)
                self.wfile.flush()
            self.close_connection = True
            return
        body = b"fixed-body"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def inproc_srv(tls_pki):
    made = []

    def _make(tls=True):
        ctx = tlsserve.make_context(tls_pki["cert"], tls_pki["key"]) if tls else None
        srv = tlsserve.Server(("127.0.0.1", 0), InprocProbe, ssl_ctx=ctx)
        srv.sniff_timeout = 2
        t = threading.Thread(target=srv.serve_forever,
                             kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        made.append((srv, t))
        return srv
    InprocProbe.seen.clear()
    yield _make
    for srv, t in made:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=5)


def _inproc(srv, request, prefix="/watchdog/c/a"):
    """소켓쌍으로 요청 한 번을 넣고 응답 전체(바이트)를 EOF 까지 읽는다."""
    a, b = socket.socketpair()
    b.settimeout(5)
    th = srv.serve_inproc(b, tlsserve.RelayAddr(7, prefix))
    a.settimeout(5)
    a.sendall(request)
    chunks = []
    while True:
        c = a.recv(4096)
        if not c:
            break
        chunks.append(c)
    a.close()
    th.join(timeout=5)
    return b"".join(chunks)


def _body(resp):
    return resp.split(b"\r\n\r\n", 1)[1]


def test_inproc_get_post_stream_same_as_tls(inproc_srv, tls_pki):
    srv = inproc_srv(tls=True)
    port = srv.server_address[1]
    ctx = ssl.create_default_context(cafile=tls_pki["ca"])
    # GET
    st, tls_get = _get_tls(tls_pki, port, "/")
    ip = _inproc(srv, b"GET / HTTP/1.0\r\n\r\n")
    assert ip.startswith(b"HTTP/1.0 200") and _body(ip) == tls_get == b"fixed-body"
    # POST 되울림
    req = urllib.request.Request(f"https://127.0.0.1:{port}/", data=b"payload-123", method="POST")
    with urllib.request.urlopen(req, timeout=5, context=ctx) as r:
        tls_post = r.read()
    ip = _inproc(srv, b"POST / HTTP/1.0\r\nContent-Length: 11\r\n\r\npayload-123")
    assert _body(ip) == tls_post == b"payload-123"
    # Content-Length 없는 스트림
    _, tls_stream = _get_tls(tls_pki, port, "/stream")
    ip = _inproc(srv, b"GET /stream HTTP/1.0\r\n\r\n")
    assert _body(ip) == tls_stream == b"aabbcc"


def test_inproc_skips_tls_sniff_and_308(inproc_srv):
    srv = inproc_srv(tls=True)          # ssl_ctx 가 있는 서버
    ip = _inproc(srv, b"GET / HTTP/1.0\r\n\r\n")
    assert ip.startswith(b"HTTP/1.0 200") and b"308" not in ip.split(b"\r\n", 1)[0]
    assert _body(ip) == b"fixed-body"


def test_inproc_handler_sees_relay_addr(inproc_srv):
    srv = inproc_srv(tls=True)
    _inproc(srv, b"GET / HTTP/1.0\r\n\r\n", prefix="/watchdog/c/a")
    (addr,) = InprocProbe.seen
    assert isinstance(addr, tlsserve.RelayAddr)
    assert addr.prefix == "/watchdog/c/a"
    assert addr[0] == "relay" and addr.stream == 7 and addr == ("relay", 7)


def test_inproc_rejects_plain_tuple(inproc_srv):
    srv = inproc_srv(tls=False)
    a, b = socket.socketpair()
    try:
        with pytest.raises(TypeError):
            srv.serve_inproc(a, ("127.0.0.1", 1))
        with pytest.raises(TypeError):
            srv.serve_inproc(a, ("relay", 7))
    finally:
        a.close()
        b.close()


def test_inproc_closes_the_socket_after_the_request(inproc_srv):
    srv = inproc_srv(tls=False)
    a, b = socket.socketpair()
    th = srv.serve_inproc(b, tlsserve.RelayAddr(1, "/p"))
    a.sendall(b"GET / HTTP/1.0\r\n\r\n")
    a.settimeout(5)
    while a.recv(4096):
        pass
    th.join(timeout=5)
    assert b.fileno() == -1             # shutdown_request 가 닫았다
    a.close()


class GoneProbe(http.server.BaseHTTPRequestHandler):
    """`/gone` 은 받는 쪽이 떠난 쓰기(BrokenPipe·ConnectionReset), `/bug` 는 핸들러 자신의 결함을 흉내 낸다."""

    def do_GET(self):
        if self.path == "/gone":
            raise BrokenPipeError(32, "Broken pipe")
        if self.path == "/reset":
            raise ConnectionResetError(104, "Connection reset by peer")
        raise ValueError("핸들러 결함")

    def log_message(self, *a):
        pass


@pytest.mark.parametrize("path,traced", [("/gone", False), ("/reset", False), ("/bug", True)])
def test_inproc_client_gone_leaves_no_traceback(capsys, path, traced):
    """이슈 #20014 — 사외 길 요청 중 받는 쪽이 끊으면(BrokenPipe·ConnectionReset) journal 에 traceback 을 남기지 않는다.
    핸들러 자신의 결함(그 밖의 예외)은 지금처럼 `handle_error` 의 traceback 으로 남는다."""
    srv = tlsserve.Server(("127.0.0.1", 0), GoneProbe, ssl_ctx=None)
    try:
        a, b = socket.socketpair()
        th = srv.serve_inproc(b, tlsserve.RelayAddr(3, "/p"))
        a.sendall(f"GET {path} HTTP/1.0\r\n\r\n".encode())
        th.join(timeout=5)
        a.close()
    finally:
        srv.server_close()
    err = capsys.readouterr().err
    assert ("Traceback" in err) is traced, err
