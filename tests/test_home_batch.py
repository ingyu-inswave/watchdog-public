"""저장소의 집에서 도는 배치(이슈 #20676 판 6 task 7) — 세션과 선언 작업이 집에 뜨고, 결과 줄은 집이 적고, 집이 비면 앞과 같다."""
import contextlib
import os

import pytest

import batch
import claude_run
import dispatch
import errand
import farside
import merge_worker
import mergehome
import owner
import repo_jobs
import repos
import sessguard
import tracker
import work

BG = "ab12cd34"
REAL_WHERE = mergehome.where       # 픽스처가 바꿔 끼우기 앞의 것


@pytest.fixture
def conn():
    with contextlib.closing(tracker.connect()) as c:
        yield c


@pytest.fixture
def w(conn, monkeypatch):
    """집을 시험이 정하는 관제소 — 띄우기와 부탁은 대역이 적어 둔다."""
    class W:
        home, away, launched, asked, said = "w1", "", [], [], None
    W.launched, W.asked = [], []
    W.said = lambda: (0, f"backgrounded · {BG}")
    monkeypatch.setattr(mergehome, "where", lambda repo: W.home or None)
    monkeypatch.setattr(sessguard, "away_why", lambda pc: W.away)
    monkeypatch.setattr(errand, "used", lambda: True)
    monkeypatch.setattr(claude_run, "parse_bg_id", lambda out: BG if BG in out else "")

    def place(issue_id=None, *, repo=None, kind="launch", **kw):
        if kw.get("pc") and W.away:
            raise repos.FarUnready(W.away, W.away + " — 이어지면 띄운다")
        return f"/srv/{kw.get('pc') or 'hub'}/{repo}", kw.get("pc", "")

    def run(prompt, **kw):
        W.launched.append((prompt, kw))
        got = W.said()
        return got if isinstance(got, dispatch.PutOff) else ("batch-x", *got)
    monkeypatch.setattr(dispatch, "launch_place_open", place)
    monkeypatch.setattr(dispatch, "run_claude", run)
    monkeypatch.setattr(errand, "call", lambda pc, name, args, **kw: W.asked.append((pc, name, args)))
    item = {"name": "밀기", "action": "session", "where": "home", "repo": "edge", "payload": "본문", "seed": [("*", "09:00")]}
    monkeypatch.setitem(batch.CATALOG, "zz-push", item)
    W.item, W.job = item, {"id": conn.execute("INSERT INTO batch_job(key,name,catalog_key,enabled,created,updated) VALUES('zz-push','밀기','zz-push',1,'','')").lastrowid,
                           "key": "zz-push", "name": "밀기", "catalog_key": "zz-push"}
    conn.commit()
    return W


SCHED = {"id": None, "dow": "*", "at": "09:00"}


def test_session_opens_at_the_home(w):
    w.item["far_text"] = lambda text, cwd: text + "|" + cwd
    ok, detail, burn = batch._launch(w.job, SCHED)
    (prompt, kw), = w.launched
    assert (ok, burn, tracker.launch_bg_id(detail)) == (True, True, BG)
    assert (kw["pc"], kw["cwd"], kw["tie"]) == ("w1", "/srv/w1/edge", {"batch": w.job["id"]}) and prompt.endswith("본문|/srv/w1/edge")


@pytest.mark.parametrize("err, ok", [(farside.Away("쉬는 날이다"), None), (ValueError("못 찾았다"), False)])
def test_a_text_that_cannot_be_written_for_the_home_is_not_sent(w, err, ok):
    def fail(_text, _cwd):
        raise err
    w.item["far_text"] = fail
    got, detail, burn = batch._launch(w.job, SCHED)
    assert (got, burn, w.launched) == (ok, True, []) and str(err) in detail


def test_blank_home_launches_as_before(w):
    w.home, w.item["far_text"] = "", lambda text, cwd: pytest.fail("집이 비었다")
    batch._launch(w.job, SCHED)
    (prompt, kw), = w.launched
    w.item["where"] = "console"
    batch._launch(w.job, SCHED)
    assert w.launched[1] == (prompt, kw) and not {"pc", "tie"} & set(kw) and kw["cwd"] == "/srv/hub/edge"


def test_away_home_skips_the_round_and_says_why(w):
    w.away = "w1 이 닿지 않는다"
    ok, detail, burn = batch._launch(w.job, SCHED)
    assert (ok, burn, w.launched) == (None, True, []) and "w1 이 닿지 않는다" in detail and "이어지면" not in detail
    assert batch.run_label(w.job, True, "[수동] " + detail) == batch.SKIP_LABEL


def test_put_off_is_a_skip_too(w):
    w.said = lambda: dispatch.PutOff(("x", 2, "refused: w1 이 답하지 않는다"))
    ok, detail, burn = batch._launch(w.job, SCHED)
    assert (ok, burn) == (None, True) and detail == batch.FAR_SKIP + "w1 이 답하지 않는다"


