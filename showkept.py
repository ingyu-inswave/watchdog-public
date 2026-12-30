"""지워진 폴더·파일 등록을 깃에서 되살린다(이슈 #20827) — 머지 뒤 워크트리가 지워져도 결정 카드와 리포트의 시안 주소(`/show/<열쇠>/`)가 열리게.

시안은 거의 다 커밋돼 있어, 워크트리가 지워져도 그 폴더는 저장소에 남는다. `find(target, kind)` 이 등록한 경로를 저장소 안 경로로 바꾸고, 그 폴더가 든
커밋에서 파일을 꺼내 보관 자리(`ROOT/<대상의 해시>/…`)에 둔다. 돌려주는 것은 보통 폴더라 `showreg` 의 막이(비밀 이름·링크·경로 가둠), 목록, md, mp4,
공유가 그대로 선다. 보관 자리는 언제 지워도 다시 꺼낸다.

- 워크트리 아래였던 것만 되살린다. 본 체크아웃이나 살아 있는 워크트리에서 지운 것은 일부러 지운 것이라 그대로 닫힌다.
- 되살리는 것은 그 워크트리의 마지막 상태다 — 이름이 같은 가지의 끝, 가지가 없으면 그 가지를 합친 머지의 둘째 부모(`_tip`). 거기 없는 파일은
  작업자가 지운 것이라 안 나온다. 가지를 못 찾으면 등록하고 마지막으로 연 때까지의 커밋으로 고른다(`_by_time`) — 뒤에 다른 일이 고친 판을
  그때 본 것처럼 내지 않는다. 커밋하지 않은 파일은 없다.
- 보통 파일만 꺼낸다(링크·서브모듈은 뺀다). `MAX_BYTES`·`MAX_FILES` 를 넘으면 되살리지 않는다.
- 못 찾은 대상은 `MISS_SEC` 동안 다시 묻지 않는다(문서 하나가 딸린 파일마다 부른다).
"""
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime

import config
import wdhome

ROOT = wdhome.path("cache", "show-kept")
MAX_BYTES = 64 * 1024 * 1024
MAX_FILES = 3000
MISS_SEC = 60
KEEP_SEC = 30 * 86400           # 이만큼 안 연 것은 다음에 꺼낼 때 지운다
GIT_SEC = 20
_WORKTREES = ((".claude", "worktrees"), (".worktrees",))

READ_SEC = 60                   # 파일을 꺼내는 git 하나의 시한
AFTER_SEC = 3600                # 등록하고 나서 커밋하는 일이 있어, 마지막으로 연 때 뒤로 이만큼까지는 그때 것으로 본다

_locks = [threading.Lock() for _ in range(16)]      # 대상마다 하나(해시로 나눈다) — 한 대상의 느린 git 이 다른 시안을 막지 않는다
_miss = {}                      # 대상 → 다시 물어도 되는 때(monotonic)


def inside(path):
    """`path` 가 보관 자리 아래인가 — `showreg.file_sibling` 이 옆 파일을 열어도 되는지 가른다."""
    return os.path.realpath(path).startswith(os.path.realpath(ROOT) + os.sep)


def in_repo(target):
    """등록한 경로 → `(저장소 경로, 워크트리 이름, 저장소 안 경로)`, 등록된 저장소의 워크트리 아래가 아니거나 워크트리 뿌리면 None."""
    for spec in list(config.MERGE_REPOS.values()):
        path = (spec or {}).get("path")
        if not path:
            continue
        repo = os.path.realpath(os.path.expanduser(path))
        if not target.startswith(repo + os.sep):
            continue
        parts = target[len(repo) + 1:].split("/")
        for head in _WORKTREES:
            if tuple(parts[:len(head)]) == head and len(parts) > len(head) + 1:
                name, parts = parts[len(head)], parts[len(head) + 1:]
                if any(p in ("", ".", "..") or p.lower() == ".git" for p in (name, *parts)):
                    return None
                return repo, name, "/".join(parts)
        return None
    return None


