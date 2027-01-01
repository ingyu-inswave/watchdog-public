"""고른 생각의 정리(이슈 #20744) — 고른 바로 녹음과 정리한 주제(이슈 #20856)를 메모 하나로 모으고 정리 세션을 하나 띄운다. 세션은
사람이 누를 때만 뜬다. 메모의 발사와 화면은 `memos`, 녹음은 `thoughts` 가 든다.

사람이 화면에서 본 계정(`reader`)이 글을 읽어야 한다 — 누른 때의 값을 되받아 띄우기 바로 앞에서 다시 견준다. 녹음 글은 로그와
예외 글에 싣지 않는다."""
import contextlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time

import acctroom
import config
import defaults
import driver
import meetings
import memos
import memounits
import notify
import recdoor
import sessend
import thoughts
import tracker
import went

PICK_MAX, CHARS_MAX = 50, 100_000
ONCE_MAX = 64
_LOCK = threading.Lock()        # 누름을 줄 세운다. 발사까지 쥔다 — 겹친 둘째 누름은 첫째의 메모를 기다렸다 받는다
_made = {}                      # 누름의 표(`once`) → 메모. 오래된 것부터

ISSUE_TEXT = defaults.Spec("thoughts.issue_text", "meetings", "이슈 글 쓰기",
                           "아이디어를 이슈로 만들 때 세션이 글을 다듬어 쓸지, 받아쓴 그대로 살펴볼지 정한다. "
                           "받아쓴 그대로면 글 쓰는 세션을 띄우지 않는다.",
                           "select", (("write", "세션이 글을 다듬는다"), ("raw", "받아쓴 그대로 쓴다")), "write", None)
ISSUE_OPEN = defaults.Spec("thoughts.issue_open", "meetings", "이슈 글 쓰기를 누르면",
                           "아이디어 화면에서 「이슈 글 쓰기」를 누른 뒤 목록에 그대로 있을지, 글을 살펴보고 만드는 화면으로 갈지 정한다.",
                           "select", (("row", "목록에 남는다"), ("window", "살펴보는 화면으로 간다")), "window", None)
CLEAN_AFTER = defaults.Spec("thoughts.clean_after", "meetings", "이슈가 된 녹음 지우기",
                            "아이디어를 살펴보고 만들기로 이슈로 만든 결과를 처음 본 뒤 그 녹음의 글과 소리를 언제 지울지 정한다. 이슈와 정리한 글은 남는다. "
                            "지운 소리는 되살릴 수 없다.",
                            "select", (("10", "10초 뒤 지운다"), ("30", "30초 뒤 지운다"), ("hand", "눌러야 지운다")), "10", None)
ISSUE_MANY = defaults.Spec("thoughts.issue_many", "meetings", "아이디어 여럿을 이슈로",
                           "아이디어 화면에서 여럿을 골랐을 때 먼저 골라져 있는 쪽을 정한다.",
                           "select", (("each", "하나씩 따로"), ("one", "하나로 묶기"), ("last", "마지막에 고른 것")), "each", None)
SETTINGS = (ISSUE_TEXT, ISSUE_OPEN, CLEAN_AFTER, ISSUE_MANY)


def settings(*keys):
    """`SETTINGS` 의 지금 값들(받은 차례) — 연결 하나로 읽는다. 못 읽으면 공장값이다."""
    specs = [next(s for s in SETTINGS if s.key == key) for key in keys]
    try:
        conn = tracker.connect()
        try:
            return [defaults.resolve_spec(conn, s).value for s in specs]      # 콘솔 밖 프로세스엔 칸이 설정 표에 안 실린다
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return [s.default for s in specs]


def setting(key):
    return settings(key)[0]


class NoTidy(Exception):
    """띄우지 않았다. `word` 는 none·many·long·gone·who·launch·busy(이어 온 글이 아직 정리 중), `message` 는 화면의 말, `extra` 는 화면이 더 쓸 것."""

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


