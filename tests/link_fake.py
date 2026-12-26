"""다리 시험의 가짜 `ssh` 와 `sshd`(이슈 #20676) — `-R` 의 유닉스 소켓들을 그 너머의 소켓이나 `주소:포트` 에,
`-L` 의 것은 작업자의 소켓에 이어 주고 명령을 돌린다(`mode` 가 `deny` 면 `-L` 로 온 것을 말없이 끊고, `nolocal` 이면 못 묶어 끝난다). `-N` 이면 명령 없이 잇기만 하고, 진짜처럼 표준 입력이 닫혀도 안 끝난다. `sshd-session` 은 진짜처럼 따로 도는
프로세스이고 이름도 같다. 죽어도 소켓 파일은 남는다(실물이 그렇다)."""
import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

import shortdir

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAST = {"LINK_PULSE_S": 0.2, "LINK_QUIET_S": 3, "LINK_SOCK_S": 1}

SSH = """#!{python}
import json, os, subprocess, sys
a, far = sys.argv[1:], os.environ.get("FAKE_FAR", "")
only = "-N" in a
with open({log!r} + (".far" if only else ".code" if a[-1].startswith("code-") else ""), "a") as f:
    f.write(json.dumps(a) + "\\n")
try:
    mode = open({mode!r}).read()
except FileNotFoundError:
    mode = ""
if mode == "refused":
    sys.exit("ssh: connect to host x port 22: Connection refused")
pairs = []
for i, x in enumerate(a):
    if x == "-R":
        remote, _, local = a[i + 1].partition(":")
        remote = remote.replace(os.environ["WATCHDOG_HOME"], far) if far else remote
        if not os.path.isdir(os.path.dirname(remote)):
            sys.exit("Error: remote port forwarding failed for listen path " + remote)
        pairs += [remote, local]
    if x == "-L":
        if mode == "nolocal":
            sys.exit("unix_listener: cannot bind to path x: No space left on device\\nCould not request local forwarding.")
        here, _, there = a[i + 1].partition(":")
        if os.path.lexists(here) and "StreamLocalBindUnlink=yes" in a:
            os.unlink(here)
        there = there.replace(os.environ["WATCHDOG_HOME"], far) if far else there
        pairs += [here, there + ".no" * (mode == "deny")]
env = dict(os.environ, SSH_CONNECTION="127.0.0.1 1 127.0.0.1 22")
if far and not only:
    env.update(WATCHDOG_HOME=far, HOME={pchome!r}, SSH_ORIGINAL_COMMAND=a[-1])
p = subprocess.Popen([{sshd!r}, "-N" if only else a[-1], *pairs], env=env, start_new_session=True, stdin=subprocess.PIPE if only else None)
sys.exit(p.wait() and "Connection to localhost closed by remote host." or 0)
"""

SSHD = """#!{python}
import os, socket, subprocess, sys, threading
words, pairs = sys.argv[1], sys.argv[2:]
def pump(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d:                       # 보내는 쪽만 닫았다 — ssh 도 그쪽만 닫고 답은 마저 나른다
                b.shutdown(socket.SHUT_WR)
                return
            b.sendall(d)
    except OSError:
        pass
    for s in (a, b):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
def dial(local):
    if not local.startswith("/"):
        host, _, port = local.rpartition(":")
        return socket.create_connection((host.strip("[]"), int(port)))
    d = socket.socket(socket.AF_UNIX)
    d.connect(local)
    return d
def serve(ear, local):
    while True:
        c, _ = ear.accept()
        try:
            d = dial(local)
        except OSError:
            c.close()
            continue
        for x, y in ((c, d), (d, c)):
            threading.Thread(target=pump, args=(x, y), daemon=True).start()
if pairs:
    os.umask(0o177)
for remote, local in zip(pairs[::2], pairs[1::2]):
    ear = socket.socket(socket.AF_UNIX)
    ear.bind(remote)
    ear.listen()
    threading.Thread(target=serve, args=(ear, local), daemon=True).start()
if words == "-N":
    os.read(0, 1)                           # ssh 가 죽었다
    os._exit(0)
agent = {python!r} + " " + {agent!r}
if "SSH_ORIGINAL_COMMAND" in os.environ:
    words = agent
else:
    words = words.replace({python!r} + " " + {real!r}, agent)
p = subprocess.Popen(["/bin/sh", "-c", words], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
def down():
    while True:
        d = os.read(0, 65536)
        if not d:
            p.stdin.close()
            return
        try:
            p.stdin.write(d)
            p.stdin.flush()
        except OSError:
            pass
threading.Thread(target=down, daemon=True).start()
while True:
    d = os.read(p.stdout.fileno(), 65536)
    if not d:
        break
    os.write(1, d)
rc = p.wait()
os._exit(rc)
"""

