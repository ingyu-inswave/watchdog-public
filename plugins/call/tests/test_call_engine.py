"""통화 엔진의 소켓 쪽 — 모델 스레드는 대역이다. 진짜 모델로는 `bin/call-probe` 가 잰다."""
import os
import queue
import socket
import stat
import struct
import sys
import tempfile
import threading
import types

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_engine  # noqa: E402
import call_link  # noqa: E402
import call_wire  # noqa: E402


class FakeSide:
    """`Ears`·`Mouth` 의 자리. `open` 을 받으면 열었다고 하고, 받은 것을 적어 둔다."""

    def __init__(self, name, fail):
        self.name, self.fail, self.jobs, self.turn, self.started = name, fail, queue.Queue(), 0, threading.Event()

    def start(self):
        self.started.set()

    def hush(self):
        self.turn += 1

    def take(self):
        return self.jobs.get(timeout=5)


@pytest.fixture
def seat():
    with tempfile.TemporaryDirectory() as d:        # 유닉스 소켓 자리는 107자까지라 tmp_path 를 못 쓴다
        yield Seat(os.path.join(d, "s"))


class Seat:
    def __init__(self, path):
        self.path = path

    def run(self, idle=30):
        self.eng = call_engine.Engine("", self.path, idle=idle, ears=lambda _m, f: FakeSide("ears", f), mouth=lambda _m, f: FakeSide("mouth", f))
        self.code = queue.Queue()
        self.thread = threading.Thread(target=lambda: self.code.put(self.eng.serve()), daemon=True)
        self.thread.start()
        assert self.eng.mouth.started.wait(5)
        return self.eng

    def join(self):
        sock = socket.socket(socket.AF_UNIX)
        sock.settimeout(5)
        sock.connect(self.path)
        return sock, sock.makefile("rb")

    def ended(self):
        return self.code.get(timeout=5)


def _send(sock, head, data=b""):
    sock.sendall(call_wire.pack(head, data))


def test_only_the_owner_can_open_the_socket(seat):
    seat.run()
    assert stat.S_IMODE(os.stat(seat.path).st_mode) == 0o600


def test_ready_once_both_sides_opened(seat):
    eng = seat.run()
    sock, f = seat.join()
    _send(sock, {"t": "open", "pause": "0.6", "voice": "M2", "rate": "1.25"})
    line, what, conf = eng.ears.take()
    assert (what, conf["pause"], conf["voice"], conf["rate"]) == ("open", 0.6, "M2", 1.25)
    line.up(conf["call"], "ears")
    line.send({"t": "part", "text": "아직"})
    line.up(conf["call"], "mouth")
    assert call_wire.read(f)[0]["t"] == "part"
    assert call_wire.read(f)[0] == {"t": "ready", "call": 1, "bin": 0}


def test_broken_options_fall_back(seat):
    eng = seat.run()
    sock, _f = seat.join()
    _send(sock, {"t": "open", "pause": None, "rate": "빠르게"})
    conf = eng.ears.take()[2]
    assert (conf["pause"], conf["voice"], conf["rate"]) == (0.9, "F1", 1.0)


def test_audio_and_say_reach_their_sides_only_in_a_call(seat):
    eng = seat.run()
    sock, _f = seat.join()
    packet = struct.pack(">H", 3) + b"abc"
    _send(sock, {"t": "audio"}, packet)             # 열기 전 — 버린다
    _send(sock, {"t": "open"})
    _send(sock, {"t": "audio"}, b"\x00\x09ab")      # 깨진 조각 — 버리고 잇는다
    _send(sock, {"t": "audio"}, packet)
    _send(sock, {"t": "say", "id": 1, "i": 0, "text": "네"})
    assert eng.ears.take()[1] == "open"
    assert eng.ears.take()[1:] == ("audio", [b"abc"])
    assert eng.mouth.take()[2] == "open"
    turn, _line, what, head = eng.mouth.take()
    assert (what, head["text"], turn) == ("say", "네", eng.mouth.turn)


def test_hush_outdates_what_was_queued(seat):
    eng = seat.run()
    sock, _f = seat.join()
    for head in ({"t": "open"}, {"t": "say", "id": 1, "i": 0, "text": "하나"}, {"t": "hush"}, {"t": "say", "id": 2, "i": 0, "text": "둘"}):
        _send(sock, head)
    eng.mouth.take()
    old, new = eng.mouth.take(), eng.mouth.take()
    assert old[0] < eng.mouth.turn == new[0]


