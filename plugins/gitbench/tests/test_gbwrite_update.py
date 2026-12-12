"""gbwrite 선택 업데이트 — 가져온 뒤 판정, 체크아웃 안 된 브랜치는 `fetch .`, 현재 브랜치는 빨리감기.

경쟁 시나리오는 `ArgvLog.start_with` 로 정해진 git 명령 직전에 고정물 git 이 저장소를 바꿔 끼어든다."""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)

import gbgit  # noqa: E402
import gbwrite  # noqa: E402
from gbfixture import (ArgvLog, check_log, commit_file, git, prepare_update_mix, remote_commit,  # noqa: E402,F401
                       scene, sha_of, sub_of)
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)
from gbgit import GitError  # noqa: E402


def by_name(res) -> dict:
    return {r["name"]: r for r in res["results"]}


def refs(*names) -> list[str]:
    return ["refs/heads/" + n for n in names]


def is_fetch_dot(branch: str):
    spec = f"refs/remotes/origin/{branch}:refs/heads/{branch}"
    return lambda sub, args: sub == "fetch" and "." in args and spec in args


def is_remote_fetch(sub, args) -> bool:
    return sub == "fetch" and args[-1:] == ["origin"]


def ff_merges(log) -> list:
    return [a for a in ArgvLog.merges(log) if "--ff-only" in a]


def status(s, cwd=None) -> str:
    return git(s.env, cwd or s.work, "status", "--porcelain")


# ---------------------------------------------------------------- 섞어서 한 번에

def test_update_mixed_eight(scene):
    s = scene
    names = prepare_update_mix(s, unicode=True)
    before = {n: sha_of(s, "refs/heads/" + n) for n in names}
    log = ArgvLog.start()
    res = gbwrite.update_selected(s.work, refs(*names))
    assert [r["name"] for r in res["results"]] == names                 # 입력 순서
    r = by_name(res)
    assert {n: r[n]["status"] for n in names} == {
        "feature": "updated", "side": "up-to-date", "conflict": "ahead", "dv": "diverged",
        "nou": "skipped", "localup": "skipped", "wtf": "skipped", "main": "updated", "feat/한글": "updated"}
    up_feature = sha_of(s, "refs/remotes/origin/feature")
    assert r["feature"]["oldSha"] == before["feature"] and r["feature"]["newSha"] == up_feature
    assert r["feature"]["count"] == 1 and sha_of(s, "refs/heads/feature") == up_feature
    assert r["feature"]["branch"] == "refs/heads/feature" and r["feature"]["upstream"] == "origin/feature"
    assert git(s.env, s.work, "reflog", "show", "-n1", "--format=%gs", "refs/heads/feature").startswith(
        "gitbench: update selected feature")
    assert "upstream" in r["nou"]["reason"] and "로컬" in r["localup"]["reason"]
    assert "작업 폴더" in r["wtf"]["reason"] and "Pull" in r["dv"]["reason"]
    assert r["conflict"]["count"] == 1 and "push" in r["conflict"]["reason"]
    assert sha_of(s, "refs/heads/wtf") == before["wtf"] and sha_of(s, "refs/heads/conflict") == before["conflict"]
    assert sha_of(s, "refs/heads/dv") == before["dv"]
    # 현재 브랜치는 빨리감기
    assert r["main"]["newSha"] == sha_of(s, "HEAD") == sha_of(s, "refs/remotes/origin/main")
    assert (s.work / "mr.txt").exists() and status(s) == ""
    # 한글·슬래시 이름은 그대로
    u = r["feat/한글"]
    assert u["branch"] == "refs/heads/feat/한글" and u["newSha"] == sha_of(s, "refs/remotes/origin/feat/한글")
    # 실행 기록 — fetch . refspec, update-ref 없음, merge 는 --ff-only·--no-autostash
    fetches = [sub_of(a)[1] for a in log if sub_of(a)[0] == "fetch"]
    assert any(a[-2:] == [".", "refs/remotes/origin/feature:refs/heads/feature"] for a in fetches)
    assert any(a[-2:] == [".", "refs/remotes/origin/feat/한글:refs/heads/feat/한글"] for a in fetches)
    assert all("--no-prune" in a for a in fetches)
    merges = ArgvLog.merges(log)
    assert merges and all("--ff-only" in a and "--no-autostash" in a for a in merges)
    assert "[origin]" in res["fetchOutput"]
    check_log(log)


