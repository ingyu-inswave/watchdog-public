"""#20134 판 B Task 4·6 — 일 계산(`workspan.first_of`·`work_of`·`closed_at`)과 목록용 일괄 색인(`workspan.index`).

규칙 전문은 `specs/2026-12-10-work-span-design.md` 5절과 시안 `decisions.md` 판단 8·16·29·48·1.4 절. 처음 이슈는 부모 칸과
`from_id` 를 따라 올라간 꼭대기(허브에서 멈춘다), 막는 것은 처음 이슈·부모 칸 구성원·띄운 이어 생긴 것, 안 띄운 이어 생긴 것과
그 아래는 남겨 둔 것이다. 시각은 지금에서 거꾸로 잰 상대값만 쓴다(픽스처 절대 날짜 금지)."""
import datetime

import tracker
import workspan


def _ts(hours=0, days=0):
    d = datetime.datetime.now() - datetime.timedelta(hours=hours, days=days)
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def _issue(conn, title="x", *, age=10, parent=None, came_from=None, **cols):
    """`age` 시간 전에 만든 이슈. `came_from` 은 손으로 넣는 `from_id`(만들 때 규칙을 거치지 않는다)."""
    iid = tracker.create(conn, title, size="S", parent_id=parent, **cols)
    conn.execute("UPDATE issue SET created=?, updated=?, from_id=? WHERE id=?", (_ts(age), _ts(age), came_from, iid))
    conn.commit()
    return iid


def _launch(conn, iid, age, bg_id=None):
    tracker.add_session(conn, iid, "t", bg_id=bg_id or f"s{iid:07d}-{age}")
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=? AND bg_id=?",
                 (_ts(age), iid, bg_id or f"s{iid:07d}-{age}"))
    conn.commit()
    return _ts(age)


def _close(conn, iid, age):
    stamp = _ts(age)
    conn.execute("UPDATE issue SET state='done', done_at=?, updated=? WHERE id=?", (stamp, stamp, iid))
    conn.commit()
    return stamp


def _ids(w):
    return [m["id"] for m in w["members"]]


def test_single_issue_is_its_own_work(conn):
    a = _issue(conn, "처음")
    w = workspan.work_of(conn, a)
    assert w["size"] == 1 and w["blocking"] == [a] and w["left"] == []
    assert w["end"] is None and w["last_closed"] is None and w["reopen"] is None
    assert w["first"] == {"id": a, "title": "처음", "state": "open", "closed_at": None}
    assert w["start"] == tracker.get(conn, a)["created"]
    assert w["members"] == [{"id": a, "title": "처음", "state": "open", "depth": 0, "link": "root", "up": None,
                             "launched": False, "blocking": True, "closed": None}]
    assert workspan.work_of(conn, 99999) is None and workspan.first_of(conn, 99999) is None


def test_start_prefers_started_at(conn):
    a = _issue(conn)
    stamp = _ts(8)
    conn.execute("UPDATE issue SET started_at=? WHERE id=?", (stamp, a))
    conn.commit()
    assert workspan.work_of(conn, a)["start"] == stamp


def test_unlaunched_from_is_left_not_blocking(conn):
    a = _issue(conn, age=10)
    b = _issue(conn, age=6, came_from=a)
    t_a = _close(conn, a, 5)
    for x in (a, b):
        w = workspan.work_of(conn, x)
        assert w["first"]["id"] == a
        assert w["end"] == t_a and w["last_closed"] == t_a
        assert w["blocking"] == [] and w["left"] == [b]
    m = w["members"][1]
    assert (m["id"], m["link"], m["up"], m["launched"], m["blocking"]) == (b, "from", a, False, False)


def test_launched_from_blocks(conn):
    a = _issue(conn, age=10)
    b = _issue(conn, age=7, came_from=a)
    _launch(conn, b, 6)                                # 처음 이슈가 열려 있을 때 띄웠다 — 다시 열림이 아니다
    t_a = _close(conn, a, 5)
    w = workspan.work_of(conn, a)
    assert w["end"] is None and w["blocking"] == [b] and w["left"] == []
    assert w["last_closed"] == t_a and w["first"]["closed_at"] == t_a
    assert w["members"][1]["launched"] and w["members"][1]["blocking"]
    assert w["reopen"] is None


