"""묶음(`ideabatch`)을 한 번에 이슈로 만들고, 사람이 결과를 본 뒤 그 녹음을 지운다(이슈 #20897 판 2,
`specs/2027-01-01-ideas-batch-20897-design.md` 4.3·4.4·4.6).

되돌릴 수 없는 것이 둘이라 그것만 지키면 된다. 이슈가 둘이 되지 않게: 이슈의 출처 칸이 묶음과 건의 번호를 이슈와 한 거래로 들고 있어, 만든
뒤 어디서 죽었든 그 칸이 이긴다(`_had`). 이슈가 안 된 소리를 지우지 않게: 지울 잣대는 `thoughtclean` 하나고 지우기 바로 앞에서 다시 잰다.
여기서 하는 일은 그 앞에서 더 빼는 것뿐이다.

만드는 동안 `<id>.run` 을 쥔다. 콘솔이 죽으면 저절로 풀리므로, 끝(`end`)이 없는 회차인데 쥔 데가 없으면 끊긴 것이다. 묶음 잠금은 기록을 고칠
때만 잠깐 쥐고 이슈를 만들거나 세션을 띄우는 동안에는 안 쥔다. 5분 일(`sweep`)은 콘솔과 다른 프로세스에서 돈다 — 나누는 것은 파일뿐이다.

녹음의 글은 로그와 예외 글에 싣지 않는다."""
import contextlib
import fcntl
import math
import sqlite3
import sys
import threading
import time

import defaults
import ideabatch
import ideaseed
import manylaunch
import memos
import memounits
import newissue
import thoughtclean
import thoughts
import tidy
import tracker
import went
from ideabatch import running

_later = threading.Timer        # 시험이 갈아 끼운다
_UNREAD = (went.Broken, ideabatch.Broken, sqlite3.Error, OSError)
STOPPED = "만들다 멈췄다({0})"
PARTLY = "재료 가운데 이미 이슈 #{0} 로 만든 것이 있다"
SEED_LINE = "살펴보던 이슈 글에서 왔다"
NOT_READ = "기록을 읽지 못해 지우지 않았다"
UNSAID = ("", "mine")           # 아직 어떻게 됐는지 모르는 세션의 말. 뒤의 것은 띄우려고 이슈를 잡아 둔 때다
WAITS = "앞서 쓰던 글이 멈추거나 이슈로 간 기록이 적힌 뒤에 지운다"


def _log(what, bid, e):
    print(f"[meetings] {what} — {bid} ({type(e).__name__})", file=sys.stderr, flush=True)


# ── 읽기 ────────────────────────────────────────────────────────────────────


def _item(b, no):
    return next((it for it in b["items"] if it["no"] == no), None) if b else None


def _had(conn, b, it, window=False):
    """이 건으로 만든 이슈의 지금 번호, 없으면 0. 다른 길로 만들어진 이슈는 여기 안 걸린다. `window` 면 새 이슈 창에서 만든 것이다."""
    row = tracker.row_by_source_any_kind(conn, ideabatch.source(b["id"], it["no"], window))
    return tracker.forward_sealed(conn, row["id"]) if row else 0


def _born(conn, b, it):
    """묶음에서든 새 이슈 창에서든 이 건으로 만든 이슈."""
    return _had(conn, b, it) or _had(conn, b, it, window=True)


def _ours(conn, b, it):
    return bool(it["issue"]) and _had(conn, b, it) == tracker.forward_sealed(conn, it["issue"])


def _read(it, u):
    """건의 글을 지은 때의 그 절의 요약값. 모르면 빈 글 — 요약값을 적기 전의 기록이다."""
    return it.get("read", {}).get(u, "")


def _sure(it):
    """(이 건의 재료인 녹음, 그 가운데 확실한 것) — 고른 녹음과, 고른 주제의 것. 고른 뒤 글이 달라진 주제는 뺀다: 새 글에는 이슈에 없는 다른 녹음의 말이
    들었을 수 있다."""
    tops = [f for u in it["tops"] if (f := went.find(u)) is not None and memounits.stamp(f[2]) == _read(it, u)]
    return ([*dict.fromkeys([*it["rids"], *(r for _mid, meta, u in tops for r in went.rids(meta, u))])],
            [*dict.fromkeys([*it["rids"], *(r for f in tops for r in went.sure(*f))])])


