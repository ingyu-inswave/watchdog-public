"""이슈 그림의 자료(이슈 #20806) — 화면 둘이 쓴다: 「이슈 둘레」(한 이슈와 거기 이어진 것)와 「최근 2주」(두 주 동안 난 이슈가 무엇에서
갈라져 나왔는지).

둘레의 설계는 `specs/2026-12-29-issue-around-20806-design.md` 2절, 「최근 2주」는 `specs/2026-12-30-issue-river-20806-design.md`
2절이고, 응답 꼴은 각각 같은 이름 계획서의 「응답 꼴」 절이다. 이음은 다섯이다:
이어 생김(부모 칸, 없으면 `from_id`), 큰 창에서 나옴(둘 다 없고 만든 세션이 큰 창에 붙어 있던 것), 요건, 선행, 언급(`#번호`).
`load` 는 트래커를 한 번 읽어 `Graph` 를 만들고 `around`·`find`·`counted`·`span`·`river` 는 그것만 본다. `worth` 는 이슈 상세를 그릴 때마다 부르므로
따로 색인만 읽는다 — 두 길이 같은 이음을 보는지는 `tests/test_issuegraph.py` 가 견준다.

팀으로 올려 봉한 옛 번호(설계 2.4)는 점이 아니다. 옛 번호를 가리키는 것은 모두 새 번호로 돌리고, 새 행이 비운 부모·처음 칸은
옛 행 것을 물려받는다.
"""
import datetime
import re
import threading
import unicodedata
from collections import Counter, defaultdict
from typing import NamedTuple

import secretary_ledger
import tracker

TITLE_MAX = 110
FIND_MAX = 30
DAYS = 14                           # 「최근 2주」의 두 주. 지난 두 주는 꽉 찬 열나흘, 지금의 두 주는 앞 열나흘에 오늘을 더한 열다섯 칸
RIVER_MAX = 1000                    # 한 두 주에 그려 보내는 이슈의 상한
_CHUNK = 500                        # `IN (…)` 한 번에 넣는 번호
_COLS = ", ".join("i." + c for c in ("id", "title", "state", "parent_id", "from_id", "req_id", "src_session", "tags", "kind",
                                     "created", "done_at", "updated", "end_kind"))
_MENTION = re.compile(r"(?<![\w/&])#(\d{1,5})(?!\d|\.\d)")

# 본문은 커서 `updated` 가 바뀐 이슈만 다시 읽는다. 운영은 GIL 없는 파이썬이라 여러 요청이 함께 들어온다 — 한번 내건 dict 는
# 고치지 않고 통째로 갈아 끼우며, 갈아 끼우기와 집어 가기만 잠근다. 번호만 들고 본문은 들지 않는다.
_lock = threading.Lock()
_cache = ("", {})                   # (DB 파일, {번호: (updated, 적은 번호들)})


def _marks(values):
    return ",".join("?" * len(values))


def _cut(title):
    return title if len(title) <= TITLE_MAX else title[:TITLE_MAX - 1] + "…"


def _point(value, moved, me):
    """칸이 가리키는 번호를 지금 번호로 — 비었거나 자신이면 None. 그 이슈가 있는지는 부르는 쪽이 본다."""
    if not value:
        return None
    value = moved.get(value, value)
    return None if value == me else value


def _pick(rows, moved, attached, me):
    """만든 세션이 붙어 있던 이슈(붙은 차례) 가운데 `me` 보다 먼저 난 마지막 것의 지금 번호. 뒤에 붙은 것에는 만든 뒤의 이슈가 섞인다.
    먼저는 번호가 아니라 난 때(`created`, 같으면 번호)다 — 팀에 올린 이슈는 팀 번호가 작다. `rows` 는 `_merge` 를 거친 것이어야 한다."""
    mine = (rows[me]["created"], me)
    now = (moved.get(n, n) for n in attached)
    older = [k for k in now if k in rows and (rows[k]["created"], k) < mine]
    return older[-1] if older else None


