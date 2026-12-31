"""정리한 글의 주제가 어디로 갔나 — `<quick>/went.json` 을 읽고 쓰는 하나뿐인 자리(이슈 #20856,
`specs/2026-12-30-ideas-to-issue-20856-design.md` 4.1).

메모 폴더 안에 두지 않는다. `meta.json` 은 정리 세션이 고쳐 쓰고, 메모를 지운 뒤에도 이슈가 어디서 왔는지는 남아야 한다.
줄은 주제(`mid`·`key`) 것과 녹음(`rid`) 것 둘이다. 글은 로그와 예외 글에 싣지 않는다."""
import contextlib
import datetime
import fcntl
import json
import os
import time

import memos
import memounits
import thoughts
import tracker

_ACTS = ("issue", "into", "off")
_MOVED_ON = ("issue", "into")     # 새 메모에서 이것이 있으면 그 생각은 다른 자리에 서 있다
WHOLE = "*"             # 메모 전체의 `key`
_units = {}             # notes.md 자리 → (자국, 단위들)


class Broken(Exception):
    """`went.json` 이 있는데 못 읽는다 — 빈 기록으로 치면 다음 쓰기가 덮어쓴다."""


# ── 파일 ───────────────────────────────────────────────────────────────

def _path(name="went.json"):
    return os.path.join(thoughts.QUICK_DIR, name)


def _row_ok(r):
    if not (isinstance(r, dict) and r.get("act") in _ACTS and isinstance(r.get("at"), (int, float))):
        return False
    if not all(isinstance(r.get(k), str) for k in (("rid",) if "rid" in r else ("mid", "key"))):
        return False
    if not all(isinstance(r.get(k, ""), str) for k in ("title", "memo")) or type(r.get("had", 0)) is not int:
        return False
    rids_ = r.get("rids", [])
    if not (isinstance(rids_, list) and all(isinstance(x, str) for x in rids_)):
        return False
    if r["act"] == "issue":
        return type(r.get("issue")) is int
    return r["act"] != "into" or isinstance(r.get("into"), str)


def _ok(data):
    if not (isinstance(data, dict) and data.get("v") == 1):
        return False
    rows, waiting = data.get("rows"), data.get("wait", {})
    return (isinstance(rows, list) and isinstance(waiting, dict)
            and all(isinstance(x, list) for x in waiting.values())
            and all(_row_ok(r) for part in (rows, *waiting.values()) for r in part))


def _load():
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {"v": 1, "rows": [], "wait": {}}
    except (OSError, ValueError) as e:
        raise Broken(f"went.json 을 읽지 못했다({type(e).__name__})") from e
    if not _ok(data):
        raise Broken("went.json 의 꼴이 다르다")
    return {"wait": {}, **data}


