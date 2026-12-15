"""다시 챙길 날(이슈 #20147) — 날짜가 걸린 동안 자동 발사의 모든 길이 막힌다(decisions.md 4.1 규칙 가·다·라).

날짜가 앞날이든 지났든(`archived_until <= 오늘`) `wait_since` 가 차 있으면 문(`launchgate`)이 닫혀 있고, 문을 안 거치고 보관
날짜를 견주던 자리(결정 재개·조정 감시·조각 발사·위임 처분 둘·닫기의 다음 판)도 같은 판정(`recheck.held`)을 읽는다. 사람이
누른 띄우기만 지나가고, 띄워도 날짜는 안 지워진다.
"""
import datetime

import pytest

import batch
import coord
import disposition
import issues
import launchgate
import recheck
import tracker
from helpers import capture_notes, notices_to_phone
from test_coord_launch import _plan
from test_coord_stall import _check, _merge, _no_delivery_outside_the_console, _stalls, clock, frag, probe  # noqa: F401
from test_decision_resume import TAG, _answer, _ready, _resume, launches  # noqa: F401
from test_launchgate import BG, _chain, fired, registry  # noqa: F401

NOTE = "제품 담당 확인"


def _day(delta):
    return (datetime.date.today() + datetime.timedelta(days=delta)).isoformat()


def _put(conn, iid, until=None, since=None):
    """다시 챙길 날을 그대로 박는다 — `recheck_set` 은 오늘 이하를 거절해 지난 날짜를 못 만든다."""
    assert tracker.recheck_restore(conn, iid, until or _day(-8), since or _day(-50), NOTE, log=False)
    return until or _day(-8)


def _three(conn, iid):
    r = tracker.get(conn, iid)
    return (r["archived_until"], r["wait_since"], r["wait_note"])


@pytest.mark.parametrize("delta", [-8, 0, 7], ids=["past", "today", "ahead"])
def test_recheck_blocks_every_auto_path_even_after_the_day(conn, delta):
    iid = tracker.create(conn, "기다림", size="S", owner="claude")
    at = _put(conn, iid, _day(delta))
    why = f"다시 챙길 날 {recheck.day(at)}이 걸려 있다"
    row = tracker.get(conn, iid)
    for by in ("queue", "date", "event", "own", "answer", "daily"):
        assert launchgate.block(conn, row, by=by) == why, by
    assert launchgate.block(conn, row, by="hand") is None
    assert iid not in [r["id"] for r in tracker.launch_queue(conn, limit=None)]     # 대기열 자리를 먹지 않는다
    tracker.recheck_clear(conn, iid)
    assert launchgate.block(conn, tracker.get(conn, iid), by="queue") is None


def test_plain_archive_that_came_back_is_not_held(conn):
    """그냥 보관은 지금 그대로 — 그날이 오면 문이 열린다."""
    iid = tracker.create(conn, "보관", size="S")
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", (_day(-1), iid))
    conn.commit()
    assert launchgate.block(conn, tracker.get(conn, iid), by="queue") is None


def test_gate_reads_a_sqlite_row_too(conn):
    iid = tracker.create(conn, "기다림", size="S")
    at = _put(conn, iid)
    row = conn.execute("SELECT * FROM issue_task WHERE id=?", (iid,)).fetchone()
    assert launchgate.block(conn, row, by="event") == f"다시 챙길 날 {recheck.day(at)}이 걸려 있다"


def test_decision_answer_records_and_does_not_launch(conn, launches):  # noqa: F811
    iid, dids = _ready(conn)
    _put(conn, iid)
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert status == "skipped" and launches == []
    assert line == recheck.DECISION_SKIP
    assert line in [r["text"] for r in tracker.logs(conn, iid)]
    assert TAG in (tracker.get(conn, iid)["tags"] or "").split(",")          # 표식은 그대로 — 날짜를 지울 때 규칙 나가 본다


def test_decision_answer_still_reaches_a_live_session(conn, launches, monkeypatch):  # noqa: F811
    """산 세션이 있으면 지금처럼 그 세션에 답이 간다 — 새 세션은 안 뜬다."""
    iid, dids = _ready(conn)
    _put(conn, iid)
    got = []
    monkeypatch.setattr(batch, "_push_answer_to_live",
                        lambda conn, iid, log, **kw: got.append(kw["tail"]) or ("delivered", log("[결정 재개] 넣었다")))
    _answer(conn, dids[0])
    assert _resume(conn, iid) == ("delivered", "[결정 재개] 넣었다")
    assert launches == [] and got == ["다시 챙길 날이 걸려 있어 새 세션은 띄우지 않는다"]
    assert TAG not in (tracker.get(conn, iid)["tags"] or "").split(",")


def test_decision_answer_with_a_future_plain_archive_keeps_its_words(conn, launches):  # noqa: F811
    iid, dids = _ready(conn)
    assert tracker.archive(conn, iid, _day(30))
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert status == "skipped" and launches == [] and _day(30) in line and "보관" in line


def test_coord_launch_gate_refuses_a_recheck_fragment(conn):
    _cid, (f1,) = _plan(conn, [("조각1", "—", "opus·high", "대기")])
    at = _put(conn, f1)
    assert coord.launch_gate(conn, f1) == (
        False, f"조정 하위 이슈 #{f1} 은 다시 챙길 날 {recheck.day(at)}이 걸려 있다 — 사람이 띄운다", "", "")
    tracker.recheck_clear(conn, f1)
    assert coord.launch_gate(conn, f1)[0]


def test_a_recheck_fragment_is_not_a_stall(conn, clock, probe, frag):  # noqa: F811
    _cid, fid = frag
    _merge(conn, fid)
    conn.execute("UPDATE issue SET archived_until='2026-10-01', wait_since='2026-09-01' WHERE id=?", (fid,))
    conn.commit()
    for m in (0, 30, 600):
        assert _check(conn, clock, probe, m) == []
    assert _stalls(conn) == [] and probe.alerts == []


def test_disposition_origin_refuses_a_recheck_issue(conn):
    iid = tracker.create(conn, "발견처", size="S")
    at = _put(conn, iid)
    _row, why = disposition._check_origin(conn, iid, tracker.today_str())
    assert why == f"발견처 #{iid} 은 다시 챙길 날 {recheck.day(at)}이 걸려 있다 — 사람이 띄운다"


def test_disposition_approve_refuses_a_recheck_coord(conn, monkeypatch):
    monkeypatch.setattr(disposition.defaults, "get", lambda conn, key: True)
    monkeypatch.setattr(tracker, "coord_slot", lambda conn: {"bg_id": "cccc1111"})
    cid = tracker.create(conn, "큰 일", size="L", tags=tracker.COORD_TAG)
    at = _put(conn, cid)
    assert disposition._check_approve(conn, cid, {}, "cccc1111", tracker.today_str()) == (
        "발견처", f"조정 이슈 #{cid} 은 다시 챙길 날 {recheck.day(at)}이 걸려 있다 — 사람이 띄운다")


def test_close_api_does_not_launch_a_held_next_member(conn, fired, registry, monkeypatch):  # noqa: F811
    capture_notes(monkeypatch)
    notices_to_phone()
    a, b = _chain(conn)
    at = _put(conn, b)
    code, out = issues.handle_close_api(a, "판 1 끝", end="완료")
    assert code == 200 and f"next: #{b}" in out
    assert f"next-held: 다시 챙길 날 {recheck.day(at)}이 걸려 있다 — 발사하지 않았다" in out
    assert "next-archived" not in out and fired == []


def test_hand_launch_keeps_the_date(conn, fired, registry):  # noqa: F811
    iid = tracker.create(conn, "기다림", size="S")
    _put(conn, iid)
    before = _three(conn, iid)
    assert issues._auto_launch(conn, iid, {}, by="hand").startswith("launched") and fired == [iid]
    assert _three(conn, iid) == before
