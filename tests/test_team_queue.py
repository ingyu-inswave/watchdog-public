"""팀 콘솔 P5 Task 4 — 팀 큐 상태 기계: 받기·준비·게이트(이슈 #1161, 하위 설계 4 의 5절·7절).

콘솔 쪽만 잰다. 실행기 일(준비·게이트)의 결과는 `work.report` 로 보고해 기록 몫(`record_prepare`·`record_gate`)이
그 자리에서 돌게 한다 — 팀 모드 콘솔이 결과를 받는 길 그대로다. 팀 락 일은 큐에 미리 쌓지 않고 머지 실행기가 빌 때
고르므로(`next_team_work`), 시험은 고른 일을 넣고(`work.enqueue`) 내준 표시(`note_issued`)를 한 다음 임대한다.
"""
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import merge_worker  # noqa: E402
import people  # noqa: E402
import repos  # noqa: E402
import team_queue  # noqa: E402
import tracker  # noqa: E402
import work  # noqa: E402

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
M1 = "c" * 40
MARKS_TAIL = "...\n판정 : 초록\n레인 : 다 돎\n"

MANIFEST = """\
schema = 1

[repo]
base = "develop"

[gate]
cmd = ["bin/t"]
marks = ["개인 게이트 : 초록"]

[submit]
gate = ["bin/submit-gate"]
marks = ["판정 : 초록", "레인 : 다 돎"]
timeout = 4000
"""
ON_MERGE = """
[[on.merge]]
key = "deploy"
action = "command"
run = ["bin/deploy"]
"""


