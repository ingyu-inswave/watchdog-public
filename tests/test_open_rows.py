"""열린 이슈는 접히지 않는다(이슈 #20653).

닫힌 이슈에서 열린 자식이 둘 이상 갈라지면 저마다 제 행으로 선다. 번호가 가장 작은 것 하나로 접던 때에는 기다리는 형제가 대표로 서고 일하는
이슈(#2647)가 목록 어디에도 안 보였다 — 행의 번호·제목·단계는 기다리는 이슈 것인데 꼬리는 일하는 이슈의 세션을 말했다."""
import pytest
from helpers import new_issue

import flow
import flow_view as fv
import issues
import issuestage
import mineact
import sessionlist as sl
import tracker
import workspan
from test_flow import _sess


@pytest.fixture
def sess(monkeypatch):
    box = []
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: ((box, [], 0), ""))
    return box


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _split(conn, *states):
    """「인계」로 닫힌 앞 이슈에서 갈라진 자식들 — (앞, 자식…)."""
    root = new_issue(conn, "통합 시험 준비")
    kids = [new_issue(conn, f"자식 {n}", parent_id=root, state=st) for n, st in enumerate(states, 1)]
    for k in kids:
        tracker.add_session(conn, k, "t", bg_id=f"{k:08x}aaaa", claude_sid=f"{k:08x}-aaaa-4aaa-8aaa-000000000000")
    tracker.update(conn, root, state="done", end_kind="인계")
    return (root, *kids)


def _rows(conn, **kw):
    got = flow.collect(conn, branches=False, done_facts=True, stages=True, **kw)
    return flow.rows(**{k: v for k, v in got.items() if k not in ("notes", "stale")})


def _own(rows, iid):
    got = [r for r in rows if r["iid"] == iid and not r.get("exc")]
    assert len(got) == 1, f"#{iid} 의 행이 {len(got)}개다"
    return got[0]


def _html(rows, **kw):
    return fv.render_list(rows, token="T", **kw)


def _row_of(h, key):
    at = h.index(f'data-key="{key}"')
    return h[h.rindex("<div ", 0, at):h.index("</a>", at)]


def test_the_working_sibling_stands_as_running(conn, sess):
    _root, wait, work = _split(conn, "open", "doing")
    sess.append(_sess(work, "work", "sub"))
    rows = _rows(conn)
    assert (_own(rows, work)["bucket"], _own(rows, wait)["bucket"]) == ("run", "wait")
    assert _own(rows, work)["title"] == "자식 2" and _own(rows, work)["member_ids"] == [work]
    assert f"#{work}" in _row_of(_html(rows), f"issue-{work}")


def test_two_working_siblings_stand_as_two_rows(conn, sess):
    _root, a, b = _split(conn, "doing", "doing")
    sess += [_sess(a, "work", "sub"), _sess(b, "work", "sub")]
    rows = _rows(conn)
    assert [_own(rows, i)["bucket"] for i in (a, b)] == ["run", "run"]


def test_an_open_parent_and_its_open_child_are_two_rows(conn, sess):
    p = new_issue(conn, "부모")
    k = new_issue(conn, "자식", parent_id=p, state="doing")
    sess.append(_sess(k, "work", "sub"))
    rows = _rows(conn)
    assert (_own(rows, p)["bucket"], _own(rows, k)["bucket"]) == ("wait", "run")


def test_closed_issues_still_fold_behind_the_first_open_one(conn, sess):
    """닫힌 이슈는 지금처럼 접힌다 — 번호가 가장 작은 열린 이슈의 행이 진다. 열린 것이 하나면 한 행이다."""
    root, a, b = _split(conn, "open", "doing")
    rep = {r["id"]: r for r in tracker.collapse_chains(conn, tracker.list_issues(conn))}
    assert set(rep) == {a, b} and rep[a]["_fold"] == {root, a} and rep[b]["_fold"] == {b}
    tracker.update(conn, a, state="done")
    rep = tracker.collapse_chains(conn, tracker.list_issues(conn))
    assert [(r["id"], r["_chain_n"], "_fold" in r) for r in rep] == [(b, 2, False)]


def test_the_unfolded_line_of_a_sibling_has_stage_and_state(conn, sess):
    root, _wait, work = _split(conn, "open", "doing")
    sess.append(_sess(work, "work", "sub"))
    rows = _rows(conn)
    kid = _row_of(_html(rows, tab="done"), f"kid-{root}-{work}")
    r = _own(rows, work)
    assert issuestage.UNKNOWN not in kid and r["stage"]["w"] in kid
    assert fv.row_tail(r, skip=root) and fv.row_tail(r, skip=root) in kid


def test_number_search_brings_the_typed_issue(conn, sess):
    root, wait, work = _split(conn, "open", "doing")
    rows = _rows(conn)
    for n in (wait, work):
        assert fv._same_number(rows, str(n))["iid"] == n
        h = _html(rows, q=str(n))
        same = h[h.index("data-same"):]
        assert same.index(f'data-key="issue-{n}"') == same.index('data-key="issue-')


