"""통화 엔진의 소켓 쪽 — 모델 스레드는 대역이다. 진짜 모델로는 `bin/call-probe` 가 잰다."""
import os
import queue
import socket
import stat
import struct
import sys
import tempfile
import threading
import time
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
    assert (conf["pause"], conf["voice"], conf["rate"]) == (0.9, "M3", 1.0)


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
    _line, what, (packets, came) = eng.ears.take()
    assert (what, packets) == ("audio", [b"abc"]) and came > 0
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

    open = reset

    def drop(self):
        pass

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
    assert got[-1] == ("end", "네", 1, "") and len(asr.streams) == 2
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
    assert got[-1] == ("end", "잘 들려", 1, "") and [e[0] for e in got].count("voice") == 2
    assert sum(v > 0 for v in asr.streams[0].got) == 32000


def _ears(say, second=None):
    np = pytest.importorskip("numpy")
    return np, call_engine.Hearing(FakeVad(), FakeAsr(say), np, second)


def test_second_ear_hears_the_whole_word_and_wins():
    heard = []
    np, ears = _ears(lambda g: "벌어" if any(g) else "", lambda x: heard.append(x) or "잘 들려?")
    wav = np.concatenate([np.zeros(16000, np.float32), np.full(16000, .5, np.float32), np.zeros(24000, np.float32)])
    got = [e for at in range(0, len(wav), 3200) for e in ears.feed(wav[at:at + 3200])]
    assert got[-2:] == [("voice", False), ("end", "잘 들려?", 1, "벌어")] and ("early", "잘 들려?", 1, "벌어") in got
    assert len(heard) == 1 and (heard[0] > 0).sum() == 16000


def test_a_long_speech_is_left_to_the_first_ear():
    np, ears = _ears(lambda g: "긴 말" if any(g) else "", lambda x: pytest.fail("15초 넘는 말을 다시 듣는다"))
    wav = np.concatenate([np.full(22 * 16000, .5, np.float32), np.zeros(24000, np.float32)])
    assert [e for at in range(0, len(wav), 3200) for e in ears.feed(wav[at:at + 3200])][-1] == ("end", "긴 말", 1, "")


def test_cut_ends_speech_that_noise_would_not_let_end():
    np, ears = _ears(lambda g: "하나 둘" if any(g) else "")
    list(ears.feed(np.full(16000, .5, np.float32)))
    assert ears.cut(10)[-2:] == [("voice", False), ("end", "하나 둘", 1, "")]
    assert ears.feed(np.full(16000, .5, np.float32)).__next__() == ("voice", True)          # 뒤의 소리는 새 말이다


def test_cut_listens_again_to_what_was_not_taken_for_a_voice():
    np, ears = _ears(lambda g: "", lambda x: "잘 들려?")
    ears.vad.is_speech = lambda win: False
    list(ears.feed(np.full(32000, .1, np.float32)))
    assert ears.cut(10) == [("end", "잘 들려?", 1, "")] and ears.cut(10) == [("none", True)]          # 같은 소리를 두 번 안 쓴다
    list(ears.feed(np.zeros(32000, np.float32)))
    assert ears.cut(10) == [("none", True)]
    ears.second = None
    list(ears.feed(np.full(32000, .1, np.float32)))
    assert ears.cut(10) == [("none", False)]


def test_cut_right_after_the_speech_ended_by_itself_makes_no_new_words():
    """누른 것과 말 끝이 엇갈렸다. 뒤에 남은 둘레 소리를 받아쓰면 헛글이 방금 한 말에 붙는다."""
    np, ears = _ears(lambda g: "하나 둘" if any(g) else "", lambda x: "하나 둘")
    got = list(ears.feed(np.concatenate([np.full(16000, .5, np.float32), np.zeros(16000, np.float32)])))
    assert got[-1] == ("end", "하나 둘", 1, "")
    ears.vad.is_speech = lambda win: False
    list(ears.feed(np.full(8000, .1, np.float32)))
    assert ears.cut(10) == [("none", False)]
    list(ears.feed(np.full(32000, .1, np.float32)))
    assert ears.cut(10) == [("end", "하나 둘", 2, "")]                      # 2초가 지났으면 새로 누른 것이다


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
    ears.tell(line, [("miss", 1.1, 26), ("none", True), ("resume",), ("end", "네", 3, "내")])
    assert sent == [{"t": "miss", "secs": 1.1, "over": 26, "call": 1}, {"t": "none", "quiet": True, "call": 1}, {"t": "resume", "call": 1}, {"t": "end", "text": "네", "u": 3, "alt": "내", "call": 1}]


