"""「전체 지도」의 곳 나누기와 자리 셈(이슈 #20806 판 3). 설계는 `specs/2026-12-30-issue-map-20806-design.md` 2·3 절, 저장 꼴은
계획서의 「저장 꼴」 절이다. DB 를 모르고 `issuegraph.Graph` 만 받는다.

`settle` 은 어제의 `body` 를 받아 오늘의 `body` 를 만들고, `seat` 은 그 `body` 로 지금 이슈의 자리를 낸다. 큰 창은 어디에도 들지 않는다.
같은 그림과 같은 어제면 언제 돌려도 답이 같아야 한다 — 그래서 늘 번호 차례로 돌고, 난수는 번호를 씨앗으로 쓴다.

좌표를 만지는 셈(곳 안의 모양, 곳끼리 벌리기)은 `issuemap_shape` 에 있다.
"""
import collections
import math
import random
import re

import issuemap_shape as shape

VERSION = 1
# 이름이 서는 곳 크기의 공장값(설정 `map.place_min`). `settle` 이 받은 값을 `body["least"]` 에 적고 `seat` 은 그것만 본다 —
# 그래야 설정을 바꾼 날에도 세는 것과 그린 것이 어긋나지 않는다(바꾼 값은 다음 배치부터).
LEAST = 12
_WORDS_LEAST = 8                 # 낱말 이름은 늦어도 이 크기부터 — 설정을 낮춘 직후에도 세울 이름이 있게

_UP, _REQ, _DEP, _CALL = 3, 3, 2, 1
_CALL_SHARE = 3                  # 한 글이 넷 이상을 부르면 이만큼을 나눠 갖는다 — 늘어놓은 글 하나가 상관없는 일을 묶지 않게
_PASSES = 12                     # 나누기에서 점을 한 바퀴씩 옮겨 보는 횟수의 상한
_REST_ROUNDS = 8                 # 곳이 멎을 때까지 이어 나누기를 되풀이하는 상한 — 보통 서너 번에 멎는다
_EPS = 1e-9

_SIZE_STEP = 60                  # 지도 반지름이 하루에 바뀌는 상한 — 안 든 이슈의 자리(반지름의 0.9배)가 100 넘게 끌려가지 않는다
_MIN_SIZE = 500                  # 점이 몇 없어도 흩을 자리와 안 든 이슈의 자리가 한 점으로 겹치지 않는다
_LONE_ROWS = 40                  # 안 든 이슈의 칸이 이만큼까지는 자리의 반지름이 그대로다. 넘으면 비례해 키워 줄 사이를 지킨다

_SCATTER_FREE = 30               # 흩은 점이 「아직 비어 있다」고 보는 거리
_SCATTER_STEP = 90               # 자리를 뺏긴 흩은 점이 하루에 비켜 가는 상한
_SCATTER_TRIES, _SCATTER_CELL, _SCATTER_FAR = 26, 60, 520

_SEAT_CELL = 23                  # 그날 난 이슈의 빈자리를 재는 눈금
_SEAT_STAMP = [(dx, dy) for dx in range(-2, 3) for dy in range(-2, 3) if dx * dx + dy * dy <= 4]   # 점 하나가 막는 칸(반지름 46)
_SEAT_STEP = 30

_JOSA = re.compile(r"(으로|에서|에게|까지|부터|처럼|마다|이나|하고|하는|하기|한다|된다|되는|했다|은|는|이|가|을|를|의|에|로|와|과|도|만|면)$")
_STOP = frozenset("관제소 이슈 화면 것 수 때 그 더 안 판 두 한 및 등 후 전 뒤 새 다시 바로 모두 여러 하나 개선 추가 수정 확인 정리 설계 고친다 "
                  "않는다 없다 있다 있게 없이 보기 하기 되게 묶음 후속 잔여 구현 처리 문제 기능 기준 관련 대상 지금 같은 위해 어떻게 있는 없는 하는 "
                  "edgesquare watchdog repo edge claude 작업 세션 이번 그대로 회차 건 시안 결과 자리 단계 적용 반영 검토 조사 방법".split())


