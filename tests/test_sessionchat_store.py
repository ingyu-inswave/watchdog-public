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
                    "state", "reason", "resend_of", "updated", "child_id", "once", "due", "via",
                    "voice_dur", "stt_then", "stt_ratio", "fate", "fate_row"}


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


def test_session_chat_resent_counts_only_later_copies_that_went(conn):
    """이슈 #20110 — 다시 보낸 사본은 이슈 전체에서 찾되, 이 행 뒤에 섰고 못 가거나 거두지 않은 것만 센다."""
    iid, other = (tracker.create(conn, "대화 이슈", size="M") for _ in range(2))
    n = iter(range(1, 9))

    def add(state, of=None, sid=SID):
        return tracker.add_session_chat(conn, iid, sid, f"c0000000{next(n)}", "socket", "가", [], state=state, resend_of=of)
    first = add("failed")
    bad = add("failed", first)
    assert not tracker.session_chat_resent(conn, iid, first)
    went = add("sent", first, sid="새-세대")
    assert tracker.session_chat_resent(conn, iid, first) and tracker.session_chat_resent(conn, iid, bad)
    assert tracker.session_chat_resent(conn, iid, first) == went                  # 간 사본의 행 번호다
    assert not tracker.session_chat_resent(conn, iid, went)          # 간 사본이 읽히기 전에 멈췄으면 그것을 다시 보낸다
    assert not tracker.session_chat_resent(conn, iid, add("failed")) and not tracker.session_chat_resent(conn, other, first)


def test_old_db_gets_due_and_via_at_the_end():
    """옛 DB 도 connect 한 번으로 두 칸이 끝에 붙는다(이슈 #20289) — CREATE TABLE 과 `_MIGRATE_COLS` 차례가 같다."""
    c = tracker.connect()
    for col in ("stt_ratio", "stt_then", "voice_dur"):          # 뒤에 선 음성 칸(이슈 #20346)도 없던 DB 다
        c.execute(f"ALTER TABLE issue_session_chat DROP COLUMN {col}")
    c.execute("ALTER TABLE issue_session_chat DROP COLUMN via")
    c.execute("ALTER TABLE issue_session_chat DROP COLUMN due")
    c.commit()
    c.close()
    c = tracker.connect()
    try:
        cols = [r["name"] for r in c.execute("PRAGMA table_info(issue_session_chat)")]
    finally:
        c.close()
    assert cols[-5:-3] == ["due", "via"]


def test_pre_rows_are_not_session_chats(conn):
    """보내기 전 행(임시저장·예약)은 「보낸 글」이 아니다 — 바람 sid 가 들어도 그 세션 글에 안 든다."""
    iid = tracker.create(conn, "대화 이슈", size="M")
    sent = tracker.add_session_chat(conn, iid, SID, "c00000001", "socket", "간 글", [])
    kept = tracker.add_session_chat(conn, iid, SID, "c00000002", "socket", "둔 글", [], state="kept")
    sched = tracker.add_session_chat(conn, iid, "", "c00000003", "socket", "걸 글", [], state="sched",
                                     due="2026-12-12T09:00:00")
    early = tracker.add_session_chat(conn, iid, "", "c00000004", "socket", "먼저 갈 글", [], state="sched",
                                     due="2026-12-11T18:00:00")
    assert [r["id"] for r in tracker.session_chats(conn, iid, SID)] == [sent]
    assert [r["id"] for r in tracker.pre_chats(conn, iid)] == [early, sched, kept]
    assert tracker.pre_count(conn, iid) == 3
    assert tracker.session_chat_row(conn, iid, sched)["due"] == "2026-12-12T09:00:00"
    assert tracker.session_chat_row(conn, iid + 1, sched) is None
    assert tracker.CHAT_NOT_PRE == "(state NOT IN ('kept','sched','hold','stt') AND NOT (state='failed' AND voice_dur>0 AND text=''))"


def test_claim_has_one_winner_and_moves_created(conn, monkeypatch):
    iid = tracker.create(conn, "대화 이슈", size="M")
    cid = tracker.add_session_chat(conn, iid, "", "c00000005", "socket", "걸 글", [], state="sched",
                                   due="2026-12-12T09:00:00", reason="limit")
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-12T09:00:07")
    kw = dict(state="sent", mode="socket", sid=SID, via="sched", only_from="sched", only_due="2026-12-12T09:00:00")
    assert tracker.claim_session_chat(conn, cid, **kw) == 1
    assert tracker.claim_session_chat(conn, cid, **kw) == 0
    r = tracker.session_chat_row(conn, iid, cid)
    assert (r["state"], r["mode"], r["sid"], r["via"], r["reason"]) == ("sent", "socket", SID, "sched", "")
    assert (r["created"], r["updated"], r["due"]) == ("2026-12-12T09:00:07", "2026-12-12T09:00:07", "2026-12-12T09:00:00")


def test_claim_loses_when_the_due_moved(conn):
    iid = tracker.create(conn, "대화 이슈", size="M")
    cid = tracker.add_session_chat(conn, iid, "", "c00000006", "socket", "걸 글", [], state="sched",
                                   due="2026-12-12T09:00:00")
    assert tracker.set_session_chat_pre(conn, cid, iid, state="sched", due="2026-12-12T10:00:00", reason="",
                                        only_from="sched", only_due="2026-12-12T09:00:00") == 1
    assert tracker.claim_session_chat(conn, cid, state="sent", mode="socket", sid=SID, via="sched",
                                      only_from="sched", only_due="2026-12-12T09:00:00") == 0


def test_set_pre_and_delete_touch_only_pre_rows(conn):
    iid = tracker.create(conn, "대화 이슈", size="M")
    sent = tracker.add_session_chat(conn, iid, SID, "c00000007", "socket", "간 글", [])
    kept = tracker.add_session_chat(conn, iid, "", "c00000008", "socket", "둔 글", [], state="kept")
    lost = tracker.add_session_chat(conn, iid, "", "c00000009", "socket", "못 간 예약", [], state="failed", via="sched")
    plain = tracker.add_session_chat(conn, iid, SID, "c0000000a", "socket", "못 간 글", [], state="failed")
    assert tracker.set_session_chat_pre(conn, sent, iid, state="kept", due="", reason="",
                                        only_from="sent", only_due="") == 0
    assert tracker.set_session_chat_pre(conn, kept, iid, state="sched", due="2026-12-12T09:00:00", reason="",
                                        only_from="kept", only_due="") == 1
    assert tracker.delete_pre_chat(conn, iid + 1, kept) == 0
    assert [tracker.delete_pre_chat(conn, iid, c) for c in (sent, kept, lost, plain)] == [0, 1, 1, 0]


def test_set_state_can_write_via_and_sid(conn):
    iid = tracker.create(conn, "대화 이슈", size="M")
    cid = tracker.add_session_chat(conn, iid, "", "c0000000b", "socket", "걸 글", [], state="sched",
                                   due="2026-12-12T09:00:00")
    assert tracker.set_session_chat_state(conn, cid, "failed", reason="이슈가 닫혔다", only_from="sched",
                                          via="sched", sid=SID) == 1
    r = tracker.session_chat_row(conn, iid, cid)
    assert (r["state"], r["via"], r["sid"], r["reason"]) == ("failed", "sched", SID, "이슈가 닫혔다")
