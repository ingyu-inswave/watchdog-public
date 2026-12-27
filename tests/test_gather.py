"""모음(이슈 #20676 판 5) — 옮기는 조건이 하나라도 어긋나면 `refs/heads` 가 그대로인가, 겹치거나 끊겨도 남의 ref 를 안 덮나, 기준 브랜치가 앞으로만 가나."""
import contextlib
import json
import os
import random
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest

import errand
import farpipe
import farside
import gather
import owner
from link_fake import wait
from test_farside import WD, Worker, alive, commit, git, init

PC = "w1"
HEADS, THEIRS, SHOWN = "refs/heads/", f"refs/pc/{PC}/heads/", f"refs/pc/{PC}/shown/"


class Lab:
    """관제소의 저장소 `hub` 와 작업자의 저장소 `far`. 창구의 서버는 진짜이고 ssh 만 링크다. 두 쪽의 등록 표는 상태 폴더가 달라 따로다."""

    def __init__(self, root, monkeypatch):
        import config
        self.root, self.hub, self.far = root, root / "hub", root / "far"
        self.home, self.mirror = "", root / "mirror"
        for d in (self.hub, self.far):
            d.mkdir()
        init(self.far)
        self.first = commit(self.far, "하나")
        git(self.root, "clone", "-q", "--origin", "seed", str(self.far), str(self.hub))
        git(self.hub, "remote", "remove", "seed")
        monkeypatch.setattr(config, "_registry_rows", lambda: [
            ({"key": "edge", "base": "main", "enabled": 1, "home": self.home}, {"local_path": str(self.hub)})])
        monkeypatch.setattr(gather, "hub_name", lambda: "hub1")

    def tree(self, name, text="", repo=None):
        """작업자에 브랜치와 그 워크트리."""
        repo = repo or self.far
        at = self.root / f"{repo.name}-{name.replace('/', '-')}"
        git(repo, "worktree", "add", "-q", "-b", name, str(at))
        if text:
            commit(at, text)
        self.told()
        return at

    def told(self, **more):
        """작업자가 올린 목록."""
        out = git(self.far, "worktree", "list", "--porcelain").stdout
        rows = [{"path": b.split("\n")[0][9:], "branch": next((x[18:] for x in b.split("\n") if x.startswith("branch ")), "")}
                for b in out.split("\n\n") if b]
        os.makedirs(self.mirror / PC, exist_ok=True)
        (self.mirror / PC / "trees.json").write_text(json.dumps({"at": "", "repos": {"edge": {"tips": more.get("tips", "t"), "trees": rows}}}))

    def refs(self, *under, repo=None):
        return gather._refs(str(repo or self.hub), *under)

    def ref(self, name, repo=None):
        return self.refs(name, repo=repo).get(name)


@pytest.fixture
def lab(short_dir, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(short_dir))
    monkeypatch.setenv("WATCHDOG_MIRROR_DIR", str(short_dir / "mirror"))
    lab = Lab(short_dir, monkeypatch)
    from test_farside import registry
    registry(short_dir, edge=lab.far)
    worker = Worker(short_dir)
    worker.parent()
    lab.worker = worker
    yield lab
    worker.close()


# ── 옮기는 조건 ─────────────────────────────────────────────────────────────

def test_a_worker_branch_stands_on_the_hub_and_follows_a_rebase_and_a_delete(lab):
    at = lab.tree("i1", "둘")
    got = gather.pull("edge", PC)
    one = git(at, "rev-parse", "HEAD").stdout.strip()
    assert got["moved"] == ["i1"] and lab.ref(HEADS + "i1") == lab.ref(THEIRS + "i1") == lab.ref(SHOWN + "i1") == one
    assert gather.pull("edge", PC) == {"sha": "", "moved": [], "dropped": [], "kept": {}, "again": False, "base": "", "gone": {}, "stuck": ""}
    git(at, "reset", "-q", "--hard", lab.first)
    two = commit(at, "되감고 다시")
    assert gather.pull("edge", PC)["moved"] == ["i1"] and lab.ref(HEADS + "i1") == two
    git(lab.far, "worktree", "remove", "--force", str(at))
    git(lab.far, "branch", "-D", "i1")
    lab.told()
    assert gather.pull("edge", PC)["dropped"] == ["i1"]
    assert list(lab.refs(HEADS, THEIRS, SHOWN)) == [HEADS + "main", THEIRS + "main"]
    assert lab.ref(HEADS + "main") == lab.first


def _no_tree(lab):
    git(lab.far, "worktree", "remove", str(lab.tree("x", "둘")))
    lab.told()


def _unknown_trees(lab):
    lab.tree("x", "둘")
    os.unlink(lab.mirror / PC / "trees.json")


def _open_here(lab):
    lab.tree("x", "둘")
    git(lab.hub, "worktree", "add", "-q", "-b", "x", str(lab.root / "here"))


def _base(lab):
    git(lab.hub, "checkout", "-q", "-b", "other")
    commit(lab.far, "기준의 새 커밋")
    lab.told()


def _same_name(lab):
    lab.tree("x", "둘")
    git(lab.hub, "branch", "x")


def _same_value(lab):
    """값까지 같아도 원래 있던 것은 우리 것이 아니다."""
    lab.tree("x")
    git(lab.hub, "branch", "x")


def _changed_here(lab):
    at = lab.tree("x", "둘")
    gather.pull("edge", PC)
    git(lab.hub, "branch", "-f", "x", "main")
    commit(at, "셋")


@pytest.mark.parametrize("break_it", [_no_tree, _unknown_trees, _open_here, _base, _same_name, _same_value, _changed_here])
def test_heads_stay_when_one_condition_is_broken(lab, break_it):
    break_it(lab)
    before = lab.refs(HEADS)
    for one in (None, "main" if break_it is _base else "x"):
        got = gather.pull("edge", PC, one)
        assert not got["moved"] and not got["dropped"] and lab.refs(HEADS) == before
    assert lab.refs(THEIRS) == {THEIRS + k[11:]: v for k, v in lab.refs(HEADS, repo=lab.far).items()}     # 받기는 했다
    if break_it is _same_value:                         # 그 뒤의 커밋도 까닭만 선다
        commit(lab.root / "far-x", "셋")
        assert "따로" in gather.pull("edge", PC)["kept"]["x"] and lab.refs(HEADS) == before


def _rebase(at):
    git(at, "commit", "-q", "--allow-empty", "-m", "c", env=WHO)
    git(at, "rebase", "-q", "-i", "--force-rebase", "HEAD~1", env={**WHO, "GIT_SEQUENCE_EDITOR": "sh -c 'echo break > \"$0\"'"}, check=False)


def _apply(at):
    commit(at, "이쪽")
    git(at, "checkout", "-q", "-b", "tmp", "main")
    commit(at, "저쪽")
    git(at, "checkout", "-q", "x")
    git(at, "rebase", "--apply", "tmp", env=WHO, check=False)


def _bisect(at):
    for t in "123":
        commit(at, t)
    git(at, "bisect", "start", "HEAD", "HEAD~3")


def _unborn(at):
    git(at, "checkout", "-q", "--orphan", "x2")
    git(at, "branch", "-D", "x")
    git(at, "symbolic-ref", "HEAD", "refs/heads/x")


def _update_refs(at):
    commit(at, "이쪽")
    git(at, "checkout", "-q", "-b", "top")
    commit(at, "위")
    git(at, "rebase", "-q", "-i", "--update-refs", "HEAD~2", env={**WHO, "GIT_SEQUENCE_EDITOR": "sed -i 1ibreak"}, check=False)


WHO = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


@pytest.mark.parametrize("hold", [_rebase, _apply, _bisect, _unborn, _update_refs])
@pytest.mark.parametrize("main", [False, True])
def test_a_branch_held_by_an_unfinished_job_counts_as_open(lab, hold, main):
    at = lab.hub
    if main:
        git(at, "checkout", "-q", "-b", "x")
    else:
        at = lab.root / "here"
        git(lab.hub, "worktree", "add", "-q", "-b", "x", str(at))
    hold(at)
    on = git(at, "symbolic-ref", "-q", "HEAD", check=False).stdout.strip()
    assert on == (HEADS + "x" if hold is _unborn else "")
    assert "x" in gather._out(str(lab.hub))


# ── 겹침 ────────────────────────────────────────────────────────────────────

def test_a_branch_made_or_opened_here_in_the_middle_is_not_overwritten(lab, monkeypatch):
    lab.tree("x", "둘")
    lab.tree("y", "둘")
    move, mine = gather._move, {}

    def late(top, moves, why, clear=None):
        if moves and not mine:
            git(lab.hub, "branch", "x")
            mine["x"] = lab.ref(HEADS + "x")
        return move(top, moves, why, clear)
    monkeypatch.setattr(gather, "_move", late)
    got = gather.pull("edge", PC)
    assert got["moved"] == ["y"] and "바뀌었다" in got["kept"]["x"] and got["again"] and lab.ref(HEADS + "x") == mine["x"] and not lab.ref(SHOWN + "x")


def test_a_branch_opened_here_after_the_first_look_is_seen_before_the_write(lab, monkeypatch):
    at = lab.tree("x", "둘")
    gather.pull("edge", PC)
    old = lab.ref(HEADS + "x")
    commit(at, "셋")
    git(lab.hub, "worktree", "add", "-q", "--detach", str(lab.root / "here"))
    prepare = gather._Tx.prepare

    def late(self, moves):
        ok = prepare(self, moves)
        if ok:
            git(lab.root / "here", "checkout", "-q", "x")
        return ok
    monkeypatch.setattr(gather._Tx, "prepare", late)
    got = gather.pull("edge", PC)
    assert got["moved"] == [] and "x" in got["kept"] and lab.ref(HEADS + "x") == old
    assert not list(lab.hub.glob(".git/refs/**/*.lock"))


