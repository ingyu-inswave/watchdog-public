"""옮기기(이슈 #20676 판 7) — 죽은 작업자 `w2` 의 이슈를 관제소가 가진 것만으로 다른 PC(`w1`)나 관제소 PC 에 그대로 세우나, 도중에 죽어도 다음 부름이 끝내나,
있는 것을 안 건드리나."""
import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time

import pytest

import errand
import farside
import gather
import migrate
import pcmove
import tracker
import wipsnap
from test_farside import commit, git
from test_gather import PC, lab  # noqa: F401 — 픽스처

ISSUE, NAME = 77, "i77-옮길-것"
BRANCH = NAME


class Move:
    """`old` 가 죽은 작업자의 저장소이고 `at` 이 그 워크트리다. `lab.far` 가 갈 작업자, `lab.hub` 가 관제소 PC 다."""

    def __init__(self, lab, monkeypatch):
        import config
        import consolecopy
        import showreg
        self.lab, self.mp, self.root = lab, monkeypatch, lab.root
        self.old = lab.root / "old"
        git(lab.root, "clone", "-q", str(lab.far), str(self.old))
        for repo in (self.old, lab.hub, lab.far):
            git(repo, "config", "user.name", "t")
            git(repo, "config", "user.email", "t@t")
        self.at = self.old / ".claude" / "worktrees" / NAME
        git(self.old, "worktree", "add", "-q", "-b", BRANCH, str(self.at))
        self.conn = tracker.connect(str(lab.root / "hub.db"))
        self.side = threading.local()
        hub = config._registry_rows
        there = [({"key": "edge", "base": "main", "enabled": 1, "home": ""}, {"local_path": str(lab.far)})]
        monkeypatch.setattr(config, "_registry_rows", lambda: there if getattr(self.side, "far", False) else hub())
        self.lock, self.asked, self.before, self.known = threading.Lock(), [], {}, set(errand.TABLE)
        monkeypatch.setattr(errand, "call", self.call)
        self.tops(showreg, consolecopy)

    def tops(self, showreg, consolecopy):
        """PC 마다의 증거와 임시 자리."""
        self.showreg = showreg
        self.mp.setattr(showreg, "PROOF_ROOT", str(self.root / "hub-proof"))
        self.mp.setattr(consolecopy, "scratch_root", lambda: str(self.root / ("far" if getattr(self.side, "far", False) else "hub")) + "-cache")

    def call(self, pc, name, args, *, id="", timeout=None):
        """부탁 — 값과 답은 JSON 을 지나고 몸통은 작업자의 등록 표로 돈다."""
        assert pc == PC
        args = json.loads(json.dumps(args))
        with self.lock:
            self.asked.append((name, args))
            if name in self.before:
                self.before[name](args)
            if name not in self.known:
                raise errand.Refused("name", f"{pc}: 모르는 부탁이다")
            proof, self.showreg.PROOF_ROOT, self.side.far = self.showreg.PROOF_ROOT, str(self.root / "far-proof"), True
            try:
                state, got = errand._outcome(errand.TABLE[name], errand.TABLE[name].check(args))
            finally:
                self.showreg.PROOF_ROOT, self.side.far = proof, False
        got = json.loads(json.dumps(got))
        if state == "done":
            return got
        if state == "refused" or got["code"] == "error":
            raise errand.Refused(got["code"], got["reason"])
        raise errand.Unsure(name, 1, got["reason"])

    def dies(self, snap=True):
        """`w2` 의 마지막 — 떠 둔 것과 브랜치와 목록이 관제소에 와 있다."""
        if snap:
            assert not [r for r in wipsnap.snapshot_repo(str(self.old), "w2") if r["error"]]
        git(self.lab.hub, "fetch", "-q", str(self.old), "+refs/heads/*:refs/pc/w2/heads/*", "+refs/wip/w2/*:refs/wip/w2/*")
        rows = []
        for b in git(self.old, "worktree", "list", "--porcelain").stdout.split("\n\n"):
            if b:
                cells = dict(x.partition(" ")[::2] for x in b.splitlines())
                rows.append({"path": cells["worktree"], "branch": cells.get("branch", "")[11:], "head": cells["HEAD"], "main": not rows, "ts": 1})
        d = self.lab.mirror / "w2"
        d.mkdir(parents=True, exist_ok=True)
        self.told(rows)
        self.wips()

    def told(self, rows, lost=None):
        (self.lab.mirror / "w2" / "trees.json").write_text(json.dumps({"at": "", "repos": {"edge": {"tips": "t", "trees": rows}}, "lost": lost or {}}))

    def listed(self):
        return json.loads((self.lab.mirror / "w2" / "trees.json").read_text())["repos"]["edge"]["trees"]

    def wips(self, errors=(), partial=(), failed=None):
        """떠 두기의 요약."""
        (self.lab.mirror / "w2" / "wip.json").write_text(json.dumps({
            "v": 1, "at": "", "errors": list(errors), "partial": list(partial), "failed": len(errors) if failed is None else failed}))

    def ran(self, *at, rows=True, name="#77 옮길 것"):
        """산 목록 — 세션이 돌던 자리. `rows` 가 거짓이면 못 읽은 것이다."""
        got = [{"name": name, "bg": "", "cwd": str(x)} for x in at] if rows else None
        self.mp.setattr("mirror.live", lambda pc: type("L", (), {"rows": got}))

    def no(self, issue=ISSUE):
        with pytest.raises(pcmove.NotMoved) as e:
            pcmove.carry(self.conn, issue, "w2", PC)
        return e.value

    def carry(self, to=PC):
        return pcmove.carry(self.conn, ISSUE, "w2", to)

    def new(self, to=PC, name=NAME):
        return (self.lab.far if to else self.lab.hub).resolve() / ".claude" / "worktrees" / name


