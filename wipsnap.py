"""wipsnap — 커밋 안 한 변경을 워크트리마다 커밋 하나로 떠 `refs/wip/<PC>/<워크트리 id>` 에 둔다(이슈 #20676).

커밋 안 한 것은 git 만으로는 어디에도 안 남는다. 떠 둔 ref 는 저장소를 옮길 때 함께 간다(`consolecopy`).
설계는 `specs/2026-12-23-console-pc-20672-design.md` 6절 「떠 두기」다.

**세션의 것은 읽기만 한다.** 인덱스를 임시 자리에 복사해 `GIT_INDEX_FILE` 로 쓰고, 저장소에 새로 쓰는 것은 객체와
`refs/wip/*` 뿐이다. 파일은 `git add` 대신 `update-index --stdin` 으로 담는다. `add` 는 그새 사라진 파일 하나에
전체가 지고, 이름을 패턴으로 읽는다.

담는 것은 추적 파일의 변경, 무시되지 않은 새 파일, 무시되지만 다시 못 만드는 파일(`wtloss.measure`)이다. 무시 파일
가운데 비밀값 이름은 git 객체에 넣지 않고 이름만 적는다. 메인 체크아웃의 무시 파일은 인계문과 작업 장부만 담는다.
담지 않은 것은 행의 `skipped` 에 `{"path", "size", "why"}` 로 남는다.

작업자 PC 의 `feeder` 는 2분마다 산 워크트리만 뜬다(`only`). 그때는 무시 파일을 새로 훑지 않고 앞서 뜬 것에 담긴 것을 그대로
옮긴다(`ignored=False`). 그 프로세스가 끝날 때는 `halt` 로 git 자식을 끊는다.

사용: `python3 wipsnap.py <저장소> --pc <이름> [--dry]`
"""
import argparse
import concurrent.futures
import contextlib
import datetime
import fcntl
import fnmatch
import glob
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

import worktree_archive
from workledger import SDD_GLOB

REF_NS = "refs/wip"
MAIN_ID = "_main"
HANDOFF = "HANDOFF.md"
# 폴더 이름에도 건다. 넓게 잡는다 — 잘못 빼면 이름이 남고, 잘못 담으면 git 객체에서 못 지운다.
SECRET_NAMES = (".env*", "*.pem", "*.key", "*credential*", "id_*", "*token*",
                "*.p12", "*.pfx", "*.jks", ".netrc", "*secret*", "*passw*", "*cookie*")
# 무시되지 않은 새 파일에는 비밀값이 거의 확실한 이름만 건다. 위 목록을 그대로 걸면 `conntoken.py` 같은 새 소스까지 사본에서 빠진다.
SURE_SECRETS = (".env*", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", ".netrc", "id_rsa*", "id_ed25519*", "*credential*")
NEW_MAX = 50 << 20                   # 무시되지 않은 새 파일 하나
IGNORED_MAX = 5 << 20                # 무시 파일 하나
IGNORED_TOTAL = 50 << 20             # 워크트리 하나의 무시 파일 합
SKIPPED_IN_MESSAGE = 200             # 커밋 메시지에 적는 수 — 행에는 다 싣는다
LOST_KEEP_S = 14 * 86400             # 워크트리가 없어진 뒤에도 마지막으로 뜬 때부터 이만큼은 둔다
GIT_TIMEOUT_S = 120
MEASURE_S = 240                      # 부하 100 인 타워에서 60초로는 큰 워크트리 둘을 못 떴다(실측)
KILL_GRACE_S = 5
AT_ONCE = 6                          # 나란히 뜨는 워크트리 — 하나씩이면 148개가 부하 높은 때 15분 걸렸다(실측)
TRIES = 3                            # 뜨는 사이 파일이 사라지거나 HEAD 가 움직이면 처음부터 다시
ZERO = "0" * 40
TEMP = "wipsnap."                    # 임시 폴더의 앞이름

# 부르는 쪽이 훅 안이면 이 값들이 엉뚱한 저장소를 가리킨다.
_DROP_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_QUARANTINE_PATH",
             "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT")
