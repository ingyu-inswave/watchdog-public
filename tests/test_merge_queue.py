"""머지 큐(이슈 #107 6항) — 등록 검증·실 git 머지·안전 확인.

그물의 축: ① 등록 게이트(green 필수·브랜치 형식·중복 대기) ② 실행이 진짜
--no-ff 머지를 만드는가(임시 저장소) ③ 충돌·더러운 트리·엉뚱한 브랜치에서
메인 체크아웃을 다치게 하지 않는가(abort·거절).
"""
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
from helpers import _REAL_WORKTREE_INDEX

import autorepair
import config
import gatelog  # noqa: E402
import gitlog  # noqa: E402
import issues
import links
import livediff
import mainfix
import merge_queue
import merge_worker
from helpers import capture_notes, mq_item
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _fresh_page_memos(monkeypatch):
    """화면 길이 남기고 조각 길이 다시 쓰는 기억 셋(`_LAST_MARKS`·`_LAST_UNC`·`_LAST_LANEX`)은 시험마다 비운다 —
    앞 시험이 남긴 값이 조각 길 단정을 거짓 통과시키지 않게(판 3 리뷰 Minor 3)."""
    for name in ("_LAST_MARKS", "_LAST_UNC", "_LAST_LANEX"):
        monkeypatch.setattr(merge_queue, name, {})


@pytest.fixture(autouse=True)
def _isolate_lock(tmp_path, monkeypatch):
    """merge_queue.run 이 round 2 부터 merge_worker.acquire_lock() 을
    쥔다 — 격리 안 하면 이 파일의 모든 run() 호출이 실 `~/.watchdog/
    merge-worker.lock` 을 열고 닫는다. 라이브 watchdog 이 그 순간 drain
    을 돌리고 있으면 테스트가 엉뚱하게 "다른 머지가 진행 중이다"로
    실패할 수 있다(외부 상태 의존 — CLAUDE.md 공리 2)."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """develop + feature 브랜치가 있는 임시 저장소 — edge spec 의 경로를
    여기로 돌린다.

    머지 코드는 merge_worker.process 하나뿐이라(merge_queue.run 은 위임만
    한다) 패치 대상도 워커가 경로를 얻는 곳, 즉 `config.MERGE_REPOS` 다
    (이슈 #170 전엔 `merge_worker.REPO` 상수였다). 여기를 놓치면 이 파일의
    테스트가 조용히 실 EdgeSquare 체크아웃을 건드린다(태스크 브리프 경고)."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "checkout", "-b", "feature")
    (r / "b.txt").write_text("feature\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "feature work")
    _sh(r, "checkout", "develop")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(r))
    return r


# ── tracker: 등록 게이트 ────────────────────────────────────────────────

def test_merge_req_create_requires_green_and_valid_branch(conn):
    iid = tracker.create(conn, "이슈", size="M")
    assert tracker.merge_req_create(conn, iid, "feature", "") is None
    assert tracker.merge_req_create(conn, iid, "-rf", "초록") is None
    assert tracker.merge_req_create(conn, iid, "a b", "초록") is None
    assert tracker.merge_req_create(conn, iid, "develop", "초록") is None
    rid = tracker.merge_req_create(conn, iid, "feature", "esq-test 초록")
    assert rid is not None
    # 같은 브랜치의 waiting 중복은 거절, 종결 후엔 재등록 가능
    assert tracker.merge_req_create(conn, iid, "feature", "초록") is None
    tracker.merge_req_mark(conn, rid, "merged", "abc")
    assert tracker.merge_req_create(conn, iid, "feature", "초록") is not None
    assert tracker.merge_req_mark(conn, rid, "정체불명") is False


# ── merge_queue.run: 실 머지 ────────────────────────────────────────────

def test_run_merges_no_ff_and_logs(conn, repo):
    """merge_queue.run 이 merge_worker.process 로 위임한 뒤에도 사람 버튼의
    핵심 계약(--no-ff 머지·커밋 제목·완료 로그·merged 상태)이 그대로인지
    보는 회귀 확인. 등록 직후 상태는 waiting 이라 — approved 로 올려야
    process() 의 입구 문턱을 통과한다(Task 5 라운드 1 수리: process 는
    approved/running 만 받는다)."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature",
                                   "bin/esq-test 초록 · 독립 리뷰 반영")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, detail = merge_queue.run(rid)
    assert ok, detail
    # --no-ff — HEAD 가 부모 둘인 머지 커밋이다
    parents = _sh(repo, "rev-list", "--parents", "-1", "HEAD").split()
    assert len(parents) == 3
    subject = _sh(repo, "log", "-1", "--format=%s")
    assert subject.startswith(f"[#{iid}] 머지: feature")
    assert (repo / "b.txt").exists()
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "merged"
    assert any("[머지 완료]" in e["text"] for e in tracker.logs(conn, iid))
    # 재실행 거절 — 독립 리뷰 Important round 1 로 되살아난 단언. 라운드 1
    # 이전엔 process() 가 상태를 안 가려 두 번째 호출이 실제로 다시
    # 머지를 시도했다(재현: base_is_merged 가 머지 후엔 거꾸로 False 를
    # 내 게이트를 다시 돌리려 하고, run_gate 를 안 막으면 실 bin/esq-test
    # 호출로 죽었다 — task-5-report.md round-1 참조). 이제 process() 는
    # merged/failed/canceled 를 입구에서 거절하므로 git 을 아예 안 만진다.
    head_after_merge = _sh(repo, "rev-parse", "HEAD")
    ok2, detail2 = merge_queue.run(rid)
    assert not ok2
    assert "이미" in detail2 and "merged" in detail2,         "거절 사유가 어떤 종결 상태인지 밝혀야 사람이 헷갈리지 않는다"
    assert _sh(repo, "rev-parse", "HEAD") == head_after_merge,         "재실행 거절은 git 을 전혀 건드리지 않아야 한다"
    assert tracker.merge_req(conn, rid)["state"] == "merged",         "거절 경로는 이미 종결된 상태를 다시 안 건드린다"


def test_run_conflict_aborts_and_leaves_clean(conn, repo):
    (repo / "a.txt").write_text("develop side\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "develop change")
    _sh(repo, "checkout", "feature")
    (repo / "a.txt").write_text("feature side\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "conflicting")
    _sh(repo, "checkout", "develop")
    head_before = _sh(repo, "rev-parse", "HEAD")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, detail = merge_queue.run(rid)
    assert not ok
    assert _sh(repo, "status", "--porcelain") == ""     # abort 로 원복
    assert _sh(repo, "rev-parse", "HEAD") == head_before
    assert tracker.merge_req(conn, rid)["state"] == "failed"
    assert any("[머지 실패]" in e["text"] for e in tracker.logs(conn, iid))


def test_run_holds_when_dirty_overlaps_merge_and_marks_approved(conn, repo):
    """옛 이름은 `_keeps_waiting` 이었고 아무 미커밋 파일이나 있으면
    거절했다(merge_queue._precheck 의 `git status --porcelain` 전체 검사).
    Task 3~4 리뷰로 merge_worker.precheck 는 **머지 대상과 겹치는** 미커밋만
    거절하도록 좁혀졌다(dev-menus.json 이 상시 수정 상태라 전체 거절이면
    자동 처리가 영영 안 돈다 — merge_worker.py `precheck` 주석). 그래서
    a.txt(머지가 안 건드리는 파일)로는 더 이상 거절되지 않는다 — b.txt(머지가
    건드리는 파일)로 겹침을 만들어야 hold 가 재현된다. hold 로 간 항목은
    "approved" 로 돌아간다(merge_worker.process — 사람이 정리하면 다음
    tick 이 다시 집도록, 옛 "waiting" 이 아니다). 등록 상태 자체가 waiting
    이라 process() 입구 문턱을 넘기려면 먼저 approved 로 올려야 한다."""
    (repo / "b.txt").write_text("uncommitted\n")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, detail = merge_queue.run(rid)
    assert not ok and "미커밋" in detail
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "approved" and "미커밋" in row["detail"]


def test_run_refuses_wrong_head_and_missing_branch(conn, repo):
    """precheck 거절은 held 로 떨어져 "approved" 로 돌아간다 — 옛 "waiting"
    유지가 아니다(merge_worker.process, Task 5). 등록 상태가 waiting 이라
    각 rid 를 먼저 approved 로 올려야 process() 입구 문턱을 지나 precheck
    까지 도달한다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "ghost-branch", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, detail = merge_queue.run(rid)
    assert not ok and "브랜치가 없다" in detail
    _sh(repo, "checkout", "feature")
    rid2 = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid2, "approved", "")
    ok2, detail2 = merge_queue.run(rid2)
    assert not ok2 and "feature 에 있다" in detail2
    assert tracker.merge_req(conn, rid2)["state"] == "approved"


def test_run_refuses_waiting_state_and_points_to_approve_button(conn, repo):
    """독립 리뷰 Important round 1 — process() 입구 문턱: waiting 은
    approved/running 이 아니라 거절해야 한다. 여기서 승격시키면 승인
    게이트(Task 10 이 만드는 승인 버튼)가 무의미해진다. 상태는 절대
    건드리지 않는다 — waiting 그대로 남아야 사람이 승인 버튼으로 다시
    올릴 수 있다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    assert tracker.merge_req(conn, rid)["state"] == "waiting"
    ok, detail = merge_queue.run(rid)
    assert not ok
    assert "승인" in detail and "waiting" in detail,         "사람이 승인 버튼으로 올려야 한다는 안내가 있어야 한다"
    assert tracker.merge_req(conn, rid)["state"] == "waiting",         "거절 경로가 승인 대기 상태를 임의로 승격시키면 안 된다"


# ── 등록 API·경로 파서 ──────────────────────────────────────────────────

def test_handle_request_api_registers_and_notifies(conn, monkeypatch):
    iid = tracker.create(conn, "이슈", size="M")
    sent = capture_notes(monkeypatch)
    code, text = merge_queue.handle_request_api(iid, "esq-fix", "esq-test 초록")
    assert code == 200 and "/merge" in text
    assert any("[머지 대기]" in e["text"] for e in tracker.logs(conn, iid))
    # 「머지 대기」 는 기록 갈래(`merge`)라 폰엔 안 가고 원장에 알림함만(`lane`)으로 한 건 남는다(이슈 #1231·#20415 판 2)
    assert sent == []
    assert [tuple(r) for r in conn.execute(
        "SELECT kind, gate FROM notification WHERE issue_id=? AND title LIKE '%머지 대기%'", (iid,))] \
        == [("merge", "lane")]
    assert merge_queue.handle_request_api(iid, "esq-fix", "중복")[0] == 400
    assert merge_queue.handle_request_api(iid, "x", "")[0] == 400
    assert merge_queue.handle_request_api(999999, "x", "y")[0] == 404


def test_parse_merge_path():
    assert merge_queue.parse_merge_path("/merge/3/run") == (3, "run")
    assert merge_queue.parse_merge_path("/merge/3") == (None, "")
    assert merge_queue.parse_merge_path("/merge/x/run") == (None, "")
    big = "9" * 5000
    assert merge_queue.parse_merge_path(f"/merge/{big}/run")[1] in ("run", "")


def test_render_page_lists_requests(conn):
    """이슈 #113 Task 10 — waiting 카드의 실행 버튼은 '머지 실행'(#107 시절
    사람이 직접 git 머지)에서 '승인'(워커에게 큐를 맡기는 버튼)으로 바뀌었다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "feature", "초록 증적")
    html = merge_queue.render_page("T")
    assert "feature" in html and "초록 증적" in html and "승인" in html
    assert "머지 실행" not in html


def test_page_counts_resolvers_once(conn, monkeypatch):
    """오늘 끝남은 두 번 고르지만 해소 맵은 화면 한 장에 한 번 센다(이슈 #20060 설계 2.2)."""
    import merge_rows
    real, calls = merge_rows.resolver_map, []
    monkeypatch.setattr(merge_rows, "resolver_map", lambda rows: calls.append(1) or real(rows))
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_mark(conn, tracker.merge_req_create(conn, iid, "i-x", "초록"), "failed", "게이트 종료코드 1")
    tracker.merge_req_mark(conn, tracker.merge_req_create(conn, iid, "i-x", "초록"), "merged", "")
    merge_queue.render_page("T")
    assert calls == [1]


def test_card_shows_queue_id_and_reserves_hash_for_issues(conn):
    """요청 id 는 `큐 N`, `#` 은 이슈 번호 전용(2026-09-14) — 그 전엔 카드 어디에도
    요청 id 가 없어 사람이 "372" 를 찾을 곳이 없었다. 양 상태로 잰다: 큐 id 가
    이슈 번호와 다른 값이어야 `#` 뒤에 붙은 숫자가 이슈뿐인지 가려진다."""
    for _ in range(3):
        tracker.create(conn, "자리 채우기", size="M")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록 증적")
    assert rid != iid
    html = merge_queue.render_page("T")
    card = mq_item(html, rid)
    assert "feature" in card
    assert f"큐 {rid} · " in card
    assert f"큐 #{rid}" not in card and f"#{rid}" not in card
    assert set(re.findall(r"#(\d+)", card)) == {str(iid)}


# ── run(): 락 획득(독립 리뷰 round 2 — 진짜 동시 제출 방어) ──────────────

def test_run_refuses_when_lock_held_by_another(conn, repo):
    """동일 프로세스 안에서 fd 를 따로 열어 락을 쥔다 — Linux flock 은
    같은 프로세스라도 파일서술자가 다르면 서로 독립으로 경합한다는 걸
    별도 스크립트로 실측했다(task-5-report.md round-2: 두 번째 fd 의
    LOCK_NB 시도가 항상 OSError 로 거절됨). `test_lock_is_exclusive`
    (test_merge_worker.py) 도 이미 같은 방식을 쓰고 있어 일관성을 위해
    동일 방식을 택했다 — 별도 서브프로세스로 쥘 필요가 없다. 락은 그 행 저장소의 것이다(이슈 #1538)."""
    lock = merge_worker.acquire_lock("edge")
    assert lock is not None
    try:
        iid = tracker.create(conn, "이슈", size="M")
        rid = tracker.merge_req_create(conn, iid, "feature", "초록")
        tracker.merge_req_mark(conn, rid, "approved", "")
        ok, detail = merge_queue.run(rid)
        assert not ok
        assert "진행" in detail
        row = tracker.merge_req(conn, rid)
        assert row["state"] == "approved", \
            "락을 못 잡으면 git 은 물론 상태도 안 건드려야 한다"
    finally:
        lock.close()


def test_run_marks_row_running_before_git_merge_in_fast_path(conn, repo,
                                                              monkeypatch):
    """독립 리뷰 round 2 가 정확히 짚은 지점 — base 가 이미 merged 인
    빠른 경로는 게이트를 안 타 entry guard 통과 직후부터 실 `git merge`
    호출까지 상태 변화가 없었다. round 2 수리로 entry guard
    직후 running 을 찍으므로, 실 merge 호출 시점엔 이미 running 이어야
    한다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")

    real_git = merge_worker._git
    seen = []

    def spy_git(*args, **kw):
        # 첫 인자는 저장소 경로다(이슈 #170) — 인자 창이 한 칸 밀렸다.
        if args[1:2] == ("merge",) and "--ff-only" in args:
            c2 = tracker.connect()
            seen.append(tracker.merge_req(c2, rid)["state"])
            c2.close()
        return real_git(*args, **kw)

    monkeypatch.setattr(merge_worker, "_git", spy_git)
    ok, detail = merge_queue.run(rid)
    assert ok, detail
    assert seen == ["running"], \
        "빠른 경로에서도 실 merge 직전엔 running 이어야 동시 두 번째 호출이 approved 를 못 본다"


def test_run_marks_row_running_during_gate_call(conn, repo, monkeypatch):
    """base 가 움직인 느린 경로 — 게이트가 도는 동안(process 가 git 작업을
    하는 동안) 행이 running 인지 확인한다."""
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    seen = []

    def fake_gate(spec, b, base, _rid=None, _msg=None):
        c2 = tracker.connect()
        seen.append(tracker.merge_req(c2, rid)["state"])
        c2.close()
        return True, "초록"

    monkeypatch.setattr(merge_worker, "run_gate", fake_gate)
    ok, detail = merge_queue.run(rid)
    assert ok, detail
    assert seen == ["running"]


# ── failed 행을 큐에서 내리는 경로(이슈 #165 사각 2) ──────────────────────
#
# failed 행이 달던 버튼은 "재시도" 하나뿐이었다. 이미 다른 요청으로 해소된
# 실패 이력도 살아있는 항목처럼 서 있고, 내리려면 코드 경로를 타야 했다.
# 실사례가 큐 28 — 같은 브랜치가 재등록돼 이미 머지됐는데 failed 로 남아
# "재시도" 버튼을 달고 있었고, 그 버튼은 워커를 깨워 빈 머지 커밋을 만든다.

def test_dismiss_moves_failed_to_canceled(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌")
    # handle_* 는 (200, "", loc) 을 내고 302 는 console 이 만든다 — 승인·재시도와
    # 같은 계약이다(작성 중 302 로 잘못 단언했다가 실측으로 바로잡았다).
    code, _body, loc = merge_queue.handle_dismiss(rid, {})
    assert code == 200 and loc == "/merge"
    assert tracker.merge_req(conn, rid)["state"] == "canceled"


def test_dismiss_rejects_non_failed_state(conn):
    """approved 를 내리는 건 '취소' 의 몫이다 — 두 경로가 같은 상태를
    건드리면 어느 버튼이 무엇을 했는지 이력에서 갈리지 않는다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    code, body, loc = merge_queue.handle_dismiss(rid, {})
    assert code == 200 and loc == ""
    assert "실패 상태가 아니다" in body
    assert tracker.merge_req(conn, rid)["state"] == "approved"


def test_dismiss_does_not_wake_worker(conn, monkeypatch):
    """내리기는 큐를 진행시키지 않는다 — 재시도(`_transition`)가
    `spawn_worker()` 로 워커를 깨우는 것과 정반대 방향의 행동이다."""
    woke = []
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: woke.append(1))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌")
    merge_queue.handle_dismiss(rid, {})
    assert woke == [], "내린 항목 때문에 워커를 깨울 이유가 없다"


def test_dismiss_records_who_did_it(conn):
    """detail 이 '사람이 취소'(approved 취소)와 갈려야 이력에서 구분된다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌")
    merge_queue.handle_dismiss(rid, {})
    assert "내림" in tracker.merge_req(conn, rid)["detail"]


def test_parse_merge_path_routes_dismiss():
    assert merge_queue.parse_merge_path("/merge/7/dismiss") == (7, "dismiss")


def test_failed_card_offers_dismiss_next_to_retry(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "gone-branch", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "브랜치가 없다")
    html = merge_queue.render_page("T")
    assert f"/merge/{rid}/dismiss" in html, "failed 행을 내릴 길이 화면에 없다"
    assert f"/merge/{rid}/retry" in html, "재시도는 그대로 남는다"


def test_superseded_failed_hides_retry(conn):
    """이슈 #189 7항 — 같은 (저장소·브랜치·base) 의 뒤 요청이 머지됐으면 앞의
    failed 는 '실패(해소됨)' 로 내리고 재시도 버튼을 안 그린다(누르면 빈
    --no-ff 커밋뿐이다). 내리기는 남는다."""
    iid = tracker.create(conn, "이슈", size="M")
    old = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, old, "failed", "충돌")
    new = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, new, "merged", "머지됨")
    html = merge_queue.render_page("T")
    assert f"/merge/{old}/retry" not in html, "해소된 실패에 재시도가 남았다"
    assert f"/merge/{old}/dismiss" in html, "해소된 실패를 내릴 길이 없다"
    assert "실패(해소됨)" in html


def test_superseded_needs_later_merge_not_earlier(conn):
    """앞선 머지는 해소 근거가 아니다 — 머지 뒤에 새로 등록해 실패한 건은
    재시도가 살아 있어야 한다(선후를 id 로 가른다)."""
    iid = tracker.create(conn, "이슈", size="M")
    first = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, first, "merged", "머지됨")
    late = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, late, "failed", "충돌")
    html = merge_queue.render_page("T")
    assert f"/merge/{late}/retry" in html


def test_retry_button_warns_before_waking_worker(conn):
    """오탭 방지 — 재시도는 워커를 즉시 깨우고, 브랜치가 이미 base 에
    담겨 있으면 빈 --no-ff 머지 커밋을 만든다(큐 28 실사례)."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌")
    html = merge_queue.render_page("T")
    # **폼 태그 안을 본다** — 페이지 전체에서 "confirm" 을 찾으면 waiting 행의
    # 승인 버튼이 대신 통과시켜 준다(작성 중 실제로 거짓 통과했다).
    form = html.split(f"/merge/{rid}/retry")[1].split("</form>")[0]
    assert form.startswith('" method="post" data-mqcf>'), "재시도 버튼에 확인 둘째 걸음이 없다"
    # **실질을 잰다**(독립 리뷰 Minor): `onsubmit="return true"` 로 바꿔도
    # 위 단언은 통과한다. 경고의 핵심어까지 봐야 그물이 무엇을 지키는지 안다.
    assert "빈 머지 커밋" in form, "무엇이 위험한지 말하지 않는 확인은 소용없다"
    dismiss = html.split(f"/merge/{rid}/dismiss")[1].split(">")[0]
    assert "onsubmit" not in dismiss and "data-mqcf" not in dismiss,         "내리기는 waiting 행의 '취소' 와 같은 등급이다 — 거기 없는 확인을 여기만 붙이면 어긋난다"


# ── 라이브 라우팅(do_POST 실제 통과) ────────────────────────────────────
#
# 독립 리뷰 I1 — 핸들러 단위 테스트(`handle_dismiss`)와 파서 테스트
# (`parse_merge_path`)는 **둘을 잇는 문자열**을 안 잰다. 리뷰어가 실측했다:
# `console.py` 의 `elif action == "dismiss":` 3줄을 지워도 그물 전체가
# 초록이고 버튼은 404 로 떨어진다. 같은 지적을 이미 한 번 받은 선례가
# `tests/test_projects.py` 의 `test_live_milestone_person_roundtrip` 이다.