@pytest.fixture
def move(lab, monkeypatch):  # noqa: F811
    m = Move(lab, monkeypatch)
    m.ran()
    yield m
    m.conn.close()


def files(at):
    """`{이름: (꼴, 실행 비트, 내용)}` — `.git` 은 뺀다."""
    out = {}
    for base, dirs, names in os.walk(at):
        dirs[:] = [d for d in dirs if d != ".git"]
        for n in [*names, *(d for d in dirs if os.path.islink(os.path.join(base, d)))]:
            p = os.path.join(base, n)
            rel = os.path.relpath(p, at)
            if rel != ".git":
                out[rel] = ("link", os.readlink(p)) if os.path.islink(p) else (os.stat(p).st_mode & 0o111 != 0, open(p, "rb").read())
    return out


def status(at):
    return sorted(git(at, "status", "--porcelain", "-z", "--ignored", "--untracked-files=all").stdout.split("\0"))


def sha(at, ref="HEAD"):
    return git(at, "rev-parse", ref).stdout.strip()


def trees(at):
    """본체를 뺀 워크트리의 자리."""
    return [x[9:] for x in git(at, "worktree", "list", "--porcelain", "-z").stdout.split("\0") if x.startswith("worktree ")][1:]


def mess(m):
    """커밋 하나 뒤에 커밋 안 한 것 여러 꼴."""
    at = m.at
    (at / "속 폴더").mkdir()
    (at / ".gitignore").write_text("*.log\n")
    for name, text in (("고칠 것.txt", "앞"), ("지울 것.txt", "앞"), ("run.sh", "echo"), ("속 폴더/깊은 것", "앞"), ("to-link", "앞")):
        (at / name).write_text(text)
    git(at, "add", "-A")
    git(at, "commit", "-qm", "둘")
    (at / "고칠 것.txt").write_text("고침")
    (at / "지울 것.txt").unlink()
    (at / "run.sh").chmod(0o755)
    (at / "속 폴더" / "깊은 것").write_text("깊은 고침")
    (at / "속 폴더" / "새 것.md").write_text("새 파일")
    (at / "to-link").unlink()
    (at / "to-link").symlink_to("속 폴더")
    (at / "dangling").symlink_to("../없는 곳")
    (at / "HANDOFF.md").write_text("인계")
    git(at, "add", "run.sh")
    return sha(at)


# ── 그대로 선다 ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("to", [PC, ""])
def test_everything_uncommitted_stands_uncommitted(move, to):
    head = mess(move)
    move.dies()
    want, said = files(move.at), status(move.at)
    shutil.rmtree(move.old)                                         # 옛 PC 에는 아무것도 묻지 않는다
    got = move.carry(to)
    new = move.new(to)
    assert (got["path"], got["head"], got["base"], got["branch"], got["notes"]) == (str(new), head, head, BRANCH, [])
    assert got["wip"] and got["wip_at"] > 0 and got["skipped"] == [] == got["others"]
    assert files(new) == want and sha(new) == head
    assert sorted(x[2:] for x in status(new)) == sorted(x[2:] for x in said) and any(x.startswith(" D") for x in status(new))
    assert git(new, "symbolic-ref", "HEAD").stdout.strip() == "refs/heads/" + BRANCH
    assert not git(new, "diff", "--cached", "--name-only").stdout
    assert [n for n in os.listdir(new.parent) if n.startswith(".carry")] == []
    # 두 번 불러도 같다. 그새 새 PC 에서 한 일도 그대로다
    (new / "더 한 것").write_text("x")
    commit(new, "셋")
    more = files(new)
    again = move.carry(to)
    assert again == got and files(new) == more
    assert trees(new) == [str(new)]
    git(new, "fsck", "--no-dangling")


