"""가짜 `systemd-run`·`systemctl` — 가상 PC 에는 사용자 systemd 가 없어, 다리와 옮기기의 유닛을 이 프로그램이 띄우고 멈춘다(이슈 #20676 판 7).

관제소 PC 의 `~/.local/bin/systemd-run` 과 `systemctl` 이 이것을 부른다(`moving.Units.put`). 관제소가 쓰는 만큼만 흉내 낸다: 이름이 같은 산 유닛이 있으면
「already」로 지고, `Restart=always` 면 되살리고(`RestartPreventExitStatus` 는 지킨다), `stop` 은 본체에만 TERM 을 준 뒤 10초면 무리를 죽이고, 없는 유닛은
5 다. `~/.config/systemd/user` 의 유닛 파일도 읽어 켜고 끄며, 소켓 유닛은 듣다가 첫 연결에 서비스를 띄운다. 타이머는 켜졌는지만 적는다. 유닛마다 감독 프로세스 하나가 `~/fake/units/<이름>` 에 제 번호를 적고, 나온 글은 `<이름>.log` 에 있다."""
import contextlib
import ctypes
import glob
import os
import re
import select
import shlex
import signal
import socket
import subprocess
import sys
import time

if not os.path.exists(os.path.expanduser("~/.vpc")):
    sys.exit("units: 가상 PC 안에서만 돈다")
TOP = os.path.expanduser("~/fake/units")
FILES = os.path.expanduser("~/.config/systemd/user")            # 유닛 파일로 깐 것. 여기 있는 이름은 `start`·`enable` 이 된다
RUN = f"/run/user/{os.getuid()}"
MARKS = RUN + "/fake-units"                                     # 켜진 타이머. 전원이 나가면 함께 사라진다
KEEP = ("HOME", "USER", "LOGNAME", "SHELL", "LANG", "PATH", "WATCHDOG_PC_SSH", "WATCHDOG_PC_KEY")      # 뒤의 둘은 가상 PC 의 ssh 가 제 설정만 읽게 하는 것이다


def bare(name):
    return name.removesuffix(".service")


def alive(name):
    """→ 감독의 번호, 없으면 0."""
    try:
        with open(os.path.join(TOP, name), encoding="utf-8") as f:
            pid = int(f.read())
        with open(f"/proc/{pid}/cmdline", encoding="utf-8") as f:
            return pid if f"\0{name}\0" in f.read() else 0
    except (OSError, ValueError):
        return 0


def supervise(name, again, never, cwd, argv):
    stop, p = [], None

    def term(*_):
        stop.append(1)
        if p and p.poll() is None:
            p.terminate()
    signal.signal(signal.SIGTERM, term)
    while True:
        p = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, start_new_session=True)
        end = 0
        while p.poll() is None:
            time.sleep(0.05)
            if stop:
                end = end or time.monotonic() + 10
                if time.monotonic() > end:
                    break
        try:
            os.killpg(p.pid, signal.SIGKILL)        # 유닛이 끝나면 딸린 것도 죽는다
        except ProcessLookupError:
            pass
        rc = p.wait()
        print(f"[units] {name} 끝 {rc}", flush=True)
        if stop or not again or rc in never:
            break
        time.sleep(2)
    os.unlink(os.path.join(TOP, name))


def run(args):
    cut = next(i for i, a in enumerate(args) if a == "--" or not a.startswith("-"))
    opts, argv = args[:cut], args[cut + (args[cut] == "--"):]
    val = {k: v for k, _, v in (o.partition("=") for o in opts)}
    props = dict(o.split("=", 2)[1:] for o in opts if o.startswith("--property="))
    name = bare(val.get("--unit") or f"run-{os.getpid()}")
    os.makedirs(TOP, exist_ok=True)
    if alive(name):
        sys.exit(f"Failed to start transient service unit: Unit {name}.service was already loaded")
    env = {k: os.environ[k] for k in KEEP if k in os.environ} | {k: v if eq else os.environ.get(k, "") for k, eq, v in (o[9:].partition("=") for o in opts if o.startswith("--setenv="))}      # 값 없이 이름만 주면 부른 쪽의 값이다
    if {"--wait", "--pipe", "--scope"} & set(opts):
        os.chdir(val.get("--working-directory", os.getcwd()))
        os.execvpe(argv[0], argv, env)
    with open(os.path.join(TOP, name + ".log"), "ab") as log:
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "supervise", name, str(props.get("Restart") == "always"),
                              props.get("RestartPreventExitStatus", "-1"), val.get("--working-directory", os.getcwd()), *argv],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env, start_new_session=True)
    with open(os.path.join(TOP, name), "w", encoding="utf-8") as f:
        f.write(str(p.pid))