@pytest.fixture
def live(tmp_path, monkeypatch):
    import threading

    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    srv = console.ThreadingHTTPServer(("127.0.0.1", 0), console.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _post(base, path, **fields):
    import urllib.error
    import urllib.parse
    import urllib.request
    data = urllib.parse.urlencode({"token": "tok", **fields}).encode()
    req = urllib.request.Request(f"{base}{path}", data=data, method="POST")

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            return None                     # 302 를 그대로 보고 싶다

    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_live_dismiss_route_is_wired(live, conn):
    """버튼이 실제로 핸들러에 닿는다 — 배선 문자열이 그물 안에 든다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌")
    assert _post(live, f"/merge/{rid}/dismiss") == 302
    assert tracker.merge_req(conn, rid)["state"] == "canceled", \
        "라우팅이 빠지면 404 로 떨어지고 상태는 그대로다"


def test_live_dismiss_requires_token(live, conn):
    """토큰 검사는 do_POST 안에 있어 핸들러 단위 테스트가 못 본다."""
    import urllib.error
    import urllib.parse
    import urllib.request
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌")
    req = urllib.request.Request(
        f"{live}/merge/{rid}/dismiss", method="POST",
        data=urllib.parse.urlencode({}).encode())
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    assert code == 403
    assert tracker.merge_req(conn, rid)["state"] == "failed", \
        "무토큰 요청이 큐를 바꾸면 안 된다"


def test_confirm_text_survives_a_quote_in_the_branch_name(conn, monkeypatch):
    """확인 문구의 안전이 **값에 의존하지 않는다**(독립 리뷰 Minor).

    지금은 `tracker._BRANCH_RE` 가 브랜치명의 `'` 를 막아 이 경로가 도달
    불가다 — 그래서 등록 게이트를 우회해 행을 직접 만든다. 정규식이 나중에
    넓어져도 확인 창이 조용히 사라지지 않는지를 재는 것이 목적이다.
    """
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    conn.execute("UPDATE merge_request SET branch=?, state='failed' WHERE id=?",
                 ("it's-a-branch", rid))
    conn.commit()
    html_out = merge_queue.render_page("T")
    form = html_out.split(f'action="/merge/{rid}/retry"')[1].split("</form>")[0]
    # 확인 글은 이제 둘째 걸음의 HTML 글이다 — `ui.esc` 하나로 안전하고 값에 기대지 않는다.
    assert "it&#x27;s-a-branch 을 큐에 다시 올린다" in form.split('class="mq-cf-t">')[1].split("</p>")[0]
    assert "onsubmit" not in form


def test_dismiss_loses_race_when_worker_already_took_the_row(conn, monkeypatch):
    """조건부 쓰기 — 읽은 뒤 워커가 그 행을 집어 머지까지 갔다면, 내리기는
    그 위를 덮으면 안 된다(독립 리뷰 Minor: `handle_cancel` 이 최종 리뷰 C7
    로 이미 고친 것과 같은 부류). 무조건 UPDATE 로 되돌리면 "내렸다고
    적혔는데 머지는 됐다" 가 된다.

    경합 재현: `_transition` 입구의 **첫 읽기만** failed 로 속이고 DB 는
    merged 로 둔다 — 워커가 그 사이 끝낸 상태다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "merged", "이미 머지됐다")
    real = tracker.merge_req
    seen = []

    def fake_merge_req(c, r):
        row = real(c, r)
        if not seen and row is not None:
            seen.append(1)
            faked = dict(row)
            faked["state"] = "failed"
            return faked
        return row

    monkeypatch.setattr(tracker, "merge_req", fake_merge_req)
    code, body, loc = merge_queue.handle_dismiss(rid, {})
    assert code == 200 and loc == "", "경합에 졌으면 성공으로 돌려보내면 안 된다"
    assert "상태가 바뀌었다" in body
    assert real(conn, rid)["state"] == "merged", \
        "머지된 행을 canceled 로 덮으면 이력이 거짓이 된다"


def test_dismiss_logs_to_issue_so_the_trail_closes(conn):
    """독립 리뷰 I3 — 종결 실패는 이슈에 `[머지 실패]` 를 박는다. 그걸 닫는
    쪽이 조용하면 이슈만 보는 사람에겐 영구 미해결로 읽힌다 — #165 가
    없애려는 "해소됐는데 해소된 줄 모르는 상태" 그 자체다. `handle_cancel`
    이 이미 로그를 남기므로 비대칭이기도 했다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "gone-branch", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "브랜치가 없다")
    merge_queue.handle_dismiss(rid, {})
    texts = [e["text"] for e in tracker.logs(conn, iid)]
    assert any("[머지 취소]" in t and "gone-branch" in t for t in texts), \
        "큐에서 내린 사실이 이슈에 안 남으면 추적이 끊긴다"


def test_dismiss_keeps_the_failure_reason_visible(conn):
    """독립 리뷰 Minor — detail 을 덮어쓰면 행은 화면에 영구히 남는데
    (`merge_reqs` 는 종결 행도 다 낸다) 왜 실패했는지가 사라진다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌: a.txt")
    merge_queue.handle_dismiss(rid, {})
    detail = tracker.merge_req(conn, rid)["detail"]
    assert "내림" in detail and "충돌: a.txt" in detail


# ── 저장소 1급화(이슈 #170) ────────────────────────────────────────────
#
# 그전엔 큐가 EdgeSquare 하나만 알아서, claude-home 브랜치를 등록하면 워커가
# 남의 저장소에서 그 브랜치를 찾다 **항상** 실패로 내렸다(큐 37). 세션은 손
# 머지로 우회했고 그 대가가 워크트리 백업 누락이다.

def test_register_rejects_unknown_repo_and_names_the_valid_keys(conn):
    """거절만 하고 무엇이 유효한지 안 알려주면, 키를 틀린 세션은 같은 값으로
    다시 물어본다 — #170 은 그 왕복조차 없이 손 머지로 새어 나간 사고다."""
    iid = tracker.create(conn, "이슈", size="M")
    code, text = merge_queue.handle_request_api(iid, "feature", "초록",
                                                repo="EdgeSquare")
    assert code == 400
    assert "EdgeSquare" in text, "무엇을 거절했는지 말해야 한다"
    for key in config.MERGE_REPOS:
        assert key in text, f"유효한 키 {key} 가 거절 문구에 없다"
    assert not tracker.merge_reqs(conn), \
        "거절한 등록이 행을 남기면 fail-closed 가 아니다"


def test_register_threads_the_repo_through_to_the_row(conn):
    """등록 API 가 repo 를 삼키면 claude-home 브랜치가 `edge` 행으로 앉고,
    워커는 EdgeSquare 에서 그 브랜치를 찾다 실패한다 — #170 그 자체다.

    base 까지 본다: 저장소가 실렸다면 base 는 그 저장소 것(main)이라, 이 한
    줄이 "repo 는 실렸는데 아래로 안 내려갔다" 를 가른다."""
    iid = tracker.create(conn, "이슈", size="M")
    code, _text = merge_queue.handle_request_api(iid, "i170-x", "pytest 초록",
                                                 repo="claude")
    assert code == 200
    row = tracker.merge_reqs(conn)[0]
    assert row["repo"] == "claude"
    assert row["base"] == "main", "base 가 develop 이면 저장소가 안 실린 것이다"


def test_register_names_the_repo_in_the_response_and_the_log(conn):
    """등록 결과가 **어느 저장소로 갔는지** 응답과 이슈 로그 둘 다에 남는다
    (독립 리뷰 I3).

    repo 는 이제 `bin/merge-request` 가 cwd 에서 자동으로 정한다 — 세션이 그
    값을 못 보면 오판별은 워커가 남의 저장소 동명 브랜치를 머지한 뒤에야
    드러난다. 카드엔 알약이 있지만 이슈 로그엔 브랜치 이름뿐이었고, 동명
    브랜치가 저장소마다 따로 사는 지금 그 한 줄로는 두 저장소가 안 갈린다.

    양 상태로 잰다 — **같은 이름**을 두 저장소에 등록해 두 자리가 다 말을
    바꾸는지 본다. 한쪽만 재면 문구를 상수로 박아도 통과한다."""
    iid = tracker.create(conn, "이슈", size="M")
    code, text = merge_queue.handle_request_api(iid, "same-name", "초록",
                                                repo="claude")
    assert code == 200 and "저장소: claude-home" in text
    assert "등록 — 큐 " in text, "등록 응답 첫 줄이 요청 id 를 말해야 한다"
    code2, text2 = merge_queue.handle_request_api(iid, "same-name", "초록",
                                                  repo="edge")
    assert code2 == 200 and "저장소: EdgeSquare" in text2
    assert "claude-home" not in text2, "응답이 제 저장소를 말해야 한다"
    lines = [e["text"] for e in tracker.logs(conn, iid)
             if "[머지 대기]" in e["text"]]
    assert len(lines) == 2
    assert any("claude-home" in ln and "same-name" in ln for ln in lines)
    assert any("EdgeSquare" in ln and "same-name" in ln for ln in lines)


def test_cards_always_name_the_repo(conn):
    """저장소 알약은 **양쪽 다** 뜬다. 기본값일 때만 숨기면 "알약이 없으면
    EdgeSquare" 라는 암묵 규칙이 생기고, 옛 행과 새 행이 화면에서 구분되지
    않는다. 브랜치 이름은 저장소를 못 가른다 — 같은 이름이 두 곳에 산다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "edge-side", "초록", repo="edge")
    tracker.merge_req_create(conn, iid, "claude-side", "초록", repo="claude")
    html = merge_queue.render_page("T")
    # **카드 머리 안을 본다** — 페이지 전체에서 이름을 찾으면 다른 카드가
    # 대신 통과시켜 준다(`test_retry_button_warns_before_waking_worker` 이
    # 같은 이유로 폼 태그 안만 본다).
    edge_head = html.split("edge-side")[1].split("</div>")[0]
    claude_head = html.split("claude-side")[1].split("</div>")[0]
    assert "EdgeSquare" in edge_head, "기본 저장소 행에 알약이 없다"
    assert "claude-home" in claude_head
    assert "claude-home" not in edge_head, "카드마다 제 저장소를 말해야 한다"


def test_halting_one_repo_does_not_speak_for_the_other(conn):
    """정지는 저장소별이다(이 판이 일부러 안 만든 결합) — claude-home 이
    섰다고 EdgeSquare 행의 승인 버튼이 "정지 상태라 안 민다" 고 말하면,
    사람은 멀쩡히 도는 큐를 세워 둔 줄 알고 손을 뗀다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "edge-side", "초록", repo="edge")
    tracker.setting_set(conn, merge_worker.halt_key("claude"),
                        "2026-08-25T00:00:00 · #1 c 게이트 red — 종료코드 1")
    form = merge_queue.render_page("T").split(
        f"/merge/{rid}/approve")[1].split('class="mq-cf-t">')[1].split("</p>")[0]   # 둘째 걸음 글(판 2)
    assert "순서대로 민다" in form, "안 선 저장소의 행은 평상시 문구여야 한다"
    assert "정지" not in form
    # 양 상태 — 그 저장소를 세우면 같은 버튼이 말을 바꾼다.
    tracker.setting_set(conn, merge_worker.halt_key("edge"),
                        "2026-08-25T00:00:00 · #1 e 게이트 red — 종료코드 1")
    form2 = merge_queue.render_page("T").split(
        f"/merge/{rid}/approve")[1].split('class="mq-cf-t">')[1].split("</p>")[0]   # 둘째 걸음 글(판 2)
    assert "정지" in form2 and "순서대로 민다" not in form2


