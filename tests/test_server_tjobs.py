"""팀 주기 작업 끝점(이슈 #20223 판 3 작업 3, `server/tjobs.py`) — 등록·차례·결과(기계), 손잡이(관리자), 읽기, 일지 `tjob`.

시각은 `tjobs._clock` 을 갈아 끼워 정한다(서버는 같은 프로세스의 스레드다). 2026-12-14 은 월요일이다."""
import datetime as dt
import json

import pytest

from server import conntoken, people_srv, tjobs
from server_api_fixture import Running

T0 = dt.datetime(2026, 12, 14, 2, 50)


@pytest.fixture
def run(monkeypatch):
    r = Running()
    r.now = [T0]
    monkeypatch.setattr(tjobs, "_clock", lambda: r.now[0])
    r.machine = conntoken.machine_issue(r.conn, "143-runner", "edge")[1]
    yield r
    r.close()


def at(r, hhmm, day=14):
    h, m = map(int, hhmm.split(":"))
    r.now[0] = dt.datetime(2026, 12, day, h, m)


def mpost(r, path, body):
    return r.api.post(path, body, token=r.machine)


JOBS = [{"key": "run", "name": "야간 실행", "unit": "nightly-bot-run.service", "timeout_s": 3600,
         "schedules": [{"dow": "0,1,2,3,4", "at": "03:00"}]},
        {"key": "update", "name": "갱신", "unit": "nightly-bot-update.service", "timeout_s": 300,
         "schedules": [{"every_min": 10}]}]


def register(r, jobs=JOBS, repo="edge"):
    code, _, out = mpost(r, "/teamjobs/register", {"repo": repo, "jobs": jobs})
    assert code == 200, out
    return out


def jobs(r):
    code, _, out = r.api.get("/teamjobs")
    assert code == 200, out
    return {j["key"]: j for j in out["jobs"]}


def turn(r):
    code, _, out = mpost(r, "/teamjobs/turn", {"repo": "edge"})
    assert code == 200, out
    return out["runs"]


def tjob_changes(r):
    _, _, out = r.api.changes()
    return [c for c in out["changes"] if c["entity"] == "tjob"]


def runs(r, job_id):
    code, _, out = r.api.get(f"/teamjobs/{job_id}/runs")
    assert code == 200, out
    return out["runs"]


# ── 주체 ──────────────────────────────────────────────────────────────

def test_runner_endpoints_refuse_people(run):
    for path, body in (("/teamjobs/register", {"repo": "edge", "jobs": []}), ("/teamjobs/turn", {"repo": "edge"}),
                       ("/teamjobs/result", {"run_id": 1, "result": "ok"})):
        code, _, out = run.api.post(path, body)
        assert code == 403 and out["error"] == "machine_only", path


def test_machine_cannot_use_handles_or_reads(run):
    out = register(run)
    assert out["created"] == ["run", "update"]
    jid = jobs(run)["run"]["id"]
    for path in (f"/teamjobs/{jid}/enabled", f"/teamjobs/{jid}/run-now"):
        code, _, res = mpost(run, path, {"enabled": 0} if path.endswith("enabled") else {})
        assert code == 403 and res["error"] == "machine_not_allowed"
    assert run.api.get("/teamjobs", token=run.machine)[0] == 403


def test_runner_needs_no_version_header(run):
    code, _, out = run.api.post("/teamjobs/turn", {"repo": "edge"}, token=run.machine,
                                headers={"X-Watchdog-Version": ""})
    assert code == 200 and out["runs"] == []


# ── 등록 ──────────────────────────────────────────────────────────────

def test_register_creates_then_keeps_schedules(run):
    register(run)
    js = jobs(run)
    assert js["run"]["schedules"][0]["at"] == "03:00" and js["update"]["schedules"][0]["every_min"] == 10
    assert js["run"]["enabled"] == 1 and js["run"]["last_result"] == "" and js["run"]["repo"] == "edge"
    ch = tjob_changes(run)
    assert len(ch) == 2 and all(c["op"] == "upsert" and c["by"] == "machine:143-runner" for c in ch)
    # 관리자가 일정을 바꾼 뒤 다시 등록해도 일정은 장부의 것이다. 이름·유닛·시한만 맞춘다
    assert run.api.post(f"/teamjobs/{js['run']['id']}/schedule", {"schedules": [{"at": "04:00"}]})[0] == 200
    again = [dict(JOBS[0], name="야간 실행 2", schedules=[{"at": "05:00"}]), JOBS[1]]
    out = register(run, again)
    assert out == {**out, "created": [], "updated": ["run"], "disabled": [], "enabled": []}
    js = jobs(run)
    assert js["run"]["name"] == "야간 실행 2" and [s["at"] for s in js["run"]["schedules"]] == ["04:00"]
    last = tjob_changes(run)[-1]
    assert last["fields"] == ["name"] and last["data"]["name"] == "야간 실행 2"
    # 같은 목록이면 일지 행이 없다
    n = len(tjob_changes(run))
    assert register(run, again)["updated"] == [] and len(tjob_changes(run)) == n


