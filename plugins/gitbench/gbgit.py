"""작업대 git 실행기 — 경로와 인자만 받는 순수 함수 묶음. 화면·HTTP·설정을 모른다.

`config`·`ui`·`console` 을 import 하지 않는다(임시 저장소만으로 시험하려는 것이다).
모든 호출은 `git -C <경로> <인자…>` 를 셸 없이 실행하고, 사람이 준 값은 호출한 쪽이
`--end-of-options` 또는 `--` 뒤에 둔다.
"""
import os
import re
import signal
import subprocess
import tempfile
import threading
from collections import namedtuple

READ_T = 60        # 읽기
MERGE_T = 120      # 머지·빨리감기·`fetch .`
NET_T = 180        # fetch·push·ls-remote

Run = namedtuple("Run", "rc out err")

_ERR_CAP = 2000    # 오류 글에 싣는 출력 길이
_hook = None


class GitError(Exception):
    """git 실행이 끝내 실패한 것 — `status` 는 HTTP 로 번역할 값, `extra` 는 `current`·`dirty`·`output` 가운데 있는 것."""

    def __init__(self, status: int, msg: str, **extra):
        super().__init__(msg)
        self.status = status
        self.msg = msg
        self.extra = extra


def set_hook(fn) -> None:
    """시험 훅 — 매 실행 직전에 `fn(argv, env)` 를 부른다(인자를 기록하거나 상태를 바꿔 끼어든다). None 이면 끈다."""
    global _hook
    _hook = fn


def _text(b) -> str:
    if b is None:
        return ""
    if isinstance(b, str):
        return b
    return b.decode("utf-8", "replace")


# 물려받은 git 위치 변수 — 훅·다른 git 프로세스 안에서 불리면 `GIT_DIR` 등이 `-C` 자리를 덮는다. 매 실행에서 뗀다.
# 핵심 `config._GIT_LOCATION_ENV` 와 같은 목록이다(이 모듈은 config 를 import 하지 않는 층이라 복사해 둔다).
_GIT_LOCATION_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX")


def _env(write: bool, extra: dict | None) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_ENV}
    env.update({
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C",
        "GIT_EDITOR": "true",
        "GIT_MERGE_AUTOEDIT": "no",
        "GIT_PAGER": "cat",
    })
    if write:
        env.pop("GIT_OPTIONAL_LOCKS", None)       # 쓰기는 선택적 잠금을 끄지 않는다
    else:
        env["GIT_OPTIONAL_LOCKS"] = "0"           # 읽기는 index 를 새로 쓰지 않게
    if extra:
        env.update(extra)
    return env


_held = threading.local()


def hold(tie) -> None:
    """이 스레드의 쓰기 git 을 띄우는 법을 바꾼다 — `tie(argv, 시한)` → `(argv, Popen 에 더할 값)`, 되돌리려면 None. 부른 프로세스가 먼저 죽어도 그 git 이
    끝날 때까지 쓰기 잠금을 남기려는 것이다(`gblock.writing`)."""
    _held.tie = tie


def _exec(path: str, args: list[str], env: dict, timeout, cap: int, tie=None) -> Run:
    argv = ["git", "-C", path, *args]
    if _hook is not None:
        _hook(argv, env)
    argv, more = tie(argv, timeout) if tie else (argv, {"start_new_session": True})
    try:
        # 새 세션(프로세스 묶음)으로 띄워 시간 초과 때 git 아래 자식(ssh·별칭 셸)까지 함께 죽인다
        p = subprocess.Popen(argv, shell=False, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **more)
    except OSError as e:
        raise GitError(500, f"git 실행 실패: {e}") from None
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            out, err = p.communicate(timeout=5)    # 죽은 묶음을 거두고 그때까지 받은 출력
        except subprocess.TimeoutExpired as e:
            # 묶음 밖(setsid)으로 나간 후손이 파이프를 쥐고 있다 — 기다리지 않고 받은 만큼만
            out, err = e.stdout, e.stderr
            for f in (p.stdout, p.stderr):
                f.close()
            p.wait()                               # git 자신은 SIGKILL 로 이미 죽었다
        raise GitError(504, f"git 시간 초과: {args[0]}",
                       output=(_text(out) + _text(err))[:cap]) from None
    return Run(p.returncode, _text(out)[:cap], _text(err)[:cap])


