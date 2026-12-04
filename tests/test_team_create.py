"""팀 이슈 만들기의 서버 먼저(이슈 #2294 판 C 작업 6b, spec 3.5·3.6) — 합류한 콘솔의 `tracker.create` 가 팀 조건이면
서버에 먼저 만들어 서버 번호로 넣고, 못 닿으면 개인 번호로 만들어 `team_pending` 에 적는지, 팀이 아니거나 합류하지
않았으면 지금과 같은지 잰다. `teamsync` 는 맨 위에서 싣지 않는다 — 「싣지 않는다」 시험이 `sys.modules` 를 본다."""
import ast
import inspect
import json
import sys
import textwrap

import pytest

import issues
import team_fixture
import tracker

NOW = "2026-12-05T10:00:00"


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    yield c
    c.close()


def _x(conn, sql, *args):
    cur = conn.execute(sql, args)
    conn.commit()
    return cur


def _repo(conn, key, *, team=1):
    _x(conn, "INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
             " VALUES(?, ?, ?, 'main', 1, ?, ?, ?)", key, key, f"org/{key}", team, NOW, NOW)


def _project(conn, key, *, team=1):
    return _x(conn, "INSERT INTO project(key, name, state, brief, created, updated, team)"
                    " VALUES(?, ?, 'active', '', ?, ?, ?)", key, key, NOW, NOW, team).lastrowid


def _server_issue(iid=150, **kw):
    row = {"id": iid, "title": "팀 일", "body": "", "state": "open", "prio": "normal", "kind": "normal",
           "size": "S", "tags": "repo:edge", "due": None, "end_kind": "", "owner": "", "launch_model": "",
           "launch_effort": "", "parent_id": None, "assignee": "", "created_login": "alice", "closed_login": "",
           "created": NOW, "updated": NOW, "done_at": None, "src_kind": "web", "src_detail": "", "sync_seq": 7}
    row.update(kw)
    return row


def _outbox(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM sync_outbox ORDER BY id")]


def test_malformed_server_row_leaves_no_marker(conn, monkeypatch):
    """서버 응답의 번호가 정수가 아니면 만들기는 실패하되 표지(`sync_applying`)를 남기지 않는다 — 남은 표지가 커밋되면 모든
    연결의 트리거가 꺼진다(최종 리뷰 — 번호 읽기를 표지 앞에)."""
    _repo(conn, "edge")
    team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(iid="x")})
    with pytest.raises(ValueError):
        tracker.create(conn, "팀 일", size="S", tags="repo:edge", src=("web", "폼"))
    assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0


def test_team_create_uses_server_id(conn, monkeypatch):
    _repo(conn, "edge")
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue()})
    iid = tracker.create(conn, "팀 일", size="S", tags="repo:edge", src=("web", "폼"))
    assert iid == 150
    row = tracker.get(conn, 150)
    assert row["title"] == "팀 일" and row["created_login"] == "alice" and row["sync_seq"] == 7
    assert row["rank"] is not None                                            # 새 등록은 맨 위(rank)
    assert conn.execute("SELECT 1 FROM session_event WHERE kind='create' AND issue_id=150").fetchone()
    assert _outbox(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0
    (method, path, sent, _q, _h, timeout), = api.calls
    body = json.loads(sent)
    assert (method, path, timeout) == ("POST", "/issues", 5)
    assert body["op_id"].startswith("pcA0001-rf-")
    assert body["fields"]["title"] == "팀 일" and body["fields"]["tags"] == "repo:edge"
    assert body["projects"] == [] and body["src"] == {"kind": "web", "detail": "폼"}


def test_team_create_offline_goes_pending(conn, monkeypatch):
    _repo(conn, "edge")
    team_fixture.FakeApi(monkeypatch)                                           # 답 없음 = 못 닿음
    iid = tracker.create(conn, "끊긴 팀 일", size="S", tags="repo:edge", assignee="bob")
    assert iid >= 20_001
    pend = [dict(r) for r in conn.execute("SELECT * FROM team_pending")]
    assert len(pend) == 1 and pend[0]["issue_id"] == iid and pend[0]["state"] == "wait"
    body = json.loads(pend[0]["body"])
    assert body["op_id"] == pend[0]["op_id"] and body["op_id"].startswith("pcA0001-rf-")
    assert body["fields"]["title"] == "끊긴 팀 일" and body["fields"]["assignee"] == "bob"
    assert tracker.get(conn, iid)["assignee"] == "bob"
    assert _outbox(conn) == []                                                  # 개인 번호 — 보낼 칸 0
    import teamsync
    assert teamsync.setting(conn, "team.down_until")                            # 끊김 표시가 섰다


def test_team_create_not_team_on_server_stays_personal(conn, monkeypatch):
    _repo(conn, "edge")
    team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 422, {"error": "not_team", "message": "아니다"})
    iid = tracker.create(conn, "서버가 거절", size="S", tags="repo:edge")
    assert iid >= 20_001
    assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0
    logs = [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (iid,))]
    assert logs == ["팀 서버가 팀 이슈로 받지 않았다(아니다)"]


