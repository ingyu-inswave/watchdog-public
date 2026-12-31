"""머지 큐 — 경합(contention)은 충돌이 아니다(이슈 #540/#551).

2026-09-08 큐 415: 게이트 워크트리의 선병합이 `index.lock` 에 걸려 한 번에
죽었고, 그 실패가 `충돌:` 접두로 보고돼 사람에게 없는 충돌을 풀라고 했다.
그물의 축: ① 선병합도 최종 머지처럼 lock 을 재시도하는가 ② 재시도를 다 써도
안 풀리면 `경합:` 으로 갈라 보고하는가 ③ process/drain 이 그 verdict 를
conflict 처럼 흘리되 수리 세션은 안 띄우고 알림만 내는가 ④ 안내문이 재등록만
청하고 「충돌을 해결」을 시키지 않는가.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import helpers  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import (  # noqa: E402,F401 — fixture·헬퍼 재사용
    GREEN_OUT, _LOCK_ERR, _sh, conn, repo, spec_of,
)


@pytest.fixture(autouse=True)
def _seat(monkeypatch):
    """요청은 이 머신에서 차례를 받았다 — 줄에 서는 몫은 `test_merge_worker_line.py` 가 잰다."""
    helpers.take_seat(monkeypatch)


def _temp_of(repo):
    return os.path.join(str(repo), ".worktrees", "_gate-feature")


def _fake_gate_green(monkeypatch):
    """게이트 명령만 초록으로 가짜 — git 은 전부 실물."""
    gate_calls = []

    def fake_gate(argv, cwd, env, timeout):
        gate_calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=GREEN_OUT, stderr="")

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_gate)
    return gate_calls


def _flaky_premerge(monkeypatch, fail_times):
    """게이트 워크트리의 `merge --no-ff` 만 처음 fail_times 번 index.lock
    으로 죽이고 나머지 git 은 실물로 통과시킨다. 부른 횟수를 돌려준다."""
    real_git = merge_worker._git
    merges = []

    def flaky(repo_path, *args):
        if args[:2] == ("merge", "--no-ff") and "_gate-" in repo_path:
            merges.append(args)
            if len(merges) <= fail_times:
                return 128, "", _LOCK_ERR
        return real_git(repo_path, *args)

    monkeypatch.setattr(merge_worker, "_git", flaky)
    monkeypatch.setattr(merge_worker, "INDEX_LOCK_WAIT_SEC", 0)
    return merges


# ── (a) 선병합도 lock 을 재시도한다 ────────────────────────────────────────

def test_run_gate_premerge_retries_past_transient_index_lock(repo, monkeypatch):
    """index.lock 두 번 뒤 성공 — 재시도가 실제로 일어나고 게이트로 넘어간다.
    옛 코드는 단발 subprocess.run 이라 첫 실패에서 요청을 떨어뜨렸다."""
    gate_calls = _fake_gate_green(monkeypatch)
    merges = _flaky_premerge(monkeypatch, fail_times=2)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is True, summary
    assert len(merges) == 3, "실패 2회 뒤 세 번째가 성공해야 한다"
    assert gate_calls, "선병합이 풀렸으면 게이트가 돌아야 한다"
    assert not os.path.exists(_temp_of(repo))


# ── (b) 재시도를 다 써도 안 풀리면 경합이지 충돌이 아니다 ──────────────────

def test_run_gate_persistent_index_lock_is_contention_not_conflict(
        repo, monkeypatch):
    gate_calls = _fake_gate_green(monkeypatch)
    merges = _flaky_premerge(monkeypatch, fail_times=99)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False
    assert summary.startswith("경합:"), summary
    assert "충돌" not in summary, "경합을 충돌로 적으면 사람이 없는 결함을 찾는다"
    assert "index.lock" in summary, "원문은 남긴다 — 무엇에 걸렸는지"
    assert len(merges) == 1 + merge_worker.INDEX_LOCK_RETRIES
    assert gate_calls == [], "선병합이 안 됐으면 게이트는 돌면 안 된다"
    assert not os.path.exists(_temp_of(repo)), "경합 경로도 임시 워크트리는 지운다"
    assert "_gate-feature" not in _sh(repo, "worktree", "list")


def test_run_gate_real_conflict_still_reports_conflict(repo, monkeypatch):
    """양 상태 — 진짜 충돌은 여전히 `충돌:` 이고 재시도도 없다."""
    _sh(repo, "checkout", "feature")
    (repo / "a.txt").write_text("feature 변경\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "feature edits a")
    _sh(repo, "checkout", "develop")
    (repo / "a.txt").write_text("develop 변경\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "develop edits a")
    merges = _flaky_premerge(monkeypatch, fail_times=0)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False
    assert summary.startswith("충돌:")
    assert len(merges) == 1, "충돌은 재시도하지 않는다"


def test_run_gate_premerge_timeout_keeps_conflict_class(repo, monkeypatch):
    """`_git` 은 TimeoutExpired 를 rc 124 로 눌러 담는다 — 그 값은 여전히
    `충돌: 선병합 타임아웃(60초)` 이어야 한다(drain 이 이 브랜치만 건너뛴다)."""
    real_git = merge_worker._git

    def timing_out(repo_path, *args):
        if args[:2] == ("merge", "--no-ff"):
            return 124, "", "git merge 가 60초 안에 안 끝났다(timeout)"
        return real_git(repo_path, *args)

    monkeypatch.setattr(merge_worker, "_git", timing_out)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False
    assert summary.startswith("충돌:")
    assert str(merge_worker.GIT_TIMEOUT_SEC) in summary
    assert "경합" not in summary


@pytest.mark.parametrize("err", [
    "error: Unable to create '/x/.git/index.lock': File exists.",
    "fatal: Another git process seems to be running in this repository",
    "error: Your local changes to the following files would be overwritten by merge:\n\ta.txt",
    "error: Your local changes would be overwritten by merge",
    "error: The following untracked working tree files would be overwritten by merge:\n\tb.txt",
])
def test_contention_classifier_matches_git_phrases(err):
    assert merge_worker._is_contention_error("", err) is True


@pytest.mark.parametrize("out,err", [
    ("CONFLICT (content): Merge conflict in a.txt", ""),
    ("", "fatal: refusing to merge unrelated histories"),
    ("", ""),
])
def test_contention_classifier_rejects_conflicts(out, err):
    assert merge_worker._is_contention_error(out, err) is False


# ── (c) process/drain — verdict contention, 수리 세션 없음, 알림 있음 ──────

def _advance_base(repo):
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")


def test_process_contention_verdict_notifies_without_repair(conn, repo,
                                                            monkeypatch):
    _advance_base(repo)
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: "/tmp/wt-x")
    monkeypatch.setattr(
        merge_worker, "run_gate",
        lambda spec, b, base, _rid=None, _msg=None: (
            False, "경합: 선병합 실패 — abort 했다: " + _LOCK_ERR))
    launched, notes = [], []
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda *a, **kw: launched.append(a))
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, **_kw: notes.append((title, msg)))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok
    assert verdict == "contention"
    assert launched == [], "경합엔 수리할 것이 없다 — 세션을 띄우면 안 된다"
    assert len(notes) == 1
    title, msg = notes[0]
    assert "경합" in title
    assert "재등록" in msg and "merge-request" in msg
    assert "충돌 아님" in msg
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "failed"
    assert row["detail"].startswith("경합:")
    texts = [l["text"] for l in tracker.logs(conn, iid)]
    assert any("머지 실패" in t and "재등록" in t for t in texts)
    assert not any("머지 수리 발사" in t for t in texts)
    assert not tracker.setting_get(conn, merge_worker.halt_key(row), ""), \
        "경합은 큐를 세우지 않는다"


def test_final_merge_contention_is_classified_too(conn, repo, monkeypatch):
    """최종 머지(메인 체크아웃)에서 재시도를 다 쓴 lock 도 같은 갈래다."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: "/tmp/wt-x")
    real_git = merge_worker._git

    def always_locked(repo_path, *args, **kw):
        if args[:2] == ("merge", "--ff-only"):
            return 128, "", _LOCK_ERR
        return real_git(repo_path, *args, **kw)

    monkeypatch.setattr(merge_worker, "_git", always_locked)
    monkeypatch.setattr(merge_worker, "INDEX_LOCK_WAIT_SEC", 0)
    launched, notes = [], []
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda *a, **kw: launched.append(a))
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, **_kw: notes.append((title, msg)))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok
    assert verdict == "contention"
    assert summary.startswith("경합:")
    assert launched == []
    assert notes and "재등록" in notes[0][1]
    assert tracker.merge_req(conn, rid)["state"] == "failed"
    assert _sh(repo, "rev-parse", "--abbrev-ref", "HEAD") == "develop"