def _ssh_batch_needed(path: str, env: dict, cap: int) -> bool:
    """`GIT_SSH_COMMAND`·`GIT_SSH`·`core.sshCommand` 가 모두 없을 때만 BatchMode 를 둔다(사용자 ssh 설정을 존중)."""
    if env.get("GIT_SSH_COMMAND") or env.get("GIT_SSH"):
        return False
    r = _exec(path, ["config", "--get", "core.sshCommand"],
              _env(False, None), READ_T, cap)
    return not (r.rc == 0 and r.out.strip())


def run(path: str, args: list[str], *, write: bool = False, net: bool = False,
        timeout: int = READ_T, ok: tuple[int, ...] | None = (0,),
        env_extra: dict | None = None, cap: int = 64 * 1024 * 1024) -> Run:
    """`git -C path args…` 를 실행해 `Run(rc, out, err)` 를 돌려준다.

    `ok=None` 이면 모든 종료코드를 받는다. 시간 초과는 504, 실행 실패(OSError)는 500,
    `ok` 밖 종료코드는 500 + stderr(없으면 stdout) 앞 2000자."""
    env = _env(write, env_extra)
    if net and _ssh_batch_needed(path, env, cap):
        env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
        if env_extra:
            env.update(env_extra)                  # 호출자 지정이 마지막에 이긴다
    r = _exec(path, args, env, timeout, cap, getattr(_held, "tie", None) if write else None)
    if ok is not None and r.rc not in ok:
        body = (r.err or r.out)[:_ERR_CAP]
        raise GitError(500, f"git {args[0]} 실패: {body}", output=(r.out + r.err)[:cap])
    return r


# ---------------------------------------------------------------- 읽기

DIFF_CAP = 512 * 1024          # 파일 차이 응답 상한(바이트)
SEP = "\x1f"                   # for-each-ref·log 필드 구분
REC = "\x1e"                   # log 항목 구분
_REF_ROOT = re.compile(r"^refs/(heads|remotes|tags)/[^/]")
_SHA_RE = re.compile(r"^[0-9a-f]{4,64}\Z")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
HEX_SHA = re.compile(r"^[0-9a-f]{40,64}\Z")   # `$` 는 끝 줄바꿈을 받는다


def check_ref_text(s) -> str:
    """ref 글자 1차 검사 — 문자열·비지 않음·512자 이하·`-` 시작 금지·제어문자 금지, 어기면 400."""
    if not isinstance(s, str) or not s:
        raise GitError(400, "ref 가 잘못됨")
    if len(s) > 512:
        raise GitError(400, "ref 가 너무 김(512자 초과)")
    if s.startswith("-"):
        raise GitError(400, f"ref 가 잘못됨: {s[:40]}")
    if _CTRL.search(s):
        raise GitError(400, "ref 에 제어문자가 있음")
    return s


def check_ref_format(path, ref) -> str:
    """ref 의 꼴만 검사한다(저장소에 있는지는 안 본다) — 글자 1차 검사, `refs/` 로 시작하면 위치와
    `check-ref-format` 까지. 어기면 400. `resolve_ref` 의 앞 단계이고, 이것을 지난 ref 를 resolve_ref 가
    400 으로 거절하면 그것은 「찾을 수 없음」뿐이다."""
    check_ref_text(ref)
    if ref.startswith("refs/"):
        if not _REF_ROOT.match(ref):
            raise GitError(400, f"{ref} 는 refs/heads·refs/remotes·refs/tags 아래여야 함")
        if run(str(path), ["check-ref-format", ref], ok=(0, 1)).rc != 0:
            raise GitError(400, f"{ref} 이름이 잘못됨")
    return ref


