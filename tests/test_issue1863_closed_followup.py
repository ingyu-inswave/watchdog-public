"""이슈 #1863 — 닫힌 이슈에 `issue-followup` 으로 다음 회차를 이어붙이면 그 이슈를 다시 연다.

닫은 뒤 사람이 같은 세션에 새 지시를 주면 세션은 닫힌 합격선 이슈에 `issue-followup --wait-merge` 를 친다. 종전에는
응답이 「착지하면 다음 회차를 띄운다」고 찍었지만 ① `tracker.add_issue_tag` 가 닫힌 이슈엔 `wait:merge` 를 안 붙이고
② 착지 깨우기(`batch._resume_self`)가 닫힌 이슈를 건너뛰어, 착지 뒤 아무것도 뜨지 않았다(#1833, 2026-11-16).
이제 이어붙이기가 닫힌 이슈를 다시 열고, 다시 열면 안 되는 보류·보관 이슈는 아무것도 남기지 않고 거절한다.
발사(`issues._auto_launch`)와 레지스트리(`sessguard.registry_rows`)는 대역이다."""
import pytest

import batch
import dispatch
import issues
import sessguard
import tracker

BG = "aaaa1111"
SHA = "c4627f9eaf0123"
BRANCH = "i1833-kb"
SCOPE_BODY = issues.apply_scope("", "체크리스트 한 판\n- 밖: 다른 일은 밖")


@pytest.fixture
def launches(monkeypatch):
    seen = []

    def _launch(conn, iid, last, **k):
        seen.append({"iid": iid, "state": tracker.get(conn, iid)["state"], **k})
        return "launched · zzzz9999 (머지 재개)"
    monkeypatch.setattr(issues, "_auto_launch", _launch)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(dispatch, "post_chat", lambda *a, **k: pytest.fail("산 세션이 없는데 글을 전했다"))
    return seen


def _closed_issue(conn, body=SCOPE_BODY):
    """#1833 의 꼴 — 합격선 구획이 있고, 머지를 올린 뒤 닫혔다(머지 요청은 아직 대기)."""
    iid = tracker.create(conn, "체크리스트", size="S", body=body)
    tracker.add_session(conn, iid, "t", bg_id=BG, claude_sid=f"sid-{BG}")
    rid = tracker.merge_req_create(conn, iid, BRANCH, "초록")
    assert rid
    tracker.update(conn, iid, state="done", end_kind="완료")
    assert tracker.get(conn, iid)["state"] == "done"
    return iid, rid


def _followup(iid, **k):
    return issues.handle_handoff_api(iid, "환경 4열로 바꾼다", "사용자 새 지시", bg=BG, **k)


def _land(conn, iid, rid):
    assert tracker.merge_req_mark(conn, rid, "merged", f"{SHA[:10]} 머지 완료")
    return batch.resume_on_merge(iid, SHA, branch=BRANCH, conn=conn, rid=rid)


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


# ── 닫힌 이슈 + --wait-merge + 착지 → 다음 회차 ───────────────────────

def test_closed_issue_wait_merge_reopens_and_launches_on_landing(conn, launches):
    iid, rid = _closed_issue(conn)
    code, text = _followup(iid, wait_merge="1")
    assert code == 200, text
    assert f"머지(큐 {rid})가 착지하면 이 이슈 다음 회차를 띄운다" in text
    row = tracker.get(conn, iid)
    assert row["state"] == "open"
    assert "wait:merge" in _tags(conn, iid)
    assert issues.self_merge_waiting(conn, iid) is True
    assert any(t.startswith("[다시 열기] ") for t in _logs(conn, iid))
    assert launches == []                         # 착지 전에는 안 띄운다
    r = _land(conn, iid, rid)
    assert r.own == "launched", _logs(conn, iid)
    assert [x["iid"] for x in launches] == [iid]


def test_closed_issue_reregistered_same_branch_still_launches(conn, launches):
    """#1833 그대로 — 기다리던 요청이 취소되고 같은 브랜치가 다시 올라가 착지했다(1588 → 1593)."""
    iid, first = _closed_issue(conn)
    code, text = _followup(iid, wait_merge="1")
    assert code == 200, text
    assert tracker.merge_req_mark(conn, first, "canceled", "웹에서 취소")
    again = tracker.merge_req_create(conn, iid, BRANCH, "초록")
    assert again and again != first
    r = _land(conn, iid, again)
    assert r.own == "launched", _logs(conn, iid)
    assert len(launches) == 1


def test_reopen_happens_once_and_not_on_open_issue(conn, launches):
    iid = tracker.create(conn, "열린 판", size="S", body=SCOPE_BODY)
    tracker.add_session(conn, iid, "t", bg_id=BG)
    tracker.merge_req_create(conn, iid, BRANCH, "초록")
    code, text = _followup(iid, wait_merge="1")
    assert code == 200, text
    assert not any(t.startswith("[다시 열기] ") for t in _logs(conn, iid))


# ── 다시 열지 않는 갈래 ───────────────────────────────────────────────

def test_closed_issue_without_merge_request_is_refused_and_stays_closed(conn, launches):
    iid = tracker.create(conn, "체크리스트", size="S", body=SCOPE_BODY)
    tracker.update(conn, iid, state="done", end_kind="완료")
    n_logs = len(_logs(conn, iid))
    code, text = _followup(iid, wait_merge="1")
    assert code == 409, text
    assert tracker.get(conn, iid)["state"] == "done"
    assert len(_logs(conn, iid)) == n_logs


def test_hold_issue_wait_merge_is_refused_without_writes(conn, launches):
    iid = tracker.create(conn, "보류 판", size="S", body=SCOPE_BODY)
    tracker.merge_req_create(conn, iid, BRANCH, "초록")
    tracker.update(conn, iid, state="hold")
    n_logs = len(_logs(conn, iid))
    code, text = _followup(iid, wait_merge="1")
    assert code == 409, text
    assert "보류" in text and "띄운다" not in text
    assert tracker.get(conn, iid)["state"] == "hold"
    assert "wait:merge" not in _tags(conn, iid)
    assert len(_logs(conn, iid)) == n_logs


def test_archived_issue_wait_merge_is_refused_without_writes(conn, launches):
    iid, _rid = _closed_issue(conn)
    tracker.archive(conn, iid, "2999-01-01")
    n_logs = len(_logs(conn, iid))
    code, text = _followup(iid, wait_merge="1")
    assert code == 409, text
    assert "보관" in text and "띄운다" not in text
    assert tracker.get(conn, iid)["state"] == "done"
    assert len(_logs(conn, iid)) == n_logs


# ── 다른 이어붙이기 갈래도 닫힌 이슈를 다시 연다 ───────────────────────

def test_closed_issue_wait_push_reopens_so_push_resume_sees_it(conn, launches):
    iid, _rid = _closed_issue(conn)
    code, text = _followup(iid, wait_push="1")
    assert code == 200, text
    assert tracker.get(conn, iid)["state"] == "open"
    assert "wait:push" in _tags(conn, iid)
    wake, _held = batch.push_waiters(conn)
    assert iid in [r["id"] for r in wake]


def test_closed_issue_no_launch_reopens(conn, launches):
    iid, _rid = _closed_issue(conn)
    code, text = _followup(iid, launch="0")
    assert code == 200, text
    assert tracker.get(conn, iid)["state"] == "open"
    assert tracker.NO_LAUNCH_TAG in _tags(conn, iid)
