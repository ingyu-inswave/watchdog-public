"""이슈 #20676 판 5 — 다른 PC 의 브랜치를 등록해 착지하기까지. git 과 창구의 서버는 진짜이고 ssh 만 링크다(`test_gather.Lab`).

그물의 축: ① 올라가는 것은 원천이 방금 말한 끝이고 게이트가 잰 끝이다. 하나라도 어긋나면 base 가 그대로다 ② 원천이 안 닿으면 보류이고
세지 않는다 ③ 이름이 같은 다른 PC 의 브랜치와 워크트리는 안 읽고 안 건드린다."""
import json
import os
import subprocess
import urllib.parse

import pytest

import config
import farside
import gather
import helpers
import issues
import launchmode
import links
import merge_queue
import merge_worker
import notify
import sessguard
import tracker
from helpers import fake_dev_ls
from test_far_merge_ref import _sh
from test_farside import Worker, commit, git, registry
from test_gather import HEADS, PC, SHOWN, THEIRS, lab  # noqa: F401 — 픽스처
from test_merge_worker import GREEN_OUT, conn  # noqa: F401 — 픽스처
from test_mirror_read import signed

GREEN_CMD = ["./gate.sh"]
REPAIR = merge_worker.launch_repair


class Queue:
    def __init__(self, conn, lab, monkeypatch):  # noqa: F811
        self.conn, self.lab, self.mp = conn, lab, monkeypatch
        self.gates, self.notes, self.todo, self.red = [], [], [], ()
        self.iid = tracker.create(conn, "일", size="M")

    # ── 등록 ──
    def call(self, branch="i1", pc=PC, repo="edge", mode="", iid=None):
        tracker.set_src("cli", "merge-request", session="")
        try:
            return merge_queue.handle_request_api(iid or self.iid, branch, "초록", repo=repo, mode=mode, told_pc=pc)
        finally:
            tracker.clear_src()

    def ask(self, branch="i1", pc=PC, **kw):
        code, text = self.call(branch, pc, **kw)
        assert code == 200, text
        return self.rows()[-1]["id"]

    def rows(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM merge_request ORDER BY id")]

    def req(self, rid):
        return tracker.merge_req(self.conn, rid)

    def logs(self):
        return [e["text"] for e in tracker.logs(self.conn, self.iid)]

    # ── 처리 ──
    def drain(self):
        return merge_worker.drain(repo="edge")

    def top(self):
        return self.lab.ref(HEADS + "main")

    def files(self):
        return set(_sh(self.lab.hub, "ls-tree", "--name-only", "main").split())

    def advance(self, name="hub"):
        """관제소의 기준 브랜치를 앞세운다 — 작업자의 브랜치가 그것을 안 담아 게이트가 돈다."""
        return commit(self.lab.hub, name, name=name)

    # ── 다리 ──
    def cut(self):
        os.unlink(self.lab.root / "run" / "far" / f"{PC}.sock")

    def join(self):
        os.symlink("../far.sock", self.lab.root / "run" / "far" / f"{PC}.sock")


@pytest.fixture
def q(conn, lab, monkeypatch):  # noqa: F811
    spec = config.MERGE_REPOS["edge"]
    for k, v in {"path": str(lab.hub), "base": "main", "gate": GREEN_CMD, "gate_cwd": "", "gate_marks": ("test task : 실행됨",)}.items():
        monkeypatch.setitem(spec, k, v)
    for k, v in (("user.name", "t"), ("user.email", "t@t")):
        git(lab.hub, "config", k, v)
    signed(conn, PC)
    q = Queue(conn, lab, monkeypatch)
    monkeypatch.setattr(merge_worker, "launch_repair", lambda row, verdict, why: q.notes.append(("수리", verdict)))
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, msg, **kw: q.notes.append((title, msg)))
    monkeypatch.setattr(notify, "emit", lambda *a, **k: 1)

    def run(argv, cwd, env, timeout):
        q.gates.append(set(_sh(cwd, "ls-files").split()))
        if q.todo:
            q.todo.pop(0)()
        bad = set(q.red) & q.gates[-1]
        return subprocess.CompletedProcess(argv, int(bool(bad)), stdout="" if bad else GREEN_OUT, stderr="")
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", run)
    helpers.take_seat(monkeypatch)
    return q


@pytest.fixture
def w2(q, lab):  # noqa: F811
    """둘째 작업자. 저장소도 창구도 제 것이다."""
    home, far = lab.root / "h2", lab.root / "far2"
    home.mkdir()
    git(lab.root, "clone", "-q", str(lab.far), str(far))
    registry(home, edge=far)
    worker = Worker(home)
    worker.parent()
    os.symlink("../../h2/run/far.sock", lab.root / "run" / "far" / "w2.sock")
    os.makedirs(lab.mirror / "w2")
    signed(q.conn, "w2")

    def tree(name, text, file):
        git(far, "checkout", "-q", "-b", name, "origin/main")
        sha = commit(far, text, name=file)
        (lab.mirror / "w2" / "trees.json").write_text(json.dumps(
            {"at": "", "repos": {"edge": {"tips": "t", "trees": [{"path": str(far), "branch": name}]}}}))
        return sha
    worker.tree = tree
    yield worker
    worker.close()


