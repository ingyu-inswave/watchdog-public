"""모음 — 다른 PC 의 브랜치를 이 PC 의 저장소로 모으고, 이 PC 의 것을 다른 PC 로 보낸다(이슈 #20676 판 5, 설계서 3.3절).

    작업자의 커밋 → feeder 의 `trees.json` → 다리의 `Follow` → `pull` → refs/pc/<PC>/* → (셋이 맞으면) refs/heads/*

바이트는 창구(`farside.git_env`) 위의 진짜 git 이 나른다. **`refs/heads` 를 옮기는 것은 이 파일뿐이다.**

- **바깥 ref 는 늘 `refs/pc/<PC>/` 에 먼저 놓인다.** 받다가 끊기면 아무 ref 도 안 움직인다.
- **`refs/heads/<b>` 로 옮기는 것은 셋이 모두 맞을 때다.** 그 PC 에 `<b>` 의 워크트리가 있다. 이 PC 의 어느 워크트리에도 안 펴져 있고 기준 브랜치가
  아니다. 이 PC 에 그 이름이 없거나, 앞서 우리가 옮겨 놓은 값(`refs/pc/<PC>/shown/<b>`) 그대로다. 원래 있던 이름은 값이 같아도 우리 것이 아니다.
- **모든 옮기기는 옛 값을 댄다.** ref 를 잠근 채 펴진 브랜치를 다시 보고 나서 적는다. 남는 틈은 하나다: `git checkout` 은 펴는 브랜치의 ref 를 안
  잠가, 다시 본 뒤 적기까지의 몇 ms 에 편 것은 못 본다.
- **옮기다 끊긴 것은 다음 받기가 잇는다.** git 은 한 묶음의 ref 를 하나씩 바꿔 `heads` 만 옮긴 채 끊길 수 있다. 그래서 앞 묶음에서 갈 값을
  `refs/pc/<PC>/moving/<b>` 에 적는다. `shown` 과 다르면 끊긴 것이다. `heads` 가 그 값이고 마지막에 적은 것이 우리면 `shown` 을 맞춘다.
- **「다 지웠다」는 안 믿는다.** 저쪽에 브랜치가 하나도 없으면 읽지 못한 것으로 친다.
- **마지막 한 벌은 안 버린다.** 저쪽에서 없어져 여기서도 지울 ref 의 커밋이 남는 ref 어디에서도 안 닿으면, 지우는 그 묶음에서
  `refs/pc/<PC>/gone/<없어진 때>/<heads·handoff·wip·origin>/<이름>` 으로 옮긴다. 저장소를 `main` 만 있는 것으로 다시 놓으면 남은 것은 여기뿐이다.
  30일 뒤에 걷는다. 덮이는 값은 받기 앞에서 남기고 받은 뒤에 가린다 — 커밋을 더한 것과, 기준 브랜치를 아는 리베이스의 옛 끝은 거둔다.
  `gone` 은 「그 PC 에 그 브랜치가 있다」가 아니다.

**`pull`·`push`·`lead` 의 `sec` 은 그 부름 전체의 시한이다** — 잠금, 묻기, 나르기, 부탁을 다 센다(이 PC 안의 git 은 안 센다). 띄우기는 20초만 주고
물러나므로, 집의 기준 브랜치는 움직일 때마다 다리의 `Follow` 가 긴 시한으로 미리 보내 둔다. 그 PC 의 기준 브랜치를 옮기는 것은 띄우기 직전의 `lead` 뿐이다.

**모든 PC 의 세션이 함께 쓰는 저장소**(선언에 `[shared]` 가 있다)만 앞으로 감는 것이 아니라 합친다. PC 마다 저절로 커밋해 늘 갈라지기 때문이다.
작업자의 커밋은 `Follow` 가 받은 바로 뒤에 관제소 PC 의 기준 브랜치로 합치고(`gathered`), 작업자는 띄우기 직전에 그것을 합쳐 받는다(`share`). 합치는
명령은 제 PC 의 기준 브랜치에 있는 선언에서 읽는다.

**던지는 것**은 `farside.Away`(안 닿는다)·`Gone`(그 PC 에 없다)·`Failed`(읽다가 졌다, `busy` 는 다른 프로세스가 받는 중이다) 셋이다.

`rows()` 는 부를 때마다 등록 표를 새로 읽는다. 다리와 부탁처럼 오래 사는 프로세스는 `config.MERGE_REPOS`(프로세스 안에 굳는다)가 아니라 이것을 쓴다."""
import collections
import contextlib
import datetime
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import NamedTuple

import farpipe
import farside
import wdhome
from farside import Away, Failed, Gone

HUB = "_hub"                    # 이름이 안 적힌 관제소 PC. PC 이름은 영소문자나 숫자로 시작해 안 겹친다
ASK_SEC = 20                    # ref 목록 하나
LOCAL_SEC = 60                  # 이 PC 안의 git 하나
MERGE_SEC = 600                 # 워크트리를 당기기. 도중에 끊으면 반만 바뀐 폴더가 남는다
FETCH_SEC, ONE_SEC = 3600, 300  # 통째 받기와 미리 보내기(처음이면 크다) · 브랜치 하나와 보내기
SLOW_SEC = 30                   # 시한 안에 못 보낸 PC 에 이 프로세스가 다시 안 보내 보는 시간 — 같은 PC 를 기다리는 이슈가 여럿이면 차례마다 시한이 곱해진다
FOLLOW_SEC = 60                 # 그 PC 에 기준 브랜치를 따라가라고 한 부탁
JOIN_SEC = 15                   # 띄우기 앞에서 합치는 명령을 기다리는 시간. 부탁 `sync` 의 시한보다 짧다
LOCK_SEC = 20                   # 같은 저장소를 받는 다른 프로세스를 기다리는 시간
KEPT_MAX = 50                   # 답에 싣는 「안 옮긴 까닭」의 수
GONE_DAYS = 30                  # 없어진 브랜치를 남겨 두는 날. 설정으로 안 뺀다 — 줄이면 막으려던 유실이 돌아온다
GONE_FRESH = 3600               # 이만큼 안에 남긴 것은 새 때로 안 옮긴다 — 한 받기 안에서 `refs/pc` 와 `refs/heads` 가 같은 것을 두 번 묻는다
_HOLDERS = ("refs/heads", "refs/remotes", "refs/pc", "refs/handoff", "refs/tags")
GONE_SAY = 5                    # 상태에 이름을 적는 수
LITTER_SEC = 3600               # 받다 만 묶음은 이만큼 묵어야 치운다 — 갓 적은 것은 다른 git 이 닫고 이름을 바꾸려던 것일 수 있다
HEADS_LOCK_SEC = 300            # `refs/heads` 의 잠금은 이만큼 묵어야 치운다 — git 이 아닌 이름의 프로그램(JGit, libgit2)이 쥔 것은 살았는지 모른다
MANY_MIN = 5                    # 한 번에 이만큼, 그리고 갖고 있던 것의 절반 넘게 없어지면 저장소가 새것이 된 것으로 보고 다 남긴다

LOOK_SEC = 1                    # `trees.json` 을 보는 사이
SWEEP_SEC = 600                 # 바뀐 것이 없어도 한 번 — 관제소의 워크트리가 없어져 이제 옮길 수 있는 것
AGAIN_MIN_SEC, AGAIN_MAX_SEC = 5, 300
AT_ONCE = 2                     # 한 PC 에서 함께 받는 저장소. 창구의 git 자리는 넷이다

SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,31}")
# 저장소의 훅도 뒷정리도 안 돌린다 — 다리의 스레드가 부른 git 이 사람의 훅을 깨우면 안 된다
QUIET = [x for kv in ("core.hooksPath=/dev/null", "gc.auto=0", "maintenance.auto=false", "core.fsmonitor=false", "submodule.recurse=false")
         for x in ("-c", kv)]


class Repo(NamedTuple):
    path: str       # 이 PC 의 자리. 없으면 빈 글
    base: str
    home: str       # 머지가 도는 PC. 빈 글이면 관제소 PC
    enabled: bool
    manifest: str = ""      # 선언의 자리. 빈 글이면 기본 자리


def rows():
    """`{키: Repo}` — 지금의 등록 표. 못 읽었거나 비었으면 `Failed`(빈 표도 아직 안 온 사본이다)."""
    import config
    got = config._registry_rows()
    if not got:
        raise Failed("등록 저장소를 못 읽었다")
    return {r["key"]: Repo(os.path.expanduser((here or {}).get("local_path") or ""), r.get("base") or "main", r.get("home") or "",
                           bool(r["enabled"]), r.get("manifest_path") or "") for r, here in got}


def home(key):
    """그 저장소의 집(머지가 도는 PC). 빈 글이면 관제소 PC 다. 등록이 없어도 빈 글이고, 못 읽었으면 `Failed`."""
    import config
    spec = config.MERGE_REPOS.get(key)
    if spec is not None:
        return spec.get("home") or ""
    got = rows().get(key)
    return got.home if got else ""


def is_home(key):
    """이 프로세스가 도는 PC 가 그 집인가. 작업자인데 제 이름을 모르면 `Failed`."""
    import owner
    me = owner.pc_name()
    if not me and owner.worker():
        raise Failed("이 PC 의 이름을 아직 못 받아 저장소의 집인지 모른다")
    return home(key) == me


def hub_name():
    """관제소 PC 의 이름 — 작업자 쪽 `refs/pc/<이름>/` 의 칸이다. 안 적혀 있으면 `HUB`, 못 읽었으면 `Failed`."""
    import sqlite3

    import tracker
    try:
        with contextlib.closing(tracker.connect_ro(busy=5)) as conn:
            row = conn.execute("SELECT name FROM pc WHERE ssh='local' ORDER BY name LIMIT 1").fetchone()
    except (sqlite3.Error, OSError) as e:
        raise Failed(f"관제소 PC 의 이름을 못 읽었다: {e}") from None
    return row[0] if row else HUB


def _repo(key):
    """→ `Repo`. 이 PC 에 자리가 있는 등록 저장소만."""
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise Failed("저장소의 키가 아니다", "refused")
    got = rows().get(key)
    if not got or not got.enabled or not got.path:
        raise Failed(f"이 PC 에 등록 안 된 저장소다: {key}", "refused")
    if not os.path.isdir(got.path):
        raise Failed(f"이 PC 에 저장소의 자리가 없다: {got.path}", "refused")
    return got


# ── 시한 ────────────────────────────────────────────────────────────────────

class _Late(Away):
    """준 시한이 다했다."""


class _Till:
    """부름 하나의 남은 시간."""

    def __init__(self, sec):
        self.sec, self.end = sec, time.monotonic() + sec

    def left(self, most=float("inf")):
        """남은 초(`most` 까지). 다했으면 `_Late`."""
        if (left := self.end - time.monotonic()) <= 0:
            raise _Late(f"{self.sec:g}초 안에 안 끝났다")
        return min(most, left)


