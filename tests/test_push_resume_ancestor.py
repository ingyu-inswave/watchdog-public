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
    iid = tracker.create(conn, "대기", tags="ci,wait:push,repo:edge", size="M")
    _merged(conn, iid, repo["c3"])
    batch.resume_on_push(tip=repo["c1"])                    # 기준선
    n, _ = batch.resume_on_push(tip=repo["c2"])             # 남의 push
    assert n == 0 and launched == []
    assert tracker.get(conn, iid)["tags"] == "ci,wait:push,repo:edge"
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
    iid = tracker.create(conn, "대기", tags="ci,wait:push,repo:edge", size="M")
    _merged(conn, iid, repo["c2"])
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [iid]
    assert tracker.get(conn, iid)["tags"] == "ci,repo:edge"


def test_latest_merge_decides(conn, repo, launched):
    """옛 회차 머지(c1, 이미 push 됨)가 아니라 가장 최근 머지(c3)로 판정한다."""
    iid = tracker.create(conn, "대기", tags="wait:push,repo:edge", size="M")
    _merged(conn, iid, repo["c1"])
    _merged(conn, iid, repo["c3"])
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 0 and tracker.get(conn, iid)["tags"] == "wait:push,repo:edge"


def test_no_merge_record_wakes_as_before(conn, repo, launched):
    iid = tracker.create(conn, "CI 만 본다", tags="wait:push,repo:edge", size="M")
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [iid]


def test_waiting_issue_does_not_eat_cap(conn, repo, launched):
    """안 깨우는 이슈가 발사 상한 자리를 차지하면 깨워야 할 이슈가 밀린다."""
    held = [tracker.create(conn, f"대기{i}", tags="wait:push,repo:edge", size="M")
            for i in range(batch.PUSH_RESUME_MAX)]
    for iid in held:
        _merged(conn, iid, repo["c3"])
    free = tracker.create(conn, "CI 만", tags="wait:push,repo:edge", size="M")
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [free]


def test_unknown_sha_fails_open(conn, repo, launched):
    """저장소에 없는 sha(이력 재작성 등)는 판정 불가 — 영영 잠들지 않게 종전대로 깨운다."""
    iid = tracker.create(conn, "대기", tags="wait:push,repo:edge", size="M")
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
    a = tracker.create(conn, "푸시됨", tags="wait:push,repo:edge", size="M")
    b = tracker.create(conn, "안 푸시됨", tags="wait:push,repo:edge", size="M")
    for iid, sha in ((a, pushed), (b, unpushed)):
        rid = tracker.merge_req_create(conn, iid, f"i{iid}", "초록",
                                       repo="claude")
        tracker.merge_req_mark(conn, rid, "merged", sha[:9])
    batch.resume_on_push(tip=repo["c1"])
    batch.resume_on_push(tip=repo["c2"])
    assert launched == [a]
    assert tracker.get(conn, b)["tags"] == "wait:push,repo:edge"


# ── 이슈 #2248 — 자기 머지 기록이 없으면 확인 대상(선행·조상)의 머지로 판정한다 ──
# #2246 은 #2244 의 후속(parent_id)으로 `wait:push` 에 걸렸는데 머지는 #2244 이름으로 올라가, 자기 기록만 보던
# 판정이 「기록 없음 → 깨운다」로 흘러 #2244 머지가 없는 push 두 번(배치·팀원)에 빈 회차가 떴다.

def test_child_waits_for_parent_merge(conn, repo, launched):
    parent = tracker.create(conn, "머지한 판", size="M")
    _merged(conn, parent, repo["c3"])
    child = tracker.create(conn, "라이브 확인", tags="wait:push,repo:edge", size="M",
                           parent_id=parent)
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])             # 부모 머지 없는 push
    assert n == 0 and launched == []
    assert tracker.get(conn, child)["tags"] == "wait:push,repo:edge"
    waits = [e["text"] for e in tracker.logs(conn, child)
             if e["text"].startswith("[push 재개 대기]")]
    assert len(waits) == 1
    assert repo["c3"][:10] in waits[0] and f"#{parent}" in waits[0]


def test_child_wakes_when_parent_merge_pushed(conn, repo, launched):
    parent = tracker.create(conn, "머지한 판", size="M")
    _merged(conn, parent, repo["c2"])
    child = tracker.create(conn, "라이브 확인", tags="wait:push,repo:edge", size="M",
                           parent_id=parent)
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [child]


def test_nearest_merged_ancestor_decides(conn, repo, launched):
    """머지 없는 중간 후속을 건너 가장 가까운 「머지한 조상」을 본다 — 더 먼 조상의 옛 머지(c1, 이미 push)가 아니다."""
    root = tracker.create(conn, "옛 판", size="M")
    _merged(conn, root, repo["c1"])
    mid = tracker.create(conn, "머지한 판", size="M", parent_id=root)
    _merged(conn, mid, repo["c3"])
    hop = tracker.create(conn, "머지 없는 후속", size="M", parent_id=mid)
    leaf = tracker.create(conn, "라이브 확인", tags="wait:push,repo:edge", size="M",
                          parent_id=hop)
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 0 and tracker.get(conn, leaf)["tags"] == "wait:push,repo:edge"


