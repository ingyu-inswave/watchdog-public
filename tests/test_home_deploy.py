"""집(작업자)에서 착지한 저장소의 배포(이슈 #20676) — 관제소 PC 가 제 체크아웃을 거기까지 당겨 한 패스에 한 번 돌리고, 작업자의 워커는 그동안 다음 행을
안 집는다. git 과 창구의 서버는 진짜이고 배포 명령만 대역이다."""
import contextlib
import fcntl
import json
import os
import sqlite3
import subprocess
import time

import pytest

import deploymark
import farside
import gather
import mainfix
import merge_queue
import merge_worker
import mergehome
import owner
import repohome
import repos
import tracker
import updaterun
from test_far_merge import q, w2, work  # noqa: F401 — 픽스처
from test_far_merge_ref import _sh
from test_farside import commit, git
from test_gather import PC, lab  # noqa: F401 — 픽스처
from test_home_after import After, hooks  # noqa: F401 — 픽스처
from test_merge_worker import conn  # noqa: F401 — 픽스처


class Killed(BaseException):
    """유닛이 죽었다 — 어떤 갈래도 안 받는다."""


class Ship(After):
    """두 PC 의 잠금 자리가 따로다. 유닛은 콘솔의 문 안에서 바로 돌지 않고 `unit` 이 돌린다."""

    def __init__(self, q, lab, mp):  # noqa: F811
        super().__init__(q, lab, mp)
        merge_worker.config.MERGE_REPOS["edge"]["deploy"] = {"cmd": ["bin/x"]}
        os.makedirs(lab.mirror / PC, exist_ok=True)         # 이어진 PC 는 거울이 있다
        self.units, self.deploys, self.rc, self.before = 0, [], [], []
        mp.setattr(merge_queue, "spawn_owed", self.spawn)
        mp.setattr(merge_worker, "run_deploy", self.deploy)
        mp.setattr(mergehome, "_look", self.look)
        mp.setattr(merge_worker, "_notify", lambda row, title, msg, **kw: q.notes.append((title, msg, kw)))

    @contextlib.contextmanager
    def at(self, pc):
        with super().at(pc) as mp:
            mp.setattr(merge_worker, "LOCK_DIR", str(self.lab.root / "locks" / (pc or "hub")))
            yield mp

    def look(self, repo, _pc):
        with self.at(PC):
            return repohome.busy(repo)

    def spawn(self):
        self.units += 1
        return True

    def unit(self, times=9):
        """띄운 유닛들이 다 돈다."""
        said = []
        while self.units and times:
            self.units, times = 0, times - 1
            with self.at(""):
                said += mergehome.pay(deploy=True)
        return said

    def deploy(self, spec):
        assert not owner.worker() and spec["path"] == str(self.lab.hub)
        for do in self.before:
            do()
        self.deploys.append(self.tip(self.lab.hub))
        return self.rc.pop(0) if self.rc else (0, "배포 완료 — 됐다")

    def land(self, *names):
        """한 패스에 다 착지한다 → 요청 번호들."""
        ids = []
        for name in names:
            at = self.lab.root / f"far-{name}"
            git(self.lab.far, "worktree", "add", "-q", "-b", name, str(at), "main")
            commit(at, name, name=name)
            ids.append(self.q.ask(name))
        out = self.drain()
        assert out["merged"] == len(names) and "deploy_error" not in out, (out, [self.q.req(i)["detail"] for i in ids])
        return ids

    def alerts(self):
        return [n for n in self.q.notes if n[0].startswith("배포")]

    def ships(self):
        return [k for k in self.owed() if ".deploy." in k]


@pytest.fixture
def home(q, lab, monkeypatch):  # noqa: F811
    return Ship(q, lab, monkeypatch)


@pytest.fixture
def ours(home, tmp_path, monkeypatch):
    """배포 표식을 적는 관제소 저장소다 → 그 표식을 적는 함수."""
    dst = tmp_path / "deployed"
    dst.mkdir()
    monkeypatch.setattr(mainfix, "REPO_KEY", "edge")
    monkeypatch.setattr(deploymark, "deploy_dir", lambda: str(dst))
    monkeypatch.setattr(mainfix, "settle", lambda *a, **k: None)
    return lambda sha: (dst / "DEPLOYED_FROM").write_text(json.dumps({"sha": sha, "at": "2026-12-26T10:00:00+09:00", "dirty": False}))


# ── 한 번 배포한다 ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("names", [["x"], ["x", "y", "z"]])
def test_the_hub_deploys_a_pass_once_from_its_own_checkout(home, q, names):  # noqa: F811
    home.land(*names)
    assert home.deploys == [] and len(home.ships()) == len(names), "집에서도 콘솔에서도 안 돈다"
    home.unit()
    assert home.deploys == [home.tip()] and not home.owed()
    assert sum(x.startswith("[배포] edge") for x in q.logs()) == len(names) and not home.alerts()
    home.pay()
    assert len(home.deploys) == 1 and not home.units


