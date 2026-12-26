"""작업자 화면 무대의 조종 문과 `tests/live/on-stage`(이슈 #20676 판 5) — 가상 PC 없이 잴 수 있는 것."""
import http.client
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import threading
import time

import pytest

LIVE = pathlib.Path(__file__).resolve().parent / "live"
ON_STAGE = str(LIVE / "on-stage")
if not (LIVE / "repo_screens_stage.py").exists():       # 발행 트리는 tests/live 를 싣지 않는다
    pytest.skip("tests/live/repo_screens_stage.py 없음(발행 트리)", allow_module_level=True)


@pytest.fixture(scope="module")
def harness():
    spec = importlib.util.spec_from_file_location("repo_screens_stage", LIVE / "repo_screens_stage.py")
    mod = importlib.util.module_from_spec(spec)
    path = list(sys.path)
    spec.loader.exec_module(mod)
    sys.path[:] = path
    return mod


class Fake:
    def __init__(self, mod):
        self.mod, self.asked = mod, []

    def shell(self, n, argv, cwd):
        self.asked.append((n, argv, cwd))
        return self.mod.bounded(self.mod.command(argv))

    def listing(self):
        return self.mod.listing("http://127.0.0.1:1", [("tower", "켜짐"), ("w1", "끊김")], [])

    def ask_ctl(self, path):
        self.asked.append(path)


@pytest.fixture
def stage(harness, tmp_path):
    fake = Fake(harness)
    ctl = harness.serve(fake, threading.Event())
    (tmp_path / "scene.json").write_text(json.dumps({"ctl": ctl}))
    fake.ctl, fake.dir = ctl, str(tmp_path)
    return fake


def on_stage(*args):
    return subprocess.run([ON_STAGE, *args], capture_output=True, text=True, timeout=60)


def post(ctl, head, body=b'{"argv": ["true"]}', path="/sh/w1"):
    c = http.client.HTTPConnection(ctl.removeprefix("http://"), timeout=10)
    try:
        c.request("POST", path, body, head)
        return c.getresponse().status
    finally:
        c.close()


def test_the_command_runs_and_its_output_and_code_come_back(stage):
    got = on_stage(stage.dir, "w1", "--cwd", "/srv/x", "--", "sh", "-c", "echo 안녕; echo 탈 >&2; exit 7")
    assert (got.returncode, got.stdout) == (7, "안녕\n탈\n")
    assert stage.asked == [("w1", ["sh", "-c", "echo 안녕; echo 탈 >&2; exit 7"], "/srv/x")]


def test_one_word_with_blanks_is_a_shell_line(harness):
    assert harness.command(["cd /srv && ls"]) == ["bash", "-c", "cd /srv && ls"]
    assert harness.command(["ls", "a b"]) == ["ls", "a b"]


def test_cut_back_lose_and_list_call_the_words(stage):
    assert on_stage(stage.dir, "cut", "w2").returncode == 0
    assert on_stage(stage.dir, "lose", "w1").returncode == 0
    assert stage.asked == ["/cut/w2", "/lose/w1"]
    got = on_stage(stage.dir, "list")
    assert got.returncode == 0 and "w1     작업자 PC  끊김" in got.stdout and "tower  관제소 PC  켜짐" in got.stdout


@pytest.mark.parametrize("args", [("cut", "tower"), ("w9", "--", "ls"), ("w1",), ("w1", "ls"), ("w1", "--cwd", "--", "ls")])
def test_a_wrong_use_asks_nothing(stage, args):
    assert on_stage(stage.dir, *args).returncode == 2
    assert stage.asked == []


def test_no_stage_is_not_a_command_result(tmp_path):
    got = on_stage(str(tmp_path), "w1", "--", "true")
    assert got.returncode == 125 and "선 무대가 없다" in got.stderr


def test_help_says_how_to_register_a_merge():
    got = on_stage("--help")
    assert got.returncode == 0 and "-- merge-request <번호> <브랜치> --green" in got.stdout


def test_a_web_page_cannot_run_a_command(stage):
    good = {"X-Stage": "1"}
    assert post(stage.ctl, {}) == 403
    assert post(stage.ctl, {**good, "Host": "attacker.example"}) == 403
    assert stage.asked == []
    assert post(stage.ctl, good, path="/sh/w9") == 404
    assert post(stage.ctl, good, body=b'{"argv": "ls"}') == 400
    assert stage.asked == []
    assert post(stage.ctl, good) == 200


def test_output_is_capped(harness):
    got = harness.bounded(["sh", "-c", "head -c 5000 /dev/zero"], limit=1000)
    assert (got["rc"], len(got["out"]), got["cut"], got["late"]) == (0, 1000, True, False)


def test_a_command_over_time_is_killed(harness):
    t = time.monotonic()
    got = harness.bounded(["sh", "-c", "echo 시작; exec sleep 30"], sec=1)
    assert (got["rc"], got["late"], got["out"]) == (124, True, "시작\n") and time.monotonic() - t < 10


def test_a_child_left_behind_is_not_waited_for(harness, tmp_path):
    pid = tmp_path / "pid"
    t = time.monotonic()
    got = harness.bounded(["sh", "-c", f"sleep 30 & echo $! > {pid}; echo 끝"], sec=20)
    try:
        assert (got["rc"], got["out"], got["late"]) == (0, "끝\n", False) and time.monotonic() - t < 10
    finally:
        os.kill(int(pid.read_text()), 9)


def test_the_session_of_that_worktree_is_the_one(harness):
    where = {"near": {"pc": "w1", "wt": "/srv/p/.claude/worktrees/i2-sort"}, "here": {"pc": "tower", "wt": "/srv/p/.claude/worktrees/i1-empty"}}
    first = {"near": {"sid": "abcdefgh-1", "bg": "abcdefgh"}}
    assert harness.session_env(where, first, "w1", "/srv/p/.claude/worktrees/i2-sort/src")["CLAUDE_CODE_SESSION_ID"] == "abcdefgh-1"
    assert harness.session_env(where, first, "w2", "/srv/p/.claude/worktrees/i2-sort") == {}
    assert harness.session_env(where, first, "w1", "/srv/p/.claude/worktrees/i2-sorted") == {}
    assert harness.session_env(where, first, "tower", "/srv/p/.claude/worktrees/i1-empty") == {}


def test_product_commands_are_found_by_name(harness):
    assert harness.shell_env("tower", {})["PATH"].split(":")[0] == harness.vpc.CODE + "/bin"
    assert harness.shell_env("w1", {})["PATH"].split(":")[0] == harness.repos.BIN


def test_the_list_names_worktrees(harness):
    home = harness.HOME
    text = harness.listing("u", [], [(3, "제목", "w1", home + "/git/proj/.claude/worktrees/i3-x", "i3-x", False), (4, "손", "", "", "", False)])
    assert "#3 제목" in text and "PC w1  브랜치 i3-x  워크트리 ~/git/proj/.claude/worktrees/i3-x (지워짐)" in text and text.endswith("#4 손\n")
