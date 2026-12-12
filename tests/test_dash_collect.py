"""dash_collect — 대시보드 집계(창 29개)를 tracker.db 읽기 전용으로 센다(이슈 #2386 판 1)."""
import pytest

import dash_collect
import tracker

NOW = "2026-12-05T12:48:00"


@pytest.fixture
def db(tmp_path):
    p = str(tmp_path / "t.db")
    conn = tracker.connect(p)
    yield conn, p
    conn.close()


def _mr(conn, state, updated, created=None, issue_id=1, repo="watchdog"):
    cur = conn.execute(
        "insert into merge_request(issue_id, branch, state, created, updated, repo) values (?,?,?,?,?,?)",
        (issue_id, "b", state, created or updated, updated, repo))
    return cur.lastrowid


def _prog(conn, mr, **kw):
    cols = {"mr_id": mr, "updated": "2026-12-05T00:00:00"}
    cols.update(kw)
    conn.execute(f"insert into merge_progress({','.join(cols)}) values ({','.join('?' * len(cols))})",
                 list(cols.values()))


def _ev(conn, at, kind, issue_id=None):
    conn.execute("insert into session_event(at, kind, issue_id) values (?,?,?)", (at, kind, issue_id))


def _seed(conn, *sources):
    """출처의 첫 기록을 모든 창보다 앞(11-01)에 심어 창 0 이 「기록 없음」이 되지 않게 한다."""
    old = "2026-11-01T00:00:00"
    if "session" in sources:
        _ev(conn, old, "note")
    if "batch" in sources:
        conn.execute("insert into batch_job(id, key, name, created, updated) values (99,'seed','씨앗','x','x')")
        conn.execute("insert into batch_run(job_id, at, ok) values (99, ?, 1)", (old,))
    if "gate" in sources:
        _prog(conn, 98, gate_start_at=old, gate_where="local")
    if "laptop" in sources:
        conn.execute("insert into merge_stage(mr_id, name, started_at) values (98, 'laptop-run', ?)", (old,))
    if "merge" in sources:
        _mr(conn, "merged", old, issue_id=99)


def _collect(conn, now=NOW):
    conn.commit()
    return dash_collect.collect(conn, now)


def test_windows_29_back_from_now(db):
    conn, _ = db
    r = _collect(conn)
    w = r["windows"]
    assert len(w) == 29 == dash_collect.NW
    assert w[0] == {"i": 0, "s": "2026-12-04T12:48:00", "e": "2026-12-05T12:48:00"}
    assert w[28]["s"] == "2026-11-06T12:48:00"
    assert [x["i"] for x in r["same_windows"]] == [7, 14, 21, 28]
    assert r["same_windows"][0] == {"i": 7, "s": w[7]["s"], "e": w[7]["e"]}


def test_series_none_before_source_start(db):
    conn, _ = db
    _mr(conn, "merged", "2026-12-01T10:00:00")
    _mr(conn, "failed", "2026-12-04T13:00:00")
    r = _collect(conn)
    start = r["source_start"]["merge"]
    assert start == "2026-12-01T10:00:00"
    for key in ("merged", "failed", "tot"):
        assert len(r["series"][key]) == 29
    for i, w in enumerate(r["windows"]):
        for key in ("merged", "failed", "tot"):
            v = r["series"][key][i]
            if w["s"] < start:
                assert v is None
            else:
                assert isinstance(v, int) and v >= 0
    assert r["series"]["merged"][0] == 0 and r["series"]["failed"][0] == 1 and r["series"]["tot"][0] == 1
    # 12-01 10:00 은 창 4 = [11-30 12:48, 12-01 12:48) 안이다 — 기록 시작보다 앞서 시작하는 창이라 이 창도 None
    assert r["series"]["merged"][4] is None
    assert r["series"]["merged"][3] == 0


def test_series_all_none_without_records(db):
    conn, _ = db
    r = _collect(conn)
    assert set(r["source_start"]) == {"merge", "gate", "laptop", "flaky", "session", "batch"}
    assert all(v is None for v in r["source_start"].values())
    for key in ("merged", "failed", "tot", "flaky", "launched", "reports", "closed", "batch_runs", "batch_failed"):
        assert r["series"][key] == [None] * 29
    assert r["queue_items"] == [] and r["last_merge"] is None
    assert r["machine_fail"]["tower"] == [None] * 29


