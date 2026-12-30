"""#20806 이슈 둘레의 자료 모듈(`issuegraph`) — 다섯 이음, 둘레 하나 뽑기, 찾기, 들머리 판정.

규칙은 `specs/2026-12-29-issue-around-20806-design.md` 2.1~2.5 절이고 응답 꼴은 계획서의 「응답 꼴」 절이다. 제목은 지어낸 것만 쓴다."""
import datetime

import pytest

import issuegraph
import migrate
import tracker


def _ts(hours=0):
    return (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")


def _issue(conn, title="x", *, age=10, **cols):
    """`age` 시간 전에 난 이슈. 칸(`parent_id`·`from_id`·`tags`·`kind`·`state`·`body` …)은 만들 때 규칙을 거치지 않고 바로 넣는다."""
    iid = tracker.create(conn, title, size="S")
    cols = {"created": _ts(age), "updated": _ts(age), **cols}
    conn.execute(f"UPDATE issue SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), iid))
    conn.commit()
    return iid


def _hub(conn, title="창", *, age=100, **cols):
    return _issue(conn, title, age=age, tags="조수", **cols)


def _seat(conn, iid, sid):
    """세션 `sid` 가 `iid` 에 붙었다고 적는다."""
    conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created) VALUES(?, 't', ?, ?)", (iid, sid, _ts()))
    conn.commit()


def _dep(conn, iid, dep_id):
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, created) VALUES(?, ?, ?)", (iid, dep_id, _ts()))
    conn.commit()


def _seal(conn, old, new):
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, ?)", (old, new, _ts()))
    conn.commit()


def _around(conn, iid):
    return issuegraph.around(issuegraph.load(conn), iid)


def _node(a, iid):
    return next(n for n in a["nodes"] if n["id"] == iid)


# ── 이음 ─────────────────────────────────────────────────────────────

def test_parent_wins_over_from_and_missing_parent_does_not_fall_back(conn):
    a, b = _issue(conn), _issue(conn)
    c = _issue(conn, parent_id=a, from_id=b)
    d = _issue(conn, parent_id=99999, from_id=a)
    e = _issue(conn, from_id=b)
    assert _around(conn, c)["anc"] == [a]
    assert _around(conn, d)["anc"] == [] and _node(_around(conn, d), d)["up"] is None
    assert _around(conn, e)["anc"] == [b]


def test_self_link_is_ignored(conn):
    a = _issue(conn)
    conn.execute("UPDATE issue SET parent_id=?, req_id=? WHERE id=?", (a, a, a))
    _dep(conn, a, a)
    got = _around(conn, a)
    assert got["anc"] == [] and got["from"] == [] and got["to"] == [] and _node(got, a)["n"] == 0


def test_session_edge_comes_only_from_a_hub(conn):
    window, plain = _hub(conn), _issue(conn)
    _seat(conn, window, "s-hub")
    _seat(conn, plain, "s-plain")
    a = _issue(conn, src_session="s-hub")
    b = _issue(conn, src_session="s-plain")
    c = _issue(conn, src_session="s-hub", parent_id=b)
    assert _around(conn, a)["anc"] == [window]
    assert _around(conn, b)["anc"] == []
    assert _around(conn, c)["anc"] == [b]
    assert _around(conn, window)["kids"] == {str(window): [a]}


def test_session_edge_takes_the_last_attached_issue_older_than_this_one(conn):
    first, second = _hub(conn), _hub(conn)
    _seat(conn, first, "s")
    _seat(conn, second, "s")
    a = _issue(conn, src_session="s")
    later = _hub(conn, age=1)
    _seat(conn, later, "s")               # 만든 뒤에 난 창은 보지 않는다
    assert _around(conn, a)["anc"] == [second]
    plain = _issue(conn)
    _seat(conn, plain, "t")
    _seat(conn, first, "u")
    _seat(conn, plain, "u")
    assert _around(conn, _issue(conn, src_session="u"))["anc"] == []       # 마지막이 창이 아니면 앞의 창으로 가지 않는다


def test_session_edge_goes_by_birth_not_by_number(conn):
    """번호가 아니라 난 때다 — 팀에 올린 큰 창은 팀 번호가 작거나 커도 난 때로 가른다."""
    a = _issue(conn, age=10, src_session="s")
    before = _hub(conn, age=100)          # 번호는 `a` 보다 큰데 먼저 났다
    _seat(conn, before, "s")
    assert _around(conn, a)["anc"] == [before]
    assert issuegraph.worth(conn, a, 1) is True and issuegraph.worth(conn, before, 1) is True
    late = _hub(conn, age=1)              # 난 뒤에 생긴 창
    b = _issue(conn, age=10, src_session="t")
    _seat(conn, late, "t")
    assert _around(conn, b)["anc"] == []
    assert issuegraph.worth(conn, b, 1) is False and issuegraph.worth(conn, late, 1) is False


def test_session_edge_breaks_a_birth_tie_by_number(conn):
    first = _hub(conn)
    a = _issue(conn, src_session="s")
    second = _hub(conn)
    for iid in (first, a, second):
        conn.execute("UPDATE issue SET created='2026-01-02T03:04:05' WHERE id=?", (iid,))
    _seat(conn, first, "s")
    _seat(conn, second, "s")
    assert _around(conn, a)["anc"] == [first]
    assert issuegraph.worth(conn, a, 1) is True and issuegraph.worth(conn, second, 1) is False


