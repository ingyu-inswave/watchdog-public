"""콘솔 쪽의 손잡이 둘(이슈 #20871) — 통화 엔진(`Engine`)과 맡기는 말 다시 듣기(`Again`)를 띄우고, 유닉스 소켓으로 붙고, 틀을 주고받는다.
통화의 뜻은 모른다(그것은 `call_room`).

- 부르는 쪽을 세우지 않는다. 보내기는 줄에 세우고 쓰는 스레드가 내보낸다 — 엔진이 멎어도 소리를 올리는 요청과 통화 방이 함께 멎지 않는다.
- 통화 밖의 한 마디(`Engine.sound`)도 같은 접속으로 간다. 엔진은 접속을 하나만 받는다.
- 접속은 통화가 끝나도 쥐고 있다가 다음 통화가 이어 쓴다. 엔진은 통화가 없으면 5분 뒤 스스로 끝나고, 그러면 다음 `open` 이 다시 띄운다.
- 사건은 `on_event(머리, 바이트)` 로 온다. 엔진은 사건마다 그 접속의 몇째 `open` 의 것인지(`call`) 적고, 지금 통화의 것이 아니면 버린다 —
  끝내고 바로 새로 걸면 엔진이 `close` 를 읽기 전에 보낸 앞 통화의 말이 새 통화를 연 뒤에 온다. 엔진을 잃으면 `{"t": "gone", "why"}` 가 `open` 마다 한 번만 온다(엔진이 보낸 `bad` 도 이것으로 바꾼다).
- 오간 글과 소리는 로그에 남기지 않는다."""
import collections
import os
import queue
import socket
import struct
import subprocess
import sys
import threading
import time

import call_again
import call_engine
import call_wire
import config
import wdhome

UNIT = config.unit_name("watchdog-call")      # 이름 있는 벌은 접미(이슈 #20204)
UNIT_AGAIN = config.unit_name("watchdog-call-again")
AGAIN_MEMORY = "4G"         # 모델 1.9GB 에, 올리는 동안 읽은 파일 1.6GB 가 함께 셈에 든다. 3G 면 올리다가 상한에 닿아 모델이 스왑으로 밀린다
SOUND = 45.0          # 한 마디(`Engine.sound`)를 이만큼 기다린다. 엔진을 새로 띄우면 모델을 올리는 시간이 든다
GIVE = 120.0          # 다시 듣기가 이만큼 안 오면 못 들은 것으로 친다. 바쁠 때 28초 말에 22초가 걸렸고, 앞에 선 말이 있으면 그만큼 더한다
BRING = 15.0          # 띄우고 이만큼 안에 소켓이 안 열리면 진 것이다(모델은 소켓이 열린 뒤에 올린다)
BACKLOG = 300         # 못 내보낸 소리 조각이 이만큼(1분) 쌓이면 새 조각을 버린다


def _mine(path):
    """이 벌의 소켓. 한 사람에게 관제소가 여럿이면 통화도 저마다 하나다."""
    return path if not config.INSTANCE else f"{path[:-len('.sock')]}-{config.INSTANCE}.sock"


def sock_path():
    return _mine(call_engine.sock_path())


def again_path():
    return _mine(call_again.sock_path())


def _argv(unit, weight, memory, name, models, sock):
    return ["systemd-run", "--user", "--collect", "--quiet", f"--unit={unit}", "-p", f"CPUWeight={weight}", "-p", f"MemoryMax={memory}",
            call_engine.PYTHON, os.path.join(os.path.dirname(os.path.realpath(__file__)), name), "--models", models, "--sock", sock]


def launch_argv():
    """엔진을 띄우는 명령. 우선권은 타워가 바쁠 때 첫 소리가 두 배로 늦어지는 것을 막는다(설계서 9절의 실측)."""
    return _argv(UNIT, 1000, "4G", "call_engine.py", call_engine.MODELS, sock_path())


