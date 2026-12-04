"""#703 — 새 컬럼 셋이 신규 DB 와 기존 DB 양쪽에 선다."""
import sqlite3

import tracker


def _cols(conn, table):
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def test_new_db_has_columns(conn):
    """conftest 가 준 새 DB(SCHEMA 로 만든 것)에 셋이 다 있다."""
    assert "end_kind" in _cols(conn, "issue")
    assert "verdict" in _cols(conn, "issue_report")
    assert "proposed" in _cols(conn, "issue_dep")


def test_migration_adds_columns_to_old_db(tmp_path):
    """컬럼이 없던 옛 DB 를 connect 가 마이그레이션한다.

    SCHEMA(CREATE TABLE) 만 고치고 _MIGRATE_COLS 를 빼먹으면 이 테스트만
    RED 다 — 새 DB 를 쓰는 다른 테스트는 전부 초록이라 라이브 DB 에서만 터진다.
    """
    db = tmp_path / "old.db"
    raw = sqlite3.connect(db)
    # due·source 는 #703 컬럼이 아니다 — SCHEMA 의 idx_issue_due·idx_issue_source
    # 가 issue 표에 이 둘을 요구해서(브리핑 원안엔 없었다, 실측 RED 로 발견:
    # 없으면 executescript 자체가 `no such column: due` 로 죽어 end_kind
    # assertion 에 닿지도 못한다), 그물이 실제로 노는 것만 최소로 채운다.
    raw.executescript(
        "CREATE TABLE issue (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',"
        " state TEXT NOT NULL DEFAULT 'open', prio TEXT NOT NULL DEFAULT 'normal',"
        " tags TEXT NOT NULL DEFAULT '', due TEXT,"
        " source TEXT NOT NULL DEFAULT '',"
        " created TEXT NOT NULL, updated TEXT NOT NULL);"
        "CREATE TABLE issue_report (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " issue_id INTEGER NOT NULL, title TEXT NOT NULL,"
        " bytes INTEGER NOT NULL, created TEXT NOT NULL);"
        "CREATE TABLE issue_dep (issue_id INTEGER NOT NULL, dep_id INTEGER NOT NULL,"
        " created TEXT NOT NULL, PRIMARY KEY (issue_id, dep_id));")
    raw.commit()
    raw.close()
    old = tracker.DB_PATH
    tracker.DB_PATH = str(db)
    try:
        conn = tracker.connect()
        assert "end_kind" in _cols(conn, "issue")
        assert "verdict" in _cols(conn, "issue_report")
        assert "proposed" in _cols(conn, "issue_dep")
        conn.close()
    finally:
        tracker.DB_PATH = old
