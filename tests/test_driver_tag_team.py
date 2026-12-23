"""구동기 표식 `driver:api` 는 상자가 글을 쓴 관제소에서만 센다(이슈 #20637).

태그는 팀이 함께 쓰는 칸이라 그대로 두면 표식이 팀 서버를 거쳐 동료 관제소에 간다. Claude 만 쓰는 관제소에서는 그 표식이 이슈의 자동
발사를 모두 세운다. 그래서 보내는 자리마다 떼고, 받는 자리는 서버 값에 딸려 온 것을 버리고 제 것은 지킨다."""
import json

import pytest

import driver
import teamapply
import team_fixture
import teampromote
import teampush
import teamsync
import tracker
from test_team_create import _outbox, _repo, _server_issue
from test_teampromote import _console, _piled, srv  # noqa: F401 — 가짜 서버 한 벌을 그대로 쓴다

TAG = "driver:api"


@pytest.fixture
def team(conn):
    team_fixture.joined(conn, login="alice")
    _repo(conn, "edge")
    return conn


def _tags(conn, iid):
    return tracker.get(conn, iid)["tags"]


def _apply(conn, **cells):
    ctx = teamapply.Ctx(ranges=team_fixture.RANGES, me="alice", after=[])
    ctx.ranges = {k: tuple(v) for k, v in ctx.ranges.items()}
    import teamschema
    with teamschema.applying(conn, "test"):
        teamapply.apply_issue_row(conn, _server_issue(assignee="alice", owner="claude", **cells), ctx=ctx)


def test_a_colleagues_console_launches_the_issue(team, monkeypatch):
    """옛 콘솔이 표식을 보냈더라도 받는 쪽은 버린다 — 대기열이 고르고 막는 까닭이 없다."""
    monkeypatch.setattr(tracker, "team_auto_here", lambda c, i: True)
    _apply(team, tags=f"repo:edge,{TAG}")
    assert _tags(team, 150) == "repo:edge"
    assert [r["id"] for r in tracker.launch_queue(team, limit=None)] == [150]
    assert driver.pin_refusal(team, tracker.get(team, 150)) == ""


def test_the_writing_console_keeps_its_mark(team):
    _apply(team, tags="repo:edge")
    tracker.pin_driver(team, 150, "api")
    team.execute("DELETE FROM sync_outbox")
    team.commit()
    _apply(team, tags="repo:edge,wait:push")            # 동료가 태그를 고쳤다
    assert _tags(team, 150) == f"repo:edge,wait:push,{TAG}"
    assert driver.pin_refusal(team, tracker.get(team, 150))
    assert tracker.unpin_driver(team, 150)
    assert _tags(team, 150) == "repo:edge,wait:push"


def test_the_mark_is_not_pushed(team):
    _apply(team, tags="repo:edge")
    tracker.pin_driver(team, 150, "api")
    tracker.update(team, 150, tags=f"repo:edge,{TAG},새것")
    _op, body, _ids = teampush.fold_issue(team, 150)
    assert json.loads(body)["fields"]["tags"] == "repo:edge,새것"


@pytest.mark.parametrize("pulled_first", [False, True])
def test_a_new_team_issue_is_created_without_it_and_keeps_it_here(team, monkeypatch, pulled_first):
    """상자가 만든 판은 부모의 태그를 물려받는다."""
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue()})
    if pulled_first:
        real = api._call
        monkeypatch.setattr(teamsync.teamapi, "call", lambda *a, **k: (_apply(team), real(*a, **k))[1])
    iid = tracker.create(team, "팀 일", size="S", tags=f"repo:edge,{TAG}", src=("web", "폼"))
    assert iid == 150 and json.loads(api.calls[0][2])["fields"]["tags"] == "repo:edge"
    assert _tags(team, 150) == f"repo:edge,{TAG}" and _outbox(team) == []


def test_promotion_carries_it_here_and_not_to_the_server(tmp_path, monkeypatch, srv):  # noqa: F811
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        tracker.pin_driver(conn, iid, "api")
        new_id = teampromote.promote(conn, iid)
        db = srv.db()
        try:
            assert db.execute("SELECT tags FROM issue WHERE id=?", (new_id,)).fetchone()[0] == "repo:edge"
        finally:
            db.close()
        assert _tags(conn, new_id) == f"repo:edge,{TAG}"
    finally:
        conn.close()


def test_the_digest_does_not_count_it(team):
    _apply(team, tags="repo:edge")
    ranges = {k: tuple(v) for k, v in team_fixture.RANGES.items()}
    before = teamsync.digest(team, ranges)
    tracker.pin_driver(team, 150, "api")
    assert teamsync.digest(team, ranges) == before