def work(lab, name="i1", file=None, text="둘"):  # noqa: F811
    """작업자의 워크트리에 커밋 하나 → (자리, 그 sha)."""
    at = lab.tree(name)
    return at, commit(at, text, name=file or name)


# ── 착지 ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("gated", [True, False])
def test_a_worker_branch_lands_on_the_hub(q, lab, gated):  # noqa: F811
    hook = lab.hub / ".git" / "hooks" / "post-merge"
    hook.write_text(f'#!/bin/sh\necho "$GIT_REFLOG_ACTION" > {lab.root}/hook\n')
    hook.chmod(0o755)
    _at, sha = work(lab)
    if gated:
        q.advance()
    before = q.top()
    rid = q.ask()
    row = q.req(rid)
    assert (row["pc"], row["head_sha"], row["state"]) == (PC, sha, "approved")
    assert q.drain()["merged"] == 1 and q.req(rid)["state"] == "merged"
    assert _sh(lab.hub, "rev-parse", "main^1", "main^2").split() == [before, sha] and len(q.gates) == int(gated)
    assert "i1" in q.files() and _sh(lab.hub, "status", "--porcelain") == ""
    # 사람이 읽는 자리에는 사람이 아는 이름이 가고, 훅에는 이 PC 의 어느 브랜치와도 안 맞는 이름이 간다
    assert (lab.root / "hook").read_text() == f"merge {PC}:i1\n" and "머지: i1 " in _sh(lab.hub, "log", "-1", "--format=%s")
    saved = [dict(r) for r in q.conn.execute("SELECT * FROM issue_commit WHERE issue_id=?", (q.iid,))]
    assert any(sha.startswith(r["sha"]) for r in saved)
    assert "refs/pc" not in json.dumps([saved, q.logs(), q.notes], ensure_ascii=False)


def test_a_red_or_conflicting_worker_branch_fails_without_touching_the_base(q, lab):  # noqa: F811
    work(lab)
    commit(lab.hub, "딴것", name="i1")
    before = q.top()
    rid = q.ask(mode="anyway")
    assert q.drain()["failed"] == 1 and q.req(rid)["state"] == "failed"
    assert q.top() == before and not q.gates and ("수리", "conflict") in q.notes


# ── 원천이 움직였다 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("bridge", [False, True])
def test_a_commit_at_the_source_during_the_gate_holds(q, lab, bridge):  # noqa: F811
    at, _one = work(lab)
    before, rid, new = q.advance(), q.ask(), []

    def late():
        new.append(commit(at, "셋", name="late"))
        if bridge:                                      # 그새 다리도 받아 갔다
            gather.pull("edge", PC)
    q.todo.append(late)
    assert q.drain()["held"] == 1 and q.top() == before
    assert q.req(rid)["state"] == "approved" and q.req(rid)["detail"].startswith("보류(1/3)") and "움직였다" in q.req(rid)["detail"]
    assert q.drain()["merged"] == 1 and len(q.gates) == 2 and _sh(lab.hub, "rev-parse", "main^2") == new[0]


def test_a_commit_at_the_source_after_the_gate_holds(q, lab):  # noqa: F811
    """게이트가 끝나고 스테이지를 기다리는 사이다. 게이트를 건너뛴 갈래도 같다."""
    at, _one = work(lab)
    real, todo = merge_worker._wait_index_clean, [lambda: commit(at, "셋", name="late")]
    q.mp.setattr(merge_worker, "_wait_index_clean", lambda *a, **k: (todo and todo.pop()(), real(*a, **k))[1])
    before, rid = q.top(), q.ask()
    assert q.drain()["held"] == 1 and q.top() == before and not q.gates and "움직였다" in q.req(rid)["detail"]
    todo.append(lambda: commit(at, "넷", name="late"))
    before = q.advance()
    assert q.drain()["held"] == 1 and q.top() == before and len(q.gates) == 1
    assert q.drain()["merged"] == 1 and "late" in q.files()


@pytest.mark.parametrize("gated", [True, False])
@pytest.mark.parametrize("stale", ["pull", "ref"])
def test_what_the_pull_said_and_the_ref_must_both_be_the_gated_tip(q, lab, gated, stale):  # noqa: F811
    """받기의 답이 낡았거나(`pull`) 받아 둔 ref 가 낡았으면(`ref`) 어느 쪽을 믿을지 모른다."""
    at, one = work(lab)
    if gated:
        q.advance()
    before, rid, real, n = q.top(), q.ask(), gather.pull, []

    def pull(*a, **k):
        n.append(1)
        if len(n) != 2:
            return real(*a, **k)
        two = commit(at, "셋", name="late")
        if stale == "ref":
            return {"sha": two}
        real(*a, **k)
        return {"sha": one}
    q.mp.setattr(gather, "pull", pull)
    assert q.drain()["held"] == 1 and q.top() == before and "움직였다" in q.req(rid)["detail"]


