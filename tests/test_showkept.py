"""`showkept` — 지워진 폴더·파일 등록을 커밋에서 되살린다(이슈 #20827). 저장소는 `tmp_path` 의 진짜 git 저장소다."""
import os
import shutil

import pytest

import config
import helpers
import issue_report
import showkept
import showreg
import tracker
from helpers import git_commit, git_tester

REL = "specs/mock"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """`main` 하나와 시안을 커밋한 워크트리 `.claude/worktrees/w1`(가지 `side`)."""
    r = tmp_path / "repo"
    r.mkdir()
    git_tester(r, "init", "-q", "-b", "main")
    git_commit(r, "첫", **{"README": "x\n"})
    wt = r / ".claude" / "worktrees" / "w1"
    git_tester(r, "worktree", "add", "-q", "-b", "side", str(wt))
    git_commit(wt, "시안", **{f"{REL}/index.html": "<p>시안</p>", f"{REL}/shots/a [1].png": "png", f"{REL}/.env": "SECRET=1"})
    monkeypatch.setattr(config, "MERGE_REPOS", {"r": {"path": str(r), "base": "main"}})
    monkeypatch.setattr(showkept, "ROOT", str(tmp_path / "kept"))
    monkeypatch.setattr(showkept, "_miss", {})
    return r


def _row(repo, rel=REL, kind="folder", wt="w1"):
    return {"key": "a" * 32, "kind": kind, "target": os.path.realpath(repo / ".claude" / "worktrees" / wt / rel), "pc": ""}


def _drop(repo):
    git_tester(repo, "worktree", "remove", "--force", str(repo / ".claude" / "worktrees" / "w1"))


def _read(row, name):
    kind, path, _root, _parts = showreg.resolve(row, name)
    return kind, path and open(path, encoding="utf-8").read()


def test_live_folder_is_not_copied(repo):
    row = _row(repo)
    assert showreg.locate(row) == row["target"] and not os.path.exists(showkept.ROOT)


@pytest.mark.parametrize("merged", [True, False])
def test_removed_worktree_folder_comes_back_from_the_commit(repo, merged):
    """머지됐든 아니든 같은 열쇠로 문서와 딸린 그림이 열린다."""
    row = _row(repo)
    if merged:
        git_tester(repo, "merge", "-q", "--no-ff", "-m", "[#1] 머지: side — 관제소 머지 큐", "side")
    _drop(repo)
    assert showreg.check_live(row) == ""
    assert _read(row, "") == ("file", "<p>시안</p>")
    assert _read(row, "shots/a [1].png") == ("file", "png")
    assert showreg.resolve(row, "shots/")[0] == "list"


def test_folder_deleted_later_still_opens(repo):
    """머지 뒤 기준 브랜치에서 치운 시안도 그 워크트리의 가지에는 남아 있다."""
    row = _row(repo)
    git_tester(repo, "branch", "-m", "side", "worktree-w1")
    git_tester(repo, "merge", "-q", "worktree-w1")
    git_tester(repo, "rm", "-rq", REL)
    git_tester(repo, "commit", "-qm", "시안을 지운다")
    _drop(repo)
    assert _read(row, "") == ("file", "<p>시안</p>")


def test_what_the_worker_deleted_stays_closed(repo):
    """워크트리에서 지우고 커밋한 파일은 워크트리가 지워진 뒤에도 안 나온다. 폴더째 지웠으면 등록이 닫힌다."""
    wt = repo / ".claude" / "worktrees" / "w1"
    git_commit(wt, "고객 것", **{f"{REL}/customer.html": "비밀", "specs/other/a.html": "x"})
    git_tester(wt, "rm", "-rq", f"{REL}/customer.html", "specs/other")
    git_tester(wt, "commit", "-qm", "내린다")
    row, other = _row(repo), _row(repo, "specs/other")
    _drop(repo)
    assert showreg.resolve(row, "customer.html")[0] == "none" and _read(row, "") == ("file", "<p>시안</p>")
    assert showreg.locate(other) is None


