"""집이 작업자인 저장소의 워커가 올리기와 push 바로 앞에서 작업 허가와 집을 보나(이슈 #20676 판 7).

그물의 축: ① 허가가 묵었거나 집이 바뀌었으면 기준 브랜치도 원격도 그대로다 ② 요청은 대기로 돌아가 그때의 집이 한 번만 올린다. 실패로 안 센다
③ 새 집이 이미 맡은 요청은 안 건드린다 ④ 관제소 PC 는 오늘과 같다."""
import builtins
import contextlib
import os
import sqlite3
import time

import pytest

import config
import helpers
import merge_queue
import merge_worker
import tracker
import work
from test_far_merge import q, w2, work as branch  # noqa: F401 — 픽스처
from test_far_merge_ref import _sh
from test_farside import commit
from test_gather import HEADS, PC, lab  # noqa: F401 — 픽스처
from test_home_source import PUSH, home  # noqa: F401 — 픽스처
from test_merge_bundle import pack  # noqa: F401
from test_merge_worker import conn, repo  # noqa: F401 — 픽스처
from test_merge_worker_ledger import led  # noqa: F401
from test_merge_worker_line import line  # noqa: F401
from test_work_permit import _boot, _up

PERMIT = ("run", "work-permit")
GIT = merge_queue._git                # conftest 가 막는다


def permit(root, age=0, boot=None):
    os.makedirs(root / "run", exist_ok=True)
    (root / "run" / "work-permit").write_text(f"{boot or _boot()} {_up() - age}\n")


@pytest.fixture
def far(home, lab, monkeypatch):  # noqa: F811
    """허가를 받는 집."""
    monkeypatch.setattr(merge_worker._permit(), "on_console", lambda: False)
    permit(lab.root)
    home.late = lambda: permit(lab.root, 541)

    def moves(to="w2"):
        home.q.conn.execute("UPDATE repo SET home=? WHERE key='edge'", (to,))
        home.q.conn.commit()
    home.moves = moves
    home.pushed = lambda: _sh(home.origin, "for-each-ref", "--format=%(objectname)", "refs/heads/main").strip()
    return home


def ask(q, lab, name="x"):  # noqa: F811
    """게이트가 도는 요청 하나 → (번호, 지금의 기준 브랜치)."""
    branch(lab, name, name)
    commit(lab.far, f"앞 {name}", name=f"ahead-{name}")
    return q.ask(name), lab.ref(HEADS + "main", lab.far)


def waits(q, rid, says):  # noqa: F811
    row = q.req(rid)
    assert row["state"] == "approved" and says in row["detail"], row
    assert any(t.startswith("[머지 멈춤]") and says in t for t in q.logs())
    assert not q.conn.execute("SELECT 1 FROM work WHERE state IN ('leased', 'started', 'uncertain')").fetchone()
    return True


# ── 올리기 ──────────────────────────────────────────────────────────────────

def test_a_fresh_permit_at_the_home_lands_as_before(far, q, lab):  # noqa: F811
    rid, before = ask(q, lab)
    assert far.drain()["merged"] == 1 and q.req(rid)["state"] == "merged" and far.tip() != before
    assert far.pushed() == far.tip()


@pytest.mark.parametrize("what, says", [("late", "관제소와 끊겨"), ("moves", "w2 에서 돈다"), ("both", "관제소와 끊겨"),
                                        ("gone", "허가를 거뒀다"), ("other-boot", "관제소와 끊겨")])
@pytest.mark.parametrize("red", [False, True])
def test_nothing_goes_up_when_the_home_is_lost_during_the_gate(far, q, lab, what, says, red):  # noqa: F811
    """빨강도 여기 것이 아니다 — 적으면 새 집이 도는 요청이 실패로 내려간다."""
    rid, before = ask(q, lab)
    q.red = ("x",) if red else ()

    def lose():
        if what in ("late", "both"):
            far.late()
        if what in ("moves", "both"):
            far.moves()
        if what == "gone":
            os.unlink(lab.root.joinpath(*PERMIT))
        if what == "other-boot":
            permit(lab.root, boot="다른-부팅")
    q.todo = [lose]
    out = far.drain()
    assert len(q.gates) == 1 and far.tip() == before and not far.pushed()
    assert (out["merged"], out["failed"], out["held"]) == (0, 0, 1) and waits(q, rid, says), (out, q.req(rid), q.logs())
    assert not q.notes and not merge_worker._halt_reason(q.conn, "edge")
    # 다시 이어진 집이 처음부터 한 번 올린다
    q.red = ()
    far.moves(PC)
    permit(lab.root)
    assert far.drain()["merged"] == 1 and len(q.gates) == 2
    assert _sh(lab.far, "rev-list", "--count", "--merges", f"{before}..main").strip() == "1" and far.drain()["merged"] == 0


