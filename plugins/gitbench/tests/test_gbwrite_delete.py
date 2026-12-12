"""작업 폴더의 병합된 로컬 브랜치 지우기(`branch -d`)·되살리기 — 이슈 #20182 판 3 Task 3.

HTTP 층(`gbpage`)으로 밟는다. 지우기 장면은 `solo_scene` — 작업 폴더 `w:solo-wt` = s.wt(현재 `wtbranch` @ main), 그 본 clone
s.work(`main` 체크아웃 — wt 에서 보면 다른 작업 폴더)이고 등록 저장소와 공통 폴더를 나누지 않는다. 등록 저장소 `r:edge` 와 그
linked worktree `w:wt`(page_scene)는 지우기 403 이다. 지운 기록은 `gbfixture._isolated_gbstore` 가 시험 `tmp_path` 로 돌린
`gbstore` 에 간다.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)

import gbstore  # noqa: E402
from gbfixture import (SOLO_KEY, ArgvLog, api_get, api_post, check_log, commit_file, git,  # noqa: E402,F401
                       page_scene, scene, sha_of, solo_scene, sub_of)
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)

W = "/gitbench/api/" + SOLO_KEY
TWIN = "/gitbench/api/w:wt"           # r:edge 의 linked worktree — 등록 저장소로 친다
R = "/gitbench/api/r:edge"
REG_403 = "등록 저장소에서는 브랜치를 지우지 않는다"
STALE = "미리보기 뒤에 브랜치가 바뀜 — 다시 미리보기 하세요"


def local_sha(s, name: str) -> str:
    """로컬 브랜치 sha(없으면 빈 글자)."""
    return git(s.env, s.wt, "rev-parse", "--verify", "--quiet", "refs/heads/" + name, check=False)


def delete_preview(branch: str, key=W):
    return api_get(f"{key}/delete-preview", branch=branch)


def delete(branch: str, sha: str, key=W):
    return api_post(f"{key}/delete-branch", {"branch": branch, "expectSha": sha})


def restore_preview(name: str, sha: str, key=W):
    return api_get(f"{key}/restore-preview", name=name, sha=sha)


def restore(name: str, sha: str, key=W):
    return api_post(f"{key}/restore-branch", {"name": name, "sha": sha})


def deleted(key=W) -> list[dict]:
    code, body = api_get(f"{key}/deleted")
    assert code == 200, body
    return body["deleted"]


def branch_rows(log) -> list[list[str]]:
    return [sub_of(a)[1] for a in log if sub_of(a)[0] == "branch"]


def test_delete_merged_ok_and_recorded(solo_scene):
    s = solo_scene
    git(s.env, s.wt, "branch", "done", "main~1")
    sha = local_sha(s, "done")
    code, p = delete_preview("refs/heads/done")
    assert code == 200, p
    assert p["canDelete"] is True and p["reason"] is None and p["busy"] is None
    assert (p["branch"], p["name"], p["sha"]) == ("refs/heads/done", "done", sha)
    assert p["current"] is False and p["worktree"] is None and p["upstream"] is None
    assert p["mergedInto"] == "wtbranch"
    assert p["registered"] is None and isinstance(p["sessions"], int)
    log = ArgvLog.start()
    code, r = delete("refs/heads/done", sha)
    assert code == 200 and r["ok"] is True and (r["name"], r["sha"]) == ("done", sha), r
    assert "hint:" not in r["output"]
    assert local_sha(s, "done") == ""
    rows = deleted()
    assert rows[0]["name"] == "done" and rows[0]["sha"] == sha and rows[0]["at"]
    assert branch_rows(log) == [["-d", "--end-of-options", "done"]]
    check_log(log)


def test_delete_unmerged_refused_leaves_no_record(solo_scene):
    s = solo_scene
    # 미리보기가 막는 것 — 어디에도 병합 안 됨
    git(s.env, s.wt, "checkout", "-q", "-b", "topic")
    commit_file(s.env, s.wt, "t.txt", "topic only")
    git(s.env, s.wt, "checkout", "-q", "wtbranch")
    topic = local_sha(s, "topic")
    code, p = delete_preview("refs/heads/topic")
    assert code == 200 and p["canDelete"] is False and p["mergedInto"] is None
    assert p["reason"] == "머지 안 된 커밋 1개 — git branch -d 가 거부한다"
    code, body = delete("refs/heads/topic", topic)
    assert code == 409 and body["error"] == p["reason"]
    # HEAD 에는 들어 있지만 upstream 에는 없음 — git 처럼 upstream 기준으로 막는다
    git(s.env, s.wt, "branch", "x", "main")
    git(s.env, s.wt, "branch", "-q", "-u", "origin/side", "x")
    x = local_sha(s, "x")
    code, p = delete_preview("refs/heads/x")
    assert code == 200 and p["canDelete"] is False and p["upstream"] == "origin/side" and p["mergedInto"] is None
    assert p["reason"] == "머지 안 된 커밋 2개 — git branch -d 가 거부한다"      # origin/side..main
    code, body = delete("refs/heads/x", x)
    assert code == 409 and body["error"] == p["reason"]
    # 미리보기·재계획 뒤 git 직전에 브랜치가 병합 안 된 커밋으로 옮겨짐 — git 이 거부해 200 ok:false
    git(s.env, s.wt, "branch", "done", "main~1")
    done = local_sha(s, "done")
    code, p = delete_preview("refs/heads/done")
    assert code == 200 and p["canDelete"] is True
    log, fired = ArgvLog.start_with(lambda sub, args: sub == "branch" and args[:1] == ["-d"],
                                    lambda: git(s.env, s.wt, "branch", "-f", "done", topic))
    code, r = delete("refs/heads/done", done)
    assert fired == [1]
    assert code == 200 and r["ok"] is False, r
    assert "not fully merged" in r["output"]
    assert not any(line.startswith("hint:") for line in r["output"].split("\n"))
    assert "branch -D" not in r["output"]
    assert local_sha(s, "topic") == topic and local_sha(s, "x") == x and local_sha(s, "done") == topic
    assert deleted() == []                                   # 먼저 적은 기록을 거부 뒤 지웠다
    check_log(log)


def test_delete_blocks_bisect_in_this_folder(solo_scene):
    s = solo_scene
    git(s.env, s.wt, "checkout", "-q", "-b", "bis", "main")
    git(s.env, s.wt, "bisect", "start", "main", "main~2")      # 가운데 커밋으로 detached, BISECT_START=bis
    code, p = delete_preview("refs/heads/bis")
    assert code == 200 and p["current"] is False and p["worktree"] is None and p["busy"] is None
    assert p["canDelete"] is False and p["reason"] == "이 작업 폴더에서 bisect 중인 브랜치라 지울 수 없다"
    code, body = delete("refs/heads/bis", p["sha"])
    assert code == 409 and body["error"] == p["reason"]
    assert local_sha(s, "bis") and deleted() == []


def test_delete_stale_expect_409(solo_scene):
    s = solo_scene
    git(s.env, s.wt, "branch", "done", "main~1")
    old = local_sha(s, "done")
    code, p = delete_preview("refs/heads/done")
    assert code == 200 and p["canDelete"] is True
    git(s.env, s.wt, "branch", "-f", "done", "main~2")      # 미리보기를 연 사이 옮겨짐
    new = local_sha(s, "done")
    code, body = delete("refs/heads/done", old)
    assert code == 409 and body["error"] == STALE and body["current"] == new
    assert local_sha(s, "done") == new and deleted() == []


def test_delete_blocks_current_and_other_worktree(solo_scene):
    s = solo_scene
    code, p = delete_preview("refs/heads/wtbranch")
    assert code == 200 and p["current"] is True and p["canDelete"] is False
    assert p["reason"] == "현재 브랜치는 지울 수 없다"
    code, body = delete("refs/heads/wtbranch", p["sha"])
    assert code == 409 and body["error"] == p["reason"]
    code, p = delete_preview("refs/heads/main")                # scene.work 가 체크아웃 중
    assert code == 200 and p["current"] is False and p["canDelete"] is False
    assert p["worktree"] == os.path.realpath(s.work)
    assert p["reason"] == f"다른 작업 폴더({os.path.realpath(s.work)})에서 체크아웃 중이라 지울 수 없다"
    code, body = delete("refs/heads/main", p["sha"])
    assert code == 409 and body["error"] == p["reason"]
    # 진행 중 표지가 가장 먼저 막는다
    git(s.env, s.wt, "branch", "done", "main~1")
    mh = git(s.env, s.wt, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD")
    with open(mh, "w") as f:
        f.write(local_sha(s, "done") + "\n")
    code, p = delete_preview("refs/heads/done")
    assert code == 200 and p["canDelete"] is False and p["busy"] == "머지가 진행 중"
    assert p["reason"] == "쓰기 거부: 머지가 진행 중"
    code, body = delete("refs/heads/done", p["sha"])
    assert code == 409 and body["error"] == p["reason"]
    os.unlink(mh)
    assert local_sha(s, "wtbranch") and local_sha(s, "main") and local_sha(s, "done")
    assert deleted() == []


def test_delete_input_injection(solo_scene):
    s = solo_scene
    main = local_sha(s, "main")
    tags = git(s.env, s.wt, "tag", "--list")
    log = ArgvLog.start()
    for bad in ("-D", "--force", "refs/heads/../main", "main", "refs/remotes/origin/main", "refs/tags/v1",
                "refs/heads/nope"):
        code, body = delete_preview(bad)
        assert code in (400, 404) and body["error"], bad
        code, body = delete(bad, main)
        assert code in (400, 404) and body["error"], bad
    for bad_sha in ("", "HEAD", "abc"):
        git(s.env, s.wt, "branch", "-f", "done", "main~1")
        code, body = delete("refs/heads/done", bad_sha)
        assert code == 400 and body["error"], bad_sha
    assert local_sha(s, "main") == main and git(s.env, s.wt, "tag", "--list") == tags
    assert local_sha(s, "done") and deleted() == []
    assert not [r for r in branch_rows(log) if "-d" in r]
    check_log(log)


def test_restore_ok_no_upstream(solo_scene):
    s = solo_scene
    git(s.env, s.wt, "branch", "-q", "--track", "keep", "origin/side")
    sha = local_sha(s, "keep")
    code, r = delete("refs/heads/keep", sha)
    assert code == 200 and r["ok"] is True, r
    assert local_sha(s, "keep") == ""
    code, p = restore_preview("keep", sha)
    assert code == 200, p
    assert p == {**p, "name": "keep", "sha": sha, "recorded": True, "exists": False, "present": True,
                 "canRestore": True, "reason": None, "registered": None}
    log = ArgvLog.start()
    code, r = restore("keep", sha)
    assert code == 200 and r["ok"] is True and (r["name"], r["sha"]) == ("keep", sha), r
    assert local_sha(s, "keep") == sha
    assert git(s.env, s.wt, "config", "--get", "branch.keep.remote", check=False) == ""
    assert git(s.env, s.wt, "config", "--get", "branch.keep.merge", check=False) == ""
    assert branch_rows(log) == [["--end-of-options", "keep", sha]]
    assert deleted() == []
    check_log(log)


def test_restore_blocked_when_name_exists_or_sha_gone(solo_scene):
    s = solo_scene
    git(s.env, s.wt, "branch", "done", "main~1")
    old = local_sha(s, "done")
    code, r = delete("refs/heads/done", old)
    assert code == 200 and r["ok"] is True
    git(s.env, s.wt, "branch", "done", "main")                  # 같은 이름을 새로 만들었다
    now = local_sha(s, "done")
    code, p = restore_preview("done", old)
    assert code == 200 and p["exists"] is True and p["present"] is True and p["canRestore"] is False
    assert p["reason"] == "같은 이름의 브랜치가 이미 있다"
    code, body = restore("done", old)
    assert code == 409 and body["error"] == p["reason"]
    assert local_sha(s, "done") == now
    assert [(d["name"], d["sha"]) for d in deleted()] == [("done", old)]
    # 지운 기록에 없는 (이름, sha) 짝은 있는 커밋이어도 막는다
    main = local_sha(s, "main")
    for name, sha in (("fresh", main), ("done", main)):        # 이름이 기록에 있어도 sha 가 다르면 없는 짝
        code, p = restore_preview(name, sha)
        assert code == 200 and p["recorded"] is False and p["canRestore"] is False, (name, p)
        assert p["reason"] == "지운 기록에 없는 브랜치다"
        code, body = restore(name, sha)
        assert code == 409 and body["error"] == "지운 기록에 없는 브랜치다"
    assert local_sha(s, "fresh") == "" and local_sha(s, "done") == now
    # gc 로 사라진 sha — 기록에 가짜 40자 sha 를 넣어 흉내
    ghost = "1234" * 10
    gbstore.add_deleted(SOLO_KEY, "ghost", ghost)
    code, p = restore_preview("ghost", ghost)
    assert code == 200 and p["exists"] is False and p["present"] is False and p["canRestore"] is False
    assert p["reason"] == "그 커밋이 저장소에 없다(gc 로 지워졌을 수 있다)"
    code, body = restore("ghost", ghost)
    assert code == 409 and body["error"] == p["reason"]
    assert local_sha(s, "ghost") == ""
    assert ("ghost", ghost) in [(d["name"], d["sha"]) for d in deleted()]
    # 잘못된 입력은 400
    for name, sha in (("-x", old), ("a..b", old), ("a b", old), ("", old), ("ok", "xyz"), ("ok", old[:12]),
                      ("ok", ""), ("ok", old + "\n")):
        code, body = restore_preview(name, sha)
        assert code == 400 and body["error"], (name, sha)
        code, body = restore(name, sha)
        assert code == 400 and body["error"], (name, sha)
    assert local_sha(s, "ok") == ""


def test_registered_repo_403(page_scene):
    s = page_scene
    side = sha_of(s, "refs/heads/side")
    gbstore.add_deleted("r:edge", "side", side)                 # 기록이 있어도 등록 저장소는 보이지 않는다
    for code, body in (delete_preview("refs/heads/side", key=R),
                       delete("refs/heads/side", side, key=R),
                       restore_preview("x", side, key=R),
                       restore("x", side, key=R)):
        assert code == 403 and body["error"] == REG_403, body
    assert api_get(f"{R}/deleted") == (200, {"deleted": []})
    assert sha_of(s, "refs/heads/side") == side
    assert git(s.env, s.work, "rev-parse", "--verify", "--quiet", "refs/heads/x", check=False) == ""


def test_registered_worktree_is_registered_for_delete(page_scene):
    """`w:wt` 는 작업 폴더 키지만 `r:edge` 의 linked worktree 라 브랜치 ref 를 함께 쓴다 — 지우기·되살리기 403, 브랜치 그대로,
    지운 기록은 빈 목록, 목록 행은 `sharesWith` 로 그 등록 저장소를 가리킨다(화면이 입구를 그리지 않는다)."""
    s = page_scene
    git(s.env, s.wt, "branch", "done", "main~1")
    done = local_sha(s, "done")
    gbstore.add_deleted("w:wt", "gone", done)                   # 기록이 있어도 보이지 않는다
    log = ArgvLog.start()
    for code, body in (delete_preview("refs/heads/done", key=TWIN),
                       delete("refs/heads/done", done, key=TWIN),
                       restore_preview("gone", done, key=TWIN),
                       restore("gone", done, key=TWIN)):
        assert code == 403 and body["error"] == REG_403, body
    assert api_get(f"{TWIN}/deleted") == (200, {"deleted": []})
    assert local_sha(s, "done") == done and sha_of(s, "refs/heads/done") == done      # r:edge 에서도 그대로
    assert local_sha(s, "gone") == ""
    assert branch_rows(log) == []
    code, rows = api_get("/gitbench/api/repos")
    by = {r["key"]: r for r in rows}
    assert code == 200 and by["w:wt"]["sharesWith"] == "r:edge" and by["r:edge"]["sharesWith"] is None


def test_non_shared_work_folder_still_deletes(solo_scene):
    """두 상태 — 등록 저장소와 공통 폴더를 나누지 않는 작업 폴더는 그대로 지운다. 목록 행의 `sharesWith` 는 None."""
    s = solo_scene
    git(s.env, s.wt, "branch", "done", "main~1")
    sha = local_sha(s, "done")
    code, rows = api_get("/gitbench/api/repos")
    by = {r["key"]: r for r in rows}
    assert by[SOLO_KEY]["sharesWith"] is None and by["w:solo"]["sharesWith"] is None
    code, r = delete("refs/heads/done", sha)
    assert code == 200 and r["ok"] is True and local_sha(s, "done") == ""
    assert [d["name"] for d in deleted()] == ["done"]


def test_no_hints_drops_force_advice_any_git_version():
    """`hint:` 머리가 붙은 권고(요즘 git)도, 머리 없이 붙은 권고(옛 git)도 뺀다 — git 판과 상관없이 화면에 `-D` 가 안 나온다."""
    import gbwrite
    new = ("error: the branch 'x' is not fully merged\n"
           "hint: If you are sure you want to delete it, run 'git branch -D x'\n"
           "hint: Disable this message with \"git config set advice.forceDeleteBranch false\"")
    old = ("error: The branch 'x' is not fully merged.\n"
           "If you are sure you want to delete it, run 'git branch -D x'.")
    assert gbwrite._no_hints(new) == "error: the branch 'x' is not fully merged"
    assert gbwrite._no_hints(old) == "error: The branch 'x' is not fully merged."
    assert gbwrite._no_hints("Deleted branch done (was 1234567).") == "Deleted branch done (was 1234567)."
