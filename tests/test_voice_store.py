"""음성 메시지 행과 `stt` 상태(이슈 #20346 — 설계 3.2·3.3, 계획 Task 1)."""
import pytest

import chatsched
import sessionchat_data as sd
import talk_data as tk
import talkflow
import tracker

NEW = ("voice_dur", "stt_then", "stt_ratio")
NOW = "2026-12-24T09:00:00"


def _voice(conn, iid, mid="c000v0001", state="stt", text="", sid=sd.SID, dur=10, then="send", **kw):
    return tracker.add_session_chat(conn, iid, sid, mid, "socket", text, [], state=state, voice_dur=dur,
                                    stt_then=then, **kw)


def _row(conn, iid, cid):
    return tracker.session_chat_row(conn, iid, cid)


@pytest.fixture
def iid(conn):
    return tracker.create(conn, "음성 이슈", size="M")


def test_old_db_gets_voice_columns_at_the_end():
    """옛 DB 도 connect 한 번으로 세 칸이 같은 차례로 붙는다. 뒤의 둘은 나중에 더한 글끼리의 관계다(이슈 #20705)."""
    c = tracker.connect()
    for col in reversed((*NEW, "fate", "fate_row")):
        c.execute(f"ALTER TABLE issue_session_chat DROP COLUMN {col}")
    c.commit()
    c.close()
    c = tracker.connect()
    try:
        info = list(c.execute("PRAGMA table_info(issue_session_chat)"))
    finally:
        c.close()
    assert [(r["name"], r["type"], r["notnull"]) for r in info[-6:]] == [
        ("via", "TEXT", 1), ("voice_dur", "INTEGER", 1), ("stt_then", "TEXT", 1), ("stt_ratio", "REAL", 1),
        ("fate", "TEXT", 1), ("fate_row", "INTEGER", 0)]


def test_plain_text_row_has_empty_voice_columns(conn, iid):
    cid = tracker.add_session_chat(conn, iid, sd.SID, "c000t0001", "socket", "글", [])
    r = _row(conn, iid, cid)
    assert (r["voice_dur"], r["stt_then"], r["stt_ratio"]) == (0, "", 0)


def test_stt_row_is_not_sent_nor_kept(conn, iid):
    """`stt` 는 보낸 글도 임시저장·예약도 아니다 — 상한만 센다. 임시저장·예약 조작의 상태는 둘뿐이다."""
    cid = _voice(conn, iid)
    assert tracker.session_chats(conn, iid, sd.SID) == [] == tracker.talk_chats(conn, iid)
    assert tracker.pre_chats(conn, iid) == []
    assert tracker.pre_count(conn, iid) == 1
    assert tracker.CHAT_PRE_STATES == ("kept", "sched", "hold", "stt") and chatsched.PRE == ("kept", "sched")
    assert tracker.CHAT_NOT_PRE == "(state NOT IN ('kept','sched','hold','stt') AND NOT (state='failed' AND voice_dur>0 AND text=''))"
    assert tracker.set_session_chat_pre(conn, cid, iid, state="kept", due="", reason="", only_from="stt",
                                        only_due="") == 0


def test_stt_rows_fill_the_cap(conn, iid):
    for i in range(chatsched.CAP):
        _voice(conn, iid, mid=f"c{i:08x}")
    assert tracker.pre_count(conn, iid) == chatsched.CAP == 50


@pytest.mark.parametrize("then,back", [("send", ""), ("edit", NOW)])
def test_stt_send_row_brings_an_archived_chat_back(conn, iid, then, back):
    conn.execute("INSERT INTO plain_chat(issue_id, created, archived_at) VALUES(?,?,?)", (iid, NOW, NOW))
    conn.commit()
    _voice(conn, iid, then=then)
    assert conn.execute("SELECT archived_at FROM plain_chat WHERE issue_id=?", (iid,)).fetchone()[0] == back


