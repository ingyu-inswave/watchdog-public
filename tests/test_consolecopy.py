"""사본 보내기(`consolecopy`, 이슈 #20676) — 가짜 PC 에 진짜 rsync, git, sqlite 로 보낸다."""
import contextlib
import datetime
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess

import pytest

import config
import consolecopy as cc
import consolecopy_restore
import copystate
import defaults
import pcs
import showreg
import state_backup
import teamapi
import tracker
import wdhome
from copy_fake import TARGET, FakePC
from helpers import git_commit, git_tester as git

pytestmark = pytest.mark.skipif(not shutil.which("rsync"), reason="rsync 없음")
# 오늘 정오 — 가짜 PC 의 손질(`copy-tidy`)은 진짜 시계로 사흘 지난 trash 를 지운다. 날짜를 박으면 나흘 뒤부터 진다(이슈 #20760).
NOW = datetime.datetime.combine(datetime.date.today(), datetime.time(12)).timestamp()
DAY = 86400
VALUE = "s3cr3t-VALUE-9f1c"
PW = ":" + VALUE + "@"               # 주소에 이어 붙인다 — 한 글자열로 적으면 커밋 때 비밀값 가리기가 시험을 바꾼다
STEPS = ["PC", "되살리는 프로그램", "떠 두기", "DB", "상태 파일", "저장소", "증거와 임시 자리", "대화 기록", "DB 벌", "요약", "손질"]


class World:
    """관제소 하나와 사본 PC 하나. `home` 이 이 PC 의 홈이다."""

    def __init__(self, tmp, monkeypatch):
        self.tmp, self.mp = tmp, monkeypatch
        self.home, self.wd = tmp / "me", tmp / "me" / ".watchdog"
        self.pc = FakePC(tmp / "pc")
        self.argv = []

    def conn(self):
        return tracker.connect()

    def set_pc(self, name):
        with_conn = self.conn()
        defaults.put(with_conn, "copy.pc", name)
        with_conn.commit()
        with_conn.close()

    def send(self, now=NOW):
        held = cc._try_lock()
        assert held is not None
        with held:
            return cc.send(now)

    def steps(self, now=NOW):
        return {s["name"]: s for s in copystate.status("lg", now)["steps"]}

    def manifest(self):
        return json.loads((self.pc.copy / "manifest.json").read_text())

    def issue(self, state="doing"):
        c = self.conn()
        iid = tracker.create(c, "이슈", size="S")
        tracker.update(c, iid, state=state)
        c.commit()
        c.close()
        return iid

    def set_state(self, iid, state):
        c = self.conn()
        tracker.update(c, iid, state=state)
        c.commit()
        c.close()


def put(path, text="x", mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    path.chmod(mode)
    return path


@pytest.fixture
def w(tmp_path, monkeypatch):
    (tmp_path / "pc").mkdir()
    w = World(tmp_path, monkeypatch)
    w.wd.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(w.home))
    monkeypatch.setenv("WATCHDOG_HOME", str(w.wd))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("WATCHDOG_WEBPUSH_TOKEN_FILE", raising=False)
    monkeypatch.setattr(config, "PC_SSH_BIN", w.pc.ssh)
    monkeypatch.setattr(config, "PC_SSH_KEY", str(put(w.home / ".ssh" / "id_pc", VALUE, 0o600)))
    monkeypatch.setattr(config, "TOKEN_PATH", str(put(w.wd / "token", VALUE, 0o600)))
    monkeypatch.setattr(config, "TLS_CERT", str(put(w.wd / "tls" / "box.crt", "cert")))
    monkeypatch.setattr(config, "TLS_KEY", str(put(w.wd / "tls" / "box.key", VALUE, 0o600)))
    monkeypatch.setattr(config, "FIREBASE_KEY", str(w.wd / "firebase-key.json"))
    monkeypatch.setattr(config, "APP_PUSH_KEY", str(w.wd / "app-push-key.pem"))
    monkeypatch.setattr(cc.sitecfg, "site_path", lambda: str(w.wd / "site.toml"))
    monkeypatch.setattr(cc.teamapi, "token_file", lambda: str(w.wd / "team-token"))
    monkeypatch.setattr(showreg, "PROOF_ROOT", str(w.home / ".cache" / "session-proof"))
    monkeypatch.setattr(cc, "MIN_FREE", 0)
    talk = w.home / ".claude" / "projects"
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(talk))
    put(talk / "-p" / "a.jsonl", "말\n")
    put(w.wd / "files" / "1" / "첨부.txt", "첨부")
    put(w.wd / "reports" / "r.html", "리포트")
    monkeypatch.setattr(state_backup, "_plugin_sources", lambda: [])
    monkeypatch.setattr(state_backup, "plugin_failures", lambda: {})
    for mod, attr, name in ((state_backup.issue_file, "FILES_DIR", "files"), (state_backup.issue_report, "REPORTS_DIR", "reports")):
        monkeypatch.setattr(mod, attr, str(w.wd / name))
    # 저장소 하나, 워크트리 하나
    w.repo = w.home / "git" / "app"
    w.repo.mkdir(parents=True)
    git(w.repo, "init", "-q", "-b", "main")
    git_commit(w.repo, "첫", **{"a.txt": "a\n", "b.txt": "b\n", ".gitignore": "HANDOFF.md\n*.keep\n.env*\n"})
    git(w.repo, "remote", "add", "origin", "https://me" + PW + "example.com/x/app.git")
    w.wt = w.home / "wt" / "w1"
    git(w.repo, "worktree", "add", "-q", "-b", "topic/w1", str(w.wt))
    for key in list(config.MERGE_REPOS):
        monkeypatch.delitem(config.MERGE_REPOS, key)
    monkeypatch.setitem(config.MERGE_REPOS, "app", {"path": str(w.repo), "base": "main"})
    c = w.conn()
    for name, ssh in (("tower", "local"), ("lg", TARGET)):
        c.execute("INSERT INTO pc(name, ssh, created, updated) VALUES(?,?,?,?)", (name, ssh, "x", "x"))
    c.commit()
    c.close()
    w.set_pc("lg")
    real = subprocess.run

    def spy(argv, *a, **k):
        w.argv.append(argv)
        return real(argv, *a, **k)
    monkeypatch.setattr(subprocess, "run", spy)
    return w


