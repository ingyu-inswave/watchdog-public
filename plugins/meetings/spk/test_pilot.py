import numpy as np
from spk import pilot


def test_parse_segments_intervals():
    # 구간 = 시작 ~ 다음 라벨(캡 30s 안 걸리는 값으로 의도만 검증)
    txt = "발화자 1  (00:17)\nhi\n발화자 2  (00:20)\nyo\n발화자 1  (00:40)\nend"
    segs = pilot.parse_segments(txt)
    assert segs[0] == (1, 17, 20)
    assert segs[1] == (2, 20, 40)
    assert segs[2] == (1, 40, 45)   # 마지막은 +default(5s): start=40, end=45


def test_parse_segments_drops_subsecond():
    txt = "발화자 1  (00:10)\n발화자 2  (00:10)\n발화자 3  (00:40)"
    segs = pilot.parse_segments(txt)
    assert all(e - s >= 1 for _, s, e in segs)


def test_parse_segments_caps_30s():
    txt = "발화자 1  (00:00)\n발화자 2  (05:00)"
    segs = pilot.parse_segments(txt)
    assert segs[0] == (1, 0, 30)


def test_speaker_segments_groups():
    segs = [(1, 0, 5), (2, 5, 9), (1, 9, 14)]
    g = pilot.speaker_segments(segs)
    assert g[1] == [(0, 5), (9, 14)] and g[2] == [(5, 9)]


def test_cosine_identity_and_orthogonal():
    a = np.array([1.0, 0, 0]); b = np.array([0, 1.0, 0])
    assert abs(pilot.cosine(a, a) - 1.0) < 1e-6
    assert abs(pilot.cosine(a, b)) < 1e-6
