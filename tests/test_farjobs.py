"""배치의 자리와 작업자의 몸통 틀(이슈 #20676 판 6) — 관제소는 보내고 물어 이력을 채우고, 작업자는 떨어진 프로세스에서 돈다."""
import json
import os
import re
import subprocess
import sys
import threading
import time
import types

import pytest

import batch
import claude_run
import config
import errand
import farjobs
import merge_queue
import mirror
import notify
import owner
import pcs
import pubgate
import sessguard
import sitecfg
import tracker
import wdhome

NOW = "2026-12-28 10:30:00"         # 월요일
ID = "0123456789abcdef" * 2


# ── 자리 ────────────────────────────────────────────────────────────────────

_JOBS = """
import json, sys
import batch, farjobs, plugin_registry
plugin_registry.load_headless(("batch",), plugins_dir=sys.argv[1])
print(json.dumps([{k: {"where": i.get("where"), "plugin": i.get("plugin"), "why": farjobs.place_error(i)} for k, i in batch.CATALOG.items()},
                  sorted(map(list, plugin_registry.HEADLESS_FAILED))]))
"""


def _shipped(tmp_path, plugins):
    """폴더 `plugins` 의 플러그인을 이름을 안 적고 모두 켜서 등록한 배치 목록 — (배치 전부, 못 실은 것). 등록은 되돌릴 수 없어 자식 프로세스에서 한다."""
    names = sorted(d for d in os.listdir(plugins) if os.path.isfile(os.path.join(plugins, d, "plugin.py")))
    env = dict(os.environ, HOME=str(tmp_path), WATCHDOG_TRACKER_DB=str(tmp_path / "jobs.db"), WATCHDOG_PLUGINS=",".join(names),
               WATCHDOG_PLUGIN_PATH="", PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, "-c", _JOBS, str(plugins)], env=env, cwd=os.path.dirname(batch.__file__), capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    items, failed = json.loads(p.stdout.strip().splitlines()[-1])
    return names, items, failed


def test_every_shipped_job_says_where_it_runs(tmp_path):
    names, items, failed = _shipped(tmp_path, os.path.join(os.path.dirname(batch.__file__), "plugins"))
    ours = {n for n in pubgate.PROJECT_PLUGINS if n in names}           # 발행본은 프로젝트 플러그인을 뺀다 — 있는 트리에서는 그 배치까지 본다
    assert failed == [] and {"apirun", "google"} <= set(names)
    assert {"google", *ours} <= {i.get("plugin") for i in items.values()}               # 플러그인의 배치까지 실렸다
    assert {k for k, i in items.items() if i["where"] is None} == set()
    assert {k: i["why"] for k, i in items.items() if i["why"]} == {}
    assert {k for k, i in items.items() if i["where"] == "each"} == {"tmp-sweep", "retention-measure", "stray-procs"}


def test_net_sees_a_new_plugin_that_forgot_the_place(tmp_path):
    """이름을 모르는 플러그인이 자리를 안 적은 배치를 새로 더해도 위 시험이 읽는 목록에 자리 없이 선다."""
    (tmp_path / "plugins" / "newone").mkdir(parents=True)
    (tmp_path / "plugins" / "newone" / "plugin.py").write_text(
        'def register(reg):\n    reg.batch("newone-a", {"name": "a", "action": "command", "run": "newone_a"}, run=lambda: (True, ""))\n')
    _names, items, failed = _shipped(tmp_path, tmp_path / "plugins")
    assert failed == [] and {k for k, i in items.items() if i["where"] is None} == {"newone-a"}


@pytest.mark.parametrize("item, ok", [
    ({"action": "command"}, True), ({"action": "command", "where": "each"}, True), ({"action": "command", "where": "res:license"}, True),
    ({"action": "session", "where": "home"}, True), ({"action": "session", "where": "each"}, False), ({"action": "session", "where": "res:x"}, False),
    ({"action": "command", "where": "w1"}, False), ({"action": "command", "where": None}, False), ({"action": "command", "where": "res:"}, False)])
def test_place(item, ok):
    assert (farjobs.place_error(item) == "") is ok


def test_plugin_without_a_place_still_registers_with_a_warning(capsys):
    import plugin_registry
    reg = plugin_registry.Reg("zz")
    reg.batch("zz-a", {"name": "a", "action": "command", "run": "zz_a"}, run=lambda: (True, ""))
    assert "zz-a" in capsys.readouterr().err
    reg.batch("zz-b", {"name": "b", "action": "command", "run": "zz_b", "where": "console"}, run=lambda: (True, ""))
    assert capsys.readouterr().err == ""
    for where in ("each", "res:x"):         # push 뒤에 뜨는 것은 회차가 아니라 다른 PC 로 안 간다
        with pytest.raises(ValueError):
            reg.batch("zz-p", {"name": "p", "action": "command", "run": "zz_p", "where": where}, run=lambda: (True, ""), trigger="push")
    reg.batch("zz-p", {"name": "p", "action": "command", "run": "zz_p", "where": "console"}, run=lambda: (True, ""), trigger="push")
    with pytest.raises(ValueError):
        reg.batch("zz-c", {"name": "c", "action": "command", "run": "zz_c", "where": "w1"}, run=lambda: (True, ""))


# ── 관제소 쪽 ────────────────────────────────────────────────────────────────

