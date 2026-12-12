"""작업대 쓰기 동작 — 경로와 인자만 받는 순수 함수. `config`·`ui`·`console` 을 모른다.

잠금은 부르는 쪽이 `gblock.writing` 으로 감싼다. 강제·미러·`+` 접두 refspec 은 어디에도 쓰지 않는다. 지우는 명령은
작업 폴더의 병합된 로컬 브랜치를 지우는 `branch -d --end-of-options <이름>` 하나뿐이다(`-D` 는 없다 — 병합 판정은 git 이 정본).
"""
import os
import re

import gbgit
from gbgit import GitError


def remotes(path) -> list[str]:
    """`git remote` 의 원격 이름 목록."""
    return [x for x in gbgit.run(str(path), ["remote"]).out.split("\n") if x]


def fetch(path, remote: str | None = None) -> dict:
    """가져오기 — 지우지 않는다(`--no-prune`). 실패(rc 1·128)는 예외가 아니라 `{"ok": False, "output"}`.

    remote 가 없으면 전체(`--all`), 있으면 글자 검사 뒤 원격 목록에 있는 것만."""
    path = str(path)
    if remote is None:
        r = gbgit.run(path, ["fetch", "--all", "--no-prune", "--recurse-submodules=no"],
                      write=True, net=True, timeout=gbgit.NET_T, ok=(0, 1, 128))
        return {"ok": r.rc == 0, "output": r.out + r.err}
    gbgit.check_ref_text(remote)
    if remote not in remotes(path):
        raise GitError(400, f"없는 원격: {remote}")
    return _fetch_remote(path, remote)


def _fetch_remote(path, remote: str) -> dict:
    """원격 하나 가져오기 — 이름은 부르는 쪽이 원격 목록에서 확인했다. 잠그지 않는다(선택 업데이트가 잠금 안에서 부른다)."""
    r = gbgit.run(str(path), ["fetch", "--no-prune", "--recurse-submodules=no", "--end-of-options", remote],
                  write=True, net=True, timeout=gbgit.NET_T, ok=(0, 1, 128))
    return {"ok": r.rc == 0, "output": r.out + r.err}


def ls_remote_heads(path, remote: str) -> set[str] | None:
    """원격에 지금 있는 브랜치 전체 이름 집합(`ls-remote --heads`). 목록을 못 받으면(실패·시간 초과) None.

    지워진 upstream 을 prune 없이 알아내려는 것이다 — 로컬 추적 ref 는 건드리지 않는다."""
    path = str(path)
    gbgit.check_ref_text(remote)
    if remote not in remotes(path):
        raise GitError(400, f"없는 원격: {remote}")
    try:
        r = gbgit.run(path, ["ls-remote", "--heads", "--end-of-options", remote],
                      net=True, timeout=gbgit.NET_T, ok=None)
    except GitError:
        return None
    if r.rc != 0:
        return None
    return {line.split("\t", 1)[1] for line in r.out.split("\n") if "\t" in line}


# ---------------------------------------------------------------- push

_BAD_BRANCH = re.compile(r"[:+~^?*\[\\\s]")
_PUSH_REJECTED = re.compile(r"\[rejected\]|non-fast-forward|fetch first|\(stale info\)")
_COMMITS_MAX = 200             # 미리보기에 싣는 「보낼 커밋」 상한(개수는 `ahead` 가 정본)


def _check_branch_name(b: str) -> str:
    """`refs/heads/` 뒤 짧은 이름의 글자 검사 — 비었거나 `-` 시작·`..`·refspec·리비전 글자면 400."""
    if not b or _BAD_BRANCH.search(b) or ".." in b or b.startswith("-"):
        raise GitError(400, "branch 이름이 잘못됨")
    return b


def _branch_row(path: str, branch) -> dict:
    """`refs/heads/<b>` 를 검사해 for-each-ref 한 줄로 푼다. 잘못된 이름은 400, 없으면 404."""
    gbgit.check_ref_text(branch)
    if not branch.startswith("refs/heads/"):
        raise GitError(400, "로컬 브랜치 전체 이름(refs/heads/…)만 받음")
    b = _check_branch_name(branch[len("refs/heads/"):])
    sep = gbgit.SEP
    fmt = sep.join(["%(refname)", "%(objectname)", "%(upstream)", "%(upstream:short)",
                    "%(upstream:remotename)", "%(upstream:remoteref)"])
    out = gbgit.run(path, ["for-each-ref", "--format=" + fmt, branch]).out
    for line in out.split("\n"):
        f = (line.split(sep) + [""] * 6)[:6]
        if f[0] == branch:                             # 패턴은 접두로도 맞으니 정확히 그 이름만
            return {"name": b, "sha": f[1], "up": f[2], "upShort": f[3],
                    "upRemote": f[4], "upRemoteRef": f[5]}
    raise GitError(404, f"로컬 브랜치 없음: {b}")


def _ref_sha(path: str, ref: str) -> str | None:
    r = gbgit.run(path, ["rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}"],
                  ok=(0, 1, 128))
    sha = r.out.strip()
    return sha if r.rc == 0 and gbgit.HEX_SHA.match(sha) else None


def _commits(path: str, revs: list[str]) -> list[dict]:
    """커밋 행(읽기 화면의 `log` 와 같은 꼴) 최대 200개. `revs` 는 검증된 sha 와 고정 옵션뿐이다."""
    sep = gbgit.SEP
    out = gbgit.run(path, ["log", "--no-color", f"--max-count={_COMMITS_MAX}",
                           "--format=" + sep.join(["%H", "%P", "%an", "%ae", "%aI", "%s", "%D"]) + "%x1e",
                           *revs, "--"]).out
    return [gbgit.commit_row(r.strip("\n")) for r in out.split(gbgit.REC) if r.strip("\n")]


def _count(path: str, revs: list[str]) -> int:
    return int(gbgit.run(path, ["rev-list", "--count", *revs, "--"]).out.strip() or 0)


