"""gbwrite push — 계획(미리보기)과 실행. 강제 없음, 이름 다른 upstream 은 같은 이름 원격 브랜치로."""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)

import gbwrite  # noqa: E402
from gbfixture import ArgvLog, commit_file, git, remote_sha, scene  # noqa: E402,F401
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)
from gbgit import GitError  # noqa: E402


def subjects(plan) -> list[str]:
    return [c["subject"] for c in plan["commits"]]


def push_rows(log) -> list[list[str]]:
    return [a[3:] for a in log if a[3:4] == ["push"]]


def raises(status, fn, *args):
    with pytest.raises(GitError) as e:
        fn(*args)
    assert e.value.status == status, e.value.msg
    return e.value


def test_push_ok_and_expect_mismatch_409(scene):
    s = scene
    log = ArgvLog.start()
    old = git(s.env, s.work, "rev-parse", "HEAD")
    sha = commit_file(s.env, s.work, "p.txt", "to push")
    plan = gbwrite.push_plan(s.work, "refs/heads/main")
    assert plan["branch"] == "refs/heads/main" and plan["sha"] == sha
    assert plan["remote"] == "origin" and plan["upstream"] == "origin/main"
    assert plan["pushTo"] == "origin/main" and plan["target"] == "refs/heads/main"
    assert plan["newUpstream"] is False and plan["nameMismatch"] is False
    assert plan["newRemoteBranch"] is False and plan["upstreamGone"] is False
    assert plan["ahead"] == 1 and plan["behind"] == 0 and subjects(plan) == ["to push"]
    assert plan["canPush"] is True and plan["reason"] is None and plan["busy"] is None
    e = raises(409, gbwrite.push, s.work, "refs/heads/main", old)
    assert e.msg == "미리보기 뒤에 브랜치가 바뀜 — 다시 미리보기 하세요" and e.extra["current"] == sha
    assert remote_sha(s, "refs/heads/main") == old
    r = gbwrite.push(s.work, "refs/heads/main", sha)
    assert r["ok"] is True and r["rejected"] is False
    assert r["pushTo"] == "origin/main" and r["newUpstream"] is False and r["nameMismatch"] is False
    assert remote_sha(s, "refs/heads/main") == sha
    assert push_rows(log) == [["push", "--end-of-options", "origin", "refs/heads/main:refs/heads/main"]]
    # 다시 미리보기 — 보낼 것이 없다
    again = gbwrite.push_plan(s.work, "refs/heads/main")
    assert again["ahead"] == 0 and again["canPush"] is False and again["reason"] == "보낼 커밋이 없음"
    raises(409, gbwrite.push, s.work, "refs/heads/main", sha)
    ArgvLog.assert_no_force(log)


def test_push_non_ff_rejected_not_forced(scene):
    s = scene
    log = ArgvLog.start()
    theirs = commit_file(s.env, s.seed, "s.txt", "remote ahead")
    git(s.env, s.seed, "push", "-q", "origin", "main")
    mine = commit_file(s.env, s.work, "w.txt", "mine")
    plan = gbwrite.push_plan(s.work, "refs/heads/main")
    assert plan["behind"] == 0 and plan["canPush"] is True      # 가져오기 전이라 모른다
    r = gbwrite.push(s.work, "refs/heads/main", mine)
    assert r["ok"] is False and r["rejected"] is True
    assert any(w in r["output"] for w in ("rejected", "non-fast-forward", "fetch first"))
    assert remote_sha(s, "refs/heads/main") == theirs
    gbwrite.fetch(s.work)
    plan = gbwrite.push_plan(s.work, "refs/heads/main")
    assert plan["behind"] == 1 and plan["canPush"] is False
    assert plan["reason"] == ("원격(origin/main)에 내게 없는 커밋 1개 — 먼저 가져와서 머지하세요"
                              "(강제 push 는 하지 않음)")
    e = raises(409, gbwrite.push, s.work, "refs/heads/main", mine)
    assert e.msg == plan["reason"]
    assert remote_sha(s, "refs/heads/main") == theirs
    ArgvLog.assert_no_force(log)


