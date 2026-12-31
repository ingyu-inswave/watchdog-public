"""#20806 판 3 「전체 지도」의 곳 나누기와 자리 셈(`issuemap`).

규칙은 `specs/2026-12-30-issue-map-20806-design.md` 2·3 절이다. 그림은 `issuegraph.Graph` 를 바로 지어 만든다. 제목은 지어낸 것만 쓴다."""
import collections
import itertools
import json
import math
import random

import issuegraph
import issuemap
import issuemap_shape


def _row(i, state="done", *, title="", parent=None, tags="", day=0):
    at = f"2026-01-{1 + day // 1440:02d}T{day // 60 % 24:02d}:{day % 60:02d}:00"
    return {"id": i, "title": title or f"일 {i}", "state": state, "parent_id": parent, "from_id": None, "req_id": None,
            "src_session": None, "tags": tags, "kind": "", "created": at, "done_at": at if state == "done" else None,
            "updated": at, "end_kind": ""}


def _graph(rows, *, said=None, deps=(), moved=None, order=1):
    """`rows` 는 `_row` 목록. `order=-1` 은 같은 그림을 거꾸로 넣는다."""
    return issuegraph.Graph({r["id"]: r for r in rows[::order]}, moved or {}, said or {}, {}, list(deps)[::order])


def _tree(first, count, seed):
    """자라는 덩이 — 저마다 앞선 것 하나에서 이어 생긴다. 앞선 것이 자주 뽑혀 가운데가 선다."""
    rnd = random.Random(seed * 1000 + first)
    rows = []
    for n in range(count):
        parent = first + int(rnd.random() ** 2 * n) if n else None
        rows.append(_row(first + n, parent=parent))
    return rows


def _group(first, count, *, open_every=0, title=""):
    """한 곳으로 뭉치는 덩이 — 모두 첫 이슈에서 이어 생긴다(별 모양은 더 나뉘지 않는다)."""
    return [_row(first + n, "open" if open_every and n % open_every == 1 else "done", parent=first if n else None,
                 title=title and f"{title} {n}") for n in range(count)]


def _places(body):
    out = collections.defaultdict(set)
    for k, (c, _x, _y) in body["at"].items():
        if c:
            out[c].add(int(k))
    return out


