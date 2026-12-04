"""실데이터 대조 스크립트 `bin/sessions-crosscheck`(이슈 #1024 spec 9.2) — 합성 표본으로 판정·읽기 전용을 잰다."""
import importlib.machinery
import importlib.util
import os
import sqlite3

import pytest
from transcript_data import lines, tool_result, tool_use

import config
import tracker
from helpers import needs_personal

# 대조 상대(mangru 색인 `ai_sessions`)는 개인 플러그인이라 관제소 트리 밖이다 — 개인 묶음이 없는 사본은 건너뛴다(4단계 판 A ·
# 이슈 #2294 판 A).
pytestmark = needs_personal("mangru", "ai_sessions.py")

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SID = "abcdef12-1111-4222-8333-444444444444"
T_OPEN = "2026-10-12T00:00:00.000Z"          # KST 09:00:00
T_CLOSE = "2026-10-12T01:40:35.900Z"         # 100분 35.9초 뒤 — 초는 버린다(조립의 `_mins` 와 같은 내림)


def _mod():
    p = os.path.join(HERE, "bin", "sessions-crosscheck")
    spec = importlib.util.spec_from_loader(
        "sessions_crosscheck", importlib.machinery.SourceFileLoader("sessions_crosscheck", p))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def world(tmp_path, monkeypatch):
    """이슈 하나·회차 하나(질문 카드 1장, 되물음)·mangru 행(본 세션 + 하위 둘)."""
    monkeypatch.setattr(config, "MERGE_REPOS", {})          # 끝난 회차의 git 인계 기록 조회를 끊는다
    db = str(tmp_path / "tracker.db")
    c = tracker.connect(db)
    iid = tracker.create(c, "대조", size="M")
    c.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin, attached_at)"
              " VALUES (?,?,?,?,?,?,?)", (iid, f"i{iid}", SID, "2026-10-12T08:59:00", SID[:8], "launch", ""))
    c.commit()
    c.close()
    d = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-x")
    os.makedirs(d, exist_ok=True)
    rej = tool_result("toolu_q", "The user wants to clarify these questions", ts=T_CLOSE)
    rej["message"]["content"][0]["is_error"] = True
    with open(os.path.join(d, f"{SID}.jsonl"), "w", encoding="utf-8") as f:
        f.write(lines([tool_use("AskUserQuestion", "toolu_q", {"questions": []}, ts=T_OPEN), rej]))
    agmon = str(tmp_path / "agmon.db")
    a = sqlite3.connect(agmon)
    a.execute("CREATE TABLE sessions(session_id TEXT, agent_type TEXT, is_subagent INT, source_file TEXT,"
              " input_tokens INT, output_tokens INT, cache_creation_tokens INT, cache_read_tokens INT,"
              " estimated_cost_usd REAL, updated_at TEXT)")
    a.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?)",
              (SID, "claude-code", 0, f"/p/{SID}.jsonl", 1, 1, 1, 1, 5.755, ""))
    for k, usd in enumerate((10.02, 11.03)):
        a.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (f"sub{k}", "claude-code", 1, f"/p/{SID}/subagents/a{k}.jsonl", 1, 1, 1, 1, usd, ""))
    a.commit()
    a.close()
    return db, agmon, iid


def _cases(iid, card="100분 35초(되물음) · 합 100분 35초"):
    return [{"kind": "cards", "iid": iid, "round": 1, "want": card},
            {"kind": "card_times", "iid": iid, "round": 1, "want": "09:00:00 열림 → 10:40:35 되물음"},
            {"kind": "rounds", "iid": iid, "want": "1회차 · 마지막 회차 1세대"},
            {"kind": "cost", "iid": iid, "gen": 1, "want": "본 세션 $5.76 · 하위 에이전트 2개 $21.05"},
            {"kind": "assemble", "iid": iid}]


def test_matching_values_pass(world):
    db, agmon, iid = world
    m = _mod()
    conn = m.open_ro(db)
    try:
        res = m.check(conn, agmon, _cases(iid))
    finally:
        conn.close()
    assert [ok for ok, _ in res] == [True] * 5, [line for _, line in res]
    assert res[0][1].startswith("PASS ")


def test_one_second_off_fails_and_exits_1(world, capsys):
    db, agmon, iid = world
    m = _mod()
    off = _cases(iid, card="100분 36초(되물음) · 합 100분 36초")
    rc = m.main(["--tracker", db, "--agmon", agmon], cases=off)
    out = capsys.readouterr().out.splitlines()
    assert rc == 1
    assert out[0].startswith("FAIL ") and "기대 100분 36초" in out[0] and "실제 100분 35초" in out[0]
    assert out[-1] == "통과 4/5"
    assert m.main(["--tracker", db, "--agmon", agmon], cases=_cases(iid)) == 0


def test_tracker_connection_is_read_only(world):
    db, _agmon, _iid = world
    m = _mod()
    conn = m.open_ro(db)
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("INSERT INTO issue_session (issue_id, tmux, created) VALUES (1, 'x', 'y')")
    finally:
        conn.close()


def test_missing_round_is_fail_not_crash(world):
    db, agmon, iid = world
    m = _mod()
    conn = m.open_ro(db)
    try:
        (ok, line), = m.check(conn, agmon, [{"kind": "cards", "iid": iid, "round": 9, "want": "x"}])
    finally:
        conn.close()
    assert ok is False and line.startswith("FAIL ")