def test_push_new_upstream(scene):
    s = scene
    log = ArgvLog.start()
    git(s.env, s.work, "checkout", "-q", "-b", "newb")
    sha = commit_file(s.env, s.work, "n.txt", "new branch")
    plan = gbwrite.push_plan(s.work, "refs/heads/newb")
    assert plan["newUpstream"] is True and plan["upstream"] is None
    assert plan["newRemoteBranch"] is True and plan["nameMismatch"] is False
    assert plan["remote"] == "origin" and plan["pushTo"] == "origin/newb"
    assert plan["target"] == "refs/heads/newb" and plan["canPush"] is True
    assert subjects(plan) == ["new branch"] and plan["ahead"] == 1
    r = gbwrite.push(s.work, "refs/heads/newb", sha)
    assert r["ok"] is True and r["newUpstream"] is True and r["pushTo"] == "origin/newb"
    assert remote_sha(s, "refs/heads/newb") == sha
    assert git(s.env, s.work, "rev-parse", "--abbrev-ref", "newb@{upstream}") == "origin/newb"
    assert push_rows(log) == [["push", "--set-upstream", "--end-of-options", "origin",
                               "refs/heads/newb:refs/heads/newb"]]
    ArgvLog.assert_no_force(log)


def test_push_name_mismatch_same_name_remote(scene):
    s = scene
    log = ArgvLog.start()
    feature = remote_sha(s, "refs/heads/feature")
    git(s.env, s.work, "checkout", "-q", "-b", "myfeat", "origin/feature")
    sha = commit_file(s.env, s.work, "m.txt", "my feat")
    plan = gbwrite.push_plan(s.work, "refs/heads/myfeat")
    assert plan["nameMismatch"] is True and plan["newUpstream"] is False
    assert plan["newRemoteBranch"] is True and plan["existingRemoteBranch"] is False
    assert plan["upstream"] == "origin/feature" and plan["pushTo"] == "origin/myfeat"
    assert plan["target"] == "refs/heads/myfeat" and plan["canPush"] is True
    assert plan["note"] == ("upstream(origin/feature)과 이름이 달라 같은 이름 origin/myfeat 로 보냅니다"
                            " — 새 원격 브랜치를 만듭니다. upstream 설정은 그대로 둡니다.")
    assert subjects(plan) == ["my feat"]
    r = gbwrite.push(s.work, "refs/heads/myfeat", sha)
    assert r["ok"] is True and r["nameMismatch"] is True and r["pushTo"] == "origin/myfeat"
    assert remote_sha(s, "refs/heads/feature") == feature
    assert remote_sha(s, "refs/heads/myfeat") == sha
    assert git(s.env, s.work, "rev-parse", "--abbrev-ref", "myfeat@{upstream}") == "origin/feature"
    rows = push_rows(log)
    assert rows == [["push", "--end-of-options", "origin", "refs/heads/myfeat:refs/heads/myfeat"]]
    assert not [a for row in rows for a in row if a in ("--set-upstream", "-u")]
    # 두 번째 커밋 — 같은 이름 원격 브랜치가 생겼으니 빨리감기 push
    sha2 = commit_file(s.env, s.work, "m.txt", "my feat 2")
    plan = gbwrite.push_plan(s.work, "refs/heads/myfeat")
    assert plan["existingRemoteBranch"] is True and plan["newRemoteBranch"] is False
    assert plan["ahead"] == 1 and plan["behind"] == 0 and plan["canPush"] is True
    assert plan["note"] == ("upstream(origin/feature)과 이름이 달라 같은 이름 origin/myfeat 로 보냅니다"
                            " — upstream 설정은 그대로 둡니다.")
    assert gbwrite.push(s.work, "refs/heads/myfeat", sha2)["ok"] is True
    assert remote_sha(s, "refs/heads/myfeat") == sha2
    assert remote_sha(s, "refs/heads/feature") == feature
    assert git(s.env, s.work, "rev-parse", "--abbrev-ref", "myfeat@{upstream}") == "origin/feature"
    ArgvLog.assert_no_force(log)


