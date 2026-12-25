"""쓰기 뒤 세션 목록 캐시 비우기(이슈 #20004 설계 2.4) — 답·모두 제안대로·밀어 두기·되돌리기·상태 바꾸기, 그리고 새로 뜬 세션(이슈 #20676)."""
import pytest

import cache
import decisions
import issues
import sessguard
import sessionlist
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


def test_a_session_that_came_up_empties_the_list_once(conn, dropped, monkeypatch):
    """새로 돌기 시작한 세션이나 새 회차가 있으면 10초 기한 안이어도 다시 모은다(이슈 #20676) — 띄우기도 이어 띄우기도, 어느 프로세스가 했든.
    뜬 것이 없으면(끝남·상태 바뀜·예비 프로세스) 비우지 않는다."""
    iid, live = tracker.create(conn, "띄운 이슈", size="S"), ["aaaaaaaa"]
    monkeypatch.setattr(sessguard, "shown_rows", lambda torn=None: [{"bg": b, "sid": b, "spare": b == "eeeeeeee"} for b in live])
    monkeypatch.setattr(cache, "_refresh_async", lambda *_a, **_kw: None)
    cache.save("sl-list-0", [[], [], 0])

    def look():
        dropped.clear()
        for wait in (True, False, True):
            sessionlist._assembled_base(False, None, wait=wait)
        return dropped.count(SL)
    assert look() == 0                              # 처음 본 것은 기준일 뿐이다
    live.append("bbbbbbbb")
    assert look() == 1
    tracker.add_session(conn, iid, "가", "", "bbbbbbbb")    # 등록부에 먼저 서고 이슈에는 나중에 붙는다
    assert look() == 1
    live.remove("aaaaaaaa")
    assert look() == 0
    live.append("eeeeeeee")
    assert look() == 0
    live.append("aaaaaaaa")                         # 이어 띄웠다 — 번호가 그대로다
    assert look() == 1

    monkeypatch.setattr(sessguard, "shown_rows", lambda torn: torn.append("1.json") or [{"bg": "aaaaaaaa", "sid": "a", "spare": False}])
    assert look() == 0                              # 쓰는 중이라 반쪽인 파일의 세션은 끝난 것이 아니다
    monkeypatch.setattr(sessguard, "shown_rows", lambda torn: [{"bg": b, "sid": b, "spare": False} for b in ("aaaaaaaa", "bbbbbbbb")])
    assert look() == 0

    def broken(torn):
        raise sessguard.RegistryError("못 읽음")
    monkeypatch.setattr(sessguard, "shown_rows", broken)
    assert look() == 0
    monkeypatch.setattr(sessguard, "shown_rows", lambda torn: [{"bg": "aaaaaaaa", "sid": "a", "spare": False}])
    assert look() == 0                              # 못 읽은 사이를 「없었다」로 치지 않는다
