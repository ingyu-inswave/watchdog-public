"""머지 큐 당기기(이슈 #2362) — 등록된 자동 차례(approved) 요청 하나를 그 저장소 줄의 다음 차례로 당긴다.

그물의 축: ① 당기지 않은 줄은 FIFO 그대로 ② 당기면 그 저장소 줄 맨 앞, 다른 저장소 줄은 그대로 ③ 나중에 당긴 것이
먼저 당긴 것보다 앞선다 ④ 이미 맨 앞이면 바꾸지 않고 「이미 다음 차례」 ⑤ approved 밖(waiting·running·merged)은 거절
⑥ 보류 행도 「앞」이다(워커가 틱마다 다시 집는다) ⑦ 옛 DB 에 칸 셋이 붙는다 ⑧ 차례를 세는 자리(워커 `_next_after`·`wait_reason`·
`_sum_idle`·`merge_progress._queue_estimate`)가 같은 정렬(`tracker.merge_lane_key`)을 쓴다 ⑨ 재시도(failed→approved)는
당김을 지운다.
"""
import datetime as dt
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import merge_progress  # noqa: E402
import merge_queue  # noqa: E402
import merge_rows  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _req(conn, repo, branch, state="approved", detail="자동 처리 대기"):
    iid = tracker.create(conn, f"이슈 {branch}", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo=repo)
    tracker.merge_req_mark(conn, rid, state, detail)
    return rid


def _order(conn, repo):
    """워커가 집을 차례 그대로 — 맨 앞을 집은 셈 치고(running) 다음을 본다. 끝나면 approved 로 되돌린다."""
    seen = []
    while True:
        r = tracker.merge_req_next(conn, repo=repo)
        if r is None:
            break
        seen.append(r["id"])
        conn.execute("UPDATE merge_request SET state='running' WHERE id=?", (r["id"],))
    for rid in seen:
        conn.execute("UPDATE merge_request SET state='approved' WHERE id=?", (rid,))
    conn.commit()
    return seen


# ── ① FIFO 그대로 · 열쇠 ─────────────────────────────────────────────────────────

def test_lane_key_is_bump_desc_then_id():
    assert tracker.merge_lane_key({"id": 5}) == (0, 5)
    assert tracker.merge_lane_key({"id": 5, "bump": None}) == (0, 5)
    assert tracker.merge_lane_key({"id": 9, "bump": 2}) < tracker.merge_lane_key({"id": 3, "bump": 1})
    assert tracker.merge_lane_key({"id": 3, "bump": 1}) < tracker.merge_lane_key({"id": 1})


def test_no_bump_keeps_fifo(conn):
    e1, e2, e3 = (_req(conn, "edge", f"e{i}") for i in range(1, 4))
    assert _order(conn, "edge") == [e1, e2, e3]


# ── ② 당기기는 그 줄 맨 앞 ───────────────────────────────────────────────────────

def test_bump_moves_to_front_of_its_lane_only(conn):
    e1 = _req(conn, "edge", "e1")
    c1 = _req(conn, "claude", "c1")
    e2 = _req(conn, "edge", "e2")
    c2 = _req(conn, "claude", "c2")
    e3 = _req(conn, "edge", "e3")
    res = tracker.merge_req_bump(conn, e3, "사람")
    assert res["ok"] and not res["already"] and res["state"] == "approved"
    assert [r["id"] for r in res["passed"]] == [e1, e2]
    assert _order(conn, "edge") == [e3, e1, e2]
    assert _order(conn, "claude") == [c1, c2], "다른 저장소 줄은 그대로"
    row = tracker.merge_req(conn, e3)
    assert row["bump"] == 1 and row["bumped_by"] == "사람" and row["bumped_at"]
    assert tracker.merge_req(conn, c2)["bump"] == 0


def test_bump_leaves_updated_alone(conn):
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    conn.execute("UPDATE merge_request SET updated='2026-01-01T00:00:00' WHERE id=?", (e2,))
    conn.commit()
    assert tracker.merge_req_bump(conn, e2, "사람")["ok"]
    assert tracker.merge_req(conn, e2)["updated"] == "2026-01-01T00:00:00"
    assert e1


