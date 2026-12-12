"""사외 길 중계 규약 `relayproto.py`(이슈 #2294 판 F 작업 1) — 프레임·서명·머리 거름·흐름 조절.

서명 골든은 구현 값을 박지 않고, 시험 안에서 설계 3.4 식을 `hmac`·`hashlib`·`base64` 로 직접 풀어 견준다.
"""
import base64
import hashlib
import hmac
import json
import os
import pathlib
import re
import socket
import struct
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import relayproto  # noqa: E402


def _pair():
    a, b = socket.socketpair()
    a.settimeout(5)
    b.settimeout(5)
    return a, b


def _raw_header(b0, b1, ext=b""):
    return bytes([b0, b1]) + ext


# ── 웹소켓 층 ──────────────────────────────────────────────

def test_rfc6455_accept_example():
    assert relayproto.ws_accept("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="


def test_ws_key_and_nonce_shapes():
    k = relayproto.ws_key()
    assert len(base64.b64decode(k)) == 16
    assert k != relayproto.ws_key()
    n = relayproto.nonce_hex(16)
    assert re.fullmatch(r"[0-9a-f]{32}", n)
    assert relayproto.nonce_hex(8) != relayproto.nonce_hex(8)
    assert len(relayproto.nonce_hex(8)) == 16


def test_masked_roundtrip_and_server_rejects_unmasked():
    a, b = _pair()
    wa = a.makefile("wb", buffering=0)
    rb = b.makefile("rb")
    relayproto.write_frame(wa, 0x2, b"hello", mask=True)
    assert relayproto.read_frame(rb, expect_masked=True) == (0x2, b"hello")
    # 서버가 가림 없는 클라이언트 프레임을 받으면 1002
    relayproto.write_frame(wa, 0x2, b"x", mask=False)
    with pytest.raises(relayproto.ProtocolError) as e:
        relayproto.read_frame(rb, expect_masked=True)
    assert e.value.code == 1002


def test_client_rejects_masked_server_frame():
    a, b = _pair()
    relayproto.write_frame(a.makefile("wb", buffering=0), 0x2, b"x", mask=True)
    with pytest.raises(relayproto.ProtocolError) as e:
        relayproto.read_frame(b.makefile("rb"), expect_masked=False)
    assert e.value.code == 1002


@pytest.mark.parametrize("size", [0, 1, 125, 126, 127, 65535, 65536, 65541])
def test_frame_length_encodings_roundtrip(size):
    """7비트·16비트·64비트 길이 꼴 경계를 가림 있음·없음 양쪽으로 왕복한다."""
    data = bytes(i % 251 for i in range(size))
    for masked in (True, False):
        a, b = _pair()
        out = []
        t = threading.Thread(target=lambda: out.append(relayproto.read_frame(
            b.makefile("rb"), expect_masked=masked, max_len=70000)))
        t.start()
        relayproto.write_frame(a.makefile("wb", buffering=0), 0x2, data, mask=masked)
        t.join(5)
        assert out == [(0x2, data)]


def test_oversize_frame_is_1009():
    """길이 머리만 65542(= MAX_PAYLOAD + 6) 로 보낸다 — 내용을 읽기 전에 1009."""
    a, b = _pair()
    a.sendall(_raw_header(0x82, 127, struct.pack(">Q", relayproto.MAX_PAYLOAD + 6)))
    with pytest.raises(relayproto.ProtocolError) as e:
        relayproto.read_frame(b.makefile("rb"), expect_masked=False)
    assert e.value.code == 1009


def test_exactly_max_len_is_accepted_and_max_len_is_tunable():
    a, b = _pair()
    data = b"z" * (relayproto.MAX_PAYLOAD + 5)
    t = threading.Thread(target=lambda: relayproto.write_frame(a.makefile("wb", buffering=0), 0x2, data, mask=False))
    t.start()
    assert relayproto.read_frame(b.makefile("rb"), expect_masked=False) == (0x2, data)
    t.join(5)
    a.sendall(_raw_header(0x82, 11) + b"x" * 11)
    with pytest.raises(relayproto.ProtocolError) as e:
        relayproto.read_frame(b.makefile("rb"), expect_masked=False, max_len=10)
    assert e.value.code == 1009


def test_fragment_is_1002():
    """FIN=0 프레임(첫 조각)과 opcode 0(잇는 조각) 은 둘 다 1002."""
    a, b = _pair()
    a.sendall(_raw_header(0x02, 1) + b"x")  # FIN=0, binary
    with pytest.raises(relayproto.ProtocolError) as e:
        relayproto.read_frame(b.makefile("rb"), expect_masked=False)
    assert e.value.code == 1002
    a2, b2 = _pair()
    a2.sendall(_raw_header(0x80, 1) + b"x")  # FIN=1, continuation
    with pytest.raises(relayproto.ProtocolError) as e2:
        relayproto.read_frame(b2.makefile("rb"), expect_masked=False)
    assert e2.value.code == 1002


def test_reserved_bits_and_long_control_frame_are_1002():
    a, b = _pair()
    a.sendall(_raw_header(0xC2, 1) + b"x")  # RSV1
    with pytest.raises(relayproto.ProtocolError) as e:
        relayproto.read_frame(b.makefile("rb"), expect_masked=False)
    assert e.value.code == 1002
    a2, b2 = _pair()
    a2.sendall(_raw_header(0x89, 126, struct.pack(">H", 200)))  # ping 길이 200
    with pytest.raises(relayproto.ProtocolError) as e2:
        relayproto.read_frame(b2.makefile("rb"), expect_masked=False)
    assert e2.value.code == 1002


def test_eof_is_closed_1006():
    a, b = _pair()
    a.close()
    with pytest.raises(relayproto.Closed) as e:
        relayproto.read_frame(b.makefile("rb"), expect_masked=False)
    assert e.value.code == 1006


# ── 중계 프레임 ────────────────────────────────────────────

def test_relay_frame_roundtrip():
    assert relayproto.decode(relayproto.encode(1, 7, b"{}")) == (1, 7, b"{}")
    assert relayproto.decode(relayproto.encode(relayproto.K_WINDOW, 0xFFFFFFFF)) == (8, 0xFFFFFFFF, b"")
    assert relayproto.encode(2, 1, b"ab") == b"\x02\x00\x00\x00\x01ab"
    with pytest.raises(ValueError):
        relayproto.encode(5, 1, b"x" * 65537)
    assert len(relayproto.encode(5, 1, b"x" * 65536)) == 65536 + 5
    with pytest.raises(ValueError):
        relayproto.encode(9, 1)
    with pytest.raises(ValueError):
        relayproto.encode(1, -1)


def test_kind_names_match_spec_table():
    got = [relayproto.REQ, relayproto.REQ_BODY, relayproto.REQ_END, relayproto.RESP_HEAD,
           relayproto.RESP_BODY, relayproto.RESP_END, relayproto.CANCEL, relayproto.K_WINDOW]
    assert got == [1, 2, 3, 4, 5, 6, 7, 8]
    assert set(relayproto.KINDS) == set(got)
    assert not hasattr(relayproto, "WINDOW_KIND")
    assert relayproto.WINDOW == 512 * 1024  # 이름 WINDOW 는 창 크기 상수다


def test_unknown_kind_rejected():
    with pytest.raises(relayproto.ProtocolError) as e:
        relayproto.decode(b"\x09\x00\x00\x00\x01")
    assert e.value.code == 1002
    with pytest.raises(relayproto.ProtocolError):
        relayproto.decode(b"\x01\x00\x00")  # 머리가 짧다
    with pytest.raises(relayproto.ProtocolError) as e2:
        relayproto.decode(b"\x05\x00\x00\x00\x01" + b"x" * 65537)
    assert e2.value.code == 1009


def test_constants():
    assert (relayproto.MAX_PAYLOAD, relayproto.ACK_EVERY, relayproto.MAX_STREAMS) == (65536, 262144, 32)
    assert (relayproto.PING_SEC, relayproto.DEAD_SEC, relayproto.RESP_HEAD_TIMEOUT) == (25, 60, 30)


# ── 채널 ───────────────────────────────────────────────────

def _channels():
    a, b = _pair()
    return relayproto.Channel(a, client=True), relayproto.Channel(b, client=False), a, b


def test_channel_roundtrip_both_directions():
    cli, srv, _, _ = _channels()
    t0 = time.monotonic()
    cli.send(relayproto.RESP_HEAD, 3, b'{"status":200}')
    assert srv.recv() == (4, 3, b'{"status":200}')
    srv.send(relayproto.REQ, 3, b"{}")
    assert cli.recv() == (1, 3, b"{}")
    assert srv.last_rx >= t0
    assert not cli.closed and not srv.closed


def test_channel_big_payload_roundtrip():
    cli, srv, _, _ = _channels()
    data = os.urandom(relayproto.MAX_PAYLOAD)
    t = threading.Thread(target=lambda: cli.send(relayproto.RESP_BODY, 9, data))
    t.start()
    assert srv.recv() == (5, 9, data)
    t.join(5)


def test_channel_send_is_thread_safe():
    cli, srv, _, _ = _channels()
    n_threads, per = 8, 40

    def worker(i):
        for j in range(per):
            cli.send(relayproto.RESP_BODY, i, bytes([i]) * 3000 + j.to_bytes(2, "big"))

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(n_threads)]
    for t in ts:
        t.start()
    seen = {i: 0 for i in range(n_threads)}
    for _ in range(n_threads * per):
        kind, stream, payload = srv.recv()
        assert kind == 5 and payload[:3000] == bytes([stream]) * 3000  # 프레임이 섞이지 않았다
        seen[stream] += 1
    for t in ts:
        t.join(5)
    assert set(seen.values()) == {per}