def test_no_snapshot_means_the_branch_only(move):
    head = commit(move.at, "둘")
    move.dies()
    got = move.carry()
    assert (got["head"], got["wip"], got["wip_at"], got["branch"]) == (head, "", 0, BRANCH) and status(move.new()) == [""]
    # 관제소의 이름이 새 PC 의 것을 따라간다
    git(move.lab.hub, "update-ref", "refs/heads/" + BRANCH, head)


def test_the_hubs_branch_follows_the_new_pc(move):
    head = commit(move.at, "둘")
    move.dies()
    for ref in ("refs/heads/", "refs/pc/w2/shown/"):
        git(move.lab.hub, "update-ref", ref + BRANCH, head)
    move.lab.told()
    assert move.carry()["notes"] == []
    more = commit(move.new(), "새 PC 에서")
    move.lab.told()
    gather.pull("edge", PC)
    assert move.lab.ref("refs/heads/" + BRANCH) == more


def test_a_snapshot_on_an_older_commit_stands_on_that_commit(move):
    base = mess(move)
    move.dies()
    want = files(move.at)
    git(move.at, "add", "-A")
    git(move.at, "commit", "-qm", "뜬 뒤의 커밋")
    tip = sha(move.at)
    move.dies(snap=False)
    got, new = move.carry(), move.new()
    assert (got["head"], got["base"], got["branch"]) == (tip, base, "") and "detached" in got["notes"][0]
    assert sha(new) == base and files(new) == want and sha(new, "refs/heads/" + BRANCH) == tip
    assert git(new, "symbolic-ref", "-q", "HEAD", check=False).returncode == 1


def test_a_worktree_without_a_branch(move):
    git(move.at, "checkout", "-q", "--detach")
    (move.at / "a").write_text("손댐")
    move.dies()
    got = move.carry()
    assert got["branch"] == "" and got["base"] == got["head"] == sha(move.at) and (move.new() / "a").read_text() == "손댐"


@pytest.mark.parametrize("to", [PC, ""])
def test_a_branch_that_is_out_elsewhere_is_left_alone(move, to):
    head = commit(move.at, "둘")
    (move.at / "a").write_text("셋")
    move.dies()
    repo = move.lab.far if to else move.lab.hub
    git(repo, "worktree", "add", "-q", "-b", BRANCH, str(move.root / "elsewhere"))
    was = sha(repo, "refs/heads/" + BRANCH)
    got = move.carry(to)
    assert got["branch"] == "" and "펴져 있다" in got["notes"][0] and got["base"] == head and sha(repo, "refs/heads/" + BRANCH) == was
    assert (move.new(to) / "a").read_text() == "셋"


def test_a_branch_with_other_commits_there_is_left_alone(move):
    commit(move.at, "둘")
    move.dies()
    git(move.lab.far, "branch", BRANCH)
    git(move.lab.far, "worktree", "add", "-q", str(move.root / "tmp"), BRANCH)
    other = commit(move.root / "tmp", "그 PC 의 것", name="b")
    git(move.lab.far, "worktree", "remove", str(move.root / "tmp"))
    got = move.carry()
    assert got["branch"] == "" and "다른 커밋" in got["notes"][0] and move.lab.ref("refs/heads/" + BRANCH, repo=move.lab.far) == other


@pytest.mark.parametrize("to", [PC, ""])
def test_the_base_branch_never_moves(move, to):
    """워크트리가 기준 브랜치 위에 있었다."""
    repo = move.lab.far if to else move.lab.hub
    for r in (repo, move.old):
        git(r, "switch", "-q", "--detach")
    git(move.at, "switch", "-q", "main")
    head, was = commit(move.at, "머지 안 된 것"), sha(repo, "refs/heads/main")
    move.dies()
    got = move.carry(to)
    assert sha(repo, "refs/heads/main") == was != head and sha(move.new(to)) == got["head"] == head
    assert got["branch"] == "" and "기준 브랜치" in got["notes"][0]


def test_a_branch_a_person_moved_on_the_hub_is_told(move):
    commit(move.at, "둘")
    move.dies()
    git(move.lab.hub, "update-ref", "refs/heads/" + BRANCH, move.lab.first)        # 사람이 세운 것이다
    move.lab.told()
    got = move.carry()
    assert got["branch"] == BRANCH and len(got["notes"]) == 1 and "관제소" in got["notes"][0] and BRANCH in got["notes"][0]
    assert move.lab.ref("refs/heads/" + BRANCH) == move.lab.first and move.carry()["notes"] == got["notes"]


def test_a_worktree_outside_the_repo_stands_inside(move):
    out = move.root / "i77-밖"
    git(move.old, "worktree", "move", str(move.at), str(out))
    move.dies()
    got = move.carry()
    assert got["path"] == str(move.new(name=out.name)) and "저장소 밖" in got["notes"][0]


