"""콘솔 나가는 연결 `relay_client`(이슈 #2294 판 F 작업 7) — 스위치·재시도 간격·`REQ` 검사·핸들러에 넣기·끊기.

서버 쪽은 둘이다. 규약을 손으로 흉내 내야 하는 시험(틀린 서명·되풀이·창·CANCEL)은 루프백에 직접 세운 `FakeServer`(101 을 주고
서명이 맞은 `REQ` 를 보낸다), 진짜 서버가 나오는 시험(켜서 잇기·허용 기다림·끄면 닫힘·주인 바뀜)은 작업 4 의 `RelayRun` 이다.
콘솔 핸들러는 가벼운 시험용 핸들러, 로그·접두를 재는 시험만 진짜 `console.Handler` 다. 콘솔 설정 DB 는 서버 DB 와 **다른 파일**이다 —
한 프로세스 안 시험이라 같은 파일이면 `relay.enabled` 가 서버 스위치와 한 행이 된다. 네트워크는 루프백뿐이다."""
import ast
import http.client
import http.server
import json
import pathlib
import socket
import sqlite3
import ssl
import struct
import threading
import time

import pytest

import config
import console
import notify
import relay_client
import relayproto
import teamapi
import tlsserve
import tracker

from helpers import close_listener
from relay_fixture import RelayRun, wait_until
from server import conntoken, relay

WD = pathlib.Path(__file__).resolve().parent.parent
FAKE_TOKEN = "wdc_faketoken"


class Clock:
    """시험이 손으로 돌리는 시계 — 다시 잇기 기다림을 실제로 기다리지 않게."""

    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


# ── 가짜 서버(규약의 서버 쪽 절반) ────────────────────────────

class FakeLink:
    """서버가 101 을 준 연결 하나 — 받은 프레임을 모으고 서명이 맞은 `REQ` 를 보낸다."""

    def __init__(self, conn, key, conn_id, login, prefix):
        self.conn, self.key, self.conn_id, self.login, self.prefix = conn, key, conn_id, login, prefix
        self.chan = relayproto.Channel(conn, client=False)
        self.frames = []
        self.closed = threading.Event()
        self.close_exc = None
        self._lock = threading.Lock()
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        try:
            while True:
                fr = self.chan.recv()
                with self._lock:
                    self.frames.append(fr)
        except relayproto.Closed as e:
            self.close_exc = e
        except Exception as e:  # noqa: BLE001
            self.close_exc = e
        finally:
            self.closed.set()

    def req(self, sid, target="/x", method="GET", *, headers=(), body="none", login=None, user_id=7, prefix=None,
            flip_sig=False, key=None, end=True):
        f = dict(conn_id=self.conn_id, stream=sid, method=method, target=target, user_id=user_id,
                 login=login or self.login, prefix=prefix or self.prefix, body=body, headers=[list(h) for h in headers])
        sig = relayproto.sign(key or self.key, **f)
        if flip_sig:
            sig = sig[:-1] + ("A" if sig[-1] != "A" else "B")
        payload = {"v": 1, "method": method, "target": target, "headers": f["headers"], "user_id": user_id,
                   "login": f["login"], "prefix": f["prefix"], "body": body, "sig": sig}
        self.chan.send(relayproto.REQ, sid, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        if body == "none" and end:                       # 진짜 서버는 본문 없는 요청에도 곧바로 REQ_END 를 보낸다
            self.end(sid)

    def body(self, sid, data):
        self.chan.send(relayproto.REQ_BODY, sid, data)

    def end(self, sid):
        self.chan.send(relayproto.REQ_END, sid)

    def cancel(self, sid, why="t"):
        self.chan.send(relayproto.CANCEL, sid, json.dumps({"why": why}).encode())

    def frames_of(self, kind, sid=None):
        with self._lock:
            return [f for f in self.frames if f[0] == kind and (sid is None or f[1] == sid)]

    def cancel_why(self, sid):
        got = self.frames_of(relayproto.CANCEL, sid)
        return json.loads(got[0][2])["why"] if got else None

    def wait_cancel(self, sid, timeout=3.0):
        wait_until(lambda: self.frames_of(relayproto.CANCEL, sid), timeout)
        return self.cancel_why(sid)

    def result(self, sid, timeout=5.0):
        """스트림이 끝나거나(`RESP_END`) 취소될 때까지 기다려 `(상태, 머리 목록, 본문)` 을 낸다 — 취소면 `("cancel", 사유, b"")`."""
        wait_until(lambda: self.frames_of(relayproto.RESP_END, sid) or self.frames_of(relayproto.CANCEL, sid), timeout)
        if self.frames_of(relayproto.CANCEL, sid) and not self.frames_of(relayproto.RESP_END, sid):
            return ("cancel", self.cancel_why(sid), b"")
        heads = self.frames_of(relayproto.RESP_HEAD, sid)
        assert heads, f"스트림 {sid} 에 RESP_HEAD 가 없다"
        head = json.loads(heads[0][2])
        data = b"".join(f[2] for f in self.frames_of(relayproto.RESP_BODY, sid))
        return head["status"], head["headers"], data

    def close(self):
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.conn.close()


class FakeServer:
    """루프백에서 연결 요청을 받아 101(또는 `reject`)로 답하는 서버 한 대. 연결마다 `FakeLink` 를 `links` 에 둔다."""

    def __init__(self, token, *, login="alice", prefix="/c/alice", reject=None, lan=None):
        self.token, self.login, self.prefix, self.reject = token, login, prefix, reject
        self.lan = lan                                    # 101 에 실을 사내 주소(`X-Watchdog-Relay-Lan`) — None 이면 옛 서버처럼 줄 없음
        self.links = []
        self.requests = []
        self.attempts = 0
        self.ls = socket.socket()
        self.ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.ls.bind(("127.0.0.1", 0))
        self.ls.listen(8)
        self.port = self.ls.getsockname()[1]
        self._stop = False
        self._thread = threading.Thread(target=self._accept, daemon=True)
        self._thread.start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def _accept(self):
        while not self._stop:
            try:
                conn, _ = self.ls.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        buf = b""
        while not buf.endswith(b"\r\n\r\n"):
            ch = conn.recv(1)
            if not ch:
                return
            buf += ch
        first, *rest = buf[:-4].split(b"\r\n")
        hdrs = {}
        for ln in rest:
            k, _, v = ln.decode("latin-1").partition(":")
            hdrs[k.strip().lower()] = v.strip()
        self.attempts += 1
        self.requests.append((first.decode(), hdrs))
        if self.reject is not None:
            code, error, extra = self.reject
            body = json.dumps({"error": error, "message": "거절", **extra}).encode()
            conn.sendall(f"HTTP/1.1 {code} X\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                         f"Connection: close\r\n\r\n".encode() + body)
            conn.close()
            return
        conn_id, server_nonce = relayproto.nonce_hex(8), relayproto.nonce_hex(16)
        lan = f"{relayproto.H_LAN}: {self.lan}\r\n" if self.lan is not None else ""
        conn.sendall((f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {relayproto.ws_accept(hdrs['sec-websocket-key'])}\r\n"
                      f"X-Watchdog-Relay-Conn: {conn_id}\r\nX-Watchdog-Relay-Nonce: {server_nonce}\r\n"
                      f"X-Watchdog-Relay-Login: {self.login}\r\nX-Watchdog-Relay-Prefix: {self.prefix}\r\n"
                      f"{lan}\r\n").encode())
        key = relayproto.conn_key(relayproto.token_hash(self.token), conn_id, server_nonce,
                                  hdrs["x-watchdog-relay-nonce"])
        self.links.append(FakeLink(conn, key, conn_id, self.login, self.prefix))

    def link(self, timeout=5.0):
        assert wait_until(lambda: self.links, timeout), "콘솔이 연결을 걸지 않았다"
        return self.links[-1]

    def close(self):
        self._stop = True
        close_listener(self.ls, self._thread)
        for lk in self.links:
            lk.close()


# ── 시험용 콘솔 핸들러 ────────────────────────────────────────

def make_handler(calls, big_done):
    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):
            pass

        def _send(self, body, ctype="text/plain"):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            calls.append(("GET", self.path))
            if self.path == "/big":
                self.send_response(200)
                self.send_header("Content-Length", str(8 * 1024 * 1024))
                self.end_headers()
                try:
                    for _ in range(128):
                        self.wfile.write(b"x" * 65536)
                except OSError:
                    pass
                finally:
                    big_done.set()
                return
            if self.path == "/slow":                    # 받던 요청이 끝나기 전에 스위치를 끄는 경합(이슈 #20014)
                time.sleep(1.0)
            self._send(f"hello {self.path} prefix={tlsserve.relay_prefix(self)} host={self.headers.get('Host')} "
                       f"probe={self.headers.get('X-Probe')} origin={tlsserve.relay_origin(self)}".encode())

        def do_POST(self):
            calls.append(("POST", self.path))
            n = int(self.headers.get("Content-Length") or 0)
            got = self.rfile.read(n)
            self._send(f"got {len(got)}".encode())
    return H


class Env:
    def __init__(self, tmp_path, monkeypatch):
        self.mp = monkeypatch
        self.db = str(tmp_path / "console.db")
        tracker.connect(self.db).close()
        monkeypatch.setattr(relay_client, "_db_path", lambda: self.db)
        monkeypatch.setattr(teamapi, "LIVE_DB", self.db)
        monkeypatch.setattr(relay_client, "SWITCH_POLL_SEC", 0.05)
        monkeypatch.setattr(relay_client, "LIVE_POLL_SEC", 0.05)
        self.token = FAKE_TOKEN
        self.url = "http://127.0.0.1:1"
        monkeypatch.setattr(teamapi, "read_token", self._read_token)
        monkeypatch.setattr(teamapi, "url", lambda: self.url)
        self.notes = []
        monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: self.notes.append((kind, title, kw)) or True)
        self.logs = []
        self.clients, self.servers = [], []
        self.calls, self.big_done = [], threading.Event()

    def _read_token(self, path=None):
        if self.token is None:
            raise FileNotFoundError("token")
        return self.token

    def set(self, enabled, owner="alice"):
        conn = tracker.connect(self.db)
        try:
            tracker.setting_set(conn, relay_client.K_ENABLED, "1" if enabled else "0")
            tracker.setting_set(conn, relay_client.K_OWNER, owner)
        finally:
            conn.close()

    def get(self, key):
        conn = tracker.connect(self.db)
        try:
            return tracker.setting_get(conn, key, "")
        finally:
            conn.close()

    def console_srv(self, handler=None):
        srv = tlsserve.Server(("127.0.0.1", 0), handler or make_handler(self.calls, self.big_done))
        self.servers.append(srv)
        return srv

    def fake_server(self, **kw):
        fs = FakeServer(kw.pop("token", self.token), **kw)
        self.servers.append(fs)
        self.url = fs.url
        return fs

    def start(self, srv=None, **kw):
        c = relay_client.start(srv or self.console_srv(), log=self.logs.append, **kw)
        self.clients.append(c)
        return c

    def up(self, **kw):
        """가짜 서버를 세우고 켜서 `up` 이 될 때까지 — `(서버, 클라이언트, 서버쪽 연결)`."""
        fs = self.fake_server(**kw)
        self.set(True)
        c = self.start()
        assert wait_until(lambda: c.status()["state"] == "up", 5), c.status()
        return fs, c, fs.link()

    def close(self):
        for c in self.clients:
            c.stop(2.0)
        relay_client.CLIENT = None
        for s in self.servers:
            if isinstance(s, FakeServer):
                s.close()
            else:
                s.server_close()


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path, monkeypatch)
    try:
        yield e
    finally:
        e.close()


