"""gbgit 읽기 — ref 검증·트리·로그·상세·차이."""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)

import gbgit  # noqa: E402
from gbgit import GitError  # noqa: E402
from gbfixture import git, scene, world  # noqa: E402,F401
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)


@pytest.fixture(autouse=True)
def _reset_hook():
    yield
    gbgit.set_hook(None)


def _commit(world, cwd, name, text=None, msg=None):
    """파일 하나를 쓰고 커밋한다 — 새 sha 를 돌려준다."""
    (cwd / name).write_text(text if text is not None else f"{name}\n")
    git(world.env, cwd, "add", name)
    git(world.env, cwd, "commit", "-m", msg or f"add {name}")
    return git(world.env, cwd, "rev-parse", "HEAD")


# ---------- resolve_ref ----------

def test_check_ref_text():
    for bad in (None, 5, "", "-x", "a" * 513, "a\x01", "a\x7f", "a\nb"):
        with pytest.raises(GitError) as e:
            gbgit.check_ref_text(bad)
        assert e.value.status == 400
    assert gbgit.check_ref_text("refs/heads/main") == "refs/heads/main"
    assert gbgit.check_ref_text("a" * 512)


def test_resolve_ref_four_steps(world):
    with pytest.raises(GitError) as e:
        gbgit.resolve_ref(world.clone, "refs/notes/x")
    assert e.value.status == 400 and "refs/heads·refs/remotes·refs/tags" in e.value.msg
    for bad in ("refs/heads/main~1", "refs/heads/main^{tree}", "-x", "a\x01",
                "refs/heads/nope", "refs/heads/"):
        with pytest.raises(GitError) as e:
            gbgit.resolve_ref(world.clone, bad)
        assert e.value.status == 400
    full, sha = gbgit.resolve_ref(world.clone, "refs/heads/main")
    assert full == "refs/heads/main" and len(sha) == 40
    assert sha == git(world.env, world.clone, "rev-parse", "main")


def test_resolve_ref_short_name_becomes_full(world):
    full, sha = gbgit.resolve_ref(world.clone, "main")
    assert full == "refs/heads/main"
    full, _ = gbgit.resolve_ref(world.clone, "origin/main")
    assert full == "refs/remotes/origin/main"
    with pytest.raises(GitError) as e:
        gbgit.resolve_ref(world.clone, "no-such-ref")
    assert e.value.status == 400


def test_resolve_ref_same_name_tag_and_branch(world):
    """브랜치 v1 과 태그 v1 이 다른 커밋 → 각 전체 ref 가 제 sha."""
    git(world.env, world.clone, "branch", "v1", "main")
    git(world.env, world.clone, "tag", "v1", "main~1")
    head, older = (git(world.env, world.clone, "rev-parse", r) for r in ("main", "main~1"))
    assert gbgit.resolve_ref(world.clone, "refs/heads/v1") == ("refs/heads/v1", head)
    assert gbgit.resolve_ref(world.clone, "refs/tags/v1") == ("refs/tags/v1", older)
    # 짧은 이름은 git 규칙(태그 우선)대로 풀리고 전체 이름도 그 쪽을 가리킨다
    full, sha = gbgit.resolve_ref(world.clone, "v1")
    assert (full, sha) == ("refs/tags/v1", older)


# ---------- 기본 읽기 ----------

def test_current_head_dirty(world):
    assert gbgit.current(world.clone) == "main"
    assert gbgit.head_sha(world.clone) == git(world.env, world.clone, "rev-parse", "HEAD")
    assert gbgit.dirty_files(world.clone) == []
    (world.clone / "one.txt").write_text("changed\n")
    (world.clone / "untracked.txt").write_text("x\n")       # 추적 안 된 파일은 안 센다
    git(world.env, world.clone, "mv", "two.txt", "moved.txt")  # R: 옛 경로는 건너뜀
    assert sorted(gbgit.dirty_files(world.clone)) == ["moved.txt", "one.txt"]


# ---------- refs ----------

