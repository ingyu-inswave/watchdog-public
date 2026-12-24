"""사본에서 되살리기(`consolecopy_restore`, 이슈 #20676) — 사본에 놓인 프로그램을 관제소 코드 없는 자리에서 자식 프로세스로 돌린다."""
import configparser
import filecmp
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys

import pytest

import consolecopy as cc
import consolecopy_restore as cr
from helpers import git_commit, git_tester as git
from test_consolecopy import NOW, VALUE, cat, put, pytestmark, w  # noqa: F401 — 사본을 만드는 관제소 하나


class Box:
    """사본 PC 의 사람 — 홈은 비었고 가진 것은 python 과 git 뿐이다."""

    def __init__(self, w, tmp):
        self.w, self.tmp, self.copy = w, tmp, w.pc.copy
        self.home = tmp / "empty-home"
        self.home.mkdir()

    def run(self, *args, program=None, env=None):
        full = {"HOME": str(self.home), "PATH": os.environ["PATH"], "LC_ALL": "C", **(env or {})}
        p = subprocess.run([sys.executable, "-I", str(program or self.copy / "bin/console-copy"), *map(str, args)],
                           cwd=self.tmp, env=full, capture_output=True, text=True, encoding="utf-8")
        assert "Traceback" not in p.stderr, p.stderr
        return p.returncode, p.stdout, p.stderr


@pytest.fixture
def box(w, tmp_path):  # noqa: F811
    return Box(w, tmp_path)


def files(top):
    """`.git` 을 뺀 파일 이름들."""
    out = set()
    for at, dirs, names in os.walk(top):
        dirs[:] = [d for d in dirs if d != ".git"]
        out |= {os.path.relpath(os.path.join(at, n), top) for n in names if n != ".git"}
    return out


def same(a, b):
    assert files(a) == files(b)
    left = filecmp.cmpfiles(a, b, sorted(files(a)), shallow=False)
    assert not left[1] and not left[2], left


def config_keys(repo):
    p = configparser.ConfigParser(strict=False)
    p.read_string(re.sub(r"(?m)^\s+", "", (pathlib.Path(repo) / ".git/config").read_text()))
    return {f"{s}.{k}" for s in p.sections() for k in p[s]}


SAFE = {"core.repositoryformatversion", "core.filemode", "core.bare", 'remote "origin".url', 'remote "origin".fetch'}


def dirty(w):  # noqa: F811
    put(w.wt / "a.txt", "고침\n")
    (w.wt / "b.txt").unlink()
    put(w.wt / "dir/새 파일.txt", "새것\n")
    put(w.wt / "run.sh", "#!/bin/sh\n", 0o755)
    put(w.wt / "HANDOFF.md", "인계\n")
    git_ref = git(w.repo, "rev-parse", "main")
    git(w.repo, "update-ref", "refs/handoff/topic/w1", git_ref)


def test_worktree_back_file_by_file_after_two_rounds(w, box):  # noqa: F811
    put(w.wt / "a.txt", "첫 회차\n")
    assert w.send()[0]
    dirty(w)
    git_commit(w.repo, "메인", c="c")
    assert w.send(NOW + 600)[0]
    to = box.tmp / "back"
    rc, out, err = box.run("--worktree", "w1", "--to", to)
    assert rc == 0, err
    same(w.wt, to)
    assert os.access(to / "run.sh", os.X_OK)
    assert git(to, "status", "--porcelain", "-uall") == git(w.wt, "status", "--porcelain", "-uall")
    assert git(to, "branch", "--show-current") == "topic/w1" and git(to, "rev-parse", "HEAD") == git(w.wt, "rev-parse", "HEAD")
    assert git(to, "remote", "get-url", "origin") == "https://example.com/x/app.git"
    refs = git(to, "for-each-ref", "--format=%(refname)").split()
    assert {"refs/heads/main", "refs/heads/topic/w1", "refs/handoff/topic/w1"} <= set(refs)
    assert config_keys(to) == SAFE and not (to / ".git/objects/info/alternates").exists() and not (to / ".git/hooks").exists()
    # 사본이 없어져도 멀쩡하다
    shutil.rmtree(box.copy / "repo")
    git(to, "fsck", "--connectivity-only")
    assert git(to, "log", "--oneline", "main").count("\n") == 1
    git_commit(to, "이어서", **{"z.txt": "z"})


