"""한 번 도는 정리 세션(`claude -p`)을 멈춘다(이슈 #20897 판 2).

`claude stop` 은 백그라운드 세션만 안다 — 이 세션은 작업 기록에 없어 「No job matching」 이 난다. 그래서 프로세스에 신호를 보낸다.
이름(`--name`)은 초 단위라 같은 초에 뜬 다른 메모와 겹칠 수 있다. 그 세션인지는 지시문에 적힌 원문 파일의 자리로 가린다."""
import contextlib
import os
import select
import signal
import sys

import dispatch
import driver

TERM_S, KILL_S = 5, 2           # SIGTERM 뒤와 SIGKILL 뒤에 끝나기를 기다리는 초


def _reads(pid, path):
    """그 프로세스가 `path` 를 읽으라는 지시문(`-p`)으로 뜬 세션인가."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            args = f.read().split(b"\0")
    except OSError:
        return False
    return b"--name" in args and any(a == b"-p" and os.fsencode(path) in b for a, b in zip(args, args[1:]))


def _end(pid, path):
    """끝냈으면 True. pid 는 다시 쓰이니 pidfd 를 먼저 잡고 그 세션인지 다시 본 뒤 그리로 보낸다."""
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    try:
        if not _reads(pid, path):
            return True
        gone = select.poll()                # 콘솔의 파일 번호는 `select` 의 한도(1024)를 넘을 수 있다
        gone.register(fd, select.POLLIN)
        for sig, sec in ((signal.SIGTERM, TERM_S), (signal.SIGKILL, KILL_S)):
            signal.pidfd_send_signal(fd, sig)
            if gone.poll(sec * 1000):
                return True
        return False
    except ProcessLookupError:
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def _elsewhere(label):
    """Claude 가 아닌 구동기의 산 세션 가운데 그 이름의 것을 멈춘다. 답은 `stop` 과 같다."""
    try:
        mine = [r["bg"] for d in driver.others() for r in d.live() if label and r.get("name") == label]
        return all([dispatch.stop_session(bg)[0] for bg in mine]) if mine else None
    except Exception as e:  # noqa: BLE001 — 못 물었으면 도는지 모른다
        print(f"[meetings] 정리 세션을 못 멈췄다 — {type(e).__name__}", file=sys.stderr)
        return False


def stop(path, label):
    """원문 `path` 를 읽는 세션을 멈춘다 → 멈췄으면 True, 못 멈췄으면 False, 그런 세션이 안 보이면 None. `label` 은 발사 기록의 이름이고 다른
    구동기의 세션을 찾는 데만 쓴다(다른 메모와 겹치면 빈 글로 부른다)."""
    pids = []
    with contextlib.suppress(OSError):
        pids = [int(d) for d in os.listdir("/proc") if d.isdigit() and _reads(d, path)]
    if pids:
        return all([_end(pid, path) for pid in pids])
    return _elsewhere(label)
