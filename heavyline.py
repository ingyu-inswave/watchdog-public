"""heavyline — 무거운 시험의 한 줄에서 다음에 부를 것을 정한다(이슈 #20701, 설계 2장). 순수 — DB·시계·네트워크를 열지 않는다.

줄의 재료는 원장 `pc_run` 이고, 행을 아래 꼴로 바꾸는 것은 부르는 쪽(`pcs`) 몫이다.

    {"id", "cls": "merge|batch|session", "repo", "kind", "came": epoch 초(처음 온 때), "bump": 당긴 정도,
     "pc": 도는·불린 PC(없으면 ""), "called": 부른 epoch(안 불렀으면 0), "running": 도나,
     "can": 갈 수 있는 PC 이름들(`eligible`), "same": 같은 시험인지 가르는 열쇠(없거나 "" 면 안 가른다),
     "away": 저장소의 집에서 머지가 못 도는 까닭(있을 때만) — 안 불리고, 설정 「기다린다」에서도 뒤를 안 붙든다}

규칙(설계 2.2): 머지, 배치, 세션 차례이고 같은 급은 온 차례다. PC 가 비면 줄의 앞에서부터 그 PC 에서 돌 수 있는 첫 시험이 간다.
같은 저장소의 머지는 한 번에 하나다. 같은 시험(`same`)이 앞에서 기다리면 뒤 행은 안 불린다 — 앞 행이 시작할 때 그 결과에 매인다(`pcs.run_fix`).
도는 시험은 멈추지 않는다. 부른 뒤 `CALL_S` 안에 시작하지 않은 행은 그만큼 뒤로 물러섰다가
제자리로 돌아온다 — 안 물러서면 못 시작하는 맨 앞 행이 되풀이해 불려 줄이 막힌다."""

CALL_S = 180            # 부르고 시작을 기다리는 한도. 설정이 아니다 — 풀면 맨 앞 하나가 줄을 막는다(설계 4.4)
HOT_CODES = {"busy"}    # 이 까닭만으로 안 받는 PC 는 줄에서는 받는 것으로 본다 — 지금 도는 시험이 낸 부하일 때가 많다


def order_key(row, after_merge="batch"):
    """줄의 차례. `after_merge` 가 `came` 이면 배치와 세션을 온 차례로 섞는다."""
    merge = row["cls"] == "merge"
    rank = 0 if merge else 1 if row["cls"] == "batch" or after_merge == "came" else 2
    return rank, -(row.get("bump") or 0) if merge else 0, row["came"], row["id"]


def holds(row, now):
    """그 행이 지금 PC 를 쥐었나 — 돌거나, 불린 지 `CALL_S` 가 안 됐다."""
    return bool(row["pc"]) and (row["running"] or 0 <= now - row["called"] < CALL_S)


def _late(row, now):
    """불리고도 시작하지 않아 물러서 있는 행인가."""
    return not row["running"] and bool(row["called"]) and CALL_S <= now - row["called"] < 2 * CALL_S


def open_pcs(board):
    """줄이 시험을 보낼 수 있는 PC 이름들, 등록부 차례. 무거운 시험을 안 받게 둔 PC(`slots` 0)는 뺀다. 도는 실행은 안 본다(`next_calls` 가 본다)."""
    return [p["name"] for p in board if p.get("slots") != 0
            and (p.get("takes") or {r.get("code") for r in p.get("reasons") or []} == HOT_CODES)]


def grace(board, limit, *, tower, remote):
    """받는 PC 가 하나도 없을 때 기다려 볼 초 — `limit` 은 잠깐 안 닿거나 빼 둔 PC 를 기다리는 시간이다. 그 시험을 받게 둔 PC 가 등록부에
    아예 없으면(PC 를 안 등록했거나 모두 `slots` 0) 기다려도 차례가 안 오니 0 이다."""
    return limit if any(p.get("slots") != 0 and (tower if p.get("ssh") == "local" else remote) for p in board) else 0