def test_the_permit_is_looked_at_again_after_the_wait_for_the_index(far, q, lab, monkeypatch):  # noqa: F811
    """남의 `index.lock` 을 기다리는 사이에 끊겼다."""
    rid, before = ask(q, lab)
    lock = lab.far / ".git" / "index.lock"
    q.todo = [lambda: lock.write_text("")]
    slept = []

    def nap(_sec):
        slept.append(1)
        lock.unlink(missing_ok=True)
        far.late()
    monkeypatch.setattr(merge_worker, "_sleep", nap)
    monkeypatch.setattr(merge_worker, "_wait_index_clean", lambda *a, **k: None)
    far.drain()
    assert slept and far.tip() == before and waits(q, rid, "관제소와 끊겨")


def test_no_more_requests_are_taken_and_no_worker_is_started_again(far, q, lab, monkeypatch):  # noqa: F811
    one, before = ask(q, lab)
    two, before = ask(q, lab, "y")
    q.todo = [far.late]
    monkeypatch.setattr(merge_worker, "_called_late", lambda *a: True)
    monkeypatch.setattr(merge_worker, "_respawn", lambda repo: pytest.fail("끊긴 워커가 저를 또 띄웠다"))
    out = far.drain()
    assert "관제소와 끊겨" in out["skipped"] and len(q.gates) == 1 and q.req(two)["detail"] == "자동 처리 대기"
    assert far.drain()["held"] == 0 and len(q.gates) == 1 and far.tip() == before and q.req(one)["state"] == "approved"


def test_the_count_of_holds_is_kept(far, q, lab):  # noqa: F811
    rid, _before = ask(q, lab)
    tracker.merge_req_mark(q.conn, rid, "approved", "보류(2/3): 게이트 도중 main 가 움직였다")
    q.todo = [far.late]
    far.drain()
    assert merge_worker._wait_kept_holds(q.req(rid)["detail"]) == 2


# ── DB 에 못 닿는다 ─────────────────────────────────────────────────────────

class Shut:
    """끊긴 뒤의 문."""
    def __init__(self, c, cut):
        self.c, self.cut = c, cut

    def __getattr__(self, name):
        if self.cut and name in ("execute", "commit"):
            raise sqlite3.OperationalError("database is locked: DB 문이 끊겼다")
        return getattr(self.c, name)


@pytest.fixture
def cord(far, q, lab, monkeypatch):  # noqa: F811
    """`cut()` 하면 문이 끊기고(`late` 면 허가도 묵고) `join()` 하면 다시 이어진다. 장부의 접속도 같은 문이다."""
    cut, link, put = [], tracker.connect, work._Ledger._set
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: Shut(link(*a, **k), cut))
    monkeypatch.setattr(merge_worker, "_sleep", lambda s: None)

    def _set(led, *a, **k):
        if cut:
            raise sqlite3.OperationalError("database is locked: DB 문이 끊겼다")
        return put(led, *a, **k)
    monkeypatch.setattr(work._Ledger, "_set", _set)

    class Cord:
        def cut(self, late=True):
            cut.append(1)
            if late:
                far.late()

        def join(self):
            cut.clear()
            permit(lab.root)

        def settle(self):
            """다시 이어진 집의 다음 워커가 앞의 것을 정리하기만 한다."""
            self.join()
            with far.at(PC):
                return merge_worker.drain(limit=0, repo="edge")
    return Cord()


@pytest.mark.parametrize("late", [True, False])
def test_without_the_db_nothing_goes_up_and_the_next_worker_runs_it_again(far, q, lab, cord, late):  # noqa: F811
    """문은 다리와 함께 끊긴다. 적지 못한 요청은 `running` 으로 남고, 다음 워커가 실패가 아니라 대기로 돌린다."""
    rid, before = ask(q, lab)
    q.todo = [lambda: cord.cut(late)]
    far.drain()
    assert far.tip() == before and not far.pushed() and q.req(rid)["state"] == "running"
    cord.join()
    out = far.drain()
    assert out["merged"] == 1 and out["failed"] == 0 and len(q.gates) == 2, (out, q.req(rid))
    assert any("[머지 멈춤]" in t and "끊" in t and "이어지면" in t for t in q.logs()) and not q.notes


def test_a_cut_does_not_use_up_a_hold(far, q, lab, cord):  # noqa: F811
    """앞서 두 번 보류된 요청이 한 번 끊겼다. 보류 수는 그대로고 실패가 아니다."""
    rid, before = ask(q, lab)
    tracker.merge_req_mark(q.conn, rid, "approved", "보류(2/3): 게이트 도중 main 가 움직였다")
    q.todo = [cord.cut]
    far.drain()
    cord.settle()
    row = q.req(rid)
    assert row["state"] == "approved" and merge_worker._wait_kept_holds(row["detail"]) == 2, row
    assert row["detail"].startswith("대기:") and not q.notes and far.tip() == before


