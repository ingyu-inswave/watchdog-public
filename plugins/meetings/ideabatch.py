"""아이디어에서 고른 것 하나 — 묶음의 기록(이슈 #20897 판 2, `specs/2027-01-01-ideas-batch-20897-design.md` 4.1·4.2). `<quick>/batches/<id>.json` 을
읽고 쓰는 하나뿐인 자리다. 살펴보는 화면은 이것을 그리고, 이슈로 만드는 것과 녹음을 지우는 것은 `ideamake` 가 한다.

여기 적힌 짝(어느 글이 어느 녹음의 것인가)이 나중에 소리를 지우는 근거가 된다. 그래서 모르겠으면 짝짓지 않고 받아쓴 글로 세운다.

건의 글이 선 자리는 셋으로 읽는다. `tops` 는 사람이 고른 주제(바뀌지 않는다), `uids` 는 지금 글이 나온 절들이고 이슈가 되면 이것이 그
이슈로 간 것이 된다. `raw` 면 글이 받아쓴 그대로라 `uids` 가 `tops` 와 같고, 녹음(`rids`)이 저마다 그 이슈로 간 것이 된다. `mid`·`key` 는
절이 꼭 하나일 때만 있다. `read` 는 {절: 건의 글을 지은 때의 그 절의 요약값}이다 — 메모를 그 자리에서 다시 정리하면 같은 절에 다른 글이 서고, 이슈가 담은
것은 그때의 글뿐이다. `talk` 는 이어 온 글과 함께 쓰는 건의 그 통화다(이슈 #20896, 없으면 칸도 없다). 글을 다시 쓰며 고른 주제의 그 값이 달라졌으면 `moved` 가 참이다 — 그 전에 연 새 이슈 창에는 앞의 글이 있다.

잠금은 이 차례로만 잡는다: 폴더 잠금(`_launching` — 세션이 뜰 때까지 쥔다) → 묶음 잠금(`changing`, 한 번에 하나) → 재료 잠금
(`thoughts.material_lock`) → `went` 와 `apprec` 의 것. 스레드 잠금은 그 앞이다: `newissue._SEED_LOCK` 은 묶음보다, `tidy._LOCK` 과 `memos` 의 둘은 재료보다
먼저 잡는다(`tidy._LOCK` 은 묶음 잠금 안에서 잡지 않는다). DB 의 쓰기 잠금은 재료 잠금 안에서만 길게 쥐고(`thoughtclean._delete`), 그 안에서는 `apprec`
의 것만 잡는다. 폴더 잠금은 길어서 화면이 부르는 `refresh` 는 기다리지 않고 쥔 데가 있는지만 본다. 글은 로그와 예외 글에 싣지 않는다."""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time

import ideafrom
import ideaseed
import memos
import memounits
import thoughts
import tidy
import tracker
import went

ID_RE = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}")
PICK_MAX = 50
KEEP_S = 14 * 86400             # 다 끝난 묶음을 두는 동안
MANY = ("each", "one")

FAILED = "글 쓰는 세션이 끝나지 못했다. 안 써진 건은 받아쓴 그대로다"
DELETED = "글을 쓰던 메모를 지웠다. 안 써진 건은 받아쓴 그대로다"
NOT_UP = "글 쓰는 세션이 뜨지 못했다. 안 써진 건은 받아쓴 그대로다"
EMPTY = "세션이 글을 비워 두었다. 안 써진 건은 받아쓴 그대로다"
UNSURE = "{n}건은 어느 글인지 가를 수 없어 바꾸지 않았다"


class Broken(Exception):
    """묶음 기록이 있는데 못 읽는다."""


# ── 파일 ────────────────────────────────────────────────────────────────────


def _dir():
    return os.path.join(thoughts.QUICK_DIR, "batches")


def _path(bid, ext=".json"):
    return os.path.join(_dir(), bid + ext)


def _known(bid):
    return isinstance(bid, str) and ID_RE.fullmatch(bid) is not None


def _read(bid):
    """기록. 없으면 None, 있는데 못 읽으면 `Broken`."""
    try:
        with open(_path(bid), encoding="utf-8") as f:
            got = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Broken(f"묶음 기록을 읽지 못했다({type(e).__name__})") from e
    if not (isinstance(got, dict) and got.get("v") == 1 and isinstance(got.get("items"), list)):
        raise Broken("묶음 기록의 꼴이 다르다")
    return got