def push_plan(path, branch: str) -> dict:
    """push 계획(미리보기·실행 공용). 강제 push 는 계획에 없다 — 원격이 앞서면 막고, 모르면 git 의 거절이 정본.

    upstream 이 없으면 origin 에 같은 이름으로 새로 만들고 upstream 을 건다. upstream 과 이름이 다르면
    같은 원격의 같은 이름 브랜치로 보내고 upstream 설정은 건드리지 않는다. 앞섬·뒤짐은 로컬 추적 ref 기준."""
    path = str(path)
    row = _branch_row(path, branch)
    b, sha = row["name"], row["sha"]
    remote_list = remotes(path)
    plan = {"branch": branch, "sha": sha, "remote": None, "upstream": row["upShort"] or None,
            "newUpstream": False, "nameMismatch": False, "newRemoteBranch": False,
            "existingRemoteBranch": False, "upstreamGone": False, "pushTo": None, "target": None,
            "note": None, "commits": [], "ahead": 0, "behind": 0, "canPush": False, "reason": None}

    def measure(base: str | None, remote: str) -> None:
        """base(추적 ref 의 sha)가 있으면 그 기준 앞섬·뒤짐, 없으면 그 원격 어디서도 닿지 않는 커밋."""
        if base:
            plan["commits"] = _commits(path, [f"{base}..{sha}"])
            plan["ahead"] = _count(path, [f"{base}..{sha}"])
            plan["behind"] = _count(path, [f"{sha}..{base}"])
        else:
            revs = [sha, "--not", f"--remotes={remote}"]
            plan["commits"] = _commits(path, revs)
            plan["ahead"] = _count(path, revs)

    def same_name_on(remote: str) -> None:
        base = _ref_sha(path, f"refs/remotes/{remote}/{b}")
        plan["existingRemoteBranch"] = base is not None
        plan["newRemoteBranch"] = base is None
        measure(base, remote)

    if row["up"]:
        remote, remote_ref = row["upRemote"], row["upRemoteRef"]
        plan["remote"] = remote or None
        if (not remote or remote == "." or remote not in remote_list
                or not remote_ref.startswith("refs/heads/")):
            plan["pushTo"] = plan["upstream"]
            plan["reason"] = "upstream 이 원격 브랜치가 아님 — 이 도구로 push 할 수 없음"
        elif remote_ref != branch:
            plan.update(nameMismatch=True, target=branch, pushTo=f"{remote}/{b}")
            same_name_on(remote)
            tail = (" — 새 원격 브랜치를 만듭니다. upstream 설정은 그대로 둡니다." if plan["newRemoteBranch"]
                    else " — upstream 설정은 그대로 둡니다.")
            plan["note"] = f"upstream({row['upShort']})과 이름이 달라 같은 이름 {remote}/{b} 로 보냅니다{tail}"
        else:
            plan.update(target=remote_ref, pushTo=row["upShort"])
            base = _ref_sha(path, row["up"])
            plan["upstreamGone"] = base is None          # 원격에서 지워짐 — push 하면 다시 생긴다
            measure(base, remote)
    else:
        plan.update(newUpstream=True, remote="origin", target=branch, pushTo=f"origin/{b}")
        if "origin" not in remote_list:
            plan["reason"] = "origin 원격이 없음 — 새 원격 브랜치를 만들 수 없음"
        else:
            same_name_on("origin")

    if plan["reason"] is None:
        if plan["behind"] > 0:
            plan["reason"] = (f"원격({plan['pushTo']})에 내게 없는 커밋 {plan['behind']}개 — "
                              "먼저 가져와서 머지하세요(강제 push 는 하지 않음)")
        elif (not (plan["newUpstream"] or plan["newRemoteBranch"] or plan["upstreamGone"])
              and plan["ahead"] == 0):
            plan["reason"] = "보낼 커밋이 없음"
        else:
            plan["canPush"] = True
    busy = gbgit.busy_reason(path)
    plan["busy"] = busy
    if busy:
        plan["canPush"] = False
        plan["reason"] = f"쓰기 거부: {busy}"
    return plan


def push(path, branch: str, expect_sha: str) -> dict:
    """push 실행 — 계획을 다시 만들어 미리보기의 sha 와 견준다. 잠금은 부르는 쪽(`gblock.writing`).

    git 이 거절한 것(원격이 앞섬)은 예외가 아니라 `ok: False, rejected: True` 이고 원격은 그대로다."""
    path = str(path)
    if not isinstance(expect_sha, str) or not gbgit.HEX_SHA.match(expect_sha):
        raise GitError(400, "expectSha 가 필요함")
    gbgit.check_ref_text(branch)
    plan = push_plan(path, branch)
    if plan["sha"] != expect_sha:
        raise GitError(409, "미리보기 뒤에 브랜치가 바뀜 — 다시 미리보기 하세요", current=plan["sha"])
    if not plan["canPush"]:
        raise GitError(409, plan["reason"])
    if plan["newUpstream"]:
        args = ["push", "--set-upstream", "--end-of-options", "origin", f"{branch}:{branch}"]
    else:
        args = ["push", "--end-of-options", plan["remote"], f"{branch}:{plan['target']}"]
    r = gbgit.run(path, args, write=True, net=True, timeout=gbgit.NET_T, ok=(0, 1, 128))
    output = r.out + r.err
    return {"ok": r.rc == 0, "rejected": r.rc != 0 and bool(_PUSH_REJECTED.search(output)),
            "output": output, "newUpstream": plan["newUpstream"], "nameMismatch": plan["nameMismatch"],
            "pushTo": plan["pushTo"]}


# ---------------------------------------------------------------- 머지

_FILES_MAX = 2000              # 미리보기에 싣는 「바뀌는 파일」 상한
_DIRTY_SHOW = 20               # 409 글에 적는 변경 파일 수
_OVERLAP_HEAD = re.compile(r"would be overwritten by (merge|checkout)")
_NO_FF = {"false", "no", "off", "0"}
PULL_FF_ONLY_REASON = "설정상 Pull 은 빨리감기만(pull.ff=only)인데 이 Pull 은 빨리감기가 안 됨"


def merge_settings(path, into: str | None) -> dict:
    """사용자 머지 설정을 읽기만 한다 — `merge.ff`, 이어서 `branch.<into>.mergeoptions` 가 덮는다.

    `--no-commit`·`--squash` 는 머지가 끝나지 않으므로 `blocked` 로 막는다(`--squash` 는 빨리감기조차
    HEAD 를 옮기지 않아 `squash` 로도 따로 알린다)."""
    path = str(path)
    r = gbgit.run(path, ["config", "--get", "merge.ff"], ok=(0, 1))
    v = r.out.strip().lower() if r.rc == 0 else ""
    mode = "ff-only" if v == "only" else "no-ff" if v in _NO_FF else "ff"
    blocked, squash = None, False
    if into:
        r = gbgit.run(path, ["config", "--get", f"branch.{into}.mergeoptions"], ok=(0, 1))
        for tok in (r.out.split() if r.rc == 0 else []):
            opt = tok.strip("'\"")
            if opt == "--ff":
                mode = "ff"
            elif opt == "--no-ff":
                mode = "no-ff"
            elif opt == "--ff-only":
                mode = "ff-only"
            elif opt in ("--no-commit", "--squash"):
                blocked = blocked or opt
                squash = squash or opt == "--squash"
    return {"ffMode": mode, "blocked": blocked, "squash": squash}


# 값 없이 적힌 키(`[pull]\n\tff`)는 git 이 참으로 읽고 `config --get` 은 빈 글자를 낸다
_PULL_FF = {"": "ff", "true": "ff", "yes": "ff", "on": "ff", "1": "ff", "only": "ff-only", **{v: "no-ff" for v in _NO_FF}}


def pull_settings(path, into: str | None) -> dict:
    """Pull 이 따르는 사용자 설정을 읽기만 한다. `branch.<into>.rebase` 가 `pull.rebase` 보다 앞서고(앞이 있으면
    거짓이어도 그 값), `pull.ff` 는 Pull 에서만 `merge.ff` 를 덮는다.

    `ff`·`rebase`: 읽은 값 그대로(없으면 None). `rebaseKey`: rebase 값을 낸 키. `rebaseOn`: rebase 로 한다는 뜻인가 —
    거부 목록이다. 거짓 값(`false|no|off|0`)만 머지로 가고, 빈 값(값 없이 적힘 = 참)·모르는 값(git 이 없앤 `preserve` 등)·
    `merges`·`interactive` 는 모두 막는다. 허용 목록이면 모르는 값에서 머지 커밋을 만들어 사람의 `git pull` 과 어긋난다.
    `ffMode`: `pull.ff` 가 정한 `ff`|`no-ff`|`ff-only`(없거나 모르는 값이면 None — merge 설정을 그대로 쓴다)."""
    path = str(path)

    def get(key: str) -> str | None:
        r = gbgit.run(path, ["config", "--get", key], ok=(0, 1))
        return r.out.strip() if r.rc == 0 else None

    rebase, key = None, None
    for k in ([f"branch.{into}.rebase"] if into else []) + ["pull.rebase"]:
        rebase = get(k)
        if rebase is not None:
            key = k
            break
    ff = get("pull.ff")
    return {"ff": ff, "rebase": rebase, "rebaseKey": key,
            "rebaseOn": rebase is not None and rebase.lower() not in _NO_FF,
            "ffMode": _PULL_FF.get(ff.lower()) if ff is not None else None}


