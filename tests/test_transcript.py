"""세션 기록 파일 직접 읽기(이슈 #807 spec 7절)."""
import json
import os

import transcript
import transcript_data as td


def _proj(tmp_path, monkeypatch, rows=None, text=None, slug="-home-x-repo"):
    d = tmp_path / "projects" / slug
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    p = d / f"{td.SID}.jsonl"
    p.write_text(text if text is not None else td.lines(rows or []))
    return p


def test_path_for_finds_the_file_under_any_project_slug(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, [td.user("hi")])
    assert transcript.path_for(td.SID) == str(p)
    assert transcript.path_for("22222222-2222-4333-8444-555555555555") is None


def test_path_for_remembers_a_found_file_without_globbing_again(tmp_path, monkeypatch):
    """세션 목록은 회차마다 기록 자리를 묻는다 — 찾은 자리는 기억해 프로젝트 폴더 230여 개를 다시 훑지
    않는다(#1024 spec 6.4 실측 glob 2.3ms × 70여 회). 못 찾은 것은 기억하지 않는다."""
    import glob as _glob
    p = _proj(tmp_path, monkeypatch, [td.user("hi")])
    other = "33333333-2222-4333-8444-555555555555"
    assert transcript.path_for(td.SID) == str(p)
    assert transcript.path_for(other) is None
    calls = []
    real = _glob.glob
    monkeypatch.setattr(transcript.glob, "glob", lambda *a, **k: calls.append(a) or real(*a, **k))
    assert transcript.path_for(td.SID) == str(p)
    assert calls == []
    q = tmp_path / "projects" / "-home-y" / f"{other}.jsonl"
    q.parent.mkdir()
    q.write_text(td.lines([td.user("x")]))
    assert transcript.path_for(other) == str(q)            # 없음은 기억하지 않았다


def test_path_for_forgets_a_file_that_moved(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, [td.user("hi")])
    assert transcript.path_for(td.SID) == str(p)
    q = tmp_path / "projects" / "-home-z" / p.name
    q.parent.mkdir()
    os.replace(p, q)
    assert transcript.path_for(td.SID) == str(q)


def test_path_for_is_per_projects_root(tmp_path, monkeypatch):
    p = _proj(tmp_path / "a", monkeypatch, [td.user("hi")])
    assert transcript.path_for(td.SID) == str(p)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "b"))
    assert transcript.path_for(td.SID) is None


def test_tail_rows_reads_whole_small_file_and_skips_broken_lines(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, text=td.lines([td.user("a")]) + "{broken\n" + td.lines([td.answer("b")]))
    rows = transcript.tail_rows(str(p))
    assert [r["type"] for r in rows] == ["user", "assistant"]


def test_tail_rows_drops_the_cut_first_line(tmp_path, monkeypatch):
    big = [td.answer("x" * 1000, ts=f"2026-09-30T02:00:{i % 60:02d}.000Z") for i in range(40)]
    p = _proj(tmp_path, monkeypatch, big)
    rows = transcript.tail_rows(str(p), limit=5000)
    assert 0 < len(rows) < 40 and all(r["type"] == "assistant" for r in rows)


def test_tail_rows_missing_file_is_empty(tmp_path):
    assert transcript.tail_rows(str(tmp_path / "none.jsonl")) == []


def test_stamp_changes_with_the_file_and_the_status(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, [td.user("a")])
    a = transcript.stamp(str(p), "idle")
    assert a.endswith(":idle") and a != transcript.stamp(str(p), "busy")
    p.write_text(td.lines([td.user("a"), td.answer("b")]))
    assert transcript.stamp(str(p), "idle") != a
    assert transcript.stamp(str(tmp_path / "none"), "idle") == "0:0:idle"


def test_items_mine_answers_tools_and_prompt_in_file_order():
    rows = [td.user("발사 프롬프트\n둘째 줄"), td.answer("첫 답"),
            td.peer(td.HEAD + "\n안내\n\n내 글"), td.tool_use("Bash"), td.tool_use("Read", "toolu_2"),
            td.tool_result(), td.answer("둘째 답"), {"type": "user", "isSidechain": True,
                                                     "message": {"content": "부속"}},
            td.user("터미널에서 친 글", ts="2026-09-30T02:30:00.000Z")]
    got = transcript.items(rows)
    assert [(i["kind"], i.get("mid") or i.get("text") or i.get("names")) for i in got] == [
        ("prompt", "발사 프롬프트\n둘째 줄"), ("answer", "첫 답"), ("mine", td.MID),
        ("tools", ["Bash", "Read"]), ("answer", "둘째 답"), ("prompt", "터미널에서 친 글")]
    assert got[2]["ts"] == "2026-09-30T02:21:49.162Z"


