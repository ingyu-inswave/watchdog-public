"""결정 밀어두기(이슈 #1936) — 밀어 둔 열린 결정은 `/decisions` 맨 아래 접힌 구역으로 가고, 메뉴 배지·첫 화면
합계·재알림에서 빠지며, 사람이 되올릴 때까지 머문다. 이슈별 열린 결정 수는 그대로 센다."""
import datetime

import pytest

import batch
import decisions as dmod
import menu_counts
import tracker
from helpers import capture_notes


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _noon():
    # 절대 날짜를 박지 않는다 — 조용시간 밖 오늘 낮 시각
    return datetime.datetime.now().replace(hour=12, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def _two(conn):
    """오래된 결정(밀어 둘 것) 하나와 새 결정 하나 — 등록 시각을 갈라 최근순 정렬을 확정한다."""
    old_i = tracker.create(conn, "오래 미룬 이슈", size="M")
    new_i = tracker.create(conn, "새 결정 이슈", size="M")
    old_d = tracker.add_decision(conn, old_i, title="미룰 결정", body="b", options=["가", "나"])
    new_d = tracker.add_decision(conn, new_i, title="지금 결정", body="b", options=["다", "라"])
    conn.execute("UPDATE issue_decision SET created='2026-01-01T00:00:00' WHERE id=?", (old_d,))
    conn.commit()
    return old_i, old_d, new_i, new_d


def test_defer_moves_decision_into_collapsed_section_at_bottom(conn):
    old_i, old_d, _new_i, _new_d = _two(conn)
    code, _b, loc = dmod.handle_defer(old_d, _form(on="1"))
    assert code == 200 and loc == f"/decisions?d={old_d}"
    html = dmod.render_page("tok", {})
    sec = html.index('class="dfr"')
    assert html.index("지금 결정") < sec < html.index("미룰 결정")     # 열린 목록 아래, 접힌 구역 안
    assert "밀어 둔 결정 1건" in html
    assert '<details class="dfr">' in html                           # 딥링크가 없으면 접혀 있다
    assert f'/decisions/{old_d}/defer' in html and "되올리기" in html


def test_deep_link_to_parked_decision_opens_section(conn):
    _old_i, old_d, _new_i, _new_d = _two(conn)
    tracker.defer_decision(conn, old_d, True)
    html = dmod.render_page("tok", {"d": [str(old_d)]})
    assert '<details class="dfr" open>' in html


def test_undefer_returns_decision_to_list(conn):
    _old_i, old_d, _new_i, _new_d = _two(conn)
    dmod.handle_defer(old_d, _form(on="1"))
    code, _b, _loc = dmod.handle_defer(old_d, _form(on="0"))
    assert code == 200
    html = dmod.render_page("tok", {})
    assert 'class="dfr"' not in html and "미룰 결정" in html
    assert tracker.get_decision(conn, old_d)["deferred_at"] is None


def test_only_parked_left_says_so_and_keeps_js(conn):
    iid = tracker.create(conn, "혼자 남은 이슈", size="M")
    did = tracker.add_decision(conn, iid, title="미룰 결정", body="b", options=["가", "나"])
    tracker.defer_decision(conn, did, True)
    html = dmod.render_page("tok", {})
    assert "지금 답할 결정 없음" in html and "밀어 둔 결정 1건" in html
    assert "<script>" in html                                         # 접힌 구역의 답 폼도 decide.js 를 탄다


def test_all_view_keeps_single_list_and_no_defer_button(conn):
    _old_i, old_d, _new_i, _new_d = _two(conn)
    tracker.defer_decision(conn, old_d, True)
    html = dmod.render_page("tok", {"f": ["all"]})
    assert 'class="dfr"' not in html and "/defer" not in html and "미룰 결정" in html


def test_defer_counts_exclude_badge_and_totals_but_not_per_issue(conn):
    old_i, old_d, _new_i, _new_d = _two(conn)
    before = menu_counts.decision_count(conn, 1)
    tracker.defer_decision(conn, old_d, True)
    assert menu_counts.decision_count(conn, 1) == before - 1
    assert tracker.pending_decision_total(conn) == 1
    assert tracker.open_decision_counts(conn)[old_i] == 1              # 이슈의 열린 물음은 그대로다
    assert len(tracker.unanswered_decisions(conn, old_i)) == 1         # 닫기 게이트도 그대로 본다


def test_wake_skips_parked_decision(conn, monkeypatch):
    _old_i, old_d, _new_i, new_d = _two(conn)
    tracker.defer_decision(conn, old_d, True)
    sent = capture_notes(monkeypatch)
    assert batch.wake_quiet_decisions(now=_noon()) == 1
    assert len(sent) == 1 and f"d={new_d}" in str(sent[0])
    assert tracker.get_decision(conn, old_d)["notified_at"] is None


def test_defer_rejects_answered_and_bad_on(conn):
    iid = tracker.create(conn, "이슈", size="M")
    did = tracker.add_decision(conn, iid, title="t", body="b")
    assert dmod.handle_defer(did, _form(on="x"))[0] == 400
    assert dmod.handle_defer(999999, _form(on="1"))[0] == 404
    tracker.answer_decision(conn, did, answer="그렇게", by="user")
    assert dmod.handle_defer(did, _form(on="1"))[0] == 409


def test_defer_logs_once_and_reopen_clears(conn):
    iid = tracker.create(conn, "이슈", size="M")
    did = tracker.add_decision(conn, iid, title="t", body="b")
    dmod.handle_defer(did, _form(on="1"))
    dmod.handle_defer(did, _form(on="1"))                             # 되누름은 로그를 늘리지 않는다
    assert sum("[결정 밀어둠]" in e["text"] for e in tracker.logs(conn, iid)) == 1
    tracker.answer_decision(conn, did, answer="a", by="user")
    tracker.reopen_decision(conn, did)
    assert tracker.get_decision(conn, did)["deferred_at"] is None     # 되돌린 결정은 새 물음처럼 위로 선다


def test_parse_decision_path_accepts_defer():
    assert dmod.parse_decision_path("/decisions/12/defer") == (12, "defer")


def test_carry_keeps_parked_flag(conn):
    """리뷰 Important 1 — 이슈를 닫으며 후속으로 이월해도 밀어 둔 채다. 안 이으면 기계 경로가 되올리고 재알림한다."""
    import issues
    parent = tracker.create(conn, "닫힐 이슈", size="M")
    child = tracker.create(conn, "후속 이슈", size="M")
    did = tracker.add_decision(conn, parent, title="넘어갈 결정", body="b", options=["가", "나"])
    tracker.defer_decision(conn, did, True)
    assert issues._carry_decisions(conn, parent, child, tracker.unanswered_decisions(conn, parent)) == 1
    copy = tracker.unanswered_decisions(conn, child)[0]
    assert copy["deferred_at"] == tracker.get_decision(conn, did)["deferred_at"]
    assert tracker.pending_decision_total(conn) == 0
