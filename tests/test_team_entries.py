"""입구 — 새 이슈 폼·CLI 의 팀 프로젝트, 팀 조건을 얻은 로그, 인박스 조각 올리기(이슈 #2294 판 C 작업 6d, spec 3.6).

새 이슈 폼(`/issues/new`)과 `bin/issue-new --project`·`bin/issue set --project` 가 프로젝트를 넘겨 팀 판정이 만들 때 한
번에 서는지, 개인 이슈가 고치기로 팀 조건을 얻으면 로그가 한 번만 남는지, 인박스 조각이 이슈가 될 때 팀 조건이면
`team_pending` 에 올라가 띄우기 전에 새 팀 번호로 올라가는지(못 닿으면 옛 번호로 띄우고 줄이 남는지), 올리기 몸통
(`teampromote.promote`)이 만들기 뒤 바뀐 칸과 기록을 정한 `op_id` 로 보내고 옛 번호를 안내 행으로 봉하는지, 자동 올리기가
영구 4xx 에 줄을 막고 한 번 알리는지 `FakeApi` 로 잰다."""
import importlib.machinery
import importlib.util
import json
import os
import sys

import pytest

import console
import dispatch
import inbox
import issue_file
import issue_report
import issues
import migrate
import notify
import team_fixture
import teampromote
import teamsync
import tracker
from helpers import LiveConsole

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = "2026-12-05T10:00:00"
NEW = 150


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


def _server_issue(iid=NEW, **kw):
    row = {"id": iid, "title": "팀 일", "body": "", "state": "open", "prio": "normal", "kind": "normal",
           "size": "M", "tags": "repo:edge", "due": None, "end_kind": "", "owner": "", "launch_model": "",
           "launch_effort": "", "parent_id": None, "assignee": "", "created_login": "alice", "closed_login": "",
           "created": NOW, "updated": NOW, "done_at": None, "src_kind": "sync", "src_detail": "", "sync_seq": 9}
    row.update(kw)
    return row


def _notes(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: sent.append((kind, title)))
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append((kind, title)))
    return sent


def _pending(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM team_pending ORDER BY issue_id")]


def _load(name):
    path = os.path.join(ROOT, "bin", name)
    mod_name = name.replace("-", "_") + "_cli_6d"
    spec = importlib.util.spec_from_loader(mod_name, importlib.machinery.SourceFileLoader(mod_name, path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


# ── 새 이슈 폼·CLI 의 팀 프로젝트 ──────────────────────────────────────

def test_new_issue_form_team_project_creates_server_id(conn, monkeypatch):
    pid = _project(conn, "team")
    mine = _project(conn, "mine", team=0)
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(tags="")})
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        st, loc, _b = c.post("/issues/new", {"title": "팀 일", "size": "M", "project": [str(pid), "mine"]},
                             token="tok")
    assert st == 302 and loc.endswith(f"added={NEW}"), (st, loc)
    (method, path, sent, *_), = api.calls
    assert (method, path) == ("POST", "/issues")
    assert json.loads(sent)["projects"] == ["team"]                       # 팀 프로젝트의 키만 서버로
    linked = {r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (NEW,))}
    assert linked == {pid, mine}                                          # 로컬엔 개인 프로젝트 연결도


def test_new_issue_form_unknown_project_creates_nothing(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    code, html, loc = issues.handle_create({"title": ["없는 프로젝트"], "size": ["M"], "project": ["nope"]})
    assert loc == "" and "nope" in html
    assert api.calls == [] and conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 0


def _issue_new_world(monkeypatch, cli, iid=42):
    posts = []

    class _Resp:
        headers = {"Location": f"/issues?added={iid}"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Opener:
        def open(self, req, timeout=None):
            posts.append((req.full_url, req.data.decode("utf-8")))
            return _Resp()

    monkeypatch.setattr(cli.urllib.request, "build_opener", lambda *a: _Opener())
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    return posts


def test_issue_new_cli_project_flag(monkeypatch, capsys):
    import urllib.parse
    cli = _load("issue-new")
    posts = _issue_new_world(monkeypatch, cli)
    cli.main(["issue-new", "팀 일", "--size", "M", "--project", "team", "--project", "web,ops"])
    (url, body), = posts
    assert url.endswith("/issues/new")
    assert urllib.parse.parse_qs(body)["project"] == ["team", "web", "ops"]
    assert capsys.readouterr().out == "#42 http://ops.example/issues/42\n"
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-new", "팀 일", "--size", "M", "--project"])
    assert "--project" in str(e.value.code)


def test_issue_set_project_flag(monkeypatch, capsys):
    import urllib.parse
    cli = _load("issue")
    seen = []

    class _R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"id": 7, "state": "open"}).encode("utf-8")

    def fake(name, path, *, data=None, method=None, **kw):
        seen.append((method, path, urllib.parse.parse_qs(data.decode("utf-8"), keep_blank_values=True)))
        return _R()

    monkeypatch.setattr(cli, "cli_request", fake)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    cli.main(["issue", "set", "7", "--project", "team,web"])
    cli.main(["issue", "set", "7", "--project", ""])
    assert seen == [("POST", "/api/issues/7", {"projects": ["team,web"]}),
                    ("POST", "/api/issues/7", {"projects": [""]})]
    assert "projects" in capsys.readouterr().out


