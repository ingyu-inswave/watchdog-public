"""받기·커서·세대·본문 내려받기(이슈 #2294 판 C 작업 5, spec 3.7) — `FakeApi` 로 `GET /changes` 페이지를 꾸며 한 페이지 =
한 트랜잭션, 커서는 올라가기만, 410·409 뒤 처음부터 다시 받기, 리포트·첨부 본문의 sha 대조를 잰다. 첫 따라잡기가
옛 이력으로 알림·재개를 내지 않는지(controller 판정 1)도 여기서 잰다."""
import datetime
import hashlib
import json
import os

import pytest

import issue_file
import issue_report
import notify
import team_fixture
import teamapply
import teampull
import teampush
import teamschema
import teamsync
import tracker

TEAM = 150
TS = "%Y-%m-%dT%H:%M:%S"
NOW = datetime.datetime.now().strftime(TS)


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    team_fixture.team_issue(c, TEAM, title="팀", assignee="alice", size="S")
    yield c
    c.close()


@pytest.fixture
def notes(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: got.append((kind, title, kw)) or (True, ""))
    return got


def _issue_data(iid, **kw):
    base = {"id": iid, "title": f"서버 {iid}", "body": "", "state": "open", "prio": "normal", "kind": "normal",
            "size": "S", "tags": "", "due": None, "end_kind": "", "owner": "", "launch_model": "",
            "launch_effort": "", "parent_id": None, "assignee": "", "created_login": "bob", "closed_login": "",
            "created": NOW, "updated": NOW, "done_at": None, "src_kind": "web", "src_detail": "", "sync_seq": 1}
    return base | kw


def _decision_data(did, iid=TEAM, **kw):
    base = {"id": did, "issue_id": iid, "seq": 1, "log_id": None, "title": "고를 것", "body": "본문",
            "options": ["가", "나"], "default_opt": None, "default_note": "", "step": "", "state": "open",
            "answer": "", "answer_opt": None, "answered_at": None, "answered_by": None, "answered_login": "",
            "created": NOW, "carried_from": None, "carried_to": None}
    return base | kw


def _report_data(rid, sha, iid=TEAM):
    return {"id": rid, "issue_id": iid, "title": "리포트", "bytes": 10, "created": NOW, "verdict": "",
            "commit_sha": "", "no_change_reason": "", "sha256": sha, "bundle_files": 0, "bundle_bytes": 0}


def _file_data(fid, sha, iid=TEAM):
    return {"id": fid, "issue_id": iid, "name": "a.txt", "bytes": 3, "created": NOW, "note": "", "evidence": 0,
            "sha256": sha}


def _ch(entity, op, data, *, fields=(), by="bob"):
    rid = data.get("id", data.get("issue_id"))
    iid = data.get("issue_id", data.get("id") if entity == "issue" else None)
    return {"seq": 1, "tx": 1, "at": NOW, "by": by, "via": "web", "entity": entity, "op": op, "id": str(rid),
            "issue_id": iid, "fields": list(fields), "data": data}


def _page(changes, nxt, *, more=False, head=None):
    return {"after": 0, "next": nxt, "head": head if head is not None else nxt, "more": more, "changes": changes}


def _issue_page(iid, nxt, **kw):
    return _page([_ch("issue", "create", _issue_data(iid))], nxt, **kw)


def _queries(api, path="/changes"):
    return [c[3] for c in api.calls if c[1] == path]


def _ids(conn):
    return [r[0] for r in conn.execute("SELECT id FROM issue ORDER BY id")]


def _sha(data):
    return hashlib.sha256(data).hexdigest()


# ── 페이지·커서 ───────────────────────────────────────────────────────

def test_pages_until_more_false(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, _issue_page(151, 10, more=True))
    api.on("GET", "/changes", 200, _issue_page(152, 20, more=True))
    api.on("GET", "/changes", 200, _issue_page(153, 30))
    assert teampull.pull_once(conn) == 3
    assert _queries(api) == [{"after": 0, "limit": teampull.PAGE}, {"after": 10, "limit": 200},
                             {"after": 20, "limit": 200}]
    assert teamsync.setting(conn, "team.cursor") == "30" and teamsync.setting(conn, "team.head") == "30"
    assert {151, 152, 153} <= set(_ids(conn))
    assert teamsync.setting(conn, "team.last_pull")
    assert api.calls[0][5] == teamsync.JSON_TIMEOUT and api.calls[0][4]["X-Watchdog-Epoch"] == "e0"


