"""작업본 스냅숏과 PC 로 나르기(`pcsnap`, 이슈 #20228 판 3).

EdgeSquare `tools/remote-run/snapshot.py` 의 `make` 를 옮겼다. 뺀 것: ignored 입력 경고(`ignored_inputs`·
`IGNORED_INPUT_DIRS` 는 EdgeSquare 전용 classpath 사정이다), `command.MAX_*` 의존(agent 쪽 상한은 아래 모듈 상수로
적었다 — 값은 원본과 같다), EdgeSquare 라이선스 경로 제외. 신원은 `pc-run`, 임시 자리는 `<git-dir>/pcrun/` 이다.

**실제 index 를 바꾸지 않는다.** `<git-dir>/pcrun/` 의 임시 index 에 실제 index 를 복사하고(속도), 제외 목록을 뺀
`add -A` 를 돈다. 추적 중인 제외 파일은 임시 index 에서 HEAD 판으로 되돌리고(HEAD 에 없으면 빠진다) `write-tree`·
`commit-tree` 로 커밋을 만든다. 작성자와 날짜를 고정하므로 같은 tree 는 같은 SHA 다. `git stash create` 는 미추적
파일을 빠뜨려서 쓰지 않는다. 경로 목록은 모두 -z 로 읽고 git 에 되넘기는 경로는 받은 바이트 그대로 넘긴다. 실제
index 를 읽기만 하는 명령은 `GIT_OPTIONAL_LOCKS=0` 으로 돌려 세션의 git 과 index.lock 을 다투지 않는다.

크기 상한은 두 번 본다. `add -A` 전에 미추적 파일을 `os.lstat` 으로 재어 큰 파일이 있으면 해시 없이 폴백 사유를
돌려주고, tree 를 쓴 뒤 HEAD 와 다른 blob 전부를 다시 잰다.

`push` 는 그 커밋을 PC 의 받는 저장소(`inbox_path`)에 `refs/pcrun/run/<rid>` 로 민다. 같은 push 에 작업본 HEAD 를
씨앗 ref(`KEEP_REF`)로도 민다 — 실행 ref 는 PC 의 `_gc` 가 지우므로 남는 ref 가 없으면 다음 push 가 저장소 전체(500 MiB
넘게)를 다시 보내 시한을 넘긴다(이슈 #20228 판 4 실측). 첫 씨앗은 `seed`(`bin/pc seed`)가 긴 시한으로 심는다. `pack` 은
`sync-put` 이 읽는 tar.gz 한 묶음(같은 내용이면 같은 바이트)을 만든다.
"""
import gzip
import hashlib
import io
import os
import shlex
import shutil
import signal
import subprocess
import tarfile
import tempfile
import time

import pcs

EXCLUDE_PATHSPECS = (
    ":(top,exclude)CLAUDE.md", ":(exclude,glob)**/*.env", ":(exclude,glob)**/.env.*",
    ":(exclude,glob)**/*.pem", ":(exclude,glob)**/*.key", ":(exclude,glob)**/*.p12",
    ":(exclude,glob)**/*.jks")
EXCLUDED_MATCH = tuple(p.replace("exclude,", "").replace(",exclude", "") for p in EXCLUDE_PATHSPECS)
FILE_MAX = 5 << 20
TOTAL_MAX = 50 << 20
MAX_UNTRACKED = 500                  # PC 쪽 요청 검증이 받는 목록 길이 — 표시용이라 tree 에는 모두 실린다
MAX_PATH_LEN = 4096
MAX_WARNING_LEN = 500
UNTRACKED_SHOWN = 5
# SIGKILL 로 죽은 옛 호출이 남긴 임시 index 를 지우는 기준 나이(젊은 것은 나란히 도는 호출의 것일 수 있다)
STALE_SCRATCH_SEC = 600
KILL_GRACE_SEC = 5

SNAPSHOT_MESSAGE = "pc-run snapshot"
FIXED_IDENTITY = {
    "GIT_AUTHOR_NAME": "pc-run", "GIT_COMMITTER_NAME": "pc-run",
    "GIT_AUTHOR_EMAIL": "pc-run@watchdog", "GIT_COMMITTER_EMAIL": "pc-run@watchdog",
    "GIT_AUTHOR_DATE": "@946684800 +0000", "GIT_COMMITTER_DATE": "@946684800 +0000",
}