# ── 무게 ─────────────────────────────────────────────────────────────────────────────────────────────

def weights(g):
    """`{(작은 번호, 큰 번호): 무게}` — 이어 생김·요건 3, 선행 2, 언급 1(넷 이상 늘어놓으면 나눠 갖는다). 큰 창이 낀 짝은 없다."""
    out = collections.Counter()

    def add(a, b, w):
        if a != b and a not in g.hubs and b not in g.hubs:
            out[(a, b) if a < b else (b, a)] += w

    for i, parent in sorted(g.up.items()):
        add(i, parent, _UP)
    for edges, w in ((g.req_of, _REQ), (g.needs, _DEP)):
        for i, others in sorted(edges.items()):
            for other in others:
                add(i, other, w)
    for i, named in sorted(g.calls.items()):
        count = sum(c not in g.hubs for c in named)
        for c in named:
            add(i, c, min(_CALL, _CALL_SHARE / max(count, 1)))
    return dict(out)


def _links(pairs):
    """`{이슈: {이웃: 무게}}`."""
    out = collections.defaultdict(dict)
    for (a, b), w in pairs.items():
        out[a][b] = out[b][a] = w
    return out


# ── 곳 나누기 ────────────────────────────────────────────────────────────────────────────────────────
# `adj` 는 {점: {이웃: 무게}}(자기 선 포함), `degree` 는 점의 무게 합, `m2` 는 전체 무게의 두 배, `com` 은 {점: 곳 라벨}.

def _move(adj, com, degree, m2):
    """점을 번호 차례로 하나씩, 나눔의 점수(modularity)가 가장 오르는 이웃 곳이나 빈 곳으로 옮긴다. `com` 을 고치고 옮겼는지 돌려준다."""
    total = collections.Counter()
    for n in adj:
        total[com[n]] += degree[n]
    spare = min(min(com.values(), default=0), 0)
    any_moved = False
    for _ in range(_PASSES):
        moved_now = False
        for n in sorted(adj):
            near = {}
            for other, w in adj[n].items():
                if other != n:
                    near[com[other]] = near.get(com[other], 0) + w
            here, k = com[n], degree[n]
            total[here] -= k
            best, gain = here, near.get(here, 0) - total[here] * k / m2
            for c in sorted(near):
                q = near[c] - total[c] * k / m2
                if q > gain + _EPS:
                    best, gain = c, q
            if gain < -_EPS:                       # 어느 곳에도 안 드는 것이 낫다
                spare -= 1
                best = spare
            com[n] = best
            total[best] += k
            moved_now |= best != here
        any_moved |= moved_now
        if not moved_now:
            break
    return any_moved


def _fold(adj, degree, com):
    """곳 하나를 점 하나로 접는다 — 안의 선은 자기 선이 되고 무게 합은 더해진다."""
    folded = {c: {} for c in dict.fromkeys(com.values())}
    summed = collections.Counter()
    for a, row in adj.items():
        summed[com[a]] += degree[a]
        target = folded[com[a]]
        for b, w in row.items():
            target[com[b]] = target.get(com[b], 0) + w
    return folded, summed


def _by_smallest(com):
    """곳 라벨을 그 곳의 가장 작은 이슈 번호로 — 따로 나눈 것끼리 라벨이 겹치지 않는다."""
    low = {}
    for n in sorted(com):
        low.setdefault(com[n], n)
    return {n: low[c] for n, c in com.items()}


def _louvain(adj, degree, m2):
    """저마다 혼자에서 시작해 옮기고 접기를 옮길 것이 없을 때까지 한다. `{점: 곳}`."""
    member = {n: n for n in adj}
    while True:
        com = {n: n for n in adj}
        if not _move(adj, com, degree, m2):
            return _by_smallest(member)
        member = {n: com[point] for n, point in member.items()}
        adj, degree = _fold(adj, degree, com)