def pull_rebase_reason(ps: dict) -> str:
    shown = (f"{ps['rebaseKey']}={ps['rebase']}" if ps["rebase"]
             else f"{ps['rebaseKey']} 값 없이 적힘 — git 은 참으로 읽는다")
    return f"이 브랜치는 pull 을 rebase 로 하도록 설정됨({shown}) — 이 화면은 rebase 하지 않는다"


def parse_overlap(output: str) -> list[str]:
    """git 이 덮어쓰기를 거부하며 늘어놓은 파일(`would be overwritten by merge|checkout:` 다음 탭 들여쓴 줄들)."""
    files: list[str] = []
    take = False
    for line in (output or "").split("\n"):
        if _OVERLAP_HEAD.search(line):
            take = True
        elif take and line.startswith("\t"):
            f = line[1:]
            if f and f not in files:
                files.append(f)
        else:
            take = False
    return files


def _git_path(path: str, name: str) -> str:
    return gbgit.run(path, ["rev-parse", "--path-format=absolute", "--git-path", name]).out.strip()


def _mtime_ns(p: str) -> int | None:
    try:
        return os.stat(p).st_mtime_ns
    except OSError:
        return None


def _squash_mark(path: str) -> tuple[str, int | None]:
    """SQUASH_MSG 의 (경로, mtime_ns). 없으면 mtime 은 None. 실행 앞뒤 값이 다르면 이번 실행이 만든 것이다 —
    옛 squash 가 남긴 SQUASH_MSG 가 이미 있어도 git 이 새로 쓰면 mtime 이 바뀐다."""
    p = _git_path(path, "SQUASH_MSG")
    return p, _mtime_ns(p)


def _squash_made(before: tuple[str, int | None]) -> bool:
    """이번 실행이 SQUASH_MSG 를 만들거나 새로 썼나 — 지금 있고, 실행 전에 없었거나 mtime 이 바뀜."""
    now = _mtime_ns(before[0])
    return now is not None and now != before[1]


def run_merge(path, sha: str, msg: str, *, no_ff: bool = False, ff: bool = False) -> dict:
    """`merge --no-autostash` 실행. 종료코드와 상관없이 받고(시간 초과도), 끝나지 않았으면 그 자리에서 취소한다.

    MERGE_HEAD 가 남았으면 충돌 목록을 읽고 `merge --abort` — 충돌이 있으면 `conflict`, 없으면(훅 거부 등)
    `error`. squash 로 멈췄으면(SQUASH_MSG 가 새로 생김, HEAD 그대로) `reset --merge` 로 되돌리고 `error`.
    둘 다 없으면 git 이 시작도 안 한 것(덮어쓰기 거부)이라 겹친 파일만 알린다 — 다만 시간 초과 뒤 HEAD 가
    옮겨졌으면 머지는 끝난 것이라(훅이 늦었다) 성공으로 답하고 `timedOut` 을 단다. `no_ff` 면 `--no-ff` 를
    붙여 빨리감기가 되는 자리에서도 머지 커밋을 만든다(`pull.ff=false`). `ff` 면 `--ff` 를 붙인다 — `pull.ff=true` 가
    `merge.ff=only`·`branch.<b>.mergeoptions=--ff-only` 를 덮는 것은 git pull 처럼 명령 줄 `--ff` 로만 된다."""
    path = str(path)
    before = gbgit.head_sha(path)
    squash_before = _squash_mark(path)
    argv = ["merge", "--no-autostash", *(["--no-ff"] if no_ff else []), *(["--ff"] if ff and not no_ff else []),
            "--no-edit", "-m", msg,
            "--end-of-options", sha]
    try:
        r = gbgit.run(path, argv, write=True, timeout=gbgit.MERGE_T, ok=None)
        rc, output = r.rc, r.out + r.err
    except GitError as e:
        if e.status != 504:
            raise
        rc, output = None, e.extra.get("output", "") + f"\n[{e.msg}]"
    merge_head = os.path.exists(_git_path(path, "MERGE_HEAD"))
    squashed = not merge_head and _squash_made(squash_before)
    new = gbgit.head_sha(path)
    if rc == 0 and not merge_head and not squashed:
        return {"ok": True, "newHead": new, "fastForward": new == sha and before != sha, "output": output}
    if rc is None and not merge_head and not squashed and new != before:
        return {"ok": True, "newHead": new, "fastForward": new == sha and before != sha, "timedOut": True,
                "output": output + f"\n[시간 초과 — 그 사이 HEAD 는 {(new or '')[:8]} 로 옮겨짐. 머지 뒤 훅이 "
                                   "끝나지 않았을 수 있으니 저장소 상태를 확인하세요]"}
    if squashed:
        # 검사 뒤 `--squash` 가 끼어든 것 — 인덱스·작업 트리만 바뀌었다. 추적 변경이 없을 때만 머지하므로
        # `reset --merge`(강제 아님, 추적 안 된 파일·작업 트리 변경은 지킨다)로 머지 전으로 되돌린다
        try:
            a = gbgit.run(path, ["reset", "--merge"], write=True, timeout=gbgit.MERGE_T, ok=(0, 1, 128))
            aborted, undo_out = a.rc == 0, a.out + a.err
        except GitError as e:
            aborted, undo_out = False, e.msg + "\n" + e.extra.get("output", "")
        output += ("\n[squash 로 멈춰 커밋이 생기지 않음 — 머지 전으로 되돌림(git reset --merge)]" if aborted
                   else "\n[squash 로 멈춤 — 되돌리기(git reset --merge)도 실패]\n" + undo_out)
        return {"ok": False, "aborted": aborted, "conflicts": [], "failure": "error", "output": output}
    if not merge_head:
        return {"ok": False, "aborted": False, "conflicts": [], "failure": "error",
                "overlap": parse_overlap(output), "output": output}
    # 끝나지 않은 머지(충돌·훅 거부·rc 0 인데 멈춘 것) — 충돌 목록을 먼저 읽고 취소한다
    out = gbgit.run(path, ["diff", "--name-only", "-z", "--diff-filter=U"], ok=None).out
    conflicts = list(dict.fromkeys(x for x in out.split("\0") if x))
    try:
        a = gbgit.run(path, ["merge", "--abort"], write=True, timeout=gbgit.MERGE_T, ok=(0, 1, 128))
        aborted, abort_out = a.rc == 0, a.out + a.err
    except GitError as e:
        aborted, abort_out = False, e.msg + "\n" + e.extra.get("output", "")
    if not aborted:
        output += "\n[merge --abort 실패]\n" + abort_out
    return {"ok": False, "aborted": aborted, "conflicts": conflicts,
            "failure": "conflict" if conflicts else "error", "output": output}


_NOUNS = (("refs/heads/", "branch"), ("refs/remotes/", "remote-tracking branch"), ("refs/tags/", "tag"))


def merge_message(full_ref: str | None, label: str, into: str) -> str:
    """git 기본 꼴의 머지 메시지 — 전체 ref 의 접두로 명사를 고르고, 없으면 commit."""
    noun = next((n for p, n in _NOUNS if full_ref and full_ref.startswith(p)), "commit")
    return f"Merge {noun} '{label}' into {into}"


def _label(full_ref: str | None) -> str | None:
    if not full_ref:
        return None
    return next((full_ref[len(p):] for p, _ in _NOUNS if full_ref.startswith(p)), full_ref)


