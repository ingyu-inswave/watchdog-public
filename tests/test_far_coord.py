"""조정자가 다른 PC 에 있을 때의 답과, 머지 수리 회차가 낀 이슈의 다음 회차 자리(이슈 #20676)."""
import json

import pytest

import batch
import claude_run
import coord
import farwait
import issues
import sessguard
import tracker
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import conn, local, logs, new, old, road, there, told  # noqa: F401 — 픽스처
from test_far_rounds import decide, opened, quiet, reply, shut, tags, texts, turn  # noqa: F401 — 픽스처
from test_mirror_read import A, B, C, far_row, here, signed  # noqa: F401 — 픽스처


@pytest.fixture
def calls(monkeypatch):
    """조정자를 부른 횟수. 콘솔 안에서 부르는 것으로 친다."""
    got, real = [], coord.call

    def call(c, iid, **kw):
        got.append(iid)
        return real(c, iid, **kw)
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    monkeypatch.setattr(coord, "call", call)
    return got


@pytest.fixture
def steering(conn, road, calls):  # noqa: F811
    """조정자가 w1 에서 돌고 결정을 기다리는 조정 이슈 — 조정자 세션은 이 이슈에 안 묶여 있다."""
    signed(conn, "w1")
    iid = tracker.create(conn, "큰 일", size="L", tags=f"{tracker.COORD_TAG},repo:aa")
    tracker.coord_slot_set(conn, A, A[:8], 1)
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    there(far_row(A))
    return iid


def test_묶이지_않은_조정_이슈의_답도_맡겨_돌아온_배치에_한_번_간다(conn, road, steering, calls, told):  # noqa: F811
    did = decide(conn, steering)
    shut(road)
    st, line = reply(conn, steering, did)
    assert st == "parked" and line.startswith("[다른 PC 대기] w1") and road.did == []
    assert {tracker.WAIT_PC_TAG, tracker.WAIT_DECISION_TAG} <= set(tags(conn, steering))
    assert farwait.read(conn, steering).pc == "w1" and not any("결정 재개 실패" in x for x in logs(conn, steering))
    seen, asked = logs(conn, steering), len(calls)
    turn()
    turn()
    assert logs(conn, steering) == seen and len(calls) == asked and road.did == []
    opened(road, far_row(A))
    turn()
    turn()
    assert len(calls) == asked + 1 and len(texts(road)) == 1
    assert not {tracker.WAIT_PC_TAG, tracker.WAIT_DECISION_TAG} & set(tags(conn, steering))


def test_맡긴_뒤_그_PC_를_등록에서_지우면_다시_안_부르고_알린다(conn, road, steering, calls, told):  # noqa: F811
    shut(road)
    reply(conn, steering, decide(conn, steering))
    asked = len(calls)
    conn.execute("DELETE FROM pc")
    conn.commit()
    turn()
    turn()
    assert len(calls) == asked and tracker.WAIT_PC_TAG not in tags(conn, steering)
    assert any("그만 기다린다" in x for x in logs(conn, steering))


def test_조정_이슈의_맡긴_것은_칸의_PC_를_묻는다(conn, road, steering):  # noqa: F811
    """맡길 때 적은 PC 가 없어도(칸이 그 사이 옮겨 갔어도) 칸의 조정자가 있는 PC 를 기다린다 — 배치마다 부르지 않는다."""
    shut(road)
    reply(conn, steering, decide(conn, steering))
    held = farwait.read(conn, steering)
    assert batch._pc_still(conn, steering, held._replace(pc="")) == ("w1", sessguard.wait_why("w1"))


def test_조정_이슈의_팀원_답도_맡겨_한_번_간다(conn, road, steering, calls, told, monkeypatch):  # noqa: F811
    import askcopy
    waits = []
    monkeypatch.setattr(askcopy, "row", lambda c, i: {"issue_id": i, "to_login": "bob", "state": "answered", "visible": "all"})
    monkeypatch.setattr(askcopy, "answer_text", lambda c, i: "답이다")
    monkeypatch.setattr(askcopy, "take_waits", lambda c, i: [steering])
    monkeypatch.setattr(askcopy, "wait_add", lambda c, **kw: waits.append(kw))
    shut(road)
    [(iid, st, _line)] = batch.resume_on_ask(conn, 5001)
    assert (iid, st) == (steering, "parked") and waits == [] and farwait.read(conn, steering).pc == "w1"
    asked = len(calls)
    turn()
    assert len(calls) == asked
    opened(road, far_row(A))
    turn()
    turn()
    assert len(calls) == asked + 1 and waits == [] and tracker.WAIT_PC_TAG not in tags(conn, steering)


