"""머지 큐 — 게이트는 최종 머지 커밋 M 을 돌고, base 는 M 으로 fast-forward 한다(이슈 #1137).

2026-09-16~10-16 EdgeSquare develop 실측: 게이트를 도는 큐 머지 1건마다 커밋이 둘 생겼다 —
게이트 워크트리에서 브랜치 쪽으로 만든 「Merge branch 'develop' into <브랜치>」(64건)와 최종
`--no-ff` 머지. 그리고 게이트 뒤 base 가 움직이면 게이트가 본 적 없는 트리가 올라가 사후에
`_tree_check` 카드로만 알렸다.

그물의 축: ① 게이트한 머지에서 브랜치 쪽 병합 커밋이 없고 base 끝이 곧 게이트한 M 이다
② 게이트 도중 base 에 일반 커밋이 끼면 보류하고 다음 처리에서 다시 게이트해 M 으로 올린다
③ 끼어든 커밋이 전부 auto-sync 면 보류 없이 3-way 로 머지하고 카드를 세우지 않는다
④ 게이트마다 base 가 움직이면(굶주림) 세 번째에 3-way 로 머지하고 카드를 세운다
⑤ 확인과 올리기 사이에 base 가 움직여 fast-forward 가 거절되면 다시 가른다
⑥ fast-forward 도 post-merge 훅을 돌리고 훅이 머지한 브랜치 이름을 읽는다
⑦ fast-forward 가 훅 때문에 타임아웃해도 커밋이 올라갔으면 성사다
⑧ 게이트 뒤 fast-forward 전에 브랜치가 움직이면 올리지 않고 보류한다(세 번째면 경합)
⑨ fast-forward 가 두 번 다 거절되면 충돌이 아니라 보류다.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import helpers  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import GREEN_OUT, _sh, conn, repo  # noqa: E402,F401


@pytest.fixture(autouse=True)
def _seat(monkeypatch):
    """요청은 이 머신에서 차례를 받았다 — 줄에 서는 몫은 `test_merge_worker_line.py` 가 잰다."""
    helpers.take_seat(monkeypatch)

MERGE_SIDE = "Merge branch 'develop'"


def _advance_base(repo):
    """base 를 한 칸 밀어 게이트가 실제로 돌게 한다(base_is_merged 가 거짓)."""
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "c.txt"); _sh(repo, "commit", "-m", "base moves")


def _row(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    return iid, rid


@pytest.fixture
def gate(repo, monkeypatch):
    """게이트 대역 — 진짜 run_gate 를 태우고 명령만 갈아 끼운다. 돈 트리를 적고,
    `moves` 번째 게이트까지는 도는 사이 메인 체크아웃 develop 에 `subject` 커밋을 끼운다."""
    state = {"trees": [], "merges": [], "moves": 0, "subject": "fix: 다른 세션 커밋"}
    monkeypatch.setattr(merge_worker, "launch_repair", lambda *a, **kw: None)
    real_gate = merge_worker.run_gate

    def spy_gate(*a, **kw):
        res = real_gate(*a, **kw)
        state["merges"].append(res[2]["merge"] if res[2] else None)
        return res
    monkeypatch.setattr(merge_worker, "run_gate", spy_gate)

    def fake_cmd(argv, cwd, env, timeout):
        state["trees"].append(_sh(cwd, "rev-parse", "HEAD^{tree}"))
        n = len(state["trees"])
        if n <= state["moves"]:
            (repo / f"moved-{n}.txt").write_text(f"{n}\n")
            _sh(repo, "add", f"moved-{n}.txt")
            _sh(repo, "commit", "-m", f'{state["subject"]} {n}')
        return subprocess.CompletedProcess(argv, 0, stdout=GREEN_OUT, stderr="")
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_cmd)
    return state


def _logs(conn, iid):
    return [e["text"] for e in tracker.logs(conn, iid)]


def _side_merges(repo, feat0):
    return [s for s in _sh(repo, "log", "--format=%s", f"{feat0}..feature").splitlines()
            if s.startswith(MERGE_SIDE)]


def test_gated_merge_fast_forwards_base_to_the_gated_commit(conn, repo, gate):
    _advance_base(repo)
    dev0, feat0 = _sh(repo, "rev-parse", "develop"), _sh(repo, "rev-parse", "feature")
    iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (True, "ok"), summary
    head = _sh(repo, "rev-parse", "develop")
    assert gate["merges"] == [head], "develop 끝이 게이트한 M 그 자체다"
    assert _sh(repo, "rev-parse", "develop^{tree}") == gate["trees"][-1]
    assert _sh(repo, "rev-parse", "feature") == feat0, "브랜치 ref 를 안 건드린다"
    assert _side_merges(repo, feat0) == []
    assert _sh(repo, "rev-list", "--parents", "-n", "1", "develop").split()[1:] == [dev0, feat0]
    assert _sh(repo, "rev-list", "--first-parent", "--count", f"{dev0}..develop") == "1"
    assert _sh(repo, "log", "-1", "--format=%s", "develop") == (
        f"[#{iid}] 머지: feature — 관제소 머지 큐(초록: 초록)")
    sha = tracker.merge_req(conn, rid)["detail"]
    assert f"[머지 완료] feature → develop 게이트한 머지 커밋으로 fast-forward ({sha})" in "\n".join(
        _logs(conn, iid))
    assert not any(t.startswith("[머지 확인]") or t.startswith("[결정 필요]")
                   for t in _logs(conn, iid))
    # 이슈에 박힌 커밋 목록에도 브랜치 쪽 병합 커밋이 없다
    assert [c["subject"] for c in tracker.commits_for(conn, iid)] == ["feature work"]


def test_base_moved_during_gate_holds_then_regates_and_fast_forwards(conn, repo, gate):
    _advance_base(repo)
    gate["moves"] = 1
    feat0 = _sh(repo, "rev-parse", "feature")
    iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (False, "held"), summary
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "approved"
    assert row["detail"] == "보류(1/3): 게이트 도중 develop 가 움직였다 — 다시 게이트한다", row["detail"]
    assert _sh(repo, "log", "-1", "--format=%s", "develop") == "fix: 다른 세션 커밋 1", \
        "보류는 develop 에 아무것도 안 올린다"
    ok, summary, verdict = merge_worker.process(rid, row["detail"])
    assert (ok, verdict) == (True, "ok"), summary
    assert len(gate["trees"]) == 2, "다음 처리에서 새 끝으로 다시 게이트했다"
    assert _sh(repo, "rev-parse", "develop") == gate["merges"][-1]
    assert _sh(repo, "rev-parse", "develop^{tree}") == gate["trees"][-1]
    assert _sh(repo, "rev-parse", "develop^1") == _sh(repo, "rev-parse", ":/fix: 다른 세션 커밋 1")
    assert _side_merges(repo, feat0) == []
    assert not any(t.startswith("[머지 확인]") for t in _logs(conn, iid))


def test_autosync_only_interleave_merges_three_way_without_hold_or_card(conn, repo, gate,
                                                                       monkeypatch):
    cards = []
    import issues
    monkeypatch.setattr(issues, "handle_log", lambda iid, form: cards.append(form))
    _advance_base(repo)
    gate["moves"], gate["subject"] = 1, "auto-sync(start) tower:"
    feat0 = _sh(repo, "rev-parse", "feature")
    iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (True, "ok"), summary
    assert len(gate["trees"]) == 1, "auto-sync 만 끼었으면 다시 게이트하지 않는다"
    parents = _sh(repo, "rev-list", "--parents", "-n", "1", "develop").split()[1:]
    assert parents == [_sh(repo, "rev-parse", ":/auto-sync"), feat0], "3-way --no-ff 머지다"
    assert _side_merges(repo, feat0) == []
    logs = _logs(conn, iid)
    done = next(t for t in logs if t.startswith("[머지 완료]"))
    assert "--no-ff" in done and "auto-sync 1건만 끼어들어 3-way 로 머지했다" in done, done
    assert any("auto-sync 만 끼어듦 — 영향 없음(그 사이 develop 에 auto-sync 1건)" in t
               for t in logs), logs
    assert cards == [], "auto-sync 만 끼었으면 결정 카드를 안 세운다"


def test_base_moving_every_gate_falls_back_to_three_way_on_third_with_card(conn, repo, gate,
                                                                          monkeypatch):
    """굶주림 — 게이트가 끝날 때마다 base 가 또 움직이면 세 번째에 끊는다(사용자 결정
    2026-10-16). 그 트리는 게이트가 못 봤으므로 결정 카드가 선다."""
    cards = []
    import issues
    monkeypatch.setattr(issues, "handle_log", lambda iid, form: cards.append(form["text"][0]))
    _advance_base(repo)
    gate["moves"] = 99
    feat0 = _sh(repo, "rev-parse", "feature")
    iid, rid = _row(conn)
    verdicts = []
    for _ in range(5):
        row = tracker.merge_req(conn, rid)
        if row["state"] != "approved":
            break
        verdicts.append(merge_worker.process(rid, row["detail"])[2])
    assert verdicts == ["held", "held", "ok"]
    assert len(gate["trees"]) == 3
    assert tracker.merge_req(conn, rid)["state"] == "merged"
    parents = _sh(repo, "rev-list", "--parents", "-n", "1", "develop").split()[1:]
    assert parents == [_sh(repo, "rev-parse", ":/fix: 다른 세션 커밋 3"), feat0]
    assert _side_merges(repo, feat0) == []
    done = next(t for t in _logs(conn, iid) if t.startswith("[머지 완료]"))
    assert "게이트 도중 develop 가 3회 연속 움직여 굶주림을 끊으려 3-way 로 머지했다" in done, done
    assert len(cards) == 1 and cards[0].startswith("[결정 필요] 게이트 트리 ≠ 머지 트리")


def test_held_row_does_not_touch_feature_or_develop_beyond_interloper(conn, repo, gate):
    """양 상태 — 보류는 브랜치도 develop 도 안 건드린다(옛 경로는 게이트 초록이면 브랜치를
    밀었다). 다음 처리의 base_is_merged 가 거짓이라 게이트를 건너뛰지 않는다."""
    _advance_base(repo)
    gate["moves"] = 1
    feat0 = _sh(repo, "rev-parse", "feature")
    _iid, rid = _row(conn)
    merge_worker.process(rid)
    assert _sh(repo, "rev-parse", "feature") == feat0
    assert merge_worker.base_is_merged(str(repo), "develop", "feature") is False


def test_ff_refused_after_check_redecides(conn, repo, gate, monkeypatch):
    """확인(`_base_move_plan`)과 `merge --ff-only` 사이에 base 가 움직였다 — fast-forward 가
    거절되면 다시 가른다. 여기선 끼어든 것이 auto-sync 라 3-way 로 간다."""
    _advance_base(repo)
    feat0 = _sh(repo, "rev-parse", "feature")
    real_plan = merge_worker._base_move_plan
    calls = []

    def racy_plan(repo_path, base, gated_base):
        calls.append(1)
        res = real_plan(repo_path, base, gated_base)
        if len(calls) == 1:
            (repo / "late.txt").write_text("늦게\n")
            _sh(repo, "add", "late.txt"); _sh(repo, "commit", "-m", "auto-sync(start) late")
        return res
    monkeypatch.setattr(merge_worker, "_base_move_plan", racy_plan)
    iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (True, "ok"), summary
    assert len(calls) == 2
    assert _sh(repo, "rev-list", "--parents", "-n", "1", "develop").split()[1:] == [
        _sh(repo, "log", "-1", "--format=%H", "--grep=late", "develop^1"), feat0]
    done = next(t for t in _logs(conn, iid) if t.startswith("[머지 완료]"))
    assert "auto-sync 1건만" in done, done


def test_fast_forward_runs_post_merge_hook_with_branch_reflog_action(conn, repo, gate,
                                                                    tmp_path):
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    rec = tmp_path / "post-merge.log"
    (hooks / "post-merge").write_text(
        "#!/bin/sh\n"
        '[ "$(git rev-parse --git-dir)" = "$(git rev-parse --git-common-dir)" ] || exit 0\n'
        f'echo "$GIT_REFLOG_ACTION|$1|$(git rev-parse HEAD)" >> "{rec}"\n')
    os.chmod(hooks / "post-merge", 0o755)
    _sh(repo, "config", "core.hooksPath", str(hooks))
    _advance_base(repo)
    _iid, rid = _row(conn)
    ok, summary, _v = merge_worker.process(rid)
    assert ok, summary
    head = _sh(repo, "rev-parse", "develop")
    assert rec.read_text().splitlines() == [f"merge feature|0|{head}"], \
        "메인 체크아웃의 post-merge 가 한 번, 브랜치 이름을 읽고 돈다"


def test_fast_forward_timeout_with_landed_commit_is_merged(conn, repo, gate, monkeypatch):
    _advance_base(repo)
    real = merge_worker._git_merge_retrying_index_lock

    def slow_hook(repo_path, *args, **kw):
        res = real(repo_path, *args, **kw)
        if "--ff-only" in args:
            return 124, "", "git merge 가 60초 안에 안 끝났다(timeout)"
        return res
    monkeypatch.setattr(merge_worker, "_git_merge_retrying_index_lock", slow_hook)
    iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (True, "ok"), summary
    assert _sh(repo, "rev-parse", "develop") == gate["merges"][-1]
    done = next(t for t in _logs(conn, iid) if t.startswith("[머지 완료]"))
    assert "fast-forward" in done and "타임아웃했지만 커밋은 남았다" in done, done


def test_branch_moving_after_gate_holds_instead_of_recording_the_late_commit(conn, repo, gate,
                                                                            monkeypatch):
    """게이트가 끝난 뒤 fast-forward 전에(스테이지 대기 동안) 브랜치에 커밋이 들어오면 M 은 그
    커밋을 안 담는다 — 올리고 「머지 완료」 로 적으면 늦은 커밋이 머지된 줄로 기록된다(독립
    리뷰 Important 1). 보류하고 다음 처리가 새 끝으로 다시 게이트해 올린다."""
    _advance_base(repo)
    real_wait = merge_worker._wait_index_clean
    calls = []

    def late_commit(repo_path, *a, **kw):
        calls.append(1)
        if len(calls) == 1:
            _sh(repo, "checkout", "-q", "feature")
            (repo / "late.txt").write_text("늦게\n")
            _sh(repo, "add", "late.txt"); _sh(repo, "commit", "-m", "late branch commit")
            _sh(repo, "checkout", "-q", "develop")
        return real_wait(repo_path, *a, **kw)
    monkeypatch.setattr(merge_worker, "_wait_index_clean", late_commit)
    dev0 = _sh(repo, "rev-parse", "develop")
    iid, rid = _row(conn)
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "held", summary
    assert "게이트 뒤 브랜치가 움직였다" in summary
    assert _sh(repo, "rev-parse", "develop") == dev0
    assert not [t for t in _logs(conn, iid) if t.startswith("[머지 완료]")]
    row = tracker.merge_req(conn, rid)
    ok, summary, verdict = merge_worker.process(rid, row["detail"])
    assert (ok, verdict) == (True, "ok"), summary
    assert len(gate["trees"]) == 2
    assert _sh(repo, "rev-parse", "develop") == gate["merges"][-1]
    assert _sh(repo, "rev-parse", "develop^2") == _sh(repo, "rev-parse", "feature")


def test_ff_refused_twice_holds_instead_of_conflict(conn, repo, gate, monkeypatch):
    """fast-forward 가 두 번 다 거절되면(확인과 올리기 사이에 base 가 거듭 움직임) 충돌이 아니다
    — 수리 세션 없이 보류해 다음 처리가 다시 게이트한다(독립 리뷰 Minor)."""
    _advance_base(repo)
    monkeypatch.setattr(merge_worker, "_base_move_plan", lambda *a: ("ff", 0))
    repairs = []
    monkeypatch.setattr(merge_worker, "launch_repair", lambda *a, **kw: repairs.append(a))
    real = merge_worker._git_merge_retrying_index_lock

    def refuse(repo_path, *args, **kw):
        if "--ff-only" in args:
            return 128, "", "fatal: Not possible to fast-forward, aborting."
        return real(repo_path, *args, **kw)
    monkeypatch.setattr(merge_worker, "_git_merge_retrying_index_lock", refuse)
    dev0 = _sh(repo, "rev-parse", "develop")
    _iid, rid = _row(conn)
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "held", summary
    assert repairs == []
    assert tracker.merge_req(conn, rid)["state"] == "approved"
    assert _sh(repo, "rev-parse", "develop") == dev0


def test_branch_moving_after_gate_third_time_is_contention_without_repair(conn, repo, gate,
                                                                          monkeypatch):
    """세 번째 연속 보류면 게이트 경로의 브랜치 이동과 같이 경합 failed 다 — 수리 세션도 큐
    정지도 없고 develop 은 그대로다."""
    _advance_base(repo)
    repairs = []
    monkeypatch.setattr(merge_worker, "launch_repair", lambda *a, **kw: repairs.append(a))
    real_wait = merge_worker._wait_index_clean

    def late_commit(repo_path, *a, **kw):
        _sh(repo, "checkout", "-q", "feature")
        (repo / "late.txt").write_text("늦게\n")
        _sh(repo, "add", "late.txt"); _sh(repo, "commit", "-m", "late branch commit")
        _sh(repo, "checkout", "-q", "develop")
        return real_wait(repo_path, *a, **kw)
    monkeypatch.setattr(merge_worker, "_wait_index_clean", late_commit)
    dev0 = _sh(repo, "rev-parse", "develop")
    _iid, rid = _row(conn)
    _ok, summary, verdict = merge_worker.process(
        rid, "보류(2/3): 게이트 뒤 브랜치가 움직였다 — 다시 게이트한다")
    assert verdict == "contention", summary
    assert summary.startswith(merge_worker._HOLDS_PREFIX)
    assert tracker.merge_req(conn, rid)["state"] == "failed"
    assert repairs == []
    assert _sh(repo, "rev-parse", "develop") == dev0