@pytest.mark.parametrize("db", [True, False])
def test_a_hold_after_cuts_is_the_first_one(far, q, lab, cord, db):  # noqa: F811
    """두 번 끊긴 뒤 기준 브랜치가 처음 움직였다. 셋째 보류로 세면 안 잰 트리가 3-way 로 올라간다."""
    rid, _before = ask(q, lab)
    for _ in range(2):
        q.todo = [cord.cut if db else far.late]
        far.drain()
        cord.settle()
    moved = []
    q.todo = [lambda: moved.append(commit(lab.far, "끼어듦", name="moved"))]
    far.drain()
    assert q.req(rid)["detail"].startswith("보류(1/3)") and [far.tip()] == moved, q.req(rid)


@pytest.mark.parametrize("db", [True, False])
def test_cuts_never_fail_a_request_and_a_person_hears_once(far, q, lab, cord, db):  # noqa: F811
    rid, before = ask(q, lab)
    for n in range(1, 6):
        q.todo = [cord.cut if db else far.late]
        far.drain()
        cord.settle()
        row = q.req(rid)
        assert row["state"] == "approved" and f"못 올림 {n}번째" in row["detail"], row
        assert len(q.notes) == int(n >= 2), q.notes
        owed = q.conn.execute("SELECT key FROM setting WHERE key LIKE 'merge.owed.notify.%'").fetchall()
        assert len(owed) == int(n >= 2), "알림은 상태와 한 트랜잭션에 적혀 관제소가 보낸다"
    assert "끊" in str(q.notes[0]) and len([t for t in q.logs() if t.startswith("[머지 멈춤]")]) == 5
    assert far.drain()["merged"] == 1 and _sh(lab.far, "rev-list", "--count", "--merges", f"{before}..main").strip() == "1"


@pytest.mark.parametrize("where", ["claim", "gate", "job"])
def test_a_short_cut_that_is_over_by_the_time_it_is_asked_about(far, q, lab, monkeypatch, where):  # noqa: F811
    """문장 하나가 문의 시한에 지고 곧 이어졌다. 허가도 집도 멀쩡하지만 요청 탓이 아니다."""
    rid, before = ask(q, lab)
    went = []

    def locked(*_a, **_k):
        went.append(1)
        raise sqlite3.OperationalError("database is locked: DB 문이 60초 동안 안 열렸다")
    with monkeypatch.context() as mp:
        if where == "gate":
            q.todo = [locked]
        else:
            mp.setattr(tracker if where == "claim" else merge_worker, "merge_req_set_work" if where == "claim" else "merge_local_machine", locked)
        out = far.drain()
    row = q.req(rid)
    assert went and (out["failed"], out["held"]) == (0, 1) and row["state"] == "approved" and "못 올림 1번째" in row["detail"], (out, row)
    assert far.tip() == before and far.drain()["merged"] == 1


def test_an_error_of_the_request_itself_still_fails_it(far, q, lab):  # noqa: F811
    rid, before = ask(q, lab)

    def wrong():
        raise sqlite3.OperationalError("no such column: x")
    q.todo = [wrong]
    assert far.drain()["failed"] == 1 and q.req(rid)["state"] == "failed" and far.tip() == before


class Killed(BaseException):
    pass


def kill(far, q, monkeypatch):  # noqa: F811
    """게이트 도중 워커가 죽는다."""
    def die():
        raise Killed
    q.todo = [die]
    with monkeypatch.context() as mp:
        mp.setattr(work._Ledger, "finish", lambda *a: None)
        with pytest.raises(Killed):
            far.drain()


def test_a_request_that_kills_its_worker_every_time_ends_as_failed(far, q, lab, cord, monkeypatch):  # noqa: F811
    """사이에 끊긴 것은 안 센다."""
    rid, before = ask(q, lab)
    tracker.merge_req_mark(q.conn, rid, "approved", "보류(2/3): 게이트 도중 main 가 움직였다")
    for n in range(3):
        kill(far, q, monkeypatch)
        if n == 1:
            q.todo = [cord.cut]
            far.drain()
            cord.settle()
    assert merge_worker._wait_kept_holds(q.req(rid)["detail"]) in (0, 2)
    cord.settle()
    assert q.req(rid)["state"] == "failed" and len(q.gates) == 4 and far.tip() == before


