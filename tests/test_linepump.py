"""줄의 펌프(`linepump`, 이슈 #20701) — 자리에 앉은 행을 대신해 차례를 묻고, 불리면 부른 쪽을 띄운다."""
import json
import os
import threading

import pytest

import config
import heavyline
import linepump
import lineseat
import linestate
import linewords
import merge_worker
import pcrun
import pcs
import sessguard
import tracker

NOW = 1_765_335_600.0
KINDS = {"far": {"cmd": ["true"], "mem_mb": 1, "needs": (), "sync": (), "env": {}, "results": False, "tower": False,
                 "here_lock": "", "usage": ""}}
KINDS["both"] = {**KINDS["far"], "tower": True}


def _pc(name, *, takes=True, codes=(), local=False, version=pcs.LINE_AGENT_MIN):
    return {"name": name, "ssh": "local" if local else f"u@{name}", "takes": takes, "reasons": [{"code": c} for c in codes],
            "sample": {"version": version}}


TOWER, LG = _pc("tower", local=True), _pc("lg")
LG_DOWN = _pc("lg", takes=False, codes=("down",))
UNSEEN = _pc("lg", takes=False, codes=("unseen",))
TOWER_OFF = _pc("tower", local=True, takes=False, codes=("off",))


class World:
    """펌프 한 회차를 도는 자리 — 띄운 것과 알린 것을 적는다. `ok` 가 거짓이면 띄우기가 실패한다."""

    def __init__(self, conn):
        self.conn, self.merges, self.jobs, self.told, self.ok = conn, [], [], [], True

    def tick(self, now=NOW, board=(TOWER, LG), conn=None):
        return linepump.tick(conn or self.conn, now, board=list(board), spawn_merge=self.spawn, launch_job=self.launch,
                             emit=lambda kind, title, **kw: self.told.append((kind, title, kw)) or True)

    def spawn(self, repo):
        self.merges.append(repo)
        return self.ok

    def launch(self, jid, rid, pc, step):
        self.jobs.append((jid, rid, pc, step))
        return self.ok

    def row(self, rid):
        return dict(self.conn.execute("SELECT * FROM pc_run WHERE id=?", (rid,)).fetchone())

    def merge(self, *, repo="demo", issue=1, state="approved", now=NOW, came=None, tower=True, remote=True, kind="both"):
        """요청 하나와 그 자리 → `(자리 id, 요청 번호)`."""
        mr = self.conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,state,created,updated) "
                               "VALUES(?,?,'b','main',?,'','')", (issue, repo, state)).lastrowid
        self.conn.commit()
        return lineseat.stand(self.conn, f"merge:{mr}", repo=repo, kind=kind, caller="merge", label=f"merge #{mr} b", issue_id=issue,
                              now=now, tower=tower, remote=remote, came=came), mr

    def job(self, step="job", *, now=NOW, key="j", kind="both", tower=True, remote=True):
        """배치 작업 하나와 그 자리 → `(자리 id, 작업 번호)`. 같은 `key` 는 같은 작업이다."""
        self.conn.execute("INSERT OR IGNORE INTO batch_job(key,name,created,updated) VALUES(?,?,'','')", (key, key))
        self.conn.commit()
        jid = self.conn.execute("SELECT id FROM batch_job WHERE key=?", (key,)).fetchone()["id"]
        return lineseat.stand(self.conn, f"{step}:{jid}", repo="demo", kind=kind, caller="batch", label=key, issue_id=None,
                              now=now, tower=tower, remote=remote), jid

    def running(self, pc, *, now=NOW, caller="session", repo="demo"):
        rid = pcs.run_begin(self.conn, repo=repo, kind="k", caller=caller, label="t", sha="", issue_id=None, now=now)
        pcs.run_update(self.conn, rid, now=now, pc=pc, state="running")
        return rid

    def attached(self, *, now=NOW, came=None, board=(TOWER, LG), caller="session"):
        """붙어 기다리는 `pc-run` 한 번의 물음 → 행 id."""
        rid = pcs.run_begin(self.conn, repo="demo", kind="k", caller=caller, label="t", sha="", issue_id=None, now=now, came=came)
        self.ask(rid, now=now, board=board)
        return rid

    def ask(self, rid, *, now, board=(TOWER, LG)):
        return pcs.run_turn(self.conn, rid, now=now, board=list(board), tower=True, remote=True, skip=())


@pytest.fixture
def w(monkeypatch, tmp_path):
    for repo in ("demo", "two", "three"):
        monkeypatch.setitem(config.MERGE_REPOS, repo, {**config.MERGE_REPOS["edge"], "path": str(tmp_path), "pcrun": {"kinds": KINDS}})
    c = tracker.connect()
    tracker.setting_set(c, "line.on", "1")
    yield World(c)
    c.close()