def test_session_edge_of_a_promoted_window_uses_its_first_birth(conn):
    """올린 창의 새 행 `created` 는 올린 때다 — 봉한 옛 행과 새 행 가운데 이른 쪽이 난 때다."""
    new = _hub(conn, age=1)
    old = _hub(conn, age=100)
    a = _issue(conn, age=10, src_session="s")
    _seat(conn, old, "s")
    _seal(conn, old, new)
    assert _around(conn, a)["anc"] == [new]
    assert issuegraph.worth(conn, a, 1) is True
    assert issuegraph.worth(conn, new, 1) is True and issuegraph.worth(conn, old, 1) is True


def test_session_edge_matches_bg_id_too(conn):
    window = _hub(conn)
    conn.execute("INSERT INTO issue_session(issue_id, tmux, bg_id, created) VALUES(?, 't', 'bg1', ?)", (window, _ts()))
    a = _issue(conn, src_session="bg1")
    assert _around(conn, a)["anc"] == [window]


def test_mention_pattern(conn):
    hit, skip = _issue(conn, "가"), _issue(conn, "나")
    body = f"a/#{skip} &#{skip}; #{skip}.5 abc#{skip} 앞#{skip} #99999 (#{hit}) #{hit}"
    me = _issue(conn, "다", body=body)
    got = _around(conn, me)
    assert got["from"] == [[hit, ""]] and got["to"] == []
    assert _around(conn, hit)["to"] == [[me, ""]]


@pytest.mark.parametrize("text, found", [
    ("그래서 #123.", ["123"]), ("#123. 다음 문장", ["123"]), ("#123, 그리고", ["123"]),      # 문장 끝의 마침표는 번호의 것이 아니다
    ("결정 #20806.3", []), ("#123.45", []),                                                   # 점 뒤에 숫자가 이으면 결정 번호나 소수다
])
def test_mention_before_a_full_stop(text, found):
    assert issuegraph._MENTION.findall(text) == found


def test_mention_in_title_counts(conn):
    a = _issue(conn)
    me = _issue(conn, f"#{a} 뒤처리")
    assert _around(conn, me)["from"] == [[a, ""]]


def test_from_and_to_words_and_order(conn):
    req = _issue(conn, "요건", state="done")
    before = _issue(conn, "먼저", state="done")
    called = _issue(conn, "부른 것")
    window = _hub(conn, "창 언급")
    me = _issue(conn, "가운데", req_id=req, body=f"#{called} #{window}")
    after = _issue(conn, "다음", state="done")
    item = _issue(conn, "달린 것", req_id=me)
    child = _issue(conn, "자식", parent_id=me)
    side = _hub(conn, "따로 창", parent_id=child)
    quiet = _issue(conn, "부른 곳 하나", state="done", body=f"#{me}")
    busy = _issue(conn, "이어진 것이 더 많은 부른 곳", state="done", body=f"#{me}")
    _issue(conn, "그 밑", state="done", parent_id=busy)
    caller = _issue(conn, "안 끝난 부른 곳", body=f"#{me}")
    _dep(conn, me, before)
    _dep(conn, after, me)
    got = _around(conn, me)
    # 이름 있는 것(8)이 앞서고, 안 끝난 것(4)이 그다음, 큰 창(-6)은 그 뒤다. 점수가 같으면 이어진 것이 많은 쪽이 앞선다
    assert got["from"] == [[req, "요건"], [before, "선행"], [called, ""], [window, ""]]
    assert got["to"] == [[item, "달린 이슈"], [after, "다음 차례"], [caller, ""], [side, "따로 선 창"], [busy, ""], [quiet, ""]]
    assert got["kids"] == {str(me): [child]}
    assert [n["id"] for n in got["nodes"]] == [me, child, req, before, called, window, item, after, caller, side, busy, quiet]


def test_each_number_stands_once_at_its_first_place(conn):
    a = _issue(conn, "위")
    me = _issue(conn, "가운데", parent_id=a, req_id=a, body="")
    child = _issue(conn, "밑", parent_id=me)
    conn.execute("UPDATE issue SET body=? WHERE id=?", (f"#{a} #{child}", me))
    _dep(conn, a, me)
    got = _around(conn, me)
    assert got["anc"] == [a] and got["kids"] == {str(me): [child]} and got["from"] == [] and got["to"] == []


# ── 온 길, 가지, 큰 창 ───────────────────────────────────────────────

def test_climb_stops_after_a_hub_but_a_hub_centre_still_climbs(conn):
    top = _issue(conn, "꼭대기")
    window = _hub(conn, parent_id=top)
    mid = _issue(conn, parent_id=window)
    leaf = _issue(conn, parent_id=mid)
    assert _around(conn, leaf)["anc"] == [mid, window]
    assert _around(conn, window)["anc"] == [top]


