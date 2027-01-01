"""한 이슈의 세션을 깨우는 것과 띄우는 것이 겹칠 때(이슈 #20676 판 7) — 어느 PC 에서든 하나만 가고, 진 쪽의 글은 기다린다."""
import contextlib
import os
import threading
import time
import types

import pytest

import batch
import coord
import dispatch
import driver
import farwait
import gather
import issues
import limitwake
import mirror
import pcmove
import sessguard
import sessionchat
import sessionwake
import tracker
import work
from test_far_acts import RESUME
from test_last_fix_guard import OPTS, launch_row
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, told, two, wd  # noqa: F401

C, D = "c" * 8, "d" * 8
SID_B = B


@pytest.fixture
def lab(conn, two, local, told, monkeypatch):  # noqa: F811
    """관제소 PC 와 w1·w2 의 띄우기와 깨우기가 모두 `ran` 에 적힌다. `at` 에 건 함수는 첫 명령이 도는 동안 불린다."""
    x = types.SimpleNamespace(ran=[], at=None, conn=conn, mp=monkeypatch)

    def did(pc, what):
        x.ran.append((pc, what))
        if x.at and len(x.ran) == 1:
            x.at()
    monkeypatch.setattr(issues, "_await_seen", lambda *a, **k: None)
    monkeypatch.setattr(issues, "_resolve_sid", lambda bg: "")
    for p, r in two.items():
        def say(name, args, p=p):
            did(p, name)
            sid = (args or {}).get("session_id", "") if isinstance(args, dict) else ""
            return "done", ({"ok": True, "out": "woke", "id8": sid[:8] or A[:8], "stray": ""} if name == "resume" else
                            {"rc": 0, "out": f"backgrounded · {C} · 이름", "id8": C, "via": "이름"})
        r.say = say

    def resume(sid, text, cwd):
        did("", "resume")
        return True, "woke", sid[:8], ""

    def start(**k):
        did("", "launch")
        return "n", 0, f"backgrounded · {D} · 이름", D
    monkeypatch.setattr(dispatch, "_driver_of", lambda p: types.SimpleNamespace(NAME=driver.CLAUDE, resume=resume, start=start))
    return x


def issue(lab, pc):
    iid = new(lab.conn, A, pc=pc)
    lab.conn.execute("UPDATE issue_session SET created='2026-12-24T09:00:00'")
    lab.conn.commit()
    return iid


def wake(sid=A, guard=True):
    with contextlib.closing(tracker.connect()) as c:
        why = coord.check_wake(c, sid[:8], resume=True) if guard else ""
        return why or RESUME(sid, "이어라", "/w")


def press(iid, pc):
    with contextlib.closing(tracker.connect()) as c:
        return issues._launch_once(c, iid, tracker.get(c, iid), {**OPTS, "pc": pc}, "일")


def aside(fn, *a):
    out = []
    t = threading.Thread(target=lambda: out.append(fn(*a)))
    t.start()
    t.join(20)
    return out[0]


def turned(got):
    return isinstance(got, dispatch.Turn) and got[0] is False and sessguard.waits(got[1])


# ── 재현한 두 장면과 짝마다의 표 ─────────────────────────────────────────────

@pytest.mark.parametrize("home", ["", "w1"])
@pytest.mark.parametrize("to", ["", "w1", "w2"])
def test_a_launch_waits_while_the_session_is_being_woken(lab, home, to):
    iid, got = issue(lab, home), []
    lab.at = lambda: got.append(aside(press, iid, to))
    assert wake()[0] is True
    assert lab.ran == [(home, "resume")] and got[0].kind == "taken" and sessguard.waits(got[0].reason)


@pytest.mark.parametrize("home", ["", "w1"])
@pytest.mark.parametrize("to", ["", "w2"])
def test_a_wake_waits_while_the_issue_is_being_launched(lab, home, to):
    """띄우기가 잠금을 쥔 뒤 — 그 명령이 도는 동안이다. 깨우는 쪽의 가드는 벌써 지났다."""
    iid, got = issue(lab, home), []
    lab.at = lambda: got.append(aside(wake, A, False))
    assert (r := press(iid, to)).kind == "ok", r.reason
    assert lab.ran == [(to, "launch")] and turned(got[0])


def test_a_wake_waits_while_the_launch_is_still_sharing(lab):
    """일 기록이 서기 앞이다 — 잠금만 안다."""
    iid, got = issue(lab, "w1"), []

    def share(pc, sec):
        got.append(aside(wake))
        return ""
    lab.mp.setattr(gather, "share", share)
    assert press(iid, "w2").kind == "ok"
    assert lab.ran == [("w2", "launch")] and turned(got[0])