def test_second_connection_is_told_busy(seat):
    seat.run()
    first, _ = seat.join()
    _send(first, {"t": "open"})
    second, f = seat.join()
    assert call_wire.read(f)[0]["t"] == "bad"
    assert call_wire.read(f) is None


def test_next_connection_after_a_hangup_and_no_leak(seat):
    """앞 접속의 늦은 소리가 다음 접속으로 새지 않는다."""
    eng = seat.run()
    sock, f = seat.join()
    _send(sock, {"t": "open"})
    old = eng.ears.take()[0]
    f.close()
    sock.close()
    assert eng.ears.take()[1] == "close"
    sock, f = seat.join()
    _send(sock, {"t": "open"})
    new = eng.ears.take()[0]
    old.send({"t": "end", "text": "옛말"})
    new.send({"t": "part", "text": "새말"})
    assert call_wire.read(f)[0]["text"] == "새말"


def test_late_hearing_of_a_closed_call_is_dropped():
    class Line:
        call, sent = 1, []

        def send(self, head, data=b""):
            self.sent.append(head)

    class Hearing:
        def feed(self, _samples):
            yield ("part", "하나")
            line.call = 2                            # 그사이 끊고 새로 열었다
            yield ("end", "하나")

    line, ears = Line(), call_engine.Ears("", None)
    ears.hearing, ears.call = Hearing(), 1
    ears.emit(line, None)
    assert line.sent == [{"t": "part", "text": "하나", "call": 1}]


class SlowHearing:
    """소리 조각 하나가 글 하나. `gate` 가 열려야 듣는다."""

    def __init__(self):
        self.gate, self.at = threading.Event(), threading.Event()
        self.turn = types.SimpleNamespace(on=False, pause=0.9)

    def gauge(self):
        return None

    def reset(self, _pause):
        self.turn.on = False

    def feed(self, text):
        self.turn.on = True
        self.at.set()
        assert self.gate.wait(5)
        if text == "틀어짐":
            raise RuntimeError(text)
        return [("voice", True), ("part", text), ("end", text)]