def test_update_current_overlap_skips(scene):
    s = scene
    remote_commit(s, "main", "f.txt", "remote f")
    start = sha_of(s, "HEAD")
    (s.work / "f.txt").write_text("mine\n")
    log = ArgvLog.start()
    r = by_name(gbwrite.update_selected(s.work, refs("main")))["main"]
    assert r["status"] == "skipped" and r["files"] == ["f.txt"] and "겹침" in r["reason"]
    assert sha_of(s, "HEAD") == start and (s.work / "f.txt").read_text() == "mine\n"
    assert git(s.env, s.work, "diff", "--cached", "--name-only") == ""
    assert not ff_merges(log)
    check_log(log)


# ---------------------------------------------------------------- 경쟁

def test_update_diverged_between_judge_and_apply(scene):
    s = scene
    remote_commit(s, "feature", "feat.txt", "feature three")
    sneaked = []

    def sneak():                                   # 판정 뒤, 적용 직전 — feature 위에 다른 커밋
        t = git(s.env, s.work, "commit-tree", "-p", "refs/heads/feature", "-m", "끼어듦",
                "refs/heads/feature^{tree}")
        git(s.env, s.work, "update-ref", "refs/heads/feature", t)
        sneaked.append(t)
    log, fired = ArgvLog.start_with(is_fetch_dot("feature"), sneak)
    r = by_name(gbwrite.update_selected(s.work, refs("feature")))["feature"]
    assert fired and r["status"] == "diverged" and "바뀌" in r["reason"]
    assert r["oldSha"] == r["newSha"] == sneaked[0] == sha_of(s, "refs/heads/feature")
    assert "non-fast-forward" in r["output"] or "rejected" in r["output"]
    check_log(log)


def test_update_race_1a_other_wt_checkout_during_fetch(scene):
    s = scene
    remote_commit(s, "feature", "feat.txt", "feature three")
    before = sha_of(s, "refs/heads/feature")
    log, fired = ArgvLog.start_with(is_remote_fetch, lambda: git(s.env, s.wt, "checkout", "-q", "feature"))
    r = by_name(gbwrite.update_selected(s.work, refs("feature")))["feature"]
    assert fired and r["status"] == "skipped" and "작업 폴더" in r["reason"]
    assert sha_of(s, "refs/heads/feature") == before and status(s, s.wt) == ""
    assert not [a for a in log if sub_of(a)[0] == "fetch" and "." in sub_of(a)[1]]
    check_log(log)


def test_update_race_1a2_checkout_right_before_apply(scene):
    s = scene
    remote_commit(s, "feature", "feat.txt", "feature three")
    before = sha_of(s, "refs/heads/feature")
    log, fired = ArgvLog.start_with(is_fetch_dot("feature"), lambda: git(s.env, s.wt, "checkout", "-q", "feature"))
    r = by_name(gbwrite.update_selected(s.work, refs("feature")))["feature"]
    assert fired and r["status"] == "skipped" and "작업 폴더" in r["reason"]
    assert "checked out at" in r["output"]
    assert r["oldSha"] == r["newSha"] == before == sha_of(s, "refs/heads/feature")
    assert status(s, s.wt) == ""
    check_log(log)


def test_update_race_1b_checkout_b_hotfix(scene):
    s = scene
    remote_commit(s, "main", "nf.txt", "remote nf")
    start = sha_of(s, "HEAD")
    log, fired = ArgvLog.start_with(is_remote_fetch, lambda: git(s.env, s.work, "checkout", "-q", "-b", "hotfix"))
    r = by_name(gbwrite.update_selected(s.work, refs("main")))["main"]
    assert fired and r["status"] == "skipped" and "바뀜" in r["reason"]
    assert sha_of(s, "refs/heads/main") == start and sha_of(s, "refs/heads/hotfix") == start
    assert git(s.env, s.work, "symbolic-ref", "--short", "HEAD") == "hotfix"
    assert not ff_merges(log)
    check_log(log)


def test_update_checkout_during_fetch_judged_as_current(scene):
    """가져오는 사이 이 폴더가 고른 브랜치로 옮겨 가면, 그 브랜치는 가져온 뒤의 현재 브랜치로 판정된다(빨리감기)."""
    s = scene
    new = remote_commit(s, "feature", "feat.txt", "feature three")
    log, fired = ArgvLog.start_with(is_remote_fetch, lambda: git(s.env, s.work, "checkout", "-q", "feature"))
    r = by_name(gbwrite.update_selected(s.work, refs("feature")))["feature"]
    assert fired and r["status"] == "updated" and r["newSha"] == new == sha_of(s, "HEAD")
    assert ff_merges(log) and not [a for a in log if sub_of(a)[0] == "fetch" and "." in sub_of(a)[1]]
    check_log(log)