@pytest.mark.parametrize("how", ["gated", "plain", "autosync"])
def test_the_bridge_moving_the_ref_after_the_guard_changes_nothing(q, lab, how):  # noqa: F811
    """막이와 머지 사이에 다리가 새 커밋을 받아 왔다 — 막이가 견준 sha 만 올라간다. `autosync` 는 잰 커밋 대신 3-way 로 거는 갈래다."""
    at, one = work(lab)
    if how != "plain":
        q.advance()
    if how == "autosync":
        q.todo.append(lambda: _sh(lab.hub, "commit", "-q", "--allow-empty", "-m", merge_worker.AUTO_SYNC_SUBJECT))
    q.ask()
    real = merge_worker.branch_commits

    def late(*a, **k):
        two = commit(at, "셋", name="late")
        gather.pull("edge", PC)
        assert lab.ref(THEIRS + "i1") == two
        return real(*a, **k)
    q.mp.setattr(merge_worker, "branch_commits", late)
    assert q.drain()["merged"] == 1
    assert _sh(lab.hub, "rev-parse", "main^2") == one and "late" not in q.files()


def test_a_branch_deleted_at_the_source_never_lands(q, lab):  # noqa: F811
    at, _one = work(lab)
    before, rid = q.advance(), q.ask()

    def drop():
        git(lab.far, "worktree", "remove", "--force", str(at))
        git(lab.far, "branch", "-D", "i1")
    q.todo.append(drop)
    assert q.drain()["held"] == 1 and q.top() == before
    assert q.drain()["failed"] == 1 and q.top() == before and q.req(rid)["state"] == "failed"
    assert q.req(rid)["detail"].startswith(merge_worker.BRANCH_ABSENT_HEAD) and ("수리", "conflict") not in q.notes


# ── 원천이 끊겼다 ───────────────────────────────────────────────────────────

def test_a_pc_cut_before_the_upload_holds_without_counting(q, lab):  # noqa: F811
    work(lab)
    before, rid = q.advance(), q.ask()
    for k in range(merge_worker.HOLD_LIMIT + 1):
        q.todo.append(q.cut)
        assert q.drain()["held"] == 1 and q.top() == before
        row = q.req(rid)
        assert row["state"] == "approved" and row["detail"].startswith(f"{PC} 에 닿지 않아") and len(q.gates) == k + 1
        assert q.drain()["held"] == 1 and len(q.gates) == k + 1      # 집을 때 끊겨 있으면 게이트도 안 돈다
        q.join()
    assert [t for t, _m in q.notes] == ["머지 보류"]                 # 같은 까닭은 한 번만 알린다
    assert q.drain()["merged"] == 1 and q.req(rid)["state"] == "merged"


def test_a_cut_pc_does_not_block_the_hub_rows_behind_it(q, lab):  # noqa: F811
    work(lab)
    git(lab.hub, "worktree", "add", "-q", "-b", "mine", str(lab.root / "mine"))
    commit(lab.root / "mine", "내 것", name="mine")
    far, mine = q.ask(), q.ask("mine", "-", iid=tracker.create(q.conn, "딴 일", size="M"))
    q.cut()
    out = q.drain()
    assert (out["held"], out["merged"]) == (1, 1) and (q.req(far)["state"], q.req(mine)["state"]) == ("approved", "merged")


# ── 이름이 같은 남의 브랜치 ─────────────────────────────────────────────────

def test_only_the_callers_branch_lands_when_two_pcs_share_a_name(q, lab, w2):  # noqa: F811
    work(lab, "x", "one")
    theirs = w2.tree("x", "둘째", "two")
    here = lab.root / "here"
    git(lab.hub, "worktree", "add", "-q", "-b", "x", str(here))
    mine = commit(here, "셋째", name="three")
    q.advance()
    rid = q.ask("x", "w2")
    assert q.req(rid)["pc"] == "w2" and q.req(rid)["head_sha"] == theirs
    assert q.drain()["merged"] == 1
    assert q.files() & {"one", "two", "three"} == {"two"} and _sh(lab.hub, "rev-parse", "main^2") == theirs
    assert here.is_dir() and lab.ref(HEADS + "x") == mine            # 여기의 같은 이름은 정리 대상이 아니다


