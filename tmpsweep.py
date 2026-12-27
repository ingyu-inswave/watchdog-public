#!/usr/bin/env python3
"""임시 폴더(`/tmp`) 주기 정리와 전체 시험 앞의 자리 막이(이슈 #20354).

`/tmp` 는 tmpfs 라 메모리만큼만 들어가는데, systemd 기본 규칙(10일)은 하루에 몇 G 씩 쌓이는 시험 자리와 저장소 사본을 못 따라간다.
12-11(99%)과 12-14(96%)에는 전체 시험이 sqlite `database or disk is full` 로 졌고 머지 큐는 그것을 요청 탓으로 셌다.

**지우는 단위**는 뿌리 바로 아래 항목이다(`units`). `pytest-of-<사용자>` 는 그 아래 `pytest-<N>` 이 단위다. 나이는 항목과 그 안 모든 것의
가장 새 `max(mtime, ctime)` 로 잰다. 기준은 설정 `tmpsweep.*` 이고, 사용률(바이트와 inode 가운데 큰 쪽)이 `pressure_pct` 를 넘으면
나머지 항목에 급한 기준을 쓴다(`Rule`).

**늘 빼는 것**(`Guard`·`check`)은 안전 막이라 설정이 아니다. 모르면 남긴다.
1. 내 소유가 아니거나 안에 남의 소유가 있거나 다 읽지 못한 항목
2. `/proc/net/unix` 에 소켓 경로가 있는 항목(상대 경로로 묶은 것은 이름이 같은 소켓 파일이 든 항목)
3. 산 프로세스의 fd·cwd·exe·root·maps·명령줄·환경변수가 가리키는 항목
4. `pytest-<N>/.lock` 의 pid 가 살아 있는 자리
5. 보호 이름(`PROTECTED`)과 소켓·FIFO·장치 파일
6. 안(깊이 `WT_DEPTH`)에 바깥 저장소의 git 워크트리 표지(`.git` 파일)가 있는 항목. 가리키는 저장소가 같은 항목 안이면 세지 않는다 —
   시험이 제 자리에 만든 워크트리까지 남기면 머지 워커 시험이 돈 pytest 자리는 영영 안 지워진다. 바깥의 산 워크트리가 쓰는 원본 저장소도 남긴다(커밋이 거기 있다)
7. 안에 마운트 자리가 있거나 도는 docker 컨테이너가 묶은 항목

못 보는 것: 프로세스가 메모리로만 아는 폴더(내장 Tomcat 의 `tomcat.<포트>.*` 등)와 `git clone --shared` 가 빌려 쓰는 원본이다. 읽기만
하는 자료는 나이가 새로 매겨지지 않는다.

소켓·프로세스·마운트·컨테이너 목록 가운데 하나라도 못 뜨면(`Blocked`) 그 회차는 거기서 멈춘다. 내 프로세스 가운데 fd 를 못 읽는 것(ssh-agent,
`(sd-pam)` 처럼 dumpable 이 아닌 것)은 늘 몇 개 있어 멈추지 않고 기록에 수만 남긴다(`unread_procs`) — 명령줄과 소켓으로는 본다.

산 자리 목록은 지우기 직전에 다시 뜨고(`REFRESH_SEC` 가 지날 때마다 또 뜬다), 항목마다 지우기 직전에 `check` 를 처음부터 다시 한다. 심볼릭
링크는 따라가지 않는다. 한 회차는 `BUDGET_SEC` 안에서 멈추고 나머지는 다음 회차가 잇는다(항목 하나를 지우는 도중에는 안 멈춘다).

기록은 `config.TMP_SWEEP_LOG_PATH` 에 회차마다 한 줄이다. 지우기 전에 그 파일을 연다 — 기록을 남길 수 없으면 지우지 않는다.

보관 현황 비우기(이슈 #20485)는 `clean_plan`·`clean_apply` 로 같은 기준을 쓴다 — 목록은 재기만, 지우기는 같은 잠금 안에서 항목마다 `check` 를 처음부터 다시 한다.

배치 잡 `tmp-sweep`(매시 :10, 꺼진 채 심는다)이 `run_batch` 를 부른다. 손으로는 `python3 tmpsweep.py`(지울 목록만) · `--apply` · `--last`.
"""
import argparse
import collections
import contextlib
import datetime as _dt
import fcntl
import fnmatch
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

if __name__ == "__main__":
    sys.modules.setdefault("tmpsweep", sys.modules[__name__])      # batch 가 다시 싣지 않게(retention 과 같은 처방)

import config
import defaults
import farjobs
import owner
import tracker
import wdhome

