"""이어 생긴 이슈와 일(work) — 이슈 #20134 판 2, 설계서 `specs/2026-12-10-work-span-design.md` 4절.

한 일이 여러 이슈에 걸쳐 이어질 때, 세션이 곁에서 만든 이슈를 그 세션이 하던 이슈(처음 쪽)에 잇는 칸이 `issue.from_id`
다(이 PC 칸 — 팀 서버와 주고받지 않는다). 새로 만들 때는 `tracker._resolve_from` 이 채운다. 이 모듈은 그 규칙이 없던
때의 옛 행을 같은 규칙으로 한 번 채우는 명령(`backfill`)과, 이슈가 속한 일을 계산하는 `work_of`(설계서 5절), 그 일의 요약을
모든 이슈에 대해 질의 두 번으로 내는 목록용 일괄 색인 `index`, 일이 끝났을 때 한 번 보내는 「일 끝남」 알림(`notify_end`,
그물 `sweep`)과 아직 막는 것이 남았다는 한 줄(`pending_line`, 설계서 6절 「알림」)을 든다.

    python3 workspan.py backfill [--apply]     # 안 주면 수와 앞 20쌍만 찍고 쓰지 않는다

세션 집합은 모든 origin 이고(여럿이면 `launch` 만 다시 본다), 출처는 `dispose` 이거나 `cli`·`issue-new` 인 행이다.
부모 칸이 있는 행, 허브·조각·없는 이슈가 처음 쪽인 행, 처음 쪽이 더 늦게 생긴 행은 뺀다."""
import argparse
import datetime
import re
import sys
from collections import defaultdict

import chain_words
import config
import notify
import tracker

SAMPLE = 20
REVERT_SQL = "UPDATE issue SET from_id=NULL WHERE from_id IS NOT NULL"


def _forwarded(conn, ids, self_id, heads):
    """세션이 붙은 이슈 번호들 → `{처음 쪽 번호: 그 이슈가 처음 생긴 시각}`. 팀으로 올려 봉한 옛 번호는 새 번호로 바꿔
    하나로 센다(`tracker.forward_sealed`). 시각은 바꾸기 전 옛 행의 것 중 가장 이른 값이다 — 새 행의 `created` 는 올린
    시각이라, 그것으로 재면 올리기 전에 만든 이슈가 앞섬 비교에서 빠진다. 자기 자신은 바꾸기 전과 뒤 모두 뺀다."""
    out = {}
    for i in ids - {self_id}:
        t = tracker.forward_sealed(conn, i)
        if t == self_id:
            continue
        row = heads.get(i)
        created = row["created"] if row is not None else None
        if t not in out or (created is not None and (out[t] is None or created < out[t])):
            out[t] = created
    return out


def backfill_plan(conn):
    """`[(이슈 id, 처음 쪽 id)]` — `from_id IS NULL` 행만, 이슈 번호 순. 쓰지 않는다."""
    every, launch = defaultdict(set), defaultdict(set)
    for r in conn.execute("SELECT issue_id, bg_id, origin FROM issue_session WHERE bg_id<>''"):
        every[r["bg_id"][:8]].add(r["issue_id"])
        if r["origin"] == "launch":
            launch[r["bg_id"][:8]].add(r["issue_id"])
    heads = {r["id"]: r for r in conn.execute("SELECT id, kind, tags, title, created FROM issue")}
    plan = []
    for r in conn.execute(
            "SELECT id, created, src_session FROM issue"
            " WHERE from_id IS NULL AND parent_id IS NULL AND src_session<>''"
            " AND (src_kind='dispose' OR (src_kind='cli' AND src_detail='issue-new')) ORDER BY id"):
        key = r["src_session"][:8]
        ids = _forwarded(conn, every.get(key, set()), r["id"], heads)
        if len(ids) > 1:
            ids = _forwarded(conn, launch.get(key, set()), r["id"], heads)
        if len(ids) != 1:
            continue
        target, first_created = next(iter(ids.items()))
        origin = heads.get(target)
        if origin is None or first_created is None or origin["kind"] in tracker.HIDDEN_KINDS or tracker.is_hub(origin):
            continue
        if not first_created < r["created"]:
            continue
        plan.append((r["id"], target))
    return plan


def backfill(conn, *, apply=False):
    """안 쓰면 계획 수를, `apply` 면 실제로 바뀐 행 수를 돌려준다. 한 트랜잭션으로 쓰고 이미 채워진 행은 건드리지 않는다."""
    plan = backfill_plan(conn)
    if not apply:
        return len(plan)
    if not plan:
        return 0
    with conn:
        cur = conn.executemany("UPDATE issue SET from_id=? WHERE id=? AND from_id IS NULL",
                               [(origin, iid) for iid, origin in plan])
    return cur.rowcount


# ── 일 계산(설계서 5절, 시안 decisions.md 판단 8·16·29·48 과 1.4 절) ───────────────────────────────────────────────
# 걷기·막음·닫힌 때 판정은 읽어 둔 행에 대한 순수 함수(`_climb`·`_kids`·`_walk`)다 — 목록용 일괄 색인이 같은 규칙을
# DB 한 번 읽기로 다시 쓴다. 행은 늘 `issue_task` 뷰에서 읽는다(조각은 없는 이슈와 같다).

ROW_COLS = ("id, title, state, parent_id, from_id, tags, created, started_at, done_at, updated,"
            " src_kind, src_session, kind")
HUMAN_SRC = ("", "web", "ingest", "sync")      # 사람이 청한 일의 처음 이슈 출처(판단 48) — 화면·메일·동기화


def _row(conn, iid):
    r = conn.execute(f"SELECT {ROW_COLS} FROM issue_task WHERE id=?", (iid,)).fetchone()
    return dict(r) if r is not None else None