def test_names_ambiguity_and_default_place(w, box):  # noqa: F811
    for n in ("w2", "w20"):
        git(w.repo, "worktree", "add", "-q", "-b", "topic/" + n, str(w.wt.parent / n))
        put(w.wt.parent / n / "a.txt", n + "\n")
    git(w.repo, "branch", "lonely")
    assert w.send()[0]
    assert box.run("--worktree", "w2")[0] == 0 and cat(box.tmp / "w2/a.txt") == "w2\n", "온전히 맞는 것이 이긴다"
    rc, _o, err = box.run("--worktree", "topic")
    assert rc == 2 and all(f"app:{n}" in err for n in ("w1", "w2", "w20"))
    assert box.run("--worktree", "app:topic/w20", "--to", box.tmp / "t")[0] == 0
    assert box.run("--worktree", "lonely")[0] == 0 and git(box.tmp / "lonely", "branch", "--show-current") == "lonely"
    rc, out, _e = box.run("--worktree", "w1", "--to", box.tmp / "clean")
    assert rc == 0 and "떠 둔 것이 없다" in out and git(box.tmp / "clean", "branch", "--show-current") == "topic/w1"
    assert box.run("--worktree", "app:_main")[0] == 0 and (box.tmp / "app-main/a.txt").exists()
    rc, _o, err = box.run("--worktree", "없는것")
    assert rc == 2 and "--list" in err
    rc, _o, err = box.run("--worktree", "w1", "--to", box.tmp / "clean")
    assert rc == 2 and "빈 자리가 아니다" in err


def test_detached_deleted_and_moved_branches(w, box):  # noqa: F811
    free = w.wt.parent / "free"
    git(w.repo, "worktree", "add", "-q", "--detach", str(free))
    git_commit(free, "떠도는 커밋", d="d")
    put(free / "a.txt", "떠돌며 고침\n")
    put(w.wt / "a.txt", "고침\n")
    old = git(w.wt, "rev-parse", "HEAD")
    assert w.send()[0]
    rc, out, _e = box.run("--worktree", "free")
    assert rc == 0 and "detached" in out
    assert git(box.tmp / "free", "log", "-1", "--format=%s") == "떠도는 커밋" and cat(box.tmp / "free/a.txt") == "떠돌며 고침\n"
    bare = box.copy / "repo/app.git"
    git(bare, "update-ref", "refs/heads/topic/w1", git(free, "rev-parse", "HEAD"))
    rc, out, _e = box.run("--worktree", "w1", "--to", box.tmp / "moved")
    assert rc == 0 and "움직여" in out and git(box.tmp / "moved", "rev-parse", "HEAD") == old
    assert git(box.tmp / "moved", "branch", "--show-current") == "" and git(box.tmp / "moved", "status", "--porcelain") == "M a.txt"
    git(bare, "update-ref", "-d", "refs/heads/topic/w1")
    rc, out, _e = box.run("--worktree", "w1", "--to", box.tmp / "deleted")
    assert rc == 0 and "지워져" in out


def test_list(w, box):  # noqa: F811
    dirty(w)
    assert w.send()[0]
    rc, out, _e = box.run("--list")
    assert rc == 0
    assert re.search(r"app:w1 · topic/w1 · .* 전 · 파일 5", out) and "app:_main · main · 깨끗함" in out
    assert re.search(r"DB 벌 1\n  \d{8}-\d{6}", out) and "git/app" in out
    assert "다 못 보낸" not in out


# ── 통째로 세우기 ────────────────────────────────────────────────────────