# ── 이음 ────────────────────────────────────────────────────────────────────


def _others(view, it):
    """그 건의 녹음만으로 쓴 다른 이슈 글의 안 간 주제. 같은 말이 이 이슈에 들어갔으니 따로 할 거리로 남기지 않는다. 다른 녹음의 말이 섞였을 수
    있으면(`went.pins` 의 둘째) 두고, 주제로 고른 건은 그 녹음을 통째로 담은 것이 아니라 안 본다."""
    mine, seen = set(it["rids"]), {}
    for rid in it["rids"]:
        seen.update(dict.fromkeys(m["mid"] for m in (thoughts.load_meta(rid) or {"memos": []})["memos"]))
    for mid in seen:
        meta = memos.load_meta(mid)
        if not meta or not (meta.get("one") or meta.get("each")):
            continue
        units = went.of_memo(mid)
        units = [u for u in units if u.kind != "todo"] or units
        for unit, (sure, vague) in zip(units, went.pins(mid, meta, units)):
            if sure and not vague and set(sure) <= mine and ideabatch._free(view, mid, unit):
                yield mid, meta, unit


def _rows(view, b, it, iid):
    """이 건이 이슈가 됐다는 줄들. 짝은 묶음이 이미 정했으므로 절의 시각으로 녹음을 다시 어림하지 않는다. 사람이 고른 주제만 제 줄 그대로다."""
    rids, sure = _sure(it)
    solo = {"solo": len(it["rids"]) == 1 and (not it["tops"] or b["many"] == "each")}
    rows = []
    for u in it["uids"]:
        if (found := went.find(u)) is not None:
            row = went.row(*found, "issue", issue=iid)
            if row["read"] != _read(it, u):         # 이슈에 간 것은 앞의 글이다
                row.update(read=_read(it, u), sure=[])
            if u not in it["tops"]:
                row.update(rids=rids, sure=sure, **solo)
            elif len(it["rids"]) + len(it["tops"]) > 1:
                row.update(solo)
            if it["rids"]:                          # 건의 글은 고른 녹음의 글 전부다
                row["whole"] = it["rids"]
            rows.append(row)
    told = set() if it["raw"] else {rid for r in rows for rid in r["sure"]}
    # 받아쓴 그대로면 녹음이 저마다 간 것이고, 그새 다시 정리해 절이 없어졌어도 녹음은 간 것이다
    rows += [{"rid": rid, "act": "issue", "issue": iid, **solo} for rid in it["rids"] if rid not in told]
    return rows + [{**went.row(*found, "issue", issue=iid), **solo} for found in _others(view, it)]


def _name(row):
    return ("", row["rid"]) if "rid" in row else (row["mid"], row["key"])


def _link(b, it, iid):
    """이음을 적는다. 되풀이해도 같다 — 이미 적힌 줄은 더하지 않는다. 못 적으면 올린다. 건의 글이 바뀐 적이 있고 이슈에 지금 글이 없으면 앞의 글로
    만든 것일 수 있다 — 무엇을 읽은 글인지 모르는 것으로 적는다."""
    if it.get("moved") and not went.is_in(memounits.Unit("", "topic", it["title"], it["body"], (), -1), ideaseed.text_of(iid)):
        it = {**it, "read": {}}
    view = ideabatch._view()
    have, fresh = {_name(r) for r in view.from_issue(iid)}, {}
    for r in _rows(view, b, it, iid):
        if _name(r) not in have:
            fresh.setdefault(_name(r), r)
    if fresh:
        went.add(list(fresh.values()))
    return True


def _twins(b, it):
    """같은 것으로 만드는 다른 묶음의 건들."""
    def key(x):
        return set(x["rids"]), set(x["tops"])
    for o in ideabatch._every():
        for x in o["items"] if o["id"] != b["id"] else ():
            reads = [(_read(it, u), _read(x, u)) for u in it["tops"]]
            if key(x) == key(it) and not any(p and q and p != q for p, q in reads):     # 그새 글이 달라진 주제는 다른 것이다
                yield o, x


