import pytest

import transcript
import transcript_data as td
from transcript_data import T

MK = "[관제소 이슈 #7 대화 c1a2b3c4d · 사용자가 보냄 · 2026-09-30 11:30]"


def test_turns_split_on_turn_prompt_id_and_close_on_turn_duration():
    rows = [td.turn_user("발사", "p1", ts=T(0)), td.tool_use("Bash", "t1", ts=T(1)), td.tool_result("t1", ts=T(2)),
            td.answer("단계 1", ts=T(3)), td.turn_end(ts=T(4), ms=4000, uuid="e1"),
            td.queue_op("enqueue", MK + "\n글", ts=T(5)), td.peer_turn(MK + "\n글", "p2", 1, T(5))]
    ts = transcript.turns(rows)
    assert [t["key"] for t in ts] == ["p1", "p2"]
    assert [e["t"] for e in ts[0]["entries"]] == ["prompt", "tool", "say"] and ts[0]["entries"][1]["end_ts"] == T(2)
    assert ts[0]["end"] == {"ts": T(4), "ms": 4000, "uuid": "e1"} and ts[0]["tools"] == 1
    assert ts[1]["entries"] == [{"t": "mine", "mid": "c1a2b3c4d", "ts": T(5), "via": "user"}]


def test_turns_class_others_and_strip_the_peer_wrapper():
    rows = [td.turn_user("A", "p1", pi=2, ti=3, ts=T(0)),
            td.peer_turn("다른 세션 글", "p2", 1, T(1), origin={"from": "uds:/x/9.sock", "name": "옆 세션"}),
            td.peer_turn("[Subagent hand-back] r", "p3", 1, T(2), origin={"from": "a1", "name": "gp", "handback": True}),
            td.turn_user("<task-notification>x", "p4", kind="task-notification", ts=T(3)),
            td.queued("터미널 글", ts=T(4), kind="human"), td.queued("<task-notification>y", ts=T(4), kind="task-notification")]
    ts = transcript.turns(rows)
    assert [(e["who"], e["text"]) for t in ts for e in t["entries"]] == [
        ("human", "A"), ("peer", "다른 세션 글"), ("handback", "[Subagent hand-back] r"), ("human", "터미널 글")]
    assert ts[3]["origin"] == "task-notification"


def test_turns_tail_starting_mid_turn_opens_a_tail_turn():
    ts = transcript.turns([td.tool_result("t0", ts=T(0)), td.answer("이어 쓴 글", ts=T(1)), td.turn_end(ts=T(2))])
    assert ts[0]["key"] == "tail" and [e["t"] for e in ts[0]["entries"]] == ["say"] and ts[0]["end"]


def test_turns_without_turn_fields_fall_back_to_one_group():
    rows = [td.user("프롬프트"), td.peer(MK + "\n글"), td.tool_use("Bash"), td.tool_result(), td.answer("답")]
    ts = transcript.turns(rows)
    assert len(ts) == 1 and [e["t"] for e in ts[0]["entries"]] == ["prompt", "mine", "tool", "say"]


def test_turns_absorbed_mine_once_per_mid_and_other_queue_ops_open_nothing():
    rows = [td.turn_user("발사", "p1", ts=T(0)), td.queue_op("enqueue", MK + "\n글", ts=T(1)),
            td.queue_op("remove", MK + "\n글", ts=T(2), reason="absorbed_mid_turn"),
            td.queued(MK + "\n글", ts=T(3)), td.queue_op("dequeue", "", ts=T(4)),
            td.answer("끝", ts=T(5)), td.tool_use("Bash", "t9", ts=T(6))]
    ts = transcript.turns(rows)
    assert len(ts) == 1 and ts[0]["entries"][1] == {"t": "mine", "mid": "c1a2b3c4d", "ts": T(2), "via": "absorbed"}
    assert [e["t"] for e in ts[0]["entries"]] == ["prompt", "mine", "say", "tool"]
    assert ts[0]["last_say"] == "끝" and ts[0]["tools"] == 1 and ts[0]["entries"][3]["end_ts"] == ""


def test_turns_user_row_without_prompt_id_splits_only_after_the_turn_is_closed():
    rows = [td.user("하나", ts=T(0)), td.user("둘", ts=T(1)), td.turn_end(ts=T(2)), td.user("셋", ts=T(3))]
    ts = transcript.turns(rows)
    assert [[e["text"] for e in t["entries"]] for t in ts] == [["하나", "둘"], ["셋"]]
    assert [t["key"] for t in ts] == ["i0", "i1"]


def test_strip_peer_removes_head_and_tail_only():
    assert transcript.strip_peer(f"{transcript.PEER_HEAD}\n본문\n\n{transcript.PEER_TAIL} — 설명") == "본문"
    assert transcript.strip_peer("  그냥 글 ") == "그냥 글"


