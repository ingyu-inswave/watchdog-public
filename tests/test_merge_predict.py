"""머지 등록 전 대기열 충돌 예측(이슈 #1539) — `merge_predict` 와 등록 API 의 네 갈래.

2026-11-06 큐 1272·1275·1280 이 `customizing.html` 하나로 세 번 졌다 — 각 브랜치는 base 와는 깨끗했고, 앞에 선
요청이 착지한 뒤에야 충돌했다. 그물의 축: ① 쌓기가 그 모양(base 와 깨끗·base+앞선 요청 위에서 충돌)을 예측하나
② 앞선 요청 중 스스로 질 것은 빼고, 상대는 그 파일을 건드린 요청이고, 기다릴 것은 마지막 상대인가 ③ 예측이
실패하면 막지 않나 ④ 등록 API 가 기본·check·anyway·wait 에서 행·로그·선행·태그를 맞게 남기나.
진짜 임시 git 저장소로 잰다 — merge-tree 출력 형식이 이 판의 전제라 가짜로 덮으면 아무것도 안 잰다.
"""
import json
import subprocess

import pytest

import batch
import config
import merge_predict
import merge_queue
import merge_worker
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


LINES = [f"l{i}" for i in range(1, 11)]


class Repo:
    """develop 하나에서 갈라지는 브랜치를 짓는 임시 저장소 — 파일 `f`(10줄)·`g`."""

    def __init__(self, path):
        self.path = path
        path.mkdir()
        _git(path, "init", "-q", "-b", "develop")
        _git(path, "config", "user.email", "t@t")
        _git(path, "config", "user.name", "t")
        self._write({"f": LINES, "g": ["g1"]})
        _git(path, "add", ".")
        _git(path, "commit", "-qm", "base")

    def _write(self, files):
        for name, lines in files.items():
            (self.path / name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def branch(self, name, edits, start="develop"):
        """`start` 에서 `name` 을 갈라 `edits`({파일: {줄번호: 새 글}})를 커밋한다 → sha. develop 체크아웃으로 돌아온다."""
        _git(self.path, "checkout", "-q", "-B", name, start)
        for fname, changes in edits.items():
            p = self.path / fname
            cur = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
            for no, text in changes.items():
                while len(cur) < no:
                    cur.append("")
                cur[no - 1] = text
            p.write_text("\n".join(cur) + "\n", encoding="utf-8")
        _git(self.path, "add", ".")
        _git(self.path, "commit", "-qm", name)
        sha = _git(self.path, "rev-parse", "HEAD")
        _git(self.path, "checkout", "-q", "develop")
        return sha

    def advance_base(self, edits):
        """develop 자체를 한 커밋 민다."""
        sha = self.branch("_tmp", edits)
        _git(self.path, "merge", "-q", "--ff-only", "_tmp")
        _git(self.path, "branch", "-q", "-D", "_tmp")
        return sha


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "repo")


def _item(rid, issue, branch, sha):
    return {"rid": rid, "issue_id": issue, "branch": branch, "sha": sha}


def _predict(repo, ahead, mine, **kw):
    return merge_predict.predict(str(repo.path), "refs/heads/develop", ahead, mine, **kw)


# ── 쌓기 예측 ──────────────────────────────────────────────────────────────

def test_clean_stack(repo):
    a = repo.branch("a", {"f": {1: "A1"}})
    mine = repo.branch("mine", {"g": {1: "M"}})
    res = _predict(repo, [_item(1, 10, "a", a)], mine)
    assert res["status"] == "clean" and res["files"] == [] and res["stacked"] == 1
    assert res["rivals"] == [] and res["skipped"] == []