def test_api_update_projects_by_key(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)
    pid, mine = _project(conn, "team"), _project(conn, "mine", team=0)
    iid = tracker.create(conn, "개인 일", size="S")
    code, body = issues.handle_api_update(iid, {"projects": ["team,mine"]})[:2]
    assert code == 200, body
    assert {r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (iid,))} == {pid, mine}
    code, body = issues.handle_api_update(iid, {"projects": ["nope"], "title": ["바뀌면 안 된다"]})[:2]
    assert code == 400 and "nope" in body
    assert tracker.get(conn, iid)["title"] == "개인 일"
    code, _ = issues.handle_api_update(iid, {"projects": [""]})[:2]
    assert code == 200
    assert conn.execute("SELECT COUNT(*) FROM issue_project WHERE issue_id=?", (iid,)).fetchone()[0] == 0


# ── 팀 조건을 얻은 로그 ───────────────────────────────────────────────

def _gained_logs(conn, iid):
    return [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (iid,))
            if r["text"] == teamsync.GAINED_LOG]


def test_gained_team_condition_logs_once(conn, monkeypatch):
    _repo(conn, "edge")
    api = team_fixture.FakeApi(monkeypatch)
    sent = _notes(monkeypatch)
    iid = tracker.create(conn, "개인 일", size="S", tags="later")
    assert issues.handle_api_update(iid, {"tags": ["later,repo:edge"]})[0] == 200
    assert _gained_logs(conn, iid) == [teamsync.GAINED_LOG]
    issues.handle_set(iid, {"set": ["prio"], "prio": ["high"]})                       # 다시 고쳐도
    issues.handle_update(iid, {"title": ["개인 일"], "state": ["open"], "tags": ["repo:edge"], "size": ["S"]})
    assert _gained_logs(conn, iid) == [teamsync.GAINED_LOG]                            # 둘째 줄 없음
    assert sent == [] and api.calls == []                                              # 알림·서버 0


def test_gained_via_side_set_and_edit_form(conn, monkeypatch):
    _repo(conn, "edge")
    pid = _project(conn, "team")
    team_fixture.FakeApi(monkeypatch)
    a = tracker.create(conn, "가", size="S")
    b = tracker.create(conn, "나", size="S")
    issues.handle_set(a, {"set": ["tags"], "tags": ["repo:edge"]})
    issues.handle_update(b, {"title": ["나"], "state": ["open"], "size": ["S"], "project_ids": [str(pid)]})
    assert _gained_logs(conn, a) == [teamsync.GAINED_LOG] and _gained_logs(conn, b) == [teamsync.GAINED_LOG]


def test_gained_not_logged_when_not_joined(monkeypatch):
    c = tracker.connect()
    try:
        c.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
                  " VALUES('edge', 'edge', 'org/edge', 'main', 1, 1, ?, ?)", (NOW, NOW))
        c.commit()
        saved = sys.modules.pop("teamsync", None)
        iid = tracker.create(c, "개인 일", size="S")
        issues.handle_api_update(iid, {"tags": ["repo:edge"]})
        assert "teamsync" not in sys.modules
        assert [r["text"] for r in c.execute("SELECT text FROM issue_log WHERE issue_id=?", (iid,))] == []
    finally:
        c.close()
        # 원래 모듈 **객체**를 되돌린다 — 다시 import 하면 새 객체가 생겨, 맨 위에서 옛 객체를 쥔 다른 시험 파일의
        # monkeypatch 가 `tracker._teamsync` 가 싣는 새 객체에 닿지 않는다(작업 8 고침).
        if saved is not None:
            sys.modules["teamsync"] = saved


# ── 인박스 조각 → 이슈 ────────────────────────────────────────────────

def _idea(conn, title="조각 일", tags="repo:edge"):
    return tracker.create(conn, title, kind="idea", tags=tags)


