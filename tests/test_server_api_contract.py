"""서버 이슈 API 의 응답 꼴 골든(이슈 #2294 판 B 작업 4·5) — 기대값은 판 B 문서 2.3 의 칸 목록에서 **손으로 옮겼다**.

판 C 는 2.3 만 보고 동기화를 짓는다. 그래서 응답 칸이 늘거나 줄면 이 시험이 빨개져야 한다 — 기대값을 코드(`journal.*_COLS`)
에서 끌어오지 마라. 칸을 바꿀 일이면 문서 2.3 을 먼저 고치고 여기를 손으로 맞춘다.

공통 칸(2.3 「응답의 공통 칸」): 성공 JSON 응답에는 늘 `epoch` 와 `seq` 가 있다 — 끝점 표에 적힌 칸에 이 둘을 더한 것이
기대값이다(`GET /issues/<id>` 의 `seq` 는 그 이슈의 `sync_seq`). 오류는 늘 `{"error", "message"}` 에 코드별 칸이다."""
import hashlib
import json
import urllib.parse

import pytest

import issue_report
import release
import tracker

from server import api, app, db
from server_api_fixture import Running, op

COMMON = {"epoch", "seq"}

# 2.3 「행의 칸」 — 손으로 옮긴 목록.
ISSUE = {"id", "title", "body", "state", "prio", "kind", "size", "tags", "due", "end_kind", "owner", "launch_model",
         "launch_effort", "parent_id", "assignee", "created_login", "closed_login", "created", "updated", "done_at",
         "src_kind", "src_detail", "sync_seq"}
DECISION = {"id", "issue_id", "seq", "log_id", "title", "body", "options", "default_opt", "default_note", "step",
            "state", "answer", "answer_opt", "answered_at", "answered_by", "answered_login", "created",
            "carried_from", "carried_to"}
REPORT = {"id", "issue_id", "title", "bytes", "created", "verdict", "commit_sha", "no_change_reason", "sha256",
          "bundle_files", "bundle_bytes"}
FILE = {"id", "issue_id", "name", "bytes", "created", "note", "evidence", "sha256"}
TODO = {"id", "issue_id", "report_id", "label", "text", "created", "done_at", "done_login"}
COMMIT = {"id", "issue_id", "sha", "subject", "at", "branch", "source", "gh_repo", "recorded"}
LOG = {"id", "issue_id", "at", "text", "by", "src_kind", "src_detail"}
CHANGE = {"seq", "tx", "at", "by", "via", "entity", "op", "id", "issue_id", "fields", "data"}
PERSON = {"login", "name", "disabled"}
REPO = {"key", "label", "github", "base", "project", "enabled"}
PROJECT = {"key", "name", "state", "brief"}
SETTING = {"key", "value"}
# 팀원 요청(이슈 #20494) — 설계서 5.1 의 `ask` 표와 `files` 줄에서 손으로 옮겼다(`ask` 일지 줄의 `data`).
ASK = {"issue_id", "from", "to", "state", "due_at", "back_count", "items", "visible", "viewers", "sent_at", "turned_at",
       "files"}
ASK_VIEW = ASK | {"title", "body", "repo", "questions", "notes", "overdue"}      # `overdue` 는 응답을 지을 때 잰다 — 일지(`ASK`)에는 없다
ASK_QUESTION = {"seq", "kind", "round", "title", "body", "options", "state", "answer", "answer_opt", "answered_login", "answered_at"}
ASK_NOTE = {"at", "by", "kind", "text"}
ASK_FILE = {"id", "name", "bytes", "expires"}
# 팀 주기 작업(이슈 #20223 판 3) — 계획서 Task 3 에서 손으로 옮겼다.
TJOB = {"id", "repo", "key", "name", "unit", "timeout_s", "note", "enabled", "last_result", "last_at", "prev_result",
        "missed_slot", "schedules", "created_at", "updated_at"}
