"""팀 콘솔 P5 Task 11 — `merge_local` 을 기계 몫·기록 몫으로(이슈 #1161, 하위 설계 4 의 7.1·7.3·9.1).

먼저 개인 모드의 지금 결과를 고정한다(preflight F14) — 나누기 전 코드로 뜬 DB 상태 사본
(`tests/fixtures/merge_local_personal_snapshot.json`)과, 나눈 뒤 같은 픽스처로 뜬 상태가 같아야 한다.
사본을 다시 뜨려면 `WATCHDOG_REGEN_MERGE_LOCAL_SNAPSHOT=1` 로 이 시험을 한 번 돌린다(나누기 전 코드에서만 뜻이 있다).
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import merge_worker
import notify
import tracker
import work

SNAPSHOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures",
                        "merge_local_personal_snapshot.json")
_SHA_RE = re.compile(r"\b[0-9a-f]{7,64}\b")
_TIME_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")


@pytest.fixture(autouse=True)
def _isolate_git(tmp_path, monkeypatch):
    """git 전역 설정을 빈 임시 파일로 — 사용자 훅·설정이 끼지 않게(라이브 자리는 conftest 가 막는다)."""
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                 ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(k, v)


def _sh(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _commit(repo, name, body=None):
    (repo / name).write_text(body or f"{name}\n")
    _sh(repo, "add", name)
    _sh(repo, "commit", "-q", "-m", name)
    return _sh(repo, "rev-parse", "HEAD")


# ── 개인 모드 결과 고정(preflight F14) ────────────────────────────────────────

def _personal_repo(tmp_path, monkeypatch):
    """develop 위에 여러 갈래 브랜치 — 장면마다 하나씩 쓴다."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-q", "-b", "develop")
    _commit(r, "a.txt")
    for name in ("ok-skip", "ok-gate", "held", "conflict", "red"):
        _sh(r, "checkout", "-q", "-b", name, "develop")
        _commit(r, f"{name}.txt")
        _sh(r, "checkout", "-q", "develop")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(r))
    return r


def _norm(text, tmp):
    text = (text or "").replace(str(tmp), "<tmp>")
    text = _TIME_RE.sub("<t>", text)
    return _SHA_RE.sub("<sha>", text)


def _snapshot(conn, tmp, notes):
    reqs = [{"branch": r["branch"], "state": r["state"], "detail": _norm(r["detail"], tmp),
             "has_work": r["work_id"] is not None}
            for r in conn.execute("SELECT * FROM merge_request ORDER BY id")]
    works = []
    for r in conn.execute("SELECT * FROM work ORDER BY id"):
        res = json.loads(r["result"] or "{}")
        works.append({"kind": r["kind"], "state": r["state"], "requested_by": r["requested_by"],
                      "issue": r["issue_id"], "result": json.loads(_norm(json.dumps(res, ensure_ascii=False,
                                                                                    sort_keys=True), tmp))})
    logs = [_norm(r["text"], tmp) for r in conn.execute("SELECT text FROM issue_log ORDER BY id")]
    commits = [{"issue": r["issue_id"], "subject": r["subject"], "branch": r["branch"], "source": r["source"]}
               for r in conn.execute("SELECT * FROM issue_commit ORDER BY issue_id, subject")]
    halts = {r["key"]: _norm(r["value"], tmp)
             for r in conn.execute("SELECT key, value FROM setting WHERE key LIKE 'merge.halted%' ORDER BY key")}
    return {"requests": reqs, "work": works, "logs": logs, "commits": commits, "halts": halts,
            "notes": [_norm(n, tmp) for n in notes]}


