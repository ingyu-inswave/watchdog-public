"""새 세션으로 넘어가기(이슈 #20300) — 넘기는 중 표식 행·받아 둔 글 행·force 잠금 종류."""
import datetime as dt

import pytest

import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _ago(sec):
    return (dt.datetime.now() - dt.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S")


def test_begin_is_single(conn):
    iid = tracker.create(conn, "판", size="M")
    rid = tracker.relay_begin(conn, iid, {"old_bg": "aaaaaaaa"})
    assert isinstance(rid, int)
    assert tracker.relay_begin(conn, iid, {"old_bg": "aaaaaaaa"}) is None
    for state in ("stopping", "killing", "launching"):
        tracker.relay_set(conn, rid, state)
        assert tracker.relay_begin(conn, iid, {}) is None
    tracker.relay_set(conn, rid, "failed")
    again = tracker.relay_begin(conn, iid, {})
    assert isinstance(again, int) and again != rid
    row = conn.execute("SELECT * FROM session_ctl WHERE id=?", (again,)).fetchone()
    assert (row["kind"], row["sid"], row["state"]) == ("relay", "", "asked")


def test_begin_is_per_issue(conn):
    a = tracker.create(conn, "판 a", size="M")
    b = tracker.create(conn, "판 b", size="M")
    assert tracker.relay_begin(conn, a, {}) is not None
    assert tracker.relay_begin(conn, b, {}) is not None


def test_stale_mark_is_ignored(conn):
    iid = tracker.create(conn, "판", size="M")
    rid = tracker.relay_begin(conn, iid, {})
    assert tracker.relay_active(conn, iid)["id"] == rid
    conn.execute("UPDATE session_ctl SET updated=? WHERE id=?", (_ago(tracker.RELAY_STALE_SEC + 1), rid))
    conn.commit()
    assert tracker.relay_active(conn, iid) is None
    new = tracker.relay_begin(conn, iid, {})
    assert new is not None and new != rid


def test_active_is_none_when_done(conn):
    iid = tracker.create(conn, "판", size="M")
    assert tracker.relay_active(conn, iid) is None and tracker.relay_row(conn, iid) is None
    rid = tracker.relay_begin(conn, iid, {})
    tracker.relay_set(conn, rid, "done", new_bg="bbbbbbbb")
    assert tracker.relay_active(conn, iid) is None
    assert [r["id"] for r in tracker.relay_done_rows(conn, iid)] == [rid]
    assert tracker.relay_done_rows(conn, iid)[0]["d"]["new_bg"] == "bbbbbbbb"


def test_relay_row_detail_merges(conn):
    iid = tracker.create(conn, "판", size="M")
    rid = tracker.relay_begin(conn, iid, {"old_bg": "aaaaaaaa", "n_old": 3})
    assert tracker.relay_set(conn, rid, "stopping", busy=True) == 1
    r = tracker.relay_row(conn, iid)
    assert r["state"] == "stopping"
    assert r["d"] == {"old_bg": "aaaaaaaa", "n_old": 3, "busy": True}


@pytest.mark.parametrize("end", ["done", "failed"])
def test_finished_relay_row_does_not_come_back(conn, end):
    """끝난 행은 활성 단계로 못 돌아간다 — 늦은 스레드 쓰기가 표식(300초)을 다시 세우지 않는다(작업 1·2 리뷰 Minor 1)."""
    iid = tracker.create(conn, "판", size="M")
    rid = tracker.relay_begin(conn, iid, {})
    assert tracker.relay_set(conn, rid, end, why="끝") == 1
    old = (dt.datetime.now() - dt.timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE session_ctl SET updated=? WHERE id=?", (old, rid))
    conn.commit()
    for state in tracker.RELAY_ACTIVE:
        assert not tracker.relay_set(conn, rid, state, late=1)
    other = "failed" if end == "done" else "done"
    assert not tracker.relay_set(conn, rid, other)
    r = tracker.relay_row(conn, iid)
    assert (r["state"], r["updated"]) == (end, old) and "late" not in r["d"]
    assert tracker.relay_active(conn, iid) is None
    assert tracker.relay_set(conn, rid, end, extra=2) == 1          # 같은 끝 상태로 detail 만 더하기는 받는다
    assert tracker.relay_row(conn, iid)["d"] == {"why": "끝", "extra": 2}
    assert tracker.relay_by_id(conn, rid)["id"] == rid and tracker.relay_by_id(conn, 99999) is None


def test_relay_rows_do_not_leak_into_sid_reads(conn):
    """이슈 단위 행(sid='')은 sid 로 고르는 읽기(`session_ctls`)에 닿지 않는다."""
    iid = tracker.create(conn, "판", size="M")
    tracker.relay_begin(conn, iid, {})
    assert tracker.session_ctls(conn, "aaaaaaaa-1111") == []


def test_parked_rows_are_apart_from_wake_held(conn):
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session_chat(conn, iid, "s1", "m1", "socket", "깨우기 글", [], state="held")
    cid = tracker.park_chat(conn, iid, "m2", "받아 둘 글", [], kind="first")
    rows = tracker.parked_chats(conn, iid)
    assert [r["id"] for r in rows] == [cid]
    assert (rows[0]["sid"], rows[0]["via"], rows[0]["reason"], rows[0]["mode"]) == ("", "relay", "first", "socket")
    assert tracker.unpark_chat(conn, cid, sid="new", state="sent") == 1
    assert tracker.parked_chats(conn, iid) == []
    row = tracker.session_chat_row(conn, iid, cid)
    assert (row["sid"], row["state"], row["via"]) == ("new", "sent", "relay")
    assert tracker.unpark_chat(conn, cid, sid="other", state="sent") == 0   # 이미 넘긴 행은 다시 안 넘긴다


def test_repark_moves_an_existing_row(conn):
    iid = tracker.create(conn, "판", size="M")
    cid = tracker.add_session_chat(conn, iid, "old-sid", "m1", "socket", "큐 글", [], state="sent")
    assert tracker.repark_chat(conn, cid, kind="queue", only_from="failed") == 0
    assert tracker.repark_chat(conn, cid, kind="queue", only_from="sent") == 1
    rows = tracker.parked_chats(conn, iid)
    assert [(r["id"], r["sid"], r["via"], r["reason"], r["state"]) for r in rows] == [(cid, "", "relay", "queue", "held")]


def test_parked_order_is_id_order(conn):
    iid = tracker.create(conn, "판", size="M")
    a = tracker.park_chat(conn, iid, "m1", "하나", [], kind="first")
    b = tracker.park_chat(conn, iid, "m2", "둘", [7], kind="gap")
    assert [r["id"] for r in tracker.parked_chats(conn, iid)] == [a, b]
    assert tracker.session_chat_row(conn, iid, b)["fids"] == "7"


def test_drop_parked_only_drops_parked(conn):
    iid = tracker.create(conn, "판", size="M")
    sent = tracker.add_session_chat(conn, iid, "s1", "m1", "socket", "보낸 글", [], state="sent")
    held = tracker.add_session_chat(conn, iid, "s1", "m2", "socket", "깨우기 글", [], state="held")
    parked = tracker.park_chat(conn, iid, "m3", "받아 둘 글", [], kind="gap")
    other = tracker.create(conn, "남", size="M")
    assert tracker.drop_parked_chat(conn, iid, sent) == 0
    assert tracker.drop_parked_chat(conn, iid, held) == 0
    assert tracker.drop_parked_chat(conn, other, parked) == 0
    assert tracker.drop_parked_chat(conn, iid, parked) == 1
    assert tracker.session_chat_row(conn, iid, parked) is None
    assert tracker.session_chat_row(conn, iid, sent) is not None


def test_force_lease_kind(conn):
    iid = tracker.create(conn, "판", size="M")
    assert "force" in tracker.LEASE_KINDS
    lid = tracker.lease_add(conn, iid, "force", "aaaaaaaa", "bbbbbbbb")
    assert [x["id"] for x in tracker.leases_of(conn, iid)] == [lid]
    assert tracker.lease_handed_off(conn, iid) == set()
    tracker.lease_mark(conn, lid, "closed_at")
    assert tracker.lease_handed_off(conn, iid) == {"aaaaaaaa"}