def _launch_world(monkeypatch):
    import preflight
    seqs = []
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    monkeypatch.setattr(issues, "_resolve_sid", lambda bg: f"sid-{bg}")
    monkeypatch.setattr(dispatch, "launch_place", lambda conn, iid=None, **kw: ("/tmp", ""))

    def run(prompt, seq, *a, **kw):
        seqs.append(seq)
        return "nm", 0, "backgrounded · def45678"
    monkeypatch.setattr(dispatch, "run_claude", run)
    return seqs


def test_idea_body_carries_promoted_from(conn, monkeypatch):
    _repo(conn, "edge")
    api = team_fixture.FakeApi(monkeypatch)
    iid = _idea(conn)
    assert _pending(conn) == [] and api.calls == []
    assert tracker.promote(conn, iid)
    (pend,) = _pending(conn)
    body = json.loads(pend["body"])
    assert pend["issue_id"] == iid and pend["state"] == "wait"
    assert body["promoted_from"] == iid and body["op_id"] == pend["op_id"]
    assert pend["op_id"].startswith("pcA0001-rf-")
    assert body["fields"]["kind"] == "normal" and body["fields"]["tags"] == "repo:edge"
    assert api.calls == []                                                 # 올리기는 띄울 때·스레드가 한다


def test_promoted_personal_idea_has_no_pending(conn, monkeypatch):
    _repo(conn, "mine", team=0)
    team_fixture.FakeApi(monkeypatch)
    iid = _idea(conn, tags="repo:mine")
    assert tracker.promote(conn, iid)
    assert _pending(conn) == []


def test_inbox_idea_is_personal_then_team_on_launch(conn, monkeypatch):
    _repo(conn, "edge")
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(title="조각 일")})
    seqs = _launch_world(monkeypatch)
    iid = _idea(conn)
    assert iid >= 20_001
    assert conn.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0] == 0 and _pending(conn) == []
    code, _html, loc = inbox.handle_launch(iid, {"token": ["T"], "pf_force": ["1"]})
    assert loc == f"/issues/{NEW}", (code, _html)
    assert len(seqs) == 1 and seqs[0].startswith(f"i{NEW}x")                # 새 팀 번호로 띄웠다
    (_m, path, sent, *_), = [c for c in api.calls if c[0] == "POST"]
    assert path == "/issues" and json.loads(sent)["promoted_from"] == iid
    old = tracker.get(conn, iid)
    assert (old["state"], old["end_kind"]) == ("done", "인계")              # 옛 번호는 안내 행
    assert migrate.sealed_link(conn, iid) == f"/issues/{NEW}"
    assert tracker.logs(conn, iid)[0]["text"] == f"팀 이슈 #{NEW} 로 올림"
    assert _pending(conn) == []
    assert tracker.get(conn, NEW)["kind"] == "normal" and len(tracker.sessions_for(conn, NEW)) == 1


def test_inbox_launch_offline_keeps_personal_and_pending(conn, monkeypatch):
    _repo(conn, "edge")
    team_fixture.FakeApi(monkeypatch)                                            # 못 닿음
    seqs = _launch_world(monkeypatch)
    iid = _idea(conn)
    code, _html, loc = inbox.handle_launch(iid, {"token": ["T"], "pf_force": ["1"]})
    assert loc == f"/issues/{iid}", (code, _html)
    assert seqs[0].startswith(f"i{iid}x")                                        # 옛(개인) 번호로 띄웠다
    row = tracker.get(conn, iid)
    assert row["kind"] == "normal" and row["state"] != "done"
    (pend,) = _pending(conn)
    assert pend["issue_id"] == iid and pend["state"] == "wait"
    assert migrate.sealed_link(conn, iid) is None


def test_inbox_launch_of_personal_idea_is_unchanged(conn, monkeypatch):
    """팀 조건이 아닌 조각은 지금처럼 띄운 뒤에 올린다(서버 0번)."""
    api = team_fixture.FakeApi(monkeypatch)
    seqs = _launch_world(monkeypatch)
    iid = _idea(conn, tags="")
    code, _html, loc = inbox.handle_launch(iid, {"token": ["T"], "pf_force": ["1"]})
    assert loc == f"/issues/{iid}" and seqs[0].startswith(f"i{iid}x")
    assert api.calls == [] and _pending(conn) == []


# ── 안내 행 ───────────────────────────────────────────────────────────

