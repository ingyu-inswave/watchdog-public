"""머지 큐 게이트 생략 갈래의 생략 점검(이슈 #2285).

큐 2015(#2245 판 2)는 브랜치가 base 를 이미 담아 게이트가 통째로 생략됐다(`merge_worker.base_is_merged`). 등록 초록
문구는 pytest 뿐이었고, 그 트리에 든 pubgate 고객사 적중 2건이 main 에 들어가 다음 행의 게이트가 빨강으로 큐를 세웠다.
그래서 선언(`[gate.skip_check]`)이 있는 저장소는 생략 갈래에서도 그 짧은 점검(관제소는 발행 게이트와 짧은 점검 시험, #20121)만은 큐가 직접 돈다.

합격선: base 를 담은 브랜치를 pytest 만 잰 초록으로 등록해도 점검이 적중하면 큐가 머지하지 않고 빨강으로 세운다.
적중이 없으면 지금처럼 (게이트 없이) 머지한다.

점검 명령은 가짜다 — 머지될 트리에 표지 낱말 `CUSTX` 가 있으면 `pubgate : 실패` 와 적중 줄을 찍고 1 로 끝난다.
진짜 `claude-test --only precheck` 의 출력 꼴은 `test_claude_test_gate.py` 가 지킨다.
"""
import os
import subprocess

import pytest

import config
import defaults
import merge_worker
import tracker

