# tests/test_transcript_ladder.py
import pytest

import sessionchat_data as sd
import transcript
import transcript_data as td
from transcript_data import T

M1 = "[관제소 이슈 #7 대화 c1a2b3c4d · 사용자가 보냄 · 2026-09-30 11:30]\n글"
FIRST = [td.turn_user("발사", "p0", ts=T(0)), td.turn_end(ts=T(0))]


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


def _lad(rows, alive=True, mode="socket", created="2026-09-30T11:20:01"):      # 로컬 11:20:01 = T(1)
    c = [{"id": 1, "mid": "c1a2b3c4d", "mode": mode, "created": created, "updated": created, "state": "sent"}]
    return transcript.ladders(rows, c, alive=alive)["c1a2b3c4d"]


def test_ladder_answered_card_and_cut():
    read = FIRST + [td.queue_op("enqueue", M1, ts=T(2)), td.peer_turn(M1, "p1", 1, T(2)), td.answer("첫 답", ts=T(4))]
    lad = _lad(read + [td.turn_end(ts=T(30))])
    assert (lad["st"], lad["recv"], lad["read"], lad["ans"], lad["turn"]) == ("ans", T(2), T(2), T(30), "p1")
    assert _lad(read)["first"] == T(4) and _lad(read, alive=False)["branch"] == "cut"
    assert _lad(read + [td.tool_use("AskUserQuestion", "q1", ts=T(5))])["branch"] == "card"


def test_ladder_dead_session_with_an_open_card_is_cut_not_card():
    """R17 — 꺼진 세션은 카드에 답할 수 없다. 카드 갈래(「아래 카드에서 답한다」)가 아니라 끊김이다."""
    read = FIRST + [td.queue_op("enqueue", M1, ts=T(2)), td.peer_turn(M1, "p1", 1, T(2))]
    rows = read + [td.tool_use("AskUserQuestion", "q1", ts=T(5))]
    assert _lad(rows, alive=False)["branch"] == "cut"
    assert _lad(rows, alive=None)["branch"] == "card"


def test_ladder_received_only_is_lost_only_when_the_registry_says_gone():
    rows = FIRST + [td.queue_op("enqueue", M1, ts=T(2))]
    assert _lad(rows)["st"] == "recv" and _lad(rows, alive=None)["st"] == "recv"
    assert _lad(rows, alive=False)["why"].startswith("세션이 이 글을 읽기 전에 멈췄다(")


def test_ladder_absorbed_then_queued_is_read_once():
    rows = FIRST + [td.turn_user("일", "p1", pi=2, ts=T(1)), td.queue_op("enqueue", M1, ts=T(3)),
                    td.queue_op("remove", M1, ts=T(4), reason="absorbed_mid_turn"), td.queued(M1, ts=T(5)),
                    td.turn_end(ts=T(8))]
    lad = _lad(rows)
    assert (lad["st"], lad["read"], lad["ans"], lad["turn"]) == ("ans", T(4), T(8), "p1")


def test_ladder_popall_and_delivered_are_not_read():
    for op, reason in (("popAll", ""), ("remove", "delivered_to_agent")):
        assert _lad(FIRST + [td.queue_op("enqueue", M1, ts=T(2)), td.queue_op(op, M1, ts=T(3), reason=reason)])["st"] == "recv"


def test_ladder_read_without_enqueue_in_tail_is_read():
    lad = _lad([td.peer_turn(M1, "p1", 1, T(2))], created="2026-09-30T11:19:00")
    assert lad["st"] == "read" and lad["recv"] is None


def test_ladder_resume_sent_and_gone_is_lost_2030():
    """#2030 꼴(issue_session_chat 25행) — 이어 띄운 세션이 기록 행 하나 없이 죽었다. 옛 행은 updated 가 빈 글이다."""
    c = [{"id": 25, "mid": "c1a2b3c4d", "mode": "resume", "created": "2026-09-30T11:20:01", "updated": "", "state": "sent"}]
    lad = transcript.ladders(FIRST, c, alive=False)["c1a2b3c4d"]
    assert (lad["st"], lad["why"]) == ("lost", "이어 띄운 세션이 이 글을 읽기 전에 사라졌다")
    assert transcript.ladders(FIRST, c, alive=True)["c1a2b3c4d"]["st"] == "recv"
    assert transcript.ladders(FIRST, c, alive=None)["c1a2b3c4d"]["st"] == "recv"


