"""gbwrite 머지 — 설정 읽기·미리보기(충돌 예측)·실행(`--no-autostash`)·실패면 자동 취소."""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)

import gbwrite  # noqa: E402
from gbfixture import ArgvLog, check_log, git, scene, sha_of  # noqa: E402,F401
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)
from gbgit import GitError  # noqa: E402


def raises(status, fn, *args):
    with pytest.raises(GitError) as e:
        fn(*args)
    assert e.value.status == status, e.value.msg
    return e.value


def head(s) -> str:
    return sha_of(s, "HEAD")


def status(s) -> str:
    return git(s.env, s.work, "status", "--porcelain")


def merge_head_exists(cwd, env) -> bool:
    p = git(env, cwd, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD")
    return os.path.exists(p)


def subjects(rows) -> list[str]:
    return [c["subject"] for c in rows]


def run_merge_with(s, from_ref, into="main"):
    """미리보기 값 그대로 실행한다."""
    p = gbwrite.merge_preview(s.work, from_ref)
    return p, gbwrite.merge(s.work, from_ref, into, p["head"], p["fromSha"])


def test_merge_fast_forward(scene):
    s = scene
    log = ArgvLog.start()
    main, feature = head(s), sha_of(s, "refs/heads/feature")
    p = gbwrite.merge_preview(s.work, "refs/heads/feature")
    assert p["into"] == "main" and p["from"] == "refs/heads/feature"
    assert p["fromRef"] == "refs/heads/feature" and p["fromLabel"] == "feature"
    assert p["head"] == main and p["fromSha"] == feature
    assert p["ffMode"] == "ff" and p["fastForward"] is True and p["canFastForward"] is True
    assert p["commitCount"] == 2 and subjects(p["commits"]) == ["feature two", "feature one"]
    assert [f["path"] for f in p["files"]] == ["feat.txt"] and p["files"][0]["status"] == "A"
    assert p["conflicts"] == [] and p["dirty"] == []
    assert p["canMerge"] is True and p["reason"] is None and p["busy"] is None
    before = len(log)
    r = gbwrite.merge(s.work, "refs/heads/feature", "main", main, feature)
    assert r["ok"] is True and r["fastForward"] is True and r["newHead"] == feature
    assert head(s) == feature and status(s) == ""
    assert ArgvLog.merges(log[before:]) and [a[3:] for a in ArgvLog.merges(log[before:])] == [
        ["merge", "--no-autostash", "--no-edit", "-m", "Merge branch 'feature' into main",
         "--end-of-options", feature]]
    check_log(log)


def test_merge_commit_from_remote(scene):
    s = scene
    log = ArgvLog.start()
    main, side = head(s), sha_of(s, "refs/remotes/origin/side")
    p, r = run_merge_with(s, "refs/remotes/origin/side")
    assert p["fromRef"] == "refs/remotes/origin/side" and p["fromLabel"] == "origin/side"
    assert p["fastForward"] is False and p["canFastForward"] is False and p["conflicts"] == []
    assert p["canMerge"] is True
    assert r["ok"] is True and r["fastForward"] is False and r["newHead"] == head(s)
    parents = git(s.env, s.work, "rev-list", "--parents", "-n1", "HEAD").split()
    assert len(parents) == 3 and parents[1:] == [main, side]
    assert git(s.env, s.work, "log", "-1", "--format=%s") == "Merge remote-tracking branch 'origin/side' into main"
    assert status(s) == ""
    check_log(log)


def test_merge_full_ref_beats_same_name_tag(scene):
    s = scene
    log = ArgvLog.start()
    init = sha_of(s, "refs/tags/v0")
    git(s.env, s.work, "tag", "feature", init)                    # 브랜치와 같은 이름의 태그
    feature = sha_of(s, "refs/heads/feature")
    tag = gbwrite.merge_preview(s.work, "refs/tags/feature")
    assert tag["fromRef"] == "refs/tags/feature" and tag["fromSha"] == init
    assert tag["commitCount"] == 0 and tag["canMerge"] is False
    p, r = run_merge_with(s, "refs/heads/feature")
    assert p["fromRef"] == "refs/heads/feature" and p["fromSha"] == feature and p["fastForward"] is True
    assert r["ok"] is True and head(s) == feature
    check_log(log)


def test_merge_message_nouns(scene):
    s = scene
    log = ArgvLog.start()
    assert gbwrite.merge_message("refs/heads/side", "side", "main") == "Merge branch 'side' into main"
    assert (gbwrite.merge_message("refs/remotes/origin/side", "origin/side", "main")
            == "Merge remote-tracking branch 'origin/side' into main")
    assert gbwrite.merge_message("refs/tags/tside", "tside", "main") == "Merge tag 'tside' into main"
    assert gbwrite.merge_message(None, "abc12345", "main") == "Merge commit 'abc12345' into main"
    # 태그에서 — 머지 커밋 제목이 tag
    git(s.env, s.work, "tag", "tside", "refs/heads/side")
    p, r = run_merge_with(s, "refs/tags/tside")
    assert p["fromLabel"] == "tside" and r["ok"] is True and r["fastForward"] is False
    assert git(s.env, s.work, "log", "-1", "--format=%s") == "Merge tag 'tside' into main"
    # 충돌 날 브랜치는 막힘
    assert gbwrite.merge_preview(s.work, "refs/heads/conflict")["canMerge"] is False
    # other(init 에서) ← side 는 빨리감기
    git(s.env, s.work, "checkout", "-q", "-b", "other", "refs/tags/v0")
    p, r = run_merge_with(s, "refs/heads/side", "other")
    assert p["into"] == "other" and p["fastForward"] is True and r["fastForward"] is True
    assert head(s) == sha_of(s, "refs/heads/side")
    # other2(origin/main 에서) ← side 는 머지 커밋, 제목이 branch
    git(s.env, s.work, "checkout", "-q", "-b", "other2", "refs/remotes/origin/main")
    p, r = run_merge_with(s, "refs/heads/side", "other2")
    assert r["ok"] is True and r["fastForward"] is False
    assert git(s.env, s.work, "log", "-1", "--format=%s") == "Merge branch 'side' into other2"
    check_log(log)


def test_merge_full_ref_validation(scene):
    s = scene
    log = ArgvLog.start()
    main, feature = head(s), sha_of(s, "refs/heads/feature")
    bad = ["refs/heads/nope", "refs/heads/../x", "refs/notes/commits", "refs/heads/feature~1",
           "refs/heads/feature^{tree}", "refs/stash", "refs/heads/", "refs/heads/-x",
           "--abort", "-x", "", None, 5, "main\nx"]
    for ref in bad:
        raises(400, gbwrite.merge_preview, s.work, ref)
        raises(400, gbwrite.merge, s.work, ref, "main", main, feature)
    assert ArgvLog.merges(log) == [] and head(s) == main
    check_log(log)


def test_merge_into_branch_recheck(scene):
    s = scene
    log = ArgvLog.start()
    p = gbwrite.merge_preview(s.work, "refs/heads/feature")
    git(s.env, s.work, "checkout", "-q", "-b", "main2")            # 같은 sha, 다른 브랜치
    e = raises(409, gbwrite.merge, s.work, "refs/heads/feature", "main", p["head"], p["fromSha"])
    assert e.msg == "미리보기 뒤에 현재 브랜치가 바뀜(main → main2) — 다시 미리보기 하세요"
    assert sha_of(s, "refs/heads/main2") == p["head"] and sha_of(s, "refs/heads/main") == p["head"]
    for into in (None, "", 5):
        e = raises(400, gbwrite.merge, s.work, "refs/heads/feature", into, p["head"], p["fromSha"])
        assert e.msg == "expectInto 가 필요함"
    assert ArgvLog.merges(log) == []
    check_log(log)


def test_merge_settings_values(scene):
    s = scene
    cfg = lambda *a: git(s.env, s.work, "config", *a)                         # noqa: E731
    assert gbwrite.merge_settings(s.work, "main") == {"ffMode": "ff", "blocked": None, "squash": False}
    assert gbwrite.merge_settings(s.work, None)["ffMode"] == "ff"
    for v, mode in (("only", "ff-only"), ("false", "no-ff"), ("no", "no-ff"), ("off", "no-ff"),
                    ("0", "no-ff"), ("true", "ff")):
        cfg("merge.ff", v)
        assert gbwrite.merge_settings(s.work, "main")["ffMode"] == mode, v
    cfg("merge.ff", "false")
    cfg("branch.main.mergeoptions", "--no-ff --ff-only")
    assert gbwrite.merge_settings(s.work, "main")["ffMode"] == "ff-only"     # 뒤엣것이 이긴다
    assert gbwrite.merge_settings(s.work, "side")["ffMode"] == "no-ff"       # 다른 브랜치엔 안 걸림
    cfg("branch.main.mergeoptions", "'--ff'")
    assert gbwrite.merge_settings(s.work, "main")["ffMode"] == "ff"          # 따옴표를 뗀다
    cfg("branch.main.mergeoptions", '"--squash"')
    assert gbwrite.merge_settings(s.work, "main") == {"ffMode": "no-ff", "blocked": "--squash", "squash": True}
    cfg("branch.main.mergeoptions", "--no-commit --ff")
    assert gbwrite.merge_settings(s.work, "main") == {"ffMode": "ff", "blocked": "--no-commit", "squash": False}


def test_merge_respects_merge_ff_and_mergeoptions(scene):
    s = scene
    log = ArgvLog.start()
    cfg = lambda *a: git(s.env, s.work, "config", *a)                         # noqa: E731
    start = head(s)
    # merge.ff=false — 빨리감기 되는 머지도 머지 커밋
    cfg("merge.ff", "false")
    p, r = run_merge_with(s, "refs/heads/feature")
    assert p["ffMode"] == "no-ff" and p["canFastForward"] is True and p["fastForward"] is False
    assert p["canMerge"] is True and r["ok"] is True and r["fastForward"] is False
    assert len(git(s.env, s.work, "rev-list", "--parents", "-n1", "HEAD").split()) == 3
    assert cfg("--get", "merge.ff") == "false"                                 # 설정은 읽기만
    # mergeoptions --ff 가 merge.ff 를 덮는다
    git(s.env, s.work, "reset", "-q", "--hard", start)
    cfg("branch.main.mergeoptions", "--ff")
    p, r = run_merge_with(s, "refs/heads/feature")
    assert p["ffMode"] == "ff" and p["fastForward"] is True and r["fastForward"] is True
    # merge.ff=only + 빨리감기 안 되는 side — 미리보기가 막고 실행도 409
    git(s.env, s.work, "reset", "-q", "--hard", start)
    cfg("--unset", "branch.main.mergeoptions")
    cfg("merge.ff", "only")
    p = gbwrite.merge_preview(s.work, "refs/heads/side")
    assert p["ffMode"] == "ff-only" and p["canMerge"] is False
    assert p["reason"] == "설정상 빨리감기만 허용(merge.ff=only 또는 --ff-only)인데 이 머지는 빨리감기가 안 됨"
    e = raises(409, gbwrite.merge, s.work, "refs/heads/side", "main", p["head"], p["fromSha"])
    assert e.msg == "설정상 빨리감기만 허용인데 이 머지는 빨리감기가 안 됨" and head(s) == start
    # --no-commit 은 머지가 끝나지 않으니 막는다
    cfg("--unset", "merge.ff")
    cfg("branch.main.mergeoptions", "--no-commit")
    p = gbwrite.merge_preview(s.work, "refs/heads/side")
    assert p["canMerge"] is False
    assert p["reason"] == "branch.main.mergeoptions 에 --no-commit 가 있어 머지가 끝나지 않음 — 이 도구로 머지할 수 없음"
    e = raises(409, gbwrite.merge, s.work, "refs/heads/side", "main", p["head"], p["fromSha"])
    assert e.msg == "branch.main.mergeoptions 에 --no-commit 가 있어 머지할 수 없음"
    assert head(s) == start and status(s) == "" and not merge_head_exists(s.work, s.env)
    check_log(log)


def test_merge_hook_failure_error(scene):
    s = scene
    log = ArgvLog.start()
    hook = s.work / ".git" / "hooks" / "pre-merge-commit"
    hook.write_text("#!/bin/sh\necho HOOKFAIL\nexit 1\n")
    hook.chmod(0o755)
    start = head(s)
    _, r = run_merge_with(s, "refs/remotes/origin/side")
    assert r["ok"] is False and r["aborted"] is True and r["failure"] == "error" and r["conflicts"] == []
    assert "HOOKFAIL" in r["output"]
    assert head(s) == start and status(s) == "" and not merge_head_exists(s.work, s.env)
    check_log(log)


def test_run_merge_stopped_before_commit_aborts(scene):
    """rc 0 이어도 MERGE_HEAD 가 남으면(검사 뒤 `--no-commit` 이 끼어든 경우) 끝난 머지가 아니다 — 취소한다."""
    s = scene
    log = ArgvLog.start()
    start = head(s)
    git(s.env, s.work, "config", "branch.main.mergeoptions", "--no-commit")
    r = gbwrite.run_merge(s.work, sha_of(s, "refs/heads/side"), "m")    # merge() 의 설정 검사를 건너뛰고
    assert r["ok"] is False and r["aborted"] is True and r["failure"] == "error" and r["conflicts"] == []
    assert head(s) == start and status(s) == "" and not merge_head_exists(s.work, s.env)
    check_log(log)


def test_run_merge_squash_stopped_resets(scene):
    """rc 0 이고 MERGE_HEAD 없이 SQUASH_MSG 만 남으면(검사 뒤 `--squash` 가 끼어든 경우) 커밋이 안 생긴 것 —
    `reset --merge` 로 머지 전으로 되돌리고 추적 안 된 파일은 그대로 둔다. 빨리감기·3-way 둘 다."""
    s = scene
    log = ArgvLog.start()
    start = head(s)
    (s.work / "u.txt").write_text("untracked\n")
    git(s.env, s.work, "config", "branch.main.mergeoptions", "--squash")
    squash_msg = git(s.env, s.work, "rev-parse", "--path-format=absolute", "--git-path", "SQUASH_MSG")
    for ref in ("refs/heads/side", "refs/heads/feature"):                    # 3-way, 빨리감기
        r = gbwrite.run_merge(s.work, sha_of(s, ref), "m")
        assert r["ok"] is False and r["aborted"] is True and r["failure"] == "error", ref
        assert r["conflicts"] == [] and "squash" in r["output"] and "reset --merge" in r["output"]
        assert head(s) == start and status(s) == "?? u.txt" and not os.path.exists(squash_msg)
        assert (s.work / "u.txt").read_text() == "untracked\n"
    assert [a[3:] for a in log if a[3:4] == ["reset"]] == [["reset", "--merge"]] * 2
    check_log(log)


def _squash_msg_path(s) -> str:
    return git(s.env, s.work, "rev-parse", "--path-format=absolute", "--git-path", "SQUASH_MSG")


def _stale_squash_msg(s) -> tuple[str, bytes, int]:
    """1시간 전 옛 SQUASH_MSG(앞선 squash 가 남긴 것)를 두고 (경로, 바이트, mtime_ns) 를 돌려준다."""
    path = _squash_msg_path(s)
    with open(path, "wb") as f:
        f.write(b"Squashed commit of the following:\n\nold stuff\n")
    old = os.stat(path).st_mtime_ns - 3600 * 10**9
    os.utime(path, ns=(old, old))
    with open(path, "rb") as f:
        return path, f.read(), os.stat(path).st_mtime_ns


def test_stale_squash_msg_does_not_hide_new_squash(scene):
    """옛 SQUASH_MSG 가 이미 있어도 이번 실행 중 `--squash` 가 끼어들면(mtime 이 바뀜) 판정된다 — 성공으로 답하지 않고
    `reset --merge` 로 되돌린다. 반대로 squash 가 안 낀 보통 머지는 옛 SQUASH_MSG 를 건드리지 않는다."""
    s = scene
    log = ArgvLog.start()
    start = head(s)
    path, _, _ = _stale_squash_msg(s)
    git(s.env, s.work, "config", "branch.main.mergeoptions", "--squash")
    r = gbwrite.run_merge(s.work, sha_of(s, "refs/heads/side"), "m")
    assert r["ok"] is False and r["aborted"] is True and r["failure"] == "error" and "squash" in r["output"]
    assert head(s) == start and status(s) == ""
    assert [a[3:] for a in log if a[3:4] == ["reset"]] == [["reset", "--merge"]]
    check_log(log)
    # 빨리감기 쪽 — 같은 판정(되돌리지는 않고 실패로 알린다)
    path, _, _ = _stale_squash_msg(s)
    r = gbwrite.run_fast_forward(s.work, sha_of(s, "refs/heads/feature"))
    assert r["ok"] is False and "squash" in r["output"] and head(s) == start


def test_plain_merge_leaves_stale_squash_msg_alone(scene):
    s = scene
    path, data, mtime = _stale_squash_msg(s)
    r = gbwrite.run_merge(s.work, sha_of(s, "refs/heads/side"), "m")
    assert r["ok"] is True and "squash" not in r["output"].lower()
    with open(path, "rb") as f:
        assert f.read() == data
    assert os.stat(path).st_mtime_ns == mtime


def _timeout_after(monkeypatch, really_run: bool):
    """머지 명령만 시간 초과(504)로 바꾼다 — really_run 이면 실제로 돌린 뒤(HEAD 가 옮겨진 뒤) 던진다."""
    import gbgit
    real = gbgit.run

    def fake(path, args, **kw):
        if args[:2] == ["merge", "--no-autostash"]:
            if really_run:
                real(path, args, **kw)
            raise GitError(504, "git 시간 초과: merge", output="partial")
        return real(path, args, **kw)
    monkeypatch.setattr(gbgit, "run", fake)


def test_run_merge_timeout_after_head_moved(scene, monkeypatch):
    s = scene
    start, feature = head(s), sha_of(s, "refs/heads/feature")
    _timeout_after(monkeypatch, really_run=True)
    r = gbwrite.run_merge(s.work, feature, "m")
    assert r["ok"] is True and r["timedOut"] is True and r["newHead"] == feature and r["fastForward"] is True
    assert "시간 초과" in r["output"] and "HEAD" in r["output"] and head(s) == feature != start


def test_run_merge_timeout_before_head_moved(scene, monkeypatch):
    s = scene
    start = head(s)
    _timeout_after(monkeypatch, really_run=False)
    r = gbwrite.run_merge(s.work, sha_of(s, "refs/heads/feature"), "m")
    assert r["ok"] is False and r["aborted"] is False and r["failure"] == "error" and r["overlap"] == []
    assert "timedOut" not in r and "시간 초과" in r["output"] and head(s) == start


def test_merge_no_common_ancestor(scene):
    s = scene
    log = ArgvLog.start()
    git(s.env, s.work, "checkout", "-q", "--orphan", "orph")
    git(s.env, s.work, "rm", "-rqf", ".")
    (s.work / "o.txt").write_text("o\n")
    git(s.env, s.work, "add", "o.txt")
    git(s.env, s.work, "commit", "-q", "-m", "orph")
    git(s.env, s.work, "checkout", "-q", "main")
    start = head(s)
    p = gbwrite.merge_preview(s.work, "refs/heads/orph")
    assert p["commitCount"] == 1 and p["canMerge"] is False
    assert p["reason"] == "공통 조상이 없는 브랜치 — 이 도구로 머지할 수 없음"
    assert p["files"] == [] and p["conflicts"] == []
    assert not [a for a in log if a[3:4] == ["merge-tree"]]                  # 조상이 없으면 예측도 안 한다
    # 실행은 따로 막지 않는다 — git 이 거부하고 아무것도 안 바뀐다
    r = gbwrite.merge(s.work, "refs/heads/orph", "main", p["head"], p["fromSha"])
    assert r["ok"] is False and r["aborted"] is False and r["failure"] == "error"
    assert "unrelated" in r["output"] and head(s) == start and status(s) == ""
    check_log(log)


def test_merge_preview_predicts_conflict(scene):
    s = scene
    log = ArgvLog.start()
    start = head(s)
    p = gbwrite.merge_preview(s.work, "refs/heads/conflict")
    assert p["conflicts"] == ["f.txt"] and p["canMerge"] is False
    assert p["reason"] == "충돌 예상 1개 파일 — 이 도구에는 충돌 해결 화면이 없음"
    assert head(s) == start and status(s) == "" and not merge_head_exists(s.work, s.env)
    assert ArgvLog.merges(log) == []
    tree = [a[3:] for a in log if a[3:4] == ["merge-tree"]]
    assert tree == [["merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", start, p["fromSha"]]]
    check_log(log)


def test_merge_runtime_conflict_aborts(scene):
    s = scene
    log = ArgvLog.start()
    start, conflict = head(s), sha_of(s, "refs/heads/conflict")
    r = gbwrite.merge(s.work, "refs/heads/conflict", "main", start, conflict)   # 미리보기 없이
    assert r["ok"] is False and r["aborted"] is True and r["failure"] == "conflict"
    assert r["conflicts"] == ["f.txt"] and "CONFLICT" in r["output"]
    assert head(s) == start and status(s) == "" and not merge_head_exists(s.work, s.env)
    assert [a for a in log if a[3:5] == ["merge", "--abort"]] and ArgvLog.merges(log)
    check_log(log)


def test_merge_no_merge_head_overlap(scene):
    s = scene
    log = ArgvLog.start()
    start = head(s)
    (s.work / "side.txt").write_text("mine\n")                     # 머지가 만들 파일과 같은 이름, 추적 안 됨
    p, r = run_merge_with(s, "refs/heads/side")
    assert p["dirty"] == [] and p["canMerge"] is True              # 추적 안 된 파일은 미리보기가 모른다
    assert r["ok"] is False and r["aborted"] is False and r["failure"] == "error"
    assert r["conflicts"] == [] and r["overlap"] == ["side.txt"]
    assert "untracked" in r["output"] and "overwritten" in r["output"]
    assert (s.work / "side.txt").read_text() == "mine\n" and head(s) == start
    assert not merge_head_exists(s.work, s.env)
    assert [a for a in log if a[3:5] == ["merge", "--abort"]] == []
    check_log(log)


def test_parse_overlap():
    out = ("error: Your local changes to the following files would be overwritten by merge:\n"
           "\tf.txt\n\tdir/g.txt\n"
           "Please commit your changes or stash them before you merge.\n"
           "error: The following untracked working tree files would be overwritten by checkout:\n"
           "\tu.txt\n\tf.txt\n"
           "Aborting\n")
    assert gbwrite.parse_overlap(out) == ["f.txt", "dir/g.txt", "u.txt"]
    assert gbwrite.parse_overlap("") == [] and gbwrite.parse_overlap("\tx\nAborting\n") == []


def test_merge_dirty_tracked_refused(scene):
    s = scene
    log = ArgvLog.start()
    start = head(s)
    (s.work / "u.txt").write_text("untracked\n")
    p = gbwrite.merge_preview(s.work, "refs/heads/feature")
    assert p["dirty"] == [] and p["canMerge"] is True               # 추적 안 된 파일은 괜찮다
    (s.work / "f.txt").write_text("changed\n")
    p = gbwrite.merge_preview(s.work, "refs/heads/feature")
    assert p["dirty"] == ["f.txt"] and p["canMerge"] is False
    assert p["reason"] == "추적 파일 변경 1개 — 정리한 뒤 머지하세요"
    e = raises(409, gbwrite.merge, s.work, "refs/heads/feature", "main", p["head"], p["fromSha"])
    assert e.msg == "추적 파일 변경이 있어 거부: f.txt" and e.extra["dirty"] == ["f.txt"]
    assert (s.work / "f.txt").read_text() == "changed\n" and head(s) == start
    assert ArgvLog.merges(log) == []
    check_log(log)


def test_merge_expect_mismatch_409(scene):
    s = scene
    log = ArgvLog.start()
    p = gbwrite.merge_preview(s.work, "refs/heads/feature")
    other = sha_of(s, "refs/heads/side")
    e = raises(409, gbwrite.merge, s.work, "refs/heads/feature", "main", other, p["fromSha"])
    assert e.msg == "미리보기 뒤에 현재 브랜치가 바뀜 — 다시 미리보기 하세요" and e.extra["current"] == p["head"]
    e = raises(409, gbwrite.merge, s.work, "refs/heads/feature", "main", p["head"], other)
    assert e.msg == "미리보기 뒤에 머지할 브랜치가 바뀜 — 다시 미리보기 하세요"
    assert e.extra["current"] == p["fromSha"]
    raises(400, gbwrite.merge, s.work, "--abort", "main", p["head"], p["fromSha"])
    for bad in (None, "", "abc", p["head"][:39], p["head"].upper(), p["head"] + "\n", "--force", 5):
        e = raises(400, gbwrite.merge, s.work, "refs/heads/feature", "main", bad, p["fromSha"])
        assert e.msg == "expectHead 가 필요함"
        e = raises(400, gbwrite.merge, s.work, "refs/heads/feature", "main", p["head"], bad)
        assert e.msg == "expectFrom 가 필요함"
    assert ArgvLog.merges(log) == [] and head(s) == p["head"]
    check_log(log)


def test_merge_already_contained_and_detached(scene):
    s = scene
    log = ArgvLog.start()
    p = gbwrite.merge_preview(s.work, "refs/tags/v0")
    assert p["commitCount"] == 0 and p["commits"] == [] and p["files"] == []
    assert p["canMerge"] is False and p["reason"] == "이미 현재 브랜치에 들어 있음"
    git(s.env, s.work, "checkout", "-q", "--detach")
    p = gbwrite.merge_preview(s.work, "refs/heads/feature")
    assert p["into"] is None and p["canMerge"] is False
    assert p["reason"] == "HEAD 가 브랜치에 있지 않음(detached) — 머지할 수 없음"
    e = raises(409, gbwrite.merge, s.work, "refs/heads/feature", "main", p["head"], p["fromSha"])
    assert e.msg == "HEAD 가 브랜치에 있지 않음(detached)"
    assert ArgvLog.merges(log) == []
    check_log(log)


def test_merge_busy_refused(scene):
    s = scene
    log = ArgvLog.start()
    start = head(s)
    lock = s.work / ".git" / "index.lock"
    lock.write_text("")
    p = gbwrite.merge_preview(s.work, "refs/heads/feature")
    assert p["busy"] == "index.lock 이 있음(다른 git 작업 중)" and p["canMerge"] is False
    assert p["reason"] == "쓰기 거부: index.lock 이 있음(다른 git 작업 중)"
    e = raises(409, gbwrite.merge, s.work, "refs/heads/feature", "main", p["head"], p["fromSha"])
    assert "index.lock" in e.msg
    lock.unlink()
    # 진행 중인 머지(사람이 하다 둔 것)
    git(s.env, s.work, "merge", "-q", "--no-ff", "--no-commit", "refs/remotes/origin/side")
    p = gbwrite.merge_preview(s.work, "refs/heads/feature")
    assert p["canMerge"] is False and p["reason"] == "쓰기 거부: 머지가 진행 중"
    e = raises(409, gbwrite.merge, s.work, "refs/heads/feature", "main", start, p["fromSha"])
    assert e.msg == "쓰기 거부: 머지가 진행 중"
    git(s.env, s.work, "merge", "--abort")
    # 작업 폴더는 자기 index.lock 을 본다 — work 는 영향 없음
    wt_lock = git(s.env, s.wt, "rev-parse", "--path-format=absolute", "--git-path", "index.lock")
    open(wt_lock, "w").close()
    wp = gbwrite.merge_preview(s.wt, "refs/heads/feature")
    assert wp["canMerge"] is False and "index.lock" in wp["reason"]
    e = raises(409, gbwrite.merge, s.wt, "refs/heads/feature", "wtbranch", wp["head"], wp["fromSha"])
    assert "index.lock" in e.msg
    assert gbwrite.merge_preview(s.work, "refs/heads/feature")["canMerge"] is True
    os.unlink(wt_lock)
    assert head(s) == start and ArgvLog.merges(log) == []
    check_log(log)


def test_merge_preview_detached_and_empty(scene):
    s = scene
    log = ArgvLog.start()
    git(s.env, s.work, "checkout", "-q", "--detach")
    p = gbwrite.merge_preview(s.work, "refs/heads/feature")
    assert p["canMerge"] is False and "detached" in p["reason"]
    empty = s.tmp / "empty"
    git(s.env, s.tmp, "init", "-q", "-b", "main", str(empty))
    for ref in ("refs/heads/main", "refs/heads/feature"):           # 커밋이 없으니 머지할 ref 도 없다
        p = gbwrite.merge_preview(empty, ref)
        assert p["canMerge"] is False and p["reason"] == "현재 브랜치에 커밋이 없음"
        assert p["into"] == "main" and p["head"] is None and p["fromSha"] is None
    # 꼴이 잘못된 입력은 빈 저장소에서도 400 — 「찾을 수 없음」만 막힘 까닭이 된다
    for ref in ("refs/heads/../x", "refs/notes/commits", "refs/heads/feature~1", "refs/heads/feature^{tree}",
                "refs/stash", "refs/heads/", "--abort", "-x", "", None, 5, "main\nx"):
        raises(400, gbwrite.merge_preview, empty, ref)
    assert gbwrite.merge_preview(empty, "refs/heads/-x")["reason"] == "현재 브랜치에 커밋이 없음"  # 꼴은 맞음
    # 원격 ref 만 가져온 빈 저장소 — 머지할 ref 는 풀리지만 받을 쪽에 커밋이 없다
    git(s.env, empty, "fetch", "-q", str(s.remote), "refs/heads/feature:refs/remotes/origin/feature")
    p = gbwrite.merge_preview(empty, "refs/remotes/origin/feature")
    assert p["canMerge"] is False and p["reason"] == "현재 브랜치에 커밋이 없음"
    assert p["fromSha"] == remote_feature(s)
    raises(409, gbwrite.merge, empty, "refs/remotes/origin/feature", "main", "0" * 40, p["fromSha"])
    assert ArgvLog.merges(log) == []
    check_log(log)


def remote_feature(s) -> str:
    return git(s.env, s.remote, "rev-parse", "refs/heads/feature")