JOB_KEY = "tmp-sweep"                     # batch.CATALOG 의 잡 키
JOB_NAME = "임시 폴더 정리"
ROOT = os.environ.get("WATCHDOG_TMP_SWEEP_ROOT") or "/tmp"
PROC = "/proc"
BUDGET_SEC = 120
REFRESH_SEC = 15
WT_DEPTH = 3
DOCKER_TIMEOUT_SEC = 20
LOG_MAX_BYTES = 5_000_000
GIB = 1024 ** 3
# 전체 시험 한 벌이 쓰는 임시 자리 — 관제소 선언 `[pcrun.kinds.claude-test] mem_mb` 와 같은 값이다(시험이 견준다).
FULL_TEST_BYTES = 6 * GIB
# 배치가 아니라 시스템·에디터·세션이 주인인 이름. 오래 안 바뀌어도 산 것일 수 있다.
PROTECTED = (f"claude-{os.getuid()}", "cc-daemon-*", "tmux-*", ".X*", ".ICE-unix", ".font-unix", ".XIM-unix", "ssh-*",
             "systemd-private-*", "snap-private-tmp", "vscode-*", "code-server*", "watchdog-pc-*")
PYTEST_HOME_RE = re.compile(r"pytest-of-.+")
PYTEST_DIR_RE = re.compile(r"pytest-[0-9]+")

_clock = time.monotonic


class Blocked(Exception):
    """보호할 목록을 못 떴다 — 더 지우지 않는다."""


class _OutOfTime(Exception):
    """훑는 시간이 다했다."""


Unit = collections.namedtuple("Unit", "rel path pytest")           # rel 은 뿌리 아래 상대 경로(산 자리 목록의 키)
Seen = collections.namedtuple("Seen", "why bytes newest")          # why 가 빈 글이면 지워도 된다


class Rule(collections.namedtuple("Rule", "pytest_hours days pressure_pct pressure_days")):
    """지우는 나이 기준(설정 `tmpsweep.*`)."""

    def max_age(self, unit, pressed):
        """이 단위를 지우는 나이(초)."""
        if unit.pytest:
            return self.pytest_hours * 3600
        return (min(self.days, self.pressure_days) if pressed else self.days) * 86400


def load_rule():
    conn = tracker.connect()
    try:
        d = defaults.load(conn, "tmpsweep")
    finally:
        conn.close()
    return Rule(d["tmpsweep.pytest_hours"], d["tmpsweep.days"], d["tmpsweep.pressure_pct"], d["tmpsweep.pressure_days"])


# ── 자리 재기 ─────────────────────────────────────────────────────────

def usage(root):
    """사용률 % — 바이트와 inode 가운데 큰 쪽(inode 만 찬 사고가 있었다, 이슈 #789)."""
    s = os.statvfs(root)
    used = s.f_blocks - s.f_bfree
    pct = 100 * used / (used + s.f_bavail) if used + s.f_bavail else 0
    return round(max(pct, 100 * (s.f_files - s.f_ffree) / s.f_files if s.f_files else 0), 1)


def room(path):
    """(쓸 수 있는 바이트, 파일시스템 전체 바이트)."""
    s = os.statvfs(path)
    return s.f_bavail * s.f_frsize, s.f_blocks * s.f_frsize


def units(root):
    """지우는 단위들. `pytest-of-*` 안의 다른 이름(`pytest-current` 링크 등)은 단위가 아니다."""
    out = []
    for e in sorted(os.scandir(root), key=lambda e: e.name):
        if PYTEST_HOME_RE.fullmatch(e.name) and e.is_dir(follow_symlinks=False):
            try:
                subs = sorted(os.scandir(e.path), key=lambda s: s.name)
            except OSError:
                continue
            out += [Unit(f"{e.name}/{s.name}", s.path, True) for s in subs
                    if PYTEST_DIR_RE.fullmatch(s.name) and s.is_dir(follow_symlinks=False)]
        else:
            out.append(Unit(e.name, e.path, False))
    return out


# ── 산 자리 목록 ──────────────────────────────────────────────────────

def _run(argv):
    p = subprocess.run(argv, capture_output=True, text=True, errors="surrogateescape", timeout=DOCKER_TIMEOUT_SEC)
    return p.returncode, p.stdout, p.stderr


def _docker_bin():
    return shutil.which("docker")