def test_parent_child_of_left_is_left(conn):
    a = _issue(conn, age=10)
    b = _issue(conn, age=8, came_from=a)               # 안 띄운 이어 생긴 것
    c = _issue(conn, age=7, parent=b)
    _launch(conn, c, 6)                                # 세션이 있어도 남겨 둔 것 아래라 남겨 둔 것
    w = workspan.work_of(conn, c)
    assert w["first"]["id"] == a and _ids(w) == [a, b, c]
    assert w["blocking"] == [a] and w["left"] == [b, c]
    mc = w["members"][2]
    assert (mc["link"], mc["up"], mc["depth"], mc["launched"], mc["blocking"]) == ("parent", b, 2, True, False)
    d = _issue(conn, age=5, came_from=b)               # 남겨 둔 것에서 이어 생긴 것은 띄웠어도 남겨 둔 것
    _launch(conn, d, 4)
    w = workspan.work_of(conn, a)
    assert w["blocking"] == [a] and w["left"] == [b, c, d]


def test_end_is_latest_close(conn):
    a = _issue(conn, age=20)
    c = _issue(conn, age=15, parent=a)
    b = _issue(conn, age=14, came_from=a)
    _launch(conn, b, 13)
    _close(conn, a, 9)
    t_b = _close(conn, b, 4)
    _close(conn, c, 7)
    w = workspan.work_of(conn, a)
    assert w["blocking"] == [] and w["left"] == []
    assert w["end"] == t_b and w["last_closed"] == t_b
    assert _ids(w) == sorted([a, b, c])               # 같은 위 아래는 id 차례


def test_end_waits_for_last_open_blocker(conn):
    a = _issue(conn, age=20)
    c = _issue(conn, age=15, parent=a)
    t_a = _close(conn, a, 9)
    w = workspan.work_of(conn, a)
    assert w["end"] is None and w["blocking"] == [c] and w["last_closed"] == t_a


def test_first_of_walks_mixed(conn):
    a = _issue(conn, age=10)
    b = _issue(conn, age=9, came_from=a)
    c = _issue(conn, age=8, parent=b)
    assert workspan.first_of(conn, c) == a
    assert workspan.first_of(conn, b) == a and workspan.first_of(conn, a) == a
    w = workspan.work_of(conn, c)
    assert [(m["id"], m["depth"], m["link"], m["up"]) for m in w["members"]] == [
        (a, 0, "root", None), (b, 1, "from", a), (c, 2, "parent", b)]


def test_parent_link_wins_over_from_in_walk(conn):
    """부모 칸이 있는 행은 `from_id` 가 있어도 부모 칸 자식으로만 걷는다."""
    a = _issue(conn, age=10)
    p = _issue(conn, age=9)
    c = _issue(conn, age=8, parent=p, came_from=a)
    assert workspan.first_of(conn, c) == p
    assert _ids(workspan.work_of(conn, a)) == [a]
    assert _ids(workspan.work_of(conn, p)) == [p, c]


def test_hub_stops_walk(conn):
    a = _issue(conn, tags="기술지원")
    b = _issue(conn, came_from=a)                      # 만들 때 규칙은 허브를 거르지만 손으로 넣어도
    assert tracker.get(conn, b)["from_id"] == a
    assert workspan.first_of(conn, b) == b
    assert workspan.first_of(conn, a) == a
    assert _ids(workspan.work_of(conn, b)) == [b]
    assert _ids(workspan.work_of(conn, a)) == [a]      # 허브에서 생긴 것은 허브의 일이 아니다
    x = _issue(conn, "보통")
    h = _issue(conn, "아래 허브", parent=x, tags="조수")
    assert workspan.first_of(conn, h) == h
    assert _ids(workspan.work_of(conn, x)) == [x]      # 허브는 위 이슈의 구성원도 아니다


def test_walk_over_all_rows_keeps_hub_rule(conn):
    """순수 걷기는 모든 행을 받아도(목록용 일괄 색인 꼴) 허브 아래를 걷지 않는다."""
    hub = _issue(conn, tags="기술지원")
    b = _issue(conn, came_from=hub)
    rows = {r["id"]: dict(r) for r in conn.execute(f"SELECT {workspan.ROW_COLS} FROM issue_task")}
    w = workspan._walk(rows, workspan._kids(rows), {}, hub)
    assert [m["id"] for m in w["members"]] == [hub]
    assert [m["id"] for m in workspan._walk(rows, workspan._kids(rows), {}, b)["members"]] == [b]