def test_kids_are_in_birth_order_and_hubs_are_not_entered(conn):
    me = _issue(conn, age=50)
    young = _issue(conn, age=2, parent_id=me)
    old = _issue(conn, age=20, parent_id=me)
    window = _hub(conn, parent_id=old)
    under = _issue(conn, parent_id=window)
    grand = _issue(conn, parent_id=old)
    got = _around(conn, me)
    assert got["kids"] == {str(me): [old, young], str(old): [grand]}
    assert got["to"] == [[window, "따로 선 창"]]
    assert under not in [n["id"] for n in got["nodes"]]


def test_side_counts_the_other_branches_of_each_ancestor(conn):
    top = _issue(conn)
    mid = _issue(conn, parent_id=top)
    _issue(conn, parent_id=top)
    _issue(conn, parent_id=top)
    me = _issue(conn, parent_id=mid)
    assert _around(conn, me)["side"] == {str(mid): 0, str(top): 2}


def test_cycle_does_not_loop(conn):
    a = _issue(conn, "가")
    b = _issue(conn, "나", parent_id=a)
    c = _issue(conn, "다", parent_id=b, state="done")
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (c, a))
    conn.commit()
    got = _around(conn, a)
    ids = [n["id"] for n in got["nodes"]]
    assert sorted(ids) == [a, b, c] and got["anc"] == [c, b]
    for i in (a, b, c):
        node = _node(got, i)
        assert node["all"] == 2
    assert _node(got, a)["left"] == 1 and _node(got, c)["left"] == 2


def test_counts_at_any_depth_without_hubs(conn):
    me = _issue(conn)
    child = _issue(conn, parent_id=me, state="done")
    _issue(conn, parent_id=child)
    _issue(conn, from_id=child, state="hold")
    window = _hub(conn, parent_id=me)
    _issue(conn, parent_id=window)
    _issue(conn, req_id=me)
    node = _node(_around(conn, me), me)
    assert (node["all"], node["left"], node["kids"], node["items"]) == (3, 2, 1, 1)
    assert _node(_around(conn, child), child)["kids"] == 2


# ── 점의 칸 ──────────────────────────────────────────────────────────

def test_node_fields(conn):
    up = _issue(conn, "가" * 111)
    me = _issue(conn, "나" * 110, parent_id=up, end_kind="완료", done_at=_ts(1), state="done", body=f"#{up}")
    got = _around(conn, me)
    assert got["id"] == me and datetime.datetime.fromisoformat(got["at"])
    node = _node(got, me)
    row = tracker.get(conn, me)
    assert node["t"] == "나" * 110 and node["s"] == "done" and node["end"] == "완료" and node["hub"] == 0
    assert node["b"] == row["created"] and node["d"] == row["done_at"]
    assert node["up"] == [up, "가" * 109 + "…"]
    assert node["n"] == 1                                     # 부모이자 언급이어도 이웃은 하나
    assert got["nodes"][1]["d"] is None and got["nodes"][1]["end"] == ""


def test_done_time_is_null_while_not_done(conn):
    a = _issue(conn, done_at=_ts(1))                          # 다시 연 이슈에 남은 때
    assert _node(_around(conn, a), a)["d"] is None


def test_chat_is_a_hub_node_and_idea_is_not_a_node(conn):
    chat = _issue(conn, "대화", kind="chat")
    _seat(conn, chat, "c")
    idea = _issue(conn, "조각", kind="idea")
    a = _issue(conn, src_session="c", body=f"#{idea}")
    got = _around(conn, a)
    assert got["anc"] == [chat] and _node(got, chat)["hub"] == 1 and got["from"] == []
    assert _around(conn, idea) is None and _around(conn, 99999) is None


# ── 봉한 옛 번호 ─────────────────────────────────────────────────────

def test_sealed_old_number_moves_to_the_new_one(conn):
    top, first = _issue(conn, "위"), _issue(conn, "처음 쪽")
    new = _issue(conn, "새 번호", age=1)
    old = _issue(conn, "옛 번호", age=30, parent_id=top, from_id=first)
    child = _issue(conn, "자식", parent_id=old)
    item = _issue(conn, "달린 것", req_id=old)
    waiting = _issue(conn, "기다림")
    speaker = _issue(conn, "말함", body=f"#{old}")
    _dep(conn, waiting, old)
    _seal(conn, old, new)
    got = _around(conn, old)
    assert got["id"] == new and got["anc"] == [top]
    assert got["kids"] == {str(new): [child]}
    assert got["to"] == [[waiting, "다음 차례"], [item, "달린 이슈"], [speaker, ""]]
    assert old not in [n["id"] for n in got["nodes"]]
    assert _node(got, new)["b"] == tracker.get(conn, old)["created"]


def test_sealed_new_keeps_its_own_parent(conn):
    a, b = _issue(conn), _issue(conn)
    new = _issue(conn, parent_id=b)
    old = _issue(conn, parent_id=a)
    _seal(conn, old, new)
    assert _around(conn, new)["anc"] == [b]
    assert _around(conn, a)["kids"] == {}


def test_sealed_without_the_new_row_keeps_the_old_one(conn):
    old = _issue(conn, "옛 것")
    _seal(conn, old, 99999)
    assert _around(conn, old)["id"] == old


def test_same_number_seal_is_not_a_move(conn):
    a = _issue(conn)
    _seal(conn, a, a)
    assert _around(conn, a)["id"] == a


