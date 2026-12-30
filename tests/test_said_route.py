"""#20836 — 처리를 남기는 길: `POST /issues/<id>/said` 와 `bin/issue-said`. 사람 글은 지어낸 글이다."""
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import pytest

import console
import said
import tracker
from helpers import LiveConsole, capture_notes, new_issue

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "tok-20836"
MID = "c0000abcd"


@pytest.fixture
def iid(conn, monkeypatch):
    capture_notes(monkeypatch)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    tracker.setting_set(conn, said.SINCE, "2000-01-01T00:00:00")
    iid = new_issue(conn, "재는 이슈")
    tracker.add_session_chat(conn, iid, "0f0f0f0f-1111-4222-8333-444444444444", MID, "socket", "게이트도 고쳐 줘", ())
    return iid


def _post(lc, path, data, headers=()):
    req = urllib.request.Request(lc.base + path, data=urllib.parse.urlencode(data).encode(), method="POST", headers=dict(headers))
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.headers.get_content_type(), r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get_content_type(), e.read().decode("utf-8")


def test_route(conn, iid):
    form = {"token": TOKEN, "mid": MID, "act": "그대로", "line": "고쳤다"}
    head = {"X-Watchdog-Src": "cli:issue-said", "X-Watchdog-Session": "0a1b2c3d"}
    with LiveConsole() as lc:
        assert _post(lc, f"/issues/{iid}/said", {**form, "token": "틀림"}, head)[0] == 403
        assert _post(lc, f"/issues/{iid}/said/", form, head)[0] == 404
        assert said.marks(conn, iid) == []
        assert _post(lc, f"/issues/{iid}/said", form, head) == (200, "text/plain", "남겼다: 그대로")
        code, ctype, body = _post(lc, f"/issues/{iid}/said", {**form, "mid": "c0badbad0"}, head)
        assert (code, ctype) == (404, "text/plain") and MID in body
    (m,) = said.marks(conn, iid)
    assert (m["act"], m["line"], m["sid"]) == ("그대로", "고쳤다", "0a1b2c3d")


def _cli(base, *args):
    env = {**os.environ, "WATCHDOG_TOKEN": TOKEN, "WATCHDOG_OPS": base}
    return subprocess.run([sys.executable, os.path.join(WD, "bin", "issue-said"), *map(str, args)], env=env, capture_output=True,
                          text=True, timeout=60)


def test_command_end_to_end(conn, iid):
    other = new_issue(conn, "옆 이슈")
    with LiveConsole() as lc:
        r = _cli(lc.base, iid, MID, "그대로", f"#{other} 가 고친다")
        assert r.returncode == 1 and f"--to {other}" in r.stderr and said.marks(conn, iid) == []
        r = _cli(lc.base, iid, MID, "넘김", "게이트", "--to", other, "--why", "그쪽이 이미 고친다")
        assert r.returncode == 0 and f"게이트는 #{other}" in r.stdout, r.stderr
    (m,) = said.marks(conn, iid)
    assert (m["act"], m["to_issue"], m["why"]) == ("넘김", other, "그쪽이 이미 고친다")


@pytest.fixture(scope="module")
def cli():
    loader = importlib.machinery.SourceFileLoader("issue_said_cli", os.path.join(WD, "bin", "issue-said"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("argv,want", [
    (["20816", "dec-7", "넘김", "게이트", "--to", "2684", "--why", "그쪽 일"],
     {"mid": "dec-7", "act": "넘김", "what": "게이트", "to": "2684", "why": "그쪽 일"}),
    (["#20816", "20816.4", "미룸", "- 화면", "--now", "다음 판에", "--why", "크다"],
     {"mid": "20816.4", "act": "미룸", "what": "- 화면", "now": "다음 판에", "why": "크다"}),
    (["20816", MID, "그대로", "고쳤다", "--for", "20816.4", "--not-moved"],
     {"mid": MID, "act": "그대로", "line": "고쳤다", "for": "20816.4", "not_moved": "1"}),
    (["20816", MID, "요청아님"], {"mid": MID, "act": "요청아님"}),
])
def test_command_form(cli, argv, want):
    assert cli.parse_args(argv) == (20816, want)


@pytest.mark.parametrize("argv", [
    [], ["20816", MID], ["가", MID, "요청아님"], ["20816", MID, "몰라"], ["20816", MID, "그대로"], ["20816", MID, "그대로", "두", "덩이"],
    ["20816", MID, "요청아님", "글"], ["20816", MID, "그대로", "고쳤다", "--to", "7"], ["20816", MID, "넘김", "게이트", "--now", "지금"],
    ["20816", MID, "미룸", "화면", "--why"], ["20816", MID, "그대로", "고쳤다", "--x"],
])
def test_command_refuses_locally(cli, argv):
    assert isinstance(cli.parse_args(argv), str)
