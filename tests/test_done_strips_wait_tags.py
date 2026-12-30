"""완료 전이가 재개 대기 표식 셋을 뗀다(이슈 #759 항목 2).

`tracker.update` 의 완료 전이는 결정 재개 표식(`wait:decision`, 이슈 #580)만
떼고 push·머지 재개 표식(`wait:push`·`wait:merge`)은 남겼다. 두 재개 경로는
`done` 만 거르고 태그로 대상을 고르므로(`batch.push_waiters`·`merge_waiters`),
닫힌 이슈가 다시 열리면 다음 push·머지가 그 이슈에 세션을 띄운다. 라이브
DB 에 닫힌 채 표식이 남은 이슈가 8건 있었다.

양 상태로 잰다 — 떼는 갈래마다 표식을 남겨야 하는 짝(완료가 아닌 전이,
done→done 재호출, 닫지 않는 폼 저장)을 둔다. 라이브 DB·발행은
`tests/conftest.py` 의 autouse 가 이미 막는다."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import issues
import tracker

WAITS = ("wait:decision", "wait:push", "wait:merge", "wait:slot", "wait:acct", "wait:api", "wait:pc")


def _tags(conn, iid):
    return tracker.get(conn, iid)["tags"]


def _raw_tags(conn, iid, tags):
    """`norm_tags` 를 거치지 않고 태그열을 박는다 — 라이브에 남은 옛 행
    (#490 `관제소,wait:push,wait:push`)처럼 정규화 밖에서 쓰인 값을 흉내 낸다."""
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (tags, iid))
    conn.commit()


def test_the_names_match_the_resume_paths():
    """tracker 는 batch 를 import 할 수 없어 이름을 한 번 더 적는다 — 두 자리가
    어긋나면 떼는 쪽과 깨우는 쪽이 서로 다른 태그를 본다. `wait:slot` 은
    tracker 가 이름의 주인이다(이슈 #768 — batch.resume_on_slot 이 이 상수를 읽는다)."""
    assert set(tracker.WAIT_TAGS_DROPPED_ON_DONE) == {
        tracker.WAIT_DECISION_TAG, batch.WAIT_PUSH_TAG, batch.WAIT_MERGE_TAG,
        tracker.WAIT_SLOT_TAG, *tracker.LINE_TAGS, tracker.WAIT_PC_TAG, tracker.NO_LAUNCH_TAG}


def test_done_strip_set_equals_the_inheritance_wait_set():
    """완료 전이가 떼는 집합과 사슬 승계가 벗기는 대기 표식 집합은 같다(이슈
    #768 spec §11) — 한쪽에만 넣으면 닫은 이슈에 낡은 표식이 남거나 자식이
    부모의 대기를 물려받는다. 띄우지 말라는 손 발사 표식(`hold:no-launch`, 이슈 #1481)은 재개 대기
    표식이 아니라 `WAIT_TAGS`(세션 목록의 기계 대기 표시도 읽는다)에는 없지만, 승계(`_strip_wait`)도
    완료 전이도 뗀다 — 그래서 두 집합의 차이는 그 하나다."""
    assert set(issues.WAIT_TAGS) | {tracker.NO_LAUNCH_TAG} == set(tracker.WAIT_TAGS_DROPPED_ON_DONE)
    assert issues._strip_wait(",".join(tracker.WAIT_TAGS_DROPPED_ON_DONE)) == ""


# ── 떼는 갈래 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("tag", WAITS)
def test_done_transition_drops_each_wait_tag(conn, tag):
    iid = tracker.create(conn, "닫는다", tags=f"a,{tag},b", size="M")
    assert tracker.update(conn, iid, state="done")
    assert _tags(conn, iid) == "a,b"


def test_done_transition_drops_all_three_and_keeps_the_rest_in_order(conn):
    iid = tracker.create(conn, "셋 다", size="M",
                         tags="z,wait:push,a,wait:decision,m,wait:merge,b")
    assert tracker.update(conn, iid, state="done")
    assert _tags(conn, iid) == "z,a,m,b"


def test_duplicated_wait_tags_are_all_removed(conn):
    """하나만 떼면 남은 하나가 다시 열린 뒤 발사를 부른다."""
    iid = tracker.create(conn, "중복", size="M")
    _raw_tags(conn, iid, "관제소,wait:push,wait:push")
    assert tracker.update(conn, iid, state="done")
    assert _tags(conn, iid) == "관제소"


