"""임시 폴더 정리와 전체 시험 앞의 자리 막이(`tmpsweep`, 이슈 #20354).

지우는 시험은 `tmp_path` 아래 가짜 뿌리에서만 돈다. `ctime` 은 꾸밀 수 없어 나이는 「지금」(`now`)을 앞당겨 잰다. 산 프로세스·소켓 시험은
진짜 `/proc` 으로 재고, 못 읽는 갈래만 가짜 `PROC` 을 쓴다.
"""
import json
import os
import socket
import subprocess
import sys
import time
import tomllib

import pytest

import batch
import config
import defaults
import farjobs
import retention
import tmpsweep
import tracker
import wdhome

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOUR, DAY = 3600, 86400
RULE = tmpsweep.Rule(3, 3, 80, 1)
REAL_LOAD = tmpsweep.load_rule


@pytest.fixture
def root(tmp_path, monkeypatch):
    """가짜 임시 폴더. 사용률은 낮게 고정한다 — 이 머신의 디스크에 매이지 않게."""
    d = tmp_path / "t"
    d.mkdir()
    monkeypatch.setattr(tmpsweep, "usage", lambda root: 10.0)
    return d


def _put(p, text="x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _go(root, age=4 * DAY, **kw):
    """모든 항목이 `age` 만큼 안 바뀐 때의 한 회차."""
    return tmpsweep.sweep(str(root), kw.pop("rule", RULE), apply=kw.pop("apply", True), now=time.time() + age, **kw)


def _gone(rec, root):
    return {os.path.relpath(r["path"], root) for r in rec["removed"]}


def _kept(root, rec, name, why):
    """`name` 은 남고, 같이 둔 미끼 `bait` 는 지워졌다 — 회차 자체가 안 돈 초록을 가른다."""
    assert os.path.lexists(root / name), rec
    assert not (root / "bait").exists() and "bait" in _gone(rec, root), rec
    assert rec["kept"].get(why) == 1, rec["kept"]


# ── 단위와 나이 ───────────────────────────────────────────────────────

def test_deletes_old_entries_of_every_shape_without_following_links(root, tmp_path):
    out = _put(tmp_path / "outside" / "keep.txt")
    _put(root / "bait" / "a" / "b.txt")
    _put(root / "한글 이름.txt")
    (root / "link").symlink_to(out.parent)
    (root / "bait" / "inner").symlink_to(out.parent)
    locked = root / "readonly"
    _put(locked / "mod" / "f.txt")
    (locked / "mod").chmod(0o500)
    rec = _go(root)
    assert _gone(rec, root) == {"bait", "한글 이름.txt", "link", "readonly"} and not rec["failed"], rec
    assert os.listdir(root) == [] and out.read_text() == "x"


@pytest.mark.parametrize("age, gone", [
    (2 * HOUR, set()),
    (4 * HOUR, {"pytest-of-u/pytest-7"}),
    (3 * DAY - HOUR, {"pytest-of-u/pytest-7"}),
    (3 * DAY + HOUR, {"pytest-of-u/pytest-7", "plain"}),
])
def test_age_limits(root, age, gone):
    """pytest 자리는 3시간, 나머지는 3일. `pytest-of-*` 자체와 그 안의 다른 이름은 단위가 아니다."""
    _put(root / "pytest-of-u" / "pytest-7" / "a.txt")
    _put(root / "pytest-of-u" / "other.txt")
    _put(root / "plain")
    assert _gone(_go(root, age), root) == gone
    assert (root / "pytest-of-u" / "other.txt").exists()


def test_age_is_the_newest_thing_inside(root):
    """폴더의 시각이 오래돼도 깊은 곳의 파일 하나가 새것이면 남는다."""
    new = _put(root / "deep" / "a" / "b" / "c.txt")
    _put(root / "bait")
    soon = time.time() + 2 * DAY
    os.utime(new, (soon, soon))
    _kept(root, _go(root), "deep", "기준 나이 안")


def test_ctime_counts_even_when_mtime_is_old(root):
    """압축을 풀면 mtime 은 옛날이다 — 방금 푼 것을 지우지 않는다."""
    p = _put(root / "unpacked" / "old.txt")
    for q in (p, p.parent):
        os.utime(q, (1, 1))
    assert not _gone(_go(root, HOUR), root)


@pytest.mark.parametrize("pct, gone", [(80.0, set()), (80.1, {"plain"})])
def test_pressure_uses_the_short_limit(root, monkeypatch, pct, gone):
    monkeypatch.setattr(tmpsweep, "usage", lambda root: pct)
    _put(root / "plain")
    rec = _go(root, 2 * DAY)
    assert _gone(rec, root) == gone and rec["rule"]["pressed"] is bool(gone)


def test_pressure_never_keeps_longer(root, monkeypatch):
    monkeypatch.setattr(tmpsweep, "usage", lambda root: 99.0)
    _put(root / "plain")
    assert _gone(_go(root, 2 * DAY, rule=tmpsweep.Rule(3, 1, 80, 7)), root) == {"plain"}


def test_usage_takes_the_larger_of_bytes_and_inodes(monkeypatch):
    def vfs(**kw):
        base = dict(f_blocks=100, f_bfree=90, f_bavail=90, f_files=100, f_ffree=95)
        monkeypatch.setattr(os, "statvfs", lambda p: type("S", (), {**base, **kw}))
        return tmpsweep.usage("/x")
    assert vfs() == 10.0 and vfs(f_ffree=3) == 97.0 and vfs(f_files=0, f_ffree=0) == 10.0


# ── 늘 빼는 것 ────────────────────────────────────────────────────────

def test_keeps_what_someone_else_owns(root, monkeypatch):
    """1 — 항목이나 그 안의 하나라도 남의 소유면 남긴다. 남의 소유는 만들 수 없어 깊은 파일의 uid 만 바꿔 읽는다."""
    _put(root / "bait")
    _put(root / "mixed" / "a" / "theirs")
    real = os.scandir

    class Entry:
        def __init__(self, e):
            self._e, self.name, self.path = e, e.name, e.path

        def is_dir(self, **kw):
            return self._e.is_dir(**kw)

        def stat(self, **kw):
            s = self._e.stat(**kw)
            return os.stat_result([*s[:4], s.st_uid + (self.name == "theirs"), *s[5:]],
                                  {"st_blocks": s.st_blocks, "st_mtime": s.st_mtime, "st_ctime": s.st_ctime})

    class Scan:
        def __init__(self, p):
            self._it = real(p)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self._it.close()

        def __iter__(self):
            return (Entry(e) for e in self._it)
    monkeypatch.setattr(tmpsweep.os, "scandir", lambda p=".": Scan(p) if str(p).startswith(str(root)) else real(p))
    _kept(root, _go(root), "mixed", "남의 소유")


def test_keeps_an_entry_owned_by_someone_else(root, monkeypatch):
    _put(root / "theirs")
    guard = tmpsweep.snapshot(str(root))
    monkeypatch.setattr(tmpsweep.os, "getuid", lambda: 4242)
    seen = tmpsweep.check(tmpsweep.Unit("theirs", str(root / "theirs"), False), guard, 0, time.time() + DAY)
    assert seen.why == "남의 소유"


@pytest.mark.skipif(os.getuid() == 0, reason="root 는 권한 0 도 읽는다")
def test_keeps_what_it_cannot_read(root):
    _put(root / "bait")
    shut = root / "shut" / "in"
    shut.mkdir(parents=True)
    shut.chmod(0)
    try:
        _kept(root, _go(root), "shut", "다 못 읽음")
    finally:
        shut.chmod(0o700)


def test_keeps_entries_with_a_listening_socket(root, tmp_path, monkeypatch):
    """2 — 소켓 경로는 프로세스의 fd 에 안 보인다(`socket:[번호]`). 소켓 목록만이 안다."""
    _put(root / "bait")
    (root / "srv").mkdir()
    s = socket.socket(socket.AF_UNIX)
    cwd = os.getcwd()
    os.chdir(root)                       # 소켓 경로는 108자까지라 긴 tmp_path 를 짧게 묶는다
    try:
        s.bind("srv/s")
    finally:
        os.chdir(cwd)
    proc = _fake_proc(tmp_path, f"0: 2 0 10000 1 1 99 {root}/srv/s\n")
    monkeypatch.setattr(tmpsweep, "PROC", str(proc))
    _kept(root, _go(root), "srv", "쓰는 중")
    s.close()


def test_keeps_a_socket_bound_by_a_relative_path(root, tmp_path, monkeypatch):
    """2 — 작업 폴더를 옮겨 짧은 이름으로 묶은 소켓은 목록에 `s.sock` 만 적힌다. 같은 이름의 소켓 파일이 든 항목을 남긴다."""
    _put(root / "bait")
    (root / "srv").mkdir()
    s = socket.socket(socket.AF_UNIX)
    cwd = os.getcwd()
    os.chdir(root / "srv")
    try:
        s.bind("s.sock")
    finally:
        os.chdir(cwd)
    _put(root / "same-name" / "s.sock")                      # 소켓이 아닌 같은 이름은 상관없다
    proc = _fake_proc(tmp_path, "Num RefCount Protocol Flags Type St Inode Path\n0: 2 0 10000 1 1 99 s.sock\n")
    monkeypatch.setattr(tmpsweep, "PROC", str(proc))
    rec = _go(root)
    _kept(root, rec, "srv", "쓰는 중")
    assert "same-name" in _gone(rec, root)
    s.close()


def test_keeps_what_a_command_line_reaches_through_the_parent(root, tmp_path, monkeypatch):
    """3 — 작업 폴더에서 `../data/f` 로 가리킨 이웃 항목."""
    for n in ("bait", "here/a", "data/f"):
        _put(root / n)
    proc = _fake_proc(tmp_path, "")
    _put(proc / "77" / "cmdline", "x\0../data/f\0")
    (proc / "77" / "cwd").symlink_to(root / "here")
    monkeypatch.setattr(tmpsweep, "PROC", str(proc))
    rec = _go(root)
    assert _gone(rec, root) == {"bait"} and rec["kept"] == {"쓰는 중": 2}, rec


def _fake_proc(tmp_path, unix):
    """소켓·마운트 목록과 내 프로세스 하나가 있는 가짜 /proc."""
    proc = tmp_path / "proc"
    _put(proc / "net" / "unix", unix)
    _put(proc / "self" / "mountinfo", "22 1 0:21 / / rw - ext4 /dev/x rw\n")
    _put(proc / "77" / "cmdline", "x\0")
    return proc


def _child(code, *args, **kw):
    """`ok` 를 찍을 때까지 기다린 자식 — 자기가 쥔 것 하나만 빼고는 뿌리를 가리키지 않는다."""
    p = subprocess.Popen([sys.executable, "-c", code + "\nprint('ok', flush=True)\nimport sys; sys.stdin.read()", *args],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, **kw)
    assert p.stdout.readline().strip() == "ok"
    return p


@pytest.mark.parametrize("how", ["fd", "cwd", "environ", "cmdline", "maps", "relative"])
def test_keeps_what_a_live_process_points_at(root, how):
    """3 — 산 프로세스가 가리키는 길마다 하나. 이름 뒤에 다른 글이 붙어도, 작업 폴더에서 읽는 상대 경로여도 잡는다."""
    _put(root / "bait")
    used = _put(root / "used dir" / "f.bin", "x" * 5000)
    through = os.memfd_create("path")                        # 명령줄·환경에 경로를 안 남기고 알린다
    os.write(through, str(used).encode())
    read = f"import os; p = os.pread({through}, 4096, 0).decode(); os.close({through})\n"
    kw = {"pass_fds": (through,)}
    env = {k: v for k, v in os.environ.items() if str(root) not in v}
    if how == "fd":
        p = _child(read + "f = open(p)", env=env, **kw)
    elif how == "cwd":
        p = _child(read + "os.chdir(os.path.dirname(p))", env=env, **kw)
    elif how == "maps":
        p = _child(read + "import mmap\nwith open(p, 'r+b') as f: m = mmap.mmap(f.fileno(), 0)", env=env, **kw)
    elif how == "environ":
        p = _child("pass", env=dict(env, SOME=f"a:{used.parent}:b"))
    elif how == "cmdline":
        p = _child("pass", f"읽어라 {used.parent}에서, 그리고", env=env)
    else:
        p = _child("pass", "./used dir/f.bin", env=env, cwd=root)
    try:
        _kept(root, _go(root), "used dir", "쓰는 중")
    finally:
        p.stdin.close()
        p.wait(timeout=30)
        os.close(through)
    assert _gone(_go(root), root) == {"used dir"}, "프로세스가 끝나면 지운다"


def test_live_pytest_place_is_told_apart_from_its_neighbours(root):
    """3 — `pytest-12` 를 쓰는 것이 `pytest-1` 을 붙들지 않고, `pytest-current` 링크로 가리킨 자리는 남는다."""
    home = root / "pytest-of-u"
    for n in ("pytest-1", "pytest-12", "pytest-3"):
        _put(home / n / "a")
    (home / "pytest-current").symlink_to(home / "pytest-3")
    p = _child("pass", f"{home}/pytest-12/a", f"--x={home}/pytest-current/a")
    try:
        rec = _go(root)
    finally:
        p.stdin.close()
        p.wait(timeout=30)
    assert _gone(rec, root) == {"pytest-of-u/pytest-1"} and rec["kept"] == {"쓰는 중": 2}, rec


def test_keeps_pytest_place_whose_lock_owner_lives(root):
    """4 — `.lock` 의 pid 가 살아 있으면 남기고 죽었으면 지운다. 못 읽는 글이면 산 것으로 본다."""
    dead = subprocess.Popen([sys.executable, "-c", ""])
    dead.wait(timeout=30)
    for n, text in (("1", os.getpid()), ("2", dead.pid), ("3", "")):
        _put(root / "pytest-of-u" / f"pytest-{n}" / ".lock", str(text))
    rec = _go(root)
    assert _gone(rec, root) == {"pytest-of-u/pytest-2"} and rec["kept"] == {"도는 pytest": 2}, rec


def test_keeps_protected_names_and_special_files(root):
    """5 — 계획서의 보호 이름 전부와 FIFO."""
    names = [f"claude-{os.getuid()}", "cc-daemon-1", "tmux-1000", ".X11-unix", ".X0-lock", ".ICE-unix", ".font-unix", ".XIM-unix",
             "ssh-abc", "systemd-private-x", "snap-private-tmp", "vscode-ipc", "code-server", "code-server-x", "watchdog-pc-1"]
    for n in names:
        _put(root / n)
    os.mkfifo(root / "pipe")
    _put(root / "bait")
    rec = _go(root)
    assert _gone(rec, root) == {"bait"} and rec["kept"] == {"보호 이름": len(names), "소켓·장치": 1}, rec


def test_keeps_worktrees_of_outside_repos_only(root, tmp_path):
    """6 — 바깥 저장소의 워크트리는 남기고, 저장소와 워크트리가 같은 항목 안이면(시험이 만든 것) 지운다. 깊이 3 까지 본다."""
    _put(root / "bait")
    _put(root / "wt" / "a" / "b" / "c" / ".git", f"gitdir: {tmp_path}/repo/.git/worktrees/w\n")
    _put(root / "pytest-of-u" / "pytest-1" / "t0" / "w" / ".git",
         f"gitdir: {root}/pytest-of-u/pytest-1/t0/r/.git/worktrees/w\n")
    _put(root / "near" / "w" / ".git", "gitdir: ../../near-repo/.git/worktrees/w\n")
    _put(root / "odd" / ".git", "??")
    rec = _go(root)
    assert _gone(rec, root) == {"bait", "pytest-of-u/pytest-1"}, rec
    assert rec["kept"] == {"바깥 저장소의 워크트리": 3}, rec


@pytest.mark.parametrize("bare", [False, True])
def test_keeps_the_repo_an_outside_worktree_lives_on(root, tmp_path, bare):
    """6 — 바깥 워크트리의 커밋은 원본 저장소에 있다. 워크트리가 살아 있으면 원본을 남기고, 사라졌으면 지운다."""
    _put(root / "bait")
    wts = root / "repo" / ("worktrees" if bare else ".git/worktrees")
    _put(wts / "w" / "gitdir", f"{tmp_path}/wt/.git\n")
    _put(wts / "in" / "gitdir", f"{root}/repo/in/.git\n")
    _put(root / "repo" / "in" / ".git", f"gitdir: {wts}/in\n")
    _put(tmp_path / "wt" / ".git", f"gitdir: {wts}/w\n")
    _kept(root, _go(root), "repo", "바깥 워크트리의 저장소")
    (tmp_path / "wt" / ".git").unlink()
    assert _gone(_go(root), root) == {"repo"}


def test_keeps_mounts_and_container_binds(root, tmp_path, monkeypatch):
    """7 — 안에 마운트 자리가 있거나 도는 컨테이너가 묶은 항목. 공백은 mountinfo 에 `\\040` 으로 적힌다."""
    for n in ("bait", "has mount", "bound", "bound-in"):
        _put(root / n / "d" / "f")
    proc = _fake_proc(tmp_path, "")
    with open(proc / "self" / "mountinfo", "a", encoding="utf-8") as f:
        f.write(f"40 22 0:9 / {str(root / 'has mount' / 'd').replace(' ', chr(92) + '040')} rw - tmpfs tmpfs rw\n")
    monkeypatch.setattr(tmpsweep, "PROC", str(proc))
    monkeypatch.setattr(tmpsweep, "_docker_bin", lambda: "docker")
    monkeypatch.setattr(tmpsweep, "_run", lambda argv: (0, "c1\n" if argv[1] == "ps" else f"{root}/bound\n{root}/bound-in/d/f\n\n", ""))
    rec = _go(root)
    assert _gone(rec, root) == {"bait"} and rec["kept"] == {"마운트": 1, "컨테이너": 2}, rec


# ── 못 재면 안 지운다 ─────────────────────────────────────────────────

@pytest.mark.parametrize("broken", ["net/unix", "self/mountinfo", "77"])
def test_unreadable_protection_list_stops_the_round(root, tmp_path, monkeypatch, broken):
    _put(root / "bait")
    proc = _fake_proc(tmp_path, "")
    monkeypatch.setattr(tmpsweep, "PROC", str(proc))
    os.rename(proc / broken, tmp_path / "moved")
    rec = _go(root)
    assert rec["blocked"] and not rec["removed"] and (root / "bait").exists(), rec
    os.rename(tmp_path / "moved", proc / broken)
    assert _gone(_go(root), root) == {"bait"}


def test_docker_that_cannot_answer_stops_the_round(root, monkeypatch):
    _put(root / "bait")
    asked = []
    monkeypatch.setattr(tmpsweep, "_docker_bin", lambda: "docker")
    monkeypatch.setattr(tmpsweep, "_run", lambda argv: asked.append(argv) or (1, "", "Cannot connect"))
    monkeypatch.setattr(tmpsweep, "ROOT", str(root))
    monkeypatch.setattr(tmpsweep, "load_rule", lambda: tmpsweep.Rule(1, 1, 80, 1))
    ok, line = tmpsweep.run_batch()
    assert ok is False and line.startswith("멈춤 — ") and "Cannot connect" in line and len(asked) == 2, line
    assert (root / "bait").exists()


def test_no_record_no_delete(root, monkeypatch, tmp_path):
    _put(root / "bait")
    monkeypatch.setattr(config, "TMP_SWEEP_LOG_PATH", str(tmp_path))          # 폴더라 못 연다
    with pytest.raises(OSError):
        _go(root)
    assert (root / "bait").exists()


def test_rechecks_right_before_deleting(root, monkeypatch):
    """훑은 뒤 지우기 전에 누가 쓰기 시작하거나 안을 고친 것은 남는다."""
    for n in ("bait", "touched", "taken"):
        _put(root / n / "f")
    real, shots = tmpsweep.snapshot, []

    def snap(r):
        shots.append(1)
        g = real(r)
        if len(shots) == 2:                      # 지우기 직전에 다시 뜬 목록
            g.live.add("taken")
            soon = time.time() + 4 * DAY
            os.utime(root / "touched" / "f", (soon, soon))
        return g
    monkeypatch.setattr(tmpsweep, "snapshot", snap)
    rec = _go(root)
    assert len(shots) == 2 and _gone(rec, root) == {"bait"} and rec["kept"] == {"쓰는 중": 1, "기준 나이 안": 1}, rec


def test_live_list_is_taken_again_while_deleting(root, monkeypatch):
    for n in "abc":
        _put(root / n)
    real, shots = tmpsweep.snapshot, []
    monkeypatch.setattr(tmpsweep, "snapshot", lambda r: shots.append(1) or real(r))
    monkeypatch.setattr(tmpsweep, "REFRESH_SEC", 0)
    assert len(_go(root)["removed"]) == 3 and len(shots) == 4


# ── 시간 상한·잠금·기록 ───────────────────────────────────────────────

def test_time_limit_leaves_the_rest_for_the_next_round(root, monkeypatch):
    for n in "abcd":
        _put(root / n)
    clock = [0.0]
    monkeypatch.setattr(tmpsweep, "_clock", lambda: clock[0])
    real = tmpsweep._delete
    monkeypatch.setattr(tmpsweep, "_delete", lambda p: clock.__setitem__(0, clock[0] + 50) or real(p))
    rec = _go(root)                              # 120초 — 0·50·100 에 하나씩 지우고 150 에서 멈춘다
    assert len(rec["removed"]) == 3 and rec["left"] == 1 and len(os.listdir(root)) == 1, rec
    assert "시간 상한으로 1개는 다음 회차" in tmpsweep.summary(rec)
    assert len(_go(root)["removed"]) == 1 and os.listdir(root) == []


def test_time_limit_also_stops_the_scan(root, monkeypatch):
    for n in "ab":
        _put(root / n / "f")
    ticks = iter(range(0, 10000, 70))
    monkeypatch.setattr(tmpsweep, "_clock", lambda: next(ticks))
    rec = _go(root)
    assert rec["left"] == 2 and not rec["removed"], rec


def test_second_round_steps_aside(root):
    _put(root / "bait")
    with tmpsweep._locked() as got:
        assert got and _go(root) is None
    assert (root / "bait").exists() and _gone(_go(root), root) == {"bait"}


def test_record_and_last(root, monkeypatch, capsys):
    _put(root / "big", "x" * 9000)
    _put(root / ".X9")
    rec = _go(root)
    with open(config.TMP_SWEEP_LOG_PATH, encoding="utf-8") as f:
        rows = [json.loads(ln) for ln in f]
    assert rows == [rec]
    assert rec["removed"][0]["path"] == str(root / "big") and rec["removed"][0]["bytes"] >= 9000 and rec["removed"][0]["age_h"] >= 95
    assert rec["before"] == rec["after"] == 10.0 and rec["kept"] == {"보호 이름": 1} and rec["rule"]["days"] == 3
    assert tmpsweep.main(["--last"]) == 0
    out = capsys.readouterr().out
    assert str(root / "big") in out and "보호 이름 1" in out
    monkeypatch.setattr(tmpsweep, "LOG_MAX_BYTES", 10)
    _go(root)
    assert os.path.exists(config.TMP_SWEEP_LOG_PATH + ".1")


def test_dry_run_deletes_and_writes_nothing(root, monkeypatch, capsys):
    _put(root / "bait")
    monkeypatch.setattr(tmpsweep, "ROOT", str(root))
    real = tmpsweep.sweep
    monkeypatch.setattr(tmpsweep, "sweep", lambda r, rule, apply: real(r, rule, apply=apply, now=time.time() + 4 * DAY))
    assert tmpsweep.main([]) == 0
    out = capsys.readouterr().out
    assert "지울 것" in out and str(root / "bait") in out and "모의 · 지울 것 1개" in out
    assert (root / "bait").exists() and not os.path.exists(config.TMP_SWEEP_LOG_PATH)


@pytest.mark.parametrize("live", ["/tmp", "/tmp/", "/var/tmp"])
def test_tests_cannot_delete_from_the_real_place(live, monkeypatch):
    """본체를 대역으로 막아 둔다 — 막이가 깨져도 이 시험이 진짜 자리를 지우지 않고 지기만 하게."""
    monkeypatch.setattr(tmpsweep, "_round", lambda *a: pytest.fail("진짜 임시 폴더에 닿았다"))
    with pytest.raises(wdhome.LiveStateInTest):
        tmpsweep.sweep(live, RULE, apply=True)


# ── 설정·배치·보관 대장 ───────────────────────────────────────────────

def test_rule_comes_from_settings(conn):
    assert REAL_LOAD() == tmpsweep.Rule(3, 3, 80, 1)
    for k, v in (("pytest_hours", 5), ("days", 7), ("pressure_pct", 60), ("pressure_days", 2)):
        assert defaults.accepts(f"tmpsweep.{k}", str(v)) and not defaults.accepts(f"tmpsweep.{k}", "0")
        tracker.setting_set(conn, f"tmpsweep.{k}", str(v))
    assert REAL_LOAD() == tmpsweep.Rule(5, 7, 60, 2)


def _job(conn, on):
    batch.ensure_catalog_jobs(conn, "2026-12-17T09:00:00")
    if on:
        tracker.batch_set_enabled(conn, tracker.batch_job_by_key(conn, "tmp-sweep")["id"], True)


def test_job_is_planted_off_and_runs_hourly(conn):
    item = batch.CATALOG[tmpsweep.JOB_KEY]
    assert item["seed_enabled"] is False and item["name"] == tmpsweep.JOB_NAME
    assert item["seed"] == [("*", f"{h:02d}:10") for h in range(24)] and batch.RUNNERS[item["run"]] is tmpsweep.run_batch
    _job(conn, False)
    assert tmpsweep.job_on() is False
    _job(conn, True)
    assert tmpsweep.job_on() is True


def test_ledger_names_the_job_only_when_it_is_on(conn):
    """꺼진 관제소에서 「정리 잡 꺼짐」이 울리지 않는다."""
    _job(conn, False)
    place = {p["key"]: p for p in retention.core_places()}["tmp"]
    got = retention.judge(place, {"exists": True, "bytes": 1, "oldest_days": 99}, None, time.time())
    assert place["runner"] == "" and got["status"] == "ok", got
    _job(conn, True)
    place = {p["key"]: p for p in retention.core_places()}["tmp"]
    assert place["runner"] == "batch:tmp-sweep" and place["disposal"] == "비우기" and place["path"] == tmpsweep.ROOT


# ── 전체 시험 앞의 자리 막이 ──────────────────────────────────────────

@pytest.fixture
def tight(root, monkeypatch):
    """여유를 정해 주는 자리 — `free` 에서 하나씩 꺼낸다. 정리는 부른 수만 센다."""
    free, swept = [], []
    monkeypatch.setattr(tmpsweep, "ROOT", str(root))
    monkeypatch.setattr(tmpsweep.tempfile, "gettempdir", lambda: str(root))
    monkeypatch.setattr(tmpsweep, "room", lambda p: (free.pop(0), 31 * tmpsweep.GIB))
    monkeypatch.setattr(tmpsweep, "job_on", lambda: True)
    monkeypatch.setattr(tmpsweep, "sweep", lambda *a, **kw: swept.append(kw))
    return free, swept


FULL = tmpsweep.FULL_TEST_BYTES


@pytest.mark.parametrize("on, rooms, sweeps, blocked", [
    (True, [FULL], 0, False),
    (True, [FULL - 1, FULL], 1, False),
    (True, [FULL - 1, FULL - 1], 1, True),
    (False, [FULL - 1], 0, True),
])
def test_room_sweeps_once_then_blocks(tight, monkeypatch, on, rooms, sweeps, blocked):
    free, swept = tight
    free += rooms
    monkeypatch.setattr(tmpsweep, "job_on", lambda: on)
    why = tmpsweep.room_for_full()
    assert bool(why) is blocked and swept == [{"apply": True}] * sweeps and not free, why


def test_room_text_never_changes_with_the_numbers(tight):
    free, _swept = tight
    free += [1, 2, 3 * tmpsweep.GIB, 4 * tmpsweep.GIB]
    assert tmpsweep.room_for_full() == tmpsweep.room_for_full() != ""


def test_room_errors_and_small_disks_do_not_block(tight, monkeypatch):
    free, swept = tight
    free.append(1)
    monkeypatch.setattr(tmpsweep, "job_on", lambda: 1 / 0)
    assert tmpsweep.room_for_full() == "" and not swept
    monkeypatch.setattr(tmpsweep, "room", lambda p: (0, FULL - 1))           # 다 비워도 모자라다 — 막으면 영영 안 돈다
    assert tmpsweep.room_for_full() == ""


def test_room_need_matches_the_declared_size_of_the_full_test():
    decl = os.path.join(WD, ".watchdog", "repo.toml")
    if not os.path.isfile(decl):    # 발행 트리는 `.watchdog/` 를 뺀다(`pubgate.PUBLISH_EXCLUDE`)
        pytest.skip("작업 레포 선언이 없는 사본(발행본)")
    with open(decl, "rb") as f:
        assert tomllib.load(f)["pcrun"]["kinds"]["claude-test"]["mem_mb"] * 1024 ** 2 == FULL



# ── 시험이 흘리는 자리 ────────────────────────────────────────────────

def test_conftest_drops_the_places_it_named(tmp_path):
    """루트 conftest 가 이름만 정한 「없는 파일」 자리를 누가 만들면, 이름을 정한 프로세스가 끝날 때 지운다. 물려받은 자식이 끝날 때는
    그대로다. `WATCHDOG_TEST_TRACKER_DB` 로 받은 자리는 안 지운다."""
    code = ("import os, subprocess, sys\nsys.path.insert(0, os.getcwd())\nimport conftest, tracker\n"
            "tracker.connect().close()\n"
            "for k in ('WATCHDOG_SITE', 'WATCHDOG_ISSUELOW_STATE'): os.makedirs(os.path.dirname(os.environ[k]), exist_ok=True)\n"
            "subprocess.run([sys.executable, '-c', 'import tracker; tracker.connect().close()'], check=True)\n"
            "if os.fork() == 0: sys.exit(0)\n"
            "os.wait()\n"
            "print(os.path.isfile(os.environ['WATCHDOG_TRACKER_DB']), len(os.listdir(os.environ['TMPDIR'])))\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_TEST_")}

    def run(**more):
        d = tmp_path / f"tmp{len(more)}"
        d.mkdir()
        p = subprocess.run([sys.executable, "-c", code], cwd=WD, env={**env, "TMPDIR": str(d), **more},
                           capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr[-2000:]
        return p.stdout.split(), [n for n in os.listdir(d) if n.startswith("watchdog-test-")]
    # 「없는 파일」 자리 셋(받은 DB 자리가 있으면 둘)과 유닛 막이 폴더 하나(`unitguard`, 이슈 #20710)
    assert run() == (["True", "4"], [])
    given = tmp_path / "given" / "tracker.db"
    assert run(WATCHDOG_TEST_TRACKER_DB=str(given)) == (["True", "3"], []) and given.exists()


# ── 보관 현황 비우기의 실행기 계약(이슈 #20485 6-2) ────────────────────

def test_clean_plan_lists_what_the_sweep_would_delete_and_writes_nothing(root):
    _put(root / "old" / "f")
    _put(root / "pytest-of-me" / "pytest-3" / "f")
    plan = tmpsweep.clean_plan(time.time() + 4 * DAY, root=str(root), rule=RULE)
    assert {(t["key"], t["kind"]) for t in plan["todo"]} == {("old", "보통"), ("pytest-of-me/pytest-3", "시험 자리")}
    assert plan["blocked"] == "" and plan["unseen"] == 0 and plan["kept"] == []
    assert (root / "old" / "f").exists()


def test_clean_plan_criteria_follow_pressure_days_when_disk_is_full(root, monkeypatch):
    _put(root / "mid" / "f")
    rule = tmpsweep.Rule(3, 3, 80, 1)
    monkeypatch.setattr(tmpsweep, "usage", lambda r: 90.0)
    now = time.time() + 2 * DAY                                   # 2일 된 것 — 급할 때만 지운다
    plan = tmpsweep.clean_plan(now, root=str(root), rule=rule)
    text = " ".join(plan["criteria"])
    assert plan["pressed"] is True and "손댄 지 1일" in text and "80% 넘음" in text and "3일" not in text
    assert [t["key"] for t in plan["todo"]] == ["mid"]
    monkeypatch.setattr(tmpsweep, "usage", lambda r: 10.0)
    calm = tmpsweep.clean_plan(now, root=str(root), rule=rule)
    ctext = " ".join(calm["criteria"])
    assert calm["pressed"] is False and "손댄 지 3일" in ctext and "넘음" not in ctext and calm["todo"] == []


def test_clean_plan_counts_young_and_what_turns_old_by_horizon(root):
    _put(root / "young" / "f")
    now = time.time() + 2 * DAY
    plan = tmpsweep.clean_plan(now, horizon=now + 1.5 * DAY, root=str(root), rule=RULE)
    assert plan["todo"] == [] and plan["early"]["n"] == 1 and plan["early"]["bytes"] is None
    assert plan["early"]["by_horizon"]["n"] == 1 and plan["early"]["by_horizon"]["bytes"] > 0


def test_clean_plan_keeps_counts_not_names(root):
    _put(root / "tmux-1000" / "f")
    plan = tmpsweep.clean_plan(time.time() + 4 * DAY, root=str(root), rule=RULE)
    assert plan["kept_counts"] == {"보호 이름": 1} and plan["kept"] == []


def test_clean_plan_stops_at_budget_and_reports_unseen(root):
    for i in range(3):
        _put(root / f"d{i}" / "f")
    plan = tmpsweep.clean_plan(time.time() + 4 * DAY, budget_sec=0, root=str(root), rule=RULE)
    assert plan["unseen"] == 3 and plan["todo"] == []


def test_clean_plan_blocked_guard_lists_nothing(root, monkeypatch):
    def blocked(r):
        raise tmpsweep.Blocked("소켓 목록을 못 떴다")
    monkeypatch.setattr(tmpsweep, "snapshot", blocked)
    plan = tmpsweep.clean_plan(time.time() + 4 * DAY, root=str(root), rule=RULE)
    assert plan["blocked"] == "소켓 목록을 못 떴다" and plan["todo"] == []


def test_clean_apply_deletes_only_listed_and_rechecks(root):
    for n in ("a", "b", "c"):
        _put(root / n / "f")
    got = []
    r = tmpsweep.clean_apply(["a", "gone-x", "../etc", "c"], on_item=lambda *x: got.append(x),
                             root=str(root), rule=RULE, now=time.time() + 4 * DAY)
    assert r == {"blocked": "", "busy": False}
    assert [(k, res) for k, res, _w, _b in got] == [("a", "removed"), ("gone-x", "gone"), ("../etc", "kept"),
                                                    ("c", "removed")]
    assert not (root / "a").exists() and (root / "b").exists()


def test_clean_apply_keeps_what_turned_young(root):
    _put(root / "a" / "f")
    got = []
    tmpsweep.clean_apply(["a"], on_item=lambda *x: got.append(x), root=str(root), rule=RULE, now=time.time())
    assert [(k, res, why) for k, res, why, _b in got] == [("a", "kept", "기준 나이 안")] and (root / "a").exists()


def test_clean_apply_is_busy_while_the_sweep_holds_the_lock(root):
    _put(root / "a" / "f")
    got = []
    with tmpsweep._locked() as held:
        assert held
        r = tmpsweep.clean_apply(["a"], on_item=lambda *x: got.append(x), root=str(root), rule=RULE,
                                 now=time.time() + 4 * DAY)
    assert r == {"blocked": "", "busy": True} and got == [] and (root / "a").exists()


def test_root_env_moves_the_place(tmp_path):
    out = subprocess.run([sys.executable, "-c", "import tmpsweep;print(tmpsweep.ROOT)"], cwd=WD, capture_output=True,
                         text=True, env={**os.environ, "WATCHDOG_TMP_SWEEP_ROOT": str(tmp_path)}, timeout=60)
    assert out.stdout.strip() == str(tmp_path)


def test_clean_apply_rejects_keys_units_would_never_list(root, tmp_path):
    outside = tmp_path / "outside"
    _put(outside / "victim")
    _put(root / "a" / "f")
    _put(root / "pytest-of-x" / "pytest-1" / "f")
    os.symlink(outside, root / "link")
    got = []
    r = tmpsweep.clean_apply(["link/victim", "a/f", ".", "./a", "pytest-of-x", "/abs", "a//f", "link"],
                             on_item=lambda *x: got.append(x), root=str(root), rule=RULE, now=time.time() + 4 * DAY)
    assert r == {"blocked": "", "busy": False}
    assert [(k, res) for k, res, _w, _b in got[:7]] == [(k, "kept") for k in
                                                        ("link/victim", "a/f", ".", "./a", "pytest-of-x", "/abs", "a//f")]
    assert (outside / "victim").exists() and (root / "a" / "f").exists() and (root / "pytest-of-x" / "pytest-1" / "f").exists()
    assert got[7][:2] == ("link", "removed") and (outside / "victim").exists()      # 링크 자체만 지워진다


def test_clean_apply_does_not_follow_a_symlinked_pytest_home(root, tmp_path):
    outside = tmp_path / "outside"
    _put(outside / "pytest-1" / "victim")
    os.symlink(outside, root / "pytest-of-x")
    got = []
    tmpsweep.clean_apply(["pytest-of-x/pytest-1"], on_item=lambda *x: got.append(x), root=str(root), rule=RULE,
                         now=time.time() + 4 * DAY)
    assert [(k, res) for k, res, _w, _b in got] == [("pytest-of-x/pytest-1", "kept")]
    assert (outside / "pytest-1" / "victim").exists()


# ── 작업자 PC 의 몫(이슈 #20676) ──────────────────────────────────────

NOW_RULE = {"pytest_hours": 1e-6, "days": 1e-7, "pressure_pct": 80, "pressure_days": 1e-7}


def _far(root, monkeypatch, given, seen=True):
    monkeypatch.setattr(tmpsweep, "ROOT", str(root))
    if seen:
        farjobs.listed("tmp-sweep", [])
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("작업자의 몸통이 DB 를 열었다"))
    time.sleep(0.05)
    return farjobs.job("tmp-sweep").far(given)