def test_calm_judges_only_until_the_plain_judge_is_sure():
    """거른 소리의 판정은 큰 소음을 말로 친다. 안 거른 판정이 잡은 말은 그 판정으로만 끝난다."""
    np, ears = _ears(lambda g: "하나" if any(g) else "")
    ears.calm = types.SimpleNamespace(is_speech=lambda win: True, reset=lambda: None)
    got = list(ears.feed(np.concatenate([np.full(16000, .5, np.float32), np.zeros(24000, np.float32)])))
    assert ("end", "하나", 1, "") in got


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


# ---------- 끝난 말의 소리(다시 듣기가 쓴다) ----------

def _pcm(ears, *us):
    np = pytest.importorskip("numpy")
    return np.frombuffer(ears.fetch(us), "<i2")


def _say(ears, np, *spans):
    wav = np.concatenate([np.full(int(secs * 16000), v, np.float32) for secs, v in spans])
    return [e for at in range(0, len(wav), 3200) for e in ears.feed(wav[at:at + 3200])]


def _whole(got, secs):
    """말이 한 조각도 안 빠지고 앞의 0.5초도 있다."""
    loud = (got > 0).nonzero()[0]
    return (got > 0).sum() == round(secs * 16000) and 0.4 * 16000 <= loud[0] <= 0.8 * 16000


def test_the_sound_of_a_finished_speech_is_kept_whole_through_a_resume():
    np, ears = _ears(lambda g: "하나" if any(g) else "")
    got = _say(ears, np, (2, 0), (1, .5), (.6, 0), (1, .5), (.4, 0))
    assert [e[2] for e in got if e[0] == "early"] == [1, 1] and ears.fetch([1]) == b""             # 아직 안 끝났다
    assert _say(ears, np, (1, 0))[-1][:3] == ("end", "하나", 1)
    assert _whole(_pcm(ears, 1), 2) and _pcm(ears, 1).max() == int(.5 * 32767)


@pytest.mark.parametrize("secs", [20, 58])
def test_a_speech_too_long_for_the_second_ear_is_kept_whole(secs):
    np, ears = _ears(lambda g: "긴 말" if any(g) else "", lambda x: pytest.fail("15초 넘는 말을 다시 듣는다"))
    assert _say(ears, np, (1, 0), (secs, .5), (1.5, 0))[-1] == ("end", "긴 말", 1, "")
    assert _whole(_pcm(ears, 1), secs)


def test_a_speech_past_the_limit_is_not_kept_in_part():
    np, ears = _ears(lambda g: "긴 말" if any(g) else "")
    assert _say(ears, np, (1, 0), (61, .5), (1.5, 0))[-1][0] == "end" and ears.fetch([1]) == b""


def test_a_cut_speech_is_kept_whole():
    np, ears = _ears(lambda g: "하나 둘" if any(g) else "")
    _say(ears, np, (1, 0), (1, .5), (.4, 0), (.064, .5))             # 미리 물은 뒤의 짧은 소리는 아직 받아쓰기에 안 들어갔다
    assert ears.cut(10)[-1] == ("end", "하나 둘", 1, "")
    assert _whole(_pcm(ears, 1), 1.056) or _whole(_pcm(ears, 1), 1.064)


def test_cut_from_the_recent_past_keeps_what_was_written_down():
    np, ears = _ears(lambda g: "하나" if any(g) else "", lambda x: "하나 둘")
    ears.vad.is_speech = lambda win: False
    _say(ears, np, (3, .1), (3, .2))
    assert ears.cut(4) == [("end", "하나 둘", 1, "하나")]
    got = _pcm(ears, 1)
    assert len(got) == 4 * 16000 // 512 * 512 and (got > 5000).sum() > 2.9 * 16000


def test_only_the_last_eight_are_kept_and_joined_in_order():
    np, ears = _ears(lambda g: "하나" if any(g) else "")
    for k in range(10):
        _say(ears, np, (.5, (k + 1) / 20), (1.2, 0))
    assert [u for u in range(1, 11) if ears.fetch([u])] == list(range(3, 11))
    assert ears.fetch([9, 4]) == ears.fetch([9]) + ears.fetch([4])
    assert ears.fetch([2, 4]) == b"" == ears.fetch([])               # 빠진 말이 있으면 있는 것도 안 준다
    ears.forget([4, 99])
    assert ears.fetch([4]) == b"" and ears.fetch([5])