def test_kids_born_at_the_same_time_stand_by_number(conn):
    me = _issue(conn)
    first, second = _issue(conn, parent_id=me), _issue(conn, parent_id=me)
    conn.execute("UPDATE issue SET created='2026-01-02T03:04:05' WHERE id IN (?,?)", (first, second))
    assert _around(conn, me)["kids"] == {str(me): [first, second]}


def test_a_chain_of_promotions_goes_to_its_end(conn):
    """올린 것을 또 올려도 끝 번호 하나만 남는다 — 그림과 들머리가 같게 따라간다."""
    a, b, c = _issue(conn, state="done"), _issue(conn, state="done"), _issue(conn, state="done")
    _issue(conn, parent_id=a)
    _seal(conn, a, b)
    _seal(conn, b, c)
    for iid in (a, b, c):
        got = _around(conn, iid)
        assert got["id"] == c and _node(got, c)["left"] == 1, iid
        assert issuegraph.worth(conn, iid, 9) is True, iid
    assert {n["id"] for n in _around(conn, c)["nodes"]}.isdisjoint({a, b})


def test_a_circle_of_seals_does_not_loop(conn):
    a, b = _issue(conn), _issue(conn)
    _seal(conn, a, b)
    _seal(conn, b, a)
    assert _around(conn, a)["id"] == a and issuegraph.worth(conn, a, 1) is False


def test_two_old_numbers_of_one_issue_inherit_from_the_smaller(conn):
    low_up, high_up = _issue(conn), _issue(conn)
    new = _issue(conn)
    low, high = _issue(conn, parent_id=low_up), _issue(conn, parent_id=high_up)
    _seal(conn, high, new)               # 적힌 차례가 아니라 번호 차례다
    _seal(conn, low, new)
    assert _around(conn, new)["anc"] == [low_up]


# ── 찾기 ─────────────────────────────────────────────────────────────

def test_find_order(conn):
    for _ in range(11):
        _issue(conn, "채움")
    ten = _issue(conn, "Alpha 1 report", age=30, state="done")     # 12
    g_new = _issue(conn, "alpha report 1", age=5)
    g_old = _issue(conn, "report alpha 1", age=20)
    g = issuegraph.load(conn)
    assert [h[0] for h in issuegraph.find(g, "  ALPHA report ")] == [g_new, g_old, ten]
    assert issuegraph.find(g, "#1")[0][0] == 1
    assert [h[0] for h in issuegraph.find(g, "1", n=3)][0] == 1     # 같은 번호가 「1 로 시작」보다 앞
    assert issuegraph.find(g, "alpha", n=1) == [[g_new, "alpha report 1", "open"]]
    assert issuegraph.find(g, "  ") == [] and issuegraph.find(g, "#") == [] and issuegraph.find(g, "없는말") == []


def test_find_by_a_sealed_old_number_puts_the_new_issue_first(conn):
    new = _issue(conn, "올린 것", state="done", age=50)
    old = _issue(conn, "올린 것", age=60)
    _seal(conn, old, new)
    other = _issue(conn, f"{old} 를 적은 제목")
    g = issuegraph.load(conn)
    assert [h[0] for h in issuegraph.find(g, f"#{old}")] == [new, other]


def test_find_puts_finished_after_unfinished_in_the_same_rank(conn):
    going = _issue(conn, "견주는 제목", age=20)
    done = _issue(conn, "견주는 제목", age=1, state="done")
    assert [h[0] for h in issuegraph.find(issuegraph.load(conn), "견주는")] == [going, done]


def test_find_normalizes_to_nfc(conn):
    import unicodedata
    a = _issue(conn, unicodedata.normalize("NFD", "한글 제목"))
    assert [h[0] for h in issuegraph.find(issuegraph.load(conn), "한글")] == [a]


# ── 본문은 바뀐 것만 다시 읽는다 ─────────────────────────────────────

class _Counting:
    """본문 칸을 읽어 간 행의 번호를 모은다."""

    def __init__(self, conn):
        self.conn, self.bodies = conn, []

    def execute(self, sql, params=()):
        cur = self.conn.execute(sql, params)
        if "body" not in sql:
            return cur
        rows = cur.fetchall()
        self.bodies += [r["id"] for r in rows]
        return iter(rows)


def test_second_load_reads_only_the_changed_body(conn):
    a, b = _issue(conn, "가"), _issue(conn, "나")
    me = _issue(conn, "다")
    first = _Counting(conn)
    issuegraph.load(first)
    assert sorted(first.bodies) == [a, b, me]
    conn.execute("UPDATE issue SET body=?, updated=? WHERE id=?", (f"#{a}", _ts(-1), me))
    conn.commit()
    second = _Counting(conn)
    g = issuegraph.load(second)
    assert second.bodies == [me]
    assert issuegraph.around(g, me)["from"] == [[a, ""]]
    conn.execute("DELETE FROM issue WHERE id=?", (b,))
    conn.commit()
    third = _Counting(conn)
    issuegraph.load(third)
    assert third.bodies == [] and b not in issuegraph._cache[1]


