"""닿지 않는 집의 앞일을 `/repos` 와 `/merge` 가 같은 글로 말한다(이슈 #20676, 시안 repo-home 판단 15~18)."""
import time

import pytest

import merge_rows
import merge_rows_view
import pcmove
import repohome
import repos_pcs
import tracker
from test_merge_rows import _facts, _mr, _run_band
from test_repos_pcs import c, far, judged, w, with_conn  # noqa: F401

BASE = {"lost": True, "age": 600, "hub": False, "on": "always", "hand": False, "pc_choice": "", "lent": False, "link": None}


@pytest.fixture
def gone(far, monkeypatch):  # noqa: F811
    """저장소 `old` 의 집이 w1 이고 닿지 않는다. 돌려주는 사전을 고치면 형편이 바뀐다."""
    far.gone["w1"] = "안 닿는다"
    f = dict(BASE)
    monkeypatch.setattr(pcmove, "facts", lambda conn, now, hub=None, only=None: {"w1": f})
    monkeypatch.setattr(pcmove, "last_check", lambda now: now - 60)
    with_conn(lambda conn: (conn.execute("UPDATE repo SET home='w1' WHERE key='old'"), conn.commit()))
    return f


def plan(now=None):
    return with_conn(lambda conn: repos_pcs.lost_plan(conn, "old", now))


def test_when_and_where(gone, far):  # noqa: F811
    now = time.time()
    at = time.strftime("%H:%M", time.localtime(pcmove.due(600, now, now - 60)))
    p = plan(now)
    assert p["soon"] and not p["ask"] and p["to"] == "tower" and p["cell"] == f"집 w1 안 닿음 · {at} 뒤 tower 로 옮긴다" and p["since"] == "3분째"
    far.there.add("w3")
    far.trust.add("w3")
    assert plan(now)["to"] == "w3", "갖춘 작업자가 먼저다"
    from repos_pcs import head
    html = head(judged())
    assert "rs-f-wait" in html and f"{at} 뒤에 집을 w3" in html


@pytest.mark.parametrize("more, ask, say", [
    ({"on": "sometimes"}, True, "가끔 켜는 PC"), ({"hand": True}, True, "사람이 고르게"), ({"age": None}, True, "이은 적이 없는"),
    ({"pc_choice": "wait"}, False, "켜지면 이어 간다"), ({"hub": True}, False, "관제소 PC 의 망"), ({"age": "unknown"}, False, "못 읽어"),
    ({"lost": None}, False, "못 읽어"), ({"lost": False}, False, "다시 이어지기를")])
def test_why_not(gone, more, ask, say):
    gone.update(more)
    p = plan()
    assert (p["soon"], p["ask"], p["to"]) == (False, ask, "") and say in p["say"] and "옮긴다" not in p["cell"]


def test_nobody_takes_it(gone):
    with_conn(lambda conn: repohome._put(conn, repohome.STUCK + "old", {"pc": "w1", "tie": pcmove._tie(None), "why": "nowhere"}))
    p, html = plan(), repos_pcs.head(judged())
    assert p["ask"] and "받을 PC 가 없다" in p["cell"] and "w3: " in html and "rs-f-wait" not in html


def test_each_pc_says_why_it_refused(gone, far, monkeypatch):  # noqa: F811
    """못 옮긴 점검이 적은 PC 마다의 까닭을 화면이 그대로 말하고, 알림은 글이 바뀌어도 한 번이다."""
    said, why = [], {"": "관제소 PC 가 w1 의 old 를 받은 적이 없다", "w3": "push 세션이 살아 있다"}
    monkeypatch.setattr(repohome, "_alert", lambda title, body, *_a: said.append(body))
    far.there.add("w3")
    far.trust.add("w3")

    def refuse(_conn, _key, _pc, to, *_a, **_k):
        raise repohome.Refused(why[to])
    monkeypatch.setattr(repohome, "adopt", refuse)
    gone["age"] = 99999

    def check():
        with_conn(lambda conn: repohome._adopt_or_say(conn, "old", {"w1": gone}, time.time()))
        return repos_pcs.head(judged())
    html = check()
    assert "tower: 관제소 PC 가 w1 의 old 를 받은 적이 없다" in html and "w3: push 세션이 살아 있다" in html and "세션이 뜬다" not in html
    why[""] = "디스크가 모자란다"
    assert "tower: 디스크가 모자란다" in check() and len(said) == 1