def state_is(client, want, timeout=5.0):
    return wait_until(lambda: client.status()["state"] == want, timeout)


# ── 가짜 서버 자신 ────────────────────────────────────────────

def test_fake_server_close_stops_listening():
    """닫은 가짜 서버는 듣는 스레드가 끝나고 그 포트가 연결을 거절한다 — 남으면 뒤 시험의 요청을 가로챈다(이슈 #20122)."""
    fs = FakeServer(FAKE_TOKEN)
    time.sleep(0.1)                                      # 스레드가 accept 에 막힐 틈
    fs.close()
    assert not fs._thread.is_alive()
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(("127.0.0.1", fs.port), 2).close()


# ── 스위치 ────────────────────────────────────────────────────

def test_off_makes_no_connection(env):
    """B1 — 스위치가 꺼져 있으면 20 주기가 돌아도 연결 공장을 한 번도 부르지 않는다."""
    calls = []

    def boom(*a):
        calls.append(a)
        raise AssertionError("꺼져 있는데 연결을 걸었다")
    env.set(False)
    c = env.start(connect=boom)
    assert wait_until(lambda: c.ticks >= 20, 10)
    assert calls == []
    assert c.status()["state"] == "off"


def test_on_connects_and_serves_console(env, tmp_path, monkeypatch):
    """켬+허용 → `up`, 브라우저의 `/c/alice/…` GET 이 콘솔 `Handler` 가 직접 낸 응답과 같은 본문이다."""
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    run = RelayRun()
    try:
        run.grant(run.alice, run.tid_a)
        env.url, env.token = f"http://127.0.0.1:{run.port}", run.tok_a
        env.set(True, "alice")
        srv = env.console_srv(console.Handler)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        c = env.start(srv)
        assert state_is(c, "up"), c.status()
        assert wait_until(lambda: relay.HUB.get(run.alice))  # 콘솔의 `up` 은 서버가 연결을 허브에 내기 전일 수 있다 — 그 틈의 요청은 503
        assert c.status()["outside_url"].endswith("/c/alice")
        st, _r, via_relay = run.login(run.alice).get("/c/alice/favicon.ico", headers={"Sec-Fetch-Site": "none"})
        d = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        d.request("GET", "/favicon.ico")
        direct = d.getresponse()
        assert st == direct.status == 200
        assert via_relay.encode() == direct.read() == console.FAVICON_SVG
        srv.shutdown()
    finally:
        run.close()


def test_waiting_grant_retries_in_30s(env):
    """허용이 없으면 서버가 403 `relay_not_allowed` — 상태 `waiting_grant`, 30초 뒤에 다시 묻는다."""
    run = RelayRun()
    try:
        env.url, env.token = f"http://127.0.0.1:{run.port}", run.tok_a
        env.set(True, "alice")
        clock, calls = Clock(), []

        def counting(*a):
            calls.append(a)
            return relay_client._default_connect(*a)
        c = env.start(connect=counting, clock=clock)
        assert state_is(c, "waiting_grant"), c.status()
        assert 29 <= c.status()["next_try"] - time.time() <= 31
        time.sleep(0.3)
        assert len(calls) == 1                         # 30초가 지나기 전엔 다시 걸지 않는다
        clock.t += 31
        c.wake()
        assert wait_until(lambda: len(calls) == 2, 5)
        assert wait_until(lambda: c._not_before > clock.t, 5)   # 거절 처리까지 끝나야 시계를 돌린다(걸기만 한 때면 또 30초 밀린다)
        run.grant(run.alice, run.tid_a)                # 허용하면 다음 시도에서 이어진다
        clock.t += 31
        c.wake()
        assert state_is(c, "up", 10), c.status()
    finally:
        run.close()


# ── 다시 잇기 간격 ────────────────────────────────────────────

@pytest.mark.parametrize("code,error,want", [(401, "unauthorized", None), (409, "relay_taken", 300),
                                             (403, "relay_off", 600), (403, "relay_not_allowed", 30),
                                             (426, "upgrade_required", None), (404, "reserved", 600)])
def test_next_delay_by_code(code, error, want):
    assert relay_client.next_delay(0, code=code, error=error, alive_sec=0, fails=1, rand=0.5) == want


def test_next_delay_backoff_and_jitter():
    def d(attempt, rand=0.5, alive=0, fails=1):
        return relay_client.next_delay(attempt, code=0, error="", alive_sec=alive, fails=fails, rand=rand)
    assert [d(i) for i in range(8)] == [1, 2, 4, 8, 16, 32, 60, 60]
    assert d(3, rand=0) == pytest.approx(8 * 0.8) and d(3, rand=1) == pytest.approx(8 * 1.2)
    assert d(6, rand=0) == pytest.approx(48) and d(6, rand=1) == pytest.approx(72)
    assert d(5, alive=61) == 1                        # 60초 넘게 산 연결이 끊기면 처음부터
    assert d(5, alive=60) == 32                       # 딱 60초는 넘지 않았다
    assert d(5, alive=61, fails=12) == 1              # 오래 산 연결은 연달은 실패를 지운다