def test_refs_shape_and_ahead_behind(world):
    _commit(world, world.clone, "local.txt")
    git(world.env, world.clone, "tag", "-a", "old", "-m", "o", "main~1")
    env2 = {**world.env, "GIT_COMMITTER_DATE": "2030-01-01T00:00:00"}
    git(env2, world.clone, "tag", "-a", "newer", "-m", "n")
    git(env2, world.clone, "tag", "light")                       # 가벼운 태그도 목록에 든다
    r = gbgit.refs(world.clone)
    assert r["current"] == "main" and r["detached"] is False
    assert r["head"] == git(world.env, world.clone, "rev-parse", "HEAD")
    assert r["remotes"] == ["origin"]
    main = next(x for x in r["local"] if x["name"] == "main")
    assert (main["ahead"], main["behind"], main["gone"]) == (1, 0, False)
    assert main["upstream"] == "origin/main" and main["worktree"] is None
    assert len(main["sha"]) == 40 and main["subject"] == "add local.txt"
    assert main["ref"] == "refs/heads/main"
    names = [x["name"] for x in r["remote"]]
    assert "origin/main" in names and "origin/HEAD" not in names
    assert all(x["remote"] == "origin" for x in r["remote"])
    tnames = [x["name"] for x in r["tags"]]
    assert tnames.index("newer") < tnames.index("old")           # 최신순
    assert all(x["commit"] is True for x in r["tags"])
    tag_old = next(x for x in r["tags"] if x["name"] == "old")
    assert tag_old["sha"] == git(world.env, world.clone, "rev-parse", "main~1")   # 주석 태그는 벗긴 sha
    assert isinstance(r["fetched_at"], (float, type(None)))


def test_refs_behind(world):
    _commit(world, world.seed, "far.txt")
    git(world.env, world.seed, "push", "origin", "main")
    git(world.env, world.clone, "fetch", "origin")
    main = next(x for x in gbgit.refs(world.clone)["local"] if x["name"] == "main")
    assert (main["ahead"], main["behind"]) == (0, 1)


def test_refs_marks_other_worktree_and_rebase(world):
    # feature(wt)는 clone 에서 보면 다른 worktree 에서 체크아웃 중
    r = gbgit.refs(world.clone)
    feat = next(x for x in r["local"] if x["name"] == "feature")
    assert feat["worktree"] == os.path.realpath(world.wt) and feat["worktreeBusy"] is None
    assert next(x for x in r["local"] if x["name"] == "main")["worktree"] is None
    # wt 에서 rebase 를 충돌로 멈춘다
    _commit(world, world.clone, "one.txt", "main side\n", "m")
    _commit(world, world.wt, "one.txt", "feature side\n", "f")
    p = git(world.env, world.wt, "rebase", "main", check=False)
    assert (world.wt / ".git").exists()
    assert gbgit.current(world.wt) is None                          # rebase 중엔 detached 로 보인다
    states = gbgit.worktree_states(world.clone)
    assert states["refs/heads/feature"] == {"path": os.path.realpath(world.wt), "busy": "rebase"}
    feat = next(x for x in gbgit.refs(world.clone)["local"] if x["name"] == "feature")
    assert feat["worktreeBusy"] == "rebase"
    # wt 자신에서 보면 경로는 None(이 폴더), busy 는 rebase
    assert gbgit.worktree_states(world.wt)["refs/heads/feature"] == {"path": None, "busy": "rebase"}


def test_refs_bisect_busy(world):
    git(world.env, world.wt, "bisect", "start")
    st = gbgit.worktree_states(world.clone)["refs/heads/feature"]
    assert st["busy"] == "bisect" and st["path"] == os.path.realpath(world.wt)


def test_refs_gone_upstream(world):
    git(world.env, world.clone, "branch", "topic")
    git(world.env, world.clone, "push", "-u", "origin", "topic")
    git(world.env, world.remote, "branch", "-D", "topic")
    git(world.env, world.clone, "fetch", "--prune")
    topic = next(x for x in gbgit.refs(world.clone)["local"] if x["name"] == "topic")
    assert topic["gone"] is True and topic["upstream"] == "origin/topic"


def test_refs_merged(world):
    _commit(world, world.wt, "feat.txt")                           # feature 에만 있는 커밋, upstream 없음
    git(world.env, world.clone, "branch", "done", "main~1")        # HEAD(main)에 들어 있음
    git(world.env, world.clone, "checkout", "-q", "-b", "up")
    _commit(world, world.clone, "up.txt")
    git(world.env, world.clone, "push", "-q", "-u", "origin", "up")    # upstream 에만 들어 있음
    git(world.env, world.clone, "checkout", "-q", "main")
    git(world.env, world.clone, "push", "-q", "origin", "main~1:refs/heads/old")
    git(world.env, world.clone, "fetch", "-q", "origin")
    git(world.env, world.clone, "branch", "z", "main")             # HEAD 에는 있지만 upstream(origin/old)에는 없음
    git(world.env, world.clone, "branch", "-q", "-u", "origin/old", "z")
    git(world.env, world.clone, "branch", "gz", "main")            # upstream 이 지워졌으면 HEAD 를 본다
    git(world.env, world.clone, "config", "branch.gz.remote", "origin")
    git(world.env, world.clone, "config", "branch.gz.merge", "refs/heads/nothere")
    rows = {x["name"]: x for x in gbgit.refs(world.clone)["local"]}
    assert rows["main"]["merged"] is True and rows["done"]["merged"] is True
    assert rows["up"]["merged"] is True
    assert rows["z"]["merged"] is False                            # git branch -d 처럼 upstream 만 본다
    assert rows["gz"]["gone"] is True and rows["gz"]["merged"] is True
    assert rows["feature"]["merged"] is False
    assert {"ref", "name", "sha", "upstream", "ahead", "behind", "gone", "worktree"} <= set(rows["main"])