def _mb(n):
    return "%.1fMB" % (n / 1048576.0)


def size_violation(entries):
    """entries: [(경로, 바이트)] — 스냅숏이 HEAD 에 더하거나 바꾼 파일. 넘으면 폴백 사유."""
    total = 0
    for path, size in entries:
        if size > FILE_MAX:
            return "스냅샷 초과: %s %s" % (path, _mb(size))
        total += size
    if total > TOTAL_MAX:
        return "스냅샷 초과: 합계 %s" % _mb(total)
    return None


def make(worktree):
    """스냅숏 -> `{sha, tree, head, untracked, warnings, fallback, clean}`.

    head 는 작업본 HEAD 커밋이다(스냅숏의 부모 — `push` 가 씨앗 ref 로 민다). 작업 트리가 HEAD 와 같으면 sha 는 HEAD 다. 크기 상한에 걸리면 fallback 에 사유를 담고 sha 는 None 이다(미추적
    파일이 add 전에 걸렸으면 tree 도 None). untracked 는 실린 미추적 파일(표시용, 상한 안), warnings 는 결과에 붙일
    경고 글, clean 은 tree 가 HEAD 의 tree 와 같은가다(폴백 갈래는 False)."""
    base_env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    head = _text(_git(worktree, ["rev-parse", "--verify", "HEAD"], base_env))
    head_tree = _text(_git(worktree, ["rev-parse", "--verify", "HEAD^{tree}"], base_env))
    git_dir = _text(_git(worktree, ["rev-parse", "--absolute-git-dir"], base_env))
    real_index = _text(_git(worktree, ["rev-parse", "--git-path", "index"], base_env))
    if not os.path.isabs(real_index):
        real_index = os.path.join(worktree, real_index)
    warnings = []
    reason = _untracked_size_violation(worktree, base_env)
    if reason:
        return {"sha": None, "tree": None, "head": head, "untracked": [], "warnings": warnings, "fallback": reason,
                "clean": False}
    tree = _write_tree(worktree, git_dir, real_index, base_env, warnings)
    if tree == head_tree:
        return {"sha": head, "tree": tree, "head": head, "untracked": [], "warnings": warnings, "fallback": None,
                "clean": True}

    changed = _added_or_modified(worktree, head, tree, base_env)
    sizes = _blob_sizes(worktree, [blob for _, blob, _ in changed], base_env)
    reason = size_violation([(_show(path), size) for (_, _, path), size in zip(changed, sizes)])
    if reason:
        return {"sha": None, "tree": tree, "head": head, "untracked": [], "warnings": warnings, "fallback": reason,
                "clean": False}
    added = {path for status, _, path in changed if status == "A"}
    untracked = []
    if added:
        others = _paths(_git(worktree, ["ls-files", "-z", "--others", "--exclude-standard"], base_env))
        untracked = [p for p in others if p in added]
    if untracked:
        warnings.append(_warning("실린 미추적 파일 %d개: %s" % (
            len(untracked), ", ".join(_show(p) for p in untracked[:UNTRACKED_SHOWN]))))
    shown = [s for s in (_show(p) for p in untracked) if len(s) <= MAX_PATH_LEN]
    sha = _text(_git(worktree, ["commit-tree", tree, "-p", head, "-m", SNAPSHOT_MESSAGE],
                     dict(base_env, **FIXED_IDENTITY)))
    return {"sha": sha, "tree": tree, "head": head, "untracked": shown[:MAX_UNTRACKED], "warnings": warnings,
            "fallback": None, "clean": False}


def _untracked_size_violation(worktree, env):
    """미추적 파일(제외 목록 밖, ignored 제외)을 add 전에 `os.lstat` 으로 잰다 -> 폴백 사유 또는 None.
    `add -A` 는 미추적 파일을 모두 먼저 해시하므로 큰 파일은 해시하기 전에 걸러야 한다. 링크는 링크 자체의 크기다.
    그새 사라진 파일은 건너뛴다."""
    others = _paths(_git(worktree, ["ls-files", "-z", "--others", "--exclude-standard", "--", "."]
                         + list(EXCLUDE_PATHSPECS), env))
    entries = []
    base = os.fsencode(worktree)
    for path in others:
        try:
            entries.append((_show(path), os.lstat(os.path.join(base, path)).st_size))
        except OSError:
            continue
    return size_violation(entries)