def test_a_check_only_starts_the_unit(home):
    """5분 점검과 콘솔은 배포를 제 프로세스에서 안 돌린다."""
    home.land("x")
    home.units = 0
    assert any("유닛에 시킨다" in x for x in home.pay()) and home.deploys == [] and home.units == 1
    home.unit()
    assert len(home.deploys) == 1


def test_only_the_unit_entry_deploys(monkeypatch):
    got = []
    monkeypatch.setattr(mergehome, "pay", lambda **kw: got.append(kw) or [])
    monkeypatch.setattr(mergehome, "_others", lambda: True)
    assert merge_worker.main(["--owed"]) == 0 and merge_worker.main(["--tick"]) == 0
    assert got == [{"deploy": True}, {}]


def test_the_hooks_come_after_the_deploy_in_a_new_unit(home, hooks):  # noqa: F811
    home.before.append(lambda: hooks.append("배포"))
    home.land("x")
    home.units = 1
    home.unit(times=1)
    assert hooks[-1] == "배포" and home.units == 1 and home.owed(), "배포한 프로세스는 옛 코드다"
    home.unit()
    assert hooks[-2] == "배포" and hooks[-1][:2] == ("", "session") and not home.owed()


def test_another_deploy_puts_both_off_and_the_hooks_do_not_go_first(home, hooks):  # noqa: F811
    home.land("x")
    with home.at(""):
        lock = merge_worker._try_flock(merge_worker.deploy_lock_path())
    said = home.unit()
    assert any("다른 배포가 돈다" in x for x in said) and any("배포가 먼저다" in x for x in said)
    assert home.deploys == [] and [h[1] for h in hooks] == ["command"] and len(home.owed()) == 2 and not home.alerts()
    lock.close()
    home.pay()
    home.unit()
    assert len(home.deploys) == 1 and hooks[-1][1] == "session" and not home.owed()


def test_a_pass_that_is_still_running_waits_and_a_dead_one_does_not(home, monkeypatch):
    with monkeypatch.context() as mp:
        mp.setattr(mergehome, "ready", lambda *a: None)         # 끝났다는 말을 못 하고 죽었다
        home.land("x")
    with home.at(PC):
        lock = merge_worker.acquire_lock("edge")
    home.units = 1
    assert any("미뤘다" in x for x in home.unit()) and not home.deploys
    lock.close()
    home.units = 1
    home.unit()
    assert len(home.deploys) == 1 and not home.owed()


def test_an_unreachable_home_keeps_the_deploy(home, monkeypatch):
    home.land("x")
    with monkeypatch.context() as mp:
        mp.setattr(gather, "pull", lambda *a, **k: (_ for _ in ()).throw(farside.Away("끊겼다")))
        assert any("미뤘다" in x for x in home.unit()) and home.ships() and not home.alerts()
    home.units = 1
    home.unit()
    assert len(home.deploys) == 1


@pytest.mark.parametrize("fresh", ["deploys", "unreadable"])
def test_a_deploy_declared_after_the_worker_started_is_owed(home, monkeypatch, fresh):
    """워커의 등록 사전은 뜰 때 굳었다. 새로 재는 것은 `origin/<base>` 이고, 못 쟀으면 그 사전의 것으로 적는다."""
    real = merge_worker.config.merge_repo

    def read(key, *, fresh=False, how=fresh):
        spec = real(key, fresh=fresh)
        if how == "deploys" and not fresh:
            spec.pop("deploy")
        return None if how == "unreadable" and fresh and owner.worker() else spec
    with monkeypatch.context() as mp:
        mp.setattr(merge_worker.config, "merge_repo", read)
        with home.at(PC):
            owes = merge_worker._owes(None, {"id": 1, "repo": "edge"})
    assert "merge.owed.deploy.1" in dict(owes)


def test_the_declaration_is_the_pushed_one(lab):  # noqa: F811
    """배포를 처음 선언한 착지는 아직 push 앞이라 안 보인다. 그 배포는 다음 착지부터다."""
    was = commit(lab.hub, "옛 선언", name="repo.toml")
    git(lab.hub, "update-ref", "refs/remotes/origin/main", was)
    commit(lab.hub, "[deploy]", name="repo.toml")
    assert repos.measure(str(lab.hub), "main", "repo.toml")["text"] == "옛 선언"