def test_update_race_1b2_head_changes_before_merge(scene):
    s = scene
    remote_commit(s, "main", "nf.txt", "remote nf")
    start = sha_of(s, "HEAD")

    def recheck(sub, args):                        # 적용 직전 재확인(전체 이름) — `--short` 는 판정 쪽 읽기
        return sub == "symbolic-ref" and "--short" not in args
    log, fired = ArgvLog.start_with(recheck, lambda: git(s.env, s.work, "checkout", "-q", "-b", "hotfix2"))
    r = by_name(gbwrite.update_selected(s.work, refs("main")))["main"]
    assert fired and r["status"] == "skipped" and "적용 직전" in r["reason"]
    assert sha_of(s, "refs/heads/main") == start == sha_of(s, "refs/heads/hotfix2")
    assert not ff_merges(log)
    check_log(log)


def test_update_race_2_other_wt_rebase_and_bisect(scene):
    s = scene
    env = s.env
    # wt: rbf 를 rebase -i edit 로 멈춘다
    git(env, s.wt, "checkout", "-q", "-b", "rbf", "origin/feature")
    commit_file(env, s.wt, "rb.txt", "rb local")
    git({**env, "GIT_SEQUENCE_EDITOR": "sed -i 1s/^pick/edit/"}, s.wt, "rebase", "-q", "-i", "HEAD~1")
    rbf = sha_of(s, "refs/heads/rbf")
    remote_commit(s, "feature", "feat.txt", "feature three")
    states = {b["name"]: b for b in gbgit.refs(s.work)["local"]}
    assert states["rbf"]["worktreeBusy"] == "rebase"
    # work: main 에서 bisect 시작(HEAD 는 그대로 main)
    remote_commit(s, "main", "nf.txt", "remote nf")
    git(env, s.work, "bisect", "start")
    main = sha_of(s, "refs/heads/main")
    log = ArgvLog.start()
    r = by_name(gbwrite.update_selected(s.work, refs("rbf", "main")))
    assert r["rbf"]["status"] == "skipped" and "다른 작업 폴더에서 rebase 중" in r["rbf"]["reason"]
    assert str(os.path.realpath(s.wt)) in r["rbf"]["reason"]
    assert r["main"]["status"] == "skipped" and "이 작업 폴더에서 bisect 중" in r["main"]["reason"]
    assert sha_of(s, "refs/heads/rbf") == rbf and sha_of(s, "refs/heads/main") == main
    assert not ff_merges(log)
    check_log(log)
    git(env, s.work, "bisect", "reset")
    git(env, s.wt, "rebase", "--continue")
    assert git(env, s.wt, "symbolic-ref", "--short", "HEAD") == "rbf"


def test_update_6_upstream_gone_no_prune(scene):
    s = scene
    git(s.env, s.work, "branch", "-f", "feature", "feature~1")
    git(s.env, s.remote, "branch", "-D", "feature")
    tracked = sha_of(s, "refs/remotes/origin/feature")
    feature = sha_of(s, "refs/heads/feature")
    envs = []
    gbgit.set_hook(lambda argv, env: envs.append((list(argv), dict(env))))
    res = gbwrite.update_selected(s.work, refs("feature", "side"))
    r = by_name(res)
    assert r["feature"]["status"] == "skipped" and "원격에서 지워짐" in r["feature"]["reason"]
    assert r["side"]["status"] == "up-to-date"
    assert sha_of(s, "refs/remotes/origin/feature") == tracked and sha_of(s, "refs/heads/feature") == feature
    log = [a for a, _ in envs]
    ls = [e for a, e in envs if sub_of(a)[0] == "ls-remote"]
    assert ls and all(e.get("GIT_SSH_COMMAND") == "ssh -o BatchMode=yes" for e in ls)
    fetches = [sub_of(a)[1] for a in log if sub_of(a)[0] == "fetch"]
    assert fetches and all("--no-prune" in a and "--prune" not in a for a in fetches)
    check_log(log)


def test_update_3_autostash_overlap(scene):
    s = scene
    git(s.env, s.work, "config", "merge.autoStash", "true")
    remote_commit(s, "main", "f.txt", "remote f")
    start = sha_of(s, "HEAD")
    (s.work / "f.txt").write_text("mine\n")
    git(s.env, s.work, "add", "f.txt")
    log = ArgvLog.start()
    r = by_name(gbwrite.update_selected(s.work, refs("main")))["main"]
    assert r["status"] == "skipped" and "커밋 안 한 변경과 겹침" in r["reason"] and r["files"] == ["f.txt"]
    assert sha_of(s, "HEAD") == start and git(s.env, s.work, "stash", "list") == ""
    assert git(s.env, s.work, "diff", "--cached", "--name-only") == "f.txt"
    assert (s.work / "f.txt").read_text() == "mine\n"
    check_log(log)


