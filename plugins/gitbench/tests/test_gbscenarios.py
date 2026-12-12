"""요청 7절 Git 합격 시나리오 — 시나리오마다 함수 하나(임시 저장소 + 로컬 bare 원격)."""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)

import gbgit  # noqa: E402
import gbwrite  # noqa: E402
from gbfixture import (ArgvLog, check_log, commit_file, git, prepare_update_mix, remote_sha,  # noqa: E402,F401
                       scene, sub_of)
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)
from gbgit import GitError  # noqa: E402


def test_scenario_2_push(scene):
    s = scene
    log = ArgvLog.start()
    main = "refs/heads/main"

    # (a) 성공
    sha = commit_file(s.env, s.work, "p.txt", "to push")
    plan = gbwrite.push_plan(s.work, main)
    assert plan["canPush"] is True and plan["upstream"] == "origin/main" and plan["behind"] == 0
    assert [c["subject"] for c in plan["commits"]] == ["to push"]
    r = gbwrite.push(s.work, main, plan["sha"])
    assert r["ok"] is True and remote_sha(s, main) == sha

    # (b) 원격이 앞섬 — 가져오기 전엔 모르고 git 이 거절, 가져온 뒤엔 미리보기가 막는다
    git(s.env, s.seed, "pull", "-q", "--ff-only", "origin", "main")
    theirs = commit_file(s.env, s.seed, "s.txt", "remote ahead")
    git(s.env, s.seed, "push", "-q", "origin", "main")
    mine = commit_file(s.env, s.work, "w.txt", "mine")
    plan = gbwrite.push_plan(s.work, main)
    assert plan["behind"] == 0
    r = gbwrite.push(s.work, main, mine)
    assert r["ok"] is False and r["rejected"] is True
    assert any(w in r["output"] for w in ("rejected", "non-fast-forward", "fetch first"))
    assert remote_sha(s, main) == theirs
    gbwrite.fetch(s.work)
    plan = gbwrite.push_plan(s.work, main)
    assert plan["behind"] == 1 and plan["canPush"] is False
    with pytest.raises(GitError) as e:
        gbwrite.push(s.work, main, mine)
    assert e.value.status == 409 and remote_sha(s, main) == theirs

    # (c) 이름 다른 upstream — 같은 이름 원격 브랜치로, upstream 설정은 그대로
    feature = remote_sha(s, "refs/heads/feature")
    git(s.env, s.work, "checkout", "-q", "-b", "myfeat", "origin/feature")
    mf = commit_file(s.env, s.work, "m.txt", "my feat")
    plan = gbwrite.push_plan(s.work, "refs/heads/myfeat")
    assert plan["nameMismatch"] is True and plan["pushTo"] == "origin/myfeat"
    assert plan["newRemoteBranch"] is True and plan["newUpstream"] is False and plan["canPush"] is True
    assert plan["note"] == ("upstream(origin/feature)과 이름이 달라 같은 이름 origin/myfeat 로 보냅니다"
                            " — 새 원격 브랜치를 만듭니다. upstream 설정은 그대로 둡니다.")
    before = len(log)
    assert gbwrite.push(s.work, "refs/heads/myfeat", mf)["ok"] is True
    assert remote_sha(s, "refs/heads/feature") == feature and remote_sha(s, "refs/heads/myfeat") == mf
    assert git(s.env, s.work, "rev-parse", "--abbrev-ref", "myfeat@{upstream}") == "origin/feature"
    pushed = [a[3:] for a in log[before:] if a[3:4] == ["push"]]
    assert len(pushed) == 1 and "refs/heads/myfeat:refs/heads/myfeat" in pushed[0]
    assert "--set-upstream" not in pushed[0] and "-u" not in pushed[0]
    mf2 = commit_file(s.env, s.work, "m.txt", "my feat 2")
    plan = gbwrite.push_plan(s.work, "refs/heads/myfeat")
    assert plan["ahead"] == 1 and plan["behind"] == 0 and plan["canPush"] is True
    assert gbwrite.push(s.work, "refs/heads/myfeat", mf2)["ok"] is True
    assert remote_sha(s, "refs/heads/myfeat") == mf2

    # (d) 미리보기 뒤 바뀜 — 다른 sha 로 실행하면 409, 원격 그대로
    commit_file(s.env, s.work, "m.txt", "my feat 3")
    with pytest.raises(GitError) as e:
        gbwrite.push(s.work, "refs/heads/myfeat", mf2)
    assert e.value.status == 409 and "다시 미리보기" in e.value.msg
    assert remote_sha(s, "refs/heads/myfeat") == mf2

    ArgvLog.assert_no_force(log)


