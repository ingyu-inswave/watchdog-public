import numpy as np

from spk import diarize as dz


def test_windows_cover_region_with_hop():
    ws = dz.windows_from_regions([(0.0, 10.0)], win=3.0, hop=1.5, min_win=1.0)
    assert ws[0] == (0.0, 3.0)
    assert ws[1] == (1.5, 4.5)
    assert all(en - st <= 3.0 + 1e-9 for st, en in ws)
    assert abs(ws[-1][1] - 10.0) < 1e-9      # 마지막 윈도는 구간 끝까지


def test_windows_drop_subminimum_region():
    ws = dz.windows_from_regions([(0.0, 0.5), (1.0, 3.0)], win=3.0, hop=1.5, min_win=1.0)
    assert ws == [(1.0, 3.0)]                # 0.5s 구간 배제, 짧은 구간은 통윈도


def test_cluster_two_orthogonal_groups():
    a, b = np.array([1.0, 0.0]), np.array([0.0, 1.0])
    embs = [a, a * 0.99 + b * 0.01, b, b * 0.98 + a * 0.02]
    labels = dz.cluster_embeddings([e / np.linalg.norm(e) for e in embs],
                                   distance_threshold=0.45)
    assert labels[0] == labels[1] and labels[2] == labels[3]
    assert labels[0] != labels[2]


def test_cluster_single_sample():
    assert dz.cluster_embeddings([np.array([1.0, 0.0])], 0.45) == [0]


def test_merge_turns_relabels_and_merges():
    ws = [(0.0, 3.0), (1.5, 4.5), (6.0, 9.0), (9.5, 12.0)]
    labels = [2, 2, 0, 0]
    segs = dz.merge_turns(ws, labels, gap=1.0)
    # 같은 라벨 인접 윈도는 병합, 라벨은 등장순 1부터
    assert segs == [(1, 0.0, 4.5), (2, 6.0, 12.0)]


def test_merge_turns_splits_on_gap():
    segs = dz.merge_turns([(0.0, 2.0), (5.0, 7.0)], [0, 0], gap=1.0)
    assert segs == [(1, 0.0, 2.0), (1, 5.0, 7.0)]