def _docker_sources():
    """도는 컨테이너가 묶은 호스트 경로들. docker 가 없으면 비고, 있는데 못 물으면 `Blocked`."""
    docker, err = _docker_bin(), ""
    if not docker:
        return set()
    for _ in range(2):                          # 두 물음 사이에 컨테이너가 끝나면 inspect 가 진다 — 한 번 더 묻는다
        try:
            rc, out, err = _run([docker, "ps", "-q", "--no-trunc"])
            if rc == 0 and not out.split():
                return set()
            if rc == 0:
                rc, out, err = _run([docker, "inspect", "-f", "{{range .Mounts}}{{println .Source}}{{end}}", *out.split()])
            if rc == 0:
                return {os.path.realpath(ln) for ln in out.splitlines() if ln.startswith("/")}
        except (OSError, subprocess.SubprocessError) as e:
            err = f"{type(e).__name__}: {e}"
    raise Blocked(f"도는 컨테이너가 묶은 자리를 못 물었다 — {err.strip()[:150]}")


def _mounts():
    """마운트 자리들."""
    try:
        with open(f"{PROC}/self/mountinfo", "rb") as f:
            rows = [ln.split(b" ") for ln in f.read().splitlines()]
        return {os.fsdecode(re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), r[4])) for r in rows}
    except (OSError, IndexError) as e:
        raise Blocked(f"마운트 목록을 못 읽었다 — {e}") from e


class Guard:
    """한 시점의 산 자리. `live` 는 무언가 가리키는 단위의 `rel` 집합, `held` 는 마운트 자리와 컨테이너가 묶은 경로 `[(경로, 까닭)]` 이다."""

    def __init__(self, root):
        self.root, self.live, self.unread_procs = root, set(), 0
        self._mark = re.compile(re.escape(os.fsencode(root) + b"/") + rb"(?=([^\0\n]{1,600}))")
        try:
            with open(f"{PROC}/net/unix", "rb") as f:
                rows = f.read()
        except OSError as e:
            raise Blocked(f"소켓 목록을 못 읽었다 — {e}") from e
        self._text(rows)
        # 상대 경로로 묶은 소켓은 이름만 적힌다(108자 제한을 피하려는 서버) — 어느 폴더의 것인지 모르니 같은 이름의 소켓 파일을 다 남긴다
        names = [ln.split(None, 7)[7] for ln in rows.splitlines()[1:] if len(ln.split(None, 7)) == 8]
        self.bare_socks = {os.fsdecode(os.path.basename(n)) for n in names if n[:1] not in (b"/", b"@")}
        self._procs()
        for rel in list(self.live):             # 링크로 가리킨 자리(`pytest-current` 등)는 닿는 곳도 산 자리다
            p = os.path.join(root, rel)
            if "\0" not in rel and os.path.islink(p):
                self._text(os.fsencode(os.path.realpath(p)))
        self.held = [(m, "마운트") for m in _mounts()] + [(s, "컨테이너") for s in _docker_sources()]
        self.at = _clock()

    def _text(self, blob):
        """글 속의 `<뿌리>/…` 를 모두 산 자리로 센다. 이름이 어디서 끝나는지는 글만 보고 모르므로(공백·쉼표·한글 조사가 붙는다) 끊길 수
        있는 자리마다 다 넣는다 — 없는 이름이 섞여도 해가 없고, 빠뜨리면 산 것을 지운다."""
        for tail in {m[1] for m in self._mark.finditer(blob)}:
            tail = re.sub(rb"\A(?:\./|/)+", b"", tail)
            slashes = 0
            for m in re.finditer(rb"[^A-Za-z0-9_-]", tail):
                self.live.add(os.fsdecode(tail[:m.start()]))
                slashes += m[0] == b"/"
                if slashes == 2:
                    break
            else:
                self.live.add(os.fsdecode(tail))

    def _procs(self):
        me, mine = os.getuid(), 0
        try:
            pids = [n for n in os.listdir(PROC) if n.isdigit()]
        except OSError as e:
            raise Blocked(f"프로세스 목록을 못 읽었다 — {e}") from e
        for pid in pids:
            base, denied = f"{PROC}/{pid}", False
            try:
                own = os.stat(base).st_uid == me
            except OSError:
                continue
            links, cwd = [f"{base}/{n}" for n in ("cwd", "exe", "root")], b""
            try:
                links += [f"{base}/fd/{n}" for n in os.listdir(f"{base}/fd")]
            except OSError as e:
                denied = isinstance(e, PermissionError)
            for p in links:
                try:
                    t = os.readlink(os.fsencode(p))
                except OSError as e:
                    denied = denied or isinstance(e, PermissionError)
                    continue
                self._text(t)
                if p.endswith("/cwd"):
                    cwd = t
            for name in ("maps", "environ", "cmdline"):
                try:
                    with open(f"{base}/{name}", "rb") as f:
                        blob = f.read()
                except OSError as e:
                    denied = denied or isinstance(e, PermissionError)
                    continue
                self._text(blob)
                if name == "cmdline" and cwd:    # 명령줄의 상대 경로는 작업 폴더에서 읽는다
                    for arg in blob.split(b"\0"):
                        self._text(os.path.join(cwd, arg))
                        self._text(os.path.normpath(os.path.join(cwd, arg)))
            mine += own
            self.unread_procs += own and denied
        if not mine:
            raise Blocked("내 프로세스가 하나도 안 보인다")