# ── 유닛 파일(판 8) ─────────────────────────────────────────────────────────

def _text(name):
    with contextlib.suppress(OSError), open(os.path.join(FILES, name), encoding="utf-8") as f:
        return f.read()
    return ""


def _read(name):
    """유닛 파일 → `{줄 이름: [값…]}`, 없으면 None. 쓰는 지정자는 `%h`·`%t`·`%%` 셋뿐이다."""
    out, said = {}, _text(name)
    for line in said.splitlines():
        k, eq, v = line.partition("=")
        if eq and not line.lstrip().startswith(("#", ";")):
            out.setdefault(k.strip(), []).append(re.sub("%([%ht])", lambda m: {"%": "%", "h": os.path.expanduser("~"), "t": RUN}[m[1]], v.strip()))
    return out if said else None


def _wants(name):
    return glob.glob(os.path.join(glob.escape(FILES), "*.wants", name))


def _env(unit):
    env = {k: os.environ[k] for k in KEEP if k in os.environ}
    for rel in unit.get("EnvironmentFile", ()):
        with contextlib.suppress(OSError), open(rel.removeprefix("-"), encoding="utf-8") as f:
            env.update(ln.strip().split("=", 1) for ln in f if "=" in ln)
    return env | dict(x.split("=", 1) for v in unit.get("Environment", ()) for x in shlex.split(v))


def _up(name, args, env, cwd="/"):
    with open(os.path.join(TOP, name + ".log"), "ab") as log:
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), *args[:1], name, *args[1:]], stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env,
                             cwd=cwd, start_new_session=True)
    with open(os.path.join(TOP, name), "w", encoding="utf-8") as f:
        f.write(str(p.pid))


def listening(name, at, *argv):
    """소켓 유닛 — 듣다가 첫 연결이 오면 서비스를 띄우고 그 소켓을 3번으로 넘긴다. 서비스가 끝나면 다시 듣는다."""
    host, _, port = at.rpartition(":")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with socket.create_server((host.strip("[]"), int(port)), backlog=128) as ear:
        print(f"[units] {name} 듣는다 {at}", flush=True)
        while True:
            select.select([ear], [], [])
            pid = os.fork()
            if not pid:
                signal.signal(signal.SIGTERM, signal.SIG_DFL)
                ctypes.CDLL(None).prctl(1, signal.SIGTERM)          # 유닛이 걷히면 함께 끝난다
                os.dup2(ear.fileno(), 3)
                os.execve(argv[0], argv, {**os.environ, "LISTEN_FDS": "1", "LISTEN_PID": str(os.getpid())})
            print(f"[units] {name} 의 서비스 끝 {os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])}", flush=True)


def start(name):
    unit = _read(name)
    if unit is None:
        return f"Failed to start {name}: Unit {name} not found."
    if active(name):
        return ""
    os.makedirs(TOP, exist_ok=True)
    if name.endswith((".timer", ".path")):          # 켜진 것만 적는다. 때마다 할 일은 시험이 서비스를 켜서 한다
        os.makedirs(MARKS, exist_ok=True)
        open(os.path.join(MARKS, name), "w").close()
        return ""
    if name.endswith(".socket"):
        argv = shlex.split(_read(name.removesuffix(".socket") + ".service")["ExecStart"][0])
        _up(name, ["listening", unit["ListenStream"][0], *argv], _env({}))
        end = time.monotonic() + 5
        while time.monotonic() < end:
            time.sleep(0.05)
            with contextlib.suppress(OSError), socket.create_connection(unit["ListenStream"][0].rsplit(":", 1), 1):
                return ""
            if not alive(name):
                break
        return f"Job for {name} failed."
    env, argv = _env(unit), shlex.split(unit["ExecStart"][0])
    if unit.get("Type") == ["oneshot"]:
        with open(os.path.join(TOP, name + ".log"), "ab") as log:
            rc = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env, cwd=os.path.expanduser("~")).returncode
        return f"Job for {name} failed ({rc})." if rc else ""
    _up(bare(name), ["supervise", str(unit.get("Restart") == ["always"]), (unit.get("RestartPreventExitStatus") or ["-1"])[0], os.path.expanduser("~"), *argv], env)
    return ""


def active(name):
    return os.path.exists(os.path.join(MARKS, name)) or bool(alive(bare(name)))


