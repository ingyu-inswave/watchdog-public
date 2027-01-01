"""보내기·접기·얼리기·바꿔 달기(이슈 #2294 판 C 작업 4, spec 3.4·3.5·10) — `FakeApi` 로 요청 꼴을 재고, 응답 뒤 로컬
사본이 서버 번호로 바뀌는지 본다. 끊김 바탕 함수(`teamsync` 의 미루기·거절·다시 받기 표시)의 시험도 주인인 여기 둔다."""
import datetime
import json
import os
import time

import pytest

import batch
import issue_file
import issue_report
import migrate
import notify
import phoneanswer
import team_fixture
import teamapi
import teamapply
import teampush
import teamschema
import teamsync
import tracker

TEAM = 150
TS = "%Y-%m-%dT%H:%M:%S"
T0 = datetime.datetime(2026, 12, 5, 10, 0, 0)


def _at(sec=0):
    return (T0 + datetime.timedelta(seconds=sec)).strftime(TS)


@pytest.fixture
def conn(monkeypatch):
    # 이 파일은 보낼 칸에 선 임시 행의 보내기를 잰다 — 리포트·첨부·결정의 서버 먼저(작업 6c)는 끄고 지금처럼 임시
    # 행부터 만든다(서버 먼저의 시험은 test_team_remote_rows.py).
    monkeypatch.setattr(tracker, "teamsync_for_issue", lambda _conn, _iid: None)
    c = tracker.connect()
    team_fixture.joined(c)
    team_fixture.team_issue(c, TEAM, title="팀", assignee="alice", size="S")
    yield c
    c.close()


@pytest.fixture
def notes(monkeypatch):
    got = []

    def fake(kind, title, **kw):
        got.append((kind, title, kw))
        return True, ""

    monkeypatch.setattr(notify, "emit_detail", fake)
    return got


def _x(conn, sql, *args):
    cur = conn.execute(sql, args)
    conn.commit()
    return cur


def _outbox(conn, **where):
    sql = "SELECT * FROM sync_outbox"
    if where:
        sql += " WHERE " + " AND ".join(f"{k}=?" for k in where)
    return [dict(r) for r in conn.execute(sql + " ORDER BY id", tuple(where.values()))]


def _ctx(conn):
    return teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me=teamsync.login(conn),
                         after=[])


def _server(conn, fn, *rows):
    """서버에서 받은 것처럼 넣는다(보낼 칸 0줄)."""
    with teamschema.applying(conn, "t"):
        for r in rows:
            fn(conn, r, _ctx(conn))


def _issue_data(iid=TEAM, **kw):
    base = {"id": iid, "title": "팀", "body": "", "state": "open", "prio": "normal", "kind": "normal",
            "size": "S", "tags": "", "due": None, "end_kind": "", "owner": "", "launch_model": "",
            "launch_effort": "", "parent_id": None, "assignee": "alice", "created_login": "bob", "closed_login": "",
            "created": _at(), "updated": _at(), "done_at": None, "src_kind": "web", "src_detail": "", "sync_seq": 3}
    return base | kw


def _decision_data(did, seq=1, iid=TEAM, **kw):
    base = {"id": did, "issue_id": iid, "seq": seq, "log_id": None, "title": "고를 것", "body": "본문",
            "options": ["가", "나"], "default_opt": None, "default_note": "", "step": "", "state": "open",
            "answer": "", "answer_opt": None, "answered_at": None, "answered_by": None, "answered_login": "",
            "created": _at(), "carried_from": None, "carried_to": None}
    return base | kw


def _log_data(lid, text, iid=TEAM, **kw):
    return {"id": lid, "issue_id": iid, "at": _at(), "text": text, "by": "alice", "src_kind": "direct",
            "src_detail": ""} | kw


def _report_data(rid, iid=TEAM, **kw):
    return {"id": rid, "issue_id": iid, "title": "리포트", "bytes": 10, "created": _at(), "verdict": "",
            "commit_sha": "", "no_change_reason": "", "sha256": f"h{rid}", "bundle_files": 0,
            "bundle_bytes": 0} | kw


def _file_data(fid, iid=TEAM, **kw):
    return {"id": fid, "issue_id": iid, "name": "a.txt", "bytes": 3, "created": _at(), "note": "",
            "evidence": 0, "sha256": f"f{fid}"} | kw


def _todo_data(tid, rid, iid=TEAM, **kw):
    return {"id": tid, "issue_id": iid, "report_id": rid, "label": "", "text": f"할 일 {tid}", "created": _at(),
            "done_at": None, "done_login": ""} | kw


def _temp_decision(conn, seq=1001, **kw):
    """임시 결정 한 건(개인 번호대 id, 주소 1001~) — 트리거가 `decision` 줄을 세운다."""
    row = {"issue_id": TEAM, "seq": seq, "title": "고를 것", "body": "본문", "options": json.dumps(["가", "나"]),
           "state": "open", "created": _at()} | kw
    cur = _x(conn, f"INSERT INTO issue_decision({', '.join(row)}) VALUES({', '.join('?' for _ in row)})",
             *row.values())
    return cur.lastrowid


def _body(call):
    return json.loads(call[2].decode("utf-8"))


def _paths(api):
    return [(c[0], c[1]) for c in api.calls]


# ── 요청 꼴 ───────────────────────────────────────────────────────────

def _setup_issue(conn, api):
    _x(conn, "UPDATE issue SET prio='high' WHERE id=?", TEAM)
    api.on("POST", f"/issues/{TEAM}", 200, {"issue": _issue_data(prio="high"), "fields": ["prio"]})
    return "POST", f"/issues/{TEAM}", {"op_id", "fields", "src"}, "sync"


def _setup_log(conn, api):
    tracker.add_log(conn, TEAM, "보통 로그", src=("cli", "x"))
    api.on("POST", f"/issues/{TEAM}/logs", 201, {"log": _log_data(501, "보통 로그", src_kind="cli", src_detail="x")})
    return "POST", f"/issues/{TEAM}/logs", {"op_id", "text", "at", "src"}, "cli"


def _setup_decision(conn, api):
    _temp_decision(conn)
    api.on("POST", f"/issues/{TEAM}/decisions", 201, {"decision": _decision_data(301), "log": None})
    return "POST", f"/issues/{TEAM}/decisions", {"op_id", "title", "body", "options", "default_opt",
                                                 "default_note", "step", "at", "src"}, "sync"


def _setup_answer(conn, api):
    _server(conn, teamapply.apply_decision_row, _decision_data(302, seq=2))
    _x(conn, "UPDATE issue_decision SET state='answered', answer='가', answer_opt=0, answered_at=?,"
             " answered_by='user' WHERE id=302", _at())
    api.on("POST", f"/issues/{TEAM}/decisions/2/answer", 200,
           {"decision": _decision_data(302, seq=2, state="answered", answer="가", answer_opt=0,
                                       answered_by="user", answered_login="alice")})
    return "POST", f"/issues/{TEAM}/decisions/2/answer", {"op_id", "answer", "answer_opt", "answered_by", "at",
                                                          "src"}, "sync"


def _setup_state(conn, api):
    _server(conn, teamapply.apply_decision_row, _decision_data(302, seq=2))
    _x(conn, "UPDATE issue_decision SET state='expired' WHERE id=302")
    api.on("POST", f"/issues/{TEAM}/decisions/2", 200, {"decision": _decision_data(302, seq=2, state="expired")})
    return "POST", f"/issues/{TEAM}/decisions/2", {"op_id", "state", "src"}, "sync"


def _setup_report(conn, api):
    issue_report.save(conn, TEAM, "리포트", b"<html>r</html>")
    api.on("POST", f"/issues/{TEAM}/reports", 201, {"report": _report_data(401), "todos": []})
    return "POST", f"/issues/{TEAM}/reports", {"op_id", "title", "commit_sha", "no_change_reason", "at"}, None


def _setup_file(conn, api):
    issue_file.save(conn, TEAM, "a.txt", b"abc", "메모")
    api.on("POST", f"/issues/{TEAM}/files", 201, {"file": _file_data(402, note="메모")})
    return "POST", f"/issues/{TEAM}/files", {"op_id", "name", "note", "evidence", "at"}, None


def _setup_file_meta(conn, api):
    _server(conn, teamapply.apply_file_meta, _file_data(402))
    _x(conn, "UPDATE issue_file SET note='새 설명' WHERE id=402")
    api.on("POST", f"/issues/{TEAM}/files/402/note", 200, {"file": _file_data(402, note="새 설명")})
    return "POST", f"/issues/{TEAM}/files/402/note", {"op_id", "note", "evidence", "src"}, "sync"


def _setup_todo(conn, api):
    _server(conn, teamapply.apply_report_meta, _report_data(401))
    _server(conn, teamapply.apply_todo_row, _todo_data(403, 401))
    _x(conn, "UPDATE human_todo SET done_at=? WHERE id=403", _at())
    api.on("POST", "/todos/403", 200, {"todo": _todo_data(403, 401, done_at=_at(), done_login="alice")})
    return "POST", "/todos/403", {"op_id", "done", "src"}, "sync"