@pytest.mark.parametrize("on", [0, 1])
def test_a_repo_turned_off_is_promised_nothing(gone, monkeypatch, on):
    """앞일의 글이 `repohome.tend` 가 고르는 저장소와 같다."""
    with_conn(lambda conn: (conn.execute("UPDATE repo SET enabled=? WHERE key='old'", (on,)), conn.commit()))
    tried = []
    monkeypatch.setattr(repohome, "_adopt_or_say", lambda conn, key, *_a: tried.append(key))
    with_conn(lambda conn: repohome.tend(conn, {"w1": gone}, time.time()))
    p = plan()
    assert (("old" in tried), p["soon"]) == (bool(on),) * 2 and ("꺼진 저장소라" in p["say"]) == (not on) and not p["ask"]


def test_a_home_that_answers_has_no_plan(gone, far):  # noqa: F811
    far.gone.clear()
    assert plan() is None and "plan" not in judged()["far"]


def test_the_merge_lane_says_the_same(monkeypatch):
    f = _facts(rows=[{**_mr(1, "running"), "pc": "w1"}], bands={1: _run_band()}, titles={7: "제목"})
    p = {"since": "12분째", "ask": False, "cell": "집 w1 안 닿음 · 15:04 뒤 tower 로 옮긴다"}
    monkeypatch.setattr(merge_rows, "lost_plan", lambda key: p if key == "edge" else None)

    def lane():
        return next(x for x in merge_rows.lane_rows(f) if x["key"] == "edge")
    html = merge_rows_view.lane_html(lane())
    assert lane()["cells"]["now"] == ("lost", "멈춤 · 12분째") and lane()["tail"][0].startswith(p["cell"]) and "mq-c-home" in html
    assert html.count('class="mq-c') == 7 and merge_rows.halt_items(f) == []
    p["ask"] = True
    assert lane()["cells"]["now"][0] == "wait" and [i["lane"] for i in merge_rows.halt_items(f)] == ["edge"]
    assert "priority_high" in merge_rows_view.halt_html(merge_rows.halt_items(f)[0])


def test_an_uncertain_request_stays_in_the_lane(monkeypatch):
    p = {"since": "12분째", "ask": False, "cell": "집 w1 안 닿음"}
    monkeypatch.setattr(merge_rows, "lost_plan", lambda key: p if key == "edge" else None)
    f = _facts(rows=[_mr(1, "running")], bands={}, titles={7: "제목"}, uncertain={1: "2026-12-26T10:00:00"})
    lane = next(x for x in merge_rows.lane_rows(f) if x["key"] == "edge")
    assert lane["tail"][0].startswith("집 w1 안 닿음 · #") and "확인 불가 — 눌러서 풀기" in lane["tail"][0]


def test_an_unreadable_plan_is_unknown_not_idle(monkeypatch):
    def broken():
        raise RuntimeError("db")
    monkeypatch.setattr(merge_rows, "_LOST", {})
    monkeypatch.setattr(merge_rows.pcmark, "lost_home", lambda key: "w1 이 3분째 닿지 않는다" if key == "edge" else "")
    monkeypatch.setattr(tracker, "connect_ro", broken)
    lane = next(x for x in merge_rows.lane_rows(_facts(rows=[], bands={}, titles={})) if x["key"] == "edge")
    assert lane["word"] == "모름" and lane["cells"]["now"] == ("lost", "모름") and "닿지 않는다" in lane["tail"][0]
