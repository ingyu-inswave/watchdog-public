"""계정 여유 재개는 맡긴 PC 가 한다(이슈 #20468).

같은 계정으로 팀 서버에 붙은 둘째 콘솔(노트북 시험 관제소)이 팀 이슈의 `wait:acct` 꼬리표를 받아 자기 배치에서 다시
띄우려다 「이 실행기에 edge 저장소가 없다」로 거절하고, 그 거절 줄과 꼬리표 떼고 달기가 팀 서버로 퍼졌다(12-16 #2522).
맡긴 사건(`acct_wait`)은 `session_event` 라 팀으로 가지 않는다 — 그 사건이 이 콘솔에 없는 팀 이슈는 다른 PC 가 맡긴 것이다.
진짜 `_auto_launch` 를 태우고 `run_claude` 만 대역이다(`test_acct_brake` 와 같은 꼴)."""
import pytest

import acctroom
import batch
import dispatch
import issues
import sessguard
import team_fixture
import tracker


@pytest.fixture
def fired(monkeypatch):
    seen = []

    def _run(prompt, seq, *a, issue_id=None, **k):
        seen.append(issue_id)
        return f"lbl-{seq}", 0, f"backgrounded · {len(seen):08x} · x"
    monkeypatch.setattr(dispatch, "run_claude", _run)
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    return seen


def _room(pct):
    acctroom.publish([{"name": "a1", "weekly_pct": pct, "resets_at": None, "active": True}])


def _tags(conn, iid):
    return set((tracker.get(conn, iid)["tags"] or "").split(","))


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _joined(conn):
    team_fixture.joined(conn, login="me")
    return conn


def test_team_issue_parked_on_another_pc_is_left_alone(conn, fired):
    """꼬리표만 팀 받기로 왔다 — 띄우지도, 거절 줄을 쓰지도, 꼬리표를 떼고 달지도 않는다."""
    _joined(conn)
    iid = team_fixture.team_issue(conn, 301, assignee="me", size="M", state="doing", tags=tracker.WAIT_ACCT_TAG)
    _room(40)
    assert batch.resume_on_acct() == (0, "") and fired == []
    assert batch.acct_waiters(conn) == []
    assert tracker.WAIT_ACCT_TAG in _tags(conn, iid) and _logs(conn, iid) == []
    assert conn.execute("SELECT COUNT(*) FROM sync_outbox WHERE issue_id=?", (iid,)).fetchone()[0] == 0   # 팀으로 보낼 것도 없다


def test_team_issue_parked_here_still_resumes(conn, fired):
    """이 콘솔이 맡긴 팀 이슈(맡긴 사건이 여기 있다)는 종전대로 다시 띄운다."""
    _joined(conn)
    iid = team_fixture.team_issue(conn, 302, assignee="me", size="M", state="doing")
    _room(95)
    assert issues._auto_launch(conn, iid, {"model": "sonnet"}, why="시험", by="own").startswith("launch-held")
    _room(40)
    assert [w[0]["id"] for w in batch.acct_waiters(conn)] == [iid]
    assert batch.resume_on_acct()[0] == 1 and fired == [iid]
    assert tracker.WAIT_ACCT_TAG not in _tags(conn, iid)


def test_personal_issue_without_event_keeps_the_old_path(conn, fired):
    """팀에 안 간 개인 이슈는 사건이 없어도 종전대로다(맨 앞에 서고 길은 `event`) — 다른 PC 가 맡았을 수 없다."""
    _joined(conn)
    iid = tracker.create(conn, "개인 트랙", size="M", tags=tracker.WAIT_ACCT_TAG)
    tracker.update(conn, iid, state="doing")
    _room(40)
    assert [w[0]["id"] for w in batch.acct_waiters(conn)] == [iid]
    assert batch.resume_on_acct()[0] == 1 and fired == [iid]


def test_unjoined_console_keeps_the_old_path(conn, fired):
    """팀에 합류하지 않은 콘솔은 번호대가 없다 — 사건 없는 꼬리표도 종전대로 띄운다."""
    iid = tracker.create(conn, "트랙", size="M", tags=tracker.WAIT_ACCT_TAG)
    tracker.update(conn, iid, state="doing")
    _room(40)
    assert batch.resume_on_acct()[0] == 1 and fired == [iid]