def test_a_pc_that_never_came_back_is_not_a_dead_worker(far, q, lab, monkeypatch):  # noqa: F811
    """새 집이 앞 집의 일을 잰다. 앞 집에서 무엇이 있었는지는 모르지만 그 PC 를 잃은 것이다."""
    rid, _before = ask(q, lab)
    for _ in range(4):
        q.conn.execute("UPDATE merge_request SET state='running' WHERE id=?", (rid,))
        q.conn.commit()
        row = q.req(rid)
        with far.at("w2"):
            assert merge_worker._late_again(q.conn, row, {"home": PC, "repo": "edge", "request": rid, "prev_detail": row["detail"]}, 7)
    assert "못 올림 4번째" in q.req(rid)["detail"]


def test_a_single_run_keeps_the_count_of_holds(far, q, lab, monkeypatch):  # noqa: F811
    """화면 단발(`merge_queue.run`)도 앞의 보류 수를 안다."""
    rid, _before = ask(q, lab)
    tracker.merge_req_mark(q.conn, rid, "approved", "보류(2/3): 게이트 도중 main 가 움직였다")
    q.todo = [far.late]
    with far.at(PC):
        merge_queue.run(rid)
    assert merge_worker._wait_kept_holds(q.req(rid)["detail"]) == 2


def test_a_cut_after_a_refused_fast_forward_is_not_a_failure(far, q, lab, monkeypatch):  # noqa: F811
    """첫 시도는 거절돼 아무것도 안 올라갔다. 둘째 시도의 확인 앞에서 난 것은 올리기 전의 예외다."""
    rid, before = ask(q, lab)
    real, plans = merge_worker._base_move_plan, []

    def plan(*a):
        plans.append(1)
        if len(plans) == 2:
            raise sqlite3.OperationalError("database is locked: DB 문이 끊겼다")
        return real(*a)
    monkeypatch.setattr(merge_worker, "_base_move_plan", plan)
    raw = merge_worker._git_merge_retrying_index_lock

    def refused(path, *a, check=None, **k):
        if check:
            check()
        return (128, "", "fatal: Not possible to fast-forward, aborting.") if "--ff-only" in a else raw(path, *a, check=check, **k)
    monkeypatch.setattr(merge_worker, "_git_merge_retrying_index_lock", refused)
    out = far.drain()
    assert len(plans) == 2 and out["failed"] == 0 and q.req(rid)["state"] == "approved" and far.tip() == before, (out, q.req(rid))


def three_way(monkeypatch):
    """게이트 뒤 auto-sync 가 끼어든 것으로 가른다 — 산 폴더 밖에서 만들어 올리는 갈래다(이슈 #20748)."""
    monkeypatch.setattr(merge_worker, "_base_move_plan", lambda *a: ("autosync", 1))


def test_a_cut_after_a_refused_three_way_is_not_a_failure(far, q, lab, monkeypatch):  # noqa: F811
    """만들 때마다 기준 브랜치가 움직여 거듭 거절됐다. 올라간 것이 없으니 보류를 적다 난 것도 올리기 전의 예외다."""
    rid, before = ask(q, lab)
    three_way(monkeypatch)
    raw, lifts = merge_worker._git_merge_retrying_index_lock, []

    def refused(path, *a, **k):
        if "--ff-only" not in a:
            return raw(path, *a, **k)
        k["check"]()
        lifts.append(a)
        return 128, "", "fatal: Not possible to fast-forward, aborting."
    monkeypatch.setattr(merge_worker, "_git_merge_retrying_index_lock", refused)

    def cut(*a, **k):
        raise sqlite3.OperationalError("database is locked: DB 문이 끊겼다")
    monkeypatch.setattr(merge_worker, "_hold_next", cut)
    out = far.drain()
    assert len(lifts) == merge_worker.MERGE_REMAKE, lifts
    assert out["failed"] == 0 and q.req(rid)["state"] == "approved" and far.tip() == before, (out, q.req(rid))


def test_a_three_way_made_while_the_home_was_lost_is_not_lifted(far, q, lab, monkeypatch):  # noqa: F811
    """산 폴더 밖에서 만드는 사이에 끊겼다 — 만든 커밋을 올리기 바로 앞에서 다시 본다."""
    rid, before = ask(q, lab)
    three_way(monkeypatch)
    raw, made = merge_worker._make_merge, []

    def make(*a):
        made.append(raw(*a))
        far.late()
        return made[-1]
    monkeypatch.setattr(merge_worker, "_make_merge", make)
    far.drain()
    assert len(made) == 1 and made[0][0] == 0 and made[0][1] and far.tip() == before and waits(q, rid, "관제소와 끊겨")


# ── 새 집이 이미 맡았다 ─────────────────────────────────────────────────────