def test_cache_does_not_cross_databases(tmp_path):
    seen = []
    for name, body in (("one.db", "#1"), ("two.db", "")):
        c = tracker.connect(str(tmp_path / name))
        _issue(c, "가")
        _issue(c, "나", body=body, updated="2026-01-01T00:00:00")
        seen.append(issuegraph.around(issuegraph.load(c), 2)["from"])
        c.close()
    assert seen == [[[1, ""]], []]


# ── 들머리 ───────────────────────────────────────────────────────────

def _statements(conn, iid, least):
    got = []
    conn.set_trace_callback(got.append)
    try:
        answer = issuegraph.worth(conn, iid, least)
    finally:
        conn.set_trace_callback(None)
    return answer, got


def test_worth_zero_reads_nothing(conn):
    assert _statements(conn, 99999, 0) == (True, [])
    assert _statements(conn, 99999, -1) == (True, [])


def test_worth_counts_neighbours_without_mentions(conn):
    me = _issue(conn, state="done")
    up = _issue(conn, state="done")
    req = _issue(conn, state="done")
    conn.execute("UPDATE issue SET parent_id=?, req_id=? WHERE id=?", (up, req, me))
    _issue(conn, state="done", body=f"#{me}")                 # 언급은 안 센다
    assert issuegraph.worth(conn, me, 2) is True
    assert issuegraph.worth(conn, me, 3) is False
    _dep(conn, me, _issue(conn, state="done"))
    assert issuegraph.worth(conn, me, 3) is True
    assert issuegraph.worth(conn, me, 4) is False
    _dep(conn, _issue(conn, state="done"), me)
    assert issuegraph.worth(conn, me, 4) is True
    _issue(conn, state="done", req_id=me)
    assert issuegraph.worth(conn, me, 5) is True
    assert issuegraph.worth(conn, me, 6) is False


def test_worth_counts_the_same_neighbour_once(conn):
    a = _issue(conn, state="done")
    me = _issue(conn, state="done", parent_id=a, req_id=a)
    _dep(conn, me, a)
    assert issuegraph.worth(conn, me, 2) is False


def test_worth_sees_unfinished_work_at_depth_but_not_past_a_hub(conn):
    me = _issue(conn, state="done")
    child = _issue(conn, state="done", parent_id=me)
    window = _hub(conn, parent_id=child, state="open")
    _issue(conn, parent_id=window)
    assert issuegraph.worth(conn, me, 9) is False
    _issue(conn, from_id=_issue(conn, state="done", parent_id=child))
    assert issuegraph.worth(conn, me, 9) is True


def test_worth_of_a_hub_follows_its_session_issues(conn):
    window = _hub(conn, state="done")
    _seat(conn, window, "s")
    a = _issue(conn, state="done", src_session="s")
    assert issuegraph.worth(conn, window, 1) is True
    assert issuegraph.worth(conn, window, 2) is False
    assert issuegraph.worth(conn, a, 1) is True
    _issue(conn, parent_id=a)
    assert issuegraph.worth(conn, window, 9) is True


def test_worth_of_a_hub_skips_session_issues_that_belong_elsewhere(conn):
    window = _hub(conn, state="done")
    _seat(conn, window, "s")
    other = _hub(conn, state="done")
    _seat(conn, other, "s")
    _issue(conn, src_session="s")                             # 뒤에 붙은 창의 것
    assert issuegraph.worth(conn, window, 1) is False
    assert issuegraph.worth(conn, other, 1) is True


def test_worth_of_a_sealed_number(conn):
    new = _issue(conn, state="done")
    old = _issue(conn, state="done")
    _issue(conn, parent_id=old)
    _seal(conn, old, new)
    assert issuegraph.worth(conn, new, 9) is True
    assert issuegraph.worth(conn, old, 9) is True


def test_worth_of_a_promoted_hub_counts_sessions_attached_to_its_old_number(conn):
    new = _hub(conn, age=1, state="done")
    old = _hub(conn, age=100, state="done")
    _seat(conn, old, "s")
    a = _issue(conn, src_session="s")
    _seal(conn, old, new)
    got = _around(conn, new)
    assert got["kids"] == {str(new): [a]} and _node(got, new)["left"] == 1
    assert issuegraph.worth(conn, new, 9) is True and issuegraph.worth(conn, old, 9) is True


def test_worth_of_a_hub_skips_session_issues_that_have_a_parent(conn):
    window = _hub(conn, state="done")
    _seat(conn, window, "s")
    _issue(conn, state="done", src_session="s", parent_id=_issue(conn, state="done"))
    assert issuegraph.worth(conn, window, 1) is False


def test_worth_does_not_take_the_requirement_of_a_sealed_row(conn):
    """새 행이 물려받는 것은 위를 가리키는 칸뿐이다 — 옛 행의 요건 칸은 그림에 없다."""
    req = _issue(conn, state="done")
    new = _issue(conn, state="done")
    old = _issue(conn, state="done", req_id=req)
    _seal(conn, old, new)
    assert _node(_around(conn, req), req)["n"] == 0
    assert issuegraph.worth(conn, req, 1) is False


