"""떠 두기(`wipsnap`, 이슈 #20676) — 진짜 git 으로 잰다. 세션의 인덱스, HEAD, 파일을 안 건드리는 것이 첫째다."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest

import wipsnap
import worktree_archive
from helpers import GIT_TEST_ENV, git_commit, git_tester as git

PC = "tower"


@pytest.fixture(autouse=True)
def _bare_identity(monkeypatch, tmp_path):
    """git 설정이 없는 계정 — 신원도 기본 브랜치도 설정에서 못 얻는다."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    git_commit(r, "첫", **{"a.txt": "a\n", "b.txt": "b\n", "d/c.txt": "c\n",
                          ".gitignore": "ig/\n*.log\n.env*\nHANDOFF.md\n.superpowers/\n*secret*\nwt/\n"})
    return r


def add_wt(repo, name, *more):
    p = repo.parent / name
    git(repo, "worktree", "add", "-q", *(more or ("-b", name)), str(p))
    return p


def snap(repo, **kw):
    return {r["id"]: r for r in wipsnap.snapshot_repo(str(repo), PC, **kw)}


def ref(repo, wid):
    p = subprocess.run(["git", "-C", str(repo), "rev-parse", "-q", "--verify", f"refs/wip/{PC}/{wid}"],
                       capture_output=True, text=True)
    return p.stdout.strip() or None


def files(repo, commit):
    """{경로: (모드, 내용 바이트)}"""
    out = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "-z", commit], capture_output=True, check=True).stdout
    got = {}
    for row in out.split(b"\0"):
        if row:
            head, name = row.split(b"\t", 1)
            mode, kind, sha = head.decode().split()
            got[os.fsdecode(name)] = (mode, None if kind == "commit" else subprocess.run(
                ["git", "-C", str(repo), "cat-file", "blob", sha], capture_output=True, check=True).stdout)
    return got


def meta(repo, commit):
    return json.loads(git(repo, "log", "-1", "--format=%b", commit))


def why(row):
    return {s["path"]: s["why"] for s in row["skipped"]}


def state(wt):
    """떠도 안 바뀌어야 하는 것. 인덱스를 먼저 읽는다 — 뒤의 status 는 잠금 없이 돌려 인덱스를 안 고친다."""
    own = git(wt, "rev-parse", "--absolute-git-dir")
    common = git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir")

    def read(p):
        try:
            with open(p, "rb") as f:
                return f.read(), os.stat(p).st_mtime_ns
        except FileNotFoundError:
            return None
    logs = {os.path.join(at, n): read(os.path.join(at, n))
            for at, _d, ns in os.walk(os.path.join(common, "logs")) for n in ns}
    tree = {os.path.join(at, n): (os.lstat(os.path.join(at, n)).st_mtime_ns, os.lstat(os.path.join(at, n)).st_mode)
            for at, ds, ns in os.walk(wt) if ".git" not in at.split(os.sep) for n in ns}
    return (read(own + "/index"), read(own + "/HEAD"), read(own + "/logs/HEAD"), sorted(os.listdir(own)), logs, tree,
            subprocess.run(["git", "--no-optional-locks", "-C", str(wt), "status", "--porcelain=v2", "--branch", "-z"],
                           capture_output=True, check=True).stdout,
            git(wt, "for-each-ref", "refs/heads", "refs/tags", "refs/remotes", "refs/stash"))


# ── 담는 것과 안 건드리는 것 ─────────────────────────────────────────────

def test_dirty_worktree_becomes_one_commit_on_head(repo):
    wt = add_wt(repo, "w1")
    (wt / "a.txt").write_text("바뀜\n")
    (wt / "새 파일.txt").write_text("새것\n")
    row = snap(repo)["w1"]
    assert list(row) == ["id", "path", "branch", "head", "ref", "commit", "changed", "skipped", "error"]
    assert (row["path"], row["branch"], row["ref"], row["changed"], row["error"]) == (
        str(wt), "w1", f"refs/wip/{PC}/w1", 2, None)
    assert row["commit"] == ref(repo, "w1") and row["head"] == git(wt, "rev-parse", "HEAD")
    assert git(repo, "rev-parse", f"{row['commit']}^@") == row["head"]
    got = files(repo, row["commit"])
    assert got["a.txt"][1] == "바뀜\n".encode() and got["새 파일.txt"][1] == "새것\n".encode() and got["b.txt"][1] == b"b\n"
    m = meta(repo, row["commit"])
    assert sorted(m) == ["at", "branch", "head", "op", "path", "skipped"]
    assert (m["path"], m["branch"], m["head"], m["op"], m["skipped"]) == (str(wt), "w1", row["head"], "", [])