def test_later_bump_goes_ahead_of_earlier_bump(conn):
    e1, e2, e3, e4 = (_req(conn, "edge", f"e{i}") for i in range(1, 5))
    assert tracker.merge_req_bump(conn, e3, "a")["ok"]
    res = tracker.merge_req_bump(conn, e4, "b")
    assert res["ok"]
    assert [r["id"] for r in res["passed"]] == [e3, e1, e2]
    assert tracker.merge_req(conn, e4)["bump"] == 2
    assert _order(conn, "edge") == [e4, e3, e1, e2]


def test_empty_repo_column_is_the_default_lane(conn):
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    conn.execute("UPDATE merge_request SET repo='' WHERE id=?", (e1,))
    conn.commit()
    res = tracker.merge_req_bump(conn, e2, "사람")
    assert res["ok"] and [r["id"] for r in res["passed"]] == [e1]
    assert _order(conn, "edge") == [e2, e1]


# ── ④ 이미 맨 앞 ─────────────────────────────────────────────────────────────────

def test_already_next_changes_nothing(conn):
    e1 = _req(conn, "edge", "e1")
    _req(conn, "edge", "e2")
    res = tracker.merge_req_bump(conn, e1, "사람")
    assert res == {"ok": True, "already": True, "state": "approved", "passed": []}
    row = tracker.merge_req(conn, e1)
    assert row["bump"] == 0 and row["bumped_by"] == "" and row["bumped_at"] == ""


def test_alone_in_lane_is_already_next(conn):
    _req(conn, "claude", "c1")
    e1 = _req(conn, "edge", "e1")
    res = tracker.merge_req_bump(conn, e1, "사람")
    assert res["already"] and tracker.merge_req(conn, e1)["bump"] == 0


# ── ⑤ approved 밖은 거절 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("state", ["waiting", "running", "merged", "failed", "canceled"])
def test_non_approved_is_refused(conn, state):
    _req(conn, "edge", "e1")
    rid = _req(conn, "edge", "e2", state=state)
    res = tracker.merge_req_bump(conn, rid, "사람")
    assert res["ok"] is False and res["already"] is False and res["state"] == state and res["passed"] == []
    assert tracker.merge_req(conn, rid)["bump"] == 0


def test_missing_request_is_refused(conn):
    res = tracker.merge_req_bump(conn, 9999, "사람")
    assert res == {"ok": False, "already": False, "state": None, "passed": []}


def test_state_changed_between_read_and_write_is_not_bumped(conn, monkeypatch):
    """읽은 뒤 워커가 집으면(running) 조건부 UPDATE 가 0 행 — 당겼다고 말하지 않는다."""
    _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    real = tracker._merge_lane_ahead

    def _then_claim(c, row):
        out = real(c, row)
        c.execute("UPDATE merge_request SET state='running' WHERE id=?", (e2,))
        c.commit()
        return out
    monkeypatch.setattr(tracker, "_merge_lane_ahead", _then_claim)
    res = tracker.merge_req_bump(conn, e2, "사람")
    assert res["ok"] is False and res["state"] == "running"
    assert tracker.merge_req(conn, e2)["bump"] == 0


# ── ⑥ 보류 행도 「앞」이다 ───────────────────────────────────────────────────────
#
# 워커는 보류 행을 패스를 넘어 건너뛰지 않는다 — `merge_req_next` 에 보류 거르기가 없고 `drain` 의 `held` 는 한 패스
# 동안만 산다. 보류(approved) 행은 틱마다 다시 집혀 게이트를 다시 돈다. 그래서 줄 차례에서 보류 행도 앞이다.

def test_held_rows_are_ahead(conn):
    held = _req(conn, "edge", "e1", detail="보류(1/3): 경합")
    e2 = _req(conn, "edge", "e2")
    assert tracker.merge_req_next(conn, "edge")["id"] == held, "당기기 전 워커는 보류 행을 먼저 집는다"
    res = tracker.merge_req_bump(conn, e2, "사람")
    assert res["ok"] and not res["already"], "보류 행이 앞에 있으면 이미 다음 차례가 아니다"
    assert [r["id"] for r in res["passed"]] == [held]
    assert tracker.merge_req(conn, e2)["bump"] == 1
    assert tracker.merge_req_next(conn, "edge")["id"] == e2, "당긴 뒤 워커는 당긴 행을 먼저 집는다"


