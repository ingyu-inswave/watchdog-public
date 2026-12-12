"""gbgit.run — git 실행기(환경·시간 제한·오류 번역)."""
import os
import subprocess
import sys
import time

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))     # plugins/gitbench
sys.path.insert(0, _HERE)

import gbgit  # noqa: E402
from gbfixture import ArgvLog, git, scene, world  # noqa: E402,F401
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)


@pytest.fixture(autouse=True)
def _reset_hook():
    yield
    gbgit.set_hook(None)


def _capture():
    seen = []
    gbgit.set_hook(lambda argv, env: seen.append((list(argv), dict(env))))
    return seen


def test_env_read_vs_write(world, monkeypatch):
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "1")          # 쓰기는 이것을 지운다
    seen = _capture()
    gbgit.run(str(world.clone), ["status", "--porcelain"])
    gbgit.run(str(world.clone), ["status", "--porcelain"], write=True)
    (argv_r, env_r), (argv_w, env_w) = seen
    assert argv_r[:3] == ["git", "-C", str(world.clone)] and argv_r[3] == "status"
    assert env_r["GIT_OPTIONAL_LOCKS"] == "0"
    assert "GIT_OPTIONAL_LOCKS" not in env_w
    for env in (env_r, env_w):
        assert env["GIT_TERMINAL_PROMPT"] == "0"
        assert env["LC_ALL"] == "C"
        assert env["GIT_EDITOR"] == "true"
        assert env["GIT_MERGE_AUTOEDIT"] == "no"
        assert env["GIT_PAGER"] == "cat"


def test_env_strips_inherited_git_location(world, monkeypatch):
    """훅 안에서 불려 `GIT_DIR` 등을 물려받아도 `-C` 자리가 덮이지 않는다."""
    for k in gbgit._GIT_LOCATION_ENV:
        monkeypatch.setenv(k, "/nonexistent")
    for write in (False, True):
        env = gbgit._env(write, None)
        assert not [k for k in gbgit._GIT_LOCATION_ENV if k in env]
    assert gbgit.run(world.clone, ["rev-parse", "--is-inside-work-tree"]).out.strip() == "true"


def test_env_extra_applies(world):
    seen = _capture()
    gbgit.run(str(world.clone), ["status"], env_extra={"GIT_REFLOG_ACTION": "x"})
    assert seen[0][1]["GIT_REFLOG_ACTION"] == "x"


def test_net_env_batchmode_only_when_unset(world, monkeypatch):
    for k in ("GIT_SSH_COMMAND", "GIT_SSH"):
        monkeypatch.delenv(k, raising=False)
    # 1) 아무것도 없으면 BatchMode
    seen = _capture()
    gbgit.run(str(world.clone), ["ls-remote", "--heads", "--end-of-options", "origin"], net=True, write=True)
    assert seen[-1][1]["GIT_SSH_COMMAND"] == "ssh -o BatchMode=yes"
    # 2) GIT_SSH_COMMAND 가 있으면 그대로(우리가 덮지 않는다)
    monkeypatch.setenv("GIT_SSH_COMMAND", "mine")
    gbgit.run(str(world.clone), ["ls-remote", "--heads", "--end-of-options", "origin"], net=True, write=True)
    assert seen[-1][1]["GIT_SSH_COMMAND"] == "mine"
    monkeypatch.delenv("GIT_SSH_COMMAND")
    # 2b) GIT_SSH 도 마찬가지
    monkeypatch.setenv("GIT_SSH", "/bin/true")
    gbgit.run(str(world.clone), ["status"], net=True)
    assert "GIT_SSH_COMMAND" not in seen[-1][1]
    monkeypatch.delenv("GIT_SSH")
    # 3) core.sshCommand 가 있으면 안 붙인다
    git(world.env, world.clone, "config", "core.sshCommand", "ssh -v")
    gbgit.run(str(world.clone), ["status"], net=True)
    assert "GIT_SSH_COMMAND" not in seen[-1][1]
    # 4) net=False 면 늘 안 붙인다
    git(world.env, world.clone, "config", "--unset", "core.sshCommand")
    gbgit.run(str(world.clone), ["status"])
    assert "GIT_SSH_COMMAND" not in seen[-1][1]