TJOB_SCHED = {"id", "dow", "at", "every_min", "enabled"}
TJOB_ITEM = TJOB | {"running_since", "run_now_at", "overdue_slot"}
TJOB_RUN = {"id", "job_id", "slot", "kind", "started_at", "ended_at", "result", "exit_code", "tail"}
TURN_RUN = {"run_id", "job_key", "unit", "timeout_s"}
# 팀 기본값·잠금(이슈 #20575) — 계획서 Task 1 에서 손으로 옮겼다(일지 `console_setting` 행의 `data` 도 같다).
CONSOLE_SETTING = {"key", "value", "mode", "label", "shown", "note", "by", "updated"}
SEVEN = {"issue", "issue_report", "issue_decision", "issue_file", "human_todo", "issue_log", "issue_commit"}
SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
def run():
    r = Running()
    yield r
    r.close()


def _ok(code, out, want_code, keys):
    assert code == want_code, out
    assert set(out) == set(keys) | COMMON, (sorted(out), sorted(set(keys) | COMMON))
    return out


def test_health(run):
    code, h, out = run.api.get("/health", token="")
    _ok(code, out, 200, {"ok", "server", "schema", "version", "epoch"})
    assert out["ok"] is True and out["server"] == "watchdog-server" and out["schema"] == 1
    assert out["version"] == f"{release.compat()}.{release.number()}"
    assert h["X-Watchdog-Server-Version"] == out["version"]


def test_me_with_ranges_and_version(run, monkeypatch):
    monkeypatch.setattr(release, "number", lambda *a, **k: 0)       # 발행 트리의 `release.json` 이 있어도 원본 트리로 잰다
    code, _, out = run.api.get("/me", headers={"X-Watchdog-Version": f"{release.compat()}.412"})
    _ok(code, out, 200, {"login", "name", "role", "token", "head", "epoch", "ranges", "version", "install"})
    assert out["install"] is None            # 발행 번호 0 이면 팀원이 받을 판이 없다
    assert out["login"] == "alice" and out["name"] == "Alice"
    assert out["role"] == "admin"            # 관리자가 없는 서버는 모두 admin(손잡이를 보여도 된다)
    assert set(out["token"]) == {"id", "label", "created"} and out["token"]["label"] == "alice-pc"
    assert set(out["ranges"]) == SEVEN
    assert all(isinstance(v, list) and len(v) == 2 for v in out["ranges"].values())
    assert out["ranges"]["issue"] == [1, 20_000] and out["ranges"]["issue_report"] == [1, 2_000_000]
    assert set(out["version"]) == {"server", "min", "console", "ok"}
    assert out["version"] == {"server": app.version(), "min": release.compat() - 2,
                              "console": f"{release.compat()}.412", "ok": True}
    assert out["head"] == 0 and out["seq"] is None


@pytest.mark.parametrize("header, ok", [("", False), ("abc", False), ("3", False), ("0.9", None)])
def test_me_version_ok_flag(run, header, ok):
    """`me` 는 판으로 거절하지 않는다 — 머리가 없거나 꼴이 틀려도 200 이고 `ok` 만 거짓이다."""
    code, _, out = run.api.get("/me", headers={"X-Watchdog-Version": header})
    assert code == 200
    want = ok if ok is not None else (0 >= release.compat() - 2)
    assert out["version"]["ok"] is want and out["version"]["console"] == header


def test_me_install_shape_on_a_released_server(run, monkeypatch):
    """설치 판(이슈 #20572, 설계서 5.3) — `{"release", "commit", "own"}` 세 칸. 새 칸이라 `release.COMPAT` 은 안 올렸다."""
    monkeypatch.setattr(release, "number", lambda *a, **k: 95)
    _, _, out = run.api.get("/me")
    assert out["install"] == {"release": 95, "commit": out["install"]["commit"], "own": 95}
    assert out["install"]["commit"] is None or len(out["install"]["commit"]) == 40