def test_update_3_autostash_staged_kept(scene):
    s = scene
    git(s.env, s.work, "config", "merge.autoStash", "true")
    new = remote_commit(s, "main", "nf.txt", "remote nf")
    (s.work / "g.txt").write_text("staged\n")
    git(s.env, s.work, "add", "g.txt")
    log = ArgvLog.start()
    r = by_name(gbwrite.update_selected(s.work, refs("main")))["main"]
    assert r["status"] == "updated" and r["newSha"] == new == sha_of(s, "HEAD")
    assert git(s.env, s.work, "stash", "list") == ""
    assert git(s.env, s.work, "diff", "--cached", "--name-only") == "g.txt"
    assert (s.work / "g.txt").read_text() == "staged\n"
    assert ff_merges(log)
    check_log(log)


def test_update_branch_checked_out_in_main_clone_from_wt_key(scene):
    s = scene
    remote_commit(s, "main", "nf.txt", "remote nf")
    main = sha_of(s, "refs/heads/main")
    log = ArgvLog.start()
    r = by_name(gbwrite.update_selected(s.wt, refs("main")))["main"]
    assert r["status"] == "skipped" and "다른 작업 폴더(worktree)에서 체크아웃 중" in r["reason"]
    assert str(os.path.realpath(s.work)) in r["reason"]
    assert sha_of(s, "refs/heads/main") == main
    check_log(log)


def test_update_remote_fetch_failure_skips(scene):
    s = scene
    git(s.env, s.work, "remote", "add", "second", str(s.remote))
    git(s.env, s.work, "fetch", "-q", "second")
    git(s.env, s.work, "branch", "-q", "--track", "sec", "second/side")
    git(s.env, s.work, "remote", "set-url", "second", str(s.tmp / "없는곳.git"))
    log = ArgvLog.start()
    res = gbwrite.update_selected(s.work, refs("sec", "side"))
    r = by_name(res)
    assert r["sec"]["status"] == "skipped" and "가져오기 실패" in r["sec"]["reason"]
    assert r["side"]["status"] == "up-to-date"
    assert "[second] 실패" in res["fetchOutput"] and "[origin]" in res["fetchOutput"]
    assert not [a for a in log if sub_of(a)[0] == "ls-remote" and "second" in a]   # 실패한 원격은 목록도 안 본다
    check_log(log)


def test_update_squash_current_skips(scene):
    s = scene
    git(s.env, s.work, "config", "branch.main.mergeoptions", "--squash")
    remote_commit(s, "main", "nf.txt", "remote nf")
    start = sha_of(s, "HEAD")
    log = ArgvLog.start()
    r = by_name(gbwrite.update_selected(s.work, refs("main")))["main"]
    assert r["status"] == "skipped" and "--squash" in r["reason"]
    assert sha_of(s, "HEAD") == start and status(s) == "" and not ArgvLog.merges(log)
    check_log(log)


def test_update_no_commit_current_skips(scene):
    s = scene
    git(s.env, s.work, "config", "branch.main.mergeoptions", "--no-commit")
    remote_commit(s, "main", "nf.txt", "remote nf")
    start = sha_of(s, "HEAD")
    log = ArgvLog.start()
    r = by_name(gbwrite.update_selected(s.work, refs("main")))["main"]
    assert r["status"] == "skipped"
    assert r["reason"] == "branch.main.mergeoptions 에 --no-commit 가 있어 건너뜀"
    assert sha_of(s, "HEAD") == start and status(s) == "" and not ArgvLog.merges(log)
    check_log(log)


def test_update_fetch_dot_timeout_not_moved(scene):
    s = scene
    remote_commit(s, "feature", "feat.txt", "feature three")
    before = sha_of(s, "refs/heads/feature")

    def timeout():
        raise GitError(504, "git 시간 초과: fetch", output="늦음")
    log, fired = ArgvLog.start_with(is_fetch_dot("feature"), timeout)
    r = by_name(gbwrite.update_selected(s.work, refs("feature")))["feature"]
    assert fired and r["status"] == "skipped" and r["reason"] == "시간 초과 — 그대로 둠"
    assert "늦음" in r["output"] and r["oldSha"] == r["newSha"] == before == sha_of(s, "refs/heads/feature")
    check_log(log)


