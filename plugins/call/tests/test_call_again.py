"""맡기는 말 다시 듣기(이슈 #20871) — 소켓과 줄, 콘솔 쪽 손잡이. 모델은 대역이고 유닛은 안 띄운다. 진짜 모델로는 사람이 잰다."""
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import types

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_again  # noqa: E402
import call_engine  # noqa: E402
import call_link  # noqa: E402


class FakeEar(call_again.Ear):
    """소리의 글자를 그대로 글로 낸다."""
    gate = None

    def load(self):
        if self.models == "broken":
            raise RuntimeError("비밀 경로")

    def text(self, pcm, hint):
        if self.gate:
            assert self.gate.wait(5)
        if pcm == b"!!":
            raise RuntimeError("사람이 한 말")
        if pcm == b"..":
            return ""
        return pcm.decode() + (f" ({hint})" if hint else "")


class Seat:
    """진짜 소켓 스레드와 진짜 손잡이. `launch` 가 유닛 대신 스레드를 띄운다."""

    def __init__(self, path):
        self.path, self.models, self.idle, self.launched, self.codes = path, "", 30, 0, queue.Queue()

    def launch(self):
        self.launched += 1
        self.unit = call_again.Again(self.models, self.path, idle=self.idle, ear=FakeEar)
        threading.Thread(target=lambda unit=self.unit: self.codes.put(unit.serve()), daemon=True).start()

    def connect(self):
        sock = call_link.socket.socket(call_link.socket.AF_UNIX)
        try:
            sock.connect(self.path)
        except OSError:
            sock.close()
            raise
        return sock

    def link(self, **kw):
        self.got = queue.Queue()
        self.again = call_link.Again(self.launch, self.connect, **kw)
        return self.again

    def hear(self, key, pcm, hint=""):
        self.again.hear(key, pcm, hint, lambda k, text: self.got.put((k, text)))

    def take(self):
        return self.got.get(timeout=5)

    def die(self):
        self.again._conn.sock.shutdown(call_link.socket.SHUT_RDWR)


@pytest.fixture
def seat():
    with tempfile.TemporaryDirectory() as d:        # 유닉스 소켓 자리는 107자까지라 tmp_path 를 못 쓴다
        one = Seat(os.path.join(d, "s"))
        yield one
        FakeEar.gate = None
        one.again._conn and one.again._conn.kill()


def test_texts_come_back_in_order_with_their_keys(seat):
    seat.link().warm()
    seat.hear("가", b"hana", "힌트")
    seat.hear(("나", 2), b"du")
    assert [seat.take(), seat.take()] == [("가", "hana (힌트)"), (("나", 2), "du")] and seat.launched == 1


def test_a_broken_piece_is_none_and_the_next_is_heard(seat, capsys):
    seat.link().warm()
    seat.hear(1, b"!!")
    seat.hear(2, b"du")
    assert [seat.take(), seat.take()] == [(1, None), (2, "du")]
    err = capsys.readouterr().err
    assert "call-again:" in err and "사람이" not in err


def test_nothing_heard_is_none(seat):
    seat.link().warm()
    seat.hear(1, b"..")                 # 글이 비면 못 들은 것이다. 빈 글이 빠른 글을 덮지 않는다
    seat.hear(2, b"")                   # 소리가 없다. 엔진이 버린 말이다
    assert {seat.take(), seat.take()} == {(1, None), (2, None)}


def test_a_unit_that_cannot_load_is_none_and_not_launched_again_this_call(seat):
    seat.models = "broken"
    seat.link(bring=1).warm()            # 붙기 전에 끝나 버릴 수도 있다
    assert seat.codes.get(timeout=5) == 1
    seat.hear(1, b"hana")
    seat.hear(2, b"du")
    assert {seat.take(), seat.take()} == {(1, None), (2, None)} and seat.launched <= 2
    before = seat.launched
    seat.hear(3, b"seet")
    assert seat.take() == (3, None) and seat.launched == before
    seat.models = ""
    seat.again.warm()                    # 다음 통화
    seat.hear(4, b"neet")
    assert seat.take() == (4, "neet")


def test_a_unit_that_will_not_launch(seat):
    seat.link(bring=0.05)
    seat.again._launch = lambda: None
    seat.again.warm()
    seat.hear(1, b"hana")
    assert seat.take() == (1, None)


def test_a_dead_unit_answers_none_once_and_comes_back_if_it_had_worked(seat):
    seat.link().warm()
    seat.hear(1, b"hana")
    assert seat.take() == (1, "hana")
    FakeEar.gate = threading.Event()
    seat.hear(2, b"du")
    seat.hear(3, b"seet")
    seat.die()
    assert {seat.take(), seat.take()} == {(2, None), (3, None)}
    FakeEar.gate.set()
    seat.hear(4, b"neet")
    assert seat.take() == (4, "neet") and seat.got.empty()


