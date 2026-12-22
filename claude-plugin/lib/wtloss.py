"""워크트리를 지우면 무엇을 잃나 — git 으로 잰다(이슈 #20613).

삭제 훅(`hooks/worktree-archive-guard.py`)과 백업 CLI(관제소 `worktree_archive.py` main)가 같이 쓴다. 두 곳이 다른
잣대를 쓰면 훅이 막은 것을 백업이 안 담거나, 백업에 없는 것을 훅이 통과시킨다.

`git worktree remove` 뒤에 어디에도 안 남는 것은 다섯이다.

- 커밋 안 한 변경(스테이지 포함)
- 무시되지 않은 새 파일
- 무시되는 파일 가운데 다시 못 만드는 것 — 인계문, 작업 장부, 시험 산출물(`kept_ignored`)
- 어느 브랜치·원격 브랜치·태그에서도 안 닿는 HEAD 커밋
- 진행 중인 병합·리베이스 같은 작업 상태

브랜치 워크트리의 커밋은 잃지 않는다 — 삭제는 브랜치를 건드리지 않는다. 다만 같은 명령이 브랜치까지 강제로 지우면
(`force_deletes_branch`) base 브랜치나 원격 브랜치에 있어야 한다.

세지 않는 것: 심볼릭 링크(내용은 밖에 산다 — `worktree_archive.dirty_reason` 과 같은 규칙), 이미 떠난 커밋(워크트리
reflog 에만 남은 amend·reset 전 커밋).

하나라도 못 재면 `Unmeasured` 를 던진다. 부르는 쪽은 그것을 「잃을 것이 있다」로 다룬다.
"""
import filecmp
import os
import re
import subprocess
import time

# 무시되는 파일 가운데 잃어도 되는 것 — 다시 만들면 그대로 나오는 것만 적는다. 목록에 없는 이름은 잃을 것으로 본다.
REGEN_DIRS = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules",
                        "build", ".gradle", ".kotlin"})
# `config_runtime.js` 는 WebSquare 빌드가 만드는 파일이다. 뒤 셋은 무시 폴더가 스스로 까는 표지다.
REGEN_FILES = frozenset({"config_runtime.js", ".gitignore", "CACHEDIR.TAG", ".DS_Store"})
REGEN_SUFFIXES = (".pyc", ".class")
COMPRESSED = (".gz", ".br")          # 옆에 원본이 있으면 빌드가 만든 압축본이다
BUDGET_SEC = 10.0
OPS = (("MERGE_HEAD", "병합"), ("rebase-merge", "리베이스"), ("rebase-apply", "리베이스"),
       ("CHERRY_PICK_HEAD", "체리픽"), ("REVERT_HEAD", "되돌리기"), ("sequencer", "여러 커밋 옮기기"),
       ("BISECT_LOG", "이분 탐색"))
# `git branch -D`·`-f`·`--force` 와 `git update-ref -d`. 맨 `-d` 는 세지 않는다 — 머지 안 된 브랜치는 git 이 거절한다.
BRANCH_KILL = re.compile(
    r"\bgit(?:\s+-{1,2}[\w-]+(?:=\S+)?(?:\s+[^-\s]\S*)?)*\s+"
    r"(?:branch\b[^\n;&|]*\s(?:-[a-zA-Z]*[Df]|--force\b)|update-ref\b[^\n;&|]*\s-d\b)")


class Unmeasured(Exception):
    """재지 못했다 — 까닭 한 줄."""


class Loss:
    """잰 결과. 비면(`not loss`) 지워도 잃는 것이 없다."""

    def __init__(self):
        self.changed, self.new, self.ignored = [], [], []
        self.hidden = []                 # 바뀌어도 git 이 말하지 않는 추적 파일
        self.commit = ""                 # 닿는 곳이 없는 HEAD sha
        self.op = ""                     # 진행 중인 작업 이름

    def __bool__(self):
        return bool(self.changed or self.new or self.ignored or self.hidden or self.commit or self.op)


def force_deletes_branch(cmd):
    """명령이 브랜치도 강제로 지우거나 옮기나."""
    return bool(BRANCH_KILL.search(cmd))


class _Git:
    def __init__(self, path, deadline):
        self.path, self.deadline = str(path), deadline

    def left(self):
        s = self.deadline - time.monotonic()
        if s <= 0:
            raise Unmeasured("시간 안에 다 재지 못했다")
        return s

    def __call__(self, *args, ok=(0,)):
        try:
            p = subprocess.run(["git", "--no-optional-locks", "-C", self.path, *args],
                               capture_output=True, timeout=self.left())
        except subprocess.TimeoutExpired:
            raise Unmeasured(f"git {args[0]} 이 시간 안에 안 끝났다") from None
        except OSError as e:
            raise Unmeasured(f"git 을 못 돌렸다({e})") from None
        if p.returncode not in ok:
            err = os.fsdecode(p.stderr).strip().splitlines()
            raise Unmeasured(f"git {args[0]} 실패: {err[-1][:150] if err else p.returncode}")
        return p.returncode, os.fsdecode(p.stdout)


def _status(git):
    """(바뀐 추적 파일, 새 파일, 무시되는 경로, 변경을 숨긴 파일). 사용자 설정(status.*)에 안 흔들리게 옵션을 다 적는다."""
    _rc, out = git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignored=matching",
                   "--ignore-submodules=none", "--no-renames")
    changed, new, ignored = [], [], []
    for row in out.split("\0"):
        if row:
            {"??": new, "!!": ignored}.get(row[:2], changed).append(row[3:])
    # `assume-unchanged`·`skip-worktree` 를 단 파일은 고쳐도 status 에 안 나온다 — 파일이 있으면 숨긴 것으로 센다.
    _rc, out = git("ls-files", "-v", "-z")
    hidden = [r[2:] for r in out.split("\0")
              if r and (r[0].islower() or r[0] == "S") and os.path.lexists(os.path.join(git.path, r[2:]))]
    return changed, new, ignored, hidden