def test_register_disables_missing_job(run):
    register(run)
    out = register(run, [JOBS[0]])
    assert out["disabled"] == ["update"]
    assert jobs(run)["update"]["enabled"] == 0
    assert tjob_changes(run)[-1]["fields"] == ["enabled"]
    assert register(run, [JOBS[0]])["disabled"] == []         # 이미 꺼졌으면 다시 안 적는다


def test_register_reenables_only_what_registration_disabled(run):
    """등록에서 빠져 꺼진 작업은 다시 등록되면 켜진다 — 관리자가 끈 작업은 등록을 몇 번 거쳐도 꺼진 채다."""
    at(run, "02:00")
    register(run)
    assert register(run, [JOBS[1]])["disabled"] == ["run"]
    at(run, "05:00")                                          # 꺼진 동안 03:00 이 지났다
    n = len(tjob_changes(run))
    out = register(run)
    assert out["enabled"] == ["run"] and out["disabled"] == [] and jobs(run)["run"]["enabled"] == 1
    assert tjob_changes(run)[-1]["fields"] == ["enabled"] and len(tjob_changes(run)) == n + 1
    assert "run" not in [x["job_key"] for x in turn(run)]
    assert runs(run, jobs(run)["run"]["id"]) == []            # 다시 켜도 꺼진 동안의 슬롯을 놓침으로 적지 않는다
    # 관리자가 끈 작업
    jid = jobs(run)["update"]["id"]
    assert run.api.post(f"/teamjobs/{jid}/enabled", {"enabled": 0})[0] == 200
    assert register(run, [JOBS[0]])["disabled"] == []         # 이미 꺼졌다 — 끈 주체는 관리자로 남는다
    assert register(run)["enabled"] == [] and jobs(run)["update"]["enabled"] == 0
    assert run.conn.execute("SELECT disabled_by FROM tjob WHERE id=?", (jid,)).fetchone()[0] == "admin"
    assert run.api.post(f"/teamjobs/{jid}/enabled", {"enabled": 1})[0] == 200    # 관리자가 켜면 표시가 지워진다
    assert run.conn.execute("SELECT disabled_by FROM tjob WHERE id=?", (jid,)).fetchone()[0] == ""
    assert jobs(run)["update"]["enabled"] == 1


def test_machine_token_is_bound_to_one_repo(run):
    """기계 토큰은 발급 때 정한 저장소 하나만 — 다른 저장소의 등록·차례·결과는 403 `repo_mismatch`."""
    register(run, [JOBS[1]])
    rid = turn(run)[0]["run_id"]
    other = conntoken.machine_issue(run.conn, "old-runner", "old")[1]
    for path, body in (("/teamjobs/register", {"repo": "edge", "jobs": [JOBS[1]]}), ("/teamjobs/turn", {"repo": "edge"}),
                       ("/teamjobs/result", {"run_id": rid, "result": "ok"})):
        code, _, out = run.api.post(path, body, token=other)
        assert code == 403 and out["error"] == "repo_mismatch", path
    code, _, out = mpost(run, "/teamjobs/turn", {"repo": "old"})
    assert code == 403 and out["error"] == "repo_mismatch"
    assert runs(run, jobs(run)["update"]["id"])[0]["result"] == "running"      # 남의 결과로 닫히지 않았다
    # 저장소를 모르는 옛 기계 토큰은 실행기 끝점을 하나도 못 쓴다(fail-closed)
    run.conn.execute("UPDATE conn_token SET repo_key='' WHERE label='143-runner'")
    run.conn.commit()
    code, _, out = mpost(run, "/teamjobs/turn", {"repo": "edge"})
    assert code == 403 and out["error"] == "repo_mismatch"


