"""askgit_mcp — 읽기 전용 git MCP 서버(이슈 #20494 판 3). 서브프로세스로 띄워 JSON-RPC 를 한 줄씩 보낸다."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRV = Path(__file__).resolve().parent.parent / "askgit_mcp.py"
OUT_MARK = "/tmp/askgit_mcp_test_out"


def _git(repo, *a):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@x"}
    subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, env=env)


class Srv:
    def __init__(self, repo):
        self.p = subprocess.Popen([sys.executable, str(SRV), str(repo)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.n = 0

    def send(self, method, params=None, notify=False):
        m = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            self.n += 1
            m["id"] = self.n
        self.p.stdin.write(json.dumps(m) + "\n")
        self.p.stdin.flush()

    def call(self, method, params=None):
        self.send(method, params)
        return json.loads(self.p.stdout.readline())["result"]

    def tool(self, name, **args):
        return self.call("tools/call", {"name": name, "arguments": args})


@pytest.fixture
def srv(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.txt").write_text("one\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-qm", "첫째")
    (repo / "a.txt").write_text("one\ntwo\n")
    _git(repo, "commit", "-qam", "둘째")
    s = Srv(repo)
    s.call("initialize", {"protocolVersion": "2024-11-05"})
    yield s
    s.p.stdin.close()
    s.p.wait(5)


def text(r):
    return r["content"][0]["text"]


def test_lists_two_tools(srv):
    assert [t["name"] for t in srv.call("tools/list")["tools"]] == ["git_log", "git_show"]


def test_option_like_ref_is_refused(srv):
    for ref in ("--output=" + OUT_MARK, "-p", "HEAD:../x", "a b"):
        r = srv.tool("git_log", ref=ref)
        assert r["isError"], ref
    assert not os.path.exists(OUT_MARK)


def test_option_like_path_is_refused(srv):
    assert srv.tool("git_show", ref="HEAD", path="--output=" + OUT_MARK)["isError"]
    assert not os.path.exists(OUT_MARK)


def test_path_outside_is_refused_by_git(srv):
    assert "outside repository" in text(srv.tool("git_show", ref="HEAD", path="../x"))


def test_log_reads_history(srv):
    assert "둘째" in text(srv.tool("git_log"))


def test_show_reads_commit(srv):
    assert "+two" in text(srv.tool("git_show", ref="HEAD", path="a.txt"))


def test_unknown_tool_is_error(srv):
    assert srv.tool("git_push")["isError"]


def test_output_is_capped(tmp_path):
    repo = tmp_path / "big"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "b.txt").write_text("x" * 100 + "\n" * 0 + ("y" * 99 + "\n") * 1000)
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-qm", "큰")
    s = Srv(repo)
    try:
        s.call("initialize", {"protocolVersion": "2024-11-05"})
        t = text(s.tool("git_show", ref="HEAD"))
        assert t.endswith("… 잘림")
        assert len(t) < 40100
    finally:
        s.p.stdin.close()
        s.p.wait(5)


def test_notification_gets_no_reply(srv):
    srv.send("notifications/initialized", notify=True)
    assert "둘째" in text(srv.tool("git_log"))  # 다음 응답이 알림 몫이 아니라 이 호출 몫
