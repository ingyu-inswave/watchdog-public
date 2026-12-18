"""열린 결정 숫자가 남의 물음을 안 센다(이슈 #20494 판 2 Task 3, M-3) — 요청의 물음은 「받은 사람이 나이고 `waiting`」인 동안만 내가 답할 것이다.
되물음(`asked_back`)이면 담당이 물은 사람이라 담당만 보면 물은 사람의 숫자가 다시 오른다(controller 판정 5). 세는 자리는 모두 한 함수
`askcopy.not_to_answer` 를 거친다 — 자리마다 시험을 둔다(브리핑·맨 위 카드는 각 플러그인 `tests/` 에 있다)."""
import datetime

import pytest

import askcopy
import decisions
import flow_view
import menucount
import next_action
import sessionlist
import tracker
from ask_copy_fixture import apply_changes, console_at, send_changes, set_state, at

ASK = 5001


@pytest.fixture
def alice_db(tmp_path):
    c = console_at(tmp_path / "alice.db", "alice")
    yield c
    c.close()


@pytest.fixture
def bob_db(tmp_path):
    c = console_at(tmp_path / "bob.db", "bob")
    yield c
    c.close()


@pytest.fixture
def sent(alice_db, bob_db):
    """alice 가 bob 에게 물음 셋을 보냈다 — 두 콘솔이 같은 일지 줄을 받는다."""
    changes = send_changes(ASK, "alice", "bob", 3)
    apply_changes(alice_db, changes, "alice")
    apply_changes(bob_db, changes, "bob")
    return changes


def to_asked_back(alice_db, bob_db):
    """bob 이 되물었다 — 공이 alice 에게 돌아가고(담당 alice) 열린 물음은 그대로 남는다."""
    for conn in (alice_db, bob_db):
        set_state(conn, ASK, "asked_back", turned_at=at(1))
        conn.execute("UPDATE issue SET assignee='alice' WHERE id=?", (ASK,))
        conn.commit()


def test_open_questions_count_only_for_the_receiver_while_waiting(alice_db, bob_db, sent):
    assert menucount.decision_count(alice_db).n == 0 and menucount.decision_count(bob_db).n == 3
    to_asked_back(alice_db, bob_db)
    assert menucount.decision_count(alice_db).n == 0 and menucount.decision_count(bob_db).n == 0


def test_viewer_and_plain_issue(tmp_path, sent):
    carol = console_at(tmp_path / "carol.db", "carol")
    try:
        apply_changes(carol, sent, "carol")
        assert menucount.decision_count(carol).n == 0                # 볼 수만 있는 사람
        plain = tracker.create(carol, "그냥 이슈", size="S")
        tracker.add_decision(carol, plain, title="내 물음", body="b", options=())
        assert menucount.decision_count(carol).n == 1                # 요청이 아닌 이슈의 결정은 그대로 센다
    finally:
        carol.close()


def test_not_to_answer_is_one_shared_set(alice_db, bob_db, sent, tmp_path):
    assert askcopy.not_to_answer(alice_db) == {ASK} and askcopy.not_to_answer(bob_db) == frozenset()
    assert askcopy.not_to_answer(alice_db, [ASK, 9]) == {ASK} and askcopy.not_to_answer(alice_db, []) == frozenset()
    to_asked_back(alice_db, bob_db)
    assert askcopy.not_to_answer(bob_db) == {ASK}
    plain = tracker.connect(str(tmp_path / "plain.db"))
    try:
        assert askcopy.not_to_answer(plain) == frozenset()           # 합류하지 않은 DB 에는 표가 없다
    finally:
        plain.close()


def test_open_decision_counts_follow_the_same_rule(alice_db, bob_db, sent):
    assert tracker.open_decision_counts(alice_db) == {} and tracker.open_decision_counts(bob_db) == {ASK: 3}
    assert tracker.open_decision_counts(bob_db, pending_only=True) == {ASK: 3}
    to_asked_back(alice_db, bob_db)
    assert tracker.open_decision_counts(bob_db) == {}


def test_next_action_pending_decisions(alice_db, bob_db, sent):
    assert next_action.pending_decisions(alice_db, ASK) == []
    assert len(next_action.pending_decisions(bob_db, ASK)) == 3
    to_asked_back(alice_db, bob_db)
    assert next_action.pending_decisions(bob_db, ASK) == []


def test_session_signals_do_not_wait_on_others_questions(alice_db, bob_db, sent):
    rnd = sessionlist.Round(ASK, 1, 1, "", "", "", "2000-01-01T00:00:00", "")
    kw = dict(registry=None, now=datetime.datetime.now(), issue=None, issue_live=False, latest=False)
    assert sessionlist.collect(alice_db, rnd, **kw).open_decisions == ()
    assert len(sessionlist.collect(bob_db, rnd, **kw).open_decisions) == 3


def test_decision_board_material(alice_db, bob_db, sent):
    assert flow_view._dec_data(alice_db, ASK, False) is None
    assert len(flow_view._dec_data(bob_db, ASK, False)["rows"]) == 3


def test_decisions_page_lists_only_questions_to_answer(alice_db, bob_db, sent, monkeypatch):
    def page(conn):          # render_page 는 연결을 스스로 열고 닫는다 — 시험 연결을 대신 내준다
        monkeypatch.setattr(tracker, "connect", lambda *a, **k: conn)
        return decisions.render_page("tok", {})
    assert "물음 1" not in page(alice_db)
    assert "물음 1" in page(bob_db)
