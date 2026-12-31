"""이슈 #20676 판 5 — 다른 PC 의 브랜치가 착지한 뒤 그 PC 의 워크트리를 치우고, 진 머지의 수리를 그 PC 에 띄운다.

git 과 창구와 부탁의 몸통은 진짜다. 부탁을 나르는 다리만 여기서 바로 잇는다(`Road`).

그물의 축: ① 지우는 것은 백업이 있고, 머지한 끝 그대로이고, 손댄 것도 산 세션도 없는 워크트리뿐이다. 하나라도 모르면 남긴다 ② 이름이 같은 관제소의
워크트리는 안 건드린다 ③ 도중에 끊긴 것은 다음 훑기가 끝낸다 ④ 다른 PC 가 없으면 부탁이 없다."""
import json
import os
import sqlite3
import subprocess
import time

import pytest

import batch
import config
import dispatch
import errand
import farside
import issues
import merge_queue
import merge_worker
import prompt_pieces
import sessguard
import tracker
import worktree_archive
import worktree_procs
from helpers import dev_ls_row, fake_dev_ls
from test_far_merge import REPAIR, q, work  # noqa: F401 — 픽스처
from test_farside import commit, git
from test_gather import PC, lab  # noqa: F401 — 픽스처
from test_merge_worker import conn  # noqa: F401 — 픽스처

LEDGER = ".superpowers/sdd/2026-12-25-x/progress.md"
CLAUDE_ROWS = sessguard._claude_rows            # `road` 가 대역으로 바꾸기 앞의 것
CLEAR = sessguard.clear_for_launch              # `fix` 가 대역으로 바꾸기 앞의 것


class Road:
    """다리 — 부탁의 값과 답을 JSON 으로 나르고 몸통은 작업자의 저장소에서 돈다."""

    def __init__(self, lab, monkeypatch):  # noqa: F811
        self.asked, self.before, self.after, self.down = [], {}, {}, ""
        monkeypatch.setattr(farside, "repo_path", lambda key: {"edge": str(lab.far)}[key])
        monkeypatch.setattr(errand, "call", self.call)

    def names(self):
        return [name for name, _a in self.asked]

    def call(self, pc, name, args, *, id="", timeout=None):
        assert pc == PC
        if self.down:
            raise errand.Refused("away", f"{pc}: {self.down}")
        self.asked.append((name, args))
        self.before.pop(name, lambda: None)()
        e = errand.TABLE[name]
        state, got = errand._outcome(e, e.check(json.loads(json.dumps(args))))
        assert state == "done", got
        assert len(errand._json(got)) <= errand.ANSWER_MAX
        self.after.pop(name, lambda: None)()
        return json.loads(json.dumps(got))


@pytest.fixture
def road(q, lab, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "archive"))
    fake_dev_ls(lab.far)
    (lab.far / ".git" / "info" / "exclude").write_text(".superpowers/\nbin/\n")
    monkeypatch.setattr(sessguard, "_claude_rows", lambda *a, **k: [])
    return Road(lab, monkeypatch)


def land(q, lab, name="i1"):  # noqa: F811
    at, sha = work(lab, name)
    q.ask(name)
    return at, sha


def backups():
    d = worktree_archive.ARCHIVE_DIR
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def sweep(q):  # noqa: F811
    return merge_worker.sweep_leftover_worktrees(q.conn)


def gone(lab, at):  # noqa: F811
    return not at.exists() and str(at) not in git(lab.far, "worktree", "list").stdout


# ── 착지 바로 뒤 ────────────────────────────────────────────────────────────

def test_the_worktree_of_a_landed_branch_is_kept_then_dropped_on_its_pc(q, lab, road):  # noqa: F811
    at, sha = work(lab, "i1")
    (at / LEDGER).parent.mkdir(parents=True)
    (at / LEDGER).write_text("Task 1: complete")
    here = lab.root / "here"
    git(lab.hub, "worktree", "add", "-q", "-b", "i1", str(here))
    q.ask()
    q.advance()                                     # 작업자의 기준 브랜치는 낡았다
    assert q.drain()["merged"] == 1
    assert road.names() == ["wt_keep", "wt_drop"] and gone(lab, at) and here.is_dir()
    assert road.asked[1][1]["trees"][0]["sha"] == sha
    row = q.conn.execute("SELECT * FROM ledger_copy").fetchone()
    assert (row["file_path"], row["content"], row["wt_path"]) == (LEDGER, "Task 1: complete", f"{PC}:{at}")
    (name,) = backups()
    said = [x for x in q.logs() if x.startswith("[워크트리 정리]")]
    assert len(said) == 1 and f"{PC} 의 {worktree_archive.ARCHIVE_DIR}/{name}/RESTORE.md" in said[0]
    assert "머지 완료" in open(f"{worktree_archive.ARCHIVE_DIR}/{name}/RESTORE.md").read()


def test_a_commit_after_the_first_step_keeps_the_worktree(q, lab, road):  # noqa: F811
    at, _sha = land(q, lab)
    road.after["wt_keep"] = lambda: commit(at, "늦은 것", name="late")
    assert q.drain()["merged"] == 1
    assert road.names() == ["wt_keep", "wt_drop"] and (at / "late").exists()
    assert any("HEAD 가 머지한 끝" in x and PC in x for x in q.logs())
    assert sweep(q)["removed"] == 0 and (at / "late").exists()


def test_a_worktree_dirty_at_the_landing_goes_like_the_hubs_own(q, lab, road):  # noqa: F811
    """머지에 안 실린 손댄 것은 그 PC 의 백업에 있다."""
    at, _sha = land(q, lab)
    (at / "i1").write_text("고치는 중")
    (at / "새 것").write_bytes(b"\0\xff")
    assert q.drain()["merged"] == 1
    assert road.names() == ["wt_keep", "wt_drop"] and gone(lab, at)
    (name,) = backups()
    held = f"{worktree_archive.ARCHIVE_DIR}/{name}"
    assert "고치는 중" in open(f"{held}/uncommitted.patch").read() and open(f"{held}/untracked/새 것", "rb").read() == b"\0\xff"
    assert any(x.startswith("[워크트리 정리]") and name in x for x in q.logs())