def test_register_reads_the_halt_of_its_own_repo(conn):
    """등록 응답의 "곧 처리한다"/"정지 상태다" 는 세션이 손을 뗄지 정하는
    근거다 — 남의 저장소 정지를 읽으면 둘 중 하나가 반드시 거짓말이 된다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.setting_set(conn, merge_worker.halt_key("claude"), "claude 정지")
    code, text = merge_queue.handle_request_api(iid, "edge-side", "초록")
    assert code == 200 and "곧 처리한다" in text, \
        "남의 저장소 정지로 오지 않을 사람을 기다리게 하면 안 된다"
    code2, text2 = merge_queue.handle_request_api(iid, "claude-side", "초록",
                                                  repo="claude")
    assert code2 == 200 and "정지" in text2 and "곧 처리한다" not in text2


def test_register_response_always_carries_the_closeout_tail(conn):
    """등록 응답은 세션이 손을 떼기 직전 읽는 마지막 문장이다 — 남은 절차를
    여기서 말하지 않으면 세션은 닫기를 건너뛴다(#198 실사고: 등록 직후 세션이
    턴을 닫아 이슈 닫기가 사용자 지적 전까지 방치됐다 → #204). 2026-08-28
    사용자 확정으로 절차가 뒤집혔다: 등록이 곧 인계 — [머지 완료] 대기 금지,
    닫기(issue-report → issue-close)는 등록 직후 그 자리에서. 꼬리는 이제
    "기다리지 마라 + 지금 닫아라" 둘 다 말해야 한다. 모드가 갈려도 남은
    절차는 같다 — 자동·정지·승인대기 세 변형 전부에 꼬리가 실려야 한다."""
    iid = tracker.create(conn, "이슈", size="M")
    cases = [
        ("b-auto", lambda: None),
        ("b-halt", lambda: tracker.setting_set(
            conn, merge_worker.halt_key("edge"), "edge 정지")),
        ("b-wait", lambda: tracker.setting_set(conn, "merge.auto", "0")),
    ]
    for branch, prep in cases:
        prep()
        code, text = merge_queue.handle_request_api(iid, branch, "초록")
        assert code == 200, branch
        assert "등록이 곧 인계다" in text, f"{branch} 변형에 꼬리가 없다"
        assert "기다리지 마라" in text, \
            f"{branch} 변형이 대기 금지를 말하지 않는다"
        assert "issue-close" in text and "issue-report" in text, \
            f"{branch} 변형이 남은 절차를 절차 이름으로 말하지 않는다"
        assert "--end <완료|절단|인계>" in text, \
            f"{branch} 변형이 종료 유형(이슈 #703)을 안 말한다 — 게이트가 문다"
        # 수리 라운드 2 — 등록 시점엔 이 세션이 후속을 붙일지 아직 모른다
        # (followup_block 은 등록 *뒤*에 붙이라고 가르친다, 순서를 뒤집으면
        # "이미 머지됨" 오판이 난다) — 그래서 완료를 못 박지 않고 두 값을
        # 가르는 기준을 문장으로 준다.
        #
        # 수리 라운드 3 — 기준은 **어떤 후속이든**(plain·--wait-push·
        # --wait-merge 가리지 않는다, followup_block:1121 "후속 등록이 곧
        # 인계다") 이어야 한다. "붙였으면 인계"만 재면 "--wait-merge 후속을
        # 안 붙였으면 완료"(좁은 오독 — plain/--wait-push 후속을 붙이고도
        # 완료로 잘못 닫게 만든다)로 되돌려도 여전히 통과한다 — 두 문구
        # 모두 그 부분문자열을 담기 때문이다. 좁은 오독에서만 끼어드는
        # "--wait-merge" 토큰의 부재를 직접 재야 회귀를 잡는다.
        assert "붙였으면 인계" in text, \
            f"{branch} 변형이 완료/인계를 가르는 기준을 안 준다"
        # 이슈 #883 — 「후속을 안 붙였으면 완료」는 후속을 못 붙이는 조각에 거짓이다(남은 일을 발견으로 넘기고 닫으면 절단이다).
        # 그래서 후속 유무가 아니라 상태로 가른다: 후속을 붙였으면 인계, 합격선 안을 다 닫았으면 완료, 남은 일을 두고
        # 그만두면 절단 — 일반 이슈에도 같은 정의다(`session_prompt` 지침·닫기 게이트 409 의 세 줄).
        assert ("후속을 붙였으면 인계, 합격선 안을 다 닫았으면 완료, 남은 일을 두고 그만두면 절단이다"
                in text), f"{branch} 변형이 완료·절단·인계를 상태로 가르지 않는다"
        assert "안 붙였으면 완료" not in text, \
            f"{branch} 변형에 조각에 거짓인 옛 기준(후속을 안 붙였으면 완료)이 남아 있다"
        assert "--wait-merge" not in text, \
            (f"{branch} 변형이 '어떤 후속이든 인계' 대신 --wait-merge 후속만"
             " 인계로 좁혀 말한다 — plain/--wait-push 후속을 완료로 오분류시킨다")
        # 리포트 절차 포인터(이슈 #238) — CLI 이름만 말하면 세션이 손글씨
        # 조각으로 게이트만 통과시킨다(08-28~30 실측). 도구·머지 후 범위까지
        # 꼬리가 말해야 한다.
        assert "diff-report" in text and "session-report" in text, \
            f"{branch} 변형이 리포트 절차(도구·스킬)를 말하지 않는다"
        # 등록 직후(=머지 전)에도 실행 가능한 범위가 먼저 와야 한다 — 머지커밋
        # 범위만 말하면 그 시점엔 존재하지 않는 명령이다(#238 리뷰 Important 1).
        assert "..<브랜치>" in text, \
            f"{branch} 변형이 등록 직후 실행 가능한 범위를 말하지 않는다"
        assert "^..<" in text, \
            f"{branch} 변형이 머지 후 리포트 범위를 말하지 않는다"
        assert "등록은 종료가 아니다" not in text, \
            f"{branch} 변형에 옛 꼬리(대기 요구)가 남아 있다"


def test_unhalt_rejects_an_unknown_repo_instead_of_clearing_something(conn):
    """모르는 키를 받고 아무거나 지우면 화면엔 아무 변화가 없고 원인을 본
    저장소의 정지는 그대로 남는다 — "풀었는데 안 돈다" 가 된다."""
    tracker.setting_set(conn, merge_worker.halt_key("edge"), "edge 정지")
    code, body, loc = merge_queue.handle_resume({}, "nope")
    assert code == 400 and loc == ""
    assert "모르는 저장소" in body
    for key in config.MERGE_REPOS:
        assert key in body, "여기서도 유효한 키를 말해야 사람이 고칠 수 있다"
    assert tracker.setting_get(conn, merge_worker.halt_key("edge"), "") == \
        "edge 정지", "엉뚱한 정지를 지우면 안 된다"


def test_live_resume_route_scopes_to_the_repo(live, conn):
    """핸들러와 경로를 **잇는 문자열**을 잰다(독립 리뷰 I1 과 같은 이유) —
    라우트가 `?repo=` 를 안 넘기면 claude 해제 버튼이 edge 정지를 푼다."""
    tracker.setting_set(conn, merge_worker.halt_key("edge"), "edge 정지")
    tracker.setting_set(conn, merge_worker.halt_key("claude"), "claude 정지")
    assert _post(live, "/merge/resume?repo=claude") == 302
    assert tracker.setting_get(conn, merge_worker.halt_key("claude"), "") == "", \
        "지목한 저장소의 정지가 안 풀렸다"
    assert tracker.setting_get(conn, merge_worker.halt_key("edge"), "") == \
        "edge 정지", "한 버튼이 전부를 풀면 안 본 저장소의 정지까지 사라진다"


def test_halt_banner_is_per_repo(conn):
    """배너도 해제 버튼도 그 저장소 것이다 — 한 장으로 뭉치면 사람이 어느
    저장소의 게이트 red 를 푸는지 모른 채 누른다."""
    tracker.setting_set(conn, merge_worker.halt_key("claude"),
                        "2026-08-25T00:00:00 · #1 c 게이트 red — 종료코드 1")
    html = merge_queue.render_page("T")
    assert "claude-home 머지 큐가 정지했다" in html
    assert "/merge/resume?repo=claude" in html, "해제가 그 저장소를 지목해야 한다"
    assert "/merge/resume?repo=edge" not in html, \
        "안 선 저장소의 해제 버튼이 뜨면 안 누를 것을 누르게 된다"
    assert "EdgeSquare 머지 큐가 정지했다" not in html


def test_live_merge_request_route_carries_the_repo(live, conn):
    """CLI 가 `repo=` 를 붙여도 **라우트가 안 읽으면** 그대로 버려진다 —
    `bin/merge-request` 쪽 그물은 urlopen 을 스텁해 요청 URL 까지만 재고,
    등록 API 단위 테스트는 라우트를 한 줄도 안 지난다(독립 리뷰 I1 과 같은
    사각). 그 둘을 잇는 문자열이 여기 든다."""
    import urllib.error
    import urllib.parse
    import urllib.request
    iid = tracker.create(conn, "이슈", size="M")
    q = urllib.parse.urlencode({"branch": "i170-live", "green": "pytest 초록",
                                "repo": "claude"})
    req = urllib.request.Request(
        f"{live}/issues/{iid}/merge-request?{q}", data=b"", method="POST",
        headers={"X-Watchdog-Token": "tok"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    assert code == 200
    row = tracker.merge_reqs(conn)[0]
    assert row["repo"] == "claude" and row["base"] == "main", \
        "라우트가 repo 를 안 넘기면 claude-home 브랜치가 edge 행으로 앉는다"


def test_live_merge_request_route_carries_the_mode(live, conn):
    """`mode=` 도 라우트가 넘겨야 한다(이슈 #1539) — 안 넘기면 `--check` 가 조용히 등록이 된다."""
    import urllib.error
    import urllib.parse
    import urllib.request
    iid = tracker.create(conn, "이슈", size="M")

    def _post(mode):
        q = urllib.parse.urlencode({"branch": "i1539-live", "green": "초록", "repo": "claude", "mode": mode})
        req = urllib.request.Request(f"{live}/issues/{iid}/merge-request?{q}", data=b"", method="POST",
                                     headers={"X-Watchdog-Token": "tok"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8")
    code, text = _post("check")
    assert code == 200 and text.startswith("충돌 예측") and tracker.merge_reqs(conn) == []
    assert _post("force")[0] == 400 and tracker.merge_reqs(conn) == []


def test_waiting_card_links_range_diff(conn):
    """spec 1-4 — 머지 **전** 카드에도 무엇을 승인하는지 볼 diff 링크가 있다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "feature", "초록")
    html = merge_queue.render_page("T")
    assert 'href="/git/edge/develop..feature"' in html
    assert gitlog.REV_RE.match("develop..feature"), "gitlog 가 이 rev 문법을 받아야 링크가 산다"


def test_merged_card_has_sha_link_not_range(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    sha = "0123456789abcdef0123456789abcdef01234567"
    tracker.merge_req_mark(conn, rid, "merged", f"{sha} 머지됨")
    html = merge_queue.render_page("T")
    assert "develop..feature" not in html
    assert f'href="/git/edge/{sha}"' in html


def test_range_link_escapes_and_targets_row_repo():
    html = merge_queue._range_link({"state": "failed", "base": "main",
                                    "branch": "i1-x", "repo": "claude"})
    assert 'href="/git/claude/main..i1-x"' in html


def test_card_links_gate_log_only_when_file_exists(conn):
    """spec 4-2 — 로그 파일이 있는 카드마다(초록 포함) 링크. 없으면(이 기능 전의 행·정리로
    지워진 행) 링크도 없다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    assert f"/merge/{rid}/gate" not in merge_queue.render_page("T")
    gatelog.write(rid, "FAILED: 이유\n")
    assert f'href="/merge/{rid}/gate"' in merge_queue.render_page("T")     # 게이트 로그 보기(이슈 #1328 결정 20)


def test_merge_page_auto_refreshes_and_has_no_text_inputs(conn):
    """spec 4-3 — 30초 갱신은 `web/mq.js` 타이머다(판 2 — meta refresh 는 미룰 수 없어 둘째 걸음·되돌리기
    유예를 날린다). 타이머는 글 칸 초점이면 미루지만, `/merge` 엔 텍스트 입력이 없다는 전제는 그대로 잰다 —
    누가 텍스트 입력을 더하면 이 테스트가 먼저 빨개져야 한다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "feature", "초록")
    html = merge_queue.render_page("T")
    assert 'data-mqreload="30"' in html
    assert 'http-equiv="refresh"' not in html
    assert "<textarea" not in html
    assert not re.search(r'<input[^>]*type="(text|search|email|url)"', html)


def test_pushed_or_raced_banner_page_does_not_auto_refresh():
    """?pushed=1·?raced=1 화면이 30초마다 같은 URL 로 돌아오면 배너가 영구 재출현한다."""
    assert 'data-mqreload="30"' in merge_queue.render_page("T")
    for h in (merge_queue.render_page("T", pushed=True), merge_queue.render_page("T", raced=True)):
        assert '<div class="mq" data-mqreload' not in h and 'http-equiv="refresh"' not in h


def test_live_gate_log_route(live, conn):
    """GET /merge/<id>/log — 평문·nosniff 로 파일 그대로. 없는 id 는 404 평문."""
    import urllib.error
    import urllib.request
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    gatelog.write(rid, "BUILD FAILED\n<b>not html</b>\n")
    with urllib.request.urlopen(f"{live}/merge/{rid}/log", timeout=10) as r:
        assert r.status == 200
        assert r.headers["Content-Type"].startswith("text/plain")
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.read().decode() == "BUILD FAILED\n<b>not html</b>\n"
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(f"{live}/merge/{rid + 1}/log", timeout=10)
    assert e.value.code == 404
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(f"{live}/merge/abc/log", timeout=10)
    assert e.value.code == 404


# ── 카드의 이슈 참조 링크(이슈 #715 작업 6) ──────────────────────────────
#
# 「초록」 증적과 detail 은 세션이 손으로 쓴 자유 문장이라 `#N` 이 흔하다 —
# 글자로만 남으면 그 이슈로 가려고 목록을 다시 뒤져야 한다.

def test_card_links_existing_refs_in_green_and_detail(conn):
    own = tracker.create(conn, "이 카드의 이슈", size="M")
    other = tracker.create(conn, "본문이 가리키는 이슈", size="M")
    gone = other + 9999
    rid = tracker.merge_req_create(
        conn, own, "i1-x", f"esq-test 초록 · [#{other}] 확인 · #{gone} 보류")
    tracker.merge_req_mark(conn, rid, "merged",
                           f"cafef00dcafe 머지 — #{other} 후속")
    conn.commit()
    html = merge_queue.render_page("tok", show_all=True)
    assert html.count(f'<a href="/issues/{other}">#{other}</a>') == 2
    assert f"/issues/{gone}" not in html
    assert f"#{gone}" in html


@pytest.mark.parametrize("digits", [19, 5000])
def test_card_with_too_long_number_keeps_other_links(conn, digits):
    """초록 글에 이슈 번호일 수 없는 긴 숫자가 있어도 화면이 뜨고 나머지 링크가 산다(이슈 #20732)."""
    iid = tracker.create(conn, "기준", size="M")
    tracker.merge_req_create(conn, iid, "i1-x", f"초록 #{iid} 와 #{'9' * digits}")
    conn.commit()
    html = merge_queue.render_page("tok", show_all=True)
    assert f'초록 <a href="/issues/{iid}">#{iid}</a> 와 #{"9" * digits}' in html


def test_card_ref_query_runs_once_per_page(conn, monkeypatch):
    iid = tracker.create(conn, "기준", size="M")
    for i in range(3):
        tracker.merge_req_create(conn, iid, f"i1-x{i}", f"초록 #{iid}")
    conn.commit()
    calls = []
    real = tracker.issue_meta_map
    monkeypatch.setattr(tracker, "issue_meta_map",
                        lambda c, ids: (calls.append(1), real(c, ids))[1])
    merge_queue.render_page("tok", show_all=True)
    assert len(calls) == 1


def test_pager_links_first_middle_last():
    """전부 보기 쪽 줄(이슈 #20252) — 첫 쪽은 이전이 흐린 글, 끝 쪽은 다음이 흐린 글, 1쪽 주소는 옛 `?all=1` 그대로."""
    import merge_rows
    first = merge_queue.pager_html(merge_rows.page_span(2595, 1))
    assert 'href="/merge?all=1&page=2" rel="next"' in first and 'rel="prev"' not in first
    assert '<span class="pgl-off">' in first and "1–100" in first and "전체 <span class=\"num\">2,595</span>" in first
    assert 'href="/merge">최근만 보기</a>' in first
    mid = merge_queue.pager_html(merge_rows.page_span(2595, 2))
    assert 'href="/merge?all=1" rel="prev"' in mid and 'href="/merge?all=1&page=3" rel="next"' in mid
    assert "101–200" in mid and "pgl-off" not in mid
    last = merge_queue.pager_html(merge_rows.page_span(2595, 99))
    assert "2,501–2,595" in last and 'href="/merge?all=1&page=25" rel="prev"' in last and 'rel="next"' not in last
    one = merge_queue.pager_html(merge_rows.page_span(3, 1))
    assert "이전" not in one and "다음" not in one and "1–3" in one


def test_show_all_page_renders_only_that_page(conn):
    """전부 보기는 그 쪽 행만 짓는다 — 숨긴 행이 HTML 에 없다(서버에서 자른다)."""
    import merge_rows
    iid = tracker.create(conn, "기준", size="M")
    ids = []
    for i in range(merge_rows.ALL_PAGE + 5):
        rid = tracker.merge_req_create(conn, iid, f"i1-p{i}", "초록")
        tracker.merge_req_mark(conn, rid, "merged", f"{i:012x} 머지")
        conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (f"2026-11-01T00:{i // 60:02d}:{i % 60:02d}", rid))
        ids.append(rid)
    conn.commit()
    p1 = merge_queue.render_page("tok", show_all=True)
    assert f'id="mq{ids[-1]}"' in p1 and f'id="mq{ids[4]}"' not in p1 and f'id="mq{ids[5]}"' in p1
    assert 'href="/merge?all=1&page=2" rel="next"' in p1
    p2 = merge_queue.render_page("tok", show_all=True, page="2")
    assert [f'id="mq{r}"' in p2 for r in ids[:6]] == [True] * 5 + [False]
    assert 'href="/merge?all=1" rel="prev"' in p2 and "101–105" in p2
    assert merge_queue.render_page("tok", show_all=True, page="7").count('class="mq-item"') == \
        p2.count('class="mq-item"'), "범위 밖 쪽은 끝 쪽으로 붙는다"
    at = merge_queue.render_page("tok", show_all=True, at=str(ids[0]))
    assert f'id="mq{ids[0]}"' in at and "101–105" in at, "at= 은 그 행이 든 쪽을 연다"


def _seed_feat_and_fix(conn, n_feat, n_fix):
    iid = tracker.create(conn, "기준", size="M")
    ids = {"feat": [], "fix": []}
    for kind, n in (("feat", n_feat), ("fix", n_fix)):
        for i in range(n):
            rid = tracker.merge_req_create(conn, iid, f"{kind}-{i}", "초록")
            tracker.merge_req_mark(conn, rid, "merged", f"{rid:012x} 머지")
            conn.execute("UPDATE merge_request SET updated=? WHERE id=?",
                         (f"2026-11-01T{rid // 3600:02d}:{rid // 60 % 60:02d}:{rid % 60:02d}", rid))
            ids[kind].append(rid)
    conn.commit()
    return iid, ids


def test_all_view_has_box_total_and_keeps_q_in_pager(conn):
    """전부 보기 칸(이슈 #20485 판단 4·56) — 서버가 q 로 먼저 거르고 쪽을 나눈다, 쪽 줄과 표지가 같은 글을 든다."""
    _, ids = _seed_feat_and_fix(conn, 150, 100)
    html = merge_queue.render_page("tok", show_all=True, q="feat", page=1)
    assert 'data-wd-total="150" data-q="feat"' in html
    assert 'placeholder="이슈 번호·브랜치 필터"' in html and 'data-wd-total-all="250"' in html
    assert 'data-wd-rows data-wd-paged' in html
    assert 'href="/merge?all=1&q=feat&page=2" rel="next"' in html, "다음 쪽 링크가 같은 글을 잇는다"
    assert 'href="/merge">최근만 보기' in html
    assert html.count('class="mq-item"') == 100 and all(f'id="mq{r}"' in html for r in ids["feat"][-100:])
    assert not any(f'id="mq{r}"' in html for r in ids["fix"])
    # 거른 목록 안 행은 속성을 단다 — 화면 거름과 서버 거름이 같은 글을 본다
    assert 'data-title="feat-' in html and f'data-at="{ids["feat"][-1]}"' in html
    # 2쪽도 글을 지킨다
    p2 = merge_queue.render_page("tok", show_all=True, q="feat", page="2")
    assert 'data-wd-total="150" data-q="feat"' in p2 and 'href="/merge?all=1&q=feat" rel="prev"' in p2


def test_all_view_zero_match_keeps_root_marker_and_visible_zero_line(conn):
    _seed_feat_and_fix(conn, 3, 2)
    html = merge_queue.render_page("tok", show_all=True, q="nomatch")
    assert 'data-wd-rows data-wd-paged' in html and 'data-wd-total="0" data-q="nomatch"' in html
    assert "「nomatch」에 맞는 요청이 없다" in html and "맞는 것 0건" in html
    assert 'class="mq-item"' not in html.split('data-sec="done"', 1)[1]


_NASTY_Q = 'a&b "c" 한글'


def _seed_korean(conn, n_hit, n_miss=2):
    r"""브랜치 이름은 영숫자로 시작해 `\w./-` 만 받으니(`tracker._BRANCH_RE`) 한글은 맞는 행에 들 수 있고 `&`·`"`·공백은 못 든다."""
    iid = tracker.create(conn, "기준", size="M")
    for i in range(n_hit + n_miss):
        rid = tracker.merge_req_create(conn, iid, (f"b-한글-{i}" if i < n_hit else f"other-{i}"), "초록")
        tracker.merge_req_mark(conn, rid, "merged", f"{rid:012x} 머지")
    conn.commit()


def test_all_view_escapes_q_with_quote_amp_space_and_korean(conn):
    """칸 글이 속성·링크·0건 줄로 들어가는 자리마다 이스케이프된다(이슈 #20485 Minor 4) — `"`·`&`·공백·한글이 든 글이 속성을 깨거나
    다른 질의 값으로 읽히지 않는다."""
    import html as _h
    import urllib.parse as up
    _seed_korean(conn, 101)
    # 쪽 링크 — 글이 질의값으로 퍼센트 부호화되어 `&`·`"`·공백이 속성·다른 질의를 깨지 않는다
    href = merge_queue.all_href(2, _NASTY_Q)
    assert up.parse_qs(up.urlparse(href).query) == {"all": ["1"], "q": [_NASTY_Q], "page": ["2"]}
    assert href == "/merge?all=1&q=a%26b%20%22c%22%20%ED%95%9C%EA%B8%80&page=2"
    span = {"n": 2, "pages": 3, "total": 250, "start": 100, "end": 200, "all": 300}
    pg = merge_queue.pager_html(span, _NASTY_Q)
    assert _NASTY_Q not in pg and pg.count('href="') == 3 and '"c"' not in pg
    assert 'href="/merge?all=1&q=a%26b%20%22c%22%20%ED%95%9C%EA%B8%80" rel="prev"' in pg
    # 맞는 한글 글 — 표지·칸 값이 그대로 실리고 쪽 링크가 글을 잇는다
    out = merge_queue.render_page("tok", show_all=True, q="한글", page=1)
    assert 'data-wd-total="101" data-q="한글"' in out and 'value="한글"' in out
    assert 'href="/merge?all=1&q=%ED%95%9C%EA%B8%80&page=2" rel="next"' in out
    # 0건 — 맞는 행이 없는 날 글: 표지·칸 값은 속성 이스케이프, 0건 줄은 본문 이스케이프, 날 글이 새지 않는다
    zero = merge_queue.render_page("tok", show_all=True, q='"zz&<b>" 한글')
    esc = _h.escape('"zz&<b>" 한글')
    assert f'data-wd-total="0" data-q="{esc}"' in zero and f'value="{esc}"' in zero
    assert f"「{esc}」에 맞는 요청이 없다" in zero
    sec = zero.split('data-sec="done"', 1)[1]
    assert "zz&<b>" not in zero and "zz&amp;&lt;b&gt;" in sec


def test_merge_route_passes_q_to_the_all_view(conn):
    """`/merge` 라우트(`console.render_target` 의 merge 갈래)가 질의 `q` 를 걷어 전부 보기에 넘긴다 — 앞뒤 공백은 떼고 글자는 그대로."""
    import console
    _seed_korean(conn, 3)
    key = ("/merge", None, True, None)
    code, out = console.render_target(key, console.target_ctx(key), {"all": ["1"], "q": ["  한글  "], "page": ["1"]})
    assert code == 200 and 'data-wd-total="3" data-q="한글"' in out
    code, plain = console.render_target(key, console.target_ctx(key), {"all": ["1"]})
    assert 'data-q=""' in plain and 'data-wd-total="5"' in plain


def test_default_view_has_no_row_root_and_plus_goes_to_all_box(conn):
    _seed_feat_and_fix(conn, 2, 1)
    html = merge_queue.render_page("tok", show_all=False, q="feat")
    assert "data-wd-rows" not in html and 'data-pact="find"' not in html
    assert 'href="/merge?all=1#find"' in html, "폰 ＋ 필터 칸이 전부 보기 쪽 칸으로 간다"
    allp = merge_queue.render_page("tok", show_all=True)
    assert 'data-pact="find"' in allp and "_wdRowFind" in allp


def test_q_then_at_opens_page_of_at(conn):
    _, ids = _seed_feat_and_fix(conn, 150, 100)
    first = ids["feat"][0]       # 가장 옛 feat — 거른 목록 2쪽
    html = merge_queue.render_page("tok", show_all=True, q="feat", at=str(first))
    assert f'id="mq{first}"' in html and "101–150" in html
    # 거른 목록에 없는 at 은 쪽 번호 그대로
    html = merge_queue.render_page("tok", show_all=True, q="feat", at=str(ids["fix"][0]))
    assert "1–100" in html


# ── 화면 입구(이슈 #715·#1119) — 행에서 코드·code-server·관전으로 ────────────────────

@pytest.fixture
def edge_root(tmp_path, monkeypatch):
    """edge 저장소 루트를 임시 디렉터리로 — 관전 판정이 realpath 비교라
    머신의 실제 체크아웃에 안 매이게 한다(test_links 의 `edge` 와 같은 계약)."""
    root = tmp_path / "edge"
    root.mkdir()
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(root))
    return root


def _hold(monkeypatch, branch, *wts):
    """그 브랜치를 워크트리들이 잡고 있는 상태 — 맵과 허용목록을 함께 돌린다.
    conftest 의 `_no_live_worktree_probe` 가 둘 다 빈 값으로 쥐고 있어 **둘 다**
    되돌려야 관전 항목이 선다."""
    monkeypatch.setattr(links, "branch_map_for",
                        lambda repo: {branch: [w.path for w in wts]})
    monkeypatch.setattr(links, "worktree_index",
                        lambda: {w.slug: w for w in wts})


def test_row_links_to_the_change_view(conn):
    """행마다 「코드」 — 커밋·로그 링크 옆에서 무엇이 바뀌는지로 간다. 아이콘은 묶음이 낸 `difference` 다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "i715-work", "초록")
    html = merge_queue.render_page("T")
    assert ('<a href="/code/edge/i715-work/changes?base=develop">'
            '<span class="msr" aria-hidden="true">difference</span> 코드</a>') in html


def test_row_links_to_the_watch_screen_when_one_worktree_holds_it(
        conn, edge_root, monkeypatch):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "i715-work", "초록")
    wt = livediff.WT("i715-work", str(edge_root / ".worktrees" / "i715-work"),
                     str(edge_root), "develop")
    _hold(monkeypatch, "i715-work", wt)
    assert "/live/i715-work" in merge_queue.render_page("T")


def test_row_has_no_watch_link_for_zero_or_two_worktrees(
        conn, edge_root, monkeypatch):
    """대상이 하나로 안 정해지면 안 찍는다 — 양 상태로 잰다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "i715-work", "초록")
    assert "/live/" not in merge_queue.render_page("T")     # 0개(conftest 스텁)
    a = livediff.WT("wa", str(edge_root / ".worktrees" / "wa"),
                    str(edge_root), "develop")
    b = livediff.WT("wb", str(edge_root / ".worktrees" / "wb"),
                    str(edge_root), "develop")
    _hold(monkeypatch, "i715-work", a, b)
    assert "/live/" not in merge_queue.render_page("T")


def test_merged_row_keeps_the_commit_link_and_drops_the_change_view(
        conn, edge_root, monkeypatch):
    """머지된 행의 `base..branch` 는 비어 있다 — `_range_link` 가 같은 이유로
    안 내는 자리다. 남는 입구는 `_detail_parts` 의 머지 커밋 링크다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i715-work", "초록")
    tracker.merge_req_mark(conn, rid, "merged", "a" * 12 + " 머지 완료")
    wt = livediff.WT("i715-work", str(edge_root / ".worktrees" / "i715-work"),
                     str(edge_root), "develop")
    _hold(monkeypatch, "i715-work", wt)
    html = merge_queue.render_page("T")
    assert "/code/edge/i715-work/changes" not in html
    assert f'/git/edge/{"a" * 12}' in html
    # 「코드」는 머지 커밋으로 간다(이슈 #1119, spec 1113 §4.7) — 범위 diff 는 빈 화면이다
    assert (f'<a href="/git/edge/{"a" * 12}"><span class="msr" aria-hidden="true">difference</span>'
            ' 코드</a>') in html
    # **관전은 남는다**: 슬롯이 떠 못 지운 워크트리(이슈 #280)를 보는 자리가
    # 거기다 — 머지됐다고 같이 걷으면 그 상태를 볼 입구가 통째로 사라진다.
    assert "/live/i715-work" in html


def test_card_code_server_row_has_the_edit_icon(conn, edge_root, monkeypatch, code_server_base):
    """카드의 code-server 줄 아이콘은 `open_in_new` 다(spec 1113 §7 판 4, 연필은 본문 편집 몫 — 이슈 #20621) — 아이콘은 묶음(`links.ICON`)이 낸다. 옛 라벨→
    아이콘 표였다면 표에 없는 이 줄은 문서 아이콘(`description`)으로 섰다. 관전은 메뉴와 같은 `remove_red_eye`."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "i715-work", "초록")
    wt = livediff.WT("i715-work", str(edge_root / ".worktrees" / "i715-work"),
                     str(edge_root), "develop")
    _hold(monkeypatch, "i715-work", wt)
    html = merge_queue.render_page("T")
    assert ('<a href="/o/i715-work" target="_blank" rel="noopener">'
            '<span class="msr" aria-hidden="true">open_in_new</span> code-server</a>') in html
    assert ('<a href="/live/i715-work"><span class="msr" aria-hidden="true">remove_red_eye</span>'
            ' 관전</a>') in html
    assert "visibility</span> 관전" not in html


def test_branch_map_is_built_once_per_page(conn, monkeypatch):
    """행마다 부르면 행 수만큼 `git worktree list` 가 뜬다 — 저장소당 한 번이다."""
    calls = []
    monkeypatch.setattr(links, "branch_map_for",
                        lambda repo: (calls.append(repo), {})[1])
    iid = tracker.create(conn, "이슈", size="M")
    for n in range(3):
        tracker.merge_req_create(conn, iid, f"i715-w{n}", "초록")
    merge_queue.render_page("T")
    assert calls == ["edge"]


def test_worktree_listing_runs_once_per_page(conn, edge_root, monkeypatch):
    """허용목록도 **화면 한 장에 한 번**(리뷰 1차 Important). 행마다 풀면
    `git worktree list --porcelain` 이 저장소 수 × 행 수만큼 뜬다 — 실측
    `/merge?all=1` 12행에서 24회였다."""
    listings = []
    wts = {}
    iid = tracker.create(conn, "이슈", size="M")
    for n in range(3):
        branch = f"i715-w{n}"
        tracker.merge_req_create(conn, iid, branch, "초록")
        wts[branch] = livediff.WT(branch, str(edge_root / ".worktrees" / branch),
                                  str(edge_root), "develop")
    monkeypatch.setattr(links, "branch_map_for",
                        lambda repo: {b: [w.path] for b, w in wts.items()})
    # 계수기는 **진짜 git 을 치는 자리**(`livediff.worktrees`)에 건다 — conftest
    # 스텁을 걷어 `worktree_index` 가 그리로 내려가게 한 뒤다.
    monkeypatch.setattr(links, "worktree_index", _REAL_WORKTREE_INDEX)
    monkeypatch.setattr(links.livediff, "worktrees",
                        lambda: (listings.append(1),
                                 {w.slug: w for w in wts.values()})[1])
    html = merge_queue.render_page("T")
    # 세 행 모두 관전 링크가 섰는데도(= 판정이 실제로 돌았는데도) 조회는 한 번이다
    for b in wts:
        assert f"/live/{b}" in html
    assert listings == [1]


def test_register_response_names_the_push_route_per_repo(conn):
    """등록 응답의 push 안내도 저장소 축이다(이슈 #777) — claude-home 은 머지 뒤
    워커가 곧장 민다. 양 상태로 잰다: 한쪽만 재면 문구를 상수로 박아도 통과한다.
    승인 대기 모드도 같은 안내를 해야 한다(응답 갈래가 둘이다)."""
    iid = tracker.create(conn, "이슈", size="M")
    _c, claude = merge_queue.handle_request_api(iid, "i777-note", "초록",
                                                repo="claude")
    _c, edge = merge_queue.handle_request_api(iid, "i777-note", "초록",
                                              repo="edge")
    assert "push 는 머지 뒤 워커가 곧장 origin 으로 한다" in claude
    assert "배치 규칙 그대로" not in claude
    assert "push 는 배치 규칙 그대로다" in edge
    tracker.setting_set(conn, "merge.auto", "0")
    _c, waiting = merge_queue.handle_request_api(iid, "i777-note-2", "초록",
                                                 repo="claude")
    assert "승인 대기 모드다" in waiting
    assert "push 는 머지 뒤 워커가 곧장 origin 으로 한다" in waiting


# ── 머지 안 받음(이슈 #1165 A6) ────────────────────────────────────────

def test_redirect_rejects_merge_request(conn, monkeypatch):
    """등록 행에 「머지 안 받음」 주소가 있으면 등록하지 않고 그 주소를 알려 준다 — 행·알림·로그가 남지 않는다."""
    import repos
    repos.add(conn, "edge", github="o/edge", base="develop")
    repos.set_merge_redirect(conn, "edge", "https://team.example/watchdog")
    iid = tracker.create(conn, "이슈", size="M")
    sent = capture_notes(monkeypatch)
    code, text = merge_queue.handle_request_api(iid, "esq-fix", "esq-test 초록", repo="edge")
    assert code == 409
    assert "이 저장소의 머지는 https://team.example/watchdog 에서 받는다" in text
    assert not tracker.merge_reqs(conn)
    assert not any("[머지 대기]" in e["text"] for e in tracker.logs(conn, iid))
    assert sent == []
    # 다른 저장소는 그대로 받는다.
    assert merge_queue.handle_request_api(iid, "i1-x", "초록", repo="claude")[0] == 200


def test_no_redirect_unchanged(conn):
    """칸이 비어 있으면(등록 행이 있든 없든) 지금과 같이 등록한다."""
    import repos
    iid = tracker.create(conn, "이슈", size="M")
    assert merge_queue.handle_request_api(iid, "a-1", "초록", repo="edge")[0] == 200
    repos.add(conn, "edge", github="o/edge", base="develop")
    assert merge_queue.handle_request_api(iid, "a-2", "초록", repo="edge")[0] == 200
    repos.set_merge_redirect(conn, "edge", "https://team.example/")
    repos.set_merge_redirect(conn, "edge", "")
    assert merge_queue.handle_request_api(iid, "a-3", "초록", repo="edge")[0] == 200
    assert sorted(r["branch"] for r in tracker.merge_reqs(conn)) == ["a-1", "a-2", "a-3"]


# ── 이슈 #1217 마크 1: 실패 알약의 수리 상태 ─────────────────────────────────
#
# 실패하면 수리 세션이 뜨는데 화면은 빨간 「실패」뿐이라 큐가 멈춘 것처럼 읽혔다(큐 1272 — 같은 브랜치가 이미 큐 1280
# 으로 다시 서 있었다). 판정은 `repair_state` 하나이고, 수리 세션은 이름 `merge-{큐 번호}-…`(옛 행은 `subexec-{큐 번호}-…`, 이슈 #1994)
# 로 그 요청에 잇는다.

import datetime as _dt1217  # noqa: E402

import sessguard  # noqa: E402
from helpers import write_session  # noqa: E402

NOW_1217 = _dt1217.datetime(2026, 11, 6, 13, 30, 0)
BG_1217 = "732bcc45"


def _mr(rid, state, branch="b", repo="edge", issue=7, updated="2026-11-06T12:48:38"):
    return {"id": rid, "issue_id": issue, "repo": repo, "branch": branch, "base": "develop", "state": state,
            "detail": "", "green": "초록", "created": "2026-11-06T12:00:00", "updated": updated}


def _rs(rid, bg=BG_1217, issue=7, origin="repair", created="2026-11-06T13:00:00", sid=""):
    return {"id": rid * 10, "issue_id": issue, "tmux": f"subexec-{rid}-i1524-admin-account", "bg_id": bg,
            "claude_sid": sid, "origin": origin, "created": created}


def _live(status, bg=BG_1217, sid="", at=None):
    return {"bg": bg, "sid": sid, "status": status,
            "status_at": int(at.timestamp() * 1000) if at else 0, "pid": 1, "sock": ""}


def test_repair_state_priority_six_branches():
    st = merge_queue.repair_state
    # ① 뒤 요청이 이미 머지됐다 — 해소됨
    rows = [_mr(2, "merged"), _mr(1, "failed")]
    assert st(rows[1], rows) == {"key": "superseded"}
    # ② 같은 (저장소·브랜치·base) 뒤 요청이 큐에 살아 있다 — 산 수리 세션이 있어도 재등록이 앞선다
    for later_state in ("waiting", "approved", "running"):
        rows = [_mr(5, later_state), _mr(1, "failed")]
        assert st(rows[1], rows, [_rs(1)], [_live("busy")], now=NOW_1217) == {"key": "reregistered", "later": 5}
    # 뒤 요청도 실패한 사슬 — 앞 행은 재등록됨(그 일은 뒤 요청이 이어받았다), 뒤 행이 제 수리 상태를 말한다
    rows = [_mr(5, "failed"), _mr(1, "failed")]
    assert st(rows[1], rows, now=NOW_1217) == {"key": "reregistered", "later": 5}
    assert st(rows[0], rows, now=NOW_1217) == {"key": "failed"}
    # 뒤 요청이 취소면, 다른 저장소·다른 base 의 같은 이름이면 재등록이 아니다
    for other in (_mr(5, "canceled"), _mr(5, "approved", repo="claude"),
                  dict(_mr(5, "approved"), base="main")):
        rows = [other, _mr(1, "failed")]
        assert st(rows[1], rows, now=NOW_1217)["key"] == "failed"
    rows = [_mr(1, "failed")]
    # ③ 이 요청의 수리 세션이 산 채로 일한다 — 시작부터 30분
    assert st(rows[0], rows, [_rs(1)], [_live("busy")], now=NOW_1217) == {
        "key": "repairing", "bg": BG_1217, "issue": 7, "mins": 30}
    # sid 로도 잇는다(`live_bound` 규칙) — 등록부 bg 가 달라도
    assert st(rows[0], rows, [_rs(1, sid="S1")], [_live("busy", bg="zzzzzzzz", sid="S1")],
              now=NOW_1217)["key"] == "repairing"
    # ④ 살아 있지만 쉬는 중 — 쉰 지 10분
    idle = _live("idle", at=NOW_1217 - _dt1217.timedelta(minutes=10))
    assert st(rows[0], rows, [_rs(1)], [idle], now=NOW_1217) == {
        "key": "repair_idle", "bg": BG_1217, "issue": 7, "mins": 10}
    # ⑤ 산 세션이 없고 보류 줄이 있다
    assert st(rows[0], rows, [_rs(1)], [], frozenset({1}), now=NOW_1217) == {"key": "repair_held"}
    # 산 세션이 보류보다 앞선다(보류 뒤 재개된 수리 세션이 일하는 중)
    assert st(rows[0], rows, [_rs(1)], [_live("busy")], frozenset({1}), now=NOW_1217)["key"] == "repairing"
    # ⑥ 수리 세션이 끝났는데 다시 등록되지 않았다 — 뜬 적 없는 실패와 갈린다(이슈 #20030)
    assert st(rows[0], rows, [_rs(1)], [], now=NOW_1217) == {"key": "repair_over", "bg": BG_1217, "issue": 7}
    # ⑦ 그 밖 — 수리 세션이 뜬 적 없다
    assert st(rows[0], rows, [], [], now=NOW_1217) == {"key": "failed"}
    # failed 가 아니면 판정이 없다
    assert st(_mr(3, "approved"), [_mr(3, "approved")]) is None


def test_repair_state_matches_only_this_requests_repair_session():
    st = merge_queue.repair_state
    rows = [_mr(1, "failed")]
    live = [_live("busy")]
    # 다른 요청(큐 12 — `subexec-1-` 의 접두가 아니다)·다른 이슈·발사 세션은 이 요청의 수리가 아니다
    for s in (_rs(12), _rs(1, issue=8), _rs(1, origin="launch")):
        assert st(rows[0], rows, [s], live, now=NOW_1217)["key"] == "failed", s
    # 레지스트리를 못 읽었으면(None) ③④를 건너뛴다 — 보류 줄은 그대로 본다
    assert st(rows[0], rows, [_rs(1)], None, now=NOW_1217)["key"] == "failed"
    assert st(rows[0], rows, [_rs(1)], None, frozenset({1}), now=NOW_1217)["key"] == "repair_held"
    # 수리가 둘이면(보류 뒤 다시 띄움) 산 쪽을 본다
    old = _rs(1, bg="deadbeef", created="2026-11-06T12:49:00")
    assert st(rows[0], rows, [_rs(1), old], [_live("busy", bg="deadbeef")], now=NOW_1217)["bg"] == "deadbeef"


def test_repair_state_waiting_for_another_merge():
    """`merge-request --wait` 뒤 — 상대가 큐에 있으면 세션이 죽었어도 머지 기다림, 착지했으면 사람 손(이슈 #20030, 큐 2255)."""
    st = merge_queue.repair_state
    me = _mr(1, "failed")

    def at(target, live, **kw):
        rows = [me, target, *kw.pop("more", [])]
        return st(me, rows, [_rs(1)], live, now=NOW_1217, waits={1: 3}, **kw)
    for live in ([], [_live("idle")]):
        got = at(_mr(3, "approved", branch="other"), live)
        assert (got["key"], got["wait"], got["bg"]) == ("repair_wait", 3, BG_1217)
    assert at(_mr(3, "approved", branch="other"), [_live("busy")])["key"] == "repairing"
    got = at(_mr(3, "merged", branch="other"), [])
    assert (got["key"], got["waited"]) == ("repair_over", (3, "merged"))
    got = at(_mr(3, "merged", branch="other"), [_live("idle")])
    assert (got["key"], got["waited"]) == ("repair_idle", (3, "merged"))
    # 상대가 실패한 뒤 같은 브랜치가 다시 올랐으면 그 요청을 본다(12-07 의 2257 → 2258)
    failed = _mr(3, "failed", branch="other")
    assert at(failed, [], more=[_mr(5, "running", branch="other")])["wait"] == 5
    assert at(failed, [], more=[_mr(5, "merged", branch="other")])["waited"] == (5, "merged")
    assert at(failed, [])["waited"] == (3, "failed")


def test_repair_state_who_acts_now():
    st = merge_queue.repair_state
    rows = [_mr(1, "failed")]
    # 물음을 띄우고 선 세션은 도는 중이 아니다
    ask = dict(_live("waiting", at=NOW_1217 - _dt1217.timedelta(minutes=4)), waiting_for="permission prompt")
    got = st(rows[0], rows, [_rs(1)], [ask], now=NOW_1217)
    assert (got["key"], got["ask"], got["mins"]) == ("repair_idle", "perm", 4)
    # 백그라운드 작업이 도는 세션(`shell`)은 일하는 중이다
    assert st(rows[0], rows, [_rs(1)], [_live("shell")], now=NOW_1217)["key"] == "repairing"
    # 수리 세션이 끝난 뒤 이 이슈에 새로 뜬 세션이 이어받았다 — 앞서 떠 있던 세션은 이어받은 것이 아니다
    nxt = dict(_rs(1, bg="cafecafe", origin="launch", created="2026-11-06T13:20:00"), id=99, tmux="#7 2회")
    got = st(rows[0], rows, [_rs(1), nxt], [_live("busy", bg="cafecafe")], now=NOW_1217)
    assert (got["key"], got["relay"], got["bg"], got["mins"]) == ("repairing", True, "cafecafe", 10)
    old = dict(nxt, created="2026-11-06T12:00:00")
    assert st(rows[0], rows, [_rs(1), old], [_live("busy", bg="cafecafe")], now=NOW_1217)["key"] == "repair_over"
    # 보류는 막고 선 세션을 짚는다
    got = st(rows[0], rows, [old], [_live("busy", bg="cafecafe")], frozenset({1}), now=NOW_1217)
    assert got == {"key": "repair_held", "bg": "cafecafe", "issue": 7}
    # 마지막 활동
    last = {BG_1217: NOW_1217 - _dt1217.timedelta(minutes=3)}
    got = st(rows[0], rows, [_rs(1)], [_live("busy")], now=NOW_1217, last_fn=lambda bg, sid: last.get(bg))
    assert got["last"] == 3
    # 재료를 통째로 못 읽었으면 「뜬 적 없다」고 말하지 않는다
    assert st(rows[0], rows, None, None, now=NOW_1217) == {"key": "failed", "unread": True}
    assert merge_queue.repair_text({"key": "failed", "unread": True}) == "수리 세션 상태를 못 읽음"


def test_superseded_folds_failure_whose_branch_already_landed():
    """이슈 #20405 — 다른 이름의 브랜치에 얹혀 base 에 든 실패(큐 2675: `pan4` 끝이 `p4-3` 머지로 main 에 들었다)는 해소다.
    같은 (저장소·브랜치·base) 뒤 머지가 없어 옛 두 규칙으로는 「머지 실패」로 남았다. 못 재면(None) 접지 않는다."""
    asked = []

    def ask(v):
        def f(r):
            asked.append(r["id"])
            return v
        return f
    rows = [_mr(5, "merged", branch="p4-3"), _mr(4, "failed", branch="pan4"), _mr(2, "merged", branch="a"),
            _mr(1, "failed", branch="a")]
    for verdict, want in ((True, True), (False, False), (None, False)):
        asked.clear()
        sup = merge_queue.superseded_fn(rows, in_base=ask(verdict))
        assert [sup(r) for r in rows] == [False, want, False, True]
        assert merge_queue.is_closed(rows[1], sup) is want
        assert merge_queue._api_row(rows[1], sup)["superseded"] is want
        sup(rows[1])
        assert asked == [4], "git 판정은 옛 규칙으로 안 접힌 실패만, 한 판정 안에서 한 번이다"
    # 화면 갈래는 종전대로 「이미 들어감」 — 해소한 머지 행이 없어 「실패(해소됨)」 행으로 접을 자리가 없다
    sup = merge_queue.superseded_fn(rows, in_base=ask(True))
    assert merge_queue.repair_state(rows[1], rows, now=NOW_1217, superseded=sup, live_rows=[])["key"] == "landed"
    assert merge_queue.repair_state(rows[3], rows, now=NOW_1217, superseded=sup, live_rows=[])["key"] == "superseded"


def test_repair_state_landed_only_when_git_says_so():
    st = merge_queue.repair_state
    rows = [_mr(1, "failed")]
    for verdict, key in ((True, "landed"), (False, "failed"), (None, "failed")):
        assert st(rows[0], rows, now=NOW_1217, in_base=lambda r, v=verdict: v, live_rows=[])["key"] == key


def test_dead_repair_session_waiting_merge_reads_db(conn, monkeypatch):
    """12-07 현장 그대로: 수리 세션이 `--wait` 를 걸고 끝났다 — 상대가 큐에 있는 동안과 착지한 뒤가 다르다."""
    import batch
    import issues
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: False)
    iid = tracker.create(conn, "이슈", size="M")
    other = tracker.create(conn, "앞선 이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i7-fix", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌: 선병합 실패")
    tgt = tracker.merge_req_create(conn, other, "i8-x", "초록")
    tracker.merge_req_mark(conn, tgt, "approved", "자동 처리 대기")
    tracker.add_session(conn, iid, f"merge-{rid}-i7-fix", "", BG_1217, origin="repair")
    tracker.add_event(conn, issues.CONFLICT_WAIT_EV, issue_id=iid, detail=str(tgt))
    tracker.add_issue_tag(conn, iid, batch.WAIT_MERGE_TAG)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    html = merge_queue.render_page("T")
    live = html[html.index('data-sec="live"'):html.index("</section>", html.index('data-sec="live"'))]
    assert f'id="mq{rid}"' in live and f"수리 멈춤 — 큐 {tgt} 머지를 기다린다" in live
    assert f'<a href="/issues/{iid}/talk#s-{BG_1217}">세션 {BG_1217} 대화 보기</a>' in live
    tracker.merge_req_mark(conn, tgt, "merged", "abc1234")
    html = merge_queue.render_page("T")
    needs = html[html.index('data-sec="needs"'):html.index("</section>", html.index('data-sec="needs"'))]
    assert f'id="mq{rid}"' in needs and f"재등록 안 됨 · 기다리던 큐 {tgt} 머지됨" in needs


def test_landed_failure_leaves_needs_and_fragment_never_calls_git(conn, monkeypatch):
    _no_sessions(monkeypatch)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i7-ride", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "게이트 종료코드 1")
    monkeypatch.setattr(merge_queue, "_IN_BASE_MEMO", {})
    calls = []

    def git(path, *a, **k):
        calls.append(a)
        return (0, "") if a[:2] == ("merge-base", "--is-ancestor") else (1, "")
    monkeypatch.setattr(merge_queue, "_git", git)

    def asked():
        return len([a for a in calls if a[:2] == ("merge-base", "--is-ancestor") and a[2] == "i7-ride"])
    # 화면이 아직 안 쟀으면 조각은 모른다 — git 을 치지 않고 손댈 것에 둔다
    frag = merge_queue.live_slot_html(conn, token="T")
    assert asked() == 0 and 'data-sec="needs"' in frag
    html = merge_queue.render_page("T")
    assert asked() == 1 and '<section class="mq-sec" data-sec="needs"' not in html
    card = _card(html, rid)
    assert "이미 들어감" in card and f"/merge/{rid}/retry" not in card and f"/merge/{rid}/dismiss" in card
    # 잰 값은 화면을 다시 열어도, 조각에서도 다시 쓴다
    merge_queue.render_page("T")
    assert 'data-sec="needs"' not in merge_queue.live_slot_html(conn, token="T")
    assert asked() == 1


def _card(html, rid):
    """요청 행 하나(행 머리 + 펼침 몸통) — 이슈 #2413 판 1 부터 카드가 아니라 `.mq-item` 행이다(`helpers.mq_item`)."""
    return mq_item(html, rid)


def test_reregistered_failure_links_the_new_request_and_hides_retry(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i7-fix", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌: 선병합 실패")
    later = tracker.merge_req_create(conn, iid, "i7-fix", "초록 2")
    tracker.merge_req_mark(conn, later, "approved", "자동 처리 대기")
    card = _card(merge_queue.render_page("T"), rid)
    assert '<span class="pill idle">재등록됨</span>' in card
    assert f'<a href="#mq{later}">큐 {later}</a>' in card
    assert f"/merge/{rid}/retry" not in card and f"/merge/{rid}/dismiss" in card
    assert ">실패<" not in card


def test_failure_chain_counts_once_and_front_row_points_at_the_later_one(conn):
    """수리 세션이 다시 등록한 요청도 실패한 사슬(이슈 #1217 리뷰) — 앞 행은 재등록됨(→ 뒤 큐), 실패는 한 건으로 센다."""
    iid = tracker.create(conn, "이슈", size="M")
    first = tracker.merge_req_create(conn, iid, "i7-fix", "초록")
    tracker.merge_req_mark(conn, first, "failed", "충돌: 선병합 실패")
    second = tracker.merge_req_create(conn, iid, "i7-fix", "초록 2")
    tracker.merge_req_mark(conn, second, "failed", "충돌: 선병합 실패")
    html = merge_queue.render_page("T")
    front = _card(html, first)
    assert '<span class="pill idle">재등록됨</span>' in front and f'<a href="#mq{second}">큐 {second}</a>' in front
    assert f"/merge/{first}/retry" not in front
    assert f"/merge/{second}/retry" in _card(html, second)
    # 실패는 한 건으로 선다 — 손댈 것에는 뒤 행만, 앞 행(재등록됨)은 오늘 끝남(이슈 #2413 판단 38, 옛 요약 카드 「실패 1건」)
    needs = html[html.index('data-sec="needs"'):html.index("</section>", html.index('data-sec="needs"'))]
    assert '손댈 것 <span class="n num">1</span>' in needs
    assert f'id="mq{second}"' in needs and f'id="mq{first}"' not in needs
    done = html[html.index('data-sec="done"'):]
    assert f'id="mq{first}"' in done and f"다시 등록 — 큐 {second}" in done


def test_repairing_failure_pill_names_the_live_session(conn, monkeypatch):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i7-fix", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌: 선병합 실패")
    sid = "aaaaaaaa-1111-4222-8333-944455556666"
    tracker.add_session(conn, iid, f"subexec-{rid}-i7-fix", sid, BG_1217, origin="repair")
    monkeypatch.setattr(sessguard, "proc_start", {11: "100"}.get)
    write_session(sessguard.root(), sid, pid=11, status="busy")
    html = merge_queue.render_page("T")
    card = _card(html, rid)
    assert ('<span class="pill warn"><span class="msr spin" aria-hidden="true">progress_activity</span> 수리 중</span>'
            in card), "수리 중 아이콘은 돈다(이슈 #20252)"
    assert re.search(r'수리 세션 [^<]*<a href="/issues/%d/talk#s-%s">세션 %s 대화 보기</a>' % (iid, BG_1217, BG_1217), card)
    live = html[html.index('data-sec="live"'):html.index("</section>", html.index('data-sec="live"'))]
    assert f'id="mq{rid}"' in live and "· 수리 1 ·" in live, "수리 중은 도는 중 · 차례에 선다(이슈 #20030)"
    # 재시도·내리기는 그대로 — 수리 세션이 고쳐 다시 등록하기 전까지 사람이 고를 수 있다
    assert f"/merge/{rid}/retry" in card
    # 쉬면 「수리 멈춤」
    write_session(sessguard.root(), sid, pid=11, status="idle")
    card = _card(merge_queue.render_page("T"), rid)
    assert "수리 멈춤</span>" in card and "수리 세션이 멈춰 답을 기다린다" in card
    # 레지스트리를 못 읽으면 덜 말하는 쪽 — 그냥 「실패」
    monkeypatch.setattr(sessguard, "registry_rows",
                        lambda *a, **k: (_ for _ in ()).throw(sessguard.RegistryError("x")))
    card = _card(merge_queue.render_page("T"), rid)
    assert '<span class="pill bad">실패</span>' in card and "수리 세션 상태를 못 읽음" in card


def test_held_failure_pill_reads_the_held_log_line(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i7-fix", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌: 선병합 실패")
    tracker.add_log(conn, iid, f"[머지 수리 보류] i7-fix (큐 {rid} · 머지 충돌) — 산 세션 있음")
    card = _card(merge_queue.render_page("T"), rid)
    # 막던 세션이 이제 없다 — 보류 글이 그것을 말한다(이슈 #20252, 옛 글은 「산 세션이 있어」였다)
    assert "수리 보류</span>" in card and "수리 발사 보류 — 막던 세션이 끝났다, 다음 점검에 관제소가 띄운다" in card
    # 재개 줄이 뒤에 오면 보류가 풀린다
    tracker.add_log(conn, iid, f"[머지 수리 재개] i7-fix (큐 {rid})")
    card = _card(merge_queue.render_page("T"), rid)
    assert '<span class="pill bad">실패</span>' in card


# ── 이슈 #2413 판 1: 줄 · 손댈 것 · 도는 중 · 차례 자리(옛 맨 위 요약 카드 #1217 마크 2 를 갈음) ──────────

def _approved(conn, iid, branch):
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    tracker.merge_req_mark(conn, rid, "approved", "자동 처리 대기")
    return rid


def _slot_seed(conn):
    iid = tracker.create(conn, "이슈", size="M")
    a, b = _approved(conn, iid, "i7-a"), _approved(conn, iid, "i7-b")
    c = tracker.merge_req_create(conn, iid, "i7-c", "초록")                  # 승인 대기
    return iid, [a, b, c]


def test_live_slot_sections_and_poll(conn, monkeypatch):
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: False)
    iid, _ids = _slot_seed(conn)
    h = merge_queue.live_slot_html(conn, NOW_1217, token="T")
    assert h.startswith('<div class="mp-slot" data-mpk="queue" data-mppoll="30"')
    assert h.index('data-sec="lanes"') < h.index('data-sec="needs"') < h.index('data-sec="live"')
    for key in config.MERGE_REPOS:
        assert f'id="lane-{key}"' in h
    assert '<div class="mq-live" data-mplive>' in h and 'class="mq-stale"' in h
    assert "도는 중 0 · 차례 2 · 시각은 보통 시간으로 셈" in h
    r = tracker.merge_req_create(conn, iid, "i7-d", "초록")
    tracker.merge_req_mark(conn, r, "running", "")
    h = merge_queue.live_slot_html(conn, NOW_1217, token="T")
    assert h.startswith('<div class="mp-slot" data-mpk="queue" data-mppoll="4"')
    assert f'id="mq{r}"' in h and 'data-kind="run"' in h


def test_fragment_rows_carry_empty_bodies_with_keep_keys(conn, monkeypatch):
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: False)
    _iid, ids = _slot_seed(conn)
    h = merge_queue.live_slot_html(conn, NOW_1217, token="T")
    assert 'data-mpbody="1"' not in h and "<form" not in h
    assert h.count('data-mpbody="0"') == len(ids) + len(config.MERGE_REPOS)
    for rid in ids:
        assert h.count(f'data-mpkeep="mq{rid}"') == 1
    # 화면이 몸통을 주면 그 행만 몸통이 선다
    h = merge_queue.live_slot_html(conn, NOW_1217, bodies={f"mq{ids[0]}": "<p>B</p>"})
    assert h.count('data-mpbody="1"><p>B</p>') == 1