def test_seal_one_and_local_sealed_link(conn):
    c = conn
    for _ in range(4):
        tracker.create(c, "앞 이슈", size="S")
    old = tracker.create(c, "올릴 일", size="S", tags=f"x,{migrate.HOLD_TAG}")
    assert old == 20_005
    tracker.update(c, old, state="doing")
    migrate.seal_one(c, old, NEW, f"/issues/{NEW}")
    row = tracker.get(c, old)
    assert (row["state"], row["end_kind"], row["tags"]) == ("done", "인계", "x")
    m = c.execute("SELECT new_id, data FROM migrate_map WHERE kind='seal' AND old_id=?", (old,)).fetchone()
    assert m["new_id"] == NEW and json.loads(m["data"])["state"] == "doing"
    assert migrate.sealed_link(c, old) == f"/issues/{NEW}"
    assert tracker.logs(c, old)[0]["text"] == f"팀 이슈 #{NEW} 로 올림"
    migrate.seal_one(c, old, NEW, f"/issues/{NEW}")                             # 두 번 봉하지 않는다
    assert len([r for r in tracker.logs(c, old) if r["text"].startswith("팀 이슈 #")]) == 1


def test_sealed_link_refuses_other_shapes(conn):
    old = tracker.create(conn, "x", size="S")
    migrate.seal_one(conn, old, NEW, "javascript:alert(1)")
    assert migrate.sealed_link(conn, old) is None


# ── 올리기 몸통 ───────────────────────────────────────────────────────

def _offline_team_issue(conn, monkeypatch, **kw):
    """못 닿아 개인 번호로 만든 팀 이슈 — `team_pending` 한 줄."""
    _repo(conn, "edge")
    team_fixture.FakeApi(monkeypatch)
    iid = tracker.create(conn, "끊긴 팀 일", size="S", tags="repo:edge", **kw)
    (pend,) = _pending(conn)
    teamsync.mark_up(conn)
    return iid, pend


def test_promote_resends_same_body_then_edits_since(conn, monkeypatch):
    iid, pend = _offline_team_issue(conn, monkeypatch)
    tracker.update(conn, iid, state="hold", prio="high")
    api = team_fixture.FakeApi(monkeypatch)
    api.on("POST", "/issues", 201, {"issue": _server_issue(title="끊긴 팀 일", size="S"), "replayed": True})
    api.on("POST", f"/issues/{NEW}", 200, {"issue": _server_issue(title="끊긴 팀 일", size="S", state="hold",
                                                                  prio="high"), "fields": ["state", "prio"]})
    assert teampromote.promote(conn, iid) == NEW
    create, edit = api.calls
    assert create[1] == "/issues" and create[2] == pend["body"].encode("utf-8")          # 같은 바이트
    assert "promoted_from" not in json.loads(create[2])                                 # 자동 올리기는 싣지 않는다
    body = json.loads(edit[2])
    assert edit[1] == f"/issues/{NEW}" and body["op_id"].startswith(f"pcA0001-p{iid}-edit-{NEW}-")
    assert body["fields"] == {"state": "hold", "prio": "high"}
    assert tracker.get(conn, NEW)["state"] == "hold"
    assert _pending(conn) == [] and migrate.sealed_link(conn, iid) == f"/issues/{NEW}"