@pytest.mark.parametrize("was", [False, True])
def test_what_was_touched_after_the_backup_keeps_the_worktree(q, lab, road, was):  # noqa: F811
    at, _sha = land(q, lab)
    if was:
        (at / "i1").write_text("백업에 든 것")
    road.after["wt_keep"] = lambda: (at / "i1").write_text("고치는 중")
    assert q.drain()["merged"] == 1
    assert (at / "i1").read_text() == "고치는 중"
    assert any("미커밋 변경이 있다" in x and PC in x for x in q.logs())
    for _ in range(3):
        got = sweep(q)
    assert got["kept"] == 1 and (at / "i1").read_text() == "고치는 중"      # 훑기는 손댄 것이 있으면 백업이 있어도 남긴다
    assert len(backups()) <= 2                                              # 훑을 때마다 쌓이지 않는다
    git(at, "checkout", "--", "i1")
    assert sweep(q)["removed"] == 1 and gone(lab, at)


@pytest.mark.parametrize("by", ["워커", "화면의 단추"])
def test_the_next_merge_does_not_wait_for_the_other_pc(q, lab, road, by):  # noqa: F811
    at, _sha = land(q, lab)
    free = []

    def look():
        lock = merge_worker.acquire_lock("edge")
        free.append(lock is not None)
        if lock is not None:
            lock.close()
    road.before["wt_keep"], road.before["wt_drop"] = look, look
    if by == "워커":
        assert q.drain()["merged"] == 1
    else:
        assert merge_queue.run(q.rows()[0]["id"])[0]
    assert free == [True, True] and gone(lab, at)


def test_a_worker_that_dies_before_the_tidying_leaves_it_to_the_sweep(q, lab, road, monkeypatch):  # noqa: F811
    at, _sha = land(q, lab)

    def dead(later):
        raise SystemExit
    with monkeypatch.context() as m:
        m.setattr(merge_worker, "_tidy_later", dead)
        with pytest.raises(SystemExit):
            q.drain()
    assert q.rows()[0]["state"] == "merged" and road.asked == [] and at.is_dir()
    assert sweep(q)["removed"] == 1 and gone(lab, at)


@pytest.mark.parametrize("how", ["떴다", "떴는지 모른다"])
def test_a_session_the_landing_woke_keeps_its_worktree(q, lab, road, monkeypatch, how):  # noqa: F811
    """락을 놓는 사이에 착지가 이 이슈의 다음 회차를 깨웠다. 등록부에는 아직 없다."""
    at, _sha = land(q, lab)
    tracker.add_session(q.conn, q.iid, "앞 회차", "", "aaaa1111")

    def wake(conn, row, sha):
        if how == "떴다":
            tracker.add_session(conn, q.iid, "다음 회차", "", "bbbb2222", pc=PC)
        else:
            conn.execute("INSERT INTO work(executor_id,kind,state,issue_id,payload,result,created,updated) VALUES('local','launch','uncertain',?,'{}','{}','','')", (q.iid,))
            conn.commit()
    monkeypatch.setattr(merge_worker, "_resume_waiters", wake)
    monkeypatch.setattr(sessguard, "lost_hold", lambda *a, **k: "")
    assert q.drain()["merged"] == 1
    assert at.is_dir() and road.names() == ["wt_keep"] and any("[워크트리 보관]" in x and "방금" in x for x in q.logs())


def test_the_backup_a_kept_worktree_names_says_when_it_was_taken(q, lab, road):  # noqa: F811
    at, _sha = land(q, lab)
    road.after["wt_keep"] = lambda: commit(at, "그 뒤의 커밋")
    q.drain()
    when = worktree_archive.archived_at(os.path.join(worktree_archive.ARCHIVE_DIR, backups()[0]))
    assert when and any(backups()[0] in x and f"{when} 에 뜬 것" in x for x in q.logs())


def test_a_cut_between_the_two_steps_is_finished_by_the_next_sweep(q, lab, road):  # noqa: F811
    at, _sha = land(q, lab)
    road.after["wt_keep"] = lambda: setattr(road, "down", "지금 닿지 않는다")
    assert q.drain()["merged"] == 1
    assert road.names() == ["wt_keep"] and at.is_dir() and len(backups()) == 1
    assert any("[워크트리 보관]" in x and "닿지 않는다" in x and backups()[0] in x for x in q.logs())
    n = len(q.logs())
    assert sweep(q)["kept"] == 1 and at.is_dir() and len(q.logs()) == n
    road.down = ""
    assert sweep(q)["removed"] == 1 and gone(lab, at) and len(backups()) == 1


def cut_after_keep(q, lab, road, text="짧다"):  # noqa: F811
    """착지 때 첫 걸음 뒤에 끊겼다 — 원장이 든 워크트리와 그때의 백업 하나가 남는다."""
    at, sha = work(lab, "i1")
    (at / LEDGER).parent.mkdir(parents=True)
    (at / LEDGER).write_text(text)
    q.ask("i1")
    road.after["wt_keep"] = lambda: setattr(road, "down", "지금 닿지 않는다")
    assert q.drain()["merged"] == 1 and len(backups()) == 1
    road.down = ""
    return at


def saved(name):
    return os.path.join(worktree_archive.ARCHIVE_DIR, name, "ignored", LEDGER)


def test_a_ledger_left_out_is_not_covered_by_an_older_backup(q, lab, road):  # noqa: F811
    at = cut_after_keep(q, lab, road)
    big = "x" * (errand.LEDGER_MAX + 1)
    (at / LEDGER).write_text(big)
    assert sweep(q)["removed"] == 1 and gone(lab, at)
    held = [n for n in backups() if os.path.isfile(saved(n))]
    assert len(held) == 1 and open(saved(held[0])).read() == big and any(held[0] in x for x in q.logs())