def test_nothing_of_the_session_moves(repo):
    """스테이지, 지운 파일, 이름 바꾼 파일, 실행 비트, 링크, 별난 이름이 섞여도 인덱스 바이트까지 그대로다."""
    wt = add_wt(repo, "w1")
    git_commit(wt, "더", **{"gone.txt": "g\n", "staged-gone.txt": "s\n", "run.sh": "#!\n", "old.txt": "이름\n" * 9})
    (wt / "a.txt").write_text("스테이지\n")
    git(wt, "add", "a.txt")
    (wt / "a.txt").write_text("스테이지 뒤\n")
    (wt / "gone.txt").unlink()
    git(wt, "rm", "-q", "staged-gone.txt")
    git(wt, "mv", "old.txt", "new.txt")
    os.chmod(wt / "run.sh", 0o755)
    os.symlink("없는 곳", wt / "link")
    odd = ["-dash", ":colon", ":(top)x", "한글 이름.txt", "*.x", "tab\tname", "줄\n바꿈", '"q"', os.fsdecode(b"\xff\xfe.bin")]
    for n in odd:
        (wt / n).write_text("별난\n")
    before = state(wt)
    row = snap(repo)["w1"]
    assert row["error"] is None and state(wt) == before
    got = files(repo, row["commit"])
    assert got["a.txt"][1] == "스테이지 뒤\n".encode()
    assert not {"gone.txt", "staged-gone.txt", "old.txt"} & set(got)
    assert got["new.txt"][1] == ("이름\n" * 9).encode() and got["run.sh"][0] == "100755"
    assert got["link"] == ("120000", "없는 곳".encode())
    assert all(got[n][1] == "별난\n".encode() for n in odd)


def test_merge_in_progress(repo):
    wt = add_wt(repo, "w1")
    git_commit(wt, "우리", **{"a.txt": "우리\n", "b.txt": "우리\n"})
    git_commit(repo, "저쪽", **{"a.txt": "저쪽\n"})
    git(repo, "rm", "-q", "b.txt")
    git(repo, "commit", "-qm", "지움")
    assert subprocess.run(["git", "-C", str(wt), "merge", "-q", "main"], capture_output=True, env=GIT_TEST_ENV).returncode == 1
    assert git(wt, "ls-files", "-u")
    before = state(wt)
    row = snap(repo)["w1"]
    assert row["error"] is None and state(wt) == before
    got = files(repo, row["commit"])
    assert b"<<<<<<<" in got["a.txt"][1] and got["b.txt"][1] == "우리\n".encode()
    assert meta(repo, row["commit"])["op"] == "병합"


