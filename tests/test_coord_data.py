"""조정자 세션 판 1 데이터 층(이슈 #841 spec 10절)."""
import pytest

import issues
import notifications
import notify
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def test_new_tables_exist(conn):
    names = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"session_lease", "coord_slot", "coord_event"} <= names


def test_repair_is_bound_but_not_hand_attachable():
    assert "repair" in tracker.ORIGINS
    assert "repair" not in tracker.ATTACH_ORIGINS
    assert "launch" not in tracker.ATTACH_ORIGINS


def test_add_session_records_origin(conn):
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", "", "aaaaaaaa", origin="repair")
    assert tracker.sessions_for(conn, iid)[0]["origin"] == "repair"
    with pytest.raises(ValueError):
        tracker.add_session(conn, iid, "lbl", "", "bbbbbbbb", origin="attach")


def test_lease_lifecycle(conn):
    lid = tracker.lease_add(conn, 7, "relay", "aaaaaaaa", "bbbbbbbb")
    assert [r["id"] for r in tracker.leases_open(conn, 7)] == [lid]
    assert tracker.leases_open(conn, 8) == []
    assert tracker.lease_mark(conn, lid, "stop_sent_at") is True
    assert tracker.lease_mark(conn, lid, "stop_sent_at") is False   # 한 번만 찍는다
    tracker.lease_mark(conn, lid, "closed_at")
    assert tracker.leases_open(conn) == []
    with pytest.raises(ValueError):
        tracker.lease_add(conn, 7, "nope", "a", "b")
    with pytest.raises(ValueError):
        tracker.lease_mark(conn, lid, "started")


def test_lease_mark_stamps_the_given_time_once(conn):
    """`at` 은 찍을 시각이다 — 정지를 보낸 시각이 알림 시점을 가르는 입력이라 시계를 주입하는 쪽이 같은
    시계로 찍는다. 이미 찍힌 칸은 `at` 으로도 못 덮는다."""
    lid = tracker.lease_add(conn, 7, "relay", "aaaaaaaa", "bbbbbbbb")
    assert tracker.lease_mark(conn, lid, "stop_sent_at", at="2026-10-01T12:00:00") is True
    assert tracker.lease_mark(conn, lid, "stop_sent_at", at="2026-10-01T13:00:00") is False
    [row] = tracker.leases_open(conn, 7)
    assert row["stop_sent_at"] == "2026-10-01T12:00:00"
    assert row["alerted_at"] is None
    assert tracker.lease_mark(conn, lid, "alerted_at") is True                  # at 이 없으면 지금
    assert tracker.leases_open(conn, 7)[0]["alerted_at"]


def test_lease_mark_old_stamps_every_open_lease_of_that_old_generation_once(conn):
    """PF-T3d — 정지·알림 표는 옛 세대 단위다. 그 옛 세대의 열린 잠금 전부에 한 문장으로 찍고, 하나라도 처음
    찍었을 때만 True 다(동시에 도는 두 정리 가운데 한쪽만 보낸다). 다른 옛 세대와 닫힌 잠금은 그대로다."""
    a1 = tracker.lease_add(conn, 7, "coord", "aaaaaaaa", "bbbbbbbb")
    a2 = tracker.lease_add(conn, 8, "coord", "aaaaaaaa", "bbbbbbbb")
    shut = tracker.lease_add(conn, 9, "coord", "aaaaaaaa", "bbbbbbbb")
    other = tracker.lease_add(conn, 7, "relay", "cccccccc", "dddddddd")
    tracker.lease_mark(conn, shut, "closed_at")
    assert tracker.lease_mark_old(conn, "aaaaaaaa", "stop_sent_at", at="2026-10-01T12:00:00") is True
    assert tracker.lease_mark_old(conn, "aaaaaaaa", "stop_sent_at", at="2026-10-01T13:00:00") is False
    rows = {r["id"]: r for r in conn.execute("SELECT * FROM session_lease")}
    assert rows[a1]["stop_sent_at"] == rows[a2]["stop_sent_at"] == "2026-10-01T12:00:00"
    assert rows[shut]["stop_sent_at"] is None and rows[other]["stop_sent_at"] is None
    assert tracker.lease_mark_old(conn, "aaaaaaaa", "alerted_at") is True       # at 이 없으면 지금
    with pytest.raises(ValueError):
        tracker.lease_mark_old(conn, "aaaaaaaa", "closed_at")                   # 닫기는 잠금마다다