def test_fragment_path_does_no_git_or_holiday(conn, monkeypatch):
    import cache
    import merge_band

    def boom(*_a, **_k):
        raise AssertionError("조각 길이 git·휴일·워크트리를 쳤다")
    for mod, name in ((merge_queue, "push_pending"), (merge_queue, "push_window"), (links, "worktree_index"),
                      (tracker, "known_refs"), (merge_queue, "running_push_session")):
        monkeypatch.setattr(mod, name, boom)
    import deploymark
    monkeypatch.setattr(deploymark, "deployed_split", boom)   # 배포 판정 git 도 조각 길에선 안 친다(#2413 리뷰)
    monkeypatch.setattr(merge_queue, "deploy_marks", boom)
    monkeypatch.setattr(cache, "cached_nowait", lambda *_a, **_k: None)   # 캐시가 비었다 — 뒤 수집은 걸지 않는다
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: False)
    iid, _ids = _slot_seed(conn)
    tracker.merge_req_mark(conn, tracker.merge_req_create(conn, iid, "i7-f", "초록"), "failed", "게이트 종료코드 1")
    h = merge_band.render_fragment(["queue"], "T", now=NOW_1217)
    assert "못 읽었다" not in h and 'data-sec="lanes"' in h and 'data-sec="needs"' in h


