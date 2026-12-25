"""farwait — 다른 PC 를 기다리며 맡겨 둔 것(이슈 #20676). 표식 `wait:pc` 와 사건 `pc_wait` 를 적고 고치는 자리는 여기 하나다.

맡기는 것은 셋이다: 사람이 답한 결정(`dids`), 팀원 요청의 답(`asks`), 띄우지 못한 회차(`round` — `issues._auto_launch` 의 인자). 앞의 둘은
`{번호: 온 때}` 다. 다음 점검이 스스로 다시 미는 길(머지·날짜·계정 여유·승인 대기열·판 밖 발사)은
안 맡긴다. push 는 표식이 남아도 깨우는 사건을 한 번에 써서 맡긴다. 다시 미는 것은 `batch.resume_on_pc` 다.

가장 최근 사건 하나가 남은 것 전부이고, 표식이 없으면 맡긴 것이 없다. 사건은 팀으로 안 가고 표식만 간다 — 표식은 있는데 사건이 없으면 같은 담당의
다른 관제소가 맡긴 것이라 손대지 않는다.

한 번만 가게 하는 것은 셋이다. 집기(`take`)는 쓰기 잠금 안에서 `taken` 을 적은 한쪽만 이긴다. 표식은 다 한 뒤에 떼니(`done`) 하다가 죽으면
`TAKE_SEC` 뒤에 다시 집히고, 집은 쪽이 `crashed` 를 보고 이미 한 것을 뺀다. 세션이 뜨면(`covered`) 그 전에 온 것은 새 세션이 읽으니 모두 걷는다."""
import contextlib
import datetime
import json
from typing import NamedTuple

import tracker

HEAD = "[다른 PC 대기]"
TAIL = "그 PC 가 돌아오면 관제소가 잇는다"
TAKE_SEC = 540          # 집은 지 이만큼 지났으면 하다가 죽은 것이다 — 배치 간격(10분)보다 짧다


class Held(NamedTuple):
    pc: str = ""        # 마지막으로 막은 PC, 모르면 빈 글
    why: str = ""
    dids: dict = {}
    asks: dict = {}
    round: dict | None = None
    taken: dict | None = None           # {at, mark} — 집은 때와 그때 `wait:decision` 이 있었나. 집힌 채 팀으로 올렸으면 {iid, seqs} 도 있다(`move`)
    crashed: dict | None = None         # `take` 가 준다 — 앞서 집은 쪽이 죽었으면 그 `taken`

    def left(self):
        return bool(self.dids or self.asks or self.round)


def read(conn, iid):
    """맡겨 둔 것(`Held`), 이 관제소가 맡긴 것이 없으면 None. 표식은 안 본다."""
    r = conn.execute("SELECT detail FROM session_event WHERE issue_id=? AND kind=? ORDER BY id DESC LIMIT 1",
                     (int(iid), tracker.PC_WAIT_EV)).fetchone()
    try:
        d = json.loads(r["detail"]) if r else {}
    except ValueError:
        d = {}
    got = Held(d.get("pc") or "", d.get("why") or "", d.get("dids") or {}, d.get("asks") or {}, d.get("round"), d.get("taken"))
    return got if got.left() else None


@contextlib.contextmanager
def _locked(conn, commit):
    """쓰기 잠금 하나 안에서 읽고 고친다. `commit=False` 면 부르는 쪽 거래에 얹는다."""
    if commit:
        if conn.in_transaction:         # 되돌림이 부르는 쪽의 앞선 쓰기까지 지우지 않게
            conn.commit()
        conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        if commit:
            conn.commit()
    finally:
        if commit and conn.in_transaction:
            conn.rollback()


def _tags(conn, iid):
    r = conn.execute("SELECT tags FROM issue WHERE id=?", (int(iid),)).fetchone()
    return (r["tags"] or "").split(",") if r else []