def _merges_have_no_autostash(log) -> None:
    for argv in ArgvLog.merges(log):
        assert "--no-autostash" in argv, argv


def test_scenario_1_tree_same_name_tag_branch(scene):
    s = scene
    log = ArgvLog.start()
    init = git(s.env, s.work, "rev-parse", "refs/tags/v0")
    git(s.env, s.work, "tag", "feature", init)                    # 브랜치와 같은 이름의 태그
    feature = git(s.env, s.work, "rev-parse", "refs/heads/feature")

    t = gbgit.refs(s.work)
    local = {b["name"]: b for b in t["local"]}
    assert {"main", "feature"} <= set(local) and local["main"]["upstream"] == "origin/main"
    names = [r["name"] for r in t["remote"]]
    assert {"origin/main", "origin/feature"} <= set(names) and "origin/HEAD" not in names
    assert [x["name"] for x in t["tags"] if x["name"] in ("v1", "v0")] == ["v1", "v0"]
    tags = {x["name"]: x for x in t["tags"]}
    assert tags["v1"]["sha"] == git(s.env, s.work, "rev-parse", "refs/tags/v1^{commit}")
    assert tags["feature"]["sha"] == init

    assert gbgit.log(s.work, ref="refs/tags/feature")[0]["subject"] == "init"
    cmp = gbgit.log(s.work, ref="refs/heads/feature", not_="refs/heads/main")
    assert [c["subject"] for c in cmp] == ["feature two", "feature one"]

    p = gbwrite.merge_preview(s.work, "refs/heads/feature")
    assert p["fromSha"] == feature and p["fromRef"] == "refs/heads/feature" and p["fastForward"] is True
    r = gbwrite.merge(s.work, "refs/heads/feature", p["into"], p["head"], p["fromSha"])
    assert r["ok"] is True and git(s.env, s.work, "rev-parse", "HEAD") == feature
    ArgvLog.assert_no_force(log)
    _merges_have_no_autostash(log)