@pytest.mark.parametrize("branch", ["kept", "merged"])
def test_the_worktrees_own_last_version_comes_back(repo, branch):
    """기준 브랜치에 옛 판이나 뒤에 고친 판이 있어도 그 워크트리의 마지막 판이다 — 이름이 같은 가지에서, 가지가 지워졌으면 머지 커밋에서."""
    git_commit(repo, "옛 판", **{"specs/two/index.html": "옛 판"})
    wt = repo / ".claude" / "worktrees" / "w2"
    git_tester(repo, "worktree", "add", "-q", "-b", "worktree-w2", str(wt))
    git_commit(wt, "새 시안", **{"specs/two/index.html": "새 시안"})
    row = _row(repo, "specs/two", wt="w2")
    if branch == "merged":
        git_tester(repo, "merge", "-q", "--no-ff", "-m", "[#1] 머지: worktree-w2 — 관제소 머지 큐", "worktree-w2")
        git_commit(repo, "뒤에 고친 판", **{"specs/two/index.html": "뒤에 고친 판", "specs/two/more.html": "더한 것"})
    git_tester(repo, "worktree", "remove", "--force", str(wt))
    if branch == "merged":
        git_tester(repo, "branch", "-D", "worktree-w2")
    assert _read(row, "") == ("file", "새 시안") and showreg.resolve(row, "more.html")[0] == "none"


def test_without_the_branch_the_version_of_that_time_comes_back(repo, monkeypatch):
    """가지를 못 찾으면 마지막으로 연 때까지의 커밋이다(`w1` 의 가지는 `side` 라 이름으로 못 찾는다)."""
    monkeypatch.setitem(helpers.GIT_TEST_ENV, "GIT_COMMITTER_DATE", "2026-12-20T10:00:00+0900")
    git_commit(repo / ".claude" / "worktrees" / "w1", "본 판", **{f"{REL}/index.html": "본 판"})
    monkeypatch.setitem(helpers.GIT_TEST_ENV, "GIT_COMMITTER_DATE", "2026-12-25T10:00:00+0900")
    git_commit(repo / ".claude" / "worktrees" / "w1", "뒤 판", **{f"{REL}/index.html": "뒤 판"})
    _drop(repo)
    row = {**_row(repo), "created": "2026-12-19T10:00:00+09:00", "last_opened": "2026-12-20T09:50:00+09:00"}
    assert _read(row, "") == ("file", "본 판")


def test_main_checkout_is_not_brought_back(repo):
    git_commit(repo, "문서", **{"docs/x/index.html": "x"})
    git_tester(repo, "rm", "-rq", "docs/x")
    git_tester(repo, "commit", "-qm", "내린다")
    assert showreg.locate({"kind": "folder", "target": os.path.realpath(repo) + "/docs/x", "pc": ""}) is None


def test_one_slow_restore_does_not_hold_what_is_already_out(repo):
    row = _row(repo)
    _drop(repo)
    path = showreg.locate(row)
    for lock in showkept._locks:
        lock.acquire()
    try:
        assert showreg.locate(row) == path
    finally:
        for lock in showkept._locks:
            lock.release()


def test_guards_stay(repo):
    row = _row(repo)
    _drop(repo)
    for name in (".env", "../../README", "../mock/.env"):
        assert showreg.resolve(row, name)[0] == "none", name
    assert ".env" not in [n for n, _s in showreg.listing_entries(*[showreg.locate(row)] * 2)[1]]


def test_symlink_in_the_commit_is_left_out(repo):
    wt = repo / ".claude" / "worktrees" / "w1"
    (wt / REL / "out").symlink_to("/etc")
    git_tester(wt, "add", "-A")
    git_tester(wt, "commit", "-qm", "링크")
    row = _row(repo)
    _drop(repo)
    assert not os.path.lexists(os.path.join(showreg.locate(row), "out"))


