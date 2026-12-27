"""무거운 시험 한 줄의 원장 쪽(이슈 #20701, 설계 4.1·4.4) — 새 칸, 차례 주기(`run_turn`), API, 설정. 판정 자체는 `test_heavyline.py`."""
import json
import sqlite3
import threading

import pytest

import config
import defaults
import heavyline
import pcs
import sessguard
import tracker

NOW = 1_765_335_600.0


def _pc(name, *, takes=True, codes=(), local=False):
    return {"name": name, "ssh": "local" if local else f"u@{name}", "takes": takes, "reasons": [{"code": c} for c in codes]}


BOARD = [_pc("tower", local=True), _pc("lg")]


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _begin(conn, caller="session", *, came=None, now=NOW, kind="claude-test"):
    return pcs.run_begin(conn, repo="demo", kind=kind, caller=caller, label="t", sha="a" * 40, issue_id=None,
                         now=now, came=came)


def _turn(conn, rid, *, now=NOW, board=BOARD, tower=True, remote=True, skip=()):
    return pcs.run_turn(conn, rid, now=now, board=board, tower=tower, remote=remote, skip=skip)


def _row(conn, rid):
    return dict(conn.execute("SELECT * FROM pc_run WHERE id=?", (rid,)).fetchone())


def test_old_db_gets_the_line_columns(tmp_path):
    path = str(tmp_path / "old.db")
    new = ("came", "called", "waited", "line", "waiter", "fired", "same", "rides", "src_pc")
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE pc_run (id INTEGER PRIMARY KEY AUTOINCREMENT, pc TEXT NOT NULL DEFAULT '', "
                "run_id TEXT NOT NULL DEFAULT '', repo TEXT NOT NULL, kind TEXT NOT NULL, issue_id INTEGER, "
                "caller TEXT NOT NULL, label TEXT NOT NULL DEFAULT '', sha TEXT NOT NULL DEFAULT '', "
                "state TEXT NOT NULL DEFAULT 'queued', rc INTEGER, note TEXT NOT NULL DEFAULT '', queued TEXT NOT NULL, "
                "started TEXT NOT NULL DEFAULT '', ended TEXT NOT NULL DEFAULT '', beat INTEGER NOT NULL DEFAULT 0)")
    old.execute("INSERT INTO pc_run(repo, kind, caller, queued) VALUES ('demo', 'k', 'session', 'x')")
    old.commit()
    old.close()
    c = tracker.connect(path)
    try:
        rows = [dict(r) for r in c.execute("SELECT * FROM pc_run")]
    finally:
        c.close()
    assert len(rows) == 1 and rows[0]["repo"] == "demo"
    assert list(rows[0])[-len(new):] == list(new)
    assert [rows[0][k] for k in new] == [0, 0, 0, "", "", 0, "", 0, ""]


def test_came_is_when_the_merge_request_was_made(conn, monkeypatch, tmp_path):
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["edge"], "path": str(tmp_path)})
    cur = conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,state,created,updated) "
                       "VALUES(1,'demo','b','main','approved',?,'')", (pcs._stamp(NOW - 3600),))
    conn.commit()

    def came(label):
        code, got = pcs.handle_api("run-begin", {"repo": "demo", "kind": "k", "caller": "merge", "label": label}, "", now=NOW)
        assert code == 200, got
        return _row(conn, got["id"])["came"]

    assert came(f"merge #{cur.lastrowid} x") == int(NOW - 3600)
    assert came("세션") == int(NOW)
    assert came("merge #999999 x") == int(NOW)


def test_two_askers_never_get_the_same_pc(conn):
    a, b, c = _begin(conn), _begin(conn), _begin(conn)
    first, second, third = _turn(conn, a), _turn(conn, b), _turn(conn, c)
    assert {first["pc"], second["pc"]} == {"tower", "lg"}
    assert (first["ahead"], first["why"]) == (0, "")
    assert (third["pc"], third["ahead"]) == ("", 0) and third["why"].endswith("가 비면 시작한다")
    assert _row(conn, a)["called"] == int(NOW) and _row(conn, a)["pc"] == first["pc"]
    assert _row(conn, c)["pc"] == "" and _row(conn, c)["called"] == 0