def test_unreadable_home_does_not_fall_back_to_the_console(w, monkeypatch):
    def lost(_repo):
        raise farside.Failed("등록 표를 못 읽었다")
    monkeypatch.setattr(mergehome, "where", lost)
    assert batch._launch(w.job, SCHED)[0] is False and w.launched == []


def test_unknown_launch_holds_the_next_one_until_settled(w, conn):
    def lost():
        raise errand.Unsure("launch", 15, "답이 끊겼다")
    w.said = lost
    ok, detail, burn = batch._launch(w.job, SCHED)
    assert (ok, burn) == (False, True) and detail.startswith(batch.LAUNCH_UNSURE)
    tracker.batch_mark_run(conn, w.job["id"], None, "", False, "[수동] " + detail)
    assert batch.push_session_idle(job=w.job)[0] is False
    batch.settle_launch(conn, {"batch": w.job["id"]}, True, tracker.LAUNCH_DETAIL_FMT.format(bg=BG))
    row = tracker.batch_runs(conn, job_id=w.job["id"])[0]
    assert (row["ok"], tracker.launch_bg_id(row["detail"])) == (1, BG)
    # 다른 PC 의 산 세션도 진행 중인 push 세션이다
    assert batch.running_push_session(w.job["id"], agents=lambda: [{"id": BG, "sid": "s", "pc": "w1", "state": "working"}]) == BG


# ── 저장소가 선언한 작업 ─────────────────────────────────────────────────────

@pytest.fixture
def declared(w, conn, monkeypatch, tmp_path):
    w.task = repo_jobs.Task("schedule", "t", "미리 돌리기", "command", ["true"], "", (), 5400, False, None)
    w.spawned = []
    w.job = {"id": conn.execute("INSERT INTO batch_job(key,name,repo_key,trigger,enabled,created,updated)"
                                " VALUES('repo.edge.t','미리 돌리기','edge','schedule',1,'','')").lastrowid,
             "key": "repo.edge.t", "name": "미리 돌리기", "repo_key": "edge", "trigger": "schedule"}
    conn.commit()
    monkeypatch.setattr(batch, "_repo_task", lambda job: (w.task, str(tmp_path), ""))
    monkeypatch.setattr(batch, "_spawn_repo_job", lambda job, *a, **kw: w.spawned.append((job["id"], a, kw)) or True)
    return w


def rows(conn, w):
    return [(r["ok"], r["detail"], r["pc"]) for r in tracker.batch_runs(conn, job_id=w.job["id"])]


def test_command_is_sent_home_and_the_result_replaces_the_waiting_row(declared, conn, monkeypatch):
    w = declared
    ok, detail, burn = batch._launch(w.job, SCHED, claim=("2026-12-28", None))
    (pc, name, args), = w.asked
    assert (ok, burn, w.spawned, pc, name) == (True, True, [], "w1", "repo_job") and detail == f"{batch.REPO_SPAWNED} · w1"
    assert (args["repo"], args["job"], args["timeout"], args["slot"]) == ("edge", w.job["id"], 5400, "2026-12-28")
    errand.TABLE["repo_job"].check(args)
    assert rows(conn, w) == [(1, batch.FAR_WAIT, "w1")]
    monkeypatch.setattr(owner, "pc_name", lambda: "w1")
    monkeypatch.setattr(repo_jobs, "payload_for", lambda *a, **kw: {})
    monkeypatch.setattr(work, "run", lambda *a, **kw: (False, "종료 1 — 빨강"))
    monkeypatch.setattr(batch.notify, "emit", lambda *a, **kw: pytest.fail("작업자는 폰에 안 보낸다"))
    assert batch.run_repo_job(w.job["id"], "", far=args["far"])[0] is False
    assert rows(conn, w) == [(0, "종료 1 — 빨강", "w1")]
    owed = tracker.batch_far_owed(conn)
    assert len(owed) == 1 and "미리 돌리기(w1)" in next(iter(owed.values()))


def test_locked_job_holds_the_merge_lock_at_the_home_not_at_the_console(declared, conn, monkeypatch, tmp_path):
    w = declared
    w.task = w.task._replace(lock=True)
    monkeypatch.setattr(mergehome, "where", REAL_WHERE)
    monkeypatch.setattr(mergehome, "_alone", lambda spec: False)
    monkeypatch.setattr(mergehome.gather, "home", lambda repo: "w1")
    me = {"pc": ""}
    monkeypatch.setattr(mergehome, "_me", lambda: me["pc"])
    monkeypatch.setattr(owner, "pc_name", lambda: me["pc"])
    monkeypatch.setattr(repo_jobs, "payload_for", lambda *a, **kw: {})

    def on(pc):             # 두 PC 의 락 자리는 서로 남이다
        monkeypatch.setattr(merge_worker, "LOCK_DIR", str(tmp_path / pc))
        monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / pc / "merge-worker.lock"))

    def free(pc):
        """`pc` 의 머지 워커가 지금 그 저장소의 락을 잡을 수 있나."""
        back = merge_worker.LOCK_DIR
        on(pc)
        got = merge_worker.acquire_lock("edge")
        if got is not None:
            got.close()
        on(os.path.basename(back))
        return got is not None
    seen = []
    monkeypatch.setattr(work, "run", lambda *a, **kw: seen.append((free("home"), free("hub"))) or (True, "끝"))

    on("hub")
    assert batch._launch(w.job, SCHED)[0] is True
    (_pc, _name, args), = w.asked
    assert free("hub") and seen == []                      # 보내기만 한 관제소는 락을 안 쥔다

    me["pc"] = "w1"
    on("home")
    assert batch.run_repo_job(w.job["id"], "", far=args["far"])[0] is True
    assert seen == [(False, True)]                         # 도는 동안 집의 머지는 기다리고 관제소의 락은 그대로다
    assert free("home") and rows(conn, w) == [(1, "끝", "w1")]