@pytest.mark.parametrize("bad", [
    {"repo": "edge", "jobs": []},
    {"repo": "edge", "jobs": [dict(JOBS[0], key="Bad Key")]},
    {"repo": "edge", "jobs": [dict(JOBS[0], unit="rm -rf /")]},
    {"repo": "edge", "jobs": [dict(JOBS[0], unit="x.timer")]},
    {"repo": "edge", "jobs": [dict(JOBS[0], timeout_s=0)]},
    {"repo": "edge", "jobs": [dict(JOBS[0], schedules=[{"at": "25:00"}])]},
    {"repo": "edge", "jobs": [JOBS[0], JOBS[0]]},
    {"repo": "edge", "jobs": [{"key": "x"}]},
])
def test_register_rejects(run, bad):
    code, _, out = mpost(run, "/teamjobs/register", bad)
    assert code in (400, 404), out
    assert tjob_changes(run) == []


# ── 차례 ──────────────────────────────────────────────────────────────

def test_turn_claims_due_slot_once(run):
    register(run, [JOBS[0], dict(JOBS[1], timeout_s=3600)])    # 02:50 — run 은 아직, update 는 02:50 슬롯
    first = turn(run)
    assert [x["job_key"] for x in first] == ["update"]
    assert set(first[0]) == {"run_id", "job_key", "unit", "timeout_s"}
    assert first[0]["unit"] == "nightly-bot-update.service" and first[0]["timeout_s"] == 3600
    assert turn(run) == []                       # 같은 슬롯은 두 번 안 나온다 + 도는 중
    at(run, "03:01")
    ks = [x["job_key"] for x in turn(run)]
    assert ks == ["run"]                         # update 는 아직 도는 중이라 내지 않는다
    js = jobs(run)
    assert js["run"]["running_since"] == "2026-12-14T03:01:00"
    r = runs(run, js["run"]["id"])
    assert r[0]["kind"] == "sched" and r[0]["slot"] == "2026-12-14 03:00" and r[0]["result"] == "running"


def test_turn_records_missed_past_grace(run):
    at(run, "02:00")
    register(run, [JOBS[0]])
    at(run, "03:16")                             # 유예(15분)를 넘겼다
    assert turn(run) == []
    jid = jobs(run)["run"]["id"]
    r = runs(run, jid)
    assert [(x["result"], x["slot"]) for x in r] == [("missed", "2026-12-14 03:00")]
    assert jobs(run)["run"]["last_result"] == "missed"
    assert turn(run) == [] and len(runs(run, jid)) == 1       # 놓침은 한 번만 적는다
    # 다음 날은 다시 돈다
    at(run, "03:05", day=15)
    assert [x["job_key"] for x in turn(run)] == ["run"]


def test_new_job_past_slot_is_not_missed(run):
    """등록 시점에 이미 유예를 넘긴 슬롯은 놓침으로 남기지 않는다(그때는 작업이 없었다)."""
    at(run, "10:00")
    register(run, [JOBS[0]])
    assert turn(run) == []
    assert runs(run, jobs(run)["run"]["id"]) == []


def test_stale_running_closed_as_timeout(run):
    """결과를 못 보낸 실행은 시한(300초)에 말미(300초)를 더해 지나면 서버가 「시한 넘김」으로 닫는다."""
    register(run, [JOBS[1]])
    [r1] = turn(run)                                         # 02:50 슬롯
    run.now[0] = T0 + dt.timedelta(seconds=599)
    assert turn(run) == []                                   # 아직 말미 안 — 도는 중
    run.now[0] = T0 + dt.timedelta(seconds=601)              # 03:00:01
    out = turn(run)
    jid = jobs(run)["update"]["id"]
    closed = [x for x in runs(run, jid) if x["id"] == r1["run_id"]][0]
    assert closed["result"] == "timeout" and closed["ended_at"] == "2026-12-14T03:00:01"
    assert [x["job_key"] for x in out] == ["update"]        # 닫은 뒤 같은 차례에 새 슬롯을 낸다
    assert jobs(run)["update"]["last_result"] == "timeout"


# ── 결과·일지 ─────────────────────────────────────────────────────────

def result(r, run_id, res, **kw):
    code, _, out = mpost(r, "/teamjobs/result", {"run_id": run_id, "result": res, **kw})
    return code, out