def test_ten_failures_then_300():
    for fails in (10, 11, 40):
        assert relay_client.next_delay(9, code=0, error="", alive_sec=0, fails=fails, rand=0.5) == 300
    assert relay_client.next_delay(8, code=0, error="", alive_sec=0, fails=9, rand=0.5) == 60


def test_copy_db_does_not_take_the_live_relay(env, monkeypatch):
    """사본 DB 로 뜬 콘솔은 켜짐 설정과 토큰이 있어도 팀 서버에 잇지 않는다(이슈 #2406). 같은 토큰이라 서버가 산 콘솔의 연결을 닫고
    바꾸고, 그러면 폰의 알림 기록과 탭이 사본으로 간다. 운영 DB 자리면 그대로 잇는다."""
    env.url = "https://relay.example.test/watchdog"
    env.set(True)
    calls = []

    def refuse(*a):
        calls.append(a)
        raise OSError("refused")
    monkeypatch.setattr(teamapi, "LIVE_DB", env.db + ".live")
    c = env.start(connect=refuse)
    assert wait_until(lambda: c.status()["reason"], 5), c.status()
    assert c.status()["state"] == "down" and "사본 DB" in c.status()["reason"]
    assert calls == []
    c.stop(2.0)
    monkeypatch.setattr(teamapi, "LIVE_DB", env.db)
    env.start(connect=refuse)
    assert wait_until(lambda: calls, 5)


def test_ten_failures_then_300_in_loop(env):
    """못 닿는 서버에 10번 연달아 실패하면 열 번째 뒤 간격이 300초가 된다(시계를 손으로 돌린다)."""
    env.url = "https://relay.example.test/watchdog"
    env.set(True)
    clock, calls = Clock(), []

    def refuse(*a):
        calls.append(a)
        raise OSError("refused")
    c = env.start(connect=refuse, clock=clock)
    for i in range(1, 10):
        assert wait_until(lambda: len(calls) == i, 5), (i, len(calls))
        assert wait_until(lambda: c._not_before > clock.t, 5)   # 실패 처리까지 끝나야 시계를 돌린다
        clock.t += 1000
        c.wake()
    assert wait_until(lambda: len(calls) == 10, 5)
    assert wait_until(lambda: c.status()["next_try"] and abs(c.status()["next_try"] - time.time() - 300) < 3, 5), c.status()


@pytest.mark.parametrize("code", [502, 503, 500, 429, 400])
def test_unknown_status_counts_as_consecutive_failures(env, code):
    """표에 없는 응답 코드(역방향 프록시 뒤 서버가 죽을 때의 502·503 등)도 연달은 실패로 세어 간격이 늘고 열 번째 뒤 300초가 된다."""
    fs = env.fake_server(reject=(code, "x", {}))
    env.set(True)
    clock = Clock()
    c = env.start(clock=clock)
    gaps = []
    for i in range(1, 10):
        assert wait_until(lambda: fs.attempts == i, 5), (i, fs.attempts)
        assert wait_until(lambda: c.status()["next_try"] is not None and c._not_before > clock.t, 5)
        gaps.append(c._not_before - clock.t)
        clock.t += 1000
        c.wake()
    assert wait_until(lambda: fs.attempts == 10, 5)
    assert wait_until(lambda: abs(c._not_before - clock.t - 300) < 1, 5), c._not_before - clock.t
    assert abs(c.status()["next_try"] - time.time() - 300) < 3
    for i, g in enumerate(gaps):                       # 1·2·4·…·60 에 ±20%
        base = min(60, 2 ** i)
        assert base * 0.8 - 0.01 <= g <= base * 1.2 + 0.01, (i, g)
    assert c.status()["state"] == "down"


def test_table_code_resets_consecutive_failures():
    """표가 간격을 정하는 코드(409 relay_taken 등)는 연달은 실패를 지우고, 표 밖 코드는 지우지 않는다."""
    assert relay_client._table_code(409, "relay_taken") and relay_client._table_code(403, "relay_not_allowed")
    assert relay_client._table_code(401, "") and relay_client._table_code(426, "") and relay_client._table_code(404, "")
    assert not relay_client._table_code(502, "") and not relay_client._table_code(409, "other")
    assert not relay_client._table_code(0, "")


# ── REQ 검사(순수) ────────────────────────────────────────────

def _link_info(user_id=None):
    key = relayproto.conn_key(relayproto.token_hash(FAKE_TOKEN), "c" * 16, "n" * 32, "m" * 32)
    return {"conn_id": "c" * 16, "key": key, "login": "alice", "prefix": "/c/alice", "user_id": user_id}


def _signed(link, sid, *, method="GET", target="/x", user_id=7, login="alice", prefix="/c/alice", body="none", headers=()):
    f = dict(conn_id=link["conn_id"], stream=sid, method=method, target=target, user_id=user_id, login=login,
             prefix=prefix, body=body, headers=[list(h) for h in headers])
    return {"v": 1, "method": method, "target": target, "headers": f["headers"], "user_id": user_id, "login": login,
            "prefix": prefix, "body": body, "sig": relayproto.sign(link["key"], **f)}


def test_verify_req_passes_a_good_request():
    link = _link_info()
    assert relay_client.verify_req(link, _signed(link, 1), 1, 0, "Alice", True) == ""


def test_wrong_owner_cancelled():
    """A4 — 서명이 맞아도 `login` 이 콘솔에 묶인 주인과 다르면 `bad_owner`."""
    link = _link_info()
    req = _signed(link, 1)
    assert relay_client.verify_req(link, req, 1, 0, "bob", True) == "bad_owner"
    other = _signed(link, 1, login="mallory")          # 101 머리의 login 과도 다르다
    assert relay_client.verify_req(link, other, 1, 0, "mallory", True) == "bad_owner"
    wrong_prefix = _signed(link, 1, prefix="/c/mallory")
    assert relay_client.verify_req(link, wrong_prefix, 1, 0, "alice", True) == "bad_owner"
    assert relay_client.verify_req(link, req, 1, 0, "", True) == "bad_owner"      # 주인이 비면 아무도 아니다


def test_user_id_must_stay_constant_on_a_connection():
    """F7 — `user_id` 는 이 연결에서 서명이 맞은 첫 값과 계속 같아야 한다."""
    link = _link_info(user_id=7)
    assert relay_client.verify_req(link, _signed(link, 2, user_id=7), 2, 1, "alice", True) == ""
    assert relay_client.verify_req(link, _signed(link, 2, user_id=8), 2, 1, "alice", True) == "bad_owner"


def test_one_flipped_sig_byte_cancelled():
    """A4 — 서명 한 글자를 바꾸면 `bad_sig`, 칸이 빠지거나 형이 틀려도 예외 없이 `bad_sig`."""
    link = _link_info()
    req = _signed(link, 1)
    req["sig"] = req["sig"][:-1] + ("A" if req["sig"][-1] != "A" else "B")
    assert relay_client.verify_req(link, req, 1, 0, "alice", True) == "bad_sig"
    assert relay_client.verify_req(link, {"method": "GET"}, 1, 0, "alice", True) == "bad_sig"
    assert relay_client.verify_req(link, "문자열", 1, 0, "alice", True) == "bad_sig"
    tampered = _signed(link, 1)
    tampered["target"] = "/other"                      # 서명한 뒤 경로를 바꿨다
    assert relay_client.verify_req(link, tampered, 1, 0, "alice", True) == "bad_sig"
    assert relay_client.verify_req(link, _signed(link, 1), 2, 0, "alice", True) == "bad_sig"   # 다른 스트림 번호의 서명


def test_replayed_stream_cancelled():
    link = _link_info()
    req = _signed(link, 5)
    assert relay_client.verify_req(link, req, 5, 4, "alice", True) == ""
    assert relay_client.verify_req(link, req, 5, 5, "alice", True) == "replay"
    old = _signed(link, 3)
    assert relay_client.verify_req(link, old, 3, 5, "alice", True) == "replay"


@pytest.mark.parametrize("method,target", [("PUT", "/x"), ("GET", "x"), ("GET", "//evil/x"), ("GET", "/a b"),
                                           ("GET", "/a\tb"), ("GET", "/a\r\nHost: x"), ("GET", "/한글"),
                                           ("GET", "/a\u00a0b")])
