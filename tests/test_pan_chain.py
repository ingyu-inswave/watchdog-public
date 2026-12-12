"""이슈 #1016 — 긴 트랙 판 사슬 자동 이어가기.

D2: 분할 사슬의 판은 한 번도 발사되지 않은 채 머지·push 재개로 뜬다. 자기 이력만
보면 옵션이 `{}` 라 설정 기본값(skip_perms 0)으로 떠 무인 세션이 권한 프롬프트에
걸린다 — 재개 옵션은 그 이슈 발사분 → 조상 발사분 → 종전 폴백 순으로 고른다. 머지
수리 행(`origin='repair'`)의 권한 우회는 여전히 승계되지 않는다(#841).

D4: 다음 판이 `wait:merge` 면 닫기가 아니라 머지가 그 판을 띄운다 — 발사문이
merge-request 를 먼저 시킨다."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import issues
from helpers import capture_notes
import tracker


@pytest.fixture
def got(tmp_path, monkeypatch):
    """`_auto_launch` 가 받은 (iid, last, kw) 를 모은다."""
    monkeypatch.setattr(batch, "PUSH_STATE_PATH",
                        str(tmp_path / "push-state.json"))
    out = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: out.append((iid, last, kw))
                        or "launched · ab12cd34 (재개)")
    capture_notes(monkeypatch)
    return out


def _chain(conn, wait):
    """뿌리(발사분: opus·high·skip_perms·auto_next) + 한 번도 안 뜬 판 2."""
    root = tracker.create(conn, "[1/2] 설계", size="M")
    tracker.add_session(conn, root, "i1x1", bg_id="deadbeef", auto_next=1,
                        model="opus", effort="high", skip_perms=1)
    child = tracker.create(conn, "[2/2] 판", size="M", parent_id=root,
                           tags=wait)
    return root, child


def _push(tips=("a" * 40, "b" * 40)):
    batch.resume_on_push(tip=tips[0])                       # 기준선
    return batch.resume_on_push(tip=tips[1])


def test_merge_resume_inherits_ancestor_launch_options(conn, got):
    root, child = _chain(conn, "wait:merge")
    n, _ = batch.resume_on_merge(root, "abc1234def", conn=conn)
    assert n == 1
    (iid, last, kw), = got
    assert iid == child
    assert last["model"] == "opus" and last["effort"] == "high"
    assert last["skip_perms"] == 1
    assert kw["auto_next"] is True


def test_push_resume_inherits_ancestor_launch_options(conn, got):
    _root, child = _chain(conn, "wait:push,repo:edge")         # 저장소를 정한 대기(이슈 #20179 판 2)
    n, _ = _push()
    assert n == 1
    (iid, last, kw), = got
    assert iid == child
    assert last["model"] == "opus" and last["skip_perms"] == 1
    assert kw["auto_next"] is True


def test_resume_prefers_own_launch_row_over_ancestor(conn, got):
    root, child = _chain(conn, "wait:merge")
    tracker.add_session(conn, child, "i2x1", bg_id="cafebabe", auto_next=0,
                        model="sonnet", effort="low", skip_perms=0)
    batch.resume_on_merge(root, "abc1234def", conn=conn)
    (_iid, last, kw), = got
    assert last["model"] == "sonnet" and not last["skip_perms"]
    assert kw["auto_next"] is False


def test_resume_does_not_inherit_repair_row(conn, got):
    root = tracker.create(conn, "[1/2] 설계", size="M")
    tracker.add_session(conn, root, "i1rp", bg_id="feedface", auto_next=1,
                        model="opus", skip_perms=1, origin="repair")
    tracker.create(conn, "[2/2] 판", size="M", parent_id=root,
                   tags="wait:merge")
    batch.resume_on_merge(root, "abc1234def", conn=conn)
    (_iid, last, kw), = got
    assert not last.get("skip_perms")
    assert kw["auto_next"] is False


# ── D4: 다음 판이 머지를 기다리면 발사문이 merge-request 를 먼저 시킨다 ──

def test_followup_block_next_pan_waiting_merge_says_register_merge_first():
    out = issues.followup_block(7, 70, True, next_pan=8, next_wait="merge")
    assert "merge-request" in out.split("다음 판 #8 이 이미 등록돼")[1]
    assert "#8" in out and "머지가 끝나면" in out
    assert "닫기가 다음 판 안내·이어발사를 잇는다" not in out


def test_followup_block_next_pan_waiting_push_says_after_push_batch():
    out = issues.followup_block(7, 70, True, next_pan=8, next_wait="push")
    assert "다음 판 #8 은 다음 push 배치 뒤에 자동으로 뜬다" in out
    assert "닫기가 다음 판 안내·이어발사를 잇는다" not in out


def test_followup_block_next_pan_without_wait_keeps_old_text():
    out = issues.followup_block(7, 70, True, next_pan=8, next_wait="")
    assert out == issues.followup_block(7, 70, True, next_pan=8)
    assert "닫기가 다음 판 안내·이어발사를 잇는다" in out


def test_auto_launch_passes_next_wait(conn, monkeypatch):
    capture_notes(monkeypatch)
    pan1 = tracker.create(conn, "[1/2] 설계", size="M")
    pan2 = tracker.create(conn, "[2/2] 판", size="M", parent_id=pan1,
                          tags="wait:merge")
    prompts = []
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda prompt, *a, **kw: prompts.append(prompt)
                        or ("lbl", 0, "backgrounded · 0a1b2c34 · x"))
    line = issues._auto_launch(conn, pan1, {}, auto_next=False, why="시험")
    assert line.startswith("launched"), line
    assert f"다음 판 #{pan2} 은 이 판 머지가 끝나면 자동으로 뜬다" in prompts[0]


def test_auto_launch_ignores_wait_of_sibling_next_pan(conn, monkeypatch):
    """다음 판이 자식이 아니라 형제면 그 판의 `wait:merge` 는 이 판 머지로 안 깨어난다
    (`merge_waiters` 는 머지된 이슈의 자식만 본다) — 종전 문구를 싣는다."""
    capture_notes(monkeypatch)
    root = tracker.create(conn, "뿌리", size="M")
    pan = tracker.create(conn, "판 가", size="M", parent_id=root)
    sib = tracker.create(conn, "판 나", size="M", parent_id=root,
                         tags="wait:merge")
    prompts = []
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda prompt, *a, **kw: prompts.append(prompt)
                        or ("lbl", 0, "backgrounded · 0a1b2c34 · x"))
    line = issues._auto_launch(conn, pan, {}, auto_next=False, why="시험")
    assert line.startswith("launched"), line
    assert f"다음 판 #{sib} 이 이미 등록돼" in prompts[0]
    assert "닫기가 다음 판 안내·이어발사를 잇는다" in prompts[0]
    assert "머지가 끝나면 자동으로 뜬다" not in prompts[0]