def test_result_closes_run_and_journals_only_changes(run):
    register(run, [JOBS[1]])
    base = len(tjob_changes(run))
    rid = turn(run)[0]["run_id"]
    assert len(tjob_changes(run)) == base                      # 선점·도는 중은 일지에 없다
    code, out = result(run, rid, "ok", exit_code=0, tail="끝")
    assert code == 200 and out["run"]["result"] == "ok" and out["run"]["exit_code"] == 0 and out["seq"]
    ch = tjob_changes(run)[-1]
    assert "last_result" in ch["fields"] and ch["data"]["last_result"] == "ok" and ch["data"]["prev_result"] == ""
    assert jobs(run)["update"]["running_since"] == ""
    # 같은 결과의 되풀이는 일지에 싣지 않는다
    at(run, "03:00")
    rid = turn(run)[0]["run_id"]
    code, out = result(run, rid, "ok", exit_code=0)
    assert code == 200 and out["seq"] is None and len(tjob_changes(run)) == base + 1
    assert jobs(run)["update"]["last_at"] == "2026-12-14T03:00:00"
    # 실패로 바뀌면 앞 결과를 싣는다
    at(run, "03:10")
    rid = turn(run)[0]["run_id"]
    code, out = result(run, rid, "fail", exit_code=1, tail="x" * 5000)
    assert code == 200 and len(out["run"]["tail"]) == tjobs.TAIL_MAX
    ch = tjob_changes(run)[-1]
    assert ch["data"]["last_result"] == "fail" and ch["data"]["prev_result"] == "ok"
    assert ch["by"] == "machine:143-runner" and ch["via"] == "machine"
    assert "running_since" not in ch["data"] and "run_now_at" not in ch["data"]
    # 닫힌 실행에 다른 op_id 로 다시 보내면 409, 없는 실행은 404
    assert result(run, rid, "ok")[0] == 409
    assert result(run, 9999, "ok")[0] == 404
    assert result(run, rid, "running")[0] == 400


def test_result_replay_same_op_id(run):
    register(run, [JOBS[1]])
    rid = turn(run)[0]["run_id"]
    body = {"op_id": "res-1", "run_id": rid, "result": "fail", "exit_code": 2}
    c1, _, o1 = run.api.post("/teamjobs/result", body, token=run.machine)
    c2, _, o2 = run.api.post("/teamjobs/result", body, token=run.machine)
    assert c1 == c2 == 200 and o2["replayed"] is True and o2["run"] == o1["run"]


def test_turn_replay_returns_same_runs(run):
    """실행기가 차례 응답을 못 받고 같은 op_id 로 다시 물으면 같은 선점을 다시 받는다(슬롯이 거짓으로 먹히지 않는다)."""
    register(run, [JOBS[1]])
    c1, _, o1 = run.api.post("/teamjobs/turn", {"op_id": "t-1", "repo": "edge"}, token=run.machine)
    c2, _, o2 = run.api.post("/teamjobs/turn", {"op_id": "t-1", "repo": "edge"}, token=run.machine)
    assert c1 == c2 == 200 and o1["runs"] and o2["runs"] == o1["runs"] and o2["replayed"] is True


# ── 손잡이 ────────────────────────────────────────────────────────────

def test_handles_admin_only(run):
    register(run)
    jid = jobs(run)["run"]["id"]
    people_srv.set_admin(run.conn, run.conn.execute("SELECT id FROM user WHERE github_login='alice'").fetchone()[0],
                         True)
    for path, body in ((f"/teamjobs/{jid}/enabled", {"enabled": 1}),
                       (f"/teamjobs/{jid}/schedule", {"schedules": [{"at": "04:00"}]}),
                       (f"/teamjobs/{jid}/run-now", {})):
        code, _, out = run.api.post(path, body, who="bob")
        assert code == 403 and out["error"] == "admin_only", path
        assert run.api.post(path, body, who="alice")[0] == 200, path
    assert run.api.get("/me", who="bob")[2]["role"] == "member"
    assert run.api.get("/me", who="alice")[2]["role"] == "admin"
    assert run.api.get("/teamjobs", who="bob")[0] == 200            # 읽기는 누구나


