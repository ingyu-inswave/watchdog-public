"""음성 메시지 한 건 받아쓰기(이슈 #20346) — venv 파이썬 전용 진입점. `python -m spk.stt_once <소리 파일>`.

stdout 에 `{"text": …}` JSON 한 줄만 낸다. 시각 표기는 없고 말이 없으면 빈 글이다. 회의 전사(`transcribe.transcribe`)와
모델은 같고 출력 꼴과 스레드 수가 다르다. 소리를 먼저 풀어 보고, 못 풀면 모델을 올리지 않고 종료 코드 `BAD_AUDIO` 로 끝난다.
부르는 쪽은 콘솔의 `sttdoor`."""
import json
import sys

from spk import transcribe

CPU_THREADS = 8
BAD_AUDIO = 3


class BadAudio(Exception):
    pass


def transcribe_text(path):
    from faster_whisper import WhisperModel, decode_audio
    try:
        audio = decode_audio(path)
    except Exception as e:  # noqa: BLE001 — 코덱마다 던지는 것이 다르고 모두 「못 푼다」다
        raise BadAudio(f"{type(e).__name__}: {e}") from e
    model = WhisperModel(transcribe.MODEL, device="cpu", compute_type="int8", cpu_threads=CPU_THREADS)
    segments, _info = model.transcribe(audio, language="ko", vad_filter=True)
    return " ".join(word for s in segments for word in s.text.split())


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