def test_a_decision_of_the_hidden_sibling_reaches_my_turn(conn, sess):
    """가려졌던 이슈에 열린 결정 — 그 이슈의 행이 내 차례에 서고, 형제 행은 제 결정이 아닌 것을 말하지 않는다. 탭 수는 그려진 행과 같다."""
    _root, wait, work = _split(conn, "open", "doing")
    text = f"{tracker.DECISION_PREFIX} 어느 빌드로 시험하나 — 1) 가 2) 나"
    issues.decision_from_log(conn, work, tracker.add_log(conn, work, text), text)
    conn.commit()
    rows = _rows(conn)
    assert (_own(rows, work)["bucket"], _own(rows, work)["ask_iid"]) == ("me", work)
    assert (_own(rows, wait)["bucket"], _own(rows, wait)["ask_iid"]) == ("wait", None)
    assert fv.row_href(_own(rows, work)).startswith(f"/issues/{work}/talk")
    assert fv.tab_counts(rows)["work"]["n"] == len(fv.me_order(rows))


def test_the_panel_is_the_issue_itself(conn, sess):
    _root, wait, work = _split(conn, "open", "doing")
    for iid, want in ((wait, {wait}), (work, {work})):          # 닫힌 앞 이슈는 일이 안 끝나 제 행에 선다(이슈 #20657)
        for exc in (True, False):
            row = flow.one(conn, iid, exc=exc)
            assert (row["iid"], set(row["member_ids"])) == (iid, want)


def test_the_panel_shows_only_its_own_decision(conn, sess):
    """기다리는 형제의 판에 다른 이슈의 결정 폼이 서지 않는다."""
    _root, wait, work = _split(conn, "open", "doing")
    text = f"{tracker.DECISION_PREFIX} 어느 빌드로 시험하나 — 1) 가 2) 나"
    issues.decision_from_log(conn, work, tracker.add_log(conn, work, text), text)
    conn.commit()
    assert "data-dp-root" not in fv.render_panel("T", wait)[1]
    assert f'data-iid="{work}"' in fv.render_panel("T", work)[1]


def test_booking_window_judges_the_issue_alone(conn, sess):
    """형제가 도는 중이어도 이 이슈를 예약하면 예약으로 간다고 말한다."""
    import datetime as dt
    _root, wait, work = _split(conn, "open", "doing")
    sess.append(_sess(work, "work", "sub"))
    turn = {"kind": "wait", "word": "예약 · #9 머지되면", "short": "", "broken": None, "wait": {"tag": "wait:merge", "ids": [9]}}
    assert flow.bucket_if(conn, tracker.get(conn, wait), turn, now=dt.datetime.now()) == "resv"


# ── 「그 행의 구성원」에 쓰는 동작 ──────────────────────────────────────────

def _listed(conn):
    """이슈 목록이 접는 그대로 — 일이 안 끝난 닫힌 처음 이슈는 떼어 낸다(`flow.collect` 가 `keep` 을 준다)."""
    return tracker.collapse_chains(conn, tracker.list_issues(conn), keep=frozenset(workspan.pending_ids(workspan.index(conn))))


def test_unpin_and_pin_order_keep_siblings_apart(conn):
    root, a, b = _split(conn, "open", "doing")
    for i in (root, a, b):
        tracker.set_pinned(conn, i, 1)
    assert tracker.pin_order(conn, [b, a])                              # 형제끼리도 끈 차례가 남는다
    rank = {r["id"]: r["_pin_rank"] for r in _listed(conn)}
    assert rank[b] < rank[a]
    assert set(tracker.unpin_chain(conn, a)) == {a}                     # 형제의 고정도, 제 행으로 선 앞 이슈의 고정도 남는다(이슈 #20657)
    assert mineact._chain_pin(conn, root)[0]
    assert mineact._chain_pin(conn, b)[0] and not mineact._chain_pin(conn, a)[0]


def test_row_index_agrees_with_the_folded_list(conn):
    """동작이 읽는 `row_index`·`row_members` 와 목록이 세우는 행(`collapse_chains`)이 같은 답을 낸다."""
    ids = _split(conn, "open", "doing", "done", "hold")
    parked = new_issue(conn, "보관 중", parent_id=ids[0])
    conn.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (parked,))
    conn.commit()
    want = {m: r["id"] for r in _listed(conn) for m in r.get("_fold", {r["id"]})}
    assert want[ids[0]] == ids[0] and want[ids[3]] == ids[1]            # 앞 이슈는 제 행, 닫힌 자식은 첫 열린 행에 접힌다
    at = tracker.row_index(conn)
    assert {i: at[i] for i in (*ids, parked)} == want
    for i in (*ids, parked):
        assert {m["id"] for m in tracker.row_members(conn, i)} == {m for m, r in want.items() if r == want[i]}