def test_install_code_shapes(run, monkeypatch):
    """`POST /install-code`(설계서 5.2) — 인증 없이 받고, 성공 답은 `token`·`login`·`install` 셋(이은 토큰이면 `token` 없음)이며
    다른 끝점의 공통 칸(`epoch`·`seq`)이 없다. 오류는 평평한 `{error, message}` 이고 둘 다 `no-store` 다."""
    from server import install_srv
    monkeypatch.setattr(release, "number", lambda *a, **k: 95)
    uid = run.conn.execute("SELECT id FROM user WHERE github_login='alice'").fetchone()[0]
    code, h, out = run.api.call("POST", "/install-code", {"code": install_srv.create(run.conn, uid, "타워"), "host": "t"}, token="")
    assert code == 200 and set(out) == {"token", "login", "install"} and h["Cache-Control"] == "no-store"
    assert set(out["install"]) == {"release", "commit", "own"}
    code, h, out = run.api.call("POST", "/install-code", {"code": install_srv.create(run.conn, uid, "노트북")}, token=run.tokens["alice"])
    assert code == 200 and set(out) == {"login", "install"}
    code, h, out = run.api.call("POST", "/install-code", {"code": "wdi_nothing"}, token="")
    assert code == 403 and set(out) == {"error", "message"} and out["error"] == "code_invalid" and h["Cache-Control"] == "no-store"
    code, _, out = run.api.call("POST", "/install-code", {"code": "wdi_x", "no": 1}, token="")
    assert code == 400 and set(out) == {"error", "message", "fields"} and out["fields"] == ["no"]


def test_upgrade_required_body(run):
    """426 본문(판 D 2.4 표의 평평한 칸) — 검사 자체는 판 D 몫이라 응답 꼴만 잰다."""
    resp = api.upgrade_required(run.conn, "0.17")
    assert resp.code == 426
    body = json.loads(resp.response().body)
    assert set(body) == {"error", "message", "server_version", "min_version", "console_version"}
    assert body["error"] == "upgrade_required"
    assert body["server_version"] == app.version()
    assert body["min_version"] == release.compat() - 2 and isinstance(body["min_version"], int)
    assert body["console_version"] == "0.17"
    assert json.loads(api.upgrade_required(run.conn, "").response().body)["console_version"] == ""


def test_teamjobs_shapes(run):
    """팀 주기 작업 끝점 여덟의 응답 칸과 일지 `tjob` 행의 `data` 칸."""
    from server import conntoken
    machine = conntoken.machine_issue(run.conn, "143-runner", "edge")[1]
    a = run.api
    job = {"key": "update", "name": "갱신", "unit": "nightly-bot-update.service", "timeout_s": 300,
           "schedules": [{"every_min": 10}]}
    code, _, out = a.post("/teamjobs/register", {"repo": "edge", "jobs": [job]}, token=machine)
    _ok(code, out, 200, {"repo", "created", "updated", "disabled", "enabled"})
    code, _, out = a.get("/teamjobs")
    _ok(code, out, 200, {"jobs"})
    item = out["jobs"][0]
    assert set(item) == TJOB_ITEM and all(set(x) == TJOB_SCHED for x in item["schedules"])
    jid = item["id"]
    code, _, out = a.post("/teamjobs/turn", {"repo": "edge"}, token=machine)
    _ok(code, out, 200, {"runs"})
    assert len(out["runs"]) == 1 and set(out["runs"][0]) == TURN_RUN
    code, _, out = a.post("/teamjobs/result", {"run_id": out["runs"][0]["run_id"], "result": "ok", "exit_code": 0,
                                                "tail": ""}, token=machine)
    _ok(code, out, 200, {"run"})
    assert set(out["run"]) == TJOB_RUN
    for path, body in (("enabled", {"enabled": 1}), ("schedule", {"schedules": [{"at": "03:00"}]}), ("run-now", {})):
        code, _, out = a.post(f"/teamjobs/{jid}/{path}", body)
        _ok(code, out, 200, {"job"})
        assert set(out["job"]) == TJOB_ITEM
    code, _, out = a.get(f"/teamjobs/{jid}/runs?limit=5")
    _ok(code, out, 200, {"runs"})
    assert out["runs"] and all(set(r) == TJOB_RUN for r in out["runs"])
    _, _, out = a.changes()
    rows = [c for c in out["changes"] if c["entity"] == "tjob"]
    assert rows and all(set(c) == CHANGE and set(c["data"]) == TJOB and c["op"] == "upsert" for c in rows)
    code, _, out = a.post(f"/teamjobs/{jid}/enabled", {"enabled": 1}, token=machine)
    assert code == 403 and set(out) == {"error", "message"}
    code, _, out = a.post("/teamjobs/turn", {"repo": "old"}, token=machine)       # 토큰은 저장소 하나에 묶인다
    assert code == 403 and set(out) == {"error", "message"} and out["error"] == "repo_mismatch"