def test_enable_toggle_journals_and_settles(run):
    at(run, "02:00")
    register(run, [JOBS[0]])
    jid = jobs(run)["run"]["id"]
    code, _, out = run.api.post(f"/teamjobs/{jid}/enabled", {"enabled": 0})
    assert code == 200 and out["job"]["enabled"] == 0 and out["seq"]
    assert tjob_changes(run)[-1]["fields"] == ["enabled"]
    at(run, "05:00")
    assert turn(run) == []                                          # 꺼진 동안은 놓침도 없다
    code, _, out = run.api.post(f"/teamjobs/{jid}/enabled", {"enabled": 1})
    assert code == 200 and out["job"]["enabled"] == 1
    assert turn(run) == [] and runs(run, jid) == []                 # 다시 켜도 지난 슬롯을 놓침으로 적지 않는다
    n = len(tjob_changes(run))
    code, _, out = run.api.post(f"/teamjobs/{jid}/enabled", {"enabled": 1})
    assert code == 200 and out["seq"] is None and len(tjob_changes(run)) == n
    assert run.api.post(f"/teamjobs/{jid}/enabled", {"enabled": 2})[0] == 400
    assert run.api.post("/teamjobs/9999/enabled", {"enabled": 1})[0] == 404


def test_schedule_replace(run):
    register(run, [JOBS[0]])
    jid = jobs(run)["run"]["id"]
    new = [{"dow": "*", "at": "4:30"}, {"every_min": 60, "enabled": 0}]
    code, _, out = run.api.post(f"/teamjobs/{jid}/schedule", {"schedules": new})
    assert code == 200
    assert [(s["dow"], s["at"], s["every_min"], s["enabled"]) for s in out["job"]["schedules"]] == \
        [("*", "04:30", 0, 1), ("*", "", 60, 0)]
    ch = tjob_changes(run)[-1]
    assert ch["fields"] == ["schedules"] and len(ch["data"]["schedules"]) == 2
    n = len(tjob_changes(run))
    assert run.api.post(f"/teamjobs/{jid}/schedule", {"schedules": new})[0] == 200
    assert len(tjob_changes(run)) == n                              # 같은 일정이면 일지 없음
    for bad in ([{"at": "25:00"}], [{"dow": "1,x", "at": "03:00"}], "03:00", [{}] * 21):
        code, _, out = run.api.post(f"/teamjobs/{jid}/schedule", {"schedules": bad})
        assert code == 400, bad


def test_schedule_replace_keeps_claimed_slot(run):
    """같은 꼴의 일정을 다시 보내도 이미 돈 슬롯을 또 내지 않는다."""
    at(run, "02:59")
    register(run, [JOBS[0]])
    at(run, "03:01")
    rid = turn(run)[0]["run_id"]
    result(run, rid, "ok")
    jid = jobs(run)["run"]["id"]
    run.api.post(f"/teamjobs/{jid}/schedule", {"schedules": [{"dow": "0,1,2,3,4", "at": "03:00"}, {"at": "09:00"}]})
    at(run, "03:05")
    assert turn(run) == []


def test_run_now(run):
    at(run, "02:00")
    register(run, [JOBS[0]])
    jid = jobs(run)["run"]["id"]
    code, _, out = run.api.post(f"/teamjobs/{jid}/run-now", {})
    assert code == 200 and out["job"]["run_now_at"] == "2026-12-14T02:00:00" and out["seq"] is None
    [r1] = turn(run)
    assert r1["job_key"] == "run"
    assert runs(run, jid)[0]["kind"] == "now" and runs(run, jid)[0]["slot"] == ""
    assert jobs(run)["run"]["run_now_at"] == ""
    assert turn(run) == []
    run.api.post(f"/teamjobs/{jid}/enabled", {"enabled": 0})
    code, _, out = run.api.post(f"/teamjobs/{jid}/run-now", {})
    assert code == 409 and out["error"] == "job_disabled"


def test_runs_limit(run):
    register(run, [JOBS[1]])
    jid = jobs(run)["update"]["id"]
    for i in range(3):
        run.now[0] = T0 + dt.timedelta(minutes=10 * i)
        result(run, turn(run)[0]["run_id"], "ok")
    code, _, out = run.api.get(f"/teamjobs/{jid}/runs?limit=2")
    assert code == 200 and len(out["runs"]) == 2 and out["runs"][0]["id"] > out["runs"][1]["id"]
    assert run.api.get(f"/teamjobs/{jid}/runs?limit=0")[0] == 400
    assert run.api.get("/teamjobs/9999/runs")[0] == 404


def test_op_seen_keyed_by_machine(run):
    register(run, [JOBS[1]])
    row = run.conn.execute("SELECT o.user_id, u.kind FROM op_seen o JOIN user u ON u.id=o.user_id LIMIT 1").fetchone()
    assert row["kind"] == "machine"
    assert json.loads(run.conn.execute("SELECT response FROM op_seen LIMIT 1").fetchone()[0])["repo"] == "edge"


