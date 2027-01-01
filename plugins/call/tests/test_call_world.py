"""관제소 전체의 묶음(`call_world`, 이슈 #20871 설계 4.2, 4.3)."""
import json
import os
import stat
import sys
import tempfile
import threading
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_world  # noqa: E402
import issues  # noqa: E402
import sessguard  # noqa: E402
import sessionlist  # noqa: E402
import tracker  # noqa: E402
from tests.helpers import new_issue  # noqa: E402

GROUPS = {"me": {"n": 0, "rows": []}, "run": {"n": 0, "rows": []}}


@pytest.fixture(autouse=True)
def _tmpdir(tmp_path, monkeypatch):
    """묵은 폴더 치우기가 이 PC 의 진짜 `/tmp` 를 보지 않게."""
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _wait(ok, secs=5):
    until = time.monotonic() + secs
    while time.monotonic() < until:
        if ok():
            return True
        time.sleep(0.005)
    return False


def _list_ready(monkeypatch, note=""):
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), note))


def test_gather_groups_the_same_way_the_list_screen_does(conn, monkeypatch):
    _list_ready(monkeypatch)
    asked = new_issue(conn, "물어 둔 일")
    line = f"{tracker.DECISION_PREFIX} 이렇게 갈까 — 1) 예 2) 아니오"
    issues.decision_from_log(conn, asked, tracker.add_log(conn, asked, line), line)
    conn.commit()
    ids = [new_issue(conn, f"아직 {i}") for i in range(14)]
    got = call_world.gather(conn)
    assert tuple(got) == call_world.GROUPS
    assert got["me"]["n"] == 1 and got["me"]["rows"][0]["iid"] == asked and got["me"]["rows"][0]["fact"] == "답할 결정 1건"
    assert got["me"]["rows"][0]["title"] == "물어 둔 일" and set(got["me"]["rows"][0]) == {"iid", "title", "when", "fact"}
    assert got["fresh"]["n"] == len(ids) and len(got["fresh"]["rows"]) == 12
    json.dumps(got)


def test_gather_says_none_while_the_session_list_is_not_there(conn, monkeypatch):
    _list_ready(monkeypatch, sessionlist.PENDING)
    new_issue(conn, "x")
    assert call_world.gather(conn) is None


def test_a_failed_gather_is_tried_again(monkeypatch):
    calls = []

    def gather(conn):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("한 번 진다")
        return GROUPS

    w = call_world.World(gather=gather, live=lambda: [{"sid": "a"}], every=0.01)
    w.start()
    try:
        assert _wait(lambda: (w.now() or {}).get("groups") == GROUPS)
        assert w.now()["live"] == [{"sid": "a"}]
        assert call_world.read(w.folder)["groups"] == GROUPS
    finally:
        w.close()


def test_a_later_failure_keeps_the_last_good_groups_until_they_are_old():
    clock = [1000.0]
    answers = [GROUPS]

    def gather(conn):
        return answers[-1]

    w = call_world.World(gather=gather, every=0.01, clock=lambda: clock[0])
    w.start()
    try:
        assert _wait(lambda: (w.now() or {}).get("groups") == GROUPS)
        answers.append(None)
        clock[0] = 1100.0
        assert _wait(lambda: len(answers) == 2) and not _wait(lambda: w.now()["groups"] is None, 0.1)
        assert w.now()["at"] == 1000.0                    # 낡음은 마지막으로 모은 때로 잰다
        clock[0] = 1000.0 + call_world.STALE_S + 1
        assert _wait(lambda: w.now()["groups"] is None)
    finally:
        w.close()


def test_live_that_cannot_be_read_is_none():
    def live():
        raise OSError("등록부")

    w = call_world.World(gather=lambda conn: GROUPS, live=live, every=0.01)
    w.start()
    try:
        assert _wait(lambda: w.now() is not None)
        assert w.now()["live"] is None and w.now()["groups"] == GROUPS
    finally:
        w.close()


def test_close_removes_the_folder_even_while_gathering(capsys):
    inside, go = threading.Event(), threading.Event()

    def gather(conn):
        inside.set()
        go.wait(5)
        return GROUPS

    w = call_world.World(gather=gather, every=0.01)
    folder = w.folder
    assert os.path.basename(folder).startswith("wdlook-") and os.path.isdir(folder)
    w.start()
    assert inside.wait(5)
    w.close()
    w.close()
    go.set()
    assert not os.path.exists(folder)
    time.sleep(0.05)
    assert not os.path.exists(folder) and "[call_world]" not in capsys.readouterr().err       # 딴 시험이 남긴 스레드의 글이 섞일 수 있다


def test_read_gives_nothing_when_missing_broken_or_old(tmp_path):
    d = str(tmp_path)
    assert call_world.read(d) is None
    (tmp_path / "world.json").write_text("{")
    assert call_world.read(d) is None
    (tmp_path / "world.json").write_text(json.dumps({"at": 1000, "groups": GROUPS, "live": None}))
    assert call_world.read(d, now=1000 + call_world.STALE_S - 1)["groups"] == GROUPS
    assert call_world.read(d, now=1000 + call_world.STALE_S + 1) is None
    assert call_world.STALE_S == 180


def test_folders_left_by_a_dead_call_are_swept(tmp_path):
    base = tmp_path / "tmp"
    old, fresh, other = base / "wdlook-old", base / "wdlook-fresh", base / "keep-me"
    for d in (old, fresh, other):
        d.mkdir()
        (d / "world.json").write_text("{}")
    then = time.time() - 3 * 3600
    os.utime(old, (then, then))
    os.utime(other, (then, then))
    w = call_world.World()
    try:
        assert not old.exists() and fresh.exists() and other.exists()
    finally:
        w.close()


def test_the_rules_are_loaded_before_the_first_question(monkeypatch):
    """상태 한 장은 답하는 스레드에서 짓는다 — 거름 규칙은 이 스레드가 미리 싣는다."""
    loaded = []
    monkeypatch.setattr(call_world, "rules", lambda: loaded.append(1))
    w = call_world.World(gather=lambda conn: GROUPS, every=60.0)
    w.start()
    try:
        assert _wait(lambda: w.now() is not None) and loaded == [1]
    finally:
        w.close()


def test_the_call_folder_is_only_mine():
    """묶음에는 이슈 제목이 든다 — 같은 기계의 다른 사람이 못 읽게."""
    w = call_world.World(gather=lambda conn: GROUPS)
    try:
        assert stat.S_IMODE(os.stat(w.folder).st_mode) == 0o700
    finally:
        w.close()
