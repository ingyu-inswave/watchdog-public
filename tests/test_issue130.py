"""이슈 #130 판 1/5 — 관제소 개선 2건(머지큐 입구·발사 시 진행).

**축 1(배치 시각 편집)은 이 파일에서 지워졌다(이슈 #146 Task 2)** — 잡
단위 `dow_override`/`at_override`(`eff_dow`/`eff_at`/`edited`/
`handle_schedule`)가 스케줄이 제 행을 갖는 v2 스키마로 바뀌면서 개념 자체가
없어졌다. 이 축이 지키던 "저장은 세션을 띄우지 않는다"·"수동 실행이 차례가
아니면 슬롯을 안 쓴다"는 성질은 새 모양으로 Task 3(발사)·Task 5(핸들러)가
새로 짠다 — git 이력(이 커밋 이전)이 옛 형태를 보관한다.

남은 두 축 모두 **반대 방향까지** 잰다. 막아야 할 것만 재면 전부 막는 변이가
초록이고, 바꿔야 할 것만 재면 아무 조건 없이 바꾸는 변이가 초록이다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import console
import dispatch
import issues
import merge_queue
import plan
import preflight
import sessguard
import tracker
import ui
from helpers import LiveConsole, capture_notes, write_session


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _form(**kw):
    return {k: ([v] if not isinstance(v, list) else v) for k, v in kw.items()}


# ── 축 2: 머지큐 진입 경로(항목 2) ──────────────────────────────────────

def test_merge_queue_is_in_the_issues_subnav():
    paths = [p for p, _l, _ic in ui.SUBNAV["/issues"]]
    assert "/merge" in paths
    assert ui.GROUP["/merge"] == "/issues"       # 하단 탭은 '작업'이 켜진다


def test_merge_page_lights_its_own_chip():
    """서브탭 항목만 늘리고 `active` 를 안 고치면, 머지큐를 보고 있는데
    '이슈' 칩이 켜져 어디 있는지가 화면과 어긋난다."""
    html = merge_queue.render_page("tok")
    assert '<a class="chip on" href="/merge" aria-current="page">머지 큐</a>' in html
    assert '<a class="chip on" href="/issues" aria-current="page">이슈</a>' not in html


def test_merge_page_is_reachable_through_the_route(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, html = c.get("/merge")
    assert code == 200 and 'href="/merge"' in html


# ── 축 3: 발사 시 '진행' 전이(항목 3) ───────────────────────────────────

def _ok_launch(monkeypatch, out="backgrounded · def45678"):
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: ("nm", 0, out))


def test_manual_launch_moves_the_issue_to_doing(conn, monkeypatch):
    _ok_launch(monkeypatch)
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    assert tracker.get(conn, iid)["state"] == "open"
    code, _page, loc = issues.handle_session_launch(
        iid, _form(token="T", pf_force="1"))
    row = tracker.get(conn, iid)
    assert loc == f"/issues/{iid}"
    assert row["state"] == "doing"
    assert row["started_at"]                    # 착수 실측 박제(이슈 #49)


def test_failed_launch_leaves_the_state_alone(conn, monkeypatch):
    """반대 방향 — 세션이 안 떴는데 '진행'으로 옮기면 목록이 거짓말한다."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: ("nm", 1, "boom"))
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    code, page, loc = issues.handle_session_launch(
        iid, _form(token="T", pf_force="1"))
    assert loc == "" and "발사 실패" in page
    assert tracker.get(conn, iid)["state"] == "open"


def test_launch_without_a_session_id_leaves_the_state_alone(conn, monkeypatch):
    """id 를 못 읽은 발사도 상태를 안 옮긴다 — 그 갈래는 '조작할 수단이 없다'
    라 사람이 확인해야 하고, 진행으로 옮기면 확인 요구가 묻힌다."""
    _ok_launch(monkeypatch, out="(출력 없음)")
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    code, page, loc = issues.handle_session_launch(
        iid, _form(token="T", pf_force="1"))
    assert loc == "" and "세션 id" in page
    assert tracker.get(conn, iid)["state"] == "open"


def test_relaunch_of_a_doing_issue_writes_nothing(conn, monkeypatch):
    """이미 doing 이면 아무것도 안 쓴다.

    착수 시각은 `update` 의 COALESCE 가 이미 지키지만 `updated`(마지막 손댄
    시각)는 안 지킨다 — 발사마다 그 칸을 새로 찍으면 `plan.stale_rows` 의 정체
    진단이 그 이슈를 영영 못 잡는다. 자동 재개가 같은 이슈를 반복해 띄우는
    상황이 정확히 그 정체인데, 그때 진단이 눈을 감는 셈이다."""
    _ok_launch(monkeypatch)
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    issues.handle_session_launch(iid, _form(token="T", pf_force="1"))
    assert tracker.get(conn, iid)["started_at"]   # 첫 발사는 실제로 박았다
    conn.execute("UPDATE issue SET updated='2026-01-01T00:00:00' WHERE id=?",
                 (iid,))
    conn.commit()
    issues.handle_session_launch(iid, _form(token="T", pf_force="1"))
    row = tracker.get(conn, iid)
    assert row["updated"] == "2026-01-01T00:00:00"
    assert plan.stale_rows([row], today="2026-08-21")   # 정체 진단이 여전히 본다