def _setup_commit(conn, api):
    _x(conn, "INSERT INTO repo(key, github, base, team, created, updated) VALUES('edge', 'Org/Edge', 'develop', 1,"
             " ?, ?)", _at(), _at())
    _x(conn, "INSERT INTO issue_commit(issue_id, sha, subject, at, gh_repo, recorded)"
             " VALUES(?, ?, '고침', ?, 'org/edge', ?)", TEAM, "a" * 40, _at(), _at())
    api.on("POST", f"/issues/{TEAM}/commits", 201,
           {"commit": {"id": 601, "issue_id": TEAM, "sha": "a" * 40, "subject": "고침", "at": _at(), "branch": "",
                       "source": "", "gh_repo": "org/edge", "recorded": _at()}})
    return "POST", f"/issues/{TEAM}/commits", {"op_id", "sha", "subject", "at", "branch", "source", "gh_repo",
                                               "src"}, "sync"


def _setup_projects(conn, api):
    _x(conn, "INSERT INTO project(key, name, created, updated, team) VALUES('tp', '팀 프로젝트', ?, ?, 1)",
       _at(), _at())
    _x(conn, "INSERT INTO project(key, name, created, updated) VALUES('mine', '내 것', ?, ?)", _at(), _at())
    for key in ("tp", "mine"):
        _x(conn, "INSERT INTO issue_project(issue_id, project_id) SELECT ?, id FROM project WHERE key=?", TEAM, key)
    api.on("POST", f"/issues/{TEAM}/projects", 200, {"projects": ["tp"]})
    return "POST", f"/issues/{TEAM}/projects", {"op_id", "projects", "src"}, "sync"


def _setup_deps(conn, api):
    team_fixture.team_issue(conn, TEAM + 1, size="S")
    _x(conn, "INSERT INTO issue_dep(issue_id, dep_id, created, proposed) VALUES(?, ?, ?, 0)", TEAM, TEAM + 1, _at())
    api.on("POST", f"/issues/{TEAM}/deps", 200, {"deps": [TEAM + 1]})
    return "POST", f"/issues/{TEAM}/deps", {"op_id", "deps", "src"}, "sync"


SETUPS = {"issue": _setup_issue, "log": _setup_log, "decision": _setup_decision, "decision_answer": _setup_answer,
          "decision_state": _setup_state, "report": _setup_report, "file": _setup_file,
          "file_meta": _setup_file_meta, "todo": _setup_todo, "commit": _setup_commit,
          "issue_projects": _setup_projects, "issue_deps": _setup_deps}


@pytest.mark.parametrize("entity", sorted(SETUPS))
def test_request_shape_per_entity(conn, monkeypatch, entity):
    api = team_fixture.FakeApi(monkeypatch)
    method, path, keys, src = SETUPS[entity](conn, api)
    lines = _outbox(conn, state="pending")
    assert {ln["entity"] for ln in lines} == {entity}            # 프로젝트 연결 둘은 줄 둘 — 하나로 접는다
    assert teampush.push_once(conn) == 1
    assert len(api.calls) == 1
    m, p, payload, query, headers, timeout = api.calls[0]
    assert (m, p) == (method, path)
    assert headers["X-Watchdog-Epoch"] == "e0"
    op = f"pcA0001-{entity}-{lines[0]['id']}"
    if entity in ("report", "file"):
        assert set(query) == keys and query["op_id"] == op
        assert timeout == teamsync.BLOB_TIMEOUT
    else:
        body = _body(api.calls[0])
        assert set(body) == keys and body["op_id"] == op
        assert body["src"] == {"kind": src, "detail": "x" if src == "cli" else ""}
        assert timeout == teamsync.JSON_TIMEOUT
    assert [ln["state"] for ln in _outbox(conn) if ln["id"] == lines[0]["id"]] == ["done"]
    if entity == "issue_projects":
        assert _body(api.calls[0])["projects"] == ["tp"]      # 개인 프로젝트 연결은 보내지 않는다
    if entity == "todo":
        assert _body(api.calls[0])["done"] is True


