"""다른 PC 가 없으면 `/code` 가 부르는 git 이 다른 PC 를 알기 전과 같다(이슈 #20676). 수는 그 커밋의 앞(`adda060b1^`)에서 이 파일을 돌려 잰 값이다."""
import subprocess

import pytest

import codecache
import codeview
import config
import livediff

GIT = {"": 5, "changes": 9, "blob/a.py": 15, "tree": 12, "blob/new.py": 15}


@pytest.fixture
def repo(tmp_path, monkeypatch, request):
    at, wt = tmp_path / "repo", tmp_path / "repo" / ".worktrees" / "i1"
    at.mkdir()

    def git(*args, cwd=at):
        subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, check=True)
    git("init", "-q", "-b", "main")
    (at / "a.py").write_text("one\n")
    git("add", "a.py")
    git("commit", "-qm", request.node.name)                     # 시험마다 다른 sha — sha 로 기억한 것이 앞 시험에서 안 넘어온다
    git("worktree", "add", "-q", "-b", "feat", str(wt))
    (wt / "a.py").write_text("two\n")
    git("commit", "-qam", "feat", cwd=wt)
    (wt / "a.py").write_text("three\n")
    (wt / "new.py").write_text("새것\n")
    monkeypatch.setenv("WATCHDOG_MIRROR_DIR", str(tmp_path / "mirror"))
    monkeypatch.setattr(config, "MERGE_REPOS", {"demo": {"path": str(at), "base": "main", "label": "demo"}})
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", [str(at)])
    monkeypatch.setattr(config, "CODE_CACHE_DIR", str(tmp_path / "cache"), raising=False)
    monkeypatch.setattr(codecache, "build_soon", lambda *a: None)          # 뒤에서 도는 git 이 수에 섞이지 않게
    return at


@pytest.mark.parametrize("action", GIT)
def test_alone_the_code_screens_ask_git_as_before(repo, monkeypatch, action):
    for memo in (codeview._BRANCH_MAP_CACHE, livediff._changes_cache):
        memo.clear()
    ran, real = [], subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda argv, *a, **kw: ran.append([str(x) for x in argv]) or real(argv, *a, **kw))
    r = codeview.handle(f"/code/demo/feat/{action}" if action else "/code", {})
    assert r.code == 200 and "워크트리를 모른다" not in r.body and "커밋 안 한 것은 모른다" not in r.body and "— 모름" not in r.body
    assert not [a for a in ran if any("refs/pc" in x or "refs/wip" in x for x in a)]
    assert len(ran) == GIT[action]
