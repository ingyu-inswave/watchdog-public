"""`movebench` — 관제소를 옮기기 앞에 같은 화면을 두 PC 에서 지어 견준다(이슈 #20676 판 8)."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys

import pytest

import movebench
import pccode
import tracker
import wdhome

WD = os.path.dirname(os.path.abspath(movebench.__file__))


def _db(path, issues=(("긴 이슈", 30), ("짧은 이슈", 1), ("가운데", 5))):
    conn = tracker.connect(str(path))
    at = "2026-12-01T09:00:00"
    for title, logs in issues:
        iid = conn.execute("INSERT INTO issue(title, body, created, updated) VALUES (?,?,?,?)", (title, "본문", at, at)).lastrowid
        conn.executemany("INSERT INTO issue_log(issue_id, at, text) VALUES (?,?,?)", [(iid, at, f"기록 {i} " * 20) for i in range(logs)])
    conn.commit()
    conn.close()
    return str(path)


def _result(times, err=None, load=(0.5, 0.6), sec=1.0, cold=100.0):
    screens = {n: {"ms": v[len(v) // 2] if v else None, "n": len(v), "cold": cold if v else None, "times": list(v)} for n, v in times.items()}
    for n, why in (err or {}).items():
        screens[n] = {"ms": None, "n": 0, "cold": None, "times": [], "err": why}
    return {"screens": screens, "load": {"before": load[0], "after": load[1]}, "cores": 8, "python": "3.12.0", "sec": sec}


def test_ratio_is_there_over_here_and_all_is_the_median_of_the_screens():
    here = _result({"a": [100], "b": [100], "c": [100]}, err={"d": "못 지음"})
    there = _result({"a": [50], "b": [300], "c": [80], "d": [10]})
    got = movebench.ratio(here, there)
    assert got == {"screens": {"a": 0.5, "b": 3.0, "c": 0.8, "d": None}, "all": 0.8}


def test_ratio_with_nothing_to_compare_says_none_not_one():
    assert movebench.ratio(_result({"a": [1]}), _result({}, err={"a": "x"})) == {"screens": {"a": None}, "all": None}
    assert movebench.ratio({"screens": {}}, {"screens": {}}) == {"screens": {}, "all": None}


def test_sample_alternates_the_two_sides_and_pools_every_build():
    calls = []
    feed = {"here": iter([_result({"a": [10, 30]}, load=(1.0, 1.1), sec=2), _result({"a": [20]}, load=(1.2, 1.3), sec=3)]),
            "there": iter([_result({}, err={"a": "죽었다"}), _result({"a": [40]})])}

    def side(name):
        def run():
            calls.append(name)
            return next(feed[name])
        return run
    got = movebench.sample(side("here"), side("there"), batches=2)
    assert calls == ["here", "there", "there", "here"]          # 뒤 판은 차례를 뒤집는다 — 부하의 흐름이 한쪽에 안 몰리게
    assert got["here"]["screens"]["a"] == {"ms": 20, "n": 3, "cold": 100.0, "times": [10, 30, 20]}
    assert got["here"]["load"] == {"before": 1.0, "after": 1.3} and got["here"]["sec"] == 5
    assert got["there"]["screens"]["a"]["n"] == 1 and "err" not in got["there"]["screens"]["a"]      # 한 번이라도 지었으면 값이다


def test_sample_keeps_the_reason_when_a_screen_never_built():
    bad = lambda: _result({}, err={"a": "죽었다"})
    got = movebench.sample(bad, bad, batches=2)
    assert got["here"]["screens"]["a"] == {"ms": None, "n": 0, "cold": None, "times": [], "err": "죽었다"}


def test_parse_reads_the_last_json_line_and_refuses_an_answer_without_one():
    assert movebench.parse('경고 한 줄\n{"screens": {}}\n') == {"screens": {}}
    with pytest.raises(ValueError):
        movebench.parse("bash: python3: command not found\n")


def test_the_long_and_the_short_issue_are_the_same_on_every_copy(tmp_path):
    db = _db(tmp_path / "x.db", issues=(("a", 2), ("긴 것", 9), ("b", 1), ("가장 짧은 것", 1)))
    conn = sqlite3.connect(db)
    want = dict(conn.execute("SELECT title, id FROM issue"))
    assert movebench.pick(conn) == (want["긴 것"], want["가장 짧은 것"])         # 같으면 늦게 난 쪽
    conn.close()


def test_pick_on_an_empty_copy_picks_nothing(tmp_path):
    conn = sqlite3.connect(_db(tmp_path / "x.db", issues=()))
    assert movebench.pick(conn) == (None, None)
    conn.close()


@pytest.mark.parametrize("root", [wdhome.root, wdhome.default_root])
def test_a_db_under_the_real_state_root_is_refused(root):
    with pytest.raises(movebench.Refused):
        movebench.refuse_live(os.path.join(root(), "tracker.db"))
    with pytest.raises(movebench.Refused):
        movebench.refuse_live(os.path.join(root(), "move", "in", "tracker.db"))


def test_a_link_to_the_real_db_is_refused_and_a_plain_copy_is_not(tmp_path, monkeypatch):
    real = tmp_path / "live" / "tracker.db"
    real.parent.mkdir()
    real.write_bytes(b"x")
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(real))
    os.symlink(real, tmp_path / "soft.db")
    os.link(real, tmp_path / "hard.db")
    for p in (real, tmp_path / "soft.db", tmp_path / "hard.db"):
        with pytest.raises(movebench.Refused):
            movebench.refuse_live(str(p))
    (tmp_path / "copy.db").write_bytes(b"x")
    movebench.refuse_live(str(tmp_path / "copy.db"))


def test_the_measuring_child_cannot_start_programs_or_reach_the_network(tmp_path):
    """막힌 프로그램은 「돌았고 졌다」다 — 화면은 `git` 이 거절한 저장소처럼 그려지고, 두 PC 에 무엇이 깔렸든 같다."""
    made = tmp_path / "made"
    code = f"""
