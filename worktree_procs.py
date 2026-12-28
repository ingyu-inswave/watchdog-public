#!/usr/bin/env python3
"""지워진 워크트리에 남은 프로세스를 찾아 거둔다(이슈 #1635).

**왜 있나**(2026-11-10 hp 실측 19개·372MB): 워크트리를 지워도 그 폴더를 cwd 로 띄운
프로세스는 같이 죽지 않는다. 남은 것은 짐작과 달리 시험 프로세스가 아니었다 — 문서 미리보기
서버(`tools/mark/adapters/docs-preview.js`) 11개, `python3 -m http.server` 4개, 증거판 사본 콘솔
3개, Bash 도구가 남긴 루프 셸 1개, code-server 터미널 셸 1개였다. 대부분 부모가 이미 죽어
init(1)·사용자 systemd 로 넘어간 고아였고, 지워진 파일을 서빙하느라 쓸모도 없이 포트와
메모리를 쥐고 있었다.

**무엇을 거두나** — 같은 사용자의 프로세스 중 cwd 가 `… (deleted)` 로 끝나고 경로에
워크트리 마디(`/.worktrees/`·`/worktrees/`)가 든 것에서, 다음을 모두 만족하는 것만:

1. 주인이 없다 — 부모가 init(1)이나 `systemd`(사용자 매니저, 고아를 받는 서브리퍼)다.
   주인이 거둔 고아의 자손도 함께 거둔다(루프 셸이 띄운 `sleep` 등).
2. 세션 자체가 아니다(`KEEP_COMMS`) — 세션은 systemd-run 으로 떠서 부모가 `systemd` 다. 머지 큐가
   세션이 아직 도는 워크트리를 지우는 일이 있어(머지 큐가 워크트리를 지운다), 이 조건이
   없으면 살아 있는 세션을 죽인다.
3. 명령줄이 가리키는 **바깥 디렉터리**가 없다 — `watchdog serve` 가 띄운
   `serve_static.py … --directory ~/.watchdog/diff-report/served` 는 cwd 가 지워진 워크트리여도
   살아 있는 디렉터리를 서빙한다. 그런 것은 쓸모가 남았을 수 있어 남긴다.
   **단 프로그램 자체가 그 지워진 워크트리에서 왔으면 바깥 디렉터리는 살려 둘 까닭이 아니다**(이슈 #20264) —
   진입 스크립트가 그 워크트리 안이거나(`python3 tests/live/flow_copy_console.py <포트> <DB>`, 시안 `copy.py`)
   `python3 -c` 로 그 워크트리 모듈을 부른 것(`import console; console.main()`)이다. 사본 콘솔의 바깥
   디렉터리는 잡 임시 폴더·증거판 캐시처럼 제 상태 자리일 뿐이고, 코드가 지워져 아무도 다시 쓰지 않는다.
   2026-12-11 실측: 50일 묵은 #1161 사본 둘(하나가 미리보기 8100 을 쥐었다)과 닫힌 #20096 시안 사본이 이
   규칙에 걸려 남아 있었다. 그 워크트리에 Claude 세션이 아직 있으면(머지 큐가 세션 중에 지운 경우) 남긴다.

거두지 않은 것은 사유와 함께 돌려준다 — 부르는 쪽이 이슈 로그·CLI 로 알린다.

**pid 재사용을 막는다** — 훑을 때 적은 시작 시각(`/proc/<pid>/stat` 22번째 칸)이 신호를
보내기 직전에도 같을 때만 보낸다(포트·pid 는 신원이 아니다).
"""
import os
import re
import signal
import time

import farjobs

DELETED = " (deleted)"
WORKTREE_SEGMENTS = ("/.worktrees/", "/worktrees/")
# 고아를 받는 부모 — init 과 사용자 systemd(서브리퍼). 이 둘 밑이면 주인이 없다.
REAPER_COMMS = ("systemd", "init")
# 거두지 않는 프로세스 이름 — 살아 있는 세션. 뒤의 둘은 `api` 구동기(`plugins/apirun`)의 상자와 그 안의 에이전트다.
KEEP_COMMS = ("claude", "bwrap", "opencode")
# 바깥 디렉터리로 치지 않는 자리 — 인터프리터·라이브러리 자리는 쓸모의 증거가 아니다.
SYSTEM_PREFIXES = ("/usr/", "/bin/", "/sbin/", "/lib", "/etc/", "/opt/", "/proc/",
                   "/sys/", "/dev/", "/snap/", "/var/lib/")
TERM_GRACE_SEC = 3.0
# 훑는 자리 — 시험은 이 값을 없는 경로로 돌려 이 머신의 진짜 프로세스를 거두지 않는다(conftest). 부를 때 읽는다.
PROC_ENV = "WATCHDOG_PROC_ROOT"


def proc_root():
    return os.environ.get(PROC_ENV) or "/proc"
_PATH_RE = re.compile(r"/[^\s'\":;,=]+")


def _read(path, binary=False):
    try:
        with open(path, "rb" if binary else "r") as f:
            return f.read()
    except OSError:
        return None