def _climb(get, iid):
    """처음 이슈 번호 — `get(id)` 는 행 dict 이나 None. 부모 칸이 있으면 부모, 없고 `from_id` 가 있으면 그것으로 올라가되
    다음 행이 없거나(지운 이슈·조각) 허브면 지금 행에서 멈춘다. 자신이 허브면 자신, 자신이 없으면 None.
    이미 본 번호를 다시 만나면(섞인 순환) 그 순환 안 가장 작은 번호다 — 어느 구성원에서 올라가도 같은 처음 이슈가 나와야
    목록용 일괄 색인의 「같은 일의 구성원은 같은 값」이 선다."""
    row = get(iid)
    if row is None:
        return None
    if tracker.is_hub(row):
        return row["id"]
    path = [row["id"]]
    seen = {row["id"]: 0}
    while True:
        nxt = row["parent_id"] or row["from_id"]       # 부모 칸이 있으면 그 행이 없어도 from_id 로 건너가지 않는다
        if not nxt:
            return row["id"]
        if nxt in seen:
            return min(path[seen[nxt]:])
        up = get(nxt)
        if up is None or tracker.is_hub(up):
            return row["id"]
        seen[nxt] = len(path)
        path.append(nxt)
        row = up


def first_of(conn, iid):
    """`iid` 가 속한 일의 처음 이슈 번호. 없는 이슈(조각 포함)면 None."""
    return _climb(lambda i: _row(conn, i), iid)


def _kids(rows):
    """`{위 이슈 id: [(link, 아래 id), …]}` — id 차례. 부모 칸이 있는 행은 `from_id` 가 있어도 부모 칸 자식으로만 걸고,
    가리키는 행이 `rows` 에 없으면 걸지 않는다(`_climb` 이 거기서 멈추는 것과 짝)."""
    kids = defaultdict(list)
    for i in sorted(rows):
        r = rows[i]
        if r["parent_id"]:
            if r["parent_id"] in rows:
                kids[r["parent_id"]].append(("parent", i))
        elif r["from_id"] and r["from_id"] in rows:
            kids[r["from_id"]].append(("from", i))
    return kids


def closed_at(row, last_launch):
    """닫힌 때 — `state == "done"` 일 때만 `max(done_at or updated, last_launch)`. 닫힌 뒤에 띄운 기록이 있으면 그 때를
    닫힌 때로 본다(decisions.md 1.4 절 — 사본 #20079). `last_launch` 는 그 이슈의 가장 늦은 세션 `created`(없으면 None)."""
    if row["state"] != "done":
        return None
    base = row["done_at"] or row["updated"]
    return max(base, last_launch) if last_launch else base


def _walk(rows, kids, sess, first):
    """처음 이슈 `first` 의 일 — 읽어 둔 행(`{id: 행 dict}`)·`_kids(rows)`·세션(`{id: (가장 이른, 가장 늦은 created)}`)만 본다.

    나무는 `first` 에서 id 차례 깊이 우선이고 본 번호는 다시 싣지 않는다(섞인 순환도 끝난다). 허브는 저마다 처음 이슈라
    구성원이 되지 않고, 처음 이슈가 허브면 아래를 걷지 않는다(`_climb` 이 허브에서 멈추는 것과 짝).
    막는 것: 처음 이슈는 막고, 부모 칸 자식은 위의 막음을 물려받고, `from` 자식은 위가 막을 때 띄웠으면(세션 행이 하나라도)
    막고 아니면 남겨 둔 것이다. 막는 것마다 막기 시작한 때(`since`, 다시 열림 판정용)와 닫힌 때(`closed`)를 단다.

    돌려주는 dict: `start`·`end`·`last_closed`·`blocking`(열린 막는 것)·`left`(열린 남겨 둔 것)·`size`·`members`
    (나무 차례 `{id, depth, link, up, launched, blocking, since, closed}`)."""
    root = rows[first]
    start = root["started_at"] or root["created"]
    members, info = [], {}
    seen = {first}
    stack = [(first, 0, "root", None)]
    while stack:
        i, depth, link, up = stack.pop()
        r = rows[i]
        span = sess.get(i)
        launched = span is not None
        if link == "root":
            blocks, since = True, start
        elif link == "parent":
            blocks, since = info[up]["blocking"], r["created"]
        else:
            blocks = info[up]["blocking"] and launched
            since = span[0] if blocks else None
        if not blocks:
            since = None
        elif up is not None and info[up]["since"] and (since is None or since < info[up]["since"]):
            since = info[up]["since"]                  # 위가 막기 시작하기 전에는 아래도 막지 않는다
        m = {"id": i, "depth": depth, "link": link, "up": up, "launched": launched, "blocking": blocks,
             "since": since, "closed": closed_at(r, span[1] if span else None)}
        info[i] = m
        members.append(m)
        if tracker.is_hub(r):
            continue
        for how, k in reversed(kids.get(i, ())):
            if k in seen or tracker.is_hub(rows[k]):
                continue
            seen.add(k)
            stack.append((k, depth + 1, how, i))
    blockers = [m for m in members if m["blocking"]]
    closes = [m["closed"] for m in blockers if m["closed"]]
    open_ids = [m["id"] for m in blockers if m["closed"] is None]
    return {"start": start,
            "end": max(closes) if not open_ids else None,
            "last_closed": max(closes) if closes else None,
            "blocking": open_ids,
            "left": [m["id"] for m in members if not m["blocking"] and m["closed"] is None],
            "size": len(members),
            "members": members}


def _reopen(members):
    """다시 열림(판단 8·16) — `{end, by, at}` 이나 None. `from` 막는 것 가운데 막기 시작한 때가 가장 늦은 것 x(시각 T, 같으면
    나무 차례 앞의 것)를 잡고, x 와 그 아래를 뺀 T 앞에 막기 시작한 막는 것이 모두 T 앞에 닫혔으면 그들의 가장 늦은 닫힌 때가
    지난 끝이다. 부모 칸 자식은 x 가 되지 않는다 — 부모 칸 후속은 닫으며 넘긴 것이라 다시 열림이 아니다."""
    cands = [m for m in members if m["link"] == "from" and m["blocking"]]
    if not cands:
        return None
    x = max(cands, key=lambda m: m["since"])
    at = x["since"]
    pos = members.index(x)
    under = {x["id"]}
    for m in members[pos + 1:]:                        # 나무 차례라 x 의 아래는 x 바로 뒤에 붙어 있다
        if m["depth"] <= x["depth"]:
            break
        under.add(m["id"])
    prior = [m for m in members if m["blocking"] and m["id"] not in under and m["since"] < at]
    if not prior or any(m["closed"] is None or not m["closed"] < at for m in prior):
        return None
    return {"end": max(m["closed"] for m in prior), "by": x["id"], "at": at}