def test_round_matches_previous_launch(db):
    conn, _ = db
    _seed(conn, "session")
    _ev(conn, "2026-12-05T10:00:00", "launch", 7)
    _ev(conn, "2026-12-05T10:20:00", "launch", 8)      # 다른 이슈 — 짝이 되지 않는다
    _ev(conn, "2026-12-05T11:00:00", "auto_launch", 7)
    _ev(conn, "2026-12-05T11:30:00", "report", 7)
    _ev(conn, "2026-12-05T11:40:00", "report", None)   # 이슈 없는 report 는 뺀다
    r = _collect(conn)
    assert r["per_win"]["round"][0] == pytest.approx([30.0])
    assert all(x == [] for x in r["per_win"]["round"][1:])
    assert r["series"]["launched"][0] == 3 and r["series"]["reports"][0] == 2


def test_round_report_in_own_window_and_unpaired_dropped(db):
    conn, _ = db
    _seed(conn, "session")
    _ev(conn, "2026-12-03T09:00:00", "launch", 5)
    _ev(conn, "2026-12-03T09:30:00", "report", 5)       # 창 2 = [12-02 12:48, 12-03 12:48)
    _ev(conn, "2026-12-03T09:30:00", "report", 6)       # 짝 없는 report
    r = _collect(conn)
    assert r["per_win"]["round"][2] == pytest.approx([30.0])
    assert r["per_win"]["round"][0] == []


def test_machine_split(db):
    conn, _ = db
    _seed(conn, "gate", "laptop")
    a = _mr(conn, "merged", "2026-12-05T09:30:00", created="2026-12-05T09:00:00")
    b = _mr(conn, "merged", "2026-12-05T10:30:00", created="2026-12-05T10:00:00")
    _prog(conn, a, gate_where="local", gate_start_at="2026-12-05T09:05:00", gate_end_at="2026-12-05T09:15:00",
          gate_ok=1, finished_at="2026-12-05T09:30:00")
    _prog(conn, b, gate_where="remote", gate_start_at="2026-12-05T10:10:00", gate_end_at="2026-12-05T10:30:00",
          gate_ok=0, finished_at="2026-12-05T10:35:00")
    conn.execute("insert into merge_stage(mr_id, name, started_at, ended_at, result) values (?,?,?,?,?)",
                 (a, "laptop-run", "2026-12-05T09:20:00", "2026-12-05T09:26:00", "done"))
    r = _collect(conn)
    pw = r["per_win"]
    assert pw["m_tower"][0] == pytest.approx([10.0])
    assert pw["m_remote"][0] == pytest.approx([20.0])
    assert pw["m_laptop"][0] == pytest.approx([6.0])
    assert r["machine_fail"]["remote"][0] == 1 and r["machine_fail"]["tower"][0] == 0
    assert r["machine_fail"]["laptop"][0] == 0
    assert r["machine_last"] == {"tower": "2026-12-05T09:15:00", "remote": "2026-12-05T10:30:00",
                                 "laptop": "2026-12-05T09:26:00"}
    # 머지 한 건 시간: 기다림·게이트·전체(분)
    assert sorted(pw["wait"][0]) == pytest.approx([5.0, 10.0])
    assert sorted(pw["total"][0]) == pytest.approx([30.0, 35.0])
    assert sorted(pw["gate"][0]) == pytest.approx([10.0, 20.0])


def test_queue_items_oldest_first(db):
    conn, _ = db
    _mr(conn, "waiting", "2026-12-05T11:30:00", created="2026-12-05T11:30:00", issue_id=2)
    _mr(conn, "waiting", "2026-12-05T10:48:00", created="2026-12-05T10:48:00", issue_id=1)
    _mr(conn, "merged", "2026-12-05T10:00:00", issue_id=3)
    r = _collect(conn)
    items = r["queue_items"]
    assert [x["issue_id"] for x in items] == [1, 2]
    assert items[0]["waited_min"] == pytest.approx(120.0)
    assert items[1]["waited_min"] == pytest.approx(78.0)
    assert r["submission_now"] == 0
    assert r["last_merge"] is None


