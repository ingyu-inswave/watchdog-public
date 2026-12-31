"""상태 한 장과 「세션이 끝났나」(이슈 #20871 설계 4.4, 4.6)."""
import json
import os
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_brief  # noqa: E402
import tracker  # noqa: E402
from tests.helpers import new_issue  # noqa: E402

SID = "11111111-2222-3333-4444-555555555555"
SID2 = "99999999-2222-3333-4444-555555555555"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _transcript(tmp_path, sid, *turns, open_turn=False):
    """(답 글, 끝난 시각) 턴들로 된 세션 기록."""
    d = tmp_path / "projects" / "p"
    d.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, (say, end) in enumerate(turns):
        rows.append({"type": "user", "uuid": f"u{i}", "timestamp": end, "promptId": f"p{i}", "turnPromptId": f"p{i}",
                     "message": {"role": "user", "content": "해 줘"}})
        rows.append({"type": "assistant", "uuid": f"a{i}", "timestamp": end,
                     "message": {"role": "assistant", "content": [{"type": "text", "text": say}]}})
        if not (open_turn and i == len(turns) - 1):
            rows.append({"type": "system", "subtype": "turn_duration", "uuid": f"s{i}", "timestamp": end, "durationMs": 1})
    path = d / f"{sid}.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return path


def _session(conn, iid, sid):
    tracker.add_session(conn, iid, "t", claude_sid=sid, bg_id=sid[:8])


def _sheet(conn, iid, lines=(), registry=()):
    return call_brief.sheet(conn, iid, lines=list(lines), agents=[], registry=list(registry))


def test_sheet_has_title_decisions_merge_and_lines(conn, tmp_path):
    iid = new_issue(conn, "통화 화면 만들기", body="화면을 새로 만든다")
    tracker.add_decision(conn, iid, title="통화 시안 고르기", body="셋 중에", options=["가", "나"])
    conn.execute("INSERT INTO merge_request(issue_id,repo,branch,state,created,updated) VALUES(?,?,?,?,?,?)",
                 (iid, "watchdog", "worktree-x", "running", "2026-12-31T10:00:00", "2026-12-31T10:00:00"))
    conn.commit()
    out = _sheet(conn, iid, lines=[{"who": "me", "text": "어디까지 했어?", "heard": None, "hand": None}])
    assert "통화 화면 만들기" in out and "화면을 새로 만든다" in out
    assert "통화 시안 고르기" in out
    assert "watchdog" in out and "시험 중" in out
    assert "worktree-x" not in out
    assert "사람: 어디까지 했어?" in out


def test_sheet_says_nothing_is_there(conn):
    iid = new_issue(conn, "빈 이슈")
    out = _sheet(conn, iid)
    assert "결정 카드: 없음" in out and "머지 요청: 없음" in out


def test_sheet_marks_cut_answer_and_hand(conn):
    iid = new_issue(conn, "x")
    out = _sheet(conn, iid, lines=[
        {"who": "call", "text": "넷까지 끝냈어요. 가장 빠른 것은 영 점 삼 초예요.", "heard": 9, "hand": None},
        {"who": "call", "text": "하나도 안 들린 말", "heard": 0, "hand": None},
        {"who": "me", "text": "시험 돌려", "heard": None, "hand": "sent"},
        {"who": "me", "text": "지워", "heard": None, "hand": "dropped"}])
    assert "넷까지 끝냈어요." in out and "영 점 삼" not in out and "끊김" in out
    assert "하나도 안 들린 말" not in out
    assert "세션에 넘김" in out and "취소" in out


def test_sheet_keeps_the_limit_and_the_newest_lines(conn, tmp_path):
    iid = new_issue(conn, "긴 " * 300, body="본문 " * 2000)
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("답 " * 2000, "2026-12-31T01:00:00Z"))
    for i in range(10):
        tracker.add_decision(conn, iid, title=f"결정 {i} " + "길" * 100, body="b", options=["가"])
    lines = [{"who": "me", "text": f"{i}번째 말 " + "가" * 200, "heard": None, "hand": None} for i in range(30)]
    out = _sheet(conn, iid, lines=lines)
    assert len(out) <= 2500
    assert "29번째 말" in out and "사람: 0번째 말" not in out
    assert "10건" in out