def test_worth_of_a_sealed_number_reads_below_the_new_one(conn):
    new = _issue(conn, state="done")
    old = _issue(conn, state="done")
    _issue(conn, parent_id=new)
    _seal(conn, old, new)
    assert issuegraph.worth(conn, old, 9) is True


def test_worth_of_a_missing_issue_or_idea(conn):
    assert issuegraph.worth(conn, 99999, 1) is False
    assert issuegraph.worth(conn, _issue(conn, kind="idea", state="done"), 1) is False


def test_worth_statements_are_few_and_never_scan_issues(conn):
    window = _hub(conn)
    _seat(conn, window, "s")
    req = _issue(conn, state="done")
    me = _issue(conn, state="done", src_session="s", req_id=req)
    _dep(conn, me, _issue(conn, state="done"))
    _issue(conn, state="done", req_id=me)
    _issue(conn, state="done", parent_id=me)
    _seal(conn, _issue(conn, state="done"), _issue(conn, state="done"))
    answer, sql = _statements(conn, me, 9)
    assert answer is False
    assert len(sql) <= 6, sql
    _never_scans(conn, sql)


def test_worth_of_a_hub_is_bounded_and_never_scans_issues(conn):
    new, old = _hub(conn, state="done"), _hub(conn, state="done")
    _seat(conn, old, "s")
    _seat(conn, new, "t")
    _issue(conn, state="done", src_session="s")
    _issue(conn, state="done", src_session="t")
    _seal(conn, old, new)
    answer, sql = _statements(conn, new, 9)
    assert answer is False
    assert len(sql) <= 11, sql
    _never_scans(conn, sql)


def _never_scans(conn, sql):
    for one in sql:
        assert "body" not in one
        if one.lstrip().upper().startswith(("SELECT", "WITH")):
            for row in conn.execute("EXPLAIN QUERY PLAN " + one):
                words = row[3].split()
                assert not (words[0] == "SCAN" and words[1] in ("issue", "issue_session", "i", "issue_live")), (one, row[3])


@pytest.mark.parametrize("least", [1, 2, 3, 6])
def test_worth_agrees_with_the_graph(conn, least):
    """들머리 판정(색인만 읽는 길)과 둘레(다 읽는 길)가 같은 이음을 본다 — 언급만 뺀다."""
    window = _hub(conn, state="done")
    _seat(conn, window, "s")
    a = _issue(conn, state="done", src_session="s")
    b = _issue(conn, state="done", parent_id=a)
    c = _issue(conn, state="done", from_id=b, req_id=a)
    d = _issue(conn, state="open", parent_id=window)
    e = _issue(conn, state="done", parent_id=99999, src_session="s")
    new = _issue(conn, state="done")
    old = _issue(conn, state="done", parent_id=c)
    _seal(conn, old, new)
    _dep(conn, e, old)
    for iid in (window, a, b, c, d, e, new, old):
        g = issuegraph.load(conn)
        got = issuegraph.around(g, iid)
        me = got["id"]
        node = _node(got, me)
        assert issuegraph.worth(conn, iid, least) == (node["n"] >= least or node["left"] > 0), (iid, least)


# ── 최근 2주 (설계 `specs/2026-12-30-issue-river-20806-design.md` 2절) ──────────────────────────────

TODAY = datetime.date(2026, 12, 30)


def _ago(days):
    return TODAY - datetime.timedelta(days=days)


def _born(conn, title="x", ago=0, at="12:00:00", **cols):
    """`TODAY` 에서 `ago` 일 앞의 `at` 시각에 난 이슈."""
    when = f"{_ago(ago).isoformat()}T{at}"
    return _issue(conn, title, created=when, updated=when, **cols)


def _window(conn, sid, ago=60, tags="조수", **cols):
    """세션 `sid` 가 붙은 큰 창."""
    iid = _born(conn, "창", ago=ago, tags=tags, **cols)
    _seat(conn, iid, sid)
    return iid


def _river(conn, first=None, last=None, **kw):
    return issuegraph.river(issuegraph.load(conn), first or _ago(14), last or TODAY, **kw)


def _ids(r):
    return [n["id"] for n in r["nodes"]]


def _sides(r):
    return {n["id"]: n["side"] for n in r["nodes"]}


def test_river_small_number_born_from_a_bigger_numbered_window_is_on_the_window_side(conn):
    """팀에 올린 이슈는 번호가 작다 — 번호가 아니라 이음으로 양쪽을 가른다."""
    early = _born(conn, "팀에 올린 것", ago=2, src_session="s")
    window = _window(conn, "s")
    assert early < window
    r = _river(conn)
    assert _sides(r) == {early: 1, window: 1}
    assert r["rooms"] == [window] and r["main"] == window


def test_river_does_not_count_windows_and_chats_but_counts_support_and_coordination(conn):
    window = _born(conn, ago=1, tags="조수")
    temp = _born(conn, ago=1, tags="임시조수")
    chat = _born(conn, ago=1, kind=tracker.CHAT_KIND)
    support = _born(conn, "[기술지원] 지어낸 곳", ago=1, tags="기술지원")
    coord = _born(conn, ago=1, tags=tracker.COORD_TAG)
    plain = _born(conn, ago=1)
    g = issuegraph.load(conn)
    assert issuegraph.counted(g) == {support, coord, plain}
    assert issuegraph.counted(g, ids={window, temp, chat, plain}) == {plain}
    r = _river(conn)
    assert _ids(r) == [support, coord, plain] and r["rooms"] == [] and r["main"] is None
    assert r["days"][13] == [_ago(1).isoformat(), 0, 3, 3]          # 큰 창인 기술지원·조정도 안 끝난 수에 든다