def test_same_size_edit_in_the_second_of_the_index(repo):
    """인덱스를 쓴 그 순간에 같은 크기로 고친 파일 — 복사한 인덱스의 시각이 새로 찍히면 놓친다."""
    wt = add_wt(repo, "w1")
    git(wt, "update-index", "--refresh")
    st = os.stat(wt / "a.txt")
    (wt / "a.txt").write_text("z\n")
    os.utime(wt / "a.txt", ns=(st.st_atime_ns, st.st_mtime_ns))
    index = git(wt, "rev-parse", "--absolute-git-dir") + "/index"
    os.utime(index, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert files(repo, snap(repo)["w1"]["commit"])["a.txt"][1] == b"z\n"


def test_folder_and_file_trade_places(repo):
    wt = add_wt(repo, "w1")
    (wt / "d" / "c.txt").unlink()
    (wt / "d").rmdir()
    (repo.parent / "far").mkdir()
    (repo.parent / "far" / "c.txt").write_text("밖\n")
    os.symlink(repo.parent / "far", wt / "d")            # 추적 폴더가 밖을 가리키는 링크로
    (wt / "a.txt").unlink()
    (wt / "a.txt").mkdir()
    (wt / "a.txt" / "in").write_text("안\n")
    row = snap(repo)["w1"]
    got = files(repo, row["commit"])
    assert row["error"] is None and got["d"][0] == "120000" and got["a.txt/in"][1] == "안\n".encode()
    assert "d/c.txt" not in got and "a.txt" not in got


def test_user_config_hooks_and_signing_stay_out(repo, tmp_path, monkeypatch):
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    for n in ("reference-transaction", "post-index-change", "pre-commit"):
        (hooks / n).write_text(f"#!/bin/sh\necho {n} >> {tmp_path}/ran\nexit 1\n")
        os.chmod(hooks / n, 0o755)
    wt = add_wt(repo, "w1")
    for k, v in (("core.hooksPath", hooks), ("commit.gpgSign", "true"), ("gpg.program", "/bin/false"),
                 ("status.showUntrackedFiles", "no"), ("core.splitIndex", "true"), ("core.logAllRefUpdates", "true")):
        git(repo, "config", k, str(v))
    (wt / "n").write_text("n")
    with monkeypatch.context() as mp:
        mp.setenv("GIT_INDEX_FILE", "/없음/index")  # 훅 안에서 불린 꼴
        row = snap(repo)["w1"]
    assert row["error"] is None and row["commit"] and not (tmp_path / "ran").exists()
    assert git(repo, "log", "-1", "--format=%an %ae %cn", row["commit"]) == "watchdog-wip wip@watchdog watchdog-wip"


def test_hidden_edits_are_taken_but_hidden_secrets_are_not(repo):
    wt = add_wt(repo, "w1")
    git_commit(wt, "더", **{"conf.txt": "1\n", "token.txt": "빈\n"})
    git(wt, "update-index", "--assume-unchanged", "a.txt")
    git(wt, "update-index", "--skip-worktree", "conf.txt", "token.txt")
    for n in ("a.txt", "conf.txt", "token.txt"):
        (wt / n).write_text("고침\n")
    before = state(wt)
    row = snap(repo)["w1"]
    got = files(repo, row["commit"])
    assert state(wt) == before and got["a.txt"][1] == got["conf.txt"][1] == "고침\n".encode()
    assert got["token.txt"][1] == "빈\n".encode() and why(row) == {"token.txt": "비밀값 이름"}


# ── ref 의 수명 ─────────────────────────────────────────────────────────

def test_same_state_makes_no_new_commit(repo):
    wt = add_wt(repo, "w1")
    (wt / "a.txt").write_text("1\n")
    one = snap(repo)["w1"]["commit"]
    assert snap(repo)["w1"]["commit"] == one == ref(repo, "w1")
    git(wt, "branch", "-m", "renamed")                   # `prune` 이 브랜치 이름을 본다 — 낡으면 산 것을 지운다
    two = snap(repo)["w1"]["commit"]
    assert two != one and meta(repo, two)["branch"] == "renamed"
    (wt / "a.txt").write_text("2\n")
    three = snap(repo)["w1"]["commit"]
    assert three != two and git(repo, "rev-parse", f"{three}^") == git(wt, "rev-parse", "HEAD")


def test_clean_worktree_drops_its_ref(repo):
    wt = add_wt(repo, "w1")
    (wt / "a.txt").write_text("1\n")
    assert snap(repo)["w1"]["commit"]
    git(wt, "checkout", "-q", "a.txt")
    row = snap(repo)["w1"]
    assert (row["commit"], row["changed"], row["error"], ref(repo, "w1")) == (None, 0, None, None)


def test_detached_is_kept_even_when_clean(repo):
    add_wt(repo, "w1", "--detach")
    row = snap(repo)["w1"]
    assert row["branch"] is None and row["changed"] == 0 and ref(repo, "w1") == row["commit"]
    assert git(repo, "rev-parse", f"{row['commit']}^") == row["head"]
    assert snap(repo)["w1"]["commit"] == row["commit"]


def test_ref_moved_by_someone_else_is_not_overwritten(repo, monkeypatch):
    wt = add_wt(repo, "w1")
    (wt / "a.txt").write_text("1\n")
    snap(repo)
    (wt / "a.txt").write_text("2\n")
    real, other = wipsnap._refs, git(repo, "rev-parse", "HEAD")

    def stale(*a):
        got = real(*a)
        git(repo, "update-ref", f"refs/wip/{PC}/w1", other)
        return got
    monkeypatch.setattr(wipsnap, "_refs", stale)
    row = snap(repo)["w1"]
    assert row["error"] and row["commit"] is None and ref(repo, "w1") == other


def test_a_failing_worktree_keeps_its_ref_and_the_rest_go_on(repo):
    a, b = add_wt(repo, "w1"), add_wt(repo, "w2")
    for w in (a, b):
        (w / "a.txt").write_text("1\n")
    old = snap(repo)["w1"]["commit"]
    (a / "a.txt").write_text("2\n")
    index = git(a, "rev-parse", "--absolute-git-dir") + "/index"
    with open(index, "wb") as f:
        f.write("깨짐".encode())
    (b / "a.txt").write_text("2\n")
    rows = snap(repo)
    assert rows["w1"]["error"] and rows["w1"]["commit"] is None and ref(repo, "w1") == old
    assert rows["w2"]["error"] is None and files(repo, rows["w2"]["commit"])["a.txt"][1] == b"2\n"


def test_git_that_hangs_is_cut(repo, monkeypatch):
    wt = add_wt(repo, "w1")
    git(repo, "config", "filter.slow.clean", "sleep 60")
    git_commit(wt, "x", **{".gitattributes": "*.slow filter=slow\n"})
    (wt / "a.slow").write_text("1")
    monkeypatch.setattr(wipsnap, "GIT_TIMEOUT_S", 1)
    row = snap(repo)["w1"]
    assert "1초 안에 안 끝났다" in row["error"]


def test_folder_without_its_git_file_is_not_read_as_the_outer_repo(repo):
    """워크트리의 .git 이 사라지면 git 은 바깥 저장소를 찾아낸다 — 그것을 이 워크트리로 뜨면 안 된다."""
    git(repo, "worktree", "add", "-q", "-b", "w1", str(repo / "wt" / "w1"))
    (repo / "wt" / "w1" / ".git").unlink()
    assert "가리키지 않는다" in snap(repo)["w1"]["error"]


# ── 무시 파일과 비밀값 ──────────────────────────────────────────────────

def test_ignored_files_are_taken_within_limits(repo, monkeypatch):
    monkeypatch.setattr(wipsnap, "IGNORED_MAX", 1 << 20)
    monkeypatch.setattr(wipsnap, "IGNORED_TOTAL", 2 << 20)
    wt = add_wt(repo, "w1")
    (wt / "ig").mkdir()
    (wt / "ig" / "small.txt").write_text("작다")
    (wt / "ig" / "huge.bin").write_bytes(b"h" * ((1 << 20) + 1))
    for n in "xyz":
        (wt / "ig" / n).write_bytes(n.encode() * (900 << 10))
    row = snap(repo)["w1"]
    got = files(repo, row["commit"])
    assert {"ig/small.txt", "ig/x", "ig/y"} <= set(got) and not {"ig/z", "ig/huge.bin"} & set(got)
    assert why(row) == {"ig/huge.bin": "1MB 넘음", "ig/z": "합 2MB 넘음"}
    assert meta(repo, row["commit"])["skipped"] == row["skipped"]
    assert {s["path"]: s["size"] for s in row["skipped"]}["ig/z"] == 900 << 10


SECRETS = [".env", ".env.local", "ig/server.pem", "ig/a.KEY", "ig/my-credentials.json", "ig/id_rsa", "ig/api_token",
           "ig/tokens/plain.txt", "ig/store.p12", "ig/app.jks", "my-secret.txt", "ig/cookie.txt",
           "ig/passwd", "ig/.netrc"]


def test_ignored_secrets_never_become_git_objects(repo):
    wt = add_wt(repo, "w1")
    for i, n in enumerate(SECRETS):
        (wt / n).parent.mkdir(parents=True, exist_ok=True)
        (wt / n).write_text(f"비밀 {i}\n")
    (wt / "ig" / "ok.txt").write_text("괜찮다\n")
    row = snap(repo)["w1"]
    assert why(row) == {n: "비밀값 이름" for n in SECRETS}
    assert "ig/ok.txt" in files(repo, row["commit"])
    blobs = git(repo, "cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype)")
    for i in range(len(SECRETS)):
        sha = subprocess.run(["git", "hash-object", "--stdin"], input=f"비밀 {i}\n", capture_output=True, text=True,
                             check=True).stdout.strip()
        assert sha not in blobs


def test_new_file_that_git_does_not_ignore_has_its_own_cap(repo, monkeypatch):
    monkeypatch.setattr(wipsnap, "NEW_MAX", 1 << 20)
    wt = add_wt(repo, "w1")
    (wt / "big").write_bytes(b"b" * ((1 << 20) + 1))
    (wt / "a.txt").write_bytes(b"a" * ((1 << 20) + 1))   # 추적 파일은 한도가 없다
    (wt / "small").write_text("작다")
    row = snap(repo)["w1"]
    got = files(repo, row["commit"])
    assert why(row) == {"big": "1MB 넘음"} and "small" in got and len(got["a.txt"][1]) == (1 << 20) + 1


def test_handoff_and_ledger_always_go(repo, monkeypatch):
    """한도도 비밀값 이름도 안 본다. 메인 체크아웃의 무시 파일은 이 둘뿐이다."""
    monkeypatch.setattr(wipsnap, "IGNORED_MAX", 1)
    monkeypatch.setattr(wipsnap, "IGNORED_TOTAL", 1)
    wt = add_wt(repo, "w1")
    ledger = ".superpowers/sdd/token-plan/progress.md"
    for root in (repo, wt):
        (root / "HANDOFF.md").write_text("인계\n")
        (root / ledger).parent.mkdir(parents=True)
        (root / ledger).write_text("Task 1: complete\n")
        (root / "ig").mkdir()
        (root / "ig" / f"{root.name}.txt").write_text("무시\n")
    rows = snap(repo)
    main, linked = rows["_main"], rows["w1"]
    assert main["ref"] == f"refs/wip/{PC}/_main" and main["skipped"] == []
    for row in (main, linked):
        got = files(repo, row["commit"])
        assert {"HANDOFF.md", ledger} <= set(got) and not [n for n in got if n.startswith("ig/")]


# ── 안쪽 저장소, 사라지는 파일 ──────────────────────────────────────────

def test_inner_repos_are_named_not_swallowed(repo):
    git(repo, "worktree", "add", "-q", "-b", "in", str(repo / "inside"))       # 무시 안 한 자리의 우리 워크트리
    (repo / "inside" / "n").write_text("n")
    wt = add_wt(repo, "w1")
    for root in (repo / "other", wt / "ig" / "deep" / "repo"):
        root.mkdir(parents=True)
        git(root, "init", "-q")
        git_commit(root, "안", **{"f": "f\n"})
    (wt / "ig" / "mine").write_text("m")
    rows = snap(repo)
    assert why(rows["_main"]) == {"other/": "안쪽 저장소"} and rows["_main"]["commit"] is None
    assert why(rows["w1"]) == {"ig/deep/repo/": "안쪽 저장소"}
    got = files(repo, rows["w1"]["commit"])
    assert "ig/mine" in got and not [n for n in got if "deep" in n]
    assert "n" in files(repo, rows["inside"]["commit"])


def test_file_that_vanishes_midway(repo, monkeypatch):
    """status 뒤에 사라진 파일과, 담는 동안 사라진 파일(한 번 지고 다시 뜬다)."""
    wt = add_wt(repo, "w1")
    (wt / "keep").write_text("남는다")
    (wt / "gone1").write_text("1")
    (wt / "gone2").write_text("2")
    real, calls = wipsnap._git, []

    def racy(cwd, *a, **kw):
        out = real(cwd, *a, **kw) if a[0] != "update-index" else None
        if a[0] == "status" and cwd == str(wt):
            (wt / "gone1").unlink(missing_ok=True)
        if a[0] == "update-index":
            calls.append(a)
            if len(calls) == 1:
                (wt / "gone2").unlink()
                raise wipsnap.WipError("fatal: Unable to process path gone2")
            out = real(cwd, *a, **kw)
        return out
    monkeypatch.setattr(wipsnap, "_git", racy)
    row = snap(repo)["w1"]
    got = files(repo, row["commit"])
    assert row["error"] is None and "keep" in got and not {"gone1", "gone2"} & set(got)


def test_unreadable_and_odd_files_are_named(repo):
    if os.geteuid() == 0:
        pytest.skip("root 는 다 읽는다")
    wt = add_wt(repo, "w1")
    for n in ("shut", "a.txt"):
        (wt / n).write_text("못 읽음")
        os.chmod(wt / n, 0)
    (wt / "open").write_text("o")
    row = snap(repo)["w1"]
    assert why(row) == {"shut": "읽을 수 없음", "a.txt": "읽을 수 없음"} and row["error"] is None
    assert files(repo, row["commit"])["a.txt"][1] == b"a\n"


def test_new_files_named_like_secrets_are_left_out_but_new_sources_are_taken(repo):
    wt = add_wt(repo, "w1")
    secret = ["conf/server.key", "conf/.ENV.prod", "my-credentials.json"]
    fine = ["conntoken.py", "id_map.py", "passwd_view.py", "cookie.js"]
    (repo / ".git" / "info").mkdir(exist_ok=True)
    git(wt, "rm", "-q", "--cached", ".gitignore")
    (wt / ".gitignore").unlink()
    for n in secret + fine:
        (wt / n).parent.mkdir(exist_ok=True)
        (wt / n).write_text("값 " + n)
    git(wt, "add", "-N", "my-credentials.json")
    row = snap(repo)["w1"]
    assert why(row) == {n: "비밀값 이름" for n in secret}
    assert set(fine) <= set(files(repo, row["commit"])) and not set(secret) & set(files(repo, row["commit"]))


# ── 정리 ────────────────────────────────────────────────────────────────

def test_missing_folder_is_left_for_prune(repo, monkeypatch):
    import shutil
    for n in ("dead", "merged", "live", "gone-locked"):
        (add_wt(repo, n) / "a.txt").write_text(n)
    git(repo.parent / "live", "commit", "-qam", "안 머지")
    (repo.parent / "live" / "a.txt").write_text("더")
    git(repo, "worktree", "lock", str(repo.parent / "gone-locked"))
    snap(repo)
    for n in ("dead", "merged", "live", "gone-locked"):
        shutil.rmtree(repo.parent / n)
    assert set(snap(repo)) == {"_main"} and all(ref(repo, n) for n in ("dead", "merged", "live"))
    git(repo, "worktree", "prune")
    git(repo, "branch", "-qD", "dead")
    git(repo, "commit", "-q", "--allow-empty", "-m", "앞으로")
    # 커밋 하나 없는 브랜치는 「main 에 들어갔다」로 읽힌다 — 폴더를 잃은 직후에 떠 둔 것까지 지우면 안 된다
    assert wipsnap.prune(str(repo), PC, "main") == [] and all(ref(repo, n) for n in ("dead", "merged", "live"))
    now = wipsnap.time.time()
    monkeypatch.setattr(wipsnap.time, "time", lambda: now + 14 * 86400 + 60)
    assert wipsnap.prune(str(repo), PC, None) == [f"refs/wip/{PC}/dead"], "기준을 모르면 브랜치가 없는 것만"
    assert wipsnap.prune(str(repo), PC, "main") == [f"refs/wip/{PC}/merged"]
    assert ref(repo, "live") and ref(repo, "gone-locked")


def test_detached_ref_stays_two_weeks(repo, monkeypatch):
    add_wt(repo, "w1", "--detach")
    old = snap(repo)["w1"]["commit"]
    assert wipsnap.prune(str(repo), PC, "main") == [], "워크트리가 있으면 그대로"
    git(repo, "worktree", "remove", "--force", str(repo.parent / "w1"))
    assert wipsnap.prune(str(repo), PC, "main") == [] and ref(repo, "w1") == old
    now = wipsnap.time.time()
    monkeypatch.setattr(wipsnap.time, "time", lambda: now + 14 * 86400 + 60)
    assert wipsnap.prune(str(repo), PC, "main") == [f"refs/wip/{PC}/w1"]


def test_other_pcs_refs_are_not_touched(repo):
    wt = add_wt(repo, "w1")
    (wt / "a.txt").write_text("1")
    mate = wipsnap.snapshot_repo(str(repo), "lg")[1]["commit"]
    git(wt, "checkout", "-q", "a.txt")
    snap(repo)
    git(repo, "worktree", "remove", "--force", str(wt))
    git(repo, "branch", "-qD", "w1")
    wipsnap.prune(str(repo), PC, "main")
    assert git(repo, "rev-parse", "refs/wip/lg/w1") == mate


@pytest.mark.parametrize("pc", ["", "a/b", "a b", "..", "-x..y"])
def test_bad_pc_name(repo, pc):
    with pytest.raises(wipsnap.WipError):
        wipsnap.snapshot_repo(str(repo), pc)


# ── 명령 ────────────────────────────────────────────────────────────────

def _objects(repo):
    return sorted(os.path.join(at, n) for at, _d, ns in os.walk(repo / ".git") for n in ns)


def test_dry_writes_nothing(repo, capsys):
    wt = add_wt(repo, "w1")
    (wt / "a.txt").write_text("1")
    keep = add_wt(repo, "w2")
    (keep / "a.txt").write_text("2")
    kept = snap(repo)["w2"]["commit"]
    git(keep, "checkout", "-q", "a.txt")
    (wt / "a.txt").write_text("새 내용")
    before = _objects(repo), git(repo, "for-each-ref")
    assert wipsnap.main([str(repo), "--pc", PC, "--dry"]) == 0
    assert (_objects(repo), git(repo, "for-each-ref")) == before and ref(repo, "w2") == kept
    out = capsys.readouterr().out.splitlines()
    assert [ln.split()[0] for ln in out] == ["_main", "w1", "w2", "워크트리"] and "새 객체" in out[1]


def test_command_line(repo):
    (add_wt(repo, "w1") / "a.txt").write_text("1")
    p = subprocess.run([sys.executable, wipsnap.__file__, str(repo), "--pc", PC], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert ref(repo, "w1")[:10] in p.stdout and p.stdout.splitlines()[-1].startswith("워크트리 2 · 못 뜬 것 0 · ")
    assert wipsnap.main([str(repo.parent), "--pc", PC]) == 2


# ── 2분마다 뜨기(`only`, `ignored=False`, `halt`) ──────────────────────────────

def put(wt, **content):
    for name, text in content.items():
        p = wt / name.replace("__", "/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def test_only_takes_the_named_worktrees(repo, tmp_path):
    one, two = add_wt(repo, "one"), add_wt(repo, "two")
    put(one, **{"a.txt": "하나\n"})
    put(two, **{"a.txt": "둘\n"})
    (tmp_path / "link").symlink_to(one)
    got = snap(repo, only={str(tmp_path / "link")})
    assert list(got) == ["one"] and got["one"]["commit"]
    assert ref(repo, "one") and not ref(repo, "two") and not ref(repo, "_main")


def test_partial_keeps_the_ignored_files_taken_before_without_looking_again(repo, monkeypatch):
    wt = add_wt(repo, "one")
    put(wt, **{"ig__keep.txt": "그때\n", "ig__gone.txt": "곧 지움\n", "ig__my-secret.txt": "비밀\n", "a.txt": "1\n"})
    full = snap(repo)["one"]
    before = files(repo, full["commit"])
    assert "ig/keep.txt" in before and "ig/gone.txt" in before and why(full)["ig/my-secret.txt"] == "비밀값 이름"
    put(wt, **{"ig__keep.txt": "지금\n", "ig__new.txt": "새로\n", "a.txt": "2\n", "n.txt": "새 파일\n"})
    (wt / "ig" / "gone.txt").unlink()

    real = worktree_archive._wtloss

    def no_measure():
        mod = real()
        mod.measure = lambda *a, **k: pytest.fail("무시 파일을 새로 훑었다")
        return mod
    monkeypatch.setattr(worktree_archive, "_wtloss", no_measure)
    was = state(wt)
    part = snap(repo, ignored=False)["one"]
    assert state(wt) == was and part["error"] is None
    got = files(repo, part["commit"])
    assert got["a.txt"][1] == b"2\n" and got["n.txt"][1] == "새 파일\n".encode()
    assert got["ig/keep.txt"] == before["ig/keep.txt"]                       # 그때 것 그대로
    assert "ig/gone.txt" not in got and "ig/new.txt" not in got and "ig/my-secret.txt" not in got
    assert why(part)["ig/my-secret.txt"] == "비밀값 이름"


def test_partial_and_full_do_not_churn_the_ref(repo):
    wt = add_wt(repo, "one")
    put(wt, **{"ig__keep.txt": "있음\n", "x.log": "로그\n"})
    first = snap(repo)["one"]["commit"]
    assert first
    assert snap(repo, ignored=False)["one"]["commit"] == first
    assert snap(repo)["one"]["commit"] == first and ref(repo, "one") == first


def test_partial_does_not_bring_back_over_what_is_tracked_now(repo):
    """앞서 무시 파일이던 것이 커밋됐거나 그 자리가 파일이 됐으면 지금 것이 이긴다."""
    wt = add_wt(repo, "one")
    put(wt, **{"ig__a.txt": "옛\n", "ig__b.txt": "옛 b\n", "x.log": "x\n"})
    snap(repo)
    put(wt, **{"ig__a.txt": "커밋함\n"})
    git(wt, "add", "-f", "ig/a.txt")
    git(wt, "commit", "-qm", "담음")
    put(wt, **{"ig__a.txt": "더 고침\n"})
    part = snap(repo, ignored=False)["one"]
    got = files(repo, part["commit"])
    assert got["ig/a.txt"][1] == "더 고침\n".encode() and got["ig/b.txt"][1] == "옛 b\n".encode() and "x.log" in got
    git(wt, "rm", "-qrf", "ig/a.txt")
    (wt / "ig" / "b.txt").unlink()
    (wt / "ig").rmdir()
    put(wt, ig="폴더 자리에 파일\n")
    part = snap(repo, ignored=False)["one"]
    assert part["error"] is None
    got = files(repo, part["commit"])
    assert got["ig"][1] == "폴더 자리에 파일\n".encode() and "ig/b.txt" not in got


def test_partial_without_an_earlier_one_takes_no_ignored(repo):
    wt = add_wt(repo, "one")
    put(wt, **{"ig__keep.txt": "있음\n", "a.txt": "1\n"})
    got = files(repo, snap(repo, ignored=False)["one"]["commit"])
    assert "ig/keep.txt" not in got and got["a.txt"][1] == b"1\n"


def test_locate_and_worktree_paths(repo, tmp_path):
    wt = add_wt(repo, "one")
    (wt / "d").mkdir(exist_ok=True)
    common = os.path.realpath(repo / ".git")
    assert wipsnap.locate(str(wt / "d")) == (common, os.path.realpath(wt))
    assert wipsnap.locate(str(repo)) == (common, os.path.realpath(repo))
    for odd in ("", "rel/path", str(tmp_path / "없음"), str(tmp_path)):
        assert wipsnap.locate(odd) is None
    assert sorted(wipsnap.worktree_paths(str(repo))) == sorted([str(repo), str(wt)])


def slow_git(tmp_path, monkeypatch, match):
    """`match` 가 든 git 만 멎는다 → 멎은 프로세스의 pid 를 적는 파일."""
    real = shutil.which("git")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    mark = tmp_path / "hung"
    (bin_ / "git").write_text(f'#!/bin/sh\ncase " $* " in *"{match}"*) echo $$ >> {mark}; exec sleep 600;; esac\n'
                              f'exec {real} "$@"\n')
    (bin_ / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    return mark


@pytest.mark.parametrize("match", [" diff-tree ", "--ignored=matching"])      # 우리 git, `wtloss` 의 git
def test_halt_stops_the_git_children_and_leaves_no_lock(repo, tmp_path, monkeypatch, match):
    wt = add_wt(repo, "one")
    put(wt, **{"a.txt": "1\n"})
    monkeypatch.setattr(wipsnap, "_halted", threading.Event())
    mark = slow_git(tmp_path, monkeypatch, match)
    got = []

    def run():
        try:
            got.append(wipsnap.snapshot_repo(str(repo), PC, only={str(wt)}))
        except wipsnap.WipError as e:
            got.append(e)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    end = time.monotonic() + 60
    while not mark.exists() and time.monotonic() < end:
        time.sleep(0.02)
    pid = int(mark.read_text().split()[0])
    wipsnap.halt()
    t.join(60)
    assert not t.is_alive() and got[0][0]["error"] and not ref(repo, "one")
    assert not os.path.exists(f"/proc/{pid}/stat") or open(f"/proc/{pid}/stat").read().split()[2] == "Z"
    assert [p for p in (repo / ".git").rglob("*.lock")] == []
    with pytest.raises(wipsnap.WipError):                                    # 멈춘 뒤에는 git 을 새로 안 띄운다
        wipsnap.snapshot_repo(str(repo), PC)


def slow_filter(repo, tmp_path, pre=""):
    """clean 필터가 오래 걸리는 워크트리 → (워크트리, 필터의 손자 pid 를 적는 파일). 필터는 git 의 손자로 표준 오류 관을 쥔다."""
    git_commit(repo, "필터", **{".gitattributes": "*.dat filter=slow\n", "x.dat": "aaaa\n"})
    wt = add_wt(repo, "one")
    mark = tmp_path / "grand"
    git(repo, "config", "filter.slow.clean", f"{pre}sleep 40 & echo $! >> '{mark}'; wait; cat")
    os.utime(wt / "x.dat", (time.time() - 100,) * 2)         # 크기가 같아 git 이 내용을 다시 본다
    return wt, mark


def gone(pid):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        try:
            with open(f"/proc/{pid}/stat") as f:
                if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return True
        except FileNotFoundError:
            return True
        time.sleep(0.02)
    return False


def pids(mark):
    return [int(x) for x in mark.read_text().split()]


def test_wtloss_git_times_out_on_time_and_takes_its_grandchildren(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(wipsnap, "_halted", threading.Event())
    wt, mark = slow_filter(repo, tmp_path, "trap '' TERM; ")
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        wipsnap._Tracked.run(["git", "-C", str(wt), "status"], capture_output=True, timeout=3)
    assert time.monotonic() - began < 30 and mark.exists() and all(gone(p) for p in pids(mark))
    assert not wipsnap._live


@pytest.mark.parametrize("pre", ["", "trap '' TERM; "])
def test_halt_takes_the_grandchildren_and_leaves_no_temp_dir(repo, tmp_path, monkeypatch, pre):
    monkeypatch.setattr(wipsnap, "_halted", threading.Event())
    wt, mark = slow_filter(repo, tmp_path, pre)
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(wipsnap.tempfile, "tempdir", str(tmp_path / "tmp"))
    got = []
    t = threading.Thread(target=lambda: got.append(wipsnap.snapshot_repo(str(repo), PC, only={str(wt)})), daemon=True)
    t.start()
    end = time.monotonic() + 30
    while not (mark.exists() and mark.read_text().endswith("\n")) and time.monotonic() < end:
        time.sleep(0.02)
    began = time.monotonic()
    wipsnap.halt(0.3)
    t.join(60)
    assert not t.is_alive() and time.monotonic() - began < 20 and got[0][0]["error"]
    assert all(gone(p) for p in pids(mark)) and os.listdir(tmp_path / "tmp") == []


def test_partial_when_a_folder_above_became_a_link(repo, tmp_path):
    wt = add_wt(repo, "one")
    put(wt, **{"ig__z__q.txt": "옛\n", "ig__keep.txt": "남음\n"})
    snap(repo)
    (wt / "ig" / "z").rename(tmp_path / "밖")
    (wt / "ig" / "z").symlink_to(tmp_path / "밖")
    put(wt, **{"a.txt": "1\n"})
    part = snap(repo, ignored=False)["one"]
    assert part["error"] is None
    got = files(repo, part["commit"])
    assert got["a.txt"][1] == b"1\n" and "ig/keep.txt" in got and "ig/z/q.txt" not in got


def test_locate_reads_paths_with_newlines(repo):
    wt = repo.parent / "줄\n바꿈"
    git(repo, "worktree", "add", "-q", "-b", "nl", str(wt))
    assert wipsnap.locate(str(wt)) == (os.path.realpath(repo / ".git"), os.path.realpath(wt))


# ── 죽은 떠 두기가 남긴 임시 폴더 ──

HOLD = "import sys, tempfile, wipsnap\ntempfile.tempdir = sys.argv[1]\nwith wipsnap._temp() as d:\n    print(d, flush=True)\n    input()\n"


@pytest.fixture
def temp(tmp_path, monkeypatch):
    d = tmp_path / "tmp"
    d.mkdir()
    monkeypatch.setattr(wipsnap.tempfile, "tempdir", str(d))
    return d


def hold(temp):
    """임시 폴더를 쥔 딴 프로세스."""
    p = subprocess.Popen([sys.executable, "-c", HOLD, str(temp)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                         cwd=os.path.dirname(os.path.abspath(wipsnap.__file__)))
    return p, p.stdout.readline().strip()


def test_sweep_takes_only_what_a_dead_owner_left(temp):
    live, kept = hold(temp)
    dead, left = hold(temp)
    try:
        with open(os.path.join(left, "index"), "w") as f:
            f.write("x")
        dead.kill()
        dead.wait()
        (temp / "wipsnap.oldstyle").mkdir()             # 표식이 없다 — 임자를 모른다
        (temp / "wipsnap.note").write_text("x")
        (temp / "other.abcdefgh").mkdir()
        (temp / "other.abcdefgh" / "lock").write_text("")
        (temp / "real").mkdir()
        (temp / "real" / "lock").write_text("")
        (temp / "wipsnap.linklink").symlink_to(temp / "real")
        with wipsnap._temp() as mine:
            assert wipsnap.sweep_temp() == 1
            assert os.path.isdir(mine) and os.path.isdir(kept) and not os.path.exists(left)
        assert sorted(os.listdir(temp)) == sorted([os.path.basename(kept), "wipsnap.oldstyle", "wipsnap.note",
                                                   "other.abcdefgh", "real", "wipsnap.linklink"])
        assert (temp / "real" / "lock").exists() and wipsnap.sweep_temp() == 0
        live.communicate("\n", timeout=30)
        assert not os.path.exists(kept)
    finally:
        for p in (live, dead):
            p.kill()


def test_git_children_do_not_keep_the_owner_alive(temp):
    """임자가 죽은 뒤에도 도는 git 이 잠금을 물려받으면 폴더가 안 치워진다."""
    code = HOLD.replace("    input()", "    wipsnap._spawn(['sleep', '60'], stdin=-3, stdout=-3, stderr=-3); print('섰다', flush=True)\n    input()")
    p = subprocess.Popen([sys.executable, "-c", code, str(temp)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                         cwd=os.path.dirname(os.path.abspath(wipsnap.__file__)))
    p.stdout.readline()
    p.stdout.readline()
    kids = subprocess.run(["pgrep", "-P", str(p.pid)], capture_output=True, text=True).stdout.split()
    try:
        p.kill()
        p.wait()
        assert kids and wipsnap.sweep_temp() == 1 and os.listdir(temp) == []
    finally:
        for k in kids:
            os.kill(int(k), 9)


# ── 못 읽은 워크트리는 없어진 것이 아니다 ──

@pytest.mark.parametrize("what", ["목록", "자리", "빈 자리"])
def test_prune_skips_a_repo_it_cannot_read(repo, monkeypatch, what):
    monkeypatch.setattr(wipsnap, "LOST_KEEP_S", -1)
    for n in ("w1", "lost"):
        (add_wt(repo, n) / "a.txt").write_text(n)
    snap(repo)
    git(repo, "worktree", "remove", "--force", str(repo.parent / "lost"))
    top = repo / ".git" / "worktrees"
    link = top / "w1" / "gitdir"
    text = link.read_text()
    if what == "빈 자리":
        link.write_text("")
    else:
        os.chmod(top if what == "목록" else link, 0)
    try:
        with pytest.raises(wipsnap.WipError):
            wipsnap.prune(str(repo), PC, "main")
    finally:
        os.chmod(top, 0o755)
        os.chmod(link, 0o644)
        link.write_text(text)
    assert ref(repo, "w1") and ref(repo, "lost")
    assert wipsnap.prune(str(repo), PC, "main") == [f"refs/wip/{PC}/lost"]


def test_prune_keeps_a_worktree_on_an_unreadable_place(repo, monkeypatch):
    monkeypatch.setattr(wipsnap, "LOST_KEEP_S", -1)
    far = repo.parent / "far"
    far.mkdir()
    git(repo, "worktree", "add", "-q", "-b", "w1", str(far / "w1"))
    (far / "w1" / "a.txt").write_text("고침")
    snap(repo)
    os.chmod(far, 0)
    try:
        assert wipsnap.prune(str(repo), PC, "main") == [] and ref(repo, "w1")
    finally:
        os.chmod(far, 0o755)


def test_a_record_without_its_place_is_a_vanished_worktree(repo, monkeypatch):
    """`gitdir` 가 없는 것은 못 읽은 것이 아니다 — 그것 하나로 걷기가 영영 멈추지 않는다."""
    monkeypatch.setattr(wipsnap, "LOST_KEEP_S", -1)
    (add_wt(repo, "w1") / "a.txt").write_text("고침")
    snap(repo)
    os.unlink(repo / ".git" / "worktrees" / "w1" / "gitdir")
    assert wipsnap.prune(str(repo), PC, "main") == [f"refs/wip/{PC}/w1"]