def _refusal(b, it):
    """지금 만들면 안 되는 까닭 — 이미 이슈면 `issue` 를 함께 준다. 만들어도 되면 None. 이음 기록을 못 읽으면 둘이 될지 알 수 없어 안 만든다. 만들기와 한
    잠금 안에서 부른다: 부른 쪽이 건을 읽은 뒤에 새 이슈 창이 먼저 만들었을 수 있어 여기서 다시 읽는다."""
    now = _item(ideabatch.load(b["id"]), it["no"])
    if now is None:
        return {"why": ideaseed.BROKEN}
    try:
        view = ideabatch._view()
        with contextlib.closing(tracker.connect()) as conn:         # 만들고 죽어 이음이 아직 없는 이슈
            iid = now["issue"] or ideabatch._filed(view, it) or next(filter(None, (_born(conn, *x) for x in [(b, it), *_twins(b, it)])), 0)
    except _UNREAD:
        return {"why": ideaseed.BROKEN}
    if iid:
        return {"why": f"이미 이슈 #{iid} 로 만든 것이 있다", "issue": iid}
    for u in it["uids"]:
        if it["key"]:
            mid, unit = it["mid"], memounits.Unit(it["key"], "topic", "", "", (), -1)
        elif (found := went.find(u)) is not None:
            mid, _meta, unit = found
        else:
            continue
        gone = view.of(mid, unit)
        if gone is not None:
            return {"why": PARTLY.format(gone["issue"]["id"]) if gone["act"] == "issue" else ideaseed.ASIDE}
        if not ideabatch._free(view, mid, unit):
            return {"why": ideaseed.BUNDLING}
    return None


# ── 만들기 ──────────────────────────────────────────────────────────────────


def _seize(bid):
    """실행 잠금을 쥔 파일, 누가 쥐었거나 없는 묶음이면 None. 쥔 데가 있나 묻는 쪽(`running`)도 잠깐 잡으므로 몇 번 다시 해 본다."""
    if ideabatch.load(bid) is None:
        return None
    f = open(ideabatch._path(bid, ".run"), "a")      # noqa: SIM115 — 스레드가 끝날 때까지 쥔다
    for _ in range(10):
        with contextlib.suppress(BlockingIOError):
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        time.sleep(0.02)
    f.close()
    return None


def go(bid, nos, launch, same=None) -> bool | None:
    """뒤에서 만들기 시작한다. 이미 돌거나 없는 묶음이면 False. 사람의 요청 안에서 부른다 — 그 출처를 스레드가 이어받는다. `same(기록)` 은 사람이
    읽은 그대로인가다. 실행 잠금을 쥔 뒤에 물어 거짓이면 안 만들고 None 을 준다 — 쥔 뒤로는 글을 못 고치니, 묻고 만드는 사이에 바뀌지 않는다."""
    run = _seize(bid)
    if run is None:
        return False
    if same is not None:
        fine = False
        try:
            with ideabatch.changing(bid) as b:      # 쥐기 바로 앞에 시작한 고침이 다 적힌 뒤에 읽는다
                fine = same(b)
        except (LookupError, ideabatch.Broken):
            pass
        finally:
            if not fine:
                run.close()
        if not fine:
            return None
    src = tracker.src_carry()

    def body():
        with run:
            tracker.src_put(src)
            _work(bid, nos, launch)
    try:
        with tracker.manual_launch():
            threading.Thread(target=tracker.carry_manual(body), name=f"idea-make-{bid}", daemon=True).start()
    except BaseException:
        run.close()
        raise
    return True


def work(bid, nos, launch) -> None:
    """`go` 의 몸통을 이 스레드에서."""
    run = _seize(bid)
    if run is not None:
        with run:
            _work(bid, nos, launch)


