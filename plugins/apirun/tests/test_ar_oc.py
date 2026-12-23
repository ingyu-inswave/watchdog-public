"""OpenCode API 부르기(`ar_oc`)와 가짜 서버(`fake_oc`)의 꼴(이슈 #20637). 가짜의 꼴은 실물 2.6.7 의 캡처(`data/`)와 견준다."""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import ar_oc  # noqa: E402
import ar_record  # noqa: E402
import transcript  # noqa: E402
from fake_oc import FakeOc  # noqa: E402

WORD_ENV = "OPENCODE_PASSWORD"         # 값과 한 줄에 붙여 쓰면 커밋 때 비밀값 가림이 바꾼다
ASK = [{"action": "shell", "resource": "*", "effect": "ask"}]


def _load(name):
    with open(os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return json.load(f)


FRAMES, DONE = _load("oc_frames.json"), _load("oc_messages.json")


@pytest.fixture
def oc(tmp_path):
    with FakeOc(tmp_path / "oc") as f:
        yield f


@pytest.fixture
def cl(oc):
    return ar_oc.Client(oc.connect, "pw", timeout=5)


def until(what, sec=5):
    end = time.monotonic() + sec
    while True:
        got = what()
        if got:
            return got
        assert time.monotonic() < end, "기다리던 것이 안 왔다"
        time.sleep(0.005)


def idle(cl, sid):
    until(lambda: sid not in cl.active())
    return cl.messages(sid)


def new(cl, **k):
    return cl.create("제목", "lab/ds", **k)


# ------------------------------------------------- 부르기

def test_create_carries_everything(cl):
    sid = new(cl, permissions=ASK, metadata={"issue": 7})
    got = cl.session(sid)
    assert got["model"] == {"providerID": "wd", "id": "lab/ds"}
    assert (got["title"], got["permissions"], got["metadata"]) == ("제목", ASK, {"issue": 7})
    assert cl.info()["version"] == "2.6.7"


def test_prompt_returns_the_message_it_becomes(cl):
    sid = new(cl)
    mid = cl.prompt(sid, "안녕 \ud800")
    ms = idle(cl, sid)
    assert ms[0]["id"] == mid and [m["type"] for m in ms] == ["user", "assistant", "idle"]


def test_errors_carry_status_and_reason(oc, cl):
    with pytest.raises(ar_oc.OcError) as e:
        cl.messages("ses_none/../x")
    assert e.value.status == 404 and "Session not found: ses_none/../x" in e.value.text
    with pytest.raises(ar_oc.OcError) as e:
        cl.reply(new(cl), "per_none", "once")
    assert e.value.status == 404
    with pytest.raises(ar_oc.OcError) as e:
        ar_oc.Client(oc.connect, "틀림", timeout=5).active()
    assert e.value.status == 401 and "틀림" not in str(e.value)
    oc.kill()
    with pytest.raises(ar_oc.OcError) as e:
        cl.info()
    assert e.value.status == 0


def test_messages_follow_every_page(oc, cl, monkeypatch):
    sid = new(cl)
    s = oc.sessions[sid]
    with oc.edit(s):
        s["messages"] = [{"id": f"m{i:04}", "type": "user", "time": {"created": 1797970000000 + i}, "text": str(i)} for i in range(900)]
    assert [m["text"] for m in cl.messages(sid)] == [str(i) for i in range(900)]
    asked, page = [], oc.page
    monkeypatch.setattr(oc, "page", lambda *a: asked.append(1) or page(*a))
    with oc.edit(s):
        s["messages"].append({"id": "m9", "type": "idle", "time": {"created": 1797970009999}, "outcome": "succeeded"})
        s["messages"][899]["text"] = "바뀜"
    ms = cl.messages(sid)
    assert (len(ms), ms[899]["text"], ms[0]["text"]) == (901, "바뀜", "0")
    assert len(asked) < 4                          # 앞쪽은 다시 받지 않는다


def _raw_server(answer):
    """받자마자 `answer(소켓)` 을 부르는 서버 → `connect`. 연결 하나만 받는다."""
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)

    def run():
        with b:
            b.recv(65536)
            try:
                answer(b)
            except OSError:
                pass
    threading.Thread(target=run, daemon=True).start()
    return lambda: a


def _json(b, body):
    b.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body)


@pytest.mark.parametrize("body", [b"", b"[]", b"{", b'{"data": 3}', b'{"data": [1]}', b'{"data": [{"id": "x", "type": "user", "time": {"created": NaN}}]}',
                                  b"[" * 100000])
def test_a_wrong_shape_is_an_error_not_a_crash(body):
    with pytest.raises(ar_oc.OcError) as e:
        ar_oc.Client(_raw_server(lambda b: _json(b, body)), "pw", timeout=5).messages("s")
    assert e.value.status == 0