def test_a_merge_seat_goes_to_the_machine_its_worker_runs_on(conn, monkeypatch):
    """집이 작업자인 저장소의 머지는 그 작업자가 「이 머신」이다(이슈 #20676). 관제소 PC 로는 거기서 갈 길이 없다."""
    board = [*BOARD, _pc("w1")]
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["edge"], "home": "w1"})
    monkeypatch.setattr(sessguard, "away_why", lambda pc: "")          # 이어져 있다
    a, b, s = _begin(conn, "merge"), _begin(conn, "merge", came=NOW + 1), _begin(conn, came=NOW + 2)

    def can(rid, **flags):
        _turn(conn, rid, board=[{**p, "takes": False} for p in board], **flags)
        return next(r["can"] for r in pcs.line_rows(pcs.live_runs(conn, NOW), board, NOW, hot_wait=0) if r["id"] == rid)
    assert can(a, remote=False) == ("w1",) and can(b, tower=False) == ("lg",) and can(s, remote=False) == ("tower",)
    monkeypatch.setitem(config.MERGE_REPOS, "demo", config.MERGE_REPOS["edge"])
    assert can(a, remote=False) == ("tower",) and can(b, tower=False) == ("lg", "w1")


def test_eight_threads_get_two_different_pcs(conn):
    ids = [_begin(conn) for _ in range(8)]
    start, got, errors = threading.Barrier(len(ids)), [], []

    def ask(rid):
        c = tracker.connect()
        try:
            start.wait(10)
            got.append(_turn(c, rid)["pc"])
        except BaseException as e:                       # 스레드의 예외는 시험에 안 닿는다
            errors.append(e)
        finally:
            c.close()

    threads = [threading.Thread(target=ask, args=(i,)) for i in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors and len(got) == 8
    assert sorted(p for p in got if p) == ["lg", "tower"]


def test_the_one_ahead_gets_the_pc_even_if_the_later_one_asks_first(conn):
    board = [_pc("lg")]
    old = _begin(conn)
    pcs.run_update(conn, old, now=NOW, pc="lg", state="running")
    merge = _begin(conn, "merge", came=NOW - 100)
    assert _turn(conn, merge, board=board)["pc"] == ""
    session = _begin(conn)
    pcs.run_update(conn, old, now=NOW + 1, state="done", rc=0)
    assert _turn(conn, session, now=NOW + 2, board=board) == {"pc": "", "ahead": 1, "why": "lg 가 비면 시작한다"}
    assert _turn(conn, merge, now=NOW + 3, board=board)["pc"] == "lg"


def test_a_dead_waiter_leaves_the_line(conn):
    board = [_pc("lg")]
    front = _begin(conn, "merge", came=NOW - 100)
    old = _begin(conn)
    pcs.run_update(conn, old, now=NOW, pc="lg", state="running")
    assert _turn(conn, front, board=board)["pc"] == ""
    pcs.run_update(conn, old, now=NOW, state="done", rc=0)
    back = _begin(conn)
    assert _turn(conn, back, board=board)["pc"] == ""
    assert _turn(conn, back, now=NOW + pcs.RUN_STALE_S + 1, board=board)["pc"] == "lg"


def test_a_run_without_a_pc_name_holds_this_machine(conn):
    """옛 방식의 「여기서 돈다」는 원장에 PC 이름 없이 남는다 — 이 머신을 쥔 것으로 세야 빈 다른 PC 로 간다."""
    here = _begin(conn)
    pcs.run_update(conn, here, now=NOW, state="running")
    asker, second = _begin(conn), _begin(conn)
    assert _turn(conn, asker)["pc"] == "lg" and _turn(conn, second)["pc"] == ""


def test_an_old_style_run_holds_its_pc(conn):
    running = _begin(conn)
    pcs.run_update(conn, running, now=NOW, pc="lg", state="running")
    waiting = _begin(conn, "merge", came=NOW - 500)          # 옛 방식의 기다림은 아무도 막지 않는다
    pcs.run_update(conn, waiting, now=NOW, pc="tower", state="queued")
    asker, next_one = _begin(conn), _begin(conn)
    assert _turn(conn, asker)["pc"] == "tower"
    assert _turn(conn, next_one)["pc"] == ""


def test_a_row_still_holding_its_call_hears_the_same_pc(conn):
    """답을 잃은 부른 쪽이 다시 물어도 3분을 기다리지 않는다 — 부른 때는 그대로다."""
    rid = _begin(conn)
    first = _turn(conn, rid)
    again = _turn(conn, rid, now=NOW + 60)
    assert first["pc"] and again == first
    assert _row(conn, rid)["called"] == int(NOW) and _row(conn, rid)["beat"] == int(NOW + 60)


def test_a_pc_that_refused_is_not_given_again_even_if_the_notice_was_lost(conn):
    """거절을 알리는 `run-update` 가 사라져도 `skip` 에 든 PC 를 다시 말하지 않고, 다른 PC 를 바로 받는다."""
    rid = _begin(conn)
    first = _turn(conn, rid)["pc"]
    again = _turn(conn, rid, now=NOW + 10, skip=(first,))
    assert {first, again["pc"]} == {"tower", "lg"}


@pytest.mark.parametrize("back", [{"pc": "", "state": "queued"}, {"pc": ""}])
def test_a_refused_row_keeps_its_place(conn, back):
    """PC 가 거절해 되돌아온 행은 부른 때를 지운다 — 남기면 `CALL_S` 뒤에 제 탓도 없이 뒤로 물러선다."""
    board = [_pc("lg")]
    a, b = _begin(conn, came=NOW - 100), _begin(conn)
    assert _turn(conn, a, board=board)["pc"] == "lg"
    assert _turn(conn, b, board=board)["pc"] == ""
    pcs.run_update(conn, a, now=NOW + 100, **back)
    row = _row(conn, a)
    assert (row["pc"], row["called"], row["came"]) == ("", 0, int(NOW - 100))
    late = NOW + heavyline.CALL_S + 1
    assert _turn(conn, b, now=late, board=board)["pc"] == ""
    assert _turn(conn, a, now=late, board=board)["pc"] == "lg"


def test_turn_is_only_for_queued_rows(conn):
    rid = _begin(conn)
    assert _turn(conn, rid + 99) is None
    pcs.run_update(conn, rid, now=NOW, pc="lg", state="running")
    assert _turn(conn, rid) is None
    assert _row(conn, rid)["line"] == "" and not conn.in_transaction


def test_line_settings_reach_the_decision(conn):
    hot = [_pc("tower", takes=False, codes=("busy",), local=True), _pc("lg")]
    old = _begin(conn)
    pcs.run_update(conn, old, now=NOW, pc="lg", state="running")
    rid = _begin(conn)
    assert _turn(conn, rid, board=hot)["why"] == "lg 가 비면 시작한다"                     # 공장값 20분은 다른 PC 만
    pcs.run_update(conn, old, now=NOW + 20 * 60)
    assert _turn(conn, rid, now=NOW + 20 * 60, board=hot)["pc"] == "tower"

    pcs.run_update(conn, rid, now=NOW, state="cancelled")
    front = _begin(conn, came=NOW - 100)
    pcs.run_update(conn, old, now=NOW)
    board = [_pc("tower", takes=False, local=True), _pc("lg")]
    assert _turn(conn, front, board=board, tower=False)["pc"] == ""
    back = _begin(conn)
    tracker.setting_set(conn, "line.skip", "wait")
    assert _turn(conn, back, board=BOARD)["pc"] == ""                                  # 앞이 못 가면 뒤도 기다린다
    tracker.setting_set(conn, "line.skip", "next")
    assert _turn(conn, back, board=BOARD)["pc"] == "tower"


def test_bundle_and_join_settings(conn):
    """묶기 두 칸(판 3) — 공장값은 넷까지 묶기와 같은 시험 한 번이고, 수는 1~4 만 받는다."""
    assert defaults.get(conn, "line.bundle") == 4 and defaults.get(conn, "line.join") is True
    assert all(defaults.accepts("line.bundle", v) for v in ("1", "4"))
    assert not any(defaults.accepts("line.bundle", v) for v in ("0", "5", "x"))
    tracker.setting_set(conn, "line.join", "0")
    assert defaults.get(conn, "line.join") is False


def test_after_merge_came_mixes_batch_and_session(conn):
    board = [_pc("lg")]
    old = _begin(conn)
    pcs.run_update(conn, old, now=NOW, pc="lg", state="running")
    session, batch = _begin(conn, came=NOW - 100), _begin(conn, "batch")
    _turn(conn, session, board=board), _turn(conn, batch, board=board)
    assert _turn(conn, session, board=board)["ahead"] == 1
    tracker.setting_set(conn, "line.after_merge", "came")
    assert _turn(conn, session, board=board)["ahead"] == 0


def test_running_stamps_waited(conn):
    rid = _begin(conn, came=NOW - 100)
    pcs.run_update(conn, rid, now=NOW + 20, pc="lg", state="running")
    assert (_row(conn, rid)["came"], _row(conn, rid)["waited"]) == (int(NOW - 100), 120)
    pcs.run_update(conn, rid, now=NOW + 30, pc="", state="queued")
    pcs.run_update(conn, rid, now=NOW + 500, pc="tower", state="running")
    assert (_row(conn, rid)["came"], _row(conn, rid)["waited"]) == (int(NOW - 100), 120)
    old = _begin(conn)
    conn.execute("UPDATE pc_run SET came=0 WHERE id=?", (old,))
    conn.commit()
    pcs.run_update(conn, old, now=NOW + 40, pc="lg", state="running")
    assert _row(conn, old)["waited"] == 0


def test_back_in_line_forgets_the_run_that_was_cut(conn):
    """돌던 PC 가 빠져 줄로 돌아온 행은 다시 돌 때의 시각으로 잰다. 옛 방식 행은 첫 시작을 지닌다."""
    rid, old = _begin(conn), _begin(conn)
    _turn(conn, rid)
    for r in (rid, old):
        pcs.run_update(conn, r, now=NOW + 10, state="running", pc="lg")
        pcs.run_update(conn, r, now=NOW + 700, state="queued", pc="")
        pcs.run_update(conn, r, now=NOW + 900, state="running", pc="lg")
    assert (_row(conn, rid)["started"], _row(conn, rid)["waited"]) == (pcs._stamp(NOW + 900), 900)
    assert _row(conn, old)["started"] == pcs._stamp(NOW + 10)


def test_run_turn_api(conn, monkeypatch):
    monkeypatch.setattr(pcs, "current_board", lambda now=None: BOARD)
    tracker.setting_set(conn, "line.on", "1")
    rid = _begin(conn)

    def turn(**fields):
        form = {"id": str(rid), "tower": "1", "remote": "1", "skip": "", **fields}
        return pcs.handle_api("run-turn", form, "", now=NOW)

    assert turn(skip="tower,x1") == (200, {"pc": "lg", "ahead": 0, "why": ""})
    assert _row(conn, rid)["line"] == '{"tower": true, "remote": true, "skip": ["tower", "x1"]}'
    assert turn(id="999999")[0] == 404
    for bad in ({"tower": "2"}, {"remote": ""}, {"skip": "../x"}, {"skip": "lg,"}, {"id": "a"}):
        assert turn(**bad)[0] == 400, bad

    def listed():
        return pcs.handle_api("list", {}, "", now=NOW)[1]["line"]

    assert listed() is True
    tracker.setting_set(conn, "line.on", "0")
    assert listed() is False
    assert turn() == (200, {"pc": "", "ahead": 0, "why": "", "off": True})     # 기다리는 사이 꺼졌다 — 줄의 표시를 뗀다
    row = _row(conn, rid)
    assert (row["line"], row["called"], row["pc"], row["state"]) == ("", 0, "", "queued") and turn(id="999999")[0] == 404


def test_asking_makes_the_row_an_attached_one(conn, monkeypatch):
    """`pc-run` 이 붙어 묻기 시작한 자리는 펌프의 것이 아니다 — 줄이 켜졌든 꺼졌든 `waiter` 를 비운다."""
    monkeypatch.setattr(pcs, "current_board", lambda now=None: BOARD)
    for on in ("1", "0"):
        tracker.setting_set(conn, "line.on", on)
        rid = _begin(conn, "batch")
        conn.execute("UPDATE pc_run SET waiter='job:3' WHERE id=?", (rid,))
        conn.commit()
        assert pcs.handle_api("run-turn", {"id": str(rid), "tower": "1", "remote": "1", "skip": ""}, "", now=NOW)[0] == 200
        assert _row(conn, rid)["waiter"] == ""


def test_a_bumped_merge_request_goes_first_for_everyone(conn):
    """당긴 정도는 원장이 아니라 머지 요청에 있다 — 자리(`waiter`)로 섰든 `pc-run` 이 라벨로 섰든 같은 차례를 본다."""
    board = [_pc("lg")]
    ids = [conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,state,created,updated,bump) "
                        "VALUES(1,?,'b','main','approved','','',?)", (f"r{b}", b)).lastrowid for b in (0, 2, 1)]
    running = _begin(conn)
    pcs.run_update(conn, running, now=NOW, pc="lg", state="running")
    rows = []
    for n, (mr, bump) in enumerate(zip(ids, (0, 2, 1))):
        rid = pcs.run_begin(conn, repo=f"r{bump}", kind="k", caller="merge", label="t" if bump == 2 else f"merge #{mr} b", sha="",
                            issue_id=None, now=NOW, came=NOW - 100 + n)
        rows.append(rid)
    conn.execute("UPDATE pc_run SET waiter=? WHERE id=?", (f"merge:{ids[1]}", rows[1]))
    conn.commit()
    for _ in range(2):
        ahead = [_turn(conn, rid, board=board)["ahead"] for rid in rows]
    assert ahead == [2, 0, 1]


