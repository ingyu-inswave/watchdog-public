"""gbwrite pull — 대상(upstream)·미리보기(가져오기 없음)·빨리감기면 겹치지 않는 변경 허용·그 밖엔 머지."""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)

import gbgit  # noqa: E402
import gbwrite  # noqa: E402
from gbfixture import ArgvLog, check_log, commit_file, git, scene, sha_of  # noqa: E402,F401
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)
from gbfixture import remote_commit as push_remote_commit  # noqa: E402
from gbgit import GitError  # noqa: E402

UP = "refs/remotes/origin/main"


def raises(status, fn, *args):
    with pytest.raises(GitError) as e:
        fn(*args)
    assert e.value.status == status, e.value.msg
    return e.value


def head(s) -> str:
    return sha_of(s, "HEAD")


def status(s) -> str:
    return git(s.env, s.work, "status", "--porcelain")


def merge_head_exists(s) -> bool:
    return os.path.exists(git(s.env, s.work, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD"))


def subs(log) -> list[str]:
    return [a[3] for a in log if len(a) > 3]


def remote_commit(s, name: str, msg: str) -> str:
    """seed 의 main 에 커밋 하나를 더해 원격으로 보내고, work 는 가져오기만 한다(로컬 main 은 그대로)."""
    sha = push_remote_commit(s, "main", name, msg)
    git(s.env, s.work, "fetch", "-q", "origin")
    assert sha_of(s, UP) == sha
    return sha


def pull_with(s, p=None):
    p = p or gbwrite.pull_preview(s.work)
    return p, gbwrite.pull(s.work, p["into"], p["head"], p["fromSha"])


def test_pull_ff_clean(scene):
    s = scene
    log = ArgvLog.start()
    start = head(s)
    new = remote_commit(s, "nf.txt", "remote nf")
    t = gbwrite.pull_target(s.work)
    assert t == {"into": "main", "upstream": "origin/main", "upstreamRef": UP, "remote": "origin", "reason": None}
    before = len(log)
    p = gbwrite.pull_preview(s.work)
    assert "fetch" not in subs(log[before:])                        # 미리보기는 가져오지 않는다
    assert p["pull"] is True and p["into"] == "main" and p["upstream"] == "origin/main"
    assert p["upstreamRef"] == UP and p["fromRef"] == UP and p["fromLabel"] == "origin/main"
    assert p["head"] == start and p["fromSha"] == new and p["ffMode"] == "ff"
    assert p["fastForward"] is True and p["commitCount"] == 1 and p["commits"][0]["subject"] == "remote nf"
    assert [f["path"] for f in p["files"]] == ["nf.txt"] and p["conflicts"] == [] and p["dirty"] == []
    assert p["ffAllowedDirty"] is False and p["overlap"] == []
    assert p["canMerge"] is True and p["reason"] is None
    before = len(log)
    r = gbwrite.pull(s.work, "main", start, new)
    assert r["ok"] is True and r["fastForward"] is True and r["newHead"] == new
    assert head(s) == new and status(s) == ""
    assert [a[3:] for a in ArgvLog.merges(log[before:])] == [
        ["merge", "--ff-only", "--no-autostash", "--no-edit", "--end-of-options", new]]
    assert "fetch" not in subs(log[before:])
    check_log(log)


def test_pull_ff_allows_non_overlapping_dirty(scene):
    s = scene
    log = ArgvLog.start()
    new = remote_commit(s, "nf.txt", "remote nf")
    (s.work / "f.txt").write_text("mine\n")                         # 작업 트리 변경
    (s.work / "g.txt").write_text("staged\n")                       # staged 변경
    git(s.env, s.work, "add", "g.txt")
    p = gbwrite.pull_preview(s.work)
    assert sorted(p["dirty"]) == ["f.txt", "g.txt"] and p["fastForward"] is True
    assert p["ffAllowedDirty"] is True and p["overlap"] == [] and p["canMerge"] is True and p["reason"] is None
    _, r = pull_with(s, p)
    assert r["ok"] is True and r["fastForward"] is True and head(s) == new
    assert (s.work / "f.txt").read_text() == "mine\n" and (s.work / "nf.txt").exists()
    assert git(s.env, s.work, "diff", "--cached", "--name-only") == "g.txt"     # staged 그대로
    assert git(s.env, s.work, "stash", "list") == ""
    check_log(log)


def test_pull_overlap_blocked(scene):
    s = scene
    log = ArgvLog.start()
    start = head(s)
    remote_commit(s, "f.txt", "remote f")
    (s.work / "f.txt").write_text("mine\n")
    p = gbwrite.pull_preview(s.work)
    assert p["ffAllowedDirty"] is True and p["overlap"] == ["f.txt"] and p["canMerge"] is False
    assert p["reason"] == "커밋 안 한 변경과 겹치는 파일 1개 — 정리한 뒤 pull 하세요"
    e = raises(409, gbwrite.pull, s.work, "main", p["head"], p["fromSha"])
    assert e.msg == "커밋 안 한 변경과 겹치는 파일: f.txt" and e.extra["dirty"] == ["f.txt"]
    assert (s.work / "f.txt").read_text() == "mine\n" and head(s) == start
    assert ArgvLog.merges(log) == []
    check_log(log)


def test_dirty_overlap_counts_rename_source(scene):
    """들어오는 이름 바꾸기의 옛 경로도 겹침이다 — 새 경로만 세면 미리보기가 놓친다."""
    s = scene
    log = ArgvLog.start()
    git(s.env, s.work, "reset", "-q", "--hard", "v1")               # origin/main 이 old.txt → new.txt 를 가져온다
    (s.work / "old.txt").write_text("mine\n")
    start, up = head(s), sha_of(s, UP)
    assert gbwrite.dirty_overlap(s.work, start, up, ["old.txt", "f.txt"]) == ["old.txt"]
    assert gbwrite.dirty_overlap(s.work, start, up, []) == []
    p = gbwrite.pull_preview(s.work)
    assert p["overlap"] == ["old.txt"] and p["canMerge"] is False
    raises(409, gbwrite.pull, s.work, "main", p["head"], p["fromSha"])
    assert (s.work / "old.txt").read_text() == "mine\n" and head(s) == start
    check_log(log)


def test_pull_untracked_collision_git_refuses(scene):
    s = scene
    log = ArgvLog.start()
    start = head(s)
    remote_commit(s, "u.txt", "remote u")
    (s.work / "u.txt").write_text("mine\n")                         # 추적 안 됨 — 미리보기는 모른다
    p, r = pull_with(s)
    assert p["dirty"] == [] and p["canMerge"] is True
    assert r["ok"] is False and r["aborted"] is False and r["failure"] == "error"
    assert r["conflicts"] == [] and r["overlap"] == ["u.txt"] and r["newHead"] == start
    assert (s.work / "u.txt").read_text() == "mine\n" and head(s) == start
    assert [a for a in log if a[3:5] == ["merge", "--abort"]] == []
    check_log(log)


def test_pull_diverged_merge_commit(scene):
    s = scene
    log = ArgvLog.start()
    commit_file(s.env, s.work, "local.txt", "local")
    remote_commit(s, "nf.txt", "remote nf")
    p = gbwrite.pull_preview(s.work)
    assert p["fastForward"] is False and p["canFastForward"] is False and p["canMerge"] is True
    assert p["ffAllowedDirty"] is False and p["overlap"] == []
    before = len(log)
    _, r = pull_with(s, p)
    assert r["ok"] is True and r["fastForward"] is False
    msg = "Merge remote-tracking branch 'origin/main' into main"
    assert git(s.env, s.work, "log", "-1", "--format=%s") == msg
    assert len(git(s.env, s.work, "rev-list", "--parents", "-n1", "HEAD").split()) == 3
    assert [a[3:] for a in ArgvLog.merges(log[before:])] == [
        ["merge", "--no-autostash", "--no-edit", "-m", msg, "--end-of-options", p["fromSha"]]]
    assert status(s) == ""
    check_log(log)


def test_pull_dirty_blocked_when_merge_commit_needed(scene):
    s = scene
    log = ArgvLog.start()
    start = head(s)
    remote_commit(s, "nf.txt", "remote nf")
    commit_file(s.env, s.work, "local.txt", "local")                # 갈라짐
    local = head(s)
    (s.work / "f.txt").write_text("mine\n")
    p = gbwrite.pull_preview(s.work)
    assert p["ffAllowedDirty"] is False and p["overlap"] == [] and p["canMerge"] is False
    assert p["reason"] == ("추적 파일 변경 1개 — 머지 커밋이 필요한 pull 이라 막음"
                           "(충돌 때 취소가 변경을 못 되살릴 수 있음). 정리한 뒤 하세요")
    e = raises(409, gbwrite.pull, s.work, "main", p["head"], p["fromSha"])
    assert e.msg == "추적 파일 변경이 있어 거부(머지 커밋이 필요한 pull): f.txt" and e.extra["dirty"] == ["f.txt"]
    assert head(s) == local
    # merge.ff=false 면 빨리감기 상황도 머지 커밋이라 막는다
    git(s.env, s.work, "reset", "-q", "--keep", start)
    git(s.env, s.work, "config", "merge.ff", "false")
    p = gbwrite.pull_preview(s.work)
    assert p["canFastForward"] is True and p["fastForward"] is False and p["ffMode"] == "no-ff"
    assert p["ffAllowedDirty"] is False and p["canMerge"] is False and "머지 커밋이 필요한 pull" in p["reason"]
    e = raises(409, gbwrite.pull, s.work, "main", p["head"], p["fromSha"])
    assert "머지 커밋이 필요한 pull" in e.msg
    assert head(s) == start and (s.work / "f.txt").read_text() == "mine\n"
    assert ArgvLog.merges(log) == []
    check_log(log)


def test_pull_conflict_aborts(scene):
    s = scene
    log = ArgvLog.start()
    (s.work / "f.txt").write_text("a\nLOCAL\nc\n")
    git(s.env, s.work, "commit", "-q", "-am", "local f")
    (s.seed / "f.txt").write_text("a\nREMOTE\nc\n")
    git(s.env, s.seed, "commit", "-q", "-am", "remote f")
    git(s.env, s.seed, "push", "-q", "origin", "main")
    git(s.env, s.work, "fetch", "-q", "origin")
    start = head(s)
    p = gbwrite.pull_preview(s.work)
    assert p["conflicts"] == ["f.txt"] and p["canMerge"] is False and "충돌 예상 1개" in p["reason"]
    r = gbwrite.pull(s.work, "main", start, p["fromSha"])           # 미리보기를 무시하고 실행
    assert r["ok"] is False and r["aborted"] is True and r["failure"] == "conflict" and r["conflicts"] == ["f.txt"]
    assert head(s) == start and status(s) == "" and not merge_head_exists(s)
    assert [a for a in log if a[3:5] == ["merge", "--abort"]]
    check_log(log)


def test_pull_expect_mismatch_and_targets(scene):
    s = scene
    log = ArgvLog.start()
    start = head(s)
    # 받을 커밋이 없음
    p = gbwrite.pull_preview(s.work)
    assert p["commitCount"] == 0 and p["canMerge"] is False and p["reason"] == "이미 현재 브랜치에 들어 있음"
    e = raises(409, gbwrite.pull, s.work, "main", start, p["fromSha"])
    assert e.msg == "받을 커밋이 없음(이미 최신)"
    new = remote_commit(s, "nf.txt", "remote nf")
    p = gbwrite.pull_preview(s.work)
    other = sha_of(s, "refs/heads/side")
    e = raises(409, gbwrite.pull, s.work, "feature", p["head"], p["fromSha"])
    assert e.msg == "미리보기 뒤에 현재 브랜치가 바뀜(feature → main) — 다시 미리보기 하세요"
    e = raises(409, gbwrite.pull, s.work, "main", other, p["fromSha"])
    assert e.msg == "미리보기 뒤에 현재 브랜치가 바뀜 — 다시 미리보기 하세요" and e.extra["current"] == start
    e = raises(409, gbwrite.pull, s.work, "main", p["head"], other)
    assert e.msg == "미리보기 뒤에 upstream 이 바뀜 — 다시 미리보기 하세요" and e.extra["current"] == new
    for bad in (None, "", 5):
        e = raises(400, gbwrite.pull, s.work, bad, p["head"], p["fromSha"])
        assert e.msg == "expectInto 가 필요함"
    for bad in (None, "", "abc", start[:39], start.upper(), start + "\n", "--force", 5):
        assert raises(400, gbwrite.pull, s.work, "main", bad, p["fromSha"]).msg == "expectHead 가 필요함"
        assert raises(400, gbwrite.pull, s.work, "main", start, bad).msg == "expectFrom 가 필요함"
    # upstream 없음
    git(s.env, s.work, "checkout", "-q", "-b", "nou")
    p = gbwrite.pull_preview(s.work)
    assert p["into"] == "nou" and p["canMerge"] is False and p["reason"] == "upstream 이 없음 — pull 할 수 없음(nou)"
    e = raises(409, gbwrite.pull, s.work, "nou", start, new)
    assert e.msg == "upstream 이 없음 — pull 할 수 없음(nou)"
    # 로컬 upstream(--track main)
    git(s.env, s.work, "checkout", "-q", "-b", "localup", "--track", "main")
    p = gbwrite.pull_preview(s.work)
    assert p["canMerge"] is False and p["reason"] == "upstream(main)이 원격 브랜치가 아님 — pull 할 수 없음"
    raises(409, gbwrite.pull, s.work, "localup", start, start)
    # detached
    git(s.env, s.work, "checkout", "-q", "--detach", "main")
    p = gbwrite.pull_preview(s.work)
    assert p["into"] is None and p["canMerge"] is False
    assert p["reason"] == "HEAD 가 브랜치에 있지 않음(detached) — pull 할 수 없음"
    e = raises(409, gbwrite.pull, s.work, "main", start, new)
    assert e.msg == "HEAD 가 브랜치에 있지 않음(detached) — pull 할 수 없음"
    assert head(s) == start and ArgvLog.merges(log) == []
    check_log(log)


def test_pull_busy_refused(scene):
    s = scene
    log = ArgvLog.start()
    start = head(s)
    remote_commit(s, "nf.txt", "remote nf")
    lock = s.work / ".git" / "index.lock"
    lock.write_text("")
    p = gbwrite.pull_preview(s.work)
    assert p["canMerge"] is False and p["busy"] == "index.lock 이 있음(다른 git 작업 중)"
    assert p["reason"] == "쓰기 거부: index.lock 이 있음(다른 git 작업 중)"
    e = raises(409, gbwrite.pull, s.work, "main", p["head"], p["fromSha"])
    assert e.msg == "쓰기 거부: index.lock 이 있음(다른 git 작업 중)"
    lock.unlink()
    assert head(s) == start and ArgvLog.merges(log) == []
    check_log(log)


def test_pull_ff_blocked_by_no_commit_mergeoptions(scene):
    """`--no-commit` 은 빨리감기에선 git 이 무시하고 HEAD 를 옮긴다 — 설정을 존중해 빨리감기 실행도 막는다."""
    s = scene
    log = ArgvLog.start()
    start = head(s)
    remote_commit(s, "nf.txt", "remote nf")
    for opt in ("--no-commit", "--squash"):
        git(s.env, s.work, "config", "branch.main.mergeoptions", opt)
        p = gbwrite.pull_preview(s.work)
        assert p["canFastForward"] is True and p["canMerge"] is False
        assert p["reason"] == f"branch.main.mergeoptions 에 {opt} 가 있어 머지가 끝나지 않음 — 이 도구로 머지할 수 없음"
        e = raises(409, gbwrite.pull, s.work, "main", p["head"], p["fromSha"])
        assert e.msg == f"branch.main.mergeoptions 에 {opt} 가 있어 pull 할 수 없음"
        assert head(s) == start and status(s) == ""
    assert ArgvLog.merges(log) == []
    check_log(log)


def test_pull_preview_detached_and_no_upstream(scene):
    """막힌 대상마다 예외 없이 까닭과 빈 꼴 — 실행 단추를 끌 수 있게."""
    s = scene
    log = ArgvLog.start()
    empty_keys = {"into", "upstream", "upstreamRef", "head", "fromSha", "ffMode", "canMerge", "reason",
                  "dirty", "ffAllowedDirty", "overlap", "commits", "files", "conflicts", "pull"}

    def blocked(cwd, reason):
        p = gbwrite.pull_preview(cwd)
        assert empty_keys <= set(p) and p["pull"] is True
        assert p["canMerge"] is False and p["reason"] == reason and p["fromSha"] is None and p["ffMode"] is None
        assert p["ffAllowedDirty"] is False and p["overlap"] == [] and p["commits"] == []
        return p

    git(s.env, s.work, "checkout", "-q", "--detach")
    (s.work / "f.txt").write_text("mine\n")
    p = blocked(s.work, "HEAD 가 브랜치에 있지 않음(detached) — pull 할 수 없음")
    assert p["into"] is None and p["dirty"] == ["f.txt"]            # 빈 꼴이어도 변경 목록은 채운다
    git(s.env, s.work, "checkout", "-q", "-b", "nou")
    blocked(s.work, "upstream 이 없음 — pull 할 수 없음(nou)")
    git(s.env, s.work, "checkout", "-q", "-b", "localup", "--track", "main")
    blocked(s.work, "upstream(main)이 원격 브랜치가 아님 — pull 할 수 없음")
    # upstream 원격이 원격 목록에 없음 — git 은 그런 upstream 을 비워 보인다
    git(s.env, s.work, "config", "branch.localup.remote", "nosuch")
    git(s.env, s.work, "config", "branch.localup.merge", "refs/heads/main")
    blocked(s.work, "upstream 이 없음 — pull 할 수 없음(localup)")
    # upstream 원격 브랜치가 지워져 추적 ref 가 없음
    git(s.env, s.work, "config", "branch.localup.remote", "origin")
    git(s.env, s.work, "config", "branch.localup.merge", "refs/heads/gone")
    blocked(s.work, "upstream(origin/gone) 원격 브랜치가 없음 — 가져오기 하거나 원격에서 지워졌는지 보세요")
    # 커밋 0개 저장소
    empty = s.tmp / "empty"
    git(s.env, s.tmp, "init", "-q", "-b", "main", str(empty))
    p = blocked(empty, "upstream 이 없음 — pull 할 수 없음(main)")
    assert p["head"] is None
    assert ArgvLog.merges(log) == []
    check_log(log)


def test_run_fast_forward_squash_reports_not_moved(scene):
    """설정 검사 뒤 `--squash` 가 끼어들면 git 은 빨리감기 대신 인덱스만 채운다 — 실패로 알린다."""
    s = scene
    log = ArgvLog.start()
    start = head(s)
    new = remote_commit(s, "nf.txt", "remote nf")
    git(s.env, s.work, "config", "branch.main.mergeoptions", "--squash")
    r = gbwrite.run_fast_forward(s.work, new)                       # pull() 의 설정 검사를 건너뛰고
    assert r["ok"] is False and r["aborted"] is False and r["failure"] == "error" and r["newHead"] == start
    assert "squash" in r["output"] and head(s) == start
    check_log(log)


def test_run_fast_forward_timeout_after_head_moved(scene, monkeypatch):
    s = scene
    new = remote_commit(s, "nf.txt", "remote nf")
    real = gbgit.run

    def fake(path, args, **kw):
        if args[:2] == ["merge", "--ff-only"]:
            real(path, args, **kw)
            raise GitError(504, "git 시간 초과: merge", output="")
        return real(path, args, **kw)

    monkeypatch.setattr(gbgit, "run", fake)
    r = gbwrite.run_fast_forward(s.work, new)
    assert r["ok"] is True and r["timedOut"] is True and r["newHead"] == new and r["fastForward"] is True


# ---------------------------------------------------------------- pull.ff · pull.rebase 설정을 따른다

def _diverge(s):
    """원격과 로컬이 각자 커밋 — 머지 커밋이 필요한 Pull."""
    commit_file(s.env, s.work, "local.txt", "local")
    return remote_commit(s, "nf.txt", "remote nf")


def _blocked_both(s, reason_part: str):
    """미리보기가 막고(reason 에 reason_part), 실행 POST 도 409 — HEAD 는 그대로."""
    h = head(s)
    p = gbwrite.pull_preview(s.work)
    assert p["canMerge"] is False and reason_part in p["reason"], p["reason"]
    e = raises(409, gbwrite.pull, s.work, "main", h, p["fromSha"])
    assert reason_part in e.msg, e.msg
    assert head(s) == h and status(s) == ""
    return p


@pytest.mark.parametrize("key, val, setup", [
    ("pull.rebase", "true", ()),
    ("pull.rebase", "merges", ()),
    ("pull.rebase", "interactive", ()),
    ("branch.main.rebase", "true", ()),
    ("branch.main.rebase", "true", (("pull.rebase", "false"),)),       # 브랜치 키가 앞
])
def test_pull_blocked_by_rebase_setting(scene, key, val, setup):
    s = scene
    log = ArgvLog.start()
    _diverge(s)
    for k, v in setup:
        git(s.env, s.work, "config", k, v)
    git(s.env, s.work, "config", key, val)
    p = _blocked_both(s, f"이 브랜치는 pull 을 rebase 로 하도록 설정됨({key}={val}) — 이 화면은 rebase 하지 않는다")
    assert p["pullSettings"]["rebase"] == val
    assert ArgvLog.merges(log) == []
    check_log(log)


def test_pull_rebase_blocks_even_fast_forward(scene):
    s = scene
    remote_commit(s, "nf.txt", "remote nf")
    git(s.env, s.work, "config", "pull.rebase", "true")
    p = _blocked_both(s, "pull.rebase=true")
    assert p["canFastForward"] is True


def test_pull_branch_rebase_false_overrides_pull_rebase_true(scene):
    s = scene
    log = ArgvLog.start()
    new = remote_commit(s, "nf.txt", "remote nf")
    git(s.env, s.work, "config", "pull.rebase", "true")
    git(s.env, s.work, "config", "branch.main.rebase", "false")
    p = gbwrite.pull_preview(s.work)
    assert p["canMerge"] is True and p["reason"] is None
    assert p["pullSettings"] == {"ff": None, "rebase": "false"}
    _, r = pull_with(s, p)
    assert r["ok"] is True and head(s) == new
    check_log(log)


def test_pull_mergeoptions_block_beats_rebase_reason(scene):
    s = scene
    remote_commit(s, "nf.txt", "remote nf")
    git(s.env, s.work, "config", "branch.main.mergeoptions", "--no-commit")
    git(s.env, s.work, "config", "pull.rebase", "true")
    p = gbwrite.pull_preview(s.work)
    assert "branch.main.mergeoptions" in p["reason"]
    e = raises(409, gbwrite.pull, s.work, "main", p["head"], p["fromSha"])
    assert "branch.main.mergeoptions" in e.msg


def test_pull_ff_only_setting(scene):
    s = scene
    log = ArgvLog.start()
    git(s.env, s.work, "config", "pull.ff", "only")
    start = head(s)
    new = remote_commit(s, "nf.txt", "remote nf")
    p = gbwrite.pull_preview(s.work)                                # 빨리감기는 된다
    assert p["ffMode"] == "ff-only" and p["fastForward"] is True and p["canMerge"] is True
    assert p["pullSettings"] == {"ff": "only", "rebase": None}
    _, r = pull_with(s, p)
    assert r["ok"] is True and r["fastForward"] is True and head(s) == new
    # 갈라지면 머지 커밋이 필요 — 막는다
    git(s.env, s.work, "reset", "-q", "--hard", start)
    commit_file(s.env, s.work, "local.txt", "local")
    local = head(s)
    before = len(log)
    _blocked_both(s, "설정상 Pull 은 빨리감기만(pull.ff=only)인데 이 Pull 은 빨리감기가 안 됨")
    assert head(s) == local and ArgvLog.merges(log[before:]) == []
    check_log(log)


def test_pull_ff_only_overrides_merge_ff_false(scene):
    """merge.ff=false 라도 pull.ff=only 가 Pull 을 덮는다 — 빨리감기는 허용, 갈라짐은 막힘."""
    s = scene
    git(s.env, s.work, "config", "merge.ff", "false")
    git(s.env, s.work, "config", "pull.ff", "only")
    start = head(s)
    new = remote_commit(s, "nf.txt", "remote nf")
    p = gbwrite.pull_preview(s.work)
    assert p["ffMode"] == "ff-only" and p["fastForward"] is True and p["canMerge"] is True
    _, r = pull_with(s, p)
    assert r["ok"] is True and r["fastForward"] is True and head(s) == new
    git(s.env, s.work, "reset", "-q", "--hard", start)
    commit_file(s.env, s.work, "local.txt", "local")
    _blocked_both(s, "pull.ff=only")


def test_pull_ff_false_makes_merge_commit(scene):
    s = scene
    log = ArgvLog.start()
    start = head(s)
    new = remote_commit(s, "nf.txt", "remote nf")                   # 빨리감기 가능한데
    git(s.env, s.work, "config", "pull.ff", "false")
    p = gbwrite.pull_preview(s.work)
    assert p["canFastForward"] is True and p["fastForward"] is False and p["ffMode"] == "no-ff"
    assert p["canMerge"] is True and p["pullSettings"] == {"ff": "false", "rebase": None}
    before = len(log)
    _, r = pull_with(s, p)
    assert r["ok"] is True and r["fastForward"] is False
    msg = "Merge remote-tracking branch 'origin/main' into main"
    assert git(s.env, s.work, "log", "-1", "--format=%s") == msg
    assert git(s.env, s.work, "rev-parse", "HEAD^1") == start and git(s.env, s.work, "rev-parse", "HEAD^2") == new
    assert [a[3:] for a in ArgvLog.merges(log[before:])] == [
        ["merge", "--no-autostash", "--no-ff", "--no-edit", "-m", msg, "--end-of-options", new]]
    assert status(s) == ""
    check_log(log)


def test_pull_ff_true_overrides_merge_ff_false(scene):
    s = scene
    new = remote_commit(s, "nf.txt", "remote nf")
    git(s.env, s.work, "config", "merge.ff", "false")
    git(s.env, s.work, "config", "pull.ff", "true")
    p = gbwrite.pull_preview(s.work)
    assert p["ffMode"] == "ff" and p["fastForward"] is True
    _, r = pull_with(s, p)
    assert r["ok"] is True and r["fastForward"] is True and head(s) == new


def test_pull_ff_false_dirty_blocked(scene):
    """ff=false 면 빨리감기 상황도 머지 커밋이라 커밋 안 한 변경이 있으면 막는다."""
    s = scene
    remote_commit(s, "nf.txt", "remote nf")
    git(s.env, s.work, "config", "pull.ff", "false")
    (s.work / "f.txt").write_text("mine\n")
    p = gbwrite.pull_preview(s.work)
    assert p["canMerge"] is False and "머지 커밋이 필요한 pull" in p["reason"]
    e = raises(409, gbwrite.pull, s.work, "main", p["head"], p["fromSha"])
    assert "머지 커밋이 필요한 pull" in e.msg


def test_pull_settings_in_empty_preview_and_unset(scene):
    s = scene
    p = gbwrite.pull_preview(s.work)
    assert p["pullSettings"] == {"ff": None, "rebase": None}
    git(s.env, s.work, "checkout", "-q", "--detach")
    git(s.env, s.work, "config", "pull.ff", "only")
    p = gbwrite.pull_preview(s.work)
    assert p["canMerge"] is False and p["pullSettings"] == {"ff": "only", "rebase": None}


# ---------------------------------------------------------------- rebase 판정은 거부 목록(모르는 값·값 없음도 막는다)

def _valueless(s, section: str, name: str) -> None:
    """설정 파일에 `[section]\n\tname` 을 값 없이 적는다 — git 은 참으로 읽고 `config --get` 은 빈 줄을 낸다."""
    cfg = git(s.env, s.work, "rev-parse", "--path-format=absolute", "--git-path", "config")
    with open(cfg, "a") as f:
        f.write(f"[{section}]\n\t{name}\n")


@pytest.mark.parametrize("val", ["preserve", "i", "m", "yes", "TRUE"])
def test_pull_blocked_by_any_rebase_value_not_false(scene, val):
    """허용 목록이 아니라 거부 목록 — `false|no|off|0` 밖은 다 rebase 로 본다(git 이 없앤 `preserve` 도)."""
    s = scene
    log = ArgvLog.start()
    _diverge(s)
    git(s.env, s.work, "config", "pull.rebase", val)
    p = _blocked_both(s, f"이 브랜치는 pull 을 rebase 로 하도록 설정됨(pull.rebase={val})")
    assert p["pullSettings"]["rebase"] == val
    assert ArgvLog.merges(log) == []


def test_pull_blocked_by_valueless_rebase(scene):
    s = scene
    log = ArgvLog.start()
    _diverge(s)
    _valueless(s, "pull", "rebase")
    p = _blocked_both(s, "이 브랜치는 pull 을 rebase 로 하도록 설정됨(pull.rebase 값 없이 적힘 — git 은 참으로 읽는다)")
    assert p["pullSettings"]["rebase"] == ""
    assert ArgvLog.merges(log) == []


@pytest.mark.parametrize("val", ["false", "No", "off", "0"])
def test_pull_rebase_false_values_still_merge(scene, val):
    """두 상태 — 거짓 값과 키 없음은 그대로 머지로 간다."""
    s = scene
    _diverge(s)
    git(s.env, s.work, "config", "pull.rebase", val)
    p = gbwrite.pull_preview(s.work)
    assert p["canMerge"] is True and p["reason"] is None
    _, r = pull_with(s, p)
    assert r["ok"] is True and r["fastForward"] is False


# ---------------------------------------------------------------- pull.ff=true 는 merge.ff·mergeoptions 의 --ff-only 를 덮는다

@pytest.mark.parametrize("setting", [("merge.ff", "only"), ("branch.main.mergeoptions", "--ff-only")])
def test_pull_ff_true_overrides_ff_only_on_diverged(scene, setting):
    """미리보기가 허용한 갈라진 Pull 을 git 도 받는다 — `--ff` 를 붙여 git pull 처럼 설정의 빨리감기만을 덮는다."""
    s = scene
    log = ArgvLog.start()
    start = head(s)
    new = _diverge(s)
    local = head(s)
    git(s.env, s.work, "config", *setting)
    git(s.env, s.work, "config", "pull.ff", "true")
    p = gbwrite.pull_preview(s.work)
    assert p["ffMode"] == "ff" and p["canFastForward"] is False and p["canMerge"] is True, p["reason"]
    before = len(log)
    _, r = pull_with(s, p)
    assert r["ok"] is True and r["fastForward"] is False, r
    msg = "Merge remote-tracking branch 'origin/main' into main"
    assert git(s.env, s.work, "rev-parse", "HEAD^1") == local and git(s.env, s.work, "rev-parse", "HEAD^2") == new
    assert [a[3:] for a in ArgvLog.merges(log[before:])] == [
        ["merge", "--no-autostash", "--ff", "--no-edit", "-m", msg, "--end-of-options", new]]
    assert start != local and status(s) == ""
    check_log(log)


def test_pull_valueless_ff_is_true(scene):
    s = scene
    _diverge(s)
    git(s.env, s.work, "config", "merge.ff", "only")
    _valueless(s, "pull", "ff")
    p = gbwrite.pull_preview(s.work)
    assert p["pullSettings"]["ff"] == "" and p["ffMode"] == "ff" and p["canMerge"] is True
    _, r = pull_with(s, p)
    assert r["ok"] is True and r["fastForward"] is False


def test_merge_ff_only_without_pull_ff_still_blocks_diverged(scene):
    """두 상태 — `pull.ff` 가 없으면 merge.ff=only 가 갈라진 Pull 을 그대로 막는다."""
    s = scene
    _diverge(s)
    git(s.env, s.work, "config", "merge.ff", "only")
    _blocked_both(s, "설정상 빨리감기만 허용")