@pytest.mark.parametrize("state, kw, want", [
    ("withdrawn", {}, ("drop", "")), ("failed", {}, ("lost", "")), ("held", {"forwarding": True}, ("sent", "held")),
    ("waking", {"waking": True}, ("sent", "waking"))])
def test_ladder_row_states(state, kw, want):
    c = [{"id": 1, "mid": "c1a2b3c4d", "mode": "resume", "created": "2026-09-30T11:20:01", "updated": "", "state": state,
          "reason": "세션 소켓에 못 붙었다: x" if state == "failed" else ""}]
    lad = transcript.ladders(FIRST, c, alive=True, **kw)["c1a2b3c4d"]
    assert (lad["st"], lad["ctx"]) == want


def test_ladder_failed_row_carries_its_reason_and_resend_marks_the_old_row():
    c = [{"id": 1, "mid": "c1a2b3c4d", "mode": "socket", "created": "2026-09-30T11:20:01", "updated": "", "state": "failed",
          "reason": "세션 소켓에 못 붙었다: x"},
         {"id": 2, "mid": "c0000000e", "mode": "socket", "created": "2026-09-30T11:20:02", "updated": "", "state": "sent",
          "resend_of": 1}]
    lads = transcript.ladders(FIRST, c, alive=True)
    assert (lads["c1a2b3c4d"]["why"], lads["c1a2b3c4d"]["resent"]) == ("세션 소켓에 못 붙었다: x", True)
    assert lads["c0000000e"]["resent"] is False


@pytest.mark.parametrize("state, kw", [("withdrawn", {}), ("failed", {}), ("held", {}), ("waking", {})])
def test_ladder_state_rows_older_than_the_tail_age_into_old(state, kw):
    """9a 리뷰 Important 2 — 거둔·실패·일 없는 행도 꼬리 첫 행보다 오래되면 다른 글처럼 「옛 글」로 접힌다(안 그러면
    끝 턴 뒤에 영영 남는다). 꼬리 안이면 그대로 전달 안 됨·거둠이다(R12 — 「다시 보내기」 손잡이가 남는다)."""
    def lad(created):
        c = [{"id": 1, "mid": "c1a2b3c4d", "mode": "resume", "created": created, "updated": "", "state": state,
              "reason": "x"}]
        return transcript.ladders(FIRST, c, alive=False, **kw)["c1a2b3c4d"]["st"]
    assert lad("2026-09-01T10:00:00") == "old"
    assert lad("2026-09-30T11:20:01") == ("drop" if state == "withdrawn" else "lost")


def test_ladder_live_job_rows_never_age_into_old():
    """도는 일의 받아 둔 글·깨우는 글은 지금 일이다 — 만든 시각이 꼬리 앞이어도 접지 않는다."""
    for state, kw in (("held", {"forwarding": True}), ("waking", {"waking": True})):
        c = [{"id": 1, "mid": "c1a2b3c4d", "mode": "resume", "created": "2026-09-01T10:00:00", "updated": "",
              "state": state}]
        assert transcript.ladders(FIRST, c, alive=True, **kw)["c1a2b3c4d"]["st"] == "sent"


def test_ladder_rows_without_a_job_fall_to_lost():
    for state in ("held", "waking"):
        c = [{"id": 1, "mid": "c1a2b3c4d", "mode": "resume", "created": "2026-09-30T11:20:01", "updated": "", "state": state}]
        assert transcript.ladders(FIRST, c, alive=False)["c1a2b3c4d"]["st"] == "lost"


def test_ladder_kill_names_the_console():
    c = [{"id": 1, "mid": "c1a2b3c4d", "mode": "socket", "created": "2026-09-30T11:20:01", "updated": "", "state": "sent"}]
    rows = FIRST + [td.queue_op("enqueue", M1, ts=T(2))]
    kills = [{"kind": "kill", "created": "2026-09-30T11:20:03", "detail": '{"pid": 1, "unread": ["c1a2b3c4d"]}'}]
    assert transcript.ladders(rows, c, alive=False, kills=kills)["c1a2b3c4d"]["why"] == "관제소가 세션을 껐다(11:20:03)"
    assert transcript.ladders(rows, c, alive=False, kills=[])["c1a2b3c4d"]["why"].startswith("세션이 이 글을 읽기 전에 멈췄다(")