# ── 메모·연락 없는 차례(화면 결정 P16·P13) ─────────────────────────────

def test_register_note(run):
    register(run, [dict(JOBS[0], note="push 는 revert 가 든다"), JOBS[1]])
    js = jobs(run)
    assert js["run"]["note"] == "push 는 revert 가 든다" and js["update"]["note"] == ""
    assert tjob_changes(run)[0]["data"]["note"] == "push 는 revert 가 든다"
    out = register(run, [dict(JOBS[0], note=""), JOBS[1]])
    assert out["updated"] == ["run"] and tjob_changes(run)[-1]["fields"] == ["note"]
    code, _, _ = mpost(run, "/teamjobs/register", {"repo": "edge", "jobs": [dict(JOBS[0], note="x" * 201)]})
    assert code == 400


def test_overdue_slot_when_runner_never_came(run):
    at(run, "02:00")
    register(run, [JOBS[0]])
    assert jobs(run)["run"]["overdue_slot"] is None
    at(run, "03:15")
    assert jobs(run)["run"]["overdue_slot"] is None             # 유예 안
    at(run, "03:16")
    assert jobs(run)["run"]["overdue_slot"] == "2026-12-14 03:00"
    n = len(tjob_changes(run))
    turn(run)                                                   # 실행기가 오면 놓침으로 적고 사라진다
    assert jobs(run)["run"]["overdue_slot"] is None and len(tjob_changes(run)) == n + 1
    assert "overdue_slot" not in tjob_changes(run)[-1]["data"]


# ── 리뷰 반영(놓침 한 번·도는 중 슬롯·바꾼 일정) ──────────────────────

def test_missed_journal_carries_the_outage_slot(run):
    """차례 요청이 적는 놓침의 일지 행은 `missed_slot` 에 끊김의 첫 차례(목록의 `overdue_slot` 과 같은 값)를 싣는다."""
    at(run, "02:00")
    register(run, [JOBS[0]])
    at(run, "05:00", day=15)                                  # 하루 넘게 실행기가 안 왔다
    assert jobs(run)["run"]["overdue_slot"] == "2026-12-14 03:00"
    turn(run)
    jid = jobs(run)["run"]["id"]
    assert [(x["result"], x["slot"]) for x in runs(run, jid)] == [("missed", "2026-12-15 03:00")]
    ch = tjob_changes(run)[-1]
    assert ch["data"]["last_result"] == "missed" and ch["data"]["missed_slot"] == "2026-12-14 03:00"
    assert jobs(run)["run"]["overdue_slot"] is None


def test_slot_passing_while_running_is_history_only(run):
    """도는 동안 유예를 넘긴 다음 슬롯은 이력에만 남는다 — 끝난 결과를 ok↔missed 로 뒤집지 않는다."""
    at(run, "02:59")
    register(run, [dict(JOBS[1], timeout_s=3600, schedules=[{"every_min": 30}])])
    at(run, "03:00")
    result(run, turn(run)[0]["run_id"], "ok")
    at(run, "03:30")
    rid = turn(run)[0]["run_id"]
    n = len(tjob_changes(run))
    at(run, "04:16")                                          # 04:00 슬롯이 도는 동안 유예를 넘겼다
    assert turn(run) == []
    jid = jobs(run)["update"]["id"]
    got = runs(run, jid)
    assert (got[0]["result"], got[0]["slot"]) == ("missed", "2026-12-14 04:00") and got[0]["tail"]
    assert jobs(run)["update"]["last_result"] == "ok" and len(tjob_changes(run)) == n
    assert result(run, rid, "ok")[0] == 200 and len(tjob_changes(run)) == n


def test_schedule_change_starts_from_the_next_slot(run):
    """바꾼 일정은 바꾼 뒤의 다음 차례부터 — 5분 전 슬롯을 곧바로 돌리지 않는다(화면 글 「다음 차례부터」)."""
    at(run, "02:00")
    register(run, [JOBS[0]])
    jid = jobs(run)["run"]["id"]
    at(run, "03:05")
    assert run.api.post(f"/teamjobs/{jid}/schedule", {"schedules": [{"at": "03:01"}]})[0] == 200
    assert turn(run) == [] and runs(run, jid) == []
    assert jobs(run)["run"]["overdue_slot"] is None
    at(run, "03:01", day=15)
    assert [x["job_key"] for x in turn(run)] == ["run"]
