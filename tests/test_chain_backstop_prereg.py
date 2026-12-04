"""이슈 #1182 — 미리 등록한 사슬 판은 폭주 백스톱이 세지 않는다.

실측(2026-10-16): #1151 뒤에 사람 요청으로 14판(#1152~#1165, 각 `wait:merge`·합격선)을
미리 등록했더니 #1151 머지 재개가 「사슬이 15단」으로 #1152 를 막았다. 백스톱(`MAX_AUTO_CHAIN`)은
세션이 잔여를 만들 때마다 발사가 끝없이 잇는 것을 막는 그물이라, 세션이 뜨기 전에 합격선이 박힌
판은 그 대상이 아니다. 판별은 「합격선 기록 로그가 그 이슈의 첫 세션보다 앞선다(세션이 없으면
있기만 하면)」다 — 본문 마커만 보면 `--body-file` 로 부모 본문을 복사한 후속이 새고, 세션이 착수
때 박은 합격선은 세션보다 뒤라 새지 않는다."""
import pytest

import batch
import issues
import tracker

_SCOPE = "이 판을 닫는다\n- 밖: 다른 판은 밖"
_EARLY = "2026-01-01T00:00:00"     # 합격선 기록 시각을 세션보다 확실히 앞에 둔다(초 단위 동률 회피)


def _scope(conn, iid, at=None):
    code, text = issues.handle_scope_api(iid, _SCOPE)
    assert code == 200, text
    if at:
        conn.execute("UPDATE issue_log SET at=? WHERE issue_id=? AND text=?",
                     (at, iid, issues.SCOPE_LOG))
        conn.commit()


def _prereg_chain(conn, n=14):
    """뿌리(세션이 떴고 착수 때 합격선을 박았다) + 미리 등록한 n 판(각 wait:merge·합격선)."""
    root = tracker.create(conn, "뿌리 설계", size="M")
    tracker.add_session(conn, root, "i1x1", bg_id="deadbeef", auto_next=0,
                        model="opus", effort="high", skip_perms=1)
    _scope(conn, root)                                     # 세션 뒤 → 미리 등록 아님
    pans, prev = [], root
    for k in range(n):
        prev = tracker.create(conn, f"판 {k + 1}", size="M", parent_id=prev,
                              tags="wait:merge")
        _scope(conn, prev, at=_EARLY)
        pans.append(prev)
    return root, pans


@pytest.fixture
def quiet(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "PUSH_STATE_PATH", str(tmp_path / "push-state.json"))


# ── 갈래 1: 미리 등록한 사슬은 머지 재개가 발사까지 간다 ────────────────────────

def test_merge_resume_launches_first_preregistered_pan(conn, quiet, _isolate_dispatch_run_claude):
    root, pans = _prereg_chain(conn)
    assert len(tracker.chain_of(conn, pans[0])) == 15          # 전제: 실측과 같은 15단
    n, summary = batch.resume_on_merge(root, "095e80898abc", conn=conn)
    assert n == 1, summary
    assert f"#{pans[0]} launched" in summary
    assert len(_isolate_dispatch_run_claude) == 1


def test_merge_resume_keeps_launching_down_the_preregistered_chain(conn, quiet,
                                                                   _isolate_dispatch_run_claude):
    """판 k 가 떠서(세션 행이 생긴 뒤) 머지되면 판 k+1 도 뜬다 — 이미 뜬 미리 등록 판도 안 센다."""
    root, pans = _prereg_chain(conn)
    batch.resume_on_merge(root, "aaaaaaa", conn=conn)
    for k in range(len(pans) - 1):
        tracker.update(conn, pans[k], state="done")
        n, summary = batch.resume_on_merge(pans[k], f"{k:07d}", conn=conn)
        assert n == 1, (k, summary)
    assert len(_isolate_dispatch_run_claude) == len(pans)


def test_preregistered_pans_are_excluded_from_the_count(conn):
    root, pans = _prereg_chain(conn)
    assert issues._backstop_chain_len(conn, pans[-1]) == (1, 14)


# ── 갈래 2: 세션이 만든 합격선 없는 후속은 여전히 12단에서 막힌다 ────────────────

def test_session_followups_without_scope_still_stop_at_the_limit(conn, _isolate_dispatch_run_claude):
    """미리 등록한 사슬 끝 판의 세션이 issue-followup 으로 잔여를 잇는다 — 그 후속은 센다.
    뿌리 1 + 후속 11 = 12단에서 접힌다(미리 등록 14판은 빼고 센다)."""
    root, pans = _prereg_chain(conn)
    prev = pans[-1]
    for k in range(issues.MAX_AUTO_CHAIN - 2):
        prev = tracker.create(conn, f"후속 {k + 1}", size="S", parent_id=prev)
    line = issues._auto_launch(conn, prev, {}, auto_next=False)
    assert line.startswith("launched"), line                    # 11단은 뜬다
    nxt = tracker.create(conn, "후속 마지막", size="S", parent_id=prev)
    line = issues._auto_launch(conn, nxt, {}, auto_next=False)
    assert line.startswith("launch-skipped: 사슬이 12단"), line
    assert "미리 등록한 판 14개" in line
    assert len(_isolate_dispatch_run_claude) == 1