def eligible(row, board, now, *, tower=True, remote=True, skip=(), hot_wait=0):
    """그 행이 지금 갈 수 있는 PC 이름들. `tower`·`remote` 는 종류와 사이트 설정이 허락하나, `skip` 은 그 행을 거절한 PC.

    타워가 과부하면 머지가 아닌 행은 온 때부터 `hot_wait` 초까지 다른 PC 만 본다(설계 2.2 의 7). 갈 다른 PC 가 등록부에 없으면 기다리지 않는다."""
    ok = [n for n in open_pcs(board) if n not in skip]
    towers = {p["name"] for p in board if p.get("ssh") == "local"}
    hot = any(p["name"] in towers and any(r.get("code") in HOT_CODES for r in p.get("reasons") or []) for p in board)
    far = [n for n in ok if n not in towers] if remote else []
    near = [n for n in ok if n in towers] if tower else []
    if near and far and hot and row["cls"] != "merge" and now - row["came"] < hot_wait:
        near = []
    return tuple(n for n in ok if n in near or n in far)


def _waiting(rows, now, after_merge):
    """기다리는 행을 볼 차례대로 — 물러선 행은 맨 뒤다."""
    return sorted((r for r in rows if not r["running"] and not holds(r, now)), key=lambda r: (_late(r, now), order_key(r, after_merge)))


def _behind_same(row, rows, now, after_merge):
    """같은 시험이 앞에서 아직 기다리나. 불려서 채비하는 행은 차례와 상관없이 앞이다 — 둘이 함께 불리면 두 번 돈다. 앞 행이 돌거나 사라지면
    저절로 풀린다."""
    return bool(row.get("same")) and any(
        r is not row and r.get("same") == row["same"] and not r["running"]
        and (holds(r, now) or order_key(r, after_merge) < order_key(row, after_merge)) for r in rows)


def next_calls(rows, pcs, now, *, skip_ahead=True, after_merge="batch", speed=None):
    """지금 부를 것 → `{행 id: PC 이름}`. `pcs` 는 `open_pcs`. `speed` 는 `{(종류, PC): 분}` — 빈 PC 가 여럿이면 그 종류가 빨랐던 PC 로
    간다(잰 값이 없으면 등록부 차례가 뒤에서 가른다). `skip_ahead` 가 거짓이면 갈 데 없는 앞 행에서 멈춘다."""
    speed = speed or {}
    held = [r for r in rows if holds(r, now)]
    busy = {r["pc"] for r in held}
    lanes = {r["repo"] for r in held if r["cls"] == "merge"}
    out = {}
    for r in _waiting(rows, now, after_merge):
        if r.get("away") or r["cls"] == "merge" and r["repo"] in lanes or _behind_same(r, rows, now, after_merge):
            continue
        free = [p for p in pcs if p in r["can"] and p not in busy]
        if not free:
            if not skip_ahead:
                break
            continue
        pc = min(free, key=lambda p: (speed.get((r["kind"], p), float("inf")), pcs.index(p)))
        out[r["id"]] = pc
        busy.add(pc)
        if r["cls"] == "merge":
            lanes.add(r["repo"])
    return out


def place(rid, rows, now, *, after_merge="batch"):
    """기다리는 행의 자리 → `(앞에 선 수, 까닭 글)`. 줄에 없으면 `(0, "")`."""
    line = _waiting(rows, now, after_merge)
    me = next((r for r in line if r["id"] == rid), None)
    if me is None:
        return 0, ""
    ahead = line.index(me)
    if me.get("away"):
        return ahead, me["away"]
    if me["cls"] == "merge" and any(r["repo"] == me["repo"] and r["cls"] == "merge" and holds(r, now) for r in rows):
        return ahead, "같은 저장소의 앞 요청을 기다린다"
    if _behind_same(me, rows, now, after_merge):
        return ahead, "같은 시험이 앞에서 기다린다"
    if not me["can"]:
        return ahead, "받는 PC 가 없다"
    return ahead, "·".join(me["can"]) + " 가 비면 시작한다"
