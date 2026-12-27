"""이슈 낮추기·되돌리기(이슈 #20268 Task 4) — 사람이 고른 이슈 하나의 프로세스를 남는 CPU 로만 돌게 하고, 되돌린다.

**왜 cgroup 인가**: 일반 사용자는 nice 19 를 0 으로 되돌리지 못한다(`RLIMIT_NICE` 0 — 12-15 실측, 설계서 §1). 그래서 낮추기는
사용자 systemd 의 낮은 가중치 칸(`wdlow.slice/wdlow-i<N>.scope`, `CPUWeight=1`)으로 옮기기 + ionice idle 이고, 되돌리기는 원래
cgroup 으로 옮기기 + ionice best-effort 4 다. nice 로 가는 길(`NiceBackend`)은 결정 20268.2 가 고를 수 있어 남겨 두고, 고르는 것은
설정이 아니라 모듈 상수 `BACKEND_KIND` 다(외부 계약·안전 막이 — CLAUDE.md 「개발 컨벤션」).

- 대상(`targets`): 열쇠가 `("issue", N)` 인 내 프로세스(`issueload` 매기기를 그대로 쓴다) 가운데 세션 본체, 콘솔 자신과 그 조상, pid 1 을 뺀 것.
  게이트·공유 데몬은 열쇠가 달라 처음부터 안 든다. 이미 낮게 도는 것(`ALREADY_LOW` — 머지 게이트 꼴 `esqgate.slice`, 다른 낮춤 칸)은 옮기지 않는다
  — 옮기면 되돌리기가 그것을 오히려 올린다.
- pid 재사용 막이: 옮기기 바로 전에 시작 틱을 다시 읽어 다르면 건너뛴다. 되돌릴 때도 `pid:시작 틱` 이 같아야 적어 둔 원래 자리로 보낸다.
- 상태 파일 `wdhome.path("issueload-low.json")` — `{"<N>": {"at", "by", "home", "restoring"?, "orig": {"<pid>:<start>": {"cg": "<cgroup 경로>",
  "io": [등급, 단계] | null}}}}`, 임시 파일 → `os.replace`. `io` 는 낮추기 전 ionice(`ionice -p`)이고 되돌릴 때 그 값으로, 모르면 best-effort 4 로 돌린다.
  끝난 프로세스의 칸은 저장 전에 지우고, 그 전에 가장 흔한 원래 자리를 `home` 에 남긴다.
- 되돌리기는 옮긴 뒤 칸을 다시 읽어 비었을 때만 상태에서 뺀다. 남은 것이 있으면 `restoring` 을 세워 두고(화면은 계속 「되돌리기」) 지키는 스레드가
  매 회차 다시 되돌린다 — 그 이슈에는 새 프로세스를 넣지 않는다.
- 지키는 스레드 `issue-low`(`KEEP_S` 마다 `keep_once`): 낮춘 이슈의 새 프로세스를 같은 칸으로 옮기고, 칸 안에서 태어났지만 그 이슈 몫이 아닌 것
  (공유 데몬·다른 이슈·세션 본체 — fork 는 cgroup 과 ionice 를 물려받는다)을 칸 밖으로 내보내며, 닫힌(`done`)·지워진 이슈의 낮춤은
  스스로 되돌린다. **사람이 낮추지 않은 이슈는 건드리지 않는다**(부하를 보고 스스로 낮추는 자동 통제는 합격선 밖).
- 이 모듈은 `console` 을 import 하지 않는다. 트래커는 쓸 때만 늦게 import 한다.

**다른 PC 의 세션**(이슈 #20676). 관제소는 그 이슈의 산 세션이 있는 PC 마다 부탁 `issue_low` 를 보내고(`far_send`), 그 PC 는 제 프로세스를 위와 같은
길로 옮긴다(`far_do`). 그 PC 의 몸통은 DB 를 못 여니 세션 번호 → 이슈는 관제소가 준 `sids` 로 안다. 새 프로세스를 지키는 스레드도 그 PC 의 부탁 자식이
돌린다(`start_far_thread`). 관제소는 어디를 낮췄나를 `issueload-far.json` `{"<PC>": {"<N>": {"at", "sids", "maybe"?, "restoring"?}}}` 에 적는다. `maybe` 는 보냈는데 됐는지
모르는 것이다. 낮추기는 여러 번 해도 같아 다음 회차가 다시 보낸다. `restoring` 은 사람이 되돌렸는데 그 PC 가 못 들은 것이다. 낮춘 이슈의 세션이 뒤에 어느 PC 에
뜨든 관제소의 지키는 스레드가 거기서도 낮추고, 이슈가 닫히면 되돌리라고 보낸다(`far_keep`)."""
import collections
import contextlib
import datetime as dt
import json
import os
import re
import subprocess
import threading
import time
import traceback

import boxstat
import issueload
import wdhome

SIDS_MAX = 64               # 부탁 하나에 싣는 세션 번호의 상한
FAR_RETRY_S = 60            # 안 들어준 다른 PC 에 다시 보내기까지
FAR_RESTORE_TRIES = 30      # 안 들리는 되돌리기를 이만큼 보내면 칸을 버리고 기록에 남긴다 — 그 PC 가 영영 못 들으면 끝없이 보낸다
KEEP_S = 10                 # 지키는 스레드 주기 — 낮춘 이슈의 새 프로세스를 이만큼 안에 옮긴다
SLICE = "wdlow.slice"
CPU_WEIGHT = 1              # 안전 막이 — 다른 일이 CPU 를 원하면 이 칸은 거의 못 받는다(기본 100 대비 1)
HOME_SLICE = "app.slice"    # 원래 자리도 그 부모 slice 도 모를 때 돌려보낼 새 scope 의 자리
ALREADY_LOW = (SLICE, "esqgate.slice")      # 이 slice 밑은 이미 낮게 돈다(`claude_run.low_prio_prefix` 가 머지 게이트 꼴 실행을 esqgate 에 띄운다)
CG_ROOT = "/sys/fs/cgroup"
RUN_TIMEOUT_S = 15
BACKEND_KIND = "cgroup"     # "cgroup" | "nice" — 결정 20268.2 가 nice 를 고르면 여기만 바꾼다
NO_SYSTEMD = "이 머신에서는 낮출 수 없다(사용자 systemd 없음)"
LOWER_CONFIRM = "이 이슈 실행을 남는 CPU 로만 돌게 한다. 그 이슈 시험이 느려져 시간 초과로 질 수 있다. 되돌리기로 돌아온다."

