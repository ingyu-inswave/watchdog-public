"""이슈 #944 — `wait:push` 재개는 그 이슈의 머지 커밋이 든 push 에만 깨운다.

origin/develop 은 팀 공용이라 배치 push 사이에 남의 push 가 낀다. 머지 기록이
있는 대기 이슈를 tip 변화만 보고 깨우면 확인할 게 없는 빈 회차가 뜬다(#500
2회차 실측). 세 갈래를 잰다: 조상 아님 → 안 깨움·태그 유지 / 조상 → 깨움 /
머지 기록 없음 → 종전대로 깨움. 조상 판정은 진짜 git 저장소로 한다 — 가짜로
대신하면 `merge-base --is-ancestor` 의 종료코드 갈래를 못 잰다.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import config
import issues
from helpers import capture_notes
import tracker


def _git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args],
                       capture_output=True, text=True, check=True)
    return p.stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """main 선 c1←c2(=새 tip) 와, c1 에서 갈라진 곁가지 c3(아직 안 push 된 머지
    커밋 역할). edge 저장소 경로를 이 저장소로 돌린다."""
    r = tmp_path / "edge"
    r.mkdir()
    _git(r, "init", "-q", "-b", "develop")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    shas = {}
    for name in ("c1", "c2"):
        (r / name).write_text(name)
        _git(r, "add", name)
        _git(r, "commit", "-q", "-m", name)
        shas[name] = _git(r, "rev-parse", "HEAD")
    _git(r, "checkout", "-q", "-b", "side", shas["c1"])
    (r / "c3").write_text("c3")
    _git(r, "add", "c3")
    _git(r, "commit", "-q", "-m", "c3")
    shas["c3"] = _git(r, "rev-parse", "HEAD")
    edge = dict(config.MERGE_REPOS["edge"], path=str(r))
    monkeypatch.setitem(config.MERGE_REPOS, "edge", edge)
    return shas


@pytest.fixture
def launched(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "PUSH_STATE_PATH",
                        str(tmp_path / "push-state.json"))
    out = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: out.append(iid)
                        or "launched · ab12cd34 (push 재개)")
    capture_notes(monkeypatch)
    return out


def _merged(conn, iid, sha):
    rid = tracker.merge_req_create(conn, iid, f"i{iid}-x", "초록")
    tracker.merge_req_mark(conn, rid, "merged", sha[:10])


def test_merge_not_in_tip_keeps_waiting(conn, repo, launched):
    iid = tracker.create(conn, "대기", tags="ci,wait:push", size="M")
    _merged(conn, iid, repo["c3"])
    batch.resume_on_push(tip=repo["c1"])                    # 기준선
    n, _ = batch.resume_on_push(tip=repo["c2"])             # 남의 push
    assert n == 0 and launched == []
    assert tracker.get(conn, iid)["tags"] == "ci,wait:push"
    waits = [e["text"] for e in tracker.logs(conn, iid)
             if e["text"].startswith("[push 재개 대기]")]
    assert len(waits) == 1 and repo["c3"][:10] in waits[0]
    # 다음 남의 push — 로그는 쌓이지 않는다(한 번만)
    _git(config.MERGE_REPOS["edge"]["path"], "checkout", "-q", "develop")
    tip3 = _commit(config.MERGE_REPOS["edge"]["path"], "c4")
    batch.resume_on_push(tip=tip3)
    assert launched == []
    assert sum(e["text"].startswith("[push 재개 대기]")
               for e in tracker.logs(conn, iid)) == 1


def _commit(r, name):
    with open(os.path.join(r, name), "w") as f:
        f.write(name)
    _git(r, "add", name)
    _git(r, "commit", "-q", "-m", name)
    return _git(r, "rev-parse", "HEAD")


def test_merge_in_tip_wakes(conn, repo, launched):
    iid = tracker.create(conn, "대기", tags="ci,wait:push", size="M")
    _merged(conn, iid, repo["c2"])
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [iid]
    assert tracker.get(conn, iid)["tags"] == "ci"


def test_latest_merge_decides(conn, repo, launched):
    """옛 회차 머지(c1, 이미 push 됨)가 아니라 가장 최근 머지(c3)로 판정한다."""
    iid = tracker.create(conn, "대기", tags="wait:push", size="M")
    _merged(conn, iid, repo["c1"])
    _merged(conn, iid, repo["c3"])
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 0 and tracker.get(conn, iid)["tags"] == "wait:push"


def test_no_merge_record_wakes_as_before(conn, repo, launched):
    iid = tracker.create(conn, "CI 만 본다", tags="wait:push", size="M")
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [iid]


def test_waiting_issue_does_not_eat_cap(conn, repo, launched):
    """안 깨우는 이슈가 발사 상한 자리를 차지하면 깨워야 할 이슈가 밀린다."""
    held = [tracker.create(conn, f"대기{i}", tags="wait:push", size="M")
            for i in range(batch.PUSH_RESUME_MAX)]
    for iid in held:
        _merged(conn, iid, repo["c3"])
    free = tracker.create(conn, "CI 만", tags="wait:push", size="M")
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [free]


def test_unknown_sha_fails_open(conn, repo, launched):
    """저장소에 없는 sha(이력 재작성 등)는 판정 불가 — 영영 잠들지 않게 종전대로 깨운다."""
    iid = tracker.create(conn, "대기", tags="wait:push", size="M")
    _merged(conn, iid, "deadbeef00")
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [iid]


def test_other_repo_judged_against_its_origin_base(conn, repo, tmp_path,
                                                   monkeypatch, launched):
    """claude-home 같은 다른 저장소의 머지는 그 저장소의 origin/<base> 로 잰다 —
    EdgeSquare tip 은 그 저장소에 없는 객체다."""
    r = tmp_path / "home"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    pushed = _commit(str(r), "h1")
    _git(r, "update-ref", "refs/remotes/origin/main", pushed)
    unpushed = _commit(str(r), "h2")
    spec = dict(config.MERGE_REPOS["claude"], path=str(r))
    monkeypatch.setitem(config.MERGE_REPOS, "claude", spec)
    a = tracker.create(conn, "푸시됨", tags="wait:push", size="M")
    b = tracker.create(conn, "안 푸시됨", tags="wait:push", size="M")
    for iid, sha in ((a, pushed), (b, unpushed)):
        rid = tracker.merge_req_create(conn, iid, f"i{iid}", "초록",
                                       repo="claude")
        tracker.merge_req_mark(conn, rid, "merged", sha[:9])
    batch.resume_on_push(tip=repo["c1"])
    batch.resume_on_push(tip=repo["c2"])
    assert launched == [a]
    assert tracker.get(conn, b)["tags"] == "wait:push"