def test_a_backup_that_holds_the_same_ledger_is_used_again(q, lab, road):  # noqa: F811
    at = cut_after_keep(q, lab, road, "x" * (errand.LEDGER_MAX + 1))
    assert sweep(q)["removed"] == 1 and gone(lab, at) and len(backups()) == 1


def test_a_ledger_that_keeps_changing_under_a_session_adds_no_backup(q, lab, road, monkeypatch):  # noqa: F811
    at = cut_after_keep(q, lab, road)
    (at / LEDGER).write_text("x" * (errand.LEDGER_MAX + 1))
    with monkeypatch.context() as m:
        m.setattr(sessguard, "_claude_rows", lambda *a, **k: [{"bg": "abcd1234", "sid": "s", "cwd": str(at)}])
        for text in "abc":
            (at / LEDGER).write_text(text * (errand.LEDGER_MAX + 1))
            assert sweep(q)["kept"] == 1 and at.is_dir()
        assert len(backups()) == 1
    assert sweep(q)["removed"] == 1 and gone(lab, at) and len(backups()) == 2      # 세션이 끝나면 마지막 글을 담아 지운다


def test_a_ledger_that_keeps_changing_while_the_issue_is_busy_adds_no_backup(q, lab, road, monkeypatch):  # noqa: F811
    """그 이슈의 세션이 다른 자리에 서 있다 — 관제소의 산 목록만 안다."""
    at = cut_after_keep(q, lab, road)
    with monkeypatch.context() as m:
        m.setattr(sessguard, "live_bound", lambda *a, **k: [{"bg": "abcd1234"}])
        for text in "abc":
            (at / LEDGER).write_text(text * (errand.LEDGER_MAX + 1))
            assert sweep(q)["kept"] == 1 and at.is_dir()
        assert len(backups()) == 1 and [x for x in road.names() if x == "wt_drop"] == []
    assert sweep(q)["removed"] == 1 and gone(lab, at)


def test_a_ledger_no_backup_can_hold_keeps_the_worktree(q, lab, road):  # noqa: F811
    at = cut_after_keep(q, lab, road)
    (at / LEDGER).unlink()
    (at / LEDGER).symlink_to("없는 곳")
    for _ in range(2):
        out = sweep(q)
        assert out["kept"] == 1 and at.is_dir() and any("원장" in x for x in out["reasons"])
    assert len(backups()) == 1                  # 못 담는 것 때문에 훑을 때마다 새로 뜨지 않는다


def test_a_ledger_rewritten_between_the_two_steps_keeps_the_worktree(q, lab, road):  # noqa: F811
    at, sha = work(lab, "i1")
    (at / LEDGER).parent.mkdir(parents=True)
    (at / LEDGER).write_text("x" * (errand.LEDGER_MAX + 1))
    got = keep()
    (at / LEDGER).write_text("y" * (errand.LEDGER_MAX + 1))
    assert "원장" in drop(at, sha, left=got["left"])["why"] and at.is_dir()


def test_a_ledger_the_hub_could_not_write_keeps_the_worktree(q, lab, road, monkeypatch):  # noqa: F811
    at, _sha = work(lab, "i1")
    (at / LEDGER).parent.mkdir(parents=True)
    (at / LEDGER).write_text("짧다")
    q.ask("i1")

    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    with monkeypatch.context() as m:
        m.setattr(tracker, "ledger_copy_add", locked)
        assert q.drain()["merged"] == 1
        assert road.names() == ["wt_keep"] and at.is_dir() and any("[워크트리 보관]" in x and "원장" in x for x in q.logs())
        assert sweep(q)["kept"] == 1 and at.is_dir()
    assert sweep(q)["removed"] == 1 and gone(lab, at)
    assert [c["content"] for c in tracker.ledger_copies(q.conn, q.iid)] == ["짧다"]


def test_not_knowing_whether_it_was_removed_is_said_so(q, lab, road, monkeypatch):  # noqa: F811
    land(q, lab)
    real = road.call

    def call(pc, name, args, **kw):
        got = real(pc, name, args, **kw)
        if name == "wt_drop":
            raise errand.Unsure(name, 120, "답이 없다")
        return got
    monkeypatch.setattr(errand, "call", call)
    assert q.drain()["merged"] == 1
    assert any("지웠는지 모른다" in x for x in q.logs()) and not any(x.startswith("[워크트리 정리]") for x in q.logs())


@pytest.mark.parametrize("name", ["live", "dead"])
def test_a_registry_file_it_cannot_read_may_be_a_session_there(lab, road, monkeypatch, tmp_path, name):  # noqa: F811
    at, sha = work(lab, "i1")
    keep()
    d = tmp_path / "registry"
    d.mkdir()
    (d / f"{os.getpid() if name == 'live' else 2 ** 22 - 1}.json").write_text("{")
    monkeypatch.setattr(sessguard, "_claude_rows", CLAUDE_ROWS)
    monkeypatch.setattr(sessguard, "root", lambda: str(d))
    got = drop(at, sha)
    if name == "live":
        assert "등록부" in got["why"] and at.is_dir()
    else:
        assert got["removed"] and not at.exists()


@pytest.mark.parametrize("who", ["산 세션", "모름", "작업자의 등록부", "작업자가 모름"])
def test_a_session_or_not_knowing_keeps_it(q, lab, road, monkeypatch, who):  # noqa: F811
    at, _sha = land(q, lab)

    def no(*a, **k):
        raise sessguard.RegistryError("못 읽었다")
    with monkeypatch.context() as m:
        if who == "산 세션":
            m.setattr(sessguard, "live_bound", lambda *a, **k: [{"bg": "abcd1234"}])
        elif who == "모름":
            m.setattr(sessguard, "lost_hold", lambda *a, **k: "w1 이 닿지 않는다")
        else:
            read = no if who == "작업자가 모름" else lambda *a, **k: [{"bg": "abcd1234", "sid": "s", "cwd": str(at / "sub")}]
            road.before["wt_drop"] = lambda: m.setattr(sessguard, "_claude_rows", read)     # 관제소의 것은 읽힌다
        assert q.drain()["merged"] == 1
    assert at.is_dir() and any("[워크트리 보관]" in x for x in q.logs())
    assert ("wt_drop" in road.names()) == who.startswith("작업자")
    assert sweep(q)["removed"] == 1 and gone(lab, at)