class Far:
    """작업자들 — 부탁의 답을 시험이 정한다."""

    def __init__(self):
        self.asked, self.answer, self.ends, self.lost = [], {}, {}, {}

    def call(self, pc, name, args, *, id="", timeout=None):
        self.asked.append((pc, name, args))
        if name == "job_run":
            assert id == args["id"] and re.fullmatch(r"[0-9a-f]{32}", id)
            if e := self.answer.get(pc):
                raise e
            return {}
        return {"results": {i: self.ends[i] for i in args["ids"] if i in self.ends}}

    def sent(self, name="job_run"):
        return [(pc, a) for pc, n, a in self.asked if n == name]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """세션 PC 둘(w1, w2)과 시험만 하는 PC 하나(t1)가 이어진 관제소에 `each` 잡 하나."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    for name, ssh, jobs in (("home", "local", "session"), ("w1", "u@w1", "session"), ("w2", "u@w2", "session"), ("t1", "u@t1", "run")):
        conn.execute("INSERT INTO pc(name,ssh,jobs,created,updated) VALUES(?,?,?,'','')", (name, ssh, jobs))
    conn.commit()
    far = Far()
    ran = []
    monkeypatch.setattr(mirror, "pcs", lambda: ["t1", "w1", "w2"])
    monkeypatch.setattr(sessguard, "away_why", lambda pc: far.lost.get(pc, ""))
    monkeypatch.setattr(errand, "call", far.call)
    monkeypatch.setattr(errand, "_LOCK", str(tmp_path / "used"))        # 아직 아무 데도 부탁한 적이 없는 관제소
    monkeypatch.setattr(batch, "_ensure_plugin_jobs", lambda: None)
    monkeypatch.setattr(batch, "ensure_catalog_seed", lambda *a: None)
    monkeypatch.setattr(batch, "ensure_catalog_jobs", lambda *a: [])
    monkeypatch.setattr(batch, "CATALOG", {"zz-far": {"name": "먼 잡", "action": "command", "run": "zz_far", "where": "each"}})
    monkeypatch.setitem(batch.RUNNERS, "zz_far", lambda: ran.append(1) or (True, "여기서 함"))
    monkeypatch.setattr(farjobs, "JOBS", {})
    farjobs.register("zz-far", carry=lambda: {"rule": 7}, far=lambda v: (True, ""), wall=120)
    alarms = []
    monkeypatch.setattr(notify, "emit", lambda *a, **k: alarms.append((a, k)))
    jid = conn.execute("INSERT INTO batch_job(key,name,catalog_key,action,enabled,created,updated) VALUES('zz-far','먼 잡','zz-far','command',1,'','')").lastrowid
    conn.execute("INSERT INTO batch_schedule(job_id,dow,at,created,updated) VALUES(?,'*','10:20','2026-12-01','2026-12-01')", (jid,))
    conn.commit()
    yield types.SimpleNamespace(conn=conn, far=far, jid=jid, ran=ran, alarms=alarms,
                                rows=lambda: {r["pc"]: r for r in reversed(tracker.batch_runs(conn, job_id=jid))},
                                word=lambda r: batch._run_word(tracker.batch_job(conn, jid), r))
    conn.close()


def later(minutes):
    import datetime
    return (datetime.datetime.now() + datetime.timedelta(minutes=minutes)).isoformat(sep=" ", timespec="seconds")


def test_one_row_per_pc_and_the_cut_one_is_skipped(world):
    world.far.lost["w2"] = "w2 가 3분째 닿지 않는다"
    batch.run_due(NOW)
    rows = world.rows()
    assert set(rows) == {"", "w1", "w2"} and world.ran == [1]
    assert [(pc, a["job"], a["carry"]) for pc, a in world.far.sent()] == [("w1", "zz-far", {"rule": 7})]
    assert world.word(rows["w1"]) == "시작함" and rows["w1"]["ok"] == 1
    assert world.word(rows["w2"]) == batch.SKIP_LABEL and "닿지 않는다" in rows["w2"]["detail"]
    assert rows[""]["detail"] == "여기서 함" and world.alarms == []
    world.far.ends[rows["w1"]["far_id"]] = {"ok": True, "detail": "12개 지움", "skip": False}
    batch.run_due(NOW)
    rows = world.rows()
    assert rows["w1"]["detail"] == "12개 지움" and world.word(rows["w1"]) == "성공"
    assert len(tracker.batch_runs(world.conn, job_id=world.jid)) == 3 and len(world.far.sent()) == 1


def test_a_job_without_a_console_share_runs_only_on_the_workers(world, monkeypatch):
    monkeypatch.setitem(batch.CATALOG["zz-far"], "here", False)
    batch.run_due(NOW)
    rows = world.rows()
    assert set(rows) == {"w1", "w2"} and world.ran == [] and len(world.far.sent()) == 2
    world.far.ends = {rows["w1"]["far_id"]: {"ok": True, "detail": "거둠 1개", "skip": False},
                      rows["w2"]["far_id"]: {"ok": False, "detail": "못 읽었다", "skip": False}}
    batch.run_due(NOW)
    (_j, _s, _runs, st), = batch._load(world.conn, batch.live_jobs(world.conn), "2026-12-28 10:40:00")
    assert st["kind"] == "fail" and st["bad"]["pc"] == "w2" and world.ran == []
    job, scheds = tracker.batch_job(world.conn, world.jid), tracker.batch_schedules(world.conn, world.jid)
    assert batch._missed_slot(job, scheds, tracker.batch_runs(world.conn, job_id=world.jid), "2026-12-28 10:59:00") is None


def test_a_job_without_a_console_share_is_nowhere_without_workers(world, monkeypatch):
    """작업자를 다 걷은 관제소다. 표의 행은 남아도 돌지도 보이지도 않는다."""
    monkeypatch.setitem(batch.CATALOG["zz-far"], "here", False)
    monkeypatch.setattr(mirror, "pcs", lambda: [])
    batch.run_due(NOW)
    assert world.rows() == {} and world.ran == [] and world.far.asked == [] and world.alarms == []
    assert batch.live_jobs(world.conn) == [] and batch.run_one(world.jid)[0] is False and world.ran == []
    monkeypatch.setattr(mirror, "pcs", lambda: ["w1"])
    batch.run_due(NOW)
    assert set(world.rows()) == {"w1", "w2"} and world.ran == []


@pytest.fixture
def bare(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "bare.db"))
    monkeypatch.setattr(batch, "_ensure_plugin_jobs", lambda: None)
    monkeypatch.setattr(mirror, "pcs", lambda: [])
    conn = tracker.connect()
    yield conn
    conn.close()


def test_the_leftover_reaper_comes_with_the_first_worker(bare, monkeypatch):
    """다른 PC 가 없는 관제소의 배치 화면은 그 잡이 카탈로그에 없던 때와 글자까지 같다. 첫 작업자가 이어지면 켜진 채 선다."""
    page = batch.render_page("TOK", now=NOW)
    assert "stray-procs" not in {j["key"] for j in tracker.batch_jobs(bare)} and "지운 워크트리에 남은" not in page
    with monkeypatch.context() as m:
        m.setattr(batch, "CATALOG", {k: v for k, v in batch.CATALOG.items() if k != "stray-procs"})
        assert batch.render_page("TOK", now=NOW) == page
    bare.execute("INSERT INTO pc(name,ssh,jobs,created,updated) VALUES('w1','u@w1','session','','')")
    bare.commit()
    assert "stray-procs" not in batch.ensure_catalog_jobs(bare, NOW)            # 등록만 하고 이어진 적이 없다
    monkeypatch.setattr(mirror, "pcs", lambda: ["w1"])
    assert batch.ensure_catalog_jobs(bare, NOW) == ["stray-procs"]
    assert tracker.batch_job_by_key(bare, "stray-procs")["enabled"] and "지운 워크트리에 남은" in batch.render_page("TOK", now=NOW)


def test_far_failure_is_the_last_result_and_rings(world):
    batch.run_due(NOW)
    rows = world.rows()
    world.far.ends = {rows["w1"]["far_id"]: {"ok": False, "detail": "디스크가 찼다", "skip": False},
                      rows["w2"]["far_id"]: {"ok": True, "detail": "됨", "skip": False}}
    batch.run_due(NOW)
    (args, kw), = world.alarms
    assert args[1] == "배치 실패" and "w1" in kw["body"] and "디스크가 찼다" in kw["body"]
    last = tracker.batch_last_runs(world.conn)[world.jid]
    assert (last["pc"], last["ok"]) == ("w1", 0)
    (_j, _s, runs, st), = batch._load(world.conn, [tracker.batch_job(world.conn, world.jid)], NOW)
    assert st["kind"] == "fail" and st["bad"]["pc"] == "w1"


def test_another_pcs_success_is_not_a_recovery(world):
    fail = {"id": 1, "n": 1, "at": "2026-12-28T10:20:00", "detail": "", "pc": "w1"}
    job = tracker.batch_job(world.conn, world.jid)

    def ok(pc):
        return {"id": 2, "ok": 1, "at": "2026-12-28T10:30:00", "detail": "됨", "pc": pc, "far_id": "", "slot": ""}
    assert not batch._healed(job, ok(""), fail) and not batch._healed(job, ok("w2"), fail) and batch._healed(job, ok("w1"), fail)


def test_lost_answer_becomes_unknown_and_is_not_resent(world):
    world.far.answer["w1"] = errand.Unsure("job_run", 15, "모른다")
    batch.run_due(NOW)
    assert world.word(world.rows()["w1"]) == "시작함"
    conn, bad = world.conn, []
    bad += batch.settle_far(conn, later(24))
    assert bad == [] and world.word(world.rows()["w1"]) == "시작함"
    bad += batch.settle_far(conn, later(26))
    row = world.rows()["w1"]
    assert row["ok"] == 0 and row["detail"].startswith("결과를 모른다") and any("w1" in b for b in bad)
    batch.settle_far(conn, later(60))
    assert len([1 for pc, _a in world.far.sent() if pc == "w1"]) == 1


@pytest.mark.parametrize("code, ok", [("job", 1), ("busy", 1), ("away", 1), ("version", 1), ("args", 0), ("refused", 0)])
def test_refusals(world, code, ok):
    world.far.answer["w1"] = errand.Refused(code, "w1: 까닭")
    batch.run_due(NOW)
    row = world.rows()["w1"]
    assert row["ok"] == ok and "까닭" in row["detail"] and world.word(row) == (batch.SKIP_LABEL if ok else "실패")
    assert bool(world.alarms) is not bool(ok)


def test_skipped_there_is_a_skip_here(world):
    batch.run_due(NOW)
    world.far.ends[world.rows()["w1"]["far_id"]] = {"ok": True, "detail": farjobs.BUSY, "skip": True}
    batch.settle_far(world.conn, NOW)
    assert world.word(world.rows()["w1"]) == batch.SKIP_LABEL


def test_a_disabled_job_asks_nobody(world):
    world.conn.execute("UPDATE batch_job SET enabled=0")
    world.conn.commit()
    batch.run_due(NOW)
    assert world.far.asked == [] and world.ran == [] and world.rows() == {}


def test_run_now_goes_everywhere_by_the_same_road(world):
    ok, _said = batch.run_one(world.jid, now="2026-12-28 03:00:00")
    assert ok and [pc for pc, _a in world.far.sent()] == ["w1", "w2"] and world.ran == [1]
    assert all(r["detail"].startswith("[수동] ") for r in world.rows().values())
    world.far.lost["w1"] = "안 닿는다"
    batch.run_one(world.jid, now="2026-12-28 03:00:00")
    assert world.word(world.rows()["w1"]) == batch.SKIP_LABEL


def test_a_carry_that_breaks_stops_only_the_far_part(world):
    farjobs.register("zz-far", carry=lambda: 1 / 0, far=lambda v: (True, ""), wall=120)
    batch.run_due(NOW)
    assert world.far.asked == [] and world.ran == [1] and world.rows()["w1"]["ok"] == 0 and world.rows()[""]["ok"] == 1
    assert len(world.alarms) == 1


def test_slow_workers_do_not_hold_the_round(world, monkeypatch):
    gate = threading.Barrier(2, timeout=5)

    def call(pc, name, args, **_kw):
        gate.wait()             # 둘이 함께 나가야 풀린다
        return {}
    monkeypatch.setattr(errand, "call", call)
    batch.run_due(NOW)
    assert {pc: world.word(r) for pc, r in world.rows().items() if pc} == {"w1": "시작함", "w2": "시작함"}


class Cut(BaseException):
    """유닛의 시한이 회차를 끊었다."""


def bodies(world):
    return [k["body"] for _a, k in world.alarms]


def test_a_cut_round_does_not_lose_a_settled_failure(world, monkeypatch):
    """진 결과는 잡을 띄우기 전에 알리고, 알리기 전에 끊기면 다음 회차가 알린다. 알린 것은 다시 안 알린다."""
    monkeypatch.setattr(tracker, "_now", lambda: NOW)       # 「결과를 모른다」가 끼지 않게
    batch.run_due(NOW)
    rows = world.rows()
    world.far.ends = {rows["w1"]["far_id"]: {"ok": False, "detail": "디스크가 찼다", "skip": False},
                      rows["w2"]["far_id"]: {"ok": False, "detail": "권한이 없다", "skip": False}}
    real, done = tracker.batch_far_done, []

    def once(*a, **k):
        if done:
            raise Cut
        done.append(1)
        return real(*a, **k)
    with monkeypatch.context() as m:
        m.setattr(tracker, "batch_far_done", once)
        with pytest.raises(Cut):
            batch.run_due(NOW)
    assert world.rows()["w1"]["ok"] == 0 and world.alarms == []
    world.conn.execute("UPDATE batch_schedule SET last_run=NULL")
    world.conn.commit()

    def cut():
        raise Cut
    with monkeypatch.context() as m:
        m.setitem(batch.RUNNERS, "zz_far", cut)
        with pytest.raises(Cut):
            batch.run_due(NOW)
    body, = bodies(world)
    assert all(t in body for t in ("w1", "디스크가 찼다", "w2", "권한이 없다"))
    batch.run_due(NOW)
    assert len(world.alarms) == 1


def landing(world, land):
    """`zz-far` 의 결과가 관제소에서 `land` 를 지난다. w1 은 값을 실어 답하고 w2 는 값이 없다."""
    farjobs.register("zz-far", carry=dict, far=lambda v: (True, ""), wall=120, land=land)
    batch.run_due(NOW)
    rows = world.rows()
    world.far.ends = {rows["w1"]["far_id"]: {"ok": True, "detail": "셋이 뒤처졌다", "skip": False, "land": {"title": "뒤처짐"}},
                      rows["w2"]["far_id"]: {"ok": True, "detail": "없다", "skip": False}}


def test_a_result_lands_once_on_the_console(world):
    got = []
    landing(world, got.append)
    batch.run_due(NOW)
    batch.run_due(NOW)
    assert got == [{"title": "뒤처짐"}] and world.alarms == []
    assert world.rows()["w1"]["detail"] == "셋이 뒤처졌다" and tracker.batch_far_landing(world.conn) == []


def test_a_round_cut_before_landing_lands_in_the_next(world, monkeypatch):
    got = []
    landing(world, got.append)
    with monkeypatch.context() as m:
        m.setattr(batch, "_land", lambda *a: (_ for _ in ()).throw(Cut()))
        with pytest.raises(Cut):
            batch.run_due(NOW)
    assert world.rows()["w1"]["detail"] == "셋이 뒤처졌다" and got == []
    batch.run_due(NOW)
    batch.run_due(NOW)
    assert got == [{"title": "뒤처짐"}]


def test_a_landing_that_breaks_says_so_and_is_not_repeated(world, monkeypatch):
    got = []

    def land(value):
        got.append(value)
        raise RuntimeError("알림 자리가 찼다")
    landing(world, land)
    batch.run_due(NOW)
    row = world.rows()["w1"]
    assert row["ok"] == 0 and row["detail"].startswith("셋이 뒤처졌다") and "알림 자리가 찼다" in row["detail"]
    assert world.word(row) != "시작함" and any("알림 자리가 찼다" in b for b in bodies(world))
    batch.run_due(NOW)
    assert len(got) == 1 and len(world.alarms) == 1


def test_a_landing_without_a_body_says_so(world, monkeypatch):
    """값을 받았는데 그 잡의 `land` 가 여기 없다(플러그인을 껐다) — 조용히 버리지 않는다."""
    landing(world, None)
    batch.run_due(NOW)
    row = world.rows()["w1"]
    assert row["ok"] == 0 and "관제소가 할 일" in row["detail"]


def test_a_cut_round_does_not_lose_a_refused_send(world, monkeypatch):
    monkeypatch.setattr(tracker, "_now", lambda: NOW)       # 「결과를 모른다」가 끼지 않게
    world.far.answer["w1"] = errand.Refused("args", "w1: 값이 틀리다")

    def cut():
        raise Cut
    with monkeypatch.context() as m:
        m.setitem(batch.RUNNERS, "zz_far", cut)
        with pytest.raises(Cut):
            batch.run_due(NOW)
    assert world.alarms == []
    batch.run_due(NOW)
    batch.run_due(NOW)
    body, = bodies(world)
    assert "값이 틀리다" in body and "먼 잡" in body
    world.conn.execute("UPDATE batch_schedule SET last_run=NULL")
    world.conn.commit()
    batch.run_due(NOW)                                  # 안 끊긴 회차는 끝에서 한 번만 알린다
    batch.run_due(NOW)
    assert len(world.alarms) == 2
    batch.run_one(world.jid, now="2026-12-28 03:00:00")     # 사람이 누른 것은 단추가 답한다
    batch.run_due(NOW)
    assert len(world.alarms) == 2


def test_an_alarm_that_breaks_is_sent_by_the_next_round(world, monkeypatch):
    batch.run_due(NOW)
    world.far.ends[world.rows()["w1"]["far_id"]] = {"ok": False, "detail": "디스크가 찼다", "skip": False}

    def broken(*_a, **_k):
        raise RuntimeError
    world.conn.execute("UPDATE batch_schedule SET last_run=NULL")
    world.conn.commit()
    with monkeypatch.context() as m:
        m.setattr(notify, "emit", broken)
        batch.run_due(NOW)
    assert world.ran == [1, 1]                          # 알림이 못 나가도 잡은 돈다
    batch.run_due(NOW)
    assert any("디스크가 찼다" in b for b in bodies(world))


def test_one_malformed_answer_stops_only_its_own_row(world):
    batch.run_due(NOW)
    rows = world.rows()
    world.far.ends = {rows["w1"]["far_id"]: {"ok": False, "detail": "디스크가 찼다", "skip": False}, rows["w2"]["far_id"]: "?"}
    bad = batch.settle_far(world.conn, later(1))
    assert len(bad) == 1 and "디스크가 찼다" in bad[0] and world.word(world.rows()["w2"]) == "시작함"
    assert any("w2" in b for b in batch.settle_far(world.conn, later(30)))      # 끝내 못 읽으면 「모른다」다


def test_a_workers_row_does_not_hide_the_missed_share_of_this_pc(world, monkeypatch):
    """보낸 뒤에 회차가 끊겨 관제소 PC 의 몫이 사라졌으면 「예정 실행 놓침」이다. 그 줄이 있으면 놓침이 아니고, `res:` 잡은 그 PC 의 줄이 곧 몫이다."""
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-28T10:21:00")
    late = "2026-12-28T15:00:00"

    def cut():
        raise Cut

    def kind():
        (_j, _s, _r, st), = batch._load(world.conn, [tracker.batch_job(world.conn, world.jid)], late)
        return st["kind"]
    with monkeypatch.context() as m:
        m.setitem(batch.RUNNERS, "zz_far", cut)
        with pytest.raises(Cut):
            batch.run_due(NOW)
    assert set(world.rows()) == {"w1", "w2"} and kind() == "miss"
    world.conn.execute("DELETE FROM batch_run")
    world.conn.execute("UPDATE batch_schedule SET last_run=NULL")
    world.conn.commit()
    batch.run_due(NOW)
    assert "" in world.rows() and kind() == "on"
    world.conn.execute("DELETE FROM batch_run")
    world.conn.execute("UPDATE batch_schedule SET last_run=NULL")
    world.conn.commit()
    batch.CATALOG["zz-far"]["where"] = "res:license"
    monkeypatch.setattr(sitecfg, "get", lambda k, d=None: "t1" if k == "pc.resources.license" else d)
    batch.run_due(NOW)
    world.conn.execute("UPDATE batch_job SET updated=''")
    world.conn.commit()
    assert set(world.rows()) == {"t1"} and kind() == "on"


def again(world, **ends):
    """회차 하나를 더 돌린다 — `ends` 가 댄 PC 만 답하고 나머지는 도는 중이다. 값이 None 이면 그 PC 는 닿지 않는다."""
    world.far.lost = {pc: "안 닿는다" for pc, ok in ends.items() if ok is None}
    batch.run_one(world.jid, now="2026-12-28 03:00:00")
    for r in tracker.batch_runs(world.conn, limit=3):
        if ends.get(r["pc"]) is not None:
            world.far.ends[r["far_id"]] = {"ok": ends[r["pc"]], "detail": f"{r['pc']} 의 답", "skip": False}
    batch.settle_far(world.conn, later(1))


def told(world):
    """`(보관 현황이 읽는 결과, 배치 화면의 상태, 꼬리의 낱말)`."""
    batch.CATALOG["zz-far"].setdefault("name", "먼 잡")
    job = tracker.batch_job(world.conn, world.jid)
    (_j, _s, runs, st), = batch._load(world.conn, [job], later(1))
    return batch.job_briefs(["zz-far"], world.conn)["zz-far"]["last_ok"], st["kind"], batch._last_run(job, runs)[0]


def test_running_is_neither_success_nor_failure(world):
    again(world, w1=True, w2=True)
    assert told(world) == (True, "on", "성공")
    again(world)                                        # 성공 뒤에 도는 중 — 앞의 결과가 남는다
    assert told(world) == (True, "on", "시작함")
    again(world, w1=False, w2=True)
    assert told(world) == (False, "fail", "실패")
    again(world)                                        # 진 뒤에 도는 중 — 회복이 아니다
    assert told(world) == (False, "fail", "시작함")
    again(world, w1=None, w2=True)                      # 진 PC 가 닿지 않는다 — 이것도 회복이 아니다
    assert told(world) == (False, "fail", batch.SKIP_LABEL)
    again(world, w1=True, w2=True)
    assert told(world) == (True, "recovered", "성공")


def test_a_first_round_still_running_has_no_result(world, monkeypatch):
    batch.CATALOG["zz-far"]["where"] = "res:license"
    monkeypatch.setattr(sitecfg, "get", lambda k, d=None: "t1" if k == "pc.resources.license" else d)
    batch.run_one(world.jid, now="2026-12-28 03:00:00")
    brief = batch.job_briefs(["zz-far"], world.conn)["zz-far"]
    assert brief["last_ok"] is None and brief["last_at"]


def test_one_pcs_recovery_does_not_clear_anothers_failure(world):
    again(world, w1=False, w2=False)
    again(world, w1=None, w2=True)
    assert told(world)[:2] == (False, "fail")
    (_j, _s, _r, st), = batch._load(world.conn, [tracker.batch_job(world.conn, world.jid)], later(1))
    assert st["bad"]["pc"] == "w1" and st["n"] == 2
    again(world, w1=True, w2=None)
    assert told(world)[:2] == (True, "recovered")


def test_a_pc_that_left_does_not_keep_the_job_red(world):
    """등록에서 지운 PC 의 실패는 다시 나을 길이 없다 — 지금 도는 PC 들로만 판정한다."""
    again(world, w1=False, w2=True)
    assert told(world)[:2] == (False, "fail")
    world.conn.execute("DELETE FROM pc WHERE name='w1'")
    world.conn.commit()
    assert told(world)[:2] == (True, "on")


def test_a_slot_is_given_back_when_nobody_ran(world, monkeypatch):
    """아무 PC 도 안 돌았으면 슬롯을 돌려준다. 하나라도 보냈으면 안 돌려준다 — 거기에 또 간다."""
    def slot():
        return world.conn.execute("SELECT last_run FROM batch_schedule").fetchone()[0]
    monkeypatch.setitem(batch.CATALOG["zz-far"], "run", "zz_none")
    world.far.lost = {"w1": "안 닿는다", "w2": "안 닿는다"}
    batch.run_due(NOW)
    assert slot() is None
    world.far.lost = {"w2": "안 닿는다"}
    batch.run_due(NOW)
    assert slot() and len(world.far.sent()) == 1


def test_a_late_failure_falls_in_the_window_it_became_known(world, monkeypatch):
    """브리핑은 창 안의 실패를 읽는다 — 앞 창에서 보낸 것이 뒤 창에서 졌으면 뒤 창의 것이다."""
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-28T07:09:00")
    batch.run_one(world.jid, now="2026-12-28 07:09:00")
    world.far.ends[world.rows()["w1"]["far_id"]] = {"ok": False, "detail": "졌다", "skip": False}
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-28T07:20:00")
    batch.settle_far(world.conn, "2026-12-28T07:20:00")
    assert tracker.batch_run_failures(world.conn, "2026-12-28T00:00:00", "2026-12-28T07:10:00") == []
    assert [r["detail"] for r in tracker.batch_run_failures(world.conn, "2026-12-28T07:10:00", "2026-12-28T19:00:00")] == ["[수동] 졌다"]


def test_a_job_turned_off_while_waiting_is_not_sent(world, monkeypatch):
    many(world, 1)
    real = world.far.call

    def call(pc, name, args, **kw):
        if args.get("job") == "zz-far" and pc == "w1":     # 이름 차례로 앞의 잡이 답을 기다리는 사이 사람이 뒤의 잡을 끈다
            with tracker.connect() as c:
                c.execute("UPDATE batch_job SET enabled=0 WHERE key='zz-far0'")
        return real(pc, name, args, **kw)
    monkeypatch.setattr(errand, "call", call)
    batch.run_due(NOW)
    assert {a["job"] for _pc, a in world.far.sent()} == {"zz-far"} and world.ran == [1]


def test_a_session_pc_that_never_linked_has_a_row_too(world, monkeypatch):
    monkeypatch.setattr(mirror, "pcs", lambda: ["t1", "w1"])
    world.far.lost["w2"] = "w2 가 닿지 않는다(받은 값이 없다)"
    batch.run_due(NOW)
    assert "받은 값이 없다" in world.rows()["w2"]["detail"] and world.alarms == []
    world.conn.execute("DELETE FROM batch_run")
    world.conn.execute("UPDATE batch_schedule SET last_run=NULL")
    world.conn.commit()
    monkeypatch.setattr(mirror, "pcs", lambda: ["t1"])      # 이어진 세션 PC 가 하나도 없으면 한 PC 때와 같다
    batch.run_due(NOW)
    assert set(world.rows()) == {""}


def many(world, n):
    """`zz-far` 말고 같은 꼴의 잡 n 개를 더 세운다."""
    for i in range(n):
        batch.CATALOG[f"zz-far{i}"] = dict(batch.CATALOG["zz-far"])
        farjobs.register(f"zz-far{i}", carry=dict, far=lambda v: (True, ""), wall=120)
        jid = world.conn.execute("INSERT INTO batch_job(key,name,catalog_key,action,enabled,created,updated) VALUES(?,?,?,'command',1,'','')",
                                 (f"zz-far{i}", f"먼 잡 {i}", f"zz-far{i}")).lastrowid
        world.conn.execute("INSERT INTO batch_schedule(job_id,dow,at,created,updated) VALUES(?,'*','10:20','2026-12-01','2026-12-01')", (jid,))
    world.conn.commit()


def test_a_silent_pc_is_asked_once_in_a_round(world, monkeypatch):
    """잡 여덟에 답 없는 작업자 셋 — 기다림이 잡 수만큼 곱해지지 않는다. 답하는 작업자는 여덟을 다 받고, 다음 회차는 셋에게 다시 묻는다."""
    many(world, 7)
    for name in ("s1", "s2", "s3"):
        world.conn.execute("INSERT INTO pc(name,ssh,jobs,created,updated) VALUES(?,?,'session','','')", (name, f"u@{name}"))
    world.conn.execute("DELETE FROM pc WHERE name='w2'")
    world.conn.commit()
    monkeypatch.setattr(mirror, "pcs", lambda: ["s1", "s2", "s3", "w1"])
    asked = []

    def call(pc, name, args, *, id="", timeout=None):
        asked.append((pc, name))
        assert 0 < timeout <= errand.TABLE[name].timeout
        if pc == "w1":
            return {"results": {}}
        time.sleep(timeout / 50)
        raise errand.Unsure(name, timeout, "답이 없다")
    monkeypatch.setattr(errand, "call", call)
    at = time.monotonic()
    batch.run_due(NOW)
    assert time.monotonic() - at < 2 and len(world.ran) == 8
    assert sorted(asked) == [("s1", "job_run"), ("s2", "job_run"), ("s3", "job_run")] + [("w1", "job_run")] * 8
    rows = tracker.batch_runs(world.conn, limit=-1)
    said = [(r["pc"], world.word(r)) for r in rows if r["pc"]]
    assert sorted(said) == sorted([(s, w) for s in ("s1", "s2", "s3") for w in ["시작함"] + [batch.SKIP_LABEL] * 7] + [("w1", "시작함")] * 8)
    assert all("s1" in r["detail"] and "답하지 않았다" in r["detail"] for r in rows if r["pc"] == "s1" and world.word(r) == batch.SKIP_LABEL)
    assert world.alarms == []
    world.conn.execute("UPDATE batch_schedule SET last_run=NULL")
    world.conn.commit()
    asked.clear()
    batch.run_due(NOW)                                  # 다시 묻되, 결과를 묻는 데서 답이 없던 PC 에는 그 회차의 잡도 안 보낸다
    assert sorted(asked) == [("s1", "job_result"), ("s2", "job_result"), ("s3", "job_result"), ("w1", "job_result")] + [("w1", "job_run")] * 8


def test_far_waiting_has_one_total_cap(world, monkeypatch):
    """답은 하지만 느린 작업자 — 회차가 기다리는 시간의 합에 상한이 있고, 다 쓰면 남은 잡은 건너뜀이다. 관제소 PC 의 몫은 돈다."""
    many(world, 7)
    monkeypatch.setattr(batch, "FAR_TURN_SEC", 2)
    limits = []

    def call(pc, name, args, *, id="", timeout=None):
        limits.append(timeout)
        time.sleep(0.4)
        return {}
    monkeypatch.setattr(errand, "call", call)
    at = time.monotonic()
    batch.run_due(NOW)
    assert time.monotonic() - at < 2.8 and len(world.ran) == 8 and max(limits) <= 2
    words = [world.word(r) for r in tracker.batch_runs(world.conn, limit=-1) if r["pc"] == "w1"]
    assert set(words) == {"시작함", batch.SKIP_LABEL} and len(words) == 8 and world.alarms == []
    assert batch.FAR_TURN_SEC < 180 / 2


def test_a_slow_pc_does_not_eat_the_healthy_pcs_share(world, monkeypatch):
    """답은 하지만 느린 PC 하나는 회차의 상한의 절반까지만 기다린다 — 성한 PC 는 뒤의 잡도 받는다."""
    many(world, 5)
    monkeypatch.setattr(batch, "FAR_TURN_SEC", 4)

    def call(pc, name, args, *, id="", timeout=None):
        if pc == "w1":
            time.sleep(1.1)
        return {}
    monkeypatch.setattr(errand, "call", call)
    batch.run_due(NOW)
    rows = tracker.batch_runs(world.conn, limit=-1)
    assert [world.word(r) for r in rows if r["pc"] == "w2"] == ["시작함"] * 6
    slow = [r for r in rows if r["pc"] == "w1"]
    assert sorted(world.word(r) for r in slow) == sorted(["시작함"] * 2 + [batch.SKIP_LABEL] * 4)
    assert all("느려" in r["detail"] for r in slow if world.word(r) == batch.SKIP_LABEL)


def test_resource_job_runs_on_the_pc_that_has_it(world, monkeypatch):
    batch.CATALOG["zz-far"]["where"] = "res:license"
    said = {}
    monkeypatch.setattr(sitecfg, "get", lambda k, d=None: said.get(k, d))
    batch.run_one(world.jid, now=NOW)                   # 안 적었다 → 관제소 PC
    assert world.ran == [1] and world.far.asked == []
    said["pc.resources.license"] = "home"               # 관제소 PC 라고 적었다
    batch.run_one(world.jid, now="2026-12-28 03:00:00")
    assert world.ran == [1, 1] and world.far.asked == []
    said["pc.resources.license"] = "t1"
    assert batch.run_one(world.jid, now="2026-12-28 03:00:00")[0] is True
    assert world.ran == [1, 1] and [pc for pc, _a in world.far.sent()] == ["t1"]
    said["pc.resources.license"] = "gone"
    ok, why = batch.run_one(world.jid, now="2026-12-28 03:00:00")
    assert ok is False and "pc.resources" in why and world.ran == [1, 1] and world.rows()["gone"]["ok"] == 0


def test_home_job_runs_on_the_home(world, monkeypatch):
    """집이 작업자면 거기서만, 관제소면 여기서만, 안 닿으면 건너뛰고, 못 읽으면 실패다. 관제소 PC 로 떨어지지 않는다."""
    import farside
    import mergehome
    batch.CATALOG["zz-far"].update(where="home", repo="edge")
    home = {"at": None}

    def where(repo):
        assert repo == "edge"
        if isinstance(home["at"], Exception):
            raise home["at"]
        return home["at"]
    monkeypatch.setattr(mergehome, "where", where)
    batch.run_one(world.jid, now=NOW)
    assert world.ran == [1] and world.far.asked == []
    home["at"] = "w2"
    assert batch.run_one(world.jid, now=NOW)[0] is True
    assert world.ran == [1] and [pc for pc, _a in world.far.sent()] == ["w2"]
    world.far.lost["w2"] = "w2 가 3분째 닿지 않는다"
    batch.run_one(world.jid, now=NOW)
    assert len(world.far.sent()) == 1 and world.word(world.rows()["w2"]) == batch.SKIP_LABEL
    home["at"] = farside.Failed("집을 못 읽었다")
    ok, why = batch.run_one(world.jid, now=NOW)
    assert ok is False and "집을 못 읽었다" in why and world.ran == [1]
    row = world.rows()[""]
    assert row["ok"] == 0 and "집을 못 읽었다" in row["detail"]


def test_alone_nothing_changes(world, monkeypatch):
    """다른 PC 가 없으면 `each` 도 `console` 과 SQL, 이력, HTML 이 같다."""
    monkeypatch.setattr(mirror, "pcs", lambda: [])

    def once(where):
        world.conn.execute("DELETE FROM batch_run")
        world.conn.execute("UPDATE batch_schedule SET last_run=NULL")
        world.conn.commit()
        batch.CATALOG["zz-far"]["where"] = where
        sql, real = [], tracker.connect

        def connect(*a, **k):
            c = real(*a, **k)
            c.set_trace_callback(lambda q: sql.append(re.sub(r"'[^']*'|\d+", "?", q)))
            return c
        with monkeypatch.context() as m:
            m.setattr(tracker, "connect", connect)
            batch.run_due(NOW)
        job = tracker.batch_job(world.conn, world.jid)
        (_j, _s, runs, st), = batch._load(world.conn, [job], NOW)
        html = re.sub(r"\d\d:\d\d|\d\d-\d\d", "t", batch._last_html(job, runs) + batch._run_li(job, runs[0], {}))
        return sql, html, [(r["pc"], r["far_id"], r["detail"]) for r in runs]
    once("console")                                     # 프로세스에 한 번인 질의를 먼저 치른다
    each, console = once("each"), once("console")
    assert each == console and each[2] == [("", "", "여기서 함")] and not errand.used() and "pc-n" not in each[1] and world.far.asked == []


def test_history_names_the_pc(world):
    batch.run_due(NOW)
    job = tracker.batch_job(world.conn, world.jid)
    (_j, _s, runs, _st), = batch._load(world.conn, [job], NOW)
    html = "".join(batch._run_li(job, r, {}) for r in batch._shown(runs))
    assert [n in html for n in ("w1</span>", "w2</span>", "관제소 PC</span>")] == [True] * 3
    for _ in range(3):                                      # 세 줄짜리 회차 넷이면 다섯 줄로는 두 회차도 안 선다
        batch.run_one(world.jid, now="2026-12-28 03:00:00")
    world.far.ends = {r["far_id"]: {"ok": r["pc"] == "w2", "detail": "답", "skip": False} for r in tracker.batch_runs(world.conn, limit=3) if r["pc"]}
    batch.settle_far(world.conn, NOW)
    (_j, _s, runs, st), = batch._load(world.conn, [job], NOW)
    assert len(batch._shown(runs)) == 12 and st["kind"] == "fail"
    page = batch.render_page("t", now=NOW)
    assert page.count('<span class="pc-n">w1</span>') >= 4 and page.count('<span class="pc-n">관제소 PC</span>') == 4
    word, last = batch._last_run(job, runs)
    assert word == "실패" and "w1" in last


def test_merge_hook_failure_on_a_home_goes_through_the_console(world, monkeypatch):
    import mergehome
    told = []
    monkeypatch.setattr(owner, "worker", lambda: True)
    monkeypatch.setattr(mergehome, "poke", lambda what, repo: told.append((what, repo)))
    batch._report_merge_hook_failures(world.conn, "edge", [{"issue_id": 7}], [("배포", "못 했다")])
    assert world.alarms == [] and told == [("notify", "edge")]
    monkeypatch.setattr(owner, "worker", lambda: False)
    mergehome.pay()
    (args, kw), = world.alarms
    assert "머지 훅 실패" in args[1] and "못 했다" in kw["body"] and kw["prio"] == 4


# ── 작업자 쪽 ────────────────────────────────────────────────────────────────

@pytest.fixture
def pc(tmp_path, monkeypatch):
    monkeypatch.setattr(farjobs, "_at", lambda *p: str(tmp_path.joinpath("far-jobs", *p)))
    monkeypatch.setattr(farjobs, "JOBS", {})
    monkeypatch.setattr(farjobs, "load", lambda: [])
    monkeypatch.setattr(farjobs, "_spawn", lambda *a: spawned.append(a) or True)
    spawned = []
    return spawned


def job(far, wall=60, key="zz-a"):
    farjobs.register(key, carry=dict, far=far, wall=wall)


def test_start_then_run_then_results(pc):
    job(lambda v: (True, f"{v['n']}개"))
    farjobs.start("zz-a", ID, {"n": 3})
    assert pc == [("zz-a", ID, 60)] and farjobs.results([ID]) == {}
    assert farjobs.run("zz-a", ID) == 0
    assert farjobs.results([ID, "f" * 32]) == {ID: {"ok": True, "detail": "3개", "skip": False}}
    assert not os.path.exists(farjobs._at(f"{ID}.carry.json"))
    farjobs.start("zz-a", ID, {"n": 4})             # 끝난 번호는 다시 안 돈다
    assert len(pc) == 1


def test_the_value_for_the_console_travels_with_the_result(pc):
    job(lambda v: (True, "찾음", {"title": v["t"]}))
    farjobs.start("zz-a", ID, {"t": "가"})
    farjobs.run("zz-a", ID)
    assert farjobs.results([ID])[ID] == {"ok": True, "detail": "찾음", "skip": False, "land": {"title": "가"}}
    job(lambda v: (True, "찾음", {"title": "가" * farjobs.LAND_MAX}))
    farjobs.start("zz-a", "b" * 32, {})
    farjobs.run("zz-a", "b" * 32)
    got = farjobs.results(["b" * 32])["b" * 32]
    assert got["ok"] is False and "land" not in got and "크다" in got["detail"]


def test_start_refuses_unknown_and_overlapping(pc):
    with pytest.raises(farjobs.No) as e:
        farjobs.start("zz-a", ID, {})
    assert e.value.code == "job"
    job(lambda v: (True, ""))
    with farjobs._hold("zz-a"):
        with pytest.raises(farjobs.No) as e:
            farjobs.start("zz-a", ID, {})
        assert e.value.code == "busy" and pc == []
        farjobs._write(farjobs._at(f"{ID}.carry.json"), {})
        farjobs.run("zz-a", ID)                     # 띄운 사이에 앞 회차가 잠금을 쥐었다
    assert farjobs.results([ID])[ID]["skip"] is True


def test_a_body_that_does_not_load_is_a_failure_not_a_skip(pc, monkeypatch):
    """못 실은 것은 까닭과 함께 「못 띄웠다」다. 정말 모르는 잡은 건너뜀이고, 다른 모듈이 깨져도 실린 잡은 뜬다."""
    args = {"job": "zz-a", "id": ID, "carry": {}}
    monkeypatch.setattr(farjobs, "load", lambda: ["tmpsweep: ImportError: 이름이 없다"])
    state, said = errand._outcome(errand.TABLE["job_run"], args)
    assert (state, said["code"]) == ("failed", "error") and "tmpsweep: ImportError: 이름이 없다" in said["reason"]
    assert "error" not in batch.FAR_PASS and pc == []
    job(lambda v: (True, ""))
    assert errand._outcome(errand.TABLE["job_run"], args) == ("done", {})
    monkeypatch.setattr(farjobs, "JOBS", {})
    monkeypatch.setattr(farjobs, "load", lambda: [])
    state, said = errand._outcome(errand.TABLE["job_run"], args)
    assert (state, said["code"]) == ("refused", "job") and "코드를 맞추는 중" in said["reason"]


def test_the_errands_reach_the_frame(pc):
    """부탁 둘의 값 검사와 답의 꼴 — 모르는 잡과 겹친 잡은 「안 했다」다."""
    run, ask = errand.TABLE["job_run"], errand.TABLE["job_result"]
    args = {"job": "zz-a", "id": ID, "carry": {"n": 1}}
    for bad in ({**args, "job": "zz a; rm"}, {**args, "id": "x"}, {**args, "carry": [1]}, {**args, "more": 1}, {"job": "zz-a"}):
        with pytest.raises(errand.Refused):
            run.check(bad)
    for bad in ({"ids": []}, {"ids": ["x"]}, {"ids": [ID] * 21}, {"ids": ID}):
        with pytest.raises(errand.Refused):
            ask.check(bad)
    state, said = errand._outcome(run, run.check(args))
    assert (state, said["code"]) == ("refused", "job") and pc == []
    job(lambda v: (True, "됨"))
    assert errand._outcome(run, args) == ("done", {}) and pc == [("zz-a", ID, 60)]
    with farjobs._hold("zz-a"):
        state, said = errand._outcome(run, {**args, "id": "e" * 32})
    assert (state, said["code"]) == ("refused", "busy")
    farjobs.run("zz-a", ID)
    state, said = errand._outcome(ask, ask.check({"ids": [ID, "e" * 32]}))
    assert state == "done" and list(said["results"]) == [ID] and said["results"][ID]["ok"] is True
    assert errand._keys("job_run", args) == {"job:zz-a"} and errand._keys("job_result", {"ids": [ID]}) == set()
    assert {"job", "busy"} <= batch.FAR_PASS


def test_a_unit_that_does_not_start_is_told_apart(pc, monkeypatch):
    job(lambda v: (True, ""))
    args = {"job": "zz-a", "id": ID, "carry": {}}
    monkeypatch.setattr(farjobs, "_spawn", lambda *a: False)
    state, said = errand._outcome(errand.TABLE["job_run"], args)
    assert (state, said["code"]) == ("failed", "error") and not os.path.exists(farjobs._at(f"{ID}.carry.json"))

    def slow(*_a):
        raise subprocess.TimeoutExpired("systemd-run", 10)
    monkeypatch.setattr(farjobs, "_spawn", slow)
    state, said = errand._outcome(errand.TABLE["job_run"], args)
    assert (state, said["code"]) == ("failed", "unsure")


def test_a_body_that_fails_or_hangs_tells(pc):
    def slow(_v):
        try:
            time.sleep(30)
        except Exception:  # noqa: BLE001 — 몸통이 삼켜도 끊긴다
            pass
    for n, (far, word) in enumerate([(lambda v: 1 / 0, "ZeroDivisionError"), (slow, "1초"), (lambda v: None, "TypeError")]):
        job(far, wall=1)
        id = f"{n:032x}"
        farjobs._write(farjobs._at(f"{id}.carry.json"), {})
        assert farjobs.run("zz-a", id) == 1
        got = farjobs.results([id])[id]
        assert got["ok"] is False and word in got["detail"]


def test_old_results_are_swept(pc):
    job(lambda v: (True, ""))
    farjobs._write(farjobs._at(f"{ID}.json"), {})
    os.utime(farjobs._at(f"{ID}.json"), (1, 1))
    farjobs.start("zz-a", "f" * 32, {})
    assert not os.path.exists(farjobs._at(f"{ID}.json"))


def test_unit_is_detached_like_the_merge_worker(monkeypatch):
    ran = []
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: True)
    monkeypatch.setenv("WATCHDOG_HOME", "/srv/wd")
    monkeypatch.setattr(farjobs.subprocess, "run", lambda argv, **k: ran.append(argv) or subprocess.CompletedProcess(argv, 0, "", ""))
    assert farjobs._spawn("zz-a", ID, 120)
    argv, = ran
    assert argv[:3] == ["systemd-run", "--user", "--collect"] and "--property=RuntimeMaxSec=300" in argv
    assert "--setenv=WATCHDOG_HOME=/srv/wd" in argv and argv[-3:] == ["run", "zz-a", ID]
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(merge_queue, "_spawn_detached", lambda workdir, cmd, **k: ran.append(cmd) or True)
    assert farjobs._spawn("zz-a", ID, 120) and ran[-1] == argv[argv.index("--") + 1:]


def test_two_modules_cannot_own_one_job(monkeypatch):
    monkeypatch.setattr(farjobs, "JOBS", {})
    job(lambda v: (True, ""))
    other = types.FunctionType((lambda v: None).__code__, {"__name__": "elsewhere"})
    with pytest.raises(ValueError):
        farjobs.register("zz-a", carry=dict, far=other, wall=5)


def test_a_marked_plugin_registers_in_a_fresh_process(tmp_path):
    """작업자의 새 프로세스가 표식 있는 플러그인의 `register(reg)` 로 몸통을 얻어 끝까지 돈다. 표식 없는 것은 안 실린다."""
    home, ext = tmp_path / "home", tmp_path / "ext"
    for name, mark in (("zzfar", True), ("zzplain", False)):
        d = ext / name
        d.mkdir(parents=True)
        (d / "plugin.py").write_text(
            "NAME = LABEL = %r\n\ndef register(reg):\n    import farjobs\n"
            "    farjobs.register(%r, carry=dict, far=lambda v: (True, 'n=%%d' %% v['n']), wall=30)\n" % (name, name + "-job"), encoding="utf-8")
        if mark:
            (d / farjobs.MARK).write_text("")
    env = {**os.environ, "WATCHDOG_HOME": str(home), "WATCHDOG_PLUGIN_PATH": str(ext), "WATCHDOG_PLUGINS": "zzfar,zzplain"}
    box = home / "run" / "far-jobs"
    box.mkdir(parents=True)
    top = os.path.dirname(os.path.abspath(farjobs.__file__))
    for name, id in (("zzfar-job", ID), ("zzplain-job", "f" * 32)):
        (box / f"{id}.carry.json").write_text(json.dumps({"n": 5}))
        subprocess.run([sys.executable, "farjobs.py", "run", name, id], cwd=top, env=env, timeout=60, capture_output=True)
    good, bad = (json.loads((box / f"{id}.json").read_text()) for id in (ID, "f" * 32))
    assert (good["ok"], good["detail"]) == (True, "n=5"), good
    assert bad["ok"] is False and "모르는 잡" in bad["detail"]


# ── 첫 회차 ──────────────────────────────────────────────────────────────────

@pytest.fixture
def unseen(monkeypatch, tmp_path):
    """아직 아무 목록도 안 낸 PC."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))


