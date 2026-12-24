"""한 줄이 꺼진 동안의 기록(`lineshadow`, 이슈 #20701) — 실행이 도는 것으로 넘어갈 때 「줄이었다면」 한 줄, `bin/line-shadow` 가 센다."""
import json
import os
import subprocess
import sys
import threading

import pytest

import config
import lineshadow
import pcs
import tracker
import wdhome

NOW = 1_765_335_600.0
WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(WD, "bin", "line-shadow")


def _pc(name, *, local=False):
    return {"name": name, "ssh": "local" if local else f"u@{name}", "takes": True, "reasons": []}


BOARD = [_pc("tower", local=True), _pc("lg")]


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / "heavyline" / "shadow.jsonl")


@pytest.fixture(autouse=True)
def two_kinds(monkeypatch, tmp_path):
    kinds = {"claude-test": {"tower": True}, "far": {"tower": False}}
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["edge"], "path": str(tmp_path),
                                                     "pcrun": {"kinds": kinds}})


def _begin(conn, caller="session", *, kind="claude-test", now=NOW):
    return pcs.run_begin(conn, repo="demo", kind=kind, caller=caller, label="t", sha="a" * 40, issue_id=None, now=now)


def _start(conn, rid, pc, path, *, board=BOARD, now=NOW):
    assert pcs.run_update(conn, rid, now=now, pc=pc, state="running")
    lineshadow.note(conn, rid, now=now, board=board, path=path)