def _write(conn, iid, held):
    """`held` 를 지금 남은 것으로 적는다. 남은 것이 없으면 표식도 뗀다."""
    d = {k: v for k, v in held._asdict().items() if v and k != "crashed"} if held.left() else {}
    if not d:
        tracker.claim_issue_tag(conn, iid, tracker.WAIT_PC_TAG, commit=False)
    tracker.add_event(conn, tracker.PC_WAIT_EV, issue_id=iid, detail=json.dumps(d, ensure_ascii=False), commit=False)


def _edit(conn, iid, change, *, commit=True):
    """맡긴 것이 있으면 `change(Held, 태그들)` 의 답으로 고친다(None 이면 그대로) → 고친 것 또는 None. 표식이 없으면 SQL 하나로 끝난다."""
    if tracker.WAIT_PC_TAG not in _tags(conn, iid):
        return None
    with _locked(conn, commit):
        tags = _tags(conn, iid)
        now = read(conn, iid) if tracker.WAIT_PC_TAG in tags else None
        new = now and change(now, tags)
        if new:
            _write(conn, iid, new)
        return new


def put(conn, iid, *, pc, why, at, dids=(), asks=(), round=None):
    """맡긴다 → 새로 단 것이면 남긴 로그 줄, 이미 맡긴 것에 더했으면 빈 글. 닫힌 이슈면 아무것도 안 하고 빈 글이다. `at` 은 그 답이나 회차가 온 때다."""
    with _locked(conn, True):
        fresh = tracker.add_issue_tag(conn, iid, tracker.WAIT_PC_TAG, commit=False)
        if not fresh and tracker.WAIT_PC_TAG not in _tags(conn, iid):
            return ""
        now = Held() if fresh else read(conn, iid) or Held()
        _write(conn, iid, now._replace(pc=pc, why=why, dids={**now.dids, **{str(d): at for d in dids}},
                                       asks={**now.asks, **{str(a): at for a in asks}}, round=dict(round, at=at) if round else now.round))
        if not fresh:
            return ""
        line = f"{HEAD} {why} — {TAIL}"
        tracker.add_log(conn, iid, line, commit=False)
    return line


def take(conn, iid):
    """맡긴 것을 집는다 → `Held`, 다른 프로세스가 집었거나 그 사이 없어졌으면 None. 표식은 `done` 이 뗀다."""
    was, now = {}, tracker._now()

    def change(h, tags):
        if h.taken and h.taken["at"] > _ago(now, TAKE_SEC):
            return None
        was["taken"] = h.taken
        return h._replace(taken={"at": now, "mark": tracker.WAIT_DECISION_TAG in tags})
    got = _edit(conn, iid, change)
    return got and got._replace(crashed=was["taken"])


def _ago(now, sec):
    return (datetime.datetime.fromisoformat(now) - datetime.timedelta(seconds=sec)).isoformat(timespec="seconds")


def done(conn, iid, *, dids=(), asks=(), round=False, loose=True):
    """끝난 것을 걷는다. `loose` 면 집은 것도 놓는다 — 남은 것은 다음 배치가 다시 본다."""
    dids, asks = {str(d) for d in dids}, {str(a) for a in asks}
    _edit(conn, iid, lambda h, _tags: h._replace(
        dids={k: v for k, v in h.dids.items() if k not in dids}, asks={k: v for k, v in h.asks.items() if k not in asks},
        round=None if round else h.round, taken=None if loose else h.taken))


def covered(conn, iid, since=""):
    """새 세션이 떴다 — 띄우기 시작한 때(`since`)까지 온 것은 그 세션이 읽는다. 그 뒤에 온 답만 남긴다. 회차는 늘 걷는다: 띄웠는지 몰라 맡긴 것이 바로
    그 회차다. `since` 가 비면 모두 걷는다."""
    def after(got):
        return {k: v for k, v in got.items() if since and v > since}
    _edit(conn, iid, lambda h, _tags: h._replace(dids=after(h.dids), asks=after(h.asks), round=None))