def test_speed_takes_the_median_of_green_runs(conn):
    def ran(minutes, *, ago_days=1, rc=0, state="done", pc="lg", kind="k"):
        end = NOW - ago_days * 86400
        conn.execute("INSERT INTO pc_run(pc, repo, kind, caller, state, rc, queued, started, ended) VALUES (?,?,?,?,?,?,?,?,?)",
                     (pc, "demo", kind, "session", state, rc, "x", pcs._stamp(end - minutes * 60), pcs._stamp(end)))
        conn.commit()

    for m in (10, 12, 40):
        ran(m)
    ran(100, ago_days=15)
    ran(100, rc=1)
    ran(100, state="failed")
    ran(5)
    ran(30, pc="tower")
    assert pcs.line_speed(conn, NOW) == {("k", "lg"): 12.0, ("k", "tower"): 30.0}
    for _ in range(pcs.SPEED_KEEP):
        ran(20, ago_days=0.5)
    assert pcs.line_speed(conn, NOW)[("k", "lg")] == 20.0              # 최근 것만 본다


def test_a_tower_only_share_does_not_pull_its_kind_to_the_tower(conn):
    """배치 게이트의 두 몫은 종류가 같다 — 짧은 타워 몫의 시간이 섞이면 다른 PC 로 갈 몫이 타워를 받고 타워 몫이 그 뒤에 선다."""
    for pc, minutes, line in (("lg", 24, {"tower": True, "remote": True, "skip": []}), ("tower", 15, {"tower": True, "remote": False, "skip": []})):
        conn.execute("INSERT INTO pc_run(pc, repo, kind, caller, state, rc, queued, started, ended, line) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (pc, "demo", "nightly", "batch", "done", 0, "x", pcs._stamp(NOW - 86400 - minutes * 60), pcs._stamp(NOW - 86400), json.dumps(line)))
    conn.commit()
    assert pcs.line_speed(conn, NOW) == {("nightly", "lg"): 24.0}


# ── 작업자 PC 가 부른 것(이슈 #20676) ──

def _from(pc, action, form, now=NOW):
    tracker.set_src_pc(pc)
    try:
        code, got = pcs.handle_api(action, form, "", now=now)
    finally:
        tracker.clear_src()
    assert code == 200, got
    return got


@pytest.fixture
def two(conn, monkeypatch, tmp_path):
    """관제소(`tower`)와 작업자 `lg` 가 등록된 등록부, 등록 저장소 `demo`."""
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["edge"], "path": str(tmp_path)})
    monkeypatch.setattr(pcs, "current_board", lambda now: [dict(p) for p in BOARD])
    tracker.setting_set(conn, "line.on", "1")
    return conn