STATE_PATH = ""             # 시험 격리 자리 — 루트 conftest 가 시험마다 tmp 경로로 덮는다. 비면 부를 때 환경 → wdhome 뿌리에서 정한다
# 사본 콘솔이 상태 파일을 제 실행 디렉터리로 돌리는 환경 값 — 미리 짓기 프로세스(`prebuild_worker`)가 물려받아 목록·폰 시트도
# 같은 파일을 읽는다. 콘솔 프로세스 안 대입(`STATE_PATH`)만 하면 목록은 라이브 파일을 읽어 낮춘 뒤에도 「낮추기」를 그렸다(독립 확인 12-15)
STATE_ENV = "WATCHDOG_ISSUELOW_STATE"

_LOCK = threading.RLock()   # 요청 스레드의 낮추기·되돌리기와 지키는 스레드가 상태 파일·옮기기를 한 줄로 한다
_BG = re.compile(r"[0-9a-f]{8}")               # 부탁 `issue_low` 가 받는 세션 번호의 꼴
_DIGITS = re.compile(r"^\d+$")
_IO_LINE = re.compile(r"^(none|realtime|best-effort|idle)(?::\s*prio\s*(\d+))?\s*$")
_IO_CLASS = {"none": 0, "realtime": 1, "best-effort": 2, "idle": 3}


def scope_name(n):
    return f"wdlow-i{int(n)}.scope"


# ── 상태 파일 ──────────────────────────────────────────────────────────────

def _state_path():
    p = STATE_PATH or os.environ.get(STATE_ENV) or wdhome.path("issueload-low.json")
    wdhome.refuse_live_in_test(p, "낮춤 상태 파일")    # 시험이 이 기계의 실제 낮춤 상태를 읽고 쓰지 않게(이슈 #20411)
    return p


def load():
    """상태 dict — 없거나 깨졌으면 빈 값이다(깨진 파일로 화면이 서지 않게. 다음 쓰기가 덮는다)."""
    try:
        with open(_state_path(), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in got.items() if _DIGITS.match(str(k)) and isinstance(v, dict)} if isinstance(got, dict) else {}


def save(state):
    p = _state_path()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    tmp = f"{p}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, p)


def lowered():
    """낮춘 이슈 번호 집합."""
    return {int(k) for k in load()}


def _far_path():
    own = STATE_PATH or os.environ.get(STATE_ENV)         # 시험과 사본 콘솔은 제 상태 파일 곁에 둔다
    p = own + ".far" if own else wdhome.path("issueload-far.json")
    wdhome.refuse_live_in_test(p, "낮춤 상태 파일")
    return p


def far_load():
    """다른 PC 에서 낮춘 것 — 없거나 깨졌으면 빈 값이다."""
    try:
        with open(_far_path(), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return {pc: v for pc, v in got.items() if isinstance(v, dict)} if isinstance(got, dict) else {}


def _far_note(pc, n, ent):
    """`pc` 의 이슈 `n` 칸을 `ent` 로, None 이면 뺀다."""
    with _LOCK:
        state = far_load()
        cell = state.setdefault(pc, {})
        if ent is None:
            cell.pop(str(n), None)
        else:
            cell[str(n)] = ent
        if not cell:
            del state[pc]
        path = _far_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, path)


def far_lowered():
    """`{이슈 번호: [낮춘 다른 PC, …]}` — 다른 PC 가 없으면 파일을 안 읽는다."""
    import pcmark
    out = {}
    if pcmark.far():
        for pc, cell in sorted(far_load().items()):
            for k in cell:
                out.setdefault(int(k), []).append(pc)
    return out


# ── /proc 읽기 ─────────────────────────────────────────────────────────────