def _esc(text="[Request interrupted by user]", ts=T(0)):
    """터미널 Esc 가 쓰는 글 행 — `origin`·`turnPromptId`·`isMeta` 가 없다(실기록 꼴)."""
    return {"type": "user", "timestamp": ts, "uuid": "esc-1", "promptId": "p1",
            "message": {"role": "user", "content": [{"type": "text", "text": text}]}}


@pytest.mark.parametrize("text", ["[Request interrupted by user]", "[Request interrupted by user for tool use]"])
def test_turns_terminal_interrupt_row_ends_the_turn_and_is_no_entry(text):
    """R29(I2) — Esc 행은 「발사 프롬프트」 항목이 아니라 그 턴의 끝(why=interrupt)이다. 도구 결과 행은 결과로 읽는다."""
    rows = [td.turn_user("일", "p1", ts=T(0)), td.tool_use("Bash", "t1", ts=T(1)),
            td.tool_result("t1", text="[Request interrupted by user for tool use]", ts=T(2)), _esc(text, ts=T(3))]
    ts = transcript.turns(rows)
    assert len(ts) == 1 and [e["t"] for e in ts[0]["entries"]] == ["prompt", "tool"]
    assert ts[0]["end"] == {"ts": T(3), "ms": None, "uuid": "esc-1", "why": "interrupt"}
    assert ts[0]["entries"][1]["end_ts"] == T(2)


def test_turns_interrupt_row_with_no_open_turn_is_dropped():
    ts = transcript.turns([td.turn_user("일", "p1", ts=T(0)), td.turn_end(ts=T(1)), _esc(ts=T(2))])
    assert len(ts) == 1 and ts[0]["end"]["ts"] == T(1)


def _bash_split(pid="pb", ts=(T(5), T(6))):
    """사람이 `!` 로 친 명령의 두 행(실기록 꼴) — `<bash-input>` 행은 `turnPromptId`·`origin` 없이 `promptId` 만, 이어지는
    `<bash-stdout>` 행은 같은 값을 `turnPromptId` 로도 단다. 한 프롬프트가 두 턴으로 갈린다."""
    return [{"type": "user", "timestamp": ts[0], "uuid": "bi-1", "promptId": pid,
             "message": {"role": "user", "content": "<bash-input>git push</bash-input>"}},
            {"type": "user", "timestamp": ts[1], "uuid": "bo-1", "promptId": pid, "turnPromptId": pid,
             "message": {"role": "user", "content": "<bash-stdout>ok</bash-stdout><bash-stderr></bash-stderr>"}}]


def test_turns_a_turn_left_open_when_another_prompt_opens_the_next_turn_is_superseded():
    """R31 — 끝 행 없이 다른 프롬프트(`promptId` 가 다르다)가 다음 턴을 열면 앞 턴은 끊긴 턴이다(사건: 새 턴이 열림)."""
    rows = [td.turn_user("일", "p1", ts=T(0)), td.tool_use("Bash", "t1", ts=T(1)),
            td.turn_user("<task-notification>x", "p2", kind="task-notification", ts=T(2)),
            td.answer("끝", ts=T(3)), td.turn_end(ts=T(4))]
    ts = transcript.turns(rows)
    assert [(t["key"], t["end"] is None, t["superseded"]) for t in ts] == [("p1", True, True), ("p2", False, False)]


def test_turns_same_prompt_split_or_missing_prompt_id_is_not_superseded():
    """R31 — 같은 `promptId` 로 갈린 두 턴(`!` 명령, isMeta 머리 행)과 어느 한쪽에 `promptId` 가 없는 경우는 표지가 없다."""
    head = [td.turn_user("발사", "p0", ts=T(0)), td.turn_end(ts=T(1))]
    split = transcript.turns(head + _bash_split() + [td.answer("밀었다", ts=T(7)), td.turn_end(ts=T(8))])
    assert [t["key"] for t in split] == ["p0", "bi-1", "pb"] and not any(t["superseded"] for t in split)
    meta = dict(td.turn_user("<system-reminder>", "p1", ts=T(2), meta=True), turnPromptId=None)
    assert not any(t["superseded"] for t in transcript.turns(head + [meta, td.turn_user("일", "p1", ts=T(2))]))
    bare = transcript.turns([td.user("옛 꼴", ts=T(0)), td.turn_user("다음", "p2", ts=T(1))])
    assert len(bare) == 2 and not any(t["superseded"] for t in bare)


def test_turns_an_absorbed_message_does_not_supersede_the_running_turn():
    rows = [td.turn_user("일", "p1", ts=T(0)), td.queue_op("enqueue", MK + "\n글", ts=T(1)),
            td.queue_op("remove", MK + "\n글", ts=T(2), reason="absorbed_mid_turn"), td.answer("끝", ts=T(3))]
    ts = transcript.turns(rows)
    assert len(ts) == 1 and ts[0]["superseded"] is False


