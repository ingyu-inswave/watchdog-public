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