@pytest.fixture
def c(monkeypatch):
    """팀 모드 콘솔 DB. 기록 몫 등록은 이 시험 안에서만 산다(전역 표를 사본으로 갈아 낀다)."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(work, "_RECORDS", dict(work._RECORDS))
    monkeypatch.setattr(work, "_HANDLERS", dict(work._HANDLERS))
    monkeypatch.setattr(work, "_UNCERTAIN", dict(work._UNCERTAIN))
    team_queue.register_records()
    conn = tracker.connect()
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def hooks(monkeypatch):
    """뒤 태스크가 채울 고리(알림·수리·연달은 빨강)를 부른 기록."""
    calls = []
    monkeypatch.setattr(team_queue, "_notify", lambda conn, event, sub, **kw: calls.append(("notify", event, sub["id"])))
    monkeypatch.setattr(team_queue, "launch_submission_repair", lambda conn, sid: calls.append(("repair", sid)))
    monkeypatch.setattr(team_queue, "_check_red_streak", lambda conn, sub: calls.append(("red_streak", sub["id"])))
    return calls


def _executor(c, login, *, role="member", unattended=False):
    uid = people.add(c, login, role=role)
    eid, _tok = people.executor_new(c, uid, "pc")
    if unattended:
        c.execute("UPDATE executor SET unattended=1 WHERE id=?", (eid,))
        c.commit()
    return uid, eid


def _repo(c, key, executors, *, text=MANIFEST):
    repos.add(c, key, github=f"o/{key}", base="develop")
    for eid in executors:
        repos.bind(c, key, eid, f"/w/{key}")
        repos.store_probe(c, eid, key, {"sha": "1" * 40, "text": text})


def _world(c, *, text=MANIFEST, repo_keys=("r1",)):
    """제출자 둘(alice·bob)과 공용 실행기(hub, 머지 실행기 기본값)."""
    a_uid, ea = _executor(c, "alice")
    b_uid, eb = _executor(c, "bob")
    _h_uid, hub = _executor(c, "hub", role="admin", unattended=True)
    for key in repo_keys:
        _repo(c, key, (ea, eb, hub), text=text)
    return {"a": (a_uid, ea), "b": (b_uid, eb), "hub": hub}


def _receive(c, who, repo="r1", head="a" * 40):
    uid, eid = who
    return team_queue.receive(c, executor_id=eid, user_id=uid, repo=repo, base="develop", head_sha=head,
                              src_origin_sha="b" * 40, commits=2, requests=[7, 9], trigger="manual",
                              bundle_name="s.bundle")


def _issue(c, hub):
    """머지 실행기가 비었을 때 콘솔이 하는 일 — 다음 팀 일을 골라 넣고, 내준 표시를 하고, 임대한다."""
    picked = team_queue.next_team_work(c, hub)
    assert picked is not None
    kind, payload = picked
    wid = work.enqueue(c, kind, payload, executor_id=hub, commit=False)
    team_queue.note_issued(c, kind, payload, wid)
    c.commit()
    assert [r["id"] for r in work.lease(c, hub, free=0)] == [wid]
    return wid, kind, payload


def _two_gate_slots(c, eid):
    """그 실행기가 hello 로 게이트 자리 둘(`[gate] max_parallel = 2`)을 알렸다 — 두 게이트를 함께 내준다(Task 6)."""
    c.execute("UPDATE executor SET hello=? WHERE id=?", (json.dumps({"gate_max_parallel": 2}), eid))
    c.commit()


def _prepare(c, w, sid, m_sha=M1):
    """제출 `sid` 를 준비까지 마친다 → 넣어진 게이트 일 번호."""
    wid, kind, payload = _issue(c, w["hub"])
    assert kind == "merge_prepare" and payload["submission"] == sid
    work.report(c, w["hub"], wid, "done", {"prepared": True, "m_sha": m_sha})
    return tracker.sub_get(c, sid)["work_id"]


def _gate_rows(c):
    rows = [dict(r) for r in c.execute("SELECT * FROM work WHERE kind='gate' ORDER BY id")]
    for r in rows:
        r["payload"] = json.loads(r["payload"])
    return rows


def _report_gate(c, eid, wid, verdict, *, sha=M1, tail=MARKS_TAIL, now=None):
    assert [r["id"] for r in work.lease(c, eid, free=0, gate_free=1, now=now)] == [wid]
    return work.report(c, eid, wid, "done",
                       {"verdict": verdict, "sha": sha, "tail": tail, "secs": 30, "where": "local"})


# ── 받기 ─────────────────────────────────────────────────────────────────────

def test_receive_second_open_submission_conflicts(c):
    w = _world(c)
    sid = _receive(c, w["a"])
    assert tracker.sub_get(c, sid)["state"] == "approved"          # team_merge.auto 기본 켜짐
    with pytest.raises(team_queue.Conflict) as e:
        _receive(c, w["a"], head="d" * 40)
    assert e.value.code == 409
    assert len(tracker.sub_list(c)) == 1                          # 거절된 제출은 줄을 안 만든다
    assert _receive(c, w["b"]) != sid                             # 다른 실행기는 제 제출을 연다


def test_receive_waits_when_auto_off(c):
    w = _world(c)
    tracker.setting_set(c, "team_merge.auto", "0")
    sid = _receive(c, w["a"])
    row = tracker.sub_get(c, sid)
    assert row["state"] == "waiting"
    assert (row["executor"], row["requested_by"], row["bundle"]) == (w["a"][1], w["a"][0], "s.bundle")
    assert json.loads(row["requests"]) == [7, 9]
    assert team_queue.next_team_work(c, w["hub"]) is None          # 승인 전 제출은 준비하지 않는다


# ── 다음 팀 일 고르기(7.2) ────────────────────────────────────────────────────

def _gated(c, sid, at, m_sha=M1):
    tracker.sub_set(c, sid, state="running", m_sha=m_sha, gated_at=at, work_id=None)


def test_next_work_land_before_prepare(c):
    w = _world(c)
    s1 = _receive(c, w["a"])                                     # 준비 전 — 더 오래된 제출
    s2 = _receive(c, w["b"], head="e" * 40)
    _gated(c, s2, "2026-10-20T10:00:00")
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert kind == "merge_land"
    assert payload == {"submission": s2, "repo": "r1", "base": "develop", "m_sha": M1, "head_sha": "e" * 40,
                       "src_origin_sha": "b" * 40, "regate_count": 0, "reserved": False}
    tracker.sub_set(c, s2, state="landed", landed_sha=M1)
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert kind == "merge_prepare"
    assert payload == {"submission": s1, "repo": "r1", "base": "develop", "head_sha": "a" * 40,
                       "src_origin_sha": "b" * 40}


def test_next_work_land_order_by_gated_at_not_id(c):
    w = _world(c)
    s1 = _receive(c, w["a"])
    s2 = _receive(c, w["b"])
    _gated(c, s1, "2026-10-20T10:05:00")
    _gated(c, s2, "2026-10-20T10:01:00")                         # 번호는 뒤지만 초록이 먼저 닿았다
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert (kind, payload["submission"]) == ("merge_land", s2)


def test_next_work_land_only_reserved_when_reservation(c):
    w = _world(c)
    s1 = _receive(c, w["a"])
    s2 = _receive(c, w["b"])
    _gated(c, s1, "2026-10-20T10:01:00")
    tracker.sub_set(c, s2, state="running", m_sha="f" * 40, reserved=1, regate_count=2)   # 예약 — 게이트 중
    assert team_queue.next_team_work(c, w["hub"]) is None          # 예약 게이트가 끝날 때까지 남의 착지 없음
    _gated(c, s2, "2026-10-20T10:09:00", m_sha="f" * 40)
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert (kind, payload["submission"], payload["reserved"]) == ("merge_land", s2, True)


def test_next_work_skips_halted_repo(c):
    w = _world(c, repo_keys=("r1", "r2"))
    s1 = _receive(c, w["a"])
    s2 = _receive(c, w["b"])
    _gated(c, s2, "2026-10-20T10:00:00")
    tracker.setting_set(c, "team_merge.halted.r1", "1")
    assert team_queue.next_team_work(c, w["hub"]) is None          # 정지된 저장소는 준비도 착지도 없다
    s3 = _receive(c, w["a"], repo="r2")
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert (kind, payload["submission"]) == ("merge_prepare", s3)  # 다른 저장소는 돈다
    tracker.setting_set(c, "team_merge.halted.r1", "")
    assert team_queue.next_team_work(c, w["hub"])[1]["submission"] == s2
    assert s1 != s2


def test_next_work_skips_held(c):
    w = _world(c)
    s1 = _receive(c, w["a"])
    s2 = _receive(c, w["b"])
    _gated(c, s1, "2026-10-20T10:00:00")
    tracker.sub_set(c, s1, held_by=1)
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert (kind, payload["submission"]) == ("merge_prepare", s2)  # 보류된 착지는 건너뛴다
    tracker.sub_set(c, s2, held_by=1)
    assert team_queue.next_team_work(c, w["hub"]) is None          # 보류된 준비도 건너뛴다


def test_next_work_only_for_its_merge_executor(c):
    w = _world(c)
    _receive(c, w["a"])
    assert team_queue.next_team_work(c, w["a"][1]) is None         # 머지 실행기가 아닌 실행기에는 팀 일이 없다
    c.execute("UPDATE repo SET merge_executor=? WHERE key='r1'", (w["b"][1],))
    c.commit()
    assert team_queue.next_team_work(c, w["hub"]) is None
    assert team_queue.next_team_work(c, w["b"][1])[0] == "merge_prepare"


def test_issued_prepare_not_offered_twice(c):
    w = _world(c)
    _receive(c, w["a"])
    wid, _kind, _payload = _issue(c, w["hub"])
    work.report(c, w["hub"], wid, "started", {})
    assert team_queue.next_team_work(c, w["hub"]) is None          # 도는 준비는 다시 고르지 않는다


def test_issued_land_not_offered_twice(c):
    w = _world(c)
    s1 = _receive(c, w["a"])
    _gated(c, s1, "2026-10-20T10:00:00")
    _wid, kind, _payload = _issue(c, w["hub"])
    assert kind == "merge_land"
    assert team_queue.next_team_work(c, w["hub"]) is None          # 기록 전 착지는 다시 고르지 않는다


def test_merge_after_only_with_on_merge(c):
    w = _world(c)
    s1 = _receive(c, w["a"])
    tracker.sub_set(c, s1, state="landed", m_sha=M1, landed_sha=M1, work_id=41)
    assert team_queue.next_team_work(c, w["hub"]) is None          # 선언에 [[on.merge]] 가 없다
    repos.store_probe(c, w["hub"], "r1", {"sha": "2" * 40, "text": MANIFEST + ON_MERGE})
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert kind == "merge_after"
    assert payload == {"repo": "r1", "base": "develop", "landed": [s1], "tasks": []}
    wid = work.enqueue(c, kind, payload, executor_id=w["hub"], commit=False)
    team_queue.note_issued(c, kind, payload, wid)
    c.commit()
    assert team_queue.next_team_work(c, w["hub"]) is None          # 지난 merge_after 뒤 착지가 없다
    s2 = _receive(c, w["b"])
    tracker.sub_set(c, s2, state="landed", m_sha="9" * 40, landed_sha="9" * 40, work_id=97)
    assert team_queue.next_team_work(c, w["hub"]) == ("merge_after",
                                                      {"repo": "r1", "base": "develop", "landed": [s2], "tasks": []})


# ── 준비 결과(record_prepare) ────────────────────────────────────────────────

def test_prepared_enqueues_gate_on_submitter_executor(c):
    w = _world(c)
    sid = _receive(c, w["a"])
    gate_id = _prepare(c, w, sid)
    sub = tracker.sub_get(c, sid)
    assert (sub["state"], sub["m_sha"], sub["regate_count"], sub["gated_at"]) == ("running", M1, 0, None)
    [g] = _gate_rows(c)
    assert g["id"] == gate_id and g["executor_id"] == w["a"][1] and g["state"] == "queued"
    assert g["payload"] == {"submission": sid, "repo": "r1", "base": "develop", "m_sha": M1, "deadline": 4000}
    assert g["requested_by"] == str(w["a"][0])
    assert team_queue.next_team_work(c, w["hub"]) is None          # 게이트 중인 제출은 준비도 착지도 아니다


def test_prepared_deadline_falls_back_without_manifest(c):
    w = _world(c)
    sid = _receive(c, w["a"])
    c.execute("DELETE FROM executor_repo WHERE executor_id=?", (w["a"][1],))
    c.commit()
    _prepare(c, w, sid)
    assert _gate_rows(c)[0]["payload"]["deadline"] == repos.SUBMIT_TIMEOUT_DEFAULT


def test_conflict_fails_submission(c, hooks):
    w = _world(c)
    sid = _receive(c, w["a"])
    wid, _kind, _payload = _issue(c, w["hub"])
    work.report(c, w["hub"], wid, "done", {"conflict": ["a.txt", "b/c.py"]})
    sub = tracker.sub_get(c, sid)
    assert sub["state"] == "failed" and sub["m_sha"] is None
    assert "a.txt" in sub["detail"] and "b/c.py" in sub["detail"]
    assert _gate_rows(c) == []
    assert ("notify", "failed_conflict", sid) in hooks and ("repair", sid) in hooks


def test_prepare_not_done_goes_back_before_prepare(c):
    w = _world(c)
    sid = _receive(c, w["a"])
    wid, _kind, _payload = _issue(c, w["hub"])
    work.report(c, w["hub"], wid, "done", {"not_done": "팀 락을 못 잡았다"})
    sub = tracker.sub_get(c, sid)
    assert (sub["state"], sub["m_sha"], sub["work_id"]) == ("approved", None, None)
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert (kind, payload["submission"]) == ("merge_prepare", sid)  # 다시 고른다(실패로 치지 않는다)


# ── 게이트 결과(record_gate) ─────────────────────────────────────────────────

def test_gate_green_sets_gated_at(c, hooks):
    w = _world(c)
    sid = _receive(c, w["a"])
    gid = _prepare(c, w, sid)
    _report_gate(c, w["a"][1], gid, "green")
    sub = tracker.sub_get(c, sid)
    assert sub["state"] == "running" and sub["gated_at"] and sub["work_id"] is None
    assert json.loads(sub["gate_work"]) == {"work": gid, "m_sha": M1, "verdict": "green"}
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert (kind, payload["submission"]) == ("merge_land", sid)
    assert hooks == []


def test_gate_sha_mismatch_is_red(c, hooks):
    w = _world(c)
    sid = _receive(c, w["a"])
    gid = _prepare(c, w, sid)
    _report_gate(c, w["a"][1], gid, "green", sha="d" * 40)
    sub = tracker.sub_get(c, sid)
    assert sub["state"] == "failed" and sub["gated_at"] is None
    assert "sha" in sub["detail"]
    assert ("red_streak", sid) in hooks and ("notify", "failed_red", sid) in hooks and ("repair", sid) in hooks


def test_gate_missing_mark_is_red(c, hooks):
    w = _world(c)
    sid = _receive(c, w["a"])
    gid = _prepare(c, w, sid)
    _report_gate(c, w["a"][1], gid, "green", tail="...\n판정 : 초록\n")
    sub = tracker.sub_get(c, sid)
    assert sub["state"] == "failed" and sub["gated_at"] is None
    assert "레인 : 다 돎" in sub["detail"]
    assert ("red_streak", sid) in hooks


def test_gate_red_fails_submission(c, hooks):
    w = _world(c)
    sid = _receive(c, w["a"])
    gid = _prepare(c, w, sid)
    _report_gate(c, w["a"][1], gid, "red", tail="FAILED test_x\n")
    assert tracker.sub_get(c, sid)["state"] == "failed"
    assert [h[0] for h in hooks] == ["red_streak", "notify", "repair"]


def test_gate_infra_requeues_same_m(c, hooks):
    w = _world(c)
    sid = _receive(c, w["a"])
    gid = _prepare(c, w, sid)
    _report_gate(c, w["a"][1], gid, "infra", tail="REMOTE-RUN 인프라 실패\n")
    sub = tracker.sub_get(c, sid)
    g1, g2 = _gate_rows(c)
    assert g1["id"] == gid and g1["state"] == "done"
    assert g2["state"] == "queued" and g2["executor_id"] == w["a"][1] and g2["not_before"]
    assert g2["payload"] == g1["payload"]                          # 같은 M 으로 새 게이트
    assert sub["state"] == "running" and sub["work_id"] == g2["id"] and sub["m_sha"] == M1
    assert sub["detail"].startswith(f"보류(1/{merge_worker.HOLD_LIMIT}): ")
    assert work.lease(c, w["a"][1], free=0, gate_free=1) == []     # 다음 tick 까지는 안 나간다
    assert hooks == []


def test_gate_infra_fails_at_hold_limit(c, hooks):
    w = _world(c)
    sid = _receive(c, w["a"])
    gid = _prepare(c, w, sid)
    later = "2099-01-01T00:00:00"
    for _ in range(merge_worker.HOLD_LIMIT):
        _report_gate(c, w["a"][1], gid, "infra", tail="인프라\n", now=later)
        gid = tracker.sub_get(c, sid)["work_id"]
    sub = tracker.sub_get(c, sid)
    assert sub["state"] == "failed" and sub["detail"].startswith(merge_worker._HOLDS_PREFIX)
    assert len(_gate_rows(c)) == merge_worker.HOLD_LIMIT          # 상한째에는 새 게이트를 넣지 않는다
    assert ("red_streak", sid) not in hooks                        # 경합은 빨강이 아니다


def test_late_gate_result_for_same_m_ignored(c, hooks, capsys):
    w = _world(c)
    sid = _receive(c, w["a"])
    g1 = _prepare(c, w, sid)
    # 확인 불가 뒤 자동으로 넣은 같은 M 의 둘째 게이트(Task 5 몫)를 흉내 낸다.
    g2 = work.enqueue(c, "gate", _gate_rows(c)[0]["payload"], executor_id=w["a"][1])
    tracker.sub_set(c, sid, work_id=g2)
    _two_gate_slots(c, w["a"][1])
    assert {r["id"] for r in work.lease(c, w["a"][1], free=0, gate_free=2)} == {g1, g2}
    work.report(c, w["a"][1], g2, "done", {"verdict": "green", "sha": M1, "tail": MARKS_TAIL})
    gated_at = tracker.sub_get(c, sid)["gated_at"]
    assert gated_at
    work.report(c, w["a"][1], g1, "done", {"verdict": "red", "sha": M1, "tail": "FAILED\n"})   # 옛 일의 늦은 결과
    sub = tracker.sub_get(c, sid)
    assert (sub["state"], sub["gated_at"]) == ("running", gated_at)
    assert json.loads(sub["gate_work"])["work"] == g2
    assert hooks == []
    assert f"#{g1}" in capsys.readouterr().err


def test_infra_from_superseded_gate_ignored(c, hooks):
    w = _world(c)
    sid = _receive(c, w["a"])
    g1 = _prepare(c, w, sid)
    g2 = work.enqueue(c, "gate", _gate_rows(c)[0]["payload"], executor_id=w["a"][1])
    tracker.sub_set(c, sid, work_id=g2)                            # 지금 맡은 게이트는 g2
    _two_gate_slots(c, w["a"][1])
    assert {r["id"] for r in work.lease(c, w["a"][1], free=0, gate_free=2)} == {g1, g2}
    work.report(c, w["a"][1], g1, "done", {"verdict": "infra", "sha": M1, "tail": "인프라\n"})
    sub = tracker.sub_get(c, sid)
    assert (sub["work_id"], sub["detail"]) == (g2, "")             # 옛 게이트의 인프라 실패는 세지 않는다
    assert len(_gate_rows(c)) == 2


def test_gate_result_for_old_m_ignored(c, hooks):
    w = _world(c)
    sid = _receive(c, w["a"])
    gid = _prepare(c, w, sid)
    tracker.sub_set(c, sid, m_sha="9" * 40)                        # 그새 재게이트로 M 이 바뀌었다(Task 5 몫)
    _report_gate(c, w["a"][1], gid, "green")
    sub = tracker.sub_get(c, sid)
    assert sub["gated_at"] is None and sub["state"] == "running"
    assert hooks == []


# ── 등록 ─────────────────────────────────────────────────────────────────────

def test_team_queue_not_registered_in_personal_mode(tmp_path):
    """개인 모드 프로세스에서 import 해도 기록 몫이 붙지 않는다 — 새 프로세스로 잰다(이 프로세스의 등록 표는
    다른 시험이 이미 건드렸을 수 있다)."""
    code = ("import work, team_queue\n"
            "print(sorted(k for k in ('merge_prepare', 'gate', 'merge_land', 'merge_after') if k in work._RECORDS)"
            " + sorted(work._UNCERTAIN))\n")
    env = {**os.environ, "WATCHDOG_MODE": "personal", "HOME": str(tmp_path)}
    out = subprocess.run([sys.executable, "-c", code], cwd=WD, env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]"


def test_register_records_keeps_existing_handler(c):
    def handler(payload):
        return None, "done", {}
    work.register("gate", handler)
    team_queue.register_records()
    assert work._HANDLERS["gate"] is handler                       # 실행기 쪽 처리기를 지우지 않는다
    assert work._RECORDS["gate"] is team_queue.record_gate