def cat(path):
    return pathlib.Path(path).read_text()


def rows(db):
    c = sqlite3.connect(db)
    try:
        return c.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    finally:
        c.close()


# ── 한 회차 ──────────────────────────────────────────────────────────────

def test_two_rounds_end_to_end(w):
    iid, gone = w.issue(), w.issue()
    put(w.home / ".cache" / "session-proof" / f"{iid}-topic" / "p.png", "그림")
    put(w.home / ".cache" / f"i{iid}" / "note.md", "메모")
    put(w.home / ".cache" / f"i{gone}" / "note.md", "메모")
    put(w.wt / "a.txt", "고침\n")
    put(w.wt / "HANDOFF.md", "인계\n")
    ok, line = w.send()
    assert ok, line
    assert list(w.steps()) == STEPS
    copy = w.pc.copy
    assert cat(copy / "state/files/1/첨부.txt") == "첨부" and cat(copy / "projects/claude/-p/a.jsonl") == "말\n"
    assert cat(copy / f"proof/{iid}-topic/p.png") == "그림" and cat(copy / f"scratch/i{gone}/note.md") == "메모"
    keep, = (copy / "db/keep").iterdir()
    assert rows(keep / "tracker.db") == rows(copy / "db/cur/tracker.db") == 2
    assert not (w.wd / "console-copy" / "stage").exists()
    assert os.access(copy / "bin/console-copy", os.X_OK)
    refs = git(copy / "repo/app.git", "for-each-ref", "--format=%(refname)").split()
    assert {"refs/heads/main", "refs/heads/topic/w1", "refs/wip/tower/w1"} <= set(refs)
    m = w.manifest()
    assert (m["version"], m["complete"], m["failed"], m["ok_at"], m["console_home"], m["home"]) == (1, True, [], NOW, ".watchdog", str(w.home))
    assert {"name": "files", "path": "files"} in m["trees"] and {"name": "tracker.db", "path": tracker.DB_PATH} in m["dbs"]
    assert m["repos"] == [{"key": "app", "path": "git/app", "base": "main", "branch": "main", "url": "https://example.com/x/app.git"}]
    assert {x["id"]: (x["path"], x["branch"], bool(x["commit"])) for x in m["worktrees"]} == {
        "_main": ("git/app", "main", False), "w1": ("wt/w1", "topic/w1", True)}
    assert copystate.status("lg", NOW)["ok_at"] is not None

    # 둘째 회차 — 고치고, 더하고, 지우고, 이슈 하나는 끝난다
    (w.wd / "files/1/첨부.txt").unlink()
    put(w.wd / "files/2/새것.txt", "새것")
    w.set_state(gone, "done")
    git(w.repo, "branch", "later")
    assert w.send(NOW + 600)[0]
    assert (copy / "state/files/1/첨부.txt").exists(), "같은 날에는 따라 지우지 않는다"
    assert (copy / "state/files/2/새것.txt").exists() and (copy / f"scratch/i{gone}/note.md").exists()
    assert len(list((copy / "db/keep").iterdir())) == 2
    # 이튿날 — 따라 지우되 trash 로
    git(w.repo, "branch", "-D", "later")
    assert w.send(NOW + DAY)[0]
    day = cc.time.strftime("%Y%m%d", cc.time.localtime(NOW + DAY))
    assert not (copy / "state/files/1/첨부.txt").exists() and cat(copy / f"trash/{day}/state/files/1/첨부.txt") == "첨부"
    assert not (copy / f"scratch/i{gone}").exists() and cat(copy / f"trash/{day}/scratch/i{gone}/note.md") == "메모"
    assert cat(copy / f"scratch/i{iid}/note.md") == "메모" and (copy / f"proof/{iid}-topic/p.png").exists()
    assert "refs/heads/later" not in git(copy / "repo/app.git", "for-each-ref", "--format=%(refname)").split()


def test_off_does_nothing(w):
    w.set_pc("")
    assert cc.run_batch()[0] and w.send()[0]
    assert not w.pc.commands() and not os.path.exists(copystate.path())


def test_a_quiet_round_sends_almost_nothing(w):
    put(w.wd / "files/big", b"\0" * 3_000_000)
    assert w.send()[0]
    assert w.steps()["상태 파일"]["bytes"] > 2_000_000
    assert w.send(NOW + 600)[0]
    assert w.steps()["상태 파일"]["bytes"] < 10_000


# ── 멈추는 갈래 ──────────────────────────────────────────────────────────

def test_unreachable_pc_stops_early(w):
    w.pc.fail_on(("", 255, "ssh: connect to host lg port 22: No route to host"))
    ok, line = w.send()
    assert not ok and "닿지 않는다" in line
    assert list(w.steps()) == ["PC"] and copystate.status("lg", NOW)["ok_at"] is None


def test_old_agent_stops_with_how_to_fix(w):
    w.pc.patch_agent("AGENT_VERSION = 13 ", "AGENT_VERSION = 5 ")
    ok, line = w.send()
    assert not ok and "판 5" in line and "bin/pc check lg" in line and list(w.steps()) == ["PC"]


