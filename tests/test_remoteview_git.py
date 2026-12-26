"""원격 보기 워크트리의 git 동작과 정리 예외(이슈 #1374 Task 4 — spec 5.1·5.2·5.7, 결정 6·7·8·11·61·62·71·72·84·97,
C25·C26·C27·C29).

지키는 것. ① 저장소마다 원격 보기는 하나이고 detached 다 — 로컬 브랜치·`refs/stash` 를 만들지 않고, 저장소에 새로
생기는 ref 는 보관 이름 공간(`refs/watchdog/remote-view/<키>/keep/<n>`) 하나다. ② 「고친 파일」은 `git status
--porcelain` 이고 무시 파일은 세지도 보관하지도 않으며 남는다. ③ 보관은 새 파일까지 담고 본체 쪽 `git gc
--prune=now` 뒤에도 되살아난다. 겹치면 아무것도 안 바꾼다. ④ 잠금 정보는 읽기만 하고 지우지 않는다. ⑤ 정리
도구(`safe_to_remove`)는 원격 보기를 전용 사유로 거절하고, `/live` 목록에는 없지만 `/o/<슬러그>` 로는 열린다.
시험은 임시 bare origin 과 복제본(결정 86, `helpers.remote_pair`)으로만 한다.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codeopen  # noqa: E402
import helpers  # noqa: E402
import livediff  # noqa: E402
import remoteview  # noqa: E402
import tracker  # noqa: E402
import workledger  # noqa: E402
import worktree_archive  # noqa: E402

git = helpers.git
KEY = "edge"


@pytest.fixture
def pair(tmp_path, monkeypatch):
    p = helpers.remote_pair(tmp_path)
    helpers.use_repo(monkeypatch, KEY, str(p.mine))
    (p.mine / ".gitignore").write_text("build/\n")
    git(p.mine, "add", ".gitignore")
    git(p.mine, "commit", "-q", "-m", "무시 목록")
    git(p.mine, "push", "-q", "origin", "develop")
    return p


def _fetch(pair):
    git(pair.mine, "fetch", "-q", "origin")


def _tip(pair, branch):
    return git(pair.mine, "rev-parse", f"origin/{branch}")


def _two_branches(pair):
    a = helpers.mate_push(pair, "for-a", {"a.txt": "a1\na2\na3\n"}, "a 올림")
    b = helpers.mate_push(pair, "for-b", {"b.txt": "b1\n"}, "b 올림", start="origin/develop")
    _fetch(pair)
    return a, b


def _rv(key=KEY):
    return remoteview.path_for(key)


def _refs(repo):
    """보관 이름 공간과 원격 추적 ref 밖의 모든 ref(이름·sha)."""
    out = git(repo, "for-each-ref", "--format=%(refname) %(objectname)")
    return sorted(line for line in out.splitlines()
                  if not line.startswith("refs/remotes/")
                  and not line.startswith(remoteview.KEEP_NS.format(key=KEY)))


# ── 자리·슬러그(C25) ─────────────────────────────────────────────────────────

def test_slug_passes_slug_re_and_not_folder_re():
    for k in ("edge", "claude"):
        s = remoteview.slug(k)
        assert s == f"remote-view-{k}"
        assert codeopen.SLUG_RE.match(s) and not workledger.FOLDER_RE.match(s) and not s.startswith("_gate-")


def test_path_for_is_under_registered_repo_and_none_for_unknown(pair):
    assert _rv() == os.path.join(str(pair.mine), ".worktrees", "remote-view-edge")
    assert remoteview.path_for("nope") is None
    assert remoteview.path_for("../x") is None
    assert remoteview.key_of_path(_rv()) == KEY
    assert remoteview.key_of_path(str(pair.mine)) is None


def test_state_file_sits_next_to_tracker_db_and_roundtrips(pair):
    p = remoteview.state_path(KEY)
    assert p == os.path.join(os.path.dirname(tracker.DB_PATH), "remote-view", "edge.json")
    st = remoteview.load(KEY)
    assert st == {"cur": None, "prev": None, "last_job": None, "last_failure": None,
                  "next_job": 1, "next_keep": 1}
    st["cur"] = {"branch": "origin/for-a", "sha": "0" * 40, "at": "2026-10-30T10:00:00"}
    remoteview.save(KEY, st)
    assert remoteview.load(KEY)["cur"]["branch"] == "origin/for-a"
    assert not [n for n in os.listdir(os.path.dirname(p)) if n != "edge.json"], "임시 파일이 남지 않는다"


def test_load_survives_broken_state_file(pair):
    p = remoteview.state_path(KEY)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write("{깨짐")
    assert remoteview.load(KEY)["next_job"] == 1


# ── 만들기·바꾸기(결정 6·7·8, C27) ──────────────────────────────────────────

def test_one_remote_view_per_repo_after_two_switches(pair):
    a, b = _two_branches(pair)
    assert not remoteview.listed(KEY) and remoteview.head(KEY) == ""
    remoteview.ensure(KEY, a)
    assert remoteview.listed(KEY) and remoteview.head(KEY) == a
    remoteview.switch_files(KEY, b)
    remoteview.ensure(KEY, b)                     # 이미 있으면 아무것도 안 한다
    remoteview.switch_files(KEY, a)
    lines = [ln for ln in git(pair.mine, "worktree", "list", "--porcelain").splitlines()
             if ln.startswith("worktree ") and "remote-view" in ln]
    assert len(lines) == 1
    assert remoteview.head(KEY) == a


def test_ensure_skips_repo_hooks(pair):
    a, _b = _two_branches(pair)
    hooks = pair.mine / "hooks-here"
    hooks.mkdir()
    for name in ("post-checkout", "reference-transaction"):
        h = hooks / name
        h.write_text(f"#!/bin/sh\necho {name} >> '{pair.mine}/hook-ran'\n")
        h.chmod(0o755)
    git(pair.mine, "config", "core.hooksPath", str(hooks))
    remoteview.ensure(KEY, a)
    remoteview.switch_files(KEY, _tip(pair, "for-b"))
    assert not (pair.mine / "hook-ran").exists()


def test_detached_and_no_local_branch_or_seen_ref(pair):
    a, b = _two_branches(pair)
    before = _refs(pair.mine)
    remoteview.ensure(KEY, a)
    (pair.mine / ".worktrees" / "remote-view-edge" / "a.txt").write_text("고침\n")
    remoteview.keep(KEY, "origin/for-a")
    remoteview.switch_files(KEY, b)
    after = _refs(pair.mine)
    assert after == before
    rc_detached = os.system(f"git -C '{_rv()}' symbolic-ref -q HEAD >/dev/null")
    assert rc_detached != 0, "HEAD 는 detached 다"
    assert git(pair.mine, "for-each-ref", "refs/stash") == ""


def test_ensure_rejects_non_sha_and_reports_git_failure(pair):
    with pytest.raises(ValueError):
        remoteview.ensure(KEY, "origin/for-a")
    with pytest.raises(remoteview.RemoteViewError) as e:
        remoteview.ensure(KEY, "f" * 40)          # 없는 커밋
    assert "\n" not in str(e.value) and str(e.value)
    assert not remoteview.listed(KEY)


def test_ensure_recreates_registered_but_deleted_folder(pair):
    a, _b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    import shutil
    shutil.rmtree(_rv())
    remoteview.ensure(KEY, a)
    assert remoteview.head(KEY) == a


# ── 고친 파일(결정 71) ──────────────────────────────────────────────────────

def test_dirty_counts_porcelain_not_ignored(pair):
    a, _b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    rv = _rv()
    assert remoteview.dirty(KEY) == []
    with open(os.path.join(rv, "a.txt"), "a") as f:
        f.write("더함\n")
    with open(os.path.join(rv, "새 파일.txt"), "w") as f:
        f.write("새\n")
    os.makedirs(os.path.join(rv, "build"))
    with open(os.path.join(rv, "build", "out.bin"), "w") as f:
        f.write("산출물\n")
    assert sorted(remoteview.dirty(KEY)) == ["a.txt", "새 파일.txt"]


def test_switch_refuses_when_dirty_and_not_kept(pair):
    a, b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    with open(os.path.join(_rv(), "a.txt"), "w") as f:
        f.write("고침\n")
    with pytest.raises(remoteview.RemoteViewError) as e:
        remoteview.switch_files(KEY, b)
    assert str(e.value) == "고친 파일이 있어 바꾸지 않았다"
    assert remoteview.head(KEY) == a
    assert open(os.path.join(_rv(), "a.txt")).read() == "고침\n"


# ── 보관·되살리기·지우기(결정 11·72, C29) ───────────────────────────────────

def _edit(rel, text):
    p = os.path.join(_rv(), rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


def test_keep_includes_new_files_and_survives_gc_prune_now(pair):
    a, b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    _edit("a.txt", "a1\n바꿈\na3\n")
    _edit("dir/new.txt", "새 파일\n")
    _edit("build/ignored.txt", "무시\n")
    n = remoteview.keep(KEY, "origin/for-a")
    assert n == 1 and remoteview.load(KEY)["next_keep"] == 2
    assert remoteview.dirty(KEY) == [], "보관 뒤 워크트리는 깨끗하다"
    assert os.path.exists(os.path.join(_rv(), "build", "ignored.txt")), "무시 파일은 남는다"
    [k] = remoteview.keeps(KEY)
    assert (k.n, k.base, k.branch) == (1, a, "origin/for-a")
    assert sorted(k.files) == ["a.txt", "dir/new.txt"]
    assert git(pair.mine, "rev-parse", remoteview.KEEP_NS.format(key=KEY) + "1") == k.sha
    git(pair.mine, "gc", "-q", "--prune=now")
    assert remoteview.restore(KEY, 1, here=True) == "ok"
    assert open(os.path.join(_rv(), "a.txt")).read() == "a1\n바꿈\na3\n"
    assert open(os.path.join(_rv(), "dir", "new.txt")).read() == "새 파일\n"
    assert remoteview.keeps(KEY) == []


def test_keeps_are_newest_first_and_numbers_never_reused(pair):
    a, b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    _edit("a.txt", "1\n")
    assert remoteview.keep(KEY, "origin/for-a") == 1
    remoteview.switch_files(KEY, b)
    _edit("b.txt", "2\n")
    assert remoteview.keep(KEY, "origin/for-b") == 2
    assert [k.n for k in remoteview.keeps(KEY)] == [2, 1]
    assert [k.base for k in remoteview.keeps(KEY)] == [b, a]
    os.remove(remoteview.state_path(KEY))           # 상태 파일을 잃어도 묶음을 덮지 않는다
    _edit("b.txt", "3\n")
    assert remoteview.keep(KEY, "origin/for-b") == 3
    assert len(remoteview.keeps(KEY)) == 3


def test_keep_with_nothing_dirty_is_an_error(pair):
    a, _b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    with pytest.raises(remoteview.RemoteViewError):
        remoteview.keep(KEY, "origin/for-a")
    assert remoteview.keeps(KEY) == []


def test_refs_stash_untouched_by_keep_restore_drop(pair):
    a, _b = _two_branches(pair)
    (pair.mine / "README").write_text("본체 stash\n")
    git(pair.mine, "stash", "-q")
    stash = git(pair.mine, "rev-parse", "refs/stash")
    stash_log = git(pair.mine, "stash", "list")
    remoteview.ensure(KEY, a)
    _edit("a.txt", "x\n")
    remoteview.keep(KEY, "origin/for-a")
    _edit("a.txt", "y\n")
    remoteview.keep(KEY, "origin/for-a")
    remoteview.restore(KEY, 2, here=True)
    remoteview.drop(KEY, 1)
    assert git(pair.mine, "rev-parse", "refs/stash") == stash
    assert git(pair.mine, "stash", "list") == stash_log
    assert git(_rv(), "stash", "list") == stash_log


def test_restore_clash_changes_nothing(pair):
    a, _b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    _edit("a.txt", "a1\n보관한 줄\na3\n")
    _edit("new.txt", "새\n")
    remoteview.keep(KEY, "origin/for-a")
    _edit("a.txt", "a1\n지금 고친 줄\na3\n")
    status = git(_rv(), "status", "--porcelain")
    assert remoteview.can_restore(KEY, 1) is False
    assert remoteview.restore(KEY, 1, here=True) == "clash"
    assert git(_rv(), "status", "--porcelain") == status
    assert open(os.path.join(_rv(), "a.txt")).read() == "a1\n지금 고친 줄\na3\n"
    assert not os.path.exists(os.path.join(_rv(), "new.txt")), "겹치면 새 파일도 안 만든다"
    assert [k.n for k in remoteview.keeps(KEY)] == [1], "겹치면 묶음은 남는다"


def test_restore_success_removes_keep_ref(pair):
    a, b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    _edit("a.txt", "보관\n")
    remoteview.keep(KEY, "origin/for-a")
    remoteview.switch_files(KEY, b)
    remoteview.switch_files(KEY, a)               # Task 5 의 「보관 때 커밋으로 바꾸고」
    assert remoteview.can_restore(KEY, 1) is True
    assert remoteview.restore(KEY, 1, here=False) == "ok"
    assert open(os.path.join(_rv(), "a.txt")).read() == "보관\n"
    assert git(pair.mine, "for-each-ref", remoteview.KEEP_NS.format(key=KEY)) == ""


def test_restore_branch_requires_head_at_keep_base(pair):
    a, b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    _edit("a.txt", "보관\n")
    remoteview.keep(KEY, "origin/for-a")
    remoteview.switch_files(KEY, b)
    with pytest.raises(remoteview.RemoteViewError):
        remoteview.restore(KEY, 1, here=False)
    assert [k.n for k in remoteview.keeps(KEY)] == [1]


def test_restore_binary_file(pair):
    a, _b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    with open(os.path.join(_rv(), "img.bin"), "wb") as f:
        f.write(bytes(range(256)) * 4)
    remoteview.keep(KEY, "origin/for-a")
    assert not os.path.exists(os.path.join(_rv(), "img.bin"))
    assert remoteview.restore(KEY, 1, here=True) == "ok"
    with open(os.path.join(_rv(), "img.bin"), "rb") as f:
        assert f.read() == bytes(range(256)) * 4


def test_drop_removes_ref(pair):
    a, _b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    _edit("a.txt", "x\n")
    remoteview.keep(KEY, "origin/for-a")
    remoteview.drop(KEY, 1)
    assert remoteview.keeps(KEY) == []
    assert git(pair.mine, "for-each-ref", remoteview.KEEP_NS.format(key=KEY)) == ""
    with pytest.raises(remoteview.RemoteViewError):
        remoteview.drop(KEY, 1)


def test_unknown_keep_number_is_an_error(pair):
    a, _b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    with pytest.raises(remoteview.RemoteViewError):
        remoteview.restore(KEY, 9, here=True)


# ── 잠금(결정 84) ───────────────────────────────────────────────────────────

def test_lock_info_reports_and_never_deletes(pair, monkeypatch):
    a, _b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    assert remoteview.lock_info(KEY) is None
    gitdir = git(_rv(), "rev-parse", "--absolute-git-dir")
    lock = os.path.join(gitdir, "index.lock")
    open(lock, "w").close()
    monkeypatch.setattr(remoteview, "_ps_lines", lambda: ["123 /usr/bin/python3 x", "99 git -C /else status"])
    info = remoteview.lock_info(KEY)
    assert info.path == lock and info.running is False
    assert info.cmd == f"rm '{lock}'"
    assert info.age_min >= 0 and info.mtime
    assert os.path.exists(lock), "지우지 않는다"
    monkeypatch.setattr(remoteview, "_ps_lines", lambda: [f"77 git -C {_rv()} status --porcelain"])
    info = remoteview.lock_info(KEY)
    assert info.running is True and info.cmd == ""
    assert os.path.exists(lock)


def test_lock_info_none_without_remote_view(pair):
    assert remoteview.lock_info(KEY) is None


# ── 재시작 치우기(5.2) ──────────────────────────────────────────────────────

def test_clear_stray_removes_unregistered_folder_only(pair):
    a, _b = _two_branches(pair)
    assert remoteview.clear_stray(KEY) is False      # 자리가 없으면 할 일 없음
    os.makedirs(os.path.join(_rv(), "half"))
    left = os.path.join(_rv(), "half", "f")
    with open(left, "w") as f:
        f.write("만들다 만\n")
    with pytest.raises(remoteview.RemoteViewError, match="지우지 않았다"):
        remoteview.clear_stray(KEY)                  # 어느 커밋의 것인지 git 도 모르는 파일이다
    os.unlink(left)
    assert remoteview.clear_stray(KEY) is True
    assert not os.path.exists(_rv())
    assert os.path.isdir(os.path.join(str(pair.mine), ".worktrees")), "자리 밖은 그대로"
    remoteview.ensure(KEY, a)
    gitdir = git(_rv(), "rev-parse", "--absolute-git-dir")
    open(os.path.join(gitdir, "index.lock"), "w").close()
    assert remoteview.clear_stray(KEY) is False      # 등록된 워크트리는 건드리지 않는다
    assert os.path.exists(os.path.join(gitdir, "index.lock"))
    assert remoteview.head(KEY) == a


def _half(sha, pair):
    """`worktree add` 가 다 폈는데 잠금을 못 풀고 죽은 자리 → 그 관리 폴더."""
    git(pair.mine, "worktree", "add", "-q", "--detach", _rv(), sha)
    gitdir = git(_rv(), "rev-parse", "--absolute-git-dir")
    with open(os.path.join(gitdir, "locked"), "w") as f:
        f.write("initializing")
    return gitdir


@pytest.mark.parametrize("rel,text", [("a.txt", "고침\n"), ("a.txt", "a1\n"), ("새것", "새것\n")])
def test_a_half_made_view_with_an_edit_is_kept(pair, monkeypatch, rel, text):
    monkeypatch.setattr(remoteview, "_ps_lines", lambda: [])
    a, _b = _two_branches(pair)
    _half(a, pair)
    at = os.path.join(_rv(), rel)
    with open(at, "w") as f:
        f.write(text)
    for clear in (remoteview.clear_stray, remoteview._remove_half):
        with pytest.raises(remoteview.RemoteViewError, match="지우지 않았다"):
            clear(KEY)
    assert open(at).read() == text and remoteview.listed(KEY)


@pytest.mark.parametrize("left", [["a.txt"], [], ["a.txt", ".gitignore", "build/x"]])
def test_a_half_made_view_without_its_git_file_is_cleared_when_nothing_of_a_person_is_in_it(pair, monkeypatch, left):
    """치우던 `worktree remove` 가 `.git` 만 먼저 지우고 죽은 자리다."""
    monkeypatch.setattr(remoteview, "_ps_lines", lambda: [])
    a, _b = _two_branches(pair)
    _half(a, pair)
    os.unlink(os.path.join(_rv(), ".git"))
    for at, _dirs, files in os.walk(_rv()):
        for f in files:
            rel = os.path.relpath(os.path.join(at, f), _rv())
            if rel not in left:
                os.unlink(os.path.join(at, f))
    if "build/x" in left:
        os.makedirs(os.path.join(_rv(), "build"), exist_ok=True)
        with open(os.path.join(_rv(), "build", "x"), "w") as f:
            f.write("지은 것\n")
    assert remoteview.clear_stray(KEY) is True
    assert not os.path.exists(_rv()) and not remoteview.listed(KEY)


@pytest.mark.parametrize("rel,text", [("a.txt", "고침\n"), ("새것", "새것\n")])
def test_an_edit_stays_in_a_view_without_its_git_file(pair, monkeypatch, rel, text):
    monkeypatch.setattr(remoteview, "_ps_lines", lambda: [])
    a, _b = _two_branches(pair)
    _half(a, pair)
    os.unlink(os.path.join(_rv(), ".git"))
    at = os.path.join(_rv(), rel)
    with open(at, "w") as f:
        f.write(text)
    for clear in (remoteview.clear_stray, remoteview._remove_half):
        with pytest.raises(remoteview.RemoteViewError, match="옮겨 둔 뒤 다시 누른다"):
            clear(KEY)
    assert open(at).read() == text and remoteview.listed(KEY)


def test_a_file_cut_in_the_middle_of_the_checkout_is_nothing_to_lose(pair, monkeypatch):
    monkeypatch.setattr(remoteview, "_ps_lines", lambda: [])
    a, _b = _two_branches(pair)
    os.unlink(os.path.join(_half(a, pair), "index"))             # 체크아웃이 끝나야 생긴다
    with open(os.path.join(_rv(), "a.txt"), "w") as f:
        f.write("a1\na")
    assert remoteview.clear_stray(KEY) is True and not os.path.exists(_rv()) and not remoteview.listed(KEY)


def test_a_list_git_did_not_give_deletes_nothing_and_is_not_none(pair, monkeypatch):
    a, _b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    edit = os.path.join(_rv(), "a.txt")
    with open(edit, "w") as f:
        f.write("고침\n")

    def no(repo, timeout=0):
        raise codeopen.Unread("git 이 5초 안에 답하지 않았다")
    monkeypatch.setattr(codeopen, "read_trees", no)
    for do in (remoteview.clear_stray, remoteview._remove_half, remoteview.listed, remoteview._stray, lambda key: remoteview.ensure(key, a)):
        with pytest.raises(remoteview.RemoteViewError, match="목록을 못 읽어"):
            do(KEY)
    vs = remoteview.view_state(KEY)
    assert (vs["exists"], vs["unknown"]) == (False, True) and codeopen._porcelain(str(pair.mine)) == []
    assert open(edit).read() == "고침\n"


# ── 정리 도구 예외(C26, 결정 61·62) ─────────────────────────────────────────

def test_safe_to_remove_refuses_remote_view_with_its_own_reason(pair):
    a, _b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    why = worktree_archive.safe_to_remove(str(pair.mine), _rv(), "for-a", "develop", slots=False)
    assert why == "원격 보기 워크트리다(영구) — 지우지 않는다"
    other = os.path.join(str(pair.mine), ".worktrees", "i1-x")
    git(pair.mine, "worktree", "add", "-q", "-b", "i1-x", other)
    assert worktree_archive.safe_to_remove(str(pair.mine), other, "i1-x", "develop", slots=False) is None


def test_live_list_excludes_remote_view_but_o_slug_resolves(pair):
    a, _b = _two_branches(pair)
    remoteview.ensure(KEY, a)
    other = os.path.join(str(pair.mine), ".worktrees", "i2-y")
    git(pair.mine, "worktree", "add", "-q", "-b", "i2-y", other)
    wts = livediff.worktrees()
    assert "remote-view-edge" not in wts
    assert "i2-y" in wts
    path, _c = codeopen.resolve("remote-view-edge")
    assert path and os.path.realpath(path) == os.path.realpath(_rv())
