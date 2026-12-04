"""서버 이슈 API 의 동작(이슈 #2294 판 B 작업 4) — 오류 표의 코드마다 한 시험, 칸 단위 나중 도착, 먼저 온 답,
팀 조건, 팀 번호 그물, 번호 상한, 같은 쓰기 두 번, 받기 페이지, 출처, 일지와 `sync_seq`.

응답 꼴 자체는 `test_server_api_contract.py` 가 잰다. 서버는 임시 DB 위에 루프백으로 뜬다(`server_api_fixture`)."""
import sqlite3

import pytest

import tracker

from server import db, journal
from server_api_fixture import Running, op

SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
def run():
    r = Running()
    yield r
    r.close()


def _rows(run, sql, args=()):
    c = run.db()
    try:
        return [dict(r) for r in c.execute(sql, args)]
    finally:
        c.close()


def _journal(run):
    return _rows(run, "SELECT * FROM team_change ORDER BY seq")


def _site(tmp_path, monkeypatch, text):
    import sitecfg
    p = tmp_path / "server-site.toml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()


# ── 오류 표: 코드마다 하나 ─────────────────────────────────────────────

def test_400_bad_request(run):
    a = run.api
    code, _, out = a.call("POST", "/issues", raw=b"{not json", ctype="application/json")
    assert (code, out["error"], out["fields"]) == (400, "bad_request", [])
    code, _, out = a.post("/issues", {"op_id": "bad op!", "fields": {"title": "x"}, "projects": ["team"]})
    assert (code, out["fields"]) == (400, ["op_id"])
    code, _, out = a.post("/issues", {"fields": {"title": "x", "color": "red"}, "projects": ["team"]})
    assert (code, out["fields"]) == (400, ["fields.color"])
    code, _, out = a.post("/issues", {"fields": {"title": 3}, "projects": ["team"]})
    assert (code, out["fields"]) == (400, ["fields.title"])
    code, _, out = a.post("/issues", {"projects": ["team"]})
    assert (code, out["fields"]) == (400, ["fields"])
    code, _, out = a.post("/issues", {"fields": {"title": "x"}, "src": {"kind": "hacker"}})
    assert (code, out["fields"]) == (400, ["src"])
    iid = a.new_issue()
    code, _, out = a.post(f"/issues/{iid}/logs", {"text": "x", "at": "어제"})
    assert (code, out["fields"]) == (400, ["at"])
    code, _, out = a.changes("x")
    assert (code, out["fields"]) == (400, ["after"])
    code, _, out = a.get("/changes")
    assert (code, out["fields"]) == (400, ["after"])
    code, _, out = a.changes(0, limit=1001)
    assert (code, out["fields"]) == (400, ["limit"])


def test_401_no_token_and_bad_token(run):
    a = run.api
    for kw in ({"token": ""}, {"token": "", "headers": {"Authorization": "Basic abc"}}):
        code, h, out = a.get("/me", **kw)
        assert (code, out["error"], h["WWW-Authenticate"]) == (401, "no_token", "Bearer")
    code, h, out = a.get("/me", token="wdc_nope")
    assert (code, out["error"], h["WWW-Authenticate"]) == (401, "bad_token", "Bearer")
    # 폐기된 토큰과 주인이 꺼진 토큰도 bad_token
    from server import conntoken, people_srv
    tid = conntoken.lookup(run.conn, run.tokens["bob"])["id"]
    uid = conntoken.lookup(run.conn, run.tokens["bob"])["user_id"]
    conntoken.revoke(run.conn, uid, tid)
    assert a.get("/me", who="bob")[2]["error"] == "bad_token"
    uid_a = conntoken.lookup(run.conn, run.tokens["alice"])["user_id"]
    people_srv.add(run.conn, "carol")
    people_srv.set_disabled(run.conn, uid_a, True)
    assert a.get("/me")[2]["error"] == "bad_token"
    # 포털 쿠키는 API 를 열지 않는다
    assert a.get("/me", token="", headers={"Cookie": "wd_session=x"})[0] == 401


def test_404_not_found_and_reserved(run):
    a = run.api
    assert a.get("/issues/999")[2]["error"] == "not_found"
    assert a.post("/issues/999/logs", {"text": "x"})[2]["error"] == "not_found"
    iid = a.new_issue()
    assert a.post(f"/issues/{iid}/decisions/9/answer", {"answer": "x", "answered_by": "user"})[0] == 404
    assert a.post("/todos/77", {"done": True})[0] == 404
    assert a.get("/issues/1/nothing")[0] == 404
    import http.client
    import json
    for path in ("/c/alice/", "/relay/x"):                  # 판 F 자리 — `/api/v1` 밖이라 직접 부른다
        c = http.client.HTTPConnection("127.0.0.1", a.port, timeout=10)
        c.request("GET", path)
        r = c.getresponse()
        assert (r.status, json.loads(r.read())["error"]) == (404, "reserved")
        assert r.getheader("X-Watchdog-Server-Version")
        c.close()