@pytest.mark.parametrize("permitted", [True, False])
@pytest.mark.parametrize("how", ["measured", "again", "landed"])
def test_what_the_new_home_took_is_not_touched(far, q, lab, how, permitted):  # noqa: F811
    """멎었던 옛 집이 깨어났다. 새 집은 그 일을 재고, 다시 집었거나 벌써 올렸다. 옛 워커는 게이트를 마저 돌며 제 상태를 적는다."""
    if not permitted:
        os.unlink(lab.root.joinpath(*PERMIT))
    rid, before = ask(q, lab)

    def taken():
        far.moves()
        c, wid = q.conn, q.req(rid)["work_id"]
        c.execute("UPDATE work SET state='uncertain' WHERE id=?", (wid,))
        work.settle(c, wid, "cancelled", {}, how="measured")
        new = c.execute("INSERT INTO work(executor_id, kind, payload, state, priority, created, updated) "
                        "SELECT executor_id, kind, payload, 'started', priority, created, updated FROM work WHERE id=?", (wid,)).lastrowid
        c.execute("UPDATE merge_request SET detail='새 집의 글', state=?, work_id=? WHERE id=?",
                  ("merged" if how == "landed" else "running", wid if how == "measured" else new, rid))
        c.commit()
        merge_worker._mark(c, rid, "running", "게이트 실행 중")
    q.todo = [taken]
    far.drain()
    row = q.req(rid)
    assert far.tip() == before and (row["state"], row["detail"]) == ("merged" if how == "landed" else "running", "새 집의 글")


# ── 묶음 ────────────────────────────────────────────────────────────────────

def test_a_bundle_goes_back_whole(pack, monkeypatch):  # noqa: F811
    rids, base, cut = pack.stand("one", "two"), pack.top(), []
    monkeypatch.setattr(merge_worker, "_watching", lambda repo: merge_worker._Watch(repo, seen=True))
    monkeypatch.setattr(merge_worker, "permit_late", lambda: ("관제소와 끊겨 있다" if cut else "", True))
    pack.during(lambda: cut.append(1))
    out = pack.run(rids[0])
    assert (out["merged"], out["failed"]) == (0, 0) and pack.sizes() == [2] and pack.top() == base, (out, pack.req(rids[0])["detail"])
    assert pack.states(rids) == ["approved"] * 2 and all("관제소와 끊겨" in pack.req(r)["detail"] for r in rids)


# ── push ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("what, says", [("late", "관제소와 끊겨"), ("moves", "w2 에서 돈다")])
def test_a_landing_is_not_pushed_when_the_home_is_lost_after_it(far, q, lab, monkeypatch, what, says):  # noqa: F811
    rid, before = ask(q, lab)
    done = merge_worker._finish_merged

    def then(*a, **k):
        got = done(*a, **k)
        getattr(far, what)()
        return got
    monkeypatch.setattr(merge_worker, "_finish_merged", then)
    out = far.drain()
    assert q.req(rid)["state"] == "merged" and far.tip() != before and not far.pushed(), "올린 것은 되돌리지 않는다"
    assert says in out["push"]["edge"]["skipped"] and any(t.startswith("[push 안 함]") and says in t for t in q.logs())


def landed_then(monkeypatch, what):
    """착지를 적은 바로 뒤에 `what()`."""
    done = merge_worker._finish_merged

    def then(*a, **k):
        got = done(*a, **k)
        what()
        return got
    monkeypatch.setattr(merge_worker, "_finish_merged", then)


def pushes(q):  # noqa: F811
    return [t.split("]")[0] + "]" for t in reversed(q.logs()) if t.startswith("[push")]


def owing(q):  # noqa: F811
    return [r[0] for r in q.conn.execute("SELECT key FROM setting WHERE key LIKE 'merge.unpushed.%'")]