def test_conflict_appears_only_on_top_of_the_queue(repo):
    """큐 1275 의 모양 — 내 브랜치는 base 와 깨끗하고, 앞선 요청을 쌓은 위에서야 충돌한다."""
    a = repo.branch("a", {"f": {3: "A3"}})
    b = repo.branch("b", {"g": {1: "B"}})
    mine = repo.branch("mine", {"f": {3: "M3"}})
    assert _predict(repo, [], mine)["status"] == "clean", "base 하고만 대면 깨끗해야 이 그물이 뜻이 있다"
    res = _predict(repo, [_item(1, 10, "a", a), _item(2, 11, "b", b)], mine)
    assert res["status"] == "queue_conflict"
    assert res["files"] == ["f"]
    assert [(r["rid"], r["issue_id"], r["files"]) for r in res["rivals"]] == [(1, 10, ["f"])], \
        "g 만 건드린 b 는 상대가 아니다"
    assert res["stacked"] == 2


def test_base_conflict_when_no_queued_item_touches_the_file(repo):
    mine = repo.branch("mine", {"f": {3: "M3"}})
    repo.advance_base({"f": {3: "D3"}})
    other = repo.branch("other", {"g": {1: "O"}})
    res = _predict(repo, [_item(1, 10, "other", other)], mine)
    assert res["status"] == "base_conflict" and res["files"] == ["f"] and res["rivals"] == []


def test_queued_item_that_conflicts_with_the_stack_is_skipped(repo):
    """앞선 b 는 a 가 착지한 뒤 제 차례에 질 것이라 쌓지 않는다 — 넣으면 뒤 예측이 안 들어올 변경 위에 선다."""
    a = repo.branch("a", {"f": {3: "A3"}})
    b = repo.branch("b", {"f": {3: "B3"}})
    mine = repo.branch("mine", {"f": {3: "B3"}, "g": {1: "M"}})
    res = _predict(repo, [_item(1, 10, "a", a), _item(2, 11, "b", b)], mine)
    assert [(s["rid"], s["why"]) for s in res["skipped"]] == [(2, "앞선 쌓기와 충돌")]
    assert res["stacked"] == 1
    # 내 브랜치는 b 와 같은 줄을 썼다 — 쌓인 a 와 충돌하고, 상대는 쌓인 a 뿐이다(빠진 b 는 상대가 아니다)
    assert res["status"] == "queue_conflict" and [r["rid"] for r in res["rivals"]] == [1]


def test_every_touching_item_is_a_rival_and_wait_takes_the_last_other_issue(repo):
    a = repo.branch("a", {"f": {3: "A3"}})
    b = repo.branch("b", {"f": {9: "B9"}})
    mine = repo.branch("mine", {"f": {3: "M3"}})
    res = _predict(repo, [_item(1, 10, "a", a), _item(2, 11, "b", b)], mine)
    assert [r["rid"] for r in res["rivals"]] == [1, 2]
    assert merge_predict.wait_target(res, 99)["rid"] == 2, "기다릴 것은 큐 순서로 마지막 상대다"
    assert merge_predict.wait_target(res, 11)["rid"] == 1, "내 이슈의 상대는 기다릴 수 없어 그 앞 상대로 간다"
    assert merge_predict.wait_target({"rivals": [res["rivals"][0]]}, 10) is None


def test_blank_registration_sha_falls_back_to_the_branch_tip(repo):
    """`head_sha` 칸이 생기기 전 행은 sha 가 비었다 — 그 브랜치의 지금 끝으로 쌓는다."""
    repo.branch("a", {"f": {3: "A3"}})
    mine = repo.branch("mine", {"f": {3: "M3"}})
    res = _predict(repo, [_item(1, 10, "a", "")], mine)
    assert res["status"] == "queue_conflict" and res["rivals"][0]["rid"] == 1


def test_queued_branch_that_cannot_be_read_is_skipped_not_fatal(repo):
    mine = repo.branch("mine", {"g": {1: "M"}})
    res = _predict(repo, [_item(1, 10, "gone", "")], mine)
    assert res["status"] == "clean" and res["skipped"][0]["why"] == "브랜치를 못 읽었다"