# ── git ─────────────────────────────────────────────────────────────────────

class _Lost(Failed):
    """이 PC 의 git 이 졌다."""


def _local_env():
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C.UTF-8"}


def _end(p):
    """git 과 그 자손을 끝낸다. 먼저 말로 — 받다 만 잠금 파일을 스스로 치운다."""
    for sig, sec in ((signal.SIGTERM, 3), (signal.SIGKILL, 10)):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, sig)
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.communicate(timeout=sec)
            return


def _run(top, args, *, env=None, sec=LOCAL_SEC, feed=None):
    """→ `(종료 코드, 표준 출력, 표준 오류)`. 시한을 넘기면 묶음째 끝내고 `TimeoutError`."""
    p = subprocess.Popen(["git", *QUIET, *args], cwd=top, env=env or _local_env(),
                         stdin=subprocess.DEVNULL if feed is None else subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         encoding="utf-8", errors="surrogateescape", start_new_session=True)
    try:
        out, err = p.communicate(feed, timeout=sec)
    except BaseException as e:
        _end(p)
        if isinstance(e, subprocess.TimeoutExpired):
            raise TimeoutError(f"git {args[0]} 가 {sec:g}초 안에 안 끝났다") from None
        raise
    return p.returncode, out, err


def _last(err):
    return next((x.strip() for x in reversed(err.splitlines()) if x.strip()), "까닭 없이 졌다")


def _git(top, *args, ok=(0,), sec=LOCAL_SEC, feed=None):
    """이 PC 의 저장소에 묻는다 → 표준 출력. 지면 `_Lost`."""
    try:
        rc, out, err = _run(top, args, sec=sec, feed=feed)
    except (OSError, TimeoutError) as e:
        raise _Lost(str(e)) from None
    if rc not in ok:
        raise _Lost(f"git {args[0]}: {_last(err)}")
    return out


def _far(top, pc, *args, sec):
    """창구 너머의 저장소와 말하는 git → 표준 출력."""
    try:
        rc, out, err = _run(top, args, env={**farside.git_env(pc), "LC_ALL": "C.UTF-8"}, sec=sec)
    except TimeoutError as e:
        raise _Late(f"{pc}: {e}") from None
    except OSError as e:
        raise _Lost(str(e)) from None
    if rc:
        fault = farside.git_fault(pc, err)
        no = next((x.strip() for x in err.splitlines() if x.lstrip().startswith("! [")), "")
        raise Failed(f"{pc}: {no}") if no and type(fault) is Failed and fault.code == "failed" else fault
    return out


def _refs(top, *under):
    """`{ref: sha}`."""
    out = _git(top, "for-each-ref", "--format=%(objectname) %(refname)", *under)
    return {ref: sha for sha, _, ref in (x.partition(" ") for x in out.splitlines())}


def _under(refs, prefix):
    return {r[len(prefix):]: sha for r, sha in refs.items() if r.startswith(prefix)}


def _far_refs(top, key, pc, *patterns, sec=ASK_SEC):
    """그 PC 의 ref. `ls-remote` 는 꼬리로 맞춰 딴 이름도 주므로 부르는 쪽이 글자로 거른다."""
    out = _far(top, pc, "ls-remote", "--refs", f"far:{key}", *patterns, sec=sec)
    return {ref: sha for sha, _, ref in (x.partition("\t") for x in out.splitlines()) if ref}


# ── 펴진 브랜치 ─────────────────────────────────────────────────────────────

def _common(top):
    return os.path.join(top, _git(top, "rev-parse", "--git-common-dir").rstrip("\n"))


def _text(*parts):
    try:
        with open(os.path.join(*parts), encoding="utf-8", errors="surrogateescape") as f:
            return f.read(1 << 16)
    except (FileNotFoundError, NotADirectoryError):
        return ""
    except OSError as e:
        raise _Lost(f"워크트리의 상태를 못 읽었다: {e}") from None


def _out(top):
    """`{브랜치: [워크트리의 자리]}` — 이 저장소의 어느 워크트리에 펴진 것. `git worktree list` 는 리베이스와 이분 찾기가 쥔 브랜치를 떨어진 HEAD 로
    말해서 그 상태 파일까지 본다(그때의 자리는 git 폴더다)."""
    held, at = {}, ""
    for x in _git(top, "worktree", "list", "--porcelain", "-z").split("\0"):
        if x.startswith("worktree "):
            at = x[9:]
        elif x.startswith("branch refs/heads/"):
            held.setdefault(x[18:], []).append(at)
    common = _common(top)
    try:
        dirs = [common, *(e.path for e in os.scandir(os.path.join(common, "worktrees")) if e.is_dir())]
    except FileNotFoundError:
        dirs = [common]
    except OSError as e:
        raise _Lost(f"워크트리의 목록을 못 읽었다: {e}") from None
    for d in dirs:
        names = [_text(d, x, "head-name").strip() for x in ("rebase-merge", "rebase-apply")]
        names += _text(d, "rebase-merge", "update-refs").splitlines()[::3]
        for n in (*names, "refs/heads/" + _text(d, "BISECT_START").strip()):
            if n.startswith("refs/heads/") and len(n) > 11 and d not in held.setdefault(n[11:], []):
                held[n[11:]].append(d)
    return held


# ── 옛 값을 대고 옮기기 ─────────────────────────────────────────────────────

class _Tx:
    """`git update-ref --stdin` 하나. `prepare` 가 ref 를 모두 잠그고 옛 값을 견준 뒤라 `commit` 까지는 아무도 그 ref 를 못 바꾼다."""

    def __init__(self, top, why):
        self.p = subprocess.Popen(["git", *QUIET, "update-ref", "-m", why, "--stdin", "-z"], cwd=top, env=_local_env(), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        self.timer = threading.Timer(LOCAL_SEC, _stop, (self.p,))
        self.timer.start()

    def prepare(self, moves):
        """`[(ref, 새 값이나 "", 옛 값이나 "")]` → 다 맞아 잠갔나."""
        said = [b"start\0"]
        for ref, new, old in moves:
            name = os.fsencode(ref)
            said.append(b"create " + name + b"\0" + new.encode() + b"\0" if not old else
                        b"delete " + name + b"\0" + old.encode() + b"\0" if not new else
                        b"update " + name + b"\0" + new.encode() + b"\0" + old.encode() + b"\0")
        return self._say(b"".join(said) + b"prepare\0") and self._heard("start") and self._heard("prepare")

    def commit(self):
        return self._say(b"commit\0") and self._heard("commit")

    def _say(self, data):
        try:
            self.p.stdin.write(data)
            self.p.stdin.flush()
            return True
        except OSError:
            return False

    def _heard(self, what):
        return self.p.stdout.readline() == f"{what}: ok\n".encode()

    def close(self):
        """`commit` 하지 않았으면 끝나면서 잠금을 푼다."""
        with contextlib.suppress(OSError):
            self.p.stdin.close()
        self.p.wait()
        self.timer.cancel()
        self.p.stdout.close()


def _stop(p):
    """먼저 말로 — git 이 잠금 파일을 스스로 치운다. 답은 `_Tx` 가 읽고 있어 여기서는 기다리기만 한다."""
    for sig, sec in ((signal.SIGTERM, 3), (signal.SIGKILL, 10)):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, sig)
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(sec)
            return


def _move(top, moves, why, clear=None):
    """한 묶음으로 옮긴다 → 됐나. 옛 값이 하나라도 다르면 아무것도 안 한다. `clear` 는 ref 를 잠근 뒤에 한 번 더 묻는 것이다."""
    if not moves:
        return True
    for again in (True, False):
        try:
            tx = _Tx(top, why)
        except OSError as e:
            raise _Lost(str(e)) from None
        with contextlib.closing(tx):
            if tx.prepare(moves):
                return (clear is None or clear()) and tx.commit()
        if not again or not _free(top, {r: None for r, _new, _old in moves if r.startswith("refs/pc/")}):
            return False


# ── 죽은 git 의 잠금 파일 ───────────────────────────────────────────────────

_NO_LOCK = {b"cat-file", b"fsmonitor--daemon"}      # 오래 살면서 ref 를 안 잠그는 것


def _gits(top):
    """이 저장소의 ref 를 잠갔을 수 있는 산 git 들이 뜬 때(벽시계). 어느 저장소의 것인지 못 가리면 이 저장소의 것으로 친다."""
    places = [os.path.realpath(x) for x in (_common(top), *(x[9:] for x in _git(top, "worktree", "list", "--porcelain", "-z").split("\0")
                                                            if x.startswith("worktree ")))]
    with open("/proc/uptime", encoding="ascii") as f:
        boot = time.time() - float(f.read().split()[0])
    out = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/stat", "rb") as f:
                head, _, rest = f.read().rpartition(b")")
            cells = rest.split()
            if not head.partition(b"(")[2].startswith(b"git") or cells[0] in b"ZX":
                continue
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                argv = f.read().split(b"\0")
        except OSError:                             # 그새 끝났다
            continue
        if _NO_LOCK & set(argv):
            continue
        try:
            at = os.readlink(f"/proc/{pid}/cwd")
            with open(f"/proc/{pid}/environ", "rb") as f:
                told = [x[8:] for x in f.read().split(b"\0") if x.startswith(b"GIT_DIR=")]
            told += [x[10:] or b"/" for x in argv if x.startswith(b"--git-dir=")] + [b for a, b in zip(argv, argv[1:]) if a == b"--git-dir"]
            dirs = [at, *(os.path.realpath(os.path.join(at, os.fsdecode(x))) for x in told)]
        except PermissionError:
            dirs = places
        except OSError:
            continue
        if any(d == x or d.startswith(x + "/") for d in dirs for x in places):
            out.append(boot + int(cells[19]) / os.sysconf("SC_CLK_TCK"))
    return out


def _free(top, want):
    """임자가 죽은 잠금 파일을 치운다 → 치운 것이 있나. `want` 는 `{ref: 그 파일에 적혔을 값이나 None}` 이고 우리만 쓰는 ref 이거나 우리가 옮기던 것이다.

    그 파일보다 먼저 뜬 산 git 이 이 저장소에 하나라도 있으면 그것이 쥐고 있을 수 있어 안 치운다. 남도 쓰는 `refs/heads` 의 것은 `HEADS_LOCK_SEC` 넘게 묵은 것만이다."""
    common, found = _common(top), {}
    for ref, value in want.items():
        path = os.path.join(common, ref + ".lock")
        with contextlib.suppress(OSError):
            st = os.lstat(path)
            if ref.startswith("refs/heads/") and time.time() - st.st_mtime < HEADS_LOCK_SEC:
                continue
            if value is None or _text(path).strip() in ("", value):
                found[path] = st
    freed = False
    for wait in (0.3, 0.3, 0.6, 0):
        if not found:
            break
        first = min(_gits(top), default=float("inf"))
        for path, st in list(found.items()):
            if first > st.st_mtime + 1:             # 1초는 벽시계가 조금 움직인 몫이다. 그 안에 뜬 딴 git 은 곧 끝난다
                with contextlib.suppress(OSError):
                    now = os.lstat(path)
                    if (now.st_ino, now.st_mtime_ns) == (st.st_ino, st.st_mtime_ns):
                        os.unlink(path)
                    freed = True
                del found[path]
        if found:
            time.sleep(wait)
    return freed


