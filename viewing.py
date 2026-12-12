"""이슈 대화 면을 지금 보고 있나(이슈 #20173) — 보는 중이면 새 결정의 폰 알림을 미룬다.

대화 면(`/issues/<id>/talk`)을 보는 동안 새 `[결정 필요]` 가 오면 결정 카드가 그 화면에 바로 열린다. 그때 폰까지
울리면 사람은 같은 일을 두 번 받는다. 그래서 화면이 15초마다 「보는 중」 신호(`POST /issues/<id>/talk/seen`)를
보내고, 첫 결정 알림(`batch.push_new_decision`)과 묶음 깨우기(`batch.wake_quiet_decisions`)가 이 모듈에 묻는다.

- `mark(iid)` 는 콘솔 메모리에 시각을 적고, 이슈마다 `PERSIST_GAP` 초에 한 번 파일에도 적는다. 배치는 따로 도는
  일회 프로세스라 콘솔 메모리를 못 본다 — 파일(`tracker.DB_PATH` 옆 `viewing.json`)이 둘을 잇는다. DB 는 안 쓴다.
- `seen(iid)` 는 메모리와 파일 가운데 늦은 시각이 `FRESH_SEC` 안이면 참이다.
- `defer(did, iid, fire)` 는 결정마다 하나의 타이머로 `RECHECK_SEC` 뒤 다시 잰다. 결정이 닫혔거나 이미 알렸으면 멈추고,
  아직 보고 있으면 다시 걸고, 떠났으면 `fire()` 로 미룬 알림을 보낸다. 콘솔이 다시 떠 타이머를 잃으면 배치 깨우기가
  다음 tick 에 같은 결정을 민다(그물).

상수는 부를 때 읽는다 — 시험과 재현 스크립트가 모듈 값을 바꾼다. 실패는 던지지 않고 stderr 한 줄이다 — 알림의
부가 기능이 화면이나 알림 길을 막으면 안 된다."""
import json
import os
import sys
import threading
import time

import tracker

FRESH_SEC = 30        # 이 안에 신호가 왔으면 보는 중이다 — 화면은 15초마다 보낸다
RECHECK_SEC = 60      # 미룬 알림을 다시 재는 간격
PERSIST_GAP = 10      # 이슈마다 파일에 적는 최소 간격(초) — 신호마다 디스크를 쓰지 않는다
KEEP_SEC = 3600       # 파일에 남기는 기간 — 이보다 묵은 항목은 쓸 때 걷는다
FILE_NAME = "viewing.json"

_lock = threading.Lock()        # 메모리 표와 타이머 표
_file_lock = threading.Lock()   # 파일 읽고-합치고-쓰기(콘솔 요청 스레드끼리)
_mem = {}                       # 이슈 번호 → 마지막 신호 시각(epoch 초)
_saved = {}                     # 이슈 번호 → 마지막으로 파일에 적은 시각
_timers = {}                    # 결정 번호 → 걸린 타이머
timer_factory = threading.Timer  # (초, 함수) → .daemon·.start() 가 있는 것. 시험이 갈아 끼운다


def path():
    """공유 파일 자리 — 부를 때 `tracker.DB_PATH` 를 읽는다(시험 conftest 가 DB 를 임시로 돌린다)."""
    return os.path.join(os.path.dirname(tracker.DB_PATH), FILE_NAME)


def _warn(what, e):
    print(f"[viewing] {what}: {type(e).__name__}: {e}", file=sys.stderr)