def snapshot(root):
    return Guard(root)


# ── 판정 ──────────────────────────────────────────────────────────────

def _lock_alive(path):
    """`pytest-<N>/.lock` 의 주인이 살아 있나. 못 읽으면 산 것으로 본다."""
    try:
        with open(os.path.join(path, ".lock"), encoding="ascii") as f:
            return os.path.exists(f"{PROC}/{int(f.read(32))}")
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True


def _outside_worktree(mark, top):
    """워크트리 표지(`.git` 파일)가 `top` 밖의 저장소를 가리키나. 못 읽거나 꼴이 다르면 그렇다고 본다."""
    try:
        with open(mark, encoding="utf-8", errors="surrogateescape") as f:
            head, _, gitdir = f.readline(4096).partition(":")
    except OSError:
        return True
    if head != "gitdir" or not gitdir.strip():
        return True
    return not os.path.realpath(os.path.join(os.path.dirname(mark), gitdir.strip())).startswith(top + "/")


def _lends_worktree(mark, top):
    """원본 저장소의 `worktrees/<이름>/gitdir` 이 `top` 밖의 살아 있는 워크트리를 가리키나. 못 읽으면 그렇다고 본다."""
    try:
        with open(mark, encoding="utf-8", errors="surrogateescape") as f:
            path = f.readline(4096).strip()
    except OSError:
        return True
    path = os.path.join(os.path.dirname(mark), path)
    return not os.path.realpath(path).startswith(top + "/") and os.path.lexists(path)


def _under(path, top):
    return path == top or path.startswith(top.rstrip("/") + "/")


def check(unit, guard, max_age, now, deadline=float("inf")):
    """이 단위를 지워도 되나 → `Seen`. 빼는 까닭을 하나 찾으면 바로 멈춘다(그때 크기는 재던 만큼이다)."""
    me, top = os.getuid(), unit.path
    cutoff = now - max_age
    try:
        st = os.lstat(top)
    except OSError:
        return Seen("다 못 읽음", 0, 0)
    newest = max(st.st_mtime, st.st_ctime)
    size = st.st_blocks * 512

    def no(why):
        return Seen(why, size, newest)
    if any(fnmatch.fnmatchcase(unit.rel, p) for p in PROTECTED):
        return no("보호 이름")
    if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)):
        return no("소켓·장치")
    if st.st_uid != me:
        return no("남의 소유")
    if unit.rel in guard.live:
        return no("쓰는 중")
    if unit.pytest and _lock_alive(top):
        return no("도는 pytest")
    for path, why in guard.held:
        if _under(path, top) or (why == "컨테이너" and _under(top, path)):
            return no(why)
    if newest > cutoff:
        return no("기준 나이 안")
    stack, linked = [(top, 0)] if stat.S_ISDIR(st.st_mode) else [], set()
    while stack:
        if _clock() >= deadline:
            raise _OutOfTime
        d, depth = stack.pop()
        try:
            with os.scandir(d) as it:
                rows = [(e, e.stat(follow_symlinks=False)) for e in it]
        except OSError:
            return no("다 못 읽음")
        for e, s in rows:
            if s.st_uid != me:
                return no("남의 소유")
            if s.st_dev != st.st_dev:
                return no("마운트")
            newest = max(newest, s.st_mtime, s.st_ctime)
            if newest > cutoff:
                return no("기준 나이 안")
            if e.name == ".git" and depth <= WT_DEPTH and stat.S_ISREG(s.st_mode) and _outside_worktree(e.path, top):
                return no("바깥 저장소의 워크트리")
            if e.name == "gitdir" and os.path.basename(os.path.dirname(d)) == "worktrees" and _lends_worktree(e.path, top):
                return no("바깥 워크트리의 저장소")
            if stat.S_ISSOCK(s.st_mode) and e.name in guard.bare_socks:
                return no("쓰는 중")
            if s.st_nlink == 1 or stat.S_ISDIR(s.st_mode) or s.st_ino not in linked:
                size += s.st_blocks * 512
                linked.add(s.st_ino)
            if stat.S_ISDIR(s.st_mode):
                stack.append((e.path, depth + 1))
    return Seen("", size, newest)


