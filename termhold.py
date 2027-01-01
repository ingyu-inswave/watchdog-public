"""셸 지킴이(`termhold`, 이슈 #20898) — 프로세스 하나가 pty 하나와 최근 화면 글 256KB 를 쥐고 유닉스 소켓으로 읽기·쓰기·크기·닫기를 받는다.

콘솔 밖에서 돈다(운영은 임시 systemd 유닛, 시험은 자식 프로세스). 그래서 콘솔이 다시 떠도 셸이 안 끊긴다. **관제소 모듈을 import 하지 않는다** —
배포가 파일을 갈아 끼우는 사이에도, 옛 지킴이에 새 콘솔이 붙을 때도 혼자 서야 한다(모르는 글은 그래서 흘려 넘긴다).

    python3 termhold.py --sock <길> --end <길> --keep <분> --idle <분> --meta <json> -- <명령>…

**소켓 글**은 `길이(4바이트 빅엔디언, 종류까지 센다) ‖ 종류 1바이트 ‖ 몸` 이다. `j` 의 몸은 JSON, `o` 의 몸은 `자리(8바이트) ‖ 화면 글 바이트` 다(길이를
뗀 나머지가 창으로 내려가는 글의 속과 같다). 첫 글은 `op` 넷 가운데 하나다.

- `attach`(`who`·`at`·`cols`·`rows`) — 창이 된다. `on` 과 `at` 뒤의 화면 글이 온다. `on.at` 이 물은 `at` 과 다르면 그 사이를 잃은 것이라 창이 화면을 비운다.
  `on.fresh` 는 이 셸에 처음 붙은 창인가다. 그 뒤로 `key`·`size`·`touch`·`end` 를 받고 `ack`·`echo`·`soon`·`taken`·`end`·`o` 를 낸다.
- `ask` — `{"meta","since","seq","viewer","last","quiet","pid"}`. `last` 는 마지막에 붙은 창의 `who`(떠났어도 남는다), `pid` 는 셸의 것이다.
- `set`(`keep`·`idle`, 분) — `{"ok":bool}`. 콘솔의 설정이 바뀐 때다. 지킴이는 설정을 스스로 읽지 않는다.
- `kill`(`why`·`dev`) — `{"ok":bool}`. `dev` 를 주면 마지막에 붙은 창이 그 기기의 것일 때만 닫는다. `ok` 뒤의 연결 끊김이 「다 닫혔고 끝 파일이 있다」다.

**끝** — 끝 파일(`{"meta","why","at","rc"}`)을 쓰고, 소켓을 지우고, 창에 `end` 를 보내는 차례다. 창이 `end` 를 받았으면 끝 파일은 이미 있다.

친 글과 화면 글은 디스크에도 표준 에러에도 적지 않는다. 예외도 이름과 줄 번호만 적는다(예외 글에 몸이 실릴 수 있다).
"""
import argparse
import fcntl
import json
import math
import os
import selectors
import signal
import socket
import stat
import struct
import subprocess
import sys
import termios
import time

KEEP_BYTES = 256 * 1024         # 쥐고 있는 화면 글
LINK_MAX = 1024 * 1024          # 창 하나에 밀린 글 — 넘으면 그 창을 끊는다(셸은 안 기다린다)
TYPE_MAX = 4 * 1024 * 1024      # 셸이 안 읽어 쥐고 있는 친 글 — 넘으면 치지 않고 끊는다
FRAME_MAX = 1024 * 1024         # 받는 글 하나
LONG_S = 12 * 3600              # 보는 창 없이 이만큼이면 글을 내고 있어도 닫는다
SOON_S = 300                    # 닫기 이만큼 앞에 말한다
FIRST_S = 10                    # 첫 글이 이 안에 안 오면 끊는다
BYE_S = 5                       # 끊기로 한 연결에 남은 글을 이만큼만 기다린다
GRACE_S = 2                     # HUP 뒤 KILL 까지
TURN_S = 1.0                    # 고리 한 바퀴의 상한 — echo 와 신호를 이만큼마다 본다
WHYS = {"exit", "user", "keep", "idle", "long", "device", "off", "unreach"}