def _follow(adj, degree, m2, yesterday):
    """어제의 곳(`yesterday` = {이슈: 곳 번호})에서 이어 나눈다. 새 이슈는 저 혼자인 곳에서 시작한다."""
    first = {}
    for n in sorted(adj):
        if n in yesterday:
            first.setdefault(yesterday[n], n)
    com = {n: first[yesterday[n]] if n in yesterday else n for n in adj}
    _move(adj, com, degree, m2)                                     # 1. 이슈 하나씩
    inside = collections.defaultdict(list)                          # {곳: 그 이슈들}
    for n in sorted(adj):
        inside[com[n]].append(n)
    piece = {}                                                      # 2. 곳마다 그 안만 보고 조각낸다(무게 합은 전체 것)
    for members in inside.values():
        inner = {n: {o: w for o, w in adj[n].items() if com[o] == com[n]} for n in members}
        piece.update(_louvain(inner, degree, m2))
    # 3. 조각째 옮기거나 떨어져 나간다. 이 걸음이 없으면 곳이 자라기만 한다
    com = {piece[n]: com[n] for n in adj}                           # 여기부터 com·adj 의 열쇠는 이슈가 아니라 조각이다
    adj, degree = _fold(adj, degree, piece)
    point = piece
    while _move(adj, com, degree, m2):
        point = {n: com[p] for n, p in point.items()}
        adj, degree = _fold(adj, degree, com)
        com = {c: c for c in adj}
    return _by_smallest({n: com[p] for n, p in point.items()})


def _partition(linked, pairs, yesterday):
    """이어진 이슈를 곳으로 — `{이슈: 임시 라벨}`. 어제가 없으면 처음부터. 나눈 것에서 다시 이어 나눠 바뀌지 않을 때까지 되풀이한다 —
    덜 멎은 채로 적으면 다음 날 아무 일도 없었는데 점이 다른 곳으로 옮긴다."""
    adj = {n: {} for n in linked}
    for (a, b), w in pairs.items():
        adj[a][b] = adj[b][a] = w
    degree = {n: sum(row.values()) for n, row in adj.items()}
    m2 = sum(degree.values()) or 1
    if yesterday:
        com = _follow(adj, degree, m2, {n: c for n, c in yesterday.items() if n in adj})
    else:
        com = _louvain(adj, degree, m2)
    for _ in range(_REST_ROUNDS):
        again = _follow(adj, degree, m2, com)
        if again == com:                        # 라벨이 곳의 가장 작은 번호라 같은 나눔이면 값도 같다
            break
        com = again
    return com


def _number(com, yesterday, last, stored):
    """임시 라벨에 곳 번호를 준다. 어제 곳의 이슈 절반 넘게가 든 새 곳이 그 번호를 물려받고(여럿을 품었으면 가장 큰 것), 나머지는 새 번호다.
    크기와 절반은 오늘 나눈 것에도 있는 이슈로만 센다 — 지워지거나 큰 창이 된 것이 많다고 남은 덩이가 번호와 이름을 잃지 않게.
    `stored`(자리를 적는 라벨)에 없는 곳은 새 번호를 쓰지 않는다. `({라벨: 번호}, last)`."""
    size = collections.Counter(c for n, c in yesterday.items() if n in com)
    shared = collections.Counter((c, yesterday[n]) for n, c in com.items() if n in yesterday)
    number = {}
    for (label, old), count in sorted(shared.items(), key=lambda t: (-size[t[0][1]], t[0][1], t[0][0])):
        if 2 * count > size[old] and label not in number:
            number[label] = old
    for label in sorted(stored):
        if label not in number:
            last += 1
            number[label] = last
    return number, last


# ── 어제에서 가져오기 ────────────────────────────────────────────────────────────────────────────────

