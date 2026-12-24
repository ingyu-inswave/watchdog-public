"""`spk/stt_once.py`(이슈 #20346) — 가짜 `faster_whisper` 로 모델 인자와 출력 꼴만 잰다."""
import json
import sys
import types

import pytest

from spk import stt_once
from spk import transcribe as tr


class _Seg:
    def __init__(self, text):
        self.text = text


@pytest.fixture
def engine(monkeypatch):
    calls = {}
    texts = []

    class WhisperModel:
        def __init__(self, name, **kw):
            calls["model"] = (name, kw)

        def transcribe(self, path, **kw):
            calls["transcribe"] = (path, kw)
            return (_Seg(t) for t in texts), None

    fake = types.ModuleType("faster_whisper")
    fake.WhisperModel = WhisperModel
    fake.decode_audio = lambda path: f"소리:{path}"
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
    assert calls["transcribe"] == ("소리:/x/a.webm", {"language": "ko", "vad_filter": True})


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