# ── 있는 것 ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("what", ["file", "folder", "link", "tree"])
@pytest.mark.parametrize("to", [PC, ""])
def test_a_taken_place_is_left_alone(move, what, to):
    move.dies()
    new, repo = move.new(to), move.lab.far if to else move.lab.hub
    new.parent.mkdir(parents=True)
    if what == "file":
        new.write_text("남의 것")
    elif what == "folder":
        new.mkdir()
        (new / "x").write_text("남의 것")
    elif what == "link":
        (move.root / "away").mkdir()
        new.symlink_to(move.root / "away")
    else:
        git(repo, "worktree", "add", "-q", "-b", "other", str(new))
    was = files(new.parent)
    with pytest.raises(pcmove.NotMoved) as e:
        move.carry(to)
    assert e.value.code == "occupied" and files(new.parent) == was and os.listdir(new.parent) == [NAME]
    assert not (move.root / "away" / "a").exists()


def test_what_we_made_is_never_replaced(move):
    """옮긴 뒤 옛 PC 가 잠깐 돌아와 더 하고 다시 끊겼다. 손대지 않은 것이어도 그대로 둔다."""
    mess(move)
    move.dies()
    move.carry()
    new = move.new()
    was, at, inode = files(new), sha(new), os.stat(new).st_ino

    def refused(word):
        move.dies()
        with pytest.raises(pcmove.NotMoved) as e:
            move.carry()
        assert e.value.code == "occupied" and "앞서 옮겨 온" in e.value.why and word in e.value.why
        assert (files(new), sha(new), os.stat(new).st_ino, os.listdir(new.parent)) == (was, at, inode, [NAME])
        assert git(new, "symbolic-ref", "HEAD").stdout.strip() == "refs/heads/" + BRANCH and sha(new, "refs/heads/" + BRANCH) == at
    (move.at / "더").write_text("더 한 것")
    refused("떠 둔 것")
    git(move.at, "add", "-A")
    git(move.at, "commit", "-q", "-m", "더")
    refused("커밋")


# ── 도중에 죽는다 ───────────────────────────────────────────────────────────

KILL = """
import os, signal, sys
import errand, pcmove, consolecopy_restore as cr, config
rows = [({"key": "edge", "base": "main", "enabled": 1, "home": ""}, {"local_path": sys.argv[1]})]
config._registry_rows = lambda: rows
n, left = [0], int(sys.argv[2])
def step(real):
    def run(*a, **k):
        n[0] += 1
        if n[0] == left:
            os.kill(os.getpid(), signal.SIGKILL)
        return real(*a, **k)
    return run
for mod, name in ((cr, "git"), (os, "rename"), (os, "replace"), (os, "mkdir"), (os, "rmdir"), (pcmove.shutil, "rmtree"), (pcmove.json, "dump")):
    setattr(mod, name, step(getattr(mod, name)))
pcmove.lay("edge", *sys.argv[3:7])
print("done", n[0])
"""