def _is_ancestor(path: str, a: str, b: str) -> bool:
    return gbgit.run(path, ["merge-base", "--is-ancestor", a, b], ok=(0, 1)).rc == 0


def merge_core(path, from_ref: str, *, pull: bool = False) -> dict:
    """머지 미리보기(pull 미리보기와 공용). 작업 트리를 건드리지 않는다 — 충돌 예측은 `merge-tree` 가 객체만 쓴다.

    막는 까닭(`reason`)은 먼저 걸린 하나: detached → 진행 중 표지 → 이미 들어 있음 → 공통 조상 없음 →
    끝나지 않는 설정 → 빨리감기만 허용 → (pull 이면 빨리감기의 겹침·머지 커밋이 필요한 변경) → 추적 변경 →
    충돌 예상. `pull` 이면 `ffAllowedDirty`·`overlap` 을 늘 싣는다."""
    path = str(path)
    gbgit.check_ref_format(path, from_ref)          # 잘못된 꼴은 저장소 상태와 상관없이 400
    into = gbgit.current(path)
    head = gbgit.head_sha(path)
    cfg = merge_settings(path, into)
    ps = pull_settings(path, into) if pull else None
    if ps and ps["ffMode"]:
        cfg["ffMode"] = ps["ffMode"]                  # Pull 에선 pull.ff 가 merge.ff·mergeoptions 를 덮는다
    dirty = gbgit.dirty_files(path)
    busy = gbgit.busy_reason(path)
    res = {"into": into, "from": from_ref, "fromRef": None, "fromLabel": None, "head": head, "fromSha": None,
           "ffMode": cfg["ffMode"], "fastForward": False, "canFastForward": False, "commits": [],
           "commitCount": 0, "files": [], "conflicts": [], "dirty": dirty, "canMerge": False,
           "reason": None, "busy": busy}
    if pull:
        res.update(ffAllowedDirty=False, overlap=[], pullSettings={"ff": ps["ff"], "rebase": ps["rebase"]})
    if head is None:
        # 커밋이 없는 저장소엔 대개 머지할 ref 도 없다 — 꼴은 위에서 지났으니 여기 400 은 「찾을 수 없음」뿐,
        # 그것만 막힘 까닭으로 답한다
        try:
            res["fromRef"], res["fromSha"] = gbgit.resolve_ref(path, from_ref)
            res["fromLabel"] = _label(res["fromRef"])
        except GitError as e:
            if e.status != 400:
                raise
        res["reason"] = "현재 브랜치에 커밋이 없음"
        return res
    full, frm = gbgit.resolve_ref(path, from_ref)
    res.update(fromRef=full, fromSha=frm, fromLabel=_label(full))
    rng = [f"{head}..{frm}"]
    res["commitCount"] = _count(path, rng)
    res["commits"] = _commits(path, rng) if res["commitCount"] else []
    no_base = False
    if res["commitCount"] > 0:
        res["canFastForward"] = _is_ancestor(path, head, frm)
        res["fastForward"] = res["canFastForward"] and cfg["ffMode"] != "no-ff"
        mb = gbgit.run(path, ["merge-base", head, frm], ok=(0, 1))
        base = mb.out.strip()
        if mb.rc != 0 or not gbgit.HEX_SHA.match(base):
            no_base = True
        else:
            res["files"] = gbgit.diff_files(path, [base, frm])[:_FILES_MAX]
            if not res["fastForward"]:
                t = gbgit.run(path, ["merge-tree", "--write-tree", "--name-only", "--no-messages", "-z",
                                     head, frm], ok=(0, 1))
                if t.rc == 1:                                # 첫 칸은 트리 oid, 나머지가 충돌 경로
                    res["conflicts"] = list(dict.fromkeys(x for x in t.out.split("\0")[1:] if x))

    if into is None:
        reason = "HEAD 가 브랜치에 있지 않음(detached) — 머지할 수 없음"
    elif busy:
        reason = f"쓰기 거부: {busy}"
    elif res["commitCount"] == 0:
        reason = "이미 현재 브랜치에 들어 있음"
    elif no_base:
        reason = "공통 조상이 없는 브랜치 — 이 도구로 머지할 수 없음"
    elif cfg["blocked"]:
        reason = (f"branch.{into}.mergeoptions 에 {cfg['blocked']} 가 있어 머지가 끝나지 않음 — "
                  "이 도구로 머지할 수 없음")
    elif pull and ps["rebaseOn"]:
        reason = pull_rebase_reason(ps)
    elif cfg["ffMode"] == "ff-only" and not res["canFastForward"]:
        reason = (PULL_FF_ONLY_REASON if pull and ps["ffMode"] == "ff-only"
                  else "설정상 빨리감기만 허용(merge.ff=only 또는 --ff-only)인데 이 머지는 빨리감기가 안 됨")
    elif pull and dirty and res["fastForward"]:
        # 빨리감기는 작업 트리의 다른 파일을 건드리지 않는다 — 들어오는 파일과 겹치지 않으면 그대로 두고 진행
        res["ffAllowedDirty"] = True
        res["overlap"] = dirty_overlap(path, head, frm, dirty)
        reason = (f"커밋 안 한 변경과 겹치는 파일 {len(res['overlap'])}개 — 정리한 뒤 pull 하세요"
                  if res["overlap"] else None)
    elif pull and dirty:
        reason = (f"추적 파일 변경 {len(dirty)}개 — 머지 커밋이 필요한 pull 이라 막음"
                  "(충돌 때 취소가 변경을 못 되살릴 수 있음). 정리한 뒤 하세요")
    elif dirty:
        reason = f"추적 파일 변경 {len(dirty)}개 — 정리한 뒤 머지하세요"
    elif res["conflicts"]:
        reason = f"충돌 예상 {len(res['conflicts'])}개 파일 — 이 도구에는 충돌 해결 화면이 없음"
    else:
        reason = None
    res["reason"] = reason
    res["canMerge"] = reason is None
    return res


def merge_preview(path, from_ref: str) -> dict:
    """머지 미리보기 — `merge_core` 그대로(세션 수는 HTTP 층이 더한다)."""
    return merge_core(path, from_ref)


def _need_sha(v, name: str) -> str:
    if not isinstance(v, str) or not gbgit.HEX_SHA.match(v):
        raise GitError(400, f"{name} 가 필요함")
    return v


def merge(path, from_ref: str, expect_into: str, expect_head: str, expect_from: str) -> dict:
    """머지 실행 — 미리보기 값을 직전에 다시 확인하고 `run_merge`. 잠금은 부르는 쪽(`gblock.writing`).

    충돌 예측은 다시 하지 않는다 — 충돌이 나면 `run_merge` 가 자동 취소한다. git 이 거부한 것은 예외가 아니라
    `ok: False`, 사전 조건이 미리보기와 다르면 409."""
    path = str(path)
    gbgit.check_ref_text(from_ref)
    if not isinstance(expect_into, str) or not expect_into:
        raise GitError(400, "expectInto 가 필요함")
    _need_sha(expect_head, "expectHead")
    _need_sha(expect_from, "expectFrom")
    busy = gbgit.busy_reason(path)
    if busy:
        raise GitError(409, f"쓰기 거부: {busy}")
    into = gbgit.current(path)
    if into is None:
        raise GitError(409, "HEAD 가 브랜치에 있지 않음(detached)")
    if into != expect_into:
        raise GitError(409, f"미리보기 뒤에 현재 브랜치가 바뀜({expect_into} → {into}) — 다시 미리보기 하세요")
    dirty = gbgit.dirty_files(path)
    if dirty:
        raise GitError(409, "추적 파일 변경이 있어 거부: " + ", ".join(dirty[:_DIRTY_SHOW]), dirty=dirty)
    head = gbgit.head_sha(path)
    if head != expect_head:
        raise GitError(409, "미리보기 뒤에 현재 브랜치가 바뀜 — 다시 미리보기 하세요", current=head)
    full, frm = gbgit.resolve_ref(path, from_ref)
    if frm != expect_from:
        raise GitError(409, "미리보기 뒤에 머지할 브랜치가 바뀜 — 다시 미리보기 하세요", current=frm)
    cfg = merge_settings(path, into)
    if cfg["blocked"]:
        raise GitError(409, f"branch.{into}.mergeoptions 에 {cfg['blocked']} 가 있어 머지할 수 없음")
    if cfg["ffMode"] == "ff-only" and not _is_ancestor(path, head, frm):
        raise GitError(409, "설정상 빨리감기만 허용인데 이 머지는 빨리감기가 안 됨")
    return run_merge(path, frm, merge_message(full, _label(full), into))


