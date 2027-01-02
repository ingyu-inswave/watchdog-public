"""통화 엔진(이슈 #20871) — 말을 받아쓰고, 말 끝을 가르고, 대답을 소리로 만든다. 통화를 걸 때 콘솔이 따로 띄우는 프로세스다.

    <관제소 홈>/call-venv/bin/python <관제소>/plugins/call/call_engine.py [--models 폴더] [--sock 자리]

콘솔과는 유닉스 소켓으로만 말한다(틀은 `call_wire`). 스레드는 셋이다 — 듣기(`Ears`), 읽기(`Mouth`), 소켓(`Engine.serve`).
모델 둘은 각자의 스레드가 올린다. 소켓은 그 전에 열리므로 콘솔은 바로 붙어 `open` 을 보내고 `ready` 를 기다리면 된다.

받은 소리와 글은 어디에도 쓰지 않는다. 끝난 말의 소리는 다시 들을 수 있게(`call_again`) 통화 동안만 메모리에 쥔다. 기록(stderr → 저널)에는 예외의 이름만 남긴다 — 예외 글에 읽던 문장이 실릴 수 있다.
venv 의 것(numpy·sherpa_onnx·supertonic·av)은 함수 안에서만 import 한다. 콘솔과 시험은 venv 없이 이 파일을 읽어 자리만 쓴다."""
import argparse
import io
import math
import os
import queue
import select
import signal
import socket
import struct
import sys
import threading
import time

import call_turn
import call_wire

HOME = os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog")
VENV = os.path.join(HOME, "call-venv")
MODELS = os.path.join(HOME, "call-models")
READY = os.path.join(MODELS, "READY")          # `call-install` 이 맨 끝에 쓴다
PYTHON = os.path.join(VENV, "bin", "python")

IDLE = 300            # 마지막 통화 뒤 이만큼이면 스스로 끝난다
RATE = 16000          # 듣기 모델 둘의 소리
WIN = 512             # 말 있음 판정이 한 번에 보는 창(0.032초)
LEAD = 0.5            # 말이 시작된 때보다 이만큼 앞부터 받아쓴다. 안 넣으면 첫 낱말이 빠진다
PAD = 0.6             # 말이 멎으면 이만큼 빈 소리를 밀어 넣어 마지막 조각(0.56초 단위)을 마저 뽑는다
SHORT = 1.6           # 이보다 짧은 말에서 글이 안 나오면 두 번 이어 붙여 다시 듣는다(`Hearing._again`)
STALL = 1.0           # 말하는 중에 소리가 이만큼 안 오면(음소거) 그 뒤는 조용한 것으로 친다
KEEP = int((LEAD + call_turn.ONSET) * RATE / WIN) + 1      # 말로 치기 전에 돌려 쥐는 창의 수
LONGEST = int((LEAD + call_turn.ONSET + SHORT + call_turn.EARLY) * RATE / WIN)
WHOLE = int(15 * RATE / WIN)   # 이보다 긴 말은 두 번째 귀로 안 듣는다. 12초 말에 0.3초(한가할 때)~0.9초(바쁠 때), 26초 말에 2.4초가 들어 대답이 그만큼 늦는다
SURE = int(call_turn.ONSET * RATE / WIN)       # 안 거른 소리로 이만큼 잡힌 말은 그 판정으로만 끝을 가른다. 거른 소리의 판정은 큰 소음을 말로 쳐서 말이 안 끝난다
PAST = int(10 * RATE / WIN)    # 말로 못 친 소리도 이만큼 쥔다. 「지금 보내기」를 누르면 이것을 받아쓴다
HOLD = int(60 * RATE / WIN)    # 이보다 긴 말의 소리는 안 쥔다. 잘린 소리를 다시 들으면 뒷말이 빠진 글이 「정확한 글」이 된다
LAST = 8                        # 소리를 쥐는 말의 수. 60초 여덟이 틀 하나(`call_wire.DATA_MAX`)에 든다
FRESH = 2.0                     # 말이 저절로 끝나고 이 초 안에 닿은 「지금 보내기」는 그 말을 보내려던 것이다. 누른 것과 말 끝이 길에서 엇갈렸다
FAINT = -50                    # 쥔 소리의 큰 쪽이 이 dB 아래면 말이 없었던 것이다
GAUGE = 5.0           # 받은 소리의 크기를 이만큼씩 묶어 알린다. 말을 놓쳤을 때 소리가 비었나를 숫자로 가린다(`call_trace`)
THREADS = 4
STEPS = (4, 6)        # 대답의 첫 문장은 빨리, 나머지는 곱게
VOICE = "M3"
HUM = "음,"            # 대답이 늦을 때 먼저 내는 소리. 만들면 콘솔에 한 번 보내고(`hum`), 언제 낼지는 방이 정한다
# 대답의 첫머리로 잦은 말(재 보니 첫 문장 셋에 둘이 「네,」, 둘째 문장의 반이 「전할게요.」). 통화가 열리면 틈날 때 미리 소리로 만들어 둔다 —
# 그때 만들면 0.5~1.1초가 들고 PC 가 바쁠수록 길다. 글자가 똑같을 때만 쓴다.
# 만드는 때는 대답 하나를 소리로 만든 뒤부터 사람이 말하기까지다(`Line.asked`) — 사람이 말하거나 대답을 기다릴 때 만들면 듣기와 CPU 를 다투고,
# 그사이 온 대답이 그것이 끝나기를 기다린다
HEADS = (HUM, "네,", "잠깐만요,", "볼게요.", "결정은 화면에서 눌러 주세요.", "잘 못 들었어요.", "말씀드릴게요.", "없어요.", "아직이에요.")


