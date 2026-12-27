"""창구(이슈 #20676 판 5) — 아는 물음에만 답하나, git 이 그 위로 도나, 큰 것이 작은 것을 막지 않나, 끊기거나 자식이 바뀌어도 남는 것이 없나."""
import contextlib
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

import farpipe
import farside
import pcagent
import pclink
from link_fake import Far, wait

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARENT = """
import sys
sys.path.insert(0, {wd!r})
import farside
print(farside.keep() or "놓았다", flush=True)
sys.stdin.read()
"""
# 다리의 짝 — 부탁의 자식을 띄우고 관을 쥔다. `새 자식` 은 하나를 더 띄우고 `앞 자식` 은 맨 앞의 관을 닫는다
PEER = """
import subprocess, sys
kids = []
for line in sys.stdin:
    if line == "앞 자식\\n":
        kids[0].stdin.close()
        continue
    p = subprocess.Popen([sys.executable, "-c", sys.argv[1]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True)
    kids.append(p)
    print(p.pid, p.stdout.readline(), end="", flush=True)
"""
BUSY = PARENT + "import time; time.sleep(60)\n"        # 다리가 끝나도 하던 부탁을 마저 하는 자식
CLEAN = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "GIT_", "PYTEST_"))}
REAL_HOME = CLEAN.get("HOME")           # 시험이 `CLEAN` 의 홈을 갈아 끼웠나를 가른다


def git(cwd, *args, env=None, **kw):
    kw = {"check": True, "capture_output": True, "text": True, "timeout": 120, **kw}
    return subprocess.run(["git", *args], cwd=cwd, env=env or {**CLEAN, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}, **kw)


def init(repo, *how):
    git(repo, "init", "-qb", "main", *how)
    git(repo, "config", "core.compression", "0")        # 재는 것은 관이지 압축이 아니다


def commit(repo, text, name="a"):
    (repo / name).write_bytes(text if isinstance(text, bytes) else text.encode())
    git(repo, "add", name)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")
    return git(repo, "rev-parse", "HEAD").stdout.strip()


def registry(home, **repos):
    """작업자에 놓이는 작은 사본의 두 표."""
    conn = sqlite3.connect(home / "tracker.db")
    conn.executescript("CREATE TABLE repo(key TEXT, enabled INTEGER); CREATE TABLE executor_repo(executor_id TEXT, repo_key TEXT, local_path TEXT);")
    for key, path in repos.items():
        conn.execute("INSERT INTO repo VALUES (?, ?)", (key, int(key != "off")))
        conn.execute("INSERT INTO executor_repo VALUES ('local', ?, ?)", (key, str(path)))
    conn.commit()
    conn.close()