@pytest.fixture
def real(seat, monkeypatch):
    """진짜 소켓 스레드와 듣기 스레드, 콘솔 쪽의 진짜 손잡이. 모델만 대역이다 → (손잡이, 듣기)."""
    hearing = SlowHearing()

    class Ears(call_engine.Ears):
        def load(self):
            self.hearing = hearing

    class Mouth(FakeSide):
        def start(self):
            threading.Thread(target=self.run, daemon=True).start()

        def run(self):
            while True:
                _turn, line, what, val = self.jobs.get()
                if what == "open":
                    line.up(val["call"], "mouth")

    for name in ("av", "numpy"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setattr(call_engine, "Opus", lambda *_a: types.SimpleNamespace(pcm=lambda packets: packets[0].decode()))
    eng = call_engine.Engine("", seat.path, ears=Ears, mouth=lambda _m, f: Mouth("mouth", f))
    door = threading.Event()
    listen = eng.listen
    monkeypatch.setattr(eng, "listen", lambda: (listen(), door.set())[0])
    threading.Thread(target=eng.serve, daemon=True).start()
    assert door.wait(5)

    def connect():
        sock = socket.socket(socket.AF_UNIX)
        sock.connect(seat.path)
        return sock
    link = call_link.Engine(lambda: None, connect)
    yield link, hearing
    link._conn and link._conn.kill()


def _piece(text):
    data = text.encode()
    return struct.pack(">H", len(data)) + data


def _until(got, last):
    out = []
    while not out or out[-1] != last:
        head = got.get(timeout=5)
        out.append((head["t"], head.get("text") or head.get("on")))
    return out


def test_what_was_said_in_one_call_never_reaches_the_next(real):
    """이슈 X 의 소리가 밀린 채 Y 로 옮겨 건다. X 의 말은 Y 로 안 가고, 열자마자 한 Y 의 말은 `ready` 앞에 와도 뒤에 와도 하나도 안 빠진다."""
    link, hearing = real
    x, y = queue.Queue(), queue.Queue()
    link.open({}, lambda h, d: x.put(h))
    assert x.get(timeout=5)["t"] == "ready"
    for k in range(5):
        link.audio(_piece(f"X {k}"))
    assert hearing.at.wait(5)                                    # 첫 조각을 듣는 중에 옮긴다
    link.close()
    link.open({}, lambda h, d: y.put(h))
    link.audio(_piece("Y"))
    hearing.gate.set()
    heard = _until(y, ("end", "Y"))
    if ("ready", None) not in heard:                             # 입이 귀보다 늦게 열렸다
        heard += _until(y, ("ready", None))
    assert [h for h in heard if h[0] != "ready"] == [("voice", True), ("part", "Y"), ("end", "Y")] and len(heard) == 4
    assert x.empty() and y.empty()


def test_hearing_that_broke_tells_the_voice_is_off(real):
    link, hearing = real
    got = queue.Queue()
    link.open({}, lambda h, d: got.put(h))
    hearing.gate.set()
    for text in ("하나", "틀어짐", "둘"):
        link.audio(_piece(text))
    assert [h for h in _until(got, ("end", "둘")) if h[0] != "ready"][3:5] == [("voice", False), ("voice", True)]


def test_quit_and_idle_end_and_leave_no_socket(seat):
    seat.run()
    sock, _f = seat.join()
    _send(sock, {"t": "quit"})
    assert seat.ended() == 0 and not os.path.exists(seat.path)
    seat.run(idle=0.05)
    assert seat.ended() == 0 and not os.path.exists(seat.path)


def test_model_failure_is_bad_then_over(seat):
    eng = seat.run()
    sock, f = seat.join()
    _send(sock, {"t": "open"})
    eng.ears.take()
    eng.fail("듣기 모델을 못 올렸어요", RuntimeError("비밀 글"))
    assert call_wire.read(f)[0] == {"t": "bad", "why": "듣기 모델을 못 올렸어요", "bin": 0}
    assert seat.ended() == 1


def test_a_second_engine_steps_back(seat):
    seat.run()
    twin = call_engine.Engine("", seat.path, ears=lambda _m, f: FakeSide("ears", f), mouth=lambda _m, f: FakeSide("mouth", f))
    assert twin.serve() == 0
    seat.join()                                      # 먼저 뜬 것의 소켓은 그대로다


def test_notes_never_carry_the_text(capsys):
    call_engine.note("읽다가 틀어졌다", ValueError("사람이 한 말"))
    assert "사람이" not in capsys.readouterr().err


def test_console_can_read_the_file_without_the_venv():
    """콘솔은 자리만 읽는다. 맨 위에서 venv 의 것을 부르면 플러그인이 통째로 안 실린다."""
    import subprocess
    code = ("import sys\nfor n in ('numpy','av','sherpa_onnx','supertonic'): sys.modules[n]=None\n"
            f"sys.path.insert(0,{os.path.dirname(os.path.dirname(os.path.abspath(__file__)))!r})\nimport call_engine; call_engine.installed()")
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


# ---------- 듣기의 짜임(모델은 대역) ----------

class FakeVad:
    """0 이 아닌 소리면 사람 소리다."""

    def is_speech(self, win):
        return bool(win.any())

    def reset(self):
        pass


class FakeAsr:
    """스트림마다 받은 소리를 모은다. 글은 `say(받은 소리)`."""

    def __init__(self, say):
        self.say, self.streams = say, []

    def create_stream(self):
        asr = self

        class Stream:
            def __init__(self):
                self.got = []

            def set_option(self, key, val):
                assert (key, val) == ("language", "ko")

            def accept_waveform(self, rate, samples):
                assert rate == 16000
                self.got += samples.tolist()

        asr.streams.append(Stream())
        return asr.streams[-1]

    def is_ready(self, _stream):
        return False

    def get_result(self, stream):
        return self.say(stream.got)


def _hear(say, *spans):
    """(초, 소리 값) 들을 0.2초씩 먹이고 사건과 받아쓰기 대역을 돌려준다."""
    np = pytest.importorskip("numpy")
    asr = FakeAsr(say)
    ears = call_engine.Hearing(FakeVad(), asr, np)
    wav = np.concatenate([np.full(int(secs * 16000), v, np.float32) for secs, v in spans])
    return [e for at in range(0, len(wav), 3200) for e in ears.feed(wav[at:at + 3200])], asr


def test_words_before_the_onset_reach_the_ear():
    got, asr = _hear(lambda g: "네" if any(g) else "", (2, 0), (1, .5), (1.5, 0))
    assert [e[0] for e in got] == ["voice", "part", "early", "voice", "end"]
    heard = asr.streams[0].got
    lead = next(i for i, v in enumerate(heard) if v)
    assert 0.4 * 16000 <= lead <= 0.6 * 16000              # 말 앞 0.5초
    assert sum(v > 0 for v in heard) == 16000              # 말은 빠지지도 겹치지도 않는다


def test_resume_keeps_the_same_stream_and_every_sample():
    got, asr = _hear(lambda g: "하나" if any(g) else "", (1, 0), (1, .5), (.6, 0), (1, .5), (1.5, 0))
    assert [e[0] for e in got] == ["voice", "part", "early", "resume", "early", "voice", "end"]
    assert len(asr.streams) == 1 and sum(v > 0 for v in asr.streams[0].got) == 32000


def test_short_word_without_text_is_heard_twice():
    """소리가 두 토막 들어와야 글을 내는 귀 — 「네」 를 놓치는 모델의 꼴이다."""
    def say(got):
        ons = sum(1 for a, b in zip([0] + got, got) if b and not a)
        return "네 네" if ons == 2 else ""
    got, asr = _hear(say, (1, 0), (.4, .5), (1.5, 0))
    assert got[-1] == ("end", "네") and len(asr.streams) == 2
    got, asr = _hear(lambda g: "", (1, 0), (4, .5), (1.5, 0))        # 긴 말은 다시 듣지 않는다
    assert [e[0] for e in got] == ["voice", "voice", "miss"] and len(asr.streams) == 1


def test_the_gauge_tells_loudness_and_voiced_seconds():
    np = pytest.importorskip("numpy")
    ears = call_engine.Hearing(FakeVad(), FakeAsr(lambda _g: ""), np)
    list(ears.feed(np.concatenate([np.zeros(4 * 16000, np.float32), np.full(16000 // 2, .1, np.float32)])))
    assert ears.gauge() is None
    list(ears.feed(np.full(16000, .1, np.float32)))
    got = ears.gauge()
    assert got["db"][0] == -120 and got["db"][3] == -20 and got["voiced"] == 1.5 and ears.gauge() is None


def test_speech_after_a_wordless_pause_is_still_written_down():
    """첫 토막에서 글이 안 나온 채 0.3초를 쉬고 이어 말한다. 이어 말한 것이 한 조각도 안 빠진다 — 이것이 없어 지하철의 43초가 통째로 빈 글이었다."""
    def say(got):
        return "잘 들려" if sum(v > 0 for v in got) > 16000 else ""
    got, asr = _hear(say, (1, 0), (.5, .5), (.6, 0), (1.5, .5), (1.5, 0))
    assert got[-1] == ("end", "잘 들려") and [e[0] for e in got].count("voice") == 2
    assert sum(v > 0 for v in asr.streams[0].got) == 32000


def _ears(say, second=None):
    np = pytest.importorskip("numpy")
    return np, call_engine.Hearing(FakeVad(), FakeAsr(say), np, second)


def test_second_ear_hears_the_whole_word_and_wins():
    heard = []
    np, ears = _ears(lambda g: "벌어" if any(g) else "", lambda x: heard.append(x) or "잘 들려?")
    wav = np.concatenate([np.zeros(16000, np.float32), np.full(16000, .5, np.float32), np.zeros(24000, np.float32)])
    got = [e for at in range(0, len(wav), 3200) for e in ears.feed(wav[at:at + 3200])]
    assert got[-2:] == [("voice", False), ("end", "잘 들려?")] and ("early", "잘 들려?") in got
    assert len(heard) == 1 and (heard[0] > 0).sum() == 16000


def test_a_long_speech_is_left_to_the_first_ear():
    np, ears = _ears(lambda g: "긴 말" if any(g) else "", lambda x: pytest.fail("15초 넘는 말을 다시 듣는다"))
    wav = np.concatenate([np.full(22 * 16000, .5, np.float32), np.zeros(24000, np.float32)])
    assert [e for at in range(0, len(wav), 3200) for e in ears.feed(wav[at:at + 3200])][-1] == ("end", "긴 말")


def test_cut_ends_speech_that_noise_would_not_let_end():
    np, ears = _ears(lambda g: "하나 둘" if any(g) else "")
    list(ears.feed(np.full(16000, .5, np.float32)))
    assert ears.cut(10)[-2:] == [("voice", False), ("end", "하나 둘")]
    assert ears.feed(np.full(16000, .5, np.float32)).__next__() == ("voice", True)          # 뒤의 소리는 새 말이다


def test_cut_listens_again_to_what_was_not_taken_for_a_voice():
    np, ears = _ears(lambda g: "", lambda x: "잘 들려?")
    ears.vad.is_speech = lambda win: False
    list(ears.feed(np.full(32000, .1, np.float32)))
    assert ears.cut(10) == [("end", "잘 들려?")] and ears.cut(10) == [("none", True)]          # 같은 소리를 두 번 안 쓴다
    list(ears.feed(np.zeros(32000, np.float32)))
    assert ears.cut(10) == [("none", True)]
    ears.second = None
    list(ears.feed(np.full(32000, .1, np.float32)))
    assert ears.cut(10) == [("none", False)]


def test_cut_right_after_the_speech_ended_by_itself_makes_no_new_words():
    """누른 것과 말 끝이 엇갈렸다. 뒤에 남은 둘레 소리를 받아쓰면 헛글이 방금 한 말에 붙는다."""
    np, ears = _ears(lambda g: "하나 둘" if any(g) else "", lambda x: "하나 둘")
    got = list(ears.feed(np.concatenate([np.full(16000, .5, np.float32), np.zeros(16000, np.float32)])))
    assert got[-1] == ("end", "하나 둘")
    ears.vad.is_speech = lambda win: False
    list(ears.feed(np.full(8000, .1, np.float32)))
    assert ears.cut(10) == [("none", False)]
    list(ears.feed(np.full(32000, .1, np.float32)))
    assert ears.cut(10) == [("end", "하나 둘")]                      # 2초가 지났으면 새로 누른 것이다


def test_cut_right_after_a_wordless_speech_is_not_called_silence():
    np, ears = _ears(lambda g: "")
    got = list(ears.feed(np.concatenate([np.full(48000, .5, np.float32), np.zeros(16000, np.float32)])))
    assert got[-1][0] == "miss" and ears.cut(10) == [("none", False)]
    list(ears.feed(np.zeros(48000, np.float32)))
    assert ears.cut(10) == [("none", True)]


def test_cut_reaches_the_ears_and_values_keep_their_names(seat):
    eng = seat.run()
    sock, _f = seat.join()
    _send(sock, {"t": "cut"})
    _send(sock, {"t": "open"})
    _send(sock, {"t": "cut", "since": 4})
    assert eng.ears.take()[1] == "open" and eng.ears.take()[1:] == ("cut", 4.0)
    sent = []
    line = types.SimpleNamespace(call=1, send=lambda head: sent.append(head))
    ears = call_engine.Ears("", None)
    ears.call = 1
    ears.tell(line, [("miss", 1.1, 26), ("none", True), ("resume",), ("end", "네")])
    assert sent == [{"t": "miss", "secs": 1.1, "over": 26, "call": 1}, {"t": "none", "quiet": True, "call": 1}, {"t": "resume", "call": 1}, {"t": "end", "text": "네", "call": 1}]


def test_calm_judges_only_until_the_plain_judge_is_sure():
    """거른 소리의 판정은 큰 소음을 말로 친다. 안 거른 판정이 잡은 말은 그 판정으로만 끝난다."""
    np, ears = _ears(lambda g: "하나" if any(g) else "")
    ears.calm = types.SimpleNamespace(is_speech=lambda win: True, reset=lambda: None)
    got = list(ears.feed(np.concatenate([np.full(16000, .5, np.float32), np.zeros(24000, np.float32)])))
    assert ("end", "하나") in got


def test_flickers_of_noise_do_not_switch_the_calm_judge_off():
    """앞의 판정이 소음에 드문드문 깜박여도 그 수가 말 없는 동안 쌓이지 않는다. 쌓이면 그 뒤의 먹먹한 말을 거르개로 못 잡는다."""
    np, ears = _ears(lambda g: "하나" if any(g) else "")
    ears.calm = types.SimpleNamespace(is_speech=lambda win: bool(win[0] == .5), reset=lambda: None)
    count = [0]

    def flicker(win):
        count[0] += 1
        return count[0] % 40 == 0
    ears.vad.is_speech = flicker
    assert not list(ears.feed(np.full(30 * 16000, .1, np.float32)))
    assert ("voice", True) in list(ears.feed(np.full(16000, .5, np.float32)))