def test_a_new_call_and_a_hangup_drop_the_sounds_but_a_broken_hearing_does_not():
    np, ears = _ears(lambda g: "하나" if any(g) else "")
    _say(ears, np, (.5, .5), (1.2, 0))
    ears.reset(.9)
    assert ears.fetch([1]) and _say(ears, np, (.5, .5), (1.2, 0))[-1][2] == 2
    ears.drop()
    assert not ears.fetch([1]) and not ears.fetch([2])
    _say(ears, np, (.5, .5), (1.2, 0))
    ears.open(.9)
    assert not ears.kept and _say(ears, np, (.5, .5), (1.2, 0))[-1][2] == 1


def test_fetch_and_forget_go_through_the_ears_and_come_back_as_pcm(real):
    link, hearing = real
    got, asked = queue.Queue(), []
    hearing.fetch = lambda us: asked.append(us) or b"abcd"
    hearing.forget = lambda us: asked.append(("forget", us))
    link.open({}, lambda h, d: got.put((h, d)))
    link.fetch((2, 3))
    link.forget([2])
    link.fetch([4])
    seen = [got.get(timeout=5) for _ in range(3)]
    pcm = [(h["u"], d) for h, d in seen if h["t"] == "pcm"]
    assert pcm == [([2, 3], b"abcd"), ([4], b"abcd")] and asked == [[2, 3], ("forget", [2]), [4]]


def test_eight_full_minutes_fit_one_frame():
    assert call_engine.LAST * call_engine.HOLD * call_engine.WIN * 2 <= call_wire.DATA_MAX


# ── 미리 만드는 첫머리 ──
class _Mouth(call_engine.Mouth):
    """모델만 대역인 진짜 읽기 스레드. 만든 것을 차례로 적는다."""

    def __init__(self):
        super().__init__("", lambda *_a: None)
        self.made, self.bad = queue.Queue(), ()

    def load(self):
        pass

    def voice(self, name):
        pass

    def sound(self, text, voice, rate, steps):
        self.made.put((text, voice, rate, steps))
        if text in self.bad:
            raise ValueError(text)
        return f"{text}/{voice}".encode()


class _Line:
    dead = False

    def __init__(self):
        self.sent, self.asked = queue.Queue(), True

    def up(self, call, side):
        self.sent.put(({"t": "up"}, b""))

    def send(self, head, data=b""):
        self.sent.put((head, data))


def _mouth_open(mouth, line, voice="M3", call=1, rate=1.0):
    mouth.jobs.put((mouth.turn, line, "open", {"call": call, "voice": voice, "rate": rate}))


def _mouth_say(mouth, line, text, i=0):
    mouth.jobs.put((mouth.turn, line, "say", {"id": 1, "i": i, "text": text}))


def _sent(line, t):
    while True:
        head, data = line.sent.get(timeout=5)
        if head["t"] == t:
            return head, data


def _heads(mouth, line):
    """첫마디를 내보내고 그 뒤에 미리 만든 것들."""
    _mouth_say(mouth, line, "듣고 있어요.")
    assert mouth.made.get(timeout=5)[0] == "듣고 있어요."
    return [mouth.made.get(timeout=5) for _ in call_engine.HEADS]


def test_heads_are_made_once_while_idle():
    mouth, line = _Mouth(), _Line()
    mouth.start()
    _mouth_open(mouth, line)
    assert [x[0] for x in _heads(mouth, line)] == list(call_engine.HEADS)
    assert "음," not in call_engine.HEADS and _sent(line, "sound")[1] == "듣고 있어요./M3".encode()
    _mouth_say(mouth, line, "네,")
    assert _sent(line, "sound")[1] == "네,/M3".encode() and mouth.made.empty()       # 만들어 둔 것을 쓴다
    _mouth_say(mouth, line, "네, 새 말이에요.", 1)
    assert mouth.made.get(timeout=5)[0] == "네, 새 말이에요." and mouth.made.empty()
    _mouth_open(mouth, line, call=2)                                                         # 다음 통화는 바로 받는다
    assert _sent(line, "up") and mouth.made.empty()


