"""머지 워커가 저장소의 집에서 도나(이슈 #20676) — 띄우기, 막이, 도는 중인가, 직접 push 와 받기.

한 프로세스가 두 PC 를 번갈아 맡는다. `site.at(PC)` 안에서는 작업자이고, 부탁은 `errand` 의 진짜 표를 지나 거기서 돈다. git 은 진짜다."""
import contextlib
import json
import os
import re
import sqlite3
import subprocess

import pytest

import cache
import config
import errand
import farside
import fetchstate
import linestate
import merge_queue
import merge_worker
import mergehome
import owner
import repos
import sessguard
import tracker
import work
from test_farside import commit, git
from test_merge_worker import conn  # noqa: F401 — 픽스처
from test_repohome import PC, _far_lock, far_home, lab, site as houses  # noqa: F401 — 픽스처

SPAWN, GIT = merge_queue.spawn_worker, merge_queue._git         # conftest 가 시험마다 대역으로 바꾼다
STOPPED = f"{PC} 이 닿지 않아 머지가 섰다"


class Site:
    def __init__(self, conn, tmp_path, monkeypatch):  # noqa: F811
        self.conn, self.mp, self.pc = conn, monkeypatch, ""
        self.up, self.lost, self.asked, self.spawned = True, "", [], []
        self.origin, self.top, self.far = tmp_path / "origin.git", tmp_path / "hub", tmp_path / "far"
        git(tmp_path, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(tmp_path, "init", "-q", "-b", "main", str(self.top))
        commit(self.top, "첫")
        git(self.top, "remote", "add", "origin", str(self.origin))
        subprocess.run(["git", "-C", str(self.top), "push", "-q", "origin", "main"], check=True)
        git(tmp_path, "clone", "-q", str(self.origin), str(self.far))
        for key in ("edge", "claude"):
            conn.execute("INSERT OR REPLACE INTO repo(key, base, enabled, created, updated) VALUES (?, 'main', 1, '', '')", (key,))
        for i, (name, ssh) in enumerate((("hub1", "local"), (PC, "me@w1"), ("w2", "me@w2"))):
            conn.execute("INSERT INTO pc(name, ssh, jobs, rank, created, updated) VALUES (?,?,'session',?,'','')", (name, ssh, i))
        conn.commit()
        monkeypatch.setattr(merge_queue, "_git", GIT)
        monkeypatch.setattr(config, "MERGE_REPOS", {k: dict(v) for k, v in config.MERGE_REPOS.items()})
        config.MERGE_REPOS["edge"].update(path=str(self.top), base="main")
        self.slim = ""
        monkeypatch.setattr(config, "_registry_rows",
                            lambda: [({"key": "edge", "base": "main", "enabled": 1, "home": self.slim}, {"local_path": str(self.far)})])

    def live(self, home):
        """등록 표, 이 프로세스가 든 사본, 작업자의 작은 사본이 다 `home` 이다."""
        repos.set_home(self.conn, "edge", home)
        config.MERGE_REPOS["edge"]["home"] = home
        self.slim = home

    @contextlib.contextmanager
    def at(self, pc):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(owner, "pc_name", lambda: pc)
            mp.setattr(owner, "worker", lambda: bool(pc))
            yield mp

    def call(self, pc, name, args, **_kw):
        """부탁의 길 — 값은 JSON 으로 가고, 몸통은 DB 를 못 연다."""
        self.asked.append((pc, name, args))
        if not self.up:
            raise errand.Refused("away", f"{pc}: 이어지지 않았다")
        if self.lost:
            raise errand.Unsure(name, 1, f"{pc}: {self.lost}")

        def no_db(*_a, **_k):
            raise AssertionError("부탁의 몸통이 DB 를 열었다")
        row = errand.TABLE[name]
        with self.at(pc) as mp:
            mp.setattr(sqlite3, "connect", no_db)
            mp.setattr(tracker, "connect", no_db)
            state, got = errand._outcome(row, row.check(json.loads(json.dumps(args))))
        if state == "done":
            return json.loads(json.dumps(got))
        if got["code"] == "unsure":
            raise errand.Unsure(name, 1, got["reason"])
        raise errand.Refused(got["code"], f"{pc}: {got['reason']}")

    def req(self, repo="edge", branch="b1"):
        iid = tracker.create(self.conn, "일", size="M")
        rid = tracker.merge_req_create(self.conn, iid, branch, "초록", repo=repo)
        tracker.merge_req_mark(self.conn, rid, "approved", "자동 처리 대기")
        return rid

    def state(self, rid):
        return tracker.merge_req(self.conn, rid)["state"]


@pytest.fixture
def s(conn, tmp_path, monkeypatch):  # noqa: F811
    site = Site(conn, tmp_path, monkeypatch)
    monkeypatch.setattr(errand, "call", site.call)
    monkeypatch.setattr(merge_queue, "spawn_worker", SPAWN)
    monkeypatch.setattr(merge_queue, "spawn_here", lambda repo: site.spawned.append((owner.pc_name(), repo)) or True)
    monkeypatch.setattr(sessguard, "away_why", lambda pc: "" if site.up else f"{pc} 에 닿지 않는다")
    monkeypatch.setattr(merge_worker, "LOCK_DIR", str(tmp_path / "locks"))
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "locks" / "merge-worker.lock"))
    return site