def _requested(conn, root):
    """사람이 청한 일인가(판단 48·1.4 절) — 처음 이슈의 `src_kind` 가 비었거나 `web`·`ingest`·`sync` 이거나, 처음 이슈를 만든
    세션(`src_session` 앞 8자)이 허브 이슈의 세션(`bg_id` 앞 8자)이다."""
    if (root["src_kind"] or "") in HUMAN_SRC:
        return True
    key = (root["src_session"] or "")[:8]
    if not key:
        return False
    # 번호만 모아 낱개로 읽는다 — 일반 대화는 허브인데 뷰 `issue_task` 가 가려서, 뷰로 조인하면 대화에서 청한 일이 빠진다
    hosts = [r[0] for r in conn.execute(
        "SELECT DISTINCT issue_id FROM issue_session WHERE bg_id<>'' AND substr(bg_id,1,8)=?", (key,))]
    return any(tracker.is_hub(tracker.get(conn, i)) for i in hosts)


def _load(conn, first, root):
    """처음 이슈 아래 행을 깊이마다 한 번 읽어 `{id: 행 dict}` 로. 허브 아래는 읽지 않는다."""
    rows = {first: root}
    frontier = [] if tracker.is_hub(root) else [first]
    while frontier:
        q = ",".join("?" * len(frontier))
        found = conn.execute(
            f"SELECT {ROW_COLS} FROM issue_task WHERE parent_id IN ({q}) OR (from_id IN ({q}) AND parent_id IS NULL)",
            frontier + frontier).fetchall()
        frontier = []
        for r in found:
            if r["id"] in rows:
                continue
            rows[r["id"]] = dict(r)
            if not tracker.is_hub(r):
                frontier.append(r["id"])
    return rows


def _sessions(conn, ids=None):
    """`{이슈 id: (가장 이른, 가장 늦은 세션 created)}` — `ids` 를 안 주면 모든 이슈(목록용 일괄 색인)."""
    if ids is None:
        where, args = "", []
    else:
        where, args = f" WHERE issue_id IN ({','.join('?' * len(ids))})", list(ids)
    return {r[0]: (r[1], r[2]) for r in conn.execute(
        f"SELECT issue_id, MIN(created), MAX(created) FROM issue_session{where} GROUP BY issue_id", args)}


def work_of(conn, iid):
    """`iid` 가 속한 일(판단 29 의 키) — 없는 이슈면 None. 저장하지 않고 부를 때마다 계산한다(판단 8)."""
    first = first_of(conn, iid)
    if first is None:
        return None
    root = _row(conn, first)
    rows = _load(conn, first, root)
    w = _walk(rows, _kids(rows), _sessions(conn, rows), first)
    head = w["members"][0]
    return {
        "first": {"id": first, "title": root["title"], "state": root["state"], "closed_at": head["closed"]},
        "start": w["start"],
        "end": w["end"],
        "last_closed": w["last_closed"],
        "reopen": _reopen(w["members"]),
        "blocking": w["blocking"],
        "left": w["left"],
        "size": w["size"],
        "members": [{"id": m["id"], "title": rows[m["id"]]["title"], "state": rows[m["id"]]["state"],
                     "depth": m["depth"], "link": m["link"], "up": m["up"], "launched": m["launched"],
                     "blocking": m["blocking"], "closed": m["closed"]} for m in w["members"]],
        "requested": _requested(conn, root),
    }


def index(conn):
    """목록용 일괄 색인(설계서 5절 「DB 한 번 읽기」) — `{이슈 id: Brief}`. 질의는 둘(`issue_task` 행 전부, 세션 MIN/MAX 전부)이고
    걷기·막음·끝 판정은 `work_of` 와 같은 순수 함수(`_climb`·`_kids`·`_walk`)를 그대로 부른다.

    Brief 는 평범한 dict 다 — 목록 행이 화면 캐시(JSON)를 오가면 NamedTuple 은 list 가 된다(이슈 #20209). 키: `first`·
    `first_state`·`first_closed`·`start`·`end`·`blocking`(열린 막는 것)·`left`(열린 남겨 둔 것)·`size`·`ids`(구성원 전부,
    나무 차례)·`blocks`(이 이슈가 막는 것인가). 같은 일의 구성원은 `blocks` 말고 같은 값을 나눈다. 구성원이 하나뿐인 일은
    넣지 않는다 — 목록은 그런 이슈에 조각을 안 단다. 행 시트 맨 위 세 줄(판단 36)이 같은 글(`span_lines`)을 쓰도록
    `first_title`·`last_closer`·`reopen` 도 싣는다 — 이미 걸은 나무에서 나오는 값이라 읽기가 늘지 않는다. `requested`·`members` 는 싣지 않는다(상세의 몫)."""
    rows = {r["id"]: dict(r) for r in conn.execute(f"SELECT {ROW_COLS} FROM issue_task")}
    groups = defaultdict(list)
    kids, sess = _kids(rows), _sessions(conn)
    for i, r in rows.items():
        if r["parent_id"] or r["from_id"] or i in kids:         # 아무와도 안 이어진 이슈는 혼자다 — 어차피 안 넣는다
            groups[_climb(rows.get, i)].append(i)
    out = {}
    for first, got in groups.items():
        if len(got) < 2:
            continue
        w = _walk(rows, kids, sess, first)
        head = w["members"][0]
        shared = {"first": first, "first_state": rows[first]["state"], "first_closed": head["closed"],
                  "start": w["start"], "end": w["end"], "blocking": w["blocking"], "left": w["left"],
                  "size": w["size"], "ids": [m["id"] for m in w["members"]], "first_title": rows[first]["title"],
                  "last_closer": _closer_of(w["members"], w["end"], first)}
        back = _reopen(w["members"])
        for m in w["members"]:                          # 목록 칸은 구성원마다 제 것(한 행을 고쳐도 남의 행이 안 바뀐다)
            out[m["id"]] = {**shared, "blocking": list(w["blocking"]), "left": list(w["left"]),
                            "ids": list(shared["ids"]), "blocks": m["blocking"], "reopen": dict(back) if back else None}
    return out