def test_409_op_conflict(run):
    a = run.api
    iid = a.new_issue()
    body = {"op_id": "same-1", "text": "처음"}
    assert a.post(f"/issues/{iid}/logs", body)[0] == 201
    code, _, out = a.post(f"/issues/{iid}/logs", {"op_id": "same-1", "text": "다른 글"})
    assert (code, out["error"]) == (409, "op_conflict")
    other = a.new_issue("다른")
    code, _, out = a.post(f"/issues/{other}/logs", body)          # 같은 본문, 다른 경로
    assert (code, out["error"]) == (409, "op_conflict")
    # 다른 사람의 같은 op_id 는 다른 쓰기다
    assert a.post(f"/issues/{iid}/logs", body, who="bob")[0] == 201


def test_409_already_answered_first_wins(run):
    a = run.api
    iid = a.new_issue()
    _, _, out = a.post(f"/issues/{iid}/decisions", {"title": "고르기", "body": "", "options": ["가", "나"]})
    seq = out["decision"]["seq"]
    code, _, first = a.post(f"/issues/{iid}/decisions/{seq}/answer",
                            {"answer": "가", "answer_opt": 0, "answered_by": "user"})
    assert code == 200 and first["decision"]["answered_login"] == "alice"
    code, _, out = a.post(f"/issues/{iid}/decisions/{seq}/answer",
                          {"answer": "나", "answer_opt": 1, "answered_by": "user"}, who="bob")
    assert (code, out["error"]) == (409, "already_answered")
    assert out["decision"]["answer"] == "가" and out["decision"]["answered_login"] == "alice"
    # 진 쪽은 일지에 아무것도 남기지 않는다
    answers = [r for r in _journal(run) if r["op"] == "answer"]
    assert len(answers) == 1 and answers[0]["by_login"] == "alice"


def test_409_not_open(run):
    a = run.api
    iid = a.new_issue()
    _, _, out = a.post(f"/issues/{iid}/decisions", {"title": "버릴 것", "body": ""})
    seq = out["decision"]["seq"]
    assert a.post(f"/issues/{iid}/decisions/{seq}", {"state": "expired"})[0] == 200
    code, _, out = a.post(f"/issues/{iid}/decisions/{seq}/answer", {"answer": "x", "answered_by": "user"})
    assert (code, out["error"], out["decision"]["state"]) == (409, "not_open", "expired")
    code, _, out = a.post(f"/issues/{iid}/decisions/{seq}", {"state": "dropped"})
    assert (code, out["error"]) == (409, "not_open")


def test_409_cursor_ahead(run):
    a = run.api
    a.new_issue()
    _, _, me = a.get("/me")
    code, _, out = a.changes(me["head"] + 5)
    assert (code, out["error"], out["head"]) == (409, "cursor_ahead", me["head"])
    assert a.changes(me["head"])[0] == 200


def test_410_epoch_changed(run):
    a = run.api
    ep = db.epoch(run.conn)
    assert a.changes(0, headers={"X-Watchdog-Epoch": ep})[0] == 200
    new = db.new_epoch(run.conn)
    code, _, out = a.changes(0, headers={"X-Watchdog-Epoch": ep})
    assert (code, out["error"], out["epoch"]) == (410, "epoch_changed", new)
    code, _, out = a.post("/issues", {"fields": {"title": "x", "size": "S"}, "projects": ["team"]},
                          headers={"X-Watchdog-Epoch": ep})
    assert code == 410
    assert a.changes(0)[2]["epoch"] == new


def test_413_too_large(run):
    big = {"text": "가" * (400 * 1024)}            # utf-8 3바이트 × 40만 → 1 MiB 를 넘는다
    iid = run.api.new_issue()
    code, _, out = run.api.post(f"/issues/{iid}/logs", big)
    assert (code, out["error"], out["limit"]) == (413, "too_large", 1024 * 1024)


def test_415_bad_type(run):
    code, _, out = run.api.call("POST", "/issues", raw=b'{"op_id":"x"}', ctype="text/plain")
    assert (code, out["error"]) == (415, "bad_type")


