"""콘솔 쪽의 엔진 손잡이(이슈 #20871) — 엔진을 띄우고, 유닉스 소켓으로 붙고, 틀을 주고받는다. 통화의 뜻은 모른다(그것은 `call_room`).

- 부르는 쪽을 세우지 않는다. 보내기는 줄에 세우고 쓰는 스레드가 내보낸다 — 엔진이 멎어도 소리를 올리는 요청과 통화 방이 함께 멎지 않는다.
- 접속은 통화가 끝나도 쥐고 있다가 다음 통화가 이어 쓴다. 엔진은 통화가 없으면 5분 뒤 스스로 끝나고, 그러면 다음 `open` 이 다시 띄운다.
- 사건은 `on_event(머리, 바이트)` 로 온다. 엔진은 사건마다 그 접속의 몇째 `open` 의 것인지(`call`) 적고, 지금 통화의 것이 아니면 버린다 —
  끝내고 바로 새로 걸면 엔진이 `close` 를 읽기 전에 보낸 앞 통화의 말이 새 통화를 연 뒤에 온다. 엔진을 잃으면 `{"t": "gone", "why"}` 가 `open` 마다 한 번만 온다(엔진이 보낸 `bad` 도 이것으로 바꾼다).
- 오간 글과 소리는 로그에 남기지 않는다."""
import collections
import os
import socket
import struct
import subprocess
import sys
import threading
import time

import call_engine
import call_wire
import config
import wdhome

UNIT = config.unit_name("watchdog-call")      # 이름 있는 벌은 접미(이슈 #20204)
BRING = 15.0          # 띄우고 이만큼 안에 소켓이 안 열리면 진 것이다(모델은 소켓이 열린 뒤에 올린다)
BACKLOG = 300         # 못 내보낸 소리 조각이 이만큼(1분) 쌓이면 새 조각을 버린다


def sock_path():
    """이 벌의 소켓. 한 사람에게 관제소가 여럿이면 통화도 저마다 하나다."""
    path = call_engine.sock_path()
    return path if not config.INSTANCE else f"{path[:-len('.sock')]}-{config.INSTANCE}.sock"


def launch_argv():
    """엔진을 띄우는 명령. 우선권은 타워가 바쁠 때 첫 소리가 두 배로 늦어지는 것을 막는다(설계서 9절의 실측)."""
    return ["systemd-run", "--user", "--collect", "--quiet", f"--unit={UNIT}", "-p", "CPUWeight=1000", "-p", "MemoryMax=4G",
            call_engine.PYTHON, os.path.join(os.path.dirname(os.path.realpath(__file__)), "call_engine.py"),
            "--models", call_engine.MODELS, "--sock", sock_path()]


def _launch():
    if wdhome.in_pytest():
        raise OSError("시험이 진짜 엔진을 띄우려 했다 — Engine(launch=…) 를 넣는다")
    # 같은 이름의 유닛이 아직 뜨는 중이면 rc 가 0 이 아니다. 그때도 소켓은 곧 열리니 여기서 가르지 않는다.
    subprocess.run(launch_argv(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)


def _connect():
    if wdhome.in_pytest():
        raise OSError("시험이 진짜 엔진에 붙으려 했다 — Engine(connect=…) 를 넣는다")
    sock = socket.socket(socket.AF_UNIX)
    try:
        sock.connect(sock_path())
    except OSError:
        sock.close()
        raise
    return sock


class _Conn:
    """접속 하나 — 붙기 전에 세운 틀도 줄에 두었다가 차례로 내보낸다."""

    def __init__(self):
        self.sock, self.dead, self.opened = None, False, 0
        self.jobs = collections.deque()
        self.cond = threading.Condition()

    def put(self, head, data=b""):
        with self.cond:
            if self.dead or (head["t"] == "audio" and len(self.jobs) >= BACKLOG):
                return
            self.jobs.append((head, data))
            self.cond.notify()

    def write(self):
        while True:
            with self.cond:
                while not self.jobs and not self.dead:
                    self.cond.wait()
                if self.dead:
                    return
                head, data = self.jobs.popleft()
            try:
                self.sock.sendall(call_wire.pack(head, data))
            except OSError:
                return self.kill()

    def kill(self):
        with self.cond:
            self.dead = True
            self.jobs.clear()
            self.cond.notify_all()
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)      # 읽던 스레드를 깨운다
            except OSError:
                pass