def test_bad_targets_cancelled(method, target):
    """메서드는 GET·POST 만, 경로는 `/` 로 시작하고 `//` 로 시작하지 않으며 공백·제어 문자·latin-1 밖 글자가 없다."""
    link = _link_info()
    assert relay_client.verify_req(link, _signed(link, 1, method=method, target=target), 1, 0, "alice", True) == "bad_target"


def test_bad_headers_and_body_spec_cancelled():
    link = _link_info()
    for headers in ([["X-A", "a\r\nX-B: b"]], [["bad name", "v"]], [["X-A"]], [["X-A", "한글"]]):
        assert relay_client.verify_req(link, _signed(link, 1, headers=headers), 1, 0, "alice", True) == "bad_target", headers
    for body in ("length:-1", "length:x", "len:5", ""):
        assert relay_client.verify_req(link, _signed(link, 1, body=body), 1, 0, "alice", True) == "bad_target", body


def test_switch_off_cancels_in_verify():
    link = _link_info()
    assert relay_client.verify_req(link, _signed(link, 1), 1, 0, "alice", False) == "off"


# ── REQ 검사(연결 위) ─────────────────────────────────────────

def test_flipped_sig_never_reaches_handler(env):
    fs, c, link = env.up()
    link.req(1, flip_sig=True)
    assert link.wait_cancel(1) == "bad_sig"
    link.req(2)                                         # 이어서 온 맞는 요청은 처리된다
    status, _h, body = link.result(2)
    assert status == 200 and body.startswith(b"hello /x")
    assert env.calls == [("GET", "/x")]                # 틀린 것은 핸들러에 닿지 않았다
    assert any("bad_sig" in line for line in env.logs)  # ops.log 에 남길 한 줄


def test_replayed_stream_over_the_wire(env):
    fs, c, link = env.up()
    link.req(5)
    assert link.result(5)[0] == 200
    link.req(5)
    assert link.wait_cancel(5) == "replay"
    link.req(4)
    assert link.wait_cancel(4) == "replay"
    assert len(env.calls) == 1


def test_three_bad_sigs_close_link(env):
    fs, c, link = env.up()
    for sid in (1, 2, 3):
        link.req(sid, flip_sig=True)
    assert link.closed.wait(5), "세 번 틀렸는데 연결이 열려 있다"
    assert env.calls == []
    assert [link.cancel_why(s) for s in (1, 2, 3)] == ["bad_sig"] * 3
    assert state_is(c, "down")
    # 연결 닫힘과 그때 끊은 요청 수가 ops.log 에 남는다(이슈 #20064 — 닫힘이 기록에 없어 사외 길 그림 실패를 못 갈랐다)
    assert wait_until(lambda: any(line.startswith("도메인 길 연결이 닫혔다(bad_requests)") for line in env.logs))


def test_user_id_change_over_the_wire_cancelled(env):
    fs, c, link = env.up()
    link.req(1, user_id=7)
    assert link.result(1)[0] == 200
    link.req(2, user_id=8)                              # 서명은 맞지만 이 연결의 첫 user_id 와 다르다
    assert link.wait_cancel(2) == "bad_owner"
    assert len(env.calls) == 1


def test_switch_checked_per_request(env, monkeypatch):
    """B2 — 연결이 산 채로 스위치를 끄면(감시 주기를 기다리지 않고) 다음 `REQ` 는 `CANCEL off`, 핸들러 0."""
    monkeypatch.setattr(relay_client, "LIVE_POLL_SEC", 60)     # 감시 스레드가 먼저 닫지 못하게
    fs, c, link = env.up()
    link.req(1)
    assert link.result(1)[0] == 200
    env.set(False)
    link.req(2)
    assert link.wait_cancel(2) == "off"
    assert env.calls == [("GET", "/x")]
    assert not link.closed.is_set()                     # 거절만 했다 — 닫는 것은 감시 스레드 몫


def test_switch_off_lets_in_flight_request_finish(env, monkeypatch):
    """이슈 #20014 — 사외 화면에서 끄면 그 POST 자신이 이 연결의 스트림이다. 끄기는 받던 요청을 마치고(200) 닫고, 그 사이
    새 요청은 `CANCEL off` 로 거절한다. 예전엔 곧바로 닫아 받던 요청이 502 로 끝났다."""
    monkeypatch.setattr(relay_client, "LIVE_POLL_SEC", 0.1)
    fs, c, link = env.up()
    link.req(1, target="/slow")
    assert wait_until(lambda: ("GET", "/slow") in env.calls, 3)
    env.set(False)
    time.sleep(0.3)                                     # 감시 스레드가 끔을 본다
    link.req(2)
    assert link.wait_cancel(2) == "off"
    assert link.result(1)[0] == 200
    assert wait_until(lambda: link.closed.is_set(), 3)


def test_switch_off_drain_has_a_ceiling(env, monkeypatch):
    """끝나지 않는 스트림(긴 대기)은 `OFF_DRAIN_SEC` 에서 끊는다 — 끄기가 무한정 늦지 않는다."""
    monkeypatch.setattr(relay_client, "LIVE_POLL_SEC", 0.1)
    monkeypatch.setattr(relay_client, "OFF_DRAIN_SEC", 0.3)
    fs, c, link = env.up()
    link.req(1, target="/slow")
    assert wait_until(lambda: ("GET", "/slow") in env.calls, 3)
    t0 = time.monotonic()
    env.set(False)
    assert wait_until(lambda: link.closed.is_set(), 3)
    assert time.monotonic() - t0 < 0.95                 # 받던 요청(1초)을 다 기다리지 않았다


def test_switch_off_closes_within_5s(env, monkeypatch):
    """B3 — 켠 채 연결이 산 뒤 끄고 `wake()` 하면 5초 안에 서버의 허브에서 그 연결이 사라진다(주기는 기본값 그대로)."""
    run = RelayRun()
    try:
        monkeypatch.setattr(relay_client, "SWITCH_POLL_SEC", 5.0)
        monkeypatch.setattr(relay_client, "LIVE_POLL_SEC", 2.0)
        run.grant(run.alice, run.tid_a)
        env.url, env.token = f"http://127.0.0.1:{run.port}", run.tok_a
        env.set(True, "alice")
        c = env.start()
        assert state_is(c, "up", 10)
        assert wait_until(lambda: relay.HUB.get(run.alice) is not None, 5)
        t0 = time.monotonic()
        env.set(False)
        c.wake()
        assert wait_until(lambda: relay.HUB.get(run.alice) is None, 5)
        assert time.monotonic() - t0 < 5
        assert state_is(c, "off")
    finally:
        run.close()


def test_owner_change_turns_off(env):
    """A5 — `relay.owner_login`=alice 인데 연결 토큰이 bob 의 것 → 101 뒤 닫고 스위치를 끄고 알림 한 건."""
    run = RelayRun()
    try:
        run.grant(run.bob, run.tid_b)
        env.url, env.token = f"http://127.0.0.1:{run.port}", run.tok_b
        env.set(True, "alice")
        c = env.start()
        assert wait_until(lambda: env.get(relay_client.K_ENABLED) == "0", 5)
        assert wait_until(lambda: relay.HUB.get(run.bob) is None, 5)
        assert state_is(c, "off")
        assert len(env.notes) == 1 and env.notes[0][0] == "other" and "토큰 주인" in env.notes[0][1]
        kw = env.notes[0][2]
        assert kw.get("lane") == "alert" and kw.get("url", "").endswith("/settings#relay-card") and kw.get("gist")
        time.sleep(0.3)
        assert len(env.notes) == 1                      # 꺼진 뒤에는 다시 걸지 않는다
    finally:
        run.close()


def test_missing_token_file_stops_without_hammering(env):
    """토큰 파일이 없으면 `token_refused` 로 멈추고 연결을 걸지 않는다. 파일이 돌아오면 다시 시도한다."""
    calls = []

    def refuse(*a):
        calls.append(a)
        raise OSError("refused")
    env.token = None
    env.url = "https://relay.example.test/watchdog"
    env.set(True)
    c = env.start(connect=refuse)
    assert state_is(c, "token_refused"), c.status()
    t = c.ticks
    assert wait_until(lambda: c.ticks >= t + 20, 10)
    assert len(calls) <= 1 and c.status()["state"] == "token_refused"
    env.token = FAKE_TOKEN                              # 파일이 생기면 풀린다
    c.wake()
    assert wait_until(lambda: len(calls) == 1, 5)
    assert state_is(c, "down")