def installed():
    """깔렸나. 싸다 — 콘솔이 화면을 그릴 때마다 부른다."""
    return os.access(PYTHON, os.X_OK) and os.path.isfile(READY)


def sock_path():
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "watchdog-call.sock")


def note(what, err=None, who="call-engine"):
    """기록 한 줄. 예외는 이름만 — 글에는 사람이 한 말이 들 수 있다."""
    print(f"{who}: {what}" + (f" ({type(err).__name__})" if err else ""), file=sys.stderr, flush=True)


class Line:
    """접속 하나. 끊긴 뒤에 온 사건은 버린다 — 늦게 만들어진 소리가 다음 접속으로 새지 않는다."""

    def __init__(self, sock):
        self.sock, self.dead = sock, False
        self.opened = 0                     # 이 접속이 연 통화의 수. 되돌리지 않는다 — 번호가 겹치면 앞 통화의 말이 다음 통화의 것이 된다
        self.call = 0                       # 이 접속의 몇째 `open` 인가. 0 이면 통화가 없다. 사건마다 실어 보내 콘솔이 앞 통화의 것을 가린다
        self.asked = True                   # 사람이 말했고 아직 대답을 소리로 안 만들었다(통화가 막 열렸을 때도). 이때는 첫머리를 미리 안 만든다
        self._up = set()
        self._lock = threading.Lock()
        # 콘솔이 멎었으면 엔진까지 멎지 않게 끊는다. 읽기에는 시한을 두지 않는다 — 조용한 통화가 끊긴다.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", 10, 0))

    def send(self, head, data=b""):
        with self._lock:
            if self.dead:
                return
            try:
                self.sock.sendall(call_wire.pack(head, data))
            except OSError:
                self.dead = True
                try:
                    self.sock.shutdown(socket.SHUT_RDWR)      # 읽던 소켓 스레드를 깨운다
                except OSError:
                    pass

    def up(self, call, who):
        """듣기와 읽기가 저마다 이 통화를 열었다. 둘 다면 `ready` — `open` 마다 한 번이다."""
        with self._lock:
            self._up.add((call, who))
            whole = {(call, "ears"), (call, "mouth")} <= self._up
        if whole and call == self.call:
            self.send({"t": "ready", "call": call})


# ---------- 듣기 ----------

