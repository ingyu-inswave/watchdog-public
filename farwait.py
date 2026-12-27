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
import re
import sys
from typing import NamedTuple

import config
import tracker

HEAD = "[다른 PC 대기]"
TAIL = "그 PC 가 돌아오면 관제소가 잇는다"
ROOM_TAIL = "자리가 나면 관제소가 잇는다"
FREE_TAIL = "풀리면 관제소가 잇는다"
TAILS = (TAIL, ROOM_TAIL, FREE_TAIL)        # 이것으로 끝나는 로그는 기다린다는 것이지 못 띄웠다는 것이 아니다
_FREE = re.compile("빼 두어|전원|사내망|닫혀 있어|갖출 것|정리하는 중")      # 닿지만 지금만 못 받는 PC(`pcpick`)


def tail(why):
    """맡긴 까닭 `why` 의 뒤에 붙는 말."""
    return ROOM_TAIL if "자리가" in why else FREE_TAIL if _FREE.search(why) else TAIL

def brief(why):
    """까닭 `why` 가 닿는 PC 가 지금 못 받는 것이면 행에 붙일 짧은 글, 아니면 빈 글."""
    return "자리가 찼다" if "자리가" in why else "지금 못 받는다" if _FREE.search(why) else ""


TAKE_SEC = 540          # 집은 지 이만큼 지났으면 하다가 죽은 것이다 — 배치 간격(10분)보다 짧다


class Held(NamedTuple):
    pc: str = ""        # 마지막으로 막은 PC, 모르면 빈 글
    why: str = ""
    dids: dict = {}
    asks: dict = {}
    round: dict | None = None
    taken: dict | None = None           # {at, mark} — 집은 때와 그때 `wait:decision` 이 있었나. 집힌 채 팀으로 올렸으면 {iid, seqs} 도 있다(`move`)
    crashed: dict | None = None         # `take` 가 준다 — 앞서 집은 쪽이 죽었으면 그 `taken`
    balked: dict = {}                   # 닿는 산 세션이 안 받은 답 `{_tag 의 이름: 온 때}` — 새로 띄울 수 있을 때까지 그 세션에 다시 안 보낸다

    def left(self):
        return bool(self.dids or self.asks or self.round)

    def unsaid(self):
        """산 세션에 넣어 볼 답이 있나 — 이미 안 받은 것뿐이면 아니다. 고쳐서 다시 온 답은 때가 다르다."""
        return any(self.balked.get(k) != at for k, at in _tagged(self.dids, self.asks).items())


def _tagged(dids, asks):
    return {**{f"d{d}": at for d, at in dids.items()}, **{f"a{a}": at for a, at in asks.items()}}


def read(conn, iid):
    """맡겨 둔 것(`Held`), 이 관제소가 맡긴 것이 없으면 None. 표식은 안 본다."""
    r = conn.execute("SELECT detail FROM session_event WHERE issue_id=? AND kind=? ORDER BY id DESC LIMIT 1",
                     (int(iid), tracker.PC_WAIT_EV)).fetchone()
    try:
        d = json.loads(r["detail"]) if r else {}
    except ValueError:
        d = {}
    got = Held(d.get("pc") or "", d.get("why") or "", d.get("dids") or {}, d.get("asks") or {}, d.get("round"), d.get("taken"),
               balked=d.get("balked") or {})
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


def put(conn, iid, *, pc, why, at, dids=(), asks=(), round=None, balked=False):
    """맡긴다 → 새로 단 것이면 남긴 로그 줄, 이미 맡긴 것에 더했으면 빈 글. 닫힌 이슈면 아무것도 안 하고 빈 글이다. `at` 은 그 답이나 회차가 온 때다. `balked` 면 닿는
    산 세션이 그 답을 안 받았다."""
    with _locked(conn, True):
        fresh = tracker.add_issue_tag(conn, iid, tracker.WAIT_PC_TAG, commit=False)
        if not fresh and tracker.WAIT_PC_TAG not in _tags(conn, iid):
            return ""
        now = Held() if fresh else read(conn, iid) or Held()
        _write(conn, iid, now._replace(pc=pc, why=why, dids={**now.dids, **{str(d): at for d in dids}},
                                       asks={**now.asks, **{str(a): at for a in asks}}, round=dict(round, at=at) if round else now.round,
                                       balked={**now.balked, **_tagged(dict.fromkeys(dids, at), dict.fromkeys(asks, at))} if balked else now.balked))
        if not fresh:
            return ""
        line = f"{HEAD} {why} — {tail(why)}"
        tracker.add_log(conn, iid, line, commit=False)
    tell(conn, iid, why)
    return line