def test_a_dripping_server_is_cut_at_the_deadline():
    def drip(b):
        b.sendall(b"HTTP/1.1 200 OK\r\nX: ")
        while True:
            b.sendall(b"a")
            time.sleep(0.01)
    t = time.monotonic()
    with pytest.raises(ar_oc.OcError, match="시한"):
        ar_oc.Client(_raw_server(drip), "pw", timeout=0.2).info()
    assert time.monotonic() - t < 2


def test_an_oversized_answer_is_refused(monkeypatch):
    monkeypatch.setattr(ar_oc, "MAX_BODY", 100)
    with pytest.raises(ar_oc.OcError, match="크다"):
        ar_oc.Client(_raw_server(lambda b: _json(b, b" " * 200)), "pw", timeout=5).info()


# ------------------------------------------------- 가짜 서버의 꼴은 실물과 같다

def shape(v):
    """값을 버린 꼴. 도구의 입력과 메타는 도구마다 달라 견주지 않는다."""
    if isinstance(v, dict):
        return {k: "…" if k in ("input", "metadata") else shape(x) for k, x in v.items() if k not in ("snapshot", "response")}
    if isinstance(v, list):
        return [shape(x) for x in v]
    return "수" if isinstance(v, (int, float)) and not isinstance(v, bool) else type(v).__name__ if not isinstance(v, str) else "글"


def kinds(ms):
    return [(m["type"], m.get("finish"), m.get("outcome"), (m.get("error") or {}).get("type"),
             [(b["type"], (b.get("state") or {}).get("status"), ((b.get("state") or {}).get("error") or {}).get("type")) for b in m.get("content", [])])
            for m in ms]


def same(ms, real):
    assert kinds(ms) == kinds(real)
    for a, b in zip(ms, real):
        assert shape(a) == shape(b)


def test_plain_and_failed_turns_match_the_real_server(cl):
    a, b = new(cl), new(cl)
    cl.prompt(a, "안녕")
    cl.prompt(b, "FAIL")
    same(idle(cl, a), DONE["plain"])
    same(idle(cl, b), FRAMES["fail400"][-1]["data"])


def test_tool_turn_matches_and_rules_ask_or_deny(cl):
    a, b, c = new(cl), new(cl, permissions=ASK), new(cl, permissions=[{"action": "shell", "resource": "*", "effect": "deny"}])
    for s in (a, b, c):
        cl.prompt(s, "SHELL")
    same(idle(cl, a), [m for m in FRAMES["steer"][-1]["data"] if m.get("text") != "끼운 글"])
    same(idle(cl, c), FRAMES["deny"][-1]["data"])
    (p,) = until(cl.permissions)
    assert p["sessionID"] == b
    cl.reply(b, p["id"], "once")
    assert idle(cl, b)[1]["content"][0]["state"]["status"] == "completed" and cl.permissions() == []


@pytest.mark.parametrize("message,real", [("안 된다", "perm_reject"), ("", "perm_reject_nomsg")])
def test_permission_reject_matches(cl, message, real):
    sid = new(cl)
    cl.prompt(sid, "ASK")
    (p,) = until(cl.permissions)
    want = DONE["perm_request"]["data"][0]
    assert shape(p) == shape(want) and sid in cl.active()
    same(cl.messages(sid), next(f["data"] for f in FRAMES[real] if len(f["data"]) == 2))
    cl.reply(sid, p["id"], "reject", message)
    same(idle(cl, sid), FRAMES[real][-1]["data"])


@pytest.mark.parametrize("text,real", [("SLOW", "int_text"), ("SLOW SHELL", "int_tool"), ("ASK", "int_perm")])
def test_interrupt_is_quick_and_matches(cl, text, real):
    sid = new(cl)
    cl.prompt(sid, text)
    until(lambda: cl.permissions() if text == "ASK" else [m for m in cl.messages(sid) if (m.get("content") or [{}])[0].get("text") == "반쯤 "
                                                          or ((m.get("content") or [{}])[0].get("state") or {}).get("status") == "running"])
    t = time.monotonic()
    assert cl.interrupt(sid) is True
    ms = idle(cl, sid)
    assert time.monotonic() - t < 1 and cl.permissions() == [] and cl.interrupt(sid) is False
    assert kinds(ms) == kinds(FRAMES[real][-1]["data"][:3])


def test_steer_and_queue(oc, cl):
    oc.slow_s = 0.3
    a, b = new(cl), new(cl)
    for s, how in ((a, "steer"), (b, "queue")):
        cl.prompt(s, "SLOW SHELL")
        until(lambda s=s: len(cl.messages(s)) == 2)
        cl.prompt(s, "끼운 글", delivery=how)
        assert len(oc.texts(s)) == 1               # 읽기 전에는 목록에 없다
    assert [m["type"] for m in idle(cl, a)] == ["user", "assistant", "user", "assistant", "idle"]
    assert [m["type"] for m in idle(cl, b)] == ["user", "assistant", "assistant", "user", "assistant", "idle"]