def test_each_repo_of_a_pass_deploys_under_the_lock(q, monkeypatch, tmp_path):  # noqa: F811
    """받은 락은 첫 저장소가 쓰고 놓는다."""
    free = []

    def deploy(_spec):
        lock = merge_worker._try_flock(merge_worker.deploy_lock_path())
        free.append(bool(lock))
        if lock:
            lock.close()
        return 0, "됐다"
    monkeypatch.setattr(merge_worker.config, "merge_repo", lambda key, *, fresh=False: {"deploy": {"cmd": ["x"]}, "path": str(tmp_path)})
    monkeypatch.setattr(mergehome, "_others", lambda: False)
    monkeypatch.setattr(merge_worker, "run_deploy", deploy)
    row = {"id": 1, "issue_id": q.iid, "branch": "b", "repo": "edge"}
    lock = merge_worker._wait_deploy_lock(fcntl.LOCK_EX, 1)
    merge_worker._deploy_after_drain(q.conn, {"edge": [row], "other": [row]}, {}, lock=lock)
    merge_worker._deploy_after_drain(q.conn, {"edge": [row], "other": [row]}, {})
    assert free == [False] * 4
    merge_worker._try_flock(merge_worker.deploy_lock_path()).close()


# ── 배포 동안 못 집은 것 ────────────────────────────────────────────────────

@pytest.fixture
def woken(home, monkeypatch):
    """워커를 깨운 것마다 `(저장소, PC, 그때 배포 락이 풀려 있었나)`."""
    got = []

    def spawn(repo, pc):
        lock = merge_worker._try_flock(merge_worker.deploy_lock_path())
        got.append((repo, pc, lock is not None))
        if lock:
            lock.close()
        return ""
    monkeypatch.setattr(mergehome, "spawn", spawn)
    return got


def _held_back(home, woken):
    """집의 승인 행 하나 — 배포가 도는 동안 뜬 워커는 그냥 나가 남는다."""
    at = home.lab.root / "far-late"
    git(home.lab.far, "worktree", "add", "-q", "-b", "late", str(at), "main")
    commit(at, "late", name="late")
    home.q.ask("late")
    woken.clear()


@pytest.mark.parametrize("rc", [0, 1, merge_worker.DEPLOY_ROLLED_BACK])
def test_the_homes_are_woken_when_the_hub_s_deploy_ends(home, woken, rc):
    home.land("x")
    home.before.append(lambda: _held_back(home, woken))
    home.rc = [(rc, "끝")]
    home.unit()
    assert woken == [("edge", PC, True)]


def test_nothing_waiting_wakes_nobody_and_the_hub_alone_looks_at_nothing(home, woken, monkeypatch):
    home.land("x")
    woken.clear()
    home.unit()
    assert len(home.deploys) == 1 and woken == []
    monkeypatch.setattr(mergehome, "_others", lambda: False)
    monkeypatch.setattr(tracker, "connect", lambda: pytest.fail("관제소만 있으면 볼 것이 없다"))
    mergehome.wake_after_deploy()


def test_a_wake_that_fails_leaves_the_deploy_as_it_ended(home, woken, monkeypatch):
    home.land("x")

    def broken():
        _held_back(home, woken)
        monkeypatch.setattr(mergehome, "spawn", lambda repo, pc: (_ for _ in ()).throw(RuntimeError("끊겼다")))
    home.before.append(broken)
    said = home.unit()
    assert len(home.deploys) == 1 and not home.ships() and not home.alerts() and "rc=0" in " ".join(said)


def test_the_homes_are_woken_when_the_deploy_is_given_up(home, woken):
    home.land("x")
    for _ in range(mergehome.SHIP_TRIES):
        _die(home)
    _held_back(home, woken)
    home.units = 1
    home.unit()
    assert home.deploys == [] and woken == [("edge", PC, True)]


# ── 못 하는 때 ──────────────────────────────────────────────────────────────

def test_a_console_that_did_not_come_up_leaves_the_workers_where_they_were(home, q, ours, monkeypatch):  # noqa: F811
    """되돌린 배포는 묶음을 안 짓는다(차례는 `test_deploy_worker_code.test_the_order_in_the_script`). 여기서는 다시 안 하고 수리 이슈를 한 번 연다."""
    fixes = []
    monkeypatch.setattr(mainfix, "open_fix", lambda *a, **k: fixes.append(a) or {"issue": 1})
    with home.at(PC):
        was = merge_worker.deploy_stamp()
    home.rc = [(merge_worker.DEPLOY_ROLLED_BACK, "콘솔이 답을 안 한다")]
    home.land("x")
    home.unit()
    home.pay()
    with home.at(PC):
        assert merge_worker.deploy_stamp() == was, "작업자의 워커에 새 코드를 알린 것이 없다"
    assert len(home.deploys) == 1 and len(fixes) == 1 and not home.owed()
    assert [n[0] for n in home.alerts()] == ["배포 되돌림"]


def _dirty(lab):  # noqa: F811
    file = lab.hub / _sh(lab.hub, "ls-files").split()[0]
    was = file.read_text()
    file.write_text("손댄 것")
    return lambda: file.write_text(was)