def test_refs_merged_unborn_head_looks_at_upstream_only(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    from gbfixture import make_env
    env = make_env()
    repo = tmp_path / "r"
    repo.mkdir()
    git(env, repo, "init", "-q", "-b", "a")
    (repo / "x.txt").write_text("x\n")
    git(env, repo, "add", "x.txt")
    git(env, repo, "commit", "-q", "-m", "x")
    git(env, repo, "checkout", "-q", "--orphan", "fresh")          # HEAD 가 아직 없는 브랜치
    r = gbgit.refs(repo)
    assert r["head"] is None
    assert [(x["name"], x["merged"]) for x in r["local"]] == [("a", False)]


def test_refs_empty_repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    from gbfixture import make_env
    env = make_env()
    repo = tmp_path / "empty"
    repo.mkdir()
    git(env, repo, "init", "-b", "main")
    r = gbgit.refs(repo)
    assert r["local"] == [] and r["remote"] == [] and r["tags"] == []
    assert r["current"] == "main" and r["detached"] is False and r["head"] is None
    assert gbgit.head_sha(repo) is None and gbgit.current(repo) == "main"
    assert gbgit.log(repo) == []                                   # 빈 저장소의 로그는 500 이 아니라 빈 목록
    assert gbgit.dirty_files(repo) == []


def test_refs_detached(world):
    git(world.env, world.clone, "checkout", "--detach")
    r = gbgit.refs(world.clone)
    assert r["current"] is None and r["detached"] is True
    assert r["head"] == git(world.env, world.clone, "rev-parse", "HEAD")
    assert len(gbgit.log(world.clone)) == 2                          # detached 도 로그가 선다
    assert gbgit.current(world.clone) is None


def test_fetched_at(world):
    fh = world.clone / ".git" / "FETCH_HEAD"
    if fh.exists():
        fh.unlink()
    r = gbgit.refs(world.clone)
    assert r["fetched_at"] is None and r["fetch_empty"] is False
    git(world.env, world.clone, "fetch", "origin")
    t = gbgit.refs(world.clone)["fetched_at"]
    assert isinstance(t, float) and t == pytest.approx(fh.stat().st_mtime)


def test_fetched_at_empty_fetch_head_is_none(world):
    """실패한 가져오기는 FETCH_HEAD 를 0 바이트로 비우고 mtime 만 새로 쓴다 — 「방금 가져옴」으로 보이면 안 된다."""
    fh = world.clone / ".git" / "FETCH_HEAD"
    git(world.env, world.clone, "fetch", "origin")
    assert gbgit.refs(world.clone)["fetched_at"] is not None
    fh.write_text("")
    assert fh.stat().st_size == 0
    r = gbgit.refs(world.clone)
    assert r["fetched_at"] is None and r["fetch_empty"] is True


# ---------- log ----------

def test_log_compare_not(world):
    a = _commit(world, world.wt, "f1.txt")
    b = _commit(world, world.wt, "f2.txt")
    rows = gbgit.log(world.clone, ref="refs/heads/feature", not_="refs/heads/main")
    assert [x["sha"] for x in rows] == [b, a]
    x = rows[0]
    assert x["parents"] == [a] and x["author"] == "t" and x["email"] == "t@x"
    assert x["subject"] == "add f2.txt" and "T" in x["date"]
    assert any("feature" in s for s in x["refs"])
    assert len(gbgit.log(world.clone)) == 2                          # ref 없으면 HEAD
    with pytest.raises(GitError) as e:
        gbgit.log(world.clone, n="abc")
    assert e.value.status == 400
    with pytest.raises(GitError) as e:
        gbgit.log(world.clone, skip="-1")
    assert e.value.status == 400
    seen = []
    gbgit.set_hook(lambda argv, env: seen.append(list(argv)))
    assert len(gbgit.log(world.clone, n="5000")) <= 1000
    assert "--max-count=1000" in seen[-1]
    gbgit.log(world.clone, n="0")
    assert "--max-count=1" in seen[-1]
    assert len(gbgit.log(world.clone, n="1", skip="1")) == 1


def test_log_q_is_literal(world):
    _commit(world, world.clone, "x.txt", msg="has a.b inside")
    _commit(world, world.clone, "y.txt", msg="has axb inside")
    subs = [x["subject"] for x in gbgit.log(world.clone, q="a.b")]
    assert subs == ["has a.b inside"]
    assert gbgit.log(world.clone, q="a?b") == []
    assert gbgit.log(world.clone, q="--all") == []                  # 옵션으로 해석되지 않는다
    assert len(gbgit.log(world.clone, author="T")) >= 1              # 대소문자 무시
    assert gbgit.log(world.clone, author="nobody") == []


def test_log_filter_rejects_control_chars(world):
    for kw in ({"q": "a\x00b"}, {"author": "a\x00b"}, {"q": "a\nb"}, {"author": "\x1f"}):
        with pytest.raises(GitError) as e:
            gbgit.log(world.clone, **kw)
        assert e.value.status == 400, kw


# ---------- commit ----------

def test_commit_detail_and_merge_first_parent(world):
    git(world.env, world.clone, "checkout", "-b", "side")
    _commit(world, world.clone, "s.txt")
    git(world.env, world.clone, "checkout", "main")
    _commit(world, world.clone, "m.txt")
    git(world.env, world.clone, "merge", "--no-ff", "-m", "merge side", "side")
    msha = git(world.env, world.clone, "rev-parse", "HEAD")
    d = gbgit.commit(world.clone, msha)
    assert d["sha"] == msha and len(d["parents"]) == 2
    assert d["message"].startswith("merge side")
    assert d["author"] == "t" and d["committer"] == "t" and d["committerEmail"] == "t@x"
    # 첫 부모(main) 기준이므로 side 쪽에서 들어온 s.txt 만 보인다
    assert [(f["status"], f["path"]) for f in d["files"]] == [("A", "s.txt")]
    # 루트 커밋
    root = git(world.env, world.clone, "rev-list", "--max-parents=0", "HEAD")
    r = gbgit.commit(world.clone, root)
    assert r["parents"] == [] and [f["path"] for f in r["files"]] == ["one.txt"]
    assert r["files"][0]["add"] == 1 and r["files"][0]["del"] == 0 and r["files"][0]["binary"] is False
    # 이름 바꿈: oldPath
    git(world.env, world.clone, "mv", "one.txt", "uno.txt")
    git(world.env, world.clone, "commit", "-m", "rename")
    rn = gbgit.commit(world.clone, git(world.env, world.clone, "rev-parse", "HEAD"))
    assert rn["files"][0]["status"] == "R" and rn["files"][0]["oldPath"] == "one.txt"
    assert rn["files"][0]["path"] == "uno.txt"
    # 짧은 sha 도 받아 전체 sha 로 돌려준다
    assert gbgit.commit(world.clone, msha[:8])["sha"] == msha


def test_commit_bad_sha(world):
    with pytest.raises(GitError) as e:
        gbgit.commit(world.clone, "main")
    assert e.value.status == 400 and "sha 형식이 잘못됨" in e.value.msg
    with pytest.raises(GitError) as e:
        gbgit.commit(world.clone, "deadbeef")
    assert e.value.status == 404 and "커밋 없음" in e.value.msg


# ---------- diff ----------

def _head(world, cwd=None):
    return git(world.env, cwd or world.clone, "rev-parse", "HEAD")


def test_diff_basic(world):
    sha = _commit(world, world.clone, "d.txt", "hello\n")
    d = gbgit.diff(world.clone, sha, "d.txt")
    assert "+hello" in d["diff"] and d["truncated"] is False and d["binary"] is False


def test_diff_rejects_paths(world):
    sha = _head(world)
    for bad in ("../x", "/etc/passwd", "a\x00b", "", "a/../b", None):
        with pytest.raises(GitError) as e:
            gbgit.diff(world.clone, sha, bad)
        assert e.value.status == 400, bad
    with pytest.raises(GitError) as e:
        gbgit.diff(world.clone, sha, "nope.txt")
    assert e.value.status == 404 and "이 커밋에 없는 파일" in e.value.msg


def test_diff_truncates_at_512kb(world):
    big = "".join(f"line {i:07d} xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n" for i in range(15000))
    assert len(big) > 700 * 1024
    sha = _commit(world, world.clone, "big.txt", big)
    d = gbgit.diff(world.clone, sha, "big.txt")
    assert d["truncated"] is True and d["binary"] is False
    assert len(d["diff"].encode()) <= 512 * 1024 and d["diff"].endswith("\n")
    assert d["longLine"] is False
    assert gbgit.DIFF_CAP == 512 * 1024


def test_diff_long_single_line(world):
    # 줄바꿈 없는 한 줄이 상한을 넘으면 본문이 통째로 빠진다 — 화면이 까닭을 말하도록 표지를 단다
    sha = _commit(world, world.clone, "one.min.js", "x" * (600 * 1024))
    d = gbgit.diff(world.clone, sha, "one.min.js")
    assert d["truncated"] is True and d["longLine"] is True
    assert len(d["diff"].encode()) <= 512 * 1024
    small = gbgit.diff(world.clone, _commit(world, world.clone, "s.txt"), "s.txt")
    assert small["truncated"] is False and small["longLine"] is False



def test_diff_long_line_without_hunk_header(world, monkeypatch):
    # hunk 머리를 못 찾은 채 잘리면 받은 바이트 전체에 줄바꿈이 있는지로 가른다
    sha = _commit(world, world.clone, "h.txt")
    for raw, want in ((b"diff --git a/h b/h\nindex 1..2\n" + b"y" * 100, False), (b"z" * 100, True)):
        monkeypatch.setattr(gbgit, "_read_capped", lambda *a, raw=raw: (raw, True))
        assert gbgit.diff(world.clone, sha, "h.txt")["longLine"] is want


def test_commit_and_diff_rename_and_root(scene):
    rename = git(scene.env, scene.work, "rev-parse", "refs/heads/main")
    assert git(scene.env, scene.work, "log", "-1", "--format=%s", rename) == "third rename"
    files = gbgit.commit(scene.work, rename)["files"]
    assert {"status": "R", "path": "new.txt", "oldPath": "old.txt"}.items() <= next(
        f for f in files if f["path"] == "new.txt").items()
    assert "rename from old.txt" in gbgit.diff(scene.work, rename, "new.txt")["diff"]
    root = git(scene.env, scene.work, "rev-list", "--max-parents=0", "refs/heads/main")
    c = gbgit.commit(scene.work, root)
    assert c["parents"] == [] and c["message"] == "init"
    assert "+a" in gbgit.diff(scene.work, root, "f.txt")["diff"].split("\n")


def test_diff_binary(world):
    (world.clone / "b.bin").write_bytes(b"\x00\x01\x02" * 100)
    git(world.env, world.clone, "add", "b.bin")
    git(world.env, world.clone, "commit", "-m", "bin")
    sha = _head(world)
    d = gbgit.diff(world.clone, sha, "b.bin")
    assert d["binary"] is True and d["truncated"] is False
    f = gbgit.commit(world.clone, sha)["files"][0]
    assert f["binary"] is True and f["path"] == "b.bin"


def test_diff_uses_literal_pathspecs(world):
    sha = _commit(world, world.clone, "g.txt")
    # 글롭 글자는 파일 목록에 없으니 404 — pathspec 으로 풀리지 않는다
    with pytest.raises(GitError) as e:
        gbgit.diff(world.clone, sha, "*.txt")
    assert e.value.status == 404


# ---------- busy_reason ----------

def test_busy_reason(world):
    assert gbgit.busy_reason(world.clone) is None
    (world.clone / ".git" / "MERGE_HEAD").write_text(_head(world) + "\n")
    assert gbgit.busy_reason(world.clone) == "머지가 진행 중"
    (world.clone / ".git" / "MERGE_HEAD").unlink()
    assert gbgit.busy_reason(world.clone) is None
    # wt 의 index.lock 은 wt 에서만 보인다
    lock = world.clone / ".git" / "worktrees" / "wt" / "index.lock"
    lock.write_text("")
    assert gbgit.busy_reason(world.wt) == "index.lock 이 있음(다른 git 작업 중)"
    assert gbgit.busy_reason(world.clone) is None
    lock.unlink()
    (world.clone / ".git" / "CHERRY_PICK_HEAD").write_text(_head(world) + "\n")
    assert gbgit.busy_reason(world.clone) == "cherry-pick 이 진행 중"
    assert gbgit.busy_reason(world.wt) is None