def resolve_ref(path, ref: str) -> tuple[str, str]:
    """ref 를 (전체 ref, 커밋 sha) 로 푼다. 이후 명령엔 이 sha 만 넘긴다.

    `refs/` 로 시작하면 위치 검사 → `check-ref-format` → 정확히 그 이름이 있는지(`~1`·`^{tree}` 같은
    리비전 꼬리 차단) → `rev-parse`. 짧은 이름은 git 의 풀이 순서(태그 → 브랜치 → 원격)로 전체 이름을 정한다."""
    path = str(path)
    check_ref_format(path, ref)
    if ref.startswith("refs/"):
        names = run(path, ["for-each-ref", "--format=%(refname)", ref]).out.split("\n")
        if ref not in names:
            raise GitError(400, f"{ref} 를 찾을 수 없음")
        full = ref
    else:
        # git 의 이름 풀이 순서(태그 → 브랜치 → 원격)대로 정확히 있는 것을 고른다.
        # `--symbolic-full-name` 은 같은 이름이 둘이면 모호하다며 실패해서 직접 가린다.
        full = next((c for c in (f"refs/{k}/{ref}" for k in ("tags", "heads", "remotes"))
                     if run(path, ["show-ref", "--verify", "--quiet", c], ok=(0, 1, 128)).rc == 0), None)
        if full is None:
            raise GitError(400, f"{ref} 를 찾을 수 없음")
    r = run(path, ["rev-parse", "--verify", "--quiet", "--end-of-options", full + "^{commit}"],
            ok=(0, 1, 128))
    sha = r.out.strip()
    if r.rc != 0 or not HEX_SHA.match(sha):
        raise GitError(400, f"{ref} 를 찾을 수 없음")
    return full, sha


def current(path) -> str | None:
    """현재 브랜치의 짧은 이름(빈 저장소면 아직 없는 이름). detached 면 None."""
    r = run(str(path), ["symbolic-ref", "--quiet", "--short", "HEAD"], ok=(0, 1))
    return r.out.strip() or None if r.rc == 0 else None


def head_sha(path) -> str | None:
    """HEAD 커밋 sha. 커밋이 없는 저장소면 None."""
    r = run(str(path), ["rev-parse", "--verify", "--quiet", "HEAD"], ok=(0, 1, 128))
    return r.out.strip() if r.rc == 0 and r.out.strip() else None


def dirty_files(path) -> list[str]:
    """추적 파일의 변경 목록(추적 안 된 파일은 안 센다). R/C 의 옛 경로는 건너뛴다."""
    out = run(str(path), ["status", "--porcelain=v1", "-z", "--untracked-files=no",
                          "--ignore-submodules=dirty"]).out
    toks = out.split("\0")
    files, i = [], 0
    while i < len(toks):
        t = toks[i]
        i += 1
        if len(t) < 4:
            continue
        files.append(t[3:])
        if t[0] in "RC" or t[1] in "RC":
            i += 1                                   # 다음 토큰은 옛 경로
    return files


def _read_small(p: str) -> str | None:
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def toplevel(path) -> str:
    """이 작업 폴더의 최상위 실제 경로(못 읽으면 받은 경로의 실제 경로)."""
    path = str(path)
    return os.path.realpath(run(path, ["rev-parse", "--show-toplevel"], ok=(0, 128)).out.strip() or path)


def common_dir(path) -> str | None:
    """이 저장소의 git 공통 폴더 실제 경로(`--git-common-dir`). linked worktree 는 본 저장소와 같은 값이 나온다 —
    브랜치 ref 를 함께 쓴다는 뜻이다. 못 읽으면(git 저장소가 아님·폴더 없음) None."""
    try:
        r = run(str(path), ["rev-parse", "--path-format=absolute", "--git-common-dir"], ok=(0, 128))
    except GitError:
        return None
    out = r.out.strip()
    return os.path.realpath(out) if r.rc == 0 and out else None


