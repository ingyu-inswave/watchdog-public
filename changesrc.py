"""브랜치·워크트리 변경분 모으기(이슈 #1722, 설계 `specs/2026-11-13-branch-search-1722-design.md` D1~D6).

색인기 쪽 모듈이다 — 검색 경로는 싣지 않는다(그물 `tests/test_talk.py`). 통합검색이 develop 보다 앞선 브랜치와
`.worktrees/` 워크트리의 커밋 안 된 변경에서도 코드 줄을 찾도록, 곳마다 **바뀐 줄만 남긴 사본**(슬롯)을
`config.SEARCH_DIR/changes/` 아래 짓는다.

- D1 슬롯 하나는 커밋 하나(같은 커밋의 로컬·원격 ref 는 한 슬롯) 또는 워크트리 하나다. 이름은
  `<b|w>-<이름 조각>-<서명 앞 12자>` 이고 한 번 지으면 고치지 않는다 — 내용이 바뀌면 새 서명으로 새 슬롯을 짓는다.
- D2 슬롯 파일은 그 ref(워크트리는 작업 사본)의 파일과 줄 수가 같고, 남길 줄만 글이 있고 나머지는 빈 줄이다.
  남길 줄은 바뀐 줄이면서 앞뒤 공백을 뗀 글자가 develop 의 같은 경로 파일 어느 줄과도 같지 않은 줄이다.
  이진·1MB(`FILE_MAX_BYTES`) 초과 파일은 모으지 않는다.
- D3 브랜치는 `for-each-ref --no-merged=<develop>` 한 번으로 고른다. `*/HEAD` 와 develop 원격 쌍둥이(같은 커밋의
  ref 전부)는 뺀다. 변경 파일이 `codeview.CHANGED_MAX_FILES` 를 넘거나 merge-base 가 없으면 `over` 로 적는다.
- D4 워크트리는 `<저장소>/.worktrees/` 아래만, 상시 develop 슬롯은 뺀다(Task 2).
- D5·D6 회차·목록·지우기는 `sync` — 색인기 원천 `changes`(60초, 개인 모드만)가 부른다. 목록은 임시 파일에 써
  `os.replace` 로 바꿔 건다. 목록에서 빠진 슬롯은 `retired` 에 적었다가 `RETIRE_SEC` 뒤에 지운다 — 목록을 읽은 검색이
  그 사이 rg 에 넘긴 슬롯이 사라지지 않게.
- 다른 PC 의 워크트리(이슈 #20676 판 5)는 그 PC 가 떠 둔 커밋(`refs/wip/<PC>/*`)에서 모은다. 창구에 묻지 않는다. 그 PC 의 목록에
  있는 워크트리만이고 본체는 뺀다. 슬롯은 워크트리와 같은 꼴에 `pc` 와 `snap`(떠 둔 커밋)이 더 있고 `when` 은 떠 둔 때다.

**이 PC 의 워크트리에서 도는 git 은 `git()` 한 함수로만 부른다** — argv 머리가 늘 `git --no-optional-locks` 다. 다른 세션이 일하는
워크트리에서 배경 git 이 `index.lock` 을 잡으면 그 세션의 git 이 실패한다(D4).
"""
import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import time
from typing import NamedTuple

import branchsearch
import codecache
import codeview
import config
import gitlog
import wtread

FILE_MAX_BYTES = 1 << 20
TMP_PREFIX = ".tmp-"
_HUNK = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_SLOT_PIECE = re.compile(r"[^A-Za-z0-9._-]")
_SLOT_PIECE_MAX = 40
_SNIFF_BYTES = 8000                # 미추적 파일 이진 판정 — git 과 같은 앞 8000바이트의 NUL


class GitFailure(Exception):
    """git 이 `ok` 밖의 종료코드로 끝났거나 시한 안에 안 끝났다."""


def git(path, *args, data=None, ok=(0,), literal=True):
    """`git --no-optional-locks -C <path> -c core.quotePath=false --literal-pathspecs <args…>` 의 stdout 바이트.
    경로 인자는 글자 그대로다(`--literal-pathspecs` — `*`·`[`·`:(` 가 든 경로가 패턴으로 읽히지 않게).
    그 깃발을 거절하는 명령(`check-ignore`)만 `literal=False` 로 부른다."""
    argv = ["git", "--no-optional-locks", "-C", path, "-c", "core.quotePath=false",
            *(["--literal-pathspecs"] if literal else []), *args]
    try:
        p = subprocess.run(argv, input=data, capture_output=True, timeout=gitlog.GIT_TIMEOUT_SEC)
    except subprocess.TimeoutExpired as e:
        raise GitFailure(f"git {' '.join(args[:2])}: {gitlog.GIT_TIMEOUT_SEC}초 안에 안 끝났다") from e
    except OSError as e:
        raise GitFailure(f"git {' '.join(args[:2])}: {e}") from e
    if p.returncode not in ok:
        tail = p.stderr.decode("utf-8", "replace").strip().splitlines()
        raise GitFailure(f"git {' '.join(args[:2])}: {tail[-1] if tail else f'종료코드 {p.returncode}'}")
    return p.stdout


def _short(refname):
    for head in ("refs/heads/", "refs/remotes/"):
        if refname.startswith(head):
            return refname[len(head):]
    return refname


# ── 브랜치 고르기(D3) ────────────────────────────────────────────────────────────

class RefGroup(NamedTuple):
    sha: str
    ref: str               # 대표 ref 의 전체 이름
    label: str             # 대표 ref 의 짧은 이름
    aliases: tuple         # 같은 커밋을 가리키는 다른 ref 의 짧은 이름(이름순)
    when: int              # 끝 커밋 시각(epoch 초)


