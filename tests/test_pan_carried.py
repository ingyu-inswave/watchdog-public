"""설계 판의 끝남 — 다음 판 머지에 실려 처음 들어간 그 판의 커밋 sha 를 받는다(이슈 #1846, 결정 1520.10).

판 규칙이 설계서·계획서 머지에 `--pan` 을 달지 않게 해서 설계 판의 커밋은 다음 판 머지에 실려 처음 착지한다.
`check_done` 은 착지 머지 sha 와 더불어, 그 머지의 조상이면서 머지 첫 부모의 조상이 아닌 커밋을 받는다.
「머지 하나가 두 판을 끝내지 않는다」는 그대로다 — 착지 머지 sha 를 두 판에 쓰는 길은 여전히 막힌다."""
import subprocess

import pytest

import config
import issues
import pan_ledger as pl
import tracker
from test_issue1609 import _report

LEDGER = """머리 글
<!-- 이정표:시작 -->
## 판 장부
크기: L
판수: 2

### 판 1/2 — 설계서 승인
크기: S

### 판 2/2 — 구현
크기: M
<!-- 이정표:끝 -->
"""


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _commit(repo, name):
    (repo / name).write_text(name)
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", name)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """develop 에 옛 커밋 old, 판 브랜치에 설계 커밋 design·구현 커밋 code, `--no-ff` 머지 M, 무관한 곁가지 stray."""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "develop")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    shas = {"old": _commit(r, "old")}
    _git(r, "checkout", "-q", "-b", "i1-pan")
    shas["design"] = _commit(r, "design.md")
    shas["code"] = _commit(r, "code.py")
    _git(r, "checkout", "-q", "develop")
    shas["base_after"] = _commit(r, "other")            # 그새 develop 이 앞으로 갔다
    _git(r, "merge", "-q", "--no-ff", "-m", "merge", "i1-pan")
    shas["merge"] = _git(r, "rev-parse", "HEAD")
    _git(r, "checkout", "-q", "-b", "stray", shas["old"])
    shas["stray"] = _commit(r, "stray")
    _git(r, "checkout", "-q", "develop")
    monkeypatch.setitem(config.MERGE_REPOS[config.MERGE_REPO_DEFAULT], "path", str(r))
    return shas


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _issue(conn, merge_sha):
    iid = tracker.create(conn, "트랙", size="L", body=LEDGER)
    _report(conn, iid)
    rid = tracker.merge_req_create(conn, iid, "i1-pan", "green", pan=2)
    tracker.merge_req_mark(conn, rid, "merged", merge_sha[:10])
    code, text = pl.apply(conn, iid, 2, f"끝남 {merge_sha[:10]}")
    assert code == 200, text
    return iid


def test_design_commit_carried_by_landed_merge_is_accepted(conn, repo):
    iid = _issue(conn, repo["merge"])
    code, text = pl.apply(conn, iid, 1, f"끝남 {repo['design'][:10]}")
    assert code == 200, text
    assert f"판 1/2 「설계서 승인」 — 끝남 {repo['design'][:10]}" in text
    assert pl.carried_by(conn, iid, repo["design"][:10]) == repo["merge"][:10]
    assert pl.close_gate(conn, iid, "/opt/wd/bin") == ""
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 200


def test_commit_already_on_base_is_refused(conn, repo):
    """머지의 조상이어도 머지 전 develop 에 이미 있던 커밋은 그 머지에 실려 들어간 것이 아니다."""
    iid = _issue(conn, repo["merge"])
    for name in ("old", "base_after"):
        code, text = pl.apply(conn, iid, 1, f"끝남 {repo[name][:10]}")
        assert code == 409, (name, text)
        assert "그 머지에 실려 들어간 커밋도 아니다" in text


def test_commit_outside_landed_merge_is_refused(conn, repo):
    iid = _issue(conn, repo["merge"])
    code, text = pl.apply(conn, iid, 1, f"끝남 {repo['stray'][:10]}")
    assert code == 409 and "착지한 머지 가운데" in text, text
    code, text = pl.apply(conn, iid, 1, "끝남 0123456789")         # 저장소에 없는 sha
    assert code == 409, text


def test_landed_merge_sha_still_cannot_end_two_pans(conn, repo):
    iid = _issue(conn, repo["merge"])
    code, text = pl.apply(conn, iid, 1, f"끝남 {repo['merge'][:10]}")
    assert code == 409 and "머지 하나가 두 판을 끝내지 않는다" in text, text


def test_one_carried_commit_cannot_end_two_pans(conn, repo):
    """실린 커밋도 판마다 다른 sha 다 — 판 1 의 끝남을 판 2 에 또 적으면 거절."""
    iid = tracker.create(conn, "트랙", size="L", body=LEDGER)
    rid = tracker.merge_req_create(conn, iid, "i1-pan", "green")
    tracker.merge_req_mark(conn, rid, "merged", repo["merge"][:10])
    assert pl.apply(conn, iid, 1, f"끝남 {repo['design'][:10]}")[0] == 200
    code, text = pl.apply(conn, iid, 2, f"끝남 {repo['design']}")
    assert code == 409 and "판 1 의 끝남에 이미 있다" in text, text


def test_other_issue_merge_does_not_carry(conn, repo):
    """실린 커밋은 이 이슈의 착지 머지만 본다 — 남의 이슈 머지에 실린 커밋은 받지 않는다."""
    other = _issue(conn, repo["merge"])
    assert other
    iid = tracker.create(conn, "딴 트랙", size="L", body=LEDGER)
    code, text = pl.apply(conn, iid, 1, f"끝남 {repo['design'][:10]}")
    assert code == 409, text


def test_unreachable_repo_is_closed_side(conn, repo, monkeypatch):
    """저장소 자리를 못 열면 실린 커밋 길은 닫힌다 — 착지 머지 sha 길만 남는다."""
    iid = _issue(conn, repo["merge"])
    monkeypatch.setitem(config.MERGE_REPOS[config.MERGE_REPO_DEFAULT], "path", "/nonexistent/x")
    assert pl.carried_by(conn, iid, repo["design"][:10]) == ""
    assert pl.apply(conn, iid, 1, f"끝남 {repo['design'][:10]}")[0] == 409


def test_close_gate_names_carried_commit_path(conn):
    iid = tracker.create(conn, "트랙", size="L", body=LEDGER)
    text = pl.close_gate(conn, iid, "/opt/wd/bin")
    assert "설계서·계획서 판은 다음 판 머지에 실려 들어간 그 판의 커밋 sha 도 받는다(같은 명령)." in text
    assert f"/opt/wd/bin/issue-pan {iid} <판> 끝남 <sha>" in text


def test_grammar_names_carried_commit():
    assert "끝남 <sha>" in pl.GRAMMAR and "실려 처음 들어간 설계서·계획서 판의 커밋 sha" in pl.GRAMMAR
