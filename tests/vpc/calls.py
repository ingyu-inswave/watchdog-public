"""도구를 부른 때의 장부와, 한 이슈를 둘이 함께 한 때가 있나(이슈 #20676 판 7). 가짜 `claude`(`fakecli.py`)가 도구마다 `~/fake/tools` 에 두 줄을 적는다:
훅을 지나 도구를 시작한 때(`{"sid", "name", "tool", "agent", "id", "end": false, "t"}`)와 끝난 때(`end` 가 참). 훅에 붙들렸거나 막힌 호출은 안 적힌다. `t` 는
한 기계의 가상 PC 가 함께 쓰는 단조 시각이다. 끝난 줄이 없는 호출은 그 PC 가 꺼진 때(`dead`)까지, 안 꺼졌으면 끝없이 도는 것으로 센다."""
import json
import re

INF = float("inf")


def read(text):
    """장부의 글 → 줄들. 쓰다 만 끝줄은 버린다."""
    return [json.loads(ln) for ln in text.splitlines(True) if ln.endswith("\n")]


def spans(books, dead=None):
    """`books` = `{PC: 줄들}`, `dead` = `{PC: 꺼진 때}` → `{이슈: [(시작, 끝, PC, sid, 도구)]}`, 시작 순."""
    out = {}
    for pc, rows in books.items():
        ends = {r["id"]: r["t"] for r in rows if r["end"]}
        for r in rows:
            m = re.match(r"#(\d+) ", r["name"])
            if m and not r["end"]:
                off = (dead or {}).get(pc, -1)              # 다시 켠 PC 면 켠 뒤의 호출은 살아 있다
                out.setdefault(int(m[1]), []).append((r["t"], ends.get(r["id"], off if r["t"] <= off else INF), pc, r["sid"], r["tool"]))
    return {k: sorted(v) for k, v in out.items()}


def overlaps(books, dead=None):
    """→ `[(이슈, 앞 세션의 마지막 호출, 뒤 세션의 첫 호출)]`. 세션마다 첫 호출의 시작부터 마지막 호출의 끝까지를 한 덩이로 본다 — 번갈아 부른 것도 둘이 한
    것이다. 비어 있어야 한다."""
    bad = []
    for iid, rows in spans(books, dead).items():
        by = {}
        for r in rows:
            by.setdefault(r[3], []).append(r)
        runs = sorted(by.values(), key=lambda v: v[0][0])
        for a, b in ((a, b) for i, a in enumerate(runs) for b in runs[i + 1:]):
            last = max(a, key=lambda r: r[1])
            if last[1] > b[0][0]:
                bad.append((iid, last, b[0]))
    return bad
