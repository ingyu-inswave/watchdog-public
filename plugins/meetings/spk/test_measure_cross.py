import numpy as np
from spk import measure_cross as mc


def test_enroll_groups_by_name_across_meetings():
    m1 = mc.MeetingData("w1", "t1", {1: "본부장", 2: "나"})
    m2 = mc.MeetingData("w2", "t2", {1: "나", 3: "본부장"})
    fake = {("w1", 1): np.array([1.0, 0]), ("w1", 2): np.array([0, 1.0]),
            ("w2", 1): np.array([0, 1.0]), ("w2", 3): np.array([1.0, 0])}
    g = mc.enroll_from([m1, m2], embed_fn=lambda mtg, spk: fake[(mtg.wav, spk)])
    assert set(g) == {"본부장", "나"}
    assert mc.cos(g["본부장"], np.array([1.0, 0])) > 0.99


def test_evaluate_predicts_and_scores():
    gallery = {"본부장": np.array([1.0, 0]), "나": np.array([0, 1.0])}
    test = mc.MeetingData("w3", "t3", {1: "본부장", 2: "나"})
    emb = {("w3", 1): np.array([0.9, 0.1]), ("w3", 2): np.array([0.1, 0.9])}
    r = mc.evaluate(test, gallery, threshold=0.5, embed_fn=lambda m, s: emb[(m.wav, s)])
    assert r["correct"] == 2 and r["total"] == 2


def test_evaluate_below_threshold_is_unknown():
    gallery = {"본부장": np.array([1.0, 0])}
    test = mc.MeetingData("w3", "t3", {1: "외부인"})
    emb = {("w3", 1): np.array([0.2, 0.98])}
    r = mc.evaluate(test, gallery, threshold=0.6, embed_fn=lambda m, s: emb[(m.wav, s)])
    assert r["predictions"][1]["name"] is None