# ── 띄우기 ──────────────────────────────────────────────────────────────────

def test_the_worker_starts_at_the_home(s):
    assert merge_queue.spawn_worker("edge") and s.spawned == [("", "edge")] and not s.asked
    s.live(PC)
    assert merge_queue.spawn_worker("edge") and s.spawned[1:] == [(PC, "edge")] and s.asked == [(PC, "merge_spawn", {"repo": "edge"})]
    assert merge_queue.spawn_worker("claude") and s.spawned[2:] == [("", "claude")], "다른 저장소는 전과 같다"
    with s.at(PC):
        assert merge_worker._respawn("edge") and s.spawned[3:] == [(PC, "edge")] and len(s.asked) == 1, "집의 워커는 제 자리에서 다시 띄운다"


def test_a_home_that_has_not_heard_yet_does_not_start(s, capsys):
    s.live(PC)
    s.slim = ""
    assert not merge_queue.spawn_worker("edge") and not s.spawned and "아직 못 들었다" in capsys.readouterr().err


def test_a_worker_pc_does_not_start_what_lives_elsewhere(s, capsys):
    s.live("w2")
    with s.at(PC):
        assert not merge_queue.spawn_worker("claude") and "관제소 PC 에서 돈다" in capsys.readouterr().err
    with s.at(""):
        s.mp.setattr(owner, "worker", lambda: True)                 # 제 이름을 아직 못 받은 작업자
        assert not merge_queue.spawn_worker("claude")
    assert not s.spawned


@pytest.mark.parametrize("ok", [True, False])
def test_the_body_tells_whether_the_unit_started(s, monkeypatch, ok):
    s.live(PC)
    monkeypatch.setattr(merge_queue, "spawn_here", lambda repo: ok)
    assert merge_queue.spawn_worker("edge") is ok


def test_an_answer_that_never_came_is_not_a_start(s, capsys):
    s.live(PC)
    s.lost = "끊겼다"
    assert merge_queue.spawn_worker("edge") is False and "떴는지 모른다" in capsys.readouterr().err