def test_budget_exhaustion_is_an_error_not_a_raise(repo, monkeypatch):
    mine = repo.branch("mine", {"g": {1: "M"}})
    res = _predict(repo, [], mine, budget_s=0)
    assert res["status"] == "error" and "시간 예산" in res["note"]

    def _slow(*a, **kw):
        raise subprocess.TimeoutExpired(a[0], kw.get("timeout"))
    monkeypatch.setattr(merge_predict.subprocess, "run", _slow)
    res = _predict(repo, [], mine)
    assert res["status"] == "error" and "시간 예산" in res["note"]


def test_bad_refs_and_paths_are_errors(repo, tmp_path):
    mine = repo.branch("mine", {"g": {1: "M"}})
    assert _predict(repo, [], "refs/heads/nope")["status"] == "error"
    assert _predict(repo, [], "")["status"] == "error"
    assert merge_predict.predict(str(repo.path), "refs/heads/nope", [], mine)["status"] == "error"
    res = merge_predict.predict(str(tmp_path / "none"), "refs/heads/develop", [], mine)
    assert res["status"] == "error" and "경로" in res["note"]


def test_prediction_leaves_refs_and_worktree_alone(repo):
    """예측은 객체만 쓴다 — ref·HEAD·작업 트리가 그대로여야 메인 체크아웃에서 돌려도 된다."""
    a = repo.branch("a", {"f": {3: "A3"}})
    mine = repo.branch("mine", {"g": {1: "M"}})
    before = (_git(repo.path, "for-each-ref"), _git(repo.path, "rev-parse", "HEAD"),
              _git(repo.path, "status", "--porcelain"))
    assert _predict(repo, [_item(1, 10, "a", a)], mine)["status"] == "clean"
    after = (_git(repo.path, "for-each-ref"), _git(repo.path, "rev-parse", "HEAD"),
             _git(repo.path, "status", "--porcelain"))
    assert before == after


# ── 큐 순서 ────────────────────────────────────────────────────────────────

def test_queue_ahead_mirrors_the_worker_pick_order(conn):
    """도는 것이 먼저, 그다음 approved·waiting 이 id 순 — 다른 저장소·닫힌 행·같은 브랜치는 뺀다."""
    iid = tracker.create(conn, "이슈", size="M")
    r1 = tracker.merge_req_create(conn, iid, "b1", "초록", repo="edge", head_sha="s1")
    r2 = tracker.merge_req_create(conn, iid, "b2", "초록", repo="edge")
    r3 = tracker.merge_req_create(conn, iid, "b3", "초록", repo="edge")
    r4 = tracker.merge_req_create(conn, iid, "b4", "초록", repo="claude")
    r5 = tracker.merge_req_create(conn, iid, "b5", "초록", repo="edge")
    r6 = tracker.merge_req_create(conn, iid, "mine", "초록", repo="edge")
    tracker.merge_req_mark(conn, r1, "approved", "")
    tracker.merge_req_mark(conn, r3, "running", "")
    tracker.merge_req_mark(conn, r5, "merged", "")
    assert r4 and r6
    got = merge_predict.queue_ahead(conn, "edge", "mine")
    assert [g["rid"] for g in got] == [r3, r1, r2]
    assert got[1]["sha"] == "s1" and got[2]["sha"] == ""


# ── 등록 API 네 갈래 ───────────────────────────────────────────────────────

@pytest.fixture
def live(repo, monkeypatch):
    """edge 행의 메인 체크아웃을 임시 저장소로 돌린다 — 예측은 레지스트리 경로에서 돈다."""
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(repo.path))
    return repo


def _issue(conn, title="이슈"):
    return tracker.create(conn, title, size="M")


def _rows(conn, branch):
    return [r for r in tracker.merge_reqs(conn) if r["branch"] == branch]


def _logs(conn, iid):
    return [e["text"] for e in tracker.logs(conn, iid)]


def _deps(conn, iid):
    return [r[0] for r in conn.execute("SELECT dep_id FROM issue_dep WHERE issue_id=?", (iid,))]