def list_refs(repo, develop, base):
    """develop 에 안 들어간 브랜치·원격 브랜치를 커밋마다 하나로 묶는다(대표 짧은 이름순)."""
    raw = git(repo, "for-each-ref", f"--no-merged={develop}",
              "--format=%(refname)%00%(objectname)%00%(committerdate:unix)", "refs/heads", "refs/remotes")
    rows = []
    for line in raw.decode("utf-8", "replace").split("\n"):
        parts = line.split("\0")
        if len(parts) != 3 or parts[0].endswith("/HEAD"):
            continue
        rows.append((parts[0], parts[1], int(parts[2] or 0)))
    twins = {sha for name, sha, _ in rows
             if name.startswith("refs/remotes/") and name.split("/", 3)[-1] == base}
    by_sha = {}
    for name, sha, when in rows:
        if sha not in twins:
            by_sha.setdefault(sha, []).append((name, when))
    out = []
    for sha, refs in by_sha.items():
        refs.sort(key=lambda r: (not r[0].startswith("refs/heads/"), r[0]))
        rep = refs[0][0]
        out.append(RefGroup(sha, rep, _short(rep), tuple(sorted(_short(n) for n, _ in refs[1:])), refs[0][1]))
    return sorted(out, key=lambda g: g.label)


# ── 브랜치 계획(D3) ──────────────────────────────────────────────────────────────

class BranchPlan(NamedTuple):
    group: RefGroup
    base: str              # merge-base
    entries: tuple         # (상태 "A"|"M", 경로) — 지운 파일 뺀 변경 파일
    sig: str               # sha1(sha, merge-base, 그 경로들의 develop blob id) hex


def _z_pairs(raw):
    """`--name-status -z` 출력 → `(상태 글자, 경로)` 목록(`--no-renames` 라 경로는 하나씩)."""
    parts = raw.split(b"\0")
    out = []
    for i in range(0, len(parts) - 1, 2):
        out.append((parts[i].decode("ascii", "replace")[:1], parts[i + 1].decode("utf-8", "replace")))
    return out


def _over(kind, label, changed, reason, **extra):
    return {"kind": kind, "label": label, **extra, "changed": changed, "reason": reason}


def plan_branch(repo, develop, group):
    """지을 것의 계획. dict 면 `over` 항목(`cap`·`no-base`), None 이면 지운 파일을 뺀 변경 파일이 0개다."""
    ids = {"ref": group.ref, "sha": group.sha, "aliases": list(group.aliases)}
    base = git(repo, "merge-base", develop, group.sha, ok=(0, 1)).decode().strip()
    if not base:
        return _over("branch", group.label, None, "no-base", **ids)
    raw = git(repo, "diff", "--name-status", "-z", "--no-renames", "--diff-filter=d", base, group.sha, "--")
    entries = tuple(("A" if st == "A" else "M", p) for st, p in _z_pairs(raw))
    if not entries:
        return None
    if len(entries) > codeview.CHANGED_MAX_FILES:
        return _over("branch", group.label, len(entries), "cap", **ids)
    tree = git(repo, "ls-tree", develop, "--", *[p for _, p in entries])
    sig = hashlib.sha1(f"{group.sha}\0{base}\0".encode() + tree).hexdigest()
    return BranchPlan(group, base, entries, sig)


# ── 바뀐 줄만 남기기(D2) ─────────────────────────────────────────────────────────

def parse_patch(raw):
    """`diff -U0` 출력 → `diff --git` 블록마다 `{"binary", "ranges": [(새 쪽 시작 줄, 줄 수), …]}`.
    내용 줄은 늘 `+`·`-`·` `·`\\` 로 시작하므로 머리 꼴은 줄 머리로만 가른다."""
    blocks = []
    for line in raw.split(b"\n"):
        if line.startswith(b"diff --git "):
            blocks.append({"binary": False, "ranges": []})
        elif not blocks:
            continue
        elif line.startswith(b"@@"):
            m = _HUNK.match(line)
            if m:
                count = 1 if m.group(2) is None else int(m.group(2))
                if count:
                    blocks[-1]["ranges"].append((int(m.group(1)), count))
        elif line.startswith(b"Binary files ") or line.startswith(b"GIT binary patch"):
            blocks[-1]["binary"] = True
    return blocks


_PATCH_OPTS = ("-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames")


def _merge(blocks):
    """한 경로의 블록들(타입 바뀜은 지우기 + 새로 만들기 둘)을 하나로 — 새 쪽 범위는 만들기 블록에만 있다."""
    return {"binary": any(b["binary"] for b in blocks), "ranges": [r for b in blocks for r in b["ranges"]]}


def _pair(names, blocks):
    """`--name-status` 항목과 패치 블록을 차례로 짝짓는다 → `{경로: 블록}`. 타입 바뀜(`T` — 파일 ↔ 심링크 등)은
    블록 둘을 갖는다. 그래도 수가 어긋나면 None(호출자가 파일마다 따로 부른다)."""
    if sum(2 if st == "T" else 1 for st, _ in names) != len(blocks):
        return None
    out, i = {}, 0
    for st, path in names:
        k = 2 if st == "T" else 1
        out[path] = _merge(blocks[i:i + k])
        i += k
    return out