@pytest.mark.parametrize("pc", [PC, "-"])
def test_the_cleanup_after_a_worker_landing_leaves_the_hubs_worktree_of_that_name(q, lab, pc, monkeypatch, tmp_path):  # noqa: F811
    """다 합쳐져 깨끗한 워크트리다 — 이 PC 의 행이면(`-`) 착지 바로 뒤에 치워진다."""
    monkeypatch.setattr(merge_worker.worktree_archive, "ARCHIVE_DIR", str(tmp_path / "archive"))
    fake_dev_ls(lab.hub)
    here = lab.root / "here"
    if pc == PC:
        work(lab, "x")
    git(lab.hub, "worktree", "add", "-q", "-b", "x", str(here))
    if pc == "-":
        commit(here, "여기", name="x")
    q.ask("x", pc)
    assert q.drain()["merged"] == 1
    assert here.is_dir() == (pc == PC)
    merge_worker.sweep_leftover_worktrees(q.conn)
    assert here.is_dir() == (pc == PC)


def test_the_repair_of_a_worker_branch_does_not_open_the_hubs_worktree(q, lab, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(merge_worker, "launch_repair", REPAIR)
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a: asked.append(a))
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, msg, **k: asked.append(msg))
    lab.told()
    merge_worker.launch_repair({"id": 1, "issue_id": q.iid, "repo": "edge", "branch": "x", "base": "main", "pc": PC}, "conflict", "충돌: a")
    assert len(asked) == 1 and f"{PC} 에 워크트리 없음" in asked[0]


# ── 묶음 ────────────────────────────────────────────────────────────────────

@pytest.fixture
def pack(q, lab):  # noqa: F811
    """묶기를 켜고 요청 셋(관제소, w1, 관제소)을 한 게이트에 태운다. 앞장은 `lead` 가 고른다."""
    import linepump
    import lineseat
    import pcrun
    from test_merge_worker_line import TOWER, call
    q.mp.setitem(config.MERGE_REPOS["edge"], "gate_bundle", True)
    q.mp.delitem(config.MERGE_REPOS["edge"], "remote", raising=False)
    q.conn.execute("INSERT INTO pc(name,ssh,rank,created,updated) VALUES(?,?,0,'','')", (TOWER["name"], TOWER["ssh"]))
    q.conn.commit()
    helpers.take_seat(q.mp, None)
    q.mp.setattr(pcrun, "LINE_LOCK_S", 0)

    def stand(*names):
        rids = []
        for i, name in enumerate(names):
            if name.startswith("far"):
                at, _sha = work(lab, name)
            else:
                at = lab.root / name
                git(lab.hub, "worktree", "add", "-q", "-b", name, str(at))
                commit(at, name, name=name)
            rids.append(q.ask(name, PC if name.startswith("far") else "-", iid=tracker.create(q.conn, name, size="M")))
            q.conn.execute("UPDATE merge_request SET created=? WHERE id=?", (f"2026-12-01T09:{i:02d}:00", rids[-1]))
        q.conn.commit()
        q.advance()
        q.drain()
        return rids

    def run(rid):
        import time
        for r in linepump._seats(q.conn):
            if why := linepump._useless(q.conn, r):
                lineseat.drop(q.conn, r["id"], why, now=time.time())
        call(q.conn, rid, TOWER)
        return q.drain()
    q.stand, q.run = stand, run
    q.states = lambda rids: [q.req(r)["state"] for r in rids]
    return q


@pytest.mark.parametrize("names", [("far1", "two"), ("one", "far2"), ("far1", "far2")])
def test_a_bundle_with_a_worker_branch_lands_in_one_gate(pack, lab, names):  # noqa: F811
    rids = pack.stand(*names)
    assert pack.run(rids[0])["merged"] == 2, [pack.req(r) for r in rids]
    assert pack.states(rids) == ["merged"] * 2 and len(pack.gates) == 1 and set(names) <= pack.files()


@pytest.mark.parametrize("names, far", [(("far1", "two"), 0), (("one", "far2"), 1)])
@pytest.mark.parametrize("how", ["cut", "commit", "bridge"])
def test_a_bundle_whose_worker_branch_is_cut_or_moved_lands_nothing(pack, lab, names, far, how):  # noqa: F811
    rids = pack.stand(*names)
    before = pack.top()

    def late():
        if how == "cut":
            return pack.cut()
        commit(lab.root / f"far-{names[far]}", "늦은", name="late")
        if how == "bridge":
            gather.pull("edge", PC)
    pack.todo.append(late)
    # 태운 쪽 탓이면 앞장이 바로 다시 선다 — 다시 부르기 전까지는 아무것도 안 올라간다
    out = pack.run(rids[0])
    assert out["merged"] == 0 and pack.top() == before and pack.states(rids) == ["approved"] * 2
    row = pack.req(rids[far])
    if how == "cut":
        assert row["detail"].startswith(f"{PC} 에 닿지 않아")
        for _ in range(3):                                          # 끊긴 채로 제 차례가 거듭 와도 알림은 하나다
            pack.drain()
        assert [t for t, _m in pack.notes] == ["머지 보류"] and pack.req(rids[far])["detail"] == row["detail"]
        pack.join()
    else:
        assert row["detail"].startswith("보류(1/3)") or row["detail"] == merge_worker.LINE_WAIT
    pack.drain()
    for _ in range(2):
        for r in rids:
            if pack.req(r)["state"] == "approved":
                pack.run(r)
    assert pack.states(rids) == ["merged"] * 2 and set(names) <= pack.files() and ("late" in pack.files()) == (how != "cut")


