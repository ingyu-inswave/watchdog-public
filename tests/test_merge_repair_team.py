"""팀 콘솔 P5 Task 12 — 수리 세션: 개인 큐와 팀 큐(이슈 #1161, 하위 설계 4 의 9.3, 결정 Y22).

- 개인 모드 `launch_repair` 는 그대로다 — 발사 인자·로그·알림을 고친 판 전 사본
  (`tests/fixtures/repair_launch_personal.json`)과 견준다. 사본을 다시 뜨려면 `WATCHDOG_REGEN_REPAIR_GOLDEN=1` 로 이
  시험을 한 번 돌린다(고치기 전 코드에서만 뜻이 있다).
- 팀 모드 개인 큐 수리는 콘솔 머신에서 띄우지 않고 그 요청 실행기로 `launch` 일을 넣는다(cwd 는 실행기가 알려 준 요청
  워크트리).
- 팀 큐 수리(`team_queue.launch_submission_repair`)는 이슈 「제출 #S 수리」(주인=제출자)를 만들고 제출자 실행기로
  `launch` 를 넣는다(cwd 는 그 실행기에 묶인 체크아웃 루트).
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import executor
import executor_api
import merge_worker
import people
import repos
import tracker
import work
from test_merge_local_team import (_isolate_git, _lease, _manifest, _member, _request,  # noqa: F401
                                   _run_on_executor, _sh, team, world)

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "repair_launch_personal.json")


# ── 개인 모드는 그대로 ───────────────────────────────────────────────────────────

def test_personal_repair_unchanged(tmp_path, monkeypatch):
    """개인 모드 `launch_repair` 의 발사 인자(프롬프트 전문·seq·cwd·display·무인)·이슈 로그·알림이 고친 판 전과 같다."""
    calls = []

    def _launch(*args, **kwargs):                       # 실 발사 대역 — 발사마다 다른 bg id
        calls.append((args, kwargs))
        return ("stub", 0, f"backgrounded · {len(calls):08x} · stub")
    monkeypatch.setattr(merge_worker.dispatch, "run_claude", _launch)
    wt = tmp_path / "wt"
    monkeypatch.setattr(merge_worker, "_spec", lambda row: {"path": str(tmp_path), "gate": ["sh", "gate.sh"]})
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda path, branch, listing=None: str(wt))
    notes = []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, body, kind="merge", dedup="": notes.append([title, body]))
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "이슈", size="M")
        got = {}
        for n, verdict in enumerate(("conflict", "gate_red"), start=1):
            row = {"id": 40 + n, "issue_id": iid, "repo": "r1", "base": "develop", "branch": f"feat-{n}",
                   "green": "초록", "detail": "", "state": "failed"}
            merge_worker.launch_repair(row, verdict, f"{verdict} 상세 — 파일 a.txt")
            args, kwargs = calls[-1]
            kwargs = dict(kwargs, cwd=kwargs["cwd"].replace(str(tmp_path), "<tmp>"))
            # 재등록 안내는 관제소 CLI 절대경로(`config.CLI_BIN`)를 싣는다 — 체크아웃마다 달라 자리표로 바꾼다(이슈 #1456)
            args = [a.replace(config.CLI_BIN, "<cli>") if isinstance(a, str) else a for a in args]
            got[verdict] = {"args": list(args), "kwargs": kwargs}
        got["logs"] = [re.sub(r"\d{4}-\d\d-\d\dT[\d:]+", "<t>", r["text"]) for r in reversed(tracker.logs(conn, iid))]
        got["notes"] = notes
        assert conn.execute("SELECT COUNT(*) FROM work WHERE kind='launch'").fetchone()[0] == 0
    finally:
        conn.close()
    if os.environ.get("WATCHDOG_REGEN_REPAIR_GOLDEN") == "1":
        with open(GOLDEN, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
    with open(GOLDEN, encoding="utf-8") as f:
        want = json.load(f)
    assert json.loads(json.dumps(got, ensure_ascii=False)) == want


# ── 팀 모드 개인 큐 수리 — 요청 실행기로 ──────────────────────────────────────────────

import team_queue  # noqa: E402


def _launches(conn):
    return [work._get(conn, r[0]) for r in conn.execute("SELECT id FROM work WHERE kind='launch' ORDER BY id")]


def _leased_payload(conn, eid):
    """실행기가 끌어올 때 받는 그 페이로드(`executor_api._out` — 콘솔에만 남는 칸을 빼고 세션 토큰을 싣는다)."""
    rows = work.lease(conn, eid, free=1, gate_free=0)
    assert [r["kind"] for r in rows] == ["launch"], rows
    return executor_api._out(conn, eid, rows[0])["payload"]


def _red_gate(world):
    seed = world["tmp"] / "seed"
    (seed / ".watchdog" / "repo.toml").write_text(_manifest("echo no-mark"))
    _sh(seed, "commit", "-q", "-am", "red gate")
    _sh(seed, "push", "-q", "origin", "develop")
    _sh(world["me"], "fetch", "-q", "origin")


def test_team_repair_goes_to_request_executor(world, team, monkeypatch, _isolate_dispatch_run_claude):
    """팀 모드 게이트 빨강 — 콘솔 머신에서 띄우지 않고(`dispatch.run_claude` 0회) 그 요청 실행기로 `launch` 일을 넣는다.
    cwd 는 실행기가 머지하며 본 요청 워크트리이고, 시킨 사람은 요청한 사람, 무인 아님. 실행기 `check` 를 넘는다."""
    _red_gate(world)
    uid, eid, _tok = _member(team)
    iid, rid = _request(team, uid, eid)
    row = _lease(team, eid)
    state, result = _run_on_executor(row, world["conf"], monkeypatch)
    assert result["verdict"] == "gate_red", result
    [step] = [s for s in result["effects"] if s[0] == "repair"]
    assert step[:2] == ["repair", "gate_red"]
    work.report(team, eid, row["id"], state, result)
    assert _isolate_dispatch_run_claude == [], "콘솔 머신에서 띄우면 안 된다"
    [launch] = _launches(team)
    assert (launch["executor_id"], launch["issue_id"], launch["requested_by"]) == (eid, iid, str(uid))
    p = launch["payload"]
    assert p["cwd"] == str(world["wt"]) and not p["skip_perms"]
    assert p["prompt"] == merge_worker.repair_prompt(tracker.merge_req(team, rid), "gate_red", step[2])
    assert p["session_row"]["user"] == uid
    leased = _leased_payload(team, eid)
    assert executor.check({"kind": "launch", "payload": leased}, world["conf"]) is None
    logs = [r["text"] for r in tracker.logs(team, iid)]
    assert any(t.startswith(f"[머지 수리 발사] feat-x — 실행기 {eid} 의 발사 일 #{launch['id']}") for t in logs), logs


def test_team_repair_without_worktree_is_not_launched(team, _isolate_dispatch_run_claude):
    """실행기가 요청 워크트리를 못 찾았으면(걸음에 자리가 없다) 띄우지 않는다 — 개인 모드의 「워크트리 없음」과 같다."""
    uid, eid, _tok = _member(team)
    iid, rid = _request(team, uid, eid)
    merge_worker.launch_repair(tracker.merge_req(team, rid), "conflict", "충돌 상세")
    assert _launches(team) == [] and _isolate_dispatch_run_claude == []


# ── 팀 큐 수리 — 제출자 실행기로 ─────────────────────────────────────────────────────

def _checkout(tmp_path):
    repo = tmp_path / "checkout"
    repo.mkdir()
    _sh(repo, "init", "-q", "-b", "develop")
    (repo / "a.txt").write_text("a\n")
    _sh(repo, "add", "a.txt")
    _sh(repo, "commit", "-q", "-m", "a")
    return repo


def _failed_sub(conn, uid, eid, detail="충돌: a.txt, b.txt"):
    sid = tracker.sub_insert(conn, repo="r1", base="develop", requested_by=uid, executor=eid, trigger="schedule",
                             head_sha="a" * 40, src_origin_sha="b" * 40, commits=2, requests=[7, 8],
                             bundle="s.bundle", state="failed")
    tracker.sub_set(conn, sid, detail=detail)
    return sid


@pytest.fixture
def submitter(team, tmp_path):
    uid, eid, _tok = _member(team)
    repo = _checkout(tmp_path)
    repos.bind(team, "r1", eid, str(repo))
    return {"uid": uid, "eid": eid, "repo": repo}


def test_submission_repair_creates_issue_owned_by_submitter(team, submitter):
    """제출 실패 → 이슈 「제출 #S 수리」(주인=제출자)를 만들고 제출자 실행기로 `launch` 를 넣는다(시킨 사람=제출자)."""
    uid, eid = submitter["uid"], submitter["eid"]
    sid = _failed_sub(team, uid, eid)
    wid = team_queue.launch_submission_repair(team, sid)
    assert isinstance(wid, int)
    w = work._get(team, wid)
    iid = w["issue_id"]
    issue = tracker.get(team, iid)
    assert issue["title"] == f"제출 #{sid} 수리"
    assert (issue["owner"], issue["owner_user"], issue["created_by"]) == ("me", uid, uid)
    assert (w["kind"], w["executor_id"], w["requested_by"], w["state"]) == ("launch", eid, str(uid), "queued")
    assert w["payload"]["skip_perms"] is False, "실행기가 무인을 켜지 않았다(hello 없음) — 무인 아님"
    logs = [r["text"] for r in tracker.logs(team, iid)]
    assert any(t.startswith(f"[머지 수리 발사] 제출 #{sid} — 실행기 {eid} 의 발사 일 #{wid}") for t in logs), logs