def test_a_name_that_turns_into_a_folder_is_followed(lab):
    at = lab.tree("a", "둘")
    gather.pull("edge", PC)
    git(at, "branch", "-m", "a", "tmp")
    git(at, "branch", "-m", "tmp", "a/b")
    lab.told()
    got = gather.pull("edge", PC)
    assert (got["dropped"], got["moved"]) == (["a"], ["a/b"]) and lab.ref(HEADS + "a/b") and not lab.ref(HEADS + "a")
    git(at, "branch", "-m", "a/b", "tmp")
    git(at, "branch", "-m", "tmp", "a")
    lab.told()
    got = gather.pull("edge", PC)
    assert (got["dropped"], got["moved"]) == (["a/b"], ["a"])


@pytest.mark.parametrize("had,now", [("a", "a/b"), ("a/b", "a")])
def test_one_branch_is_taken_over_what_we_still_hold_in_its_way(lab, had, now):
    """머지가 행을 집을 때의 「하나 받기」는 통째 받기를 기다리지 않는다."""
    was = git(lab.tree(had, "둘"), "rev-parse", "HEAD").stdout.strip()
    gather.pull("edge", PC)
    lose(lab, had)
    sha = git(lab.tree(now, "셋"), "rev-parse", "HEAD").stdout.strip()
    got = gather.pull("edge", PC, now)
    assert got["sha"] == lab.ref(THEIRS + now) == sha and not lab.ref(THEIRS + had)
    assert kept(lab) == {f"heads/{had}": was}
    gather.pull("edge", PC)
    assert lab.ref(HEADS + now) == sha and not lab.ref(HEADS + had)


def test_a_name_that_cannot_stand_beside_ours_is_kept_out_with_a_reason(lab):
    git(lab.hub, "branch", "a")
    lab.tree("a/b", "둘")
    lab.tree("y", "둘")
    got = gather.pull("edge", PC)
    assert got["moved"] == ["y"] and "겹친다" in got["kept"]["a/b"]


def test_a_branch_deleted_there_stays_if_it_is_open_or_changed_here(lab):
    for n in ("open", "changed"):
        lab.tree(n, "둘")
    gather.pull("edge", PC)
    git(lab.hub, "worktree", "add", "-q", str(lab.root / "here"), "open")
    git(lab.hub, "branch", "-f", "changed", "main")
    for n in ("open", "changed"):
        git(lab.far, "worktree", "remove", "--force", str(lab.root / f"far-{n}"))
        git(lab.far, "branch", "-D", n)
    lab.told()
    got = gather.pull("edge", PC)
    assert not got["dropped"] and "펴져" in got["kept"]["open"] and lab.ref(HEADS + "open") and lab.ref(HEADS + "changed") == lab.first
    assert list(lab.refs(SHOWN)) == [SHOWN + "open"]
    git(lab.hub, "worktree", "remove", str(lab.root / "here"))
    assert gather.pull("edge", PC)["dropped"] == ["open"]


def test_an_emptied_repository_is_not_read_as_all_deleted(lab):
    lab.tree("x", "둘")
    gather.pull("edge", PC)
    before = lab.refs()
    os.rename(lab.far, lab.root / "old")
    lab.far.mkdir()
    init(lab.far)
    with pytest.raises(farside.Failed, match="하나도 없다"):
        gather.pull("edge", PC)
    assert lab.refs() == before


# ── 마지막 한 벌 ────────────────────────────────────────────────────────────

GONE = f"refs/pc/{PC}/gone/"


def kept(lab):
    """남겨 둔 것 — `{자리: sha}`. 때는 뗀다."""
    return {r[len(GONE):].partition("/")[2]: sha for r, sha in lab.refs(GONE).items()}


def lose(lab, *names):
    for n in names:
        if (at := lab.root / f"far-{n.replace('/', '-')}").exists():
            git(lab.far, "worktree", "remove", "--force", str(at))
        git(lab.far, "branch", "-D", n)
    lab.told()


def reclone(lab):
    """작업자의 저장소를 `main` 만 있는 새것으로."""
    os.rename(lab.far, lab.root / "old")
    lab.far.mkdir()
    init(lab.far)
    git(lab.far, "fetch", "-q", str(lab.hub), "main")
    git(lab.far, "reset", "-q", "--hard", "FETCH_HEAD")
    lab.told()


def test_a_reclone_there_keeps_the_last_copies_here(lab, capfd):
    """작업자의 디스크를 갈고 저장소를 다시 놓은 장면. 관제소에 남은 것이 마지막 한 벌이다."""
    want = {}
    for n in range(4):
        want[f"heads/i{n}"] = git(lab.tree(f"i{n}", f"둘{n}"), "rev-parse", "HEAD").stdout.strip()
    git(lab.far, "worktree", "remove", "--force", str(lab.root / "far-i3"))             # 워크트리가 없어 `shown` 도 없다
    git(lab.far, "branch", "same", "main")                                               # 커밋이 `main` 에 있다
    want["wip/edge-i0"] = git(lab.far, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "wip", env=WHO).stdout.strip()
    git(lab.far, "update-ref", "refs/wip/w1/edge-i0", want["wip/edge-i0"])
    lab.told()
    gather.pull("edge", PC)
    assert not lab.ref(HEADS + "i3") and lab.ref(HEADS + "i2")
    reclone(lab)
    got = gather.pull("edge", PC)
    assert sorted(got["dropped"]) == ["i0", "i1", "i2"] and list(lab.refs(HEADS, THEIRS, SHOWN, "refs/wip/")) == [HEADS + "main", THEIRS + "main"]
    assert kept(lab) == {**want, "heads/same": lab.first}                                # 한꺼번에 없어지면 닿는 것도 남긴다
    git(lab.hub, "reflog", "expire", "--expire=now", "--all")
    git(lab.hub, "gc", "-q", "--prune=now")
    assert all(git(lab.hub, "cat-file", "-t", sha).stdout == "commit\n" for sha in want.values())
    err = capfd.readouterr().err
    assert all(f"{name} {sha}" in err for name, sha in want.items()) and err.count(want["heads/i0"]) == 1 and "[모음 w1] edge" in err
    assert got["gone"]["n"] == 6 and len(got["gone"]["last"]) == 5 and "브랜치 5개가 한꺼번에" in got["gone"]["many"]
    again = gather.pull("edge", PC)
    assert again["gone"] == got["gone"] and not again["moved"] and not again["dropped"] and not again["kept"]


def test_what_is_reachable_elsewhere_or_only_rewound_is_not_kept(lab):
    at, two = lab.tree("done", "둘"), lab.tree("lone", "셋")
    lab.tree("also", "넷")
    gather.pull("edge", PC)
    git(at, "reset", "-q", "--hard", lab.first)
    commit(at, "되감고 다시")
    git(lab.hub, "branch", "mine", HEADS + "also")
    gather.pull("edge", PC)
    assert not kept(lab)                                    # 되감기는 안 남긴다
    git(lab.hub, "fetch", "-q", str(lab.far), "done:refs/tags/t")
    sha = git(two, "rev-parse", "HEAD").stdout.strip()
    lose(lab, "done", "also", "lone")
    got = gather.pull("edge", PC)
    assert sorted(got["dropped"]) == ["also", "done", "lone"] and kept(lab) == {"heads/lone": sha}
    assert got["gone"]["n"] == 1 and got["gone"]["last"][0][:2] == ["lone", sha] and got["gone"]["many"] == ""


def test_a_branch_lost_while_the_trees_are_unknown_is_kept_before_it_comes_back(lab):
    old = git(lab.tree("x", "둘"), "rev-parse", "HEAD").stdout.strip()
    gather.pull("edge", PC)
    lose(lab, "x")
    os.unlink(lab.mirror / PC / "trees.json")
    gather.pull("edge", PC)
    assert lab.ref(HEADS + "x") == old and kept(lab) == {"heads/x": old}
    lab.tree("x", "새것")
    assert gather.pull("edge", PC)["moved"] == ["x"] and kept(lab) == {"heads/x": old}


def test_kept_ones_leave_after_thirty_days_and_are_not_branches_of_that_pc(lab):
    old, new = (time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() - d * 86400)) for d in (31, 29))
    lab.tree("x", "둘")
    gather.pull("edge", PC)
    for r in (f"{old}/heads/a", f"{new}/heads/a", f"{new}/heads/x"):
        git(lab.hub, "update-ref", GONE + r, "HEAD")
    lab.tree("a/b", "셋")
    got = gather.pull("edge", PC)
    assert got["moved"] == ["a/b"] and not got["kept"] and set(lab.refs(GONE)) == {f"{GONE}{new}/heads/a", f"{GONE}{new}/heads/x"}
    with pytest.raises(farside.Gone):
        gather.tip("edge", PC, "a")
    with pytest.raises(farside.Failed):
        gather.push("edge", PC, [f"{GONE}{new}/heads/x"])


def test_the_homes_origin_leaves_a_last_copy_too(lab):
    lab.home = PC
    sha = git(lab.tree("x", "둘"), "rev-parse", "HEAD").stdout.strip()
    git(lab.far, "update-ref", "refs/remotes/origin/x", sha)
    lose(lab, "x")
    gather.pull("edge", PC)
    assert lab.ref("refs/remotes/origin/x") == sha and not kept(lab)
    git(lab.far, "update-ref", "-d", "refs/remotes/origin/x")
    gather.pull("edge", PC)
    assert not lab.refs("refs/remotes/") and kept(lab) == {"origin/x": sha}