def test_a_bundle_does_not_land_when_the_source_said_another_tip(pack, lab):  # noqa: F811
    """태운 쪽의 받아 둔 ref 는 잰 그대로인데 원천은 딴 끝을 말했다."""
    rids = pack.stand("one", "far2")
    before, real = pack.top(), gather.pull
    pack.todo.append(lambda: pack.mp.setattr(gather, "pull", lambda *a, **k: {**real(*a, **k), "sha": "f" * 40}))
    pack.run(rids[0])
    assert pack.top() == before and pack.states(rids) == ["approved"] * 2 and pack.req(rids[1])["detail"].startswith("보류(1/3)")


# ── 등록이 거절된다 ─────────────────────────────────────────────────────────

def _nothing(q):
    return not q.rows() and not q.logs()


@pytest.mark.parametrize("repo", ["", None])
def test_a_worker_request_without_a_repo_is_refused(q, lab, repo):  # noqa: F811
    work(lab)
    code, text = q.call(repo=repo)
    assert code == 400 and "--repo" in text and _nothing(q)


@pytest.mark.parametrize("pc", ["w9", "?", "이상한 이름", ""])
def test_an_unknown_pc_is_refused_even_if_the_hub_has_the_branch(q, lab, pc):  # noqa: F811
    work(lab)
    git(lab.hub, "branch", "i1")
    assert q.call(pc=pc) == (409, merge_queue.UNKNOWN_PC) and _nothing(q)


@pytest.mark.parametrize("mode", ["", "check", "anyway", "wait"])
def test_a_branch_that_cannot_be_pulled_is_refused(q, lab, mode):  # noqa: F811
    work(lab)
    git(lab.hub, "branch", "i1")
    gather.pull("edge", PC)                             # 받아 둔 옛 끝이 있어도 그것으로 안 간다
    q.cut()
    code, text = q.call(mode=mode)
    assert code == 409 and f"{PC} 에 닿지 않아" in text and _nothing(q)
    q.join()
    code, text = q.call("없는것", mode=mode)
    assert code == 400 and f"{PC} 의 " in text and _nothing(q)


def test_a_slow_pull_answers_in_time_and_registers_nothing(q, lab, monkeypatch):  # noqa: F811
    import time
    work(lab)
    monkeypatch.setattr(merge_queue, "ASK_PULL_SEC", 1)
    with gather._lock("edge", 1):                       # 큰 저장소를 통째로 받는 중이다
        t0 = time.monotonic()
        code, _text = q.call()
        assert code == 409 and time.monotonic() - t0 < 5 and _nothing(q)
    assert q.call()[0] == 200


# ── 관제소에서 부른 작업자의 브랜치 ─────────────────────────────────────────

def test_the_hub_calling_a_copied_branch_means_the_pc_that_holds_it(q, lab):  # noqa: F811
    at, _one = work(lab, "dir/i1", "one")
    gather.pull("edge", PC)
    assert lab.ref(HEADS + "dir/i1") == lab.ref(SHOWN + "dir/i1")
    two = commit(at, "셋", name="late")                 # 다리가 아직 모르는 커밋
    rid = q.ask("dir/i1", "-")
    assert (q.req(rid)["pc"], q.req(rid)["head_sha"]) == (PC, two)
    assert q.drain()["merged"] == 1 and "late" in q.files()


def _opened(lab):  # noqa: F811
    git(lab.hub, "worktree", "add", "-q", str(lab.root / "here"), "i1")


def _changed(lab):  # noqa: F811
    git(lab.hub, "branch", "-f", "i1", "main")


def _unregistered(lab):  # noqa: F811
    c = tracker.connect()
    c.execute("DELETE FROM pc WHERE name=?", (PC,))
    c.commit()
    c.close()


@pytest.mark.parametrize("make", [_opened, _changed, _unregistered])
def test_the_hubs_own_branch_stays_the_hubs(q, lab, make):  # noqa: F811
    work(lab)
    gather.pull("edge", PC)
    make(lab)
    if make is _changed:
        at = lab.root / "tmp"
        git(lab.hub, "worktree", "add", "-q", str(at), "i1")
        commit(at, "여기서", name="mine")
        git(lab.hub, "worktree", "remove", str(at))
    assert q.req(q.ask(pc="-"))["pc"] == ""


def test_two_pcs_holding_the_same_copy_are_named_and_refused(q, lab, w2):  # noqa: F811
    _at, sha = work(lab)
    gather.pull("edge", PC)
    git(lab.hub, "update-ref", "refs/pc/w2/shown/i1", sha)
    code, text = q.call(pc="-")
    assert code == 409 and "w1 와 w2" in text and _nothing(q)
    assert q.req(q.ask(pc=PC))["pc"] == PC              # 부른 PC 가 분명하면 그대로다


