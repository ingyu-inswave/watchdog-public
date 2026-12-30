"""lineseat — 무거운 시험 한 줄의 자리(이슈 #20701, 설계 4.2). 붙어서 기다릴 수 없는 쪽(머지 워커, 배치 작업, 발행)이 원장 `pc_run` 에
행을 두고 떠난다. 그 행의 소식을 잇고 차례를 묻고, 불리면 부른 쪽을 띄우는 것은 콘솔의 펌프(`linepump`)다.

자리는 `waiter` 가 있는 행이다 — `merge:<요청 번호>`, `job:<배치 작업 번호>`, `publish:<배치 작업 번호>`. 띄워진 쪽은 `take` 로 집은 뒤에만
돈다. 부름은 `heavyline.CALL_S` 가 지나면 남의 것이라, 집기는 조건부 UPDATE 하나다.

차례를 받을 길이 없는 자리(`blind`)는 이 머신이 비었을 때 차례 없이 돈다(`take_here`) — 펌프가 안 돌거나, 받는 PC 가 하나도 없다고 펌프가
`line` 의 `alone` 에 적은 자리다."""
import contextlib
import json
import re
import sys
import threading
import time

import heavyline
import owner
import pcrun
import pcs

BEAT_S = 30             # 도는 동안 소식 간격 — `pcs.RUN_STALE_S`(120) 보다 짧아야 한다
_WAITER = re.compile(r"(merge|job|publish):([0-9]+)")
_NOTE = "note=CASE WHEN :note='' THEN note WHEN note='' THEN :note ELSE note || ' · ' || :note END"     # `pcs.run_update` 와 같은 잇기
_START = ("state='running', beat=:now, waited=CASE WHEN started='' AND came>0 THEN MAX(0, :now-came) ELSE waited END, "
          "started=CASE WHEN started='' THEN :at ELSE started END")


def parse(waiter):
    """`merge:7` → `("merge", 7)`. 셋 밖의 글은 None."""
    m = _WAITER.fullmatch(waiter)
    return (m.group(1), int(m.group(2))) if m else None


def _write(conn, sql, now, **args):
    """원장 한 문장 → 행을 고쳤나."""
    n = conn.execute(f"UPDATE pc_run SET {sql}", {"now": int(now), "at": pcs._stamp(now), **args}).rowcount
    conn.commit()
    return n == 1


def _by_hand(line):
    """`line` 에 손 표지를 남긴 글. 자리가 처음 말한 것을 두는 `seat` 안이라 펌프가 회차마다 `line` 을 새로 써도 남는다(`linepump._ask`)."""
    got = json.loads(line)
    return json.dumps({**got, "seat": {**(got.get("seat") or {"tower": got["tower"], "remote": got["remote"]}), "hand": True}})


def by_hand(line):
    """그 행의 `line` 에 손 표지가 있나."""
    return bool(((json.loads(line) if line else {}).get("seat") or {}).get("hand"))


def stand(conn, waiter, *, repo, kind, caller, label, issue_id, now, tower, remote, came=None, sha="", hand=False, src_pc=""):
    """자리를 잡는다 → 행 id. 그 `waiter` 의 산 행(기다리거나 도는)이 있으면 그것이다 — 찾기와 세우기가 한 트랜잭션이라 둘이 함께 불러도
    자리는 하나다. `src_pc` 는 부른 작업자 PC 다(`pcs.run_begin`). `tower`·`remote` 는 그 시험이 이 머신에서, 다른 PC 에서 돌 수 있나. `came` 은 차례를 재는 온 때다(없으면 `now`).
    `hand` 는 사람이 손으로 돌린 것이라는 표지다 — 이미 선 자리에 붙어도 그 자리에 남는다. 펌프는 그런 자리를 작업이 꺼졌다고 거두지 않는다."""
    if parse(waiter) is None:
        raise ValueError(f"자리의 이름이 아니다: {waiter!r}")
    line = json.dumps({"tower": bool(tower), "remote": bool(remote), "skip": [], "gone": 0})
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT id, line FROM pc_run WHERE waiter=? AND (state='queued' OR state='running' AND beat>=?) "
                           "ORDER BY id DESC LIMIT 1", (waiter, int(now) - pcs.RUN_STALE_S)).fetchone()
        # `run_begin` 은 커밋한다 — 이 트랜잭션에 넣을 것은 그 뒤에 더하지 않는다
        rid = row["id"] if row else pcs.run_begin(conn, repo=repo, kind=kind, caller=caller, label=label, sha=sha, issue_id=issue_id,
                                                  now=now, came=came, waiter=waiter, line=_by_hand(line) if hand else line, **({"src_pc": src_pc} if src_pc else {}))
        if row and hand:
            conn.execute("UPDATE pc_run SET line=? WHERE id=?", (_by_hand(row["line"]), rid))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return rid