# ── 조각 글(decisions.md 2.3 절·판단 22·26·27·51~58) ────────────────────────────────────────────────────────────
# 목록·거르기 줄·상세 머리·행 시트·검색 창이 같은 낱말을 쓰게 글을 여기 한 곳에서 짓는다(판단 27). 모두 순수 함수고,
# `index` 의 요약 dict(Brief)와 `work_of` 의 dict 를 둘 다 받는다 — 꼴이 다른 둘을 `_view` 가 한 꼴로 읽는다.

_FILTER_ONE = re.compile(r"#?(\d+)")
PILL_CLOSED_PENDING = "닫힘 · 일 아직"
LEFT_TITLE_TAIL = " — 띄우기 전에는 일의 끝을 막지 않는다"


def _view(x):
    """요약 dict 나 `work_of` dict 를 `(처음 이슈, 처음 이슈 상태, 처음 이슈 닫힘, 끝, 막는 것, 남겨 둔 것, 크기, 시작)` 로."""
    f = x["first"]
    if isinstance(f, dict):                              # work_of 꼴
        return (f["id"], f["state"], f["closed_at"], x["end"], list(x["blocking"]), list(x["left"]), x["size"], x["start"])
    return (f, x["first_state"], x["first_closed"], x["end"], list(x["blocking"]), list(x["left"]), x["size"], x["start"])


def _more(blocking):
    """`#M` 와 둘 이상이면 ` 외 n건` — 막는 것이 없으면 ''(방어)."""
    return chain_words.blockers_more(blocking)


def list_frag(b, row_id):
    """목록 꼬리 글 맨 앞 조각(2.3 절 다섯 경우) — 없으면 ''. 처음 이슈 행은 자기를 빼고 본다(판단 51): 다른 막는 것 → 남겨 둔
    것 → 끝 시각. 구성원 행은 「처음 #N」(안 띄운 열린 것은 「 · 남겨 둠」, 판단 58)."""
    first, state, closed, end, blocking, left, _size, _start = _view(b)
    if row_id != first:
        return f"처음 #{first}" + (" · 남겨 둠" if row_id in left else "")
    k = len(left)
    if end:                                              # 일 끝남(경우 3·5)
        words = []
        if end[:16] != (closed or "")[:16]:
            words.append(f"일 끝남 {chain_words.clock_text(end)}")
        elif k:
            words.append("일 끝남")
        if k:
            words.append(f"남겨 둠 {k}건")
        return " · ".join(words)
    if state == "done":                                  # 닫힘 + 일 아직(경우 2)
        return f"일 아직 · 막는 것 {_more(blocking)} · 이슈 닫힘 {chain_words.clock_text(closed)}"
    others = [i for i in blocking if i != first]         # 열림(경우 1)
    if others:
        return f"일 아직 · 막는 것 이 이슈 외 {len(others)}건"
    return f"남겨 둠 {k}건" if k else ""


def list_title(b, row_id):
    """데스크톱 꼬리 글 `title` 에 이을 글(판단 57) — 처음 이슈 행만: 「막는 것: #a · #b」와 「남겨 둔 것: #c — …」를 줄바꿈으로 잇는다(빈 쪽은 뺀다).
    열린 처음 이슈의 막는 것이 그 이슈 하나뿐이면 「막는 것」 줄을 뺀다 — 꼬리·값 표도 「일 아직」을 안 세운다(`row_parts`, 이슈 #20284 규칙 6)."""
    first, state, _closed, end, blocking, left, _size, _start = _view(b)
    if row_id != first:
        return ""
    words = []
    if blocking and not (not end and state != "done" and blocking == [first]):
        words.append("막는 것: " + " · ".join(f"#{i}" for i in blocking))
    if left:
        words.append("남겨 둔 것: " + " · ".join(f"#{i}" for i in left) + LEFT_TITLE_TAIL)
    return "\n".join(words)


def _block_words(blocking):
    """막는 것 번호 글 — 작은 번호부터 둘까지 「#a · #b」, 셋부터 「#a 외 n건」."""
    nums = sorted(blocking)
    if len(nums) <= 2:
        return " · ".join(f"#{i}" for i in nums)
    return _more(nums)


def row_parts(b, row_id):
    """목록 꼬리 앞·뒤 값(이슈 #20284 S1) — `list_frag` 의 경우 갈래를 그대로 따라 글 한 줄 대신 값으로 가른다. 키: `block`(「일 아직」 뒤
    막는 것 글, 없으면 ''), `wait`(「일 아직」을 앞에 세우나), `first`(처음 이슈 번호 — 구성원 행만), `left_n`(남겨 둔 것 수 — 처음 이슈 행만),
    `left_mark`(구성원 행이 안 띄운 남겨 둔 것인가), `end`(「일 끝남 MM-DD HH:MM」·「일 끝남」·''). 「이슈 닫힘 …」은 싣지 않는다(S5)."""
    first, state, closed, end, blocking, left, _size, _start = _view(b)
    out = {"block": "", "wait": False, "first": None, "left_n": 0, "left_mark": False, "end": ""}
    if row_id != first:
        out["first"] = first
        out["left_mark"] = row_id in left
        return out
    k = out["left_n"] = len(left)                        # 남겨 둔 것 수는 처음 이슈 행 어디서나 싣는다(열림·닫힘·막힘 무관)
    if end:                                              # 일 끝남(경우 3·5)
        if end[:16] != (closed or "")[:16]:
            out["end"] = f"일 끝남 {chain_words.clock_text(end)}"
        elif k:
            out["end"] = "일 끝남"
        return out
    if state == "done":                                  # 닫힘 + 일 아직(경우 2) — 닫힌 때는 싣지 않는다
        out["wait"] = True
        out["block"] = _block_words(blocking)
        return out
    others = sorted(i for i in blocking if i != first)   # 열림(경우 1)
    if others:
        out["wait"] = True
        out["block"] = ("이 이슈와 " + _more(others)) if first in blocking else _block_words(others)
        return out
    return out


