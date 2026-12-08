"""팀 콘솔 P4 Task 1 — 세션 토큰·세션 상태·기록 거울 표와 칸, 일 종류 plugin_job(이슈 #1159).

빈 표와 기본값 칸뿐이라 개인 모드 동작은 그대로다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tracker
import work

TABLE_COLS = {
    "session_token": {"hash", "work_id", "issue_id", "user_id", "executor_id", "id8",
                      "issued", "expires", "dies_at", "revoked"},
    "session_status": {"sid", "id8", "executor_id", "issue_id", "work_id", "data", "received"},
    "transcript_mirror": {"sid", "executor_id", "end_offset", "data", "gap", "updated"},
    "session_owner": {"id8", "executor_id", "work_id", "at"},       # 머지 전 리뷰 2회차 R2-C1
}
NEW_COLS = (
    ("executor", "hello"), ("executor", "bye_at"), ("executor", "offline_noted"),
    ("issue_session", "keep"),
)


def _cols(conn, table):
    return {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}


def test_tables_exist(tmp_path):
    c = tracker.connect(str(tmp_path / "t.db"))
    for table, want in TABLE_COLS.items():
        assert set(_cols(c, table)) == want, table
    st = _cols(c, "session_token")
    assert st["hash"]["pk"] == 1
    assert st["id8"]["dflt_value"] == "''" and st["dies_at"]["dflt_value"] == "''"
    assert st["revoked"]["dflt_value"] == "0"
    assert _cols(c, "session_status")["sid"]["pk"] == 1
    assert _cols(c, "transcript_mirror")["sid"]["pk"] == 1
    assert _cols(c, "transcript_mirror")["gap"]["dflt_value"] == "0"
    idx = {r["name"] for r in c.execute("PRAGMA index_list(session_token)")}
    assert any(
        [x["name"] for x in c.execute(f"PRAGMA index_info({i})")] == ["id8"] for i in idx)


def test_migrate_adds_columns_to_old_db(tmp_path):
    """네 칸이 없는 옛 DB 에 connect 하면 칸이 붙고 기존 행 값이 그대로다."""
    p = str(tmp_path / "old.db")
    c = tracker.connect(p)
    c.execute("INSERT INTO executor(id, user_id, name, created, last_beat) "
              "VALUES ('e1', 1, '옛 실행기', 'x', 'y')")
    c.execute("INSERT INTO issue(title, created, updated) VALUES ('옛 이슈', 'x', 'x')")
    c.execute("INSERT INTO issue_session(issue_id, tmux, created, bg_id) "
              "VALUES (1, 't', 'x', 'abcd1234')")
    c.commit()
    for table, col in NEW_COLS:
        c.execute(f"ALTER TABLE {table} DROP COLUMN {col}")
    c.commit()
    c.close()
    c = tracker.connect(p)
    for table, col in NEW_COLS:
        assert col in _cols(c, table), f"{table}.{col}"
    e = c.execute("SELECT * FROM executor WHERE id='e1'").fetchone()
    assert (e["name"], e["last_beat"]) == ("옛 실행기", "y")
    assert (e["hello"], e["bye_at"], e["offline_noted"]) == ("", "", "")
    s = c.execute("SELECT * FROM issue_session").fetchone()
    assert (s["bg_id"], s["keep"]) == ("abcd1234", 0)
    tracker.connect(p).close()      # 멱등


def test_plugin_job_kind():
    assert "plugin_job" in work.KINDS and len(work.KINDS) == 14
    assert work.PRIORITY["plugin_job"] == 2


def test_old_db_without_session_owner_gets_the_table(tmp_path):
    """귀속 표가 없는 옛 DB 도 connect 가 표를 만든다(빈 표 — 팀 모드는 이 판 전에 열린 적이 없다, R18)."""
    p = str(tmp_path / "old.db")
    c = tracker.connect(p)
    c.execute("DROP TABLE session_owner")
    c.commit()
    c.close()
    c = tracker.connect(p)
    assert set(_cols(c, "session_owner")) == TABLE_COLS["session_owner"]
    assert _cols(c, "session_owner")["id8"]["pk"] == 1
    assert c.execute("SELECT COUNT(*) FROM session_owner").fetchone()[0] == 0