def test_console_settings_shapes(run):
    """팀 기본값·잠금 끝점 셋의 응답 칸과 일지 `console_setting` 행의 `data` 칸(풀린 행도 같은 꼴)."""
    a = run.api
    code, _, out = a.get("/console-settings")
    _ok(code, out, 200, {"settings", "head"})
    code, _, out = a.post("/console-settings/launch.model", {"value": "sonnet", "mode": "lock", "label": "모델"})
    _ok(code, out, 200, {"setting", "prev"})
    assert set(out["setting"]) == CONSOLE_SETTING and out["prev"] is None
    code, _, out = a.get("/console-settings")
    _ok(code, out, 200, {"settings", "head"})
    assert out["settings"] and all(set(r) == CONSOLE_SETTING for r in out["settings"]) and out["head"] == 1
    code, _, out = a.post("/console-settings/launch.model/clear", {})
    _ok(code, out, 200, {"setting", "prev"})
    assert out["setting"] is None and set(out["prev"]) == CONSOLE_SETTING
    _, _, out = a.changes()
    rows = [c for c in out["changes"] if c["entity"] == "console_setting"]
    assert [c["op"] for c in rows] == ["upsert", "delete"]
    assert all(set(c) == CHANGE and set(c["data"]) == CONSOLE_SETTING for c in rows)
    code, _, out = a.post("/console-settings/Bad", {"value": "x", "mode": "lock"})
    assert code == 400 and set(out) == {"error", "message", "fields"} and out["error"] == "bad_request"


def test_usage_shapes(run):
    """팀 사용량 끝점 셋의 응답 칸 — 손으로 옮긴 기대값(`usage_srv.COLS` 도 스키마에서 짓지 않고 옮겼다)."""
    from server import usage_srv
    a = run.api
    cols = ["login", "date", "model", "sub", "repo", "issue", "acct", "inp", "cw", "cr", "out", "usd", "n", "lost"]
    r = {"model": "m", "sub": 0, "repo": "edge", "issue": None, "acct": "", "inp": 1, "cw": 0, "cr": 0, "out": 0,
         "usd": None, "n": 1, "lost": 0}
    code, _, out = a.call("GET", "/usage?since=2026-12-01&until=2026-12-17", who="bob")
    assert code == 403 and set(out) == {"error", "message", "visibility", "sent"}
    code, _, out = a.call("POST", "/usage", {"date": "2026-12-16", "rows": [r]})
    _ok(code, out, 200, {"date", "rows"})
    code, _, out = a.get("/usage?since=2026-12-01&until=2026-12-17")
    _ok(code, out, 200, {"visibility", "me", "team", "counted", "counted_before", "partial", "partial_before", "people",
                         "cols", "rows"})
    assert out["cols"] == cols == list(usage_srv.COLS)
    assert all(set(p) == {"login", "name", "state", "last", "first_day", "last_day"} for p in out["people"]) and out["people"]
    assert len(out["rows"]) == 1 and len(out["rows"][0]) == len(cols)
    code, _, out = a.call("POST", "/usage/clear", {})
    _ok(code, out, 200, {"deleted"})