def test_channel_ping_gets_pong_and_pong_is_swallowed():
    cli, srv, a, b = _channels()
    a_r = a.makefile("rb")
    relayproto.write_frame(a.makefile("wb", buffering=0), relayproto.OP_PING, b"abc", mask=True)
    cli.send(relayproto.REQ_END, 5)  # 서버 recv 가 ping 을 처리한 뒤 이 프레임을 돌려준다
    assert srv.recv() == (3, 5, b"")
    # 서버가 되보낸 pong 을 클라이언트 쪽에서 날 프레임으로 직접 읽어 확인한다(가림 없음, 같은 내용)
    assert relayproto.read_frame(a_r, expect_masked=False) == (relayproto.OP_PONG, b"abc")
    # pong 을 받은 채널은 그것을 삼키고 다음 중계 프레임을 낸다
    srv._send_raw(relayproto.OP_PONG, b"")
    srv.send(relayproto.CANCEL, 1, b"{}")
    assert cli.recv() == (7, 1, b"{}")


def test_close_reason_truncation_keeps_utf8_valid():
    cli, srv, _, _ = _channels()
    srv.close(1001, "한" * 100)  # 300바이트 — 123바이트 경계가 글자 중간(123 = 41글자 딱 맞음이라 한 번 더 어긋나게)
    with pytest.raises(relayproto.Closed) as e:
        cli.recv()
    assert e.value.reason == "한" * 41
    cli2, srv2, _, _ = _channels()
    srv2.close(1001, "a" + "한" * 100)  # 1 + 3k <= 123 → 글자 중간에서 잘리는 경우
    with pytest.raises(relayproto.Closed) as e2:
        cli2.recv()
    assert e2.value.reason == "a" + "한" * 40
    assert "\ufffd" not in e2.value.reason