def _rival_setup(conn, live):
    """앞선 요청(이슈 x 의 a)을 정상 등록하고, 그것과 충돌하는 내 브랜치를 짓는다."""
    x = _issue(conn, "앞선 이슈")
    a = live.branch("a", {"f": {3: "A3"}})
    code, _t = merge_queue.handle_request_api(x, "a", "초록", repo="edge")
    assert code == 200
    live.branch("mine", {"f": {3: "M3"}})
    return x, a, _rows(conn, "a")[0]["id"]


def test_registration_stores_the_branch_tip(conn, live):
    iid = _issue(conn)
    sha = live.branch("a", {"f": {3: "A3"}})
    code, text = merge_queue.handle_request_api(iid, "a", "초록", repo="edge")
    assert code == 200 and "충돌 예측" not in text, "깨끗하면 응답은 예전 그대로다"
    assert _rows(conn, "a")[0]["head_sha"] == sha


def test_default_mode_refuses_a_predicted_conflict(conn, live):
    x, _a, rid = _rival_setup(conn, live)
    me = _issue(conn, "내 이슈")
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge")
    assert code == 409
    assert text.startswith("등록하지 않았다 — 충돌이 예측된다")
    assert f"큐 {rid}(#{x} a)" in text and "f" in text
    assert f"merge-request {me} mine" in text and "--wait" in text and "--anyway" in text
    assert _rows(conn, "mine") == [], "409 는 행을 안 남긴다"
    assert any(t.startswith("[머지 충돌 예측] mine 등록 안 함") and f"큐 {rid}" in t for t in _logs(conn, me))


def test_check_mode_predicts_and_leaves_nothing(conn, live):
    _x, _a, rid = _rival_setup(conn, live)
    me = _issue(conn, "내 이슈")
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="check")
    assert code == 200 and text.startswith("충돌 예측:") and f"큐 {rid}" in text
    assert _rows(conn, "mine") == [] and _logs(conn, me) == [] and _deps(conn, me) == []
    # 깨끗해도 등록하지 않는다
    live.branch("clean", {"g": {1: "C"}})
    code, text = merge_queue.handle_request_api(me, "clean", "초록", repo="edge", mode="check")
    assert code == 200 and text.startswith("충돌 예측: 깨끗하다") and _rows(conn, "clean") == []


def test_anyway_registers_and_says_what_it_forced(conn, live):
    _rival_setup(conn, live)
    me = _issue(conn, "내 이슈")
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="anyway")
    assert code == 200 and "--anyway: 충돌 예측:" in text and "등록이 곧 인계다" in text
    assert len(_rows(conn, "mine")) == 1
    assert any(t.startswith("[머지 대기]") and "--anyway(" in t for t in _logs(conn, me))


def test_wait_mode_links_the_rival_issue_and_does_not_register(conn, live):
    """선행 + `wait:merge` 를 걸면 상대 이슈가 머지될 때 머지 재개가 이 이슈를 고른다 — 상대 이슈가 이미
    닫혀 있어도(세션은 등록 직후 닫는다)."""
    x, _a, rid = _rival_setup(conn, live)
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (x,))
    conn.commit()
    me = _issue(conn, "내 이슈")
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 200 and text.startswith(f"대기 걸었다 — #{x} 의 요청(큐 {rid} a)")
    assert "지금 멈춰라" in text
    assert _rows(conn, "mine") == []
    assert _deps(conn, me) == [x]
    assert batch.WAIT_MERGE_TAG in tracker.get(conn, me)["tags"].split(",")
    assert any(t.startswith("[머지 충돌 예측 — 대기] mine") for t in _logs(conn, me))
    waiting, _held = batch.merge_waiters(conn, x)
    assert [w["id"] for w in waiting] == [me], "상대가 머지되면 깨울 대상으로 잡혀야 한다"