def worktree_states(path) -> dict[str, dict]:
    """전체 ref → `{"path": 다른 작업 폴더 경로|None, "busy": "rebase"|"bisect"|None}`.

    rebase 중인 작업 폴더는 목록에 detached 로만 보이므로 관리 폴더의 `rebase-*/head-name`·
    `BISECT_START` 를 따로 읽는다. 이 폴더 자신의 busy 도 담고(경로는 None), busy 없는 항목은
    이 폴더가 아닌 작업 폴더가 체크아웃한 브랜치만 담는다."""
    path = str(path)
    here = toplevel(path)
    common = run(path, ["rev-parse", "--path-format=absolute", "--git-common-dir"]).out.strip()
    out = run(path, ["worktree", "list", "--porcelain", "-z"]).out
    entries, cur = [], {}
    for f in out.split("\0"):
        if not f:
            if cur:
                entries.append(cur)
                cur = {}
            continue
        k, _, v = f.partition(" ")
        cur[k] = v
    if cur:
        entries.append(cur)
    # 관리 폴더 매칭 — 목록 순서가 아니라 `gitdir` 파일의 경로로
    mgmt = {}
    wdir = os.path.join(common, "worktrees")
    if os.path.isdir(wdir):
        for n in os.listdir(wdir):
            g = _read_small(os.path.join(wdir, n, "gitdir"))
            if g:
                mgmt[os.path.realpath(os.path.dirname(g))] = os.path.join(wdir, n)
    states: dict[str, dict] = {}
    plain: list[tuple[str, str]] = []
    for idx, e in enumerate(entries):
        p = os.path.realpath(e.get("worktree", ""))
        gdir = common if idx == 0 else mgmt.get(p)
        is_here = p == here
        busy_ref = busy = None
        if gdir:
            for sub in ("rebase-merge", "rebase-apply"):
                hn = _read_small(os.path.join(gdir, sub, "head-name"))
                if hn and hn.startswith("refs/heads/"):
                    busy_ref, busy = hn, "rebase"
                    break
            if busy is None:
                bs = _read_small(os.path.join(gdir, "BISECT_START"))
                if bs and not HEX_SHA.match(bs):
                    busy_ref = bs if bs.startswith("refs/") else "refs/heads/" + bs
                    busy = "bisect"
        if busy_ref:
            states[busy_ref] = {"path": None if is_here else p, "busy": busy}
        elif not is_here and e.get("branch", "").startswith("refs/"):
            plain.append((e["branch"], p))
    for b, p in plain:
        states.setdefault(b, {"path": p, "busy": None})
    return states


def is_ancestor(path, a: str, b: str) -> bool:
    """a 가 b 에 들어 있나(`merge-base --is-ancestor`). 어느 쪽을 못 풀면(rc 128) 거짓. 인자는 git 이 낸 이름·sha 만."""
    return run(str(path), ["merge-base", "--is-ancestor", a, b], ok=(0, 1, 128)).rc == 0