def test_channel_pong_updates_last_rx():
    cli, srv, _, _ = _channels()
    before = cli.last_rx
    time.sleep(0.01)
    srv._send_raw(relayproto.OP_PONG, b"")
    srv.send(relayproto.REQ_END, 2)
    assert cli.recv() == (3, 2, b"")
    assert cli.last_rx > before


def test_channel_close_handshake():
    cli, srv, _, _ = _channels()
    srv.close(1001, "going away")
    assert srv.closed
    with pytest.raises(relayproto.Closed) as e:
        cli.recv()
    assert (e.value.code, e.value.reason) == (1001, "going away")
    assert cli.closed
    # 답례 close 가 서버에 닿는다
    with pytest.raises(relayproto.Closed) as e2:
        srv.recv()
    assert e2.value.code == 1001
    with pytest.raises(relayproto.Closed):
        srv.send(relayproto.REQ_END, 1)
    srv.close()  # 되풀이 닫기는 조용하다


def test_channel_text_frame_closes_1003():
    cli, srv, a, _ = _channels()
    relayproto.write_frame(a.makefile("wb", buffering=0), relayproto.OP_TEXT, b"hi", mask=True)
    with pytest.raises(relayproto.Closed) as e:
        srv.recv()
    assert e.value.code == 1003
    with pytest.raises(relayproto.Closed) as e2:
        cli.recv()  # 상대가 보낸 close 프레임을 본다
    assert e2.value.code == 1003


def test_channel_oversize_message_closes_1009():
    cli, srv, a, _ = _channels()
    relayproto.write_frame(a.makefile("wb", buffering=0), relayproto.OP_BINARY,
                           b"\x05\x00\x00\x00\x01" + b"x" * (relayproto.MAX_PAYLOAD + 1), mask=True)
    with pytest.raises(relayproto.Closed) as e:
        srv.recv()
    assert e.value.code == 1009


def test_channel_server_rejects_unmasked_client_frame():
    cli, srv, a, _ = _channels()
    relayproto.write_frame(a.makefile("wb", buffering=0), relayproto.OP_BINARY, b"\x03\x00\x00\x00\x01", mask=False)
    with pytest.raises(relayproto.Closed) as e:
        srv.recv()
    assert e.value.code == 1002


def test_channel_unknown_kind_closes_1002():
    cli, srv, a, _ = _channels()
    relayproto.write_frame(a.makefile("wb", buffering=0), relayproto.OP_BINARY, b"\x09\x00\x00\x00\x01", mask=True)
    with pytest.raises(relayproto.Closed) as e:
        srv.recv()
    assert e.value.code == 1002


def test_channel_peer_vanish_is_closed_1006():
    cli, srv, a, _ = _channels()
    a.shutdown(socket.SHUT_RDWR)  # Channel 의 makefile 이 fd 를 쥐므로 close() 가 아니라 shutdown
    with pytest.raises(relayproto.Closed) as e:
        srv.recv()
    assert e.value.code == 1006
    assert srv.closed


# ── 서명 ───────────────────────────────────────────────────

F = dict(conn_id="0123456789abcdef", stream=3, method="GET", target="/issues/12",
         user_id=7, login="alice", prefix="/watchdog/c/alice", body="none",
         headers=[["Accept", "text/html"]])
TH = "ab" * 32
SN, CN = "0" * 32, "f" * 32


def _spec_sig():
    """설계 3.4 의 식을 구현과 따로 풀어 만든 기대값 — 구현에서 가져온 것이 없다."""
    k = hmac.new(TH.encode("ascii"),
                 ("wd-relay-v1|" + F["conn_id"] + "|" + SN + "|" + CN).encode("ascii"), hashlib.sha256).digest()
    hj = json.dumps(F["headers"], separators=(",", ":"), ensure_ascii=False)
    canonical = "\n".join(["wd-relay-v1", F["conn_id"], str(F["stream"]), F["method"], F["target"],
                           str(F["user_id"]), F["login"], F["prefix"], F["body"],
                           hashlib.sha256(hj.encode("utf-8")).hexdigest()])
    return base64.urlsafe_b64encode(hmac.new(k, canonical.encode("utf-8"), hashlib.sha256).digest()).rstrip(b"=").decode()


def test_sign_matches_spec_definition():
    k = relayproto.conn_key(TH, F["conn_id"], SN, CN)
    got = relayproto.sign(k, **F)
    assert got == _spec_sig()
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", got)  # sha256 32바이트 base64url 패딩 없음


