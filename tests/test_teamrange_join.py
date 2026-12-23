"""번호대 합류 판정(이슈 #2294 판 C 작업 1, spec 3.1) — `teamrange` 의 reserve·check_join·is_team_id.

시험 DB 는 루트 conftest 가 시험마다 임시로 돌린 `tracker.DB_PATH` 다(`tracker.connect()` 만 부르면 된다)."""
import ast
import json
import pathlib

import pytest

import migrate
import sitecfg
import teamrange
import tracker
from team_fixture import RANGES

# 부록: 작성자 DB 의 일곱 표 최대 번호(합류 전 실제 모양)
AUTHOR_MAX = {"issue": 2298, "issue_log": 32530, "issue_decision": 2955, "issue_report": 2210,
              "issue_file": 158, "human_todo": 114, "issue_commit": 10091}


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _next(conn, table):
    r = conn.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone()
    return (r[0] if r else 0) + 1


def _put(conn, table, rid):
    """표마다 NOT NULL 칸이 다르다 — 날 SQL 로 최소 행을 한 줄 넣는다(트리거가 아직 없는 합류 전 DB)."""
    now = "2026-12-05T00:00:00"
    sql = {
        "issue": ("INSERT INTO issue(id, title, created, updated) VALUES(?, 't', ?, ?)", (rid, now, now)),
        "issue_log": ("INSERT INTO issue_log(id, issue_id, at, text) VALUES(?, 1, ?, 't')", (rid, now)),
        "issue_decision": ("INSERT INTO issue_decision(id, issue_id, seq, title, created) VALUES(?, 1, 1, 't', ?)",
                           (rid, now)),
        "issue_report": ("INSERT INTO issue_report(id, issue_id, title, bytes, created) VALUES(?, 1, 't', 0, ?)",
                         (rid, now)),
        "issue_file": ("INSERT INTO issue_file(id, issue_id, name, bytes, created) VALUES(?, 1, 'n', 0, ?)",
                       (rid, now)),
        "human_todo": ("INSERT INTO human_todo(id, issue_id, report_id, label, text, created)"
                       " VALUES(?, 1, 1, 'l', 't', ?)", (rid, now)),
        "issue_commit": ("INSERT INTO issue_commit(id, issue_id, sha, subject, at, recorded)"
                         " VALUES(?, 1, ?, 's', ?, ?)", (rid, f"{rid:040x}", now, now)),
    }[table]
    conn.execute(*sql)


def test_tables_and_key():
    assert teamrange.TABLES == tuple(teamrange.CEILINGS) and len(teamrange.TABLES) == 7
    assert teamrange.RANGES_KEY == "team.ranges"
    assert teamrange.personal_first("issue") == migrate.PERSONAL_FIRST_ID == 20_001


def test_reserve_lifts_all_seven_and_is_idempotent(conn):
    got = teamrange.reserve(conn)
    assert got == {t: c + 1 for t, c in teamrange.CEILINGS.items()}
    assert got["issue_report"] == 2_000_001
    assert {t: _next(conn, t) for t in teamrange.TABLES} == got
    assert teamrange.reserve(conn) == got
    assert {t: _next(conn, t) for t in teamrange.TABLES} == got


def test_reserve_on_authorlike_db(conn):
    for table, top in AUTHOR_MAX.items():
        _put(conn, table, top)
    conn.commit()
    assert {t: _next(conn, t) for t in AUTHOR_MAX} == {t: m + 1 for t, m in AUTHOR_MAX.items()}
    got = teamrange.reserve(conn)
    assert got == {t: c + 1 for t, c in teamrange.CEILINGS.items()}
    assert got["issue"] == migrate.PERSONAL_FIRST_ID
    assert {t: _next(conn, t) for t in teamrange.TABLES} == got


def test_reserve_commit_false_leaves_the_transaction_to_the_caller(conn):
    teamrange.reserve(conn, commit=False)
    assert conn.in_transaction
    conn.rollback()
    assert _next(conn, "issue") == 1


@pytest.fixture
def issue_start(tmp_path, monkeypatch):
    """사이트 설정 한 줄 `[instance] issue_start = <글>` 을 깔고 캐시를 비운다."""
    def put(raw):
        p = tmp_path / "site.toml"
        p.write_text(f"[instance]\nissue_start = {raw}\n", encoding="utf-8")
        monkeypatch.setenv("WATCHDOG_SITE", str(p))
        sitecfg.reset_for_tests()
    return put


def test_reserve_follows_the_site_issue_start(conn, issue_start):
    """시험 관제소의 이슈 번호는 40001 부터다(이슈 #20637) — 나머지 여섯 표는 그대로다."""
    issue_start("40001")
    got = teamrange.reserve(conn)
    assert got == {**{t: c + 1 for t, c in teamrange.CEILINGS.items()}, "issue": 40_001}
    assert tracker.create(conn, "첫 이슈", size="S") == 40_001
    assert teamrange.reserve(conn)["issue"] == 40_002                  # 다시 깔아도 내려가지 않는다
    assert teamrange.check_join(conn, RANGES) == []