def test_mixed_cycle_terminates(conn):
    a = _issue(conn, age=10)
    b = _issue(conn, age=9)
    conn.execute("UPDATE issue SET from_id=? WHERE id=?", (b, a))
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a, b))
    conn.commit()
    first = workspan.first_of(conn, a)
    assert first == workspan.first_of(conn, b) == min(a, b)   # 순환 안 가장 작은 번호 — 어느 쪽에서 올라가도 같다
    c = _issue(conn, age=8, came_from=b)               # 순환에 매달린 꼬리도 같은 처음 이슈
    assert workspan.first_of(conn, c) == first
    for x in (a, b, c):
        w = workspan.work_of(conn, x)
        assert w["first"]["id"] == first
        assert sorted(_ids(w)) == sorted([a, b, c]) and len(_ids(w)) == 3
    idx = workspan.index(conn)
    assert {idx[x]["first"] for x in (a, b, c)} == {first}


def test_from_missing_or_idea_is_ignored(conn):
    a = _issue(conn, came_from=99999)
    idea = tracker.create(conn, "조각", kind="idea")
    c = _issue(conn, came_from=idea)
    assert workspan.first_of(conn, a) == a and workspan.first_of(conn, c) == c
    assert workspan.work_of(conn, a)["size"] == 1 and workspan.work_of(conn, c)["size"] == 1
    assert workspan.first_of(conn, idea) is None       # 조각은 일이 아니다


def test_done_without_done_at_uses_updated(conn):
    a = _issue(conn, age=10)
    stamp = _ts(3)
    conn.execute("UPDATE issue SET state='done', done_at=NULL, updated=? WHERE id=?", (stamp, a))
    conn.commit()
    row = tracker.get(conn, a)
    assert workspan.closed_at(row, None) == stamp
    later, earlier = _ts(1), _ts(5)
    assert workspan.closed_at(row, later) == later
    assert workspan.closed_at(row, earlier) == stamp
    w = workspan.work_of(conn, a)
    assert w["first"]["closed_at"] == stamp and w["end"] == stamp


def test_closed_at_open_is_none_and_late_launch_counts(conn):
    a = _issue(conn, age=10)
    assert workspan.closed_at(tracker.get(conn, a), _ts(1)) is None
    _close(conn, a, 6)
    late = _launch(conn, a, 2)                         # 닫힌 뒤 띄운 기록 — 그 때가 닫힌 때(사본 #20079)
    assert workspan.work_of(conn, a)["end"] == late


def test_reopen_when_left_gets_launched(conn):
    a = _issue(conn, age=10)
    b = _issue(conn, age=7, came_from=a)               # a 가 열려 있을 때 생겼지만 안 띄웠다
    t0 = _close(conn, a, 6)
    t1 = _launch(conn, b, 4)
    w = workspan.work_of(conn, a)
    assert w["end"] is None and w["blocking"] == [b]
    assert w["reopen"] == {"end": t0, "by": b, "at": t1}
    t2 = _close(conn, b, 1)                            # 다시 끝나도 지난 끝은 남는다(「다시 끝남」 판정 재료)
    w = workspan.work_of(conn, a)
    assert w["end"] == t2 and w["reopen"] == {"end": t0, "by": b, "at": t1}


def test_parent_followup_is_not_reopen(conn):
    a = _issue(conn, age=10)
    c = _issue(conn, age=7, parent=a)                  # 닫히기 전 생긴 부모 칸 후속
    _close(conn, a, 6)
    _launch(conn, c, 4)
    w = workspan.work_of(conn, a)
    assert w["end"] is None and w["blocking"] == [c] and w["reopen"] is None


def test_requested_by_src_kind(conn):
    def made(kind, session=""):
        iid = _issue(conn)
        conn.execute("UPDATE issue SET src_kind=?, src_session=? WHERE id=?", (kind, session, iid))
        conn.commit()
        return workspan.work_of(conn, iid)["requested"]

    assert made("web") and made("ingest") and made("sync") and made("")
    assert not made("cli", "zzzz9999")
    hub = _issue(conn, "허브", tags="조수")
    _launch(conn, hub, 5, bg_id="hub12345-aaaa")
    plain = _issue(conn, "보통")
    _launch(conn, plain, 5, bg_id="pln12345-aaaa")
    assert made("cli", "hub12345")                     # 허브 창의 세션이 만든 것
    assert not made("cli", "pln12345")


# ── 목록용 일괄 색인(Task 6) ─────────────────────────────────────────────────────────────────────────────────────