def test_sign_headers_json_is_unicode_verbatim():
    """`ensure_ascii=False` — 한글 머리 값이 이스케이프 없이 해시에 든다."""
    k = relayproto.conn_key(TH, F["conn_id"], SN, CN)
    f = {**F, "headers": [["X-Name", "한글"]]}
    hj = '[["X-Name","한글"]]'
    canonical = "\n".join(["wd-relay-v1", f["conn_id"], "3", "GET", "/issues/12", "7", "alice", f["prefix"], "none",
                           hashlib.sha256(hj.encode("utf-8")).hexdigest()])
    want = base64.urlsafe_b64encode(hmac.new(k, canonical.encode("utf-8"), hashlib.sha256).digest()).rstrip(b"=").decode()
    assert relayproto.sign(k, **f) == want


@pytest.mark.parametrize("field,bad", [("conn_id", "0123456789abcdee"), ("stream", 4), ("method", "POST"),
    ("target", "/issues/13"), ("user_id", 8), ("login", "alicf"), ("prefix", "/watchdog/c/alicf"),
    ("body", "length:0"), ("headers", [["Accept", "text/htmm"]])])
def test_verify_rejects_one_changed_field(field, bad):
    k = relayproto.conn_key(TH, "0123456789abcdef", SN, CN)
    sig = relayproto.sign(k, **F)
    assert relayproto.verify(k, sig, **F)
    assert not relayproto.verify(k, sig, **{**F, field: bad})


def test_verify_rejects_garbage_sig():
    k = relayproto.conn_key(TH, "0123456789abcdef", SN, CN)
    for bad in ("", "x", None, 5, relayproto.sign(k, **F)[:-1] + "A"):
        if bad == relayproto.sign(k, **F):
            continue
        assert not relayproto.verify(k, bad, **F)


def test_verify_never_raises_on_malformed_wire_input():
    k = relayproto.conn_key(TH, "0123456789abcdef", SN, CN)
    sig = relayproto.sign(k, **F)
    assert relayproto.verify(k, "한글서명", **F) is False            # 비ASCII sig
    assert relayproto.verify(k, sig + "é", **F) is False
    assert relayproto.verify(k, b"bytes", **F) is False
    short = {x: v for x, v in F.items() if x != "login"}             # 빠진 칸
    assert relayproto.verify(k, sig, **short) is False
    assert relayproto.verify(k, sig, **{**F, "extra": 1}) is False   # 모르는 칸
    assert relayproto.verify(k, sig, **{**F, "stream": "3"}) is False  # 글 "3" 은 str(3) 과 같은 서명이지만 형이 틀려 거절
    assert relayproto.verify(k, sig, **{**F, "user_id": "7"}) is False
    assert relayproto.verify(k, sig, **{**F, "stream": True}) is False
    assert relayproto.verify(k, sig, **{**F, "headers": (("Accept", "text/html"),)}) is False
    assert relayproto.verify(k, sig, **{**F, "stream": None}) is False
    assert relayproto.verify(k, sig, **{**F, "login": None}) is False  # join 이 TypeError
    assert relayproto.verify(k, sig, **{**F, "method": 5}) is False
    assert relayproto.verify(k, sig, **{**F, "headers": [object()]}) is False  # 직렬화 불가
    assert relayproto.verify(None, sig, **F) is False                 # 열쇠가 틀린 형


def test_other_connection_key_rejects():
    k = relayproto.conn_key(TH, "0123456789abcdef", SN, CN)
    sig = relayproto.sign(k, **F)
    # console_nonce 만, server_nonce 만, conn_id 만, 토큰 해시만 다른 열쇠는 모두 거절
    for other in (relayproto.conn_key(TH, "0123456789abcdef", SN, "e" * 32),
                  relayproto.conn_key(TH, "0123456789abcdef", "1" * 32, CN),
                  relayproto.conn_key(TH, "0123456789abcdee", SN, CN),
                  relayproto.conn_key("cd" * 32, "0123456789abcdef", SN, CN)):
        assert other != k
        assert not relayproto.verify(other, sig, **F)


def test_conn_key_matches_spec_formula():
    want = hmac.new(TH.encode("ascii"), b"wd-relay-v1|c1|s1|n1", hashlib.sha256).digest()
    assert relayproto.conn_key(TH, "c1", "s1", "n1") == want


def test_token_hash_equals_server_conntoken():
    """콘솔이 평문 토큰에서 계산하는 값과 서버가 토큰 행에 두는 값이 같아야 서명 열쇠가 맞는다."""
    from server import conntoken
    for tok in ("wdc_" + "A" * 43, "wdc_abc-_xyz", "wdc_한글"):
        assert relayproto.token_hash(tok) == conntoken.token_hash(tok)
        assert relayproto.token_hash(tok) == hashlib.sha256(tok.encode("utf-8")).hexdigest()


# ── 머리 거름·요청줄 ───────────────────────────────────────

def test_request_headers_drop_credentials_and_hop():
    got = relayproto.request_headers([("Cookie", "wd_session=x"), ("Authorization", "Bearer y"),
        ("Proxy-Authorization", "z"), ("Forwarded", "for=1"), ("X-Forwarded-For", "1"), ("X-Real-IP", "1"),
        ("Host", "esqdev"), ("Connection", "keep-alive, X-Foo"), ("X-Foo", "hop"), ("Keep-Alive", "1"),
        ("TE", "trailers"), ("Upgrade", "h2c"), ("Transfer-Encoding", "chunked"),
        ("X-Watchdog-Relay-Prefix", "/evil"), ("X-Watchdog-Token", "t"), ("Content-Length", "3"),
        ("Accept", "text/html")])
    assert got == [["X-Watchdog-Token", "t"], ["Content-Length", "3"], ["Accept", "text/html"]]