def _per_file(path, rev_args, paths):
    """파일마다 `diff -U0 <rev_args> -- <경로>` — 묶음 짝짓기가 어긋날 때만(드문 꼴: 충돌 중인 파일 등)."""
    out = {}
    for p in paths:
        one = parse_patch(git(path, "diff", *_PATCH_OPTS, *rev_args, "--", p))
        if one:
            out[p] = _merge(one)
    return out


def kept(body, ranges, dev_lines):
    """남길 줄만 글을 두고 나머지 줄은 비운 본문과 남긴 줄 수. `ranges` 가 None 이면 줄 전체가 후보다."""
    lines = body.split(b"\n")
    want = None if ranges is None else {n for s, c in ranges for n in range(s, s + c)}
    out, n = [], 0
    for i, ln in enumerate(lines, 1):
        t = ln.strip()
        if t and (want is None or i in want) and t not in dev_lines:
            out.append(ln)
            n += 1
        else:
            out.append(b"")
    return b"\n".join(out), n


def dev_line_set(body):
    """develop 쪽 파일의 줄 집합(앞뒤 공백을 뗀 글자)."""
    return frozenset(ln.strip() for ln in body.split(b"\n")) if body else frozenset()


def read_blobs(repo, names):
    """`cat-file --batch` 한 번 — `names`(`<rev>:<경로>`)마다 본문 바이트 또는 None(없음·blob 아님)."""
    if not names:
        return []
    raw = git(repo, "cat-file", "--batch", data="".join(n + "\n" for n in names).encode())
    out, pos = [], 0
    for _ in names:
        try:
            nl = raw.index(b"\n", pos)
        except ValueError as e:                  # 출력이 잘렸다 — 그곳의 git 실패로(회차 전체가 아니라 그 자리만 pending)
            raise GitFailure("git cat-file: 출력이 잘렸다") from e
        head = raw[pos:nl].split(b" ")
        pos = nl + 1
        if len(head) == 3 and head[2].isdigit() and head[1] in (b"blob", b"tree", b"commit", b"tag"):
            size = int(head[2])
            if pos + size > len(raw):
                raise GitFailure("git cat-file: 출력이 잘렸다")
            out.append(raw[pos:pos + size] if head[1] == b"blob" else None)
            pos += size + 1
        else:
            out.append(None)                     # `<이름> missing`·`ambiguous` — 본문이 없다
    return out


def safe_path(path):
    """슬롯 안에 그대로 둘 수 있는 저장소 경로인가(줄바꿈·깨진 글자·`..`·절대 경로가 아니다)."""
    if not path or "\n" in path or "�" in path or path.startswith("/"):
        return False
    return all(part not in ("", ".", "..") for part in path.split("/"))


def slot_name(letter, label, sig):
    return f"{letter}-{_SLOT_PIECE.sub('-', label)[:_SLOT_PIECE_MAX]}-{sig[:12]}"


def write_slot(root, name, bodies):
    """`bodies`(경로 → 바이트)를 `<root>/.tmp-<이름>.<pid>` 에 쓰고 `<root>/<이름>` 으로 건다. 이미 있으면 그것을
    쓴다(같은 이름 = 같은 서명 = 같은 내용)."""
    final = os.path.join(root, name)
    if os.path.isdir(final):
        return final
    tmp = os.path.join(root, f"{TMP_PREFIX}{name}.{os.getpid()}")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        os.makedirs(tmp, mode=0o700)
        for path, body in bodies.items():
            p = os.path.join(tmp, path)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(body)
        try:
            os.rename(tmp, final)
        except OSError:
            if not os.path.isdir(final):
                raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return final


def _rev_files(repo, develop, base, sha, entries, only=()):
    """커밋 둘(`base`..`sha`)에서 남길 줄 → `(files, {경로: 본문})`. `entries` 는 (상태, 경로)이고, 그것이 바뀐 것 전부가 아니면
    `only` 로 git 이 볼 경로를 좁힌다."""
    span = (base, sha, "--", *only)
    paths = [p for _, p in entries]
    blocks = parse_patch(git(repo, "diff", *_PATCH_OPTS, "--diff-filter=d", *span))
    if len(blocks) == len(entries):                      # 항목마다 블록 하나 — 타입 바뀜(T) 없음
        by_path = dict(zip(paths, blocks))
    else:
        by_path = _pair(_z_pairs(git(repo, "diff", "--name-status", "-z", "--no-renames", "--diff-filter=d", *span)),
                        blocks)
        if by_path is None:
            by_path = _per_file(repo, ("--diff-filter=d", base, sha), paths)
    todo = [(st, p, by_path[p]) for st, p in entries
            if p in by_path and not by_path[p]["binary"] and safe_path(p)]
    names = [f"{sha}:{p}" for _, p, _ in todo] + [f"{develop}:{p}" for _, p, _ in todo]
    blobs = read_blobs(repo, names)
    mine, theirs = blobs[:len(todo)], blobs[len(todo):]
    files, bodies = [], {}
    for (st, path, block), body, dev in zip(todo, mine, theirs):
        if body is None or len(body) > FILE_MAX_BYTES:
            continue
        out, n = kept(body, block["ranges"], dev_line_set(dev))
        files.append({"path": path, "st": st, "kept": n, "mtime": None})
        if n:
            bodies[path] = out
    return files, bodies


def build_branch(repo, develop, plan, root, now):
    """`<root>/<슬롯>` 을 짓고 슬롯 dict 를 낸다(D1)."""
    g = plan.group
    files, bodies = _rev_files(repo, develop, plan.base, g.sha, plan.entries)
    name = slot_name("b", g.label, plan.sig)
    write_slot(root, name, bodies)
    return {"slot": name, "kind": "branch", "label": g.label, "ref": g.ref, "dir": None, "sha": g.sha,
            "base": plan.base, "aliases": list(g.aliases), "files": files, "changed": len(plan.entries),
            "when": g.when, "built": now, "sig": plan.sig}