def test_422_not_team(run):
    a = run.api
    code, _, out = a.post("/issues", {"fields": {"title": "개인", "size": "S"}})
    assert (code, out["error"]) == (422, "not_team")
    code, _, out = a.post("/issues", {"fields": {"title": "꺼진 레포", "size": "S", "tags": "repo:old"}})
    assert (code, out["error"]) == (422, "not_team")
    code, _, out = a.post("/issues", {"fields": {"title": "레포 태그", "size": "S", "tags": "ux,repo:edge"}})
    assert code == 201 and out["issue"]["tags"] == "ux,repo:edge"
    # 태그를 떼도 팀에 남는다(작성자 판단 3)
    iid = out["issue"]["id"]
    assert a.post(f"/issues/{iid}", {"fields": {"tags": ""}})[0] == 200


def test_422_personal_ref(run):
    a = run.api
    code, _, out = a.post("/issues", {"fields": {"title": "자식", "size": "S", "parent_id": 20001},
                                      "projects": ["team"]})
    assert (code, out["error"], out["ids"]) == (422, "personal_ref", [20001])
    iid = a.new_issue()
    code, _, out = a.post(f"/issues/{iid}", {"fields": {"parent_id": 20002}})
    assert (code, out["ids"]) == (422, [20002])
    code, _, out = a.post(f"/issues/{iid}/deps", {"deps": [20003, iid + 0]})
    assert (code, out["error"], out["ids"]) == (422, "personal_ref", [20003])
    parent = a.new_issue("부모")
    code, _, out = a.post(f"/issues/{iid}", {"fields": {"parent_id": parent}})
    assert code == 200 and out["fields"] == ["parent_id"] and out["issue"]["parent_id"] == parent


def test_422_unknown_project_and_person(run):
    a = run.api
    code, _, out = a.post("/issues", {"fields": {"title": "x", "size": "S"}, "projects": ["nope"]})
    assert (code, out["error"]) == (422, "unknown_project")
    code, _, out = a.post("/issues", {"fields": {"title": "x", "size": "S", "assignee": "mallory"},
                                      "projects": ["team"]})
    assert (code, out["error"]) == (422, "unknown_person")
    iid = a.new_issue()
    assert a.post(f"/issues/{iid}/projects", {"projects": ["team", "ghost"]})[2]["error"] == "unknown_project"
    code, _, out = a.post(f"/issues/{iid}", {"fields": {"assignee": "BOB"}})
    assert code == 200 and out["issue"]["assignee"] == "bob"


def test_422_rejected_with_domains(run):
    a = run.api
    code, _, out = a.post("/issues", {"fields": {"title": "x", "size": "S", "state": "zzz"}, "projects": ["team"]})
    assert (code, out["error"]) == (422, "rejected") and "open" in out["domains"]["state"]
    code, _, out = a.post("/issues", {"fields": {"title": "크기 없음"}, "projects": ["team"]})
    assert (code, out["error"]) == (422, "rejected") and out["domains"]["size"] == ["S", "M", "L"]
    code, _, out = a.post("/issues", {"fields": {"title": "  ", "size": "S"}, "projects": ["team"]})
    assert code == 422
    x, y = a.new_issue("x"), a.new_issue("y")
    code, _, out = a.post(f"/issues/{x}", {"fields": {"title": " "}})
    assert (code, out["error"]) == (422, "rejected")
    assert a.post(f"/issues/{x}/deps", {"deps": [y]})[0] == 200
    code, _, out = a.post(f"/issues/{y}/deps", {"deps": [x]})          # 순환
    assert (code, out["error"]) == (422, "rejected") and "순환" in out["message"]
    code, _, out = a.post(f"/issues/{x}/decisions", {"title": "d", "body": "", "step": "춤"})
    assert (code, out["error"]) == (422, "rejected") and "구현" in out["domains"]["step"]


def test_500_io_error_drops_the_tx(run, monkeypatch):
    a = run.api
    iid = a.new_issue()
    before = _journal(run)

    def boom(self, *args, **kw):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(journal.Journal, "add", boom)
    code, _, out = a.post(f"/issues/{iid}/logs", {"text": "안 남는다"})
    assert (code, out["error"]) == (500, "io_error")
    assert _journal(run) == before
    assert _rows(run, "SELECT COUNT(*) n FROM issue_log WHERE text='안 남는다'")[0]["n"] == 0


