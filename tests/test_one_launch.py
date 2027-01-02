"""다른 PC 가 없는 관제소에서도 한 이슈의 세션은 한 번에 하나만 뜬다(이슈 #20910) — 두 저장소의 머지가 같은 초에 착지하면 머지 워커 둘이 가드를 함께 지난다.
띄우는 명령(`dispatch._driver_of`)만 대역이라 `work` 행은 진짜가 선다."""
import contextlib
import threading
import time
import types

import pytest

import batch
import coord
import dispatch
import driver
import issues
import notify
import sessguard
import tracker
from test_far_acts import RESUME
from test_last_fix_guard import OPTS, launch_row
from test_pan_resume_self import LEDGER

SID = "aaaaaaaa-1111-4222-8333-944455556666"
SHA = ("743205b01a", "70f7e02aaa")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def lab(conn, monkeypatch, tmp_path):
    """띄우기와 깨우기가 `ran` 에 적힌다. `at` 은 첫 명령이 도는 동안 불리고, `fail` 이면 띄우기가 진다."""
    x = types.SimpleNamespace(ran=[], at=None, told=[], fail=False, mp=monkeypatch, conn=conn)

    def did(what):
        x.ran.append(what)
        if x.at and len(x.ran) == 1:
            x.at()

    def start(**k):
        me = f"{len(x.ran) + 1:x}" * 8
        did("launch")
        return ("n", 1, "졌다", "") if x.fail else ("n", 0, f"backgrounded · {me} · 이름", me)

    def resume(sid, text, cwd):
        did("resume")
        return True, "woke", sid[:8], ""
    from test_far_launch import RUN
    monkeypatch.setattr(dispatch, "run_claude", RUN)
    monkeypatch.setattr(dispatch, "_driver_of", lambda p: types.SimpleNamespace(NAME=driver.CLAUDE, resume=resume, start=start))
    monkeypatch.setattr(dispatch, "launch_place", lambda *a, **k: (str(tmp_path), ""))
    monkeypatch.setattr(issues, "_resolve_sid", lambda bg: "")
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(notify, "emit", lambda kind, title, *a, **k: x.told.append(title) or True)
    assert not sessguard.has_far()
    return x


def issue(lab, **k):
    iid = tracker.create(lab.conn, "두 저장소의 일", size="M", **{"body": LEDGER, **k})
    tracker.update(lab.conn, iid, state="doing")
    return iid


def land(iid, sha, out=None):
    with contextlib.closing(tracker.connect()) as c:
        got = batch._resume_self(c, iid, sha, "b", 0, "main")[0]
    if out is not None:
        out.append(got)
    return got


def auto(iid, **k):
    with contextlib.closing(tracker.connect()) as c:
        return issues._auto_launch(c, iid, {}, **{"by": "event", **k})


def press(iid):
    with contextlib.closing(tracker.connect()) as c:
        return issues._launch_once(c, iid, tracker.get(c, iid), {**OPTS, "pc": ""}, "일")


def wake(guard=True):
    with contextlib.closing(tracker.connect()) as c:
        why = coord.check_wake(c, SID[:8], resume=True) if guard else ""
    return why or RESUME(SID, "이어라", "/w")


def aside(fn, *a):
    out = []
    t = threading.Thread(target=lambda: out.append(fn(*a)))
    t.start()
    t.join(20)
    return out[0]


def lines(lab, iid, head="[머지 재개] 같은 이슈"):
    return [r["text"] for r in reversed(tracker.logs(lab.conn, iid)) if r["text"].startswith(head)]


def test_two_landings_through_the_guard_together_start_one(lab):
    iid, out, real = issue(lab), [], sessguard.clear_for_launch
    both = threading.Barrier(2)

    def cleared(*a, **k):
        got = real(*a, **k)
        both.wait(20)
        return got
    lab.mp.setattr(sessguard, "clear_for_launch", cleared)
    lab.at = lambda: time.sleep(0.3)
    ts = [threading.Thread(target=land, args=(iid, sha, out)) for sha in SHA]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    assert lab.ran == ["launch"] and sorted(out) == ["held", "launched"] and lab.told == []
    said = lines(lab, iid)
    assert len(said) == 2 and all(any(sha in s for s in said) for sha in SHA)           # 진 쪽의 착지도 한 줄 남는다
    batch.retry_missed_wakes(lab.conn)
    assert lab.ran == ["launch"] and lines(lab, iid) == said                            # 먼저 간 쪽이 떴다