def refs(path) -> dict:
    """브랜치·태그 트리 — 로컬·원격·태그 목록과 현재 브랜치. 앞섬·뒤짐은 로컬 추적 ref 기준(fetch 안 함).

    로컬 행의 `merged` 는 `git branch -d` 의 판정 그대로다 — upstream 이 풀리면 그 upstream 에(`merge-base --is-ancestor`),
    아니면(없음·지워짐) HEAD 에(`for-each-ref --merged`) 끝 커밋이 들어 있음. HEAD 도 없으면 거짓. 지우기 미리보기와 같다."""
    path = str(path)
    cur = current(path)
    head = head_sha(path)
    states = worktree_states(path)
    local = []
    in_head = set()
    if head:                                          # HEAD 에 들어 있는 브랜치는 한 번에(upstream 이 없는 행이 쓴다)
        in_head = set(run(path, ["for-each-ref", "--format=%(refname)", "--merged=" + head,
                                 "refs/heads"]).out.split("\n"))
    out = run(path, ["for-each-ref", "--format=" + SEP.join(
        ["%(refname)", "%(objectname)", "%(committerdate:iso-strict)", "%(subject)",
         "%(upstream:short)", "%(upstream:track,nobracket)", "%(upstream)"]), "refs/heads"]).out
    for line in out.split("\n"):
        if not line:
            continue
        ref, sha, date, subject, up, track, up_full = (line.split(SEP) + [""] * 7)[:7]
        m_a, m_b = re.search(r"ahead (\d+)", track), re.search(r"behind (\d+)", track)
        st = states.get(ref) or {}
        gone = "gone" in track
        local.append({
            "ref": ref, "name": ref[len("refs/heads/"):], "sha": sha, "date": date, "subject": subject,
            "upstream": up or None, "ahead": int(m_a.group(1)) if m_a else 0,
            "behind": int(m_b.group(1)) if m_b else 0, "gone": gone,
            "worktree": st.get("path"), "worktreeBusy": st.get("busy"),
            "merged": is_ancestor(path, sha, up_full) if up_full and not gone else ref in in_head,
        })
    remotes = [x for x in run(path, ["remote"]).out.split("\n") if x]
    by_len = sorted(remotes, key=len, reverse=True)
    remote = []
    out = run(path, ["for-each-ref", "--format=" + SEP.join(
        ["%(refname)", "%(objectname)", "%(committerdate:iso-strict)", "%(symref)", "%(subject)"]),
        "refs/remotes"]).out
    for line in out.split("\n"):
        if not line:
            continue
        ref, sha, date, symref, subject = (line.split(SEP) + [""] * 5)[:5]
        if symref:
            continue                                  # origin/HEAD
        name = ref[len("refs/remotes/"):]
        rem = next((r for r in by_len if name.startswith(r + "/")), name.split("/", 1)[0])
        remote.append({"ref": ref, "name": name, "remote": rem, "sha": sha, "date": date, "subject": subject})
    tags = []
    out = run(path, ["for-each-ref", "--sort=-creatordate", "--format=" + SEP.join(
        ["%(refname)", "%(objectname)", "%(*objectname)", "%(creatordate:iso-strict)", "%(subject)",
         "%(objecttype)", "%(*objecttype)"]), "refs/tags"]).out
    for line in out.split("\n"):
        if not line:
            continue
        ref, sha, psha, date, subject, ot, pot = (line.split(SEP) + [""] * 7)[:7]
        tags.append({"ref": ref, "name": ref[len("refs/tags/"):], "sha": psha or sha, "date": date,
                     "subject": subject, "commit": ot == "commit" or pot == "commit"})
    fh = run(path, ["rev-parse", "--path-format=absolute", "--git-path", "FETCH_HEAD"]).out.strip()
    fetch_empty = False
    try:
        st = os.stat(fh)
        # 실패한 가져오기는 FETCH_HEAD 를 0 바이트로 비우고 mtime 만 새로 쓴다 — 비었으면 시각을 내지 않는다.
        # 가져온 적이 아예 없는 것(파일 없음)과는 fetch_empty 로 가른다(받은 것 없는 성공도 0 바이트다)
        fetched = st.st_mtime if st.st_size > 0 else None
        fetch_empty = st.st_size == 0
    except OSError:
        fetched = None
    return {"current": cur, "detached": cur is None, "head": head, "remotes": remotes,
            "local": local, "remote": remote, "tags": tags, "fetched_at": fetched, "fetch_empty": fetch_empty}


def _digits(v, name: str, lo: int, hi: int) -> int:
    s = str(v)
    if not re.fullmatch(r"\d{1,12}", s):
        raise GitError(400, f"{name} 값이 잘못됨")
    return max(lo, min(hi, int(s)))


def commit_row(rec: str) -> dict:
    """`log` 한 항목(`SEP` 로 가른 7필드)을 커밋 행으로 — 읽기 화면과 쓰기 미리보기가 같은 꼴을 쓴다."""
    f = (rec.split(SEP) + [""] * 7)[:7]
    return {"sha": f[0], "parents": f[1].split(), "author": f[2], "email": f[3], "date": f[4],
            "subject": f[5], "refs": [x for x in f[6].split(", ") if x]}