_PACKED = ("packed-refs.lock", "packed-refs.new")     # 지우다 KILL 로 끊기면 둘 다 남고, 어느 하나만 있어도 다음 지우기가 진다


def _packed(top):
    """묶인 ref 파일이 막혔나. 막혔으면 하나씩 다시 해도 안 되고 ref 마다 git 의 잠금 기다림이 든다."""
    common = _common(top)
    return any(os.path.lexists(os.path.join(common, n)) for n in _PACKED)


def _stuck(top, refs):
    """그 ref 들을 막는 잠금 파일이 지금 있으면 그 글, 없으면 빈 글."""
    common = _common(top)
    for name in (*(r + ".lock" for r in refs), *_PACKED):
        with contextlib.suppress(OSError):
            at = time.strftime("%m-%d %H:%M", time.localtime(os.lstat(os.path.join(common, name)).st_mtime))
            return f"git 의 잠금 파일이 있다: {os.path.join(common, name)} ({at} 부터). 쓰는 git 이 없으면 사람이 지운다"
    return ""


def _jam(top):
    """`HEADS_LOCK_SEC` 넘게 묵은 묶인 ref 파일의 잠금이 있으면 그 글, 없으면 빈 글. 그동안은 ref 를 못 지워, 덮일 값에 세운 것을 못 거둔다
    (`_receive`)."""
    common = _common(top)
    for name in _PACKED:
        with contextlib.suppress(OSError):
            if time.time() - os.lstat(os.path.join(common, name)).st_mtime >= HEADS_LOCK_SEC:
                return _stuck(top, ())
    return ""


# ── 없어진 것을 남기기 ──────────────────────────────────────────────────────

def _slot(ref, pc):
    """`gone/<때>/` 아래의 자리. 받아 둔 것과 옮겨 놓은 것은 같은 브랜치다."""
    for head, kind in ((f"refs/pc/{pc}/shown/", "heads/"), (f"refs/pc/{pc}/", ""), (f"refs/wip/{pc}/", "wip/"), ("refs/remotes/origin/", "origin/")):
        if ref.startswith(head):
            return kind + ref[len(head):]
    return ref[len("refs/"):]


def _lone(top, pc, shas, refs, every=False, changing=()):
    """`shas` 가운데 남는 어느 ref 에서도 안 닿는 것. `every` 면 닿는 것까지 다다.

    `changing` 은 이번 받기가 값을 바꾸거나 지울 ref 라 남는 것으로 안 센다. 우리가 옮겨 놓은 `refs/heads/<b>` 도 그렇다 — 곧 따라 지우거나 새 값으로 덮는다."""
    ns, stays = f"refs/pc/{pc}/", set()
    shown = _under(refs, ns + "shown/")
    for r, sha in refs.items():
        ours = r.startswith((ns + "shown/", ns + "moving/")) or r.startswith("refs/heads/") and shown.get(r[11:]) == sha
        if not (ours or r in changing or re.match(r"refs/pc/[^/]+/gone/", r)):
            stays.add(sha)
    lone = set(shas)
    if not every:
        try:
            lone &= set(_git(top, "rev-list", "--stdin", feed="".join([*(f"{x}\n" for x in lone), *(f"^{x}\n" for x in stays)])).split())
        except _Lost:                               # 못 셌으면 다 남긴다
            pass
    return lone


def _keep(top, pc, going, every=False, changing=()):
    """지우거나 덮을 것들(`{ref: sha}`) 가운데 남는 어느 ref 에서도 안 닿는 것(`_lone`) → `{ref: 남기는 옮기기들}`. 같은 것이 `GONE_FRESH` 넘게 전에
    남겨져 있으면 새 때로 옮긴다 — 30일은 마지막으로 잃은 때부터다."""
    if not going:
        return {}
    ns, had = f"refs/pc/{pc}/", {}
    refs = _refs(top, *_HOLDERS)
    for r, sha in refs.items():
        if r.startswith(ns + "gone/"):
            had.setdefault((r[len(ns + "gone/"):].partition("/")[2], sha), []).append(r)
    lone = _lone(top, pc, going.values(), refs, every, {*going, *changing})
    used, t, out, done = {r[len(ns + "gone/"):].partition("/")[0] for r in refs if r.startswith(ns + "gone/")}, time.time(), {}, set()
    while (at := time.strftime("%Y%m%d-%H%M%S", time.localtime(t))) in used:        # 같은 초의 `a` 와 `a/b` 는 한 자리에 못 선다
        t += 1
    fresh = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() - GONE_FRESH))
    for r, sha in going.items():
        slot = _slot(r, pc)
        olds = had.get((slot, sha), [])
        if sha in lone and (slot, sha) not in done and not any(old[len(ns + "gone/"):] >= fresh for old in olds):
            done.add((slot, sha))
            out[r] = [(f"{ns}gone/{at}/{slot}", sha, ""), *((old, "", sha) for old in olds)]
    return out


def _moves(kept, refs):
    """`_keep` 의 답에서 `refs` 의 몫."""
    return [m for r in refs for m in kept.get(r, ())]


def _told(key, pc, moves):
    """남긴 것을 저널에. 띄우는 명령의 표준 출력은 남이 읽어 표준 오류로 쓴다."""
    for ref, sha, _old in moves:
        if sha:                                     # 빈 것은 앞 때의 것을 거두는 옮기기다
            print(f"[모음 {pc}] {key}: {pc} 에서 없어진 {ref.split('/', 5)[5]} {sha} 를 {ref} 에 남겨 두었다", file=sys.stderr, flush=True)


def _drop(top, key, pc, going, kept):
    """옮겨 두면서 지운다 → 못 지운 ref. 한 묶음이 지면 하나씩 한다."""
    if not going:
        return []

    def go(refs):
        if not _move(top, [*((r, "", going[r]) for r in refs), *_moves(kept, refs)], f"gather {pc}"):
            return False
        _told(key, pc, _moves(kept, refs))
        return True
    if go(list(going)):
        return []
    return list(going) if _packed(top) else [r for r in going if not go([r])]


def _cleaned(top, key, pc, going):
    """`going` 가운데 그 PC 가 스스로 지운 떠 둔 것 — 커밋했거나 치운 것이라 잃은 것이 아니다. 떠 둔 워크트리가 그 PC 의 목록에 아직 있으면 그렇다.
    목록이나 워크트리의 자리를 모르면 아니다."""
    wips = {r: sha for r, sha in going.items() if r.startswith(f"refs/wip/{pc}/")}
    trees = _listed(key, pc) if wips else None
    if trees is None:
        return set()
    paths, out = {t.get("path") for t in trees if isinstance(t, dict)}, set()
    for r, sha in wips.items():
        try:                                        # `wipsnap` 이 적은 글: `wip: <id>`, 빈 줄, JSON
            at = json.loads(_git(top, "cat-file", "commit", sha).split("\n\n", 2)[2])["path"]
        except (_Lost, ValueError, IndexError, KeyError, TypeError):
            continue
        if isinstance(at, str) and at in paths:
            out.add(r)
    return out


def _hold(top, pc, over, every, changing):
    """덮기 전에 — 덮일 값(`over`, `{ref: 옛 값}`)에 ref 를 세워 둔다. 새 끝이 새 일 없는 것인지는 받은 뒤에야 알 수 있어, 그사이에 끊겨도 남게 한다.
    브랜치와 인계문 아닌 것은 `every` 일 때만. 앞서 남겨 둔 값은 그대로 둔다. → `_settle` 에 줄 `(가릴 것, 여기서 새로 적은 것 {ref: 옮기기})`."""
    picked = {r: sha for r, sha in over.items() if every or r.startswith((f"refs/pc/{pc}/heads/", f"refs/pc/{pc}/handoff/"))}
    made = {r: ms[0] for r, ms in _keep(top, pc, picked, changing=changing).items() if len(ms) == 1}
    if made and not _move(top, list(made.values()), f"gather {pc}"):
        what = ", ".join(f"{r} {over[r]}" for r in made)
        raise _Lost(_stuck(top, [r for r, _new, _old in made.values()]) or f"덮일 것을 못 남겼다: {what}"[:300])
    return picked, made


def _bases(top, repo, pc, more):
    """새 끝을 견줄 기준 브랜치의 끝들. 모르면 None — 집이 다른 작업자라 어디까지 갔는지 모르거나, 그 PC 가 지금 말한 기준 브랜치의 끝(`more`)을
    아직 안 받았거나, 기준 브랜치가 없다."""
    if repo.home not in ("", pc):
        return None
    more = [*filter(None, more)]
    tips = [*_refs(top, _base_ref(repo), f"refs/pc/{pc}/heads/{repo.base}").values(), *more]
    kinds = _git(top, "cat-file", "--batch-check=%(objecttype)", feed="".join(f"{x}\n" for x in tips)).splitlines() if tips else []
    if any(kind != "commit" for kind in kinds[len(tips) - len(more):]):
        return None
    return [sha for sha, kind in zip(tips, kinds) if kind == "commit"] or None


def _settle(top, key, repo, pc, hold, every, changing, more=()):
    """받은 뒤에 `_hold` 가 세운 것을 가린다. `every`(한꺼번에 거의 다 없어진 차례)면 다 남기고, 아니면 지금의 어느 ref 에서도 안 닿는 옛 값 가운데
    새 끝이 새 일 없는 브랜치이거나 가릴 수 없는 것만이다 — 보통의 커밋과, 기준 브랜치를 아는 리베이스는 안 쌓인다. 인계문은 앞으로만 자라는
    사슬이라 안 닿게 덮이면 새 끝을 안 보고 남긴다."""
    picked, made = hold
    if not picked:
        return
    need = set(picked)
    if not every:
        lone = _lone(top, pc, picked.values(), _refs(top, *_HOLDERS), changing=changing)
        need = {r for r, sha in picked.items() if sha in lone}
        if need and (bases := _bases(top, repo, pc, more)):
            new = _refs(top, *need)
            own = set(_git(top, "rev-list", "--stdin", feed="".join([*(f"{x}\n" for x in new.values()), *(f"^{x}\n" for x in bases)])).split())
            need = {r for r in need if r.startswith(f"refs/pc/{pc}/handoff/") or new.get(r) not in own}
    renew = _keep(top, pc, {r: picked[r] for r in need}, changing=changing)
    renew = _moves(renew, renew)
    # 못 옮겨도 잃는 것은 없다 — 남길 것에는 세웠거나 앞서 남긴 ref 가 있다
    if not _move(top, [*renew, *((ref, "", sha) for r, (ref, sha, _old) in made.items() if r not in need)], f"gather {pc}"):
        renew = []
    _told(key, pc, [*(made[r] for r in made if r in need), *renew])