def _seals(conn):
    """`{옛 번호: 끝 번호}` — 팀으로 올려 봉한 것, 번호가 작은 옛 것부터. 올린 것을 또 올렸으면 끝까지 따라간다(`tracker.sealed_to` 는
    한 걸음이다). 서로 가리키는 고리는 옮긴 것으로 치지 않는다. 대응표가 없는 DB 도 있다."""
    if not tracker._has_table(conn, "migrate_map"):
        return {}
    step = {r[0]: r[1] for r in conn.execute(
        "SELECT old_id, new_id FROM migrate_map WHERE kind='seal' AND new_id IS NOT NULL AND new_id<>old_id ORDER BY old_id")}
    ends = {}
    for old, new in step.items():
        seen = {old}
        while new in step and new not in seen:
            seen.add(new)
            new = step[new]
        if new not in seen:
            ends[old] = new
    return ends


def _merge(rows, seals):
    """봉한 옛 행을 걷고 새 행이 물려받게 한다. `rows` 를 고치고 `{옛: 새}`(새 행이 있는 것만)를 돌려준다."""
    moved = {old: new for old, new in seals.items() if new in rows}
    for old, new in moved.items():
        gone = rows.pop(old, None)
        if gone is None:
            continue
        heir = rows[new]
        if not any(_point(heir[c], moved, new) for c in ("parent_id", "from_id")):
            heir["parent_id"], heir["from_id"] = gone["parent_id"], gone["from_id"]
        heir["created"] = min(heir["created"], gone["created"])        # 새 행의 `created` 는 팀에 올린 때다
    return moved


# ── 다 읽어 만드는 그림 ──────────────────────────────────────────────────────────────────────────────

class Graph:
    """한 번 읽은 트래커의 이슈와 이음. 밖에서는 칸을 읽지 않고 이 모듈의 함수에 넘긴다."""

    def __init__(self, rows, moved, said, seats, deps):
        """`rows` 는 봉한 옛 행을 걷은 번호별 행, `said` 는 번호별로 적은 번호들, `seats` 는 세션별로 붙은 번호들, `deps` 는
        (issue_id, dep_id) 줄이다."""
        self.rows, self.moved = rows, moved
        self.hubs = {i for i, r in rows.items() if tracker.is_hub(r)}
        self.up = {}
        self.kids, self.needs, self.nexts = defaultdict(list), defaultdict(list), defaultdict(list)
        self.req_of, self.items = {}, defaultdict(list)
        self.calls, self.called = {}, defaultdict(list)
        for i in sorted(rows):
            self._link_up(i, seats)
            self._link_req(i)
            self._link_mentions(i, said.get(i, ()))
        for issue_id, dep_id in deps:
            self._link_dep(moved.get(issue_id, issue_id), moved.get(dep_id, dep_id))
        for born in self.kids.values():
            born.sort(key=lambda i: (rows[i]["created"], i))

    def _link_up(self, i, seats):
        row = self.rows[i]
        column = row["parent_id"] or row["from_id"]       # 부모 칸이 있으면 그 행이 없어도 `from_id` 로 건너가지 않는다
        if column:
            up = _point(column, self.moved, i)
            if up not in self.rows:
                return
        else:
            up = _pick(self.rows, self.moved, seats.get(row["src_session"], ()), i)
            if up not in self.hubs:
                return
        self.up[i] = up
        self.kids[up].append(i)

    def _link_req(self, i):
        req = _point(self.rows[i]["req_id"], self.moved, i)
        if req in self.rows:
            self.req_of[i] = [req]
            self.items[req].append(i)

    def _link_mentions(self, i, numbers):
        named = {_point(n, self.moved, i) for n in numbers}
        self.calls[i] = sorted(n for n in named if n in self.rows)
        for n in self.calls[i]:
            self.called[n].append(i)

    def _link_dep(self, waiting, first):
        if waiting != first and waiting in self.rows and first in self.rows and first not in self.needs[waiting]:
            self.needs[waiting].append(first)
            self.nexts[first].append(waiting)

    def open(self, i):
        """남은 일인가 — 끝나지 않았고 큰 창이 아니다."""
        return self.rows[i]["state"] != "done" and i not in self.hubs

    def _joined(self, i, edges_of):
        got = {self.up.get(i)}
        for edges in edges_of:
            got.update(edges.get(i, ()))
        got.discard(None)
        return got

    def tied(self, i):
        """이어 생김·요건·선행의 이웃(양쪽 방향, 한 번씩) — 언급만으로 닿은 것은 없다. 「전체 지도」가 선의 두 갈래를 가른다."""
        return self._joined(i, (self.kids, self.needs, self.nexts, self.req_of, self.items))

    def neighbours(self, i):
        """다섯 이음의 이웃(양쪽 방향, 한 번씩)."""
        return self.tied(i).union(self.calls.get(i, ()), self.called.get(i, ()))