def test_two_processes_pull_at_once(lab):
    for n in range(4):
        lab.tree(f"i{n}", f"둘{n}")
    code = f"""
import sys; sys.path.insert(0, {WD!r})
import config, gather
config._registry_rows = lambda: [({{"key": "edge", "base": "main", "enabled": 1}}, {{"local_path": {str(lab.hub)!r}}})]
print(gather.pull("edge", "w1")["moved"])
"""
    env = {**WHO, "WATCHDOG_HOME": str(lab.root), "WATCHDOG_MIRROR_DIR": str(lab.mirror), "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ""}
    ps = [subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(3)]
    outs = [p.communicate(timeout=90) for p in ps]
    assert [p.returncode for p in ps] == [0, 0, 0], outs
    assert sum(o.count("'i") for o, _e in outs) == 4            # 옮긴 것은 하나뿐이다
    assert len(lab.refs(SHOWN)) == 4
    with gather._lock("edge", 1), pytest.raises(farside.Failed) as e:
        gather.pull("edge", PC, wait=0)
    assert e.value.code == "busy"


# ── 끊김 ────────────────────────────────────────────────────────────────────

def test_a_cut_in_the_middle_leaves_the_refs_and_no_litter(lab, monkeypatch):
    lab.tree("x", os.urandom(60 << 20))
    git(lab.hub, "config", "fetch.unpackLimit", "1")            # 객체가 적어도 묶음째 받는 길로
    before = lab.refs()
    server = lab.worker.server()
    packs = lab.hub / ".git" / "objects" / "pack"

    def cut():
        until = time.monotonic() + 30
        while time.monotonic() < until and not list(packs.glob("tmp_pack_*")):
            time.sleep(0.001)
        os.unlink(lab.root / "run" / "far" / "w1.sock")
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                if farpipe.__file__.encode() in open(f"/proc/{pid}/cmdline", "rb").read() and str(lab.root).encode() in open(f"/proc/{pid}/cmdline", "rb").read():
                    os.kill(int(pid), 9)
            except OSError:
                pass
    t = threading.Thread(target=cut)
    t.start()
    with pytest.raises(farside.Away):
        gather.pull("edge", PC)
    t.join()
    assert lab.refs() == before and alive(server)
    half = list(packs.glob("tmp_*"))
    assert half
    for p in half:
        os.utime(p, (time.time() - 7200,) * 2)                  # 한 시간이 지난 뒤의 받기가 치운다
    os.symlink("../far.sock", lab.root / "run" / "far" / "w1.sock")
    assert gather.pull("edge", PC)["moved"] == ["x"]
    assert not list(packs.glob("tmp_*"))


def test_only_old_half_packs_that_nobody_holds_are_cleared(lab):
    """git 은 묶음을 닫은 뒤에 색인을 쓰고 이름을 바꾼다 — 안 열려 있어도 갓 적은 것은 다른 git 의 것일 수 있다."""
    lab.tree("x", "둘")
    packs = lab.hub / ".git" / "objects" / "pack"
    packs.mkdir(parents=True, exist_ok=True)
    old, young, held = (packs / n for n in ("tmp_pack_old", "tmp_idx_young", "tmp_rev_held"))
    for p in (old, young, held):
        p.write_bytes(b"x")
    for p in (old, held):
        os.utime(p, (time.time() - 7200,) * 2)
    with open(held, "rb"):
        gather.pull("edge", PC)
    assert not old.exists() and young.exists() and held.exists()


MOVING = f"refs/pc/{PC}/moving/"


class Cut(BaseException):
    """받던 프로세스가 죽은 것 — 뒤처리를 하나도 못 한다."""


def crowd(lab, n):
    """작업자의 브랜치 `n` 개를 새 커밋으로 → 그 커밋. 워크트리는 목록에만 있다."""
    sha = git(lab.far, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", str(random.random()), env=WHO).stdout.strip()
    git(lab.far, "update-ref", "--stdin", input="".join(f"update refs/heads/c{i} {sha}\n" for i in range(n)))
    (lab.mirror / PC).mkdir(parents=True, exist_ok=True)
    (lab.mirror / PC / "trees.json").write_text(json.dumps({"at": "", "repos": {"edge": {"tips": "t", "trees": [{"branch": f"c{i}"} for i in range(n)]}}}))
    return sha


def cut_at(m, nth, stage, sig, sec):
    """`nth` 째 묶음의 `stage` 를 `sec` 초 만에 `sig` 로 끊고 받던 프로세스도 죽은 것으로 한다."""
    done = [0]

    def wrap(name, real):
        def run(self, *a):
            if done[0] != nth or name != stage:
                done[0] += name == "commit"
                return real(self, *a)
            t = threading.Timer(sec, os.killpg, (self.p.pid, sig))
            t.start()
            real(self, *a)
            t.join()
            self.p.wait()
            raise Cut
        return run
    for name in ("prepare", "commit"):
        m.setattr(gather._Tx, name, wrap(name, getattr(gather._Tx, name)))


def both(lab):
    return [gather._under(lab.refs(ns), ns) for ns in (HEADS, SHOWN)]


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL])
def test_a_cut_anywhere_in_a_move_is_healed_by_the_next_pull(lab, monkeypatch, sig):
    """만들기와 옮기기를 두 묶음(표지, 옮기기)의 아무 데서나 끊는다."""
    monkeypatch.setattr(gather, "HEADS_LOCK_SEC", 0)                   # 묵기를 기다리는 것은 따로 잰다
    n, rng = 120, random.Random(7)
    git(lab.hub, "branch", "c0", "main")                                # 원래 있던 이름은 끝까지 우리 것이 아니다
    for turn in range(12):
        sha = crowd(lab, n)
        with monkeypatch.context() as m:
            cut_at(m, int(turn % 4 != 3), ("commit", "prepare")[turn % 3 == 2], sig, rng.uniform(0, 0.012))
            with pytest.raises(Cut):
                gather.pull("edge", PC)
        got = gather.pull("edge", PC)
        heads, shown = both(lab)
        assert {heads[f"c{i}"] for i in range(1, n)} == {shown[f"c{i}"] for i in range(1, n)} == {sha}, (turn, got["kept"])
        assert heads["c0"] == lab.first and "c0" not in shown and set(got["kept"]) == {"c0"}


def test_a_cut_in_a_delete_is_healed_by_the_next_pull(lab, monkeypatch):
    """끊긴 뒤에 `heads` 만 남으면 우리 것인 줄 몰라 영영 안 지운다. 묶인 파일에 든 것과 안 든 것을 섞는다."""
    for turn in range(6):
        crowd(lab, 120)
        gather.pull("edge", PC)
        git(lab.hub, "pack-refs", "--all", "--prune")
        git(lab.hub, "update-ref", "--stdin", input="".join(f"update {HEADS}c{i} {lab.first}\nupdate {SHOWN}c{i} {lab.first}\n" for i in range(40)))
        git(lab.far, "update-ref", "--stdin", input="".join(f"delete refs/heads/c{i}\n" for i in range(1, 120)))
        with monkeypatch.context() as m:
            cut_at(m, 1, "commit", signal.SIGTERM, turn * 0.002)        # 첫 묶음은 `refs/pc/w1/heads` 치우기다
            with pytest.raises(Cut):
                gather.pull("edge", PC)
        gather.pull("edge", PC)
        assert [set(x) for x in both(lab)] == [{"main", "c0"}, {"c0"}]


@pytest.mark.parametrize("was", ["", "main"])
def test_a_half_moved_branch_is_ours_only_if_we_wrote_it_last(lab, was):
    """`heads` 만 옮긴 채 끊긴 장면을 손으로 짓는다. 표지와 값이 같아도 이 PC 의 사람이 만든 것이면 우리 것이 아니다."""
    for name in ("ours", "users"):
        at = lab.tree(name, name)
        sha = git(at, "rev-parse", "HEAD").stdout.strip()
        git(lab.hub, "fetch", "-q", str(lab.far), f"{name}:{THEIRS}{name}")
        git(lab.hub, "update-ref", MOVING + name, sha)
        if was:
            git(lab.hub, "update-ref", SHOWN + name, was)
        if name == "ours":
            git(lab.hub, "update-ref", "-m", "gather w1", HEADS + name, sha)
        else:
            git(lab.hub, "branch", name, THEIRS + name)
    got = gather.pull("edge", PC)
    assert lab.ref(SHOWN + "ours") == lab.ref(HEADS + "ours")
    assert "따로" in got["kept"]["users"] and list(got["kept"]) == ["users"]
    two = commit(lab.root / "far-ours", "셋")
    assert gather.pull("edge", PC)["moved"] == ["ours"] and lab.ref(HEADS + "ours") == two


@pytest.mark.parametrize("who", ["dead", "alive", "other"])
def test_a_lock_file_goes_only_when_its_git_is_dead(lab, monkeypatch, who):
    monkeypatch.setattr(gather, "HEADS_LOCK_SEC", 0)                   # 묵기를 기다리는 것은 따로 잰다
    at = lab.tree("x", "둘")
    gather.pull("edge", PC)
    sha = commit(at, "셋")
    git(lab.hub, "fetch", "-q", str(lab.far), f"x:{THEIRS}x")
    git(lab.hub, "update-ref", MOVING + "x", sha)
    holder = subprocess.Popen(["git", "hash-object", "--stdin"], cwd=lab.hub, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) if who == "alive" else None
    locks = [lab.hub / ".git" / (r + "x.lock") for r in (HEADS, SHOWN)]
    try:
        for p in locks:
            p.write_text((lab.first if who == "other" else sha) + "\n")
        got = gather.pull("edge", PC)
        if who == "dead":
            assert got["moved"] == ["x"] and not got["kept"] and lab.ref(HEADS + "x") == lab.ref(SHOWN + "x") == sha
            return
        assert not got["moved"] and got["again"] and "잠금 파일이 있다" in got["kept"]["x"] and "refs/heads/x.lock" in got["kept"]["x"]
        assert locks[0].exists() and lab.ref(HEADS + "x") != sha
    finally:
        if holder:
            holder.communicate()
    if who == "alive":                                                  # 쥐던 git 이 끝나면 다음 받기가 풀린다
        assert gather.pull("edge", PC)["moved"] == ["x"]