def test_wait_mode_reopens_this_issue_when_already_done(conn, live):
    """머지 재개는 열린 이슈만 깨운다 — 수리 세션은 대개 닫힌 이슈 위에서 뜨므로 `--wait` 가 이슈를 다시 열어야 한다."""
    x, _a, _rid = _rival_setup(conn, live)
    me = _issue(conn, "내 이슈")
    conn.execute("UPDATE issue SET state='done', end_kind='완료' WHERE id=?", (me,))
    conn.commit()
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 200 and text.startswith("대기 걸었다"), text
    row = tracker.get(conn, me)
    assert row["state"] == "open" and not row["end_kind"]
    assert _deps(conn, me) == [x] and _rows(conn, "mine") == []
    assert any("다시 열었다" in t for t in _logs(conn, me))
    waiting, _held = batch.merge_waiters(conn, x)
    assert [w["id"] for w in waiting] == [me], "다시 연 이슈가 상대 머지 때 깨울 대상이어야 한다"


def test_wait_mode_keeps_done_when_dep_refused(conn, live):
    """선행을 못 걸면(순환) 다시 열지 않는다 — 대기 없이 열린 이슈만 남으면 아무도 안 깨운다."""
    x, _a, _rid = _rival_setup(conn, live)
    me = _issue(conn, "내 이슈")
    tracker.add_dep(conn, x, me)
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (me,))
    conn.commit()
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 409 and text.startswith("--wait 를 걸지 못했다"), text
    assert tracker.get(conn, me)["state"] == "done"


def test_same_issue_rival_offers_no_wait(conn, live):
    """상대가 내 이슈 자신의 요청이면 기다릴 수 없다 — 머지 재개는 머지된 이슈 자신을 깨우지 않는다."""
    me = _issue(conn, "내 이슈")
    live.branch("a", {"f": {3: "A3"}})
    assert merge_queue.handle_request_api(me, "a", "초록", repo="edge")[0] == 200
    live.branch("mine", {"f": {3: "M3"}})
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge")
    assert code == 409 and "기다릴 수 없다" in text and "--wait\n" not in text and "--anyway" in text
    code, _t = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 409 and _deps(conn, me) == []
    assert batch.WAIT_MERGE_TAG not in (tracker.get(conn, me)["tags"] or "").split(",")


def test_base_conflict_tells_to_merge_the_base_first(conn, live):
    me = _issue(conn, "내 이슈")
    live.branch("mine", {"f": {3: "M3"}})
    live.advance_base({"f": {3: "D3"}})
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge")
    assert code == 409 and "base 와 이미 충돌" in text and "--wait" not in text
    code, _t = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 409, "기다릴 상대가 없으면 기본 갈래와 같다"


def test_prediction_failure_still_registers(conn):
    """가짜 행의 경로(`/nonexistent/...`)는 예측을 못 한다 — 막지 않고 등록하며 응답이 한 줄로 밝힌다."""
    iid = _issue(conn)
    code, text = merge_queue.handle_request_api(iid, "x-1", "초록", repo="edge")
    assert code == 200 and "충돌 예측 못 함 — 저장소 경로가 없다" in text and "예측 없이 등록했다" in text
    assert len(_rows(conn, "x-1")) == 1 and _rows(conn, "x-1")[0]["head_sha"] == ""


def test_duplicate_open_branch_keeps_its_own_refusal(conn, live):
    """같은 브랜치가 이미 줄에 있으면 등록은 중복 400 이다 — 충돌 예측 409 가 그 사유를 덮으면 안 된다."""
    x, _a, _rid = _rival_setup(conn, live)
    code, text = merge_queue.handle_request_api(x, "a", "초록", repo="edge")
    assert code == 400 and "중복" in text


def test_unknown_mode_is_refused(conn):
    iid = _issue(conn)
    code, _t = merge_queue.handle_request_api(iid, "x-1", "초록", repo="edge", mode="force")
    assert code == 400 and tracker.merge_reqs(conn) == []


def test_team_mode_refuses_prediction_only_modes(conn, monkeypatch):
    """팀 모드 등록은 예측 판 밖이다 — `check` 가 팀 경로로 새면 「예측만」 이 등록이 된다."""
    monkeypatch.setattr(config, "is_team", lambda: True)
    for mode in ("check", "wait"):
        code, text = merge_queue.handle_request_api(1, "x-1", "초록", repo="edge", mode=mode)
        assert code == 400 and "팀 모드" in text


