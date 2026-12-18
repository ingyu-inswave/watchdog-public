"""팀원 요청의 알림 하나·기한 알림(이슈 #20494 판 2 Task 3, 설계서 7.2) — 요청 하나가 한 차례에 알림 하나만 울리고(이슈·결정 줄이 같은
묶음에서 먼저 와도), 볼 수만 있는 사람에게는 없고, 보통 팀 이슈의 알림은 그대로이며, 기한 알림은 갈래마다 한 번이다."""
import pytest

import askcopy
import batch
import notify
import team_fixture
import teampull
import tracker
from ask_copy_fixture import (apply_changes, at, console, issue_data, _ch, decision_data, page, pull_page, send_changes, send_page,
                              today_at, turn_page)

ASK = 5001
FUTURE = "2099-01-02T09:30:00"      # 오늘이 아닌 날 — 절대 날짜지만 비교 대상이 아니라 「먼 날」 표지다


@pytest.fixture
def emitted(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: got.append({"kind": kind, "title": title, **kw}) or (True, ""))
    return got


@pytest.fixture
def other_pushes(monkeypatch):
    """결정 알림 길(`batch.push_new_decision`)과 결정 재개(`batch.resume_on_decision`) — 요청에는 안 불려야 한다."""
    got = []
    monkeypatch.setattr(batch, "push_new_decision", lambda *a, **k: got.append(("decision", a)))
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: got.append(("resume", a)))
    return got


@pytest.fixture
def bob_console():
    c = console("bob")
    yield c
    c.close()


@pytest.fixture
def alice_console():
    c = console("alice")
    yield c
    c.close()


@pytest.fixture
def carol_console():
    c = console("carol")
    yield c
    c.close()


@pytest.fixture
def joined():
    c = console("alice")
    yield c
    c.close()


@pytest.mark.parametrize("order", ["issue_first", "ask_first"])
def test_one_notice_whatever_the_row_order(bob_console, emitted, other_pushes, order):
    pull_page(bob_console, send_page(iid=ASK, frm="alice", to="bob", questions=3, due=today_at("17:00"), order=order))
    assert [e["title"] for e in emitted] == [f"#{ASK} alice 님이 물었다 · 물음 3개 · 17:00까지"]
    assert [e["gist"] for e in emitted] == ["alice 님이 물었다 · 물음 3개 · 17:00까지"]     # 이슈별 묶음 안의 제목 줄은 번호 없이
    assert other_pushes == []                                  # 「결정 필요」도 「담당이 나에게」도 안 나갔다
    e = emitted[0]
    assert e["issue_id"] == ASK and e["dedup"].startswith(f"ask:{ASK}:") and e["url"].endswith(f"/issues/{ASK}")


def test_person_name_replaces_login_and_other_day_shows_date(bob_console, emitted):
    bob_console.execute("INSERT INTO team_person(login, name, updated) VALUES ('alice', '이상민', 'x')")
    bob_console.commit()
    pull_page(bob_console, send_page(iid=ASK, frm="alice", to="bob", questions=1, due=FUTURE))
    assert [e["title"] for e in emitted] == [f"#{ASK} 이상민 님이 물었다 · 물음 1개 · 01-02 09:30까지"]


def test_no_due_drops_that_part(bob_console, emitted):
    pull_page(bob_console, send_page(iid=ASK, frm="alice", to="bob", questions=2))
    assert [e["title"] for e in emitted] == [f"#{ASK} alice 님이 물었다 · 물음 2개"]


def test_asker_gets_one_notice_and_no_assignee_notice(alice_console, emitted, other_pushes):
    pull_page(alice_console, send_page(iid=ASK, frm="alice", to="bob", questions=3))      # 내가 보낸 요청이 먼저 사본에 있다
    emitted.clear()
    answered = turn_page(ASK, "bob", "answered", turned_at=at(1),
                         items=[{"seq": k, "kind": "fact", "round": 1} for k in (1, 2, 3)])
    pull_page(alice_console, answered)
    assert [e["title"] for e in emitted] == [f"#{ASK} bob 님이 답했다 · 답 3개"]
    assert other_pushes == []
    for state, title in (("asked_back", "bob 님이 되물었다"), ("declined", "bob 님이 답하지 못한다고 했다")):
        emitted.clear()
        pull_page(alice_console, turn_page(ASK, "bob", state, turned_at=at(2 if state == "asked_back" else 3)))
        assert [e["title"] for e in emitted] == [f"#{ASK} {title}"]