def test_an_unreadable_owner_is_refused(q, lab, monkeypatch):  # noqa: F811
    work(lab)
    gather.pull("edge", PC)
    monkeypatch.setattr(gather, "_refs", lambda *a: (_ for _ in ()).throw(farside.Failed("깨졌다")))
    code, text = q.call(pc="-")
    assert code == 409 and "깨졌다" in text and _nothing(q)


def test_one_pc_asks_git_nothing_about_owners(q, lab, monkeypatch):  # noqa: F811
    git(lab.hub, "branch", "mine")
    monkeypatch.setattr(sessguard, "has_far", lambda: False)
    monkeypatch.setattr(gather, "_refs", lambda *a: pytest.fail("물었다"))
    monkeypatch.setattr(gather, "_out", lambda *a: pytest.fail("물었다"))
    assert q.req(q.ask("mine", "-"))["pc"] == ""


@pytest.mark.parametrize("pc", [PC, "-"])
def test_the_code_link_of_a_queue_row_opens_the_branch_of_its_pc(q, lab, pc):  # noqa: F811
    work(lab, "x")
    git(lab.hub, "worktree", "add", "-q", "-b", "x", str(lab.root / "here"))
    commit(lab.root / "here", "여기", name="here")
    row = q.req(q.ask("x", pc))
    code = next(a for a in merge_queue._screen_links(row, links.branch_map_for("edge"), {}) if "/code/" in a)
    assert ("refs/pc/w1/heads/x" in urllib.parse.unquote(code)) == (pc == PC), code


# ── 머지 승인이 본 끝 ───────────────────────────────────────────────────────

@pytest.mark.parametrize("told", [PC, "-"])
def test_an_approval_remembers_the_tip_on_the_pc_that_holds_the_branch(q, lab, told):  # noqa: F811
    from test_launch_approve import _card
    at, one = work(lab)
    if told == PC:
        git(lab.hub, "branch", "i1")                    # 이름만 같은 관제소의 브랜치
    gather.pull("edge", PC)
    tracker.set_src("cli", "issue-ask", session="")
    tracker.set_src_pc(told)
    try:
        code, text, _ = issues.handle_approve_ask(
            q.iid, {k: [v] for k, v in {"kind": "merge", "repo": "edge", "branch": "i1", "text": _card("merge")}.items()})
    finally:
        tracker.clear_src()
    assert code == 200, text
    ask = q.conn.execute("SELECT * FROM launch_ask").fetchone()
    assert ask["pc"] == PC
    d = tracker.create(q.conn, "이어받은 일", size="M")
    launchmode.carry(q.conn, ask["did"], 9999, d)
    assert q.conn.execute("SELECT pc FROM launch_ask WHERE did=9999").fetchone()[0] == PC
    q.mp.setattr(tracker, "by_hand_now", lambda: True)
    assert launchmode.approve_on_answer(q.conn, ask["did"], launchmode.YES, "user")
    q.conn.execute("UPDATE issue SET launch_mode='review' WHERE id=?", (q.iid,))
    q.conn.commit()
    assert q.conn.execute("SELECT tip FROM launch_ok").fetchone()[0] == one
    assert launchmode.tip_note(q.conn, q.iid, "edge", "i1", one, PC) == ""
    assert "커밋 1개가 더" in launchmode.tip_note(q.conn, q.iid, "edge", "i1", _late(at), PC)


def _late(at):
    sha = commit(at, "셋", name="late")
    gather.pull("edge", PC)
    return sha


def _card_of(q, told, branch="x"):
    """승인 카드를 `told` 의 PC 에서 올린다 → (코드, 글, 카드 행이나 None)."""
    from test_launch_approve import _card
    tracker.set_src("cli", "issue-ask", session="")
    tracker.set_src_pc(told)
    try:
        code, text, _ = issues.handle_approve_ask(
            q.iid, {k: [v] for k, v in {"kind": "merge", "repo": "edge", "branch": branch, "text": _card("merge")}.items()})
    finally:
        tracker.clear_src()
    row = q.conn.execute("SELECT * FROM launch_ask ORDER BY did DESC LIMIT 1").fetchone() if code == 200 else None
    return code, text, row


@pytest.fixture
def gate(q, lab, w2):  # noqa: F811
    """승인을 받는 이슈 하나와 이름이 같은 브랜치 셋(관제소, w1, w2)."""
    work(lab, "x", "one")
    w2.tree("x", "둘째", "two")
    git(lab.hub, "worktree", "add", "-q", "-b", "x", str(lab.root / "here"))
    commit(lab.root / "here", "셋째", name="three")
    q.conn.execute("UPDATE issue SET launch_mode='review' WHERE id=?", (q.iid,))
    q.conn.commit()
    q.mp.setattr(tracker, "by_hand_now", lambda: True)

    def approve(told, opt=launchmode.YES):
        code, text, row = _card_of(q, told)
        assert code == 200, text
        launchmode.approve_on_answer(q.conn, row["did"], opt, "user")
        return row["did"]
    q.approve = approve
    return q


