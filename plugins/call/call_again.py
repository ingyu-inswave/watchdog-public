"""맡기는 말 다시 듣기(이슈 #20871) — 통화 엔진이 쥐고 있던 말의 소리를 큰 받아쓰기 모델로 정확히 옮긴다. 통화의 첫마디 뒤에 콘솔이 따로 띄우는 프로세스다.

    <관제소 홈>/call-venv/bin/python <관제소>/plugins/call/call_again.py [--models 폴더] [--sock 자리]

통화 엔진과 나눈 까닭은 셋이다. 이 모델이 메모리를 넘겨 죽어도 통화는 이어지고, 엔진보다 낮은 우선권을 받고, 안 깔린 관제소의 통화가 그대로다.
소켓과 끝내기는 엔진의 것(`call_engine.Door`)을 쓴다. 콘솔이 `hear`(번호, 힌트, 소리)를 보내면 `text`(번호, 글)가 차례로 온다. 못 옮겼으면 글이 null 이다.

받은 소리와 글은 어디에도 쓰지 않는다. venv 의 것(numpy·faster_whisper)은 함수 안에서만 import 한다."""
import argparse
import os
import queue
import signal
import sys
import threading

import call_engine
import call_turn

RATE = call_engine.RATE
THREADS = 8
PIECE = 28            # 모델은 30초씩 듣는다. 더 긴 소리는 이 안의 가장 조용한 데서 나눈다. 안 나누면 30초에서 낱말이 잘린다
FRAMES, NARROW, TAIL = 100, 20, 3      # 모델이 1초를 보는 칸 수 · 아무리 짧은 말에도 보는 초 · 말 뒤에 남기는 빈 초(`window`)
FULL = 30 * FRAMES
LEFT = 5              # 나눈 뒤에 남는 조각은 이보다 길다. 조각이 말 뒤의 빈 소리뿐이면 모델이 「감사합니다」 같은 헛글을 적는다
# 이것을 넘으면 못 들은 것이다. 빈 소리는 -0.9~-0.7, 소음은 힌트의 낱말을 되풀이해 26 이 나왔고, 말은 0dB 소음에서도 -0.3 과 1.6 안쪽이었다
DOUBT, REPEAT = -0.7, 2.4
# 관제소에서만 쓰는 낱말. 방이 이슈 제목과 통화 담당 이름 뒤에 붙여 힌트로 준다. 모델은 힌트의 뒤쪽 223토큰만 본다
WORDS = ("관제소, 통화, 세션, 이슈, 머지 큐, 워크트리, 결정 카드, 합격선, 판, 배포, 백업, 커밋, 브랜치, 리포트, 회의록, 시안, 설계서, 계획서, 하네스, "
         "플러그인, 조수, 이슈 조정자, 인계, 확인자, 게이트, 짧은 점검, 전체 시험")


def models():
    return os.path.join(call_engine.MODELS, "turbo")


def mark():
    """`call-install` 이 라이브러리와 모델을 다 갖추고 쓰는 표식. venv 안에 두어 venv 를 새로 만들면 함께 없어진다."""
    return os.path.join(call_engine.VENV, "again-ready")


def installed():
    """다시 듣기가 깔렸나. 엔진의 `installed` 와 따로다 — 이것 없이 깔아 둔 관제소도 통화는 된다. 싸다."""
    return os.access(call_engine.PYTHON, os.X_OK) and os.path.isfile(mark()) and os.path.isfile(os.path.join(models(), "model.bin"))


def sock_path():
    return call_engine.sock_path()[:-len(".sock")] + "-again.sock"