def test_done_with_tags_in_the_same_call_strips_that_value(conn):
    """편집 폼은 태그와 상태를 한 번에 쓴다 — 폼 값에서 떼야 한다."""
    iid = tracker.create(conn, "폼으로 닫는다", tags="x", size="M")
    assert tracker.update(conn, iid, state="done",
                          tags="a,wait:push,b,wait:merge,wait:decision")
    assert _tags(conn, iid) == "a,b"


# ── 남기는 짝 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("src,dst", [("open", "doing"), ("doing", "open"),
                                     ("open", "hold"), ("hold", "open"),
                                     ("doing", "hold")])
def test_other_transitions_keep_the_wait_tags(conn, src, dst):
    kept = "a,wait:push,wait:merge,wait:decision"
    iid = tracker.create(conn, "안 닫는다", state=src, tags=kept, size="M")
    assert tracker.update(conn, iid, state=dst)
    assert _tags(conn, iid) == kept


def test_non_done_with_tags_in_the_same_call_keeps_that_value(conn):
    """같은 폼이 닫지 않고 저장하면 사람이 적은 표식이 그대로 선다."""
    iid = tracker.create(conn, "폼으로 저장", tags="x", size="M")
    assert tracker.update(conn, iid, state="open",
                          tags="a,wait:push,wait:merge")
    assert _tags(conn, iid) == "a,wait:push,wait:merge"


def test_done_again_is_not_a_transition(conn):
    iid = tracker.create(conn, "이미 닫힘", state="done", size="M")
    _raw_tags(conn, iid, "a,wait:push,wait:merge")
    assert tracker.update(conn, iid, state="done")
    assert _tags(conn, iid) == "a,wait:push,wait:merge"


def test_untagged_and_look_alike_tags_are_untouched(conn):
    """이름이 비슷한 태그는 표식이 아니다 — 쉼표로 쪼갠 태그 전체를 비교한다
    (부분 문자열로 재면 남의 태그를 뗀다)."""
    plain = tracker.create(conn, "태그 없음", size="M")
    assert tracker.update(conn, plain, state="done")
    assert _tags(conn, plain) == ""
    alike = "wait:push-later,WAIT:MERGE,wait:pushx"
    look = tracker.create(conn, "비슷한 태그", tags=alike, size="M")
    assert tracker.update(conn, look, state="done")
    assert _tags(conn, look) == alike


# ── 닫았다 다시 연 이슈를 다음 push·머지가 깨우지 않는다 ──────────────

@pytest.fixture()
def launches(monkeypatch):
    """`issues._auto_launch` 대역 — 발사한 이슈 번호를 모으고 성공 줄을 낸다."""
    got = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: got.append(iid)
                        or "launched · ab12cd34 (재개)")
    return got


def test_reopened_issue_is_not_launched_by_the_next_push(conn, launches,
                                                         tmp_path, monkeypatch):
    """짝(닫지 않은 대기 이슈)이 같은 push 에 뜨는지도 잰다 — 경로 자체가
    죽어서 초록이면 안 된다."""
    monkeypatch.setattr(batch, "PUSH_STATE_PATH",
                        str(tmp_path / "push-state.json"))
    reopened = tracker.create(conn, "닫았다 다시 연다", tags="wait:push,repo:edge", size="M")   # 저장소를 정한 대기(이슈 #20179 판 2)
    waiting = tracker.create(conn, "대기 중", tags="wait:push,repo:edge", size="M")
    tracker.update(conn, reopened, state="done")
    tracker.update(conn, reopened, state="open")
    batch.resume_on_push(tip="aaa1111")                    # 기준선
    n, _ = batch.resume_on_push(tip="bbb2222")
    assert launches == [waiting]
    assert n == 1
    assert _tags(conn, reopened) == "repo:edge"


def test_reopened_child_is_not_launched_by_the_parent_merge(conn, launches):
    parent = tracker.create(conn, "부모", size="M")
    reopened = tracker.create(conn, "닫았다 다시 연 자식", tags="wait:merge",
                              parent_id=parent, size="M")
    waiting = tracker.create(conn, "대기 중 자식", tags="wait:merge",
                             parent_id=parent, size="M")
    tracker.update(conn, reopened, state="done")
    tracker.update(conn, reopened, state="open")
    n, _ = batch.resume_on_merge(parent, "abc1234")
    assert launches == [waiting]
    assert n == 1
    assert _tags(conn, reopened) == ""