def test_queued_text_survives_an_interrupt(oc, cl):
    sid = new(cl)
    cl.prompt(sid, "SLOW")
    until(lambda: len(cl.messages(sid)) == 2)
    cl.prompt(sid, "줄 선 글", delivery="queue")
    cl.interrupt(sid)
    idle(cl, sid)
    assert oc.texts(sid) == ["SLOW"]
    cl.prompt(sid, "다시")
    idle(cl, sid)
    assert oc.texts(sid) == ["SLOW", "다시", "줄 선 글"]


def test_subagent_result_and_its_permission(cl):
    sid = new(cl)
    cl.prompt(sid, "SUB ASK")
    (p,) = until(cl.permissions)
    assert p["sessionID"] != sid and cl.session(p["sessionID"])["parentID"] == sid
    until(lambda: sid not in cl.active())          # 부모의 턴은 먼저 끝난다
    cl.reply(p["sessionID"], p["id"], "once")
    ms = until(lambda: [m for m in [cl.messages(sid)] if m[-1]["type"] == "idle" and any(x["type"] == "synthetic" for x in m)])[0]
    real = next(m for m in FRAMES["subagent"][-1]["data"] if m["type"] == "synthetic")
    assert shape(next(m for m in ms if m["type"] == "synthetic")) == shape(real)


# ------------------------------------------------- 죽었다 살아나기, 기록과 함께

def test_killed_server_keeps_its_sessions(tmp_path):
    root = tmp_path / "oc"
    r = ar_record.Recorder(str(tmp_path / "s.jsonl"), sid="0a1b2c3d-0000-4000-8000-000000000001", cwd="/w", model_name="lab/ds")
    with FakeOc(root) as f:
        cl = ar_oc.Client(f.connect, "pw", timeout=5)
        sid = new(cl)
        cl.prompt(sid, "SLOW SHELL")
        until(lambda: len(cl.messages(sid)) == 2 and cl.messages(sid)[1]["content"] and cl.messages(sid)[1]["content"][0]["state"]["status"] == "running")
        r.sync(cl.messages(sid), active=True, waiting=False)
        f.kill()
    with FakeOc(root) as f:
        cl = ar_oc.Client(f.connect, "pw", timeout=5)
        assert cl.active() == set() and cl.permissions() == []
        down = cl.messages(sid)
        assert "completed" not in down[1]["time"]
        assert r.sync(down, active=False, waiting=False) is False
        cl.prompt(sid, "이어라")
        ms = idle(cl, sid)
        assert kinds(ms) == [k for k in kinds(FRAMES["kill_tool"][-1]["data"])][:1] + [
            ("assistant", "error", None, "aborted", [("tool", "error", "aborted")])] + kinds(FRAMES["kill_tool"][-1]["data"])[2:]
        r.sync(ms, active=False, waiting=False)
    a, b = transcript.turns(transcript.tail_rows(r.path))
    assert a["superseded"] and b["last_say"] == "끝났다" and r.last_outcome == "succeeded"


def test_live_record_only_grows(oc, cl, tmp_path):
    r = ar_record.Recorder(str(tmp_path / "s.jsonl"), sid="0a1b2c3d-0000-4000-8000-000000000002", cwd="/w", model_name="lab/ds")
    sid, before = new(cl), b""
    for text in ("SHELL", "SUB 인사", "끝"):
        cl.prompt(sid, text)
        busy = True
        while busy:
            busy = sid in cl.active()
            r.sync(cl.messages(sid), active=busy, waiting=False)
            now = open(r.path, "rb").read() if os.path.exists(r.path) else b""
            assert now.startswith(before)
            before = now
    assert transcript.turns(transcript.tail_rows(r.path))[-1]["end"]


def test_script_stands_in_for_the_box(tmp_path):
    with tempfile.TemporaryDirectory(prefix="foc-") as d, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as ls:
        ls.bind(d + "/s")
        ls.listen(16)
        p = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_oc.py"), "--dir", str(tmp_path / "oc"), "--fd", str(ls.fileno())],
                             pass_fds=(ls.fileno(),), env=dict(os.environ, **{WORD_ENV: "비번"}))
        try:
            def connect():
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.connect(d + "/s")
                return s
            cl = ar_oc.Client(connect, "비번", timeout=10)
            sid = new(cl)
            cl.prompt(sid, "안녕")
            assert idle(cl, sid)[-1]["outcome"] == "succeeded"
            p.send_signal(signal.SIGTERM)
            assert p.wait(5) == -signal.SIGTERM
        finally:
            p.kill()
            p.wait()
    assert os.listdir(tmp_path / "oc") == [sid + ".json"]