def test_an_unreachable_home_stops_only_its_own_repo_and_the_tick_starts_it_again(s, monkeypatch):
    s.live(PC)
    mine, other = s.req(), s.req("claude")
    monkeypatch.setattr(merge_worker, "run_local", lambda *a, **k: pytest.fail("집이 아닌 PC 가 머지했다"))
    s.up = False
    assert merge_worker._tick_lanes(["edge", "claude"]) == {
        "edge": {"merged": 0, "failed": 0, "held": 0, "raced": 0, "stopped": False, "skipped": f"이 저장소의 머지는 {PC} 에서 돈다"}, "claude": "띄움"}
    assert s.spawned == [("", "claude")] and s.state(mine) == s.state(other) == "approved"
    s.up = True
    assert merge_worker._tick_lanes(["edge"]) == {"edge": "띄움"} and s.spawned[1:] == [(PC, "edge")]


# ── 막이 ────────────────────────────────────────────────────────────────────

def _merges(s):
    done = []

    def run(row, prev_detail=None):
        done.append((owner.pc_name(), row["repo"]))
        tracker.merge_req_mark(s.conn, row["id"], "merged", "")
        return True, "됐다", "ok"
    s.mp.setattr(merge_worker, "run_local", run)
    for name in ("_deploy_after_drain", "_push_after_drain", "_hooks_after_drain", "_fire_detached_hooks", "_fix_after_deploy"):
        s.mp.setattr(merge_worker, name, lambda *a, **k: None)
    return done


def test_every_drain_and_the_single_run_stay_out_of_a_repo_that_lives_elsewhere(s):
    done = _merges(s)
    s.live(PC)
    mine, other = s.req(), s.req("claude")
    assert merge_queue.run(mine) == (False, f"이 저장소의 머지는 {PC} 에서 돈다")
    out = merge_worker.drain()
    assert PC in out["edge"]["skipped"] and out["claude"]["merged"] == 1 and done == [("", "claude")]
    third = s.req("claude", "b2")
    with s.at(PC):
        out = merge_worker.drain()
    assert out["edge"]["merged"] == 1 and "관제소 PC 에서 돈다" in out["claude"]["skipped"] and done[1:] == [(PC, "edge")]
    assert [s.state(r) for r in (mine, other, third)] == ["merged", "merged", "approved"]
    for key in ("edge", "claude"):
        merge_worker.acquire_lock(key).close()          # 물러난 뒤에 남은 잠금이 없다


def test_a_worker_that_was_starting_while_the_home_moved_reads_it_again_under_the_lock(s, monkeypatch):
    """이 프로세스의 등록 사전은 뜰 때 읽은 것이라 아직 관제소가 집이다."""
    done, rid = _merges(s), s.req()
    monkeypatch.setattr(mergehome.mirror, "pcs", lambda: [PC])
    grab = merge_worker.acquire_lock

    def moved(repo):
        repos.set_home(s.conn, "edge", PC)              # 잠금을 기다리는 사이가 아니라 잡기 바로 앞까지 바뀔 수 있다
        return grab(repo)
    monkeypatch.setattr(merge_worker, "acquire_lock", moved)
    assert PC in merge_worker.drain(repo="edge")["skipped"] and not done and s.state(rid) == "approved"


def test_a_new_home_waits_until_its_own_list_says_so(s):
    done, rid = _merges(s), s.req()
    repos.set_home(s.conn, "edge", PC)
    with s.at(PC):
        assert "아직 옛 집을 안다" in merge_worker.drain(repo="edge")["skipped"]
        assert not done and s.state(rid) == "approved"
        s.mp.setattr(config, "repos_reload", lambda: s.live(PC))          # 그새 닿았다
        assert merge_worker.drain(repo="edge")["merged"] == 1


def test_an_unreadable_home_merges_nothing(s, monkeypatch):
    done, rid = _merges(s), s.req()
    s.live(PC)

    real = tracker.connect

    class Broken:                                       # 집을 읽는 물음만 진다
        def __init__(self, c):
            self.c = c

        def execute(self, sql, *a):
            if sql.startswith("SELECT home FROM repo"):
                raise sqlite3.OperationalError("잠겼다")
            return self.c.execute(sql, *a)

        def __getattr__(self, name):
            return getattr(self.c, name)
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: Broken(real(*a, **k)))
    assert "잠겼다" in merge_worker.drain(repo="edge")["error"] and not done and s.state(rid) == "approved"