def _ask(pc, rid):
    return _from(pc, "run-turn", {"id": str(rid), "tower": "1", "remote": "1", "skip": "lg" if not pc else ""})


def test_a_worker_is_recorded_and_stands_on_its_own_seat(two):
    rid = _from("lg", "run-begin", {"repo": "demo", "kind": "k", "caller": "session"})["id"]
    assert _row(two, rid)["src_pc"] == "lg"
    assert _ask("lg", rid)["pc"] == "lg"
    pcs.run_update(two, rid, now=NOW, state="running")
    # 관제소의 자리는 비어 있다
    mine = _from("", "run-begin", {"repo": "demo", "kind": "k", "caller": "session"})["id"]
    assert _ask("", mine)["pc"] == "tower"


def test_a_row_that_runs_with_no_pc_name_holds_the_caller(two):
    rid = _from("lg", "run-begin", {"repo": "demo", "kind": "k", "caller": "session"})["id"]
    pcs.run_update(two, rid, now=NOW, state="running")
    rows = pcs.line_rows(pcs.live_runs(two, NOW), BOARD, NOW, hot_wait=0)
    assert [r["pc"] for r in rows] == ["lg"]


def test_run_turn_takes_the_asker_as_the_runner(two):
    rid = _begin(two)                       # 관제소가 세운 자리를 작업자가 받아 줄로 돌아왔다
    assert _ask("lg", rid)["pc"] == "lg"
    assert _row(two, rid)["src_pc"] == "lg"