# ── 지우기 ────────────────────────────────────────────────────────────

def _unlock(top):
    """`top` 아래 폴더에 소유자 rwx 를 준다 — 쓰기 권한 없는 폴더(go 모듈 캐시, 권한 시험)는 안을 못 지운다."""
    stack = [top]
    while stack:
        d = stack.pop()
        try:
            fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            continue
        try:
            os.fchmod(fd, stat.S_IRWXU)
            with os.scandir(d) as it:
                stack += [e.path for e in it if e.is_dir(follow_symlinks=False)]
        except OSError:
            continue
        finally:
            os.close(fd)


def _delete(path):
    """지운다 → 못 지운 까닭(지웠으면 빈 글)."""
    why = ""
    for again in (False, True):
        try:
            if stat.S_ISDIR(os.lstat(path).st_mode):
                if again:
                    _unlock(path)
                shutil.rmtree(path)
            else:
                os.unlink(path)
        except FileNotFoundError:
            pass                                 # 남이 먼저 지웠다(안의 것이면 다시 돈다)
        except OSError as e:
            why = f"{e.strerror or type(e).__name__}: {e.filename or path}"
        if not os.path.lexists(path):
            return ""
    return why or "지웠는데 남아 있다"


def _refuse_live_root(root):
    """시험 안에서 진짜 임시 폴더를 지우지 않는다(이슈 #20411 과 같은 막이) — 다른 세션의 자리가 거기 있다."""
    if wdhome.in_pytest() and root in {"/", "/tmp", "/var/tmp", os.path.realpath(tempfile.gettempdir())}:
        raise wdhome.LiveStateInTest(f"시험 안에서 진짜 임시 폴더({root})를 지우려 했다 — tmp_path 아래 뿌리를 준다")


@contextlib.contextmanager
def _locked():
    """회차 하나만 — 쥐었으면 True, 남이 쥐고 있으면 False."""
    os.makedirs(os.path.dirname(config.TMP_SWEEP_LOCK), exist_ok=True)
    with open(config.TMP_SWEEP_LOCK, "a", encoding="ascii") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def _open_log():
    path = config.TMP_SWEEP_LOG_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path) and os.path.getsize(path) > LOG_MAX_BYTES:
        os.replace(path, path + ".1")
    return open(path, "a", encoding="utf-8")


def _plan(root, guard, rule, pressed, now, deadline, pytest_only=False):
    """(지울 것 `[(Unit, Seen)]` 큰 것부터, 까닭별로 남긴 수, 시간이 다해 못 본 수)."""
    todo, kept, us = [], collections.Counter(), [u for u in units(root) if u.pytest or not pytest_only]
    for i, u in enumerate(us):
        try:
            seen = check(u, guard, rule.max_age(u, pressed), now, deadline)
        except _OutOfTime:
            return sorted(todo, key=lambda t: -t[1].bytes), kept, len(us) - i
        if seen.why:
            kept[seen.why] += 1
        else:
            todo.append((u, seen))
    return sorted(todo, key=lambda t: -t[1].bytes), kept, 0


# ── 보관 현황 비우기의 실행기 계약(이슈 #20485) ───────────────────────