def test_small_disk_stops(w):
    w.mp.setattr(cc, "MIN_FREE", 1 << 60)
    ok, line = w.send()
    assert not ok and "디스크가 모자란다" in line and list(w.steps()) == ["PC"]


def test_first_copy_needs_room_for_what_is_left_of_it(w):
    c = w.conn()
    r = cc._Round(c, "lg", NOW)
    r.repos = cc.repos()
    put(w.wd / "files/big", os.urandom(5_000_000))
    cc._try_lock().close()
    first = r.need(100_000_000)
    assert first > 5_000_000
    assert first - r.need(97_000_000) == 3_000_000, "이미 놓은 만큼은 다시 요구하지 않는다"
    copystate.begin("lg", NOW)
    copystate.finish(NOW, True)
    assert r.need(1) == 0
    c.close()


def test_unregistered_pc(w):
    c = w.conn()
    c.execute("DELETE FROM pc WHERE name='lg'")
    c.commit()
    c.close()
    ok, line = w.send()
    assert not ok and "등록 안 된 PC: lg" in line


# ── 지는 걸음 ────────────────────────────────────────────────────────────

def test_a_failed_step_does_not_stop_the_rest(w):
    w.pc.fail_on(("git-receive-pack", 1, "fatal: no space"))
    ok, line = w.send()
    st = w.steps()
    assert not ok and "저장소" in line and list(st) == STEPS
    assert [n for n in STEPS if not st[n]["ok"]] == ["저장소"] and "app:" in st["저장소"]["err"]
    m = w.manifest()
    assert (m["complete"], m["failed"], m["ok_at"]) == (False, ["저장소"], None)
    w.pc.fail_on()
    assert w.send(NOW + 600)[0] and w.manifest()["complete"] is True


def test_rsync_23_fails_and_24_passes(w):
    real = cc._Round.rsync

    def rc(n):
        def fake(self, *a, data=None):
            got = real(self, *a, data=data)
            return (n, "rsync: [sender] boom\nrsync error: x", got[2]) if any("projects/" in str(x) for x in a) else got
        return fake
    w.mp.setattr(cc._Round, "rsync", rc(23))
    ok, _ = w.send()
    assert not ok and "rsync rc 23: rsync: [sender] boom" in w.steps()["대화 기록"]["err"]
    w.mp.setattr(cc._Round, "rsync", rc(24))
    assert w.send(NOW + 600)[0]


def test_folder_replaced_by_file_goes_through_at_once(w):
    put(w.wd / "files/x/deep", "옛것")
    iid = w.issue()
    box = w.home / ".cache" / f"i{iid}"
    put(box / "d/deep", "옛것")
    put(box / "same", "그대로")
    assert w.send()[0]
    for d, top in ((w.wd / "files/x", None), (box / "d", None)):
        shutil.rmtree(d)
        put(d, "이제 파일")
    ok, line = w.send(NOW + 600)
    assert ok, line
    assert cat(w.pc.copy / "state/files/x") == "이제 파일" and cat(w.pc.copy / f"scratch/i{iid}/d") == "이제 파일"
    day = cc.time.strftime("%Y%m%d", cc.time.localtime(NOW))
    assert cat(w.pc.copy / f"trash/{day}/scratch/i{iid}/d/deep") == "옛것" and cat(w.pc.copy / f"scratch/i{iid}/same") == "그대로"


def test_branch_that_became_a_folder(w):
    git(w.repo, "branch", "a")
    assert w.send()[0]
    git(w.repo, "branch", "-D", "a")
    git(w.repo, "branch", "a/b")
    ok, line = w.send(NOW + 600)
    assert ok, line
    refs = git(w.pc.copy / "repo/app.git", "for-each-ref", "--format=%(refname)").split()
    assert "refs/heads/a/b" in refs and "refs/heads/a" not in refs


def test_refs_taken_from_another_pc_do_not_go_twice(w, monkeypatch):
    def there():
        return {r for r in git(w.pc.copy / "repo/app.git", "for-each-ref", "--format=%(refname)").split() if r.startswith("refs/pc/")}
    old = git(w.repo, "rev-parse", "main")
    git_commit(w.repo, "둘", **{"a.txt": "b\n"})
    new = git(w.repo, "rev-parse", "main")
    for ref, sha in (("heads/same", new), ("pc/lab/heads/same", new), ("pc/lab/shown/same", new), ("pc/lab/moving/same", new), ("pc/lab/heads/main", old), ("handoff/h", new),
                     ("pc/lab/handoff/h", new), ("pc/lab/heads/only", old), ("pc/lab/gone/20261225-101112/heads/same", new), ("remotes/origin/main", new), ("pc/lab/origin/main", new)):
        git(w.repo, "update-ref", "refs/" + ref, sha)
    session_pc(w)
    monkeypatch.setattr(cc.sessguard, "has_far", lambda: True)
    ok, line = w.send()
    assert ok, line
    kept = {"refs/pc/lab/shown/same", "refs/pc/lab/heads/main", "refs/pc/lab/heads/only", "refs/pc/lab/gone/20261225-101112/heads/same"}
    assert there() == kept
    git(w.repo, "update-ref", "-d", "refs/pc/lab/heads/only")
    assert w.send(NOW + DAY)[0]
    assert there() == kept - {"refs/pc/lab/heads/only"}, "뺀 것이 있어도 따라 지운다"


def session_pc(w):
    c = w.conn()
    c.execute("UPDATE pc SET jobs='session' WHERE ssh<>'local'")
    c.commit()
    c.close()