def test_river_side_is_decided_by_the_first_hub_on_the_way_up(conn):
    window = _window(conn, "s")
    temp = _window(conn, "t", tags="임시조수")
    support = _born(conn, ago=40, tags="기술지원", parent_id=window)
    direct = _born(conn, ago=3, src_session="s")
    deep = _born(conn, ago=2, parent_id=direct)
    under_temp = _born(conn, ago=2, src_session="t")
    under_support = _born(conn, ago=2, parent_id=support)      # 처음 만나는 창이 기술지원이면 위의 조수는 보지 않는다
    alone = _born(conn, ago=2)
    r = _river(conn)
    got = _sides(r)
    assert [got[i] for i in (direct, deep, under_temp, under_support, alone)] == [1, 1, 1, 0, 0]
    assert r["rooms"] == [window, temp]
    assert [r["nodes"][-2]["id"], r["nodes"][-1]["id"]] == [window, temp]
    assert sum(d[1] for d in r["days"]) == 3 and sum(d[2] for d in r["days"]) == 2
    assert sum(d[1] + d[2] for d in r["days"]) == len(issuegraph.counted(issuegraph.load(conn))) - 1   # 두 주 앞의 기술지원만 빠진다


def test_river_parent_outside_the_repo_filter_still_decides_the_side(conn):
    window = _window(conn, "s")
    middle = _born(conn, ago=30, src_session="s")
    child = _born(conn, ago=1, parent_id=middle)
    r = _river(conn, ids={child})
    assert _sides(r) == {child: 1, window: 1} and r["rooms"] == [window]
    assert r["days"][13] == [_ago(1).isoformat(), 1, 0, 1]
    assert next(n for n in r["nodes"] if n["id"] == child)["up"][0] == middle


def test_river_counts_every_day_of_the_window_including_empty_ones(conn):
    _born(conn, ago=14, at="00:00:00")
    _born(conn, ago=14, state="done")
    _born(conn, ago=0, at="23:59:59", state="hold")
    out_before = _born(conn, ago=15, at="23:59:59")
    out_after = _born(conn, ago=-1, at="00:00:00")
    r = _river(conn)
    assert [d[0] for d in r["days"]] == [_ago(n).isoformat() for n in range(14, -1, -1)]
    assert r["days"][0] == [_ago(14).isoformat(), 0, 2, 1] and r["days"][-1] == [_ago(0).isoformat(), 0, 1, 1]
    assert all(d[1:] == [0, 0, 0] for d in r["days"][1:-1])
    assert out_before not in _ids(r) and out_after not in _ids(r)


def test_river_nodes_stand_by_birth_and_carry_the_around_fields(conn):
    later = _born(conn, "나중", ago=1)
    sooner = _born(conn, "먼저", ago=5, state="done", done_at=f"{_ago(4)}T09:00:00", end_kind="완료")
    r = _river(conn)
    assert _ids(r) == [sooner, later] and r["cut"] == 0
    g = issuegraph.load(conn)
    assert r["nodes"][0] == {**issuegraph._node(g, sooner, {}), "side": 0, "room": None}
    # 화면이 읽는 칸은 계획서 「응답 꼴」이 정한다 — `_node` 와 견주기만 하면 `_node` 에서 빠진 칸을 못 본다
    wanted = {"id", "t", "s", "b", "d", "n", "hub", "end", "up", "all", "left", "kids", "items", "side", "room"}
    assert [set(n) for n in r["nodes"]] == [wanted, wanted]


def test_river_room_is_the_first_window_even_through_an_older_parent(conn):
    """창이 여럿일 때 화면이 창 하나에서 난 것을 모두 밝히려면, 두 주 앞의 이슈를 거쳐 온 것도 제 창을 알아야 한다."""
    one, two = _window(conn, "s"), _window(conn, "t")
    old = _born(conn, ago=30, src_session="s")                     # 두 주보다 앞이라 `nodes` 에 없다
    child = _born(conn, ago=2, parent_id=old)
    other = _born(conn, ago=1, src_session="t")
    outside = _born(conn, ago=1)
    r = _river(conn)
    assert {n["id"]: n["room"] for n in r["nodes"]} == {child: one, other: two, outside: None, one: None, two: None}


def test_river_main_room_is_the_unfinished_one_with_the_most(conn):
    done = _window(conn, "d", ago=50, state="done")
    small = _window(conn, "a", ago=49)
    first = _window(conn, "b", ago=48)
    second = _window(conn, "c", ago=47)
    for sid, n in (("d", 5), ("a", 1), ("b", 2), ("c", 2)):
        for _ in range(n):
            _born(conn, ago=2, src_session=sid)
    assert _river(conn)["main"] == first and first < second       # 같은 수면 번호가 작은 쪽
    assert _river(conn)["rooms"] == [done, small, first, second]
    conn.execute("UPDATE issue SET state='done' WHERE id IN (?, ?, ?)", (small, first, second))
    conn.commit()
    assert _river(conn)["main"] == done                            # 모두 끝났으면 모두에서


