"""등록 뒤 가지에 커밋이 더 붙은 실패한 머지 요청 — 이미 기준 브랜치에 들어갔나(이슈 #20754).

큐 3393 은 등록한 커밋이 다른 이름의 가지에 얹혀 main 에 들었는데, 그 뒤 가지에 붙은 커밋 둘(같은 내용이 새 해시로 main 에 있다)
때문에 「수리 중」으로 남았다. 진짜 임시 git 저장소로 잰다 — 접는 것보다 **숨기지 않아야 할 것을 남기는지**가 중하다.
"""
import subprocess

import pytest

import config
import merge_queue
import next_action
import tracker
from helpers import mq_item


def git(repo, *args, ok=True):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert not ok or p.returncode == 0, p.stderr
    return p.stdout.strip()


def commit(repo, name, text):
    (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "commit", "-qm", f"{name} {text[:9]!r}")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def lab(tmp_path, monkeypatch, conn):
    """main 과 가지 `x`(등록한 커밋 하나), 그 커밋으로 실패한 요청 하나. 등록한 커밋은 가지 `ride` 의 머지로 main 에 들었다."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@t")
    git(repo, "config", "user.name", "t")
    commit(repo, "f", "하나\n둘\n셋\n")
    git(repo, "checkout", "-qb", "x")
    sha = commit(repo, "g", "등록한 것\n")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "ride", sha)

    class Lab:
        calls = []
        branch = "x"
    Lab.repo, Lab.sha = repo, sha

    def real(path, *a, timeout=60):
        Lab.calls.append(a)
        p = subprocess.run(["git", "-C", path, *a], capture_output=True, text=True, timeout=30)
        return p.returncode, p.stdout + p.stderr
    monkeypatch.setattr(merge_queue, "_git", real)
    monkeypatch.setattr(merge_queue, "_IN_BASE_MEMO", {})
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(repo))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    iid = tracker.create(conn, "이슈", size="M")
    Lab.rid = tracker.merge_req_create(conn, iid, "x", "초록", repo="edge", head_sha=sha)
    conn.execute("UPDATE merge_request SET base='main' WHERE id=?", (Lab.rid,))
    tracker.merge_req_mark(conn, Lab.rid, "failed", "경합: 게이트가 3회 연속 보류됐다")
    conn.commit()
    Lab.row = staticmethod(lambda **k: dict(tracker.merge_req(conn, Lab.rid), **k))
    git(repo, "checkout", "-q", "x")
    return Lab


def pick(lab, sha, before=()):
    """`sha` 를 main 에 새 해시로 골라 담는다."""
    git(lab.repo, "checkout", "-q", "main")
    git(lab.repo, "commit", "-q", "--allow-empty", "-m", "main 이 앞섰다")
    git(lab.repo, "cherry-pick", sha)
    assert git(lab.repo, "rev-parse", "HEAD") != sha
    git(lab.repo, "checkout", "-q", "x")


def test_tail_whose_content_landed_under_new_hashes_is_landed(lab, conn):
    """큐 3393 그대로 — 화면에서 재시도가 사라지고, 손댈 것과 이슈 목록의 머지 실패에서 빠진다."""
    for n in ("a", "b"):
        pick(lab, commit(lab.repo, n, "뒤에 붙은 것\n"))
    # main 이 같은 자리를 더 고쳐도 그대로다(합쳐 보면 겹침이 나는 때)
    git(lab.repo, "checkout", "-q", "main")
    commit(lab.repo, "a", "main 이 더 고친 것\n")
    assert git(lab.repo, "merge-base", "--is-ancestor", "x", "main", ok=False) == ""
    assert merge_queue.branch_in_base(lab.row()) is True and not merge_queue.tail_left_peek(lab.row())
    rows = tracker.merge_reqs(conn)
    assert merge_queue.superseded_fn(rows)(rows[0]) is True and merge_queue.open_failures(rows) == []
    assert next_action.merge_fail_hits(conn, None) == []
    html = merge_queue.render_page("T")
    assert '<section class="mq-sec" data-sec="needs"' not in html and f"/merge/{lab.rid}/retry" not in html
    card = mq_item(html, lab.rid)
    assert "이미 들어감" in card and "브랜치의 내용이 이미 main 에 들어 있다" in card


def test_an_earlier_failure_of_a_landed_one_points_at_it(lab, conn):
    """큐 3391 — 뒤 요청(3393)도 실패인데 「뒤 요청이 이미 머지됐다」고 말하지 않는다."""
    pick(lab, commit(lab.repo, "a", "든 것\n"))
    later = tracker.merge_req_create(conn, lab.row()["issue_id"], "x", "초록", repo="edge", head_sha=lab.sha)
    conn.execute("UPDATE merge_request SET base='main' WHERE id=?", (later,))
    tracker.merge_req_mark(conn, later, "failed", "경합: 게이트가 3회 연속 보류됐다")
    conn.commit()
    card = mq_item(merge_queue.render_page("T"), lab.rid)
    assert "이미 머지됐다" not in card and "실패(해소됨)" not in card and f"/merge/{lab.rid}/retry" not in card
    assert "재등록됨" in card and f'같은 브랜치를 다시 등록했다(<a href="#mq{later}">큐 {later}</a>)' in card


def test_tail_with_content_missing_from_base_stays_a_failure(lab, conn):
    """뒤에 붙은 커밋 하나라도 main 에 없으면 숨기지 않는다 — 실패 시트는 등록한 커밋은 들었고 나머지가 남았다고 말한다."""
    pick(lab, commit(lab.repo, "a", "든 것\n"))
    commit(lab.repo, "b", "안 든 것\n")
    assert merge_queue.branch_in_base(lab.row()) is False and merge_queue.tail_left_peek(lab.row())
    rows = tracker.merge_reqs(conn)
    assert merge_queue.superseded_fn(rows)(rows[0]) is False and merge_queue.open_failures(rows)
    card = mq_item(merge_queue.render_page("T"), lab.rid)
    assert f"/merge/{lab.rid}/retry" in card and "걱정 없음" not in card
    assert "등록한 커밋은 이미 main 에 있다 — 재시도하면 그 뒤에 붙은 커밋만 들어간다" in card


@pytest.mark.parametrize("hand", [False, True])
def test_a_merge_commit_with_hand_written_content_stays_a_failure(lab, hand):
    """`git cherry` 는 머지 커밋을 건너뛴다 — 손으로 넣은 내용이 든 머지 커밋이 남았으면 안 접고, 그냥 합친 것이면 접는다."""
    git(lab.repo, "checkout", "-q", "main")
    commit(lab.repo, "z", "main 이 앞으로 갔다\n")
    git(lab.repo, "checkout", "-q", "x")
    sha = commit(lab.repo, "a", "든 것\n")
    git(lab.repo, "merge", "-q", "--no-commit", "main")
    if hand:
        (lab.repo / "hand").write_text("머지하며 손으로 넣은 것\n")
        git(lab.repo, "add", "hand")
    git(lab.repo, "commit", "-qm", "합침")
    pick(lab, sha)
    assert git(lab.repo, "cherry", "main", "x") == f"- {sha}", "cherry 만 보면 다 든 것으로 보인다"
    assert merge_queue.branch_in_base(lab.row()) is not hand


def test_same_patch_does_not_fold_when_the_registered_commit_is_not_in_base(lab):
    """main 이 되돌린 고침을 같은 내용으로 다시 올린 요청 — 등록한 커밋이 main 에 없으니 내용이 같아 보여도 남긴다."""
    first = commit(lab.repo, "a", "되돌릴 것\n")
    pick(lab, first)
    git(lab.repo, "checkout", "-q", "main")
    git(lab.repo, "revert", "--no-edit", "HEAD")
    assert "+" not in git(lab.repo, "cherry", "main", "x")
    assert merge_queue.branch_in_base(lab.row(head_sha=first)) is False
    assert not merge_queue.tail_left_peek(lab.row())
    assert not [a for a in lab.calls if a[0] == "cherry"]


def test_unmeasured_tail_is_unknown_and_deleted_branch_reads_the_registered_commit(lab, monkeypatch):
    commit(lab.repo, "a", "뒤에 붙은 것\n")
    real = merge_queue._git
    monkeypatch.setattr(merge_queue, "_git", lambda p, *a, **k: (128, "fatal") if a[0] == "cherry" else real(p, *a, **k))
    assert merge_queue.branch_in_base(lab.row()) is None and not merge_queue.tail_left_peek(lab.row())
    monkeypatch.setattr(merge_queue, "_git", real)
    git(lab.repo, "checkout", "-q", "main")
    git(lab.repo, "branch", "-D", "x")
    merge_queue._IN_BASE_MEMO.clear()
    assert merge_queue.branch_in_base(lab.row()) is True


def test_the_fragment_never_measures(lab, conn):
    """4초마다 다시 받는 조각은 화면이 잰 값만 읽는다."""
    pick(lab, commit(lab.repo, "a", "든 것\n"))
    lab.calls.clear()

    def asked():
        return [a for a in lab.calls if a[0] in ("merge-base", "cherry") or "--diff-merges=remerge" in a]
    assert 'data-sec="needs"' in merge_queue.live_slot_html(conn, token="T") and not asked()
    merge_queue.render_page("T")
    n = len(asked())
    assert n and 'data-sec="needs"' not in merge_queue.live_slot_html(conn, token="T") and len(asked()) == n