def _mentions(conn, rows):
    """`{번호: 제목과 본문이 적은 번호들}`. `updated` 가 그대로인 이슈는 본문을 다시 읽지 않고, 사라진 이슈의 것은 버린다."""
    global _cache
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    with _lock:
        held = _cache[1] if _cache[0] == path else {}
    got = {i: held[i] for i, r in rows.items() if i in held and held[i][0] == r["updated"]}
    stale = [i for i in rows if i not in got]
    for start in range(0, len(stale), _CHUNK):
        part = stale[start:start + _CHUNK]
        for r in conn.execute(f"SELECT id, title, body FROM issue_live WHERE id IN ({_marks(part)})", part):
            numbers = dict.fromkeys(int(m) for m in _MENTION.findall(f"{r['title']}\n{r['body']}"))
            got[r["id"]] = (rows[r["id"]]["updated"], tuple(numbers))
    with _lock:
        _cache = (path, got)
    return {i: numbers for i, (_updated, numbers) in got.items()}


def load(conn):
    """트래커를 한 번 읽어 `Graph` 를 만든다. `conn` 은 `row_factory = sqlite3.Row` 인 읽기 연결이다."""
    rows = {r["id"]: dict(r) for r in conn.execute(f"SELECT {_COLS} FROM issue_live i")}
    said = _mentions(conn, rows)                     # 봉한 행을 걷기 전 — 읽어 둔 것은 행 번호마다 든다
    moved = _merge(rows, _seals(conn))
    seats = defaultdict(list)
    for claude_sid, bg_id, issue_id in conn.execute("SELECT claude_sid, bg_id, issue_id FROM issue_session ORDER BY id"):
        for sid in (claude_sid, bg_id):
            if sid:
                seats[sid].append(issue_id)
    deps = conn.execute("SELECT issue_id, dep_id FROM issue_dep ORDER BY dep_id, issue_id")
    return Graph(rows, moved, said, seats, deps)


# ── 둘레 하나 ────────────────────────────────────────────────────────────────────────────────────────

def _ancestors(g, me):
    """온 길, 가까운 것부터. 큰 창을 만나면 그 창까지만 간다(가운데가 큰 창인 것은 막지 않는다)."""
    out, seen, k = [], {me}, me
    while True:
        up = g.up.get(k)
        if up is None or up in seen or (k != me and k in g.hubs):
            return out
        k = up
        seen.add(k)
        out.append(k)


def _branches(g, me, seen):
    """`me` 밑을 난 차례로 깊이 우선으로 걷는다. `({번호: 바로 이어진 것}, 선 차례, 만난 큰 창)` — 큰 창 안으로는 들어가지 않는다.
    깊은 사슬에서 재귀 한도에 닿지 않게 쌓아 걷는다."""
    kids, down, windows = {}, [], []
    stack = [(me, iter(g.kids.get(me, ())))]
    while stack:
        k, rest = stack[-1]
        child = next(rest, None)
        if child is None:
            stack.pop()
        elif child in seen:
            continue
        elif child in g.hubs:
            windows.append(child)
        else:
            seen.add(child)
            down.append(child)
            kids.setdefault(k, []).append(child)
            stack.append((child, iter(g.kids.get(child, ()))))
    return kids, down, windows