def test_huge_or_negative_integers_are_400_not_a_dropped_connection(run):
    """64비트 밖 정수는 sqlite 에 닿기 전에 400 `bad_request` — 전에는 OverflowError 로 연결이 끊겼다(응답 없음)."""
    a = run.api
    iid = a.new_issue()
    before = _journal(run)
    code, h, out = a.post("/issues/99999999999999999999999/logs", {"text": "x"})
    assert (code, out["error"], out["fields"]) == (400, "bad_request", ["path"]) and h["X-Watchdog-Server-Version"]
    code, _, out = a.get("/issues/99999999999999999999999")
    assert (code, out["fields"]) == (400, ["path"])
    for key, value in (("default_opt", 10 ** 30), ("default_opt", -1), ("carried_from", 2 ** 63)):
        code, _, out = a.post(f"/issues/{iid}/decisions", {"title": "고를 것", "options": ["가", "나"], key: value})
        assert (code, out["error"], out["fields"]) == (400, "bad_request", [key]), (key, value)
    code, _, out = a.post(f"/issues/{iid}", {"fields": {"parent_id": 2 ** 63}})
    assert (code, out["fields"]) == (400, ["fields.parent_id"])
    code, _, out = a.post(f"/issues/{iid}/deps", {"deps": [10 ** 30]})
    assert (code, out["fields"]) == (400, ["deps"])
    code, _, out = a.changes(10 ** 30)
    assert (code, out["fields"]) == (400, ["after"])
    assert _journal(run) == before
    code, _, out = a.post(f"/issues/{iid}", {"fields": {"parent_id": 2 ** 63 - 1}})   # 경계 안 — 정수로는 받는다
    assert (code, out["error"]) == (422, "personal_ref")


def test_unexpected_error_is_500_internal_and_drops_the_tx(run, monkeypatch, capsys):
    a = run.api
    iid = a.new_issue()
    before = _journal(run)

    def boom(self, *args, **kw):
        raise RuntimeError("뜻밖의 실패")
    with monkeypatch.context() as m:
        m.setattr(journal.Journal, "add", boom)
        code, h, out = a.post(f"/issues/{iid}/logs", {"text": "안 남는다"})
    assert (code, out["error"]) == (500, "internal") and h["X-Watchdog-Server-Version"]
    assert "RuntimeError" in capsys.readouterr().err                  # 자취는 서버 로그에 남는다
    assert _journal(run) == before
    assert _rows(run, "SELECT COUNT(*) n FROM issue_log WHERE text='안 남는다'")[0]["n"] == 0
    code, _, _ = a.post(f"/issues/{iid}/logs", {"text": "다음 쓰기"})   # 잠금이 풀렸다
    assert code == 201


def test_bad_site_ceiling_is_500_internal(run, tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, "[server.ceilings]\nissue = \"many\"\n")
    code, _, out = run.api.post("/issues", {"fields": {"title": "x", "size": "S"}, "projects": ["team"]})
    assert (code, out["error"]) == (500, "internal")


def test_503_db_busy(run, monkeypatch):
    a = run.api
    iid = a.new_issue()
    a.get("/me")                         # 토큰 touch 를 먼저 끝낸다
    monkeypatch.setattr(tracker, "BUSY_TIMEOUT_SEC", 0.2)
    holder = sqlite3.connect(tracker.DB_PATH, timeout=0.2)
    holder.execute("BEGIN IMMEDIATE")
    try:
        code, h, out = a.post(f"/issues/{iid}/logs", {"text": "잠금"})
    finally:
        holder.rollback()
        holder.close()
    assert (code, out["error"], h["Retry-After"]) == (503, "db_busy", "5")


def test_server_version_header_on_every_response(run):
    a = run.api
    seen = []
    iid = a.new_issue()
    for call in (lambda: a.get("/health", token=""), lambda: a.get("/me"), lambda: a.get("/me", token=""),
                 lambda: a.get("/issues/9999"), lambda: a.changes(0), lambda: a.changes(10 ** 6),
                 lambda: a.post(f"/issues/{iid}/logs", {"text": "x"}),
                 lambda: a.call("POST", "/issues", raw=b"x", ctype="text/plain"),
                 lambda: a.get("/nowhere")):
        code, h, _ = call()
        seen.append((code, h.get("X-Watchdog-Server-Version")))
    assert all(v for _, v in seen), seen
    assert {c for c, _ in seen} >= {200, 201, 401, 404, 409, 415}


# ── 고치기·답하기 규칙 ─────────────────────────────────────────────────

