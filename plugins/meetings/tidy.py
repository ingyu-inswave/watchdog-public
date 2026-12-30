"""고른 생각의 정리(이슈 #20744) — 고른 바로 녹음을 메모 하나로 모으고 정리 세션을 하나 띄운다. 세션은 사람이 「정리」를 누를
때만 뜬다. 메모의 발사와 화면은 `memos`, 녹음은 `thoughts` 가 든다.

사람이 화면에서 본 계정(`reader`)이 글을 읽어야 한다 — 누른 때의 값을 되받아 띄우기 바로 앞에서 다시 견준다. 녹음 글은 로그와
예외 글에 싣지 않는다."""
import contextlib
import os
import shutil
import sqlite3
import subprocess
import threading
import time

import acctroom
import defaults
import driver
import meetings
import memos
import recdoor
import thoughts
import tracker

PICK_MAX, CHARS_MAX = 50, 100_000
ONCE_MAX = 64
_LOCK = threading.Lock()        # 누름을 줄 세운다. 발사까지 쥔다 — 겹친 둘째 누름은 첫째의 메모를 기다렸다 받는다
_made = {}                      # 누름의 표(`once`) → 메모. 오래된 것부터


class NoTidy(Exception):
    """띄우지 않았다. `word` 는 none·many·long·gone·who·launch, `message` 는 화면의 말, `extra` 는 화면이 더 쓸 것."""

    def __init__(self, word, message, extra=None):
        super().__init__(message)
        self.word, self.message, self.extra = word, message, extra or {}


# ── 누가 읽나 ───────────────────────────────────────────────────────────────


def _reader(kind, name="", used=None, tight=False):
    return {"kind": kind, "name": name, "used": used, "tight": tight, "key": f"{kind}:{name}"}


def _floor():
    try:
        conn = tracker.connect()
        try:
            return defaults.get(conn, "launch.acct_floor") or 0
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return 0


def reader():
    """지금 정리하면 글을 읽을 계정이나 모델. `kind` 는 acct·model·none(모른다), `used` 는 이번 주 쓴 %(모르면 None), `tight` 는
    계정 여유 기준에 닿았나, `key` 는 화면이 `start` 에 되돌려 주는 글이다."""
    try:
        opts = meetings._launch_opts("memo")
        name = driver.pick(model=opts["model"] or "-")
        if name != driver.CLAUDE:
            return _reader("model", driver.fit(name, opts["model"], opts["effort"])[0] or driver.LABELS[name])
    except (driver.DriverError, driver.Refused):
        return _reader("none")          # 띄우면 `dispatch.run_claude` 가 그 까닭으로 거절한다
    now = acctroom.active()
    if now is not None:
        used, floor = now["weekly"], _floor()
        return _reader("acct", now["name"], used, bool(floor) and used is not None and used >= floor)
    # 스냅숏이 없거나 낡았으면 전환 기록의 마지막 계정이다. 성한 스냅숏에 활성 표시만 없으면 기록이 지금을 말한다고 볼 수 없다.
    log = acctroom.switches() if acctroom.rows() is None else []
    return _reader("acct", log[-1][1]) if log else _reader("none")


# ── 띄우기 ──────────────────────────────────────────────────────────────────


def _gone(ids):
    return NoTidy("gone", f"고른 녹음 가운데 {len(ids)}건이 지워지고 없다", {"ids": ids})


def _read(ids):
    """고른 녹음의 (메타, 글) — 녹음한 시각의 오래된 것부터."""
    got, gone = [], []
    for rid in ids:
        meta, text = thoughts.load_meta(rid), thoughts.read_text(rid)
        if meta is None or text is None:        # 지우는 중이면 메타가 마지막까지 남는다
            gone.append(rid)
        else:
            got.append((meta, text))
    if gone:
        raise _gone(gone)
    return sorted(got, key=lambda g: (g[0]["at"], g[0]["id"]))


def _raw(picked):
    parts = []
    for meta, text in picked:
        long = "" if meta["secs"] is None else f" ({meta['secs']}초)"
        parts.append(f"## {time.strftime('%Y-%m-%d %H:%M', time.localtime(meta['at']))}{long}\n\n{text.strip()}")
    return "\n\n".join(parts) + "\n"


def _undo(mid, ids):
    for rid in ids:
        with contextlib.suppress(OSError):
            thoughts.drop_memo(rid, mid)
    shutil.rmtree(os.path.join(memos.MEMOS_DIR, mid), ignore_errors=True)


def _launch(mid):
    """메모의 정리 세션을 띄운다. 안 떴으면 `NoTidy`. 시한을 넘긴 것은 떴을 수 있어 띄운 것으로 친다 — 되돌리면 도는 세션이 쓸
    자리가 없어진다."""
    try:
        res = memos.launch(mid)
    except subprocess.TimeoutExpired:
        return
    except Exception as e:  # noqa: BLE001 — 까닭은 화면이 말한다
        raise NoTidy("launch", f"정리 세션을 띄우지 못했다 — {e or type(e).__name__}") from e
    if res is None or res[1] != 0:
        why = (res[2] if res else "").strip() or "까닭을 모른다"
        raise NoTidy("launch", f"정리 세션을 띄우지 못했다 — {why}")


