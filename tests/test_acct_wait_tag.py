"""표식 `wait:acct`(이슈 #20259 설계 4.3 끝) — 다른 대기 표식과 같은 자리에서 떼고, 안 물려주고, 같은 말로 보인다."""
import chain_state
import flow
import issues
import next_view
import resvact
import sessionlist
import tracker

ACCT = tracker.WAIT_ACCT_TAG


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def test_hand_launch_claims_the_mark(conn):
    iid = tracker.create(conn, "대기", size="M", tags=f"a,{ACCT}")
    issues._mark_doing(conn, iid)
    assert ACCT not in _tags(conn, iid)


def test_children_and_merges_do_not_carry_the_mark(conn):
    assert issues._strip_wait(f"a,{ACCT}") == "a"
    a = tracker.create(conn, "가", size="S", tags=ACCT)
    b = tracker.create(conn, "나", size="S", tags="b")
    new, err = tracker.merge_register(conn, [a, b], "합친 것", "")
    assert err is None and ACCT not in _tags(conn, new)


def test_chain_state_says_it_waits_for_room_not_broken(conn):
    iid = tracker.create(conn, "대기", size="M", tags=f"{ACCT},wait:merge")      # `why` 는 태그 순서대로 잇는다
    tracker.update(conn, iid, state="doing")
    kind = chain_state.kind_of(conn, dict(tracker.get(conn, iid)), live=set())
    assert (kind["kind"], kind["word"]) == ("wait", "예약 · 계정 여유가 돌아오면")
    assert kind["why"].startswith("계정 여유·머지 기다림")


def test_words_on_every_screen():
    assert flow._TAG_WORD[ACCT] == sessionlist._WAIT_WORD[ACCT] == "계정 여유 기다림"
    assert ACCT in next_view.RESUME_WAITS and ACCT in sessionlist.WAIT_TAGS


def test_cancelling_a_reservation_takes_the_mark_too(conn):
    """사람이 예약을 취소하면(`resvact.cancel` 진짜 길) 계정 여유 대기도 함께 걷고 「사람이 띄울 판」이 된다."""
    iid = tracker.create(conn, "대기", size="M", tags=ACCT)
    tracker.update(conn, iid, state="doing")
    assert resvact.waits_of(tracker.get(conn, iid)) == [ACCT]
    assert resvact.cancel(conn, iid, was="") == (200, "예약을 취소했다 — 내가 띄울 때까지 안 뜬다")
    tags = _tags(conn, iid)
    assert ACCT not in tags and tracker.NO_LAUNCH_TAG in tags
    assert f"{resvact.CANCEL_HEAD} 계정 여유가 돌아오면" in [r["text"] for r in tracker.logs(conn, iid)]


def test_followup_form_does_not_hand_down_the_mark(conn):
    """상세 화면 후속 폼(`handle_followup`)은 부모의 일반 태그만 물려준다 — 계정 대기를 물려받으면 여유 재개가 둘을 띄운다."""
    parent = tracker.create(conn, "부모", size="M", tags=f"관제소,{ACCT}")
    code, _body, loc = issues.handle_followup(parent, {"title": ["잔여"], "token": ["t"]})
    assert code == 200
    tags = _tags(conn, int(loc.rsplit("/", 1)[1]))
    assert ACCT not in tags and "관제소" in tags
