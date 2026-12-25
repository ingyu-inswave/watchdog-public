"""「보낸 글」로 읽는 곳마다 임시저장·예약·받아쓰는 중·못 받아쓴 행(과 들고 있는 `hold` 행, 이슈 #20705)이 빠진다(이슈 #20289 판 1 — 설계 3.1 목록과 계획 「읽는 곳 판정표」, `stt` 는 이슈 #20346)."""
import datetime as dt

import donefacts
import fieldwin
import screensend
import secretary
import secretary_board
import sessionacts
import sessionchat
import sessionchat_data as sd
import talklist
import talkmine
import tracker
import widefind
from helpers import new_issue

_N = [0]
SENT_AT, KEPT_AT = "2026-12-10T10:00:00", "2026-12-10T11:00:00"


def _put(conn, iid, state, text, at, sid=sd.SID, **kw):
    """글 행 하나 — `created`·`updated` 를 `at` 으로 → (id, mid)."""
    _N[0] += 1
    mid = f"c{_N[0]:08x}"
    cid = tracker.add_session_chat(conn, iid, sid, mid, "socket", text, [], state=state, **kw)
    conn.execute("UPDATE issue_session_chat SET created=?, updated=? WHERE id=?", (at, at, cid))
    conn.commit()
    return cid, mid


def _pair(conn, iid, sent="간 글은 열 글자를 넘긴다", kept="둔 글도 열 글자를 넘긴다"):
    _put(conn, iid, "sent", sent, SENT_AT)
    _put(conn, iid, "kept", kept, KEPT_AT)
    _put(conn, iid, "sched", kept, KEPT_AT, sid="", due="2026-12-12T09:00:00")
    _put(conn, iid, "hold", kept, KEPT_AT, due="2026-12-12T09:00:05")           # 들고 있는 글(이슈 #20705)도 아직 안 간 글이다
    _put(conn, iid, "stt", kept, KEPT_AT)                     # 받아썼지만 아직 안 간 음성 메시지(이슈 #20346)
    _put(conn, iid, "failed", "", KEPT_AT, voice_dur=5, stt_then="send")          # 못 받아쓴 녹음 — 간 글이 아니다


def test_talkmine_counts_only_sent_rows(conn):
    iid = sd.issue_with_session(conn)
    _pair(conn, iid)
    assert talkmine.count(conn, iid) == 1
    assert talkmine.version(conn, iid).startswith("1:")
    assert [it["text"] for it in talkmine.items(conn, iid, threads=[])] == ["간 글은 열 글자를 넘긴다"]


def test_widefind_reads_only_sent_rows(conn):
    iid = sd.issue_with_session(conn)
    _pair(conn, iid)
    assert widefind.load_asked(conn) == {iid: SENT_AT}
    assert [m.text for m in widefind.load_said(conn, "열").by_issue[iid]] == ["간 글은 열 글자를 넘긴다"]


def test_talklist_latest_is_the_sent_row(conn):
    iid = sd.issue_with_session(conn)
    _pair(conn, iid)
    _ev, chat = talklist._latest(conn)
    assert chat[iid][1] == "간 글은 열 글자를 넘긴다"


def test_donefacts_mine_is_the_sent_row(conn):
    iid = sd.issue_with_session(conn)
    _pair(conn, iid)
    assert donefacts.facts(conn, [iid])[iid]["mine"] == "간 글은 열 글자를 넘긴다"


def test_screensend_reads_only_sent_rows(conn):
    iid = sd.issue_with_session(conn)
    _pair(conn, iid)
    last, quote = screensend._chats(conn, [iid])
    assert (last[iid], quote[iid]) == (SENT_AT, "간 글은 열 글자를 넘긴다")
    other = sd.issue_with_session(conn)
    _put(conn, other, "kept", screensend.HEAD + " 둔 화면 보내기", KEPT_AT)
    _put(conn, other, "stt", screensend.HEAD + " 받아쓰는 화면 보내기", KEPT_AT)
    assert screensend._last_sent(conn, [other]) is None