def again_argv():
    """다시 듣기를 띄우는 명령. 엔진보다 우선권이 낮다 — 다시 듣는 동안에도 듣기와 대답이 먼저다."""
    return _argv(UNIT_AGAIN, 300, AGAIN_MEMORY, "call_again.py", call_again.models(), again_path())


def _launch(argv=None):
    if wdhome.in_pytest():
        raise OSError("시험이 진짜 엔진을 띄우려 했다 — Engine(launch=…) 를 넣는다")
    # 같은 이름의 유닛이 아직 뜨는 중이면 rc 가 0 이 아니다. 그때도 소켓은 곧 열리니 여기서 가르지 않는다.
    subprocess.run(argv or launch_argv(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)


def _connect(path=None):
    if wdhome.in_pytest():
        raise OSError("시험이 진짜 엔진에 붙으려 했다 — Engine(connect=…) 를 넣는다")
    sock = socket.socket(socket.AF_UNIX)
    try:
        sock.connect(path or sock_path())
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


class _Link:
    """프로세스 하나와의 접속 — 없으면 띄우고, 읽는 스레드가 틀을 `_got` 에, 끊긴 것을 `_lost` 에 준다."""

    def __init__(self, launch, connect, bring):
        self._launch, self._connect, self._bring = launch, connect, bring
        self._lock = threading.Lock()
        self._conn = None

    def _join(self):
        """산 접속. 없으면 만들고 스레드를 띄운다. `_lock` 을 쥐고 부른다."""
        if self._conn is None or self._conn.dead:
            self._conn = _Conn()
            threading.Thread(target=self._run, args=(self._conn,), name="call-link", daemon=True).start()
        return self._conn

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
        try:
            sock = self._reach()
        except Exception as e:  # noqa: BLE001 — 못 띄운 것도 통화에는 「엔진을 잃었다」 하나다
            print(f"call-link: 엔진에 못 붙었다 ({type(e).__name__})", file=sys.stderr, flush=True)
            conn.kill()
            return self._lost(conn, "통화 엔진을 못 띄웠어요")
        # 엔진이 멎었으면 쓰는 스레드를 놓아 준다. 읽기에는 시한을 두지 않는다 — 조용한 통화가 끊긴다.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", 10, 0))
        conn.sock, why = sock, ""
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
                    why = str(got[0].get("why") or "통화 엔진이 꺼졌어요")
                    break
                self._got(conn, *got)
        conn.kill()
        sock.close()
        self._lost(conn, why)

    @staticmethod
    def _tell(on, *args):
        try:
            on(*args)
        except Exception as e:  # noqa: BLE001 — 부름이 져도 읽는 스레드는 산다
            print(f"call-link: 부름 실패 {type(e).__name__}", file=sys.stderr, flush=True)


class Engine(_Link):
    def __init__(self, launch=None, connect=None, *, bring=BRING):
        super().__init__(launch or _launch, connect or _connect, bring)
        self._on = None
        self._words, self._word_n = {}, 0         # 기다리는 한 마디. 번호 → (접속, 받을 자리)

    def open(self, opts, on_event):
        """통화 하나를 연다. 붙어 있으면 그대로 쓰고, 아니면 붙거나 띄운다. 곧바로 돌아오고 다 되면 `ready` 가 온다."""
        with self._lock:
            conn = self._join()
            self._on = on_event
            conn.opened += 1
            conn.put({"t": "open", **opts})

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

    def fetch(self, us):
        """끝난 말들(`end` 의 `u`)의 소리를 청한다. `pcm` 사건으로 이어 붙인 소리(16kHz, 16비트)가 온다. 하나라도 없으면 비어 온다.
        엔진은 통화가 끝나면 소리를 버리니 `close` 앞에 부른다."""
        self._send({"t": "fetch", "u": list(us)})

    def forget(self, us):
        """안 쓸 말들의 소리를 버리게 한다."""
        self._send({"t": "forget", "u": list(us)})

    def hush(self):
        self._send({"t": "hush"})

    def close(self):
        """통화를 끝낸다. 접속은 남긴다. 뒤늦은 사건은 오지 않는다."""
        self._send({"t": "close"})
        with self._lock:
            self._on = None

    def sound(self, text, voice, rate, timeout=SOUND):
        """통화와 상관없이 글 하나를 소리(Ogg Opus)로 만든다 → 바이트, 못 만들었으면 빈 것. 산 접속이 없으면 통화를 걸 때처럼 띄운다."""
        box = queue.SimpleQueue()
        with self._lock:
            self._word_n += 1
            n, conn = self._word_n, self._join()
            self._words[n] = conn, box
            conn.put({"t": "word", "n": n, "text": text, "voice": voice, "rate": rate})
        try:
            return box.get(timeout=timeout)
        except queue.Empty:
            return b""
        finally:
            with self._lock:
                self._words.pop(n, None)

    def _got(self, conn, head, data):
        if head.get("t") == "word":
            with self._lock:
                got = self._words.get(head.get("n"))
            if got:
                got[1].put(data)
            return
        with self._lock:
            on = self._on if conn is self._conn and head.get("call") == conn.opened else None
        if on is not None:
            self._tell(on, head, data)

    def _lost(self, conn, why):
        with self._lock:
            for c, box in self._words.values():
                if c is conn:
                    box.put(b"")
            if conn is not self._conn:
                return
            on, self._on, self._conn = self._on, None, None
        if on is not None:
            self._tell(on, {"t": "gone", "why": why or "통화 엔진이 꺼졌어요"}, b"")


class Again(_Link):
    """맡기는 말 다시 듣기의 손잡이. `hear` 마다 `on_text` 가 꼭 한 번 온다 — 유닛이 죽거나 없거나 늦으면 글 자리가 None 이다.
    부름은 늘 다른 스레드에서 온다. 방이 자물쇠를 쥔 채 `hear` 를 불러도 된다."""

    def __init__(self, launch=None, connect=None, *, bring=BRING, give=GIVE):
        super().__init__(launch or (lambda: _launch(again_argv())), connect or (lambda: _connect(again_path())), bring)
        self._give, self._n = give, 0
        self._wait = {}               # 번호 → (접속, key, on_text, 시한)
        self._off = False             # 글 하나 못 내고 죽었다. 다음 통화까지 안 띄운다 — 말마다 모델을 올리다 죽기를 되풀이한다

    def warm(self):
        """통화를 걸었다. 유닛을 띄워 모델을 올려 둔다."""
        with self._lock:
            self._off = False
            self._join().put({"t": "open"})

    def hear(self, key, pcm, hint, on_text):
        """소리(16kHz, 16비트)를 옮긴다 → `on_text(key, 글 또는 None)`. `warm` 을 안 불렀거나 유닛이 끝났으면 띄운다. 먼저 부른 것부터 한다."""
        with self._lock:
            self._n += 1
            n, conn = self._n, self._join() if pcm and not self._off else None
            timer = threading.Timer(self._give if conn else 0, self._done, (n, None))
            timer.daemon = True
            self._wait[n] = conn, key, on_text, timer
            timer.start()
            if conn:
                conn.put({"t": "hear", "n": n, "hint": hint}, pcm)

    def close(self):
        """통화가 끝났다. 5분 동안 새 통화가 없으면 유닛이 스스로 끝난다. 듣던 것은 마저 듣고 알린다."""
        with self._lock:
            if self._conn is not None:
                self._conn.put({"t": "close"})

    def _done(self, n, text):
        with self._lock:
            got = self._wait.pop(n, None)
        if got:
            got[3].cancel()
            self._tell(got[2], got[1], text or None)

    def _got(self, conn, head, _data):
        if head.get("t") == "text":
            conn.opened += 1          # 글을 하나라도 낸 접속이다
            self._done(head.get("n"), head.get("text"))

    def _lost(self, conn, why):
        with self._lock:
            mine = [n for n, one in self._wait.items() if one[0] is conn]
            if conn is self._conn:
                self._conn = None
                self._off = not conn.opened and bool(why or mine)      # 할 일 없이 끝난 것(5분 쉼)은 죽은 것이 아니다
        for n in mine:
            self._done(n, None)