def test_fragment_reuses_page_deploy_marks(monkeypatch):
    """조각 길은 화면 길이 남긴 배포 판정을 다시 쓰고 git 을 치지 않는다(#2413 리뷰 — 실패는 기억 안 돼 4초마다 git)."""
    calls = []
    monkeypatch.setattr(merge_queue, "deploy_marks", lambda rows, shown: calls.append(1) or {"w": {"pre": 2}})
    monkeypatch.setattr(merge_queue, "_LAST_MARKS", {})
    assert merge_queue._marks_for([], (), peek=True) == {}
    assert merge_queue._marks_for([], (), peek=False) == {"w": {"pre": 2}}
    assert merge_queue._marks_for([], (), peek=True) == {"w": {"pre": 2}}
    assert calls == [1]


def test_live_slot_fragment_timing_on_copy():
    """사본 DB 에서 조각 한 번이 40ms 를 넘지 않는다(계획 「부하」) — `MQ_COPY_DB` 가 있을 때만 잰다."""
    import time as _time
    path = os.environ.get("MQ_COPY_DB")
    if not path:
        pytest.skip("MQ_COPY_DB 없음 — 라이브 사본에서만 잰다")
    c = tracker.connect(path)
    try:
        took = []
        for _ in range(5):
            t0 = _time.perf_counter()
            merge_queue.live_slot_html(c)
            took.append(_time.perf_counter() - t0)
    finally:
        c.close()
    assert sorted(took)[2] < 0.040, took


def test_wait_reason_halted_points_at_the_lane():
    r = _mr(2, "approved")
    text, kick = merge_queue.wait_reason(r, [r], "게이트 red", False, NOW_1217)
    assert text == f"{merge_queue._repo_label('edge')} 큐가 정지해 안 민다 — 정지가 풀려야 돈다(까닭은 그 줄에)"
    assert kick is False


# ── 이슈 #1217 마크 3: 행 목록 감싸개 안 카드의 폭 상한 ───────────────────────

def test_rows_wrapper_children_get_the_column_cap_in_the_desktop_block():
    css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "shell.css"),
               encoding="utf-8").read()
    rule = 'body > [data-rows][style*="display:contents"] > *{max-width:var(--colcap);margin-left:auto;margin-right:auto;}'
    assert css.count(rule) == 1
    # 같은 데스크톱 블록 — 직계 상한 규칙과 `/code` 예외 규칙 사이
    cap = css.index("body > *:not(nav):not(aside)")
    code = css.index("body:has(.coderail) > *")
    assert cap < css.index(rule) < code
    # 머지 큐는 이슈 #2413 판 1 부터 이 감싸개를 안 쓴다(절마다 `.mq-list[data-rows]`) — 셸 규칙은 알림·계획 몫이다


_LEDGER_BODY = ("본문\n\n<!-- 이정표:시작 -->\n### 판 1/2 — 글\n상태: 진행\n\n"
                "### 판 2/2 — 검사\n<!-- 이정표:끝 -->\n")


_LAST_PAN_BODY = "본문\n\n<!-- 이정표:시작 -->\n### 판 1/1 — 하나\n상태: 진행\n<!-- 이정표:끝 -->\n"


@pytest.mark.parametrize("body", [_LEDGER_BODY, _LAST_PAN_BODY], ids=["middle-pan", "last-pan"])
def test_register_tail_on_ledger_issue_says_followup_not_close(conn, body):
    """판 장부 이슈의 등록 꼬리는 이 회차에 닫으라 하지 않는다(이슈 #2006) — 판의 끝남은 착지 때 적혀서,
    마지막 판이라도 등록 직후 닫으면 닫기 게이트가 409 다(리뷰 I1 실측). 남은 판이든 마지막 판이든
    `issue-followup --wait-merge` 로 같은 이슈의 다음 회차에 넘긴다(session-report ⑥ 박스 1)."""
    iid = tracker.create(conn, "장부", size="M", body=body)
    code, text = merge_queue.handle_request_api(iid, "b-ledger", "초록", pan="1")
    assert code == 200, text
    assert "판 장부 이슈라 이 회차는 닫지 않는다" in text
    assert f"issue-followup {iid} " in text and "--wait-merge" in text
    assert "issue-close" not in text and "닫은 뒤 세션을 정리하라" not in text
    assert "diff-report" in text and "session-report" in text
    assert "워크트리를 지운다" in text


def test_register_tail_on_scope_only_issue_offers_both_ways(conn):
    """판 장부 없이 합격선만 있는 이슈도 같은 이슈 트랙이다(`issues.same_issue_track`, 리뷰 I2) — 옛 꼬리대로
    `issue-followup --wait-merge` 뒤에 `issue-close --end 인계` 하면 이어 둔 트랙이 조용히 끝났다. 그래서 꼬리는
    「합격선을 다 닫았으면 닫고, 남았으면 같은 이슈로 넘기고 닫지 마라」를 함께 말한다."""
    iid = tracker.create(conn, "합격선", size="M", body=issues.apply_scope("본문", "A 를 한다\n- 밖: B"))
    code, text = merge_queue.handle_request_api(iid, "b-scope", "초록")
    assert code == 200, text
    assert "합격선 이슈다" in text
    assert f"issue-followup {iid} " in text and "--wait-merge" in text
    assert "그때는 닫지 마라" in text and "issue-close" in text and "--keep-session" in text
    assert "이 등록 뒤에 후속을 붙였으면 인계" not in text


def test_register_tail_on_scoped_fragment_keeps_plain_tail(conn):
    """조각은 합격선을 달고 뜨는 것이 정상 모양인데(`coord-launch`) `issue-followup` 이 갈래 가리지 않고 409 다
    (#863). 그래서 조각과 조정 이슈는 같은 이슈 잇기를 권하지 않고 보통 꼬리를 받는다(리뷰 I2 의 반대 방향 회귀)."""
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    scoped = issues.apply_scope("본문", "A 를 한다\n- 밖: B")
    frag = tracker.create(conn, "조각", body=scoped, size="S", parent_id=cid)
    for target in (frag, cid):
        if target == cid:
            tracker.update(conn, cid, body=scoped)
        code, text = merge_queue.handle_request_api(target, f"b-coord-{target}", "초록")
        assert code == 200, text
        assert "issue-followup" not in text, target
        assert "이 등록 뒤에 후속을 붙였으면 인계" in text, target


def test_register_tail_on_plain_issue_names_keep_session_and_worktree_removal(conn):
    """보통 이슈 꼬리는 닫기를 시키되 두 가지를 더 말한다(이슈 #2006) — issue-close 가 부른 세션을 정리하니
    본업이 남은 세션은 `--keep-session`(메모리 #1366 실측), 워커가 워크트리를 지우고 백업이 git 무시 파일을
    안 담으니 등록 뒤 그 워크트리에서 빌드하지 말 것(#123·#841 실측)."""
    iid = tracker.create(conn, "보통", size="M")
    code, text = merge_queue.handle_request_api(iid, "b-plain", "초록")
    assert code == 200, text
    assert "--keep-session" in text
    assert "워크트리를 지운다" in text and "git 무시 파일" in text
    assert "판 장부 이슈라" not in text


def test_register_tail_on_a_plain_chat_has_no_report_or_close_and_says_where_the_result_lands(conn):
    """일반 대화(이슈 #20544)는 이슈가 아니다 — 등록 꼬리가 리포트도 닫기도 시키지 않고, 머지 결과가 이 대화에 선다고 말한다.
    합격선이 든 글을 붙여 넣은 대화여도 같다(이슈 갈래 판정을 지나지 않는다). 워크트리 삭제 경고는 그대로 싣는다."""
    cid = tracker.create(conn, "배포 얘기", kind="chat", body=issues.apply_scope("본문", "A 를 한다\n- 밖: B"))
    code, text = merge_queue.handle_request_api(cid, "b-chat", "초록")
    assert code == 200, text
    assert "머지 결과는 이 대화에 선다" in text
    for word in ("issue-report", "issue-close", "issue-followup", "diff-report", "session-report", "리포트"):
        assert word not in text, word
    assert "워크트리를 지운다" in text and "[머지 완료] 를 기다리지 마라" in text


# ── 배포 표(이슈 #2298) — 머지 카드 알약 · 상태 카드 행 · 머리 부제 ────────────────────────

import json as _json  # noqa: E402

import deploymark  # noqa: E402


@pytest.fixture
def deployed(tmp_path, monkeypatch):
    """claude 저장소를 임시 git 저장소(main 에 c1 → c2 → c3)로, 배포 자리를 임시 디렉터리로 돌린다.
    `write(sha, dirty=)` 가 배포 표를 쓴다 — 쓰지 않으면 표가 없는 상태다."""
    deploymark.reset_for_tests()
    r = tmp_path / "claude-repo"
    r.mkdir()
    _sh(r, "init", "-b", "main")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    shas = []
    for i in range(3):
        (r / "f.txt").write_text(f"{i}\n")
        _sh(r, "add", ".")
        _sh(r, "commit", "-m", f"c{i + 1}")
        shas.append(_sh(r, "rev-parse", "HEAD"))
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(r))
    dst = tmp_path / "deploy"
    dst.mkdir()
    monkeypatch.setattr(config, "DEPLOY_DIR", str(dst))

    def write(sha, dirty=False, at="2026-12-03T14:20:05+09:00"):
        (dst / "DEPLOYED_FROM").write_text(_json.dumps({"sha": sha, "at": at, "dirty": dirty}), encoding="utf-8")

    yield shas, write, dst
    deploymark.reset_for_tests()


def _merged(conn, repo, sha, branch):
    iid = tracker.create(conn, f"이슈 {branch}", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo=repo,
                                   base="main" if repo == "claude" else None)
    tracker.merge_req_mark(conn, rid, "merged", f"{sha[:9]} 머지됨")
    return rid, iid


def _head_of(html, branch):
    """그 브랜치 카드의 머리(card-head) — 알약은 여기에만 선다."""
    i = html.index(f'<span class="card-title">{branch} 를 ')
    return html[i:html.index("</div>", i)]


def _deploy_srow(html):
    """배포 행 — 이슈 #2413 판 1 부터 배포 저장소(claude) 줄 행의 펼침 몸통 안에 산다(상태 카드·머리 부제는 걷었다)."""
    lane = mq_item(html, "lane-claude")
    assert html.count('data-role="deploy"') == lane.count('data-role="deploy"') == 1
    i = lane.index('data-role="deploy"')
    return lane[lane.rindex("<div", 0, i):lane.index("</div>", i)]


def _no_sub(html):
    """머리 부제는 없다(판단 2) — 배포 수는 줄 행 「내보내기」 칸과 펼침의 배포 행이 말한다."""
    return '<p class="sub">' not in html


def test_deploy_pills_on_claude_cards_and_status_row(conn, deployed):
    (c1, c2, c3), write, _dst = deployed
    r1, i1 = _merged(conn, "claude", c1, "cl-one")
    r2, i2 = _merged(conn, "claude", c2, "cl-two")
    r3, _i3 = _merged(conn, "claude", c3, "cl-three")
    write(c2)
    html = merge_queue.render_page("T")
    for b in ("cl-one", "cl-two"):
        head = _head_of(html, b)
        assert "배포됨" in head and "배포 전" not in head, head
    head3 = _head_of(html, "cl-three")
    assert "배포 전" in head3 and "배포됨" not in head3
    row = _deploy_srow(html)
    assert 'data-repo="claude"' in row
    text = re.sub(r"<[^>]+>", "", row)
    assert f"claude-home 배포 — 큐 {r2}(#{i2}) 까지" in text, text
    assert "배포 전 1건" in text and "최신" not in text and "커밋 안 된 변경" not in text
    assert "deploy-console" in row                       # 손 배포 명령은 툴팁
    assert f"/issues/{i2}" in row
    assert _no_sub(html)
    lane = mq_item(html, "lane-claude")
    assert "배포 전 1건" in re.sub(r"<[^>]+>", "", lane[:lane.index("</button>")]), "줄 행 「내보내기」 칸"
    # 양 상태: 표가 c3 으로 오면 셋 다 배포됨 · 「최신」 · 부제에 배포 전 없음
    write(c3)
    html = merge_queue.render_page("T")
    assert all("배포됨" in _head_of(html, b) for b in ("cl-one", "cl-two", "cl-three"))
    text = re.sub(r"<[^>]+>", "", _deploy_srow(html))
    assert f"큐 {r3}(" in text and "최신" in text and "배포 전" not in text
    lane = mq_item(html, "lane-claude")
    assert "배포 최신" in lane[:lane.index("</button>")]


def test_deploy_status_row_shows_time_and_dirty(conn, deployed):
    (c1, _c2, _c3), write, _dst = deployed
    _merged(conn, "claude", c1, "cl-one")
    write(c1, dirty=True, at="2026-12-03T14:20:05")
    text = re.sub(r"<[^>]+>", "", _deploy_srow(merge_queue.render_page("T")))
    assert "12-03 14:20" in text and "커밋 안 된 변경 포함" in text


def test_deploy_row_name_opens_the_update_screen(conn, deployed, monkeypatch):
    """관제소가 든 저장소의 배포 줄은 이름이 업데이트 화면으로 잇는다(이슈 #20310) — 표가 없어도, 남의 저장소 배포 줄은 잇지 않는다."""
    (c1, _c2, _c3), write, dst = deployed
    _merged(conn, "claude", c1, "cl-one")
    link = '<a href="/update" title="이 관제소의 버전 — 업데이트 화면">claude-home 배포</a>'
    assert link in _deploy_srow(merge_queue.render_page("T"))                    # 표가 없어도(「배포 기록 없음」)
    write(c1)
    row = _deploy_srow(merge_queue.render_page("T"))
    assert link in row and "최신" in re.sub(r"<[^>]+>", "", row)
    monkeypatch.setattr(config, "SELF_REPO", ("edge", ""))
    row = _deploy_srow(merge_queue.render_page("T"))
    assert "/update" not in row and "<b>claude-home 배포</b>" in row


def test_no_deploy_pill_on_edgesquare_cards(conn, deployed):
    """배포는 배포하는 저장소(`deploy_spec`)만 — EdgeSquare 카드엔 같은 sha 라도 알약이 없고 상태 행도 없다."""
    (c1, c2, _c3), write, _dst = deployed
    _merged(conn, "edge", c1, "edge-one")
    _merged(conn, "claude", c1, "cl-one")
    write(c2)
    html = merge_queue.render_page("T")
    head = _head_of(html, "edge-one")
    assert "배포됨" not in head and "배포 전" not in head
    assert "배포됨" in _head_of(html, "cl-one")
    assert html.count('data-role="deploy"') == 1 and 'data-repo="edge" data-role="deploy"' not in html


@pytest.mark.parametrize("how", ["missing", "broken", "foreign"])
def test_no_record_draws_no_pills(conn, deployed, how):
    """표가 없다 · 깨졌다 — 「배포 기록 없음」. 표는 있는데 그 sha 가 이 저장소에 없다 — 「못 쟀다」(기록 없음은 거짓이다).
    어느 쪽이든 알약 없이 한 줄이고 부제엔 아무것도 안 붙는다."""
    (c1, _c2, _c3), write, dst = deployed
    _merged(conn, "claude", c1, "cl-one")
    if how == "broken":
        (dst / "DEPLOYED_FROM").write_text("{not json", encoding="utf-8")
    elif how == "foreign":
        write("dead" * 10)
    html = merge_queue.render_page("T")
    head = _head_of(html, "cl-one")
    assert "배포됨" not in head and "배포 전" not in head
    row = _deploy_srow(html)
    want, other = ((merge_queue.DEPLOY_ERR_TEXT, merge_queue.DEPLOY_NONE_TEXT) if how == "foreign"
                   else (merge_queue.DEPLOY_NONE_TEXT, merge_queue.DEPLOY_ERR_TEXT))
    assert want in row and other not in row and 'class="pill' not in row
    assert _no_sub(html)


def test_foreign_mark_with_no_judgeable_merge_is_not_latest(conn, deployed):
    """판정할 머지가 하나도 없고(저장소에 없는 sha 뿐) 표 sha 도 이 저장소에 없다 — 빈 판정을 「최신」으로 그리면 안 된다."""
    (_c1, _c2, _c3), write, _dst = deployed
    _merged(conn, "claude", "beef" * 10, "cl-ghost")
    write("dead" * 10)
    html = merge_queue.render_page("T")
    row = _deploy_srow(html)
    assert "최신" not in row and merge_queue.DEPLOY_ERR_TEXT in row
    assert _no_sub(html)


def test_transient_judging_failure_does_not_stick(conn, deployed, monkeypatch):
    """git 이 한 번 시한을 넘겨도 그 실패가 기억되지 않는다 — 다음 갱신은 판정을 그린다."""
    (c1, c2, _c3), write, _dst = deployed
    _merged(conn, "claude", c1, "cl-one")
    write(c2)
    real = deploymark._git
    fail = {"left": 1}

    def flaky(*a, **kw):
        if fail["left"]:
            fail["left"] -= 1
            raise subprocess.TimeoutExpired("git", 10)
        return real(*a, **kw)
    monkeypatch.setattr(deploymark, "_git", flaky)
    assert merge_queue.DEPLOY_ERR_TEXT in _deploy_srow(merge_queue.render_page("T"))
    html = merge_queue.render_page("T")
    assert "배포됨" in _head_of(html, "cl-one") and "최신" in _deploy_srow(html)


def test_status_row_counts_undeployed_merge_outside_shown_cards(conn, deployed):
    """상태 행의 k·N 은 그리는 카드만이 아니라 그 저장소의 최근 머지(`DEPLOY_PROBE`)로 잰다 — 다른 저장소의 종결 카드가
    `CLOSED_SHOWN` 장을 채워 claude 카드가 화면 밖으로 밀려도 「배포 전」은 세어진다."""
    (c1, c2, c3), write, _dst = deployed
    r1, i1 = _merged(conn, "claude", c1, "cl-one")
    _merged(conn, "claude", c3, "cl-three")
    for n in range(merge_queue.CLOSED_SHOWN):
        _merged(conn, "edge", f"{n:040x}", f"edge-{n}")
    write(c2)
    html = merge_queue.render_page("T")
    assert "cl-three" not in html and "cl-one" not in html          # 둘 다 화면 밖이다
    text = re.sub(r"<[^>]+>", "", _deploy_srow(html))
    assert f"큐 {r1}(#{i1}) 까지" in text and "배포 전 1건" in text and "최신" not in text, text
    assert _no_sub(html)


def test_unknown_merge_sha_gets_no_pill_but_others_do(conn, deployed):
    """저장소에 없는 머지 sha 하나가 rev-list 를 통째로 죽여 나머지 판정까지 지우면 안 된다."""
    (c1, c2, _c3), write, _dst = deployed
    _merged(conn, "claude", "dead" * 10, "cl-ghost")
    _merged(conn, "claude", c1, "cl-one")
    write(c2)
    html = merge_queue.render_page("T")
    ghost = _head_of(html, "cl-ghost")
    assert "배포됨" not in ghost and "배포 전" not in ghost
    assert "배포됨" in _head_of(html, "cl-one")


def test_deploy_judgment_runs_git_once_per_key(conn, deployed, monkeypatch):
    """30초 자동 갱신이 같은 판정으로 git 을 다시 띄우지 않는다 — 같은 표·같은 sha 묶음이면 기억한 답."""
    (c1, c2, _c3), write, _dst = deployed
    _merged(conn, "claude", c1, "cl-one")
    write(c2)
    calls = []
    real = deploymark._git
    monkeypatch.setattr(deploymark, "_git", lambda *a, **kw: calls.append(a[1]) or real(*a, **kw))
    merge_queue.render_page("T")
    n = len(calls)
    assert n == 2
    merge_queue.render_page("T")
    assert len(calls) == n


