"""넣은 글이 들어갔는지 모를 때(`driver.Unsure`·`peersock.Unsure`, 이슈 #20637) — 어느 길도 저절로 다시 보내지 않고, 사람에게 모른다고
말한다. 옆에서 보통 실패는 전처럼 다시 보낸다."""
import types

import pytest

import batch
import chatsched
import dispatch
import driver
import peersock
import plainchat
import sessionchat
import tracker
import transcript
from test_chatsched import _Env, _jobs, _kst, _ready, _row, _run, _sched  # noqa: F401
from test_held_delivery_2132 import _issue, _logs, cli, conn, sent  # noqa: F401
from test_limitwake import Fx, cand, room

WHY = "세션 aaaa1111: OpenCode 가 10초 안에 답하지 않았다"


def _raise(kind):
    def post(*a, **k):
        raise kind(WHY)
    return post


def test_driver_unsure_reaches_the_caller_as_peersock_unsure(monkeypatch):
    monkeypatch.setattr(driver, "owner", lambda x: types.SimpleNamespace(send=_raise(driver.Unsure)))
    with pytest.raises(peersock.Unsure, match="10초"):
        dispatch.post_chat("/s", "글")
    monkeypatch.setattr(driver, "owner", lambda x: types.SimpleNamespace(send=_raise(driver.DriverError)))
    with pytest.raises(peersock.PeerError) as e:
        dispatch.post_chat("/s", "글")
    assert not isinstance(e.value, peersock.Unsure)


def test_a_driver_that_never_returns_is_unsure_only_for_acts(monkeypatch):
    import threading
    gate = threading.Event()
    monkeypatch.setattr(driver, "ACT_SEC", 0.05)
    monkeypatch.setattr(driver, "READ_SEC", 0.05)
    d = driver._Timed(types.SimpleNamespace(NAME="api", send=lambda *a: gate.wait(5), live=lambda: gate.wait(5)))
    with pytest.raises(driver.Unsure, match="됐는지 모른다"):
        d.send("/s", "글")
    with pytest.raises(driver.DriverError) as e:
        d.live()
    assert not isinstance(e.value, driver.Unsure)
    gate.set()


def test_scheduled_text_is_not_sent_again(conn, tmp_path, monkeypatch):  # noqa: F811
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    n, notes = len(_jobs(conn)), []
    _val, state, result = _run(_Env(tmp_path), p, notes=notes, post=_raise(peersock.Unsure))
    assert (state, result.get("retry"), result.get("failed")) == ("done", None, True)
    r = _row(conn, cid)
    assert r["state"] == "failed" and r["reason"].startswith(sessionchat.UNSURE_FAIL) and len(_jobs(conn)) == n
    (_iid, why), = notes
    assert "다시 보낸다" in why and sessionchat.SOCKET_FAIL not in why


def test_scheduled_alert_says_unknown(sent):  # noqa: F811
    chatsched._notify_fail(7, {"text": "글", "mid": "m"}, sessionchat.post_why(peersock.Unsure(WHY)))
    chatsched._notify_fail(7, {"text": "글", "mid": "m"}, sessionchat.post_why(peersock.PeerError("연결 실패")))
    assert ["모름" in t for _k, t, _kw in sent] == [True, False] and "못 보냈다" not in sent[0][2]["gist"]


@pytest.mark.parametrize("kind, word", [(peersock.Unsure, "들어갔는지 모름"), (peersock.PeerError, "전달 안 됨")])
def test_ladder_word_and_the_late_arrival(kind, word):
    why = sessionchat.post_why(kind(WHY))
    chat = {"id": 1, "mid": "c-1", "mode": "socket", "created": "2026-12-23 10:00:00", "state": "failed", "reason": why}
    lad = transcript.ladders([], [chat], alive=True)["c-1"]
    html = sessionchat._ladder_html(lad, None, True, False, mid="c-1")
    assert lad["st"] == "lost" and word in html and 'data-act="resend"' in html


def test_text_that_did_arrive_reads_as_read(monkeypatch):
    chat = {"id": 1, "mid": "c-1", "mode": "socket", "created": "2026-12-23 10:00:00", "state": "failed", "reason": "들어갔는지 모른다"}
    turn = {"entries": [{"t": "mine", "mid": "c-1", "ts": "2026-12-23T01:00:20Z"}], "end": {"why": "", "ts": "2026-12-23T01:00:30Z"},
            "key": "k", "superseded": False, "proc_end": False}
    monkeypatch.setattr(transcript, "turns", lambda rows: [turn])
    assert transcript.ladders([], [chat], alive=True)["c-1"]["st"] == "ans"


@pytest.fixture
def unsure(monkeypatch):
    box = []

    def post(sock, text, **k):
        box.append(text)
        raise peersock.Unsure(WHY)
    monkeypatch.setattr(dispatch, "post_chat", post)
    return box


def test_decision_answer_is_not_followed_by_a_launch(conn, sent, cli, unsure, monkeypatch):  # noqa: F811
    import issues
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: pytest.fail("새로 띄웠다"))
    iid = _issue(conn, tags=tracker.WAIT_DECISION_TAG)
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert st == "held" and batch.UNSURE_NOTE in line and batch.HELD_NOTE not in line and len(unsure) == 1
    assert [t for _k, t, _kw in sent] == [f"들어갔는지 모름: #{iid} 보류 감지 대상"]
    assert tracker.WAIT_DECISION_TAG not in tracker.get(conn, iid)["tags"]


def test_merge_wake_waits_instead_of_sending_again(conn, sent, cli, unsure):  # noqa: F811
    iid = _issue(conn)
    how, why, _caller = batch._wake_waiter_live(conn, iid, "머지가 착지했다")
    assert how == "held" and batch.UNSURE_NOTE in why        # `held` 는 `retry_missed_wakes` 가 그 세션이 살아 있는 동안 다시 안 보낸다


def test_promoted_chat_is_told_once(conn, monkeypatch, unsure, sent):  # noqa: F811
    iid = _issue(conn)
    due = [iid]
    monkeypatch.setattr(plainchat, "promote_due", lambda c, now=None: list(due))
    monkeypatch.setattr(plainchat, "promote_mark_told", lambda c, i: due.remove(i))
    monkeypatch.setattr(plainchat, "get", lambda c, i: {"issue_body": "", "body": "x"})
    monkeypatch.setattr(plainchat, "issue_text", lambda *a, **k: "이슈 글")
    monkeypatch.setattr(batch, "_decision_live_session", lambda c, i, only=None: {"bg": "aaaa1111", "sid": "s", "sock": "x", "status": "idle"})
    assert plainchat.tell_all(conn) == [iid] and plainchat.tell_all(conn) == [] and len(unsure) == 1
    assert batch.UNSURE_NOTE in _logs(conn, iid)[0] and "알렸다" not in _logs(conn, iid)[0]
    assert len(sent) == 1


def test_limit_wake_does_not_wake_the_same_line_again(conn, tmp_path):  # noqa: F811
    room()
    fx = Fx(tmp_path, [cand("s1")])
    fx.post_live = lambda live, text: batch.UNSURE
    assert fx.run(conn)[0] == 1 and any("들어갔는지 모름" in line for _i, line in fx.logs)
    assert fx.run(conn)[0] == 0
