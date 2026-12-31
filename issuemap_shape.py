"""「전체 지도」(이슈 #20806 판 3)의 모양 셈 — `issuemap` 이 쓴다. 그림도 저장 꼴도 모르고 점과 원의 좌표만 다룬다.

자리는 두 층이다. 곳 안에서는 이슈끼리 밀고 당겨 모양을 잡고(`new_shape`·`next_shape`), 곳끼리는 덩이를 원으로 보고 벌린다(`centres`).
난수는 번호를 씨앗으로 써 같은 입력이면 답이 같다.
"""
import collections
import math
import random

GOLD = 2.399963                  # 황금각(라디안) — 겹치지 않게 빙 둘러 놓는다

_UNIT = 41                       # 이슈 하나 몫의 반지름. 곳의 넓이가 이슈 수에 비례한다
_LIT_GAP = 46                    # 안 끝난 점이 비워 두는 반지름 — 누르는 자리라 끝난 점보다 넓다
_SPRING_ROUNDS, _FIRST_PART, _DAY_PART = 260, 160, 80
# 하루에 옮기는 거리의 상한(곳 안 40, 곳째로 60)에서 정수로 반올림하는 몫 1 을 뺀 값. 상한은 길이라 둘을 더해도 100 을 안 넘는다. 지도를 따라 바뀌지 않아,
# 지름의 60분의 1 안인 것은 지름이 6,000 이상일 때다(더 작은 지도에서는 하루 한두 점이 그보다 조금 더 옮긴다).
_IN_STEP, _OUT_STEP = 39, 59

_PLACE_GAP, _FIRST_GAP = 12, 46  # 곳 사이의 틈. 첫날은 넓게 편 뒤 좁은 값으로 마저 푼다
_NAMED_PAD = 60                  # 이름이 서는 곳이 둘레에 더 두는 틈(이름 있는 곳끼리는 두 배) — 이름이 어느 덩이 것인지 보이게
_FIRST_ROUNDS, _DAY_ROUNDS = 700, 250
_STAY = 0.012                    # 곳이 출발한 자리로 돌아가려는 힘
# 지도 반지름 = 곳의 원(틈까지)을 모두 모은 원의 반지름 × 이 값. 좁으면 덩이가 다 못 들어가 곳의 가운데가 날마다 상한까지 밀린다.
_ROOM = 1.22


# ── 곳 안의 자리 ─────────────────────────────────────────────────────────────────────────────────────
# 곳의 가운데가 (0, 0). X·Y 는 점의 좌표 목록이고 함수들이 그 자리에서 고친다.

def quantile(values, q):
    """`values` 의 q 분위 값."""
    values = sorted(values)
    return values[min(len(values) - 1, int(q * (len(values) - 1) + .5))]


def _spring(X, Y, mass, edges, rounds):
    """힘 배치 — 서로 밀고, 이어진 것은 당기고, 가운데로 살짝 끈다. 걸음은 흔들리는 만큼 줄인다.
    숫자는 이론에서 나온 값이 아니라 시안에서 옮겨 온 것이다."""
    n = len(X)
    FX, FY = [0.] * n, [0.] * n
    speed = 1.
    for it in range(rounds):
        before_x, before_y = FX, FY
        FX, FY = [0.] * n, [0.] * n
        for i in range(n):
            x, y, km = X[i], Y[i], 4. * mass[i]           # 4 = 미는 세기. .01 은 꼭 겹친 둘이 0 으로 나누지 않게
            fx = fy = 0.
            for j in range(i):
                dx, dy = x - X[j], y - Y[j]
                f = km * mass[j] / (dx * dx + dy * dy + .01)
                fx += dx * f
                fy += dy * f
                FX[j] -= dx * f
                FY[j] -= dy * f
            g = 5. * mass[i] / (math.hypot(x, y) or 1.)   # 5 = 가운데로 끄는 세기 — 이음 적은 점이 밀려 달아나지 않게
            FX[i] += fx - x * g
            FY[i] += fy - y * g
        for a, b, pull in edges:
            dx, dy = (X[a] - X[b]) * pull, (Y[a] - Y[b]) * pull
            FX[a] -= dx
            FY[a] -= dy
            FX[b] += dx
            FY[b] += dy
        swing = [mass[i] * math.hypot(FX[i] - before_x[i], FY[i] - before_y[i]) for i in range(n)]
        true = sum(mass[i] * math.hypot(FX[i] + before_x[i], FY[i] + before_y[i]) / 2 for i in range(n))
        # 흔들림(swing)에 견줘 앞으로 간 몫(true)만큼 빨라진다. 한 번에 1.5배까지만, 마지막 20% 는 3%씩 식혀 떨림을 멎게 한다
        speed = min(speed * 1.5, .6 * true / (sum(swing) or 1)) * (.97 if it > rounds * .8 else 1)
        for i in range(n):
            # 흔들리는 점은 더 천천히 가고, 어떤 점도 한 번에 12 넘게 안 간다 — 겹쳐서 세게 밀린 점이 튀지 않게
            step = min(speed / (1 + math.sqrt(speed * swing[i])), 12 / (math.hypot(FX[i], FY[i]) or 1))
            X[i] += FX[i] * step
            Y[i] += FY[i] * step


