"""타워 전사 — faster-whisper large-v3-turbo 로 회의 음성 → 삼성 STT 형식 txt.

왜 turbo 인가: 같은 회의 실측에서 large-v3 품질 근접·비용 1/3(RTF 0.26 —
evidence/2026-08-11-whisper-ab/ALTERNATIVES.md). **다만 그 0.26 은 벤치값이고
운영 RTF 는 그보다 나쁘며 일정하지도 않다** — 0.324(4620초 음원 → 1496초,
2026-09-15)와 0.479(9176초 → 4396초, 2026-09-17)가 실측이다. 0.26 으로 타임아웃을
잡았다가 2시간 넘는 녹음에서 무너진 게 이슈 #644 다. 긴 녹음의 소요는 RTF
외삽이 아니라 실측으로 잡아라. 출력은 삼성 STT 와 같은
"MM:SS\\n본문" 블록 형식 — 하류(회의록 정리·화자 매칭 _raw_blocks)가 무변경.
m4a 는 faster-whisper 가 직접 읽는다(PyAV) — ffmpeg 사전 변환 불필요."""

import re
import time

MODEL = "large-v3-turbo"
BLOCK_LEN = 20.0    # 초. 읽기 단위 블록 상한
GAP = 2.0           # 초. 이 이상 침묵이면 새 블록
BEAT_S = 300        # 초. 나아가고 있다고 알리는 사이


def _ts(sec):
    s = int(sec)
    if s >= 3600:
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60:02d}:{s % 60:02d}"


def beating(segments, beat, every=BEAT_S):
    """세그먼트를 그대로 흘리며 `every` 초마다 `beat()` 를 부른다 — 세그먼트가 나와야 부르니 멎은 전사는 나아가는 것으로 안 보인다."""
    last = time.monotonic()
    for s in segments:
        if time.monotonic() - last >= every:
            beat()
            last = time.monotonic()
        yield s


def format_blocks(segments, block_len=BLOCK_LEN, gap=GAP):
    """whisper 세그먼트 → 삼성 형식 텍스트. 인접 세그먼트를 블록으로 묶는다."""
    blocks = []      # (start, [texts])
    prev_end = None
    for s in segments:
        txt = s.text.strip()
        if not txt:
            continue
        new = (not blocks
               or (prev_end is not None and s.start - prev_end > gap)
               or s.end - blocks[-1][0] > block_len)
        if new:
            blocks.append((s.start, [txt]))
        else:
            blocks[-1][1].append(txt)
        prev_end = s.end
    return "\n\n".join(f"{_ts(st)}\n{' '.join(txts)}" for st, txts in blocks)


def plain(text):
    """`format_blocks` 의 글에서 시각 줄을 뺀 것 — 블록마다 한 줄. 화자를 맞출 일이 없고 사람이 그대로 읽는 글(바로 녹음)에 쓴다."""
    return re.sub(r"(\A|\n\n)\d+(?::\d\d){1,2}\n", lambda m: m[1][:1], text)


def transcribe(audio_path, beat=None):
    """음성 파일 → 삼성 형식 txt. (호출자는 venv python — faster-whisper 필요) `beat` 은 글이 나오는 동안 5분마다 부른다."""
    from faster_whisper import WhisperModel
    model = WhisperModel(MODEL, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(audio_path, language="ko", vad_filter=True)
    return format_blocks(beating(segments, beat) if beat else segments)