def test_a_called_merge_starts_that_repos_worker_once(w):
    rid, _ = w.merge()
    w.ok = False
    assert w.tick()["called"] == [] and w.merges == ["demo"] and w.row(rid)["called"] == int(NOW)
    w.ok = True
    assert w.tick(NOW + 10)["called"] == [rid]
    assert w.tick(NOW + 20) == {"called": [], "dropped": []}
    assert w.merges == ["demo", "demo"]
    assert lineseat.take(w.conn, rid, now=NOW + 30) in ("tower", "lg")
    w.tick(NOW + 40)
    assert len(w.merges) == 2


def test_a_missed_call_is_called_again(w):
    rid, _ = w.merge()
    w.tick()
    w.tick(NOW + heavyline.CALL_S + 1)
    assert w.merges == ["demo", "demo"] and w.row(rid)["called"] == int(NOW + heavyline.CALL_S + 1)


def test_two_consoles_start_one_worker_per_call(w):
    w.merge()
    start, errors = threading.Barrier(4), []

    def go():
        c = tracker.connect()
        try:
            start.wait(10)
            w.tick(conn=c)
        except BaseException as e:                       # 스레드의 예외는 시험에 안 닿는다
            errors.append(e)
        finally:
            c.close()
    threads = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert not errors and w.merges == ["demo"]


def test_a_launcher_that_blows_up_does_not_stop_the_others(w):
    a, _ = w.merge()
    b, jid = w.job()

    def boom(_repo):
        raise OSError("띄울 수 없다")
    w.spawn = boom
    assert w.tick()["called"] == [b] and [j[0] for j in w.jobs] == [jid]
    assert w.row(a)["fired"] == 0


def test_jobs_and_publishing_are_launched_with_their_ticket(w):
    a, jid = w.job(kind="far", tower=False)
    b, _ = w.job("publish", remote=False, kind="publish")
    assert w.tick()["called"] == [a, b]
    assert w.jobs == [(jid, a, "lg", ""), (jid, b, "tower", "publish")]


def test_an_asking_run_is_not_launched(w, monkeypatch):
    """`pc-run` 이 붙어 묻기 시작한 자리는 불려도 펌프가 띄우지 않는다."""
    monkeypatch.setattr(pcs, "current_board", lambda now=None: [LG])
    rid, _ = w.job()
    code, got = pcs.handle_api("run-turn", {"id": str(rid), "tower": "1", "remote": "1", "skip": ""}, "", now=NOW)
    assert (code, got["pc"]) == (200, "lg")
    assert w.tick() == {"called": [], "dropped": []} and w.jobs == []


def test_canceled_request_leaves_the_line_and_the_next_is_called(w):
    busy = w.running("lg")
    first, mr = w.merge(came=NOW - 100)
    second, _ = w.merge(repo="two")
    w.tick(board=[LG])
    tracker.merge_req_mark_if(w.conn, mr, ("approved",), "canceled")
    pcs.run_update(w.conn, busy, now=NOW, state="done", rc=0)
    assert w.tick(NOW + 10, board=[LG]) == {"called": [second], "dropped": [first]}
    assert w.row(first)["state"] == "cancelled" and w.row(first)["note"] and w.merges == ["two"]


def test_halted_repo_does_not_keep_a_pc_waiting(w):
    tracker.setting_set(w.conn, merge_worker.halt_key("demo"), "빨강")
    tracker.setting_set(w.conn, merge_worker.halt_meta_key("demo"), json.dumps({"issue": 7, "row": 1, "branch": "b", "reds": 1}))
    other, _ = w.merge(issue=1, came=NOW - 100)
    fix, _ = w.merge(issue=7)
    free, _ = w.merge(repo="two", issue=1)
    got = w.tick()
    assert got["dropped"] == [other] and sorted(got["called"]) == [fix, free]


def test_a_job_turned_off_or_deleted_leaves_the_line(w):
    off, jid = w.job()
    gone, jid2 = w.job("publish", key="k")
    w.conn.execute("UPDATE batch_job SET enabled=0 WHERE id=?", (jid,))
    w.conn.execute("DELETE FROM batch_job WHERE id=?", (jid2,))
    w.conn.commit()
    assert w.tick() == {"called": [], "dropped": [off, gone]} and w.jobs == []


def test_seats_come_back_after_the_console_was_down(w):
    first, _ = w.merge(came=NOW - 100)
    second, _ = w.merge(repo="two", now=NOW + 3600)
    assert w.tick(NOW + 3600, board=[LG])["called"] == [first]
    assert w.row(second)["called"] == 0 and w.row(second)["beat"] == int(NOW + 3600)


