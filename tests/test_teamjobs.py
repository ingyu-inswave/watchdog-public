"""팀 작업 콘솔 쪽(이슈 #20223 판 3, 계획 Task 4·5) — 순수 판정, 사본 읽기·쓰기, 목록 읽기 tick, 손잡이 요청. 망은 `FakeApi` 로 막는다."""
import json
import sqlite3

import pytest

import team_fixture
import teamjobs
import teamschema
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    yield c
    c.close()


def job(jid=7, **kw):
    base = {"id": jid, "repo": "rk", "key": "collect", "name": "수집", "unit": "collect.service", "timeout_s": 600, "note": "",
            "enabled": 1, "last_result": "ok", "last_at": "2026-12-14T21:00:00", "prev_result": None,
            "schedules": [{"id": 1, "dow": "1,2,3,4,5", "at": "21:00", "every_min": None, "enabled": 1}],
            "created_at": "2026-12-10T00:00:00", "updated_at": "2026-12-14T21:00:00",
            "running_since": None, "run_now_at": None, "overdue_slot": None}
    return base | kw


# ── 상태 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kw,want", [
    ({}, "on"),
    ({"enabled": 0}, "off"),
    ({"enabled": 0, "last_result": "fail", "running_since": "x"}, "off"),
    ({"last_result": "fail"}, "fail"),
    ({"last_result": "timeout"}, "fail"),
    ({"last_result": "missed"}, "missed"),
    ({"overdue_slot": "2026-12-14T21:00"}, "missed"),
    ({"run_now_at": "2026-12-14T21:10:00"}, "queued"),
    ({"running_since": "2026-12-14T21:00:05", "last_result": "fail"}, "running"),
    ({"overdue_slot": "x", "run_now_at": "y"}, "missed"),
])
def test_state(kw, want):
    assert teamjobs.state(job(**kw)) == want


# ── 실패 알림 판정(일지 행) ───────────────────────────────────────────

def test_result_notice_fail_with_prev_ok():
    got = teamjobs.result_notice(job(last_result="fail", prev_result="ok"), ["last_result", "prev_result", "last_at"])
    title, body, url, dedup = got
    assert title == "수집 팀 작업 실패" and url.endswith("/batch#place-rk") and "실패" in body
    assert dedup.startswith("tjob:7:fail:")


def test_result_notice_missed_has_missed_title():
    got = teamjobs.result_notice(job(last_result="missed", prev_result="ok"), ["last_result"])
    assert got[0] == "수집 팀 작업 놓침"


def test_one_miss_is_one_notice():
    """목록에서 먼저 본 연락 없는 차례 알림과, 나중에 차례 요청이 같은 끊김을 놓침으로 적은 일지 행의 알림은 키가 같다(I3 a).
    실패·시한 넘김은 차례 키로 합치지 않는다 — 다른 실패는 따로 알린다."""
    over = teamjobs.overdue_notice(job(overdue_slot="2026-12-14 21:00"), None)
    late = teamjobs.result_notice(job(last_result="missed", prev_result="ok", missed_slot="2026-12-14 21:00",
                                      last_at="2026-12-15T09:00:00"), ["last_result", "missed_slot"])
    assert over[3] == late[3] == "tjob_missed:7:2026-12-14 21:00"
    a = teamjobs.result_notice(job(last_result="fail", prev_result="ok", last_at="2026-12-14T21:05:00"), ["last_result"])
    b = teamjobs.result_notice(job(last_result="fail", prev_result="ok", last_at="2026-12-15T21:05:00"), ["last_result"])
    assert a[3] != b[3] and a[3].startswith("tjob:7:fail:")
    # 옛 서버(missed_slot 없음)는 끝난 때로 가른다
    assert teamjobs.result_notice(job(last_result="missed", prev_result="ok"), ["last_result"])[3] == \
        "tjob_missed:7:2026-12-14T21:00:00"