def test_personal_merge_local_results_identical(tmp_path, monkeypatch):
    """개인 모드 `merge_local`(`run_local` → `work.run` → 처리기 → `process`) 다섯 장면의 DB 상태가 나누기 전과 같다 —
    게이트 생략 머지, 게이트 초록 머지, 겹침 보류, 게이트 충돌, 게이트 빨강(정지·수리), 그리고 페이로드가 다른 일의 거절."""
    repo = _personal_repo(tmp_path, monkeypatch)
    notes = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: notes.append(
        f"{kind} | {title} | {kw.get('body', '')}"))
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a, **kw: None)
    verdicts = {"ok-gate": (True, "게이트 초록"), "conflict": (False, "충돌: 선병합 실패"),
                "red": (False, "게이트 red — 실패 2건")}
    monkeypatch.setattr(merge_worker, "run_gate", lambda spec, b, base, rid=None, msg=None: verdicts[b])
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "이슈", size="M")
        rows = {}
        for name in ("ok-skip", "ok-gate", "held", "conflict", "red"):
            rid = tracker.merge_req_create(conn, iid, name, f"{name} 초록")
            tracker.merge_req_mark(conn, rid, "approved", "")
            rows[name] = rid
        got = {}
        # 게이트 생략 — 브랜치가 develop 을 이미 담는다.
        got["ok-skip"] = merge_worker.run_local(tracker.merge_req(conn, rows["ok-skip"]))
        # develop 이 움직였으니 남은 장면은 게이트를 탄다.
        _sh(repo, "checkout", "-q", "develop")
        got["ok-gate"] = merge_worker.run_local(tracker.merge_req(conn, rows["ok-gate"]))
        (repo / "held.txt").write_text("편집 중\n")
        got["held"] = merge_worker.run_local(tracker.merge_req(conn, rows["held"]), prev_detail="")
        os.remove(repo / "held.txt")
        got["conflict"] = merge_worker.run_local(tracker.merge_req(conn, rows["conflict"]))
        got["red"] = merge_worker.run_local(tracker.merge_req(conn, rows["red"]))
        bad = dict(tracker.merge_req(conn, rows["held"]))
        with pytest.raises(work.Refused):
            work.run("merge_local", {"request": bad["id"], "repo": bad["repo"], "base": bad["base"],
                                     "branch": "other", "issue": iid, "green": "g"}, requested_by="merge-queue")
        snap = _snapshot(conn, tmp_path, notes)
    finally:
        conn.close()
    snap["values"] = {k: [v[0], _norm(v[1], tmp_path), v[2]] for k, v in got.items()}
    if os.environ.get("WATCHDOG_REGEN_MERGE_LOCAL_SNAPSHOT") == "1":
        with open(SNAPSHOT, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
    with open(SNAPSHOT, encoding="utf-8") as f:
        want = json.load(f)
    assert json.loads(json.dumps(snap, ensure_ascii=False)) == want


# ── 팀 모드 — 실행기 몫과 콘솔 몫 ────────────────────────────────────────────────

import auth  # noqa: E402
import executor  # noqa: E402
import merge_bundles  # noqa: E402
import merge_queue  # noqa: E402
import people  # noqa: E402
import repos  # noqa: E402
import team_queue  # noqa: E402

GATE_MARK = "gate-pass-mark"


def _manifest(cmd='echo gate-pass-mark'):
    return ("schema = 1\n\n[repo]\nbase = \"develop\"\n\n[gate]\n"
            f"cmd = [\"sh\", \"-c\", \"{cmd}\"]\nmarks = [\"{GATE_MARK}\"]\n")


@pytest.fixture
def world(tmp_path, monkeypatch):
    """origin(bare, develop 에 선언) — `me` 는 이 실행기의 체크아웃(개인 develop), `other` 는 남의 PC. 요청 브랜치
    `feat-x` 는 `me` 의 워크트리 `.worktrees/feat-x` 에 있고 원장 파일을 하나 품는다. 그 뒤 개인 develop 이 한 커밋
    움직였다(게이트를 탄다)."""
    origin = tmp_path / "origin.git"
    _sh(tmp_path, "init", "-q", "--bare", "-b", "develop", str(origin))
    seed = tmp_path / "seed"
    _sh(tmp_path, "clone", "-q", str(origin), str(seed))
    _sh(seed, "symbolic-ref", "HEAD", "refs/heads/develop")
    os.makedirs(seed / ".watchdog")
    (seed / ".watchdog" / "repo.toml").write_text(_manifest())
    _sh(seed, "add", ".")
    _sh(seed, "commit", "-q", "-m", "manifest")
    _sh(seed, "push", "-q", "origin", "develop")
    me, other = tmp_path / "me", tmp_path / "other"
    for c in (me, other):
        _sh(tmp_path, "clone", "-q", str(origin), str(c))
    wt = me / ".worktrees" / "feat-x"
    _sh(me, "worktree", "add", "-q", "-b", "feat-x", str(wt), "develop")
    _commit(wt, "feature.txt")
    os.makedirs(wt / ".superpowers" / "sdd" / "plan-x")
    (wt / ".superpowers" / "sdd" / "plan-x" / "progress.md").write_text("Task 1: 끝\n")
    _commit(me, "local-move.txt")                                 # 개인 develop 이 움직였다
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "locks" / "merge-worker.lock"))
    return {"origin": origin, "me": me, "other": other, "wt": wt, "tmp": tmp_path,
            "conf": {"repos": {"r1": str(me)}, "gate": {"where": "local", "max_parallel": 1}}}