def test_without_a_session_pc_nobody_is_asked_about_far_ones(w, monkeypatch):
    """사본 PC 만 있는 한 PC 구성 — `has_far` 는 SQL 이다."""
    git(w.repo, "update-ref", "refs/pc/lab/heads/main", "main")
    asked = []
    monkeypatch.setattr(cc.sessguard, "has_far", lambda: asked.append(1) or True)
    ok, line = w.send()
    assert ok, line
    assert not asked
    assert "refs/pc/lab/heads/main" in git(w.pc.copy / "repo/app.git", "for-each-ref", "--format=%(refname)").split()


@pytest.mark.parametrize("far", ["없다", "모른다", "너무 많다"])
def test_nothing_is_left_out_of_the_copy_when_it_would_not_help(w, monkeypatch, far):
    git(w.repo, "update-ref", "refs/pc/lab/heads/main", "main")
    if far == "모른다":
        def has_far():
            raise cc.sessguard.RegistryError("x")
        monkeypatch.setattr(cc.sessguard, "has_far", has_far)
    elif far == "너무 많다":
        monkeypatch.setattr(cc.sessguard, "has_far", lambda: True)
        monkeypatch.setattr(cc, "_TWICE_MAX", 0)
    w.argv.clear()
    assert cc._twice(str(w.repo)) == []
    assert bool(w.argv) == (far == "너무 많다")


def test_every_stash_goes_and_hooks_do_not_run(w):
    hook = put(w.repo / ".git/hooks/pre-push", f"#!/bin/sh\ntouch {w.tmp}/ran\nexit 1\n", 0o755)
    for n in (1, 2):
        put(w.repo / "a.txt", f"치움{n}\n")
        git(w.repo, "stash", "push", "-q", "-m", f"s{n}")
    for at in (NOW, NOW + DAY):
        ok, line = w.send(at)
        assert ok, line
        bare = w.pc.copy / "repo/app.git"
        assert [git(bare, "rev-parse", f"refs/kept/stash{x}") for x in ("", "-1")] == git(w.repo, "stash", "list", "--format=%H").split()
    assert hook.exists() and not (w.tmp / "ran").exists()


def test_plugin_failure_is_named(w):
    w.mp.setattr(state_backup, "plugin_failures", lambda: {"meetings": "ImportError: x"})
    ok, line = w.send()
    assert not ok and "meetings" in w.steps()["상태 파일"]["err"] and (w.pc.copy / "state/files/1/첨부.txt").exists()


def test_one_odd_worktree_is_a_warning_but_a_whole_repo_is_a_failure(w):
    real = cc.wipsnap.snapshot_repo

    def odd(ids):
        return lambda *a, **k: [dict(r, error="이상하다", commit=None) if r["id"] in ids else r for r in real(*a, **k)]
    w.mp.setattr(cc.wipsnap, "snapshot_repo", odd({"w1"}))
    assert w.send()[0]
    assert "app:w1(이상하다)" in w.steps()["떠 두기"]["err"]
    assert [x["error"] for x in w.manifest()["worktrees"] if x["id"] == "w1"] == ["이상하다"]
    w.mp.setattr(cc.wipsnap, "snapshot_repo", odd({"w1", "_main"}))
    assert not w.send(NOW + 600)[0] and "하나도 못 떴다" in w.steps()["떠 두기"]["err"]


def test_bad_db_is_not_sent_nor_kept(w):
    assert w.send()[0]
    w.issue()
    w.mp.setattr(state_backup, "_sqlite_backup", lambda src, dst: dst.execute("CREATE TABLE issue(x)"))
    ok, _ = w.send(NOW + 600)
    st = w.steps()
    assert not ok and "tracker.db" in st["DB"]["err"] and "건너뛰었다" in st["DB 벌"]["err"]
    assert rows(w.pc.copy / "db/cur/tracker.db") == 0 and len(list((w.pc.copy / "db/keep").iterdir())) == 1


def test_no_repo_is_a_failure(w):
    w.mp.delitem(config.MERGE_REPOS, "app")
    assert not w.send()[0] and "저장소를 하나도" in w.steps()["떠 두기"]["err"]


# ── 도는 이슈 ────────────────────────────────────────────────────────────

def test_running_rule(w):
    ids = {k: w.issue(s) for k, s in (("doing", "doing"), ("open", "open"), ("asked", "open"), ("live", "open"), ("merge", "open"), ("done", "done"))}
    c = w.conn()
    w.mp.setattr(tracker, "open_decision_counts", lambda conn: {ids["asked"]: 1})
    w.mp.setattr(cc.chain_state, "live_ids", lambda conn, xs: {ids["live"]} & set(xs))
    c.execute("INSERT INTO merge_request(issue_id, repo, branch, state, created, updated) VALUES(?,'app','b','waiting','x','x')", (ids["merge"],))
    assert cc.running(c, set(ids.values()) | {999}) == ({ids[k] for k in ("doing", "asked", "live", "merge")}, True)
    w.mp.setattr(cc.teampromote, "promoted_to", lambda conn, n: ids["doing"] if n == 777 else None)
    assert cc.running(c, {777, 778})[0] == {777}, "팀으로 올린 이슈의 폴더는 옛 번호다"
    c.close()


def test_unknown_sessions_fail_and_nothing_is_swept(w):
    iid = w.issue()
    put(w.home / ".cache" / f"i{iid}" / "a", "가")
    assert w.send()[0]
    w.set_state(iid, "open")
    w.mp.setattr(cc.chain_state, "live_ids", lambda conn, ids: None)
    assert not w.send(NOW + DAY)[0]
    assert "세션 등록부" in w.steps()["증거와 임시 자리"]["err"] and (w.pc.copy / f"scratch/i{iid}/a").exists()