def start(ids, who, once):
    """고른 녹음을 메모 하나로 만들고 정리 세션을 띄워 메모의 id 를 준다. 못 띄우면 `NoTidy` 이고 남는 것이 없다. `who` 는 화면이
    보인 `reader()["key"]`, `once` 는 화면이 고를 때마다 새로 짓는 글이다 — 같은 글이면 앞의 메모를 준다."""
    with _LOCK:
        ids = list(dict.fromkeys(ids))
        mid = _made.get(once) or _made_before(ids, once) if once else None
        if mid:
            return mid
        mid = _start(ids, who, once)
        if once:
            _made[once] = mid
            while len(_made) > ONCE_MAX:
                del _made[next(iter(_made))]
        return mid


def _made_before(ids, once):
    """콘솔이 다시 뜨기 전에 같은 누름이 만든 메모, 없으면 None. 답을 못 받은 화면은 같은 `once` 로 다시 누른다 — 기억(`_made`)만
    보면 메모와 세션이 둘이 된다. 고른 녹음이 가리키는 메모만 본다."""
    for rid in ids:
        for m in (thoughts.load_meta(rid) or {}).get("memos", []):
            if (memos.load_meta(m["mid"]) or {}).get("once") == once:
                return m["mid"]
    return None


def _start(ids, who, once):
    if not ids:
        raise NoTidy("none", "고른 녹음이 없다")
    if len(ids) > PICK_MAX:
        raise NoTidy("many", f"한 번에 {PICK_MAX}건까지 정리한다 — 지금 {len(ids)}건이다")
    picked = _read(ids)
    chars = sum(len(text) for _meta, text in picked)
    if chars > CHARS_MAX:
        raise NoTidy("long", f"한 번에 {CHARS_MAX:,}자까지 정리한다 — 지금 {chars:,}자다")
    ids = [meta["id"] for meta, _text in picked]
    text, now = _raw(picked), int(time.time())
    seen = reader()
    if who != seen["key"]:
        raise NoTidy("who", "글을 읽을 계정이나 모델이 바뀌었다 — 확인하고 다시 누른다", {"reader": seen})
    try:
        mid = memos.create_memo(text, f"아이디어 {len(ids)}건", "quick",
                                extra={"thoughts": ids, "source_key": "", "who": seen["name"], "who_kind": seen["kind"], "at": now,
                                       "once": once})
    except OSError as e:
        raise NoTidy("launch", f"메모를 만들지 못했다 — {e.strerror or type(e).__name__}") from e
    try:
        lost = [rid for rid in ids if not thoughts.add_memo(rid, mid, seen["name"], now)]
        if lost:
            raise _gone(lost)
        _launch(mid)
    except BaseException:
        _undo(mid, ids)
        raise
    return mid


# ── 메모의 지금 ─────────────────────────────────────────────────────────────


def _lost(mid, meta, live):
    """정리 세션이 끝났거나 뜨지 못했나. 이름이 없거나(띄우다 콘솔이 죽었거나 발사가 시한을 넘겼다) 생사를 못 재면
    `recdoor.RUN_LOST_S` 가 지났는지로 가른다 — 안 그러면 영영 「정리 중」이다. 발사한 때부터 세고, 발사 기록이 없으면 메타를
    마지막에 쓴 때부터다. 메모의 `at` 으로 세면 오래된 메모를 다시 띄우자마자 졌다고 읽는다."""
    if meetings.run_failed(meta, live):
        return True
    run = meta.get("run") if isinstance(meta.get("run"), dict) else {}
    if run.get("label") and live is not None:
        return False
    try:
        since = run.get("at") or os.path.getmtime(memos._meta_path(mid))
    except OSError:                 # 그새 지웠다
        return False
    return time.time() - since >= recdoor.RUN_LOST_S


def memo_state(mid, live=None):
    """메모의 지금 `{"mid", "state", "title", "who", "kind", "at"}` — `state` 는 run·done·fail, `who`·`kind` 는 읽은 계정이나 모델
    (`reader`), `at` 은 마지막으로 발사한 때. 지운 메모면 None. `live` 는
    `meetings._live_run_labels()` 의 값이다 — 여럿을 물을 때 한 번만 재라고 받고, 안 주면 여기서 잰다."""
    meta = memos.load_meta(mid)
    if meta is None:
        return None
    if meta.get("status") == "완료":
        state = "done"
    else:
        state = "fail" if _lost(mid, meta, meetings._live_run_labels() if live is None else live) else "run"
    run = meta.get("run") if isinstance(meta.get("run"), dict) else {}
    return {"mid": mid, "state": state, "title": memos._subject_of(mid, meta) or meta.get("title", ""),
            "who": meta.get("who", ""), "kind": meta.get("who_kind", "acct"), "at": run.get("at") or meta.get("at")}