def test_field_level_late_arrival(run):
    a = run.api
    iid = a.new_issue("처음", prio="normal")
    code, _, one = a.post(f"/issues/{iid}", {"fields": {"title": "앨리스 제목"}})
    code2, _, two = a.post(f"/issues/{iid}", {"fields": {"prio": "high"}}, who="bob")
    assert (code, code2) == (200, 200) and one["fields"] == ["title"] and two["fields"] == ["prio"]
    _, _, got = a.get(f"/issues/{iid}")
    assert (got["issue"]["title"], got["issue"]["prio"]) == ("앨리스 제목", "high")
    # 같은 칸은 나중에 온 것이 이긴다
    a.post(f"/issues/{iid}", {"fields": {"title": "bob 제목"}}, who="bob")
    assert a.get(f"/issues/{iid}")[2]["issue"]["title"] == "bob 제목"
    updates = [r for r in _journal(run) if r["entity"] == "issue" and r["op"] == "update"]
    assert [(r["by_login"], r["fields"]) for r in updates] == [
        ("alice", '["title"]'), ("bob", '["prio"]'), ("bob", '["title"]')]


def test_same_value_is_no_change(run):
    a = run.api
    iid = a.new_issue("그대로", tags="a,b")
    n = len(_journal(run))
    before = a.get(f"/issues/{iid}")[2]["issue"]
    code, _, out = a.post(f"/issues/{iid}", {"fields": {"title": " 그대로 ", "tags": "a, b", "prio": "normal"}})
    assert code == 200 and out["fields"] == [] and out["seq"] is None
    assert len(_journal(run)) == n
    assert a.get(f"/issues/{iid}")[2]["issue"]["updated"] == before["updated"]


def test_closed_login_follows_done(run):
    a = run.api
    iid = a.new_issue()
    _, _, out = a.post(f"/issues/{iid}", {"fields": {"state": "done", "end_kind": "완료"}}, who="bob")
    assert out["issue"]["closed_login"] == "bob" and "closed_login" in out["fields"]
    _, _, out = a.post(f"/issues/{iid}", {"fields": {"state": "open"}})
    assert out["issue"]["closed_login"] == "" and out["issue"]["end_kind"] == ""


def test_created_login_and_promoted_from(run):
    a = run.api
    code, _, out = a.post("/issues", {"fields": {"title": "올림", "size": "M", "assignee": "bob",
                                                 "launch_model": "opus", "launch_effort": "high",
                                                 "end_kind": ""},
                                      "projects": ["team"], "promoted_from": 20555}, who="bob")
    assert code == 201
    issue = out["issue"]
    assert (issue["created_login"], issue["assignee"], issue["launch_model"], issue["launch_effort"]) == \
        ("bob", "bob", "opus", "high")
    assert "promoted_from" not in issue
    create = [r for r in _journal(run) if r["entity"] == "issue" and r["op"] == "create"][0]
    import json
    assert json.loads(create["data"])["promoted_from"] == 20555


@pytest.mark.parametrize("kind, owner", [("sync", "claude"), ("web", "claude"), ("cli", ""), (None, "")])
def test_owner_gate_follows_src(run, kind, owner):
    """`sync` 는 콘솔이 이미 문턱을 거른 쓰기라 `owner='claude'` 가 남는다. `cli`·출처 없음은 제안으로 접힌다."""
    src = {"kind": kind, "detail": "보낼 칸"} if kind else None
    iid = run.api.new_issue("맡김", owner="claude", src=src)
    row = _rows(run, "SELECT owner, owner_hint, src_kind FROM issue WHERE id=?", (iid,))[0]
    assert row["owner"] == owner
    assert row["src_kind"] == (kind or "direct")
    if not owner:
        assert row["owner_hint"] == "claude"
    via = [r["via"] for r in _journal(run) if r["entity"] == "issue"]
    assert via == [kind or "direct"]