def test_a_lock_in_the_way_of_a_delete_is_told(lab):
    lab.tree("x", "둘")
    gather.pull("edge", PC)
    lose(lab, "x")
    (lab.hub / ".git" / "packed-refs.lock").write_text("")
    got = gather.pull("edge", PC)
    assert "packed-refs.lock" in got["stuck"] and got["again"] and lab.ref(HEADS + "x")
    os.unlink(lab.hub / ".git" / "packed-refs.lock")
    assert gather.pull("edge", PC)["dropped"] == ["x"] and len(lab.refs(GONE)) == 1


def test_a_move_out_of_time_is_told_first_and_killed_later(lab, monkeypatch):
    """시한이 먼저 TERM 을 보내야 git 이 잠금 파일을 치운다."""
    monkeypatch.setattr(gather, "LOCAL_SEC", 0.5)
    tx = gather._Tx(str(lab.hub), "x")
    assert tx.prepare([("refs/heads/n", lab.first, "")]) and (lab.hub / ".git/refs/heads/n.lock").exists()
    tx.p.wait(10)
    tx.close()
    assert tx.p.returncode == -signal.SIGTERM and not (lab.hub / ".git/refs/heads/n.lock").exists()


def test_the_time_limit_ends_the_whole_group(lab, monkeypatch):
    monkeypatch.setitem(os.environ, "PATH", f"{lab.root}/bin:{os.environ['PATH']}")
    (lab.root / "bin").mkdir()
    (lab.root / "bin" / "git").write_text("#!/bin/sh\nsleep 60 &\necho $! > " + str(lab.root / "kid") + "\nwait\n")
    (lab.root / "bin" / "git").chmod(0o755)
    with pytest.raises(TimeoutError):
        gather._run(str(lab.hub), ["status"], sec=1)
    wait(lambda: not alive(int((lab.root / "kid").read_text())), 10)


def test_the_tip_is_asked_now_and_an_absent_branch_is_gone(lab):
    at = lab.tree("x", "둘")
    lab.tree("deep/refs/heads/x", "셋")
    one = commit(at, "넷")
    assert gather.tip("edge", PC, "x") == one == gather.pull("edge", PC, "x")["sha"]
    with pytest.raises(farside.Gone):
        gather.tip("edge", PC, "heads/x")
    with pytest.raises(farside.Gone):
        gather.pull("edge", PC, "none")
    with pytest.raises(farside.Failed):
        gather.tip("edge", PC, "x*")
    os.unlink(lab.root / "run" / "far" / "w1.sock")
    with pytest.raises(farside.Away):
        gather.tip("edge", PC, "x")


# ── 딸려 오는 것과 집 ───────────────────────────────────────────────────────

def test_handoffs_and_snapshots_come_along_and_leave_together(lab):
    for r in ("refs/handoff/i1", "refs/wip/w1/edge", "refs/wip/w2/edge"):
        git(lab.far, "update-ref", r, "HEAD")
    git(lab.hub, "update-ref", "refs/wip/hub1/edge", "HEAD")
    gather.pull("edge", PC)
    assert set(lab.refs("refs/pc/w1/handoff/", "refs/handoff/", "refs/wip/")) == {"refs/pc/w1/handoff/i1", "refs/wip/w1/edge", "refs/wip/hub1/edge"}
    for r in ("refs/handoff/i1", "refs/wip/w1/edge"):
        git(lab.far, "update-ref", "-d", r)
    gather.pull("edge", PC)
    assert set(lab.refs("refs/pc/w1/handoff/", "refs/wip/")) == {"refs/wip/hub1/edge"}