def test_token_file_removed_while_up_closes_link_and_stops(env):
    """산 연결 중 토큰 파일이 지워지면 연결을 닫고 `token_refused` 로 멈춘다 — 콘솔 화면은 그대로다."""
    fs, c, link = env.up()
    env.token = None
    assert link.closed.wait(5)
    assert state_is(c, "token_refused"), c.status()
    n = fs.attempts
    time.sleep(0.3)
    assert fs.attempts == n


def test_token_removed_right_after_up_is_still_noticed(env, monkeypatch):
    """`up` 을 알린 바로 그 순간 토큰이 지워져도 알아챈다 — 견줄 지문은 맞잡을 때 쓴 토큰의 것이다. 파일을 다시 읽어 잡으면
    지워진 뒤의 값이 기준이 되어 끝내 못 본다(이슈 #20816, 게이트에서 위 시험이 이렇게 졌다)."""
    real = relay_client.RelayClient._set

    def _set(self, state, **kw):
        real(self, state, **kw)
        if state == "up":
            env.token = None
    monkeypatch.setattr(relay_client.RelayClient, "_set", _set)
    fs = env.fake_server()
    env.set(True)
    c = env.start()
    assert fs.link().closed.wait(5)
    assert state_is(c, "token_refused"), c.status()


def test_server_401_halts_until_token_changes(env):
    fs = env.fake_server(reject=(401, "unauthorized", {}))
    env.set(True)
    c = env.start()
    assert state_is(c, "token_refused"), c.status()
    time.sleep(0.3)
    assert fs.attempts == 1
    env.token = "wdc_other"
    c.wake()
    assert wait_until(lambda: fs.attempts == 2, 5)


def test_server_426_halts_for_good(env):
    fs = env.fake_server(reject=(426, "upgrade_required", {}))
    env.set(True)
    c = env.start()
    assert state_is(c, "upgrade"), c.status()
    env.token = "wdc_other"
    env.set(False)
    env.set(True)
    c.wake()
    time.sleep(0.3)
    assert fs.attempts == 1 and c.status()["state"] == "upgrade"


def test_server_426_state_returns_after_off_and_on(env):
    """426 으로 멈춘 채 껐다 켜면 상태와 까닭 글이 `upgrade` 로 돌아온다 — 새 연결은 걸지 않는다(이슈 #20123)."""
    fs = env.fake_server(reject=(426, "upgrade_required", {}))
    env.set(True)
    c = env.start()
    assert state_is(c, "upgrade"), c.status()
    reason = c.status()["reason"]
    assert reason
    env.set(False)
    c.wake()
    assert state_is(c, "off"), c.status()               # 중계 스레드가 꺼짐을 실제로 본 뒤에 켠다
    assert c.status()["reason"] == ""
    env.set(True)
    c.wake()
    assert state_is(c, "upgrade"), c.status()
    assert c.status()["reason"] == reason
    t = c.ticks
    assert wait_until(lambda: c.ticks >= t + 5, 5)
    assert fs.attempts == 1 and c.status()["state"] == "upgrade"


def test_taken_shows_holder(env):
    env.fake_server(reject=(409, "relay_taken", {"label": "노트북"}))
    env.set(True)
    c = env.start(clock=Clock())
    assert state_is(c, "taken")
    assert c.status()["holder"] == "노트북"
    assert 299 <= c.status()["next_try"] - time.time() <= 301


def test_old_server_is_unsupported(env):
    env.fake_server(reject=(404, "reserved", {}))
    env.set(True)
    c = env.start(clock=Clock())
    assert state_is(c, "unsupported")


@pytest.mark.parametrize("exc", [OSError("refused"), socket.gaierror(-2, "Name or service not known"),
                                 ssl.SSLError(1, "CERTIFICATE_VERIFY_FAILED")])
def test_unreachable_keeps_console_fast(env, exc):
    """서버에 못 닿아도(이름 풀기·거절·TLS) 상태는 `down` 이고 이유에 서버 주소:443 이 있다. 콘솔 응답은 느려지지 않는다."""
    env.url = "https://relay.example.test/watchdog"
    env.set(True)
    srv = env.console_srv()
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def refuse(*a):
        raise exc
    c = env.start(srv, connect=refuse, clock=Clock())
    assert state_is(c, "down"), c.status()
    assert "relay.example.test:443" in c.status()["reason"]
    t0 = time.monotonic()
    h = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    h.request("GET", "/x")
    assert h.getresponse().status == 200
    assert time.monotonic() - t0 < 1.0
    srv.shutdown()


def test_http_scheme_only_for_loopback(env):
    """`[team] url = http://example.com` 은 잇지 않는다 — 연결 공장을 부르지 않고 `down`, 이유 「https 가 아니다」."""
    calls = []
    env.url = "http://example.com"
    env.set(True)
    c = env.start(connect=lambda *a: calls.append(a), clock=Clock())
    assert state_is(c, "down")
    assert "https 가 아니다" in c.status()["reason"]
    time.sleep(0.2)
    assert calls == []


def test_prefix_shape_checked_before_use(env):
    """작업 2 이월 — 101 의 접두 꼴이 틀리면(예: `</script>`) 판을 세우지 않고 `down`."""
    env.fake_server(prefix="/x</script>/c/alice")
    env.set(True)
    c = env.start(clock=Clock())
    assert state_is(c, "down")
    assert "101" in c.status()["reason"]
    assert env.calls == []


# ── 핸들러에 넣기 ─────────────────────────────────────────────

def test_request_reaches_handler_with_relay_prefix(env):
    fs, c, link = env.up()
    link.req(1, "/issues/3?a=1", headers=[["X-Probe", "p1"], ["Content-Length", "99"]])
    status, headers, body = link.result(1)
    assert status == 200
    # 바깥 origin(사외 링크 설계 3.2) — 서버 주소의 `scheme://netloc` 이 `RelayAddr.origin` 으로 핸들러까지 온다
    origin = fs.url                                        # `http://127.0.0.1:<포트>` — 경로가 없어 origin 그대로다
    assert body == f"hello /issues/3?a=1 prefix=/c/alice host=relay probe=p1 origin={origin}".encode()
    assert c.status()["outside_url"] == origin + "/c/alice"
    assert ["Content-Length", str(len(body))] in [list(h) for h in headers]


def test_post_body_streamed_with_window(env):
    """본문을 64 KiB 조각으로 받아 핸들러에 흘리고, 256 KiB 쓸 때마다 `WINDOW` 를 보낸다."""
    fs, c, link = env.up()
    data = b"b" * (300 * 1024)
    link.req(1, "/p", "POST", body=f"length:{len(data)}", headers=[["Content-Type", "application/octet-stream"]])
    for i in range(0, len(data), relayproto.MAX_PAYLOAD):
        link.body(1, data[i:i + relayproto.MAX_PAYLOAD])
    link.end(1)
    status, _h, body = link.result(1)
    assert (status, body) == (200, f"got {len(data)}".encode())
    assert wait_until(lambda: link.frames_of(relayproto.K_WINDOW, 1), 3)
    assert sum(struct.unpack(">I", f[2])[0] for f in link.frames_of(relayproto.K_WINDOW, 1)) >= 256 * 1024


def test_request_body_longer_than_signed_cancelled(env):
    fs, c, link = env.up()
    link.req(1, "/p", "POST", body="length:10")
    link.body(1, b"x" * 11)
    assert link.wait_cancel(1) == "bad_body"
    link.req(2, "/p", "POST", body="length:10")
    link.body(2, b"x" * 5)
    link.end(2)                                         # 서명된 길이보다 모자라게 끝났다
    assert link.wait_cancel(2) == "bad_body"