def test_killed_at_any_step_the_next_call_finishes(move):
    mess(move)
    move.dies()
    first = move.carry()
    git(move.lab.hub, "push", "-q", str(move.lab.far), "refs/pc/w2/heads/*:refs/pc/w2/heads/*")
    want, args = files(move.at), [BRANCH, first["head"], first["wip"]]
    rel, new, ends = f".claude/worktrees/{NAME}", move.new(), 0
    for left in range(1, 60):
        git(move.lab.far, "worktree", "remove", "--force", str(new), check=False)
        shutil.rmtree(new, ignore_errors=True)
        git(move.lab.far, "worktree", "prune")
        env = {**os.environ, "WATCHDOG_HOME": str(move.root), "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ""}
        p = subprocess.run([sys.executable, "-c", KILL, str(move.lab.far), str(left), rel, *args], env=env, cwd=os.path.dirname(pcmove.__file__),
                           capture_output=True, text=True, timeout=60)
        assert p.returncode in (0, -signal.SIGKILL), p.stderr
        move.side.far = True
        try:
            got = pcmove.lay("edge", rel, *args)
        finally:
            move.side.far = False
        assert files(new) == want and got["on"] == BRANCH, left
        assert os.listdir(new.parent) == [NAME] and trees(new) == [str(new)], left
        own = {e.name: (e / "gitdir").read_text() for e in (move.lab.far / ".git" / "worktrees").iterdir()}
        assert len(own) == 1, (left, own)
        if p.returncode == 0:
            ends = left
            break
    assert ends > 8


def test_a_lost_answer_is_finished_by_the_next_call(move):
    mess(move)
    move.dies()

    def lost(args):
        move.before.clear()
        move.side.far = True
        pcmove.lay(**args)
        move.side.far = False
        raise errand.Unsure("wt_make", 1, "끊겼다")
    move.before["wt_make"] = lost
    with pytest.raises(pcmove.NotMoved) as e:
        move.carry()
    assert e.value.code == "unsure"
    assert move.carry()["branch"] == BRANCH and files(move.new()) == files(move.at)


def test_two_calls_at_once_make_one(move):
    mess(move)
    move.dies()
    wip = git(move.lab.hub, "for-each-ref", "--format=%(objectname)", "refs/wip/w2").stdout.strip()
    args, gate, got = ("edge", f".claude/worktrees/{NAME}", BRANCH, sha(move.at), wip), threading.Barrier(2), []

    def go():
        gate.wait()
        try:
            got.append(pcmove.lay(*args))
        except farside.Trouble as e:
            got.append(e)
    both = [threading.Thread(target=go) for _ in range(2)]
    for t in both:
        t.start()
    for t in both:
        t.join(60)
    new = move.new("")
    assert sorted(x["made"] for x in got) == [False, True] and files(new) == files(move.at) and trees(move.lab.hub) == [str(new)]
    move.mp.setattr(pcmove, "LOCK_SEC", 0.1)
    with gather._lock("edge.carry", 1), pytest.raises(pcmove.NotMoved) as e:
        move.carry("")
    assert e.value.code == "busy"


def test_every_code_is_one_the_docstring_tells():
    said = {"name": "old", "version": "old", "error": "failed", "args": "refused", "link": "failed", "": "failed"}
    assert {k: pcmove.NotMoved(k, "").code for k in said} == said
    assert all(pcmove.NotMoved(c, "").code == c and f"`{c}`" in pcmove.NotMoved.__doc__ for c in pcmove.CODES)


def test_a_build_that_fails_leaves_nothing(move):
    import consolecopy_restore as cr
    move.dies()

    def full(*_a):
        raise cr.Refused("디스크가 찼다")
    move.mp.setattr(cr, "spread", full)
    for to in (PC, ""):
        with pytest.raises(pcmove.NotMoved) as e:
            move.carry(to)
        assert e.value.code == "failed" and "디스크" in e.value.why and os.listdir(move.new(to).parent) == []


def test_an_old_worker_never_reads_as_done(move):
    move.dies()
    move.known.discard("wt_make")
    with pytest.raises(pcmove.NotMoved) as e:
        move.carry()
    assert e.value.code == "old" and not move.new().exists()


# ── 모르는 것과 없는 것 ─────────────────────────────────────────────────────

def test_an_unread_list_is_not_an_issue_without_a_worktree(move):
    with pytest.raises(pcmove.NotMoved) as e:
        move.carry()
    assert e.value.code == "unknown"
    move.dies()
    got = pcmove.carry(move.conn, 5, "w2", PC)
    assert (got["path"], got["head"], got["skipped"], move.asked) == ("", "", [], [])


def tree(m, name, branch):
    at = m.old / ".claude" / "worktrees" / name
    git(m.old, "worktree", "add", "-q", "-b", branch, str(at))
    return at


@pytest.mark.parametrize("other", [False, True])
def test_a_branch_the_hub_never_got_is_not_moved(move, other):
    """세션이 하던 것을 못 가졌으면 이슈의 다른 워크트리가 있어도 그것이 답이 아니다."""
    if other:
        tree(move, "i77-옛-시도", "i77-old")
    move.dies()
    move.ran(move.at)
    git(move.lab.hub, "update-ref", "-d", "refs/pc/w2/heads/" + BRANCH)
    e = move.no()
    assert e.code == "unheld" and "받은 적이 없다" in e.why and move.asked == []


def test_the_sessions_worktree_missing_from_the_list(move):
    tree(move, "i77-옛-시도", "i77-old")
    move.dies()
    move.told([r for r in move.listed() if r["path"] != str(move.at)])          # 목록이 오기 전에 끊겼다
    move.ran(move.at / "속")
    e = move.no()
    assert e.code == "unheld" and str(move.at) in e.why and move.asked == []
    move.ran(move.old, "/srv/딴 곳")                                              # 워크트리가 아닌 곳에서 돌았으면 그렇다고 적고 간다. 깨끗한 저장소 뿌리는 말이 없다
    got = move.carry()
    assert got["path"].endswith("i77-옛-시도") and [n.split(" 는 ")[0] for n in got["notes"]] == ["세션이 돌던 /srv/딴 곳"]


@pytest.mark.parametrize("how", ["clean", "dirty", "failed", "unread"])
def test_a_session_at_the_repo_root_is_told_only_when_something_may_be_left(move, how):
    """관제소가 띄운 세션은 저장소 뿌리에서 시작한다 — 거기 커밋 안 한 것이 없으면 말이 없다."""
    if how == "dirty":
        (move.old / "뿌리에 둔 것.txt").write_text("x")
    move.dies()
    move.ran(move.old, move.at)
    if how == "failed":
        move.wips(errors=[{"path": str(move.old), "why": "too big"}])
    if how == "unread":
        (move.lab.mirror / "w2" / "wip.json").unlink()
    notes = [n for n in move.carry()["notes"] if "세션이 돌던" in n]
    want = {"clean": None, "dirty": "refs/wip/w2/_main", "failed": "too big", "unread": "떴는지 모른다"}[how]
    assert notes == [] if want is None else len(notes) == 1 and str(move.old) in notes[0] and want in notes[0]


@pytest.mark.parametrize("how", ["live", "lost"])
def test_not_knowing_where_the_session_ran(move, how):
    """산 목록이나 저장소 하나의 목록을 못 읽었다. 폴더 이름으로 찾았으면 적고 가고, 못 찾았으면 「없다」가 아니다."""
    move.dies()
    if how == "live":
        move.ran(rows=False)
    else:
        move.told(move.listed(), {"other": "못 읽었다"})
    got = move.carry()
    assert got["path"] == str(move.new()) and len(got["notes"]) == 1 and ("모른다" in got["notes"][0] if how == "live" else "other" in got["notes"][0])
    assert move.no(5).code == "unknown"


def test_a_commit_the_hub_knows_of_but_never_got(move):
    held = commit(move.at, "둘")
    move.dies()
    lost = commit(move.at, "못 받은 셋")
    move.told([{**r, "head": lost if r["head"] == held else r["head"]} for r in move.listed()])
    got = move.carry()
    assert got["head"] == held and len(got["notes"]) == 1 and lost in got["notes"][0] and "못 받았다" in got["notes"][0]
    # 고쳐 쓴 커밋이면 관제소에 있어도 보낸 것에는 없다
    git(move.lab.hub, "fetch", "-q", str(move.old), lost)
    assert [lost in n and "관제소에는 있다" in n for n in move.carry()["notes"]] == [True]
    # 목록이 받은 것보다 옛것인 때는 빠진 것이 없다
    move.told([{**r, "head": move.lab.first} for r in move.listed()])
    assert move.carry()["notes"] == []


def test_a_snapshot_that_failed_is_told(move):
    commit(move.at, "둘")
    move.dies()
    move.wips([{"path": str(move.at), "why": "디스크가 찼다"}, {"path": "/srv/x", "why": "딴 것"}])
    note, = move.carry()["notes"]
    assert "디스크가 찼다" in note and "커밋 안 한 변경" in note
    move.wips([{"path": str(move.old / ".git"), "why": "저장소를 못 읽었다"}])
    assert "저장소를 못 읽었다" in move.carry()["notes"][0]
    move.wips(partial=[{"path": str(move.at), "why": "서브모듈"}])
    note, = move.carry()["notes"]
    assert "서브모듈" in note and "무시" in note
    move.wips([{"path": "/srv/x", "why": "딴 것"}], failed=21)                      # 요약은 스물까지만 싣는다
    assert "21" in move.carry()["notes"][0]
    move.wips([{"path": "/srv/x", "why": "딴 것"}])
    assert move.carry()["notes"] == []
    (move.lab.mirror / "w2" / "wip.json").unlink()
    assert "모른다" in move.carry()["notes"][0]


def test_a_snapshot_from_another_branch_is_told(move):
    (move.at / "a").write_text("옛 브랜치의 것")
    move.dies()
    git(move.at, "commit", "-qam", "옛 브랜치에")
    git(move.at, "switch", "-q", "-c", "i77-next")
    commit(move.at, "새 브랜치의 일")
    move.dies(snap=False)
    got = move.carry()
    assert got["branch"] == "" and [BRANCH in n and "i77-next" in n for n in got["notes"]].count(True) == 1


def test_an_issue_that_went_up_to_the_team(move):
    """올린 이슈의 폴더, 세션 이름, 머지 요청, 증거는 옛 번호로 남는다."""
    old = tracker.create(move.conn, "옮길 것", size="S")
    new = 20000 + old
    git(move.old, "worktree", "move", str(move.at), str(move.at.parent / f"i{old}-옮길-것"))
    move.at = move.at.parent / f"i{old}-옮길-것"
    (move.at / "a").write_text("커밋 안 한 것")
    move.dies()
    for n in (old, new):
        for rel in (f"proof/{n}-x/1.txt", f"scratch/i{n}/next.md"):
            (move.lab.mirror / "w2" / rel).parent.mkdir(parents=True)
            (move.lab.mirror / "w2" / rel).write_text("글")
    assert pcmove.carry(move.conn, new, "w2", PC)["path"] == ""
    migrate.seal_one(move.conn, old, new, f"/issues/{new}")
    got = pcmove.carry(move.conn, new, "w2", PC)
    assert got["path"] == str(move.new(name=move.at.name)) and (move.new(name=move.at.name) / "a").read_text() == "커밋 안 한 것"
    assert set(files(move.root / "far-proof")) == {f"{old}-x/1.txt", f"{new}-x/1.txt"}
    assert set(files(move.root / "far-cache")) == {f"i{old}/next.md", f"i{new}/next.md"}
    assert pcmove.carry(move.conn, old, "w2", PC) == got
    # 다른 콘솔로 옮긴 옛 안내 행의 새 번호는 여기의 그 번호가 아니다
    two = tracker.create(move.conn, "딴 콘솔로 간 것", size="S")
    migrate.seal_one(move.conn, two, new + 1, "https://team.example/issues/1")
    assert pcmove._numbers(move.conn, new + 1) == {new + 1} and pcmove._numbers(move.conn, two) == {two}
    one = tracker.create(move.conn, "이름이 다른 곳", size="S")
    migrate.seal_one(move.conn, one, new + 2, f"/issues/{new + 2}")
    tree(move, "이름이-다른-곳", "x/y")
    move.dies()
    move.ran(move.at.parent / "이름이-다른-곳", name=f"#{one} 이름이 다른 곳")
    assert pcmove.carry(move.conn, new + 2, "w2", PC)["path"].endswith("이름이-다른-곳")


def test_the_branch_of_the_last_merge_request_is_the_issues_too(move):
    two = move.old / ".claude" / "worktrees" / "다른-이름"
    git(move.old, "worktree", "add", "-q", "-b", "x/y", str(two))
    move.dies()
    assert move.carry()["others"] == []
    cols = {r[1]: r[2] for r in move.conn.execute("PRAGMA table_info(merge_request)") if r[3] and r[4] is None and not r[5]}
    row = {**{c: 0 if "INT" in t else "" for c, t in cols.items()}, "issue_id": ISSUE, "branch": "x/y"}
    move.conn.execute(f"INSERT INTO merge_request({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    got = move.carry()
    assert got["path"].endswith(two.name) and len(got["others"]) == 1


def test_the_place_where_the_session_ran_comes_first(move):
    two = move.old / ".claude" / "worktrees" / "이름이-다른-곳"
    git(move.old, "worktree", "add", "-q", "-b", "x/y", str(two))
    (two / "a").write_text("세션이 하던 것")
    move.dies()
    move.ran(two)
    got = move.carry()
    assert got["path"] == str(move.new(name=two.name)) and [x["path"] for x in got["others"]] == [str(move.new())]
    (move.new() / "남의 것").write_text("x")
    git(move.lab.far, "worktree", "remove", "--force", str(move.new(name=two.name)))
    commit(move.at, "둘")
    move.dies()
    got = move.carry()                                                      # 나머지 하나가 막혀도 세션이 돌던 곳은 옮긴다
    assert got["path"].endswith(two.name) and got["others"] == [] and [s["path"] for s in got["skipped"]] == [str(move.at)]


@pytest.mark.parametrize("path", ["../x", "a/../../x", "/etc/x", ".git/x", ".GIT/hooks", "a//b", "./x", "a/", ""])
def test_a_place_outside_the_repo_is_refused(move, path):
    move.side.far = True
    first = move.lab.first
    with contextlib.suppress(errand.Refused):
        errand.TABLE["wt_make"].check({"repo": "edge", "branch": "", "path": path, "head": first, "wip": ""})
        with pytest.raises(farside.Failed) as e:
            pcmove.lay("edge", path, "", first, "")
        assert e.value.code == "refused"
    (move.root / "out").mkdir()
    (move.lab.far / "link").symlink_to(move.root / "out")
    with pytest.raises(farside.Failed) as e:
        pcmove.lay("edge", "link/x", "", first, "")
    assert e.value.code == "occupied" and os.listdir(move.root / "out") == []


# ── 증거와 임시 자리 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("to", [PC, ""])
def test_evidence_and_scratch_come_along(move, to):
    move.dies()
    m, side = move.lab.mirror / "w2", "far" if to else "hub"
    big = os.urandom((1 << 20) + 5)
    for rel, data in (("proof/77/전/a.png", b"png"), ("proof/77-둘째/b", b""), ("proof/778/x", b"no"), ("scratch/i77/next.md", b"next"),
                      ("scratch/i77/big", big), ("scratch/i7/x", b"no")):
        (m / rel).parent.mkdir(parents=True, exist_ok=True)
        (m / rel).write_bytes(data)
    (m / "scratch/i77/.mirror-skipped.json").write_text(json.dumps({"v": 1, "skipped": [{"path": "scratch/i77/.env", "size": 3, "why": "비밀값 이름"}]}))
    there = move.root / f"{side}-cache" / "i77" / "next.md"
    there.parent.mkdir(parents=True)
    there.write_text("이미 있던 것")
    got = move.carry(to)
    assert got["path"] and [(s["path"], s["why"][:4]) for s in got["skipped"]] == [("scratch/i77/.env", "비밀값 "), ("scratch/i77/next.md", "그 자리")]
    assert files(move.root / f"{side}-proof") == {"77/전/a.png": (False, b"png"), "77-둘째/b": (False, b"")}
    assert files(move.root / f"{side}-cache") == {"i77/next.md": (False, "이미 있던 것".encode()), "i77/big": (False, big)}


def test_evidence_that_cannot_go_does_not_stop_the_move(move):
    move.dies()
    d = move.lab.mirror / "w2" / "scratch" / "i77"
    d.mkdir(parents=True)
    for i in range(30):
        (d / f"f{i}").write_text("x")

    def away(args):
        raise errand.Refused("away", "안 닿는다")
    move.before["put"] = away
    got = move.carry()
    assert (d / "f29").stat().st_ctime - 1 <= got["kept_at"] <= time.time()
    assert got["path"] == str(move.new()) and len(got["skipped"]) == 30 and sum(n == "put" for n, _a in move.asked) <= pcmove.KEPT_AT_ONCE
    assert re.search("안 닿는다", got["skipped"][0]["why"])


def test_the_answer_tells_how_old_the_evidence_is(move):
    """거울은 원본의 시각을 달아 두므로 받은 때는 따로 낸다."""
    move.dies()
    got = move.carry()
    assert (got["kept_at"], got["heard_at"]) == (0, 0)
    m, now = move.lab.mirror / "w2", int(time.time())
    (m / "proof" / "77").mkdir(parents=True)
    (m / "proof" / "77" / "a").write_text("x")
    os.utime(m / "proof" / "77" / "a", (1000, 1000))
    (m / "live.json").write_text("{}")
    os.utime(m / "live.json", (now - 3600, now - 3600))
    got = move.carry()
    assert now <= got["kept_at"] <= now + 60 and got["heard_at"] == now - 3600 and move.carry() == got


def test_a_list_of_left_out_files_that_cannot_be_read_is_told(move):
    move.dies()
    at = move.lab.mirror / "w2" / "scratch" / "i77" / ".mirror-skipped.json"
    at.parent.mkdir(parents=True)
    at.write_text("{")
    assert ["목록" in s["why"] for s in move.carry()["skipped"]] == [True]


# ── 뺀 PC 에 남긴 변경(발사문) ────────────────────────────────────────────

def left(m, pc="w2"):
    """`w2` 에서 마지막 회차가 돌고 빠졌다 — 등록 행도 거울도 없다. → 그 이슈의 발사문 절."""
    with contextlib.closing(tracker.connect()) as conn:
        tracker.add_session(conn, ISSUE, "i1", bg_id="b1", pc=pc, at="2026-01-01T00:00:00")
    shutil.rmtree(m.lab.mirror / "w2", ignore_errors=True)
    return pcmove.moved_note({"id": ISSUE})


def test_what_a_removed_pc_left_uncommitted_is_told_at_the_next_launch(move):
    (move.at / "남긴것.txt").write_text("뜬 내용\n")
    move.dies()
    text = left(move)
    ref = re.search(r"`(refs/wip/w2/[^`]+)`", text)[1]
    cmd = re.search(r"`(git -C [^`]+)`", text)[1]
    assert "## 앞 회차가 남긴 변경" in text and "w2" in text and str(move.at) in text and ref in cmd
    assert "뜬 내용" in subprocess.run(shlex.split(cmd), capture_output=True, text=True, check=True).stdout


@pytest.mark.parametrize("how", ["clean", "detached", "still-there", "later-here", "other-issue"])
def test_a_removed_pc_that_left_nothing_adds_no_word(move, how, monkeypatch):
    if how in ("still-there", "later-here", "other-issue"):
        (move.at / "남긴것.txt").write_text("뜬 내용\n")
    if how == "detached":
        git(move.at, "checkout", "-q", "--detach")
    if how == "other-issue":
        git(move.old, "worktree", "move", str(move.at), str(move.at.parent / "i78-남의-것"))
    move.dies()
    if how == "still-there":
        monkeypatch.setattr("pcs.get", lambda conn, name: {"name": name, "jobs": "session"})
    if how == "later-here":
        with contextlib.closing(tracker.connect()) as conn:
            tracker.add_session(conn, ISSUE, "i2", bg_id="b2", at="2026-02-01T00:00:00")
    assert left(move) == ""