def test_worker_sweeps_by_the_consoles_rule(root, monkeypatch):
    _put(root / "bait")
    ok, line = _far(root, monkeypatch, {"at": time.time(), "rule": NOW_RULE})
    assert ok and line.startswith("1개") and not (root / "bait").exists(), line
    _put(root / "young")
    ok, line = _far(root, monkeypatch, {"at": time.time(), "rule": {**NOW_RULE, "days": 3, "pressure_days": 1}})
    assert ok and (root / "young").exists(), line


@pytest.fixture
def unseen(monkeypatch, tmp_path):
    """아직 아무 목록도 안 낸 PC."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))


def test_the_first_round_on_a_worker_only_lists(unseen, root, monkeypatch):
    _put(root / "bait")
    given = {"at": time.time(), "rule": NOW_RULE}
    ok, line = _far(root, monkeypatch, given, seen=False)
    assert ok and "지울 것 1개" in line and line.endswith(": bait") and (root / "bait").exists(), line
    ok, line = _far(root, monkeypatch, given, seen=False)
    assert ok and line.startswith("1개") and not (root / "bait").exists(), line


def test_a_list_that_could_not_be_made_is_still_the_first_round(unseen, root, monkeypatch):
    def blind(_root):
        raise tmpsweep.Blocked("산 자리를 못 읽었다")
    _put(root / "bait")
    given = {"at": time.time(), "rule": NOW_RULE}
    with monkeypatch.context() as m:
        m.setattr(tmpsweep, "snapshot", blind)
        ok, line = _far(root, monkeypatch, given, seen=False)
    assert not ok and "멈춤" in line and "목록" not in line and farjobs.first("tmp-sweep")
    ok, line = _far(root, monkeypatch, given, seen=False)
    assert ok and "목록만" in line and (root / "bait").exists()


def test_the_room_check_on_a_worker_takes_only_pytest_folders_before_the_first_list(unseen, root, monkeypatch):
    """첫 목록을 아무도 못 본 PC 에서 게이트가 치우는 것은 pytest 도 스스로 돌려 지우는 자리뿐이다. 목록이 난 뒤와 관제소 PC 는 앞과 같다."""
    monkeypatch.setattr(tmpsweep, "ROOT", str(root))
    monkeypatch.setattr(tmpsweep.tempfile, "gettempdir", lambda: str(root.parent))
    monkeypatch.setattr(tmpsweep, "room", lambda p: (0, 31 * tmpsweep.GIB))
    monkeypatch.setattr(tmpsweep, "job_on", lambda: True)
    monkeypatch.setattr(tmpsweep, "load_rule", lambda: tmpsweep.Rule(**NOW_RULE))
    monkeypatch.setattr(tmpsweep.owner, "worker", lambda: True)
    _put(root / "my-notes")
    _put(root / "pytest-of-x" / "pytest-1" / "f")
    time.sleep(0.05)
    assert tmpsweep.room_for_full()
    assert (root / "my-notes").exists() and not (root / "pytest-of-x" / "pytest-1").exists()
    farjobs.listed("tmp-sweep", [])
    tmpsweep.room_for_full()
    assert not (root / "my-notes").exists()


@pytest.mark.parametrize("given", [
    None, {}, {"rule": NOW_RULE}, {"at": 0, "rule": NOW_RULE}, {"at": "ahead", "rule": NOW_RULE}, {"at": "now"}, {"at": "now", "rule": {}},
    {"at": "now", "rule": {k: v for k, v in NOW_RULE.items() if k != "pressure_days"}}, {"at": "now", "rule": {**NOW_RULE, "days": 0}},
    {"at": "now", "rule": {**NOW_RULE, "days": None}}, {"at": "now", "rule": {**NOW_RULE, "days": float("nan")}}])
def test_worker_deletes_nothing_without_a_whole_fresh_rule(root, monkeypatch, given):
    _put(root / "bait")
    if given and isinstance(given.get("at"), str):
        given = {**given, "at": time.time() + (3600 if given["at"] == "ahead" else 0)}
    ok, line = _far(root, monkeypatch, given)
    assert not ok and line.startswith("아무것도 안 지웠다") and (root / "bait").exists(), line


def test_carry_is_the_settings_and_json(monkeypatch):
    monkeypatch.setattr(tmpsweep, "load_rule", lambda: RULE)
    got = json.loads(json.dumps(farjobs.job("tmp-sweep").carry()))
    assert got["rule"] == RULE._asdict() and not farjobs.stale(got)
