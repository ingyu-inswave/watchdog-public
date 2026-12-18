"""같은 팀 계정으로 붙은 PC 마다 팀 이슈 자동 발사를 가른다(이슈 #20524).

노트북 시험 관제소가 타워 몫의 팀 이슈를 승인 대기열(12-14 #2491 등 4번)과 자리 재개(12-14 #2496)에서 집었다가 「이 실행기에
edge 저장소가 없다」로 거절했고, 그 줄과 「사람이 띄울 판」 표식이 팀 이슈 기록으로 타워에 건너갔다. `mine_clause` 는 같은 계정의
두 PC 에 같은 답을 내니, PC 마다 가르는 것(`teamsync.auto_here`)을 고르는 자리 셋에 더했다:

- 이슈 저장소가 이 PC 에 안 묶였으면 조용히 건너뛴다(설정이 켜져 있어도).
- 설정 「팀 이슈 자동 발사」(`launch.team_auto`, 공장값 켬)가 꺼졌으면 팀 이슈를 아예 고르지 않는다 — 두 PC 에 다 묶인 이중 발사 막이.

어느 경우든 개인 이슈는 그대로다(양 상태)."""
import pytest

import acctroom
import batch
import dispatch
import repos
import sessguard
import team_fixture
import tracker

TEAM = 301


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


def _repo(conn, tmp_path, *, bound):
    repos.add(conn, "edge", github="git@github.com:o/edge.git", base="main")
    if bound:
        d = tmp_path / "edge"
        d.mkdir()
        repos.bind(conn, "edge", "local", str(d), trusted=True)


def _personal(conn, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, "개인", **{"size": "M", **kw})
    finally:
        tracker.clear_src()


def _team(conn, **cols):
    return team_fixture.team_issue(conn, TEAM, **{"assignee": "me", "size": "S", "tags": "repo:edge", **cols})


def _queue(conn):
    return [r["id"] for r in tracker.launch_queue(conn, limit=None)]


def _off(conn):
    tracker.setting_set(conn, "launch.team_auto", "0")


@pytest.fixture
def team(conn):
    team_fixture.joined(conn, login="me")
    return conn


@pytest.mark.parametrize("bound, off, picked", [(False, False, False), (True, False, True),
                                                (True, True, False), (False, True, False)],
                         ids=["unbound", "bound", "bound-but-off", "unbound-and-off"])
def test_launch_queue_picks_team_issue_only_here(team, tmp_path, bound, off, picked):
    """승인 대기열 — 저장소가 이 PC 에 묶이고 설정이 켜졌을 때만 고른다. 개인 이슈는 늘 고른다."""
    conn = team
    _repo(conn, tmp_path, bound=bound)
    if off:
        _off(conn)
    _team(conn, owner="claude")
    mine = _personal(conn, owner="claude")
    assert (TEAM in _queue(conn)) is picked
    assert mine in _queue(conn)


@pytest.mark.parametrize("bound, off, picked", [(False, False, False), (True, False, True), (True, True, False)],
                         ids=["unbound", "bound", "bound-but-off"])
def test_slot_waiters_picks_team_issue_only_here(team, tmp_path, bound, off, picked):
    conn = team
    _repo(conn, tmp_path, bound=bound)
    if off:
        _off(conn)
    tags = f"repo:edge,{tracker.SPAWN_TAG},{tracker.WAIT_SLOT_TAG}"
    _team(conn, tags=tags)
    mine = _personal(conn, size="S", tags=tags)
    got = {r["id"] for r in batch.slot_waiters(conn)}
    assert (TEAM in got) is picked and mine in got


def test_team_issue_without_repo_is_not_split_by_binding(team):
    """저장소를 안 정한 팀 이슈는 어느 PC 에서나 같은 길이라 묶음으로 가르지 않는다(설정만 본다)."""
    conn = team
    _team(conn, owner="claude", tags="")
    assert TEAM in _queue(conn)
    _off(conn)
    assert TEAM not in _queue(conn)


def test_unbound_team_issue_leaves_no_trace_on_the_tick(team, tmp_path, fired):
    """승인 대기열 tick — 저장소가 안 묶인 팀 이슈는 띄우지도, 거절 줄·표식·팀으로 보낼 것도 남기지 않는다.
    같은 tick 의 개인 이슈는 그대로 뜬다."""
    conn = team
    _repo(conn, tmp_path, bound=False)
    _team(conn, owner="claude")
    mine = _personal(conn, owner="claude")
    repos.add(conn, "solo", github="git@github.com:o/solo.git", base="main")
    d = tmp_path / "solo"
    d.mkdir()
    repos.bind(conn, "solo", "local", str(d), trusted=True)
    tracker.update(conn, mine, tags="repo:solo")
    n, summary = batch.fill_launch_queue()
    assert f"#{TEAM}" not in summary
    assert fired == [mine] and n == 1
    assert [r["text"] for r in tracker.logs(conn, TEAM)] == []
    assert "hold:no-launch" not in (tracker.get(conn, TEAM)["tags"] or "")
    assert conn.execute("SELECT COUNT(*) FROM sync_outbox WHERE issue_id=?", (TEAM,)).fetchone()[0] == 0


def test_acct_waiters_skip_team_issue_when_off(team, tmp_path, fired):
    """계정 여유 재개 — 이 PC 가 맡긴 팀 이슈라도 설정이 꺼졌으면 고르지 않는다(켜졌으면 고른다)."""
    conn = team
    _repo(conn, tmp_path, bound=True)
    iid = _team(conn, size="M", state="doing", tags="repo:edge")
    acctroom.publish([{"name": "a1", "weekly_pct": 95, "resets_at": None, "active": True}])
    import issues
    assert issues._auto_launch(conn, iid, {"model": "sonnet"}, why="시험", by="own").startswith("launch-held")
    assert [w[0]["id"] for w in batch.acct_waiters(conn)] == [iid]
    _off(conn)
    assert batch.acct_waiters(conn) == []


def test_not_joined_console_is_untouched(conn, tmp_path):
    """합류 안 한 콘솔은 설정을 꺼도 아무것도 바뀌지 않는다(팀 이슈가 없다)."""
    _off(conn)
    mine = _personal(conn, owner="claude")
    assert mine in _queue(conn) and tracker.team_auto_here(conn, mine)