# ── 몸통 ────────────────────────────────────────────────────────────────────

def keep(**kw):
    a = {"repo": "edge", "branch": "i1", "base": "main", "merged": "", "tip": "", "issue": 0, **kw}
    return errand._outcome(errand.TABLE["wt_keep"], errand.TABLE["wt_keep"].check({"trees": [a]}))[1]["trees"][0]


def drop(at, sha, **kw):
    a = {"repo": "edge", "branch": "i1", "path": str(at), "sha": sha, "slots": True, "work": False, "left": [], **kw}
    return errand._outcome(errand.TABLE["wt_drop"], errand.TABLE["wt_drop"].check({"trees": [a]}))[1]["trees"][0]


def test_the_bodies_open_no_db(lab, road, monkeypatch):  # noqa: F811
    at, sha = work(lab, "i1")
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 열었다"))
    assert keep()["head"] == sha and drop(at, sha)["removed"] is True


def test_the_second_step_removes_nothing_it_cannot_vouch_for(lab, road, monkeypatch, tmp_path):  # noqa: F811
    at, sha = work(lab, "i1")
    assert drop(at, sha) == {"why": "백업이 없다"}
    assert keep()["path"] == str(at)
    assert "바뀌었다" in drop(tmp_path / "x", sha)["why"]
    fake_dev_ls(lab.far, dev_ls_row(str(at)))
    assert "dev 슬롯" in drop(at, sha)["why"]
    (lab.far / "bin" / "dev-ls").unlink()
    assert "확인 못 했다" in drop(at, sha)["why"]
    real = worktree_archive._git
    with monkeypatch.context() as m:
        m.setattr(worktree_archive, "_git", lambda cwd, *a: (1, "", "깨졌다") if a[0] == "ls-files" else real(cwd, *a))
        assert "확인 못 했다" in drop(at, sha, slots=False)["why"]
    assert at.is_dir() and drop(at, sha, slots=False)["removed"] is True
    assert "없다" in drop(at, sha, slots=False)["gone"]


def test_touched_work_goes_only_when_the_backup_holds_all_of_it(lab, road, monkeypatch):  # noqa: F811
    at, sha = work(lab, "i1")
    (at / "i1").write_text("손댄 것")
    (at / "새 것").write_text("하나")
    keep()
    assert "사람이 봐야 한다" in drop(at, sha)["why"]
    for name, text in (("i1", "또 손댔다"), ("새 것", "둘"), ("더", "셋")):
        was = (at / name).read_text() if (at / name).exists() else None
        (at / name).write_text(text)
        assert "사람이 봐야 한다" in drop(at, sha, work=True)["why"], name
        (at / name).unlink() if was is None else (at / name).write_text(was)
    os.makedirs(at / "안쪽")
    git(at / "안쪽", "init", "-q")                                       # 통째로 한 줄로 서고 백업이 못 담는다
    commit(at / "안쪽", "x", name="x")
    assert "사람이 봐야 한다" in drop(at, sha, work=True)["why"]
    subprocess.run(["rm", "-rf", str(at / "안쪽")], check=True)
    real = worktree_archive._git
    with monkeypatch.context() as m:
        m.setattr(worktree_archive, "_git", lambda cwd, *a: (1, "", "깨졌다") if a[0] == "ls-files" else real(cwd, *a))
        assert at.is_dir() and drop(at, sha, work=True).get("why")
    os.symlink("/없는 곳", at / "링크")                                  # 링크는 손댄 것으로 안 친다
    assert drop(at, sha, work=True)["removed"] is True


def test_the_main_checkout_is_never_a_leftover(lab, road):  # noqa: F811
    git(lab.far, "checkout", "-q", "-b", "i1")
    assert "본체" in keep()["why"] and backups() == []


