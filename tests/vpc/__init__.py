"""가상 PC — 한 PC 안에 홈과 프로세스 목록과 호스트 이름이 갈린 PC 여럿을 세워 관제소를 진짜 명령으로 돌린다
(이슈 #20676 판 2, 설계서 11.1절). 쓰는 시험은 `tests/test_vpc_door.py`(문과 다리), `tests/test_vpc_mirror.py`(거울과 콘솔), `tests/test_vpc_code.py`(코드 놓기),
`tests/test_vpc_launch.py`(띄우기와 말 걸기), `tests/test_vpc_repos.py`(작업자의 저장소와 관제소에서 도는 머지), `tests/test_vpc_home.py`(작업자에서
도는 머지), `tests/test_vpc_links.py`(막힌 길을 돌아가기와 작업자를 거두기)다. 안에서 도는 것 가운데 시험의 것은 넷이다: `writer.py`(DB 쓰기), `fakeclaude.py`(가짜 Claude 세션의
기록), `fakecli.py`(명령줄로 뜨고 훅을 부르는 가짜 `claude`), `look.py`(판정이 바뀐 때와 타이머가 밀린 때). 콘솔을 모는 몸통은 `stage.py` 다.

    with vpc.Lab() as lab:
        tower, w1 = lab.pc("tower"), lab.pc("w1")
        w1.start_sshd()
        wire = lab.wire(tower, w1)                       # tower 의 ssh 설정에 「w1」이 생긴다. 길은 이 줄 하나를 지난다
        door = tower.spawn([vpc.PYTHON, vpc.CODE + "/dbdoor.py", "serve"])
        link = lab.bridge(tower, "w1")                   # 진짜 pclink.py
        link.until("이어짐")
        w1.py("import tracker; tracker.connect()")       # 나온 글을 준다. 코드 0 이 아니면 던진다
        wire.silence(); wire.restore()                   # 망만 말없이 끊기 · 잇기
        w1.kill(); w1.boot()                             # 전원을 뽑기 · 다시 켜기(홈은 남는다)

- **갈린 것**: 홈(모든 PC 에서 진짜 홈과 같은 글자), `/tmp`, `/run`(그래서 이 PC 의 systemd 와 소켓에 못 닿는다), 프로세스 목록, 호스트
  이름. **함께 쓰는 것**: 읽기 전용의 나머지 파일들과 루프백이다. 망을 안 갈라 PC 마다 다른 포트에 진짜 `sshd` 를 세울 수 있다.
- **코드는 `/mnt/wd` 에 읽기 전용으로 보인다.** 홈 안에 두면 홈이 빈 PC 라는 것이 거짓이 된다.
- **환경변수는 하나도 안 물려받는다.** `PYTEST_CURRENT_TEST` 나 `WATCHDOG_*` 가 새면 시험용 길을 재게 된다.
- **이 프로세스가 어떻게 끝나도 PC 는 남지 않는다.** PC 의 1번 프로세스가 우리 쪽 파이프의 EOF 를 보고 끝나고, 1번이 끝나면 커널이 그 PC 의
  프로세스를 모두 죽인다. 임시 폴더는 SIGKILL 이면 남고, `Lab(sweep=True)` 면 딸린 프로세스 하나가 그것까지 지운다.
- **운영의 상태 폴더에 못 닿는다.** PC 안의 것은 모두 `WATCHDOG_HOME` 이 그 PC 의 임시 홈이고 바깥 플러그인이 꺼져 있다. 켤 때마다 안에서 홈의
  표지(`MARK`)를 읽어 정말 임시 홈인지 보고, 아니면 던진다. 장면을 모는 이 프로세스도 `Lab` 이 서 있는 동안 `WATCHDOG_HOME` 이 임시 폴더다.
- **초를 재는 줄은 `Pace` 로 본다.** 전체 시험과 함께 돌아 기계가 밀린 구간이면 한도를 넓히고, 한가하면 합격선 그대로다. 합격선을 잰 값이라고
  말하려면 한가한 기계에서 이 파일만 돌린다.
- **상수를 줄이는 자리가 없다.** 안에서 도는 것은 운영의 명령 그대로다. 기다림이 긴 장면은 `together` 로 나란히 돌린다."""
import contextlib
import fcntl
import json
import os
import pwd
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback

import shortdir

WD = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CODE = "/mnt/wd"
CLOSED = "127.0.0.1:1"                  # 열쇠 줄에 하나도 안 적으면 모두 열린다 — 아무도 안 듣는 자리를 적어 닫는다
_ME = pwd.getpwuid(os.getuid())
HOME = _ME.pw_dir                       # sshd 는 $HOME 이 아니라 계정 표의 홈으로 들어간다
SSHD = "/usr/sbin/sshd"
# 홈 아래에 깔린 파이썬은 PC 안에서 안 보인다
PYTHON = "/usr/bin/python3" if any(os.path.realpath(x).startswith(os.path.realpath(HOME) + "/")
                                   for x in (sys.executable, sys.prefix, sys.base_prefix)) else sys.executable