# ── 도는 중인가 ─────────────────────────────────────────────────────────────

def test_the_queue_says_what_the_home_said_and_does_not_wait(s, monkeypatch, tmp_path):
    s.live(PC)
    said, late = {"busy": True}, []
    monkeypatch.setattr(farside, "ask", lambda pc, do, args, timeout: ({"ok": True, **said}, b""))
    monkeypatch.setattr(cache, "_refresh_async", lambda name, fetch, lag=0: late.append((name, fetch)))
    monkeypatch.setattr(merge_queue, "_worker_argvs", lambda: iter(()))
    (tmp_path / "proc").mkdir()
    monkeypatch.setenv("WATCHDOG_PROC_ROOT", str(tmp_path / "proc"))
    assert merge_queue.worker_alive("edge") is None, "아직 못 들었으면 모르는 것이다"
    assert merge_queue.worker_lanes() == set() and merge_queue.worker_alive("claude") is False

    def hear():
        name, fetch = late[-1]
        cache.save(name, fetch())
    hear()
    assert merge_queue.worker_alive("edge") is True and merge_queue.worker_lanes() == {"edge"}
    said["busy"] = None
    hear()
    assert merge_queue.worker_alive("edge") is None and merge_queue.worker_lanes() == set()
    said["busy"] = False
    hear()
    assert merge_queue.worker_alive("edge") is False
    monkeypatch.setattr(mergehome, "OLD_SEC", 0)
    assert merge_queue.worker_alive("edge") is None, "묵은 답은 「안 돈다」가 아니다"
    monkeypatch.setattr(farside, "ask", lambda *a, **k: (_ for _ in ()).throw(farside.Away("끊겼다")))
    assert mergehome._look("edge", PC) is None


def test_the_window_of_the_home_answers_for_its_lock(houses):  # noqa: F811
    assert mergehome._look("edge", PC) is False
    with _far_lock(houses):
        assert mergehome._look("edge", PC) is True


def test_an_unreachable_home_is_said_on_the_queue(s, monkeypatch):
    s.live(PC)
    rid = s.req()
    s.up = False
    row = tracker.merge_req(s.conn, rid)
    alive = merge_queue.worker_alive("edge")
    assert alive == STOPPED
    assert merge_queue.wait_reason(row, [row], "", alive) == (f"다음 차례 · {STOPPED}", True)
    assert merge_queue.wait_reason(row, [row], "정지", alive)[0].startswith("EdgeSquare" if "EdgeSquare" in merge_queue._repo_label("edge") else
                                                                         merge_queue._repo_label("edge")), "정지가 먼저다"
    monkeypatch.setattr(merge_queue, "push_pending_peek", lambda repo=None: (0, ""))
    assert STOPPED in re.sub(r"<[^>]+>", "", merge_queue.render_page("T"))
    code, html, _loc = merge_queue.handle_kick(rid, {})
    assert code == 200 and STOPPED in html and "저절로 돈다" in html and "systemd" not in html


def test_a_request_is_told_that_the_home_is_away(s):
    s.live(PC)
    s.up = False
    git(s.top, "branch", "b7")
    iid = tracker.create(s.conn, "일", size="M")
    tracker.setting_set(s.conn, "merge.auto", "1")
    code, text = merge_queue.handle_request_api(iid, "b7", "초록", repo="edge")
    assert code == 200 and STOPPED in text and "곧 처리한다" not in text


# ── 직접 push 와 받기 ───────────────────────────────────────────────────────

def test_the_push_and_the_count_are_of_the_home(s):
    s.live(PC)
    commit(s.top, "관제소에만", name="hub")
    one = commit(s.far, "집에서", name="far")
    assert merge_queue.push_pending("edge") == (1, "") and fetchstate.state("edge")["state"] == "ok"
    ok, text = merge_queue.push_direct("edge")
    assert ok is True and "main" in text
    assert git(s.origin, "rev-parse", "main").stdout.strip() == one
    assert merge_queue.push_pending("edge") == (0, "")
    assert [a[1] for a in s.asked] == ["git_fetch", "git_push", "git_fetch"]