def _regen(root, rel):
    parts = rel.split("/")
    if not REGEN_DIRS.isdisjoint(parts) or parts[-1] in REGEN_FILES or rel.endswith(REGEN_SUFFIXES):
        return True
    return rel.endswith(COMPRESSED) and os.path.isfile(os.path.join(root, rel[:-3]))


def _same(a, b):
    try:
        return os.path.isfile(b) and filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _kept_ignored(git, entries, main, branch):
    """무시되는 경로에서 잃을 파일만. 다시 만드는 것, 링크, 메인 체크아웃에 똑같이 있는 것, 스냅숏이 있는 인계문은 뺀다."""
    root, files = git.path, []
    for ent in entries:
        full = os.path.join(root, ent)
        if os.path.islink(full.rstrip("/")) or _regen(root, ent.rstrip("/")):
            continue
        if not os.path.isdir(full):
            files.append(ent)
            continue

        def fail(e):
            raise Unmeasured(f"폴더를 못 읽었다({e.filename})")
        for at, dirs, names in os.walk(full, onerror=fail):
            git.left()
            dirs[:] = [d for d in dirs if d not in REGEN_DIRS]
            files += [os.path.relpath(os.path.join(at, n), root) for n in names]
    out = []
    for rel in files:
        git.left()
        full = os.path.join(root, rel)
        if os.path.islink(full) or _regen(root, rel) or (main and _same(full, os.path.join(main, rel))):
            continue
        if rel == "HANDOFF.md" and branch and _in_snapshot(git, full, branch):
            continue
        out.append(rel)
    return sorted(out)


def _in_snapshot(git, full, branch):
    """`handoff-relay save` 가 남긴 스냅숏과 같은 인계문인가 — 같으면 워크트리가 없어져도 거기 남는다."""
    rc, blob = git("rev-parse", "--verify", "--quiet", f"refs/handoff/{branch}:HANDOFF.md", ok=(0, 1, 128))
    if rc != 0:
        return False
    _rc, mine = git("hash-object", "--no-filters", "--", full)
    return mine.strip() == blob.strip()


def _reachable(git, sha, branch, base, branch_dies):
    """HEAD 커밋이 삭제 뒤에도 닿는 자리에 있나."""
    if branch and not branch_dies:
        return True
    where = ["refs/heads", "refs/remotes", "refs/tags"]
    if branch_dies:                      # 어느 브랜치가 지워지는지는 안 가린다 — base 와 원격만 믿는다
        where = ["refs/remotes"] + ([f"refs/heads/{base}"] if base and base != branch else [])
    _rc, out = git("for-each-ref", "--count=1", "--format=%(refname)", "--contains", sha, *where)
    return bool(out.strip())


def measure(path, *, branch, sha, base=None, branch_dies=False, deadline=None):
    """워크트리 `path` 를 지우면 잃는 것(`Loss`). `branch` 는 detached 면 None. 못 재면 `Unmeasured`.
    `deadline` 은 `time.monotonic()` 값이고 안 주면 지금부터 `BUDGET_SEC` 다."""
    if not sha:
        raise Unmeasured("HEAD 커밋을 못 읽었다")
    git = _Git(path, deadline or time.monotonic() + BUDGET_SEC)
    _rc, dirs = git("rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    own, common = dirs.splitlines()[:2]
    loss = Loss()
    loss.changed, loss.new, ignored, loss.hidden = _status(git)
    loss.new = [f for f in loss.new if not os.path.islink(os.path.join(git.path, f))]
    loss.ignored = _kept_ignored(git, ignored, os.path.dirname(common), branch)
    if os.path.isdir(os.path.join(own, "modules")):
        raise Unmeasured("서브모듈이 든 워크트리라 그 안의 커밋은 재지 않는다")
    loss.op = next((name for f, name in OPS if os.path.lexists(os.path.join(own, f))), "")
    if not _reachable(git, sha, branch, base, branch_dies):
        loss.commit = sha
    return loss


def archive_label(branch, sha):
    """백업 `meta.json` 의 branch 칸 — detached 면 브랜치 대신 쓰는 이름."""
    return branch or f"detached-{sha[:10]}"


def missing_from(archive, meta, path, loss, deadline=None):
    """백업이 안 담은 것만 남긴 `Loss`. 커밋과 숨긴 파일은 백업이 담지 않으니 늘 남고, 진행 중 표시는
    내용이 백업에 있으면 접는다."""
    git = _Git(path, deadline or time.monotonic() + BUDGET_SEC)
    rest = Loss()
    rest.commit, rest.hidden = loss.commit, loss.hidden
    if loss.changed and not _patch_same(archive, meta, git):
        rest.changed = loss.changed
    for name in ("new", "ignored"):
        box = os.path.join(archive, "untracked" if name == "new" else "ignored")
        setattr(rest, name, [f for f in getattr(loss, name)
                             if not _same(os.path.join(git.path, f), os.path.join(box, f))])
    return rest


def _patch_same(archive, meta, git):
    if not meta.get("has_patch"):
        return False
    # 견줄 상대는 `worktree_archive.archive` 가 담은 바이트다 — 같은 명령이라 그대로 같아야 한다.
    try:
        with open(os.path.join(archive, "uncommitted.patch"), "rb") as f:
            saved = f.read()
        p = subprocess.run(["git", "--no-optional-locks", "-C", git.path, "diff", "--binary", "--no-ext-diff",
                            "--no-textconv", "HEAD"], capture_output=True, timeout=git.left())
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0 and saved == p.stdout
