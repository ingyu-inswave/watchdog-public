"""다리 시험의 가짜 `ssh` 와 `sshd`(이슈 #20676) — `-R` 의 유닉스 소켓을 이어 주고 명령을 돌린다. `sshd-session` 은 진짜처럼 따로 도는
프로세스이고 이름도 같다. 죽어도 소켓 파일은 남는다(실물이 그렇다)."""
import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAST = {"LINK_PULSE_S": 0.2, "LINK_QUIET_S": 3, "LINK_SOCK_S": 1}

SSH = """#!{python}
import json, os, subprocess, sys
a, far = sys.argv[1:], os.environ.get("FAKE_FAR", "")
with open({log!r}, "a") as f:
    f.write(json.dumps(a) + "\\n")
try:
    mode = open({mode!r}).read()
except FileNotFoundError:
    mode = ""
if mode == "refused":
    sys.exit("ssh: connect to host x port 22: Connection refused")
remote, _, local = a[a.index("-R") + 1].partition(":") if "-R" in a else ("-", "", "-")
if far:
    remote = remote.replace(os.environ["WATCHDOG_HOME"], far)
if remote != "-" and not os.path.isdir(os.path.dirname(remote)):
    sys.exit("Error: remote port forwarding failed for listen path " + remote)
env = dict(os.environ, SSH_CONNECTION="127.0.0.1 1 127.0.0.1 22")
if far:
    env.update(WATCHDOG_HOME=far, SSH_ORIGINAL_COMMAND=a[-1])
p = subprocess.Popen([{sshd!r}, remote, local, a[-1]], env=env, start_new_session=True)
sys.exit(p.wait() and "Connection to localhost closed by remote host." or 0)
"""

SSHD = """#!{python}
import os, socket, subprocess, sys, threading
remote, local, words = sys.argv[1:]
def pump(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d:
                break
            b.sendall(d)
    except OSError:
        pass
    for s in (a, b):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
def serve(ear):
    while True:
        c, _ = ear.accept()
        d = socket.socket(socket.AF_UNIX)
        try:
            d.connect(local)
        except OSError:
            c.close()
            continue
        for x, y in ((c, d), (d, c)):
            threading.Thread(target=pump, args=(x, y), daemon=True).start()
if remote != "-":
    ear = socket.socket(socket.AF_UNIX)
    os.umask(0o177)
    ear.bind(remote)
    ear.listen()
    threading.Thread(target=serve, args=(ear,), daemon=True).start()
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
with open({pids!r}, "a") as f:
    f.write(str(os.getpid()) + "\\n")
sys.exit(pcagent.main(sys.argv, dict(os.environ)))
"""


class Far:
    """짧은 임시 폴더 하나 — `home`(관제소 PC 의 상태 뿌리), `far`(작업자의 것), 가짜 프로그램 `bin`."""

    def __init__(self, const=None, more=""):
        self.d = tempfile.mkdtemp(prefix="wdlk-")
        self.home, self.far, self.bin = (os.path.join(self.d, x) for x in ("h", "f", "bin"))
        for d in (self.home, self.far, self.bin):
            os.mkdir(d, 0o700)
        self.log, self.mode, self.pids, agent = (os.path.join(self.d, x) for x in ("ssh.log", "mode", "pids", "agent.py"))
        names = dict(python=sys.executable, log=self.log, mode=self.mode, sshd=os.path.join(self.bin, "sshd-session"),
                     agent=agent, real=os.path.join(WD, "pcagent.py"))
        with open(agent, "w", encoding="utf-8") as f:
            f.write(AGENT.format(wd=WD, const=dict(FAST, **(const or {})), pids=self.pids, more=more))
        for name, text in (("ssh", SSH), ("sshd-session", SSHD)):
            p = os.path.join(self.bin, name)
            with open(p, "w", encoding="utf-8") as f:
                f.write(text.format(**names))
            os.chmod(p, 0o755)
        self.procs, self.ears = [], []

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

    def calls(self):
        try:
            with open(self.log, encoding="utf-8") as f:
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


def ask(home, text=b"ping"):
    """`db.sock` 으로 한 마디 — 다리가 이어졌고 문이 있으면 `PING` 이 온다. 아니면 빈 글."""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5)
        try:
            s.connect(os.path.join(home, "run", "db.sock"))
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