def test_issue_start_accepts_the_floor(conn, issue_start):
    issue_start("20001")
    assert teamrange.reserve(conn)["issue"] == 20_001


@pytest.mark.parametrize("raw", ["20000", "1", "0", "-5", "true", '"40001"', '""', "40001.0", "[40001]"])
def test_issue_start_below_the_personal_range_is_refused_before_any_write(conn, issue_start, raw):
    issue_start(raw)
    with pytest.raises(ValueError) as e:
        teamrange.reserve(conn)
    msg = str(e.value)
    assert "[instance] issue_start" in msg and "20001 이상의 정수" in msg and sitecfg.site_path() in msg
    assert "\n" not in msg
    assert not conn.in_transaction and {_next(conn, t) for t in teamrange.TABLES} == {1}


def test_check_join_names_table_and_ids(conn):
    _put(conn, "issue", 150)
    conn.commit()
    lines = teamrange.check_join(conn, RANGES)
    assert "issue 에 서버 번호대(101~20000) 안의 로컬 행 1개(가장 작은 번호 150)" in lines
    assert any(l.startswith("issue 다음 번호 ") and "reserve 를 먼저" in l for l in lines)
    # reserve 뒤에는 번호가 상한 위로 올라가지만 150 번 행은 여전히 번호대 안이다
    teamrange.reserve(conn)
    assert teamrange.check_join(conn, RANGES) == [
        "issue 에 서버 번호대(101~20000) 안의 로컬 행 1개(가장 작은 번호 150)"]
    conn.execute("DELETE FROM issue WHERE id=150")
    conn.commit()
    assert teamrange.check_join(conn, RANGES) == []


def test_check_join_clean_db_needs_reserve(conn):
    assert len(teamrange.check_join(conn, RANGES)) == 7          # 표마다 「reserve 를 먼저」
    teamrange.reserve(conn)
    assert teamrange.check_join(conn, RANGES) == []


def test_check_join_rejects_ceiling_mismatch(conn):
    teamrange.reserve(conn)
    bad = {**RANGES, "issue": [101, 30_000]}
    lines = teamrange.check_join(conn, bad)
    assert len(lines) == 1 and "issue" in lines[0] and "30000" in lines[0] and "20000" in lines[0]


def test_is_team_id_false_until_joined(conn):
    assert teamrange.joined(conn) is False and teamrange.ranges_of(conn) is None
    assert teamrange.is_team_id(conn, "issue", 150) is False
    tracker.setting_set(conn, teamrange.RANGES_KEY, json.dumps(RANGES))
    assert teamrange.joined(conn) is True
    assert teamrange.ranges_of(conn)["issue"] == (101, 20_000)
    assert teamrange.is_team_id(conn, "issue", 150) is True
    assert teamrange.is_team_id(conn, "issue", 20_000) is True
    assert teamrange.is_team_id(conn, "issue", 100) is False
    assert teamrange.is_team_id(conn, "issue", 20_001) is False
    assert teamrange.is_team_id(conn, "nope", 150) is False


@pytest.mark.parametrize("raw", ["", "{", "[]", '{"issue": [1]}', '{"nope": [1, 2]}', '{"issue": [true, 2]}'])
def test_broken_ranges_setting_is_not_joined(conn, raw):
    tracker.setting_set(conn, teamrange.RANGES_KEY, raw)
    assert teamrange.joined(conn) is False and teamrange.is_team_id(conn, "issue", 150) is False


def test_no_setting_table_is_not_joined():
    import sqlite3
    c = sqlite3.connect(":memory:")
    assert teamrange.joined(c) is False and teamrange.is_team_id(c, "issue", 150) is False


def test_in_range_is_pure():
    assert teamrange.in_range(RANGES, "issue", 101) and teamrange.in_range(RANGES, "issue", 20_000)
    assert not teamrange.in_range(RANGES, "issue", 100) and not teamrange.in_range(RANGES, "issue", 20_001)
    assert not teamrange.in_range(None, "issue", 150) and not teamrange.in_range(RANGES, "issue", True)
    assert not teamrange.in_range(RANGES, "issue", "150")


def test_teamrange_has_no_top_level_project_imports():
    """맨 위 import 는 표준 라이브러리뿐 — 서버가 싣는 모듈이라 `tracker`(`reserve`)와 `sitecfg`(`issue_start`)는 함수 안에서만 싣는다."""
    path = pathlib.Path(teamrange.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    tops = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            tops.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            tops.add(node.module.split(".")[0])
    stdlib = set(__import__("sys").stdlib_module_names)
    assert tops <= stdlib, sorted(tops - stdlib)
    inner = [n for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef) for n in ast.walk(fn)
             if isinstance(n, ast.Import)]
    assert [a.name for n in inner for a in n.names] == ["sitecfg", "tracker"]