def raced(lab, iid, first, second):
    """`first` 가 띄우는 동안 `second` 를 끝까지 돌린다. 둘째의 가드는 이미 지난 것이다."""
    got = []
    lab.at = lambda: got.append(aside(second, *([iid] if second is press else [iid, SHA[1]] if second is land else [])))
    return first(), got[0]


@pytest.mark.parametrize("fail", [False, True])
def test_the_loser_that_held_the_wait_mark_does_not_put_it_back(lab, fail):
    """기다리던 머지의 착지가 졌다 — 표식을 되달면 「기다리던 머지가 안 옴」으로 선다. 먼저 간 쪽이 못 띄웠으면 다음 차례가 그 착지로 띄운다."""
    iid, got = issue(lab, body="일"), []

    def second():
        with contextlib.closing(tracker.connect()) as c:
            tracker.add_issue_tag(c, iid, "wait:merge")
            tracker.add_event(c, issues.SELF_WAIT_EV, issue_id=iid, detail="")
        return land(iid, SHA[1])
    lab.fail, lab.at = fail, lambda: got.append(aside(second))
    assert auto(iid).startswith("launch-failed" if fail else "launched")
    assert got == ["held"] and "wait:merge" not in (tracker.get(lab.conn, iid)["tags"] or "")
    lab.fail = False
    batch.retry_missed_wakes(lab.conn)
    assert lab.ran == ["launch"] * (2 if fail else 1)


def test_a_person_loses_to_a_landing(lab):
    iid = issue(lab)
    won, lost = raced(lab, iid, lambda: land(iid, SHA[0]), press)
    assert won == "launched" and lab.ran == ["launch"]
    assert lost.kind == "taken" and sessguard.waits(lost.reason)


@pytest.mark.parametrize("first", ["깨우기", "띄우기"])
def test_waking_and_launching_do_not_overlap(lab, first):
    iid = issue(lab)
    tracker.add_session(lab.conn, iid, "n", SID, SID[:8])
    lab.conn.execute("UPDATE issue_session SET created='2026-12-24T09:00:00'")
    lab.conn.commit()
    if first == "깨우기":
        won, lost = raced(lab, iid, wake, press)
        assert won[0] is True and lab.ran == ["resume"] and lost.kind == "taken"
    else:
        won, lost = raced(lab, iid, lambda: press(iid), lambda: wake(False))
        assert won.kind == "ok" and lab.ran == ["launch"] and isinstance(lost, dispatch.Turn)
        assert isinstance(wake(False), dispatch.Turn) and lab.ran == ["launch"]         # 떴지만 아직 산 목록에 없다


def test_launches_one_after_another_go_as_before(lab):
    """겹치지 않는 띄우기 — 옛 띄우기가 있어도 사람과 저절로가 모두 뜨고, 로그 줄과 알림이 더 안 생긴다."""
    iid = issue(lab)
    launch_row(iid, "done", id8="e" * 8, ago=3600)
    assert press(iid).kind == "ok"
    lab.conn.execute("UPDATE work SET updated='2026-12-24T09:00:00', created='2026-12-24T09:00:00'")
    lab.conn.commit()
    assert auto(iid).startswith("launched") and lab.ran == ["launch"] * 2 and lab.told == []
    assert lines(lab, iid, "[재발사") == []


def test_a_session_just_launched_hands_over_its_own_issue(lab):
    """방금 뜬 세션이 곧바로 이어 회차를 부른다 — 부른 세션은 「방금 띄웠다」로 안 센다."""
    iid = issue(lab)
    assert press(iid).kind == "ok"
    me = tracker.sessions_for(lab.conn, iid)[0]["bg_id"]
    assert auto(iid, caller=me, lease_kind="continue").startswith("launched") and lab.ran == ["launch"] * 2


def test_another_issue_is_not_held(lab):
    one, two = issue(lab), issue(lab)
    got = []
    lab.at = lambda: got.append(aside(press, two))
    assert press(one).kind == got[0].kind == "ok" and lab.ran == ["launch"] * 2
