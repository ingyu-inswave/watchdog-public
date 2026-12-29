"""lineshadow — 원장(`pc_run`)에서 같은 PC 에 겹쳐 돈 구간을 센다(이슈 #20701). 한 줄은 PC 마다 하나씩 돌리니 겹침은 0 이어야 한다.

`bin/line-shadow` 가 부른다. 원장에 없는 것(이 머신에서 바로 친 시험)은 세지 못한다. 읽기만 한다.
"""
import collections
import contextlib
import time

import pcs


def ledger_rows(conn):
    """원장에서 돈 적이 있는 행들과 이 머신의 등록 이름. 읽기만 한다."""
    here = next((p["name"] for p in pcs.rows(conn) if p["ssh"] == "local"), "") or "이 머신"
    cols = "id, pc, kind, state, started, ended, beat"
    return [dict(r) for r in conn.execute(f"SELECT {cols} FROM pc_run WHERE started != ''")], here


def ledger(path=None):
    """운영 원장을 읽기 전용으로 열어 `ledger_rows` 를 준다."""
    import tracker
    with contextlib.closing(tracker.connect_ro(path)) as conn:
        return ledger_rows(conn)


def _stamped(text):
    return int(time.mktime(time.strptime(text, "%Y-%m-%dT%H:%M:%S")))


def _span(row, now):
    """(돌기 시작한 때, 끝난 때) — 알 수 없으면 None. 소식이 끊긴 `running` 은 마지막 소식까지만 돈 것으로 친다."""
    if row["state"] == "running":
        end = int(now) if row["beat"] >= int(now) - pcs.RUN_STALE_S else row["beat"]
    elif row["ended"]:
        end = _stamped(row["ended"])
    else:
        return None                     # 줄로 돌아간 행 — 언제까지 돌았는지 적히지 않는다
    return _stamped(row["started"]), end


def overlaps(rows, here, now, since=""):
    """같은 PC 에서 겹쳐 돈 둘씩 → `[(PC, 먼저 시작한 행, 뒤 행, 겹친 초)]`. `pc` 가 빈 행은 `here` 다. `since` 는 겹치기 시작한 날이다."""
    by_pc = collections.defaultdict(list)
    for r in rows:
        span = _span(r, now)
        if span is not None:
            by_pc[r["pc"] or here].append((span[0], r["id"], span[1], r))
    out = []
    for pc in sorted(by_pc):
        live = []
        for start, _rid, end, r in sorted(by_pc[pc], key=lambda s: s[:2]):
            live = [x for x in live if x[0] > start]
            for other_end, other in live:
                secs = min(other_end, end) - start
                if secs > 0 and time.strftime("%Y-%m-%d", time.localtime(start)) >= since:
                    out.append((pc, other, r, secs))
            live.append((end, r))
    return out


def overlap_lines(pairs):
    """PC 마다 건수 한 줄과 겹친 둘의 id·종류·분(올림)."""
    if not pairs:
        return ["겹쳐 돈 실행이 없다"]
    out = []
    for pc, n in collections.Counter(p[0] for p in pairs).items():
        out.append(f"{pc} {n}건")
        out += [f"  #{a['id']} {a['kind']} · #{b['id']} {b['kind']} · {-(-secs // 60)}분" for where, a, b, secs in pairs if where == pc]
    return out