def _cut(conn, iid, why, keep, *, tail="", commit=True):
    """`keep(Held, 태그들)` 이 낸 것만 남긴다. 걷은 것이 있으면 무엇을 왜(`why`) 걷었는지 이슈에 한 줄 적고, 없으면 아무것도 안 쓴다."""
    def change(h, tags):
        new = keep(h, tags)
        lost = len(h.dids) - len(new.dids), [a for a in h.asks if a not in new.asks]
        what = ["띄울 회차"] * (new.round != h.round) + [f"결정 답 {lost[0]}건"] * bool(lost[0]) + [f"팀원 요청 #{a} 의 답" for a in lost[1]]
        if not what:
            return None
        more = ["답은 이슈에 남아 있다"] * (lost[0] > 0 or bool(lost[1])) + [tail] * bool(tail)
        tracker.add_log(conn, iid, " — ".join([f"{HEAD} {why} 맡겨 둔 것을 걷었다({' · '.join(what)})", *([". ".join(more)] if more else [])]), commit=False)
        return new
    return _edit(conn, iid, change, commit=commit)


def no_launch(conn, iid, why, *, tail="", commit=True):
    """새로 띄울 것을 걷는다(보류, 사람이 건 때, 예약 취소 — `why`). 산 세션에 넣기만 할 결정 답은 남긴다 — `wait:decision` 이 있으면 그 답도 띄우는
    것이다. 요청의 답은 산 세션이 그새 끝났으면 새 회차를 띄우니 걷는다."""
    _cut(conn, iid, why, lambda h, tags: h._replace(dids={} if tracker.WAIT_DECISION_TAG in tags else h.dids, asks={}, round=None),
         tail=tail, commit=commit)


def no_round(conn, iid, why):
    """맡긴 회차만 걷는다."""
    _cut(conn, iid, why, lambda h, _tags: h._replace(round=None))


def drop(conn, iid, why=""):
    """맡긴 것을 모두 걷는다. `why` 가 비면 까닭은 부르는 쪽이 적는다."""
    if why:
        _cut(conn, iid, why, lambda _h, _tags: Held())
    else:
        _edit(conn, iid, lambda _h, _tags: Held())


def move(conn, old, new, dids, seqs):
    """팀으로 올려 번호가 바뀐 이슈의 맡긴 것을 새 번호로 옮긴다. `dids` 는 {옛 결정: 새 결정}, `seqs` 는 {옛 결정: 옛 차례 번호}다. 짝이 없는 결정은 옛
    번호에 남아 다음 부름이 옮긴다(멱등). 옛 번호의 표식은 안 본다 — 봉하며 떨어졌으니 올리기 전에 있었나는 부르는 쪽이 가린다. 집힌 채면 옛 번호로 한
    일을 `batch._pc_after_crash` 가 찾게 그 번호를 싣는다."""
    with _locked(conn, True):
        held = read(conn, old)
        if held is None:
            return
        pairs = {d: str(dids[int(d)]) for d in held.dids if int(d) in dids}
        if not (pairs or held.asks or held.round):
            return
        tracker.add_issue_tag(conn, new, tracker.WAIT_PC_TAG, commit=False)
        if tracker.WAIT_PC_TAG not in _tags(conn, new):         # 새 번호가 그새 닫혔다
            return
        here = read(conn, new) or Held()
        taken = held.taken and {**held.taken, "iid": int(old), "seqs": {pairs[d]: seqs.get(int(d)) for d in pairs}}
        _write(conn, new, here._replace(pc=here.pc or held.pc, why=here.why or held.why, asks={**held.asks, **here.asks}, round=here.round or held.round,
                                        dids={**{pairs[d]: held.dids[d] for d in pairs}, **here.dids}, taken=here.taken or taken))
        _write(conn, old, held._replace(dids={d: at for d, at in held.dids.items() if d not in pairs}, asks={}, round=None))
