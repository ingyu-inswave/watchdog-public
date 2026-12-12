"""화자 식별 파일럿 코어 — 삼성 STT 세그먼트 → ECAPA 임베딩 대조.
(spec: specs/2026-08-10-speaker-id-pilot-design.md). 오디오 로드는 soundfile —
torchaudio.load 는 torchcodec 미설치라 실패(2026-08-10 실측)."""
import re

import numpy as np
import soundfile as sf

_LAB = re.compile(r'발화자 (\d+)\s*\((\d+):(\d+)\)')
MIN_SEG = 1       # 초. 이보다 짧은 구간은 임베딩 품질 낮아 배제
MAX_SEG = 30      # 초. 긴 구간은 앞 30s 만


def parse_segments(txt, default_last=5):
    labs = [(int(s), int(m) * 60 + int(x)) for s, m, x in _LAB.findall(txt)]
    out = []
    for i, (spk, st) in enumerate(labs):
        en = labs[i + 1][1] if i + 1 < len(labs) else st + default_last
        en = min(en, st + MAX_SEG)
        if en - st >= MIN_SEG:
            out.append((spk, st, en))
    return out


def speaker_segments(segs):
    g = {}
    for spk, st, en in segs:
        g.setdefault(spk, []).append((st, en))
    return g


def load_audio(wav_path):
    audio, sr = sf.read(wav_path, dtype='float32')
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    return audio, sr


def embed_clip(encoder, audio, sr, start, end):
    import torch
    clip = audio[int(start * sr):int(end * sr)]
    if len(clip) < sr:      # <1s
        return None
    e = encoder.encode_batch(torch.tensor(clip).unsqueeze(0)).squeeze().detach().numpy()
    n = np.linalg.norm(e)
    return e / n if n else None


def mean_embedding(encoder, audio, sr, spans):
    vs = [v for st, en in spans if (v := embed_clip(encoder, audio, sr, st, en)) is not None]
    return np.mean(vs, axis=0) if vs else None


def cosine(a, b):
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    return float(np.dot(a, b) / (na * nb)) if na and nb else 0.0


def load_encoder(savedir=None):
    """ECAPA 인코더. savedir 캐시가 이미 있으므로 무인 실행이 네트워크에 매달리지
    않게 오프라인을 우선한다(실패 시 1회 온라인 폴백). 기본 캐시는 `~/.watchdog/spk-pilot/ecapa`."""
    import os
    savedir = savedir or os.path.join(os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog"), "spk-pilot", "ecapa")
    from speechbrain.inference.speaker import EncoderClassifier
    src = "speechbrain/spkrec-ecapa-voxceleb"
    if os.path.isdir(savedir):
        prev = os.environ.get("HF_HUB_OFFLINE")
        os.environ["HF_HUB_OFFLINE"] = "1"
        try:
            return EncoderClassifier.from_hparams(source=src, savedir=savedir)
        except Exception:  # noqa: BLE001 — 캐시 불완전 시 온라인으로
            pass
        finally:
            if prev is None:
                os.environ.pop("HF_HUB_OFFLINE", None)
            else:
                os.environ["HF_HUB_OFFLINE"] = prev
    return EncoderClassifier.from_hparams(source=src, savedir=savedir)