# ── 워크트리(D4) ────────────────────────────────────────────────────────────────

class Worktree(NamedTuple):
    path: str
    dir: str               # `.worktrees/` 아래 디렉터리 이름
    ref: str | None        # HEAD 가 가리키는 브랜치 전체 이름, detached 면 None
    head: str


def list_worktrees(repo, spec):
    """`<repo>/.worktrees/` 아래 워크트리(디렉터리 이름순). 상시 develop 슬롯과 디렉터리가 없는 것은 뺀다."""
    raw = git(repo, "worktree", "list", "--porcelain", "-z")
    under = os.path.realpath(os.path.join(repo, ".worktrees")) + os.sep
    latest = codecache.latest_worktree(spec)
    latest = os.path.realpath(latest) if latest else None
    out, rec = [], {}
    for field in raw.decode("utf-8", "replace").split("\0") + [""]:
        if field:
            key, _, val = field.partition(" ")
            rec[key] = val
            continue
        path = rec.get("worktree")
        if path:
            real = os.path.realpath(path)
            if real.startswith(under) and real != latest and os.path.isdir(path) and rec.get("HEAD"):
                out.append(Worktree(path, os.path.basename(real), rec.get("branch") or None, rec["HEAD"]))
        rec = {}
    return sorted(out, key=lambda w: w.dir)


def excluded(wt_path, path, *, untracked):
    """모으지 않을 경로인가 — 워크트리 밖을 가리키는 심링크, 추적 안 된 빌드 산출물 자리 아래, 이진 확장자(B26).
    agent-win(`CODE_SNAPSHOT_EXCLUDE_DIRS`)은 걸지 않는다 — 브랜치 쪽과 같은 범위다(결정 1722.9-3)."""
    full = os.path.join(wt_path, path)
    if os.path.islink(full):
        if not os.path.realpath(full).startswith(os.path.realpath(wt_path) + os.sep):
            return True
    return _left_out(path, untracked)


def _left_out(path, untracked):
    dirs = path.split("/")[:-1]
    if untracked and (any(d in config.CHANGES_BUILD_DIRS for d in dirs)
                      or any(d in config.CHANGES_NESTED_BUILD_DIRS for d in dirs[1:])):
        return True
    return any(fnmatch.fnmatchcase(path, pat) for pat in config.CODE_SNAPSHOT_EXCLUDE)


class WtPlan(NamedTuple):
    wt: Worktree
    entries: tuple         # (상태 "A"|"M"|"?", 경로, 수정 시각 초)
    sig: str               # sha1(status 원문, 남은 파일마다 경로·mtime_ns·크기) hex


def _status(raw):
    """`status --porcelain=v1 -z` → `(상태, 경로)`. 이름바꿈·복사 항목은 `XY 새\0옛\0` 이라 옛 경로를 건넌다.
    지운 것(X 또는 Y 가 D)은 뺀다."""
    parts, out, i = raw.split(b"\0"), [], 0
    while i < len(parts):
        rec = parts[i]
        i += 1
        if len(rec) < 4:
            continue
        x, y = chr(rec[0]), chr(rec[1])
        moved = x in "RC" or y in "RC"
        if moved:
            i += 1
        path = rec[3:].decode("utf-8", "replace")
        if x == "?" and y == "?":
            out.append(("?", path))
        elif "D" not in (x, y):
            out.append(("A" if moved or x == "A" else "M", path))
    return out


def _has_nul(full):
    with open(full, "rb") as f:
        return b"\0" in f.read(_SNIFF_BYTES)


