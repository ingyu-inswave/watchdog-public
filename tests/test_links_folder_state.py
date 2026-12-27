"""작업 폴더 읽기(`links.folder_state`, 이슈 #20145 r2 16절) — 실제 git 저장소로 잰다.

루트 conftest 가 `links.folder_state` 를 늘 "none" 으로 막으므로, 막기 전(수집 때)의 함수를 잡아 둔다."""
import subprocess

import config
import links

REAL_FOLDER_STATE = links.folder_state


def _run(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


def _repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    _run(r, "init", "-q", "-b", "main")
    _run(r, "config", "user.email", "t@t")
    _run(r, "config", "user.name", "t")
    (r / "a.md").write_text("x\n")
    _run(r, "add", "a.md")
    _run(r, "commit", "-qm", "base")
    _run(r, "checkout", "-qb", "work")
    return r


def _spy(monkeypatch):
    calls, real = [], subprocess.run

    def spy(argv, *a, **kw):
        calls.append(list(argv))
        return real(argv, *a, **kw)
    monkeypatch.setattr(subprocess, "run", spy)
    return calls


def test_reads_take_no_index_lock_and_see_uncommitted_code(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    with monkeypatch.context() as mp:
        mp.setattr(config, "merge_repo", lambda key, **kw: {"base": "main"})
        mp.setattr(links, "_DIFF_MEMO", {})
        mp.setattr(links, "_STATUS_MEMO", {})
        (r / "b.py").write_text("x = 1\n")       # 커밋 안 한 코드
        calls = _spy(mp)
        assert REAL_FOLDER_STATE("k", str(r)) == "code"
    # 산 세션이 같은 워크트리에서 커밋하는 동안 돈다 — `git status` 가 index.lock 을 잡으면 그 커밋이 깨진다
    assert calls and all(a[:2] == ["git", "--no-optional-locks"] for a in calls)


def test_diff_memo_keeps_one_entry_per_folder(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    monkeypatch.setattr(config, "merge_repo", lambda key, **kw: {"base": "main"})
    monkeypatch.setattr(links, "_DIFF_MEMO", {})
    monkeypatch.setattr(links, "_STATUS_MEMO", {})
    assert REAL_FOLDER_STATE("k", str(r)) == "none"
    for i in range(3):
        (r / f"c{i}.py").write_text("x\n")
        _run(r, "add", f"c{i}.py")
        _run(r, "commit", "-qm", f"c{i}")
        links._STATUS_MEMO.clear()
        assert REAL_FOLDER_STATE("k", str(r)) == "code"
    assert len(links._DIFF_MEMO) == 1         # 커밋마다 쌓이지 않는다


def test_unreadable_folder_is_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "merge_repo", lambda key, **kw: {"base": "main"})
    d = tmp_path / "plain"
    d.mkdir()
    assert REAL_FOLDER_STATE("k", str(d)) == "?"