def test_request_headers_drops_real_ip_header_by_name():
    """출처 주소 머리는 이름 단 상수(`DROP_SOURCE_ADDR_HEADER`)로 지우는 목록에 든다 — 대소문자 없이 지운다."""
    assert relayproto.request_headers([("X-Real-IP", "1.2.3.4"), ("x-real-ip", "5"), ("Accept", "a")]) == [["Accept", "a"]]
    assert relayproto.DROP_SOURCE_ADDR_HEADER == "x-real-ip"


def test_request_headers_case_insensitive_and_keeps_order():
    got = relayproto.request_headers([("COOKIE", "a"), ("x-forwarded-proto", "https"), ("PROXY-Connection", "k"),
                                      ("Accept", "a"), ("Accept", "b")])
    assert got == [["Accept", "a"], ["Accept", "b"]]


def test_response_headers_filter_and_no_store():
    got = relayproto.response_headers([("Set-Cookie", "a=b"), ("Service-Worker-Allowed", "/"),
        ("Clear-Site-Data", "*"), ("Strict-Transport-Security", "x"), ("Alt-Svc", "h3"),
        ("Connection", "close"), ("Keep-Alive", "1"), ("Transfer-Encoding", "chunked"),
        ("Cache-Control", "public"), ("Content-Type", "text/html")], "/issues")
    assert got == [["Content-Type", "text/html"], ["Cache-Control", "no-store"]]
    assets = relayproto.response_headers([("Cache-Control", "public, max-age=86400")], "/assets/x.css")
    assert assets == [["Cache-Control", "public, max-age=86400"]]
    # 캐시 머리가 없던 응답에도 no-store 를 싣는다
    assert relayproto.response_headers([("Content-Type", "x")], "/") == [["Content-Type", "x"], ["Cache-Control", "no-store"]]


_NAV = [("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", relayproto.NAV_CACHE),
        ("Vary", relayproto.NAV_VARY), ("Content-Length", "10")]


def test_response_headers_pass_the_exact_nav_page_heads():
    """콘솔이 쪽 이동 화면 머리를 정확히 그 값으로 낸 HTML 은 두 머리를 그대로 넘긴다(이슈 #20060 판 2) — 뒤로가기 캐시."""
    assert relayproto.NAV_CACHE == "private, no-cache"
    assert relayproto.NAV_VARY == "Accept-Encoding, Sec-Fetch-Mode, Sec-Fetch-Dest"
    assert relayproto.response_headers(_NAV, "/issues") == [list(p) for p in _NAV]
    gz = _NAV + [("Content-Encoding", "gzip")]
    assert relayproto.response_headers(gz, "/") == [list(p) for p in gz]


@pytest.mark.parametrize("pairs", [
    [p for p in _NAV if p[0] != "Vary"],                                                  # Vary 빠짐
    [p if p[0] != "Vary" else ("Vary", "Accept-Encoding") for p in _NAV],                 # Vary 다름
    [p if p[0] != "Vary" else ("Vary", "Accept-Encoding, Sec-Fetch-Mode") for p in _NAV],
    _NAV + [("Vary", "Cookie")],                                                          # Vary 두 줄
    [p if p[0] != "Cache-Control" else ("Cache-Control", "no-cache") for p in _NAV],      # no-cache 만
    [p if p[0] != "Cache-Control" else ("Cache-Control", "private, no-cache, max-age=60") for p in _NAV],
    [p for p in _NAV if p[0] != "Cache-Control"],                                         # 캐시 머리 없음
    [p if p[0] != "Content-Type" else ("Content-Type", "application/json") for p in _NAV],  # HTML 아님
    [p for p in _NAV if p[0] != "Content-Type"],
])
def test_response_headers_near_miss_nav_heads_are_overwritten(pairs):
    """글자가 조금이라도 다르면 지금처럼 `no-store` 로 덮는다 — `Vary` 는 원래대로 넘긴다."""
    got = relayproto.response_headers(pairs, "/issues")
    assert [v for k, v in got if k.lower() == "cache-control"] == ["no-store"]
    assert [v for k, v in got if k.lower() == "vary"] == [v for k, v in pairs if k.lower() == "vary"]


@pytest.mark.parametrize("m,t,ok", [("GET", "/", True), ("POST", "/x?y=1", True), ("HEAD", "/", False),
    ("PUT", "/", False), ("get", "/", False), ("GET", "//evil", False), ("GET", "x", False), ("GET", "", False),
    ("GET", "/a\r\nB: c", False), ("GET", "/a\x7f", False), ("GET", "/a\x00", False), ("GET", "/a b", True)])
def test_target_ok(m, t, ok):
    assert relayproto.target_ok(m, t) is ok


@pytest.mark.parametrize("pair", [
    ["X(y", "1"], ["", "1"], ["bad name", "1"], ["X-A", "1\r\n 2"], ["X-A", "1\n\t2"], ["X-A", "a\0b"], ["X-A", "한글"],
    ["X-A"], ["X-A", 1], ("X-A", "1")])