def test_scope_set_by_its_own_session_does_not_exempt(conn, _isolate_dispatch_run_claude):
    """반대 상태 — 세션이 착수 때 자기 이슈에 박은 합격선(세션보다 뒤)은 예외가 아니다. 모든 회차
    세션이 그렇게 하므로 이것이 새면 백스톱이 통째로 꺼진다."""
    prev = tracker.create(conn, "0단", size="M")
    for k in range(1, issues.MAX_AUTO_CHAIN):
        tracker.add_session(conn, prev, f"s{k}", bg_id=f"{k:08x}")
        _scope(conn, prev)
        conn.execute("UPDATE issue_log SET at='2099-01-01T00:00:00' WHERE issue_id=? AND text=?",
                     (prev, issues.SCOPE_LOG))
        conn.commit()
        prev = tracker.create(conn, f"{k}단", size="M", parent_id=prev)
    assert issues._backstop_chain_len(conn, prev) == (issues.MAX_AUTO_CHAIN, 0)
    line = issues._auto_launch(conn, prev, {}, auto_next=False)
    assert line.startswith("launch-skipped: 사슬이 12단 — 폭주 백스톱"), line
    assert _isolate_dispatch_run_claude == []


def test_body_marker_copied_without_scope_log_does_not_exempt(conn, _isolate_dispatch_run_claude):
    """반대 상태 — 부모 본문을 --body-file 로 베낀 후속은 합격선 마커를 달고 오지만 합격선 기록이 없다."""
    body = issues.apply_scope("잔여", _SCOPE)
    prev = tracker.create(conn, "0단", size="M", body=body)
    for k in range(1, issues.MAX_AUTO_CHAIN):
        prev = tracker.create(conn, f"{k}단", size="M", parent_id=prev, body=body)
    assert issues.has_scope(tracker.get(conn, prev)["body"])
    line = issues._auto_launch(conn, prev, {}, auto_next=False)
    assert line.startswith("launch-skipped"), line
    assert _isolate_dispatch_run_claude == []


def test_scope_block_removed_from_body_is_counted_again(conn):
    """반대 상태 — 미리 박았던 합격선 구획을 사람이 본문에서 지웠으면 더는 미리 등록 판이 아니다
    (handoff 갈림길도 `has_scope` 로 「합격선 없는 이슈」로 본다 — 두 판정이 같은 잣대여야 한다)."""
    root, pans = _prereg_chain(conn, n=2)
    tracker.update(conn, pans[-1], body="합격선을 지웠다")
    assert issues._backstop_chain_len(conn, pans[-1]) == (2, 1)


def test_pan_sessions_that_scope_their_own_children_are_counted(conn, _isolate_dispatch_run_claude):
    """한 단계 규칙(독립 리뷰 I1) — 판 k 의 세션이 자식 k+1 을 만들고 곧바로 issue-scope 를 박는 일을
    되풀이하면 자식은 모두 「세션 전 합격선」이다. 박은 세션이 같은 트리의 미리 등록 후보 판에 붙어
    있으면 세어서, 12단에서 여전히 막힌다."""
    prev = tracker.create(conn, "0단", size="M")
    tracker.add_session(conn, prev, "s0", bg_id="a0000000")
    for k in range(1, issues.MAX_AUTO_CHAIN):
        child = tracker.create(conn, f"{k}단", size="M", parent_id=prev,
                               body=issues.apply_scope("", _SCOPE))
        tracker.add_log(conn, child, issues.SCOPE_LOG,
                        src=("cli", "issue-scope", f"a{k - 1:07d}"))     # 부모 판 세션이 박았다
        conn.execute("UPDATE issue_log SET at=? WHERE issue_id=?", (_EARLY, child))
        conn.commit()
        tracker.add_session(conn, child, f"s{k}", bg_id=f"a{k:07d}")
        prev = child
    nxt = tracker.create(conn, "12단", size="M", parent_id=prev, body=issues.apply_scope("", _SCOPE))
    tracker.add_log(conn, nxt, issues.SCOPE_LOG, src=("cli", "issue-scope", f"a{issues.MAX_AUTO_CHAIN - 1:07d}"))
    counted, prereg = issues._backstop_chain_len(conn, nxt)
    assert prereg == 1 and counted == issues.MAX_AUTO_CHAIN    # 첫 자식(뿌리 세션이 박음)만 뺀다
    tracker.update(conn, nxt, body="")                         # 실행 가능 판정은 마지막 판으로
    line = issues._auto_launch(conn, nxt, {}, auto_next=False)
    assert line.startswith("launch-skipped"), line


def test_a_chain_registered_by_a_session_outside_the_tree_stays_exempt(conn):
    """반대 상태 — 실측 모양: 트리 밖 이슈(#1141)의 세션이 뿌리 뒤 판들을 등록하고 합격선을 박았다."""
    outside = tracker.create(conn, "밖 이슈", size="M")
    tracker.add_session(conn, outside, "o1", bg_id="9b8b9ff3")
    root = tracker.create(conn, "뿌리", size="M")
    prev = root
    for k in range(14):
        prev = tracker.create(conn, f"판 {k + 1}", size="M", parent_id=prev,
                              body=issues.apply_scope("", _SCOPE))
        tracker.add_log(conn, prev, issues.SCOPE_LOG, src=("cli", "issue-scope", "9b8b9ff3"))
    assert issues._backstop_chain_len(conn, prev) == (1, 14)