def test_own_merge_beats_parent(conn, repo, launched):
    """자기 머지가 있으면 그것이 확인 대상이다 — 부모의 안 실린 머지로 막지 않는다."""
    parent = tracker.create(conn, "부모", size="M")
    _merged(conn, parent, repo["c3"])
    child = tracker.create(conn, "자기 판", tags="wait:push,repo:edge", size="M",
                           parent_id=parent)
    _merged(conn, child, repo["c2"])
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [child]


def test_dep_merge_decides(conn, repo, launched):
    """부모 없이 확정 선행으로 건 확인 이슈 — 선행의 머지가 실린 push 에만 깬다."""
    target = tracker.create(conn, "머지할 판", size="M")
    _merged(conn, target, repo["c3"])
    iid = tracker.create(conn, "라이브 확인", tags="wait:push,repo:edge", size="M")
    assert tracker.add_dep(conn, iid, target) is None
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 0 and tracker.get(conn, iid)["tags"] == "wait:push,repo:edge"
    assert any(f"#{target}" in e["text"] for e in tracker.logs(conn, iid)
               if e["text"].startswith("[push 재개 대기]"))


def test_proposed_dep_is_not_a_target(conn, repo, launched):
    """제안 선행(proposed=1)은 아직 사람이 확정하지 않은 줄이라 확인 대상이 아니다 — 머지 재개와 같은 선."""
    target = tracker.create(conn, "제안만 된 선행", size="M")
    _merged(conn, target, repo["c3"])
    iid = tracker.create(conn, "CI 만 본다", tags="wait:push,repo:edge", size="M")
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, created, proposed) "
                 "VALUES (?,?,?,1)", (iid, target, tracker._now()))
    conn.commit()
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [iid]


def test_parent_without_merge_wakes_as_before(conn, repo, launched):
    parent = tracker.create(conn, "머지 없는 부모", size="M")
    child = tracker.create(conn, "CI 만 본다", tags="wait:push,repo:edge", size="M",
                           parent_id=parent)
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [child]


# ── 이슈 #2398 — 남의 PC 에서 머지된 이슈는 받기로 들어온 머지 완료 줄의 sha 로 판정한다 ──
# 팀 이슈가 남의 PC 에서 머지되면 내 콘솔에는 그 이슈의 머지 큐 행이 없다. 행만 보던 판정은 확인 대상을 못 찾아
# 「대상 없음 → 깨운다」로 흘러, 그 머지 커밋이 안 실린 남의 push 에도 대기자를 깨웠다.

def _merged_elsewhere(conn, iid, sha, *, src_kind="batch", head="[머지 완료]", base="develop", lid=None):
    """남의 PC 의 머지 워커가 낸 머지 완료 줄이 받기(`teamapply.apply_log_row`)로 들어온 모양 — 머지 큐 행은 없다."""
    import teamapply
    lid = lid or 90000 + iid * 10 + len(tracker.logs(conn, iid))
    assert teamapply.apply_log_row(conn, {
        "id": lid, "issue_id": iid, "at": tracker._now(), "src_kind": src_kind, "src_detail": "merge-worker",
        "text": f"{head} i{iid}-x → {base} --no-ff ({sha}) — push 는 배치 규칙대로"})
    conn.commit()


def test_remote_merged_parent_not_in_tip_keeps_waiting(conn, repo, launched):
    """재현 — 머지 큐 행 없는 팀 이슈 X(남의 PC 머지), 대기자 Y, X 머지 커밋이 없는 push → Y 안 깸."""
    x = tracker.create(conn, "남의 PC 에서 머지한 판", size="M")
    _merged_elsewhere(conn, x, repo["c3"][:7])
    y = tracker.create(conn, "라이브 확인", tags="wait:push,repo:edge", size="M", parent_id=x)
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 0 and launched == []
    assert tracker.get(conn, y)["tags"] == "wait:push,repo:edge"
    waits = [e["text"] for e in tracker.logs(conn, y) if e["text"].startswith("[push 재개 대기]")]
    assert len(waits) == 1 and repo["c3"][:7] in waits[0] and f"#{x}" in waits[0]


def test_remote_merged_parent_in_tip_wakes(conn, repo, launched):
    x = tracker.create(conn, "남의 PC 에서 머지한 판", size="M")
    _merged_elsewhere(conn, x, repo["c2"][:7], head="[머지 완료(늦은 확인)]")
    y = tracker.create(conn, "라이브 확인", tags="wait:push,repo:edge", size="M", parent_id=x)
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [y]


def test_remote_merged_dep_and_own_decide(conn, repo, launched):
    """확정 선행이 남의 PC 에서 머지됐을 때, 대기자 자신이 남의 PC(같은 로그인의 다른 PC)에서 머지됐을 때도 같다."""
    x = tracker.create(conn, "선행", size="M")
    _merged_elsewhere(conn, x, repo["c3"][:7])
    by_dep = tracker.create(conn, "선행 확인", tags="wait:push,repo:edge", size="M")
    assert tracker.add_dep(conn, by_dep, x) is None
    own = tracker.create(conn, "자기 판", tags="wait:push,repo:edge", size="M")
    _merged_elsewhere(conn, own, repo["c3"][:7])
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 0 and launched == []