def test_again_asked_says_again_and_counts_the_last_round(bob_console, emitted):
    pull_page(bob_console, send_page(iid=ASK, frm="alice", to="bob", questions=1))
    pull_page(bob_console, turn_page(ASK, "bob", "answered", turned_at=at(1), frm="alice", to="bob"))
    emitted.clear()
    again = [{"seq": 1, "kind": "fact", "round": 1}, {"seq": 2, "kind": "fact", "round": 2}, {"seq": 3, "kind": "fact", "round": 2}]
    pull_page(bob_console, turn_page(ASK, "alice", "waiting", turned_at=at(2), items=again, due=FUTURE))
    assert [e["title"] for e in emitted] == [f"#{ASK} alice 님이 다시 물었다 · 물음 2개 · 01-02 09:30까지"]


def test_same_sender_count_and_due_still_two_rows_in_the_inbox(bob_console, emitted):
    # 알림함은 같은 날 같은 종류·같은 제목을 한 줄로 접고 읽음도 함께 적는다(`notify.recent(fold=True)`, 이슈 #1321) — 같은 사람이 같은
    # 물음 수·기한으로 두 번 물어도 제목이 갈려야 요청마다 한 줄이다(독립 확인 1회차가 짚은 「×3」)
    pull_page(bob_console, send_page(iid=ASK, frm="alice", to="bob", questions=2, due=FUTURE))
    pull_page(bob_console, send_page(iid=ASK + 1, frm="alice", to="bob", questions=2, due=FUTURE))
    titles = [e["title"] for e in emitted]
    assert len(titles) == 2 and len(set(titles)) == 2
    assert [e["gist"] for e in emitted] == ["alice 님이 물었다 · 물음 2개 · 01-02 09:30까지"] * 2


def test_resync_does_not_notify_again(bob_console, emitted, monkeypatch):
    pull_page(bob_console, send_page(iid=ASK, frm="alice", to="bob", questions=2))
    assert len(emitted) == 1
    # 같은 줄을 다시 받는다(합류 CLI 와 스레드가 겹치거나, 세대가 바뀌어 처음부터) — 사본이 안 바뀌어 아무것도 안 쌓인다
    pull_page(bob_console, send_page(iid=ASK, frm="alice", to="bob", questions=2))
    tracker.setting_set(bob_console, "team.caught_up", "1")
    with pytest.MonkeyPatch.context() as mp:
        team_fixture.FakeApi(mp).on("GET", "/changes", 200, send_page(iid=ASK, frm="alice", to="bob", questions=2))
        assert teampull.resync(bob_console) is not None
    assert len(emitted) == 1


def test_my_own_echoed_write_is_silent(alice_console, emitted):
    pull_page(alice_console, send_page(iid=ASK, frm="alice", to="bob", questions=1))      # 내가 보낸 줄이 일지에서 돌아온다
    assert emitted == []


def test_viewer_gets_nothing(carol_console, emitted, other_pushes):
    pull_page(carol_console, send_page(iid=ASK, frm="alice", to="bob", questions=2, visible="all"))
    pull_page(carol_console, turn_page(ASK, "bob", "answered", turned_at=at(1)))
    assert emitted == [] and other_pushes == []


def test_first_catch_up_is_quiet(bob_console, emitted):
    body = send_page(iid=ASK, frm="alice", to="bob", questions=1)
    tracker.setting_set(bob_console, "team.caught_up", "0")
    with pytest.MonkeyPatch.context() as mp:
        team_fixture.FakeApi(mp).on("GET", "/changes", 200, body)
        teampull._page(bob_console, 0, quiet=True)
    assert emitted == []


def test_plain_team_issue_still_notifies(bob_console, emitted, other_pushes):
    plain = page([_ch("issue", "create", issue_data(5002, assignee="bob", created_login="carol", title="그냥 이슈"), "carol"),
                  _ch("decision", "create", decision_data(50020, 5002, 1), "carol")])
    pull_page(bob_console, plain)
    assert [e["title"] for e in emitted] == ["#5002 담당이 나에게 넘어왔다(carol)"]
    assert [k for k, _ in other_pushes] == ["decision"]