def test_page_is_atomic(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, _issue_page(151, 10, more=True))
    api.on("GET", "/changes", 200, _page([_ch("issue", "create", _issue_data(152)),
                                          _ch("issue", "create", _issue_data(153))], 20))
    real = teamapply.apply

    def boom(c, change, ctx):
        if change["data"]["id"] == 153:
            raise RuntimeError("넣기 도중 터짐")
        return real(c, change, ctx)
    monkeypatch.setattr(teamapply, "apply", boom)
    with pytest.raises(RuntimeError):
        teampull.pull_once(conn)
    assert 151 in _ids(conn) and 152 not in _ids(conn)
    assert teamsync.setting(conn, "team.cursor") == "10"
    assert not conn.in_transaction
    assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0] == 0          # 넣기는 메아리가 없다


def test_cursor_never_goes_back(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    teamsync.set_setting(conn, "team.cursor", "50")
    api.on("GET", "/changes", 200, _issue_page(151, 40))
    teampull.pull_once(conn)
    assert _queries(api) == [{"after": 50, "limit": 200}]
    assert teamsync.setting(conn, "team.cursor") == "50"


def test_net_failure_marks_down_and_keeps_cursor(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)
    teamsync.set_setting(conn, "team.cursor", "7")
    assert teampull.pull_once(conn) == 0
    assert teamsync.setting(conn, "team.cursor") == "7"
    assert teamsync.setting(conn, "team.down_until") and not teamsync.setting(conn, "team.last_pull")


# ── 세대 ──────────────────────────────────────────────────────────────

def test_410_epoch_resync_keeps_unsent_and_lists_orphans(conn, monkeypatch, notes):
    api = team_fixture.FakeApi(monkeypatch)
    team_fixture.team_issue(conn, 160, title="서버에 없다", assignee="alice", size="S")
    conn.execute("UPDATE issue SET title='내 고침' WHERE id=160")                   # 보낼 칸 한 줄(트리거)
    conn.commit()
    teamsync.set_setting(conn, "team.cursor", "5")
    api.on("GET", "/changes", 410, {"error": "epoch_changed", "message": "새 세대", "epoch": "e1"})
    api.on("GET", "/changes", 200, _page([_ch("issue", "update", _issue_data(TEAM, title="서버 제목"),
                                              fields=["title"])], 7))
    assert teampull.pull_once(conn) == 0
    assert teamsync.setting(conn, "team.resync") == "1" and teamsync.epoch(conn) == "e1"
    assert teampush.push_once(conn) == 0
    assert not [c for c in api.calls if c[0] == "POST"]                              # 보내기는 쉰다
    out = teampull.resync(conn)
    assert _queries(api)[-1] == {"after": 0, "limit": 200}
    assert api.calls[-1][4]["X-Watchdog-Epoch"] == "e1"
    assert tracker.get(conn, TEAM)["title"] == "서버 제목"                             # 사본을 덮었다
    assert out == {"issue": [160]}
    assert json.loads(teamsync.setting(conn, "team.orphans")) == {"issue": [160]}
    assert teamsync.setting(conn, "team.resync") == "" and teamsync.setting(conn, "team.cursor") == "7"
    assert tracker.get(conn, 160)["title"] == "내 고침"                               # 서버에 없는 행은 그대로 둔다
    lines = [dict(r) for r in conn.execute("SELECT * FROM sync_outbox")]
    assert [(ln["entity"], ln["row_id"], ln["state"]) for ln in lines] == [("issue", 160, "pending")]
    api.on("POST", "/issues/160", 404, {"error": "not_found", "message": "이슈가 없다"})
    teampush.push_once(conn)
    assert conn.execute("SELECT state FROM sync_outbox").fetchone()[0] == "held"


def test_409_cursor_ahead_same_path(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    team_fixture.team_issue(conn, 170, size="S")
    teamsync.set_setting(conn, "team.cursor", "99")
    api.on("GET", "/changes", 409, {"error": "cursor_ahead", "message": "되돌렸다", "head": 3})
    api.on("GET", "/changes", 200, _issue_page(151, 3))
    teampull.pull_once(conn)
    assert teamsync.setting(conn, "team.resync") == "1" and teamsync.epoch(conn) == "e0"
    teampull.resync(conn)
    assert _queries(api) == [{"after": 99, "limit": 200}, {"after": 0, "limit": 200}]
    assert teamsync.setting(conn, "team.cursor") == "3" and teamsync.setting(conn, "team.resync") == ""
    assert json.loads(teamsync.setting(conn, "team.orphans")) == {"issue": [TEAM, 170]}


def test_resync_interrupted_keeps_flag(conn, monkeypatch):
    """도중에 끊기면 표시가 남아 다음 바퀴가 커서 0 부터 다시 한다."""
    api = team_fixture.FakeApi(monkeypatch)
    teamsync.set_setting(conn, "team.resync", "1")
    teamsync.set_setting(conn, "team.cursor", "40")
    api.on("GET", "/changes", 200, _issue_page(151, 10, more=True))
    api.on("GET", "/changes", 503, {"error": "db_busy"})
    assert teampull.resync(conn) is None
    assert teamsync.setting(conn, "team.resync") == "1" and teamsync.setting(conn, "team.orphans") == ""
    assert _queries(api) == [{"after": 0, "limit": 200}, {"after": 10, "limit": 200}]


# ── 첫 따라잡기는 조용히(controller 판정 1) ───────────────────────────

def _old_history():
    """남(bob)이 내 담당 이슈에 결정을 만들고 답한 옛 이력 + 리포트 메타(본문 받기 줄이 생긴다)."""
    answered = _decision_data(300, state="answered", answer="가", answer_opt=0, answered_at=NOW,
                              answered_by="user", answered_login="bob")
    return [_ch("decision", "create", _decision_data(300)), _ch("decision", "answer", answered),
            _ch("report", "create", _report_data(400, "h400"))]


def _spy(monkeypatch):
    import batch
    seen = {"after": [], "resume": [], "notes": []}
    real = teamapply.run_after

    def run_after(c, ctx):
        seen["after"].append(list(ctx.after))
        return real(c, ctx)
    monkeypatch.setattr(teamapply, "run_after", run_after)
    monkeypatch.setattr(batch, "resume_on_decision", lambda c, iid, **kw: seen["resume"].append(iid) or ("", ""))
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: seen["notes"].append(kind) or (True, ""))
    return seen


def test_first_catchup_is_quiet(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    seen = _spy(monkeypatch)
    later = _decision_data(301, seq=2)
    api.on("GET", "/changes", 200, _page(_old_history(), 10, more=True))
    api.on("GET", "/changes", 0, {"error": "net"})                       # 둘째 페이지에서 끊긴다
    api.on("GET", "/changes", 200, _page([_ch("decision", "create", later)], 20))
    teampull.pull_once(conn)
    assert seen["after"] == [[("fetch", "report", 400)]]                 # fetch 만 남는다
    assert seen["resume"] == [] and seen["notes"] == []
    assert teamsync.setting(conn, "team.cursor") == "10" and teamsync.setting(conn, "team.caught_up") == ""
    # 커서가 0 보다 커졌어도 아직 따라잡기 중 — 다음 받기도 조용하다
    teamsync.mark_up(conn)
    teampull.pull_once(conn)
    assert seen["notes"] == [] and teamsync.setting(conn, "team.caught_up") == "1"


def test_after_catchup_notifies_and_resumes(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    seen = _spy(monkeypatch)
    teamsync.set_setting(conn, "team.caught_up", "1")
    api.on("GET", "/changes", 200, _page(_old_history(), 10))
    teampull.pull_once(conn)
    assert seen["resume"] == [TEAM] and seen["notes"] == ["decision"]


def test_resync_after_catchup_is_not_quiet(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    seen = _spy(monkeypatch)
    teamsync.set_setting(conn, "team.caught_up", "1")
    teamsync.set_setting(conn, "team.resync", "1")
    api.on("GET", "/changes", 200, _page(_old_history(), 10))
    teampull.resync(conn)
    assert seen["resume"] == [TEAM] and seen["notes"] == ["decision"]
    assert teamsync.setting(conn, "team.caught_up") == "1"


# ── 본문 내려받기 ─────────────────────────────────────────────────────

def _meta(conn, fn, row):
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="alice", after=[])
    with teamschema.applying(conn, "t"):
        fn(conn, row, ctx)


def _fetch_state(conn, kind, fid):
    r = conn.execute("SELECT state FROM team_fetch WHERE kind=? AND id=?", (kind, fid)).fetchone()
    return r[0] if r else None


def test_report_body_fetch_sha_checked(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    good, bad = b"<html>good</html>", b"<html>bad</html>"
    _meta(conn, teamapply.apply_report_meta, _report_data(400, _sha(good)))
    _meta(conn, teamapply.apply_report_meta, _report_data(401, _sha(b"other")))
    assert _fetch_state(conn, "report", 400) == "wait" and _fetch_state(conn, "report", 401) == "wait"
    api.on("GET", "/reports/400", 200, good, {"X-Report-Sha256": _sha(good)})
    api.on("GET", "/reports/401", 200, bad, {"X-Report-Sha256": _sha(b"other")})
    assert teampull.fetch_due(conn) == 1
    with open(issue_report.path_for(TEAM, 400), "rb") as f:
        assert f.read() == good
    assert _fetch_state(conn, "report", 400) == "done"
    assert _fetch_state(conn, "report", 401) == "bad"
    assert not os.path.exists(issue_report.path_for(TEAM, 401))
    assert all(c[5] == teamsync.BLOB_TIMEOUT for c in api.calls)
    n = len(api.calls)
    assert teampull.fetch_due(conn) == 0 and len(api.calls) == n                     # 끝난 줄·나쁜 줄은 다시 안 받는다


def test_fetch_due_skips_body_already_on_disk(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    data = b"<html>here</html>"
    _meta(conn, teamapply.apply_report_meta, _report_data(400, _sha(data)))
    os.makedirs(os.path.dirname(issue_report.path_for(TEAM, 400)), exist_ok=True)
    with open(issue_report.path_for(TEAM, 400), "wb") as f:
        f.write(data)
    assert teampull.fetch_due(conn) == 1                                             # 받지 않고 done
    assert api.calls == [] and _fetch_state(conn, "report", 400) == "done"


def test_fetch_due_stops_when_down(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _meta(conn, teamapply.apply_report_meta, _report_data(400, "h400"))
    _meta(conn, teamapply.apply_report_meta, _report_data(401, "h401"))
    assert teampull.fetch_due(conn) == 0
    assert len(api.calls) == 1 and teamsync.setting(conn, "team.down_until")
    assert _fetch_state(conn, "report", 400) == "wait" and _fetch_state(conn, "report", 401) == "wait"


def test_files_are_lazy_until_opened(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    data = b"abc"
    _meta(conn, teamapply.apply_file_meta, _file_data(500, _sha(data)))
    assert _fetch_state(conn, "file", 500) == "lazy"
    api.on("GET", "/files/500", 200, data, {"X-File-Sha256": _sha(data)})
    assert teampull.fetch_due(conn) == 0 and api.calls == []
    assert teampull.fetch_now(conn, "file", 500) is True
    with open(issue_file.path_for(TEAM, 500), "rb") as f:
        assert f.read() == data
    assert _fetch_state(conn, "file", 500) == "done"
    assert api.calls[0][5] == teamsync.BLOB_TIMEOUT
    assert teampull.fetch_now(conn, "file", 500) is True and len(api.calls) == 1     # 이미 있으면 다시 안 받는다


def test_fetch_now_refuses_bad_sha_and_skips_when_down(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _meta(conn, teamapply.apply_file_meta, _file_data(501, _sha(b"abc")))
    api.on("GET", "/files/501", 200, b"xyz", {"X-File-Sha256": _sha(b"xyz")})
    assert teampull.fetch_now(conn, "file", 501) is False
    assert _fetch_state(conn, "file", 501) == "bad" and not os.path.exists(issue_file.path_for(TEAM, 501))
    teamsync.mark_down(conn)
    n = len(api.calls)
    assert teampull.fetch_now(conn, "file", 501) is False and len(api.calls) == n    # 끊김 동안 기다리지 않는다