def _git(repo, *args, **kw):
    return subprocess.run(["git", "-C", repo, *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=GIT_SEC, check=True, **kw).stdout


def _has(repo, sha, rel):
    try:
        _git(repo, "cat-file", "-e", f"{sha}:{rel}")
        return True
    except subprocess.CalledProcessError:
        return False


def _tip(repo, name):
    """워크트리 `name` 의 마지막 커밋 — 이름이 같은 가지의 끝, 없으면 그 가지를 합친 머지의 둘째 부모. 못 찾으면 ''."""
    for ref in (f"worktree-{name}", name):
        try:
            return _git(repo, "rev-parse", "--verify", f"refs/heads/{ref}^{{commit}}").decode().strip()
        except subprocess.CalledProcessError:
            continue
    parents = _git(repo, "log", "--all", "--merges", "-1", "-E", "--format=%P",
                   f"--grep=(머지: |/|')(worktree-)?{re.escape(name)}( |'|$)").decode().split()
    return parents[1] if len(parents) > 1 else ""


def _by_time(repo, rel, until):
    """`rel` 을 `until`(epoch) 까지 마지막으로 건드린 커밋, 그런 것이 없으면 그 뒤의 첫 커밋. 그것이 통째로 지운 커밋이면 '' — 일부러
    내린 것일 수 있다. 경로는 글자 그대로 견준다(`:(literal)` — 이름 속 `*` 나 `[` 를 무늬로 읽지 않는다)."""
    rows = [x.split() for x in _git(repo, "log", "--all", "--format=%ct %H", "--", f":(literal){rel}").decode().splitlines()]
    rows.sort(key=lambda r: -int(r[0]))
    sha = next((r[1] for r in rows if int(r[0]) <= until), rows[-1][1] if rows else "")
    return sha if sha and _has(repo, sha, rel) else ""


def _commit(repo, name, rel, until):
    """`rel` 을 꺼낼 커밋 — 없으면 ''."""
    tip = _tip(repo, name)
    if tip:
        return tip if _has(repo, tip, rel) else ""
    return _by_time(repo, rel, until)


def _files(repo, sha, rel):
    """`rel` 과 그 아래 보통 파일 → `[(blob, 저장소 안 경로)]`. 너무 크면 None."""
    out, total = [], 0
    for line in _git(repo, "ls-tree", "-r", "-l", "-z", "--full-tree", sha, "--", f":(literal){rel}").split(b"\0"):
        if not line:
            continue
        meta, _tab, name = line.partition(b"\t")
        mode, _type, blob, size = meta.split()
        if mode not in (b"100644", b"100755"):
            continue
        total += int(size)
        out.append((blob, os.fsdecode(name)))
        if total > MAX_BYTES or len(out) > MAX_FILES:
            return None
    return out


def _write(repo, files, dest):
    """`files` 를 `dest/<저장소 안 경로>` 에 쓴다. 권한은 0644·0755 로 못 박는다 — 남이 못 읽는 것은 `fileview` 가 비밀로 본다."""
    p = subprocess.Popen(["git", "-C", repo, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    timer = threading.Timer(READ_SEC, p.kill)       # 읽기에는 시한이 없다 — 죽이면 아래 읽기가 끊겨 되살리기가 진다
    timer.start()
    try:
        for blob, name in files:
            p.stdin.write(blob + b"\n")
            p.stdin.flush()
            size = int(p.stdout.readline().split()[2])
            data = p.stdout.read(size + 1)[:size]
            if len(data) != size:
                raise ValueError("git 이 중간에 끊겼다")
            path = os.path.join(dest, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
            os.chmod(path, 0o644)
        p.stdin.close()
        p.wait(GIT_SEC)
    finally:
        timer.cancel()
        if p.poll() is None:
            p.kill()
            p.wait()
        p.stdout.close()
    for d, _dirs, _names in os.walk(dest):
        os.chmod(d, 0o755)


def _sweep(now):
    for name in os.listdir(ROOT):
        d = os.path.join(ROOT, name)
        try:
            if now - os.stat(d).st_mtime > KEEP_SEC:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue


def _restore(target, kind, box, until):
    got = in_repo(target)
    if got is None:
        return False
    repo, name, rel = got
    sha = _commit(repo, name, rel, until)
    if not sha:
        return False
    # 파일은 옆 파일(그림·css)까지 — 폴더가 저장소 뿌리거나 너무 크면 그 파일만
    up = os.path.dirname(rel) if kind == "file" else ""
    files = (_files(repo, sha, up) if up else None) or _files(repo, sha, rel)
    if not files:
        return False
    os.makedirs(ROOT, exist_ok=True)
    now = time.time()
    _sweep(now)
    tmp = tempfile.mkdtemp(prefix=".new-", dir=ROOT)
    try:
        _write(repo, files, tmp)
        os.rename(tmp, box)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return True


def last_seen(row):
    """그 워크트리에서 통째로 지우고 커밋한 등록의 마지막 모습 → `(저장소 키, 커밋, 저장소 안 경로)`, 아니면 None. 되살려 내지는 않는다 — 공유한 손님에게도
    나간다. 주인이 볼 실패 화면이 `/code` 의 그 커밋을 대신 볼 자리로 건다(시안을 졸업 때 지우는 일이 있다)."""
    got = in_repo(row.get("target") or "")
    if got is None:
        return None
    repo, name, rel = got
    try:
        tip = _tip(repo, name)
        if not tip or _has(repo, tip, rel):
            return None
        sha = _git(repo, "log", "-1", "--format=%H", tip, "--", f":(literal){rel}").decode().strip()
        sha = sha and _git(repo, "rev-parse", "--verify", f"{sha}^").decode().strip()
        if not sha or not _has(repo, sha, rel):
            return None
        page = rel + "/index.html" if row.get("kind") == "folder" and _has(repo, sha, rel + "/index.html") else rel
    except (OSError, subprocess.SubprocessError):
        return None
    key = next((k for k, s in config.MERGE_REPOS.items() if (s or {}).get("path") and os.path.realpath(os.path.expanduser(s["path"])) == repo), "")
    return (key, sha, page) if key else None


def _until(row):
    """행의 등록한 때와 마지막으로 연 때 가운데 늦은 것 + `AFTER_SEC`(epoch). 못 읽으면 지금이다."""
    got = []
    for k in ("created", "last_opened"):
        try:
            got.append(datetime.fromisoformat(row.get(k) or "").timestamp())
        except ValueError:
            continue
    return max(got) + AFTER_SEC if got else time.time()


def find(row):
    """지워진 등록(`show` 행 — `target` 은 실제 경로)을 되살린 경로, 못 하면 None."""
    target, kind = row.get("target") or "", row.get("kind")
    got = in_repo(target)
    if got is None:
        return None
    mark = hashlib.sha256(target.encode()).hexdigest()
    box = os.path.join(os.path.realpath(ROOT), mark[:24])
    path = os.path.join(box, got[2])
    want = os.path.isdir if kind == "folder" else os.path.isfile
    if not want(path):                      # 이미 꺼낸 것은 자물쇠를 안 지난다
        with _locks[int(mark[:2], 16) % len(_locks)]:
            if not want(path):
                if _miss.get(target, 0) > time.monotonic():
                    return None
                try:
                    done = not os.path.exists(box) and _restore(target, kind, box, _until(row))
                except (OSError, ValueError, IndexError, subprocess.SubprocessError):
                    done = False
                if not done or not want(path):
                    _miss[target] = time.monotonic() + MISS_SEC
                    return None
    try:
        if time.time() - os.stat(box).st_mtime > 86400:
            os.utime(box)                   # 쓰는 것은 남긴다
    except OSError:
        pass
    return path