def test_the_list_a_worker_gets_has_itself_as_local_and_no_console(two):
    got = _from("lg", "list", {})
    assert [(p["name"], p["ssh"]) for p in got["pcs"]] == [("lg", "local")]


@pytest.mark.parametrize("told", ["", "-"])
def test_the_console_gets_the_same_list_and_no_new_key(two, told):
    rid = _from(told, "run-begin", {"repo": "demo", "kind": "k", "caller": "session"})["id"]
    got = _from(told, "list", {})
    assert got["pcs"] == BOARD and _row(two, rid)["src_pc"] == ""
    assert "src_pc" not in got["runs"][0]


@pytest.mark.parametrize("action", ["list", "run-begin", "run-turn"])
def test_a_worker_that_does_not_know_its_name_is_refused(two, action):
    rid = _begin(two)
    before = _row(two, rid)
    tracker.set_src_pc("?")
    try:
        code, got = pcs.handle_api(action, {"repo": "demo", "kind": "k", "caller": "session", "id": str(rid), "tower": "1",
                                            "remote": "1", "skip": ""}, "", now=NOW)
    finally:
        tracker.clear_src()
    assert (code, got) == (400, {"error": pcs.NO_NAME, "no_name": True})
    assert _row(two, rid) == before and two.execute("SELECT COUNT(*) FROM pc_run").fetchone()[0] == 1