def test_a_refused_push_brings_what_git_said(s, tmp_path):
    s.live(PC)
    git(tmp_path, "clone", "-q", str(s.origin), str(tmp_path / "third"))
    commit(tmp_path / "third", "남의 것")
    subprocess.run(["git", "-C", str(tmp_path / "third"), "push", "-q", "origin", "main"], check=True)
    commit(s.far, "집에서")
    ok, text = merge_queue.push_direct("edge")
    assert ok is False and "failed to push" in text


def test_a_push_nobody_answered_for_is_unknown_and_not_repeated(s, monkeypatch):
    s.live(PC)
    s.lost = "끊겼다"
    said = []
    monkeypatch.setattr(merge_queue.notify, "emit", lambda kind, title, **kw: said.append((kind, title)))
    code, html, _loc = merge_queue._handle_push_direct("T", "edge", {"confirm": ["1"]}, 1)
    assert code == 200 and "됐는지 모른다" in html and "push 실패" not in html
    assert said[0][0] == "merge_fail" and "됐는지 모른다" in said[0][1] and len(s.asked) == 1
    s.lost, s.up = "", False
    assert merge_queue.push_direct("edge") == (False, STOPPED)
    assert merge_queue.push_pending("edge") == (None, f"fetch 실패: {STOPPED}")


def test_the_count_is_taken_again_as_soon_as_the_home_is_back(s):
    """끊긴 동안 센 「fetch 실패」를 이어진 뒤에도 60초 들고 있지 않는다."""
    s.live(PC)
    s.up = False
    assert merge_queue.push_pending_cached("edge") == (None, f"fetch 실패: {STOPPED}")
    s.up = True
    assert merge_queue.push_pending_cached("edge") == (0, "")
    assert merge_queue.push_pending_peek("edge") == (0, "")


# ── 한 PC ───────────────────────────────────────────────────────────────────

def _one_pc(s):
    """한 PC 에서 도는 것 → 그동안의 SQL, 명령, git."""
    did = []
    s.conn.commit()
    link = tracker.connect

    def traced(*a, **k):
        c = link(*a, **k)
        c.set_trace_callback(did.append)
        return c
    git_was = merge_queue._git
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(tracker, "connect", traced)
        mp.setattr(merge_queue, "_git", lambda path, *a, **k: did.append(("git", path, *a, k)) or git_was(path, *a, **k))
        mp.setattr(merge_queue.claude_run, "systemd_user_ok", lambda: True)
        real = subprocess.run
        mp.setattr(merge_queue.subprocess, "run", lambda argv, **k: did.append(tuple(argv)) or (
            real(argv, **k) if argv[0] != "systemd-run" else subprocess.CompletedProcess(argv, 0, "", "")))
        mp.setattr(merge_queue, "spawn_here", HERE)
        for sub in ("home", "rows", "pull"):
            mp.setattr(mergehome.gather, sub, lambda *a, **k: pytest.fail("모음에 물었다"))
        got = [merge_queue.spawn_worker("edge"), merge_worker.drain(repo="edge"), merge_queue.push_pending("edge"), merge_queue.push_direct("edge"),
               merge_queue.worker_alive("edge"), merge_queue.worker_lanes()]
    return got, [re.sub(r"\d{4}-\d\d-\d\d[T ][\d:.]+", "때", str(x)) for x in did]


HERE = merge_queue.spawn_here


@pytest.fixture
def no_env(monkeypatch):
    """띄우는 명령은 환경변수의 값을 싣는다 — 진 시험의 글에 비밀값이 찍히지 않게 비운다."""
    for k in [k for k in os.environ if k.startswith(("OPS_SVC_", "JIRA_"))]:
        monkeypatch.delenv(k)


