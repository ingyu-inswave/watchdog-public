"""이슈 #20271 — `merge-request --wait` 가 건 선행은 그 대기가 풀리면 함께 지운다.

12-11 #20134 실측: 판 B 등록 때 `--wait` 로 큐 2596(#20179)을 기다렸고 00:45 착지에 깼다. 그런데 `--wait` 가 건 확정 선행
`issue_dep(20134 → 20179)` 이 남았고, #20179 는 여러 판짜리라 아직 doing 이었다. 판 C 등록(04:35)의 `--wait` 는
`_other_open_deps` 가 「미완 선행 #20179」로 거절했고, 세션 CLI 는 선행 해제 폼이 403 이라 `--anyway` 밖에 길이 없었다.

고친 뒤: `--wait` 가 선행을 **새로 만들었을 때만** 표지 사건(`conflict_wait_dep`, 선행 번호·기다린 요청·선행 행의 created)을
남긴다. 깨울 때 그 표지가 가리키는 선행을 지우고, 다음 `--wait` 는 기다린 요청이 끝난 표지 선행을 먼저 치운다. 사람이 건
선행(표지 없음, 또는 행이 다시 만들어져 created 가 다르다)은 그대로 둔다. 양 상태로 잰다 — 지우는 쪽과 남기는 쪽."""
import pytest

import batch
import issues
import merge_predict
import merge_queue
import notify
import sessguard
import tracker

SHA = "c0ffee11234567"


@pytest.fixture
def launches(monkeypatch):
    seen = []
    monkeypatch.setattr(notify, "emit", lambda *a, **k: True)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda conn, iid, last, **k: seen.append(iid) or "launched · zzzz9999 (머지 재개)")
    return seen


def _req(conn, iid, branch, state="approved"):
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo="edge")
    tracker.merge_req_mark(conn, rid, state, "")
    return rid


def _wait(conn, monkeypatch, me, rival, rid, branch, *, landed=False):
    """진짜 `--wait` 길 — 충돌 예측 결과만 대역이다. (코드, 글)."""
    pred = {"status": "queue_conflict", "files": ["f"], "skipped": [], "stacked": 1, "elapsed": 0.1, "note": "",
            "rivals": [{"rid": rid, "issue_id": rival, "branch": branch, "files": ["f"]}]}

    def predict(*a, **k):
        if landed:     # 예측이 도는 사이 상대가 착지했다
            tracker.merge_req_mark(conn, rid, "merged", "")
        return "headsha", pred
    monkeypatch.setattr(merge_predict, "for_request", predict)
    monkeypatch.setattr(merge_predict, "branch_state", lambda *a, **k: ("present", "headsha"))
    return merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")


def _deps(conn, iid):
    return [r[0] for r in conn.execute("SELECT dep_id FROM issue_dep WHERE issue_id=? ORDER BY dep_id", (iid,))]


def _land(conn, iid, rid, branch):
    tracker.merge_req_mark(conn, rid, "merged", "")
    return batch.resume_on_merge(iid, SHA, branch=branch, conn=conn, rid=rid)


def _issues(conn, *titles):
    return [tracker.create(conn, t, size="M") for t in titles]


def test_20134_second_wait_after_woken_by_multi_pan_issue(conn, monkeypatch, launches):
    """#20134 재현 — 여러 판짜리 상대(doing)의 판 머지에 깬 뒤, 다른 요청에 거는 `--wait` 가 거절되지 않는다."""
    multi, other, me = _issues(conn, "여러 판짜리 상대", "다른 상대", "대기자")
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (multi,))
    conn.commit()
    first = _req(conn, multi, "multi-pan-a")
    code, text = _wait(conn, monkeypatch, me, multi, first, "multi-pan-a")
    assert code == 200, text
    assert _deps(conn, me) == [multi]

    _land(conn, multi, first, "multi-pan-a")
    assert launches == [me]
    assert _deps(conn, me) == [], "깨울 때 --wait 가 건 선행을 지운다"
    assert tracker.get(conn, multi)["state"] == "doing"
    assert any(t.startswith("[머지 대기 선행 해제]") for t in (r["text"] for r in tracker.logs(conn, me)))

    second = _req(conn, other, "other-a")
    code, text = _wait(conn, monkeypatch, me, other, second, "other-a")
    assert code == 200 and text.startswith("대기 걸었다"), text
    assert _deps(conn, me) == [other]


def test_human_dep_survives_wait_and_wake(conn, monkeypatch, launches):
    """사람이 먼저 건 선행에 `--wait` 를 걸면 표지가 없다 — 깨워도 선행은 남는다."""
    target, me = _issues(conn, "상대", "대기자")
    assert tracker.add_dep(conn, me, target) is None
    rid = _req(conn, target, "t-a")
    code, text = _wait(conn, monkeypatch, me, target, rid, "t-a")
    assert code == 200, text
    _land(conn, target, rid, "t-a")
    assert launches == [me]
    assert _deps(conn, me) == [target]


