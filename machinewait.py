"""기계가 깨울 세션인가(이슈 #20142) — 세션이 막혔다고 말하며 쉬어도 이슈가 머지나 push 를 기다리면 사람이 할 일은 없다.

세션 목록(`sessionlist.collect` — 흐름·메뉴 숫자·상태 표시줄이 이 행을 읽는다)과 대화 면(`sessionchat.session_view`)이 이 판정 하나를
쓰고, 폰 알림은 세션 목록의 판정을 빌린다(`tick._stops`). 저절로 안 깨는 기다림은 사람 몫이라 None 이다.

판 밖 발사 자리(`wait:slot`)는 없다 — 자리가 나면 세션이 없는 이슈만 띄운다(`batch.slot_waiters`). 산 세션은 깨우지 않는다."""
import datetime as dt
import time
from typing import NamedTuple

import tracker


class Wait(NamedTuple):
    kind: str        # merge · push · peer — 세션 목록의 판정 종류이자 대화 면 지금 줄의 종류
    ids: tuple       # 머지를 기다리는 이슈 번호들, 자기 머지와 push 는 (). peer 는 기다리는 세션의 이슈 번호(모르면 ())


# `peer` 는 다른 세션의 답이다(이슈 #20698). `of` 가 아니라 대화 기록을 읽는 `stuck.peer_wait` 가 낸다
WORD = {"merge": "머지 기다림", "push": "push 기다림", "peer": "세션 기다림"}
TAGS = {"wait:merge", "wait:push"}


def refs(w):
    return ", ".join(f"#{i}" for i in w.ids) or ("다른" if w.kind == "peer" else "")


def text(w):
    """「#20132 머지 기다림」. 번호를 뒤에 두면 그 이슈 자신의 번호와 나란히 서는 자리에서 헷갈린다."""
    return f"{refs(w)} {WORD[w.kind]}".strip()


def of(conn, row):
    """이슈 행(dict)이 기계를 기다리면 `Wait`, 아니면 None. 질문 카드·권한 요청·계정 한도는 세션의 일이라 부르는 쪽이 먼저 본다."""
    tags = set(((row or {}).get("tags") or "").split(","))
    if not tags & TAGS or row["state"] == "done" or tracker.WAIT_DECISION_TAG in tags:
        return None
    import batch            # 함수 안 — batch 와 chain_state 가 sessionlist 를, sessionlist 가 이 모듈을 부른다
    import chain_state
    import launchgate
    import reserve
    iid = row["id"]
    own = chain_state._self_awaited(conn, iid) if "wait:merge" in tags else None
    # 자리와 빼 두기는 착지한 때 다시 본다 — 기다림 표시를 걷지 않는다
    if (launchgate.block(conn, row, by="event" if own is None else "own", skip=("room",)) or tracker.unassigned_team(conn, iid)
            or tracker.unanswered_decisions(conn, iid) or any(r["state"] == "waiting" for r in tracker.merge_reqs_for(conn, iid))
            or own is None and batch._req_held(conn, row) or _wake_failed(conn, row, chain_state._b1(conn, row, reserve.of(conn, row)))):
        return None
    if "wait:push" in tags:                  # push 가 가장 늦은 사건이다(`chain_state._wait_info`)
        return Wait("push", ())
    if own is not None:
        return Wait("merge", ()) if _comes(conn, own) else None
    ids = _others(conn, row)
    return Wait("merge", tuple(ids)) if ids else None


def _wake_failed(conn, row, b1):
    """깨우기가 막힌 뒤 그대로인가 — 그 뒤에 다시 기다리기로 했으면 지난 실패다(같은 세션이 다음 전달로 깨어나 또 기다린다)."""
    if not b1:
        return False
    at = conn.execute("SELECT MAX(at) FROM session_event WHERE issue_id=? AND kind IN ('self_merge_wait','conflict_merge_wait')",
                      (row["id"],)).fetchone()[0]
    return not at or at <= b1["at"]