def test_edge_merge_gets_the_tower_only_after_two_minutes_without_any_pc(w):
    rid, _ = w.merge(kind="far", tower=False)

    def at(sec, board):
        w.tick(NOW + sec, board=board)
        return w.row(rid)["pc"], json.loads(w.row(rid)["line"])["gone"]
    assert at(0, [TOWER, LG_DOWN]) == ("", int(NOW))
    assert at(100, [TOWER, LG_DOWN]) == ("", int(NOW))
    w.running("lg", now=NOW + 110)
    assert at(110, [TOWER, LG]) == ("", 0)                              # 돌아왔다 — 붐빌 뿐이면 타워로 안 간다
    assert at(200, [TOWER, LG_DOWN]) == ("", int(NOW + 200))
    assert at(319, [TOWER, LG_DOWN]) == ("", int(NOW + 200))
    assert at(321, [TOWER, LG_DOWN])[0] == "tower"


def test_a_console_that_was_down_does_not_count_as_a_pc_that_was_down(w):
    rid, _ = w.merge(kind="far", tower=False)
    w.tick(board=[TOWER, LG_DOWN])
    w.tick(NOW + 3600, board=[TOWER, UNSEEN])
    assert w.row(rid)["pc"] == "" and json.loads(w.row(rid)["line"])["gone"] == 0          # 아직 안 잰 것은 없는 것이 아니다
    w.tick(NOW + 3610, board=[TOWER, LG_DOWN])
    assert w.row(rid)["pc"] == "" and json.loads(w.row(rid)["line"])["gone"] == int(NOW + 3610)


def test_a_seat_that_may_go_far_keeps_that_after_a_bad_round(w):
    """갈 PC 가 없던 회차가 자리를 「타워에서만」으로 바꾸지 않고, 타워를 준 회차가 그 뒤로도 타워를 주지 않는다."""
    rid, _ = w.merge(kind="far", tower=False)
    busy = w.running("tower")
    for sec in (0, 60, 121):
        pcs.run_update(w.conn, busy, now=NOW + sec)
        w.tick(NOW + sec, board=[TOWER, LG_DOWN])
    assert json.loads(w.row(rid)["line"])["tower"] is True and w.row(rid)["pc"] == ""
    pcs.run_update(w.conn, busy, now=NOW + 130, state="done", rc=0)
    lg = w.running("lg", now=NOW + 130)
    w.tick(NOW + 130)
    assert w.row(rid)["pc"] == "" and json.loads(w.row(rid)["line"])["tower"] is False
    pcs.run_update(w.conn, lg, now=NOW + 140, state="done", rc=0)
    w.tick(NOW + 140)
    assert w.row(rid)["pc"] == "lg"


def _call(w, rid, now):
    return {r["id"]: r["call"] for r in lineseat.seats(w.conn, now=now).values()}[rid]


GONE_BOARDS = [pytest.param([], id="등록부가 비었다"), pytest.param([TOWER_OFF], id="타워를 빼 뒀다"),
               pytest.param([TOWER_OFF, LG_DOWN], id="둘 다 안 받는다")]


@pytest.mark.parametrize("board", GONE_BOARDS)
@pytest.mark.parametrize("what", ["merge", "edge", "job", "publish"])
def test_a_seat_without_any_pc_is_started_out_of_turn_after_two_minutes(w, board, what):
    edge = {"kind": "far", "tower": False} if what == "edge" else {}
    rid, n = w.merge(**edge) if what in ("merge", "edge") else w.job(what, remote=what == "job")
    for sec in (0, 60, 119):
        assert w.tick(NOW + sec, board=board)["called"] == [] and _call(w, rid, NOW + sec) == "waiting"
    assert w.tick(NOW + 120, board=board)["called"] == [rid] and _call(w, rid, NOW + 120) == "blind"
    started = lambda: len(w.merges) + len(w.jobs)                              # noqa: E731
    for sec in range(130, 120 + heavyline.CALL_S, 10):                        # 못 돌고 자리에 남았다 — 회차마다 띄우지 않는다
        w.tick(NOW + sec, board=board)
    assert started() == 1 and w.told == []
    w.tick(NOW + 120 + heavyline.CALL_S, board=board)
    assert started() == 2
    assert w.merges[:1] == ["demo"] if what in ("merge", "edge") else w.jobs[0] == (n, rid, "", "publish" if what == "publish" else "")


@pytest.mark.parametrize("board", [[_pc("tower", local=True, takes=False, codes=("busy",))],
                                   [_pc("tower", local=True, takes=False, codes=("unseen",))], [TOWER_OFF, UNSEEN]])
def test_a_busy_or_unseen_pc_is_not_a_missing_one(w, board):
    busy = w.running("tower")
    seats = [w.merge()[0], w.job()[0]]
    for sec in range(0, 400, 60):
        pcs.run_update(w.conn, busy, now=NOW + sec)
        assert w.tick(NOW + sec, board=board)["called"] == []
    assert {_call(w, r, NOW + 360) for r in seats} == {"waiting"} and w.merges == w.jobs == []


