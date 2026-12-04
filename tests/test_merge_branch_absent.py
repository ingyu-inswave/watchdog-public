"""등록 저장소에 없는 브랜치는 등록하지 않는다(이슈 #1709 ①).

claude-home 브랜치가 `edge` 로 먼저 등록되는 일이 6번 반복됐다(큐 37·524·916·1081·1360·1426) — 서버가 브랜치 sha 를
못 찾아도 예측 오류로만 보고 행을 만들어, 오판별이 워커 차례에서야 「브랜치가 없다」로 드러났다. 그물의 축:
① `branch_state` 가 「없다」(rc 1)와 「못 쟀다」(경로 없음·시간 초과·그 밖의 rc)를 가르나 ② 대상 저장소에 없으면
행·로그·알림 없이 400 이고 다른 등록 저장소에 있으면 그 키를 안내하나 ③ 「못 쟀다」는 지금처럼 등록하나.
진짜 임시 git 저장소로 잰다.
"""
import subprocess

import pytest

import config
import merge_predict
import merge_queue
import tracker


def _git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _make_repo(path, branches=()):
    """develop 하나와 `branches` 를 가진 임시 저장소 → 경로 문자열."""
    path.mkdir()
    _git(path, "init", "-q", "-b", "develop")
    _git(path, "config", "user.email", "t@t")
    _git(path, "config", "user.name", "t")
    (path / "f").write_text("base\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-qm", "base")
    for b in branches:
        _git(path, "branch", b)
    return str(path)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def two(tmp_path, monkeypatch):
    """edge 는 `only-edge`·`both`, claude 는 `only-claude`·`both` 를 가진 진짜 저장소로 돌린다."""
    edge = _make_repo(tmp_path / "edge", ["only-edge", "both"])
    claude = _make_repo(tmp_path / "claude", ["only-claude", "both"])
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", edge)
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "develop")
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", claude)
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "base", "develop")
    return edge, claude


def _issue(conn):
    return tracker.create(conn, "이슈", size="M")


def _rows(conn):
    return tracker.merge_reqs(conn)


def _logs(conn, iid):
    return [e["text"] for e in tracker.logs(conn, iid)]


@pytest.fixture
def notes(monkeypatch):
    sent = []
    monkeypatch.setattr(merge_queue.notify, "emit", lambda *a, **kw: sent.append((a, kw)))
    return sent


# ── branch_state: 「없다」와 「못 쟀다」 ───────────────────────────────────

def test_branch_state_tells_absent_from_unknown(two, tmp_path):
    edge, _claude = two
    st, sha = merge_predict.branch_state(edge, "only-edge")
    assert st == "present" and sha == _git(edge, "rev-parse", "only-edge")
    assert merge_predict.branch_state(edge, "only-claude") == ("absent", "")
    assert merge_predict.branch_state(str(tmp_path / "none"), "only-edge") == ("unknown", "")
    assert merge_predict.branch_state("", "only-edge") == ("unknown", "")
    plain = tmp_path / "plain"
    plain.mkdir()
    assert merge_predict.branch_state(str(plain), "x") == ("unknown", ""), "git 저장소가 아닌 폴더(rc 128)는 못 쟀다"
    assert merge_predict.branch_state(edge, "only-edge", budget_s=0) == ("unknown", ""), "시간 초과는 못 쟀다"
    # branch_sha 는 그 위에 다시 섰다 — 기존 호출부 동작(없거나 못 쟀으면 '') 그대로다.
    assert merge_predict.branch_sha(edge, "only-edge") == sha
    assert merge_predict.branch_sha(edge, "only-claude") == ""


def test_branch_state_oserror_is_unknown(two, monkeypatch):
    edge, _claude = two

    def _boom(*a, **kw):
        raise OSError("no git")
    monkeypatch.setattr(merge_predict.subprocess, "run", _boom)
    assert merge_predict.branch_state(edge, "only-edge") == ("unknown", "")


# ── 등록 API ───────────────────────────────────────────────────────────────

def test_absent_here_present_elsewhere_is_refused_with_that_key(conn, two, notes):
    """(a) #1426 재현 — claude 쪽에만 있는 브랜치를 edge 로 등록하면 행 없이 400, `--repo claude` 를 안내한다."""
    iid = _issue(conn)
    code, text = merge_queue.handle_request_api(iid, "only-claude", "초록", repo="edge")
    assert code == 400, text
    assert "only-claude" in text and config.MERGE_REPOS["edge"]["label"] in text
    assert "--repo claude" in text, text
    assert _rows(conn) == [] and _logs(conn, iid) == [] and notes == []


def test_absent_everywhere_is_refused(conn, two, notes):
    """(b) 어느 등록 저장소에도 없으면 400 — 이름·커밋을 확인하라고 한다."""
    iid = _issue(conn)
    code, text = merge_queue.handle_request_api(iid, "nowhere", "초록", repo="edge")
    assert code == 400, text
    assert "nowhere" in text and "--repo" not in text and "커밋" in text, text
    assert _rows(conn) == [] and _logs(conn, iid) == [] and notes == []


def test_check_mode_is_refused_the_same_way(conn, two):
    iid = _issue(conn)
    code, text = merge_queue.handle_request_api(iid, "only-claude", "초록", repo="edge", mode="check")
    assert code == 400 and "--repo claude" in text, text
    assert _rows(conn) == []