def test_lists(run):
    tracker.setting_set(run.conn, "team.label", "응용팀")
    for path, key, row in (("/people", "people", PERSON), ("/repos", "repos", REPO),
                           ("/projects", "projects", PROJECT), ("/settings", "settings", SETTING)):
        code, _, out = run.api.get(path)
        _ok(code, out, 200, {key})
        assert out[key], path
        assert all(set(r) == row for r in out[key]), (path, out[key])
    _, _, out = run.api.get("/settings")
    keys = [r["key"] for r in out["settings"]]
    assert "team.label" in keys and not any(k.startswith("server.") for k in keys)
    _, _, out = run.api.get("/repos")
    assert {"key": "edge", "label": "엣지", "github": "org/edge", "base": "develop", "project": "team",
            "enabled": 1} in out["repos"]


def test_issue_write_and_read_shapes(run):
    a = run.api
    code, _, out = a.post("/issues", {"fields": {"title": "팀 일", "size": "S"}, "projects": ["team"]})
    _ok(code, out, 201, {"issue"})
    assert set(out["issue"]) == ISSUE
    iid = out["issue"]["id"]
    assert isinstance(out["seq"], int)

    code, _, out = a.post(f"/issues/{iid}", {"fields": {"prio": "high"}})
    _ok(code, out, 200, {"issue", "fields"})
    assert set(out["issue"]) == ISSUE and out["fields"] == ["prio"]

    code, _, out = a.post(f"/issues/{iid}/logs", {"text": "한 줄"})
    _ok(code, out, 201, {"log"})
    assert set(out["log"]) == LOG

    code, _, out = a.post(f"/issues/{iid}/decisions", {"log_text": "[결정 필요] 고를 것", "title": "고를 것",
                                                        "body": "", "options": ["가", "나"]})
    _ok(code, out, 201, {"decision", "log"})
    assert set(out["decision"]) == DECISION and set(out["log"]) == LOG
    seq = out["decision"]["seq"]

    code, _, out = a.post(f"/issues/{iid}/decisions", {"title": "로그 없이", "body": ""})
    _ok(code, out, 201, {"decision", "log"})
    assert out["log"] is None
    seq2 = out["decision"]["seq"]

    code, _, out = a.post(f"/issues/{iid}/decisions/{seq}/answer", {"answer": "가", "answer_opt": 0,
                                                                     "answered_by": "user"})
    _ok(code, out, 200, {"decision"})
    assert set(out["decision"]) == DECISION

    code, _, out = a.post(f"/issues/{iid}/decisions/{seq2}", {"state": "dropped"})
    _ok(code, out, 200, {"decision"})

    commit = {"sha": SHA, "subject": "s", "at": "2026-12-04T10:00:00", "branch": "b", "source": "cli",
              "gh_repo": "org/edge"}
    code, _, out = a.post(f"/issues/{iid}/commits", commit)
    _ok(code, out, 201, {"commit"})
    assert set(out["commit"]) == COMMIT
    code, _, out = a.post(f"/issues/{iid}/commits", commit)
    _ok(code, out, 200, {"commit", "dup"})
    assert out["dup"] is True and out["seq"] is None

    code, _, out = a.post(f"/issues/{iid}/projects", {"projects": ["team", "other"]})
    _ok(code, out, 200, {"projects"})
    assert out["projects"] == ["other", "team"]

    other = a.new_issue("선행")
    code, _, out = a.post(f"/issues/{iid}/deps", {"deps": [other]})
    _ok(code, out, 200, {"deps"})
    assert out["deps"] == [other]

    rid = tracker.add_report(run.conn, iid, "r", 3, todos=[("확인", "눈으로 본다")])
    tid = tracker.report_todos(run.conn, rid)[0]["id"]
    code, _, out = a.post(f"/todos/{tid}", {"done": True})
    _ok(code, out, 200, {"todo"})
    assert set(out["todo"]) == TODO

    code, _, out = a.get(f"/issues/{iid}")
    _ok(code, out, 200, {"issue", "logs", "decisions", "reports", "files", "todos", "commits", "projects", "deps"})
    assert set(out["issue"]) == ISSUE and out["seq"] == out["issue"]["sync_seq"]
    assert all(set(r) == LOG for r in out["logs"]) and out["logs"]
    assert all(set(r) == DECISION for r in out["decisions"]) and out["decisions"]
    assert all(set(r) == REPORT for r in out["reports"]) and out["reports"]
    assert all(set(r) == TODO for r in out["todos"]) and out["todos"]
    assert all(set(r) == COMMIT for r in out["commits"]) and out["commits"]
    assert out["files"] == [] and out["projects"] == ["other", "team"] and out["deps"] == [other]

    code, _, out = a.changes(0)
    _ok(code, out, 200, {"after", "next", "head", "more", "changes"})
    assert out["changes"] and all(set(c) == CHANGE for c in out["changes"])
    by_entity = {}
    for c in out["changes"]:
        by_entity.setdefault(c["entity"], c)
    assert set(by_entity["issue"]["data"]) == ISSUE
    assert set(by_entity["log"]["data"]) == LOG
    assert set(by_entity["decision"]["data"]) == DECISION
    assert set(by_entity["commit"]["data"]) == COMMIT
    assert set(by_entity["todo"]["data"]) == TODO
    assert by_entity["issue_projects"]["data"] == {"issue_id": iid, "projects": ["team"]}
    assert set(by_entity["issue_deps"]["data"]) == {"issue_id", "deps"}


