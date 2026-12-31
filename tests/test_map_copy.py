"""#20806 「전체 지도」 하네스의 사본 콘솔 도구(`tests/live/map_copy.py`)가 제가 만든 자리만 지우고 고치는가.

`serve` 는 받은 자리를 지우고 다시 짓는다. 인자의 차례를 바꿔 치면 씨앗이, `.` 을 주면 저장소가 사라질 수 있고, `edit` 가 라이브 자리를 받으면 운영
트래커를 고친다. 그 거절을 여기서 잰다. 라이브 자리는 건드리지 않고, 집 자리를 시험용 폴더로 바꿔 끼운다."""
import importlib.util
import json
import os
import pathlib
import pwd
import sqlite3
import sys
import types

import pytest

COPY = pathlib.Path(__file__).parent / "live" / "map_copy.py"
pytestmark = pytest.mark.skipif(not COPY.exists(), reason="발행 트리에는 tests/live 가 없다")


@pytest.fixture
def copier(monkeypatch, tmp_path):
    """도구를 이 프로세스에 싣는다. 콘솔을 띄우거나 DB 를 고치는 데까지 가면 그 시험이 진다."""
    spec = importlib.util.spec_from_file_location("map_copy_under_test", COPY)
    got = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "path", [*sys.path])             # 도구가 `tests/live` 를 넣는다 — 다른 시험에 안 남긴다
    spec.loader.exec_module(got)
    home = tmp_path / "home"
    (home / ".watchdog").mkdir(parents=True)
    (home / ".watchdog" / "tracker.db").write_text("운영")
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: types.SimpleNamespace(pw_dir=str(home)))

    def reached(*args, **kwargs):
        raise AssertionError(f"거르지 않고 일을 시작했다: {args}")

    monkeypatch.setattr(got, "_env", reached)
    monkeypatch.setattr(got, "_db", reached)
    monkeypatch.setattr(os, "execve", reached)
    got.home = home
    return got


def _files(root):
    return {str(p.relative_to(root)): p.read_text() for p in root.rglob("*") if p.is_file()}


def test_serve_keeps_a_folder_it_did_not_make(copier, tmp_path):
    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "map.json").write_text("{}")
    with pytest.raises(SystemExit) as why:
        copier.serve(str(tmp_path / "other"), str(seed), 1, "same")
    assert "표식" in str(why.value)
    assert _files(seed) == {"map.json": "{}"}


@pytest.mark.parametrize("where", [".watchdog", ".watchdog/sub", "."])
def test_live_folders_are_refused(copier, tmp_path, where):
    seat = copier.home / where
    before = _files(copier.home)
    link = tmp_path / "link"
    link.symlink_to(seat, target_is_directory=True)
    for path in (seat, link):
        with pytest.raises(SystemExit):
            copier.serve(str(tmp_path), str(path), 1, "same")
        with pytest.raises(SystemExit):
            copier.edit(str(path), "gone", "12")
    assert _files(copier.home) == before


def test_marked_live_folder_is_still_refused(copier):
    (copier.home / ".watchdog" / copier.MARK).touch()
    with pytest.raises(SystemExit):
        copier.edit(str(copier.home / ".watchdog"), "gone", "12")


def test_edit_needs_the_mark(copier, tmp_path):
    seat = tmp_path / "unmarked"
    seat.mkdir()
    (seat / "tracker.db").write_text("남의 것")
    with pytest.raises(SystemExit) as why:
        copier.edit(str(seat), "gone", "12")
    assert "표식" in str(why.value)
    assert _files(seat) == {"tracker.db": "남의 것"}


def test_own_folder_is_marked_and_rebuilt(copier, tmp_path):
    seat = copier._claim(str(tmp_path / "copies" / "same-1"))
    assert (seat / copier.MARK).is_file()
    (seat / "old").write_text("앞 판")
    again = copier._claim(str(seat))
    assert again == seat and (seat / copier.MARK).is_file() and not (seat / "old").exists()


def test_heap_draws_each_place_together_and_leaves_the_loose_dots(copier):
    """`heap` 은 겹친 점을 만드는 꼴이다. 곳마다 제 가운데로 모이고, 어느 곳에도 안 든 점은 그대로다. 다른 칸은 건드리지 않는다."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE map_day (day TEXT PRIMARY KEY, body TEXT NOT NULL)")
    at = {"1": [3, 0, 0], "2": [3, 100, 200], "3": [4, 900, 0], "4": [0, 500, 500], "5": [0, 700, 700]}
    conn.executemany("INSERT INTO map_day VALUES (?,?)", [("a", "{}"), ("b", json.dumps({"v": 1, "at": at}))])
    copier._heap(conn)
    rows = dict(conn.execute("SELECT day, body FROM map_day"))
    got = json.loads(rows["b"])
    assert rows["a"] == "{}" and got["v"] == 1 and got["at"]["3"] == at["3"] and got["at"]["4"] == at["4"] and got["at"]["5"] == at["5"]
    (_, x0, y0), (_, x1, y1) = got["at"]["1"], got["at"]["2"]
    assert abs(x1 - x0 - 100 * copier.HEAP) <= 1 and abs(y1 - y0 - 200 * copier.HEAP) <= 1 and abs(x0 + x1 - 100) <= 1
