"""기록 옮기기(`ar_record`, 이슈 #20637). 재료는 실물 OpenCode 2.6.7 이 가짜 모델로 낸 응답이다(`data/`).
`oc_frames.json` 은 한 세션을 도는 동안 바뀔 때마다 찍은 목록의 줄이고, `oc_messages.json` 은 끝난 뒤의 목록이다."""
import copy
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import ar_record  # noqa: E402
import sessionchat  # noqa: E402
import talkfind  # noqa: E402
import transcript  # noqa: E402
import usagescan  # noqa: E402

SID = "0a1b2c3d-0000-4000-8000-000000000001"
CWD = "/srv/dev/proj"


def _load(name):
    with open(os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return json.load(f)


FRAMES, DONE = _load("oc_frames.json"), _load("oc_messages.json")
FINAL = {**{k: v[-1]["data"] for k, v in FRAMES.items()}, **{k: v for k, v in DONE.items() if isinstance(v, list)}}


def rec(tmp_path, name="s"):
    return ar_record.Recorder(str(tmp_path / f"{name}.jsonl"), sid=SID, cwd=CWD, model_name="lab/ds")


def rows_of(name, tmp_path):
    r = rec(tmp_path, name)
    assert r.sync(FINAL[name], active=False, waiting=False) is True
    return transcript.tail_rows(r.path, 1 << 30)


def turns_of(name, tmp_path):
    return transcript.turns(rows_of(name, tmp_path))


def tools(turn):
    return [e for e in turn["entries"] if e["t"] == "tool"]


# ------------------------------------------------- 모든 재료에 서는 성질

@pytest.mark.parametrize("name", sorted(FRAMES))
def test_streaming_only_appends_and_equals_rebuild(name, tmp_path):
    r, before, ino = rec(tmp_path), b"", None
    for fr in FRAMES[name]:
        r.sync(fr["data"], active=fr["active"], waiting=False)
        if not os.path.exists(r.path):
            continue
        now = open(r.path, "rb").read()
        assert now.startswith(before), "뒤에 붙기만 해야 한다"
        assert ino in (None, os.stat(r.path).st_ino), "파일을 바꿔 끼웠다"
        before, ino = now, os.stat(r.path).st_ino
    again = rec(tmp_path, "again")
    again.sync(FRAMES[name][-1]["data"], active=False, waiting=False)
    assert open(again.path, "rb").read() == before
    assert r.sync(copy.deepcopy(FRAMES[name][-1]["data"]), active=False, waiting=False) is False
    assert again.sync(copy.deepcopy(FRAMES[name][-1]["data"]), active=False, waiting=False) is False


@pytest.mark.parametrize("name", sorted(FINAL))
def test_every_row_keeps_the_contract(name, tmp_path):
    rows = rows_of(name, tmp_path)
    assert len({r["uuid"] for r in rows}) == len(rows)
    assert all(r["timestamp"].endswith("Z") and transcript._epoch(r["timestamp"]) for r in rows)
    ts = [r["timestamp"] for r in rows]
    assert ts == sorted(ts)
    assert transcript.open_tools(rows) == []
    tns = transcript.turns(rows)
    # 끝난 세션의 턴은 끝 줄이 있거나(중단 포함) 다음 턴이 밀어낸 것이다
    assert all(bool(t["end"]) != t["superseded"] for t in tns)
    ends = [r for r in rows if r.get("subtype") == "turn_duration"]
    assert len(ends) == sum(1 for t in tns if t["end"] and t["end"].get("why") != "interrupt")
    assert all(isinstance(r["durationMs"], int) and r["durationMs"] >= 0 for r in ends)
    assert len({t["key"] for t in tns}) == len(tns)


# ------------------------------------------------- 답과 글

def test_plain_answer(tmp_path):
    rows = rows_of("plain", tmp_path)
    assert [r["type"] for r in rows] == ["user", "assistant", "system"]
    assert rows[0]["message"]["content"] == "안녕" and rows[0]["origin"] == {"kind": "human"}
    assert rows[1]["message"]["model"] == "ds"
    (t,) = transcript.turns(rows)
    assert (t["entries"][0]["t"], t["last_say"], t["origin"]) == ("prompt", "끝났다", "human")
    assert transcript.now_line(rows, reg={"status": "idle"})["kind"] == "idle"
    assert transcript.now_line(rows, reg={"status": "idle"}, ask_state="blocked")["kind"] == "ask"


def test_context_gauge_and_usage(tmp_path):
    rows = rows_of("plain", tmp_path)
    tok = next(m for m in FINAL["plain"] if m["type"] == "assistant")["tokens"]
    assert transcript.ctx_of(rows[1]) == tok["input"] + tok["cache"]["read"] + tok["cache"]["write"]
    r = rows_of("reasoning", tmp_path)[1]["message"]["usage"]
    assert r["output_tokens"] == 20            # 답 13, 생각 7


def test_tool_step_reports_its_tokens_once(tmp_path):
    rows = rows_of("tools", tmp_path)
    steps = [m for m in FINAL["tools"] if m["type"] == "assistant"]
    with_usage = [r for r in rows if (r.get("message") or {}).get("usage")]
    assert [r["message"]["id"] for r in with_usage] == [m["id"] for m in steps]
    assert transcript.ctx_of(with_usage[0]) == 6652
    got = usagescan.scan_file(str(tmp_path / "tools.jsonl"))
    assert len(got.reqs) == len(steps)


def test_human_text_head_lines_are_untouched(tmp_path):
    text = "[관제소 이슈 #7 대화 c0a1b2c3d 12:00:00]\n관제소 이슈 화면에서 사용자가 이 세션에 보낸 글이다.\n\n  본문"
    ms = copy.deepcopy(FINAL["plain"])
    ms[0]["text"] = text
    r = rec(tmp_path)
    r.sync(ms, active=False, waiting=False)
    rows = transcript.tail_rows(r.path)
    assert rows[0]["message"]["content"] == text
    assert transcript.read_mids(rows) == {"c0a1b2c3d"}
    lad = transcript.ladders(rows, [{"id": 1, "mid": "c0a1b2c3d", "mode": "live", "created": "2026-12-23T05:15:35", "state": "sent"}], alive=True)
    assert lad["c0a1b2c3d"]["st"] == "ans"


def test_running_answer_is_not_written_yet(tmp_path):
    fr = FRAMES["int_text"]
    half = next(f["data"] for f in fr if len(f["data"]) == 2 and f["data"][1]["content"] and "completed" not in f["data"][1]["time"])
    r = rec(tmp_path)
    r.sync(half, active=True, waiting=False)
    rows = transcript.tail_rows(r.path)
    assert [x["type"] for x in rows] == ["user"] and r.last_outcome == ""
    assert transcript.now_line(rows, reg={"status": "busy"})["turn_t0"] == half[0]["time"]["created"]


# ------------------------------------------------- 도구

def test_tool_names_and_inputs(tmp_path):
    (t,) = turns_of("tools", tmp_path)
    got = [(e["name"], e["input"]) for e in tools(t)]
    assert got == [
        ("Write", {"file_path": CWD + "/b.txt", "content": "하나\n둘\n"}),
        ("Read", {"file_path": CWD + "/b.txt"}),
        ("Edit", {"file_path": CWD + "/b.txt", "old_string": "둘", "new_string": "셋"}),
        ("Grep", {"pattern": "셋"}),
        ("Glob", {"pattern": "*.txt"}),
        ("Edit", {"file_path": CWD + "/b.txt", "old_string": "없는 글", "new_string": "x"}),
        ("Read", {"file_path": "/etc/none"}),
        ("nosuch", {"x": 1}),
        ("shell", {"command": "echo x", "workdir": "/tmp", "timeout": 5000}),
    ]
    assert [e["error"] for e in tools(t)] == [False] * 5 + [True] * 3 + [False]
    assert tools(t)[1]["result"] == "1\t하나\n2\t둘"
    assert tools(t)[5]["result"].startswith("Could not find oldString")


@pytest.mark.parametrize("name,inp,want", [
    ("shell", {"command": "ls", "workdir": CWD, "background": True}, ("Bash", {"command": "ls", "run_in_background": True})),
    ("shell", {"command": "ls", "workdir": "."}, ("Bash", {"command": "ls"})),
    ("shell", {"command": "ls", "workdir": "sub"}, ("shell", {"command": "ls", "workdir": "sub"})),
    ("grep", {"pattern": "a", "path": ".", "include": "*.py", "literal": False}, ("Grep", {"pattern": "a", "path": CWD, "glob": "*.py"})),
    ("grep", {"pattern": "a.b", "literal": True}, ("grep", {"pattern": "a.b", "literal": True})),
    ("glob", {"pattern": "*", "hidden": True}, ("glob", {"pattern": "*", "hidden": True})),
    ("edit", {"path": "~/x", "oldString": "a", "newString": "b", "replaceAll": True},
     ("Edit", {"file_path": "~/x", "old_string": "a", "new_string": "b", "replace_all": True})),
    ("skill", {"id": "handoff"}, ("Skill", {"skill": "handoff"})),
    ("webfetch", {"url": "https://x"}, ("webfetch", {"url": "https://x"})),
    ("read", "깨진 입력", ("Read", {})),
])
def test_tool_call_maps_only_when_exact(name, inp, want):
    assert ar_record.tool_call(name, inp, CWD) == want


def test_read_result_keeps_numbers_and_tail(tmp_path):
    ts = tools(turns_of("reads", tmp_path)[0])
    assert ts[0]["result"] == "1\t가\n2\t\n3\t 나: 1"
    assert ts[1]["result"].splitlines()[0] == "10\t줄 9"
    assert ts[1]["result"].endswith("offset: 13]")
    assert ts[3]["result"].startswith("Read directory .")


def test_nonzero_exit_is_an_error(tmp_path):
    ts = {e["input"].get("command"): e for e in tools(turns_of("reads", tmp_path)[0]) if e["name"] == "Bash"}
    assert ts["false"]["error"] is True and ts["false"]["result"].endswith("Exit code: 1")
    assert ts["echo e >&2"]["error"] is False


def test_image_result_becomes_an_image_block(tmp_path):
    e = tools(turns_of("image", tmp_path)[0])[-1]
    assert e["imgs"] == 1 and e["result"].startswith("Image read successfully")


def test_running_tool_shows_and_parallel_results_land_in_finish_order(tmp_path):
    fr = FRAMES["parallel"]
    r = rec(tmp_path)
    run = next(f["data"] for f in fr if len(f["data"]) == 2 and len(f["data"][1]["content"]) == 2)
    r.sync(run, active=True, waiting=False)
    rows = transcript.tail_rows(r.path)
    assert [t["name"] for t in transcript.open_tools(rows)] == ["Bash", "Bash"]
    assert transcript.now_line(rows, reg={"status": "busy"})["tool"]["name"] == "Bash"
    r.sync(fr[-1]["data"], active=False, waiting=False)
    done = [b["content"] for x in transcript.tail_rows(r.path) for b in transcript._blocks(x, "tool_result")]
    assert done == ["b", "a"]


def test_repeated_call_ids_do_not_collide(tmp_path):
    ms = copy.deepcopy(FINAL["tools"])
    for m in ms:
        for b in m.get("content", []):
            if b["type"] == "tool":
                b["id"] = "call_0"
    run = [m for m in ms if m["type"] != "idle"][:3]
    run[-1]["content"][0]["state"] = {"status": "running", "input": {"path": "b.txt"}, "metadata": {}}
    del run[-1]["time"]["completed"]
    r = rec(tmp_path)
    r.sync(run, active=True, waiting=False)
    (t,) = transcript.open_tools(transcript.tail_rows(r.path))
    assert (t["name"], t["id"]) == ("Read", ar_record.tool_use_id(run[-1]["id"], "call_0"))


# ------------------------------------------------- 권한

def test_pending_permission_holds_the_turn_open(tmp_path):
    fr = FRAMES["perm_reject"]
    pend = next(f["data"] for f in fr if len(f["data"]) == 2)
    r = rec(tmp_path)
    r.sync(pend, active=True, waiting=True)
    rows = transcript.tail_rows(r.path)
    assert transcript.turns(rows)[-1]["end"] is None
    assert transcript.block(rows, live=True, status="waiting", state="blocked", asked=True, waiting_for="permission shell") == "perm"
    req = DONE["perm_request"]["data"][0]["source"]
    assert transcript.open_tool_at(rows)["id"] == ar_record.tool_use_id(req["messageID"], req["id"])


def test_end_line_waits_for_the_answer_but_is_never_taken_back(tmp_path):
    r = rec(tmp_path)
    r.sync(FINAL["plain"], active=False, waiting=True)
    assert transcript.turns(transcript.tail_rows(r.path))[-1]["end"] is None
    assert r.sync(FINAL["plain"], active=False, waiting=False) is True
    assert transcript.turns(transcript.tail_rows(r.path))[-1]["end"]
    assert r.sync(FINAL["plain"], active=False, waiting=True) is False
    assert transcript.turns(transcript.tail_rows(r.path))[-1]["end"]


def test_rejected_permission(tmp_path):
    (t,) = turns_of("perm_reject", tmp_path)
    assert (tools(t)[0]["error"], tools(t)[0]["result"]) == (True, "안 된다")
    assert t["last_say"] == "끝났다" and t["end"]["ms"] is not None
    # 까닭 없이 거절하면 OpenCode 가 턴을 끊는다
    (t,) = turns_of("perm_reject_nomsg", tmp_path)
    assert t["end"]["why"] == "interrupt"


def test_a_text_the_console_delivered_is_not_typed_at_a_terminal(tmp_path):
    """API 세션에는 터미널이 없다(이슈 #20643). 띄운 글 뒤의 글은 모두 관제소가 넣은 것이라, Claude 세션이 관제소의 글을 받을 때와
    같이 선다. 사람이 대화에서 보낸 글은 표지로 가려 그대로 내 글이다."""
    said = "[관제소] 결정 #7.1 에 답이 왔다"
    mine = "[관제소 이슈 #7 대화 c0a1b2c3d 12:00:00]\n관제소 이슈 화면에서 사용자가 이 세션에 보낸 글이다.\n\n  본문"
    ms = [_m(1, "user", text="해 줘"), _said(2, "했다"), _end(3), _m(4, "user", text=said), _said(5, "읽었다"), _end(6),
          _m(7, "user", text=mine)]
    r = rec(tmp_path)
    r.sync(ms, active=False, waiting=False)
    rows = transcript.tail_rows(r.path)
    first, second, third = transcript.turns(rows)
    assert (first["entries"][0]["t"], first["origin"]) == ("prompt", "human")
    (e, *_rest), origin = second["entries"], second["origin"]
    assert (origin, e["t"], e["who"], e["text"]) == ("peer", "other", "peer", said)
    assert third["entries"][0]["t"] == "mine"
    html = sessionchat._other_html(e, "k", reg=[], names={}, is_console=lambda pid: False)
    assert "다른 세션이 보낸 글 · 관제소" in html and ">forum<" in html and sessionchat.TYPED_WHO not in html
    assert 'class="ln other"' in html
    assert [who for row in rows for _k, _u, who, text, *_ in talkfind.blocks(row) if text == said] == ["session"]


# ------------------------------------------------- 턴의 끝

@pytest.mark.parametrize("name", ["int_text", "int_tool", "int_perm"])
def test_interrupted_turn(name, tmp_path):
    rows = rows_of(name, tmp_path)
    a, b = transcript.turns(rows)
    assert a["end"]["why"] == "interrupt" and a["end"]["ms"] is None
    assert b["end"]["ms"] is not None and not a["superseded"]
    cut = next(r for r in rows if transcript.INTERRUPT_HEAD in json.dumps(r.get("message") or {}))
    assert "origin" not in cut and cut["type"] == "user"


def test_text_steered_into_a_running_turn_stays_in_it(tmp_path):
    (t,) = turns_of("steer", tmp_path)
    assert [e["t"] for e in t["entries"]] == ["prompt", "tool", "other", "say"]
    assert t["entries"][2]["text"] == "끼운 글" and t["entries"][2]["who"] == "peer"
    (t,) = turns_of("two", tmp_path)              # 읽기 전에 잇달아 넣은 둘은 한 답이 받는다
    assert [e["t"] for e in t["entries"]] == ["prompt", "other", "say"]


@pytest.mark.parametrize("name", ["queue", "steer_text"])
def test_text_after_a_finished_answer_is_a_new_turn(name, tmp_path):
    a, b = turns_of(name, tmp_path)               # OpenCode 는 둘 사이에 idle 을 두지 않는다
    assert a["end"]["ms"] is not None and b["end"]["ms"] is not None
    assert b["entries"][0]["text"] in ("줄 선 글", "끼운 글")


@pytest.mark.parametrize("name", ["kill_tool", "kill_text", "kill_perm"])
def test_turn_cut_by_a_server_kill(name, tmp_path):
    fr = FRAMES[name]
    down = [f["data"] for f in fr if f["data"] and f["data"][-1]["type"] == "assistant" and "completed" not in f["data"][-1]["time"]][0]
    r = rec(tmp_path)
    r.sync(down, active=False, waiting=False)
    (t,) = transcript.turns(transcript.tail_rows(r.path))
    assert t["end"] is None and r.last_outcome == ""
    a, b = turns_of(name, tmp_path)
    assert a["end"] is None and a["superseded"] and b["end"]
    assert all(e["error"] for e in tools(a))


def test_failed_turn(tmp_path):
    rows = rows_of("fail400", tmp_path)
    (t,) = transcript.turns(rows)
    assert t["last_say"] == "턴이 실패했다: bad model (HTTP 400)" and t["end"]["ms"] is not None
    assert transcript.limit_case(rows) is None
    assert transcript.ctx_of(rows[1]) is None


def test_broken_stream_is_retried_in_the_same_turn(tmp_path):
    (t,) = turns_of("cut_text", tmp_path)
    assert [e["text"] for e in t["entries"] if e["t"] == "say"] == ["반쯤 쓰다", "끝났다"]
    (t,) = turns_of("cut_tool", tmp_path)
    assert [e["error"] for e in tools(t)] == [True, False]


@pytest.mark.parametrize("name,want", [("plain", "succeeded"), ("fail400", "failed"), ("fail500", "interrupted"), ("compact_fail", "failed")])
def test_last_outcome(name, want, tmp_path):
    r = rec(tmp_path)
    r.sync(FINAL[name], active=False, waiting=False)
    assert r.last_outcome == want
    r.sync(FINAL[name], active=True, waiting=False)
    assert r.last_outcome == ""


# ------------------------------------------------- 사람이 안 쓴 글

@pytest.mark.parametrize("name", ["subagent", "bgshell"])
def test_background_result_does_not_look_human(name, tmp_path):
    rows = rows_of(name, tmp_path)
    a, b = transcript.turns(rows)
    assert a["end"]["ms"] is not None and b["end"]["ms"] is not None
    assert b["origin"] == "task-notification" and [e["t"] for e in b["entries"]] == ["say"]
    assert "background-result" not in json.dumps(transcript.items(rows), ensure_ascii=False)
    assert tools(a)[0]["name"] == {"subagent": "Agent", "bgshell": "Bash"}[name]


def test_compaction(tmp_path):
    rows = rows_of("compact_ok", tmp_path)
    box = [r for r in rows if r.get("subtype") == "compact_boundary"]
    assert [r["compactMetadata"]["trigger"] for r in box] == ["auto", "auto", "manual"]
    assert box[0]["compactMetadata"]["preTokens"] > 0 and box[0]["summary"].startswith("## Objective")
    assert len(transcript.turns(rows)) == 3       # 손으로 부른 요약은 턴이 아니다
    assert "Objective" not in json.dumps([transcript.turns(rows), transcript.items(rows)])
    rows = rows_of("compact_fail", tmp_path)
    assert transcript.turns(rows)[-1]["last_say"].startswith("턴이 실패했다: Compaction summary")
    assert not transcript._held(rows)


# ------------------------------------------------- 파일

def test_diverged_prefix_replaces_the_file_whole(tmp_path):
    r = rec(tmp_path)
    r.sync(FINAL["plain"], active=False, waiting=False)
    ino = os.stat(r.path).st_ino
    assert r.sync(FINAL["queue"], active=False, waiting=False) is True
    assert os.stat(r.path).st_ino != ino and not list(tmp_path.glob(".new-*"))
    other = rec(tmp_path, "other")
    other.sync(FINAL["queue"], active=False, waiting=False)
    assert open(other.path, "rb").read() == open(r.path, "rb").read()


def test_half_written_tail_is_completed(tmp_path):
    r = rec(tmp_path)
    r.sync(FINAL["plain"], active=False, waiting=False)
    whole = open(r.path, "rb").read()
    with open(r.path, "r+b") as f:
        f.truncate(len(whole) - 7)
    assert r.sync(FINAL["plain"], active=False, waiting=False) is True
    assert open(r.path, "rb").read() == whole


def test_empty_list_never_wipes_the_record(tmp_path):
    r = rec(tmp_path)
    assert r.sync([], active=True, waiting=False) is False and not os.path.exists(r.path)
    r.sync(FINAL["plain"], active=False, waiting=False)
    size = os.path.getsize(r.path)
    assert r.sync([], active=False, waiting=False) is False and os.path.getsize(r.path) == size


def test_record_is_private(tmp_path):
    r = rec(tmp_path)
    r.sync(FINAL["plain"], active=False, waiting=False)
    assert os.stat(r.path).st_mode & 0o077 == 0


def test_malformed_parts_do_not_break_the_record(tmp_path):
    ms = [{"id": "m1", "type": "user", "time": {"created": 1797970535495}, "text": "\ud800 깨진 글"},
          {"id": "m2", "type": "assistant", "time": {"created": 1797970535500, "completed": "x"}, "content": 3, "tokens": [1]},
          {"id": "m3", "type": "assistant", "time": {"created": 1797970535600, "completed": 1797970535700}, "model": "x", "finish": "stop",
           "content": [None, {"type": "text", "text": 4}, {"type": "tool"}, {"type": "text", "text": "끝"}], "tokens": {"input": -1, "cache": 2}},
          {"id": "m4", "type": "새 종류", "time": {"created": 1797970535800}},
          {"id": "m5", "type": "idle", "time": {"created": 1797970535900}, "outcome": "failed", "error": "x"}]
    r = rec(tmp_path)
    r.sync(ms, active=False, waiting=False)
    assert transcript.turns(transcript.tail_rows(r.path))[-1]["end"]


@pytest.mark.parametrize("name", sorted(FRAMES))
def test_a_note_after_the_turn_stands_alone(name, tmp_path):
    """턴이 끝난 뒤에 적은 말은 도는 턴도 끊긴 턴도 새로 끝난 턴도 아니다. 턴 안에 적은 말은 그 턴의 것이다."""
    data = FRAMES[name][-1]["data"]
    r = rec(tmp_path)
    r.sync(data)
    was = transcript.turns(transcript.tail_rows(r.path))
    notes = [(r.count, 1_790_000_000_000, "하나"), (r.count + 1, 1_790_000_000_001, "둘")]
    r.sync(data, notes=notes)
    now = transcript.turns(transcript.tail_rows(r.path))
    assert [bool(t["end"]) for t in now[:len(was)]] == [bool(t["end"]) for t in was]
    assert len(now) == len(was)
    if was[-1]["end"]:
        assert [e["text"] for e in now[-1].pop("notes")] == ["하나", "둘"] and was[-1].pop("notes") == [] and now == was
    else:
        assert [e["text"] for e in now[-1]["entries"]][-2:] == ["하나", "둘"] and now[-1]["notes"] == []


def test_notes_stay_where_they_were_first_written(tmp_path):
    """모델 서버가 오류를 되풀이하는 동안 적은 줄은 뒤에 온 답 앞에 남고, 뒤에 붙기만 한다."""
    name = sorted(FRAMES)[0]
    r, notes, before = rec(tmp_path), [], b""
    for i, fr in enumerate(FRAMES[name]):
        r.sync(fr["data"], active=fr["active"], waiting=False, notes=notes)
        if r.count and len(notes) < 2:
            notes.append((r.count, 1_790_000_000_000 + i, f"오류 {i}"))
            assert r.sync(fr["data"], active=fr["active"], waiting=False, notes=notes) is True
        now = open(r.path, "rb").read() if os.path.exists(r.path) else b""
        assert now.startswith(before)
        before = now
    again = rec(tmp_path, "again")
    again.sync(FRAMES[name][-1]["data"], notes=notes)
    assert open(again.path, "rb").read() == before
    turns = transcript.turns(transcript.tail_rows(r.path))
    assert sum("오류" in json.dumps(t["entries"] + t["notes"], ensure_ascii=False) for t in turns) >= 1


# ------------------------------------------------- 감독이 모델에게 한 말(이슈 #20643)

def _m(i, kind, **cells):
    return {"id": f"msg_{i}", "type": kind, "time": {"created": 1_700_000_000_000 + i * 1000, **cells.pop("time", {})}, **cells}


def _said(i, text, tokens=None):
    return _m(i, "assistant", finish="stop", content=[{"type": "text", "text": text}], time={"completed": 1_700_000_000_500 + i * 1000},
              **({"tokens": {"input": tokens, "output": 5, "reasoning": 2, "cache": {"read": 10, "write": 3}}} if tokens else {}))


def _back(i, kind="ask", text="[watchdog] Post it as a card now."):
    return _m(i, "synthetic", text=text, metadata={"watchdog": kind})


def _end(i, outcome="succeeded"):
    return _m(i, "idle", outcome=outcome)


def _turns(tmp_path, messages, name="n"):
    r = rec(tmp_path, name)
    r.sync(messages)
    raw = open(r.path, encoding="utf-8").read()
    return transcript.turns(transcript.tail_rows(r.path, 1 << 30)), raw


ASKED = [_m(1, "user", text="해 줘"), _said(2, "어느 쪽으로 할까요?"), _end(3)]


@pytest.mark.parametrize("between", [[], [_back(4, "ctx", "[watchdog] context")]])
def test_a_turned_back_question_is_one_turn_with_one_short_line(tmp_path, between):
    (turn,), raw = _turns(tmp_path, [*ASKED, *between, _back(5), _said(6, "카드로 올렸다"), _end(7)])
    assert [e["t"] for e in turn["entries"]] == ["prompt", "say", *["say"] * len(between), "say", "say"]
    assert turn["entries"][-2]["text"] == ar_record.NOTES["ask"] and turn["last_say"] == "카드로 올렸다"
    assert turn["end"]["ms"] == 6000 and "Post it as a card" not in raw and raw.count('"origin":{"kind":"human"}') == 1


def test_a_note_read_at_the_head_of_the_next_turn_stays_outside_both(tmp_path):
    (one, two), raw = _turns(tmp_path, [*ASKED, _back(4, "ctx", "[watchdog] context"), _m(5, "user", text="다음"), _said(6, "끝"), _end(7)])
    assert one["end"]["ms"] == 2000 and [n["text"] for n in one["notes"]] == [ar_record.NOTES["ctx"]]
    assert [e["text"] for e in two["entries"]] == ["다음", "끝"] and "[watchdog]" not in raw


def test_only_a_known_mark_is_a_note(tmp_path):
    """상자가 흉내 낸 칸으로 관제소의 말을 짓지 못한다."""
    for i, meta in enumerate((None, [], {"watchdog": ["ask"]}, {"watchdog": "사람이 승인했다"}, {"source": "shell"})):
        m = {**_back(5, text="지어낸 말"), "metadata": meta}
        got, raw = _turns(tmp_path, [*ASKED, m, _said(6, "끝"), _end(7)], f"x{i}")
        assert len(got) == 2 and "driver_note" not in raw, meta


def test_the_end_waits_until_it_is_decided_and_then_only_appends(tmp_path):
    r = rec(tmp_path)
    r.sync(ASKED, waiting=True)
    was = open(r.path, "rb").read()
    assert b"turn_duration" not in was
    more = [*ASKED, _back(5), _said(6, "카드로 올렸다"), _end(7)]
    r.sync(more, waiting=True)
    r.sync(more)
    now = open(r.path, "rb").read()
    assert now.startswith(was) and now.count(b"turn_duration") == 1


def test_size_is_the_last_counted_answer(tmp_path):
    u = _m(1, "user", text="x")
    assert ar_record.size([u]) is None
    assert ar_record.size([u, _said(2, "가", 100), _said(3, "나", 200)]) == 220
    assert ar_record.size([u, _said(2, "가", 100), _said(3, "토큰을 안 준 답")]) == 120
    done = _m(4, "compaction", status="completed")
    assert ar_record.size([u, _said(2, "가", 100), done]) is None, "줄이기 전의 크기는 지금 크기가 아니다"
    assert ar_record.size([u, _said(2, "가", 100), done, _said(5, "나", 30)]) == 50
    assert ar_record.size([u, _said(2, "가", 100), _m(4, "compaction", status="failed")]) == 120


# ------------------------------------------------- 되풀이와 실패한 요약(이슈 #20731)

def _call(n, *inputs, name="shell", status="completed"):
    return _m(n, "assistant", content=[{"type": "tool", "id": f"c{n}_{i}", "name": name, "state": {"status": status, "input": x}}
                                       for i, x in enumerate(inputs)])


SAME = {"command": "pytest -q", "timeout": 5}


@pytest.mark.parametrize("messages, want", [
    ([_call(n, SAME) for n in range(2, 7)], ("shell", SAME)),
    ([_call(2, SAME, SAME, SAME), _call(3, {"timeout": 5, "command": "pytest -q"}, SAME)], ("shell", SAME)),     # 칸의 차례는 상관없다
    ([_call(2, SAME, SAME), _said(3, "다시 본다", 100), _call(4, SAME, SAME, SAME)], ("shell", SAME)),              # 사이의 글은 호출이 아니다
    ([_call(2, *[SAME] * 4), _call(3, SAME, status="running")], ("shell", SAME)),
    ([_call(2, *[SAME] * 4)], None),
    ([_call(2, *[SAME] * 4), _call(3, SAME, status="streaming")], None),                                            # 입력이 아직 다 안 왔다
    ([_call(2, *[SAME] * 4), _call(3, {**SAME, "timeout": 6})], None),
    ([_call(2, *[SAME] * 4), _call(3, SAME, name="read")], None),
    ([_call(2, *[SAME] * 4), _call(3, {"command": "ls"}), _call(4, SAME)], None),                                   # 사이에 다른 호출이 있었다
    ([_call(2, *[SAME] * 4), _m(3, "idle", outcome="succeeded"), _call(4, SAME)], None),                            # 턴이 바뀌면 새로 센다
    ([_call(2, *[SAME] * 4), _m(3, "user", text="이어서"), _call(4, SAME)], None),
    ([], None),
])
def test_the_same_call_in_a_row(messages, want):
    assert ar_record.repeated([_m(1, "user", text="해 줘"), *messages], 5) == want


def test_true_and_one_are_not_the_same_argument():
    assert ar_record.repeated([_call(1, {"a": 1}, {"a": True}, {"a": 1})], 3) is None


def test_failed_shrinks_are_counted_from_the_last_one_that_worked():
    def shrink(n, status):
        return _m(n, "compaction", status=status, reason="auto")
    u, end = _m(1, "user", text="x"), _m(3, "idle", outcome="failed")
    assert ar_record.shrink_fails([u]) == 0
    assert ar_record.shrink_fails([u, shrink(2, "failed"), end, _m(4, "user", text="또"), shrink(5, "failed")]) == 2
    assert ar_record.shrink_fails([shrink(1, "failed"), shrink(2, "failed"), shrink(3, "completed"), shrink(4, "failed")]) == 1
    assert ar_record.shrink_fails([shrink(1, "failed"), shrink(2, "completed")]) == 0
    assert ar_record.shrink_fails([shrink(1, "failed"), shrink(2, "running")]) == 1, "아직 하는 중이다"
    assert ar_record.shrink_fails(FINAL["compact_fail"]) == 1       # 실물이 낸 꼴이다