def test_promote_sends_children_with_fixed_op_ids(conn, monkeypatch):
    iid, _pend = _offline_team_issue(conn, monkeypatch)
    lid = tracker.add_log(conn, iid, "[결정 필요] 어느 쪽?")
    did = tracker.add_decision(conn, iid, log_id=lid, title="고를 것", body="", options=["가", "나"])
    tracker.answer_decision(conn, did, answer="가", answer_opt=0, by="user")
    rid = issue_report.save(conn, iid, "리포트", b"<html>r</html>")
    tracker.add_todos(conn, iid, rid, [("확인", "본다"), ("배포", "올린다")])
    t1, t2 = [r[0] for r in conn.execute("SELECT id FROM human_todo WHERE report_id=? ORDER BY id", (rid,))]
    tracker.todo_done(conn, t2)
    fid = issue_file.save(conn, iid, "a.txt", b"abc")
    api = team_fixture.FakeApi(monkeypatch)
    api.on("POST", "/issues", 201, {"issue": _server_issue(title="끊긴 팀 일", size="S")})
    api.on("POST", f"/issues/{NEW}/logs", 201, {"log": {"id": 501, "issue_id": NEW, "at": NOW, "text": "x",
                                                        "src_kind": "direct", "src_detail": ""}})
    dec = {"id": 601, "issue_id": NEW, "seq": 1, "log_id": 501, "title": "고를 것", "body": "", "options": ["가", "나"],
           "default_opt": None, "default_note": "", "step": "", "state": "open", "answer": "", "answer_opt": None,
           "answered_at": None, "answered_by": None, "answered_login": "", "created": NOW, "carried_from": None,
           "carried_to": None}
    api.on("POST", f"/issues/{NEW}/decisions/1/answer", 200, {"decision": dict(dec, state="answered", answer="가")})
    api.on("POST", f"/issues/{NEW}/decisions", 201, {"decision": dec, "log": None})
    todo = {"issue_id": NEW, "report_id": 701, "label": "", "text": "", "created": NOW, "done_at": None,
            "done_login": ""}
    api.on("POST", f"/issues/{NEW}/reports", 201, {"report": {"id": 701, "issue_id": NEW, "title": "리포트",
                                                              "bytes": 14, "created": NOW, "sha256": "s", "verdict": "",
                                                              "commit_sha": "", "no_change_reason": "",
                                                              "bundle_files": 0, "bundle_bytes": 0},
                                                   "todos": [dict(todo, id=901), dict(todo, id=902)]})
    api.on("POST", f"/issues/{NEW}/files", 201, {"file": {"id": 801, "issue_id": NEW, "name": "a.txt", "bytes": 3,
                                                          "created": NOW, "sha256": "t", "note": "",
                                                          "evidence": 0}})
    api.on("POST", "/todos/", 200, {"todo": dict(todo, id=902, done_at=NOW, done_login="alice")})
    assert teampromote.promote(conn, iid) == NEW
    ops = [(c[1], json.loads(c[2])["op_id"] if c[3] is None else c[3]["op_id"]) for c in api.calls]
    pc = "pcA0001"
    assert ops[1:] == [(f"/issues/{NEW}/logs", f"{pc}-p{iid}-log-{lid}"),
                       (f"/issues/{NEW}/decisions", f"{pc}-p{iid}-decision-{did}"),
                       (f"/issues/{NEW}/decisions/1/answer", f"{pc}-p{iid}-decision_answer-{did}"),
                       (f"/issues/{NEW}/reports", f"{pc}-p{iid}-report-{rid}"),
                       (f"/issues/{NEW}/files", f"{pc}-p{iid}-file-{fid}"),
                       ("/todos/902", f"{pc}-p{iid}-todo-{t2}")]                       # 「했다」만, 차례로 맞춘 서버 할 일
    assert json.loads(api.calls[6][2])["done"] is True
    assert conn.execute("SELECT new_id FROM migrate_map WHERE kind='todo' AND old_id=?", (t1,)).fetchone()[0] == 901
    dec_body = json.loads(api.calls[2][2])
    assert dec_body["log_id"] == 501 and "log_text" not in dec_body                    # 먼저 간 로그에 묶는다
    assert api.calls[4][2] == b"<html>r</html>" and api.calls[5][2] == b"abc"          # 옛 번호 자리의 본문
    for kind, old, new in (("log", lid, 501), ("decision", did, 601), ("report", rid, 701), ("file", fid, 801)):
        assert conn.execute("SELECT new_id FROM migrate_map WHERE kind=? AND old_id=?",
                            (kind, old)).fetchone()[0] == new
    assert tracker.logs(conn, iid)[0]["text"] == f"팀 이슈 #{NEW} 로 올림"                 # 옛 기록은 옛 번호에


def test_promote_break_then_resume_skips_create(conn, monkeypatch):
    iid, _pend = _offline_team_issue(conn, monkeypatch)
    lid = tracker.add_log(conn, iid, "한 줄")
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(size="S",
                                                                                              title="끊긴 팀 일")})
    api.on("POST", f"/issues/{NEW}/logs", 0, {"error": "net"})
    with pytest.raises(teampromote.TeamPromoteBroken):
        teampromote.promote(conn, iid)                                                  # 로그 보내기에서 끊김
    (pend,) = _pending(conn)
    assert (pend["state"], pend["new_id"]) == ("promoting", NEW)
    teamsync.mark_up(conn)
    api = team_fixture.FakeApi(monkeypatch).on("POST", f"/issues/{NEW}/logs", 201, {
        "log": {"id": 501, "issue_id": NEW, "at": NOW, "text": "한 줄", "src_kind": "direct", "src_detail": ""}})
    assert teampromote.promote(conn, iid) == NEW
    assert [c[1] for c in api.calls] == [f"/issues/{NEW}/logs"]                         # 만들기는 다시 안 보낸다
    assert json.loads(api.calls[0][2])["op_id"] == f"pcA0001-p{iid}-log-{lid}"


# ── 떠나기와 겹친 응답(판 5 리뷰) — 만들기 응답이 오기 전에 `leave --purge` 가 끝났으면 팀 행을 넣지 않는다 ──────────