def _carried(members, number, old):
    """이 곳이 어제에서 가져올 것 — `(가운데, {이슈: 그 가운데에서의 자리})`, 없으면 None.

    같은 번호에 남은 이슈만 자리를 지킨다. 다른 곳에 붙은 조각은 먼 옛 자리를 버린다. 번호가 새 곳(갈라져 나온 곳)은 절반 넘게가 어제 자리에
    있었으면 가장 많이 온 곳에서의 모양을 그대로 가져온다."""
    was = [k for k in members if old.place.get(k, 0) > 0]
    same = [k for k in was if old.place[k] == number]
    if same and number in old.mid:
        keep, (cx, cy) = same, old.mid[number]
    elif was and 2 * len(was) >= len(members):
        counts = collections.Counter(old.place[k] for k in was)
        source = min(counts, key=lambda c: (-counts[c], c))
        keep = [k for k in was if old.place[k] == source]
        cx = round(shape.quantile([old.xy[k][0] for k in keep], .5))
        cy = round(shape.quantile([old.xy[k][1] for k in keep], .5))
    else:
        return None
    return (cx, cy), {k: (old.xy[k][0] - cx, old.xy[k][1] - cy) for k in keep}


# ── 안 든 이슈와 이음 없는 점 ────────────────────────────────────────────────────────────────────────

def corner(body):
    """안 든 이슈의 자리 `(x, y, 반지름)` — 지도의 오른쪽 아래. 칸이 넘치면 곳들이 그만큼 비킨다. 칸은 `body["lone"]` 만 본다 —
    배치 뒤에 난 이슈가 칸을 더해도 앞의 점이 안 움직인다."""
    size, last = body["size"], max(body["lone"].values(), default=-1)
    return .9 * size, .9 * size, .19 * size * max(1, (last + 1) / _LONE_ROWS)


def _reversed_bits(n):
    """`n` 의 이진수를 소수점 뒤로 뒤집은 값(0 이상 1 미만). 몇 번까지 쓰든 값들이 고르게 벌어진다."""
    out, part = 0., .5
    while n:
        out += part * (n & 1)
        n, part = n >> 1, part / 2
    return out


def _lone_xy(slot, lone_at):
    """칸 번호의 자리. `lone_at` 은 `corner` 의 답이다. 칸마다 제 줄을 가져야 폰에서 점이 안 닿고 다가갔을 때 제목이 곁에 선다.
    자리는 칸 번호와 `lone_at` 만으로 정해진다."""
    cx, cy, r = lone_at
    y = 2 * _reversed_bits(slot + 1) - 1
    half = r * max(.42, math.sqrt(1 - y * y) * .97)
    # .287 은 여덟 칸 떨어진 짝도 가로로 벌어지는 값이다. 황금비(.618)는 여덟 칸마다 가로가 거의 같아 점이 겹쳤다
    return round(cx + half * (2 * ((slot * .287 + .1) % 1) - 1)), round(cy + r * y)


def _free_slots(used):
    slot = 0
    while True:
        if slot not in used:
            yield slot
        slot += 1


def _slots(g, lone, old):
    """안 든 안 끝난 이슈의 `{번호: 칸}`. 남은 것은 제 칸을 지키고 새것은 난 차례로 가장 앞의 빈 칸에 든다."""
    kept = {k: old.lone[k] for k in lone if old and k in old.lone}
    free = _free_slots(set(kept.values()))
    for k in sorted(lone - kept.keys(), key=lambda k: (g.rows[k]["created"], k)):
        kept[k] = next(free)
    return kept


