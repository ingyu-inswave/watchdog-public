"""Phase 2 — cross-session 측정(실사용 정확도). 서로 다른 회의로 등록/테스트를
나눠 잰다. embed_fn 주입으로 테스트는 임베딩 없이 로직만 검증하고, 실행 시엔
pilot 임베딩을 넘긴다."""
from dataclasses import dataclass

import numpy as np

from spk import pilot


@dataclass
class MeetingData:
    wav: str
    txt: str
    labels: dict     # {발화자번호: 이름}


def cos(a, b):
    return pilot.cosine(a, b)


def _default_embed(mtg, spk):
    enc = pilot.load_encoder()
    audio, sr = pilot.load_audio(mtg.wav)
    g = pilot.speaker_segments(pilot.parse_segments(open(mtg.txt).read()))
    return pilot.mean_embedding(enc, audio, sr, g[spk])


def enroll_from(meetings, embed_fn=_default_embed):
    by_name = {}
    for mtg in meetings:
        for spk, name in mtg.labels.items():
            v = embed_fn(mtg, spk)
            if v is not None:
                by_name.setdefault(name, []).append(v)
    return {name: np.mean(vs, axis=0) for name, vs in by_name.items()}


def evaluate(test, gallery, threshold, embed_fn=_default_embed):
    preds, correct, total = {}, 0, 0
    for spk, truth in test.labels.items():
        v = embed_fn(test, spk)
        if v is None:
            preds[spk] = {"name": None, "score": 0.0, "truth": truth}
            continue
        scores = {n: cos(v, g) for n, g in gallery.items()}
        best = max(scores, key=scores.get) if scores else None
        score = scores.get(best, 0.0)
        name = best if score >= threshold else None
        preds[spk] = {"name": name, "score": score, "truth": truth}
        total += 1
        correct += (name == truth)
    return {"predictions": preds, "correct": correct, "total": total}


def leave_one_out(meetings, threshold, embed_fn=_default_embed):
    out = []
    for i, test in enumerate(meetings):
        gallery = enroll_from([m for j, m in enumerate(meetings) if j != i], embed_fn)
        out.append(evaluate(test, gallery, threshold, embed_fn))
    tot = sum(r["total"] for r in out); cor = sum(r["correct"] for r in out)
    return {"per_meeting": out, "accuracy": (cor, tot)}