def test_promote_create_response_after_leave_is_not_applied(conn, monkeypatch):
    """올리기의 만들기 응답 — 넣지 않고 다음에 다시 할 끊김(`RETRY_REASONS`)으로 끝난다. 줄은 `new_id` 없이 남는다."""
    iid, _pend = _offline_team_issue(conn, monkeypatch)
    team_fixture.leave_during(monkeypatch, "POST", "/issues", 201,
                              {"issue": _server_issue(title="끊긴 팀 일", size="S")})
    with pytest.raises(teampromote.TeamPromoteBroken) as e:
        teampromote.promote(conn, iid)
    assert e.value.reason in teampromote.RETRY_REASONS
    assert team_fixture.team_rows(conn) == team_fixture.NO_TEAM_ROWS
    (pend,) = _pending(conn)
    assert pend["new_id"] is None
    assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0


def test_create_response_after_leave_makes_personal_issue(conn, monkeypatch):
    """`tracker.create` 의 서버 먼저 응답 — 서버 번호로 넣지 않고 개인 번호로 만든다(떠난 콘솔의 새 이슈는 개인이다)."""
    _repo(conn, "edge")
    team_fixture.leave_during(monkeypatch, "POST", "/issues", 201, {"issue": _server_issue(size="S")})
    iid = tracker.create(conn, "팀 일", size="S", tags="repo:edge")
    assert iid is not None and iid >= migrate.PERSONAL_FIRST_ID
    assert team_fixture.team_rows(conn) == team_fixture.NO_TEAM_ROWS
    assert _pending(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0


# ── 자동 올리기 ───────────────────────────────────────────────────────

def test_auto_pending_raises_and_drops_when_condition_gone(conn, monkeypatch):
    a, _ = _offline_team_issue(conn, monkeypatch)
    b = tracker.create(conn, "둘째", size="S", tags="repo:edge")
    teamsync.mark_up(conn)
    tracker.update(conn, b, tags="")                                                    # 사람이 태그를 뗐다
    team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(title="끊긴 팀 일",
                                                                                        size="S")})
    assert teampromote.auto_pending(conn) == 1
    assert _pending(conn) == []
    assert migrate.sealed_link(conn, a) == f"/issues/{NEW}" and migrate.sealed_link(conn, b) is None


def test_auto_pending_holds_on_permanent_4xx_and_notifies_once(conn, monkeypatch):
    iid, _ = _offline_team_issue(conn, monkeypatch)
    sent = _notes(monkeypatch)
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 422, {"error": "unknown_person",
                                                                         "message": "서버에 없는 사람"})
    assert teampromote.auto_pending(conn) == 0
    (pend,) = _pending(conn)
    assert pend["state"] == "held" and "unknown_person" in pend["error"]
    assert [k for k, _t in sent] == ["team"]
    assert teampromote.auto_pending(conn) == 0                                         # 막힌 줄은 다시 안 보낸다
    assert len(api.calls) == 1 and len(sent) == 1
    assert teamsync.can_talk(conn)                                                     # 4xx 는 끊김이 아니다


@pytest.mark.parametrize("code", [0, 503])
def test_auto_pending_keeps_wait_on_net_or_5xx(conn, monkeypatch, code):
    iid, _ = _offline_team_issue(conn, monkeypatch)
    sent = _notes(monkeypatch)
    team_fixture.FakeApi(monkeypatch).on("POST", "/issues", code, {"error": "net" if code == 0 else "db_busy"})
    assert teampromote.auto_pending(conn) == 0
    (pend,) = _pending(conn)
    assert pend["state"] == "wait" and sent == []
    assert not teamsync.can_talk(conn)                                                  # 끊김 표시 — 다음 바퀴에


def test_auto_pending_waits_for_live_session(conn, monkeypatch):
    import sessguard
    iid, _ = _offline_team_issue(conn, monkeypatch)
    api = team_fixture.FakeApi(monkeypatch)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [{"bg": "b1", "sid": "s1", "status": "busy"}])
    monkeypatch.setattr(sessguard, "live_bound", lambda c, i, rows: [{"bg": "b1"}] if i == iid else [])
    assert teampromote.auto_pending(conn) == 0 and api.calls == []

    def broken(*a, **k):
        raise sessguard.RegistryError("못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", broken)
    assert teampromote.auto_pending(conn) == 0 and api.calls == []
    assert _pending(conn)[0]["state"] == "wait"