def _drop_stale_scratch(scratch):
    """옛 호출이 남긴 snapshot-index.* 가운데 STALE_SCRATCH_SEC 보다 오래된 것을 지운다(finally 는 SIGKILL 에 안 돈다)."""
    now = time.time()
    for name in os.listdir(scratch):
        if not name.startswith("snapshot-index."):
            continue
        path = os.path.join(scratch, name)
        try:
            if now - os.lstat(path).st_mtime > STALE_SCRATCH_SEC:
                os.unlink(path)
        except OSError:
            pass


def _write_tree(worktree, git_dir, real_index, base_env, warnings):
    """임시 index 로 작업 트리의 tree 를 쓴다. 제외 목록에 걸린 index 항목 가운데 HEAD 에 있는 것은 HEAD 판으로
    되돌리고 작업 트리가 다른 것은 경고를 남긴다. HEAD 에 없는 것(스테이지만 한 새 파일)은 빠지고 그것도 경고로 남긴다."""
    scratch = os.path.join(git_dir, "pcrun")
    os.makedirs(scratch, exist_ok=True)
    _drop_stale_scratch(scratch)
    fd, index = tempfile.mkstemp(prefix="snapshot-index.", dir=scratch)
    os.close(fd)
    os.unlink(index)  # 빈 파일은 깨진 index 로 읽힌다. 이름만 쓴다
    index_env = dict(base_env, GIT_INDEX_FILE=index)
    try:
        if os.path.exists(real_index):
            # 복사 전의 시각을 그대로 준다 — git 은 index 보다 오래된 파일은 stat 만 보고 안 바뀌었다고 여긴다. 복사한 시각이
            # 찍히면 index 를 쓴 그 초에 같은 크기로 고친 파일을 놓친다(이슈 #20354).
            st = os.stat(real_index)
            shutil.copyfile(real_index, index)
            os.utime(index, ns=(st.st_atime_ns, st.st_mtime_ns))
        else:
            _git(worktree, ["read-tree", "HEAD"], index_env)
        _git(worktree, ["add", "-A", "--", "."] + list(EXCLUDE_PATHSPECS), index_env)
        excluded = _paths(_git(worktree, ["ls-files", "-z", "--"] + list(EXCLUDED_MATCH), base_env))
        if excluded:
            literal = dict(base_env, GIT_LITERAL_PATHSPECS="1")   # [ 나 * 가 든 이름이 패턴으로 읽히지 않게
            _git(worktree, ["reset", "-q", "HEAD", "--"] + excluded, dict(index_env, GIT_LITERAL_PATHSPECS="1"))
            in_head = set(_paths(_git(worktree, ["ls-tree", "-r", "-z", "--name-only", "HEAD", "--"] + excluded,
                                      literal)))
            dropped = [p for p in excluded if p not in in_head]
            kept = [p for p in excluded if p in in_head]
            if dropped:
                warnings.append(_warning("제외 목록에 걸린 스테이지 파일은 스냅샷에서 뺐다: %s"
                                         % ", ".join(_show(p) for p in dropped)))
            differ = _paths(_git(worktree, ["diff", "--name-only", "-z", "HEAD", "--"] + kept,
                                 literal)) if kept else []
            if differ:
                warnings.append(_warning("제외 목록에 걸린 추적 파일은 HEAD 판을 실었다: %s"
                                         % ", ".join(_show(p) for p in differ)))
        return _text(_git(worktree, ["write-tree"], index_env))
    finally:
        for path in (index, index + ".lock"):
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass


def _added_or_modified(worktree, head, tree, env):
    """HEAD 에서 tree 로 더하거나 바뀐 파일 -> `[(상태 A|M, blob, 경로 바이트)]`."""
    raw = _git(worktree, ["diff-tree", "-r", "-z", "--no-renames", "--diff-filter=AM", head, tree], env)
    parts = raw.split(b"\0")
    out = []
    for meta, path in zip(parts[0::2], parts[1::2]):
        fields = meta[1:].split(b" ")  # :<옛 모드> <새 모드> <옛 id> <새 id> <상태>
        if len(fields) == 5:
            out.append((fields[4].decode("ascii"), fields[3].decode("ascii"), path))
    return out


