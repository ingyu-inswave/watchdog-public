"""머지 큐 — 선언한 보류 경로(`[merge] hold_paths`)를 바꾸는 브랜치는 머지하지 않고 보류한다(이슈 #20114).

claude-home 은 대화 기록(`projects/**/*.jsonl`)을 추적하지 않는다(이슈 #20100). 산 기록이 무시 파일이라 미커밋 겹침
검사도 git 도 못 보고, 기록을 더한 브랜치가 머지되면 산 기록이 조용히 덮였다.

그물의 축: ① 걸리면 held(approved)이고 메인 체크아웃 파일·HEAD 가 그대로다 ② 안 걸리는 브랜치와 칸 없는 저장소는
종전대로 머지된다 ③ 게이트 뒤에 들어온 커밋도 걸린다 ④ 브랜치를 고치면 사람 손 없이 다시 간다 ⑤ 못 재면 보류다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import config  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import _sh, conn, repo  # noqa: E402,F401

LIVE = "projects/proj/live.jsonl"


@pytest.fixture
def home(repo, monkeypatch):                                  # noqa: F811
    """대화 기록을 무시하는 저장소 + 메인 체크아웃의 산 기록 + 보류 경로 선언. feature 는 b.txt 만 더한 채다."""
    (repo / ".gitignore").write_text("projects/**/*.jsonl\n")
    _sh(repo, "add", ".gitignore"); _sh(repo, "commit", "-m", "기록을 무시한다")
    _sh(repo, "checkout", "feature"); _sh(repo, "merge", "--no-edit", "develop"); _sh(repo, "checkout", "develop")
    _write(repo, LIVE, "산 기록\n")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "hold_paths", ("projects/**/*.jsonl",))
    return repo


@pytest.fixture
def seen(monkeypatch):
    out = {"repair": [], "notes": []}
    monkeypatch.setattr(merge_worker, "launch_repair", lambda *a, **kw: out["repair"].append(a[1]))
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, msg, **kw: out["notes"].append((title, msg)))
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: None)
    return out


def _write(root, path, text):
    p = root / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def _commit_on_feature(repo, path, text, tmp_path, name="wt"):      # noqa: F811
    """메인 체크아웃을 건드리지 않고 딴 워크트리에서 feature 에 커밋한다 — 실제 세션이 일하는 꼴이다."""
    wt = tmp_path / name
    _sh(repo, "worktree", "add", str(wt), "feature")
    _write(wt, path, text)
    _sh(wt, "add", "-f", path); _sh(wt, "commit", "-m", f"{path} 를 더한다")
    _sh(repo, "worktree", "remove", "--force", str(wt))


def _row(conn):                                               # noqa: F811
    iid = tracker.create(conn, "이슈", size="S")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    return rid


def _untouched(repo, head):                                   # noqa: F811
    assert (repo / LIVE).read_text() == "산 기록\n"
    assert _sh(repo, "rev-parse", "HEAD") == head and _sh(repo, "ls-files", "projects") == ""


def test_branch_adding_held_path_is_held_and_live_file_stays(conn, home, seen, tmp_path):   # noqa: F811
    _commit_on_feature(home, LIVE, "브랜치 판\n", tmp_path)
    head = _sh(home, "rev-parse", "HEAD")
    rid = _row(conn)
    ok, reason, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (False, "held") and LIVE in reason
    assert tracker.merge_req(conn, rid)["state"] == "approved"
    assert tracker.merge_req_held(tracker.merge_req(conn, rid)), "머지 큐 화면이 보류로 읽어야 한다"
    assert [t for t, _m in seen["notes"]] == ["머지 보류"] and seen["repair"] == []
    _untouched(home, head)
    # 같은 사유로 다시 집어도 또 알리지 않는다
    merge_worker.process(rid)
    assert len(seen["notes"]) == 1


def test_branch_editing_once_tracked_record_is_held(conn, repo, seen, monkeypatch, tmp_path):   # noqa: F811
    """추적하던 때의 기록을 고친 옛 브랜치 — modify/delete 충돌로 가기 전에 걸린다."""
    _write(repo, LIVE, "옛 판\n")
    _sh(repo, "add", LIVE); _sh(repo, "commit", "-m", "추적하던 때")
    _sh(repo, "branch", "-f", "feature", "develop")
    _commit_on_feature(repo, LIVE, "브랜치 판\n", tmp_path)
    _sh(repo, "rm", "--cached", LIVE)
    (repo / ".gitignore").write_text("projects/**/*.jsonl\n")
    _sh(repo, "add", ".gitignore"); _sh(repo, "commit", "-m", "추적에서 뺀다")
    (repo / LIVE).write_text("산 기록\n")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "hold_paths", ("projects/**/*.jsonl",))
    head = _sh(repo, "rev-parse", "HEAD")
    _ok, _reason, verdict = merge_worker.process(_row(conn))
    assert verdict == "held" and seen["repair"] == []
    _untouched(repo, head)


@pytest.mark.parametrize("path", ["projects/proj/memory/a.md", "other/live.jsonl"])
def test_branch_outside_held_paths_merges(conn, home, seen, tmp_path, path):     # noqa: F811
    _commit_on_feature(home, path, "x\n", tmp_path)
    ok, reason, _v = merge_worker.process(_row(conn))
    assert ok, reason
    assert (home / LIVE).read_text() == "산 기록\n" and (home / path).exists()


def test_repo_without_the_declaration_is_unchanged(conn, home, seen, monkeypatch, tmp_path):    # noqa: F811
    monkeypatch.delitem(config.MERGE_REPOS["edge"], "hold_paths")
    _commit_on_feature(home, "projects/new/x.jsonl", "x\n", tmp_path)
    ok, reason, _v = merge_worker.process(_row(conn))
    assert ok, reason


def test_commit_arriving_after_precheck_is_held(conn, home, seen, monkeypatch, tmp_path):       # noqa: F811
    """precheck 뒤(게이트가 도는 사이) 기록이 든 커밋이 들어왔다 — 올리기 직전에 걸린다."""
    (home / "c.txt").write_text("base 전진\n")
    _sh(home, "add", "c.txt"); _sh(home, "commit", "-m", "base moves")
    head = _sh(home, "rev-parse", "HEAD")

    def gate(*_a, **_kw):
        _commit_on_feature(home, LIVE, "브랜치 판\n", tmp_path)
        return True, "게이트 초록"
    monkeypatch.setattr(merge_worker, "run_gate", gate)
    rid = _row(conn)
    _ok, reason, verdict = merge_worker.process(rid)
    assert verdict == "held" and LIVE in reason
    assert tracker.merge_req(conn, rid)["state"] == "approved"
    _untouched(home, head)


def test_reverting_the_path_on_the_branch_lets_it_merge(conn, home, seen, tmp_path):            # noqa: F811
    _commit_on_feature(home, LIVE, "브랜치 판\n", tmp_path)
    rid = _row(conn)
    assert merge_worker.process(rid)[2] == "held"
    wt = tmp_path / "fix"
    _sh(home, "worktree", "add", str(wt), "feature")
    _sh(wt, "rm", LIVE); _sh(wt, "commit", "-m", "기록을 걷는다")
    _sh(home, "worktree", "remove", "--force", str(wt))
    ok, reason, _v = merge_worker.process(rid)
    assert ok, reason
    assert (home / LIVE).read_text() == "산 기록\n" and _sh(home, "ls-files", "projects") == ""


def test_unmeasurable_is_held_not_passed(home):
    spec = dict(config.merge_repo("edge"), hold_paths=("projects/**/*.jsonl",))
    assert "못 쟀다" in merge_worker.hold_paths_reason(spec, "develop", "no-such-branch")
