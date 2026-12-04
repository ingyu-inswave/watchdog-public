"""대화 기록 전체 짝짓기(이슈 #1024 spec 5.4) — 지난 카드·Skill·Agent·Write."""
import json

import mdrender
import transcript
from transcript_data import lines, tool_result, tool_use

T0, T1, T2 = "2026-10-11T08:12:46.000Z", "2026-10-11T08:34:01.000Z", "2026-10-11T08:40:00.000Z"
ASK = {"questions": [{"header": "범위", "question": "어디까지?", "multiSelect": False,
                      "options": [{"label": "1", "description": "작게"}, {"label": "2", "description": "크게"}]}]}


def _write(tmp_path, rows):
    p = tmp_path / "s.jsonl"
    p.write_text(lines(rows), encoding="utf-8")
    return str(p)


def _answered(tid, ts, answers):
    r = tool_result(tid, "User has answered", ts=ts)
    r["toolUseResult"] = {"answers": answers}
    return r


def test_answered_card(tmp_path):
    p = _write(tmp_path, [tool_use("AskUserQuestion", "toolu_A", ASK, ts=T0),
                          _answered("toolu_A", T1, {"어디까지?": "1"})])
    (c,) = transcript.scan(p)["cards"]
    assert (c["open"], c["close"], c["rejected"]) == (T0, T1, False)
    assert c["answers"] == {"어디까지?": "1"} and c["input"] == ASK


def test_rejected_card_is_reasked(tmp_path):
    r = tool_result("toolu_B", "The user wants to clarify these questions", ts=T1)
    r["message"]["content"][0]["is_error"] = True
    (c,) = transcript.scan(_write(tmp_path, [tool_use("AskUserQuestion", "toolu_B", ASK, ts=T0), r]))["cards"]
    assert c["rejected"] is True and c["answers"] is None and c["close"] == T1


def test_is_error_with_dict_tool_use_result_is_still_reasked(tmp_path):
    """`is_error` 면 `toolUseResult` 가 dict 여도 되물음이다 — dict 검사만으로 갈음하지 않는다."""
    r = _answered("toolu_E", T1, {"어디까지?": "1"})
    r["message"]["content"][0]["is_error"] = True
    (c,) = transcript.scan(_write(tmp_path, [tool_use("AskUserQuestion", "toolu_E", ASK, ts=T0), r]))["cards"]
    assert c["rejected"] is True and c["answers"] is None


def test_unrelated_tool_result_does_not_close_open_card(tmp_path):
    """카드가 열린 사이 다른 도구(하위 에이전트 등)의 tool_result 가 와도 카드는 열린 채다 — tool_use id 로 짝짓는다."""
    p = _write(tmp_path, [tool_use("AskUserQuestion", "toolu_Q", ASK, ts=T0),
                          tool_use("Bash", "toolu_X", ts=T0),
                          _answered("toolu_X", T1, {"어디까지?": "2"})])
    (c,) = transcript.scan(p)["cards"]
    assert c["id"] == "toolu_Q" and c["close"] == "" and c["answers"] is None


def test_open_card_has_no_close(tmp_path):
    (c,) = transcript.scan(_write(tmp_path, [tool_use("AskUserQuestion", "toolu_C", ASK, ts=T0)]))["cards"]
    assert c["close"] == "" and c["answers"] is None and c["rejected"] is False


def test_skills_agents_writes(tmp_path):
    rows = [tool_use("Skill", "t1", {"skill": "superpowers:brainstorming"}, ts=T0),
            tool_use("Agent", "t2", {"subagent_type": "code-reviewer", "run_in_background": True}, ts=T1),
            tool_use("Write", "t3", {"file_path": "/w/tools/watchdog/specs/x-design.md", "content": "…"}, ts=T2)]
    s = transcript.scan(_write(tmp_path, rows))
    assert s["skills"] == [{"at": T0, "name": "superpowers:brainstorming"}]
    assert s["agents"] == [{"at": T1, "type": "code-reviewer", "bg": True}]
    assert s["writes"] == [{"at": T2, "path": "/w/tools/watchdog/specs/x-design.md"}]
    assert (s["first"], s["last"]) == (T0, T2)


def test_duplicate_tool_use_is_one_card(tmp_path):
    rows = [tool_use("AskUserQuestion", "toolu_D", ASK, ts=T0),
            tool_use("AskUserQuestion", "toolu_D", ASK, ts=T0),
            _answered("toolu_D", T1, {"어디까지?": "2"})]
    assert len(transcript.scan(_write(tmp_path, rows))["cards"]) == 1


def test_broken_lines_and_sidechain_are_skipped(tmp_path):
    side = tool_use("AskUserQuestion", "toolu_S", ASK, ts=T0)
    side["isSidechain"] = True
    p = tmp_path / "s.jsonl"
    p.write_text("{깨진 줄\n" + json.dumps(side) + "\n", encoding="utf-8")
    assert transcript.scan(str(p))["cards"] == []


def test_missing_file_is_none_not_empty(tmp_path):
    assert transcript.scan(str(tmp_path / "없음.jsonl")) is None


def test_md_cells_public():
    assert mdrender.md_cells("| 1~3 | 재료 | ✅ 완료 | x |") == ["1~3", "재료", "✅ 완료", "x"]
    assert mdrender.md_is_sep("|---|---|---|---|") and not mdrender.md_is_sep("| a | b |")
    assert mdrender.md_cells is mdrender._md_cells