def _most(lost, held):
    """저장소가 새것이 됐나 — `held` 개를 갖고 있다가 `lost` 개가 없어졌다."""
    return lost >= MANY_MIN and lost * 2 > held


def _gone(top, pc):
    """날이 다한 것을 걷고 남은 것을 센다 → 상태에 설 칸. 없으면 빈 것."""
    ns = f"refs/pc/{pc}/"
    refs = _refs(top, ns + "gone/", ns + "heads/")
    have, last = _under(refs, ns + "gone/"), time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() - GONE_DAYS * 86400))
    old = [n for n in have if re.fullmatch(r"\d{8}-\d{6}", n.partition("/")[0]) and n < last]
    if old and _move(top, [(ns + "gone/" + n, "", have[n]) for n in old], f"gather {pc}"):
        for n in old:
            del have[n]
    if not have:
        return {}
    new, heads = sorted(have, reverse=True), collections.Counter(n.split("/")[0] for n in have if n.split("/")[1] == "heads")
    new.sort(key=lambda x: x.split("/")[1] == "heads", reverse=True)        # 브랜치부터. 떠 둔 것에 밀려 안 보이면 안 된다
    new = new[:GONE_SAY]
    at, n = max(((at, n) for at, n in heads.items() if n >= MANY_MIN), default=("", 0))
    return {"n": len(have), "last": [[x.partition("/")[2].removeprefix("heads/"), have[x], x.partition("/")[0]] for x in new],
            "many": f"{at[4:6]}-{at[6:8]} {at[9:11]}:{at[11:13]} 에 브랜치 {n}개가 한꺼번에 없어졌다" if n > len(_under(refs, ns + "heads/")) else ""}


# ── 받기 ────────────────────────────────────────────────────────────────────

@contextlib.contextmanager
def _lock(name, sec, why="다른 프로세스가 {} 를 받는 중이다"):
    path = wdhome.own_in_test(wdhome.path("run", "gather", f"{name}.lock"))
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd, until = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600), time.monotonic() + sec
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    raise Failed(why.format(name), "busy") from None
                time.sleep(0.05)
        yield
    finally:
        os.close(fd)


def _names(branch):
    """브랜치의 이름인가. 별표와 `:` 는 refspec 의 말이 된다."""
    if not isinstance(branch, str) or not branch or len(branch) > 250 or branch.startswith("-") or re.search(r"[\0-\x20\x7f~^:?*\[\\]", branch):
        raise Failed("브랜치의 이름이 아니다", "refused")
    return branch


def _clash(name, names):
    """`name` 과 한 저장소에 함께 못 서는 이름(`a` 와 `a/b`)이 `names` 에 있으면 그것."""
    parts = name.split("/")
    up = next((x for i in range(1, len(parts)) if (x := "/".join(parts[:i])) in names), "")
    return up or next((x for x in names if x.startswith(name + "/")), "")


def _litter(top):
    """받다 만 묶음을 치운다 — git 은 끊긴 `index-pack` 의 것을 두 주 뒤에나 지운다. `LITTER_SEC` 안 된 것과 열려 있는 것은 둔다."""
    folder, old = os.path.join(_common(top), "objects", "pack"), time.time() - LITTER_SEC
    try:
        mine = {e.path for e in os.scandir(folder) if e.name.startswith(("tmp_pack_", "tmp_idx_", "tmp_rev_")) and e.stat().st_mtime < old}
    except OSError:
        return
    if not mine:
        return
    used = set()
    for pid in filter(str.isdigit, os.listdir("/proc")):
        with contextlib.suppress(OSError):
            for fd in os.scandir(f"/proc/{pid}/fd"):
                with contextlib.suppress(OSError):
                    used.add(os.readlink(fd.path))
    for p in mine:
        if os.path.realpath(p) not in used:
            with contextlib.suppress(OSError):
                os.unlink(p)


def _fetch(top, key, pc, specs, into, *, till, ff=False, again=True):
    """`into` 는 이번에 적을 이 PC 의 ref 들이다. `ff` 면 브랜치와 인계문은 앞으로 자란 것만 받는다 — 되감긴 것은 두고 지며, 나머지는 옮겨 간다."""
    _litter(top)
    if ff:
        specs = [s[1:] if s.startswith(("+refs/heads/", "+refs/handoff/")) else s for s in specs]
    try:
        _far(top, pc, "fetch", "-q", "--no-write-fetch-head", "--no-tags", "--no-prune", "--no-auto-maintenance", "--no-recurse-submodules",
             # `--no-show-forced-updates` 는 `+` 없이도 덮게 한다. 저장소 설정의 `fetch.showForcedUpdates=false` 도 같아서 `ff` 면 켠다
             *(["--show-forced-updates"] if ff else ["--atomic", "--no-show-forced-updates"]), f"far:{key}", *specs, sec=till.left())
    except farside.Trouble as e:
        if e.code == "failed" and (lock := _stuck(top, into)):
            if again and _free(top, dict.fromkeys(into)):
                return _fetch(top, key, pc, specs, into, till=till, ff=ff, again=False)
            raise _Lost(lock) from None
        if e.code == "failed":                          # 받다가 끊긴 것을 git 은 여러 말로 한다. 끊겼으면 여기서 `Away` 다
            farside.ask(pc, "ping", {}, timeout=till.left(5))
        raise


def _receive(top, key, pc, specs, into, over, every, changing, *, till):
    """덮일 값(`over`)을 세우고 받는다 → `_settle` 에 줄 것. 묵은 잠금이 있으면(`_jam`) 먼저 앞으로 자란 것만 받아 본다 — 다 되면 세울 것이 없어,
    커밋마다 남김 ref 가 쌓이지 않는다. 되감긴 것이 섞였으면 그것의 옛 값만 세우고 평소대로 받는다."""
    if not every and _jam(top):                             # `every` 면 떠 둔 것도 남겨야 해서 먼저 안 받는다
        try:
            _fetch(top, key, pc, specs, into, till=till, ff=True)
            return {}, {}
        except _Lost:                                       # 앞으로 자란 것은 이미 옮겨 갔다 — 안 덮일 값만 남긴다
            now = _refs(top, "refs/")
            over = {r: sha for r, sha in over.items() if now.get(r) == sha}
    hold = _hold(top, pc, over, every, changing)            # 받으면 덮여 없으니 앞에서 남긴다
    _fetch(top, key, pc, specs, into, till=till)
    return hold


def _trees(pc):
    """그 PC 가 올린 `trees.json`. 못 읽거나 꼴이 아니면 None."""
    import mirror
    try:
        got = mirror.read_json(os.path.join(mirror.root(), pc, mirror.TREES))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and isinstance(got.get("repos"), dict) else None


def _listed(key, pc):
    """그 PC 의 워크트리 행들. 목록을 못 읽으면 None — 없는 것이 아니라 모르는 것이다."""
    row = (_trees(pc) or {"repos": {}})["repos"].get(key)
    trees = row.get("trees") if isinstance(row, dict) else None
    return trees if isinstance(trees, list) else None


def _standing(key, pc):
    """그 PC 에 워크트리가 있는 브랜치들. 모르면 None."""
    if (trees := _listed(key, pc)) is None:
        return None
    return {t["branch"] for t in trees if isinstance(t, dict) and isinstance(t.get("branch"), str) and t["branch"]}


def pull(key, pc, branch=None, *, sec=None, wait=LOCK_SEC):
    """그 PC 의 브랜치를 받아 옮긴다. `branch` 를 주면 그것 하나다(없으면 `Gone`).

    → `{"sha": 받은 그 브랜치의 값(통째면 빈 글), "moved": [옮긴 이름], "dropped": [지운 이름], "kept": {이름: 안 옮긴 까닭}, "again": 곧 다시 해 볼 것인가,
    "base": 까닭, "gone": 저쪽에서 없어져 남겨 둔 것 `{"n": 수, "last": [[이름, sha, 때]], "many": 한꺼번에 없어졌다는 글}`,
    "stuck": 저쪽에서 없어진 것을 못 치운 까닭(묵은 잠금이 ref 지우기를 막고 있으면 그 글)}`.
    `base` 는 집이 그 PC 일 때 이 PC 의 기준 브랜치가 못 따라간 까닭이다. `sec` 은 전체의 시한, `wait` 은 그 가운데 잠금을 기다리는 초다."""
    repo, ns = _repo(key), f"refs/pc/{farside._named(pc)}/"
    if branch is not None:
        _names(branch)
    till = _Till(sec or (FETCH_SEC if branch is None else ONE_SEC))
    with _lock(key, till.left(wait)):
        if branch is not None:
            ref = ns + "heads/" + branch
            far = _far_refs("/", key, pc, "refs/heads/*", sec=till.left(ASK_SEC))      # 다 묻는 것과 값이 같고, 저장소가 새것인지 보인다
            if not (sha := far.get("refs/heads/" + branch)):
                raise _no_branch(pc, branch)
            left = []
            if _refs(repo.path, ref).get(ref) != sha:
                # `a` 를 갖고 있으면 `a/b` 를 못 적는다. 그 PC 에 `branch` 가 있으니 그런 것은 저쪽에서 없어졌다
                way = {r: was for r, was in _refs(repo.path, ns + "heads/").items() if _clash(branch, {r[len(ns + "heads/"):]})}
                left = _drop(repo.path, key, pc, way, _keep(repo.path, pc, way))
                held = _under(_refs(repo.path, ns + "heads/"), ns + "heads/")
                every = _most(sum("refs/heads/" + b not in far for b in held), len(held))
                was = _refs(repo.path, ref)
                hold = _receive(repo.path, key, pc, [f"+refs/heads/{branch}:{ref}"], [ref], was, every, was, till=till)
                _settle(repo.path, key, repo, pc, hold, every, (), (far.get("refs/heads/" + repo.base),))
                sha = _refs(repo.path, ref).get(ref) or ""
            got, base, gone = _show(repo, key, pc, only=branch), "", {}
        else:
            sha, home_here = "", repo.home == pc
            before = _under(_refs(repo.path, ns + "origin/"), ns + "origin/")
            try:
                left = _all(key, repo, pc, home_here, till)
            finally:
                if home_here:                   # 받은 바로 뒤에, 일부만 받고 졌어도 — 다음 받기에는 「바뀐 것」이 없다
                    _origin(repo.path, key, pc, before)
            got = _show(repo, key, pc)
            got["again"] = got["again"] or bool(left)
            base = ""
            if home_here:
                base, later = _home_base(repo, pc)
                got["again"] = got["again"] or later
            gone = _gone(repo.path, pc)
        return {"sha": sha, **got, "base": base, "gone": gone,
                "stuck": (_stuck(repo.path, left) or f"{pc} 에서 없어진 {left[0]} 을 못 치웠다") if left else _jam(repo.path)}