def plan_worktree(repo, develop, wt):
    """지을 것의 계획. dict 면 `over` 항목(`cap`), None 이면 남는 미커밋 파일이 0개다."""
    raw = git(wt.path, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    entries, stamp = [], []
    for st, path in _status(raw):
        if not safe_path(path) or excluded(wt.path, path, untracked=st == "?"):
            continue
        full = os.path.join(wt.path, path)
        try:
            ls = os.lstat(full)
            if not (stat.S_ISREG(ls.st_mode) or stat.S_ISLNK(ls.st_mode)) or ls.st_size > FILE_MAX_BYTES:
                continue
            if st == "?" and stat.S_ISREG(ls.st_mode) and _has_nul(full):
                continue
        except OSError:
            continue
        entries.append((st, path, ls.st_mtime))
        stamp.append(f"{path}\0{ls.st_mtime_ns}\0{ls.st_size}\n")
    if not entries:
        return None
    if len(entries) > codeview.CHANGED_MAX_FILES:
        return _over("worktree", wt.dir, len(entries), "cap", dir=wt.dir, ref=wt.ref)
    sig = hashlib.sha1(raw + "".join(stamp).encode("utf-8", "surrogateescape")).hexdigest()
    return WtPlan(wt, tuple(entries), sig)


def _head_blocks(wt, tracked):
    """추적 파일마다 `diff -U0 HEAD` 블록 — 한 번에 부르고 `--name-status` 와 차례로 짝짓는다(타입 바뀜은 블록 둘).
    그래도 수가 어긋나면(충돌 중인 파일 등) 파일마다 따로 부른다(D4 의 `diff -U0 HEAD -- <파일>`)."""
    if not tracked:
        return {}
    names = _z_pairs(git(wt.path, "diff", "--name-status", "-z", "--no-renames", "HEAD", "--", *tracked))
    paired = _pair(names, parse_patch(git(wt.path, "diff", *_PATCH_OPTS, "HEAD", "--", *tracked)))
    if paired is None:
        return _per_file(wt.path, ("HEAD",), tracked)
    gone = {p for st, p in names if st == "D"}
    return {p: b for p, b in paired.items() if p not in gone}


def _work_body(full):
    """작업 사본 본문 — 심링크는 링크 글자. 없거나 상한을 넘으면 None."""
    try:
        if os.path.islink(full):
            return os.fsencode(os.readlink(full))
        if os.path.getsize(full) > FILE_MAX_BYTES:
            return None
        with open(full, "rb") as f:
            return f.read()
    except OSError:
        return None


def build_worktree(repo, develop, plan, root, now):
    """`<root>/<슬롯>` 을 짓고 슬롯 dict 를 낸다(D1). 남길 줄은 그 워크트리 HEAD 에 없고 develop 의 같은 경로
    파일에도 없는 줄이다 — HEAD 에 있고 develop 에 없는 줄은 브랜치 슬롯의 몫이다(B26)."""
    wt = plan.wt
    blocks = _head_blocks(wt, [p for st, p, _ in plan.entries if st != "?"])
    todo = []
    for st, path, mtime in plan.entries:
        if st == "?":
            todo.append((st, path, mtime, None))
        elif path in blocks and not blocks[path]["binary"]:
            todo.append((st, path, mtime, blocks[path]["ranges"]))
    devs = read_blobs(repo, [f"{develop}:{p}" for _, p, _, _ in todo])
    files, bodies = [], {}
    for (st, path, mtime, ranges), dev in zip(todo, devs):
        body = _work_body(os.path.join(wt.path, path))
        if body is None:
            continue
        out, n = kept(body, ranges, dev_line_set(dev))
        files.append({"path": path, "st": st, "kept": n, "mtime": mtime})
        if n:
            bodies[path] = out
    name = slot_name("w", wt.dir, plan.sig)
    write_slot(root, name, bodies)
    when = max([f["mtime"] for f in files] or [m for _, _, m in plan.entries])
    return {"slot": name, "kind": "worktree", "label": wt.dir, "ref": wt.ref, "dir": wt.dir, "sha": wt.head,
            "base": wt.head, "aliases": [], "files": files, "changed": len(plan.entries), "when": when,
            "built": now, "sig": plan.sig}


# ── 다른 PC 의 워크트리: 떠 둔 커밋 ───────────────────────────────────────────────

class Snap(NamedTuple):
    pc: str
    path: str              # 그 PC 의 절대경로
    dir: str               # `<PC>:<폴더 이름>`(`wtread.WT.slug`)
    ref: str | None        # 관제소에서 그 브랜치를 여는 ref 의 전체 이름, 브랜치가 없으면 None
    sha: str               # 떠 둔 커밋
    parent: str            # 뜰 때의 HEAD
    at: int                # 뜬 때(epoch 초)


def _far_ref(wt):
    name = codeview.far_name(wt)
    return None if not name else name if name.startswith("refs/") else f"refs/heads/{name}"


def list_snaps(repo):
    """`(떠 둔 것들(이름순), 못 읽은 PC → 그 PC 의 목록에 있는 이름들)`. 이름들이 None 이면 목록부터 모른다. 다른 PC 가 없으면 git 을 안
    부른다. 떠 둔 것이 없는 워크트리는 커밋 안 한 것이 없거나 아직 안 뜬 것이라 자리가 아니다."""
    far = wtread.far_trees()
    blind, by_pc, out = dict.fromkeys(far.lost), {}, []
    for wt in far.trees.values():
        if wt.repo == repo and not wt.main:
            by_pc.setdefault(wt.pc, []).append(wt)
    for pc, wts in by_pc.items():
        try:
            held = wtread._snaps(repo, pc)
        except (gitlog.GitError, TypeError):              # TypeError — 메시지의 `path` 가 글이 아니다
            blind[pc] = {wt.slug for wt in wts}
            continue
        for wt in wts:
            r = held.get(wt.path)
            if r is not None:
                out.append(Snap(pc, wt.path, wt.slug, _far_ref(wt), r["sha"], r["parent"], r["at"]))
    return sorted(out, key=lambda s: s.dir), blind


class SnapPlan(NamedTuple):
    snap: Snap
    entries: tuple         # (상태 "A"|"M", 경로)
    sig: str
    left: int              # 못 가려 안 모은 새 파일(`_under_link`)


def _leads_out(snap, path, target):
    """심링크가 그 워크트리 밖을 가리키나 — 폴더가 이 PC 에 없어 글자로만 본다."""
    full = os.path.normpath(os.path.join(snap.path, os.path.dirname(path), target))
    return not full.startswith(os.path.normpath(snap.path) + os.sep)


def _under_link(repo, paths):
    """관제소의 본체에서 심링크인 폴더 아래의 경로들. git 은 이런 경로가 하나만 섞여도 물음을 통째로 거절해, 무시된 것인지 못 가린다."""
    links = {}

    def link(d):
        if d not in links:
            links[d] = bool(d) and (link(os.path.dirname(d)) or os.path.islink(os.path.join(repo, d)))
        return links[d]
    return {p for p in paths if link(os.path.dirname(p))}


def _ignored(repo, paths):
    """무시 규칙에 걸리는 새 파일. 떠 둔 커밋에는 인계문이나 로컬 설정도 담기는데 어느 것이 무시된 것인지는 안 적혀 있어 관제소
    저장소의 규칙으로 다시 가른다."""
    if not paths:
        return set()
    raw = git(repo, "check-ignore", "--no-index", "-z", "--stdin", data="".join(f"./{p}\0" for p in paths).encode(), ok=(0, 1),
              literal=False)                               # `./` — `:(` 나 `:!` 로 시작하는 이름을 패턴의 머리로 읽지 않게
    return {p.removeprefix("./") for p in raw.decode("utf-8", "replace").split("\0")}


def _link_over(label, n, ref, pc):
    return _over("worktree", label, n, "link", dir=label, ref=ref, pc=pc)


def plan_snap(repo, develop, snap):
    """지을 것의 계획. dict 면 `over` 항목(`cap`, 모을 것이 못 가린 파일뿐이면 `link`), None 이면 남는 파일이 0개다. 고르는 것은
    `plan_worktree` 와 같다 — 새 파일은 모두 추적 안 된 것으로 본다."""
    parts = git(repo, "diff", "--raw", "-z", "--no-abbrev", "--no-renames", "--diff-filter=d", snap.parent, snap.sha, "--").split(b"\0")
    rows = []
    for head, name in zip(parts[::2], parts[1::2]):
        _old, mode, _was, oid, st = head.decode("ascii", "replace").split(" ")
        path = name.decode("utf-8", "replace")
        if mode in ("100644", "100755", "120000") and safe_path(path) and not _left_out(path, st == "A"):
            rows.append(("A" if st == "A" else "M", path, mode, oid))
    new = [p for st, p, _, _ in rows if st == "A"]
    blind = _under_link(repo, new)
    drop = blind | _ignored(repo, [p for p in new if p not in blind])
    rows = [r for r in rows if r[1] not in drop]
    if rows:
        sizes = git(repo, "cat-file", "--batch-check=%(objectsize)", data="".join(f"{r[3]}\n" for r in rows).encode()).split(b"\n")
        rows = [r for r, n in zip(rows, sizes) if n.isdigit() and int(n) <= FILE_MAX_BYTES]
    links = [r for r in rows if r[2] == "120000"]
    out = {r[1] for r, body in zip(links, read_blobs(repo, [r[3] for r in links]))
           if body is None or _leads_out(snap, r[1], os.fsdecode(body))}
    entries = tuple((st, p) for st, p, _, _ in rows if p not in out)
    if not entries:
        return _link_over(snap.dir, len(blind), snap.ref, snap.pc) if blind else None
    if len(entries) > codeview.CHANGED_MAX_FILES:
        return _over("worktree", snap.dir, len(entries), "cap", dir=snap.dir, ref=snap.ref, pc=snap.pc)
    paths = [p for _, p in entries]
    tree = git(repo, "ls-tree", develop, "--", *paths)
    sig = hashlib.sha1("\0".join((snap.dir, snap.sha, *paths, "")).encode("utf-8", "surrogateescape") + tree).hexdigest()
    return SnapPlan(snap, entries, sig, len(blind))


def build_snap(repo, develop, plan, root, now):
    """`<root>/<슬롯>` 을 짓고 슬롯 dict 를 낸다. 남길 줄은 뜰 때의 HEAD 에도 develop 에도 없는 줄이다."""
    s = plan.snap
    files, bodies = _rev_files(repo, develop, s.parent, s.sha, plan.entries, [p for _, p in plan.entries])
    name = slot_name("w", s.dir, plan.sig)
    write_slot(root, name, bodies)
    return {"slot": name, "kind": "worktree", "label": s.dir, "ref": s.ref, "dir": s.dir, "sha": s.parent, "base": s.parent,
            "aliases": [], "files": files, "changed": len(plan.entries), "when": s.at, "built": now, "sig": plan.sig,
            "pc": s.pc, "snap": s.sha, **({"left": plan.left} if plan.left else {})}


def _unseen(blind, by_dir):
    """못 읽은 PC 의 자리들 — 지난 목록의 것을 그대로 두고, 지난 것이 하나도 없으면 PC 하나를 못 모은 곳으로 적는다."""
    out = []
    for pc, known in blind.items():                      # 빈 이름은 거울을 통째로 못 읽은 것이다
        olds = [it for d, it in by_dir.items() if it.get("pc") and pc in ("", it["pc"]) and (known is None or d in known)]
        out += [(None, it, {k: it.get(k) for k in ("kind", "label", "dir", "ref", "pc")}) for it in olds]
        if not olds:
            out.append((None, None, {"kind": "worktree", "label": pc or "다른 PC"}))
    return out


# ── 회차(D5)·목록 걸기·지우기(D6) ─────────────────────────────────────────────────

RETIRE_SEC = 600
_SLOT_DIR = re.compile(r"[bw]-[A-Za-z0-9._-]+")   # 슬롯 이름 꼴 전체(`fullmatch`) — `/` 가 든 이름(`b-/../x`)은 슬롯이 아니다
# 지난 회차들이 잰 것. 브랜치는 (sha, develop) 마다 결과가 정해지므로 다시 재지 않는다. 워크트리는 서명을 status 로
# 회차마다 다시 재야 해서, 한 순회(모든 워크트리를 한 번씩 잰 데까지) 안에서 이미 잰 곳만 건넌다.
_MEMO = {}                 # ("b", sha, develop) · ("s", 다른 PC 의 워크트리, 떠 둔 커밋, develop) → ("slot", dict) | ("over", dict) | ("empty", None)
_WT_MEMO = {}              # 디렉터리 이름 → (서명 | None, 위와 같은 꼴)
_WT_CYCLE = set()          # 이번 순회에서 잰 워크트리 디렉터리 이름 — 회차가 끝까지 돌면 비운다


def _alive(root, got):
    return got[0] != "slot" or os.path.isdir(os.path.join(root, got[1]["slot"]))


def _well_formed(item):
    """지난 목록 항목을 이번 회차가 그대로 쓸 수 있나 — dict 이고, 열쇠로 쓰는 칸(`kind`·`label`·`sha`·`dir`)이 글자나
    없음, `aliases` 가 글자 목록, `slot` 이 있으면 슬롯 이름 꼴(`_alive` 가 경로로 잇는다)."""
    if not isinstance(item, dict):
        return False
    aliases, slot = item.get("aliases") or [], item.get("slot")
    return (all(isinstance(item.get(k), (str, type(None))) for k in ("kind", "label", "sha", "dir", "pc"))
            and isinstance(aliases, list) and all(isinstance(a, str) for a in aliases)
            and ("slot" not in item or (isinstance(slot, str) and _SLOT_DIR.fullmatch(slot) is not None)))


def _old_index(old):
    """지난 목록의 곳들 — 브랜치는 ref 이름(대표·별칭)으로, 다음으로 sha 로, 워크트리는 디렉터리 이름으로 찾는다(F1).
    슬롯을 `over` 보다 먼저 본다. 꼴이 깨진 항목은 버린다 — 하나가 열쇠·경로 자리에서 회차를 매번 실패시키지 않게(retired
    거르기 M4 와 같은 꼴). 버린 곳은 지난 자리가 없는 곳으로 이번에 다시 잰다."""
    by_name, by_sha, by_dir = {}, {}, {}
    for item in (old.slots + old.over) if old else ():
        if not _well_formed(item):
            continue
        if item.get("kind") == "worktree":
            by_dir.setdefault(item.get("dir"), item)
            continue
        for n in [item.get("label"), *(item.get("aliases") or ())]:
            by_name.setdefault(n, item)
        by_sha.setdefault(item.get("sha"), item)
    return by_name, by_sha, by_dir


def _resolve(root, places):
    """곳마다 이번 결과(또는 못 잰 곳의 지난 자리)를 목록 세 칸으로 나눈다. 못 잰 곳은 지난 슬롯·`over` 항목이 있으면
    그것을 남기고(서명이 바뀌어 다시 짓는 곳은 `pending` 이 아니다 — D1), 없으면 `pending` 이다. 지난 슬롯 하나를 두 곳이
    가리키면(로컬만 앞으로 간 브랜치 등) 이번에 잰 쪽이 갖는다."""
    real = {got[1]["slot"] for got, _, _ in places if got and got[0] == "slot"}
    slots, overs, pending, used = [], [], [], set()
    for got, prev, ident in places:
        if got is None and prev is not None:
            if "slot" in prev and prev["slot"] not in real and prev["slot"] not in used \
                    and _alive(root, ("slot", prev)):
                got = ("slot", prev)
            elif "reason" in prev:
                got = ("over", prev)
        if got is None:
            pending.append({"kind": ident["kind"], "label": ident["label"]})
        elif got[0] == "slot" and got[1]["slot"] not in used:
            used.add(got[1]["slot"])
            slots.append({**got[1], **ident})
        elif got[0] == "over":
            overs.append({**got[1], **ident})
    return slots, overs, pending


def _write_manifest(root, data):
    tmp = os.path.join(root, f".{branchsearch.MANIFEST}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(root, branchsearch.MANIFEST))


def _rm(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            os.unlink(path)
        except OSError:
            pass


def _prune(root, live, retired, expired, t):
    """⑤ 지울 것 — 10분 지난 `retired` 슬롯, 그리고 `RETIRE_SEC` 보다 오래된 짓다 죽은 임시 자리(`.tmp-*`·목록 임시
    파일)와 목록 어디에도 없는 슬롯 디렉터리. 목록 `slots` 에 있는 이름은 지우지 않는다."""
    keep = set(live) | {r["slot"] for r in retired}
    for r in expired:
        if r["slot"] not in keep and _SLOT_DIR.fullmatch(r["slot"]):
            _rm(os.path.join(root, r["slot"]))
    try:
        names = os.listdir(root)
    except OSError:
        return
    tmp_head = f".{branchsearch.MANIFEST}."
    for name in names:
        if name in keep:
            continue
        p = os.path.join(root, name)
        tmp = name.startswith(TMP_PREFIX) or (name.startswith(tmp_head) and name.endswith(".tmp"))
        if not tmp and not (_SLOT_DIR.fullmatch(name) and os.path.isdir(p)):
            continue
        try:
            age = t - os.lstat(p).st_mtime
        except OSError:
            continue
        if age >= RETIRE_SEC:
            _rm(p)


def sync(*, over=lambda: False, now=time.time):
    """한 회차(D5 ①~⑤) → `{"more", "note"}`. `over()` 가 참이면(원천 예산이 다 됐다) 남은 곳은 다음 회차로 넘기고
    `more` 를 세운다 — 한 회차는 적어도 한 곳은 잰다. 한 곳의 git 실패는 그곳만 `pending`(지난 자리가 있으면 그것)에
    남긴다. 다른 PC 하나를 못 읽은 것도 그 PC 의 자리만이다. edge 저장소·develop·ref 목록·워크트리 목록을 못 읽으면 회차 전체 실패로 예외를 낸다(목록은 그대로)."""
    t = now()
    spec = config.code_repo("edge")
    if not spec:
        raise LookupError("edge 저장소가 없다")
    repo = spec["path"]
    develop = git(repo, "rev-parse", "--verify", f"{spec['base']}^{{commit}}").decode().strip()
    root = branchsearch.changes_dir()
    os.makedirs(root, mode=0o700, exist_ok=True)
    old = branchsearch.load_manifest()
    by_name, by_sha, by_dir = _old_index(old)
    groups, wts = list_refs(repo, develop, spec["base"]), list_worktrees(repo, spec)       # ①
    snaps, blind = list_snaps(repo)
    places, more, stepped, memo, broke = [], False, False, {}, set()

    def settled(key, prev, plan_it, build_it):
        """내용이 열쇠로 정해지는 자리(커밋) 하나의 결과. 이번에 못 쟀으면 None."""
        nonlocal more, stepped
        got = _MEMO.get(key)
        if got is not None and not _alive(root, got):
            got = None
        if got is None:
            if stepped and over():
                more = True
            else:
                stepped = True
                try:
                    plan = plan_it()
                    if plan is None:
                        got = ("empty", None)
                    elif isinstance(plan, dict):
                        got = ("over", plan)
                    elif prev is not None and prev.get("sig") == plan.sig and _alive(root, ("slot", prev)):
                        got = ("slot", prev)
                    else:
                        got = ("slot", build_it(plan))
                except (GitFailure, OSError):
                    got = None
                    broke.add(key)
        if got is not None:
            memo[key] = got
        return got

    for g in groups:                                                                     # ②
        prev = next((by_name[n] for n in (g.label, *g.aliases) if n in by_name), None) or by_sha.get(g.sha)
        got = settled(("b", g.sha, develop), prev, lambda: plan_branch(repo, develop, g),
                      lambda plan: build_branch(repo, develop, plan, root, now()))
        places.append((got, prev, {"kind": "branch", "label": g.label, "ref": g.ref, "aliases": list(g.aliases)}))

    for wt in wts:                                                                       # ③
        prev = by_dir.get(wt.dir)
        hit = _WT_MEMO.get(wt.dir)
        got = None
        if wt.dir in _WT_CYCLE and hit is not None and _alive(root, hit[1]):
            got = hit[1]
        elif stepped and over():
            more = True
        else:
            stepped = True
            try:
                plan = plan_worktree(repo, develop, wt)
                sig = plan.sig if isinstance(plan, WtPlan) else None
                if plan is None:
                    got = ("empty", None)
                elif isinstance(plan, dict):
                    got = ("over", plan)
                elif hit is not None and hit[0] == sig and _alive(root, hit[1]):
                    got = hit[1]
                elif prev is not None and prev.get("sig") == sig and _alive(root, ("slot", prev)):
                    got = ("slot", prev)
                else:
                    got = ("slot", build_worktree(repo, develop, plan, root, now()))
                _WT_MEMO[wt.dir] = (sig, got)
                _WT_CYCLE.add(wt.dir)
            except (GitFailure, OSError):
                got = None
        places.append((got, prev, {"kind": "worktree", "label": wt.dir, "dir": wt.dir, "ref": wt.ref}))

    for sn in snaps:
        prev = by_dir.get(sn.dir)
        got = settled(("s", sn.dir, sn.sha, develop), prev, lambda: plan_snap(repo, develop, sn),
                      lambda plan: build_snap(repo, develop, plan, root, now()))
        places.append((got, prev, {"kind": "worktree", "label": sn.dir, "dir": sn.dir, "ref": sn.ref, "pc": sn.pc}))
    places += _unseen(blind, by_dir)
    _MEMO.clear()
    _MEMO.update(memo)

    current = {wt.dir for wt in wts}
    for d in [d for d in _WT_MEMO if d not in current]:
        del _WT_MEMO[d]
    if not more:
        _WT_CYCLE.clear()

    slots, overs, pending = _resolve(root, places)
    overs += [_link_over(s["dir"], s["left"], s["ref"], s["pc"]) for s in slots if s.get("pc") and type(s.get("left")) is int]
    # 다른 PC 의 것은 읽다 졌으면 지난 자리를 쓰더라도 못 모은 곳이다. 같은 커밋이라 다음에도 질 수 있어, 말하지 않으면 낡은 줄이 지금 것으로 읽힌다
    pending += [p for sn in snaps if ("s", sn.dir, sn.sha, develop) in broke
                and (p := {"kind": "worktree", "label": sn.dir}) not in pending]
    live = {s["slot"] for s in slots}
    retired, seen = [], set()
    for r in [*(old.retired if old else ()), *({"slot": s["slot"], "at": t} for s in (old.slots if old else ()))]:
        if not (isinstance(r, dict) and isinstance(r.get("slot"), str) and isinstance(r.get("at"), (int, float))):
            continue                                                                     # 깨진 항목 — 버린다(회차를 막지 않게)
        if r["slot"] not in live and r["slot"] not in seen:                              # 다시 걸린 이름은 뺀다
            seen.add(r["slot"])
            retired.append(r)
    expired = [r for r in retired if t - r["at"] >= RETIRE_SEC]
    retired = [r for r in retired if t - r["at"] < RETIRE_SEC]
    _write_manifest(root, {"built": now(), "slots": slots, "over": overs, "pending": pending,
                           "retired": retired})                                         # ④
    _prune(root, live, retired, expired, t)                                              # ⑤
    return {"more": more, "note": {"slots": len(slots), "over": len(overs), "pending": len(pending),
                                   "develop": develop}}