CHECK = """#!/bin/sh
# 가짜 생략 점검 — 작업 트리에서 표지 낱말을 찾는다(파일 이름만 찍는다).
hits=$(grep -rl --exclude=chk.sh --exclude-dir=.git CUSTX . 2>/dev/null)
if [ -n "$hits" ]; then
  echo "[claude-test] pubgate : 실패 · 고객사 1"
  for f in $hits; do echo "[claude-test] pubgate 적중 · 고객사 · ${f#./}:1"; done
  echo "[claude-test] 판정 : RED"
  exit 1
fi
echo "[claude-test] pubgate : 실행됨 · 고객사 0 in 0.01s"
echo "[claude-test] 판정 : 초록"
"""


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _make(tmp_path, monkeypatch, body, *, skip_check=True):
    """main + feature(base 를 담는다, `f.txt` 에 body) 임시 저장소를 claude 키로 건다."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "main")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    chk = r / "chk.sh"
    chk.write_text(CHECK)
    chk.chmod(0o755)
    _sh(r, "add", ".")
    _sh(r, "commit", "-m", "base")
    _sh(r, "checkout", "-b", "feature")
    (r / "f.txt").write_text(body)
    _sh(r, "add", ".")
    _sh(r, "commit", "-m", "feature work")
    _sh(r, "checkout", "main")
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(r))
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "remote", None)
    if skip_check:
        monkeypatch.setitem(config.MERGE_REPOS["claude"], "skip_check",
                            {"cmd": ["./chk.sh"], "cwd": "", "marks": ("pubgate : 실행됨", "판정 : 초록"),
                             "timeout": 60})
    else:
        config.MERGE_REPOS["claude"].pop("skip_check", None)
    return r


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def no_full_gate(monkeypatch):
    """전체 게이트는 불리면 안 된다 — 생략 갈래의 점검은 전체 게이트가 아니다(합격선 밖: 다른 레인 재실행)."""
    called = []
    monkeypatch.setattr(merge_worker, "run_gate", lambda *a, **k: called.append(a) or (True, "초록", None))
    monkeypatch.setattr(merge_worker, "launch_repair", lambda *a, **k: None)
    return called


def _enqueue(conn, green="pytest 1 passed"):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", green, repo="claude")
    tracker.merge_req_mark(conn, rid, "approved", "")
    return iid, rid


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def test_base_merged_branch_with_a_hit_is_not_merged(conn, tmp_path, monkeypatch, no_full_gate):
    """합격선 — base 를 담은 브랜치를 pytest 만 잰 초록으로 등록해도 적중이 있으면 머지하지 않고 빨강으로 세운다."""
    r = _make(tmp_path, monkeypatch, "fixture CUSTX\n")
    main_before = _sh(r, "rev-parse", "main")
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    iid, rid = _enqueue(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok and verdict == "gate_red", (ok, summary, verdict)
    assert _sh(r, "rev-parse", "main") == main_before, "적중이 있는 트리가 main 에 들어갔다"
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "failed"
    assert "f.txt:1" in row["detail"], "적중 자리(파일:줄)가 실패 사유에 있어야 수리 세션이 찾는다"
    assert tracker.setting_get(conn, merge_worker.halt_key("claude"), ""), "빨강은 큐를 세운다"
    assert no_full_gate == [], "생략 갈래에서 전체 게이트를 돌리면 안 된다"
    assert any("f.txt:1" in t for t in _logs(conn, iid))


def test_base_merged_branch_without_a_hit_still_merges(conn, tmp_path, monkeypatch, no_full_gate):
    """적중이 없으면 지금처럼 게이트 없이 머지하고, 점검을 돌았다는 표지를 머지 완료 줄에 남긴다."""
    r = _make(tmp_path, monkeypatch, "clean\n")
    iid, rid = _enqueue(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert ok, (summary, verdict)
    assert tracker.merge_req(conn, rid)["state"] == "merged"
    assert _sh(r, "show", "main:f.txt") == "clean"
    assert no_full_gate == []
    done = [t for t in _logs(conn, iid) if t.startswith("[머지 완료]")]
    assert done and "생략 점검" in done[-1], done


def test_repo_without_skip_check_keeps_old_skip(conn, tmp_path, monkeypatch, no_full_gate):
    """선언이 없는 저장소(edge 등)는 종전 그대로 — 점검 없이 머지한다(양 상태 매트릭스의 반대편)."""
    r = _make(tmp_path, monkeypatch, "fixture CUSTX\n", skip_check=False)
    iid, rid = _enqueue(conn)
    ok, _s, _v = merge_worker.process(rid)
    assert ok and _sh(r, "show", "main:f.txt") == "fixture CUSTX"


def test_check_sees_the_branch_tree_not_the_checkout(conn, tmp_path, monkeypatch, no_full_gate):
    """점검은 머지될 트리(브랜치 끝)를 잰다 — 메인 체크아웃(main)에는 표지가 없다."""
    r = _make(tmp_path, monkeypatch, "fixture CUSTX\n")
    assert not (r / "f.txt").exists()
    ok, summary = merge_worker.run_skip_check(config.merge_repo("claude"), "feature")[:2]
    assert not ok and "f.txt:1" in summary
    assert not any(n.startswith("_skip-") for n in os.listdir(r / ".worktrees")) \
        if (r / ".worktrees").exists() else True, "임시 워크트리를 남기면 안 된다"


def test_branch_moving_after_the_check_is_held(conn, tmp_path, monkeypatch, no_full_gate):
    """점검 뒤 브랜치가 움직이면 잰 적 없는 커밋이 들어가니 머지하지 않고 보류한다."""
    r = _make(tmp_path, monkeypatch, "clean\n")
    real = merge_worker.run_skip_check

    def check_then_move(spec, branch, rid=None):
        out = real(spec, branch, rid)
        _sh(r, "checkout", "feature")
        (r / "g.txt").write_text("late CUSTX\n")
        _sh(r, "add", ".")
        _sh(r, "commit", "-m", "late")
        _sh(r, "checkout", "main")
        return out
    monkeypatch.setattr(merge_worker, "run_skip_check", check_then_move)
    main_before = _sh(r, "rev-parse", "main")
    _iid, rid = _enqueue(conn)
    ok, _s, verdict = merge_worker.process(rid)
    assert not ok and verdict == "held", verdict
    assert _sh(r, "rev-parse", "main") == main_before
    assert tracker.merge_req(conn, rid)["state"] == "approved"


# ── 인프라 실패는 보류, 마크는 판정에 든다(머지 전 리뷰 Important 2 · Minor) ─────────────────────────────────

def _timeout(*a, **k):
    raise subprocess.TimeoutExpired(a[0] if a else "chk", 1)


def test_check_timeout_is_held_not_red_and_third_is_contention(conn, tmp_path, monkeypatch, no_full_gate):
    """부하로 점검이 시한을 넘긴 것은 브랜치 결함이 아니다 — 빨강(큐 정지·수리 세션)이 아니라 보류, 세 번째면 경합."""
    r = _make(tmp_path, monkeypatch, "clean\n")
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", _timeout)
    main_before = _sh(r, "rev-parse", "main")
    _iid, rid = _enqueue(conn)
    verdicts = []
    for _ in range(3):
        verdicts.append(merge_worker.process(rid)[2])
        if verdicts[-1] == "held":
            assert tracker.merge_req(conn, rid)["state"] == "approved"
            assert not tracker.setting_get(conn, merge_worker.halt_key("claude"), ""), "보류가 큐를 세우면 안 된다"
    assert verdicts == ["held", "held", "contention"], verdicts
    assert not tracker.setting_get(conn, merge_worker.halt_key("claude"), "")
    assert _sh(r, "rev-parse", "main") == main_before


def test_check_worktree_failure_is_held(conn, tmp_path, monkeypatch, no_full_gate):
    """임시 워크트리를 못 파면(`.worktrees` 자리가 파일) 보류다."""
    r = _make(tmp_path, monkeypatch, "clean\n")
    (r / ".worktrees").write_text("파일이라 디렉터리를 못 만든다\n")
    _iid, rid = _enqueue(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok and verdict == "held", (summary, verdict)
    assert "생략 점검용 워크트리" in tracker.merge_req(conn, rid)["detail"]
    assert not tracker.setting_get(conn, merge_worker.halt_key("claude"), "")


def test_check_exit_zero_without_marks_is_red(conn, tmp_path, monkeypatch, no_full_gate):
    """종료코드 0 이어도 선언한 마크가 출력에 없으면 빨강이다 — 아무것도 안 잰 점검이 초록으로 새지 않게."""
    r = _make(tmp_path, monkeypatch, "clean\n")
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "skip_check",
                        {"cmd": ["true"], "cwd": "", "marks": ("pubgate : 실행됨", "판정 : 초록"), "timeout": 60})
    main_before = _sh(r, "rev-parse", "main")
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    _iid, rid = _enqueue(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert not ok and verdict == "gate_red", (summary, verdict)
    assert "pubgate : 실행됨" in tracker.merge_req(conn, rid)["detail"]
    assert _sh(r, "rev-parse", "main") == main_before


def test_red_check_names_hits_and_failed_tests_and_runs_at_low_priority(conn, tmp_path, monkeypatch, no_full_gate):
    """짧은 점검에는 시험도 든다(이슈 #20121) — 적중이 많아도 진 시험 이름이 사유에서 밀리지 않고, 게이트처럼 낮은
    우선순위로 돈다."""
    _make(tmp_path, monkeypatch, "clean\n")
    out = ("".join(f"[claude-test] pubgate 적중 · customer · a.py:{i}\n" for i in range(9))
           + "[claude-test] 짧은점검 진 테스트 · FAILED tests/test_keys.py::t - x\n[claude-test] 판정 : RED\n")
    seen = []

    def fake(argv, cwd, env, timeout):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 1, stdout=out, stderr="")
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake)
    monkeypatch.setattr(merge_worker, "_low_prio_prefix", lambda: ["낮게"])
    ok, summary = merge_worker.run_skip_check(config.merge_repo("claude"), "feature")[:2]
    assert not ok and "tests/test_keys.py::t" in summary and summary.count("적중") == merge_worker.SKIP_CHECK_HITS_MAX
    assert seen[0][0] == "낮게"