def _all(key, repo, pc, home_here, till):
    """통째로 받는다 → 못 지운 ref. 움직인 것이 없으면 묻기만 한다."""
    top, ns = repo.path, f"refs/pc/{pc}/"
    ways = [("refs/heads/", ns + "heads/"), ("refs/handoff/", ns + "handoff/"), (f"refs/wip/{pc}/", f"refs/wip/{pc}/")]
    if home_here:
        ways.append(("refs/remotes/origin/", ns + "origin/"))
    theirs = _far_refs(top, key, pc, *(a + "*" for a, _b in ways), sec=till.left(ASK_SEC))
    if not any(r.startswith("refs/heads/") for r in theirs):
        raise Failed(f"{pc} 의 저장소에 브랜치가 하나도 없다 — 지운 것으로 치지 않는다")
    want = {b + r[len(a):]: sha for a, b in ways for r, sha in theirs.items() if r.startswith(a) and r != "refs/remotes/origin/HEAD"}
    have = _refs(top, *(b for _a, b in ways))
    if want == have:
        return []
    going, held = {r: sha for r, sha in have.items() if r not in want}, [r for r in have if r.startswith(ns + "heads/")]
    lost = [r for r in going if r.startswith(ns + "heads/")]
    every = _most(len(lost), len(held))
    # 저장소가 새것이면 같은 자리의 떠 둔 것도 잃은 것이다
    cleaned = set() if every else _cleaned(top, key, pc, going)

    def keep(part):
        nonlocal cleaned

        def of(some):
            return _keep(top, pc, some, every, changing={*part, *over})
        kept = of({r: sha for r, sha in part.items() if r not in cleaned})
        # 브랜치를 하나라도 잃은 차례면 같이 없어진 떠 둔 것을 작업자가 스스로 지운 것으로 치지 않는다
        if cleaned and any(r.startswith(ns + "heads/") for r in kept):
            kept.update(of({r: going[r] for r in cleaned}))
            cleaned = set()
        return kept
    over = {r: sha for r, sha in have.items() if r in want and want[r] != sha}
    # 이름이 폴더가 되거나 폴더가 이름이 되면(`a` → `a/b`) 한 묶음에 못 담긴다. 저쪽에서 없어진 이름만 먼저 치운다
    fresh = set(want) - set(have)
    first = {r: sha for r, sha in going.items() if _clash(r, fresh)}
    kept = keep(first)
    first.update({r: going[r] for r in kept})           # 함께 남기는 떠 둔 것은 같은 묶음에서 옮긴다 — 뒤의 받기가 져도 남는다
    left = _drop(top, key, pc, first, kept)
    rest = {r: sha for r, sha in going.items() if r not in first}
    if fresh := want.items() - have.items():
        hold = _receive(top, key, pc, [*(f"+{a}*:{b}*" for a, b in ways), *(["^refs/remotes/origin/HEAD"] if home_here else [])],
                        [r for r, _sha in fresh], over, every, {*over, *rest}, till=till)
        _settle(top, key, repo, pc, hold, every, rest)                              # 이번에 지울 것은 아직 서 있어 남는 것으로 안 센다
    over = {}
    return left + _drop(top, key, pc, rest, keep(rest))


def _origin(top, key, pc, before):
    """지난 받기 뒤에 집에서 바뀐 `origin/*` 를 이 PC 로. `before` 는 그때 받은 값이다. 이 PC 가 스스로 더 새로 받은 값은 뒤로 안 돌린다.
    없어진 이름은 이 PC 의 값이 그때 받은 값 그대로일 때만 지운다."""
    theirs, mine = _under(_refs(top, f"refs/pc/{pc}/origin/"), f"refs/pc/{pc}/origin/"), _under(_refs(top, "refs/remotes/origin/"), "refs/remotes/origin/")
    why, ns = f"gather {pc}", "refs/remotes/origin/"
    drop = {ns + n: sha for n, sha in before.items() if n not in theirs and n != "HEAD" and mine.get(n) == sha}
    move = []
    for n, sha in theirs.items():
        cur = mine.get(n, "")
        if n == "HEAD" or cur == sha or before.get(n) == sha:
            continue
        # `cur..sha` 가 비면 집의 값이 여기 것의 조상이다. 여기 값이 그때 받은 것 그대로면 원격이 되감긴 것이라 따라간다
        if cur and cur != before.get(n) and not _git(top, "rev-list", "-n1", f"{cur}..{sha}", "--").strip():
            continue
        move.append((ns + n, sha, cur))
    _drop(top, key, pc, drop, _keep(top, pc, drop))
    if not _move(top, move, why):
        for one in move:                            # 그사이 이 PC 가 스스로 받은 것이 섞였다
            _move(top, [one], why)


def _show(repo, key, pc, only=None):
    """받아 둔 것을 `refs/heads` 로 옮긴다 → `{"moved", "dropped", "kept", "again"}`."""
    top, ns, kept, late = repo.path, f"refs/pc/{pc}/", {}, []
    standing = _standing(key, pc)
    if standing is None:
        return {"moved": [], "dropped": [], "kept": {only: f"{pc} 의 워크트리 목록을 아직 모른다"} if only else {}, "again": False}
    refs = _refs(top, "refs/heads/", ns + "heads/", ns + "shown/", ns + "moving/")
    mine, theirs, shown = _under(refs, "refs/heads/"), _under(refs, ns + "heads/"), _under(refs, ns + "shown/")
    held, moving = _out(top), {b: sha for b, sha in _under(refs, ns + "moving/").items() if only in (None, b)}
    _heal(top, pc, moving, mine, shown)

    def pair(b, new, cur, was):
        return [*([("refs/heads/" + b, new, cur)] if new != cur else []), *([(ns + "shown/" + b, new, was)] if new != was else [])]

    def run(plan):
        """`{브랜치: 옮기기들}` → 된 이름. 한 묶음이 지면 하나씩 다시 한다."""
        def clear():
            return not (_out(top).keys() & plan.keys())
        if not plan:
            return []
        aim = {b: next((new or old for r, new, old in ms if r.startswith("refs/heads/")), "") for b, ms in plan.items()}
        aim = {b: sha for b, sha in aim.items() if sha}         # `shown` 만 맞추는 것은 반쪽이 없다
        if not _move(top, [(ns + "moving/" + b, sha, moving.get(b, "")) for b, sha in aim.items() if moving.get(b) != sha], f"gather {pc}"):
            why = _stuck(top, [ns + "moving/" + b for b in aim]) or "옮긴다는 표지를 못 적었다"
            kept.update(dict.fromkeys(plan, why))
            late.extend(plan)
            return []
        moving.update(aim)
        done = list(plan) if _move(top, [m for ms in plan.values() for m in ms], f"gather {pc}", clear) else []
        packed = not done and _packed(top)
        for b, ms in plan.items() if not done else ():
            if not packed and _move(top, ms, f"gather {pc}", lambda b=b: b not in _out(top)):
                done.append(b)
            else:
                kept[b] = _stuck(top, [r for r, _new, _old in ms]) or "옮기는 사이에 이 PC 에서 바뀌었다"
                late.append(b)
        return done

    drops, forget = {}, {}
    for b, was in shown.items():
        if b in theirs or only not in (None, b):
            continue
        if mine.get(b) != was:                      # 사람이 고쳤거나 이미 지웠다 — 이제 우리 것이 아니다
            forget[ns + "shown/" + b] = was
        elif b in held or b == repo.base:
            kept[b] = "저쪽에서 지웠지만 이 PC 의 워크트리에 펴져 있다"
        else:
            drops[b] = pair(b, "", was, was)
    _drop(top, key, pc, forget, _keep(top, pc, forget))
    last = _keep(top, pc, {"refs/heads/" + b: shown[b] for b in drops})
    for r, ms in last.items():
        drops[r[11:]].extend(ms)
    dropped = run(drops)
    _told(key, pc, _moves(last, ("refs/heads/" + b for b in dropped)))
    for b in dropped:
        del mine[b]
    for b in dict.fromkeys((*drops, *(r[len(ns + "shown/"):] for r in forget))):
        shown.pop(b, None)
    # 지우는 묶음에 함께 안 담는다. 묶인 ref 파일(packed-refs)에서 먼저 빠져 `heads` 만 남은 채 끊기면 우리 것인지 모르게 된다
    if stale := {b: sha for b, sha in moving.items() if b not in theirs and b not in shown}:
        if _move(top, [(ns + "moving/" + b, "", sha) for b, sha in stale.items()], f"gather {pc}"):
            for b in stale:
                del moving[b]

    plan = {}
    for b, sha in theirs.items():
        if only not in (None, b) or b not in standing or b == repo.base:
            continue
        cur, was = mine.get(b, ""), shown.get(b, "")
        if cur == was == sha:
            continue
        if b in held:
            kept[b] = "이 PC 의 워크트리에 펴져 있다"
        elif cur and cur != was:
            kept[b] = "이 PC 에 같은 이름의 브랜치가 따로 있다"
        elif not cur and (x := _clash(b, mine) or _clash(b, shown)):
            kept[b] = f"이 PC 의 브랜치 {x} 와 이름이 겹친다"
        else:
            plan[b] = pair(b, sha, cur, was)
    moved = run(plan)
    return {"moved": moved, "dropped": dropped, "kept": dict(list(kept.items())[:KEPT_MAX]), "again": bool(late)}


def _heal(top, pc, moving, mine, shown):
    """앞 받기가 옮기다 끊긴 것의 `shown` 을 맞춘다(`shown` 도 고쳐 둔다)."""
    cut = {b: sha for b, sha in moving.items() if shown.get(b) != sha}
    if not cut:
        return
    why = f"gather {pc}"
    _free(top, {"refs/heads/" + b: sha for b, sha in cut.items()})
    # 값이 같아도 이 PC 가 스스로 만든 것일 수 있다 — ref 의 기록에 마지막으로 적은 것이 우리여야 한다. 기록을 안 남기는 저장소면 우리 것으로 안 친다
    half = {b: sha for b, sha in cut.items() if mine.get(b) == sha
            and _git(top, "log", "-g", "-1", "--format=%gs", "refs/heads/" + b, "--", ok=(0, 128)).strip() == why}
    if _move(top, [(f"refs/pc/{pc}/shown/{b}", sha, shown.get(b, "")) for b, sha in half.items()], why):
        shown.update(half)


def _home_base(repo, pc):
    """→ `(못 옮긴 까닭, 곧 다시 볼까)`. 배포가 이 체크아웃의 파일을 옮기는 동안에는 안 옮기고, 옮기는 동안에는 배포가 못 시작한다."""
    import pccode
    ref, mine = f"refs/pc/{pc}/heads/{repo.base}", "refs/heads/" + repo.base
    now = _refs(repo.path, ref, mine)
    if not (sha := now.get(ref)):
        return f"{pc} 에 기준 브랜치 {repo.base} 가 없다", False
    if now.get(mine) == sha:
        return "", False
    with pccode.no_deploy() as free:
        return (follow_base(repo.path, repo.base, sha), False) if free else ("배포가 끝나면 따라간다", True)