def test_failed_24h_detail_truncated_and_batch(db):
    conn, _ = db
    _seed(conn, "batch")
    i = _mr(conn, "failed", "2026-12-05T08:00:00")
    conn.execute("update merge_request set detail=? where id=?", ("가" * 300, i))
    conn.execute("insert into batch_job(id, key, name, created, updated) values (1,'k','잡','x','x')")
    conn.execute("insert into batch_run(job_id, at, ok) values (1,'2026-12-05T07:00:00',0)")
    conn.execute("insert into batch_run(job_id, at, ok) values (1,'2026-12-05T08:00:00',1)")
    r = _collect(conn)
    assert len(r["merge_failed_24h"]) == 1 and len(r["merge_failed_24h"][0]["detail"]) == 120
    assert r["batch_failed_24h"][0]["name"] == "잡" and r["batch_failed_24h"][0]["n"] == 1
    assert r["series"]["batch_runs"][0] == 2 and r["series"]["batch_failed"][0] == 1


def test_merge_repo_24h_keys(db):
    conn, _ = db
    a = _mr(conn, "merged", "2026-12-05T09:30:00", created="2026-12-05T09:00:00", repo="edge")
    _prog(conn, a, gate_start_at="2026-12-05T09:05:00", gate_end_at="2026-12-05T09:15:00", gate_ok=1,
          finished_at="2026-12-05T09:30:00")
    r = _collect(conn)
    rp = r["merge_repo_24h"]["edge"]
    assert rp["n"] == 1 and rp["wait_min"] == pytest.approx(5.0) and rp["n_usual"] == 0 and rp["thin"] is True
    assert rp["wait_usual"] is None and rp["first"] == "2026-12-05T09:00:00"


def test_open_ro_is_read_only(db):
    conn, p = db
    conn.commit()
    ro = dash_collect.open_ro(p)
    with pytest.raises(Exception):
        ro.execute("insert into session_event(at, kind) values ('x','y')")
    r = dash_collect.collect(ro, NOW)
    assert len(r["windows"]) == 29
    ro.close()


def test_per_win_values_are_not_rounded(db):
    conn, _ = db
    _ev(conn, "2026-12-05T10:00:00", "launch", 7)
    _ev(conn, "2026-12-05T10:00:20", "report", 7)     # 20초 = 1/3 분 — 반올림하면 0.33
    r = _collect(conn)
    assert r["per_win"]["round"][0][0] == pytest.approx(1 / 3, abs=1e-9)


def test_open_ro_quotes_odd_path(tmp_path):
    d = tmp_path / "a b#c?d"
    d.mkdir()
    p = str(d / "t.db")
    tracker.connect(p).close()
    ro = dash_collect.open_ro(p)
    assert len(dash_collect.collect(ro, NOW)["windows"]) == 29
    ro.close()


def test_failed_jobs_link_to_the_screen_that_holds_them(db):
    """설정 화면 머지 큐 카드로 옮긴 저장소 작업은 그 카드로, 그 밖은 배치 화면으로 잇는다(이슈 #20168). 읽기 전용 연결(행이 튜플)
    로도 같고, 연결의 행 꼴은 되돌린다."""
    import repos
    from test_merge_card_batch import MANI
    conn, p = db
    repos.add(conn, "rk", github="o/rk", base="main")
    conn.execute("INSERT INTO executor_repo(executor_id,repo_key,local_path,trusted,manifest_sha,manifest_ok,manifest_text,"
                 "manifest_error,reported_at) VALUES('local','rk','/없는/자리',1,'abc',1,?,'','2026-11-01T00:00:00')", (MANI,))
    conn.execute("insert into batch_job(id, key, name, repo_key, created, updated) values (1,'repo.rk.cmd','저장소 작업','rk','x','x')")
    conn.execute("insert into batch_job(id, key, name, created, updated) values (2,'k','남의 잡','x','x')")
    for jid in (1, 2):
        conn.execute("insert into batch_run(job_id, at, ok) values (?,'2026-12-05T07:00:00',0)", (jid,))
    conn.commit()
    want = {"저장소 작업": "/settings#merge-rk", "남의 잡": "/batch"}
    assert {r["name"]: r["href"] for r in _collect(conn)["batch_failed_24h"]} == want
    ro = dash_collect.open_ro(p)
    try:
        assert {r["name"]: r["href"] for r in dash_collect.collect(ro, NOW)["batch_failed_24h"]} == want
        assert ro.row_factory is None
    finally:
        ro.close()