def test_ledgers_over_the_cap_are_named_and_kept_in_the_backup(lab, road, monkeypatch):  # noqa: F811
    at, _sha = work(lab, "i1")
    for name, size in (("a", 10), ("b", errand.LEDGER_MAX + 1), ("c", 2000)):
        p = at / LEDGER.replace("2026-12-25-x", name)
        p.parent.mkdir(parents=True)
        p.write_text("가" * (size // 3) if name != "b" else "x" * size)
    monkeypatch.setattr(errand, "LEDGERS_MAX", 1500)
    got = keep()
    assert [r for r, _t in got["ledgers"]] == [".superpowers/sdd/a/progress.md"]
    assert got["left"] == [".superpowers/sdd/b/progress.md", ".superpowers/sdd/c/progress.md"]
    assert all(os.path.isfile(f"{got['backup']}/ignored/{r}") for r in got["left"])


def test_the_first_step_prunes_old_backups(lab, road):  # noqa: F811
    work(lab, "i1")
    old = f"{worktree_archive.ARCHIVE_DIR}/2026-01-01-old"
    os.makedirs(old)
    with open(f"{old}/meta.json", "w") as f:
        json.dump({"archived_at": "2026-01-01T00:00:00"}, f)
    keep()
    assert not os.path.exists(old) and len(backups()) == 1


def test_leftover_processes_are_reaped_after_the_removal(lab, road, monkeypatch):  # noqa: F811
    at, sha = work(lab, "i1")
    keep()
    seen = []
    monkeypatch.setattr(worktree_procs, "sweep", lambda under=None: seen.append((under, at.exists())) or {
        "reaped": [{"pid": 7, "name": "i1", "comm": "node"}], "kept": [], "reaped_kb": 2048})
    assert drop(at, sha)["procs"] == "거둠 1개(2MB · i1)" and seen == [(str(at), False)]


ROW = {"repo": "edge", "branch": "x", "path": "/x", "sha": "a" * 40, "slots": True, "work": False, "left": []}


@pytest.mark.parametrize("bad", [[], [{}], "x", [{**ROW, "branch": "-D"}], [{**ROW, "path": "x"}], [{**ROW, "sha": ""}],
                                 [{**ROW, "left": ["../x"]}]])
def test_the_values_are_checked(bad):
    errand.TABLE["wt_drop"].check({"trees": [ROW]})         # 바른 행은 받는다 — 아래는 바꾼 칸 때문에 거절된다
    with pytest.raises(errand.Refused):
        errand.TABLE["wt_drop"].check({"trees": bad})


# ── 훑기 ────────────────────────────────────────────────────────────────────

def test_the_sweep_asks_a_pc_once_for_all_of_its_leftovers(q, lab, road):  # noqa: F811
    road.down = "지금 닿지 않는다"
    ats = []
    for name in ("i1", "i2", "i3"):
        ats.append(land(q, lab, name)[0])
        assert q.drain()["merged"] == 1
    commit(ats[2], "더", name="more")
    road.down = ""
    got = sweep(q)
    assert (got["removed"], got["kept_unmerged"] + got["kept"]) == (2, 1)
    assert road.names() == ["wt_keep", "wt_drop"] and [a.exists() for a in ats] == [False, False, True]
    git(lab.far, "worktree", "remove", "--force", str(ats[2]))
    lab.told()
    road.asked.clear()
    assert sweep(q)["reasons"] == [] and road.asked == []           # 남은 것이 없으면 묻지 않는다


def test_a_branch_recut_under_the_same_name_is_not_a_leftover(q, lab, road):  # noqa: F811
    road.down = "지금 닿지 않는다"
    at, _sha = land(q, lab)
    assert q.drain()["merged"] == 1
    road.down = ""
    git(at, "reset", "-q", "--hard", lab.first)                     # 기준 브랜치에서 새로 판 것 — 머지한 커밋의 조상이다
    assert sweep(q)["removed"] == 0 and at.is_dir()


def test_an_unknown_list_of_a_pc_is_a_reason_not_nothing(q, lab, road):  # noqa: F811
    road.down = "지금 닿지 않는다"
    land(q, lab)
    assert q.drain()["merged"] == 1
    (lab.mirror / PC / "trees.json").write_text("{")
    assert any(PC in r for r in sweep(q)["reasons"])


def test_without_a_far_row_nothing_is_asked(q, lab, road, monkeypatch):  # noqa: F811
    import wtread
    monkeypatch.setattr(wtread, "_list_of", lambda pc: pytest.fail("다른 PC 의 목록을 읽었다"))
    fake_dev_ls(lab.hub)
    here = lab.root / "here"
    git(lab.hub, "worktree", "add", "-q", "-b", "x", str(here))
    commit(here, "여기", name="x")
    q.ask("x", "-")
    assert q.drain()["merged"] == 1 and not here.exists()
    sweep(q)
    assert road.asked == []


# ── 수리 ────────────────────────────────────────────────────────────────────

class Fix:
    def __init__(self):
        self.seen = ""
        self.sent, self.guard, self.clear, self.answer = [], [], (True, ""), ("수리", 0, "backgrounded · abcd1234 · x")

    def run(self, prompt, **kw):
        self.sent.append((prompt, kw))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def fix(q, lab, road, monkeypatch):  # noqa: F811
    """진짜 `launch_repair`. 띄우기만 대역이고 무엇을 받았는지 적는다."""
    fix = Fix()
    monkeypatch.setattr(merge_worker, "launch_repair", REPAIR)
    monkeypatch.setattr(sessguard, "clear_for_launch", lambda conn, iid, **kw: fix.guard.append(kw) or fix.clear)
    monkeypatch.setattr(dispatch, "run_claude", fix.run)
    monkeypatch.setattr(dispatch, "until_seen", lambda pc, bg: fix.seen)
    return fix


def clash(q, lab):  # noqa: F811
    """작업자의 브랜치와 관제소의 기준 브랜치가 같은 파일을 고쳤다 → (워크트리, 큐 번호, 지금의 기준 브랜치)."""
    at, _sha = work(lab, "i1", file="같은 것")
    rid = q.ask()
    return at, rid, commit(lab.hub, "관제소가 고쳤다", name="같은 것")


def test_a_conflict_is_repaired_at_the_source(q, lab, fix):  # noqa: F811
    here = lab.root / "here"
    git(lab.hub, "worktree", "add", "-q", "-b", "i1", str(here))
    at, rid, base = clash(q, lab)
    stale = lab.ref("refs/heads/main", lab.far)
    q.drain()
    assert q.req(rid)["state"] == "failed"
    (prompt, kw), = fix.sent
    assert (kw["pc"], kw["cwd"], kw["issue_id"], fix.guard) == (PC, str(at), q.iid, [{"pick": PC}])
    ref = "refs/pc/hub1/heads/main"
    assert lab.ref(ref, lab.far) == base and lab.ref("refs/heads/main", lab.far) == stale      # 펴진 기준 브랜치는 안 건드린다
    assert f"git merge {ref}" in prompt and "git merge main" not in prompt and f"이 세션은 `{PC}` 에서 돈다" in prompt
    assert "{wd_bin}/merge-request" in prompt and config.CLI_BIN + "/" not in prompt
    prompt_pieces.fill_machine(prompt)                              # 남은 자리표시가 없다
    for k in ("user.name", "user.email"):
        git(at, "config", k, "t")
    p = subprocess.run(["git", "-C", str(at), "merge", ref], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})
    assert "CONFLICT" in p.stdout                                   # 거기서 같은 충돌이 난다
    s, = tracker.sessions_for(q.conn, q.iid)
    assert (s["origin"], s["pc"], s["bg_id"]) == ("repair", PC, "abcd1234")


@pytest.mark.parametrize("verdict", ["conflict", "gate_red", "sync_conflict"])
def test_the_words_of_a_repair_match_where_it_runs(q, verdict):  # noqa: F811
    row = {"id": 1, "issue_id": q.iid, "repo": "edge", "branch": "x", "base": "main", "pc": "", "again": ""}
    here = merge_worker.repair_prompt(row, verdict, "까닭 {wd_dir}")
    there = merge_worker.repair_prompt({**row, "pc": PC}, verdict, "까닭 {wd_dir}", "refs/pc/hub1/heads/main")
    assert "refs/pc" not in here and "{wd_bin}" not in here and "에서 돈다" not in here
    assert "git merge refs/pc/hub1/heads/main" in there and "git merge main" not in there and "게이트 로그와 임시 폴더는 관제소 PC" in there


def held(q):  # noqa: F811
    return [x for x in q.logs() if x.startswith("[머지 수리 보류]")]


@pytest.mark.parametrize("how", ["창구", "목록", "띄우기"])
def test_a_repair_waits_for_a_pc_that_is_away_and_goes_when_it_is_back(q, lab, fix, monkeypatch, how):  # noqa: F811
    clash(q, lab)
    good, trees, real = fix.answer, lab.mirror / PC / "trees.json", farside.ask
    was = trees.read_text()

    def ask(pc, do, *a, **k):
        if do == "probe":
            raise farside.Away("끊겼다")
        return real(pc, do, *a, **k)
    if how == "창구":
        monkeypatch.setattr(farside, "ask", ask)
    elif how == "목록":
        trees.write_text("{")
    else:
        fix.answer = dispatch.PutOff(("수리", 2, "refused: w1 이 지금 닿지 않는다"))
    q.drain()
    assert len(held(q)) == 1 and held(q)[0].endswith(merge_worker.HELD_AWAY_TAIL) and len(fix.sent) == int(how == "띄우기")
    if how != "띄우기":
        assert merge_worker.sweep_held_repairs(q.conn)["waiting"] == 1 and len(held(q)) == 1       # 훑을 때마다 줄이 안 쌓인다
    monkeypatch.setattr(farside, "ask", real)
    trees.write_text(was)
    fix.answer = good
    assert merge_worker.sweep_held_repairs(q.conn)["relaunched"] == 1
    assert fix.sent[-1][1]["pc"] == PC and any(x.startswith("[머지 수리 발사]") for x in q.logs())


def test_a_session_working_on_the_pc_holds_the_repair_until_it_ends(q, lab, fix, monkeypatch):  # noqa: F811
    """가드는 진짜다 — 산 세션 목록만 대역이다."""
    at, _rid, _base = clash(q, lab)
    tracker.add_session(q.conn, q.iid, "작업", "", "11112222", pc=PC)
    rows = [{"bg": "11112222", "sid": "", "status": "busy", "cwd": str(at), "sock": "", "kind": "bg", "pc": PC, "lost": False}]
    monkeypatch.setattr(sessguard, "clear_for_launch", CLEAR)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: list(rows))
    q.drain()
    assert fix.sent == [] and len(held(q)) == 1 and held(q)[0].endswith(merge_worker.HELD_FAR_TAIL) and "11112222" in held(q)[0]
    assert merge_worker.sweep_held_repairs(q.conn)["waiting"] == 1 and fix.sent == []
    rows.clear()
    for name in ("lost_why", "away_why"):                   # w1 이 이어져 있고 산 목록이 새것이다 — 그 세션은 끝났다
        monkeypatch.setattr(sessguard, name, lambda pc: "")
    assert merge_worker.sweep_held_repairs(q.conn)["relaunched"] == 1 and fix.sent[0][1]["pc"] == PC


