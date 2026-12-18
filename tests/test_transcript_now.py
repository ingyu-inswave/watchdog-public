import os

import pytest

import transcript
import transcript_data as td
from transcript_data import T

BUSY, IDLE, WAIT = ({"status": s, "status_at": 1} for s in ("busy", "idle", "waiting"))
CARD = td.tool_use("AskUserQuestion", "q", {"questions": []}, ts=T(3))
BASH = td.tool_use("Bash", "b", {"command": "sleep 8"}, ts=T(3))


@pytest.mark.parametrize("rows, kw, want", [
    ([BASH], {"reg": None}, "unknown"), ([BASH], {"reg": {}}, "gone"), ([], {"reg": {}, "has_file": False}, "new"),
    ([CARD], {"reg": BUSY}, "card"), ([BASH], {"reg": WAIT, "perm_pending": True}, "perm"),
    ([BASH], {"reg": WAIT}, "perm_term"), ([td.answer("x")], {"reg": WAIT}, "wait"),
    ([td.answer("물음?")], {"reg": IDLE, "ask_state": "blocked"}, "ask"), ([td.info(td.HELD)], {"reg": BUSY}, "held"),
    ([BASH], {"reg": BUSY}, "busy"), ([BASH], {"reg": IDLE}, "idle"), ([], {"reg": {"status": "shell"}}, "shell")])
def test_now_line_precedence(rows, kw, want):
    assert transcript.now_line(rows, **kw)["kind"] == want


def test_now_line_busy_carries_tool_and_turn_start_else_thinking():
    rows = [td.turn_user("일", "p1", ts=T(1)), BASH]
    n = transcript.now_line(rows, reg=BUSY)
    assert n["tool"]["name"] == "Bash" and n["turn_t0"] == 1790734801000       # 2026-09-30T02:20:01Z
    assert transcript.now_line(rows + [td.tool_result("b", ts=T(9))], reg=BUSY)["tool"] is None


def test_subagents_lists_unfinished_with_their_open_tool(tmp_path):
    main = tmp_path / f"{td.SID}.jsonl"
    main.write_text(td.lines([td.answer("x")]))
    td.subagent(tmp_path, td.SID, "a1", [td.tool_use("Bash", "s1", {"command": "pytest"}, ts=T(4))], desc="리뷰")
    td.subagent(tmp_path, td.SID, "a2", [td.answer("끝")], finished=True)
    assert [(s["id"], s["desc"], s["tool"]["name"]) for s in transcript.subagents(str(main))] == [("a1", "리뷰", "Bash")]
    before = transcript.subagent_stamp(str(main))
    with open(tmp_path / td.SID / "subagents" / "agent-a1.jsonl", "a") as f:
        f.write(td.lines([td.tool_result("s1")]))
    assert transcript.subagent_stamp(str(main)) != before


def test_now_line_times_are_epoch_ms_with_status_at_fallback_and_full_shape():
    tail = transcript.now_line([BASH], reg={"status": "busy", "status_at": 5})       # 턴을 연 user 행이 창 밖
    assert tail["turn_t0"] == 5 and set(tail) == {"kind", "tool", "turn_t0", "at", "pending", "limit", "sub"}
    done = [td.turn_user("일", "p1", ts=T(1)), td.answer("끝", ts=T(2)), td.turn_end(ts=T(5))]
    n = transcript.now_line(done, reg=IDLE, pending=True)
    assert (n["kind"], n["at"], n["pending"]) == ("idle", 1790734805000, True)
    assert transcript.now_line(done, reg={})["at"] == 1790734805000