_clock = time.monotonic         # 시험이 갈아 끼운다


def _frame(obj) -> bytes:
    b = json.dumps(obj).encode()
    return struct.pack(">Ic", len(b) + 1, b"j") + b


def _screen(at: int, b: bytes) -> bytes:
    return struct.pack(">IcQ", len(b) + 9, b"o", at) + b


class Client:
    """지킴이에 붙는 쪽 — 콘솔과 시험이 함께 쓴다.

    `recv` 는 글 하나만큼만 읽으므로 `fileno()` 로 `select` 해도 안에 남은 글이 숨지 않는다. 시한을 넘기면 `TimeoutError` 이고 읽던 것은 남아
    다시 부르면 이어 읽는다. 보내는 스레드와 받는 스레드는 하나씩까지 따로 둬도 된다."""

    def __init__(self, path: str, timeout: float | None = None):
        self._buf = bytearray()
        self._s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._s.settimeout(timeout)
            self._s.connect(path)
        except BaseException:
            self._s.close()
            raise

    def send(self, obj) -> None:
        self._s.sendall(_frame(obj))

    def recv(self):
        """`("j", dict)` 나 `("o", 자리, 바이트)`. 끊겼으면 None."""
        try:
            if not self._fill(4) or not self._fill(4 + struct.unpack_from(">I", self._buf)[0]):
                return None
        except (ConnectionError, BrokenPipeError):
            return None
        b = bytes(self._buf[4:])
        self._buf.clear()
        return ("o", struct.unpack_from(">Q", b, 1)[0], b[9:]) if b[:1] == b"o" else ("j", json.loads(b[1:]))

    def _fill(self, n: int) -> bool:
        while len(self._buf) < n:
            b = self._s.recv(n - len(self._buf))
            if not b:
                return False
            self._buf += b
        return True

    def fileno(self) -> int:
        return self._s.fileno()

    def close(self) -> None:
        try:
            self._s.shutdown(socket.SHUT_RDWR)      # 다른 스레드가 받기를 기다리고 있으면 깨운다
        except OSError:
            pass
        self._s.close()


class _Link:
    """들어온 연결 하나. `until` 은 첫 글이나 마지막 비우기를 기다리는 시한이다."""

    def __init__(self, sock, now):
        self.sock, self.got, self.out, self.who = sock, bytearray(), bytearray(), None
        self.until, self.bye, self.dead = now + FIRST_S, False, False
        self.came, self.echo, self.warned = now, True, None        # warned 는 알린 닫기의 때


def _listen(path: str) -> socket.socket:
    """소켓을 0600 으로 연다. 죽은 지킴이가 남긴 파일은 갈아 끼우고, 산 지킴이의 것이면 `RuntimeError`.

    폴더를 잠그고 보므로 둘이 한꺼번에 떠도 하나만 산다. 옆 이름에서 듣기까지 마친 뒤 옮겨, 파일이 보이면 붙을 수 있다."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        st = os.fstat(fd)
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
            raise RuntimeError("소켓 폴더가 나만 여는 폴더(0700)가 아니다")
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            Client(path, 1).close()
            raise RuntimeError("산 지킴이가 이미 이 소켓을 쥐고 있다")
        except (FileNotFoundError, ConnectionRefusedError):
            pass
        except (TimeoutError, BlockingIOError):
            raise RuntimeError("이 소켓을 쥔 지킴이가 답하지 않는다") from None
        new = path + ".n"
        if os.path.lexists(new):
            os.unlink(new)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        was = os.umask(0o177)
        try:
            s.bind(new)
        finally:
            os.umask(was)
        s.listen(16)
        s.setblocking(False)
        os.rename(new, path)
        return s
    finally:
        os.close(fd)


def _groups(sid: int, among: set) -> set:
    """`among` 가운데 그 세션에 산 프로세스가 있는 묶음. 세션까지 보므로 번호가 다시 쓰인 남의 묶음을 안 건드린다."""
    out = set()
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/stat", "rb") as f:
                    state, _, pgrp, session = f.read().rpartition(b")")[2].split()[:4]
            except (OSError, ValueError):
                continue
            if int(session) == sid and int(pgrp) in among and state not in (b"Z", b"X"):
                out.add(int(pgrp))
    return out


def _minutes(v) -> float:
    """분 → 초. 수가 아니거나 음수면 `ValueError`."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        raise ValueError("분이 아니다")
    return v * 60


