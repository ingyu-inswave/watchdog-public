"""팀 레포 머지는 팀 이슈에만(이슈 #2294 판 C 3.7, 작업 13) — 개인 번호대 이슈로 온 팀 레포 머지 등록은
DB 에 아무것도 쓰기 전에 400 이다. 합류 안 한 DB·개인 레포는 어느 번호든 그대로 등록된다."""
import pytest

import merge_queue
import migrate
import team_fixture
import teamrange
import teamsync
import tracker
from helpers import capture_notes


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _mark_team_repo(conn, key="edge", team=1):
    """등록 표에 그 키의 행을 넣는다 — 머지 저장소 사전은 conftest 의 가짜 두 행이고 `team` 칸만 여기서 정한다."""
    now = tracker._now()
    conn.execute("INSERT OR REPLACE INTO repo(key, base, created, updated, team) VALUES(?, 'develop', ?, ?, ?)",
                 (key, now, now, team))
    conn.commit()


def _counts(conn):
    return (conn.execute("SELECT COUNT(*) FROM merge_request").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM notification").fetchone()[0])


def test_team_repo_personal_issue_400_no_side_effects(conn, monkeypatch):
    team_fixture.joined(conn)
    _mark_team_repo(conn)
    iid = tracker.create(conn, "개인 이슈", size="M")
    assert iid >= teamrange.personal_first("issue")
    sent = capture_notes(monkeypatch)
    before = _counts(conn)
    code, text = merge_queue.handle_request_api(iid, "esq-fix", "esq-test 초록", repo="edge")
    assert code == 400
    assert "팀 레포 edge 의 머지는 팀 이슈에만 단다" in text
    assert f"issue-promote-ask {iid}" in text and "「팀으로 올리기」 카드" in text
    assert _counts(conn) == before
    assert sent == []


def test_team_repo_team_issue_registers(conn, monkeypatch):
    team_fixture.joined(conn)
    _mark_team_repo(conn)
    iid = team_fixture.team_issue(conn, 150)
    capture_notes(monkeypatch)
    code, _ = merge_queue.handle_request_api(iid, "esq-fix", "esq-test 초록", repo="edge")
    assert code == 200
    assert conn.execute("SELECT COUNT(*) FROM merge_request WHERE issue_id=?", (iid,)).fetchone()[0] == 1


def test_team_repo_pre_cutover_issue_registers(conn, monkeypatch):
    """전환 전부터 있던 번호(2298)는 팀 번호대 안이라 통과한다."""
    team_fixture.joined(conn)
    _mark_team_repo(conn)
    team_fixture.team_issue(conn, 2298)
    capture_notes(monkeypatch)
    code, _ = merge_queue.handle_request_api(2298, "esq-fix", "esq-test 초록", repo="edge")
    assert code == 200


def test_personal_repo_any_number_registers(conn, monkeypatch):
    team_fixture.joined(conn)
    _mark_team_repo(conn, team=0)
    iid = tracker.create(conn, "개인 이슈", size="M")
    conn.execute("UPDATE issue SET id=20005 WHERE id=?", (iid,))
    conn.commit()
    capture_notes(monkeypatch)
    code, _ = merge_queue.handle_request_api(20005, "esq-fix", "esq-test 초록", repo="edge")
    assert code == 200


def test_not_joined_always_passes(conn, monkeypatch):
    _mark_team_repo(conn)
    iid = tracker.create(conn, "개인 이슈", size="M")
    assert teamsync.merge_refusal(conn, iid, "edge") == ""
    capture_notes(monkeypatch)
    code, _ = merge_queue.handle_request_api(iid, "esq-fix", "esq-test 초록", repo="edge")
    assert code == 200


def test_merge_refusal_unit(conn):
    team_fixture.joined(conn)
    _mark_team_repo(conn)
    first = teamrange.personal_first("issue")
    assert teamsync.merge_refusal(conn, first, "edge") != ""
    assert teamsync.merge_refusal(conn, first - 1, "edge") == ""
    assert teamsync.merge_refusal(conn, first, "claude") == ""     # 등록 행 없음 = 팀 레포 아님


def test_personal_first_matches_migrate():
    assert teamrange.personal_first("issue") == migrate.PERSONAL_FIRST_ID