def _work(bid, nos, launch):
    """실행 잠금을 쥔 채 만들고 띄운다. 출처를 먼저 심는다 — 안 심으면 사람이 만든 것이 아니게 되고 나머지 세션이 대기열에 안 선다."""
    tracker.set_src("web", newissue.SRC_DETAIL)
    try:
        conn = tracker.connect()
        try:
            _mend(conn, bid)
            with ideabatch.changing(bid) as b:
                nos = [it["no"] for it in b["items"] if it["no"] in set(nos)]
                at = len(b["rounds"])
                b["rounds"].append({"nos": nos, "launch": bool(launch), "at": int(time.time()), "end": 0, "cut": False, "made": [], "rids": [],
                                    "due": 0, "kept": False, "done": [], "stay": []})
                for it in b["items"]:
                    if it["no"] in nos and not it["issue"]:
                        it["why"] = ""
            for no in nos:
                _make(conn, bid, no, launch)
            if launch:
                _launch(conn, bid, nos)
            with ideabatch.changing(bid) as b:
                _close(conn, b, b["rounds"][at])
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 예외 글에 본문이 섞일 수 있어 갈래 이름만 남긴다. 만든 것은 출처 칸에서 다시 찾는다
        _log("묶음을 만들다 멈췄다", bid, e)
        with contextlib.suppress(Exception), ideabatch.changing(bid) as b:
            for it in b["items"]:
                if it["no"] in nos and not (it["issue"] or it["out"] or it["why"]):
                    it["why"] = STOPPED.format(type(e).__name__)
    finally:
        tracker.clear_src()


def _make(conn, bid, no, launch):
    """한 건. 진 까닭은 그 건에 적고 다음 건을 막지 않는다. 기록을 못 적으면 올린다 — 더 만들지 않는다."""
    b = ideabatch.load(bid)
    it = _item(b, no)
    if it is None or it["issue"] or it["out"] or it["state"] != "ready":
        return
    try:
        iid, why, loose = _file(conn, b, it, launch)
    except Exception as e:  # noqa: BLE001 — 한 건의 예외가 남은 건을 막지 않는다
        _log(f"{no}번째 건을 만들다 멈췄다", bid, e)
        iid, why, loose = 0, STOPPED.format(type(e).__name__), True
        with contextlib.suppress(sqlite3.Error):
            conn.rollback()             # 안 그러면 아직 안 적힌 이슈가 제 눈에만 보인다
            iid = _born(conn, b, it)
    with ideabatch.changing(bid) as b:
        _number(_item(b, no), iid, loose, why)


def _number(it, iid, loose, why=""):
    """만든 번호를 건에 적는다. 그새 다른 쪽이 적은 번호는 안 바꾼다 — 못 만든 쪽이 0 으로 덮으면 다음 누름이 또 만든다."""
    if it["issue"] in (0, iid):
        it.update(issue=iid, why="" if iid else why, loose=bool(iid and loose))


def _file(conn, b, it, launch):
    """(번호, 까닭, 이음을 못 적었나)."""
    if iid := _born(conn, b, it):
        return iid, "", not _tried(b, it, iid)
    got = newissue.file(conn, title=it["title"], body=it["body"], repo=it["repo"], launches=bool(launch and it["repo"]),
                        src_detail=newissue.SRC_DETAIL, before=lambda: _refusal(b, it), after=lambda iid: _link(b, it, iid), dedup=False,
                        source=ideabatch.source(b["id"], it["no"]))
    if got.iid is None and got.got and (iid := got.got.get("issue")):
        return iid, "", _born(conn, b, it) == iid and not _tried(b, it, iid)
    return got.iid or 0, got.why, got.warned


def _tried(b, it, iid):
    """이음을 적어 본다. 적혔으면 참."""
    try:
        return _link(b, it, iid)
    except _UNREAD as e:
        _log("이슈로 간 기록을 못 적었다", b["id"], e)
        return False


def _launch(conn, bid, nos):
    """이번 건 가운데 이슈가 있고 세션의 말이 아직 없는 것을 띄우거나 줄에 세운다. 말이 `mine` 이면 앞서 잡아 두고 띄우다 죽은 것이다."""
    b, by, dead = ideabatch.load(bid), {}, set()
    for it in b["items"]:
        if it["no"] in nos and it["issue"] and it["ses"] in UNSAID:
            by.setdefault(it["issue"], []).append(it["no"])
            if it["ses"]:
                dead.add(it["issue"])

    def told(iid, word, why):
        try:
            with ideabatch.changing(bid) as b:
                for no in by[iid]:
                    _item(b, no).update(ses=word, why=why)
        except Exception as e:  # noqa: BLE001 — 여기서 나가면 남은 건이 줄에 안 선다
            _log("세션의 말을 못 적었다", bid, e)
    if not by:
        return
    try:
        manylaunch.start(conn, list(by), b["n"], told, took=lambda iid: told(iid, "mine", ""), mine=dead)
    except Exception as e:  # noqa: BLE001 — 이슈는 이미 있다. 말이 없는 건은 다시 누르면 띄운다
        _log("세션을 띄우다 멈췄다", bid, e)