def stop(names, wait=True):
    """→ 돌던 것의 수."""
    n, pids = 0, []
    for name in names:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(os.path.join(MARKS, name))
            n += 1
        if p := alive(bare(name)):
            pids.append(p)
            os.kill(p, signal.SIGTERM)
    while wait and any(os.path.exists(f"/proc/{p}") for p in pids):
        time.sleep(0.05)
    return n + len(pids)


def enable(names):
    for n in names:
        unit = _read(n)
        if unit is None:
            sys.exit(f"Failed to enable unit: Unit {n} does not exist")
        for target in unit.get("WantedBy", ()):
            os.makedirs(os.path.join(FILES, target + ".wants"), exist_ok=True)
            with contextlib.suppress(FileExistsError):
                os.symlink(os.path.join(FILES, n), os.path.join(FILES, target + ".wants", n))


def ctl(args):
    with contextlib.suppress(FileNotFoundError), open(os.path.expanduser("~/fake/ctl-fails"), encoding="utf-8") as f:       # 그 낱말이 든 명령은 진다
        if any(w and w in " ".join(args) for w in f.read().split("\n")):
            sys.exit("units: 지라고 한 명령이다")
    words, flags = [a for a in args if not a.startswith("-")], {a for a in args if a.startswith("-")}
    verb, names = words[0] if words else "", words[1:]
    if verb == "is-active":
        got = [active(n) for n in names]
        print("\n".join("active" if x else "inactive" for x in got))
        sys.exit(0 if any(got) else 3)
    if verb == "is-enabled":
        got = ["enabled" if _wants(n) else "disabled" if _text(n) else "not-found" for n in names]
        print("\n".join(got))
        sys.exit(0 if "enabled" in got else 1)
    if verb == "stop":
        sys.exit(0 if stop(names, "--no-block" not in flags) or any(_text(n if "." in n else n + ".service") for n in names) else 5)
    if verb in ("start", "restart"):
        if verb == "restart":
            stop(names)
        if bad := [x for n in names if (x := start(n if "." in n else n + ".service"))]:
            sys.exit("\n".join(bad))
    elif verb == "enable":
        enable(names)
        if "--now" in flags and (bad := [x for n in names if (x := start(n))]):
            sys.exit("\n".join(bad))
    elif verb == "disable":
        for p in (p for n in names for p in _wants(n)):
            os.unlink(p)
        if "--now" in flags:
            stop(names)
    elif verb == "is-system-running":
        print("running")
    elif verb == "show":
        # `-P 이름` 이나 `-p 이름` 다음의 낱말이 유닛이다. 도는가와, 파일이 마지막 daemon-reload 뒤에 바뀌었나만 안다
        unit = names[-1] if names else ""
        if "NeedDaemonReload" in args:
            path, read = os.path.join(FILES, unit if "." in unit else unit + ".service"), os.path.join(TOP, ".reloaded.log")
            fresh = not os.path.exists(path) or os.path.exists(read) and os.stat(path).st_ctime_ns <= os.stat(read).st_mtime_ns
            print("no" if fresh else "yes")
            return
        print("\n".join(("" if "-P" in flags else "ActiveState=") + ("active" if active(unit) else "inactive") for k in ["ActiveState"] if k in args or f"--property={k}" in args))
    elif verb == "daemon-reload":
        reloaded()
    elif verb not in ("reset-failed", "set-property"):
        sys.exit(f"units: 모르는 명령 {args}")


def reloaded():
    os.makedirs(TOP, exist_ok=True)
    with open(os.path.join(TOP, ".reloaded.log"), "w", encoding="utf-8"):
        pass


def boot():
    """PC 가 켜진 뒤 사용자 systemd 가 하는 일(linger 가 켜져 있다) — 켜 둔 유닛을 띄운다."""
    reloaded()
    for n in sorted({os.path.basename(p) for p in glob.glob(os.path.join(glob.escape(FILES), "*.wants", "*"))}, key=lambda n: (n.endswith(".service"), n)):
        print(n, start(n) or "떴다", flush=True)


if __name__ == "__main__":
    what, *rest = sys.argv[1:]
    if what == "supervise":
        supervise(rest[0], rest[1] == "True", set(map(int, rest[2].split())), rest[3], rest[4:])
    elif what == "listening":
        listening(*rest)
    elif what == "boot":
        boot()
    elif what == "loginctl":
        print("yes")                # linger
    else:
        {"systemd-run": run, "systemctl": ctl}[what](rest)