def clean_plan(now, horizon=None, budget_sec=300, progress=None, *, root=None, rule=None):
    """지울 목록만 잰다(디스크에 쓰지 않는다) → 화면 계약 dict. `horizon` 이 있으면 그때까지 기준 나이가 차는 항목도 센다.

    `progress(본 수, 전체 수)` 는 항목마다 부른다. 지울 것은 큰 순으로 자르지 않고 다 담는다."""
    root = os.path.realpath(root or ROOT)
    rule = rule or load_rule()
    pressed = usage(root) > rule.pressure_pct            # OSError 는 잡지 않는다 — 자식의 failed 로 끝난다(아래 Blocked 만 목록 없이 돌려준다)
    days = min(rule.days, rule.pressure_days) if pressed else rule.days
    urgent = f" 사용률 {rule.pressure_pct}% 넘음 — 급한 기준이다." if pressed else ""
    plan = {"criteria": [f"손댄 지 {days}일(시험 자리는 {rule.pytest_hours}시간)이 지난 {root} 바로 아래 항목만 지운다.{urgent} "
                         "쓰는 중이거나 남의 것이면 오래돼도 남긴다."],
            "pressed": pressed,
            "exact": [("tmpsweep.days", rule.days), ("tmpsweep.pytest_hours", rule.pytest_hours),
                      ("tmpsweep.pressure_pct", rule.pressure_pct), ("tmpsweep.pressure_days", rule.pressure_days),
                      ("늘 빼는 것", "남의 소유 · 쓰는 중 · 도는 pytest · 보호 이름 · 바깥 워크트리 · 마운트·컨테이너")],
            "todo": [], "over": {"n": 0, "bytes": 0}, "kept": [], "kept_counts": {},
            "early": {"n": 0, "bytes": None, "by_horizon": {"n": 0, "bytes": 0}}, "unseen": 0, "blocked": ""}
    try:
        deadline = _clock() + budget_sec
        guard = snapshot(root)
        us = units(root)
    except Blocked as e:
        plan["blocked"] = str(e)
        return plan
    kept, todo = collections.Counter(), []
    for i, u in enumerate(us):
        max_age = rule.max_age(u, pressed)
        try:
            seen = check(u, guard, max_age, now, deadline)
            if seen.why == "기준 나이 안":
                plan["early"]["n"] += 1
                if horizon is not None:
                    later = check(u, guard, max_age, horizon, deadline)       # 첫 재기는 일찍 멈춰 크기가 덜 찬다 — 이 재기의 크기를 쓴다
                    if not later.why:
                        plan["early"]["by_horizon"]["n"] += 1
                        plan["early"]["by_horizon"]["bytes"] += later.bytes
        except _OutOfTime:
            plan["unseen"] = len(us) - i
            break
        if seen.why:
            kept[seen.why] += 1
        else:
            todo.append({"key": u.rel, "path": u.path, "label": u.rel, "bytes": seen.bytes,
                         "age_days": round((now - seen.newest) / 86400, 1), "kind": "시험 자리" if u.pytest else "보통"})
        if progress:
            progress(i + 1, len(us))
    plan["todo"] = sorted(todo, key=lambda t: -t["bytes"])
    plan["kept_counts"] = dict(kept.most_common())
    return plan


def _unit_key_shape(rel):
    """`units()` 가 내는 키 꼴인가 — 한 조각, 또는 `pytest-of-*/pytest-<N>` 두 조각. 빈·`.`·`..` 조각과 절대 경로는 아니다."""
    if not isinstance(rel, str) or not rel or rel.startswith("/"):
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    return len(parts) == 1 or (len(parts) == 2 and bool(PYTEST_HOME_RE.fullmatch(parts[0]) and PYTEST_DIR_RE.fullmatch(parts[1])))


def clean_apply(items, *, on_item, root=None, rule=None, now=None):
    """목록의 항목(`뿌리 아래 상대 경로`)만 지운다 → `{"blocked", "busy"}`. 항목마다 `on_item(키, 결과, 까닭, 바이트)` —
    결과는 removed·gone·kept·failed. 같은 잠금 안에서 항목마다 `check` 를 처음부터 다시 하고, `tmp-sweep.jsonl` 에는 쓰지 않는다."""
    root = os.path.realpath(root or ROOT)
    _refuse_live_root(root)
    rule = rule or load_rule()
    with _locked() as got:
        if not got:
            return {"blocked": "", "busy": True}
        try:
            pressed = usage(root) > rule.pressure_pct
            guard = snapshot(root)
        except Blocked as e:
            return {"blocked": str(e), "busy": False}
        listed = {u.rel: u for u in units(root)}       # 지울 수 있는 키는 units() 가 내는 꼴뿐이다 — 링크 너머·바깥·묶음 폴더는 못 든다
        for rel in items:
            if not _unit_key_shape(rel):
                on_item(rel, "kept", "목록 밖 경로", 0)
                continue
            path = os.path.join(root, rel)
            if not os.path.lexists(path):
                on_item(rel, "gone", "", 0)
                continue
            u = listed.get(rel)
            if u is None:
                on_item(rel, "kept", "목록 밖 경로", 0)
                continue
            try:
                if _clock() - guard.at >= REFRESH_SEC:
                    guard = snapshot(root)
                seen = check(u, guard, rule.max_age(u, pressed), time.time() if now is None else now)
            except Blocked as e:
                return {"blocked": str(e), "busy": False}
            if seen.why:
                on_item(rel, "kept", seen.why, seen.bytes)
                continue
            why = _delete(u.path)
            on_item(rel, "failed" if why else "removed", why, seen.bytes)
    return {"blocked": "", "busy": False}


def sweep(root, rule, *, apply=False, now=None, budget=BUDGET_SEC, pytest_only=False):
    """한 회차 → 기록 dict. `apply` 가 아니면 지우지도 적지도 않고 `removed` 에 지울 것을 담는다. 다른 회차가 도는 중이면 None."""
    root = os.path.realpath(root)
    if not apply:
        return _round(root, rule, False, now, budget, None, pytest_only)
    _refuse_live_root(root)
    with _locked() as got:
        if not got:
            return None
        with _open_log() as log:                  # 지우기 전에 연다 — 기록을 못 남기면 지우지 않는다
            return _round(root, rule, True, now, budget, log, pytest_only)