def filter_head(b):
    """거르기 한 줄의 앞부분(판단 56) — 「#N · 일 아직 — 막는 것 #M(외 n건)(· 남겨 둠 k건)」, 끝난 일은 「#N · 일 끝남 MM-DD HH:MM(· 남겨 둠 k건)」.
    줄 뒤쪽(수)은 목록마다 달라 `filter_line` 이 잇는다 — 화면이 곧바로 거를 때(`data-works`)는 이 앞부분만 싣고 수는 스크립트가 센다."""
    first, _state, _closed, end, blocking, left, _size, _start = _view(b)
    if end:
        head = f"#{first} · 일 끝남 {chain_words.clock_text(end)}"
    else:
        head = f"#{first} · 일 아직" + (f" — 막는 것 {_more(blocking)}" if blocking else "")
    if left:
        head += f" · 남겨 둠 {len(left)}건"
    return head


def filter_line(b, shown):
    """거르기 칸 아래 한 줄(판단 56) — 「#N · 일 아직 — 막는 것 #M(외 n건)(· 남겨 둠 k건) · 이 일 S건 가운데 목록에 T건」,
    끝난 일은 「#N · 일 끝남 MM-DD HH:MM(· 남겨 둠 k건) · …」. `shown` 이 0 이어도 같은 줄이다 — 0건 줄과 길잡이는 지금 있는
    화면이 따로 낸다."""
    return f"{filter_head(b)} · 이 일 {_view(b)[6]}건 가운데 목록에 {shown}건"


def brief_first(b):
    """요약(`index` 값이든 `work_of` 값이든)의 처음 이슈 번호."""
    return _view(b)[0]


def first_attr(work):
    """` data-first="N"` — 행 이슈가 든 일(이슈 둘 이상)의 처음 이슈 번호(이슈 #20134 판단 46). 칸 글이 이 번호와 **같으면** 그 일의 행이 모두
    걸린다(`tracker.filter_match(first=)`·`wdFilter.match`). 이슈 하나뿐인 일·이슈 없는 행은 ''. 요약은 `workspan.index` 값(평범한 dict)."""
    return f' data-first="{brief_first(work)}"' if work else ""


def lone_number(q):
    """칸 글이 번호 하나(앞 `#` 있어도)면 그 번호(int), 아니면 None — 일 상태 한 줄이 설 수 있는 글(판단 56)."""
    m = _FILTER_ONE.fullmatch((q or "").strip())
    return int(m.group(1)) if m and str(int(m.group(1))) == m.group(1) else None      # 앞 0 이 붙은 글은 번호가 아니다(화면과 같은 비교)


def filter_work(works, q):
    """칸 글이 이슈 둘 이상인 일의 **처음 이슈 번호**(앞 `#` 있어도, 낱말 하나)이면 그 일의 요약(`index` 의 값), 아니면 None(판단 56).
    구성원 번호·이슈 하나뿐인 일의 번호·앞자리만 맞는 번호(`2005` 로 `20059`)에는 서지 않는다 — `index` 가 하나뿐인 일을 안 싣고,
    구성원 값은 `first` 가 제 번호가 아니다."""
    n = lone_number(q)
    if n is None:
        return None
    b = works.get(n)
    return b if b is not None and brief_first(b) == n else None


def members_of_first(conn, nums, works=None):
    """`{번호: [그 일 구성원 번호…]}` — 번호가 이슈 둘 이상인 일의 처음 이슈일 때만 든다(거르기 칸 서버 맞춤, 판단 46). 하나도 없으면
    색인을 읽지 않는다. `works` 는 요청이 이미 지은 일 색인(`index` 값) — 주면 다시 짓지 않는다(한 요청에 한 번, 머지 전 리뷰 Important 2)."""
    nums = [n for n in dict.fromkeys(nums)]
    if not nums:
        return {}
    works = index(conn) if works is None else works
    return {n: list(works[n]["ids"]) for n in nums if n in works and works[n]["first"] == n}


def pending_ids(works):
    """일 색인(`index` 값)에서 닫혔는데 일이 안 끝난 처음 이슈 번호 묶음 — 목록의 「닫힘 · 일 아직」 칩(이슈 #20270)이 「끝남」에서 빼고 따로
    세는 이슈다. 행 낱말(`pill_word`)과 같은 판정이라 칩 수와 행 글자가 갈리지 않는다."""
    return {i for i, b in works.items() if pill_word(b, i)}


def pending_in(conn, chain):
    """사슬 구성원 행들 가운데 닫혔는데 일이 안 끝난 처음 이슈 번호 묶음 — `pending_ids(index(conn))` 와 같은 판정을 닫힌 구성원만 재어 낸다
    (라이브 자료의 가장 큰 사슬 23건에서 1ms 아래, 색인은 32ms — 이슈 #20657). 다 닫힌 사슬은 떼어 낼 것이 없어 재지 않는다."""
    if all(m["state"] == "done" for m in chain):
        return set()
    return {m["id"] for m in chain if m["state"] == "done" and pending_word(conn, m["id"])}