# `update-ref` 와 `update-index` 도 훅을 부른다(reference-transaction, post-index-change).
_CONF = ("core.hooksPath=/dev/null", "commit.gpgSign=false", "core.safecrlf=false", "core.fsmonitor=false",
         "core.splitIndex=false", "i18n.commitEncoding=UTF-8", "gc.auto=0")
_WHO = {f"GIT_{role}_{part}": val for role in ("AUTHOR", "COMMITTER")
        for part, val in (("NAME", "watchdog-wip"), ("EMAIL", "wip@watchdog"))}
_live = set()                        # 지금 도는 git 의 `Popen` — 저마다 제 프로세스 묶음이다
_live_lock = threading.Lock()
_halted = threading.Event()


class WipError(Exception):
    """못 떴다 — 까닭 한 줄."""


class _Slow(WipError):
    """시한을 넘겼다 — 다시 떠도 같다."""


class _Moved(WipError):
    """뜨는 사이 워크트리가 움직였다 — 다시 뜨면 된다."""


def _spawn(argv, **kw):
    with _live_lock:
        if _halted.is_set():
            raise WipError("멈췄다")
        p = subprocess.Popen(argv, start_new_session=True, **kw)
        _live.add(p)
    return p


def _signal(p, sig):
    """묶음 전부에 — git 이 먼저 끝났어도 clean 필터 같은 손자가 관을 쥔 채 남는다."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(p.pid, sig)


def halt(grace=KILL_GRACE_S):
    """이 프로세스의 떠 두기를 끊는다 — 도는 git 을 끝내고 새로 안 띄운다. TERM 이 먼저라 git 이 자기 잠금 파일을 지운다."""
    with _live_lock:
        _halted.set()
        live = list(_live)
    for p in live:
        _signal(p, signal.SIGTERM)
    end = time.monotonic() + grace
    while any(p in _live for p in live) and time.monotonic() < end:       # 관이 다 닫혀야 빠진다
        time.sleep(0.02)
    for p in live:
        _signal(p, signal.SIGKILL)


class _Tracked:
    """`wtloss` 의 git 도 `halt` 가 끊게 — 그 모듈이 `subprocess` 에서 쓰는 이름만 있다."""
    TimeoutExpired, SubprocessError = subprocess.TimeoutExpired, subprocess.SubprocessError

    @staticmethod
    def run(argv, capture_output=True, timeout=None):
        p = _spawn(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            out, err = p.communicate(timeout=timeout)
        except BaseException:
            _signal(p, signal.SIGKILL)          # 읽기만 하는 git 이라 남길 잠금이 없다 — `subprocess.run` 처럼 곧바로 끊는다
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.communicate(timeout=KILL_GRACE_S)
            raise
        finally:
            _live.discard(p)
        return subprocess.CompletedProcess(argv, p.returncode, out, err)


def _env(**more):
    env = {k: v for k, v in os.environ.items() if k not in _DROP_ENV}
    env.update(_WHO, GIT_OPTIONAL_LOCKS="0", GIT_LITERAL_PATHSPECS="1", GIT_TERMINAL_PROMPT="0", LC_ALL="C.UTF-8")
    env.update(more)
    return env


def _git(cwd, *args, env=None, data=None, ok=(0,)):
    """(종료코드, 표준 출력 글). 이름은 surrogateescape 로 읽어 UTF-8 이 아닌 파일 이름도 그대로 되돌려 준다."""
    argv = ["git", "-C", cwd, *(x for c in _CONF for x in ("-c", c)), *args]
    try:
        p = _spawn(argv, env=env or _env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        raise WipError(f"git 을 못 돌렸다({e})") from None
    try:
        out, err = p.communicate(None if data is None else os.fsencode(data), timeout=GIT_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        # TERM 이 먼저다 — git 은 TERM 을 받으면 자기 잠금 파일을 지운다.
        for sig in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, sig)
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.communicate(timeout=KILL_GRACE_S)
                break
        raise _Slow(f"git {args[0]} 이 {GIT_TIMEOUT_S}초 안에 안 끝났다") from None
    finally:
        _live.discard(p)
    if p.returncode not in ok:
        lines = err.decode("utf-8", "replace").strip().splitlines()
        raise WipError(f"git {args[0]} 실패: {lines[-1][:160] if lines else p.returncode}")
    return p.returncode, os.fsdecode(out)


def _nul(paths):
    return "".join(p + "\0" for p in paths)


def _need_pc(repo, pc):
    if not pc or "/" in pc or _git(repo, "check-ref-format", f"{REF_NS}/{pc}/x", ok=(0, 1))[0]:
        raise WipError(f"ref 이름으로 못 쓰는 PC 이름이다: {pc!r}")


def _worktrees(repo, sure=False):
    """(공용 git 폴더, [{id, path, own, locked}]). 메인이 먼저다. bare 저장소면 메인이 없다. 못 읽은 워크트리는 빠지고, `sure` 면
    빠뜨리는 대신 `WipError` 다."""
    common = os.path.realpath(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")[1].rstrip("\n"))
    first = _git(repo, "worktree", "list", "--porcelain", "-z")[1].split("\0\0")[0].split("\0")
    out = []
    if "bare" not in first:
        out.append({"id": MAIN_ID, "path": first[0][len("worktree "):], "own": common, "locked": False})
    top = os.path.join(common, "worktrees")
    try:
        names = sorted(n for n in os.listdir(top) if not n.startswith("."))
    except FileNotFoundError:
        names = []
    except OSError as e:
        if sure:
            raise WipError(f"워크트리 목록을 못 읽었다({e.strerror})") from None
        names = []
    for own in (os.path.join(top, n) for n in names):
        try:
            with open(os.path.join(own, "gitdir"), encoding="utf-8", errors="surrogateescape") as f:
                link = f.read().rstrip("\n")
            if sure and not link:                        # `worktree add` 가 적는 중이다
                raise OSError(0, "비었다")
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as e:
            if sure:
                raise WipError(f"워크트리 {os.path.basename(own)} 의 자리를 못 읽었다({e.strerror})") from None
            continue
        # 상대 경로로 적는 설정(worktree.useRelativePaths)이면 관리 폴더에서 센다.
        path = os.path.dirname(os.path.normpath(os.path.join(own, link)))
        out.append({"id": os.path.basename(own), "path": path, "own": own,
                    "locked": os.path.lexists(os.path.join(own, "locked"))})
    return common, out


def _refs(repo, pc):
    """{워크트리 id: {ref, sha, tree, parent, at, meta}} — `meta` 는 메시지의 JSON 이고 못 읽으면 빈 사전."""
    top = f"{REF_NS}/{pc}/"
    fmt = "%00".join(("%(refname)", "%(objectname)", "%(tree)", "%(parent)", "%(committerdate:unix)",
                      "%(contents:body)")) + "%01"
    out = {}
    for rec in _git(repo, "for-each-ref", f"--format={fmt}", top)[1].split("\x01\n"):
        f = rec.split("\0")
        if len(f) != 6:
            continue
        try:
            meta = json.loads(f[5])
        except ValueError:
            meta = {}
        out[f[0][len(top):]] = {"ref": f[0], "sha": f[1], "tree": f[2], "parent": f[3], "at": int(f[4] or 0),
                                "meta": meta if isinstance(meta, dict) else {}}
    return out


def locate(path):
    """`path` 가 든 워크트리의 `(공용 git 폴더, 워크트리 뿌리)` 실경로. 워크트리 안이 아니면 None."""
    if not os.path.isabs(path) or not os.path.isdir(path):
        return None
    try:                    # 하나씩 묻는다 — 경로에 줄바꿈이 들 수 있다
        common, top = [_git(path, "rev-parse", "--path-format=absolute", flag)[1].rstrip("\n")
                       for flag in ("--git-common-dir", "--show-toplevel")]
    except _Slow:
        raise
    except WipError:
        return None
    return os.path.realpath(common), os.path.realpath(top)


def worktree_paths(repo):
    """폴더가 있는 워크트리의 경로들, 메인이 먼저다. 저장소를 못 읽으면 `WipError`."""
    repo = os.path.abspath(os.path.expanduser(repo))
    return [w["path"] for w in _worktrees(repo)[1] if os.path.isdir(w["path"])]


def _head(path):
    """(HEAD 커밋, 그 트리, 브랜치 이름이나 None)."""
    try:
        out = _git(path, "rev-parse", "HEAD^{commit}", "HEAD^{tree}", "--symbolic-full-name", "HEAD")[1]
    except WipError:
        raise WipError("HEAD 커밋을 못 읽었다") from None
    sha, tree, name = out.splitlines()[:3]
    return sha, tree, name[len("refs/heads/"):] if name.startswith("refs/heads/") else None


def _secret(rel, names=SECRET_NAMES):
    return any(fnmatch.fnmatchcase(part.lower(), pat) for part in rel.split("/") for pat in names)


class _Pick:
    """담을 이름과 뺄 이름을 가른다. `add` 는 지금 파일로, `gone` 은 인덱스에서 지울 것."""

    def __init__(self, root):
        self.root, self.real = root, os.path.realpath(root)
        self.add, self.gone, self.unhide, self.skipped = {}, {}, [], []
        self._plain, self._repo = {"": True}, {"": ""}

    def skip(self, rel, size, why):
        self.skipped.append({"path": rel, "size": size, "why": why})

    def _reached(self, rel):
        """윗폴더가 심볼릭 링크가 아닌가 — 링크 너머의 이름을 주면 git 이 전체를 거절한다."""
        at = os.path.dirname(rel)
        if at not in self._plain:
            self._plain[at] = os.path.realpath(os.path.join(self.root, at)) == os.path.join(self.real, at)
        return self._plain[at]

    def inner_repo(self, rel):
        """이 이름을 품은 안쪽 저장소의 폴더. 없으면 빈 글."""
        at = os.path.dirname(rel)
        if at not in self._repo:
            self._repo[at] = self.inner_repo(at) or (
                at if os.path.lexists(os.path.join(self.root, at, ".git")) else "")
        return self._repo[at]

    def stat(self, rel):
        if not self._reached(rel):
            return None
        try:
            return os.lstat(os.path.join(self.root, rel))
        except (FileNotFoundError, NotADirectoryError):
            return None

    def take(self, rel, st, cap=None):
        """담을 수 있으면 담는다. 못 담는 추적 파일은 인덱스에 든 판이 남는다."""
        if stat.S_ISREG(st.st_mode):
            if cap is not None and st.st_size > cap:
                return self.skip(rel, st.st_size, f"{cap >> 20}MB 넘음")
            if not os.access(os.path.join(self.root, rel), os.R_OK):
                return self.skip(rel, st.st_size, "읽을 수 없음")
        elif not (stat.S_ISLNK(st.st_mode) or stat.S_ISDIR(st.st_mode)):
            return self.skip(rel, 0, "보통 파일이 아님")
        self.add[rel] = None

    def ignored(self, rels):
        """무시 파일. 작은 것부터 담아야 한도 안에 많이 들어간다."""
        rows, inner = [], set()
        for rel in rels:
            repo = self.inner_repo(rel)
            if repo:
                inner.add(repo)
                continue
            st = None if rel in self.add else self.stat(rel)
            if st and not stat.S_ISDIR(st.st_mode):
                rows.append((st.st_size, rel, st))
        for repo in sorted(inner):
            self.skip(repo + "/", 0, "안쪽 저장소")
        total = 0
        for size, rel, st in sorted(rows, key=lambda r: r[:2]):
            if _secret(rel):
                self.skip(rel, size, "비밀값 이름")
            elif size <= IGNORED_MAX and total + size > IGNORED_TOTAL:
                self.skip(rel, size, f"합 {IGNORED_TOTAL >> 20}MB 넘음")
            else:
                self.take(rel, st, IGNORED_MAX)
                total += size if rel in self.add else 0


def _pick(wt, env, ignored, inside):
    """워크트리에서 담을 것. `ignored` 는 `wtloss` 가 고른 무시 파일, `inside` 는 우리 워크트리들의 실경로."""
    root = wt["path"]
    pick = _Pick(root)
    out = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames",
               "--ignore-submodules=dirty", env=env)[1]
    for row in out.split("\0"):
        xy, rel = row[:2], row[3:]
        if not rel:
            continue
        if rel.endswith("/"):            # `--untracked-files=all` 에서 폴더로 나오는 것은 안쪽 저장소뿐이다
            if os.path.realpath(os.path.join(root, rel)) not in inside:
                pick.skip(rel, 0, "안쪽 저장소")
            continue
        st = pick.stat(rel)
        if st is None:
            pick.gone[rel] = None
        elif xy in ("??", " A") and _secret(rel, SURE_SECRETS):
            pick.skip(rel, st.st_size, "비밀값 이름")
        else:
            pick.take(rel, st, NEW_MAX if xy in ("??", " A") else None)
    # 고쳐도 status 가 말하지 않는 추적 파일(assume-unchanged, skip-worktree). 비밀값을 넣고 숨겨 두는 자리로도 쓰인다.
    for row in _git(root, "ls-files", "-v", "-z", env=env)[1].split("\0"):
        rel = row[2:]
        st = pick.stat(rel) if rel and (row[0].islower() or row[0] == "S") else None
        if st is None:
            continue
        if _secret(rel):
            pick.skip(rel, st.st_size, "비밀값 이름")
            continue
        pick.take(rel, st)
        if rel in pick.add:
            pick.unhide.append(rel)
    for rel in [HANDOFF, *sorted(glob.glob(os.path.join(*SDD_GLOB), root_dir=root))]:
        st = pick.stat(rel)
        if st and not stat.S_ISDIR(st.st_mode):
            pick.take(rel, st)
    pick.ignored(ignored)
    return pick


def _carried(root, env, old, pick):
    """앞서 뜬 것에 담긴 무시 파일 → `update-index --index-info` 의 줄. 무시 파일은 새로 훑지 않고 내용도 그때 것이다.
    그새 지워졌거나, 추적하게 됐거나, 그 자리의 꼴(파일·폴더)이 바뀐 것은 뺀다. 그때 뺀 이름도 `pick.skipped` 에 옮긴다."""
    out = _git(root, "diff-tree", "-r", "-z", "--no-renames", "--diff-filter=A", old["parent"], old["sha"],
               env=env)[1].split("\0")
    added = {rel: (head.split()[1], head.split()[3]) for head, rel in zip(out[::2], out[1::2])}
    skipped = {s["path"]: s for s in old["meta"].get("skipped") or () if s.get("path")}
    # 윗폴더가 링크가 됐거나 안쪽 저장소에 든 이름은 `check-ignore` 가 전체를 거절한다.
    names = [p for p in {*added, *skipped} if pick._reached(p.rstrip("/")) and not pick.inner_repo(p.rstrip("/"))]
    if not names:
        return []
    # `check-ignore` 는 글자 그대로 읽기 설정을 거절한다. `./` 를 붙여 `:` 로 시작하는 이름이 패턴이 되지 않게 한다.
    out = _git(root, "check-ignore", "--no-index", "-z", "--stdin", env=dict(env, GIT_LITERAL_PATHSPECS="0"),
               data=_nul("./" + p for p in names), ok=(0, 1))[1]
    ignored = {p[2:] for p in out.split("\0") if p}
    have = {p for p in _git(root, "ls-files", "-z", env=env)[1].split("\0") if p} | set(pick.add)
    have -= set(pick.gone)

    def above(rel):
        parts = rel.split("/")
        return ["/".join(parts[:i]) for i in range(1, len(parts))]
    folders = {d for p in have for d in above(p)}
    rows = []
    for rel, (mode, sha) in added.items():
        if rel not in ignored or rel in have or rel in folders or any(d in have for d in above(rel)):
            continue
        st = pick.stat(rel)
        if st and not stat.S_ISDIR(st.st_mode) and not _secret(rel) and not pick.inner_repo(rel):
            rows.append(f"{mode} {sha}\t{rel}")
    said = {s["path"] for s in pick.skipped}
    for rel, row in skipped.items():
        if rel in ignored and rel not in said and pick.stat(rel.rstrip("/")):
            pick.skipped.append(row)
    return rows


def _write_tree(root, env, pick, carried=()):
    try:
        if pick.gone:
            _git(root, "update-index", "--force-remove", "-z", "--stdin", env=env, data=_nul(pick.gone))
        for flag in ("--no-assume-unchanged", "--no-skip-worktree") if pick.unhide else ():
            _git(root, "update-index", flag, "-z", "--stdin", env=env, data=_nul(pick.unhide))
        if pick.add:
            _git(root, "update-index", "--add", "--remove", "--replace", "-z", "--stdin", env=env, data=_nul(pick.add))
        if carried:
            _git(root, "update-index", "-z", "--index-info", env=env, data=_nul(carried))
        return _git(root, "write-tree", env=env)[1].strip()
    except _Slow:
        raise
    except WipError as e:
        raise _Moved(str(e)) from None


def _copy_index(own, to):
    """시각까지 옮긴다 — git 은 인덱스보다 오래된 파일은 stat 만 보고 안 바뀌었다고 여겨, 복사한 시각이 찍히면 같은 초에
    같은 크기로 고친 파일을 놓친다."""
    with contextlib.suppress(FileNotFoundError):
        os.unlink(to)
    with contextlib.suppress(FileNotFoundError):         # 아직 인덱스가 없는 워크트리는 빈 인덱스로 뜬다
        shutil.copy2(os.path.join(own, "index"), to)


def _snap(wt, row, old, ctx, tmp, dry):
    root, own = wt["path"], wt["own"]
    if os.path.realpath(_git(root, "rev-parse", "--absolute-git-dir")[1].rstrip("\n")) != os.path.realpath(own):
        raise WipError("폴더의 .git 이 이 워크트리를 가리키지 않는다")
    more = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
    if dry:
        more.update(GIT_OBJECT_DIRECTORY=os.path.join(tmp, "objects"),
                    GIT_ALTERNATE_OBJECT_DIRECTORIES=os.path.join(ctx["common"], "objects"))
    env = _env(**more)
    head, head_tree, branch = _head(root)
    row.update(branch=branch, head=head)
    _copy_index(own, more["GIT_INDEX_FILE"])
    loss = ctx["wtloss"]
    ignored = [] if wt["id"] == MAIN_ID or not ctx["ignored"] else loss.measure(
        root, branch=branch, sha=head, base=ctx["base"], deadline=time.monotonic() + MEASURE_S).ignored
    pick = _pick(wt, env, ignored, ctx["inside"])
    keep = old and not ctx["ignored"] and wt["id"] != MAIN_ID
    tree = _write_tree(root, env, pick, _carried(root, env, old, pick) if keep else ())
    if _head(root)[::2] != (head, branch):
        raise _Moved("뜨는 사이 HEAD 가 움직였다")
    row["skipped"] = pick.skipped
    op = next((name for f, name in loss.OPS if os.path.lexists(os.path.join(own, f))), "")
    if tree == head_tree and branch and not op:
        if old and not dry:
            _git(root, "update-ref", "-d", row["ref"], old["sha"])
        return
    if tree != head_tree:
        row["changed"] = _git(root, "diff-tree", "-r", "-z", "--name-only", "--no-renames", head, tree,
                              env=env)[1].count("\0")
    meta = {"path": root, "branch": branch, "head": head, "op": op}
    if old and (old["tree"], old["parent"]) == (tree, head) and all(old["meta"].get(k) == v for k, v in meta.items()):
        row["commit"] = old["sha"]
        return
    meta["at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    meta["skipped"] = pick.skipped[:SKIPPED_IN_MESSAGE]
    rest = pick.skipped[SKIPPED_IN_MESSAGE:]
    if rest:
        meta["skipped"].append({"path": "", "size": sum(s["size"] for s in rest), "why": f"그 밖 {len(rest)}개"})
    sha = _git(root, "commit-tree", "--no-gpg-sign", "-p", head, "-F", "-", tree, env=env,
               data=f"wip: {wt['id']}\n\n{json.dumps(meta)}\n")[1].strip()
    if not dry:
        _git(root, "update-ref", row["ref"], sha, old["sha"] if old else ZERO)
    row["commit"] = sha


@contextlib.contextmanager
def _temp():
    """임시 폴더. 임자가 사는 동안 `lock` 을 `flock` 으로 쥔다 — pid 와 달리 되쓰이지 않고 다른 pid 이름공간에서도 맞다. 잠근 뒤에 그
    이름을 달아, `lock` 이 있는데 안 잠긴 폴더는 임자가 죽은 것뿐이다. git 자식은 그 파일을 안 물려받는다."""
    fd = -1
    try:
        with tempfile.TemporaryDirectory(prefix=TEMP) as tmp:
            path = os.path.join(tmp, "lock")
            fd = os.open(path + ".new", os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
            with contextlib.suppress(OSError):           # 못 잠그는 파일시스템이면 표식 없이 둔다
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                os.rename(path + ".new", path)
            yield tmp
    finally:                                             # 폴더를 다 치운 뒤에 놓는다
        if fd >= 0:
            os.close(fd)


def sweep_temp():
    """죽은 떠 두기가 남긴 임시 폴더를 치우고 그 수를 돌려준다. 임자가 죽은 것이 확실한 것만 — `lock` 이 없는 것은 둔다."""
    n, top = 0, tempfile.gettempdir()
    try:
        names = [x for x in os.listdir(top) if re.fullmatch(re.escape(TEMP) + r"[a-z0-9_]{8}", x)]
    except OSError:
        return 0
    for name in names:
        d = os.path.join(top, name)
        try:
            st = os.lstat(d)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
                continue
            fd = os.open(os.path.join(d, "lock"), os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError:
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            shutil.rmtree(d, ignore_errors=True)
            n += not os.path.lexists(d)
        except OSError:                                  # 도는 것이다
            pass
        finally:
            os.close(fd)
    return n


def _each(repo, pc, base, dry=False, only=None, ignored=True):
    """워크트리마다 (행, 걸린 초, 새 객체 바이트). 바이트는 `dry` 일 때만 센다."""
    repo = os.path.abspath(os.path.expanduser(repo))
    _need_pc(repo, pc)
    common, wts = _worktrees(repo)
    refs = _refs(repo, pc)
    loss = worktree_archive._wtloss()
    loss.subprocess = _Tracked                                  # 부를 때마다 새로 싣는 모듈이라 남에게 안 번진다
    ctx = {"common": common, "base": base, "wtloss": loss, "ignored": ignored,
           "inside": {os.path.realpath(w["path"]) for w in wts}}

    def one(wt):
        began = time.monotonic()
        row = {"id": wt["id"], "path": wt["path"], "branch": None, "head": None,
               "ref": f"{REF_NS}/{pc}/{wt['id']}", "commit": None, "changed": 0, "skipped": [], "error": None}
        size = 0
        try:
            with _temp() as tmp:
                os.mkdir(os.path.join(tmp, "objects"))
                for left in range(TRIES - 1, -1, -1):
                    try:
                        _snap(wt, row, refs.get(wt["id"]), ctx, tmp, dry)
                        break
                    except _Moved:
                        if not left:
                            raise
                        time.sleep(0.2)
                size = sum(os.path.getsize(os.path.join(at, n))
                           for at, _d, names in os.walk(os.path.join(tmp, "objects")) for n in names)
        except Exception as e:                                  # noqa: BLE001 — 하나가 져도 나머지를 뜬다
            known = isinstance(e, (WipError, ctx["wtloss"].Unmeasured))
            row.update(commit=None, changed=0, error=str(e) if known else f"{type(e).__name__}: {e}"[:200])
        return row, time.monotonic() - began, size

    here = [wt for wt in wts if os.path.isdir(wt["path"])]      # 폴더가 없어진 것은 `prune` 이 본다
    if only is not None:
        only = {os.path.realpath(p) for p in only}
        here = [wt for wt in here if os.path.realpath(wt["path"]) in only]
    with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
        yield from pool.map(one, here)


def snapshot_repo(repo, pc, *, base=None, only=None, ignored=True):
    """워크트리마다 떠서 행을 돌려준다: `{"id", "path", "branch", "head", "ref", "commit", "changed", "skipped",
    "error"}`. 브랜치 위에서 깨끗하면 옛 ref 를 지우고 `commit` 은 None 이다. detached 는 깨끗해도 뜬다. `error` 가
    있으면 옛 ref 가 그대로다. 폴더가 없어진 워크트리는 행이 없다. 저장소를 못 읽으면 `WipError`.
    `base` 는 `wtloss.measure` 에 그대로 준다. `only`(워크트리 경로의 집합)를 주면 그것만 뜬다. `ignored=False` 면 무시 파일을
    새로 훑지 않고 앞서 뜬 것에 담긴 것을 둔다."""
    return [row for row, _sec, _size in _each(repo, pc, base, only=only, ignored=ignored)]


def _vanished(path):
    """폴더가 없는 것이 확실한가. 못 보는 것(권한, 끊긴 디스크)은 없는 것이 아니다."""
    try:
        return not stat.S_ISDIR(os.stat(path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False


def prune(repo, pc, base):
    """임자가 없어진 ref 를 지우고 지운 이름들을 돌려준다. 워크트리가 없고 뜬 지 14일이 지났으며, 브랜치가 있던 것이면 그 브랜치도
    없거나 `base` 에 들어간 것이다. 바로 지우지 않는 까닭 — 커밋 하나 없는 새 브랜치도 「`base` 에 들어갔다」로 읽혀, 폴더를
    잃은 직후에 떠 둔 것까지 사라진다. 잠근 워크트리는 폴더가 안 보여도 있는 것으로 본다(떼어 둔 디스크).
    워크트리 목록이나 그 자리를 하나라도 못 읽으면 아무것도 안 지우고 `WipError` 다."""
    _need_pc(repo, pc)
    _common, wts = _worktrees(repo, sure=True)
    alive = {w["id"] for w in wts if w["locked"] or w["id"] == MAIN_ID or not _vanished(w["path"])}
    out = []
    for wid, r in _refs(repo, pc).items():
        if wid in alive or time.time() - r["at"] <= LOST_KEEP_S:
            continue
        branch = r["meta"].get("branch")
        drop = True
        if branch:
            name = f"refs/heads/{branch}"
            drop = _git(repo, "show-ref", "--verify", "--quiet", name, ok=(0, 1))[0] == 1 or bool(base) and _git(
                repo, "merge-base", "--is-ancestor", name, base, ok=(0, 1, 128))[0] == 0
        if drop:
            _git(repo, "update-ref", "-d", r["ref"], r["sha"])
            out.append(r["ref"])
    return out


def _line(row, sec, size, dry):
    what = f"못 떴다: {row['error']}" if row["error"] else (
        f"{row['commit'][:10]} 파일 {row['changed']}" if row["commit"] else "깨끗함")
    if dry and row["commit"]:
        what += f" 새 객체 {size / 1e3:.1f}KB"
    if row["skipped"]:
        names = ", ".join(ascii(s["path"])[1:-1] if not s["path"].isprintable() else s["path"]
                          for s in row["skipped"][:3])
        what += f" · 뺀 것 {len(row['skipped'])}({names}{' …' if len(row['skipped']) > 3 else ''})"
    return f"{row['id'][:44]:44} {sec:6.2f}초 {what}"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wipsnap", description="커밋 안 한 변경을 refs/wip/<PC>/<워크트리> 에 떠 둔다.")
    ap.add_argument("repo")
    ap.add_argument("--pc", required=True, help="이 PC 의 이름")
    ap.add_argument("--dry", action="store_true", help="저장소에 아무것도 쓰지 않고 재기만 한다")
    a = ap.parse_args(argv)
    began, n, bad, total = time.monotonic(), 0, 0, 0
    try:
        for row, sec, size in _each(a.repo, a.pc, None, a.dry):
            n, bad, total = n + 1, bad + bool(row["error"]), total + size
            print(_line(row, sec, size, a.dry), flush=True)
    except WipError as e:
        print(e, file=sys.stderr)
        return 2
    print(f"워크트리 {n} · 못 뜬 것 {bad} · {time.monotonic() - began:.1f}초"
          + (f" · 새 객체 {total / 1e6:.2f}MB" if a.dry else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