def test_one_pc_does_exactly_what_it_did(s, monkeypatch, no_env):
    _one_pc(s)                                          # 처음 한 번만 하는 일을 뺀다
    got = _one_pc(s)
    assert not s.asked and any("systemd-run" in x and "'--drain', '--repo', 'edge'" in x for x in got[1])
    assert not any("SELECT home FROM repo" in x for x in got[1])
    monkeypatch.setattr(mergehome, "where", lambda repo: None)
    monkeypatch.setattr(mergehome, "not_here", lambda *a, **k: "")
    monkeypatch.setattr(mergehome, "running", lambda repo: ...)
    monkeypatch.setattr(mergehome, "lanes", set)
    assert _one_pc(s) == got


def test_the_command_that_starts_a_worker_is_the_same_at_both(s, monkeypatch, no_env):
    ran = []
    monkeypatch.setattr(merge_queue, "spawn_here", HERE)
    monkeypatch.setattr(merge_queue.claude_run, "systemd_user_ok", lambda: True)
    monkeypatch.setattr(merge_queue.subprocess, "run", lambda argv, **k: ran.append(argv) or subprocess.CompletedProcess(argv, 0, "", ""))
    assert merge_queue.spawn_worker("edge")
    s.live(PC)
    assert merge_queue.spawn_worker("edge") and ran[0] == ran[1] and ran[0][-3:] == ["--drain", "--repo", "edge"]
    assert os.path.basename(ran[0][-4]) == "merge_worker.py"


# ── 확인 불가를 사람이 푼다 ─────────────────────────────────────────────────

def _uncertain(s, monkeypatch, landed):
    """집에서 머지하던 워커가 죽었다 — 관제소의 사본은 브랜치만 있고 기준 브랜치는 옛것이다."""
    s.live(PC)
    git(s.far, "checkout", "-q", "-b", "b1")
    commit(s.far, "일", name="x")
    git(s.far, "checkout", "-q", "main")
    git(s.top, "fetch", "-q", str(s.far), "b1:refs/heads/b1")
    git(s.far, "update-ref", "refs/pc/hub1/heads/b1", "b1")           # 집의 워커가 머지하려고 받아 둔 것
    if landed:
        git(s.far, "-c", "user.name=a", "-c", "user.email=a@b", "merge", "-q", "--no-ff", "-m", "m", "b1")
    rid, now = s.req(), tracker._now()
    tracker.merge_req_mark(s.conn, rid, "running", "")
    s.conn.execute("INSERT INTO work(kind,state,payload,executor_id,created,updated) VALUES('merge_local','uncertain',?,?,?,?)",
                   (json.dumps({"request": rid, "repo": "edge", "base": "main", "branch": "b1"}), work.LOCAL_EXECUTOR, now, now))
    s.conn.commit()
    monkeypatch.setattr(merge_worker, "_notify", lambda *a, **k: None)
    return rid


def _settle_at_home(s):
    with s.at(PC) as mp:
        config.MERGE_REPOS["edge"]["path"] = str(s.far)
        mp.setattr(merge_worker, "_pc_kw", lambda row: {})
        try:
            return merge_worker.settle_uncertain(s.conn, "edge")
        finally:
            config.MERGE_REPOS["edge"]["path"] = str(s.top)


def test_the_button_does_not_measure_the_hubs_copy_of_a_repo_that_lives_elsewhere(s, monkeypatch):
    rid = _uncertain(s, monkeypatch, landed=True)
    code, html, _loc = merge_queue.handle_uncertain_clear(rid, {})
    assert code == 200 and f"집({PC})에서 다시 잰다" in html and s.state(rid) == "running"
    assert s.spawned == [(PC, "edge")]
    assert _settle_at_home(s)["merged"] == 1 and s.state(rid) == "merged"