def material(recs, units):
    """녹음 rid 들과 주제 uid 들 가운데 지금 남아 있는 것 — 녹음은 (메타, 글)을 녹음한 시각의 오래된 것부터, 주제는 `went.find` 의
    (mid, 메타, Unit)을 받은 차례로."""
    got = []
    for rid in recs:
        meta, text = thoughts.load_meta(rid), thoughts.read_text(rid)
        if meta is not None and text is not None:       # 지우는 중이면 메타가 마지막까지 남는다
            got.append((meta, text))
    return sorted(got, key=lambda g: (g[0]["at"], g[0]["id"])), [f for f in map(went.find, units) if f is not None]


def _taken(found, redo=()):
    """주제 가운데 이미 갈 곳이 있는 uid. 묶는 중인 것은 그 세션이 지지 않았을 때만이다. `redo` 는 다시 쓰는 메모들이고 거기로 묶인 주제는
    그 글의 재료라 안 센다."""
    try:
        went.settle()
        conn = tracker.connect()
        try:
            view = went.view(conn)
        finally:
            conn.close()
    except (went.Broken, sqlite3.Error, OSError) as e:
        raise NoTidy("launch", "이음 기록을 읽지 못했다") from e
    out = set()
    for mid, _meta, unit in found:
        new = view.waiting(mid, unit)
        state = memo_state(new) if new else None
        gone = view.of(mid, unit)
        if gone is not None and not (gone["into"] and gone["into"] in redo) or (state is not None and state["state"] != "fail"):
            out.add(memounits.uid(mid, unit.key))
    return out


def _bound(found, redo):
    """주제 가운데 `redo` 의 메모로 묶인 것의 uid."""
    if not redo:
        return set()
    conn = tracker.connect()
    try:
        view = went.view(conn)
    finally:
        conn.close()
    return {memounits.uid(mid, unit.key) for mid, _meta, unit in found if (view.of(mid, unit) or {}).get("into") in redo}


def _times(rids):
    """녹음들의 (메타) — 녹음한 때의 차례. 지운 것은 뺀다."""
    got = []
    for rid in dict.fromkeys(rids):
        with contextlib.suppress(OSError):
            meta = thoughts.load_meta(rid)
            if meta is not None:
                got.append(meta)
    return sorted(got, key=lambda m: (m["at"], m["id"]))


def _rec_line(metas):
    """`memounits` 가 읽는 「녹음:」 줄, 녹음이 없으면 빈 글."""
    said = ", ".join(time.strftime("%m-%d %H:%M", time.localtime(m["at"])) for m in metas)
    return f"녹음: {said}" if said else ""


def _calls(recs):
    """메모 메타에 더할 `calls`(통화 쪽 이름)와 `finds`(찾은 것이 재료에 있다) — 지시문이 두 사람 말로 읽는 표시다. 통화가 없으면 칸도 없다."""
    names = list(dict.fromkeys(m.get("name") or "" for m, _text in recs if thoughts.is_call(m)))
    return {**({"calls": names} if names else {}), **({"finds": True} if any(m.get("finds") for m, _text in recs) else {})}


def _raw(recs, units, talk=""):
    """주제가 먼저, 녹음이 뒤. `talk` 는 위의 글을 이어 간 통화의 rid 다."""
    parts = []
    for _mid, meta, unit in units:
        head = "\n".join(filter(None, (f"## 정리한 글 — {unit.title}", _rec_line(_times(went.rids(meta, unit))))))
        parts.append(f"{head}\n\n{unit.body}".rstrip())
    for meta, text in recs:
        long = "" if meta["secs"] is None else f" ({meta['secs']}초)"
        kind = " 통화" if thoughts.is_call(meta) else ""
        more = f" — {memos.GOES_ON}" if talk and meta["id"] == talk else ""
        found = "".join(f"\n- {f['title']}" for f in meta.get("finds") or ())
        parts.append(f"## {time.strftime('%Y-%m-%d %H:%M', time.localtime(meta['at']))}{kind}{long}{more}\n\n{text.strip()}"
                     + (f"\n\n{memos.FOUND_HEAD}{found}" if found else ""))
    return "\n\n".join(parts) + "\n"


def _raw_each(recs):
    """녹음마다 번호를 단 글 — 세션이 절을 같은 차례와 수로 쓰게 한다(`memos.PROMPT_EACH`)."""
    return "\n".join(_raw([rec], ()).replace("## ", f"## {n}. ", 1) for n, rec in enumerate(recs, 1))