def test_a_launch_that_keeps_being_put_off_tells_the_person_once(q, lab, fix):  # noqa: F811
    clash(q, lab)
    fix.answer = dispatch.PutOff(("수리", 2, "refused: w1 의 자리가 없다"))
    q.drain()
    for _ in range(3):
        merge_worker.sweep_held_repairs(q.conn)
    assert len(fix.sent) == 4 and len([m for _t, m in q.notes if "수리 세션 미발사" in m]) == 1


@pytest.mark.parametrize("how,waits", [(farside.Gone("w1 에 그 저장소가 없다"), False), (farside.Refused("받지 않는 물음이다"), False),
                                       (farside.Failed("창구의 코드가 다르다", "version"), False), (farside.Failed("자리가 없다", "busy"), True),
                                       (farside.Away("끊겼다"), True)])
def test_only_what_clears_by_waiting_is_held_for_the_pc(q, lab, fix, monkeypatch, how, waits):  # noqa: F811
    clash(q, lab)
    real = farside.ask

    def ask(pc, do, *a, **k):
        if do == "probe":
            raise how
        return real(pc, do, *a, **k)
    monkeypatch.setattr(farside, "ask", ask)
    q.drain()
    assert fix.sent == [] and len(held(q)) == int(waits)
    said = [m for _t, m in q.notes if "수리 세션 미발사" in m]
    assert len(said) == 1 and how.why[:20] in said[0] and ("직접 봐야 한다" in said[0]) != waits