def test_decision_three_branches_and_step(run):
    a = run.api
    iid = a.new_issue()
    # 1) log_text — 로그와 결정이 한 트랜잭션
    code, _, one = a.post(f"/issues/{iid}/decisions", {"log_text": "고를 것 — 1) 가 2) 나", "title": "고를 것",
                                                        "body": "배경", "options": ["가", "나"], "default_opt": 1,
                                                        "default_note": "나가 무난", "step": "설계"})
    assert code == 201
    assert one["log"]["text"] == "[결정 필요] 고를 것 — 1) 가 2) 나"
    assert one["decision"]["log_id"] == one["log"]["id"] and one["decision"]["step"] == "설계"
    assert one["decision"]["options"][:2] == ["가", "나"] and one["decision"]["default_opt"] == 1
    rows = [r for r in _journal(run) if r["tx"] == r["tx"] and r["entity"] in ("log", "decision")]
    assert len({r["tx"] for r in rows}) == 1 and [r["entity"] for r in rows] == ["log", "decision"]
    # 2) log_id — 먼저 올라간 로그에 묶는다(같은 줄을 두 번 만들지 않는다)
    _, _, log = a.post(f"/issues/{iid}/logs", {"text": "[결정 필요] 둘째"})
    n_logs = len(a.get(f"/issues/{iid}")[2]["logs"])
    code, _, two = a.post(f"/issues/{iid}/decisions", {"log_id": log["log"]["id"], "title": "둘째", "body": ""})
    assert code == 201 and two["log"] is None and two["decision"]["log_id"] == log["log"]["id"]
    assert len(a.get(f"/issues/{iid}")[2]["logs"]) == n_logs
    assert two["decision"]["seq"] == one["decision"]["seq"] + 1
    # 다른 이슈의 로그면 rejected, 이미 결정에 묶인 로그도 rejected
    other = a.new_issue("남")
    _, _, olog = a.post(f"/issues/{other}/logs", {"text": "남의 줄"})
    assert a.post(f"/issues/{iid}/decisions", {"log_id": olog["log"]["id"], "title": "x", "body": ""})[0] == 422
    assert a.post(f"/issues/{iid}/decisions", {"log_id": log["log"]["id"], "title": "x", "body": ""})[0] == 422
    assert a.post(f"/issues/{iid}/decisions", {"log_id": 1, "log_text": "x", "title": "x"})[0] == 400
    # 3) 둘 다 없음 — 로그 없는 결정
    code, _, three = a.post(f"/issues/{iid}/decisions", {"title": "셋째", "body": "", "carried_from":
                                                          one["decision"]["id"], "at": "2026-01-02T03:04:05"})
    assert code == 201 and three["log"] is None and three["decision"]["log_id"] is None
    assert three["decision"]["created"] == "2026-01-02T03:04:05"
    assert three["decision"]["carried_from"] == one["decision"]["id"]


def test_decision_carried_to(run):
    a = run.api
    iid = a.new_issue()
    _, _, d1 = a.post(f"/issues/{iid}/decisions", {"title": "옛", "body": ""})
    _, _, d2 = a.post(f"/issues/{iid}/decisions", {"title": "새", "body": ""})
    code, _, out = a.post(f"/issues/{iid}/decisions/{d1['decision']['seq']}",
                          {"state": "carried", "carried_to": d2["decision"]["id"]})
    assert code == 200 and out["decision"]["carried_to"] == d2["decision"]["id"]
    assert out["decision"]["state"] == "carried"


def test_log_src_kind_and_detail(run):
    a = run.api
    iid = a.new_issue()
    _, _, out = a.post(f"/issues/{iid}/logs", {"text": "세션 보고", "at": "2026-11-30T09:00:00",
                                               "src": {"kind": "session", "detail": "bin/issue-log"}})
    log = out["log"]
    assert (log["src_kind"], log["src_detail"], log["by"], log["at"]) == \
        ("session", "bin/issue-log", "alice", "2026-11-30T09:00:00")
    change = [c for c in a.changes(0)[2]["changes"] if c["entity"] == "log"][0]
    assert (change["data"]["src_kind"], change["data"]["src_detail"], change["via"]) == \
        ("session", "bin/issue-log", "session")
    got = a.get(f"/issues/{iid}")[2]["logs"]
    assert got == [log]


def test_commit_dup_and_bad_sha(run):
    a = run.api
    iid = a.new_issue()
    body = {"sha": SHA.upper(), "subject": "첫", "at": "2026-12-01T00:00:00", "branch": "b", "source": "cli",
            "gh_repo": ""}
    assert a.post(f"/issues/{iid}/commits", body)[0] == 201
    n = len(_journal(run))
    code, _, out = a.post(f"/issues/{iid}/commits", {**body, "gh_repo": "org/edge"})
    assert (code, out["dup"], out["seq"]) == (200, True, None)
    assert out["commit"]["gh_repo"] == ""          # 보강도 안 한다 — 일지에 없는 변경이 된다
    assert len(_journal(run)) == n
    assert a.post(f"/issues/{iid}/commits", {**body, "sha": "xyz"})[2]["error"] == "rejected"


def test_projects_and_deps_replace_whole(run):
    a = run.api
    iid = a.new_issue()
    d1, d2 = a.new_issue("d1"), a.new_issue("d2")
    assert a.post(f"/issues/{iid}/deps", {"deps": [d1, d2]})[2]["deps"] == [d1, d2]
    assert a.post(f"/issues/{iid}/deps", {"deps": [d2]})[2]["deps"] == [d2]
    code, _, out = a.post(f"/issues/{iid}/deps", {"deps": [d2]})
    assert out["seq"] is None
    assert a.post(f"/issues/{iid}/projects", {"projects": []})[2]["projects"] == []
    assert a.get(f"/issues/{iid}")[2]["projects"] == []


