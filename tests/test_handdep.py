"""이슈 #20539 — 인계로 닫힌 이슈를 기다리던 이슈의 선행을 받은 이슈로 옮긴다(`handdep`)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import handdep
import issues
import notify
import tracker


@pytest.fixture
def got(monkeypatch):
    """발사는 흉내만 — 부른 이슈 번호를 모은다."""
    out = []
    monkeypatch.setattr(issues, "_auto_launch", lambda c, iid, last, **kw: out.append(iid) or "launched · ab12cd34 (재개)")
    monkeypatch.setattr(notify, "emit", lambda *a, **kw: None)
    return out


def _mk(conn, title, tags="", **kw):
    return tracker.create(conn, title, size="S", tags=tags, **kw)


def _wait(conn, on, tags="wait:merge"):
    w = _mk(conn, "뒤 판", tags=tags)
    assert tracker.add_dep(conn, w, on) is None
    return w


def _deps(conn, w):
    return [r["id"] for r in tracker.deps_of(conn, w)]


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _moves(conn, iid):
    return [t for t in _logs(conn, iid) if t.startswith(handdep.LOG_HEAD)]


def _merge(conn, iid, state, at=None):
    at = at or tracker._now()
    conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated,head_sha,pan)"
                 " VALUES(?,?,?,?,?,?,'',?,?,'',0)", (iid, "watchdog", f"i{iid}-x", "main", "초록", state, at, at))
    conn.commit()


def _close(iid, end="인계", to="", note="넘긴다"):
    code, out = issues.handle_close_api(iid, note, no_report="시험", end=end, to=to)
    assert code == 200, out
    return out


def _followup(conn, iid):
    code, out = issues.handle_handoff_api(iid, "후속", "본문", launch="0")
    assert code == 200, out
    return max(r["id"] for r in conn.execute("SELECT id FROM issue WHERE parent_id=?", (iid,)))


def test_real_case_followup_then_close_then_landing(conn, got):
    """#2547 → #2549 → 머지 → #2548 그대로: 인계 순간엔 안 뜨고, 받은 이슈가 착지하면 뜬다."""
    x = _mk(conn, "앞 판")
    w = _wait(conn, x)
    y = _followup(conn, x)
    out = _close(x)
    assert _deps(conn, w) == [y]
    assert got == []
    assert "wait:merge" in tracker.get(conn, w)["tags"]
    assert f"dep-moved: #{w} 의 선행 #{x} → #{y}" in out
    assert len(_moves(conn, w)) == 1 and f"#{x} → #{y}" in _moves(conn, w)[0]
    assert not any("선행 해제 발사 안 함" in t for t in _logs(conn, w))
    _merge(conn, y, "merged")
    batch.resume_on_merge(y, "abc1234", branch=f"i{y}-x", conn=conn)
    assert got == [w]


def test_close_with_to_existing_issue(conn, got):
    x, y = _mk(conn, "앞 판"), _mk(conn, "이미 있는 판")
    w = _wait(conn, x)
    _close(x, to=str(y))
    assert _deps(conn, w) == [y] and got == []


def test_late_to_moves(conn, got):
    """받은 이슈를 모른 채 닫았다가 나중에 `--to` 로 기록한 길 — 그때 옮긴다."""
    x, y = _mk(conn, "앞 판"), _mk(conn, "받은 판")
    w = _wait(conn, x)
    _close(x)
    assert _deps(conn, w) == [x]
    assert any("[선행 해제 발사 안 함]" in t for t in _logs(conn, w))
    code, _ = issues.handle_close_api(x, "", end="인계", to=str(y))
    assert code == 200
    assert _deps(conn, w) == [y] and got == []


def test_chain_of_handoffs_follows_last(conn, got):
    """차례로 넘기든, 이미 또 넘어간 이슈로 넘기든 마지막 받은 이슈다."""
    x, y, z = _mk(conn, "앞"), _mk(conn, "둘째"), _mk(conn, "셋째")
    w = _wait(conn, x)
    _close(x, to=str(y))
    _close(y, to=str(z))
    assert _deps(conn, w) == [z] and len(_moves(conn, w)) == 2
    x2 = _mk(conn, "또 앞")
    w2 = _wait(conn, x2)
    _close(x2, to=str(y))
    assert _deps(conn, w2) == [z]


@pytest.mark.parametrize("state", ["waiting", "approved", "running", "merged"])
def test_code_already_on_its_way_stays(conn, got, state):
    """기다리는 동안 앞 이슈가 머지를 냈으면 그 착지가 깨운다 — 잔여까지 기다리게 늦추지 않는다."""
    x, y = _mk(conn, "앞 판"), _mk(conn, "잔여")
    w = _wait(conn, x)
    _merge(conn, x, state)
    _close(x, to=str(y))
    assert _deps(conn, w) == [x] and _moves(conn, w) == []
    with_tag = "wait:merge" in tracker.get(conn, w)["tags"]
    assert with_tag and got == []