def test_scenario_3_merge(scene):
    s = scene
    log = ArgvLog.start()

    def head() -> str:
        return git(s.env, s.work, "rev-parse", "HEAD")

    def clean() -> bool:
        mh = git(s.env, s.work, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD")
        return git(s.env, s.work, "status", "--porcelain") == "" and not os.path.exists(mh)

    # (a) 빨리감기
    feature = git(s.env, s.work, "rev-parse", "refs/heads/feature")
    p = gbwrite.merge_preview(s.work, "refs/heads/feature")
    assert p["fastForward"] is True and p["canMerge"] is True
    assert [c["subject"] for c in p["commits"]] == ["feature two", "feature one"]
    assert [f["path"] for f in p["files"]] == ["feat.txt"]
    r = gbwrite.merge(s.work, "refs/heads/feature", "main", p["head"], p["fromSha"])
    assert r["ok"] is True and r["fastForward"] is True and r["newHead"] == feature

    # (b) 원격 브랜치에서 머지 커밋
    p = gbwrite.merge_preview(s.work, "refs/remotes/origin/side")
    assert p["fastForward"] is False and p["canMerge"] is True
    r = gbwrite.merge(s.work, "refs/remotes/origin/side", "main", p["head"], p["fromSha"])
    assert r["ok"] is True and r["fastForward"] is False
    assert len(git(s.env, s.work, "rev-list", "--parents", "-n1", "HEAD").split()) == 3
    assert git(s.env, s.work, "log", "-1", "--format=%s") == "Merge remote-tracking branch 'origin/side' into main"
    assert clean()

    # (c) 충돌 예상 — 미리보기가 막고 작업 트리는 그대로
    before = head()
    p = gbwrite.merge_preview(s.work, "refs/heads/conflict")
    assert p["conflicts"] == ["f.txt"] and p["canMerge"] is False and "충돌" in p["reason"]
    assert head() == before and clean()

    # (d) 미리보기 없이 실행 — 충돌이 나면 자동 취소
    conflict = git(s.env, s.work, "rev-parse", "refs/heads/conflict")
    r = gbwrite.merge(s.work, "refs/heads/conflict", "main", before, conflict)
    assert r["ok"] is False and r["aborted"] is True and r["failure"] == "conflict"
    assert r["conflicts"] == ["f.txt"] and "CONFLICT" in r["output"]
    assert head() == before and clean()

    ArgvLog.assert_no_force(log)
    _merges_have_no_autostash(log)


def test_scenario_4_pull(scene):
    s = scene
    log = ArgvLog.start()

    def head() -> str:
        return git(s.env, s.work, "rev-parse", "HEAD")

    def remote_commit(name: str, msg: str) -> str:
        sha = commit_file(s.env, s.seed, name, msg)
        git(s.env, s.seed, "push", "-q", "origin", "main")
        git(s.env, s.work, "fetch", "-q", "origin")
        return sha

    # (a) 빨리감기 + 겹치지 않는 커밋 안 한 변경 — 변경은 그대로 두고 진행
    nf = remote_commit("nf.txt", "remote nf")
    (s.work / "f.txt").write_text("mine\n")
    p = gbwrite.pull_preview(s.work)
    assert p["dirty"] == ["f.txt"] and p["ffAllowedDirty"] is True and p["overlap"] == [] and p["canMerge"] is True
    r = gbwrite.pull(s.work, p["into"], p["head"], p["fromSha"])
    assert r["ok"] is True and head() == nf and (s.work / "f.txt").read_text() == "mine\n"

    # (b) 겹침 — 원격도 f.txt 를 바꿈: 미리보기가 막고 실행도 409, 파일 그대로
    remote_commit("f.txt", "remote f")
    p = gbwrite.pull_preview(s.work)
    assert p["overlap"] == ["f.txt"] and p["canMerge"] is False and "겹" in p["reason"]
    with pytest.raises(GitError) as e:
        gbwrite.pull(s.work, p["into"], p["head"], p["fromSha"])
    assert e.value.status == 409 and "겹" in e.value.msg
    assert head() == nf and (s.work / "f.txt").read_text() == "mine\n"

    # (c) 갈라짐 + 커밋 안 한 변경 — 머지 커밋이 필요하니 막는다
    git(s.env, s.work, "checkout", "-q", "--", "f.txt")
    commit_file(s.env, s.work, "local.txt", "local")
    remote_commit("nf.txt", "remote nf 2")
    (s.work / "f.txt").write_text("mine again\n")
    local = head()
    p = gbwrite.pull_preview(s.work)
    assert p["fastForward"] is False and p["ffAllowedDirty"] is False and p["canMerge"] is False
    with pytest.raises(GitError) as e:
        gbwrite.pull(s.work, p["into"], p["head"], p["fromSha"])
    assert e.value.status == 409
    assert head() == local and (s.work / "f.txt").read_text() == "mine again\n"

    ArgvLog.assert_no_force(log)
    ArgvLog.assert_no_update_ref(log)
    _merges_have_no_autostash(log)


def test_scenario_5_update_selected(scene):
    s = scene
    names = prepare_update_mix(s)
    before = {n: git(s.env, s.work, "rev-parse", "refs/heads/" + n) for n in names}
    log = ArgvLog.start()
    res = gbwrite.update_selected(s.work, ["refs/heads/" + n for n in names])
    r = {x["name"]: x for x in res["results"]}
    assert {n: r[n]["status"] for n in names} == {
        "feature": "updated", "side": "up-to-date", "conflict": "ahead", "dv": "diverged",
        "nou": "skipped", "localup": "skipped", "wtf": "skipped", "main": "updated"}
    feature = git(s.env, s.work, "rev-parse", "refs/heads/feature")
    assert r["feature"]["oldSha"] == before["feature"] and r["feature"]["newSha"] == feature
    assert r["feature"]["count"] == 1
    assert git(s.env, s.work, "reflog", "show", "-n1", "--format=%gs", "refs/heads/feature").startswith(
        "gitbench: update selected feature")
    assert "upstream" in r["nou"]["reason"] and "로컬" in r["localup"]["reason"]
    assert "작업 폴더" in r["wtf"]["reason"] and "Pull" in r["dv"]["reason"]
    for n in ("wtf", "conflict"):
        assert git(s.env, s.work, "rev-parse", "refs/heads/" + n) == before[n]
    assert git(s.env, s.work, "rev-parse", "HEAD") == r["main"]["newSha"] != before["main"]
    assert (s.work / "mr.txt").exists() and git(s.env, s.work, "status", "--porcelain") == ""
    fetches = [sub_of(a)[1] for a in log if sub_of(a)[0] == "fetch"]
    assert any(a[-2:] == [".", "refs/remotes/origin/feature:refs/heads/feature"] for a in fetches)
    assert all("--ff-only" in a for a in ArgvLog.merges(log)) and ArgvLog.merges(log)
    check_log(log)


def test_scenario_6_autostash(scene):
    s = scene
    git(s.env, s.work, "config", "merge.autoStash", "true")

    def remote_main(name: str, msg: str) -> str:
        sha = commit_file(s.env, s.seed, name, msg)
        git(s.env, s.seed, "push", "-q", "origin", "main")
        return sha

    def staged() -> str:
        return git(s.env, s.work, "diff", "--cached", "--name-only")

    log = ArgvLog.start()
    # 겹치는 staged 변경 — 건너뛰고, stash 도 없이 그대로
    remote_main("f.txt", "remote f")
    start = git(s.env, s.work, "rev-parse", "HEAD")
    (s.work / "f.txt").write_text("mine\n")
    git(s.env, s.work, "add", "f.txt")
    r = gbwrite.update_selected(s.work, ["refs/heads/main"])["results"][0]
    assert r["status"] == "skipped" and "커밋 안 한 변경과 겹침" in r["reason"]
    assert git(s.env, s.work, "rev-parse", "HEAD") == start and git(s.env, s.work, "stash", "list") == ""
    assert staged() == "f.txt" and (s.work / "f.txt").read_text() == "mine\n"

    # 짝 — 겹치지 않는 staged 변경은 pull·선택 업데이트 뒤에도 staged 그대로, stash 없음
    git(s.env, s.work, "reset", "-q", "--", "f.txt")
    git(s.env, s.work, "checkout", "-q", "--", "f.txt")
    (s.work / "g.txt").write_text("staged\n")
    git(s.env, s.work, "add", "g.txt")
    r = gbwrite.update_selected(s.work, ["refs/heads/main"])["results"][0]
    assert r["status"] == "updated" and staged() == "g.txt"
    new = remote_main("nf.txt", "remote nf")
    git(s.env, s.work, "fetch", "-q", "origin")
    p = gbwrite.pull_preview(s.work)
    assert p["canMerge"] is True and p["ffAllowedDirty"] is True
    assert gbwrite.pull(s.work, p["into"], p["head"], p["fromSha"])["ok"] is True
    assert git(s.env, s.work, "rev-parse", "HEAD") == new
    assert staged() == "g.txt" and (s.work / "g.txt").read_text() == "staged\n"
    assert git(s.env, s.work, "stash", "list") == ""
    check_log(log)