def test_run_cycle_raises_pending(conn, monkeypatch):
    iid, _ = _offline_team_issue(conn, monkeypatch)
    teamsync.set_setting(conn, "team.last_pull", "2999-01-01T00:00:00")                  # 받기는 쉰다
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(title="끊긴 팀 일",
                                                                                              size="S")})
    api.on("GET", "/changes", 200, {"changes": [], "next": 0, "more": False, "head": 0, "epoch": "e0"})
    teamsync.run_cycle(conn)
    assert migrate.sealed_link(conn, iid) == f"/issues/{NEW}"


def test_edit_op_id_follows_the_edit_body(conn, monkeypatch):
    """고치기 `op_id` 는 본문 지문을 단다 — 같은 본문은 같은 `op_id`(다시 보내기가 `replayed`), 끊긴 사이 옛 이슈가 또
    바뀌면 새 `op_id`(409 `op_conflict` 로 영영 막히지 않는다)."""
    import hashlib
    iid, _pend = _offline_team_issue(conn, monkeypatch)
    tracker.update(conn, iid, prio="high")
    lid = tracker.add_log(conn, iid, "한 줄")
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(title="끊긴 팀 일",
                                                                                              size="S")})
    api.on("POST", f"/issues/{NEW}", 200, {"issue": _server_issue(title="끊긴 팀 일", size="S", prio="high"),
                                           "fields": ["prio"]})
    api.on("POST", f"/issues/{NEW}/logs", 0, {"error": "net"})
    with pytest.raises(teampromote.TeamPromoteBroken):
        teampromote.promote(conn, iid)                                   # 고치기는 갔고 로그에서 끊겼다
    first = json.loads(api.calls[1][2])
    probe = dict(first, op_id="")
    mark = hashlib.sha256(json.dumps(probe, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()[:8]
    assert first["op_id"] == f"pcA0001-p{iid}-edit-{NEW}-{mark}"
    assert len(first["op_id"]) <= 64

    def resend(prio):
        tracker.update(conn, iid, prio=prio)
        teamsync.mark_up(conn)
        a = team_fixture.FakeApi(monkeypatch)
        a.on("POST", f"/issues/{NEW}", 200, {"issue": _server_issue(title="끊긴 팀 일", size="S", prio=prio),
                                             "fields": ["prio"]})
        a.on("POST", f"/issues/{NEW}/logs", 0, {"error": "net"})
        with pytest.raises(teampromote.TeamPromoteBroken):
            teampromote.promote(conn, iid)
        return json.loads(a.calls[0][2])
    assert resend("high")["op_id"] == first["op_id"]                    # 같은 본문 — 같은 op_id
    changed = resend("low")
    assert changed["op_id"] != first["op_id"] and changed["fields"] == {"prio": "low"}
    assert lid


def test_promote_of_sealed_issue_sends_nothing(conn, monkeypatch):
    iid, _pend = _offline_team_issue(conn, monkeypatch)
    migrate.seal_one(conn, iid, NEW, f"/issues/{NEW}")                   # 다른 스레드가 먼저 올리고 봉했다
    api = team_fixture.FakeApi(monkeypatch)
    assert teampromote.promote(conn, iid) == NEW
    assert api.calls == [] and _pending(conn) == []
    assert teampromote.auto_pending(conn) == 0
    assert teampromote.promote_now(conn, iid) == NEW                     # 봉한 번호로 띄운다(옛 번호가 아니라)
    assert api.calls == []


def test_auto_pending_on_stale_snapshot_does_not_create_again(conn, monkeypatch):
    """`auto_pending` 이 줄을 읽은 뒤 다른 스레드(`promote_now`)가 올리고 줄을 지웠어도 만들기를 다시 보내지 않는다."""
    iid, _pend = _offline_team_issue(conn, monkeypatch)
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(title="끊긴 팀 일",
                                                                                              size="S")})
    real_ready = teampromote._ready
    done = []

    def ready_then_other_thread(c, i, rows):
        ok = real_ready(c, i, rows)
        if not done:
            done.append(i)
            other = tracker.connect()
            try:
                assert teampromote.promote_now(other, i) == NEW           # 그 사이 요청 스레드가 올렸다
            finally:
                other.close()
        return ok
    monkeypatch.setattr(teampromote, "_ready", ready_then_other_thread)
    teampromote.auto_pending(conn)                                        # 봉한 것을 보고 요청 없이 끝난다
    assert [c[1] for c in api.calls] == ["/issues"]                       # 만들기는 한 번
    assert _pending(conn) == [] and migrate.sealed_link(conn, iid) == f"/issues/{NEW}"