def test_todo_done_and_undone(run):
    a = run.api
    iid = a.new_issue()
    rid = tracker.add_report(run.conn, iid, "r", 1, todos=[("확인", "본다")])
    tid = tracker.report_todos(run.conn, rid)[0]["id"]
    _, _, out = a.post(f"/todos/{tid}", {"done": True}, who="bob")
    assert out["todo"]["done_login"] == "bob" and out["todo"]["done_at"]
    _, _, again = a.post(f"/todos/{tid}", {"done": True})
    assert again["seq"] is None and again["todo"]["done_login"] == "bob"
    _, _, out = a.post(f"/todos/{tid}", {"done": False})
    assert (out["todo"]["done_login"], out["todo"]["done_at"]) == ("", None)
    assert a.post(f"/todos/{tid}", {"done": "yes"})[0] == 400


# ── 번호 상한 ─────────────────────────────────────────────────────────

def test_id_ceiling_issue_log_decision_commit(run, tmp_path, monkeypatch):
    a = run.api
    iid = a.new_issue()
    a.post(f"/issues/{iid}/logs", {"text": "한 줄"})
    a.post(f"/issues/{iid}/decisions", {"title": "d", "body": ""})
    a.post(f"/issues/{iid}/commits", {"sha": SHA})
    _site(tmp_path, monkeypatch, "[server.ceilings]\nissue = 1\nissue_log = 1\nissue_decision = 1\n"
                                 "issue_commit = 1\n")
    cases = [
        ("issue", lambda: a.post("/issues", {"fields": {"title": "넘침", "size": "S"}, "projects": ["team"]})),
        ("issue_log", lambda: a.post(f"/issues/{iid}/logs", {"text": "넘침"})),
        ("issue_log", lambda: a.post(f"/issues/{iid}/decisions", {"log_text": "x", "title": "d", "body": ""})),
        ("issue_decision", lambda: a.post(f"/issues/{iid}/decisions", {"title": "d2", "body": ""})),
        ("issue_commit", lambda: a.post(f"/issues/{iid}/commits", {"sha": "f" * 40})),
    ]
    n = len(_journal(run))
    for table, call in cases:
        code, _, out = call()
        assert (code, out["error"], out["table"], out["ceiling"]) == (409, "id_ceiling", table, 1), (table, out)
    assert len(_journal(run)) == n


# ── 같은 쓰기 두 번 ───────────────────────────────────────────────────

def test_resend_same_op_id_replays_without_writing(run):
    a = run.api
    body = {"op_id": "create-1", "fields": {"title": "한 번만", "size": "S"}, "projects": ["team"]}
    code, _, first = a.post("/issues", body)
    n = len(_journal(run))
    code2, _, again = a.post("/issues", body)
    assert (code, code2) == (201, 201)
    assert again.pop("replayed") is True and again == first
    assert "replayed" not in first
    assert len(_journal(run)) == n
    assert _rows(run, "SELECT COUNT(*) n FROM issue WHERE title='한 번만'")[0]["n"] == 1
    # 바뀐 것이 없던 쓰기도 같은 답을 되받는다
    iid = first["issue"]["id"]
    same = {"op_id": "noop-1", "fields": {"title": "한 번만"}}
    _, _, out = a.post(f"/issues/{iid}", same)
    _, _, out2 = a.post(f"/issues/{iid}", same)
    assert out2.pop("replayed") is True and out2 == out


def test_replay_carries_the_current_epoch(run):
    """다시 보내기의 응답도 공통 칸 `epoch` 는 지금 세대다(2.3 「응답의 공통 칸」) — 적어 둔 옛 세대가 아니다."""
    a = run.api
    body = {"op_id": "epoch-1", "fields": {"title": "세대", "size": "S"}, "projects": ["team"]}
    _, _, first = a.post("/issues", body)
    iid = first["issue"]["id"]
    same = {"op_id": "epoch-noop", "fields": {"title": "세대"}}
    _, _, noop = a.post(f"/issues/{iid}", same)
    c = run.db()
    try:
        new = db.new_epoch(c)
    finally:
        c.close()
    assert new != first["epoch"]
    _, _, again = a.post("/issues", body)
    _, _, noop2 = a.post(f"/issues/{iid}", same)
    assert again.pop("replayed") is True and noop2.pop("replayed") is True
    assert again["epoch"] == noop2["epoch"] == new
    assert {**again, "epoch": first["epoch"]} == first and {**noop2, "epoch": noop["epoch"]} == noop


