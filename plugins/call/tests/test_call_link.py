"""콘솔 쪽의 엔진 손잡이(이슈 #20871) — 소켓 한 쌍의 저쪽을 가짜 엔진이 쥔다. 진짜 `systemd-run` 은 부르지 않고 argv 만 본다."""
import os
import queue
import socket
import sys
import threading
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_link  # noqa: E402
import call_wire  # noqa: E402


class Far:
    """가짜 엔진. `up` 이 거짓이면 띄우기 전에는 못 붙는다."""

    def __init__(self, up=True):
        self.up, self.launched, self.socks, self.files = up, 0, [], []

    def launch(self):
        self.launched += 1
        self.up = True

    def connect(self):
        if not self.up:
            raise ConnectionRefusedError
        near, far = socket.socketpair()
        far.settimeout(5)
        self.socks.append(far)
        self.files.append(far.makefile("rb"))
        return near

    def read(self, links=1):
        until = time.monotonic() + 5
        while len(self.files) < links and time.monotonic() < until:
            time.sleep(0.01)
        return call_wire.read(self.files[-1])

    def send(self, head, data=b"", n=-1, call=1):
        """`call` 은 그 접속의 몇째 `open` 의 사건인가."""
        self.socks[n].sendall(call_wire.pack({**head, "call": call}, data))

    def die(self, n=-1):
        self.socks[n].shutdown(socket.SHUT_RDWR)


def opened(up=True, **kw):
    far, got = Far(up), queue.Queue()
    e = call_link.Engine(far.launch, far.connect, **kw)
    e.open({"pause": 0.9}, lambda h, d: got.put((h, d)))
    return e, far, got


def test_launch_argv():
    argv = call_link.launch_argv()
    assert argv[:3] == ["systemd-run", "--user", "--collect"] and "--unit=watchdog-call" in argv
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "-p"] == ["CPUWeight=1000", "MemoryMax=4G"]
    assert argv[-1] == call_link.sock_path() and call_link.call_engine.PYTHON in argv


def test_tests_cannot_touch_the_real_engine():
    with pytest.raises(OSError):
        call_link._launch()
    with pytest.raises(OSError):
        call_link._connect()


def test_a_copy_console_can_move_the_seats(monkeypatch, tmp_path):
    """사본 콘솔(`tests/live/call_copy.py`)은 이름과 소켓 자리를 모듈에서 덮는다. 자리를 미리 붙들면 사본이 운영 엔진에 붙는다."""
    monkeypatch.setattr(call_link.wdhome, "in_pytest", lambda: False)
    ran = []
    monkeypatch.setattr(call_link.subprocess, "run", lambda argv, **_k: ran.append(argv))
    for link, unit, sock in ((call_link.Engine, "UNIT", "sock_path"), (call_link.Again, "UNIT_AGAIN", "again_path")):
        monkeypatch.setattr(call_link, unit, f"copy-{unit}")
        monkeypatch.setattr(call_link, sock, lambda sock=sock: str(tmp_path / sock))
        one = link()
        one._launch()
        assert f"--unit=copy-{unit}" in ran[-1] and ran[-1][-1] == str(tmp_path / sock)
        with pytest.raises(FileNotFoundError):
            one._connect()


def test_frames_both_ways():
    e, far, got = opened()
    e.audio(b"abc")
    e.say(4, 0, "네")
    e.hush()
    assert [far.read() for _ in range(4)] == [({"t": "open", "pause": 0.9, "bin": 0}, b""), ({"t": "audio", "bin": 3}, b"abc"),
                                              ({"t": "say", "id": 4, "i": 0, "text": "네", "bin": 0}, b""), ({"t": "hush", "bin": 0}, b"")]
    far.send({"t": "ready"})
    far.send({"t": "sound", "id": 4, "i": 0}, b"Ogg")
    assert got.get(timeout=5)[0]["t"] == "ready"
    head, data = got.get(timeout=5)
    assert (head["id"], data) == (4, b"Ogg") and far.launched == 0


def test_launches_once_when_nobody_listens():
    _e, far, _got = opened(up=False)
    assert far.read()[0]["t"] == "open" and far.launched == 1


def test_a_failed_launch_is_one_gone():
    far, got = Far(False), queue.Queue()
    far.launch = lambda: None
    e = call_link.Engine(far.launch, far.connect, bring=0.1)
    e.open({}, lambda h, d: got.put(h))
    assert got.get(timeout=5) == {"t": "gone", "why": "통화 엔진을 못 띄웠어요"}
    e.audio(b"x")
    with pytest.raises(queue.Empty):
        got.get(timeout=0.2)