def test_two_promotes_from_two_threads_create_once(conn, monkeypatch):
    import threading
    import time as _time
    iid, _pend = _offline_team_issue(conn, monkeypatch)
    api = team_fixture.FakeApi(monkeypatch)
    real = api._call

    def slow(*a, **kw):
        _time.sleep(0.2)                                                   # 두 스레드가 겹치게
        return real(*a, **kw)
    api.on("POST", "/issues", 201, {"issue": _server_issue(title="끊긴 팀 일", size="S")})
    import teamapi
    monkeypatch.setattr(teamapi, "call", slow)
    out, errs = [], []

    def run():
        c = tracker.connect()
        try:
            out.append(teampromote.promote(c, iid))
        except Exception as e:  # noqa: BLE001
            errs.append(e)
        finally:
            c.close()
    ts = [threading.Thread(target=run) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    assert errs == [] and out == [NEW, NEW]
    assert [c[1] for c in api.calls] == ["/issues"]


# ── 맡길 거리 묶음 발사 ───────────────────────────────────────────────

def _bundle(conn, tags="repo:edge"):
    import delegate_model as dm
    ids = [tracker.create(conn, f"원래 {i}", size="S") for i in range(2)]
    bid = tracker.create(conn, "머리 2건 묶음", kind="idea", tags=f"{tags},{dm.BUNDLE_TAG}".strip(","),
                         body="".join(f"- #{i} 원래\n" for i in ids), owner="claude", src=("web", "맡길 거리 묶음"))
    return bid, ids


def _deps_on(conn, dep):
    return {r[0] for r in conn.execute("SELECT issue_id FROM issue_dep WHERE dep_id=?", (dep,))}


def test_team_bundle_promotes_before_launch(conn, monkeypatch):
    import delegate_view as dv
    _repo(conn, "edge")
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(title="머리 2건 묶음")})
    seqs = _launch_world(monkeypatch)
    bid, ids = _bundle(conn)
    code, _html, loc = dv._launch_bundle(bid, ids, {"token": ["T"]})
    assert loc == f"/delegate?bundled={NEW}", (code, _html)
    assert len(seqs) == 1 and seqs[0].startswith(f"i{NEW}x")              # 새 팀 번호로 띄웠다
    assert json.loads([c for c in api.calls if c[1] == "/issues"][0][2])["promoted_from"] == bid
    assert _deps_on(conn, NEW) == set(ids) and _deps_on(conn, bid) == set()  # 원래 이슈는 새 번호를 기다린다
    assert migrate.sealed_link(conn, bid) == f"/issues/{NEW}" and _pending(conn) == []


def test_team_bundle_offline_launches_old_number_and_keeps_pending(conn, monkeypatch):
    import delegate_view as dv
    _repo(conn, "edge")
    team_fixture.FakeApi(monkeypatch)
    seqs = _launch_world(monkeypatch)
    bid, ids = _bundle(conn)
    code, _html, loc = dv._launch_bundle(bid, ids, {"token": ["T"]})
    assert loc == f"/delegate?bundled={bid}", (code, _html)
    assert seqs[0].startswith(f"i{bid}x") and tracker.get(conn, bid)["kind"] == "normal"
    assert _deps_on(conn, bid) == set(ids)
    (pend,) = _pending(conn)
    assert pend["issue_id"] == bid and pend["state"] == "wait"


def test_team_bundle_launch_failure_still_links(conn, monkeypatch):
    """승격은 되돌릴 수 없다 — 발사가 실패해도 묶음 이슈에 원래 이슈를 걸고 그 이슈에서 띄우라고 말한다."""
    import delegate_view as dv
    _repo(conn, "edge")
    team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(title="머리 2건 묶음")})
    monkeypatch.setattr(issues, "handle_session_launch",
                        lambda iid, form, **kw: (200, '<div class="alert"><b>발사 실패</b>rc=1</div>', ""))
    bid, ids = _bundle(conn)
    code, html, loc = dv._launch_bundle(bid, ids, {"token": ["T"]})
    assert loc == "" and f"#{NEW}" in html and "다시 맡기지" in html
    assert _deps_on(conn, NEW) == set(ids)


def test_personal_bundle_keeps_launch_then_promote(conn, monkeypatch):
    import delegate_view as dv
    api = team_fixture.FakeApi(monkeypatch)
    seqs = _launch_world(monkeypatch)
    bid, ids = _bundle(conn, tags="")
    code, _html, loc = dv._launch_bundle(bid, ids, {"token": ["T"]})
    assert loc == f"/delegate?bundled={bid}" and seqs[0].startswith(f"i{bid}x")
    assert api.calls == [] and _pending(conn) == [] and _deps_on(conn, bid) == set(ids)