def test_stream_rejects_body_when_signed_none():
    """본문 없음(`none`)으로 서명한 스트림에 본문 조각이 오면 받지 않고, 서명된 길이를 넘거나 모자라게 끝나도 받지 않는다 —
    `feed`·`end` 가 False 면 읽기 루프가 그 스트림만 `bad_body` 로 끊는다."""
    class Stub:
        prefix = "/c/alice"
        origin = lan_origin = ""

    def stream(sid, body):
        return relay_client._Stream(Stub(), sid, {"method": "POST", "target": "/x", "headers": [], "body": body})
    made = [stream(1, "none"), stream(2, "none"), stream(3, "length:3"), stream(4, "length:3"), stream(5, "length:3")]
    try:
        none_bad, none_ok, over, short, exact = made
        assert none_bad.feed(b"x") is False              # 본문 없음인데 본문이 왔다
        assert none_ok.end() is True                     # 본문 없이 끝나는 것은 맞다
        assert over.feed(b"abcd") is False               # 서명된 길이를 넘었다
        assert short.feed(b"ab") is True and short.end() is False      # 모자라게 끝났다
        assert exact.feed(b"a") is True and exact.feed(b"bc") is True and exact.end() is True
    finally:
        for st in made:
            st.abort()


def test_cancel_frees_window_for_other_streams(env):
    """큰 응답 스트림을 `CANCEL` 하면 그 핸들러가 풀리고, 둘째 스트림은 창 때문에 막히지 않는다."""
    fs, c, link = env.up()
    link.req(1, "/big")
    def sent():
        return sum(len(f[2]) for f in link.frames_of(relayproto.RESP_BODY, 1))
    assert wait_until(lambda: sent() > relayproto.WINDOW - relayproto.MAX_PAYLOAD, 5)
    time.sleep(0.3)
    got = sent()
    assert relayproto.WINDOW - relayproto.MAX_PAYLOAD < got <= relayproto.WINDOW   # 창(512 KiB)을 다 쓰고 서 있다 — WINDOW 를 안 줬다
    assert not env.big_done.is_set()
    link.cancel(1)
    link.req(2, "/x")
    status, _h, body = link.result(2, 3)
    assert status == 200 and body.startswith(b"hello /x")
    assert env.big_done.wait(3), "취소한 스트림의 핸들러가 풀리지 않았다"


def test_big_response_flows_with_window_acks(env):
    """서버가 `WINDOW` 로 확인해 주면 창보다 큰 응답이 끝까지 흐른다."""
    fs, c, link = env.up()
    link.req(1, "/big")
    total, acked = 0, 0
    deadline = time.monotonic() + 15
    while not link.frames_of(relayproto.RESP_END, 1) and time.monotonic() < deadline:
        time.sleep(0.02)
        total = sum(len(f[2]) for f in link.frames_of(relayproto.RESP_BODY, 1))
        while total - acked >= relayproto.ACK_EVERY:
            link.chan.send(relayproto.K_WINDOW, 1, struct.pack(">I", relayproto.ACK_EVERY))
            acked += relayproto.ACK_EVERY
    assert link.frames_of(relayproto.RESP_END, 1)
    assert sum(len(f[2]) for f in link.frames_of(relayproto.RESP_BODY, 1)) == 8 * 1024 * 1024


def test_server_close_ends_streams_and_goes_down(env):
    fs, c, link = env.up()
    link.req(1, "/big")
    assert wait_until(lambda: link.frames_of(relayproto.RESP_BODY, 1), 5)
    link.close()
    assert env.big_done.wait(5)
    assert state_is(c, "down")


def _raw(port, path, headers, *, method="GET", body=b""):
    """머리를 적은 그대로 보낸다(`http.client` 는 틀린 머리를 스스로 막는다) → (소켓, 응답)."""
    s = socket.create_connection(("127.0.0.1", port), timeout=10)
    head = f"{method} {path} HTTP/1.1\r\nHost: x\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers) + "\r\n"
    s.sendall(head.encode("latin-1") + body)
    resp = http.client.HTTPResponse(s, method=method)
    resp.begin()
    return s, resp


def test_guest_cannot_close_the_owners_link(env):
    """#20059 판 4 — 진짜 콘솔 연결로 잰다. 콘솔이 거절로 셀 요청을 링크·팀원·주인이 네 번씩 보내도 연결과 주인의 SSE 가 산다."""
    from server import share
    more = threading.Event()

    class H(make_handler(env.calls, env.big_done)):
        def do_GET(self):
            if self.path != "/live":
                return super().do_GET()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"one\n")
            more.wait(60)
            self.wfile.write(b"two\n")

    run = RelayRun()
    key = "ab" * 16
    doc = [("Sec-Fetch-Site", "none"), ("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document")]

    def opened(path, headers):                        # 302 로 받는 표 주소
        s, resp = _raw(run.port, path, headers)
        assert resp.status == 302, path
        s.close()
        return resp.getheader("Location")
    try:
        run.grant(run.alice, run.tid_a)
        env.url, env.token = f"http://127.0.0.1:{run.port}", run.tok_a
        env.set(True, "alice")
        c = env.start(env.console_srv(H))
        assert state_is(c, "up") and wait_until(lambda: relay.HUB.get(run.alice))
        alice, bob = (doc + [("Cookie", run.login(u).cookie)] for u in (run.alice, run.bob))
        common = dict(key=key, path="", name="시안", days=1, now=time.time())
        link = share.add(run.conn, run.alice, kind="link", to_user=None, write=False, **common)["link"]
        share.add(run.conn, run.alice, kind="person", to_user=run.bob, write=True, **common)
        ways = [(doc, opened(f"/s/{link}/", doc)), (bob, opened(f"/c/alice/show/{key}/", bob)), (alice, "/c/alice/x")]
        conn_id = relay.HUB.get(run.alice).conn_id
        live_s, live = _raw(run.port, "/c/alice/live", alice)
        assert live.status == 200 and live.read1(100) == b"one\n"
        got = {}
        for i, (headers, path) in enumerate(ways):
            for bad in (("X(y", "1"), ("X-A", "1\r\n 2"), ("X-A", "a\0b"), ("Content-Length", "1000000000000")):
                for _ in range(4):
                    s, resp = _raw(run.port, path, headers + [bad])
                    got.setdefault((i, bad), []).append(resp.status)
                    s.close()
        assert c.status()["state"] == "up" and relay.HUB.get(run.alice).conn_id == conn_id, env.logs
        assert got == {(i, bad): [413 if bad[0] == "Content-Length" else 400] * 4 for i, bad in got} and len(got) == 12
        assert env.calls == [] and not [ln for ln in env.logs if "거절" in ln or "닫혔다" in ln]
        for headers, path in ways:                    # 닮은 보통 요청 — 긴 머리, 그리고 쓰기 공유와 주인의 올리기
            s, resp = _raw(run.port, path, headers + [("X-Probe", "v" * 30000)])
            assert resp.status == 200 and b"probe=" + b"v" * 30000 in resp.read(), path
            s.close()
        big = b"z" * 300000
        for headers, path in ((bob, ways[1][1] + "up"), (alice, "/c/alice/up")):
            h = [headers[-1], ("Sec-Fetch-Site", "none"), ("Sec-Fetch-Dest", "empty"), ("Content-Length", str(len(big)))]
            s, resp = _raw(run.port, path, h, method="POST", body=big)
            assert (resp.status, resp.read()) == (200, b"got 300000"), path
            s.close()
        more.set()
        assert live.read() == b"two\n"                # 주인의 SSE 는 처음 그 연결 그대로다
        live_s.close()
    finally:
        more.set()
        run.close()


# ── 콘솔 로그와 접두 ──────────────────────────────────────────