def test_final_merge_real_conflict_still_launches_repair(conn, repo,
                                                         monkeypatch):
    """양 상태 — 최종 머지의 진짜 충돌은 여전히 conflict + 수리 세션."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    real_git = merge_worker._git

    def conflicting(repo_path, *args, **kw):
        if args[:1] == ("merge-tree",):
            return 1, "tree\na.txt\n\nCONFLICT (content): Merge conflict in a.txt", ""
        return real_git(repo_path, *args, **kw)

    monkeypatch.setattr(merge_worker, "_git", conflicting)
    launched = []
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda *a, **kw: launched.append(a[1]))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "conflict"
    assert launched == ["conflict"]


def test_drain_continues_past_contention(conn, monkeypatch, tmp_path):
    """test_drain_continues_past_conflict 와 같은 모양 — 경합도 그 항목만
    떨어뜨리고 큐는 계속 돈다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    iid = tracker.create(conn, "이슈", size="M")
    r1 = tracker.merge_req_create(conn, iid, "b1", "초록")
    r2 = tracker.merge_req_create(conn, iid, "b2", "초록")
    for r in (r1, r2):
        tracker.merge_req_mark(conn, r, "approved", "")
    seen = []

    def fake_process(rid, **_kw):
        seen.append(rid)
        if rid == r1:
            tracker.merge_req_mark(tracker.connect(), rid, "failed", "경합: lock")
            return False, "경합: lock", "contention"
        tracker.merge_req_mark(tracker.connect(), rid, "merged", "abc")
        return True, "머지", "ok"

    monkeypatch.setattr(merge_worker, "process", fake_process)
    result = merge_worker.drain(repo="edge")
    assert seen == [r1, r2], "경합은 그 항목만 떨어뜨리고 다음으로 간다"
    assert result["stopped"] is False
    assert result["failed"] == 1 and result["merged"] == 1
    assert tracker.merge_req(conn, r2)["state"] == "merged"


# ── (d) 안내문 — 재등록만, 「충돌을 해결」은 없다 ──────────────────────────

def test_contention_guidance_asks_reregister_not_conflict_resolution(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    p = merge_worker.repair_prompt(row, "contention", "index.lock: File exists")
    assert "재등록" in p
    assert "충돌이 아니다" in p
    assert "충돌을 해결" not in p
    assert f"bin/merge-request {iid} feature --green" in p
    assert "정지" not in p, "경합은 큐를 안 세운다 — 세웠다고 말하면 안 된다"
    # 양 상태 — conflict/gate_red 문안은 그대로다.
    assert "충돌을 해결" in merge_worker.repair_prompt(row, "conflict", "x")
    assert "정지" in merge_worker.repair_prompt(row, "gate_red", "게이트 종료코드 1")


def test_repair_title_knows_contention(conn, monkeypatch):
    """누가 launch_repair 를 contention 으로 불러도 게이트 red 로 불리진 않는다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    row = tracker.merge_req(conn, rid)
    titles = []
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: None)
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, **_kw: titles.append(title))
    merge_worker.launch_repair(row, "contention", "x")
    assert titles == ["머지 경합"]
