"""팀 콘솔 P1(이슈 #1153) Task 1 — 저장소 등록·실행기 연결·일 표와 project.default_repo 칸."""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import tracker  # noqa: E402


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def test_tables_exist(conn):
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"repo", "executor_repo", "work"} <= names


def test_table_columns(conn):
    def cols(t):
        return [r["name"] for r in conn.execute(f"PRAGMA table_info({t})")]
    assert cols("repo") == [
        "key", "label", "github", "base", "project_id", "manifest_path", "enabled",
        "maint_executor", "merge_executor", "created", "updated", "merge_redirect",
        "team", "home"]   # team 은 이슈 #2294 판 B 2.4 — _MIGRATE_COLS 가 끝에 붙인다
    assert cols("executor_repo") == [
        "executor_id", "repo_key", "local_path", "trusted", "manifest_sha",
        "manifest_ok", "manifest_text", "manifest_error", "reported_at"]
    assert cols("work") == [
        "id", "executor_id", "kind", "payload", "state", "priority", "not_before",
        "lease_until", "issue_id", "requested_by", "result", "created", "updated"]
    idx = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"idx_work_queue", "idx_work_issue"} <= idx


def test_project_default_repo_column(conn):
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(project)")}
    assert "default_repo" in cols


def test_old_db_gains_column(tmp_path):
    # project 표만 있는 옛 DB 에 connect 하면 칸이 붙는다(_migrate)
    p = str(tmp_path / "old.db")
    raw = sqlite3.connect(p)
    raw.execute(
        "CREATE TABLE project (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " key TEXT NOT NULL UNIQUE, name TEXT NOT NULL,"
        " state TEXT NOT NULL DEFAULT 'active', brief TEXT NOT NULL DEFAULT '',"
        " created TEXT NOT NULL, updated TEXT NOT NULL)")
    raw.execute("INSERT INTO project(key, name, created, updated) VALUES ('p1', 'P', 't', 't')")
    raw.commit()
    raw.close()
    c = tracker.connect(p)
    try:
        row = c.execute("SELECT default_repo FROM project WHERE key='p1'").fetchone()
        assert row["default_repo"] == ""
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"repo", "executor_repo", "work"} <= names
    finally:
        c.close()