def test_relay_request_logged_with_via(env, tmp_path, monkeypatch):
    """중계 요청은 ops.log 줄 끝에 ` via=relay` 가 붙고 줄 머리는 그대로다(`menu_days.read_days` 가 그 머리를 센다)."""
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    srv = env.console_srv(console.Handler)
    fs = env.fake_server()
    env.set(True)
    env.start(srv)
    link = fs.link()
    link.req(1, "/favicon.ico")
    assert link.result(1)[0] == 200
    # 줄은 응답을 보낸 뒤 처리 스레드가 적는다 — 기다려야 선다(이슈 #20143)
    wait_until(lambda: log.exists() and "/favicon.ico" in log.read_text())
    lines = [ln for ln in log.read_text().splitlines() if "/favicon.ico" in ln]
    assert len(lines) == 1
    assert lines[0].endswith("hdr_token=N -> 200 via=relay"), lines[0]
    import re
    assert re.match(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d GET /favicon\.ico hdr_token=N -> 200", lines[0])


def test_home_page_over_relay_counts_portal_as_outside(env, monkeypatch):
    """첫 화면(이슈 #20025) — 사외 길에서 포털 「열기」(같은 출처, 접두 밖 Referer)와 폰 바로가기(`cross-site`)는 바깥에서 연 것이고,
    접두 안 화면에서 연 `/` 도 이제 첫 화면으로 간다 — 「지금」을 이슈로 합쳐 `/` 는 늘 302 다(#20145 판 2)."""
    monkeypatch.setattr(console.ui, "home_path", lambda: "/issues")
    srv = env.console_srv(console.Handler)
    fs = env.fake_server()
    env.set(True)
    env.start(srv)
    link = fs.link()
    nav = [("Sec-Fetch-Mode", "navigate")]
    cases = ((1, [("Sec-Fetch-Site", "same-origin"), ("Referer", fs.url + "/")], 302),
             (3, [("Sec-Fetch-Site", "cross-site")], 302),
             (5, [("Sec-Fetch-Site", "same-origin"), ("Referer", fs.url + link.prefix + "/issues")], 302))
    for sid, hdr, want in cases:
        link.req(sid, "/", headers=nav + hdr)
        st, heads, _b = link.result(sid, 15.0)
        assert st == want, hdr
        if want == 302:
            assert dict((k.lower(), v) for k, v in heads)["location"] == link.prefix + "/issues"


def test_direct_request_cannot_claim_relay(env, tmp_path, monkeypatch):
    """A10 — 네트워크로 온 요청은 `X-Watchdog-Relay-*` 를 실어도 아무것도 얻지 못한다(응답에 접두가 없고 로그에 via 가 없다)."""
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    srv = env.console_srv(console.Handler)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    h = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=20)
    hdr = {"X-Watchdog-Relay-Prefix": "/evil", "X-Watchdog-Relay-Via": "relay", "X-Watchdog-Token": "tok"}
    for path in ("/favicon.ico", "/"):
        h.request("GET", path, headers=hdr)
        r = h.getresponse()
        body = r.read()
        want = 302 if path == "/" else 200                  # `/` 는 첫 화면으로 302 다(#20145 판 2) — 넘겨 보내는 곳에도 접두가 없다
        assert r.status == want and b"/evil" not in body and "/evil" not in (r.getheader("Location") or ""), path
        h = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=20)
    text = log.read_text()
    assert "GET /favicon.ico" in text and "via=relay" not in text
    srv.shutdown()


# ── 사내 주소·요청 출처(이슈 #20219 판 2) ───────────────────

def _put_lan(env, value):
    conn = tracker.connect(env.db)
    try:
        tracker.setting_set(conn, relay_client.K_LAN, value)
    finally:
        conn.close()


def test_connect_sends_direct_address(env, monkeypatch):
    """연결 요청에 콘솔의 직접 주소(`OPS_SVC_BASE`, 끝 `/` 뗀 값)를 싣는다."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://198.51.100.8:8097/")
    fs, _c, _link = env.up()
    _first, hdrs = fs.requests[-1]
    assert hdrs[relayproto.H_DIRECT.lower()] == "https://198.51.100.8:8097"


def test_connect_omits_bad_direct_address(env, monkeypatch):
    """직접 주소가 받을 수 없는 꼴이면 머리 줄을 싣지 않는다."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", "javascript:x")
    fs, _c, _link = env.up()
    _first, hdrs = fs.requests[-1]
    assert relayproto.H_DIRECT.lower() not in hdrs


def test_lan_header_reaches_setting_and_origin(env):
    """101 의 사내 주소는 `team.lan_url` 에 남고, 요청 출처가 이 연결의 도메인·사내 출처일 때만 그 값을 쓴다."""
    fs, _c, link = env.up(lan="http://lan.test/watchdog")
    assert env.get(relay_client.K_LAN) == "http://lan.test/watchdog"
    for sid, sent, want in ((1, "http://lan.test", "http://lan.test"),
                            (2, "https://evil.example", fs.url),
                            (3, None, fs.url)):
        link.req(sid, "/o", headers=[[relayproto.H_ORIGIN, sent]] if sent else [])
        status, _h, body = link.result(sid)
        assert status == 200 and body.endswith(f"origin={want}".encode()), body


def test_old_server_clears_lan_and_is_not_trusted_for_it(env):
    """옛 서버(101 에 사내 주소 머리 없음 — 되돌린 서버 포함) — 「사내 주소가 없다」로 읽어 `team.lan_url` 을 지우고, 그 출처를
    이 연결에서는 믿지 않는다."""
    _put_lan(env, "https://192.0.2.143/watchdog")
    fs, _c, link = env.up()
    link.req(1, "/o", headers=[[relayproto.H_ORIGIN, "https://192.0.2.143"]])
    assert link.result(1)[2].endswith(f"origin={fs.url}".encode())
    assert env.get(relay_client.K_LAN) == ""


def test_empty_lan_header_clears_lan(env):
    """101 의 사내 주소 머리가 빈 값 — 서버가 사내 주소를 비웠다(되돌리기). `team.lan_url` 을 지운다."""
    _put_lan(env, "https://192.0.2.143/watchdog")
    env.up(lan="")
    assert env.get(relay_client.K_LAN) == ""


def test_malformed_lan_header_keeps_lan(env):
    """비지 않았지만 꼴이 틀린 사내 주소 머리 — 칸을 건드리지 않는다."""
    _put_lan(env, "https://192.0.2.143/watchdog")
    env.up(lan="javascript:x")
    assert env.get(relay_client.K_LAN) == "https://192.0.2.143/watchdog"


def _lan_row(env):
    conn = tracker.connect(env.db)
    try:
        return conn.execute("SELECT value FROM setting WHERE key=?", (relay_client.K_LAN,)).fetchone()
    finally:
        conn.close()


def test_remember_lan_writes_only_on_change(env, monkeypatch):
    """바뀔 때만 쓰고, 꼴이 틀린 값은 아무것도 안 하고, 빈 값·없는 값은 칸을 지운다."""
    writes, real = [], tracker.setting_set
    monkeypatch.setattr(tracker, "setting_set", lambda conn, k, v: (writes.append(k), real(conn, k, v)))
    relay_client._remember_lan("https://192.0.2.143/watchdog")
    relay_client._remember_lan("https://192.0.2.143/watchdog/")
    relay_client._remember_lan("javascript:x")
    assert writes == [relay_client.K_LAN]
    assert relay_client.lan_url() == "https://192.0.2.143/watchdog"
    relay_client._remember_lan("")
    assert _lan_row(env) is None
    relay_client._remember_lan("https://192.0.2.143/watchdog")
    relay_client._remember_lan(None)
    assert _lan_row(env) is None
    assert writes == [relay_client.K_LAN, relay_client.K_LAN]


def test_remember_lan_clear_is_noop_when_already_empty(env, monkeypatch):
    """칸이 이미 비었으면 지우러 DB 를 쓰기로 열지 않는다."""
    opened = []
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: opened.append(a) or 1 / 0)
    relay_client._remember_lan("")
    relay_client._remember_lan(None)
    assert opened == []


def test_remember_lan_clear_swallows_db_error(env, monkeypatch):
    """지우다 DB 오류가 나도 던지지 않는다 — 연결을 막지 않는다."""
    _put_lan(env, "https://192.0.2.143/watchdog")

    def boom(*a, **k):
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(tracker, "connect", boom)
    relay_client._remember_lan("")
    assert relay_client.lan_url() == "https://192.0.2.143/watchdog"


def test_lan_url_reads_given_conn_and_unopenable_db(env, monkeypatch, tmp_path):
    """`conn` 을 주면 그 연결로 읽고, DB 를 못 열면 읽기는 빈 값·쓰기는 던지지 않는다."""
    _put_lan(env, "https://192.0.2.143/watchdog")
    conn = tracker.connect(env.db)
    try:
        assert relay_client.lan_url(conn) == "https://192.0.2.143/watchdog"
    finally:
        conn.close()
    bad = tmp_path / "is-a-dir"
    bad.mkdir()
    monkeypatch.setattr(relay_client, "_db_path", lambda: str(bad))   # 디렉터리 — sqlite 가 열지 못한다
    assert relay_client.lan_url() == ""
    relay_client._remember_lan("https://192.0.2.143/x")


