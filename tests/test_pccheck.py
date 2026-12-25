"""등록한 PC 의 점검(이슈 #20730) — `pccheck`. ssh 는 부르지 않는다(`pcs.call` 을 갈아 끼운다)."""
import threading

import pccheck
import pcagent
import pcs
import pytest

GB = 1 << 30
STAT = {"ok": True, "version": pcagent.AGENT_VERSION, "nproc": 8, "load": [0, 0, 0], "mem": {"total": 16 * GB, "avail": 8 * GB}, "home": {"free": 100 * GB, "size": 200 * GB},
        "accepting": True, "python": "3.12.3", "addrs": []}
PROBE = {"python": "3.12.3", "python_ok": True, "git": "/g", "claude": "", "token": {"exists": False}, "api_key_env": True, "user_manager": True,
         "console": {"ok": False, "err": "CERTIFICATE_VERIFY_FAILED"}}
ROW = {"name": "a", "ssh": "me@a.example", "slots": 2, "jobs": "run", "session_slots": 0, "only_on_power": 0, "only_on_net": ""}


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def call(target, words, **_kw):
        seen.append(words)
        return pcs.Reply("ok", {"stat": STAT, "probe": PROBE, "seed-has": {"ok": True, "has": words[-1] != "two"}}[words[0]], "")
    monkeypatch.setattr(pcs, "call", call)
    return seen


def test_check_runs_the_three_verbs_and_keeps_the_seed_answers(calls):
    got = pccheck.check(ROW, [("one", "/x"), ("two", "/y")])
    assert [w[0] for w in calls] == ["stat", "probe", "seed-has", "seed-has"] and got["seeds"] == {"one": "seeded", "two": "none"}
    assert not got["ok"] and [g[0] for g in pccheck.split(got["lines"])[0]] == ["✘ 씨앗이 없다(two) — 심기 전에는 pc-run 이 이 PC 로 보내지 않는다"]


def test_a_dead_pc_is_asked_once(monkeypatch):
    seen = []
    monkeypatch.setattr(pcs, "call", lambda t, w, **k: seen.append(w) or pcs.Reply("conn", None, "No route to host"))
    got = pccheck.check(ROW, [("one", "/x")])
    assert seen == [["stat"]] and got["stat"] == "conn" and got["probe"] is None and "닿지 않는다" in got["lines"][1]


def test_every_failure_carries_a_fix(calls, monkeypatch):
    """모자란 것마다 고치는 법이 딸린다 — `$` 명령이나 `→` 글."""
    bad = {**STAT, "home": {"free": 1 * GB, "size": 200 * GB}, "mains": False}
    probes = ({**PROBE, "python_ok": False, "git": "", "user_manager": False}, {**PROBE, "console": None}, {**PROBE, "token": {"exists": True, "mode": "0644"}}, None)
    for st in (bad, {**STAT, "home": {}}, {**STAT, "version": 1}):
        for probe in probes:
            monkeypatch.setattr(pcs, "call", lambda t, w, st=st, probe=probe, **k: pcs.Reply(
                "ok", st, "") if w[0] == "stat" else pcs.Reply("ok" if probe else "timeout", probe, ""))
            got = pccheck.check({**ROW, "jobs": "session", "only_on_power": 1, "only_on_net": "192.0.2.0/24"})
            groups = pccheck.split(got["lines"])[0]
            assert len(groups) >= 3 and all(tail for _head, tail in groups), groups
    for kind in ("nokey", "resolve", "conn", "timeout", "hostkey", "auth", "agent"):
        monkeypatch.setattr(pcs, "call", lambda t, w, kind=kind, **k: pcs.Reply(kind, None, "x"))
        assert all(tail for _h, tail in pccheck.split(pccheck.check(ROW)["lines"])[0]), kind


def test_session_items_say_they_are_for_later_until_linked(calls):
    row = {**ROW, "jobs": "session"}
    assert pcs.CHECK_SESSION_NOTE in pccheck.check(row)["lines"] and pcs.CHECK_SESSION_NOTE not in pccheck.check({**row, "session_up": True})["lines"]
    assert calls[1][0] == "probe" and len(calls[1]) == 2                    # 세션 PC 만 관제소 주소를 함께 묻는다
    assert pcs.CHECK_SESSION_NOTE not in pccheck.check(ROW)["lines"]


