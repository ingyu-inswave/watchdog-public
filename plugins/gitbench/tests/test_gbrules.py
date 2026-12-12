"""안전 규칙 12개(설계 5.2) 묶음표 — 규칙마다 시험 하나, 모두 HTTP 층(`gbpage.api_get`/`api_post`)으로 밟는다.

같은 규칙을 `gbwrite` 함수 층에서 재는 시험(test_gbwrite_*.py·test_gbscenarios.py)과 겹쳐도 된다 — 이 파일은
「규칙 하나에 시험 하나 이상」을 한 자리에서 세려는 것이다. 등록 저장소 `r:edge` = scene.work, 작업 폴더 `w:wt`.
"""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)

import gbgit  # noqa: E402
import gblock  # noqa: E402
import gbpage  # noqa: E402
import merge_worker  # noqa: E402
from gbfixture import (SOLO_KEY, ArgvLog, api_get, api_post, check_log, commit_file, fake_sessions,  # noqa: E402,F401
                       add_solo, git, page_scene, remote_commit, remote_sha, scene, sha_of, solo_scene, sub_of)
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)

R = "/gitbench/api/r:edge"
W = "/gitbench/api/w:wt"


def status(s) -> str:
    return git(s.env, s.work, "status", "--porcelain")


def merge_head_exists(s) -> bool:
    return os.path.exists(git(s.env, s.work, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD"))


def fetch(key=R) -> None:
    code, r = api_post(f"{key}/fetch", {"remote": "origin"})
    assert code == 200 and r["ok"] is True, r


def push(branch: str, sha: str, key=R):
    return api_post(f"{key}/push", {"branch": branch, "expectSha": sha})


def merge_with(p: dict, key=R):
    return api_post(f"{key}/merge", {"from": p["from"], "expectInto": p["into"], "expectHead": p["head"],
                                     "expectFrom": p["fromSha"]})


def pull_with(p: dict, key=R):
    return api_post(f"{key}/pull", {"expectInto": p["into"], "expectHead": p["head"], "expectFrom": p["fromSha"]})


def merge_preview(ref: str, key=R) -> dict:
    code, p = api_get(f"{key}/merge-preview", **{"from": ref})
    assert code == 200, p
    return p


def pull_preview(key=R) -> dict:
    code, p = api_get(f"{key}/pull-preview")
    assert code == 200, p
    return p


def update(*names, key=R):
    return api_post(f"{key}/update-selected", {"branches": ["refs/heads/" + n for n in names]})


def push_rows(log) -> list[list[str]]:
    return [sub_of(a)[1] for a in log if sub_of(a)[0] == "push"]


# ---------------------------------------------------------------- 1. 강제 없음

def test_rule_01_no_force(page_scene):
    s = page_scene
    log = ArgvLog.start()
    sha = commit_file(s.env, s.work, "p.txt", "mine")
    code, r = push("refs/heads/main", sha)
    assert code == 200 and r["ok"] is True and remote_sha(s, "refs/heads/main") == sha
    # 원격이 앞서면 git 이 거절한 그대로 — 강제로 다시 하지 않는다
    git(s.env, s.seed, "pull", "-q", "--ff-only", "origin", "main")
    theirs = remote_commit(s, "main", "s.txt", "remote ahead")
    mine = commit_file(s.env, s.work, "w.txt", "mine again")
    code, r = push("refs/heads/main", mine)
    assert code == 200 and r["ok"] is False and r["rejected"] is True
    assert remote_sha(s, "refs/heads/main") == theirs
    # 강제 꼴 입력은 400
    for bad in ("+refs/heads/main", "--force", "-f", "refs/heads/+main", "refs/heads/main:refs/heads/x"):
        code, body = push(bad, mine)
        assert code == 400 and body["error"], bad
    assert remote_sha(s, "refs/heads/main") == theirs
    assert all(rows[-1].startswith("refs/heads/") and ":" in rows[-1] for rows in push_rows(log))
    check_log(log)


def test_rule_01_only_branch_d_exemption(solo_scene):
    s = solo_scene                                       # 지우기는 등록 저장소와 공통 폴더를 나누지 않는 작업 폴더에서
    sw = "/gitbench/api/" + SOLO_KEY
    log = ArgvLog.start()
    git(s.env, s.wt, "branch", "done", "main~1")
    sha = sha_of(s, "refs/heads/done", s.wt)
    code, p = api_get(f"{sw}/delete-preview", branch="refs/heads/done")
    assert code == 200 and p["canDelete"] is True
    code, r = api_post(f"{sw}/delete-branch", {"branch": "refs/heads/done", "expectSha": sha})
    assert code == 200 and r["ok"] is True, r
    code, p = api_get(f"{sw}/restore-preview", name="done", sha=sha)
    assert code == 200 and p["canRestore"] is True
    code, r = api_post(f"{sw}/restore-branch", {"name": "done", "sha": sha})
    assert code == 200 and r["ok"] is True, r
    check_log(log)                                       # 지우기·되살리기까지 강제 표지 없음
    assert [sub_of(a)[1] for a in log if sub_of(a)[0] == "branch"] == [
        ["-d", "--end-of-options", "done"], ["--end-of-options", "done", sha]]
    # 예외는 정확히 `branch -d --end-of-options <이름>` 한 꼴 — 대역 argv 로 잰다
    pre = ["git", "-C", "/x"]
    ArgvLog.assert_no_force([pre + ["branch", "-d", "--end-of-options", "n"]])
    ArgvLog.assert_no_force([pre + ["-c", "k=v", "branch", "-d", "--end-of-options", "n"]])
    for bad in (["branch", "-d", "n"], ["branch", "-D", "--end-of-options", "n"],
                ["branch", "-d", "--end-of-options", "n", "m"], ["branch", "-d", "-f", "--end-of-options", "n"],
                ["branch", "--end-of-options", "-d", "n"], ["tag", "-d", "--end-of-options", "n"],
                ["push", "-d", "--end-of-options", "origin", "n"], ["branch", "--delete", "--end-of-options", "n"]):
        with pytest.raises(AssertionError):
            ArgvLog.assert_no_force([pre + bad])


# ---------------------------------------------------------------- 2. upstream 이름이 다르면 그쪽으로 안 보냄

def test_rule_02_name_mismatch_pushes_same_name(page_scene):
    s = page_scene
    log = ArgvLog.start()
    feature = remote_sha(s, "refs/heads/feature")
    git(s.env, s.work, "checkout", "-q", "-b", "myfeat", "origin/feature")
    sha = commit_file(s.env, s.work, "m.txt", "myfeat")
    code, p = api_get(f"{R}/push-preview", branch="refs/heads/myfeat")
    assert code == 200 and p["nameMismatch"] is True and p["pushTo"] == "origin/myfeat"
    assert p["newRemoteBranch"] is True and p["newUpstream"] is False and p["canPush"] is True
    assert p["note"].startswith("upstream(origin/feature)과 이름이 달라 같은 이름 origin/myfeat 로 보냅니다")
    code, r = push("refs/heads/myfeat", sha)
    assert code == 200 and r["ok"] is True and r["nameMismatch"] is True
    assert remote_sha(s, "refs/heads/feature") == feature and remote_sha(s, "refs/heads/myfeat") == sha
    assert git(s.env, s.work, "rev-parse", "--abbrev-ref", "myfeat@{upstream}") == "origin/feature"
    (row,) = push_rows(log)
    assert "--set-upstream" not in row and "-u" not in row and "refs/heads/myfeat:refs/heads/myfeat" in row
    check_log(log)


# ---------------------------------------------------------------- 3. ref 는 전체 이름으로

def test_rule_03_full_ref_names(page_scene):
    s = page_scene
    v0 = sha_of(s, "v0")
    branch = sha_of(s, "refs/heads/feature")
    git(s.env, s.work, "tag", "feature", v0)                     # 브랜치와 같은 이름 태그
    p = merge_preview("refs/heads/feature")
    assert p["fromRef"] == "refs/heads/feature" and p["fromSha"] == branch and p["canMerge"] is True
    t = merge_preview("refs/tags/feature")
    assert t["fromRef"] == "refs/tags/feature" and t["fromSha"] == v0
    # 짧은 이름·리비전 꼬리·위치 밖은 400 — 서버는 전체 이름만 받는다
    for bad in ("feature", "refs/heads/feature~1", "refs/heads/feature^{tree}", "refs/notes/x", "refs/heads/nope"):
        assert api_get(f"{R}/merge-preview", **{"from": bad})[0] == 400, bad
    assert merge_with({**p, "from": "feature"})[0] == 400
    assert api_get(f"{R}/push-preview", branch="main")[0] == 400
    assert api_post(f"{R}/update-selected", {"branches": ["main"]})[0] == 400
    code, r = merge_with(p)
    assert code == 200 and r["ok"] is True and sha_of(s, "HEAD") == branch       # 태그가 아니라 브랜치


# ---------------------------------------------------------------- 4. 선택 업데이트 판정은 가져오기 뒤, 체크아웃 안 된 브랜치는 fetch .

def test_rule_04_update_judged_after_fetch_with_fetch_dot(page_scene):
    s = page_scene
    log = ArgvLog.start()
    tracked = sha_of(s, "refs/remotes/origin/feature")
    up = remote_commit(s, "feature", "feat.txt", "remote")
    assert tracked != up                                        # 아직 안 가져왔다 — 판정은 가져온 뒤여야 updated
    code, res = update("feature")
    assert code == 200
    (row,) = res["results"]
    assert row["status"] == "updated" and row["oldSha"] == tracked and row["newSha"] == up and row["count"] == 1
    fetches = [(i, sub_of(a)[1]) for i, a in enumerate(log) if sub_of(a)[0] == "fetch"]
    remote_i = [i for i, args in fetches if args[-1:] == ["origin"]]
    dot_i = [i for i, args in fetches if "." in args and "refs/remotes/origin/feature:refs/heads/feature" in args]
    assert remote_i and dot_i and remote_i[0] < dot_i[0]
    assert "gitbench: update selected feature" in git(s.env, s.work, "reflog", "-1", "refs/heads/feature")
    check_log(log)                                              # update-ref 없음


# ---------------------------------------------------------------- 5. 현재 브랜치 이름과 sha 를 직전에 다시 확인

def test_rule_05_recheck_current_branch_name_and_sha(page_scene):
    s = page_scene
    p = merge_preview("refs/heads/feature")
    git(s.env, s.work, "checkout", "-q", "-b", "main2")          # sha 는 같고 브랜치만 다르다
    code, body = merge_with(p)
    assert code == 409 and body["error"] == "미리보기 뒤에 현재 브랜치가 바뀜(main → main2) — 다시 미리보기 하세요"
    assert sha_of(s, "refs/heads/main2") == p["head"] and sha_of(s, "refs/heads/main") == p["head"]
    git(s.env, s.work, "checkout", "-q", "main")
    code, body = api_post(f"{R}/pull", {"expectInto": "main", "expectHead": p["fromSha"], "expectFrom": p["head"]})
    assert code == 409 and body["error"] == "미리보기 뒤에 현재 브랜치가 바뀜 — 다시 미리보기 하세요"
    assert body["current"] == p["head"] and sha_of(s, "HEAD") == p["head"]


# ---------------------------------------------------------------- 6. 모든 머지에 --no-autostash

def test_rule_06_every_merge_no_autostash(page_scene):
    s = page_scene
    git(s.env, s.work, "config", "merge.autoStash", "true")
    log = ArgvLog.start()
    up = remote_commit(s, "main", "nf.txt", "remote main")
    fetch()
    code, r = pull_with(pull_preview())                          # 빨리감기 — merge --ff-only
    assert code == 200 and r["ok"] is True and sha_of(s, "HEAD") == up
    p = merge_preview("refs/heads/feature")                      # 이제 갈라짐 — 머지 커밋
    assert p["fastForward"] is False and p["canMerge"] is True
    code, r = merge_with(p)
    assert code == 200 and r["ok"] is True
    merges = ArgvLog.merges(log)
    assert len(merges) == 2 and any("--ff-only" in a for a in merges)
    assert all("--no-autostash" in a for a in merges)
    assert git(s.env, s.work, "stash", "list") == ""
    check_log(log)


# ---------------------------------------------------------------- 7. 커밋 안 한 추적 변경

def test_rule_07_tracked_changes(page_scene):
    s = page_scene
    (s.work / "f.txt").write_text("dirty\n")
    start = sha_of(s, "HEAD")
    p = merge_preview("refs/heads/feature")                      # 일반 머지는 막는다
    assert p["dirty"] == ["f.txt"] and p["canMerge"] is False
    assert p["reason"] == "추적 파일 변경 1개 — 정리한 뒤 머지하세요"
    code, body = merge_with(p)
    assert code == 409 and body["dirty"] == ["f.txt"] and sha_of(s, "HEAD") == start
    # pull 빨리감기 + 겹치지 않는 변경 — 그대로 두고 진행
    up = remote_commit(s, "main", "nf.txt", "remote")
    fetch()
    p = pull_preview()
    assert p["ffAllowedDirty"] is True and p["overlap"] == [] and p["canMerge"] is True
    code, r = pull_with(p)
    assert code == 200 and r["ok"] is True and sha_of(s, "HEAD") == up
    assert (s.work / "f.txt").read_text() == "dirty\n"
    # pull 빨리감기 + 들어오는 파일과 겹침 — 미리보기가 막고 POST 409
    remote_commit(s, "main", "f.txt", "remote f")
    fetch()
    p = pull_preview()
    assert p["overlap"] == ["f.txt"] and p["canMerge"] is False
    code, body = pull_with(p)
    assert code == 409 and body["dirty"] == ["f.txt"] and sha_of(s, "HEAD") == up
    assert (s.work / "f.txt").read_text() == "dirty\n"


# ---------------------------------------------------------------- 8. 실패하면 자동 abort, 이유를 둘로

def test_rule_08_auto_abort_two_reasons(page_scene):
    s = page_scene
    log = ArgvLog.start()
    start = sha_of(s, "HEAD")
    conflict = sha_of(s, "refs/heads/conflict")
    code, r = api_post(f"{R}/merge", {"from": "refs/heads/conflict", "expectInto": "main", "expectHead": start,
                                      "expectFrom": conflict})          # 미리보기 없이 — 실행 중 충돌
    assert code == 200 and r["ok"] is False and r["aborted"] is True and r["failure"] == "conflict"
    assert r["conflicts"] == ["f.txt"] and "CONFLICT" in r["output"]
    assert sha_of(s, "HEAD") == start and status(s) == "" and not merge_head_exists(s)
    assert [a for a in log if sub_of(a) == ("merge", ["--abort"])]
    # 충돌이 아닌 실패 — 추적 안 된 파일을 덮어쓸 상황은 MERGE_HEAD 없이 거부, 겹친 파일을 보인다
    (s.work / "side.txt").write_text("mine\n")
    code, r = merge_with(merge_preview("refs/heads/side"))
    assert code == 200 and r["ok"] is False and r["aborted"] is False and r["failure"] == "error"
    assert r["conflicts"] == [] and r["overlap"] == ["side.txt"]
    assert (s.work / "side.txt").read_text() == "mine\n" and sha_of(s, "HEAD") == start
    check_log(log)


# ---------------------------------------------------------------- 9. 여러 개 고르기는 보이는 것만 보낸다

def test_rule_09_update_touches_only_sent_branches(page_scene):
    """「보이는 것만」을 가르는 것은 화면 몫이다 — 고른 것 ∩ 보이는 로컬, 빠진 것 알림은 Task 8 의 JS 시험
    (web/gitbench.js 선택 업데이트 확인 상자)이 잰다. 서버 몫은 받은 브랜치만 다루는 것 하나다."""
    s = page_scene
    side = sha_of(s, "refs/heads/side")
    up = remote_commit(s, "feature", "feat.txt", "remote feature")
    remote_commit(s, "side", "side2.txt", "remote side")
    code, res = update("feature")
    assert code == 200 and [r["branch"] for r in res["results"]] == ["refs/heads/feature"]
    assert res["results"][0]["status"] == "updated" and sha_of(s, "refs/heads/feature") == up
    assert sha_of(s, "refs/heads/side") == side                  # 보내지 않은 브랜치는 그대로


# ---------------------------------------------------------------- 10. 지워진 upstream 은 prune 대신 ls-remote --heads

def test_rule_10_deleted_upstream_ls_remote_no_prune(page_scene):
    s = page_scene
    git(s.env, s.work, "branch", "-f", "feature", "feature~1")
    git(s.env, s.remote, "branch", "-D", "feature")              # 원격에서 지워짐(고정물 git — 작업대 기록 밖)
    tracked = sha_of(s, "refs/remotes/origin/feature")
    feature = sha_of(s, "refs/heads/feature")
    log = ArgvLog.start()
    code, res = update("feature", "side")
    assert code == 200
    by = {r["name"]: r for r in res["results"]}
    assert by["feature"]["status"] == "skipped"
    assert by["feature"]["reason"] == "upstream 이 원격에서 지워짐(origin/feature) — 그대로 둠"
    assert by["side"]["status"] == "up-to-date"
    assert sha_of(s, "refs/remotes/origin/feature") == tracked and sha_of(s, "refs/heads/feature") == feature
    assert [a for a in log if sub_of(a)[0] == "ls-remote" and "--heads" in sub_of(a)[1]]
    fetches = [sub_of(a)[1] for a in log if sub_of(a)[0] == "fetch"]
    assert fetches and all("--no-prune" in a and "--prune" not in a for a in fetches)
    check_log(log)


# ---------------------------------------------------------------- 11. 사용자 설정 존중

def test_rule_11_user_settings_respected(page_scene):
    s = page_scene
    cfg = lambda *a: git(s.env, s.work, "config", *a)            # noqa: E731
    envs = []
    gbgit.set_hook(lambda argv, env: envs.append((list(argv), dict(env))))
    # --no-commit 은 빨리감기 pull 도 막는다(미리보기와 실행 둘 다)
    cfg("branch.main.mergeoptions", "--no-commit")
    remote_commit(s, "main", "nf.txt", "remote")
    fetch()
    start = sha_of(s, "HEAD")
    p = pull_preview()
    assert p["canMerge"] is False and "--no-commit" in p["reason"]
    code, body = pull_with(p)
    assert code == 409 and "--no-commit" in body["error"] and sha_of(s, "HEAD") == start
    cfg("--unset", "branch.main.mergeoptions")
    # merge.ff=false — 빨리감기 되는 머지도 머지 커밋, 설정은 읽기만
    cfg("merge.ff", "false")
    p = merge_preview("refs/heads/feature")
    assert p["ffMode"] == "no-ff" and p["canFastForward"] is True and p["fastForward"] is False
    code, r = merge_with(p)
    assert code == 200 and r["ok"] is True and r["fastForward"] is False
    assert len(git(s.env, s.work, "rev-list", "--parents", "-n1", "HEAD").split()) == 3
    assert cfg("--get", "merge.ff") == "false"
    # ssh 는 BatchMode — 비밀번호·호스트 키를 묻지 않는다
    net = [e for a, e in envs if sub_of(a)[0] in ("fetch", "ls-remote", "push") and "." not in sub_of(a)[1]]
    assert net and all(e.get("GIT_SSH_COMMAND") == "ssh -o BatchMode=yes" for e in net)
    assert all(e.get("GIT_TERMINAL_PROMPT") == "0" for e in net)
    check_log([a for a, _ in envs])


# ---------------------------------------------------------------- 12. 저장소마다 쓰기 하나, 진행 중이면 거부, 세션 경고

def test_rule_12_one_writer_busy_sessions(page_scene, monkeypatch):
    s = page_scene
    _, swt = add_solo(s)
    sha = commit_file(s.env, s.work, "p.txt", "to push")
    before = remote_sha(s, "refs/heads/main")
    # 쓰기 하나 — 같은 저장소의 둘째 쓰기는 기다리지 않고 409
    with gblock.writing(gbpage._lookup("r:edge")):
        code, body = push("refs/heads/main", sha)
        assert code == 409 and body["error"] == "이 저장소에서 다른 쓰기 작업이 진행 중"
        code, body = push("refs/heads/wtbranch", sha_of(s, "HEAD", s.wt), key=W)   # 공통 폴더를 나누는 작업 폴더도
        assert code == 409 and body["error"] == "이 저장소에서 다른 쓰기 작업이 진행 중"
        code, r = push("refs/heads/wtbranch", sha_of(s, "HEAD", swt), key="/gitbench/api/" + SOLO_KEY)   # 상관없는 폴더는 된다
        assert code == 200 and r["ok"] is True
    # 등록 저장소는 머지 워커 락까지
    held = merge_worker.acquire_lock("edge")
    try:
        code, body = push("refs/heads/main", sha)
        assert code == 409 and body["error"] == "머지 큐가 이 저장소를 쓰는 중 — 잠시 뒤 다시"
    finally:
        held.close()
    assert remote_sha(s, "refs/heads/main") == before
    # 진행 중 표지 — 미리보기는 까닭으로, 실행은 409
    git(s.env, s.work, "merge", "-q", "--no-ff", "--no-commit", "refs/remotes/origin/side")
    code, p = api_get(f"{R}/push-preview", branch="refs/heads/main")
    assert p["canPush"] is False and p["reason"] == "쓰기 거부: 머지가 진행 중"
    for path, fields in ((f"{R}/push", {"branch": "refs/heads/main", "expectSha": sha}),
                         (f"{R}/fetch", {})):
        code, body = api_post(path, fields)
        assert code == 409 and body["error"] == "쓰기 거부: 머지가 진행 중", path
    git(s.env, s.work, "merge", "--abort")
    # 세션 경고 — 막지 않고 미리보기에 수만
    fake_sessions(monkeypatch, s.work, s.work / ".claude" / "worktrees" / "x")
    code, p = api_get(f"{R}/push-preview", branch="refs/heads/main")
    assert p["sessions"] == 2 and p["canPush"] is True
    code, r = push("refs/heads/main", sha)
    assert code == 200 and r["ok"] is True and remote_sha(s, "refs/heads/main") == sha