@pytest.mark.parametrize("state,at", [("failed", "2020-01-01T00:00:00"), ("canceled", None),
                                      ("merged", "2020-01-01T00:00:00")])
def test_no_code_for_waiter_moves(conn, got, state, at):
    """닫기 전에 실패·취소한 요청과, 기다리기 전에 이미 끝난 착지는 이 대기자를 깨우지 않는다 — 옮긴다."""
    x, y = _mk(conn, "앞 판"), _mk(conn, "잔여")
    w = _wait(conn, x)
    _merge(conn, x, state, at)
    _close(x, to=str(y))
    assert _deps(conn, w) == [y]


@pytest.mark.parametrize("end,to", [("인계", "사람"), ("인계", ""), ("절단", "")])
def test_no_receiver_is_unchanged(conn, got, end, to):
    x = _mk(conn, "앞 판")
    w = _wait(conn, x)
    _close(x, end=end, to=to)
    assert _deps(conn, w) == [x] and got == [] and _moves(conn, w) == []
    assert any(f"#{x} 이 「{end}」로 닫혔다" in t for t in _logs(conn, w))


def test_cut_with_followup_is_unchanged(conn, got):
    """후속이 있어도 절단은 절단이다."""
    x = _mk(conn, "앞 판")
    w = _wait(conn, x)
    _followup(conn, x)
    _close(x, end="절단")
    assert _deps(conn, w) == [x]


def test_outside_followup_is_not_receiver(conn, got):
    """판 밖 후속(`--outside`)은 그 일의 잔여가 아니다."""
    x = _mk(conn, "앞 판")
    w = _wait(conn, x)
    code, out = issues.handle_handoff_api(x, "별건", "본문", launch="0", outside="다른 일")
    assert code == 200, out
    _close(x)
    assert _deps(conn, w) == [x]


def test_no_cycle_and_receiver_itself(conn, got):
    """받은 이슈가 대기자를 기다리거나 대기자 자신이면 옮기지 않는다."""
    x, y = _mk(conn, "앞 판"), _mk(conn, "받은 판")
    w = _wait(conn, x)
    assert tracker.add_dep(conn, y, w) is None
    _close(x, to=str(y))
    assert _deps(conn, w) == [x] and _deps(conn, y) == [w]
    x2 = _mk(conn, "앞 판 둘")
    w2 = _wait(conn, x2)
    _close(x2, to=str(w2))
    assert _deps(conn, w2) == [x2]


def test_other_deps_and_untagged_and_done(conn, got):
    """다른 선행은 그대로 두고, 표식 없는 이슈도 옮기고, 제안 선행과 닫힌 이슈는 안 건드린다."""
    x, y, o = _mk(conn, "앞 판"), _mk(conn, "받은 판"), _mk(conn, "다른 선행")
    w, plain, prop, gone = _wait(conn, x), _wait(conn, x, tags=""), _wait(conn, x), _wait(conn, x)
    assert tracker.add_dep(conn, w, o) is None
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=?", (prop,))
    conn.commit()
    assert tracker.update(conn, gone, state="done")
    _close(x, to=str(y))
    assert _deps(conn, w) == sorted([y, o]) and _deps(conn, plain) == [y]
    assert _deps(conn, prop) == [x] and _deps(conn, gone) == [x]


def test_existing_proposed_row_becomes_confirmed(conn, got):
    x, y = _mk(conn, "앞 판"), _mk(conn, "받은 판")
    w = _wait(conn, x)
    assert tracker.add_dep(conn, w, y) is None
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?", (w, y))
    conn.commit()
    _close(x, to=str(y))
    assert [tuple(r) for r in conn.execute("SELECT dep_id, proposed FROM issue_dep WHERE issue_id=?", (w,))] == [(y, 0)]


def test_receiver_already_landed_says_so_and_settles(conn, got):
    """받은 이슈가 이미 끝났으면 옮기되 저절로 안 뜬다고 말하고, 그 이슈가 또 인계로 닫혔어도 다음 tick 이 더 옮기지 않는다."""
    x, y, z = _mk(conn, "앞 판"), _mk(conn, "받은 판"), _mk(conn, "잔여")
    w = _wait(conn, x)
    conn.execute("UPDATE issue_dep SET created='2026-01-01T00:00:00' WHERE issue_id=?", (w,))
    _merge(conn, y, "merged", "2026-01-02T00:00:00")
    _close(y, to=str(z))
    out = _close(x, to=str(y))
    assert _deps(conn, w) == [y] and "저절로 뜨지 않는다" in out and "이미 들어왔다" in _moves(conn, w)[0]
    assert handdep.sweep(conn) == [] and got == []