def _take(g, seen, groups):
    """`groups`(낱말, 번호들)에서 아직 안 선 것을 모아 급한 것부터 세운다. 점수가 같으면 모은 차례다."""
    out = []
    for word, numbers in groups:
        for q in numbers:
            if q not in seen:
                seen.add(q)
                out.append((q, word))

    def urgency(entry):
        q, word = entry
        return (8 if word else 0) + (4 if g.open(q) else 0) - (6 if q in g.hubs else 0) + min(3, len(g.neighbours(q)) / 15)

    return sorted(out, key=urgency, reverse=True)


def _continued(g, k):
    return [c for c in g.kids.get(k, ()) if c not in g.hubs]


def _sweep(g, k):
    """순환에 걸린 자리의 (전부 수, 안 끝난 수) — 하나씩 훑는다."""
    seen, todo = {k}, [k]
    while todo:
        for c in _continued(g, todo.pop()):
            if c not in seen:
                seen.add(c)
                todo.append(c)
    seen.discard(k)
    return len(seen), sum(g.rows[c]["state"] != "done" for c in seen)


def _tally(g, k, memo):
    """`k` 에서 이어 생긴 이슈의 (전부 수, 안 끝난 수). 둘레의 점은 밑 나무가 겹치므로 센 것을 `memo` 에 두고 다시 쓴다."""
    stack, path = [k], set()
    while stack:
        x = stack[-1]
        if x in memo:
            stack.pop()
            continue
        below = _continued(g, x)
        if x not in path:
            path.add(x)
            if any(c in path and c not in memo for c in below):    # 아직 세는 중인 윗사람이 아래에 있다
                return _sweep(g, k)
            stack.extend(c for c in below if c not in memo)
            continue
        stack.pop()
        memo[x] = (sum(1 + memo[c][0] for c in below),
                   sum(memo[c][1] + (g.rows[c]["state"] != "done") for c in below))
    return memo[k]


def _node(g, k, memo):
    row = g.rows[k]
    everything, left = _tally(g, k, memo)
    up = g.up.get(k)
    return {"id": k, "t": _cut(row["title"]), "s": row["state"], "b": row["created"],
            "d": row["done_at"] if row["state"] == "done" else None, "n": len(g.neighbours(k)), "hub": int(k in g.hubs),
            "end": row["end_kind"] or "", "up": None if up is None else [up, _cut(g.rows[up]["title"])],
            "all": everything, "left": left, "kids": len(_continued(g, k)), "items": len(g.items.get(k, ()))}


def title(g, k):
    """화면에 내는 `k` 의 제목(긴 것은 자른다)."""
    return _cut(g.rows[k]["title"])


def node(g, k):
    """이슈 `k` 하나를 둘레의 점과 같은 꼴로 — 「전체 지도」의 카드가 쓴다."""
    return _node(g, k, {})


def around(g, iid):
    """`iid` 둘레 — 계획서 「응답 꼴」의 dict(`ok` 빼고). 없는 이슈(조각 포함)면 None. 봉한 옛 번호는 새 번호의 둘레다."""
    me = g.moved.get(int(iid), int(iid))
    if me not in g.rows:
        return None
    anc = _ancestors(g, me)
    seen = {me, *anc}                               # 한 번호는 먼저 든 자리에만 선다
    kids, down, windows = _branches(g, me, seen)
    come = _take(g, seen, (("요건", g.req_of.get(me, ())), ("선행", g.needs.get(me, ())), ("", g.calls.get(me, ()))))
    go = _take(g, seen, (("다음 차례", g.nexts.get(me, ())), ("달린 이슈", g.items.get(me, ())), ("따로 선 창", windows),
                         ("", g.called.get(me, ()))))
    memo = {}
    order = [me, *anc, *down, *(q for q, _word in come), *(q for q, _word in go)]
    return {"id": me, "at": datetime.datetime.now().isoformat(timespec="seconds"),
            "nodes": [_node(g, k, memo) for k in order], "anc": anc,
            "kids": {str(k): born for k, born in kids.items()},
            "side": {str(a): len(g.kids.get(a, ())) - 1 for a in anc},
            "from": [[q, word] for q, word in come], "to": [[q, word] for q, word in go]}