def test_submission_repair_prompt_has_four_steps(team, submitter):
    """프롬프트는 9.3 의 네 걸음 — 첫 걸음이 개인 `<base>` 에서 `repair/s<n>` 워크트리(F11), 둘째가 `origin/<base>`
    머지, 셋째가 개인 큐 등록, 넷째가 다시 제출. 실패 내용이 실린다."""
    sid = _failed_sub(team, submitter["uid"], submitter["eid"])
    w = work._get(team, team_queue.launch_submission_repair(team, sid))
    prompt, iid = w["payload"]["prompt"], w["issue_id"]
    steps = {int(m.group(1)): m.group(2) for m in re.finditer(r"(?m)^([1-4])\. (.*)$", prompt)}
    assert sorted(steps) == [1, 2, 3, 4], prompt
    assert steps[1].startswith(f"`git worktree add -b repair/s{sid} .worktrees/repair-s{sid} develop`"), steps[1]
    assert "origin/develop" not in steps[1], "수리 브랜치는 개인 develop 에서 딴다(spec 9.3, Y22)"
    assert "git fetch origin" in steps[2] and "git merge origin/develop" in steps[2]
    assert f"merge-request {iid} repair/s{sid}" in steps[3] and "--repo r1" in steps[3]
    assert "watchdog submit r1" in steps[4]
    assert "충돌: a.txt, b.txt" in prompt