def test_limits_links_and_odd_names(w):
    iid = w.issue()
    box, copy = w.home / ".cache" / f"i{iid}", w.pc.copy / f"scratch/i{iid}"
    w.mp.setattr(cc, "FILE_MAX", 2 << 20)
    w.mp.setattr(cc, "ISSUE_MAX", 3 << 20)
    put(box / "huge", b"0" * (3 << 20))
    for n, name in enumerate(("old", "new[1]*\n이상")):
        os.utime(put(box / name, b"0" * (2 << 20)), (NOW + n, NOW + n))
    put(w.home / "밖/비밀", VALUE)
    (box / "out").symlink_to(w.home / "밖")
    (w.home / ".cache" / "i999999").symlink_to(w.home / "밖")
    ok, line = w.send()
    assert ok, line
    assert sorted(os.listdir(copy)) == ["new[1]*\n이상", "out"] and (copy / "out").is_symlink()
    assert not (w.pc.copy / "scratch/i999999").exists()
    one, = w.manifest()["issues"]
    assert one["id"] == iid and {(x["path"], x["why"]) for x in one["skipped"]} == {
        (f"scratch/i{iid}/huge", "2MB 넘음"), (f"scratch/i{iid}/old", "이슈 3MB 넘음")}


def test_scratch_takes_shallow_files_first_and_stops(w):
    """임시 자리의 캐시가 사람이 쓴 기록을 밀어내지 않는다 — 얕은 것부터, 폴더와 이슈마다 개수로 멈추고, 되만드는 것은 안 담는다."""
    iid = w.issue()
    box, proof = w.home / ".cache" / f"i{iid}", w.home / ".cache/session-proof" / f"{iid}-b"
    w.mp.setattr(cc, "DIR_FILES", 3)
    w.mp.setattr(cc, "ISSUE_FILES", 6)
    put(proof / "check/1/a/b/깊은 증거", b"1")
    os.utime(put(box / "next.md", b"1"), (NOW - 9999, NOW - 9999))
    for d in ("run", "run2", "run/deep"):
        for n in range(5):
            put(box / d / f"{n}.cache", b"1")
    for d in ("node_modules/x", "clone/.git", "clone/src", "run/__pycache__"):
        put(box / d / "f", b"1")
    out, skipped = cc._issue_files([("scratch", f"i{iid}"), ("proof", f"{iid}-b")])
    assert out["proof"] == [f"{iid}-b/check/1/a/b/깊은 증거"]
    assert f"i{iid}/next.md" in out["scratch"] and len(out["scratch"]) == 5
    assert not [f for f in out["scratch"] if "node_modules" in f or "clone" in f or "deep" in f or "__pycache__" in f]
    why = {x["path"].removeprefix(f"scratch/i{iid}/"): x["why"] for x in skipped}
    assert why["clone/"] == "저장소 체크아웃" and "6개 넘음" in " ".join(why.values()) and "한 폴더에 5개" in " ".join(why.values())


def test_file_gone_between_listing_and_sending_is_fine(w):
    """임시 파일은 늘 생겼다 사라진다 — 목록에 담은 뒤 사라진 것 때문에 걸음이 지지 않는다."""
    iid = w.issue()
    put(w.home / ".cache" / f"i{iid}" / "남는 것", b"1")
    real = cc._issue_files

    def late(dirs):
        out, skipped = real(dirs)
        out["scratch"].append(f"i{iid}/search.db-shm")
        return out, skipped
    w.mp.setattr(cc, "_issue_files", late)
    ok, line = w.send()
    assert ok, line
    assert os.listdir(w.pc.copy / f"scratch/i{iid}") == ["남는 것"]


def test_two_talk_folders_and_no_double(w):
    other = w.home / ".acct" / "projects"
    put(other / "-q/b.jsonl", "둘")
    w.mp.setenv("WATCHDOG_CLAUDE_PROJECTS", str(other))
    assert cc.talk_places() == [("acct", str(other)), ("claude", str(w.home / ".claude/projects"))]
    link = w.home / "same"
    link.symlink_to(w.home / ".claude/projects")
    w.mp.setenv("WATCHDOG_CLAUDE_PROJECTS", str(link))
    assert [n for n, _p in cc.talk_places()] == ["claude"]


# ── 비밀값 ───────────────────────────────────────────────────────────────

def everything(w):
    """값이 새면 안 되는 자리 모두의 바이트."""
    out = [json.dumps(w.argv, default=str).encode()]
    for top in (w.wd / "console-copy", w.pc.base):
        for at, _d, names in os.walk(top):
            if pathlib.Path(at) == w.pc.copy / "secrets":
                continue
            out += [pathlib.Path(at, n).read_bytes() for n in names if os.path.isfile(os.path.join(at, n))]
    return b"\n".join(out)