def _others(conn, row):
    """남의 머지를 기다리는 이슈 → 그 머지가 들어오면 깨울 이슈 번호들. 깨우는 쪽(`batch.merge_waiters`)과 같은 조건이라, 착지한 이슈 말고
    열린 선행이 남으면 안 깨운다 — 저절로 안 들어올 열린 선행이 하나라도 있으면 []."""
    import chain_state
    deps = {r[0]: r[1] for r in conn.execute("SELECT d.dep_id, t.state FROM issue_dep d JOIN issue_task t ON t.id=d.dep_id"
                                             " WHERE d.issue_id=? AND d.proposed=0", (row["id"],))}
    rid = chain_state._awaited(conn, row["id"], chain_state.CONFLICT_WAIT_EV)
    req = tracker.merge_req(conn, rid) if rid else None
    if req is not None:                      # `merge-request --wait` — 그 요청, 그것이 끝났으면 그 이슈의 새 요청
        t = req["issue_id"]
        if any(st != "done" for i, st in deps.items() if i != t):
            return []
        return [t] if _comes(conn, rid) or _latest(conn, t) > rid and _comes(conn, _latest(conn, t)) else []
    out = []
    for i, alive, _at in chain_state._merge_targets(conn, row):
        last = tracker.merge_req(conn, _latest(conn, i))
        # 열린 이슈는 앞 판이 들어갔어도 다음 판을 머지한다
        ok = _comes(conn, last["id"]) or alive and last["state"] == "merged" if last else alive
        if ok:
            out.append(i)
        elif deps.get(i, "done") != "done":
            return []
    return out


def _latest(conn, iid):
    return max((int(r["id"]) for r in tracker.merge_reqs_for(conn, iid)), default=0)


def _comes(conn, rid):
    """머지 요청 `rid` 가 사람 손 없이 들어오나. 실패는 머지 큐의 판정(`merge_queue.self_heals`)을 그대로 쓴다. 방금 들어온 것은 깨우는
    중이라 「기다리던 머지가 안 옴」과 같은 유예(`chain_state.SETTLE_MIN`)를 둔다."""
    import chain_state
    import merge_queue
    rows = tracker.merge_reqs(conn)
    rid, state = merge_queue._awaited_req(rid, rows, merge_queue.later_req_map(rows))
    if state in tracker.MERGE_OPEN_STATES:
        return True
    if state == "failed":
        rep = merge_queue.repair_map(conn, rows).get(rid) or {}
        if rep.get("key") not in ("superseded", "landed"):
            return merge_queue.self_heals(rep)
    elif state != "merged":
        return False
    return tracker.merge_req(conn, rid)["updated"] >= chain_state._stamp(dt.datetime.now() - dt.timedelta(minutes=chain_state.SETTLE_MIN))


MEMO_S = 5                # 대화 면의 도장은 0.2초마다 잰다 — 머지 요청 전부를 그때마다 읽지 않는다
_MEMO = {}                # 이슈 번호 → (그때의 행 서명, 잰 때, 판정)


def peek(conn, iid):
    """대화 면 몫 — 이슈 번호로 묻고 `MEMO_S` 동안 기억한다. 꼬리표·상태·결정 수가 바뀌면 바로 다시 잰다."""
    row = tracker.get(conn, iid)
    if row is None or not TAGS & set((row["tags"] or "").split(",")):
        return None
    sig = (row["tags"], row["state"], row["created"], row["updated"], len(tracker.unanswered_decisions(conn, iid)))
    hit, t = _MEMO.get(iid), time.monotonic()
    if hit and hit[0] == sig and t - hit[1] < MEMO_S:
        return hit[2]
    got = of(conn, dict(row))
    if len(_MEMO) > 256:
        _MEMO.clear()
    _MEMO[iid] = (sig, t, got)
    return got
