"""서버 먼저 부르기와 팀 판정(이슈 #2294 판 C 작업 6a, spec 3.5·3.6·3.8) — `remote_first` 가 트랜잭션·끊김·거절
표시에서 망을 부르지 않고, 기다림 상한을 JSON 5초·본문 30초로 거는지, `judge`·`inherit` 가 팀 조건을 고르는지 잰다."""
import pytest

import team_fixture
import teamsync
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


def _repo(conn, key, *, team=1, enabled=1):
    _x(conn, "INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
             " VALUES(?, ?, ?, 'main', ?, ?, ?, ?)", key, key, f"org/{key}", enabled, team, NOW, NOW)


def _project(conn, key, *, team=1):
    return _x(conn, "INSERT INTO project(key, name, state, brief, created, updated, team)"
                    " VALUES(?, ?, 'active', '', ?, ?, ?)", key, key, NOW, NOW, team).lastrowid


def _send(conn, **kw):
    return teamsync.remote_first(conn, "POST", "/issues", op_id="pcA0001-rf-abc", json_bytes=b'{"a":1}', **kw)


# ── remote_first ──────────────────────────────────────────────────────

def test_in_transaction_never_calls_server(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": {"id": 150}})
    conn.execute("BEGIN")
    r = _send(conn)
    conn.rollback()
    assert (r.ok, r.reason, r.op_id) == (False, "in_tx", "pcA0001-rf-abc")
    assert api.calls == []


def test_down_flag_skips_network(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": {"id": 150}})
    teamsync.mark_down(conn)
    r = _send(conn)
    assert (r.ok, r.reason) == (False, "down")
    assert api.calls == []


@pytest.mark.parametrize("state", ["refused", "upgrade", "left"])
def test_refused_state_skips_network(conn, monkeypatch, state):
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": {"id": 150}})
    teamsync.set_setting(conn, "team.state", state)
    r = _send(conn)
    assert (r.ok, r.reason) == (False, "refused")
    assert api.calls == []


def test_timeouts(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": {"id": 150}})
    api.on("POST", "/issues/150/reports", 201, {"report": {"id": 101}})
    ok = _send(conn)
    blob = teamsync.remote_first(conn, "POST", "/issues/150/reports", op_id="pcA0001-rf-def", data=b"<p>x</p>",
                                 ctype="text/html", query={"op_id": "pcA0001-rf-def"}, blob=True)
    assert ok.ok and ok.code == 201 and ok.body == {"issue": {"id": 150}} and ok.reason == ""
    assert blob.ok
    assert [c[-1] for c in api.calls] == [5, 30]
    assert api.calls[0][2] == b'{"a":1}'                      # JSON 은 바이트 그대로
    assert api.calls[1][2] == b"<p>x</p>" and api.calls[1][3] == {"op_id": "pcA0001-rf-def"}


def test_success_clears_down_and_wakes(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": {"id": 150}})
    teamsync.set_setting(conn, "team.down_tries", "2")      # 끊김 기한은 지났고 실패 수만 남았다
    woke = []
    monkeypatch.setattr(teamsync, "wake", lambda: woke.append(1))
    assert _send(conn).ok
    assert teamsync.setting(conn, "team.down_tries") == ""
    assert woke == [1]


def test_net_marks_down_and_503_retry_after(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)                  # 답이 없다 = 코드 0
    r = _send(conn)
    assert (r.ok, r.code, r.reason) == (False, 0, "net")
    assert teamsync.setting(conn, "team.down_until") and teamsync.setting(conn, "team.backoff") == "5"
    again = _send(conn)
    assert again.reason == "down" and len(api.calls) == 1   # 표시가 선 뒤로는 망을 부르지 않는다
    teamsync.mark_up(conn)
    api.on("POST", "/issues", 503, {"error": "db_busy"}, headers={"Retry-After": "7"})
    busy = _send(conn)
    assert (busy.ok, busy.code, busy.reason) == (False, 503, "net")
    assert teamsync.setting(conn, "team.backoff") == "7"


def test_http_and_refused_reasons(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 422, {"error": "not_team"})
    r = _send(conn)
    assert (r.ok, r.code, r.reason, r.body) == (False, 422, "http", {"error": "not_team"})
    api.on("POST", "/issues/9", 401, {"error": "unauthorized"})
    r = teamsync.remote_first(conn, "POST", "/issues/9", op_id="x", json_bytes=b"{}")
    assert r.reason == "refused" and teamsync.setting(conn, "team.state") == "refused"


def test_new_op_id_shape(conn):
    a, b = teamsync.new_op_id(conn), teamsync.new_op_id(conn)
    assert a.startswith("pcA0001-rf-") and len(a) == len("pcA0001-rf-") + 12 and a != b


# ── judge ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("case, want", [
    ("team_repo_tag", True),
    ("disabled_repo", False),
    ("conflict_key", False),
    ("team_project", True),
    ("team_parent", True),
    ("idea", False),
    ("personal_repo", False),
    ("secretary_team_repo", False),
    ("temp_secretary_team_parent", False),
    ("secretary_spaced_tags", False),
])
def test_judge(conn, case, want):
    _repo(conn, "edge")
    _repo(conn, "off", enabled=0)
    _repo(conn, "clash")
    _x(conn, "INSERT INTO team_conflict(kind, key, rule, detail, at) VALUES('repo', 'clash', 'ㄴ', '', ?)", NOW)
    _repo(conn, "mine", team=0)
    team_pid, personal_pid = _project(conn, "team"), _project(conn, "solo", team=0)
    team_fixture.team_issue(conn, 150, size="S")
    args = {
        "team_repo_tag": ("x,repo:edge", [], None),
        "disabled_repo": ("repo:off", [], None),
        "conflict_key": ("repo:clash", [], None),
        "team_project": ("", [personal_pid, team_pid], None),
        "team_parent": ("", [], 150),
        "idea": ("repo:edge", [team_pid], 150),
        "personal_repo": ("repo:mine", [personal_pid], None),
        "secretary_team_repo": ("조수,repo:edge", [], None),
        "temp_secretary_team_parent": ("임시조수", [team_pid], 150),
        "secretary_spaced_tags": ("repo:edge, 조수", [], None),      # 쉼표 뒤 띄어 써도 조수다
    }[case]
    kind = "idea" if case == "idea" else "normal"
    assert teamsync.judge(conn, *args, kind=kind) is want


def test_judge_false_when_not_joined():
    c = tracker.connect()
    try:
        assert teamsync.judge(c, "repo:edge", [], None) is False
    finally:
        c.close()


# ── inherit ───────────────────────────────────────────────────────────

def test_inherit_from_team_parent(conn):
    _repo(conn, "edge")
    _repo(conn, "mine", team=0)
    team_pid, personal_pid = _project(conn, "team"), _project(conn, "solo", team=0)
    team_fixture.team_issue(conn, 150, size="S", tags="ui,repo:edge,repo:mine", assignee="bob")
    _x(conn, "INSERT INTO issue_project(issue_id, project_id) VALUES(150, ?)", team_pid)
    _x(conn, "INSERT INTO issue_project(issue_id, project_id) VALUES(150, ?)", personal_pid)

    tags, pids, who = teamsync.inherit(conn, 150, "later", [], None)
    assert set(tracker.norm_tags(tags).split(",")) == {"later", "repo:edge"}   # 팀 레포 태그만
    assert pids == [team_pid] and who == "bob"
    assert teamsync.judge(conn, tags, pids, 150)

    _tags, _pids, who = teamsync.inherit(conn, 150, "", [], "carol")
    assert who == "carol"                                                         # 자식이 준 담당이 이긴다


def test_inherit_keeps_own_team_condition(conn):
    _repo(conn, "edge")
    _repo(conn, "core")
    team_fixture.team_issue(conn, 150, size="S", tags="repo:edge")
    tags, pids, who = teamsync.inherit(conn, 150, "repo:core", [], "")
    assert (tags, pids, who) == ("repo:core", [], "")                             # 이미 팀 조건 — 더하지 않는다


def test_inherit_personal_parent_untouched(conn):
    _repo(conn, "edge")
    pid = tracker.create(conn, "개인 부모", size="S", tags="repo:mine")
    assert pid > 20_000
    assert teamsync.inherit(conn, pid, "x", [3], None) == ("x", [3], None)


# ── note_gained ───────────────────────────────────────────────────────

def test_note_gained_logs_once(conn):
    _repo(conn, "edge")
    iid = tracker.create(conn, "개인", size="S")
    was = teamsync.judge_issue(conn, iid)
    assert was is False
    assert teamsync.note_gained(conn, iid, was) is False                       # 아직 팀 조건이 아니다
    tracker.update(conn, iid, tags="repo:edge")
    assert teamsync.note_gained(conn, iid, was) is True
    assert teamsync.note_gained(conn, iid, False) is False                     # 같은 줄이 이미 있다
    assert teamsync.note_gained(conn, iid, True) is False                      # 이미 팀 조건이었다
    texts = [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (iid,))]
    assert texts.count(teamsync.GAINED_LOG) == 1