def test_launching_a_done_issue_reopens_it(conn, monkeypatch):
    """완료로 닫힌 이슈에 다시 세션이 뜨면 그건 재열림이다 — 완료로 남겨 두면
    '도는 세션이 있는 완료 이슈'가 된다."""
    _ok_launch(monkeypatch)
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    tracker.update(conn, iid, state="done")
    issues.handle_session_launch(iid, _form(token="T", pf_force="1"))
    assert tracker.get(conn, iid)["state"] == "doing"
    kinds = [e["kind"] for e in tracker.events(conn)
             if e["issue_id"] == iid]
    assert "reopen" in kinds


def test_auto_launch_also_moves_to_doing(conn, monkeypatch):
    """자동 갈래(이어발사·push 재개)도 같은 자리다 — 여기만 빠지면 밤새 도는
    사슬이 전부 '대기' 구획에 쌓인다."""
    _ok_launch(monkeypatch)
    capture_notes(monkeypatch)
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    assert issues._auto_launch(conn, iid, {}).startswith("launched")
    assert tracker.get(conn, iid)["state"] == "doing"


def test_blocked_auto_launch_does_not_move_to_doing(conn, monkeypatch):
    """반대 방향 — 재발사 차단으로 접힌 갈래는 세션이 없다.

    산 세션은 레지스트리에 둔다(이슈 #841 — 가드의 정본은 `claude agents` 가 아니다)."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    capture_notes(monkeypatch)
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: pytest.fail("발사하면 안 된다"))
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    sid = "abc12345-1111-4222-8333-944455556666"
    tracker.add_session(conn, iid, "sess-1", sid, "abc12345")
    write_session(sessguard.root(), sid, pid=11, status="busy")
    monkeypatch.setattr(sessguard, "proc_start", {11: "100"}.get)
    assert issues._auto_launch(conn, iid, {}).startswith("launch-blocked")
    assert tracker.get(conn, iid)["state"] == "open"


def test_state_is_marked_even_if_recording_the_session_fails(conn,
                                                             monkeypatch):
    """기록(add_session)이 실패해도 세션은 이미 떠 있다 — 상태만이라도 사실을
    말해야 한다(전이가 기록 뒤로 가면 이 갈래가 통째로 빠진다)."""
    import sqlite3
    _ok_launch(monkeypatch)
    iid = tracker.create(conn, "이슈", body="본문", size="M")

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_session", boom)
    code, page, loc = issues.handle_session_launch(
        iid, _form(token="T", pf_force="1"))
    assert "기록하지 못했다" in page
    assert tracker.get(conn, iid)["state"] == "doing"


def test_milestone_session_does_not_move_to_doing(conn, monkeypatch):
    """이정표(판 짜기) once 세션은 처리 **전** 준비다 — 진행으로 옮기면 아직
    아무도 착수 안 한 이슈가 진행 구획에 선다."""
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: ("nm", 0, "backgrounded · def45678"))
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    issues._launch_milestone(conn, tracker.get(conn, iid))
    assert tracker.get(conn, iid)["state"] == "open"


# ── 독립 리뷰 반영분 ─────────────────────────────────────────────────────
#
# 리뷰가 짚은 두 결함은 각각 "변경 후 상태에서 반대 방향은 어떻게 떨어지나"를
# 함께 잰다 — 한쪽만 재면 수리가 정반대 회귀를 만든다.
#
# 배치 시각 편집(I1, "저장은 세션을 띄우지 않는다" 등 4건)은 축 1과 함께
# 이 파일에서 지워졌다 — 대상이던 `handle_schedule` 자체가 없어졌다(이슈
# #146 Task 2). 그 성질은 Task 5 의 `handle_schedules` 가 새로 지킨다.

def test_auto_launch_does_not_erase_a_hold(conn, monkeypatch):
    """**자동 갈래는 사람이 세운 hold 를 안 덮는다**(독립 리뷰 I2, 재현됨).

    `_auto_launch` 를 부르는 자리는 대개 발사 전에 `hold` 를 거르지만(자리 목록과
    자리별 게이트는 `tracker.launch_queue` 주석 — 코드 코멘트 발사는 거르지 않는다)
    `_auto_launch` 는 진입점이 여럿인 공용 함수라 **이 한 겹이 마지막 그물**
    이다 — 새 진입점이 가드를 잊어도 표식만은 지킨다. 표식까지 지워지면 "왜
    보류였는지"가 화면에서 증발하고, 그건 손으로 되살릴 수 있는 종류가
    아니다(무엇이 hold 였는지 기억해 내야 한다)."""
    _ok_launch(monkeypatch)
    capture_notes(monkeypatch)
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    tracker.update(conn, iid, state="hold")
    assert issues._auto_launch(conn, iid, {}).startswith("launched")
    assert tracker.get(conn, iid)["state"] == "hold"


def test_manual_launch_of_a_hold_issue_does_move_to_doing(conn, monkeypatch):
    """반대 방향 — 보류를 보면서 사람이 직접 누른 발사는 곧 재개 의사다.
    hold 를 무조건 건너뛰면 이쪽이 회귀가 된다."""
    _ok_launch(monkeypatch)
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    tracker.update(conn, iid, state="hold")
    issues.handle_session_launch(iid, _form(token="T", pf_force="1"))
    assert tracker.get(conn, iid)["state"] == "doing"


def test_reinterpret_session_does_not_move_to_doing(conn, monkeypatch):
    """재해석 once 세션도 처리 전 준비다(이정표와 같은 계약 — 리뷰 사각 ①)."""
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: ("nm", 0, "backgrounded · def45678"))
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    issues._launch_reinterpret(conn, tracker.get(conn, iid))
    assert tracker.get(conn, iid)["state"] == "open"
