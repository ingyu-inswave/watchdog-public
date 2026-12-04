import pytest

import transcript
import transcript_data as td


def _mark(mid, word="대화"):
    return f"[관제소 이슈 #7 {word} {mid} · 사용자가 보냄 · 2026-09-30 11:30]\n본문"


def test_mark_re_takes_chat_and_record_heads():
    assert transcript._mark_of(_mark("c1a2b3c4d")) == transcript._mark_of(_mark("c1a2b3c4d", "기록")) == "c1a2b3c4d"
    assert transcript._mark_of("[관제소 이슈 #7 메모 c1a2b3c4d · x]") == ""


def test_queue_ops_reads_every_operation_with_marks_in_file_order():
    rows = [td.queue_op("enqueue", _mark("c1a2b3c4d"), ts=td.T(1)), td.queue_op("dequeue", ts=td.T(2)),
            td.queue_op("remove", _mark("c2b3c4d5e"), ts=td.T(3), reason="absorbed_mid_turn"),
            td.queue_op("popAll", _mark("c3c4d5e6f"), ts=td.T(4)), td.answer("x")]
    assert [(o["op"], o["mid"], o["reason"]) for o in transcript.queue_ops(rows)] == [
        ("enqueue", "c1a2b3c4d", ""), ("dequeue", "", ""), ("remove", "c2b3c4d5e", "absorbed_mid_turn"),
        ("popAll", "c3c4d5e6f", "")]


def test_open_tool_at_gives_time_reads_sidechain_on_request_and_old_function_stays():
    rows = [td.tool_use("Bash", "t1", {"command": "ls"}, ts=td.T(5))]
    assert transcript.open_tool_at(rows) == {"id": "t1", "name": "Bash", "input": {"command": "ls"}, "ts": td.T(5)}
    assert transcript.open_tool_at(rows + [td.tool_result("t1")]) is None
    side = [dict(r, isSidechain=True) for r in rows]
    assert transcript.open_tool_at(side) is None and transcript.open_tool_at(side, sidechain=True)["id"] == "t1"
    assert transcript._open_tool(rows) == ("Bash", {"command": "ls"})


@pytest.mark.parametrize("name, inp, want", [
    ("Bash", {"command": "ls -la\nwc -l"}, "ls -la"), ("Edit", {"file_path": "/x", "old_string": "q"}, "/x"),
    ("Agent", {"description": "리뷰", "prompt": "p"}, "리뷰"), ("X", {}, ""), ("X", "글", "")])
def test_tool_gist(name, inp, want):
    assert transcript.tool_gist(name, inp) == want