def _before(places, *, last, size=800):
    """어제의 `body` 를 지어 만든다 — `places` 는 {곳: 번호들}, 곳마다 따로 떨어져 선다."""
    at, mid = {}, {}
    for j, (c, ids) in enumerate(sorted(places.items())):
        cx = -600 + 500 * j
        mid[str(c)] = [cx, 0]
        for n, i in enumerate(ids):
            at[str(i)] = [c, cx + 60 * (n % 6), 60 * (n // 6)]
    return {"v": 1, "size": size, "last": last, "at": at, "mid": mid, "lone": {}}


# ── 무게 ─────────────────────────────────────────────────────────────

def test_weights_by_edge_kind_and_long_mention_lists_are_shared():
    rows = [_row(i) for i in range(1, 10)] + [_row(2, parent=1), _row(99, tags="조수")]
    rows[2]["req_id"] = 1
    g = _graph(rows, deps=[(4, 1)], said={5: (1,), 6: (1, 2, 3, 4), 7: (1, 2, 3, 99)})
    w = issuemap.weights(g)
    assert (w[(1, 2)], w[(1, 3)], w[(1, 4)], w[(1, 5)]) == (3 + 0, 3, 2, 1)
    assert w[(1, 6)] == w[(4, 6)] == 0.75          # 넷을 부른 글은 3 을 나눠 갖는다
    assert w[(1, 7)] == 1                          # 큰 창을 부른 것은 세지 않는다
    assert not any(99 in pair for pair in w)


def test_hubs_are_nowhere():
    rows = _group(1, 20) + [_row(99, "open", tags="조수", title="창"), _row(100, "done", parent=99)]
    g = _graph(rows)
    body = issuemap.settle(g)
    assert "99" not in body["at"] and "99" not in body["lone"]
    assert 99 not in {i for i, *_ in issuemap.seat(g, body)}
    assert all("창" not in name for name in issuemap.words(g, body).values())


# ── 곳과 번호 ────────────────────────────────────────────────────────

def test_same_input_same_answer_whatever_the_order():
    rows = _group(1, 30, open_every=4) + _group(101, 25) + [_row(201, "open"), _row(202)]
    said = {105: (3, 7), 210: ()}
    one = issuemap.settle(_graph(rows, said=said))
    two = issuemap.settle(_graph(rows, said=said, order=-1))
    assert json.dumps(one, sort_keys=True) == json.dumps(two, sort_keys=True)
    later = rows + _group(301, 14)
    assert issuemap.settle(_graph(later), one) == issuemap.settle(_graph(later, order=-1), two)


def _touching(seed, *, count=4, size=30, mentions=60):
    """서로 맞닿은 덩이 `(행, 언급)` — 자라는 덩이 `count` 개가 언급 `mentions` 줄로 얽혀, 한 번 이어 나눠서는 곳이 멎지 않는 씨앗이 있다."""
    rows = []
    for j in range(count):
        rows += _tree(1000 * (j + 1), size, seed=seed + j)
    ids = [r["id"] for r in rows]
    rnd = random.Random(seed)
    said = {i: (rnd.choice(ids),) for i in rnd.sample(ids, mentions)}
    return rows, said


def test_the_first_day_comes_to_rest():
    """처음 나눈 곳이 멎어 있어야 한다 — 아니면 다음 날 바뀐 것도 없이 점이 다른 곳으로 옮긴다."""
    for rows, said in (_touching(25), _touching(54, count=3, size=20, mentions=30)):
        g = _graph(rows, said=said)
        body = issuemap.settle(g)
        assert issuemap.moved(body, issuemap.settle(g, body))["changed"] == 0


def test_a_later_day_comes_to_rest():
    """이슈가 늘어 다시 나눈 날도 멎어 있어야 한다 — 그다음 날 같은 그림이면 옮기는 이슈가 없다."""
    rows, said = _touching(2)
    first = issuemap.settle(_graph(rows, said=said))
    rows = rows + [_row(9000 + n, parent=1000 * (n % 4 + 1) + n % 30) for n in range(25)]
    rnd = random.Random(3)
    ids = [r["id"] for r in rows]
    said = {**said, **{i: (rnd.choice(ids),) for i in rnd.sample(ids, 25)}}
    grown = _graph(rows, said=said)
    second = issuemap.settle(grown, first)
    assert issuemap.moved(second, issuemap.settle(grown, second))["changed"] == 0


def test_merged_places_take_the_larger_number_and_retired_numbers_stay_retired():
    today = _group(1, 34)                                            # 어제의 두 곳이 오늘은 한 덩이다
    before = _before({4: range(1, 21), 7: range(21, 35), 8: range(901, 913)}, last=8)
    body = issuemap.settle(_graph(today), before)
    assert set(_places(body)) == {4}
    again = issuemap.settle(_graph(today + _group(501, 15)), body)
    assert set(_places(again)) == {4, 9} and again["last"] == 9      # 없어진 7·8 은 다시 안 쓴다


def test_half_is_counted_among_yesterdays_issues_that_are_still_in_the_map():
    """30건 곳에서 8건이 지워지고 8건이 큰 창이 되고 10건이 새로 들어도 남은 14건이 다 모여 있으면 같은 번호다(이름은 번호를 따른다)."""
    before = _before({3: range(1, 31)}, last=8)
    rows = _group(1, 30)
    rows = [rows[0]] + rows[9:17] + [dict(r, tags="조수") for r in rows[1:9]] + rows[25:30]   # 1, 10~17, 26~30 이 남는다
    rows += [_row(101 + n, parent=1) for n in range(10)]
    body = issuemap.settle(_graph(rows), before)
    assert set(_places(body)) == {3} and body["last"] == 8


def test_split_place_keeps_number_on_the_larger_side():
    rows = _group(1, 24) + _group(101, 16)
    before = _before({3: [r["id"] for r in rows]}, last=5)
    places = _places(issuemap.settle(_graph(rows), before))
    assert len(places[3] & set(range(1, 25))) > 12 and not places[3] & set(range(101, 117))
    assert set(range(101, 117)) <= set().union(*(ids for c, ids in places.items() if c > 5))


def test_a_growing_place_splits():
    first = _group(1, 14)
    body = issuemap.settle(_graph(first))
    assert len(_places(body)) == 1
    grown = first + [dict(r, parent_id=r["parent_id"] or 1) for r in _group(101, 40)] \
        + [dict(r, parent_id=r["parent_id"] or 2) for r in _group(201, 40)]
    after = issuemap.settle(_graph(grown), body)
    places = _places(after)
    home = {i: c for c, ids in places.items() for i in ids}
    assert home[101] != home[201]
    assert max(len(ids) for ids in places.values()) < 60


def test_new_body_version_starts_over_without_reusing_numbers():
    rows = _group(1, 20)
    old = dict(issuemap.settle(_graph(rows)), v=0, last=30)
    body = issuemap.settle(_graph(rows), old)
    assert min(_places(body)) == 31


def test_promoted_issue_keeps_its_spot_under_the_new_number():
    rows = _group(1, 20) + [_row(30)]
    body = issuemap.settle(_graph(rows))
    spot = body["at"].pop("30")
    body["at"]["7000030"] = spot                    # 어제는 옛 번호였다
    after = issuemap.settle(_graph(rows, moved={7000030: 30}), body)
    assert after["at"]["30"] == spot
    assert (30, spot[1], spot[2], -1) in issuemap.seat(_graph(rows, moved={7000030: 30}), body)


# ── 날마다의 자리 ────────────────────────────────────────────────────

def _world(day):
    """열흘 동안 자라는 관제소 — 덩이 넷, 사이의 언급, 날마다 닫히는 일, 이음 없는 것."""
    rows, said = [], {}
    for k in range(4):
        rows += _tree(1000 * (k + 1), 16 + 9 * k + (4 + k) * day, seed=k + 2)
    rnd = random.Random(7)
    ids = [r["id"] for r in rows]
    for i in ids[::11]:
        said[i] = (rnd.choice(ids[:40]),)
    for r in rows:
        if (r["id"] + 3 * day) % 9 == 0 or r["id"] % 1000 > 12 + (4 + r["id"] // 1000 - 1) * day:
            r["state"] = "open"
    rows += [_row(10 + n, "open" if n % 3 == 0 and n + 2 * day > 20 else "done") for n in range(12 + 2 * day)]
    return _graph(rows, said=said)


def _crowded(body):
    """같은 곳의 다른 점과 20 안쪽으로 붙은 점의 비율."""
    bad = total = 0
    for ids in _places(body).values():
        spots = [body["at"][str(i)][1:] for i in ids]
        total += len(spots)
        bad += sum(any(math.dist(a, b) < 20 for b in spots[:n] + spots[n + 1:]) for n, a in enumerate(spots))
    return bad / total


def test_ten_days_of_growth_move_no_point_more_than_a_sixtieth():
    body = issuemap.settle(_world(0))
    for day in range(1, 11):
        after = issuemap.settle(_world(day), body)
        m = issuemap.moved(body, after)
        assert m["max"] <= 100, (day, m)
        assert _crowded(after) < .02, day
        body = after
    assert len(_places(body)) >= 4


def test_continuing_after_several_days_off_keeps_the_step_limits_and_the_numbers():
    """배치가 며칠 꺼진 사이 이슈가 나고 닫히고 지워지고 큰 창이 돼도, 남은 점의 걸음과 곳 번호는 하루를 거른 것과 같은 막이 안이다."""
    first = issuemap.settle(_world(0))
    late = _world(6)
    rows = [dict(r, tags="조수") if r["id"] % 17 == 3 else r for r in late.rows.values() if r["id"] % 13 != 5]
    kept = {r["id"] for r in rows}
    today = _graph(rows, said={i: tuple(v) for i, v in late.calls.items() if i in kept})
    after = issuemap.settle(today, first)
    gone = set(first["at"]) - set(after["at"]) - set(after["lone"])
    assert gone and all(int(k) not in kept or int(k) in today.hubs for k in gone)          # 빠진 점은 지워졌거나 큰 창이 된 것뿐
    assert issuemap.moved(first, after)["max"] <= 100
    big = {c for c, ids in _places(first).items() if len(ids) >= 12}
    assert big and big <= set(_places(after))
    assert all(c in _places(first) or c > first["last"] for c in _places(after))


def test_unchanged_day_barely_moves():
    rows = _group(1, 60) + _group(101, 45) + _group(201, 30) + _group(301, 8)
    body = issuemap.settle(_graph(rows))
    for _day in range(2):
        after = issuemap.settle(_graph(rows), body)
        m = issuemap.moved(body, after)
        assert m["median"] <= 5 and m["changed"] == 0, m
        body = after


def test_lone_slots_are_stable_and_freed_slots_are_refilled_lowest_first():
    base = _group(1, 20)
    body = issuemap.settle(_graph(base + [_row(i, "open") for i in (31, 32, 33, 34)]))
    assert body["lone"] == {"31": 0, "32": 1, "33": 2, "34": 3}
    rows = base + [_row(31, "open"), _row(32), _row(33, "open"), _row(34), _row(40, "open", day=1),
                   _row(35, "open", day=2)]
    after = issuemap.settle(_graph(rows), body)
    assert after["lone"] == {"31": 0, "33": 2, "40": 1, "35": 3}
    assert after["at"]["32"][0] == 0                # 끝난 것은 칸을 비우고 흩어진다


def test_open_issues_of_a_small_place_stand_with_the_lone_ones():
    body = issuemap.settle(_graph(_group(1, 20, open_every=5) + _group(101, 5, open_every=2)))
    assert set(body["lone"]) == {"102", "104"}
    assert not {"102", "104"} & set(body["at"]) and {"101", "103", "105"} <= set(body["at"])


def test_unlinked_finished_points_keep_yesterdays_spot():
    rows = _group(1, 30) + [_row(i) for i in range(201, 241)]
    body = issuemap.settle(_graph(rows))
    after = issuemap.settle(_graph(rows + [_row(i) for i in range(241, 251)]), body)
    stayed = sum(after["at"][str(i)] == body["at"][str(i)] for i in range(201, 241))
    assert stayed >= 38 and issuemap.moved(body, after)["max"] <= 100
    assert all(after["at"][str(i)][0] == 0 for i in range(201, 251))


def test_empty_one_and_only_unlinked():
    empty = issuemap.settle(_graph([]))
    assert empty["at"] == empty["mid"] == empty["lone"] == {} and empty["last"] == 0
    assert issuemap.seat(_graph([]), empty) == [] and issuemap.words(_graph([]), empty) == {}
    assert issuemap.moved(empty, empty) == {"median": 0, "p95": 0, "max": 0, "changed": 0}
    one = issuemap.settle(_graph([_row(1, "open")]), empty)
    assert one["lone"] == {"1": 0} and one["at"] == {}
    loose = [_row(i, "open" if i % 2 else "done") for i in range(1, 41)]
    body = issuemap.settle(_graph(loose))
    assert len(body["lone"]) == 20 and len(body["at"]) == 20 and body["mid"] == {}
    spots = [(x, y) for _i, x, y, _c in issuemap.seat(_graph(loose), body)]
    assert len(set(spots)) == 40


def test_moved_counts_points_that_changed_place():
    before = _before({1: range(1, 13)}, last=1)
    after = json.loads(json.dumps(before))
    after["at"]["1"] = [2, 900, 900]
    after["at"]["2"][1] += 30
    assert issuemap.moved(before, after) == {"median": 0, "p95": 30, "max": 30, "changed": 1}
    assert issuemap.moved(None, after)["changed"] == 0


def test_moved_pairs_an_issue_with_its_new_number():
    before = _before({1: range(1, 13)}, last=1)
    after = json.loads(json.dumps(before))
    spot = after["at"].pop("1")
    after["at"]["7000001"] = [spot[0], spot[1] + 500, spot[2]]      # 팀으로 올려 번호가 바뀌었다
    assert issuemap.moved(before, after, {1: 7000001})["max"] == 500
    after["at"]["7000001"][0] = 2
    assert issuemap.moved(before, after, {1: 7000001})["changed"] == 1


def _edges(body):
    """`{(곳, 곳): 덩이 원끼리의 사이}`."""
    spots = collections.defaultdict(dict)
    for k, (c, x, y) in body["at"].items():
        if c:
            spots[c][int(k)] = (x - body["mid"][str(c)][0], y - body["mid"][str(c)][1])
    radius = issuemap_shape.radii(spots)
    return {(a, b): math.dist(body["mid"][str(a)], body["mid"][str(b)]) - radius[a] - radius[b]
            for a, b in itertools.combinations(sorted(radius), 2)}


def test_first_day_spreads_places_that_have_no_link_between_them():
    """곳끼리 이음이 하나도 없어도 첫날은 첫날 셈(넓게 편 뒤 좁히기)이라, 이름 있는 곳의 틈까지 두고 선다."""
    body = issuemap.settle(_graph([r for j in range(4) for r in _group(1000 * j + 1, 60)]))
    edges = _edges(body)
    assert len(edges) == 6 and min(edges.values()) >= 2 * issuemap_shape._NAMED_PAD + issuemap_shape._PLACE_GAP, edges


def test_two_named_places_keep_the_wider_gap_though_their_links_pull_them_together():
    """이어진 곳은 곁으로 당기지만, 이름이 서는 곳 둘 사이에는 이름이 어느 덩이 것인지 보이는 틈을 더 둔다."""
    g = _graph(_group(1, 30) + _group(101, 25), said={i: (1,) for i in range(101, 106)})
    body = issuemap.settle(g)
    wide = 2 * issuemap_shape._NAMED_PAD + issuemap_shape._PLACE_GAP
    for _day in range(3):
        (edge,) = _edges(body).values()
        assert wide - 2 <= edge < wide + 60, edge                    # 2 = 좌표를 정수로 적는 몫
        body = issuemap.settle(g, body)


# ── 이름 ─────────────────────────────────────────────────────────────

def test_words_name_places_and_break_ties_with_a_fourth_word():
    rows = _group(1, 14, title="사과 창고 선반") + _group(101, 13, title="사과 창고 선반") + _group(201, 9, title="배 항구")
    rows[20]["title"] += " 지게차"                    # 한 번만 나온 낱말은 셋 안에 못 든다
    g = _graph(rows)
    body = issuemap.settle(g)
    place = {i: str(body["at"][str(i)][0]) for i in (1, 101, 201)}
    names = issuemap.words(g, body)
    assert set(names) == set(place.values())                    # 이름이 서는 크기가 12 여도 낱말은 여덟 건부터
    twins = [names[place[1]], names[place[101]]]
    assert sorted(len(n.split(" · ")) for n in twins) == [3, 4] and len(set(twins)) == 2


def test_words_follow_a_smaller_stored_least():
    g = _graph(_group(1, 14, title="사과 창고") + _group(101, 6, title="배 항구"))
    body = issuemap.settle(g, least=5)
    assert str(body["at"]["101"][0]) in issuemap.words(g, body)
    assert str(body["at"]["101"][0]) not in issuemap.words(g, dict(body, least=12))


# ── 지금의 자리 ──────────────────────────────────────────────────────

def _codes(g, body):
    return {i: c for i, _x, _y, c in issuemap.seat(g, body)}


def test_seat_codes_follow_size_and_state():
    g = _graph(_group(1, 20, open_every=5) + _group(101, 9) + [_row(201, "open"), _row(202)])
    body = issuemap.settle(g)
    assert body["least"] == 12
    code = _codes(g, body)
    assert code[1] == code[2] > 0 and code[101] == -1 and code[201] == 0 and code[202] == -1
    assert _codes(g, issuemap.settle(g, least=8))[101] > 0
    narrow = _codes(g, issuemap.settle(g, least=40))
    assert narrow[1] == -1 and narrow[2] == 0
    assert _codes(g, {k: v for k, v in body.items() if k != "least"}) == code        # 값이 없으면 12


def _in_corner(body, x, y):
    cx, cy, r = issuemap.corner(body)
    return math.dist((x, y), (cx, cy)) <= 1.09 * r + 1        # 줄의 끝은 원보다 조금 나간다


def _assert_counted_as_drawn(g, body):
    """안 끝난 이슈는 안 든 이슈로 세는 것만 안 든 이슈의 자리에 선다."""
    for i, x, y, c in issuemap.seat(g, body):
        if g.open(i):
            assert c >= 0 and (c == 0) == _in_corner(body, x, y), (i, x, y, c)


def test_open_issues_are_drawn_where_they_are_counted_even_after_a_reopen():
    rows = _group(1, 22, open_every=5) + _group(101, 15, open_every=4) + _group(201, 10, open_every=3) \
        + [_row(301, "open"), _row(302), _row(303)]
    again = [dict(r, state="open", done_at=None) if r["id"] in (3, 103, 203, 302) else r for r in rows]
    newer = [_row(401, "open", parent=203, day=5), _row(402, "open", day=6)]
    for least in (8, 12, 20):
        body = issuemap.settle(_graph(rows), least=least)
        _assert_counted_as_drawn(_graph(rows), body)
        _assert_counted_as_drawn(_graph(again + newer), body)
        before = {i: (x, y) for i, x, y, _c in issuemap.seat(_graph(rows), body)}
        after = {i: (x, y) for i, x, y, _c in issuemap.seat(_graph(again), body)}
        small = [i for i, count in ((3, 22), (103, 15), (203, 10)) if count < least]
        assert {i for i in before if before[i] != after[i]} == {*small, 302}            # 옮기는 것은 다시 연 것 가운데 덩이 밖뿐
        more = {i: (x, y) for i, x, y, _c in issuemap.seat(_graph(again + newer), body)}
        assert all(more[i] == after[i] for i in after)


def _loose_body(slots, size=800):
    return {"v": 1, "size": size, "last": 0, "least": 12, "at": {}, "mid": {}, "lone": {str(100 + s): s for s in slots}}


def _loose_spots(slots):
    body = _loose_body(slots)
    out = issuemap.seat(_graph([_row(100 + s, "open") for s in slots]), body)
    return {i - 100: (x, y) for i, x, y, _c in out}


def test_every_loose_slot_has_its_own_row():
    for count in range(1, 41):
        ys = sorted(y for _x, y in _loose_spots(range(count)).values())
        r = issuemap.corner(_loose_body(range(count)))[2]
        assert all(b - a >= r / 32 - 1 for a, b in zip(ys, ys[1:])), count


def test_loose_dots_do_not_touch():
    for count in range(2, 33):
        spots = list(_loose_spots(range(count)).values())
        r = issuemap.corner(_loose_body(range(count)))[2]
        near = min(math.dist(a, b) for i, a in enumerate(spots) for b in spots[:i])
        assert near >= .18 * r, (count, near / r)                  # 셈해 본 가장 좁은 값은 0.187R(서른두 칸)


def test_a_loose_slot_stays_while_others_fill_or_empty():
    full = _loose_spots(range(40))
    for slots in ([0], [7, 39], range(0, 40, 3), range(12)):
        assert all(spot == full[s] for s, spot in _loose_spots(slots).items())


def test_newborns_stand_by_their_neighbours_and_stay_put():
    base = _group(1, 40, open_every=6) + [_row(90, "open")]
    body = issuemap.settle(_graph(base))
    morning = [_row(500 + n, "open", parent=3 + n % 4, day=10 + n) for n in range(30)] \
        + [_row(600, "open", day=50), _row(601, day=51)]
    noon = [_row(700 + n, "open", parent=3, day=100 + n) for n in range(20)] + [_row(800, "open", day=130)]
    early = {i: (x, y, c) for i, x, y, c in issuemap.seat(_graph(base + morning), body)}
    late = {i: (x, y, c) for i, x, y, c in issuemap.seat(_graph(base + morning + noon), body)}
    assert all(late[i] == early[i] for i in early)
    place = body["at"]["3"][0]
    assert early[500][2] == place and math.dist(early[500][:2], body["at"]["3"][1:]) < 600
    spots = [v[:2] for v in late.values()]
    assert len(set(spots)) == len(spots)
    slots = {s: issuemap.seat(_graph(base), {**body, "lone": {"90": s}}) for s in (0, 1, 2)}
    by_slot = {s: next((x, y) for i, x, y, _c in out if i == 90) for s, out in slots.items()}
    assert early[600][:2] == by_slot[1] and early[601][:2] == by_slot[2]      # 안 든 것은 앞의 빈 칸부터
    done = [dict(r, state="done", done_at=r["created"]) for r in morning]
    closed = {i: (x, y) for i, x, y, _c in issuemap.seat(_graph(base + done), body)}
    assert all(closed[i] == early[i][:2] for i in early)          # 끝나도 그 자리다