def test_sweep_picks_up_screen_close_once(conn, got):
    """화면에서 인계로 닫은 이슈는 tick 이 옮긴다 — 두 번째 tick 은 할 일이 없다."""
    x = _mk(conn, "앞 판")
    w = _wait(conn, x)
    y = _followup(conn, x)
    assert tracker.update(conn, x, state="done", end_kind="인계")
    assert batch.hand_deps() == [(x, w, y, handdep.OPEN)]
    assert _deps(conn, w) == [y]
    assert batch.hand_deps() == []
    assert len(_moves(conn, w)) == 1


def test_followup_form_close_moves_instead_of_launching(conn, got):
    """후속 등록 폼의 「원 이슈 완료」도 인계다 — 예전에는 종료 유형이 비어 후속의 코드 없이 떴다."""
    x = _mk(conn, "앞 판")
    w = _wait(conn, x)
    code, _, loc = issues.handle_followup(x, {"title": ["후속"], "size": ["S"], "close_parent": ["1"]})
    assert code == 200 and loc.startswith("/issues/")
    assert _deps(conn, w) == [int(loc.rsplit("/", 1)[1])] and got == []


def test_move_failure_does_not_break_close(conn, got, monkeypatch, capsys):
    x, y = _mk(conn, "앞 판"), _mk(conn, "받은 판")
    _wait(conn, x)

    def boom(*a, **kw):
        raise RuntimeError("터짐")
    monkeypatch.setattr(handdep, "move", boom)
    _close(x, to=str(y))
    assert tracker.get(conn, x)["state"] == "done"
    assert "선행 옮기기 실패" in capsys.readouterr().err


# ── 머지 전 리뷰 반영 ────────────────────────────────────────────────

def test_failed_after_close_stays_until_taken_over(conn, got):
    """닫은 뒤 실패한 요청은 앞 이슈 이름으로 다시 올린다 — 안 옮긴다. 받은 이슈가 같은 브랜치를 이어 올리면 그때 옮긴다."""
    x, y = _mk(conn, "앞 판"), _mk(conn, "잔여")
    w = _wait(conn, x)
    _merge(conn, x, "running")
    _close(x, to=str(y))
    conn.execute("UPDATE merge_request SET state='failed', updated='2099-01-01T00:00:00' WHERE issue_id=?", (x,))
    conn.commit()
    assert batch.hand_deps() == [] and _deps(conn, w) == [x]
    _merge(conn, y, "waiting")
    conn.execute("UPDATE merge_request SET branch=? WHERE issue_id=?", (f"i{x}-x", y))
    conn.commit()
    assert batch.hand_deps() == [(x, w, y, handdep.OPEN)]


def test_canceled_after_close_moves_at_next_tick(conn, got):
    x, y = _mk(conn, "앞 판"), _mk(conn, "잔여")
    w = _wait(conn, x)
    _merge(conn, x, "waiting")
    _close(x, to=str(y))
    assert _deps(conn, w) == [x]
    conn.execute("UPDATE merge_request SET state='canceled' WHERE issue_id=?", (x,))
    conn.commit()
    assert batch.hand_deps() == [(x, w, y, handdep.OPEN)]


def test_to_beats_old_open_followup(conn, got):
    """`--to` 가 있으면 열려 있는 옛 후속은 선행이 되지 않는다 — 받은 이슈의 착지에 뜬다."""
    x, y = _mk(conn, "앞 판"), _mk(conn, "받은 판")
    w = _wait(conn, x)
    _followup(conn, x)
    _close(x, to=str(y))
    assert _deps(conn, w) == [y]
    _merge(conn, y, "merged")
    batch.resume_on_merge(y, "abc1234", branch=f"i{y}-x", conn=conn)
    assert got == [w]


def test_blank_end_kind_is_still_done(conn, got):
    """종료 유형 없이 닫으면 옛 후속이 있어도 완료다 — 예전처럼 그 닫힘이 띄운다."""
    x = _mk(conn, "앞 판")
    w = _wait(conn, x)
    a = _followup(conn, x)
    assert tracker.update(conn, a, state="done")
    issues.handle_state(x, {"state": ["done"]})
    assert got == [w] and _deps(conn, w) == [x]