def test_file_row_opens_with_its_siblings(repo):
    row = _row(repo, REL + "/index.html", "file")
    _drop(repo)
    assert _read(row, "index.html") == ("file", "<p>시안</p>")
    assert _read(row, "shots/a [1].png") == ("file", "png")
    assert showreg.resolve(row, "../../README")[0] == "none"


def test_uncommitted_or_foreign_is_gone_and_not_asked_again(repo, tmp_path, monkeypatch):
    calls = []
    real = showkept._restore
    monkeypatch.setattr(showkept, "_restore", lambda *a: calls.append(1) or real(*a))
    row = _row(repo, "specs/never")
    assert showreg.check_live(row) == "gone" and showreg.check_live(row) == "gone" and len(calls) == 1
    assert showreg.check_live({"kind": "folder", "target": str(tmp_path / "else"), "pc": ""}) == "gone" and len(calls) == 1
    assert showkept.in_repo(str(repo / ".claude" / "worktrees" / "w1")) is None        # 워크트리 뿌리


def test_too_big_is_gone(repo, monkeypatch):
    monkeypatch.setattr(showkept, "MAX_BYTES", 4)
    row = _row(repo)
    _drop(repo)
    assert showreg.locate(row) is None and not os.path.exists(showkept.ROOT)


def test_box_comes_back_after_it_is_wiped_and_old_ones_go(repo):
    row = _row(repo)
    _drop(repo)
    path = showreg.locate(row)
    old = os.path.join(showkept.ROOT, "0" * 24)
    os.makedirs(old)
    os.utime(old, (1, 1))
    shutil.rmtree(os.path.dirname(os.path.dirname(path)))
    assert showreg.locate(row) == path and not os.path.exists(old)


def test_purge_keeps_what_a_decision_or_report_points_at(repo):
    c = tracker.connect()
    try:
        iid = tracker.create(c, "시안", size="S")
        keys = {n: n * 32 for n in "abc"}
        for n, k in keys.items():
            c.execute("INSERT INTO show(key, kind, target, workdir, created, issue) VALUES(?,?,?,?,?,?)",
                      (k, "folder", f"/x/{n}", "", "2026-11-01T10:00:00", iid))
        tracker.add_log(c, iid, f"[결정 필요] 시안 — 볼 것: 시안 /show/{keys['a']}/index.html")
        c.execute("INSERT INTO issue_report(id, issue_id, title, created) VALUES(7, ?, '리포트', '2026-11-02T10:00:00')", (iid,))
        c.commit()
        path = issue_report.path_for(iid, 7)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'<a href="/show/{keys["b"]}/">시안</a>')
        assert showreg.purge(c, "2026-12-30T10:00:00") == 1
        assert [showreg.get(c, k) is None for k in keys.values()] == [False, False, True]
    finally:
        c.close()


def test_fail_page_links_the_look_before_it_was_taken_down(repo):
    """워크트리에서 시안을 통째로 지우고 합쳤으면 등록은 닫히고, 주인의 실패 화면이 지우기 전 커밋의 미리보기를 건다. 손님에게는 없다."""
    import showroute
    wt = repo / ".claude" / "worktrees" / "w1"
    git_tester(repo, "branch", "-m", "side", "worktree-w1")
    sha = git_tester(wt, "rev-parse", "HEAD")
    git_tester(wt, "rm", "-rq", REL)
    git_tester(wt, "commit", "-qm", "졸업")
    row = {**_row(repo), "issue": 7, "title": "시안", "created": "2026-12-20T10:00:00"}
    _drop(repo)
    assert showreg.check_live(row) == "gone"
    assert f'/code/r/{sha}/preview/{REL}/index.html"' in showroute.fail_page(row, "gone")
    assert "/code/" not in showroute.fail_page(row, "gone", guest=True)
