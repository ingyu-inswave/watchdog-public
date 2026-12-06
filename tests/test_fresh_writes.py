"""쓰기 뒤 세션 목록 캐시 비우기(이슈 #20004 설계 2.4) — 답·모두 제안대로·밀어 두기·되돌리기·상태 바꾸기."""
import pytest

import cache
import decisions
import issues
import tracker

SL = ("sl-list-0", "sl-list-1")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def dropped(monkeypatch):
    got = []
    monkeypatch.setattr(cache, "invalidate", lambda *names: got.append(names))
    return got


def _dec(conn, **kw):
    iid = tracker.create(conn, "결정 이슈", size="S")
    return iid, tracker.add_decision(conn, iid, title="고를 것", body="b", options=["가", "나"], **kw)


def test_answer_drops_session_list_cache(conn, dropped):
    _iid, did = _dec(conn)
    code, _b, _loc = decisions.handle_answer(did, {"opt": ["1"]})
    assert code == 200 and SL in dropped


def test_refused_answer_keeps_cache(conn, dropped):
    _iid, did = _dec(conn)
    code, _b, _loc = decisions.handle_answer(did, {"text": ["  "]})
    assert code == 400 and SL not in dropped


def test_accept_proposals_drops_cache_only_when_something_was_answered(conn, dropped):
    iid, did = _dec(conn, default_opt=1)
    code, obj, _loc = decisions.handle_accept_proposals(iid, {"d": [f"{did}:1"]})
    assert code == 200 and obj["ok"] == [did] and SL in dropped
    dropped.clear()
    code, obj, _loc = decisions.handle_accept_proposals(iid, {"d": [f"{did}:1"]})
    assert obj["ok"] == [] and SL not in dropped


def test_defer_and_reopen_drop_cache(conn, dropped):
    _iid, did = _dec(conn)
    assert decisions.handle_defer(did, {"on": ["1"]})[0] == 200 and SL in dropped
    dropped.clear()
    tracker.answer_decision(conn, did, answer="가", answer_opt=1, by="user")
    assert decisions.handle_reopen(did, {})[0] == 200 and SL in dropped


def test_state_and_set_drop_cache(conn, dropped):
    iid = tracker.create(conn, "상태 이슈", size="S")
    code, _b, _loc = issues.handle_state(iid, {"state": ["doing"], "back": ["/issues"]})
    assert code == 200 and SL in dropped
    dropped.clear()
    code, _b, loc = issues.handle_set(iid, {"set": ["prio"], "prio": ["high"]})
    assert code == 200 and loc and SL in dropped
