"""상자 안에서 도는 전달기(이슈 #20637) — 상자의 첫 프로세스이고 OpenCode 를 띄운다.

    ar_inside.py <물려받은 소켓 번호> <띄울 명령…>

상자에는 네트워크가 없다. 길은 셋이다.
- 바깥 → OpenCode: 감독이 미리 열어 물려준 유닉스 소켓을 받아 127.0.0.1:4096 으로 잇는다.
- 상자 안 → 중계: 127.0.0.1:4097 을 받아 `/run/wd/relay.sock` 으로 잇는다. 모델 호출과 `issue-*` 명령이 이리로 나간다.
- 끝내기: SIGTERM 을 받거나, 표준입력이 파이프이고 그것이 닫히면 OpenCode 에 SIGTERM 을 보낸다. bwrap 은 받은 신호를 안으로 넘기지
  않으므로 바깥에서 곱게 끝내려면 파이프를 닫는다. 10초 안에 안 끝나면 죽인다.

네트워크 이름공간은 IP 와 추상 유닉스 소켓만 가른다. `AF_VSOCK` 처럼 이름공간이 없는 갈래는 상자에서 호스트의 듣는 자리에 그대로
닿는다. 그래서 무엇을 열거나 띄우기 전에 시스템 콜 거름(seccomp)을 걸고, 그 뒤에 태어난 모두가 물려받는다. 못 걸면 까닭을 말하고
띄우지 않는다. 띄우는 쪽(`ar_box`)이 같은 거름을 bwrap 에도 준다. 여기 것은 앞의 것이 빠져도 남는 둘째 겹이다.

OpenCode 가 끝나면 그 종료 코드로 끝나고, 그러면 PID 이름공간이 닫혀 상자 안의 모두가 함께 끝난다.
관제소 코드가 경로에 없는 자리라 표준 라이브러리만 쓰고 다른 모듈을 싣지 않는다.
"""
import ctypes
import errno
import os
import platform
import signal
import socket
import stat
import struct
import subprocess
import sys
import threading
import time

OPENCODE = ("127.0.0.1", 4096)
RELAY_PORT = 4097
RELAY_SOCK = "/run/wd/relay.sock"
BOOT_SEC = 30           # OpenCode 가 포트를 열 때까지 바깥 연결을 붙들어 두는 시간
STOP_SEC = 10

SYSCALLS = {
    "x86_64": {"socket": 41, "socketpair": 53, "io_uring_setup": 425, "io_uring_enter": 426, "io_uring_register": 427,
               "add_key": 248, "request_key": 249, "keyctl": 250},
    "aarch64": {"socket": 198, "socketpair": 199, "io_uring_setup": 425, "io_uring_enter": 426, "io_uring_register": 427,
                "add_key": 217, "request_key": 218, "keyctl": 219},
}
_AUDIT_ARCH = {"x86_64": 0xC000003E, "aarch64": 0xC00000B7}
NO_FILTER = "이 CPU 구조({})의 시스템 콜 거름이 없다. x86_64 와 aarch64 에서만 돈다"
_X32 = 0x40000000           # x86_64 에서 이 비트가 선 번호는 x32 의 것이다. 구조 값은 x86_64 와 같아 번호로만 가린다
_FAMILIES = (socket.AF_UNIX, socket.AF_INET, socket.AF_INET6, socket.AF_NETLINK)
_LOAD, _JEQ, _JGE, _RET = 0x20, 0x15, 0x35, 0x06
_ALLOW, _KILL, _ERRNO = 0x7FFF0000, 0x80000000, 0x00050000
_PR_SET_NO_NEW_PRIVS, _PR_SET_SECCOMP, _MODE_FILTER = 38, 22, 2


