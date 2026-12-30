"""#20794 Task 4 — 뒤집기(콘솔)와 아침 발사(배치)가 같은 이슈에서 겹칠 때. 두 쪽은 다른 프로세스라 시험도 진짜 자식 프로세스로 겹친다."""
import multiprocessing
import os
import signal
import threading
import time

import pytest

import decisions
import disposition
import issues
import settle
import settleflip
import tracker
from helpers import new_issue
from test_settle_digest import LAUNCH, _clock, _evening, _line, _logs, _made, _t, _tags, launches  # noqa: F401 — 픽스처 둘

CTX = multiprocessing.get_context("fork")


@pytest.fixture
def child():
    """자식 프로세스를 띄운다 — 시험이 끝나면 남기지 않는다."""
    got = []

    def start(fn, *a):
        p = CTX.Process(target=fn, args=a, daemon=True)
        p.start()
        got.append(p)
        return p
    yield start
    for p in got:
        if p.is_alive():
            p.kill()
        p.join(10)


def _press(did, opt, out):
    c = tracker.connect()
    tracker.set_src("web", "POST /decisions/1/flip")
    try:
        out.append(settle.flip(c, did, opt=opt))
    finally:
        tracker.clear_src()
        c.close()


def _morning(monkeypatch, line, session):
    """아침 작업의 몸 — 띄우는 도중 `inside` 를 알리고 `go` 를 기다린다. 자식 프로세스에서 돈다."""
    inside, go = CTX.Event(), CTX.Event()

    def stub(c, iid, last, **kw):
        inside.set()
        go.wait(30)
        if session:
            tracker.update(c, iid, state="doing")
            tracker.add_session(c, iid, f"i{iid}x1", bg_id="beef0001")
        return line
    monkeypatch.setattr(issues, "_auto_launch", stub)
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})

    def job():
        c = tracker.connect()
        disposition.run_release(c, _t(days=1))
        c.close()
    return job, inside, go


@pytest.mark.parametrize("opt", [1, 3])
def test_flip_during_a_launch_waits_and_sees_the_session(conn, origin_bound, monkeypatch, child, opt):
    """띄우는 사이 「등록만」·「기록만」으로 뒤집었다 — 기다렸다가, 안 띄운다거나 닫았다고 하지 않고 이미 돈다고 말한다."""
    did, new = _made(conn, origin_bound)
    _evening(conn)
    job, inside, go = _morning(monkeypatch, "launched · beef0001 (시험)", True)
    p, out = child(job), []
    assert inside.wait(30)
    t = threading.Thread(target=_press, args=(did, opt, out))
    t.start()
    t.join(0.5)
    assert t.is_alive() and out == []
    go.set()
    t.join(30)
    p.join(30)
    assert p.exitcode == 0 and out[0]["state"] == "failed" and "돌고 있" in out[0]["text"]
    assert tracker.get(conn, new)["state"] == "doing"


def test_flip_during_a_failing_launch_is_not_undone(conn, origin_bound, monkeypatch, child):
    """띄우는 사이 「등록만」으로 뒤집었고 발사가 졌다 — 다음 날 아침에 다시 안 뜬다."""
    did, new = _made(conn, origin_bound)
    _evening(conn)
    job, inside, go = _morning(monkeypatch, "launch-failed: rc=1 x", False)
    p, out = child(job), []
    assert inside.wait(30)
    t = threading.Thread(target=_press, args=(did, 1, out))
    t.start()
    t.join(0.3)
    go.set()
    t.join(30)
    p.join(30)
    assert p.exitcode == 0 and out[0]["state"] == "issue" and LAUNCH not in _tags(conn, new)
    assert disposition._marked(conn) == []


def test_flip_that_came_first_is_seen_by_the_launch(conn, origin_bound, launches, monkeypatch, child):  # noqa: F811
    """사람이 먼저 눌렀으면 발사가 기다렸다 다시 읽고 안 띄운다."""
    did, new = _made(conn, origin_bound)
    _evening(conn)
    inside, real = CTX.Event(), settleflip._Run.go

    def slow(self):
        inside.set()
        time.sleep(0.7)
        return real(self)
    monkeypatch.setattr(settleflip._Run, "go", slow)
    p = child(_press, did, 1, [])
    assert inside.wait(30)
    assert disposition.run_release(conn, _t(days=1))[0]
    p.join(30)
    assert p.exitcode == 0 and launches.calls == [] and LAUNCH not in _tags(conn, new)


