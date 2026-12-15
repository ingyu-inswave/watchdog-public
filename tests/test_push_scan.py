"""팀 콘솔 P2(이슈 #1155) Task 6 — push 감지를 저장소별로(`wait:push` 와 `[[on.push]]`).

감지 상태는 표 `repo_push`(저장소 키별 마지막 `origin/<base>` 끝)가 든다. 옛 `push-state.json` 은 기본 저장소의
기준선으로 한 번 옮겨 적을 뿐 더 쓰지 않는다. `wait:push` 이슈는 제 저장소(`repos.repo_key_for`)의 push 에만
깨고, 선언의 push 뒤 작업은 `hook_due`(지연 묶기)를 거쳐 `run_due` 가 띄운다. 저장소 등록 도우미는
`test_repo_jobs` 의 것을 빌린다(bare 원격 + 클론, 라이브 DB·체크아웃에 닿지 않는다)."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import batch  # noqa: E402
import config  # noqa: E402
import issues  # noqa: E402
import merge_worker  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402
from helpers import capture_notes  # noqa: E402
from test_repo_jobs import MINIMAL, _job, _manifest, _push_change, _register  # noqa: E402 — 헬퍼 재사용

A, B, C, D = ("a" * 40, "b" * 40, "c" * 40, "d" * 40)

PUSH_CI = """\
    [[on.push]]
    key = "ci"
    action = "command"
    run = ["true"]
    after = 900
    """


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    """옛 감지 파일 자리를 임시로 돌린다(라이브 `~/.watchdog/push-state.json` 에 닿지 않는다)."""
    path = tmp_path / "push-state.json"
    monkeypatch.setattr(batch, "PUSH_STATE_PATH", str(path))
    return path


@pytest.fixture
def launched(monkeypatch):
    out = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: out.append(iid) or "launched · ab12cd34 (push 재개)")
    capture_notes(monkeypatch)
    return out


def _no_site_default(monkeypatch):
    real = config._site
    monkeypatch.setattr(config, "_site",
                        lambda d, default: default if d == "merge.default_repo" else real(d, default))


# ------------------------------------------------------------------ wait:push — 저장소별 기준선

def test_push_state_seeded_from_legacy_file(conn, legacy, launched):
    legacy.write_text(json.dumps({"origin/develop": "aaa"}), encoding="utf-8")
    iid = tracker.create(conn, "대기", tags="wait:push,repo:edge", size="M")
    n, _ = batch.resume_on_push(tip="bbb")                 # 표는 비었다 — 파일 값이 기준선이다
    assert n == 1 and launched == [iid]
    assert tracker.repo_push_get(conn, config.MERGE_REPO_DEFAULT) == "bbb"
    assert json.loads(legacy.read_text(encoding="utf-8")) == {"origin/develop": "aaa"}   # 파일은 더 안 쓴다
    # 기본 저장소가 아니면 옛 파일을 보지 않는다 — 기준선만 잡는다.
    tracker.update(conn, iid, tags="wait:push,repo:edge")
    launched.clear()
    assert batch.resume_on_push(tip="bbb", repo="claude") == (0, "")
    assert tracker.repo_push_get(conn, "claude") == "bbb" and launched == []
    # 파일도 표 행도 없으면 기준선만 잡는다(소급 발사 없음).
    conn.execute("DELETE FROM repo_push")
    conn.commit()
    legacy.unlink()
    assert batch.resume_on_push(tip="ccc") == (0, "")
    assert launched == [] and tracker.get(conn, iid)["tags"] == "wait:push,repo:edge"
    assert tracker.repo_push_get(conn, config.MERGE_REPO_DEFAULT) == "ccc"


def test_legacy_value_equal_to_tip_is_moved_into_table(conn, legacy, launched):
    """파일 값과 지금 끝이 같아도 표 행을 적는다 — 옮겨 적지 않으면 다음 tick 도 파일을 읽는다."""
    legacy.write_text(json.dumps({"origin/develop": A}), encoding="utf-8")
    assert batch.resume_on_push(tip=A) == (0, "")
    assert tracker.repo_push_get(conn, config.MERGE_REPO_DEFAULT) == A
    legacy.write_text(json.dumps({"origin/develop": "zzz"}), encoding="utf-8")   # 이제 파일은 안 본다
    tracker.create(conn, "대기", tags="wait:push", size="M")
    assert batch.resume_on_push(tip=A) == (0, "") and launched == []


def test_waiter_woken_only_by_its_repo(conn, legacy, launched, monkeypatch):
    _no_site_default(monkeypatch)
    repos.add(conn, "claude", github="o/claude", base="main")
    tracker.project_create(conn, "home", "홈")
    repos.set_default(conn, "home", "claude")
    a = tracker.create(conn, "홈 대기", tags="wait:push", size="M")
    assert tracker.set_issue_projects(conn, a, [tracker.project_get(conn, "home")["id"]]) is True
    b = tracker.create(conn, "프로젝트 없는 대기", tags="wait:push,repo:edge", size="M")
    for repo in ("claude", "edge"):
        batch.resume_on_push(tip=A, repo=repo)               # 기준선
    n, _ = batch.resume_on_push(tip=B, repo="claude")
    assert n == 1 and launched == [a]
    assert tracker.get(conn, b)["tags"] == "wait:push,repo:edge"
    n, _ = batch.resume_on_push(tip=B, repo="edge")
    assert n == 1 and launched == [a, b]


def test_repo_tagged_waiter_woken_only_by_that_repo(conn, legacy, launched, monkeypatch):
    """`repo:claude` 태그 이슈는 claude push 에서만 깬다(이슈 #1709) — 발사 자리와 같은 판정(`repo_key_for`)이다."""
    _no_site_default(monkeypatch)
    a = tracker.create(conn, "홈 대기", tags="wait:push,repo:claude", size="M")
    for repo in ("claude", "edge"):
        batch.resume_on_push(tip=A, repo=repo)               # 기준선
    n, _ = batch.resume_on_push(tip=B, repo="edge")
    assert n == 0 and launched == [] and "wait:push" in tracker.get(conn, a)["tags"]
    n, _ = batch.resume_on_push(tip=B, repo="claude")
    assert n == 1 and launched == [a]


def test_held_waiter_logged_only_by_its_repo(conn, legacy, launched, monkeypatch):
    """보류 이슈의 「깨우지 않음」 로그도 제 저장소의 push 에만 남는다."""
    _no_site_default(monkeypatch)
    iid = tracker.create(conn, "보류 대기", tags="wait:push,repo:edge", size="M")
    tracker.update(conn, iid, state="hold")
    for repo in ("claude", "edge"):
        batch.resume_on_push(tip=A, repo=repo)
    batch.resume_on_push(tip=B, repo="claude")
    assert not any("[push 재개 보류]" in e["text"] for e in tracker.logs(conn, iid))
    batch.resume_on_push(tip=B, repo="edge")
    assert any("[push 재개 보류]" in e["text"] for e in tracker.logs(conn, iid))


def _site_default(monkeypatch, value):
    real = config._site
    monkeypatch.setattr(config, "_site",
                        lambda d, default: value if d == "merge.default_repo" else real(d, default))


def test_repo_key_for_without_tag_or_project_is_undecided(conn, monkeypatch):
    """꼬리표도 프로젝트 기본도 없으면 「안 정함」(빈 키)이다 — 사이트 기본(`merge.default_repo`·`MERGE_REPO_DEFAULT`)으로
    떨어지지 않는다(이슈 #20179 판 2)."""
    _no_site_default(monkeypatch)
    assert config.MERGE_REPO_DEFAULT == "edge"
    iid = tracker.create(conn, "프로젝트 없음", size="S")
    assert repos.repo_key_for(conn, iid) == "" and repos.repo_key_for(conn) == ""
    assert repos.unpicked_key(conn, iid) == ("", "undecided") and repos.unpicked_key(conn) == ("", "undecided")
    _site_default(monkeypatch, "sitekey")                     # site 값이 있어도 「안 정함」이다
    assert repos.repo_key_for(conn, iid) == "" and repos.repo_key_for(conn) == ""
    # 프로젝트 기본 저장소는 그대로 먼저다(연결 순서).
    repos.add(conn, "repo-a", github="o/a", base="develop")
    tracker.project_create(conn, "proj-a", "A")
    repos.set_default(conn, "proj-a", "repo-a")
    assert tracker.set_issue_projects(conn, iid, [tracker.project_get(conn, "proj-a")["id"]]) is True
    assert repos.repo_key_for(conn, iid) == "repo-a"


def test_undecided_waiter_wakes_on_no_push_until_tagged(conn, legacy, launched, monkeypatch):
    """「안 정함」 `wait:push` 이슈는 어느 저장소 push 에도 안 깬다(사이트 기본이 있어도) — `repo:<키>` 를 단 뒤엔 그 저장소
    push 에만 깬다(이슈 #20179 판 2, 설계 5.2)."""
    _site_default(monkeypatch, "edge")
    iid = tracker.create(conn, "안 정함 대기", tags="wait:push", size="M")
    for repo in ("claude", "edge"):
        batch.resume_on_push(tip=A, repo=repo)               # 기준선
    for repo in ("claude", "edge"):
        assert batch.resume_on_push(tip=B, repo=repo)[0] == 0
    assert launched == [] and tracker.get(conn, iid)["tags"] == "wait:push"
    tracker.update(conn, iid, tags="wait:push,repo:claude")
    assert batch.resume_on_push(tip=C, repo="edge")[0] == 0 and launched == []
    assert batch.resume_on_push(tip=C, repo="claude")[0] == 1 and launched == [iid]


def test_empty_repo_never_matches_an_undecided_waiter(conn, legacy, launched, monkeypatch):
    """등록 0 이라 기본 저장소 키가 비어도(`repo == ""`) 「안 정함」(빈 키) `wait:push` 이슈를 깨우지 않는다 — 두 빈 키가 같다고 읽지 않게
    `resume_on_push` 가 못 박는다(이슈 #20179 판 2)."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "")
    monkeypatch.setattr(batch, "_repo_tip", lambda key: B)       # 저장소 행이 없어도 tip 이 있다고 치고 조기 반환을 가린다
    tracker.repo_push_set(conn, "", A)
    iid = tracker.create(conn, "안 정함 대기", tags="wait:push", size="M")
    assert batch.resume_on_push(repo="") == (0, "") and launched == []
    assert tracker.get(conn, iid)["tags"] == "wait:push"


# ------------------------------------------------------------------ scan_pushes

def test_scan_isolates_repo_errors(conn, legacy, monkeypatch):
    tips = {"claude": A}

    def tip_of(key):
        if key == "edge":
            raise RuntimeError("git 이 죽었다")
        return tips.get(key, "")
    monkeypatch.setattr(batch, "_repo_tip", tip_of)
    seen = []
    real_resume = batch.resume_on_push
    monkeypatch.setattr(batch, "resume_on_push",
                        lambda now=None, tip=None, repo=None: seen.append((repo, tip))
                        or real_resume(now, tip, repo))
    assert list(config.MERGE_REPOS)[0] == "edge"              # 앞 저장소가 터진다
    lines = batch.scan_pushes("2026-10-17T10:00:00")
    assert any(line.startswith("edge: push 감지 실패") and "RuntimeError" in line for line in lines)
    assert seen == [("claude", A)]
    assert tracker.repo_push_get(conn, "claude") == A
    tips["claude"] = B
    batch.scan_pushes("2026-10-17T10:10:00")
    assert seen == [("claude", A), ("claude", B)] and tracker.repo_push_get(conn, "claude") == B
    # 같은 끝이면 재개 경로를 타지 않는다.
    batch.scan_pushes("2026-10-17T10:20:00")
    assert len(seen) == 2


def test_hook_marking_error_does_not_block_resume(conn, legacy, monkeypatch):
    """push 뒤 작업 대기 세우기가 터져도 그 저장소의 `wait:push` 재개는 돈다 — 실패는 보고 줄로 남는다."""
    tips = {"claude": A}
    monkeypatch.setattr(batch, "_repo_tip", lambda key: tips.get(key, ""))
    seen = []
    real_resume = batch.resume_on_push
    monkeypatch.setattr(batch, "resume_on_push",
                        lambda now=None, tip=None, repo=None: seen.append((repo, tip))
                        or real_resume(now, tip, repo))
    batch.scan_pushes("2026-10-17T10:00:00")                  # 기준선
    assert seen == [("claude", A)]

    def boom(conn, repo, tip, now):
        raise RuntimeError("선언이 깨졌다")
    monkeypatch.setattr(batch, "_mark_push_hooks", boom)
    tips["claude"] = B
    lines = batch.scan_pushes("2026-10-17T10:10:00")
    assert any(line.startswith("claude: push 뒤 작업 대기 실패") and "RuntimeError" in line
               for line in lines), lines
    assert not any("push 감지 실패" in line for line in lines)
    assert seen == [("claude", A), ("claude", B)], "대기 세우기가 터져도 재개는 돈다"
    assert tracker.repo_push_get(conn, "claude") == B


def test_tick_calls_scan_pushes_not_resume_on_push():
    src = open(batch.__file__, encoding="utf-8").read()
    main = src[src.rindex('if __name__ == "__main__":'):]
    assert "scan_pushes(" in main and "resume_on_push(" not in main


# ------------------------------------------------------------------ on.push 훅

def _push_repo(conn, tmp_path, monkeypatch, text, *, key="rk"):
    """push 작업이 든 저장소를 등록·동기화하고 행을 켠다. 끝 값은 `tips[key]` 로 조종한다."""
    clone = _register(conn, tmp_path, text, key=key)
    batch.sync_repo_jobs(conn, "2026-10-17T09:00:00")
    for row in tracker.batch_jobs_of_repo(conn, key):
        tracker.batch_set_enabled(conn, row["id"], True)
    tips = {}
    monkeypatch.setattr(batch, "_repo_tip", lambda k: tips.get(k, ""))
    spawned = []
    monkeypatch.setattr(batch, "_spawn_repo_job",
                        lambda j, slot, sched_id, tip="", **kw: spawned.append(
                            (j["key"], slot, sched_id, tip)) or True)
    return clone, tips, spawned


def test_push_hook_debounced_last_tip(conn, tmp_path, legacy, monkeypatch):
    _clone, tips, spawned = _push_repo(conn, tmp_path, monkeypatch, _manifest(PUSH_CI))
    job = _job(conn, "repo.rk.ci")
    assert job["trigger"] == "push"
    tips["rk"] = A
    batch.scan_pushes("2026-10-17T10:00:00")                  # 기준선 — 훅을 세우지 않는다
    assert _job(conn, "repo.rk.ci")["hook_due"] is None
    tips["rk"] = B
    assert "rk: push 뒤 작업 1건 대기(bbbbbbb)" in batch.scan_pushes("2026-10-17T10:01:00")
    j = _job(conn, "repo.rk.ci")
    assert (j["hook_due"], j["hook_tip"]) == ("2026-10-17T10:16:00", B)
    tips["rk"] = C
    batch.scan_pushes("2026-10-17T10:06:00")                  # 5분 뒤 또 push — 마지막 끝으로 다시 미룬다
    j = _job(conn, "repo.rk.ci")
    assert (j["hook_due"], j["hook_tip"]) == ("2026-10-17T10:21:00", C)
    batch.run_due("2026-10-17T10:16:00")                      # 첫 push 의 기한 — 아직 안 돈다
    assert spawned == []
    assert batch.run_due("2026-10-17T10:21:00") == (1, 0)
    assert spawned == [("repo.rk.ci", "", None, C)]           # 한 번, 마지막 끝으로
    j = _job(conn, "repo.rk.ci")
    assert j["hook_due"] is None and j["hook_tip"] == C
    run, = tracker.batch_runs(conn, job_id=job["id"])
    assert run["ok"] == 1 and run["schedule_id"] is None and "분리 실행" in run["detail"]
    batch.run_due("2026-10-17T10:31:00")
    assert len(spawned) == 1


def test_push_hook_claim_is_conditional(conn):
    jid = tracker.batch_job_create(conn, "repo.rk.ci", "", "ci", enabled=True, repo_key="rk", trigger="push")
    due = "2026-10-17T10:15:00"
    assert tracker.batch_job_set_hook(conn, jid, due, B, prev_due=None)
    assert tracker.batch_job_set_hook(conn, jid, None, B, prev_due=due) is True
    assert tracker.batch_job_set_hook(conn, jid, None, B, prev_due=due) is False


def test_push_hook_claim_loser_backs_off(conn, tmp_path, legacy, monkeypatch):
    """`run_due` 가 읽은 뒤 다른 발사기가 같은 대기를 먼저 선점하면 진 쪽은 띄우지 않는다."""
    _clone, tips, spawned = _push_repo(conn, tmp_path, monkeypatch, _manifest(PUSH_CI))
    job = _job(conn, "repo.rk.ci")
    due = "2026-10-17T10:15:00"
    assert tracker.batch_job_set_hook(conn, job["id"], due, B, prev_due=None)
    real = tracker.batch_job_set_hook

    def racing(c, jid, d, tip, *, prev_due):
        if d is None and prev_due == due:                     # 선점 직전에 다른 tick 이 가져갔다
            real(c, jid, None, tip, prev_due=due)
        return real(c, jid, d, tip, prev_due=prev_due)
    monkeypatch.setattr(tracker, "batch_job_set_hook", racing)
    assert batch.run_due("2026-10-17T10:20:00") == (0, 0)
    assert spawned == [] and tracker.batch_runs(conn, job_id=job["id"]) == []


def test_push_hook_after_sources(conn, tmp_path, legacy, monkeypatch):
    """`after` 는 선언 값 → plugin 동작이면 카탈로그 항목의 값 → 0."""
    monkeypatch.setitem(batch.CATALOG, "zz-check",
                        {"name": "zz 검사", "action": "command", "run": "zz", "plugin": "zz",
                         "trigger": "push", "after": 300})
    _push_repo(conn, tmp_path, monkeypatch, _manifest("""\
        [[on.push]]
        key = "plug"
        action = "plugin"
        run = "zz.zz-check"

        [[on.push]]
        key = "plug-own"
        action = "plugin"
        run = "zz.zz-check"
        after = 60

        [[on.push]]
        key = "bare"
        action = "command"
        run = ["true"]
        """))
    assert batch._mark_push_hooks(conn, "rk", B, "2026-10-17T10:00:00") == 3
    due = {k: _job(conn, f"repo.rk.{k}")["hook_due"] for k in ("plug", "plug-own", "bare")}
    assert due == {"plug": "2026-10-17T10:05:00", "plug-own": "2026-10-17T10:01:00",
                   "bare": "2026-10-17T10:00:00"}
    # 꺼진 행에는 대기를 세우지 않는다.
    tracker.batch_set_enabled(conn, _job(conn, "repo.rk.bare")["id"], False)
    tracker.batch_job_set_hook(conn, _job(conn, "repo.rk.bare")["id"], None, "", prev_due="2026-10-17T10:00:00")
    assert batch._mark_push_hooks(conn, "rk", C, "2026-10-17T11:00:00") == 2
    assert _job(conn, "repo.rk.bare")["hook_due"] is None


def test_push_hook_session_first_line(conn, tmp_path, legacy, monkeypatch):
    _push_repo(conn, tmp_path, monkeypatch, _manifest("""\
        [[on.push]]
        key = "look"
        action = "session"
        prompt = "push 를 살펴라"
        """))
    seen = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, **kw: seen.append(payload) or ("l", 0, "backgrounded · abcdef12"))
    batch._mark_push_hooks(conn, "rk", C, "2026-10-17T10:00:00")
    assert batch.run_due("2026-10-17T10:00:00") == (1, 0)
    payload, = seen
    assert payload.splitlines()[0] == "origin/develop 가 ccccccc 로 움직였다 — push 뒤 작업이다."
    assert payload.endswith("push 를 살펴라")
    run, = tracker.batch_runs(conn, job_id=_job(conn, "repo.rk.look")["id"])
    assert run["detail"] == "세션 abcdef12 발사"                # 정리 화이트리스트가 읽는 꼴 그대로


def test_blocked_repo_push_hook_not_fired(conn, tmp_path, legacy, monkeypatch):
    """막힌 저장소(꺼진 등록·깨진 선언)의 push 훅은 기한이 지나도 쏘지 않고 알리지도 않는다. 대기는 남는다."""
    monkeypatch.delitem(batch.CATALOG, "usage-scan")     # 매시 :50 칸이 아래 10:50 tick 의 셈에 섞인다(이슈 #20436)
    clone, tips, spawned = _push_repo(conn, tmp_path, monkeypatch, _manifest(PUSH_CI))
    job = _job(conn, "repo.rk.ci")
    assert batch._mark_push_hooks(conn, "rk", B, "2026-10-17T10:00:00") == 1
    emits = []
    monkeypatch.setattr(batch.notify, "emit", lambda *a, **kw: emits.append(a))
    _push_change(clone, MINIMAL + '\n[submit]\ngate = ["x"]\n')
    for tick in ("2026-10-17T10:20:00", "2026-10-17T10:30:00"):
        assert batch.run_due(tick) == (0, 0)
    assert spawned == [] and emits == [] and tracker.batch_runs(conn, job_id=job["id"]) == []
    assert _job(conn, "repo.rk.ci")["hook_due"] == "2026-10-17T10:15:00"
    # 깨진 선언의 push 에는 대기를 새로 세우지 않는다(선언을 못 쓴다).
    assert batch._mark_push_hooks(conn, "rk", C, "2026-10-17T10:40:00") == 0
    # 선언을 고치면 남은 대기가 돈다(양 상태).
    _push_change(clone, _manifest(PUSH_CI))
    assert batch.run_due("2026-10-17T10:50:00") == (1, 0)
    assert spawned == [("repo.rk.ci", "", None, B)]
    # 꺼진 등록도 같다.
    batch._mark_push_hooks(conn, "rk", D, "2026-10-17T11:00:00")
    repos.set_enabled(conn, "rk", False)
    batch.run_due("2026-10-17T11:30:00")
    assert len(spawned) == 1 and emits == []


def test_push_hook_lock_miss_restores_and_refires(conn, tmp_path, legacy, monkeypatch):
    """`lock = true` push 작업의 자식이 머지 락을 못 잡으면 대기를 지금 시각·같은 끝으로 되살리고, 다음 tick 이
    다시 띄운다. 그사이 새 push 가 대기를 세웠으면 그쪽이 이긴다(양 상태)."""
    clone, tips, spawned = _push_repo(conn, tmp_path, monkeypatch, _manifest("""\
        [[on.push]]
        key = "heavy"
        action = "command"
        run = ["sh", "-c", "echo $0 >> ran.txt", "x"]
        lock = true
        """))
    job = _job(conn, "repo.rk.heavy")
    batch._mark_push_hooks(conn, "rk", B, "2026-10-17T10:00:00")
    assert batch.run_due("2026-10-17T10:00:00") == (1, 0)
    (_key, slot, sched_id, tip), = spawned
    assert (slot, sched_id, tip) == ("", None, B)
    held = merge_worker.acquire_lock("rk")
    assert held is not None
    try:
        ok, detail = batch.run_repo_job(job["id"], slot, sched_id, tip)
    finally:
        held.close()
    assert ok is None and "락" in detail and not (clone / "ran.txt").exists()
    j = _job(conn, "repo.rk.heavy")
    assert j["hook_due"] is not None and j["hook_tip"] == B       # 되살렸다
    assert batch.run_due("2099-01-01T00:00:00") == (1, 0)          # 다음 tick 이 다시 띄운다
    assert spawned[-1] == ("repo.rk.heavy", "", None, B)
    ok, _detail = batch.run_repo_job(job["id"], "", None, B)      # 락이 풀렸다 — 돈다
    assert ok is True and (clone / "ran.txt").exists()
    # 그사이 새 push 가 대기를 세웠으면 락 미스 되살리기는 진다.
    batch._mark_push_hooks(conn, "rk", C, "2099-01-01T00:10:00")
    held = merge_worker.acquire_lock("rk")
    try:
        assert batch.run_repo_job(job["id"], "", None, B)[0] is None
    finally:
        held.close()
    j = _job(conn, "repo.rk.heavy")
    assert (j["hook_due"], j["hook_tip"]) == ("2099-01-01T00:10:00", C)


def test_no_launch_waiter_is_held_not_launched(conn, legacy, launched, monkeypatch):
    """세션이 띄우지 말라고 넘긴 `wait:push` 판(이슈 #1481)은 push 가 와도 안 뜨고 보류 로그만 남는다."""
    _no_site_default(monkeypatch)
    iid = tracker.create(conn, "띄우지 말 대기", tags=f"wait:push,repo:edge,{tracker.NO_LAUNCH_TAG}", size="M")
    batch.resume_on_push(tip=A, repo="edge")
    n, _ = batch.resume_on_push(tip=B, repo="edge")
    assert n == 0 and launched == []
    assert any("[push 재개 보류]" in e["text"] and "사람이 띄울 판이다" in e["text"]
               for e in tracker.logs(conn, iid))
    assert tracker.NO_LAUNCH_TAG in tracker.get(conn, iid)["tags"]