def _undo(mid, ids, waited):
    if waited:
        with contextlib.suppress(went.Broken, OSError):
            went.unwait(mid)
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


def start(ids, who, once, one=False, each=False, batch="", over=(), widen=None):
    """고른 녹음(rid)과 정리한 주제(uid)를 메모 하나로 만들고 정리 세션을 띄워 메모의 id 를 준다. `one` 이면 이슈 글 하나를 쓴다.
    못 띄우면 `NoTidy` 이고 남는 것이 없다. `who` 는 화면이 보인 `reader()["key"]`, `once` 는 화면이 고를 때마다 새로 짓는 글이다 —
    같은 글이면 앞의 메모를 준다. 그 메모가 졌거나 지워졌으면 새로 띄운다. `each` 면 녹음마다 이슈 글 하나씩이고(녹음만 받는다), `batch` 는
    이 글을 기다리는 묶음(`ideabatch`), `over` 는 새 글이 다 되면 갈음될 앞 글의 주제들이다.
    `widen(ids) -> (ids, 이어 간 통화)` 는 함께 정리할 것을 푼다(`ideafrom.widen`). 겹친 누름을 거른 뒤 잠금 안에서 부른다 — 먼저 풀면
    같은 누름이 띄운 정리를 보고 거절한다."""
    with _LOCK:
        ids = list(dict.fromkeys(ids))
        mid = _made.get(once) if once else None
        if once and not (mid and _stands(mid)):
            mid = _made_before(once)
        if mid:
            return mid
        mid = _start(ids, who, once, one, each, batch, over, widen)
        if once:
            _made.pop(once, None)           # 진 메모의 자리에 앉으면 먼저 잊힌다
            _made[once] = mid
            while len(_made) > ONCE_MAX:
                del _made[next(iter(_made))]
        return mid


def _stands(mid):
    """돌거나 다 된 메모인가. 메타를 못 읽은 것은 있는 것으로 친다 — 정리 세션이 고쳐 쓰는 중일 수 있다."""
    state = memo_state(mid)
    return state["state"] != "fail" if state else os.path.isdir(os.path.join(memos.MEMOS_DIR, mid))


def _made_before(once):
    """콘솔이 다시 뜨기 전에 같은 누름이 만든 메모(`_stands`), 없으면 None. 답을 못 받은 화면은 같은 `once` 로 다시 누른다 — 기억(`_made`)만
    보면 메모와 세션이 둘이 된다. 주제만 고른 누름은 녹음 메타로 못 찾아 메모를 모두 본다."""
    return next((m["id"] for m in memos.list_memos() if m.get("once") == once and _stands(m["id"])), None)