@pytest.mark.parametrize("back", [TOWER, LG])
def test_a_pc_that_comes_back_takes_the_seat_into_its_turn(w, back):
    rid, _ = w.job()
    for sec in (0, 60, 120):
        w.tick(NOW + sec, board=[TOWER_OFF, LG_DOWN])
    busy = w.running(back["name"], now=NOW + 130)
    w.tick(NOW + 130, board=[back])
    assert _call(w, rid, NOW + 130) == "waiting" and not lineseat.take_blind(w.conn, rid, "", now=NOW + 130)
    pcs.run_update(w.conn, busy, now=NOW + 140, state="done", rc=0)
    assert w.tick(NOW + 140, board=[back])["called"] == [rid] and w.jobs[-1][2] == back["name"]


def test_a_seat_that_may_not_use_this_machine_waits_for_the_others(w):
    """이 머신에서 못 도는 배치 작업은 차례 없이 띄워도 갈 데가 없다."""
    rid, _ = w.job(kind="far", tower=False)
    for sec in (0, 60, 120, 180):
        assert w.tick(NOW + sec, board=[TOWER, LG_DOWN])["called"] == []
    assert _call(w, rid, NOW + 180) == "waiting"


def test_a_resting_pc_is_not_a_missing_one(w):
    rid, _ = w.job()
    w.tick(board=[LG])
    for sec in (0, 121, 242):
        assert _refuse(w, rid, NOW + sec) == "lg"
        for more in (10, 119):
            assert w.tick(NOW + sec + more, board=[LG])["called"] == [] and _call(w, rid, NOW + sec + more) == "waiting"
        w.tick(NOW + sec + 121, board=[LG])


def test_one_worker_for_all_the_stranded_requests_of_a_repo(w):
    [w.merge(issue=i) for i in (1, 2, 3)]
    w.merge(repo="two")
    for sec in (0, 60, 120, 130):
        w.tick(NOW + sec, board=[])
    assert sorted(w.merges) == ["demo", "two"]


def test_two_consoles_start_a_stranded_seat_once(w):
    w.job()
    for sec in (0, 60):
        w.tick(NOW + sec, board=[])
    start, errors = threading.Barrier(4), []

    def go():
        c = tracker.connect()
        try:
            start.wait(10)
            w.tick(NOW + 120, board=[], conn=c)
        except BaseException as e:                       # 스레드의 예외는 시험에 안 닿는다
            errors.append(e)
        finally:
            c.close()
    threads = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert not errors and len(w.jobs) == 1


def test_a_stranded_seat_that_cannot_run_for_an_hour_is_stuck(w):
    """차례 없이 띄워도 한 시간을 못 돌았으면 알린다. 이 머신에서 도는 시험을 기다리는 것이면 아니다."""
    w.merge(came=NOW - 2 * linepump.STUCK_S)
    busy = w.running("")
    last = linepump.STUCK_S + 120
    for sec in range(0, last, 60):
        pcs.run_update(w.conn, busy, now=NOW + sec)
        w.tick(NOW + sec, board=[])
    assert w.told == []
    pcs.run_update(w.conn, busy, now=NOW + last, state="done", rc=0)
    w.tick(NOW + last, board=[])
    assert len(w.told) == 1 and pcrun.NO_PC in w.told[0][2]["body"]


def test_a_repo_with_an_unmeasured_merge_leaves_the_line(w):
    """워커가 건너뛰는 저장소의 자리는 거둔다 — 불려도 안 돌아 PC 만 부름 한도까지 논다. 도는 머지(`started`)는 막힌 것이 아니다."""
    a, _ = w.merge()
    b, _ = w.merge(repo="two")
    c, _ = w.job()
    for repo, state in (("demo", "uncertain"), ("two", "started")):
        w.conn.execute("INSERT INTO work(kind,payload,state,executor_id,created,updated) VALUES('merge_local',?,?,?,'','')",
                       (json.dumps({"repo": repo, "request": 9}), state, linepump.work.LOCAL_EXECUTOR))
    w.conn.commit()
    got = w.tick()
    assert got["dropped"] == [a] and sorted(got["called"]) == [b, c] and w.merges == ["two"]


def test_tower_only_seats_never_go_far(w):
    rid, _ = w.job("publish", kind="publish", remote=False)
    w.running("tower")
    w.tick()
    assert w.row(rid)["pc"] == ""


def test_an_old_agent_and_the_off_switch_keep_a_seat_home(w):
    rid, _ = w.job()
    busy = w.running("tower")
    w.tick(board=[TOWER, _pc("lg", version=pcs.LINE_AGENT_MIN - 1)])
    assert w.row(rid)["pc"] == ""
    open(config.PCRUN_OFF, "w").close()
    w.tick(NOW + 10)
    assert w.row(rid)["pc"] == ""
    pcs.run_update(w.conn, busy, now=NOW + 20, state="done", rc=0)
    w.tick(NOW + 20)
    assert w.row(rid)["pc"] == "tower"