# 수리 세션은 앞 회차로 안 친다

def repaired(conn, live=False):  # noqa: F811
    """일은 w1 에서 하다 끝났고, 그 뒤 머지 수리가 이 PC 에서 돈 이슈."""
    signed(conn, "w1")
    iid = old(conn, new(conn))
    tracker.add_session(conn, iid, "t", claude_sid=B, bg_id=B[:8], origin="repair")
    there()
    return iid


def test_수리_회차_뒤의_다음_회차는_일하던_PC_로_간다(conn, road, local):  # noqa: F811
    iid = repaired(conn)
    assert sessguard.far_home(conn, iid) == "w1" and sessguard.launch_pc(conn, iid) == "w1"
    assert sessguard.check_start(conn, iid, there=None).ok
    v = sessguard.check_start(conn, iid)            # 이 PC 에서 새로 띄우는 것은 일이 갈린다
    assert not v.ok and "w1" in v.reason


def test_수리_회차뿐인_이슈는_앞_회차가_없는_것과_같다(conn, road, local):  # noqa: F811
    signed(conn, "w1")
    iid = new(conn, B, "w1", origin="repair")
    there()
    assert sessguard.far_home(conn, iid) == "" and sessguard.launch_pc(conn, iid) == ""


def test_도는_수리_세션은_여전히_막는다(conn, road, local, here):  # noqa: F811
    iid = repaired(conn)
    here(B)
    for there_ in ("", None):
        v = sessguard.check_start(conn, iid, there=there_)
        assert not v.ok and [s["bg"] for s in v.live] == [B[:8]]


# 조정 이슈의 회차

def test_닿지_않는_조정자를_부르려던_회차는_맡겨_돌아온_배치에_한_번_간다(conn, road, steering, calls, told, monkeypatch):  # noqa: F811
    first = new(conn)
    tracker.claim_issue_tag(conn, steering, tracker.WAIT_DECISION_TAG)
    tracker.add_issue_tag(conn, steering, "wait:merge")
    tracker.add_dep(conn, steering, first)
    tracker.update(conn, first, state="done")
    shut(road)
    issues._wake_unblocked(first, {steering})
    assert farwait.read(conn, steering).pc == "w1" and farwait.read(conn, steering).round, logs(conn, steering)
    assert not any("발사 실패" in x for x in logs(conn, steering))
    # 다시 부르는 사이에 또 끊기면 맡긴 것이 남는다
    with monkeypatch.context() as m:
        m.setattr(batch, "_pc_still", lambda *a: ("", ""))
        turn()
    assert farwait.read(conn, steering).round and not any("못 띄웠다" in x for x in logs(conn, steering))
    opened(road, far_row(A))
    turn()
    turn()
    assert len(texts(road)) == 1 and tracker.WAIT_PC_TAG not in tags(conn, steering), logs(conn, steering)


def test_수리_세션_자신은_이_PC_에서_다음_세대로_넘긴다(conn, road, local):  # noqa: F811
    """일은 w1 에서 했고 수리가 이 PC 에서 돈다. 그 수리 세션의 인계 허가는 `home` 을 안 본다."""
    iid = repaired(conn)
    code, got = issues.handle_relay_api("permit", B[:8])
    assert code == 200 and got["issues"] == [iid], got
    ok, why = sessguard.clear_for_launch(conn, iid, C[:8], there="")        # 수리 세션이 아니면 거절이다
    assert not ok and why.startswith(sessguard.FAR_HEAD), why


D = "dddddddd-1111-4222-8333-944455556666"      # 수리의 다음 세대 — `new` 의 w1 회차가 C 다
E = "eeeeeeee-1111-4222-8333-944455556666"