def _round(root, rule, apply, now, budget, log, pytest_only):
    start, fixed = _clock(), now
    before = usage(root)
    pressed = before > rule.pressure_pct
    rec = {"at": _dt.datetime.now().isoformat(timespec="seconds"), "root": root, "before": before, "after": before,
           "rule": dict(rule._asdict(), pressed=pressed), "removed": [], "failed": [], "kept": {}, "left": 0, "unread_procs": 0,
           "blocked": ""}
    kept = collections.Counter()
    try:
        guard = snapshot(root)
        rec["unread_procs"] = guard.unread_procs
        # 훑기는 시간의 절반까지 — 다 쓰면 지울 시간이 없다
        todo, kept, rec["left"] = _plan(root, guard, rule, pressed, now or time.time(), start + budget / 2, pytest_only)
        guard = guard if not apply else None
        for i, (u, seen) in enumerate(todo):
            if apply:
                if _clock() - start >= budget:
                    rec["left"] += len(todo) - i
                    break
                if guard is None or _clock() - guard.at >= REFRESH_SEC:
                    guard = snapshot(root)
                try:
                    seen = check(u, guard, rule.max_age(u, pressed), fixed or time.time(), start + budget)
                except _OutOfTime:
                    rec["left"] += len(todo) - i
                    break
                why = seen.why
                if why:
                    kept[why] += 1
                    continue
                why = _delete(u.path)
                if why:
                    rec["failed"].append({"path": u.path, "why": why})
                    continue
            rec["removed"].append({"path": u.path, "bytes": seen.bytes,
                                   "age_h": round(((fixed or time.time()) - seen.newest) / 3600, 1)})
    except Blocked as e:
        rec["blocked"] = str(e)
    finally:
        rec["kept"] = dict(kept.most_common())
        rec["sec"] = round(_clock() - start, 1)
        if log is not None:
            with contextlib.suppress(OSError):
                rec["after"] = usage(root)
            log.write(json.dumps(rec) + "\n")
    return rec


# ── 배치·CLI ──────────────────────────────────────────────────────────

def _size(n):
    return f"{n / GIB:.1f}G" if n >= GIB / 10 else f"{n / 1024 ** 2:.1f}M"


def summary(rec, applied=True):
    """회차 한 줄."""
    total = _size(sum(r["bytes"] for r in rec["removed"]))
    n = len(rec["removed"])
    parts = [f"{n}개 {total} 지움 · {rec['before']:g}% → {rec['after']:g}%" if applied else
             f"지울 것 {n}개 {total} · 지금 {rec['before']:g}%"]
    if rec["blocked"]:
        parts.insert(0, f"멈춤 — {rec['blocked']}")
    if rec["rule"]["pressed"]:
        parts.append("급한 기준")
    if rec["left"]:
        parts.append(f"시간 상한으로 {rec['left']}개는 다음 회차")
    if rec["failed"]:
        parts.append(f"못 지움 {len(rec['failed'])}개")
    if applied:
        parts.append(f"목록 {config.TMP_SWEEP_LOG_PATH}")
    return " · ".join(parts)


def run_batch():
    """카탈로그 진입점. `(ok, 한 줄)` — 보호 목록을 못 떴거나 못 지운 것이 있으면 False."""
    rule = load_rule()
    return _list_only(rule) if farjobs.console_first(JOB_KEY) else _told(sweep(ROOT, rule, apply=True))


def _told(rec, applied=True):
    if rec is None:
        return True, "다른 회차가 도는 중이라 건너뛴다"
    return not (rec["blocked"] or rec["failed"]), summary(rec, applied)


# ── 작업자 PC 의 몫(이슈 #20676) — 기준은 관제소의 설정이고 산 자리는 그 PC 에서 뜬다 ─────────

def _carry():
    return {"at": time.time(), "rule": load_rule()._asdict()}


def _list_only(rule):
    """첫 회차 — 지울 것의 목록만 낸다."""
    rec = sweep(ROOT, rule)
    if rec is None or rec["blocked"]:
        return _told(rec, applied=False)
    return farjobs.listed(JOB_KEY, [(os.path.relpath(r["path"], ROOT), r["bytes"]) for r in rec["removed"]],
                          note=f"시간 상한으로 못 본 것 {rec['left']}개" if rec["left"] else "")


