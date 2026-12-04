"""이슈 화면 세션 대화(이슈 #769) — 보낸 글의 정본 표 issue_session_chat."""
import tracker
from sessionchat_data import SID, SID2


def test_session_chat_roundtrip_oldest_first(conn):
    iid = tracker.create(conn, "대화 이슈", size="M")
    a = tracker.add_session_chat(conn, iid, SID, "20260925120000-aaaaaaaa", "session", "안녕", [3, 4])
    b = tracker.add_session_chat(conn, iid, SID, "20260925120100-bbbbbbbb", "resume", "", [])
    rows = tracker.session_chats(conn, iid, SID)
    assert [r["id"] for r in rows] == [a, b]
    assert (rows[0]["fids"], rows[1]["fids"]) == ("3,4", "")
    assert (rows[0]["mode"], rows[1]["mode"]) == ("session", "resume")
    assert rows[0]["text"] == "안녕" and rows[0]["created"]
    assert tracker.session_chats(conn, iid, SID2) == []


def test_session_chats_limit_keeps_the_newest(conn):
    iid = tracker.create(conn, "대화 이슈", size="M")
    ids = [tracker.add_session_chat(conn, iid, SID, f"2026092512{i:04d}-aaaaaaaa", "session", str(i), [])
           for i in range(10)]
    assert [r["id"] for r in tracker.session_chats(conn, iid, SID, limit=3)] == ids[-3:]


def test_gchat_table_keeps_its_own_columns(conn):
    """이름 충돌 회귀 방지 — 구글 채팅 표(issue_chat, #596)와 이 표는 따로다."""
    gchat = {r[1] for r in conn.execute("PRAGMA table_info(issue_chat)")}
    assert {"space", "msg", "sender"} <= gchat
    mine = {r[1] for r in conn.execute("PRAGMA table_info(issue_session_chat)")}
    assert mine == {"id", "issue_id", "sid", "mid", "mode", "text", "fids", "created",
                    "state", "reason", "resend_of", "updated"}


def test_issue_delete_keeps_session_chat_rows(conn):
    """이슈를 지워도 보낸 글은 남는다(issue_log 와 같은 운명, spec 9절)."""
    iid = tracker.create(conn, "지울 이슈", size="M")
    tracker.add_session_chat(conn, iid, SID, "20260925120000-aaaaaaaa", "session", "남는다", [])
    tracker.delete(conn, iid)
    assert [r["text"] for r in tracker.session_chats(conn, iid, SID)] == ["남는다"]


def test_set_session_chat_state_always_writes_updated(conn, monkeypatch):
    """F11 — 상태 전이 도우미 하나. updated 를 늘 쓰고, reason 은 줄 때만, only_from 이면 그 상태일 때만."""
    iid = tracker.create(conn, "대화 이슈", size="M")
    cid = tracker.add_session_chat(conn, iid, SID, "c00000001", "resume", "가", [], state="held")
    monkeypatch.setattr(tracker, "_now", lambda: "2099-01-01T00:00:00")
    assert tracker.set_session_chat_state(conn, cid, "sent", only_from="failed") == 0
    assert tracker.session_chats(conn, iid, SID)[0]["updated"] != "2099-01-01T00:00:00"
    assert tracker.set_session_chat_state(conn, cid, "failed", reason="소켓", only_from="held") == 1
    r = tracker.session_chats(conn, iid, SID)[0]
    assert (r["state"], r["reason"], r["updated"]) == ("failed", "소켓", "2099-01-01T00:00:00")
    assert tracker.set_session_chat_state(conn, cid, "sent") == 1
    assert tracker.session_chats(conn, iid, SID)[0]["reason"] == "소켓"