def test_sheet_hides_paths_shas_and_tool_names(conn, tmp_path):
    iid = new_issue(conn, "x", body="/srv/watchdog/call_brain.py 를 고친다")
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("**plugins/call/call_brief.py** 를 커밋 `54a67c857` 에 넣었고 Bash 로 확인했다. 시험은 3/5 통과, "
                                "call_room.py는 남았다. https://example.com/a/b", "2026-12-31T01:00:00Z"))
    out = _sheet(conn, iid)
    for bad in ("/home/", "call_brain.py", "plugins/", "54a67c857", "Bash", "call_room.py", "https://", "**", "`"):
        assert bad not in out, bad
    assert "3/5" in out


def test_sheet_says_what_the_session_is_doing(conn, tmp_path):
    iid = new_issue(conn, "x")
    _session(conn, iid, SID)
    path = _transcript(tmp_path, SID, ("읽어 볼게요", "2026-12-31T01:00:00Z"), open_turn=True)
    with open(path, "a") as f:
        f.write(json.dumps({"type": "assistant", "uuid": "t", "timestamp": "2026-12-31T01:00:01Z", "message": {
            "role": "assistant", "content": [{"type": "tool_use", "id": "k", "name": "Bash", "input": {}}]}}) + "\n")
    out = _sheet(conn, iid, registry=[{"sid": SID, "status": "busy", "status_at": 0, "waiting_for": "", "bg": SID[:8]}])
    assert "일하는 중" in out and "명령" in out
    assert "끝났" in _sheet(conn, iid)
    assert "알 수 없" in call_brief.sheet(conn, iid, lines=[], agents=None, registry=None)


def test_sheet_without_session(conn):
    iid = new_issue(conn, "x")
    assert "세션 없음" in _sheet(conn, iid)


def test_session_done_reports_a_turn_once(conn, tmp_path):
    iid = new_issue(conn, "x")
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("옛 답", "2026-12-31T01:00:00Z"))
    seen, text = call_brief.session_done(conn, iid, None)
    assert text is None                                    # 처음은 바탕만 잡는다
    assert call_brief.session_done(conn, iid, seen) == (seen, None)
    _transcript(tmp_path, SID, ("옛 답", "2026-12-31T01:00:00Z"), ("새 답 " + "가" * 3000, "2026-12-31T01:05:00Z"))
    seen, text = call_brief.session_done(conn, iid, seen)
    assert text.startswith("새 답") and len(text) <= 1500
    assert call_brief.session_done(conn, iid, seen) == (seen, None)
    with open(tmp_path / "projects" / "p" / f"{SID}.jsonl", "a") as f:
        f.write(json.dumps({"type": "ai-title", "title": "t"}) + "\n")
    seen2, text = call_brief.session_done(conn, iid, seen)  # 파일만 자랐다
    assert text is None and seen2[3] == seen[3]


def test_session_done_waits_for_the_turn_to_end(conn, tmp_path):
    iid = new_issue(conn, "x")
    seen, text = call_brief.session_done(conn, iid, None)    # 아직 세션이 없다
    assert text is None
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("하는 중", "2026-12-31T01:00:00Z"), open_turn=True)
    seen, text = call_brief.session_done(conn, iid, seen)
    assert text is None
    _transcript(tmp_path, SID, ("다 했어", "2026-12-31T01:00:00Z"))
    seen, text = call_brief.session_done(conn, iid, seen)
    assert text == "다 했어"


def test_session_done_ignores_an_older_session_being_touched(conn, tmp_path):
    iid = new_issue(conn, "x")
    _session(conn, iid, SID)
    _session(conn, iid, SID2)
    old = _transcript(tmp_path, SID, ("더 옛 답", "2026-12-30T01:00:00Z"))
    new = _transcript(tmp_path, SID2, ("지난 답", "2026-12-31T01:00:00Z"))
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    seen, _ = call_brief.session_done(conn, iid, None)
    os.utime(old, (3000, 3000))
    assert call_brief.session_done(conn, iid, seen)[1] is None


def test_sheet_tells_the_name_and_what_was_missed(conn):
    iid = new_issue(conn, "가")
    got = call_brief.sheet(conn, iid, lines=[], agents=None, registry=[], name="보미", missed=2)
    assert "너의 이름: 보미" in got and "못 알아들은 말: 2번" in got
    assert "너의 이름" not in _sheet(conn, iid) and "못 알아들은" not in _sheet(conn, iid)