def _start(ids, who, once, one, each=False, batch="", over=(), widen=None):
    if not ids:
        raise NoTidy("none", "고른 녹음이 없다")
    ids, talk = widen(ids) if widen else (ids, "")
    if len(ids) > PICK_MAX:
        raise NoTidy("many", f"한 번에 {PICK_MAX}건까지 정리한다 — 지금 {len(ids)}건이다")
    uids = [i for i in ids if memounits.split_uid(i) is not None]
    rec_ids = [i for i in ids if i not in uids]
    if each and uids:
        raise ValueError("each 는 녹음만 받는다")
    with thoughts.material_lock():      # 읽고 적는 사이에 그 녹음이 지워지지 않게
        recs, units = material(rec_ids, uids)
        redo = {memounits.split_uid(u)[0] for u in over}
        have = {meta["id"] for meta, _text in recs}
        have |= {memounits.uid(mid, unit.key) for mid, _meta, unit in units}
        if units:
            have -= _taken(units, redo)
        gone = [i for i in ids if i not in have]
        if any(i in uids for i in gone):
            raise NoTidy("gone", f"고른 것 가운데 {len(gone)}건이 지워졌거나 이미 갈 곳이 있다", {"ids": gone})
        if gone:
            raise _gone(gone)
        if not one and len(ids) == 1 and uids:
            raise NoTidy("none", "하나는 이미 정리한 것이다 — 둘부터 묶는다")
        chars = sum(len(text) for _meta, text in recs) + sum(len(u.title) + len(u.body) for _mid, _meta, u in units)
        if chars > CHARS_MAX:
            raise NoTidy("long", f"한 번에 {CHARS_MAX:,}자까지 정리한다 — 지금 {chars:,}자다")
        rec_ids = [meta["id"] for meta, _text in recs]
        every = [m["id"] for m in _times([*rec_ids, *(r for _mid, meta, u in units for r in went.rids(meta, u))])]
        text, now = _raw_each(recs) if each else _raw(recs, units, talk), int(time.time())
        seen = reader()
        if who != seen["key"]:
            raise NoTidy("who", "글을 읽을 계정이나 모델이 바뀌었다 — 확인하고 다시 누른다", {"reader": seen})
        more = {**({"each": rec_ids} if each else {}), **({"batch": batch} if batch else {})}
        title = "이슈 글" if one else f"이슈 글 {len(ids)}건" if each else f"묶어 정리 {len(ids)}건" if units else f"아이디어 {len(ids)}건"
        try:
            mid = memos.create_memo(text, title, "quick",
                                    extra={"thoughts": every, "recs": rec_ids, "units": uids, **({"one": True} if one else {}), **_calls(recs),
                                           "told": 0, "source_key": "", "who": seen["name"], "who_kind": seen["kind"], "at": now,
                                           "once": once, "was": {}, **({"talk": talk} if talk else {}), **more})
        except OSError as e:
            raise NoTidy("launch", f"메모를 만들지 못했다 — {e.strerror or type(e).__name__}") from e
        try:
            if units or over:
                try:
                    # 다시 쓰는 글로 이미 묶인 주제는 거기 둔다 — 그 글이 새 글로 넘어간다
                    bound = _bound(units, redo)
                    fresh = [f for f in units if memounits.uid(f[0], f[2].key) not in bound]
                    went.wait(mid, [went.row(src, meta, u, "into", into=mid) for src, meta, u in [*fresh, *filter(None, map(went.find, over))]])
                except (went.Broken, sqlite3.Error, OSError) as e:
                    raise NoTidy("launch", "이음 기록을 읽지 못했다") from e
            # 주제의 녹음이 그새 지워진 것은 건너뛴다 — 글은 주제에 있다
            lost = [rid for rid in every if not thoughts.add_memo(rid, mid, seen["name"], now) and rid in rec_ids]
            if lost:
                raise _gone(lost)
        except BaseException:
            _undo(mid, every, bool(units or over))
            raise
    try:
        _launch(mid)
    except BaseException:
        _undo(mid, every, bool(units or over))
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
    """메모의 지금 `{"mid", "state", "title", "who", "kind", "at", "one", "each", "batch"}` — `state` 는 run·done·fail, `who`·`kind` 는 읽은 계정이나 모델
    (`reader`), `at` 은 마지막으로 발사한 때, `one` 은 이슈 글인가, `each` 는 녹음마다 쓰는 이슈 글인가, `batch` 는 그 묶음. 지운 메모면 None. `live` 는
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
            "who": meta.get("who", ""), "kind": meta.get("who_kind", "acct"), "at": run.get("at") or meta.get("at"),
            "one": bool(meta.get("one")), "each": bool(meta.get("each")), "batch": meta.get("batch", "")}


# ── 쓰던 글 그만두기 ────────────────────────────────────────────────────────


def void(mid, late=False) -> str:
    """도는 정리 세션을 멈추고 메모를 버린다. 답은 `gone`(버렸다, 이미 없었다), `done`(다 써져서 안 건드렸다), `busy`(세션이 끝났다고 할 수
    없어 그대로 두었다)다. `late` 면 다 써진 것도 버린다 — 기다리지 않기로 한 뒤에 온 글이다.

    세션이 끝난 것을 보고 나서야 폴더를 지운다. 도는 세션은 지운 폴더를 되살리고, 메타 없는 폴더는 `thoughtclean` 이 도는 정리로 읽어
    그 녹음을 영영 못 지운다."""
    folder = os.path.join(memos.MEMOS_DIR, mid)
    if memos.ID_RE.match(mid) is None or not os.path.isdir(folder):
        return "gone"
    before = memos.load_meta(mid) or {}
    if before.get("status") == "완료" and not late:
        return "done"
    if before.get("status") != "완료" and not _halt(mid, before):
        return "busy"
    meta = memos.load_meta(mid) or before           # 쓰다 끊겨 깨졌으면 멈추기 앞의 것이다
    if meta.get("status") == "완료" and not late:
        return "done"
    rids = meta.get("thoughts") or [i["id"] for i in thoughts.all_items() if any(m["mid"] == mid for m in i["memos"])]
    try:
        with contextlib.suppress(went.Broken):
            went.unwait(mid)
        # 덜 쓴 글은 버리는 것이라 먼저 지운다. 남겨 두면 `thoughtclean.bury` 가 그 글의 주제를 갈 곳이 남은 것으로 적는다
        memos._write_meta(mid, {**meta, "source": "quick", "status": "처리중", "thoughts": rids})
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(folder, "notes.md"))
        memos.handle_delete(mid)
    except OSError as e:
        print(f"[meetings] 그만둔 메모를 못 버렸다 — {mid} ({type(e).__name__})", file=sys.stderr)
        return "busy"
    return "gone"


def _halt(mid, meta):
    """메모를 쓰는 세션이 끝났다고 확실히 말할 수 있나 — 돌면 멈춘다. 방금 떠서 아직 안 보이거나 이름을 모르면 아니라고 한다."""
    run = meta.get("run") if isinstance(meta.get("run"), dict) else {}
    label = run.get("label") or ""
    shared = bool(label) and any((m.get("run") or {}).get("label") == label for m in memos.list_memos() if m["id"] != mid)
    did = sessend.stop(os.path.join(memos.MEMOS_DIR, mid, "raw.txt"), "" if shared else label)
    return _lost(mid, meta, meetings._live_run_labels()) if did is None else did


def taken_away(view, mid, meta, state_of=None):
    """묶어 정리하는 메모 `mid` 의 재료 주제 가운데 하나라도 제 것이 아닌가 — 이슈가 됐거나 일 아님이거나, 제 재정리 사슬(`went.chain`) 밖의
    메모로 묶였거나, 도는 다른 묶음에 걸렸다. 진 메모가 이러면 다시 해도 같은 생각이 둘로 선다. 이미 사슬로 묶인 재료가 하나라도 있으면
    거짓이다 — 그 생각은 제 자리에서 고를 수 없어 이 메모에만 서 있다. 지운 메모의 주제는 안 본다. `view` 가 None 이면(기록을 못 읽었다)
    거짓이고, `state_of` 는 `memo_state` 를 한 번만 재는 읽개다."""
    if not view:
        return False
    mine, taken = went.chain(mid, meta), False
    for src, _meta, unit in filter(None, map(went.find, meta.get("units") or ())):
        gone = view.of(src, unit)
        if gone and gone["act"] == "into" and gone["into"] in mine:
            return False
        new = "" if gone else view.waiting(src, unit)
        state = (state_of or memo_state)(new) if new and new != mid else None
        taken = taken or bool(gone) or bool(state and state["state"] != "fail")
    return taken


# ── 받아쓴 그대로, 진 것 알리기 ─────────────────────────────────────────────


def _said(meta, text):
    """(제목을 뽑을 글, 본문). 통화는 본문에 누구 말인지 남기고, 제목은 사람의 첫 말에서 뽑는다."""
    if not thoughts.is_call(meta):
        return text.strip(), text.strip()
    name = meta.get("name") or "통화"
    said = thoughts.turns(text)
    head = f"아이디어 통화를 받아쓴 그대로다. 「{name}」의 말은 제안이고 정한 것이 아니다."
    body = "\n\n".join([head, *(f"{'나' if who == 'me' else name}: {words}" for who, words in said)])
    return next((words for who, words in said if who == "me"), ""), body


def name_of(head):
    """말의 첫 문장을 마흔 자까지 — 제목 없는 글을 부르는 이름이다."""
    return re.split(r"(?<=[.?!])\s|\n", head, maxsplit=1)[0][:40].strip()


def raw_doc(recs, units):
    """`material` 의 것을 받아쓴 그대로 쓴 (제목, 본문). 녹음한 시각과 메모 이름은 싣지 않는다 — 이슈 본문이 된다."""
    said = [_said(meta, text) for meta, text in recs]
    names = [name_of(head) for head, _body in said]
    names += [unit.title for _mid, _meta, unit in units]
    title = names[0] or "받아쓴 글"
    if len(names) == 1:
        return title, said[0][1] if recs else units[0][2].body
    # 녹음이 먼저다 — 주제의 절 뒤에 오면 그 절의 글이 된다
    parts = [body for _head, body in said] + [f"## {u.title}\n{u.body}".rstrip() for _mid, _meta, u in units]
    return f"{title} 외 {len(names) - 1}건", "\n\n".join(parts)


def _rewriting(u):
    """그 주제가 안 보이는 까닭이 앞 메모를 다시 쓰는 중이어서인가. 지운 메모, 다 써졌는데 그 주제가 없는 메모는 아니다."""
    src = memounits.split_uid(u)[0]
    return os.path.isdir(os.path.join(memos.MEMOS_DIR, src)) and (memos.load_meta(src) or {}).get("status") != "완료"


def rewriting(meta):
    """메모의 주제 가운데 앞 메모를 다시 쓰는 중이라 지금 안 보이는 것이 있나. 이때 받아쓴 글을 지으면 그 주제가 말없이 빠진다."""
    return any(went.find(u) is None and _rewriting(u) for u in meta.get("units") or ())


def memo_material(meta):
    """메모의 재료(`material`). `recs` 가 없는 옛 메모의 재료는 녹음 전부다."""
    if "recs" in meta:
        return material(meta["recs"], meta.get("units") or ())
    return material(meta.get("thoughts") or (), ())


def close_raw(mid):
    """못 쓴 메모를 받아쓴 글로 채워 완료로 닫는다. 진 메모가 아니거나, 남은 재료가 없거나, 앞 메모를 다시 쓰는 중이거나, 쓰는 사이에
    메모가 바뀌었으면 False."""
    meta = memos.load_meta(mid)
    state = memo_state(mid)
    if meta is None or state is None or state["state"] != "fail":
        return False
    # 글에서 빠진 주제도 `went.settle` 은 묶은 것으로 적는다 — 앞 메모를 다시 쓰는 중이면 새 제목을 모르니 닫지 않는다
    if rewriting(meta):
        return False
    recs, units = memo_material(meta)
    if not (recs or units):
        return False
    title, body = raw_doc(recs, units)
    notes = os.path.join(memos.MEMOS_DIR, mid, "notes.md")
    with open(notes + ".tmp", "w", encoding="utf-8") as f:
        f.write(_one_topic(title, body, meta.get("thoughts") or ()))
    now = _still(mid, meta)                 # 그새 다시 하기를 눌렀거나 끝난 것은 덮지 않는다
    if now is None:
        os.remove(notes + ".tmp")
        return False
    os.replace(notes + ".tmp", notes)
    memos._write_meta(mid, {**now, "status": "완료", "subject": title})
    return True


def _one_topic(title, body, rids):
    """받아쓴 글을 주제 하나짜리 메모 글로. 절이 하나라야 이슈 글이다."""
    body = re.sub(r"(?m)^## ", "### ", body)
    line = _rec_line(_times(rids))
    return f"# {title}\n\n## {title}\n" + (f"{line}\n" if line else "") + f"\n{body}\n"


def close_filed(mid):
    """메모째 이슈로 담은 뒤 — 진 메모면 받아쓴 글로 닫는다. 지금 못 닫으면 `sweep` 이 다시 닫게 `told` 를 0 으로 둔다
    (알린 뒤의 메모는 1 이라 다시 안 본다)."""
    if close_raw(mid):
        return
    meta = memos.load_meta(mid)
    if meta is not None and meta.get("status") != "완료" and meta.get("told") == 1:
        memos._write_meta(mid, {**meta, "told": 0})


def raw_memo(recs):
    """녹음(`material` 의 것)을 받아쓴 그대로 이슈로 담을 때의 다 써진 메모 — mid. 세션은 안 뜨고 `told` 1 이라 알림 일도 안 본다.
    메모의 이름(mid)은 주소와 로그에 나가므로 글에서 짓지 않는다."""
    rids = [meta["id"] for meta, _text in recs]
    title, body = raw_doc(recs, [])
    now = int(time.time())
    mid = memos.create_memo(_raw(recs, []), "이슈 글", "quick",
                            extra={"thoughts": rids, "recs": rids, "units": [], "one": True, **_calls(recs), "told": 1, "source_key": "",
                                   "who": "", "who_kind": "acct", "at": now, "once": ""})
    try:
        with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
            f.write(_one_topic(title, body, rids))
        memos._write_meta(mid, {**memos.load_meta(mid), "status": "완료", "subject": title})
        for rid in rids:
            thoughts.add_memo(rid, mid, "", now)
    except BaseException:
        drop_raw_memo(mid, rids)
        raise
    return mid


def drop_raw_memo(mid, rids):
    """`raw_memo` 를 만들었지만 이음을 못 적었을 때 없던 것으로 한다."""
    _undo(mid, rids, False)


def _filed(mid):
    """메모째 담은 이슈가 있나. 기록을 못 읽으면 없다고 본다 — 알림이 말없이 빠지는 것보다 낫다."""
    try:
        conn = tracker.connect()
        try:
            return went.view(conn).whole(mid) is not None
        finally:
            conn.close()
    except (went.Broken, sqlite3.Error):
        return False


def _judged(meta):
    """어느 발사를 보고 졌다고 했고 알렸나."""
    run = meta.get("run") if isinstance(meta.get("run"), dict) else {}
    return run.get("at"), meta.get("told")


def _still(mid, before):
    """잰 뒤로 그대로면 지금 메타. 그새 완료가 됐거나 다시 띄웠거나 알렸으면 None."""
    meta = memos.load_meta(mid)
    if meta is None or meta.get("status") == "완료" or _judged(meta) != _judged(before):
        return None
    return meta


def _sweep_one(mid, live):
    """알렸으면 True."""
    before = memos.load_meta(mid)
    state = memo_state(mid, live)
    if before is None or state is None or state["state"] != "fail":
        return False
    filed = _filed(mid)
    meta = _still(mid, before)
    if meta is None:
        return False
    if filed:
        close_raw(mid)              # 지금 못 닫으면 `told` 를 0 으로 둔다 — 다음 차례가 다시 닫는다
        return False
    if state["batch"]:
        return _tell_batch(mid, meta, state)
    memos._write_meta(mid, {**meta, "told": 1})             # 먼저 적는다 — 알림에서 죽어도 되풀이하지 않는다
    title, body = "이슈 글을 못 썼다" if state["one"] else "정리하지 못했다", "오간 말은 그대로 있다" if thoughts.one_call(meta) else "녹음은 그대로 있다"
    notify.emit_detail("other", title, body=body, url=config.OPS_SVC_BASE + memos.page_of(mid, meta), about=title, gist=body,
                       lane="alert", dedup=f"ideamemo:{mid}:{state['at']}", burst=False)
    return True


def _tell_batch(mid, meta, state):
    """묶음의 글이 졌다 — 메모가 아니라 살펴보는 화면으로 보낸다. 거기서 받아쓴 글로 선다."""
    memos._write_meta(mid, {**meta, "told": 1})
    title, body = "이슈 글을 못 썼다", "받아쓴 그대로 살펴보고 만들 수 있다"
    notify.emit_detail("other", title, body=body, url=f"{config.OPS_SVC_BASE}/thoughts/make/{state['batch']}", about=title, gist=body,
                       lane="alert", dedup=f"ideamemo:{mid}:{state['at']}", burst=False)
    return True


def sweep(now):
    """5분 일 — 말없이 진 이슈 글·정리를 한 번 알린다. 알린 수. `told` 가 없는 옛 메모는 두고, 메모째 이슈가 된 것은 받아쓴 글로
    닫는다. 생사는 `memo_state` 가 제 시계로 잰다."""
    due = [m["id"] for m in memos.list_memos() if m.get("source") == "quick" and m.get("status") != "완료" and m.get("told") == 0]
    if not due:
        return 0
    live, count = meetings._live_run_labels(), 0
    for mid in due:
        try:
            count += _sweep_one(mid, live)
        except OSError as e:            # 하나가 뒤의 것을 막지 않는다. 예외 글에는 경로와 글이 들 수 있다
            print(f"[meetings] 진 정리를 못 알렸다 — {mid} ({type(e).__name__})", file=sys.stderr)
    return count