@pytest.mark.parametrize("db", [True, False])
def test_the_next_pass_makes_up_for_the_push(far, q, lab, monkeypatch, cord, db):  # noqa: F811
    """막힌 뒤 다시 이어졌고 집은 그대로다. 대기하는 요청이 없어도 5분 점검이 그 집의 워커를 깨우고, 그 패스가 한 번 민다."""
    rid, _before = ask(q, lab)
    with monkeypatch.context() as mp:
        landed_then(mp, cord.cut if db else far.late)
        far.drain()
    assert q.req(rid)["state"] == "merged" and not far.pushed() and owing(q) == [f"merge.unpushed.{rid}"]
    assert pushes(q) == ([] if db else ["[push 안 함]"])
    cord.join()
    assert tracker.merge_req_lanes(q.conn) == [] and merge_worker.unpushed_lanes(q.conn) == ["edge"]
    woken = []
    monkeypatch.setattr(merge_worker, "_tick_lanes", lambda lanes: woken.extend(lanes) or {})
    monkeypatch.setattr(merge_worker, "deploy_running", lambda: False)
    monkeypatch.setattr(merge_worker, "_preload", lambda: None)
    for mod, name in ((merge_worker.worktree_archive, "prune"), (merge_worker, "sweep_leftover_worktrees"), (merge_worker, "sweep_stray_procs"),
                      (merge_worker, "sweep_held_repairs"), (merge_worker, "notify_unrepaired_halts"), (merge_worker.mergehome, "pay")):
        monkeypatch.setattr(mod, name, lambda *a, **k: None)
    with far.at(""):
        merge_worker.main(["--tick"])
    assert woken == ["edge"]
    out = far.drain()
    assert far.pushed() == far.tip() and out["push"]["edge"]["rc"] == 0 and out["merged"] == 0
    assert pushes(q) == ["[push 안 함]", "[push]"] and "끊겨" in next(t for t in q.logs() if t.startswith("[push 안 함]"))
    assert not owing(q) and merge_worker.unpushed_lanes(q.conn) == [] and "push" not in far.drain()


def test_a_worker_that_died_before_the_push_is_made_up_for(far, q, lab, monkeypatch):  # noqa: F811
    rid, _before = ask(q, lab)

    def die():
        raise Killed
    with monkeypatch.context() as mp:
        landed_then(mp, die)
        mp.setattr(work._Ledger, "finish", lambda *a: None)
        with pytest.raises(Killed):
            far.drain()
    assert q.req(rid)["state"] == "merged" and not far.pushed()
    far.drain()
    assert far.pushed() == far.tip() and not owing(q)


def test_the_old_home_leaves_the_push_to_the_new_one(far, q, lab, monkeypatch, cord):  # noqa: F811
    """집이 옮겨졌으면 옛 집은 안 민다. 무엇을 안 밀었는지는 새 집이 볼 수 있게 DB 에 남는다."""
    rid, _before = ask(q, lab)
    with monkeypatch.context() as mp:
        landed_then(mp, lambda: (cord.cut(), far.moves()))
        far.drain()
    cord.join()
    out = far.drain()
    assert "w2 에서 돈다" in out["skipped"] and not far.pushed() and merge_worker.unpushed_lanes(q.conn) == []
    assert [(r["id"], home) for r, home in merge_worker.unpushed(q.conn, "edge")] == [(rid, PC)]


def test_a_push_that_failed_is_told_and_not_tried_for_ever(far, q, lab, monkeypatch):  # noqa: F811
    rid, _before = ask(q, lab)
    monkeypatch.setattr(merge_worker, "run_push", lambda spec: (1, "rejected"))
    far.drain()
    assert [n[0] for n in q.notes] == ["push 실패"] and not owing(q) and "push" not in far.drain() and len(q.notes) == 1


def test_the_push_asked_from_the_console_looks_at_the_permit(far, lab, monkeypatch):  # noqa: F811
    monkeypatch.setattr(merge_queue, "_git", GIT)
    with far.at(PC):
        far.late()
        ok, text = merge_queue.push_out(str(lab.far), "main")
        assert not ok and "관제소와 끊겨" in text and not far.pushed()
        permit(lab.root)
        ok, text = merge_queue.push_out(str(lab.far), "main")
        assert ok and far.pushed() == far.tip(), text


# ── 따라 받기 ───────────────────────────────────────────────────────────────

def test_following_the_upstream_waits_for_the_home_too(far, q, lab, monkeypatch):  # noqa: F811
    rid, _before = ask(q, lab)
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "sync", {"ref": "up/main", "cmd": ["x"], "timeout": 5})
    monkeypatch.setattr(merge_worker, "run_sync", lambda *a: pytest.fail("끊긴 채 기준 브랜치를 옮겼다"))
    look = merge_worker.precheck
    monkeypatch.setattr(merge_worker, "precheck", lambda row: far.late() or look(row))
    far.drain()
    assert waits(q, rid, "관제소와 끊겨")


# ── 오늘과 같은 PC ──────────────────────────────────────────────────────────

@contextlib.contextmanager
def watched(monkeypatch):
    """그동안의 SQL 과 연 파일."""
    sql, files, link, real = [], [], tracker.connect, builtins.open

    def traced(*a, **k):
        c = link(*a, **k)
        c.set_trace_callback(sql.append)
        return c

    def opened(path, *a, **k):
        files.append(str(path))
        return real(path, *a, **k)
    with monkeypatch.context() as mp:
        mp.setattr(tracker, "connect", traced)
        mp.setattr(builtins, "open", opened)
        yield sql, files