def test_origin_follows_only_the_home(lab):
    for n in ("main", "gone", "mine"):
        git(lab.far, "update-ref", f"refs/remotes/origin/{n}", "HEAD")
    git(lab.far, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    gather.pull("edge", PC)
    assert not lab.refs("refs/remotes/", "refs/pc/w1/origin/")
    lab.home = PC
    gather.pull("edge", PC)
    ns = "refs/remotes/origin/"
    assert set(lab.refs(ns)) == {ns + n for n in ("main", "gone", "mine")}
    two = commit(lab.far, "둘")
    git(lab.hub, "fetch", "-q", str(lab.far))
    git(lab.hub, "update-ref", ns + "mine", two)            # 이 PC 가 스스로 받은 값
    git(lab.hub, "update-ref", ns + "own", two)
    for n in ("gone", "mine"):
        git(lab.far, "update-ref", "-d", ns + n)
    git(lab.far, "update-ref", ns + "main", two)
    got = gather.pull("edge", PC)
    assert lab.refs(ns) == {ns + n: two for n in ("main", "mine", "own")}
    assert got["base"] == "" and lab.ref(HEADS + "main") == two and (lab.hub / "a").read_text() == "둘"


def test_the_homes_origin_never_takes_back_what_this_pc_fetched(lab):
    """집이 다른 PC 여도 이 PC 는 원격을 스스로 받는다. 그 값이 더 새것이면 집의 옛 값으로 안 되돌린다."""
    lab.home, ref = PC, "refs/remotes/origin/main"
    git(lab.far, "update-ref", ref, "HEAD")
    gather.pull("edge", PC)
    two, three = commit(lab.far, "둘"), commit(lab.far, "셋")
    git(lab.hub, "fetch", "-q", str(lab.far))
    git(lab.hub, "update-ref", ref, three)                  # 이 PC 가 스스로 받은 값
    gather.pull("edge", PC)
    assert lab.ref(ref) == three                            # 집의 값은 그대로다
    git(lab.far, "update-ref", ref, two)
    gather.pull("edge", PC)
    assert lab.ref(ref) == three                            # 집이 움직였어도 여기 것보다 옛것이다
    git(lab.far, "update-ref", ref, commit(lab.far, "넷"))
    git(lab.hub, "fetch", "-q", str(lab.far))
    gather.pull("edge", PC)
    assert lab.ref(ref) == lab.ref(ref, repo=lab.far)       # 집이 앞서면 따라간다
    git(lab.far, "update-ref", ref, two)
    gather.pull("edge", PC)
    assert lab.ref(ref) == two                              # 우리가 적은 값 그대로면 원격이 되감긴 것도 따라간다


def test_the_homes_origin_is_not_lost_when_the_rest_of_a_pull_fails(lab, monkeypatch):
    """`origin/*` 는 「지난 받기 뒤에 바뀐 것」만 옮긴다 — 받아 놓고 옮기기 전에 지면 다음에는 바뀐 것이 없다."""
    lab.home, ref = PC, "refs/remotes/origin/main"
    git(lab.far, "update-ref", ref, commit(lab.far, "둘"))
    with monkeypatch.context() as m:
        def fail(*a, **k):
            raise farside.Failed("그 뒤가 졌다")
        m.setattr(gather, "_show", fail)
        with pytest.raises(farside.Failed):
            gather.pull("edge", PC)
    gather.pull("edge", PC)
    assert lab.ref(ref) == lab.ref(ref, repo=lab.far)


# ── 기준 브랜치 ─────────────────────────────────────────────────────────────

@pytest.fixture
def pair(tmp_path):
    """기준 브랜치가 한 커밋 뒤인 저장소와 그 커밋."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    init(a)
    commit(a, "하나")
    git(tmp_path, "clone", "-q", str(a), str(b))
    new = commit(a, "둘")
    git(b, "fetch", "-q", "origin")
    return b, new


def base_of(repo):
    return git(repo, "rev-parse", "main").stdout.strip()


def test_the_base_moves_forward_where_it_is_open_and_where_it_is_not(pair, tmp_path):
    repo, new = pair
    git(repo, "worktree", "add", "-q", "-b", "x", str(tmp_path / "x"))
    assert gather.follow_base(str(tmp_path / "x"), "main", new) == "" and base_of(repo) == new and (repo / "a").read_text() == "둘"
    assert git(repo, "status", "--porcelain").stdout == ""
    git(repo, "checkout", "-q", "-B", "y", "HEAD~1")
    git(repo, "branch", "-f", "main", "HEAD")
    assert gather.follow_base(str(repo), "main", new) == "" and base_of(repo) == new
    git(repo, "branch", "-D", "main")
    assert gather.follow_base(str(repo), "main", new) == "" and base_of(repo) == new


def _dirty(repo, tmp):
    (repo / "a").write_text("손댐")


def _in_the_way(repo, tmp):
    git(repo, "rm", "-q", "a")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")


def _merging(repo, tmp):
    (repo / ".git" / "MERGE_HEAD").write_text(base_of(repo))


def _twice(repo, tmp):
    git(repo, "worktree", "add", "-q", "-f", str(tmp / "two"), "main")


@pytest.mark.parametrize("how,why", [(_dirty, "커밋 안 한"), (_in_the_way, "집에 없는 커밋이 1개"), (_merging, "하던 git 작업"), (_twice, "2곳")])
def test_the_base_stays_with_a_reason(pair, tmp_path, how, why):
    repo, new = pair
    how(repo, tmp_path)
    before, files = base_of(repo), (repo / "a").read_text() if (repo / "a").exists() else None
    assert why in gather.follow_base(str(repo), "main", new) and base_of(repo) == before
    assert ((repo / "a").read_text() if (repo / "a").exists() else None) == files


def test_the_base_of_a_new_empty_repository_is_checked_out(pair, tmp_path):
    src, new = pair
    repo = tmp_path / "new"
    repo.mkdir()
    init(repo)
    assert "아직" in gather.follow_base(str(repo), "main", new)
    git(repo, "fetch", "-q", str(src), "refs/remotes/origin/main:refs/pc/hub1/heads/main")
    assert gather.follow_base(str(repo), "main", new) == "" and base_of(repo) == new
    assert (repo / "a").read_text() == "둘" and git(repo, "status", "--porcelain").stdout == ""


def test_an_untracked_file_in_the_way_is_not_overwritten(pair, tmp_path):
    src, new = pair
    repo = tmp_path / "new"
    repo.mkdir()
    init(repo)
    git(repo, "fetch", "-q", str(src), "refs/remotes/origin/main:refs/pc/hub1/heads/main")
    (repo / "a").write_text("내 것")
    assert "못 당겼다" in gather.follow_base(str(repo), "main", new) and (repo / "a").read_text() == "내 것"


# ── 보내기와 띄우기 직전 ────────────────────────────────────────────────────

def test_push_lands_only_under_the_senders_name(lab):
    two = commit(lab.hub, "둘")
    git(lab.hub, "update-ref", "refs/pc/w2/heads/x", two)
    got = gather.push("edge", PC, ["refs/heads/main", "refs/pc/w2/heads/x"])
    assert got == {"refs/pc/hub1/heads/main": two, "refs/pc/w2/heads/x": two} == lab.refs("refs/pc/", repo=lab.far)
    assert lab.ref(HEADS + "main", repo=lab.far) == lab.first
    git(lab.hub, "update-ref", "refs/pc/w2/heads/x", lab.first)     # 되감은 것도 간다
    gather.push("edge", PC, ["refs/pc/w2/heads/x"])
    assert lab.ref("refs/pc/w2/heads/x", repo=lab.far) == lab.first
    for bad in ("refs/heads/none", "refs/tags/x", "HEAD"):
        with pytest.raises(farside.Failed):
            gather.push("edge", PC, [bad])


def test_lead_sends_the_homes_base_and_asks_once(lab, monkeypatch):
    calls = []

    def call(pc, name, args, timeout):
        calls.append((pc, name, args))
        return {"why": gather.follow_base(str(lab.far), "main", args["sha"])}
    monkeypatch.setattr(errand, "call", call)
    assert gather.lead("edge", PC) == "" and not calls              # 이미 같다
    two = commit(lab.hub, "둘")
    assert gather.lead("edge", PC) == "" and calls == [(PC, "base", {"repo": "edge", "sha": two})]
    assert lab.ref(HEADS + "main", repo=lab.far) == two and (lab.far / "a").read_text() == "둘"
    commit(lab.hub, "셋")
    (lab.far / "a").write_text("손댐")
    assert "커밋 안 한" in gather.lead("edge", PC)
    lab.home = PC
    assert gather.lead("edge", PC) == "" and len(calls) == 2


def test_lead_uses_the_last_base_when_the_home_is_away(lab, monkeypatch):
    monkeypatch.setattr(errand, "call", lambda pc, name, args, timeout: {})
    lab.home = "w9"
    assert "w9" in gather.lead("edge", PC)                          # 한 번도 못 받았다
    two = commit(lab.hub, "둘")
    git(lab.hub, "update-ref", "refs/pc/w9/heads/main", two)
    assert "마지막으로 받은" in gather.lead("edge", PC)
    assert lab.ref("refs/pc/w9/heads/main", repo=lab.far) == two


@pytest.mark.parametrize("code,kind", [("away", farside.Away), ("version", farside.Failed)])
def test_lead_tells_away_from_the_rest(lab, monkeypatch, code, kind):
    def call(*_a, **_kw):
        raise errand.Refused(code, "까닭")
    monkeypatch.setattr(errand, "call", call)
    commit(lab.hub, "둘")
    with pytest.raises(kind) as e:
        gather.lead("edge", PC)
    assert e.value.code == code
    os.unlink(lab.root / "run" / "far" / "w1.sock")
    with pytest.raises(farside.Away):
        gather.lead("edge", PC)


def test_a_snapshot_of_another_pc_goes_under_that_pcs_name(lab):
    git(lab.hub, "update-ref", "refs/wip/w2/i1-가", lab.first)
    assert gather.push("edge", PC, ["refs/wip/w2/i1-가"]) == {"refs/pc/w2/wip/i1-가": lab.first}
    assert lab.ref("refs/pc/w2/wip/i1-가", repo=lab.far) == lab.first and not lab.refs("refs/wip", repo=lab.far)


# ── 옮기기 ──────────────────────────────────────────────────────────────────

def test_seat_moves_a_branch_only_forward_and_only_when_nobody_holds_it(lab):
    top, one = str(lab.hub), lab.first
    two = commit(lab.hub, "둘")
    git(lab.hub, "reset", "-q", "--hard", one)
    assert gather.seat(top, "i1", one, "main") == "" and lab.ref(HEADS + "i1") == one
    assert gather.seat(top, "i1", two, "main") == "" and lab.ref(HEADS + "i1") == two
    assert "다른 커밋" in gather.seat(top, "i1", one, "main") and lab.ref(HEADS + "i1") == two
    assert "겹친다" in gather.seat(top, "i1/x", one, "main")
    git(lab.hub, "worktree", "add", "-q", str(lab.root / "other"), "i1")
    assert "펴져 있다" in gather.seat(top, "i1", one, "main") and "펴져 있다" in gather.seat(top, "i1", two, "main") and lab.ref(HEADS + "i1") == two
    git(lab.hub, "switch", "-q", "--detach")
    assert ["기준 브랜치" in gather.seat(top, "main", x, "main") for x in (one, two)] == [True, True] and lab.ref(HEADS + "main") == one


def _was_w2s(lab, sha):
    """`w2` 에서 받아 옮겨 둔 브랜치."""
    for ref in (HEADS + "i1", "refs/pc/w2/heads/i1", "refs/pc/w2/shown/i1", "refs/pc/w2/moving/i1"):
        git(lab.hub, "update-ref", ref, sha)


def test_a_branch_follows_the_pc_it_was_handed_to(lab):
    at = lab.tree("i1")
    _was_w2s(lab, lab.first)
    two = commit(at, "새 PC 에서 더 한 것")
    assert gather.pull("edge", PC)["moved"] == [] and lab.ref(HEADS + "i1") == lab.first       # 넘기기 전에는 남의 것이다
    assert gather.hand_over("edge", "i1", "w2", PC) == ""
    assert not lab.refs("refs/pc/w2/shown", "refs/pc/w2/moving") and lab.ref(SHOWN + "i1") == lab.first
    assert gather.pull("edge", PC)["moved"] == ["i1"] and lab.ref(HEADS + "i1") == two and lab.ref("refs/pc/w2/heads/i1") == lab.first
    assert gather.hand_over("edge", "i1", "w2", PC) == "" and gather.pull("edge", "w1")["dropped"] == []


def test_a_branch_the_person_moved_is_not_handed_over(lab):
    lab.tree("i1")
    _was_w2s(lab, lab.first)
    two = commit(lab.hub, "사람의 것")
    git(lab.hub, "update-ref", HEADS + "i1", two)
    for _ in range(2):                              # 표지를 지운 뒤에 다시 물어도 같은 말이다
        assert "따로 옮긴" in gather.hand_over("edge", "i1", "w2", PC) and not lab.ref(SHOWN + "i1") and lab.ref(HEADS + "i1") == two
    assert gather.hand_over("edge", "i1", "w2", "") == ""


def test_handing_over_waits_until_the_new_pc_has_it(lab):
    _was_w2s(lab, lab.first)
    assert "못 받았다" in gather.hand_over("edge", "i1", "w2", PC) and lab.ref("refs/pc/w2/shown/i1") == lab.first
    assert gather.hand_over("edge", "i1", "w2", "") == "" and not lab.refs("refs/pc/w2/shown") and lab.ref(HEADS + "i1") == lab.first


# ── 느린 선 ─────────────────────────────────────────────────────────────────

class Line:
    """관제소의 소켓과 작업자 사이의 느린 선. `rate` 는 1초에 나르는 바이트이고 0 이면 그대로 흐른다."""

    def __init__(self, lab):
        self.rate, at = 0, lab.root / "run" / "far"
        os.unlink(at / "w1.sock")
        self.to = str(lab.root / "run" / "far.sock")
        self.ear = socket.socket(socket.AF_UNIX)
        self.ear.bind(str(at / "w1.sock"))
        self.ear.listen()
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                here, there = self.ear.accept()[0], socket.socket(socket.AF_UNIX)
                there.connect(self.to)
            except OSError:
                return
            for a, b in ((here, there), (there, here)):
                threading.Thread(target=self.flow, args=(a, b), daemon=True).start()

    def flow(self, a, b):
        try:
            while data := a.recv(1 << 14):
                if self.rate:
                    time.sleep(len(data) / self.rate)
                b.sendall(data)
            b.shutdown(socket.SHUT_WR)
        except OSError:
            for x in (a, b):
                try:
                    x.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


@pytest.fixture
def line(lab, monkeypatch):
    monkeypatch.setattr(gather, "_slow", {})
    monkeypatch.setattr(errand, "call", lambda pc, name, args, timeout: {"why": gather.follow_base(str(lab.far), "main", args["sha"])})
    line = Line(lab)
    yield line
    line.ear.close()


def ahead(lab, f, now):
    """다리가 미리 보내기를 마칠 때까지."""
    now[0] += 1
    drive(f, now, lambda: f.row.get("edge", {}).get("send") == "" and f.row["edge"]["at"] and not f.sends["edge"].job)


def test_a_launch_gives_up_in_time_and_the_bridge_sends_ahead(lab, line):
    """큰 커밋이 느린 선에 걸린 장면. 띄우기는 시한 안에 물러나고, 다리가 미리 보낸 뒤에는 같은 선에서도 곧바로 맞춘다."""
    old, big = lab.first, commit(lab.hub, os.urandom(20 << 20))
    line.rate = 1 << 20
    at = time.monotonic()
    with pytest.raises(farside.Away, match="기준 브랜치를 보내는 중"):
        gather.lead("edge", PC, sec=2)
    assert time.monotonic() - at < 6                        # 시한과 git 을 끝내는 몇 초
    at = time.monotonic()
    with pytest.raises(farside.Away, match="기준 브랜치를 보내는 중"):
        gather.lead("edge", PC, sec=2)                      # 뒤에 선 이슈는 시한을 또 쓰지 않는다
    assert time.monotonic() - at < 1.5 and lab.ref(HEADS + "main", repo=lab.far) == old
    line.rate, f, now = 0, gather.Follow(PC, lambda: None), [100.0]
    lab.told()
    f.turn(now[0], True)
    ahead(lab, f, now)
    assert lab.ref("refs/pc/hub1/heads/main", repo=lab.far) == big and lab.ref(HEADS + "main", repo=lab.far) == old    # 놓기만 한다
    gather._slow.clear()
    line.rate = 1 << 20
    assert gather.lead("edge", PC, sec=10) == "" and lab.ref(HEADS + "main", repo=lab.far) == big


def test_a_launch_behind_another_sender_is_told_so(lab, line):
    commit(lab.hub, "둘")
    at = time.monotonic()
    with gather._lock(f"edge.{PC}", 1), pytest.raises(farside.Failed, match="기준 브랜치를 보내는 중") as e:
        gather.lead("edge", PC, sec=4)
    assert e.value.code == "busy" and time.monotonic() - at < 3


def test_the_whole_call_has_one_limit(lab, line, monkeypatch):
    lab.tree("x", os.urandom(20 << 20))
    line.rate = 1 << 20
    at = time.monotonic()
    with pytest.raises(farside.Away):
        gather.pull("edge", PC, "x", sec=2)
    with gather._lock("edge", 1), pytest.raises(farside.Failed) as e:
        gather.pull("edge", PC, "x", sec=0.5)
    assert e.value.code == "busy" and time.monotonic() - at < 8

    def call(pc, name, args, timeout):
        assert timeout <= 1.5
        time.sleep(timeout)
        raise errand.Unsure(name, timeout, "답이 없다")
    monkeypatch.setattr(errand, "call", call)
    line.rate = 0
    commit(lab.hub, "둘")
    with pytest.raises(farside.Away, match="따라가는 중"):
        gather.lead("edge", PC, sec=1.5)


def test_the_bridge_sends_ahead_only_what_moved(lab, line, monkeypatch):
    sent, push, runs, run = [], gather.push, [], gather._run
    monkeypatch.setattr(gather, "push", lambda key, pc, refs, sec: sent.append((refs, sec)) or push(key, pc, refs, sec=sec))
    monkeypatch.setattr(gather, "_run", lambda *a, **k: runs.append(a) or run(*a, **k))
    f, now = gather.Follow(PC, lambda: None), [100.0]
    lab.told()
    f.turn(now[0], True)
    ahead(lab, f, now)
    assert sent == [(["refs/heads/main"], gather.FETCH_SEC)]
    runs.clear()
    for _ in range(20):
        now[0] += 1
        f.turn(now[0], True)
    assert len(sent) == 1 and not runs                      # 안 움직이면 git 도 안 부른다
    two = commit(lab.hub, "둘")
    now[0] += 1
    f.turn(now[0], True)
    assert f.row["edge"]["send"] == gather.SENDING and not f.row["edge"]["busy"]
    ahead(lab, f, now)
    assert len(sent) == 2 and lab.ref("refs/pc/hub1/heads/main", repo=lab.far) == two
    os.unlink(lab.root / "run" / "far" / "w1.sock")
    commit(lab.hub, "셋")
    now[0] += 1
    drive(f, now, lambda: f.row["edge"]["send"] not in ("", gather.SENDING))
    assert f.sends["edge"].pause == gather.AGAIN_MIN_SEC
    lab.home = PC                                           # 그 PC 가 집이면 보낼 것이 없다
    lab.told(tips="u")
    now[0] += gather.SWEEP_SEC
    n = len(sent)
    f.turn(now[0], True)
    assert len(sent) == n and not f.sends["edge"].job


def test_who_is_home(lab, monkeypatch):
    import config
    monkeypatch.setattr(config, "MERGE_REPOS", {"edge": {"path": "/x"}, "far": {"home": PC}})
    assert (gather.home("edge"), gather.home("far"), gather.home("none")) == ("", PC, "")
    assert gather.is_home("edge") and not gather.is_home("far")
    monkeypatch.setattr(owner, "worker", lambda: True)
    monkeypatch.setattr(owner, "pc_name", lambda: PC)
    assert gather.is_home("far") and not gather.is_home("edge")
    monkeypatch.setattr(owner, "pc_name", lambda: "")
    with pytest.raises(farside.Failed):
        gather.is_home("edge")
    monkeypatch.setattr(config, "_registry_rows", lambda: None)
    with pytest.raises(farside.Failed):
        gather.home("none")


# ── 따라가기 ────────────────────────────────────────────────────────────────

def drive(f, now, until, sec=30):
    """`until()` 까지 돌린다. 시계는 `now[0]` 이다."""
    end = time.monotonic() + sec
    while not until():
        assert time.monotonic() < end, f.row
        f.turn(now[0], True)
        time.sleep(0.01)
        now[0] += 0.01


def test_follow_pulls_what_changed_and_backs_off(lab, monkeypatch):
    calls, fail, lost, now = [], [], [], [100.0]

    def pull(key, pc, wait):
        calls.append(key)
        if fail:
            raise fail[0]
        return {"kept": {"x": "까닭"}, "base": "따라간 까닭", "gone": {"n": 1}, "stuck": "", "again": lost.pop() if lost else False}
    monkeypatch.setattr(gather, "pull", pull)
    monkeypatch.setattr(gather, "push", lambda key, pc, refs, sec: {})
    f = gather.Follow(PC, lambda: None)
    assert f.turn(now[0], False) == float("inf") and not calls
    f.turn(now[0], True)
    assert not calls                                                # 아직 목록이 안 왔다
    now[0] += 1
    lab.told()
    drive(f, now, lambda: f.row.get("edge", {}).get("at"))
    assert calls == ["edge"] and not f.row["edge"]["busy"]
    assert {k: f.row["edge"][k] for k in ("kept", "base", "gone")} == {"kept": {"x": "까닭"}, "base": "따라간 까닭", "gone": {"n": 1}}     # 답이 칸마다 선다
    now[0] += 5
    f.turn(now[0], True)
    assert calls == ["edge"]
    good = (lab.mirror / PC / "trees.json").read_text()
    (lab.mirror / PC / "trees.json").write_text(json.dumps({"repos": {}, "lost": {"edge": "git 이 졌다"}}))
    now[0] += 1
    f.turn(now[0], True)
    assert "git 이 졌다" in f.row["edge"]["why"] and f.row["edge"]["at"]     # 받아 둔 것은 그대로다
    (lab.mirror / PC / "trees.json").write_text('{"repos": {}}')
    now[0] += 1
    f.turn(now[0], True)
    assert f.row == {}
    (lab.mirror / PC / "trees.json").write_text(good)
    now[0] += 1
    drive(f, now, lambda: f.row.get("edge", {}).get("at") and not f.row["edge"]["busy"])
    calls.pop()
    lab.told(tips="u")
    now[0] += 1
    drive(f, now, lambda: len(calls) == 2 and not f.row["edge"]["busy"])
    lost.append(True)
    now[0] += gather.SWEEP_SEC                                      # 바뀐 것이 없어도 한 번
    drive(f, now, lambda: len(calls) == 3 and not f.row["edge"]["busy"])
    now[0] += gather.AGAIN_MIN_SEC                                  # 겹쳐서 못 옮긴 것은 곧 다시
    drive(f, now, lambda: len(calls) == 4 and not f.row["edge"]["busy"])
    calls.pop()
    fail.append(farside.Away("끊겼다"))
    lab.told(tips="v")
    now[0] += 1
    waits = []
    for n in range(4, 13):
        drive(f, now, lambda: len(calls) >= n and not f.row["edge"]["busy"])
        waits.append(f.all["edge"].pause)
        now[0] = f.all["edge"].due
    assert waits == [5, 10, 20, 40, 80, 160, 300, 300, 300] and f.row["edge"]["why"] == "끊겼다"
    f.turn(now[0] - 200, False)
    fail.clear()
    now[0] -= 200                                                   # 새로 이어지면 안 기다린다
    drive(f, now, lambda: len(calls) == 13 and not f.row["edge"]["busy"])
    assert f.row["edge"]["why"] == ""


# ── 재검토에서 나온 좁은 길 ─────────────────────────────────────────────────

def head(at):
    return git(at, "rev-parse", "HEAD").stdout.strip()


def reach(lab, sha):
    """그 커밋에 닿는 ref 들. 없으면 마지막 한 벌을 잃은 것이다."""
    out = subprocess.run(["git", "for-each-ref", "--contains", sha, "--format=%(refname)"], cwd=lab.hub, capture_output=True, text=True)
    return out.stdout.split()


@pytest.mark.parametrize("tree", [True, False])
def test_a_value_this_pull_rewinds_does_not_count_as_staying(lab, tree):
    """`a` → `a/b` 로 `a` 를 먼저 치울 때 `a` 를 품은 `z` 는 곧 되감긴다."""
    at = lab.tree("a", "둘")
    a = head(at)
    z = lab.tree("z")
    git(z, "reset", "-q", "--hard", a)
    commit(z, "셋")
    if not tree:
        git(lab.far, "worktree", "remove", "--force", str(at))
    lab.told()
    gather.pull("edge", PC)
    git(z, "reset", "-q", "--hard", lab.first)
    commit(z, "딴")
    lose(lab, "a")
    lab.tree("a/b", "넷")
    gather.pull("edge", PC)
    assert reach(lab, a)


def test_an_old_gone_of_the_same_commit_counts_from_the_new_loss(lab, monkeypatch):
    a = head(lab.tree("x", "둘"))
    gather.pull("edge", PC)
    old = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() - 29.9 * 86400))
    git(lab.hub, "update-ref", f"{GONE}{old}/heads/x", a)
    lose(lab, "x")
    gather.pull("edge", PC)
    assert kept(lab) == {"heads/x": a} and not lab.refs(GONE + old)
    real = time.time
    monkeypatch.setattr(gather.time, "time", lambda: real() + 86400)
    gather.pull("edge", PC)
    assert reach(lab, a)


def test_a_repo_set_to_prune_does_not_drop_before_we_keep(lab):
    git(lab.hub, "config", "fetch.prune", "true")
    at = lab.tree("x", "둘")
    a = head(at)
    git(lab.far, "worktree", "remove", "--force", str(at))
    lab.told()
    gather.pull("edge", PC)
    lose(lab, "x")
    lab.tree("new", "새")
    got = gather.pull("edge", PC)
    assert kept(lab) == {"heads/x": a} and not got["stuck"]


@pytest.mark.parametrize("tree", [True, False])
def test_names_made_again_after_a_reclone_keep_the_old_ends(lab, tree):
    want = {n: head(lab.tree(f"i{n}", f"둘{n}")) for n in range(7)}
    if not tree:
        git(lab.far, "worktree", "remove", "--force", str(lab.root / "far-i0"))
        lab.told()
    gather.pull("edge", PC)
    reclone(lab)
    git(lab.far, "worktree", "add", "-q", "-b", "i0", str(lab.root / "again"))
    lab.told()
    gather.pull("edge", PC)
    assert kept(lab) == {f"heads/i{n}": sha for n, sha in want.items()}


def test_a_name_with_new_work_after_most_were_lost_keeps_the_old_end(lab):
    """한꺼번에 없어진 차례면 새 일이 있는 끝이 덮어도 남긴다."""
    want = {n: head(lab.tree(f"i{n}", f"둘{n}")) for n in range(7)}
    gather.pull("edge", PC)
    reclone(lab)
    git(lab.far, "worktree", "add", "-q", "-b", "i0", str(lab.root / "again"))
    commit(lab.root / "again", "새 일")
    lab.told()
    gather.pull("edge", PC)
    assert kept(lab)["heads/i0"] == want[0]


@pytest.mark.parametrize("how", ["one", "all"])
def test_a_name_started_over_from_the_base_keeps_the_old_end(lab, how):
    a = head(lab.tree("x", "둘"))
    gather.pull("edge", PC, "x")
    reclone(lab)
    git(lab.far, "worktree", "add", "-q", "-b", "x", str(lab.root / "again"))
    lab.told()
    gather.pull("edge", PC, *(["x"] if how == "one" else []))
    assert lab.ref(HEADS + "x") == lab.first and kept(lab) == {"heads/x": a} and reach(lab, a)


@pytest.mark.parametrize("how", ["one", "all"])
def test_a_name_started_over_from_a_base_only_that_pc_has_keeps_the_old_end(lab, how):
    """새 끝이 이 PC 에 아직 없으면 받은 뒤에야 안다."""
    lab.home = PC
    at = lab.tree("x", "둘")
    a = head(at)
    gather.pull("edge", PC)
    commit(lab.far, "앞으로")
    git(at, "reset", "-q", "--hard", "main")
    lab.told()
    gather.pull("edge", PC, *(["x"] if how == "one" else []))
    assert kept(lab) == {"heads/x": a}


@pytest.mark.parametrize("how", ["one", "all"])
def test_an_ordinary_rebase_keeps_nothing(lab, how):
    at = lab.tree("x", "둘")
    gather.pull("edge", PC)
    git(at, "reset", "-q", "--hard", lab.first)
    commit(at, "다시")
    lab.told()
    gather.pull("edge", PC, *(["x"] if how == "one" else []))
    assert lab.ref(THEIRS + "x") == head(at) and not lab.refs(GONE)


def snap(lab, at, name, n=0):
    """작업자의 `wipsnap` 이 떠 둔 꼴."""
    said = f"wip: {name}\n\n{json.dumps({'path': str(at), 'n': n})}\n"
    sha = git(lab.far, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", said, env=WHO).stdout.strip()
    git(lab.far, "update-ref", f"refs/wip/{PC}/{name}", sha)
    lab.told()
    return sha


def unsnap(lab, name):
    git(lab.far, "update-ref", "-d", f"refs/wip/{PC}/{name}")
    lab.told()


def test_a_snapshot_removed_by_its_pc_is_not_a_loss(lab):
    """커밋하거나 치우면 `wipsnap` 이 ref 를 지운다. 워크트리는 목록에 그대로 있다."""
    at = lab.tree("x", "둘")
    for i in range(3):
        snap(lab, at, "far-x", i)
        gather.pull("edge", PC)
        unsnap(lab, "far-x")
        commit(at, f"c{i}")
        got = gather.pull("edge", PC)
        assert not lab.refs("refs/wip/") and not got["gone"]


@pytest.mark.parametrize("why", ["tree_gone", "list_unknown", "reclone"])
def test_a_snapshot_lost_otherwise_is_kept(lab, why):
    at = lab.tree("x", "둘")
    for n in range(MANY := 6):
        lab.tree(f"i{n}", f"둘{n}")
    sha = snap(lab, at, "far-x")
    gather.pull("edge", PC)
    if why == "tree_gone":
        git(lab.far, "worktree", "remove", "--force", str(at))
        unsnap(lab, "far-x")
    elif why == "list_unknown":
        unsnap(lab, "far-x")
        os.unlink(lab.mirror / PC / "trees.json")
    else:
        reclone(lab)
        git(lab.far, "worktree", "add", "-q", "-b", "x", str(at.with_name("again")))
        lab.told()
    gather.pull("edge", PC)
    assert kept(lab)["wip/far-x"] == sha and MANY


def test_the_status_names_lost_branches_before_snapshots(lab):
    at = lab.tree("x", "둘")
    lab.tree("y", "셋")
    for n in range(6):
        snap(lab, lab.root / f"없는-{n}", f"w{n}")
    gather.pull("edge", PC)
    for n in range(6):
        unsnap(lab, f"w{n}")
    lose(lab, "y")
    got = gather.pull("edge", PC)
    assert got["gone"]["n"] == 7 and got["gone"]["last"][0][0] == "y"


def test_a_stale_packed_refs_new_is_told_and_nothing_is_tried_one_by_one(lab, monkeypatch):
    crowd(lab, 8)
    gather.pull("edge", PC)
    git(lab.hub, "pack-refs", "--all", "--prune")
    git(lab.far, "update-ref", "--stdin", input="".join(f"delete refs/heads/c{i}\n" for i in range(1, 8)))
    at = lab.hub / ".git" / "packed-refs.new"
    at.write_text("")
    moves, move = [], gather._move
    monkeypatch.setattr(gather, "_move", lambda top, ms, *a, **k: moves.append(ms) or move(top, ms, *a, **k))
    got = gather.pull("edge", PC)
    assert "packed-refs.new" in got["stuck"] and got["again"] and len(moves) <= 4, moves
    at.unlink()
    gather.pull("edge", PC)
    assert [set(x) for x in both(lab)] == [{"main", "c0"}, {"c0"}]


def test_a_young_lock_of_a_branch_is_not_cleared_even_without_a_git(lab):
    """git 이 아닌 이름의 프로그램(JGit, libgit2)이 쥐었을 수 있다."""
    at = lab.tree("x", "둘")
    gather.pull("edge", PC)
    sha = commit(at, "셋")
    git(lab.hub, "fetch", "-q", str(lab.far), f"x:{THEIRS}x")
    git(lab.hub, "update-ref", MOVING + "x", sha)
    lock = lab.hub / ".git" / (HEADS + "x.lock")
    lock.write_text("")
    got = gather.pull("edge", PC)
    assert lock.exists() and not got["moved"] and "x.lock" in got["kept"]["x"]
    os.utime(lock, (time.time() - 600,) * 2)
    assert gather.pull("edge", PC)["moved"] == ["x"] and not lock.exists()


def test_a_silent_pc_is_waited_for_once_not_per_issue(lab, line):
    """받기만 하고 답이 없는 선. 같은 차례의 다음 이슈는 시한을 또 안 쓴다."""
    commit(lab.hub, "둘")
    at = lab.root / "run" / "far" / "w1.sock"
    line.ear.close()
    os.unlink(at)
    with socket.socket(socket.AF_UNIX) as mute:
        mute.bind(str(at))
        mute.listen()
        with pytest.raises(farside.Away):
            gather.lead("edge", PC, sec=2)
        began = time.monotonic()
        with pytest.raises(farside.Away, match="답이 안 온다"):
            gather.lead("edge", PC, sec=2)
        assert time.monotonic() - began < 1


def test_a_registry_that_could_not_be_read_is_read_again(lab, monkeypatch):
    lab.told()
    f, real = gather.Follow(PC, lambda: None), gather.rows

    def busy():
        raise gather.Failed("바쁘다")
    monkeypatch.setattr(gather, "rows", busy)
    f.turn(100.0, True)
    monkeypatch.setattr(gather, "rows", real)
    monkeypatch.setattr(gather, "pull", lambda *a, **k: {})
    monkeypatch.setattr(gather, "push", lambda *a, **k: {})
    monkeypatch.setattr(f, "_took", lambda *a: None)
    f.turn(102.0, True)
    assert "edge" in f.repos



# ── 받기 앞에서 가릴 수 없는 덮기 ────────────────────────────────────────────

def cut_after_fetch(m):
    """받아서 덮은 바로 뒤에 프로세스가 죽는다."""
    fetch = gather._fetch

    def run(*a, **k):
        fetch(*a, **k)
        raise Cut
    m.setattr(gather, "_fetch", run)


@pytest.mark.parametrize("how", ["one", "all"])
def test_a_cut_between_the_overwrite_and_the_judging_leaves_a_ref(lab, monkeypatch, how):
    """새 끝이 이 PC 에 아직 없으면 새 일이 없는 끝인지 받은 뒤에야 안다."""
    lab.home = PC
    at = lab.tree("x", "둘")
    a = head(at)
    gather.pull("edge", PC)
    commit(lab.far, "앞으로")
    git(at, "reset", "-q", "--hard", "main")
    lab.told()
    with monkeypatch.context() as m:
        cut_after_fetch(m)
        with pytest.raises(Cut):
            gather.pull("edge", PC, *(["x"] if how == "one" else []))
    assert lab.ref(THEIRS + "x") == head(at) and reach(lab, a)
    gather.pull("edge", PC)
    assert lab.ref(HEADS + "x") == head(at) and reach(lab, a)


def test_one_branch_behind_a_base_we_have_not_taken_keeps_the_old_end(lab):
    """새 끝이 그 PC 의 기준 브랜치의 조상인데 그 기준 브랜치는 하나 받기가 안 가져온다."""
    lab.home = PC
    at = lab.tree("x", "둘")
    a = head(at)
    gather.pull("edge", PC)
    commit(lab.far, "앞으로")
    commit(lab.far, "더")
    git(at, "reset", "-q", "--hard", "main~1")
    lab.told()
    gather.pull("edge", PC, "x")
    assert kept(lab) == {"heads/x": a}


@pytest.mark.parametrize("how", ["one", "all"])
def test_a_rewind_is_kept_when_the_base_is_at_another_worker(lab, how):
    """집의 기준 브랜치가 어디까지 갔는지 모르면 새 일이 있는 끝인지 못 가린다."""
    lab.home = "w2"
    at = lab.tree("x", "둘")
    a = head(at)
    gather.pull("edge", PC)
    git(at, "reset", "-q", "--hard", lab.first)
    commit(at, "다시")
    lab.told()
    gather.pull("edge", PC, *(["x"] if how == "one" else []))
    assert kept(lab) == {"heads/x": a}


@pytest.mark.parametrize("home", ["", PC, "w2"])
@pytest.mark.parametrize("how", ["one", "all"])
def test_an_ordinary_commit_keeps_nothing(lab, how, home):
    lab.home = home
    at = lab.tree("x", "둘")
    gather.pull("edge", PC)
    commit(at, "셋")
    commit(lab.far, "기준도")
    lab.told()
    gather.pull("edge", PC, *(["x"] if how == "one" else []))
    assert lab.ref(THEIRS + "x") == head(at) and not lab.refs(GONE)


def test_an_older_kept_one_survives_a_commit_on_top_of_it(lab):
    """앞서 남긴 것은 그 값이 잠깐 덮였다 풀려도 그대로다."""
    at = lab.tree("x", "둘")
    a = head(at)
    gather.pull("edge", PC)
    old = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() - 86400))
    git(lab.hub, "update-ref", f"{GONE}{old}/heads/x", a)
    commit(at, "셋")
    lab.told()
    gather.pull("edge", PC)
    assert list(lab.refs(GONE)) == [f"{GONE}{old}/heads/x"]


def test_an_ordinary_rebase_at_the_home_keeps_nothing(lab):
    lab.home = PC
    at = lab.tree("x", "둘")
    gather.pull("edge", PC)
    git(at, "reset", "-q", "--hard", lab.first)
    commit(at, "다시")
    lab.told()
    gather.pull("edge", PC)
    assert lab.ref(THEIRS + "x") == head(at) and not lab.refs(GONE)


@pytest.mark.parametrize("how", ["plain", "name_to_folder", "merged"])
def test_snapshots_that_vanish_with_a_lost_branch_are_kept(lab, how):
    """브랜치를 하나라도 잃은 차례의 떠 둔 것은 작업자가 스스로 지운 것인지 모른다. 다른 데서 닿는 브랜치를 지운 것은 잃은 것이 아니다."""
    at = lab.tree("x", "둘")
    y = lab.tree("y", "셋")
    sha = snap(lab, at, "far-x")
    gather.pull("edge", PC)
    if how == "merged":
        git(lab.hub, "branch", "mine", HEADS + "y")
    unsnap(lab, "far-x")
    git(lab.far, "worktree", "remove", "--force", str(y))
    git(lab.far, "branch", "-D", "y")
    if how == "name_to_folder":
        lab.tree("y/b", "넷")
    lab.told()
    gather.pull("edge", PC)
    assert kept(lab).get("wip/far-x") == (None if how == "merged" else sha)


def stale(lab, name="packed-refs.lock"):
    at = lab.hub / ".git" / name
    at.write_text("")
    os.utime(at, (time.time() - gather.HEADS_LOCK_SEC - 60,) * 2)
    return at


@pytest.mark.parametrize("one", [False, True])
def test_a_stale_packed_refs_lock_keeps_nothing_per_commit_and_is_told(lab, one):
    """ref 를 못 지우는 동안에도 보통의 커밋은 남김 ref 를 안 만든다. 되감긴 것은 옛 값을 남기고 받는다. 둘 다 잠금을 말한다."""
    at = lab.tree("x", "둘")
    pull = lambda: gather.pull("edge", PC, "x") if one else gather.pull("edge", PC)
    pull()
    lock = stale(lab)
    for n in range(3):
        sha = commit(at, f"더 {n}")
        lab.told(tips=str(n))
        got = pull()
        assert lab.ref(THEIRS + "x") == sha and "packed-refs.lock" in got["stuck"] and not lab.refs(GONE), got
    git(at, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--amend", "-m", "고쳐 씀")
    lab.told(tips="고침")
    got = pull()
    assert lab.ref(THEIRS + "x") != sha and list(lab.refs(GONE).values()) == [sha] and "packed-refs.lock" in got["stuck"], got
    lock.unlink()
    assert not pull()["stuck"]


def test_under_a_stale_packed_refs_lock_only_the_rewound_branch_keeps_its_old_value(lab):
    """되감긴 것이 섞인 받기도 앞으로 자란 브랜치에는 남김 ref 를 안 세운다."""
    ats = [lab.tree(f"t{i}", f"n{i}") for i in range(4)]
    gather.pull("edge", PC)
    old = lab.ref(THEIRS + "t0")
    lock = stale(lab)
    for at in ats[1:]:
        commit(at, "더")
    git(ats[0], "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--amend", "-m", "고쳐 씀")
    lab.told(tips="1")
    got = gather.pull("edge", PC)
    assert list(lab.refs(GONE).values()) == [old] and "packed-refs.lock" in got["stuck"], lab.refs(GONE)
    assert [lab.ref(THEIRS + f"t{i}") for i in range(4)] == [git(at, "rev-parse", "HEAD").stdout.strip() for at in ats]
    lock.unlink()


def test_a_stale_packed_refs_lock_does_not_overwrite_the_snapshot_when_most_branches_vanish(lab):
    at, ref = lab.tree("x", "둘"), f"refs/wip/{PC}/x"
    for i in range(8):
        git(lab.far, "branch", f"b{i}", "main")
    snap = lambda n: git(lab.far, "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", "-m",
                         "wip: x\n\n" + json.dumps({"path": str(at), "n": n}), "-p", "x", "HEAD^{tree}").stdout.strip()
    old = snap(1)
    git(lab.far, "update-ref", ref, old)
    lab.told()
    gather.pull("edge", PC)
    lock = stale(lab)
    for i in range(8):
        git(lab.far, "branch", "-D", f"b{i}")
    git(lab.far, "update-ref", ref, snap(2))
    commit(at, "더")
    lab.told(tips="2")
    gather.pull("edge", PC)
    assert old in lab.refs(GONE).values(), lab.refs(GONE)
    lock.unlink()


def test_a_stale_packed_refs_lock_keeps_the_rewound_tip_even_when_the_repo_hides_forced_updates(lab):
    at = lab.tree("x", "둘")
    gather.pull("edge", PC)
    old = lab.ref(THEIRS + "x")
    git(lab.hub, "config", "fetch.showForcedUpdates", "false")
    lock = stale(lab)
    git(at, "reset", "-q", "--hard", lab.first)
    lab.told(tips="2")
    gather.pull("edge", PC)
    assert lab.ref(THEIRS + "x") == lab.first and list(lab.refs(GONE).values()) == [old], lab.refs(GONE)
    lock.unlink()


def test_the_homes_origin_follows_even_when_a_pull_under_a_stale_lock_ends_halfway(lab):
    """먼저 받기가 `origin/*` 만 옮기고 뒤의 받기가 져도, 관제소의 `origin/*` 는 그 차례에 따라간다."""
    lab.home, ref = PC, "refs/remotes/origin/main"
    git(lab.far, "branch", "a", "main")
    git(lab.far, "update-ref", ref, "main")
    lab.told()
    gather.pull("edge", PC)
    lock = stale(lab)
    git(lab.far, "branch", "-D", "a")
    git(lab.far, "branch", "a/b", "main")
    new = git(lab.far, "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", "-m", "원격", "-p", "main", "main^{tree}").stdout.strip()
    git(lab.far, "update-ref", ref, new)
    lab.told(tips="2")
    with contextlib.suppress(farside.Trouble, gather.Failed, gather._Lost):
        gather.pull("edge", PC)
    assert lab.ref(ref) == new
    lock.unlink()


def test_a_handoff_deleted_and_saved_anew_keeps_the_old_chain(lab):
    """한 번의 받기 사이에 지우고 새로 저장하면 옛 사슬을 가리키는 것이 덮이는 값뿐이다. 앞으로 자란 것은 안 남긴다."""
    ref, theirs = "refs/handoff/i1", "refs/pc/w1/handoff/i1"
    note = lambda text, *up: git(lab.far, "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", "-m", text, *up, "HEAD^{tree}").stdout.strip()
    old = note("옛")
    git(lab.far, "update-ref", ref, old)
    gather.pull("edge", PC)
    grown = note("자람", "-p", old)
    git(lab.far, "update-ref", ref, grown)
    gather.pull("edge", PC)
    assert lab.ref(theirs) == grown and not lab.refs(GONE)
    git(lab.far, "update-ref", "-d", ref)
    new = note("새로")
    git(lab.far, "update-ref", ref, new)
    gather.pull("edge", PC)
    assert lab.ref(theirs) == new and list(lab.refs(GONE).values()) == [grown]