def test_turning_the_line_off_releases_everyone(w):
    a, _ = w.merge()
    b, _ = w.merge(issue=2)
    c, jid = w.job()
    d, _ = w.job("publish", kind="publish", remote=False)
    attached = w.attached(board=[])
    tracker.setting_set(w.conn, "line.on", "0")
    assert w.tick() == {"called": [], "dropped": [a, b, c, d]}
    assert [w.row(r)["state"] for r in (a, b, c, d, attached)] == ["cancelled"] * 4 + ["queued"]
    assert w.row(a)["note"] == "줄이 꺼졌다"
    assert w.merges == ["demo"] and w.jobs == [(jid, 0, "", ""), (jid, 0, "", "publish")]
    assert w.tick(NOW + 10) == {"called": [], "dropped": []} and len(w.jobs) == 2


def test_an_attached_run_first_in_line_keeps_its_pc(w):
    front = w.attached(came=NOW - 100, board=[], caller="batch")
    back, _ = w.job()
    assert w.tick(board=[LG])["called"] == []
    assert w.row(back)["pc"] == "" and w.ask(front, now=NOW + 1, board=[LG])["pc"] == "lg"


def _refuse(w, rid, now):
    """머지 워커가 부름을 집었는데 그 PC 가 거절했다 — `pc-run` 이 원장을 줄로 되돌린다."""
    pc = lineseat.take(w.conn, rid, now=now)
    assert pc
    pcs.run_update(w.conn, rid, now=now, state="queued", pc="")
    return pc


@pytest.mark.parametrize("how", ["pc-run", "back"])
def test_a_pc_that_refused_rests_for_two_minutes(w, how):
    rid, _ = w.merge(came=NOW - 100)
    w.tick(board=[LG])
    if how == "pc-run":
        assert _refuse(w, rid, NOW) == "lg"
    else:
        assert lineseat.take(w.conn, rid, now=NOW) == "lg"
        lineseat.back(w.conn, rid, "자리가 없다", now=NOW)
    for sec in (10, 60, 119):
        assert w.tick(NOW + sec, board=[LG])["called"] == []
    assert w.row(rid)["pc"] == "" and w.row(rid)["came"] == int(NOW - 100)
    assert w.tick(NOW + 121, board=[LG])["called"] == [rid] and w.row(rid)["pc"] == "lg"


def test_the_other_pc_is_called_while_one_rests(w):
    rid, _ = w.merge(came=NOW - 100)
    w.tick()
    first = _refuse(w, rid, NOW)
    assert w.tick(NOW + 10)["called"] == [rid]
    second = w.row(rid)["pc"]
    assert {first, second} == {"tower", "lg"}
    _refuse(w, rid, NOW + 10)
    w.tick(NOW + 60)
    assert w.row(rid)["pc"] == "" and w.row(rid)["came"] == int(NOW - 100)       # 둘 다 쉰다
    w.tick(NOW + 121)
    assert w.row(rid)["pc"] == first


def test_a_missed_call_is_not_a_refusal(w):
    rid, _ = w.merge()
    w.tick(board=[LG])
    late = NOW + heavyline.CALL_S + 1
    assert w.tick(late, board=[LG])["called"] == [rid] and w.row(rid)["called"] == int(late)


def test_a_refusal_is_not_a_missing_pc(w):
    """다른 PC 가 거절만 했으면 그 PC 는 있다 — 2분이 지나도 타워를 주지 않고 그 PC 를 다시 부른다."""
    rid, _ = w.merge(kind="far", tower=False)
    w.tick()
    for sec in (0, 121, 242):
        assert _refuse(w, rid, NOW + sec) == "lg"
        for more in (10, 60, 119):
            w.tick(NOW + sec + more)
            assert w.row(rid)["pc"] == "" and json.loads(w.row(rid)["line"])["gone"] == 0
        w.tick(NOW + sec + 121)
        assert w.row(rid)["pc"] == "lg"


@pytest.mark.parametrize("change", ["attached", "refused"])
def test_a_seat_that_changed_hands_mid_round_is_left_alone(w, monkeypatch, change):
    """펌프가 행을 읽은 뒤 차례를 묻기 앞에 `pc-run` 이 붙었거나 거절이 적혔다 — 묵은 물음은 아무것도 안 바꾼다."""
    monkeypatch.setattr(pcs, "current_board", lambda now=None: [])
    rid, _ = w.job()
    real, seen = linepump._ask, []

    def ask(row, *a):
        got = real(row, *a)
        if change == "attached":
            pcs.handle_api("run-turn", {"id": str(rid), "tower": "0", "remote": "1", "skip": "x1"}, "", now=NOW + 1)
        else:
            pcs.run_update(w.conn, rid, now=NOW + 1, pc="lg")
            pcs.run_update(w.conn, rid, now=NOW + 1, state="queued", pc="")
        seen.append(w.row(rid))
        return got
    monkeypatch.setattr(linepump, "_ask", ask)
    assert w.tick() == {"called": [], "dropped": []}
    assert seen == [w.row(rid)] and w.jobs == []