def test_recreated_dep_is_not_removed(conn, monkeypatch, launches):
    """표지 뒤 사람이 선행을 지웠다 다시 걸었으면(created 가 다르다) 그 행은 사람 것이다 — 지우지 않는다."""
    target, me = _issues(conn, "상대", "대기자")
    rid = _req(conn, target, "t-a")
    assert _wait(conn, monkeypatch, me, target, rid, "t-a")[0] == 200
    conn.execute("UPDATE issue_dep SET created='2099-01-01T00:00:00' WHERE issue_id=? AND dep_id=?", (me, target))
    conn.commit()
    _land(conn, target, rid, "t-a")
    assert launches == [me]
    assert _deps(conn, me) == [target]


def test_other_landing_keeps_the_dep(conn, monkeypatch, launches):
    """기다린 요청 말고 같은 상대의 다른 착지는 깨우지 않으니 선행도 둔다 — 대기가 아직 서 있다."""
    target, me = _issues(conn, "상대", "대기자")
    rid = _req(conn, target, "t-a")
    assert _wait(conn, monkeypatch, me, target, rid, "t-a")[0] == 200
    _land(conn, target, _req(conn, target, "t-b"), "t-b")
    assert launches == []
    assert _deps(conn, me) == [target]
    _land(conn, target, rid, "t-a")
    assert launches == [me] and _deps(conn, me) == []


@pytest.mark.parametrize("state", ["failed", "canceled", "merged"])
def test_next_wait_clears_dep_of_finished_request(conn, monkeypatch, launches, state):
    """깨움 없이 끝난 대기(기다린 요청이 실패·취소, 또는 착지했는데 못 깨웠다)의 선행은 다음 `--wait` 가 치운다."""
    stale, other, me = _issues(conn, "끝난 대기 상대", "다른 상대", "대기자")
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (stale,))
    conn.commit()
    first = _req(conn, stale, "s-a")
    assert _wait(conn, monkeypatch, me, stale, first, "s-a")[0] == 200
    tracker.merge_req_mark(conn, first, state, "")
    code, text = _wait(conn, monkeypatch, me, other, _req(conn, other, "o-a"), "o-a")
    assert code == 200, text
    assert _deps(conn, me) == [other]


def test_next_wait_keeps_dep_of_open_request(conn, monkeypatch, launches):
    """앞 대기가 아직 열린 요청을 기다리면 그 선행은 살아 있는 대기다 — 치우지 않고 종전대로 거절한다."""
    live, other, me = _issues(conn, "열린 대기 상대", "다른 상대", "대기자")
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (live,))
    conn.commit()
    assert _wait(conn, monkeypatch, me, live, _req(conn, live, "l-a"), "l-a")[0] == 200
    code, text = _wait(conn, monkeypatch, me, other, _req(conn, other, "o-a"), "o-a")
    assert code == 409 and f"미완 선행 #{live}" in text, text
    assert _deps(conn, me) == [live]


def test_next_wait_keeps_human_dep(conn, monkeypatch, launches):
    """사람이 건 미완 선행은 다음 `--wait` 도 건드리지 않는다 — 종전 거절 그대로."""
    human, other, me = _issues(conn, "사람이 건 선행", "다른 상대", "대기자")
    assert tracker.add_dep(conn, me, human) is None
    code, text = _wait(conn, monkeypatch, me, other, _req(conn, other, "o-a"), "o-a")
    assert code == 409 and f"미완 선행 #{human}" in text, text
    assert _deps(conn, me) == [human]


def test_landed_during_prediction_leaves_no_dep(conn, monkeypatch, launches):
    """예측이 도는 사이 상대가 착지해 `--wait` 를 못 건 경우 — 방금 만든 선행도 남기지 않는다."""
    target, me = _issues(conn, "상대", "대기자")
    code, text = _wait(conn, monkeypatch, me, target, _req(conn, target, "t-a"), "t-a", landed=True)
    assert code == 409 and "방금 착지했다" in text, text
    assert _deps(conn, me) == []


def test_landed_during_prediction_keeps_human_dep(conn, monkeypatch, launches):
    target, me = _issues(conn, "상대", "대기자")
    assert tracker.add_dep(conn, me, target) is None
    code, _text = _wait(conn, monkeypatch, me, target, _req(conn, target, "t-a"), "t-a", landed=True)
    assert code == 409
    assert _deps(conn, me) == [target]


@pytest.mark.parametrize("first", ["delivered", "failed"])
def test_live_session_wake_releases_dep(conn, monkeypatch, launches, first):
    """산 세션에 깨우기 글을 넣은 갈래도 선행을 지운다 — 처음 못 넣었으면 다시 밀어 넣었을 때(`retry_missed_wakes`) 지운다."""
    target, me = _issues(conn, "상대", "대기자")
    rid = _req(conn, target, "t-a")
    assert _wait(conn, monkeypatch, me, target, rid, "t-a")[0] == 200
    outcome = [first]
    monkeypatch.setattr(batch, "_wake_waiter_live", lambda conn, iid, text, **_kw: (outcome[0], "산 세션에 넣었다", ""))
    monkeypatch.setattr(batch, "_missed_notify", lambda *a, **k: None)
    _land(conn, target, rid, "t-a")
    assert launches == []
    if first == "failed":
        assert _deps(conn, me) == [target], "못 깨운 동안은 대기가 서 있다"
        outcome[0] = "delivered"
        assert batch.retry_missed_wakes(conn)["delivered"] == 1
    assert _deps(conn, me) == []