class Worker:
    """부탁의 자식 대신 `farside.keep` 만 부르는 프로세스들. 관제소의 소켓은 작업자의 것으로 가는 링크다 — ssh 는 뒤의 시험이 잰다."""

    def __init__(self, home):
        self.home, self.all, self.kids, self.born = home, [], [], {}       # `born` 은 적을 때의 뜬 때
        os.makedirs(home / "run" / "far", mode=0o700, exist_ok=True)
        os.symlink("../far.sock", home / "run" / "far" / "w1.sock")

    def _run(self, *argv, **more):
        env = {**CLEAN, "HOME": str(self.home), "WATCHDOG_HOME": str(self.home), "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": "", **more}
        p = subprocess.Popen([sys.executable, "-c", *argv], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.all.append(p)
        return p

    def parent(self):
        given = CLEAN.get("HOME")           # 시험이 준 작업자의 홈(머지 잠금 자리) — 없으면 임시 홈이다
        p = self._run(PARENT.format(wd=WD), **({"HOME": given} if given != REAL_HOME else {}))
        assert p.stdout.readline() == "놓았다\n"
        return p

    def peer(self, child=PARENT):
        """부탁의 자식을 하나 띄운 짝."""
        p = self._run(PEER, child.format(wd=WD))
        self.more(p)
        return p

    def more(self, peer):
        """그 짝의 새 자식."""
        peer.stdin.write("새 자식\n")
        peer.stdin.flush()
        pid, said = peer.stdout.readline().split()
        assert said == "놓았다"
        self.kids.append(int(pid))
        self.born[int(pid)] = farside._born(int(pid))

    def server(self):
        """지금 답하는 서버의 pid."""
        return farside.ask("w1", "ping", {}, timeout=20)[0]["pid"]

    def close(self):
        for p in self.all:
            p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()
        for pid in self.kids:
            if (born := farside._born(pid)) is None or born != self.born.get(pid):   # 끝난 번호는 남에게 갔을 수 있다
                continue
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


@pytest.fixture
def home(short_dir, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(short_dir))
    return short_dir


@pytest.fixture
def worker(home):
    w = Worker(home)
    yield w
    w.close()


@pytest.fixture
def edge(home):
    """작업자의 저장소 하나와 그것을 적은 작은 사본."""
    repo = home / "edge"
    repo.mkdir()
    init(repo)
    commit(repo, "하나")
    registry(home, edge=repo, off=repo, none=home / "nowhere")
    return repo


def alive(pid):
    return farside._born(pid) is not None


def home_of(pid):
    """그 프로세스가 뜰 때 받은 `HOME`."""
    with open(f"/proc/{pid}/environ", "rb") as f:
        return next((x[5:].decode() for x in f.read().split(b"\0") if x.startswith(b"HOME=")), "")


def test_the_processes_of_the_stand_in_never_stand_in_the_real_home(worker, home):
    assert home_of(worker.parent().pid) == str(home)


def test_closing_leaves_a_number_that_went_to_someone_else(home):
    w = Worker(home)
    mine, other = (subprocess.Popen(["sleep", "30"]) for _ in range(2))
    w.kids += [mine.pid, other.pid]
    w.born = {mine.pid: farside._born(mine.pid), other.pid: farside._born(other.pid) - 1}
    w.close()
    try:
        assert mine.wait(10) == -signal.SIGKILL
        with pytest.raises(subprocess.TimeoutExpired):
            other.wait(1)
    finally:
        other.kill()
        other.wait()


def gits(repo):
    """그 저장소에서 도는 git 들."""
    out = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        with contextlib.suppress(OSError):
            argv = open(f"/proc/{pid}/cmdline", "rb").read()
            if b"git" in argv.split(b"\0")[0] and (str(repo).encode() in argv or os.readlink(f"/proc/{pid}/cwd").startswith(str(repo))):
                out.append(int(pid))
    return out


def fetch(home, *refs, url="far:edge", into="hub", **kw):
    hub = home / into
    if not hub.exists():
        hub.mkdir()
        init(hub, "--bare")
    return git(hub, "fetch", "-q", url, *refs, env=farside.git_env("w1"), **kw)


# ── 받는 물음과 안 받는 물음 ────────────────────────────────────────────────

@pytest.mark.parametrize("do,args,code", [
    ("run", {}, "refused"), ("ping", {"cmd": "id"}, "refused"), ("git", {"service": "git-upload-pack"}, "refused"),
    ("git", {"service": "git-upload-pack", "repo": "edge", "path": "/"}, "refused"), ("git", {"service": "git-shell", "repo": "edge"}, "refused"),
    ("git", {"service": "git-upload-pack", "repo": "nope"}, "refused"), ("git", {"service": "git-upload-pack", "repo": "off"}, "refused"),
    ("git", {"service": "git-upload-pack", "repo": "../edge"}, "refused"), ("git", {"service": "git-upload-pack", "repo": ["edge"]}, "refused"),
    ("git", {"service": ["git-upload-pack"], "repo": "edge"}, "refused"), ("git", {"service": "git-upload-pack", "repo": "edge", "proto": "x\ny"}, "refused"),
    ("git", {"service": "git-upload-pack", "repo": "none"}, "gone"), (["ping"], {}, "refused"), ("ping", {"v": 1}, "ok")])
def test_only_the_words_in_the_table_are_answered(worker, edge, do, args, code):
    worker.parent()
    if code == "ok":
        row, body = farside.ask("w1", do, args, timeout=20)
        here, gen, whose, error = row.pop("owner")            # 다리가 누구의 작업자인지 여기서 듣는다
        assert abs(row.pop("now") - time.time()) < 20 and (row, body) == ({"ok": True, "len": 0, "pid": worker.server()}, b"") and type(here) is bool and type(gen) is int and (whose, error) == (str(whose), str(error))
        return
    with pytest.raises(farside.Gone if code == "gone" else farside.Failed) as e:
        farside.stream("w1", do, args, timeout=20)
    assert e.value.code == code


@pytest.mark.parametrize("raw,code", [(b'{"v": 2, "do": "ping"}\n', "version"), (b'{"do": "ping"}\n', "version"), (b"GET / HTTP/1.1\r\n", "refused"),
                                      (b"[1]\n", "refused"), (b"x" * (farpipe.HEAD_MAX + 10), "refused")])
def test_another_version_and_noise_are_refused(worker, raw, code):
    worker.parent()
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(farside.hub_sock("w1"))
        with contextlib.suppress(BrokenPipeError):
            s.sendall(raw)
        assert farpipe.read_head(s, time.monotonic() + 20)["code"] == code


def test_an_empty_small_copy_is_not_an_unregistered_repo(worker):
    """사본이 아직 안 왔으면 「등록 안 됐다」가 아니라 「모른다」다."""
    worker.parent()
    with pytest.raises(farside.Failed, match="작은 사본") as e:
        farside.stream("w1", "git", {"service": "git-upload-pack", "repo": "edge"}, timeout=20)
    assert e.value.code == "failed"


# ── 관제소 쪽 ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("pc", ["", None, "../w1", "W1"])
def test_the_console_pc_itself_has_no_window(home, pc):
    for call in (lambda: farside.ask(pc, "ping", {}, timeout=1), lambda: farside.stream(pc, "ping", {}), lambda: farside.git_env(pc)):
        with pytest.raises(ValueError):
            call()


@pytest.fixture
def fake(home):
    """정한 바이트로 답하는 창구."""
    os.makedirs(home / "run" / "far")
    ear = socket.socket(socket.AF_UNIX)
    ear.bind(farside.hub_sock("w1"))
    ear.listen()

    def answer(data, hold=0.0):
        def go():
            s, _ = ear.accept()
            with s:
                s.recv(1 << 16)
                s.sendall(data)
                time.sleep(hold)
        threading.Thread(target=go, daemon=True).start()
    yield answer
    ear.close()


@pytest.mark.parametrize("said,hold,kind,why", [
    (b"", 0, farside.Away, "다리가 없다"), (b"", 2, farside.Away, "0.5초 안에"), (b'{"ok": true, "len": 5}\nabc', 0, farside.Away, "답하다가"),
    (b'{"ok": true, "len": 5}\nabc', 2, farside.Away, "0.5초 안에"), (b"hello\n", 0, farside.Failed, "모르는 말"),
    (b'{"ok": true, "len": -1}\n', 0, farside.Failed, "크기"), (b'{"ok": true, "raw": true}\n', 0, farside.Failed, "크기"),
    (b'{"ok": false, "code": "gone", "why": "w"}\n', 0, farside.Gone, "w"), (b'{"ok": false, "code": "busy", "why": "w"}\n', 0, farside.Failed, "w")])
def test_what_could_not_be_read_is_never_an_empty_answer(fake, said, hold, kind, why):
    fake(said, hold)
    with pytest.raises(kind, match=why):
        farside.ask("w1", "x", {}, timeout=0.5)


def test_nobody_listens_is_away(home):
    with pytest.raises(farside.Away, match="다리가 없다"):
        farside.ask("w1", "ping", {}, timeout=5)
    os.makedirs(home / "run")
    (home / "run" / "link-w1.json").write_text('{"state": "끊김", "why": "망이 없다"}')
    with pytest.raises(farside.Away, match="w1 이 닿지 않는다"):
        farside.ask("w1", "ping", {}, timeout=5)


# ── git ─────────────────────────────────────────────────────────────────────

def test_real_git_fetches_whatever_the_persons_settings_say(worker, edge, home, monkeypatch):
    """사람의 `insteadOf`·`GIT_DIR` 은 주소와 저장소를 딴 데로 돌린다."""
    worker.parent()
    (home / ".gitconfig").write_text('[url "/nowhere/"]\n\tinsteadOf = far:\n[protocol "ssh"]\n\tallow = never\n')
    for k, v in {"HOME": str(home), "GIT_DIR": "/nowhere", "GIT_SSH_COMMAND": "false"}.items():
        monkeypatch.setenv(k, v)
    fetch(home, "+refs/heads/*:refs/pc/w1/heads/*")
    assert git(home / "hub", "for-each-ref", "--format=%(refname) %(objectname)").stdout.split() == \
        ["refs/pc/w1/heads/main", git(edge, "rev-parse", "HEAD").stdout.strip()]
    new = commit(edge, "둘")
    fetch(home, "+refs/heads/*:refs/pc/w1/heads/*")
    assert git(home / "hub", "rev-parse", "refs/pc/w1/heads/main").stdout.strip() == new


@pytest.mark.parametrize("url,kind", [("far:none", farside.Gone), ("far:nope", farside.Failed)])
def test_why_git_failed_is_told_apart(worker, edge, home, url, kind):
    worker.parent()
    p = fetch(home, "main", url=url, check=False)
    assert p.returncode and type(farside.git_fault("w1", p.stderr)) is kind
    p = fetch(home, "no-such-branch", check=False)
    assert type(f := farside.git_fault("w1", p.stderr)) is farside.Failed and "no-such-branch" in f.why
    worker.close()
    wait(lambda: fetch(home, "main", check=False).stderr.startswith("[far] away"))
    assert type(farside.git_fault("w1", fetch(home, "main", check=False).stderr)) is farside.Away


def test_a_push_lands_only_under_refs_pc_and_runs_no_hook(worker, edge, home):
    worker.parent()
    for name in ("pre-receive", "update", "post-receive", "post-update", "reference-transaction"):
        hook = edge / ".git" / "hooks" / name
        hook.write_text(f"#!/bin/sh\ntouch {home}/hooked\n")
        hook.chmod(0o755)
    git(edge, "config", "receive.denyNonFastForwards", "true")
    old = git(edge, "rev-parse", "HEAD").stdout.strip()
    mine = home / "mine"
    git(home, "clone", "-q", str(edge), str(mine))
    new = commit(mine, "셋")

    def push(*refs):
        return git(mine, "push", "-q", "--force", "far:edge", *refs, env=farside.git_env("w1"), check=False)
    push(f"{new}:refs/pc/w2/heads/x")
    assert git(edge, "rev-parse", "refs/pc/w2/heads/x").stdout.strip() == new
    for bad in ("refs/heads/x", "refs/heads/main", "refs/pc", "refs/remotes/origin/main", "refs/pcx/a"):
        p = push(f"{new}:refs/pc/w2/heads/y", f"{new}:{bad}")
        assert p.returncode and ("refs/pc/ 밖은" in p.stderr or bad == "refs/pc"), (bad, p.stderr)
    assert push(":refs/heads/main").returncode and git(edge, "rev-parse", "main").stdout.strip() == old
    assert git(edge, "for-each-ref", "--format=%(refname)").stdout.split() == ["refs/heads/main", "refs/pc/w2/heads/x"]
    assert push(f"{old}:refs/pc/w2/heads/x").returncode == 0 and push(":refs/pc/w2/heads/x").returncode == 0
    guard = home / "run" / "far-hooks" / "pre-receive"
    guard.chmod(0o600)                                  # git 은 못 돌리는 훅을 말없이 건너뛴다
    assert push(f"{new}:refs/heads/x").returncode
    guard.unlink()
    assert push(f"{new}:refs/heads/x").returncode and git(edge, "for-each-ref", "--format=%(refname)").stdout.split() == ["refs/heads/main"]
    assert not (home / "hooked").exists()


# ── 큰 것과 작은 것 ─────────────────────────────────────────────────────────

BIG = 200 << 20


@pytest.fixture
def big(edge):
    commit(edge, os.urandom(BIG), "big")
    return edge


def test_small_questions_do_not_wait_behind_a_big_transfer(worker, big, home):
    worker.parent()
    worker.server()
    took, done = [], threading.Event()

    def pour():
        fetch(home, "+refs/heads/*:refs/pc/w1/heads/*")
        done.set()
    t = threading.Thread(target=pour)
    t.start()
    wait(lambda: gits(big))
    while not done.is_set():
        at = time.monotonic()
        farside.ask("w1", "ping", {}, timeout=5)
        took.append(time.monotonic() - at)
        done.wait(0.02)
    t.join()
    size = sum(f.stat().st_size for f in (home / "hub" / "objects").rglob("*") if f.is_file())
    print(f"ping {len(took)}번, 가장 느린 것 {max(took) * 1000:.1f}ms, 받은 것 {size >> 20}MB")
    assert size > BIG and quick(took)


def quick(took):
    """스물에 열아홉은 0.2초 안이다. 하나는 바쁜 PC 의 몫이되 2초를 넘지 않는다."""
    return len(took) >= 5 and sorted(took)[len(took) * 19 // 20] < 0.2 and max(took) < 2


def pouring(repo):
    """git 이 흘리는 가운데 멈춰 있는 이음 하나."""
    s = farside.stream("w1", "git", {"service": "git-upload-pack", "repo": "edge"}, timeout=20)
    s.settimeout(20)
    sha = git(repo, "rev-parse", "HEAD").stdout.strip()
    seen = b""
    while not seen.endswith(b"0000"):
        seen += s.recv(1 << 16)
    s.sendall(b"".join(f"{len(x) + 4:04x}{x}".encode() for x in [f"want {sha}\n"]) + b"0000" + b"0009done\n")
    assert s.recv(1 << 16)
    return s


def rest(s):
    n = 0
    while data := s.recv(1 << 20):
        n += len(data)
    s.close()
    return n


def test_a_caller_that_leaves_leaves_no_git(worker, big):
    worker.parent()
    s = pouring(big)
    assert gits(big)
    s.close()
    wait(lambda: not gits(big))
    ear = farside.stream("w1", "git", {"service": "git-receive-pack", "repo": "edge"}, timeout=20)
    wait(lambda: gits(big))
    ear.close()                                         # 아무 말도 안 한 채 떠났다
    wait(lambda: not gits(big))


def test_seats_for_git_and_for_reads_are_counted_apart(worker, big):
    worker.parent()
    held = [pouring(big) for _ in range(farside.GITS)]
    with pytest.raises(farside.Failed) as e:
        farside.stream("w1", "git", {"service": "git-upload-pack", "repo": "edge"}, timeout=20)
    assert e.value.code == "busy" and worker.server()
    held.pop().close()
    wait(lambda: len(gits(big)) < 2 * farside.GITS and _seat(big))
    for s in held:
        s.close()


def _seat(repo):
    try:
        pouring(repo).close()
        return True
    except farside.Failed:
        return False


def _here(home, monkeypatch, body):
    """이 프로세스에서 도는 서버. 동사 `slow` 의 몸통이 `body` 다."""
    monkeypatch.setitem(farside.VERBS, "slow", farside.Verb((), lambda a: a, body))
    os.makedirs(home / "run" / "far", exist_ok=True)
    ear, (tie, mine), link = farside.place(), os.pipe(), os.pidfd_open(os.getpid())
    os.symlink("../far.sock", home / "run" / "far" / "w1.sock")
    t = threading.Thread(target=farside.serve, args=(ear, tie, link), daemon=True)
    t.start()
    return t, mine


def test_reads_beyond_the_seats_are_busy_and_a_body_that_breaks_is_told(home, monkeypatch):
    go = threading.Event()
    t, mine = _here(home, monkeypatch, lambda a: go.wait(20) and ({"n": 1}, b"x" * 3_000_000))
    got = []
    ts = [threading.Thread(target=lambda: got.append(farside.ask("w1", "slow", {}, timeout=20))) for _ in range(farside.READS)]
    for x in ts:
        x.start()

    def full():
        try:
            farside.ask("w1", "ping", {}, timeout=5)
        except farside.Failed as e:
            return e.code == "busy"
    wait(full)
    silent = [socket.socket(socket.AF_UNIX) for _ in range(farside.CONNS - farside.READS)]     # 잇고 아무 말도 안 한다
    for s in silent:
        s.connect(farside.hub_sock("w1"))
    wait(full)
    go.set()
    for x in ts:
        x.join()
    assert [(r["n"], len(b)) for r, b in got] == [(1, 3_000_000)] * farside.READS
    for s in silent:
        s.close()
    monkeypatch.setitem(farside.VERBS, "slow", farside.Verb((), lambda a: a, lambda a: 1 // 0))
    wait(lambda: not full())
    with pytest.raises(farside.Failed, match="ZeroDivisionError"):
        farside.ask("w1", "slow", {}, timeout=5)
    os.close(mine)
    t.join(10)
    assert not t.is_alive()


# ── 자식이 바뀔 때 ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("how", ["닫힘", "죽음"])
def test_what_was_flowing_goes_on_when_the_child_changes(worker, big, how):
    """새 자식이 이름을 넘겨받아도, 앞의 부모가 어떻게 끝나도 흐르던 것은 끝까지 간다. 그 뒤 앞의 서버는 남지 않는다."""
    first = worker.parent()
    old = worker.server()
    s = pouring(big)
    worker.parent()
    new = worker.server()
    assert new != old
    first.stdin.close() if how == "닫힘" else first.kill()
    first.wait(10)
    time.sleep(0.3)
    assert alive(old) and worker.server() == new
    assert rest(s) > BIG - (1 << 20)
    wait(lambda: not alive(old))
    assert alive(new)


def silent(verb="git", **args):
    """잇고 아무 말도 안 하는 이음 하나 — 관제소 PC 가 말없이 사라진 뒤의 꼴이다."""
    return farside.stream("w1", verb, {"service": "git-receive-pack", "repo": "edge"} if verb == "git" else args, timeout=20)


def ended(s):
    s.settimeout(20)
    with contextlib.suppress(ConnectionResetError), s:
        while s.recv(1 << 20):
            pass


@pytest.mark.parametrize("child", [PARENT, BUSY], ids=["함께 끝난 자식", "하던 부탁이 남은 자식"])
def test_everything_is_cut_when_the_link_is_over(worker, big, home, child):
    """관제소 쪽 끝이 열려 있어도 짝이 끝나면 git 과 흐르던 것과 잠금이 함께 끝난다. 하던 부탁이 남은 자식도 창구를 다시 안 연다."""
    p = worker.peer(child)
    server, held = worker.server(), [pouring(big), silent(), silent("home", repo="edge", hold=True)]
    assert gits(big) and worker.server() == server
    p.kill()
    p.wait()
    wait(lambda: not gits(big) and not alive(server), 15)
    for s in held:
        ended(s)
    time.sleep(farside.AGAIN_MIN_SEC + 0.5)
    with pytest.raises(farside.Away):
        worker.server()
    assert alive(worker.kids[0]) == (child is BUSY) and (child is PARENT or not list((home / "run").glob("far.*.sock")))


def test_what_was_flowing_goes_on_under_a_living_link_until_the_link_ends(worker, big):
    """짝이 자식만 바꾸면 앞의 서버가 받던 것을 끝까지 보낸다. 그러다 짝이 끝나면 앞의 것도 새것도 끊는다."""
    p = worker.peer()
    old, first, held = worker.server(), pouring(big), silent()
    worker.more(p)
    p.stdin.write("앞 자식\n")
    p.stdin.flush()
    wait(lambda: not alive(worker.kids[0]))
    new, fresh = worker.server(), silent()
    assert new != old and rest(first) > BIG - (1 << 20)
    time.sleep(1.5)
    assert alive(old) and len(gits(big)) >= 2
    p.kill()
    p.wait()
    wait(lambda: not gits(big) and not alive(old) and not alive(new), 15)
    ended(held)
    ended(fresh)


@pytest.mark.parametrize("sig", [signal.SIGKILL, signal.SIGTERM])
def test_an_idle_server_goes_with_its_parent(worker, sig):
    p = worker.parent()
    pid = worker.server()
    p.send_signal(sig)
    p.wait(10)
    wait(lambda: not alive(pid))
    with pytest.raises(farside.Away):
        farside.ask("w1", "ping", {}, timeout=5)


def test_a_dead_server_comes_back_and_the_waiting_line_is_served(worker):
    worker.parent()
    pid = worker.server()
    os.kill(pid, signal.SIGKILL)
    assert worker.server() != pid                       # 그 사이의 물음은 줄에서 기다렸다


def test_the_name_belongs_to_the_newest_child_alive(worker, home):
    """지워진 이름도, 늦게 온 옛 자식이 덮은 이름도 산 자식 가운데 가장 늦게 뜬 것이 되찾는다. 그것이 죽으면 남은 산 자식이 놓는다."""
    def served():
        try:
            return worker.server()
        except farside.Away:
            return None
    run = home / "run"
    worker.parent()
    old = worker.server()
    [first] = run.glob("far.*.sock")
    second = worker.parent()
    new = worker.server()
    (run / "far.sock").unlink()
    wait(lambda: served() == new)
    os.link(first, run / "stolen")
    os.replace(run / "stolen", run / "far.sock")
    assert worker.server() == old
    wait(lambda: served() == new)
    second.kill()
    second.wait()
    wait(lambda: served() == old)
    assert list(run.glob("far.*.sock")) == [first]      # 끝난 자식의 것은 치웠다


def test_a_git_cut_by_its_time_limit_leaves_a_line(monkeypatch):
    monkeypatch.setattr(farside, "GIT_SEC", 0.1)
    ours, theirs = socket.socketpair()
    said = []
    with ours, theirs:
        p = subprocess.Popen(["sleep", "60"], start_new_session=True)
        assert farside._watch(p, ours, lambda: said.append("시한")) == 0 and said == ["시한"] and p.poll() is not None
        theirs.close()                                  # 부르는 쪽이 떠난 것은 적지 않는다
        p = subprocess.Popen(["sleep", "60"], start_new_session=True)
        monkeypatch.setattr(farside, "GIT_SEC", 30)
        assert farside._watch(p, ours, lambda: said.append("떠남")) == 0 and said == ["시한"]


def test_a_name_that_is_not_utf8_crosses_the_window():
    """EUC-KR 이름 같은 것은 파이썬에서 짝 없는 대리 문자다 — 머리에 실어 그대로 돌려받는다."""
    name = os.fsdecode(b"\xc7\xd1.txt")
    ours, theirs = socket.socketpair()
    with ours, theirs:
        farpipe.send_head(ours, {"file": name})
        assert farpipe.read_head(theirs, time.monotonic() + 5) == {"file": name}


def test_what_is_not_our_socket_is_left_alone(home):
    os.makedirs(home / "run")
    (home / "run" / "far.sock").write_text("x")
    assert "소켓이 아닌 것" in farside.keep(lambda line: None) and (home / "run" / "far.sock").read_text() == "x"


# ── 진짜 ssh ────────────────────────────────────────────────────────────────

SSHD = shutil.which("sshd") or "/usr/sbin/sshd"


@pytest.fixture
def real(monkeypatch):
    """이 PC 가 자신에게 놓는 진짜 다리 — 진짜 `sshd`(빈 포트), 진짜 짝, 진짜 부탁의 자식과 창구. 열쇠 줄은 시험이 정한다."""
    if not os.access(SSHD, os.X_OK):
        pytest.skip("sshd 가 없다")
    far = Far()
    ssh = os.path.join(far.d, "ssh")
    os.mkdir(ssh, 0o700)
    for k in ("host", "id"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", f"{ssh}/{k}"], check=True, stdin=subprocess.DEVNULL)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    opts = {"ListenAddress": f"127.0.0.1:{port}", "HostKey": f"{ssh}/host", "PidFile": "none", "UsePAM": "no", "StrictModes": "no",
            "AuthorizedKeysFile": f"{ssh}/keys", "PasswordAuthentication": "no", "KbdInteractiveAuthentication": "no"}
    with open(f"{ssh}/config", "w") as f:
        f.write(f"Host box\n  HostName 127.0.0.1\n  Port {port}\n  IdentityFile {ssh}/id\n  IdentitiesOnly yes\n  StrictHostKeyChecking no\n"
                f"  UserKnownHostsFile /dev/null\n  LogLevel ERROR\n")

    def line(*more):
        with open(f"{ssh}/id.pub") as pub, open(f"{ssh}/keys", "w") as f:           # sshd 는 계정의 홈을 준다 — 저쪽 것들에 임시 홈을 준다
            f.write(",".join([f'command="export HOME={far.pchome}; c=$SSH_ORIGINAL_COMMAND; unset SSH_ORIGINAL_COMMAND; eval \\"$c\\""', "restrict", "port-forwarding", 'permitlisten="127.0.0.1:1"', *more])
                    + " " + pub.read())
    line()
    far.line = line
    with open(f"{ssh}/pcagent.py", "w") as f:           # 다리가 끝난 줄 빨리 아는 짝
        f.write(f"import os, sys\nsys.path.insert(0, {WD!r})\nimport pcagent\npcagent.LINK_QUIET_S = 5\nsys.exit(pcagent.main(sys.argv, os.environ))\n")
    quick = f"import sys; sys.path.insert(0, {WD!r}); import pclink; pclink.PULSE_SEC, pclink.__file__ = 1, {ssh + '/pclink.py'!r}; sys.exit(pclink.main(sys.argv[1:]))"
    far.owner(far.home, True, 1)
    far.sshd = far.spawn([SSHD, "-D", "-e", "-f", "/dev/null", *(x for k, v in opts.items() for x in ("-o", f"{k}={v}"))], stderr=subprocess.DEVNULL)
    env = {**CLEAN, "HOME": far.pchome, "WATCHDOG_HOME": far.home, "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ""}
    monkeypatch.setenv("WATCHDOG_HOME", far.home)

    def link(fast=False):
        out = open(os.path.join(far.d, "link.out"), "w")
        far.link = far.spawn([sys.executable, *(["-c", quick] if fast else [os.path.join(WD, "pclink.py")]), "run", "--name", "w1", "--target", "box", "--ssh-config", f"{ssh}/config",
                              "--loopback", "--errand"], env=env, stderr=out)

    def row():
        try:
            return json.loads(open(os.path.join(far.home, "run", "link-w1.json"), encoding="utf-8").read())
        except (OSError, ValueError):
            return {}
    far.start, far.row = link, row
    yield far
    if getattr(far, "link", None):
        far.link.terminate()
        far.link.wait(15)
    far.close()


def test_a_key_line_with_permitopen_shuts_the_window_and_the_status_says_so(real):
    real.line('permitopen="127.0.0.1:1"')
    real.start()
    wait(lambda: "permitopen" in (real.row().get("far") or {}).get("why", ""), 40)
    assert real.row()["state"] == pclink.LINKED and real.row()["errand"]["up"]
    with pytest.raises(farside.Away, match="permitopen"):
        farside.ask("w1", "ping", {}, timeout=5)
    real.line()                                         # 사람이 줄을 고쳤다. sshd 는 새 이음부터 새 줄을 본다
    [ssh] = real.ends("ssh")
    os.kill(ssh, signal.SIGKILL)
    wait(lambda: (real.row().get("far") or {}).get("up"), 40)
    assert farside.ask("w1", "ping", {}, timeout=5)[1] == b""
    real.link.kill()                                    # 소켓 파일이 남는다 — 다음 ssh 가 그 자리에 다시 묶는다
    real.link.wait()
    assert os.path.lexists(farside.hub_sock("w1"))
    real.start()
    wait(lambda: real.row().get("pid") == real.link.pid and real.row()["far"]["up"], 40)


def test_what_the_real_link_runs_over_there_never_stands_in_the_real_home(real):
    real.start()
    wait(lambda: (real.row().get("far") or {}).get("up"), 40)
    assert home_of(farside.ask("w1", "ping", {}, timeout=5)[0]["pid"]) == real.pchome


def test_git_and_ping_over_the_real_link(real, tmp_path):
    from pathlib import Path
    home, repo = Path(real.home), tmp_path / "edge"
    repo.mkdir()
    init(repo)
    commit(repo, os.urandom(BIG), "big")
    registry(home, edge=repo)
    real.start()
    wait(lambda: (real.row().get("far") or {}).get("up"), 40)
    took, done, at = [], threading.Event(), time.monotonic()

    def pour():
        fetch(tmp_path, "+refs/heads/*:refs/pc/w1/heads/*")
        done.set()
    t = threading.Thread(target=pour)
    t.start()
    while not done.is_set() and t.is_alive():
        one = time.monotonic()
        farside.ask("w1", "ping", {}, timeout=5)
        took.append(time.monotonic() - one)
        done.wait(0.02)
    t.join()
    sec, at = time.monotonic() - at, time.monotonic()
    fetch(tmp_path, "+refs/heads/*:refs/pc/w1/heads/*")
    print(f"진짜 ssh: 200MB {sec:.1f}초, ping {len(took)}번 가장 느린 것 {max(took) * 1000:.0f}ms, 움직인 것 없는 받기 {time.monotonic() - at:.2f}초")
    assert done.is_set() and quick(took)
    s = pouring(repo)                                   # 부르는 쪽의 끊김을 sshd 가 작업자까지 옮긴다
    assert gits(repo)
    s.close()
    wait(lambda: not gits(repo))


def under(pid):
    """그 프로세스의 산 자손 → `{번호: 이름}`."""
    kids, out, new = {}, {}, [pid]
    for p in map(int, filter(str.isdigit, os.listdir("/proc"))):
        if (who := pcagent._who(p)) and alive(p):
            kids.setdefault(who[1], {})[p] = who[0]
    while new:
        got = kids.get(new.pop(), {})
        out.update(got)
        new += got
    return out


def test_a_hub_that_goes_silent_leaves_nothing_on_the_worker(real, tmp_path):
    """다리도 ssh 도 산 채 멎는다. 저쪽에서 아무 말도 안 오므로 `sshd` 는 모른다. 그 앞에서 부탁의 자식만 바뀐 때는 받던 것이 끝까지 간다."""
    from pathlib import Path
    repo = tmp_path / "edge"
    repo.mkdir()
    init(repo)
    commit(repo, os.urandom(BIG), "big")
    registry(Path(real.home), edge=repo)
    real.start(fast=True)
    wait(lambda: (real.row().get("far") or {}).get("up"), 40)
    old, first, held = farside.ask("w1", "ping", {}, timeout=5)[0]["pid"], pouring(repo), silent()
    [child] = [p for p in under(real.sshd.pid) if b"errand.py" in open(f"/proc/{p}/cmdline", "rb").read()]
    os.kill(child, signal.SIGKILL)

    def served():
        with contextlib.suppress(farside.Trouble):
            return farside.ask("w1", "ping", {}, timeout=5)[0]["pid"]
    new = wait(lambda: (pid := served()) and pid != old and pid)
    assert rest(first) > BIG - (1 << 20) and gits(repo)
    fresh, was = silent(), under(real.sshd.pid)
    assert list(was.values()).count("sshd-session") >= 2 and alive(old)
    stopped = [real.link.pid, *real.ends("ssh"), *real.ends("ssh", window=True)]
    assert len(stopped) == 3
    try:
        for p in stopped:
            os.kill(p, signal.SIGSTOP)
        wait(lambda: not gits(repo) and not any(map(alive, [*was, old, new])), 15)
    finally:
        for p in stopped:
            os.kill(p, signal.SIGCONT)
    ended(held)
    ended(fresh)
    wait(lambda: served() not in (None, old, new), 20)  # 돌아온 관제소는 다시 잇는다