def test_the_hub_does_nothing_more(far, q, lab, monkeypatch):  # noqa: F811
    """관제소 PC 는 묵은 허가가 남아 있어도 안 읽는다. SQL 과 연 파일은 확인이 하나도 없는 워커와 같다."""
    far.moves("")
    lab.home = config.MERGE_REPOS["edge"]["home"] = ""
    far.late()
    monkeypatch.setattr(merge_worker, "run_push", PUSH)
    never = lambda *a, **k: pytest.fail("관제소 PC 가 집의 확인을 했다")       # noqa: E731
    for name in ("_permit", "_move_mine", "_left", "_left_put", "unpushed", "_drop_unpushable", "_say_unpushed"):
        monkeypatch.setattr(merge_worker, name, never)

    def one(name):
        branch(lab, name, name)
        commit(lab.hub, "앞", name="ahead-" + name)
        rid = q.ask(name)
        with watched(monkeypatch) as (sql, files):
            assert q.drain()["merged"] == 1 and q.req(rid)["state"] == "merged"
        assert merge_worker.unpushed_lanes(q.conn) == []
        return [x.split(None, 1)[0] for x in sql], len(files)
    one("a")
    now = one("b")
    with monkeypatch.context() as mp:
        mp.setattr(merge_worker, "_watching", lambda repo: None)
        mp.setattr(merge_worker, "shut", lambda conn=None: "")
        mp.setattr(merge_worker, "_cut_off", lambda *a: None)
        mp.setattr(merge_worker, "_fenced", lambda: False)
        assert one("c") == now
    assert far.pushed() == far.tip(lab.hub)


def test_a_worker_without_a_permit_asks_the_home(far, q, lab):  # noqa: F811
    """「사람이 고른다」인 PC. 사람이 집을 옮긴 뒤 옛 워커가 게이트에서 깨어났다. 집이 그대로면 전처럼 올리고 민다."""
    os.unlink(lab.root.joinpath(*PERMIT))
    rid, before = ask(q, lab)
    q.todo = [far.moves]
    assert far.drain()["held"] == 1 and far.tip() == before and not far.pushed() and waits(q, rid, "w2 에서 돈다")
    far.moves(PC)
    assert far.drain()["merged"] == 1 and far.pushed() == far.tip() != before


def test_the_rule_is_the_one_the_session_hook_uses(far, lab):  # noqa: F811
    assert os.path.realpath(merge_worker._permit().__file__).endswith("claude-plugin/lib/permit.py")
    with far.at(PC):
        assert merge_worker.permit_late() == ("", True)
        permit(lab.root, 539)
        assert merge_worker.permit_late() == ("", True)
        lab.root.joinpath(*PERMIT).write_text("깨진 글")
        assert merge_worker.permit_late()[0]
    with far.at(""):
        assert merge_worker.permit_late() == ("", False)


# ── 무거운 시험 줄에 서는 집 ────────────────────────────────────────────────

@pytest.fixture
def lined(far, q, lab):  # noqa: F811
    """요청이 줄에 선다. `call(rid)` 는 펌프 대신 그 요청을 이 PC 로 부른다."""
    helpers.take_seat(q.mp, None)

    def call(rid):
        called = q.conn.execute("UPDATE pc_run SET pc=?, called=? WHERE waiter=? AND state='queued'", (PC, time.time(), f"merge:{rid}"))
        assert called.rowcount == 1
        q.conn.commit()

    def stand():
        rid, before = ask(q, lab)
        far.drain()                                    # 차례가 없어 줄에 선다
        assert q.req(rid)["detail"] == merge_worker.LINE_WAIT and not q.gates
        return rid, before
    far.call, far.stand = call, stand
    return far


def test_the_count_of_dead_workers_crosses_the_line(lined, q, lab, monkeypatch):  # noqa: F811
    """돌 때마다 워커를 죽이는 요청은 줄을 거쳐 와도 세 번째에 실패다."""
    rid, before = lined.stand()
    for n in (1, 2, 3):
        lined.call(rid)
        kill(lined, q, monkeypatch)
        lined.drain()
        row = q.req(rid)
        if n < 3:
            assert row["detail"] == f"{merge_worker.LINE_WAIT} · 워커 멈춤 {n}/3", row
            assert not merge_queue.real_hold(dict(row)) and merge_queue.line_talk(dict(row))
    assert row["state"] == "failed" and len(q.gates) == 3 and lined.tip() == before


