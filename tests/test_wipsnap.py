"""떠 두기(`wipsnap`, 이슈 #20676) — 진짜 git 으로 잰다. 세션의 인덱스, HEAD, 파일을 안 건드리는 것이 첫째다."""
import json
import os
import subprocess
import sys

import pytest

import wipsnap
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
    monkeypatch.setenv("GIT_INDEX_FILE", "/없음/index")  # 훅 안에서 불린 꼴
    row = snap(repo)["w1"]
    assert row["error"] is None and row["commit"] and not (tmp_path / "ran").exists()
    monkeypatch.undo()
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