class Fake:
    def __init__(self, **kw):
        self.rows, self.now, self.asked, self.states = [dict(ROW)], 0.0, [], {"a": {"kind": "ok"}}
        self.answer, self.seeds = {"ok": True, "stat": "ok", "lines": [], "probe": {}, "probe_err": "", "seeds": {}}, []
        self.k = pccheck.Keeper(rows_fn=lambda: self.rows, seeds_fn=lambda: self.seeds, check_fn=self.check, states_fn=lambda: self.states, clock=lambda: self.now,
                                wall=lambda: 1000.0 + self.now, **kw)

    def check(self, row, seeds):
        self.asked.append(row["ssh"])
        return {**self.answer, "ssh": row["ssh"]}


def test_kick_does_nothing_until_the_thread_is_on():
    f = Fake()
    assert f.k.kick("a") is False and f.asked == [] and f.k.view() == {} and pccheck.KEEPER.on is False


def test_the_answer_of_an_older_save_is_dropped():
    f = Fake()
    old, new = f.k._start("a"), f.k._start("a")
    f.k._one("a", old)
    assert f.k.view()["a"]["busy"] and f.k.view()["a"]["at"] is None
    f.rows[0]["ssh"] = "me@new.example"
    f.k._one("a", new)
    got = f.k.view()["a"]
    assert not got["busy"] and got["ssh"] == "me@new.example"


def test_kick_checks_in_its_own_thread():
    f, gate = Fake(), threading.Event()
    f.k.on, was = True, f.check
    f.k._check = lambda row, seeds: gate.wait(10) and was(row, seeds)
    assert f.k.kick("a") and f.k.view()["a"]["busy"]
    gate.set()
    for t in threading.enumerate():
        if t.name == "pc-check":
            t.join(10)
    assert f.k.view()["a"]["busy"] is False and f.asked == ["me@a.example"]


def test_a_crash_ends_the_wait_and_a_deleted_pc_leaves(capsys):
    f = Fake()
    f.k._check = lambda *_a: 1 / 0
    f.k._one("a", f.k._start("a"))
    got = f.k.view()["a"]
    assert not got["busy"] and got["lines"][0] == "✘ 점검을 못 마쳤다(ZeroDivisionError)" and "ZeroDivisionError" in capsys.readouterr().err
    f.rows = []
    f.k._one("a", f.k._start("a"))
    assert f.k.view() == {}


def test_a_locked_db_does_not_leave_the_pc_busy(monkeypatch, capsys):
    """등록부도 못 읽은 점검이 「점검하는 중」을 남기면 콘솔을 다시 띄울 때까지 안 풀린다."""
    f = Fake()

    def locked():
        raise pcs.sqlite3.OperationalError("database is locked")
    f.k._rows = locked
    f.k._one("a", f.k._start("a"))
    got = f.k.view()["a"]
    assert not got["busy"] and got["ssh"] is None and "OperationalError" in got["lines"][0] and capsys.readouterr().err
    import pc_view
    p = {"name": "a", "ssh": "me@a.example"}
    assert "점검을 못 마쳤다" in pc_view.check_body("T", p, got, 2000.0)
    f.k._rows = lambda: f.rows
    assert f.k.due(0.0) == ["a"]                                            # 고리가 바로 다시 본다

    def no_thread(*_a, **_k):
        raise RuntimeError("can't start new thread")
    f.k.on = True
    monkeypatch.setattr(pccheck.threading, "Thread", no_thread)
    assert f.k.kick("a") is False and f.k.view()["a"]["busy"] is False


def test_due_only_asks_reachable_pcs_and_not_too_often():
    f = Fake()
    for kind in (None, "auth", "hostkey", "conn"):
        f.states = {"a": {"kind": kind}} if kind else {}
        assert f.k.due(0.0) == [], kind
    f.states = {"a": {"kind": "ok"}}
    f.k.turn()
    assert f.asked == ["me@a.example"] and f.k.due(pccheck.FRESH_S - 1) == [] and f.k.due(pccheck.FRESH_S) == ["a"]
    f.seeds = [("one", "/x")]
    assert f.k.due(1.0) == ["a"]                                            # 새로 선언한 저장소의 씨앗을 안 봤다
    f.seeds, f.rows[0]["ssh"] = [], "me@new.example"
    assert f.k.due(1.0) == ["a"]                                            # 옛 주소의 답이다
    f.answer = {**f.answer, "ok": False}
    f.k.turn()
    assert f.k.due(pccheck.RETRY_S - 1) == [] and f.k.due(pccheck.RETRY_S) == ["a"]