def find(g, q, n=FIND_MAX, among=None):
    """번호나 제목으로 찾기 — `[[번호, 제목, 상태], …]`. 번호(봉한 옛 번호 포함)가 같은 것, 번호가 그렇게 시작하는 것, 낱말이 모두 든 것 차례이고
    같은 차례 안에서는 안 끝난 것과 새것이 앞선다. `among`(번호 집합)을 주면 그 안에서만 찾고 `n` 도 거른 뒤에 센다."""
    q = unicodedata.normalize("NFC", str(q)).strip().lower().removeprefix("#").strip()
    if not q:
        return []
    words, number = q.split(), q.isascii() and q.isdigit()
    sealed = {str(old): new for old, new in g.moved.items()}.get(q)        # 옛 번호로 기억하는 사람이 있다
    found = []
    for i, row in g.rows.items():
        if among is not None and i not in among:
            continue
        if i == sealed or (number and str(i) == q):
            rank = 0
        elif number and str(i).startswith(q):
            rank = 1
        elif all(w in unicodedata.normalize("NFC", row["title"]).lower() for w in words):
            rank = 2
        else:
            continue
        found.append((rank, row["state"] == "done", row["created"], i))
    found.sort(key=lambda f: (f[2], f[3]), reverse=True)     # 새것부터, 그 위에 차례와 끝남을 안정 정렬로 얹는다
    found.sort(key=lambda f: (f[0], f[0] > 0 and f[1]))
    return [[i, _cut(g.rows[i]["title"]), g.rows[i]["state"]] for *_rest, i in found[:n]]


# ── 최근 2주 ─────────────────────────────────────────────────────────────────────────────────────────

class Span(NamedTuple):
    """두 주 하나. `first`·`last` 는 첫날과 끝날(둘 다 든다), `now` 는 지금의 두 주인가. `prev`·`next` 는 앞뒤 두 주의 첫날이고 없으면 None."""
    first: datetime.date
    last: datetime.date
    now: bool
    prev: datetime.date | None
    next: datetime.date | None


def counted(g, ids=None):
    """「최근 2주」가 세는 이슈의 번호 집합. 조수·임시 조수 창과 이슈 없이 연 대화는 일이 아니라 일이 나온 자리라 뺀다. 기술지원·조정
    이슈는 큰 창이어도 센다. `ids`(보는 저장소의 번호 집합, None 이면 거르지 않음)를 주면 그 안의 것만."""
    return {i for i, row in g.rows.items()
            if (ids is None or i in ids) and not secretary_ledger.is_any(row) and not tracker.is_chat(row)}


def _born_on(g, i):
    """난 날(`YYYY-MM-DD`)."""
    return g.rows[i]["created"][:10]