def test_req_clean_refuses_heads_the_console_refuses(pair):
    """서버가 넘기기 전에, 콘솔이 받은 뒤에 같은 판정을 쓴다(#20059 판 4) — 갈리면 손님이 콘솔의 거절 셈으로 주인 연결을 닫는다."""
    assert relayproto.req_clean("GET", "/x", [["Accept", "*/*"], pair]) is False


def test_req_clean_keeps_ordinary_requests():
    heads = [["Accept", "a" * 60000], ["X-Tab", "a\tb"], ["X-Latin", "caf\xe9"], ["X-Empty", ""], ["!#$%&'*+.^_`|~9aZ-", "v"]]
    assert relayproto.req_clean("GET", "/a%20b?q=%ED%95%9C&x=1", heads) is True
    assert relayproto.req_clean("POST", "/caf\xe9", []) is True


@pytest.mark.parametrize("m,t", [("PUT", "/x"), ("GET", "x"), ("GET", "//evil"), ("GET", "/a b"), ("GET", "/a\u00a0b"),
                                 ("GET", "/한글"), ("GET", "/a\x00")])
def test_req_clean_refuses_request_lines(m, t):
    assert relayproto.req_clean(m, t, []) is False


@pytest.mark.parametrize("body,want", [("none", None), ("length:0", 0), ("length:33554432", 33554432),
                                       ("length:999999999999", 999999999999), ("length:1000000000000", -1),
                                       ("length:-1", -1), ("length:x", -1), ("len:5", -1), ("", -1), (None, -1)])
def test_body_len(body, want):
    assert relayproto.body_len(body) == want


# ── 흐름 조절 ──────────────────────────────────────────────

def test_credit_blocks_until_window():
    c = relayproto.Credit()
    assert c.take(relayproto.WINDOW, 0.05) is True
    t0 = time.monotonic()
    assert c.take(1, 0.05) is False
    assert time.monotonic() - t0 >= 0.04
    c.give(1)
    assert c.take(1, 0.05) is True


def test_credit_failed_take_takes_nothing():
    c = relayproto.Credit(10)
    assert c.take(11, 0.01) is False
    assert c.take(10, 0.01) is True


def test_credit_give_wakes_waiter_and_cancel_wakes_with_false():
    c = relayproto.Credit(0)
    out = []
    t = threading.Thread(target=lambda: out.append(c.take(5, 5)))
    t.start()
    time.sleep(0.05)
    c.give(5)
    t.join(5)
    assert out == [True]

    c2 = relayproto.Credit(0)
    out2 = []
    t2 = threading.Thread(target=lambda: out2.append(c2.take(5, 5)))
    t0 = time.monotonic()
    t2.start()
    time.sleep(0.05)
    c2.cancel()
    t2.join(5)
    assert out2 == [False]
    assert time.monotonic() - t0 < 2
    c2.give(100)
    assert c2.take(1, 0.01) is False  # 취소된 뒤는 늘 False


def test_acker_every_256k():
    a = relayproto.Acker()
    assert a.consumed(200 * 1024) == 0
    assert a.consumed(100 * 1024) == 300 * 1024  # 쌓인 값 전체를 한 번에
    assert a.consumed(10) == 0                    # 비운 뒤 다시 센다
    assert a.consumed(relayproto.ACK_EVERY) == relayproto.ACK_EVERY + 10
    small = relayproto.Acker(every=100)
    assert [small.consumed(60), small.consumed(60), small.consumed(60)] == [0, 120, 0]


# ── 경계 ───────────────────────────────────────────────────

def test_no_console_imports():
    src = pathlib.Path(relayproto.__file__).read_text()
    assert not re.search(r"^\s*(import|from)\s+(console|issues|ui|codeview|plugin_registry|server)\b", src, re.M)


# ── 격리 경로와 표 주소(이슈 #20059 판 1 작업 1) ───────────────

def test_isolated_prefix_four_kinds():
    assert relayproto.isolated_prefix("/code/watchdog/feat%2Fx/preview/a/b.html") == "/code/watchdog/feat%2Fx/preview/"
    assert relayproto.isolated_prefix("/issues/12/report/3/a/index.html") == "/issues/12/report/3/a/"
    assert relayproto.isolated_prefix("/show/k1/x.png") == "/show/k1/"
    sha = "a" * 40
    assert relayproto.isolated_prefix(f"/screen/esq/{sha}/websquare/x.js") == f"/screen/esq/{sha}/"


def test_isolated_prefix_rejects_others():
    for p in ("/code/watchdog/main/blob/a.html", "/issues/12/report/3", "/issues/x/report/3/a/i.html",
              "/screen/esq/abc/x.js", "/show//x", "/issues", "/"):
        assert relayproto.isolated_prefix(p) is None


def test_isolated_prefix_strips_query():
    assert relayproto.isolated_prefix("/show/k1/x.png?v=2") == "/show/k1/"
    assert relayproto.isolated_prefix("/show/k1?x=/a/b") is None


def test_split_ticket():
    t = "0123456789abcdef" * 2
    assert relayproto.split_ticket(f"/~{t}/code/r/m/preview/x") == (t, "/code/r/m/preview/x")
    assert relayproto.split_ticket("/~XYZ/code") is None
    assert relayproto.split_ticket("/code/x") is None