class _Grid:
    """가장 가까운 점까지의 거리를 재는 칸. 점마다 곱하는 값이 작을수록 멀리서도 가깝게 친다."""

    def __init__(self):
        self.cells = collections.defaultdict(list)

    def add(self, x, y, factor=1.):
        self.cells[(int(x // _SCATTER_CELL), int(y // _SCATTER_CELL))].append((x, y, factor))

    def clearance(self, x, y):
        cx, cy = int(x // _SCATTER_CELL), int(y // _SCATTER_CELL)
        best = 1e9
        for ring in range(_SCATTER_FAR // _SCATTER_CELL + 1):       # 안쪽 고리부터, 더 가까울 수 없으면 그만
            for i in range(cx - ring, cx + ring + 1):
                edge = abs(i - cx) == ring
                for j in range(cy - ring, cy + ring + 1) if edge else (cy - ring, cy + ring):
                    for qx, qy, factor in self.cells.get((i, j), ()):
                        d = math.hypot(qx - x, qy - y) * factor
                        if d < best:
                            best = d
            if best < ring * _SCATTER_CELL:
                break
        return min(best, _SCATTER_FAR)


def _nudge(grid, x, y):
    """자리를 뺏긴 점이 비켜 갈 곳 — `_SCATTER_STEP` 안에서 처음 비는 자리, 없으면 가장 덜 붐비는 자리(며칠에 걸쳐 덩이를 벗어난다)."""
    best = (grid.clearance(x, y), x, y)
    for j in range(1, 25):
        r = (_SCATTER_STEP - 1) * math.sqrt(j / 24)
        nx, ny = round(x + r * math.cos(j * shape.GOLD)), round(y + r * math.sin(j * shape.GOLD))
        d = grid.clearance(nx, ny)
        if d > best[0]:
            best = (d, nx, ny)
        if d >= _SCATTER_FREE:
            break
    return best[1], best[2]


def _sample(grid, issue, size, lone_at):
    """빈 데 하나 — 아무 자리 몇 곳 가운데 가장 빈 곳. 안 든 이슈의 자리와 그 둘레는 뺀다."""
    rnd = random.Random(issue)
    best = None
    for _ in range(_SCATTER_TRIES):
        a, q = rnd.random() * 2 * math.pi, 1.078 * size * math.sqrt(rnd.random())
        x, y = q * math.cos(a), q * math.sin(a)
        d = grid.clearance(x, y) * (.75 + .5 * rnd.random())
        if math.hypot(x - lone_at[0], y - lone_at[1]) < lone_at[2] + 140:
            d = 0
        if best is None or d > best[0]:
            best = (d, x, y)
    return round(best[1]), round(best[2])


def _scatter(unlinked, taken, old, size, lone_at):
    """이음 없는 끝난 이슈를 빈 데에 — `{번호: (x, y)}`. `taken` 은 이미 선 점들. 어제 자리가 비어 있으면 그대로 둔다."""
    grid = _Grid()
    for x, y in taken:
        grid.add(x, y)
    out, fresh = {}, []
    for k in sorted(unlinked):
        if not old or old.place.get(k) != 0:
            fresh.append(k)
            continue
        x, y = old.xy[k]
        if grid.clearance(x, y) < _SCATTER_FREE:
            x, y = _nudge(grid, x, y)
        out[k] = (x, y)
        grid.add(x, y, 1.5)
    for k in fresh:
        out[k] = _sample(grid, k, size, lone_at)
        grid.add(*out[k], 1.5)
    return out


# ── 하루의 셈 ────────────────────────────────────────────────────────────────────────────────────────

class _Old:
    """저장 꼴의 `body` 를 번호(정수)로 읽은 것. 팀으로 올려 옛 번호를 봉한 이슈는 새 번호가 그 자리를 잇는다."""

    def __init__(self, body, moved):
        def now(key):
            return moved.get(int(key), int(key))

        self.size, self.last, self.least = body["size"], body["last"], body.get("least", LEAST)
        self.place = {now(k): v[0] for k, v in body["at"].items()}
        self.xy = {now(k): (v[1], v[2]) for k, v in body["at"].items()}
        self.mid = {int(c): (v[0], v[1]) for c, v in body["mid"].items()}
        self.lone = {now(k): slot for k, slot in body["lone"].items()}


def _read(body, moved):
    return _Old(body, moved) if body and body.get("v") == VERSION else None


def settle(g, before=None, least=LEAST):
    """오늘의 `body`(계획서 「저장 꼴」). `before` 는 어제의 `body` — 없거나 `v` 가 다르면 처음부터 셈한다(곳 번호는 이어 센다).
    `least` 는 이름이 서는 곳의 크기다."""
    old = _read(before, g.moved)
    pairs = weights(g)
    link = _links(pairs)
    issues = sorted(i for i in g.rows if i not in g.hubs)
    lit = {i for i in issues if g.open(i)}
    linked = [i for i in issues if i in link]
    yesterday = {k: c for k, c in old.place.items() if c > 0} if old else {}

    com = _partition(linked, pairs, yesterday)
    sizes = collections.Counter(com.values())
    lone = {i for i in lit if i not in com or sizes[com[i]] < least}
    stored = {c for i, c in com.items() if i not in lone}
    number, last = _number(com, yesterday, old.last if old else (before or {}).get("last", 0), stored)
    com_of = {i: number[c] for i, c in com.items() if c in number}

    places = collections.defaultdict(list)
    for i in linked:
        if i not in lone:
            places[com_of[i]].append(i)
    shapes, carried = {}, {}                                        # carried = 어제에서 가져온 곳의 가운데
    for c, members in places.items():
        found = _carried(members, c, old) if old else None
        if found:
            carried[c], prev = found
            shapes[c] = shape.next_shape(members, link, lit, prev)
        else:
            shapes[c] = shape.new_shape(members, link, lit)

    counts = {c: len(members) for c, members in places.items()}
    radius, pad = shape.radii(shapes), shape.pads(counts, least)
    needed = max(_MIN_SIZE, shape.room(radius, pad))                # 곳이 다 들어가려면 필요한 반지름
    size = max(old.size - _SIZE_STEP, min(old.size + _SIZE_STEP, needed)) if old else needed      # 오늘의 지도 반지름
    slots = _slots(g, lone, old)
    lone_at = corner({"size": size, "lone": slots})
    pull = collections.Counter()
    for (a, b), w in pairs.items():
        x, y = com_of.get(a), com_of.get(b)
        if x != y and x in places and y in places:
            pull[(min(x, y), max(x, y))] += w
    span = max(size, needed)                                        # 지도가 하루 상한에 걸려 덜 컸어도 곳은 필요한 만큼의 원 안에 선다
    first = not (old and old.mid)                                   # 이어 갈 어제의 곳이 없다
    centres = shape.centres(counts, radius, pad, pull, carried, old.mid.keys() if old else (), first, span, lone_at)

    at = {}
    for c, spots in shapes.items():
        cx, cy = centres[c]
        for i, (x, y) in spots.items():
            at[i] = [c, round(cx + x), round(cy + y)]
    unlinked = [i for i in issues if i not in link and i not in lit]
    taken = [(x, y) for _c, x, y in at.values()] + [_lone_xy(s, lone_at) for s in slots.values()]
    for i, (x, y) in _scatter(unlinked, taken, old, size, lone_at).items():
        at[i] = [0, x, y]
    return {"v": VERSION, "size": size, "last": last, "least": least,
            "at": {str(i): at[i] for i in sorted(at)},
            "mid": {str(c): list(centres[c]) for c in sorted(centres)},
            "lone": {str(i): slots[i] for i in sorted(slots)}}


def _spots(body):
    """`{번호 글: (곳, x, y)}` — 칸의 이슈까지. 곳 `"lone"` 은 안 든 이슈의 칸이다."""
    out = {k: (v[0], v[1], v[2]) for k, v in body["at"].items()}
    lone_at = corner(body)
    out.update((k, ("lone", *_lone_xy(slot, lone_at))) for k, slot in body["lone"].items())
    return out


def moved(before, after, renamed=None):
    """어제(`before`)에서 오늘(`after`)로 — 같은 곳에 남은 점이 옮긴 거리의 `median`·`p95`·`max` 와 곳이 바뀐 점의 수 `changed`.
    `renamed` 는 `Graph.moved`(`{옛 번호: 새 번호}`)다 — 팀으로 올려 번호가 바뀐 이슈도 같은 점으로 짝짓는다."""
    was, now = _spots(before) if before else {}, _spots(after)
    if renamed:
        was = {str(renamed.get(int(k), int(k))): spot for k, spot in was.items()}
    far, changed = [], 0
    for k in was.keys() & now.keys():
        if was[k][0] == now[k][0]:
            far.append(math.hypot(now[k][1] - was[k][1], now[k][2] - was[k][2]))
        else:
            changed += 1
    far.sort()
    if not far:
        return {"median": 0, "p95": 0, "max": 0, "changed": changed}
    return {"median": round(far[len(far) // 2]), "p95": round(far[int(len(far) * .95)]), "max": round(far[-1]),
            "changed": changed}


# ── 낱말 이름 ────────────────────────────────────────────────────────────────────────────────────────

def _title_words(title):
    """제목의 낱말 — 대괄호·괄호·번호를 걷고, 조사를 떼고, 어디에나 있는 말을 뺀다."""
    out = set()
    for x in re.sub(r"\[[^\]]*\]|#\d+|\([^)]*\)|[^\w\s/]", " ", title).split():
        x = _JOSA.sub("", x) if re.search(r"[가-힣]", x) and len(x) > 2 else x
        if len(x) > 1 and x.lower() not in _STOP and not x.isdigit():
            out.add(x)
    return out


def words(g, body):
    """`{곳 번호 글: "낱말 · 낱말 · 낱말"}` — 이슈가 8건(`body["least"]` 가 더 작으면 그 값) 이상인 곳마다, 그 곳의 제목에 유난히 자주
    나오는 낱말. 다른 곳과 같으면 넷째 낱말까지 쓴다."""
    old = _read(body, g.moved)
    if not old:
        return {}
    said = {i: _title_words(r["title"]) for i, r in g.rows.items() if i not in g.hubs}
    everywhere = collections.Counter(x for found in said.values() for x in found)
    places = collections.defaultdict(list)
    for i, c in old.place.items():
        if c > 0 and i in said:
            places[c].append(i)
    out, used = {}, set()
    for c in sorted(places, key=lambda c: (-len(places[c]), c)):
        if len(places[c]) < min(_WORDS_LEAST, old.least):
            continue
        here = collections.Counter(x for i in places[c] for x in said[i])
        ranked = sorted(here, key=lambda x: (-(here[x] * math.log(len(said) / everywhere[x]) if here[x] > 1 else 0), x))
        count = 3
        name = " · ".join(ranked[:count])
        if name in used:
            name = " · ".join(ranked[:count + 1])
        out[str(c)] = name or f"#{min(places[c])}"
        used.add(name)
    return out


# ── 지금의 자리 ──────────────────────────────────────────────────────────────────────────────────────

class _Room:
    """빈자리 찾기. 선 점이 둘레의 칸을 막아 두므로 한 자리를 보는 일이 칸 하나 읽기다."""

    def __init__(self, points):
        self.taken, self.tried = set(), {}
        for x, y in points:
            self.add(round(x / _SEAT_CELL), round(y / _SEAT_CELL))

    def add(self, cx, cy):
        self.taken.update((cx + dx, cy + dy) for dx, dy in _SEAT_STAMP)

    def take(self, x, y):
        """`(x, y)` 에서 나선으로 나가며 처음 비는 자리를 차지해 돌려준다. 같은 데서 또 찾으면 막힌 자리를 다시 보지 않는다."""
        anchor = (round(x / _SEAT_CELL), round(y / _SEAT_CELL))
        ax, ay = anchor[0] * _SEAT_CELL, anchor[1] * _SEAT_CELL
        step = self.tried.get(anchor, 0)
        while True:
            step += 1
            r = _SEAT_STEP * math.sqrt(step)
            cx = round((ax + r * math.cos(step * shape.GOLD)) / _SEAT_CELL)
            cy = round((ay + r * math.sin(step * shape.GOLD)) / _SEAT_CELL)
            if (cx, cy) not in self.taken:
                break
        self.tried[anchor] = step
        self.add(cx, cy)
        return cx * _SEAT_CELL, cy * _SEAT_CELL


def _seat_born(g, born, spots, sizes, free, lone_at, least):
    """배치 뒤에 난 이슈의 자리를 `spots` 에 더한다. 앞서 선 것만 보고 난 차례로 놓아, 뒤에 더 나도 앞의 것은 안 움직인다.
    `free` 는 빈 칸을 낮은 것부터 내는 것이다."""
    link = _links(weights(g))
    room = _Room((x, y) for _c, x, y in spots.values())
    for k in born:
        near = collections.defaultdict(list)                # 이름이 설 만한 곳의 이웃만 — 작은 곳의 안 끝난 이슈는 칸에 선다
        for other, w in link.get(k, {}).items():
            place = spots.get(other, (0,))[0]
            if place > 0 and sizes[place] >= least:
                near[place].append((other, w))
        if not near:
            spots[k] = (0, *_lone_xy(next(free), lone_at))
            continue
        place = min(near, key=lambda c: (-sum(w for _o, w in near[c]), c))
        total = sum(w for _o, w in near[place])
        x = sum(spots[o][1] * w for o, w in near[place]) / total
        y = sum(spots[o][2] * w for o, w in near[place]) / total
        spots[k] = (place, *room.take(x, y))


def seat(g, body):
    """지금 이슈마다 `(번호, x, y, 곳)`, 번호 차례. 곳은 이슈가 `body["least"]` 건 이상인 곳이면 그 번호, 안 든 안 끝난 이슈는 0, 그 밖은
    -1. 배치 뒤에 난 이슈와 다시 연 이슈는 여기서 자리를 준다. 상태는 지금 것이다."""
    old = _read(body, g.moved)
    spots, sizes, slots, least = {}, collections.Counter(), set(), LEAST
    lone_at = corner(body if old else {"size": _MIN_SIZE, "lone": {}})
    astray = []
    if old:
        least = old.least
        spots = {i: (old.place[i], *old.xy[i]) for i in old.place}
        sizes.update(c for c in old.place.values() if c > 0)
        spots.update((i, (0, *_lone_xy(s, lone_at))) for i, s in old.lone.items())
        slots = set(old.lone.values())      # 지워진 이슈의 칸도 그날은 비워 둔다 — 뒤의 것이 당겨지지 않게
        # 다시 연 이슈가 이름 없는 덩이나 흩은 자리에 남으면 안 든 이슈로 세면서 딴 데 그리게 된다
        astray = [i for i, c in old.place.items()
                  if i in g.rows and i not in g.hubs and i not in old.lone and g.open(i) and not (c > 0 and sizes[c] >= least)]

    def birth(i):
        return g.rows[i]["created"], i

    free = _free_slots(slots)
    # 다시 연 것이 난 차례로 앞이다 — 그날 새 이슈가 날 때마다 다시 연 점이 밀리지 않는다
    for i in sorted(astray, key=birth):
        spots[i] = (0, *_lone_xy(next(free), lone_at))
    born = sorted((i for i in g.rows if i not in g.hubs and i not in spots), key=birth)
    if born:
        _seat_born(g, born, spots, sizes, free, lone_at, least)
    out = []
    for i in sorted(g.rows):
        if i in g.hubs:
            continue
        place, x, y = spots[i]
        named = place > 0 and sizes[place] >= least
        out.append((i, x, y, place if named else 0 if g.open(i) else -1))
    return out