def load(bid) -> dict | None:
    """지금 기록. 없거나 못 읽으면 None."""
    with contextlib.suppress(Broken):
        return _read(bid) if _known(bid) else None
    return None


def _write(b):
    tmp = _path(b["id"], f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(b, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, _path(b["id"]))


@contextlib.contextmanager
def _flock(path):
    with open(path, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


@contextlib.contextmanager
def changing(bid, firm=False):
    """묶음 잠금 안에서 읽어 넘기고, 고쳤으면 쓴다. 없으면 `LookupError`, 못 읽으면 `Broken` 이고 쓰지 않는다. 겹쳐 부르면 멈춘다. `firm` 이면 재료
    잠금도 쓸 때까지 쥔다 — 녹음을 도로 잡거나 남기는 고침이 지우는 쪽과 엇갈리지 않게."""
    if not _known(bid) or not os.path.exists(_path(bid)):       # 없는 번호로 잠금 파일을 만들지 않는다
        raise LookupError("없는 묶음이다")
    with _flock(_path(bid, ".lock")):
        b = _read(bid)
        if b is None:
            raise LookupError("없는 묶음이다")
        before = json.dumps(b, sort_keys=True)
        with thoughts.material_lock() if firm else contextlib.nullcontext():
            yield b
            if json.dumps(b, sort_keys=True) != before:
                _write(b)


def _launching():
    """폴더 잠금. 세션이 뜰 때까지 쥐어, 겹친 둘째 누름이 첫째의 묶음을 받게 한다."""
    os.makedirs(_dir(), exist_ok=True)
    return _flock(os.path.join(_dir(), "start.lock"))


def _held(path):
    """그 잠금을 지금 누가 쥐고 있나. 기다리지 않는다."""
    try:
        with open(path) as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False


def running(bid) -> bool:
    """이 묶음을 이슈로 만드는 중인가 — `<id>.run` 을 만드는 쪽(`ideamake`)이 쥔다. 콘솔이 죽으면 저절로 풀린다."""
    return _known(bid) and _held(_path(bid, ".run"))


def _every(strict=False):
    """모든 묶음 — 새것부터. 못 읽는 것은 건너뛰고, `strict` 면 `Broken` 을 올린다."""
    try:
        names = sorted(os.listdir(_dir()), reverse=True)
    except FileNotFoundError:
        return []
    out = []
    for name in names:
        if name.endswith(".json") and _known(name[:-5]):
            try:
                out.append(_read(name[:-5]))
            except Broken:
                if strict:
                    raise
    return [b for b in out if b is not None]


def _drop(bid, when=lambda b: True):
    """기록을 지운다. `when` 은 잠금 안에서 다시 본다. 지웠으면 True. 기다리던 쪽은 잠금을 얻은 뒤 기록이 없는 것을 본다."""
    with _flock(_path(bid, ".lock")):
        b = load(bid)
        if b is None or not when(b):
            return False
        for ext in (".json", ".run", ".lock"):
            with contextlib.suppress(FileNotFoundError):
                os.remove(_path(bid, ext))
    return True


# ── 건 ──────────────────────────────────────────────────────────────────────


def _item(no, rids, tops, repo):
    return {"no": no, "rids": rids, "tops": tops, "uids": list(tops), "read": {}, "mid": "", "key": "", "title": "", "body": "", "state": "ready",
            "raw": False, "edited": False, "repo": repo, "out": False, "issue": 0, "ses": "", "why": ""}


def left(b) -> list[dict]:
    """아직 이슈가 안 됐고 빼지도 않은 건."""
    return [it for it in b["items"] if not it["issue"] and not it["out"]]


def _writing(b):
    """글을 기다리는 건. 뺀 것도 든다 — 도로 넣으면 그 글이 있어야 한다."""
    return [it for it in b["items"] if it["state"] == "write" and not it["issue"]]


def source(bid, no, window=False) -> str:
    """이 건으로 만든 이슈의 출처 칸. 새 이슈 창에서 만든 것은 꼬리가 다르다 — 그 녹음은 저절로 안 지운다."""
    return f"idea:{bid}#{no}" + "w" * window


def _read_as(it, found):
    """건의 글을 지금 이 절들로 지었다. 고른 주제의 것은 그것으로 글을 지은 때의 값을 둔다."""
    it["read"] = {**{u: v for u, v in it.get("read", {}).items() if u in it["tops"]},
                  **{memounits.uid(mid, unit.key): memounits.stamp(unit) for mid, _meta, unit in found}}


def _stand(it, found):
    """건의 글을 절 하나로 세운다."""
    mid, _meta, unit = found
    _read_as(it, [found])
    it.update(mid=mid, key=unit.key, uids=[memounits.uid(mid, unit.key)], title=unit.title, body=unit.body, state="ready", raw=False, edited=False)


def _stand_text(it, text, found):
    """건의 글을 절 여럿을 이은 것으로 세운다."""
    title, _nl, body = text.partition("\n")
    _read_as(it, found)
    it.update(mid="", key="", uids=[memounits.uid(f[0], f[2].key) for f in found], title=title, body=body, state="ready", raw=False, edited=False)


def _stand_raw(it):
    """건의 글을 받아쓴 그대로 세운다."""
    recs, units = tidy.material(it["rids"], it["tops"])
    title, body = tidy.raw_doc(recs, units)
    _read_as(it, units)
    it.update(mid="", key="", uids=list(it["tops"]), title=" ".join(title.split()), body=body, state="ready", raw=True, edited=False)


# ── 고르기 ──────────────────────────────────────────────────────────────────


def _view():
    went.settle()
    conn = tracker.connect()
    try:
        return went.view(conn)
    finally:
        conn.close()


def _free(view, mid, unit):
    """아직 아무 데도 안 갔고 묶는 중도 아닌 주제인가."""
    if view.of(mid, unit) is not None:
        return False
    new = view.waiting(mid, unit)
    state = tidy.memo_state(new) if new else None
    return state is None or state["state"] == "fail"


def _free_uid(view, u):
    """`went.find` 의 것. 없거나 이미 갈 곳이 있으면 None."""
    found = went.find(u)
    return found if found is not None and _free(view, found[0], found[2]) else None


def _usable(view, pick):
    """만들 수 있는 것이면 `(rid 또는 "", 주제 또는 None)`, 이미 이슈거나 글이 없거나 지웠으면 None."""
    if memounits.split_uid(pick) is not None:
        found = _free_uid(view, pick)
        return None if found is None else ("", found)
    recs, _units = tidy.material([pick], ())
    return (pick, None) if recs and recs[0][1].strip() and view.solo(pick) is None else None


def _own(view, rid, every):
    """그 녹음 하나의 글이 이미 써져 있으면 `(주제, 고친 (제목, 글) 또는 None)`, 없으면 `(None, None)`."""
    for b in every:
        for it in b["items"]:
            if it["rids"] == [rid] and it["key"] and not it["tops"] and not it["issue"]:
                found = _free_uid(view, memounits.uid(it["mid"], it["key"]))
                if found is not None:
                    return found, (it["title"], it["body"]) if it["edited"] else None
    for entry in reversed((thoughts.load_meta(rid) or {"memos": []})["memos"]):
        mid, meta = entry["mid"], memos.load_meta(entry["mid"])
        if meta and meta.get("one") and meta.get("recs") == [rid] and not meta.get("units"):
            topics = [u for u in went.of_memo(mid) if u.kind != "todo"]
            if len(topics) == 1 and _free(view, mid, topics[0]):
                return (mid, meta, topics[0]), None
    return None, None


def _onward(view, got, picks, many, every):
    """고른 것이 이어 간 통화 하나면 이어 온 것을 더한 `(got, "one", 그 통화)`(`ideafrom.widen`, 이슈 #20896) — 「정리」와 같은 글이 되고, 안 그러면 통화가 딛고 선
    앞의 생각이 이슈에서 빠진다. 여럿이면 고른 대로다. 글이 이미 있거나 받아쓴 그대로면 새로 쓸 것이 없어 안 더한다. 이어 온 것을 지금 정리하는
    중이면 `tidy.NoTidy` 다."""
    if len(got) != len(picks) or len(picks) > 1 and many != "one" or tidy.setting("thoughts.issue_text") == "raw" \
            or len(got) == 1 and (got[0][1] or _own(view, got[0][0], every)[0]):
        return got, many, ""
    ids, talk = ideafrom.widen(picks)
    return ([g for g in (_usable(view, i) for i in ids) if g is not None], "one", talk) if talk else (got, many, "")


def _items(view, got, many, repo, every, talk=""):
    """고른 것(`_usable` 의 답들)을 건으로. 글이 없는 건은 받아쓴 글을 든 채 `write` 다 — 기다리는 동안 그것을 보인다."""
    plain = tidy.setting("thoughts.issue_text") == "raw"
    parts = [(rid, *((found, None) if found else (None, None) if plain else _own(view, rid, every))) for rid, found in got]
    if many == "one" and len(parts) > 1:
        rids = [rid for rid, _found, _text in parts if rid]
        it = _item(1, rids, [memounits.uid(f[0], f[2].key) for rid, f, _text in parts if not rid], repo)
        found = list({memounits.uid(f[0], f[2].key): f for _rid, f, _text in parts if f}.values())
        if all(f for _rid, f, _text in parts):
            found = ideaseed._order(found)
            _stand_text(it, ideaseed._text(view, found), found)
            if len(found) == 1:
                _stand(it, found[0])
        else:
            _stand_raw(it)
            it["state"] = "ready" if plain else "write"
            it.update({"talk": talk} if talk else {})
        return [it]
    out, at = [], {}
    for rid, found, text in parts:
        u = memounits.uid(found[0], found[2].key) if found else ""
        if u in at:                     # 녹음과 그 녹음으로 쓴 주제를 함께 골랐다 — 같은 글이다
            at[u]["rids"] = at[u]["rids"] or [r for r in [rid] if r]
            continue
        it = _item(len(out) + 1, [rid] if rid else [], [] if rid else [u], repo)
        out.append(it)
        if found:
            _stand(it, found)
            at[u] = it
            if text:
                it.update(title=text[0], body=text[1], edited=True)
        else:
            _stand_raw(it)
            it["state"] = "ready" if plain else "write"
    return out


def start(picks, many, who, repo="") -> str:
    """고른 것을 묶음 하나로 적고, 글이 없는 녹음이 있으면 세션을 하나 띄워 묶음의 id 를 준다. 같은 것을 다시 고르면 안 끝난 묶음의 id 다 — 답을
    잃고 다시 눌러도 세션이 둘이 안 된다. 못 띄우면 `tidy.NoTidy` 이고 남는 것이 없다."""
    if many not in MANY:
        raise ValueError("many")
    picks = list(dict.fromkeys(picks))
    if not picks:
        raise tidy.NoTidy("none", "고른 것이 없다")
    if len(picks) > PICK_MAX:
        raise tidy.NoTidy("many", f"한 번에 {PICK_MAX}건까지 만든다. 지금 {len(picks)}건이다")
    with _launching():
        every = _every()
        for b in every:
            if set(b["picks"]) == set(picks) and (b["many"] == many or len(picks) == 1) and left(b):
                return b["id"]
        with thoughts.material_lock():          # 재료를 읽고 묶음을 적는 사이에 그 녹음이 지워지지 않게
            b = _record(picks, many, repo, every)
        todo = _writing(b)
        if todo:
            try:
                mid = _launch(b, todo, who)
            except BaseException:
                _drop(b["id"])
                raise
            _landed(b["id"], mid)
        return b["id"]


def _record(picks, many, repo, every):
    """고른 것으로 묶음을 지어 적는다. 세션보다 먼저다 — 띄우다 콘솔이 죽어도 다시 누르면 그 메모를 찾는다(`_by_once`)."""
    try:
        view = _view()
    except (went.Broken, sqlite3.Error, OSError) as e:
        raise tidy.NoTidy("launch", "이음 기록을 읽지 못했다") from e
    got = [g for g in (_usable(view, p) for p in picks) if g is not None]
    if not got:
        raise tidy.NoTidy("none", "고른 것이 모두 이미 이슈이거나 글이 없다")
    gone = len(picks) - len(got)
    try:
        got, many, talk = _onward(view, got, picks, many, every)
    except (went.Broken, sqlite3.Error, OSError) as e:
        raise tidy.NoTidy("launch", "이음 기록을 읽지 못했다") from e
    now = time.time()
    b = {"v": 1, "id": time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-" + secrets.token_hex(3), "at": int(now), "many": many,
         "picks": picks, "n": 0, "gone": gone, "mid": "", "tries": 0, "said": "", "late": [], "ats": _ats(got),
         "items": _items(view, got, many, repo, every, talk), "rounds": []}
    b.update(n=len(b["items"]), tries=int(bool(_writing(b))))
    _write(b)
    return b


def _ats(got):
    """{녹음: 녹음한 때} — 쓰는 사이 지운 녹음의 시각도 짝짓기가 알아야 한다."""
    metas = ((rid, thoughts.load_meta(rid)) for rid, _found in got if rid)
    return {rid: meta["at"] for rid, meta in metas if meta}


# ── 세션 ────────────────────────────────────────────────────────────────────


def _once(b):
    return f"{b['id']}.{b['tries']}"


def _by_once(b):
    """이번 차례에 만든 메모, 없으면 빈 글."""
    return next((m["id"] for m in memos.list_memos() if m.get("once") == _once(b)), "") if b["tries"] else ""


def _stuff(b, it):
    """건의 글을 쓸 재료 — 남아 있는 녹음, 하나로 묶는 건이면 고른 주제도. 주제 하나뿐이면 그 글이 재료이자 결과라 쓸 것이 없다."""
    rids = [meta["id"] for meta, _text in tidy.material(it["rids"], ())[0]]
    tops = it["tops"] if b["many"] == "one" or not rids else []
    return rids + tops if rids or len(tops) > 1 else []


def _launch(b, todo, who, over=()):
    each, ids = len(todo) > 1, [i for it in todo for i in _stuff(b, it)]
    talk = "" if each else todo[0].get("talk", "")          # 더하는 것은 묶음을 적을 때 끝났다. 여기서 또 풀면 건에 없는 재료가 글에 든다
    return tidy.start(ids, who, _once(b), one=not each, each=each, batch=b["id"], over=over, widen=(lambda ids: (ids, talk)) if talk in ids else None)


def _landed(bid, mid):
    """세션이 떴다. 뜨는 사이에 「받아쓴 그대로」를 눌렀으면 기다리는 건이 없으니 그 세션을 거둔다."""
    with contextlib.suppress(LookupError, Broken), changing(bid) as b:
        if _writing(b):
            b["mid"] = mid
        elif tidy.void(mid) == "busy":
            b["late"].append(mid)


def rewrite(bid, who, same=None) -> bool:
    """안 만들고 안 뺀 건의 녹음으로 글을 새로 쓴다. 지금 글은 새 글이 온 뒤에 바뀐다. 못 띄우면 `tidy.NoTidy` 이고 글은 그대로다. `same(기록)` 은 사람이 본
    그대로인가다 — 거짓이면 안 쓰고 False 를 준다. 그새 다른 창에서 고친 글을 말없이 버리지 않는다."""
    with _launching():
        with changing(bid) as b:
            if running(bid) or _writing(b):
                raise tidy.NoTidy("busy", "만드는 중이거나 글을 쓰는 중이다")
            if same is not None and not same(b):
                return False
            todo = [it for it in left(b) if _stuff(b, it)]
            if not todo:
                raise tidy.NoTidy("none", "다시 쓸 녹음이 없다")
            try:
                view = _view()
            except (went.Broken, sqlite3.Error, OSError) as e:
                raise tidy.NoTidy("launch", "이음 기록을 읽지 못했다") from e
            over = [u for it in todo for u in it["uids"] if u not in _stuff(b, it) and _free_uid(view, u)]
            b.update(tries=b["tries"] + 1, mid="", said="")
            for it in todo:
                it["state"] = "write"
        try:
            mid = _launch(b, todo, who, over)
        except BaseException:
            with contextlib.suppress(LookupError, Broken), changing(bid) as now:
                _freeze(now, "")
            raise
        _landed(bid, mid)
        return True


# ── 짝짓기 ──────────────────────────────────────────────────────────────────


def _minute(at):
    t = time.localtime(at)
    return t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min


def pair(rids, units, ats=None) -> dict[str, str]:
    """{녹음: 그 녹음의 절}. `rids` 는 세션에 준 차례, `ats` 는 {녹음: 때}이고 없는 것은 녹음에서 읽는다. 수가 같고 어긋나는 시각이 없으면
    차례로, 아니면 시각이 하나로 맞는 것만 짝짓는다. 한 녹음에 절이 둘이면 어느 쪽도 그 녹음의 글 전부가 아니라 안 짝짓는다. 어느 녹음의
    것인지 모르는 절이 남아도 아무것도 안 짝짓는다 — 짝지은 녹음에서 떨어져 나온 글이면 그 말이 이슈에도 소리에도 안 남는다."""
    units = [u for u in units if u.kind != "todo"]
    when = {}
    for rid in rids:
        at = (ats or {}).get(rid)
        if at is None:
            at = (thoughts.load_meta(rid) or {}).get("at")
        when[rid] = None if at is None else _minute(at)
    # 절에 다른 녹음의 시각이 섞였으면 둘을 합친 것일 수 있다 — 제 시각만 적혔거나 아무것도 안 적힌 것만 어긋나지 않는 것이다
    if len(units) == len(rids) and all(set(u.times) <= {when[rid]} for rid, u in zip(rids, units)):
        return {rid: u.key for rid, u in zip(rids, units)}
    claims = {}
    for u in units:
        mine = {rid for rid in rids if when[rid] in u.times}
        others = set(u.times) - {when[rid] for rid in mine}
        if not mine:
            return {}
        for rid in mine:
            claims.setdefault(rid, []).append(u.key if len(mine) == 1 and not others else None)
    return {rid: keys[0] for rid, keys in claims.items() if len(keys) == 1 and keys[0] is not None}


# ── 지금으로 맞추기 ─────────────────────────────────────────────────────────


def _freeze(b, said):
    """글을 그만 기다린다. 건은 든 글 그대로 선다 — 처음이면 받아쓴 글이고, 다시 쓰던 것이면 앞의 글이다."""
    for it in _writing(b):
        it["state"] = "ready"
    b.update(mid="", said=said)


def _adopt(b, mid):
    """다 써진 메모의 글을 건에 옮긴다. 짝은 여기서 한 번만 정한다. 이음 기록을 먼저 적는다 — 그 뒤에 죽으면 다음에 같은 답으로 다시 한다."""
    meta = memos.load_meta(mid)
    units = [u for u in went.of_memo(mid) if u.kind != "todo"]
    todo, view = _writing(b), _view()
    handed = view.handed(mid)
    if not units:
        tidy.void(mid, late=True)       # 할 일 줄만 있으면 그것이 갈 곳 없는 주제로 남는다
        return _freeze(b, EMPTY)
    if meta.get("each"):
        keys, by = pair(meta["each"], units, b["ats"]), {u.key: u for u in units}
        got = {it["no"]: [by[keys[it["rids"][0]]]] for it in todo if len(it["rids"]) == 1 and it["rids"][0] in keys}
    else:
        got = {todo[0]["no"]: units} if len(todo) == 1 else {}
    used = {u.key for part in got.values() for u in part}
    spare = [went.row(mid, meta, u, "off", by=went.AUTO) for u in units if u.key not in used and view.of(mid, u) is None]
    if spare:                           # 그 글의 내용은 받아쓴 건에 있다. 그 건이 이슈가 되기 전에는 정해진 것이 아니다
        went.add(spare)
    missed = [it for it in todo if it["no"] not in got]
    old = [(u, f) for it in missed for u in it["uids"] if (f := went.find(u))]
    if back := [u for u, f in old if (view.of(f[0], f[2]) or {}).get("into") == mid]:
        went.undo(uids=back)            # 새 메모로 넘어간 것으로 적혔지만 이 건은 앞의 글로 선다
    for it in todo:
        part = [(mid, meta, u) for u in got.get(it["no"], ())]
        if part:                        # 세션이 읽은 것은 띄울 때의 글이다
            it["moved"] = it.get("moved", False) or any(it.get("read", {}).get(u) != v for u, v in handed.items() if u in it["tops"])
            it.setdefault("read", {}).update((u, v) for u, v in handed.items() if u in it["tops"])
        if len(part) == 1:
            _stand(it, part[0])
        elif part:
            _stand_text(it, ideaseed._text(view, part), part)
    _freeze(b, UNSURE.format(n=len(missed)) if missed else "")


def _reap(b):
    """멈추지 못해 두고 온 메모 가운데 이제 끝난 것을 버린다. 다 써졌어도 버린다 — 그 글은 이 묶음에 안 들어온다."""
    for mid in list(b["late"]):
        state = tidy.memo_state(mid)
        if state is None and not os.path.isdir(os.path.join(memos.MEMOS_DIR, mid)):
            b["late"].remove(mid)
        elif state is not None and state["state"] != "run" and tidy.void(mid, late=True) == "gone":
            b["late"].remove(mid)


def _filed(view, it):
    """다른 길로 만들어진 이 건의 이슈 번호, 없으면 0."""
    if it["uids"]:
        if it["key"]:
            gone = [view.of(it["mid"], memounits.Unit(it["key"], "topic", "", "", (), -1))]
        else:
            gone = [found and view.of(found[0], found[2]) for found in map(went.find, it["uids"])]
        made = {g["issue"]["id"] if g and g["act"] == "issue" else 0 for g in gone}
        if len(made) == 1 and 0 not in made and not (it["raw"] and it["rids"]):
            return made.pop()
    if it["tops"] or not it["rids"]:
        return 0
    if len(it["rids"]) == 1:
        got = view.solo(it["rids"][0])
        return got["id"] if got else 0
    for r in reversed(view.rows_of(it["rids"][0])):         # 새 이슈 창은 받아쓴 녹음 여럿을 메모 하나로 적는다
        meta = memos.load_meta(r["mid"]) if "rid" not in r else None
        if meta and meta.get("one") and not meta.get("units") and set(meta.get("recs") or ()) == set(it["rids"]):
            return r["issue"]
    return 0


def _settle(b, mid):
    """쓰는 메모 `mid` 를 보고 묶음을 맞춘다."""
    state = tidy.memo_state(mid)
    if state is None:
        if os.path.isdir(os.path.join(memos.MEMOS_DIR, mid)):       # 세션이 메타를 고쳐 쓰는 중이다
            return None
        return _freeze(b, DELETED)
    if state["state"] == "done":
        return _adopt(b, mid)
    if state["state"] == "fail":
        return _quit(b, mid, FAILED)
    return None


def _quit(b, mid, said):
    """세션을 거두고 그만 기다린다. 거두는 사이 다 써졌으면 그 글을 쓴다."""
    word = tidy.void(mid)
    if word == "done":
        return _adopt(b, mid)
    if word == "busy":
        b["late"].append(mid)
    return _freeze(b, said)


def _fold(b, view=None):
    """기록을 지금으로 맞춘다. `changing` 안에서만 부른다."""
    _reap(b)
    with contextlib.suppress(went.Broken, sqlite3.Error, OSError):      # 이음 기록을 못 읽으면 다음에 다시 한다
        view = view or _view()
        for it in b["items"]:
            if not it["issue"] and (iid := _filed(view, it)):
                it.update(issue=iid, state="ready", why="")
        if b["mid"] or _writing(b):
            starting = _held(os.path.join(_dir(), "start.lock"))        # 띄우는 중이면 진 것이 아니다
            b["mid"] = mid = b["mid"] or _by_once(b)
            if mid and not (starting and (tidy.memo_state(mid) or {}).get("state") == "fail"):
                _settle(b, mid)
            elif not mid and not starting:
                _freeze(b, NOT_UP)


def refresh(bid, view=None) -> dict | None:
    """기록을 지금으로 맞춰 준다 — 써진 글을 옮기고, 진 세션을 거두고, 다른 길로 생긴 이슈의 번호를 채운다. 없으면 None."""
    b = load(bid)
    if b is None or not (left(b) or b["mid"] or b["late"] or _writing(b)):
        return b
    try:
        with changing(bid) as b:
            _fold(b, view)
        return b
    except (LookupError, Broken):
        return None


def raw(bid) -> dict | None:
    """「기다리지 않고 받아쓴 그대로」. 다시 쓰던 건은 앞의 글로 돌아간다. 그새 다 써졌으면 그 글을 쓰고, 아니면 세션을 멈추고 든 글로 굳힌다. 멈추지 못한 메모는 `late` 에 적어
    두었다가 끝난 뒤 버린다 — 도는 채로 폴더를 지우면 세션이 메타 없는 폴더를 되살려, 그 녹음이 영영 정리 중인 것으로 남는다."""
    try:
        with changing(bid) as b:
            if not running(bid):
                _fold(b)
                if _writing(b):
                    mid = b["mid"] or _by_once(b)
                    _quit(b, mid, "") if mid else _freeze(b, "")
        return b
    except (LookupError, Broken):
        return None
    except (went.Broken, sqlite3.Error, OSError):       # 그새 다 써졌는데 이음 기록을 못 읽었다 — 다음에 읽히면 옮긴다
        return load(bid)


def mark(it) -> str:
    """건의 글의 요약값 — 창이 고치기 시작한 글이 지금도 그 글인지 견준다."""
    return hashlib.sha256(json.dumps([it["title"], it["body"]]).encode()).hexdigest()[:16]


def edit(bid, no, *, title=None, body=None, repo=None, fill=False, out=None, was="") -> bool:
    """건 하나를 고친다. 이슈가 된 건, 만드는 중인 묶음, 빈 제목은 못 고치고 글을 기다리는 건의 글도 못 고친다(곧 바뀐다). `fill` 이면
    저장소를 안 고른 나머지에도 적는다. `was` 는 고치기 시작한 글의 `mark` 다 — 그새 다른 창이 고쳤으면 덮지 않는다. 고쳤거나 이미 그러면 True."""
    title = None if title is None else " ".join(title.split())
    try:
        with changing(bid, firm=out is False) as b:     # 도로 넣으면 그 녹음을 다시 잡는다
            it = next((it for it in b["items"] if it["no"] == no), None)
            text = {k: v for k, v in (("title", title), ("body", body)) if v is not None}
            if it is None or it["issue"] or running(bid) or title == "" or text and it["state"] == "write":
                return False
            if any(it[k] != v for k, v in text.items()):
                if was and was != mark(it):
                    return False
                it.update(text, edited=True)
            if out is not None:
                it["out"] = bool(out)
            if repo is not None:
                it["repo"] = repo
                for other in b["items"] if fill else ():
                    if not other["issue"] and other["repo"] == "":
                        other["repo"] = repo
            return True
    except (LookupError, Broken):
        return False


# ── 여럿을 훑기 ─────────────────────────────────────────────────────────────


def of(ids) -> dict:
    """{녹음이나 주제: {"bid", "n", "state"}} — 그것이 남은 건으로 든 가장 최근 묶음. `n` 은 그 묶음의 남은 건, `state` 는 하나라도 글을 기다리면
    `write`."""
    ids, out = set(ids), {}
    for b in _every():
        rest = left(b)
        said = {"bid": b["id"], "n": len(rest), "state": "write" if any(it["state"] == "write" for it in rest) else "ready"}
        for it in rest:
            for i in ids & {*it["rids"], *it["tops"], *it["uids"]}:
                out.setdefault(i, said)
    return out


def open_rids(but="") -> set:
    """안 끝난 다른 묶음의 남은 건에 든 녹음. 못 읽는 묶음이 하나라도 있으면 `Broken` 이다 — 거기 든 녹음을 모른 채 지우지 않는다."""
    return {rid for b in _every(strict=True) if b["id"] != but for it in left(b) for rid in it["rids"]}


def _pending(b, state_of=None):
    """화면을 안 열어도 맞출 것이 있나(`state_of` 는 이미 잰 `tidy.memo_state`). 진 세션은 `tidy.sweep` 이 알린 뒤에 거둔다 — 먼저 거두면 아무도 모른다."""
    if b["late"] or not b["mid"]:
        return bool(b["late"] or _writing(b))
    state = (state_of or tidy.memo_state)(b["mid"])
    return state is None or state["state"] == "done" or state["state"] == "fail" and (memos.load_meta(b["mid"]) or {}).get("told") != 0


def expire(now) -> int:
    """5분 일 — 아무도 안 보는 사이 써진 글을 옮기고 두고 온 메모를 버린 뒤, 다 끝난 지 14일 된 묶음을 지운다. 지운 수."""
    count = 0
    for b in _every():
        if _pending(b):
            b = refresh(b["id"])
        with contextlib.suppress(OSError):
            if b and os.path.getmtime(_path(b["id"])) + KEEP_S <= now and not running(b["id"]):
                count += _drop(b["id"], lambda b: not left(b) and not b["late"])
    return count