def test_ask_src_text_alone_does_not_silence(bob_console, emitted):
    # 출처 글만 흉내 낸 보통 팀 이슈 — `team_ask` 행이 없으면 요청이 아니라 알림이 그대로 나간다(M-4)
    fake = page([_ch("issue", "create", issue_data(5003, assignee="bob", created_login="carol",
                                                   src_kind=tracker.ASK_SRC[0], src_detail=tracker.ASK_SRC[1]), "carol")])
    pull_page(bob_console, fake)
    assert [e["title"] for e in emitted] == ["#5003 담당이 나에게 넘어왔다(carol)"]


def test_ask_ids_and_not_to_answer(bob_console):
    apply_changes(bob_console, send_changes(ASK, "alice", "bob", 1), "bob")
    apply_changes(bob_console, send_changes(5002, "bob", "alice", 1), "bob")
    assert askcopy.ask_ids(bob_console, [ASK, 5002, 7, None]) == {ASK, 5002}
    assert askcopy.not_to_answer(bob_console) == {5002}
    assert askcopy.not_to_answer(bob_console, [ASK]) == frozenset()


def _put_ask(conn, iid, frm, to, due, state="waiting"):
    apply_changes(conn, send_changes(iid, frm, to, 1, due=due, state=state), conn.execute(
        "SELECT value FROM setting WHERE key='team.login'").fetchone()[0])


def test_deadline_asker_once_receiver_once_at_one_hour(joined, emitted):
    _put_ask(joined, 5001, "alice", "bob", at(-10))             # 내가 물었고 기한이 10분 전에 지났다
    _put_ask(joined, 5002, "bob", "alice", at(30))              # 나에게 왔고 30분 남았다
    _put_ask(joined, 5003, "bob", "alice", at(300))             # 나에게 왔지만 5시간 남았다 — 아직 아니다
    _put_ask(joined, 5004, "alice", "bob", at(30))              # 내가 물었고 기한 전이다 — 아직 아니다
    now = at(0)
    assert askcopy.deadline_tick(joined, now) == 2
    by_issue = {e["issue_id"]: e["title"] for e in emitted}
    assert by_issue[5001].startswith("#5001 bob 님의 답 기한이 지났다 · ")
    assert by_issue[5002].startswith("#5002 bob 님이 물은 것의 기한이 곧이다 · ")
    assert {e["issue_id"]: e["gist"] for e in emitted}[5001].startswith("bob 님의 답 기한이 지났다 · ")
    assert {e["issue_id"] for e in emitted} == {5001, 5002}
    assert askcopy.deadline_tick(joined, now) == 0 and askcopy.deadline_tick(joined, at(1)) == 0     # 두 번 돌려도 각 한 번
    assert len(emitted) == 2
    joined.execute("UPDATE team_ask SET due_at=? WHERE issue_id=5001", (at(-5),))                    # 기한을 바꾸면 다시 한 번
    joined.commit()
    assert askcopy.deadline_tick(joined, at(0)) == 1 and len(emitted) == 3
    dedups = {e["dedup"] for e in emitted}
    assert len(dedups) == 3                                      # 알림 원장에서도 갈래·기한마다 다른 키다


def test_deadline_ignores_answered_and_unjoined(joined, emitted, tmp_path):
    _put_ask(joined, 5001, "alice", "bob", at(-10), state="answered")
    assert askcopy.deadline_tick(joined, at(0)) == 0 and emitted == []
    plain = tracker.connect(str(tmp_path / "plain.db"))
    try:
        assert askcopy.deadline_tick(plain, at(0)) == 0
    finally:
        plain.close()


def test_batch_step_runs_the_tick_and_survives_failure(joined, emitted, monkeypatch):
    _put_ask(joined, 5001, "alice", "bob", at(-10))
    assert batch.ask_deadlines(at(0)) == 1
    assert [e["issue_id"] for e in emitted] == [5001]
    monkeypatch.setattr(askcopy, "deadline_tick", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):                            # 함수는 올리고, 틱 본체가 stderr 만 남기고 삼킨다
        batch.ask_deadlines(at(0))
    src = open(batch.__file__, encoding="utf-8").read()
    assert 'print(f"[batch] ask-deadline 실패: {_e}", file=sys.stderr' in src