@pytest.mark.parametrize("one,other", [("", ""), ("", "w1"), ("w1", ""), ("w1", "w2")])
def test_two_sessions_of_one_issue_are_not_woken_together(lab, one, other):
    iid, got = issue(lab, one), []
    tracker.add_session(lab.conn, iid, "n", SID_B, SID_B[:8], pc=other)
    lab.at = lambda: got.append(aside(wake, SID_B, False))
    assert wake()[0] is True
    assert lab.ran == [(one, "resume")] and turned(got[0])
    assert turned(wake(SID_B, False)) and lab.ran == [(one, "resume")]          # 됐는데 아직 산 목록에 없다


def test_a_wake_that_finished_after_the_persons_guard(lab):
    """가드가 지나간 뒤 깨워져 벌써 산 목록에 있다 — 뒤에 선 일로 안다."""
    iid, real = issue(lab, ""), issues._session_display

    def slow(c, i, title):
        assert aside(wake)[0] is True
        lab.mp.setattr(sessguard, "_hub_hold", lambda *a: "")
        return real(c, i, title)
    lab.mp.setattr(issues, "_session_display", slow)
    got = press(iid, "w2")
    assert lab.ran == [("", "resume")] and got.kind == "taken" and "그새" in got.reason


# ── 관제소 PC 의 이어 띄우기 행 ───────────────────────────────────────────────

def test_what_the_hub_wake_row_says(lab):
    iid, c = issue(lab, ""), lab.conn
    other = new(c)
    start = lambda i=iid, **k: sessguard.check_start(c, i, there=None, **k)  # noqa: E731

    def row(state, ago=0, lease=60):
        c.execute("DELETE FROM work")
        c.execute("INSERT INTO work(kind,payload,state,created,updated,executor_id,lease_until) VALUES('resume',?,?,?,?,'local',?)",
                  (work._json({"session_id": A, "prompt": "p", "cwd": "/w"}), state, work._now(-ago), work._now(-ago), work._now(lease)))
        c.commit()
    row("started")
    assert sessguard.waits(start().reason) and start(other).ok
    assert start(caller=A[:8], wake=True).ok                    # 깨우는 세션 자신
    row("started", lease=-1)                                    # 쥔 프로세스가 죽었다
    assert start().ok
    for state, ago, ok in (("done", 0, False), ("done", 16, True), ("uncertain", 30, False), ("uncertain", 61, True), ("failed", 0, True), ("refused", 0, True)):
        row(state, ago)
        assert start().ok is ok, (state, ago)
    row("done")
    now = time.time()
    lab.mp.setattr(sessionwake, "job_state", lambda bg: {"state": "stopped", "updatedAt": now + 1})
    assert start().ok                                           # 떠서 곧 멈췄다
    lab.mp.setattr(sessionwake, "job_state", lambda bg: {"state": "stopped", "updatedAt": now - 99})
    assert not start().ok                                       # 깨우기 앞의 기록이다
    lab.mp.setattr(sessionwake, "job_state", lambda bg: {"state": "done", "tempo": "active", "updatedAt": now + 1})
    assert not start().ok                                       # 아직 뜨는 중이다 — 옛 `done` 이 남아 있다(이슈 #20887)


def test_a_round_just_launched_on_the_hub_is_waited_for_until_it_shows(lab):
    iid = issue(lab, "")
    launch_row(iid, "done", id8=D)
    tracker.add_session(lab.conn, iid, "n", "", D)
    assert turned(wake(guard=False)) and not lab.ran
    lab.conn.execute("UPDATE work SET updated=?", (work._now(-16),))
    lab.conn.commit()
    assert wake()[0] is True


def test_a_wake_through_the_loopback_is_waited_for_until_it_shows(lab):
    """관제소 PC 의 것이 자기 다리를 지나도 같다."""
    iid = issue(lab, "")
    lab.conn.execute("INSERT INTO work(kind,payload,state,created,updated,result,executor_id) VALUES('resume',?,'done',?,?,'{}','local')",
                     (work._json({"session_id": A, "prompt": "p", "cwd": "/w", "pc": mirror.LOOP, "ask": "a1"}), work._now(), work._now()))
    lab.conn.commit()
    assert sessguard.waits(sessguard.check_start(lab.conn, iid, there=None).reason)
    lab.mp.setattr(sessionwake, "job_state", lambda bg: {"state": "stopped", "updatedAt": time.time() + 1})
    assert sessguard.check_start(lab.conn, iid, there=None).ok


# ── 잠금 ─────────────────────────────────────────────────────────────────────