def test_another_voice_makes_the_heads_again_and_a_bad_one_is_not_retried():
    mouth, line = _Mouth(), _Line()
    mouth.bad = ("네,",)
    mouth.start()
    _mouth_open(mouth, line)
    _heads(mouth, line)
    _mouth_open(mouth, line, "F1", 2)
    assert {x[1] for x in _heads(mouth, line)} == {"F1"} and mouth.made.empty()
    assert mouth.kept["네,"] == b""


def _voiced(monkeypatch, faster):
    """진짜 `Mouth.sound` — 모델, 걷기, 빨리하기, 싸기가 대역이다. `made` 는 모델에 준 빠르기, 나온 바이트는 싼 소리의 길이다."""
    np = pytest.importorskip("numpy")
    monkeypatch.setitem(sys.modules, "av", types.ModuleType("av"))
    made = []

    def synthesize(_text, _voice, lang, total_steps, speed):
        made.append(speed)
        return np.ones(12, np.float32), None
    mouth = call_engine.Mouth("", lambda *_a: None)
    processor = types.SimpleNamespace(validate_text=lambda _t: (True, []))
    mouth.tts = types.SimpleNamespace(sample_rate=44100, synthesize=synthesize, model=types.SimpleNamespace(text_processor=processor))
    mouth.voice = lambda _name: None
    monkeypatch.setattr(call_engine, "trim", lambda wav, *_a: wav[1:-1])
    monkeypatch.setattr(call_engine, "faster", faster, raising=False)
    monkeypatch.setattr(call_engine, "ogg", lambda wav, *_a: bytes([len(wav)]))
    return mouth, made


@pytest.mark.parametrize("rate, speed, sped, size", [(0.8, 0.84, [], 10), (1.0, 1.05, [], 10), (1.25, 1.05, [(10, 1.25)], 5), (1.5, 1.05, [(10, 1.5)], 5)])
def test_fast_speech_is_made_at_one_and_sped_up_after_the_trim(monkeypatch, rate, speed, sped, size):
    """모델에 빠르게 읽으라고 하면 짧은 문장이 빠지거나 빈다."""
    got = []
    mouth, made = _voiced(monkeypatch, lambda wav, hz, times, _av, _np: got.append((len(wav), times)) or wav[:5])
    assert mouth.sound("네.", "M3", rate, 4) == bytes([size])
    assert made == [pytest.approx(speed)] and got == sped


def test_a_speed_up_that_fails_leaves_the_sound_at_one(monkeypatch, capsys):
    def broken(*_a):
        raise ValueError("읽던 문장")
    mouth, _made = _voiced(monkeypatch, broken)
    assert mouth.sound("네.", "M3", 1.5, 4) == bytes([10])
    assert "읽던 문장" not in capsys.readouterr().err


def test_speeding_up_keeps_the_pitch():
    np = pytest.importorskip("numpy")
    av = pytest.importorskip("av")
    wav = np.sin(2 * np.pi * 220 * np.arange(44100) / 44100).astype(np.float32)
    got = call_engine.faster(wav, 44100, 1.5, av, np)
    assert abs(len(got) / len(wav) - 1 / 1.5) < 0.03
    assert abs(np.argmax(np.abs(np.fft.rfft(got))) * 44100 / len(got) - 220) < 3


def test_the_hum_is_made_like_the_other_heads():
    mouth, line = _Mouth(), _Line()
    mouth.start()
    _mouth_open(mouth, line, rate=1.5)
    assert {x[0]: x[2] for x in _heads(mouth, line)} == {x: 1.5 for x in call_engine.HEADS}


def test_no_head_is_made_while_the_person_speaks_or_waits():
    """말하거나 대답을 기다리는 동안 만들면 듣기와 CPU 를 다투고, 온 대답이 그것이 끝나기를 기다린다."""
    mouth, line = _Mouth(), _Line()
    mouth.start()
    _mouth_open(mouth, line)
    with pytest.raises(queue.Empty):                            # 첫마디 앞
        mouth.made.get(timeout=0.3)
    mouth.sound, real = (lambda text, *a: setattr(line, "asked", text == call_engine.HEADS[0]) or real(text, *a)), mouth.sound      # 첫머리를 만드는 사이 말을 시작했다
    _mouth_say(mouth, line, "듣고 있어요.")
    assert [mouth.made.get(timeout=5)[0] for _ in range(2)] == ["듣고 있어요.", call_engine.HEADS[0]]
    with pytest.raises(queue.Empty):
        mouth.made.get(timeout=0.3)
    _mouth_say(mouth, line, "통과했어요.")
    assert [mouth.made.get(timeout=5)[0] for _ in range(2)] == ["통과했어요.", call_engine.HEADS[1]]


