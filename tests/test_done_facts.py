"""이슈 #734 — 닫힘 뒤 사실(선행 해제 목록)을 `tracker.done_facts` 한 곳으로.

spec: specs/2026-09-23-close-rules-design.md

이 파일은 두 층이다.

첫째는 닫기 호출자 5곳의 현 동작을 표 하나로 박제한 것이다(과제 1). 리팩토링
전에 초록이어야 하고 뒤에도 초록이어야 한다. 다섯 자리는 가드와 예외 처리가
제각각인데, 목록 조립을 한 함수로 모으는 손은 그 차이까지 무심코 통일하기
쉽다. 차이를 통일하는 일은 #736 의 몫이고 이 판은 동작 불변이다. 기존 그물
(test_issue192 의 경로별 알림, test_plan 의 정체 판정)은 첫 닫기의 알림을 재지만,
다시 닫기는 편집 저장 한 곳만 재고 수집 실패는 한 곳도 재지 않았다(2026-09-23
변이 실측).

둘째는 `tracker.done_facts` 단위 테스트다(과제 2).
"""
import sqlite3

import pytest

import issues
import plan
import tracker


def _pair(conn):
    """선행 A 와, A 하나만 기다리는 후행 B."""
    a = tracker.create(conn, "선행 A", size="M")
    b = tracker.create(conn, "후행 B", size="M")
    assert tracker.add_dep(conn, b, a) is None
    return a, b


def _boom(conn, iid):
    raise sqlite3.OperationalError("database is locked")


@pytest.fixture
def emitted(monkeypatch):
    """`issues._emit_unblocked` 로 들어가는 재료를 그대로 받아 둔다. plan.py 도
    지연 import 로 같은 함수를 빌려 쓰므로 이 한 자리가 다섯 곳을 다 본다."""
    calls = []
    monkeypatch.setattr(
        issues, "_emit_unblocked",
        lambda unblocked, by: calls.append((list(unblocked), by)))
    return calls


# ── 과제 1 — 닫기 호출자 5곳의 현 동작 ─────────────────────────────────

def _update(iid):
    return issues.handle_update(iid, {"title": ["선행 A"], "state": ["done"]})


def _state(iid):
    return issues.handle_state(iid, {"state": ["done"], "back": ["/issues"]})


def _set(iid):
    return issues.handle_set(iid, {"set": ["state"], "state": ["done"], "back": ["/issues"]})


def _close(iid):
    return issues.handle_close_api(iid, "완료", no_report="그물 — 리포트 불요",
                                   end="완료")


def _followup(iid):
    return issues.handle_followup(iid, {"title": ["후속 잔여"],
                                        "close_parent": ["1"]})


def _stale(iid):
    return plan.handle_scan_act({"act": ["stale"], "verdict": ["done"],
                                 "sids": [str(iid)]})


# 호출자 표(spec 「호출자 표」와 같은 순서). 칸은 셋이다.
#   닫는 함수
#   이미 done 인 이슈를 다시 닫을 때 또 모으나
#   수집이 sqlite3.Error 를 내면 돌려주는 응답 코드(500 만 실패 응답이다)
SITES = {
    "handle_update": (_update, False, 200),
    "handle_state": (_state, True, 200),
    "handle_set": (_set, False, 200),          # 사이드바 한 칸 저장(이슈 #1080)
    "handle_close_api": (_close, True, 500),
    "handle_followup": (_followup, False, 200),
    "plan_stale": (_stale, True, 302),
}