def test_bump_log_reaches_passed_held_row(conn):
    """지나간 보류 행도 정말 밀렸다 — 그 이슈에도 「밀림」 한 줄이 남는다."""
    held = _req(conn, "edge", "e1", detail="보류(1/3): 경합")
    e2 = _req(conn, "edge", "e2")
    res = merge_queue.bump(e2, "사람")
    assert [p["id"] for p in res["passed"]] == [held]
    hid = tracker.merge_req(conn, held)["issue_id"]
    assert any("밀림" in r["text"] for r in tracker.logs(conn, hid))


def test_held_predicate_is_shared():
    for detail, held in (("", False), ("자동 처리 대기", False), ("사람이 승인", False),
                         ("보류(2/3): 경합", True)):
        r = {"detail": detail}
        assert tracker.merge_req_held(r) is held
        assert merge_queue.is_held(r) is held


# ── ⑦ 옛 DB 이관 ─────────────────────────────────────────────────────────────────

def test_columns_migrate_on_an_old_db(tmp_path):
    old = tmp_path / "old.db"
    raw = sqlite3.connect(old)
    raw.executescript(
        "CREATE TABLE merge_request (id INTEGER PRIMARY KEY AUTOINCREMENT, issue_id INTEGER NOT NULL, "
        "repo TEXT NOT NULL DEFAULT 'edge', branch TEXT NOT NULL, base TEXT NOT NULL DEFAULT 'develop', "
        "green TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'waiting', detail TEXT NOT NULL DEFAULT '', "
        "created TEXT NOT NULL, updated TEXT NOT NULL);"
        "INSERT INTO merge_request(issue_id, branch, green, state, detail, created, updated) "
        "VALUES (7, 'i7-old', '초록', 'approved', '자동 처리 대기', '2026-01-01', '2026-01-01');")
    raw.commit()
    have = {r[1] for r in raw.execute("PRAGMA table_info(merge_request)")}
    assert not {"bump", "bumped_at", "bumped_by"} & have
    raw.close()
    migrated = tracker.connect(str(old))
    try:
        cols = {r["name"] for r in migrated.execute("PRAGMA table_info(merge_request)")}
        assert {"bump", "bumped_at", "bumped_by"} <= cols
        row = migrated.execute("SELECT * FROM merge_request WHERE branch='i7-old'").fetchone()
        assert (row["bump"], row["bumped_at"], row["bumped_by"]) == (0, "", "")
        assert tracker.merge_req_next(migrated)["branch"] == "i7-old"
    finally:
        migrated.close()


# ── ⑧ 차례를 세는 자리 ───────────────────────────────────────────────────────────

def test_worker_next_after_follows_bump(conn):
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    e3 = _req(conn, "edge", "e3")
    _req(conn, "claude", "c1")
    tracker.merge_req_bump(conn, e3, "사람")
    assert merge_worker._next_after(conn, set(), "edge")["id"] == e3
    assert merge_worker._next_after(conn, {e3}, "edge")["id"] == e1
    assert merge_worker._next_after(conn, {e3, e1}, "edge")["id"] == e2


def _r(rid, state, repo, bump=0, detail="자동 처리 대기"):
    return {"id": rid, "issue_id": 1, "repo": repo, "branch": f"b{rid}", "base": "main", "state": state,
            "detail": detail, "green": "초록", "created": "2026-10-16T11:00:00",
            "updated": "2026-10-16T11:53:00", "bump": bump}


def test_wait_reason_counts_in_lane_order():
    now = dt.datetime(2026, 10, 16, 12, 0, 0)
    rows = [_r(10, "approved", "edge"), _r(11, "approved", "edge"), _r(12, "approved", "edge", bump=1),
            _r(13, "approved", "claude")]
    text, _ = merge_queue.wait_reason(rows[2], rows, alive=True, now=now)
    assert text.startswith("다음 차례"), text
    text, _ = merge_queue.wait_reason(rows[0], rows, alive=True, now=now)
    assert text.startswith("앞 차례 1건"), text
    text, _ = merge_queue.wait_reason(rows[1], rows, alive=True, now=now)
    assert text.startswith("앞 차례 2건"), text