def test_present_branch_registers_as_before(conn, two):
    """(c) 있으면 지금처럼 등록 — head_sha 가 그 브랜치 끝이다."""
    edge, _claude = two
    iid = _issue(conn)
    code, text = merge_queue.handle_request_api(iid, "both", "초록", repo="edge")
    assert code == 200, text
    rows = _rows(conn)
    assert len(rows) == 1 and rows[0]["repo"] == "edge" and rows[0]["head_sha"] == _git(edge, "rev-parse", "both")


def test_unmeasurable_repo_registers_as_before(conn, two, monkeypatch, tmp_path):
    """(d) 대상 저장소 경로가 없으면(못 쟀다) 막지 않는다 — 예측과 같은 fail-open."""
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(tmp_path / "gone"))
    iid = _issue(conn)
    code, text = merge_queue.handle_request_api(iid, "only-claude", "초록", repo="edge")
    assert code == 200 and "예측 없이 등록했다" in text, text
    assert len(_rows(conn)) == 1


# ── 이미 들어간 오판별 행(이슈 #1760) ────────────────────────────────────────
# #1709 이전에 잘못된 저장소로 들어간 실패 행(큐 1426·1444)이 재시도로 되살아나 같은 「브랜치가 없다」로 다시 떨어졌다.

def _failed(conn, iid, branch, repo, detail):
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo=repo)
    tracker.merge_req_mark(conn, rid, "failed", detail)
    return rid


def _absent_detail(branch):
    import merge_worker
    return f"{merge_worker.BRANCH_ABSENT_HEAD}{branch} — 이미 삭제됐는지 확인해라"


def test_absent_failure_merged_in_other_repo_is_superseded(conn):
    """(e) 큐 1444→1446 재현 — edge 의 「브랜치가 없다」 실패 뒤 같은 브랜치가 claude 에서 머지되면 해소다."""
    iid = _issue(conn)
    bad = _failed(conn, iid, "i1712-x", "edge", _absent_detail("i1712-x"))
    good = tracker.merge_req_create(conn, iid, "i1712-x", "초록", repo="claude")
    tracker.merge_req_mark(conn, good, "merged", "abc")
    sup = merge_queue.superseded_fn(_rows(conn))
    assert sup(tracker.merge_req(conn, bad)) is True


def test_other_failure_is_not_superseded_by_other_repo_merge(conn):
    """(f) 같은 이름 브랜치가 두 저장소에 사는 일이 있다(큐 729) — 브랜치가 있었는데 다른 이유로 실패한 행은 남의 머지로
    지우지 않는다."""
    iid = _issue(conn)
    bad = _failed(conn, iid, "same-name", "edge", "게이트 종료코드 1")
    good = tracker.merge_req_create(conn, iid, "same-name", "초록", repo="claude")
    tracker.merge_req_mark(conn, good, "merged", "abc")
    assert merge_queue.superseded_fn(_rows(conn))(tracker.merge_req(conn, bad)) is False


def test_absent_failure_after_other_repo_merge_is_not_superseded(conn):
    """(g) 선후는 id 로 가른다 — 다른 저장소 머지가 **앞**이면 이 실패를 끝낸 머지가 아니다."""
    iid = _issue(conn)
    good = tracker.merge_req_create(conn, iid, "late", "초록", repo="claude")
    tracker.merge_req_mark(conn, good, "merged", "abc")
    bad = _failed(conn, iid, "late", "edge", _absent_detail("late"))
    assert merge_queue.superseded_fn(_rows(conn))(tracker.merge_req(conn, bad)) is False


def test_retry_refuses_branch_absent_here_and_names_other_repo(conn, two):
    """(h) 큐 1426 재현 — edge 에 없고 claude 에 있는 브랜치의 실패는 재시도하지 않고 claude 를 안내한다."""
    iid = _issue(conn)
    rid = _failed(conn, iid, "only-claude", "edge", _absent_detail("only-claude"))
    code, body, loc = merge_queue.handle_retry(rid, {})
    assert code == 200 and loc == "", "거절은 화면으로 사유를 말한다"
    assert "재시도하지 않았다" in body and "--repo claude" in body, body
    assert tracker.merge_req(conn, rid)["state"] == "failed"


def test_retry_proceeds_when_branch_present(conn, two):
    iid = _issue(conn)
    rid = _failed(conn, iid, "both", "edge", "게이트 종료코드 1")
    code, _body, loc = merge_queue.handle_retry(rid, {})
    assert code == 200 and loc == "/merge"
    assert tracker.merge_req(conn, rid)["state"] == "approved"


def test_retry_proceeds_when_unmeasurable(conn, two, monkeypatch, tmp_path):
    """(i) 그 저장소를 못 재면 지금처럼 재시도한다 — 측정기 고장이 재시도를 막지 않는다."""
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(tmp_path / "gone"))
    iid = _issue(conn)
    rid = _failed(conn, iid, "only-claude", "edge", _absent_detail("only-claude"))
    code, _body, loc = merge_queue.handle_retry(rid, {})
    assert code == 200 and loc == "/merge"
    assert tracker.merge_req(conn, rid)["state"] == "approved"