def test_a_call_right_after_a_cut_is_not_turned_away():
    """유닛이 바빠 앞 접속이 끊긴 것을 아직 못 읽은 채 새 접속이 왔다. 둘이 함께 기다리면 끊긴 것부터 본다 — 아니면 「다른 통화가 쓰고 있어요」로 돌려보낸다."""
    busy, go = threading.Event(), threading.Event()

    class Slow(call_engine.Door):
        def start(self):
            pass

        def close(self, line):
            pass

        def job(self, line, head, data):
            if head["t"] == "first":
                busy.set()
                assert go.wait(5)
            line.send({"t": "got", "what": head["t"]})
            return head["t"] != "last"

    with tempfile.TemporaryDirectory() as d:
        door = Slow(os.path.join(d, "s"), 30)
        t = threading.Thread(target=door.serve, daemon=True)
        t.start()
        seat = Seat(door.path)
        for _ in range(100):
            if os.path.exists(door.path):
                break
            time.sleep(0.05)
        one = seat.connect()
        one.sendall(call_link.call_wire.pack({"t": "first"}) + call_link.call_wire.pack({"t": "more"}))
        assert busy.wait(5)
        one.close()
        two = seat.connect()
        two.sendall(call_link.call_wire.pack({"t": "last"}))
        go.set()
        with two, two.makefile("rb") as f:
            assert call_link.call_wire.read(f)[0].get("what") == "last"
        t.join(5)
        assert not t.is_alive()


def test_a_slow_unit_is_none_and_its_late_text_is_dropped(seat):
    FakeEar.gate = threading.Event()
    seat.link(give=0.1).warm()
    seat.hear(1, b"hana")
    assert seat.take() == (1, None)
    seat.again._give = 5
    FakeEar.gate.set()
    seat.hear(2, b"du")
    assert seat.take() == (2, "du") and seat.got.empty()


def test_the_caller_never_waits_and_may_hold_its_own_lock(seat):
    """부르는 방은 자물쇠를 쥔 채 `hear` 를 부르고, 부름도 그 자물쇠를 쥔다. 유닛이 뜨는 데 오래 걸려도 바로 돌아온다."""
    lock, got = threading.Lock(), queue.Queue()
    seat.link(bring=5)
    real = seat.launch
    seat.again._launch = lambda: (time.sleep(0.5), real())

    def on(key, text):
        with lock:
            got.put((key, text))
    t = time.monotonic()
    with lock:
        seat.again.warm()
        seat.again.hear(1, b"hana" * 400_000, "", on)
        seat.again.hear(2, b"", "", on)
        assert time.monotonic() - t < 0.4
    assert got.get(timeout=5) == (2, None) and got.get(timeout=5)[0] == 1


def test_close_lets_the_last_one_finish(seat):
    FakeEar.gate = threading.Event()
    seat.link().warm()
    seat.hear(1, b"hana")
    seat.again.close()
    FakeEar.gate.set()
    assert seat.take() == (1, "hana")


def test_close_without_a_call_launches_nothing(seat):
    seat.link().close()
    assert seat.launched == 0


def test_the_unit_ends_by_itself_after_the_call_and_the_next_call_brings_it_back(seat):
    seat.idle = 0.2
    seat.link().warm()
    with pytest.raises(queue.Empty):
        seat.codes.get(timeout=0.6)                 # 통화 중에는 할 일이 없어도 안 끝난다
    seat.again.close()
    assert seat.codes.get(timeout=5) == 0 and not os.path.exists(seat.path)
    until = time.monotonic() + 5
    while seat.again._conn is not None and time.monotonic() < until:
        time.sleep(0.01)
    seat.hear(1, b"hana")                           # 늦은 부탁도 띄워서 듣는다 — 쉬다 끝난 것은 죽은 것이 아니다
    assert seat.take() == (1, "hana") and seat.launched == 2


def test_long_sound_is_split_where_it_is_quiet():
    np = pytest.importorskip("numpy")
    wav = np.full(70 * 16000, .5, np.float32)
    wav[20 * 16000:21 * 16000] = 0
    wav[45 * 16000:46 * 16000] = 0
    got = call_again.pieces(wav, np)
    ends = np.cumsum([len(p) for p in got]) / 16000
    assert (np.concatenate(got) == wav).all() and 20 < ends[0] < 21 and 45 < ends[1] < 46 and len(got) == 3
    assert all(len(p) <= call_again.PIECE * 16000 for p in got) and len(call_again.pieces(wav[:28 * 16000], np)) == 1
    wav[-32000:] = 0                                # 말 뒤의 빈 소리만 따로 떼지 않는다
    assert len(call_again.pieces(wav[-29 * 16000:], np)[-1]) >= call_again.LEFT * 16000