def test_the_mark_of_the_first_round_is_per_job_and_anything_odd_is_first(unseen, capsys):
    assert farjobs.first("zz-a")
    ok, line = farjobs.listed("zz-a", [("큰 것", 3 * 10 ** 9), ("b", 5 * 10 ** 6), ("c\udcff", 0), ("d", 0)], "옮길", "덧붙임")
    assert ok and line.endswith("옮길 것 4개 3.0GB(덧붙임): 큰 것, b, c\ufffd 외 1개") and "d" in capsys.readouterr().out.splitlines()[-1]
    assert not farjobs.first("zz-a") and farjobs.first("zz-b")
    farjobs.sweep(time.time() + 9 * farjobs.KEEP_SEC)
    assert not farjobs.first("zz-a")
    path = farjobs._listed("zz-a")
    for odd in ("", "{깨진", "[]", "{}", '{"job": "zz-b", "at": 1}', '{"job": "zz-a", "at": null}'):
        with open(path, "w", encoding="utf-8") as f:
            f.write(odd)
        assert farjobs.first("zz-a"), odd
    assert farjobs.listed("zz-a", [])[0] and not farjobs.first("zz-a")


def test_the_mark_of_the_first_round_is_for_this_machine_only(unseen, monkeypatch, tmp_path):
    """상태 폴더를 베낀 PC 와 다시 깐 PC 는 목록을 한 번 더 낸다. PC 를 못 가리면 영영 목록만 내니 실패로 말한다."""
    mid = tmp_path / "machine-id"
    mid.write_text("aaaa\n", encoding="utf-8")
    monkeypatch.setattr(farjobs, "MACHINE_ID", str(mid))
    assert farjobs.listed("zz-a", [])[0] and not farjobs.first("zz-a")
    mid.write_text("bbbb\n", encoding="utf-8")
    assert farjobs.first("zz-a")
    mid.unlink()
    assert farjobs.first("zz-a")
    ok, line = farjobs.listed("zz-a", [("a", 1)])
    assert not ok and "machine-id" in line and farjobs.first("zz-a"), line


def test_a_mark_that_cannot_be_written_is_a_failure(unseen, monkeypatch):
    def full(*_a):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(farjobs, "_write", full)
    ok, line = farjobs.listed("zz-a", [("a", 1)])
    assert not ok and "못 적어" in line and farjobs.first("zz-a")