def log(path, *, ref=None, not_=None, n="200", skip="0", q="", author="") -> list[dict]:
    """커밋 목록. `not_` 가 있으면 `not_..ref`(ref 에만 있는 커밋). 거르기 글은 글자 그대로 찾는다."""
    path = str(path)
    count = _digits(n, "n", 1, 1000)
    off = _digits(skip, "skip", 0, 10_000_000)
    if ref is None:
        if head_sha(path) is None:
            return []                                  # 빈 저장소
        target = "HEAD"
    else:
        target = resolve_ref(path, ref)[1]
    if not_ is not None:
        target = resolve_ref(path, not_)[1] + ".." + target
    args = ["log", "--no-color",
            "--format=" + SEP.join(["%H", "%P", "%an", "%ae", "%aI", "%s", "%D"]) + "%x1e",
            f"--max-count={count}", f"--skip={off}"]
    if q or author:
        args += ["--fixed-strings", "--regexp-ignore-case"]
    if q:
        q = str(q)[:500]
        if _CTRL.search(q):
            raise GitError(400, "필터 글에 제어문자가 있음")
        args.append("--grep=" + q)
    if author:
        author = str(author)[:200]
        if _CTRL.search(author):
            raise GitError(400, "필터 글에 제어문자가 있음")
        args.append("--author=" + author)
    args += ["--end-of-options", target, "--"]
    out = run(path, args).out
    return [commit_row(r.strip("\n")) for r in out.split(REC) if r.strip("\n")]


def _verified_sha(path: str, sha) -> str:
    if not isinstance(sha, str) or not _SHA_RE.match(sha):
        raise GitError(400, "sha 형식이 잘못됨")
    r = run(path, ["rev-parse", "--verify", "--quiet", "--end-of-options", sha + "^{commit}"],
            ok=(0, 1, 128))
    full = r.out.strip()
    if r.rc != 0 or not HEX_SHA.match(full):
        raise GitError(404, "커밋 없음")
    return full


def _commit_files(path: str, full: str, parents: list[str]) -> list[dict]:
    return diff_files(path, [parents[0], full] if parents else ["--root", full])


def diff_files(path: str, base: list[str]) -> list[dict]:
    """두 커밋 사이(또는 `--root <sha>`) 바뀐 파일 — 상태·옛 경로·±줄·바이너리. `base` 는 검증된 sha 와 고정 옵션뿐이다."""
    common = ["diff-tree", "-r", "-z", "-M", "--no-commit-id", "--no-ext-diff"]
    ns = run(path, common + ["--name-status", *base, "--"]).out.split("\0")
    files, i = [], 0
    while i < len(ns) and ns[i]:
        st = ns[i][0]
        if st in "RC":
            old, new = ns[i + 1], ns[i + 2]
            i += 3
        else:
            old, new = None, ns[i + 1]
            i += 2
        files.append({"status": st, "oldPath": old, "path": new, "add": 0, "del": 0, "binary": False})
    stat = {}
    nt = run(path, common + ["--numstat", *base, "--"]).out.split("\0")
    i = 0
    while i < len(nt) and nt[i]:
        a, d, p = (nt[i].split("\t", 2) + ["", ""])[:3]
        if p == "":                                    # 이름 바꿈: 이어서 옛·새 경로
            p = nt[i + 2] if i + 2 < len(nt) else ""
            i += 3
        else:
            i += 1
        stat[p] = (a, d)
    for f in files:
        a, d = stat.get(f["path"], ("0", "0"))
        if a == "-":
            f["binary"] = True
        else:
            f["add"], f["del"] = int(a or 0), int(d or 0)
    return files


def commit(path, sha: str) -> dict:
    """커밋 상세 — 메시지와 바뀐 파일(머지 커밋은 첫 부모 기준)."""
    path = str(path)
    full = _verified_sha(path, sha)
    out = run(path, ["show", "-s", "--no-color", "--format=" + SEP.join(
        ["%H", "%P", "%an", "%ae", "%aI", "%cn", "%ce", "%cI", "%B"]), full, "--"]).out
    f = (out.split(SEP, 8) + [""] * 9)[:9]
    parents = f[1].split()
    return {"sha": f[0], "parents": parents, "author": f[2], "email": f[3], "date": f[4],
            "committer": f[5], "committerEmail": f[6], "committerDate": f[7],
            "message": f[8].rstrip("\n"), "files": _commit_files(path, full, parents)}