def pieces(wav, np):
    """`PIECE` 초보다 긴 소리를 조용한 데서 나눈다."""
    out, most, hop = [], PIECE * RATE, RATE // 10
    while len(wav) > most:
        part = wav[most // 2:min(most, len(wav) - LEFT * RATE)]
        loud = np.convolve([float(np.dot(p, p)) for p in part[:len(part) // hop * hop].reshape(-1, hop)], np.ones(3), "valid")
        at = most // 2 + int(loud.argmin()) * hop + hop * 3 // 2
        out.append(wav[:at])
        wav = wav[at:]
    return [*out, wav]


def window(samples):
    """모델이 볼 칸 수. 그냥 두면 5초 말도 빈 소리를 채워 30초로 계산해, 바쁜 PC 에서는 글이 늘 맡긴 뒤에야 왔다.
    더 좁히면 더 빠르지만 20초 밑으로는 내리지 마라 — 10초는 빠르고 뭉갠 말을 더 틀리고 빈 소리에 헛글을 적었고, 15초는 「백업」을 「100억」으로 들었다."""
    return min(FULL, max(NARROW, -(-samples // RATE) + TAIL) * FRAMES)


class Ear(threading.Thread):
    """옮기는 스레드. 줄에는 `(접속, 번호, 힌트, 소리)` 가 선다."""

    def __init__(self, models, fail):
        super().__init__(name="again", daemon=True)
        self.models, self.fail, self.jobs = models, fail, queue.Queue()

    def load(self):
        os.environ["HF_HUB_OFFLINE"] = "1"      # 파일이 빠졌으면 받으러 나가지 말고 여기서 진다
        from faster_whisper import WhisperModel

        class Narrow(WhisperModel):
            frames = FULL

            def encode(self, features):         # faster_whisper 의 `chunk_length` 는 소리만 자르고 다시 30초로 채운다
                return super().encode(features[..., :self.frames])

        self.model = Narrow(self.models, device="cpu", compute_type="int8", cpu_threads=THREADS)

    def text(self, pcm, hint):
        """소리 → 글. 한 조각이라도 믿을 수 없으면 빈 글이다 — 반만 맞는 글이 「정확한 글」로 앞의 글을 덮으면 안 된다.
        온도는 0 하나다. 모델이 스스로 되풀이해 고치게 두면 소음 5초에 20초가 걸리고, 글도 지어낸 것이었다."""
        import numpy as np
        wav = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768
        said = []
        for part in pieces(wav, np):
            near = window(len(part))
            got = self._hear(part, near, hint)
            if got is None and near < FULL:
                got = self._hear(part, FULL, hint)      # 좁게 보면 말의 시작 자리에 따라 가끔 맞는 글을 되풀이한다. 넓게 보면 같은 소리를 바로 듣는다
            if got is None:
                return ""
            said += got
        return call_turn.clean(" ".join(said))

    def _hear(self, part, frames, hint):
        """조각 하나의 글들, 믿을 수 없으면 None."""
        self.model.frames = frames
        out = []
        for seg in self.model.transcribe(part, language="ko", beam_size=1, without_timestamps=True, temperature=0.0, initial_prompt=hint or None)[0]:
            if seg.avg_logprob < DOUBT or seg.compression_ratio > REPEAT:
                return None
            out.append(seg.text)
        return out

    def run(self):
        try:
            self.load()
        except Exception as e:
            return self.fail("다시 듣는 모델을 못 올렸어요", e)
        while True:
            line, n, hint, pcm = self.jobs.get()
            if line.dead:
                continue
            try:
                text = self.text(pcm, hint)
            except Exception as e:
                call_engine.note("옮기다 틀어졌다", e, Again.who)
                text = None
            line.send({"t": "text", "n": n, "text": text})


class Again(call_engine.Door):
    who = "call-again"

    def __init__(self, models, path, *, idle=call_engine.IDLE, ear=Ear):
        super().__init__(path, idle)
        self.ear = ear(models, self.fail)

    def start(self):
        self.ear.start()

    def job(self, line, head, data):
        """콘솔이 보낸 틀 하나. `open` 과 `close` 사이에는 할 일이 없어도 안 끝난다."""
        t = head.get("t")
        if t == "hear":
            self.ear.jobs.put((line, head.get("n"), str(head.get("hint") or ""), data[:len(data) // 2 * 2]))
        elif t == "open":
            line.call = 1
        elif t == "close":
            self.close(line)
        return t != "quit"

    def close(self, line):
        line.call = 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="맡기는 말 다시 듣기")
    ap.add_argument("--models", default=models())
    ap.add_argument("--sock", default=sock_path())
    ap.add_argument("--idle", type=float, default=call_engine.IDLE)
    a = ap.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    code = Again(a.models, a.sock, idle=a.idle).serve()
    sys.stderr.flush()
    os._exit(code)          # 계산하던 모델 스레드를 기다리지 않는다


if __name__ == "__main__":
    main()