def test_submission_repair_payload_passes_executor_check(team, submitter):
    """cwd 는 제출자 실행기에 묶인 체크아웃 루트, 페이로드 칸은 실행기의 닫힌 목록 안 — 실행기 `check` 를 넘는다."""
    sid = _failed_sub(team, submitter["uid"], submitter["eid"], detail="게이트 빨강: 실패 2건")
    team_queue.launch_submission_repair(team, sid)
    leased = _leased_payload(team, submitter["eid"])
    assert leased["cwd"] == str(submitter["repo"])
    assert set(leased) <= executor._STRUCT_KEYS | executor._OPTION_KEYS, set(leased)
    assert executor.check({"kind": "launch", "payload": leased}, {"repos": {"r1": str(submitter["repo"])}}) is None


def test_submission_repair_without_checkout_is_not_launched(team):
    """제출자 실행기에 그 저장소 체크아웃이 묶여 있지 않으면 띄우지 않고 이슈에 적는다."""
    uid, eid, _tok = _member(team)
    sid = _failed_sub(team, uid, eid)
    assert team_queue.launch_submission_repair(team, sid) is None
    assert _launches(team) == []
    iid = team.execute("SELECT id FROM issue WHERE title=?", (f"제출 #{sid} 수리",)).fetchone()[0]
    assert any(r["text"].startswith(f"[머지 수리 미발사] 제출 #{sid}") for r in tracker.logs(team, iid))


def test_repair_hold_when_live_session(team, submitter):
    """같은 제출(같은 수리 이슈)에 살아 있는 수리 세션이 있으면 `[머지 수리 보류]` 로그만 — 새 일도 새 이슈도 없다.
    팀 모드 개인 큐 수리도 같다(그 요청 이슈에 도는 발사가 있으면 보류)."""
    uid, eid = submitter["uid"], submitter["eid"]
    sid = _failed_sub(team, uid, eid)
    first = team_queue.launch_submission_repair(team, sid)
    team.execute("UPDATE work SET state='started' WHERE id=?", (first,))
    team.commit()
    assert team_queue.launch_submission_repair(team, sid) is None
    assert [w["id"] for w in _launches(team)] == [first]
    issues = team.execute("SELECT id FROM issue WHERE title=?", (f"제출 #{sid} 수리",)).fetchall()
    assert len(issues) == 1
    logs = [r["text"] for r in tracker.logs(team, issues[0][0])]
    assert any(t.startswith(f"[머지 수리 보류] 제출 #{sid} — ") for t in logs), logs
    # 개인 큐 수리 — 그 요청 이슈에 도는 발사가 있다.
    iid, rid = _request(team, uid, eid)
    held_by = work.enqueue(team, "launch", {"prompt": "p", "seq": "s", "cwd": "/w"}, executor_id=eid, issue_id=iid)
    merge_worker.launch_repair(tracker.merge_req(team, rid), "conflict", "충돌 상세",
                               worktree=str(submitter["repo"]))
    assert [w["id"] for w in _launches(team)] == [first, held_by]
    logs = [r["text"] for r in tracker.logs(team, iid)]
    assert any(t.startswith(f"[머지 수리 보류] feat-x (큐 {rid} · 머지 충돌) — ") for t in logs), logs
    # 막던 발사가 아직 돌면 팀 1분 검사의 재집기도 조용히 기다린다(줄도 일도 늘지 않는다).
    tracker.merge_req_mark(team, rid, "failed", "충돌 상세")
    before = len(tracker.logs(team, iid))
    got = merge_worker.sweep_held_repairs(team)
    assert (got["relaunched"], got["waiting"]) == (0, 1)
    assert [w["id"] for w in _launches(team)] == [first, held_by] and len(tracker.logs(team, iid)) == before