def test_restore_everything(w, box):  # noqa: F811
    iid = w.issue()
    put(w.home / ".cache" / f"i{iid}" / "note.md", "메모")
    put(w.repo / "tests/live/flow_copy_console.py", "")
    put(w.repo / "a.txt", "치움\n")
    git(w.repo, "stash", "push", "-q", "-m", "치워 둔 것")
    put(w.repo / "a.txt", "메인에서 고침\n")
    assert cc.main(["--secrets", "lg"]) == 0
    assert w.send()[0]
    to = box.tmp / "new home"
    rc, out, err = box.run("--restore", to)
    assert rc == 0, out + err
    assert cat(to / ".watchdog/files/1/첨부.txt") == "첨부" and cat(to / ".claude/projects/-p/a.jsonl") == "말\n"
    assert cat(to / f".cache/i{iid}/note.md") == "메모"
    for name in ("token", "tls/box.key"):
        p = to / ".watchdog" / name
        assert cat(p) == VALUE and p.stat().st_mode & 0o777 == 0o600
    assert (to / ".ssh/id_pc").stat().st_mode & 0o777 == 0o600
    assert VALUE not in out + err
    db = next(p for p in re.findall(r"DB tracker\.db → (.+) · 검사 통과", out))
    c = sqlite3.connect(db)
    assert c.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 1
    c.close()
    repo = to / "git/app"
    same(w.repo, repo)
    assert git(repo, "status", "--porcelain") == git(w.repo, "status", "--porcelain")
    assert git(repo, "stash", "list", "--format=%gs") == git(w.repo, "stash", "list", "--format=%gs")
    assert config_keys(repo) == SAFE and not (repo / ".git/hooks").exists()
    assert not [ln for ln in git(repo, "for-each-ref", "--format=%(refname)").split() if ln.startswith("refs/kept/")]
    for word in (f"WATCHDOG_HOME='{to}/.watchdog'", f"WATCHDOG_TLS_KEY='{to}/.watchdog/tls/box.key'", "flow_copy_console.py' 8199",
                 "WATCHDOG_PC_KEY=", "WATCHDOG_CLAUDE_SESSIONS=", f"WATCHDOG_TOKEN_FILE='{to}/.watchdog/token'", "아무것도 켜지 않았다"):
        assert word in out, out
    rc, _o, err = box.run("--restore", to)
    assert rc == 2 and "빈 자리가 아니다" in err


def test_restore_older_keep_and_link(w, box):  # noqa: F811
    assert w.send()[0]
    w.issue()
    assert w.send(NOW + 600)[0]
    old = sorted(os.listdir(box.copy / "db/keep"))[0]
    rc, out, _e = box.run("--restore", box.tmp / "r", "--at", old, "--link")
    assert rc == 0, out
    c = sqlite3.connect(re.search(r"DB tracker\.db → (\S+) ·", out)[1])
    assert c.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 0
    c.close()
    talk = box.tmp / "r/.claude/projects"
    assert talk.is_symlink() and cat(talk / "-p/a.jsonl") == "말\n"
    assert "비밀값은 사본에 없다" in out
    token = box.tmp / "r/view-token"                     # 없으면 찍어 준 명령이 「토큰 미설정」으로 바로 꺼진다
    assert f"WATCHDOG_TOKEN_FILE={token}" in out and token.stat().st_mode & 0o777 == 0o600
    assert len(cat(token).strip()) == 48 and cat(token).strip() not in out
    rc, _o, err = box.run("--restore", box.tmp / "r2", "--at", "20000101-000000")
    assert rc == 2 and old in err and not (box.tmp / "r2").exists()
    assert box.run("--restore", box.copy / "state/x")[0] == 2