def _process_end(start_ts, dur_ms):
    """CLI 가 프로세스 끝에 쓰는 행(`transcript.PROCESS_END`) — timestamp 가 없고 startTime·totalDuration(ms)만 있다."""
    return {"type": transcript.PROCESS_END, "startTime": int(transcript._epoch(start_ts) * 1000), "totalDuration": dur_ms}


def test_ladder_unread_before_process_end_stays_lost_after_wake():
    """판 2 독립 확인 전 실측 — 끈 세션의 안 읽은 글은 깨운 뒤(alive True)에도 「전달 안 됨」이다. 그 글은 끝난 프로세스의
    큐와 함께 사라졌다(D4 규칙). 되돌아 「받음 · 큐에 있다」가 되면 「다시 보내기」 옛 글이 제 사본 앞으로 못 옮겨 간다."""
    c = [{"id": 1, "mid": "c1a2b3c4d", "mode": "socket", "created": "2026-09-30T11:20:01", "updated": "", "state": "sent"},
         {"id": 2, "mid": "c9e8d7f6a", "mode": "resume", "created": "2026-09-30T11:20:06", "updated": "2026-09-30T11:20:07",
          "state": "sent", "resend_of": 1}]
    rows = FIRST + [td.queue_op("enqueue", M1, ts=T(2)), _process_end(T(0), 4000)]
    kills = [{"kind": "kill", "created": "2026-09-30T11:20:03", "detail": '{"pid": 1, "unread": ["c1a2b3c4d"]}'}]
    lad = transcript.ladders(rows, c, alive=True, kills=kills)["c1a2b3c4d"]
    assert (lad["st"], lad["why"], lad["resent"]) == ("lost", "관제소가 세션을 껐다(11:20:03)", True)
    lad = transcript.ladders(rows, c, alive=True, kills=[])["c1a2b3c4d"]
    assert (lad["st"], lad["why"]) == ("lost", "세션이 이 글을 읽기 전에 멈췄다(11:20:04)")
    assert transcript.ladders(rows, c, alive=None, kills=kills)["c1a2b3c4d"]["st"] == "lost"


def test_ladder_process_end_before_the_enqueue_or_a_read_message_is_not_lost():
    """앞 프로세스가 끝난 뒤에 들어간 글(이어 띄운 세션의 큐)은 받음이고, 끝나기 전에 읽은 글은 사다리를 그대로 간다."""
    assert _lad(FIRST + [_process_end(T(0), 500), td.queue_op("enqueue", M1, ts=T(2))])["st"] == "recv"
    read = FIRST + [td.queue_op("enqueue", M1, ts=T(2)), td.peer_turn(M1, "p1", 1, T(2)), td.turn_end(ts=T(3)),
                    _process_end(T(0), 4000)]
    assert _lad(read)["st"] == "ans"


def test_read_mids_are_the_marks_the_session_read():
    rows = FIRST + [td.queue_op("enqueue", M1, ts=T(2))]
    assert transcript.read_mids(rows) == set()
    assert transcript.read_mids(rows + [td.peer_turn(M1, "p1", 1, T(3))]) == {"c1a2b3c4d"}


def test_ladder_old_message_and_forward_record_mark():
    assert _lad(FIRST, created="2026-09-01T10:00:00")["st"] == "old"
    assert _lad(FIRST + [td.peer_turn(M1.replace(" 대화 ", " 기록 "), "p1", 1, T(2)), td.turn_end(ts=T(5))])["st"] == "ans"


def test_ladder_base_is_the_messages_own_enqueue_or_none():
    """R28(I1) — 「+초」 기준은 그 글의 받음(enqueue, ms)이다. 받음 행이 없으면 None — 그리는 쪽이 created 로 떨어진다."""
    rows = FIRST + [td.queue_op("enqueue", M1, ts="2026-09-30T02:20:01.600Z"), td.peer_turn(M1, "p1", 1, T(2))]
    assert _lad(rows)["base"] == "2026-09-30T02:20:01.600Z"
    assert _lad([td.peer_turn(M1, "p1", 1, T(2))], created="2026-09-30T11:19:00")["base"] is None
    assert _lad(FIRST, mode="resume")["base"] is None