class _FakePopen:
    """`subprocess.Popen` 대역 — 첫 `communicate(timeout=)` 가 시간 초과, 거둘 때 받은 출력을 낸다."""
    pid = 424242
    returncode = -9

    def __init__(self, argv, **kw):
        self.kw = kw
        self.n = 0

    def communicate(self, timeout=None):
        self.n += 1
        if self.n == 1:
            raise subprocess.TimeoutExpired("git", timeout)
        return b"partial", b""


def test_timeout_is_504(world, monkeypatch):
    killed = []
    monkeypatch.setenv("GIT_SSH_COMMAND", "mine")      # BatchMode 탐침(config 호출)을 건너뛰게
    monkeypatch.setattr(gbgit.subprocess, "Popen", _FakePopen)
    monkeypatch.setattr(gbgit.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    with pytest.raises(gbgit.GitError) as ei:
        gbgit.run(str(world.clone), ["fetch", "--all"], net=True, timeout=gbgit.NET_T)
    assert ei.value.status == 504 and ei.value.msg == "git 시간 초과: fetch"
    assert ei.value.extra["output"] == "partial"
    assert killed == [(_FakePopen.pid, gbgit.signal.SIGKILL)]


def test_oserror_is_500(world, monkeypatch):
    def boom(*a, **kw):
        raise FileNotFoundError("git")
    monkeypatch.setattr(gbgit.subprocess, "Popen", boom)
    with pytest.raises(gbgit.GitError) as ei:
        gbgit.run(str(world.clone), ["status"])
    assert ei.value.status == 500 and ei.value.msg.startswith("git 실행 실패:")


def test_bad_exit_is_500_with_output(world):
    with pytest.raises(gbgit.GitError) as ei:
        gbgit.run(str(world.clone), ["rev-parse", "--verify", "nope"])
    assert ei.value.status == 500
    assert ei.value.msg.startswith("git rev-parse 실패:")
    assert "output" in ei.value.extra


def test_ok_codes_and_none(world):
    r = gbgit.run(str(world.clone), ["rev-parse", "--verify", "--quiet", "nope"], ok=(0, 1))
    assert r.rc == 1
    r = gbgit.run(str(world.clone), ["rev-parse", "--verify", "nope"], ok=None)
    assert r.rc != 0 and r.err
    r = gbgit.run(str(world.clone), ["rev-parse", "--abbrev-ref", "HEAD"])
    assert (r.rc, r.out.strip()) == (0, "main")


def test_error_message_truncates_to_2000(world, monkeypatch):
    class P:
        returncode, pid = 1, 424242

        def __init__(self, *a, **kw):
            pass

        def communicate(self, timeout=None):
            return b"", ("x" * 5000).encode()
    monkeypatch.setattr(gbgit.subprocess, "Popen", P)
    with pytest.raises(gbgit.GitError) as ei:
        gbgit.run(str(world.clone), ["status"])
    assert ei.value.msg == "git status 실패: " + "x" * 2000


def test_default_timeouts():
    assert (gbgit.READ_T, gbgit.MERGE_T, gbgit.NET_T) == (60, 120, 180)


def test_hook_passes_argv_before_exec_and_can_interpose(world):
    order = []
    gbgit.set_hook(lambda argv, env: order.append(argv[3]))
    gbgit.run(str(world.clone), ["status"])
    assert order == ["status"]


def _gone(pid: int) -> bool:
    """프로세스가 없거나 거둘 일만 남은 좀비면 참."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] == "Z"
    except (FileNotFoundError, ProcessLookupError):
        return True


def test_timeout_kills_process_group(world, tmp_path):
    # 시간 초과면 git 만이 아니라 그 아래 자식(ssh 같은)까지 프로세스 묶음째 죽인다
    pidfile = tmp_path / "child.pid"
    with pytest.raises(gbgit.GitError) as ei:
        gbgit.run(str(world.clone),
                  ["-c", "alias.slp=!sh -c 'sleep 30 & echo $! > " + str(pidfile) + "; wait'", "slp"],
                  timeout=2)
    assert ei.value.status == 504
    deadline = time.monotonic() + 5                # 붐비는 날에도 pid 가 적힐 때까지(상한 있음)
    while not (pidfile.exists() and pidfile.read_text().strip()):
        assert time.monotonic() < deadline, "자식 pid 가 적히지 않음"
        time.sleep(0.02)
    pid = int(pidfile.read_text().strip())
    deadline = time.monotonic() + 2
    while not _gone(pid):
        assert time.monotonic() < deadline, f"자식 {pid} 이 살아 있음"
        time.sleep(0.02)


def test_timeout_reap_does_not_hang_on_escaped_descendant(world, monkeypatch):
    # 묶음 밖(setsid)으로 나간 후손이 파이프를 쥐어 거두기가 또 시간을 넘겨도 504 로 끝난다
    calls = []

    class Escaped(_FakePopen):
        stdout = stderr = None

        def __init__(self, argv, **kw):
            self.stdout, self.stderr = open(os.devnull, "rb"), open(os.devnull, "rb")

        def communicate(self, timeout=None):
            calls.append(timeout)
            raise subprocess.TimeoutExpired("git", timeout, output=b"part", stderr=b"")

        def wait(self, timeout=None):
            return -9

    monkeypatch.setattr(gbgit.subprocess, "Popen", Escaped)
    monkeypatch.setattr(gbgit.os, "killpg", lambda pid, sig: None)
    with pytest.raises(gbgit.GitError) as ei:
        gbgit.run(str(world.clone), ["status"], timeout=1)
    assert ei.value.status == 504 and ei.value.extra["output"] == "part"
    assert calls == [1, 5]


def test_scene_shape_and_argvlog(scene):
    # 판 2 시험들이 기대는 고정물 모양과 실행 기록 단언
    g = lambda *a: git(scene.env, scene.work, *a)  # noqa: E731
    assert g("for-each-ref", "--format=%(refname:short) %(upstream:short)", "refs/heads").split("\n") == [
        "conflict origin/conflict", "feature origin/feature", "main origin/main", "side origin/side",
        "wtbranch"]
    assert g("for-each-ref", "--sort=-creatordate", "--format=%(refname:short)", "refs/tags").split("\n") == [
        "v1", "v0"]
    assert g("log", "--format=%s", "refs/heads/feature").split("\n") == [
        "feature two", "feature one", "third rename", "second change", "init"]
    assert (scene.wt / ".git").is_file() and git(scene.env, scene.wt, "branch", "--show-current") == "wtbranch"
    assert (scene.work / "f.txt").read_text() == "a\nB-main\nc\n"
    log = ArgvLog.start()
    gbgit.run(str(scene.work), ["status"])
    gbgit.run(str(scene.work), ["merge", "--abort"], ok=None)
    gbgit.run(str(scene.work), ["-c", "x.y=1", "merge", "--no-autostash", "--ff-only", "HEAD"], ok=None)
    gbgit.run(str(scene.work), ["merge-base", "HEAD", "HEAD"])
    gbgit.run(str(scene.work), ["fetch", "--all", "--no-prune"], net=True, timeout=gbgit.NET_T)
    assert ["config", "--get", "core.sshCommand"] in [a[3:] for a in log]
    assert ArgvLog.merges(log) == [log[2]]
    ArgvLog.assert_no_force(log)
    ArgvLog.assert_no_update_ref(log)
    for bad in (["git", "-C", "p", "push", "--force"], ["git", "-C", "p", "push", "origin", "+refs/heads/x"],
                ["git", "-C", "p", "branch", "-D", "x"]):
        with pytest.raises(AssertionError):
            ArgvLog.assert_no_force([bad])
    with pytest.raises(AssertionError):
        ArgvLog.assert_no_update_ref([["git", "-C", "p", "update-ref", "refs/heads/x", "HEAD"]])