AGENT = """import os, sys
sys.path.insert(0, {wd!r})
import pcagent
for k, v in {const!r}.items():
    assert hasattr(pcagent, k)
    setattr(pcagent, k, v)
{more}
if not os.environ.get("SSH_ORIGINAL_COMMAND", "").startswith("code-"):
    with open({pids!r}, "a") as f:
        f.write(str(os.getpid()) + "\\n")
sys.exit(pcagent.main(sys.argv, dict(os.environ)))
"""


FEEDER = """import json, os, sys, time
D = os.path.dirname(os.path.abspath(__file__))
def note(name, text):
    with open(os.path.join(D, name), "a") as f:
        f.write(text + "\\n")
def send(head, data=b""):
    sys.stdout.buffer.write(json.dumps(dict(head, len=len(data)) if data else head).encode() + b"\\n" + data)
    sys.stdout.buffer.flush()
note("args", json.dumps(sys.argv[1:]))
note("pids", str(os.getpid()))
try:
    how = open(os.path.join(D, "how")).read()
except FileNotFoundError:
    how = ""
exec(how)
for ln in sys.stdin:
    note("heard", ln.strip())
"""


# 짝이 진짜 `feeder.py` 말고 `Far.feeder` 가 놓은 것을 찾게 한다(`Far(more=CODE)`)
CODE = """
_code = os.path.join(os.path.dirname(os.path.abspath(__file__)), "code")
pcagent.feed_code = lambda root: _code if os.path.isfile(os.path.join(_code, "feeder.py")) else ""
pcagent.LINK_FEED_MIN_S, pcagent.LINK_FEED_GAP_S = 0.1, 0.4
pcagent.LINK_FEED_QUIET_S = float(os.environ.get("FEED_QUIET", 30))
"""


# 짝이 `<PC 쪽 자리>/pcagent.py` 로 깔린 꼴 — 제 곁에 관제소 코드가 없어 `code` 링크의 것을 띄운다
PLACED = """
pcagent.__file__ = os.path.join(pcagent.ROOT, "pcagent.py")
pcagent.LINK_FEED_MIN_S, pcagent.LINK_FEED_GAP_S = 0.1, 30
"""