# ── 구조 그물 ─────────────────────────────────────────────────

def test_no_bind_or_listen():
    """B6 — 중계 클라이언트는 포트를 열지 않는다: 소스에 `.bind(`·`.listen(` 호출이 없다."""
    tree = ast.parse((WD / "relay_client.py").read_text(encoding="utf-8"))
    hits = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr in ("bind", "listen")]
    assert hits == []


def test_token_hash_is_the_server_hash():
    """F11(b) — 열쇠 밑감은 `relayproto.token_hash` 한 벌이고 서버의 `conntoken.token_hash` 와 같은 값이다."""
    for tok in ("wdc_abc", "wdc_한글토큰", ""):
        assert relayproto.token_hash(tok) == conntoken.token_hash(tok)


def test_outside_base(env):
    """`[team] url` + `/c/` + 주인 아이디 소문자 — 둘 중 하나라도 없으면 빈 값."""
    env.url = "https://h/watchdog/"
    env.set(True, "Alice")
    assert relay_client.outside_base() == "https://h/watchdog/c/alice"
    conn = tracker.connect(env.db)
    try:
        assert relay_client.outside_base(conn) == "https://h/watchdog/c/alice"
    finally:
        conn.close()
    env.set(True, "")
    assert relay_client.outside_base() == ""
    env.set(True, "Alice")
    env.url = ""
    assert relay_client.outside_base() == ""


def test_status_shape_when_off(env):
    c = env.start(connect=lambda *a: None)
    s = c.status()
    assert set(s) == {"state", "since", "outside_url", "reason", "next_try", "holder"}
    assert s["state"] in relay_client.STATES


def test_origin_drops_userinfo():
    """바깥 origin 은 호스트·포트로 짓는다 — 서버 주소에 사용자 정보가 섞여도 응답 글로 새지 않는다."""
    import urllib.parse
    userinfo = "u" + ":" + "pw" + "@"        # 글자로 이어 쓰면 비밀값 가리개가 커밋본을 가린다 — 조각으로 짓는다
    assert relay_client._origin(urllib.parse.urlsplit("https://" + userinfo + "h.example:8443/watchdog")) == "https://h.example:8443"
    assert relay_client._origin(urllib.parse.urlsplit("https://h.example/watchdog")) == "https://h.example"
    assert relay_client._origin(urllib.parse.urlsplit("http://[::1]:9/x")) == "http://[::1]:9"


# ── 이름 잇기 실패 시 사내 IP 다이얼(이슈 #20219 판 2) ───────────

class _FakeCtx:
    def __init__(self):
        self.names = []

    def set_alpn_protocols(self, protos):
        pass

    def wrap_socket(self, raw, server_hostname):
        self.names.append(server_hostname)
        return raw


class _FakeRaw:
    def __init__(self, addr):
        self.addr = addr

    def setsockopt(self, *a):
        pass

    def settimeout(self, t):
        pass

    def close(self):
        pass


def _fake_net(monkeypatch, failing):
    dials, ctx = [], _FakeCtx()

    def create(addr, timeout=None, *a):
        dials.append(addr)
        if addr[0] in failing:
            raise socket.gaierror(-2, "Name or service not known")
        return _FakeRaw(addr)
    monkeypatch.setattr(relay_client.socket, "create_connection", create)
    monkeypatch.setattr(relay_client.ssl, "create_default_context", lambda: ctx)
    return dials, ctx


def test_name_failure_dials_lan_ip_and_checks_the_domain_name(env, monkeypatch):
    _put_lan(env, "https://192.0.2.143/watchdog")
    dials, ctx = _fake_net(monkeypatch, {"team.example.com"})
    raw = relay_client._default_connect("https", "team.example.com", 443)
    assert dials == [("team.example.com", 443), ("192.0.2.143", 443)]
    assert raw.addr == ("192.0.2.143", 443) and ctx.names == ["team.example.com"]


def test_no_fallback_without_lan_or_on_plain_http(env, monkeypatch):
    dials, _ctx = _fake_net(monkeypatch, {"team.example.com", "127.0.0.1"})
    with pytest.raises(socket.gaierror):
        relay_client._default_connect("https", "team.example.com", 443)      # 사내 주소를 모른다
    _put_lan(env, "https://192.0.2.143/watchdog")
    with pytest.raises(OSError):
        relay_client._default_connect("http", "127.0.0.1", 8098)              # 루프백 시험 길은 물러서지 않는다
    assert all(a[0] != "192.0.2.143" for a in dials)


def test_tls_failure_does_not_fall_back(env, monkeypatch):
    _put_lan(env, "https://192.0.2.143/watchdog")
    dials, ctx = _fake_net(monkeypatch, set())

    def refuse(raw, server_hostname):
        raise ssl.SSLCertVerificationError("인증서 이름이 다르다")
    ctx.wrap_socket = refuse
    with pytest.raises(ssl.SSLError):
        relay_client._default_connect("https", "team.example.com", 443)
    assert dials == [("team.example.com", 443)]


# ── /lan-login 의 코드 받기도 같은 물러서기(이슈 #20219 판 2 최종 리뷰 I1) ───────────

def test_teamapi_https_falls_back_to_lan_ip_with_the_domain_name(env, monkeypatch):
    """`teamapi` 의 https 연결(콘솔 `/lan-login` 이 `POST /login-code` 를 부르는 길)도 도메인 TCP 가 안 닿으면 사내 IP 로
    맺고, TLS 이름은 도메인으로 확인한다 — 중계(`_default_connect`)와 같은 한 자리(`teamapi.dial`)다."""
    _put_lan(env, "https://192.0.2.143/watchdog")
    dials, ctx = _fake_net(monkeypatch, {"team.example.com"})
    conn = teamapi._HTTPSConnection("team.example.com", 443, context=ctx, timeout=5)
    conn.connect()
    assert dials == [("team.example.com", 443), ("192.0.2.143", 443)]
    assert conn.sock.addr == ("192.0.2.143", 443) and ctx.names == ["team.example.com"]


def test_teamapi_tls_failure_and_plain_http_do_not_fall_back(env, monkeypatch):
    _put_lan(env, "https://192.0.2.143/watchdog")
    dials, ctx = _fake_net(monkeypatch, {"127.0.0.1"})

    def refuse(raw, server_hostname):
        raise ssl.SSLCertVerificationError("인증서 이름이 다르다")
    ctx.wrap_socket = refuse
    with pytest.raises(ssl.SSLError):
        teamapi._HTTPSConnection("team.example.com", 443, context=ctx, timeout=5).connect()
    with pytest.raises(OSError):
        teamapi._HTTPConnection("127.0.0.1", 8098, timeout=5).connect()
    assert dials == [("team.example.com", 443), ("127.0.0.1", 8098)]


def test_teamapi_proxy_tunnel_does_not_fall_back(env, monkeypatch):
    """프록시 터널이면 맺는 곳이 프록시다 — 사내 IP 로 물러서지 않는다."""
    _put_lan(env, "https://192.0.2.143/watchdog")
    dials, ctx = _fake_net(monkeypatch, {"proxy.example.com"})
    conn = teamapi._HTTPSConnection("proxy.example.com", 3128, context=ctx, timeout=5)
    conn.set_tunnel("team.example.com", 443)
    with pytest.raises(socket.gaierror):
        conn.connect()
    assert dials == [("proxy.example.com", 3128)]


def test_lan_login_code_call_dials_lan_ip_and_keeps_the_first_error(env, monkeypatch):
    """끝까지 잇는다 — 도메인이 안 풀리면 `lan_login_target` 의 `teamapi.call` 이 사내 IP 로 한 번 더 맺고, 그것도 안 닿으면
    처음 오류(이름 풀기)를 담은 502 다."""
    _put_lan(env, "https://192.0.2.143/watchdog")
    dials = []

    def create(addr, timeout=None, *a):
        dials.append(addr)
        if addr[0] == "team.example.com":
            raise socket.gaierror(-2, "Name or service not known")
        raise ConnectionRefusedError(111, "Connection refused")
    monkeypatch.setattr(socket, "create_connection", create)
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example.com/watchdog")
    code, text = relay_client.lan_login_target("s" * 43, "/c/alice/")
    assert dials == [("team.example.com", 443), ("192.0.2.143", 443)]
    assert code == 502 and "Name or service not known" in text