class Engine:
    def __init__(self, launch=None, connect=None, *, bring=BRING):
        self._launch, self._connect, self._bring = launch or _launch, connect or _connect, bring
        self._lock = threading.Lock()
        self._conn = self._on = None

    def open(self, opts, on_event):
        """통화 하나를 연다. 붙어 있으면 그대로 쓰고, 아니면 붙거나 띄운다. 곧바로 돌아오고 다 되면 `ready` 가 온다."""
        with self._lock:
            conn, fresh = self._conn, False
            if conn is None or conn.dead:
                conn, fresh = _Conn(), True
                self._conn = conn
            self._on = on_event
            conn.opened += 1
            conn.put({"t": "open", **opts})
        if fresh:
            threading.Thread(target=self._run, args=(conn,), name="call-link", daemon=True).start()

    def _send(self, head, data=b""):
        with self._lock:
            conn = self._conn if self._on is not None else None
        if conn is not None:
            conn.put(head, data)

    def audio(self, data):
        self._send({"t": "audio"}, data)

    def say(self, id, i, text):
        self._send({"t": "say", "id": id, "i": i, "text": text})

    def cut(self, since):
        """지금 하는 말을 여기서 끝낸다. 말로 친 것이 없으면 최근 `since` 초를 받아쓴다. 답은 `end` 아니면 `none` 이다."""
        self._send({"t": "cut", "since": since})

    def hush(self):
        self._send({"t": "hush"})

    def close(self):
        """통화를 끝낸다. 접속은 남긴다. 뒤늦은 사건은 오지 않는다."""
        self._send({"t": "close"})
        with self._lock:
            self._on = None

    def _reach(self):
        """접속 → 소켓. 없으면 한 번 띄우고 기다린다."""
        try:
            return self._connect()
        except OSError:
            self._launch()
        until = time.monotonic() + self._bring
        while True:
            try:
                return self._connect()
            except OSError:
                if time.monotonic() > until:
                    raise
            time.sleep(0.05)

    def _run(self, conn):
        why = "통화 엔진이 꺼졌어요"
        try:
            sock = self._reach()
        except Exception as e:  # noqa: BLE001 — 못 띄운 것도 통화에는 「엔진을 잃었다」 하나다
            print(f"call-link: 엔진에 못 붙었다 ({type(e).__name__})", file=sys.stderr, flush=True)
            conn.kill()
            return self._lost(conn, "통화 엔진을 못 띄웠어요")
        # 엔진이 멎었으면 쓰는 스레드를 놓아 준다. 읽기에는 시한을 두지 않는다 — 조용한 통화가 끊긴다.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", 10, 0))
        conn.sock = sock
        threading.Thread(target=conn.write, name="call-link-write", daemon=True).start()
        with sock.makefile("rb") as f:
            while True:
                try:
                    got = call_wire.read(f)
                except (OSError, ValueError):
                    got = None
                if got is None:
                    break
                if got[0].get("t") == "bad":
                    why = str(got[0].get("why") or why)
                    break
                with self._lock:
                    on = self._on if conn is self._conn and got[0].get("call") == conn.opened else None
                if on is not None:
                    self._tell(on, *got)
        conn.kill()
        sock.close()
        self._lost(conn, why)

    def _lost(self, conn, why):
        with self._lock:
            if conn is not self._conn:
                return
            on, self._on, self._conn = self._on, None, None
        if on is not None:
            self._tell(on, {"t": "gone", "why": why}, b"")

    @staticmethod
    def _tell(on, head, data):
        try:
            on(head, data)
        except Exception as e:  # noqa: BLE001 — 부름이 져도 읽는 스레드는 산다
            print(f"call-link: 부름 실패 {type(e).__name__}", file=sys.stderr, flush=True)