def _save(data):
    if not _ok(data):           # 여기서 안 막으면 그 뒤로 파일 전체가 `Broken` 이다
        raise ValueError("went.json 에 쓸 줄의 꼴이 다르다")
    tmp = _path(f"went.json.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, _path())


@contextlib.contextmanager
def _changing():
    """잠금 안에서 읽어 넘기고, 고쳤으면 쓴다. 못 읽으면 `Broken` 이고 쓰지 않는다."""
    os.makedirs(thoughts.QUICK_DIR, exist_ok=True)
    with open(_path("went.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = _load()
        before = json.dumps(data, sort_keys=True)
        yield data
        if json.dumps(data, sort_keys=True) != before:
            _save(data)


# ── 단위 ───────────────────────────────────────────────────────────────

def of_memo(mid) -> list[memounits.Unit]:
    """완료된 메모의 단위. notes 의 자국(stat)으로 기억한다."""
    meta = memos.load_meta(mid)
    if meta is None or meta.get("status") != "완료":
        return []
    path = os.path.join(memos.MEMOS_DIR, mid, "notes.md")
    try:
        st = os.stat(path)
    except OSError:
        return []
    sig = (st.st_mtime_ns, st.st_size, st.st_ino, meta.get("subject"), meta.get("title"))
    hit = _units.get(path)
    if hit is None or hit[0] != sig:
        notes = memos.read_text(mid, "notes.md")
        if notes is None:
            return []
        hit = _units[path] = (sig, tuple(memounits.read(notes, _memo_title(mid, meta))))
    return list(hit[1])


def _memo_title(mid, meta):
    return memos._subject_of(mid, meta) or meta.get("title", "")


def find(u: str) -> tuple[str, dict, memounits.Unit] | None:
    """uid → (mid, 메모 메타, Unit). 없거나 안 끝난 메모면 None."""
    got = memounits.split_uid(u)
    if got is None:
        return None
    mid = got[0]
    meta = memos.load_meta(mid)
    if meta is None:
        return None
    return next(((mid, meta, unit) for unit in of_memo(mid) if memounits.uid(mid, unit.key) == u), None)


def chain(mid, meta) -> set[str]:
    """그 메모와 재정리하기 전의 메모들(`redo_of`) — 재정리한 메모의 재료는 앞 메모로 「묶어 정리함」이 돼 있다."""
    mids = {mid}
    while meta and (mid := meta.get("redo_of")) and mid not in mids:
        mids.add(mid)
        meta = memos.load_meta(mid)
    return mids


def rids(meta, unit) -> list[str]:
    """`times` 를 메모가 든 녹음과 분 단위로 맞춘 것. 하나도 못 맞추면 전부."""
    every = list(meta.get("thoughts") or ())
    if not unit.times:
        return every
    hits = []
    for rid in every:
        got = None
        with contextlib.suppress(OSError):
            got = thoughts.load_meta(rid)
        if got is not None:
            t = time.localtime(got["at"])
            if (t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min) in unit.times:
                hits.append(rid)
    return hits or every


# ── 쓰기 ───────────────────────────────────────────────────────────────

def _same(a, b):
    """같은 주제(`mid`·`key`)나 같은 녹음(`rid`)의 줄인가."""
    if "rid" in a or "rid" in b:
        return a.get("rid") == b.get("rid")
    return (a["mid"], a["key"]) == (b["mid"], b["key"])


def row(mid, meta, unit, act, **more) -> dict:
    """주제 한 줄. `more` 는 `issue` 나 `into`."""
    return {"mid": mid, "key": unit.key, "title": unit.title, "memo": _memo_title(mid, meta), "rids": rids(meta, unit),
            "act": act, "at": int(time.time()), **more}


def whole_row(mid, meta, issue) -> dict:
    """메모 전체를 담은 이슈의 줄. 글이 오기 전에 담으면 주제 제목을 모른다."""
    return {"mid": mid, "key": WHOLE, "title": "", "memo": _memo_title(mid, meta), "rids": list(meta.get("thoughts") or ()),
            "act": "issue", "issue": issue, "at": int(time.time())}


def add(rows: list[dict]) -> None:
    """더한다. 같은 주제·녹음의 앞 off·into 줄은 갈리고 issue 줄은 남는다."""
    with _changing() as data:
        for new in rows:
            new = {"at": int(time.time()), **new}
            data["rows"] = [r for r in data["rows"] if r["act"] == "issue" or not _same(r, new)] + [new]


def undo(uids=(), rid_list=()) -> None:
    """off·into 줄만 뺀다."""
    uids, rid_list = set(uids), set(rid_list)

    def hit(r):
        if r["act"] == "issue":
            return False
        return r["rid"] in rid_list if "rid" in r else memounits.uid(r["mid"], r["key"]) in uids

    with _changing() as data:
        data["rows"] = [r for r in data["rows"] if not hit(r)]


def wait(new_mid, rows) -> None:
    """새 메모가 다 써지면 into 로 적을 것. 받은 주제의 앞 off·into 줄은 빼고, 남은 같은 주제의 줄 수(`had`)를 적어 둔다 —
    지워진 이슈의 줄이 남은 주제를 `settle` 이 그새 간 것으로 세지 않게."""
    rows = [{"at": int(time.time()), **r} for r in rows]
    with _changing() as data:
        data["rows"] = [x for x in data["rows"] if x["act"] == "issue" or not any(_same(x, r) for r in rows)]
        data["wait"][new_mid] = [{**r, "had": sum(_same(r, x) for x in data["rows"])} for r in rows]


def rewait(new_mid) -> None:
    """진 메모를 다시 돌린다 — 기다리던 것을 맨 뒤로 옮겨 재료를 다시 잠근다. `View` 는 뒤에 적은 묶음만 본다. `had` 도 지금
    것으로 센다 — 그새 이슈로 만들었다 지운 줄이 남아 있으면 `settle` 이 이 주제를 뺀다."""
    if new_mid not in _load()["wait"]:      # `settle` 처럼 — 묶음이 아니면 잠금도 파일도 만들지 않는다
        return
    with _changing() as data:
        part = data["wait"].pop(new_mid, None)
        if part is not None:                # 때도 바꾼다 — `_changing` 은 차례만 바뀐 것을 안 쓴다
            data["wait"][new_mid] = [{**r, "at": max(int(time.time()), r["at"] + 1), "had": sum(_same(r, x) for x in data["rows"])} for r in part]


def unwait(new_mid) -> None:
    with _changing() as data:
        data["wait"].pop(new_mid, None)


def forget(mid) -> None:
    """지운 메모를 기다리던 것을 버리고, 그 메모로 묶었던 줄을 뺀다(`_kept`)."""
    with _changing() as data:
        data["wait"].pop(mid, None)
        if not any(r.get("into") == mid for r in data["rows"]):
            return
        conn = tracker.connect()
        try:
            rows = data["rows"] + _legacy_rows(conn)
            keep = {id(r) for r in _kept(rows, data["wait"], _issues(conn, rows)[1])}
        finally:
            conn.close()
        data["rows"] = [r for r in data["rows"] if id(r) in keep]


def settle() -> int:
    """기다리던 것 가운데 새 메모가 완료거나 메모째 이슈가 됐으면 into 로 옮기고(그새 간 것은 뺀다), 지워졌으면 버린다. 옮긴 수.
    이슈가 된 메모는 글이 안 와도 그 생각이 거기 섰다."""
    if not _load()["wait"]:     # 화면마다 부른다 — 기다리는 것이 없으면 잠금도 파일도 만들지 않는다
        return 0
    moved = 0
    with _changing() as data:
        for new_mid in list(data["wait"]):
            meta = memos.load_meta(new_mid)
            filed = any("rid" not in x and (x["mid"], x["key"], x["act"]) == (new_mid, WHOLE, "issue") for x in data["rows"])
            if filed or (meta is not None and meta.get("status") == "완료"):
                for r in data["wait"].pop(new_mid):
                    if sum(_same(r, x) for x in data["rows"]) <= r.get("had", 0):
                        data["rows"].append({**{k: v for k, v in r.items() if k != "had"}, "act": "into", "into": new_mid})
                        moved += 1
            # 메타를 못 읽은 것만으로는 버리지 않는다 — 정리 세션이 고쳐 쓰는 중일 수 있다
            elif not os.path.isdir(os.path.join(memos.MEMOS_DIR, new_mid)):
                del data["wait"][new_mid]
    return moved


# ── 읽기 ───────────────────────────────────────────────────────────────

def _epoch(ts):
    try:
        return int(datetime.datetime.fromisoformat(ts).timestamp())
    except (TypeError, ValueError):
        return 0


def _legacy_rows(conn):
    """옛 할 일 카드로 담은 이슈(출처 `memo:<mid>#<번호>`)를 같은 모습의 줄로. 메모를 지웠거나 그 번호의 할 일이 없으면
    주제 칸이 빈다. `at` 은 이슈를 만든 때라 부르는 쪽이 채운다."""
    mids = {src[len("memo:"):].rsplit("#", 1)[0] for src in tracker.by_source_prefix(conn, "memo:")}
    out = []
    for mid in sorted(m for m in mids if memos.ID_RE.match(m)):
        meta = memos.load_meta(mid)
        todos = {u.idx: u for u in of_memo(mid) if u.kind == "todo"}
        for part, iid in sorted(memos._taken_idx_map(conn, mid).items()):
            unit = todos.get(int(part)) if part.isdigit() else None
            if unit is not None:
                got = row(mid, meta, unit, "issue", issue=iid)
            else:
                got = {"mid": mid, "key": "", "title": "", "memo": _memo_title(mid, meta) if meta else "",
                       "rids": list((meta or {}).get("thoughts") or ()), "act": "issue", "issue": iid}
            out.append({**got, "at": None})
    return out


def _issues(conn, rows):
    """줄들의 이슈 → (적힌 번호 → 지금 번호, 적힌 번호 → 남아 있는 이슈의 행)."""
    new = {n: tracker.forward_sealed(conn, n) for n in {r["issue"] for r in rows if r["act"] == "issue"}}
    ids = sorted(set(new.values()))
    found = {r["id"]: r for r in conn.execute(
        f"SELECT id, title, state, created FROM issue_task WHERE id IN ({','.join('?' * len(ids))})", ids)}
    return new, {n: found[i] for n, i in new.items() if i in found}


def _redone(mids):
    """`mids` 가운데 그 글을 다시 정리한 메모가 남아 있는 것. 재정리는 늘 원문 전체로 하니 하나만 있어도 그 생각이 거기 선다."""
    metas = memos.list_memos()
    prev, over = {m["id"]: m.get("redo_of") for m in metas}, set()
    for m in metas:
        at = m.get("redo_of") if m.get("status") != "실패" else None
        while at and at not in over:
            over.add(at)
            at = prev.get(at)
    return over & mids


def _kept(rows, waiting, live):
    """지운 메모로 묶은 줄을 뺀 것. 그 생각이 다른 자리에 서 있으면 남긴다 — 그 메모에서 더 갔거나(`live` 의 이슈, 다음 묶음, 도는 다음
    정리), 같은 글을 다시 정리한 메모가 또 있다. 묶음이 잇달았으면 끝에서부터 풀린다."""
    lost = {i for i in {r["into"] for r in rows if r["act"] == "into"} if not os.path.isdir(os.path.join(memos.MEMOS_DIR, i))}
    if not lost:
        return rows
    pending = {r.get("mid") for part in waiting.values() for r in part}
    redone = _redone(lost | {r.get("mid") for r in rows if r["act"] == "into" and r["into"] in lost})
    while True:
        moved = pending | redone | {r.get("mid") for r in rows
                                    if r["act"] in _MOVED_ON and (r["act"] != "issue" or r["issue"] in live)}
        left = [r for r in rows if not (r["act"] == "into" and r["into"] in lost and r["into"] not in moved and r.get("mid") not in redone)]
        if len(left) == len(rows):
            return rows
        rows = left


class View:
    """한 화면이 읽는 모습. 이슈 번호는 팀으로 올린 새 번호이고, 지워진 이슈의 줄과 지운 메모로 묶었던 줄(`_kept`)은 없다."""

    def __init__(self, conn):
        data = _load()
        rows = data["rows"]
        logged = {(r.get("mid"), r.get("key"), r["issue"]) for r in rows if r["act"] == "issue"}
        rows = rows + [r for r in _legacy_rows(conn) if (r["mid"], r["key"], r["issue"]) not in logged]
        new, live = _issues(conn, rows)
        self._issues = {new[n]: {"id": new[n], "title": r["title"], "state": r["state"]} for n, r in live.items()}
        self._new = new
        self._rows = []
        for r in _kept(rows, data["wait"], live):
            if r["act"] == "issue":
                if r["issue"] not in live:
                    continue
                at = _epoch(live[r["issue"]]["created"]) if r["at"] is None else r["at"]
                r = {**r, "issue": new[r["issue"]], "at": at}
            self._rows.append(r)
        self._index()
        # 여럿이면 뒤에 적은 것 — 진 묶음의 주제를 다시 묶으면 앞의 것도 남아 있다
        self._waiting = {(r["mid"], r["key"]): new for new, part in data["wait"].items() for r in part if "rid" not in r}

    def _index(self):
        """행마다 묻는 것은 한 번만 훑어 둔다 — 줄은 주제 (mid, key) 마다, 이슈 번호는 녹음과 메모마다 적힌 차례로."""
        self._topics, self._offs, self._by_rid, self._by_memo = {}, set(), {}, {}
        for r in self._rows:
            if "rid" not in r:
                self._topics.setdefault((r["mid"], r["key"]), []).append(r)
            elif r["act"] == "off":
                self._offs.add(r["rid"])
            if r["act"] == "issue":
                for rid in [r["rid"]] if "rid" in r else r.get("rids", ()):
                    self._by_rid.setdefault(rid, {})[r["issue"]] = None
                if "rid" not in r:
                    self._by_memo.setdefault(r["mid"], {})[r["issue"]] = None

    def _whole(self, mid):
        return [r for r in self._topics.get((mid, WHOLE), ()) if r["act"] == "issue"]

    def of(self, mid, unit) -> dict | None:
        mine = self._topics.get((mid, unit.key)) or self._whole(mid)
        if not mine:
            return None
        # 이슈가 된 것은 뒤에 적은 일 아님·묶음보다 앞선다 — 이슈는 남는다
        r = max(mine, key=lambda r: (r["act"] == "issue", r["at"]))
        return {"act": r["act"], "issue": self._issues[r["issue"]] if r["act"] == "issue" else None,
                "into": r.get("into", "") if r["act"] == "into" else "", "at": r["at"]}

    def whole(self, mid) -> dict | None:
        """메모째 담은 이슈."""
        got = self._whole(mid)
        return self._issues[max(got, key=lambda r: r["at"])["issue"]] if got else None

    def waiting(self, mid, unit) -> str:
        """이 주제를 묶는 중인 새 메모, 없으면 빈 글. 그 메모가 졌는지는 `tidy` 가 잰다."""
        return self._waiting.get((mid, unit.key), "")

    def off(self, rid) -> bool:
        return rid in self._offs

    def issues_of(self, rid) -> list[dict]:
        return [self._issues[i] for i in self._by_rid.get(rid, ())]

    def issues_of_memo(self, mid) -> list[dict]:
        return [self._issues[i] for i in self._by_memo.get(mid, ())]

    def made(self) -> list[tuple[dict, list[dict]]]:
        """이슈마다 (이슈, 줄들). 열린 것이 위, 닫힌 것이 아래, 각각 담은 때의 새것부터."""
        by = {}
        for r in self._rows:
            if r["act"] == "issue":
                by.setdefault(r["issue"], []).append(r)
        order = sorted(by, key=lambda i: (self._issues[i]["state"] == "done", -max(r["at"] for r in by[i]), -i))
        return [(self._issues[i], by[i]) for i in order]

    def from_issue(self, iid) -> list[dict]:
        """그 이슈가 온 줄들. 옛 번호로 물어도 된다."""
        iid = self._new.get(int(iid), int(iid))
        return [r for r in self._rows if r["act"] == "issue" and r["issue"] == iid]


def view(conn) -> View:
    return View(conn)
