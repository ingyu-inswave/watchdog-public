"""`spk/stt_once.py`(이슈 #20346) — 가짜 `faster_whisper` 로 모델 인자와 출력 꼴만 잰다."""
import json
import sys
import types

import pytest

from spk import stt_once
from spk import transcribe as tr

SOUND = range(16000 * 8)       # 8초 — 코드는 길이만 본다


class _Seg:
    def __init__(self, text, start=0.0, end=8.0, seek=0):
        self.text, self.start, self.end, self.seek = text, start, end, seek


@pytest.fixture
def engine(monkeypatch):
    """첫 받아쓰기는 `texts`, 그 뒤 토막 받아쓰기는 `calls["pieces"]` 를 앞에서부터 하나씩 낸다. 글이나 `_Seg` 를 담는다."""
    calls = {"pieces": [], "sounds": []}
    texts = []

    class WhisperModel:
        def __init__(self, name, **kw):
            calls["model"] = (name, kw)

        def transcribe(self, sound, **kw):
            rows = calls["pieces"].pop(0) if calls["sounds"] else texts
            calls["sounds"].append((sound[0] / 16000 if sound else None, len(sound) / 16000))
            calls["kw"] = kw
            return (r if isinstance(r, _Seg) else _Seg(r) for r in rows), None

    fake = types.ModuleType("faster_whisper")
    fake.WhisperModel = WhisperModel
    fake.decode_audio = lambda path: SOUND
    monkeypatch.setitem(sys.modules, "faster_whisper", fake)
    return calls, texts


def test_one_json_line_without_timestamps(engine, capsys):
    calls, texts = engine
    texts[:] = [" 첫 문장.", "   ", " 둘째\n문장 "]
    assert stt_once.main(["/x/a.webm"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert json.loads(out) == {"text": "첫 문장. 둘째 문장"}
    assert calls["model"] == (tr.MODEL, {"device": "cpu", "compute_type": "int8", "cpu_threads": 8})
    assert calls["sounds"] == [(0, 8)] and calls["kw"] == {"language": "ko", "vad_filter": True}


def test_only_the_impossible_part_is_written_again(engine):
    """실측 — 7.6초에서 끊은 낭독. 1.5초 토막에 되풀이한 문장이 들고, 남은 0.3초에서 같은 말이 또 나온다. 끝 시각은 소리보다 뒤다."""
    calls, texts = engine
    texts[:] = [_Seg(" 단말 운영 관리의 일은 정의, 배정, 발행 3단계입니다.", 0.14, 5.18),
                _Seg(" 먼저 메뉴 관리에서 단말 운영 관리의 일은 정의, 배정, 발행 3단계입니다.", 6.0, 7.5),
                _Seg(" 단말 운영 관리에서 단말 운영 관리입니다.", 7.5, 37.26)]
    calls["pieces"] = [[_Seg(" 먼저 메뉴 관리에서", 0.0, 1.9)]]
    assert stt_once.transcribe_text("/x/a.webm") == "단말 운영 관리의 일은 정의, 배정, 발행 3단계입니다. 먼저 메뉴 관리에서"
    assert calls["sounds"] == [(0, 8), (6, 2)]
    assert calls["kw"] == {"language": "ko", "vad_filter": True}


def test_a_part_in_the_middle_ends_where_the_next_words_start(engine):
    calls, texts = engine
    texts[:] = [_Seg(" 앞말.", 0.0, 2.0), _Seg(" 회의를 시작합니다. 회의를 시작합니다.", 2.0, 3.0), _Seg(" 뒷말.", 4.0, 8.0)]
    calls["pieces"] = [[_Seg(" 회의를", 0.0, 1.0)]]
    assert stt_once.transcribe_text("/x/a.webm") == "앞말. 회의를 뒷말."
    assert calls["sounds"] == [(0, 8), (2, 2)]


def test_the_window_led_by_an_impossible_part_goes_with_it(engine):
    """실측 — 끊은 뒤 침묵이 이어지면 다음 창이 지어낸 말로 시작하고, 그 토막은 침묵까지 늘어나 빠르기로는 안 보인다. 그다음 창은 믿는다."""
    calls, texts = engine
    texts[:] = [_Seg(" 앞말.", 0.0, 2.0), _Seg(" 먼저 단말 운영 관리의 일은 정의, 배정, 발행입니다.", 2.0, 3.0),
                _Seg(" 단말 운영 관리입니다.", 3.0, 6.0, seek=300), _Seg(" 네.", 6.0, 6.5, seek=300), _Seg(" 뒷말.", 7.0, 8.0, seek=700)]
    calls["pieces"] = [[_Seg(" 먼저 단말", 0.0, 1.0)]]
    assert stt_once.transcribe_text("/x/a.webm") == "앞말. 먼저 단말 뒷말."
    assert calls["sounds"] == [(0, 8), (2, 5)]


def test_an_impossible_part_past_the_end_has_no_sound(engine):
    calls, texts = engine
    texts[:] = [_Seg(" 이제 정해야 될까?", 0.0, 8.0), _Seg(" 감사합니다.", 8.0, 38.0, seek=800)]
    calls["pieces"] = [[]]
    assert stt_once.transcribe_text("/x/a.webm") == "이제 정해야 될까?"
    assert calls["sounds"] == [(0, 8), (None, 0)]


def test_a_part_still_impossible_is_dropped(engine):
    calls, texts = engine
    texts[:] = [_Seg(" 회의를 시작합니다.", 0.0, 7.5), _Seg(" 다음 영상에서 만나요.", 7.5, 37.1)]
    calls["pieces"] = [[_Seg(" 시청해 주셔서 감사합니다.", 0.0, 30.0)]]
    assert stt_once.transcribe_text("/x/a.webm") == "회의를 시작합니다."


@pytest.mark.parametrize("seg", [
    _Seg(" 정의, 배정, 발행. 정의, 배정, 발행. 정의, 배정, 발행.", 0.0, 6.0),     # 정말로 되풀이한 말
    _Seg(" 고객사 요청에 따라 수집한 에러 중에서 사용자 정의 에러라는 요청을", 0.0, 2.8),     # 빠른 말(초당 10자)
    _Seg(" Enterprise Application Integration 설정", 0.0, 2.0),                  # 로마자는 한 음절에 여러 글자다
    _Seg(" 네, 안녕하세요.", 3.0, 3.36),                                         # 짧은 말은 시각이 거칠다(실측)
    _Seg(" 그리고 어떻게 해요?", 3.0, 3.7),                                      # 실측 — 다시 들으면 다른 말이 된다
])
def test_said_words_are_kept(engine, seg):
    calls, texts = engine
    texts[:] = [seg]
    assert stt_once.transcribe_text("/x/a.webm") == seg.text.strip()
    assert len(calls["sounds"]) == 1


def test_silence(engine, capsys):
    assert stt_once.main(["/x/a.webm"]) == 0
    assert json.loads(capsys.readouterr().out) == {"text": ""}


def test_wrong_arguments(engine, capsys):
    assert stt_once.main([]) == 2
    assert capsys.readouterr().out == ""


def test_broken_audio_ends_before_the_model_loads(engine, monkeypatch, capsys):
    calls, _texts = engine

    def boom(_path):
        raise ValueError("Invalid data")
    monkeypatch.setattr(sys.modules["faster_whisper"], "decode_audio", boom)
    assert stt_once.main(["/x/a.webm"]) == stt_once.BAD_AUDIO
    got = capsys.readouterr()
    assert got.out == "" and "Invalid data" in got.err and "model" not in calls