def _close(conn, b, r, cut=False):
    """회차를 닫는다. `made` 는 이 묶음이 새로 만든 건이고 지울 것을 세는 것도 그것뿐이다 — 다른 길로 이미 이슈였던 것은 사람이 지운다."""
    before = {no for o in b["rounds"] for no in o["made"]}
    made = [it for it in b["items"] if it["no"] in r["nos"] and it["no"] not in before and _ours(conn, b, it)]
    # 통화는 저절로 안 지우니 지울 것으로 세지도 않는다 — 소리가 없고, `thoughtclean.pile` 도 집지 않는다(이슈 #20896)
    r.update(end=int(time.time()), cut=cut, made=[it["no"] for it in made],
             rids=[rid for rid in dict.fromkeys(rid for it in made for rid in _sure(it)[1]) if not thoughts.is_call(thoughts.load_meta(rid) or {})])


def _torn(b):
    """마저 할 것이 있나 — 끊긴 회차나 못 적은 이음."""
    return any(it.get("loose") for it in b["items"]) or any(not r["end"] for r in b["rounds"]) and not running(b["id"])


def _mend(conn, bid):
    """끊긴 회차를 닫고 못 적은 이음을 마저 적는다. 실행 잠금을 쥐고 부른다. 번호를 못 적고 죽은 이슈를 여기서 찾아 두어야, 다시 누르지 않고
    같은 녹음을 새로 골라도 둘이 되지 않는다."""
    b = ideabatch.load(bid)
    if b is None or not (any(it.get("loose") for it in b["items"]) or any(not r["end"] for r in b["rounds"])):
        return
    with ideabatch.changing(bid) as b:
        dead = [r for r in b["rounds"] if not r["end"]]
        for it in b["items"]:
            if not it["issue"] and any(it["no"] in r["nos"] for r in dead) and (iid := _born(conn, b, it)):
                it.update(issue=iid, state="ready", why="", loose=True)
            if it.get("loose"):
                it["loose"] = not _tried(b, it, it["issue"])
        for r in dead:
            _close(conn, b, r, cut=True)


def _mended(bid):
    """`_mend` 를 하고 지금 기록을 준다. 그새 만들기가 시작됐으면 그대로 둔다."""
    run = _seize(bid)
    if run is not None:
        with run, contextlib.closing(tracker.connect()) as conn:
            _mend(conn, bid)
    return ideabatch.load(bid)


# ── 지우기 ──────────────────────────────────────────────────────────────────


def _wiped(r):
    return bool(r["done"] or r["stay"])


def _open(r):
    """끝났고 지울 녹음이 있는데 아직 안 지운 회차인가."""
    return bool(r["end"] and r["rids"]) and not _wiped(r)


def _known(r):
    """사람이 결과를 본 회차 가운데 아직 안 지운 것 — 세는 중이거나 남겨 두었다."""
    return _open(r) and bool(r["due"] or r["kept"])


def _secs():
    """본 뒤 몇 초에 지우나. 0 이면 눌러야 지우고, 설정을 못 읽으면 None — 공장값으로 치면 「눌러야 지운다」를 고른 사람의 소리를 지운다."""
    try:
        with contextlib.closing(tracker.connect()) as conn:
            said = defaults.resolve_spec(conn, tidy.CLEAN_AFTER).value
    except (sqlite3.Error, OSError):
        return None
    return int(said) if said.isdigit() else 0