NAMES = {PC: PC, "w2": "w2", "-": ""}


@pytest.mark.parametrize("told", list(NAMES))
def test_an_approval_lets_in_only_the_branch_of_its_pc(gate, told):
    did = gate.approve(told)
    body = tracker.get_decision(gate.conn, did)["body"]
    assert (f"저장소의 {NAMES[told]} 에 있는 x 브랜치" if NAMES[told] else "저장소의 x 브랜치") in body
    for other in NAMES:
        if other != told:
            code, text = gate.call("x", other)
            assert code == 409 and "머지 승인" in text and (f"{NAMES[other]} 의 브랜치 x" in text) == bool(NAMES[other]), text
    assert not gate.rows()
    section = launchmode.stop_section(gate.conn, gate.iid, "review")
    assert (f"{NAMES[told]} 의 브랜치 x 의 머지는" in section and "다른 PC 의 같은 이름은" in section) == bool(NAMES[told])
    assert gate.call("x", told)[0] == 200 and gate.rows()[0]["pc"] == NAMES[told]
    # 화면의 단추도 그 행의 PC 로 묻는다
    gate.conn.execute("UPDATE merge_request SET state='failed', pc='w2' WHERE id=?", (gate.rows()[0]["id"],))
    gate.conn.commit()
    merge_queue.handle_retry(gate.rows()[0]["id"], {})
    assert gate.rows()[0]["state"] == ("approved" if told == "w2" else "failed")


def test_a_landing_spends_only_the_approval_of_its_pc(gate):
    for told in NAMES:
        gate.approve(told)
    gate.conn.execute("UPDATE launch_ok SET at='2026-01-01T00:00:00'")
    gate.conn.commit()
    gate.ask("x", "w2")
    assert gate.drain()["merged"] == 1
    assert gate.call("x", "w2")[0] == 409
    assert sorted(launchmode._ok_pc(gate.conn, r) for r in launchmode.open_merge_ok(gate.conn, gate.iid)) == ["", PC]


def test_taking_an_approval_back_leaves_the_other_pcs_alone(gate):
    dids = {told: gate.approve(told) for told in NAMES}
    rid = gate.ask("x", PC)
    gate.approve("w2", opt=2)                                 # w2 의 것만 거둔다
    assert gate.req(rid)["state"] == "approved" and gate.call("x", "w2")[0] == 409
    assert tracker.reopen_decision(gate.conn, dids["-"])      # 관제소의 것만 거둔다
    assert gate.req(rid)["state"] == "approved" and gate.call("x", "-")[0] == 409
    gate.approve(PC, opt=2)
    assert gate.req(rid)["state"] not in tracker.MERGE_OPEN_STATES and gate.call("x", PC)[0] == 409


def test_a_card_from_an_unknown_pc_is_refused(gate):
    code, text, _row = _card_of(gate, "w9")
    assert code == 409 and "어느 PC" in text and not gate.conn.execute("SELECT 1 FROM launch_ask").fetchone()


# ── 워커가 죽은 뒤, 그리고 그 밖의 작은 것 ──────────────────────────────────

class Dead(BaseException):
    """워커가 그 자리에서 죽었다 — 처리기도 장부도 못 적는다."""


def _die(q, when):
    """`when`(올리기 앞이면 "before", 착지 바로 뒤면 "after")에 죽은 워커의 일과 요청을 남긴다."""
    real = merge_worker._git_merge_retrying_index_lock

    def merge(at, *a, **k):
        if at != str(q.lab.hub):                         # 게이트의 임시 워크트리
            return real(at, *a, **k)
        out = real(at, *a, **k) if when == "after" else None
        raise Dead(out)
    with q.mp.context() as m:
        m.setattr(merge_worker, "_git_merge_retrying_index_lock", merge)
        with pytest.raises(Dead):
            q.drain()
    q.conn.execute("UPDATE merge_request SET state='running' WHERE state!='merged'")
    q.conn.execute("UPDATE work SET state='started', result='{}' WHERE kind='merge_local'")
    q.conn.commit()