def _alone(row):
    return bool(row["line"] and json.loads(row["line"]).get("alone"))


def _call(row, now):
    if row["state"] == "running":
        return "running"
    if heavyline.holds({"pc": row["pc"], "called": row["called"], "running": False}, now):
        return "called"
    return "blind" if now - row["beat"] > pcrun.LINE_BLIND_S or _alone(row) else "waiting"


def seats(conn, *, prefix="", now):
    """`waiter` → 산 행, 이름이 `prefix` 로 시작하는 것만. 행의 `call` 이 지금 모습이다: `called`(PC 를 쥐었고 아직 시작 안 함), `waiting`,
    `blind`(콘솔 펌프가 `pcrun.LINE_BLIND_S` 넘게 안 돌거나 받는 PC 가 하나도 없다), `running`."""
    out = {}
    for r in conn.execute("SELECT * FROM pc_run WHERE waiter != '' AND (state='queued' OR state='running' AND beat>=?) ORDER BY id",
                          (int(now) - pcs.RUN_STALE_S,)):
        if r["waiter"].startswith(prefix):
            out[r["waiter"]] = {**dict(r), "call": _call(r, now)}
    return out


def take(conn, rid, *, now):
    """불린 행을 도는 것으로 바꾸고 그 PC 이름을 준다. 부름이 지났거나 남이 먼저 집었으면 빈 글."""
    row = conn.execute("SELECT pc, called FROM pc_run WHERE id=? AND state='queued'", (rid,)).fetchone()
    if row is None or not heavyline.holds({"pc": row["pc"], "called": row["called"], "running": False}, now):
        return ""
    ok = _write(conn, f"{_START} WHERE id=:id AND state='queued' AND pc=:pc AND called=:called", now, id=rid, pc=row["pc"], called=row["called"])
    return row["pc"] if ok else ""


def take_blind(conn, rid, pc, *, now):
    """`blind` 행을 `pc` 에서 도는 것으로 바꾼다 → 집었나. 펌프나 받는 PC 가 그새 돌아와 보통 자리가 됐으면 거짓이다."""
    return _write(conn, f"{_START}, pc=:pc WHERE id=:id AND state='queued' AND (beat < :old OR "
                        "CASE WHEN json_valid(line) THEN json_extract(line, '$.alone') END)", now, id=rid, pc=pc, old=now - pcrun.LINE_BLIND_S)


def here(conn):
    """이 머신의 등록 이름들. 등록부의 `local` 은 관제소 PC 라, 집이 작업자인 저장소의 워커(이슈 #20676)에게는 다리가 적어 준 제 이름이 이 머신이다."""
    if owner.worker():
        return {owner.pc_name()} - {""}
    return {p["name"] for p in pcs.rows(conn) if p["ssh"] == "local"}


