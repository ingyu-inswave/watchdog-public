"""옮길지의 판정 — 모르면 옮기지 않는다(이슈 #20676 판 7, 설계서 9.1절의 여섯 까닭)."""
import itertools

import pytest

import pcmove
import tracker
from test_pcleave import A, conn, local, new, ready, site, two, wd  # noqa: F401 — 픽스처
from test_pcmove_mark import link

OK = {"lost": True, "age": 1200, "hub": False, "on": "always", "hand": False, "terminal": False, "old": False, "to": True, "pc_choice": "", "choice": ""}


@pytest.mark.parametrize("cells,want", [
    ({}, ("moving", "")),
    ({"lost": False}, ("nothing", "")),
    ({"age": 1199}, ("nothing", "early")),
    ({"choice": "wait"}, ("waiting", "chosen")),                              # 1
    ({"pc_choice": "wait"}, ("waiting", "chosen")),
    ({"pc_choice": "wait", "choice": "move"}, ("moving", "")),               # 이슈의 것이 이긴다
    ({"pc_choice": "move", "choice": "wait"}, ("waiting", "chosen")),
    ({"hub": True, "choice": "move"}, ("waiting", "hub")),                    # 2
    ({"on": "sometimes"}, ("asking", "sometimes")),                           # 3
    ({"on": "sometimes", "pc_choice": "move"}, ("moving", "")),
    ({"on": "sometimes", "pc_choice": "move", "age": 600}, ("nothing", "early")),
    ({"terminal": True}, ("asking", "terminal")),                             # 4
    ({"old": True}, ("asking", "old")),
    ({"old": True, "choice": "seen", "age": 400}, ("moving", "asked")),
    ({"old": True, "choice": "move"}, ("asking", "old")),                     # 꺼진 것을 봤다는 말이 없는 「옮긴다」면 다시 묻는다
    ({"terminal": True, "pc_choice": "move"}, ("asking", "terminal")),
    ({"terminal": True, "pc_choice": "seen", "choice": "move"}, ("moving", "asked")),       # 그 말은 PC 의 것이라 이슈의 「옮긴다」에도 든다
    ({"terminal": True, "pc_choice": "seen", "choice": "wait"}, ("waiting", "chosen")),
    ({"choice": "seen", "age": 600}, ("nothing", "early")),                   # 스스로 멈출 것은 그 말이 있어도 20분을 기다린다
    ({"to": False, "choice": "move"}, ("waiting", "nowhere")),                # 5
    ({"age": None}, ("asking", "never")),                                     # 6
    ({"age": None, "choice": "seen"}, ("moving", "asked")),
    ({"age": None, "choice": "move"}, ("asking", "never")),
    ({"age": None, "lent": True}, ("asking", "old")),                         # 걷으려다 진 허가가 있을 수 있다
    ({"hand": True}, ("asking", "hand")),
    ({"hand": True, "pc_choice": "seen"}, ("moving", "asked")),
    ({"hand": True, "pc_choice": "move"}, ("asking", "hand")),
])
def test_the_table(cells, want):
    assert pcmove.verdict({**OK, **cells}) == want


def test_not_knowing_is_never_moving():
    unknown = {"lost": None, "age": "unknown", "hub": None, "to": None, "pc_choice": None, "choice": None}
    for (k, v), more in itertools.product(unknown.items(), ({}, {"pc_choice": "seen"}, {"choice": "seen"}, {"age": None}, {"hand": True})):
        assert pcmove.verdict({**OK, **more, k: v})[0] != pcmove.MOVING, (k, more)
    for k in ("terminal", "old"):
        assert pcmove.verdict({**OK, k: None}) == ("asking", k)


def test_the_time_is_the_first_check_after_twenty_minutes():
    assert pcmove.due(300, 1000, 1000) == 1900 and pcmove.due(301, 1000, 900) == 2100
    assert pcmove.due(5000, 1000, 900) == 1200 and pcmove.due(5000, 1200, 900) == 1200
    assert pcmove.due_text(1000, 1000) == "곧" and pcmove.due_text(1060, 1000).endswith(" 에")


def test_every_reason_has_words():
    for why in ("chosen", "asked", "hub", "sometimes", "terminal", "old", "hand", "nowhere", "never", "unknown"):
        assert pcmove.why_text(why, "w1", issue=7, repo="edge", at="15:52 에")
    assert "옮기지 않는다" in pcmove.why_text("chosen", "w1") and "않는다" not in pcmove.why_text("asked", "w1")
    assert pcmove.why_text("nowhere", "lg", repo="EdgeSquare").endswith("lg를 기다린다") or "lg" in pcmove.why_text("nowhere", "lg")
    assert pcmove.why_text("", "w1") == "" == pcmove.why_text("early", "w1")


def test_choosing(conn, site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pcmove, "_is_lost", lambda *a: True)
    link()
    iid = new(conn, A, pc="w1")
    for pc, i, what in (("w1", iid, "go"), ("없다", iid, "wait"), ("w1", 10 ** 6, "wait"), ("w1", -1, "wait"), ("w1", "1", "wait")):
        assert pcmove.choose(conn, pc, i, what, by="나", now="t")
    assert tracker.pc_moves(conn) == []
    assert pcmove.choose(conn, "w1", 0, "wait", by="나", now="t1") == "" == pcmove.choose(conn, "w1", iid, "move", by="나", now="t1")
    assert pcmove.choose(conn, "w1", iid, "", by="나", now="t2") == ""
    assert [(m["issue_id"], m["choice"], m["at"]) for m in tracker.pc_moves(conn, "w1")] == [(0, "wait", "t1"), (iid, "", "t2")]
    tracker.session_moved(conn, iid, "w1", [], "w2", "t3")
    assert "이미" in pcmove.choose(conn, "w1", iid, "wait", by="나", now="t4")
