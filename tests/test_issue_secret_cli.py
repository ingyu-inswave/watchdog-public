"""`bin/issue-secret` — 세션이 비밀값 하나를 청한다(이슈 #20726). 진짜 콘솔에 자식 프로세스로 붙는다."""
import os
import subprocess
import sys

import pytest

import batch
import console
import secretask
import tracker
from helpers import LiveConsole

CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue-secret")


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(batch, "push_new_decision", lambda *a, **kw: None)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


def _run(base, *args, token="tok"):
    env = dict(os.environ, WATCHDOG_TOKEN=token, WATCHDOG_OPS=base, no_proxy="127.0.0.1")
    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, env=env, timeout=30)


def _issue(**kw):
    conn = tracker.connect()
    try:
        return tracker.create(conn, "비밀값 시험", size="S", **kw)
    finally:
        conn.close()


def test_asks_and_tells_how_to_use():
    iid = _issue()
    with LiveConsole() as c:
        r = _run(c.base, str(iid), "DB_PASSWORD", "--why", "시험 DB 접속")
        again = _run(c.base, f"#{iid}", "DB_PASSWORD", "--why", "시험 DB 접속")
    assert r.returncode == 0, r.stderr
    first, second = r.stdout.splitlines()
    assert first.startswith(f"asked #{iid}.1 — ") and "/secret/" in first
    assert f"secret-run {iid} DB_PASSWORD -- <명령>" in second and f"issue-wait-decision {iid}" in second
    assert again.returncode == 0 and f"asked #{iid}.1 — 이미 청한" in again.stdout, again.stdout + again.stderr


def test_refusals_exit_non_zero():
    done = _issue(state="done")
    iid = _issue()
    with LiveConsole() as c:
        closed = _run(c.base, str(done), "DB_PASSWORD", "--why", "시험")
        bad = _run(c.base, str(iid), "FAKE-typed-value", "--why", "시험")
        forbidden = _run(c.base, str(iid), "DB_PASSWORD", "--why", "시험", token="wrong")
    assert closed.returncode == 1 and "닫힌 이슈" in closed.stderr and not closed.stdout
    assert bad.returncode == 1 and "이름은" in bad.stderr and "FAKE" not in bad.stderr + bad.stdout
    assert forbidden.returncode == 1 and "403" in forbidden.stderr


@pytest.mark.parametrize("args", [
    [], ["1"], ["1", "A"], ["1", "A", "--why"], ["x", "A", "--why", "w"], ["1", "A", "B", "--why", "w"],
    ["1", "A", "--why", "w", "--FAKE-opt"]])
def test_usage_errors_send_nothing(args):
    r = _run("http://127.0.0.1:1", *args)
    assert r.returncode == 2 and "usage: issue-secret" in r.stderr and "FAKE" not in r.stderr, r.stderr


def test_a_value_that_is_in_is_kept_until_again(monkeypatch):
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **kw: ("", ""))
    iid = _issue()
    with LiveConsole() as c:
        _run(c.base, str(iid), "DB_PASSWORD", "--why", "시험")
        conn = tracker.connect()
        tracker.set_src("web", "POST /secret")
        try:
            (card,) = tracker.decisions(conn, iid)
            assert secretask.fill(conn, card["id"], "FAKE-pw-1234") == (200, "")
        finally:
            tracker.clear_src()
            conn.close()
        kept = _run(c.base, str(iid), "DB_PASSWORD", "--why", "시험")
        again = _run(c.base, str(iid), "DB_PASSWORD", "--again", "--why", "시험")
    assert kept.returncode == 0 and f"asked #{iid}.1 — 이미 값이 들어 있다" in kept.stdout, kept.stdout + kept.stderr
    assert f"secret-run {iid} DB_PASSWORD -- <명령>" in kept.stdout and "issue-wait-decision" not in kept.stdout
    assert again.returncode == 0 and f"asked #{iid}.2 — " in again.stdout and "issue-wait-decision" in again.stdout


def test_help():
    r = _run("http://127.0.0.1:1", "--help")
    assert r.returncode == 0 and "secret-run" in r.stdout
    assert [ln for ln in r.stdout.splitlines() if "--again" in ln and "다시 청한다" in ln]