def _far(given):
    """작업자에서 도는 몸통. 기준 넷이 다 왔을 때만 지우고, 그 PC 의 첫 회차에는 목록만 낸다."""
    why = farjobs.stale(given)
    rule = given.get("rule") if isinstance(given, dict) else None
    if not why and not (isinstance(rule, dict) and set(rule) == set(Rule._fields)
                        and all(type(v) in (int, float) and 0 < v < float("inf") for v in rule.values())):
        why = "지우는 기준이 모자란다"
    if why:
        return False, f"아무것도 안 지웠다 — {why}"
    if farjobs.first(JOB_KEY):
        return _list_only(Rule(**rule))
    return _told(sweep(ROOT, Rule(**rule), apply=True))


def job_on():
    """정리 작업이 배치 화면에서 켜져 있나."""
    import batch                                 # 늦은 import — batch 가 이 모듈을 싣는다
    return bool((batch.job_briefs([JOB_KEY]).get(JOB_KEY) or {}).get("enabled"))


def room_for_full():
    """전체 시험을 이 머신에서 돌 자리가 있나 — 있으면 빈 글, 없으면 까닭 글. 모자라면 정리 작업이 켜져 있을 때만 한 번 정리하고 다시
    잰다. **재다 난 오류와 전체 크기부터 모자란 자리는 막지 않는다** — 막으면 큐가 영영 선다. 글에 바뀌는 숫자를 넣지 마라 — 머지 큐는 글이
    달라질 때마다 다시 알린다."""
    try:
        where = tempfile.gettempdir()
        free, whole = room(where)
        if free >= FULL_TEST_BYTES or whole < FULL_TEST_BYTES:
            return ""
        if job_on() and os.stat(where).st_dev == os.stat(ROOT).st_dev:
            # 작업자와 관제소가 옮겨 온 PC 의 첫 목록 앞에서는 pytest 도 스스로 돌려 지우는 자리만 치운다
            only = {"pytest_only": True} if owner.worker() and farjobs.first(JOB_KEY) or farjobs.console_first(JOB_KEY) else {}
            rec = sweep(ROOT, load_rule(), apply=True, **only)
            print(f"[tmpsweep] 전체 시험 앞 정리 · {summary(rec) if rec else '다른 회차가 도는 중'}", file=sys.stderr, flush=True)
            if room(where)[0] >= FULL_TEST_BYTES:
                return ""
    except Exception as e:  # noqa: BLE001 — 재지 못한 것이 시험을 막지 않는다
        print(f"[tmpsweep] 임시 자리를 못 쟀다 — 시험은 돈다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return ""
    return (f"임시 폴더({where})에 전체 시험 몫 {FULL_TEST_BYTES // GIB} GiB 가 안 남았다 — 자리가 나면 저절로 다시 돈다"
            f"(배치 화면 「{JOB_NAME}」)")


def _last():
    try:
        with open(config.TMP_SWEEP_LOG_PATH, encoding="utf-8") as f:
            rows = collections.deque(f, 1)
        return json.loads(rows[0]) if rows else None
    except (FileNotFoundError, ValueError):
        return None


def _show(rec, applied):
    def out(s):
        print(s.encode("utf-8", "backslashreplace").decode("utf-8"))
    for r in rec["removed"]:
        out(f"{'지움' if applied else '지울 것'}  {_size(r['bytes']):>8}  {r['age_h']:>6}시간  {r['path']}")
    for r in rec["failed"]:
        out(f"못 지움  {r['path']} — {r['why']}")
    out("남김 · " + (" · ".join(f"{k} {v}" for k, v in rec["kept"].items()) or "없음")
        + (f" · fd 를 못 읽은 내 프로세스 {rec['unread_procs']}" if rec["unread_procs"] else ""))
    out(("" if applied else "모의 · ") + summary(rec, applied))


def main(argv=None):
    ap = argparse.ArgumentParser(description="임시 폴더 정리(이슈 #20354). 기본은 모의 실행 — 지울 목록만 보인다.")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--apply", action="store_true", help="실제로 지운다")
    g.add_argument("--last", action="store_true", help="마지막 회차가 지운 목록")
    a = ap.parse_args(argv)
    if a.last:
        rec = _last()
        if rec is None:
            print("아직 돈 회차가 없다")
            return 0
        print(f"{rec['at']} 회차")
        _show(rec, True)
        return 0
    rec = sweep(ROOT, load_rule(), apply=a.apply)
    if rec is None:
        print("다른 회차가 도는 중이다")
        return 1
    _show(rec, a.apply)
    return 1 if rec["blocked"] or rec["failed"] else 0


farjobs.register(JOB_KEY, carry=_carry, far=_far, wall=900)

if __name__ == "__main__":
    sys.exit(main())