def test_latest_remote_merge_line_decides(conn, repo, launched):
    """옛 회차 머지 줄(c1, 이미 push)이 아니라 가장 최근 줄(c3)로 판정한다."""
    x = tracker.create(conn, "남의 PC 판", size="M")
    _merged_elsewhere(conn, x, repo["c1"][:7])
    _merged_elsewhere(conn, x, repo["c3"][:7])
    y = tracker.create(conn, "라이브 확인", tags="wait:push,repo:edge", size="M", parent_id=x)
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 0 and tracker.get(conn, y)["tags"] == "wait:push,repo:edge"


@pytest.mark.parametrize("src_kind, sha", [("web", "c3"), ("batch", "?")], ids=["hand-typed", "no-sha"])
def test_unusable_merge_line_is_not_a_target(conn, repo, launched, src_kind, sha):
    """사람이 손으로 친 같은 꼴의 줄(출처가 머지 워커가 아니다)과 sha 를 못 읽은 줄은 확인 대상이 아니다 — 종전대로 깬다."""
    x = tracker.create(conn, "판", size="M")
    _merged_elsewhere(conn, x, repo[sha][:7] if sha in repo else sha, src_kind=src_kind)
    y = tracker.create(conn, "CI 만 본다", tags="wait:push,repo:edge", size="M", parent_id=x)
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [y]


def test_merge_row_beats_remote_line(conn, repo, launched):
    """내 머지 큐 행이 있으면 그것이 정본이다 — 같은 이슈의 받은 줄로 덮지 않는다."""
    x = tracker.create(conn, "판", size="M")
    _merged_elsewhere(conn, x, repo["c3"][:7])
    _merged(conn, x, repo["c2"])
    y = tracker.create(conn, "라이브 확인", tags="wait:push,repo:edge", size="M", parent_id=x)
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [y]


def test_remote_merge_judged_in_merged_issue_repo(conn, repo, tmp_path, monkeypatch, launched):
    """머지 줄에는 저장소가 없다 — 머지된 이슈의 저장소(`repo:` 태그)의 origin/<base> 로 잰다."""
    r = tmp_path / "home"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    pushed = _commit(str(r), "h1")
    _git(r, "update-ref", "refs/remotes/origin/main", pushed)
    unpushed = _commit(str(r), "h2")
    monkeypatch.setitem(config.MERGE_REPOS, "claude", dict(config.MERGE_REPOS["claude"], path=str(r)))
    xa = tracker.create(conn, "푸시된 판", tags="repo:claude", size="M")
    xb = tracker.create(conn, "안 푸시된 판", tags="repo:claude", size="M")
    _merged_elsewhere(conn, xa, pushed[:7], base="main")
    _merged_elsewhere(conn, xb, unpushed[:7], base="main")
    a = tracker.create(conn, "확인 a", tags="wait:push,repo:edge", size="M", parent_id=xa)
    b = tracker.create(conn, "확인 b", tags="wait:push,repo:edge", size="M", parent_id=xb)
    batch.resume_on_push(tip=repo["c1"])
    batch.resume_on_push(tip=repo["c2"])
    assert launched == [a]
    assert tracker.get(conn, b)["tags"] == "wait:push,repo:edge"


def test_remote_merge_not_yet_fetched_keeps_waiting(conn, repo, launched):
    """실제 모양 — 남의 PC 의 머지 커밋은 push 돼 받기 전까지 이 체크아웃에 객체가 없다. 판정 불가로 깨우지 않는다."""
    x = tracker.create(conn, "남의 PC 에서 머지한 판", size="M")
    _merged_elsewhere(conn, x, "0123abc")
    y = tracker.create(conn, "라이브 확인", tags="wait:push,repo:edge", size="M", parent_id=x)
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 0 and tracker.get(conn, y)["tags"] == "wait:push,repo:edge"
    assert any("0123abc" in e["text"] for e in tracker.logs(conn, y) if e["text"].startswith("[push 재개 대기]"))


def test_remote_merge_unreadable_checkout_wakes_as_before(conn, repo, tmp_path, monkeypatch, launched):
    """체크아웃 자체를 못 열면 「없는 커밋」이 아니라 모름이다 — 종전대로 깨운다."""
    monkeypatch.setitem(config.MERGE_REPOS, "edge", dict(config.MERGE_REPOS["edge"], path=str(tmp_path / "gone")))
    x = tracker.create(conn, "판", size="M")
    _merged_elsewhere(conn, x, "0123abc")
    y = tracker.create(conn, "라이브 확인", tags="wait:push,repo:edge", size="M", parent_id=x)
    batch.resume_on_push(tip=repo["c1"])
    n, _ = batch.resume_on_push(tip=repo["c2"])
    assert n == 1 and launched == [y]
