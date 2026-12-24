"""lineshadow — 한 줄이 꺼진 동안의 기록(이슈 #20701, 설계 7장의 1).

켜기 전에 하루치를 사람이 읽고 순서와 막힘을 확인한다. 실행이 도는 것(`running`)으로 처음 넘어갈 때 콘솔이 `note` 를 불러
`wdhome.path("heavyline", "shadow.jsonl")` 에 한 줄을 더한다 — 줄이었다면 어느 PC 를 받았나(`would`, 기다렸을 것이면 빈 글),
그때 앞에 선 수와 까닭, 같은 PC 에서 이미 돌던 행(`clash`). 원장에 없는 것(관제소 머지의 전체 시험, 배치 게이트의 타워 몫, 공개 발행)은 세지 못해
겹침은 실제보다 적게 나온다. 판정은 줄마다 그때 실제로 돌던 것 위에서 한다 — 앞의 것이 줄이었다면 다른 PC 로 갔을 일은 잇지 않아
기다림도 실제보다 적게 나온다. `bin/line-shadow` 가 센다. 실행은 바꾸지 않는다.
"""
import collections
import fcntl
import json
import os
import sys

import heavyline
import pcs
import wdhome

MAX_LINES = 20000       # 이 줄 수를 넘으면
KEEP_LINES = 10000      # 뒤 이만큼만 남긴다
TOP_WHYS = 3
CLASSES = (("merge", "머지"), ("batch", "배치"), ("session", "세션"))


def default_path():
    return wdhome.path("heavyline", "shadow.jsonl")


def note(conn, rid, *, now, board, path=None):
    """실행 `rid` 가 방금 돌기 시작했다 — 줄이 꺼져 있으면 「줄이었다면」 한 줄을 더한다. 어떤 실패도 밖으로 안 던진다(기록일 뿐이다).
    DB 는 읽기만 해서 파일을 만지는 동안 쥔 쓰기 트랜잭션이 없다."""
    try:
        import defaults
        if defaults.get(conn, "line.on"):
            return
        record = _record(conn, rid, now, board)
        if record is not None:
            append(path or default_path(), record)
    except Exception as exc:
        print(f"lineshadow: 한 줄 기록을 못 남겼다({type(exc).__name__}: {exc})", file=sys.stderr)


def _record(conn, rid, now, board):
    """`rid` 가 PC 를 받기 바로 앞의 모습으로 판정한다 — 제 행은 아직 안 도는 것으로 다시 짓고, 그 PC 에서 이미 돌던 것이 겹침이다.

    꺼진 동안의 행은 `line` 이 빈 글이라 `pcs.line_rows` 가 버린다. 자리를 기다리는 행도 제 행과 같은 꼴로 지어 줄에 세운다 —
    타워에 갈 수 있나는 종류 선언이나 세션 급으로, 다른 PC 는 늘 갈 수 있는 것으로 본다. 그래서 `--ref`·`--pc`, 사이트 값이 없는 PC,
    원격을 막은 작업본, 한 줄을 모르는 옛 판의 PC 는 가리지 못한다. 등록 이름 없이 돈 행(`pc` 가 빈 글)은 이 머신에서 돈 것으로 센다."""
    import defaults
    me = conn.execute("SELECT * FROM pc_run WHERE id=?", (rid,)).fetchone()
    if me is None:
        return None
    me = dict(me)
    here = next((p["name"] for p in board if p.get("ssh") == "local"), "")
    others = [r for r in pcs.live_runs(conn, now) if r["id"] != rid]

    def waiting(r):
        ask = r["line"] or json.dumps({"tower": r["caller"] == "session" or pcs.can_use_tower(r["repo"], r["kind"]),
                                       "remote": True, "skip": []})
        return {**r, "state": "queued", "pc": "", "called": 0, "line": ask}

    runs = [{**r, "pc": r["pc"] or here} if r["state"] == "running" else waiting(r) for r in others] + [waiting(me)]
    rows = pcs.line_rows(runs, board, now, hot_wait=defaults.get(conn, "line.hot_wait") * 60)
    after_merge = defaults.get(conn, "line.after_merge")
    would = heavyline.next_calls(rows, heavyline.open_pcs(board), now, after_merge=after_merge,
                                 skip_ahead=defaults.get(conn, "line.skip") == "next",
                                 speed=pcs.line_speed(conn, now)).get(rid, "")
    ahead, why = (0, "") if would else heavyline.place(rid, rows, now, after_merge=after_merge)
    pc = me["pc"] or here
    return {"at": pcs._stamp(now), "id": rid, "repo": me["repo"], "kind": me["kind"], "caller": me["caller"], "pc": pc,
            "would": would, "ahead": ahead, "why": why,
            "clash": [r["id"] for r in others if r["state"] == "running" and (r["pc"] or here) == pc]}


def append(path, record):
    """`record` 한 줄을 더하고, `MAX_LINES` 를 넘으면 뒤 `KEEP_LINES` 줄로 줄인다. 콘솔의 두 스레드가 같이 더할 수 있어
    옆 잠금 파일을 쥔 채 하고, 줄인 것은 새 파일을 바꿔 끼운다(읽는 쪽은 잘린 파일을 안 본다)."""
    home = os.path.dirname(path)
    wdhome.refuse_live_in_test(home, "한 줄 기록")     # 시험이 이 기계의 기록에 더하지 않게(이슈 #20411)
    os.makedirs(home, exist_ok=True)
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(path, "a+b") as f:
            f.write((json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
            f.seek(0)
            lines = f.readlines()
        if len(lines) > MAX_LINES:
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.writelines(lines[-KEEP_LINES:])
            os.replace(tmp, path)


def read(path, since=""):
    """기록 줄들 — `since`(`YYYY-MM-DD`)보다 앞의 것과 깨진 줄은 뺀다. 파일이 없으면 None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            raw = f.readlines()
    except FileNotFoundError:
        return None
    out = []
    for line in raw:
        try:
            r = json.loads(line)
            if r["at"][:10] >= since:
                out.append(r)
        except (ValueError, KeyError, TypeError):
            continue
    return out


def summary_lines(records):
    """급마다 건수·겹친 건수·줄이었다면 바로 갔을 건수와 기다렸을 건수, 그리고 가장 많은 까닭 셋."""
    out = []
    for cls, name in CLASSES:
        mine = [r for r in records if r.get("caller") == cls]
        went = sum(1 for r in mine if r.get("would"))
        out.append(f"{name} {len(mine)}건 · 겹침 {sum(1 for r in mine if r.get('clash'))} · 바로 {went} · 기다림 {len(mine) - went}")
    whys = collections.Counter(r["why"] for r in records if not r.get("would") and r.get("why"))
    if whys:
        out.append("기다린 까닭(많은 순)")
        out += [f"  {n}건 {why}" for why, n in whys.most_common(TOP_WHYS)]
    return out
