"""배치 작업이 무거운 시험 줄에 선다(이슈 #20701) — 선언에 `line` 이 있는 작업은 자리만 두고, 펌프가 부르면 그때 뜬다."""
import os
import sys
import time

import pytest

import batch
import config
import lineseat
import linepump
import pcrun
import pcs
import repos
import tracker
from test_repo_jobs import _job, _manifest, _push_change, _register

_REAL_SPAWN = batch._spawn_repo_job         # conftest 가 덮기 전의 진짜 함수
SAY = "echo $WATCHDOG_LINE_TICKET/$WATCHDOG_LINE_STEP/$WATCHDOG_LINE_JOB > env.txt"
KIND = """\
    [pcrun.kinds.full]
    cmd = ["true"]
    mem_mb = 256
    """
TOWER = {"name": "tower", "ssh": "local", "takes": True, "reasons": [], "sample": {"version": pcs.LINE_AGENT_MIN}}


def _heavy(run=SAY, more='line = "full"'):
    return _manifest(f"""\
        [[jobs]]
        key = "full"
        name = "전체 시험"
        action = "command"
        run = ["sh", "-c", "{run}"]
        timeout = 60
        when = [{{ at = "02:00" }}, {{ at = "05:00" }}]
        {more}
        """, KIND)


class World:
    def __init__(self, conn, clone, monkeypatch):
        self.conn, self.clone, self.spawned, self.ok, self.alerts = conn, clone, [], True, []
        batch.sync_repo_jobs(conn, "2026-10-17T01:00:00")
        self.jid = _job(conn, "repo.rk.full")["id"]
        tracker.batch_set_enabled(conn, self.jid, True)
        monkeypatch.setattr(batch, "_spawn_repo_job", lambda job, *a, **kw: self.spawned.append((job["id"], kw)) or self.ok)
        monkeypatch.setattr(batch.notify, "emit", lambda *a, **kw: self.alerts.append((a, kw)) or True)

    def runs(self):
        """이력의 글, 오래된 것부터."""
        return [(r["ok"], r["detail"]) for r in self.conn.execute("SELECT ok, detail FROM batch_run ORDER BY id")]

    def fire(self, at):
        """배치 tick 이 이 작업에 하는 일. `run_due` 를 부르지 않는다 — 같은 때의 카탈로그 잡이 진짜 유닛을 띄운다."""
        job = tracker.batch_job(self.conn, self.jid)
        return batch._fire(self.conn, job, tracker.batch_schedules(self.conn, self.jid), f"2026-10-17T{at}:00")[0]

    def seats(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM pc_run ORDER BY id")]

    def tick(self, now=None, board=(TOWER,)):
        return linepump.tick(self.conn, time.time() if now is None else now, board=list(board), spawn_merge=lambda repo: True,
                             launch_job=linepump._launch_job, emit=lambda *a, **kw: True)

    def called(self, step="job"):
        """펌프가 막 부른 자리 하나 → `(행 id, "<행>:<PC>")`."""
        rid = lineseat.stand(self.conn, f"{step}:{self.jid}", repo="rk", kind="full", caller="batch", label="t", issue_id=None,
                             now=time.time(), tower=True, remote=False)
        self.conn.execute("UPDATE pc_run SET called=?, pc='tower' WHERE id=?", (int(time.time()), rid))
        self.conn.commit()
        return rid, f"{rid}:tower"


@pytest.fixture
def conn():
    c = tracker.connect()
    tracker.setting_set(c, "line.on", "1")
    yield c
    c.close()


@pytest.fixture
def w(conn, tmp_path, monkeypatch):
    return World(conn, _register(conn, tmp_path, _heavy()), monkeypatch)


def test_line_job_takes_a_seat_instead_of_starting(w):
    assert w.fire("03:00") is True
    assert w.spawned == [] and w.runs() == [(1, "무거운 시험 줄에 섰다 — 차례가 오면 띄운다")]
    seat, = w.seats()
    assert (seat["waiter"], seat["kind"], seat["caller"], seat["repo"], seat["state"]) == (f"job:{w.jid}", "full", "batch", "rk", "queued")
    last = tracker.batch_runs(w.conn, job_id=w.jid)[0]
    assert last["slot"] == "2026-10-17 02:00" and batch._run_word(_job(w.conn, "repo.rk.full"), last) == "시작함"   # 끝난 일이 아니다


def test_second_slot_joins_the_waiting_seat(w):
    w.fire("03:00")
    assert w.fire("06:00") is True
    assert batch.run_one(w.jid)[0] is True                   # 「지금 실행」
    assert len(w.seats()) == 1 and w.spawned == []
    assert [d for _ok, d in w.runs() if "흡수" not in d][1:] == ["이미 줄에 서 있다", "[수동] 이미 줄에 서 있다"]
    rid = w.seats()[0]["id"]
    w.conn.execute("UPDATE pc_run SET state='running', beat=? WHERE id=?", (int(time.time()), rid))
    w.conn.commit()
    batch.run_one(w.jid)
    assert len(w.seats()) == 1                               # 도는 것에도 붙는다


def test_line_off_starts_right_away(w):
    tracker.setting_set(w.conn, "line.on", "0")
    assert w.fire("03:00") is True
    assert w.seats() == [] and [j for j, _kw in w.spawned] == [w.jid] and w.runs() == [(1, batch.REPO_SPAWNED)]


def test_the_pump_starts_the_job_with_its_ticket(w):
    w.fire("03:00")
    rid = w.seats()[0]["id"]
    assert w.tick()["called"] == [rid]
    (jid, kw), = w.spawned
    assert jid == w.jid and (kw["seat"], kw["step"], kw["timeout"]) == (f"{rid}:tower", "", 60)


def test_called_job_runs_with_the_ticket_and_history_has_both_lines(w):
    w.fire("03:00")
    w.tick()
    rid, seat = w.seats()[0]["id"], w.spawned[0][1]["seat"]
    ok, _detail = batch.run_repo_job(w.jid, "", seat=seat)
    assert ok is True and (w.clone / "env.txt").read_text().strip() == f"{rid}:tower//{w.jid}"
    assert w.runs() == [(1, batch.LINE_STOOD), (1, "종료 0")]
    row, = w.seats()
    assert (row["state"], row["rc"]) == ("done", 0) and row["started"]
    assert not any(k in os.environ for k in (pcrun.TICKET_ENV, pcrun.STEP_ENV, pcrun.JOB_ENV))


def test_publish_turn_is_marked(w):
    _rid, seat = w.called("publish")
    assert batch.run_repo_job(w.jid, "", seat=seat, step="publish")[0] is True
    assert (w.clone / "env.txt").read_text().strip() == f"{seat}/publish/{w.jid}"


def test_lost_call_is_not_a_failure(w):
    rid, seat = w.called()
    w.conn.execute("UPDATE pc_run SET called=called-1000 WHERE id=?", (rid,))
    w.conn.commit()
    assert batch.run_repo_job(w.jid, "", seat=seat) == (None, "차례가 지났다 — 다시 불리면 띄운다")
    assert not (w.clone / "env.txt").exists() and w.alerts == [] and w.runs() == []
    assert w.seats()[0]["state"] == "queued"                 # 줄에 남아 다시 불린다


def test_failed_job_closes_its_seat_and_alerts_once(w):
    _push_change(w.clone, _heavy("exit 3"))
    _rid, seat = w.called()
    assert batch.run_repo_job(w.jid, "", seat=seat)[0] is False
    assert w.seats()[0]["state"] == "failed" and len(w.alerts) == 1


@pytest.mark.parametrize("left", ["queued", "cancelled", "done"])
def test_what_the_command_did_to_its_seat_stands(w, monkeypatch, left):
    """줄로 돌아가 기다리던 행은 `pc-run` 이 이미 끝나 부를 까닭이 없다 — 닫는다. 명령이 닫은 행은 안 고친다."""
    rid, seat = w.called()

    def run(kind, payload, **kw):
        c = tracker.connect()
        c.execute("UPDATE pc_run SET state=?, rc=1, waiter='' WHERE id=?", (left, rid))
        c.commit()
        c.close()
        return True, "끝"
    monkeypatch.setattr(batch.work, "run", run)
    batch.run_repo_job(w.jid, "", seat=seat)
    row, = w.seats()
    assert (row["state"], row["rc"]) == ("cancelled" if left == "queued" else left, 1)


def test_job_turned_off_is_not_started(w):
    w.fire("03:00")
    tracker.batch_set_enabled(w.conn, w.jid, False)
    assert w.tick()["called"] == [] and w.spawned == [] and w.seats()[0]["state"] == "cancelled"


def test_run_now_works_on_a_job_that_is_turned_off(w):
    """사람이 누른 「지금 실행」은 일정이 꺼져 있어도 돈다 — 줄에 선 자리도, 그 회차가 잡는 발행 자리도."""
    tracker.batch_set_enabled(w.conn, w.jid, False)
    assert batch.run_one(w.jid)[0] is True
    rid = w.seats()[0]["id"]
    now = time.time()
    assert w.tick(now) == {"called": [rid], "dropped": []}
    w.conn.execute("UPDATE pc_run SET called=0, pc='', fired=0")            # 부름을 놓쳐 다음 회차에 다시 봐도 사람 자리다
    w.conn.commit()
    assert w.tick(now + 200)["called"] == [rid]
    tracker.batch_job_delete(w.conn, w.jid)
    w.conn.execute("UPDATE pc_run SET called=0, pc='', fired=0")
    w.conn.commit()
    assert w.tick(now + 400)["dropped"] == [rid]                             # 지운 작업은 사람 자리여도 거둔다


def test_run_now_makes_the_waiting_seat_its_own(w):
    w.fire("03:00")
    w.conn.execute("UPDATE pc_run SET came=came-100")
    w.conn.commit()
    came = w.seats()[0]["came"]
    batch.run_one(w.jid)
    tracker.batch_set_enabled(w.conn, w.jid, False)
    seat, = w.seats()
    assert seat["came"] == came and w.tick()["called"] == [seat["id"]]


def test_a_publish_turn_that_went_back_is_not_a_success(w, monkeypatch):
    rid, seat = w.called("publish")

    def run(kind, payload, **kw):
        c = tracker.connect()
        lineseat.back(c, rid, "", now=time.time())
        c.close()
        return True, "[main-check] 발행하지 않았다"
    monkeypatch.setattr(batch.work, "run", run)
    assert batch.run_repo_job(w.jid, "", seat=seat, step="publish")[0] is True
    assert w.seats()[0]["state"] == "queued" and w.alerts == []             # 제 자리로 다시 기다린다
    last = tracker.batch_runs(w.conn, job_id=w.jid)[0]
    assert last["ok"] == 1 and "발행하지 않았다" in last["detail"]
    assert batch._run_word(_job(w.conn, "repo.rk.full"), last) == batch.SKIP_LABEL


@pytest.mark.parametrize("why", ["gone", "off"])
def test_a_job_that_can_never_start_leaves_the_line_and_alerts(w, why):
    w.fire("03:00")
    if why == "gone":
        _push_change(w.clone, _manifest(KIND))
    else:
        repos.set_enabled(w.conn, "rk", False)
    now = time.time()
    w.tick(now)
    w.tick(now + 10)
    seat, = w.seats()
    assert w.spawned == [] and seat["state"] == "cancelled" and seat["note"]
    assert [ok for ok, _d in w.runs()] == [1, 0] and len(w.alerts) == 1 and w.alerts[0][0][:2] == ("batch", "배치 실패")


def test_a_launch_that_fails_is_told_once_per_call_and_tried_again(w):
    w.fire("03:00")
    w.ok, now = False, time.time()
    assert w.tick(now)["called"] == [] and w.tick(now + 10)["called"] == []
    assert len(w.spawned) == 2 and [ok for ok, _d in w.runs()] == [1, 0]
    w.ok = True
    assert w.tick(now + 20)["called"] == [w.seats()[0]["id"]]


def test_turning_the_line_off_starts_the_waiting_job_the_old_way(w):
    w.fire("03:00")
    tracker.setting_set(w.conn, "line.on", "0")
    w.tick()
    (_jid, kw), = w.spawned
    assert kw["seat"] == "" and w.seats()[0]["state"] == "cancelled"
    assert batch.run_repo_job(w.jid, "")[0] is True
    assert (w.clone / "env.txt").read_text().strip() == "//"      # 차례표 없이 돈다


def test_the_unit_gets_the_seat_and_the_step(monkeypatch):
    seen = []

    class Done:
        returncode, stdout, stderr = 0, "", ""
    monkeypatch.setattr(batch.claude_run, "systemd_user_ok", lambda: True)
    monkeypatch.setattr(batch.subprocess, "run", lambda argv, **kw: seen.append(argv) or Done())
    assert _REAL_SPAWN({"id": 7, "key": "repo.rk.full"}, "", None, timeout=60, seat="3:tower", step="publish")
    assert seen[0][-6:] == ["--slot", "", "--seat", "3:tower", "--step", "publish"]


def _stranded(w, step="job", ok=True):
    """받는 PC 가 없는 채 2분이 지나 펌프가 차례 없이 띄운 자리 → 유닛에 준 `--seat`."""
    w.called(step)
    w.conn.execute("UPDATE pc_run SET called=0, pc=''")
    w.conn.commit()
    w.ok, now = ok, time.time()
    for ago in (125, 60, 0):
        w.tick(now - ago, board=[])
    return w.spawned[-1][1]["seat"]


def _register_tower(w):
    w.conn.execute("INSERT INTO pc(name,ssh,rank,created,updated) VALUES('tower','local',0,'','')")
    w.conn.commit()


@pytest.mark.parametrize("name", ["", "tower"])
@pytest.mark.parametrize("step", ["job", "publish"])
def test_a_job_without_any_pc_runs_here_out_of_turn(w, monkeypatch, name, step):
    """이 머신이 등록부에 없거나(`""`) 빼 뒀다. 잠금은 명령(`pc-run`·발행)이 쥐므로 돌기 앞에 놓는다."""
    if name:
        _register_tower(w)
    seat, real, free = _stranded(w, step), batch.work.run, []

    def run(*a, **kw):
        f = pcrun.heavy_slot(wait_s=0)
        free.append(f is not None and w.seats()[0]["state"] == "running")
        f.close()
        return real(*a, **kw)
    monkeypatch.setattr(batch.work, "run", run)
    row, = w.seats()
    assert seat == f"{row['id']}:"
    word = "publish" if step == "publish" else ""
    assert batch.run_repo_job(w.jid, "", seat=seat, step=word)[0] is True and free == [True]
    assert (w.clone / "env.txt").read_text().strip() == f"{row['id']}:{name}/{word}/{w.jid}"
    row, = w.seats()
    assert (row["state"], row["rc"], row["pc"]) == ("done", 0, name) and w.alerts == []


@pytest.mark.parametrize("why", ["잠금", "돌아온 PC"])
def test_a_stranded_job_that_cannot_run_now_stays_in_line(w, why):
    seat, held = _stranded(w), None
    if why == "잠금":
        held = pcrun.heavy_slot(wait_s=0)
    else:
        w.tick(board=[{**TOWER, "name": "other"}])
        w.conn.execute("UPDATE pc_run SET called=0, pc=''")
        w.conn.commit()
    assert batch.run_repo_job(w.jid, "", seat=seat) == (None, batch.LINE_MISSED)
    if held:
        held.close()
    row, = w.seats()
    assert row["state"] == "queued" and not (w.clone / "env.txt").exists() and w.runs() == [] and w.alerts == []
    pcrun.heavy_slot(wait_s=0).close()


def test_a_stranded_launch_that_fails_is_told_once_per_try(w):
    _stranded(w, ok=False)
    now = time.time()
    for sec in (10, 20, 30, 100):
        w.tick(now + sec, board=[])
    assert len(w.spawned) == 1 and [ok for ok, _d in w.runs()] == [0]
    w.tick(now + 200, board=[])
    assert len(w.spawned) == 2


def test_job_line_must_name_a_declared_kind(conn, tmp_path):
    def check(text):
        return repos.validate_manifest(text, base="develop")
    m, err = check(_heavy())
    assert err == "" and batch.repo_jobs.find(m, "schedule", "full").line == "full"
    assert batch.repo_jobs.find(check(_heavy(more=""))[0], "schedule", "full").line == ""
    for more in ('line = "none"', 'line = "Bad Kind"', "line = 3", 'line = "full"\n        lock = true'):
        assert check(_heavy(more=more))[0] is None, more
    for other in ('[[jobs]]\nkey = "x"\naction = "session"\nprompt = "p"\nline = "full"\n',
                  '[[on.merge]]\nkey = "x"\naction = "command"\nrun = ["true"]\nline = "full"\n'):
        assert check(_manifest(KIND, other))[0] is None, other
    _register(conn, tmp_path, _heavy())
    config.merge_repo("rk", fresh=True)                       # 저장된 선언 사본에도 남는다
    assert batch.repo_jobs.find(repos.manifest(conn, "rk"), "schedule", "full").line == "full"