def test_stt_done_writes_once_and_keeps_state_and_the_drop_stamp(conn, iid, monkeypatch):
    cid = _voice(conn, iid)
    assert tracker.stt_drop(conn, iid, cid) == 1
    stamp = _row(conn, iid, cid)["updated"]                          # 지우는 일이 이 도장으로 자기 행을 가린다
    monkeypatch.setattr(tracker, "_now", lambda: NOW)
    assert tracker.stt_done(conn, cid, "받아쓴 글", 2.5) == 1
    assert tracker.stt_done(conn, cid, "다른 글", 1.0) == 0
    r = _row(conn, iid, cid)
    assert (r["text"], r["stt_ratio"], r["state"], r["reason"], r["updated"]) == ("받아쓴 글", 2.5, "stt", "drop", stamp)
    other = _voice(conn, iid, mid="c000v0009")
    tracker.stt_done(conn, other, "글", 1.0)
    assert _row(conn, iid, other)["updated"] == NOW


def test_stt_to_kept_needs_text_and_moves_created(conn, iid, monkeypatch):
    cid = _voice(conn, iid, then="edit")
    assert tracker.stt_to_kept(conn, cid) == 0                       # 아직 글이 없다
    tracker.stt_done(conn, cid, "받아쓴 글", 2.0)
    monkeypatch.setattr(tracker, "_now", lambda: NOW)
    assert tracker.stt_to_kept(conn, cid) == 1
    assert tracker.stt_to_kept(conn, cid) == 0
    r = _row(conn, iid, cid)
    assert (r["state"], r["reason"], r["created"], r["updated"]) == ("kept", "", NOW, NOW)
    assert [c["id"] for c in tracker.pre_chats(conn, iid)] == [cid]


def test_stt_to_sched_needs_text(conn, iid):
    cid = _voice(conn, iid)
    assert tracker.stt_to_sched(conn, cid, NOW, "limit") == 0
    tracker.stt_done(conn, cid, "받아쓴 글", 2.0)
    assert tracker.stt_to_sched(conn, cid, NOW, "limit") == 1
    r = _row(conn, iid, cid)
    assert (r["state"], r["due"], r["reason"]) == ("sched", NOW, "limit")


def test_drop_pending_row_is_not_sent_until_undropped(conn, iid):
    """지움 대기 행은 잡기·임시저장·미룸·실패가 모두 0 이고, 되돌리면 된다."""
    cid = _voice(conn, iid)
    tracker.stt_done(conn, cid, "받아쓴 글", 2.0)
    assert tracker.stt_undrop(conn, iid, cid) == 0
    assert tracker.stt_drop(conn, iid + 1, cid) == 0
    assert tracker.stt_drop(conn, iid, cid) == 1
    assert tracker.stt_drop(conn, iid, cid) == 0
    assert _row(conn, iid, cid)["reason"] == tracker.STT_DROP == "drop"
    kw = dict(state="sent", mode="socket", sid=sd.SID, via="", only_from="stt", only_due="")
    assert tracker.claim_session_chat(conn, cid, **kw) == 0
    assert tracker.stt_to_kept(conn, cid) == 0
    assert tracker.stt_to_sched(conn, cid, NOW, "limit") == 0
    assert tracker.stt_fail(conn, cid, "실패") == 0
    assert tracker.stt_undrop(conn, iid + 1, cid) == 0
    assert tracker.stt_undrop(conn, iid, cid) == 1
    assert tracker.claim_session_chat(conn, cid, **kw) == 1
    assert _row(conn, iid, cid)["state"] == "sent"


def test_two_connections_race_for_one_claim(conn, iid):
    cid = _voice(conn, iid)
    tracker.stt_done(conn, cid, "받아쓴 글", 2.0)
    other = tracker.connect()
    try:
        kw = dict(state="sent", mode="socket", sid=sd.SID, via="", only_from="stt", only_due="")
        assert sorted((tracker.claim_session_chat(conn, cid, **kw), tracker.claim_session_chat(other, cid, **kw))) == [0, 1]
    finally:
        other.close()