def moved(conn, iid, old, new, why, at, round=None):
    """이슈를 `old` 에서 `new` 로 옮겼다 — 맡겨 둔 것이 새 PC 를 기다리게 하고, `round` 를 주면 다음 회차를 맡긴다(이미 맡긴 회차가 있으면 그것을 둔다). 부르는 쪽의 거래에 얹는다:
    옮긴 표시와 한 커밋이라 띄우는 일이 빠지지도 두 번 되지도 않는다. 회차의 때는 옮긴 때이고 집은 표시는 지운다: `old` 에 띄우던 것은 옮긴 회차가 아니다."""
    held = read(conn, iid) if tracker.WAIT_PC_TAG in _tags(conn, iid) else None
    if held is None and not round:
        return
    if held is None:
        tracker.add_issue_tag(conn, iid, tracker.WAIT_PC_TAG, commit=False)
        held = Held(pc=old)
    _write(conn, iid, held._replace(pc=new if held.pc == old else held.pc, why=why, taken=None, round=dict(held.round or round, at=at) if held.round or round else None))


def still(conn, iid, why):
    """차례가 와도 아직 `why` 로 기다린다 — 맡긴 것의 까닭을 그것으로 바꾸고, 마지막 회차가 뜬 뒤 처음 서는 까닭이면 이슈에도 한 줄 적는다. 같은 까닭이면 안 쓰니 차례마다
    불러도 된다. 빈 글이면 PC 는 이제 받는다는 것이라 적어 둔 까닭만 지운다. 갖출 것이 모자란 것의 줄은 `tell` 이 적는다."""
    held = read(conn, iid)
    if held is None or held.why == why or not why and not brief(held.why):
        return

    def change(h, _tags):
        line = f"{HEAD} {why} — {tail(why)}"
        if why and not short_of(why) and not conn.execute(
                "SELECT 1 FROM issue_log WHERE issue_id=? AND text=? AND at>=COALESCE((SELECT MAX(created) FROM issue_session WHERE issue_id=? AND origin='launch'), '') LIMIT 1",
                (int(iid), line, int(iid))).fetchone():
            tracker.add_log(conn, iid, line, commit=False)
        return h._replace(why=why)
    _edit(conn, iid, change)


# ── 사람이 고쳐야 풀리는 기다림 ─────────────────────────────────────────────

LACKS_KEY = "farwait.lacks"     # 알린 까닭(JSON) — {PC: {`pcpick.lacks` 의 이름표: {"at": 처음 본 때, "told": 알렸나}}}
TAKES = "/takes"                # `pcpick.lacks` 에 항목 없이 못 받는 것의 이름표 — `<저장소 키>/takes:unknown`
UNKNOWN_SEC = 3600              # 못 확인한 것이 이만큼 가면 사람 몫으로 친다. 점검은 5분마다 다시 본다
_SHORT = re.compile("([a-z0-9-]+) (?:에 갖출 것이 모자라|의 갖출 것을 다시)")          # `pcpick._unready` 의 두 꼴


def short_of(why):
    """까닭 `why` 가 갖출 것이 모자란 PC 를 기다리라는 것이면 그 PC, 아니면 빈 글."""
    got = _SHORT.match(why or "")
    return got[1] if got else ""


