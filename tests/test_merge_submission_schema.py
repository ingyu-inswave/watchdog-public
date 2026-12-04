"""팀 콘솔 P5 Task 1 — merge_submission 표, merge_request·executor 새 칸, sub_* 헬퍼(이슈 #1161).

표와 빈 칸만 생긴다. 개인 모드는 표를 만들되 행을 넣지 않는다.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tracker

SUBMISSION_COLS = {
    "id", "repo", "base", "requested_by", "executor", "trigger", "head_sha", "src_origin_sha",
    "commits", "requests", "bundle", "m_sha", "regate_count", "gated_at", "held_by", "reserved",
    "landed_sha", "work_id", "state", "detail", "created", "updated",
    "hold_at", "gate_work", "uncertain",            # 계획 판이 더한 셋(보류 시각·같은 M 의 먼저 닿은 결과·확인 불가)
}
NEW_COLS = (
    ("merge_request", "requested_by"), ("merge_request", "submission"),
    ("executor", "slots"), ("executor", "slots_at"),
)


def _cols(conn, table):
    return {r["name"]: r for r in conn.execute(f"PRAGMA table_info({table})")}


def _ins(c, **kw):
    args = dict(repo="edge", base="develop", requested_by=1, executor="e1", trigger="manual",
                head_sha="a" * 40, src_origin_sha="b" * 40, commits=2, requests=[3, 5],
                bundle="s1.bundle", state="waiting")
    args.update(kw)
    return tracker.sub_insert(c, **args)


def test_merge_submission_table_columns(tmp_path):
    c = tracker.connect(str(tmp_path / "t.db"))
    cols = _cols(c, "merge_submission")
    assert set(cols) == SUBMISSION_COLS
    assert cols["id"]["pk"] == 1
    assert cols["regate_count"]["dflt_value"] == "0" and cols["reserved"]["dflt_value"] == "0"
    assert cols["state"]["dflt_value"] == "'waiting'"
    assert c.execute("SELECT COUNT(*) FROM merge_submission").fetchone()[0] == 0   # 개인 모드: 빈 표
    ex = _cols(c, "executor")
    assert ex["slots"]["dflt_value"] == "'[]'" and ex["slots_at"]["type"] == "TEXT"
    assert _cols(c, "merge_request")["requested_by"]["type"] == "INTEGER"
    assert _cols(c, "merge_request")["submission"]["type"] == "INTEGER"


def test_merge_request_new_columns_nullable(tmp_path):
    """네 칸이 없는 옛 DB 에 connect 하면 칸이 붙고, 옛 행이 그대로 읽힌다."""
    p = str(tmp_path / "old.db")
    c = tracker.connect(p)
    c.execute("INSERT INTO merge_request(issue_id,branch,created,updated) VALUES(7,'feat/x','x','x')")
    c.execute("INSERT INTO executor(id, user_id, name, created, last_beat) "
              "VALUES ('e1', 1, '옛 실행기', 'x', 'y')")
    c.commit()
    for table, col in NEW_COLS:
        c.execute(f"ALTER TABLE {table} DROP COLUMN {col}")
    c.execute("DROP TABLE merge_submission")
    c.commit()
    c.close()
    c = tracker.connect(p)
    for table, col in NEW_COLS:
        assert col in _cols(c, table), f"{table}.{col}"
    assert set(_cols(c, "merge_submission")) == SUBMISSION_COLS
    r = c.execute("SELECT * FROM merge_request WHERE issue_id=7").fetchone()
    assert (r["branch"], r["requested_by"], r["submission"]) == ("feat/x", None, None)
    e = c.execute("SELECT * FROM executor WHERE id='e1'").fetchone()
    assert (e["name"], e["slots"], e["slots_at"]) == ("옛 실행기", "[]", None)
    tracker.connect(p).close()      # 멱등


def test_sub_open_one_per_executor_repo(tmp_path):
    """열린 제출이 둘이어도 조회는 가장 먼저 것을 준다(하나 규칙은 Task 4 가 지킨다). 닫힌 것·남의 것은 안 준다."""
    c = tracker.connect(str(tmp_path / "t.db"))
    assert tracker.sub_open(c, "e1", "edge") is None
    done = _ins(c, state="landed")
    first = _ins(c, state="approved")
    second = _ins(c)
    other_exec = _ins(c, executor="e2")
    other_repo = _ins(c, repo="claude")
    got = tracker.sub_open(c, "e1", "edge")
    assert got["id"] == first and got["id"] not in (done, second)
    assert tracker.sub_open(c, "e2", "edge")["id"] == other_exec
    assert tracker.sub_open(c, "e1", "claude")["id"] == other_repo
    tracker.sub_set(c, first, state="running")
    assert tracker.sub_open(c, "e1", "edge")["id"] == first
    tracker.sub_set(c, first, state="failed")
    assert tracker.sub_open(c, "e1", "edge")["id"] == second


def test_requests_roundtrip_json(tmp_path):
    c = tracker.connect(str(tmp_path / "t.db"))
    sid = _ins(c, requests=[3, 5])
    row = tracker.sub_get(c, sid)
    assert isinstance(row["requests"], str) and json.loads(row["requests"]) == [3, 5]
    tracker.sub_set(c, sid, requests=[3, 5, 8])
    assert json.loads(tracker.sub_get(c, sid)["requests"]) == [3, 5, 8]
    assert json.loads(tracker.sub_get(c, _ins(c, requests=[]))["requests"]) == []


def test_sub_insert_defaults_and_get(tmp_path):
    c = tracker.connect(str(tmp_path / "t.db"))
    sid = _ins(c)
    r = tracker.sub_get(c, sid)
    assert (r["repo"], r["base"], r["requested_by"], r["executor"], r["trigger"]) == (
        "edge", "develop", 1, "e1", "manual")
    assert (r["head_sha"], r["src_origin_sha"], r["commits"], r["bundle"], r["state"]) == (
        "a" * 40, "b" * 40, 2, "s1.bundle", "waiting")
    assert (r["regate_count"], r["reserved"], r["m_sha"], r["work_id"], r["held_by"]) == (0, 0, None, None, None)
    assert r["created"] and r["created"] == r["updated"]
    assert tracker.sub_get(c, 999) is None


def test_sub_set_updates_and_touches_updated(tmp_path):
    c = tracker.connect(str(tmp_path / "t.db"))
    sid = _ins(c)
    c.execute("UPDATE merge_submission SET updated='2000-01-01T00:00:00' WHERE id=?", (sid,))
    c.commit()
    tracker.sub_set(c, sid, state="approved", m_sha="c" * 40, regate_count=1, detail="승인")
    r = tracker.sub_get(c, sid)
    assert (r["state"], r["m_sha"], r["regate_count"], r["detail"]) == ("approved", "c" * 40, 1, "승인")
    assert r["updated"] > "2000-01-01T00:00:00"
    with pytest.raises(ValueError):
        tracker.sub_set(c, sid, no_such_col=1)
    with pytest.raises(ValueError):
        tracker.sub_set(c, sid, id=99)


def test_sub_list_filters(tmp_path):
    c = tracker.connect(str(tmp_path / "t.db"))
    a = _ins(c, state="waiting")
    b = _ins(c, state="landed")
    d = _ins(c, repo="claude", state="waiting")
    assert [r["id"] for r in tracker.sub_list(c)] == [a, b, d]
    assert [r["id"] for r in tracker.sub_list(c, repo="edge")] == [a, b]
    assert [r["id"] for r in tracker.sub_list(c, states=("waiting",))] == [a, d]
    assert [r["id"] for r in tracker.sub_list(c, repo="edge", states=["landed", "failed"])] == [b]
    assert tracker.sub_list(c, states=()) == []