def _own(lab):  # noqa: F811
    commit(lab.hub, "관제소에서 바로", name="own")
    return lambda: _sh(lab.hub, "reset", "-q", "--hard", "HEAD~1")


def _away(lab):  # noqa: F811
    git(lab.hub, "checkout", "-q", "-b", "딴것")
    return lambda: git(lab.hub, "checkout", "-q", "main")


@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("spoil, word", [(_dirty, "커밋 안 한 것"), (_own, "집에 없는 커밋"), (_away, "에 서 있다")])
def test_a_checkout_that_is_not_the_home_s_is_not_deployed_and_told_once(home, q, lab, hooks, spoil, word, late):  # noqa: F811
    """`late` 는 다리가 먼저 당겨 둔 뒤에 어질러진 것이다."""
    mend = None if late else spoil(lab)
    home.land("x")
    if late:
        with home.at(""):
            gather.pull("edge", PC)
        mend = spoil(lab)
    home.unit()
    home.pay()
    home.unit()
    (title, text, kw), = home.alerts()
    assert home.deploys == [] and home.ships() and title == "배포 실패" and word in text and kw["kind"] == "blocked"
    assert sum("[배포 실패]" in x and word in x for x in q.logs()) == 1
    assert hooks[-1][:2] == ("", "session"), "못 하는 배포가 훅까지 붙들지 않는다"
    mend()
    home.pay()
    home.unit()
    assert home.deploys == [home.tip()] and len(home.alerts()) == 1 and not home.owed()


# ── 집의 착지를 못 받는 때 ──────────────────────────────────────────────────

@pytest.fixture
def later(monkeypatch):
    """시계를 앞으로 민다."""
    real, skew = time.time, [0]
    monkeypatch.setattr(time, "time", lambda: real() + skew[0])

    def go(sec=mergehome.LATE_SEC):
        skew[0] += sec
    return go


def _turns(home, n=3):
    said = []
    for _ in range(n):
        home.pay()
        said += home.unit()
    return said


def _cut(*_a, **_k):
    raise farside.Away("안 닿는다")


@pytest.mark.parametrize("ready", [True, False])
@pytest.mark.parametrize("spoil", [None, _dirty])
def test_a_landing_that_cannot_be_fetched_waits_and_is_said_once(home, q, lab, monkeypatch, later, ready, spoil):  # noqa: F811
    """`ready` 가 거짓이면 집이 착지 바로 뒤에 꺼졌다. 어질러진 체크아웃은 까닭이 달라 따로 말한다."""
    with monkeypatch.context() as mp:
        if not ready:
            mp.setattr(mergehome, "ready", lambda *a: None)
        home.land("x")
    with monkeypatch.context() as mp:
        mp.setattr(gather, "pull", _cut)
        mp.setattr(mergehome, "_look", lambda *a: None)
        assert any("미뤘다" in x for x in _turns(home)) and not home.alerts()
        later()
        _turns(home)
        later(86400)
        _turns(home)
        (title, text, kw), = home.alerts()
        assert title == "배포 실패" and "안 닿는다" in text and kw["kind"] == "blocked" and home.ships()
        assert sum("[배포 실패]" in x for x in q.logs()) == 1
    if spoil:
        mend = spoil(lab)
        _turns(home)
        assert len(home.alerts()) == 2 and "커밋 안 한 것" in home.alerts()[1][1] and not home.deploys
        mend()
    _turns(home)
    assert home.deploys == [home.tip()] and not home.owed() and len(home.alerts()) == (2 if spoil else 1)


def test_what_is_already_here_is_deployed_while_the_home_is_away(home, lab, monkeypatch, later):  # noqa: F811
    home.land("x")
    with home.at(""):
        gather.pull("edge", PC)
    here = home.tip()
    home.land("y")
    monkeypatch.setattr(gather, "pull", _cut)
    _turns(home)
    later()
    _turns(home)
    assert home.deploys == [here] and len(home.ships()) == 1 and len(home.alerts()) == 1


def test_a_home_that_cannot_say_whether_it_runs_is_not_waited_for_forever(home, monkeypatch, later):
    with monkeypatch.context() as mp:
        mp.setattr(mergehome, "ready", lambda *a: None)
        home.land("x")
    monkeypatch.setattr(mergehome, "_look", lambda *a: None)
    _turns(home)
    assert home.deploys == [] and home.ships()
    later()
    _turns(home)
    assert home.deploys == [home.tip()] and not home.owed() and not home.alerts()


