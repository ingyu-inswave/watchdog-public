"""원장에서 같은 PC 에 겹쳐 돈 구간(`lineshadow`, `bin/line-shadow`, 이슈 #20701)."""
import os
import subprocess
import sys

import pytest

import lineshadow
import pcs
import tracker

NOW = 1_765_335_600.0
WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(WD, "bin", "line-shadow")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _begin(conn, caller="session", *, kind="claude-test", now=NOW):
    return pcs.run_begin(conn, repo="demo", kind=kind, caller=caller, label="t", sha="a" * 40, issue_id=None, now=now)


def _cli(home, *args):
    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True,
                          env={**os.environ, "WATCHDOG_HOME": str(home)})


def _ran(conn, pc, start, minutes, *, kind="claude-test", state="done"):
    rid = _begin(conn, kind=kind, now=NOW + start * 60)
    assert pcs.run_update(conn, rid, now=NOW + start * 60, pc=pc, state="running")
    if state == "done":
        assert pcs.run_update(conn, rid, now=NOW + (start + minutes) * 60, state="done", rc=0)
    return rid


def _pairs(conn, *, now=NOW + 3600, since=""):
    rows, here = lineshadow.ledger_rows(conn)
    return lineshadow.overlaps(rows, here, now, since)


def test_overlap_counts_two_runs_on_one_pc(conn):
    a = _ran(conn, "lg", 0, 10)
    b = _ran(conn, "lg", 6, 10, kind="live")
    _ran(conn, "x1", 0, 30)                                     # 다른 PC 는 겹침이 아니다
    got = _pairs(conn)
    assert [(pc, x["id"], y["id"], secs) for pc, x, y, secs in got] == [("lg", a, b, 240)]
    out = lineshadow.overlap_lines(got)
    assert out == ["lg 1건", f"  #{a} claude-test · #{b} live · 4분"]


def test_back_to_back_is_not_overlap(conn):
    _ran(conn, "lg", 0, 10)
    _ran(conn, "lg", 10, 10)
    assert _pairs(conn) == []
    assert lineshadow.overlap_lines([]) == ["겹쳐 돈 실행이 없다"]


def test_run_without_a_pc_counts_as_this_machine(conn):
    conn.execute("INSERT INTO pc(name, ssh, created, updated) VALUES ('tower', 'local', '', '')")
    conn.commit()
    a = _ran(conn, "", 0, 10)
    b = _ran(conn, "tower", 5, 10)
    assert [(pc, x["id"], y["id"], secs) for pc, x, y, secs in _pairs(conn)] == [("tower", a, b, 300)]


def test_a_running_row_reaches_now_and_a_dead_one_only_its_last_beat(conn):
    a = _ran(conn, "lg", 0, 0, state="running")                 # 마지막 소식이 0분 — 죽은 실행
    b = _ran(conn, "lg", 5, 0, state="running")
    assert _pairs(conn, now=NOW + 3600) == []
    assert pcs.run_update(conn, a, now=NOW + 3600)              # 소식이 이어지면 지금까지 돈 것이다
    assert pcs.run_update(conn, b, now=NOW + 3600)
    assert [secs for *_rest, secs in _pairs(conn, now=NOW + 3600)] == [3300]


def test_overlap_since_leaves_out_earlier_days(conn):
    _ran(conn, "lg", 0, 10)
    _ran(conn, "lg", 1, 10)
    day = pcs._stamp(NOW + 60)[:10]
    assert len(_pairs(conn, since=day)) == 1
    assert _pairs(conn, since="2099-01-01") == []


def test_cli_overlap_reads_the_ledger(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", tracker.DB_PATH)
    _ran(conn, "lg", 0, 10)
    _ran(conn, "lg", 6, 10)
    got = _cli(tmp_path, "--overlap")
    assert got.returncode == 0, got.stderr
    assert "1건" in got.stdout.splitlines()[0] and "lg 1건" in got.stdout.splitlines()
    assert _cli(tmp_path).stdout == got.stdout                  # `--overlap` 은 없어도 같다
    assert _cli(tmp_path, "--since", "어제").returncode == 2
    assert "겹쳐 돈 실행이 없다" in _cli(tmp_path, "--overlap", "--since", "2099-01-01").stdout


def test_cli_overlap_without_a_ledger_is_an_error(tmp_path):
    got = subprocess.run([sys.executable, CLI, "--overlap"], capture_output=True, text=True,
                         env={**os.environ, "WATCHDOG_HOME": str(tmp_path), "WATCHDOG_TRACKER_DB": str(tmp_path / "none.db")})
    assert got.returncode == 1 and "원장을 못 읽었다" in got.stderr
    assert not (tmp_path / "none.db").exists()                  # 읽기만 한다