def _blob_sizes(worktree, blobs, env):
    """blob id 마다 크기(바이트). 저장소에 없는 것(서브모듈 커밋 따위)은 0 이다."""
    if not blobs:
        return []
    raw = _git(worktree, ["cat-file", "--batch-check=%(objectsize)"], env,
               input=("".join(b + "\n" for b in blobs)).encode("ascii"))
    return [int(line) if line.isdigit() else 0 for line in raw.decode("ascii", "replace").splitlines()]


def _warning(text):
    """경고 한 줄은 PC 쪽이 받는 길이 안으로 자르고 끝에 … 를 붙인다."""
    return text if len(text) <= MAX_WARNING_LEN else text[:MAX_WARNING_LEN - 1] + "…"


def _git(worktree, args, env, input=None):
    """`git -C <worktree> <args>` 의 표준 출력 바이트. 실패하면 RuntimeError."""
    p = subprocess.run(["git", "-C", worktree] + list(args), env=env, input=input, capture_output=True)
    if p.returncode != 0:
        first = (p.stderr.decode("utf-8", "replace").strip().splitlines() or [""])[0]
        raise RuntimeError("스냅샷의 git %s 가 실패했다(rc=%d): %s" % (args[0], p.returncode, first))
    return p.stdout


def _text(raw):
    return raw.decode("utf-8", "surrogateescape").strip()


def _paths(raw):
    return [p for p in raw.split(b"\0") if p]


def _show(path):
    return path.decode("utf-8", "replace")


# ── PC 로 나르기 ─────────────────────────────────────────────────────────────

def inbox_path(repo):
    """PC 쪽 받는 저장소 — `pcagent` 의 `git-receive-pack` 강제 꼴이 이 글자 그대로만 받는다."""
    return ".local/share/watchdog-pc/%s.git" % repo


def _kill_group(p):
    """p 를 프로세스 그룹째 멈춘다 — SIGTERM 뒤 KILL_GRACE_SEC 안에 안 끝나면 SIGKILL. git push 가 띄운 ssh 도 같은
    그룹이라 함께 끝난다(안 그러면 ssh 가 고아로 남아 파이프를 쥔다)."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except ProcessLookupError:
            pass
        try:
            p.wait(timeout=KILL_GRACE_SEC)
            break
        except subprocess.TimeoutExpired:
            continue


RUN_REFS = "refs/pcrun/run/"
# 씨앗 ref — PC 의 `_gc` 가 지우지 않는 자리. 받는 저장소가 이 ref 를 알리므로 다음 push 는 그 뒤의 차이만 보낸다.
KEEP_REF = "refs/pcrun/keep/head"
PUSH_TIMEOUT_S = 60          # 실행마다의 push 시한(안전 상수) — 씨앗이 있으면 차이만 가므로 이 안에 끝난다
# 첫 씨앗 push 시한(안전 상수, 설정 아님) — 저장소 전체를 보낸다. 실측 535 MiB 가 wg0 51초, WiFi 203초였다(판 4).
SEED_TIMEOUT_S = 1800


def _push_refs(worktree, target, repo, refspecs, *, key, ssh_bin, timeout):
    """`refspecs` 를 PC 의 받는 저장소에 한 번의 `git push --porcelain` 으로 민다 -> `(ref 별 결과, 까닭 한 줄)`.

    ref 별 결과는 `{대상 ref: (깃발, 요약)}` 이고(`_porcelain`), push 를 못 띄웠거나 시한을 넘겼으면 None 이다. 까닭은
    표준 오류에서 git 안내를 뺀 마지막 줄이다(`_reason`) — 결과 줄이 없을 때 실패의 까닭으로 쓴다.

    `--no-verify` 는 워크트리의 pre-push 훅을 건너뛴다 — 스냅숏 push 는 사람의 push 가 아니라 운반이라 훅의 사정으로
    막히면 안 된다(원본 remote-run 과 같다). `--quiet` 는 porcelain 결과 줄까지 지워 쓰지 않는다. 제 프로세스 그룹으로
    띄워 시한을 넘기면 그룹째 멈춘다. `LC_ALL=C` 는 `_reason` 이 걸러 낼 git 안내를 영어로 받으려는 것이다(이슈 #20547)."""
    env = dict(os.environ, LC_ALL="C", GIT_SSH_COMMAND=shlex.join([ssh_bin, "-i", key, *pcs.PUSH_SSH_OPTS]))
    argv = ["git", "-C", worktree, "push", "--porcelain", "--no-verify",
            "%s:%s" % (target, inbox_path(repo)), *refspecs]
    try:
        p = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, start_new_session=True)
    except OSError as exc:
        return None, "%s: %s" % (type(exc).__name__, exc)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(p)
        for f in (p.stdout, p.stderr):
            f.close()
        return None, "push 가 %s초 시한을 넘겼다" % timeout
    except BaseException:
        _kill_group(p)
        raise
    return _porcelain(out.decode("utf-8", "replace")), _reason(err.decode("utf-8", "replace"))