def tell(conn, iid, why):
    """갖출 것이 모자란 PC 를 기다린다고 사람에게 말한다 — 이슈마다 로그 한 줄, PC 와 까닭마다 알림 하나다. 저절로 띄우는 길이 차례마다 불러도 된다. 다른
    까닭이면 아무것도 안 한다. 못 확인한 것은 `UNKNOWN_SEC` 넘게 그대로일 때만 말한다. 알린 것은 그것이 갖춰진 것을 본 차례에 잊는다(`eased`) — 다시
    모자라지면 새로 알린다. 예외를 올리지 않는다."""
    pc = short_of(why)
    if not pc:
        return
    try:
        import pcpick               # 함수 안 — 다른 PC 를 기다릴 때만 쓴다
        import pcready
        import repos
        key = repos.repo_key_for(conn, iid)
        have = pcpick.lacks(pc, key)
        name = next((k for k, i in have.items() if i["level"] == "block"), next(iter(have), None))
        if name is None:
            good, text = pcready.takes(pc, key)
            if good:                # 그새 갖췄다
                return
            name = f"{key}{TAKES}:unknown"
            have = {name: {"level": "unknown", "text": text}}
        now, raw = tracker._now(), tracker.setting_get(conn, LACKS_KEY)
        was = _still(raw)
        old = was.get(pc, {}).get(name) or {"at": now, "told": False}
        due = have[name]["level"] == "block" or old["at"] <= _ago(now, UNKNOWN_SEC)
        won = _swap(conn, raw, {**was, pc: {**was.get(pc, {}), name: {**old, "told": old["told"] or due}}})
        if not due:
            return
        head = f"{HEAD} {pc} "
        if not conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND substr(text,1,?)=? AND instr(text,'갖출 것') AND at>="
                            " COALESCE((SELECT MAX(created) FROM issue_session WHERE issue_id=? AND origin='launch'), '') LIMIT 1",
                            (int(iid), len(head), head, int(iid))).fetchone():
            tracker.add_log(conn, iid, f"{HEAD} {why} — {tail(why)}")
        if not won or old["told"]:
            return
        import notify
        import repo_state
        row, text = tracker.get(conn, iid) or {}, have[name]["text"]
        notify.emit("launch_blocked", f"⛔ {repo_state.josa(pc, '을', '를')} 기다리는 이슈가 있다 — {text}"[:200],
                    body=f"#{iid} {row.get('title') or ''} — {why}. 고치면 관제소가 잇는다", url=f"{config.OPS_SVC_BASE}/infra/pc", prio=4, tags=["no_entry"],
                    lane="alert", about=pc, gist=text[:60])
    except Exception as e:  # noqa: BLE001 — 알림이 발사 길을 세우면 안 된다
        if conn.in_transaction:
            conn.rollback()
        print(f"[farwait] #{iid} 가 기다리는 까닭을 못 알렸다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def eased(conn):
    """갖춰진 것을 `LACKS_KEY` 에서 지운다. 거기 세션이 떴거나 기다리는 것을 다시 본 차례에 부른다."""
    try:
        raw = tracker.setting_get(conn, LACKS_KEY)
        if raw:
            _swap(conn, raw, _still(raw))
    except Exception as e:  # noqa: BLE001 — `tell` 과 같다
        if conn.in_transaction:
            conn.rollback()
        print(f"[farwait] 갖춰진 것을 못 지웠다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def _still(raw):
    """적어 둔 것 가운데 아직 갖췄다고 못 본 것. 잠깐 못 물은 것(`unknown`)은 풀린 것이 아니다."""
    import pcpick
    import pcready

    def lacking(pc, k, now):
        head = k.rpartition(":")[0]
        if head.endswith(TAKES):
            return not pcready.takes(pc, head[:-len(TAKES)])[0]
        return head in now
    try:
        was = json.loads(raw or "{}")
    except ValueError:
        return {}
    out = {}
    for pc, names in was.items():
        now = {k.rpartition(":")[0] for k in pcpick.lacks(pc)}
        out[pc] = {k: v for k, v in names.items() if pcpick.NO_RECORD.rpartition(":")[0] in now or lacking(pc, k, now)}
    return {pc: names for pc, names in out.items() if names}


def _swap(conn, raw, new):
    """`LACKS_KEY` 를 읽은 `raw` 에서 `new` 로 바꾼다 → 내가 바꿨나(같으면 안 쓰고 참). 겹쳐 돈 둘 가운데 한쪽만 이긴다."""
    text = json.dumps(new, ensure_ascii=False) if new else ""
    if text == raw:
        return True
    if raw:
        got = conn.execute("UPDATE setting SET value=?, updated=? WHERE key=? AND value=?", (text, tracker._now(), LACKS_KEY, raw))
    else:
        got = conn.execute("INSERT INTO setting(key,value,updated) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated"
                           " WHERE setting.value=''", (LACKS_KEY, text, tracker._now()))
    conn.commit()
    return bool(got.rowcount)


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
