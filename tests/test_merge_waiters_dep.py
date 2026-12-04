"""이슈 #1184 — 머지 재개가 `parent_id` 없이 선행(`issue_dep`)만 걸린 `wait:merge`
사슬도 깨운다.

#1139 구현 사슬(#1178→#1181)은 `wait:merge` 태그와 선행만 달고 부모를 비운 채
등록됐다. 머지 재개(`batch.merge_waiters`)가 머지된 이슈의 자식만 봐서 #1178
머지 뒤 깨울 후보가 0건이었고, 로그·알림 없이 #1179 가 안 떴다.

고친 뒤: 머지된 이슈를 확정 선행(proposed=0)으로 건 `wait:merge` 이슈도 깨운다.
다른 미완 선행이 남은 대기자는 띄우지 않고 그 사유를 로그에 남긴다 — 조용히
빠지지 않는다."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import issues
from helpers import capture_notes
import tracker


@pytest.fixture
def got(monkeypatch):
    """`_auto_launch` 가 받은 이슈 번호를 모은다(발사는 흉내만)."""
    out = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: out.append(iid)
                        or "launched · ab12cd34 (재개)")
    capture_notes(monkeypatch)
    return out


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def _log_text(conn, iid):
    return "\n".join(r["text"] for r in tracker.logs(conn, iid))


def test_dep_only_chain_wakes_next_pan(conn, got):
    """#1178→#1179 재현 — 부모 없이 선행 + wait:merge 로 묶인 사슬은 앞 판 머지로
    다음 판 **하나만** 뜬다(그다음 판은 자기 선행이 머지될 때 뜬다)."""
    a = tracker.create(conn, "판 A", size="M")
    b = tracker.create(conn, "판 B", size="M", tags="wait:merge")
    c = tracker.create(conn, "판 C", size="M", tags="wait:merge")
    assert tracker.add_dep(conn, b, a) is None
    assert tracker.add_dep(conn, c, b) is None

    n, _ = batch.resume_on_merge(a, "8a47e23c2abc", conn=conn)

    assert (n, got) == (1, [b])
    assert "wait:merge" not in _tags(conn, b)
    assert "[머지 재개]" in _log_text(conn, b)
    assert "wait:merge" in _tags(conn, c)


def test_waiter_with_other_open_dep_is_held_and_logged(conn, got):
    """다른 미완 선행이 남은 대기자는 띄우지 않되, 조용히 넘기지 않고 사유를 남긴다."""
    a = tracker.create(conn, "판 A", size="M")
    x = tracker.create(conn, "다른 선행", size="M")
    b = tracker.create(conn, "판 B", size="M", tags="wait:merge")
    tracker.add_dep(conn, b, a)
    tracker.add_dep(conn, b, x)

    n, summary = batch.resume_on_merge(a, "abc1234def", conn=conn)

    assert (n, got) == (0, [])
    assert "wait:merge" in _tags(conn, b)
    text = _log_text(conn, b)
    assert "[머지 재개 보류]" in text and f"#{x}" in text
    assert f"#{b}" in summary


def test_held_waiter_wakes_when_last_dep_merges(conn, got):
    """선행 둘 중 먼저 머지된 쪽이 done 이 된 뒤 나머지가 머지되면 그때 뜬다."""
    a = tracker.create(conn, "판 A", size="M")
    x = tracker.create(conn, "다른 선행", size="M")
    b = tracker.create(conn, "판 B", size="M", tags="wait:merge")
    tracker.add_dep(conn, b, a)
    tracker.add_dep(conn, b, x)
    batch.resume_on_merge(a, "abc1234def", conn=conn)
    tracker.update(conn, a, state="done")

    n, _ = batch.resume_on_merge(x, "fed4321cba", conn=conn)

    assert (n, got) == (1, [b])


def test_proposed_dep_is_not_a_waiter(conn, got):
    """AI 가 제안만 하고 사람이 승인 안 한 선행(proposed=1)으로는 깨우지 않는다."""
    a = tracker.create(conn, "판 A", size="M")
    b = tracker.create(conn, "판 B", size="M", tags="wait:merge")
    tracker.add_dep(conn, b, a)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=?", (b,))
    conn.commit()

    n, _ = batch.resume_on_merge(a, "abc1234def", conn=conn)

    assert (n, got) == (0, [])


def test_child_and_dep_on_same_issue_launches_once(conn, got):
    """수습 뒤 모양(부모 + 선행 둘 다 앞 판) — 한 번만 뜬다."""
    a = tracker.create(conn, "판 A", size="M")
    b = tracker.create(conn, "판 B", size="M", parent_id=a, tags="wait:merge")
    tracker.add_dep(conn, b, a)

    n, _ = batch.resume_on_merge(a, "abc1234def", conn=conn)

    assert (n, got) == (1, [b])


def test_untagged_dependent_is_not_woken(conn, got):
    """선행만 걸고 wait:merge 를 안 단 이슈는 종전대로 머지로 깨우지 않는다."""
    a = tracker.create(conn, "판 A", size="M")
    b = tracker.create(conn, "판 B", size="M")
    tracker.add_dep(conn, b, a)

    n, _ = batch.resume_on_merge(a, "abc1234def", conn=conn)

    assert (n, got) == (0, [])


def test_launch_prompt_names_dep_sibling_next_pan_as_merge_woken(conn, monkeypatch):
    """발사문의 「다음 판은 이 판 머지가 끝나면 뜬다」 안내도 같은 판정을 쓴다 — 형제라도
    이 판을 선행으로 건 wait:merge 판이면 그 안내가 선다(머지 재개가 실제로 깨우므로)."""
    capture_notes(monkeypatch)
    root = tracker.create(conn, "뿌리", size="M")
    pan = tracker.create(conn, "판 가", size="M", parent_id=root)
    sib = tracker.create(conn, "판 나", size="M", parent_id=root,
                         tags="wait:merge")
    tracker.add_dep(conn, sib, pan)
    prompts = []
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda prompt, *a, **kw: prompts.append(prompt)
                        or ("lbl", 0, "backgrounded · 0a1b2c34 · x"))
    line = issues._auto_launch(conn, pan, {}, auto_next=False, why="시험")
    assert line.startswith("launched"), line
    assert f"다음 판 #{sib} 은 이 판 머지가 끝나면 자동으로 뜬다" in prompts[0]
