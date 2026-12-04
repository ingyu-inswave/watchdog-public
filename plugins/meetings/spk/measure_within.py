"""Phase 1 — within-session 측정(상한 추정). 한 회의의 화자 세그먼트를 시간순
절반으로 갈라 등록/테스트. 같은 녹음 조건이라 실사용보다 후하다(cross-session 은
measure_cross)."""
import numpy as np

from spk import pilot


def split_half(spans):
    h = len(spans) // 2
    return spans[:h], spans[h:]


def eer(same, diff):
    """같은사람(same)·다른사람(diff) 코사인 목록 → (EER, 임계). 임계 스윕."""
    same, diff = np.array(same), np.array(diff)
    lo, hi = min(same.min(), diff.min()), max(same.max(), diff.max())
    best = (1.0, lo)
    for thr in np.linspace(lo, hi, 200):
        far = float((diff >= thr).mean())      # 남을 나로 오인
        frr = float((same < thr).mean())       # 나를 남으로 배척
        if abs(far - frr) < abs(best[0] * 2 - far - frr):
            best = ((far + frr) / 2, float(thr))
    return best


def run_within(wav, txt, min_segs=8):
    enc = pilot.load_encoder()
    audio, sr = pilot.load_audio(wav)
    g = pilot.speaker_segments(pilot.parse_segments(open(txt).read()))
    spks = [s for s, sp in g.items() if len(sp) >= min_segs]
    enrolled, tested = {}, {}
    for sp in spks:
        e_spans, t_spans = split_half(g[sp])
        enrolled[sp] = pilot.mean_embedding(enc, audio, sr, e_spans)
        tested[sp] = pilot.mean_embedding(enc, audio, sr, t_spans)
    rows, correct = {}, 0
    same, diff = [], []
    for t_sp in spks:
        scores = {e_sp: pilot.cosine(tested[t_sp], enrolled[e_sp]) for e_sp in spks}
        pred = max(scores, key=scores.get)
        correct += (pred == t_sp)
        rows[t_sp] = {"scores": scores, "pred": pred}
        for e_sp, v in scores.items():
            (same if e_sp == t_sp else diff).append(v)
    e, thr = eer(same, diff)
    return {"speakers": spks, "excluded": [s for s in g if s not in spks],
            "rows": rows, "accuracy": (correct, len(spks)),
            "eer": e, "eer_threshold": thr,
            "same_mean": float(np.mean(same)), "diff_mean": float(np.mean(diff))}