def test_worker_lanes_only_counts_explicit_repo(tmp_path):
    """명시 `--repo <키>` 워커만 줄을 쥔다(이슈 #2413) — `--repo` 없는 옛 꼴·다른 프로그램은 안 센다."""
    root = tmp_path / "p"
    for pid, argv in (("11", b"python3\0/x/merge_worker.py\0--drain\0--repo\0edge\0"),
                      ("12", b"python3\0/x/merge_worker.py\0--tick\0"),
                      ("13", b"python3\0/x/other.py\0--drain\0--repo\0claude\0")):
        (root / pid).mkdir(parents=True)
        (root / pid / "cmdline").write_bytes(argv)
    (root / "self").mkdir()
    assert merge_queue.worker_lanes(str(root)) == {"edge"}
    assert merge_queue.worker_lanes(str(tmp_path / "없음")) is None


# ── 이슈 #2413 판 1: /merge 뼈대 — 줄 → 손댈 것 → 도는 중·차례 → 오늘 끝남 → 접힌 줄 ───────────────────

def _page_seed(conn):
    """도는 1(claude) · 자동 차례 1(edge) · 실패(수리 없음) 1 · 오늘 머지 1."""
    iid = tracker.create(conn, "뼈대 이슈", size="M")
    run = tracker.merge_req_create(conn, iid, "i9-run", "초록", repo="claude", base="main")
    tracker.merge_req_mark(conn, run, "running", "")
    q = tracker.merge_req_create(conn, iid, "i9-q", "초록")
    tracker.merge_req_mark(conn, q, "approved", "자동 처리 대기")
    f = tracker.merge_req_create(conn, iid, "i9-f", "초록")
    tracker.merge_req_mark(conn, f, "failed", "게이트 종료코드 1")
    m = tracker.merge_req_create(conn, iid, "i9-m", "초록")
    tracker.merge_req_mark(conn, m, "merged", "abc1234 머지됨")
    return {"run": run, "q": q, "f": f, "m": m}


def _no_sessions(monkeypatch):
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])


def test_page_order_and_no_subtitle(conn, monkeypatch):
    import ui
    _no_sessions(monkeypatch)
    _page_seed(conn)
    html = merge_queue.render_page("T")
    order = [html.index(k) for k in ('data-sec="lanes"', 'data-sec="needs"', 'data-sec="live"', 'data-sec="done"',
                                      'data-fold="auto"', 'data-fold="help"')]
    assert order == sorted(order)
    assert '<p class="sub">' not in html and 'class="card mq-sum"' not in html
    assert "머지 큐가 정지했다" not in html
    assert html.count(ui.MERGE_BAND_JS) == 1 and html.count(ui.MQ_JS) == 1 and ui.MQ_CSS in html
    assert 'http-equiv="refresh"' not in html and 'data-mqreload="30"' in html
    assert '<div class="mq" data-mqreload="30"><div class="mq-grid"><div class="mq-col">' in html
    assert html.count('<aside class="mq-panel" id="mq-panel"') == 1
    assert html.index(ui.SWIPE_JS) < html.index(ui.MQ_JS)


def test_page_rows_have_bodies_and_keep_existing_controls(conn, monkeypatch):
    _no_sessions(monkeypatch)
    ids = _page_seed(conn)
    html = merge_queue.render_page("T")
    fail = mq_item(html, ids["f"])
    assert 'data-mpbody="1"' in fail and f'action="/merge/{ids["f"]}/retry"' in fail
    assert "이미 다른 요청으로 머지됐다면 빈 머지 커밋이" in fail
    assert f'action="/merge/{ids["q"]}/cancel"' in mq_item(html, ids["q"])
    lane = mq_item(html, "lane-edge")
    assert 'action="/merge/push"' in lane and 'name="repo" value="edge"' in lane
    # 워커가 없으면 「지금 처리」가 자동 차례 몸통과 그 줄 몸통에 선다 — 화면 토큰을 싣고(옛 조각 몫)
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: False)
    html = merge_queue.render_page("TOK")
    for part in (mq_item(html, ids["q"]), mq_item(html, "lane-edge")):
        assert f'action="/merge/{ids["q"]}/kick"' in part and 'name="token" value="TOK"' in part
    # 행 머리(단추) 안에는 단추·링크·폼이 없다
    heads = re.findall(r'<button type="button" class="mq-row[^"]*"[^>]*>(.*?)</button>', html, re.S)
    assert heads
    for summ in heads:
        assert "<a" not in summ and "<button" not in summ and "<form" not in summ


def test_halted_lane_body_has_the_banner_and_resume(conn, monkeypatch):
    _no_sessions(monkeypatch)
    _page_seed(conn)
    tracker.setting_set(conn, merge_worker.halt_key("edge"), "게이트 red — 큐 1")
    html = merge_queue.render_page("T")
    lane = mq_item(html, "lane-edge")
    assert 'data-kind="halt"' in lane and 'class="mq-item mq-lane halt" id="lane-edge"' in html
    assert f"{merge_queue._repo_label('edge')} 머지 큐가 정지했다 — 아무것도 안 밀고 있다" in lane
    assert 'action="/merge/resume?repo=edge"' in lane
    assert html.count("/merge/resume?repo=") == 1
    assert "/merge/resume" not in mq_item(html, "lane-claude")


def test_folded_failure_keeps_its_dismiss_in_the_merge_body(conn, monkeypatch):
    _no_sessions(monkeypatch)
    iid = tracker.create(conn, "묶음", size="M")
    f = tracker.merge_req_create(conn, iid, "i9-x", "초록")
    tracker.merge_req_mark(conn, f, "failed", "게이트 종료코드 1")
    m = tracker.merge_req_create(conn, iid, "i9-x", "초록 2")
    tracker.merge_req_mark(conn, m, "merged", "abc1234 머지됨")
    html = merge_queue.render_page("T")
    assert f'id="mq{f}"' not in html
    body = mq_item(html, m)
    assert f"앞선 실패 — 큐 {f}" in body and f'action="/merge/{f}/dismiss"' in body
    assert f"/merge/{f}/retry" not in body
    assert "실패 1번 뒤(" in body[:body.index("</button>")]
    html = merge_queue.render_page("T", show_all=True)
    assert f'id="mq{f}"' in html and f"해소됨 — 큐 {m} 머지" in mq_item(html, f)
    assert "실패(해소됨)" in mq_item(html, f)


def test_empty_queue_has_lanes_and_one_line(conn):
    html = merge_queue.render_page("T")
    for key in config.MERGE_REPOS:
        assert f'id="lane-{key}"' in html
    assert "머지 요청이 없다 — 워크트리 세션이" in html
    assert "data-rows" not in html.split('<div class="mq"', 1)[1].split("<script>", 1)[0]


def test_done_more_and_all_links(conn, monkeypatch):
    _no_sessions(monkeypatch)
    iid = tracker.create(conn, "많은 머지", size="M")
    for n in range(17):
        r = tracker.merge_req_create(conn, iid, f"i9-m{n}", "초록")
        tracker.merge_req_mark(conn, r, "merged", f"{n:07x} 머지됨")
    html = merge_queue.render_page("T")
    assert "오늘 2건 더 · 전부 보기(17건)" in html and 'href="/merge?all=1"' in html
    done = html[html.index('data-sec="done"'):]
    assert done.count('class="mq-item"') == merge_queue.CLOSED_SHOWN
    html = merge_queue.render_page("T", show_all=True)
    assert "최근만 보기" in html and 'href="/merge"' in html
    assert html[html.index('data-sec="done"'):].count('class="mq-item"') == 17


def test_done_all_link_when_nothing_is_cut(conn, monkeypatch):
    _no_sessions(monkeypatch)
    iid = tracker.create(conn, "적은 머지", size="M")
    for n in range(3):
        r = tracker.merge_req_create(conn, iid, f"i9-s{n}", "초록")
        tracker.merge_req_mark(conn, r, "merged", f"{n:07x} 머지됨")
    html = merge_queue.render_page("T")
    assert "전부 보기(3건)" in html and "건 더 · " not in html


def test_mq_js_panel_sheet_and_reload_wiring():
    """판·시트·주소 조각·j/k·30초 갱신 타이머의 연결(판 2 Task 5 — 글자 그물, 실제 동작은 점검기 ⑯~㉛)."""
    import ui
    js = ui.MQ_JS
    for needle in ("esqSheet.open", "esqSheet.swap", "replaceState", "'focusin'", "'mp:swapped'", "MutationObserver",
                   "data-mqreload", "mq-side", 'a[href$="/gate"]', "window.esqMq", "(max-width:1179px) and (pointer:coarse)",
                   "window._mq", "hashchange", "popstate", "location.reload()"):
        assert needle in js, needle
    assert "details.mq-det" not in js and "_mpCarry" not in js


# ── 판 2: 확인 둘째 걸음 · 되돌리기 표지 ─────────────────────────────────────────

def test_confirm_steps_replace_browser_confirm(conn, monkeypatch):
    _no_sessions(monkeypatch)
    iid = tracker.create(conn, "이슈", size="M")
    w = tracker.merge_req_create(conn, iid, "feature", "초록")
    conn.execute("UPDATE merge_request SET state='waiting' WHERE id=?", (w,))
    conn.commit()
    f = tracker.merge_req_create(conn, iid, "fixit", "초록")
    tracker.merge_req_mark(conn, f, "failed", "게이트 종료코드 1")
    html = merge_queue.render_page("T")
    assert "return confirm(" not in html and "onsubmit" not in html
    ap = html.split(f'action="/merge/{w}/approve"')[1].split("</form>")[0]
    assert ap.startswith(' method="post" data-mqcf>')
    assert 'data-mqcf-go><span class="msr" aria-hidden="true">check</span> 승인</button>' in ap
    assert 'class="mq-cf-box" role="group" aria-label="확인" hidden' in ap
    assert 'class="mq-cf-t">feature 을 큐에 올린다. 승인하면 워커가 순서대로 민다. 승인할까?</p>' in ap
    assert "check</span> 승인 확인</button>" in ap and "data-mqcf-stop>그만</button>" in ap
    rt = html.split(f'action="/merge/{f}/retry"')[1].split("</form>")[0]
    assert rt.startswith(' method="post" data-mqcf>') and 'class="mq-cf-box"' in rt
    assert "이미 다른 요청으로 머지됐다면 빈 머지 커밋이" in rt and "재시도 확인</button>" in rt


def test_dismiss_carries_undo_and_the_form_token(conn, monkeypatch):
    _no_sessions(monkeypatch)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "solo", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "게이트 종료코드 1")
    f = tracker.merge_req_create(conn, iid, "i9-x", "초록")
    tracker.merge_req_mark(conn, f, "failed", "게이트 종료코드 1")
    m = tracker.merge_req_create(conn, iid, "i9-x", "초록 2")
    tracker.merge_req_mark(conn, m, "merged", "abc1234 머지됨")
    html = merge_queue.render_page("T")
    for x in (rid, f):
        form = re.search(rf'<form action="/merge/{x}/dismiss"[^>]*>.*?</form>', html, re.S).group(0)
        assert f'data-mqundo="큐 {x} 를 내렸다"' in form
        assert f'data-mqundo-sent="큐 {x} 를 내렸다 — 이미 보냈다"' in form
        assert 'name="token" value="T"' in form and "data-mqcf" not in form
    assert f'action="/merge/{f}/dismiss"' in mq_item(html, m)


def _halt_seed(conn, with_repair=True):
    iid = tracker.create(conn, "정지 건 이슈", size="M")
    red = tracker.merge_req_create(conn, iid, "i1-red", "초록")
    tracker.merge_req_mark(conn, red, "failed", "게이트 red")
    tracker.setting_set(conn, merge_worker.halt_key("edge"), "게이트 red — 큐 1")
    tracker.setting_set(conn, merge_worker.halt_meta_key("edge"),
                        _json.dumps({"issue": iid, "row": red, "branch": "i1-red", "reds": 1}))
    other = tracker.create(conn, "다른 이슈", size="M")
    q = tracker.merge_req_create(conn, other, "i2-q", "초록")
    tracker.merge_req_mark(conn, q, "approved", "자동 처리 대기")
    rep = None
    if with_repair:
        rep = tracker.merge_req_create(conn, iid, "i1-fix", "초록")
        tracker.merge_req_mark(conn, rep, "approved", "자동 처리 대기")
    return rep


def test_halt_card_waits_for_repair_or_offers_the_main_button(conn, monkeypatch):
    _no_sessions(monkeypatch)
    rep = _halt_seed(conn)
    lane = mq_item(merge_queue.render_page("T"), "lane-edge")
    assert f"보통은 기다린다 — 수리(큐 {rep})" in lane
    assert 'class="btn sm ghost" data-mqcf-go' in lane
    assert (f"수리(큐 {rep})가 아직 돈다. 지금 풀면 EdgeSquare 줄의 뒤 차례 2건이 돈다 — 원인을 봤을 때만 푼다."
            in lane)
    assert 'action="/merge/resume?repo=edge"' in lane


def test_halt_card_without_repair_offers_the_main_button(conn, monkeypatch):
    _no_sessions(monkeypatch)
    _halt_seed(conn, with_repair=False)
    lane = mq_item(merge_queue.render_page("T"), "lane-edge")
    assert "보통은 기다린다" not in lane
    assert 'class="btn sm" data-mqcf-go' in lane
    assert "EdgeSquare 큐를 다시 돌린다. 뒤 차례 1건이 돈다" in lane
    assert 'action="/merge/resume?repo=edge"' in lane


def test_halt_card_does_not_state_an_unknown_count_as_zero():
    """판 2 리뷰 Minor — 재료 실패 화면은 줄의 뒤 차례 수를 모른다(queued 없음) — 「0건」이라 단정하지 않는다."""
    card = merge_queue._halt_card("T", "edge", "게이트 red")
    assert "0건" not in card and "뒤 차례가 돈다" in card
    assert "뒤 차례 2건이 돈다" in merge_queue._halt_card("T", "edge", "게이트 red", queued=2)


def test_halt_card_does_not_push_release_while_a_session_repairs():
    """이슈 #20040 — 고친 요청이 큐에 없어도 세션이 고치는 중이면 기다림을 먼저 말한다. 해제 단추는 낮아질 뿐 남는다."""
    def card(x):
        return merge_queue._halt_card("T", "edge", "게이트 red", queued=2, fixing=x)
    busy = card({"key": "repairing", "mins": 12, "bg": "d4de07fb", "issue": 7})
    assert "보통은 기다린다" in busy and "수리 세션 12분째" in busy and "/issues/7/talk#s-d4de07fb" in busy
    assert 'class="btn sm ghost" data-mqcf-go' in busy and 'action="/merge/resume?repo=edge"' in busy
    assert "고치는 일이 아직 안 끝났다" in busy and "해제해야 다시 돈다" not in busy
    stuck = card({"key": "repair_held", "stuck": "person", "bg": "d4de07fb", "issue": 7})
    assert "보통은 기다린다" not in stuck and "해제해야 다시 돈다" in stuck and 'class="btn sm" data-mqcf-go' in stuck
    assert "그 세션에 답하거나 그 세션을 끝낸다" in stuck and "관제소가 수리 세션을 띄운다" not in stuck


def test_push_tip_describes_the_second_step():
    """판 2 리뷰 Minor — 「지금 push」는 이제 그 자리 둘째 걸음이다 — 확인 화면으로 가지 않는다."""
    import inspect
    src = inspect.getsource(merge_queue)
    assert "확인 화면에서 근무 창을 본다" not in src
    assert src.count("누르면 그 자리에서 근무 창 판정을 보이고 한 번 더 묻는다") == 2


# ── 판 2: 확인 불가(uncertain) — 화면 길에서만 읽고, 조각은 다시 쓴다 ─────────────────

def _unc_work(conn, rid, iid, at, *, request=True, state="uncertain"):
    payload = {"repo": "claude", "issue": iid, "branch": "b", "base": "main"}
    if request:
        payload["request"] = rid
    cur = conn.execute("INSERT INTO work(executor_id,kind,payload,state,priority,created,updated) "
                       "VALUES('local','merge_local',?,?,1,?,?)", (_json.dumps(payload), state, at, at))
    conn.commit()
    return cur.lastrowid


def test_uncertain_map_reads_both_links(conn):
    merge_queue._LAST_UNC.clear()
    iid = tracker.create(conn, "이슈", size="M")
    assert merge_queue.uncertain_map(conn, tracker.merge_reqs(conn)) == {}
    a = tracker.merge_req_create(conn, iid, "i1-a", "초록", repo="claude", base="main")
    b = tracker.merge_req_create(conn, iid, "i1-b", "초록", repo="claude", base="main")
    _unc_work(conn, a, iid, "2026-12-04T14:40:00")
    wb = _unc_work(conn, b, iid, "2026-12-04T14:41:00", request=False)
    tracker.merge_req_set_work(conn, b, wb)
    got = merge_queue.uncertain_map(conn, tracker.merge_reqs(conn))
    assert got == {a: "2026-12-04T14:40:00", b: "2026-12-04T14:41:00"}
    conn.execute("UPDATE work SET state='done' WHERE id=?", (wb,))
    conn.commit()
    assert merge_queue.uncertain_map(conn, tracker.merge_reqs(conn)) == {a: "2026-12-04T14:40:00"}


def test_fragment_reuses_the_page_uncertain(conn, monkeypatch):
    import merge_band
    import work
    merge_queue._LAST_UNC.clear()
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: False)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i1-run", "초록", repo="claude", base="main")
    tracker.merge_req_mark(conn, rid, "running", "")
    _unc_work(conn, rid, iid, "2026-11-06T13:20:00")
    now = NOW_1217
    facts = merge_queue.queue_facts(conn, now, pending_fn=merge_queue.push_pending_cached)
    assert rid in facts["uncertain"]

    def boom(*_a, **_k):
        raise AssertionError("조각 길이 work 표를 쳤다")
    monkeypatch.setattr(work, "open_rows", boom)
    h = merge_band.render_fragment(["queue"], "T", now=now)
    assert "못 읽었다" not in h
    needs = h[h.index('data-sec="needs"'):]
    needs = needs[:needs.index("</section>")]
    assert f'id="mq{rid}"' in needs and 'data-kind="unc"' in needs


def test_uncertain_row_sits_in_needs_with_the_release_step(conn, monkeypatch):
    merge_queue._LAST_UNC.clear()
    _no_sessions(monkeypatch)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i1-run", "초록", repo="claude", base="main")
    tracker.merge_req_mark(conn, rid, "running", "")
    _unc_work(conn, rid, iid, "2026-12-04T14:40:00")
    html = merge_queue.render_page("T")
    needs = html[html.index('data-sec="needs"'):]
    needs = needs[:needs.index("</section>")]
    assert f'id="mq{rid}"' in needs
    assert 'data-sec="live"' not in html or f'id="mq{rid}"' not in html[html.index('data-sec="live"'):]
    body = mq_item(html, rid)
    assert 'data-kind="unc"' in body
    assert f'action="/merge/{rid}/uncertain-clear"' in body and "data-mqcf" in body
    assert "확인 불가 풀기" in body and f"큐 {rid} 의 확인 불가를 푼다" in body
    lane = mq_item(html, "lane-claude")
    assert 'data-kind="unc"' in lane
    # 줄 꼬리가 「눌러서 풀기」라 말하므로 줄 몸통(판·시트)에도 같은 풀기 둘째 걸음이 선다(판 2 리뷰 Important 2)
    assert f'action="/merge/{rid}/uncertain-clear"' in lane and "data-mqcf" in lane
    assert f"큐 {rid} 의 확인 불가를 푼다" in lane and "14:40부터" in lane
    assert "이 줄에는 지금 손댈 것이 없다" not in lane


def test_mq_js_confirm_undo_and_hide_wiring():
    """둘째 걸음 열고 닫기·Esc, 내리기 10초 되돌리기(공용 지연 엔진), 유예 행·겹친 id·빈 절 숨김(판 2 Task 6 — 글자
    그물, 실제 동작은 점검기 ㉑㉖㉗㉘㉚)."""
    import ui
    js = ui.MQ_JS
    for needle in ("data-mqcf-go", "data-mqcf-stop", "data-mqcf-need", "esqSwipe.defer", "data-mqundo", "mqundoSent",
                   "stopPropagation", "'Escape'", ".mq-cf.is-on", 'data-mpk="queue"'):
        assert needle in js, needle


def test_mq_js_holds_redraw_while_confirm_open():
    """Review Focus 1 — 둘째 걸음이 열린 채 4초 조각이 오면 판·시트를 다시 싣지 않는다(고른 칸·초점을 지킨다)."""
    import ui
    src = ui.MQ_JS
    i = src.index("'mp:swapped'")
    assert src.index("cfOpen()", i) < src.index("content(", i)


def test_mq_js_counts_only_visible_confirm_steps():
    """판 2 리뷰 Important 1 — 셸 closeSheet 는 시트 글을 남긴다. 열린 둘째 걸음은 보이는 자리(열린 시트·숨지 않은 판)만
    세고, 시트가 닫히거나 판이 숨으면 남은 상자를 초점 없이 닫는다. 그렇지 않으면 30초 갱신이 영영 미뤄진다."""
    import ui
    src = ui.MQ_JS
    assert "CF_ON='.sheet.on .mq .mq-cf.is-on,#mq-panel:not([hidden]) .mq-cf.is-on'" in src
    assert "function cfOpen(){return !!document.querySelector(CF_ON);}" in src
    assert "document.querySelector('.mq .mq-cf.is-on')" not in src   # 문서 전체를 세던 옛 길
    assert "if(wasOn&&!on)cfQuiet(sh);" in src                       # 어느 닫기 길이든(막·끌기·뒤로·닫기 단추)
    assert "if(!pm)cfQuiet(panel);" in src                           # 회전 — 판 → 시트
    assert "if(go&&!quiet)go.focus" in src                           # 조용히 닫을 때 초점을 옮기지 않는다


def test_mq_js_escape_yields_to_other_overlays():
    """판 2 리뷰 Minor — 둘째 걸음이 열려 있어도 Esc 가 판·시트 밖에서 왔고 다른 겹창(검색 창 등)이 떠 있으면 그 겹창 몫."""
    import ui
    src = ui.MQ_JS
    i = src.index("if(e.key!=='Escape')return;")
    esc = src[i:src.index("},true);", i)]
    assert "querySelector(CF_ON)" in esc and "if(!inside&&overlay(f))return;" in esc
    assert "OVERLAY='dialog[open],[aria-modal=true],.scp-pop'" in src and "sw-open" in src   # 저장소 고르개도 겹창(#20292)


def test_mq_js_stale_body_refresh_link_reloads():
    """판 2 리뷰 Important 3 — 빈 몸통의 「지금 새로 고침」은 같은 문서 조각 링크라 누름을 받아 진짜로 새로 고친다."""
    import ui
    src = ui.MQ_JS
    i = src.index(""".mq [data-mpbody="0"] a[href]""")
    assert "e.preventDefault();location.reload();" in src[i:i + 200]


def test_mq_js_stop_resets_every_box_checkbox():
    """판 2 리뷰 Minor — 「그만」은 강행 칸과 「게이트 생략」(gate=skip)을 함께 끈다(`_push_confirm_page` 의 「재표시 때
    되싣지 않는다」와 같은 규칙)."""
    import ui
    src = ui.MQ_JS
    i = src.index("function cfShow(")
    body = src[i:src.index("function cfQuiet(", i)]
    assert ".mq-cf-box input[type=checkbox]" in body and "c.checked=false" in body