ENV = {"HOME": HOME, "USER": _ME.pw_name, "LOGNAME": _ME.pw_name, "SHELL": "/bin/bash", "LANG": "C.UTF-8",
       "PATH": "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"}
SEAL = {"WATCHDOG_HOME": HOME + "/.watchdog", "WATCHDOG_PLUGIN_PATH": ""}       # HOME 은 PC 안에서 임시 폴더다
MARK = ".vpc"                           # 임시 홈의 표지. 이것이 안 보이는 홈에서는 관제소 모듈을 안 싣는다
# 1번 프로세스. 파이프가 닫히면 끝나고, 부모를 잃은 프로세스를 거둔다(SIGCHLD 를 안 들으면 커널이 거둔다).
_SWEEP = ("import os,shutil,sys,time\nwhile os.read(0,1): pass\nfor _ in range(100):\n shutil.rmtree(sys.argv[1],True)\n"
          " if not os.path.lexists(sys.argv[1]): break\n time.sleep(0.1)")
_INIT = "import os,signal\nsignal.signal(signal.SIGCHLD,signal.SIG_IGN)\nos.write(1,b'up')\nwhile os.read(0,1): pass"


BUSY_SEC, AGAIN_SEC = 1500, 60          # 앞의 것을 기다리는 초: 한 실행의 여덟 파일이 모두 한꺼번에 줄을 서는 몫까지(한가할 때 합이 약 1,060), 진 것만 다시 돌 때(시한 300)
NOT_RUN = "시한 안에 차례가 안 와 못 쟀다"      # 건너뛴 까닭의 머리. `bin/claude-test --rerun` 이 이 글을 보고 「통과」로 안 센다


class Dead(AssertionError):
    """꺼진 PC 에 말을 걸었다."""


class Busy(Exception):
    """앞의 한 벌이 안 끝나 가상 PC 를 못 세웠다."""


def not_run(why):
    """차례가 안 와 장면을 못 돌았다. 게이트의 첫 판이면 시간 초과로 진다 — 안 돈 장면이 초록에 묻히면 안 된다. 진 것만 다시 도는 판과
    손으로 돌린 pytest 는 건너뛴다."""
    if os.environ.get("WATCHDOG_GATE_RUN") == "1" and os.environ.get("WATCHDOG_GATE_RERUN") != "1":
        raise TimeoutError(why)
    import pytest               # 함수 안 — 재는 도구도 이 꾸러미를 쓴다
    pytest.skip(why)


# 전체 시험이 함께 도는 기계는 디스크와 CPU 를 기다리느라 몇 초씩 멎는다. 그 구간에 잰 초는 이만큼 넓힌 한도로 본다. 한가한 기계에서는 한도가 그대로다.
SLACK = 4
SQUEEZED = {"io": ("full", 0.15), "cpu": ("some", 0.10)}     # 구간 가운데 멎어 있던 몫. 한가하면 io 5%·cpu 1% 밑, 전체 시험이 도는 lg 는 io 40~56%, 타워는 cpu 10~40%


def _psi():
    """이 기계가 켜진 뒤 자원을 기다리며 멎어 있던 초의 합 — `/proc/pressure`. 못 읽는 기계면 0 이라 한도를 안 넓힌다."""
    out = {}
    for res, (kind, _) in SQUEEZED.items():
        out[res] = 0.0
        with contextlib.suppress(OSError), open(f"/proc/pressure/{res}", encoding="ascii") as f:
            out[res] = next((int(ln.rpartition("total=")[2]) / 1e6 for ln in f if ln.startswith(kind)), 0.0)
    return out


class Pace:
    """한 구간 동안 이 기계가 밀렸나. 만든 때부터 잰다."""

    def __init__(self):
        self.t, self.was = time.monotonic(), _psi()

    def squeezed(self):
        sec, now = max(time.monotonic() - self.t, 0.001), _psi()
        return any((now[r] - self.was[r]) / sec >= share for r, (_, share) in SQUEEZED.items())

    def within(self, sec, limit):
        """잰 `sec` 가 `limit` 초 안인가. 밀린 구간이면 `SLACK` 배까지 본다."""
        return sec <= limit or (sec <= limit * SLACK and self.squeezed())


def wait(fn, sec, what):
    """`fn()` 이 참이 될 때까지 → 그 값. 끝내 아니면 `what` 을 말하며 진다. 기다리는 동안 기계가 밀렸으면 `SLACK` 배까지 더 기다린다."""
    pace = Pace()
    while True:
        got = fn()
        if got:
            return got
        if not pace.within(time.monotonic() - pace.t, sec):
            raise AssertionError(f"{sec:g}초 안에 안 됐다: {what}")
        time.sleep(0.03)


