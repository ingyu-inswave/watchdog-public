"""무거운 시험 한 줄의 원장 쪽(이슈 #20701, 설계 4.1·4.4) — 새 칸, 차례 주기(`run_turn`), API, 설정. 판정 자체는 `test_heavyline.py`."""
import sqlite3
import threading

import pytest

import config
import heavyline
import pcs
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
    new = ("came", "called", "waited", "line")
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
    assert list(rows[0])[-4:] == list(new)
    assert [rows[0][k] for k in new] == [0, 0, 0, ""]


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