def test_an_unknown_home_is_not_taken_for_the_hub(home, lab, monkeypatch, later):  # noqa: F811
    """집을 못 읽었으면 체크아웃을 안 재고 기다린다. 커밋은 와 있고 기준 브랜치는 아직 뒤다."""
    home.land("x")
    with home.at("") as mp:
        mp.setattr(gather, "_home_base", lambda *a: ("", False))
        gather.pull("edge", PC)
    with monkeypatch.context() as mp:
        mp.setattr(mergehome, "where", lambda repo: (_ for _ in ()).throw(farside.Failed("등록 표를 못 읽었다")))
        _turns(home)
        assert home.ships() and not home.alerts() and not home.deploys
        later()
        _turns(home)
        assert len(home.alerts()) == 1 and "등록 표" in home.alerts()[0][1]
    _turns(home)
    assert home.deploys == [home.tip()] and not home.owed()


@pytest.mark.parametrize("more", [0, 1])
def test_a_landing_without_a_name_goes_with_the_home_s_tip(home, q, monkeypatch, more):  # noqa: F811
    """늦은 확인은 줄인 이름을 못 얻으면 `?` 를 적는다(`merge_worker._late_merged`)."""
    rid, = home.land("x")
    q.conn.execute("UPDATE merge_request SET detail='? — 확인 불가 뒤 잼' WHERE id=?", (rid,))
    q.conn.commit()
    if more:
        home.land("y")
    with monkeypatch.context() as mp:
        mp.setattr(gather, "pull", _cut)
        _turns(home, 1)
        assert home.deploys == [], "못 받았으면 집의 끝이 그 착지를 담았는지 모른다"
    _turns(home)
    assert home.deploys == [home.tip()] and not home.owed() and not home.alerts()


def test_a_commit_the_home_no_longer_has_is_let_go(home, q, later):  # noqa: F811
    """집에 닿는데 그 커밋이 없으면 기다려도 안 온다. 뒤의 착지는 그동안에도 배포된다."""
    rid, = home.land("x")
    q.conn.execute("UPDATE merge_request SET detail='deadbeef12 — x' WHERE id=?", (rid,))
    q.conn.commit()
    home.land("y")
    _turns(home)
    assert home.deploys == [home.tip()] and home.ships() == [f"merge.owed.deploy.{rid}"] and not home.alerts()
    later()
    _turns(home)
    (_title, text, _kw), = home.alerts()
    assert "그 커밋이 없다" in text and len(home.deploys) == 1 and not home.owed() and not home.units


def test_a_declaration_that_cannot_be_read_does_not_drop_the_landing(home, monkeypatch):
    home.land("x")
    with monkeypatch.context() as mp:
        mp.setattr(merge_worker.config, "merge_repo", lambda key, *, fresh=False: None)
        _turns(home)
        assert home.ships() and not home.deploys
    _turns(home)
    assert home.deploys == [home.tip()] and not home.owed()


@pytest.mark.parametrize("still", [True, False])
def test_an_old_declaration_read_while_the_home_is_away_drops_nothing(home, monkeypatch, later, still):
    """관제소의 `origin` 이 배포를 더한 push 보다 뒤다. 닿은 뒤에도 배포가 없으면(`still` 이 거짓) 그때 지운다."""
    home.land("x")
    real = merge_worker.config.merge_repo

    def old(key, *, fresh=False):
        return {k: v for k, v in real(key, fresh=fresh).items() if k != "deploy"}
    with monkeypatch.context() as mp:
        mp.setattr(merge_worker.config, "merge_repo", old)
        with monkeypatch.context() as cut:
            cut.setattr(gather, "pull", _cut)
            _turns(home)
            assert home.ships() and not home.alerts()
            later()
            _turns(home)
            assert home.ships() and len(home.alerts()) == 1 and "안 닿는다" in home.alerts()[0][1]
        if not still:
            _turns(home)
            assert not home.owed()
    _turns(home)
    assert home.deploys == ([home.tip()] if still else []) and not home.owed() and len(home.alerts()) == 1