def _esc(ts):
    return {"type": "user", "timestamp": ts, "uuid": "esc-1",
            "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}}


def test_ladder_read_in_a_turn_stopped_by_terminal_escape_is_cut_on_a_live_session():
    """R29(I2) — 산 세션이어도 Esc 행으로 선 턴에서 읽힌 글은 「읽음 · 턴이 끊겼다」다 — 「일하는 중」도 「답함」도 아니다."""
    read = FIRST + [td.queue_op("enqueue", M1, ts=T(2)), td.peer_turn(M1, "p1", 1, T(2)), td.answer("첫 답", ts=T(4))]
    for rows in (read + [_esc(T(5))], read + [_esc(T(5)), td.turn_end(ts=T(9))]):
        lad = _lad(rows)
        assert (lad["st"], lad["branch"], lad["ans"]) == ("read", "cut", None), rows[-1]
    assert _lad(read)["branch"] == "" and _lad(read + [td.turn_end(ts=T(9))])["st"] == "ans"


def test_ladder_read_in_a_turn_superseded_by_another_prompt_is_cut_on_a_live_session():
    """R31 — 산 세션이어도 끝 행 없이 다른 프롬프트가 다음 턴을 연 턴에서 읽힌 글은 「읽음 · 턴이 끊겼다」다."""
    read = FIRST + [td.queue_op("enqueue", M1, ts=T(2)), td.peer_turn(M1, "p1", 1, T(2)), td.answer("첫 답", ts=T(4))]
    nxt = read + [td.turn_user("다음", "p2", pi=2, ts=T(6))]
    for rows in (nxt, nxt + [td.turn_end(ts=T(9))]):
        lad = _lad(rows)
        assert (lad["st"], lad["branch"], lad["ans"]) == ("read", "cut", None), rows[-1]


def test_ladder_cut_turn_keeps_the_first_say():
    esc = {"type": "user", "timestamp": T(6), "uuid": "e",
           "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}}
    lad = _lad(FIRST + [td.queue_op("enqueue", M1, ts=T(2)), td.peer_turn(M1, "p1", 1, T(2)), td.answer("말", ts=T(4)), esc])
    assert (lad["st"], lad["branch"], lad["first"]) == ("read", "cut", T(4))


def test_ladder_read_in_a_turn_the_process_ended_is_cut_even_when_the_session_is_back():
    """D7 — 끈 프로세스의 턴에서 읽힌 글은 깨운 세션이 다시 살아도(alive True) 「읽음 · 턴이 끊겼다」다."""
    read = FIRST + [td.queue_op("enqueue", M1, ts=T(2)), td.peer_turn(M1, "p1", 1, T(2)),
                    td.tool_use("Bash", "b", ts=T(3)), _process_end(T(0), 4000)]
    lad = _lad(read)
    assert (lad["st"], lad["branch"], lad["ans"]) == ("read", "cut", None)


def test_ladder_resume_message_waits_as_waking_until_the_session_reads_it():
    """D7 — 이어 띄운 글은 등록부에 세션이 다시 서서(`sent`) 받음이 된 뒤에도, 그 글을 읽을 때까지 깨우기 일이 돌면
    「깨우는 중」 까닭을 단다 — 「큐에 있다 — 지금 도구가 끝나면」은 소켓 글의 말이다."""
    c = [{"id": 2, "mid": "c9e8d7f6a", "mode": "resume", "created": "2026-09-30T11:20:06",
          "updated": "2026-09-30T11:20:07", "state": "sent"}]
    rows = FIRST + [td.tool_use("Bash", "b", ts=T(3)), _process_end(T(0), 4000)]
    lad = transcript.ladders(rows, c, alive=True, waking=True, forwarding=True)["c9e8d7f6a"]
    assert (lad["st"], lad["ctx"]) == ("recv", "waking")
    assert transcript.ladders(rows, c, alive=True)["c9e8d7f6a"]["ctx"] == ""
