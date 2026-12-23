"""넣은 글이 들어갔는지 모를 때의 구동기(`ar_driver`·`ar_state`, 이슈 #20637). 감독은 진짜이고 멎은 OpenCode 는 가짜를 얼린 것이다.

얼린 상자는 풀리면 받은 글을 읽는다. 그래서 두 번 넣었으면 기록에 두 번 선다."""
import contextlib
import os
import signal
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path[:0] = [HERE, os.path.dirname(HERE), os.path.join(WD, "tests")]

import ar_helpers  # noqa: E402
import ar_state  # noqa: E402
import dispatch  # noqa: E402
import driver  # noqa: E402
import sessionchat  # noqa: E402
import transcript  # noqa: E402
from ar_helpers import until  # noqa: E402
from test_ar_super import api, frozen, rest, start  # noqa: E402,F401
from test_chatsched import _Env, _jobs, _ready, _row, _run, _sched  # noqa: E402
from test_held_delivery_2132 import conn  # noqa: E402,F401


@pytest.fixture
def quick(monkeypatch):
    ar_helpers.set_knobs(monkeypatch, POST_SEC=1, POST_MIN_SEC=0.5)


def heard(d, sid, text):
    """기록에 그 글이 선 횟수."""
    return sum(text in str(r["message"]["content"]) for r in transcript.tail_rows(d.rows(sid)) if r["type"] == "user")


def settled(d, id8, sid, text):
    until(lambda: heard(d, sid, text), why="얼렸던 상자가 글을 읽는다")
    rest(d, id8)
    return heard(d, sid, text)


def test_send_says_unknown_not_failed(conn, api, quick):  # noqa: F811
    id8, sid = start(api)
    rest(api, id8)
    with frozen(sid), pytest.raises(driver.Unsure, match="답하지 않았다"):
        api.send(ar_state.sock_path(sid), "늦은 글")
    assert settled(api, id8, sid, "늦은 글") == 1
    api.stop(id8)
    with pytest.raises(driver.DriverError) as e:            # 끝난 세션은 모르는 것이 아니라 못 넣은 것이다
        api.send(ar_state.sock_path(sid), "글")
    assert not isinstance(e.value, driver.Unsure)


def test_a_silent_supervisor_is_unknown_only_after_the_text_left(conn, api):  # noqa: F811
    id8, sid = start(api)
    rest(api, id8)
    pid = ar_state.read(sid)["pid"]
    os.kill(pid, signal.SIGSTOP)
    try:
        with pytest.raises(ar_state.Unreachable) as e:
            ar_state.ask(sid, "send", 0.3, text="글")
        assert e.value.sent
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGCONT)
    api.stop(id8)
    with pytest.raises(ar_state.Unreachable) as e:
        ar_state.ask(sid, "send", 0.3, text="글")
    assert not e.value.sent


@pytest.mark.parametrize("kind, unsure", [("Unheard", True), ("Unreachable", False)])
def test_send_keeps_what_the_supervisor_line_knew(conn, api, monkeypatch, kind, unsure):  # noqa: F811
    id8, sid = start(api)
    rest(api, id8)

    def ask(*a, **k):
        raise getattr(ar_state, kind)("까닭")
    monkeypatch.setattr(ar_state, "ask", ask)
    with pytest.raises(driver.DriverError, match="까닭") as e:
        api.send(ar_state.sock_path(sid), "글")
    assert isinstance(e.value, driver.Unsure) is unsure


def test_scheduled_text_is_not_sent_again(conn, api, quick, tmp_path, monkeypatch):  # noqa: F811
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid, text="예약한 글")
    id8, sid = start(api)
    rest(api, id8)
    n, notes = len(_jobs(conn)), []
    with frozen(sid):
        _val, state, result = _run(_Env(tmp_path), p, notes=notes,
                                   post=lambda _sock, text, **k: dispatch.post_chat(ar_state.sock_path(sid), text))
    assert (state, result.get("retry"), result.get("failed")) == ("done", None, True)
    r = _row(conn, cid)
    assert r["state"] == "failed" and r["reason"].startswith(sessionchat.UNSURE_FAIL)
    assert len(_jobs(conn)) == n and len(notes) == 1
    assert settled(api, id8, sid, "예약한 글") == 1


def test_resume_does_not_put_the_same_text_twice(conn, api, quick):  # noqa: F811
    id8, sid = start(api)
    rest(api, id8)
    with frozen(sid):
        got = api.resume(sid, "이어서 할 글", "/tmp")
    assert settled(api, id8, sid, "이어서 할 글") == 1
    assert not got.ok and "들어갔는지 모른다" in got.out, got
    assert api.resume(sid, "다음 글", "/tmp").ok            # 풀린 뒤에는 전처럼 넣는다