@pytest.mark.parametrize("listed", ["요청보다 낡음", "요청 뒤"])
def test_a_list_older_than_the_request_does_not_say_there_is_no_worktree(q, lab, fix, listed):  # noqa: F811
    """만든 지 몇 초 안의 워크트리는 아직 목록에 없다 — 낡은 목록이면 기다린다."""
    _at, rid, _base = clash(q, lab)
    trees = lab.mirror / PC / "trees.json"
    was = trees.read_text()
    d = json.loads(was)
    for v in d["repos"].values():
        v["trees"] = [t for t in v["trees"] if t["branch"] != "i1"]
    trees.write_text(json.dumps(d))
    if listed == "요청보다 낡음":
        then = time.time() - 3600
        os.utime(trees, (then, then))
    else:
        then = time.time() + 5
        os.utime(trees, (then, then))
    q.drain()
    said = [m for _t, m in q.notes if "수리 세션 미발사" in m]
    assert fix.sent == [] and len(said) == 1
    if listed == "요청 뒤":
        assert held(q) == [] and "직접 봐야 한다" in said[0]
        return
    assert len(held(q)) == 1 and "직접 봐야 한다" not in said[0]
    assert merge_worker.sweep_held_repairs(q.conn)["waiting"] == 1
    trees.write_text(was)
    assert merge_worker.sweep_held_repairs(q.conn)["relaunched"] == 1 and fix.sent[0][1]["pc"] == PC


def test_the_repair_session_has_its_number_at_once(q, lab, fix):  # noqa: F811
    """비워 두면 거기 보낸 글이 8초 동안 「이 이슈의 세션이 아니다」로 거절된다."""
    fix.seen = "abcd1234-0000-0000-0000-000000000000"
    clash(q, lab)
    q.drain()
    s, = tracker.sessions_for(q.conn, q.iid)
    assert s["claude_sid"] == fix.seen


def test_a_repair_that_may_have_started_is_not_started_again(q, lab, fix):  # noqa: F811
    clash(q, lab)
    fix.answer = errand.Unsure("launch", 30, "답이 없다")
    q.drain()
    assert len(fix.sent) == 1 and held(q) == [] and any("떴는지 모른다" in m for _t, m in q.notes)
    tie = fix.sent[0][1]["tie"]
    assert tie["origin"] == "repair" and tie["branch"] == "i1"
    assert merge_worker.sweep_held_repairs(q.conn) == {"relaunched": 0, "waiting": 0, "deferred": 0, "reasons": []} and len(fix.sent) == 1


def test_a_repair_found_never_started_waits_for_the_tick(q, lab, fix, monkeypatch):  # noqa: F811
    good = fix.answer
    clash(q, lab)
    fix.answer = errand.Unsure("launch", 30, "답이 없다")
    q.drain()
    r = {"id": 7, "issue_id": q.iid, "payload": {"tie": fix.sent[0][1]["tie"], "display": "merge-1-i1"}}
    monkeypatch.setattr(errand, "settle", lambda conn, *, undone, **k: undone(r, PC, "") or [])
    n = len(q.notes)
    for _ in range(2):
        batch.settle_asks(q.conn)
    assert len(held(q)) == 1 and "안 떴다" in held(q)[0] and len(q.notes) == n + 1
    fix.answer = good
    assert merge_worker.sweep_held_repairs(q.conn)["relaunched"] == 1
    assert len(fix.sent) == 2 and any(x.startswith("[머지 수리 발사]") for x in q.logs())


def test_a_retried_request_that_is_put_off_again_tells_the_person_again(q, lab, fix):  # noqa: F811
    """「재시도」는 같은 큐 번호를 다시 쓴다 — 앞 실패의 보류 줄이 이번 알림을 삼키지 않는다."""
    _at, rid, _base = clash(q, lab)
    fix.answer = dispatch.PutOff(("수리", 2, "refused: w1 의 자리가 없다"))
    q.drain()
    q.conn.execute("UPDATE merge_request SET state='approved' WHERE id=?", (rid,))
    q.conn.commit()
    q.drain()
    assert len(fix.sent) == 2 and len([m for _t, m in q.notes if "수리 세션 미발사" in m]) == 2


def unsettled(q, lab, fix):  # noqa: F811
    """띄웠는데 떴는지 모른다 → (큐 번호, 그 부탁을 정산하는 함수 — 「안 떴다」)."""
    _at, rid, _base = clash(q, lab)
    fix.answer = errand.Unsure("launch", 30, "답이 없다")
    q.drain()
    since = tracker._now()

    def not_started(at=since):
        merge_worker.repair_not_started(q.conn, rid, "conflict", "", since=at)
    return rid, not_started


def test_a_repair_that_never_starts_is_handed_to_the_person_after_three_relaunches(q, lab, fix):  # noqa: F811
    _rid, not_started = unsettled(q, lab, fix)
    for _ in range(merge_worker.UNSTARTED_LIMIT):
        not_started(tracker._now())                             # 다시 띄운 것마다 보낸 때가 새것이다
        assert merge_worker.sweep_held_repairs(q.conn)["relaunched"] == 1
    n, ask = len(q.notes), tracker._now()
    for _ in range(2):
        not_started(ask)
    assert len(q.notes) == n + 1 and "직접 봐야 한다" in q.notes[-1][1]
    assert merge_worker.sweep_held_repairs(q.conn) == {"relaunched": 0, "waiting": 0, "deferred": 0, "reasons": []}
    assert len(fix.sent) == 1 + merge_worker.UNSTARTED_LIMIT == 4


def test_a_repair_the_person_launched_after_the_hand_over_and_that_never_started_is_told_again(q, lab, fix):  # noqa: F811
    rid, not_started = unsettled(q, lab, fix)
    for _ in range(merge_worker.UNSTARTED_LIMIT):
        not_started(tracker._now())
        merge_worker.sweep_held_repairs(q.conn)
    not_started(tracker._now())
    q.conn.execute("UPDATE issue_log SET at='2000-01-01T00:00:00' WHERE text LIKE '[머지 수리 넘김]%'")    # 넘긴 지 오래됐다
    q.conn.commit()
    merge_worker.launch_repair(dict(q.req(rid)), "conflict", "충돌: a")     # 사람이 누른다. 답을 또 잃었다
    n, ask = len(q.notes), tracker._now()
    for _ in range(2):
        not_started(ask)
    assert len(q.notes) == n + 1 and "직접 봐야 한다" in q.notes[-1][1]
    assert held(q) == [] or merge_worker.sweep_held_repairs(q.conn)["relaunched"] == 0