# ---------------------------------------------------------------- pull


def dirty_overlap(path, head: str, frm: str, dirty: list[str]) -> list[str]:
    """커밋 안 한 변경 가운데 head → from 사이에 바뀌는 파일(dirty 순서대로).

    `--no-renames` — 이름 바꾸기로 들어오면 옛 경로도 바뀌는 파일이다(새 경로만 세면 겹침을 놓친다)."""
    if not dirty:
        return []
    out = gbgit.run(str(path), ["diff", "--no-color", "--no-ext-diff", "--no-renames", "--name-only", "-z",
                                head, frm, "--"]).out
    changed = {x for x in out.split("\0") if x}
    return [f for f in dirty if f in changed]


def run_fast_forward(path, sha: str) -> dict:
    """`merge --ff-only --no-autostash` 실행. 종료코드와 상관없이 받고, 새 HEAD 가 sha 면 성공이다.

    추적 안 된 파일이나 커밋 안 한 변경과 부딪히면 git 이 아무것도 바꾸지 않고 거부한다 — 그 파일을
    `overlap` 으로 알린다. 시간 초과여도 HEAD 가 sha 로 옮겨졌으면 끝난 것이라 성공에 `timedOut` 을 단다.
    검사 뒤 `--squash` 가 끼어들면 git 은 HEAD 를 그대로 두고 인덱스만 채운다 — 커밋 안 한 변경을 허용한
    자리라 되돌리지 않고(`reset --merge` 는 사람의 staged 변경까지 지운다) 실패로 알린다."""
    path = str(path)
    before = gbgit.head_sha(path)
    squash_before = _squash_mark(path)
    try:
        r = gbgit.run(path, ["merge", "--ff-only", "--no-autostash", "--no-edit", "--end-of-options", sha],
                      write=True, timeout=gbgit.MERGE_T, ok=None)
        rc, output = r.rc, r.out + r.err
    except GitError as e:
        if e.status != 504:
            raise
        rc, output = None, e.extra.get("output", "") + f"\n[{e.msg}]"
    new = gbgit.head_sha(path)
    if new == sha and new != before and rc in (0, None):
        res = {"ok": True, "newHead": new, "fastForward": True, "output": output}
        if rc is None:
            res["timedOut"] = True
            res["output"] += ("\n[시간 초과 — 그 사이 HEAD 는 옮겨짐. 머지 뒤 훅이 끝나지 않았을 수 있으니 "
                              "저장소 상태를 확인하세요]")
        return res
    if _squash_made(squash_before):
        output += ("\n[squash 로 멈춰 HEAD 가 옮겨지지 않음 — 들어온 변경이 인덱스에 남았을 수 있으니 "
                   "저장소 상태를 확인하세요]")
    return {"ok": False, "aborted": False, "conflicts": [], "failure": "error",
            "overlap": parse_overlap(output), "newHead": new, "output": output}


def pull_target(path) -> dict:
    """pull 대상 — 현재 브랜치와 그 upstream(원격 추적 ref). 받을 수 없으면 `reason`."""
    path = str(path)
    into = gbgit.current(path)
    t = {"into": into, "upstream": None, "upstreamRef": None, "remote": None, "reason": None}
    if into is None:
        t["reason"] = "HEAD 가 브랜치에 있지 않음(detached) — pull 할 수 없음"
        return t
    sep = gbgit.SEP
    full = f"refs/heads/{into}"
    fmt = sep.join(["%(refname)", "%(upstream)", "%(upstream:short)", "%(upstream:remotename)"])
    row = ["", "", "", ""]
    for line in gbgit.run(path, ["for-each-ref", "--format=" + fmt, full]).out.split("\n"):
        f = (line.split(sep) + [""] * 4)[:4]
        if f[0] == full:                               # 패턴은 접두로도 맞으니 정확히 그 이름만
            row = f
    up, short, remote = row[1], row[2], row[3]
    if not up:
        t["reason"] = f"upstream 이 없음 — pull 할 수 없음({into})"
        return t
    t["upstream"] = short or up
    if not remote or remote == "." or remote not in remotes(path) or not up.startswith("refs/remotes/"):
        t["reason"] = f"upstream({t['upstream']})이 원격 브랜치가 아님 — pull 할 수 없음"
        return t
    t.update(upstreamRef=up, remote=remote)
    if _ref_sha(path, up) is None:
        t["reason"] = (f"upstream({t['upstream']}) 원격 브랜치가 없음 — "
                       "가져오기 하거나 원격에서 지워졌는지 보세요")
    return t


def pull_preview(path) -> dict:
    """pull 미리보기 — 가져오기는 하지 않는다(화면이 먼저 upstream 원격을 가져온다). 대상이 막히면 빈 꼴."""
    path = str(path)
    t = pull_target(path)
    extra = {"pull": True, "upstream": t["upstream"], "upstreamRef": t["upstreamRef"]}
    if t["reason"]:
        ps = pull_settings(path, t["into"])
        return {"into": t["into"], "from": t["upstreamRef"], "fromRef": None, "fromLabel": None,
                "head": gbgit.head_sha(path), "fromSha": None, "ffMode": None, "fastForward": False,
                "canFastForward": False, "commits": [], "commitCount": 0, "files": [], "conflicts": [],
                "dirty": gbgit.dirty_files(path), "canMerge": False, "reason": t["reason"],
                "busy": gbgit.busy_reason(path), "ffAllowedDirty": False, "overlap": [],
                "pullSettings": {"ff": ps["ff"], "rebase": ps["rebase"]}, **extra}
    return {**merge_core(path, t["upstreamRef"], pull=True), **extra}