def tip(key, pc, branch, *, sec=ASK_SEC):
    """그 PC 의 그 브랜치가 지금 가리키는 커밋. 없으면 `Gone`."""
    ref = "refs/heads/" + _names(branch)
    sha = _far_refs("/", key, pc, ref, sec=sec).get(ref)
    if not sha:
        raise _no_branch(pc, branch)
    return sha


def _no_branch(pc, branch):
    return Gone(f"{pc} 에 브랜치 {branch} 가 없다")


# ── 보내기 ──────────────────────────────────────────────────────────────────

SENDING = "기준 브랜치를 보내는 중"


_slow = {}      # (저장소, PC) → 이때까지는 보내 보지 않는다. (None, PC) 는 물어도 답이 없던 PC 라 이때까지 묻지 않는다. 함께 쓰는 저장소의 그것은 ((저장소, "ask"), PC)


def push(key, pc, refs, *, sec=ONE_SEC, wait=None):
    """이 PC 의 ref 를 그 PC 의 `refs/pc/` 아래로 보낸다 → `{그쪽 ref: 보낸 sha}`. 이 PC 의 `refs/heads/<b>` 는 `refs/pc/<이 PC>/heads/<b>` 로, 다른
    PC 에서 받아 둔 `refs/pc/<남>/heads/<b>` 는 같은 이름으로, 떠 둔 `refs/wip/<남>/<id>` 는 `refs/pc/<남>/wip/<id>` 로 간다(창구는 `refs/pc/` 밖을 안
    받는다). 이 PC 에 없는 ref 는 `Failed`.
    같은 PC 로 같은 저장소를 두 번 나르지 않게 하나씩 보낸다. 앞의 것을 `wait` 초(없으면 `sec`) 기다리고, 안 끝나면
    `Failed(code="busy")` 다."""
    import owner
    repo, me, want, till = _repo(key), "", {}, _Till(sec)
    for ref in refs:
        if ref.startswith("refs/heads/"):
            me = me or owner.pc_name() or hub_name()
            want[f"refs/pc/{me}/heads/{_names(ref[11:])}"] = ref
        elif re.fullmatch(r"refs/pc/[^/]+/(heads|handoff)/.+", ref):
            want[_names(ref)] = ref
        elif m := re.fullmatch(r"refs/wip/([^/]+)/(.+)", ref):
            want[_names(f"refs/pc/{m[1]}/wip/{m[2]}")] = ref
        else:
            raise Failed(f"보내지 않는 ref 다: {ref}", "refused")
    have = _refs(repo.path, *want.values()) if want else {}
    if lack := [r for r in want.values() if r not in have]:
        raise Failed(f"이 PC 에 {lack[0]} 가 없다")
    sent = {there: have[here] for there, here in want.items()}
    if not sent:
        return sent
    with _lock(f"{key}.{farside._named(pc)}", till.left() if wait is None else till.left(wait), SENDING + "이다"):
        _far(repo.path, pc, "push", "-q", "--atomic", "--no-verify", "--no-signed", "--no-follow-tags", "--recurse-submodules=no", f"far:{key}",
             *(f"+{sha}:{there}" for there, sha in sent.items()), sec=till.left())
    return sent


def hand(key, pc, branch, home, *, sec=ONE_SEC, wait=LOCK_SEC):
    """`pc`(빈 글이면 이 PC)의 브랜치를 지금 받아 집 `home` 으로 보낸다 → `(집에 놓인 ref, sha)`. 그 PC 가 안 닿으면 `Away`, 그 브랜치가 없으면
    `Gone` 이고, 집에 못 보낸 것은 다 `Failed` 다 — 부른 쪽이 원천의 말로 읽으면 안 된다. `wait` 은 남의 받기를 기다리는 초다."""
    till, ref = _Till(sec), "refs/heads/" + _names(branch)
    if pc:
        ref = f"refs/pc/{farside._named(pc)}/heads/{branch}"
        pull(key, pc, branch, sec=sec, wait=wait)
    elif ref not in _refs(_repo(key).path, ref):
        raise _no_branch("관제소 PC", branch)
    try:
        return next(iter(push(key, home, [ref], sec=till.left()).items()))
    except farside.Trouble as e:
        import repo_state       # 함수 안 — 조사 도우미만 쓴다
        raise Failed(f"{repo_state.josa(home, '으로', '로')} 못 보냈다: {e.why}") from None


def clear_way(key, pc, branch):
    """이 PC 에 받아 둔 `pc` 의 이름 가운데 `branch` 와 함께 못 서는 것(`a` 와 `a/b`)을 지운다. 그 PC 에 `branch` 가 있으면 그것은 거기서 없어졌고,
    남길 것은 관제소가 `gone` 에 남긴다."""
    top, ns = _repo(key).path, f"refs/pc/{pc}/heads/"
    way = {r: sha for r, sha in _refs(top, ns).items() if _clash(branch, {r[len(ns):]})}
    if way:
        _move(top, [(r, "", sha) for r, sha in way.items()], "gather")


def lead(key, pc, *, sec=ONE_SEC):
    """그 PC 의 기준 브랜치를 집의 것까지 따라가게 한다 → 못 따라간 까닭(빈 글이면 같다). 안 닿거나 `sec` 안에 안 끝나면 `Away`, 그 PC 에 저장소가 없으면
    `Gone` 이다.

    집이 끊겼으면 마지막으로 받아 둔 것까지 맞추고 그렇다고 말한다."""
    import errand
    repo, note, till = _repo(key), "", _Till(sec)
    joins = bool(shared(repo))
    if repo.home == pc and not joins:
        return ""
    ref = "refs/heads/" + repo.base if joins else _base_ref(repo)       # 합치는 것은 집이 어디든 관제소 PC 다
    if joins and _holds(repo.path, f"refs/pc/{farside._named(pc)}/heads/{repo.base}", ref):
        return ""
    mute = (key, "ask") if joins else None          # 함께 쓰는 저장소는 시한이 짧다(`share`) — 거기서 늦은 것으로 다른 저장소의 발사를 물리지 않는다
    if time.monotonic() < _slow.get((mute, pc), 0):
        raise Away(f"{pc} 에서 답이 안 온다")
    if repo.home and not joins:
        try:
            pull(key, repo.home, repo.base, sec=sec / 2)        # 집이 느려도 이 PC 의 몫은 남긴다
        except farside.Trouble as e:
            note = f"집({repo.home})의 기준 브랜치를 새로 못 받아 마지막으로 받은 것에 맞췄다: {e.why}"
    sha = _refs(repo.path, ref).get(ref)
    if not sha:
        return note or f"이 PC 에 기준 브랜치 {repo.base} 가 없다"
    left, asked = till.left(ASK_SEC), time.monotonic()
    try:
        with contextlib.suppress(Gone):             # 브랜치만 없는 것이면 만든다. 저장소가 없는 것은 `push` 가 다시 말한다
            if tip(key, pc, repo.base, sec=left) == sha:
                return note
    except Away as e:                               # 창구는 답이 없으면 `DIAL_SEC` 에 스스로 접는다 — 그만큼 걸린 것도 시한이 다한 것이다
        if isinstance(e, _Late) or time.monotonic() - asked >= farpipe.DIAL_SEC:
            _slow[mute, pc] = time.monotonic() + SLOW_SEC
        raise
    if time.monotonic() < _slow.get((key, pc), 0):
        raise Away(f"{SENDING}이다")
    try:
        push(key, pc, [ref], sec=till.left(), wait=sec / 4)
    except farside.Trouble as e:
        if e.code == "busy" or isinstance(e, _Late):
            _slow[key, pc] = time.monotonic() + SLOW_SEC
        if not isinstance(e, _Late):
            raise
        raise Away(f"{SENDING}이다({sec:g}초 안에 다 못 보냈다)") from None
    try:
        got = errand.call(pc, "sync" if joins else "base", {"repo": key, "sha": sha}, timeout=till.left(FOLLOW_SEC))
    except errand.Unsure as e:
        if time.monotonic() >= till.end:            # 그 PC 는 이어서 따라간다. 다음에 물으면 같다
            raise Away(f"{pc} 에서 기준 브랜치를 따라가는 중이다") from None
        return f"{pc} 의 기준 브랜치가 따라갔는지 모른다: {e.reason}"
    except errand.Refused as e:
        if e.code == "away":
            raise Away(e.reason) from None
        raise Failed(e.reason, e.code) from None
    return str(got.get("why") or got.get("reason") or note)


# ── 모든 PC 의 세션이 함께 쓰는 저장소 ─────────────────────────────────────

MERGES = "claude-merge.jsonl"
MERGES_READ = 1 << 20           # 겹친 수를 세며 읽는 끝부분. 한 줄이 수백 바이트라 7일치가 넉넉하다


def shared(repo):
    """합치는 명령(선언의 `[shared] cmd`). 함께 쓰는 저장소가 아니거나 선언이 깨졌으면 빈 목록. 이 PC 의 기준 브랜치에서 읽는다 — `origin` 은
    GitHub 에 안 닿는 PC 에 없고, 다른 PC 의 것은 합치기 전에는 명령이 되면 안 된다(합친 뒤에는 그 PC 의 커밋도 이 선언과 명령을 바꾼다)."""
    import repos
    text = _git(repo.path, "show", f"refs/heads/{repo.base}:{repo.manifest or repos.DEFAULT_MANIFEST}", ok=(0, 128))
    m = repos.validate_manifest(text, base=repo.base)[0] if text else None
    return list(m["shared"]["cmd"]) if m and "shared" in m else []


def _holds(top, ref, other):
    """`ref` 가 `other` 의 커밋을 다 담았나. 둘 중 하나라도 없으면 거짓."""
    have = _refs(top, ref, other)
    return ref in have and other in have and not _git(top, "rev-list", "-n1", f"{have[ref]}..{have[other]}").strip()


def _join(repo, cmd, sha, there, here, sec):
    """합치는 명령을 부른다 → 못 합친 까닭. `sec` 이 지나면 답만 먼저 하고 명령은 그대로 둔다 — 커밋하다 끊기면 잠금이 남는다. 다리와 부탁의 유닛이
    다시 뜰 때 함께 죽지 않게 제 scope 에서 돈다."""
    import claude_run
    if claude_run.systemd_user_ok():
        cmd = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--description=watchdog-join", "--", *cmd]
    with tempfile.TemporaryFile() as err:
        try:
            p = subprocess.Popen([*cmd, sha, there, here], cwd=repo.path, env=_local_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=err, start_new_session=True)
        except OSError as e:
            return f"합치는 명령을 못 띄웠다: {e}"
        try:
            rc = p.wait(sec)
        except subprocess.TimeoutExpired:
            threading.Thread(target=p.wait, daemon=True).start()        # 끝난 것을 거둔다
            return "합치는 중이다"
        if not rc:
            return ""
        err.seek(0)
        return _last(err.read().decode("utf-8", "replace"))[:300]


