"""SSH 터널 묶음(이슈 #20190) — 연결 행의 `ssh` 칸이 찬 연결이 DB 에 닿는 길.

터널 하나 = (ssh 대상, 원격 호스트, 원격 포트) 셋에 `ssh -N -L` 한 개. 지역 포트는 콘솔 수명 동안
그 셋에 고정이다 — 터널이 죽었다 다시 떠도 같은 포트를 쓰려 하므로 다리(`dbb_bridge`)가 쥔 연결 지문이
바뀌지 않는다. 포트를 남이 차지했을 때만 새 포트를 잡는다(다리는 그때 지문이 바뀌어 새로 연다).
다리 수명에 터널을 묶는 일(`close_all` 을 언제 부르나)은 `dbb_api` 몫이다.

비밀번호는 이 모듈에 오지 않는다 — ssh 는 키 인증(BatchMode)만 쓴다.
"""
import re
import socket
import struct
import subprocess
import tempfile
import threading
import time

OPEN_WAIT = 5            # 터널이 LISTEN 을 세울 때까지 기다리는 초(옛 EdgeSquare 질의기의 터널 기다림 값)
POLL_STEP = 0.05
STOP_WAIT = 2            # terminate 뒤 기다리는 초, 넘기면 kill
TAIL = 300               # 오류 글에 싣는 ssh stderr 끝 글자 수

_PORT_SUFFIX = re.compile(r"^(?P<dest>.+):(?P<port>[0-9]{1,5})$")


class TunnelError(Exception):
    """터널이 안 열렸다. 글이 그대로 502 응답의 `error` 다."""


def _split_target(target):
    """`사람@호스트[:포트]` → (`사람@호스트`, 포트 또는 None)."""
    m = _PORT_SUFFIX.match(target)
    if m:
        return m.group("dest"), m.group("port")
    return target, None


def tunnel_argv(local_port, remote_host, remote_port, target):
    """`ControlPath=none` — 누가 ssh 설정에 다중화를 켜도 이 프로세스가 터널을 직접 쥐게 한다.
    다중화 클라이언트로 붙으면 이 프로세스를 끝내도 포워딩이 마스터에 남을 수 있다."""
    dest, ssh_port = _split_target(target)
    host = remote_host
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    argv = ["ssh", "-N", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
            "-o", "ExitOnForwardFailure=yes", "-o", "ControlPath=none",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3"]
    if ssh_port:
        argv += ["-p", ssh_port]
    argv += ["-L", f"127.0.0.1:{local_port}:{host}:{remote_port}", dest]
    return argv


def listening(port, proc_path="/proc/net/tcp"):
    """127.0.0.1:port 에 LISTEN 이 섰나. 포트에 접속해 보지 않는다 — 접속하면 그 연결이 터널을 타고
    DB 에 닿아 서버 로그에 끊긴 접속이 남는다."""
    addr = struct.unpack("=I", socket.inet_aton("127.0.0.1"))[0]
    want = "%08X:%04X" % (addr, port)
    try:
        with open(proc_path, encoding="ascii") as f:
            rows = f.read().splitlines()[1:]
    except OSError:
        return False
    return any(len(p) > 3 and p[1] == want and p[3] == "0A" for p in (r.split() for r in rows))


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


def _stderr_tail(errf):
    try:
        errf.seek(0)
        text = errf.read().decode("utf-8", "replace")
    except (OSError, ValueError):
        return ""
    return text.strip()[-TAIL:].strip()


def _stop(proc):
    """terminate → STOP_WAIT 초 → kill. 이미 끝난 프로세스에도 안전하다."""
    if proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=STOP_WAIT)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=STOP_WAIT)
            except subprocess.TimeoutExpired:
                pass
        except OSError:
            pass


class Tunnels:
    """열쇠 `(target, host, port)` 마다 ssh 하나. `None` 인 주입은 부를 때 모듈 기본값을 쓴다 —
    루트 conftest 가 시험마다 `subprocess.Popen` 을 갈아 끼우므로 만들 때 묶지 않는다."""

    def __init__(self, *, popen=None, ready=None, port_free=None, free_port=None,
                 clock=time.monotonic, sleep=time.sleep, wait=OPEN_WAIT):
        self._popen = popen
        self._ready = ready
        self._port_free = port_free
        self._free_port = free_port
        self._clock = clock
        self._sleep = sleep
        self._wait = wait
        self._lock = threading.Lock()
        self._ports = {}     # 열쇠 → 기억한 지역 포트(close_all 이 지우지 않는다)
        self._procs = {}     # 열쇠 → (Popen, stderr 임시 파일)

    def ensure(self, target, host, port):
        """그 열쇠의 지역 포트. 안 열리면 `TunnelError`."""
        key = (target, host, int(port))
        ready = self._ready or listening
        with self._lock:
            held = self._procs.get(key)
            if held and held[0].poll() is None and key in self._ports and ready(self._ports[key]):
                return self._ports[key]
            self._drop(key)
            local = self._pick_port(key)
            self._ports[key] = local
            return self._open(key, local, ready)

    def close_all(self):
        """ssh 를 모두 내린다. 기억한 지역 포트는 남긴다."""
        with self._lock:
            for key in list(self._procs):
                self._drop(key)

    def _drop(self, key):
        held = self._procs.pop(key, None)
        if held:
            _stop(held[0])
            try:
                held[1].close()
            except OSError:
                pass

    def _pick_port(self, key):
        remembered = self._ports.get(key)
        port_free = self._port_free or _port_free
        if remembered is not None and port_free(remembered):
            return remembered
        free_port = self._free_port or _free_port
        others = {p for k, p in self._ports.items() if k != key}
        for _ in range(50):
            p = free_port()
            if p not in others:
                return p
        raise TunnelError(f"SSH 터널이 안 열렸다({key[0]}): 빈 지역 포트를 못 찾았다")

    def _open(self, key, local, ready):
        target, host, rport = key
        popen = self._popen or subprocess.Popen
        argv = tunnel_argv(local, host, rport, target)
        errf = tempfile.TemporaryFile()          # 파이프는 아무도 안 읽으면 ssh 가 멈춘다
        try:
            proc = popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errf)
        except OSError as e:
            errf.close()
            raise TunnelError(f"SSH 터널이 안 열렸다({target}): ssh 를 못 띄웠다 {e}".strip()) from e
        self._procs[key] = (proc, errf)
        deadline = self._clock() + self._wait
        while True:
            rc = proc.poll()
            if rc is not None:
                detail = f"rc={rc}"
                break
            if ready(local):
                return local
            if self._clock() >= deadline:
                detail = f"{self._wait:g}초 안에 열리지 않았다"
                break
            self._sleep(POLL_STEP)
        tail = _stderr_tail(errf)
        self._drop(key)                          # 포트는 기억한다 — 다음 ensure 가 같은 포트를 쓴다
        raise TunnelError(f"SSH 터널이 안 열렸다({target}): {detail}" + (f" {tail}" if tail else ""))