def test_under_prefix_blocks_escape():
    pre = "/code/r/feat%2Fx/preview/"
    assert relayproto.under_prefix(pre + "a/b.css", pre)
    for bad in (pre + "../x", pre + "a/%2e%2e/x", pre + "a%2Fb", pre + "a%5Cb", "/code/r/main/preview/x"):
        assert not relayproto.under_prefix(bad, pre)


def test_isolated_prefix_rejects_dot_and_escape_segments():
    sha = "a" * 40
    for p in ("/show/%2e%2e/issues/1/", "/show/%2E%2E/x", "/show/../x", "/code/../x/preview/a",
              "/code/%2e%2e/x/preview/a", "/code/r/%2e%2e/preview/a", "/code/r/./preview/a",
              "/code/r%2Fx/m/preview/a", "/code/r/m%5Cx/preview/a", "/code/r/m%00/preview/a",
              "/show/a%2Fb/x", "/show/a%5Cb/x", "/show/a%00b/x",
              "/issues/1/report/2/%2e%2e/x", "/issues/1/report/2/a%2Fb/x",
              f"/screen/%2e%2e/{sha}/x", f"/screen/a%2Fb/{sha}/x"):
        assert relayproto.isolated_prefix(p) is None, p
    # ref 마디만 %2F 를 품을 수 있다.
    assert relayproto.isolated_prefix("/code/r/a%2Fb/preview/x") == "/code/r/a%2Fb/preview/"
    # ref 마디를 한 번 풀어 `/` 로 나눈 조각도 `.`·`..`·빈 값이면 안 된다.
    for p in ("/code/r/..%2F../preview/x", "/code/r/a%2F..%2Fb/preview/x", "/code/r/a%2F%2Fb/preview/x",
              "/code/r/a%2F.%2Fb/preview/x", "/code/r/%2Fa/preview/x", "/code/r/a%2F/preview/x"):
        assert relayproto.isolated_prefix(p) is None, p
    assert relayproto.isolated_prefix("/code/r/feat%2Fx/preview/x") == "/code/r/feat%2Fx/preview/"


def test_isolated_prefix_ascii_digits_only():
    assert relayproto.isolated_prefix("/issues/\u0661\u0662/report/3/a/x") is None   # 아랍 인도 숫자
    assert relayproto.isolated_prefix("/issues/12/report/\uff13/a/x") is None         # 전각 3
    assert relayproto.isolated_prefix("/issues/12/report/3/a/x") == "/issues/12/report/3/a/"
    # 리포트 갈래는 시안 묶음 마디 `a` 하나뿐이다 — 콘솔이 내는 것도 `/a/` 뿐(리뷰 Minor)
    for other in ("/issues/12/report/3/b/x", "/issues/12/report/3/delete/x", "/issues/12/report/3/A/x"):
        assert relayproto.isolated_prefix(other) is None, other


def test_split_ticket_tolerates_query():
    t = "0123456789abcdef" * 2
    assert relayproto.split_ticket(f"/~{t}?x=1") == (t, "/?x=1")
    assert relayproto.split_ticket(f"/~{t}/a?x") == (t, "/a?x")
    assert relayproto.split_ticket(f"/~{t}") == (t, "/")
    assert relayproto.split_ticket(f"/~{t}x?y") is None


def test_under_prefix_literal_cases():
    pre = "/code/r/feat%2Fx/preview/"
    assert not relayproto.under_prefix(pre + "../../issues", pre)
    assert not relayproto.under_prefix(pre + "%2E%2E/x", pre)
    assert not relayproto.under_prefix(pre + "a/%2E/x", pre)
    # 한 번만 푼다: `%252e%252e` 는 한 번 풀면 글자 `%2e%2e` 라 마디 검사를 통과한다(True).
    # 다시 풀어 `..` 로 읽는 일은 이 함수 밖 몫이고, 규약은 "정확히 한 번 푼다" 이다.
    assert relayproto.under_prefix(pre + "%252e%252e/x", pre)


@pytest.mark.parametrize("path, pairs, want", [
    ("/show/k/a.css", [("Cache-Control", "private, max-age=43200")], "private, max-age=43200"),
    ("/show/k/a.css", [("Cache-Control", "private, max-age=0")], "private, max-age=0"),
    ("/show/k/a.css", [("Cache-Control", "private, max-age=43201")], "no-store"),          # 표 수명 밖
    ("/show/k/a.css", [("Cache-Control", "public, max-age=60")], "no-store"),             # 공유 캐시
    ("/show/k/a.css", [("Cache-Control", "private, max-age=60"), ("Cache-Control", "private, max-age=60")], "no-store"),
    ("/show/k/a.css", [("Cache-Control", "private, max-age=60, public")], "no-store"),
    ("/show/k/a.css", [("Cache-Control", "private, max-age=-1")], "no-store"),
    ("/show/k/a.css", [("Cache-Control", "private, max-age=٣")], "no-store"),             # 아랍 숫자
    ("/show/k/a.css", [("Content-Type", "text/css")], "no-store"),                        # 머리 없음
    ("/code/r/m/preview/a.css", [("Cache-Control", "private, max-age=60")], "no-store"),  # /show/ 밖
])
def test_show_private_cache_passes(path, pairs, want):
    """`/show/` 의 콘솔 응답이 `private, max-age=<0~표 수명>` 한 줄을 냈을 때만 그대로 넘긴다(이슈 #20059 판 2)."""
    got = relayproto.response_headers(pairs, path)
    assert [v for k, v in got if k.lower() == "cache-control"] == [want]