def pull(path, expect_into: str, expect_head: str, expect_from: str) -> dict:
    """pull 실행 — 미리보기 값을 직전에 다시 확인한다. 잠금은 부르는 쪽(`gblock.writing`).

    빨리감기면 들어오는 파일과 겹치지 않는 커밋 안 한 변경을 그대로 두고 `run_fast_forward`, 머지 커밋이
    필요하면 변경이 없을 때만 `run_merge`. `--no-commit`·`--squash` 설정은 빨리감기여도 막는다(git 은
    빨리감기에서 `--no-commit` 을 무시하고 HEAD 를 옮긴다)."""
    path = str(path)
    if not isinstance(expect_into, str) or not expect_into:
        raise GitError(400, "expectInto 가 필요함")
    _need_sha(expect_head, "expectHead")
    _need_sha(expect_from, "expectFrom")
    busy = gbgit.busy_reason(path)
    if busy:
        raise GitError(409, f"쓰기 거부: {busy}")
    t = pull_target(path)
    into = t["into"]
    if into is not None and into != expect_into:
        raise GitError(409, f"미리보기 뒤에 현재 브랜치가 바뀜({expect_into} → {into}) — 다시 미리보기 하세요")
    if t["reason"]:
        raise GitError(409, t["reason"])
    head = gbgit.head_sha(path)
    if head != expect_head:
        raise GitError(409, "미리보기 뒤에 현재 브랜치가 바뀜 — 다시 미리보기 하세요", current=head)
    frm = _ref_sha(path, t["upstreamRef"])
    if frm != expect_from:
        raise GitError(409, "미리보기 뒤에 upstream 이 바뀜 — 다시 미리보기 하세요", current=frm)
    if frm == head or _is_ancestor(path, frm, head):
        raise GitError(409, "받을 커밋이 없음(이미 최신)")
    cfg = merge_settings(path, into)
    if cfg["blocked"]:
        raise GitError(409, f"branch.{into}.mergeoptions 에 {cfg['blocked']} 가 있어 pull 할 수 없음")
    ps = pull_settings(path, into)
    if ps["rebaseOn"]:
        raise GitError(409, pull_rebase_reason(ps))
    if ps["ffMode"]:
        cfg["ffMode"] = ps["ffMode"]                  # 미리보기와 같은 판정 — pull.ff 가 merge.ff 를 덮는다
    can_ff = _is_ancestor(path, head, frm)
    ff = can_ff and cfg["ffMode"] != "no-ff"
    if cfg["ffMode"] == "ff-only" and not can_ff:
        raise GitError(409, PULL_FF_ONLY_REASON if ps["ffMode"] == "ff-only"
                       else "설정상 빨리감기만 허용인데 이 pull 은 빨리감기가 안 됨")
    dirty = gbgit.dirty_files(path)
    if dirty and not ff:
        raise GitError(409, "추적 파일 변경이 있어 거부(머지 커밋이 필요한 pull): "
                       + ", ".join(dirty[:_DIRTY_SHOW]), dirty=dirty)
    if ff:
        overlap = dirty_overlap(path, head, frm, dirty)
        if overlap:
            raise GitError(409, "커밋 안 한 변경과 겹치는 파일: " + ", ".join(overlap[:_DIRTY_SHOW]),
                           dirty=overlap)
        return run_fast_forward(path, frm)
    return run_merge(path, frm, merge_message(t["upstreamRef"], _label(t["upstreamRef"]), into),
                     no_ff=cfg["ffMode"] == "no-ff", ff=ps["ffMode"] == "ff")


# ---------------------------------------------------------------- 선택 업데이트

_UPDATE_MAX = 500
_OVERLAP_SHOW = 10             # 결과 글에 적는 겹친 파일 수
_REFUSE_CHECKED_OUT = re.compile(r"refusing to fetch into branch '[^']*' checked out at '([^']*)'")
_REFUSE_NON_FF = re.compile(r"non-fast-forward|\[rejected\]")
_REFUSE_LOCK = re.compile(r"cannot lock|Unable to create|File exists|reference already exists|failed", re.I)


def update_input(path, branches) -> list[str]:
    """선택 업데이트 입력 검사 — 1~500개 목록, 모두 `refs/heads/…`, 중복은 하나로(첫 순서), 각각 형식·존재
    확인(400). HTTP 층이 잠금 밖에서 먼저 부르고, `update_selected` 도 다시 부른다."""
    path = str(path)
    if not isinstance(branches, list) or not 1 <= len(branches) <= _UPDATE_MAX:
        raise GitError(400, f"branches 는 1~{_UPDATE_MAX}개 배열이어야 함")
    for b in branches:
        if not isinstance(b, str) or not b.startswith("refs/heads/"):
            raise GitError(400, f"로컬 브랜치 전체 이름(refs/heads/…)만 받음: {str(b)[:80]}")
    picked = list(dict.fromkeys(branches))
    for b in picked:
        gbgit.resolve_ref(path, b)
    return picked


def _head_rows(path: str) -> dict[str, dict]:
    """로컬 브랜치 전체 이름 → upstream(전체·짧은)·원격 이름·원격 쪽 ref."""
    sep = gbgit.SEP
    fmt = sep.join(["%(refname)", "%(upstream)", "%(upstream:short)", "%(upstream:remotename)",
                    "%(upstream:remoteref)"])
    rows = {}
    for line in gbgit.run(path, ["for-each-ref", "--format=" + fmt, "refs/heads"]).out.split("\n"):
        f = (line.split(sep) + [""] * 5)[:5]
        if f[0]:
            rows[f[0]] = {"up": f[1], "upShort": f[2], "remote": f[3], "remoteRef": f[4]}
    return rows


def _fetch_dot(path: str, name: str, up: str, branch: str) -> tuple[int | None, str]:
    """체크아웃 안 된 브랜치를 `fetch . <up>:<b>` 로 빨리감기(`+` 없음). git 이 적용하는 순간 모든 작업 폴더의
    체크아웃·rebase·bisect 와 빨리감기 여부를 다시 검사해 거부한다. 시간 초과면 rc None."""
    try:
        r = gbgit.run(path, ["fetch", "--no-write-fetch-head", "--no-tags", "--no-prune",
                             "--no-recurse-submodules", "--no-auto-maintenance", "--end-of-options",
                             ".", f"{up}:{branch}"],
                      write=True, timeout=gbgit.MERGE_T, ok=None,
                      env_extra={"GIT_REFLOG_ACTION": f"gitbench: update selected {name}"})
        return r.rc, r.out + r.err
    except GitError as e:
        if e.status != 504:
            raise
        return None, e.extra.get("output", "") + f"\n[{e.msg}]"


def _fetch_dot_refusal(output: str) -> tuple[str, str]:
    """`fetch .` 거부 문구 → (status, reason)."""
    m = _REFUSE_CHECKED_OUT.search(output)
    if m:
        return "skipped", f"다른 작업 폴더에서 체크아웃·rebase·bisect 중이라 git 이 거부: {m.group(1)}"
    if _REFUSE_NON_FF.search(output):
        return "diverged", "판정 뒤 브랜치가 바뀌어 빨리감기가 아님 — git 이 거부, 그대로 둠"
    if _REFUSE_LOCK.search(output):
        return "skipped", "브랜치가 잠겨 있거나 그 사이 바뀜 — git 이 거부, 그대로 둠"
    return "skipped", "git 이 거부 — 그대로 둠(아래 출력)"