def test_river_cap_keeps_unfinished_then_most_connected(conn):
    lonely_done = _born(conn, ago=5, state="done")
    busy_done = _born(conn, ago=4, state="done")
    _born(conn, ago=20, parent_id=busy_done)                       # 두 주 밖의 이웃도 센다
    lonely_open = _born(conn, ago=3)
    r = _river(conn, most=2)
    assert _ids(r) == [busy_done, lonely_open] and r["cut"] == 1
    assert sum(d[1] + d[2] for d in r["days"]) == 3 and lonely_done not in _ids(r)
    assert _ids(_river(conn, most=1)) == [lonely_open]


def test_river_cap_does_not_shrink_rooms(conn):
    window = _window(conn, "s")
    _born(conn, ago=2, src_session="s", state="done")
    r = _river(conn, most=0)
    assert r["rooms"] == [window] and r["main"] == window and _ids(r) == [window] and r["cut"] == 1


def test_river_survives_a_loop_of_parents(conn):
    a = _born(conn, ago=2)
    b = _born(conn, ago=1, parent_id=a)
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (b, a))
    conn.commit()
    assert _sides(_river(conn)) == {a: 0, b: 0}


def test_span_of_now_and_of_a_given_start(conn):
    _born(conn, ago=100)
    g = issuegraph.load(conn)
    now = issuegraph.span(g, TODAY)
    assert tuple(now) == (_ago(14), TODAY, True, _ago(28), None)
    for start in (_ago(14), _ago(3), _ago(-40)):
        assert issuegraph.span(g, TODAY, start=start) == now
    stale = issuegraph.span(g, TODAY, start=_ago(15))       # 날이 지난 주소 — 그 열나흘 그대로, 다음은 지금
    assert tuple(stale) == (_ago(15), _ago(2), False, _ago(29), _ago(14))
    past = issuegraph.span(g, TODAY, start=_ago(42))
    assert tuple(past) == (_ago(42), _ago(29), False, _ago(56), _ago(28))
    empty = issuegraph.span(g, TODAY, start=datetime.date(1, 1, 1))
    assert (empty.first, empty.prev) == (datetime.date(1, 1, 1), None)


def test_span_walk_covers_every_counted_issue_once_and_holding_agrees(conn):
    agos = (0, 14, 15, 28, 29, 42, 43, 99)
    made = [_born(conn, ago=a, at=at) for a in agos for at in ("00:00:00", "23:59:59")]
    _born(conn, ago=300, tags="조수")                        # 창은 첫 이슈가 아니다
    g = issuegraph.load(conn)
    walk = [issuegraph.span(g, TODAY)]
    while walk[-1].prev:
        walk.append(issuegraph.span(g, TODAY, start=walk[-1].prev))
    seen = [i for s in walk for i in _ids(issuegraph.river(g, s.first, s.last))]
    assert sorted(seen) == sorted(made)
    for s in walk:
        for i in _ids(issuegraph.river(g, s.first, s.last)):
            assert issuegraph.span(g, TODAY, holding=i) == s
    for newer, older in zip(walk, walk[1:]):
        assert older.next == newer.first and older.last + datetime.timedelta(days=1) == newer.first
    assert walk[0].next is None and walk[-1].first <= _ago(99) <= walk[-1].last


def test_span_holding_a_missing_or_uncounted_issue_is_none(conn):
    window = _born(conn, ago=1, tags="조수")
    chat = _born(conn, ago=1, kind=tracker.CHAT_KIND)
    elsewhere = _born(conn, ago=1)
    g = issuegraph.load(conn)
    for n in (window, chat, 99999):
        assert issuegraph.span(g, TODAY, holding=n) is None
    assert issuegraph.span(g, TODAY, holding=elsewhere, ids=set()) is None
    assert issuegraph.span(g, TODAY, holding=elsewhere, ids={elsewhere}).now is True


def test_span_follows_a_sealed_number_and_the_repo_filter(conn):
    new = _born(conn, "올린 것", ago=1)
    old = _born(conn, "올린 것", ago=20)
    _seal(conn, old, new)
    mine = _born(conn, ago=2)
    g = issuegraph.load(conn)
    assert issuegraph.span(g, TODAY, holding=old) == issuegraph.span(g, TODAY, holding=new)
    assert issuegraph.span(g, TODAY, holding=old).first == _ago(28)     # 난 때는 옛 행의 것
    assert issuegraph.span(g, TODAY, ids={mine}).prev is None and issuegraph.span(g, TODAY).prev == _ago(28)


def test_find_among_shows_only_those_numbers(conn):
    a, b = _born(conn, "alpha 하나"), _born(conn, "alpha 둘")
    g = issuegraph.load(conn)
    assert [h[0] for h in issuegraph.find(g, "alpha", among={a})] == [a]
    assert issuegraph.find(g, f"#{b}", among={a}) == []
    assert issuegraph.find(g, "alpha", n=1, among={a, b}) == issuegraph.find(g, "alpha", n=1)