def test_items_ignores_a_meta_user_row_without_a_mark():
    """표지 없는 isMeta user 행(다른 세션이 보낸 전달)은 사람 글이 아니라 항목을 내지 않는다."""
    assert transcript.items([td.peer("표지 없는 전달")]) == []


def test_items_finds_the_mark_in_a_queued_command_and_a_resume_prompt():
    rows = [td.user(td.HEAD + "\n이어 띄운 글"), td.queued(td.HEAD.replace(td.MID, "c99999999") + "\n도는 중")]
    got = transcript.items(rows)
    assert [(i["kind"], i["mid"]) for i in got] == [("mine", td.MID), ("mine", "c99999999")]


def test_items_does_not_match_7_hex_digit_id():
    """8자 id(c + 7진)는 표지로 인식 안 하고 발사 프롬프트로 떨어진다."""
    rows = [td.user(td.HEAD.replace(td.MID, "c1a2b3c4") + "\nx")]
    got = transcript.items(rows)
    assert got == [{"kind": "prompt", "text": td.HEAD.replace(td.MID, "c1a2b3c4") + "\nx", "ts": "2026-09-30T02:20:00.000Z"}]


def test_items_tolerates_list_typed_queued_prompt():
    """queued_command.prompt이 리스트면 _mark_of가 TypeError 대신 "" 반환."""
    rows = [{"type": "attachment", "timestamp": "2026-09-30T02:25:37.630Z",
             "attachment": {"type": "queued_command", "prompt": [{"type": "text", "text": "block"}],
                            "commandMode": "prompt", "origin": {"kind": "peer"}}}]
    got = transcript.items(rows)
    assert got == []


def test_items_draws_a_mark_once():
    rows = [td.queued(td.HEAD + "\n글"), td.peer(td.HEAD + "\n글")]
    assert [i["mid"] for i in transcript.items(rows)] == [td.MID]


def test_items_skips_empty_text_and_thinking():
    rows = [td.answer(""), {"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": "x"}]}}]
    assert transcript.items(rows) == []


def _blk(rows, live=True, status="idle", state="working", asked=True):
    return transcript.block(rows, live=live, status=status, state=state, asked=asked)


def test_block_gone_held_card_perm_busy_ask_idle():
    assert _blk([], live=False) == "gone"
    assert _blk([td.info(td.HELD)]) == "held"
    assert _blk([td.info(td.HELD), td.info(td.RELEASED)]) == "idle"
    ask = td.tool_use("AskUserQuestion", "toolu_q", {"questions": [{"question": "A 나 B?"}]})
    assert _blk([ask], status="waiting", state="blocked") == "card"
    assert _blk([ask, td.tool_result("toolu_q")]) == "idle"
    assert _blk([td.tool_use("Bash")], status="waiting", state="blocked") == "perm"
    assert _blk([td.answer("답")], status="busy") == "busy"
    assert _blk([td.answer("질문?")], status="idle", state="blocked") == "ask"
    assert _blk([td.answer("답")], status="idle", state="done") == "idle"


def test_block_running_tool_is_busy_not_perm():
    assert _blk([td.tool_use("Bash")], status="busy", state="working") == "busy"


def test_block_unasked_list_only_uses_the_file():
    ask = td.tool_use("AskUserQuestion", "toolu_q")
    assert _blk([ask], live=False, status="", state="", asked=False) == "card"
    assert _blk([td.info(td.HELD)], live=False, status="", state="", asked=False) == "held"
    assert _blk([td.answer("x")], live=False, status="", state="", asked=False) == "idle"


def test_card_question_and_first_ts():
    ask = td.tool_use("AskUserQuestion", "toolu_q", {"questions": [{"question": "A 나 B?\n둘째"}]})
    assert transcript.card_question([td.answer("x"), ask]) == "A 나 B?"
    assert transcript.card_question([ask, td.tool_result("toolu_q")]) == ""
    assert transcript.first_ts([td.user("a", ts="2026-09-30T01:00:00.000Z"), td.answer("b")]) == "2026-09-30T01:00:00.000Z"
    assert transcript.first_ts([]) == ""
