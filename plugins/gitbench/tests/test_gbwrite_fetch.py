"""gbwrite 가져오기 — 원격 목록·fetch(강제·삭제 플래그 없음)."""
import os
import re
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)

import gbgit  # noqa: E402
import gbwrite  # noqa: E402
from gbfixture import git, world  # noqa: E402,F401
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)
from gbgit import GitError  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_hook():
    yield
    gbgit.set_hook(None)


def _capture():
    seen = []
    gbgit.set_hook(lambda argv, env: seen.append(list(argv)))
    return seen


def _fetch_rows(seen):
    """ssh 설정 조회 같은 곁가지를 빼고 fetch 호출만 — `git -C <경로>` 뒤 첫 인자가 fetch 인 줄."""
    return [a[3:] for a in seen if a[3] == "fetch"]


def _new_remote_commit(world):
    (world.seed / "three.txt").write_text("three\n")
    git(world.env, world.seed, "add", ".")
    git(world.env, world.seed, "commit", "-m", "c3")
    git(world.env, world.seed, "push", "origin", "main")
    return git(world.env, world.seed, "rev-parse", "HEAD")


def test_remotes(world):
    assert gbwrite.remotes(str(world.clone)) == ["origin"]


def test_fetch_all_no_prune(world):
    sha = _new_remote_commit(world)
    seen = _capture()
    r = gbwrite.fetch(str(world.clone))
    assert _fetch_rows(seen) == [["fetch", "--all", "--no-prune", "--recurse-submodules=no"]]
    assert r["ok"] is True
    assert git(world.env, world.clone, "rev-parse", "refs/remotes/origin/main") == sha


def test_fetch_one_remote(world):
    seen = _capture()
    r = gbwrite.fetch(str(world.clone), "origin")
    assert _fetch_rows(seen) == [["fetch", "--no-prune", "--recurse-submodules=no",
                                  "--end-of-options", "origin"]]
    assert r["ok"] is True


def test_fetch_unknown_remote_400(world):
    with pytest.raises(GitError) as e:
        gbwrite.fetch(str(world.clone), "nope")
    assert e.value.status == 400 and "없는 원격: nope" in e.value.msg
    with pytest.raises(GitError) as e:
        gbwrite.fetch(str(world.clone), "-x")
    assert e.value.status == 400
    with pytest.raises(GitError) as e:
        gbwrite.fetch(str(world.clone), 5)
    assert e.value.status == 400


def test_fetch_failure_is_ok_false(world):
    git(world.env, world.clone, "remote", "set-url", "origin", str(world.clone.parent / "없는곳.git"))
    r = gbwrite.fetch(str(world.clone))
    assert r["ok"] is False and r["output"].strip()


def test_no_force_flags_anywhere(world):
    seen = _capture()
    gbwrite.fetch(str(world.clone))
    gbwrite.fetch(str(world.clone), "origin")
    bad = re.compile(r"force|^\+|--mirror|--delete|^-d$|^-D$")
    rows = _fetch_rows(seen)
    assert len(rows) == 2
    assert not [a for row in rows for a in row if bad.search(a)]
    assert all("--no-prune" in row for row in rows)