class Hold:
    """지킴이의 고리 — 스레드 하나의 `selectors`. `step` 이 한 걸음이고 `done` 이면 끝났다."""

    def __init__(self, cmd, sock, end, keep, idle, meta):
        self.keep, self.idle, self.meta, self.sock_path, self.end_path = _minutes(keep), _minutes(idle), meta, sock, end
        self.since, self.done, self.why = int(time.time()), False, None
        self.buf, self.total, self.seq = bytearray(), 0, 0      # total 은 이제까지 나온 바이트 수 = 다음 글의 자리
        self.keys = bytearray()                                 # 쳤지만 pty 가 아직 안 받은 것
        self.links, self.viewer, self.last = set(), None, None
        self.moved = self.left = self.touched = _clock()        # 글이 오간 때, 창이 떠난 때, 「계속 쓰기」를 누른 때
        self.hung = None                                        # pty 가 닫혔는데 셸이 아직이면 기다리는 시한
        self.ear = _listen(sock)
        self.ino = os.stat(sock).st_ino
        self.sel = selectors.DefaultSelector()
        self.sel.register(self.ear, selectors.EVENT_READ, self._accept)
        self.p = self.pid = self.pty = self.pidfd = None
        try:
            self._spawn(cmd)
        except Exception:               # noqa: BLE001 — 무엇으로 못 띄웠든 끝 파일은 남기고 소켓은 지운다
            self._finish("exit")

    def _spawn(self, cmd):
        self.pty, tty = os.openpty()    # 얻는 대로 담는다 — 뒤가 터져도 `_reap` 이 거둔다
        try:
            a = termios.tcgetattr(tty)
            a[0] |= termios.IUTF8       # 줄 단위 입력에서 지우기 한 번이 한글 한 자를 지운다
            termios.tcsetattr(tty, termios.TCSANOW, a)
            termios.tcsetwinsize(tty, (24, 80))
            env = {k: v for k, v in os.environ.items() if k not in ("LINES", "COLUMNS")} | {"TERM": "xterm-256color"}
            # 새 세션만으로는 제어 터미널이 안 생긴다 — 없으면 Ctrl+C 와 작업 제어가 죽는다
            self.p = subprocess.Popen(cmd, stdin=tty, stdout=tty, stderr=tty, env=env, start_new_session=True,
                                      preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        finally:
            os.close(tty)
        self.pid = self.p.pid
        os.set_blocking(self.pty, False)
        self.pidfd = os.pidfd_open(self.pid)
        self.sel.register(self.pty, selectors.EVENT_READ, self._on_pty)
        self.sel.register(self.pidfd, selectors.EVENT_READ, self._on_exit)

    # 고리

    def run(self):
        while not self.done:
            self.step(TURN_S)

    def step(self, limit: float):
        if self.done:
            return
        now = _clock()
        for k in list(self.links):
            if k.until is not None and now >= k.until:
                self._drop(k)
        at, why = self._due()
        if self.hung is not None and now >= self.hung:
            self.stop("exit")
        elif at is not None and now >= at:
            self.stop(why)
        self._warn(at, now)
        if not self.why:
            wait = min(limit, TURN_S, *([max(0.0, at - now)] if at is not None else []))
            for key, mask in self.sel.select(wait):
                if isinstance(key.data, _Link):
                    self._on_link(key.data, mask)
                else:
                    key.data(mask)
            self._look_echo()
        if self.why:
            self._finish(self.why)

    def stop(self, why: str):
        """이번 걸음 끝에 닫는다. 먼저 정해진 까닭이 이긴다."""
        self.why = self.why or why

    def _due(self):
        """`(닫을 때, 까닭)`. 보는 창이 있으면 안 쓴 시간(`idle`), 없으면 `keep` 과 12시간."""
        if self.viewer:
            if not self.idle:
                return None, None
            # 오래 조용한 셸에 막 붙은 창은 붙자마자 닫지 않는다 — 알림을 보고 고를 시간을 준다
            grace = self.viewer.came + min(SOON_S, self.idle)
            return max(max(self.moved, self.touched) + self.idle, grace), "idle"
        long = self.left + LONG_S, "long"
        return min((max(self.moved, self.left) + self.keep, "keep"), long) if self.keep else long

    def _warn(self, at, now):
        v = self.viewer
        if not v:
            return
        near = at if at is not None and at - now <= SOON_S else None
        if near != v.warned:            # 알린 뒤에 닫을 때가 옮겨졌으면 다시 말한다
            v.warned = near
            self._put(v, _frame({"t": "soon", "left": None if near is None else max(0, round(near - now))}))

    def _look_echo(self):
        """비밀번호 물음인가 — 줄 단위 입력인데 되울림이 꺼진 때만이다(`less`·`vim` 은 줄 단위가 아니다)."""
        v = self.viewer
        if v and self.pty is not None:
            try:
                f = termios.tcgetattr(self.pty)[3]
            except termios.error:
                return
            on = bool(f & termios.ECHO) or not f & termios.ICANON
            if on != v.echo:
                v.echo = on
                self._put(v, _frame({"t": "echo", "on": on}))

    # 셸 쪽

    def _on_pty(self, mask):
        if mask & selectors.EVENT_WRITE:
            self._type()
        if mask & selectors.EVENT_READ:
            self._read(65536)

    def _read(self, most: int) -> bool:
        """pty 에서 `most` 까지 읽어 쥐고 창에 낸다. 닫혔으면 거짓."""
        got, live = bytearray(), True
        while len(got) < most:
            try:
                b = os.read(self.pty, 65536)
            except BlockingIOError:
                break
            except OSError:             # EIO — 이 터미널을 연 프로세스가 더는 없다
                b = b""
            if not b:
                live = False
                break
            got += b
        if got:
            self.moved = _clock()
            if self.viewer:
                self._put(self.viewer, _screen(self.total, bytes(got)))
            self.total += len(got)
            self.buf += got
            del self.buf[:-KEEP_BYTES]
        if not live and self.hung is None:
            self.sel.unregister(self.pty)
            self.keys.clear()
            self.hung = _clock() + GRACE_S      # 대개 곧 셸의 끝(pidfd)이 온다
        return live

    def _type(self):
        try:
            while self.keys:
                del self.keys[:os.write(self.pty, self.keys[:65536])]
        except BlockingIOError:
            pass
        except OSError:
            self.keys.clear()
        if self.hung is None:
            self.sel.modify(self.pty, selectors.EVENT_READ | (selectors.EVENT_WRITE if self.keys else 0), self._on_pty)

    def _on_exit(self, mask):
        if self.hung is None:
            for _ in range(16):         # 마지막 글까지. 뒤에 남긴 명령이 끝없이 내도 여기서 안 멈춘다
                was = self.total
                if not self._read(65536) or self.total == was:
                    break
        self.stop("exit")

    # 연결 쪽

    def _accept(self, mask):
        try:
            s, _ = self.ear.accept()
        except OSError:
            return
        s.setblocking(False)
        k = _Link(s, _clock())
        self.links.add(k)
        self.sel.register(s, selectors.EVENT_READ, k)

    def _drop(self, k):
        if not k.dead:
            k.dead = True
            self.links.discard(k)
            self.sel.unregister(k.sock)
            k.sock.close()
            if self.viewer is k:
                self.viewer, self.left = None, _clock()

    def _put(self, k, b: bytes):
        if not k.dead:
            k.out += b
            self._flush(k)

    def _flush(self, k):
        try:
            while k.out:
                del k.out[:k.sock.send(k.out)]
        except BlockingIOError:
            pass
        except OSError:
            return self._drop(k)
        if len(k.out) > LINK_MAX or (k.bye and not k.out):
            return self._drop(k)
        self.sel.modify(k.sock, selectors.EVENT_READ | (selectors.EVENT_WRITE if k.out else 0), k)

    def _on_link(self, k, mask):
        if not k.dead and mask & selectors.EVENT_WRITE:
            self._flush(k)
        if k.dead or not mask & selectors.EVENT_READ:
            return
        try:
            b = k.sock.recv(65536)
        except BlockingIOError:
            return
        except OSError:
            b = b""
        if not b:
            return self._drop(k)
        if k.bye:
            return
        k.got += b
        while not k.dead and not k.bye and len(k.got) >= 4:
            n = struct.unpack_from(">I", k.got)[0]
            if not 1 <= n <= FRAME_MAX:
                return self._drop(k)
            if len(k.got) < 4 + n:
                return
            body = bytes(k.got[4:4 + n])
            del k.got[:4 + n]
            try:
                m = json.loads(body[1:]) if body[:1] == b"j" else None
                ok = isinstance(m, dict) and (self._typed(k, m) if k is self.viewer else self._asked(k, m))
            except Exception:           # noqa: BLE001 — 글 하나가 무엇을 터뜨리든 그 연결만 끊는다. 셸은 산다
                ok = False
            if not ok:
                self._drop(k)

    def _asked(self, k, m) -> bool:
        """창이 아닌 연결의 글. 거짓이면 끊는다."""
        op, ok = m.get("op"), False
        if op == "attach":
            return self._attach(k, m)
        if op == "ask":
            v = self.viewer
            self._put(k, _frame({"meta": self.meta, "since": self.since, "seq": self.seq, "viewer": v.who if v else None, "last": self.last,
                                 "quiet": round(_clock() - self.moved, 1), "pid": self.pid}))
        elif op == "set":
            try:
                self.keep, self.idle = _minutes(m.get("keep")), _minutes(m.get("idle"))
                ok = True
            except ValueError:
                pass
        elif op == "kill":
            dev = m.get("dev")
            ok = m.get("why") in WHYS and (dev is None or (self.last or {}).get("dev") == dev)
            if ok:
                self.stop(m["why"])
        if op != "ask":
            self._put(k, _frame({"ok": ok}))
        k.until = None
        return True

    def _attach(self, k, m) -> bool:
        who, at = m.get("who"), m.get("at")
        if not isinstance(who, dict) or not self._resize(m):
            return False
        old, fresh = self.viewer, self.last is None
        k.who, k.came, k.until = who, _clock(), None
        self.viewer, self.last = k, who
        if old:
            old.bye, old.until = True, _clock() + BYE_S
            self._put(old, _frame({"t": "taken", "by": who}))
        first = self.total - len(self.buf)
        if type(at) is not int or not first <= at <= self.total:
            at = first
        self._put(k, _frame({"t": "on", "since": self.since, "fresh": fresh, "seq": self.seq, "at": at, "meta": self.meta}))
        if at < self.total:
            self._put(k, _screen(at, bytes(self.buf[at - first:])))
        return True

    def _typed(self, k, m) -> bool:
        """창의 글. 거짓이면 끊는다."""
        t = m.get("t")
        if t == "key":
            n, d = m.get("n"), m.get("d")
            if type(n) is not int or not isinstance(d, str) or n > self.seq + 1:
                return False
            if n == self.seq + 1:
                b = d.encode("utf-8", "replace")
                if len(self.keys) + len(b) > TYPE_MAX:
                    return False
                self.seq, self.moved = n, _clock()
                if self.hung is None:
                    self.keys += b
                    self._type()
            self._put(k, _frame({"t": "ack", "n": n}))
        elif t == "size":
            return self._resize(m)
        elif t == "touch":
            self.touched = _clock()
        elif t == "end":
            self.stop("user")
        return True

    def _resize(self, m) -> bool:
        c, r = m.get("cols"), m.get("rows")
        if type(c) is not int or type(r) is not int or not (1 <= c <= 2000 and 1 <= r <= 2000):
            return False
        if self.hung is None:
            try:
                termios.tcsetwinsize(self.pty, (r, c))
            except termios.error:
                pass
        return True

    # 끝

    def _finish(self, why: str):
        rc = self._reap()
        self._write_end(why, rc)
        try:
            if os.stat(self.sock_path).st_ino == self.ino:
                os.unlink(self.sock_path)
        except OSError:
            pass
        v = self.viewer
        if v:
            v.out += _frame({"t": "end", "why": why, "rc": rc})
            try:
                v.sock.settimeout(1)
                v.sock.sendall(v.out)
            except OSError:
                pass
        for k in list(self.links):
            self._drop(k)
        self.sel.close()
        self.ear.close()
        self.done = True

    def _reap(self):
        """pty 를 닫고 묶음에 HUP, 2초 뒤 KILL. 셸의 rc 를 낸다(못 띄웠으면 127). 여기서는 시험의 시계가 아니라 진짜 시계로 기다린다.

        작업 제어를 쓰는 셸에서는 앞에서 도는 명령이 제 묶음에 있어 함께 거둔다. 셸은 맨 끝에 거둔다 — 먼저 거두면 그 번호가 남에게 갈 수 있다."""
        among = {self.pid}
        if self.pty is not None:
            try:
                among.add(os.tcgetpgrp(self.pty))
            except OSError:
                pass
            os.close(self.pty)
            self.pty = None
        if not self.p:
            return 127
        self._kill(_groups(self.pid, among), signal.SIGHUP)
        stop = time.monotonic() + GRACE_S
        while (left := _groups(self.pid, among)) and time.monotonic() < stop:
            time.sleep(0.02)
        self._kill(left, signal.SIGKILL)
        if self.pidfd is not None:
            os.close(self.pidfd)
            self.pidfd = None
        try:
            return self.p.wait(5)
        except subprocess.TimeoutExpired:
            return None

    @staticmethod
    def _kill(groups, sig):
        for g in groups:
            try:
                os.killpg(g, sig)
            except OSError:
                pass

    def _write_end(self, why, rc):
        tmp = f"{self.end_path}.{os.getpid()}"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"meta": self.meta, "why": why, "at": int(time.time()), "rc": rc}, f)
            os.rename(tmp, self.end_path)
        except OSError as e:
            print(f"termhold: 끝 파일을 못 썼다({type(e).__name__} {e.errno})", file=sys.stderr)


