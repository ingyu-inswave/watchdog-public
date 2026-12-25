"""#20657 — 닫혔는데 일이 안 끝난 처음 이슈(제 행으로 떼어 낸 것)의 고정과 결정은 제 행만 진다.

사슬: 처음 이슈 a(닫힘) → 자식 b(열림, 부모 칸). 일이 안 끝나 a 는 「막힘」 행으로 b 바로 위에 따로 선다(`collapse_chains(keep=)`).
「그 행의 구성원」을 읽는 동작(`row_index`·`row_members`)과 오른쪽 판(`flow.one`)이 목록과 같은 답을 내는지 잰다."""
import pytest

import flow
import flow_view as fv
import issues
import mineact
import tracker
import workspan
from test_workspan_list import _build, _close, _issue, _row, cold  # noqa: F401 — cold 는 픽스처


def _pair(conn):
    a = _issue(conn, "처음", age=100)
    b = _issue(conn, "자식", age=90, parent=a)
    _close(conn, a, 50)
    return a, b


def _ask(conn, iid):
    t = f"{tracker.DECISION_PREFIX} 어디로 보낼까 — 1) 담당자에게만 2) 팀 전체에"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, t), t)
    conn.commit()


def _pins(conn):
    return {r["id"]: (r["pinned"], r["pin_rank"]) for r in conn.execute("SELECT id, pinned, pin_rank FROM issue")}


def test_unpin_leaves_the_other_row_alone(conn, cold):
    a, b = _pair(conn)
    for i in (a, b):
        tracker.set_pinned(conn, i, 1)
    assert set(tracker.unpin_chain(conn, b)) == {b}
    assert _pins(conn)[a][0] == 1 and mineact._chain_pin(conn, a)[0] and not mineact._chain_pin(conn, b)[0]
    tracker.set_pinned(conn, b, 1)
    assert set(tracker.unpin_chain(conn, a)) == {a} and _pins(conn)[b][0] == 1


def test_pin_drag_between_the_two_rows_is_saved(conn, cold):
    a, b = _pair(conn)
    for i in (a, b):
        tracker.set_pinned(conn, i, 1)
    for order in ([b, a], [a, b]):
        assert tracker.pin_order(conn, order)
        assert sorted((a, b), key=lambda i: _pins(conn)[i][1]) == order
        pinned = sorted((r for r in _build(conn) if r["pin"]), key=tracker.pin_key)
        assert [r["iid"] for r in pinned] == order


@pytest.mark.parametrize("exc", (True, False))
def test_open_decision_stands_on_its_own_row_only(conn, cold, exc):
    a, b = _pair(conn)
    _ask(conn, a)
    rows = _build(conn)
    ra, rb = _row(rows, a), _row(rows, b)
    assert (ra["decisions"], ra["ask_iid"], ra["action"]["kind"]) == (1, a, "answer") and ra["work_wait"]
    assert (rb["decisions"], rb["ask_iid"]) == (0, None) and rb["action"]["kind"] != "answer"
    assert rows.index(ra) + 1 == rows.index(rb)                         # 「막힘」 행의 자리는 그대로다
    # 결정이 이 행에만 서니 막힘 칸의 접이 밖에서 그 까닭을 맨 앞에 말한다 — 접히면 목록 어디에도 안 보인다
    assert fv.slot_of(ra) == "block" and fv.tail_values(ra)[0][0] == "why" and "결정 1건" in fv.tail_values(ra)[0][1]
    h = fv.render_list(rows, token="T")
    assert "막힘 1건 더" not in h and h.count("결정 1건 답 기다림</span>") >= 1
    one = flow.one(conn, b, exc=exc)                                    # 판과 상세 머리도 같다
    assert one["iid"] == b and one["member_ids"] == [b] and one["decisions"] == 0


def test_panel_of_the_first_issue_is_its_own(conn, cold):
    a, b = _pair(conn)
    assert flow.one(conn, a, exc=True)["iid"] == a
    _ask(conn, a)
    row = flow.one(conn, a, exc=True)                                   # 열린 결정이 있어도 자식의 판으로 바뀌지 않는다
    assert row["iid"] == a and row["decisions"] == 1 and row["work_wait"]