def test_what_is_asked_goes_before_the_next_head():
    mouth, line = _Mouth(), _Line()
    _mouth_open(mouth, line)
    _mouth_say(mouth, line, "듣고 있어요.")
    mouth.start()
    assert mouth.made.get(timeout=5)[0] == "듣고 있어요."


def test_an_end_by_lack_of_sound_is_not_called_late(monkeypatch):
    """말하고 바로 음소거했다. 조각이 안 와서 끝낸 말이라 마지막 조각의 때부터 세면 밀려 들은 것처럼 보인다."""
    pytest.importorskip("numpy")
    monkeypatch.setitem(sys.modules, "av", types.SimpleNamespace())
    monkeypatch.setattr(call_engine, "STALL", 0.4)
    monkeypatch.setattr(call_engine, "Opus", lambda *_a: types.SimpleNamespace(pcm=lambda got: got))

    class Hearing:
        turn = types.SimpleNamespace(on=False, pause=0.9)

        def open(self, _pause):
            pass

        def gauge(self):
            return None

        def feed(self, got):
            if isinstance(got, str):
                self.turn.on = got == "on"
                yield ("voice", True) if self.turn.on else ("end", "하나", 1, "")
            elif self.turn.on:
                self.turn.on = False
                yield ("end", "둘", 2, "")

    line, ears = _Line(), call_engine.Ears("", None)
    line.call, line.asked, ears.hearing, ears.load = 1, False, Hearing(), lambda: None
    ears.start()
    ears.jobs.put((line, "open", {"call": 1, "pause": 0.9}))
    ears.jobs.put((line, "audio", ("on", time.monotonic())))
    ears.jobs.put((line, "audio", ("off", time.monotonic() - 2)))
    assert _sent(line, "voice") and _sent(line, "end")[0]["late"] >= 2 and line.asked         # 정말 밀린 것
    line.asked = False
    ears.jobs.put((line, "audio", ("on", time.monotonic())))
    assert _sent(line, "voice") and line.asked
    line.asked = False
    assert "late" not in _sent(line, "end")[0] and line.asked


def test_a_word_needs_no_call(seat):
    eng = seat.run()
    sock, _f = seat.join()
    _send(sock, {"t": "word", "n": 3, "text": "음소거.", "voice": "F1"})
    _turn, _line, what, head = eng.mouth.take()
    assert (what, head["n"], head["text"], head["voice"]) == ("word", 3, "음소거.", "F1")


def test_a_word_is_made_in_its_own_voice_and_survives_hush_and_open():
    class Line:
        dead, call, asked = False, 0, True

        def __init__(self):
            self.sent = []

        def send(self, head, data=b""):
            self.sent.append((head, data))

        def up(self, *_a):
            pass

    mouth = call_engine.Mouth("", lambda *_a: None)
    made = []
    mouth.load = lambda: None
    mouth.voice = lambda name: None

    def sound(text, voice, rate, steps):
        if text == "깨짐":
            raise ValueError("x")
        made.append((text, voice, rate))
        return f"{voice}:{text}".encode()
    mouth.sound = sound
    line = Line()
    mouth.jobs.put((mouth.turn, line, "word", {"n": 1, "text": "음소거.", "voice": "F1", "rate": 1.5}))
    mouth.hush()                # 통화를 걸 때의 차례다(`Engine.job`) — 버리고 나서 `open` 을 세운다
    mouth.jobs.put((mouth.turn, line, "open", {"call": 1, "pause": 0.9, "voice": "M3", "rate": 1.25}))
    mouth.jobs.put((0, line, "word", {"n": 2, "text": "깨짐", "voice": "F1"}))
    mouth.jobs.put((0, line, "word", {"n": 3, "text": "다시.", "voice": "F1"}))
    threading.Thread(target=mouth.run, daemon=True).start()
    until = time.monotonic() + 5
    while len(line.sent) < 3 and time.monotonic() < until:
        time.sleep(0.01)
    assert line.sent == [({"t": "word", "n": 1}, "F1:음소거.".encode()), ({"t": "word", "n": 2}, b""), ({"t": "word", "n": 3}, "F1:다시.".encode())]
    assert made == [("음소거.", "F1", 1.5), ("다시.", "F1", 1.0)]       # 한 마디는 제 빠르기다. 안 주면 1.0 — 걸린 통화의 것이 아니다