def test_now_line_idle_time_is_the_last_turns_own_end_or_none():
    """R29·Task 11 (b) — idle 시각은 마지막 턴이 닫혔을 때만 그 끝 시각이다. 앞 턴의 끝 시각도, 아무 system 행 시각도
    아니다(변이 N8). Esc 행으로 닫힌 턴은 그 행 시각이다."""
    first = [td.turn_user("일", "p1", ts=T(1)), td.turn_end(ts=T(3))]
    assert transcript.now_line(first + [td.turn_user("다음", "p2", ts=T(4)), td.answer("답", ts=T(5))],
                               reg=IDLE)["at"] is None
    assert transcript.now_line(first + [td.info("알림", ts=T(7))], reg=IDLE)["at"] == 1790734803000
    esc = {"type": "user", "timestamp": T(8), "uuid": "esc-1",
           "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}}
    assert transcript.now_line(first + [td.turn_user("다음", "p2", ts=T(4)), esc], reg=IDLE)["at"] == 1790734808000


# 변이 N3·N5·N9 생존 빈칸
LIM = {"type": "assistant", "isApiErrorMessage": True, "timestamp": T(2),
       "message": {"role": "assistant", "content": [{"type": "text", "text": "You've hit your session limit · resets 3pm"}]}}


@pytest.mark.parametrize("rows, kw, want", [
    ([td.answer("물음?"), td.tool_use("Bash", "b", ts=T(4)), td.tool_result("b", ts=T(5))],
     {"reg": IDLE, "ask_state": "blocked"}, "idle"),                                  # N3
    ([LIM], {"reg": BUSY}, "limit"), ([LIM, td.turn_user("다시", "p2", ts=T(3))], {"reg": BUSY}, "busy"),   # N5
    ([LIM], {"reg": WAIT}, "wait")])                                                  # N9
def test_now_line_limit_and_ask_edges(rows, kw, want):
    assert transcript.now_line(rows, **kw)["kind"] == want


def test_subagent_with_meta_only_shows_and_moves_the_stamp(tmp_path):
    main = tmp_path / f"{td.SID}.jsonl"
    main.write_text(td.lines([td.answer("x")]))
    jp = td.subagent(tmp_path, td.SID, "a1", [], desc="막 뜸")
    os.remove(jp)
    assert [(s["id"], s["tool"]) for s in transcript.subagents(str(main))] == [("a1", None)]
    before = transcript.subagent_stamp(str(main))
    with open(jp, "w") as f:
        f.write(td.lines([td.tool_use("Bash", "s1", ts=T(4))]))
    assert transcript.subagent_stamp(str(main)) != before


def test_now_line_waking_stop_and_kill():
    """판 2 갈래(설계 5.2 표) — 깨우는 중은 산 행이 없어도(이어 띄우는 중) 등록 뒤에도 서고, busy 의 멈춤 표식은
    「멈추는 중」, idle 의 표식은 「멈춤」, 끄기 요청 뒤 산 행은 「끄는 중」이다. 「멈추는 중」이 「끄는 중」 위다(F10)."""
    rows = [td.turn_user("일", "p1", ts=T(1)), BASH]
    for reg in ({}, BUSY, IDLE):
        n = transcript.now_line(rows, reg=reg, waking_t0=5)
        assert (n["kind"], n["at"], n["sub"]) == ("waking", 5, "")
    assert transcript.now_line(rows, reg={})["kind"] == "gone"
    assert transcript.now_line(rows, reg=BUSY)["sub"] == ""
    stop = transcript.now_line(rows, reg=BUSY, stop=True)
    assert (stop["kind"], stop["sub"], stop["tool"]["name"], stop["turn_t0"]) == ("busy", "stop", "Bash", 1790734801000)
    idle = transcript.now_line(rows, reg=IDLE, stop=True)
    assert (idle["kind"], idle["sub"]) == ("idle", "stopped")
    kill = transcript.now_line(rows, reg=BUSY, killing=True)
    assert (kill["kind"], kill["sub"], kill["tool"]["name"]) == ("busy", "kill", "Bash")
    assert transcript.now_line(rows, reg=IDLE, killing=True)["sub"] == "kill"
    assert transcript.now_line(rows, reg=BUSY, stop=True, killing=True)["sub"] == "stop"            # F10
    assert transcript.now_line([CARD], reg=BUSY, killing=True)["kind"] == "card"                   # 나를 기다림이 위
    assert transcript.now_line(rows, reg=None, waking_t0=5)["kind"] == "unknown"


def _resumed_dead_tool_rows():
    """끈 세션 실측 꼴(사본 확인 1회차 4번, 2026-11-27) — 도는 Bash 를 끄면 결과 없이 프로세스 끝 행(`cost-state`) 둘이 오고,
    이어 띄운 세션은 첫 글을 읽을 때(약 27초 뒤) 가짜 결과(「Tool call interrupted」, is_error)와 `<synthetic>` 답
    「No response requested.」를 한꺼번에 쓴 뒤에야 그 글 행을 쓴다."""
    dead = [td.turn_user("일", "p1", ts=T(1)), BASH, td.cost_state(), td.cost_state()]
    synth = {"type": "assistant", "timestamp": T(20),
             "message": {"role": "assistant", "model": "<synthetic>",
                         "content": [{"type": "text", "text": "No response requested."}]}}
    later = [td.tool_result("b", "[Tool call interrupted: the session ended before this call's result was recorded]",
                            ts=T(20), error=True), synth]
    return dead, later


def test_tool_open_before_process_end_is_not_running_after_the_session_is_back():
    """D7 — 프로세스 끝 행 앞에서 열린 tool_use 는 끊긴 도구다(R13 과 같은 규칙). 깨운 세션이 등록부에 다시 서도(busy)
    지금 줄에 그 도구가 되살아나지 않고, 턴 시작도 끝난 프로세스의 턴이 아니다."""
    dead, later = _resumed_dead_tool_rows()
    assert transcript.open_tool_at(dead) is None
    n = transcript.now_line(dead, reg=BUSY)
    assert (n["kind"], n["tool"], n["turn_t0"]) == ("busy", None, 1)            # status_at 으로 떨어진다
    tn = transcript.turns(dead)[-1]
    assert tn["proc_end"] is True and tn["end"] is None
    assert [e["end_ts"] for e in tn["entries"] if e["t"] == "tool"] == [""]
    # 가짜 결과·가짜 답이 나중에 와도 끊긴 도구는 끊긴 채이고, 끝난 턴에 「No response requested.」 말이 붙지 않는다
    tns = transcript.turns(dead + later)
    assert len(tns) == 1 and [e["t"] for e in tns[0]["entries"]] == ["prompt", "tool"] and tns[0]["entries"][1]["end_ts"] == ""
    nxt = transcript.turns(dead + later + [td.turn_user("깨우는 글", "p2", pi=2, ts=T(40)), td.answer("답", ts=T(41))])
    assert len(nxt) == 2 and nxt[1]["proc_end"] is False and [e["t"] for e in nxt[1]["entries"]] == ["other", "say"]
    # 끝난 뒤 새 프로세스가 연 도구와 끝나기 전에 결과가 온 도구는 그대로다
    assert transcript.open_tool_at(dead + [td.turn_user("다음", "p2", pi=2, ts=T(40)), td.tool_use("Read", "r", ts=T(41))]
                                   )["name"] == "Read"
    done = transcript.turns([td.turn_user("일", "p1", ts=T(1)), BASH, td.tool_result("b", ts=T(5)), td.cost_state()])
    assert done[-1]["entries"][1]["end_ts"] == T(5)


# ── 조각 뿌리에 싣는 신호(#20026 decisions 4.3·10절 1·2) ─────────────────────────
def _at(s):
    return 1790734800000 + s * 1000            # T(s) 의 epoch ms


def test_open_tools_keeps_the_earlier_one_when_the_later_one_ends_first():
    """둘을 함께 부르고 나중 것이 먼저 끝난 기록 — `open_tool_at` 은 마지막 하나만 봐 「도는 도구 없음」이고(카드·권한 판정이 그
    뜻에 기댄다), `open_tools` 는 먼저 것을 남긴다."""
    both = [td.turn_user("일", "p1", ts=T(1)), BASH, td.tool_use("Read", "r", {"file_path": "/a"}, ts=T(4))]
    assert transcript.open_tools(both) == [
        {"id": "b", "name": "Bash", "input": {"command": "sleep 8"}, "ts": T(3)},
        {"id": "r", "name": "Read", "input": {"file_path": "/a"}, "ts": T(4)}]
    later_done = both + [td.tool_result("r", ts=T(5))]
    assert [t["id"] for t in transcript.open_tools(later_done)] == ["b"]
    assert transcript.open_tool_at(later_done) is None
    assert transcript.open_tools(later_done + [td.tool_result("b", ts=T(9))]) == []


def test_open_tools_drops_tools_before_process_end_and_reads_sidechain_rows():
    dead, later = _resumed_dead_tool_rows()
    assert transcript.open_tools(dead) == [] and transcript.open_tools(dead + later) == []
    assert [t["id"] for t in transcript.open_tools(dead + [td.tool_use("Read", "r", ts=T(41))])] == ["r"]
    side = [dict(BASH, isSidechain=True)]
    assert transcript.open_tools(side) == [] and [t["id"] for t in transcript.open_tools(side, sidechain=True)] == ["b"]


def test_signal_of_an_open_turn_and_of_a_closed_one():
    rows = [td.turn_user("일", "p1", ts=T(1)), BASH]
    assert transcript.signal(rows, []) == {"row": _at(3), "ended": None,
                                           "tools": [{"id": "b", "name": "Bash", "t0": _at(3)}]}
    done = rows + [td.tool_result("b", ts=T(6)), td.answer("끝", ts=T(7)), td.turn_end(ts=T(8))]
    assert transcript.signal(done, []) == {"row": _at(8), "ended": _at(8), "tools": []}
    assert transcript.signal(done + [td.turn_user("다음", "p2", ts=T(20))], [])["ended"] is None
    assert transcript.signal([], []) == {"row": None, "ended": None, "tools": []}


def test_signal_drops_the_open_tool_of_a_cut_turn():
    """끊긴 턴의 결과 없는 도구는 도는 도구가 아니다 — 실으면 새 턴이 도는 내내 「Bash 119분」으로 남고, 10분 안의 것이면 조용한 세션이
    초록 점에 머문다(머지 전 리뷰). 같은 `promptId` 로 갈린 턴(`!` 명령)의 도구와 함께 부른 도구는 남는다."""
    def ids(rows):
        return [t["id"] for t in transcript.signal(rows, [])["tools"]]
    head = [dict(td.turn_user("일", "p1", ts=T(1)), promptId="p1"), BASH]
    esc = {"type": "user", "timestamp": T(5), "uuid": "esc-1",
           "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}}
    nxt = [dict(td.turn_user("다음", "p2", ts=T(6)), promptId="p2"), td.answer("본다", ts=T(7))]
    read = td.tool_use("Read", "r", ts=T(8))
    assert ids(head) == ["b"]
    assert ids(head + [esc]) == [] and ids(head + [esc] + nxt) == [] and ids(head + [esc] + nxt + [read]) == ["r"]
    assert ids(head + nxt) == [] and ids(head + nxt + [read]) == ["r"]
    bang = [{"type": "user", "timestamp": T(5), "uuid": "bo", "promptId": "p1", "turnPromptId": "p1b",
             "message": {"role": "user", "content": "<bash-stdout>ok</bash-stdout>"}}]
    assert len(transcript.turns(head + bang)) == 2 and ids(head + bang) == ["b"]
    assert ids(head + [read]) == ["b", "r"] and ids(head + [read, td.tool_result("r", ts=T(9))]) == ["b"]


def test_signal_row_is_the_latest_row_the_session_itself_wrote():
    """큐에 글이 들어온 행과 부속 행은 본 세션이 움직인 것이 아니다 — 세면 멈춘 세션에 글을 보낼 때마다 살아 보인다. 큐 글
    첨부는 보낸 때의 시각을 달고 늦게 쓰여 파일의 마지막 행이 아니라 가장 늦은 시각이다."""
    rows = [td.turn_user("일", "p1", ts=T(1)), td.answer("말", ts=T(30))]
    assert transcript.signal(rows + [td.queue_op("enqueue", "글", ts=T(50))], [])["row"] == _at(30)
    assert transcript.signal(rows + [dict(td.answer("부속", ts=T(50)), isSidechain=True)], [])["row"] == _at(30)
    assert transcript.signal(rows + [td.queued("글", ts=T(5))], [])["row"] == _at(30)


def test_signal_subs_counts_all_and_takes_the_most_recent_writer(tmp_path):
    main = tmp_path / f"{td.SID}.jsonl"
    main.write_text(td.lines([td.answer("x")]))
    a1 = td.subagent(tmp_path, td.SID, "a1", [td.tool_use("Read", "s0", ts=T(2))], desc="옛것")
    a2 = td.subagent(tmp_path, td.SID, "a2", [td.tool_use("Bash", "s1", ts=T(4)), td.tool_use("Read", "s2", ts=T(5)),
                                              td.tool_result("s2", ts=T(6))], desc="새것")
    td.subagent(tmp_path, td.SID, "a3", [td.answer("끝")], finished=True)
    os.utime(a1, (1790734802, 1790734802))
    os.utime(a2, (1790734806.5, 1790734806.5))
    subs = transcript.subagents(str(main))
    # 하위 작업도 둘을 함께 부르면 먼저 것이 남는다 — 「도는 도구 없음」이면 60초 뒤 조용함으로 잘못 떨어진다
    assert transcript.signal([], subs)["subs"] == {"n": 2, "sig": 1790734806500, "tool": {"name": "Bash", "t0": _at(4)}}
    assert subs[0]["tool"] is None                                   # 하위 작업 줄이 읽는 값은 그대로다
    with open(a2, "a") as f:
        f.write(td.lines([dict(td.tool_result("s1", ts=T(9)), isSidechain=True)]))
    assert transcript.signal([], transcript.subagents(str(main)))["subs"]["tool"] is None


def test_a_note_that_only_goes_on_record_changes_nothing():
    """subagent 를 쓴 턴 뒤 CLI 가 적기만 하는 두 행(`queueTranscriptOnly`, 이슈 #20544)은 세션이 한 일이 아니다 — 턴을 열지 않고, 물음과 마친
    때와 「끊긴 턴」 줄을 바꾸지 않는다. 답하는 알림은 앞처럼 턴을 연다."""
    import talkview
    done = [td.turn_user("일", "p1", ts=T(0)), td.answer("답이다.", ts=T(1)), td.turn_end(ts=T(2), uuid="e1")]
    rows = [*done, *td.recorded_note("n1", T(3))]
    assert transcript.turns(rows) == transcript.turns(done) and transcript.items(rows) == transcript.items(done)
    assert transcript._ends_with_say(rows)
    line = transcript.now_line(rows, reg=IDLE)
    assert (line["kind"], line["at"]) == ("idle", transcript._ms(T(2)))
    assert transcript.now_line(rows, reg=IDLE, ask_state="blocked")["kind"] == "ask"
    assert transcript.signal(rows, [])["ended"] == transcript._ms(T(2))
    for reg in (IDLE, {}):
        assert talkview.plain_rest({"rows": rows, "nl": transcript.now_line(rows, reg=reg)}) == "done"
    opened = [*done, td.note_turn("n2", T(3))]
    assert [t["key"] for t in transcript.turns(opened)] == ["p1", "n2"] and not transcript.turns(opened)[-1]["end"]
    assert transcript.now_line(opened, reg=BUSY)["turn_t0"] == transcript._ms(T(3))
    assert talkview.plain_rest({"rows": opened, "nl": transcript.now_line(opened, reg={})}) == "stop"      # 답하다 죽었다