@pytest.mark.parametrize("site", list(SITES))
def test_reclose_matrix(conn, emitted, site):
    """첫 닫기는 후속 등록 말고 모두 [(B, 제목)] 을 한 번 낸다. 이미 done 인 이슈를
    다시 닫으면 갈린다. handle_update 는 이전 상태를 본다(편집 폼은 제목만
    고쳐 저장해도 state=done 을 다시 제출한다). handle_followup 은 부모가 이미
    done 이면 전환 자체를 안 한다. 나머지 셋은 다시 모으고 notify 의 dedup
    키(`unblocked:<B>:<A>`)에 기댄다."""
    close, recollects, _code = SITES[site]
    a, b = _pair(conn)
    close(a)
    if site == "handle_followup":          # 후속 등록이 곧 인계다 — B 는 새 후속을 기다리니 풀리지 않는다(이슈 #20539)
        close(a)
        assert emitted == [] and [r["id"] for r in tracker.deps_of(conn, b)] != [a]
        return
    assert emitted == [([(b, "후행 B")], a)]
    close(a)
    assert emitted == [([(b, "후행 B")], a)] * (2 if recollects else 1)


@pytest.mark.parametrize("site", list(SITES))
def test_collect_error_matrix(conn, emitted, monkeypatch, site):
    """수집이 sqlite3.Error 를 내면 네 곳은 [] 로 접고 성공 응답을 그대로
    낸다. 알림이 상태 전이를 볼모로 잡지 않는다는 뜻이다. 닫기 API 만 수집을
    try 로 감싸지 않아 바깥 except 가 500 을 낸다. 어느 쪽이든 done 전이는
    이미 커밋된 뒤다. `done_facts` 는 예외를 잡지 않으므로, 이 표가 초록이면
    호출자 쪽 try/except 가 제자리에 남았다는 뜻이다."""
    close, _recollects, code = SITES[site]
    a, _b = _pair(conn)
    monkeypatch.setattr(tracker, "unblocked_by_done", _boom)
    got = close(a)
    assert got[0] == code
    if code == 500:
        assert got[1] == "저장하지 못했다: database is locked"
    else:
        # 성공 모양은 본문이 비고 갈 곳이 있다. 오류 화면(_db_fail, _scan_fail,
        # 후속의 "마무리만 실패했다")은 본문을 싣고 갈 곳이 비어 있다.
        assert got[1] == "" and got[2]
    assert tracker.get(conn, a)["state"] == "done"
    assert emitted == []


# ── 과제 2 — tracker.done_facts ────────────────────────────────────────

def test_done_facts_shape_and_pairs(conn):
    """칸은 unblocked 하나고 값은 (id, title) 튜플의 list 다. 호출자가
    `_emit_unblocked` 에 그대로 넘기고 `if unblocked:` 로 참거짓을 본다."""
    a, b = _pair(conn)
    assert tracker.DoneFacts._fields == ("unblocked",)
    assert tracker.done_facts(conn, a).unblocked == []      # A 가 아직 열림
    tracker.update(conn, a, state="done")
    facts = tracker.done_facts(conn, a)
    assert facts == tracker.DoneFacts(unblocked=[(b, "후행 B")])
    assert type(facts.unblocked) is list


def test_done_facts_exclude(conn):
    """plan.py 정체 판정이 같은 일괄에서 함께 닫히는 이슈를 빼는 자리다.
    exclude 는 키워드로만 받는다."""
    a, b = _pair(conn)
    c = tracker.create(conn, "후행 C", size="M")
    assert tracker.add_dep(conn, c, a) is None
    tracker.update(conn, a, state="done")
    assert sorted(tracker.done_facts(conn, a).unblocked) == [
        (b, "후행 B"), (c, "후행 C")]
    assert tracker.done_facts(conn, a, exclude={c}).unblocked == [(b, "후행 B")]
    with pytest.raises(TypeError):
        tracker.done_facts(conn, a, {c})


def test_done_facts_does_not_catch(conn, monkeypatch):
    """예외를 어떻게 접을지는 호출자가 정한다(위 test_collect_error_matrix).
    여기서 잡으면 닫기 API 의 500 과 나머지 네 곳의 [] 가 말없이 같아진다."""
    a, _b = _pair(conn)
    tracker.update(conn, a, state="done")
    monkeypatch.setattr(tracker, "unblocked_by_done", _boom)
    with pytest.raises(sqlite3.OperationalError):
        tracker.done_facts(conn, a)