def test_error_body_shape(run):
    code, h, out = run.api.get("/me", token="")
    assert code == 401 and set(out) == {"error", "message"} and out["error"] == "no_token"
    code, _, out = run.api.post("/issues", {"fields": {"title": "x", "size": "S"}, "projects": ["team"], "zzz": 1})
    assert code == 400 and set(out) == {"error", "message", "fields"} and out["fields"] == ["zzz"]


def test_report_and_file_shapes(run):
    """리포트·첨부 끝점(작업 5) — 2.3 표의 응답 칸과 내려받기 머리."""
    a = run.api
    iid = a.new_issue()
    page = (b'<html><head>' + issue_report.GENERATOR_MARK
            + b'<meta name="dr-next" content="[[&quot;l&quot;,&quot;t&quot;]]"></head><body>r</body></html>')
    # 2.3 의 꼴 그대로 — 빈 칸(`commit_sha=&no_change_reason=&at=`)은 없는 것과 같다
    code, _, out = a.call("POST", f"/issues/{iid}/reports?op_id=r1&title=t&commit_sha=&no_change_reason=&at=",
                          raw=page, ctype="text/html")
    _ok(code, out, 201, {"report", "todos"})
    assert set(out["report"]) == REPORT and out["todos"] and all(set(t) == TODO for t in out["todos"])
    rid = out["report"]["id"]
    code, h, body = a.get(f"/reports/{rid}")
    assert code == 200 and h["Content-Type"] == "text/html; charset=utf-8"
    assert h["X-Report-Sha256"] == hashlib.sha256(page).hexdigest() and h["X-Report-Issue"] == str(iid)
    assert a.get(f"/reports/{rid}/bundle")[0] == 204

    code, _, out = a.call("POST", f"/issues/{iid}/files?op_id=f1&name=" + urllib.parse.quote("a b.txt")
                          + "&note=n&evidence=1", raw=b"abc", ctype="application/octet-stream")
    _ok(code, out, 201, {"file"})
    assert set(out["file"]) == FILE
    fid = out["file"]["id"]
    code, h, body = a.get(f"/files/{fid}")
    assert (code, body) == (200, b"abc")
    assert h["X-File-Sha256"] == hashlib.sha256(b"abc").hexdigest() and h["X-File-Name"] == "a%20b.txt"

    code, _, out = a.post(f"/issues/{iid}/files/{fid}/note", {"note": "새", "evidence": 0})
    _ok(code, out, 200, {"file"})
    assert set(out["file"]) == FILE

    changes = a.changes(0)[2]["changes"]
    report = [c for c in changes if c["entity"] == "report"][0]
    assert report["op"] == "append" and set(report["data"]) == REPORT
    files = [c for c in changes if c["entity"] == "file"]
    assert [c["op"] for c in files] == ["append", "update"] and all(set(c["data"]) == FILE for c in files)
    todo = [c for c in changes if c["entity"] == "todo"][0]
    assert todo["op"] == "append" and set(todo["data"]) == TODO


