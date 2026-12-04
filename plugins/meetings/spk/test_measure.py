from spk import measure_within as mw


def test_split_half_even():
    e, t = mw.split_half([(0, 1), (2, 3), (4, 5), (6, 7)])
    assert e == [(0, 1), (2, 3)] and t == [(4, 5), (6, 7)]


def test_eer_perfect_separation():
    eer, thr = mw.eer([0.9, 0.92, 0.88], [0.2, 0.3, 0.25])
    assert eer < 0.01
    assert 0.3 < thr < 0.88


def test_eer_full_overlap():
    eer, _ = mw.eer([0.5, 0.5], [0.5, 0.5])
    assert eer > 0.4
