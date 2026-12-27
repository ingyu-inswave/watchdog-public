"""3-way 머지는 산 폴더 밖에서 만들고 다 되면 올린다(이슈 #20748).

산 폴더의 `git merge --no-ff` 는 거절될 때 폴더 전체를 HEAD 로 되돌렸다가 stash 를 되붙인다. 그 사이 다른 세션이 쓴 줄이
사라지고 되붙이기가 지면 미커밋 변경이 통째로 빠진다. 충돌이면 산 파일에 충돌 표식을 썼다가 지운다.

축: ① 거절되는 머지(겹침, 스테이지, 충돌)는 산 폴더의 어느 파일도 다시 쓰지 않는다 ② 되는 머지는 `git merge --no-ff` 와 같은
트리·부모·문구를 남긴다 ③ 만드는 사이 HEAD 가 움직이면 새 끝 위에 다시 만든다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import merge_worker  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import _sh, conn, repo  # noqa: E402,F401

ENV = {"GIT_REFLOG_ACTION": "merge feature"}


def _commit(repo, name, text, msg="base moves"):
    (repo / name).write_text(text)
    _sh(repo, "add", name); _sh(repo, "commit", "-m", msg)


def _on_feature(repo, name, text):
    _sh(repo, "checkout", "-q", "feature")
    _commit(repo, name, text, "feature more")
    _sh(repo, "checkout", "-q", "develop")


def _files(repo):
    """산 폴더 파일마다 (inode, mtime, 글) — 같은 글로 다시 써도 앞의 둘이 바뀐다."""
    return {str(p.relative_to(repo)): (p.stat().st_ino, p.stat().st_mtime_ns, p.read_bytes())
            for p in repo.rglob("*") if p.is_file() and ".git" not in p.relative_to(repo).parts}


def _merge(repo):
    return merge_worker._merge_outside(str(repo), "feature", "[#1] 머지", ENV)


@pytest.fixture
def live(repo, monkeypatch):  # noqa: F811
    """base 가 앞서 나갔고, 머지와 무관한 추적 파일에 다른 세션의 미커밋 글이 있다."""
    monkeypatch.setattr(merge_worker, "INDEX_LOCK_WAIT_SEC", 0)
    _commit(repo, "MEMORY.md", "목차\n")
    _on_feature(repo, "a.txt", "feature 가 고쳤다\n")
    (repo / "MEMORY.md").write_text("목차\n다른 세션의 줄\n")
    return repo


def _dirty_overlap(repo):
    (repo / "a.txt").write_text("세션이 고치는 중\n")


def _staged_overlap(repo):
    _dirty_overlap(repo)
    _sh(repo, "add", "a.txt")


def _untracked_overlap(repo):
    (repo / "b.txt").write_text("사람이 만든 미추적 파일\n")


def _conflict(repo):
    _commit(repo, "a.txt", "develop 도 고쳤다\n")


@pytest.mark.parametrize("spoil, phrase", [
    (_dirty_overlap, "local changes to the following files would be overwritten"),
    (_staged_overlap, "local changes to the following files would be overwritten"),
    (_untracked_overlap, "untracked working tree files would be overwritten"),
    (_conflict, "CONFLICT (content): Merge conflict in a.txt")])
def test_a_refused_merge_rewrites_nothing_in_the_live_folder(live, spoil, phrase):
    spoil(live)
    head, files, status = _sh(live, "rev-parse", "HEAD"), _files(live), _sh(live, "status", "--porcelain")
    rc, out, err = _merge(live)
    assert rc not in (0, 124) and phrase in out + err
    assert merge_worker._is_contention_error(out, err) == (spoil is not _conflict)
    assert _files(live) == files and _sh(live, "status", "--porcelain") == status
    assert _sh(live, "rev-parse", "HEAD") == head and not (live / ".git" / "MERGE_HEAD").exists()


def test_an_overlap_that_appears_during_the_gate_keeps_the_other_sessions_text(live, conn, monkeypatch):  # noqa: F811
    """워커의 처리 전체로 — 사전 검사 뒤에 생긴 겹침이 경합으로 끝나고 산 폴더는 그대로다."""
    seen = {}

    def gate(*_a, **_k):
        _dirty_overlap(live)
        seen.update(_files(live))
        return True, "게이트 초록"
    monkeypatch.setattr(merge_worker, "run_gate", gate)
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: None)
    monkeypatch.setattr(merge_worker, "_notify", lambda *a, **k: None)
    rid = tracker.merge_req_create(conn, tracker.create(conn, "이슈", size="M"), "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "contention", summary
    assert _files(live) == seen


def _attrs(repo):
    """양쪽이 같은 자리에 줄을 더한 union 파일, 이름을 바꾼 파일, 우리 쪽을 지키는 드라이버."""
    _sh(repo, "config", "merge.ours.driver", "true")
    _commit(repo, ".gitattributes", "*.jsonl merge=union\n*.lock merge=ours\n")
    _commit(repo, "log.jsonl", "0\n"); _commit(repo, "x.lock", "0\n")
    _commit(repo, "old.txt", "".join(f"{i}\n" for i in range(30)))
    _sh(repo, "checkout", "-q", "-b", "feature2")
    _commit(repo, "log.jsonl", "0\n브랜치\n"); _commit(repo, "x.lock", "브랜치\n")
    _sh(repo, "mv", "old.txt", "new.txt"); _sh(repo, "commit", "-m", "rename")
    _sh(repo, "checkout", "-q", "develop")
    _commit(repo, "log.jsonl", "0\n산 폴더\n"); _commit(repo, "x.lock", "산 폴더\n")
    _commit(repo, "old.txt", "".join(f"{i}\n" for i in range(30)) + "더함\n")


def test_the_commit_equals_what_git_merge_makes(repo, tmp_path):  # noqa: F811
    _attrs(repo)
    head = _sh(repo, "rev-parse", "HEAD")
    side = tmp_path / "side"
    _sh(repo, "worktree", "add", "-q", "--detach", str(side), head)
    _sh(side, "merge", "--no-ff", "feature2", "-m", "[#1] 머지")
    rc, _out, err = merge_worker._merge_outside(str(repo), "feature2", "[#1] 머지", ENV)
    assert rc == 0, err
    ours, git = (_sh(at, "log", "-1", "--format=%T|%P|%B|%an|%ae|%cn") for at in (repo, side))
    assert ours == git
    assert sorted((repo / "log.jsonl").read_text().split()) == ["0", "브랜치", "산", "폴더"]
    assert (repo / "x.lock").read_text() == "산 폴더\n" and (repo / "new.txt").read_text().endswith("더함\n")
    assert _sh(repo, "rev-parse", "ORIG_HEAD") == head and _sh(repo, "status", "--porcelain") == ""


def test_a_merge_keeps_unrelated_uncommitted_text(live):
    before = _files(live)["MEMORY.md"]
    rc, _out, err = _merge(live)
    assert rc == 0, err
    assert _files(live)["MEMORY.md"] == before and (live / "a.txt").read_text() == "feature 가 고쳤다\n"


def test_a_branch_already_in_base_makes_no_commit(repo):  # noqa: F811
    _sh(repo, "merge", "-q", "--ff-only", "feature")
    head = _sh(repo, "rev-parse", "HEAD")
    assert _merge(repo)[0] == 0 and _sh(repo, "rev-parse", "HEAD") == head


def _moving(repo, monkeypatch, times):
    real, made = merge_worker._make_merge, []

    def make(*a):
        out = real(*a)
        made.append(out[1])
        if len(made) <= times:
            _commit(repo, f"sync{len(made)}.txt", "x\n", "auto-sync(start)")
        return out
    monkeypatch.setattr(merge_worker, "_make_merge", make)
    return made


def test_a_head_that_moved_meanwhile_is_merged_on_the_new_tip(live, monkeypatch):
    made = _moving(live, monkeypatch, 1)
    rc, _out, err = _merge(live)
    assert rc == 0 and len(made) == 2, err
    assert _sh(live, "rev-parse", "HEAD") == made[1] and (live / "sync1.txt").exists()
    assert _sh(live, "log", "-1", "--format=%s", "HEAD^1") == "auto-sync(start)"


def test_a_head_that_never_stops_is_held_without_repair(live, conn, monkeypatch):  # noqa: F811
    made = _moving(live, monkeypatch, 99)
    repairs = []
    monkeypatch.setattr(merge_worker, "run_gate", lambda *a, **k: (True, "게이트 초록"))
    monkeypatch.setattr(merge_worker, "launch_repair", lambda *a, **k: repairs.append(a))
    monkeypatch.setattr(merge_worker, "_notify", lambda *a, **k: None)
    rid = tracker.merge_req_create(conn, tracker.create(conn, "이슈", size="M"), "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "held" and "또 움직였다" in summary and not repairs
    assert len(made) == merge_worker.MERGE_REMAKE and tracker.merge_req(conn, rid)["state"] == "approved"


@pytest.mark.parametrize("name, body, ok", [
    ("commit-msg", 'grep -q "^\\[#" "$1"', True), ("commit-msg", "echo 제목이 틀렸다 >&2; exit 1", False),
    ("prepare-commit-msg", '[ "$2" = merge ] && echo "Session: x" >> "$1"', True)])
def test_message_hooks_run_as_git_merge_did(live, tmp_path, name, body, ok):
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    (hooks / name).write_text(f"#!/bin/sh\n{body}\n")
    os.chmod(hooks / name, 0o755)
    _sh(live, "config", "core.hooksPath", str(hooks))
    head, files = _sh(live, "rev-parse", "HEAD"), _files(live)
    rc, _out, err = _merge(live)
    if not ok:
        assert rc != 0 and "제목이 틀렸다" in err and _files(live) == files and _sh(live, "rev-parse", "HEAD") == head
        return
    assert rc == 0, err
    assert ("Session: x" in _sh(live, "log", "-1", "--format=%B")) == name.startswith("prepare")