def _holder(iid):
    """`iid` 의 잠금을 쥔 채 멈춘 프로세스의 몸."""
    inside = CTX.Event()

    def body():
        with settleflip.hold(iid):
            inside.set()
            time.sleep(60)
    return body, inside


def test_stuck_launch_answers_instead_of_hanging(conn, origin_bound, launches, monkeypatch, child):  # noqa: F811
    """끝나지 않는 발사 — 한도까지만 기다리고 못 바꿨다고 말한다. 다른 이슈는 안 기다리고, 쥔 프로세스가 죽으면 풀린다."""
    did, new = _made(conn, origin_bound)
    other, _n = _made(conn, origin_bound, title="다른 발견")
    body, inside = _holder(new)
    p = child(body)
    assert inside.wait(30)
    monkeypatch.setattr(settleflip, "WAIT_SEC", 0.3)
    out = []
    _press(did, 1, out)
    assert out[0]["state"] == "failed" and "잠시 뒤 다시" in out[0]["text"] and out[0]["did"] is None
    assert _line(conn, did)["flip_state"] == "" and LAUNCH in _tags(conn, new)
    code, text, _to = decisions.handle_reopen(did, {})
    assert code == 409 and "잠시 뒤 다시" in text and tracker.get_decision(conn, did)["state"] == "answered"
    _press(other, 1, out)
    assert out[1]["state"] == "issue"
    _evening(conn)
    ok, line = disposition.run_release(conn, _t(days=1))
    assert ok and f"#{new} 사람이 뒤집는 중" in line and launches.calls == [] and LAUNCH in _tags(conn, new)
    os.kill(p.pid, signal.SIGKILL)
    p.join(10)
    _press(did, 1, out)
    assert out[2]["state"] == "issue" and LAUNCH not in _tags(conn, new)


def test_lock_is_let_go_though_a_forked_child_lives(conn, child):
    """쥔 사이 갈라져 나간 자식(미리 짓기)이 살아 있어도 놓으면 풀린다."""
    iid = new_issue(conn, "이슈")
    with settleflip.hold(iid) as mine:
        assert mine
        child(time.sleep, 60)
    start = time.monotonic()
    with settleflip.hold(iid) as mine:
        assert mine and time.monotonic() - start < 5


def test_words_for_a_session_just_started_are_not_a_second_launch(conn, origin_bound, launches):  # noqa: F811
    """막 뜬 세션은 산 목록에 아직 없다 — 글로 뒤집어도 하나 더 띄우지 않고 잠시 뒤 다시 누르라고 한다."""
    did, new = _made(conn, origin_bound)
    _evening(conn)
    disposition.run_release(conn, _t(days=1))
    launches.calls.clear()
    tracker.add_session(conn, new, f"i{new}x1", bg_id="beef0001")
    got = settle.flip(conn, did, text="폰에서만 고쳐라")
    assert got["state"] == "failed" and "막 뜨고 있" in got["text"] and launches.calls == []
    assert not any(t.startswith("[결정 재개]") for t in _logs(conn, new))


def test_the_cli_waits_longer_than_the_server_waits_to_reopen(monkeypatch):
    """`issue-answer --reopen` 을 받은 콘솔은 그 결정이 만든 이슈의 발사를 `WAIT_SEC` 까지 기다린다 — CLI 가 먼저 그만두면 열리는데도 실패라고 말한다."""
    import contextlib

    from test_decisions import _load_issue_answer_cli
    cli, seen = _load_issue_answer_cli(), []

    @contextlib.contextmanager
    def request(name, path, **kw):
        seen.append((path, kw["timeout"]))
        yield
    monkeypatch.setattr(cli, "cli_token", lambda: ("tok", "http://console"))
    monkeypatch.setattr(cli, "_resolve", lambda iid, seq, src=None: {"id": 7})
    monkeypatch.setattr(cli, "cli_request", request)
    cli.main(["issue-answer", "1.1", "--reopen"])
    [(path, timeout)] = seen
    assert path == "/decisions/7/reopen" and timeout >= settleflip.WAIT_SEC + 15