def seen(bid, now=None) -> dict | None:
    """사람이 끝난 결과를 봤다 — 아직 안 센 회차를 세기 시작한다. 「눌러야 지운다」면 남겨 둔 것이 된다. 지금 기록을 준다."""
    now = time.time() if now is None else now
    try:
        b = ideabatch.load(bid)
        if b is not None and _torn(b):
            _mended(bid)
        secs, fresh = _secs(), False
        if b is None or secs is None:
            return ideabatch.load(bid)
        with ideabatch.changing(bid) as b:
            for r in b["rounds"]:
                if _open(r) and not r["due"] and not r["kept"]:
                    r.update({"due": now + secs} if secs else {"kept": True})
                    fresh = bool(secs)
    except LookupError:
        return None
    except _UNREAD as e:
        _log("본 때를 못 적었다", bid, e)
        return ideabatch.load(bid)
    if fresh:
        timer = _later(secs + 0.2, _ring)
        timer.daemon = True
        with contextlib.suppress(RuntimeError):     # 못 띄우면 5분 일이 지운다
            timer.start()
    return b


def _ring():
    try:
        due()
    except Exception as e:  # noqa: BLE001 — 타이머의 예외 글에는 경로가 들 수 있다. 5분 일이 다시 한다
        _log("녹음을 못 지웠다", "타이머", e)


def keep(bid) -> bool:
    """「남겨 두기」. 이미 지웠거나 남길 것이 없으면 False — 참을 준 뒤에는 저절로 지우지 않는다."""
    try:
        with ideabatch.changing(bid, firm=True) as b:
            rounds = [r for r in b["rounds"] if _open(r)]
            for r in rounds:
                r.update(kept=True, due=0)
        return bool(rounds)
    except (LookupError, ideabatch.Broken):
        return False


def _keeping():
    """어느 묶음에서든 「남겨 두기」한 녹음 — 사람이 지우라고 하지 않는 한 다른 묶음도 저절로 안 지운다."""
    return {rid for b in ideabatch._every(strict=True) for r in b["rounds"] if _open(r) and r["kept"] for rid in r["rids"]}


def _erase(bid, want):
    """`want(회차)` 인 회차의 녹음을 지우고 (지운 것, 남긴 것)을 준다. 아직 때가 아니면 None — 두고 온 글이 안 멈췄거나 이음을 못 적었다. 기록을
    못 읽으면 올리고 아무것도 안 지운다."""
    b = ideabatch.load(bid)
    rids = {rid for r in b["rounds"] if want(r) for rid in r["rids"]} if b else set()
    if b and b["late"]:
        ideabatch.refresh(bid)
    for o in ideabatch._every():        # 이 이슈로 함께 간 것이 저쪽 기록에는 아직 안 적혔을 수 있다. 우리 잠금 앞에서 한다
        if o["id"] != bid and any(rids & set(it["rids"]) for it in ideabatch.left(o)):
            ideabatch.refresh(o["id"])
    with ideabatch.changing(bid) as b:
        rounds = [r for r in b["rounds"] if want(r)]
        nos = {no for r in rounds for no in r["made"]}
        if b["late"] or any(it["no"] in nos and it.get("loose") for it in b["items"]):
            return None
        rids = [*dict.fromkeys(rid for r in rounds for rid in r["rids"])]
        said = {rid for r in rounds if want is _known or r.get("said") for rid in r["rids"]}

        def held():
            # 이 묶음에서 뺀 건과 못 만든 건의 녹음도 남긴다 — 같은 녹음의 다른 주제가 이슈가 됐어도 그 건은 아직 아니다
            return ideabatch.open_rids(but=bid) | {rid for it in b["items"] if not it["issue"] for rid in it["rids"]} | (_keeping() - said)
        done, _left = thoughtclean.wipe(rids, held)
        gone = set(done)
        for r in rounds:
            r.update(done=[rid for rid in r["rids"] if rid in gone], stay=[rid for rid in r["rids"] if rid not in gone])
    return done, [rid for rid in rids if rid not in gone]