def test_personal_create_unchanged(conn, monkeypatch):
    _repo(conn, "mine", team=0)
    api = team_fixture.FakeApi(monkeypatch)
    iid = tracker.create(conn, "개인 일", size="S", tags="repo:mine", assignee="bob")
    assert iid >= 20_001 and api.calls == []
    row = tracker.get(conn, iid)
    assert row["tags"] == "repo:mine" and row["assignee"] == ""                 # 개인 이슈는 담당을 보지 않는다
    assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0
    assert _outbox(conn) == []


def test_idea_is_never_team(conn, monkeypatch):
    _repo(conn, "edge")
    api = team_fixture.FakeApi(monkeypatch)
    iid = tracker.create(conn, "조각", kind="idea", tags="repo:edge")
    assert iid >= 20_001 and api.calls == []


def test_not_joined_create_unchanged(monkeypatch):
    monkeypatch.delitem(sys.modules, "teamsync", raising=False)
    c = tracker.connect()
    try:
        iid = tracker.create(c, "합류 전", size="S", tags="repo:edge", projects=[])
        assert iid is not None
    finally:
        c.close()
    assert "teamsync" not in sys.modules


def test_server_create_does_not_import_teamsync(monkeypatch):
    import server_api_fixture
    from server import db
    monkeypatch.delitem(sys.modules, "teamsync", raising=False)
    c = db.connect()
    try:
        server_api_fixture.seed(c)
        pid = c.execute("SELECT id FROM project WHERE key='team'").fetchone()[0]
        iid = tracker.create(c, "서버 쪽", size="S", tags="repo:edge", projects=[pid])
        assert iid is not None
        assert [r[0] for r in c.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (iid,))] == [pid]
    finally:
        c.close()
    assert "teamsync" not in sys.modules


def test_projects_arg_links_and_judges(conn, monkeypatch):
    team_pid, personal_pid = _project(conn, "team"), _project(conn, "solo", team=0)
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(tags="")})
    iid = tracker.create(conn, "팀 일", size="S", projects=[team_pid, personal_pid])
    assert iid == 150
    assert json.loads(api.calls[0][2])["projects"] == ["team"]
    linked = sorted(r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=150"))
    assert linked == sorted([team_pid, personal_pid])
    assert _outbox(conn) == []                                                  # 표지 안 — 서버가 이미 안다


def test_projects_arg_personal_issue(conn, monkeypatch):
    personal_pid = _project(conn, "solo", team=0)
    api = team_fixture.FakeApi(monkeypatch)
    iid = tracker.create(conn, "개인 일", size="S", projects=[personal_pid])
    assert api.calls == []
    assert [r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (iid,))] == [
        personal_pid]


def test_child_of_team_parent_inherits(conn, monkeypatch):
    _repo(conn, "edge")
    team_pid = _project(conn, "team")
    team_fixture.team_issue(conn, 140, size="S", tags="repo:edge", assignee="bob")
    _x(conn, "INSERT INTO issue_project(issue_id, project_id) VALUES(140, ?)", team_pid)
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201,
                                                {"issue": _server_issue(151, parent_id=140, assignee="bob")})
    iid = tracker.create(conn, "자식", size="S", parent_id=140)
    assert iid == 151
    sent = json.loads(api.calls[0][2])
    assert sent["fields"]["parent_id"] == 140 and sent["fields"]["assignee"] == "bob"
    assert "repo:edge" in sent["fields"]["tags"] and sent["projects"] == ["team"]


def test_personal_parent_not_sent(conn, monkeypatch):
    _repo(conn, "edge")
    parent = tracker.create(conn, "개인 부모", size="S")
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(152)})
    assert tracker.create(conn, "팀 자식", size="S", tags="repo:edge", parent_id=parent) == 152
    assert json.loads(api.calls[0][2])["fields"]["parent_id"] is None            # 작성자 판단 9
    assert tracker.get(conn, 152)["parent_id"] == parent                         # 로컬 연결은 둔다


def _create_calls(fn):
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name == "create":
                out.append({k.arg for k in node.keywords})
            if name == "set_issue_projects":
                out.append("set_issue_projects")
    return out


def test_merge_register_and_followup_pass_projects(conn, monkeypatch):
    for fn in (tracker.merge_register, issues.handle_followup, issues._spawn_child, issues.handle_handoff_api):
        calls = _create_calls(fn)
        creates = [c for c in calls if isinstance(c, set)]
        assert creates and all("projects" in c for c in creates), fn.__name__
        assert "set_issue_projects" not in calls, fn.__name__
    assert "set_issue_projects" not in _create_calls(issues._inherit_child)

    # 결과 — 개인 이슈 사이에서는 지금처럼 프로젝트가 이어진다
    pid = _project(conn, "solo", team=0)
    a = tracker.create(conn, "가", size="S", projects=[pid])
    b = tracker.create(conn, "나", size="S")
    merged, err = tracker.merge_register(conn, [a, b], "합친 일", "")
    assert err is None, err
    assert [r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (merged,))] == [pid]
    child = issues._spawn_child(conn, tracker.get(conn, a), "쪼갠 일")
    assert [r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (child,))] == [pid]