def test_pan_c_requests_in_contract(run):
    """판 C 가 서버에 기대는 여섯 계약(spec 0.2 의 9) — 판 B 시험(`test_server_api.py`)에만 있던 것을 골든에도 한 줄씩."""
    a = run.api
    # 1) me.ranges 일곱 표
    code, _, me = a.get("/me")
    assert code == 200 and set(me["ranges"]) == SEVEN
    # 2) 콘솔이 보낸 쓰기(src.kind=sync)는 맡는 방식(owner)이 접히지 않는다
    iid0 = a.new_issue("맡김", owner="claude", src={"kind": "sync", "detail": ""})
    assert a.get(f"/issues/{iid0}")[2]["issue"]["owner"] == "claude"
    # 3) 결정 만들기 — log_text / log_id / 로그 없음 / step
    iid = a.new_issue()
    code, _, one = a.post(f"/issues/{iid}/decisions", {"log_text": "[결정 필요] 하나", "title": "하나", "body": "",
                                                        "step": "설계"})
    assert code == 201 and one["log"] and one["decision"]["log_id"] == one["log"]["id"]
    assert one["decision"]["step"] == "설계"
    code, _, lg = a.post(f"/issues/{iid}/logs", {"text": "[결정 필요] 둘"})
    assert code == 201
    code, _, two = a.post(f"/issues/{iid}/decisions", {"log_id": lg["log"]["id"], "title": "둘", "body": ""})
    assert code == 201 and two["log"] is None and two["decision"]["log_id"] == lg["log"]["id"]
    code, _, three = a.post(f"/issues/{iid}/decisions", {"title": "셋", "body": ""})
    assert code == 201 and three["log"] is None and three["decision"]["log_id"] is None
    # 4) 첨부 설명 끝점 — evidence 만 보내도 note 는 그대로
    code, _, f = a.call("POST", f"/issues/{iid}/files?op_id=pc-f1&name=a.txt&note=" + urllib.parse.quote("처음"),
                        raw=b"abc", ctype="application/octet-stream")
    assert code == 201, f
    fid = f["file"]["id"]
    code, _, out = a.post(f"/issues/{iid}/files/{fid}/note", {"evidence": 1})
    assert code == 200 and out["file"]["evidence"] == 1 and out["file"]["note"] == "처음"
    # 5) 한 묶음(tx)은 한 페이지 — limit=1 이어도 로그와 결정 두 행이 같이 온다
    head = a.changes(0)[2]["head"]
    code, _, made = a.post(f"/issues/{iid}/decisions", {"log_text": "[결정 필요] 넷", "title": "넷", "body": ""})
    assert code == 201
    code, _, page = a.changes(head, limit=1)
    assert code == 200
    assert [c["entity"] for c in page["changes"]] == ["log", "decision"]
    assert len({c["tx"] for c in page["changes"]}) == 1
    # 6) 로그의 출처(src)가 변경 데이터에 실린다
    code, _, out = a.post(f"/issues/{iid}/logs", {"text": "cli 줄", "src": {"kind": "cli", "detail": "issue-log"}})
    assert code == 201, out
    logs = [c for c in a.changes(0, limit=1000)[2]["changes"] if c["entity"] == "log" and c["data"]["id"] == out["log"]["id"]]
    assert logs and logs[0]["data"]["src_kind"] == "cli" and logs[0]["data"]["src_detail"] == "issue-log"


