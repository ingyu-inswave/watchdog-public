"""사외 길 서버 시험 도우미(이슈 #2294 판 F 작업 4) — 임시 서버 DB 위에 서버를 루프백 빈 포트에 띄우고, 콘솔 자리를 흉내 내는
`FakeConsole` 로 `GET /relay/v1/connect` 를 보낸다.

`RelayRun` 은 사람 둘(alice·bob, 각자 연결 토큰 하나 — `tok_a`·`tid_a`, `tok_b`·`tid_b`)을 깔고 서버 스위치를 켜 둔다
(`enabled=False` 면 끈 채로). DB 는 루트 conftest 가 시험마다 돌린 임시 `tracker.DB_PATH` 다. 네트워크는 루프백뿐이다."""
import http.client
import json
import socket
import struct
import threading
import time
import urllib.parse

import release
import relayproto
import tracker

from server import app, conntoken, db, people_srv, relay, webauth


def wait_until(pred, timeout=5.0, step=0.02):
    """`pred()` 가 참이 될 때까지 기다린다 → 마지막 값."""
    end = time.monotonic() + timeout
    while True:
        v = pred()
        if v or time.monotonic() >= end:
            return v
        time.sleep(step)


class Client:
    """포털 쿠키 세션으로 부르는 작은 HTTP 손님(`test_server_portal.Client` 와 같은 꼴 — 시험 파일을 싣지 않으려고 따로 둔다)."""

    def __init__(self, port, cookie="", csrf=""):
        self.port, self.cookie, self.csrf = port, cookie, csrf

    def req(self, method, path, form=None, *, csrf=True, headers=None):
        h = dict(headers or {})
        if self.cookie:
            h["Cookie"] = self.cookie
        body = None
        if form is not None:
            f = dict(form)
            if csrf and self.csrf:
                f.setdefault("token", self.csrf)
            body = urllib.parse.urlencode(f).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            return r.status, r, r.read().decode("utf-8", "replace")
        finally:
            c.close()

    def get(self, path, **kw):
        return self.req("GET", path, **kw)

    def post(self, path, form, **kw):
        return self.req("POST", path, form, **kw)


class RelayRun:
    def __init__(self, tmp=None, *, enabled=True):
        relay.reset_for_tests()
        self.relay = relay
        self.conn = db.connect()
        db.init(self.conn)
        self.alice = people_srv.add(self.conn, "alice", name="Alice")["id"]
        self.bob = people_srv.add(self.conn, "bob", name="Bob")["id"]
        self.tid_a, self.tok_a = conntoken.issue(self.conn, self.alice, "타워")
        self.tid_b, self.tok_b = conntoken.issue(self.conn, self.bob, "노트북")
        if enabled:
            self.set_enabled(True)
        self.srv = app.make_server("127.0.0.1", 0, base="")
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.consoles = []

    def set_enabled(self, on):
        tracker.setting_set(self.conn, "relay.enabled", "1" if on else "0")
        relay._invalidate_enabled()

    def grant(self, user, token_id):
        return relay.grant(self.conn, user, token_id)

    def grant_rows(self):
        return [dict(r) for r in self.conn.execute("SELECT user_id, token_id FROM relay_grant ORDER BY user_id")]

    def login(self, user):
        with db.tx(self.conn):
            cookie, csrf = webauth.login_start(self.conn, user, ip="127.0.0.1", ua="t")
        return Client(self.port, f"{webauth.COOKIE}={cookie}", csrf)

    def console(self, token, **kw):
        c = FakeConsole(self, token, **kw)
        self.consoles.append(c)
        return c

    def close(self):
        for c in self.consoles:
            c.close()
        relay.reset_for_tests()
        self.srv.shutdown()
        self.srv.server_close()
        self.conn.close()