def test_human_text_quoting_the_esc_head_is_a_terminal_line():
    quoted = td.turn_user("[Request interrupted by user] 이 글은 다른 세션 출력을 붙인 것", "p2", pi=2, ts=T(3))
    ts = transcript.turns([td.turn_user("일", "p1", ts=T(0)), td.answer("x", ts=T(1)), td.turn_end(ts=T(2)), quoted])
    assert ts[0]["end"]["ms"] == 100 and ts[1]["entries"][0]["who"] == "human"


def _u(i, cc, cr, **kw):
    return {"input_tokens": i, "cache_creation_input_tokens": cc, "cache_read_input_tokens": cr, **kw}


def test_say_entry_carries_context_occupancy_and_growth_from_the_previous_say():
    """5-4 — 세션 글 항목의 `ctx` 는 input + cache_creation + cache_read(`claude-plugin/lib/ctx.py` `occupancy` 와 같은 셈),
    `ctx_d` 는 앞 세션 글 대비 늘어난 양. usage 가 없거나 `<synthetic>` 이면 둘 다 없다(그 글은 앞 값을 이어 받지도 않는다)."""
    rows = [td.turn_user("발사", "p1", ts=T(0)),
            td.answer("첫", ts=T(1), usage=_u(2, 49270, 10908)),
            td.answer("usage 없음", ts=T(2)),
            td.answer("둘째", ts=T(3), usage=_u(2, 1048, 60178)),
            td.answer("가짜", ts=T(4), usage=_u(0, 0, 0), model="<synthetic>"),
            td.answer("압축 뒤", ts=T(5), usage=_u(2, 500, 10000))]
    says = [e for tn in transcript.turns(rows) for e in tn["entries"] if e["t"] == "say"]
    assert [e.get("ctx") for e in says] == [60180, None, 61228, None, 10502]
    assert [e.get("ctx_d") for e in says] == [None, None, 1048, None, 10502 - 61228]
    # 한 메시지의 둘째 글은 값이 같다 — 늘어난 양 「+0」 을 적지 않는다
    two = [td.turn_user("발사", "p1", ts=T(0)), td.answer("첫", ts=T(1), usage=_u(2, 1000, 0)), td.answer("둘째 글", ts=T(1), usage=_u(2, 1000, 0))]
    assert [e.get("ctx_d") for tn in transcript.turns(two) for e in tn["entries"] if e["t"] == "say"] == [None, None]


def test_say_ctx_uses_the_last_message_iteration_like_ctx_py():
    """advisor 같은 서버 도구 요청은 top-level usage 가 반복을 합산한다 — 마지막 `type: message` 반복을 쓴다."""
    u = _u(2, 1000, 5000, iterations=[{"type": "advisor_message", "input_tokens": 9, "cache_creation_input_tokens": 9,
                                       "cache_read_input_tokens": 9},
                                      {"type": "message", "input_tokens": 3, "cache_creation_input_tokens": 100,
                                       "cache_read_input_tokens": 400}])
    says = [e for tn in transcript.turns([td.turn_user("a", "p1", ts=T(0)), td.answer("x", ts=T(1), usage=u)])
            for e in tn["entries"] if e["t"] == "say"]
    assert says[0]["ctx"] == 503


def test_driver_note_after_a_turn_leaves_the_turn_as_it_was():
    """턴이 끝난 뒤 구동기가 한 말(이슈 #20637)은 새 턴이 아니다 — 앞 턴의 끝과 마지막 답이 그대로고 쉬는 줄의 시각도 안 움직인다."""
    done = [td.turn_user("일", "p1", ts=T(0)), td.answer("답", ts=T(1)), td.turn_end(ts=T(2), uuid="e1")]
    noted = [*done, td.driver_note("명령을 끝냈다", T(5)), td.driver_note(" ", T(6))]
    was, now = transcript.turns(done), transcript.turns(noted)
    assert [(e["text"], e["ts"]) for e in now[-1].pop("notes")] == [("명령을 끝냈다", T(5))]
    assert was[-1].pop("notes") == [] and now == was
    for reg in ({"status": "idle"}, {"status": "busy"}):
        assert transcript.now_line(noted, reg=reg) == transcript.now_line(done, reg=reg)
    after = transcript.turns([*noted, td.turn_user("다음", "p2", ts=T(9))])
    assert [t["key"] for t in after] == ["p1", "p2"] and after[0]["notes"] and not after[1]["end"]


def test_driver_note_in_an_open_turn_or_at_the_head_of_a_window():
    opened = transcript.turns([td.turn_user("일", "p1", ts=T(0)), td.driver_note("말", T(1))])
    assert [e["t"] for e in opened[0]["entries"]] == ["prompt", "say"] and opened[0]["end"] is None and opened[0]["notes"] == []
    cut, = transcript.turns([td.driver_note("말", T(1))])
    assert cut["entries"] == [] and [e["text"] for e in cut["notes"]] == ["말"] and cut["end"]["note"] is True