@pytest.fixture
def metas(monkeypatch):
    """붙이기가 새 세대를 도는 세션으로 알아본다."""
    monkeypatch.setattr(claude_run, "session_meta", lambda bg, agents=None: {"sid": "", "name": "", "started": ""})


def hand_over(conn, iid, old_sid, new_sid, here, pid):  # noqa: F811
    """`handoff-relay` 한 세대 — 허가, 이 PC 에 새 세대, 콘솔의 기록(원장·승계·잠금)."""
    code, got = issues.handle_relay_api("permit", old_sid[:8])
    assert code == 200 and got["issues"] == [iid], got
    here(new_sid, pid=pid)
    code, got = issues.handle_relay_issue_api(iid, {"old_id8": [old_sid[:8]], "new_id8": [new_sid[:8]]})
    assert code == 200 and any("1/1건 승계" in x for x in got["lines"]), got


def test_수리_세션이_거듭_넘겨도_다음_회차는_일하던_PC_로_간다(conn, road, local, here, metas):  # noqa: F811
    iid = repaired(conn)
    here(B)
    for pid, old_sid, new_sid in ((12, B, D), (13, D, E)):
        hand_over(conn, iid, old_sid, new_sid, here, pid)
        here.alive.pop(pid - 1)                          # 넘긴 옛 세대는 끝난다
        assert (new_sid[:8], "inherit") in [(s["bg_id"], s["origin"]) for s in tracker.sessions_for(conn, iid)]
        assert sessguard.far_home(conn, iid) == "w1" and sessguard.launch_pc(conn, iid) == "w1"
        v = sessguard.check_start(conn, iid, there="")   # 산 새 세대는 그대로 막는다
        assert not v.ok and [s["bg"] for s in v.live] == [new_sid[:8]], v
    here.alive.clear()
    assert sessguard.check_start(conn, iid, there=None).ok and not sessguard.check_start(conn, iid, there="").ok


def test_머지_요청의_PC_는_세션_행에서_짐작하지_않는다(conn, road, local, here, metas):  # noqa: F811
    iid = repaired(conn)
    here(B)
    hand_over(conn, iid, B, D, here, 12)
    a, b = (tracker.merge_req_create(conn, iid, x, "초록", repo="edge", **kw) for x, kw in (("a", {}), ("b", {"pc": "w1"})))
    assert [tracker.merge_req(conn, r)["pc"] for r in (a, b)] == ["", "w1"]


def test_수리가_아닌_승계_회차는_앞_회차로_친다(conn, road, local):  # noqa: F811
    iid = repaired(conn)
    tracker.attach_session(conn, iid, D[:8], {"sid": D, "name": "", "started": ""}, origin="inherit", pc="")
    tracker.lease_add(conn, iid, "relay", C[:8], D[:8])
    assert sessguard.far_home(conn, iid) == "" and sessguard.launch_pc(conn, iid) == ""
    rid = tracker.merge_req_create(conn, iid, "b", "초록", repo="edge")
    assert tracker.merge_req(conn, rid)["pc"] == ""


def test_조정자를_이어_띄웠는지_모르는_동안은_답을_꺼냈다_다시_맡기지_않는다(conn, road, steering, calls, told):  # noqa: F811
    tracker.add_session(conn, steering, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    conn.execute("INSERT INTO work (executor_id, kind, state, payload, created, updated) VALUES ('local','resume','uncertain',?,?,?)",
                 (json.dumps({"session_id": A, "pc": "w1", "ask": "a1"}), tracker._now(), tracker._now()))
    conn.commit()
    st, line = reply(conn, steering, decide(conn, steering))
    assert st == "parked" and sessguard.UNSURE_TAIL in line, (st, line)
    seen, asked = logs(conn, steering), len(calls)
    events = conn.execute("SELECT COUNT(*) FROM session_event").fetchone()[0]
    for _ in range(3):
        turn()
    assert logs(conn, steering) == seen and len(calls) == asked and road.did == []
    assert conn.execute("SELECT COUNT(*) FROM session_event").fetchone()[0] == events