def test_secrets_are_placed_named_and_never_shown(w, capfd):
    put(w.home / ".ssh/known_hosts", f"other ssh-ed25519 AAAA\n{TARGET} ssh-ed25519 BBBB\n")
    put(w.wd / "jira-cred", VALUE)
    put(w.wd / "watchdog-mobile.jks", VALUE, 0o600)
    put(w.wd / "mobile-signing.properties", f"storePassword={VALUE}\n", 0o600)
    assert w.send()[0]
    assert "비밀값" not in w.steps() and not (w.pc.copy / "secrets").exists(), "놓으라고 하기 전에는 안 놓는다"
    assert cc.main(["--secrets", "lg"]) == 0
    got = {p.name: p for p in (w.pc.copy / "secrets").iterdir()}
    assert set(got) == {"token", "tls.crt", "tls.key", "pc-ssh-key", "known_hosts", "jira-cred", "watchdog-mobile.jks", "mobile-signing.properties"}
    assert cat(got["token"]) == VALUE == cat(got["watchdog-mobile.jks"]) and all(p.stat().st_mode & 0o777 == 0o600 for p in got.values())
    assert cat(got["known_hosts"]) == f"{TARGET} ssh-ed25519 BBBB\n"
    # 바뀐 것만 다시
    put(w.wd / "token", VALUE + "2", 0o600)
    before = len(w.pc.commands())
    assert w.send(NOW + 600)[0]
    assert [c for c in w.pc.commands()[before:] if c.startswith("copy-put")] == ["copy-put token"]
    assert w.steps()["비밀값"]["err"] == "다시 놓음: token" and cat(got["token"]) == VALUE + "2"
    assert {"name": "token", "path": "token"} in w.manifest()["secrets"]
    assert {"name": "pc-ssh-key", "path": str(w.home / ".ssh/id_pc")} in w.manifest()["secrets"]
    assert cc.main(["--status"]) == 0
    out = capfd.readouterr()
    assert "token" in out.out and VALUE not in out.out + out.err
    # 원격 주소의 자격은 저장소 설정에만 있다
    assert VALUE.encode() not in everything(w)


def test_secrets_refused_for_another_pc(w, capsys):
    w.set_pc("")
    assert cc.main(["--secrets", "lg"]) == 2 and "거절" in capsys.readouterr().err
    w.set_pc("lg")
    assert cc.main(["--secrets", "x1"]) == 2 and not w.pc.commands()


def test_short_receipt_is_sent_once_more_then_fails(w, capsys):
    w.pc.patch_agent('return {"ok": True, "name": name, "bytes": len(data)}', 'return {"ok": True, "name": name, "bytes": len(data) - 1}')
    assert cc.main(["--secrets", "lg"]) == 1
    assert w.pc.commands().count("copy-put token") == 2
    err = capsys.readouterr().err
    assert "token: 받은 바이트 수가 다르다" in err and VALUE not in err
    assert copystate.status("lg", NOW)["secrets"] is None


def test_refused_secret_does_not_leak_remote_words(w, capsys):
    w.pc.fail_on(("copy-put token", 1, "echo " + VALUE))
    assert cc.main(["--secrets", "lg"]) == 1
    out = capsys.readouterr()
    assert VALUE not in out.out + out.err and "token" in out.err and "token" not in copystate.status("lg", NOW)["secrets"]


def test_broken_state_file_does_not_hide_what_was_placed(w):
    """놓은 기록을 잃으면 바뀐 토큰을 다시 안 놓는다 — 말없이 넘어가지 않고 비밀값 걸음이 진다."""
    assert w.send()[0] and cc.main(["--secrets", "lg"]) == 0
    put(w.wd / "console-copy" / "state.json", "{")
    assert not w.send(NOW + 600)[0]
    assert "--secrets lg" in w.steps()["비밀값"]["err"]
    assert cc.main(["--secrets", "lg"]) == 0 and w.send(NOW + 1200)[0]


def test_an_emptied_folder_is_not_followed(w):
    """떼어진 디스크도 빈 폴더로 보인다 — 하루 한 번 따라 지우기가 사본을 통째로 trash 로 옮기면 안 된다."""
    assert w.send()[0]
    there = w.pc.copy / "state" / "files" / "1" / "첨부.txt"
    assert there.exists()
    shutil.rmtree(w.wd / "files" / "1")
    assert w.send(NOW + 2 * 86400)[0] and there.exists()
    put(w.wd / "files" / "2" / "새.txt", "새것")
    assert w.send(NOW + 2 * 86400 + 600)[0] and not there.exists()


def test_setting_moved_away_stops_replacing(w):
    assert cc.main(["--secrets", "lg"]) == 0
    put(w.wd / "token", "새것", 0o600)
    c = w.conn()
    r = cc._Round(c, "lg", NOW)
    r.target = TARGET
    w.set_pc("")
    n = len(w.pc.commands())
    assert "바뀌어" in r.secrets()[0] and len(w.pc.commands()) == n
    c.close()


@pytest.mark.parametrize("url,want", [
    ("https://u" + PW + "example.com/a/b.git?x=1#y", "https://example.com/a/b.git"), ("https://tok@example.com/a", "https://example.com/a"),
    ("ssh://git" + PW + "example.com:2222/a", "ssh://git@example.com:2222/a"), ("git@example.com:a/b.git", "git@example.com:a/b.git"),
    ("/srv/a.git", "/srv/a.git"), ("", "")])
def test_clean_url(url, want):
    assert cc.clean_url(url) == want


# ── 띄우기와 겹침 ────────────────────────────────────────────────────────

def test_run_batch_starts_one_unit(w):
    calls, active = [], ["inactive"]
    w.mp.setattr(cc.claude_run, "systemd_user_ok", lambda: True)
    w.mp.setenv("WATCHDOG_TOKEN", VALUE)

    def run(argv, **k):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, active[0] + "\n", "")
    w.mp.setattr(subprocess, "run", run)
    ok, line = cc.run_batch()
    assert ok and cc.UNIT in line
    argv = calls[-1]
    assert argv[:2] == ["systemd-run", "--user"] and f"--unit={cc.UNIT}" in argv and "--collect" in argv
    assert {"--property=Nice=19", "--property=IOSchedulingClass=idle", "--property=RuntimeMaxSec=21600", "--setenv=WATCHDOG_HOME"} <= set(argv)
    assert VALUE not in " ".join(argv) and "--setenv=WATCHDOG_TOKEN" not in argv and argv[-1] == "--now"
    active[0] = "active"
    n = len(calls)
    assert cc.run_batch() == (True, f"이미 도는 중 — 유닛 {cc.UNIT}")
    assert not [c for c in calls[n:] if c[0] == "systemd-run"]
    with cc._try_lock():
        n = len(calls)
        assert cc.run_batch() == (True, "이미 도는 회차가 있다") and len(calls) == n