def test_wait_reason_without_bump_key_is_fifo():
    """`bump` 칸이 없는 행(옛 꼴 dict)도 FIFO 로 센다."""
    now = dt.datetime(2026, 10, 16, 12, 0, 0)
    rows = [_r(10, "approved", "edge"), _r(11, "approved", "edge")]
    for r in rows:
        r.pop("bump")
    text, _ = merge_queue.wait_reason(rows[1], rows, alive=True, now=now)
    assert text.startswith("앞 차례 1건"), text


def test_lane_names_the_bumped_request_next():
    """줄 행의 「다음」은 줄 차례(`merge_lane_key`)다 — 당긴 행이 먼저(이슈 #2413 — 옛 요약 카드 `_sum_idle` 그물을 옮겼다)."""
    now = dt.datetime(2026, 10, 16, 12, 0, 0)
    rows = [_r(11, "approved", "edge", bump=1), _r(10, "approved", "edge")]
    facts = {"now": now, "rows": rows, "halts": {}, "halt_meta": {}, "repairs": {}, "bands": {}, "normals": {},
             "briefs": {}, "titles": {}, "alive": {"edge": True}, "owned": set(), "deploying": False, "pending": {},
             "marks": {}, "auto": True}
    lane = next(x for x in merge_rows.lane_rows(facts) if x["key"] == "edge")
    assert lane["tail"][0].startswith("다음은 큐 11 · "), lane


def test_queue_estimate_ahead_follows_bump(conn):
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    e3 = _req(conn, "edge", "e3")
    w = _req(conn, "edge", "e4", state="waiting")
    tracker.merge_req_bump(conn, e3, "사람")
    assert merge_progress.band(conn, e3, with_next=False)["ahead_n"] == 0
    b1 = merge_progress.band(conn, e1, with_next=False)
    assert b1["ahead_n"] == 1 and b1["ahead"]["rid"] == e3
    assert merge_progress.band(conn, e2, with_next=False)["ahead_n"] == 2
    assert merge_progress.band(conn, w, with_next=False)["ahead_n"] == 3


def test_wait_reason_counts_held_rows_ahead():
    """보류 행도 워커가 틱마다 다시 집으니 「앞 차례」에 든다."""
    now = dt.datetime(2026, 10, 16, 12, 0, 0)
    rows = [_r(10, "approved", "edge", detail="보류(1/3): 경합"), _r(11, "approved", "edge")]
    text, _ = merge_queue.wait_reason(rows[1], rows, alive=True, now=now)
    assert text.startswith("앞 차례 1건"), text


def test_lane_positions_number_held_rows_in_worker_order():
    rows = [_r(10, "approved", "edge", detail="보류(1/3): 경합"), _r(11, "approved", "edge"),
            _r(12, "approved", "edge", bump=1), _r(13, "waiting", "edge"), _r(14, "approved", "claude")]
    assert merge_queue.lane_positions(rows) == {12: 1, 10: 2, 11: 3, 14: 1}


# ── ⑨ 재시도는 당김을 지운다 ─────────────────────────────────────────────────────

def test_retry_clears_a_stale_bump(conn):
    """당긴 채 실패한 요청을 재시도하면 옛 당김이 없다 — 남으면 재시도한 행이 줄 맨 앞에 끼어든다."""
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    assert tracker.merge_req_bump(conn, e2, "사람")["ok"]
    tracker.merge_req_mark(conn, e2, "failed", "충돌")
    code, _body, loc = merge_queue.handle_retry(e2, {})
    assert code == 200 and loc == "/merge"
    row = tracker.merge_req(conn, e2)
    assert row["state"] == "approved"
    assert (row["bump"], row["bumped_at"], row["bumped_by"]) == (0, "", "")
    assert _order(conn, "edge") == [e1, e2]