@pytest.mark.parametrize("segs, want", [
    ([("머지 큐 보고", -.05, 1.0)], "머지 큐 보고"),
    ([("시험, 시험, 시험", -.06, 26.0)], ""),              # 소음에 힌트의 낱말을 되풀이한다
    ([("감사합니다", -.72, .6)], ""),                      # 빈 소리
])
def test_a_text_that_cannot_be_trusted_is_not_heard(segs, want):
    pytest.importorskip("numpy")
    asked = []

    def transcribe(wav, **kw):
        asked.append((len(wav), kw["initial_prompt"], kw["temperature"]))
        return iter([types.SimpleNamespace(text=t, avg_logprob=p, compression_ratio=c) for t, p, c in segs]), None
    ear = call_again.Ear("", None)
    ear.model = types.SimpleNamespace(transcribe=transcribe)
    assert ear.text(b"\0\1" * 100, "아르고") == want and asked == [(100, "아르고", 0.0)] * (1 if want else 2)        # 못 믿으면 넓게 한 번 더


def test_the_model_looks_only_as_far_as_the_words(monkeypatch):
    """짧은 말은 좁게, 긴 말은 30초까지. 조각마다 다시 정한다. 인코더에는 그만큼만 간다."""
    np = pytest.importorskip("numpy")
    sec = call_again.RATE
    assert [call_again.window(int(s * sec)) for s in (0.5, 5, 17, 17.1, 24, 27, 28)] == [2000, 2000, 2000, 2100, 2700, 3000, 3000]
    saw = []

    class Model:
        def __init__(self, *a, **kw):
            pass

        def encode(self, features):
            saw.append(features.shape[-1])

        def transcribe(self, wav, **kw):
            self.encode(np.zeros((1, 128, 3000), np.float32))
            return [types.SimpleNamespace(avg_logprob=-0.1, compression_ratio=1.0, text="네")], None

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    ear = call_again.Ear("m", None)
    ear.load()
    ear.text(b"\1\0" * 24 * sec, "")
    ear.text(b"\1\0" * 4 * sec, "")
    assert saw == [2700, 2000]


@pytest.mark.parametrize("secs, wide, want, looks", [(4, 1.0, "전해 줘", [2000, 3000]), (4, 9.0, "", [2000, 3000]), (28, 9.0, "", [3000])])
def test_a_doubtful_narrow_look_is_heard_once_more_in_full(secs, wide, want, looks):
    """좁게 들은 글이 되풀이면 넓게 한 번 더. 그래도 못 믿으면 못 들은 것이고, 처음부터 넓었으면 다시 안 듣는다."""
    pytest.importorskip("numpy")
    ear, saw = call_again.Ear("m", None), []

    def transcribe(wav, **kw):
        saw.append(ear.model.frames)
        rep = wide if ear.model.frames == call_again.FULL else 6.1
        return [types.SimpleNamespace(avg_logprob=-0.1, compression_ratio=rep, text="전해 줘")], None

    ear.model = types.SimpleNamespace(transcribe=transcribe, frames=0)
    assert (ear.text(b"\1\0" * secs * call_again.RATE, ""), saw) == (want, looks)


def test_unit_and_socket_are_its_own(monkeypatch):
    argv = call_link.again_argv()
    assert "--unit=watchdog-call-again" in argv and call_engine.PYTHON in argv and argv[-1].endswith("/watchdog-call-again.sock")
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "-p"] == ["CPUWeight=300", f"MemoryMax={call_link.AGAIN_MEMORY}"]
    assert argv[argv.index("--models") + 1] == os.path.join(call_engine.MODELS, "turbo")
    monkeypatch.setattr(call_link.config, "INSTANCE", "pub")
    assert call_link.again_path().endswith("/watchdog-call-again-pub.sock")


def test_tests_cannot_touch_the_real_unit():
    got = queue.Queue()
    call_link.Again().hear(1, b"ab", "", lambda k, text: got.put(text))
    assert got.get(timeout=5) is None


def test_console_can_read_the_file_without_the_venv():
    code = ("import sys\nfor n in ('numpy','faster_whisper','ctranslate2'): sys.modules[n]=None\n"
            f"sys.path.insert(0,{_PLUGIN!r})\nimport call_again; call_again.installed()")
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