def test_a_repair_the_person_launched_before_settlement_is_not_held_again(q, lab, fix):  # noqa: F811
    good = fix.answer
    rid, not_started = unsettled(q, lab, fix)
    fix.answer = good
    merge_worker.launch_repair(dict(q.req(rid)), "conflict", "충돌: a")          # 「수리 세션 띄우기」
    n = len(q.notes)
    not_started()
    assert held(q) == [] and len(q.notes) == n


def test_an_ask_settled_twice_across_a_resume_is_held_once(q, lab, fix):  # noqa: F811
    """정산이 「안 떴다」를 처리하고 끝을 못 적고 죽었다 — 그 사이 훑기가 다시 띄웠으면 같은 부탁은 더 안 건다."""
    _rid, not_started = unsettled(q, lab, fix)
    past = "2000-01-01T00:00:00"
    not_started(past)
    assert merge_worker.sweep_held_repairs(q.conn)["relaunched"] == 1
    not_started(past)
    assert len(held(q)) == 1


def test_a_repair_settled_later_is_a_repair_not_a_round(q, lab, fix, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    q.conn.execute("UPDATE issue SET state='open', tags='wait:merge' WHERE id=?", (q.iid,))
    q.conn.commit()
    r = {"id": 7, "issue_id": q.iid, "created": tracker._now(), "kind": "launch",
         "payload": {"display": "merge-1-i1", "skip_perms": True, "tie": {"origin": "repair", "branch": "i1"}}}
    for _ in range(2):
        issues.bind_settled(q.conn, r, {"id8": "abcd1234", "pc": PC, "via": "merge-1-i1"})
    (s,) = [dict(x) for x in q.conn.execute("SELECT * FROM issue_session")]
    assert (s["origin"], s["bg_id"], s["pc"], s["tmux"]) == ("repair", "abcd1234", PC, "merge-1-i1")
    row = tracker.get(q.conn, q.iid)
    assert row["state"] == "open" and row["tags"] == "wait:merge"
    assert len([x for x in q.logs() if x.startswith("[머지 수리 발사] i1 — 세션 abcd1234")]) == 1


@pytest.mark.parametrize("other", [False, True])
def test_a_repair_on_a_closed_issue_is_not_told_to_be_stopped(q, monkeypatch, other):  # noqa: F811
    """수리는 대개 닫힌 이슈 위에서 뜬다. 닫힌 것은 끌 까닭이 아니고, 다른 산 세션과 겹친 것만 알린다."""
    said = []
    monkeypatch.setattr(issues.notify, "emit", lambda kind, title, **k: said.append(k["body"]))
    live = [{"bg": b, "sid": "", "status": "busy", "cwd": "", "sock": "", "kind": "bg", "pc": PC, "lost": False}
            for b in ["abcd1234"] + ["11112222"] * other]
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: live)
    if other:
        tracker.add_session(q.conn, q.iid, "작업", "", "11112222", pc=PC)
    q.conn.execute("UPDATE issue SET state='done' WHERE id=?", (q.iid,))
    q.conn.commit()
    r = {"id": 7, "issue_id": q.iid, "created": tracker._now(), "kind": "launch",
         "payload": {"display": "merge-1-i1", "tie": {"origin": "repair", "branch": "i1"}}}
    issues.bind_settled(q.conn, r, {"id8": "abcd1234", "pc": PC, "via": "merge-1-i1"})
    assert len(said) == int(other) and all("다른 세션도 떴다" in x and "닫혔다" not in x for x in said)


def test_a_repair_already_written_is_not_a_launch_without_a_round(q):
    q.conn.execute("INSERT INTO work(executor_id,kind,state,issue_id,payload,result,created,updated) VALUES('local','launch','done',?,"
                   "'{\"ask\": \"x\"}','{\"id8\": \"abcd1234\"}','2026-01-01','2026-01-01')", (q.iid,))
    q.conn.commit()
    assert len(tracker.loose_launches(q.conn, "2026-02-01")) == 1
    tracker.add_session(q.conn, q.iid, "수리", "", "abcd1234", origin="repair", pc=PC)
    assert tracker.loose_launches(q.conn, "2026-02-01") == []


def test_a_repair_without_its_worktree_is_not_launched(q, lab, fix):  # noqa: F811
    at, _rid, _base = clash(q, lab)
    git(at, "checkout", "-q", "-b", "딴것")                          # 목록은 아직 옛것이다
    q.drain()
    assert fix.sent == [] and fix.guard == [] and any("그 브랜치가 없다" in m for _t, m in q.notes)


# ── 훅 ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("gated", [True, False])
@pytest.mark.parametrize("pc", [PC, "-"])
def test_a_hook_that_reaps_by_name_does_not_see_a_far_branch_as_the_hubs(q, lab, road, pc, gated):  # noqa: F811
    """EdgeSquare 의 post-merge 처럼 이름으로 슬롯을 거두는 훅. 관제소에 같은 이름의 딴 워크트리가 있다."""
    here = lab.root / "here"
    if pc == PC:
        work(lab, "x")
    git(lab.hub, "worktree", "add", "-q", "-b", "x", str(here))
    commit(here, "여기", name="hub-x")
    fake_dev_ls(lab.hub)
    hook = lab.hub / ".git" / "hooks" / "post-merge"
    hook.write_text('#!/bin/sh\nfor b in ${GIT_REFLOG_ACTION#merge } $WATCHDOG_MERGED_BRANCHES; do\n'
                    f'  git worktree list --porcelain | grep -qx "branch refs/heads/$b" && echo "$b" >> {lab.root}/reaped\ndone\nexit 0\n')
    hook.chmod(0o755)
    if gated:
        q.advance()
    q.ask("x", pc)
    assert q.drain()["merged"] == 1
    assert (lab.root / "reaped").exists() == (pc == "-")
