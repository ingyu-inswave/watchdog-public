"""작업대 쓰기 잠금(설계 4.3) — 저장소마다 쓰기 하나, 진행 중 표지가 있으면 거부.

순서: 프로세스 안 잠금(저장소 실제 경로, 기다리지 않음) → 등록 저장소(또는 그와 공통 폴더를 나누는 작업 폴더)면
머지 워커 락 → busy 검사.
어느 갈래로 나가든 잡은 것을 역순으로 푼다. `merge_worker`·`sessguard`·`sessionlist` 는
함수 안에서 import 한다(시험이 임시 저장소만으로 도는 것을 지키려는 것이다).

작업자 PC 에서는 쓰기(부탁의 자식)와 미리보기(창구)가 다른 프로세스다(이슈 #20676). 그 둘은 `shared` 를 켜고 `run/bench/` 의 파일 잠금을 함께
쥐고 본다 — 관제소가 답을 잃은 쓰기가 아직 도는지도 이것으로 안다. 부탁의 자식은 배포마다 갈리고 git 은 그보다 오래 돌 수 있어, 쥔 잠금(머지 워커의
것까지)을 그 git 이 끝날 때까지 남긴다(`remoteview.tied`). 관제소에서는 꺼져 있다.
"""
import contextlib
import fcntl
import hashlib
import os
import threading

import gbgit
import wdhome
from gbgit import GitError

MERGE_QUEUE_BUSY = "머지 큐가 이 저장소를 쓰는 중 — 잠시 뒤 다시"
WRITE_BUSY = "이 저장소에서 다른 쓰기 작업이 진행 중"

_locks: dict[tuple, threading.Lock] = {}      # (PC, 실제 경로) → 잠금
_table = threading.Lock()                    # `_locks` 표를 지키는 잠금
shared = False                               # 이 프로세스의 쓰기를 다른 프로세스도 보나(`gbfar` 의 작업자 쪽이 켠다)


def _lock_of(repo) -> threading.Lock:
    """키가 달라도 같은 PC 의 같은 실제 폴더면 한 잠금이다."""
    key = repo.pc, os.path.realpath(str(repo.path))
    with _table:
        return _locks.setdefault(key, threading.Lock())


def _flock(repo, how):
    """`run/bench/` 의 이 저장소 파일을 잡는다 → 열린 파일, 못 잡으면 None."""
    folder = wdhome.path("run", "bench")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    f = open(os.path.join(folder, hashlib.sha256(os.path.realpath(str(repo.path)).encode()).hexdigest()[:32] + ".lock"), "a")
    try:
        fcntl.flock(f, how | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


@contextlib.contextmanager
def writing(repo, registered=None):
    """쓰기 하나의 잠금 묶음. 못 잡으면 `GitError(409)`, busy 면 `GitError(409, "쓰기 거부: …")`.

    `registered` 는 작업 폴더가 등록 저장소와 git 공통 폴더를 나눌 때(그 저장소의 linked worktree) 그 등록 저장소다 —
    브랜치 ref 를 함께 쓰므로 `r:` 키로 쓸 때와 똑같이 그 머지 워커 락을 잡는다. 작업대의 다른 쓰기가 그 등록 저장소를
    쥐었으면 머지 큐 탓이 아니라 작업대 자신의 사유(`WRITE_BUSY`)로 거절한다. 판정은 HTTP 층(`gbpage._twin`)이 한다."""
    mq = repo if repo.kind == "r" else registered
    lk = _lock_of(repo)
    if not lk.acquire(blocking=False):
        raise GitError(409, WRITE_BUSY)
    held = seen = None
    try:
        if shared:
            seen = _flock(repo, fcntl.LOCK_EX)
            if seen is None:
                raise GitError(409, WRITE_BUSY)
        if mq is not repo and mq is not None and own_write_busy(mq):
            raise GitError(409, WRITE_BUSY)          # 작업대의 다른 쓰기가 공통 폴더를 나누는 등록 저장소를 쥐었다
        if mq is not None:
            import merge_worker
            try:
                held = merge_worker.acquire_lock(mq.key[2:])
            except ValueError:
                held = None
            if held is None:
                raise GitError(409, MERGE_QUEUE_BUSY)
        reason = gbgit.busy_reason(repo.path)
        if reason:
            raise GitError(409, f"쓰기 거부: {reason}")
        if seen is not None:
            import remoteview
            fds = [f.fileno() for f in (seen, *(held._files if held is not None else ()))]
            gbgit.hold(lambda argv, sec: remoteview.tied(argv, fds, sec))
        yield
    finally:
        if seen is not None:
            gbgit.hold(None)
        if held is not None:
            held.close()
        if seen is not None:
            seen.close()
        lk.release()


def own_write_busy(repo) -> bool:
    """이 작업대의 다른 쓰기가 지금 이 저장소(실제 경로)를 쥐었나 — 잡지 않고 들여다보기만 한다.

    등록 저장소면 그 쓰기가 머지 워커 락도 쥐고 있어 `merge_queue_busy` 가 True 로 나온다. 미리보기는 이것을 먼저 봐
    「머지 큐가 쓰는 중」으로 잘못 말하지 않는다."""
    if _lock_of(repo).locked():
        return True
    if not shared:
        return False
    f = _flock(repo, fcntl.LOCK_SH)
    if f is None:
        return True
    f.close()
    return False


def merge_queue_busy(repo) -> bool | None:
    """등록 저장소를 지금 머지 큐가 쥐었나(미리보기의 「머지 큐 지금」 줄) — 머지 워커 락을 잡아 보고 곧 놓는다.

    못 잡으면 True, 잡히면 False. 작업 폴더와 키 꼴 밖(ValueError)은 None(모름). 요청 번호는 싣지 않는다 —
    작업대는 tracker DB 를 열지 않는다."""
    if repo.kind != "r":
        return None
    import merge_worker
    try:
        held = merge_worker.acquire_lock(repo.key[2:])
    except ValueError:
        return None
    if held is None:
        return True
    held.close()
    return False


def session_count(path: str) -> int | None:
    """저장소 폴더(또는 그 아래 워크트리)에서 도는 산 세션 수. 예비 세션과 다른 PC 의 세션(그 폴더는 이 PC 의 것이 아니다)은 뺀다. 읽기 실패는 None(모름)."""
    import sessguard
    import sessionlist
    try:
        rows = [r for r in sessguard.registry_rows() if not r.get("pc") and not sessionlist._is_spare(r)]
        root = os.path.realpath(str(path))
    except (sessguard.RegistryError, OSError):
        return None
    n = 0
    for r in rows:
        cwd = r.get("cwd") or ""
        if not cwd:
            continue
        c = os.path.realpath(cwd)
        if c == root or c.startswith(root.rstrip(os.sep) + os.sep):
            n += 1
    return n