def test_run_batch_without_systemd(w):
    import merge_queue
    seen = []
    w.mp.setattr(cc.claude_run, "systemd_user_ok", lambda: False)
    w.mp.setattr(merge_queue, "_spawn_detached", lambda wd, argv, **k: seen.append(argv) or True)
    assert cc.run_batch()[0] and seen[0][:3] == ["nice", "-n", "19"] and seen[0][-1] == "--now"


def test_now_does_not_overlap(w, capsys):
    with cc._try_lock():
        assert cc.main(["--now"]) == 0
    assert "이미 도는 회차" in capsys.readouterr().out and not w.pc.commands()
    assert cc.main(["--now"]) == 0


@pytest.mark.parametrize("at", ["db/cur/", "projects/"])
def test_killed_round_is_cleaned_up_by_the_next(w, at):
    """보내다 죽은 회차 — 잠금은 풀리고 상태는 끊긴 것으로 보인다. 다음 회차가 남은 것을 치우고 다 보낸다."""
    real = cc._Round.rsync

    def die(self, *a, data=None):
        if any(at in str(x) for x in a):
            os._exit(9)
        return real(self, *a, data=data)
    pid = os.fork()
    if not pid:
        try:
            cc._Round.rsync = die
            w.send()
        finally:
            os._exit(1)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 9
    stage = w.wd / "console-copy/stage"
    if at == "db/cur/":
        assert (stage / "tracker.db").exists() and stage.stat().st_mode & 0o777 == 0o700
    st = copystate.status("lg", NOW)
    assert not st["running"] and st["ok_at"] is None and "끊겼다" in st["error"]
    ok, line = w.send(NOW + 600)
    assert ok and not stage.exists(), line
    assert w.manifest()["complete"] is True


def test_blocked_repo_is_named(w):
    c = w.conn()
    c.execute("INSERT INTO repo(key, base, created, updated) VALUES('gone','main','x','x')")
    c.commit()
    c.close()
    assert w.send()[0] and "gone 는 안 보낸다" in w.steps()["떠 두기"]["err"]


def test_state_under_another_root(w):
    """`WATCHDOG_HOME` 이 홈 밖이어도 자리와 요약이 따라간다."""
    root = w.tmp / "srv" / "벌"
    put(root / "token", "t")
    w.mp.setenv("WATCHDOG_HOME", str(root))
    assert w.send()[0]
    assert (root / "console-copy/state.json").exists() and not (w.wd / "console-copy").exists()
    m = w.manifest()
    assert m["console_home"] == str(root) and {"name": "files", "path": str(w.wd / "files")} in m["trees"]
    assert wdhome.path() == str(root)


# ── 이 PC 에서 되살리기 ──────────────────────────────────────────────────

def test_worktree_here(w, capsys):
    put(w.wt / "a.txt", "고침\n")
    put(w.wt / "new.txt", "새것\n")
    (w.wt / "b.txt").unlink()
    assert w.send()[0]
    capsys.readouterr()
    to = w.tmp / "back"
    assert cc.main(["--worktree", "w1", "--to", str(to)]) == 0
    assert "다른 워크트리에 꺼내져" in capsys.readouterr().out
    assert git(to, "status", "--porcelain").split("\n") == ["M a.txt", " D b.txt", "?? new.txt"]
    assert git(to, "rev-parse", "HEAD") == git(w.wt, "rev-parse", "HEAD") and cat(to / "a.txt") == "고침\n"
    assert cc.main(["--worktree", "w1", "--to", str(to)]) == 2, "빈 자리가 아니다"
    # 워크트리가 없어졌으면 브랜치 위에 선다
    git(w.repo, "worktree", "remove", "--force", str(w.wt))
    assert cc.main(["--worktree", "topic/w1", "--to", str(w.tmp / "again")]) == 0
    assert git(w.tmp / "again", "branch", "--show-current") == "topic/w1" and cat(w.tmp / "again/new.txt") == "새것\n"


def test_list_and_restore_here_print_the_command(w, capsys):
    assert cc.main(["--restore", "/tmp/새 자리", "--link"]) == 2
    out = capsys.readouterr().out
    assert "python3 ~/.local/share/watchdog-pc/copy/bin/console-copy --restore '/tmp/새 자리' --link" in out
    assert cc.main(["--list"]) == 2


def test_agent_floor_matches():
    assert pcs.COPY_AGENT_MIN == 6


