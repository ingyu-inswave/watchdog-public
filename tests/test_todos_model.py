"""할 일 한 화면의 재료(이슈 #2145) — 기다린 시간 글·이슈별 묶기·내 차례 이슈·접는 수."""
import datetime

import defaults
import delegate_model
import reserve
import todos_model
import tracker


def _mk(conn, title, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, title, size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def test_kinds_and_names():
    assert todos_model.KINDS == ("ask", "fail", "stall", "acct", "own", "todo", "rep", "mine")
    assert todos_model.NAMES["todo"] == "리포트 할 일"
    assert todos_model.NAMES["mine"] == "내 차례 이슈"
    assert todos_model.NAMES["ask"] == "답 기다림"


def test_wait_text_units():
    assert todos_model.wait_text(5) == "5분째"
    assert todos_model.wait_text(90) == "1시간째"
    assert todos_model.wait_text(60 * 24 * 3) == "3일째"
    assert todos_model.wait_text(None) == ""


def test_wait_text_boundaries():
    assert todos_model.wait_text(0) == "0분째"
    assert todos_model.wait_text(59) == "59분째"
    assert todos_model.wait_text(60) == "1시간째"
    assert todos_model.wait_text(24 * 60 - 1) == "23시간째"
    assert todos_model.wait_text(24 * 60) == "1일째"
    assert todos_model.wait_text(24 * 60 * 2 - 1) == "1일째"


def test_minutes_since():
    now = datetime.datetime(2026, 11, 27, 12, 0, 0)
    assert todos_model.minutes_since("2026-11-27T11:30:00", now) == 30
    assert todos_model.minutes_since("2026-11-27T13:00:00", now) == 0   # 미래는 0 으로 접는다
    assert todos_model.minutes_since("", now) is None
    assert todos_model.minutes_since("엉터리", now) is None
    assert todos_model.minutes_since(None, now) is None


def test_group_todos_keeps_issue_together():
    rows = [{"id": 1, "issue_id": 10, "created": "2026-11-20T09:00:00"},
            {"id": 2, "issue_id": 20, "created": "2026-11-21T09:00:00"},
            {"id": 3, "issue_id": 10, "created": "2026-11-22T09:00:00"}]
    out = todos_model.group_todos(rows)
    assert [r["id"] for r in out] == [1, 3, 2]


def test_group_todos_orders_inside_by_created_then_id():
    rows = [{"id": 5, "issue_id": 10, "created": "2026-11-22T09:00:00"},
            {"id": 4, "issue_id": 10, "created": "2026-11-22T09:00:00"},
            {"id": 9, "issue_id": 10, "created": "2026-11-20T09:00:00"},
            {"id": 1, "issue_id": None, "created": "2026-11-21T09:00:00"}]
    out = todos_model.group_todos(rows)
    assert [r["id"] for r in out] == [9, 4, 5, 1]
    assert todos_model.group_todos([]) == []


def _fixture(conn):
    """hold 1 · 위임대기 태그 1 · hold:no-launch 1 · owner=me 1 · 보관된 owner=me 1 · 열린 결정 owner=me 1 · owner='' open 2."""
    ids = {}
    ids["hold"] = _mk(conn, "보류 이슈", state="hold")
    ids["dispose"] = _mk(conn, "위임 대기", tags=tracker.DISPOSE_HOLD_TAG)
    ids["nolaunch"] = _mk(conn, "사람이 띄울", tags=tracker.NO_LAUNCH_TAG, owner="claude")
    ids["me"] = _mk(conn, "내가 함", owner="me")
    ids["arch"] = _mk(conn, "보관됨", owner="me")
    assert tracker.archive(conn, ids["arch"], "2999-01-01")
    ids["ask"] = _mk(conn, "답 기다림", owner="me")
    tracker.add_decision(conn, ids["ask"], title="열린 결정", body="b")
    ids["none1"] = _mk(conn, "미정 1")
    ids["none2"] = _mk(conn, "미정 2")
    return ids


def test_mine_issues_reasons_and_folds(conn):
    ids = _fixture(conn)
    out = todos_model.mine_issues(conn, today="2026-11-27")
    # owner=me 「내가 함」(기술지원 아님)은 「내가 할 일」 묶음에 선다(#20787) — 보관·열린 결정 이슈는 거기에도 안 선다
    assert [r["iid"] for r in out["rows"]] == [ids["dispose"], ids["nolaunch"]]
    assert [r["say"] for r in out["rows"]] == ["판정할 차례", "사람이 띄울 판"]
    assert [r["why"] for r in out["rows"]] == ["위임 처분 요약 대기", "사람이 띄울 판"]
    assert len(todos_model.own_issues(conn, today="2026-11-27")) == 1
    assert set(out["rows"][0]) == {"iid", "title", "why", "say", "updated", "state", "field"}
    assert out["hold_n"] == 1
    assert "give_n" not in out                              # 맡길 거리 수는 위 조각이 센다(`todos._gather`, 이슈 #20619)


def test_mine_issues_excludes_open_decision_even_when_why_is_not_decision_title(conn):
    """열린 결정이 있는 이슈는 답 기다림 몫이다 — 사유 글이 아니라 데이터로 가른다."""
    iid = _mk(conn, "결정과 위임대기", tags=tracker.DISPOSE_HOLD_TAG)
    tracker.add_decision(conn, iid, title="무슨 결정", body="b")
    out = todos_model.mine_issues(conn, today="2026-11-27")
    assert iid not in [r["iid"] for r in out["rows"]]
    # 결정을 답하면 다시 선다
    did = conn.execute("select id from issue_decision where issue_id=?", (iid,)).fetchone()["id"]
    tracker.set_decision_state(conn, did, "dropped")
    out = todos_model.mine_issues(conn, today="2026-11-27")
    assert iid in [r["iid"] for r in out["rows"]]


def test_mine_issues_sorts_newest_updated_first_within_reason(conn):
    a = _mk(conn, "먼저", owner="me", tags="기술지원")      # 기술지원 「내가 함」은 이 묶음에 남는다(#20152)
    b = _mk(conn, "나중", owner="me", tags="기술지원")
    conn.execute("update issue set updated='2026-11-01T09:00:00' where id=?", (a,))
    conn.execute("update issue set updated='2026-11-02T09:00:00' where id=?", (b,))
    conn.commit()
    out = todos_model.mine_issues(conn, today="2026-11-27")
    assert [r["iid"] for r in out["rows"]] == [b, a]


def test_mine_issues_skips_done(conn):
    iid = _mk(conn, "끝남", owner="me", state="done")
    assert iid not in [r["iid"] for r in todos_model.mine_issues(conn)["rows"]]


def test_mine_issues_deferred(conn):
    iid = _mk(conn, "결정 둘", owner="me")
    d1 = tracker.add_decision(conn, iid, title="하나", body="b")
    d2 = tracker.add_decision(conn, iid, title="둘", body="b")
    assert tracker.defer_decision(conn, d2, True, at="2026-11-26T10:00:00")
    out = todos_model.mine_issues(conn, today="2026-11-27")
    assert [d["id"] for d in out["deferred"]] == [d2]
    assert set(out["deferred"][0]) == {"id", "iid", "seq", "title", "deferred_at"}
    assert out["deferred"][0]["iid"] == iid and out["deferred"][0]["title"] == "둘"
    assert d1 not in [d["id"] for d in out["deferred"]]


def test_mine_issues_deferred_ordered_by_deferred_at(conn):
    iid = _mk(conn, "결정 셋", owner="me")
    d1 = tracker.add_decision(conn, iid, title="하나", body="b")
    d2 = tracker.add_decision(conn, iid, title="둘", body="b")
    tracker.defer_decision(conn, d1, True, at="2026-11-26T12:00:00")
    tracker.defer_decision(conn, d2, True, at="2026-11-25T12:00:00")
    out = todos_model.mine_issues(conn)
    assert [d["id"] for d in out["deferred"]] == [d2, d1]


def test_deferred_outside_drops_decisions_of_ask_row_issues_keeping_order():
    """답 기다림 행에 선 이슈의 밀어 둔 결정은 끝 줄·접어 둠에서 빠진다 — 나머지는 밀어 둔 순 그대로."""
    deferred = [{"id": 3, "iid": 10}, {"id": 1, "iid": 11}, {"id": 2, "iid": 10}, {"id": 4, "iid": 12}]
    assert [d["id"] for d in todos_model.deferred_outside(deferred, {10})] == [1, 4]
    assert todos_model.deferred_outside(deferred, []) == deferred
    assert todos_model.deferred_outside([], {10}) == []


def test_mine_issues_drops_direct(conn):
    """「내가 함」이고 기술지원이 아닌 행은 「내가 할 일」 묶음(`own_issues`) 몫이라 내 차례 이슈에서 걷는다(이슈 #20787).
    기술지원 「내가 함」 행·사람이 띄울 판은 그대로, 보류는 지금처럼 접는 줄 몫이다."""
    a = _mk(conn, "직접 맡은 일", owner="me")
    b = _mk(conn, "가나은행 현장", owner="me", tags="기술지원")
    hold = _mk(conn, "보류 이슈", owner="me", state="hold")
    nolaunch = _mk(conn, "사람이 띄울", tags=tracker.NO_LAUNCH_TAG, owner="claude")
    # 조수·임시 조수는 이슈 목록이 거르기 끝 층에만 세운다(`flow.tab_key` 의 `sec`) — 「내가 할 일」 탭에 없으니 걷지 않는다(최종 리뷰 5)
    sec = _mk(conn, "조수 창", owner="me", tags="조수")
    tmp = _mk(conn, "임시 조수 창", owner="me", tags="임시조수")
    out = todos_model.mine_issues(conn, today="2026-11-27")
    assert [r["iid"] for r in out["rows"]][0] == nolaunch
    assert sorted(r["iid"] for r in out["rows"]) == sorted([nolaunch, b, sec, tmp])
    assert {r["iid"]: r["why"] for r in out["rows"]}[b] == "내가 함"
    assert {r["iid"]: r["field"] for r in out["rows"]}[b] is True
    assert a not in [r["iid"] for r in out["rows"]] and hold not in [r["iid"] for r in out["rows"]]
    assert [r["iid"] for r in todos_model.own_issues(conn, today="2026-11-27")] == [a]
    assert out["hold_n"] == 1
    assert todos_model.DIRECT_TAIL == "직접 맡은 일 {n}건 — 이슈에서"
    assert todos_model.DIRECT_HREF == "/issues?t=mine"              # 걷은 행 대부분이 서는 탭(최종 리뷰 5)
    # `mine.is_direct`(담당 판정)와 이름이 겹치지 않는다
    assert not hasattr(todos_model, "is_direct") and callable(todos_model.is_direct_row)


def test_give_count_leaves_repair_issues_out():
    """자동 수리 이슈(`auto:repair`, 이슈 #20277)는 사람이 담당을 정할 일이 아니다 — 수와 그 수가 여는 맡길 거리에서 함께 빠지고,
    만든 순에서 찾으면 나온다."""
    conn = tracker.connect()
    try:
        mine, fix = _mk(conn, "사람 이슈"), _mk(conn, "빨강 수리", tags=tracker.REPAIR_TAG)
        assert delegate_model.shown_ids(conn) == {mine}
        assert {r["id"] for r in tracker.made_rows(conn, q="빨강")["rows"]} == {fix}
        assert {r["id"] for r in tracker.made_rows(conn)["rows"]} == {mine, fix}
    finally:
        conn.close()


def test_mine_issues_manual_follows_the_issue_list(conn):
    """이슈 #20579 — 사람이 띄울 판은 이슈 목록의 「내 차례」와 같은 판정이다. 선행이 남은 것과 예약을 취소한 것은 안 선다."""
    mine, first, blocked, canceled = (_mk(conn, "넘긴 판", tags=tracker.NO_LAUNCH_TAG), _mk(conn, "선행"),
                                      _mk(conn, "선행 남음", tags=tracker.NO_LAUNCH_TAG), _mk(conn, "취소함", tags=tracker.NO_LAUNCH_TAG))
    tracker.add_dep(conn, blocked, first)
    tracker.add_log(conn, canceled, f"{reserve.CANCEL_HEAD} 12-30")
    assert [r["iid"] for r in todos_model.mine_issues(conn)["rows"]] == [mine]


def test_own_issues_picks_memo_issues_nobody_holds(conn):
    """이슈 #20787 — 메모에서 담은 이슈는 담당이 비고 열려 있을 때만 선다. 맡겼거나 예약·선행·결정이 걸리면 내 손을 떠났다."""
    memo = _mk(conn, "메모에서 담음", tags="메모,repo:edge")
    given, plain = _mk(conn, "맡긴 것", tags="메모", owner="claude"), _mk(conn, "보통 이슈", tags="메모장")
    first = _mk(conn, "선행")
    blocked, asked = _mk(conn, "선행 남음", tags="메모"), _mk(conn, "묻는 중", tags="메모")
    tracker.add_dep(conn, blocked, first)
    tracker.add_decision(conn, asked, title="고를 것", body="고를 것")
    shut = _mk(conn, "끝난 것", tags="메모")
    tracker.update(conn, shut, state="done")
    rows = todos_model.own_issues(conn)
    assert {r["iid"] for r in rows} == {memo} and {r["say"] for r in rows} == {"메모에서 고른 일"}
    assert not {given, plain, first} & {r["iid"] for r in rows}


def test_own_issues_take_a_meeting_issue_only_when_it_is_mine(conn):
    """이슈 #20788(결정 20788.1) — 회의록에서 「이슈로」 고른 것은 이슈 목록에만 선다. 「내 할 일로」는 담당이 「직접」이라 그대로 선다."""
    _mk(conn, "회의에서 이슈로", tags="회의,repo:edge")
    mine = _mk(conn, "회의에서 내 할 일로", tags="회의", owner="me")
    assert [(r["iid"], r["say"]) for r in todos_model.own_issues(conn)] == [(mine, "")]


def test_own_issues_leave_out_a_colleagues(conn):
    """팀 담당이 동료인 이슈는 `owner` 가 「직접」이어도 내 것이 아니다 — 서면 내 「완료」가 동료의 이슈를 닫는다. 내 차례 이슈에도 안 선다."""
    tracker.setting_set(conn, "team.login", "Me")
    mine_, theirs = _mk(conn, "내 것", owner="me"), _mk(conn, "동료 것", owner="me")
    picked, taken = _mk(conn, "담은 것", tags="메모"), _mk(conn, "동료가 맡은 것", tags="메모")
    for iid, who in ((mine_, "me"), (theirs, "you"), (taken, "you")):
        conn.execute("UPDATE issue SET assignee=? WHERE id=?", (who, iid))
    conn.commit()
    assert {r["iid"] for r in todos_model.own_issues(conn)} == {mine_, picked}
    assert todos_model.mine_issues(conn)["rows"] == []


NOW = datetime.datetime(2026, 12, 29, 12, 0)


def _why(rule=(14, 0), state="doing", done_at=None, created="2026-12-28T12:00:00"):
    return todos_model.fold_why({"issue_state": state, "issue_done_at": done_at, "created": created}, rule, NOW)


def test_fold_why_rules():
    assert _why() is None
    assert _why(created="2026-12-15T12:00:00") == "old" and _why(created="2026-12-15T12:01:00") is None      # 꼭 14일
    assert _why((None, 0), created="2025-01-01T00:00:00") is None                                            # 0 = 날수로는 안 접는다
    assert _why(state="done", done_at="2026-12-29T11:59:00") == "closed"
    assert _why((14, 1), state="done", done_at="2026-12-29T11:59:00") is None
    assert _why((14, 1), state="done", done_at="2026-12-28T11:59:00") == "closed"
    assert _why((14, None), state="done", done_at="2026-12-01T00:00:00") is None
    assert _why(state=None) == "closed"                                                                      # 지워진 이슈
    assert _why(created="시각 아님") is None                                                                    # 모르는 것은 숨기지 않는다


def test_fold_rule_reads_settings(conn):
    assert todos_model.fold_rule(conn) == (14, 0)
    defaults.put(conn, "todos.fold_days", "0")
    defaults.put(conn, "todos.fold_closed", "off")
    assert todos_model.fold_rule(conn) == (None, None)
    defaults.put(conn, "todos.fold_days", "30")
    defaults.put(conn, "todos.fold_closed", "3")
    assert todos_model.fold_rule(conn) == (30, 3)


def test_menu_and_digest_count_front_only(conn):
    """메뉴 숫자는 두 묶음 머리 수의 합이고 낮 묶음 줄은 접은 것을 세지 않는다."""
    import menucount
    import tick
    live, shut, _own = _mk(conn, "도는"), _mk(conn, "닫힌"), _mk(conn, "직접", owner="me")
    tracker.add_todos(conn, live, 1, [("", "하나")])
    tracker.add_todos(conn, shut, 2, [("", "둘"), ("", "셋")])
    at = datetime.datetime.now().isoformat(timespec="seconds")
    assert menucount.todo_count(conn).n == 4 and tick._todo_digest_line(conn, at)[0] == 3
    tracker.update(conn, shut, state="done")
    got = menucount.todo_count(conn)
    assert got.n == 2 == sum(got.by.values()) and tick._todo_digest_line(conn, at) == (1, "리포트 할 일 1건")
    assert tracker.open_todo_count(conn) == 3                          # 지우지 않는다
