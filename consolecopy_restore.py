#!/usr/bin/env python3
"""console-copy — 사본 PC 에 놓인 관제소의 사본에서 되살린다(이슈 #20676).

    console-copy --list                          # 벌, 떠 둔 워크트리(브랜치·묵은 때·파일 수), 저장소
    console-copy --worktree <이름> [--to <자리>]  # 워크트리 하나를 떠 둔 변경까지 펼친다
    console-copy --restore <자리> [--at <벌>] [--link]   # 콘솔이 읽을 자료를 통째로 세운다
    console-copy --watch on|off|status           # 관제소가 사라지면 폰에 알리는 타이머를 깐다(`copywatch.py`)

관제소가 죽었을 때 쓴다. 그 PC 에는 관제소 코드가 없으므로 이 파일 하나와 Python 3.11, git 만으로 돈다. 관제소
모듈을 import 하지 않는다. 사본은 읽기만 하고, 빈 자리에만 쓰고, 아무것도 켜지 않는다.

`--worktree` 의 이름은 워크트리 id, 브랜치 이름, 또는 하나만 맞는 그 일부다. 저장소를 가르려면 `<키>:<이름>` 으로 적는다.
"""
import argparse
import collections
import contextlib
import datetime
import importlib.util
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time

DEFAULT_ROOT = "~/.local/share/watchdog-pc/copy"
PARTS = ("repo", "db", "state")              # 이 가운데 하나라도 있으면 사본 폴더다
HOME_GUESS = ".watchdog"                     # 요약이 없을 때 짐작하는 상태 뿌리(홈 아래)
KEEP_RE = re.compile(r"[0-9]{8}-[0-9]{6}")
PARTIAL = ".rsync-partial"
COPY_OF = "copy-of"                          # 이 표지가 있으면 여기서 연 콘솔은 팀 서버와 도메인 길에 안 잇는다(`teamapi.is_copy`)
MAIN_ID = "_main"
GIT_TIMEOUT_S = 3600
# 훅과 감시기는 부르지 않는다. 되살린 자리의 설정에 남기지 않으려고 명령마다 준다.
CONF = ("core.hooksPath=/dev/null", "core.fsmonitor=false", "gc.auto=0", "maintenance.auto=false", "advice.detachedHead=false",
        "worktree.useRelativePaths=false")          # 지은 뒤 자리를 옮긴다(`pcmove`)
KEEP_ENV = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM")
WHO = {f"GIT_{role}_{part}": val for role in ("AUTHOR", "COMMITTER")
       for part, val in (("NAME", "console-copy"), ("EMAIL", "console-copy@localhost"))}
Row = collections.namedtuple("Row", "repo git id pc branch head commit at changed")   # commit 이 None 이면 떠 둔 것이 없다
ENV_OF = {"reports": "WATCHDOG_REPORTS_DIR", "files": "WATCHDOG_FILES_DIR", "project-files": "WATCHDOG_PROJECT_FILES_DIR",
          "meetings": "WATCHDOG_MEETINGS_DIR", "memos": "WATCHDOG_MEMOS_DIR", "quick": "WATCHDOG_QUICK_DIR",
          "photos": "WATCHDOG_PHOTOS_DIR"}


class Refused(Exception):
    """못 한다 — 까닭이 그대로 사람에게 나간다."""


# ── git ──────────────────────────────────────────────────────────────────

def git(cwd, *args, env=None, ok=(0,)):
    """(종료코드, 표준 출력 글). `GIT_*` 를 물려받지 않는다 — 훅 안에서 불리면 엉뚱한 저장소를 고친다."""
    full = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in KEEP_ENV}
    full.update(WHO, GIT_TERMINAL_PROMPT="0", LC_ALL="C.UTF-8", **(env or {}))
    argv = ["git", "-C", cwd, *(x for c in CONF for x in ("-c", c)), *args]
    try:
        p = subprocess.run(argv, env=full, stdin=subprocess.DEVNULL, capture_output=True, timeout=GIT_TIMEOUT_S)
    except FileNotFoundError:
        raise Refused("git 이 없다 — 이 PC 에 git 을 깔고 다시 한다") from None
    except subprocess.TimeoutExpired:
        raise Refused(f"git {args[0]} 이 {GIT_TIMEOUT_S // 60}분 안에 안 끝났다") from None
    if p.returncode not in ok:
        lines = p.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Refused(f"git {args[0]} 실패: {lines[-1][:200] if lines else p.returncode}")
    return p.returncode, os.fsdecode(p.stdout)


