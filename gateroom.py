"""gateroom — 머지 게이트가 도는 동안 Claude 세션의 무거운 실행을 게이트 뒤로 세운다(이슈 #20816).

12-29 밤 11시의 게이트는 24코어 가운데 9코어만 받아 30분을 돌았다. 세션의 pytest 는 `fullslots.step_aside` 가 스스로 물러나지만, 세션이
띄운 브라우저 하네스(`node …mjs` 아래 Chromium)와 스크립트는 로그인 칸(`session-<N>.scope`, 가중치 100)에 남아 게이트가 든 사용자 매니저
칸(100)과 똑같이 나눠 가졌다. 그래서 워커가 게이트를 기다리는 동안(`held`) `TICK_SEC` 마다 로그인 칸을 훑어, Claude 가 띄운 실행 묶음이
`BUSY_CORES` 넘게 쓰고 있으면 세션의 시험과 같은 칸(`fullslots.LOW_SLICE`, 게이트 20 대 5)으로 옮긴다.

묶음은 Claude 프로세스가 바로 띄운 것(없으면 고아가 된 꼭대기)과 그 자손 전부다. 옮기지 않는 것: Claude 자신, 사람이 터미널에서 띄운 것
(꼭대기에 `CLAUDECODE=1` 이 없다), 이미 제 칸이 있는 것(서비스, 게이트, 낮춘 이슈). 멈추거나 죽이지 않으며, 가중치는 다툴 때만 먹어서
게이트가 끝나면 옮긴 실행도 제 속도로 돈다. 그래서 되돌리지 않는다. 못 옮기면 말없이 그대로 둔다. 끄는 자리는 설정 `gate.room` 이다."""
import contextlib
import os
import re
import threading
import time

import fullslots
import issuelow

OFF_ENV = "WATCHDOG_GATE_ROOM"        # `0` 이면 아무것도 안 한다 — 루트 conftest 가 걸어, 시험이 진짜 세션의 프로세스를 옮기지 않게 한다
TICK_SEC = 10
BUSY_CORES = 0.5            # 묶음이 이만큼(코어) 넘게 쓰면 옮긴다 — 셸 명령과 편집은 여기 안 든다
_HZ = os.sysconf("SC_CLK_TCK")
_CLAUDE = re.compile(r"claude|\d+\.\d+\.\d+")      # Claude 본체의 이름(comm)은 판 번호다
_LOGIN = re.compile(r"/session-[^/]+\.scope$")


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return b""


def login_procs(proc_root="/proc"):
    """로그인 칸과 낮은 칸의 프로세스 → `{pid: (부모, 시작 틱, 쓴 CPU 초, 이름, 낮은 칸인가)}`."""
    out = {}
    for d in os.listdir(proc_root):
        if not d.isdigit():
            continue
        cg = issuelow.cgroup_of(proc_root, d)
        low = f"/{fullslots.LOW_SLICE}/" in cg
        if not low and not _LOGIN.search(cg):
            continue
        raw = _read(f"{proc_root}/{d}/stat")
        try:
            end = raw.rindex(b")")
            f = raw[end + 2:].split()
            out[int(d)] = (int(f[1]), int(f[19]), (int(f[11]) + int(f[12])) / _HZ, raw[raw.index(b"(") + 1:end].decode(errors="replace"), low)
        except (ValueError, IndexError):        # 그 사이 끝났다
            pass
    return out


def bundles(procs, launched):
    """옮길 수 있는 묶음 `{꼭대기 pid: [pid, …]}`. 꼭대기는 Claude 나 이 표 밖을 부모로 둔 것이고, `launched(pid)` 가 참이어야 한다(Claude 가 띄웠다).
    부모가 벌써 낮은 칸에 있으면 옮기는 사이 태어난 자식이라 그대로 따라간다."""
    out, tops = {}, {}

    def top(pid):
        path = []
        while pid not in tops:
            path.append(pid)
            up = procs.get(procs[pid][0])
            if up is None or up[4] or _CLAUDE.fullmatch(up[3]):
                tops[pid] = pid
            else:
                pid = procs[pid][0]
        for p in path:
            tops[p] = tops[pid]
        return tops[pid]
    for pid, (_up, _start, _cpu, name, low) in procs.items():
        if not low and not _CLAUDE.fullmatch(name):
            out.setdefault(top(pid), []).append(pid)
    return {t: sorted(ps) for t, ps in out.items() if _follows(procs, t) or launched(t)}


def _follows(procs, pid):
    up = procs.get(procs[pid][0])
    return up is not None and up[4]


def busy(was, now, groups, sec):
    """앞 훑기(`was`) 뒤 `sec` 초 동안 `BUSY_CORES` 넘게 쓴 묶음의 pid 들. 낮은 칸의 자식은 쓴 양을 안 본다. 앞 훑기에 없던 것은 태어난 뒤 쓴 만큼이다."""
    out = []
    for t, ps in groups.items():
        used = sum(now[p][2] - (was[p][2] if p in was and was[p][1] == now[p][1] else 0) for p in ps)
        if _follows(now, t) or used >= BUSY_CORES * sec:
            out += ps
    return out


def _launched(pid, proc_root="/proc"):
    return b"CLAUDECODE=1" in _read(f"{proc_root}/{pid}/environ").split(b"\0")


class _Room:
    def __init__(self, backend=None, proc_root="/proc"):
        self.be = backend or issuelow.CgroupBackend(slice_=fullslots.LOW_SLICE)
        self.root, self.was, self.at, self.moved, self.n = proc_root, None, 0.0, 0, 0

    def sweep(self, clock=time.monotonic):
        """한 번 훑는다 → 옮긴 pid 들. 첫 훑기는 재기만 한다."""
        now, at = login_procs(self.root), clock()
        was, sec = self.was, at - self.at
        self.was, self.at = now, at
        if was is None:
            return []
        pids = busy(was, now, bundles(now, lambda p: _launched(p, self.root)), sec)
        if not pids:
            return []
        self.n += 1
        # 가중치가 먼저다 — 재부팅 뒤의 빈 칸은 100 이라 옮긴 것이 게이트를 앞선다(`fullslots.step_aside`)
        if self.be.run(["systemctl", "--user", "set-property", "--runtime", fullslots.LOW_SLICE, f"CPUWeight={fullslots.LOW_WEIGHT}"])[0] != 0:
            return []
        done, _bad = self.be._start_scope(f"wdtest-room{os.getpid()}-{time.time_ns()}.scope", fullslots.LOW_SLICE, pids)
        self.moved += len(done)
        return done


@contextlib.contextmanager
def held(on, room=None, tick=TICK_SEC):
    """이 블록이 도는 동안 자리를 낸다(`on` 이 거짓이거나 사용자 매니저가 없으면 아무것도 안 한다). 훑다가 난 일로 게이트를 세우지 않는다."""
    room = room or _Room()
    if not on or os.environ.get(OFF_ENV) == "0" or not room.be.available():
        yield room
        return
    stop = threading.Event()

    def loop():
        while True:
            with contextlib.suppress(Exception):
                room.sweep()
            if stop.wait(tick):
                return
    t = threading.Thread(target=loop, name="gate-room", daemon=True)
    t.start()
    try:
        yield room
    finally:
        stop.set()
        t.join(tick)