def main(argv) -> int:
    cut = argv.index("--") if "--" in argv else len(argv)       # 명령 안의 `--`(ssh)를 argparse 가 먹지 않게 먼저 가른다
    ap = argparse.ArgumentParser(prog="termhold", description="셸 하나를 쥔다")
    for name, kind in (("sock", str), ("end", str), ("keep", float), ("idle", float), ("meta", json.loads)):
        ap.add_argument(f"--{name}", type=kind, required=True)
    a, cmd = ap.parse_args(argv[:cut]), argv[cut + 1:]
    if not cmd:
        ap.error("-- 뒤에 명령이 없다")
    hold = None
    try:
        hold = Hold(cmd, a.sock, a.end, a.keep, a.idle, a.meta)
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda *_: hold.stop("exit"))
        hold.run()
        return 0
    except Exception as e:      # noqa: BLE001 — 예외 글에 화면 글이 실릴 수 있어 이름과 자리만 적는다
        tb = e.__traceback__
        while tb.tb_next:
            tb = tb.tb_next
        said = f": {e}" if type(e) is RuntimeError and hold is None else ""
        print(f"termhold: {type(e).__name__} {os.path.basename(tb.tb_frame.f_code.co_filename)}:{tb.tb_lineno}{said}", file=sys.stderr)
        if hold is not None and not hold.done:
            try:
                hold._finish("exit")
            except Exception:   # noqa: BLE001 — 여기서 새면 파이썬이 두 예외의 글을 다 찍는다
                pass
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