def test_what_the_home_cannot_measure_either_is_still_released_by_the_person(s, monkeypatch):
    rid = _uncertain(s, monkeypatch, landed=False)
    (s.far / ".git" / "MERGE_HEAD").write_text(subprocess.run(["git", "-C", str(s.far), "rev-parse", "b1"], capture_output=True,
                                                              text=True, check=True).stdout)
    assert _settle_at_home(s)["blocked"] and s.state(rid) == "running", "누르기 전에는 안 푼다"
    ok, msg = merge_worker.clear_uncertain(s.conn, rid)
    assert ok is None and PC in msg and s.state(rid) == "running"
    assert not _settle_at_home(s)["blocked"] and s.state(rid) == "failed"
    assert not work.open_rows(s.conn, "merge_local")
    assert any(x["text"].startswith("[확인 불가 풀기]") for x in tracker.logs(s.conn, tracker.merge_req(s.conn, rid)["issue_id"]))


def _payload(s):
    return work.open_rows(s.conn, "merge_local")[0]["payload"]


def _unfinished(s):
    head = subprocess.run(["git", "-C", str(s.far), "rev-parse", "b1"], capture_output=True, text=True, check=True).stdout
    (s.far / ".git" / "MERGE_HEAD").write_text(head)


def test_nothing_is_written_while_the_home_is_away(s, monkeypatch):
    """끊긴 때 누른 것이 남아 이어지자마자 착지한 머지를 실패로 풀면 안 된다."""
    rid = _uncertain(s, monkeypatch, landed=True)
    _unfinished(s)
    s.up = False
    code, html, _loc = merge_queue.handle_uncertain_clear(rid, {})
    assert code == 200 and STOPPED in html and "닿아야" in html
    assert not s.spawned and "release" not in _payload(s)
    s.up = True
    assert _settle_at_home(s)["blocked"] and s.state(rid) == "running"


def test_a_press_is_dropped_when_the_request_is_not_what_it_was(s, monkeypatch):
    rid = _uncertain(s, monkeypatch, landed=False)
    _unfinished(s)
    assert merge_worker.clear_uncertain(s.conn, rid)[0] is None
    tracker.merge_req_mark(s.conn, rid, "running", "그새 바뀌었다")
    assert _settle_at_home(s)["blocked"] and s.state(rid) == "running"
    assert "release" not in _payload(s)


def test_a_landed_merge_is_never_released_as_failed(s, monkeypatch):
    rid = _uncertain(s, monkeypatch, landed=True)
    _unfinished(s)
    assert merge_worker.clear_uncertain(s.conn, rid)[0] is None
    got = _settle_at_home(s)["blocked"]
    assert "merge --quit" in got["edge"] and s.state(rid) == "running"
    (s.far / ".git" / "MERGE_HEAD").unlink()
    assert _settle_at_home(s)["merged"] == 1 and s.state(rid) == "merged"


def _heard_by_person(monkeypatch):
    """알림 가운데 누름을 버리거나 미룬 것 — (본문, dedup)."""
    said = []
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, message, **k: said.append((message, k.get("dedup", "")))
                        if title == "확인 불가 안 풀었다" else None)
    return said


@pytest.mark.parametrize("landed,word", [(False, "그새 바뀌어"), (True, "merge --quit")])
def test_the_person_hears_why_the_press_was_dropped(s, monkeypatch, landed, word):
    rid = _uncertain(s, monkeypatch, landed=landed)
    _unfinished(s)
    said = _heard_by_person(monkeypatch)
    monkeypatch.setattr(tracker, "_now", lambda: "2026-01-01T00:00:00+00:00")
    assert merge_worker.clear_uncertain(s.conn, rid)[0] is None
    if not landed:
        tracker.merge_req_mark(s.conn, rid, "running", "그새 바뀌었다")
    assert _settle_at_home(s)["blocked"] and "release" not in _payload(s)
    assert _settle_at_home(s)["blocked"] and len(said) == 1 and word in said[0][0], "누름 하나에 한 번"
    monkeypatch.setattr(tracker, "_now", lambda: "2026-01-01T00:01:00+00:00")
    assert merge_worker.clear_uncertain(s.conn, rid)[0] is None
    if not landed:
        tracker.merge_req_mark(s.conn, rid, "running", "또 바뀌었다")
    _settle_at_home(s)
    assert len(said) == 2 and said[0][1] != said[1][1], "다시 누르면 다시 듣는다"