def test_result_notice_rules():
    f = ["last_result", "prev_result", "last_at"]
    assert teamjobs.result_notice(job(last_result="fail", prev_result="fail"), f) is None          # 같은 나쁜 결과
    assert teamjobs.result_notice(job(last_result="ok", prev_result="fail"), f) is None            # 회복
    assert teamjobs.result_notice(job(last_result="fail", prev_result=None), f) is not None        # 앞 결과 없던 첫 실패
    # 나쁜 결과끼리(실패·시한 넘김·놓침)는 한 무리 — 나쁜 → 나쁜 은 알리지 않는다(I3 b)
    for new, prev in (("fail", "missed"), ("timeout", "fail"), ("missed", "timeout"), ("fail", "timeout")):
        assert teamjobs.result_notice(job(last_result=new, prev_result=prev), f) is None, (new, prev)
    assert teamjobs.result_notice(job(last_result="timeout", prev_result=""), f) is not None
    assert teamjobs.result_notice(job(last_result="fail", prev_result="ok", enabled=0), f) is None  # 꺼진 작업
    # 켜기·일정 바뀜 행도 prev_result 를 싣지만 last_result 가 fields 에 없으면 알리지 않는다
    assert teamjobs.result_notice(job(last_result="fail", prev_result="ok"), ["enabled"]) is None
    assert teamjobs.result_notice(job(last_result="fail", prev_result="ok"), []) is None


def test_overdue_notice_only_when_new():
    j = job(overdue_slot="2026-12-14T21:00")
    assert teamjobs.overdue_notice(j, None)[0] == "수집 팀 작업 놓침"
    assert teamjobs.overdue_notice(j, "2026-12-14T21:00") is None
    assert teamjobs.overdue_notice(j, "2026-12-13T21:00") is not None
    assert teamjobs.overdue_notice(job(overdue_slot=None), None) is None
    assert teamjobs.overdue_notice(job(overdue_slot="x", enabled=0), None) is None


# ── 사본 ──────────────────────────────────────────────────────────────

def test_rows_group_by_repo_with_state(conn):
    assert teamjobs.rows(conn) == {}
    with teamschema.applying(conn, "t"):
        teamjobs.upsert_journal(conn, job(7))
        teamjobs.upsert_journal(conn, job(8, key="b", name="나", last_result="fail"))
        teamjobs.upsert_journal(conn, job(3, repo="aa", key="c", name="다"))
    got = teamjobs.rows(conn)
    assert list(got) == ["aa", "rk"]
    assert [r["id"] for r in got["rk"]] == [7, 8]
    assert got["rk"][1]["state"] == "fail" and got["rk"][0]["schedules"][0]["at"] == "21:00"


def test_journal_upsert_keeps_live_columns(conn):
    teamjobs.store(conn, job(7, running_since="2026-12-14T21:00:05", overdue_slot="S"))
    teamjobs.upsert_journal(conn, job(7, name="수집 둘"))
    r = teamjobs.one(conn, 7)
    assert r["name"] == "수집 둘" and r["running_since"] == "2026-12-14T21:00:05" and r["overdue_slot"] == "S"


def test_ensure_tjob_adds_table_to_joined_console_only(conn):
    conn.execute("DROP TABLE team_tjob")
    teamschema.ensure_tjob(conn)
    assert conn.execute("SELECT COUNT(*) FROM team_tjob").fetchone()[0] == 0
    c2 = sqlite3.connect(":memory:")                      # 합류 안 한 DB — 표를 만들지 않는다
    teamschema.ensure_tjob(c2)
    assert c2.execute("SELECT 1 FROM sqlite_master WHERE name='team_tjob'").fetchone() is None


def test_rows_without_table_is_empty():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    assert teamjobs.rows(c) == {}


# ── 목록 읽기(tick) ───────────────────────────────────────────────────

def _api(monkeypatch, jobs, role="member", code=200):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/me", 200, {"login": "alice", "role": role})
    api.on("GET", "/teamjobs", code, {"jobs": jobs} if code == 200 else {"error": "not_found"})
    return api


def test_refresh_first_time_is_quiet(conn, monkeypatch):
    """새로 합류한 콘솔의 첫 목록 읽기는 이미 있던 연락 없는 차례를 알리지 않는다(첫 따라잡기와 같다, m3)."""
    sent = []
    emit = lambda kind, title, **kw: sent.append(title)                  # noqa: E731
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/me", 200, {"role": "member"})
    api.on("GET", "/teamjobs", 200, {"jobs": [job(7, overdue_slot="S1")]})
    api.on("GET", "/teamjobs", 200, {"jobs": [job(7, overdue_slot="S1")]})
    api.on("GET", "/teamjobs", 200, {"jobs": [job(7, overdue_slot="S2")]})
    assert [teamjobs.refresh(conn, emit=emit) for _ in range(3)] == [0, 0, 1]
    assert teamjobs.one(conn, 7)["overdue_slot"] == "S2"