def test_members_agree_with_the_list(conn, cold):
    """떼어 낸 처음 이슈, 함께 닫힌 가운데 이슈, 열린 형제, 보관 중인 것 — 동작이 읽는 구성원과 목록 행이 같다."""
    a, b = _pair(conn)
    mid = _issue(conn, "가운데", age=80, parent=a)
    c = _issue(conn, "형제", age=70, parent=mid)
    parked = _issue(conn, "보관", age=60, parent=a)
    _close(conn, mid, 40)
    conn.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (parked,))
    conn.commit()
    want = {b: {b, mid, parked}, a: {a}, c: {c}}
    keep = frozenset(workspan.pending_ids(workspan.index(conn)))
    assert keep == {a}
    assert {r["id"]: set(r["_fold"]) for r in tracker.collapse_chains(conn, [tracker.get(conn, a)], keep=keep)} == want
    at = tracker.row_index(conn)
    for rep, ms in want.items():
        for i in ms:
            assert at[i] == rep and {m["id"] for m in tracker.row_members(conn, i)} == ms
    # 열린 것이 모두 보관되면 남은 행은 처음 이슈뿐이다 — 보관된 것의 고정이 그 행에 섞이지 않는다
    conn.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id IN (?,?)", (b, c))
    conn.commit()
    at = tracker.row_index(conn)
    assert {m["id"] for m in tracker.row_members(conn, a)} == {a} and [i for i, r in at.items() if r == a] == [a]


def test_finished_first_issue_still_folds(conn, cold):
    """일이 끝나면(자식까지 닫힘) 떼어 내지 않는다 — 한 행이 둘을 진다."""
    a, b = _pair(conn)
    _close(conn, b, 10)
    assert {m["id"] for m in tracker.row_members(conn, b)} == {a, b} and set(tracker.row_index(conn).values()) == {a}


def test_pinned_first_issue_keeps_its_own_row_in_the_pin_list(conn, cold):
    """고정 자리(대화 목록 맨 위)의 재료도 이슈 목록과 같은 고정 행을 낸다 — 자식 행이 처음 이슈의 고정을 물려받지 않는다."""
    a, b = _pair(conn)
    tracker.set_pinned(conn, a, 1)
    (got,) = fv.pin_rows(conn)
    listed = _row(_build(conn), a)
    assert got["iid"] == a and got["work_wait"]                         # 「닫힘 n일 전」이 아니라 이슈 목록처럼 막힘으로 말한다
    assert (got["bucket"], got["lead"], fv.slot_of(got)) == (listed["bucket"], listed["lead"], "block")


def test_sessions_and_requests_of_the_first_issue_stay_on_the_chain_row(conn, cold):
    """목록만이 아니라 오른쪽 판과 상세 머리(`flow.one`)도 자식 행에서 처음 이슈의 승인 대기를 말한다."""
    a, b = _pair(conn)
    assert tracker.merge_req_create(conn, a, "wt-a", "초록")
    conn.execute("UPDATE merge_request SET state='waiting'")
    conn.commit()
    rows = _build(conn)
    assert _row(rows, a)["req_n"] == 0
    for r in (_row(rows, b), flow.one(conn, b, exc=True), flow.one(conn, b)):
        assert (r["iid"], r["req_n"], r["action"]["kind"], r["bucket"]) == (b, 1, "approve", "me")


def test_running_session_of_the_first_issue_is_told_everywhere(conn, monkeypatch):
    """처음 이슈의 세션이 돌면 자식의 목록 행, 판, 예약 예고가 모두 진행 중이다."""
    import datetime as dt
    import sessionlist as sl
    from test_flow import _sess
    a, b = _pair(conn)
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([_sess(a, "work", "sub")], [], 0), ""))
    turn = {"kind": "wait", "word": "예약 · #9 머지되면", "short": "", "broken": None, "wait": {"tag": "wait:merge", "ids": [9]}}
    assert _row(_build(conn), b)["bucket"] == flow.one(conn, b, exc=True)["bucket"] == flow.one(conn, b)["bucket"] == "run"
    assert flow.bucket_if(conn, tracker.get(conn, b), turn, now=dt.datetime.now()) == "run"


def test_mover_button_reads_the_same_members_as_the_move(conn, cold):
    """상세의 「내 목록으로」 줄 — 처음 이슈는 사람이 바란 것, 자식은 세션이 연 것이면 자식 상세는 「내 목록으로」이고 누르면 바뀐다."""
    a, b = _pair(conn)
    conn.execute("UPDATE issue SET asker='me' WHERE id=?", (a,))
    conn.execute("UPDATE issue SET asker='auto' WHERE id=?", (b,))
    conn.commit()
    chain = tracker.chain_of(conn, b)
    line = {i: issues._asker_line("T", tracker.get(conn, i), "", chain=chain, work=workspan.work_of(conn, i)) for i in (a, b)}
    assert fv.TO_ME in line[b] and fv.TO_AUTO in line[a] and _row(_build(conn), b)["auto"]
    assert [m["id"] for m in tracker.row_members(conn, b)] == [b]