def test_report_bytes_and_bundle_tar(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    rid = issue_report.save_with_bundle(conn, TEAM, "묶음", b'<a href="bundle:s.css">s</a>', {"s.css": b"x{}"})
    api.on("POST", f"/issues/{TEAM}/reports", 201, {"report": _report_data(401), "todos": []})
    teampush.push_once(conn)
    _m, _p, data, query, _h, _t = api.calls[0]
    html, files = issue_report.unpack_upload(data)
    assert (html, files) == (b'<a href="bundle:s.css">s</a>', {"s.css": b"x{}"})
    assert query["title"] == "묶음"
    assert not os.path.exists(issue_report.bundle_dir(TEAM, rid))
    assert os.path.isfile(os.path.join(issue_report.bundle_dir(TEAM, 401), "s.css"))


# ── 접기·얼리기 ───────────────────────────────────────────────────────

def test_issue_fold_sends_current_values_once(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    for sql in ("UPDATE issue SET title='하나' WHERE id=?", "UPDATE issue SET title='둘' WHERE id=?",
                "UPDATE issue SET prio='high' WHERE id=?"):
        _x(conn, sql, TEAM)
    api.on("POST", f"/issues/{TEAM}", 200, {"issue": _issue_data(title="둘", prio="high"),
                                            "fields": ["title", "prio"]})
    assert teampush.push_once(conn) == 1
    assert len(api.calls) == 1
    assert _body(api.calls[0])["fields"] == {"title": "둘", "prio": "high"}
    assert {ln["state"] for ln in _outbox(conn)} == {"done"}


def test_frozen_body_resent_on_lost_response(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _x(conn, "UPDATE issue SET title='처음' WHERE id=?", TEAM)
    api.on("POST", f"/issues/{TEAM}", 0, {"error": "net", "message": "끊김"})
    api.on("POST", f"/issues/{TEAM}", 200, {"issue": _issue_data(title="처음"), "fields": ["title"]})
    api.on("POST", f"/issues/{TEAM}", 200, {"issue": _issue_data(title="처음", due="2026-12-31"),
                                            "fields": ["due"]})
    assert teampush.push_once(conn, now=T0) == 0
    _x(conn, "UPDATE issue SET due='2026-12-31' WHERE id=?", TEAM)
    teamsync.mark_up(conn)
    assert teampush.push_once(conn, now=T0 + datetime.timedelta(seconds=10)) == 1
    assert api.calls[1][2] == api.calls[0][2]                       # 같은 바이트
    assert _body(api.calls[1])["fields"] == {"title": "처음"}
    assert teampush.push_once(conn, now=T0 + datetime.timedelta(seconds=11)) == 1
    third = _body(api.calls[2])
    assert third["fields"] == {"due": "2026-12-31"} and third["op_id"] != _body(api.calls[0])["op_id"]
    assert {ln["state"] for ln in _outbox(conn)} == {"done"}


def test_personal_parent_sent_as_null(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    mine = tracker.create(conn, "개인 부모", size="S")
    assert mine > 20_000
    _x(conn, "UPDATE issue SET parent_id=? WHERE id=?", mine, TEAM)
    api.on("POST", f"/issues/{TEAM}", 200, {"issue": _issue_data(), "fields": []})
    teampush.push_once(conn)
    assert _body(api.calls[0])["fields"] == {"parent_id": None}
    assert tracker.get(conn, TEAM)["parent_id"] == mine               # 로컬 연결은 둔다


# ── 결정 로그 붙들기(F3) ──────────────────────────────────────────────

def test_decision_log_held_then_folded(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    text = f"{tracker.DECISION_PREFIX} 무엇을 고를까"
    lid = tracker.add_log(conn, TEAM, text)
    at = datetime.datetime.strptime(_outbox(conn)[0]["at"], TS)
    assert teampush.push_once(conn, now=at + datetime.timedelta(seconds=9)) == 0
    assert api.calls == []
    did = _temp_decision(conn, log_id=lid)
    api.on("POST", f"/issues/{TEAM}/decisions", 201,
           {"decision": _decision_data(301, log_id=501), "log": _log_data(501, text)})
    assert teampush.push_once(conn, now=at + datetime.timedelta(seconds=9)) == 1
    assert _paths(api) == [("POST", f"/issues/{TEAM}/decisions")]
    body = _body(api.calls[0])
    assert body["log_text"] == text and "log_id" not in body
    assert [r["id"] for r in conn.execute("SELECT id FROM issue_log WHERE issue_id=?", (TEAM,))] == [501]
    d = conn.execute("SELECT * FROM issue_decision WHERE issue_id=?", (TEAM,)).fetchall()
    assert [(r["id"], r["seq"], r["log_id"]) for r in d] == [(301, 1, 501)]
    assert tracker.get_decision(conn, did) is None
    assert not _outbox(conn, state="pending") and not _outbox(conn, state="sending")


def test_decision_log_pushed_later_carries_src_and_takes_server_row(conn, monkeypatch):
    """끊긴 동안 생긴 결정이 나중에 보내질 때도 `log_text` 로그의 출처를 `src` 로 싣고, 바꿔 단 로컬 로그는 서버 행의
    `at`·출처를 받는다(작업 12 고침)."""
    api = team_fixture.FakeApi(monkeypatch)
    text = f"{tracker.DECISION_PREFIX} 무엇을 고를까"
    lid = tracker.add_log(conn, TEAM, text, src=("cli", "issue"))
    at = datetime.datetime.strptime(_outbox(conn)[0]["at"], TS)
    _temp_decision(conn, log_id=lid)
    api.on("POST", f"/issues/{TEAM}/decisions", 201,
           {"decision": _decision_data(301, log_id=501),
            "log": _log_data(501, text, at="2026-12-05T09:59:59", src_kind="cli", src_detail="issue")})
    assert teampush.push_once(conn, now=at + datetime.timedelta(seconds=9)) == 1
    assert _body(api.calls[0])["src"] == {"kind": "cli", "detail": "issue"}
    got = conn.execute("SELECT at, src_kind, src_detail FROM issue_log WHERE id=501").fetchone()
    assert tuple(got) == ("2026-12-05T09:59:59", "cli", "issue")


def test_decision_with_server_log_sends_log_id(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _server(conn, teamapply.apply_log_row, _log_data(501, "[결정 필요] 서버 줄"))
    _temp_decision(conn, log_id=501)
    api.on("POST", f"/issues/{TEAM}/decisions", 201, {"decision": _decision_data(301, log_id=501), "log": None})
    teampush.push_once(conn)
    body = _body(api.calls[0])
    assert body["log_id"] == 501 and "log_text" not in body


def test_decision_log_sent_plain_after_10s(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    tracker.add_log(conn, TEAM, f"{tracker.DECISION_PREFIX} 결정이 안 생겼다")
    at = datetime.datetime.strptime(_outbox(conn)[0]["at"], TS)
    api.on("POST", f"/issues/{TEAM}/logs", 201, {"log": _log_data(501, "x")})
    assert teampush.push_once(conn, now=at + datetime.timedelta(seconds=11)) == 1
    assert _paths(api) == [("POST", f"/issues/{TEAM}/logs")]


def test_decision_log_not_held_after_decision_line_dropped(conn, monkeypatch, notes):
    """결함 4(판 5) — 결정 줄이 막혔다가 「버리고 서버 것으로 맞추기」로 `dropped` 가 되면 로컬 임시 결정은 남아도
    `[결정 필요]` 로그 줄은 붙들리지 않고 혼자 간다. 붙들리면 보낼 것이 0 이 안 돼 `leave --purge` 가 막힌다."""
    api = team_fixture.FakeApi(monkeypatch)
    text = f"{tracker.DECISION_PREFIX} 무엇을 고를까"
    lid = tracker.add_log(conn, TEAM, text)
    at = datetime.datetime.strptime(_outbox(conn)[0]["at"], TS)
    _temp_decision(conn, log_id=lid)
    api.on("POST", f"/issues/{TEAM}/decisions", 422, {"error": "rejected", "message": "싫다"})
    assert teampush.push_once(conn, now=at + datetime.timedelta(seconds=1)) == 0
    dec = _outbox(conn, entity="decision")[0]
    assert dec["state"] == "held"
    api.on("GET", f"/issues/{TEAM}", 200, {"issue": _issue_data(), "logs": [], "decisions": [], "reports": [],
                                           "files": [], "todos": [], "commits": [], "projects": [], "deps": [],
                                           "seq": 3})
    assert teampush.drop_and_refetch(conn, dec["id"]) is True
    assert conn.execute("SELECT 1 FROM issue_decision WHERE log_id=?", (lid,)).fetchone()   # 임시 결정은 남는다
    api.on("POST", f"/issues/{TEAM}/logs", 201, {"log": _log_data(501, text)})
    assert teampush.push_once(conn, now=at + datetime.timedelta(seconds=11)) == 1
    assert _paths(api)[-1] == ("POST", f"/issues/{TEAM}/logs")
    assert not _outbox(conn, state="pending") and not _outbox(conn, state="sending")


def test_decision_log_still_held_while_decision_line_live(conn, monkeypatch):
    """결함 4 반대쪽 — 결정 줄이 아직 살아 있으면(`pending`) 10초가 지나도 로그 줄은 붙든다(결정이 접어 간다)."""
    team_fixture.FakeApi(monkeypatch)
    lid = tracker.add_log(conn, TEAM, f"{tracker.DECISION_PREFIX} 무엇을 고를까")
    at = datetime.datetime.strptime(_outbox(conn)[0]["at"], TS)
    _temp_decision(conn, log_id=lid)
    log_line = _outbox(conn, entity="log")[0]
    assert teampush._decision_log_waiting(conn, log_line, at + datetime.timedelta(seconds=60)) is True


# ── 답 경합(409) ──────────────────────────────────────────────────────

@pytest.fixture
def bob():
    c = tracker.connect()
    team_fixture.joined(c, login="bob")
    team_fixture.team_issue(c, TEAM, title="팀", assignee="bob", size="S")
    yield c
    c.close()


def _race(conn, monkeypatch, notes, code_err, server_row):
    api = team_fixture.FakeApi(monkeypatch)
    _server(conn, teamapply.apply_decision_row, _decision_data(302, seq=2))
    _x(conn, "UPDATE issue_decision SET state='answered', answer='가', answer_opt=0, answered_at=?,"
             " answered_by='user' WHERE id=302", _at())
    api.on("POST", f"/issues/{TEAM}/decisions/2/answer", 409,
           {"error": code_err, "message": "먼저", "decision": server_row})
    assert teampush.push_once(conn) == 1
    return api


def _race_checks(conn, notes):
    assert len(notes) == 1 and notes[0][0] == "team" and "내 답이 늦어" in notes[0][1]
    logs = [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (TEAM,))]
    assert logs == ["답 경합: bob 의 답 가 은 늦어 버려졌다"]
    pend = _outbox(conn, state="pending")
    assert [(ln["entity"]) for ln in pend] == ["log"]
    assert [ln["state"] for ln in _outbox(conn, entity="decision_answer")] == ["done"]


def test_409_already_answered_overwrites_notifies_logs(bob, monkeypatch, notes):
    won = _decision_data(302, seq=2, state="answered", answer="나", answer_opt=1, answered_by="user",
                         answered_login="carol", answered_at=_at(1))
    _race(bob, monkeypatch, notes, "already_answered", won)
    r = tracker.get_decision(bob, 302)
    assert (r["state"], r["answer"], r["answer_opt"], r["answered_login"]) == ("answered", "나", 1, "carol")
    _race_checks(bob, notes)


def test_409_not_open(bob, monkeypatch, notes):
    _race(bob, monkeypatch, notes, "not_open", _decision_data(302, seq=2, state="expired"))
    r = tracker.get_decision(bob, 302)
    assert (r["state"], r["answer"]) == ("expired", "")
    _race_checks(bob, notes)


def test_409_same_answer_is_quiet(bob, monkeypatch, notes):
    same = _decision_data(302, seq=2, state="answered", answer="가", answer_opt=0, answered_by="user",
                          answered_login="bob")
    _race(bob, monkeypatch, notes, "already_answered", same)
    assert notes == []
    assert not bob.execute("SELECT 1 FROM issue_log WHERE issue_id=?", (TEAM,)).fetchone()


# ── 막힌 줄 ───────────────────────────────────────────────────────────

def test_held_blocks_only_dependents(conn, monkeypatch, notes):
    api = team_fixture.FakeApi(monkeypatch)
    fid = issue_file.save(conn, TEAM, "a.txt", b"abc")
    _x(conn, "UPDATE issue_file SET note='새' WHERE id=?", fid)
    tracker.add_log(conn, TEAM, "보통 로그")
    api.on("POST", f"/issues/{TEAM}/files", 422, {"error": "rejected", "message": "싫다"})
    api.on("POST", f"/issues/{TEAM}/logs", 201, {"log": _log_data(501, "보통 로그")})
    assert teampush.push_once(conn) == 1
    assert _paths(api) == [("POST", f"/issues/{TEAM}/files"), ("POST", f"/issues/{TEAM}/logs")]
    by = {ln["entity"]: ln for ln in _outbox(conn)}
    assert (by["file"]["state"], by["file"]["error"]) == ("held", "422 rejected 싫다")
    assert by["file_meta"]["state"] == "pending" and by["log"]["state"] == "done"
    assert len(notes) == 1 and notes[0][0] == "team"
    # 다음 회차도 막힌 줄에 기대는 줄은 안 간다
    teampush.push_once(conn)
    assert len(api.calls) == 2


def test_413_holds_only_that_row(conn, monkeypatch, notes):
    api = team_fixture.FakeApi(monkeypatch)
    _x(conn, "UPDATE issue SET body=? WHERE id=?", "가" * (1 << 20), TEAM)
    tracker.add_log(conn, TEAM, "다른 줄")
    api.on("POST", f"/issues/{TEAM}", 413, {"error": "too_large", "message": "크다", "limit": 1 << 20})
    api.on("POST", f"/issues/{TEAM}/logs", 201, {"log": _log_data(501, "다른 줄")})
    assert teampush.push_once(conn) == 1
    by = {ln["entity"]: ln for ln in _outbox(conn)}
    assert by["issue"]["state"] == "held" and by["issue"]["error"].startswith("413 too_large")
    assert by["log"]["state"] == "done"
    n = len(api.calls)
    teampush.push_once(conn)
    assert len(api.calls) == n                                     # 다시 보내기 고리에 들지 않는다


def test_held_issue_line_refetches_server_value(conn, monkeypatch, notes):
    api = team_fixture.FakeApi(monkeypatch)
    _x(conn, "UPDATE issue SET title='내 제목' WHERE id=?", TEAM)
    api.on("POST", f"/issues/{TEAM}", 422, {"error": "rejected", "message": "안 된다"})
    api.on("GET", f"/issues/{TEAM}", 200, {"issue": _issue_data(title="서버 제목"), "logs": [], "decisions": [],
                                           "reports": [], "files": [], "todos": [], "commits": [],
                                           "projects": [], "deps": [], "seq": 3})
    teampush.push_once(conn)
    assert tracker.get(conn, TEAM)["title"] == "서버 제목"
    assert [ln["state"] for ln in _outbox(conn)] == ["held"]


def test_retry_backoff_and_down_flag(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _x(conn, "UPDATE issue SET title='새' WHERE id=?", TEAM)
    assert teampush.push_once(conn, now=T0) == 0
    ln = _outbox(conn)[0]
    assert (ln["tries"], ln["next_try"], ln["state"]) == (1, _at(5), "sending")
    assert teamsync.setting(conn, "team.down_until") == _at(5)
    assert not teamsync.can_talk(conn, T0)
    teamsync.mark_up(conn)
    teampush.push_once(conn, now=T0 + datetime.timedelta(seconds=4))
    assert len(api.calls) == 1
    teampush.push_once(conn, now=T0 + datetime.timedelta(seconds=6))
    assert len(api.calls) == 2


def test_stop_returns_zero_and_sets_flag(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _x(conn, "UPDATE issue SET title='새' WHERE id=?", TEAM)
    tracker.add_log(conn, TEAM, "뒤 줄")
    api.on("POST", f"/issues/{TEAM}", 410, {"error": "epoch_changed", "message": "새 세대", "epoch": "e1"})
    assert teampush.push_once(conn) == 0
    assert teamsync.setting(conn, "team.resync") == "1" and teamsync.epoch(conn) == "e1"
    assert len(api.calls) == 1
    assert teampush.push_once(conn) == 0 and len(api.calls) == 1
    assert {ln["state"] for ln in _outbox(conn)} == {"sending", "pending"}


# ── 끊김 바탕 함수(teamsync) ──────────────────────────────────────────

def test_backoff_sequence(conn):
    waits, at = [], T0
    for _ in range(9):                                            # 미루기가 지날 때마다 또 실패한다
        waits.append(teamsync.mark_down(conn, now=at))
        last, at = at, teamsync.setting(conn, "team.down_until")
    assert waits[:5] == [5, 10, 20, 40, 80] and waits[8] == 300
    assert teamsync.setting(conn, "team.backoff") == "300"
    assert teamsync.setting(conn, "team.down_until") == teamsync.plus(last, 300)
    assert [teamsync.backoff_after(n) for n in (1, 2, 3, 6, 7, 30)] == [5, 10, 20, 160, 300, 300]
    teamsync.mark_up(conn)
    assert teamsync.mark_down(conn, now=T0) == 5


def test_failures_under_a_standing_mark_count_once(conn):
    """함께 받던 그림 여럿이 잇달아 실패해도 한 번으로 센다(이슈 #20110) — 서버가 말한 기다림이 더 길면 그때까지로 늘린다."""
    assert [teamsync.mark_down(conn, now=T0) for _ in range(4)] == [5] * 4
    assert (teamsync.setting(conn, "team.down_tries"), teamsync.setting(conn, "team.down_until")) == ("1", _at(5))
    teamsync.mark_down(conn, retry_after=60, now=T0)
    assert teamsync.mark_down(conn, retry_after=2, now=T0) == 60
    assert (teamsync.setting(conn, "team.down_tries"), teamsync.setting(conn, "team.down_until")) == ("1", _at(60))
    assert teamsync.mark_down(conn, now=_at(60)) == 10            # 지난 뒤의 실패는 다음 번이다


def test_503_retry_after(conn):
    assert teamsync.on_http_fail(conn, 503, {"error": "db_busy"}, {"retry-after": "17"}, now=T0) == "net"
    assert teamsync.setting(conn, "team.backoff") == "17"
    assert teamsync.setting(conn, "team.down_until") == _at(17)


@pytest.mark.parametrize("code,body,want,settings", [
    (0, {"error": "net"}, "net", {"team.down_until": _at(5)}),
    (500, {"error": "io_error"}, "net", {"team.down_until": _at(5)}),
    (503, {"error": "db_busy"}, "net", {"team.backoff": "5"}),
    (401, {"error": "bad_token"}, "refused", {"team.state": "refused", "team.recheck_at": _at(600)}),
    (426, {"error": "upgrade_required"}, "refused", {"team.state": "upgrade", "team.recheck_at": _at(600)}),
    (410, {"error": "epoch_changed", "epoch": "e9"}, "resync", {"team.epoch": "e9", "team.resync": "1"}),
    (409, {"error": "cursor_ahead", "head": 3}, "resync", {"team.resync": "1", "team.epoch": "e0"}),
    (409, {"error": "op_conflict"}, "http", {"team.resync": "", "team.down_until": ""}),
    (422, {"error": "rejected"}, "http", {"team.state": "", "team.down_until": ""}),
])
def test_on_http_fail_branches(conn, code, body, want, settings):
    assert teamsync.on_http_fail(conn, code, body, {}, now=T0) == want
    assert {k: teamsync.setting(conn, k) for k in settings} == settings


def test_can_talk_needs_join_and_ok(conn):
    assert teamsync.can_talk(conn, T0)
    teamsync.on_refused(conn, 401, now=T0)
    assert not teamsync.can_talk(conn, T0)
    other = tracker.connect(str(tracker.DB_PATH) + ".other")
    assert not teamsync.can_talk(other, T0)
    other.close()


def test_api_sends_json_bytes_verbatim(conn, monkeypatch):
    seen = {}

    def fake(method, path, *, json=None, data=None, ctype=None, query=None, headers=None, timeout=15):
        seen.update(method=method, path=path, json=json, data=data, ctype=ctype, headers=headers, timeout=timeout)
        return 200, {}, {}

    monkeypatch.setattr(teamapi, "call", fake)
    raw = b'{"op_id":"x","b":1}'
    teamsync.api(conn, "POST", "/issues/1", json_bytes=raw, timeout=5)
    assert seen["json"] is None and seen["data"] is raw
    assert seen["ctype"].startswith("application/json") and seen["headers"] == {"X-Watchdog-Epoch": "e0"}


# ── 바꿔 달기 ─────────────────────────────────────────────────────────

def _renumber(conn, fn, *args):
    with teamschema.applying(conn, "t"):
        post = fn(conn, *args)
    for f in post:
        f()


def test_hold_survives_renumber(conn, monkeypatch):
    """폰 알림에서 누른 답을 들고 있는 사이 결정이 서버 번호를 받는다 — 든 행이 새 번호로 가고 새 행에 저장한다(이슈 #20790)."""
    monkeypatch.setattr(batch, "resume_on_decision", lambda conn, iid, **kw: ("", ""))
    d1, due = _temp_decision(conn), time.time() + 10
    _x(conn, "INSERT INTO app_answer(did, phone_id, opt, once, due, state, created) VALUES(?, 1, 2, 'once-0001', ?, 'hold', ?)",
       d1, due, time.strftime(TS))
    _renumber(conn, teampush.renumber_decision, TEAM, d1, _decision_data(301))
    assert [r[0] for r in conn.execute("SELECT did FROM app_answer")] == [301]
    assert phoneanswer.waiting(conn, 301) is True
    assert phoneanswer.flush(now=due + 1) == 1
    assert tracker.get_decision(conn, 301)["answer_opt"] == 2


def test_renumber_log_decision_report_file(conn):
    lid = tracker.add_log(conn, TEAM, f"{tracker.DECISION_PREFIX} 고를 것")
    d1 = _temp_decision(conn, seq=1001, log_id=lid)
    d2 = _temp_decision(conn, seq=1002, carried_from=d1)
    _x(conn, "UPDATE issue_decision SET carried_to=? WHERE id=?", d2, d1)
    html = b'<meta name="dr-next" content="[[&quot;a&quot;,&quot;one&quot;]]"><a href="bundle:s.css">s</a>'
    rid = issue_report.save_with_bundle(conn, TEAM, "리포트", html, {"s.css": b"x{}"})
    fid = issue_file.save(conn, TEAM, "a.txt", b"abc")
    _x(conn, "INSERT INTO issue_session_chat(issue_id, sid, mid, mode, fids, created) VALUES(?, 's', 'm', 'q', ?, ?)",
       TEAM, f"{fid},7", _at())
    _x(conn, "INSERT INTO issue_session_chat(issue_id, sid, mid, mode, fids, created) VALUES(?, 's', 'm', 'q', ?, ?)",
       TEAM + 1, f"{fid}", _at())
    # 결정 → 로그(결정이 먼저 — 로그가 먼저면 서버 결정 행과 log_id 가 부딪힐 수 있다)
    _renumber(conn, teampush.renumber_decision, TEAM, d1, _decision_data(301, seq=1, log_id=501))
    _renumber(conn, teampush.renumber_log, TEAM, lid, _log_data(501, f"{tracker.DECISION_PREFIX} 고를 것"))
    _renumber(conn, teampush.renumber_decision, TEAM, d2, _decision_data(302, seq=2, carried_from=301))
    assert conn.execute("SELECT log_id, carried_to FROM issue_decision WHERE id=301").fetchone()[:] == (501, 302)
    assert conn.execute("SELECT carried_from FROM issue_decision WHERE id=302").fetchone()[0] == 301
    assert [r[0] for r in conn.execute("SELECT id FROM issue_log WHERE issue_id=?", (TEAM,))] == [501]
    assert conn.execute("SELECT 1 FROM search_journal WHERE tbl='log' AND rid=501").fetchone()
    assert tracker.decision_by_addr(conn, TEAM, 1001)["id"] == 301
    assert tracker.decision_by_addr(conn, TEAM, 1002)["id"] == 302
    assert tracker.decision_by_addr(conn, TEAM + 1, 1001) is None
    assert migrate.mapped_decision(conn, TEAM, 1001) == 1
    # 리포트
    tids = [r[0] for r in conn.execute("SELECT id FROM human_todo WHERE report_id=?", (rid,))]
    assert len(tids) == 1
    _renumber(conn, teampush.renumber_report, TEAM, rid,
              {"report": _report_data(401, bundle_files=1), "todos": [_todo_data(403, 401, text="one")]})
    assert [tuple(r) for r in conn.execute("SELECT id, report_id FROM human_todo")] == [(403, 401)]
    assert os.path.isfile(issue_report.path_for(TEAM, 401)) and not os.path.exists(issue_report.path_for(TEAM, rid))
    assert os.path.isfile(os.path.join(issue_report.bundle_dir(TEAM, 401), "s.css"))
    assert migrate.mapped_report(conn, TEAM, rid) == 401
    assert not conn.execute("SELECT 1 FROM team_fetch WHERE kind='report' AND id=401").fetchone()
    # 첨부
    _renumber(conn, teampush.renumber_file, TEAM, fid, _file_data(402))
    assert issue_file.read(conn, TEAM, 402) == b"abc"
    assert not os.path.exists(issue_file.path_for(TEAM, fid))
    chats = [r[0] for r in conn.execute("SELECT fids FROM issue_session_chat ORDER BY id")]
    assert chats == ["402,7", f"{fid}"]                            # 그 이슈의 행만
    assert migrate.mapped_file(conn, TEAM, fid) == 402
    maps = sorted(tuple(r) for r in conn.execute("SELECT kind, old_id, new_id FROM migrate_map"))
    assert maps == sorted([("log", lid, 501), ("decision", d1, 301), ("decision", d2, 302), ("report", rid, 401),
                           ("file", fid, 402)])


def test_renumber_report_bundle_move_failure_queues_fetch(conn, monkeypatch):
    rid = issue_report.save(conn, TEAM, "리포트", b"<html>r</html>")
    real = os.replace

    def broken(src, dst):
        if str(src).endswith(f"{rid}.html"):
            raise OSError("디스크")
        return real(src, dst)

    monkeypatch.setattr(teampush.os, "replace", broken)
    _renumber(conn, teampush.renumber_report, TEAM, rid, {"report": _report_data(401), "todos": []})
    r = conn.execute("SELECT state, sha256 FROM team_fetch WHERE kind='report' AND id=401").fetchone()
    assert tuple(r) == ("wait", "h401")


def test_renumber_when_server_row_already_pulled(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    # ① 답 없는 임시 결정 — 받기가 서버 행을 먼저 넣었다
    _temp_decision(conn, seq=1001)
    _server(conn, teamapply.apply_decision_row, _decision_data(301, seq=1))
    api.on("POST", f"/issues/{TEAM}/decisions", 201, {"decision": _decision_data(301, seq=1), "log": None})
    teampush.push_once(conn)
    assert [r[0] for r in conn.execute("SELECT id FROM issue_decision WHERE issue_id=?", (TEAM,))] == [301]
    # ② 사람이 답한 임시 결정 — 답이 서버 행으로 옮겨 가 그대로 간다
    d = _temp_decision(conn, seq=1002)
    _x(conn, "UPDATE issue_decision SET state='answered', answer='사람 답', answer_opt=NULL, answered_at=?,"
             " answered_by='user' WHERE id=?", _at(), d)
    _server(conn, teamapply.apply_decision_row, _decision_data(302, seq=2))
    first = api.calls
    api = team_fixture.FakeApi(monkeypatch)
    api.on("POST", f"/issues/{TEAM}/decisions", 201, {"decision": _decision_data(302, seq=2), "log": None})
    api.on("POST", f"/issues/{TEAM}/decisions/2/answer", 200,
           {"decision": _decision_data(302, seq=2, state="answered", answer="사람 답", answered_by="user",
                                       answered_login="alice")})
    teampush.push_once(conn)
    teampush.push_once(conn)
    rows = conn.execute("SELECT id, state, answer, answered_by FROM issue_decision WHERE issue_id=? ORDER BY id",
                        (TEAM,)).fetchall()
    assert [tuple(r) for r in rows] == [(301, "open", "", None), (302, "answered", "사람 답", "user")]
    answers = [_body(c) for c in first + api.calls if c[1].endswith("/answer")]
    assert [a["answer"] for a in answers] == ["사람 답"]
    assert not _outbox(conn, state="pending") and not _outbox(conn, state="sending")


def test_report_done_todo_survives_renumber(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    html = b'<meta name="dr-next" content="[[&quot;a&quot;,&quot;one&quot;],[&quot;b&quot;,&quot;two&quot;]]">'
    rid = issue_report.save(conn, TEAM, "리포트", html)
    t1, t2 = [r[0] for r in conn.execute("SELECT id FROM human_todo WHERE report_id=? ORDER BY id", (rid,))]
    tracker.todo_done(conn, t2)
    api.on("POST", f"/issues/{TEAM}/reports", 201,
           {"report": _report_data(401), "todos": [_todo_data(403, 401), _todo_data(404, 401)]})
    api.on("POST", "/todos/404", 200, {"todo": _todo_data(404, 401, done_at=_at(), done_login="alice")})
    teampush.push_once(conn)
    teampush.push_once(conn)
    rows = {r["id"]: r["done_at"] for r in conn.execute("SELECT id, done_at FROM human_todo")}
    assert set(rows) == {403, 404} and rows[403] is None and rows[404] is not None
    todo_calls = [(c[1], _body(c)["done"]) for c in api.calls if c[1].startswith("/todos/")]
    assert todo_calls == [("/todos/404", True)]
    assert not _outbox(conn, state="pending")


def test_vanished_temp_row_on_success(conn, monkeypatch):
    lid = tracker.add_log(conn, TEAM, "곧 지울 줄")

    def fake(method, path, **kw):
        other = tracker.connect()
        other.execute("DELETE FROM issue_log WHERE id=?", (lid,))     # 보내는 동안 사람이 지웠다
        other.commit()
        other.close()
        return 201, {"log": _log_data(501, "곧 지울 줄")}, {}

    monkeypatch.setattr(teamapi, "call", fake)
    assert teampush.push_once(conn) == 1
    assert [r[0] for r in conn.execute("SELECT id FROM issue_log WHERE issue_id=?", (TEAM,))] == [501]
    assert _outbox(conn) == []                                      # 트리거가 줄째 지웠다


def test_todo_row_gone_skips(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _server(conn, teamapply.apply_todo_row, _todo_data(403, 401))
    _x(conn, "UPDATE human_todo SET done_at=? WHERE id=403", _at())
    _x(conn, "DELETE FROM human_todo WHERE id=403")
    assert teampush.push_once(conn) == 0
    assert api.calls == []
    assert [(ln["state"], ln["error"]) for ln in _outbox(conn)] == [("done", "gone")]


def test_renumber_log_rewrites_stage_log_ref(conn):
    """단계 바뀜 기록의 까닭 사건 ref(`issue_log:<번호>`)가 로그와 함께 서버 번호로 바뀐다(이슈 #20328) — 단계 바뀜 줄도 되돌이 줄도.
    새 번호 ref 줄이 이미 있으면 옛 번호의 되돌이 줄만 지우고 단계 바뀜 줄은 남긴다."""
    lid = tracker.add_log(conn, TEAM, "[머지 실패] 큐 1")
    ins = ("INSERT INTO issue_stage_log(issue_id, at, from_stage, to_stage, kind, ref, acc, by, noted) "
           "VALUES(?, ?, ?, ?, ?, ?, 'rec', 'sweep', ?)")
    _x(conn, ins, TEAM, _at(), "구현", "머지", "red", f"issue_log:{lid}", _at())      # 단계 바뀜의 까닭
    _x(conn, ins, TEAM + 1, _at(), "머지", "머지", "red", f"issue_log:{lid}", _at())     # 다른 이슈의 되돌이 줄(같은 번호 ref)
    _renumber(conn, teampush.renumber_log, TEAM, lid, _log_data(501, "[머지 실패] 큐 1"))
    refs = sorted(tuple(r) for r in conn.execute("SELECT issue_id, ref FROM issue_stage_log"))
    assert refs == [(TEAM, "issue_log:501"), (TEAM + 1, "issue_log:501")]
    # 충돌 — 받기가 먼저 서버 번호 줄을 넣었다: 옛 번호의 되돌이 줄은 지우고, 단계 바뀜 줄은 남긴다
    lid2, lid3 = (tracker.add_log(conn, TEAM + 2, "[머지 실패] 큐 2") for _ in range(2))
    _x(conn, ins, TEAM + 2, _at(), "머지", "머지", "red", f"issue_log:{lid2}", _at())      # 되돌이 줄
    _x(conn, ins, TEAM + 2, _at(), "구현", "머지", "mr", f"issue_log:{lid3}", _at())       # 단계 바뀜 줄
    _x(conn, ins, TEAM + 2, _at(), "머지", "머지", "red", "issue_log:502", _at())
    _x(conn, ins, TEAM + 2, _at(), "머지", "머지", "mr", "issue_log:503", _at())
    teampush._renumber_stage_ref(conn, lid2, 502)
    teampush._renumber_stage_ref(conn, lid3, 503)
    got = sorted(tuple(r) for r in conn.execute("SELECT kind, ref FROM issue_stage_log WHERE issue_id=?", (TEAM + 2,)))
    assert got == [("mr", f"issue_log:{lid3}"), ("mr", "issue_log:503"), ("red", "issue_log:502")]


# ── 참조 칸 목록(spec 10절) ───────────────────────────────────────────

# 결정·로그·리포트·첨부 번호를 가리키지 않는 칸 — 새 칸이 생기면 이 목록이나 `RENUMBER_REFS` 에 넣어야 초록이다.
NOT_REFS = {
    # 이슈 번호
    "human_todo.issue_id", "issue.parent_id", "issue.from_id", "issue_commit.issue_id", "issue_decision.issue_id", "issue_dep.issue_id",
    "issue_dep.dep_id", "issue_file.issue_id", "issue_log.issue_id", "issue_merge.new_issue_id",
    "issue_merge_src.issue_id", "issue_milestone.issue_id", "issue_project.issue_id", "issue_repeat.issue_id",
    "issue_report.issue_id",
    "issue_seen.issue_id", "issue_session.issue_id", "issue_session_chat.issue_id", "issue_session_chat.child_id", "issue_summary.issue_id",
    "launch_sched.issue_id", "launch_ask.issue_id", "launch_ok.issue_id", "secret_ask.issue_id", "settled.issue_id", "said_mark.issue_id", "pair_seen.issue_id",
    "ledger_copy.issue_id", "merge_flaky_issue.issue_id", "merge_request.issue_id",
    "notification.issue_id", "session_ctl.issue_id", "session_event.issue_id", "session_lease.issue_id",
    "session_status.issue_id", "session_token.issue_id", "work.issue_id", "sync_outbox.issue_id", "issue_stage_log.issue_id",
    "team_fetch.issue_id", "live_watch.issue_id", "team_pending.issue_id", "team_pending.new_id", "pc_run.issue_id", "pc_move.issue_id",
    # 그 밖의 개체
    "batch_run.job_id", "batch_run.schedule_id", "batch_run.far_id", "batch_schedule.job_id", "bg_launch.bg_id", "coord_slot.bg_id",
    "executor.user_id", "executor_account.executor_id", "executor_repo.executor_id", "issue.project_id",
    "issue.req_id", "issue_merge_src.merge_id", "issue_milestone.milestone_id", "issue_project.project_id",
    "issue_seen.user_id", "issue_session.bg_id", "issue_session.user_id", "issue_session.executor_id",
    "key_use.user_id", "login_session.user_id", "merge_flaky.mr_id", "merge_progress.mr_id",
    "merge_request.work_id", "merge_stage.mr_id", "merge_submission.work_id", "notification.user_id",
    "phone_ask.phone_id", "phone_file.phone_id", "phone_folder.phone_id", "phone_watch.phone_id",
    "app_answer.phone_id", "app_mark.phone_id", "live_drawn.phone_id", "live_drawn.watch_id", "glance_phone.phone_id", "notification_read.notification_id", "notification_read.user_id", "perm_ask.session_id", "project.app_id",
    "project_file.project_id", "project_milestone.project_id", "project_person.project_id",
    "project_rev.project_id", "repo.project_id", "search_click.user_id", "search_open.user_id",
    "search_query.user_id", "session_ctl.turn_prompt_id", "session_event.bg_id", "session_owner.executor_id",
    "session_owner.work_id", "session_status.executor_id", "session_status.work_id", "session_token.work_id",
    "session_token.user_id", "session_token.executor_id", "transcript_mirror.executor_id", "user.github_id",
    "user_setting.user_id", "work.executor_id",
    # 플러그인 표(켠 플러그인에 따라 있다 없다 한다)
    "cal_event.cal_id", "cal_event.issue_id", "issue_chat.issue_id", "issue_chat_sub.issue_id",
    # 팀원 요청 사본·장부(이슈 #20494 판 2) — `team_ask.issue_id` 는 서버가 정한 팀 번호라 바꿔 달 일이 없다. 장부 `ask_wait` 의 번호는
    # 요청 번호·초안 번호(서버)와 이 콘솔 이슈 번호다 — 이슈가 올라가며 번호가 바뀌는 길은 Task 4 가 `ask_wait` 를 쓸 때 다시 잰다.
    "team_ask.issue_id", "ask_wait.ask_id", "ask_wait.draft_id", "ask_wait.issue_id", "ask_notice.issue_id",
    # 답 초안 세션 기록(판 3) — `ask_id` 는 서버가 정한 팀 요청 번호라 바꿔 달 일이 없다
    "ask_draft_run.ask_id",
    # 일반 대화의 값(이슈 #20544) — 개인 이슈 번호다. 팀으로 올려도 옛 번호에 남고 서버로 안 간다
    "plain_chat.issue_id",
    # 공유로 보낸 기록(이슈 #20652) — 이 콘솔 안의 셈이다. 옛 번호의 행은 읽는 쪽이 새 번호로 잇는다(`share_page.often`)
    "share_log.issue_id",
    # 통화 기록(이슈 #20871) — 이 PC 에만 두고 팀 서버로 안 간다. 팀으로 올려도 옛 번호에 남고 읽는 쪽이 `tracker.talk_ids` 로 합친다(`calllog`)
    "issue_call.issue_id", "issue_call_line.call_id",
    # 고객 번호와 구글 달력의 일정 id(이슈 #20789) — 이 관제소의 `customer.id` 와 바깥 달력의 것이고 팀 서버로 안 간다
    "customer_name.customer_id", "customer_fix.customer_id", "customer_mail.customer_id", "premeet.customer_id", "premeet.event_id",
    # 개인 번호 이슈의 결정만 가리킨다 — 임시 번호는 팀 이슈의 결정에만 선다
    "promote_ask.did",
    # 글 칸 — 번호가 아니다
    "code_query_recent.ref",          # git 참조(브랜치) 글
    "sync_outbox.op_id", "team_pending.op_id", "pc_run.run_id",
    # 바꿔 달기가 표 밖 규칙으로 다루는 칸 — 보낼 칸 줄은 entity 마다 손으로, 대응표는 바꿔 달기가 적는 자리다
    "sync_outbox.row_id", "migrate_map.old_id", "migrate_map.new_id",
}


def test_reference_columns_inventory(conn):
    migrate.ensure_map(conn)
    found = set()
    for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        for col in conn.execute(f"PRAGMA table_info('{table}')"):
            name = col[1]
            if name.endswith(("_id", "_did")) or name in ("fids", "ref", "did") or name.startswith("carried_"):
                found.add(f"{table}.{name}")
    # 플러그인 표는 켠 플러그인에 따라 있다 없다 하므로 「없어진 칸」은 RENUMBER_REFS 만 잰다
    assert not found - set(teampush.RENUMBER_REFS) - NOT_REFS, \
        f"결정·로그·리포트·첨부 번호를 가리키는지 정하지 않은 새 칸: {sorted(found - set(teampush.RENUMBER_REFS) - NOT_REFS)}"
    assert set(teampush.RENUMBER_REFS) <= found
    assert teampush.RENUMBER_REFS == {"issue_decision.log_id", "issue_decision.carried_from",
                                      "issue_decision.carried_to", "human_todo.report_id",
                                      "issue_session_chat.fids", "issue_stage_log.ref", "launch_ask.did", "launch_ok.did", "secret_ask.did",
                                      "settled.did", "settled.flip_did", "said_mark.did", "app_answer.did"}


# ── 커밋·다시 보내기·버리기 ───────────────────────────────────────────

def test_commit_for_personal_repo_folded_done(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _x(conn, "INSERT INTO repo(key, github, base, created, updated) VALUES('mine', 'me/private', 'main', ?, ?)",
       _at(), _at())
    _x(conn, "INSERT INTO issue_commit(issue_id, sha, at, gh_repo, recorded) VALUES(?, ?, ?, 'me/private', ?)",
       TEAM, "b" * 40, _at(), _at())
    assert teampush.push_once(conn) == 1
    assert api.calls == []
    assert [ln["state"] for ln in _outbox(conn)] == ["done"]


def test_retry_and_drop_and_refetch(conn, monkeypatch, notes):
    api = team_fixture.FakeApi(monkeypatch)
    tracker.add_log(conn, TEAM, "막힐 줄")
    api.on("POST", f"/issues/{TEAM}/logs", 422, {"error": "rejected", "message": "싫다"})
    teampush.push_once(conn)
    oid = _outbox(conn)[0]["id"]
    assert _outbox(conn)[0]["state"] == "held"
    assert teampush.retry(conn, oid) is True
    ln = _outbox(conn)[0]
    assert (ln["state"], ln["error"], ln["tries"], ln["next_try"]) == ("pending", "", 0, "")
    assert teampush.retry(conn, oid) is False                       # 막힌 줄만
    teampush.push_once(conn)
    assert _outbox(conn)[0]["state"] == "held"
    # 버리고 서버 것으로 — 받기가 실패하면 그대로 둔다
    assert teampush.drop_and_refetch(conn, oid) is False
    assert _outbox(conn)[0]["state"] == "held"
    api.on("GET", f"/issues/{TEAM}", 200, {"issue": _issue_data(title="서버 제목"), "logs": [_log_data(501, "서버")],
                                           "decisions": [], "reports": [], "files": [], "todos": [], "commits": [],
                                           "projects": [], "deps": [], "seq": 3})
    assert teampush.drop_and_refetch(conn, oid) is True
    assert (_outbox(conn)[0]["state"], _outbox(conn)[0]["error"]) == ("done", "dropped")
    assert tracker.get(conn, TEAM)["title"] == "서버 제목"
    assert conn.execute("SELECT 1 FROM issue_log WHERE id=501").fetchone()


def test_map_put_does_not_commit(conn):
    conn.execute("BEGIN")
    migrate.map_put(conn, "file", 1_000_001, 402)
    assert conn.in_transaction
    conn.rollback()
    migrate.map_put(conn, "file", 1_000_001, 402, {"a": 1})
    migrate.map_put(conn, "file", 1_000_001, 403)
    conn.commit()
    assert [tuple(r) for r in conn.execute("SELECT kind, old_id, new_id, data FROM migrate_map")] == \
        [("file", 1_000_001, 403, "")]


def test_console_file_view_follows_map():
    """첨부 화면이 옛(임시) 첨부 번호를 대응표로 새 번호에 넘긴다 — 리포트 화면의 `mapped_report` 와 같은 꼴."""
    import urllib.error
    import urllib.request

    from helpers import LiveConsole
    c0 = tracker.connect()
    iid = tracker.create(c0, "첨부 이슈", size="S")
    fid = issue_file.save(c0, iid, "a.txt", b"abc")
    migrate.map_put(c0, "file", 999_999, fid)
    c0.commit()
    c0.close()

    class _NR(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            return None

    with LiveConsole() as c:
        opener = urllib.request.build_opener(_NR)
        try:
            with opener.open(c.base + f"/issues/{iid}/file/999999", timeout=10) as r:
                code, loc = r.status, r.headers.get("Location", "")
        except urllib.error.HTTPError as e:
            code, loc = e.code, e.headers.get("Location", "")
        assert (code, loc) == (302, f"/issues/{iid}/file/{fid}")
        assert c.get(f"/issues/{iid + 1}/file/999999")[0] == 404     # 남의 이슈로는 넘기지 않는다


def test_down_ends_whole_round(conn, monkeypatch):
    """끊김 표시가 켜지면 그 회차를 끝낸다(spec 3.8) — 다른 이슈로 넘어가 요청마다 기다리고 미루기를 거듭 올리지 않는다."""
    api = team_fixture.FakeApi(monkeypatch)
    team_fixture.team_issue(conn, TEAM + 1, size="S")
    _x(conn, "UPDATE issue SET title='하나' WHERE id=?", TEAM)
    _x(conn, "UPDATE issue SET title='둘' WHERE id=?", TEAM + 1)
    assert teampush.push_once(conn, now=T0) == 0
    assert len(api.calls) == 1
    assert (teamsync.setting(conn, "team.down_tries"), teamsync.setting(conn, "team.backoff")) == ("1", "5")
    assert [ln["state"] for ln in _outbox(conn)] == ["sending", "pending"]


# ── 기계 출처는 팀 서버로 가지 않는다(최종 리뷰 I1) ────────────────────────

def _no_machine(src):
    return "/" not in src["detail"] and "cwd" not in src["detail"]


def test_direct_log_sends_no_machine_detail(conn, monkeypatch):
    """출처를 심지 않은 직접 호출(머지 워커·배치·세션)의 로그는 `tracker 직접 호출 <경로>:<줄> · cwd <경로>` 를 단다 —
    팀 서버로는 그 기계 글을 보내지 않는다(갈래만 간다)."""
    monkeypatch.delenv("WATCHDOG_BATCH_JOB", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    api = team_fixture.FakeApi(monkeypatch)
    tracker.add_log(conn, TEAM, "직접 로그")
    local = conn.execute("SELECT src_kind, src_detail FROM issue_log WHERE issue_id=?", (TEAM,)).fetchone()
    assert local["src_kind"] == "direct" and "cwd" in local["src_detail"]      # 로컬에는 단서가 남는다
    api.on("POST", f"/issues/{TEAM}/logs", 201, {"log": _log_data(501, "직접 로그")})
    assert teampush.push_once(conn) == 1
    src = _body(api.calls[0])["src"]
    assert src == {"kind": "direct", "detail": ""} and _no_machine(src)
    got = conn.execute("SELECT src_kind, src_detail FROM issue_log WHERE id=501").fetchone()
    assert tuple(got) == ("direct", "")                                         # 서버 행을 받아 맞춘다


def test_batch_env_log_sends_no_machine_detail(conn, monkeypatch):
    """환경으로 `batch` 가 된 호출도 detail 은 호출 자리다 — 갈래는 가고 detail 은 비운다."""
    monkeypatch.setenv("WATCHDOG_BATCH_JOB", "x")
    api = team_fixture.FakeApi(monkeypatch)
    tracker.add_log(conn, TEAM, "배치 로그")
    api.on("POST", f"/issues/{TEAM}/logs", 201, {"log": _log_data(501, "배치 로그", src_kind="batch")})
    teampush.push_once(conn)
    src = _body(api.calls[0])["src"]
    assert src == {"kind": "batch", "detail": ""}


def test_decision_log_text_drops_machine_detail(conn, monkeypatch):
    monkeypatch.delenv("WATCHDOG_BATCH_JOB", raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abcdef0123")
    api = team_fixture.FakeApi(monkeypatch)
    text = f"{tracker.DECISION_PREFIX} 무엇을 고를까"
    lid = tracker.add_log(conn, TEAM, text)
    at = datetime.datetime.strptime(_outbox(conn)[0]["at"], TS)
    _temp_decision(conn, log_id=lid)
    api.on("POST", f"/issues/{TEAM}/decisions", 201,
           {"decision": _decision_data(301, log_id=501), "log": _log_data(501, text, src_kind="session")})
    teampush.push_once(conn, now=at + datetime.timedelta(seconds=9))
    src = _body(api.calls[0])["src"]
    assert src == {"kind": "session", "detail": ""}


@pytest.mark.parametrize("kind, detail, want", [
    ("cli", "issue-new", "issue-new"),
    ("web", "POST /issues/3/log", "POST /issues/3/log"),
    ("batch", "배치 ci_check", "배치 ci_check"),
    ("child", "#3 후속", "#3 후속"),
    ("direct", "아무 글", ""),
    ("session", "아무 글", ""),
    ("batch", "tracker 직접 호출 /x/y.py:3 · cwd /x", ""),
    ("ingest", f"메모 {os.path.expanduser('~')}/a", ""),
])
def test_wire_src_keeps_only_labels(kind, detail, want):
    assert teamsync.wire_src(kind, detail) == {"kind": kind, "detail": want}


def test_create_body_drops_machine_detail(conn):
    raw = teamsync.create_body(conn, {"title": "t"}, [], ("direct", "tracker 직접 호출 /a/b.py:1 · cwd /a"),
                               op_id="o")
    assert json.loads(raw)["src"] == {"kind": "direct", "detail": ""}


# ── 떠나기와 겹친 응답(판 5 리뷰) — 요청이 날아가는 사이 `leave --purge` 가 끝나면 응답이 지운 팀 행을 되살리지 않는다 ──

def test_push_response_after_leave_does_not_resurrect_rows(conn, monkeypatch):
    tracker.add_log(conn, TEAM, "보낼 로그")
    (line,) = _outbox(conn)
    calls = team_fixture.leave_during(monkeypatch, "POST", f"/issues/{TEAM}/logs", 201,
                                      {"log": _log_data(501, "보낼 로그")})
    assert teampush.send_row(conn, line) == "stop"
    assert calls == [("POST", f"/issues/{TEAM}/logs")]
    assert team_fixture.team_rows(conn) == team_fixture.NO_TEAM_ROWS
    assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0


def test_held_body_after_leave_does_not_resurrect_rows(conn, monkeypatch, notes):
    """거절 응답에 실린 서버 행(`_hold` 의 보호 넣기)도 떠난 뒤엔 넣지 않는다."""
    _x(conn, "UPDATE issue SET title='내 제목' WHERE id=?", TEAM)
    (line,) = _outbox(conn)
    team_fixture.leave_during(monkeypatch, "POST", f"/issues/{TEAM}", 409,
                              {"error": "conflict", "message": "x", "issue": _issue_data(title="서버 제목")})
    teampush.send_row(conn, line)
    assert team_fixture.team_rows(conn) == team_fixture.NO_TEAM_ROWS


def test_refetch_after_leave_does_not_resurrect_rows(conn, monkeypatch):
    """「버리고 서버 것으로」의 다시 받기(`apply_issue_snapshot`)도 떠난 뒤엔 넣지 않고 거짓이다."""
    tracker.add_log(conn, TEAM, "막힌 줄")
    (line,) = _outbox(conn)
    _x(conn, "UPDATE sync_outbox SET state='held' WHERE id=?", line["id"])
    team_fixture.leave_during(monkeypatch, "GET", f"/issues/{TEAM}", 200,
                              {"issue": _issue_data(title="서버 제목"), "logs": [_log_data(501, "서버")],
                               "decisions": [], "reports": [], "files": [], "todos": [], "commits": [],
                               "projects": [], "deps": [], "seq": 3})
    assert teampush.drop_and_refetch(conn, line["id"]) is False
    assert team_fixture.team_rows(conn) == team_fixture.NO_TEAM_ROWS


def test_closed_409_after_leave_does_not_resurrect_rows(bob, monkeypatch, notes):
    """409 `already_answered` 의 서버 결정(`_on_closed`)도 떠난 뒤엔 넣지 않고, 답 경합 로그·알림도 없다."""
    _server(bob, teamapply.apply_decision_row, _decision_data(302, seq=2))
    _x(bob, "UPDATE issue_decision SET state='answered', answer='가', answer_opt=0, answered_at=?,"
            " answered_by='user' WHERE id=302", _at())
    (line,) = _outbox(bob, entity="decision_answer")
    won = _decision_data(302, seq=2, state="answered", answer="나", answer_opt=1, answered_by="user",
                         answered_login="carol", answered_at=_at(1))
    team_fixture.leave_during(monkeypatch, "POST", f"/issues/{TEAM}/decisions/2/answer", 409,
                              {"error": "already_answered", "message": "먼저", "decision": won})
    assert teampush.send_row(bob, line) == "stop"
    assert team_fixture.team_rows(bob) == team_fixture.NO_TEAM_ROWS
    assert notes == []


# ── 팀원 요청 이슈의 409 use_ask(이슈 #20494) ─────────────────────────

ASK = 151
_SNAP = {"logs": [], "decisions": [], "reports": [], "files": [], "todos": [], "commits": [], "projects": [],
         "deps": [], "seq": 3}


def _ask_issue(conn):
    team_fixture.team_issue(conn, ASK, title="요청", assignee="alice", size="S", src_kind="web",
                            src_detail="팀원 요청", created_login="bob")


def _use_ask(api, path):
    api.on("POST", path, 409, {"error": "use_ask", "message": "팀원 요청은 요청 끝점으로만 쓴다"})
    api.on("GET", f"/issues/{ASK}", 200, {"issue": _issue_data(ASK, title="서버 제목", src_detail="팀원 요청"), **_SNAP})


def test_use_ask_log_folds_to_done_refetches_and_stays_quiet(conn, monkeypatch, notes):
    api = team_fixture.FakeApi(monkeypatch)
    _ask_issue(conn)
    tracker.add_log(conn, ASK, "[발사 차단] 옛 콘솔이 쓴 줄", src=("batch", "", ""))
    _x(conn, "UPDATE issue SET title='내 제목' WHERE id=?", ASK)
    _use_ask(api, f"/issues/{ASK}")
    api.on("POST", f"/issues/{ASK}/logs", 409, {"error": "use_ask", "message": "요청 끝점으로만"})
    teampush.push_once(conn)
    assert {ln["state"] for ln in _outbox(conn, issue_id=ASK)} == {"done"}
    assert {ln["error"] for ln in _outbox(conn, issue_id=ASK)} == {"use_ask"}
    assert ("GET", f"/issues/{ASK}") in _paths(api)
    assert tracker.get(conn, ASK)["title"] == "서버 제목"                 # 로컬 사본이 서버 값으로 돌아왔다
    assert notes == []
    n = len(api.calls)
    teampush.push_once(conn)
    assert len(api.calls) == n                                            # 되풀이하지 않는다


def test_use_ask_decision_answer_folds_reopens_and_alerts_once(conn, monkeypatch, notes):
    api = team_fixture.FakeApi(monkeypatch)
    _ask_issue(conn)
    _server(conn, teamapply.apply_decision_row, _decision_data(402, seq=1, iid=ASK))
    _x(conn, "UPDATE issue_decision SET state='answered', answer='가', answer_opt=0, answered_at=?,"
             " answered_by='user' WHERE id=402", _at())
    api.on("POST", f"/issues/{ASK}/decisions/1/answer", 409, {"error": "use_ask", "message": "요청 끝점으로만"})
    api.on("GET", f"/issues/{ASK}", 200, {"issue": _issue_data(ASK, src_detail="팀원 요청"), **_SNAP,
                                          "decisions": [_decision_data(402, seq=1, iid=ASK)]})
    teampush.push_once(conn)
    assert [(ln["state"], ln["error"]) for ln in _outbox(conn, entity="decision_answer")] == [("done", "use_ask")]
    assert tracker.get_decision(conn, 402)["state"] == "open"            # 답이 서버 값으로 되돌아 물음이 다시 열린다
    assert len(notes) == 1 and "답이 나가지 않았다" in notes[0][1]
    assert "팀원 요청 화면" in notes[0][1] + (notes[0][2].get("body") or "") + (notes[0][2].get("gist") or "")
    assert "막혔다" not in notes[0][1]


def test_use_ask_person_memo_is_announced_once_and_batch_or_session_lines_stay_silent(conn, monkeypatch, notes):
    """사람이 요청 이슈 글 칸에 적은 메모(src web)는 안 나갔다고 한 번 알린다. 배치·세션이 쓴 줄은 조용하다."""
    api = team_fixture.FakeApi(monkeypatch)
    _ask_issue(conn)
    _use_ask(api, f"/issues/{ASK}")
    api.on("POST", f"/issues/{ASK}/logs", 409, {"error": "use_ask", "message": "요청 끝점으로만"})
    tracker.add_log(conn, ASK, "운영 DB 는 이미 바꿨다", src=("web", "이슈 화면", ""))
    tracker.add_log(conn, ASK, "또 한 줄", src=("web", "이슈 화면", ""))
    tracker.add_log(conn, ASK, "배치 줄", src=("batch", "", ""))
    tracker.add_log(conn, ASK, "세션 줄", src=("session", "", "s1"))
    teampush.push_once(conn)
    assert {ln["state"] for ln in _outbox(conn, issue_id=ASK)} == {"done"}
    assert len(notes) == 1 and "나가지 않았다" in notes[0][1] and "팀원 요청 화면" in notes[0][1]
    assert "막혔다" not in notes[0][1]
    assert len(api.calls) and sum(1 for c in _paths(api) if c == ("GET", f"/issues/{ASK}")) >= 1


def test_use_ask_attachment_is_announced_and_answer_with_its_log_is_one_notice(conn, monkeypatch, notes):
    api = team_fixture.FakeApi(monkeypatch)
    _ask_issue(conn)
    issue_file.save(conn, ASK, "a.txt", b"abc", "메모")
    api.on("POST", f"/issues/{ASK}/files", 409, {"error": "use_ask", "message": "요청 끝점으로만"})
    _use_ask(api, f"/issues/{ASK}")
    teampush.push_once(conn)
    assert [ln["error"] for ln in _outbox(conn, entity="file")] == ["use_ask"]
    assert len(notes) == 1 and "나가지 않았다" in notes[0][1]
    del notes[:]
    _server(conn, teamapply.apply_decision_row, _decision_data(402, seq=1, iid=ASK))
    _x(conn, "UPDATE issue_decision SET state='answered', answer='가', answer_opt=0, answered_at=?,"
             " answered_by='user' WHERE id=402", _at())
    tracker.add_log(conn, ASK, "[결정 답] 가", src=("web", "이슈 화면", ""))
    api.on("POST", f"/issues/{ASK}/decisions/1/answer", 409, {"error": "use_ask", "message": "요청 끝점으로만"})
    api.on("POST", f"/issues/{ASK}/logs", 409, {"error": "use_ask", "message": "요청 끝점으로만"})
    api.on("GET", f"/issues/{ASK}", 200, {"issue": _issue_data(ASK, src_detail="팀원 요청"), **_SNAP,
                                          "decisions": [_decision_data(402, seq=1, iid=ASK)]})
    teampush.push_once(conn)
    assert len(notes) == 1                                                # 답과 그 로그 줄은 알림 하나다


def test_other_409_still_holds_and_alerts(conn, monkeypatch, notes):
    """짝 — use_ask 가 아닌 409 는 오늘대로 줄을 막고 「팀 보내기가 막혔다」를 울린다."""
    api = team_fixture.FakeApi(monkeypatch)
    _ask_issue(conn)
    tracker.add_log(conn, ASK, "다른 409")
    api.on("POST", f"/issues/{ASK}/logs", 409, {"error": "conflict", "message": "겹쳤다"})
    api.on("GET", f"/issues/{ASK}", 200, {"issue": _issue_data(ASK), **_SNAP})
    teampush.push_once(conn)
    assert [ln["state"] for ln in _outbox(conn, entity="log")] == ["held"]
    assert len(notes) == 1 and "팀 보내기가 막혔다" in notes[0][1]