def _stat_fields(proc, pid):
    """(comm, ppid, starttime) — 못 읽으면 None. comm 에 공백·괄호가 들 수 있어 마지막 ')' 로 자른다."""
    raw = _read(os.path.join(proc, str(pid), "stat"))
    if not raw or ")" not in raw:
        return None
    head, _, tail = raw.rpartition(")")
    comm = head.partition("(")[2]
    rest = tail.split()
    try:
        return comm, int(rest[1]), rest[19]
    except (IndexError, ValueError):
        return None


def worktree_of(path):
    """워크트리 마디가 든 경로 → (워크트리 뿌리, 이름). 없으면 (None, None)."""
    for seg in WORKTREE_SEGMENTS:
        i = path.find(seg)
        if i < 0:
            continue
        name = path[i + len(seg):].split("/", 1)[0]
        if name:
            return path[:i + len(seg)] + name, name
    return None, None


def _outside_dirs(argv):
    """명령줄(argv[0] 제외)이 가리키는 살아 있는 바깥 디렉터리들."""
    found = []
    for arg in argv[1:]:
        for m in _PATH_RE.findall(arg):
            p = m.rstrip("/") or "/"
            if p.startswith(SYSTEM_PREFIXES) or worktree_of(p + "/")[0]:
                continue
            if os.path.isdir(p):
                found.append(p)
    return found


# 진입 스크립트를 찾을 인터프리터와, 그 뒤에서 값을 하나 더 먹는 선택지.
_INTERPRETERS = ("python", "node")
_OPT_WITH_VALUE = ("-W", "-X", "-r", "--require", "--import", "--loader")


def runs_worktree_code(p):
    """프로그램이 그 (지워진) 워크트리에서 왔나 — 진입 스크립트·실행 파일이 워크트리 안이거나 `python -c` 다.

    `python -c` 는 cwd 를 sys.path 맨 앞에 두니 cwd(워크트리)의 모듈을 부른다. `-m` 은 세지 않는다 —
    `-m http.server` 같은 표준 모듈이 흔하고, 그것은 규칙 3 이 지키려는 서빙이다."""
    argv, wt = p.get("argv") or [], p.get("worktree") or ""
    if not argv or not wt:
        return False

    def inside(path):
        full = os.path.normpath(path if os.path.isabs(path) else os.path.join(p.get("cwd") or "/", path))
        return full == wt or full.startswith(wt + "/")

    if "/" in argv[0] and inside(argv[0]):
        return True
    if not os.path.basename(argv[0]).startswith(_INTERPRETERS):
        return False
    is_py = os.path.basename(argv[0]).startswith("python")
    i = 1
    while i < len(argv):
        a = argv[i]
        if a in _OPT_WITH_VALUE:
            i += 2
            continue
        if a.startswith("-"):
            if is_py and not a.startswith("--"):
                for ch in a[1:]:      # 묶인 짧은 선택지(-Bc)는 앞에서부터 — 먼저 오는 c·m 이 갈래를 정한다
                    if ch == "c":
                        return True   # -c <코드>
                    if ch == "m":
                        return False  # -m <모듈>
            i += 1
            continue
        return inside(a)
    return False


def scan(proc=None, under=None, uid=None, spare_live=False):
    """지워진 워크트리를 cwd 로 둔 프로세스 목록(pid 순).

    `under` 를 주면 그 워크트리 경로(뿌리) 아래만 본다 — 머지 큐가 방금 지운 워크트리.
    `spare_live` 면 뿌리가 남아 있는 워크트리의 것은 뺀다(작업자 PC 의 몸통).
    각 항목: pid·ppid·comm·start·cwd·worktree·name·rss_kb·argv·parent_comm."""
    proc = proc or proc_root()
    uid = os.getuid() if uid is None else uid
    under = os.path.normpath(under) if under else None
    out = []
    try:
        names = os.listdir(proc)
    except OSError:
        return out
    for n in names:
        if not n.isdigit():
            continue
        base = os.path.join(proc, n)
        try:
            if os.stat(base).st_uid != uid:
                continue
            cwd = os.readlink(os.path.join(base, "cwd"))
        except OSError:
            continue
        if not cwd.endswith(DELETED):
            continue
        live = cwd[:-len(DELETED)]
        root, name = worktree_of(live + "/")
        if root is None:
            continue
        if under and not (live == under or live.startswith(under + "/")):
            continue
        if spare_live and os.path.isdir(root):       # 산 워크트리에서 안쪽 폴더만 지운 것이다. 워크트리가 없어지면 거둔다
            continue
        st = _stat_fields(proc, n)
        if st is None:
            continue
        comm, ppid, start = st
        rss = 0
        for line in (_read(os.path.join(base, "status")) or "").splitlines():
            if line.startswith("VmRSS:"):
                try:
                    rss = int(line.split()[1])
                except (IndexError, ValueError):
                    pass
        raw = _read(os.path.join(base, "cmdline"), binary=True) or b""
        argv = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
        pst = _stat_fields(proc, ppid) if ppid > 0 else None
        out.append({"pid": int(n), "ppid": ppid, "comm": comm, "start": start,
                    "cwd": live, "worktree": root, "name": name, "rss_kb": rss,
                    "argv": argv, "parent_comm": pst[0] if pst else ""})
    out.sort(key=lambda p: p["pid"])
    return out


