"""ref 스냅샷 캐시 — `/code` 코드 탐색(이슈 #341)의 엔진 절반.

**키는 sha 다.** `git grep <ref>` 는 저장소 전체에 0.9초라 타이핑을 못 따라온다.
그래서 ref 를 한 번 `git archive` 로 풀어 두고(이진 제외 1.3초·340MB) rg 로
훑는다(6~51ms). 브랜치가 앞으로 가면 sha 가 바뀌어 새 스냅샷이 생기고 옛것은
`evict` 가 지운다 — ref 이름으로 키를 잡으면 낡은 트리를 새것처럼 검색한다.

**반쯤 풀린 트리는 스냅샷이 아니다.** `<sha>.tmp` 에 풀고 완성 뒤 `rename` —
디렉터리가 있으면 완성본이다. 생성은 `<sha>.lock`(O_EXCL) 1회. 잠겨 있으면
기다리지 않고 `Pending` 을 낸다(핸들러 스레드가 1.3초 동안 여럿 잠들면 안 된다).

**파일 하나를 보려고 저장소가 다 풀리기를 기다리지 않는다**(이슈 #20668). 화면은 `glance` 로 연다 — 푼 판이 있으면 그것,
없으면 `git ls-tree` 의 파일 목록만 든 얇은 판(`light`)이다. 얇은 판의 본문은 `git show` 가 준다. 푸는 일(`build_soon`)과
넘친 옛 판을 지우는 일(`evict_soon`)은 뒤쪽 스레드가 한 번에 하나씩 한다.
"""
import dataclasses
import functools
import html
import json
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata

import config
import gitlog
import symbols

SHA40 = re.compile(r"^[0-9a-f]{40}$")
FILES_NAME = ".files"      # 선행 점. grep 은 `--hidden` 으로 돌아 숨김 파일도
                           # 훑으므로, 이 마커는 rg `-g '!/.files'` 로 명시 제외한다
RG = "/usr/bin/rg"
HITS_MAX_LINES = 300       # 조각 한 장의 stdout 상한 — 넘으면 rg 를 죽이고 "더 좁혀라"
HITS_PER_FILE = 3
PATH_HITS_MAX = 50
Q_MAX = 200
GLOBS_MAX = 8              # 좁힘 칸(`-g`) 상한 — 화면에서 오는 값이다
SNIP_LEAD = 40             # 매치 중심 스니펫 — 첫 매치 앞에 남기는 **칸** 수(한글·전각은 2칸. search.SNIPPET_RADIUS 와 같은 값)
SNIP_WIDTH = 300           # 스니펫 전체 상한 — 옛 `t.strip()[:300]` 과 같은 값


@dataclasses.dataclass
class Snap:
    repo_key: str
    sha: str
    root: str
    files: list
    fileset: frozenset
    symbols: str = None        # .symbols 절대 경로. 옛 스냅샷은 None
    light: bool = False        # 아직 안 푼 판(`glance`) — `root` 에 파일이 없고 심볼 색인도 없다


@dataclasses.dataclass
class Pending:
    since: float


def sha_dir(repo_key, sha):
    return os.path.join(config.CODE_CACHE_ROOT, repo_key, sha)