def test_the_copy_holds_what_turning_it_into_a_console_needs(w, monkeypatch, tmp_path):
    """판 8 — 켤 때 빠지던 것: 이 PC 만의 사이트 값, 폰 앱의 표지, 구글 토큰과 이름표, Jira 자격, 5분 점검의 상태, 플러그인 코드, 유닛의 켜짐, 이 PC 의 호스트 키."""
    w.set_pc("lg")
    put(w.wd / "site.local.toml", '[console]\nbind = "127.0.0.1"\n')
    put(w.wd / "app-console-id", "app-1")
    put(w.wd / "app-push-key.pem", VALUE, 0o600)
    put(w.wd / "jira-cred", "JIRA=" + VALUE, 0o600)
    put(tmp_path / "far" / "c.json", "{}")
    put(w.wd / "google" / "gcal_token.json", VALUE, 0o600)
    (w.wd / "google" / "config.json").symlink_to(tmp_path / "far" / "c.json")
    put(w.wd / "timers-off.json", '["x"]')
    put(w.wd / "viewing.json", "{}")
    put(w.home / "plugs" / "mine" / "plugin.py", "x = 1")
    put(tmp_path / "ssh" / "ssh_host_ed25519_key.pub", "ssh-ed25519 AAAAhub root@tower\n")
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", str(w.home / "plugs"))
    monkeypatch.setattr(cc, "HOST_KEYS", str(tmp_path / "ssh"))
    monkeypatch.setattr(cc, "reach", lambda conn: "me@192.0.2.99")
    monkeypatch.setattr(cc, "units", lambda: {"batch.timer": {"enabled": True, "active": True}})
    conn = w.conn()
    cc.place_secrets(conn, "lg", TARGET, now=NOW, only_changed=False)
    conn.close()
    ok, line = w.send()
    assert ok, line
    m, c = w.manifest(), w.pc.copy
    assert {"site.local.toml", "app-console-id", "app-push-key.pem", "jira-cred", "google-gcal_token.json", "google-config.json"} <= {s["name"] for s in m["secrets"]}
    assert "192.0.2.99 ssh-ed25519 AAAAhub\n" in (c / "secrets" / "known_hosts").read_text()
    assert (c / "state" / "loose" / "timers-off.json").exists() and not (c / "state" / "loose" / "viewing.json").exists()
    assert (c / "state" / "plugins-0" / "mine" / "plugin.py").exists() and (c / "bin" / "copywatch.py").exists()
    assert m["units"]["batch.timer"]["enabled"] and m["reach"] == "me@192.0.2.99" and m["copy_pc"] == "lg" and m["owner"]["name"]
    assert VALUE not in json.dumps(m)
    to = tmp_path / "again"
    consolecopy_restore.main(["--copy", str(c), "--restore", str(to)])
    assert (to / ".watchdog" / "timers-off.json").exists() and (to / ".watchdog" / "google" / "gcal_token.json").read_text() == VALUE
    assert (to / "plugs" / "mine" / "plugin.py").exists()
    monkeypatch.setenv("WATCHDOG_HOME", str(to / ".watchdog"))
    assert teamapi.is_copy(str(to / ".watchdog" / "tracker.db"), "https://team.example")
    assert not teamapi.is_copy(str(to / ".watchdog" / "tracker.db"), "http://127.0.0.1:1")


def test_the_card_names_the_watch_command_until_the_timer_is_there(w, monkeypatch):
    import pc_view
    w.set_pc("lg")
    word = "console-copy --watch on"
    assert word not in pc_view.copy_note("lg", {"lg"}, NOW)
    for on, seen in ((False, True), (True, False), (None, False)):
        copystate.watched("lg", on)
        assert (word in pc_view.copy_note("lg", {"lg"}, NOW)) is seen
    w.send()
    assert copystate.status("lg", NOW)["watch"] is False


def test_a_file_rewritten_within_the_same_second_is_sent_again(w):
    for text, ns in (("one1", 100_000_000), ("two2", 900_000_000)):
        os.utime(put(w.wd / "files" / "1" / "쪽.txt", text), ns=(0, int(NOW) * 10**9 + ns))
        ok, line = w.send()
        assert ok, line
    assert (w.pc.copy / "state" / "files" / "1" / "쪽.txt").read_text() == "two2"


def test_the_summary_says_where_each_ssh_target_leads(w, monkeypatch):
    """대상이 이 PC 의 설정에만 있는 별칭이면 사본으로 켠 관제소가 그 뜻을 모른다."""
    confs = {TARGET: {"hostname": "192.0.2.5", "user": "me", "port": "22", "proxycommand": "none"},
             "deskbox": {"hostname": "192.0.2.9", "user": "dev", "port": "2222", "proxycommand": "nc --proxy-auth " + VALUE},
             "named": {"hostname": "192.0.2.8", "user": "dev", "port": "22", "hostkeyalias": "n"}}
    monkeypatch.setattr(cc, "_ssh_conf", lambda target: confs.get(target, {}))
    with contextlib.closing(w.conn()) as c:
        c.execute("DELETE FROM pc")
        for name, ssh in (("tower", "local"), ("lg", TARGET), ("w2", "deskbox"), ("w3", "named"), ("w4", "gone")):
            c.execute("INSERT INTO pc(name, ssh, created, updated) VALUES (?,?,'2026-12-20T10:00:00','2026-12-20T10:00:00')", (name, ssh))
        c.commit()
    ok, line = w.send()
    assert ok, line
    m = w.manifest()
    assert m["ssh"] == {"lg": {"host": "192.0.2.5", "user": "me", "port": "22", "odd": ""}, "w2": {"host": "192.0.2.9", "user": "dev", "port": "2222", "odd": "proxy"},
                        "w3": {"host": "192.0.2.8", "user": "dev", "port": "22", "odd": "hostkeyalias"}}
    assert VALUE not in json.dumps(m)


def test_a_copy_sent_by_the_last_address_still_says_how_to_come_back(monkeypatch):
    """이름이 안 풀려도 회차는 마지막 주소로 간다(이슈 #20797). 돌아올 길을 빈 글로 덮으면 사본으로 켠 관제소가 옛 관제소를 못 찾는다."""
    monkeypatch.setattr(cc, "chosen", lambda conn: "lg")
    monkeypatch.setattr(cc.pcs, "get", lambda conn, name: {"name": "lg", "ssh": "me@lg"})
    monkeypatch.setattr(cc, "_ssh_conf", lambda target: {"hostname": "nowhere.invalid"})
    monkeypatch.setattr(cc.pcaddr, "look", lambda target: None)
    assert cc.reach(None) == ""
    monkeypatch.setattr(cc.pcaddr, "look", lambda target: {"host": "nowhere.invalid", "addr": "127.0.0.1"})
    assert cc.reach(None).endswith("@127.0.0.1")