def test_a_session_of_two_issues_holds_both_and_leaves_nothing(lab):
    one = issue(lab, "")
    two_ = new(lab.conn)
    tracker.add_session(lab.conn, two_, "n", A, A[:8])
    held = []
    lab.at = lambda: held.extend(sessguard._launch_lock(i) for i in (one, two_))
    assert wake()[0] is True and held == [None, None]
    lab.conn.execute("DELETE FROM work")
    lab.conn.commit()
    fd = sessguard._launch_lock(two_)
    got = wake()                                                # 뒤엣것에 지면 앞엣것도 놓는다
    first = sessguard._launch_lock(one)
    assert turned(got) and first is not None
    for f in (fd, first):
        os.close(f)
    assert wake()[0] is True


def test_the_lock_is_let_go_when_the_wake_fails(lab):
    iid = issue(lab, "")
    lab.mp.setattr(dispatch, "_driver_of", lambda p: 1 / 0)
    with contextlib.suppress(Exception):
        wake()
    fd = sessguard._launch_lock(iid)
    assert fd is not None
    os.close(fd)


def test_a_live_session_is_not_woken_twice(lab):
    issue(lab, "")
    lab.mp.setattr(coord, "check_wake", lambda *a, **k: "")
    lab.mp.setattr(sessguard, "registry_rows", lambda *a, **k: [{"bg": A[:8], "sid": A, "status": "idle"}])
    assert isinstance(wake(guard=False), dispatch.Awake) and not lab.ran


def test_a_session_without_an_issue_takes_no_lock(lab):
    lab.mp.setattr(sessguard, "_launch_lock", lambda iid: pytest.fail("잠갔다"))
    assert wake()[0] is True


def test_without_another_pc_waking_is_as_before(conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessguard, "has_far", lambda: False)
    for name in ("_launch_lock", "registry_rows", "hub_launches"):
        monkeypatch.setattr(sessguard, name, lambda *a, **k: pytest.fail("물었다"))
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 열었다"))
    assert sessguard.wake_alone(A, lambda: "떴다", once=True) == ("", "떴다")


# ── 진 쪽의 글 ───────────────────────────────────────────────────────────────

TURN = dispatch.Turn((False, "#1 의 세션을 먼저 띄우는 일이 있다 — 기다린다"))


def test_the_wake_job_keeps_the_text_until_its_turn(monkeypatch):
    """대화 화면, 예약 글, 들고 있던 글이 지나는 길이다."""
    slept, answers = [], [TURN, TURN, (True, "woke")]
    monkeypatch.setattr(sessionchat.time, "sleep", slept.append)
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    assert sessionchat._call_resume(lambda *a: answers.pop(0), A, "글", "/w") == (True, "woke")
    assert slept == [sessionchat.TURN_EVERY_S] * 2
    monkeypatch.setattr(sessionwake, "running", lambda sid: False)
    answers = [TURN]
    assert sessionchat._call_resume(lambda *a: answers.pop(0), A, "글", "/w") == TURN


def test_the_sessions_own_closed_pc_is_not_a_turn(lab):
    issue(lab, "w1")
    lab.mp.setattr(sessguard, "away_why", lambda pc: "w1 이 닿지 않는다" if pc == "w1" else "")
    got = wake(guard=False)
    assert type(got) is dispatch.Shut and got == (False, "w1 이 닿지 않는다") and not lab.ran


def test_a_closed_road_is_not_waited_for_in_the_wake_job(monkeypatch):
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    monkeypatch.setattr(sessionchat.time, "sleep", lambda s: pytest.fail("기다렸다"))
    shut = dispatch.Shut((False, "w1 이 닿지 않는다"))
    assert sessionchat._call_resume(lambda *a: shut, A, "글", "/w") is shut


def test_the_limit_wake_tries_again_next_tick():
    with pytest.raises(limitwake._Later):
        limitwake._wake_dead({"sid": A, "cwd": "/w", "issue_id": 1, "pc": ""}, "글", lambda *a, **k: TURN)


def test_the_decision_answer_is_kept_and_sent_later(lab):
    iid = issue(lab, "")
    rest, logs = {"bg": A[:8], "sid": A, "cwd": "/w"}, []
    lab.mp.setattr(batch, "_decision_live_session", lambda *a: None)
    lab.mp.setattr(batch, "_rested_session", lambda *a: rest)
    lab.mp.setattr(dispatch, "resume_claude", lambda *a, **k: TURN)
    say = lambda park: batch._inject_live(lab.conn, iid, "답", lambda s: logs.append(s) or s, tail="", at="2026-12-26T10:00:00", dids=(7,), park=park)  # noqa: E731
    assert say(True)[0] == "parked"
    assert list(farwait.read(lab.conn, iid).dids) in ([7], ["7"])
    assert batch._pc_still(lab.conn, iid, farwait.read(lab.conn, iid)) == ("", "")      # 막은 것이 풀렸다 — 다음 차례가 다시 넣는다
    assert say(False)[0] == "undelivered"
    lab.mp.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    assert batch._wake_waiter_live(lab.conn, iid, "글")[0] == "far"