def _many(conn):
    """Task 4 시나리오 몇 개를 한 DB 에 — 남겨 둔 것·띄운 이어 생긴 것·섞인 나무·허브·없는 처음 쪽·조각·순환·홀로."""
    a = _issue(conn, age=30)                           # 남겨 둔 것 + 띄운 이어 생긴 것 + 부모 칸 자식
    b = _issue(conn, age=28, came_from=a)
    c = _issue(conn, age=27, came_from=a)
    _launch(conn, c, 26)
    d = _issue(conn, age=25, parent=c)
    _issue(conn, age=24, parent=b)
    _close(conn, a, 20)
    _close(conn, d, 19)
    e = _issue(conn, age=18)                           # 다 닫힌 일 — 끝이 있다
    f = _issue(conn, age=17, parent=e)
    _close(conn, f, 12)
    _close(conn, e, 10)
    _launch(conn, e, 9)                                # 닫힌 뒤 띄운 기록이 닫힌 때
    p = _issue(conn, age=16)                           # 부모 칸이 from 을 이긴다
    _issue(conn, age=15, parent=p, came_from=e)
    hub = _issue(conn, "허브", tags="기술지원")        # 허브 — 아래는 저마다 처음
    g = _issue(conn, came_from=hub)
    _issue(conn, came_from=g)
    _issue(conn, "아래 허브", parent=p, tags="조수")
    _issue(conn, came_from=99999)                      # 없는 처음 쪽
    idea = tracker.create(conn, "조각", kind="idea")
    _issue(conn, came_from=idea)
    x = _issue(conn, age=14)                           # 섞인 순환
    y = _issue(conn, age=13, parent=x)
    conn.execute("UPDATE issue SET from_id=? WHERE id=?", (y, x))
    conn.commit()
    _issue(conn, "홀로")
    return idea


def test_index_matches_work_of(conn):
    idea = _many(conn)
    idx = workspan.index(conn)
    every = [r["id"] for r in conn.execute("SELECT id FROM issue_task")]
    assert idea not in every and idea not in idx
    multi = 0
    for i in every:
        w = workspan.work_of(conn, i)
        if w["size"] == 1:
            assert i not in idx
            continue
        multi += 1
        brief = idx[i]
        assert type(brief) is dict
        assert brief["first"] == w["first"]["id"]
        assert brief["first_state"] == w["first"]["state"] and brief["first_closed"] == w["first"]["closed_at"]
        assert (brief["start"], brief["end"]) == (w["start"], w["end"])
        assert brief["blocking"] == w["blocking"] and brief["left"] == w["left"]
        assert brief["size"] == w["size"] and brief["ids"] == _ids(w)
        assert brief["reopen"] == w["reopen"] and brief["first_title"] == w["first"]["title"]      # 행 시트 세 줄(이슈 #20134 판단 36)의 재료
        assert workspan.span_lines(brief) == workspan.span_lines(w)
        assert brief["blocks"] == next(m["blocking"] for m in w["members"] if m["id"] == i)
    assert multi == 13                                  # a 일 5·e 일 2·p 일 2·g 일 2·순환 2
    assert set(idx) == {i for i in every if workspan.work_of(conn, i)["size"] > 1}


def test_index_members_share_values(conn):
    a = _issue(conn, age=10)
    b = _issue(conn, age=8, came_from=a)               # 안 띄운 — 남겨 둔 것
    c = _issue(conn, age=7, parent=a)
    idx = workspan.index(conn)
    want = {"first": a, "first_state": "open", "first_closed": None, "start": tracker.get(conn, a)["created"],
            "end": None, "blocking": [a, c], "left": [b], "size": 3, "ids": [a, b, c],
            "first_title": "x", "last_closer": a, "reopen": None}      # 끝 셋은 행 시트 세 줄(이슈 #20134 판단 36)의 재료
    for i, blocks in ((a, True), (b, False), (c, True)):
        assert idx[i] == {**want, "blocks": blocks}
    idx[a]["blocking"].append(0)                       # 한 행을 고쳐도 같은 일의 다른 행은 그대로
    assert idx[c]["blocking"] == [a, c]


def test_index_skips_single_issue_works(conn):
    a = _issue(conn, "홀로")
    hub = _issue(conn, "허브", tags="조수")
    h = _issue(conn, came_from=hub)                    # 허브에서 생긴 것 — 허브도 그것도 홀로
    m = _issue(conn, came_from=99999)
    idx = workspan.index(conn)
    assert not {a, hub, h, m} & set(idx)
    b = _issue(conn, came_from=a)
    idx = workspan.index(conn)
    assert set(idx) >= {a, b} and not {hub, h, m} & set(idx)


def test_index_two_queries(conn):
    _many(conn)
    selects = []
    conn.set_trace_callback(lambda q: selects.append(q) if q.lstrip().upper().startswith("SELECT") else None)
    try:
        workspan.index(conn)
    finally:
        conn.set_trace_callback(None)
    assert len(selects) <= 2, selects