def test_update_error_mid_loop_keeps_other_rows(scene):
    s = scene
    remote_commit(s, "feature", "feat.txt", "feature three")
    remote_commit(s, "side", "side.txt", "side two")
    side = sha_of(s, "refs/heads/side")

    def boom():
        raise GitError(500, "git fetch 실패: 꽝", output="꽝 출력")
    log, fired = ArgvLog.start_with(is_fetch_dot("side"), boom)
    res = gbwrite.update_selected(s.work, refs("feature", "side", "conflict"))
    assert [r["name"] for r in res["results"]] == ["feature", "side", "conflict"]
    r = by_name(res)
    assert fired and r["feature"]["status"] == "updated"                  # 앞서 끝난 결과는 남는다
    assert r["side"]["status"] == "skipped" and "꽝" in r["side"]["reason"] and r["side"]["output"] == "꽝 출력"
    assert r["side"]["oldSha"] == r["side"]["newSha"] == side == sha_of(s, "refs/heads/side")
    assert r["conflict"]["status"] == "up-to-date"                        # 뒤의 브랜치도 이어서 판정
    check_log(log)


def test_error_after_move_reports_updated(scene):
    """브랜치가 옮겨진 뒤(`fetch .` 적용 뒤) 판정 꼬리의 git 이 오류를 내도 그 행은 `updated` 다 — 옮겨진 사실을
    건너뜀으로 덮지 않는다. 개수를 못 세면 0. 옮기기 전에 난 오류는 지금처럼 `skipped`."""
    s = scene
    remote_commit(s, "feature", "feat.txt", "feature three")
    remote_commit(s, "side", "side.txt", "side two")
    old_feature, old_side = sha_of(s, "refs/heads/feature"), sha_of(s, "refs/heads/side")
    hits = []

    def hook(argv, env):
        sub, args = sub_of(argv)
        if sub == "rev-list" and "--count" in args:                    # 옮긴 뒤 개수 세기
            hits.append(1)
            raise GitError(500, "git rev-list 실패: 꽝", output="꽝 출력")
        if sub == "fetch" and "refs/remotes/origin/side:refs/heads/side" in args:      # 옮기기 전
            raise GitError(500, "git fetch 실패: 꽝", output="꽝 출력")
    gbgit.set_hook(hook)
    res = by_name(gbwrite.update_selected(s.work, refs("feature", "side")))
    f, sd = res["feature"], res["side"]
    new_feature = sha_of(s, "refs/heads/feature")
    assert hits and new_feature != old_feature
    assert f["status"] == "updated" and f["oldSha"] == old_feature and f["newSha"] == new_feature
    assert f["count"] == 0 and "git 오류" in f["reason"] and "저장소 상태를 확인하세요" in f["reason"]
    assert sd["status"] == "skipped" and sd["oldSha"] == sd["newSha"] == old_side == sha_of(s, "refs/heads/side")


def test_update_input_public_without_git_writes(scene):
    s = scene
    log = ArgvLog.start()
    assert gbwrite.update_input(s.work, refs("side", "main", "side")) == refs("side", "main")
    assert not [a for a in log if sub_of(a)[0] in ("fetch", "merge")]
    with pytest.raises(GitError) as e:
        gbwrite.update_input(s.work, ["main"])
    assert e.value.status == 400


def test_update_input_validation(scene):
    s = scene

    def bad(v, status=400):
        with pytest.raises(GitError) as e:
            gbwrite.update_selected(s.work, v)
        assert e.value.status == status, e.value.msg
        return e.value.msg

    log = ArgvLog.start()
    for v in (None, "refs/heads/main", [], ["main"], ["refs/remotes/origin/main"], ["refs/tags/v1"],
              ["refs/heads/nope"], ["--force"], ["refs/heads/main~1"], [5], ["refs/heads/main", 5]):
        bad(v)
    assert "1~500" in bad(refs(*[f"b{i}" for i in range(501)]))
    assert "refs/heads/" in bad(["main"])
    assert not [a for a in log if sub_of(a)[0] == "fetch"]                 # 입력이 틀리면 가져오지도 않는다
    # 중복은 하나로
    res = gbwrite.update_selected(s.work, refs("side", "side"))
    assert [r["name"] for r in res["results"]] == ["side"]
    # 진행 중 표지 — 409
    lock = git(s.env, s.work, "rev-parse", "--path-format=absolute", "--git-path", "index.lock")
    open(lock, "w").close()
    try:
        assert "index.lock" in bad(refs("side"), 409)
    finally:
        os.remove(lock)