import movebench, os, socket, subprocess
movebench.guard()
r = subprocess.run(["touch", {str(made)!r}], capture_output=True, text=True)
print("run", r.returncode, repr(r.stdout), repr(r.stderr), r.args[0])
print("bytes", repr(subprocess.run(["git", "log"], capture_output=True).stdout))
try:
    subprocess.check_output(["git", "rev-parse", "HEAD"])
except subprocess.CalledProcessError as e:
    print("check_output", e.returncode)
with subprocess.Popen(["touch", {str(made)!r}], stdout=subprocess.PIPE, text=True) as p:
    print("popen", list(p.stdout), p.wait(), p.poll())
for name, act in (("system", lambda: os.system("true")),
                  ("tcp", lambda: socket.create_connection(("127.0.0.1", 9), timeout=1)),
                  ("sock", lambda: socket.socket().connect(("127.0.0.1", 9)))):
    try:
        act()
    except OSError as e:
        print(name, "movebench" in str(e))
    else:
        print(name, "됐다")
import cache
cache._refresh_async("x", lambda: 1)
import threading
print("threads", threading.active_count())
"""
    got = subprocess.run([sys.executable, "-c", code], cwd=WD, capture_output=True, text=True, timeout=60)
    assert got.stdout.split("\n")[:-1] == ["run 128 '' '' touch", "bytes b''", "check_output 128", "popen [] 128 128",
                                            "system True", "tcp True", "sock True", "threads 1"], got.stderr[-2000:]
    assert not made.exists()


def test_screens_are_built_from_only_the_placed_code_and_nothing_is_left(tmp_path):
    """작업자에는 `tests/` 가 없다(`pccode.SKIP_DIRS`). 놓이는 것만 베낀 폴더에서 돌려 화면 다섯이 서는지 본다."""
    code = tmp_path / "code"
    code.mkdir()
    for n in os.listdir(WD):
        if n.endswith(".py") and n != "conftest.py":
            shutil.copy(os.path.join(WD, n), code / n)
    for d in pccode.DIRS:
        if os.path.isdir(os.path.join(WD, d)):
            shutil.copytree(os.path.join(WD, d), code / d, ignore=shutil.ignore_patterns(*pccode.SKIP_DIRS))
    for n in pccode.TOP_FILES:
        if os.path.isfile(os.path.join(WD, n)):
            shutil.copy(os.path.join(WD, n), code / n)
    where = tmp_path / "there"
    where.mkdir()
    db = _db(where / "x.db")
    before = open(db, "rb").read()
    got = subprocess.run([sys.executable, str(code / "movebench.py"), "--db", db, "--rounds", "2"],
                         cwd=str(tmp_path), capture_output=True, text=True, timeout=170)
    assert got.returncode == 0, got.stdout[-2000:] + got.stderr[-2000:]
    assert len(got.stdout.strip().split("\n")) == 1
    out = json.loads(got.stdout)
    assert list(out["screens"]) == list(movebench.SCREENS)
    for name, s in out["screens"].items():
        assert "err" not in s and s["n"] == 2 and s["ms"] > 0 and s["cold"] > 0, (name, s)
    assert out["cores"] >= 1 and out["python"].startswith("3.") and out["sec"] > 0
    assert set(out["load"]) == {"before", "after"}
    assert os.listdir(where) == ["x.db"] and open(db, "rb").read() == before


def test_a_screen_that_cannot_be_built_is_said_and_the_rest_stands(tmp_path):
    db = _db(tmp_path / "x.db", issues=())                 # 이슈가 없으면 상세 둘은 지을 것이 없다
    out = movebench.measure(db, rounds=1)
    assert out["screens"]["issue_long"]["err"] and out["screens"]["issue_short"]["n"] == 0
    assert out["screens"]["issues"]["n"] == 1 and out["screens"]["settings"]["n"] == 1


def test_a_refused_db_ends_with_one_line_and_rc_2(tmp_path, capsys):
    assert movebench.main(["--db", os.path.join(wdhome.root(), "tracker.db")]) == 2
    out = capsys.readouterr().out.strip()
    assert "\n" not in out and json.loads(out)["err"]
    assert movebench.main(["--db", str(tmp_path / "없다.db")]) == 2