def update_selected(path, branches: list[str]) -> dict:
    """고른 로컬 브랜치들을 upstream 으로 빨리감기만 한다. 잠금은 부르는 쪽(`gblock.writing`).

    관련 원격만 가져오고 `ls-remote --heads` 로 지워진 upstream 을 알아낸 **뒤에** 현재 브랜치와 작업 폴더
    상태를 다시 읽어 브랜치마다 판정한다(첫 해당에서 멈춤). 이 폴더의 현재 브랜치는 `merge --ff-only`
    바로 앞에 이름·sha 를 다시 보고, 체크아웃 안 된 브랜치는 `update-ref` 가 아니라 `fetch .` — 적용 순간의
    검사는 git 이 한다. 결과는 입력 순서, git 이 거부한 것은 예외가 아니라 결과 행의 status·reason."""
    path = str(path)
    picked = update_input(path, branches)
    busy = gbgit.busy_reason(path)
    if busy:
        raise GitError(409, f"쓰기 거부: {busy}")
    rows = _head_rows(path)
    remote_list = remotes(path)
    start = gbgit.current(path)
    start_full = f"refs/heads/{start}" if start else None

    # 1) 관련 원격만 가져오고, 가져온 원격의 지금 브랜치 목록을 받는다
    fetched: dict[str, bool] = {}
    heads: dict[str, set[str] | None] = {}
    lines = []
    for b in picked:
        r = (rows.get(b) or {}).get("remote", "")
        if not r or r == "." or r not in remote_list or r in fetched:
            continue
        try:
            f = _fetch_remote(path, r)
        except GitError as e:                          # 시간 초과 — 그 원격의 브랜치는 판정하지 않는다
            if e.status != 504:
                raise
            f = {"ok": False, "output": e.extra.get("output", "") + f"\n[{e.msg}]"}
        fetched[r] = f["ok"]
        lines.append(f"[{r}]{'' if f['ok'] else ' 실패'} {f['output'].strip()}".rstrip())
        if f["ok"]:
            heads[r] = ls_remote_heads(path, r)

    # 2) 가져온 뒤의 현재 브랜치·작업 폴더 상태로 판정한다
    cur = gbgit.current(path)
    ctx = {"remote_list": remote_list, "fetched": fetched, "heads": heads, "start_full": start_full,
           "cur_full": f"refs/heads/{cur}" if cur else None, "states": gbgit.worktree_states(path),
           "here": gbgit.toplevel(path)}
    results = []
    for b in picked:
        row = rows.get(b) or {"up": "", "upShort": "", "remote": "", "remoteRef": ""}
        res = {"branch": b, "name": b[len("refs/heads/"):], "upstream": row["upShort"] or None,
               "status": "skipped", "reason": None, "oldSha": None, "newSha": None, "count": 0}
        try:
            before = _ref_sha(path, b)                 # 판정 앞 sha — 오류 뒤 옮겨졌는지 가르는 기준
        except GitError:
            before = None
        try:
            _judge(path, b, row, res, ctx)
        except GitError as e:
            # 한 브랜치의 git 오류가 앞서 끝난 브랜치들의 결과를 버리지 않게 — 그 행만 적고 잇는다
            output = e.extra.get("output") or e.msg
            now = res["newSha"]                        # 다시 못 읽으면 판정이 적어 둔 값 그대로
            try:
                now = _ref_sha(path, b)
            except GitError:
                pass
            if before is not None and now is not None and now != before:
                # 브랜치는 이미 옮겨졌다 — 건너뜀으로 적으면 바뀐 사실을 숨긴다
                try:
                    count = _count(path, [f"{before}..{now}"])
                except GitError:
                    count = 0
                res.update(status="updated", oldSha=before, newSha=now, count=count, output=output,
                           reason=f"옮긴 뒤 git 오류 — 저장소 상태를 확인하세요: {e.msg[:200]}")
            else:
                res.update(status="skipped", reason=f"git 오류로 판정을 끝내지 못함 — 저장소 상태를 확인하세요: "
                                                    f"{e.msg[:200]}", output=output)
                res["newSha"] = now
        results.append(res)
    return {"results": results, "fetchOutput": "\n".join(lines)}


def _judge(path: str, b: str, row: dict, res: dict, ctx: dict) -> None:
    """브랜치 하나의 판정과 적용 — `res` 를 채운다. 첫 해당에서 멈춘다(status 기본은 skipped)."""
    name, up, short, remote = res["name"], row["up"], row["upShort"], row["remote"]
    cur_full = ctx["cur_full"]
    local = _ref_sha(path, b)
    res["oldSha"] = res["newSha"] = local

    def skip(reason: str, status: str = "skipped") -> None:
        res["status"], res["reason"] = status, reason

    if not up:
        return skip("upstream 없음")
    if not remote or remote == "." or not up.startswith("refs/remotes/"):
        return skip(f"upstream({short})이 로컬 브랜치 — 원격이 아님")
    if remote not in ctx["remote_list"]:
        return skip(f"upstream 원격({remote})이 없음")
    if not ctx["fetched"].get(remote):
        return skip(f"원격 {remote} 가져오기 실패 — 판정하지 않음")
    if ctx["heads"].get(remote) is None:
        return skip(f"원격 {remote} 브랜치 목록 확인 실패 — 판정하지 않음")
    if row["remoteRef"] not in ctx["heads"][remote]:
        return skip(f"upstream 이 원격에서 지워짐({short}) — 그대로 둠")
    if b == ctx["start_full"] and cur_full != b:
        return skip("가져오는 사이 이 폴더의 브랜치가 바뀜(checkout) — 그대로 둠")
    st = ctx["states"].get(b)
    if st and st["busy"]:
        where = "이" if st["path"] is None else "다른"
        return skip(f"{where} 작업 폴더에서 {st['busy']} 중: {st['path'] or ctx['here']}")
    if st and b != cur_full:
        return skip(f"다른 작업 폴더(worktree)에서 체크아웃 중: {st['path']}")
    if local is None:
        return skip("브랜치가 사라짐")
    up_sha = _ref_sha(path, up)
    if up_sha is None:
        return skip(f"upstream({short}) 원격 브랜치가 없음")
    if local == up_sha:
        return skip(None, "up-to-date")
    if not _is_ancestor(path, local, up_sha):
        if _is_ancestor(path, up_sha, local):
            res["count"] = _count(path, [f"{up_sha}..{local}"])
            return skip(f"올릴 커밋 {res['count']}개 — push 로 보내세요", "ahead")
        return skip("upstream 과 갈라짐 — Pull 로 머지하세요", "diverged")
    if b == cur_full:
        return _apply_current(path, b, local, up_sha, res, skip)

    # 체크아웃 안 된 브랜치 — `fetch .`(적용 순간의 검사는 git 이 한다)
    rc, output = _fetch_dot(path, name, up, b)
    after = _ref_sha(path, b)
    if after is not None and after != local and (rc == 0 or rc is None):
        res.update(status="updated", newSha=after, count=_count(path, [f"{local}..{after}"]))
        if rc is None:
            res["output"] = output + "\n[시간 초과 — 그 사이 브랜치는 옮겨짐. 저장소 상태를 확인하세요]"
        return None
    if rc == 0 and after == local:
        return skip("적용할 때 이미 최신", "up-to-date")
    res["oldSha"] = res["newSha"] = after
    res["output"] = output
    if after is None:
        return skip("브랜치가 사라짐")
    if rc is None:
        return skip("시간 초과 — 그대로 둠")
    status, reason = _fetch_dot_refusal(output)
    return skip(reason, status)


def _apply_current(path: str, b: str, local: str, up_sha: str, res: dict, skip) -> None:
    """이 폴더의 현재 브랜치 — 들어오는 파일과 겹치지 않는 커밋 안 한 변경은 그대로 두고 빨리감기.
    적용 바로 앞에 이 폴더의 브랜치 이름(전체)과 HEAD sha 가 판정 때 그대로인지 다시 본다."""
    name = res["name"]
    blocked = merge_settings(path, name)["blocked"]          # --no-commit·--squash 는 머지가 끝나지 않는다
    if blocked:
        return skip(f"branch.{name}.mergeoptions 에 {blocked} 가 있어 건너뜀")
    overlap = dirty_overlap(path, local, up_sha, gbgit.dirty_files(path))
    if overlap:
        res["files"] = overlap
        return skip("커밋 안 한 변경과 겹침: " + ", ".join(overlap[:_OVERLAP_SHOW]))
    r = gbgit.run(path, ["symbolic-ref", "--quiet", "HEAD"], ok=(0, 1, 128))
    if r.rc != 0 or r.out.strip() != b or gbgit.head_sha(path) != local:
        return skip("적용 직전 이 폴더의 브랜치가 바뀜 — 그대로 둠")
    ff = run_fast_forward(path, up_sha)
    if ff["ok"]:
        res.update(status="updated", newSha=ff["newHead"], count=_count(path, [f"{local}..{ff['newHead']}"]))
        if ff.get("timedOut"):
            res["output"] = ff["output"]
        return None
    res.update(files=ff["overlap"], newSha=ff["newHead"], output=ff["output"])
    if ff["overlap"]:
        return skip("커밋 안 한 변경과 겹침: " + ", ".join(ff["overlap"][:_OVERLAP_SHOW]))
    return skip("git merge --ff-only 실패")