def test_link_joins_talks_a_repo_already_holds(w, box):  # noqa: F811
    """`~/.claude` 를 저장소로 쓰는 홈 — 되살린 저장소가 `projects/` 의 일부를 이미 세웠다. 실물 되살리기에서 졌다."""
    assert w.send()[0]
    src, dst = box.copy / "projects/claude", box.tmp / "h/projects"
    (src / "-p/s1").mkdir(parents=True)
    (src / "-p/s1/custom-title.json").write_text("사본")
    (src / "-p/s1/b.jsonl").write_text("더\n")
    (src / "-q").mkdir()
    (dst / "-p/s1").mkdir(parents=True)
    (dst / "-p/s1/custom-title.json").write_text("저장소")
    cr.weave(str(src), str(dst))
    assert cat(dst / "-p/a.jsonl") == "말\n" and cat(dst / "-p/s1/b.jsonl") == "더\n" and (dst / "-q").is_symlink()
    assert cat(dst / "-p/s1/custom-title.json") == "저장소" and not (dst / "-p").is_symlink()
    assert cat(src / "-p/s1/custom-title.json") == "사본"


def test_broken_db_is_said(w, box):  # noqa: F811
    assert w.send()[0]
    cur = box.copy / "db/cur/tracker.db"
    raw = bytearray(cur.read_bytes())
    raw[4096:4096 * 6] = b"\xff" * 4096 * 5
    cur.write_bytes(raw)
    rc, out, _e = box.run("--restore", box.tmp / "r")
    assert rc == 1 and "깨졌다" in out and "--at" in out


def test_restore_without_manifest_or_pieces(w, box):  # noqa: F811
    put(w.wt / "a.txt", "고침\n")
    assert w.send()[0]
    (box.copy / "manifest.json").write_text("{반쪽")
    shutil.rmtree(box.copy / "db")
    shutil.rmtree(box.copy / "projects")
    assert box.run("--list")[0] == 0
    rc, out, _e = box.run("--restore", box.tmp / "r")
    assert rc == 1 and "요약(manifest.json)이" in out and "DB 가 사본에 없다" in out
    assert (box.tmp / "r/git/app/a.txt").exists() and (box.tmp / "r/.watchdog/files/1/첨부.txt").exists()
    rc, out, _e = box.run("--worktree", "w1")
    assert rc == 0 and "origin 을 비워" in out and cat(box.tmp / "w1/a.txt") == "고침\n"


def test_incomplete_round_is_told(w, box):  # noqa: F811
    w.mp.setattr(cc.state_backup, "plugin_failures", lambda: {"meetings": "x"})
    assert not w.send()[0]
    assert "다 못 보낸 회차다: 상태 파일" in box.run("--list")[1]
    rc, out, _e = box.run("--restore", box.tmp / "r")
    assert rc == 1 and "다 보내지 못했다: 상태 파일" in out


def test_state_outside_home_goes_under_outside(w, box):  # noqa: F811
    root = box.tmp / "srv/벌"
    put(root / "token", "t")
    w.mp.setenv("WATCHDOG_HOME", str(root))
    w.mp.setattr(cc.state_backup.issue_file, "FILES_DIR", str(put(root / "files/a", "가").parent))
    assert w.send()[0]
    rc, out, _e = box.run("--restore", box.tmp / "r")
    assert rc == 0, out
    assert cat(str(box.tmp / "r/outside") + str(root) + "/files/a") == "가"


def test_manifest_cannot_point_outside(tmp_path):
    copy = cr.Copy(str(tmp_path))
    copy.home = "/me/a"
    for bad in ("../x", "a/../../x", "/me/a/../../../etc"):
        try:
            got = cr.place(copy, "/r", bad)
        except cr.Refused:
            continue
        assert got.startswith("/r/")


def test_no_copy_and_no_git(w, box):  # noqa: F811
    rc, _o, err = box.run("--list", program=cr.__file__)
    assert rc == 2 and "사본이 없다" in err
    assert w.send()[0]
    assert box.run("--list", "--copy", box.copy, program=cr.__file__)[0] == 0
    bare = box.tmp / "nopath"
    bare.mkdir()
    rc, _o, err = box.run("--worktree", "w1", env={"PATH": str(bare)})
    assert rc == 2 and "git 이 없다" in err


def test_imports_nothing_of_the_console():
    text = pathlib.Path(cr.__file__).read_text(encoding="utf-8")
    names = {m.split(".")[0] for m in re.findall(r"(?m)^\s*(?:import|from) (\S+)", text)}
    assert names <= set(sys.stdlib_module_names), names