def _not_first(conn):
    teamjobs._set(conn, teamjobs.API_KEY, "ok")                          # 앞서 한 번 읽은 콘솔


def test_refresh_stores_live_state_role_and_notifies_once(conn, monkeypatch):
    _not_first(conn)
    sent = []
    emit = lambda kind, title, **kw: sent.append((kind, title, kw))      # noqa: E731
    _api(monkeypatch, [job(7, overdue_slot="2026-12-14T21:00"), job(8, key="b", name="나", enabled=0, overdue_slot="Z")],
         role="admin")
    assert teamjobs.refresh(conn, emit=emit) == 1
    assert [s[1] for s in sent] == ["수집 팀 작업 놓침"] and sent[0][2]["url"].endswith("/batch#place-rk")
    assert teamjobs.my_role(conn) == "admin" and teamjobs.jobs_api(conn) == "ok"
    assert teamjobs.one(conn, 7)["state"] == "missed"
    assert teamjobs.refresh(conn, emit=emit) == 0                        # 같은 차례는 되풀이하지 않는다
    assert len(sent) == 1


def test_refresh_new_overdue_after_clear(conn, monkeypatch):
    _not_first(conn)
    sent = []
    emit = lambda kind, title, **kw: sent.append(title)                  # noqa: E731
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/me", 200, {"role": "member"})
    api.on("GET", "/teamjobs", 200, {"jobs": [job(7, overdue_slot="S1")]})
    api.on("GET", "/teamjobs", 200, {"jobs": [job(7)]})
    api.on("GET", "/teamjobs", 200, {"jobs": [job(7, overdue_slot="S2")]})
    assert [teamjobs.refresh(conn, emit=emit) for _ in range(3)] == [1, 0, 1]


def test_refresh_old_server_and_down(conn, monkeypatch):
    _api(monkeypatch, [], code=404)
    assert teamjobs.refresh(conn) == 0 and teamjobs.jobs_api(conn) == "old"


def test_refresh_net_error_keeps_copy(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)                                    # 맞는 답 없음 = 못 닿음
    teamjobs.store(conn, job(7, overdue_slot="S"))
    conn.commit()
    assert teamjobs.refresh(conn) == 0
    assert teamjobs.one(conn, 7)["overdue_slot"] == "S"


def test_refresh_not_joined_does_nothing(monkeypatch):
    c = tracker.connect()
    try:
        api = team_fixture.FakeApi(monkeypatch)
        assert teamjobs.refresh(c) == 0 and api.calls == []
    finally:
        c.close()


# ── 도는 중 다시 읽기(이슈 #20427) ─────────────────────────────────────

def test_refresh_live_rereads_only_while_running(conn, monkeypatch):
    """끝난 팀 작업이 다음 배치 tick(최대 10분)까지 「도는 중」으로 남지 않게 — 사본에 도는 중·대기 작업이 있을 때만,
    `LIVE_EVERY` 초에 한 번 목록만 다시 읽는다(`/me` 는 안 부른다). 도는 작업이 없으면 망을 부르지 않는다."""
    _not_first(conn)
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/teamjobs", 200, {"jobs": [job(7)]})
    teamjobs.store(conn, job(7))
    conn.commit()
    assert teamjobs.refresh_live(conn, now="2026-12-15T07:40:30") == 0 and api.calls == []   # 도는 작업 없음
    teamjobs.store(conn, job(7, running_since="2026-12-15T07:40:01"))
    conn.commit()
    assert teamjobs.one(conn, 7)["state"] == "running"
    teamjobs.refresh_live(conn, now="2026-12-15T07:41:30")
    assert [c[1] for c in api.calls] == ["/teamjobs"]
    assert teamjobs.one(conn, 7)["state"] == "on"                         # 끝난 결과가 1~2분 안에 선다


def test_refresh_live_spaced_by_live_every(conn, monkeypatch):
    _not_first(conn)
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/teamjobs", 200, {"jobs": [job(7, run_now_at="2026-12-15T07:40:00")]})
    teamjobs.store(conn, job(7, run_now_at="2026-12-15T07:40:00"))
    conn.commit()
    for t in ("07:40:10", "07:40:40", "07:41:09", "07:41:10", "07:41:50"):
        teamjobs.refresh_live(conn, now=f"2026-12-15T{t}")
    assert len(api.calls) == 2                                           # 07:40:10 · 07:41:10 — 60초에 한 번