def test_a_ref_that_is_locked_here_is_not_a_commit_the_home_lost(home, lab, later):  # noqa: F811
    """관제소의 산 git 이 그 ref 를 쥐어 못 받았다. 임자 잃은 잠금은 받기가 스스로 치운다."""
    home.land("x")
    held = lab.hub / ".git" / "refs" / "pc" / PC / "heads" / "main.lock"
    os.makedirs(held.parent, exist_ok=True)
    with subprocess.Popen(["git", "hash-object", "--stdin"], cwd=lab.hub, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as git_:
        held.touch()
        _turns(home, 1)
        later()
        os.utime(held, (time.time(),) * 2)              # 프로세스가 뜬 때도 민 시계로 셈한다
        _turns(home, 1)
        assert held.exists() and home.ships() and not home.deploys
        (_title, text, _kw), = home.alerts()
        assert "잠금 파일이 있다" in text
        git_.stdin.close()
    held.unlink()
    _turns(home)
    assert home.deploys == [home.tip()] and not home.owed() and len(home.alerts()) == 1


def test_the_end_of_the_pass_is_heard_after_the_hub_wrote_on_it(home, q, monkeypatch):  # noqa: F811
    real = mergehome.ready
    with monkeypatch.context() as mp:
        mp.setattr(mergehome, "ready", lambda *a: None)
        rid, = home.land("x")
        mp.setattr(mergehome, "_look", lambda *a: None)
        home.pay()
        home.unit()
    with home.at(PC):
        real(q.conn, "edge", [rid], "deploy")
    job = json.loads(tracker.setting_get(q.conn, f"merge.owed.deploy.{rid}"))
    assert job["ready"] is True and job["late"]
    tracker.setting_set(q.conn, f"merge.owed.hooks.{rid}", json.dumps({"repo": "edge", "taken": 1.0}))
    with home.at(PC):
        real(q.conn, "edge", [rid])
    assert "ready" not in json.loads(tracker.setting_get(q.conn, f"merge.owed.hooks.{rid}")), "집어 간 것은 안 건드린다"


# ── 도중에 죽은 때 ──────────────────────────────────────────────────────────

def _die(home, after=lambda: None):
    def die():
        after()
        raise Killed
    home.before[:] = [die]
    home.units = 1
    with pytest.raises(Killed):
        home.unit()
    home.before.clear()


def test_a_unit_that_died_is_picked_up_by_the_next_check(home):
    home.land("x")
    _die(home)
    assert home.deploys == [] and home.ships()
    home.pay()
    home.unit()
    assert len(home.deploys) == 1 and not home.owed() and not home.alerts()


@pytest.mark.parametrize("more", [0, 1])
def test_what_is_already_up_is_written_down_as_done(home, q, lab, ours, more):  # noqa: F811
    """배포는 끝났는데 적기 앞에 죽었다. 그 배포가 더 앞선 커밋이어도 같다."""
    home.land("x")
    _die(home, lambda: ours(home.tip()))
    if more:
        commit(lab.far, "뒤의 것", name="more")
        with home.at(""):
            gather.pull("edge", PC)
        ours(home.tip())
    home.pay()
    assert any("이미 배포돼 있다" in x for x in home.unit()) and home.deploys == [] and not home.owed()
    assert sum(x.startswith("[배포] edge") for x in q.logs()) == 1


def test_the_workers_hear_of_a_deploy_that_died_before_it_said_so(home, ours):
    home.land("x")
    _die(home, lambda: ours(home.tip()))
    with home.at(""):
        was = merge_worker.deploy_stamp()
        home.pay()
    home.unit()
    with home.at(""):
        assert merge_worker.deploy_stamp() != was and not home.owed()


def test_an_older_deploy_does_not_count(home, lab, ours):  # noqa: F811
    ours(home.tip())
    home.land("x")
    home.unit()
    assert len(home.deploys) == 1


def test_a_deploy_that_always_dies_stops_and_is_told(home):
    home.land("x")
    for _ in range(mergehome.SHIP_TRIES):
        _die(home)
    home.units = 1
    home.unit()
    assert home.deploys == [] and not home.owed() and [n[0] for n in home.alerts()] == ["배포 실패"]


def test_a_landing_that_was_never_tried_is_tried(home):
    """배포가 죽는 까닭을 고친 커밋이 이 꼴로 온다 — 앞의 것이 다 쓴 횟수를 물려받지 않는다. 세 번 죽은 것은 그대로 알린다."""
    home.land("x")
    for _ in range(mergehome.SHIP_TRIES):
        _die(home)
    home.land("y")
    home.unit()
    assert home.deploys == [home.tip()] and not home.owed() and len(home.alerts()) == 1


def test_a_newer_landing_that_dies_too_stops_as_well(home, q):  # noqa: F811
    home.land("x")
    for _ in range(mergehome.SHIP_TRIES):
        _die(home)
    home.land("y")
    for _ in range(mergehome.SHIP_TRIES):
        _die(home)
    home.pay()
    home.unit()
    home.pay()
    assert home.deploys == [] and not home.owed() and not home.units
    assert ["다시 해 본다" in n[1] for n in home.alerts()] == [True, False], "이어 간다고 한 말을 그만뒀다는 말이 바로잡는다"
    assert sum("직접: " in x for x in q.logs()) == 2


@pytest.mark.parametrize("names", [["x"], ["x", "y"]])
def test_landings_do_not_put_off_the_word_on_a_deploy_that_always_dies(home, q, names):  # noqa: F811
    """착지마다 배포할 커밋이 바뀌어 한 커밋이 세 번을 못 채운다. 알림은 한 번이고, 뒤에 온 착지는 제 이슈에만 적힌다."""
    home.land(*names)
    _die(home)
    _die(home)
    for i in range(4):
        home.land(f"n{i}")
        _die(home)
        assert not home.alerts() if i == 0 else len(home.alerts()) == 1
        _die(home)
    (title, text, kw), = home.alerts()
    assert title == "배포 실패" and "3번 도중에 죽었다" in text and kw["kind"] == "blocked"
    assert sum("[배포 실패]" in x for x in q.logs()) == len(names) + 4 and len(home.ships()) == len(names) + 4
    home.units = 1
    home.unit()
    assert home.deploys == [home.tip()] and not home.owed() and len(home.alerts()) == 1


def test_a_deploy_that_got_through_clears_the_count(home):
    for name in "xy":
        home.land(name)
        for _ in range(mergehome.SHIP_TRIES - 1):
            _die(home)
        home.units = 1
        home.unit()
        assert home.deploys[-1] == home.tip() and not home.owed() and not home.alerts()


def test_the_hooks_stop_waiting_for_a_deploy_that_always_dies(home, hooks):  # noqa: F811
    """두 번까지는 배포를 기다린다. 사람을 부른 뒤에는 새 착지의 훅도 배포를 한 번 해 본 뒤에 간다."""
    def session():
        return sum(h[1] == "session" for h in hooks)
    home.land("x")
    _die(home)
    _die(home)
    home.pay()
    assert session() == 0
    home.land("y")
    _die(home)
    home.pay()
    assert session() == 0
    _die(home)
    home.pay()
    assert session() == 1 and home.ships() and len(home.alerts()) == 1
    home.land("z")
    home.pay()
    assert session() == 1
    _die(home)
    home.pay()
    assert session() == 2 and len(home.alerts()) == 1


def test_two_units_deploy_once(home):
    inner = []
    home.before.append(lambda: inner.extend(mergehome.pay(deploy=True)))
    home.land("x")
    home.unit()
    assert len(home.deploys) == 1 and any("하는 중이다" in x for x in inner)


def test_the_checkout_stands_still_while_another_deploy_copies_it(home, lab):  # noqa: F811
    was = home.tip(lab.hub)
    home.land("x")
    with home.at(""):
        lock = merge_worker._try_flock(merge_worker.deploy_lock_path())
    home.unit()
    assert home.tip(lab.hub) == was and home.ships() and not home.alerts()
    lock.close()
    home.pay()
    home.unit()
    assert home.deploys == [home.tip()] and not home.owed()


@pytest.mark.parametrize("late", [False, True])
def test_a_deploy_that_starts_in_between_does_not_cost_the_landing(home, lab, monkeypatch, late):  # noqa: F811
    """첫 확인 뒤에 다른 배포가 시작한다. `late` 는 체크아웃을 옮기는 도중이다 — 그때는 락을 이미 쥐어 끼지 못한다."""
    monkeypatch.setattr(mergehome, "SHIP_SEC", 0)
    monkeypatch.setattr(merge_worker, "DEPLOY_LOCK_WAIT_SEC", 0)
    got, real = [], getattr(gather, "follow_base" if late else "pull")

    def barge(*a, **k):
        said = real(*a, **k)
        got.append(merge_worker._try_flock(merge_worker.deploy_lock_path()))
        return said
    home.land("x")
    was = home.tip(lab.hub)
    if late:
        monkeypatch.setattr(gather, "_home_base", lambda *a: ("", False))       # 다리의 받기는 안 옮긴다
    monkeypatch.setattr(gather, "follow_base" if late else "pull", barge)
    home.unit()
    if late:
        assert got == [None] and home.deploys == [home.tip()] and not home.owed()
        return
    assert got[0] and home.deploys == [] and home.ships() and not home.alerts()
    got[0].close()
    monkeypatch.setattr(gather, "pull", real)
    home.pay()
    home.unit()
    assert home.deploys == [home.tip()] != [was] and not home.owed()


def test_the_bridge_leaves_the_checkout_alone_while_a_deploy_copies_it(home, lab, monkeypatch):  # noqa: F811
    commit(lab.far, "새것", name="new")
    was, real, seen = home.tip(lab.hub), gather.follow_base, []
    monkeypatch.setattr(gather, "follow_base", lambda *a: (seen.append(merge_worker._try_flock(merge_worker.deploy_lock_path())), real(*a))[1])
    with home.at(""):
        with merge_worker._try_flock(merge_worker.deploy_lock_path()):
            got = gather.pull("edge", PC)
            assert got["again"] and got["base"] and home.tip(lab.hub) == was and not seen
        assert not gather.pull("edge", PC)["base"] and home.tip(lab.hub) == home.tip()
        assert seen == [None], "옮기는 동안에는 배포가 못 시작한다"
        with merge_worker._try_flock(merge_worker.deploy_lock_path()):
            assert not gather.pull("edge", PC)["base"], "옮길 것이 없으면 배포를 안 기다린다"


# ── 도는 동안의 알림 ────────────────────────────────────────────────────────

def _said(c):
    return tracker.deploy_said(c)


def _write(c, age=0, sha="a" * 40):
    tracker.deploy_say(c, "merge_worker.py:1", int(time.time()), sha)
    c.execute("UPDATE deploy_state SET beat=beat-?", (age,))
    c.commit()


def test_the_deploy_is_announced_while_it_runs(home, q):  # noqa: F811
    seen = []

    def look():
        seen.append(_said(q.conn))
        with home.at(PC):
            seen.append(merge_worker.deploy_running())
    home.before.append(look)
    home.land("x")
    home.unit()
    assert seen[0]["sha"] == home.tip() and seen[1] is True and _said(q.conn) is None


@pytest.mark.parametrize("age, picks", [(0, False), (-3, False), (merge_worker.DEPLOY_STALE_SEC + 5, True), (-merge_worker.DEPLOY_STALE_SEC - 5, True)])
def test_a_worker_takes_no_row_during_a_deploy(home, q, lab, monkeypatch, age, picks):  # noqa: F811
    """맥박이 묵은 것은 배포하던 것이 죽은 것이다. 시계가 뒤로 가면 나이가 음수다 — 산 배포는 다음 맥박이 고친다."""
    monkeypatch.setattr(merge_worker, "DEPLOY_LOCK_WAIT_SEC", 0)
    work(lab, "x")
    rid = q.ask("x")
    _write(q.conn, age)
    out = home.drain()
    assert (out["merged"], out.get("redeployed")) == ((1, None) if picks else (0, rid))
    assert q.req(rid)["state"] == ("merged" if picks else "approved")
    with home.at(PC):
        monkeypatch.setattr(merge_worker, "drain", lambda **k: "돌았다")
        monkeypatch.setattr(merge_worker, "_known_repo", lambda repo: True)
        said = []
        monkeypatch.setattr("builtins.print", lambda *a, **k: said.append(str(a[0])))
        assert merge_worker.main(["--drain", "--repo", "edge"]) == 0
    assert ("돌았다" in said) is picks


def test_a_worker_that_cannot_read_it_does_not_know_and_takes_nothing(home, q, lab, monkeypatch):  # noqa: F811
    monkeypatch.setattr(merge_worker, "DEPLOY_LOCK_WAIT_SEC", 0)
    work(lab, "x")
    rid = q.ask("x")
    monkeypatch.setattr(tracker, "deploy_said", lambda c: (_ for _ in ()).throw(sqlite3.OperationalError("문이 닫혔다")))
    with home.at(PC):
        assert merge_worker.deploy_running() is None
    assert home.drain().get("redeployed") == rid and q.req(rid)["state"] == "approved"


def test_the_beat_goes_on_and_only_its_own_row_is_taken_down(home, q, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(merge_worker, "DEPLOY_BEAT_SEC", 0.02)
    monkeypatch.setattr(mergehome, "_others", lambda: True)
    monkeypatch.setattr(merge_worker, "LOCK_DIR", str(tmp_path / "l"))
    held = updaterun.take_lock()
    q.conn.execute("UPDATE deploy_state SET beat=beat-1000")
    q.conn.commit()
    end = time.monotonic() + 10
    while _said(q.conn)["age"] > 500 and time.monotonic() < end:
        time.sleep(0.02)
    assert _said(q.conn)["age"] < 500 and updaterun.take_lock() is None, "못 쥔 쪽은 행을 안 건드린다"
    held.close()
    assert _said(q.conn) is None and not merge_worker.deploy_running()
    held = updaterun.take_lock()
    tracker.deploy_say(q.conn, "딴것:2", 1)
    held.over.set()
    held.beat.join()
    tracker.deploy_say(q.conn, "딴것:2", 1)
    held.close()
    assert _said(q.conn)["unit"] == "딴것:2"


def test_one_pc_tells_nobody(conn, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(mergehome, "_others", lambda: False)
    monkeypatch.setattr(merge_worker, "LOCK_DIR", str(tmp_path / "l"))
    monkeypatch.setattr(tracker, "deploy_say", lambda *a: pytest.fail("한 PC 다"))
    monkeypatch.setattr(tracker, "deploy_said", lambda *a: pytest.fail("한 PC 다"))
    held = updaterun.take_lock()
    assert merge_worker.deploy_running() is True and os.path.exists(merge_worker.deploy_lock_path())
    held.close()
    assert merge_worker.deploy_running() is False


def test_a_row_that_cannot_be_written_does_not_stop_the_deploy(home, monkeypatch, capsys):
    monkeypatch.setattr(tracker, "deploy_say", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    home.land("x")
    home.unit()
    assert len(home.deploys) == 1 and "배포 알림을 못 적었다" in capsys.readouterr().err