def test_team_held_repair_relaunched_once_after_blocker_ends(team, submitter):
    """보류된 팀 모드 개인 큐 수리 → 막던 발사가 끝남 → 팀 1분 검사(`executor_api.sweep`)가 보류 줄에 박힌 요청
    워크트리로 그 요청 실행기에 한 번 다시 띄운다(이슈 #959 의 팀 모드 몫). 다음 검사는 다시 띄우지 않는다."""
    uid, eid = submitter["uid"], submitter["eid"]
    iid, rid = _request(team, uid, eid)
    blocker = work.enqueue(team, "launch", {"prompt": "p", "seq": "s", "cwd": "/w"}, executor_id=eid, issue_id=iid)
    wt = str(submitter["repo"] / ".worktrees" / "feat-x")
    tracker.merge_req_mark(team, rid, "failed", "충돌 상세")
    merge_worker.launch_repair(tracker.merge_req(team, rid), "conflict", "충돌 상세", worktree=wt)
    held = [r["text"] for r in tracker.logs(team, iid) if r["text"].startswith("[머지 수리 보류]")]
    assert len(held) == 1 and held[0].endswith(f" · 자리 {wt}"), held
    executor_api.sweep(team)
    assert [w["id"] for w in _launches(team)] == [blocker], "막던 발사가 아직 queued — 기다린다"
    team.execute("UPDATE work SET state='done' WHERE id=?", (blocker,))
    team.commit()
    executor_api.sweep(team)
    launches = _launches(team)
    assert [w["id"] for w in launches][:1] == [blocker] and len(launches) == 2
    again = launches[1]
    assert (again["executor_id"], again["issue_id"], again["requested_by"]) == (eid, iid, str(uid))
    assert again["payload"]["cwd"] == wt
    logs = [r["text"] for r in tracker.logs(team, iid)]
    assert any(t.startswith(f"[머지 수리 재개] feat-x (큐 {rid})") for t in logs), logs
    executor_api.sweep(team)
    team.execute("UPDATE work SET state='done' WHERE id=?", (again["id"],))
    team.commit()
    executor_api.sweep(team)
    assert len(_launches(team)) == 2, "한 번만 다시 띄운다"


@pytest.mark.parametrize("allow", [True, False])
def test_repair_unattended_follows_executor_setting(team, submitter, allow):
    """무인 발사는 그 실행기가 `hello` 로 알린 `allow_skip_perms` 를 따른다(spec 9.3 「무인으로 돌리려면 자기 실행기
    설정에서 켠다」) — 켰으면 무인, 아니면 아님. 어느 쪽이든 실행기 `check` 를 넘는다. 개인 큐 수리도 같다."""
    uid, eid = submitter["uid"], submitter["eid"]
    team.execute("UPDATE executor SET hello=? WHERE id=?",
                 (json.dumps({"proto": 1, "allow_skip_perms": allow}), eid))
    team.commit()
    sid = _failed_sub(team, uid, eid)
    wid = team_queue.launch_submission_repair(team, sid)
    w = work._get(team, wid)
    assert w["payload"]["skip_perms"] is allow and w["payload"]["session_row"]["skip_perms"] == int(allow)
    leased = _leased_payload(team, eid)
    conf = {"repos": {"r1": str(submitter["repo"])}, "allow_skip_perms": allow}
    assert executor.check({"kind": "launch", "payload": leased}, conf) is None
    iid, rid = _request(team, uid, eid)
    merge_worker.launch_repair(tracker.merge_req(team, rid), "gate_red", "빨강", worktree=str(submitter["repo"]))
    assert _launches(team)[-1]["payload"]["skip_perms"] is allow