def test_lost_result_becomes_unknown_only_after_the_declared_time(declared, conn, monkeypatch):
    batch._launch(declared.job, SCHED)
    monkeypatch.setattr(batch.errand, "call", lambda *a, **kw: pytest.fail("집이 적을 줄은 묻지 않는다"))
    conn.execute("UPDATE batch_run SET at='2026-12-28 09:00:00'")
    conn.commit()
    assert batch.settle_far(conn, "2026-12-28 11:30:00") == []
    bad = batch.settle_far(conn, "2026-12-28 12:30:00")
    assert len(bad) == 1 and "결과를 모른다" in rows(conn, declared)[0][1]


def test_away_or_refused_home_leaves_no_waiting_row(declared, conn, monkeypatch):
    w = declared
    w.away = "w1 이 닿지 않는다"
    assert batch._launch(w.job, SCHED) == (None, batch.FAR_SKIP + "w1 이 닿지 않는다", True)
    w.away = ""

    def no(*_a, **_kw):
        raise errand.Refused("version", "코드를 맞추는 중이다")
    monkeypatch.setattr(errand, "call", no)
    ok, detail, _burn = batch._launch(w.job, SCHED)
    assert ok is None and "코드를 맞추는 중" in detail and rows(conn, w) == [] and w.spawned == []


@pytest.mark.parametrize("home, where", [("", "home"), ("w1", "console")])
def test_console_part_spawns_as_before(declared, conn, home, where):
    w = declared
    w.home, w.task = home, w.task._replace(where=where)
    assert batch._launch(w.job, SCHED, claim=("s", None)) == (True, batch.REPO_SPAWNED, True)
    assert w.asked == [] and w.spawned == [(w.job["id"], ("s", None, ""), {"prev": None, "timeout": 5400})] and rows(conn, w) == []


def test_line_seat_belongs_to_the_home_and_is_called_there(declared, conn):
    w = declared
    w.task = w.task._replace(line="claude-test")
    batch._stand_in_line(w.job, w.task, False, "w1")
    r = conn.execute("SELECT id, src_pc FROM pc_run").fetchone()
    assert r["src_pc"] == "w1"
    assert batch.launch_line_job(w.job["id"], r["id"], "lg", "") is True
    (pc, name, args), = w.asked
    assert (pc, name, args["seat"]) == ("w1", "repo_job", f"{r['id']}:lg") and w.spawned == []


def test_where_in_a_declaration():
    base = {"key": "aa", "action": "command", "run": ["x"]}
    repos._tasks([{**base, "where": "console"}], "jobs", extra=("where",))
    with pytest.raises(repos._Bad):
        repos._tasks([{**base, "where": "each"}], "jobs", extra=("where",))
    with pytest.raises(repos._Bad):         # 머지 뒤 작업은 머지가 돈 집에서 돈다
        repos._tasks([{**base, "where": "console"}], "on.merge", extra=("detach",))
    assert [t.where for t in repo_jobs.tasks_of({"jobs": [base, {**base, "key": "bb", "where": "console"}]})] == ["home", "console"]


@pytest.mark.parametrize("more", [{}, {"where": "home"}])
def test_publishing_never_leaves_the_console(more):
    """옛 관제소는 `where` 칸이 있는 선언을 통째로 거절해 발행 작업에 그 칸을 아직 못 적는다."""
    job = {"key": "public-publish", "action": "command", "run": ["bin/main-check"], **more}
    assert repo_jobs.tasks_of({"jobs": [job]})[0].where == "console"


def test_errand_refuses_when_this_pc_is_not_the_home(monkeypatch):
    args = {"repo": "edge", "job": 3, "key": "repo.edge.t", "timeout": 60, "far": "0" * 32}
    seen = []
    with monkeypatch.context() as mp:
        mp.setattr(mergehome, "_mine", lambda repo: seen.append(repo))
        mp.setattr(batch, "_spawn_repo_job", lambda job, *a, **kw: seen.append((job, a, kw)) or True)
        assert errand._repo_job(args) == ("done", {})
    assert seen == ["edge", ({"id": 3, "key": "repo.edge.t"}, ("", None, ""),
                             {"prev": None, "timeout": 60, "seat": "", "step": "", "far": "0" * 32})]
    with pytest.raises(errand.Refused):
        errand._repo_job(args)
