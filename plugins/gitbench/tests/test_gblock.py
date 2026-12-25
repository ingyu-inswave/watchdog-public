"""gblock — 프로세스 안 잠금·머지 워커 락·busy 검사·세션 수."""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)

import gbgit  # noqa: E402
import gblock  # noqa: E402
import merge_worker  # noqa: E402
import sessguard  # noqa: E402
import sessionlist  # noqa: E402
from gbfixture import git, world  # noqa: E402,F401
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)
from gbgit import GitError  # noqa: E402
from gbrepos import Repo  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_hook():
    yield
    gbgit.set_hook(None)


def _work(world):
    return Repo("w:c", "c", "w", world.clone, "")


def _reg(world):
    return Repo("r:edge", "edge", "r", world.clone, "main")


def test_writing_rejects_second_writer(world):
    repo = _work(world)
    with gblock.writing(repo):
        with pytest.raises(GitError) as e:
            with gblock.writing(repo):
                pass
        assert e.value.status == 409 and "다른 쓰기 작업이 진행 중" in e.value.msg
    with gblock.writing(repo):                      # 나온 뒤엔 다시 잡힌다
        pass


def test_writing_other_repo_not_blocked(world):
    with gblock.writing(_work(world)):
        with gblock.writing(Repo("w:d", "d", "w", world.wt, "")):
            pass


def test_fetch_registered_repo_409_when_merge_lock_held(world):
    held = merge_worker.acquire_lock("edge")
    assert held is not None
    try:
        with pytest.raises(GitError) as e:
            with gblock.writing(_reg(world)):
                pass
        assert e.value.status == 409 and "머지 큐" in e.value.msg
        with gblock.writing(Repo("w:c", "c", "w", world.clone, "")):    # 작업 폴더는 영향 없음
            pass
    finally:
        held.close()


def test_writing_bad_key_is_409(world):
    with pytest.raises(GitError) as e:
        with gblock.writing(Repo("r:bad key", "bad key", "r", world.clone, "main")):
            pass
    assert e.value.status == 409 and "머지 큐" in e.value.msg


def test_writing_releases_merge_lock_after(world):
    with gblock.writing(_reg(world)):
        again = merge_worker.acquire_lock("edge")
        assert again is None                        # 안에서는 쥐고 있다
    again = merge_worker.acquire_lock("edge")
    assert again is not None
    again.close()


def test_writing_busy_409(world):
    repo = _reg(world)
    head = git(world.env, world.clone, "rev-parse", "HEAD")
    gd = git(world.env, world.clone, "rev-parse", "--absolute-git-dir")
    with open(os.path.join(gd, "MERGE_HEAD"), "w") as f:
        f.write(head + "\n")
    for _ in range(2):                              # 두 번째도 "진행 중" 이 아닌 busy — 앞 실패가 잠금을 풀었다
        with pytest.raises(GitError) as e:
            with gblock.writing(repo):
                pass
        assert e.value.status == 409 and e.value.msg == "쓰기 거부: 머지가 진행 중"
    held = merge_worker.acquire_lock("edge")        # 머지 워커 락도 풀렸다
    assert held is not None
    held.close()


def test_session_count(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".claude" / "worktrees" / "x").mkdir(parents=True)
    (tmp_path / "repo-other").mkdir()
    rows = [
        {"bg": "a", "cwd": str(repo), "spare": False},
        {"bg": "b", "cwd": str(repo / ".claude" / "worktrees" / "x"), "spare": False},
        {"bg": "c", "cwd": str(tmp_path / "repo-other"), "spare": False},
        {"bg": "d", "cwd": str(repo), "spare": True},
        {"bg": "e", "cwd": "", "spare": False},
        {"bg": "f", "cwd": str(repo), "spare": False, "pc": "w1"},      # 다른 PC 의 같은 이름 폴더
    ]
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: rows)
    monkeypatch.setattr(sessionlist, "job_state", lambda bg: None)
    assert gblock.session_count(str(repo)) == 2

    def boom(*a, **k):
        raise sessguard.RegistryError("못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", boom)
    assert gblock.session_count(str(repo)) is None


def test_writing_lock_is_per_realpath(world, tmp_path):
    # 키가 달라도 같은 실제 폴더면 쓰기 하나
    link = tmp_path / "clone-link"
    os.symlink(world.clone, link)
    a = Repo("w:a", "a", "w", world.clone, "")
    b = Repo("w:b", "b", "w", link, "")
    with gblock.writing(a):
        with pytest.raises(GitError) as e:
            with gblock.writing(b):
                pass
    assert e.value.status == 409 and e.value.msg == "이 저장소에서 다른 쓰기 작업이 진행 중"
    with gblock.writing(b):                        # 풀린 뒤엔 다시 잡힌다
        pass
