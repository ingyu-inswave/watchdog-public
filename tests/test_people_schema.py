"""팀 콘솔 P3 Task 2 — 사람·실행기·로그인 표와 사람 칸(이슈 #1157).

개인 모드의 DB 에도 표와 씨앗이 생기지만 아무도 읽지 않는다 — 화면·응답은 그대로다.
"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import tracker
import work

NEW_TABLES = ("user", "login_session", "executor", "notification_read", "user_setting")
NEW_COLS = (
    ("issue", "owner_user"), ("issue", "created_by"),
    ("issue_decision", "answered_user"), ("issue_log", "src_user"),
    ("issue_session", "user_id"), ("issue_session", "executor_id"),
    ("notification", "user_id"),
)


def _cols(conn, table):
    return {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}


def _db(tmp_path):
    return str(tmp_path / "t.db")


def test_five_tables_exist(tmp_path):
    c = tracker.connect(_db(tmp_path))
    names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(NEW_TABLES) <= names


def test_seven_columns_exist(tmp_path):
    c = tracker.connect(_db(tmp_path))
    for table, col in NEW_COLS:
        assert col in _cols(c, table), f"{table}.{col}"
    # executor_id 만 TEXT NOT NULL DEFAULT '' — 나머지 여섯은 NULL 허용 INTEGER.
    ex = _cols(c, "issue_session")["executor_id"]
    assert ex["type"] == "TEXT" and ex["notnull"] == 1 and ex["dflt_value"] == "''"
    for table, col in NEW_COLS:
        if col == "executor_id":
            continue
        info = _cols(c, table)[col]
        assert info["type"] == "INTEGER" and info["notnull"] == 0, f"{table}.{col}"


def test_old_db_gets_columns_and_old_rows_are_null(tmp_path):
    """사람 칸이 없는 옛 DB 에 connect 하면 칸이 붙고 기존 행의 값은 NULL 이다.

    옛 DB 는 새 DB 에서 사람 표와 사람 칸을 떼어 만든다(스키마 전체를 시험 안에 베끼지 않는다)."""
    p = _db(tmp_path)
    c = tracker.connect(p)
    c.execute("INSERT INTO issue(title, created, updated) VALUES ('옛 행', 'x', 'x')")
    c.commit()
    for table, col in NEW_COLS:
        c.execute(f"ALTER TABLE {table} DROP COLUMN {col}")
    for t in NEW_TABLES:
        c.execute(f"DROP TABLE {t}")
    c.commit()
    c.close()
    raw = sqlite3.connect(p)
    assert "owner_user" not in {r[1] for r in raw.execute("PRAGMA table_info(issue)")}
    raw.close()
    c = tracker.connect(p)
    row = c.execute("SELECT owner_user, created_by FROM issue WHERE title='옛 행'").fetchone()
    assert row["owner_user"] is None and row["created_by"] is None
    for table, col in NEW_COLS:
        assert col in _cols(c, table), f"{table}.{col}"
    assert c.execute("SELECT COUNT(*) FROM user").fetchone()[0] == 2


def test_seed_runs_twice_without_growing(tmp_path):
    p = _db(tmp_path)
    tracker.connect(p).close()
    c = tracker.connect(p)
    assert c.execute("SELECT COUNT(*) FROM user").fetchone()[0] == 2
    assert c.execute("SELECT COUNT(*) FROM executor").fetchone()[0] == 1
    tracker._seed_people(c)
    assert c.execute("SELECT COUNT(*) FROM user").fetchone()[0] == 2
    assert c.execute("SELECT COUNT(*) FROM executor").fetchone()[0] == 1


def test_personal_seed_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    c = tracker.connect(_db(tmp_path))
    me = c.execute("SELECT * FROM user WHERE kind='person'").fetchone()
    assert me["name"] == "나" and me["role"] == "admin" and me["disabled"] == 0
    cl = c.execute("SELECT * FROM user WHERE kind='claude'").fetchone()
    assert cl["name"] == "클로드" and cl["role"] == "member"
    ex = c.execute("SELECT * FROM executor").fetchone()
    assert ex["id"] == "local" and ex["user_id"] == me["id"] and ex["token_hash"] == ""


def test_team_seed_disables_personal_person(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    c = tracker.connect(_db(tmp_path))
    me = c.execute("SELECT * FROM user WHERE kind='person'").fetchone()
    assert me["role"] == "admin" and me["disabled"] == 1
    assert c.execute("SELECT COUNT(*) FROM user").fetchone()[0] == 2
    assert c.execute("SELECT COUNT(*) FROM executor").fetchone()[0] == 1


def test_seed_skipped_when_a_person_row_exists(tmp_path):
    """사람 행이 하나라도 있으면 씨앗은 아무것도 넣지 않는다."""
    p = _db(tmp_path)
    c = tracker.connect(p)
    c.execute("DELETE FROM executor")
    c.execute("DELETE FROM user")
    c.execute("INSERT INTO user(kind, name, role, created) VALUES ('person','다른이','member','x')")
    c.commit()
    c.close()
    c = tracker.connect(p)
    assert [r["name"] for r in c.execute("SELECT name FROM user")] == ["다른이"]
    assert c.execute("SELECT COUNT(*) FROM executor").fetchone()[0] == 0


def test_settled_connect_does_not_write(tmp_path):
    """씨앗이 끝난 DB 의 connect 는 읽기 전용이다 — 쓰기 트랜잭션을 쥔 쪽과 부딪히지 않는다."""
    p = _db(tmp_path)
    tracker.connect(p).close()
    holder = sqlite3.connect(p)
    holder.execute("BEGIN IMMEDIATE")
    try:
        tracker.connect(p).close()
    finally:
        holder.rollback()
        holder.close()


def test_github_login_and_id_unique(tmp_path):
    c = tracker.connect(_db(tmp_path))
    c.execute("INSERT INTO user(kind, github_login, github_id, created) VALUES ('person','a',1,'x')")
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO user(kind, github_login, github_id, created) VALUES ('person','a',2,'x')")
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO user(kind, github_login, github_id, created) VALUES ('person','b',1,'x')")
    # 빈 login · NULL id 는 여럿 가능(씨앗 두 행이 이미 그렇다).
    c.execute("INSERT INTO user(kind, created) VALUES ('person','x')")


def test_local_executor_constant_matches_work():
    assert tracker.LOCAL_EXECUTOR == work.LOCAL_EXECUTOR == "local"