def test_mq_js_undo_reopens_section_and_dup_rows_come_back():
    """판 2 리뷰 Minor — 되돌리면 tidy 가 숨긴 절을 행에서 바로 찾아 연다(rowOf 는 숨은 조상을 거른다), 겹쳐 숨긴 행은
    조각 자리에서 그 id 가 빠지면 되살린다."""
    import ui
    src = ui.MQ_JS
    i = src.index("function unpend(")
    un = src[i:src.index("function tidy(", i)]
    assert "rowOf(" not in un and "el.closest('.mq-sec')" in un and "sec.hidden=false" in un
    i = src.index("function tidy(")
    td = src[i:src.index("function init(", i)]
    assert """[data-mqhid="dup"]""" in td and "if(!ids[el.id]&&!pend[keyOf(el)]){el.hidden=false" in td



# ── 판 3: 줄 곁 값(merge.lane·다음 push·훅·장비)은 화면 길에서만 ─────────────────

def _lane_ans_1217():
    return {"gate": {"name": "배치 게이트", "runs": [{"start": "2026-11-06T11:20:02", "finish": "2026-11-06T11:50:39",
                                                  "head": "a", "ok": True, "failed_lanes": []}],
                     "running_since": None, "next": ""}}


def test_fragment_reuses_page_lane_extras(conn, monkeypatch):
    """조각 길은 새 읽기 다섯을 부르지 않고 화면 길이 남긴 `_LAST_LANEX` 를 다시 쓴다(판 3 Review Focus 1)."""
    import batch
    import merge_band
    import plugin_registry
    import statusline_merge
    ans = _lane_ans_1217()
    merge_queue._LAST_LANEX.clear()
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "merge.lane",
                        [("fake", lambda repo, spec, now: ans if repo == config.MERGE_REPO_DEFAULT else None)])
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: False)
    iid, _ids = _slot_seed(conn)
    tracker.merge_req_mark(conn, tracker.merge_req_create(conn, iid, "i7-f", "초록"), "failed", "게이트 종료코드 1")
    facts = merge_queue.queue_facts(conn, NOW_1217, pending_fn=lambda k: (0, ""))
    assert facts["lanex"]["lane"][config.MERGE_REPO_DEFAULT] == ans
    assert set(facts["lanex"]["lane"]) == set(config.MERGE_REPOS)

    def boom(*_a, **_k):
        raise AssertionError("조각 길이 줄 곁 값을 새로 읽었다")
    for mod, name in ((plugin_registry, "fragment_results"), (batch, "next_run_at"), (batch, "merge_hook_last"),
                      (statusline_merge, "read_cache"), (statusline_merge, "remote_host_names")):
        monkeypatch.setattr(mod, name, boom)
    h = merge_band.render_fragment(["queue"], "T", now=NOW_1217)
    assert "못 읽었다" not in h
    key = config.MERGE_REPO_DEFAULT
    assert "11:20 통과" in h[h.index(f'id="lane-{key}"'):h.index('data-sec="needs"')]
    for word in ("다시 돌리기 전에", 'class="mq-steps"'):
        assert word not in h, word
    merge_queue._LAST_LANEX.clear()
    h = merge_band.render_fragment(["queue"], "T", now=NOW_1217)
    assert "11:20 통과" not in h, "화면이 안 쟀으면 판 2 꼴(「—」)"


def test_lane_extras_fold_each_failure(conn, monkeypatch):
    import batch
    import plugin_registry

    def boom(*_a, **_k):
        raise RuntimeError("x")
    monkeypatch.setattr(batch, "next_run_at", boom)
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "merge.lane", [("fake", boom)])
    lx = merge_queue._lane_extras(conn, NOW_1217)
    assert set(lx) == {"lane", "push_next", "hooks", "hosts", "batch_wait"}
    for key in config.MERGE_REPOS:
        assert lx["push_next"][key] == "" and lx["lane"][key] is None
        assert isinstance(lx["hooks"][key], list) and isinstance(lx["hosts"][key], dict)



# ── 판 3 Task 4: 줄 판 단계·실패 시트·아이콘 ─────────────────────────────────────

def _fresh_cache(calls):
    import time as _time

    def read(path=None):
        calls.append(1)
        return {"at": _time.time(), "running": []}
    return read


def test_lane_panel_carries_steps_and_reads_load_once(conn, monkeypatch):
    import merge_band
    import plugin_registry
    import statusline_merge
    _no_sessions(monkeypatch)
    merge_queue._LAST_LANEX.clear()
    key = config.MERGE_REPO_DEFAULT
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "merge.lane",
                        [("fake", lambda repo, spec, now: _lane_ans_1217() if repo == key else None)])
    calls = []
    monkeypatch.setattr(statusline_merge, "read_cache", _fresh_cache(calls))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i7-fail", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "게이트 종료코드 1")
    html = merge_queue.render_page("T")
    assert len(calls) == 1
    lane = mq_item(html, f"lane-{key}")
    budget = merge_band.dur(merge_worker.repo_gate_budget(key))
    for want in ('class="mq-steps"', "<b>장비</b>", "<b>머지 게이트</b>", f"시한 {budget}",
                 "배치 게이트 — push 전 시험"):
        assert want in lane, want
    others = [k for k in config.MERGE_REPOS if k != key]
    for k in others:
        assert "배치 게이트 — push 전 시험" not in mq_item(html, f"lane-{k}")
    assert "이 줄에는 지금 손댈 것이 없다" not in html
    body = mq_item(html, rid)
    assert "<b>장비</b>" in body and "<b>다시 돌리기 전에</b>" in body


def test_halt_timeout_line_uses_timeout_text(conn, monkeypatch):
    _no_sessions(monkeypatch)
    iid = tracker.create(conn, "정지 건 이슈", size="M")
    red = tracker.merge_req_create(conn, iid, "i1-red", "초록")
    tracker.merge_req_mark(conn, red, "failed", "게이트 타임아웃 (3390초)")
    tracker.setting_set(conn, merge_worker.halt_key("edge"), "게이트 타임아웃 — 큐 1")
    tracker.setting_set(conn, merge_worker.halt_meta_key("edge"),
                        _json.dumps({"issue": iid, "row": red, "branch": "i1-red", "reds": 1}))
    lane = mq_item(merge_queue.render_page("T"), "lane-edge")
    assert f"#{iid} 큐 {red} — 시한 초과(부하 의심)" in lane


def test_gate_log_link_uses_history(monkeypatch):
    monkeypatch.setattr(gatelog, "exists", lambda rid: True)
    link = merge_queue._log_link({"id": 5})
    assert "history</span> 게이트 로그" in link and "description" not in link
    rng = merge_queue._range_link({"state": "failed", "base": "main", "branch": "b", "repo": "claude"})
    assert "description</span>" in rng


def test_repair_idle_pill_is_handyman(conn, monkeypatch):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i7-fix", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "충돌: 선병합 실패")
    sid = "aaaaaaaa-1111-4222-8333-944455556666"
    tracker.add_session(conn, iid, f"subexec-{rid}-i7-fix", sid, BG_1217, origin="repair")
    monkeypatch.setattr(sessguard, "proc_start", {11: "100"}.get)
    write_session(sessguard.root(), sid, pid=11, status="idle")
    card = _card(merge_queue.render_page("T"), rid)
    assert "handyman</span> 수리 멈춤" in card
    pill = card[card.index('<span class="pill warn">'):]
    pill = pill[:pill.index("수리 멈춤")]
    assert "pause_circle" not in pill


def test_same_branch_merged_reads_loaded_rows():
    me = {"id": 9, "repo": "edge", "branch": "b", "base": "develop", "state": "failed"}
    rows = [me, dict(me, id=3, state="merged"), dict(me, id=5, state="merged"),
            dict(me, id=7, state="merged", base="main")]
    assert merge_queue._same_branch_merged(rows, me) == 5
    assert merge_queue._same_branch_merged([me, dict(me, id=7, state="merged", base="main")], me) is None


def test_fail_sheet_carries_before_retry(conn, monkeypatch):
    _no_sessions(monkeypatch)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i7-fail", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "게이트 종료코드 1")
    other = tracker.create(conn, "다른", size="M")
    run = tracker.merge_req_create(conn, other, "i8-run", "초록")
    tracker.merge_req_mark(conn, run, "running", "")
    calls = []
    real = tracker.merge_reqs

    def counting(c, *a, **k):
        calls.append(a)
        return real(c, *a, **k)
    monkeypatch.setattr(tracker, "merge_reqs", counting)

    asked = []
    monkeypatch.setattr(merge_queue, "_IN_BASE_MEMO", {})
    monkeypatch.setattr(merge_queue, "_git", lambda path, *a, **k: (asked.append(a), (1, ""))[1])
    html = merge_queue.render_page("T")
    assert [a[2] for a in asked if a[:2] == ("merge-base", "--is-ancestor")] == ["i7-fail"], "git 판정은 해소 안 된 실패마다 한 번이다(이슈 #20030)"
    body = mq_item(html, rid)
    assert "<b>다시 돌리기 전에</b>" in body
    assert f"에서 큐 {run} 가 도는 중" in body
    assert "같은 브랜치의 머지 기록 없음 — 빈 머지 커밋 걱정 없음" in body
    assert len([a for a in calls if not a]) == 1, calls



def test_mq_js_disables_confirm_when_sig_changes():
    """둘째 걸음이 열린 채 고른 행 서명이 바뀌면 상자에 안내 + 확인 단추 끔(판 3, 판 2 넘김 — 글자 그물, 동작은
    점검기 ㊲)."""
    import ui
    js = ui.MQ_JS
    for needle in ("_mqsig", "data-mqcf-stale", "상태가 바뀌었다 — ", ".mq-cf-stale a"):
        assert needle in js, needle
    swapped = js.split("'mp:swapped'")[1].split("document.addEventListener(")[0]
    assert "data-mpsig" in swapped and "stale(" in swapped
    change = js.split("document.addEventListener('change'")[1].split("});")[0]
    assert "data-mqcf-stale" in change
    cfshow = js.split("function cfShow")[1].split("function cfQuiet")[0]
    assert "data-mqcf-stale" in cfshow
    stale = js.split("function stale(f)")[1].split("\n  function ")[0]
    assert "disabled=true" in stale and "role=\"status\"" in stale and "hasAttribute('data-mqcf-stale')" in stale


def test_lane_answer_drops_malformed_gate_parts(monkeypatch):
    """플러그인 `merge.lane` 답의 꼴이 어긋나도 코어가 던지지 않는다 — runs 의 dict 아닌 것·last 의 꼴(판 3 리뷰 Minor 4)."""
    import merge_lane
    import merge_rows
    import plugin_registry
    bad = {"gate": {"name": "배치 게이트", "runs": ["x", None, {"start": "2026-12-04T11:20:02", "ok": True}],
                    "running_since": None, "next": "", "last": {"start": "2026-12-04T11:20:02", "lanes": [1, {"key": "a"}]}}}
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "merge.lane", [("fake", lambda **kw: bad)])
    ans = merge_queue._lane_answer("edge", {}, NOW_1217)
    assert ans["gate"]["runs"] == [{"start": "2026-12-04T11:20:02", "ok": True}]
    assert ans["gate"]["last"]["lanes"] == [{"key": "a"}]
    assert merge_rows.batch_word(ans, NOW_1217).endswith("통과")
    assert "배치 게이트 — push 전 시험" in merge_lane.batch_html(ans, NOW_1217)
    assert merge_queue._clean_lane_answer({"gate": "x"}) == {}
    assert merge_queue._clean_lane_answer({"gate": {"runs": "x", "last": 3}})["gate"] == {"runs": [], "last": None}
    assert merge_queue._clean_lane_answer(None) is None


# ── systemd 없는 자리의 머지 일꾼(이슈 #20089 작업 1) ─────────────────────────
# conftest 의 autouse 격리가 시험마다 `spawn_worker` 를 스텁으로 바꾼다 — import 때 잡아 둔 진짜를 되돌려 잰다.
_REAL_SPAWN_WORKER_20089 = merge_queue.spawn_worker


class _RunOk:
    returncode = 0
    stdout = stderr = ""


def test_spawn_worker_uses_systemd_run_where_user_instance_exists(monkeypatch):
    """사용자 인스턴스가 있는 자리는 지금처럼 `systemd-run --user` 다(#705) — 떼어 띄우기로 가지 않는다."""
    calls = []
    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER_20089)
    monkeypatch.setattr(merge_queue.claude_run, "systemd_user_ok", lambda: True)
    monkeypatch.setattr(merge_queue.subprocess, "run", lambda a, **kw: calls.append(a) or _RunOk())
    monkeypatch.setattr(merge_queue.subprocess, "Popen",
                        lambda *a, **kw: pytest.fail("사용자 인스턴스가 있는데 떼어 띄웠다 — #705 창"))
    assert merge_queue.spawn_worker("edge") is True
    assert calls[0][0] == "systemd-run"


def test_spawn_worker_detaches_without_user_systemd(monkeypatch, tmp_path):
    """`--no-systemd` 자리(컨테이너·WSL)는 `systemd-run` 대신 새 세션으로 떼어 띄운다 — 옛 판은 늘 False 라
    머지가 `merge-worker.timer` 도 없는 자리에서 영영 안 돌았다(발견 #2). 작업 폴더·argv 는 유닛 길과 같고,
    출력은 로그 파일로 간다."""
    seen = []

    class _Proc:
        pid = 4242

    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER_20089)
    monkeypatch.setattr(merge_queue.claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(merge_queue, "SPAWN_LOG_PATH", str(tmp_path / "wd" / "merge-worker.log"))
    monkeypatch.setattr(merge_queue.subprocess, "run",
                        lambda *a, **kw: pytest.fail("사용자 인스턴스가 없는데 systemd-run 을 불렀다"))
    monkeypatch.setattr(merge_queue.subprocess, "Popen", lambda a, **kw: seen.append((a, kw)) or _Proc())
    assert merge_queue.spawn_worker("edge") is True
    argv, kw = seen[0]
    assert argv[0] == sys.executable and argv[1].endswith("merge_worker.py")
    assert argv[-3:] == ["--drain", "--repo", "edge"]
    assert kw["start_new_session"] is True, "콘솔 세션·프로세스 그룹에서 뗀다"
    assert kw["cwd"] == os.path.dirname(argv[1])
    assert kw["stdin"] is subprocess.DEVNULL
    assert kw["stdout"].name == str(tmp_path / "wd" / "merge-worker.log")


def test_spawn_worker_detach_failure_is_false_with_reason(monkeypatch, tmp_path, capsys):
    """떼어 띄우기가 실패해도 등록이 500 으로 죽지 않는다 — False 와 stderr 사유(유닛 길과 같은 계약)."""
    def boom(*_a, **_kw):
        raise OSError(12, "Cannot allocate memory")

    monkeypatch.setattr(merge_queue, "spawn_worker", _REAL_SPAWN_WORKER_20089)
    monkeypatch.setattr(merge_queue.claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(merge_queue, "SPAWN_LOG_PATH", str(tmp_path / "merge-worker.log"))
    monkeypatch.setattr(merge_queue.subprocess, "Popen", boom)
    assert merge_queue.spawn_worker("edge") is False
    assert "Cannot allocate memory" in capsys.readouterr().err


def _needs_sec(h):
    if 'data-sec="needs"' not in h:
        return ""
    return h[h.index('data-sec="needs"'):h.index("</section>", h.index('data-sec="needs"'))]


def test_halt_row_tops_needs_and_head_counts_it(conn, monkeypatch):
    """정지한 저장소는 「손댈 것」 맨 위 한 행이고 머리 수가 함께 센다(이슈 #20115 결정 4) — 화면과 조각이 같다."""
    _no_sessions(monkeypatch)
    iid = tracker.create(conn, "승인 감", size="M")
    tracker.setting_set(conn, merge_worker.halt_key("edge"), "2020-01-02T18:16:00 · 큐 1 게이트 red")
    for h in (merge_queue.render_page("T"), merge_queue.live_slot_html(conn)):
        n = _needs_sec(h)
        assert '손댈 것 <span class="n num">1</span>' in n and n.count('class="mq-item"') == 1
        assert "01-02 18:16 부터" in n and 'data-mqlane="lane-edge"' in n
        assert h.count('data-mpkeep="lane-edge"') == 1 and 'id="lane-edge"' in h
    rid = tracker.merge_req_create(conn, iid, "i9-h", "초록")
    for h in (merge_queue.render_page("T"), merge_queue.live_slot_html(conn)):
        n = _needs_sec(h)
        assert '손댈 것 <span class="n num">2</span>' in n and n.index('id="halt-edge"') < n.index(f'id="mq{rid}"')
    tracker.setting_set(conn, merge_worker.halt_key("edge"), "")
    assert '손댈 것 <span class="n num">1</span>' in _needs_sec(merge_queue.render_page("T"))


# ── 정지 줄 — 지금 일하는 세션이 있나·수리 띄우기·알림 한 통(이슈 #20252) ──────────────────────────────

def test_repair_who_states():
    W = merge_queue.repair_who
    assert W({"key": "repairing", "mins": 3}) == "work"
    assert W({"key": "repairing", "stuck": "unc"}) == "work", "확인 불가가 막아도 세션은 일한다"
    assert W({"key": "repair_held", "busy": "work", "bg": "a"}) == "work"
    assert W({"key": "repair_held", "busy": "idle", "bg": "a"}) == "wait"       # 다음 점검이 멈추고 띄운다
    assert W({"key": "repair_held", "busy": "gone"}) == "wait"
    assert W({"key": "repair_wait", "wait": 9}) == "wait"
    assert W({"key": "repair_wait", "wait": 9, "stuck": "lane"}) == "stuck"
    assert W({"key": "repair_idle", "ask": "perm"}) == "ask"
    for x in ({"key": "failed"}, {"key": "repair_over"}, {"key": "repair_held", "stuck": "person", "busy": "ask"},
              {"key": "repair_held", "stuck": "unswept", "busy": "gone"}, {"key": "repair_over", "stuck": "reds"}):
        assert W(x) == "none", x
    assert W({"key": "failed", "unread": True}) == "unknown" and W({"key": "repair_held", "stuck": "unread"}) == "unknown"
    assert W({"key": "landed"}) == "nofix" and W(None) == "none"


def test_can_launch_needs_a_row_and_nobody_blocking():
    C = merge_queue.can_launch
    assert C({"key": "failed", "rid": 5}) and C({"key": "repair_over", "rid": 5})
    assert C({"key": "repair_held", "stuck": "unswept", "rid": 5})
    assert not C({"key": "failed"}), "띄울 실패 행을 모른다"
    assert not C({"key": "repair_held", "stuck": "person", "busy": "ask", "rid": 5}), "산 세션이 있으면 가드가 거절한다"
    assert not C({"key": "repairing", "rid": 5}) and not C({"key": "repair_idle", "rid": 5})


def test_held_text_says_whether_the_blocker_works():
    T = merge_queue.repair_text
    assert T({"key": "repair_held", "busy": "work", "bg": "43fe0abc11"}) == "수리 발사 보류 — 막은 세션 43fe0abc 이 일하는 중"
    assert T({"key": "repair_held", "busy": "idle", "bg": "43fe0abc"}) == \
        "수리 발사 보류 — 막은 세션 43fe0abc 이 쉬는 중, 다음 점검에 관제소가 띄운다"
    assert T({"key": "repair_held", "busy": "gone"}) == "수리 발사 보류 — 막던 세션이 끝났다, 다음 점검에 관제소가 띄운다"
    assert T({"key": "repair_held", "stuck": "person", "busy": "ask", "bg": "43fe0abc"}) == \
        "수리 발사 보류 — 막은 세션 43fe0abc 이 사람 답을 기다린다"
    assert T({"key": "repair_held", "stuck": "person", "busy": "idle", "bg": "43fe0abc"}) == \
        "수리 발사 보류 — 사람이 띄운 세션 43fe0abc 이 쉬는 중"
    assert T({"key": "repair_held", "bg": "43fe0abc"}) == "산 세션 43fe0abc 때문에 수리 발사 보류", "옛 꼴 그대로"


def test_settle_reads_the_blocker_from_the_registry(conn, monkeypatch):
    """보류(`repair_held`)는 막은 세션의 등록부 상태를 `busy` 로 싣는다 — 일함·답 기다림·쉼(관제소 세션)·없음."""
    r = {"id": 5, "issue_id": 7}
    sess = [{"issue_id": 7, "bg_id": "aaaa1111", "claude_sid": "s1", "created": "2026-12-11T09:00:00"}]
    held = {"key": "repair_held", "bg": "aaaa1111", "issue": 7}
    now = _dt1217.datetime(2026, 12, 11, 10, 0)
    monkeypatch.setattr(merge_queue, "_session_last", lambda bg, sid: None)

    def settle(status, owned=(), sweeps=True, live=True):
        monkeypatch.setattr(tracker, "owned_bg_ids", lambda c, days=7: set(owned))
        rows = [{"bg": "aaaa1111", "sid": "s1", "status": status, "waiting_for": ""}] if live else []
        return merge_queue._settle(conn, r, dict(held), sess, rows, lambda _r: sweeps, now)
    got = settle("busy")
    assert (got["busy"], got.get("stuck"), got["bg"]) == ("work", None, "aaaa1111")
    assert merge_queue.repair_who(got) == "work" and merge_queue.self_heals(got)
    got = settle("waiting")
    assert (got["busy"], got["stuck"]) == ("ask", "person")
    got = settle("idle")
    assert (got["busy"], got["stuck"]) == ("idle", "person"), "사람이 띄운 쉬는 세션"
    got = settle("idle", owned={"aaaa1111"})
    assert (got["busy"], got.get("stuck")) == ("idle", None) and merge_queue.repair_who(got) == "wait"
    got = settle("idle", owned={"aaaa1111"}, sweeps=False)
    assert (got["busy"], got["stuck"]) == ("idle", "unswept") and merge_queue.can_launch(dict(got, rid=5))
    got = settle("busy", live=False)
    assert (got["busy"], got.get("stuck")) == ("gone", None) and merge_queue.repair_who(got) == "wait"


def test_halt_alert_once_per_halt():
    meta = {"issue": 7, "row": 40, "branch": "b", "reds": 1}
    since = "2026-12-11T09:00:00"
    got = merge_queue.halt_alert("edge", meta, {"key": "repair_over", "rid": 40}, since=since)
    assert got is not None
    key, title, body = got
    assert key == f"halt-norepair:edge:40:1:{since}" and "정지" in title and "수리 없음" in title
    assert "수리 세션을 돌려야 한다" in body and body.startswith("수리 세션이 끝났는데 재등록 안 됨")
    assert merge_queue.halt_alert("edge", meta, {"key": "repair_over", "rid": 40}, since=since)[0] == key, \
        "같은 정지는 같은 열쇠"
    assert merge_queue.halt_alert("edge", dict(meta, reds=2), {"key": "failed", "rid": 41}, since=since)[0] != key
    assert merge_queue.halt_alert("edge", meta, {"key": "failed", "rid": 40}, since="2026-12-11T15:00:00")[0] != key, \
        "풀었다가 같은 행으로 다시 선 정지는 새 열쇠"
    for x in ({"key": "repairing", "rid": 40}, {"key": "repair_wait", "wait": 3, "rid": 40}, {"key": "repair_idle", "rid": 40},
              {"key": "repair_held", "busy": "work", "rid": 40}, {"key": "failed", "unread": True, "rid": 40},
              {"key": "landed", "rid": 40}, {"key": "failed"}, {"key": "repair_over", "stuck": "reds", "rid": 40}):
        assert merge_queue.halt_alert("edge", meta, x, since=since) is None, x
    assert merge_queue.halt_alert("edge", None, {"key": "failed", "rid": 40}) is None, "누가 세웠는지 모르면 안 보낸다"
    assert merge_queue.halt_alert("edge", meta, None) is None, "고친 요청이 큐에 있다"


def test_can_launch_refuses_reds_and_contention():
    assert not merge_queue.can_launch({"key": "repair_over", "stuck": "reds", "rid": 5}), "_many_reds 가 이미 불렀다"
    assert not merge_queue.can_launch({"key": "failed", "rid": 5, "contention": True}), "경합은 고칠 것이 없다"
    assert merge_queue.halt_since("2026-12-11T09:00:00 · 큐 3 #7 b 게이트 red — x") == _dt1217.datetime(2026, 12, 11, 9)
    assert merge_queue.halt_since("게이트 red — 큐 1") is None and merge_queue.halt_since(None) is None


def _old_halt(conn, at="2026-12-11T09:00:00"):
    """정지 사유 머리에 정지 시각을 적는다(`merge_worker._set_halt` 꼴)."""
    tracker.setting_set(conn, merge_worker.halt_key("edge"), f"{at} · 큐 1 #1 i1-red 게이트 red — x")
    conn.commit()


NOON = _dt1217.datetime(2026, 12, 11, 12, 0)


def test_unrepaired_halt_notifies_once(conn, monkeypatch):
    """tick 단계(`merge_worker.notify_unrepaired_halts`)는 같은 정지를 한 번만 알린다 — 폰에 닿은 행으로 dedup 한다."""
    _no_sessions(monkeypatch)
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    sent = capture_notes(monkeypatch)
    _halt_seed(conn, with_repair=False)
    _old_halt(conn)
    first = merge_worker.notify_unrepaired_halts(conn, now=NOON)
    again = merge_worker.notify_unrepaired_halts(conn, now=NOON)
    assert len(first["sent"]) == 1 and first["sent"][0].startswith("halt-norepair:edge:")
    assert first["sent"][0].endswith(":2026-12-11T09:00:00")
    assert again["sent"] == first["sent"], "판정은 tick 마다 같다"
    rows = conn.execute("SELECT gate, sent FROM notification WHERE dedup=?", (first["sent"][0],)).fetchall()
    assert [tuple(r) for r in rows].count(("", 1)) == 1 and [r[0] for r in rows].count("dedup") == 1, rows
    assert len(sent) == 1, "폰에는 한 통"
    _old_halt(conn, "2026-12-11T10:30:00")              # 풀었다가 다시 섰다 — 새 정지
    new = merge_worker.notify_unrepaired_halts(conn, now=NOON)["sent"]
    assert new != first["sent"]
    # 새 열쇠는 dedup 에 안 걸린다 — 방금 같은 이슈 알림이 닿아 몰림(burst)에 걸리면 폰에 닿은 행이 아니라 다음 tick 이 다시 낸다
    gates = [r[0] for r in conn.execute("SELECT gate FROM notification WHERE dedup=?", (new[0],))]
    assert gates and "dedup" not in gates


def test_unrepaired_halt_waits_a_tick_and_skips_quiet_hours(conn, monkeypatch):
    _no_sessions(monkeypatch)
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    calls = []

    def emit(*a, **k):
        calls.append(k)
    _halt_seed(conn, with_repair=False)
    _old_halt(conn, "2026-12-11T11:57:00")              # 3분 전 — 발사 결과가 아직 판정에 안 들었다
    assert merge_worker.notify_unrepaired_halts(conn, now=NOON, emit=emit)["sent"] == [] and not calls
    _old_halt(conn, "2026-12-11T01:00:00")
    out = merge_worker.notify_unrepaired_halts(conn, now=_dt1217.datetime(2026, 12, 11, 3, 0), emit=emit)
    assert out == {"sent": [], "skipped": "quiet"} and not calls, "조용시간엔 원장에 쌓지 않는다"
    assert merge_worker.notify_unrepaired_halts(conn, now=NOON, emit=emit)["sent"] and calls[0]["sent_only"] is True


def test_unrepaired_halt_is_quiet_when_landed_or_queued(conn, monkeypatch):
    _no_sessions(monkeypatch)
    calls = []
    _halt_seed(conn, with_repair=False)
    _old_halt(conn)
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: True)     # 다른 브랜치에 얹혀 이미 들어갔다
    assert merge_worker.notify_unrepaired_halts(conn, now=NOON, emit=lambda *a, **k: calls.append(a))["sent"] == []
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    iid = conn.execute("SELECT issue_id FROM merge_request WHERE branch='i1-red'").fetchone()[0]
    fix = tracker.merge_req_create(conn, iid, "i1-fix", "초록")            # 고친 요청이 큐에 있다
    tracker.merge_req_mark(conn, fix, "approved", "자동 처리 대기")
    conn.commit()
    assert merge_worker.notify_unrepaired_halts(conn, now=NOON, emit=lambda *a, **k: calls.append(a))["sent"] == []
    assert not calls


def test_halt_row_and_card_offer_the_repair_launch(conn, monkeypatch):
    _no_sessions(monkeypatch)
    _halt_seed(conn, with_repair=False)
    conn.commit()
    html = merge_queue.render_page("T")
    halt = mq_item(html, "halt-edge")
    assert "일하는 세션 없음 — 수리 세션이 뜬 적 없음 · 수리 세션을 돌려야 한다 — 눌러서 띄우기" in halt
    lane = mq_item(html, "lane-edge")
    red = conn.execute("SELECT id FROM merge_request WHERE branch='i1-red'").fetchone()[0]
    assert f'action="/merge/{red}/repair" method="post" data-mqcf data-launch>' in lane and "수리 세션 띄우기" in lane
    assert "일하는 세션 없음 · 수리 세션을 돌려야 한다" in lane
    assert lane.index(f"/merge/{red}/repair") < lane.index("/merge/resume?repo=edge")
    assert 'class="btn sm ghost" data-mqcf-go' in lane, "띄우기가 있으면 정지 해제는 테두리로 낮아진다"


def _repair_world(conn, monkeypatch, detail="충돌: 선병합 실패"):
    _no_sessions(monkeypatch)
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i7-fix", "초록")
    tracker.merge_req_mark(conn, rid, "failed", detail)
    conn.commit()

    def log(text):
        c = tracker.connect()
        tracker.add_log(c, iid, text)
        c.commit()
        c.close()
    return iid, rid, log


def test_handle_repair_takes_the_worker_launch(conn, monkeypatch):
    iid, rid, log = _repair_world(conn, monkeypatch)
    got = []

    def launched(row, verdict, detail):
        got.append((row["id"], verdict, detail))
        log("[머지 수리 발사] i7-fix — 세션 abcd1234")
    monkeypatch.setattr(merge_worker, "launch_repair", launched)
    code, body, loc = merge_queue.handle_repair(rid, {})
    assert got == [(rid, "conflict", "충돌: 선병합 실패")] and loc == "/merge#lane-edge"
    monkeypatch.setattr(merge_worker, "launch_repair", lambda *a: None)
    code, body, loc = merge_queue.handle_repair(rid, {})
    assert loc == "" and "수리 세션을 띄우지 못했다" in body
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda row, v, d: log(f"[머지 수리 보류] i7-fix (큐 {rid} · 머지 충돌) — 산 세션 일하는 중"))
    code, body, loc = merge_queue.handle_repair(rid, {})
    assert loc == "" and "보류로 남겼다" in body and "산 세션 일하는 중" in body
    tracker.merge_req_mark(conn, rid, "merged", "끝")
    conn.commit()
    code, body, loc = merge_queue.handle_repair(rid, {})
    assert loc == "" and "실패 상태가 아니다" in body