def warn(where, exc):
    """일 층이 터진 것을 stderr 한 줄로 남긴다 — 부르는 화면은 일 없이 산다(「일 아직」이 조용히 「완료」로 떨어진 까닭을 로그에서 찾게)."""
    print(f"[workspan] {where}: 일 층 실패(일 없이 그린다): {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)


def waiting_ids(works):
    """닫혔는데 일이 안 끝난 처음 이슈 번호들(`works` 는 `index` 의 값) — 목록이 사슬에서 떼어 제 행으로 세우고, 그 행은 끝남 탭에 선다."""
    return {b["first"] for b in works.values() if b["first_state"] == "done" and not b["end"]}


def safe_index(conn, where="index"):
    """`index` 를 읽되 일 층이 터지면 stderr 한 줄(`warn`)을 남기고 `{}` — 목록을 짓는 화면이 일 요약 하나 때문에 죽지 않게 한다.
    `where` 는 로그에 남길 부른 자리."""
    try:
        return index(conn)
    except Exception as e:  # noqa: BLE001
        warn(where, e)
        return {}


def pill_word(work_or_brief, row_id):
    """처음 이슈 행의 상태 낱말 — 닫혔는데 일이 안 끝났으면 「닫힘 · 일 아직」, 아니면 None(부르는 쪽이 지금 낱말을 쓴다)."""
    first, state, _closed, end, _blocking, _left, _size, _start = _view(work_or_brief)
    return PILL_CLOSED_PENDING if row_id == first and state == "done" and not end else None


def _pending_only(conn, first):
    """처음 이슈 `first` 가 닫혔는데 일이 안 끝났나 — 걷기만 하고 `work_of` 의 사람이 청했나(`_requested`, 세션 표 훑기)는 안 잰다(낱말에 안 쓴다)."""
    root = _row(conn, first)
    if root is None or root["state"] != "done":
        return False
    rows = _load(conn, first, root)
    w = _walk(rows, _kids(rows), _sessions(conn, rows), first)
    return not w["end"]


def pending_word(conn, iid):
    """`iid` 한 건의 상태 낱말 — 닫힌 처음 이슈인데 일이 안 끝났으면 「닫힘 · 일 아직」, 아니면 None(부르는 쪽이 지금 낱말을 쓴다). 처음 이슈가
    아닌 이슈는 위로 올라가기만 하고(`first_of`) 일을 계산하지 않는다 — 검색 창·번호 이동처럼 한 번에 몇 건만 보는 읽기 전용 자리가 쓴다.
    닫힌 처음 이슈만 나무를 걷고, `work_of` 의 사람이 청했나(`_requested`)는 안 잰다(낱말에 안 쓴다 — 머지 전 리뷰 Minor).
    일 층이 터져도 부르는 화면을 죽이지 않는다(None, stderr 한 줄)."""
    try:
        if first_of(conn, iid) != iid:
            return None
        return PILL_CLOSED_PENDING if _pending_only(conn, iid) else None
    except Exception as e:  # noqa: BLE001 — 낱말 하나 때문에 검색·이동이 죽으면 안 된다
        warn(f"pending_word #{iid}", e)
        return None


def waiting_on(conn, ids):
    """`ids`(이슈와 그 사슬 구성원) 가운데 하나라도 끝나야 일이 끝나는 닫힌 처음 이슈 번호들, 작은 번호부터 — 오른쪽 판의 「기다리는 이슈」. 목록은 행이
    다 있어 `flow_view._held` 가 행에서 찾고, 판은 행이 하나뿐이라 여기서 읽는다. 일 층이 터지면 빈 목록이다(stderr 한 줄)."""
    try:
        ids = set(ids)
        out = []
        for first in sorted({first_of(conn, i) for i in ids} - ids - {None}):
            if pending_word(conn, first) and ids & set(work_of(conn, first)["blocking"]):
                out.append(first)
        return out
    except Exception as e:  # noqa: BLE001 — 값 한 줄 때문에 판이 죽으면 안 된다
        warn("waiting_on", e)
        return []


def preview_meta(work, row_id):
    """검색 미리보기 메타 줄(판단 49) — 이슈 둘 이상인 일의 닫힌 처음 이슈만: 일이 아직이면 「이슈 닫힘 MM-DD HH:MM · 일 아직 — 막는 것 #M · 이 일 S건」,
    끝났으면 「완료 · 일 끝남 MM-DD HH:MM」. 그 밖은 ''(부르는 쪽이 지금 낱말을 쓴다)."""
    first, state, closed, end, blocking, _left, size, _start = _view(work)
    if row_id != first or state != "done" or size < 2:
        return ""
    if end:
        return f"완료 · {WORD_ENDED} {chain_words.clock_text(end)}"
    return f"이슈 닫힘 {chain_words.clock_text(closed)} · {WORD_PENDING} — 막는 것 {_more(blocking)} · 이 일 {size}건"


WORD_PENDING = "일 아직"
WORD_ENDED = "일 끝남"


def span_words(a, b):
    """두 시각 사이 기간(판단 15) — 60분 미만 「n분」, 48시간 미만 「n시간」(10시간 미만이면 남은 분까지), 그 위 「n일 m시간」."""
    m = round((datetime.datetime.fromisoformat(b[:19]) - datetime.datetime.fromisoformat(a[:19])).total_seconds() / 60)
    if m < 60:
        return f"{m}분"
    h, mm = divmod(m, 60)
    if h < 48:
        return f"{h}시간" + (f" {mm}분" if mm and h < 10 else "")
    d, hh = divmod(h, 24)
    return f"{d}일" + (f" {hh}시간" if hh else "")


def _closer_of(members, end, first):
    """걸어 둔 나무(`_walk` 의 members)에서 일을 끝낸 막는 것 — 닫힌 때가 일 끝인 막는 것, 못 찾으면 처음 이슈."""
    return next((m["id"] for m in members if m["blocking"] and m.get("closed") == end), first)


def last_closer(work):
    """일을 끝낸 막는 것 번호 — `work_of` 값은 나무에서, 목록 요약(`index`)은 싣고 있는 `last_closer` 에서."""
    if "last_closer" in work:
        return work["last_closer"]
    return _closer_of(work["members"], work["end"], work["first"]["id"])


def first_title(work):
    """일의 처음 이슈 제목 — `work_of` 값이든 목록 요약이든."""
    f = work["first"]
    return f["title"] if isinstance(f, dict) else work["first_title"]


def first_state(work):
    """일의 처음 이슈 상태(`open`·`done` …) — `work_of` 값이든 목록 요약이든(이슈 #20284 펼친 자리의 처음 이슈 줄)."""
    return _view(work)[1] or ""


def first_closed(work):
    """처음 이슈가 닫힌 시각 「MM-DD HH:MM」 — 안 닫혔으면 ''. 값 표 「닫힌 때」 줄이 행의 닫힌 때 글이 없을 때 쓴다(이슈 #20284 S4·S5)."""
    _first, state, closed, *_rest = _view(work)
    return chain_words.clock_text(closed) if state == "done" and closed else ""


def span_lines(work, *, drop_closed=False, drop_block=False):
    """계보 카드 맨 위 세 줄의 글(판단 14~16) — `{"start": "MM-DD HH:MM", "end": (굵게, 나머지), "subs": [작은 줄…]}`.
    끝났으면 끝 칸은 「12-10 10:19」 + 「 · 시작부터 …」, 작은 줄은 「마지막으로 닫힌 것 #N」과(처음 이슈가 다른 분에 닫혔으면) 「처음 이슈는
    … 에 닫혔다」. 아직이면 「아직」 + 「 · 막는 것 n건」, 작은 줄은 「처음 이슈는 … 에 닫혔지만 일은 아직이다」와 다시 열림(판단 16:
    「… 에 한 번 끝났다가 #N 를 … 에 띄워 다시 열렸다」).

    drop_closed·drop_block: 위에 값 표(`flow_view.value_table`)가 서는 행 시트·오른쪽 판에서 그 표가 이미 든 값 — 처음 이슈 닫힌 때 작은 줄과
    「 · 막는 것 n건」 — 을 뺀다(이슈 #20284 S4, 같은 값이 두 번 서지 않게). 계보 카드는 둘 다 거짓이다."""
    clock = chain_words.clock_text
    first, state, closed, end, blocking, _left, _size, start = _view(work)
    out = {"start": clock(start), "subs": []}
    if end:
        out["end"] = (clock(end), f" · 시작부터 {span_words(start, end)}")
        out["subs"].append(f"마지막으로 닫힌 것 #{last_closer(work)}")
        if state == "done" and closed and closed[:16] != end[:16] and not drop_closed:
            out["subs"].append(f"처음 이슈는 {clock(closed)} 에 닫혔다")
        return out
    out["end"] = ("아직", "" if drop_block else f" · 막는 것 {len(blocking)}건")
    if state == "done" and closed and not drop_closed:
        out["subs"].append(f"처음 이슈는 {clock(closed)} 에 닫혔지만 일은 아직이다")
    back = work.get("reopen")
    if back:
        out["subs"].append(f"{clock(back['end'])} 에 한 번 끝났다가 #{back['by']} 를 {clock(back['at'])} 에 띄워 다시 열렸다")
    return out


def head_work(work, row_id):
    """일 한 줄 `(알약 갈래, 알약 글, 글)` 이나 None. 이슈 하나뿐인 일(판단 21)·읽기 실패는 None.
    일 알약(「일 아직」·「일 끝남」) + 「처음 이슈 #N · …」. 상세 머리에는 이 줄이 없다(이슈 #20621) — 남은 부르는 곳은
    `flow_view._work_info` 하나이고, None 인지로 판·시트에 일 두 줄을 낼지만 가른다."""
    if not work or "error" in work or work["size"] < 2:
        return None
    first, _state, _closed, end, blocking, _left, size, start = _view(work)
    clock = chain_words.clock_text
    who = f"처음 이슈 · 이 일 {size}건" if row_id == first else f"처음 이슈 #{first}"
    if end:
        return ("ok", WORD_ENDED, f"{clock(end)} · {who} · {clock(start)} 시작 · {span_words(start, end)}")
    return ("idle", WORD_PENDING, f"{who} · {clock(start)} 시작 · 막는 것 {len(blocking)}건")


# ── 일 끝남 알림(설계서 6절 「알림」, 승인 20134.7 답 3) ───────────────────────────────────────────────────────────
# 종류 `work_done` 은 요구다(`notify.NOTICE_KINDS` 밖) — 통지면 기본 설정(`phone_notice=hold`)에서 폰에 안 가고 알림 배지에도
# 안 남는다. dedup 열쇠는 다시 열림 세대(`dedup_key`)라 같은 세대는 한 번이고, 정말 다시 열렸다 끝나면 한 번 더 간다.

WORK_DONE_TITLE = "#{n} 일 끝남"
WORK_AGAIN_TITLE = "#{n} 일 다시 끝남"
PENDING_TAIL = "일이 끝나면 따로 알린다."


def is_target(work):
    """「일 끝남」을 보낼 일인가 — 사람이 청한 일이고 구성원이 둘 이상(하나뿐인 일은 사슬 완주가 그대로 알린다). 끝났는지는
    안 본다. 「일이 끝나면 따로 알린다」 약속(사슬 완주 제목 고침·`pending_line`)도 이 판정 하나를 따른다 — 대상이 아닌 일에
    약속을 달면 일 끝남이 끝내 안 온다."""
    return bool(work and "error" not in work and work["requested"] and work["size"] >= 2)


def wants_end(work):
    """「일 끝남」을 지금 보낼 때인가 — 대상(`is_target`)이고 끝났다."""
    return is_target(work) and bool(work["end"])


def done_body(work):
    """「일 끝남」 알림 본문 — 처음 이슈 제목, 일 시작, 막는 것 수, 마지막으로 닫힌 막는 것(닫힌 때가 `end` 인 것).
    수는 `size` 가 아니라 막는 것만 센다 — 남겨 둔 것은 열려 있을 수 있어 「모두 닫혔다」가 거짓이 된다(판단 48)."""
    start = work["start"] or ""
    last = last_closer(work)
    return (f"{work['first']['title']} — {start[5:10]} {start[11:16]} 시작, "
            f"이슈 {sum(1 for m in work['members'] if m['blocking'])}건이 모두 닫혔다(마지막 #{last})")


def dedup_key(work):
    """「일 끝남」 dedup 열쇠 — `work_done:{처음 이슈}:{다시 열린 때, 없으면 일 시작}`. 끝 시각으로 걸지 않는다: 닫힌 때는
    닫힌 뒤 붙은 세션(머지 빨강 수리 `origin='repair'` 등)으로 늦춰져 끝이 움직이고, 그러면 그물이 같은 끝을 새 끝으로 보고 두 번
    울린다(사본 실측 — 대상 일 10건의 끝이 움직였다). `reopen.at` 은 가장 이른 세션 시각이라 진짜 다시 열림에서만 바뀐다."""
    gen = work["reopen"]["at"] if work["reopen"] else work["start"]
    return f"work_done:{work['first']['id']}:{gen}"


def _send_end(conn, work, *, now=None, emit=None):
    """`work` 가 대상이면 「일 끝남」(다시 열렸던 일이면 「다시 끝남」) 한 건 — 보냈으면 True.

    같은 세대(`dedup_key`)를 이미 알렸으면(`notify._seen` — 보냈거나 사람이 정한 게이트에 막힌 행) 부르지 않는다. `emit` 의
    dedup 도 같은 판정이지만 막힌 행을 원장에 하나씩 더 쌓는다 — 닫기 처리기와 5분 그물이 같은 일을 거듭 보면 원장이 「중복」 행으로 찬다."""
    if not wants_end(work):
        return False
    first = work["first"]["id"]
    key = dedup_key(work)
    if notify._seen(conn, key, now or notify._now()):
        return False
    title = (WORK_AGAIN_TITLE if work["reopen"] else WORK_DONE_TITLE).format(n=first)
    send = emit or notify.emit
    return bool(send("work_done", title, body=done_body(work),
                     url=f"{config.OPS_SVC_BASE}/issues/{first}#lineage", issue_id=first,
                     dedup=key, tags=["checkered_flag"], now=now,
                     about="", gist=("다시 열렸던 일이 또 끝났다" if work["reopen"] else "일이 끝났다")
                     + f" — 이슈 {sum(1 for m in work['members'] if m['blocking'])}건이 모두 닫혔다"))


def notify_end(conn, iid, *, now=None, emit=None):
    """`iid` 가 속한 일이 끝났고 사람이 청한 일이며 구성원이 둘 이상이면 「일 끝남」을 보낸다 — 보냈으면 True.
    `now` 는 원장 시각(`notify.emit` 의 `now`), `emit` 은 시험이 바꿔 끼우는 자리다(기본 `notify.emit`)."""
    return _send_end(conn, work_of(conn, iid), now=now, emit=emit)


def pending_line(work, self_id):
    """아직 막는 것이 남았다는 한 줄 — `self_id` 말고 열린 막는 것이 있으면 「일 아직 — 막는 것 #M(외 n건). …」, 없으면 ''.
    결과 리포트 알림 본문 첫 줄이다(일이 없거나 계산이 실패했거나 「일 끝남」 대상이 아니면 '' — `is_target`)."""
    if not is_target(work):
        return ""
    rest = [i for i in work["blocking"] if i != self_id]
    if not rest:
        return ""
    more = f"(외 {len(rest) - 1}건)" if len(rest) > 1 else ""
    return f"일 아직 — 막는 것 #{rest[0]}{more}. {PENDING_TAIL}"


def sweep(conn, *, now=None, minutes=30):
    """닫기 처리기 밖의 닫기 길(동기화·관리인·화면 상태 바꾸기 등)을 잡는 그물 — 감시 tick 이 5분마다 부른다.

    `done_at` 이 최근 `minutes` 분 안인 이슈마다 그 일을 보고(같은 처음 이슈는 한 번) 「일 끝남」을 보낸다. 일 끝이 그 창보다
    앞이면 건너뛴다 — 오래전에 끝난 일의 남겨 둔 것을 지금 닫았다고 「일 끝남」이 늦게 가면 안 된다. 같은 세대는 dedup 이 막아
    닫기 처리기가 이미 보낸 것은 다시 안 간다. 보낸 것을 한 줄씩 돌려준다. `now` 는 `YYYY-MM-DDTHH:MM:SS`(기본 지금)."""
    at = now or datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    cut = (datetime.datetime.fromisoformat(at) - datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S")
    seen, out = set(), []
    for r in conn.execute("SELECT id FROM issue_task WHERE state='done' AND done_at>=? ORDER BY id", (cut,)).fetchall():
        first = first_of(conn, r["id"])
        if first is None or first in seen:
            continue
        seen.add(first)
        work = work_of(conn, first)
        if not wants_end(work) or work["end"] < cut:
            continue
        if _send_end(conn, work, now=now):
            out.append(f"일 끝남 알림 #{first} (마지막 닫힘 {work['end']})")
    return out


def main(argv=None, conn=None):
    ap = argparse.ArgumentParser(prog="workspan.py", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    bf = sub.add_parser("backfill", help="옛 행의 from_id 채우기")
    bf.add_argument("--apply", action="store_true", help="실제로 쓴다(안 주면 수와 앞 20쌍만 찍는다)")
    args = ap.parse_args(argv)
    own = conn is None
    if own:
        conn = tracker.connect()
    try:
        if args.apply:
            print(f"쓴 수: {backfill(conn, apply=True)}")
        else:
            plan = backfill_plan(conn)
            print(f"채울 수: {len(plan)} (쓰지 않았다 — 쓰려면 --apply)")
            for iid, origin in plan[:SAMPLE]:
                print(f"  #{iid} <- #{origin}")
        print(f"되돌리기: {REVERT_SQL}")
    finally:
        if own:
            conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