def classify(procs):
    """(거둘 것, 남길 것) — 남길 것에는 `reason` 이 붙는다. 순서는 입력 순서."""
    by_pid = {p["pid"]: p for p in procs}
    with_session = {p["worktree"] for p in procs if p["comm"] in KEEP_COMMS}
    verdict = {}

    def judge(p, depth=0):
        if p["pid"] in verdict:
            return verdict[p["pid"]]
        if p["comm"] in KEEP_COMMS:
            r = "Claude 세션이다" if p["comm"] == "claude" else "API 구동기의 세션이다"
        elif (outside := _outside_dirs(p["argv"])) and not runs_worktree_code(p):
            r = f"바깥 디렉터리를 쓴다({outside[0]})"
        elif outside and p["worktree"] in with_session:
            r = f"그 워크트리에 세션이 아직 있다({outside[0]})"
        elif p["ppid"] <= 1 or p["parent_comm"] in REAPER_COMMS:
            r = None
        elif p["ppid"] in by_pid and depth < 64:
            r = judge(by_pid[p["ppid"]], depth + 1)
            r = None if r is None else f"부모({p['ppid']})를 남긴다"
        else:
            r = f"주인이 있다({p['parent_comm'] or '?'} {p['ppid']})"
        verdict[p["pid"]] = r
        return r

    reap, keep = [], []
    for p in procs:
        r = judge(p)
        if r is None:
            reap.append(p)
        else:
            keep.append(dict(p, reason=r))
    return reap, keep


def _same(proc, p):
    st = _stat_fields(proc, p["pid"])
    return st is not None and st[2] == p["start"]


def reap(procs, proc=None, grace=TERM_GRACE_SEC):
    """SIGTERM → `grace` 초 → 남으면 SIGKILL. 거둔 pid 목록(이미 없어진 것 포함)."""
    proc = proc or proc_root()
    sent = []
    for p in procs:
        if not _same(proc, p):
            continue  # 이미 없거나 pid 가 다른 프로세스로 넘어갔다
        try:
            os.kill(p["pid"], signal.SIGTERM)
            sent.append(p)
        except ProcessLookupError:
            pass
        except PermissionError:
            continue
    deadline = time.monotonic() + grace
    while sent and time.monotonic() < deadline:
        if not any(_same(proc, p) for p in sent):
            break
        time.sleep(0.1)
    for p in sent:
        if _same(proc, p):
            try:
                os.kill(p["pid"], signal.SIGKILL)
            except OSError:
                pass
    return [p["pid"] for p in sent]


def sweep(proc=None, under=None, dry_run=False, spare_live=False):
    """훑고 → 가르고 → 거둔다. {reaped, kept, reaped_kb} — 항목은 scan 꼴(kept 는 reason 포함).
    `dry_run` 이면 거두지 않고 거둘 것을 `reaped` 에 싣는다."""
    proc = proc or proc_root()
    procs = scan(proc, under=under, spare_live=spare_live)
    to_reap, keep = classify(procs)
    if dry_run:
        reaped = to_reap
    else:
        done = set(reap(to_reap, proc=proc))
        reaped = [p for p in to_reap if p["pid"] in done]
    return {"reaped": reaped, "kept": keep,
            "reaped_kb": sum(p["rss_kb"] for p in reaped)}


def run_batch(_given=None):
    """배치 `stray-procs` 의 몸통이자 작업자 PC 에서 도는 몸통(이슈 #20676) → `(ok, 한 줄)`. 제 PC 의 `/proc` 만 보므로 받는 값이 없다."""
    try:
        os.listdir(proc_root())
    except OSError as e:
        return False, f"프로세스 목록을 못 읽어 아무것도 안 거뒀다 — {e.strerror}"
    return True, summary_line(sweep(spare_live=True)) or "거둘 것이 없다"


def brief(p, width=70):
    """한 줄 꼴 — `<pid> <이름> <명령>`."""
    cmd = " ".join(p["argv"])[:width] or p["comm"]
    return f"{p['pid']} {p['name']} {cmd}"


def summary_line(result):
    """이슈 로그·tick 보고용 한 줄. 아무것도 없으면 빈 글."""
    r, k = result["reaped"], result["kept"]
    if not r and not k:
        return ""
    parts = []
    if r:
        names = sorted({p["name"] for p in r})
        parts.append(f"거둠 {len(r)}개({result['reaped_kb'] // 1024}MB · {', '.join(names)[:120]})")
    if k:
        parts.append("남김 " + "; ".join(f"{p['pid']} {p['comm']}: {p['reason']}"
                                       for p in k[:5])
                     + (f" 외 {len(k) - 5}개" if len(k) > 5 else ""))
    return " · ".join(parts)


farjobs.register("stray-procs", carry=dict, far=run_batch, wall=120)