def _merging(key):
    """이 PC 에서 그 저장소의 머지 워커가 도나. 기준 브랜치가 그 도중에 움직이면 워커는 게이트를 다시 돌거나 3-way 로 물러난다 — 견디지만 헛일이다.
    잠금을 잡아 보고 바로 놓는다. 쥐고 있으면 그사이 뜬 워커가 「이미 돈다」로 읽고 나간다."""
    try:
        with open(os.path.join(wdhome.default_root(), f"merge-worker.{key}.lock"), "rb") as f:      # `merge_worker.lock_path`
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        pass
    return False


def join(key, sha):
    """작업자 PC 에서: 받아 둔 관제소의 커밋을 이 PC 의 기준 브랜치에 합친다 → 못 합친 까닭. 아직 선언이 없는 사본이면 앞으로만 감는다."""
    import owner
    repo = _repo(key)
    if not (cmd := shared(repo)):
        return follow_base(repo.path, repo.base, sha)
    return _join(repo, cmd, sha, "hub", owner.pc_name() or "here", JOIN_SEC)


def gathered(key, pc):
    """`pull` 하고, 함께 쓰는 저장소면 그 PC 의 기준 브랜치를 이 PC(관제소)의 것에 합친다. 답은 `pull` 과 같고 `base` 가 못 합친 까닭이다. 졌으면 그 PC 가
    다시 커밋할 때나 `SWEEP_SEC` 뒤에 또 한다."""
    got = pull(key, pc, wait=1)
    repo = rows().get(key)
    if not repo or not repo.path or not (cmd := shared(repo)):
        return got
    ref, mine = f"refs/pc/{pc}/heads/{repo.base}", "refs/heads/" + repo.base
    was = _refs(repo.path, ref, mine)
    if ref not in was or mine not in was or _holds(repo.path, mine, ref):
        return {**got, "base": ""}
    if _merging(key):
        return {**got, "base": "머지 큐가 끝나면 합친다", "again": True}
    why = _join(repo, cmd, was[ref], pc, "hub", MERGE_SEC)
    _count(repo.path, was[mine], mine, was[ref], pc)
    return {**got, "base": why}


def share(pc, *, sec=ONE_SEC):
    """띄우기 직전에 함께 쓰는 저장소마다 `lead` 를 부른다 → 못 맞춘 까닭, 다 맞췄거나 그런 저장소가 없으면 빈 글. 안 던진다 — 기억이 조금 뒤진 것으로
    발사를 막지 않고, 여기서 난 일로 발사가 지지도 않는다."""
    till, whys = _Till(sec), []
    try:
        for key, repo in rows().items():
            if repo.enabled and os.path.isdir(repo.path) and shared(repo):
                try:
                    why = lead(key, pc, sec=till.left())
                except farside.Trouble as e:
                    why = e.why
                if why:
                    whys.append(f"{key}: {why}")
    except Exception as e:
        whys.append(getattr(e, "why", "") or str(e) or type(e).__name__)
    return ", ".join(whys)


def _stamp(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(t))


def _count(top, was, ref, got, pc):
    """`was` 뒤로 `ref` 에 새로 선 합치기 가운데 `pc` 의 것마다 겹친 것을 한 줄로 적는다. `pc` 에서 받은 `got` 을 합친 것과, `got` 에 이미 들어 있던
    것(그 PC 가 합쳤다)이다. 다리는 PC 마다 따로 돌아, 그사이 다른 다리가 합친 것도 `was..ref` 에 든다. 본문의 줄은 합치는 명령이 적은
    `both: <함께 고친 기억>` 과 `clash: <이긴 PC> <부딪힌 파일>` 이다. `of` 는 합친 두 커밋이다."""
    theirs = set(_git(top, "rev-list", "--merges", f"{was}..{got}").split())
    out = _git(top, "log", "--merges", "--reverse", "--grep=^auto-sync(merge) ", "--format=%H %P%n%ct%n%b%x00", f"{was}..{ref}")
    lines = []
    for one in filter(None, (x.strip() for x in out.split("\0"))):
        shas, at, *body = one.splitlines()
        sha, *of = shas.split()
        if sha not in theirs and got not in of:
            continue
        both = {x[6:] for x in body if x.startswith("both: ")}
        names = {name: who for who, _, name in (x[7:].partition(" ") for x in body if x.startswith("clash: ")) if name}
        if both or names:
            lines.append(json.dumps({"at": _stamp(int(at)), "pc": pc, "of": " ".join(sorted(of)), "both": len(both), "clash": len(both & names.keys()), "names": names},
                                    ensure_ascii=False) + "\n")
    if lines:
        with open(wdhome.own_in_test(wdhome.path(MERGES)), "a", encoding="utf-8", errors="replace") as f:       # 다리가 PC 마다 하나라 함께 적는다
            f.write("".join(lines))