def test_stt_fail_then_again(conn, iid):
    cid = _voice(conn, iid, sid="")
    assert tracker.stt_again(conn, iid, cid) == 0                    # 아직 실패가 아니다
    assert tracker.stt_fail(conn, cid, "들린 말이 없다") == 1
    assert tracker.stt_fail(conn, cid, "또") == 0
    r = _row(conn, iid, cid)
    assert (r["state"], r["reason"], r["sid"]) == ("failed", "들린 말이 없다", "")
    assert tracker.stt_again(conn, iid + 1, cid) == 0
    assert tracker.stt_again(conn, iid, cid) == 1
    r = _row(conn, iid, cid)
    assert (r["state"], r["reason"]) == ("stt", "")
    assert tracker.stt_fail(conn, cid, "닫힘", sid=sd.SID2) == 1
    assert _row(conn, iid, cid)["sid"] == sd.SID2


def test_again_refuses_send_failures_and_text_rows(conn, iid):
    sent_fail = _voice(conn, iid, mid="c000v0002", state="failed", text="받아쓴 글")
    plain = tracker.add_session_chat(conn, iid, sd.SID, "c000t0002", "socket", "", [], state="failed")
    assert tracker.stt_again(conn, iid, sent_fail) == 0 == tracker.stt_again(conn, iid, plain)


def test_delete_pre_takes_stt_and_failed_transcripts_only(conn, iid):
    stt = _voice(conn, iid, mid="c000v0003")
    failed = _voice(conn, iid, mid="c000v0004", state="failed")
    sent_fail = _voice(conn, iid, mid="c000v0005", state="failed", text="받아쓴 글")
    plain = tracker.add_session_chat(conn, iid, sd.SID, "c000t0003", "socket", "", [], state="failed")
    assert [tracker.delete_pre_chat(conn, iid, c) for c in (stt, failed, sent_fail, plain)] == [1, 1, 0, 0]


def test_stt_rows_and_ratios(conn, iid):
    a = _voice(conn, iid, mid="c000v0006")
    b = _voice(conn, iid, mid="c000v0007")
    c = _voice(conn, iid, mid="c000v0008")
    _voice(conn, iid, mid="c000v0009", state="sent", text="간 글")
    assert [r["id"] for r in tracker.stt_rows(conn)] == [a, b, c]
    assert tracker.stt_ratios(conn) == []
    tracker.stt_done(conn, a, "가", 1.5)
    tracker.stt_done(conn, c, "나", 3.5)
    assert tracker.stt_ratios(conn) == [3.5, 1.5]
    assert tracker.stt_ratios(conn, n=1) == [3.5]


def test_flow_splits_stt_rows_from_pre(tmp_path, monkeypatch):
    """흐름 자료 — `pre` 는 임시저장·예약(과 못 간 예약), `stt` 는 받아쓰는 행, 못 받아쓴 행(실이 있어도), 어느
    실도 안 그리는 못 보낸 음성 행. 실이 그리는 못 보낸 음성은 보통 말풍선이다."""
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "음성 흐름", size="S")
        s1, _ = tk.session(conn, iid, 0, n=1)
        kept = tracker.add_session_chat(conn, iid, "", "c000f0001", "socket", "둔 글", [], state="kept")
        running = _voice(conn, iid, mid="c000f0002", sid=s1)
        orphan = _voice(conn, iid, mid="c000f0003", sid="", state="failed")
        unsent = _voice(conn, iid, mid="c000f0004", sid="", state="failed", text="못 간 글")
        lost = _voice(conn, iid, mid="c000f0005", sid=s1, state="failed")
        drawn = _voice(conn, iid, mid="c000f0007", sid=s1, state="failed", text="실이 그리는 못 간 글")
        limit = _voice(conn, iid, mid="c000f0006", sid="", state="failed", text="미뤘다 못 간 글", via="sched")
        f = talkflow.build(conn, iid, frm=tk.loc(0))
    finally:
        conn.close()
    assert [c["id"] for c in f["pre"]] == [kept, limit]
    assert [c["id"] for c in f["stt"]] == [running, orphan, unsent, lost]
    assert drawn not in [c["id"] for c in f["pre"] + f["stt"]]