def take_here(conn, rid):
    """`blind` 자리를 이 머신에서 도는 것으로 집는다 → `(이 머신의 등록 이름, 혼자 쥔 heavy.lock)`. 지금 여기서 무거운 시험이 돌거나 그새
    보통 자리가 됐으면 None 이고 자리는 그대로다. 등록부에 이 머신이 없으면 이름은 빈 글이다(`pcs.line_rows` 가 관제소 PC 로 본다 — 그래서 제 이름을
    모르는 작업자 PC 는 안 집는다)."""
    lock = pcrun.heavy_slot(wait_s=0)
    if lock is None:
        return None
    try:
        pc = min(here(conn), default="")
        if (pc or not owner.worker()) and take_blind(conn, rid, pc, now=time.time()):
            return pc, lock
    except BaseException:
        lock.close()
        raise
    lock.close()
    return None


def back(conn, rid, note, *, now):
    """온 때를 지닌 채 줄로 돌려보낸다. 쥐었던 PC 는 거절한 것으로 적혀 잠깐 안 불린다(`pcs.run_update`). 이미 끝난 행은 안 되살린다."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute("SELECT 1 FROM pc_run WHERE id=? AND state IN ('queued','running')", (rid,)).fetchone():
            pcs.run_update(conn, rid, now=now, state="queued", pc="", note=note)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def end(conn, rid, state, *, now, rc=None, note=""):
    """산 행일 때만 닫는다. 도는 동안 `pc-run` 이 이미 닫았거나 줄로 되돌린 행은 그대로 둔다 — 기다리는 행은 `cancelled` 로만 닫힌다."""
    _write(conn, f"state=:state, ended=:at, beat=:now, rc=COALESCE(:rc, rc), {_NOTE} "
                 "WHERE id=:id AND (state='running' OR state='queued' AND :state='cancelled')", now, id=rid, state=state, rc=rc, note=note)


def note(conn, rid, text, *, now):
    """그 행의 `note` 뒤에 한 마디를 잇는다."""
    _write(conn, f"{_NOTE}, beat=:now WHERE id=:id", now, id=rid, note=text)


def again(conn, rid, *, now, came=None):
    """닫힌 자리 `rid` 의 주인을 같은 자리로 다시 세운다 → 새 행 id. 갈 수 있는 곳은 그 자리가 처음 말한 것(`line` 의 `seat`)이다."""
    row = conn.execute("SELECT waiter, repo, kind, caller, label, issue_id, line FROM pc_run WHERE id=?", (rid,)).fetchone()
    line = json.loads(row["line"])
    goes = line.get("seat") or line
    return stand(conn, row["waiter"], repo=row["repo"], kind=row["kind"], caller=row["caller"], label=row["label"],
                 issue_id=row["issue_id"], now=now, tower=goes["tower"], remote=goes["remote"], came=came)


def drop(conn, rid, why, *, now):
    """아직 자리에서 기다리는 행만 거둔다 → 거뒀나. 그새 띄워진 쪽이 집었거나 `pc-run` 이 붙었으면 안 건드린다."""
    return _write(conn, f"state='cancelled', ended=:at, beat=:now, {_NOTE} WHERE id=:id AND state='queued' AND waiter != ''",
                  now, id=rid, note=why)


def _beat(rid):
    import tracker
    try:
        conn = tracker.connect_plain()    # 배포 전의 코드로도 돈다
        try:
            _write(conn, "beat=:now WHERE id=:id AND state='running'", time.time(), id=rid)
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 — 한 번쯤 못 이어도 돈다 — 다음 번이 잇는다
        print(f"lineseat: 줄의 소식을 못 이었다({type(exc).__name__}: {exc})", file=sys.stderr)


@contextlib.contextmanager
def beating(rid):
    """도는 동안 `BEAT_S` 마다 그 행의 소식을 잇는다 — 끊기면 `pcs.RUN_STALE_S` 뒤 PC 가 빈 것으로 보여 남이 불린다."""
    stop = threading.Event()

    def loop():
        while not stop.wait(BEAT_S):
            _beat(rid)
    t = threading.Thread(target=loop, name="lineseat-beat", daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join()