def seccomp_program(machine):
    """이 구조의 거름 글(`struct sock_filter` 의 줄). 모르는 구조면 None.

    소켓 갈래는 넷만 받는다. io_uring 은 `socket` 을 안 부르고 소켓을 열어 통째로 막는다. 열쇠 셋도 막는다 — 커널은 열쇠의
    주인을 uid 로만 봐서, 번호를 알면 호스트 사용자의 키링을 제 것에 걸고 읽고 쓴다. 막힌 것은 「그런 기능이 없는 커널」의 답을
    받아 프로그램이 다른 길을 고른다. 다른 ABI 는 번호표가 달라 죽인다 — 오류만 주면 끝내기조차 못 해 헛돈다."""
    nr = SYSCALLS.get(machine)
    if not nr:
        return None
    no_call, no_family = _ERRNO | errno.ENOSYS, _ERRNO | errno.EAFNOSUPPORT
    out = [(_LOAD, 0, 0, 4), (_JEQ, 1, 0, _AUDIT_ARCH[machine]), (_RET, 0, 0, _KILL), (_LOAD, 0, 0, 0)]
    if machine == "x86_64":
        out += [(_JGE, 0, 1, _X32), (_RET, 0, 0, no_call)]
    for name, n in nr.items():
        if name not in ("socket", "socketpair"):
            out += [(_JEQ, 0, 1, n), (_RET, 0, 0, no_call)]
    out += [(_JEQ, 2, 0, nr["socket"]), (_JEQ, 1, 0, nr["socketpair"]), (_RET, 0, 0, _ALLOW)]
    out += [(_LOAD, 0, 0, 16)]          # 첫 인자의 아래 32비트. 커널도 갈래를 int 로 받아 위쪽은 버린다
    for f in _FAMILIES:
        out += [(_JEQ, 0, 1, f), (_RET, 0, 0, _ALLOW)]
    out += [(_RET, 0, 0, no_family)]
    return b"".join(struct.pack("<HBBI", *x) for x in out)


class _Fprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_char_p)]


def lock_down():
    """이 프로세스와 뒤에 태어날 모두에게 거름을 건다. 스레드를 만들기 전에 부른다. 못 걸면 까닭을 말하고 끝난다."""
    machine = platform.machine()
    prog = seccomp_program(machine)
    if prog is None:
        sys.exit(f"상자를 띄우지 않는다 — {NO_FILTER.format(machine)}")
    libc = ctypes.CDLL(None, use_errno=True)
    zero, fp = ctypes.c_ulong(0), _Fprog(len(prog) // 8, prog)
    if (libc.prctl(_PR_SET_NO_NEW_PRIVS, ctypes.c_ulong(1), zero, zero, zero)
            or libc.prctl(_PR_SET_SECCOMP, ctypes.c_ulong(_MODE_FILTER), ctypes.byref(fp), zero, zero)):
        sys.exit(f"상자를 띄우지 않는다 — 시스템 콜 거름(seccomp)을 못 걸었다: {os.strerror(ctypes.get_errno())}")


def pump(a, b):
    try:
        while d := a.recv(65536):
            b.sendall(d)
    except OSError:
        pass
    # 한쪽이 끝나면 그 방향만 닫는다 — 요청을 다 보낸 뒤에도 답은 계속 온다.
    for s, how in ((b, socket.SHUT_WR), (a, socket.SHUT_RD)):
        try:
            s.shutdown(how)
        except OSError:
            pass


def join(a, b):
    t = threading.Thread(target=pump, args=(a, b), daemon=True)
    t.start()
    pump(b, a)
    t.join()
    a.close()
    b.close()


def to_relay():
    u = socket.socket(socket.AF_UNIX)
    try:
        u.connect(RELAY_SOCK)
    except OSError:
        u.close()
        raise
    return u


def to_opencode(alive):
    end = time.monotonic() + BOOT_SEC
    while True:
        try:
            return socket.create_connection(OPENCODE, timeout=5)
        except OSError:
            if not alive() or time.monotonic() > end:
                raise
            time.sleep(0.05)


def carry(c, dial):
    try:
        o = dial()
    except OSError:
        c.close()
        return
    o.settimeout(None)
    join(c, o)


def serve(srv, dial):
    while True:
        try:
            c, _ = srv.accept()
        except OSError:
            time.sleep(0.05)        # 파일 번호가 모자란 순간 — 멈추면 길이 끊긴다
            continue
        threading.Thread(target=carry, args=(c, dial), daemon=True).start()


def main(argv):
    lock_down()
    inlet = socket.socket(fileno=int(argv[0]))
    inlet.set_inheritable(False)
    outlet = socket.create_server(("127.0.0.1", RELAY_PORT), backlog=64)
    child = subprocess.Popen(argv[1:], stdin=subprocess.DEVNULL)

    def stop(*_):
        if child.poll() is None:
            child.terminate()
            t = threading.Timer(STOP_SEC, child.kill)
            t.daemon = True
            t.start()

    def watch_stdin():
        while os.read(0, 4096):
            pass
        stop()

    signal.signal(signal.SIGTERM, stop)
    threading.Thread(target=serve, args=(outlet, to_relay), daemon=True).start()
    threading.Thread(target=serve, args=(inlet, lambda: to_opencode(lambda: child.poll() is None)), daemon=True).start()
    if stat.S_ISFIFO(os.fstat(0).st_mode):
        threading.Thread(target=watch_stdin, daemon=True).start()
    rc = child.wait()
    os._exit(rc if rc >= 0 else 128 - rc)


if __name__ == "__main__":
    main(sys.argv[1:])