def test_open_receiver_that_already_landed_makes_no_promise(conn, got):
    x, y = _mk(conn, "앞 판"), _mk(conn, "받은 판")
    w = _wait(conn, x)
    _close(x)
    _merge(conn, y, "merged")
    code, out = issues.handle_close_api(x, "", end="인계", to=str(y))
    assert code == 200 and "저절로 뜨지 않는다" in out
    assert "이미 들어왔다" in _moves(conn, w)[0] and "띄운다(태그" in _moves(conn, w)[0]


def test_wait_flag_dep_and_started_issue_stay(conn, got):
    """`merge-request --wait` 가 건 선행과 이미 시작한 이슈는 안 건드린다."""
    import json
    x, y = _mk(conn, "앞 판"), _mk(conn, "받은 판")
    w, run = _wait(conn, x), _wait(conn, x, tags="")
    made = conn.execute("SELECT created FROM issue_dep WHERE issue_id=?", (w,)).fetchone()[0]
    conn.execute("INSERT INTO session_event(issue_id, kind, detail, at) VALUES(?,?,?,?)",
                 (w, issues.CONFLICT_DEP_EV, json.dumps({"dep": x, "rid": 1, "created": made}), made))
    conn.commit()
    assert tracker.update(conn, run, state="doing")
    _close(x, to=str(y))
    assert _deps(conn, w) == [x] and _deps(conn, run) == [x]


def test_team_waiter_only_moves_to_team_issue(conn, got, monkeypatch):
    x, y = _mk(conn, "앞 판"), _mk(conn, "개인 판")
    w = _wait(conn, x)
    monkeypatch.setattr(handdep.teamrange, "is_team_id", lambda c, t, n: n == w)
    _close(x, to=str(y))
    assert _deps(conn, w) == [x]


def test_sweep_skips_others_queue_and_folds_failure(conn, got, monkeypatch, capsys):
    """남의 담당 앞 이슈는 건드리지 않고, 하나가 깨져도 나머지는 옮긴다."""
    a, b, c_, y = (_mk(conn, t) for t in ("남의 것", "깨지는 것", "되는 것", "받은 판"))
    ws = [_wait(conn, i) for i in (a, b, c_)]
    for i in (a, b, c_):
        tracker.add_log(conn, i, f"[인계] 넘긴다 (받은 이슈 #{y})")
        assert tracker.update(conn, i, state="done", end_kind="인계")
    monkeypatch.setattr(tracker, "mine_clause", lambda cc, col: f"{col}<>{a}")
    real = handdep.receiver
    monkeypatch.setattr(handdep, "receiver", lambda cc, i, s: 1 // 0 if i == b else real(cc, i, s))
    assert batch.hand_deps() == [(c_, ws[2], y, handdep.OPEN)]
    assert _deps(conn, ws[0]) == [a] and _deps(conn, ws[1]) == [b]
    assert f"#{b} 의 선행 옮기기 실패" in capsys.readouterr().err


def test_event_names_match_writers():
    assert handdep.WAIT_DEP_EV == issues.CONFLICT_DEP_EV
    assert handdep._MOVED.match(f"{issues.HANDOFF_MOVED_PREFIX}12 로 넘김").group(1) == "12"


def test_team_dep_refresh_keeps_created(conn):
    import teamapply
    w, x, y = _mk(conn, "팀 대기"), _mk(conn, "팀 선행"), _mk(conn, "새 선행")
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, created) VALUES(?,?,'2026-01-01T00:00:00')", (w, x))
    teamapply.apply_issue_deps(conn, w, [x, y], {"issue": (1, 20000)})
    got = dict(tuple(r) for r in conn.execute("SELECT dep_id, created FROM issue_dep WHERE issue_id=?", (w,)))
    assert got[x] == "2026-01-01T00:00:00" and got[y] > got[x]


def test_fragment_handed_to_its_coordinator_leaves_sibling_deps(conn, got):
    """조각을 제 조정 이슈로 넘기면 형제의 선행은 그대로다 — 조정 이슈는 형제가 닫혀야 닫힌다(이슈 #20842). 조각이 아닌 이슈를 조정
    이슈로 넘긴 것은 종전대로 옮긴다."""
    c = _mk(conn, "큰 일", tags="조정")
    a, b = _mk(conn, "조각 가", parent_id=c), _mk(conn, "조각 나", parent_id=c)
    assert tracker.add_dep(conn, b, a) is None
    _close(a, to=str(c))
    assert _deps(conn, b) == [a] and handdep.sweep(conn) == [] and _moves(conn, b) == []
    x = _mk(conn, "밖의 이슈")
    w = _wait(conn, x, tags="")
    _close(x, to=str(c))
    assert _deps(conn, w) == [c]