class FakeConsole:
    """콘솔 자리 — `relayproto` 로 `GET /relay/v1/connect` 를 보내 응답을 읽는다.

    `.status`·`.headers`(받은 이름 그대로)·`.raw_status_line`·`.body`(JSON 이면 사전). 101 이면 `.chan`(클라이언트 쪽
    `relayproto.Channel`)과 `.key`(서명 열쇠) 가 서고, 읽기 스레드가 받은 프레임을 `.frames` 에 모은다. `silent=True` 면
    읽기 스레드를 두지 않는다(ping 에 답하지 않는 죽은 PC). 101 이면 서버가 그 연결을 허브에 낼 때까지 기다린 뒤 돌아온다
    (`_wait_served`) — 만든 바로 다음 줄에서 `relay.HUB.get` 을 봐도 된다.

    `serve(fn)` 은 `REQ` 마다 `fn(console, stream, req_dict)` 를 **스레드 하나씩 따로** 부른다(읽기 스레드는 그 사이 본문 프레임을
    계속 받는다). 받은 요청 본문은 `body_of(stream)`·`ended(stream)` 로 본다. `auto_window`(기본 참)면 받은 `REQ_BODY` 를
    256 KiB 마다 `WINDOW` 로 확인한다 — 끄면 `give_window` 로 손수 연다. 답은 `respond(...)`·`verifies(...)` 가 돕는다."""

    def __init__(self, run, token, *, nonce=None, ws_key=None, ws_version="13", version=True, headers=None,
                 silent=False, upgrade=True):
        self.run, self.token = run, token
        self.frames = []
        self.closed = threading.Event()
        self.closed_exc = None
        self.chan = None
        self.key = None
        self.on_req = None
        self.auto_window = True
        self.req_body = {}
        self.req_end = set()
        self._pend = {}
        self._lock = threading.Lock()
        self.nonce = nonce if nonce is not None else relayproto.nonce_hex(16)
        lines = ["GET /relay/v1/connect HTTP/1.1", f"Host: 127.0.0.1:{run.port}"]
        if upgrade:
            lines += ["Upgrade: websocket", "Connection: Upgrade"]
        lines += [f"Sec-WebSocket-Key: {ws_key if ws_key is not None else relayproto.ws_key()}",
                  f"Sec-WebSocket-Version: {ws_version}", f"X-Watchdog-Relay-Nonce: {self.nonce}"]
        if token:
            lines.append(f"Authorization: Bearer {token}")
        if version:
            lines.append(f"X-Watchdog-Version: {release.compat()}.{release.number()}")
        lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
        self.sock = socket.create_connection(("127.0.0.1", run.port), timeout=10)
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("utf-8"))
        head = self._read_head()
        first, *rest = head.split(b"\r\n")
        self.raw_status_line = first
        self.status = int(first.split()[1])
        self.headers = {}
        for ln in rest:
            k, _, v = ln.decode("utf-8").partition(":")
            self.headers[k.strip()] = v.strip()
        self.body = None
        if self.status == 101:
            self.sock.settimeout(None)
            self.chan = relayproto.Channel(self.sock, client=True)
            self.key = relayproto.conn_key(relayproto.token_hash(token), self.headers["X-Watchdog-Relay-Conn"],
                                           self.headers["X-Watchdog-Relay-Nonce"], self.nonce)
            if not silent:
                threading.Thread(target=self._reader, daemon=True).start()
            self._wait_served()
        else:
            n = int(self.headers.get("Content-Length") or 0)
            raw = b""
            while len(raw) < n:
                got = self.sock.recv(n - len(raw))
                if not got:
                    break
                raw += got
            try:
                self.body = json.loads(raw)
            except ValueError:
                self.body = raw
            self.sock.close()

    def _read_head(self):
        buf = b""
        while not buf.endswith(b"\r\n\r\n"):
            ch = self.sock.recv(1)
            if not ch:
                raise AssertionError(f"머리를 다 받기 전에 끊겼다: {buf!r}")
            buf += ch
        return buf[:-4]

    def _wait_served(self):
        """서버는 101 을 다 쓴 **뒤에** `mark_upgraded` 를 부르고 `HUB.get` 은 그 전까지 None 이다. 콘솔이 101 을 본 순간은 그 틈일
        수 있다(부하가 걸리면 열에 두세 번, 이슈 #20130). 101 을 쓰는 사이 닫힌 연결은 기다리지 않는다."""
        cid = self.headers["X-Watchdog-Relay-Conn"]

        def settled():
            with relay.HUB._lock:
                links = list(relay.HUB._links.values())
            return all(ln.upgraded or ln.closed for ln in links if ln.conn_id == cid)
        wait_until(settled, step=0.002)

    def _reader(self):
        try:
            while True:
                fr = self.chan.recv()
                kind, sid, payload = fr
                with self._lock:
                    self.frames.append(fr)
                    if kind == relayproto.REQ_BODY:
                        self.req_body[sid] = self.req_body.get(sid, b"") + payload
                    elif kind == relayproto.REQ_END:
                        self.req_end.add(sid)
                if kind == relayproto.REQ_BODY and self.auto_window:
                    self._ack(sid, len(payload))
                if kind == relayproto.REQ and self.on_req is not None:
                    threading.Thread(target=self.on_req, args=(self, sid, json.loads(payload)), daemon=True).start()
        except relayproto.Closed as e:
            self.closed_exc = e
        except Exception as e:  # noqa: BLE001 — 시험 읽기 스레드는 이유를 남기고 끝낸다
            self.closed_exc = e
        finally:
            self.closed.set()

    def serve(self, fn):
        self.on_req = fn

    def _ack(self, sid, n):
        with self._lock:
            self._pend[sid] = self._pend.get(sid, 0) + n
            give = self._pend[sid] if self._pend[sid] >= relayproto.ACK_EVERY else 0
            if give:
                self._pend[sid] = 0
        if give:
            self.give_window(sid, give)

    def give_window(self, sid, n):
        self.chan.send(relayproto.K_WINDOW, sid, struct.pack(">I", n))

    def body_of(self, sid):
        with self._lock:
            return self.req_body.get(sid, b"")

    def ended(self, sid):
        with self._lock:
            return sid in self.req_end

    def respond(self, sid, status=200, headers=(), body=b"", *, chunks=None, end=True):
        """`RESP_HEAD` → 본문 조각 → `RESP_END`. `chunks` 가 있으면 조각별로, 없으면 `body` 한 조각."""
        head = {"status": status, "reason": "", "headers": [list(h) for h in headers]}
        self.chan.send(relayproto.RESP_HEAD, sid, json.dumps(head).encode("utf-8"))
        for c in (chunks if chunks is not None else ([body] if body else [])):
            self.chan.send(relayproto.RESP_BODY, sid, c)
        if end:
            self.chan.send(relayproto.RESP_END, sid)

    def verifies(self, sid, req):
        """받은 `REQ` 의 서명이 이 연결 열쇠로 맞나."""
        return relayproto.verify(self.key, req["sig"], conn_id=self.headers["X-Watchdog-Relay-Conn"], stream=sid,
                                 method=req["method"], target=req["target"], user_id=req["user_id"],
                                 login=req["login"], prefix=req["prefix"], body=req["body"], headers=req["headers"])

    def frames_of(self, kind):
        with self._lock:
            return [f for f in self.frames if f[0] == kind]

    def wait_closed(self, timeout=3.0):
        """서버가 닫을 때까지(읽기 스레드가 `Closed` 를 만날 때까지) 기다린다 → 닫혔나."""
        return self.closed.wait(timeout)

    def send(self, kind, stream, payload=b""):
        self.chan.send(kind, stream, payload)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass
