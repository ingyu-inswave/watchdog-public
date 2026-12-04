"""session_event 기록·조회(스펙 2026-08-17 C·D). DB 격리는 conftest 의
autouse fixture(_isolate_tracker_db)가 한다 — test_lineage.py 와 같은 방식으로
tracker.connect() 를 인자 없이 부른다."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tracker  # noqa: E402


def test_add_session_records_launch():
    conn = tracker.connect()
    iid = tracker.create(conn, "작업", size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="abcd1234")
    evs = tracker.events(conn)
    # 등록 이벤트(이슈 #619)가 아래 깔린다 — 최신순이라 발사가 먼저다.
    # bg_id·detail 은 발사 행에서만 잰다: 등록 행의 세션 칸은 **돌린 환경**
    # (`CLAUDE_CODE_SESSION_ID`)을 따라가므로 여기서 단언하면 벽시계 flake 와
    # 같은 얼굴이 된다.
    assert [e["kind"] for e in evs] == ["launch", "create"]
    assert (evs[0]["issue_id"], evs[0]["bg_id"], evs[0]["detail"]) == (
        iid, "abcd1234", "i1x1")
    conn.close()


def test_add_session_auto_kind():
    conn = tracker.connect()
    iid = tracker.create(conn, "작업", size="M")
    tracker.add_session(conn, iid, "i1x2", bg_id="beef1234", auto=True)
    assert tracker.events(conn)[0]["kind"] == "auto_launch"
    conn.close()


def test_update_records_close_and_reopen():
    conn = tracker.connect()
    iid = tracker.create(conn, "작업", size="M")
    tracker.update(conn, iid, state="done")
    tracker.update(conn, iid, state="done")     # 재시도 — 이벤트 없음
    tracker.update(conn, iid, state="open")
    kinds = [e["kind"] for e in tracker.events(conn)]
    assert kinds == ["reopen", "close", "create"]   # 최신순(등록은 #619)
    conn.close()


def test_update_without_state_records_nothing():
    conn = tracker.connect()
    iid = tracker.create(conn, "작업", size="M")
    before = len(tracker.events(conn))           # 등록 이벤트 1건(이슈 #619)
    tracker.update(conn, iid, title="다른 제목")
    assert len(tracker.events(conn)) == before
    conn.close()


def test_add_report_records():
    conn = tracker.connect()
    iid = tracker.create(conn, "작업", size="M")
    tracker.add_report(conn, iid, "1회차", 10)
    ev = tracker.events(conn)[0]
    assert (ev["kind"], ev["detail"]) == ("report", "1회차")
    conn.close()


def test_events_filters():
    conn = tracker.connect()
    iid = tracker.create(conn, "작업", size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="abcd1234")
    tracker.update(conn, iid, state="done")
    assert [e["kind"] for e in tracker.events(conn, kinds=("close",))] == ["close"]
    assert len(tracker.events(conn, limit=1)) == 1
    assert tracker.events(conn, since="2099-01-01T00:00:00") == []
    conn.close()


def test_notify_sessions_and_chain_has_notify():
    conn = tracker.connect()
    a = tracker.create(conn, "부모", size="M")
    b = tracker.create(conn, "후속", parent_id=a, size="M")
    tracker.add_session(conn, a, "i1x1", bg_id="abcd1234", notify=1)
    tracker.add_session(conn, b, "i2x1", bg_id="beef1234")
    assert tracker.notify_sessions(conn, ["abcd1234", "beef1234"]) == \
        [{"bg_id": "abcd1234", "issue_id": a, "title": "부모"}]
    assert tracker.chain_has_notify(conn, b) is True      # 사슬 어디든 1개면
    c = tracker.create(conn, "남", size="M")
    assert tracker.chain_has_notify(conn, c) is False
    conn.close()