def test_a_failed_release_leaves_a_line(w, capsys):
    w.merge()
    _, jid = w.job("publish", kind="publish", remote=False)
    tracker.setting_set(w.conn, "line.on", "0")
    w.ok = False
    w.tick()
    lines = [x for x in capsys.readouterr().err.splitlines() if x.startswith("linepump:")]
    assert len(lines) == 2 and "demo" in lines[0] and f"publish:{jid}" in lines[1]


def test_the_stuck_mark_waits_for_the_alert(w):
    """알림이 터지면 표지를 안 남겨 다음 회차가 다시 알린다. 돌려준 값이 거짓(조용시간, 중복)이면 알린 것으로 친다."""
    rid = w.attached(came=NOW - linepump.STUCK_S - 60, board=[])
    seen = []

    def go(now, result):
        def emit(*_a, **_k):
            seen.append(w.row(rid)["note"])
            if isinstance(result, Exception):
                raise result
            return result
        linepump.tick(w.conn, now, board=[LG], spawn_merge=w.spawn, launch_job=w.launch, emit=emit)
    go(NOW, OSError("못 보냈다"))
    assert w.row(rid)["note"] == ""
    go(NOW + 10, False)
    go(NOW + 20, True)
    assert seen == ["", ""] and linepump.TOLD in w.row(rid)["note"]


def test_one_refusal_of_an_old_request_is_not_stuck(w):
    """오래된 요청이 방금 줄에 서서 한 번 거절당한 것은 줄이 멈춘 것이 아니다. 줄에 선 채 한 시간을 거절당했으면 멈춘 것이다."""
    rid, _ = w.merge(came=NOW - 2 * linepump.STUCK_S)
    w.tick(board=[LG])
    _refuse(w, rid, NOW)
    w.tick(NOW + 10, board=[LG])
    assert w.told == []
    late = NOW + linepump.STUCK_S + 60
    w.tick(late, board=[LG])
    _refuse(w, rid, late)
    w.tick(late + 10, board=[LG])
    assert len(w.told) == 1 and "lg 가 거절했다" in w.told[0][2]["body"]


def test_stuck_front_is_told_once(w):
    old = NOW - linepump.STUCK_S - 60
    rid = w.attached(came=old, board=[])
    w.tick(board=[LG])
    w.tick(NOW + 10, board=[LG])
    assert len(w.told) == 1
    kind, title, kw = w.told[0]
    assert (kind, title, kw["dedup"]) == ("batch", "무거운 시험 줄이 멈췄다", f"line-stuck:{rid}")
    assert (kw["prio"], kw["about"], kw["gist"]) == (4, "무거운 시험 줄", "무거운 시험 줄의 맨 앞이 한 시간 넘게 못 떠난다")
    assert kw["url"].endswith("/infra/pc") and "61분" in kw["body"] and "lg" in kw["body"]


def test_no_pc_at_all_is_stuck_too(w):
    w.attached(came=NOW - linepump.STUCK_S - 60, board=[])
    w.tick(board=[LG_DOWN])
    assert len(w.told) == 1 and pcrun.NO_PC in w.told[0][2]["body"]


def test_waiting_for_a_running_test_is_not_stuck(w):
    old = NOW - linepump.STUCK_S - 60
    front = w.attached(came=old, board=[])
    busy = w.running("lg")
    w.tick(board=[LG])
    assert w.told == []
    pcs.run_update(w.conn, busy, now=NOW + 5, state="done", rc=0)        # 방금 비었다 — 붙어 있는 쪽이 곧 묻는다
    w.tick(NOW + 6, board=[LG])
    assert w.told == [] and w.row(front)["note"] == ""


def test_the_same_repos_running_merge_is_not_stuck(w):
    w.running("tower", caller="merge")
    w.merge(came=NOW - linepump.STUCK_S - 60)
    w.tick()
    assert w.told == [] and w.merges == []


def test_a_console_that_has_not_looked_yet_is_not_stuck(w):
    w.attached(came=NOW - linepump.STUCK_S - 60, board=[])
    w.tick(board=[_pc("lg", takes=False, codes=("unseen",))])
    assert w.told == []


def test_an_edge_merge_about_to_get_the_tower_is_not_stuck(w):
    w.merge(kind="far", tower=False, came=NOW - linepump.STUCK_S - 60)
    w.tick(board=[TOWER, LG_DOWN])
    assert w.told == []


