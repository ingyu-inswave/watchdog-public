"""쉬는 서버와 다 쓴 하루 금액(이슈 #20731) — 기다리면 풀리는 거절이면 자동 발사가 API 자리의 줄에 서고, 풀리면 스스로 뜬다. 사람의 누름은 까닭으로
거절하고, 꺼진 서버처럼 고쳐야 풀리는 거절은 줄에 안 선다."""
import pytest

import batch
import driver
import issues
import launchgate
import tracker
from test_api_slots import API, _events, _free, _logs, _tags, _take, seats, sent  # noqa: F401 — 픽스처
from test_api_slots_hand import press  # noqa: F401
from test_driver_model import API_MODEL, CLAUDE_MODEL, _issue, _queued, _set, idle, world  # noqa: F401
from test_driver_route import _no_claude, broken, fake  # noqa: F401

WHY = "서버 「lab」 이 21:30까지 쉰다"


@pytest.fixture
def rest(press, monkeypatch):
    """`rest()` 로 서버가 쉬고 `rest(False)` 로 풀린다. `waits` 가 거짓이면 사람이 고쳐야 풀리는 거절이다."""
    kind = type(press.api)
    models = kind.models
    driver._TOLD.clear()            # 구동기가 알렸다는 까닭은 프로세스가 기억한다

    def go(on=True, *, waits=True, told=True):
        monkeypatch.setattr(kind, "models", (lambda self: models(self)._replace(
            refused={API_MODEL: WHY}, waits=frozenset([API_MODEL] if waits else []), told=frozenset([API_MODEL] if told else []))) if on else models)
    press.rest, press.cap = go, 4
    return press


@pytest.mark.parametrize("by", ["own", "event", "date", "answer"])
@pytest.mark.parametrize("on", ["both", "api"])
def test_an_automatic_launch_waits_out_a_rest_and_starts_by_itself(rest, sent, monkeypatch, by, on):
    conn = rest.conn
    _set(conn, on)
    monkeypatch.setattr(type(rest.api), "full", lambda self, spare=(), ahead=0: "")
    iid = _issue(conn, API_MODEL)
    rest.rest()
    want = f"launch-held: {driver.PAUSE_HEAD} — {WHY} (풀리면 관제소가 띄운다)"
    assert issues._auto_launch(conn, iid, {"model": API_MODEL}, by=by, why="다음 판") == want
    assert issues._auto_launch(conn, iid, {"model": API_MODEL}, by=by, why="다음 판") == want
    assert API in _tags(conn, iid) and rest.went() == "" and sent == []
    assert [t for t in _logs(conn, iid) if WHY in t] == [f"{issues.API_WAIT_HEAD} {driver.PAUSE_HEAD} — {WHY} — 풀리면 관제소가 다시 띄운다"]
    assert _events(conn, iid)[0][1]["by"] == by
    logs = _logs(conn, iid)
    for _ in range(2):
        assert batch.resume_on_acct()[0] == 0 and rest.went() == ""
    assert API in _tags(conn, iid) and _logs(conn, iid) == logs and len(_events(conn, iid)) == 1
    rest.rest(False)
    n, said = batch.resume_on_acct()
    assert (n, rest.went()) == (1, "api"), said
    assert API not in _tags(conn, iid) and sent == []
    assert f"[API 자리 재개] 막혔던 API 모델이 풀려 띄웠다({by})" in _logs(conn, iid)


def test_an_older_rest_does_not_name_a_later_wait_for_a_slot(rest):
    """띄운 줄은 마지막에 기다린 까닭을 말한다. 앞 회차가 기다린 쉼이 아니다."""
    conn, iid = rest.conn, _issue(rest.conn, API_MODEL)
    tracker.add_log(conn, iid, f"{issues.API_WAIT_HEAD} {driver.PAUSE_HEAD} — {WHY} — 풀리면 관제소가 다시 띄운다")
    rest.cap = 1
    other = _take(rest)
    issues._auto_launch(conn, iid, {}, by="own")
    _free(rest, other)
    assert batch.resume_on_acct()[0] == 1 and "[API 자리 재개] 자리가 나 띄웠다(own)" in _logs(conn, iid)


def test_a_rest_the_driver_did_not_tell_is_told_once(rest, sent):
    conn = rest.conn
    rest.rest(told=False)
    for iid in (_issue(conn, API_MODEL), _issue(conn, API_MODEL)):
        issues._auto_launch(conn, iid, {}, by="own")
        assert API in _tags(conn, iid)
    batch.resume_on_acct()
    assert len(sent) == 1


@pytest.mark.parametrize("told", [True, False])
def test_what_needs_a_person_does_not_wait(rest, sent, told):
    """꺼진 서버나 빠진 플러그인이다. 전과 같이 거절하고, 구동기가 안 알렸으면 알린다."""
    conn, iid = rest.conn, _issue(rest.conn, API_MODEL)
    rest.rest(waits=False, told=told)
    assert issues._auto_launch(conn, iid, {}, by="own").startswith("launch-blocked")
    assert API not in _tags(conn, iid) and _events(conn, iid) == [] and len(sent) == (not told)
    assert any(t.startswith(issues.DRIVER_REFUSED_HEAD) for t in _logs(conn, iid))


def test_a_person_pressing_during_a_rest_is_refused_with_the_reason(rest):
    conn, iid = rest.conn, _issue(rest.conn)
    rest.rest()
    code, page, _loc = rest.press(iid, quick=False)
    assert code >= 400 and WHY in page and API not in _tags(conn, iid) and rest.went() == ""
    line = issues._auto_launch(conn, iid, {"model": API_MODEL}, by="hand")       # 화면 코드 코멘트
    assert line.startswith("launch-blocked") and WHY in line and API not in _tags(conn, iid)


def test_a_rest_that_begins_between_the_question_and_the_launch_waits_too(rest, monkeypatch):
    conn, iid = rest.conn, _issue(rest.conn, API_MODEL)
    begin = type(rest.api).start

    def start(self, prompt, seq, **kw):
        rest.rest()
        return driver.Started(seq, 1, f"API 세션을 못 띄웠다 — {WHY}", "")
    monkeypatch.setattr(type(rest.api), "start", start)
    assert WHY in launchgate.held_why(issues._auto_launch(conn, iid, {}, by="own")) and API in _tags(conn, iid)
    monkeypatch.setattr(type(rest.api), "start", begin)
    rest.rest(False)
    assert batch.resume_on_acct()[0] == 1


def test_a_claude_row_in_the_same_line_goes_on(rest):
    from test_api_slots import ACCT
    conn = rest.conn
    api, claude = _issue(conn, API_MODEL), _issue(conn, CLAUDE_MODEL, tags=ACCT)
    rest.rest()
    issues._auto_launch(conn, api, {}, by="own")
    assert batch.resume_on_acct()[0] == 1 and rest.went() == "claude" and API in _tags(conn, api) and ACCT not in _tags(conn, claude)


def test_the_approval_queue_picks_again_instead_of_queueing(rest, idle):  # noqa: F811
    conn = rest.conn
    iid = _queued(conn, API_MODEL)
    rest.rest()
    assert batch.fill_launch_queue()[0] == 0 and API not in _tags(conn, iid) and tracker.NO_LAUNCH_TAG not in _tags(conn, iid)
    rest.rest(False)
    assert batch.fill_launch_queue()[0] == 1 and rest.went() == "api"