def _squeeze(X, Y):
    """넓이가 이슈 수에 비례하는 둥근 덩이로 오므린다. 방향과 안팎의 차례는 그대로다."""
    cx, cy = quantile(X, .5), quantile(Y, .5)
    far = [math.hypot(x - cx, y - cy) for x, y in zip(X, Y)]
    scale, radius = max(quantile(far, .8), 1.), _UNIT * math.sqrt(len(X))
    for i, h in enumerate(far):
        u = h / scale
        f = (.8 * u if u < 1 else .8 + .32 * (1 - math.exp(-(u - 1) * 1.2))) * radius / max(h, 1e-6)
        X[i], Y[i] = (X[i] - cx) * f, (Y[i] - cy) * f


def _part(X, Y, clear, rounds, hold=None):
    """점이 서로 덮지 않게 벌린다. `clear` 는 점마다 비워 두는 반지름, `hold` 는 어제 자리(거기서 `_IN_STEP` 넘게 못 벗어난다)."""
    n = len(X)
    cell = 2 * max(clear, default=1.)
    for _ in range(rounds):
        grid = collections.defaultdict(list)
        for i in range(n):
            grid[(int(X[i] // cell), int(Y[i] // cell))].append(i)
        DX, DY = [0.] * n, [0.] * n
        worst = 0.
        for (cx, cy), here in grid.items():
            around = [j for ax in (cx - 1, cx, cx + 1) for ay in (cy - 1, cy, cy + 1) for j in grid.get((ax, ay), ())]
            for i in here:
                x, y, a = X[i], Y[i], clear[i]
                for j in around:
                    if j == i:
                        continue
                    dx, dy, need = x - X[j], y - Y[j], a + clear[j]
                    d2 = dx * dx + dy * dy
                    if d2 >= need * need:
                        continue
                    d = math.sqrt(d2) + 1e-6
                    f = (need - d) * (clear[j] / need) * .35 / d
                    DX[i] += dx * f if d > 1e-3 else math.cos(i * GOLD)     # 꼭 겹친 둘은 번호가 정한 쪽으로
                    DY[i] += dy * f if d > 1e-3 else math.sin(i * GOLD)
                    worst = max(worst, need - d)
        for i in range(n):
            X[i] += DX[i]
            Y[i] += DY[i]
            if hold and hold[i]:
                hx, hy = hold[i]
                d = math.hypot(X[i] - hx, Y[i] - hy)
                if d > _IN_STEP:
                    X[i], Y[i] = hx + (X[i] - hx) / d * _IN_STEP, hy + (Y[i] - hy) / d * _IN_STEP
        if worst < .5:
            break


def _clearances(members, link, lit):
    return [_LIT_GAP if k in lit else 10 + 4.4 * len(link[k]) ** .64 for k in members]


def new_shape(members, link, lit):
    """어제가 없는 곳의 모양 — 많이 이어진 것을 가운데에 둔 나선에서 힘 배치를 돌린다."""
    at = {k: i for i, k in enumerate(members)}
    n = len(members)
    mass = [len(link[k]) + 1. for k in members]
    edges = [(at[a], at[b], .25 * math.sqrt(w)) for a in members for b, w in link[a].items() if a < b and b in at]
    jitter = random.Random(members[0])
    X, Y = [0.] * n, [0.] * n
    for j, i in enumerate(sorted(range(n), key=lambda i: -mass[i])):
        r = 14 * math.sqrt(j)
        X[i] = r * math.cos(j * GOLD) + jitter.random()
        Y[i] = r * math.sin(j * GOLD) + jitter.random()
    _spring(X, Y, mass, edges, _SPRING_ROUNDS)
    _squeeze(X, Y)
    _part(X, Y, _clearances(members, link, lit), _FIRST_PART)
    return {k: (X[i], Y[i]) for k, i in at.items()}


def next_shape(members, link, lit, prev):
    """어제 자리(`prev`)에서 이어 가는 모양. 새로 든 이슈가 없으면 겹친 데만 푼다 — 같은 곳을 날마다 오므리면 점이 흘러간다."""
    at = {k: i for i, k in enumerate(members)}
    hold = [prev.get(k) for k in members]
    X = [h[0] if h else 0. for h in hold]
    Y = [h[1] if h else 0. for h in hold]
    if not all(hold):
        placed = {i for i, h in enumerate(hold) if h}
        for i, k in enumerate(members):                     # 새 이슈는 이어진 이웃 곁에서 시작한다
            if hold[i]:
                continue
            near = [(at[b], w) for b, w in link[k].items() if at.get(b) in placed]
            if near:
                total = sum(w for _j, w in near)
                X[i] = sum(X[j] * w for j, w in near) / total
                Y[i] = sum(Y[j] * w for j, w in near) / total
            out = math.hypot(X[i], Y[i]) or 1.
            X[i], Y[i] = (X[i] + 30 * math.cos(k * GOLD) + X[i] / out * 20,
                          Y[i] + 30 * math.sin(k * GOLD) + Y[i] / out * 20)
            placed.add(i)
        limit = _UNIT * math.sqrt(len(members)) * 1.08
        for i in range(len(members)):
            d = math.hypot(X[i], Y[i])
            if d > limit:                                   # 덩이 밖으로 나간 점은 안으로(새 점은 빨리)
                f = 1 - (d - limit) * (.15 if hold[i] else .6) / d
                X[i], Y[i] = X[i] * f, Y[i] * f
    _part(X, Y, _clearances(members, link, lit), _DAY_PART, hold)
    return {k: (X[i], Y[i]) for k, i in at.items()}


# ── 곳끼리의 자리 ────────────────────────────────────────────────────────────────────────────────────
# 곳 하나가 원 하나다. `r` 은 덩이의 반지름, `margin` 은 이름 있는 곳이 더 두는 틈, `mass` 는 넓이(`r` 의 제곱)다.
# 당기는 셈의 숫자는 이론에서 나온 값이 아니라 시안에서 옮겨 온 것이다.

_PULL_PART = .6                  # 앞의 이만큼 동안만 당긴다 — 남은 회차는 당김 없이 겹친 것을 마저 푼다
_PULL_REACH = 90.                # 한 번에 당기는 셈에 넣는 사이의 상한 — 먼 곳이 한달음에 끌려와 남을 뚫지 않게
_PULL_RATE = .22                 # 당기는 세기. 회차가 갈수록 식고, 넓이에 견줘 이음이 많은 짝일수록 세다
_STAY_PART = .75                 # 앞의 이만큼 동안만 제자리로 끈다 — 마지막엔 벌리기만 남아 겹친 채 끝나지 않게


def _push_apart(X, Y, r, margin, mass, gap, DX, DY):
    """겹친(틈이 모자란) 두 원을 모자란 만큼의 절반씩 벌릴 걸음을 `DX`·`DY` 에 더한다. 원끼리 가장 깊이 파고든 길이를 돌려준다(틈만 모자라면 음수)."""
    worst = -1e9
    for i in range(len(X)):
        x, y, mi = X[i], Y[i], mass[i]
        reach = r[i] + margin[i] + gap
        for j in range(i):
            need = reach + r[j] + margin[j]
            dx = x - X[j]
            if dx > need or dx < -need:
                continue
            dy = y - Y[j]
            if dy > need or dy < -need:
                continue
            d = math.hypot(dx, dy) + 1e-6
            if d < need:
                o = (need - d) * .5 / d
                share = mass[j] / (mi + mass[j])           # 작은 곳이 더 비킨다
                DX[i] += dx * o * share
                DY[i] += dy * o * share
                DX[j] -= dx * o * (1 - share)
                DY[j] -= dy * o * (1 - share)
                worst = max(worst, r[i] + r[j] - d)
    return worst


def _pull_together(X, Y, r, margin, mass, pairs, gap, cool, DX, DY):
    """이어진 곳(`pairs` = [(i, j, 무게)])을 틈이 남는 만큼 곁으로 당길 걸음을 더한다. `cool` 은 1 에서 식어 가는 세기다."""
    for a, b, w in pairs:
        dx, dy = X[b] - X[a], Y[b] - Y[a]
        d = math.hypot(dx, dy) + 1e-6
        slack = d - r[a] - r[b] - margin[a] - margin[b] - gap
        if slack > 0:
            f = min(slack, _PULL_REACH) * _PULL_RATE * cool * math.sqrt(w / (math.sqrt(mass[a] * mass[b]) / _UNIT ** 2)) / d
            share = mass[b] / (mass[a] + mass[b])
            DX[a] += dx * f * share
            DY[a] += dy * f * share
            DX[b] -= dx * f * (1 - share)
            DY[b] -= dy * f * (1 - share)


def _keep_inside(x, y, r, fence, corner, gap, was):
    """한 곳의 가운데 `(x, y)` 를 갈 수 있는 데로 — 울타리(`fence`) 안, 안 든 이슈의 자리(`corner`) 밖, 그리고 `was`(어제도 있던 곳의
    출발점, 아니면 None)에서 `_OUT_STEP` 안. 뒤의 것이 앞의 것보다 세다."""
    d, limit = math.hypot(x, y), max(0., fence - r)
    if d > limit:
        x, y = x * limit / d, y * limit / d
    ex, ey = x - corner[0], y - corner[1]
    q = math.hypot(ex, ey) + 1e-6
    short = corner[2] + r + 2 * gap - q
    if short > 0:
        x, y = x + ex / q * short, y + ey / q * short
    if was:
        hx, hy = x - was[0], y - was[1]
        h = math.hypot(hx, hy)
        if h > _OUT_STEP:
            x, y = was[0] + hx / h * _OUT_STEP, was[1] + hy / h * _OUT_STEP
    return x, y


def _arrange(order, radius, pad, start, fence, corner, gap, rounds, spreading=False, pull=None, held=()):
    """곳의 가운데 `{번호: (x, y)}`. 덩이를 원으로 보고 `gap`(+ 이름 있는 곳의 `pad`)만큼 벌린다.

    `spreading` 은 첫날의 넓게 펴는 걸음이다 — 끝까지 돌고, 앞 `_PULL_PART` 동안 `pull`({(곳, 곳): 이어진 무게})이 많은 곳을 곁으로
    당긴다. 아니면 `start` 로 살짝 끌면서 벌리고, 벌어지면 일찍 멈춘다. `held`(어제도 있던 곳)는 `start` 에서 `_OUT_STEP` 넘게 못
    옮긴다. `corner`(x, y, 반지름)는 안 든 이슈의 자리라 비운다."""
    n = len(order)
    at = {c: i for i, c in enumerate(order)}
    r = [radius[c] for c in order]
    margin = [pad[c] for c in order]
    mass = [x * x for x in r]
    X = [start[c][0] for c in order]
    Y = [start[c][1] for c in order]
    X0, Y0 = X[:], Y[:]
    pairs = [(at[a], at[b], w) for (a, b), w in (pull or {}).items() if a in at and b in at]
    for it in range(rounds):
        DX, DY = [0.] * n, [0.] * n
        worst = _push_apart(X, Y, r, margin, mass, gap, DX, DY)
        if it < rounds * _PULL_PART:
            _pull_together(X, Y, r, margin, mass, pairs, gap, 1 - it / rounds, DX, DY)
        for i in range(n):
            x, y = X[i] + DX[i], Y[i] + DY[i]
            if not spreading and it < rounds * _STAY_PART:
                x, y = x + (X0[i] - x) * _STAY, y + (Y0[i] - y) * _STAY
            X[i], Y[i] = _keep_inside(x, y, r[i], fence, corner, gap, (X0[i], Y0[i]) if order[i] in held else None)
        if not spreading and worst <= -gap * .5:                 # 원끼리 틈의 절반 넘게 떨어졌으면 그만
            break
    return {c: (X[i], Y[i]) for c, i in at.items()}


def radii(shapes):
    """곳마다 덩이를 덮는 원의 반지름."""
    return {c: max(_UNIT * math.sqrt(len(shape)), quantile([math.hypot(x, y) for x, y in shape.values()], .97)) * 1.02
            for c, shape in shapes.items()}


def pads(counts, least):
    """곳마다 둘레에 더 두는 틈 — 이슈가 `least` 건 이상이라 이름이 서는 곳만."""
    return {c: _NAMED_PAD if n >= least else 0 for c, n in counts.items()}


def room(radius, pad):
    """곳이 다 들어가는 원의 반지름."""
    return round(_ROOM * math.sqrt(sum((radius[c] + pad[c] + _PLACE_GAP / 2) ** 2 for c in radius)))


def centres(counts, radius, pad, pull, carried, held, first, span, corner):
    """곳마다의 가운데(정수) `{번호: (x, y)}`.

    `counts` 는 곳의 이슈 수, `pull` 은 {(곳, 곳): 이어진 무게}, `carried` 는 어제에서 출발점을 가져온 곳의 {번호: (x, y)}, `held` 는 어제도
    있던 번호(하루 상한이 걸린다), `first` 는 이어 갈 어제의 곳이 없는 첫날, `span` 은 곳이 설 원의 반지름, `corner` 는 비워 둘 원."""
    if not radius:
        return {}
    order = sorted(counts, key=lambda c: (-counts[c], c))
    # 큰 곳 몇만 있는 작은 지도에서는 반지름이 둘을 나란히 담지 못한다
    fence = max(span * 1.03, 2.5 * max(radius.values()) + 2 * _NAMED_PAD + _FIRST_GAP)      # 곳의 원이 넘지 못하는 반지름
    if first:
        start = {}
        for j, c in enumerate(order):
            r = span * .95 * math.sqrt((j + .5) / len(order))
            start[c] = (r * math.cos(j * GOLD), r * math.sin(j * GOLD))
        spread = _arrange(order, radius, pad, start, fence, corner, _FIRST_GAP, _FIRST_ROUNDS, spreading=True, pull=pull)
        out = _arrange(order, radius, pad, spread, fence, corner, _PLACE_GAP, _DAY_ROUNDS)
    else:
        start = {c: carried[c] for c in order if c in carried}
        for c in order:
            if c in start:
                continue
            near = [(o, w) for (a, b), w in pull.items() if c in (a, b) for o in [b if a == c else a] if o in start]
            total = sum(w for _o, w in near)
            if total:                                       # 새 곳은 이어진 곳 곁에서
                start[c] = (sum(start[o][0] * w for o, w in near) / total + 99 * math.cos(c * GOLD),
                            sum(start[o][1] * w for o, w in near) / total + 99 * math.sin(c * GOLD))
            else:
                start[c] = (fence * .94 * math.cos(c * GOLD), fence * .94 * math.sin(c * GOLD))
        out = _arrange(order, radius, pad, start, fence, corner, _PLACE_GAP, _DAY_ROUNDS, held=held)
    return {c: (round(x), round(y)) for c, (x, y) in out.items()}