def test_coord_slot_is_one_row(conn):
    assert tracker.coord_slot(conn) is None
    tracker.coord_slot_set(conn, "", "aaaaaaaa", 1)
    tracker.coord_slot_set(conn, "s2", "bbbbbbbb", 2)
    slot = tracker.coord_slot(conn)
    assert (slot["bg_id"], slot["gen"], slot["sid"]) == ("bbbbbbbb", 2, "s2")
    assert conn.execute("SELECT COUNT(*) FROM coord_slot").fetchone()[0] == 1


def test_coord_slot_fill_sid_fills_only_the_same_empty_slot_and_keeps_since(conn):
    assert tracker.coord_slot_fill_sid(conn, "aaaaaaaa", "s-a") is False   # 칸이 비었다
    tracker.coord_slot_set(conn, "", "aaaaaaaa", 1)
    conn.execute("UPDATE coord_slot SET since='2026-01-01T00:00:00'")
    conn.commit()
    assert tracker.coord_slot_fill_sid(conn, "bbbbbbbb", "s-b") is False   # 칸이 다른 세대로 바뀌었다
    assert tracker.coord_slot_fill_sid(conn, "aaaaaaaa", "s-a") is True
    assert tracker.coord_slot_fill_sid(conn, "aaaaaaaa", "s-z") is False   # 이미 채웠다
    slot = tracker.coord_slot(conn)
    assert (slot["sid"], slot["since"]) == ("s-a", "2026-01-01T00:00:00")  # 띄운 시각은 그대로


def test_coord_event_claim_done_release(conn):
    e1 = tracker.coord_event_add(conn, 10, 11, "close", "완료 — 요약")
    e2 = tracker.coord_event_add(conn, 10, 12, "merge", "abc1234")
    assert [r["id"] for r in tracker.coord_events_pending(conn)] == [e1, e2]
    assert tracker.coord_event_claim(conn, e1) is True
    assert tracker.coord_event_claim(conn, e1) is False        # 두 번 못 잡는다
    assert [r["id"] for r in tracker.coord_events_pending(conn)] == [e2]
    tracker.coord_event_done(conn, [e1])
    assert tracker.coord_last_delivered(conn, 10) is not None
    assert tracker.coord_last_delivered(conn, 99) is None
    tracker.coord_event_claim(conn, e2)
    rows = tracker.coord_event_release(conn, [e2])
    assert rows[0]["tries"] == 1 and rows[0]["claimed_at"] is None
    tracker.coord_event_claim(conn, e2)
    rows = tracker.coord_event_release(conn, [e2], count=False)
    assert rows[0]["tries"] == 1                                 # 세지 않고 풀기만
    assert [r["id"] for r in tracker.coord_events_pending(conn)] == [e2]
    with pytest.raises(ValueError):
        tracker.coord_event_add(conn, 10, 11, "nope", "x")


def test_stale_claim_is_pending_again(conn):
    """선점한 콘솔이 죽으면 10분 뒤 다시 보낼 수 있다."""
    e = tracker.coord_event_add(conn, 10, 11, "close", "x")
    conn.execute("UPDATE coord_event SET claimed_at='2000-01-01T00:00:00'"
                 " WHERE id=?", (e,))
    conn.commit()
    assert [r["id"] for r in tracker.coord_events_pending(conn)] == [e]
    assert tracker.coord_event_claim(conn, e) is True


def test_coord_issues_open_and_the_tag_is_not_inherited(conn):
    a = tracker.create(conn, "큰 일", size="L", tags="조정")
    tracker.create(conn, "일반", size="S")
    done = tracker.create(conn, "끝난 큰 일", size="L", tags="조정")
    tracker.update(conn, done, state="done")
    assert [r["id"] for r in tracker.coord_issues_open(conn)] == [a]
    assert issues._strip_wait("조정,foo,wait:push") == "foo"


def test_web_followup_does_not_inherit_the_coord_tag(conn):
    iid = tracker.create(conn, "큰 일", size="L", tags="조정,foo")
    issues.handle_followup(iid, {"title": ["후속"], "size": ["S"]})
    kid = [r for r in conn.execute(
        "SELECT * FROM issue WHERE parent_id=?", (iid,))][0]
    assert "조정" not in kid["tags"].split(",") and "foo" in kid["tags"].split(",")


def test_log_last_at(conn):
    iid = tracker.create(conn, "큰 일", size="L")
    assert tracker.log_last_at(conn, iid, "[계획 원장]") is None
    tracker.add_log(conn, iid, "[계획 원장] 갱신 — 조각 1개(계획 1)")
    tracker.add_log(conn, iid, "[대화] 다른 줄")
    assert tracker.log_last_at(conn, iid, "[계획 원장]") is not None


def test_coord_notify_kind_is_a_request():
    assert "coord" in notify.KINDS and "coord" not in notify.NOTICE_KINDS
    assert notifications.KIND_LABEL["coord"] == "이슈 조정자"