def test_add_dep_allow_done_keeps_the_cycle_check(conn):
    a, b = _issue(conn, "a"), _issue(conn, "b")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (b,))
    conn.commit()
    assert "이미 완료" in tracker.add_dep(conn, a, b)
    assert tracker.add_dep(conn, a, b, allow_done=True) is None
    assert "순환" in tracker.add_dep(conn, b, a, allow_done=True)


def test_conflict_repair_prompt_checks_the_queue_first(conn):
    """수리 세션이 지금 base 에만 맞춰 풀기 전에 `--check` 를 먼저 부르게 한다 — 충돌 갈래에만 싣는다."""
    import merge_worker
    iid = _issue(conn)
    rid = tracker.merge_req_create(conn, iid, "feat", "초록", repo="edge")
    row = tracker.merge_req(conn, rid)
    conflict = merge_worker.repair_prompt(row, "conflict", "충돌")
    assert f"merge-request {iid} feat --green" in conflict and "--check" in conflict and "--wait" in conflict
    assert "--check" not in merge_worker.repair_prompt(row, "gate_red", "빨강")


def test_wait_mode_refuses_when_another_open_dep_would_hold_the_wakeup(conn, live):
    """대상 말고 미완 선행이 남으면 머지 재개가 보류한다 — 「다시 띄운다」 200 은 거짓이 되니 409 다(독립 리뷰)."""
    x, _a, _rid = _rival_setup(conn, live)
    me = _issue(conn, "내 이슈")
    other = _issue(conn, "남은 선행")
    assert tracker.add_dep(conn, me, other) is None
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 409 and f"미완 선행 #{other}" in text, text
    assert x not in _deps(conn, me)
    assert batch.WAIT_MERGE_TAG not in (tracker.get(conn, me)["tags"] or "").split(",")


def test_wait_mode_refuses_when_rival_lands_during_prediction(conn, live, monkeypatch):
    """예측이 도는 사이 상대가 착지하면 깨울 머지 이벤트가 이미 지나갔다 — 표식을 떼고 409 로 지금 풀게 한다."""
    _x, _a, rid = _rival_setup(conn, live)
    me = _issue(conn, "내 이슈")
    real = merge_predict.for_request

    def landing(*a, **kw):
        out = real(*a, **kw)
        tracker.merge_req_mark(conn, rid, "merged", "")
        return out
    monkeypatch.setattr(merge_predict, "for_request", landing)
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 409 and "방금 착지했다" in text, text
    assert batch.WAIT_MERGE_TAG not in (tracker.get(conn, me)["tags"] or "").split(",")


def test_conflict_reply_names_the_repo_in_its_commands(conn, live):
    """권장 명령에 --repo 가 박힌다 — cwd 판별이 다른 자리에서 복사해도 같은 저장소로 간다."""
    _rival_setup(conn, live)
    me = _issue(conn, "내 이슈")
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge")
    assert code == 409 and '--repo edge --wait' in text and '--repo edge --anyway' in text, text


def test_team_repair_prompt_does_not_ask_for_check(conn, monkeypatch):
    """팀 콘솔은 --check·--wait 를 400 으로 거절한다 — 수리 지시문이 거절될 명령을 시키면 안 된다(독립 리뷰)."""
    iid = _issue(conn)
    rid = tracker.merge_req_create(conn, iid, "feat-1", "초록", repo="edge")
    row = tracker.merge_req(conn, rid)
    assert "--check" in merge_worker.repair_prompt(row, "conflict", "충돌 상세")
    monkeypatch.setattr(config, "is_team", lambda: True)
    assert "--check" not in merge_worker.repair_prompt(row, "conflict", "충돌 상세")


# ── 큐 정지 아래의 --check·--wait(이슈 #1860) ─────────────────────────────────
# 2026-11-16 #1789: 자기 이슈가 세운 정지 아래서 --wait 를 걸자, 기다리는 상대는 그 정지 때문에 못 밀리고 정지는 이
# 이슈의 초록 머지로만 풀려 사람이 풀 때까지 큐 전체가 1시간 멈췄다. --check·--wait 출력엔 정지 얘기가 없었다.