def tip(gitdir, ref):
    """ref 가 가리키는 커밋, 없으면 None."""
    rc, out = git(gitdir, "rev-parse", "-q", "--verify", ref + "^{commit}", ok=(0, 1, 128))
    return out.strip() if rc == 0 else None


def snapped(key, gitdir):
    """저장소 하나의 떠 둔 것(`refs/wip/<PC>/<id>`)들."""
    fmt = "%00".join(("%(refname)", "%(objectname)", "%(parent)", "%(committerdate:unix)", "%(contents:body)")) + "%01"
    out = []
    for rec in git(gitdir, "for-each-ref", "--format=" + fmt, "refs/wip/")[1].split("\x01\n"):
        f = rec.split("\0")
        if len(f) != 5 or f[0].count("/") < 3:
            continue
        try:
            meta = json.loads(f[4])
        except ValueError:
            meta = {}
        pc, _, wid = f[0][len("refs/wip/"):].partition("/")
        branch = meta.get("branch") if isinstance(meta, dict) else None
        out.append(Row(key, gitdir, wid, pc, branch, f[2].split(" ")[0], f[1], int(f[3] or 0), None))
    return out


def branches(gitdir):
    return git(gitdir, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads/")[1].splitlines()


def changed(row):
    """떠 둔 파일 수."""
    return git(row.git, "diff-tree", "-r", "-z", "--name-only", "--no-renames", row.head, row.commit)[1].count("\0")


# ── 워크트리 하나 ────────────────────────────────────────────────────────

def label(row):
    return f"{row.repo}:{row.id or row.branch}" + (f" ({row.branch})" if row.id and row.branch else "")


def folder(row):
    """`--to` 를 안 줬을 때의 폴더 이름."""
    return row.repo + "-main" if row.id == MAIN_ID else (row.id or row.branch).replace("/", "-")


def pick(rows, repos, name):
    """이름 하나에 맞는 행. 온전히 맞는 것이 일부만 맞는 것을 이기고, 워크트리가 브랜치를 이긴다. 둘 이상이면 거절하며 늘어놓는다."""
    key, sep, rest = name.partition(":")
    if sep and key in repos:
        rows, repos, name = [r for r in rows if r.repo == key], {key: repos[key]}, rest
    plain = [Row(k, g, "", "", b, None, None, 0, None) for k, g in repos.items() for b in branches(g)]
    for got in ([r for r in rows if name in (r.id, r.branch, f"{r.pc}/{r.id}")],
                [r for r in plain if r.branch == name],
                [r for r in rows if name and (name in r.id or name in (r.branch or ""))],
                [r for r in plain if name and name in r.branch]):
        if len(got) == 1:
            return got[0]
        if got:
            more = f"\n  … 그 밖 {len(got) - 20}개" if len(got) > 20 else ""
            dup = len({label(r) for r in got}) < len(got)
            raise Refused(f"「{name}」에 맞는 것이 {len(got)}개다. 하나를 골라 `<키>:<이름>` 으로 적는다:\n"
                          + "\n".join("  " + label(r) + (f" — {r.pc}/{r.id}" if dup and r.id else "") for r in got[:20]) + more)
    raise Refused(f"「{name}」에 맞는 워크트리나 브랜치가 없다. `--list` 로 본다")


def stand(row):
    """세울 자리 → (브랜치나 None, 커밋, 알릴 말). 떠 둔 뒤 브랜치가 움직였으면 되감지 않고 브랜치 없이 세운다."""
    now = tip(row.git, "refs/heads/" + row.branch) if row.branch else None
    if row.commit is None:
        sha = now or (row.head and tip(row.git, row.head))
        if not sha:
            raise Refused(f"{label(row)} 의 커밋이 사본에 없다")
        return (row.branch if now else None), sha, ""
    if now == row.head:
        return row.branch, row.head, ""
    if not row.branch:
        return None, row.head, "떠 둘 때도 브랜치 없이(detached) 있던 워크트리다"
    if now is None:
        return None, row.head, f"브랜치 {row.branch} 가 지워져 브랜치 없이(detached) 세웠다"
    return None, row.head, f"브랜치 {row.branch} 가 떠 둔 뒤 {now[:10]} 로 움직여 브랜치 없이(detached) {row.head[:10]} 에 세웠다"


def spread(wt, commit):
    """`wt`(파일이 없는 작업 폴더)에 `commit` 의 파일을 펼치고 인덱스는 HEAD 로 둔다 — 떠 둔 변경이 「바뀜」과 「새 파일」로 보인다."""
    with tempfile.TemporaryDirectory(prefix="console-copy.") as tmp:
        env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        git(wt, "read-tree", commit, env=env)
        git(wt, "checkout-index", "-a", "-f", "-q", env=env)
    git(wt, "read-tree", "HEAD")
    git(wt, "update-index", "-q", "--refresh", ok=(0, 1))


def need_empty(path):
    if os.path.lexists(path) and (os.path.islink(path) or not os.path.isdir(path) or os.listdir(path)):
        raise Refused(f"빈 자리가 아니다: {path}")


@contextlib.contextmanager
def _whole(path):
    """지면 만들던 것을 치운다 — 반쪽이 남으면 다음 시도가 「빈 자리가 아니다」로 막힌다."""
    try:
        yield
    except BaseException:
        shutil.rmtree(path, ignore_errors=True)
        raise


def clone(src, dst, url):
    """사본 저장소를 `dst` 로 — 모든 ref 를 담고 사본에 기대지 않는다. 설정은 새로 쓴 것뿐이라 명령을 돌리는 칸이 없다."""
    top = os.path.join(dst, ".git")
    os.makedirs(dst, exist_ok=True)
    for left in (2, 1, 0):
        try:
            git(dst, "clone", "-q", "--mirror", "--template=", "--origin=origin", src, top)
            break
        except Refused:              # 그 순간 밀어 넣던 객체 폴더가 사라지면 진다
            shutil.rmtree(top, ignore_errors=True)
            if not left:
                raise
    git(top, "config", "--remove-section", "remote.origin", ok=(0, 1, 128))
    git(top, "config", "core.bare", "false")
    if url:
        git(top, "config", "remote.origin.url", url)
        git(top, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
    # 심볼릭이던 것이 보통 ref 로 굳어 와 다시는 안 움직인다.
    git(top, "update-ref", "-d", "refs/remotes/origin/HEAD")
    kept = git(top, "for-each-ref", "--format=%(refname) %(objectname)", "refs/kept/")[1].split()
    order = sorted(zip(kept[::2], kept[1::2]), key=lambda r: int(r[0].rpartition("-")[2]) if "-" in r[0] else 0, reverse=True)
    for name, sha in order:
        if name.startswith("refs/kept/stash"):
            git(dst, "stash", "store", "-m", git(top, "log", "-1", "--format=%s", sha)[1].strip() or "stash", sha, ok=(0, 1, 128))
        git(top, "update-ref", "-d", name)


def set_head(wt, branch, sha):
    if branch:
        git(wt, "symbolic-ref", "HEAD", "refs/heads/" + branch)
    else:
        git(wt, "update-ref", "--no-deref", "HEAD", sha)


def grow(row, to, url):
    """저장소를 `to` 에 복제하고 `row` 를 펼친다. 알릴 말을 돌려준다."""
    branch, sha, note = stand(row)
    with _whole(to):
        clone(row.git, to, url)
        set_head(to, branch, sha)
        spread(to, row.commit or sha)
    return note


def code_at(copy):
    """관제소의 코드가 든 `(사본 저장소, 요약의 커밋)`. 없으면 `Refused`."""
    sha = str(copy.m.get("code") or "")
    if not re.fullmatch(r"[0-9a-f]{40,64}", sha):
        raise Refused("요약에 관제소의 코드 커밋이 없다")
    git_dir = next((g for g in copy.repos.values() if git(g, "cat-file", "-e", f"{sha}:console.py", ok=(0, 1, 128))[0] == 0), None)
    if git_dir is None:
        raise Refused(f"사본의 저장소에 관제소의 코드 커밋 {sha[:12]} 이 없다")
    return git_dir, sha


def unpack(root, top):
    """요약의 커밋에 있는 관제소의 코드를 `top/<커밋 앞 12자>` 에 푼다 → 그 자리. 이미 풀었으면 그대로 쓴다."""
    git_dir, sha = code_at(Copy(root))
    to = os.path.join(top, sha[:12])
    if os.path.isdir(to):
        return to
    os.makedirs(top, mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=top, prefix=".new-") as tmp:
        git(git_dir, "archive", "--format=tar", "-o", os.path.join(tmp, "code.tar"), sha)
        with tarfile.open(os.path.join(tmp, "code.tar")) as t:
            t.extractall(os.path.join(tmp, "code"), filter="tar")
        os.rename(os.path.join(tmp, "code"), to)
    return to


def ssh_odd(conf):
    """`ssh -G` 가 푼 설정 `conf` 에서 주소, 사용자, 포트만으로는 못 닿는 까닭, 없으면 빈 글."""
    if any(conf.get(k, "none") != "none" for k in ("proxycommand", "proxyjump")):
        return "proxy"
    return "hostkeyalias" if conf.get("hostkeyalias") else ""


# ── 사본 폴더 ────────────────────────────────────────────────────────────

class Copy:
    """사본 폴더 하나. 빠진 조각은 빈 값으로 읽고 `gaps` 에 한 줄씩 남긴다."""

    def __init__(self, root):
        self.root, self.gaps = root, []
        try:
            with open(self.at("manifest.json"), encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            m = None
        if not isinstance(m, dict):
            m = {}
            self.gaps.append("요약(manifest.json)이 없거나 깨졌다 — 원래 자리와 원격 주소를 몰라 이름으로 짐작한다")
        self.m = m
        self.home = m.get("home") if isinstance(m.get("home"), str) else ""
        self.console_home = m.get("console_home") if isinstance(m.get("console_home"), str) else HOME_GUESS
        top = self.at("repo")
        self.repos = {n[:-4]: os.path.join(top, n) for n in self.names("repo")
                      if n.endswith(".git") and os.path.isfile(os.path.join(top, n, "HEAD"))}

    def at(self, *parts):
        return os.path.join(self.root, *parts)

    def names(self, *parts):
        try:
            return sorted(os.listdir(self.at(*parts)))
        except OSError:
            return []

    def rows(self, key):
        """요약의 목록 칸 — 사전만."""
        v = self.m.get(key)
        return [r for r in v if isinstance(r, dict)] if isinstance(v, list) else []

    def paths(self, key):
        return {r["name"]: r["path"] for r in self.rows(key) if isinstance(r.get("name"), str) and isinstance(r.get("path"), str)}

    def keeps(self):
        return [n for n in self.names("db", "keep") if KEEP_RE.fullmatch(n)]

    def repo(self, key):
        return next((r for r in self.rows("repos") if r.get("key") == key), {})

    def worktrees(self):
        """떠 둔 것 모두와, 요약에만 있는 깨끗한 워크트리."""
        out = [r for k, g in self.repos.items() for r in snapped(k, g)]
        have = {(r.repo, r.id) for r in out}
        for w in self.rows("worktrees"):
            key, wid = w.get("repo"), w.get("id")
            if key in self.repos and isinstance(wid, str) and (key, wid) not in have and not w.get("commit"):
                out.append(Row(key, self.repos[key], wid, "", w.get("branch"), w.get("head"), None, 0, 0))
        return out


def find_root(given):
    """사본 폴더 — 준 자리, 아니면 이 파일이 든 사본, 아니면 이 PC 의 정해진 자리. 없으면 None."""
    here = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    own = [here] if os.path.basename(os.path.dirname(os.path.realpath(__file__))) == "bin" else []
    for root in [os.path.abspath(os.path.expanduser(given))] if given else own + [os.path.expanduser(DEFAULT_ROOT)]:
        if any(os.path.isdir(os.path.join(root, p)) for p in PARTS):
            return root
    return None


def age(sec):
    for unit, size in (("일", 86400), ("시간", 3600), ("분", 60)):
        if sec >= size:
            return f"{int(sec // size)}{unit}"
    return "1분 미만"


def show(copy):
    now, m = time.time(), copy.m
    print(f"사본: {copy.root}")
    if m:
        at = m.get("at")
        when = f"{datetime.datetime.fromtimestamp(at):%Y-%m-%d %H:%M}({age(now - at)} 전)" if isinstance(at, (int, float)) else "모름"
        print(f"마지막 회차: {when} · {m.get('host') or '?'}" + ("" if m.get("complete") else " · 다 못 보낸 회차다: "
              + ", ".join(map(str, m.get("failed") or ["까닭 모름"]))))
    for g in copy.gaps:
        print("! " + g)
    keeps = copy.keeps()
    print(f"\nDB 벌 {len(keeps)}" + ("" if copy.names("db", "cur") else " (방금 보낸 DB 는 없다)"))
    for k in reversed(keeps):
        print("  " + k)
    print(f"\n저장소 {len(copy.repos)}")
    for k, g in copy.repos.items():
        print(f"  {k:<20} 브랜치 {len(branches(g))}  {copy.repo(k).get('path') or ''}".rstrip())
    rows = sorted(copy.worktrees(), key=lambda r: (r.repo, r.commit is None, -r.at, r.id))
    print(f"\n워크트리 {len(rows)}")
    for r in rows:
        what = f"{age(now - r.at)} 전 · 파일 {changed(r)}" if r.commit else "깨끗함"
        print(f"  {r.repo}:{r.id} · {r.branch or '브랜치 없음'} · {what}")
    return 0


# ── 통째로 세우기 ────────────────────────────────────────────────────────

def place(copy, base, text, under=""):
    """요약에 적힌 원래 자리 → `base`(새 홈) 아래의 자리. 홈 밖에 있던 것은 `outside/` 아래로 간다."""
    if os.path.isabs(text):
        home = copy.home.rstrip("/")
        inside = home and (text == home or text.startswith(home + "/"))
        full = os.path.join(base, os.path.relpath(text, home)) if inside else os.path.join(base, "outside", text.lstrip("/"))
    else:
        full = os.path.join(place(copy, base, under) if under else base, text)
    full = os.path.normpath(full)
    if full != base and not full.startswith(base.rstrip("/") + "/"):
        raise Refused(f"요약에 적힌 자리가 밖을 가리킨다: {text}")
    return full


def weave(src, dst):
    """`dst` 를 `src` 로 잇는다. 되살린 저장소가 그 폴더를 이미 품고 있으면(`~/.claude` 를 저장소로 쓰는 홈) 없는 것만 안쪽에서 잇는다."""
    if not os.path.lexists(dst):
        os.symlink(src, dst)
    elif os.path.isdir(dst) and not os.path.islink(dst) and os.path.isdir(src):
        for name in os.listdir(src):
            weave(os.path.join(src, name), os.path.join(dst, name))


def check_db(path):
    try:
        c = sqlite3.connect("file:" + path.replace("%", "%25").replace("?", "%3f").replace("#", "%23") + "?mode=ro&immutable=1", uri=True)
        with contextlib.closing(c):
            got = [r[0] for r in c.execute("PRAGMA integrity_check")]
    except sqlite3.Error as e:
        return str(e)
    return "" if got == ["ok"] else str(got[0])[:200]


class _Build:
    def __init__(self, copy, base, link):
        self.copy, self.base, self.link, self.bad = copy, base, link, 0

    def say(self, text, bad=False):
        self.bad += bad
        print(("! " if bad else "  ") + text, flush=True)

    def tree(self, src, dst, what):
        if not os.path.isdir(src):
            return self.say(f"{what}: 사본에 없다", True)
        try:
            shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True, ignore=shutil.ignore_patterns(PARTIAL))
        except (OSError, shutil.Error) as e:
            rows = e.args[0] if isinstance(e, shutil.Error) and isinstance(e.args[0], list) else [("", "", e)]
            return self.say(f"{what}: {len(rows)}개를 못 옮겼다 — {str(rows[0][2])[:200]}", True)
        self.say(f"{what} → {dst}")

    def dbs(self, at):
        c, home = self.copy, self.copy.console_home
        src = c.at("db", "keep", at) if at else c.at("db", "cur")
        if not at and not c.names("db", "cur") and c.keeps():
            src = c.at("db", "keep", c.keeps()[-1])
            self.say(f"방금 보낸 DB 가 없어 벌 {c.keeps()[-1]} 을 쓴다")
        paths, out = c.paths("dbs"), {}
        names = [n for n in sorted(os.listdir(src)) if os.path.isfile(os.path.join(src, n))] if os.path.isdir(src) else []
        for name in sorted(set(paths) - set(names)):
            self.say(f"DB {name}: 사본에 없다", True)
        if not names and not paths:
            self.say("DB 가 사본에 없다", True)
        for name in names:
            dst = place(c, self.base, paths.get(name, name), home)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(os.path.join(src, name), dst)
            os.chmod(dst, 0o600)
            why = check_db(dst)
            self.say(f"DB {name} → {dst} · " + (f"깨졌다({why}) — `--at <벌>` 로 다른 벌을 써 본다" if why else "검사 통과"), bool(why))
            out[name] = dst
        return out

    def trees(self):
        c, paths, out = self.copy, self.copy.paths("trees"), {}
        for name in sorted(set(paths) | set(c.names("state"))):
            out[name] = place(c, self.base, paths.get(name, name), c.console_home)
            self.tree(c.at("state", name), out[name], f"상태 {name}")
        return out

    def secrets(self):
        c, paths, out = self.copy, self.copy.paths("secrets"), {}
        names = [n for n in c.names("secrets") if not n.startswith(".")]      # 쓰다 끊긴 임시 파일
        if not names:
            self.say("비밀값은 사본에 없다 — 관제소를 진짜로 켜려면 토큰과 인증서를 손으로 넣는다")
        for name in names:
            dst = place(c, self.base, paths.get(name) or os.path.join("secrets-from-copy", name), c.console_home)
            os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
            with open(c.at("secrets", name), "rb") as f:
                data = f.read()
            with contextlib.suppress(FileNotFoundError):         # 상태 트리가 같은 이름을 놓았으면 권한이 넓을 수 있다
                os.unlink(dst)
            fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            out[name] = dst
            self.say(f"비밀값 {name} → {dst}")
        return out

    def repos(self):
        c, out = self.copy, {}
        try:
            rows = c.worktrees()
        except Refused as e:
            rows = []
            self.say(f"떠 둔 것을 못 읽었다 — {e}", True)
        for key in [r["key"] for r in c.rows("repos") if isinstance(r.get("key"), str) and r["key"] not in c.repos]:
            self.say(f"저장소 {key}: 사본에 없다", True)
        for key, g in c.repos.items():
            info = c.repo(key)
            dst = place(c, self.base, info.get("path") or os.path.join("git", key))
            try:
                need_empty(dst)
                row = next((r for r in rows if r.repo == key and r.id == MAIN_ID), None)
                if row is None:
                    have = branches(g)
                    b = next((b for b in (info.get("base"), "main", "master", "develop", *have) if b in have), None)
                    if b is None:
                        raise Refused("브랜치가 하나도 없다")
                    row = Row(key, g, "", "", b, None, None, 0, None)
                note = grow(row, dst, info.get("url") or "")
            except (Refused, OSError) as e:
                self.say(f"저장소 {key}: {e}", True)
                continue
            out[key] = dst
            self.say(f"저장소 {key} → {dst}" + (f" · {note}" if note else ""))
        return out

    def others(self):
        """대화 기록과 도는 회차의 것. 대화 기록의 자리들을 돌려준다."""
        c, paths, out = self.copy, self.copy.paths("projects"), []
        for name in sorted(set(paths) | set(c.names("projects"))):
            dst = place(c, self.base, paths.get(name) or os.path.join("." + name, "projects"))
            src = c.at("projects", name)
            out.append(dst)
            if self.link and os.path.isdir(src):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                weave(src, dst)
                self.say(f"대화 기록 → {dst} (사본으로 잇는 링크)")
            else:
                self.tree(src, dst, "대화 기록")
        for name, default in (("proof", ".cache/session-proof"), ("scratch", ".cache")):
            if c.names(name):
                self.tree(c.at(name), place(c, self.base, c.m.get(name) or default), "증거" if name == "proof" else "임시 자리")
        return out


def guide(b, dbs, trees, secrets, repos, projects):
    """켤 때의 환경변수와 명령. 세션 발사, 머지 일꾼, 배치, 알림을 막는 것은 `flow_copy_console.py` 다."""
    c, db = b.copy, dbs.get("tracker.db")
    script = next((p for p in (os.path.join(d, "tests", "live", "flow_copy_console.py") for d in repos.values()) if os.path.isfile(p)), None)
    if not db:
        return print("\n이슈 DB 가 없어 콘솔을 열 수 없다.")
    home = place(c, b.base, c.console_home)
    env = {"WATCHDOG_HOME": home, **{ENV_OF[n]: p for n, p in trees.items() if n in ENV_OF},
           "WATCHDOG_CLAUDE_PROJECTS": projects[0] if projects else os.path.join(b.base, ".claude", "projects"),
           "WATCHDOG_CLAUDE_SESSIONS": os.path.join(b.base, ".claude", "sessions"),
           "WATCHDOG_PC_KEY": os.path.join(b.base, "no-key"),            # 등록한 PC 를 부르지 않게
           "COPY_RUN_ROOT": os.path.join(b.base, "console-run")}
    token = secrets.get("token")
    if not token:                                                         # 토큰이 없으면 콘솔이 안 뜬다
        token = os.path.join(b.base, "view-token")
        with os.fdopen(os.open(token, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(os.urandom(24).hex() + "\n")
        b.say(f"토큰이 사본에 없어 이 자리에서만 쓸 것을 새로 만들었다 → {token}")
    env["WATCHDOG_TOKEN_FILE"] = token
    if "usage.db" in dbs:
        env["WATCHDOG_USAGE_DB"] = dbs["usage.db"]
    if "tls.crt" in secrets and "tls.key" in secrets:
        env.update(WATCHDOG_TLS_CERT=secrets["tls.crt"], WATCHDOG_TLS_KEY=secrets["tls.key"])
    print("\n아무것도 켜지 않았다. 화면만 여는 명령은 아래다(세션 발사, 머지 일꾼, 배치, 알림은 막혀 있다). HOME 은 바꾸지 않는다.\n")
    print("env " + " \\\n    ".join(f"{k}={shlex.quote(v)}" for k, v in env.items())
          + f" \\\n    python3 {shlex.quote(script or '<관제소>/tests/live/flow_copy_console.py')} 8199 {shlex.quote(db)}")
    if not script:
        print("\n되살린 저장소에 관제소 코드가 없다 — 관제소 저장소를 받아 그 자리를 적는다.")
    print(f"\n주소는 https://127.0.0.1:8199 다(인증서가 없으면 http). DB 에 적힌 저장소 자리는 원래의 {c.home or '홈'} 아래 그대로다.")


def restore(copy, base, at, link):
    need_empty(base)
    if at and at not in copy.keeps():
        raise Refused(f"그런 벌이 없다: {at}. 있는 것: {', '.join(copy.keeps()) or '없음'}")
    base = os.path.realpath(base)
    if (base + "/").startswith(os.path.realpath(copy.root) + "/"):
        raise Refused("사본 폴더 안에는 세우지 않는다")
    os.makedirs(base, mode=0o700, exist_ok=True)
    b = _Build(copy, base, link)
    print(f"{copy.root} 의 사본을 {base} 에 세운다.")
    for g in copy.gaps:
        b.say(g, True)
    if copy.m and not copy.m.get("complete"):
        b.say("마지막 회차가 다 보내지 못했다: " + ", ".join(map(str, copy.m.get("failed") or [])), True)
    dbs, trees = b.dbs(at), b.trees()
    secrets, repos = b.secrets(), b.repos()
    home = place(copy, base, copy.console_home)
    os.makedirs(home, mode=0o700, exist_ok=True)
    with open(os.path.join(home, COPY_OF), "w", encoding="utf-8") as f:
        f.write(f"{copy.root}\n")
    guide(b, dbs, trees, secrets, repos, b.others())
    if b.bad:
        print(f"\n빠지거나 틀린 것 {b.bad}개(위의 ! 줄).", file=sys.stderr)
    return 1 if b.bad else 0


def worktree(copy, name, to):
    row = pick(copy.worktrees(), copy.repos, name)
    to = os.path.abspath(os.path.expanduser(to or folder(row)))
    need_empty(to)
    url = copy.repo(row.repo).get("url") or ""
    note = grow(row, to, url)
    told(row, to, note)
    if not url:
        print("! 원격 주소를 몰라 origin 을 비워 두었다")
    return 0


def told(row, to, note):
    print(f"{label(row)} → {to}")
    print(f"  커밋 안 한 변경 {changed(row)}개를 펼쳤다({age(time.time() - row.at)} 전에 뜬 것)" if row.commit
          else "  떠 둔 것이 없다 — 커밋된 그대로다")
    if note:
        print("  " + note)


def parser(prog="console-copy"):
    ap = argparse.ArgumentParser(prog=prog, description="관제소의 사본에서 되살린다.")
    ap.add_argument("--copy", metavar="자리", help=f"사본 폴더(기본: 이 파일이 든 사본, 없으면 {DEFAULT_ROOT})")
    ap.add_argument("--to", metavar="자리", help="--worktree 를 펼칠 빈 자리(기본: 지금 폴더 아래 워크트리 이름)")
    ap.add_argument("--at", metavar="벌", help="--restore 가 쓸 DB 벌(기본: 마지막으로 보낸 DB)")
    ap.add_argument("--link", action="store_true", help="--restore 가 대화 기록을 복사하지 않고 사본으로 잇는다")
    act = ap.add_mutually_exclusive_group(required=True)
    act.add_argument("--list", action="store_true", help="되살릴 수 있는 것을 늘어놓는다")
    act.add_argument("--worktree", metavar="이름", help="워크트리 하나를 떠 둔 변경까지 펼친다")
    act.add_argument("--restore", metavar="자리", help="콘솔이 읽을 자료를 빈 자리에 통째로 세운다")
    act.add_argument("--watch", choices=("on", "off", "status"), help="관제소가 사라지면 폰에 알리는 타이머를 깔고 걷고 본다")
    return ap, act


def run(a, root):
    if a.watch:
        path = next((p for p in (os.path.join(d, "copywatch.py") for d in (os.path.join(root, "bin"), os.path.dirname(os.path.realpath(__file__))))
                     if os.path.isfile(p)), None)
        if path is None:
            raise Refused("사본에 copywatch.py 가 없다 — 관제소가 사본을 한 번 더 보낸 뒤 다시 한다")
        spec = importlib.util.spec_from_file_location("copywatch", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.watch(root, a.watch)
    copy = Copy(root)
    if a.list:
        return show(copy)
    if a.worktree is not None:
        return worktree(copy, a.worktree, a.to)
    return restore(copy, os.path.abspath(os.path.expanduser(a.restore)), a.at, a.link)


def main(argv=None):
    sys.stdout.reconfigure(errors="replace")
    a = parser()[0].parse_args(argv)
    root = find_root(a.copy)
    if root is None:
        print(f"사본이 없다: {a.copy or DEFAULT_ROOT} — `--copy <자리>` 로 사본 폴더를 준다", file=sys.stderr)
        return 2
    try:
        return run(a, root)
    except (Refused, OSError) as e:
        print(f"못 했다: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