def _here(monkeypatch, *, live=True):
    calls = []
    monkeypatch.setattr(linepump, "_live_db", lambda _db: live)
    monkeypatch.setattr(pcs, "current_board", lambda now=None: calls.append(now) or [TOWER, LG])
    return calls


def test_a_round_reads_the_board_only_when_the_line_is_on(w, monkeypatch, _isolate_merge_worker_spawn):
    asked = _here(monkeypatch)
    tracker.setting_set(w.conn, "line.on", "0")
    linepump.one_round(NOW)
    rid, _ = w.merge()
    linepump.one_round(NOW)
    assert asked == [] and w.row(rid)["state"] == "cancelled" and len(_isolate_merge_worker_spawn) == 1
    assert not os.path.exists(pcrun.line_mark())
    tracker.setting_set(w.conn, "line.on", "1")
    linepump.one_round(NOW)
    assert asked == [NOW] and os.path.exists(pcrun.line_mark())      # 맨 `pytest` 가 보는 표지
    tracker.setting_set(w.conn, "line.on", "0")
    linepump.one_round(NOW)
    assert not os.path.exists(pcrun.line_mark())


@pytest.mark.parametrize("why", ["다른 PC", "사본 DB"])
def test_only_the_owner_with_the_live_db_pumps(w, monkeypatch, why):
    _here(monkeypatch, live=why != "사본 DB")
    if why == "다른 PC":
        monkeypatch.setattr(linepump.owner, "state", lambda: linepump.owner.Owner(False, 1, "x1", ""))
    rid, _ = w.merge()
    linepump.one_round(NOW)
    assert w.row(rid)["called"] == 0


def test_line_flags_say_where_a_kind_may_go():
    board = [TOWER, LG, _pc("x1"), _pc("old", version=1)]
    spec = {**KINDS["far"], "env": {"JAVA_HOME": "site:jdk"}, "sync": ("seed",)}
    table = {"pcrun.env": {"lg": {"jdk": "/j"}}, "pcrun.sync": {"seed": "/s"}}

    def flags(**over):
        return pcrun.line_flags(spec, board, "demo", lambda k, d=None: {**table, **over}.get(k, d), tower=False)
    assert flags() == {"tower": False, "remote": True, "skip": ["old", "x1"]}
    assert flags(**{"pcrun.sync": {}})["remote"] is False
    assert flags(**{"pcrun.env": {}})["remote"] is False
    open(config.PCRUN_OFF, "w").close()
    assert flags()["remote"] is False


def test_a_copied_db_is_not_the_live_one(tmp_path):
    assert linepump._live_db(linepump.wdhome.path("tracker.db"))
    assert not linepump._live_db(str(tmp_path / "copy.db"))


@pytest.mark.parametrize("skip", ["next", "wait"])
def test_a_home_that_is_away_does_not_hold_a_pc_for_its_merge(w, monkeypatch, skip):
    """집이 끊긴 저장소의 자리는 시험 PC 를 안 부른다 — 뒤의 저장소가 바로 가고, 이어지면 제 차례로 돌아온다(이슈 #20676)."""
    tracker.setting_set(w.conn, "line.skip", skip)
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["demo"], "home": "w1", "deploy": None})
    gone = {"w1": "w1 가 닿지 않는다"}
    monkeypatch.setattr(sessguard, "away_why", lambda pc: gone.get(pc, ""))
    board = (TOWER, LG, _pc("w1", takes=False, codes=("down",)))
    away, _ = w.merge(repo="demo", kind="far", tower=False)
    good, _ = w.merge(repo="two", kind="far", tower=False, issue=2)
    w.tick(board=board)
    assert w.merges == ["two"] and w.row(good)["pc"] == "lg" and not w.row(away)["called"]
    for t in range(10, 2 * pcs.RUN_STALE_S, 10):
        w.tick(NOW + t, board=board)
    assert "demo" not in w.merges and w.row(away)["pc"] == ""
    line = linestate.read(w.conn, NOW + 2 * pcs.RUN_STALE_S - 10, list(board))
    said = linewords.why(next(r for r in line["waiting"] if r["repo"] == "demo"), line)
    assert said["text"] == "w1 이 닿지 않아 머지가 섰다"
    pcs.run_update(w.conn, good, now=NOW + 700, state="done", rc=0)
    gone.clear()
    w.tick(NOW + 710, board=board)
    assert w.merges[-1] == "demo" and w.row(away)["pc"] == "lg" and w.row(away)["came"] == NOW
    rows = pcs.line_rows(pcs.live_runs(w.conn, NOW + 710), list(board), NOW + 710, hot_wait=0)
    assert not any(r.get("away") for r in rows)