def test_ask_row_and_the_changes_that_carry_it(run):
    """`ask` 일지 줄의 `data` 칸 — 설계서 5.1 에서 손으로 옮긴 목록과 같다. 요청 행은 시험이 표에 바로 넣는다."""
    from server import journal
    iid = run.api.new_issue("요청 꼴")
    now = tracker._now()
    run.conn.execute("INSERT INTO ask(issue_id, from_login, to_login, state, items, sent_at, turned_at)"
                     " VALUES (?, 'alice', 'bob', 'waiting', '[{\"seq\":1,\"kind\":\"fact\"}]', ?, ?)", (iid, now, now))
    run.conn.execute("INSERT INTO ask_file(owner_id, issue_id, name, sha256, bytes) VALUES (1, ?, 'a.txt', 'x', 3)", (iid,))
    run.conn.commit()
    row = journal.ask_row(run.conn, iid)
    assert set(row) == ASK and all(set(f) == ASK_FILE for f in row["files"]) and len(row["files"]) == 1
    assert (row["visible"], row["viewers"], row["due_at"], row["back_count"]) == ("all", [], "", 0)
    assert "ask" in journal.ENTITIES


def test_ask_send_turn_close_and_read_share_one_shape(run):
    """보내기·공 넘기기·끝내기·읽기의 `ask` 는 한 꼴(`asks.view`)이다 — 포털과 공용 스킬이 이 칸을 읽는다."""
    a, web = run.api, {"kind": "web"}
    code, _, out = a.post("/asks/drafts", {"to": "bob", "title": "확인", "repo": "edge",
                                           "items": [{"kind": "person", "title": "되나?", "options": ["된다"]}]})
    assert code == 201, out
    code, _, sent = a.post(f"/asks/drafts/{out['draft']['id']}/send", {"rev": 1, "src": web})
    _ok(code, sent, 201, {"ask"})
    iid = sent["ask"]["issue_id"]
    code, _, turned = a.post(f"/asks/{iid}/turn", {"action": "ask_back", "text": "어느 DB?", "src": web}, who="bob")
    _ok(code, turned, 200, {"ask"})
    code, _, refused = a.post(f"/asks/{iid}/close", {})
    assert (code, refused["error"]) == (409, "bad_state")
    assert a.post(f"/asks/{iid}/turn", {"action": "resend", "text": "운영", "src": web})[0] == 200
    code, _, answered = a.post(f"/asks/{iid}/turn", {"action": "answer", "answers": [{"seq": 1, "opt": 1}], "src": web}, who="bob")
    _ok(code, answered, 200, {"ask"})
    code, _, closed = a.post(f"/asks/{iid}/close", {})
    _ok(code, closed, 200, {"ask"})
    read = a.get(f"/asks/{iid}")[2]
    assert read["ask"] == closed["ask"] and read["answer_draft"] is None
    for out in (sent, turned, refused, answered, closed):
        assert set(out["ask"]) == ASK_VIEW
        assert all(set(q) == ASK_QUESTION for q in out["ask"]["questions"]) and all(set(n) == ASK_NOTE for n in out["ask"]["notes"])


def test_ask_src_error_shape(run):
    """일반 이슈 만들기에 요청 출처를 빌리면 422 `ask_src` — 오류 본문은 늘 `{"error", "message"}` 다(이슈 #20494 M-4)."""
    code, _, out = run.api.post("/issues", {"op_id": op(), "fields": {"title": "x", "size": "S", "tags": "repo:rk"},
                                            "src": {"kind": "web", "detail": "팀원 요청"}})
    assert code == 422 and set(out) == {"error", "message"} and out["error"] == "ask_src"