def _unlink_if_exists(path):
    """lock 파일 정리 — 없어도(다른 스레드가 먼저 지웠어도) 조용히 넘어간다."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def _read_files(root):
    with open(os.path.join(root, FILES_NAME), "rb") as f:
        raw = f.read().decode("utf-8", "surrogateescape")
    files = [p for p in raw.split("\0") if p]
    return files, frozenset(files)


def load(repo_key, sha):
    """완성된 스냅샷만. 없으면 None(생성하지 않는다)."""
    root = sha_dir(repo_key, sha)
    if not os.path.isdir(root) or not os.path.exists(os.path.join(root, FILES_NAME)):
        return None
    try:
        os.utime(root, None)          # 마지막 접근 — evict 순서
    except OSError:
        pass
    files, fileset = _read_files(root)
    sym = os.path.join(root, symbols.SYMBOLS_NAME)
    return Snap(repo_key, sha, root, files, fileset,
                sym if os.path.exists(sym) else None)


def archive(repo_path, sha, dest, include=()):
    """`sha` 의 추적 파일 가운데 경로 패턴 `include`(git pathspec — `*.java` 는 어느 깊이에도 맞는다)에 맞는
    것만 `dest` 에 푼다. 색인기의 심볼 원천(이슈 #1382 결정 이력 31)이 쓴다. 실패는 `gitlog.GitError`.
    `git archive` 는 아무 파일에도 안 맞는 패턴이 하나라도 있으면 실패하므로, 끝말(`*.확장자`) 패턴은 그 SHA 의
    파일 목록에 있는 것만 넘긴다 — 하나도 없으면 아무것도 풀지 않는다."""
    if include:
        rc, out, err = gitlog._run(repo_path, "ls-tree", "-r", "-z", "--name-only", sha)
        if rc != 0:
            raise gitlog.GitError("git ls-tree 실패: " + (err.strip().splitlines() or [f"종료코드 {rc}"])[-1])
        names = [n for n in out.split("\0") if n]
        include = [g for g in include
                   if not g.startswith("*.") or any(n.endswith(g[1:]) for n in names)]
        if not include:
            return
    _pipe(repo_path, sha, dest, (), include)


def _pipe(repo_path, sha, dest, excludes, includes=()):
    """git archive | tar -x. 둘 다 rc 0 이어야 성공. 타임아웃은 gitlog 와 같은 60초."""
    specs = [*includes, *(f":!{pat}" for pat in excludes)]
    ar = subprocess.Popen(["git", "-C", repo_path, "archive", sha, *specs],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    tar = subprocess.Popen(["tar", "-x", "-C", dest], stdin=ar.stdout,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    ar.stdout.close()
    try:
        _out, tar_err = tar.communicate(timeout=gitlog.GIT_TIMEOUT_SEC)
        _o, ar_err = ar.communicate(timeout=gitlog.GIT_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        for p in (ar, tar):
            p.kill()
            p.wait()      # kill 만 하고 안 거두면 좀비 — 반드시 reap
        raise gitlog.GitError(f"git archive 가 {gitlog.GIT_TIMEOUT_SEC}초 안에 안 끝났다")
    if ar.returncode != 0:
        tail = ar_err.decode("utf-8", "replace").strip().splitlines()
        raise gitlog.GitError("git archive 실패: " + (tail[-1] if tail else f"종료코드 {ar.returncode}"))
    if tar.returncode != 0:
        tail = tar_err.decode("utf-8", "replace").strip().splitlines()
        raise gitlog.GitError("tar 실패: " + (tail[-1] if tail else f"종료코드 {tar.returncode}"))


def snapshot(repo_key, sha):
    """Snap 또는 Pending. sha 는 40자 hex(호출부가 rev-parse 로 만든 값) — 아니면
    ValueError, git 호출 0회."""
    if not SHA40.match(sha or ""):
        raise ValueError(f"sha 가 아니다: {str(sha)[:40]}")
    spec = config.merge_repo(repo_key)
    if spec is None:
        raise ValueError(f"저장소 없음: {repo_key[:40]}")
    got = load(repo_key, sha)
    if got is not None:
        return got
    root = sha_dir(repo_key, sha)
    os.makedirs(os.path.dirname(root), exist_ok=True)
    lock = root + ".lock"
    tmp = root + ".tmp"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
    except FileExistsError:
        try:
            age = time.time() - os.stat(lock).st_mtime
        except FileNotFoundError:
            age = 0
        if age <= config.CODE_LOCK_STALE_SEC:
            return Pending(since=time.time() - age)
        # 죽은 프로세스의 lock — 지우고 이번 요청이 만든다. 여러 스레드가
        # 동시에 같은 죽은 lock 을 보고 여기까지 올 수 있다(둘 다 unlink 성공
        # → 각자 재생성). 그래서 재생성도 첫 open 과 같은 경합 보호가
        # 필요하다 — 지지 않은 쪽만 lock 을 쥔다.
        _unlink_if_exists(lock)
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
        except FileExistsError:
            # 재생성 경합에서 졌다 — 이긴 스레드가 이미 짓고 있다.
            return Pending(since=time.time())
    try:
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        excludes = list(config.CODE_SNAPSHOT_EXCLUDE) + list(
            config.CODE_SNAPSHOT_EXCLUDE_DIRS.get(repo_key, ()))
        _pipe(spec["path"], sha, tmp, excludes)
        rc, out, err = gitlog._run(spec["path"], "ls-tree", "-r", "--name-only", "-z", sha, "--")
        if rc != 0:
            raise gitlog.GitError("ls-tree 실패: " + (err.strip().splitlines() or ["?"])[-1])
        with open(os.path.join(tmp, FILES_NAME), "wb") as f:
            f.write(out.encode("utf-8", "surrogateescape"))
        symbols.build(tmp)          # ← rename 앞이라 원자성을 상속한다
        _discard(root)              # `load` 가 못 읽은 폴더가 남아 있으면 지우다 만 것이다 — 두면 rename 이 진다
        os.rename(tmp, root)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    finally:
        _unlink_if_exists(lock)
    evict_soon()
    return load(repo_key, sha)


# ── 뒤에서 풀고 지우기(이슈 #20668) ─────────────────────────────────────────
_BG_SLOT = threading.Lock()        # 풀기와 지우기는 콘솔에서 한 번에 하나 — 여럿이 함께 돌면 디스크와 GIL 을 다툰다
_BG_LOCK = threading.Lock()        # 아래 둘을 지킨다
_BUILDING = set()                  # (저장소 키, sha) — 줄 섰거나 푸는 중
_FAILED = {}                       # (저장소 키, sha) → 마지막 실패 까닭. 화면이 다시 열리면(`build_soon`) 지운다
_FAILED_MAX = 32


def glance(repo_key, sha):
    """푼 판이 있으면 그것, 없으면 파일 목록만 든 얇은 판. 풀기를 기다리지도 시작하지도 않는다."""
    if not SHA40.match(sha or ""):
        raise ValueError(f"sha 가 아니다: {str(sha)[:40]}")
    got = load(repo_key, sha)
    if got is not None:
        return got
    spec = config.merge_repo(repo_key)
    if spec is None:
        raise ValueError(f"저장소 없음: {repo_key[:40]}")
    files = gitlog.tree_files(spec["path"], sha)
    if files is None:
        raise gitlog.GitError("git ls-tree 실패 — 파일 목록을 못 읽었다")
    return Snap(repo_key, sha, sha_dir(repo_key, sha), files, frozenset(files), light=True)


def build_soon(repo_key, sha):
    """이 판을 뒤쪽 스레드에서 푼다. 이미 줄 섰거나 푸는 중이면 아무것도 안 한다."""
    key = (repo_key, sha)
    with _BG_LOCK:
        if key in _BUILDING:
            return
        _BUILDING.add(key)
        _FAILED.pop(key, None)
    threading.Thread(target=_build, args=key, daemon=True, name=f"code-snap-build-{sha[:10]}").start()


def _build(repo_key, sha):
    key, why = (repo_key, sha), None
    try:
        with _BG_SLOT:
            snapshot(repo_key, sha)
    except Exception as e:  # noqa: BLE001 — 까닭은 화면이 읽는다(`build_error`)
        why = str(e) or e.__class__.__name__
    with _BG_LOCK:
        _BUILDING.discard(key)
        if why:
            while len(_FAILED) >= _FAILED_MAX:
                _FAILED.pop(next(iter(_FAILED)))
            _FAILED[key] = why


def build_error(repo_key, sha):
    """뒤쪽 풀기가 진 까닭. 안 졌으면 None."""
    with _BG_LOCK:
        return _FAILED.get((repo_key, sha))


def evict_soon():
    """넘친 옛 판을 뒤쪽 스레드에서 지운다 — 파일 수만 개를 지우는 몇 초를 화면이 기다리지 않게."""
    def run():
        with _BG_SLOT:
            evict()
    threading.Thread(target=run, daemon=True, name="code-snap-evict").start()


DEL = ".del"


def _discard(d):
    """판 폴더 하나를 지운다. 이름부터 바꾼다 — 지우는 몇 초 사이에 콘솔이 꺼져도 `<sha>` 자리에 반쯤 지운 폴더가 남지 않는다.
    남은 `<sha>.del` 은 다음 `evict` 가 마저 지운다."""
    away = f"{d}.{time.time_ns():x}{DEL}"
    try:
        os.rename(d, away)
    except OSError:
        return
    shutil.rmtree(away, ignore_errors=True)


def _drop_preview_cache(snap_dir):
    """스냅샷 한 칸을 지울 때 같은 키(`<저장소>/<sha>`)의 미리보기 캐시도 지운다.

    그 캐시(재생성한 wpack, `config.CODE_PREVIEW_ROOT`)는 **스냅샷 밖**에 있어
    상한도 TTL 도 하나 안 받는다 — 여기서 안 지우면 근거가 될 스냅샷이 사라진
    뒤에도 영영 남아 자란다.

    **`evict` 의 반환 목록엔 넣지 않는다**: 반환은 "지운 *스냅샷* 디렉터리 목록"
    이라는 계약이고, 미리보기 칸을 섞으면 그걸 세는 호출부의 뜻이 조용히 바뀐다."""
    sha = os.path.basename(snap_dir)
    repo_key = os.path.basename(os.path.dirname(snap_dir))
    shutil.rmtree(os.path.join(config.CODE_PREVIEW_ROOT, repo_key, sha),
                  ignore_errors=True)


def evict(now=None):
    """상한(`CODE_SNAPSHOT_MAX_PER_REPO`, **저장소마다**)·TTL 을 넘긴 스냅샷을
    지운다. 반환: 지운 디렉터리 목록. `.tmp`·`.lock` 은 대상이 아니다(생성 중).

    **상한을 저장소 합산으로 세면 안 된다**: 횡단 검색(`repos=`)이 한 질의에서
    두 저장소를 번갈아 만지므로, 합산 칸이 매번 상대 저장소의 스냅샷을 밀어내
    질의마다 1.3초짜리 재생성이 돈다. 그래서 저장소별로 세고 저장소 안에서만
    자른다 — TTL 은 저장소와 무관하니 그대로다.

    이름이 40자 16진(`SHA40`)인 디렉터리만 스냅샷으로 센다. `<sha>.tmp`(푸는
    중)·`<sha>.lock` 을 세면 만드는 중인 트리가 상한 계산의 희생자가 된다.

    스냅샷을 지울 때 **같은 키의 미리보기 캐시도 함께 지운다**(이슈 #380 Task 15) —
    `_drop_preview_cache` 참조."""
    now = time.time() if now is None else now
    root = config.CODE_CACHE_ROOT
    if not os.path.isdir(root):
        return []
    gone = []
    for repo_key in sorted(os.listdir(root)):
        rdir = os.path.join(root, repo_key)
        if not os.path.isdir(rdir):
            continue
        entries = []
        for name in os.listdir(rdir):
            d = os.path.join(rdir, name)
            if name.endswith(DEL):
                shutil.rmtree(d, ignore_errors=True)     # 지난번에 지우다 만 것
            if not SHA40.match(name) or not os.path.isdir(d):
                continue
            try:
                entries.append((os.stat(d).st_mtime, d))
            except FileNotFoundError:
                continue
        entries.sort()                               # 오래된 접근 먼저
        keep = []
        for mtime, d in entries:
            if now - mtime > config.CODE_SNAPSHOT_TTL_SEC:
                gone.append(d)
            else:
                keep.append(d)
        over = len(keep) - config.CODE_SNAPSHOT_MAX_PER_REPO
        if over > 0:
            gone.extend(keep[:over])
    for d in gone:
        _discard(d)
        _drop_preview_cache(d)
    return gone


@dataclasses.dataclass
class GrepResult:
    hits: list
    truncated: bool
    error: str = None          # None 허용 — `Snap.symbols` 와 같은 표기(PEP 604 는 3.10+ 전용)
    ms: int = 0
    cancelled: bool = False    # 바깥 취소(`cancel` 표식)로 rg 를 죽였다 — 결과는 반쪽이다


def _case_insensitive(q):
    """smart-case — 대문자가 하나라도 있으면 구분한다(rg `-S` 와 같은 규칙)."""
    return q == q.lower()


# 화면의 대소문자 3태 → rg 플래그. 값은 화면(쿼리 문자열)에서 오므로 모르는
# 값이 올 수 있다 — `.get(case, "-S")` 로 기본(smart-case)에 떨어뜨린다.
CASE_FLAG = {"auto": "-S", "s": "-s", "i": "-i"}


# 바깥 취소 감시 주기(초). 표식이 서면 `Event.wait` 가 곧장 깨므로 이 값은 **rg 가 스스로
# 끝난 뒤 감시 스레드가 물러나는 지연**일 뿐이다 — 취소 반응 시간이 아니다.
CANCEL_POLL_SEC = 0.05


def _watch(p, cancel):
    """`cancel`(`threading.Event`)이 서면 rg 자식을 죽이는 감시 스레드(이슈 #1381 ④).

    읽기 루프 안에서 표식을 보면 안 되는 이유: 매치가 없는 질의는 rg 가 한 줄도 안 내
    `for raw in p.stdout` 이 끝날 때까지 막힌다 — 그 사이 바깥 취소를 볼 자리가 없다.
    그래서 따로 서서 기다린다. 데몬이라 콘솔 종료를 붙잡지 않는다."""
    def run():
        while p.poll() is None:
            if cancel.wait(CANCEL_POLL_SEC):
                if p.poll() is None:
                    try:
                        p.kill()
                    except OSError:
                        pass
                return
    t = threading.Thread(target=run, name="rg-cancel", daemon=True)
    t.start()
    return t


def _rg_stream(args, root, missing, cancel, consume, stdin=None):
    """rg 한 번 — 실행·감시·타임아웃·reap 의 **한 벌**(`grep_dir`). 리포트용 `grep_spots`·`grep_files` 는
    리포트가 본문 색인으로 옮겨 가며 지웠다(이슈 #1382 T5).

    `consume(p)` 가 stdout 을 읽어 `(hits, truncated)` 를 낸다(상한에 닿으면 스스로
    `p.kill()`). 반환은 `(GrepResult 또는 None, hits, truncated, rc, err, ms)` — 앞이
    None 이 아니면 그대로 내고 끝이다(루트 없음·rg 없음·타임아웃·취소). `stdin` 은 파일이 아니라 글을 훑을 때
    (`linegrep`) 그 글이 든 파일 객체다."""
    t0 = time.monotonic()
    if cancel is not None and cancel.is_set():
        return GrepResult([], False, cancelled=True), [], False, None, "", 0
    if not os.path.isdir(root):
        # 스냅샷이면 `evict` 가 이 Snap 을 든 사이에 루트를 지운 것이다.
        # `Popen(cwd=없는 디렉터리)` 도 FileNotFoundError 라 아래 갈래가
        # "rg 가 없다" 로 거짓말했다(위생 2).
        return GrepResult([], False, error=missing), [], False, None, "", 0
    try:
        p = subprocess.Popen(args, cwd=root, stdin=stdin, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
    except FileNotFoundError:
        return (GrepResult([], False, error=f"rg 가 없다({RG}) — 이 머신에 ripgrep 을 설치하라"),
                [], False, None, "", 0)
    if cancel is not None:
        _watch(p, cancel)
    hits, truncated = [], False
    try:
        hits, truncated = consume(p)
        err = p.stderr.read().decode("utf-8", "replace")
        rc = p.wait(timeout=gitlog.GIT_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()          # kill 만 하고 안 거두면 좀비 — 반드시 reap
        return GrepResult(hits, True, error="rg 가 60초 안에 안 끝났다"), hits, True, None, "", 0
    finally:
        p.stdout.close()
        p.stderr.close()
    ms = int((time.monotonic() - t0) * 1000)
    if cancel is not None and cancel.is_set():
        return GrepResult(hits, False, ms=ms, cancelled=True), hits, False, rc, err, ms
    return None, hits, truncated, rc, err, ms


def _char_spans(b, submatches):
    """rg `--json` 의 바이트 오프셋 → 문자 오프셋 `((start, end), …)`.

    **줄당 한 번만 디코딩한다**(이슈 #1381 ①). 옛 꼴은 매치마다 줄 머리부터 다시
    디코딩해 비용이 줄 길이 × 매치 수였다 — 리포트 한 줄이 8.1MB 이고 짧은 라틴
    질의가 그 줄에 수백 번 걸려 `vls` 13.4초 중 10.6초가 `bytes.decode` 였다.
    여기서는 앞 매치 끝까지의 문자 수를 들고 다음 매치 앞 토막만 디코딩한다(누적)."""
    spans = []
    pb = pc = 0
    for sm in submatches or ():
        try:
            bs, be = int(sm["start"]), int(sm["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if bs < pb:
            # 순서가 어긋난 매치(rg 는 내지 않는다) — 처음부터 센다
            pb, pc = 0, 0
        cs = pc + len(b[pb:bs].decode("utf-8", "replace"))
        ce = cs + len(b[bs:be].decode("utf-8", "replace"))
        pb, pc = be, ce
        if ce > cs:
            spans.append((cs, ce))
    return tuple(spans)


def latest_worktree(spec):
    """최신 develop 워크트리 자리(있으면) 또는 None — 통합검색 코드 본문(이슈 #1381 ③)과 색인기의 심볼
    재생성(이슈 #1382 T4)이 같이 읽는다. 사이트 설정(`config.CODE_LATEST_WORKTREE`)이 비면 저장소 밑
    `.worktrees/latest-develop` 이다."""
    root = config.CODE_LATEST_WORKTREE or (
        os.path.join(spec["path"], ".worktrees", "latest-develop") if spec else "")
    return root if root and os.path.isdir(root) else None


_IGNORED_MEMO = {}                 # (워크트리, HEAD) → 추적되지만 무시 규칙에 걸린 경로들 — 최근 하나만
_IGNORED_LOCK = threading.Lock()


def tracked_ignored(root, head):
    """`root` 에서 추적되지만 무시 규칙(`.gitignore` 등)에 걸린 파일들(정렬된 튜플, 이슈 #1382 결정 11 ①).
    rg 는 무시 규칙을 따라 이 파일들을 건너뛰지만, 이름으로 주면 본다. 목록은 워크트리 HEAD 로 메모한다 —
    질의마다 git 을 띄우지 않는다. 못 읽으면 빈 튜플(메모하지 않는다)."""
    key = (root, head)
    got = _IGNORED_MEMO.get(key)
    if got is not None:
        return got
    rc, out, _err = gitlog._run(root, "--no-optional-locks", "ls-files", "-ci", "--exclude-standard", "-z")
    if rc != 0:
        return ()
    files = tuple(sorted(p for p in out.split("\0") if p))
    with _IGNORED_LOCK:
        _IGNORED_MEMO.clear()
        _IGNORED_MEMO[key] = files
    return files


# ── 경로 말(이슈 #1720 후보 2, 시안 15.1) ──────────────────────────────────────
#
# 창의 「경로」 칸에 사람이 치는 말을 rg glob 으로 읽는 **한 함수**(`path_globs`)와, 그 glob 을 rg 와 같은 뜻으로 경로
# 하나에 거는 매처(`_Matcher`)다. rg(`-g` + `--glob-case-insensitive`)·`glob_keep`(무시 규칙에 걸린 추적 파일)·
# 이름 색인의 경로 술어(`PathScope.match`)가 모두 이 둘을 쓴다 — 셋이 따로 읽으면 같은 칸이 갈래마다 다른 파일을
# 고른다(옛 `glob_keep` 은 「`/` 가 없으면 어느 깊이든」 이었고 rg 는 가운데 `/` 가 있으면 뿌리에 맸다: `devicerelay/**`
# 가 rg 0행).
#
# rg glob 의 뜻(실측 rg 15.1, 2026-11-13): gitignore 꼴이다 — 끝 말고 `/` 가 있으면 뿌리에 매이고, 없으면 어느 깊이의
# 이름에나 맞는다. `*`·`?`·`[…]` 는 `/` 를 넘지 않고 `**` 는 칸 여럿이다. 뒤엣것이 이긴다. **긍정 glob 이 디렉터리에
# 맞아도 그 밑 파일은 들지 않고**(`-g share` 0개), **부정 glob 이 디렉터리에 맞으면 그 밑 전부가 빠진다**.

PATH_META = frozenset("*?[]{}")
PATH_ERROR = "경로 말을 읽지 못했다"
_PATH_WHY = (("unclosed character class", "「[」 를 닫는 「]」 가 없다"),
             ("unclosed alternate group", "「{」 를 닫는 「}」 가 없다"))


class GlobError(ValueError):
    """glob 을 읽지 못했다 — 글은 rg 의 오류 글과 같은 꼴(`unclosed character class; missing ']'`)."""


def _split_words(raw):
    """칸 값 → 조각(쉼표로, `{…}` 안의 쉼표는 가르지 않는다). 앞뒤 공백을 떼고 빈 조각은 버린다."""
    out, cur, depth = [], [], 0
    for ch in raw:
        if ch == "{":
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
        if ch == "," and not depth:
            out.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    out.append("".join(cur))
    return [w.strip() for w in out if w.strip()]


def path_words(words):
    """경로 칸 값(글 하나 또는 쉼표로 가른 목록) → 조각 목록(`GLOBS_MAX` 개까지)."""
    if words is None:
        return []
    raw = words if isinstance(words, str) else ",".join(w for w in words if w)
    return _split_words(raw)[:GLOBS_MAX]


def path_globs(words):
    """경로 말 → rg glob 목록(시안 15.1). 쉼표로 여럿·`!` 빼기. 메타 글자(`* ? [ ] { }`)가 없는 말은 「이름 말」 —
    마지막 칸만 앞부분 맞춤(`devicerelay` → `**/devicerelay*/**`·`**/devicerelay*`), 끝이 `/` 면 그 폴더 그대로
    (`devicerelay/` → `**/devicerelay/**`). 메타 글자가 있으면 rg glob 그대로이되 `/`·`**/` 로 시작하지 않으면 앞에
    `**/` 를 붙인다. `/` 로 시작하면 저장소·자리 맨 위에 맨다. 대소문자는 부르는 쪽이 늘 안 가린다(rg
    `--glob-case-insensitive`, 매처의 `ci`)."""
    out = []
    for w in path_words(words):
        neg = w.startswith("!")
        body = w[1:].strip() if neg else w
        if not body:
            continue
        if PATH_META.isdisjoint(body):
            anchored, folder = body.startswith("/"), body.endswith("/")
            b = "/".join(p for p in body.split("/") if p).replace("\\", "\\\\")
            if not b:
                continue
            head = "/" if anchored else "**/"
            got = [f"{head}{b}/**"] if folder else [f"{head}{b}*/**", f"{head}{b}*"]
        else:
            got = [body if body.startswith(("/", "**/")) else "**/" + body]
        out += ["!" + g for g in got] if neg else got
    return out


def _glob_class(pat, i):
    """`[` 다음 자리 `i` 부터 글자 묶음 하나 → (정규식, 다음 자리)."""
    j, neg = i, False
    if j < len(pat) and pat[j] in "!^":
        neg, j = True, j + 1
    body, first = [], True
    while j < len(pat) and (pat[j] != "]" or first):
        c = pat[j]
        if c == "\\" and j + 1 < len(pat):
            body.append(re.escape(pat[j + 1]))
            j += 2
        else:
            body.append("-" if (c == "-" and not first and j + 1 < len(pat) and pat[j + 1] != "]")
                        else re.escape(c))
            j += 1
        first = False
    if j >= len(pat):
        raise GlobError("unclosed character class; missing ']'")
    return "(?!/)[" + ("^" if neg else "") + "".join(body) + "]", j + 1


def _glob_body(pat, nested=False):
    """glob 한 꼴 → 정규식 조각. `**` 는 칸 하나 전체일 때만 여러 칸이다(gitignore 꼴)."""
    out, i, n = [], 0, len(pat)
    while i < n:
        c = pat[i]
        if c == "*" and pat.startswith("**", i) and (i == 0 or pat[i - 1] == "/") and (i + 2 == n or pat[i + 2] == "/"):
            if i + 2 == n:
                out.append(".*")
                i += 2
            else:
                out.append("(?:.*/)?")
                i += 3
        elif c == "*":
            while i < n and pat[i] == "*":
                i += 1
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
            i += 1
        elif c == "[":
            rx, i = _glob_class(pat, i + 1)
            out.append(rx)
        elif c == "{":
            if nested:
                raise GlobError("nested alternate groups are not allowed")
            depth, j = 1, i + 1
            while j < n and depth:
                if pat[j] == "{":
                    depth += 1
                elif pat[j] == "}":
                    depth -= 1
                j += 1
            if depth:
                raise GlobError("unclosed alternate group; missing '}'")
            alts = _split_alts(pat[i + 1:j - 1])
            out.append("(?:" + "|".join(_glob_body(a, nested=True) for a in alts) + ")")
            i = j
        elif c == "\\" and i + 1 < n:
            out.append(re.escape(pat[i + 1]))
            i += 2
        else:
            out.append(re.escape(c))
            i += 1
    return "".join(out)


def _split_alts(s):
    out, cur, depth = [], [], 0
    for ch in s:
        if ch == "," and not depth:
            out.append("".join(cur))
            cur = []
            continue
        depth += ch == "{"
        depth -= ch == "}" and depth > 0
        cur.append(ch)
    out.append("".join(cur))
    return out


def glob_rule(g, ci=False):
    """rg glob 하나(앞 `!` 포함) → (빼기냐, 폴더만이냐, 컴파일한 정규식). 못 읽으면 `GlobError`."""
    neg = g.startswith("!")
    p = g[1:] if neg else g
    folder = len(p) > 1 and p.endswith("/")
    p = p.rstrip("/") if folder else p
    if "/" not in p:
        p = "**/" + p                     # `/` 가 없으면 어느 깊이의 이름에나
    elif p.startswith("/"):
        p = p[1:]
    return neg, folder, re.compile(_glob_body(p) + r"\Z", re.I if ci else 0)


class _Matcher:
    """glob 규칙 묶음을 경로에 rg 처럼 건다 — 위 폴더 가운데 마지막으로 맞은 규칙이 빼기인 폴더가 있으면 빠지고, 파일은
    마지막으로 맞은 규칙을 따르며, 아무것도 안 맞으면 긍정 규칙이 하나라도 있을 때 빠진다.

    이름 색인은 경로 수만 개에 한 번씩 건다(경로 칸 글쇠마다 새 범위) — 그래서 빼기 규칙이 없으면(흔한 꼴) 긍정 규칙을
    정규식 하나로 묶어 경로마다 한 번만 맞춰 보고, 빼기 규칙이 있으면 폴더 판정을 폴더마다 한 번만 한다."""

    def __init__(self, rules):
        self.rules = rules
        self.positive = any(not neg for neg, _f, _r in rules)
        self.negative = any(neg for neg, _f, _r in rules)
        files = [rx.pattern[:-2] for neg, folder, rx in rules if not neg and not folder]
        flags = rules[0][2].flags if rules else 0
        # `\Z` 는 묶음 **밖** — `(?:A)|(?:B)\Z` 면 A 는 앞부분만 맞아도 통과한다(`*.js` 가 `app.json` 을 잡음).
        self._any = re.compile("(?:" + "|".join("(?:%s)" % f for f in files) + r")\Z", flags) if files else None
        self._dirs = {}

    def _dir_out(self, d):
        hit = self._dirs.get(d)
        if hit is None:
            last = None
            for neg, _folder, rx in self.rules:
                if rx.match(d):
                    last = neg
            k = d.rfind("/")
            hit = bool(last) or (k > 0 and self._dir_out(d[:k]))
            if len(self._dirs) > 50000:
                self._dirs.clear()
            self._dirs[d] = hit
        return hit

    def keep(self, path):
        if not self.negative:
            return not self.positive or (self._any is not None and self._any.match(path) is not None)
        k = path.rfind("/")
        if k > 0 and self._dir_out(path[:k]):
            return False
        last = None
        for neg, folder, rx in self.rules:
            if not folder and rx.match(path):
                last = neg
        return (not self.positive) if last is None else not last


@functools.lru_cache(maxsize=256)
def _matcher(globs, ci):
    return _Matcher(tuple(glob_rule(g, ci) for g in globs if g))


def glob_keep(path, globs, ci=False):
    """rg `-g` 꼴 목록을 경로 하나에 건다 — rg 는 **이름으로 준 파일에는 `-g` 를 걸지 않으므로**(실측)
    `files=` 로 훑기 전에 부르는 쪽이 거른다. 뜻은 rg 와 같다(위 머리말). `ci` 는 rg `--glob-case-insensitive`."""
    return _matcher(tuple((g or "").strip() for g in globs), bool(ci)).keep(path)


def path_error(original):
    """경로 말 오류(D30) → 한국어 한 줄 + 둘째 줄에 rg 원문."""
    why = next((w for k, w in _PATH_WHY if k in (original or "")), None)
    head = f"{PATH_ERROR} — {why}. 경로 칸을 고친다" if why else f"{PATH_ERROR}. 경로 칸을 고친다"
    return f"{head}\n{original}"


class PathScope:
    """경로 칸 하나 — 칸 글(`text`), rg glob(`globs`, `path_globs`), 저장소·자리 안 상대 경로에 거는 술어(`match`, 대소문자
    안 가림). 못 읽는 glob 이면 `error` 가 D30 글이고 `match` 는 늘 거짓이다. 같은 glob 이면 같은 범위다(`key`) — 이름
    색인이 범위 비트를 이 열쇠로 기억한다."""

    def __init__(self, words):
        self.words = tuple(path_words(words))
        self.text = ", ".join(self.words)
        self.globs = tuple(path_globs(self.words))
        self.key = self.globs
        self.error = None
        self._m = None
        try:
            self._m = _matcher(self.globs, True)
        except GlobError as e:
            bad = next((g for g in self.globs if _bad(g)), self.text)
            self.error = path_error(f"error parsing glob '{bad.lstrip('!')}': {e}")

    def __bool__(self):
        return bool(self.globs)

    def __eq__(self, other):
        return isinstance(other, PathScope) and other.key == self.key

    def __hash__(self):
        return hash(("PathScope", self.key))

    def match(self, rel):
        return self._m is not None and self._m.keep(rel)


def _bad(g):
    try:
        glob_rule(g)
        return False
    except GlobError:
        return True


def path_scope(words):
    """경로 칸 값 → `PathScope`, 비었으면 None."""
    s = PathScope(words)
    return s if s.globs else None


def grep_dir(root, q, *, regex=False, max_lines=HITS_MAX_LINES, per_file=HITS_PER_FILE,
             globs=None, case="auto", word=False, files=None, skip=0,
             exclude=(), missing="검색할 디렉터리가 없다", cancel=None, pcre=False, q_max=Q_MAX, glob_ci=False,
             no_ignore=False):
    """rg 를 **임의 디렉터리**에서 돌린다 — `grep()` 이 쓰던 실행 기제 그 자체다.
    스냅샷 전용이던 것을 이슈 #619 가 리포트 본문(`~/.watchdog/reports` 490장·
    118MB)에도 쓰려고 빼냈다. 상한·타임아웃·`p.kill()`·`--sort path` 결정성은
    **한 벌이어야 한다** — 갈래마다 rg 를 따로 조립하면 어느 갈래가 어디서
    잘리는지가 갈리고, 그 순간 "결과는 질의만의 함수" 계약이 갈래별로 다른 말이
    된다.

    인자는 `-e <q> -- .` 로 닫는다 — 선행 `-` 가 옵션이 될 길이 없다. stdout 을
    줄 세다 상한에서 프로세스를 죽인다(`head` 가 아니라 여기서 — SIGPIPE 에
    기대면 rg 가 언제 멈추는지 우리가 모른다).

    `--hidden`: rg 는 기본으로 숨김 파일·디렉터리를 건너뛴다. 대상이 무엇이든
    "파일은 있는데 매치는 없다" 를 만들지 않으려면 켜 둔다(스냅샷 쪽 근거는
    `grep()` 머리말).

    `--sort path`: rg 는 기본이 멀티스레드라 출력 순서가 매 실행 다르다. 상한에서
    죽이면 *어떤* 300줄이 남는지가 실행마다 갈린다(실측 300 중 37). 정렬을 켜면
    rg 가 단일 스레드로 떨어지지만 대상이 로컬 디스크라 여유가 크다(스냅샷 41ms ·
    리포트 118MB 30ms — 2026-09-16 실측, 더운 캐시). **자른 뒤의 결과가 질의만의
    함수여야 한다** — 이게 계약이다.

    `--json`: 매치 자리를 받는다. 정규식 모드의 마크를 파이썬 `re` 재실행 없이
    낼 수 있고(백트래킹 폭발 여지가 사라진다), 매치 중심 스니펫의 재료가 된다.
    **오프셋은 바이트다** — 문자 오프셋으로 바꿔서 담는다.

    `hits` 원소는 `(path, line, text, spans)` — `spans` 는 그 줄 안 매치 자리의
    **문자** 오프셋 튜플 `((start, end), …)` 다.

    `globs`: 화면의 좁힘 칸에서 오는 rg `-g` 값 목록(`*.java`·`!docs/**`).
    값마다 `-g` 를 따로 붙여 **별도 argv** 로 넘기므로 `-` 로 시작해도 옵션이
    되지 않는다. 빈 조각은 버리고 `GLOBS_MAX` 개까지만 받는다 — 사용자 입력이라
    상한이 있어야 한다.

    `exclude`: 부르는 쪽이 **늘** 빼는 것(스냅샷의 `.files`·`.symbols` 같은 색인
    자신). 이 목록은 사용자 glob **뒤에** 붙는다 — rg 는 한 경로에 여러 glob 이
    맞으면 명령행 **뒤엣것**이 이기므로, 앞에 두면 사용자가 친 `*` 한 글자가
    배제를 통째로 뒤집는다(스크래치 재현: 앞에 두면 `./.files ./.symbols` 가 섞임).

    `case`: `"auto"`(smart-case `-S`)·`"s"`(구분 `-s`)·`"i"`(무시 `-i`) 셋 중
    하나. 셋은 **서로 대체**한다 — rg 에 `-S` 와 `-i` 를 같이 주면 뒤엣것이
    이기지만, 그 우연에 기대지 않고 `CASE_FLAG` 로 하나만 고른다.

    `word`: `-w`. 단어 경계로 감싼다 — `id` 가 `width` 를 안 때린다.

    `files`: 상대경로 문자열 목록(없으면 None). 주면 마지막 대상 `.` 을
    **대체한다** — 더하면 목록을 줘도 트리 전체를 훑어 "이 파일들만" 계약이
    무너진다. 경로도 `--` 뒤라 선행 `-` 가 옵션이 될 길이 없다.

    `skip`: 앞에서 버릴 매치 줄 수("더 보기" 페이징). **`max_lines` 는 skip 을
    포함한 총량으로 읽고 앞을 버린다** — 그래야 잘림 판정이 페이지와 무관하게
    질의만의 함수로 선다. 뒤 페이지에서 상한을 다시 세면 같은 질의가 페이지마다
    다른 잘림을 내 "총계"·"더 보기" 가 서로를 부정한다.

    `missing`: 루트가 없을 때 낼 안내. 사라진 **이유가 부르는 쪽마다 다르다** —
    스냅샷은 `evict` 가 지운 것이고 리포트는 아직 한 장도 없는 것이라, 문장을
    밖에서 받는다(빈 결과 + 안내이지 예외가 아니다).

    `cancel`: `threading.Event` 또는 None(이슈 #1381 ④). 서면 감시 스레드가 rg 를 죽이고
    `GrepResult.cancelled` 가 참인 반쪽 결과를 낸다 — 부르는 쪽은 그 결과를 버린다.

    `pcre`: 정규식을 PCRE2(`-P`)로 돈다 — 앞보기(`(?=…)`)가 필요한 부르는 쪽(통합검색 코드 갈래의 「낱말이 모두 든 줄」,
    이슈 #1720)만 켠다. 기본 엔진보다 느리다(같은 트리 실측 0.10초 대 0.04초) — `regex` 와 같이 준다.

    `q_max`: 질의 길이 상한. 사람이 친 말은 `Q_MAX` 이고, 부르는 쪽이 사람 말에서 지은 패턴(위 「낱말이 모두 든 줄」 의
    차례 바꿈 대안 묶음)만 더 큰 값을 준다.

    `glob_ci`: `--glob-case-insensitive` — `-g` 모두를 대소문자 없이 건다(창의 경로 칸, 이슈 #1720). `--iglob` 을 쓰지 않는
    까닭: rg 는 `--iglob` 을 `-g` 뒤에 모아 붙여(실측) 사용자 glob 이 늘 빼는 자리(`exclude`)를 뒤집는다.

    `no_ignore`: `--no-ignore` — `.gitignore`·`.ignore`·`.rgignore` 를 읽지 않는다. 브랜치 변경분 슬롯(이슈 #1722)은 무엇을
    담을지 색인기가 이미 정했고, 브랜치가 바꾼 무시 파일도 사본으로 들어가 그 아래 줄을 가리므로 켠다."""
    q = q or ""
    if not q.strip():
        return GrepResult([], False)
    if len(q) > q_max:
        return GrepResult([], False, error=f"검색어가 너무 길다({len(q)} > {q_max})")
    # `--json` 은 경로를 자기 필드(`data.path.text`)로 담는다 — 경로 안의 `:`
    # (예: `src/weird:name.txt`)가 행 번호 자리를 오염시킬 길이 애초에 없어
    # 옛 `--null` 파서가 필요 없다.
    args = [RG, "--json", "-n", CASE_FLAG.get(case, "-S"), "--no-heading", "--hidden",
            "--sort", "path", "-m", str(per_file)]
    if no_ignore:
        args.append("--no-ignore")
    if word:
        args.append("-w")
    if glob_ci:
        args.append("--glob-case-insensitive")
    # 경로 칸(`glob_ci`)은 **말** 을 `GLOBS_MAX` 개까지 받고 이름 말 하나가 glob 둘로 펴진다 — glob 수로 자르면 끝의
    # 빼기(`!test`)가 잘려 rg 만 그 폴더를 보여 이름 색인·`glob_keep` 과 갈린다(머지 전 리뷰).
    for g in (globs or [])[:2 * GLOBS_MAX if glob_ci else GLOBS_MAX]:
        g = (g or "").strip()
        if g:
            args += ["-g", g]      # 값은 별도 argv 라 `-` 로 시작해도 옵션이 안 된다
    # ⚠ 부르는 쪽의 배제는 **사용자 glob 뒤에** 둔다(위 머리말의 `exclude` 항).
    for g in exclude:
        args += ["-g", g]
    if pcre:
        args.append("-P")
    if not regex:
        args.append("-F")
    args += ["-e", q, "--"]
    args += list(files) if files else ["."]
    # `seen` 은 **버린 것까지 포함한** 매치 수다. `len(hits)` 로 세면 skip 만큼
    # 더 읽어 뒤 페이지에서 잘림 판정이 뒤로 밀린다 — 판정은 질의만의 함수여야 한다.
    def consume(p):
        hits, truncated, seen = [], False, 0
        for raw in p.stdout:
            if seen >= max_lines:
                truncated = True
                p.kill()
                break
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if ev.get("type") != "match":
                continue
            seen += 1
            if seen <= skip:
                continue      # 앞 페이지 몫 — 스팬 변환까지 통째로 건너뛴다
            d = ev["data"]
            path = (d.get("path") or {}).get("text")
            text = (d.get("lines") or {}).get("text")
            if path is None or text is None:
                continue          # 유효하지 않은 UTF-8 은 `bytes`(base64)로 온다 — 건너뛴다
            if path.startswith("./"):
                path = path[2:]
            text = text.rstrip("\n")
            # ⚠ submatches 의 start/end 는 **바이트** 오프셋이다. 파이썬 문자열
            # 인덱스로 그냥 쓰면 한글이 앞에 있는 줄에서 어긋난다 — 실측:
            #   '* GROUP 수신자 해석({@link ClusterSseEmitter…' 에서 byte 43 을
            #   문자로 자르면 'vice#ge', 변환한 33 으로 자르면 'Emitter'.
            # EdgeSquare 는 한글 주석이 많아 이 변환을 빼면 대부분이 어긋난다.
            spans = _char_spans(text.encode("utf-8"), d.get("submatches"))
            hits.append((path, d.get("line_number") or 0, text, spans))
        return hits, truncated

    done, hits, truncated, rc, err, ms = _rg_stream(args, root, missing, cancel, consume)
    if done is not None:
        return done
    if truncated:
        return GrepResult(hits, True, ms=ms)
    if rc == 2:
        first = (err.strip().splitlines() or ["?"])[0][:120]
        if "error parsing glob" in first:
            # 좁힘 칸의 glob 이 틀렸다(실측 stderr `rg: error parsing glob '[': …`).
            return GrepResult([], False, error=f"glob 오류: {first}", ms=ms)
        if regex:
            return GrepResult([], False, error=f"정규식 오류: {first}", ms=ms)
        # `-F` 모드에선 정규식 오류가 불가능하다 — rc 2 는 I/O·순회 실패다
        # (rg 14.1.1 실측: 권한 없는 파일 하나면 히트를 찍고도 2). 찍힌 히트는
        # `hits` 에 남긴다 — /search 본문 탭(`search._text_hits`)이 `error` 를 안
        # 보고 `hits` 를 읽는다. /code 조각(`codeview._hits_section`)은 `error` 면
        # alert 만 내므로 화면엔 안 보인다 — 그건 그 구조 그대로 둔다(위생 1, R23).
        return GrepResult(hits, False, error=f"rg 실패: {first}", ms=ms)
    return GrepResult(hits, False, ms=ms)     # rc 0 히트 / rc 1 없음


# ── 순위 본문 검색(이슈 #1435) ────────────────────────────────────────────────
#
# 통합검색 코드 본문은 「어느 파일이 위에 오나」 가 곧 쓸모다. `grep_dir` 의 경로 사전순은 `.github`·`docs`·
# `evidence` 를 `webapp-manager` 보다 먼저 세워, 상한 50칸이 문서·증적으로 다 찼다(설계 착수 전 실측). 그래서
# 등급을 매겨 소스를 앞에 세운다. 규칙은 저장소를 가리지 않는 경로 조각 규칙이다 — 저장소마다 표를 두면 새 저장소가
# 조용히 사전순으로 떨어진다.

_TIER_RECORD_PARTS = frozenset({"evidence", "_wpack_"})    # 측정·캡처 기록 · WebSquare 빌드 산출물(607개 추적)
_TIER_DOC_HEADS = frozenset({"docs", "docs-src"})
_TIER_TEST_PARTS = frozenset({"tests", "test", "e2e"})


def _has_pair(parts, a, b):
    return any(parts[i] == a and parts[i + 1] == b for i in range(len(parts) - 1))


def code_tier(path):
    """경로 → 등급(작을수록 앞). 위에서 처음 맞는 규칙이 이긴다(설계 D3).

    4 기록·산출물 · 3 문서 · 0 본 소스(`src/main`) · 1 시험 · 2 그 밖(빌드 스크립트·설정·관제소 코드).
    **순서가 뜻이다** — `docs/superpowers/x.md` 는 문서이기 전에 계획·증적 기록이고, `mod/src/main/x.md` 는
    본 소스 자리에 있어도 문서다. 등급 판정을 소스부터 하면 둘 다 앞으로 올라온다."""
    parts = [p for p in (path or "").split("/") if p and p != "."]
    norm = "/".join(parts)
    if _TIER_RECORD_PARTS.intersection(parts) or norm.startswith("docs/superpowers/") or norm.endswith(".min.js"):
        return 4
    if (parts and parts[0] in _TIER_DOC_HEADS) or norm.endswith(".md"):
        return 3
    if _has_pair(parts, "src", "main"):
        return 0
    if _has_pair(parts, "src", "test") or _TIER_TEST_PARTS.intersection(parts):
        return 1
    return 2


def _rank_key(path):
    return (code_tier(path), path)


def _rg_paths(root, q, *, regex=False, globs=None, case="auto", word=False, exclude=(), extra_files=(),
              missing="검색할 디렉터리가 없다", cancel=None, pcre=False, glob_ci=False, targets=None, no_ignore=False):
    """`grep_ranked` 의 단계 1 — 맞는 파일 경로를 **전부**(`GrepResult.hits` 가 경로 목록, 겹침 없음, 차례 없음).

    `--sort` 를 안 넣는다 — 정렬은 rg 를 단일 스레드로 떨궈 같은 질의가 0.29~0.68초, 빼면 0.04~0.06초다(24코어
    실측). 순서는 여기서 안 쓰고 부르는 쪽이 등급으로 세우므로 잃는 것이 없다. **줄 수 상한으로 rg 를 죽이지
    않는다** — 죽이면 어느 파일이 남는지가 실행마다 갈려 「결과는 질의만의 함수」 가 깨진다(`grep_dir` 머리말).

    `extra_files` 는 같은 rg 호출의 대상 `.` 뒤에 붙는다(추적되지만 무시 규칙에 걸린 파일 — 이름으로 주면 rg 가
    본다). rg 는 이름으로 준 파일에 `-g` 를 안 걸므로 좁힘·늘 빼는 자리는 부르는 쪽이 `glob_keep` 으로 미리 건다.
    디스크에 없는 이름은 뺀다 — rg 가 「없는 파일」 로 rc 2 를 내 멀쩡한 결과에 `rg 실패` 가 붙는다.

    `targets`: `root` 안 상대 디렉터리 목록(없으면 None). 주면 대상 `.` 을 **대체한다**(이슈 #1722 — 브랜치 변경분 슬롯들).
    빈 목록이면 rg 를 띄우지 않는다 — 대상 없는 rg 는 표준 입력을 읽는다. `no_ignore` 는 `grep_dir` 머리말."""
    if targets is not None and not targets:
        return GrepResult([], False)
    args = [RG, "-l", "--null", CASE_FLAG.get(case, "-S"), "--hidden"]
    if no_ignore:
        args.append("--no-ignore")
    if word:
        args.append("-w")
    if glob_ci:
        args.append("--glob-case-insensitive")
    # 경로 칸(`glob_ci`)은 **말** 을 `GLOBS_MAX` 개까지 받고 이름 말 하나가 glob 둘로 펴진다 — glob 수로 자르면 끝의
    # 빼기(`!test`)가 잘려 rg 만 그 폴더를 보여 이름 색인·`glob_keep` 과 갈린다(머지 전 리뷰).
    for g in (globs or [])[:2 * GLOBS_MAX if glob_ci else GLOBS_MAX]:
        g = (g or "").strip()
        if g:
            args += ["-g", g]
    # ⚠ 늘 빼는 자리는 사용자 glob **뒤** — 뒤엣것이 이긴다(`grep_dir` 머리말의 `exclude` 항).
    for g in exclude:
        args += ["-g", g]
    if pcre:
        args.append("-P")
    if not regex:
        args.append("-F")
    args += ["-e", q, "--"]
    args += list(targets) if targets is not None else ["."]
    args += [p for p in extra_files if os.path.isfile(os.path.join(root, p))]

    def consume(p):
        # 끝 조각은 버린다 — 다 받았으면 `\0` 뒤 빈 문자열이고, 취소로 죽었으면 반쯤 쓰인 경로다.
        raw = p.stdout.read().split(b"\0")[:-1]
        out = set()
        for b in raw:
            try:
                path = b.decode("utf-8")
            except UnicodeDecodeError:
                continue          # 단계 2 의 `--json` 도 UTF-8 이 아닌 경로는 건너뛴다 — 같은 규칙
            out.add(path[2:] if path.startswith("./") else path)
        return list(out), False

    done, paths, _t, rc, err, ms = _rg_stream(args, root, missing, cancel, consume)
    if done is not None:
        if done.cancelled:
            return done              # 반쪽 목록 — `partial` 이면 부르는 쪽이 그대로 단계 2 에 쓴다
        return GrepResult([], done.truncated, error=done.error, ms=done.ms)
    if rc == 2:
        first = (err.strip().splitlines() or ["?"])[0][:120]
        if "error parsing glob" in first:
            return GrepResult([], False, error=f"glob 오류: {first}", ms=ms)
        if regex:
            return GrepResult([], False, error=f"정규식 오류: {first}", ms=ms)
        return GrepResult(paths, False, error=f"rg 실패: {first}", ms=ms)    # I/O 실패 — 찍힌 경로는 쓴다
    return GrepResult(paths, False, ms=ms)


def _repo_path(path, targets):
    """`grep_ranked` 의 `targets` 결과 경로 `<대상>/<저장소 경로>` → 저장소 경로. `targets` 가 없으면 그대로."""
    return path.split("/", 1)[1] if targets and "/" in path else path


def grep_ranked(root, q, *, limit, regex=False, globs=None, case="auto", word=False, exclude=(),
                extra_files=(), missing="검색할 디렉터리가 없다", cancel=None, partial=False, pcre=False,
                q_max=Q_MAX, glob_ci=False, targets=None, scope=None, no_ignore=False):
    """통합검색 코드 본문 — 두 단계 rg(이슈 #1435 설계 D1). `GrepResult` 를 낸다(`hits` 는 `grep_dir` 과 같은
    `(path, line, text, spans)`, 파일당 1줄).

    단계 1 `_rg_paths`: 병렬 `rg -l` 로 맞는 파일을 전부 받는다. `(code_tier, path)` 로 세워 앞 `limit` 개를
    고른다. 단계 2: 고른 파일만 `grep_dir(files=…, per_file=1)` 로 줄·스팬을 받고 같은 키로 다시 세운다.
    `truncated` 는 「맞는 파일이 `limit` 보다 많다」, `ms` 는 두 단계 합이다.

    결정성: 마감·취소가 끼지 않으면 결과는 질의와 트리만의 함수다. 취소가 단계 1 을 자르면 그때의 집합은 시간에
    따라 갈린다(「일부만」 — 옛 `grep_dir` 도 같은 성질).

    `cancel`·`partial`(설계 D2): 단계 1 이 취소로 잘리면 `partial=False` 는 곧바로 `cancelled` 를 낸다. `partial=True`
    는 그 반쪽 목록으로 단계 2 를 **표식 없이** 돈다 — 표식이 이미 서 있으면 `_rg_stream` 이 곧바로 빈 결과를 내기
    때문이다. 단계 2 는 파일 `limit` 개·파일당 1줄이라 일이 묶여 있다. 결과의 `cancelled` 는 참으로 남긴다.

    `/code` 화면·리포트 검색은 `grep_dir` 그대로다(설계 D4) — `--sort path` 와 `skip` 페이징이 그 순서에 기댄다.

    여러 뿌리(이슈 #1722 D7): `targets` 는 `root` 안 상대 디렉터리들(브랜치 변경분 슬롯 — 안은 저장소 경로 그대로)이고
    대상 `.` 을 대체한다. 결과 경로는 `<대상>/<저장소 경로>` 그대로이고, 등급·`scope`·`limit` 은 첫 조각을 뗀 **저장소
    경로**로 판정한다 — `limit` 은 저장소 경로 수이고 고른 경로의 대상별 사본은 함께 단계 2 에 간다(같은 줄이 여러 슬롯에
    있다고 다른 경로가 상한 밖으로 밀리지 않게). 파일당 1줄은 대상 파일마다다. `scope`(`PathScope`)는 rg `-g` 로 넘기지
    않고 저장소 경로에 `match` 로 건다 — 뿌리가 여럿이면 뿌리에 매인 glob(`/web*`)이 접두 붙은 경로에 조용히 안 맞는다.
    빈 `targets` 는 rg 를 띄우지 않고 빈 결과. `no_ignore` 는 `grep_dir` 머리말. 셋 다 안 주면 이 판 전과 같은 argv·결과다."""
    q = q or ""
    if not q.strip():
        return GrepResult([], False)
    if len(q) > q_max:
        return GrepResult([], False, error=f"검색어가 너무 길다({len(q)} > {q_max})")
    if targets is not None and not targets:
        return GrepResult([], False)
    found = _rg_paths(root, q, regex=regex, globs=globs, case=case, word=word, exclude=exclude,
                      extra_files=extra_files, missing=missing, cancel=cancel, pcre=pcre, glob_ci=glob_ci,
                      targets=targets, no_ignore=no_ignore)
    if found.cancelled and not partial:
        return GrepResult([], False, ms=found.ms, cancelled=True)
    # 저장소 경로 → 그 경로의 대상별 사본. `targets` 가 없으면 경로마다 자기 하나라 이 판 전의 `sorted(set(…), key=_rank_key)`
    # 와 같은 차례다.
    by_repo = {}
    for p in set(found.hits):
        rp = _repo_path(p, targets)
        if scope is None or scope.match(rp):
            by_repo.setdefault(rp, []).append(p)
    order = sorted(by_repo, key=_rank_key)
    # `chosen` 은 등급 차례 그대로 단계 2 에 넘긴다 — rg 는 이름으로 준 파일을 `--sort path` 가 있어도 **준 차례대로** 훑으므로
    # (리뷰 실측), 단계 2 가 마감에 잘려도 남는 것은 등급 앞쪽이다. 여기서 사전순으로 다시 세우면 그 성질이 조용히 깨진다.
    chosen_repo = order[:max(int(limit), 0)]
    truncated = len(order) > len(chosen_repo)
    chosen = [p for rp in chosen_repo for p in sorted(by_repo[rp])]
    if not chosen:
        return GrepResult([], truncated, error=found.error, ms=found.ms, cancelled=found.cancelled)
    lines = grep_dir(root, q, regex=regex, max_lines=len(chosen), per_file=1, globs=globs, case=case, word=word,
                     files=chosen, exclude=exclude, missing=missing, q_max=q_max,
                     cancel=None if found.cancelled else cancel, pcre=pcre, glob_ci=glob_ci, no_ignore=no_ignore)
    cancelled = found.cancelled or lines.cancelled
    if cancelled and not partial:
        return GrepResult([], False, ms=found.ms + lines.ms, cancelled=True)
    hits = sorted(lines.hits, key=lambda h: (_rank_key(_repo_path(h[0], targets)), h[0], h[1]))
    return GrepResult(hits, truncated, error=found.error or lines.error, ms=found.ms + lines.ms,
                      cancelled=cancelled)


def grep(snap, q, **kw):
    """스냅샷 루트에서 도는 `grep_dir` — 스냅샷에만 있는 두 가지를 얹는다.

    ① **우리가 얹은 두 파일을 뺀다**(`.files` 마커·`.symbols` 색인). 색인을 안
    빼면 모든 내용 검색이 색인 자신을 때린다. ② 루트가 없을 때의 안내는
    "새로고침" 이다 — 스냅샷이 사라지는 유일한 길이 `evict` 라 다시 만들면 된다.

    `--hidden` 이 필요한 근거도 스냅샷 쪽이 더 구체적이다: 트리엔 `.github/`·
    `.claude-shared/`·`.agents/` 같은 추적 dot 디렉터리가 그대로 들어 있는데,
    이걸 빼면 "파일은 있다(`path_hits`)·매치는 없다(여기)" 가 동시에 뜬다(false
    negative). 둘의 **출처가 다르기 때문이다** — `path_hits` 는 `.files`(ls-tree
    목록, 숨김 여부와 무관하게 전부)를 보고 여기는 트리를 훑는다. 스냅샷은 git
    저장소가 아니라 `.gitignore` 무시 대상이 아니므로 `--no-ignore` 는 필요 없다.

    `config.CODE_SNAPSHOT_EXCLUDE_DIRS`(예: `agent-win`·claude-home 의
    `.local/evolving-ui-backups`)로 뺀 디렉터리는 이 배제와 다른 층이다 —
    **`.files` 목록엔 그대로 남아**(`path_hits` 가 찾고 뷰어가 `git show` 로
    연다) grep 대상에서만 빠진다. 스냅샷 자체에 안 풀렸기 때문이다(rg 가 훑을
    파일이 애초에 없다) — binary 확장자 제외와 같은 비대칭이다."""
    return grep_dir(snap.root, q,
                    exclude=("!/.files", "!/" + symbols.SYMBOLS_NAME),
                    missing="스냅샷이 사라졌다 — 새로고침하면 다시 만든다", **kw)


def count(snap, q, *, regex=False, globs=(), case="auto", word=False,
          files=None, per_file=HITS_PER_FILE, glob_ci=False):
    """`rg --count` 로 `(매칭 줄 수, 파일 수)`. 실패하면 None — 총계는 곁다리라
    없다고 검색이 실패하면 안 된다(fail-soft). **잘렸을 때만 부른다** — 안
    잘렸으면 화면이 이미 정확한 수를 쥐고 있어 rg 를 한 번 더 돌릴 이유가 없다.

    **`-m per_file` 을 같이 준다.** 표시 줄 수가 파일당 상한(`per_file`)을 받는데
    총계만 상한 없이 세면 "N줄 중 300줄" 의 두 수가 서로 다른 것을 센다.
    실측(2026-09-07, edge 스냅샷 d6533ba): `public` 은 상한 3 이면 6,657줄,
    상한을 빼면 16,083줄 — 같은 질의·같은 3,347파일인데 총계가 2.4배로 벌어진다
    (`SseEmitter` 는 560줄 대 26,258줄로 47배). 상한을 빼는 순간 화면의 분모가
    분자와 다른 단위가 된다.

    argv 규율은 `grep` 과 같다 — 사용자 glob 이 먼저, 우리 배제(`!/.files`·
    `!/.symbols`)가 **맨 뒤**(rg 는 뒤 glob 이 이긴다), 질의는 `-e … --` 로 닫아
    선행 `-` 가 옵션이 될 길을 막는다. `--json`·`--sort path` 는 안 쓴다 — 여기선
    합계만 필요하고, 정렬은 rg 를 단일 스레드로 떨어뜨린다.

    rc 1(매치 없음)은 **성공이다** — `(0, 0)` 을 낸다. None 은 "안 셌다" 라
    화면이 다르게 접으므로 둘을 섞으면 안 된다. 빈 질의·너무 긴 질의·사라진
    스냅샷은 rg 를 아예 안 돌리고 None 이다.

    실측 성능(같은 스냅샷, 따뜻한 캐시): 두 질의 다 20ms — 150ms 디바운스 안이다."""
    q = q or ""
    if not q.strip() or len(q) > Q_MAX or not os.path.isdir(snap.root):
        return None
    args = [RG, "--count", CASE_FLAG.get(case, "-S"), "--hidden", "-m", str(per_file)]
    if word:
        args.append("-w")
    if glob_ci:
        args.append("--glob-case-insensitive")   # 경로 칸 — `grep_dir` 의 `glob_ci` 와 같은 뜻·같은 상한(이슈 #1721)
    for g in (globs or [])[:2 * GLOBS_MAX if glob_ci else GLOBS_MAX]:
        g = (g or "").strip()
        if g:
            args += ["-g", g]
    # ⚠ `grep` 과 같은 이유로 우리 배제는 **사용자 glob 뒤에** 둔다 — 앞에 두면
    # 사용자가 친 `*` 한 글자가 배제를 뒤집어 색인 자신이 총계에 섞인다.
    args += ["-g", "!/.files", "-g", "!/" + symbols.SYMBOLS_NAME]
    if not regex:
        args.append("-F")
    args += ["-e", q, "--"]
    args += list(files) if files else ["."]
    try:
        p = subprocess.run(args, cwd=snap.root, capture_output=True,
                           timeout=gitlog.GIT_TIMEOUT_SEC)
    except (OSError, subprocess.SubprocessError):
        # rg 부재(FileNotFoundError)·타임아웃(TimeoutExpired)이 주 갈래인데,
        # 둘의 상위형으로 받는다 — 이 함수는 **어떤 이유로도 안 던진다** 가
        # 계약이라(총계 하나 때문에 검색 화면이 죽으면 안 된다) 권한 오류 같은
        # 이웃 예외까지 같은 자리에서 접는다.
        return None
    if p.returncode not in (0, 1):     # 1 = 매치 없음(성공이다)
        return None
    lines = nfiles = 0
    for row in p.stdout.decode("utf-8", "replace").splitlines():
        # `--count` 는 `<경로>:<수>` 다. 경로에 `:` 가 있어도(`src/weird:name.txt`)
        # **마지막** `:` 뒤가 수라 `rpartition` 이면 안 흔들린다.
        _, _, n = row.rpartition(":")
        if n.isdigit():
            lines += int(n)
            nfiles += 1
    return (lines, nfiles)


def path_hits(snap, q, limit=PATH_HITS_MAX):
    q = (q or "").strip().lower()
    if not q:
        return []
    out = []
    for p in snap.files:
        if q in p.lower():
            out.append(p)
            if len(out) >= limit:
                break
    return out


def read_lines(snap, path, lo, hi):
    """스냅샷 안 `path` 의 1-기반 `lo..hi`(양끝 포함) 줄. 없으면 None.

    **줄 단위로 흘려 읽는다** — 뷰어의 2MB 상한(`codeview.CODE_VIEW_MAX_BYTES`)에
    걸리는 파일도 펼치기는 돼야 한다. 맥락은 누른 히트 하나에만 필요하므로 파일
    전체를 메모리에 올릴 이유가 없다.

    **루트 밖은 스스로도 막는다.** 라우트에서는 `codeview.check_file` 이 1차
    관문이지만, 그 검증을 안 거치는 호출자가 나중에 생기면 그대로 doc root 밖이
    열린다 — realpath 가 `snap.root` 아래일 때만 읽는다(심링크도 같이 걸린다)."""
    if not path:
        return None
    try:
        root = os.path.realpath(snap.root)
        full = os.path.join(snap.root, path)
        if not os.path.realpath(full).startswith(root + os.sep):
            return None
        if not os.path.isfile(full):
            return None
    except (OSError, ValueError):
        # NUL 이 든 경로는 realpath 가 ValueError 를 던진다 — 예외를 위로 흘리면
        # 라우트의 포괄 except 가 조각 대신 페이지를 접는다.
        return None
    lo, hi = max(1, int(lo)), int(hi)
    if hi < lo:
        return None
    out = []
    try:
        with open(full, "r", encoding="utf-8", errors="replace") as f:
            for i, row in enumerate(f, 1):
                if i > hi:
                    break
                if i >= lo:
                    out.append(row.rstrip("\n"))
    except OSError:
        return None
    return out


def _lead_start(body, at, lead):
    """`at` 앞에 `lead` **칸**만 남기는 시작 위치. 한글·전각은 2칸을 먹는다.

    글자 수로 세면 한글 앞선 줄에서 스니펫 머리가 폰 폭(390 기준 `.hit` 344px,
    12px ui-monospace)을 넘어 매치가 화면 밖에서 시작한다 — 2026-09-05 라이브
    실측 markLeft 386·401px(spec §6-5 FAIL). 칸으로 세면 ASCII 는 예전 그대로
    40글자, 한글은 20글자가 남아 둘 다 같은 자리에서 시작한다."""
    cols, i = 0, at
    while i > 0:
        cols += 2 if unicodedata.east_asian_width(body[i - 1]) in ("W", "F") else 1
        if cols > lead:
            break
        i -= 1
    return i


def snippet(text, spans, *, lead=SNIP_LEAD, width=SNIP_WIDTH):
    """매치 중심 스니펫 — `(잘린 문자열, 그 문자열 기준으로 옮긴 spans)`.

    `text` 는 `grep` 이 준 그대로(`rstrip("\\n")` 만 한 원문)이고 `spans` 도 그
    기준이다. 여기서 앞뒤 공백을 지우는데(들여쓰기가 폰 폭을 먹는다) **앞을 지운
    만큼 spans 를 옮긴다** — 소비자가 `t.strip()` 을 먼저 하면 그 길이만큼 마크가
    어긋난다(R19, 실측: 한글 주석 앞 공백 8칸). 첫 매치가 `lead` **칸** 보다 뒤면 그
    앞을 잘라 `…` 을 붙이고, `width` 를 넘는 꼬리도 잘라 `…` 을 붙인다. 창 밖
    매치는 버리고 걸친 매치는 창에 맞춰 자른다."""
    shift = len(text) - len(text.lstrip())
    body = text.strip()
    sp = []
    for s, e in spans or ():
        s, e = max(s - shift, 0), min(e - shift, len(body))
        if e > s:
            sp.append((s, e))
    start = _lead_start(body, sp[0][0], lead) if sp else 0
    end = start + width
    head = "…" if start else ""
    tail = "…" if end < len(body) else ""
    off = len(head) - start
    out = []
    for s, e in sp:
        s2, e2 = max(s, start), min(e, end)
        if e2 > s2:
            out.append((s2 + off, e2 + off))
    return head + body[start:end] + tail, tuple(out)


def mark(text, q, regex, spans=None):
    """escape 된 HTML 에 일치 자리를 <mark> 로.

    `spans` 가 오면(rg `--json` 의 submatches 를 `grep` 이 문자 오프셋으로 바꿔
    담은 것) 그 자리만 감싼다. 검색어는 보지도 않으므로 **정규식 모드에서도
    파이썬 `re` 가 사용자 패턴을 다시 돌리지 않는다.** 그 위험이 이 함수가
    정규식 모드 마크를 오래 거부해 온 이유였다: 파이썬 `re` 는 backtracking
    엔진이라 스텝 예산이 없어 `(a+)+$` 류 패턴이 `'a'*40+'b'` 같은 입력을
    만나면 지수 시간으로 멈추지 않는다 — 가드를 걸어도(타임아웃·길이 제한)
    이미 그 핸들러 스레드 하나는 막힌 뒤다. rg(Rust regex, 선형 엔진)가 이미
    찾아 준 자리를 쓰면 그 문제가 애초에 없다.

    `spans` 가 없으면 옛 갈래다 — 고정 문자열은 `re.escape` 로 패턴을 만들어
    백트래킹 폭발 여지 없이 찾고, 정규식 모드는 escape 만 한다(경로 일치 행처럼
    spans 가 없는 호출자용). 겹치거나 비었거나 창 밖인 구간은 버린다 — 잘못된
    구간이 HTML 을 깨면 안 된다."""
    if spans is not None:
        out, last = [], 0
        for s, e in spans:
            if s < last or e <= s or e > len(text):
                continue
            out.append(html.escape(text[last:s]))
            out.append("<mark>" + html.escape(text[s:e]) + "</mark>")
            last = e
        out.append(html.escape(text[last:]))
        return "".join(out)
    if regex:
        return html.escape(text)
    flags = re.IGNORECASE if _case_insensitive(q) else 0
    try:
        pat = re.compile(re.escape(q), flags)
    except re.error:
        return html.escape(text)
    out, last = [], 0
    for m in pat.finditer(text):
        if m.end() == m.start():
            continue
        out.append(html.escape(text[last:m.start()]))
        out.append("<mark>" + html.escape(m.group(0)) + "</mark>")
        last = m.end()
    out.append(html.escape(text[last:]))
    return "".join(out)