class Hearing:
    """소리(16kHz) → 말 차례 사건. 스레드도 소켓도 모른다. 때는 받은 소리의 길이로 센다 — 망이 늦어도 판정이 안 흔들린다."""

    def __init__(self, vad, asr, np, second=None, calm=None):
        """`second(소리) -> 글` 은 말이 멎은 뒤 그 말을 통째로 한 번 더 듣는 귀, `calm` 은 소음을 거른 소리로 보는 두 번째 판정(`Calm`)이다. 둘 다 없어도 된다.
        거른 소리를 받아쓰지는 않는다 — 심한 지하철 소음(-5dB)에서 놓치는 말이 스물에 다섯에서 열하나로 늘었다(이슈 #20871)."""
        self.vad, self.asr, self.np, self.second, self.calm = vad, asr, np, second, calm
        self.open(0.9)

    def open(self, pause):
        """통화 하나를 새로 듣는다. 말의 번호는 1부터다."""
        self.count = 0                      # 글이 나온 말의 수. 듣다가 틀어져도(`reset`) 안 되돌린다 — 번호가 겹치면 앞말의 소리를 내준다
        self.drop()
        self.reset(pause)

    def drop(self):
        self.kept = {}                      # 말의 번호 → 그 소리(16비트). 끝난 말만, 최근 `LAST` 개

    def reset(self, pause):
        self.vad.reset()
        if self.calm:
            self.calm.reset()
        self.turn = call_turn.Turn(pause)
        self.clock = 0.0
        self.rest = self.np.zeros(0, self.np.float32)
        self.levels, self.voiced = [], 0
        self.past = []                      # 최근 창들 (소리, 사람 소리였나, dB). 말 하나가 끝나면 비운다
        self.ended = -FRESH, False          # 말이 저절로 끝난 때와 글이 있었나
        self._clear()

    def _clear(self):
        self.stream, self.done = None, False
        self.sure = []                      # 소음을 안 거른 소리로도 사람 소리였나. 말하지 않는 동안에는 최근 창만 센다 — 다 세면 소음의 깜박임이 쌓여 거르개가 꺼진 채 남는다
        self.text = self.base = ""          # `base` 는 다시 들어서 얻은 앞의 글
        self.ring = []                      # 아직 받아쓰기에 안 넣은 창들
        self.said = []                      # 이 말의 창들과 그것이 사람 소리였나. 다시 들을 때 쓴다
        self.u, self.alt = 0, ""            # 이 말의 번호(글이 나오면 매긴다)와 고르지 않은 귀의 글

    def _read(self, stream, chunks):
        stream.accept_waveform(RATE, self.np.concatenate(chunks))
        while self.asr.is_ready(stream):
            self.asr.decode_stream(stream)
        return call_turn.clean(self.asr.get_result(stream))

    def _open(self):
        stream = self.asr.create_stream()
        stream.set_option("language", "ko")
        return stream

    def _decode(self, chunks):
        self.text = f"{self.base} {self._read(self.stream, chunks)}".strip()

    def _again(self):
        """글이 안 나온 짧은 말을 두 번 이어 붙여 다시 듣는다. 이 모델은 「네」 「아니」 「취소해」 같은 한 낱말을 자주 통째로 놓치는데,
        같은 소리가 한 번 더 오면 잡는다(만든 말 48개에서 8개 → 42개쯤). 값은 받아쓰기 네댓 조각이고, 글이 빈 말에서만 든다."""
        loud = [i for i, (_win, voiced) in enumerate(self.said) if voiced]
        if not loud or len(self.said) > LONGEST:
            return ""
        word = [win for win, _voiced in self.said[max(0, loud[0] - 3):loud[-1] + 2]]
        if len(word) * WIN / RATE > SHORT:
            return ""
        hush = self.np.zeros(int(1.5 * RATE), self.np.float32)
        return call_turn.once(self._read(self._open(), [hush[:int(0.15 * RATE)], *word, hush[:int(0.4 * RATE)], *word, hush]))

    def _better(self, text, wins):
        """같은 소리를 두 번째 귀로도 듣고 나은 글을 고른다. 안 고른 글은 `alt` 에 둔다. 이어폰으로 건 통화에서 앞의 모델은 「잘 들려?」를 거의 다 놓쳤고 두 번째 귀는 알아들었다."""
        if self.second is None or not wins or len(wins) > WHOLE:
            self.alt = ""
            return text
        second = call_turn.clean(self.second(self.np.concatenate(wins)))
        self.alt = call_turn.other(text, second)
        return call_turn.better(text, second)

    def _tag(self, ev, wins=None):
        """글이 든 사건에 말의 번호와 안 고른 글을 붙인다. 끝난 말이면 그 소리를 쥔다 — `wins` 를 안 주면 지금 말 전체다."""
        if ev[0] not in ("early", "end"):
            return ev
        if not self.u:
            self.count += 1
            self.u = self.count
        if ev[0] == "end":
            wins = [win for win, _voiced in self.said] if wins is None else wins
            if len(wins) <= HOLD:
                self.kept[self.u] = (self.np.concatenate(wins).clip(-1, 1) * 32767).astype("<i2").tobytes()
            while len(self.kept) > LAST:
                del self.kept[min(self.kept)]
        return (*ev, self.u, self.alt)

    def fetch(self, us):
        """말들의 소리를 이어 붙인다. 하나라도 없으면 빈 바이트 — 빠진 말이 있는 글이 앞의 글을 덮으면 안 된다."""
        return b"".join(self.kept[u] for u in us) if all(u in self.kept for u in us) else b""

    def forget(self, us):
        for u in us:
            self.kept.pop(u, None)

    def _finish(self, chunks):
        """남은 글을 마저 뽑고 말 전체를 한 번 더 듣는다. 스트림은 안 닫는다 — 이어 말하면 빈 소리가 낀 채로 그대로 잇는다."""
        self._decode([*chunks, self.np.zeros(int(PAD * RATE), self.np.float32)])
        self.done, first = True, self.text
        self.text = self._better(first, [win for win, _voiced in self.said]) or self._again()
        if not first:
            self.base = self.text           # 이어 말하면 앞의 모델은 뒷말만 적는다

    def _missed(self):
        """글 없이 끝난 말 → `("miss", 말로 친 초, 둘레 소리보다 큰 dB)`. 소음을 말로 잘못 친 것인지는 방이 이 수로 가른다."""
        loud, rest = sorted(db for _w, v, db in self.past if v), sorted(db for _w, v, db in self.past if not v)
        over = loud[int(.9 * (len(loud) - 1))] - rest[len(rest) // 2] if loud and rest else 0
        return "miss", round(sum(v for _w, v in self.said) * WIN / RATE, 1), round(over)

    def cut(self, since):
        """사람이 말이 끝났다고 했다(「지금 보내기」) → 사건들. 말로 친 것이 없으면 최근 `since` 초의 소리를 받아쓴다 — 소음에 묻혀 말로 못 쳤을 때가
        이 단추가 가장 필요한 때다. 글이 없으면 `("none", 조용했나)` 다.
        방금 글로 끝난 말이 있으면 그것이 보내려던 말이다. 뒤에 남은 둘레 소리를 받아쓰면 헛글이 그 말에 붙으니 아무것도 안 끝낸다."""
        at, worded = self.ended
        fresh = self.clock - at < FRESH
        if fresh and worded:
            return [("none", False)]
        if self.turn.on:
            if not self.done:
                self._finish([])
            out = [self._tag(ev) for ev in self.turn.cut(self.text)]
        else:
            past, out, text = self.past[-max(1, int(min(since, 60) * RATE / WIN)):], [], ""
            db = sorted(d for _w, _v, d in past)
            if not db or db[int(.9 * (len(db) - 1))] < FAINT:
                out.append(("none", not fresh))         # 방금 말했는데 글이 없었던 것은 조용했던 것이 아니다
            else:
                wins = [w for w, _v, _d in past]
                text = self._better(self._read(self._open(), [*wins, self.np.zeros(int(PAD * RATE), self.np.float32)]), wins)
                if text:
                    out.append(self._tag(("end", text), wins))
        if not out or out[-1][0] == "voice":
            out.append(("none", False))
        self.past = []
        self._clear()
        return out

    def _window(self, win):
        turn, voiced = self.turn, self.vad.is_speech(win)
        if self.calm:                       # 둘 다 늘 부른다 — 앞 소리를 기억하는 판정이라 건너뛰면 어긋난다
            calm = self.calm.is_speech(win)
            self.sure.append(voiced)
            if not turn.on:
                del self.sure[:-KEEP]
            voiced = voiced or calm and sum(self.sure) < SURE
        self.clock += WIN / RATE
        power = float(self.np.dot(win, win)) / WIN
        self.levels.append(power)
        self.voiced += voiced
        self.past.append((win, voiced, 10 * math.log10(power + 1e-12)))
        del self.past[:-PAST]
        if len(self.said) <= HOLD:          # 하나 더 쥐어 넘친 말을 가린다
            self.said.append((win, voiced))
        if not turn.on:
            del self.said[:-KEEP]
        if turn.on and self.done and voiced and not self.text:
            # 글 없이 쉬었다가 이어 말한다. `Turn` 은 물은 적이 없어 `resume` 을 안 내니 여기서 다시 연다. 안 열면 이 말의 나머지가 통째로 빠진다
            self.done, ring = False, self.ring
            self.ring = []
            if ring:
                self._decode(ring)
        if turn.on and not self.done and turn.quiet(self.clock, voiced) >= call_turn.EARLY:
            self._finish([win])             # 묻기 직전에
        elif turn.on and not self.done:
            self._decode([win])
        else:
            self.ring.append(win)
            del self.ring[:-KEEP]
        out = [self._tag(ev) for ev in turn.feed(self.clock, voiced, self.text)]
        for ev in out:
            if ev == ("voice", True):
                self.stream = self._open()
            if ev in (("voice", True), ("resume",)):
                self.done, ring = False, self.ring
                self.ring = []
                self._decode(ring)
            elif ev == ("voice", False):
                if out[-1] is ev:           # 글이 있으면 뒤에 `end` 가 온다
                    out = [*out, self._missed()]
                self.past = []
                self._clear()
                self.ended = self.clock, out[-1][0] == "end"
        return out

    def feed(self, samples):
        """소리를 먹이고 사건을 차례로 낸다."""
        buf = self.np.concatenate([self.rest, samples])
        n = len(buf) // WIN * WIN
        self.rest = buf[n:]
        for at in range(0, n, WIN):
            yield from self._window(buf[at:at + WIN])

    def gauge(self):
        """`GAUGE` 초치가 찼으면 그 소리의 크기(dB)와 말로 친 초, 아니면 None. 소리도 글도 안 담는다."""
        if len(self.levels) * WIN / RATE < GAUGE:
            return None
        lv, voiced = sorted(self.levels), self.voiced
        self.levels, self.voiced = [], 0
        db = [round(10 * math.log10(lv[int(q * (len(lv) - 1))] + 1e-12)) for q in (0.1, 0.5, 0.9, 1)]
        return {"db": db, "voiced": round(voiced * WIN / RATE, 1)}


class Calm:
    """소음을 거른 소리로 보는 「사람 소리인가」. 먹먹한 소리(3.4kHz 위가 없다)에 지하철 소음이 끼면 앞의 판정은 스물에 열여섯을 놓치고 이것을 곁들이면 둘을 놓친다."""

    def __init__(self, hush, vad, np):
        self.hush, self.vad, self.np = hush, vad, np
        self.reset()

    def reset(self):
        self.hush.reset()
        self.vad.reset()
        self.rest, self.last = self.np.zeros(0, self.np.float32), False

    def is_speech(self, win):
        self.rest = self.np.concatenate([self.rest, self.np.asarray(self.hush.run(win, RATE).samples, self.np.float32)])
        while len(self.rest) >= WIN:
            self.last, self.rest = self.vad.is_speech(self.rest[:WIN]), self.rest[WIN:]
        return self.last


class Opus:
    """화면이 올린 Opus 패킷 → 16kHz 한 갈래."""

    def __init__(self, av, np):
        self.av, self.np = av, np
        self.codec = av.CodecContext.create("opus", "r")
        self.codec.sample_rate = 48000
        self.codec.layout = "mono"
        self.down = av.AudioResampler(format="flt", layout="mono", rate=RATE)

    def pcm(self, packets):
        out = []
        for p in packets:
            try:
                frames = self.codec.decode(self.av.Packet(p))
            except self.av.error.FFmpegError:
                continue                    # 패킷 하나(0.02초)를 건너뛴다
            out += [r.to_ndarray().reshape(-1) for f in frames for r in self.down.resample(f)]
        return self.np.concatenate(out) if out else self.np.zeros(0, self.np.float32)


CELLS = {"early": ("text", "u", "alt"), "end": ("text", "u", "alt"), "voice": ("on",), "miss": ("secs", "over"), "none": ("quiet",)}     # 사건에 딸린 값의 이름. 나머지는 글이다


class Ears(threading.Thread):
    """듣기 스레드. 줄에는 `(접속, 이름, 값)` 이 선다."""

    def __init__(self, models, fail):
        super().__init__(name="ears", daemon=True)
        self.models, self.fail, self.jobs, self.call = models, fail, queue.Queue(), 0
        self.came = 0.0                     # 지금 듣는 조각이 닿은 때

    def load(self):
        import av  # noqa: F401 — 없으면 통화 중이 아니라 여기서 틀어지게
        import numpy as np
        import sherpa_onnx
        conf = sherpa_onnx.VadModelConfig()
        conf.silero_vad.model = os.path.join(self.models, "silero_vad.onnx")
        # 이어짐과 끊김은 `Turn` 이 가른다. 여기서도 기다리면 그만큼 대답이 늦는다.
        conf.silero_vad.min_silence_duration = conf.silero_vad.min_speech_duration = WIN / RATE
        conf.sample_rate = RATE
        part = {k: os.path.join(self.models, "nemotron", f"{k}.int8.onnx") for k in ("encoder", "decoder", "joiner")}
        asr = sherpa_onnx.OnlineRecognizer.from_transducer(os.path.join(self.models, "nemotron", "tokens.txt"), num_threads=THREADS, **part)
        self.hearing = Hearing(sherpa_onnx.VadModel.create(conf), asr, np, self._second(sherpa_onnx), self._calm(sherpa_onnx, conf, np))
        # 첫 계산은 느리다. 통화의 첫 말이 그 값을 치르지 않게 빈 소리를 한 번 돌린다.
        self.hearing._read(self.hearing._open(), [np.zeros(RATE, np.float32)])
        self.hearing._better("", [np.zeros(RATE, np.float32)])

    # 아래 둘은 뒤에 더한 모델이다. 먼저 깔아 둔 관제소에는 없으니, 없으면 앞의 귀 하나로 듣는다.
    def _second(self, sherpa):
        model, tokens = (os.path.join(self.models, "sensevoice", n) for n in ("model.int8.onnx", "tokens.txt"))
        if not os.path.isfile(model):
            return None
        rec = sherpa.OfflineRecognizer.from_sense_voice(model, tokens, num_threads=THREADS, language="ko", use_itn=True)

        def hear(samples):
            stream = rec.create_stream()
            stream.accept_waveform(RATE, samples)
            rec.decode_stream(stream)
            return stream.result.text
        return hear

    def _calm(self, sherpa, vad, np):
        conf = sherpa.OnlineSpeechDenoiserConfig()
        conf.model.gtcrn.model = os.path.join(self.models, "gtcrn_simple.onnx")
        if not os.path.isfile(conf.model.gtcrn.model):
            return None
        conf.model.num_threads = 1
        return Calm(sherpa.OnlineSpeechDenoiser(conf), sherpa.VadModel.create(vad), np)

    def run(self):
        try:
            self.load()
        except Exception as e:
            return self.fail("듣기 모델을 못 올렸어요", e)
        import av
        import numpy as np
        line, opus, heard = None, None, 0.0
        while True:
            try:
                who, what, val = self.jobs.get(timeout=0.1)
            except queue.Empty:
                if line and not line.dead and self.hearing.turn.on and time.monotonic() - heard > STALL:
                    self.came = 0.0         # 조각이 안 와서 끝낸 말이다. 밀려 들은 것이 아니다
                    self.emit(line, np.zeros(RATE // 10, np.float32))
                continue
            try:
                if what == "open":
                    self.hearing.open(val["pause"])
                    line, opus, heard, self.call = who, Opus(av, np), time.monotonic(), val["call"]
                    who.up(val["call"], "ears")
                elif what == "close" and who is line:
                    line = None
                    self.hearing.drop()
                elif what == "fetch" and who is line and not line.dead:
                    line.send({"t": "pcm", "u": val, "call": self.call}, self.hearing.fetch(val))
                elif what == "forget" and who is line:
                    self.hearing.forget(val)
                elif what == "audio" and who is line and not line.dead:
                    heard, (packets, self.came) = time.monotonic(), val
                    self.emit(line, opus.pcm(packets))
                elif what == "cut" and who is line and not line.dead:
                    self.tell(line, self.hearing.cut(val))
            except Exception as e:          # 말 하나를 잃어도 통화는 잇는다
                note("듣다가 틀어졌다", e)
                on = self.hearing.turn.on
                self.hearing.reset(self.hearing.turn.pause)
                if on and line and line.call == self.call:      # 말 끝은 이제 안 온다. 말하는 중인 줄 알고 서 있지 않게 알린다
                    line.send({"t": "voice", "on": False, "call": self.call})
                if what == "cut" and line and line.call == self.call:
                    line.send({"t": "none", "quiet": False, "call": self.call})

    def tell(self, line, events):
        for ev in events:
            if line.call != self.call:      # 그사이 끊었거나 새로 열었다. 앞 통화의 말이 다음 통화로 새지 않는다
                return
            if ev[0] == "end" or ev[0] == "voice" and ev[1]:
                line.asked = True
            late = {"late": round(time.monotonic() - self.came, 2)} if ev[0] == "end" and self.came else {}      # 바쁜 PC 에서 밀려 들은 만큼
            line.send({"t": ev[0], **dict(zip(CELLS.get(ev[0], ("text",)), ev[1:])), **late, "call": self.call})

    def emit(self, line, samples):
        self.tell(line, self.hearing.feed(samples))
        if line.call != self.call:
            return
        got = self.hearing.gauge()
        if got:
            line.send({"t": "level", **got, "call": self.call})


# ---------- 읽기 ----------

def trim(wav, rate, np):
    """앞뒤의 빈 소리를 걷는다. 만든 소리는 앞에 0.4초, 뒤에 0.6초가 비어 있어 그대로 틀면 대답이 그만큼 늦다."""
    loud = np.flatnonzero(np.abs(wav) > 0.01)
    if not len(loud):
        return wav[:0]
    return wav[max(0, loud[0] - int(0.03 * rate)):loud[-1] + int(0.18 * rate)]


def ogg(wav, rate, av, np):
    """소리 → 48kHz 한 갈래 Ogg Opus. 파일이 아니라 메모리에 쓴다.

    길이를 Opus 한 칸(960)의 배수로 채워 한 덩이로 넣는다. 자투리를 그대로 넣으면 일곱에 하나꼴로 끝 표시가 든 소리보다 길어져
    엄격한 풀개(libsndfile)가 깨진 파일로 본다."""
    def frame(x, hz):
        f = av.AudioFrame.from_ndarray(np.ascontiguousarray(x, np.float32).reshape(1, -1), format="flt", layout="mono")
        f.sample_rate, f.pts = hz, 0
        return f
    up = av.AudioResampler(format="flt", layout="mono", rate=48000)
    wav = np.concatenate([f.to_ndarray().reshape(-1) for f in up.resample(frame(wav, rate)) + up.resample(None)])
    wav = np.concatenate([wav, np.zeros(-len(wav) % 960, np.float32)])
    out = io.BytesIO()
    with av.open(out, "w", format="ogg") as box:
        stream = box.add_stream("libopus", rate=48000, layout="mono")
        stream.bit_rate = 40000
        box.mux(stream.encode(frame(wav, 48000)))
        box.mux(stream.encode(None))
    return out.getvalue()


def faster(wav, rate, times, av, np):
    """높낮이는 두고 `times` 배 빠르게 한다(ffmpeg `atempo`)."""
    graph = av.filter.Graph()
    src = graph.add_abuffer(format="flt", sample_rate=rate, layout="mono", time_base=f"1/{rate}")
    tempo, out = graph.add("atempo", str(times)), graph.add("abuffersink")
    src.link_to(tempo)
    tempo.link_to(out)
    graph.configure()
    frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(wav, np.float32).reshape(1, -1), format="flt", layout="mono")
    frame.sample_rate, frame.pts = rate, 0
    src.push(frame)
    src.push(None)
    got = []
    while True:
        try:
            got.append(out.pull().to_ndarray().reshape(-1))
        except (av.error.EOFError, av.error.BlockingIOError):
            return np.concatenate(got)


class Mouth(threading.Thread):
    """읽기 스레드. `hush` 는 줄에 선 것과 지금 만드는 것을 함께 버린다."""

    def __init__(self, models, fail):
        super().__init__(name="mouth", daemon=True)
        self.models, self.fail, self.jobs, self.turn = models, fail, queue.Queue(), 0
        self.kept, self.manner = {}, None       # 미리 만든 첫머리의 소리, 그 목소리와 빠르기

    def hush(self):
        self.turn += 1

    def load(self):
        from supertonic import TTS
        self.tts = TTS(model="supertonic-3", model_dir=os.path.join(self.models, "supertonic-3"), auto_download=False,
                       intra_op_num_threads=THREADS)
        self.voices = {}
        self.sound("네.", VOICE, 1.0, STEPS[0])

    def voice(self, name):
        if name not in self.tts.voice_style_names:
            name = VOICE
        if name not in self.voices:
            self.voices[name] = self.tts.get_voice_style(name)
        return self.voices[name]

    def sound(self, text, voice, rate, steps):
        """문장 하나 → Ogg Opus. 읽을 글자가 없으면 빈 바이트."""
        import av
        import numpy as np
        bad = self.tts.model.text_processor.validate_text(text)[1]
        text = "".join(" " if c in bad else c for c in text).strip()
        if not any(c.isalnum() for c in text):
            return b""
        # 모델은 빠르게 읽으라면 짧은 문장을 빠뜨린다 — 48문장 글자 틀림 1.0배 2%, 1.25배 14%(빈 소리 3), 1.5배 38%(11). 1.0배로 만들어 `atempo` 로 빨리하면 5%, 6%, 빈 소리 0.
        wav, _secs = self.tts.synthesize(text, self.voice(voice), lang="ko", total_steps=steps, speed=max(0.7, 1.05 * min(1.0, rate)))
        wav = trim(np.asarray(wav).reshape(-1), self.tts.sample_rate, np)
        if rate > 1.0 and len(wav):
            try:
                wav = faster(wav, self.tts.sample_rate, rate, av, np)
            except Exception as e:          # 1.0배로라도 들려준다
                note("빠르게 못 만들었다", e)
        return ogg(wav, self.tts.sample_rate, av, np) if len(wav) else b""

    def keep(self, text, conf):
        """첫머리 하나를 미리 만든다. 못 만들었으면 빈 소리로 적어 되풀이하지 않는다 — 그 말은 그때 만든다."""
        try:
            self.kept[text] = self.sound(text, conf["voice"], conf["rate"], STEPS[1])
            if not self.kept[text]:
                note("첫머리의 소리가 비었다")
        except Exception as e:
            note("첫머리를 못 만들었다", e)
            self.kept[text] = b""

    def hum(self, line, conf):
        if self.kept.get(HUM) and not line.dead:
            line.send({"t": "hum", "call": conf["call"]}, self.kept[HUM])

    def word(self, line, head):
        """통화 밖의 한 마디(`call_link.Engine.sound`). `hush` 와 `open` 이 버리지 않는다. 못 만들었으면 빈 소리다."""
        if line.dead:
            return
        try:
            data = self.sound(str(head.get("text") or ""), str(head.get("voice") or VOICE), _num(head.get("rate"), 0.5, 2.0, 1.0), STEPS[1])
        except Exception as e:
            note("한 마디를 못 만들었다", e)
            data = b""
        line.send({"t": "word", "n": head.get("n")}, data)

    def run(self):
        try:
            self.load()
        except Exception as e:
            return self.fail("읽는 모델을 못 올렸어요", e)
        conf, last, owner = {"call": 0, "voice": VOICE, "rate": 1.0}, None, None
        while True:
            ahead = next((x for x in HEADS if x not in self.kept), None) if owner and not owner.dead and not owner.asked else None
            try:
                turn, line, what, val = self.jobs.get(block=ahead is None)
            except queue.Empty:                 # 시킨 일이 없다. 다음 첫머리 하나를 만들어 둔다
                self.keep(ahead, conf)
                if ahead == HUM:
                    self.hum(owner, conf)
                continue
            if what == "open":
                conf, last, owner = val, None, line
                try:
                    self.voice(val["voice"])
                except Exception as e:
                    note("목소리를 못 올렸다", e)
                if self.manner != (val["voice"], val["rate"]):
                    self.kept, self.manner = {}, (val["voice"], val["rate"])
                line.up(val["call"], "mouth")
                self.hum(line, conf)
                continue
            if what == "word":
                self.word(line, val)
                continue
            if turn != self.turn or line.dead:
                continue
            text = str(val.get("text") or "")
            try:
                data = self.kept.get(text) or self.sound(text, conf["voice"], conf["rate"], STEPS[val.get("id") == last])
            except Exception as e:          # 소리 없이 글만 뜬다. 빈 소리로 알려 콘솔이 안 기다리게 한다
                note("읽다가 틀어졌다", e)
                data = b""
            last = val.get("id")
            if turn == self.turn:
                line.send({"t": "sound", "id": val.get("id"), "i": val.get("i"), "call": conf["call"]}, data)
                line.asked = False


# ---------- 소켓 ----------

def _num(v, low, high, default):
    try:
        return min(high, max(low, float(v)))
    except (TypeError, ValueError):
        return default


class Door:
    """콘솔이 붙는 소켓 하나와 그 끝 — 접속은 한 번에 하나, 통화가 없으면 스스로 끝난다. 통화 엔진과 다시 듣기(`call_again`)가 함께 쓴다.
    쓰는 쪽은 `start`(스레드를 띄운다)와 `job`(틀 하나), `close`(접속이 끊겼다)를 준다."""
    who = "call-engine"

    def __init__(self, path, idle):
        self.path, self.idle = path, idle
        self.broken = None                  # 모델을 못 올린 까닭. 붙어 있는 접속과 다음 접속에 `bad` 로 알리고 끝난다
        self.wake_r, self.wake_w = os.pipe()

    def note(self, what, err=None):
        note(what, err, self.who)

    def fail(self, why, err=None):
        self.note(why, err)
        self.broken = why
        os.write(self.wake_w, b"x")

    def listen(self):
        """소켓을 연다. 이미 산 엔진이 있으면 None — 둘이 뜨면 뒤엣것이 물러난다."""
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.connect(self.path)
                return None
            except OSError:
                pass
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass
        door = socket.socket(socket.AF_UNIX)
        mask = os.umask(0o177)              # 만든 뒤에 권한을 바꾸면 그 사이가 열린다
        try:
            door.bind(self.path)
        finally:
            os.umask(mask)
        door.listen(4)
        return door

    def serve(self):
        door = self.listen()
        if door is None:
            self.note("이미 떠 있다")
            return 0
        inode = os.stat(self.path).st_ino
        self.start()
        line = rfile = None
        since, alive = time.monotonic(), True
        try:
            while alive:
                if line and line.call:
                    since = time.monotonic()
                left = since + self.idle - time.monotonic()
                if left <= 0:
                    self.note("통화가 없어 끝난다")
                    return 0
                ready = select.select([door, self.wake_r] + ([line.sock] if line else []), [], [], left)[0]
                if self.broken:
                    if not line and door in ready:
                        line = Line(door.accept()[0])
                    if line:
                        line.send({"t": "bad", "why": self.broken})
                    return 1
                # 붙은 접속부터 본다 — 앞 접속이 끊긴 것과 새 접속이 함께 와 있으면, 새것부터 볼 때 산 사람 없는 통화 탓에 돌려보낸다
                if line and line.sock in ready:
                    try:
                        got = call_wire.read(rfile)
                    except (OSError, ValueError) as e:
                        self.note("틀을 못 읽었다", e)
                        got = None
                    if got is None:
                        line.dead = True
                        self.close(line)
                        rfile.close()
                        line.sock.close()
                        line, since = None, time.monotonic()
                    else:
                        alive, since = self.job(line, *got), time.monotonic()
                elif door in ready:
                    sock = door.accept()[0]
                    if line:                # 접속은 한 번에 하나
                        Line(sock).send({"t": "bad", "why": "다른 통화가 쓰고 있어요"})
                        sock.close()
                    else:
                        line, rfile = Line(sock), sock.makefile("rb", buffering=0)
                        since = time.monotonic()
            return 0
        finally:
            door.close()
            try:
                if os.stat(self.path).st_ino == inode:      # 그사이 다음 엔진이 새로 열었으면 그것은 남긴다
                    os.unlink(self.path)
            except OSError:
                pass


class Engine(Door):
    def __init__(self, models, path, *, idle=IDLE, ears=Ears, mouth=Mouth):
        super().__init__(path, idle)
        self.ears, self.mouth = ears(models, self.fail), mouth(models, self.fail)

    def start(self):
        self.ears.start()
        self.mouth.start()

    def job(self, line, head, data):
        """콘솔이 보낸 틀 하나. False 면 엔진을 끝낸다."""
        t = head.get("t")
        if t == "audio" and line.call:
            try:
                self.ears.jobs.put((line, "audio", (call_wire.packets(data), time.monotonic())))
            except ValueError as e:
                note("소리 조각이 깨졌다", e)
        elif t == "cut" and line.call:
            self.ears.jobs.put((line, "cut", _num(head.get("since"), 0.0, 60.0, 10.0)))
        elif t in ("fetch", "forget") and line.call:
            us = head.get("u")
            self.ears.jobs.put((line, t, [u for u in us if type(u) is int] if isinstance(us, list) else []))
        elif t == "say" and line.call:
            self.mouth.jobs.put((self.mouth.turn, line, "say", head))
        elif t == "hush":
            self.mouth.hush()
        elif t == "word":           # 통화가 없어도 된다
            self.mouth.jobs.put((self.mouth.turn, line, "word", head))
        elif t == "open":
            self.mouth.hush()
            line.opened += 1
            line.call = line.opened
            conf = {"call": line.call, "pause": _num(head.get("pause"), 0.3, 5.0, 0.9), "voice": str(head.get("voice") or VOICE),
                    "rate": _num(head.get("rate"), 0.5, 2.0, 1.0)}
            self.ears.jobs.put((line, "open", conf))
            self.mouth.jobs.put((self.mouth.turn, line, "open", conf))
        elif t == "close":
            self.close(line)
        return t != "quit"

    def close(self, line):
        line.call = 0
        self.mouth.hush()
        self.ears.jobs.put((line, "close", None))


def main(argv=None):
    ap = argparse.ArgumentParser(description="통화 엔진")
    ap.add_argument("--models", default=MODELS)
    ap.add_argument("--sock", default=sock_path())
    ap.add_argument("--idle", type=float, default=IDLE)
    a = ap.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    code = Engine(a.models, a.sock, idle=a.idle).serve()
    sys.stderr.flush()
    os._exit(code)          # 계산하던 모델 스레드를 기다리지 않는다(onnxruntime 의 뒷정리가 그 스레드와 부딪힌다)


if __name__ == "__main__":
    main()