@pytest.fixture
def team(monkeypatch):
    """팀 모드 콘솔 DB — 기록 몫 등록은 이 시험 안에서만 산다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(work, "_RECORDS", dict(work._RECORDS))
    monkeypatch.setattr(work, "_HANDLERS", dict(work._HANDLERS))
    monkeypatch.setattr(work, "_UNCERTAIN", dict(work._UNCERTAIN))
    team_queue.register_records()
    conn = tracker.connect()
    try:
        repos.add(conn, "r1", github="o/r1", base="develop")
        yield conn
    finally:
        conn.close()
        auth.bind(auth.ANON)


def _member(conn, login="mia"):
    uid = people.add(conn, login, role="member")
    eid, tok = people.executor_new(conn, uid, f"{login}-pc")
    people.set_default_executor(conn, uid, eid)
    return uid, eid, tok


def _request(conn, uid, eid, branch="feat-x", issue=None):
    """사람이 등록한 개인 큐 요청 → (이슈, 요청 번호). 자동 처리라 곧장 그 실행기의 `merge_local` 일이 들어간다."""
    iid = issue or tracker.create(conn, "이슈", size="M")
    auth.bind(auth.Principal(uid, "member", "cookie"))
    code, text = merge_queue.handle_request_api(iid, branch, "esq-test 초록", "r1")
    assert code == 200, text
    rid = conn.execute("SELECT MAX(id) FROM merge_request").fetchone()[0]
    return iid, rid


def _lease(conn, eid):
    rows = work.lease(conn, eid, free=0, gate_free=1)
    assert len(rows) == 1 and rows[0]["kind"] == "merge_local", rows
    work.report(conn, eid, rows[0]["id"], "started", {}, lease_sec=1800)
    return rows[0]


def _run_on_executor(row, conf, monkeypatch):
    """실행기 배선 그대로(`executor._call`) — 그동안 콘솔 DB 를 열면 시험이 선다(실행기 머신에는 콘솔 DB 가 없다)."""
    real = tracker.connect

    def _no_db(*a, **kw):
        raise AssertionError("실행기 몫이 콘솔 DB 를 열었다")
    monkeypatch.setattr(tracker, "connect", _no_db)
    try:
        return executor._call("merge_local", executor._handler_payload("merge_local", row["payload"], conf), conf)
    finally:
        monkeypatch.setattr(tracker, "connect", real)


def test_team_merge_local_records_commits_on_console(world, team, monkeypatch):
    """등록 → 그 실행기의 `merge_local` → 실행기가 개인 develop 에 머지(게이트한 M 으로 fast-forward) → 결과를 콘솔이
    적는다: 요청 merged(detail 첫 토큰이 sha), 커밋 기록·원장 사본·로그는 콘솔 DB 에, 워크트리 정리는 실행기에서."""
    uid, eid, _tok = _member(team)
    iid, rid = _request(team, uid, eid)
    req = tracker.merge_req(team, rid)
    assert (req["executor"], req["requested_by"], req["state"]) == (eid, uid, "approved")
    row = _lease(team, eid)
    assert row["id"] == req["work_id"]
    assert tracker.merge_req(team, rid)["state"] == "running", "실행기가 시작을 보고하면 running"
    assert set(row["payload"]) == {"request", "repo", "base", "branch", "issue", "green", "prev_detail"}
    state, result = _run_on_executor(row, world["conf"], monkeypatch)
    assert state == "done", result
    assert result["verdict"] == "ok" and result["how"] == "ff"
    for key in ("sha", "commits", "tree", "ledger", "effects"):
        assert key in result, key
    me = world["me"]
    assert _sh(me, "rev-parse", "--short", "develop") == result["sha"]
    assert _sh(me, "merge-base", "--is-ancestor", "feat-x", "develop") == ""
    assert [e["subject"] for e in result["commits"]["entries"]] == ["feature.txt"]
    assert [f["path"] for f in result["ledger"]["files"]] == [".superpowers/sdd/plan-x/progress.md"]
    work.report(team, eid, row["id"], state, result)
    req = tracker.merge_req(team, rid)
    assert req["state"] == "merged" and req["detail"].split()[0] == result["sha"]
    assert [r["subject"] for r in team.execute("SELECT subject FROM issue_commit WHERE issue_id=?", (iid,))] \
        == ["feature.txt"]
    assert team.execute("SELECT content FROM ledger_copy WHERE issue_id=?", (iid,)).fetchone()[0] == "Task 1: 끝\n"
    logs = [r["text"] for r in tracker.logs(team, iid)]
    assert any(t.startswith("[머지 완료] feat-x → develop 게이트한 머지 커밋으로 fast-forward") for t in logs), logs
    assert any(t.startswith("[커밋 기록] 1건") for t in logs), logs
    assert work._get(team, row["id"])["state"] == "done"


def test_team_merged_request_listed_for_submit(world, team, monkeypatch):
    """결정 T8b — 팀 모드 기록이 남긴 merged 요청의 `detail` 첫 토큰이 머지 sha 라서 제출 후보
    (`GET /api/merge/submissions/merged` 의 몸통 `merge_bundles.merged_unsubmitted`)에 그 sha 로 실린다."""
    uid, eid, _tok = _member(team)
    _iid, rid = _request(team, uid, eid)
    row = _lease(team, eid)
    state, result = _run_on_executor(row, world["conf"], monkeypatch)
    work.report(team, eid, row["id"], state, result)
    assert merge_bundles.merged_unsubmitted(team, eid, "r1") == [{"id": rid, "sha": result["sha"]}]


def test_team_merge_local_refuses_foreign_branch(world, team, monkeypatch):
    """요청 브랜치가 이 실행기의 저장소에 없으면 실행기가 거절하고, 콘솔은 요청을 실패로 적는다(실행기 이름을 붙여)."""
    uid, eid, _tok = _member(team)
    conf = dict(world["conf"], repos={"r1": str(world["other"])})       # 남의 PC 체크아웃 — feat-x 가 없다
    iid, rid = _request(team, uid, eid)
    row = _lease(team, eid)
    state, result = _run_on_executor(row, conf, monkeypatch)
    assert state == "refused" and result["reason"].startswith(merge_worker.FOREIGN_BRANCH)
    work.report(team, eid, row["id"], state, result)
    req = tracker.merge_req(team, rid)
    assert req["state"] == "failed"
    assert req["detail"] == f"{merge_worker.FOREIGN_BRANCH} — mia-pc"
    assert any(merge_worker.FOREIGN_BRANCH in r["text"] for r in tracker.logs(team, iid))
    assert _sh(world["other"], "rev-parse", "develop") == _sh(world["other"], "rev-parse", "origin/develop")


def test_team_halt_key_per_executor(world, team, monkeypatch):
    """게이트 빨강은 그 실행기의 개인 큐만 세운다 — `merge.halted.<실행기 id>.<저장소>`. 콘솔 전체 키는 그대로이고,
    선 큐에는 새 일을 넣지 않지만 남의 실행기 요청은 들어간다."""
    (world["tmp"] / "seed" / ".watchdog" / "repo.toml").write_text(_manifest("echo no-mark"))
    seed = world["tmp"] / "seed"
    _sh(seed, "commit", "-q", "-am", "red gate")
    _sh(seed, "push", "-q", "origin", "develop")
    _sh(world["me"], "fetch", "-q", "origin")
    uid, eid, _tok = _member(team)
    iid, rid = _request(team, uid, eid)
    row = _lease(team, eid)
    state, result = _run_on_executor(row, world["conf"], monkeypatch)
    assert state == "failed" and result["verdict"] == "gate_red", result
    work.report(team, eid, row["id"], state, result)
    assert tracker.merge_req(team, rid)["state"] == "failed"
    key = merge_worker.halt_key("r1", eid)
    assert key == f"merge.halted.{eid}.r1"
    assert "게이트 red" in tracker.setting_get(team, key, "")
    assert tracker.setting_get(team, "merge.halted.r1", "") == ""
    assert tracker.setting_get(team, merge_worker.HALT_KEY, "") == ""
    # 선 큐 — 새 요청은 approved 로 남고 일이 들어가지 않는다.
    _sh(world["wt"], "checkout", "-q", "-b", "feat-y")
    _iid2, rid2 = _request(team, uid, eid, branch="feat-y", issue=iid)
    assert tracker.merge_req(team, rid2)["state"] == "approved"
    assert merge_worker.enqueue_team_local(team, rid2) == []
    # 남의 실행기 개인 큐는 그대로 돈다.
    bob, bob_eid, _t = _member(team, "bob")
    _iid3, rid3 = _request(team, bob, bob_eid, branch="feat-z", issue=iid)
    assert work._get(team, tracker.merge_req(team, rid3)["work_id"])["state"] == "queued"


def test_team_not_done_requeues_same_request(world, team, monkeypatch):
    """개인 락을 다른 프로세스가 쥐면 실행기는 「끝나지 않음」이고, 콘솔은 같은 일을 `not_before` 를 붙여 다시 넣고
    요청의 `work_id` 를 새 일로 옮긴다(preflight F4) — 요청은 실패가 아니다."""
    uid, eid, _tok = _member(team)
    _iid, rid = _request(team, uid, eid)
    row = _lease(team, eid)
    held = merge_worker.lock_path("r1")      # 그 저장소 개인 락(이슈 #1538 — 저장소마다)
    os.makedirs(os.path.dirname(held), exist_ok=True)
    code = ("import fcntl, sys\nf = open(sys.argv[1], 'w')\nfcntl.flock(f.fileno(), fcntl.LOCK_EX)\n"
            "print('locked', flush=True)\nsys.stdin.read()\n")
    p = subprocess.Popen([sys.executable, "-c", code, held], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "locked"
        state, result = _run_on_executor(row, world["conf"], monkeypatch)
    finally:
        p.stdin.close()
        p.wait(timeout=10)
        p.stdout.close()
    assert (state, result.get("not_done")) == ("done", merge_worker.LOCK_BUSY)
    work.report(team, eid, row["id"], state, result)
    req = tracker.merge_req(team, rid)
    new = work._get(team, req["work_id"])
    assert req["state"] == "approved" and new["id"] != row["id"], "시작하지 못했으니 다시 취소할 수 있다"
    assert new["state"] == "queued" and new["not_before"] and new["kind"] == "merge_local"


def test_recover_measures_merge_local(world, monkeypatch):
    """장부에 「시작」만 남은 `merge_local` 은 다시 하지 않고 잰다(결정 Y14, Task 9 의 재기 갈래) — 브랜치 끝이 개인
    develop 의 조상이면 `done`(`verdict` ok, sha), 아니면 `failed`(「실행기가 머지 도중 멈췄다」). 데몬 시작 정리와
    다시 받은 일(`run_one` 의 장부 갈래) 둘 다."""
    me = world["me"]
    _sh(me, "merge", "-q", "--no-ff", "feat-x", "-m", "죽기 전의 머지")
    _sh(me, "branch", "-q", "feat-gone", "feat-x~0")
    _commit(world["wt"], "after.txt")                                  # feat-x 가 다시 앞섰다 — 머지 전
    p_merged = {"request": 1, "repo": "r1", "base": "develop", "branch": "feat-gone", "issue": 1, "green": "g"}
    p_open = dict(p_merged, request=2, branch="feat-x")
    j = executor.Journal(executor.JOURNAL)
    j.start(201, "merge_local", 1, payload=p_merged)
    j.start(202, "merge_local", 1, payload=p_open)
    d = executor.Daemon(world["conf"], client=object(), journal=executor.Journal(executor.JOURNAL))
    d.prepare()
    got201, got202 = d.journal.seen(201), d.journal.seen(202)
    assert got201["state"] == "done" and got201["result"]["verdict"] == "ok" and got201["result"]["measured"]
    assert got201["result"]["sha"] == _sh(me, "rev-parse", "--short", "develop")
    assert got202["state"] == "failed" and got202["result"]["summary"] == merge_worker.LATE_FAILED_WHY
    j2 = executor.Journal(executor.JOURNAL)
    j2.start(203, "merge_local", 1, payload=p_merged)
    sent = []

    class Rep:
        def report(self, wid, state, result, lease_sec=None):
            sent.append((wid, state, result.get("verdict")))
            return {}
    monkeypatch.setattr(executor, "_execute", lambda item, conf, journal=None: pytest.fail("다시 실행하면 안 된다"))
    executor.run_one({"id": 203, "kind": "merge_local", "payload": p_merged}, world["conf"], j2, Rep())
    assert sent == [(203, "done", "ok")]


def test_team_measured_result_marks_request(world, team, monkeypatch):
    """콘솔 기록 몫이 잰 결과를 개인 모드 재기와 같이 적는다 — merged 면 detail 첫 토큰이 sha(T8b 의 꼴)."""
    uid, eid, _tok = _member(team)
    _iid, rid = _request(team, uid, eid)
    row = _lease(team, eid)
    work.report(team, eid, row["id"], "done", {"verdict": "ok", "sha": "abcdef1", "measured": True})
    req = tracker.merge_req(team, rid)
    assert req["state"] == "merged" and req["detail"].startswith("abcdef1 — 확인 불가 뒤 잼")
    assert merge_bundles.merged_unsubmitted(team, eid, "r1") == [{"id": rid, "sha": "abcdef1"}]


def test_session_token_request_goes_to_session_executor(world, team):
    """등록의 실행기 — 세션 토큰이면 그 세션의 실행기, 사람이면 그 사람의 기본 실행기. 남의 실행기 세션은 403."""
    uid, eid, _tok = _member(team)
    second, _t = people.executor_new(team, uid, "laptop")
    iid = tracker.create(team, "이슈", size="M")
    auth.bind(auth.Principal(uid, "member", "session", executor_id=second))
    code, text = merge_queue.handle_request_api(iid, "feat-a", "초록", "r1")
    assert code == 200 and "실행기: laptop" in text, text
    rid = team.execute("SELECT MAX(id) FROM merge_request").fetchone()[0]
    assert tracker.merge_req(team, rid)["executor"] == second
    work_row = work._get(team, tracker.merge_req(team, rid)["work_id"])
    assert work_row["executor_id"] == second
    auth.bind(auth.Principal(uid, "member", "cookie"))
    code, _text = merge_queue.handle_request_api(iid, "feat-b", "초록", "r1")
    rid = team.execute("SELECT MAX(id) FROM merge_request").fetchone()[0]
    assert code == 200 and tracker.merge_req(team, rid)["executor"] == eid
    bob, _bob_eid, _t = _member(team, "bob")
    auth.bind(auth.Principal(bob, "member", "session", executor_id=eid))
    code, _text = merge_queue.handle_request_api(iid, "feat-c", "초록", "r1")
    assert code == 403


def test_drain_does_nothing_in_team_mode(team, monkeypatch):
    monkeypatch.setattr(merge_worker, "acquire_lock", lambda: pytest.fail("팀 모드 drain 이 락을 잡았다"))
    assert merge_worker.drain(repo="edge")["merged"] == 0


# ── 결정 T3a — 팀 모드 `/merge/auto`·`/merge/resume` 은 그 실행기의 키만 ─────────────────────

@pytest.fixture
def team_console(monkeypatch):
    import socket
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: "merge-local-team-token")

    def _no_proc(*a, **kw):
        raise OSError("merge_local team: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"merge_local team: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    tracker.connect().close()
    with lc:
        yield lc


def _login(login, role="member", executor=None):
    c = tracker.connect()
    try:
        uid = people.add(c, login, role=role)
        eid = ""
        if executor:
            eid = people.executor_new(c, uid, executor)[0]
            people.set_default_executor(c, uid, eid)
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    return {"Cookie": f"{auth.COOKIE}={cookie}"}, csrf, eid


def _post(lc, path, headers, csrf, body=""):
    return lc.request("POST", path, {**headers, "Content-Type": "application/x-www-form-urlencoded"},
                      f"token={csrf}&{body}".encode())


def _setting(key):
    c = tracker.connect()
    try:
        return tracker.setting_get(c, key, None)
    finally:
        c.close()


def _set(key, value):
    c = tracker.connect()
    try:
        tracker.setting_set(c, key, value)
        repos.add(c, "r1", github="o/r1", base="develop") if repos.get(c, "r1") is None else None
    finally:
        c.close()


def test_member_cannot_change_console_wide_keys(team_console):
    """멤버의 자동 토글·정지 해제는 권한 검사가 고른 그 실행기의 키(`merge.auto.<id>`·`merge.halted.<id>.<저장소>`)만
    바꾼다 — 콘솔 전체 키(`merge.auto`·`merge.halted`·`merge.halted.<저장소>`)는 그대로다(결정 T3a)."""
    mia, csrf, mia_ex = _login("mia", executor="mia-pc")
    _set("merge.auto", "1")
    _set("merge.halted", "콘솔 전체 정지")
    _set("merge.halted.r1", "옛 저장소 정지")
    _set(f"merge.halted.{mia_ex}.r1", "mia 개인 큐 정지")
    status, _h, body = _post(team_console, "/merge/auto", mia, csrf, "to=0")
    assert status == 302, (status, body[:200])
    assert _setting(f"merge.auto.{mia_ex}") == "0"
    assert _setting("merge.auto") == "1"
    status, _h, body = _post(team_console, f"/merge/resume?repo=r1&executor={mia_ex}", mia, csrf)
    assert status == 302, (status, body[:200])
    assert _setting(f"merge.halted.{mia_ex}.r1") == ""
    assert _setting("merge.halted") == "콘솔 전체 정지"
    assert _setting("merge.halted.r1") == "옛 저장소 정지"
    # 남의 실행기를 가리키면 권한 검사가 막고, 그 실행기의 키도 안 바뀐다.
    _bob, _bcsrf, bob_ex = _login("bob", executor="bob-pc")
    _set(f"merge.halted.{bob_ex}.r1", "bob 정지")
    status, _h, _b = _post(team_console, f"/merge/resume?repo=r1&executor={bob_ex}", mia, csrf)
    assert status == 403
    assert _setting(f"merge.halted.{bob_ex}.r1") == "bob 정지"


# ── 고침 1 — 요청이 갇히지 않는다 ─────────────────────────────────────────────────────

def test_team_cancel_while_executor_offline(world, team):
    """실행기가 꺼져 일이 `queued` 인 동안 요청은 approved 라 사람이 취소할 수 있고, 취소는 그 일도 함께 취소한다.
    같은 브랜치를 다시 등록할 수 있다. 일이 결과 없이 취소되면 요청은 approved 로 남아 1분 검사가 다시 넣는다.
    실행기가 시작을 보고한 뒤에는 running 이고 취소되지 않는다."""
    uid, eid, _tok = _member(team)
    iid, rid = _request(team, uid, eid)
    req = tracker.merge_req(team, rid)
    wid = req["work_id"]
    assert req["state"] == "approved" and work._get(team, wid)["state"] == "queued"
    assert merge_queue.handle_cancel(rid, {})[0] == 200
    assert tracker.merge_req(team, rid)["state"] == "canceled"
    assert work._get(team, wid)["state"] == "cancelled"
    # 같은 브랜치 다시 등록 — 열린 요청이 없다.
    _iid, rid2 = _request(team, uid, eid, issue=iid)
    wid2 = tracker.merge_req(team, rid2)["work_id"]
    # 일만 다른 길로 취소됐다(사람이 일 표에서, 실행기 정리 따위) — 요청은 approved 로 남고 다음 검사가 다시 넣는다.
    assert work.cancel(team, wid2, by="t")
    assert tracker.merge_req(team, rid2)["state"] == "approved"
    later = (dt.datetime.now() + dt.timedelta(seconds=merge_worker.TEAM_RETRY_SEC + 5)).isoformat(timespec="seconds")
    [wid3] = merge_worker.enqueue_team_local(team, now=later)
    assert tracker.merge_req(team, rid2)["work_id"] == wid3 and work._get(team, wid3)["state"] == "queued"
    assert merge_worker.enqueue_team_local(team, now=later) == [], "열린 일이 있으면 다시 넣지 않는다"
    # 실행기가 집어 시작했다 — running, 취소 안 됨.
    row = _lease(team, eid)
    assert row["id"] == wid3 and tracker.merge_req(team, rid2)["state"] == "running"
    merge_queue.handle_cancel(rid2, {})
    assert tracker.merge_req(team, rid2)["state"] == "running" and work._get(team, wid3)["state"] == "started"


def test_team_cancel_refused_once_leased(world, team):
    """실행기가 집었지만(`leased`) 아직 시작 보고가 안 닿았다 — 요청은 approved 여도 취소하지 않는다(머지가 돌 수 있다)."""
    uid, eid, _tok = _member(team)
    _iid, rid = _request(team, uid, eid)
    [row] = work.lease(team, eid, free=0, gate_free=1)
    assert tracker.merge_req(team, rid)["state"] == "approved"
    assert merge_worker.cancel_team_local(team, rid) is False
    assert tracker.merge_req(team, rid)["state"] == "approved" and work._get(team, row["id"])["state"] == "leased"


# ── 고침 2 — 팀 모드 단발 실행은 콘솔에서 머지하지 않고, 기록 몫은 어느 길이든 한 번 ──────────────

def _count_records(monkeypatch, team_mode):
    """기록 몫이 불린 끝 상태 목록 — 처리기 안의 길(모듈 이름 `record_merge_local`)과 일 표의 길(`work._RECORDS`) 둘 다 센다."""
    calls = []
    real = merge_worker.record_merge_local
    monkeypatch.setattr(merge_worker, "record_merge_local", lambda *a: (calls.append(a[2]), real(*a))[1])
    if team_mode:
        monkeypatch.setitem(work._RECORDS, "merge_local", lambda *a: (calls.append(a[2]), real(*a))[1])
    return calls


def test_personal_record_runs_once(monkeypatch):
    """개인 모드 — 처리기 안에서 한 번(`_record_here`), 일 표에는 붙이지 않는다(F14 — 모듈 끝 등록이 `record=None`).
    일 표는 개인 콘솔이 뜬 그대로(merge_worker 가 등록한 판)로 돌린다 — 같은 프로세스의 다른 시험이 팀 모드 기록 몫을
    남겼을 수 있다."""
    monkeypatch.setattr(work, "_RECORDS", dict(work._RECORDS))
    work.register("merge_local", merge_worker._merge_local, record=None)
    calls = _count_records(monkeypatch, False)
    if "merge_local" in work._RECORDS:                        # 여기 붙어 있으면 그 길도 센다 — 두 번이면 선다
        monkeypatch.setitem(work._RECORDS, "merge_local", lambda *a: calls.append(a[2]))
    monkeypatch.setattr(merge_worker, "process", lambda rid, **kw: (True, "머지", "ok"))
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "이슈", size="M")
        rid = tracker.merge_req_create(conn, iid, "feature", "초록")
        tracker.merge_req_mark(conn, rid, "approved", "")
        assert merge_worker.run_local(tracker.merge_req(conn, rid)) == (True, "머지", "ok")
    finally:
        conn.close()
    assert calls == ["done"]


def test_team_run_never_merges_on_console_and_records_once(world, team, monkeypatch):
    """팀 모드 `merge_queue.run`(`POST /merge/<id>/run`)은 콘솔 머신에서 머지하지 않고 그 실행기로 일을 넣는다. 기록 몫은
    실행기 결과가 닿을 때 한 번이다. 처리기를 콘솔 안에서 부르는 길(`work.run`)이 생겨도 한 번이다(`_record_here` 는 팀
    모드에서 안 부른다)."""
    calls = _count_records(monkeypatch, True)
    monkeypatch.setattr(merge_worker, "process", lambda *a, **kw: pytest.fail("팀 모드 콘솔이 머지했다"))
    uid, eid, _tok = _member(team)
    team.execute("INSERT INTO setting(key,value,updated) VALUES(?,?,?)", (merge_worker.auto_key(eid), "0", "t"))
    team.commit()
    _iid, rid = _request(team, uid, eid)                      # 승인 대기 모드 — waiting
    ok, why = merge_queue.run(rid)
    assert not ok and "실행기가 머지한다" in why
    tracker.merge_req_mark(team, rid, "approved", "")
    ok, why = merge_queue.run(rid)
    assert ok, why
    req = tracker.merge_req(team, rid)
    assert work._get(team, req["work_id"])["executor_id"] == eid and calls == []
    row = _lease(team, eid)
    state, result = _run_on_executor(row, world["conf"], monkeypatch)
    work.report(team, eid, row["id"], state, result)
    assert calls == ["done"] and tracker.merge_req(team, rid)["state"] == "merged"
    # 콘솔 안 처리기 길 — 기록 몫은 `work.run` 이 붙은 기록으로 한 번만.
    monkeypatch.setattr(merge_worker, "merge_local_machine",
                        lambda p, conf=None: ((True, "x", "ok"), "done", {"verdict": "ok", "request": p["request"]}))
    work.run("merge_local", dict(row["payload"]), requested_by="t")
    assert calls == ["done", "done"]


# ── 고침 2 — 시작 보고가 안 닿은 채 머지된 일도 잰 결과가 적힌다(Y14) ────────────────────

@pytest.mark.parametrize("verdict,want", [("ok", "merged"), ("failed", "failed")])
def test_measured_result_recorded_when_started_report_lost(world, team, verdict, want):
    """실행기가 일을 집었는데(`leased`) 시작 보고가 콘솔에 안 닿았다 — 요청은 approved 다. 실행기가 머지한 뒤 결과
    없이 죽었고, 재기 때 잰 결과가 온다. 콘솔은 그 결과를 한 번 적고(요청 merged·failed), 1분 검사는 그 요청을 다시
    넣지 않는다(같은 브랜치를 다시 머지하지 않는다)."""
    uid, eid, _tok = _member(team)
    iid, rid = _request(team, uid, eid)
    [row] = work.lease(team, eid, free=0, gate_free=1)               # 시작 보고는 없다
    assert tracker.merge_req(team, rid)["state"] == "approved"
    result = ({"verdict": "ok", "sha": "abcdef1", "measured": True} if verdict == "ok"
              else {"verdict": "failed", "summary": merge_worker.LATE_FAILED_WHY, "measured": True})
    work.report(team, eid, row["id"], "done" if verdict == "ok" else "failed", result)
    req = tracker.merge_req(team, rid)
    assert req["state"] == want
    if verdict == "ok":
        assert req["detail"].split()[0] == "abcdef1"
        late = [r["text"] for r in tracker.logs(team, iid) if r["text"].startswith("[머지 완료(늦은 확인)]")]
        assert len(late) == 1
    later = (dt.datetime.now() + dt.timedelta(seconds=merge_worker.TEAM_RETRY_SEC + 5)).isoformat(timespec="seconds")
    assert merge_worker.enqueue_team_local(team, now=later) == []
    assert team.execute("SELECT COUNT(*) FROM work WHERE kind='merge_local'").fetchone()[0] == 1


def test_not_done_requeue_is_one_transaction(world, team, monkeypatch):
    """「끝나지 않음」 기록에서 새 일을 넣은 뒤 요청 칸을 고치다 실패하면 둘 다 되돌린다 — 반쯤 적힌 틈(새 일은 있는데
    요청은 옛 일을 가리킴)이 남지 않는다."""
    uid, eid, _tok = _member(team)
    _iid, rid = _request(team, uid, eid)
    row = _lease(team, eid)
    real_now = tracker._now

    def broken_now(*a, **kw):                                    # 기록 몫에서 `tracker._now` 는 요청 칸 고치기에만 쓰인다
        raise RuntimeError("요청 칸 고치기 실패")
    monkeypatch.setattr(tracker, "_now", broken_now)
    enqueued = []
    real_requeue = work.requeue_later
    monkeypatch.setattr(work, "requeue_later", lambda *a, **kw: enqueued.append(real_requeue(*a, **kw)) or enqueued[-1])
    work.report(team, eid, row["id"], "done", {"not_done": merge_worker.LOCK_BUSY, "request": rid})
    monkeypatch.setattr(tracker, "_now", real_now)
    assert len(enqueued) == 1, "새 일은 넣었었다 — 그 뒤 요청 칸 고치기에서 섰다"
    assert team.execute("SELECT COUNT(*) FROM work WHERE kind='merge_local'").fetchone()[0] == 1
    assert tracker.merge_req(team, rid)["work_id"] == row["id"]


# ── 판 번호(이슈 #2078) — 팀 모드도 `--pan` 을 받아 개인 큐 머지 때 판을 끝내고 같은 이슈를 깨운다 ─────────────

def test_team_pan_request_lands_and_wakes_same_issue(world, team, monkeypatch):
    """판 장부 이슈의 `--pan 2` 등록 → 그 실행기의 `merge_local` → 콘솔이 결과를 적는 자리(`_replay` 의 resume)에서
    판 2 에 `끝남 <개인 큐 머지 sha>` 가 적히고, 머지 재개가 판 번호를 싣고 불린다. 팀 머지 큐 설계(#1161 9.1·Y20)의
    「`wait:merge` 재개는 개인 큐 머지 때」와 같은 자리다 — 개인 모드의 로컬 develop 머지와 짝이다."""
    import batch
    import pan_ledger
    from test_pan_ledger import LEDGER
    seen = []
    monkeypatch.setattr(batch, "resume_on_merge",
                        lambda iid, sha, **kw: seen.append((iid, sha, kw.get("pan"))) or batch.MergeResume(0, "", ""))
    uid, eid, _tok = _member(team)
    iid = tracker.create(team, "트랙", size="L", body=LEDGER)
    auth.bind(auth.Principal(uid, "member", "cookie"))
    code, text = merge_queue.handle_request_api(iid, "feat-x", "esq-test 초록", "r1", pan="2")
    assert code == 200, text
    rid = team.execute("SELECT MAX(id) FROM merge_request").fetchone()[0]
    assert tracker.merge_req(team, rid)["pan"] == 2
    row = _lease(team, eid)
    state, result = _run_on_executor(row, world["conf"], monkeypatch)
    assert state == "done", result
    work.report(team, eid, row["id"], state, result)
    assert tracker.merge_req(team, rid)["state"] == "merged"
    pans = {p.k: p for p in pan_ledger.parse_ledger(tracker.get(team, iid)["body"])}
    assert pans[2].state == "끝남" and pans[2].sha == result["sha"], pans[2]
    assert seen == [(iid, result["sha"], 2)]


def test_team_pan_not_in_ledger_refused(team):
    """장부에 없는 판은 개인 모드처럼 409 이고 행을 만들지 않는다."""
    from test_pan_ledger import LEDGER
    uid, _eid, _tok = _member(team)
    iid = tracker.create(team, "트랙", size="L", body=LEDGER)
    auth.bind(auth.Principal(uid, "member", "cookie"))
    code, text = merge_queue.handle_request_api(iid, "feat-x", "초록", "r1", pan="9")
    assert code == 409 and "판 9" in text, text
    assert tracker.merge_reqs_for(team, iid) == []