@pytest.mark.parametrize("code", ["closed", "auth"])
def test_a_home_that_takes_no_tests_merges_out_of_turn_even_while_the_hub_does(w, monkeypatch, code):
    """머지의 「이 머신」은 저장소의 집이다 — 관제소 PC 가 비었다고 갈 데가 있는 것이 아니다."""
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["demo"], "home": "w1", "deploy": None})
    monkeypatch.setattr(sessguard, "away_why", lambda pc: "")
    board = (TOWER, _pc("w1", takes=False, codes=(code,)))
    rid, _ = w.merge(remote=False)
    for sec in (0, 60, 119):
        assert w.tick(NOW + sec, board=board)["called"] == []
    assert w.tick(NOW + 120, board=board)["called"] == [rid] and w.merges == ["demo"]


def test_an_away_front_does_not_hide_a_stuck_seat_behind_it(w, monkeypatch):
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["demo"], "home": "w1", "deploy": None})
    monkeypatch.setattr(sessguard, "away_why", lambda pc: "w1 가 닿지 않는다")
    w.merge(repo="demo", kind="far", tower=False)
    later, board = NOW + 2 * linepump.STUCK_S, (TOWER, LG_DOWN)

    def stuck():
        w.conn.execute("UPDATE pc_run SET beat=?", (int(later),))      # 펌프가 돌아 소식이 새것인 자리
        w.conn.commit()
        return linepump.stuck(w.conn, later, list(board), "batch", 0)
    assert stuck() is None
    job, _ = w.job(kind="far", tower=False)
    assert stuck()["row"]["id"] == job


def _away_homes(w, monkeypatch, *repos_):
    for repo in repos_:
        monkeypatch.setitem(config.MERGE_REPOS, repo, {**config.MERGE_REPOS[repo], "home": "w1", "deploy": None})
    gone = {"w1": "w1 에 닿지 않는다"}
    monkeypatch.setattr(sessguard, "away_why", lambda pc: gone.get(pc, ""))
    return gone


def _note_row(kw):
    return {"id": 1, "kind": "blocked", "dedup": kw["dedup"], "title": "", "url": "", "issue_id": None}


def test_a_merge_standing_for_an_away_home_is_told_once_per_home_and_taken_back(w, monkeypatch):
    """집이 끊겨 선 머지는 한 시간 뒤 집마다 한 번 알린다 — 자리가 없는 요청도 든다. 다시 움직이면 거둔다(이슈 #20676)."""
    import retract
    gone = _away_homes(w, monkeypatch, "demo", "two")
    w.merge(repo="demo", kind="far", tower=False)
    w.conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,state,created,updated) VALUES (2,'two','b2','main','approved','','')")
    w.conn.commit()
    w.tick(board=[TOWER, LG])
    w.tick(NOW + linepump.STUCK_S - 10, board=[TOWER, LG])
    assert w.told == []
    w.tick(NOW + linepump.STUCK_S + 10, board=[TOWER, LG])
    w.tick(NOW + linepump.STUCK_S + 20, board=[TOWER, LG])
    assert len(w.told) == 1
    kind, title, kw = w.told[0]
    assert (kind, title) == ("blocked", "머지가 섰다")
    assert all(x in kw["body"] for x in ("w1", "demo", "two", "pc-link status")), kw["body"]
    assert retract.resolved(w.conn, _note_row(kw), "", {}) is False
    gone.clear()
    w.tick(NOW + linepump.STUCK_S + 30, board=[TOWER, LG])
    assert retract.resolved(w.conn, _note_row(kw), "", {}) is True
    gone["w1"] = "w1 에 닿지 않는다"                      # 또 끊기면 한 시간을 새로 재고 새 알림이다
    w.tick(NOW + 2 * linepump.STUCK_S, board=[TOWER, LG])
    assert len(w.told) == 1
    w.tick(NOW + 3 * linepump.STUCK_S + 10, board=[TOWER, LG])
    assert len(w.told) == 2 and w.told[1][2]["dedup"] != kw["dedup"]


def test_a_repo_that_grew_a_deploy_is_told_how_to_move_back_even_with_the_line_off(w, monkeypatch):
    _away_homes(w, monkeypatch, "demo").clear()
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["demo"], "deploy": ["true"]})
    tracker.setting_set(w.conn, "line.on", "0")
    w.merge(repo="demo")
    w.tick(board=[])
    w.tick(NOW + linepump.STUCK_S + 10, board=[])
    assert len(w.told) == 1 and "bin/pc home demo" in w.told[0][2]["body"]


def test_no_request_waiting_is_nothing_to_tell(w, monkeypatch):
    _away_homes(w, monkeypatch, "demo")
    w.tick(board=[TOWER, LG])
    w.tick(NOW + linepump.STUCK_S + 10, board=[TOWER, LG])
    assert w.told == []
