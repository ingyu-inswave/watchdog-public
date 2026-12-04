"""로컬 diarization — silero VAD + ECAPA 슬라이딩 윈도 임베딩 + 응집 클러스터링.

pyannote/speaker-diarization 은 HuggingFace 게이트(조건 동의+토큰)라 무토큰 환경에서
불가(2026-08-10 실측 GatedRepoError). silero-vad 는 모델이 pip 패키지에 동봉이라
외부 인증·업로드 없이 전부 타워 로컬에서 돈다(원본 음성은 생체정보 — 외부 반출 금지).

출력은 pilot.parse_segments 와 같은 (spk, start, end) 형식 — mean_embedding·
measure_cross 를 그대로 재사용한다. 경계 정밀도는 pyannote 보다 낮지만 목적이
화자별 순수 클러스터(식별용 평균 임베딩)라 허용.
"""
import numpy as np

from spk import pilot

WIN = 3.0     # 초. 윈도가 짧으면 임베딩이 노이지, 길면 화자 전환 섞임
HOP = 1.5
MIN_WIN = 1.0     # pilot.embed_clip 이 1s 미만을 버리는 것과 정합
DIST_THR = 0.7    # 코사인 거리(1-유사도). 260803 삼성 라벨 대조 스윕에서 ARI 최대
                  # (0.579)·주요 클러스터 6=삼성 화자 6 — 2026-08-10 실측


def windows_from_regions(regions, win=WIN, hop=HOP, min_win=MIN_WIN):
    out = []
    for st, en in regions:
        if en - st < min_win:
            continue
        if en - st <= win:
            out.append((st, en))
            continue
        t = st
        while t + win < en:
            out.append((t, t + win))
            t += hop
        out.append((max(st, en - win), en))
    return out


def cluster_embeddings(embs, distance_threshold=DIST_THR):
    if len(embs) < 2:
        return [0] * len(embs)
    from sklearn.cluster import AgglomerativeClustering
    c = AgglomerativeClustering(n_clusters=None, distance_threshold=distance_threshold,
                                metric="cosine", linkage="average")
    return list(c.fit_predict(np.stack(embs)))


def merge_turns(windows, labels, gap=1.0):
    order = {}
    segs = []
    for (st, en), lab in zip(windows, labels):
        spk = order.setdefault(lab, len(order) + 1)
        if segs and segs[-1][0] == spk and st - segs[-1][2] <= gap:
            segs[-1] = (spk, segs[-1][1], max(en, segs[-1][2]))
        else:
            segs.append((spk, st, en))
    return segs


def speech_regions(audio, sr):
    import torch
    from silero_vad import load_silero_vad, get_speech_timestamps
    model = load_silero_vad()
    ts = get_speech_timestamps(torch.tensor(audio), model,
                               sampling_rate=sr, return_seconds=True)
    return [(t["start"], t["end"]) for t in ts]


def diarize(wav_path, encoder=None, distance_threshold=DIST_THR):
    """wav → [(spk, start, end)] (pilot 세그먼트 형식, spk 는 등장순 1부터)."""
    enc = encoder or pilot.load_encoder()
    audio, sr = pilot.load_audio(wav_path)
    windows = windows_from_regions(speech_regions(audio, sr))
    kept, embs = [], []
    for st, en in windows:
        v = pilot.embed_clip(enc, audio, sr, st, en)
        if v is not None:
            kept.append((st, en))
            embs.append(v)
    return merge_turns(kept, cluster_embeddings(embs, distance_threshold))
