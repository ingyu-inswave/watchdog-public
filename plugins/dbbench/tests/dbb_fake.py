"""다리 시험 대역(이슈 #20183 설계 10.1) — `DbBridge.java` 와 같은 한 줄 JSON 프로토콜을 말하는 Popen 꼴 가짜. JVM 을 띄우지 않는다."""
import json
import os
import subprocess
import threading

import dbb_bridge


def ok(req, **result) -> dict:
    return {"id": req["id"], "ok": True, "result": result, "tx_pending": False}


def fail(req, message, **extra) -> dict:
    return {"id": req["id"], "ok": False, "error": {"message": message, **extra}, "tx_pending": False}


def default_handler(req) -> list:
    if req.get("op") == "ping":
        return [(0, ok(req, version=dbb_bridge.BRIDGE_VERSION, java="fake"))]
    return [(0, ok(req))]


class FakeProc:
    """Popen 꼴 대역. 요청 줄마다 handler(req) 를 불러 [(지연 초, 응답 dict 또는 bytes 줄)] 을 받아 그 차례로 쓴다.
    `requests` 에 받은 요청 dict 를 쌓는다. `stderr_lines(lines)` 로 stderr 에 쓰고, `die()` 로 stdout 을 닫는다.

    handler 는 막지 않는다 — 지연이 있는 답은 `threading.Timer` 로 쓰고 지연 0 은 받은 차례대로 바로 쓴다.
    답을 미루려면 빈 목록을 돌려주고 미룬 답을 뒤 요청의 결과로 함께 낸다. `ping` 은 handler 와 상관없이
    `default_handler` 가 답한다(`answer_ping=False` 면 답하지 않는다 — 준비 시한 시험용). stdin 이 닫히면 다리처럼 끝난다.
    """

    def __init__(self, handler=None, *, answer_ping=True):
        self.handler = handler or default_handler
        self.answer_ping = answer_ping
        self.requests = []
        self.stdin_closed = False
        self.returncode = None
        self._exited = threading.Event()
        self._wlock = threading.Lock()
        in_r, in_w = os.pipe()
        out_r, out_w = os.pipe()
        err_r, err_w = os.pipe()
        self.stdin = os.fdopen(in_w, "wb", buffering=0)
        self.stdout = os.fdopen(out_r, "rb")
        self.stderr = os.fdopen(err_r, "rb")
        self._in = os.fdopen(in_r, "rb")
        self._out = os.fdopen(out_w, "wb", buffering=0)
        self._err = os.fdopen(err_w, "wb", buffering=0)
        threading.Thread(target=self._serve, daemon=True, name="dbb-fake").start()

    # ------------------------------------------------------------ 다리 흉내

    def _serve(self):
        try:
            for line in self._in:
                req = json.loads(line)
                self.requests.append(req)
                if req.get("op") == "ping":
                    out = default_handler(req) if self.answer_ping else []
                else:
                    out = self.handler(req) or []
                for delay, msg in out:
                    if delay:
                        t = threading.Timer(delay, self._write, (msg,))
                        t.daemon = True
                        t.start()
                    else:
                        self._write(msg)
        except (OSError, ValueError):
            pass
        self.stdin_closed = True
        self._close(self._in)
        self._finish(0)

    def _write(self, msg):
        data = msg if isinstance(msg, bytes) else (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
        with self._wlock:
            try:
                self._out.write(data)
            except (OSError, ValueError):
                pass

    def stderr_lines(self, lines):
        try:
            self._err.write(("\n".join(lines) + "\n").encode("utf-8"))
        except (OSError, ValueError):
            pass

    def die(self):
        """stdout 을 닫고 끝난 프로세스가 된다(드라이버 결함·OOM 흉내)."""
        self._finish(1)

    def _finish(self, code):
        with self._wlock:
            if self.returncode is None:
                self.returncode = code
            self._close(self._out)
            self._close(self._err)
        self._exited.set()

    @staticmethod
    def _close(f):
        try:
            f.close()
        except (OSError, ValueError):
            pass

    # ------------------------------------------------------------ Popen 꼴

    def poll(self):
        return self.returncode

    def kill(self):
        self._finish(-9)

    def wait(self, timeout=None):
        if not self._exited.wait(timeout):
            raise subprocess.TimeoutExpired("fake-bridge", timeout)
        return self.returncode


class FakeTunnels:
    """`dbb_tunnel.Tunnels` 대역 — ssh 를 띄우지 않는다. `ensure` 는 `calls` 에 `(target, host, port)` 를 쌓고
    `port` 를 돌려준다(`error` 를 주면 그것을 던진다). `closed` 는 `close_all` 횟수다."""

    def __init__(self, port=41234):
        self.port = port
        self.calls = []
        self.error = None
        self.closed = 0

    def ensure(self, target, host, port):
        self.calls.append((target, host, int(port)))
        if self.error is not None:
            raise self.error
        return self.port

    def close_all(self):
        self.closed += 1
