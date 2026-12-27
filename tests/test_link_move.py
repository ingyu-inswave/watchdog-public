"""설정 `link.move` 가 「사람이 고른다」면 그 PC 에 작업 허가가 없다 — 끊겨도 세션이 안 선다(이슈 #20676 판 7)."""
import json
import os
import time

import pytest

import quarantine
from test_pcagent_link import leave_permit, permit
from test_pclink import asked, bridge, pclink, wait  # noqa: F401
from test_quarantine import S1, home, worker  # noqa: F401


def want(far, **more):
    at = os.path.join(far.home, "run", pclink.WANT)
    os.makedirs(os.path.dirname(at), exist_ok=True)
    with open(at + ".new", "w") as f:
        json.dump([{"name": "w1", "target": "box", **more}], f)
    os.replace(at + ".new", at)


def loose(b):
    return wait(lambda: (r := b.row()).get("hand") is True and r["state"] == pclink.LINKED and r)


def test_the_setting_takes_the_permit_away_while_linked_and_gives_it_back(asked):  # noqa: F811
    want(asked)
    b = bridge(asked)
    wait(lambda: permit(asked))
    want(asked, hand=True)
    assert "permit" not in loose(b) and permit(asked) is None
    time.sleep(0.6)                                     # 맥박이 여럿 지나도 답이 없다
    assert permit(asked) is None and "permit" not in b.row()
    b.p.kill()
    b.p.wait()
    again = bridge(asked)                               # 도중에 다시 떠도 준 적이 없다
    assert "permit" not in loose(again)
    time.sleep(0.6)
    assert permit(asked) is None
    want(asked)
    wait(lambda: permit(asked))
    assert (r := again.row()).get("permit") and "hand" not in r


def test_a_new_pc_under_the_setting_never_gets_a_permit(asked):  # noqa: F811
    want(asked, hand=True)
    leave_permit(asked)                                 # 앞서 다른 이름으로 받아 둔 것
    b = bridge(asked)
    assert "permit" not in loose(b) and permit(asked) is None


def test_while_moved_sessions_are_being_stopped_the_old_permit_stays(worker):  # noqa: F811
    """허가 파일을 지우면 멈춰 있던 옮긴 세션이 풀린다."""
    want(worker, hand=True)
    leave_permit(worker)
    old = permit(worker)
    quarantine.add("w1", [S1])
    open(os.path.join(worker.d, "code", "stuck"), "w").close()
    b = bridge(worker, feed=True, const={"HOLD_GAP_SEC": 0.5})
    assert "hand" not in b.until(pclink.HELD, "안 멈춘다")
    time.sleep(0.6)
    assert permit(worker) == old and b.row()["state"] == pclink.HELD
    os.unlink(os.path.join(worker.d, "code", "stuck"))
    loose(b)
    assert permit(worker) is None and quarantine.names() == []


def test_a_file_that_appears_while_a_permitless_link_is_up_is_seen(worker):  # noqa: F811
    """「사람이 고른다」인 다리는 허가를 안 답한다. 그래도 맥박마다 격리 파일을 본다."""
    want(worker, hand=True)
    b = bridge(worker, feed=True, const={"HOLD_GAP_SEC": 0.5})
    loose(b)
    quarantine.add("w1", [S1])
    wait(lambda: quarantine.names() == [])
    assert loose(b) and permit(worker) is None
    with open(os.path.join(worker.d, "code", "rows")) as f:
        assert S1["bg"] not in [r["bg"] for r in json.load(f)]


@pytest.fixture
def link(home, monkeypatch):  # noqa: F811
    os.makedirs(pclink.run_path(), mode=0o700, exist_ok=True)
    pclink._put_want([{"name": "w1", "target": "box", "hand": True}])
    ln = pclink.Link("w1", "box", errand=True)
    ln._stamp()
    ln.tell(pclink.LINKED)
    return ln


def fresh(target="box"):
    ln = pclink.Link("w1", target, errand=True)
    ln._granted()
    return ln


def test_the_record_of_the_permit_goes_before_the_permit(link, monkeypatch):
    """허가 파일을 지우고 죽으면 그 PC 의 세션은 끊겨도 안 멈춘다. 그때 옛 때가 남아 있으면 20분 뒤에 옮긴다."""
    seen = []

    def die(name, target, _link=None):
        seen.append(pclink.permit_age(next(r for r in pclink.links() if r["name"] == name)))
        raise KeyboardInterrupt
    monkeypatch.setattr(pclink, "_let_go", die)
    with pytest.raises(KeyboardInterrupt):
        link._let_loose()
    assert seen == [None] and not fresh().permit and not fresh().hand
    monkeypatch.setattr(pclink, "_let_go", lambda *a: "안 닿는다")
    link._let_loose()
    assert not link.hand and link._by_hand() is False   # 못 걷은 동안은 하던 대로 준다 — 안 주면 세션이 모두 선다
    link.loosen = 0
    with pytest.raises(pclink._End) as e:
        link._by_hand()
    assert e.value.code == "loosen"
    monkeypatch.setattr(pclink, "_let_go", lambda *a: "")
    link._let_loose()
    assert link._by_hand() and fresh().hand and not fresh("other").hand
    with open(pclink.run_path(pclink.WANT), "w") as f:
        f.write("{")
    assert link._by_hand()                              # 못 읽은 것으로 바꾸지 않는다


def test_a_permit_that_may_still_be_there_is_not_one_that_was_never_given(link, monkeypatch):
    import pcleave
    monkeypatch.setattr(pclink, "_let_go", lambda *a: "안 닿는다")
    link._let_loose()
    [r] = pclink.links()
    assert not r.get("permit") and r["lent"] and fresh().lent and not pcleave._never_leased("w1")
    monkeypatch.setattr(pclink, "_let_go", lambda *a: "")
    link._let_loose()
    assert not pclink.links()[0].get("lent") and not fresh().lent and pcleave._never_leased("w1")


def test_moved_while_the_permit_is_being_taken_away(link, monkeypatch):
    monkeypatch.setattr(pclink, "_let_go", lambda *a: pytest.fail("격리 중에는 허가를 안 걷는다"))
    quarantine.add("w1", [S1])
    link._let_loose()
    assert link.permit
    quarantine.remove("w1", [S1])
    monkeypatch.setattr(link, "save", lambda: quarantine.add("w1", [S1]) or True)
    link._let_loose()
    assert not link.permit and not link.hand


def test_the_list_carries_the_setting_and_costs_nothing_without_a_worker(home):  # noqa: F811
    import defaults
    import pcs
    import tracker
    conn = tracker.connect()
    try:
        said = []
        conn.set_trace_callback(said.append)
        assert pclink.wanted(conn) == [] and len(said) == 1
        conn.set_trace_callback(None)
        for n in ("w1", "w2"):
            pcs.add(conn, {"name": n, "ssh": n, "slots": 1, "jobs": "session", "session_slots": 1, "on_mode": "always", "rank": 1, "only_on_power": 0,
                           "only_on_net": "", "wd_dir": ""}, 0)
        assert pclink.follow(conn) and not pclink.follow(conn) and pclink.wanted(conn)[0] == {"name": "w1", "target": "w1"}
        defaults.put(conn, "link.move", "hand")
        assert pclink.follow(conn) and pclink._hand_of("w1", False) and pclink._want() == {"w1": "w1", "w2": "w2"}
        defaults.put(conn, "link.move", "auto")
        assert pclink.follow(conn) and not pclink._hand_of("w1", True)
    finally:
        conn.close()