@pytest.mark.parametrize("case", ["superseded", "reregistered", "landed", "contention", "held", "repairing"])
def test_handle_repair_does_not_launch_what_needs_no_launch(conn, monkeypatch, case):
    """화면이 낡았어도 서버가 그 행의 수리 상태를 다시 잰다 — 이어받음·이미 머지됨·이미 들어감·경합·보류·고치는 중은 안 띄운다."""
    iid, rid, log = _repair_world(conn, monkeypatch, detail="경합: 겹침" if case == "contention" else "게이트 red")
    if case == "superseded":
        later = tracker.merge_req_create(conn, iid, "i7-fix", "초록")
        tracker.merge_req_mark(conn, later, "merged", "abc 머지")
    elif case == "reregistered":
        later = tracker.merge_req_create(conn, iid, "i7-fix", "초록")
        tracker.merge_req_mark(conn, later, "approved", "자동 처리 대기")
    elif case == "landed":
        monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: True)
    elif case == "held":
        log(f"[머지 수리 보류] i7-fix (큐 {rid} · 머지 게이트 red) — 산 세션 있음")
    elif case == "repairing":
        sid = "aaaaaaaa-1111-4222-8333-944455556666"
        tracker.add_session(conn, iid, f"merge-{rid}-i7-fix", sid, BG_1217, origin="repair")
        monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [
            {"bg": BG_1217, "sid": sid, "pid": 11, "status": "busy", "status_at": 0, "waiting_for": ""}])
    conn.commit()
    calls = []
    monkeypatch.setattr(merge_worker, "launch_repair", lambda *a: calls.append(a))
    code, body, loc = merge_queue.handle_repair(rid, {})
    assert not calls and loc == "" and "이미 고치는 중이거나 고칠 것이 없다" in body, case


def test_handle_repair_second_press_does_not_leave_a_held_line(conn, monkeypatch):
    """두 기기에서 누름 — 첫 누름이 띄운 수리 세션이 등록부에 서기 전에 둘째가 와도 다시 띄우지 않는다. 둘째가 가드에 막혀
    `[머지 수리 보류]` 를 남기면 그 세션이 끝난 뒤 tick 이 또 띄운다."""
    iid, rid, log = _repair_world(conn, monkeypatch)
    calls = []

    def launched(row, verdict, detail):
        calls.append(row["id"])
        c = tracker.connect()
        tracker.add_session(c, iid, f"merge-{rid}-i7-fix", "", "c0ffee11", origin="repair", skip_perms=1)
        c.commit()
        c.close()
        log("[머지 수리 발사] i7-fix — 세션 c0ffee11")
    monkeypatch.setattr(merge_worker, "launch_repair", launched)
    assert merge_queue.handle_repair(rid, {})[2] == "/merge#lane-edge"
    code, body, loc = merge_queue.handle_repair(rid, {})          # 등록부는 아직 비었다(_no_sessions)
    assert calls == [rid] and loc == "" and "이미 고치는 중이거나 고칠 것이 없다" in body
    assert not any((e["text"] or "").startswith("[머지 수리 보류]") for e in tracker.logs(conn, iid))
    assert merge_queue._REPAIR_LOCK.acquire(blocking=False)
    try:                                                          # 다른 누름이 판정·발사 중이면 기다리지 않고 돌려보낸다
        code, body, loc = merge_queue.handle_repair(rid, {})
        assert "다른 화면에서 방금 띄우는 중" in body and calls == [rid]
    finally:
        merge_queue._REPAIR_LOCK.release()


def test_manual_verdict():
    V = merge_worker.manual_verdict
    assert V("충돌: x") == "conflict" and V("게이트 red") == "gate_red" and V("경합: y") is None
    assert V("충돌: x", held="gate_red") == "gate_red" and V("게이트 red", sync=True) == "sync_conflict"


# ── 「main 점검」(이슈 #20277) ────────────────────────────────────────

def _repair(conn, title, tags):
    return tracker.create(conn, title, tags=f"{tags},{tracker.REPAIR_TAG}", size="S")


def _last_run(**last):
    mainfix.update(mainfix.DEFAULT_STATE, lambda s: s.update(last={"sha": "a" * 40, "at": "2026-12-17T10:00:00", **last}))


def _checks(html):
    """화면의 「main 점검」 자리들 — {저장소 키: 자리 HTML}, 선 차례 그대로."""
    return {m.group(1): m.group(0) for m in re.finditer(r'<section class="mq-sec mq-ck"[^>]* id="main-([^"]*)">.*?</section>', html, re.S)}


def test_main_check_has_no_place_without_a_record_or_an_issue(conn):
    assert _checks(merge_queue.render_page("T")) == {}


def test_main_check_quiet_result_line(conn):
    """초록이면 머리 한 줄뿐이고, 관제소 저장소에만 선다."""
    _last_run(verdict="green", publish="ok")
    html = merge_queue.render_page("T")
    got = _checks(html)
    assert 'class="mq-ck-top"' not in html
    assert list(got) == ["watchdog"] and "ar-line" not in got["watchdog"]
    assert "전체 시험 통과" in got["watchdog"] and "공개 발행됨" in got["watchdog"] and "k-ok" in got["watchdog"]


@pytest.mark.parametrize("state, kind, words", [
    ({"last": {"verdict": "red", "tests": ["tests/test_a.py::test_x[a::b]", "tests/test_b.py::test_y"]}}, "fail",
     ["전체 시험 실패 2건", "공개 발행 멈춤"]),
    ({"last": {"verdict": "red", "todo": {"x": 1}, "tests": ["tests/test_a.py::test_x[a::b]", "tests/test_b.py::test_y"]}}, "fail",
     ["수리 이슈가 아직 안 열림(test_x[a::b] 외 1건)"]),
    ({"last": {"verdict": "green", "publish": "red"}}, "fail", ["전체 시험 통과", "공개 발행 실패"]),
    ({"last": {"verdict": "green", "publish": "stop"}}, "wait", ["공개 발행 멈춤 — 다음 점검이 다시 한다"]),
    ({"last": {"verdict": "green", "publish": "todo"}}, "ok", ["공개 발행 기다림"]),
    ({"last": {"verdict": "green", "publish": "ok"}, "unsure": 2}, "ok", ["그 뒤 2번 못 잼"]),
])
def test_last_check_words(state, kind, words):
    got = merge_queue._last_check(state)
    assert got["kind"] == kind and [w for w in words if w not in [got["word"], *got["tail"]]] == []


@pytest.mark.parametrize("state", [{}, {"last": None}, {"last": []}, {"last": {"verdict": "?"}}, {"unsure": 3}])
def test_last_check_without_a_verdict(state):
    assert merge_queue._last_check(state) is None


def test_main_check_lines_per_repo(conn):
    """저장소마다 자리 하나. 머지 줄이 없는 저장소의 이슈도 선다. 자리는 손댈 것 아래, 오늘 끝남 위다."""
    a, b, c = _repair(conn, "main 전체 시험 빨강 — <x>", "repo:watchdog"), _repair(conn, "빨강 둘", "repo:edge"), _repair(conn, "빨강 셋", "repo:gone")
    _repair_done = _repair(conn, "고친 것", "repo:edge")
    tracker.update(conn, _repair_done, state="done")
    html = merge_queue.render_page("T")
    got = _checks(html)
    assert list(got) == ["edge", "gone", "watchdog"]             # 시험의 등록 표는 edge·claude 둘이다 — 등록 차례가 먼저
    for key, iid in (("watchdog", a), ("edge", b), ("gone", c)):
        assert re.findall(r'class="ar-iss" href="/issues/(\d+)"', got[key]) == [str(iid)], key
    assert "&lt;x&gt;" in got["watchdog"] and ".ar-line" in html.split("</style>")[0]
    assert html.index('<section class="mq-sec" data-sec="lanes"') < html.index('<section class="mq-sec mq-ck"') < html.index('<section class="mq-sec" data-sec="done"')


def test_main_check_leaves_out_issues_that_have_a_job(conn, monkeypatch):
    line = {"iid": 7, "title": "x", "job": "", "repo": "edge", "state": "wait", "word": "수리 기다림", "stuck": False, "why": "", "sess": None,
            "place": ""}
    monkeypatch.setattr(autorepair, "lines", lambda conn, **kw: [dict(line, iid=8, job="fix"), line])
    assert re.findall(r"/issues/(\d+)", _checks(merge_queue.render_page("T"))["edge"]) == ["7"]


def test_main_check_stuck_repo_comes_first(conn):
    _last_run(verdict="green", publish="ok")
    iid = _repair(conn, "빨강", "repo:gone")
    conn.execute("UPDATE issue SET created='2026-01-01T00:00:00' WHERE id=?", (iid,))
    conn.commit()
    got = _checks(merge_queue.render_page("T"))
    html = merge_queue.render_page("T")
    assert list(got) == ["gone", "watchdog"] and "ar-stuck" in got["gone"]
    top = re.search(r'<a class="mq-ck-top" href="#main-gone">.*?</a>', html, re.S)
    assert top and "gone 1" in top.group(0) and "관제소" not in top.group(0)
    assert top.start() < html.index('<section class="mq-sec" data-sec="lanes"')


def test_main_check_follows_the_shown_repo(conn, monkeypatch):
    _last_run(verdict="green", publish="ok")
    _repair(conn, "빨강", "repo:edge")
    _repair(conn, "빨강", "repo:gone")
    for only, want in (("edge", ["edge"]), ("watchdog", ["watchdog"]), ("claude", []), ("gone", ["gone"])):
        monkeypatch.setattr(merge_queue, "lane_scope", lambda only=only: only)
        html = merge_queue.render_page("T")
        assert list(_checks(html)) == want, only
        assert ("머지 줄이 없다" in html) == (only not in config.MERGE_REPOS)


def test_main_check_read_failures_do_not_break_the_page(conn, monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError("x")
    _last_run(verdict="green", publish="ok")
    monkeypatch.setattr(autorepair, "lines", broken)
    got = _checks(merge_queue.render_page("T"))["watchdog"]
    assert "자동 수리 이슈를 못 읽었다" in got and "전체 시험 통과" in got
    with monkeypatch.context() as m:
        m.setattr(merge_queue, "lane_scope", lambda: "edge")
        got = _checks(merge_queue.render_page("T"))
        assert list(got) == ["edge"] and "자동 수리 이슈를 못 읽었다" in got["edge"]
    monkeypatch.setattr(mainfix, "load", broken)
    assert "자동 수리 이슈를 못 읽었다" in _checks(merge_queue.render_page("T"))["watchdog"]
    monkeypatch.setattr(merge_queue, "main_checks_html", broken)
    html = merge_queue.render_page("T")
    assert _checks(html) == {} and '<section class="mq-sec" data-sec="lanes"' in html


def test_lane_extras_carry_each_repos_batch_wait(monkeypatch):
    """줄 곁 값이 저장소마다 배치 실행의 자리 기다림을 싣고(이슈 #20631), 못 읽으면 그 칸만 빈다."""
    import pcs
    conn = tracker.connect()
    now = _dt1217.datetime(2026, 12, 22, 20, 50)
    try:
        for repo, caller in (("edge", "batch"), ("claude", "session")):
            rid = pcs.run_begin(conn, repo=repo, kind="nightly-full", caller=caller, label="t", sha="a" * 40, issue_id=None,
                                now=now.timestamp() - 180)
            pcs.run_update(conn, rid, now=now.timestamp(), state="queued")
            conn.execute("UPDATE pc_run SET pc='lg' WHERE id=?", (rid,))
        got = merge_queue._lane_extras(conn, now)["batch_wait"]
        assert (got["edge"]["pc"], got["edge"]["mins"]) == ("lg", 3)
        assert not any(v for k, v in got.items() if k != "edge")

        def boom(*_a):
            raise OSError("x")
        monkeypatch.setattr(pcs, "live_waits", boom)
        assert merge_queue._lane_extras(conn, now)["batch_wait"] == {}
    finally:
        conn.close()


def test_queue_facts_carry_the_line_only_when_it_is_on(monkeypatch):
    """저장소별 머지 표는 시험 줄과 같은 자료를 읽는다(이슈 #2669) — 꺼졌으면 없고, 못 읽으면 그 말만 싣고, 받은 것은 다시 안 읽는다."""
    import defaults
    import linestate
    conn = tracker.connect()
    now = _dt1217.datetime(2026, 12, 25, 7, 0)
    calls = []
    monkeypatch.setattr(linestate, "safe", lambda *a, **k: calls.append(1))
    try:
        assert merge_queue.queue_facts(conn, now)["line"] is None and not calls
        defaults.put(conn, "line.on", "1")
        conn.commit()
        assert merge_queue.queue_facts(conn, now)["line"] == {"unread": True} and calls == [1]
        given = {"on": True, "now": 0.0, "halted": 0, "pcs": [], "speed": {}, "running": [], "waiting": []}
        assert merge_queue.queue_facts(conn, now, line=given)["line"] is given and calls == [1]
        assert merge_queue.queue_facts(conn, now, line=None)["line"] == {"unread": True} and calls == [1]
    finally:
        conn.close()


def test_the_line_is_read_once_per_fragment_and_per_page(monkeypatch):
    import defaults
    import linestate
    import merge_band
    conn = tracker.connect()
    defaults.put(conn, "line.on", "1")
    conn.commit()
    conn.close()
    calls, real = [], linestate.safe
    monkeypatch.setattr(linestate, "safe", lambda *a, **k: calls.append(1) or real(*a, **k))
    merge_band.render_fragment(["queue", "line"], "T")
    assert len(calls) == 1
    merge_queue.render_page("T")
    assert len(calls) == 2


@pytest.mark.parametrize("on,after,want", [
    ("0", "batch", ""),                                   # 줄이 꺼지면 차례가 없다 — 그 말을 안 한다
    ("1", "batch", "무거운 시험은 PC 마다 하나씩, 머지·배치·세션 차례로 돈다. 같은 급은 온 차례다."),
    ("1", "came", "무거운 시험은 PC 마다 하나씩 돈다. 머지가 먼저이고 나머지는 온 차례다."),
])
def test_help_says_the_turn_rule_only_while_the_line_is_on(conn, on, after, want):
    import defaults
    defaults.put(conn, "line.on", on)
    defaults.put(conn, "line.after_merge", after)
    conn.commit()
    html = merge_queue.render_page("T")
    got = re.findall(r"무거운 시험은 [^<]*", html[html.index('data-fold="help"'):])
    assert got == ([want] if want else [])