def _stat(pid):
    """`(상태, 부모)` — 없으면 None."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            st = f.read().rpartition(")")[2].split()
        return st[0], int(st[1])
    except (OSError, IndexError):
        return None


def _gone(pid):
    st = _stat(pid)
    return st is None or st[0] in "ZX"


def _kids(pid):
    """`pid` 아래의 산 프로세스 전부(이 PC 의 번호), 위에서부터."""
    by = {}
    for p in filter(str.isdigit, os.listdir("/proc")):
        st = _stat(p)
        if st and st[0] not in "ZX":
            by.setdefault(st[1], []).append(int(p))
    out, todo = [], [pid]
    while todo:
        new = by.get(todo.pop(0), [])
        out += new
        todo += new
    return out


def _signal(pids, sig):
    for p in pids:
        with contextlib.suppress(ProcessLookupError):
            os.kill(p, sig)


def tail(path, size=1500):
    """파일의 끝. 없으면 빈 글."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - size))
            return f.read().decode("utf-8", "replace").strip()
    except OSError:
        return ""


# ── 되나 보기 ─────────────────────────────────────────────────────────────

def missing():
    """여기서 가상 PC 를 못 세우는 까닭 — 세울 수 있으면 빈 글. 있나만 보지 않고 하나를 세워 본다."""
    for name, pkg in (("bwrap", "bubblewrap"), ("nsenter", "util-linux"), ("ssh", "openssh-client"), ("ssh-keygen", "openssh-client"),
                      (SSHD, "openssh-server")):
        if not shutil.which(name):
            return f"{os.path.basename(name)} 이 없다(꾸러미 {pkg})"
    with tempfile.TemporaryDirectory(prefix="vpc-try-", ignore_cleanup_errors=True) as d, _sweeper(d):
        try:
            p = subprocess.run(["bwrap", *_walls(d, "try"), "--", "/bin/true"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            return f"bwrap 이 안 돈다: {e}"
        if p.returncode:
            return f"권한 없는 사용자 이름 공간을 못 만든다: {' '.join(p.stderr.split())[:300]}"
        pc = PC(None, "try", os.path.join(d, "try"))
        try:
            pc.boot()
            got = pc.run([PYTHON, "-c", "import sqlite3, sys; print('py', sys.version_info >= (3, 11))"], check=False).stdout
            if "py True" not in got:
                return f"nsenter 로 가상 PC 에 못 들어가거나 거기 파이썬이 3.11 보다 낮다({PYTHON}): {got[:300]}"
            pc.start_sshd()
        except AssertionError as e:
            return f"가상 PC 가 안 선다: {e}"
        finally:
            pc.kill()
    return ""


def _sweeper(d):
    """이 프로세스가 끝나거나 파이프를 닫으면 폴더 `d` 를 지우는 프로세스."""
    return subprocess.Popen([sys.executable, "-ISc", _SWEEP, d], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True, cwd="/")


def _walls(home, name, extra=()):
    return ["--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/run", "--tmpfs", "/mnt",
            "--ro-bind", WD, CODE, "--bind", home, HOME, "--unshare-user", "--unshare-pid", "--unshare-uts", "--unshare-ipc",
            "--hostname", name, *extra]


def once(tmp_path_factory, name, fn):
    """`fn()` 의 답(JSON 이 되는 값)을 한 pytest 실행에서 한 번만 만든다. xdist 가 한 파일의 시험을 여러 워커에 나눠도 PC 한 벌로 끝난다.
    차례가 안 왔으면(`Busy`) 그것도 답이라 다시 안 기다리고, 부른 시험마다 `not_run` 이다."""
    base = tmp_path_factory.getbasetemp()
    base = base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base
    with open(base / f"vpc-{name}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        done = base / f"vpc-{name}.json"
        if not done.exists():
            try:
                got = fn()
            except Busy as e:
                got = {"busy": str(e)}
            done.write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")
        got = json.loads(done.read_text(encoding="utf-8"))
    if "busy" in got:
        not_run(got["busy"])
    return got


@contextlib.contextmanager
def killed(args, code):
    """`lab = vpc.Lab(<args>)` 뒤에 `code` 를 도는 프로세스를 띄운다 → `code` 가 찍은 첫 줄의 낱말들. 나갈 때 SIGKILL 로 죽인다."""
    head = (f"import sys, time\nsys.path.insert(0, sys.argv[1])\nimport vpc\ntry:\n    lab = vpc.Lab({args})\n"
            "except vpc.Busy as e:\n    sys.exit(print('busy', e))\n")
    p = subprocess.Popen([sys.executable, "-c", head + code, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))],
                         stdout=subprocess.PIPE, text=True)
    try:
        first = p.stdout.readline()
        if first.startswith("busy "):
            not_run(first[5:].strip())
        yield first.split()
    finally:
        p.kill()
        p.wait()
        p.stdout.close()


def _turn(f):
    """자물쇠 `f` 를 쥔다. 시한 안에 못 쥐면 `Busy`. 커널의 줄에 서서 기다린다 — 짧게 거듭 두드리면, 잠깐 놓고 다시 쥐는 측정 사이에 못 든다."""
    sec = AGAIN_SEC if os.environ.get("WATCHDOG_GATE_RERUN") == "1" else BUSY_SEC
    t = threading.Thread(target=fcntl.flock, args=(f.fileno(), fcntl.LOCK_EX), daemon=True)
    t.start()
    t.join(sec)
    if t.is_alive():            # 닫아 두면 뒤늦게 온 차례는 커널이 곧바로 놓는다
        f.close()
        raise Busy(f"{NOT_RUN} — 다른 가상 PC 한 벌이 {sec}초 넘게 {f.name} 을 쥐고 있다")


# ── 한 벌 ─────────────────────────────────────────────────────────────────

SEAT_ENV = "WATCHDOG_VPC_SEAT"          # 전체 시험이 사슬마다 주는 자리 번호(`bin/claude-test` 의 `_parts`). 없으면 0 이다


class Lab:
    """가상 PC 한 벌. 이 PC 에서 한 자리에 하나만 선다 — 전체 시험이 겹쳐도 `sshd` 와 PC 가 배로 늘지 않게 앞의 것을 기다린다.
    시한 안에 차례가 안 오면 `Busy` 다."""

    def __init__(self, sweep=False):
        self.pcs, self.wires, self.closed, self._sweep = {}, {}, False, None
        seat = int(os.environ.get(SEAT_ENV) or 0)
        self._lock = open(os.path.join(tempfile.gettempdir(), f"watchdog-vpc-{os.getuid()}{f'-{seat}' if seat else ''}.lock"), "w")
        _turn(self._lock)
        self.dir = shortdir.make("vpc-")
        self._env = {k: os.environ.get(k) for k in (*SEAL, "WATCHDOG_PLUGINS")}
        os.environ.pop("WATCHDOG_PLUGINS", None)
        os.environ.update(SEAL, WATCHDOG_HOME=os.path.join(self.dir, "driver"))
        root = getattr(sys.modules.get("wdhome"), "root", lambda: self.dir)()
        if not root.startswith(self.dir):
            raise RuntimeError(f"장면을 모는 프로세스가 임시 폴더 밖의 상태 폴더를 본다: {root}")
        if sweep:                       # 이 프로세스가 어떻게 끝나도 파이프의 EOF 를 보고 폴더를 지운다
            self._sweep = _sweeper(self.dir)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def pc(self, name, **own):
        """PC 하나를 켜서 준다. 홈은 비어 있고 관제소 상태도 없다. `own` 은 `PC` 의 `net` 과 `over` 다."""
        assert name not in self.pcs, f"이미 있는 PC 다: {name}"
        pc = self.pcs[name] = PC(self, name, os.path.join(self.dir, name), **own)
        pc.boot()
        return pc

    def wire(self, frm, to, *, via=None, permitopen=(), permitlisten=(), agent=CODE + "/pcagent.py"):
        """`frm` 에서 `to` 로 가는 ssh 길. `frm` 의 `~/.ssh/config` 에 `to` 의 이름으로 적고, `to` 에는 그 열쇠를 강제 명령
        (`pcagent.py`)으로 묶어 놓는다. `via` 는 거쳐 갈 PC 의 이름이다 — 그 PC 로 가는 길이 먼저 있어야 하고, 거치는 쪽 열쇠가 이 길의
        포트를 열게 된다. 정하지 않은 포트는 하나도 안 열린다. `permitopen=None` 이면 그 칸을 아예 안 적는다 — 창구(`farside`)가 되는 줄이다. 적으면
        sshd 가 소켓으로 넘기는 것까지 막는다. `agent` 는 `to` 에서 돌 `pcagent.py` 의 자리다."""
        w = self.wires[to.name] = Wire(to)
        w.frm, w.permitlisten, w.permitopen, w.agent = frm, [*permitlisten], None if permitopen is None else [*permitopen], agent
        if via:
            hop = self.wires[via]
            if hop.permitopen is not None:
                hop.permitopen.append(f"127.0.0.1:{w.port}")
                hop.grant()
        w.grant()
        frm.write(".ssh/known_hosts", f"{to.name} {to.host_key()}\n", append=True)
        frm.write(".ssh/config", f"Host {to.name}\n  HostName 127.0.0.1\n  Port {w.port}\n  HostKeyAlias {to.name}\n"
                  f"  IdentityFile ~/.ssh/id_ed25519\n  IdentitiesOnly yes\n  StrictHostKeyChecking yes\n"
                  + (f"  ProxyJump {via}\n" if via else ""), append=True)
        return w

    def bridge(self, frm, name, feed=False, errand=False):
        """`frm` 에서 `name` 으로 진짜 다리(`pclink.py run`)를 띄운다. `feed` 면 거울도, `errand` 면 부탁과 허가와 콘솔의 소켓도 나른다."""
        b = frm.spawn([PYTHON, f"{CODE}/pclink.py", "run", "--name", name, "--target", name, "--ssh-config",
                       f"{HOME}/.ssh/config", *(["--feed"] if feed else []), *(["--errand"] if errand else [])], f"link-{name}", kind=Bridge)
        b.name = name
        return b

    def together(self, jobs):
        """`{이름: 함수}` 를 나란히 돌린다 → `{이름: 진 까닭}`(됐으면 빈 글). 하나가 져도 나머지는 끝까지 간다."""
        out = {}

        def one(name, fn):
            try:
                fn()
                out[name] = ""
            except BaseException:  # noqa: BLE001 — 스레드의 실패를 시험으로 옮긴다
                out[name] = traceback.format_exc()
        ts = [threading.Thread(target=one, args=j, daemon=True) for j in jobs.items()]
        for t in ts:
            t.start()
        for t in ts:
            while t.is_alive():         # 짧게 나눠 기다려야 Ctrl-C 가 바로 듣는다
                t.join(0.2)
        return out

    def tails(self):
        """PC 마다 띄운 것들과 sshd 가 남긴 글의 끝 — 진 까닭을 볼 때 붙인다."""
        out = []
        for name in self.pcs:
            d = os.path.join(self.dir, name, "log")
            out += [f"── {name}/{f}\n{tail(os.path.join(d, f))}" for f in sorted(os.listdir(d))]
        return "\n".join(out)

    def close(self):
        """모두 끄고 지운다. 여러 번 불러도 된다."""
        if self.closed:
            return
        self.closed = True
        try:
            for pc in self.pcs.values():
                pc.kill()
            for w in self.wires.values():
                w.shut()
        finally:
            shutil.rmtree(self.dir, ignore_errors=True)
            if self._sweep:
                self._sweep.communicate()
            for k, v in self._env.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v
            self._lock.close()


class PC:
    """가상 PC 하나. `home` 은 그 홈의 바깥 자리다 — 켜져 있든 꺼져 있든 시험이 바로 읽고 쓴다.

    `net` 을 주면 루프백을 이 기계와 나눠 쓰지 않고 제 망을 가진다: 빈 글이면 루프백뿐이고, 주소면 그 주소는 이 PC 에만 있다. 바깥에서는 `dial` 과 `listen`
    으로만 닿고 다른 PC 와는 `Line` 으로 잇는다. `over` 는 이 PC 에서만 다르게 보일 자리 `{자리: 바깥의 파일이나 폴더}` 다(읽기 전용)."""

    def __init__(self, lab, name, d, net=None, over=None):
        self.lab, self.name, self.net, self.over, self._box = lab, name, net, over or {}, None
        self.home, self.logs = os.path.join(d, "home"), os.path.join(d, "log")
        self.procs, self.box, self.init, self.port, self._sshd, self._n = [], None, 0, 0, None, 0
        self.mu = threading.Lock()
        os.makedirs(self.home, mode=0o700)
        os.makedirs(self.logs)

    # 켜고 끄기

    def boot(self):
        """켠다. 꺼졌던 PC 면 홈이 그대로이고 도는 것은 없다(`sshd` 도 다시 세워야 한다)."""
        assert not self.alive(), f"{self.name} 은 이미 켜져 있다"
        if self.lab is not None and self.lab.closed:    # 걷는 동안 다른 스레드의 장면이 다시 켜지 않게
            raise Dead(f"{self.name} 의 한 벌은 이미 걷혔다")
        r, w = os.pipe()
        with open(os.path.join(self.logs, "boot"), "ab") as err:
            extra = [*(["--unshare-net"] if self.net is not None else []), *(x for at, frm in self.over.items() for x in ("--ro-bind", frm, at))]
            self.box = subprocess.Popen(["bwrap", *_walls(self.home, self.name, extra), "--as-pid-1", "--info-fd", str(w), "--", PYTHON,
                                         "-ISc", _INIT], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, pass_fds=(w,),
                                        start_new_session=True)
        os.close(w)
        with open(r, encoding="utf-8") as f:
            info = f.read()
        if self.box.stdout.read(2) != b"up":
            self.box.kill()
            self.box.wait()
            raise AssertionError(f"가상 PC {self.name} 이 안 켜졌다: {tail(os.path.join(self.logs, 'boot'))}")
        self.init = json.loads(info)["child-pid"]
        if self.net is not None:
            self._porter()
        key = os.urandom(8).hex()
        self.write(MARK, key)
        got = self.run(["sh", "-c", f'cat "$HOME/{MARK}"; echo " $WATCHDOG_HOME $HOME [$WATCHDOG_PLUGIN_PATH]"'], check=False).stdout
        if got.split() != [key, HOME + "/.watchdog", HOME, "[]"]:
            self.kill()
            raise RuntimeError(f"가상 PC {self.name} 이 임시 홈을 안 쓴다: {got[:300]}")

    def alive(self):
        return self.box is not None and self.box.poll() is None

    # 제 망(`net`)

    def _porter(self):
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        ours.settimeout(20)
        with theirs, open(os.path.join(self.logs, "net"), "ab") as err:
            p = subprocess.Popen([sys.executable, "-IS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "net.py"), str(self.init), *([self.net] if self.net else [])],
                                 stdin=theirs, stdout=err, stderr=err, start_new_session=True)
        with contextlib.suppress(OSError):
            if ours.recv(9) == b"up":
                self._box = p, ours, threading.Lock()
                return
        ours.close()
        p.kill()
        p.wait()
        raise AssertionError(f"{self.name} 의 망이 안 선다: {tail(os.path.join(self.logs, 'net'))}")

    def _socket(self, *words):
        """문지기에게 소켓 하나를 받는다. 못 만들었으면 그 까닭의 `OSError`."""
        if self._box is None:
            raise ConnectionRefusedError(f"{self.name} 은 꺼져 있다")
        with self._box[2]:
            self._box[1].send(" ".join(map(str, words)).encode())
            said, fds, _f, _a = socket.recv_fds(self._box[1], 20, 1)
        if said != b"ok":
            raise OSError(int(said or 104), os.strerror(int(said or 104)))
        return socket.socket(fileno=fds[0])

    def dial(self, port, host="127.0.0.1"):
        """이 PC 안에서 거는 것과 같은 TCP 연결."""
        return socket.create_connection((host, port), 5) if self.net is None else self._socket("dial", host, port)

    def listen(self, port=0, host=""):
        """이 PC 의 루프백에서 듣는 소켓. `host` 면 그 주소를 이 PC 에 붙이고 거기서 듣는다(제 망을 가진 PC 만, `forget` 이 뗀다)."""
        if self.net is not None:
            return self._socket("listen", port, *([host] if host else []))
        ear = socket.socket()
        ear.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        ear.bind(("127.0.0.1", port))
        ear.listen(64)
        return ear

    def forget(self):
        self._socket("drop").close()

    def kill(self):
        """전원을 뽑는다. 안에서 돌던 것은 정리할 틈 없이 모두 죽는다."""
        if self.box is None:
            return
        if self._box:
            (p, ours, _mu), self._box = self._box, None
            ours.close()
            p.kill()
            p.wait()
        if self.alive() and self.init:
            _signal([self.init], signal.SIGKILL)
        self.box.stdin.close()
        try:
            self.box.wait(10)
        except subprocess.TimeoutExpired:
            self.box.kill()
            self.box.wait()
        self.box.stdout.close()
        with self.mu:
            procs, self.procs = self.procs, []
        for p in procs:
            p.reap()
        self.box, self.init, self._sshd = None, 0, None

    def running(self):
        """이 PC 안에서 도는 것 전부 → `{번호(이 기계의 것): 명령줄}`, 1번과 `nsenter` 는 뺀다. 꺼져 있으면 빈 것."""
        out = {}
        if not self.alive():
            return out
        here = os.stat(f"/proc/{self.init}/ns/pid").st_ino
        for p in map(int, filter(str.isdigit, os.listdir("/proc"))):
            with contextlib.suppress(OSError):
                if p != self.init and os.stat(f"/proc/{p}/ns/pid").st_ino == here:
                    with open(f"/proc/{p}/cmdline", encoding="utf-8", errors="replace") as f:
                        argv = f.read().split("\0")[:-1]
                    if argv:
                        out[p] = argv
        return out

    # 안에서 돌리기

    def _argv(self, argv, env):
        if not self.alive():
            raise Dead(f"{self.name} 은 꺼져 있다")
        return ["nsenter", "--preserve-credentials", "-U", "-m", "-p", "-u", "-i", *(["-n"] if self.net is not None else []), "-t", str(self.init), "--", "env", "-i", "-C", HOME,
                *(f"{k}={v}" for k, v in {**ENV, **(env or {}), **SEAL}.items()), *argv]

    def spawn(self, argv, name="", env=None, kind=None):
        """뒤에서 돌린다 → `Proc`. 나온 글은 `Proc.text()`."""
        with self.mu:
            self._n += 1
            log = os.path.join(self.logs, f"{self._n:02d}-{name or os.path.basename(argv[0])}")
        p = (kind or Proc)(self, self._argv(argv, env), log)
        with self.mu:
            self.procs.append(p)
        return p

    def run(self, argv, input=None, timeout=90, check=True, env=None):
        """돌리고 끝나기를 기다린다 → `CompletedProcess`(표준 오류까지 `stdout` 에). `argv` 가 글이면 셸로 돈다."""
        if isinstance(argv, str):
            argv = ["bash", "-c", argv]
        p = subprocess.Popen(self._argv(argv, env), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             start_new_session=True)
        try:
            out, _ = p.communicate(input or "", timeout=timeout)
        except BaseException:
            _signal([*_kids(p.pid), p.pid], signal.SIGKILL)
            p.communicate()
            raise
        if check and p.returncode:
            raise AssertionError(f"{self.name}: {shlex.join(argv)[:300]} → {p.returncode}\n{out[-3000:]}")
        return subprocess.CompletedProcess(argv, p.returncode, out)

    def py(self, code, *args, **kw):
        """관제소 모듈을 실을 수 있는 파이썬 한 토막 → 나온 글(앞뒤 빈칸을 뗀다)."""
        return self.run(self.py_argv(code, *args), **kw).stdout.strip()

    def py_argv(self, code, *args):
        head = f"import os, sys\nassert os.path.exists({HOME + '/' + MARK!r}) and os.environ['WATCHDOG_HOME']\nsys.path.insert(0, {CODE!r})\n"
        return [PYTHON, "-c", head + code, *map(str, args)]

    # 홈의 파일

    def path(self, rel):
        return os.path.join(self.home, rel)

    def exists(self, rel):
        return os.path.lexists(self.path(rel))

    def read(self, rel):
        """없으면 빈 글."""
        try:
            with open(self.path(rel), encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def write(self, rel, text, mode=0o600, append=False):
        p = self.path(rel)
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        with open(p, "a" if append else "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(p, mode)

    # ssh

    def key(self):
        """이 PC 의 공개 열쇠. 없으면 만든다."""
        return self._keygen(".ssh/id_ed25519")

    def host_key(self):
        return self._keygen(".ssh/host_key")

    def _keygen(self, rel):
        if not self.exists(rel):
            os.makedirs(self.path(".ssh"), mode=0o700, exist_ok=True)
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", self.name, "-f", self.path(rel)], check=True,
                           stdin=subprocess.DEVNULL, capture_output=True)
        return " ".join(self.read(rel + ".pub").split()[:2])

    def start_sshd(self):
        """진짜 `sshd` 를 루프백의 빈 포트에 세우고 답할 때까지 기다린다. 포트는 세울 때마다 다르다."""
        self.host_key()
        for _ in range(5):
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            opts = {"ListenAddress": f"127.0.0.1:{port}", "HostKey": f"{HOME}/.ssh/host_key", "PidFile": "none", "UsePAM": "no",
                    "PasswordAuthentication": "no", "KbdInteractiveAuthentication": "no",
                    "SetEnv": " ".join(f"{k}={v}" for k, v in SEAL.items())}
            p = self.spawn([SSHD, "-D", "-e", "-f", "/dev/null", *(x for k, v in opts.items() for x in ("-o", f"{k}={v}"))], "sshd")
            if wait(lambda: p.poll() is not None or self._banner(port), 30, f"{self.name} 의 sshd"):
                if p.poll() is None:
                    self._sshd, self.port = p, port
                    return
        raise AssertionError(f"{self.name} 의 sshd 가 안 선다:\n{p.text()}")

    def _banner(self, port):
        try:
            with self.dial(port) as s:
                s.settimeout(2)
                return s.recv(4) == b"SSH-"
        except OSError:
            return False

    def stop_sshd(self):
        """`sshd` 를 멈추고 이어져 있던 ssh 도 끊는다. PC 의 다른 것은 그대로 돈다."""
        p, self._sshd = self._sshd, None
        p.kill()


class Proc:
    """PC 안에서 뒤로 도는 것 하나. 신호는 그 아래에 딸린 프로세스까지 간다."""

    def __init__(self, pc, argv, log):
        self.pc, self.log = pc, log
        with open(log, "ab") as f:
            self.p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
        wait(lambda: _kids(self.p.pid) or self.p.poll() is not None, 30, f"{pc.name} 에서 {argv[-1]} 띄우기")

    def tree(self):
        """안의 프로세스들(이 PC 의 번호), 위에서부터. 맨 앞이 띄운 그 명령이다."""
        return _kids(self.p.pid)

    def poll(self):
        return self.p.poll()

    def wait(self, sec=30):
        return self.p.wait(sec)

    def text(self):
        return tail(self.log, 1 << 20)

    def signal(self, sig):
        """띄운 명령 하나에만 보낸다 — `systemctl stop` 처럼 스스로 정리하는 것을 볼 때 쓴다."""
        _signal(self.tree()[:1], sig)

    def freeze(self):
        """말없이 멎는다(SIGSTOP). 쥐고 있던 연결은 그대로 열려 있다."""
        _signal(self.tree(), signal.SIGSTOP)

    def thaw(self):
        # nsenter 는 자식이 멎으면 저도 멎는다 — 함께 깨워야 끝난 것을 안다
        _signal([*reversed(self.tree()), self.p.pid], signal.SIGCONT)

    def kill(self):
        """SIGKILL. 정리할 틈을 안 준다."""
        _signal(self.tree(), signal.SIGKILL)
        self.reap()

    def reap(self):
        _signal([self.p.pid], signal.SIGCONT)
        try:
            self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


class Bridge(Proc):
    """진짜 다리. 상태는 `pclink` 가 적는 `link-<이름>.json` 에서 읽는다."""
    name = ""

    def row(self):
        return json.loads(self.pc.read(f".watchdog/run/link-{self.name}.json") or '{"state": "", "why": ""}')

    def until(self, state, why="", sec=60):
        """그 상태(와 까닭의 글)가 될 때까지 → 걸린 초."""
        t0 = time.monotonic()
        try:
            wait(lambda: self.row()["state"] == state and why in self.row()["why"], sec, f"{self.name} 다리가 「{state} {why}」")
        except AssertionError as e:
            raise AssertionError(f"{e} — 지금은 {self.row()}") from None
        return time.monotonic() - t0


# ── 망 ────────────────────────────────────────────────────────────────────

class Wire:
    """두 PC 사이의 망 한 가닥 — 루프백의 TCP 중계다. 양쪽을 안 건드리고 망만 끊는다."""

    def __init__(self, to):
        self.to, self.permitopen, self.permitlisten, self.frm = to, [], [], None
        self.there, self.back = threading.Event(), threading.Event()     # 켜져 있으면 그쪽(`frm` 에서 `to`, 그 반대)으로 바이트가 흐른다
        self.there.set()
        self.back.set()
        self.mu, self.socks, self.ear, self.count, self.port = threading.Lock(), set(), None, 0, 0
        self._listen()

    def grant(self):
        """받는 PC 의 `authorized_keys` 를 이 길의 것 한 줄로 쓴다."""
        opts = [f'command="{PYTHON} {self.agent}"', "restrict", "port-forwarding",
                *(f'permitopen="{x}"' for x in ([] if self.permitopen is None else self.permitopen or [CLOSED])),
                *(f'permitlisten="{x}"' for x in self.permitlisten or [CLOSED])]
        self.to.write(".ssh/authorized_keys", f"{','.join(opts)} {self.frm.key()}\n")

    def silence(self):
        """망이 말없이 죽는다. 이어진 것은 끊기지 않고 바이트만 안 간다. 새로 거는 것도 답을 못 받는다."""
        self.there.clear()
        self.back.clear()

    def lose_answers(self):
        """`to` 의 말은 건너가는데 `frm` 의 답은 못 오는 채로 잠깐 있다가 끊기고, 곧바로 다시 걸 수 있게 된다. 문이 한 일의 답만 사라진다."""
        self.there.clear()
        time.sleep(0.1)
        self.cut()
        self.restore()

    def restore(self):
        """망이 돌아온다. 그사이 보낸 바이트도 간다(진짜 TCP 가 다시 보내는 것과 같다)."""
        self.there.set()
        self.back.set()
        if self.ear is None:
            self._listen()

    def cut(self):
        """망이 끊긴 것을 양쪽이 바로 안다. 새로 거는 것은 거절된다."""
        ear, self.ear = self.ear, None
        if ear:
            with contextlib.suppress(OSError):
                ear.shutdown(socket.SHUT_RDWR)          # 다른 스레드의 accept 를 깨운다
            ear.close()
        with self.mu:
            socks, self.socks = self.socks, set()
        for s in socks:
            with contextlib.suppress(OSError):
                s.shutdown(socket.SHUT_RDWR)

    def shut(self):
        self.cut()
        self.there.set()                                # 멈춰 선 스레드가 닫힌 소켓을 보고 끝나게
        self.back.set()

    def ends(self):
        """거는 쪽이 부를 듣는 소켓."""
        ear = socket.socket()
        ear.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        ear.bind(("127.0.0.1", self.port))
        ear.listen(64)
        return ear

    def reach(self):
        """받는 쪽으로 새 연결 하나."""
        return socket.create_connection(("127.0.0.1", self.to.port), 5)

    def _listen(self):
        ear = self.ends()
        self.ear, self.port = ear, ear.getsockname()[1]
        threading.Thread(target=self._accept, args=(ear,), daemon=True).start()

    def _accept(self, ear):
        while True:
            try:
                a, _ = ear.accept()
            except OSError:
                return
            self.count += 1
            threading.Thread(target=self._join, args=(a, ear), daemon=True).start()

    def _join(self, a, ear):
        self.there.wait()
        self.back.wait()
        try:
            b = self.reach()
        except OSError:                                 # 꺼진 PC — 거는 쪽은 곧바로 끊긴 것을 본다
            a.close()
            return
        b.settimeout(None)
        with self.mu:
            if self.ear is not ear:
                a.close()
                b.close()
                return
            self.socks |= {a, b}
        left = threading.Thread(target=self._pump, args=(a, b, self.there), daemon=True)
        left.start()
        self._pump(b, a, self.back)
        left.join()
        with self.mu:
            self.socks -= {a, b}
        a.close()
        b.close()

    def _pump(self, src, dst, gate):
        ends = ((dst, socket.SHUT_WR),)                 # 한쪽이 다 보냈다고 반대쪽의 말까지 끊지 않는다
        try:
            while data := src.recv(1 << 16):
                gate.wait()
                dst.sendall(data)
        except OSError:
            ends = ((src, socket.SHUT_RDWR), (dst, socket.SHUT_RDWR))
        gate.wait()                               # 끊는 말도 망을 지난다
        for s, how in ends:
            with contextlib.suppress(OSError):
                s.shutdown(how)


class Line(Wire):
    """제 망을 가진 두 PC 사이의 길. `frm` 의 루프백 포트 `near`(0 이면 빈 것)를 `to` 의 루프백 포트로 넘긴다(기본은 `to` 의 ssh). 열쇠와 ssh 설정은 부르는 쪽이 적는다."""

    def __init__(self, frm, to, port=0, near=0):
        self.near, self.there_port, self.want = frm, port, near
        super().__init__(to)

    def ends(self):
        return self.near.listen(self.port or self.want)

    def reach(self):
        return self.to.dial(self.there_port or self.to.port)