def test_the_answer_of_an_issue_without_launch_options_is_kept_too(lab):
    """맡기고 표식을 되살린다 — 버리고 「이슈 화면에서 발사해라」 라고 하면 막 깨어난 세션 곁에 또 띄우게 된다."""
    iid = issue(lab, "")
    tracker.add_issue_tag(lab.conn, iid, tracker.WAIT_DECISION_TAG)
    lab.mp.setattr(batch, "_decision_live_session", lambda *a: None)
    lab.mp.setattr(batch, "_rested_session", lambda *a: {"bg": A[:8], "sid": A, "cwd": "/w"})
    lab.mp.setattr(batch, "_answer_away", lambda *a: None)
    lab.mp.setattr(batch, "_decision_answer_text", lambda *a, **k: "답")
    lab.mp.setattr(batch, "_decision_resume_notify", lambda *a: pytest.fail("사람에게 띄우라고 했다"))
    lab.mp.setattr(dispatch, "resume_claude", lambda *a, **k: TURN)
    got = batch._decision_resume_no_opts(lab.conn, iid, "일", lambda s: s, dids=(7,), at="2026-12-26T10:00:00")
    assert got[0] == "parked" and farwait.read(lab.conn, iid).dids
    assert tracker.WAIT_DECISION_TAG in tracker.get(lab.conn, iid)["tags"]


def test_what_happened_while_waiting_for_the_turn_is_not_read_as_ours(lab, monkeypatch):
    """차례를 기다리는 사이 같은 세션을 다른 자리가 깨웠다 멈췄고 기록도 자랐다. 뒤이은 우리 깨우기가 등록부에 서기 앞이다."""
    iid = issue(lab, "")
    cid = tracker.add_session_chat(lab.conn, iid, A, "m1", "resume", "글", "", state="waking")
    asked, stopped, looks, size, slept = [], [0.0], [0], [0], []

    def resume(*a):
        asked.append(a)
        if len(asked) == 1:
            stopped[0], size[0] = time.time(), 100
            return TURN
        return True, "woke"

    def registry():
        looks[0] += 1
        return [{"sid": A, "bg": A[:8], "sock": "/x"}] if 3 <= looks[0] < 6 else []        # 끝에 사라져 일이 끝난다
    monkeypatch.setattr(sessionchat, "TURN_EVERY_S", 0.01)
    job = {"iid": iid, "sid": A, "chat_id": cid, "mid": "m1", "body": "글", "cwd": "/w", "path": "/t"}
    monkeypatch.setitem(sessionwake._jobs, A, {"job": job, "held": [], "alert": set(), "halt": False, "read": False})
    sessionwake.run(job, resume=resume, registry=registry, size_of=lambda p: size[0], job_state=lambda b: {"state": "stopped", "updatedAt": stopped[0]},
                    read_rows=lambda p: [], lookup=lambda s: {"sock": "/x"}, post=lambda *a: None, connect=tracker.connect, sleep=slept.append)
    got = lab.conn.execute("SELECT state, reason FROM issue_session_chat WHERE id=?", (cid,)).fetchone()
    assert (got["state"], len(asked)) == ("sent", 2), got["reason"]
    assert looks[0] >= 3, "앞에 자란 기록을 떴다는 표로 읽었다"


# ── 보내기의 시한 ─────────────────────────────────────────────────────────────

def test_one_limit_for_every_worktree(monkeypatch):
    clock, spent = [100.0], []
    monkeypatch.setattr(pcmove.time, "monotonic", lambda: clock[0])

    def push(key, pc, refs, sec):
        spent.append(sec)
        clock[0] += sec
        return {}
    monkeypatch.setattr(gather, "push", push)
    monkeypatch.setattr(gather, "_repo", lambda key: types.SimpleNamespace(path="/r"))
    monkeypatch.setattr(gather, "_refs", lambda *a: {})
    monkeypatch.setattr(pcmove, "_held", lambda src, to, t: ("r", "/r", "refs/heads/b", ""))
    until = clock[0] + pcmove.BRING_SEC
    lines = [pcmove._elsewhere("w2", "w1", "", {"path": "/w", "head": "1" * 40, "branch": "b"}, str, until) for _ in range(3)]
    assert spent == [pcmove.BRING_SEC] and "안에 다 못 보냈다" in lines[2][1]