def _porcelain(text):
    """`git push --porcelain` 표준 출력 -> `{대상 ref: (깃발, 요약)}`. 결과 줄은 탭으로 가른
    `<깃발> <보낸 것>:<대상> <요약>` 이고 깃발 `!` 만 거절이다(` `·`+`·`*`·`=` 는 됐거나 이미 같다). `To …`·`Done` 줄은
    그 꼴이 아니라 빠진다."""
    got = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and len(parts[0]) == 1 and ":" in parts[1]:
            got[parts[1].rsplit(":", 1)[1]] = (parts[0], parts[2].strip())
    return got


def _ref_result(results, ref, why):
    """한 ref 의 결과 -> `(됐나, 까닭)`. 결과 줄이 없으면(인증·연결 실패로 push 가 시작도 못 했다) 표준 오류의 까닭."""
    flag, summary = results.get(ref, (None, ""))
    if flag is None:
        return False, why or "push 결과에 %s 가 없다" % ref
    if flag == "!":
        return False, summary or "거절"
    return True, ""


def push(worktree, target, repo, rid, sha, *, key, ssh_bin, head=None, timeout=PUSH_TIMEOUT_S):
    """`sha` 를 PC `target`(`user@host`)의 받는 저장소에 `refs/pcrun/run/<rid>` 로 민다 -> `(성공, 까닭 한 줄)`.

    `head` 를 주면 같은 push 에 `+<head>:KEEP_REF`(씨앗)를 더한다. 성공은 실행 ref 의 결과 줄 하나로 가른다 — 씨앗이
    거절돼도(나란한 push 와 잠금을 다툼 등) 실행은 간다. 그때는 성공에 씨앗을 못 바꾼 까닭을 담아 돌려주고, 아니면
    성공의 까닭은 빈 글이다. 실패의 까닭은 거절 요약이거나 표준 오류에서 git 안내를 뺀 마지막 줄이다(`_reason`)."""
    run_ref = RUN_REFS + rid
    specs = ["+%s:%s" % (sha, run_ref)] + (["+%s:%s" % (head, KEEP_REF)] if head else [])
    results, why = _push_refs(worktree, target, repo, specs, key=key, ssh_bin=ssh_bin, timeout=timeout)
    if results is None:
        return False, why
    ok, reason = _ref_result(results, run_ref, why)
    if not ok or not head:
        return ok, reason
    kept, keep_why = _ref_result(results, KEEP_REF, why)
    return True, "" if kept else "씨앗 ref 를 못 바꿨다 — %s" % keep_why


def seed(worktree, target, repo, sha, *, key, ssh_bin, timeout=SEED_TIMEOUT_S):
    """`sha` 를 PC 의 받는 저장소에 씨앗 ref(`KEEP_REF`)로 민다 -> `(성공, 까닭 한 줄)` — `bin/pc seed` 가 부른다.
    받는 저장소가 아직 없으면 PC 쪽이 bare 로 만든다(`pcagent.receive_pack_argv`)."""
    results, why = _push_refs(worktree, target, repo, ["+%s:%s" % (sha, KEEP_REF)], key=key, ssh_bin=ssh_bin,
                              timeout=timeout)
    if results is None:
        return False, why
    return _ref_result(results, KEEP_REF, why)