def test_fieldwin_last_is_the_sent_row(conn):
    root = new_issue(conn, "[기술지원] 2026-12-07 고객사D", tags="기술지원,repo:edge")
    _put(conn, root, "sent", "간 글", "2026-12-10T16:30:00")
    _put(conn, root, "kept", "둔 글", "2026-12-10T18:00:00")
    _put(conn, root, "stt", "받아쓴 글", "2026-12-10T19:00:00")
    _put(conn, root, "failed", "", "2026-12-10T20:00:00", voice_dur=5)
    (w,) = fieldwin.collect(conn, {}, now=dt.datetime(2026, 12, 11, 9, 0))
    assert w["last"] == "2026-12-10T16:30:00"


def test_secretary_chat_at_is_the_sent_row(conn):
    iid = sd.issue_with_session(conn)
    _pair(conn, iid)
    assert secretary_board._chat_at(conn, iid) == secretary_board._epoch(SENT_AT)


def test_secretary_human_first_ignores_pre_rows(conn):
    iid = sd.issue_with_session(conn)
    for n, st in enumerate(tracker.CHAT_DRAFT_STATES):       # 몇 초 들고 있는 글(`hold`)은 센다 — tests/test_chathold.py
        tracker.add_session_chat(conn, iid, sd.SID, f"c0000b00{n}", "socket", "둔 글", [], state=st)
    tracker.add_session_chat(conn, iid, sd.SID, "c0000a003", "socket", "", [], state="stt", voice_dur=5)
    tracker.add_session_chat(conn, iid, sd.SID, "c0000a004", "socket", "", [], state="failed", voice_dur=5)
    assert secretary._human_first(conn, sd.SID) is False
    tracker.add_session_chat(conn, iid, sd.SID2, "c0000a002", "socket", "간 글", [])
    assert secretary._human_first(conn, sd.SID2) is True


def test_fragment_stamp_ignores_pre_rows(conn):
    iid = sd.issue_with_session(conn)

    def st():
        return sessionchat.fragment_stamp(conn, iid, sd.SID, path=None, reg=[], sids=[sd.SID])
    a = st()
    _put(conn, iid, "kept", "둔 글", KEPT_AT)
    assert st() == a
    _put(conn, iid, "stt", "받아쓴 글", KEPT_AT)
    _put(conn, iid, "failed", "", KEPT_AT, voice_dur=5)
    assert st() == a
    _put(conn, iid, "sent", "간 글", SENT_AT)
    assert st() != a


def test_chat_row_for_withdraw_and_resend_ignores_pre_rows(conn):
    iid = sd.issue_with_session(conn)
    _cid, mid = _put(conn, iid, "kept", "둔 글", KEPT_AT)
    assert sessionacts._chat_row(conn, iid, sd.SID, mid) is None
    _cid, mid = _put(conn, iid, "stt", "받아쓴 글", KEPT_AT)
    assert sessionacts._chat_row(conn, iid, sd.SID, mid) is None
    _cid, mid = _put(conn, iid, "failed", "", KEPT_AT, voice_dur=5)
    assert sessionacts._chat_row(conn, iid, sd.SID, mid) is None


def test_failed_messages_other_than_lost_recordings_still_count(conn):
    """글이 있는 음성 실패는 보내기 실패이고, 글 없이 그림만 보내다 진 것도 보통 실패다. 앞의 조건이 OR 로 새지 않는지도 함께 잰다."""
    iid, other = sd.issue_with_session(conn), tracker.create(conn, "다른 이슈", size="S")
    voice, _m = _put(conn, iid, "failed", "받아썼지만 못 간 글", SENT_AT, voice_dur=5, stt_then="send")
    picture, _m = _put(conn, iid, "failed", "", SENT_AT)
    _put(conn, other, "sent", "남의 글", SENT_AT)
    assert [c["id"] for c in tracker.session_chats(conn, iid, sd.SID)] == [voice, picture]
    assert talkmine.count(conn, iid) == 2