@pytest.mark.parametrize("pc", [PC, "-"])
@pytest.mark.parametrize("then", ["commit", "delete"])
@pytest.mark.parametrize("when, state", [("after", "merged"), ("before", "failed")])
def test_what_a_dead_worker_landed_is_measured_by_the_gated_tip(q, lab, pc, then, when, state):  # noqa: F811
    if pc == PC:
        at, _sha = work(lab)
    else:
        at = lab.root / "mine"
        git(lab.hub, "worktree", "add", "-q", "-b", "i1", str(at))
        commit(at, "둘", name="i1")
    q.advance()
    rid = q.ask("i1", pc)
    _die(q, when)
    if then == "commit":
        commit(at, "늦은", name="late")
    else:
        home = lab.far if pc == PC else lab.hub
        git(home, "worktree", "remove", "--force", str(at))
        git(home, "branch", "-D", "i1")
    if pc == PC:
        gather.pull("edge", PC)
    out = q.drain()
    assert q.req(rid)["state"] == state and not out.get("blocked"), (q.req(rid)["detail"], q.notes, [dict(r) for r in q.conn.execute('SELECT state,payload,result FROM work')])
    assert ("i1" in q.files()) == (state == "merged")


def test_the_last_pull_waits_for_another_pull(q, lab, monkeypatch):  # noqa: F811
    work(lab)
    q.ask()
    seen, real = [], gather.pull
    monkeypatch.setattr(gather, "pull", lambda *a, **k: seen.append(k.get("wait")) or real(*a, **k))
    assert q.drain()["merged"] == 1 and seen == [merge_worker.PULL_SEC] * 2


@pytest.mark.parametrize("err, says, never", [
    (farside.Away("선이 끊겼다"), "이어지면 다시 간다", "못 받았"), (farside.Failed("받는 중이다", "busy"), "다음 차례에 다시 받는다", "이어지면")])
def test_a_hold_says_whether_the_pc_was_away_and_how_to_drop_it(q, lab, monkeypatch, err, says, never):  # noqa: F811
    work(lab)
    q.ask()
    gists = []
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, msg, **kw: gists.append(kw["gist"]))

    def pull(*a, **k):
        raise err
    monkeypatch.setattr(gather, "pull", pull)
    q.drain()
    assert len(gists) == 1 and says in gists[0] and never not in gists[0] and "취소" in gists[0]


def test_an_open_row_of_another_pc_is_named_in_the_refusal(q, lab, w2):  # noqa: F811
    work(lab, "x", "one")
    w2.tree("x", "둘째", "two")
    rid = q.ask("x", PC)
    code, text = q.call("x", "w2")
    assert code == 409 and f"큐 {rid}" in text and f"{PC} 의 브랜치 x" in text and "/merge" in text and "취소" in text
    assert len(q.rows()) == 1
    code, text = q.call("x", PC)
    assert code == 400 and "대기 중복" in text
    assert tracker.merge_req_cancel(q.conn, rid) and q.call("x", "w2")[0] == 200


def test_a_commit_pulled_after_an_ungated_landing_raises_no_tree_card(q, lab):  # noqa: F811
    at, _sha = work(lab)
    rid = q.ask()
    real = merge_worker._git_merge_retrying_index_lock

    def merge(*a, **k):
        out = real(*a, **k)
        _late(at)
        return out
    q.mp.setattr(merge_worker, "_git_merge_retrying_index_lock", merge)
    assert q.drain()["merged"] == 1 and q.req(rid)["state"] == "merged"
    assert not q.conn.execute("SELECT 1 FROM issue_decision").fetchone() and not any("게이트 트리" in t for t in q.logs())


def test_a_landing_of_another_pc_does_not_settle_a_failure():
    def row(i, pc, state):
        return {"id": i, "repo": "edge", "branch": "x", "base": "main", "pc": pc, "state": state, "detail": "", "head_sha": ""}
    rows = [row(1, PC, "failed"), row(2, "w2", "merged")]
    never = lambda r: False                                                     # noqa: E731
    assert not merge_queue.superseded_fn(rows, in_base=never)(rows[0])
    assert merge_queue.open_failures(rows, in_base=never) == rows[:1] and merge_queue._same_branch_merged(rows, rows[0]) is None
    rows[1]["pc"] = PC
    assert merge_queue.superseded_fn(rows, in_base=never)(rows[0])
    assert merge_queue.open_failures(rows, in_base=never) == [] and merge_queue._same_branch_merged(rows, rows[0]) == 2


def test_a_plan_number_is_inherited_only_from_the_same_pc(q, lab, w2):  # noqa: F811
    work(lab, "x", "one")
    w2.tree("x", "둘째", "two")
    rid = q.ask("x", PC)
    q.conn.execute("UPDATE merge_request SET state='failed', pan=3 WHERE id=?", (rid,))
    q.conn.commit()
    assert q.req(q.ask("x", "w2"))["pan"] == 0
    q.conn.execute("UPDATE merge_request SET state='canceled' WHERE pc='w2'")
    q.conn.commit()
    assert q.req(q.ask("x", PC))["pan"] == 3


def test_the_range_link_of_a_waiting_row_follows_the_branch():
    row = {"id": 1, "repo": "edge", "branch": "x", "base": "main", "pc": PC, "state": "waiting", "head_sha": "a" * 40}
    assert "/main..refs/pc/w1/heads/x\"" in merge_queue._range_link(row)
    assert "/main..x\"" in merge_queue._range_link({**row, "pc": ""})
