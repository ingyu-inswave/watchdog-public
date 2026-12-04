"""머지 직전 SDD 원장 사본(이슈 #1024 spec 5.5) — 워크트리가 지워지기 전에 progress.md 를 남긴다."""
import os
import subprocess

import pytest
from helpers import fake_dev_ls

import config
import merge_worker
import tracker


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def wt_repo(tmp_path, monkeypatch):
    """develop + feature 워크트리. 워크트리에 SDD 진척 파일 둘."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t"); _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "branch", "feature")
    wt = tmp_path / "wt"
    _sh(r, "worktree", "add", str(wt), "feature")
    for plan in ("plan-a", "plan-b"):
        d = wt / ".superpowers" / "sdd" / plan
        d.mkdir(parents=True)
        (d / "progress.md").write_text(f"# SDD ledger — plan: plans/{plan}.md\nTask 1: complete (commits aaaaaaa..bbbbbbb)\n")
    fake_dev_ls(r)
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(r))
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    return r, wt


def _row(conn, branch="feature"):
    iid = tracker.create(conn, "원장 사본", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    return iid, tracker.merge_req(conn, rid)


def test_copy_reads_every_progress_file(conn, wt_repo):
    _r, wt = wt_repo
    iid, row = _row(conn)
    assert merge_worker.copy_sdd_ledgers(conn, row, str(wt)) == "copied 2"
    got = tracker.ledger_copies(conn, iid)
    assert [g["file_path"] for g in got] == [".superpowers/sdd/plan-a/progress.md",
                                             ".superpowers/sdd/plan-b/progress.md"]
    assert got[0]["branch"] == "feature" and got[0]["wt_path"] == str(wt)
    assert got[0]["content"].startswith("# SDD ledger — plan: plans/plan-a.md")


def test_copy_is_idempotent_and_keeps_new_versions(conn, wt_repo):
    _r, wt = wt_repo
    iid, row = _row(conn)
    merge_worker.copy_sdd_ledgers(conn, row, str(wt))
    assert merge_worker.copy_sdd_ledgers(conn, row, str(wt)) == "copied 0"   # 같은 내용은 안 쌓인다
    p = wt / ".superpowers" / "sdd" / "plan-a" / "progress.md"
    p.write_text(p.read_text() + "Task 2: complete (commits bbbbbbb..ccccccc)\n")
    assert merge_worker.copy_sdd_ledgers(conn, row, str(wt)) == "copied 1"
    assert len(tracker.ledger_copies(conn, iid)) == 3


def test_no_ledger_is_quiet(conn, tmp_path):
    iid, row = _row(conn)
    assert merge_worker.copy_sdd_ledgers(conn, row, str(tmp_path)) == "copied 0"
    assert not [l for l in tracker.logs(conn, iid) if "원장 사본" in l["text"]]


def test_oversize_file_is_skipped_with_a_log_line(conn, wt_repo, monkeypatch):
    _r, wt = wt_repo
    iid, row = _row(conn)
    monkeypatch.setattr(merge_worker, "LEDGER_COPY_MAX_BYTES", 10)
    assert merge_worker.copy_sdd_ledgers(conn, row, str(wt)) == "copied 0"
    assert any("[원장 사본 건너뜀]" in l["text"] for l in tracker.logs(conn, iid))


def test_quiet_copy_writes_no_log_line(conn, wt_repo, monkeypatch):
    """재시도 스윕(5분마다)은 같은 건너뜀·실패 줄을 쌓지 않는다."""
    _r, wt = wt_repo
    iid, row = _row(conn)
    monkeypatch.setattr(merge_worker, "LEDGER_COPY_MAX_BYTES", 10)
    before = len(tracker.logs(conn, iid))
    assert merge_worker.copy_sdd_ledgers(conn, row, str(wt), quiet=True) == "copied 0"

    def boom(*a, **k):
        raise RuntimeError("흉내 낸 고장")
    monkeypatch.setattr(merge_worker.glob, "glob", boom)
    assert merge_worker.copy_sdd_ledgers(conn, row, str(wt), quiet=True).startswith("failed")
    assert len(tracker.logs(conn, iid)) == before


def test_copy_never_raises_and_says_so(conn, wt_repo, monkeypatch):
    _r, wt = wt_repo
    iid, row = _row(conn)

    def boom(*a, **k):
        raise RuntimeError("흉내 낸 고장")
    monkeypatch.setattr(merge_worker.glob, "glob", boom)
    out = merge_worker.copy_sdd_ledgers(conn, row, str(wt))
    assert out.startswith("failed: RuntimeError")
    assert any("[원장 사본 실패]" in l["text"] for l in tracker.logs(conn, iid))


def test_archive_copies_before_worktree_remove(conn, wt_repo, monkeypatch):
    _r, wt = wt_repo
    iid, row = _row(conn)
    order = []
    real_copy, real_git = merge_worker.copy_sdd_ledgers, merge_worker._git

    def spy_copy(c, r, w, **k):
        order.append("copy")
        return real_copy(c, r, w, **k)

    def spy_git(repo, *args):
        if args[:2] == ("worktree", "remove"):
            order.append("remove")
        return real_git(repo, *args)
    monkeypatch.setattr(merge_worker, "copy_sdd_ledgers", spy_copy)
    monkeypatch.setattr(merge_worker, "_git", spy_git)
    assert merge_worker.archive_after_merge(conn, row, "abc1234") == "removed"
    assert order == ["copy", "remove"]
    assert not wt.exists()
    assert len(tracker.ledger_copies(conn, iid)) == 2       # 워크트리가 사라져도 원장은 남는다


def test_archive_continues_when_copy_breaks(conn, wt_repo, monkeypatch):
    _r, wt = wt_repo
    iid, row = _row(conn)

    def boom(*a, **k):
        raise RuntimeError("흉내 낸 고장")
    monkeypatch.setattr(merge_worker.glob, "glob", boom)
    assert merge_worker.archive_after_merge(conn, row, "abc1234") == "removed"
    assert not wt.exists()


def test_retry_sweep_archive_writes_no_ledger_log(conn, wt_repo, monkeypatch):
    """재시도 스윕(`retry=True`) 경로가 `quiet` 를 넘기는지 — 5분마다 같은 줄이 쌓이던 회귀를 막는다."""
    _r, wt = wt_repo
    iid, row = _row(conn)
    monkeypatch.setattr(merge_worker, "LEDGER_COPY_MAX_BYTES", 10)
    merge_worker.archive_after_merge(conn, row, "abc1234", retry=True)
    assert not any("[원장 사본" in l["text"] for l in tracker.logs(conn, iid))