class Far:
    """짧은 임시 폴더 하나 — `home`(관제소 PC 의 상태 뿌리), `far`(작업자의 것), 가짜 프로그램 `bin`."""

    def __init__(self, const=None, more=""):
        self.d = shortdir.make("wdlk-")
        self.home, self.far, self.bin = (os.path.join(self.d, x) for x in ("h", "f", "bin"))
        self.pchome = os.path.join(self.d, "pc")         # 작업자의 홈. 코드를 놓는 자리가 여기서 나온다
        for d in (self.home, self.far, self.bin, self.pchome):
            os.mkdir(d, 0o700)
        self.log, self.mode, self.pids, agent = (os.path.join(self.d, x) for x in ("ssh.log", "mode", "pids", "agent.py"))
        names = dict(python=sys.executable, log=self.log, mode=self.mode, sshd=os.path.join(self.bin, "sshd-session"),
                     agent=agent, pchome=self.pchome, real=os.path.join(WD, "pcagent.py"))
        with open(agent, "w", encoding="utf-8") as f:
            f.write(AGENT.format(wd=WD, const=dict(FAST, **(const or {})), pids=self.pids, more=more))
        for name, text in (("ssh", SSH), ("sshd-session", SSHD)):
            p = os.path.join(self.bin, name)
            with open(p, "w", encoding="utf-8") as f:
                f.write(text.format(**names))
            os.chmod(p, 0o755)
        self.procs, self.ears = [], []

    def feeder(self, how=""):
        """가짜 `feeder.py` 를 놓는다 — `how` 를 돌리고 표준 입력이 닫힐 때까지 받은 말을 적는다. 짝이 이 폴더만 보게 하려면 `CODE`."""
        d = os.path.join(self.d, "code")
        os.makedirs(d, exist_ok=True)
        for name, text in (("how", how), ("feeder.py", FEEDER)):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)

    def fed(self, name):
        """가짜 feeder 가 적은 줄들 — `args`·`pids`·`heard`."""
        try:
            with open(os.path.join(self.d, "code", name), encoding="utf-8") as f:
                return [json.loads(x) for x in f]
        except FileNotFoundError:
            return []

    def env(self, **more):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "SSH_"))}
        return dict(env, WATCHDOG_HOME=self.home, WATCHDOG_PC_SSH=os.path.join(self.bin, "ssh"), **more)

    def owner(self, where, here, gen):
        with open(os.path.join(where, "owner.json"), "w", encoding="utf-8") as f:
            json.dump({"here": here, "gen": gen, "owner": "tower"}, f)

    def spawn(self, argv, **kw):
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, **kw)
        self.procs.append(p)
        return p

    def door(self):
        """문 대신 받은 글을 되돌려 주는 소켓."""
        run = os.path.join(self.home, "run")
        os.makedirs(run, mode=0o700, exist_ok=True)
        ear = socket.socket(socket.AF_UNIX)
        ear.bind(os.path.join(run, "door.sock"))
        ear.listen()
        self.ears.append(ear)

        def go():
            while True:
                try:
                    s, _ = ear.accept()
                except OSError:
                    return
                with s:
                    s.sendall(s.recv(100).upper())
        threading.Thread(target=go, daemon=True).start()

    def agents(self):
        try:
            with open(self.pids, encoding="ascii") as f:
                return [int(x) for x in f]
        except FileNotFoundError:
            return []

    def calls(self, more=""):
        """부른 ssh 의 인자들. `more` 가 `.code` 면 코드를 놓는 것들이고 `.far` 면 창구의 것들이다."""
        try:
            with open(self.log + more, encoding="utf-8") as f:
                return [json.loads(x) for x in f]
        except FileNotFoundError:
            return []

    def close(self):
        for ear in self.ears:
            ear.close()
        for pid in self.living():
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        for p in self.procs:
            p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()
        shutil.rmtree(self.d, ignore_errors=True)

    def living(self):
        """이 폴더의 글자를 명령줄에 든 산 프로세스 — 고아가 남았나를 본다."""
        out = []
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    if self.d.encode() in f.read() and int(pid) != os.getpid():
                        out.append(int(pid))
            except OSError:
                pass
        return out

    def ends(self, name, window=False):
        """다리의 ssh(`ssh`)나 그 저쪽 끝(`sshd-session`)의 번호들. `window` 면 창구의 것이다."""
        out = []
        for pid in self.living():
            with contextlib.suppress(OSError), open(f"/proc/{pid}/comm") as f, open(f"/proc/{pid}/cmdline", "rb") as g:
                words = g.read().split(b"\0")
                out += [pid] * (f.read().strip() == name and (b"-N" in words) == window)
        return out


def ask(home, text=b"ping", name="db.sock"):
    """`db.sock`(이나 그 곁의 `name`) 으로 한 마디 — 다리가 이어졌고 문이 있으면 `PING` 이 온다. 아니면 빈 글."""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5)
        try:
            s.connect(os.path.join(home, "run", name))
            s.sendall(text)
            return s.recv(100)
        except OSError:
            return b""


def wait(fn, sec=60):
    """`fn()` 이 참이 될 때까지. 끝내 아니면 시험이 진다."""
    until = time.monotonic() + sec
    while True:
        got = fn()
        if got:
            return got
        assert time.monotonic() < until, "기다리던 것이 안 됐다"
        time.sleep(0.03)