def wipe_now(bid) -> dict:
    """「지금 지우기」 — 남겨 둔 것과 세는 것을 바로 지운다. 그 단추를 누른 화면이 못 본 회차는 안 건드린다. `{"done": [...], "left": [...]}` 이고 못 했으면 `why` 가 까닭이다."""
    b = ideabatch.load(bid)
    rids = [*dict.fromkeys(rid for r in b["rounds"] if _known(r) for rid in r["rids"])] if b else []
    try:
        if rids and _torn(b):
            _mended(bid)
        got = _erase(bid, _known) if rids else ([], [])
        if got is None:                 # 사람이 지우라고 했다 — 때가 되면 5분 일이 지운다
            with ideabatch.changing(bid) as b:
                for r in filter(_known, b["rounds"]):
                    r.update(kept=False, due=time.time(), said=True)
            return {"done": [], "left": rids, "why": WAITS}
    except (LookupError, *_UNREAD) as e:
        _log("녹음을 못 지웠다", bid, e)
        return {"done": [], "left": rids, "why": NOT_READ}
    return {"done": got[0], "left": got[1]}


def due(now=None) -> int:
    """때가 된 녹음을 지운다 — 지운 수. 끊긴 회차와 못 적은 이음도 여기서 마저 한다. 하나가 져도 다음 묶음을 본다."""
    now, count = time.time() if now is None else now, 0

    def ripe(r):
        return _open(r) and not r["kept"] and 0 < r["due"] <= now
    for b in ideabatch._every():
        try:
            if _torn(b):
                b = _mended(b["id"]) or b
            if any(map(ripe, b["rounds"])):
                count += len((_erase(b["id"], ripe) or ((), ()))[0])
        except (LookupError, *_UNREAD) as e:
            _log("녹음을 못 지웠다", b["id"], e)
    return count


def sweep(now) -> int:
    """5분 일 `idea_batches`."""
    return due(now) + ideabatch.expire(now)


def countdown(batch, now) -> dict | None:
    """화면이 그릴 것. `state` 는 `new`(끝났고 아직 못 봤다), `count`(`left` 초 뒤에 지운다. 0 이면 곧이다), `kept`(남겨 두었다), `done`(`n` 건을
    지우고 `stay` 건은 남겼다). 셀 것이 없으면 None. 회차가 여럿이면 아직 안 끝난 쪽을 말한다."""
    rounds = [r for r in batch["rounds"] if r["end"] and r["rids"]]
    for state, part in (("count", [r for r in rounds if _open(r) and not r["kept"] and r["due"]]),
                        ("new", [r for r in rounds if _open(r) and not r["kept"]]), ("kept", [r for r in rounds if _open(r)]), ("done", rounds)):
        if part:
            key = "done" if state == "done" else "rids"
            return {"state": state, "n": len({rid for r in part for rid in r[key]}),
                    "left": max(0, math.ceil(max(r["due"] for r in part) - now)) if state == "count" else 0,
                    "stay": len({rid for r in part for rid in r["stay"]}) if state == "done" else 0}
    return None


# ── 새 이슈 창의 씨앗 `b-<묶음>-<건>` ──────────────────────────────────────


def fill(ref, bid, no):
    """살펴보던 건을 새 이슈 창에서 — `ideaseed.Door.fill` 의 답. 고친 글로 채운다."""
    b = ideabatch.load(bid)
    it = _item(b, no)
    if it is None:
        return ideaseed._no(ideaseed.GONE.format(n=1), gone=[ref])
    with contextlib.closing(tracker.connect()) as conn:
        iid = it["issue"] or _born(conn, b, it)
    got = {"issue": iid} if iid else _refusal(b, it)
    if got is not None:
        return ideaseed._filed(got["issue"], [ref]) if got.get("issue") else ideaseed._no(got["why"])
    return {"text": f"{it['title']}\n{it['body']}".rstrip(), "line": ideaseed.RAW_LINE if it["raw"] else SEED_LINE, "n": 1}


def made(bid, no, iid):
    """그 창이 이슈를 만들었다. 묶음이 만든 것이 아니라 녹음은 저절로 안 지운다."""
    b = ideabatch.load(bid)
    it = _item(b, no)
    if it is None:
        raise LookupError("못 적은 건 1")
    try:
        _link(b, it, iid)
        loose = False
    except _UNREAD:
        loose = True
    with ideabatch.changing(bid) as b:
        it = _item(b, no)
        _number(it, iid, loose)
        it.update(state="ready")
    if loose:
        raise LookupError("못 적은 건 1")