def _halt(conn, issue, rid, branch="old", reason="게이트 빨강 — old: jsTest 실패"):
    """개인 모드 정지를 `issue` 가 세운 것으로 박는다(`merge_worker._set_halt` 와 같은 두 칸)."""
    tracker.setting_set(conn, merge_worker.halt_key("edge"), reason)
    tracker.setting_set(conn, merge_worker.halt_meta_key("edge"),
                        json.dumps({"issue": issue, "row": rid, "branch": branch, "reds": 1}))


def test_wait_under_own_halt_is_refused_and_tells_to_register_now(conn, live):
    _x, _a, rid = _rival_setup(conn, live)
    me = _issue(conn, "내 이슈")
    _halt(conn, me, rid + 100)
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 409, text
    assert text.startswith("--wait 를 걸지 않았다"), text
    assert f"정지를 건 이슈: #{me}" in text and "jsTest 실패" in text
    assert f"merge-request {me} mine" in text and "--anyway" in text and "정지가 풀린다" in text
    assert _rows(conn, "mine") == [] and _deps(conn, me) == [], "대기도 등록도 안 남긴다"
    assert batch.WAIT_MERGE_TAG not in (tracker.get(conn, me)["tags"] or "").split(",")
    assert any(t.startswith("[머지 충돌 예측] mine") and "자기 정지" in t for t in _logs(conn, me))
    # --check 도 정지와 정지를 건 이슈를 한 줄 낸다
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="check")
    assert code == 200 and text.startswith("충돌 예측:") and f"정지를 건 이슈: #{me}" in text


def test_wait_under_own_halt_reopens_nothing_when_done(conn, live):
    """수리 세션은 대개 닫힌 이슈 위에서 뜬다 — 거절한 대기는 이슈를 다시 열지 않는다."""
    _rival_setup(conn, live)
    me = _issue(conn, "내 이슈")
    conn.execute("UPDATE issue SET state='done', end_kind='완료' WHERE id=?", (me,))
    conn.commit()
    _halt(conn, me, 999)
    code, _t = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 409 and tracker.get(conn, me)["state"] == "done"


def test_wait_under_another_issues_halt_still_waits_and_names_the_halt(conn, live):
    x, _a, rid = _rival_setup(conn, live)
    other = _issue(conn, "정지를 건 이슈")
    _halt(conn, other, rid + 100)
    me = _issue(conn, "내 이슈")
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 200 and text.startswith(f"대기 걸었다 — #{x} 의 요청(큐 {rid} a)"), text
    assert f"정지를 건 이슈: #{other}" in text and "jsTest 실패" in text
    assert _deps(conn, me) == [x] and batch.WAIT_MERGE_TAG in tracker.get(conn, me)["tags"].split(",")
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="check")
    assert code == 200 and f"정지를 건 이슈: #{other}" in text


def test_halt_without_meta_names_an_unknown_issue_and_still_waits(conn, live):
    """배포 전에 걸린 옛 정지(meta 없음)는 누가 세웠는지 모른다 — 대기는 지금처럼, 줄은 「모름」."""
    x, _a, _rid = _rival_setup(conn, live)
    tracker.setting_set(conn, merge_worker.halt_key("edge"), "게이트 빨강 — 옛 정지")
    me = _issue(conn, "내 이슈")
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 200 and "정지를 건 이슈: 모름" in text and _deps(conn, me) == [x]


def test_no_halt_leaves_check_and_wait_output_alone(conn, live):
    """정지가 없으면 두 출력에 정지 줄이 안 붙는다 — 줄 빼고 같은 글이어야 한다."""
    x, _a, _rid = _rival_setup(conn, live)
    me = _issue(conn, "내 이슈")
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="check")
    assert code == 200 and "정지" not in text
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 200 and "정지" not in text and _deps(conn, me) == [x]