# ---------------------------------------------------------------- 지우기·되살리기(작업 폴더 — 등록 저장소 거절은 HTTP 층)

_STALE_BRANCH = "미리보기 뒤에 브랜치가 바뀜 — 다시 미리보기 하세요"


def _no_hints(output: str) -> str:
    """git 의 `hint:` 줄과 `git branch -D` 를 권하는 줄을 뺀다 — 화면이 강제 명령을 권하지 않게. 옛 git 은 그 권고를
    `hint:` 머리 없이 붙인다("If you are sure you want to delete it, run 'git branch -D x'.")."""
    return "\n".join(line for line in output.split("\n")
                     if not line.startswith("hint:") and "git branch -D" not in line)


def delete_plan(path, branch: str) -> dict:
    """로컬 브랜치 지우기 계획(미리보기·실행 공용). `branch` 는 `refs/heads/<b>` 만.

    병합 판정은 `git branch -d` 와 같다 — upstream 이 풀리면 그 upstream 에, 아니면(없음·지워짐) HEAD 에 들어 있어야 한다
    (`gbgit.refs` 의 `merged` 와 같다). `mergedInto` 는 잰 쪽의 이름이고 병합 안 됨 개수도 그쪽 기준이다. 막는 까닭은 먼저
    걸린 하나: 진행 중 표지 → 현재 브랜치 → 다른 작업 폴더 체크아웃(또는 이 폴더의 bisect) → 병합 안 됨."""
    path = str(path)
    row = _branch_row(path, branch)
    b, sha = row["name"], row["sha"]
    cur = gbgit.current(path)
    head = gbgit.head_sha(path)
    st = gbgit.worktree_states(path).get(branch) or {}
    up_sha = _ref_sha(path, row["up"]) if row["up"] else None
    label, base = (row["upShort"], up_sha) if up_sha else (cur or "HEAD", head)
    merged_into = label if base and gbgit.is_ancestor(path, sha, base) else None
    plan = {"branch": branch, "name": b, "sha": sha, "current": cur == b, "worktree": st.get("path"),
            "mergedInto": merged_into, "upstream": row["upShort"] or None, "canDelete": False, "reason": None,
            "busy": gbgit.busy_reason(path)}
    if plan["busy"]:
        plan["reason"] = f"쓰기 거부: {plan['busy']}"
    elif plan["current"]:
        plan["reason"] = "현재 브랜치는 지울 수 없다"
    elif st.get("path"):
        plan["reason"] = f"다른 작업 폴더({st['path']})에서 체크아웃 중이라 지울 수 없다"
    elif st.get("busy"):
        plan["reason"] = f"이 작업 폴더에서 {st['busy']} 중인 브랜치라 지울 수 없다"
    elif merged_into is None:
        n = _count(path, [f"{base}..{sha}"] if base else [sha])
        plan["reason"] = f"머지 안 된 커밋 {n}개 — git branch -d 가 거부한다"
    else:
        plan["canDelete"] = True
    return plan


def delete_branch(path, branch: str, expect_sha: str, record, unrecord) -> dict:
    """지우기 실행 — 계획을 다시 만들어 미리보기의 sha 와 견준다. 잠금은 부르는 쪽(`gblock.writing`).

    지운 기록(`record(name, sha)`)을 git 보다 먼저 남긴다 — 지운 뒤 기록이 실패하면 되살릴 sha 를 잃는다. git 이 거부하면
    (rc≠0) 기록을 되돌리고(`unrecord`) `ok: False`. `record`·`unrecord` 는 부르는 쪽이 준다(이 모듈은 저장을 모른다)."""
    path = str(path)
    if not isinstance(expect_sha, str) or not gbgit.HEX_SHA.match(expect_sha):
        raise GitError(400, "expectSha 가 필요함")
    plan = delete_plan(path, branch)
    if plan["sha"] != expect_sha:
        raise GitError(409, _STALE_BRANCH, current=plan["sha"])
    if not plan["canDelete"]:
        raise GitError(409, plan["reason"])
    name, sha = plan["name"], plan["sha"]
    record(name, sha)
    try:
        r = gbgit.run(path, ["branch", "-d", "--end-of-options", name], write=True, ok=None)
    except GitError:
        if _ref_sha(path, branch) == sha:            # 실행이 끝나지 못했고 브랜치가 그대로면 기록도 되돌린다
            unrecord(name, sha)
        raise
    output = _no_hints(r.out + r.err)
    if r.rc != 0:
        unrecord(name, sha)
        return {"ok": False, "output": output}
    return {"ok": True, "name": name, "sha": sha, "output": output}


def restore_plan(path, name: str, sha: str, *, recorded: bool) -> dict:
    """지운 브랜치 되살리기 계획 — `name`(짧은 이름)을 `sha` 에 새로 만든다. 막는 까닭은 먼저 걸린 하나:
    지운 기록에 없음(`recorded` — 부르는 쪽이 기록을 보고 준다, 이 모듈은 저장을 모른다) → 같은 이름 있음 → 커밋 없음."""
    path = str(path)
    gbgit.check_ref_text(name)
    _check_branch_name(name)
    gbgit.check_ref_format(path, "refs/heads/" + name)
    if not isinstance(sha, str) or not gbgit.HEX_SHA.match(sha):
        raise GitError(400, "sha 가 잘못됨(16진 40~64자)")
    exists = gbgit.run(path, ["show-ref", "--verify", "--quiet", "refs/heads/" + name], ok=(0, 1, 128)).rc == 0
    present = gbgit.run(path, ["cat-file", "-e", "--end-of-options", sha + "^{commit}"], ok=(0, 1, 128)).rc == 0
    plan = {"name": name, "sha": sha, "recorded": bool(recorded), "exists": exists, "present": present,
            "canRestore": False, "reason": None}
    if not recorded:
        plan["reason"] = "지운 기록에 없는 브랜치다"
    elif exists:
        plan["reason"] = "같은 이름의 브랜치가 이미 있다"
    elif not present:
        plan["reason"] = "그 커밋이 저장소에 없다(gc 로 지워졌을 수 있다)"
    else:
        plan["canRestore"] = True
    return plan


def restore_branch(path, name: str, sha: str, *, recorded: bool) -> dict:
    """되살리기 실행 — 계획을 다시 만들어 막히면 409. upstream 은 잇지 않는다(판단 24 — 이어 쓸지는 사람이 정한다)."""
    path = str(path)
    plan = restore_plan(path, name, sha, recorded=recorded)
    if not plan["canRestore"]:
        raise GitError(409, plan["reason"])
    r = gbgit.run(path, ["branch", "--end-of-options", name, sha], write=True, ok=None)
    return {"ok": r.rc == 0, "name": name, "sha": sha, "output": _no_hints(r.out + r.err)}