def test_a_merge_the_home_cannot_look_at_is_not_released_as_failed(s, monkeypatch):
    """집에서 등록이 막히면 착지했는지 못 잰다 — 누름을 남기고, 등록이 고쳐지면 그때 잰다."""
    rid = _uncertain(s, monkeypatch, landed=True)
    _unfinished(s)
    said = _heard_by_person(monkeypatch)
    assert merge_worker.clear_uncertain(s.conn, rid)[0] is None
    with monkeypatch.context() as mp:
        mp.setattr(config, "merge_repo", lambda *a, **k: None)
        got = _settle_at_home(s)["blocked"]["edge"]
    assert s.state(rid) == "running" and "release" in _payload(s) and "등록" in got and len(said) == 1
    (s.far / ".git" / "MERGE_HEAD").unlink()
    assert _settle_at_home(s)["merged"] == 1 and s.state(rid) == "merged"


def test_a_home_that_may_no_longer_merge_still_measures_and_releases(s, monkeypatch):
    rid = _uncertain(s, monkeypatch, landed=False)
    _unfinished(s)
    config.MERGE_REPOS["edge"]["deploy"] = ["true"]
    done, waiting = _merges(s), s.req(branch="b2")
    assert merge_queue.handle_uncertain_clear(rid, {})[0] == 200 and s.spawned == [(PC, "edge")]
    with s.at(PC) as mp:
        config.MERGE_REPOS["edge"]["path"] = str(s.far)
        mp.setattr(merge_worker, "_pc_kw", lambda row: {})
        got = merge_worker.drain(repo="edge")
    assert s.state(rid) == "failed" and not work.open_rows(s.conn, "merge_local")
    assert "작업자 PC 에서 머지하지 않는다" in got["skipped"] and not done and s.state(waiting) == "approved"


def test_a_repo_missing_from_this_process_is_not_taken_for_one_that_lives_here(s, monkeypatch):
    """등록 사전에 없고 거울도 없다 — 그래도 DB 의 집을 본다."""
    repos.set_home(s.conn, "edge", PC)
    monkeypatch.delitem(config.MERGE_REPOS, "edge")
    monkeypatch.setattr(mergehome.mirror, "pcs", lambda: [])
    assert PC in mergehome.not_here("edge", s.conn)


def test_a_repo_that_grew_a_deploy_after_it_moved_is_not_merged_at_the_worker(s, monkeypatch):
    done, rid = _merges(s), s.req()
    s.live(PC)
    config.MERGE_REPOS["edge"]["deploy"] = ["true"]
    assert "작업자 PC 에서 머지하지 않는다" in merge_queue.worker_alive("edge")
    with s.at(PC):
        assert "작업자 PC 에서 머지하지 않는다" in merge_worker.drain(repo="edge")["skipped"]
    assert not done and s.state(rid) == "approved"


def test_a_home_nobody_could_ask_is_neither_working_nor_idle(s, monkeypatch):
    s.live(PC)
    monkeypatch.setattr(mergehome, "running", lambda repo: None)
    assert mergehome.unsure() == {"edge"} and not mergehome.lanes()
    assert linestate._post_merge(s.conn, "edge", config.MERGE_REPOS["edge"]), "차례를 미리 안 그린다"
    monkeypatch.setattr(mergehome, "running", lambda repo: False)
    assert not mergehome.unsure() and not linestate._post_merge(s.conn, "edge", config.MERGE_REPOS["edge"])