def _read():
    """파일 → {이슈 번호 글: 시각}. 없으면 빈 표, 깨졌으면 빈 표와 stderr 한 줄."""
    try:
        with open(path(), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        _warn("파일을 못 읽었다", e)
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for k, v in data.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[str(k)] = float(v)
    return out


def _persist(iid, at):
    with _file_lock:
        data = _read()
        data[str(iid)] = max(data.get(str(iid), 0.0), at)
        data = {k: v for k, v in data.items() if at - v <= KEEP_SEC}
        p = path()
        tmp = f"{p}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, p)


def mark(iid, now=None):
    """이슈 `iid` 의 대화 면을 지금 보고 있다. 던지지 않는다."""
    try:
        at = time.time() if now is None else float(now)
        iid = int(iid)
        with _lock:
            _mem[iid] = max(_mem.get(iid, 0.0), at)
            if at - _saved.get(iid, float("-inf")) < PERSIST_GAP:
                return
            _saved[iid] = at
        _persist(iid, at)
    except Exception as e:  # noqa: BLE001 — 보는 중 신호는 부가 기능이다
        _warn("보는 중 표시를 못 적었다", e)


def seen(iid, now=None):
    """이슈 `iid` 의 대화 면을 `FRESH_SEC` 안에 누가 보고 있었나. 못 재면 거짓(알림이 나가는 쪽)."""
    try:
        at = time.time() if now is None else float(now)
        iid = int(iid)
        with _lock:
            last = _mem.get(iid, 0.0)
        last = max(last, _read().get(str(iid), 0.0))
        return last > 0 and at - last <= FRESH_SEC
    except Exception as e:  # noqa: BLE001
        _warn("보는 중인지 못 쟀다", e)
        return False


def _waiting(did):
    """아직 알릴 결정인가 — 열려 있고, 알린 적 없고, 밀어 두지 않았고, 이슈가 살아 있고(닫히거나 지워지지 않았다) 내 담당이다.
    `batch.wake_quiet_decisions` 가 거르는 조건과 같다(그 함수의 `_decision_issue_live`·`tracker.is_mine`). 화면 폼으로 닫은 이슈는
    결정이 열린 채 남는다 — 그 조건을 빼면 보는 중에 미룬 알림이 닫힌 이슈 이름으로 떠난 뒤에 나간다(#20173 리뷰)."""
    conn = tracker.connect()
    try:
        row = tracker.get_decision(conn, did)
        if row is None or row["state"] != "open" or row["notified_at"] or row["deferred_at"]:
            return False
        issue = tracker.get(conn, row["issue_id"])
        return issue is not None and issue["state"] != "done" and tracker.is_mine(conn, row["issue_id"])
    finally:
        conn.close()


def defer(did, iid, fire):
    """결정 `did` 의 알림을 `RECHECK_SEC` 뒤로 미룬다. 결정마다 타이머는 하나다 — 이미 걸려 있으면 거짓."""
    did = int(did)
    with _lock:
        if did in _timers:
            return False
        t = timer_factory(RECHECK_SEC, lambda: _check(did, iid, fire))
        t.daemon = True
        _timers[did] = t
    try:
        t.start()
    except Exception as e:  # noqa: BLE001 — 못 걸면 배치 깨우기가 그물이다
        with _lock:
            _timers.pop(did, None)
        _warn(f"결정 {did} 미룸 타이머를 못 걸었다", e)
        return False
    return True


def _check(did, iid, fire):
    """타이머가 울렸다 — 멈추거나, 다시 걸거나, 미룬 알림을 보낸다."""
    with _lock:
        _timers.pop(did, None)
    try:
        if not _waiting(did):
            return
        if seen(iid):
            defer(did, iid, fire)
            return
        fire()
    except Exception as e:  # noqa: BLE001 — 타이머 스레드에서 던지면 흔적 없이 사라진다
        _warn(f"결정 {did} 미룬 알림", e)


def pending():
    """걸려 있는 미룸 타이머의 결정 번호(시험·진단용)."""
    with _lock:
        return sorted(_timers)


def reset():
    """메모리 표와 타이머를 비운다(시험용 — 다른 프로세스 흉내). 파일은 그대로다."""
    with _lock:
        for t in _timers.values():
            cancel = getattr(t, "cancel", None)
            if cancel:
                cancel()
        _timers.clear()
        _mem.clear()
        _saved.clear()