def _read_capped(path: str, args: list[str], cap: int) -> tuple[bytes, bool]:
    """git 출력을 `cap` 바이트까지만 읽는다 — 넘으면 프로세스를 죽이고 (앞 cap 바이트, True)."""
    argv = ["git", "-C", path, *args]
    env = _env(False, None)
    if _hook is not None:
        _hook(argv, env)
    with tempfile.TemporaryFile() as err:          # 어느 길로 나가도 닫힌다
        try:
            p = subprocess.Popen(argv, shell=False, env=env, stdout=subprocess.PIPE, stderr=err)
        except OSError as e:
            raise GitError(500, f"git 실행 실패: {e}") from None
        timed_out = []

        def _kill():
            timed_out.append(1)
            p.kill()

        timer = threading.Timer(READ_T, _kill)
        timer.start()
        try:
            data = p.stdout.read(cap + 1)
            over = len(data) > cap
            if over:
                p.kill()
            p.stdout.close()
            p.wait()
        finally:
            timer.cancel()
        if timed_out:
            raise GitError(504, f"git 시간 초과: {args[0]}")
        if not over and p.returncode != 0:
            err.seek(0)
            raise GitError(500, f"git {args[0]} 실패: {_text(err.read())[:_ERR_CAP]}")
        return data[:cap], over


def diff(path, sha: str, file: str) -> dict:
    """한 파일의 차이(텍스트) — 512KB 에서 줄 끝까지로 잘라 `truncated`, 바이너리는 `binary`.

    잘렸는데 받은 본문(첫 hunk 머리 뒤)에 줄바꿈이 없으면 `longLine`(한 줄이 상한을 넘어 본문이 빠졌다)."""
    path = str(path)
    if (not isinstance(file, str) or not file or len(file) > 4096 or "\0" in file
            or file.startswith("/") or ".." in file.split("/")):
        raise GitError(400, "path 가 잘못됨")
    full = _verified_sha(path, sha)
    parents = run(path, ["show", "-s", "--format=%P", full, "--"]).out.split()
    entry = next((f for f in _commit_files(path, full, parents) if f["path"] == file), None)
    if entry is None:
        raise GitError(404, "이 커밋에 없는 파일")
    base = [parents[0], full] if parents else ["--root", full]
    specs = ([entry["oldPath"]] if entry["oldPath"] else []) + [file]
    raw, over = _read_capped(path, ["--literal-pathspecs", "diff-tree", "-p", "-M", "--no-color",
                                    "--no-ext-diff", "--no-textconv", "--no-commit-id", *base,
                                    "--", *specs], DIFF_CAP)
    long_line = False
    if over:
        # 첫 hunk 머리 뒤 본문에 줄바꿈이 하나도 없으면 한 줄이 상한을 넘은 것 — 자르면 본문이 통째로 빠진다
        hunk = raw.find(b"\n@@")
        if hunk >= 0:
            nl = raw.find(b"\n", hunk + 1)             # hunk 머리 줄 끝
            long_line = nl < 0 or b"\n" not in raw[nl + 1:]
        else:
            long_line = b"\n" not in raw                # 머리조차 다 못 받았으면 받은 것 전체로
        raw = raw[:raw.rfind(b"\n") + 1]               # 마지막 줄바꿈까지
    text = raw.decode("utf-8", "replace")
    while len(text.encode()) > DIFF_CAP:                # 깨진 바이트의 대체 글자로 늘어난 경우
        text = text[:text.rfind("\n", 0, len(text) - 1) + 1]
        over = True
    return {"diff": text, "truncated": over, "binary": entry["binary"], "longLine": long_line}


_BUSY_MARKS = (
    ("index.lock", "index.lock 이 있음(다른 git 작업 중)"),
    ("MERGE_HEAD", "머지가 진행 중"),
    ("rebase-merge", "rebase 가 진행 중"),
    ("rebase-apply", "rebase(am) 가 진행 중"),
    ("CHERRY_PICK_HEAD", "cherry-pick 이 진행 중"),
    ("REVERT_HEAD", "revert 가 진행 중"),
)


def busy_reason(path) -> str | None:
    """쓰기를 막는 진행 중 표지 여섯 가운데 첫째의 문구. 없으면 None(작업 폴더는 자기 git 폴더를 본다)."""
    args = ["rev-parse", "--path-format=absolute"]
    for name, _ in _BUSY_MARKS:
        args += ["--git-path", name]
    paths = run(str(path), args).out.split("\n")
    for (_, msg), p in zip(_BUSY_MARKS, paths):
        if p and os.path.exists(p):
            return msg
    return None