def _lines(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def test_one_line_per_start_with_the_runs_it_overlapped(conn, path):
    a, b = _begin(conn), _begin(conn)
    _start(conn, a, "lg", path)
    _start(conn, b, "lg", path)
    first, second = _lines(path)
    assert first == {"at": pcs._stamp(NOW), "id": a, "repo": "demo", "kind": "claude-test", "caller": "session",
                     "pc": "lg", "would": "tower", "ahead": 0, "why": "", "clash": []}
    # a 가 lg 를 쥔 상태에서 b 가 왔다 — 줄이었다면 타워였고, 실제로는 lg 에서 겹쳤다
    assert (second["id"], second["pc"], second["would"], second["clash"]) == (b, "lg", "tower", [a])


def test_the_line_would_have_made_it_wait_behind_an_old_style_waiter(conn, path):
    running = _begin(conn)
    assert pcs.run_update(conn, running, now=NOW, pc="lg", state="running")
    _begin(conn, "merge")                       # 옛 방식으로 자리를 기다리는 머지 — `line` 이 빈 글이다
    me = _begin(conn)
    _start(conn, me, "tower", path)
    got = _lines(path)[0]
    assert (got["would"], got["ahead"], got["clash"]) == ("", 1, [])
    assert got["why"] == "tower·lg 가 비면 시작한다"


def test_kind_that_cannot_use_the_tower_waits_for_the_far_pc(conn, path):
    other = _begin(conn, "batch")
    assert pcs.run_update(conn, other, now=NOW, pc="lg", state="running")
    me = _begin(conn, "batch", kind="far")
    _start(conn, me, "lg", path)
    got = _lines(path)[0]
    assert (got["would"], got["why"], got["clash"]) == ("", "lg 가 비면 시작한다", [other])


def test_a_run_without_a_registered_name_is_on_this_machine(conn, path):
    a, b = _begin(conn), _begin(conn)
    _start(conn, a, "tower", path)
    _start(conn, b, "", path)                   # 「여기서」 돈 실행 — 원장의 pc 가 비었다
    assert (_lines(path)[1]["pc"], _lines(path)[1]["clash"]) == ("tower", [a])


def test_nothing_is_written_while_the_line_is_on(conn, path):
    tracker.setting_set(conn, "line.on", "1")
    _start(conn, _begin(conn), "lg", path)
    assert not os.path.exists(path)


def test_failures_never_reach_the_caller(conn, tmp_path):
    (tmp_path / "file").write_text("x")
    rid = _begin(conn)
    lineshadow.note(conn, rid, now=NOW, board=BOARD, path=str(tmp_path / "file" / "shadow.jsonl"))
    lineshadow.note(conn, rid + 99, now=NOW, board=BOARD, path=str(tmp_path / "s.jsonl"))
    lineshadow.note(conn, rid, now=NOW, board=None, path=str(tmp_path / "s.jsonl"))
    assert not os.path.exists(tmp_path / "s.jsonl")


def test_the_default_path_is_under_watchdog_home(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    assert lineshadow.default_path() == str(tmp_path / "heavyline" / "shadow.jsonl")


def _update(rid, **form):
    return pcs.handle_api("run-update", {"id": str(rid), **form}, "", now=NOW)


def test_run_update_notes_only_the_first_start(conn, monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    rid = _begin(conn)
    for form in ({"pc": "lg"}, {"pc": "lg", "state": "running"}, {"state": "running"}, {}, {"state": "done", "rc": "0"}):
        assert _update(rid, **form)[0] == 200
    assert [r["id"] for r in _lines(lineshadow.default_path())] == [rid]


@pytest.mark.parametrize("broken", ["unwritable", "board"])
def test_run_update_answers_200_when_the_note_fails(conn, monkeypatch, tmp_path, broken):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    if broken == "unwritable":
        (tmp_path / "heavyline").write_text("x")        # 디렉터리 자리에 파일
    else:
        monkeypatch.setattr(pcs, "current_board", lambda now=None: (_ for _ in ()).throw(ValueError("bad json")))
    rid = _begin(conn)
    assert _update(rid, pc="lg", state="running") == (200, {"ok": True})
    assert conn.execute("SELECT state FROM pc_run WHERE id=?", (rid,)).fetchone()[0] == "running"


def test_the_file_is_cut_to_the_last_ten_thousand_lines(conn, path):
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(f'{{"n": {i}}}\n' for i in range(19_999))
    _start(conn, _begin(conn), "lg", path)
    assert len(_lines(path)) == 20_000
    rid = _begin(conn)
    _start(conn, rid, "lg", path)                          # 2만 1줄째
    got = _lines(path)
    assert len(got) == 10_000 and got[-1]["id"] == rid and got[0] == {"n": 10_001}


def test_appends_from_many_threads_survive_the_cut(monkeypatch, path):
    monkeypatch.setattr(lineshadow, "MAX_LINES", 40)
    monkeypatch.setattr(lineshadow, "KEEP_LINES", 20)

    def work(n):
        for i in range(50):
            lineshadow.append(path, {"n": n, "i": i})

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    got = _lines(path)                                      # 깨진 줄이 있으면 여기서 진다
    assert 20 <= len(got) <= 40
    for n in range(8):                                      # 남은 것은 뒤쪽이 이어져 있다 — 가운데가 빠지지 않는다
        mine = [r["i"] for r in got if r["n"] == n]
        assert mine == list(range(50 - len(mine), 50))


def _rec(at, caller, *, would="lg", why="", clash=()):
    return {"at": at, "id": 1, "repo": "demo", "kind": "k", "caller": caller, "pc": "lg", "would": would, "ahead": 0,
            "why": why, "clash": list(clash)}


def _cli(home, *args):
    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True,
                          env={**os.environ, "WATCHDOG_HOME": str(home)})


def test_cli_counts_the_sample(tmp_path):
    (tmp_path / "heavyline").mkdir()
    recs = [_rec("2026-12-23T09:00:00", "merge", clash=[3]),
            _rec("2026-12-24T09:00:00", "merge", would="", why="같은 저장소의 앞 요청을 기다린다", clash=[1, 2]),
            _rec("2026-12-24T10:00:00", "session", would="", why="lg 가 비면 시작한다"),
            _rec("2026-12-24T11:00:00", "session", would="", why="lg 가 비면 시작한다"),
            _rec("2026-12-24T12:00:00", "session", would="", why="받는 PC 가 없다"),
            _rec("2026-12-24T13:00:00", "session", would="", why="tower 가 비면 시작한다"),
            _rec("2026-12-24T14:00:00", "session")]
    (tmp_path / "heavyline" / "shadow.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs) + "깨진 줄\n", encoding="utf-8")
    got = _cli(tmp_path)
    assert got.returncode == 0, got.stderr
    out = got.stdout.splitlines()
    assert "7건" in out[0]
    assert "머지 2건 · 겹침 2 · 바로 1 · 기다림 1" in out
    assert "배치 0건 · 겹침 0 · 바로 0 · 기다림 0" in out
    assert "세션 5건 · 겹침 0 · 바로 1 · 기다림 4" in out
    whys = out[out.index("기다린 까닭(많은 순)") + 1:]
    assert whys[0] == "  2건 lg 가 비면 시작한다" and len(whys) == 3

    later = _cli(tmp_path, "--since", "2026-12-24")
    assert "머지 1건 · 겹침 1 · 바로 0 · 기다림 1" in later.stdout.splitlines()


def test_cli_without_a_record_and_with_a_bad_date(tmp_path):
    got = _cli(tmp_path)
    assert got.returncode == 0 and "기록이 없다" in got.stdout
    assert not os.path.exists(tmp_path / "heavyline")       # 읽기만 한다
    assert _cli(tmp_path, "--since", "어제").returncode == 2


def test_a_test_run_never_writes_this_machines_record(monkeypatch):
    monkeypatch.delenv("WATCHDOG_HOME", raising=False)
    with pytest.raises(wdhome.LiveStateInTest):
        lineshadow.append(lineshadow.default_path(), {})
