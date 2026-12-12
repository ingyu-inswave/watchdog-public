"""원격 보기 워크트리 — 저장소마다 하나를 바꿔 쓴다(이슈 #1374 — spec 5.1·5.2·5.7, 결정 6·7·8·11·61·62·71·72·84·97,
C25·C26·C27·C29).

이 모듈 앞부분은 git 동작만 맡는다(만들기·세기·보관·바꾸기·되살리기·지우기·잠금 읽기). 뒷부분은 진행 작업
(받기 → 판정 → 세기 → 확인 기다림 → 다시 세기 → 보관 → 바꾸기, 결정 96)과 그 화면·주소다(Task 5).

**자리는 입력에서 짓지 않는다.** 원격 보기 자리는 늘 `path_for(key)` = `<등록 경로>/.worktrees/remote-view-<키>`
(결정 61 — 새 설정값 없음)에서만 얻는다. 키는 등록된 저장소 키이고 `tracker.PROJECT_KEY_RE` 를 지나야 한다.

**저장소에 쓰는 ref 는 보관 하나다.** HEAD 는 detached 이고(결정 7) 로컬 브랜치·`refs/stash` 를 만들지 않는다.
보관 묶음은 `refs/watchdog/remote-view/<키>/keep/<n>` 에 커밋 하나씩 잡는다(C29) — ref 가 가리키므로 본체 쪽
`git gc` 도 지우지 않는다. 묶음 커밋의 첫 부모가 보관 때 끝 커밋이다. `refs/watchdog/` 아래 다른 이름(`gate/`·
`team/`)과 겹치지 않는다.

**훅을 거치지 않는다**(C27). 원격 보기는 이슈 워크트리가 아니라, 이슈 폴더를 기대하는 훅이 앞으로 생겨도 돌지
않게 모든 git 호출에 `-c core.hooksPath=/dev/null` 을 붙인다.

**상태 파일**은 `tracker.DB_PATH` 옆 `remote-view/<키>.json` 이다 — 부를 때 계산하므로 사본 콘솔·시험이 저절로
떨어진다(새 설정값이 아니다).
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field

import codeopen
import config
import tracker
import ui

PREFIX = "remote-view-"
KEEP_NS = "refs/watchdog/remote-view/{key}/keep/"
GIT_TIMEOUT_SEC = 120       # 읽기 git(rev-parse·status·log·diff…) 의 상한
# 파일을 바꾸는 git(`worktree add`·`checkout`·`reset --hard`·`clean`·`add -A`·`apply`·`worktree remove`)의 상한 —
# EdgeSquare 986MB 체크아웃을 120초에 죽이면 `index.lock`·반쯤 바뀐 트리·`locked initializing` 항목이 남는다(머지 전
# 리뷰). 이것마저 넘기면 작업은 `failed` 가 아니라 `unknown` 이다(무엇이 바뀌었는지 모른다).
GIT_WRITE_TIMEOUT_SEC = 1800
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_ERR_MAX = 300
_HOOKLESS = ("-c", "core.hooksPath=/dev/null")
# 보관 커밋의 작성자 — 사용자 설정(이름 없음·서명 강제)에 매이지 않게 못 박는다.
_KEEP_ENV = {"GIT_AUTHOR_NAME": "관제소 원격 보기", "GIT_AUTHOR_EMAIL": "watchdog@localhost",
             "GIT_COMMITTER_NAME": "관제소 원격 보기", "GIT_COMMITTER_EMAIL": "watchdog@localhost"}


class RemoteViewError(Exception):
    """원격 보기 git 동작 실패 — 글은 한 줄(화면이 「git 원문 한 줄」로 싣는다)."""


class WriteTimeout(RemoteViewError):
    """파일을 바꾸는 git 이 `GIT_WRITE_TIMEOUT_SEC` 안에 안 끝나 죽였다 — 워크트리가 어디까지 바뀌었는지 모른다."""


# ── 자리 ────────────────────────────────────────────────────────────────────

def slug(key):
    return PREFIX + key


def _repo(key):
    """등록된 저장소 경로 또는 None."""
    if not isinstance(key, str) or not tracker.PROJECT_KEY_RE.fullmatch(key):
        return None
    # 경로 글자 하나만 읽는다 — `config.merge_repo` 의 사본(deepcopy)을 안 쓴다. 이슈 화면 한 장이 워크트리마다
    # 이 길을 타 사본을 1,375번 떴다(0.06초, 이슈 #20027)
    spec = config.MERGE_REPOS.get(key)
    p = (spec or {}).get("path") or ""
    return p or None


def path_for(key):
    """원격 보기 자리(있든 없든) — 등록 안 된 키면 None."""
    repo = _repo(key)
    if not repo or not codeopen.SLUG_RE.match(slug(key)):
        return None
    return os.path.join(repo, ".worktrees", slug(key))


def view_paths():
    """등록 저장소의 원격 보기 자리 realpath 모음 — 워크트리 여럿을 한 번에 거를 때 쓴다(하나는 `key_of_path`)."""
    return {os.path.realpath(p) for p in (path_for(k) for k in list(config.MERGE_REPOS.keys())) if p}


def key_of_path(path):
    """`path` 가 등록 저장소의 원격 보기 자리면 그 키(realpath 비교), 아니면 None."""
    if not path:
        return None
    want = os.path.realpath(path)
    for key in list(config.MERGE_REPOS.keys()):
        p = path_for(key)
        if p and os.path.realpath(p) == want:
            return key
    return None


def _need(key):
    p = path_for(key)
    if not p:
        raise RemoteViewError(f"등록되지 않은 저장소: {str(key)[:40]}")
    return _repo(key), p


# ── 상태 파일(C29) ──────────────────────────────────────────────────────────

def _default_state():
    return {"cur": None, "prev": None, "last_job": None, "last_failure": None,
            "next_job": 1, "next_keep": 1}


def state_path(key):
    return os.path.join(os.path.dirname(tracker.DB_PATH), "remote-view", f"{key}.json")


def load(key):
    """상태 파일 — 없거나 깨졌으면 기본값(모르는 칸은 버리지 않고 둔다). 콘솔이 다시 켜진 뒤 처음 읽으면 남은
    진행 중·기다림 작업을 고쳐 적는다(`_recover`, 결정 63·70)."""
    st = _default_state()
    try:
        with open(state_path(key), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return st
    if isinstance(got, dict):
        st.update(got)
    return _recover(key, st)


def save(key, st):
    p = state_path(key)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{key}.", suffix=".tmp", dir=os.path.dirname(p))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ── git ─────────────────────────────────────────────────────────────────────

def _run(cwd, *args, stdin=None, env=None, binary=False, write=False):
    """(rc, stdout, stderr) — 셸 없이 argv. 타임아웃만 RemoteViewError(`write` 면 `WriteTimeout`).

    `write` 는 워크트리 파일·인덱스를 바꾸는 git 이다 — 상한이 `GIT_WRITE_TIMEOUT_SEC` 다."""
    full_env = {**os.environ, **env} if env else None
    limit = GIT_WRITE_TIMEOUT_SEC if write else GIT_TIMEOUT_SEC
    try:
        p = subprocess.run(["git", *_HOOKLESS, "-C", cwd, *args], input=stdin, capture_output=True,
                           env=full_env, timeout=limit,
                           **({} if binary else {"text": True, "encoding": "utf-8", "errors": "replace"}))
    except subprocess.TimeoutExpired:
        raise (WriteTimeout if write else RemoteViewError)(
            f"git {' '.join(args[:2])} 가 {limit}초 안에 안 끝났다")
    except OSError as e:
        raise RemoteViewError(f"git 을 띄우지 못했다: {e}")
    err = p.stderr.decode("utf-8", "replace") if binary else (p.stderr or "")
    return p.returncode, p.stdout, err


def _line(err, rc):
    """git 원문 한 줄 — `fatal:`·`error:` 줄이 있으면 그 첫 줄(잠금 실패는 그 뒤에 긴 안내가 붙는다), 없으면 끝 줄."""
    tail = [ln.strip() for ln in (err or "").splitlines() if ln.strip()]
    head_ = next((ln for ln in tail if ln.startswith(("fatal:", "error:"))), "")
    return (head_ or (tail[-1] if tail else f"종료코드 {rc}"))[:_ERR_MAX]


def _git(cwd, *args, **kw):
    rc, out, err = _run(cwd, *args, **kw)
    if rc != 0:
        raise RemoteViewError(_line(err, rc))
    return out


def _check_sha(sha):
    if not isinstance(sha, str) or not _SHA_RE.match(sha):
        raise ValueError(f"sha 는 40자 16진: {str(sha)[:60]!r}")


def _entry(key):
    """`git worktree list` 의 원격 보기 항목이 있으면 그 경로(git 이 적은 그대로), 없으면 None."""
    repo, p = _need(key)
    want = os.path.realpath(p)
    for path, _branch in codeopen._porcelain(repo):
        if os.path.realpath(path) == want:
            return path
    return None


def listed(key):
    return _entry(key) is not None


def head(key):
    """원격 보기 HEAD sha — 자리가 없거나 못 읽으면 ""."""
    p = path_for(key)
    if not p or not os.path.isdir(p):
        return ""
    rc, out, _e = _run(p, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    out = out.strip()
    return out if rc == 0 and _SHA_RE.match(out) else ""


def ensure(key, sha):
    """없으면 `sha` 에 detached 로 만든다. 이미 있으면 아무것도 안 한다(바꾸기는 `switch_files`).

    등록은 됐는데 폴더가 지워진 항목(prunable)이면 `--force` 로 그 자리를 다시 쓴다 — git 이 「자리가 이미
    등록됐다」로 거절하는 경우이고, 그 자리는 이 기능만 쓴다(결정 61)."""
    _check_sha(sha)
    repo, p = _need(key)
    registered = listed(key)
    if registered and os.path.isdir(p):
        return
    force = ("--force",) if registered else ()
    _git(repo, "worktree", "add", *force, "--detach", p, sha, write=True)


def _lock_reason(key):
    """원격 보기 항목의 `worktree list --porcelain` 잠금 — 잠기지 않았거나 항목이 없으면 None, 잠겼으면 까닭 글
    (없으면 "")."""
    repo, p = _need(key)
    rc, out, _e = _run(repo, "worktree", "list", "--porcelain")
    if rc != 0:
        return None
    want, cur, lock = os.path.realpath(p), None, None
    for line in out.splitlines() + [""]:
        if line.startswith("worktree "):
            cur, lock = line[len("worktree "):].strip(), None
        elif line == "locked" or line.startswith("locked "):
            lock = line[len("locked"):].strip()
        elif line == "" and cur is not None:
            if os.path.realpath(cur) == want:
                return lock
            cur = None
    return None


def half_made(key):
    """`worktree add` 가 끝나지 못하고 남긴 항목(`locked initializing`)인가 — 머지 전 리뷰. 그 자리로 도는 git 이
    있으면(`ps` 읽기) 아직 만드는 중이라 RemoteViewError. 그 밖의 잠금(사람이 건 `worktree lock`)과 남은
    `index.lock` 은 만들다 만 것이 아니다(결정 84 — 잠금 파일은 사람이 판단한다)."""
    if _lock_reason(key) != "initializing":
        return False
    if _git_running_in(path_for(key)):
        raise RemoteViewError("원격 보기를 만드는 git 이 아직 돈다 — 그 git 이 끝난 뒤 다시 누른다")
    return True


def clear_stray(key):
    """만들다 만 원격 보기를 지운다(5.2 재시작 치우기) — 자리에 폴더가 있는데 `git worktree list` 에 없는 것과,
    `locked initializing` 으로 남은 항목(`half_made`)이다. 다 만든 워크트리는 — `index.lock` 이 들었든 아니든 —
    건드리지 않는다."""
    repo, p = _need(key)
    if listed(key):
        if not half_made(key):
            return False
        _run(repo, "worktree", "remove", "-f", "-f", p, write=True)
        if listed(key):                                   # 폴더가 반쯤이라 remove 가 못 지웠다 — 풀고 걷는다
            _run(repo, "worktree", "unlock", p)
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            _run(repo, "worktree", "prune")
        return True
    if not os.path.lexists(p):
        return False
    if os.path.islink(p) or not os.path.isdir(p):
        os.unlink(p)
    else:
        shutil.rmtree(p)
    return True


def dirty(key):
    """고친 파일(결정 71) — `git status --porcelain` 의 경로. 무시 목록 파일은 git 이 기본으로 내지 않는다."""
    _repo_path, p = _need(key)
    out = _git(p, "status", "--porcelain", "-z")
    paths, items, i = [], out.split("\0"), 0
    while i < len(items):
        it = items[i]
        i += 1
        if len(it) < 4:
            continue
        paths.append(it[3:])
        if it[0] in "RC":                         # 이름 바꿈은 옛 이름이 한 칸 더 온다
            i += 1
    return paths


def switch_files(key, sha):
    """원격 보기 파일을 `sha` 로 바꾼다(detached). 고친 파일이 있으면 바꾸지 않는다 — 보관 없이 바꾸는 길은
    없다(결정 10)."""
    _check_sha(sha)
    _repo_path, p = _need(key)
    if dirty(key):
        raise RemoteViewError("고친 파일이 있어 바꾸지 않았다")
    _git(p, "checkout", "--detach", "-q", sha, write=True)


# ── 보관(결정 11, C29) ──────────────────────────────────────────────────────

@dataclass
class Keep:
    n: int
    sha: str
    base: str
    branch: str
    at: str
    files: list = field(default_factory=list)


def _ns(key):
    return KEEP_NS.format(key=key)


def _keep_refs(key):
    """{번호: sha}."""
    repo, _p = _need(key)
    ns = _ns(key)
    out = _git(repo, "for-each-ref", "--format=%(refname)%1f%(objectname)", ns)
    got = {}
    for line in out.splitlines():
        name, _s, sha = line.partition("\x1f")
        tail = name[len(ns):]
        if name.startswith(ns) and tail.isdigit():
            got[int(tail)] = sha
    return got


def keep(key, branch):
    """고친 파일 묶음(새 파일 포함, 무시 파일 제외)을 커밋으로 만들어 보관 ref 에 두고 워크트리를 HEAD 로
    되돌린다. 묶음 번호를 돌려준다. 고친 파일이 없으면 RemoteViewError.

    본 인덱스를 건드리지 않게 임시 `GIT_INDEX_FILE` 에 `read-tree HEAD` → `add -A` → `write-tree` 한다. 번호는
    상태 파일의 `next_keep` 과 지금 있는 ref 의 다음 수 가운데 큰 것이다 — 상태 파일을 잃어도 묶음을 덮지 않는다
    (그래도 `update-ref` 는 「없을 때만」으로 친다)."""
    repo, p = _need(key)
    if not dirty(key):
        raise RemoteViewError("보관할 고친 파일이 없다")
    base = head(key)
    if not base:
        raise RemoteViewError("원격 보기 HEAD 를 못 읽었다")
    with tempfile.TemporaryDirectory(prefix="rv-keep-") as td:
        env = {"GIT_INDEX_FILE": os.path.join(td, "index")}
        _git(p, "read-tree", "HEAD", env=env)
        _git(p, "add", "-A", env=env, write=True)
        tree = _git(p, "write-tree", env=env).strip()
    at = datetime.datetime.now().isoformat(timespec="seconds")
    commit = _git(p, "commit-tree", "--no-gpg-sign", tree, "-p", base,
                  "-m", f"remote-view keep {branch} {at}", env=_KEEP_ENV).strip()
    st = load(key)
    have = _keep_refs(key)
    n = max(int(st.get("next_keep") or 1), max(have, default=0) + 1)
    _git(repo, "update-ref", _ns(key) + str(n), commit, "")
    st["next_keep"] = n + 1
    save(key, st)
    _git(p, "reset", "--hard", "-q", "HEAD", write=True)
    _git(p, "clean", "-fdq", write=True)          # `-x` 가 없어 무시 파일은 남는다
    return n


def _keep_of(key, n, sha):
    _repo_path, p = _need(key)
    parts = _git(p, "log", "-1", "--format=%P%x1f%B", sha).split("\x1f", 1)
    parents = parts[0].split()
    base = parents[0] if parents else ""
    msg = (parts[1] if len(parts) > 1 else "").strip().splitlines()
    branch, at = "", ""
    words = (msg[0] if msg else "").split(" ")
    if len(words) >= 4 and words[:2] == ["remote-view", "keep"]:
        branch, at = " ".join(words[2:-1]), words[-1]
    files = [f for f in _git(p, "diff", "--name-only", "-z", base, sha).split("\0") if f] if base else []
    return Keep(n=n, sha=sha, base=base, branch=branch, at=at, files=files)


def keeps(key):
    """보관 묶음 — 새것부터."""
    return [_keep_of(key, n, sha) for n, sha in sorted(_keep_refs(key).items(), reverse=True)]


def _find(key, n):
    sha = _keep_refs(key).get(int(n))
    if not sha:
        raise RemoteViewError(f"보관 묶음 {n} 이 없다")
    return _keep_of(key, int(n), sha)


def _patch(key, k):
    _repo_path, p = _need(key)
    return _git(p, "diff", "--binary", k.base, k.sha, binary=True)


def can_restore(key, n):
    """묶음 `n` 이 지금 원격 보기 위에 겹치지 않고 적용되나(`git apply --check`) — 아무것도 안 바꾼다."""
    _repo_path, p = _need(key)
    patch = _patch(key, _find(key, n))
    if not patch:
        return True
    rc, _o, _e = _run(p, "apply", "--check", "--binary", stdin=patch, binary=True)
    return rc == 0


def restore(key, n, here):
    """묶음 `n` 을 원격 보기 위에 되살린다 — `"ok"` 또는 `"clash"`. 겹치면(적용 충돌) 아무것도 안 바뀐다:
    `apply --check` 로 먼저 재고, `git apply` 도 기본이 전부 아니면 아무것도다. 성공하면 그 묶음 ref 를 지운다.

    `here=False`(「보관 때 커밋으로 바꾸고 되살리기」)는 부르는 쪽이 먼저 `switch_files(key, keep.base)` 를
    한다 — 여기서는 HEAD 가 보관 때 커밋인지만 확인한다."""
    repo, p = _need(key)
    k = _find(key, n)
    if not here and head(key) != k.base:
        raise RemoteViewError("원격 보기가 보관 때 커밋에 있지 않다")
    patch = _patch(key, k)
    if patch:
        rc, _o, _e = _run(p, "apply", "--check", "--binary", stdin=patch, binary=True)
        if rc != 0:
            return "clash"
        rc, _o, _e = _run(p, "apply", "--binary", stdin=patch, binary=True, write=True)
        if rc != 0:
            return "clash"
    _git(repo, "update-ref", "-d", _ns(key) + str(k.n), k.sha)
    return "ok"


def drop(key, n):
    """묶음 `n` 을 지운다(사람이 목록에서 고른 때만 — 결정 72)."""
    repo, _p = _need(key)
    k = _find(key, n)
    _git(repo, "update-ref", "-d", _ns(key) + str(k.n), k.sha)


# ── 잠금 읽기(결정 84) ──────────────────────────────────────────────────────

@dataclass
class LockInfo:
    path: str
    mtime: str
    age_min: int
    running: bool
    cmd: str


def _ps_lines():
    try:
        p = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    return p.stdout.splitlines() if p.returncode == 0 else []


def _git_running_in(path):
    """그 워크트리로 도는 git 이 있나 — `ps` 를 읽기만 한다. 인자에 자리 경로가 든 git 줄이면 친다."""
    want = (path.rstrip("/"), os.path.realpath(path).rstrip("/"))
    for line in _ps_lines():
        parts = line.strip().split(None, 1)
        if len(parts) < 2:
            continue
        args = parts[1]
        prog = os.path.basename(args.split(None, 1)[0])
        if prog.startswith("git") and any(w and w in args for w in want):
            return True
    return False


def lock_info(key):
    """원격 보기의 `index.lock` 이 있으면 그 정보, 없으면 None. 아무것도 지우지 않는다 — 실행 중인 git 이 없을
    때만 사람이 복사할 `rm` 명령을 싣는다."""
    p = path_for(key)
    if not p or not os.path.isdir(p):
        return None
    rc, out, _e = _run(p, "rev-parse", "--git-path", "index.lock")
    if rc != 0 or not out.strip():
        return None
    lock = out.strip()
    if not os.path.isabs(lock):
        lock = os.path.join(p, lock)
    lock = os.path.normpath(lock)
    try:
        mt = os.stat(lock).st_mtime
    except OSError:
        return None
    when = datetime.datetime.fromtimestamp(mt)
    age = max(0, int((datetime.datetime.now() - when).total_seconds() // 60))
    running = _git_running_in(p)
    return LockInfo(path=lock, mtime=when.isoformat(timespec="seconds"), age_min=age, running=running,
                    cmd="" if running else f"rm '{lock}'")


# ══ 진행 작업(Task 5 — spec 5.2, 결정 10~15·18·19·41·63·66~70·84·93·96·97) ════════════════════════════════

BOOT = uuid.uuid4().hex     # 이 콘솔 프로세스 — 다른 값이 적힌 진행 중·기다림 작업은 재시작 앞의 것이다
WAITS = ("wait_confirm", "wait_offline")
ENDS = ("done", "opened_as_is", "cancelled", "failed", "stopped_clash", "unknown")
KINDS = ("switch", "back", "restore", "restore_here")

STEP_STRAY = "만들다 만 원격 보기 치우기"
STEP_FETCH = "origin 에서 받기"
STEP_DECIDE = "바꿀지 판정"
STEP_COUNT = "고친 파일 세기"
STEP_OVERLAP = "겹치는지 확인"
STEP_CONFIRM = "바꾸기 전 확인"
STEP_RECOUNT = "다시 세기"
STEP_KEEP = "보관"
STEP_SWITCH = "파일 바꾸기"
STEP_CREATE = "원격 보기 만들기"
STEP_RESTORE = "편집 되살리기"
STEP_OPEN = "code-server 열기"
_PLAN = {"switch": (STEP_FETCH, STEP_DECIDE, STEP_COUNT, STEP_CONFIRM, STEP_SWITCH),
         "create": (STEP_FETCH, STEP_DECIDE, STEP_CREATE),
         "restore": (STEP_COUNT, STEP_OVERLAP, STEP_CONFIRM, STEP_SWITCH, STEP_RESTORE),
         "restore_here": (STEP_COUNT, STEP_OVERLAP, STEP_CONFIRM, STEP_RESTORE)}

_CANCEL_NEW = "취소됨 — 새 요청이 왔다"
_REFUSE_CANCEL = "바꾸기를 시작해 끝까지 간다"
_FILES_MAX = 300
_SEEN_RE = re.compile(r"^[0-9a-f]{7,40}$")

_MU = threading.Lock()
_ST_LOCKS = {}              # key → RLock — 상태 파일 읽고-고치고-쓰기(짧게)
_WORK_LOCKS = {}            # key → Lock — 판정부터 파일 바꾸기까지(받기·기다림 동안은 쥐지 않는다, 결정 96)


class NotFound(LookupError):
    """모르는 작업·묶음·브랜치 — 주소는 404."""


def _st_lock(key):
    with _MU:
        return _ST_LOCKS.setdefault(key, threading.RLock())


def _work_lock(key):
    with _MU:
        return _WORK_LOCKS.setdefault(key, threading.Lock())


def _spawn(fn):
    """작업 스레드 — 시험은 즉시 실행으로 바꾼다(`monkeypatch.setattr(remoteview, "_spawn", lambda fn: fn())`)."""
    threading.Thread(target=fn, daemon=True, name="remote-view-job").start()


def _now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _short(branch):
    b = branch or ""
    return b[len("origin/"):] if b.startswith("origin/") else b


def _recover(key, st):
    """재시작 뒤 처음 읽을 때 — `run` 은 「결과를 모른다」(실패가 아니라 `last_failure` 그대로), 기다림은
    「취소됨 — 콘솔이 다시 켜졌다」로 고쳐 저장한다."""
    j = st.get("last_job")
    if not isinstance(j, dict) or j.get("boot") == BOOT or j.get("state") not in ("run",) + WAITS:
        return st
    with _st_lock(key):
        if j.get("state") == "run":
            j["state"] = "unknown"
            j["note"] = f"콘솔이 다시 켜져 결과를 모른다 — 원격 보기는 지금 {head(key)[:10] or '없음'}"
        else:
            j["state"] = "cancelled"
            j["note"] = "콘솔이 다시 켜졌다"
        _close_steps(j)
        j["boot"] = BOOT
        save(key, st)
    return st


def _edit(key, fn):
    """상태 파일 하나를 잠금 안에서 읽고 `fn(st)` 로 고쳐 쓴다 — `fn` 의 반환값을 돌려준다."""
    with _st_lock(key):
        st = load(key)
        out = fn(st)
        save(key, st)
        return out


def _job_of(st, n):
    j = st.get("last_job")
    return j if isinstance(j, dict) and j.get("no") == n else None


def _upd(key, n, fn):
    """작업 `n` 이 아직 `run` 일 때만 `fn(job, st)` 을 적용한다 — 취소·새 요청으로 끝났으면 False(작업 스레드가
    그만두는 자리)."""
    with _st_lock(key):
        st = load(key)
        j = _job_of(st, n)
        if j is None or j.get("state") != "run":
            return False
        fn(j, st)
        save(key, st)
        return True


def _close_steps(j, state="done"):
    now = time.time()
    for s in j.get("steps") or []:
        if s.get("state") in ("run", "hold"):
            s["state"], s["t1"] = state, now


def _step(j, name, state="run", note=""):
    _close_steps(j)
    now = time.time()
    j.setdefault("steps", []).append({"name": name, "state": state, "t0": now,
                                      "t1": now if state == "done" else None, "note": note})


def _hold(j, state, note=""):
    """작업을 기다림(`wait_confirm`·`wait_offline`)에 세운다 — 그 단계는 `hold`."""
    j["state"] = state
    j["phase"] = "wait"
    if state == "wait_confirm":
        _step(j, STEP_CONFIRM, "hold", note="고르기를 기다린다")
    else:
        for s in reversed(j.get("steps") or []):
            if s.get("state") == "run":
                s["state"], s["note"] = "hold", note
                break


def _sha_ok(repo, sha):
    if not sha or not _SHA_RE.match(sha):
        return False
    rc, _o, _e = _run(repo, "cat-file", "-e", f"{sha}^{{commit}}")
    return rc == 0


def _tip(repo, branch):
    """`refs/remotes/<branch>` 끝 sha — 없으면 ""(전체 ref 이름으로 묻는다: `-` 시작이 옵션이 되지 않는다)."""
    rc, out, _e = _run(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/{branch}^{{commit}}")
    out = out.strip()
    return out if rc == 0 and _SHA_RE.match(out) else ""


def _ahead(repo, seen, target):
    """누를 때 본 sha 뒤로 더 온 커밋 수 — 모르면 0."""
    if not seen or not target or not _SEEN_RE.match(seen):
        return 0
    rc, out, _e = _run(repo, "rev-list", "--count", f"{seen}..{target}", "--")
    return int(out.strip()) if rc == 0 and out.strip().isdigit() else 0


def _why(err):
    e = (err or "").lower()
    if "index.lock" in e or (".lock" in e and "exists" in e):
        return "lock"
    if "no space left" in e or "disk quota" in e:
        return "disk"
    if any(w in e for w in ("could not resolve", "unable to access", "connection", "timed out",
                            "network is unreachable", "could not read from remote")):
        return "network"
    return ""


def _fetch(key):
    """저장소 전체 받기 한 번(결정 16 — 머지 큐와 같은 캐시·같은 수열). (성공?, 실패 한 줄)."""
    import fetchstate
    fetchstate.fetch_now([key])
    s = fetchstate.state(key)
    return s.get("state") != "fail", s.get("err") or ""


def _new_job(st, kind, branch, seen, back, path, plan, *, frm, **extra):
    n = max(int(st.get("next_job") or 1), int((st.get("last_job") or {}).get("no") or 0) + 1)
    st["next_job"] = n + 1
    j = {"no": n, "kind": kind, "branch": branch, "seen": seen, "target": "", "back": back, "path": path,
         "stash": False, "keep_no": None, "steps": [], "state": "run", "result": "", "err": "", "why": "",
         "boot": BOOT, "note": "", "phase": "fetch" if kind in ("switch", "back") else "decide",
         "plan": list(_PLAN[plan]), "dirty": [], "from": frm, "at": _now_iso(),
         **extra}
    old = st.get("last_job")
    if isinstance(old, dict) and old.get("state") in WAITS:
        j["replaced"] = {"no": old.get("no"), "branch": old.get("branch"), "note": _CANCEL_NEW}
    st["last_job"] = j
    return n


def _busy(st, branch):
    """결정 70 — 같은 저장소에 `run` 작업이 있으면 (번호, 겹침 글). 없으면 None. 받기·세기 단계도 덮는다(11절 7)."""
    j = st.get("last_job")
    if not isinstance(j, dict) or j.get("state") != "run":
        return None
    msg = "" if j.get("branch") == branch else (
        f"원격 보기를 이미 바꾸는 중이었다 — {_short(j.get('branch'))} 로. 이 요청({_short(branch)})은 받지 않았다")
    return j["no"], msg


def _clean_path(path):
    p = path or ""
    if not p or p.startswith("/") or len(p) > 500 or any(ord(c) < 0x20 or ord(c) == 0x7F for c in p) \
            or any(seg in ("", ".", "..") for seg in p.split("/")):
        return ""
    return p


def start_switch(key, branch, seen, back, path="", kind="switch"):
    """바꾸기 진행 작업을 만든다 — (작업 번호, 겹침 글 또는 "").

    `kind == "back"`(「직전으로」)은 `branch` 를 무시하고 상태 파일의 `prev` 로 정한다. 등록 안 된 키·목록에 없는
    브랜치는 `NotFound`, 직전이 없으면 `RemoteViewError`."""
    import remotebranch
    repo, p = _need(key)
    seen = seen if isinstance(seen, str) and _SEEN_RE.match(seen) else ""
    path = _clean_path(path)
    if kind not in ("switch", "back"):
        raise ValueError(f"모르는 종류: {kind}")
    if kind == "switch":
        branch = branch or ""
        if branch and not branch.startswith("origin/"):
            branch = "origin/" + branch
        spec = dict(config.merge_repo(key) or {}, key=key)
        if branch in ("", "origin/", "origin/HEAD") or not remotebranch.listed(spec, branch):
            raise NotFound(f"목록에 없는 브랜치: {branch[:80]}")

    def mk(st):
        prev = st.get("prev") or {}
        b = prev.get("branch") if kind == "back" else branch
        if kind == "back" and not b:
            raise RemoteViewError("직전 브랜치가 없다")
        hit = _busy(st, b)
        if hit:
            return hit + (False,)
        extra = {"prev_sha": prev.get("sha") or ""} if kind == "back" else {}
        plan = "switch" if listed(key) else "create"
        return _new_job(st, kind, b, seen, back, path, plan, frm=_cur_label(key, st), **extra), "", True
    n, msg, made = _edit(key, mk)
    if made:
        _spawn(lambda: _guard(key, n, lambda: _switch_body(key, n, fetch=True)))
    return n, msg


def start_restore(key, keep_no, to, back):
    """되살리기 진행 작업(결정 11) — 받기 없음. 작업 번호. 없는 묶음은 `NotFound`."""
    _need(key)
    if to not in ("branch", "here"):
        raise ValueError(f"to 는 branch·here: {to!r}")
    try:
        k = _find(key, int(keep_no))
    except (RemoteViewError, ValueError):
        raise NotFound(f"보관 묶음 {keep_no} 이 없다")
    kind = "restore" if to == "branch" else "restore_here"

    def mk(st):
        hit = _busy(st, k.branch)
        if hit:
            return hit[0], False
        b = k.branch if kind == "restore" else (st.get("cur") or {}).get("branch") or ""
        return _new_job(st, kind, b, "", back, "", kind, frm=_cur_label(key, st), keep_no=k.n,
                        target=k.base if kind == "restore" else ""), True
    n, made = _edit(key, mk)
    if made:
        _spawn(lambda: _guard(key, n, lambda: _restore_body(key, n)))
    return n


def _guard(key, n, body):
    """작업 스레드 몸 — 무엇이 던져지든 실패로 적는다(작업이 `run` 으로 남지 않게). 파일을 바꾸는 git 의
    타임아웃만 `unknown` 이다(`_unknown`)."""
    try:
        body()
    except WriteTimeout as e:
        _unknown(key, n, e)
    except Exception as e:                                   # noqa: BLE001 — 한 줄로 적고 끝낸다
        _fail(key, n, e)


def _unknown(key, n, exc):
    """파일을 바꾸던 git 을 타임아웃으로 죽였다 — 「원격 보기는 그대로」라고 말할 수 없어 `failed` 가 아니라
    `unknown`(재시작 뒤 `run` 과 같은 상태)이다. `last_failure` 는 건드리지 않는다. 다음 바꾸기의 치우기가
    `locked initializing` 항목을 지우고, 남은 `index.lock` 은 잠금 실패 화면이 사람에게 보인다(결정 84)."""
    err = (str(exc).strip().splitlines() or [exc.__class__.__name__])[-1][:_ERR_MAX]
    try:
        now = head(key)[:10] or "없음"
    except Exception:                                         # noqa: BLE001 — 읽는 git 마저 막혔다(머지 전 재리뷰)
        now = "모름"

    def fn(j, st):
        j["state"], j["err"], j["phase"] = "unknown", err, "end"
        j["note"] = f"{err} — 결과를 모른다. 원격 보기는 지금 {now}"
        _close_steps(j, "fail")
    _upd(key, n, fn)


def _fail(key, n, exc):
    err = (str(exc).strip().splitlines() or [exc.__class__.__name__])[-1][:_ERR_MAX]
    why = _why(err)
    info = lock_info(key) if why == "lock" else None

    def fn(j, st):
        j["state"], j["err"], j["why"] = "failed", err, why
        j["lock"] = asdict(info) if info else None
        _close_steps(j, "fail")
        st["last_failure"] = {"branch": j.get("branch"), "at": _now_iso(), "err": err, "why": why}
    _upd(key, n, fn)


def _target(repo, j):
    sha = _tip(repo, j["branch"])
    if sha:
        return sha
    if j.get("kind") == "back" and _sha_ok(repo, j.get("prev_sha")):
        return j["prev_sha"]                                  # origin 에서 지워졌으면 남긴 sha(결정 12)
    raise RemoteViewError(f"{_short(j['branch'])} 의 커밋을 이 장비에서 못 찾았다")


def _finish(key, n, target, *, move, cur_branch=None):
    """끝 — `move` 면 `prev ← cur`, `cur ← (브랜치, target)`, `last_failure` 지움(성공한 바꾸기만)."""
    repo, _p = _need(key)

    def fn(j, st):
        if move:
            if st.get("cur"):
                st["prev"] = st["cur"]
            st["cur"] = {"branch": cur_branch or j["branch"], "sha": target, "at": _now_iso()}
            st["last_failure"] = None
        j["state"], j["result"], j["phase"] = "done", target, "end"
        j["ahead"] = _ahead(repo, j.get("seen"), target)
        _close_steps(j)
    return _upd(key, n, fn)


def _remove_half(key):
    """처음 만들기 취소 — 만들다 만 원격 보기만 지운다."""
    repo, p = _need(key)
    if listed(key):                                       # `-f -f` — `locked initializing` 항목도 지운다
        _run(repo, "worktree", "remove", "-f", "-f", p, write=True)
    clear_stray(key)


def _switch_body(key, n, *, fetch):
    repo, p = _need(key)
    with _work_lock(key):                 # 머지 전 재리뷰 — 취소된 처음 만들기가 아직 `worktree add` 중이면 그것이
        if (os.path.lexists(p) and not listed(key)) or (listed(key) and half_made(key)):   # 치울 때까지 기다린다
            if not _upd(key, n, lambda j, st: _step(j, STEP_STRAY)):
                return
            clear_stray(key)
    if fetch:                             # 받기는 작업 잠금 밖(결정 96)
        import fetchstate
        age = fetchstate.age_sec(key, repo)
        if age is not None and age < fetchstate.TTL_SEC:
            if not _upd(key, n, lambda j, st: _step(j, STEP_FETCH, "done", note="60초 안에 받아 건너뜀")):
                return
        else:
            if not _upd(key, n, lambda j, st: (_step(j, STEP_FETCH), j.update(phase="fetch"))):
                return
            ok, err = _fetch(key)
            if not ok:
                _upd(key, n, lambda j, st: (j.update(err=err[:_ERR_MAX]),
                                            _hold(j, "wait_offline", "origin 에 못 닿음 — 고르기를 기다린다")))
                return
    with _work_lock(key):
        if not _upd(key, n, lambda j, st: (_step(j, STEP_DECIDE), j.update(phase="decide"))):
            return
        st = load(key)
        j = _job_of(st, n)
        target = _target(repo, j)
        if not (listed(key) and os.path.isdir(p)):
            if not _upd(key, n, lambda j, st: (_step(j, STEP_CREATE), j.update(phase="create", target=target,
                                                                                 plan=list(_PLAN["create"])))):
                return
            ensure(key, target)
            if not _finish(key, n, target, move=True):
                _remove_half(key)
                _edit(key, lambda st: (_job_of(st, n) or {}).update(note="만들다 만 원격 보기 워크트리를 지웠다"))
            return
        cur = st.get("cur") or {}
        if cur.get("branch") == j["branch"] and cur.get("sha") == target and head(key) == target:
            _upd(key, n, lambda j, st: j.update(target=target, same=True))
            _finish(key, n, target, move=False)               # 바꾸지 않고 연다(결정 14·97)
            return
        if not _upd(key, n, lambda j, st: (j.update(target=target, phase="decide"), _step(j, STEP_COUNT))):
            return
        files = dirty(key)
        _upd(key, n, lambda j, st: (j.update(dirty=files[:_FILES_MAX], dirty_n=len(files)),
                                    _hold(j, "wait_confirm")))


def _restore_body(key, n):
    with _work_lock(key):
        st = load(key)
        j = _job_of(st, n)
        if j is None or j.get("state") != "run":
            return
        if not listed(key):
            raise RemoteViewError("원격 보기가 없다")
        k = _find(key, j["keep_no"])
        if not _upd(key, n, lambda j, st: _step(j, STEP_COUNT)):
            return
        files = dirty(key)
        if j["kind"] == "restore_here" and files:
            _clash(key, n, "dirty")
            return
        if not _upd(key, n, lambda j, st: (j.update(dirty=files[:_FILES_MAX], dirty_n=len(files)),
                                           _step(j, STEP_OVERLAP))):
            return
        ok = can_restore(key, k.n) if j["kind"] == "restore_here" else _applies_on_base(key, k)
        if not ok:
            _clash(key, n, "clash")
            return
        _upd(key, n, lambda j, st: _hold(j, "wait_confirm"))


def _applies_on_base(key, k):
    """보관 때 커밋 위에 그 묶음이 겹치지 않고 얹히나 — 임시 인덱스에서만 잰다(워크트리를 안 건드린다)."""
    _repo_path, p = _need(key)
    patch = _patch(key, k)
    if not patch:
        return True
    with tempfile.TemporaryDirectory(prefix="rv-check-") as td:
        env = {"GIT_INDEX_FILE": os.path.join(td, "index")}
        _git(p, "read-tree", k.base, env=env)
        rc, _o, _e = _run(p, "apply", "--check", "--cached", "--binary", stdin=patch, env=env, binary=True)
    return rc == 0


def _clash(key, n, why):
    """되살리지 않고 멈춤 — 실패가 아니라 `last_failure` 에 넣지 않는다(결정 11)."""
    def fn(j, st):
        j["state"], j["clash_why"], j["phase"] = "stopped_clash", why, "end"
        _close_steps(j)
    _upd(key, n, fn)


def go(key, n, stash, to=""):
    """확인에서 고름(`wait_confirm` 작업만) — 같은 작업이 다시 세기부터 잇는다. `to` 는 되살리기 폼이 싣는 값이고
    작업 기록의 종류가 정본이다."""
    def fn(st):
        j = _job_of(st, n)
        if j is None:
            raise NotFound(f"작업 {n} 이 없다")
        if j.get("state") != "wait_confirm":
            raise RemoteViewError("확인을 기다리는 작업이 아니다")
        for s in reversed(j.get("steps") or []):
            if s.get("state") == "hold":
                s["note"] = "보관하고 바꾸기로 함" if stash else "바꾸기로 함"
                break
        _close_steps(j)
        j.update(state="run", stash=bool(stash), phase="switch")
    _edit(key, fn)
    _spawn(lambda: _guard(key, n, lambda: _continue(key, n)))


def _continue(key, n):
    with _work_lock(key):
        st = load(key)
        j = _job_of(st, n)
        if j is None or j.get("state") != "run":
            return
        if not _upd(key, n, lambda j, st: _step(j, STEP_RECOUNT)):
            return
        files = dirty(key)
        kind = j["kind"]
        if files and kind == "restore_here":
            _clash(key, n, "dirty")
            return
        if files and not j.get("stash"):
            _upd(key, n, lambda j, st: (j.update(dirty=files[:_FILES_MAX], dirty_n=len(files)),
                                        _hold(j, "wait_confirm")))
            return
        if files:
            if not _upd(key, n, lambda j, st: _step(j, STEP_KEEP)):
                return
            with _st_lock(key):                               # keep 은 next_keep 을 스스로 적는다 — 그 뒤 다시 읽는다
                kn = keep(key, (load(key).get("cur") or {}).get("branch") or j["branch"])
            _upd(key, n, lambda j, st: j.update(kept=kn))
        if kind in ("switch", "back"):
            _upd(key, n, lambda j, st: _step(j, STEP_SWITCH))
            switch_files(key, j["target"])
            _finish(key, n, j["target"], move=True)
            return
        k = _find(key, j["keep_no"])
        if kind == "restore":
            _upd(key, n, lambda j, st: _step(j, STEP_SWITCH))
            switch_files(key, k.base)

            def moved(j, st):
                if st.get("cur"):
                    st["prev"] = st["cur"]
                st["cur"] = {"branch": k.branch or j["branch"], "sha": k.base, "at": _now_iso()}
                st["last_failure"] = None
            _upd(key, n, moved)
        _upd(key, n, lambda j, st: _step(j, STEP_RESTORE))
        if kind == "restore_here" and not can_restore(key, k.n):
            _clash(key, n, "clash")
            return
        if restore(key, k.n, here=(kind == "restore_here")) == "clash":
            _clash(key, n, "clash")
            return
        _upd(key, n, lambda j, st: j.update(restored=len(k.files)))
        _finish(key, n, k.base if kind == "restore" else head(key), move=False)


def resume(key, n):
    """origin 못 닿음에서 「받아 둔 커밋으로 이어 가기」 — 받지 않고 판정·셈을 잇는다."""
    _offline_continue(key, n, fetch=False)


def refetch(key, n):
    """origin 못 닿음에서 「다시 받아 보기」."""
    _offline_continue(key, n, fetch=True)


def _offline_continue(key, n, *, fetch):
    def fn(st):
        j = _job_of(st, n)
        if j is None:
            raise NotFound(f"작업 {n} 이 없다")
        if j.get("state") != "wait_offline":
            raise RemoteViewError("origin 을 기다리는 작업이 아니다")
        for s in reversed(j.get("steps") or []):
            if s.get("state") == "hold":
                s["note"] = "다시 받는다" if fetch else "받아 둔 커밋으로 이어 감"
                break
        _close_steps(j)
        j.update(state="run", err="", phase="fetch")
    _edit(key, fn)
    _spawn(lambda: _guard(key, n, lambda: _switch_body(key, n, fetch=fetch)))


def as_is(key, n):
    """「바꾸지 않고 <지금 브랜치> 그대로 열기」 — `wait_confirm` 작업을 `opened_as_is` 로 끝낸다."""
    def fn(st):
        j = _job_of(st, n)
        if j is None:
            raise NotFound(f"작업 {n} 이 없다")
        if j.get("state") != "wait_confirm":
            raise RemoteViewError("확인을 기다리는 작업이 아니다")
        _close_steps(j)
        j.update(state="opened_as_is", result=head(key), phase="end")
    _edit(key, fn)
    return f"/o/{slug(key)}"


def cancel(key, n):
    """취소(결정 41·69) — 받는 동안·처음 만들기·기다림에서만. 돌아갈 앱 경로를 낸다. `last_failure` 는 안 지운다.
    함께 쓰는 받기는 끊지 않는다(작업만 기다리기를 그만둔다)."""
    def fn(st):
        j = _job_of(st, n)
        if j is None:
            raise NotFound(f"작업 {n} 이 없다")
        s, ph = j.get("state"), j.get("phase")
        if s == "run" and ph in ("fetch", "create") or s in WAITS:
            if ph == "create":
                j["note"] = "만들다 만 원격 보기 워크트리를 지운다"
            _close_steps(j, "done")
            j.update(state="cancelled", phase="end")
            return j.get("back") or "/o"
        if s == "run":
            raise RemoteViewError(_REFUSE_CANCEL)
        raise RemoteViewError("이미 끝난 작업이다")
    back = _edit(key, fn)
    head_path = back.split("?", 1)[0].split("#", 1)[0]
    if head_path in ("/o", "/o/"):
        return "/o"
    if head_path == f"/o/remote-view/{key}/stash":
        return back
    return f"/o/remote-view/{key}?job={n}"


def next_url(key, job):
    """끝 화면 뒤 주소(결정 15) — 앱 경로 또는 code-server 바깥 주소. 겹쳐 멈춘 되살리기는 보관한 편집(s10)."""
    if job.get("state") == "stopped_clash":
        return f"/o/remote-view/{key}/stash?clash={job.get('keep_no')}"
    path = job.get("path") or ""
    if path:
        import gitlog
        base = codeopen.local_base()
        if base and gitlog.dr is not None:
            return gitlog.dr.code_url(base, path_for(key), path, None)
    return f"/o/{slug(key)}"


def view_state(key):
    """/o 원격 보기 줄용 요약(결정 66·97·12)."""
    import fetchstate
    st = load(key)
    exists = bool(path_for(key)) and listed(key)
    h = head(key) if exists else ""
    cur, prev = st.get("cur"), st.get("prev")
    j = st.get("last_job")
    job = ({"no": j["no"], "state": j["state"], "branch": j.get("branch")}
           if isinstance(j, dict) and j.get("state") in ("run",) + WAITS else None)
    repo = _repo(key)
    return {"exists": exists, "cur": cur, "prev": prev, "head": h,
            "head_known": bool(cur and h and h == cur.get("sha")),
            "job": job, "failure": st.get("last_failure"),
            "keeps": len(_keep_refs(key)) if exists else 0,
            "prev_gone": fetchstate.gone(key, prev.get("branch")) if prev else None,
            "prev_ok": bool(prev and repo and _sha_ok(repo, prev.get("sha")))}


# ── 화면 ────────────────────────────────────────────────────────────────────

def _token():
    import auth
    return auth.page_token()


def _form(action, fields, label, cls, *, extra="", ic=""):
    """단추 하나짜리 POST 폼. 아이콘 이름은 `ic="이름"` 글자 그대로 넘긴다 — 폰트 부분집합의 이름 수집(`icon_scan`
    의 `ic=` 규칙)이 그 꼴만 읽는다. 다른 이름의 인자로 넘기면 다음 재생성에서 그 이름이 폰트에서 빠진다."""
    hidden = "".join(f'<input type="hidden" name="{ui.esc(k)}" value="{ui.esc(v)}">' for k, v in fields.items())
    mark = ui.icon(ic) + " " if ic else ""
    return (f'<form method="post" action="{ui.url(action)}" class="rvform"{extra}>'
            f'<input type="hidden" name="token" value="{ui.esc(_token())}">{hidden}'
            f'<button class="{cls}" type="submit">{mark}{ui.esc(label)}</button></form>')


def switch_form(key, branch, seen, back, *, label, path="", new_tab=False, primary=False, ic=""):
    """원격 보기를 바꾸는 단추 하나짜리 POST 폼(결정 15·91) — Task 6·8·9 가 단추를 이 함수로만 그린다."""
    fields = {"branch": branch, "seen": seen or "", "back": back or "/o"}
    if path:
        fields["path"] = path
    return _form(f"/o/remote-view/{key}/switch", fields, label, "btn sm" if primary else "btn sm quiet",
                 extra=' target="_blank"' if new_tab else "", ic=ic)


def _sec(s):
    t1 = s.get("t1") or time.time()
    return max(0, int(round(t1 - (s.get("t0") or t1))))


_STEP_ICON = {"done": "check_circle", "run": "progress_activity", "hold": "warning", "wait": "schedule",
              "fail": "report_problem"}


def _steps_html(j):
    rows, names = [], set()
    for s in j.get("steps") or []:
        names.add(s["name"])
        st = s.get("state")
        ic = ui.icon(_STEP_ICON.get(st, "schedule"))     # 도는 단계는 `ui.icon` 이 돌린다(이슈 #20252)
        el = f"{_sec(s)}초째" if st == "run" else (f"{_sec(s)}초" if st in ("done", "fail") else "")
        note = f" — {ui.esc(s['note'])}" if s.get("note") else ""
        rows.append(f'<li class="{ui.esc(st)}">{ic}<span>{ui.esc(s["name"])}{note}</span>'
                    f'<span class="grow"></span><span class="el">{el}</span></li>')
    if j.get("state") in ("run",) + WAITS:
        pend = [x for x in (j.get("plan") or []) if x not in names] + [STEP_OPEN]
        rows += [f'<li class="wait">{ui.icon("schedule")}<span>{ui.esc(x)}</span></li>' for x in pend]
    return f'<ol class="steps" aria-live="polite">{"".join(rows)}</ol>'


def _cur_label(key, st):
    cur = st.get("cur") or {}
    h = head(key)
    if not h:
        return "없음"
    if not cur or cur.get("sha") != h:
        return f"HEAD {h[:10]}"
    return _short(cur.get("branch"))


def _head_html(frm, to_short, sha, done):
    return (f'<div class="headmeta"><span>원격 보기</span><span>{ui.esc(frm or "없음")}</span>'
            f'{ui.icon("arrow_right_alt")}<span class="sr">에서</span><b>{ui.esc(to_short)}</b>'
            f'{f"<code>{ui.esc(sha[:10])}</code>" if sha else ""}'
            f'{"" if done else "<span class=" + chr(34) + "tag" + chr(34) + ">아직 안 바뀜</span>"}</div>')


def _status(kind, icon_name, inner, role="status"):
    return f'<div class="status {kind}" role="{role}">{ui.icon(icon_name)}<div>{inner}</div></div>'


def _unsaved(cur_short, to_text):
    return (f'<b>code-server 에서 원격 보기({ui.esc(cur_short)})에 저장하지 않은 편집이 있으면 먼저 저장한다.</b> '
            f'이 화면은 저장하지 않은 편집을 볼 수 없다. 바꾸면 code-server 에 열린 파일이 {ui.esc(to_text)} 의 '
            f'내용으로 바뀌고, 저장하지 않은 편집은 새 브랜치에 섞이거나 잃을 수 있다.')


def _file_rows(paths):
    out = []
    for pth in paths:
        d, _s, name = pth.rpartition("/")
        out.append(f'<div class="row wrap"><div class="row-main"><div class="row-name">{ui.esc(name)}</div>'
                   f'<div class="row-detail">{ui.esc(d + "/" if d else "")}</div></div></div>')
    return "".join(out)


def _job_html(key, st, j):
    """진행 조각 — 진행 화면 본문과 `job_json` 의 `html` 이 같은 함수다."""
    n, state, kind = j["no"], j["state"], j.get("kind")
    to_short = _short(j.get("branch"))
    target = j.get("target") or ""
    now_label = _cur_label(key, st)
    frm = j.get("from") or now_label
    base = f"/o/remote-view/{key}"
    jp = f"{base}/job/{n}"
    cancel_btn = _form(f"{base}/cancel", {"job": str(n)}, "취소", "btn sm ghost")
    as_is_btn = _form(f"{jp}/as-is", {}, f"바꾸지 않고 {now_label} 그대로 열기", "btn sm ghost")
    out = []
    if j.get("replaced"):
        r = j["replaced"]
        out.append(f'<p class="note">앞 요청({ui.esc(_short(r.get("branch")))})은 {ui.esc(r.get("note"))}.</p>')
    out.append(_head_html(frm, to_short, target, state in ("done", "opened_as_is")))
    if state not in ("old",):
        out.append(_steps_html(j))
    if state == "run":
        if j.get("phase") in ("fetch", "create"):
            out.append(f'<div class="btnrow">{cancel_btn}</div>')
            out.append('<p class="note">받기는 머지 큐와 함께 쓰는 것이라 끊지 않고 이 작업만 기다리기를 그만둔다. '
                       '처음 만들기를 취소하면 만들다 만 워크트리만 지운다.</p>')
        elif j.get("phase") == "switch":
            out.append('<p class="note">파일을 바꾸기 시작해 끝까지 간다(반쯤 바뀐 워크트리를 남기지 않는다). '
                       '취소 단추가 없는 까닭이다.</p>')
    elif state == "wait_confirm":
        files = j.get("dirty") or []
        cnt = int(j.get("dirty_n") or len(files))
        if kind == "restore":
            to_text, main_label = f"{to_short} 의 보관 때 커밋", f"{to_short} 로 바꾸고 되살리기"
        elif kind == "restore_here":
            to_text = f"{now_label} 에 보관한 편집을 얹은"
            main_label = f"지금 원격 보기({now_label}) 위에 되살리기"
        else:
            to_text, main_label = to_short, f"{to_short} 로 바꾸기"
        if files:
            inner = (f'<p><b>원격 보기({ui.esc(now_label)})에 고친 파일 {cnt}개가 있다.</b> 아직 아무것도 안 바꿨다.</p>'
                     '<p class="stamp">버리지 않는다. 보관하면 /o 원격 보기 아래 「보관한 편집」에서 되살린다. 센 것은 '
                     'git 이 아는 고친 파일과 새 파일이다(무시 목록의 빌드 산출물은 세지 않고 그대로 남는다).</p>'
                     f'<p class="stamp">{_unsaved(now_label, to_text)}</p>')
            out.append(_status("warn", "warning", inner, "alert"))
            out.append(_file_rows(files))
            main = _form(f"{jp}/go", {"stash": "1", "to": "branch" if kind == "restore" else ""},
                         f"보관하고 {main_label}", "btn sm", ic="inventory_2")
        else:
            inner = (f'<p>{_unsaved(now_label, to_text)}</p>'
                     '<p class="stamp">git 이 아는 고친 파일은 없다(방금 셌다). 저장해서 고친 파일이 생기면 아래 단추를 '
                     '누를 때 다시 세어, 보관할지 한 번 더 묻는다. 아직 아무것도 안 바꿨다.</p>')
            out.append(_status("warn", "warning", inner, "alert"))
            main = _form(f"{jp}/go", {"stash": "0", "to": {"restore": "branch", "restore_here": "here"}.get(kind, "")},
                         main_label, "btn sm", ic="restore" if kind == "restore" else "")
        out.append(f'<div class="btnrow">{main}{as_is_btn}{cancel_btn}</div>')
    elif state == "wait_offline":
        repo = _repo(key) or ""
        info = _commit_facts(key, repo, j.get("branch"))
        inner = (f'<p><b>origin 에 못 닿았다 — 아직 안 바꿨다.</b> {info}</p>'
                 '<p class="stamp">그 뒤에 올라온 커밋이 있는지는 모른다. 알림의 커밋이 이보다 늦으면 여기엔 없다. '
                 '받아 둔 커밋을 고르면 이 작업이 이어서 판정하고, 파일이 바뀌면 바꾸기 전 확인에서 한 번 더 묻는다.</p>'
                 + (f'<p class="stamp">git 이 남긴 말: {ui.esc(j["err"])}</p>' if j.get("err") else ""))
        out.append(_status("warn", "warning", inner, "alert"))
        out.append(f'<div class="btnrow">{_form(f"{jp}/resume", {}, "받아 둔 커밋으로 이어 가기", "btn sm")}'
                   f'{_form(f"{jp}/refetch", {}, "다시 받아 보기", "btn sm ghost", ic="refresh")}'
                   f'{cancel_btn}</div>')
    elif state == "failed":
        out.append(_fail_html(key, j, now_label))
    elif state == "done":
        out.append(_done_html(key, j))
    elif state == "opened_as_is":
        out.append(_status("ok", "check_circle", f'<p><b>바꾸지 않고 열었다 — 원격 보기는 그대로 '
                                                  f'{ui.esc(now_label)} 다.</b></p>'))
    elif state == "cancelled":
        note = j.get("note") or ""
        lead = (f"취소됨 — {note}" if note == "콘솔이 다시 켜졌다"
                else f"취소했다 — 원격 보기는 그대로 {now_label} 다.")
        extra = "" if note == "콘솔이 다시 켜졌다" else (f" {note}." if note else " 기다리던 것만 그만뒀다.")
        out.append(_status("ok", "check_circle", f'<p><b>{ui.esc(lead)}</b>{ui.esc(extra)}</p>'))
        back = j.get("back") or ""
        link = back if back and not back.startswith("/o") else ""
        if link:
            out.append(f'<div class="btnrow"><a class="btn sm ghost" href="{ui.esc(ui.addr(link))}">'
                       f'{ui.esc(to_short)} 변경 화면으로</a></div>')
        else:
            out.append(f'<div class="btnrow"><a class="btn sm ghost" href="{ui.url("/o")}">/o 로</a></div>')
    elif state == "unknown":
        out.append(_status("warn", "warning", f'<p><b>{ui.esc(j.get("note") or "결과를 모른다")}</b></p>'))
    elif state == "stopped_clash":
        why = j.get("clash_why")
        lead = "되살리지 않았다 — 고친 파일이 있다." if why == "dirty" else "되살리지 못했다 — 겹친다."
        out.append(_status("bad", "report_problem",
                           f'<p><b>{lead}</b> 아무것도 안 바꿨고 보관은 그대로다.</p>', "alert"))
        out.append(f'<p><a href="{ui.esc(ui.addr(next_url(key, j)))}">보관한 편집으로</a></p>')
    return "".join(out)


def _commit_facts(key, repo, branch):
    """s4 — 받아 둔 끝 커밋의 sha · 작성자 · 커밋 시각 · 받은 시각."""
    import remotebranch
    sha = _tip(repo, branch) if repo else ""
    if not sha:
        return "이 장비에 받아 둔 끝 커밋이 없다."
    rc, out, _e = _run(repo, "log", "-1", "--format=%an%x1f%cI", sha)
    who, _s, at = out.strip().partition("\x1f") if rc == 0 else ("", "", "")
    got = remotebranch.fetched_at(dict(config.merge_repo(key) or {}, key=key), branch) or ""
    tail = f" · 받음 {ui.esc(remotebranch.when(got))}" if got else ""
    return (f'이 장비에 받아 둔 끝 커밋은 <code>{ui.esc(sha[:10])}</code> · {ui.esc(who)} · '
            f'커밋 {ui.esc(remotebranch.when(at))}{tail} 이다.')


_WHY_TEXT = {"lock": "잠금 파일이 남아 git 이 이 워크트리를 못 쓴다.",
             "network": "origin 에 닿지 못했다(네트워크).",
             "disk": "디스크에 자리가 없다."}


def _fail_html(key, j, now_label):
    gone = "만들지 않았다" if not j.get("from") and now_label == "없음" else f"그대로 {now_label} 다"
    parts = [f'<p><b>바꾸지 못했다 — 원격 보기는 {ui.esc(gone)}.</b></p>']
    why = j.get("why") or ""
    if why in _WHY_TEXT:
        parts.append(f"<p>{_WHY_TEXT[why]}</p>")
    info = j.get("lock") or {}
    if why == "lock" and info:
        run = "있음 — 그 git 이 끝나기를 기다린다" if info.get("running") else "없음(콘솔이 방금 살폈다)"
        parts.append(f'<dl class="facts"><dt>잠금 파일</dt><dd><code>{ui.esc(info.get("path"))}</code></dd>'
                     f'<dt>만든 때</dt><dd>{ui.esc(_when(info.get("mtime")))} — {int(info.get("age_min") or 0)}분 전</dd>'
                     f'<dt>이 워크트리에서 실행 중인 git</dt><dd>{run}</dd></dl>')
        if info.get("cmd"):
            parts.append('<p>실행 중인 git 이 없는데 잠금 파일이 남았다면 앞선 git 이 비정상으로 끝난 것이다. 지울지는 '
                         '사람이 판단한다 — 이 화면은 지우지 않는다. 지운다면 터미널에서:</p>'
                         f'<div class="cmd"><code>{ui.esc(info["cmd"])}</code>'
                         f'<button class="btn sm ghost" type="button" data-copy="{ui.esc(info["cmd"])}" '
                         'title="명령을 클립보드에 담는다 — 실행하지 않는다">명령 복사</button></div>')
    else:
        parts.append(f'<p>{ui.esc(_short(j.get("branch")))} 로 바꾸려다 멈췄다. 다시 해 보거나 /o 에서 다른 것을 고른다.</p>')
    if j.get("err"):
        parts.append(f'<p class="stamp">git 이 남긴 말: {ui.esc(j["err"])}</p>')
    retry = ""
    if j.get("kind") in ("switch", "back") and j.get("branch"):
        retry = switch_form(key, j["branch"], j.get("target") or "", j.get("back") or "/o", label="다시 해 보기",
                            path=j.get("path") or "", ic="refresh")
    back = j.get("back") or "/o"
    return (_status("bad", "report_problem", "".join(parts), "alert")
            + f'<div class="btnrow">{retry}<a class="btn sm ghost" href="{ui.esc(ui.addr(back))}">돌아가기</a></div>')


def _when(raw):
    import remotebranch
    return remotebranch.when(raw or "")


def _done_html(key, j):
    short, sha = _short(j.get("branch")), (j.get("result") or "")[:10]
    if j.get("kind") in ("restore", "restore_here"):
        lead = f'되살렸다 — {ui.esc(short)} <code>{ui.esc(sha)}</code> 에 {int(j.get("restored") or 0)}파일.'
        tail = "그 묶음은 보관한 편집에서 빠졌다."
    elif j.get("same"):
        lead = f'바꾸지 않았다 — 원격 보기는 이미 {ui.esc(short)} <code>{ui.esc(sha)}</code> 다.'
        tail = ""
    else:
        lead = f'바꿨다 — {ui.esc(short)} <code>{ui.esc(sha)}</code>.'
        tail = "되돌리려면 /o 원격 보기 줄의 「직전으로」."
    ahead = int(j.get("ahead") or 0)
    more = f"누를 때 본 커밋 뒤로 커밋 {ahead}개가 더 왔다 — 그것까지 연다. " if ahead else ""
    if j.get("kept"):
        more += f"고친 파일은 보관했다(묶음 {int(j['kept'])}). "
    return _status("ok", "check_circle",
                   f'<p><b>{lead}</b> code-server 로 넘어간다.</p>'
                   f'<p class="stamp">{more}넘어가지 않으면 <a href="{ui.esc(ui.addr(next_url(key, j)))}">여기</a>. {tail}</p>')


def _old_html(key, st):
    return (f'<p>지난 작업이다 — 원격 보기는 지금 {ui.esc(_cur_label(key, st))}.</p>'
            f'<p><a href="{ui.url("/o")}">/o 로</a></p>')


_REDIRECTS = ("done", "stopped_clash")


def job_json(key, n):
    """GET `/o/remote-view/<키>/job/<n>` 몸 — (code, dict). 지난 번호는 200 과 `state="old"`."""
    if not path_for(key):
        return 404, {"error": "모르는 저장소"}
    st = load(key)
    j = st.get("last_job")
    if not isinstance(j, dict) or not isinstance(n, int) or n < 1 or n > int(j.get("no") or 0):
        return 404, {"error": "모르는 작업"}
    if n < j["no"]:
        return 200, {"state": "old", "steps": [], "html": _old_html(key, st), "next": ""}
    steps = [{"name": s["name"], "state": s.get("state"), "sec": _sec(s)} for s in j.get("steps") or []]
    nxt = ui.addr(next_url(key, j)) if j["state"] in _REDIRECTS else ""
    return 200, {"state": j["state"], "steps": steps, "html": _job_html(key, st, j), "next": nxt}


_STYLE = ('<style>.rvjob .steps{list-style:none;padding:0;margin:8px 0}'
          '.rvjob .steps li{display:flex;align-items:center;gap:8px;min-height:32px}'
          '.rvjob .steps li.wait{opacity:.6}.rvjob .steps .grow,.rvjob .grow,.rvstash .grow{flex:1}'
          '.rvjob .headmeta,.rvstash .headmeta{display:flex;flex-wrap:wrap;align-items:center;gap:6px}'
          '.rvjob .sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}'
          '.rvjob .btnrow,.rvstash .btnrow{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0}'
          '.rvjob .rvform,.rvstash .rvform{display:inline}'
          '.rvjob .cmd{display:flex;flex-wrap:wrap;gap:8px;align-items:center}'
          '.rvjob .cmd code,.rvjob .facts code{overflow-wrap:anywhere}'
          # 상태 상자·도장 글·폭(spec 5.9 「늘 색·아이콘·글」, 시안 index.html 108~124·162·216행). 색은 셸 토큰만 쓴다 —
          # 다크는 shell.css 가 토큰을 바꿔 따라온다. 이 `<style>` 은 진행·보관 두 화면에만 실리므로 `.status` 를
          # 좁히지 않는다(카드 위 「이미 바꾸는 중」 상자는 카드 밖이다).
          # 넓은 화면에선 셸의 본문 칼럼 규칙(`body > *:not(nav)…` 특이도 0,10,2)이 `.narrow` 의 폭을 덮는다 —
          # 넓은 판 화면처럼 `--colcap` 을 body 에서 다시 준다(shell.css `body:has(.gwrap)` 꼴, 1280px 실측 984→760).
          '.narrow{max-width:760px;margin-left:auto;margin-right:auto}'
          'body:has(.rvjob),body:has(.rvstash){--colcap:760px}'
          '.status{display:flex;align-items:flex-start;gap:12px;padding:12px 16px;margin:8px 0;'
          'border:1px solid var(--border);border-radius:8px;background:var(--surface-2)}'
          '.status.ok{background:var(--ok-bg)}.status.warn{background:var(--warn-bg)}'
          '.status.bad{background:var(--danger-bg)}'
          '.status>.msr{flex:none;margin-top:2px}.status.ok>.msr{color:var(--ok)}'
          '.status.warn>.msr{color:var(--warn)}.status.bad>.msr{color:var(--danger)}'
          '.status>div{flex:1;min-width:0}.status p{margin:0}'
          '.status>div>p+p,.status>div>p+dl,.status>div>dl+p,.status>div>p+div{margin-top:8px}'
          '.status p code{overflow-wrap:anywhere}'
          '.rvjob .stamp,.rvstash .stamp{color:var(--muted);font-size:calc(13px * var(--uz, 1));margin:6px 0}'
          '.rvjob .note,.rvstash .note{color:var(--muted);font-size:calc(13px * var(--uz, 1));line-height:calc(20px * var(--uz, 1));margin:8px 0}'
          '.rvjob .note b,.rvstash .note b{color:var(--text)}'
          '.rvjob .headmeta,.rvstash .headmeta{color:var(--muted);font-size:calc(13px * var(--uz, 1));margin-bottom:4px}'
          '.rvjob .headmeta b,.rvstash .headmeta b{color:var(--text);font-size:calc(15px * var(--uz, 1));font-weight:600}'
          '.rvjob .tag{display:inline-block;padding:0 8px;border-radius:999px;font-size:calc(12px * var(--uz, 1));font-weight:600;'
          'line-height:calc(20px * var(--uz, 1));background:var(--surface-2);color:var(--muted);white-space:nowrap}'
          '.rvjob .steps .el{color:var(--muted);font-weight:400;font-size:calc(13px * var(--uz, 1));font-variant-numeric:tabular-nums}'
          '.rvjob .steps li.run{font-weight:600}.rvjob .steps li.run>.msr{color:var(--accent)}'
          '.rvjob .steps li.done>.msr{color:var(--ok)}.rvjob .steps li.hold>.msr{color:var(--warn)}'
          '.rvjob .steps li.fail>.msr{color:var(--danger)}'
          '.rvjob .facts{display:grid;grid-template-columns:fit-content(40%) minmax(0,1fr);gap:4px 12px;margin:8px 0;'
          'font-size:calc(13px * var(--uz, 1))}.rvjob .facts dt{color:var(--muted)}.rvjob .facts dd{margin:0;overflow-wrap:anywhere}'
          '.rvstash .sect{display:flex;flex-wrap:wrap;align-items:center;gap:8px;min-height:32px;margin-top:12px;'
          'padding:4px 12px;color:var(--muted);font-size:calc(13px * var(--uz, 1));background:var(--surface-2);border-radius:6px}'
          '.rvstash .sect .grow{flex:1}.rvstash .sect .right{font-variant-numeric:tabular-nums;white-space:nowrap}'
          '</style>')


def render_progress(key, n, *, busy="", go=False):
    """진행 화면 한 장(`/o/remote-view/<키>?job=<n>`). 다시 읽어도 작업을 만들지 않는다."""
    import remotebranch
    code, obj = job_json(key, n)
    if code != 200:
        return 404, ui.not_found_page(f"/o/remote-view/{key}")
    st = load(key)
    j = st.get("last_job") or {}
    top = ""
    if busy and obj["state"] == "run" and remotebranch._LISTABLE_RE.match(busy) and busy != j.get("branch"):
        top = _status("warn", "progress_activity",
                      f'<p><b>원격 보기를 이미 바꾸는 중이었다 — {ui.esc(_short(j.get("branch")))} 로. '
                      f'이 요청({ui.esc(_short(busy))})은 받지 않았다</b>. 아래는 그 진행이다. 끝난 뒤 다시 누른다.</p>')
        top = f'<div class="narrow">{top}</div>'
    nxt = obj.get("next") or ""
    box = (f'<div class="card narrow rvjob" data-rvjob="{ui.url(f"/o/remote-view/{key}/job/{n}")}" '
           f'data-poll-ms="{_poll_ms()}" data-hold-ms="{_hold_ms()}" data-err-max="{_err_max()}" '
           f'data-state="{ui.esc(obj["state"])}" '
           f'data-next="{ui.esc(nxt)}" data-go="{1 if go else 0}">{obj["html"]}</div>')
    body = top + box + _STYLE + f"<script>{ui.RVJOB_JS}</script>"
    return 200, ui.page("원격 보기 바꾸기", body, active="/o")


def _poll_ms():
    import remotebranch
    return remotebranch.POLL_MS


def _hold_ms():
    import remotebranch
    return remotebranch.DONE_HOLD_MS


def _err_max():
    import remotebranch
    return remotebranch.POLL_ERR_MAX


def render_stash(key, clash=""):
    """보관한 편집(s9·s10) — 묶음 새것부터, 되살리기 둘, 바뀐 줄 보기, 지우기(`confirm()`)."""
    if not path_for(key):
        return 404, ui.not_found_page(f"/o/remote-view/{key}/stash")
    st = load(key)
    now_label = _cur_label(key, st)
    ks = keeps(key)
    j = st.get("last_job") or {}
    out = [f'<div class="headmeta"><b>보관한 편집</b><span>· {ui.esc(key)} 원격 보기</span>'
           f'<span>· {len(ks)}묶음, 새것부터</span></div>']
    if clash.isdigit() and j.get("state") == "stopped_clash" and str(j.get("keep_no")) == clash:
        if j.get("clash_why") == "dirty":
            out.append(_status("bad", "report_problem",
                               f'<p><b>되살리지 않았다 — 고친 파일이 있다.</b> 지금 원격 보기({ui.esc(now_label)})에 '
                               '고친 파일이 있어 그 위에 얹지 않았다. 아무것도 안 바꿨고 보관은 그대로다.</p>', "alert"))
        else:
            out.append(_status("bad", "report_problem",
                               f'<p><b>되살리지 못했다 — 겹친다.</b> 지금 원격 보기({ui.esc(now_label)})에 얹으면 '
                               '충돌한다. 먼저 확인했으므로 아무것도 안 바꿨고 보관은 그대로다.</p>'
                               '<p class="stamp">기본 길(「… 로 바꾸고 되살리기」)은 보관할 때의 커밋 위에 얹으므로 '
                               '겹치지 않는다.</p>', "alert"))
    if not ks:
        out.append(f'<p>보관한 편집이 없다.</p><p><a href="{ui.url("/o")}">/o 로</a></p>')
    else:
        out.append('<p class="note">원격 보기를 바꿀 때 보관한 것이다. 보관한 브랜치의 그때 끝 커밋으로 바꾸며 되살리는 것이 '
                   '기본이고, 지금 원격 보기 위에 얹을 수도 있다. 겹치는지는 바꾸기 전에 먼저 보고, 겹치면 아무것도 '
                   '안 바꾼다. 되살리면 그 묶음은 목록에서 빠진다.</p>')
    sp = f"/o/remote-view/{key}/stash"
    for k in ks:
        b = _short(k.branch) or "(브랜치 모름)"
        confirm = json.dumps(f"{b} 에서 보관한 {len(k.files)}파일을 지운다. 되돌릴 수 없다", ensure_ascii=False)
        out.append(f'<div class="sect">{ui.esc(b)} 에서 · {ui.esc(_when(k.at))} <span class="grow"></span>'
                   f'<span class="right">고친 파일 {len(k.files)}개</span></div>')
        out.append(_file_rows(k.files))
        out.append('<div class="btnrow">'
                   + _form(f"{sp}/{k.n}/restore", {"to": "branch", "back": sp}, f"{b} 로 바꾸고 되살리기", "btn sm",
                           ic="restore")
                   + _form(f"{sp}/{k.n}/restore", {"to": "here", "back": sp},
                           f"지금 원격 보기({now_label}) 위에 되살리기", "btn sm ghost")
                   + f'<a class="btn sm ghost" href="{ui.url(f"/git/{key}/{k.base}..{k.sha}")}">'
                     f'{ui.icon("difference")} 바뀐 줄 보기</a></div>'
                   + '<div class="btnrow"><span class="grow"></span>'
                   + _form(f"{sp}/{k.n}/drop", {}, "이 묶음 지우기", "btn sm danger",
                           extra=f' onsubmit="return confirm({ui.esc(confirm)})"', ic="delete")
                   + '</div>')
    body = f'<div class="card narrow rvstash">{"".join(out)}</div>' + _STYLE
    return 200, ui.page("보관한 편집", body, active="/o")


# ── 주소 몸(console 이 부른다) ───────────────────────────────────────────────

def handle_get(rest, q):
    """GET `/o/remote-view/<rest>` — (code, "html"|"json", 몸). 팀 모드 404 는 console 이 먼저 닫는다."""
    first = lambda k: (q.get(k) or [""])[0]  # noqa: E731
    parts = rest.split("/")
    key = parts[0]
    if not path_for(key):
        return 404, "html", ui.not_found_page(f"/o/remote-view/{rest}")
    if len(parts) == 1:
        raw = first("job")
        if not raw.isdigit():
            return 404, "html", ui.not_found_page(f"/o/remote-view/{rest}")
        code, page = render_progress(key, int(raw), busy=first("busy"), go=first("go") == "1")
        return code, "html", page
    if len(parts) == 3 and parts[1] == "job" and parts[2].isdigit():
        code, obj = job_json(key, int(parts[2]))
        return code, "json", obj
    if parts[1:] == ["stash"]:
        code, page = render_stash(key, first("clash"))
        return code, "html", page
    return 404, "html", ui.not_found_page(f"/o/remote-view/{rest}")


def handle_post(rest, form):
    """POST `/o/remote-view/<rest>` — (code, Location 앱 경로 또는 글). 토큰·팀 모드는 console 이 먼저 잰다."""
    import auth
    first = lambda k: (form.get(k) or [""])[0]  # noqa: E731
    parts = rest.split("/")
    key = parts[0]
    if not path_for(key):
        return 404, "모르는 저장소다"
    raw_back = first("back")
    back = raw_back if raw_back and auth.safe_next(raw_back) == raw_back else "/o"
    tail = parts[1:]
    prog = lambda n: f"/o/remote-view/{key}?job={n}&go=1"  # noqa: E731
    try:
        if tail == ["switch"]:
            branch = first("branch")
            if branch and not branch.startswith("origin/"):
                branch = "origin/" + branch
            prev = load(key).get("prev") or {}
            kind = "back" if branch and branch == prev.get("branch") else "switch"
            n, msg = start_switch(key, branch, first("seen"), back, path=first("path"), kind=kind)
            if msg:
                return 303, f"/o/remote-view/{key}?job={n}&busy={_quote(branch)}"
            return 303, prog(n)
        if tail == ["cancel"]:
            raw = first("job")
            if not raw.isdigit():
                return 404, "모르는 작업이다"
            return 303, cancel(key, int(raw))
        if len(tail) == 3 and tail[0] == "job" and tail[1].isdigit():
            n, act = int(tail[1]), tail[2]
            if act == "go":
                go(key, n, first("stash") in ("1", "on", "true"), to=first("to"))
                return 303, prog(n)
            if act in ("resume", "refetch"):
                (resume if act == "resume" else refetch)(key, n)
                return 303, prog(n)
            if act == "as-is":
                return 303, as_is(key, n)
            return 404, "모르는 동작이다"
        if len(tail) == 3 and tail[0] == "stash" and tail[1].isdigit():
            kn, act = int(tail[1]), tail[2]
            if kn not in _keep_refs(key):
                return 404, f"보관 묶음 {kn} 이 없다"
            if act == "restore":
                to = first("to")
                if to not in ("branch", "here"):
                    return 400, "to 는 branch·here 다"
                return 303, prog(start_restore(key, kn, to, back))
            if act == "drop":
                drop(key, kn)
                return 303, f"/o/remote-view/{key}/stash"
            return 404, "모르는 동작이다"
    except NotFound as e:
        return 404, str(e)
    except ValueError as e:
        return 400, str(e)
    except RemoteViewError as e:
        return 409, str(e)
    return 404, "없는 주소다"


def _quote(v):
    import urllib.parse
    return urllib.parse.quote(v, safe="")
