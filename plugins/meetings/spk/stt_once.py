"""음성 메시지 한 건 받아쓰기(이슈 #20346) — venv 파이썬 전용 진입점. `python -m spk.stt_once <소리 파일>`.

stdout 에 `{"text": …}` JSON 한 줄만 낸다. 시각 표기는 없고 말이 없으면 빈 글이다. 회의 전사(`transcribe.transcribe`)와
모델은 같고 출력 꼴과 스레드 수가 다르다. 소리를 먼저 풀어 보고, 못 풀면 모델을 올리지 않고 종료 코드 `BAD_AUDIO` 로 끝난다.
부르는 쪽은 콘솔의 `sttdoor`."""
import json
import sys

from spk import transcribe

CPU_THREADS = 8
BAD_AUDIO = 3
RATE = 16000        # `decode_audio` 가 내는 초당 표본 수
SLACK = 0.4         # 초. 토막 시각의 오차 몫 — 정말로 한 「네, 안녕하세요.」가 0.36초로 선다. 안 더하면 짧은 말이 다 걸린다
FAST = 9.0          # 초당 글자. 넘는 토막은 다시 듣고, 떼어 들어도 넘으면 버린다 — 실측(이슈 #20801): 말은 7.9까지, 지어낸 토막은 10.5부터
LATIN = 0.4         # 로마자 한 자를 치는 값 — 영어는 한 음절에 두세 글자라 한글과 같이 세면 빠른 영어 낱말이 걸린다


class BadAudio(Exception):
    pass


def too_fast(segment, seconds):
    """토막이 초당 `FAST` 글자보다 빠른가 — 소리에 없는 말은 사람이 낼 수 없는 빠르기로 선다. 끝 시각은 소리보다 뒤일 수 있어 소리
    길이 `seconds` 로 자른다. 되풀이한 글인지는 보지 않는다 — 사람이 정말로 되풀이한 말도 있다."""
    letters = sum(LATIN if c.isascii() and c.isalpha() else c.isalnum() for c in segment.text)
    return letters > FAST * (max(0.0, min(segment.end, seconds) - segment.start) + SLACK)


def doubted(segments, seconds):
    """(토막, 다시 들을까) — 너무 빠른 토막과, 그 끝에서 시작한 다음 창(`seek`)의 토막들. 창은 앞 토막의 끝 시각에서 시작하고 앞 글을
    물려받아, 앞이 지어낸 말이면 함께 어긋난다."""
    before, lost = None, None       # 바로 앞 토막이 너무 빨랐으면 그 창, 어긋난 창
    for s in segments:
        if before is not None and s.seek != before:
            lost = s.seek
        fast = too_fast(s, seconds)
        before = s.seek if fast else None
        yield s, fast or s.seek == lost


def transcribe_text(path):
    """문장 가운데서 끊긴 녹음은 모델이 앞 문장을 되풀이해 끝을 채울 때가 있다. 그런 토막은 그 소리만 떼어 다시 받아쓴다 — 앞 문장이
    곁에 없으면 베낄 것이 없다. 다시 해도 너무 빠르면 버린다. 라이브러리의 되풀이 막이를 켜지 않는 까닭은 MEETINGS.md 에 있다."""
    from faster_whisper import WhisperModel, decode_audio
    try:
        audio = decode_audio(path)
    except Exception as e:  # noqa: BLE001 — 코덱마다 던지는 것이 다르고 모두 「못 푼다」다
        raise BadAudio(f"{type(e).__name__}: {e}") from e
    model = WhisperModel(transcribe.MODEL, device="cpu", compute_type="int8", cpu_threads=CPU_THREADS)

    def write(sound):
        return model.transcribe(sound, language="ko", vad_filter=True)[0]

    texts, start = [], None         # start — 잇달아 다시 들을 토막들이 시작한 때(초)
    for s, again in [*doubted(write(audio), len(audio) / RATE), (None, False)]:
        if again:
            start = s.start if start is None else start
            continue
        if start is not None:
            piece = audio[int(start * RATE):int(s.start * RATE) if s else len(audio)]
            texts += [p.text for p in write(piece) if not too_fast(p, len(piece) / RATE)]
            start = None
        if s:
            texts.append(s.text)
    return " ".join(word for t in texts for word in t.split())


def main(argv):
    if len(argv) != 1:
        print("사용법: python -m spk.stt_once <소리 파일>", file=sys.stderr)
        return 2
    try:
        text = transcribe_text(argv[0])
    except BadAudio as e:
        print(e, file=sys.stderr)
        return BAD_AUDIO
    # ASCII 로 낸다 — 유닛의 로케일이 무엇이든 stdout 인코딩에 걸리지 않는다.
    print(json.dumps({"text": text}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