def _merges(days):
    """`MERGES` 의 요 며칠 줄 → `(때, 줄)`. 같은 두 커밋을 두 PC 가 저마다 합쳤으면 한 번만이다."""
    try:
        with open(wdhome.path(MERGES), "rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - MERGES_READ))
            lines = f.read().splitlines()
    except OSError:
        return
    since, seen = datetime.datetime.now().astimezone() - datetime.timedelta(days=days), set()
    for line in lines:
        with contextlib.suppress(ValueError, KeyError, TypeError):
            r = json.loads(line)
            at = datetime.datetime.fromisoformat(r["at"])
            if at >= since and r["of"] not in seen:
                seen.add(r["of"])
                yield at, r


def overlaps(days=7):
    """요 며칠 여러 PC 가 함께 고친 기억 파일 → `{PC: (겹친 수, 그 가운데 부딪힌 수)}`. 적힌 것이 없으면 빈 사전."""
    out = {}
    for _at, r in _merges(days):
        with contextlib.suppress(KeyError, TypeError):
            both, clash = out.get(r["pc"], (0, 0))
            out[r["pc"]] = both + r["both"], clash + r["clash"]
    return out


def last_clash(days=7):
    """요 며칠 마지막으로 부딪힌 기억 파일 → `(때, PC, 경로)`, 없으면 None."""
    got = None
    for at, r in _merges(days):
        with contextlib.suppress(KeyError, TypeError, AttributeError):
            names = [n for n in r["names"] if n.startswith(("memory/", "memory-global/")) or "/memory/" in n]
            if r["clash"] and names and (got is None or at >= got[0]):
                got = at, r["pc"], names[-1]
    return got


def seat(top, branch, sha, base):
    """이 PC 의 `refs/heads/<branch>` 를 새 워크트리에 펼 수 있게 `sha` 에 세운다 → 못 세운 까닭(빈 글이면 이제 그 값이고 아무 데도 안 펴져 있다).
    앞으로만 옮긴다. 다른 커밋이 있거나 어딘가에 펴져 있으면 그대로 두고, 저장소의 기준 브랜치 `base` 는 값이 같아도 안 편다."""
    ref = "refs/heads/" + _names(branch)
    if branch == base:
        return f"{branch} 는 기준 브랜치라 안 옮긴다"
    if at := _out(top).get(branch):
        return f"브랜치 {branch} 가 {at[0]} 에 펴져 있다"
    mine = _under(_refs(top, "refs/heads/"), "refs/heads/")
    if (cur := mine.get(branch, "")) == sha:
        return ""
    if not cur and (x := _clash(branch, mine)):
        return f"이 PC 의 브랜치 {x} 와 이름이 겹친다"
    if cur and _git(top, "rev-list", "-n1", f"{sha}..{cur}").strip():
        return f"이 PC 의 브랜치 {branch} 에 다른 커밋이 있다"
    return "" if _move(top, [(ref, sha, cur)], "gather seat", lambda: branch not in _out(top)) else f"브랜치 {branch} 가 그사이 바뀌었다"


def hand_over(key, branch, was, now):
    """`was` 의 것으로 보이던 이 PC 의 `refs/heads/<branch>` 를 `now` 의 것으로 넘긴다 → 못 넘긴 까닭(빈 글이면 넘겼거나 넘길 것이 없다). `now` 가 빈
    글이면 이 PC 가 임자라 `was` 의 받기가 다시는 안 옮긴다. 안 넘기면 `now` 의 새 커밋이 `refs/heads` 에 안 닿는다(`_show` 의 「따로 있다」).

    사람이 이 PC 에서 옮긴 브랜치는 우리 것이 아니라 그대로 두고 그렇다고 말한다. `now` 의 것을 먼저 받는다 — 안 받고 넘기면 `_show` 가 「저쪽에서 지웠다」로 읽는다."""
    top, ref = _repo(key).path, "refs/heads/" + _names(branch)
    if now:
        try:
            pull(key, now, branch)
        except farside.Trouble as e:
            return f"{now} 의 브랜치 {branch} 를 아직 못 받았다: {e.why}"
    old, new = (f"refs/pc/{farside._named(was)}/", f"refs/pc/{farside._named(now)}/" if now else "")
    refs = _refs(top, ref, old + "shown/" + branch, old + "moving/" + branch, *([new + "shown/" + branch] if now else []))
    left = [(r, "", refs[r]) for r in (old + "shown/" + branch, old + "moving/" + branch) if r in refs]
    cur, there = refs.get(ref), new + "shown/" + branch
    follows = not now or not cur or refs.get(there) == cur
    if not follows and cur == refs.get(old + "shown/" + branch):
        left.append((there, cur, refs.get(there, "")))
        follows = True
    if left and not _move(top, left, "gather hand over"):
        return f"브랜치 {branch} 의 표지가 그사이 바뀌었다"
    return "" if follows else f"이 PC 에서 따로 옮긴 브랜치라 그대로 두었다. {now} 의 새 커밋이 거기에 안 닿는다"


def _base_ref(repo):
    """이 PC 에서 집의 기준 브랜치를 가리키는 ref."""
    return f"refs/pc/{repo.home}/heads/{repo.base}" if repo.home else "refs/heads/" + repo.base


# ── 기준 브랜치 ─────────────────────────────────────────────────────────────

_BUSY = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG", "rebase-merge", "rebase-apply", "index.lock")


def follow_base(top, base, sha, back=""):
    """`top` 의 기준 브랜치를 `sha` 까지 앞으로만 옮긴다 → 못 옮긴 까닭(빈 글이면 이제 같다). 커밋은 이미 이 저장소에 있어야 한다.

    `back` 을 주면 지금 끝이 바로 그것일 때만 되감는다 — 집이던 PC 의 것을 새 집에 맞출 때이고, 그 끝은 관제소 PC 가 이미 남겨 두었다."""
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise Failed("커밋의 이름이 아니다", "refused")
    ref = "refs/heads/" + _names(base)
    try:
        _git(top, "cat-file", "-e", sha + "^{commit}")
    except _Lost:
        return f"{sha[:10]} 를 아직 못 받았다"
    cur = _refs(top, ref).get(ref, "")
    if cur == sha:
        return ""
    if cur:
        ahead, behind = map(int, _git(top, "rev-list", "--left-right", "--count", f"{cur}...{sha}").split())
        if ahead and back and cur != back:
            return f"{base} 가 그사이 움직여 되감지 않았다"
        if ahead and not back:
            return f"{base} 에 집에 없는 커밋이 {ahead}개 있어 그대로 두었다" + (" (갈라졌다)" if behind else "")
    where = _out(top).get(base, [])
    if not where:
        return "" if _move(top, [(ref, sha, cur)], "gather base", lambda: base not in _out(top)) else f"{base} 가 그사이 바뀌었다"
    if len(where) > 1:
        return f"{base} 가 워크트리 {len(where)}곳에 펴져 있어 그대로 두었다"
    return _forward(where[0], base, ref, sha, back)


def _forward(at, base, ref, sha, back=""):
    """그 워크트리에서 앞으로 당긴다(`back` 이면 되감는다). 손댄 것이 있으면 안 한다."""
    if not os.path.isdir(at):
        return f"{base} 가 펴진 워크트리가 없어졌다: {at}"
    where = _git(at, "rev-parse", "--absolute-git-dir").rstrip("\n")
    if any(os.path.lexists(os.path.join(where, x)) for x in _BUSY):
        return f"{at} 에서 하던 git 작업이 있어 {base} 를 그대로 두었다"
    if _git(at, "status", "--porcelain", "--untracked-files=no"):
        return f"{at} 에 커밋 안 한 것이 있어 {base} 를 그대로 두었다"
    if _git(at, "symbolic-ref", "-q", "HEAD", ok=(0, 1)).strip() != ref:
        return f"{at} 의 브랜치가 그사이 바뀌었다"
    try:
        if back:                            # `--keep` 은 추적 안 하는 파일을 덮어야 하면 지고 아무것도 안 바꾸지만, 무시되는 파일은 말없이 덮는다
            new = _git(at, "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", back, sha, "--").split("\0")
            if way := next((x for x in new if x and os.path.lexists(p := os.path.join(at, x)) and (os.path.islink(p) or not os.path.isdir(p))), ""):
                return f"{at} 에 추적 안 하는 파일({way})이 있어 {base} 를 그대로 두었다"
            _git(at, "reset", "-q", "--keep", sha, sec=MERGE_SEC)
            if (was := _git(at, "rev-parse", "ORIG_HEAD").strip()) != back:
                _git(at, "reset", "-q", "--keep", was, sec=MERGE_SEC)       # 본 뒤에 누가 커밋했다
                return f"{base} 가 그사이 움직여 되감지 않았다"
        else:
            _git(at, "merge", "-q", "--ff-only", "--no-autostash", "--no-verify-signatures", sha, sec=MERGE_SEC)
    except _Lost as e:
        return f"{at} 에서 {base} 를 못 당겼다: {e.why}"
    return "" if _refs(at, ref).get(ref) == sha else f"{base} 가 그사이 바뀌었다"


# ── 따라가기 ────────────────────────────────────────────────────────────────

class _State:
    """저장소 하나의 받기나 보내기. `done` 은 마지막으로 됐을 때의 지문이고, `sweep` 이 지나면 바뀐 것이 없어도 한 번 더 한다."""

    def __init__(self):
        self.done, self.due, self.sweep, self.pause = None, 0.0, 0.0, 0
        self.job = None                 # 도는 중인 `(스레드, 답, 지문)`

    def ripe(self, now, mark):
        return not self.job and now >= self.due and (mark != self.done or now >= self.sweep)

    def start(self, name, mark, work):
        got = []

        def run():
            try:
                got.append(work())
            except Exception as e:          # noqa: BLE001 — 까닭은 상태에 선다
                got.append(e)
        self.job = threading.Thread(target=run, name=name, daemon=True), got, mark
        self.job[0].start()

    def over(self):
        return self.job and not self.job[0].is_alive()

    def took(self, now):
        """끝난 것을 거둔다 → `(답이나 예외, 까닭)`. 까닭이 빈 글이면 됐거나 다른 프로세스가 하는 중이다."""
        (_thread, got, mark), self.job = self.job, None
        res = got[0] if got else RuntimeError("답 없이 끝났다")
        if not isinstance(res, Exception):
            self.done, self.sweep, self.pause, self.due = mark, now + SWEEP_SEC, 0, 0.0
            return res, ""
        code = getattr(res, "code", "")
        if code == "busy":                                  # 진 것이 아니다
            self.due = now + AGAIN_MIN_SEC
            return res, ""
        self.pause = AGAIN_MAX_SEC if code == "refused" else min(AGAIN_MAX_SEC, self.pause * 2 or AGAIN_MIN_SEC)
        self.due = now + self.pause
        return res, " ".join(str(res).split())[:300] or type(res).__name__


class Follow:
    """다리 하나의 따라가기. 다리의 고리가 `turn` 을 부르고, 받기는 저장소마다 스레드가 한다. 상태(`row`)는 고리만 고치고 바뀔 때마다 `tell()` 을 부른다.

    `row` 는 `{저장소: {"at": 마지막으로 다 받은 때, "busy": 받는 중인가, "why": 못 받은 까닭, "kept": {브랜치: 안 옮긴 까닭}, "base": 까닭,
    "gone": 없어져 남겨 둔 것(`pull` 의 답과 같다), "send": 기준 브랜치를 미리 보내는 중이거나 못 보낸 까닭}}`.

    미리 보내기도 여기서 한다. 집의 기준 브랜치를 든 파일의 시각만 보고, 바뀌었을 때와 `SWEEP_SEC` 마다 저장소마다 스레드 하나가 보낸다."""

    def __init__(self, pc, tell):
        self.pc, self.tell = pc, tell
        self.row, self.all, self.want, self.sends = {}, {}, {}, {}
        self.repos, self.common = {}, {}
        self.mark, self.look, self.live = None, 0.0, False

    def turn(self, now, up):
        """`up` 은 창구가 닿나. → 다음에 볼 때."""
        for key, s in self.all.items():
            if s.over():
                self._took(key, s, now)
        for key, s in self.sends.items():
            if s.over():
                why = s.took(now)[1]
                if key in self.want:
                    self._say(key, send=why)
        every = [*self.all.values(), *self.sends.values()]
        if not up:
            self.live = False
            return now + LOOK_SEC if any(s.job for s in every) else float("inf")
        if not self.live:
            self.live, self.look = True, 0.0
            for s in every:
                s.due, s.pause = 0.0, 0
            for s in self.sends.values():
                s.sweep = 0.0                               # 끊긴 사이 그 PC 의 저장소가 새것이 됐을 수 있다
        looked = now >= self.look
        if looked:
            self.look = now + LOOK_SEC
            self._read()
        busy = sum(1 for s in self.all.values() if s.job)
        for key, tips in self.want.items():
            s = self.all.setdefault(key, _State())
            if busy < AT_ONCE and s.ripe(now, tips):
                busy += 1
                s.start(f"gather-{key}", tips, lambda key=key: gathered(key, self.pc))
                self._say(key, busy=True)
        sending = sum(1 for s in self.sends.values() if s.job)
        for key in self.want if looked else ():
            if sending or not (mark := self._base_mark(key)):       # 하나씩 — 창구의 git 자리를 받기와 나눈다
                continue
            s = self.sends.setdefault(key, _State())
            if s.ripe(now, mark):
                sending += 1
                s.start(f"send-{key}", mark, lambda key=key, ref=mark[0]: push(key, self.pc, [ref], sec=FETCH_SEC))
                self._say(key, send=SENDING)
        return min(self.look, now + 0.2) if busy or sending else self.look

    def _base_mark(self, key):
        """집의 기준 브랜치의 지문 — 그 ref 를 든 파일들의 시각이다. git 도 DB 도 안 부른다. 보낼 것이 없으면(그 PC 가 집이다) None."""
        repo = self.repos.get(key)
        if not repo or not repo.enabled or repo.home == self.pc or not repo.path:
            return None
        ref = _base_ref(repo)
        try:
            common = self.common.get(repo.path) or self.common.setdefault(repo.path, _common(repo.path))
        except Failed:
            return None
        out = [ref]
        for name in (ref, "packed-refs"):
            try:
                st = os.stat(os.path.join(common, name))
                out.append((st.st_mtime_ns, st.st_size, st.st_ino))
            except OSError:
                out.append(None)
        return tuple(out) if any(out[1:]) else None

    def _read(self):
        import mirror
        try:
            st = os.stat(os.path.join(mirror.root(), self.pc, mirror.TREES))
        except OSError:
            return
        if (mark := (st.st_mtime_ns, st.st_size, st.st_ino)) == self.mark:
            return
        got = _trees(self.pc)
        if got is None:
            return
        self.want = {k: v["tips"] for k, v in got["repos"].items() if _KEY.fullmatch(k) and isinstance(v, dict) and isinstance(v.get("tips"), str)}
        with contextlib.suppress(Failed):                   # 못 읽었으면 앞서 읽은 것을 쓰고, 다음에 다시 읽게 지문을 안 적는다
            self.repos = rows()
            self.mark = mark
        for states in (self.all, self.sends):
            for key in [k for k in states if k not in self.want and not states[k].job]:
                del states[key]
        lost = got.get("lost") if isinstance(got.get("lost"), dict) else {}
        for key in [k for k in {*self.row, *lost} if k not in self.want]:
            if key in lost and _KEY.fullmatch(key):
                self._say(key, busy=False, why=f"그 PC 가 저장소를 못 읽었다: {str(lost[key])[:200]}")
            elif key not in self.all:
                self._say(key, drop=True)

    def _took(self, key, s, now):
        res, why = s.took(now)
        if not isinstance(res, dict):
            return self._say(key, busy=False, **({"why": why} if why else {}))
        if res["again"]:
            s.sweep = now + AGAIN_MIN_SEC
        self._say(key, busy=False, why=res["stuck"], at=time.strftime("%Y-%m-%dT%H:%M:%S%z"), kept=res["kept"], base=res["base"], gone=res["gone"])

    def _say(self, key, drop=False, **cells):
        if drop:
            self.row = {k: v for k, v in self.row.items() if k != key}
        else:
            old = self.row.get(key) or {"at": "", "busy": False, "why": "", "kept": {}, "base": "", "gone": {}, "send": ""}
            new = {**old, **cells}
            if new == self.row.get(key):
                return
            for k in ("why", "send"):
                if new[k] and new[k] not in (old[k], SENDING):
                    print(f"[다리 {self.pc}] 모음 {key}: {new[k]}", flush=True)
            self.row = {**self.row, key: new}
        self.tell()