def local_commits(worktree, shas):
    """`shas` 가운데 이 저장소에 커밋으로 있는 것 -> set, 못 물었으면 None. `cat-file --batch-check` 한 번이다.

    push 는 받는 쪽이 알린 ref 가운데 보내는 쪽에 객체가 있는 것만 바탕으로 쓴다 — PC 의 씨앗이 여기서 이미 지워진
    커밋(지운 브랜치가 2주 뒤 prune 됨)을 가리키면 씨앗이 있어도 저장소 전체가 간다. 실제 index 는 건드리지 않는다."""
    want = [x for x in shas if isinstance(x, str) and len(x) in (40, 64) and all(c in "0123456789abcdef" for c in x)]
    if not want:
        return set()
    try:
        raw = _git(worktree, ["cat-file", "--batch-check=%(objecttype)"], dict(os.environ, GIT_OPTIONAL_LOCKS="0"),
                   input="".join(x + "^{commit}\n" for x in want).encode("ascii"))
    except (RuntimeError, OSError):
        return None
    return {x for x, line in zip(want, raw.decode("ascii", "replace").splitlines()) if line.strip() == "commit"}


# git 이 push 실패 뒤에 늘 덧붙이는 안내 — ssh 가 한 진짜 말(인증·호스트 키·이름 풀이·거절)이 이 앞에 있다
_GIT_BOILERPLATE = ("fatal: Could not read from remote repository", "Please make sure you have the correct access rights",
                    "and the repository exists")


def _reason(stderr):
    """표준 오류의 마지막 비지 않은 줄 가운데 git 안내가 아닌 것. 전부 안내면 마지막 비지 않은 줄, 빈 글이면 빈 글."""
    lines = [ln.strip() for ln in stderr.splitlines() if ln.strip()]
    real = [ln for ln in lines if not ln.startswith(_GIT_BOILERPLATE)]
    return (real or lines or [""])[-1]


# ── sync 묶음 ───────────────────────────────────────────────────────────────

def pack(path, name):
    """파일이나 디렉터리를 구성원 이름 `name` 아래로 tar.gz 한 묶음 -> `(바이트, sha256 hex)`.

    같은 내용이면 같은 바이트다(구성원 이름순, mtime 0, uid·gid 0, 소유자 이름 빈 글, gzip mtime 0, 모드는 실행 비트만
    남긴 0755·0644). 심링크와 `__pycache__`·`*.pyc` 는 싣지 않는다(import 할 때마다 바뀌어 해시가 늘 달라지고, 걷는 도중
    사라지면 묶기가 깨진다). 내용 합계가 TOTAL_MAX 를 넘으면 ValueError."""
    if os.path.islink(path):
        raise ValueError("심링크는 묶지 않는다: %s" % path)
    entries = []      # [(구성원 이름, 실제 경로, 디렉터리인가)]
    if os.path.isdir(path):
        entries.append((name, path, True))
        for top, dirs, files in os.walk(path):
            rel = os.path.relpath(top, path)
            arc = name if rel == "." else "%s/%s" % (name, rel.replace(os.sep, "/"))
            dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not os.path.islink(os.path.join(top, d)))
            for d in dirs:
                entries.append(("%s/%s" % (arc, d), os.path.join(top, d), True))
            for f in sorted(files):
                if f.endswith(".pyc"):
                    continue
                full = os.path.join(top, f)
                if os.path.isfile(full) and not os.path.islink(full):
                    entries.append(("%s/%s" % (arc, f), full, False))
    else:
        entries.append((name, path, False))
    entries.sort(key=lambda e: e[0])
    total = sum(os.path.getsize(p) for _, p, is_dir in entries if not is_dir)
    if total > TOTAL_MAX:
        raise ValueError("묶음 초과: 합계 %s" % _mb(total))
    raw = io.BytesIO()
    with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
            for arc, full, is_dir in entries:
                info = tarfile.TarInfo(arc)
                info.mtime, info.uid, info.gid, info.uname, info.gname = 0, 0, 0, "", ""
                if is_dir:
                    info.type, info.mode = tarfile.DIRTYPE, 0o755
                    tf.addfile(info)
                    continue
                info.mode = 0o755 if os.stat(full).st_mode & 0o111 else 0o644
                with open(full, "rb") as fh:
                    data = fh.read()
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
    blob = raw.getvalue()
    return blob, hashlib.sha256(blob).hexdigest()
