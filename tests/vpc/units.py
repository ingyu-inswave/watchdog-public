"""가짜 `systemd-run`·`systemctl` — 가상 PC 에는 사용자 systemd 가 없어, 다리와 옮기기의 유닛을 이 프로그램이 띄우고 멈춘다(이슈 #20676 판 7).

관제소 PC 의 `~/.local/bin/systemd-run` 과 `systemctl` 이 이것을 부른다(`moving.Units.put`). 관제소가 쓰는 만큼만 흉내 낸다: 이름이 같은 산 유닛이 있으면
「already」로 지고, `Restart=always` 면 되살리고(`RestartPreventExitStatus` 는 지킨다), `stop` 은 본체에만 TERM 을 준 뒤 10초면 무리를 죽이고, 없는 유닛은
5 다. 유닛마다 감독 프로세스 하나가 `~/fake/units/<이름>` 에 제 번호를 적고, 나온 글은 `<이름>.log` 에 있다."""
import os
import signal
import subprocess
import sys
import time

if not os.path.exists(os.path.expanduser("~/.vpc")):
    sys.exit("units: 가상 PC 안에서만 돈다")
TOP = os.path.expanduser("~/fake/units")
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
        if stop or not again or rc == never:
            break
        time.sleep(2)
    os.unlink(os.path.join(TOP, name))


def run(args):
    opts, argv = args[:args.index("--")], args[args.index("--") + 1:]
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


def ctl(args):
    words = [a for a in args if not a.startswith("-")]
    if words[:1] == ["is-active"]:
        got = [bool(alive(bare(n))) for n in words[1:]]
        print("\n".join("active" if x else "inactive" for x in got))
        sys.exit(0 if any(got) else 3)
    if words[:1] == ["stop"]:
        pids = [p for n in words[1:] if (p := alive(bare(n)))]
        for p in pids:
            os.kill(p, signal.SIGTERM)
        while any(os.path.exists(f"/proc/{p}") for p in pids):
            time.sleep(0.05)
        sys.exit(0 if pids else 5)
    sys.exit(f"units: 모르는 명령 {args}")


if __name__ == "__main__":
    what, *rest = sys.argv[1:]
    if what == "supervise":
        supervise(rest[0], rest[1] == "True", int(rest[2]), rest[3], rest[4:])
    else:
        {"systemd-run": run, "systemctl": ctl}[what](rest)