def span(g, today, start=None, holding=None, ids=None):
    """보여 줄 두 주(`Span`).

    들어가는 것: `today`(date), `start`(date, 주소의 첫날), `holding`(이슈 번호 — 주면 `start` 대신 그 이슈가 난 두 주, 봉한 옛 번호는 새 번호),
    `ids`(`counted` 와 같은 거르개). `start` 가 없거나 `today-14` 이후면 지금의 두 주 `[today-14, today]`, 아니면 `[start, start+13]` 이다.
    `holding` 의 이슈가 없거나 세지 않는 이슈면 None.

    나오는 것: `prev` 는 `first` 앞에 난 세는 이슈가 있을 때만 `first-14`. `next` 는 지금의 두 주면 None, 지난 두 주면 `first+14` 인데
    `today-14` 를 넘지 않는다 — `next` 가 `today-14` 면 뒤가 지금의 두 주라는 뜻이다."""
    current = today - datetime.timedelta(days=DAYS)
    among = counted(g, ids)
    if holding is not None:
        me = g.moved.get(int(holding), int(holding))
        if me not in among:
            return None
        behind = (current - datetime.date.fromisoformat(_born_on(g, me))).days
        start = current - datetime.timedelta(days=DAYS * max(0, -(-behind // DAYS)))     # 지금에서 열나흘씩 앞으로 센 칸
    now = start is None or start >= current
    first = current if now else start
    last = today if now else first + datetime.timedelta(days=DAYS - 1)
    after = None if now else min(first + datetime.timedelta(days=DAYS), current)
    edge = first.isoformat()
    earlier = any(_born_on(g, i) < edge for i in among)
    return Span(first, last, now, first - datetime.timedelta(days=DAYS) if earlier else None, after)


def _first_hub(g, k):
    """`k` 를 거슬러 올라 처음 만나는 큰 창, 없으면 None. 길은 두 주와 저장소 밖의 이슈도 지나고, 부모가 돌고 돌아도 멈춘다."""
    seen = {k}
    while True:
        k = g.up.get(k)
        if k is None or k in seen:
            return None
        if k in g.hubs:
            return k
        seen.add(k)


def _main_room(g, rooms):
    """`{조수 창: 낳은 수}` 가운데 가장 많이 낳은 창 — 안 끝난 것에서(모두 끝났으면 모두에서), 같으면 번호가 작은 쪽. 창이 없으면 None."""
    unfinished = [h for h in rooms if g.rows[h]["state"] != "done"]
    return min(unfinished or rooms, key=lambda h: (-rooms[h], h), default=None)


def _capped(g, born, most):
    """`born`(난 차례)에서 `most` 개만 — 안 끝난 것, 이웃이 많은 것부터 남기고 차례는 그대로 둔다."""
    if len(born) <= most:
        return born
    ranked = sorted(born, key=lambda i: (g.rows[i]["state"] == "done", -len(g.neighbours(i))))
    keep = set(ranked[:most])
    return [i for i in born if i in keep]


def river(g, first, last, ids=None, most=RIVER_MAX):
    """`first` 부터 `last` 까지(date, 둘 다 든다) 난 이슈의 그림 — 「최근 2주」 계획서 「응답 꼴」 가운데 아래 다섯 칸의 dict.
    `ids` 는 `counted` 와 같은 거르개, `most` 는 `nodes` 에 싣는 이슈의 상한(조수 창은 따로 든다).

    - `days`: 날마다 `[날, 조수에게서 난 수, 조수 밖에서 난 수, 안 끝난 수]`. 이슈가 없는 날도 선다.
    - `rooms`: 조수에게서 난 이슈들이 처음 만난 조수·임시 조수 창의 번호(난 차례). 세는 수에는 들지 않는다.
    - `main`: `rooms` 가운데 이 두 주의 이슈를 가장 많이 낳은 창(`_main_room`). `rooms` 가 비면 None.
    - `nodes`: 그 이슈들(난 차례) 뒤에 `rooms`. 둘레의 `_node` 꼴에 `side`(1 조수에게서, 0 밖)와 `room` 을 더한 것.
      `room` 은 `side` 가 1 인 이슈가 처음 만난 창의 번호이고, 0 인 이슈와 창 자신은 None. 두 주보다 앞선 이슈를 거쳐 온 것도 제 창을 안다.
    - `cut`: 상한에 걸려 `nodes` 에 안 실은 이슈의 수. `days`·`rooms`·`main` 은 언제나 모두 센 값이다."""
    days = {(first + datetime.timedelta(days=d)).isoformat(): [0, 0, 0] for d in range((last - first).days + 1)}

    def birth(i):
        return g.rows[i]["created"], i

    born = sorted((i for i in counted(g, ids) if _born_on(g, i) in days), key=birth)
    side, room, rooms = {}, {}, Counter()
    for i in born:
        hub = _first_hub(g, i)
        side[i] = int(hub is not None and secretary_ledger.is_any(g.rows[hub]))
        if side[i]:
            room[i] = hub
            rooms[hub] += 1
        row = days[_born_on(g, i)]
        row[0 if side[i] else 1] += 1
        row[2] += g.rows[i]["state"] != "done"        # `g.open` 이 아니다 — 큰 창인 기술지원·조정도 센다
    shown = _capped(g, born, most)
    windows = sorted(rooms, key=birth)
    memo = {}
    return {"main": _main_room(g, rooms), "rooms": windows, "days": [[day, *row] for day, row in days.items()],
            "nodes": [{**_node(g, k, memo), "side": side.get(k, 1), "room": room.get(k)} for k in (*shown, *windows)],
            "cut": len(born) - len(shown)}


# ── 들머리를 세울 만한가 ─────────────────────────────────────────────────────────────────────────────
# 상세를 그릴 때마다 부른다 — 전부를 읽지도 본문을 읽지도 않고 색인이 있는 칸만 묻는다(설계 2.5).

def _closure(conn, ids, seals):
    """`ids` 와 그 밑(부모·처음 칸을 따라, 봉한 옛 번호와 새 번호를 오가며) 행 `{번호: 행}`. 큰 창을 넘어서도 읽는다 —
    자르는 것은 걷는 쪽이 `tracker.is_hub` 로 한다."""
    pairs = list(seals.items())
    seal_table, seal_steps = "", ""
    if pairs:
        seal_table = f"seal(old, new) AS (VALUES {','.join(['(?,?)'] * len(pairs))}),"
        seal_steps = (" UNION SELECT s.new FROM near n CROSS JOIN seal s ON s.old=n.id"
                      " UNION SELECT s.old FROM near n CROSS JOIN seal s ON s.new=n.id")
    sql = (f"WITH RECURSIVE {seal_table} near(id) AS ("
           f"SELECT id FROM issue_live WHERE id IN ({_marks(ids)})"
           " UNION SELECT i.id FROM near n CROSS JOIN issue_live i ON i.parent_id=n.id"
           " UNION SELECT i.id FROM near n CROSS JOIN issue_live i ON i.from_id=n.id"
           f"{seal_steps}) SELECT {_COLS} FROM near n CROSS JOIN issue_live i ON i.id=n.id")
    return {r["id"]: dict(r) for r in conn.execute(sql, [v for pair in pairs for v in pair] + list(ids))}


def _born_under(rows, moved):
    """`{위 번호: [아래 번호]}` — 부모 칸, 없으면 처음 칸."""
    under = defaultdict(list)
    for i, row in rows.items():
        up = _point(row["parent_id"] or row["from_id"], moved, i)
        if up is not None:
            under[up].append(i)
    return under


def _open_below(rows, under, start):
    """`start` 밑 어느 깊이에든 안 끝난 이슈가 있나(큰 창은 지나지 않는다)."""
    seen, todo = {start}, [start]
    while todo:
        for c in under.get(todo.pop(), ()):
            if c in seen or tracker.is_hub(rows[c]):
                continue
            if rows[c]["state"] != "done":
                return True
            seen.add(c)
            todo.append(c)
    return False


def _links(conn, group, src_session):
    """부모·처음 칸 말고의 이음을 한 문장으로 — `(갈래, 번호, 붙은 차례)`. `src_session` 을 주면 그 세션이 붙은 이슈도 묻는다."""
    marks = _marks(group)
    sql = (f"SELECT 'item', id, 0 FROM issue_live WHERE req_id IN ({marks})"
           f" UNION ALL SELECT 'dep', issue_id, 0 FROM issue_dep WHERE dep_id IN ({marks})"
           f" UNION ALL SELECT 'dep', dep_id, 0 FROM issue_dep WHERE issue_id IN ({marks})")
    args = group * 3
    if src_session:
        sql += " UNION ALL SELECT 'seat', issue_id, id FROM issue_session WHERE claude_sid=? OR bg_id=?"
        args += [src_session, src_session]
    return [tuple(r) for r in conn.execute(sql, args)]


def _lookup(conn, ids):
    """번호들 가운데 있는 이슈의 행 `{번호: 행}` — 큰 창인지 가르는 데 쓴다."""
    ids = list(ids)
    if not ids:
        return {}
    return {r["id"]: r for r in conn.execute(f"SELECT {_COLS} FROM issue_live i WHERE i.id IN ({_marks(ids)})", ids)}


def _with_rows(conn, rows, numbers, seals):
    """`rows` 에 `numbers`(와 그 봉한 짝)의 행을 보태고 옛 행을 걷은 `({번호: 행}, {옛: 새})` — 난 때가 `load` 와 같아진다."""
    want = {n for n in numbers if n}
    want |= {seals[n] for n in want if n in seals}
    want |= {old for old, new in seals.items() if new in want}
    known = {i: dict(r) for i, r in _lookup(conn, want - rows.keys()).items()}
    known.update(rows)
    return known, _merge(known, seals)


def _strong_neighbours(conn, rows, seals, under, group, me):
    """언급을 뺀 이웃 번호."""
    row = rows[me]
    column = row["parent_id"] or row["from_id"]
    links = _links(conn, group, "" if column else row["src_session"])
    attached = [n for _seq, n in sorted((seq, n) for how, n, seq in links if how == "seat")]
    items = [n for how, n, _seq in links if how == "item"]
    deps = [n for how, n, _seq in links if how == "dep"]
    known, moved = _with_rows(conn, rows, [column, row["req_id"], *items, *deps, *attached], seals)
    pick = _pick(known, moved, attached, me)

    def node(v):
        v = moved.get(v, v) if v else None
        return v if v != me and v in known else None

    found = set(under.get(me, ()))
    up = node(column or pick)
    if up is not None and (column or tracker.is_hub(known[up])):
        found.add(up)
    found.update(node(v) for v in (row["req_id"], *deps))
    found.update(node(v) for v in items if moved.get(v, v) == v)   # 봉한 옛 행의 요건 칸은 물려받지 않는다
    found.discard(None)
    return found


def _window_born(conn, group, me, seals):
    """큰 창 `me` 에 붙은 세션에서 나온 이슈 번호와, 그 밑까지 읽은 `(행, {옛: 새})`."""
    sids = [s for r in conn.execute(f"SELECT claude_sid, bg_id FROM issue_session WHERE issue_id IN ({_marks(group)})", group)
            for s in r if s]
    if not sids:
        return [], {}, {}
    made = [r[0] for r in conn.execute(f"SELECT id FROM issue_live WHERE src_session IN ({_marks(sids)})", sids)]
    if not made:
        return [], {}, {}
    rows = _closure(conn, made, seals)
    moved = _merge(rows, seals)
    bare = [i for i in {moved.get(m, m) for m in made}                       # 위 칸이 비어야 세션 이음이다
            if i in rows and not (rows[i]["parent_id"] or rows[i]["from_id"])]
    seats = defaultdict(list)
    for claude_sid, bg_id, issue_id in conn.execute(
            f"SELECT claude_sid, bg_id, issue_id FROM issue_session WHERE claude_sid IN ({_marks(sids)})"
            f" OR bg_id IN ({_marks(sids)}) ORDER BY +id", sids + sids):       # `+id` — 번호 순 훑기 대신 두 색인을 쓰게
        for sid in (claude_sid, bg_id):
            if sid:
                seats[sid].append(issue_id)
    known, gone = _with_rows(conn, rows, [n for attached in seats.values() for n in attached], seals)
    born = [i for i in bare if _pick(known, gone, seats.get(rows[i]["src_session"], ()), i) == me]
    return born, rows, moved


def worth(conn, iid, least):
    """이슈 상세에 「그림으로 보기」를 세울 만한가 — 언급 뺀 이웃이 `least` 이상이거나 밑 어디든 안 끝난 이슈가 있다.
    `least <= 0` 은 늘 참이고 읽지 않는다. 없는 이슈는 거짓."""
    if least <= 0:
        return True
    iid = int(iid)
    seals = _seals(conn)
    rows = _closure(conn, [iid], seals)
    moved = _merge(rows, seals)
    me = moved.get(iid, iid)
    if me not in rows:
        return False
    under = _born_under(rows, moved)
    if _open_below(rows, under, me):
        return True
    group = [me, *(old for old, new in moved.items() if new == me)]
    found = _strong_neighbours(conn, rows, seals, under, group, me)
    if len(found) >= least:
        return True
    if not tracker.is_hub(rows[me]):
        return False
    born, more, more_moved = _window_born(conn, group, me, seals)
    if len(found | set(born)) >= least:
        return True
    if not born:
        return False
    under = _born_under(more, more_moved)
    under[me] = born
    return _open_below(more, under, me)
