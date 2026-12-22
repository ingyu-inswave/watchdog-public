"""#703 판정 칸이 지키던 규칙 — 상태별 목록을 걷은 뒤(이슈 #20619) 남은 자리에서 잰다.

판정 칸의 「안 함」은 이슈 상세의 「안 하고 닫기」, 선행 제안 확정은 선행 카드의 「확정」이다. 옛 탭의 판정 폼은 410 이다.
"""
import pytest

import console
import issues
import oldissues
import tracker


def _mk(conn, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, kw.pop("title", "이슈"),
                              size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def test_open_blockers_map_excludes_proposed(conn):
    """proposed=1 인 선행은 '미완 선행'에 안 잡힌다 — 잡히면 승인 전 제안이
    분류 칩을 ⛔ 로 세워, 자동 발사가 사람 승인 전에 멎는다."""
    dep = _mk(conn, title="선행")
    iid = _mk(conn, owner="claude", title="후행")
    tracker.add_dep(conn, iid, dep)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?",
                 (iid, dep))
    conn.commit()
    assert tracker.open_blockers_map(conn, [iid]) == {}


def test_parse_issue_path_accepts_verdict_action():
    """켜 둔 옛 탭의 판정 폼이 410 까지 닿으려면 경로가 읽혀야 한다."""
    assert console.parse_issue_path("/issues/7/verdict") == (7, "verdict")
    assert console.parse_issue_path("/issues/7/verdict/x") == (None, "")


def test_old_verdict_form_gets_410_and_writes_nothing(conn):
    """걷은 판정 폼(이슈 #20619) — 어느 핸들러에도 안 간다. catch-all(handle_update)로 새면 제목·본문이 비워진다."""
    from helpers import issue_action_dispatch
    assert issue_action_dispatch("verdict") == []
    iid = _mk(conn, title="그대로")
    before = dict(tracker.get(conn, iid))
    code, body, _loc = console.issue_form_action(iid, "verdict", {"verdict": ["drop"]})
    assert code == 410 and oldissues.WRITE_GONE in body
    assert dict(tracker.get(conn, iid)) == before


def test_confirming_one_proposed_dep_leaves_the_others_proposed(conn):
    """AI 제안을 사람이 본 줄만 확정한다 — 한 번의 「확정」이 옆 제안(화면을 그린 뒤 새로 생긴 것 포함)까지 굳히지 않는다."""
    seen = _mk(conn, title="본 제안")
    iid = _mk(conn, title="후행")
    tracker.add_dep(conn, iid, seen)
    new = _mk(conn, title="뒤에 생긴 제안")
    tracker.add_dep(conn, iid, new)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=?", (iid,))
    conn.commit()
    assert issues.handle_dep(iid, {"op": ["confirm"], "dep_id": [str(seen)]})[0] == 200
    rows = {r["dep_id"]: r["proposed"] for r in conn.execute(
        "SELECT dep_id, proposed FROM issue_dep WHERE issue_id=?", (iid,))}
    assert rows == {seen: 0, new: 1}


@pytest.mark.parametrize("state,accepted", [("open", True), ("doing", False), ("done", False)])
def test_drop_close_form_from_an_open_screen_state_matrix(conn, state, accepted):
    """「안 하고 닫기」 폼은 열림 화면에서 그려진다. 그 탭을 켜 둔 사이 세션이 발사됐거나(진행) 닫혔으면(완료)
    그 폼은 아무것도 안 바꾼다 — 상태·담당·태그·끝난 방식, 그리고 함께 거둘 뻔한 미응답 결정까지(#759)."""
    iid = _mk(conn, title="판정 대상", tags="keep-me")
    tracker.add_decision(conn, iid, title="열린 결정", body="b")
    if state == "doing":
        tracker.update(conn, iid, state="doing")
    elif state == "done":
        tracker.update(conn, iid, state="done", end_kind="완료")
    before = dict(tracker.get(conn, iid))
    code = issues.handle_state(iid, {"state": ["done"], "end": ["절단"], "was": ["open"], "withdraw": ["1"]})[0]
    after = dict(tracker.get(conn, iid))
    if not accepted:
        assert code == 409
        for k in ("state", "owner", "tags", "end_kind"):
            assert after[k] == before[k], k
        assert len(tracker.unanswered_decisions(conn, iid)) == 1
        return
    assert (after["state"], after["end_kind"]) == ("done", "절단")
    assert tracker.unanswered_decisions(conn, iid) == []