def test_op_seen_keeps_thirty_days(run):
    a = run.api
    iid = a.new_issue()
    a.post(f"/issues/{iid}/logs", {"op_id": "old-op", "text": "옛"})
    run.conn.execute("UPDATE op_seen SET at='2000-01-01T00:00:00' WHERE op_id='old-op'")
    run.conn.commit()
    a.post(f"/issues/{iid}/logs", {"text": "다른 쓰기가 오래된 기록을 걷는다"})
    assert _rows(run, "SELECT COUNT(*) n FROM op_seen WHERE op_id='old-op'")[0]["n"] == 0


# ── 받기 ──────────────────────────────────────────────────────────────

def test_changes_pages_keep_a_tx_together(run):
    a = run.api
    iid = a.new_issue()                                       # 이슈 + 프로젝트 = 한 묶음 두 행
    a.post(f"/issues/{iid}/logs", {"text": "줄"})
    a.post(f"/issues/{iid}/decisions", {"log_text": "고를 것", "title": "고를 것", "body": ""})
    a.post(f"/issues/{iid}", {"fields": {"prio": "high"}})
    head = a.get("/me")[2]["head"]
    assert head == 6
    got, after, pages = [], 0, []
    while True:
        code, _, out = a.changes(after, limit=1)
        assert code == 200
        pages.append([c["seq"] for c in out["changes"]])
        got += out["changes"]
        assert out["next"] == (out["changes"][-1]["seq"] if out["changes"] else after)
        assert out["head"] == head and out["more"] == (head > out["next"])
        after = out["next"]
        if not out["more"]:
            break
    # 순번은 빈틈없이 1..head, 한 묶음은 한 페이지에
    assert [c["seq"] for c in got] == list(range(1, head + 1))
    assert pages == [[1, 2], [3], [4, 5], [6]]
    for page in pages:
        assert len({c["tx"] for c in got if c["seq"] in page}) == 1
    entities = [(c["entity"], c["op"]) for c in got]
    assert entities == [("issue", "create"), ("issue_projects", "set"), ("log", "append"), ("log", "append"),
                        ("decision", "create"), ("issue", "update")]
    # 변경이 없으면 next 는 after 그대로
    _, _, out = a.changes(head)
    assert (out["changes"], out["next"], out["more"]) == ([], head, False)
    _, _, out = a.changes(0, limit=1000)
    assert len(out["changes"]) == head and out["more"] is False


def test_sync_seq_and_journal_identity(run):
    a = run.api
    iid = a.new_issue()
    _, _, out = a.post(f"/issues/{iid}/logs", {"text": "줄"})
    issue = a.get(f"/issues/{iid}")[2]
    assert issue["seq"] == out["seq"] == issue["issue"]["sync_seq"]
    rows = _journal(run)
    assert all(r["by_login"] == "alice" and r["by_user"] for r in rows)
    create = rows[0]
    import json
    assert json.loads(create["data"])["sync_seq"] == create["seq"]
    assert json.loads(create["data"])["created_login"] == "alice"


def test_journal_rejects_server_setting_keys(run):
    j = journal.Journal(run.conn, user_id=1, login="x", via="web")
    with pytest.raises(ValueError):
        with db.tx(run.conn):
            j.add("setting", "upsert", "server.epoch", data={"key": "server.epoch", "value": "x"})


def test_new_issue_lands_with_op_id_only_once_under_two_people(run):
    """같은 op_id 라도 사람이 다르면 따로 센다 — (사람, op_id) 가 열쇠다."""
    a = run.api
    body = {"op_id": "shared", "fields": {"title": "둘", "size": "S"}, "projects": ["team"]}
    assert a.post("/issues", body)[0] == 201 and a.post("/issues", body, who="bob")[0] == 201
    assert _rows(run, "SELECT COUNT(*) n FROM issue WHERE title='둘'")[0]["n"] == 2
    assert op()           # 도우미가 op_id 를 매번 새로 만든다


def test_write_without_journal_row_is_rolled_back(run):
    """일지에 없는 변경은 없다 — `cli` 가 `owner=claude` 를 보내면 `tracker.update` 는 담당 대신 제안(`owner_hint`)과
    `updated` 를 쓰지만 계약의 칸은 그대로라 일지 행이 없다. 그러면 그 쓰기까지 통째로 버린다."""
    a = run.api
    iid = a.new_issue("제안")
    before = _rows(run, "SELECT owner, owner_hint, updated FROM issue WHERE id=?", (iid,))[0]
    code, _, out = a.post(f"/issues/{iid}", {"fields": {"owner": "claude"}, "src": {"kind": "cli", "detail": ""}})
    assert (code, out["fields"], out["seq"]) == (200, [], None)
    assert _rows(run, "SELECT owner, owner_hint, updated FROM issue WHERE id=?", (iid,))[0] == before