def _stat(proc_root, pid):
    """`(시작 틱, 부모 pid)` — 못 읽으면 None(끝난 프로세스)."""
    try:
        with open(f"{proc_root}/{pid}/stat", "rb", 0) as f:
            raw = f.read()
        _name, _used, _rss, start = boxstat.proc_stat(raw)
        return start, int(raw[raw.rindex(b")") + 1:].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def _start(proc_root, pid):
    got = _stat(proc_root, pid)
    return got[0] if got else None


def cgroup_of(proc_root, pid):
    """`/proc/<pid>/cgroup` 의 `0::<경로>` 줄의 경로 — 못 읽으면 빈 글."""
    try:
        with open(f"{proc_root}/{pid}/cgroup", encoding="utf-8") as f:
            for ln in f:
                if ln.startswith("0::"):
                    return ln[3:].strip()
    except OSError:
        pass
    return ""


def own_line(proc_root="/proc", pid=None):
    """콘솔 자신과 그 조상 pid 집합(1 포함) — 낮추기가 제 몸이나 부모를 늦추지 않게."""
    out, cur = set(), pid or os.getpid()
    while cur and cur not in out:
        out.add(cur)
        got = _stat(proc_root, cur)
        cur = got[1] if got else 0
    return out | {1}


def already_low(cg):
    """이미 낮게 도는 cgroup 인가 — `ALREADY_LOW` slice 밑."""
    return bool(cg) and any(f"/{s}/" in f"{cg}/" for s in ALREADY_LOW)


def io_of(run, pid):
    """`ionice -p <pid>` → `[등급, 단계]`(none 0·realtime 1·best-effort 2·idle 3) — 못 읽으면 None. pid 하나씩 묻는다(여럿이면 첫 실패에서 멈춘다)."""
    rc, out = run(["ionice", "-p", str(pid)])
    m = _IO_LINE.match(out.strip()) if rc == 0 else None
    return [_IO_CLASS[m.group(1)], int(m.group(2) or 0)] if m else None


def io_args(io):
    """되돌릴 ionice 인자 — 모르면 best-effort 4, none·idle 은 단계 없이."""
    if not io:
        return ["-c", "2", "-n", "4"]
    cls, lvl = int(io[0]), int(io[1])
    return ["-c", str(cls)] if cls in (0, 3) else ["-c", str(cls), "-n", str(lvl)]


def _rec(v):
    """`orig` 한 칸 → `{"cg", "io"}` — 예전 꼴(경로 글 하나)도 읽는다."""
    if isinstance(v, str):
        return {"cg": v, "io": None}
    if isinstance(v, dict):
        io = v.get("io")
        return {"cg": v.get("cg") or "", "io": list(io) if isinstance(io, (list, tuple)) and len(io) == 2 else None}
    return {"cg": "", "io": None}


def all_procs(proc_root="/proc"):
    """`[(pid, 시작 틱)]` — 지금 /proc 의 모든 프로세스, pid 순."""
    out = []
    try:
        names = os.listdir(proc_root)
    except OSError:
        return out
    for d in names:
        if d.isdigit():
            s = _start(proc_root, int(d))
            if s is not None:
                out.append((int(d), s))
    return sorted(out)


def targets(n, attr, proc_root="/proc", *, own=None, procs=None):
    """이슈 `n` 의 낮출 프로세스 `[(pid, 시작 틱)]` — 열쇠가 `("issue", n)` 이고 세션 본체·콘솔 줄(own)·pid 1 이 아닌 것."""
    skip = own if own is not None else own_line(proc_root)
    out = []
    held = getattr(attr, "held", None)
    with held() if held else contextlib.nullcontext():
        for pid, start in (procs if procs is not None else all_procs(proc_root)):
            if pid in skip or pid == 1:
                continue
            k, body = attr.key(pid, start)
            if k == ("issue", int(n)) and not body:
                out.append((pid, start))
    return out


# ── 옮기는 이(뒤판) ─────────────────────────────────────────────────────────

def _run(argv):
    """`(rc, 출력)` — 표준 출력과 오류를 합친다. 실행 못 하면 rc 127."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=RUN_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


Move = collections.namedtuple("Move", "pid dest slice io")    # 되돌릴 한 건 — 갈 cgroup(빈 글이면 `slice` 의 새 scope), 돌릴 ionice


def _ionice(run, pids, args):
    if not pids:
        return
    rc, _out = run(["ionice"] + args + ["-p"] + [str(p) for p in pids])
    if rc != 0 and len(pids) > 1:    # ionice 는 첫 실패에서 멈춘다 — 사이에 끝난 pid 가 있으면 하나씩 다시
        for p in pids:
            run(["ionice"] + args + ["-p", str(p)])


def _restore_io(run, pids, io):
    """`pids` 의 ionice 를 `io[pid]`(적어 둔 원래 값, 모르면 best-effort 4)로 — 같은 값끼리 한 번에."""
    by = {}
    for p in pids:
        by.setdefault(tuple(io_args(io.get(p))), []).append(p)
    for args, ps in by.items():
        _ionice(run, ps, list(args))


class CgroupBackend:
    """사용자 systemd 의 낮은 가중치 칸으로 옮기는 길(기본). `run(argv) -> (rc, 출력)`·`cg_root`·`proc_root` 는 시험이 갈아 끼운다."""

    name = "cgroup"
    cpu_restorable = True

    def __init__(self, run=None, cg_root=CG_ROOT, proc_root="/proc", slice_=SLICE, avail=None):
        self.run, self.cg_root, self.proc_root, self.slice = run or _run, cg_root, proc_root, slice_
        self._avail = avail

    def available(self):
        if self._avail is not None:
            return self._avail()
        import claude_run
        return claude_run.systemd_user_ok()

    def _unit_cg(self, unit=""):
        """유닛(빈 글이면 사용자 매니저 자신)의 cgroup 경로 — 없거나 떠 있지 않으면 빈 글."""
        rc, out = self.run(["systemctl", "--user", "show", "-P", "ControlGroup"] + ([unit] if unit else []))
        path = out.strip() if rc == 0 else ""
        return path if path.startswith("/") and os.path.isdir(self.cg_root + path) else ""

    def _base_cg(self):
        """사용자 매니저의 cgroup — 읽은 값만 들고 있는다(빈 값은 다음에 다시 묻는다)."""
        base = getattr(self, "_base", "")
        if not base:
            base = self._unit_cg()
            if base:
                self._base = base
        return base

    def home_slice(self, path):
        """원래 자리 `path` 의 부모 slice 유닛 이름 — 매니저 밑에 slice 가 없으면 `HOME_SLICE`(원래 자리가 사라졌을 때 새 scope 를 띄울 곳)."""
        base = self._base_cg()
        if not base or not path.startswith(base + "/"):
            return HOME_SLICE
        for part in reversed(path[len(base) + 1:].split("/")[:-1]):
            if part.endswith(".slice"):
                return part
        return HOME_SLICE

    def scope_path(self, n):
        return self._unit_cg(self.scope_name(n))

    def scope_name(self, n):
        return scope_name(n)

    def cgroup_of(self, pid):
        return cgroup_of(self.proc_root, pid)

    def movable(self, cg):
        """사용자 매니저 밑의 cgroup 인가 — 밖(ssh 로그인 session-N.scope 등)은 사용자 권한으로 못 옮긴다."""
        base = self._base_cg()
        return bool(base) and cg.startswith(base + "/")

    def members(self, n):
        """이슈 칸 안의 pid 들 — 칸이 없으면 빈 목록."""
        path = self.scope_path(n)
        if not path:
            return []
        return self._procs(path)

    def _procs(self, path):
        try:
            with open(f"{self.cg_root}{path}/cgroup.procs", encoding="utf-8") as f:
                return [int(x) for x in f.read().split() if x.isdigit()]
        except OSError:
            return []

    def _write(self, path, pids):
        done, bad = [], []
        for pid in pids:
            try:
                with open(f"{self.cg_root}{path}/cgroup.procs", "w", encoding="utf-8") as f:
                    f.write(str(pid))
                done.append(pid)
            except OSError:
                bad.append(pid)
        return done, bad

    @staticmethod
    def start_argv(unit, slice_, pids):
        """새 scope 를 띄우며 `pids` 를 넣는 `busctl` 명령(설계서 §1 실측 꼴)."""
        return (["busctl", "--user", "call", "org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                 "org.freedesktop.systemd1.Manager", "StartTransientUnit", "ssa(sv)a(sa(sv))", unit, "fail",
                 "2", "PIDs", "au", str(len(pids))] + [str(p) for p in pids] + ["Slice", "s", slice_, "0"])

    def _start_scope(self, unit, slice_, pids):
        rc, _out = self.run(self.start_argv(unit, slice_, pids))
        if rc != 0:                     # 실패로 남은 같은 이름 칸이 있으면 치우고 한 번 더 — 사이에 끝난 pid 도 뺀다
            self.run(["systemctl", "--user", "reset-failed", unit])
            pids = [p for p in pids if os.path.exists(f"{self.proc_root}/{p}")]
            if not pids:
                return [], []
            rc, _out = self.run(self.start_argv(unit, slice_, pids))
        return (list(pids), []) if rc == 0 else ([], list(pids))

    def _ionice(self, pids, args):
        _ionice(self.run, pids, args)

    def lower(self, n, pids):
        """`pids` 를 이슈 칸으로 → `(옮긴 것, 못 옮긴 것)`. 칸이 있으면 `cgroup.procs` 에 쓰고, 없으면 새 scope 를 띄운다."""
        if not pids:
            return [], []
        path = self.scope_path(n)
        moved, bad = self._write(path, pids) if path else self._start_scope(self.scope_name(n), self.slice, pids)
        if moved:
            self.run(["systemctl", "--user", "set-property", "--runtime", self.slice, f"CPUWeight={CPU_WEIGHT}"])
            self._ionice(moved, ["-c", "3"])
        return moved, bad

    def exists(self, cg):
        return bool(cg) and os.path.isdir(self.cg_root + cg)

    def restore(self, n, moves):
        """`moves` [`Move`] → `(되돌린 것, 못 한 것)`. 갈 곳이 빈 것은 `Move.slice` 마다 새 scope 하나로 모은다. ionice 는 `Move.io` 로 돌린다."""
        done, bad, homeless, io = [], [], {}, {}
        for mv in moves:
            io[mv.pid] = mv.io
            if not mv.dest:
                homeless.setdefault(mv.slice or HOME_SLICE, []).append(mv.pid)
                continue
            d, b = self._write(mv.dest, [mv.pid])
            done += d
            bad += b
        stamp = int(time.time())
        for i, (slice_, pids) in enumerate(sorted(homeless.items())):
            unit = f"wdback-i{int(n)}-{stamp}{f'-{i + 1}' if i else ''}.scope"
            d, b = self._start_scope(unit, slice_, pids)
            done += d
            bad += b
        _restore_io(self.run, done, io)
        return done, bad


class NiceBackend:
    """nice 로 가는 길(결정 20268.2 가 고를 수 있어 둔다) — 낮추기는 nice 19 + ionice idle, 되돌리기는 ionice 만이다.
    **CPU 는 되돌리지 못한다**(`RLIMIT_NICE` 0 — 일반 사용자는 nice 를 올리지 못한다). 그래서 `cpu_restorable` 이 거짓이다."""

    name = "nice"
    cpu_restorable = False

    def __init__(self, run=None, proc_root="/proc", setprio=None):
        self.run, self.proc_root = run or _run, proc_root
        self._setprio = setprio or (lambda pid, v: os.setpriority(os.PRIO_PROCESS, pid, v))

    def available(self):
        return True

    def cgroup_of(self, pid):
        return ""

    def movable(self, cg):
        return True

    def exists(self, cg):
        return False

    def members(self, n):
        return None             # 칸이 없다 — 되돌리기는 지금 그 이슈 대상을 본다

    def home_slice(self, path):
        return HOME_SLICE

    def lower(self, n, pids):
        done, bad = [], []
        for pid in pids:
            try:
                self._setprio(pid, 19)
                done.append(pid)
            except OSError:
                bad.append(pid)
        if done:
            self.run(["ionice", "-c", "3", "-p"] + [str(p) for p in done])
        return done, bad

    def restore(self, n, moves):
        pids = [mv.pid for mv in moves]
        _restore_io(self.run, pids, {mv.pid: mv.io for mv in moves})
        return pids, []


def make_backend(kind=None):
    return NiceBackend() if (kind or BACKEND_KIND) == "nice" else CgroupBackend()


BACKEND = make_backend()


# ── 낮추기·되돌리기 ─────────────────────────────────────────────────────────

def _now_iso():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _result(ok, moved, skipped, msg):
    return {"ok": ok, "moved": moved, "skipped": skipped, "msg": msg}


def _move_new(n, ent, be, attr, proc_root, own, procs=None):
    """이슈 `n` 의 대상 가운데 칸 밖의 것을 옮기고 원래 자리·ionice 를 `ent["orig"]` 에 적는다 → `(옮긴 수, 건너뛴 수)`.
    이미 낮게 도는 것(`already_low`)은 건너뛴 수에 넣지 않고 그대로 둔다."""
    inside = set(be.members(n) or ())
    todo, skipped, orig = [], 0, {}
    for pid, start in targets(n, attr, proc_root, own=own, procs=procs):
        if pid in inside:
            continue
        if already_low(cgroup_of(proc_root, pid)):     # 머지 게이트 꼴 낮은 실행·다른 낮춤 칸 — 옮기면 되돌리기가 올린다
            continue
        cg = be.cgroup_of(pid)
        if not be.movable(cg):
            skipped += 1
            continue
        if _start(proc_root, pid) != start:          # pid 재사용 막이 — 매긴 뒤 다른 프로세스가 그 번호를 받았다
            skipped += 1
            continue
        todo.append(pid)
        orig[f"{pid}:{start}"] = {"cg": cg, "io": io_of(be.run, pid)}
    moved, bad = be.lower(n, todo)
    keep = {str(p) for p in moved}
    ent.setdefault("orig", {}).update({k: v for k, v in orig.items() if k.split(":", 1)[0] in keep and (v["cg"] or v["io"])})
    return len(moved), skipped + len(bad)


def _prune(ent, proc_root):
    """끝난(시작 틱이 다른) 프로세스의 `orig` 칸을 지운다 → 지운 수. 지우기 전 가장 흔한 원래 자리를 `ent["home"]` 에 남긴다."""
    orig = ent.get("orig") or {}
    top = collections.Counter(_rec(v)["cg"] for v in orig.values() if _rec(v)["cg"]).most_common(1)
    if top and ent.get("home") != top[0][0]:
        ent["home"] = top[0][0]
    dead = []
    for k in orig:
        pid, _sep, start = k.partition(":")
        if not (pid.isdigit() and start.isdigit()) or _start(proc_root, int(pid)) != int(start):
            dead.append(k)
    for k in dead:
        del orig[k]
    return len(dead)


def lower(n, *, by="user", backend=None, attr=None, proc_root="/proc"):
    """사람이 고른 이슈 `n` 을 낮춘다 → `{ok, moved, skipped, msg}`. 지금 프로세스가 없어도 낮춤은 적힌다 — 새로 뜨는 것을 지키는 스레드가 옮긴다."""
    be = backend or BACKEND
    if not be.available():
        return _result(False, 0, 0, NO_SYSTEMD)
    n = int(n)
    with _LOCK:
        state = load()
        ent = state.get(str(n)) or {"at": _now_iso(), "by": by, "orig": {}}
        ent.pop("restoring", None)                   # 사람이 다시 낮췄다 — 되돌리는 중이던 것은 그만둔다
        moved, skipped = _move_new(n, ent, be, attr or issueload.ATTR, proc_root, own_line(proc_root))
        _prune(ent, proc_root)
        state[str(n)] = ent
        save(state)
    msg = f"프로세스 {moved}개를 낮은 CPU 칸으로 옮겼다" if moved else "지금 옮길 프로세스가 없다 — 새로 뜨는 것을 낮춘다"
    if skipped:
        msg += f"(못 옮긴 {skipped}개)"
    if not be.cpu_restorable:
        msg += " — CPU 우선순위는 되돌리지 못한다(nice)"
    return _result(True, moved, skipped, msg)


def _homes(ent, be):
    """`(가장 흔한 원래 자리 중 아직 있는 것 | "", 그 자리의 부모 slice)` — 원래 자리를 모르거나 다 사라졌을 때 쓰는 갈 곳."""
    orig = ent.get("orig") or {}
    counted = collections.Counter(_rec(v)["cg"] for v in orig.values() if _rec(v)["cg"]).most_common()
    ranked = [cg for cg, _c in counted if be.exists(cg)]
    hint = ent.get("home") or ""
    common = ranked[0] if ranked else (hint if hint and be.exists(hint) else "")
    top = counted[0][0] if counted else hint
    return common, (be.home_slice(top) if top else HOME_SLICE)


def _move_of(pid, start, ent, common, fallback, be):
    """되돌릴 한 건 — 적어 둔 원래 자리(시작 틱이 같고 아직 있을 때), 그 이슈에서 가장 흔한 원래 자리, 둘 다 없으면 새 scope
    (자리는 그 pid 의 원래 자리의 부모 slice, 모르면 그 이슈의 것). ionice 는 적어 둔 값, 모르면 None(best-effort 4)."""
    rec = _rec((ent.get("orig") or {}).get(f"{pid}:{start}")) if start is not None else _rec(None)
    if rec["cg"] and be.exists(rec["cg"]):
        return Move(pid, rec["cg"], "", rec["io"])
    if common:
        return Move(pid, common, "", rec["io"])
    return Move(pid, "", be.home_slice(rec["cg"]) if rec["cg"] else fallback, rec["io"])


def restore(n, *, backend=None, attr=None, proc_root="/proc"):
    """이슈 `n` 의 낮춤을 되돌린다 → `{ok, moved, skipped, msg}`. 옮긴 뒤 칸이 비었을 때만 상태에서 빼고, 남았으면 `restoring` 을
    세워 둔다(화면은 계속 「되돌리기」, 지키는 스레드가 다시 되돌린다)."""
    be = backend or BACKEND
    if not be.available():
        return _result(False, 0, 0, NO_SYSTEMD)
    n = int(n)
    with _LOCK:
        state = load()
        ent = state.get(str(n)) or {}
        common, fallback = _homes(ent, be)
        pids = be.members(n)
        if pids is None:                            # nice 길 — 칸이 없어 지금 그 이슈 대상을 본다
            pids = [p for p, _s in targets(n, attr or issueload.ATTR, proc_root)]
        moves = [_move_of(pid, _start(proc_root, pid), ent, common, fallback, be) for pid in pids]
        done, bad = be.restore(n, moves)
        left = be.members(n)
        kept = bool(left) and str(n) in state
        if kept:
            ent["restoring"] = True
            _prune(ent, proc_root)
            state[str(n)] = ent
        else:
            state.pop(str(n), None)
        save(state)
    msg = f"프로세스 {len(done)}개를 원래 자리로 되돌렸다" if done else "낮은 칸에 남은 프로세스가 없다 — 낮춤만 풀었다"
    if bad:
        msg += f"(못 되돌린 {len(bad)}개)"
    if kept:
        msg += f" — 칸에 남은 {len(left)}개는 지키는 스레드가 다시 되돌린다"
    if not be.cpu_restorable:
        msg += " — CPU 우선순위는 되돌리지 못한다(nice)"
    return _result(True, len(done), len(bad), msg)


def _evict(n, ent, be, attr, proc_root):
    """낮춘 칸 안에서 태어났지만 그 이슈 몫이 아닌 것(공유 데몬·다른 이슈·이슈 없는 세션·세션 본체)을 칸 밖으로 → 내보낸 수.
    fork 는 cgroup 과 ionice 를 물려받아, 여러 이슈가 같이 쓰는 gradle·kotlin 데몬이 낮은 칸에서 태어나면 다른 이슈까지 느려진다.
    갈 곳은 그 이슈의 가장 흔한 원래 자리(없으면 그 부모 slice 의 새 scope), ionice 는 best-effort 4."""
    inside = be.members(n)
    if not inside:
        return 0
    out = []
    held = getattr(attr, "held", None)
    with held() if held else contextlib.nullcontext():
        for pid in inside:
            start = _start(proc_root, pid)
            if start is None:
                continue
            k, body = attr.key(pid, start)
            if k != ("issue", n) or body:
                out.append(pid)
    if not out:
        return 0
    common, fallback = _homes(ent, be)
    done, _bad = be.restore(n, [Move(pid, common, "" if common else fallback, None) for pid in out])
    return len(done)


# ── 다른 PC ─────────────────────────────────────────────────────────────────

_FAR_ATTR = None        # 작업자의 매기는 이 — 세션 번호표가 바뀌면 새로 만든다(들고 있던 열쇠가 옛 표의 것이다)


def _far_issue(id8):
    """작업자: 세션 번호 → 관제소가 말해 준 이슈."""
    return next((int(n) for n, ent in load().items() if id8 in (ent.get("sids") or ())), None)


def _far_attr(fresh=False):
    global _FAR_ATTR
    if fresh or _FAR_ATTR is None:
        _FAR_ATTR = issueload.Attr(issue_of_job=_far_issue)
    return _FAR_ATTR


def far_do(op, n, sids, *, backend=None):
    """작업자: 부탁 `issue_low` 의 몸통 → `lower`·`restore` 의 답."""
    be = backend or BACKEND
    if op == "restore":
        return restore(n, backend=be, attr=_far_attr())
    if not be.available():
        return _result(False, 0, 0, NO_SYSTEMD)
    with _LOCK:
        state = load()
        ent = state.setdefault(str(n), {"at": _now_iso(), "by": "user", "orig": {}})
        ent["sids"] = sorted(sids)
        save(state)
        return lower(n, backend=be, attr=_far_attr(fresh=True))


def keep_far_once(**kw):
    """작업자: 지키는 스레드 한 회차 — 이슈가 닫혔나는 관제소가 보고 되돌리라고 보낸다."""
    return keep_once(attr=_far_attr(), issue_state=lambda n: "doing", log=lambda n, text: None, **kw)


def far_where(conn):
    """산 세션이 있는 이슈마다 `{이슈: {PC: [세션 번호]}}`, 이 PC 는 빈 글이다. 세션은 주 이슈 하나의 것이다 — 이 PC 의 매기기(`issueload.key_of`)와
    같은 잣대라, 물려 둔 둘째 이슈를 낮춘다고 세션이 통째로 낮춰지지 않는다. 등록부를 못 읽으면 `sessguard.RegistryError`."""
    import sessguard
    import sessionlist
    out = {}
    for r in sessguard.registry_rows():
        n = sessionlist.primary_issue(conn, r["bg"]) if r["bg"] and (not r.get("pc") or _BG.fullmatch(r["bg"])) else None
        if n is not None:
            out.setdefault(n, {}).setdefault(r.get("pc") or "", []).append(r["bg"])
    return {n: {pc: sorted(bgs) for pc, bgs in at.items()} for n, at in out.items()}


def far_spots(conn, n):
    """`far_where` 의 이슈 하나."""
    return far_where(conn).get(int(n), {})


def _told(conn, n, live):
    """작업자에 말해 줄 이슈 `n` 의 세션 번호 — 산 것 `live` 가 먼저고, 끝난 세션(남은 프로세스가 있을 수 있다)은 새것부터 `SIDS_MAX` 까지."""
    import sessionlist
    import tracker
    ended = [r["bg_id"] for r in tracker.sessions_for(conn, n) if _BG.fullmatch(r["bg_id"] or "") and sessionlist.primary_issue(conn, r["bg_id"]) == n]
    return sorted(list(dict.fromkeys([*live, *ended]))[:SIDS_MAX])


_TURN = {}              # 이슈 → 잠금. 사람의 낮추기·되돌리기와 지키는 스레드의 부탁이 엇갈리지 않게 이슈마다 한 줄로 한다
_LATER = {}             # (낮추기·되돌리기, PC, 이슈) → 다시 보낼 때(단조 시계). 안 들어준 PC 만 있다


def _turn(n):
    return _TURN.setdefault(int(n), threading.Lock())


def _far_later(op, n, pc, ok):
    if ok is False:
        _LATER[op, pc, int(n)] = time.monotonic() + FAR_RETRY_S
    else:
        _LATER.pop((op, pc, int(n)), None)


def _far_ask(op, n, pc, sids):
    """`(됐나 True|False|None(모른다), 그 PC 가 스스로 한 답인가, 글)`."""
    import errand
    import sessguard
    if why := sessguard.away_why(pc):
        return False, False, why
    try:
        got = errand.call(pc, "issue_low", {"op": op, "n": int(n), "sids": sids})
    except errand.Refused as e:
        return False, False, e.reason
    except errand.Unsure:
        return None, False, "보냈는데 됐는지 모른다"
    return bool(got.get("ok")), True, got.get("msg") or "까닭 없이 거절했다"


def far_send(op, n, pc, sids):
    """관제소: `pc` 에 부탁하고 어디가 낮은지 적는다 → `(됐나 True|False|None(모른다), 글)`. 글에는 PC 이름이 앞에 선다. 못 되돌린 칸에는 `restoring` 을
    남겨 지키는 스레드가 다시 되돌린다."""
    had = (far_load().get(pc) or {}).get(str(n))
    ok, told, text = _far_ask(op, n, pc, sids)
    _far_later(op, n, pc, ok)
    if ok:
        _far_note(pc, n, {"at": _now_iso(), "sids": sids} if op == "lower" else None)
    elif told and had and had.get("maybe"):          # 모르던 것의 끝 — 그 PC 가 못 낮춘다고 답했다
        _far_note(pc, n, None)
    elif op == "restore":
        if had:
            _far_note(pc, n, {**had, "restoring": True, "tries": had.get("tries", 0) + 1})
    elif ok is None:
        _far_note(pc, n, {"at": _now_iso(), "sids": sids, "maybe": True})
    return ok, text if text.startswith(pc) else f"{pc}: {text}"


def _said(op, said):
    """PC 마다의 `(됐나, 글)` 을 한 줄로 — 갈래가 섞이면 못 한 곳과 모르는 곳에 머리말을 붙인다."""
    done, lost, dark = ([t for ok, t in said if ok is want] for want in (True, False, None))
    if sum(map(bool, (done, lost, dark))) > 1:
        what = "낮추지" if op == "lower" else "되돌리지"
        lost, dark = (h + " · ".join(got) if got else "" for h, got in ((f"{what} 못한 곳 — ", lost), ("됐는지 모르는 곳 — ", dark)))
        return " · ".join(filter(None, (*done, lost, dark)))
    return " · ".join(done + lost + dark)


def act_all(op, conn, n):
    """관제소: 이슈 `n` 의 세션이 있는 PC 마다 낮추거나(`lower`) 낮춘 PC 마다 되돌린다(`restore`) → `{ok, maybe, msg}`. 하나라도 들었으면 `ok` 이고 못 들은 PC 는
    이름과 까닭이 글에 선다(`maybe` 는 됐는지 모르는 PC 가 있다, `again` 은 지키는 스레드가 다시 되돌린다). 다른 PC 가 없으면 이 PC 의 `lower`·`restore` 그대로다."""
    import pcmark
    here = lower if op == "lower" else restore
    if not pcmark.far():
        return here(n)
    with _turn(n):
        return _act_all(op, conn, n, here)


def _act_all(op, conn, n, here):
    if op == "lower":
        spots = far_spots(conn, n)
    else:
        spots = {pc: [] for pc in far_lowered().get(int(n), ())}
        if int(n) in lowered():
            spots[""] = []
    if not spots or "" in spots:
        first = here(n)
        said = [(first["ok"], first["msg"] if len(spots) < 2 else f"관제소 PC: {first['msg']}")]
    else:
        said = []
    said += [far_send(op, n, pc, _told(conn, int(n), live) if op == "lower" else []) for pc, live in sorted(spots.items()) if pc]
    return {"ok": any(ok for ok, _t in said), "maybe": any(ok is None for ok, _t in said), "msg": _said(op, said),
            "again": op == "restore" and int(n) in far_lowered()}


def _wanted():
    """어디서든 낮춘 채인 이슈 — 되돌리는 중인 칸만 남은 이슈는 아니다."""
    return {int(n) for cell in (load(), *far_load().values()) for n, ent in cell.items() if not ent.get("restoring")}


def _far_due(pc, n, live):
    """관제소: 낮춘 이슈 `n` 을 `pc`(빈 글이면 이 PC)에서 지금 낮춰야 하나 — 낮춘 적이 없거나, 됐는지 모르거나, 새 세션이 붙었다."""
    ent = (far_load().get(pc) or {} if pc else load()).get(str(n))
    if ent is None or ent.get("restoring"):
        return bool(live)
    return bool(pc) and bool(ent.get("maybe") or set(live) - set(ent.get("sids") or ()))


def _far_wait(op, n, pc):
    """방금 못 들은 PC 라 아직 다시 안 보내나."""
    return time.monotonic() < _LATER.get((op, pc, n), 0)


def _far_again(n, pc, closed, log):
    """닫힌 이슈와 사람이 되돌리다 만 칸을 다시 되돌린다. `closed` 는 `n` 이 닫혔나(지워졌으면 None — 적을 데가 없다)."""
    with _turn(n):
        ent = (far_load().get(pc) or {}).get(str(n))
        if ent is None or closed is False and (not ent.get("restoring") or n in _wanted()):
            return
        ok, text = far_send("restore", n, pc, [])
        given_up = not ok and ((far_load().get(pc) or {}).get(str(n)) or {}).get("tries", 0) >= FAR_RESTORE_TRIES
        if given_up:
            _far_note(pc, n, None)
    if closed is None:
        return
    if ok:
        log(n, f"[되돌리기] {'이슈가 닫혀 낮춤을 스스로 풀었다 — ' if closed else ''}{text}")
    elif given_up:
        log(n, f"[되돌리기] {FAR_RESTORE_TRIES}번 못 되돌려 그만 보낸다. 그 PC 에는 낮춘 채로 남았을 수 있다 — {text}")


def _far_more(n, pc, live, sids, log):
    """낮춘 이슈의 뒤에 뜬 세션과 됐는지 모르는 것을 낮춘다. 이미 낮춘 PC 에 세션이 더 붙은 것은 안 적는다."""
    with _turn(n):
        if n not in _wanted() or not _far_due(pc, n, live):          # 그 사이 사람이 되돌렸다
            return
        had, before = (far_load().get(pc) or {}).get(str(n)) or {}, ("lower", pc, n) in _LATER
        if pc:
            ok, text = far_send("lower", n, pc, sids)
        else:
            got = lower(n)
            ok, text = got["ok"], f"관제소 PC: {got['msg']}"
            _far_later("lower", n, pc, ok)
        left = str(n) in (far_load().get(pc) or {})
    if ok and (not had or had.get("maybe") or had.get("restoring")) or ok is None and not had.get("maybe"):
        log(n, f"[낮추기] {text}")
    elif ok is False and not left and (had or not before):
        log(n, f"[낮추기] 낮추지 못한 곳 — {text}")


def far_keep(*, issue_state=None, log=None):
    """관제소: 낮춘 이슈를 PC 마다 한 번 돌본다 — 닫힌 이슈와 되돌리다 만 것은 되돌리라고, 뒤에 뜬 세션(어느 PC 든)과 됐는지 모르는 것은 낮추라고
    보낸다. 닿지 않는 PC 는 다음 회차에 본다."""
    import sqlite3
    import pcmark
    import sessguard
    import tracker
    if not pcmark.far() or not (load() or far_load()):
        return
    state_of, log = issue_state or _issue_state, log or _log
    low = far_lowered()             # 한 번만 읽는다 — 상태를 읽는 사이에 낮춘 이슈를 지워진 이슈로 보지 않게
    state = {n: state_of(n) for n in sorted(_wanted() | low.keys())}
    for n, pcs in sorted(low.items()):
        closed = None if state.get(n) is None else state[n] == "done"
        for pc in pcs:
            if not _far_wait("restore", n, pc) and not sessguard.away_why(pc):
                _far_again(n, pc, closed, log)
    todo = []
    try:
        conn = tracker.connect()
        try:
            where = far_where(conn)
            for n in sorted(_wanted()):
                if state.get(n) in (None, "done", "?"):
                    continue
                at = where.get(n, {})
                for pc in sorted({*at, *far_lowered().get(n, ())}):
                    live = at.get(pc, [])
                    if _far_due(pc, n, live) and not _far_wait("lower", n, pc) and not (pc and sessguard.away_why(pc)):
                        todo.append((n, pc, live, _told(conn, n, live)))
        finally:
            conn.close()
    except (sqlite3.Error, OSError, sessguard.RegistryError):
        return
    for one in todo:
        _far_more(*one, log)


# ── 지키는 스레드 ───────────────────────────────────────────────────────────

def _issue_state(n):
    """트래커의 이슈 상태 — 없는 이슈는 None. DB 를 못 읽으면 "?"(모르면 되돌리지 않는다)."""
    import sqlite3
    import tracker
    try:
        conn = tracker.connect()
    except (sqlite3.Error, OSError):
        return "?"
    try:
        row = tracker.get(conn, int(n))
        return None if row is None else row.get("state") or ""
    except sqlite3.Error:
        return "?"
    finally:
        conn.close()


def _log(n, text):
    import sqlite3
    import tracker
    try:
        conn = tracker.connect()
        try:
            tracker.add_log(conn, int(n), text)
        finally:
            conn.close()
    except sqlite3.Error:
        traceback.print_exc()


def keep_once(*, backend=None, attr=None, proc_root="/proc", issue_state=None, log=None):
    """지키는 스레드 한 회차 → `{"moved": {N: 수}, "evicted": {N: 수}, "restored": [N]}`. 낮춘 이슈가 없으면 /proc 도 안 읽는다.
    닫힌(`done`)·지워진 이슈와 되돌리는 중(`restoring`)인 이슈는 되돌리고, 칸이 비어 상태에서 빠졌을 때 `restored` 에 넣고 기록 한 줄을
    남긴다(지워진 이슈는 기록 없이). 되돌리는 중인 이슈에는 새 프로세스를 넣지 않는다. 사람이 낮추지 않은 이슈는 여기 들지 않는다."""
    be, attr = backend or BACKEND, attr or issueload.ATTR
    state_of, log = issue_state or _issue_state, log or _log
    out = {"moved": {}, "evicted": {}, "restored": []}
    if not lowered() or not be.available():
        return out
    procs, own = all_procs(proc_root), own_line(proc_root)
    for n in sorted(lowered()):
        st = state_of(n)
        retrying = bool((load().get(str(n)) or {}).get("restoring"))
        if st is None or st == "done" or retrying:
            got = restore(n, backend=be, attr=attr, proc_root=proc_root)
            if str(n) in load():                     # 칸에 아직 남았다 — 다음 회차가 다시 되돌린다
                continue
            out["restored"].append(n)
            if st is not None:
                why = "이슈가 닫혀 낮춤을 스스로 풀었다" if st == "done" else "칸에 남았던 프로세스를 마저 되돌렸다"
                log(n, f"[되돌리기] {why} — {got['msg']}")
            continue
        with _LOCK:
            state = load()
            ent = state.get(str(n))
            if ent is None or ent.get("restoring"):  # 그 사이 사람이 되돌렸다
                continue
            evicted = _evict(n, ent, be, attr, proc_root)
            moved, _skipped = _move_new(n, ent, be, attr, proc_root, own, procs)
            pruned = _prune(ent, proc_root)
            if moved or pruned:
                state[str(n)] = ent
                save(state)
            if moved:
                out["moved"][n] = moved
            if evicted:
                out["evicted"][n] = evicted
    return out


def _loop(*rounds):
    while True:
        try:
            for one in rounds:
                one()
        except Exception:  # noqa: BLE001 — 지키는 스레드는 죽지 않는다. 다음 회차가 다시 본다
            traceback.print_exc()
        time.sleep(KEEP_S)


_THREAD = _FAR_THREAD = None


def _far_up():
    """`issue-low-far` 는 다른 PC 가 있을 때만 선다. `issue-low` 가 회차마다 물어 콘솔이 뜬 뒤에 이은 PC 도 잡는다."""
    global _FAR_THREAD
    import pcmark
    if pcmark.far() and (_FAR_THREAD is None or not _FAR_THREAD.is_alive()):
        _FAR_THREAD = threading.Thread(target=_loop, args=(far_keep,), name="issue-low-far", daemon=True)
        _FAR_THREAD.start()


def start_thread():
    """콘솔이 뜰 때 부른다(`console._issue_low`) — 데몬 스레드 `issue-low`. 다시 불러도 도는 것 하나다. 다른 PC 는 곁의 `issue-low-far` 가 돌본다 — 답 없는
    PC 를 기다리는 동안 이 PC 의 새 프로세스 옮기기가 밀리지 않게."""
    global _THREAD
    if _THREAD is None or not _THREAD.is_alive():
        _THREAD = threading.Thread(target=_loop, args=(keep_once, _far_up), name="issue-low", daemon=True)
        _THREAD.start()
    return _THREAD


def start_far_thread(pc):
    """작업자의 부탁 자식이 뜰 때 부른다 — 데몬 스레드 하나. 낮춘 이슈가 없는 동안은 상태 파일 하나만 본다. 자기 다리(`mirror.LOOP`)의 자식은 콘솔과
    같은 상태 파일을 쓰므로 안 띄운다 — 관제소의 칸에는 `sids` 가 없어 낮춘 것을 도로 푼다."""
    import mirror
    if pc == mirror.LOOP:
        return None
    th = threading.Thread(target=_loop, args=(keep_far_once,), name="issue-low", daemon=True)
    th.start()
    return th