def test_refresh_live_ignores_disabled_and_unjoined(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    teamjobs.store(conn, job(7, enabled=0, running_since="2026-12-15T07:40:01"))
    conn.commit()
    assert teamjobs.refresh_live(conn, now="2026-12-15T07:41:00") == 0 and api.calls == []
    c = tracker.connect()                                                 # 합류 안 한 콘솔 — 사본 표가 없다
    try:
        assert teamjobs.refresh_live(c) == 0 and api.calls == []
    finally:
        c.close()


# ── 손잡이·이력 ───────────────────────────────────────────────────────

def test_set_enabled_stores_job_and_marks_admin(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/teamjobs/7/enabled", 200, {"job": job(7, enabled=0), "seq": 3})
    got = teamjobs.set_enabled(conn, 7, False)
    assert got["ok"] and got["job"]["state"] == "off" and teamjobs.my_role(conn) == "admin"
    sent = json.loads(api.calls[0][2])
    assert sent["enabled"] == 0 and sent["op_id"].startswith("pcA0001-tj-")


def test_forbidden_means_member_and_message(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch).on("POST", "/teamjobs/7/run-now", 403, {"error": "admin_only"})
    got = teamjobs.run_now(conn, 7)
    assert not got["ok"] and "관리자만" in got["msg"] and teamjobs.my_role(conn) == "member"


@pytest.mark.parametrize("code,body,word", [
    (404, {"error": "not_found"}, "없는 팀 작업"), (404, {}, "옛 판"), (409, {"error": "job_disabled"}, "꺼진 작업"),
    (0, {"error": "net"}, "닿지 못했다")])
def test_error_messages(conn, monkeypatch, code, body, word):
    team_fixture.FakeApi(monkeypatch).on("POST", "/teamjobs/7/run-now", code, body)
    got = teamjobs.run_now(conn, 7)
    assert not got["ok"] and word in got["msg"]


def test_runs(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("GET", "/teamjobs/7/runs", 200, {"runs": [{"id": 1, "result": "ok"}]})
    got = teamjobs.runs(conn, 7, limit=5)
    assert got == {"ok": True, "runs": [{"id": 1, "result": "ok"}], "msg": ""} and api.calls[0][3] == {"limit": 5}
    team_fixture.FakeApi(monkeypatch)
    assert teamjobs.runs(conn, 7)["ok"] is False


# ── 콘솔 라우트 몸통 ──────────────────────────────────────────────────

def test_parse_path():
    assert teamjobs.parse_path("/batch/team/12/toggle") == (12, "toggle")
    assert teamjobs.parse_path("/batch/team/12/runs") == (12, "runs")
    assert teamjobs.parse_path("/batch/team/x/toggle") == (None, "")
    assert teamjobs.parse_path("/batch/team/12") == (None, "")
    assert teamjobs.parse_path("/batch/timer/12/toggle") == (None, "")


@pytest.fixture
def seeded(conn):
    teamjobs.store(conn, job(7, note="push 는 revert 가 든다"))
    conn.commit()
    return conn


def test_handle_off_needs_confirm_then_posts(seeded, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/teamjobs/7/enabled", 200, {"job": job(7, enabled=0)})
    code, body, loc, mark = teamjobs.handle(7, "toggle", {"token": ["t"], "on": ["0"]})
    assert code == 200 and "끄기" in body and loc == "" and api.calls == []
    code, body, loc, mark = teamjobs.handle(7, "toggle", {"token": ["t"], "on": ["0"], "confirm": ["1"]})
    assert code == 200 and loc == "/batch#place-rk" and mark == "7:off:ok" and len(api.calls) == 1


def test_handle_on_posts_without_confirm(seeded, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/teamjobs/7/enabled", 200, {"job": job(7)})
    code, body, loc, _m = teamjobs.handle(7, "toggle", {"token": ["t"], "on": ["1"]})
    assert loc == "/batch#place-rk" and len(api.calls) == 1


def test_handle_run_confirm_shows_note(seeded, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/teamjobs/7/run-now", 200, {"job": job(7, run_now_at="2026-12-14T21:30:00")})
    code, body, loc, _m = teamjobs.handle(7, "run", {"token": ["t"]})
    assert "revert 가 든다" in body and api.calls == []
    code, body, loc, mark = teamjobs.handle(7, "run", {"token": ["t"], "confirm": ["1"]})
    assert loc == "/batch#place-rk" and mark == "7:run:ok" and teamjobs.one(seeded, 7)["state"] == "queued"


def test_handle_schedule_posts_json(seeded, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", "/teamjobs/7/schedule", 200, {"job": job(7)})
    scheds = [{"dow": "1,2", "at": "09:00", "every_min": None, "enabled": 1}]
    code, body, loc, _m = teamjobs.handle(7, "schedule", {"token": ["t"], "schedules": [json.dumps(scheds)]})
    assert loc == "/batch#place-rk" and json.loads(api.calls[0][2])["schedules"] == scheds
    assert teamjobs.handle(7, "schedule", {"token": ["t"], "schedules": ["{"]})[0] == 400


def test_handle_failure_page_and_unknown(seeded, monkeypatch):
    team_fixture.FakeApi(monkeypatch).on("POST", "/teamjobs/7/run-now", 403, {"error": "admin_only"})
    code, body, loc, _m = teamjobs.handle(7, "run", {"token": ["t"], "confirm": ["1"]})
    assert loc == "" and "관리자만" in body
    assert teamjobs.handle(99, "run", {})[0] == 404
    assert teamjobs.handle(7, "delete", {})[0] == 404


def test_handle_runs_json(seeded, monkeypatch):
    team_fixture.FakeApi(monkeypatch).on("GET", "/teamjobs/7/runs", 200, {"runs": []})
    assert teamjobs.handle_runs(7, {"limit": ["25"]}) == (200, {"ok": True, "runs": [], "msg": ""})
    assert teamjobs.handle_runs(99, {})[0] == 404


# ── 실제 콘솔 라우트(분기·토큰·감사 줄을 지나간다) ────────────────────

def test_console_routes(seeded, monkeypatch, tmp_path):
    import console
    from helpers import LiveConsole
    api = team_fixture.FakeApi(monkeypatch)
    api.on("POST", "/teamjobs/7/run-now", 200, {"job": job(7, run_now_at="2026-12-14T21:30:00")})
    api.on("GET", "/teamjobs/7/runs", 200, {"runs": [{"id": 1, "result": "ok"}]})
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    with LiveConsole() as c:
        code, loc, body = c.post("/batch/team/7/run", {}, token="tok")
        assert code == 200 and not loc and "정말 지금 돌릴까" in body and "revert 가 든다" in body and api.calls == []
        assert c.post("/batch/team/7/run", {"confirm": ["1"]}, token="bad")[0] == 403
        code, loc, _b = c.post("/batch/team/7/run", {"confirm": ["1"]}, token="tok")
        assert code == 302 and loc == "/batch#place-rk"
        assert c.post("/batch/team/7/nuke", {"confirm": ["1"]}, token="tok")[0] == 404
        assert c.post("/batch/team/x/run", {"confirm": ["1"]}, token="tok")[0] == 404
        code, body = c.get("/batch/team/7/runs")[:2]
        assert code == 200 and json.loads(body) == {"ok": True, "runs": [{"id": 1, "result": "ok"}], "msg": ""}
    lines = log.read_text(encoding="utf-8").splitlines()
    assert any(ln.endswith(" -> 302 tjob=7:run:ok") for ln in lines)       # 타이머 꼬리(`timer=<유닛>:<동작>:rc=`)와 갈린다(m5)
    assert not any(" timer=" in ln for ln in lines)


def test_leave_purge_drops_team_job_copies(conn):
    """팀을 떠나며 팀 사본을 지우면(`purge`) 팀 작업 사본도 걷힌다 — 남으면 떠난 콘솔의 배치 화면에 팀 작업이 남는다."""
    import teamsync
    with teamschema.applying(conn, "test"):
        teamjobs.upsert_journal(conn, job(7))
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM team_tjob").fetchone()[0] == 1
    assert teamsync.leave(conn, purge=True, drop_unsent=True)[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM team_tjob").fetchone()[0] == 0


def test_notice_shape_splits_name_and_gist():
    """팀 작업 알림 제목이 알림 꼴 칸(about·gist)으로 갈린다(이슈 #20415 판 3)."""
    assert teamjobs.notice_shape("수집 팀 작업 실패") == ("수집", "팀 작업이 실패했다")
    assert teamjobs.notice_shape("수집 팀 작업 놓침") == ("수집", "팀 작업 차례를 놓쳤다")
    assert teamjobs.notice_shape("뭔가 다른 제목") == ("팀 작업", "뭔가 다른 제목")
