"""머지 큐 — 게이트 뒤 최종 머지가 auto-sync 스테이지와 겹치면 failed 가
아니라 재시도·held 다(이슈 #1088).

2026-10-14 큐 844: 게이트(8분)가 초록인 직후 `git merge` 를 걸었는데, 그
순간 메인 체크아웃 인덱스에 auto-sync 의 `git add -A` 가 남아 있었다. git
ort 는 인덱스가 HEAD 와 다르면 겹치지 않아도 "Your local changes … would be
overwritten" 으로 거절한다(#349). 스테이지 검사는 게이트 **전** precheck 에만
있어 그대로 contention → failed 로 떨어졌고, 사람이 재시도 버튼을 눌렀다.

그물의 축: ① 게이트 도중 스테이지가 생겨 안 풀리면 failed 가 아니라 held
(approved)이고 수리 세션·큐 정지가 없다 ② 기다리는 사이 커밋되면 같은 처리
안에서 머지된다 ③ 머지 명령 자체가 스테이지 거절을 맞아도 재시도한다
④ 양 상태 — 스테이지 없는 진짜 작업 트리 겹침은 지금처럼 곧장 경합이다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402,F401 — fixture 재수출

import merge_worker  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import _sh, conn, repo  # noqa: E402,F401


def _advance_base(repo):
    """base 를 한 칸 밀어 게이트가 실제로 돌게 한다(base_is_merged 가 거짓)."""
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")


def _stage_like_autosync(repo):
    """auto-sync 의 `git add -A` 흉내 — 머지 대상과 안 겹치는 파일."""
    (repo / "daemon.log").write_text("로그 한 줄\n")
    _sh(repo, "add", "daemon.log")


def _stage_overlap(repo):
    """머지가 더할 파일을 다른 세션이 먼저 만들어 스테이지했다 — git 이 거절하는 겹침이다."""
    (repo / "b.txt").write_text("다른 세션의 글\n")
    _sh(repo, "add", "b.txt")


def _commit_like_autosync(repo):
    _sh(repo, "commit", "-m", "auto-sync")


def _row(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    return iid, rid


@pytest.fixture
def watched(monkeypatch):
    """수리 세션·알림을 붙잡고, 기다림은 즉시 끝낸다(sleep 은 기록만)."""
    seen = {"repair": [], "notes": [], "sleeps": 0}
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda *a, **kw: seen["repair"].append(a[1]))
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, **_kw: seen["notes"].append(title))
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: None)

    def no_sleep(_sec):
        seen["sleeps"] += 1
    monkeypatch.setattr(merge_worker, "_sleep", no_sleep, raising=False)
    monkeypatch.setattr(merge_worker, "INDEX_LOCK_WAIT_SEC", 0)
    return seen


def _gate_that_stages(repo, monkeypatch):
    """게이트가 도는 사이 auto-sync 가 스테이지를 남긴다 — 첫 게이트만."""
    calls = []

    def gate(spec, b, base, _rid=None, _msg=None):
        calls.append(b)
        if len(calls) == 1:
            _stage_like_autosync(repo)
        return True, "게이트 초록"

    monkeypatch.setattr(merge_worker, "run_gate", gate)
    return calls


def test_staged_after_gate_holds_instead_of_failing(conn, repo, monkeypatch,
                                                    watched):
    """(a) 스테이지가 안 풀리면 failed 가 아니라 held — 다음 tick 에 맡긴다."""
    _advance_base(repo)
    _gate_that_stages(repo, monkeypatch)
    iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok
    assert verdict == "held", summary
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "approved", "failed 로 내리면 사람이 재시도를 눌러야 한다"
    assert "스테이지" in row["detail"] and "daemon.log" in row["detail"]
    assert watched["repair"] == [], "경합·보류엔 수리 세션이 없다(#551)"
    assert not tracker.setting_get(conn, merge_worker.halt_key(row), "")
    assert watched["sleeps"] >= 1, "짧게 기다렸다가 다시 봐야 한다"
    texts = [l["text"] for l in tracker.logs(conn, iid)]
    assert not any("머지 실패" in t for t in texts)
    assert _sh(repo, "rev-parse", "--abbrev-ref", "HEAD") == "develop"
    assert not os.path.exists(os.path.join(str(repo), ".git", "MERGE_HEAD"))


def test_held_row_merges_on_next_tick_once_autosync_commits(conn, repo,
                                                            monkeypatch,
                                                            watched):
    """(b) held 뒤 auto-sync 가 커밋하면 다음 처리에서 사람 손 없이 머지된다."""
    _advance_base(repo)
    _gate_that_stages(repo, monkeypatch)
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "held"
    _commit_like_autosync(repo)
    ok, summary, verdict = merge_worker.process(rid)
    assert ok, summary
    assert verdict == "ok"
    assert tracker.merge_req(conn, rid)["state"] == "merged"
    assert watched["repair"] == []


def test_staged_cleared_during_wait_merges_in_same_pass(conn, repo,
                                                        monkeypatch, watched):
    """(b') 기다리는 사이 커밋되면 held 도 없이 같은 처리 안에서 머지된다."""
    _advance_base(repo)
    _gate_that_stages(repo, monkeypatch)

    def sleep_then_autosync_commits(_sec):
        watched["sleeps"] += 1
        if _sh(repo, "diff", "--cached", "--name-only"):
            _commit_like_autosync(repo)
    monkeypatch.setattr(merge_worker, "_sleep", sleep_then_autosync_commits)
    _iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert ok, summary
    assert tracker.merge_req(conn, rid)["state"] == "merged"
    parents = _sh(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()
    assert len(parents) == 3


def test_merge_command_hit_by_staging_retries(conn, repo, monkeypatch,
                                              watched):
    """(c) 직전 확인은 깨끗했는데 머지 명령 순간에 스테이지가 끼어든 경우 —
    실물 git 이 거절하고, 재시도 루프가 그것을 재시도 대상으로 본다."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    real_git = merge_worker._git
    merges = []

    def staging_at_merge(repo_path, *args, **kw):
        if args[:2] == ("merge", "--ff-only"):
            merges.append(args)
            if len(merges) == 1:
                _stage_overlap(repo)
        return real_git(repo_path, *args, **kw)

    def sleep_then_unstaged(_sec):
        watched["sleeps"] += 1
        if _sh(repo, "diff", "--cached", "--name-only"):
            _sh(repo, "rm", "-q", "-f", "b.txt")

    monkeypatch.setattr(merge_worker, "_git", staging_at_merge)
    monkeypatch.setattr(merge_worker, "_sleep", sleep_then_unstaged)
    _iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert ok, summary
    assert len(merges) == 2, "첫 시도는 스테이지에 거절, 둘째가 성사"
    assert tracker.merge_req(conn, rid)["state"] == "merged"


def test_merge_command_staging_that_never_clears_is_held(conn, repo,
                                                         monkeypatch, watched):
    """(c') 재시도를 다 써도 스테이지가 남으면 failed 가 아니라 held."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    real_git = merge_worker._git

    def staging_at_merge(repo_path, *args, **kw):
        if args[:2] == ("merge", "--ff-only"):
            if not _sh(repo, "diff", "--cached", "--name-only"):
                _stage_overlap(repo)
        return real_git(repo_path, *args, **kw)

    monkeypatch.setattr(merge_worker, "_git", staging_at_merge)
    _iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "held", summary
    assert tracker.merge_req(conn, rid)["state"] == "approved"
    assert watched["repair"] == []


def test_unrelated_staging_at_the_merge_stays_staged(conn, repo, monkeypatch, watched):
    """안 겹치는 스테이지가 올리는 순간에 끼면 거절 없이 머지되고, 스테이지한 글은 머지 커밋에 안 섞이고 그대로 남는다(이슈 #20748)."""
    monkeypatch.setattr(merge_worker, "run_gate", lambda *a, **k: (True, "게이트 초록"))
    real = merge_worker._make_merge

    def make(*a):
        _stage_like_autosync(repo)
        return real(*a)
    monkeypatch.setattr(merge_worker, "_make_merge", make)
    ok, summary, _verdict = merge_worker.process(_row(conn)[1])
    assert ok, summary
    assert _sh(repo, "diff", "--cached", "--name-only") == "daemon.log"
    assert "daemon.log" not in _sh(repo, "ls-tree", "--name-only", "HEAD")


def test_untracked_overlap_without_staging_is_still_contention(conn, repo,
                                                               monkeypatch,
                                                               watched):
    """양 상태 — 스테이지 없는 진짜 작업 트리 겹침(머지가 덮을 미추적 파일)은
    기다리지 않고 지금처럼 경합으로 내린다."""
    _advance_base(repo)

    def gate(spec, b, base, _rid=None, _msg=None):
        (repo / "b.txt").write_text("사람이 만든 미추적 파일\n")
        return True, "게이트 초록"

    monkeypatch.setattr(merge_worker, "run_gate", gate)
    _iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "contention", summary
    assert tracker.merge_req(conn, rid)["state"] == "failed"
    assert watched["sleeps"] == 0, "진짜 겹침은 기다려도 안 풀린다"


def test_git_messages_are_pinned_to_c_locale(repo, monkeypatch):
    """경합·스테이지 판정은 git 의 영문 문구를 본다 — 부모 환경이 한국어여도
    자식 git 은 C 로케일로 돈다(큐 845: 노트북 `LANG=ko_KR.UTF-8` 에서 미추적
    겹침 거절이 한국어로 나와 경합을 못 알아봤다)."""
    monkeypatch.setenv("LANG", "ko_KR.UTF-8")
    monkeypatch.setenv("LC_ALL", "ko_KR.UTF-8")
    monkeypatch.setenv("LANGUAGE", "ko")
    rc, out, _err = merge_worker._git(str(repo), "-c", "alias.e=!env", "e")
    assert rc == 0
    env = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
    assert env.get("LC_ALL") == "C"
    assert "LANGUAGE" not in env