def test_the_count_of_cuts_crosses_the_line(lined, q, lab, cord):  # noqa: F811
    """거듭 못 올리는 요청은 줄을 거쳐 와도 두 번째에 한 번 알린다."""
    rid, _before = lined.stand()
    for n in (1, 2, 3):
        lined.call(rid)
        q.todo = [cord.cut]
        lined.drain()
        cord.join()
        q.conn.execute("UPDATE pc_run SET beat=0 WHERE state='running'")    # 끊겨 못 닫은 자리의 맥이 멎은 지 오래다
        q.conn.commit()
        lined.drain()
        assert q.req(rid)["detail"] == f"{merge_worker.LINE_WAIT} · 못 올림 {n}번째", q.req(rid)
        assert len(q.notes) == int(n >= 2), q.notes


@pytest.mark.parametrize("tail, hold", [("", False), (" · 못 올림 1번째", False), (" · 워커 멈춤 2/3", False),
                                        (" · 못 올림 2번째 · 워커 멈춤 1/3", False), (" · 보류 1/3 유지", True),
                                        (" · 못 올림 1번째 · 보류 1/3 유지", True)])
@pytest.mark.parametrize("said", [merge_worker.LINE_WAIT, merge_worker.AGAIN_WAIT + "진 시험 이름을 다 못 읽었다"])
def test_the_counts_are_not_a_hold_on_the_screen(said, tail, hold):
    row = {"state": "approved", "detail": said + tail}
    assert merge_queue.real_hold(row) is hold and merge_queue.line_talk(row) is not hold


def test_the_hold_tail_stays_last_over_a_wait(far, q, lab):  # noqa: F811
    rid, _before = ask(q, lab)
    was = "대기: 까닭 — 올리지 않았다 · 못 올림 1번째 · 워커 멈춤 2/3 · 보류 1/3 유지"
    tracker.merge_req_mark(q.conn, rid, "running", was)
    merge_worker._wait_held(q.conn, rid, q.req(rid), merge_worker.ROOM_WAIT_PREFIX + "2GB", was)
    assert q.req(rid)["detail"] == merge_worker.ROOM_WAIT_PREFIX + "2GB" + " · 못 올림 1번째 · 워커 멈춤 2/3 · 보류 1/3 유지"


# ── 밀 일이 없어진 행과 거듭 말하지 않기 ────────────────────────────────────

@pytest.mark.parametrize("gone", ["off", "row"])
def test_what_nothing_will_push_is_forgotten(far, q, lab, monkeypatch, gone):  # noqa: F811
    """착지와 push 사이에 머지 뒤 push 를 껐거나 요청 행이 지워졌다. 남기면 5분마다 워커를 깨운다."""
    rid, _before = ask(q, lab)
    with monkeypatch.context() as mp:
        landed_then(mp, far.late)
        far.drain()
    permit(lab.root)
    assert owing(q) and merge_worker.unpushed_lanes(q.conn) == ["edge"]
    if gone == "off":
        monkeypatch.setitem(config.MERGE_REPOS["edge"], "push", {**config.MERGE_REPOS["edge"]["push"], "after_merge": False})
    else:
        q.conn.execute("DELETE FROM merge_request WHERE id=?", (rid,))
        q.conn.commit()
    far.drain()
    assert not far.pushed() and not owing(q) and merge_worker.unpushed_lanes(q.conn) == []


def test_a_declaration_that_could_not_be_read_keeps_the_push_owed(far, q, lab, monkeypatch):  # noqa: F811
    """명세를 못 읽은 패스는 「안 민다」를 모른다. 행이 남고, 읽힌 패스가 민다."""
    rid, _before = ask(q, lab)
    with monkeypatch.context() as mp:
        landed_then(mp, far.late)
        far.drain()
    permit(lab.root)
    with monkeypatch.context() as mp:
        mp.setattr(config, "merge_repo", lambda key, *, fresh=False, real=config.merge_repo: None if fresh else real(key))
        far.drain()
    assert not far.pushed() and owing(q) == [f"merge.unpushed.{rid}"]
    far.drain()
    assert far.pushed() == far.tip() and not owing(q)


def test_a_landing_held_back_is_said_once_per_reason(far, q, lab, monkeypatch):  # noqa: F811
    """허가만 묵고 DB 에는 닿는 동안 패스가 거듭 돌아도 한 줄이다. 까닭이 바뀌면 다시 한 줄이다."""
    rid, _before = ask(q, lab)
    with monkeypatch.context() as mp:
        landed_then(mp, far.late)
        far.drain()
    for age in (600, 900, 1200):                       # 나이가 달라져도 같은 까닭이다
        permit(lab.root, age)
        far.drain()
    assert pushes(q) == ["[push 안 함]"] and owing(q)
    permit(lab.root, boot="다른-부팅")
    far.drain()
    far.drain()
    assert pushes(q) == ["[push 안 함]"] * 2
    permit(lab.root)
    far.drain()
    assert far.pushed() == far.tip() and not owing(q)