def test_push_name_mismatch_remote_ahead_blocked(scene):
    s = scene
    log = ArgvLog.start()
    git(s.env, s.seed, "checkout", "-q", "-b", "myfeat", "feature")
    theirs = commit_file(s.env, s.seed, "o.txt", "other myfeat")
    git(s.env, s.seed, "push", "-q", "origin", "myfeat")
    git(s.env, s.seed, "checkout", "-q", "main")
    gbwrite.fetch(s.work)
    git(s.env, s.work, "checkout", "-q", "-b", "myfeat", "origin/feature")
    sha = git(s.env, s.work, "rev-parse", "HEAD")
    plan = gbwrite.push_plan(s.work, "refs/heads/myfeat")
    assert plan["nameMismatch"] is True and plan["existingRemoteBranch"] is True
    assert plan["behind"] == 1 and plan["canPush"] is False
    assert plan["reason"] == ("원격(origin/myfeat)에 내게 없는 커밋 1개 — 먼저 가져와서 머지하세요"
                              "(강제 push 는 하지 않음)")
    raises(409, gbwrite.push, s.work, "refs/heads/myfeat", sha)
    assert remote_sha(s, "refs/heads/myfeat") == theirs
    assert not push_rows(log)
    ArgvLog.assert_no_force(log)


def test_push_no_origin_409(scene):
    s = scene
    log = ArgvLog.start()
    git(s.env, s.work, "remote", "rename", "origin", "up")
    git(s.env, s.work, "checkout", "-q", "-b", "newb")
    sha = commit_file(s.env, s.work, "n.txt", "new")
    plan = gbwrite.push_plan(s.work, "refs/heads/newb")
    assert plan["newUpstream"] is True and plan["canPush"] is False
    assert plan["reason"] == "origin 원격이 없음 — 새 원격 브랜치를 만들 수 없음"
    e = raises(409, gbwrite.push, s.work, "refs/heads/newb", sha)
    assert e.msg == plan["reason"]
    assert remote_sha(s, "refs/heads/newb") == ""
    assert not push_rows(log)
    ArgvLog.assert_no_force(log)


def test_push_upstream_not_remote_and_gone(scene):
    s = scene
    # 로컬 upstream(`--track main`) — 원격 브랜치가 아니다
    git(s.env, s.work, "branch", "-q", "--track", "localup", "main")
    plan = gbwrite.push_plan(s.work, "refs/heads/localup")
    assert plan["canPush"] is False
    assert plan["reason"] == "upstream 이 원격 브랜치가 아님 — 이 도구로 push 할 수 없음"
    # upstream 이 원격에서 지워지고 추적 ref 도 없다 → 다시 만든다
    git(s.env, s.remote, "branch", "-q", "-D", "side")
    git(s.env, s.work, "update-ref", "-d", "refs/remotes/origin/side")
    plan = gbwrite.push_plan(s.work, "refs/heads/side")
    assert plan["upstreamGone"] is True and plan["canPush"] is True
    assert plan["pushTo"] == "origin/side" and plan["target"] == "refs/heads/side"
    assert subjects(plan) == ["side"] and plan["ahead"] == 1      # 원격 어디서도 닿지 않는 커밋
    side = git(s.env, s.work, "rev-parse", "refs/heads/side")
    assert gbwrite.push(s.work, "refs/heads/side", side)["ok"] is True
    assert remote_sha(s, "refs/heads/side") == side


def test_push_busy_blocks(scene):
    s = scene
    sha = commit_file(s.env, s.work, "b.txt", "busy")
    lock = s.work / ".git" / "index.lock"
    lock.write_text("")
    try:
        plan = gbwrite.push_plan(s.work, "refs/heads/main")
        assert plan["busy"] == "index.lock 이 있음(다른 git 작업 중)"
        assert plan["canPush"] is False and plan["reason"] == "쓰기 거부: index.lock 이 있음(다른 git 작업 중)"
        e = raises(409, gbwrite.push, s.work, "refs/heads/main", sha)
        assert e.msg.startswith("쓰기 거부: ")
    finally:
        lock.unlink()