# ── 손님 응답 머리와 공용 상수(이슈 #20059 판 4) ───────────────

def test_guest_constants_and_shared_names():
    import isolate
    import showroute
    assert relayproto.H_GUEST == "X-Watchdog-Relay-Guest" and relayproto.GUEST_MAX_STREAMS == 12
    assert relayproto.SANDBOX == "sandbox allow-scripts allow-forms allow-modals allow-downloads allow-popups"
    assert isolate.csp("https://h/").startswith(relayproto.SANDBOX + "; default-src ")
    assert showroute.STATE_SUB == relayproto.STATE_SUB == "__show/state"


@pytest.mark.parametrize("cache", [[], ["private, max-age=60"], ["public, max-age=9", "immutable"], [relayproto.NAV_CACHE]])
def test_ticket_response_headers_sandbox_and_guest_no_store(cache):
    pairs = [("Content-Type", "text/html"), ("Vary", relayproto.NAV_VARY), ("Set-Cookie", "a=1"),
             ("content-security-policy", "sandbox allow-scripts allow-same-origin")]
    pairs += [("cache-Control", v) for v in cache]
    own = relayproto.ticket_response_headers(pairs, "/show/k/", guest=False)          # 주인의 표 — 격리 줄만 더하고 캐시는 그대로
    assert own == relayproto.response_headers(pairs, "/show/k/") + [["Content-Security-Policy", relayproto.SANDBOX]]
    got = relayproto.ticket_response_headers(pairs, "/show/k/", guest=True)
    assert [v for k, v in got if k.lower() == "cache-control"] == ["no-store"]
    assert [v for k, v in got if k.lower() == "content-security-policy"] == [        # 콘솔이 낸 것을 안 지운다
        "sandbox allow-scripts allow-same-origin", relayproto.SANDBOX]
    assert "set-cookie" not in {k.lower() for k, _ in got}


def test_guest_header_from_the_browser_is_dropped():
    assert relayproto.request_headers([(relayproto.H_GUEST, "1"), ("x-watchdog-relay-guest", "0")]) == []


def test_response_headers_drop_origin_wide_and_proxy_control_heads():
    """출처 전체에 남는 보고 머리와 앞단 nginx 를 부리는 머리는 누구에게도 안 넘긴다(판 4 리뷰 I1)."""
    bad = [("NEL", "{}"), ("Report-To", "{}"), ("reporting-endpoints", 'a="https://x/"'), ("X-Accel-Redirect", "/secret"),
           ("x-accel-buffering", "no"), ("X-ACCEL-Expires", "60"), ("X-Accel-Anything", "1")]
    keep = [["Content-Type", "text/html"], ["X-Accelerate", "1"]]
    for path in ("/issues", "/show/k/", "/assets/a.css"):
        for got in (relayproto.response_headers(bad + keep, path),
                    relayproto.ticket_response_headers(bad + keep, path, guest=False),
                    relayproto.ticket_response_headers(bad + keep, path, guest=True)):
            assert [h for h in got if h[0].lower() not in ("cache-control", "content-security-policy")] == keep, path


def test_request_headers_drop_the_guest_referer_only():
    pairs = [("Referer", "https://h/c/bob/issues/7?q=x"), ("Accept", "*/*")]
    assert relayproto.request_headers(pairs) == [list(p) for p in pairs]
    assert relayproto.request_headers(pairs, guest=True) == [["Accept", "*/*"]]


# ── 사내 주소 꼴과 출처(이슈 #20219 판 2) ───────────────────────

@pytest.mark.parametrize("raw,want", [
    ("https://192.0.2.143/watchdog", "https://192.0.2.143/watchdog"),
    ("https://192.0.2.143/watchdog/", "https://192.0.2.143/watchdog"),
    ("http://127.0.0.1:8098", "http://127.0.0.1:8098"),
    ("https://user@h/x", ""), ("https://h/x?y=1", ""), ("https://h/x#f", ""), ("ftp://h", ""),
    ("https:///x", ""), ("https://h/a b", ""), ("https://h/\r\nX: y", ""), ("", ""), (None, ""), (7, ""),
    ("https://h/" + "a" * 300, ""), ("https://한글.example", ""), ("javascript:alert(1)", ""),
])
def test_clean_base(raw, want):
    assert relayproto.clean_base(raw) == want


def test_origin_of():
    assert relayproto.origin_of("https://192.0.2.143/watchdog") == "https://192.0.2.143"
    assert relayproto.origin_of("https://user@h.example:8443/x") == "https://h.example:8443"
    assert relayproto.origin_of("http://[::1]:9/x") == "http://[::1]:9"
    assert relayproto.origin_of("") == ""


def test_lan_header_names_are_dropped_from_browsers():
    assert (relayproto.H_ORIGIN, relayproto.H_LAN, relayproto.H_DIRECT) == (
        "X-Watchdog-Relay-Origin", "X-Watchdog-Relay-Lan", "X-Watchdog-Relay-Direct")
    pairs = [(relayproto.H_ORIGIN, "https://evil.example"), ("x-watchdog-relay-lan", "x"), ("Accept", "a")]
    assert relayproto.request_headers(pairs) == [["Accept", "a"]]