@pytest.mark.parametrize("bad", [True, False])
def test_a_dead_engine_is_one_gone_and_open_connects_again(bad):
    e, far, got = opened()
    far.read()
    if bad:
        far.send({"t": "bad", "why": "모델이 없다"})
    else:
        far.die()
    assert got.get(timeout=5)[0] == {"t": "gone", "why": "모델이 없다" if bad else "통화 엔진이 꺼졌어요"}
    e.open({"pause": 1}, lambda h, d: got.put((h, d)))
    assert far.read(2)[0]["pause"] == 1
    far.send({"t": "ready"})
    assert got.get(timeout=5)[0]["t"] == "ready" and got.empty()


def test_the_next_call_reuses_the_link_and_a_closed_call_hears_nothing():
    e, far, got = opened()
    far.read()
    e.close()
    assert far.read()[0]["t"] == "close"
    far.send({"t": "end", "text": "늦은 말"})
    e.audio(b"x")                                                # 끝난 뒤의 소리는 안 나간다
    time.sleep(0.1)
    new = queue.Queue()
    e.open({"pause": 1}, lambda h, d: new.put(h))
    assert far.read()[0]["t"] == "open" and len(far.socks) == 1 and got.empty()
    far.send({"t": "end", "text": "더 늦은 말"})                   # 엔진이 `close` 를 읽기 전에 보낸 것이 새로 연 뒤에 왔다
    far.send({"t": "ready"})
    far.send({"t": "ready"}, call=2)
    far.send({"t": "part", "text": "새 말"}, call=2)
    assert [(h["t"], h.get("text")) for h in (new.get(timeout=5), new.get(timeout=5))] == [("ready", None), ("part", "새 말")]


def test_a_stuck_engine_does_not_block_the_caller():
    """엔진이 안 읽어도 부르는 쪽은 안 선다. 넘친 소리는 버리되 말은 남긴다."""
    e, far, _got = opened()
    far.read()
    t = time.monotonic()
    for _ in range(call_link.BACKLOG * 3):
        e.audio(b"x" * 4000)
    e.say(1, 0, "네")
    assert time.monotonic() - t < 2 and len(e._conn.jobs) <= call_link.BACKLOG + 1
    while (head := far.read()[0])["t"] == "audio":
        pass
    assert head["t"] == "say"


def test_a_raising_listener_keeps_the_reader_alive(capsys):
    e, far, got = opened()
    far.read()
    e._on = lambda h, d: (got.put(h), 1 / 0)
    far.send({"t": "part", "text": "비밀"})
    far.send({"t": "resume"})
    assert [got.get(timeout=5)["t"] for _ in range(2)] == ["part", "resume"]
    assert "비밀" not in capsys.readouterr().err


def test_a_sound_outside_a_call_launches_like_a_call_and_ignores_other_frames():
    far, out = Far(False), queue.Queue()
    e = call_link.Engine(far.launch, far.connect)
    threading.Thread(target=lambda: out.put(e.sound("음소거.", "F1", 1.25)), daemon=True).start()
    head, _ = far.read()
    assert head == {"t": "word", "n": 1, "text": "음소거.", "voice": "F1", "rate": 1.25, "bin": 0} and far.launched == 1
    far.send({"t": "word", "n": 99}, b"other")
    far.send({"t": "word", "n": 1}, b"Ogg", call=0)
    assert out.get(timeout=5) == b"Ogg" and not e._words


def test_a_sound_during_a_call_leaves_the_call_alone():
    e, far, got = opened()
    far.read()
    out = queue.Queue()
    threading.Thread(target=lambda: out.put(e.sound("네.", "F1", 1.0)), daemon=True).start()
    assert far.read()[0]["t"] == "word"
    far.send({"t": "word", "n": 1}, b"Ogg", call=0)
    far.send({"t": "ready"})
    assert out.get(timeout=5) == b"Ogg" and got.get(timeout=5)[0]["t"] == "ready" and got.empty() and len(far.socks) == 1


@pytest.mark.parametrize("how", ["dead", "silent", "unlaunched"])
def test_a_sound_that_cannot_be_made_is_empty(how):
    far, out = Far(how != "unlaunched"), queue.Queue()
    if how == "unlaunched":
        far.launch = lambda: None
    e = call_link.Engine(far.launch, far.connect, bring=0.1)
    threading.Thread(target=lambda: out.put(e.sound("네.", "F1", 1.0, timeout=0.3 if how == "silent" else 5)), daemon=True).start()
    if how == "dead":
        far.read()
        far.die()
    assert out.get(timeout=3) == b"" and not e._words