def test_push_input_injection(scene):
    s = scene
    log = ArgvLog.start()
    before = git(s.env, s.remote, "for-each-ref")
    sha = git(s.env, s.work, "rev-parse", "HEAD")
    for bad in ("--force", "-f", "+refs/heads/main", "refs/heads/main:refs/heads/x",
                "refs/remotes/origin/main", "refs/tags/v1", "refs/heads/../main", "--upload-pack=x", "main",
                "refs/heads/nope", "refs/heads/main~1", "refs/heads/ma*", "refs/heads/-x", "refs/heads/",
                "", None, 5):
        for fn, args in ((gbwrite.push_plan, (s.work, bad)), (gbwrite.push, (s.work, bad, sha))):
            with pytest.raises(GitError) as e:
                fn(*args)
            assert e.value.status in (400, 404), (bad, e.value.status, e.value.msg)
    e = raises(400, gbwrite.push_plan, s.work, "main")
    assert e.msg == "로컬 브랜치 전체 이름(refs/heads/…)만 받음"
    e = raises(404, gbwrite.push_plan, s.work, "refs/heads/nope")
    assert e.msg == "로컬 브랜치 없음: nope"
    e = raises(400, gbwrite.push_plan, s.work, "refs/heads/main:refs/heads/x")
    assert e.msg == "branch 이름이 잘못됨"
    for bad_sha in (None, "", "abc", sha[:39], sha.upper(), "--force", 5, sha + "\n"):
        e = raises(400, gbwrite.push, s.work, "refs/heads/main", bad_sha)
        assert e.msg == "expectSha 가 필요함"
    assert git(s.env, s.remote, "for-each-ref") == before
    assert not push_rows(log)
    ArgvLog.assert_no_force(log)


def test_push_unicode_slash_branch(scene):
    s = scene
    log = ArgvLog.start()
    git(s.env, s.work, "checkout", "-q", "-b", "feat/한글")
    sha = commit_file(s.env, s.work, "u.txt", "한글 커밋")
    plan = gbwrite.push_plan(s.work, "refs/heads/feat/한글")
    assert plan["newUpstream"] is True and plan["pushTo"] == "origin/feat/한글"
    assert plan["target"] == "refs/heads/feat/한글" and plan["canPush"] is True
    assert subjects(plan) == ["한글 커밋"]
    r = gbwrite.push(s.work, "refs/heads/feat/한글", sha)
    assert r["ok"] is True and r["pushTo"] == "origin/feat/한글"
    assert remote_sha(s, "refs/heads/feat/한글") == sha
    rows = push_rows(log)
    assert len(rows) == 1 and "refs/heads/feat/한글:refs/heads/feat/한글" in rows[0]
    ArgvLog.assert_no_force(log)


def test_ls_remote_heads(scene):
    s = scene
    log = ArgvLog.start()
    heads = gbwrite.ls_remote_heads(s.work, "origin")
    assert heads == {"refs/heads/main", "refs/heads/feature", "refs/heads/side", "refs/heads/conflict"}
    rows = [a[3:] for a in log if a[3:4] == ["ls-remote"]]
    assert rows == [["ls-remote", "--heads", "--end-of-options", "origin"]]
    git(s.env, s.work, "remote", "add", "gone", str(s.tmp / "없는곳.git"))
    assert gbwrite.ls_remote_heads(s.work, "gone") is None
    with pytest.raises(GitError) as e:
        gbwrite.ls_remote_heads(s.work, "--upload-pack=x")
    assert e.value.status == 400
    with pytest.raises(GitError) as e:
        gbwrite.ls_remote_heads(s.work, "nope")
    assert e.value.status == 400 and e.value.msg == "없는 원격: nope"
