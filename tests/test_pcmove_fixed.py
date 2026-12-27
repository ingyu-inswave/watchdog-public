"""옮기는 몸의 사고 장면(이슈 #20676 판 7) — 취소와 겹친 「지금 옮긴다」, 늦게 밝혀진 띄우기, 못 띄운 회차, 되풀이하는 까닭."""
import json
import time

import pytest

import batch
import dispatch
import farwait
import issues
import mirror
import pcleave
import pclink
import pcmove
import pcpick
import quarantine
import sessguard
import tracker
from test_far_acts import RESUME
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, told, two, wd  # noqa: F401 — 픽스처
from test_pcmove_facts import cap, hold, worker_known  # noqa: F401
from test_pcmove_go import GOT, lab, leaving, moves  # noqa: F401
from test_pcmove_mark import cut, link, lost  # noqa: F401
from test_pcpick import loads


def sent_row(conn, iid, pc, at, kind="launch", state="uncertain", **more):  # noqa: F811
    with conn:
        return conn.execute("INSERT INTO work(kind, issue_id, payload, state, created, updated, result, executor_id) VALUES (?,?,?,?,?,?,'{}','local')",
                            (kind, None if kind == "resume" else iid, json.dumps({"pc": pc, "ask": "x1", **more}), state, at, at)).lastrowid


def said(conn, iid, head=""):  # noqa: F811
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith(head)]


def test_a_launch_that_turns_up_late_does_not_take_the_moved_round(lab, conn, lost):  # noqa: F811
    lab.full = {"w2"}
    n = sent_row(conn, lost, "w1", "2026-12-20T09:00:00")
    lab.go()
    r = dict(conn.execute("SELECT * FROM work WHERE id=?", (n,)).fetchone())
    r["payload"] = json.loads(r["payload"])
    issues.bind_settled(conn, r, {"id8": B[:8], "rc": 0, "pc": "w1", "via": "x", "out": ""})
    tracker.moved_late(conn, lost, "w1", B[:8], r["created"])
    assert farwait.read(conn, lost).round
    lab.full = set()
    pcmove._start_round(conn, lost)
    assert lab.launched == [(lost, "w2")] and any("이 세션을 멈춘다" in t for t in said(conn, lost))


def test_a_round_taken_for_the_old_pc_is_launched_on_the_next(lab, conn, lost, told):  # noqa: F811
    lab.full = {"w2"}
    lab.go()
    farwait._write(conn, lost, farwait.read(conn, lost)._replace(taken={"at": "2026-12-26T01:00:00", "mark": False}))
    conn.commit()
    sent_row(conn, lost, "w2", tracker._now())
    farwait.moved(conn, lost, "w2", "w3", "w3 에 뜨기를 기다린다", tracker._now(), {"by": "event", "why": "x"})
    conn.commit()
    lab.full = set()
    batch.resume_on_pc(conn, [dict(tracker.get(conn, lost))])
    assert len(lab.launched) == 1 and told == []


def test_facts_without_any_worker_answer(conn):  # noqa: F811
    conn.execute("DELETE FROM pc WHERE name<>'hub'")
    conn.commit()
    f = pcpick.Facts(conn)
    assert not f.far and f.takes("", "edge") in ("", None) and f.live("") == (0, 0)


# ── 이어진 채 옮기기와 취소 ───────────────────────────────────────────────────

class Scene:
    def __init__(self, conn):  # noqa: F811
        self.conn, self.ran, self.snap = conn, [], [time.time()]

    def upto_carry(self, status="busy"):
        """멈추고, 사라진 것을 보고, 두 번 뜬 데까지 — 다음 부름이 옮긴다."""
        alive("w1", far_row(A, status=status))
        pcmove.leave_all(self.conn, "w1")
        alive("w1")
        for _ in range(2):
            pcmove.leave_all(self.conn, "w1")
            self.snap[0] = max(self.snap[0], time.time()) + 60


def die(monkeypatch, pc="w1", *rows):
    """돌던 다리가 죽고 마지막 허가가 50분 전이다."""
    cut(pc, *rows)
    link(pc)
    held = pclink._held
    monkeypatch.setattr(pclink, "_held", lambda p: not p.endswith(f"link-{pc}.lock") and held(p))


@pytest.fixture
def scene(conn, two, local, told, lost, monkeypatch):  # noqa: F811
    """진짜 가드와 진짜 띄우기. 대역은 부탁의 소켓 너머와 운반이다."""
    two["w1"].tell()
    two["w2"].tell()
    hold(monkeypatch)
    leaving(conn)
    alive("w2")
    cap(A, 2)
    loads(hub=5.0, w1=0.1, w2=0.2)
    s = Scene(conn)
    for pc, r in two.items():
        def say(name, args, pc=pc):
            s.ran.append((pc, name))
            return "done", {"stopped": True, "out": "stopped"} if name == "stop" else {"rc": 0, "out": f"backgrounded · {B[:8]} · 이름", "id8": B[:8], "via": "이름"}
        r.say = say
    monkeypatch.setattr(pcmove, "_snapped", lambda pc: s.snap[0])
    monkeypatch.setattr(pcmove, "_trees", lambda c, n, pc: ([], []))
    monkeypatch.setattr(pcmove, "CLEAR_SEC", 0)
    monkeypatch.setattr(issues, "_await_seen", lambda *a, **k: None)
    monkeypatch.setattr(pcmove, "carry", lambda *a: json.loads(json.dumps(GOT)))
    return s


def test_leaving_writes_the_stopped_session_down_and_goes_on_elsewhere(scene, conn, lost):  # noqa: F811
    scene.upto_carry()
    assert pcmove.leave_all(conn, "w1") == "" and scene.ran == [("w1", "stop"), ("w2", "launch")]
    assert {x["bg"] for x in quarantine.read("w1")["sids"]} == {"", A[:8]} and pcmove._steps() == {}


def test_a_cancel_in_the_middle_of_a_carry_moves_nothing(scene, conn, lost, monkeypatch):  # noqa: F811
    """둘째 이슈에는 손도 안 대고, 멈춘 첫째는 같은 PC 에서 잇는다."""
    other = new(conn, "cc" + A[2:], pc="w1")
    carried = []

    def carry(c, iid, src, to):
        carried.append(iid)
        pcleave.cancel(c, "w1")
        return json.loads(json.dumps(GOT))
    monkeypatch.setattr(pcmove, "carry", carry)
    scene.upto_carry()
    alive("w1", far_row("cc" + A[2:]))
    scene.ran.clear()
    assert "취소" in pcmove.leave_all(conn, "w1")
    assert len(carried) == 1 and not moves(conn, lost) and not moves(conn, other) and quarantine.read("w1") is None
    assert scene.ran == [("w1", "launch")] and pcmove._steps() == {}


@pytest.mark.parametrize("order", ["before", "after"])
def test_waking_the_stopped_session_never_makes_two(scene, conn, lost, monkeypatch, order):  # noqa: F811
    """취소한 뒤 멈춘 세션의 대화에 글을 보낸다. 그 부탁의 행이 옮긴 표시보다 먼저면 옮기기가, 뒤면 깨우기가 물러선다."""
    wake = {"session_id": A, "prompt": "이어서", "cwd": "/srv"}
    if order == "before":
        def carry(c, iid, src, to):
            pcleave.cancel(c, "w1")
            assert sessguard.check_wake(c, A[:8], resume=True) == ""
            sent_row(c, iid, "w1", tracker._now(), "resume", "started", **wake)
            leaving(c)                                  # 곧바로 다시 뺀다 — 취소를 보는 것만으로는 못 막는다
            return json.loads(json.dumps(GOT))
        monkeypatch.setattr(pcmove, "carry", carry)
        scene.upto_carry()
        assert "이어 띄" in pcmove.leave_all(conn, "w1")
        assert not moves(conn, lost) and quarantine.read("w1") is None and ("w2", "launch") not in scene.ran
    else:
        scene.upto_carry()
        pcmove.leave_all(conn, "w1")
        leaving(conn, "")
        assert sessguard.check_wake(conn, A[:8], resume=True)
        with pytest.raises(dispatch.Elsewhere, match="옮겨 갔다"):            # 가드를 앞서 지났어도 보내기 바로 앞에서
            dispatch._takes("w1", resume=A)
        assert "resume" not in {n for _p, n in scene.ran}


def test_a_launch_to_the_old_pc_is_not_sent_after_the_move(scene, conn, lost, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pcmove, "_start_round", lambda c, i: None)
    assert sessguard.moved_off(conn, "w1", lost) == ""
    scene.upto_carry()
    pcmove.leave_all(conn, "w1")
    assert sessguard.waits(sessguard.moved_off(conn, "w1", lost)) and sessguard.moved_off(conn, "w2", lost) == ""


@pytest.mark.parametrize("status,n", [("busy", 1), ("idle", 0)])
def test_the_pc_dies_after_the_session_was_stopped(scene, conn, lost, monkeypatch, status, n):  # noqa: F811
    """멈춘 것은 산 목록에 없다. 일하던 것이었다는 것은 걸음의 기록에만 있다."""
    if not n:
        tracker.add_issue_tag(conn, lost, tracker.WAIT_DECISION_TAG)
    alive("w1", far_row(A, status=status))
    pcmove.leave_all(conn, "w1")
    die(monkeypatch)
    pcmove.run(tracker.connect)
    assert moves(conn, lost)[0]["to_pc"] == "w2" and scene.ran.count(("w2", "launch")) == n


@pytest.mark.parametrize("again", [False, True])
def test_a_cancel_after_the_stop_goes_on_where_it_was(scene, conn, lost, again):  # noqa: F811
    """사람이 그새 다시 띄웠으면 건드리지 않는다."""
    alive("w1", far_row(A, status="busy"))
    pcmove.leave_all(conn, "w1")
    alive("w1", *([far_row(A)] if again else []))
    pcleave.cancel(conn, "w1")
    pcmove.unleft(conn)
    pcmove.unleft(conn)
    assert scene.ran == [("w1", "stop"), *([] if again else [("w1", "launch")])] and pcmove._steps() == {}


def test_a_session_that_does_not_stop_says_why_and_the_next_one_gets_its_turn(scene, conn, lost, two):  # noqa: F811
    c = "cc" + A[2:]
    new(conn, c, pc="w1")
    asked = []

    def say(name, args):
        asked.append(args["bg_id"])
        return "done", {"stopped": False, "out": "권한이 없다"}
    two["w1"].say = say
    alive("w1", far_row(A), far_row(c))
    assert "권한이 없다" in pcmove.leave_all(conn, "w1") and set(asked) == {A[:8], c[:8]}


def test_an_issue_moved_in_but_not_started_leaves_too(scene, conn, lost):  # noqa: F811
    """w1 로 옮겨 와 자리를 기다리는 이슈 — 거기 세션이 없어도 뺄 때 함께 간다."""
    conn.execute("UPDATE issue_session SET pc='w9', moved_at='2026-12-26T01:00:00', moved_to='w1' WHERE issue_id=?", (lost,))
    conn.execute("INSERT INTO pc_move(pc, issue_id, to_pc, done_at, back_at, more) VALUES ('w9',?,'w1','2026-12-26T01:00:00','x',?)", (lost, json.dumps({"launch": True, "src": "w9"})))
    conn.commit()
    alive("w1")
    assert pcmove.leave_all(conn, "w1") == "" and scene.ran == [("w2", "launch")] and moves(conn, lost)[-1]["to_pc"] == "w2"


# ── 못 옮기고 못 띄운 것 ────────────────────────────────────────────────────

def test_a_launch_that_failed_is_said_once(scene, conn, lost, two, told, monkeypatch):  # noqa: F811
    """진짜 띄우기가 w2 에서 진다. 카드가 까닭을 말하고, 까닭은 `shown` 으로 읽힌다. 뜨면 사라진다."""
    cards = []
    monkeypatch.setattr(pcmove, "_tell", lambda c, pc, did, stuck: cards.append(pcmove.moved_text(c, pc, {"issues": {}, "moved": did}, stuck)[1]))
    leaving(conn, "")
    die(monkeypatch, "w1", far_row(A))
    two["w2"].say = lambda name, args: ("done", {"rc": 1, "out": "not logged in", "id8": "", "via": ""})
    for _ in range(3):
        pcmove.run(tracker.connect)
        pcmove.tell_unstarted(conn)
    assert len(cards) == 1 and "1개는 못 띄웠다(" in cards[0] and "not logged in" in cards[0] and told == []
    x = pcmove.facts(conn, time.time())["w1"]["unstarted"][lost]
    assert pcmove.shown(x) == (pcmove.WAITING, "unstarted") and "not logged in" in pcmove.why_text("unstarted", "w1", stuck=x["stuck"]["why"])
    tracker.add_session(conn, lost, "x", "", B[:8], pc="w2")
    assert pcmove.facts(conn, time.time())["w1"]["unstarted"] == {}


def test_a_round_that_waited_and_then_failed_is_said_once(lab, conn, lost, told, monkeypatch):  # noqa: F811
    lab.full = {"w2"}
    lab.go()
    pcmove.tell_unstarted(conn)
    assert told == [] and "자리를 기다린다" in lab.cards[-1][2]
    lab.full = set()
    monkeypatch.setattr(batch, "_launch_parked", lambda *a, **k: "launch-failed: 로그인이 풀렸다")
    batch.resume_on_pc(conn, [dict(tracker.get(conn, lost))])
    for _ in range(3):
        pcmove.tell_unstarted(conn)
    assert len(told) == 1 and "로그인이 풀렸다" in str(told)


@pytest.mark.parametrize("code", ["unsure", "away"])
def test_the_same_reason_again_and_again_reaches_a_person(lab, conn, lost, code):  # noqa: F811
    lab.repos["w2"] = (code, "답이 없다")
    for _ in range(6):
        lab.go()
    assert len(said(conn, lost, "[PC 옮기기]")) == 1 and len(lab.cards) == 1 and "답이 없다" in lab.cards[0][2]
    x = pcmove.facts(conn, time.time())["w1"]["issues"][lost]
    assert pcmove.shown(x) == (pcmove.WAITING, "stuck") and x["stuck"]["skip"] == ["w2"]
    seen = []
    real = pcmove._target
    try:
        pcmove._target = lambda c, i, k, skip: seen.append(set(skip)) or real(c, i, k, skip)
        lab.go()
    finally:
        pcmove._target = real
    assert seen[0] == {"w1", "w2"} and seen[1] == {"w1"}         # 다른 곳이 없으면 다시 거기로


def test_a_pc_whose_state_cannot_be_read_is_said_once(lab, conn, lost, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pcpick.Facts, "takes", lambda *a: 1 / 0)
    for _ in range(5):
        pcmove._tell_unknown(conn, pcmove.facts(conn, time.time()))
    assert len(lab.cards) == 1 and "형편을 못 읽는다" in lab.cards[0][2] and not moves(conn, lost)[0]["done_at"]


def test_the_card_goes_out_when_it_died_before_telling(lab, conn, lost, monkeypatch):  # noqa: F811
    real = pcmove._tell
    monkeypatch.setattr(pcmove, "_tell", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        lab.go()
    monkeypatch.setattr(pcmove, "_tell", real)
    assert pcmove._uncarded(conn)
    lab.go()
    lab.go()
    assert [c[1] for c in lab.cards] == ["w1 의 이슈 1개를 옮겼다"] and not pcmove._uncarded(conn)


# ── 발사문과 자리 ───────────────────────────────────────────────────────────

def test_going_back_to_where_the_work_is(lab, conn, lost, monkeypatch):  # noqa: F811
    """하던 일은 w2 에 있고 w1 에는 떴는지 모르는 것뿐이다. w2 도 끊기면 w2 의 것을 옮긴다."""
    conn.execute("DELETE FROM issue_session WHERE issue_id=?", (lost,))
    conn.commit()
    tracker.add_session(conn, lost, "t", claude_sid=B, bg_id=B[:8], pc="w2", at="2026-12-10T09:00:00")
    cut("w1")
    alive("w2")
    sent_row(conn, lost, "w1", "2026-12-20T09:00:00")
    lab.full = {"w2"}
    lab.go()
    note = pcmove.moved_note(tracker.get(conn, lost))
    assert lab.carried == [] and "앞 회차는 w2 에서 돌았다" in note and "w2 에서 하던 워크트리가 그대로 있다" in note and "w1 에서 회차가 떴는지 모른다" in note and "워크트리는 없었다" not in note
    assert pcmove._source(conn, lost, "w2")[0] == "w2"


def test_a_first_launch_that_may_have_started(lab, conn, lost):  # noqa: F811
    conn.execute("DELETE FROM issue_session WHERE issue_id=?", (lost,))
    conn.commit()
    cut("w1")
    alive("w2")
    sent_row(conn, lost, "w1", "2026-12-20T09:00:00")
    lab.go()
    assert lab.launched == [(lost, "w2")] and "1개는 w2 에서 이어 간다" in lab.cards[-1][2]
    assert not any("관제소 PC" in t for t in said(conn, lost, "[PC 옮김]"))


def test_the_note_survives_an_unreadable_mirror(conn, lost, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessguard, "has_far", lambda: (_ for _ in ()).throw(sessguard.RegistryError("못 읽었다")))
    assert pcmove.moved_note(tracker.get(conn, lost)) == ""


@pytest.mark.parametrize("status,n", [("busy", 1), ("idle", 0), ("", 0)])
def test_a_plain_chat_starts_again_only_when_a_turn_was_running(lab, conn, lost, status, n):  # noqa: F811
    conn.execute("UPDATE issue SET kind=? WHERE id=?", (tracker.CHAT_KIND, lost))
    conn.commit()
    cut("w1", far_row(A, status=status))
    lab.go()
    assert len(lab.launched) == n and moves(conn, lost)[0]["to_pc"] == "w2"


# ── 조정자 ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ago,free", [(3000, True), (300, False)])
def test_a_coordinator_with_no_issue_is_let_go(lab, conn, lost, monkeypatch, ago, free):  # noqa: F811
    import coord
    import sessionctl
    c = "ee" + A[2:]
    tracker.coord_slot_set(conn, c, c[:8], 1)
    cut("w1", far_row(c, name="조정자"))
    link(ago=ago)
    monkeypatch.setattr(sessionctl, "heeds_permit", lambda sid, pc: True)
    with pytest.raises(coord.Elsewhere):
        coord.slot_state(tracker.coord_slot(conn))
    got = pcmove.facts(conn, time.time())
    assert bool(pcmove._lost_slot(conn, got)) is free
    pcmove.let_slot_go(conn, got, time.time())
    pcmove.let_slot_go(conn, got, time.time())
    if free:
        assert coord.slot_state(tracker.coord_slot(conn))[0] == "gone" and coord.slot_pc(conn) == ""
        assert [x["bg"] for x in quarantine.read("w1")["sids"]] == [c[:8]] and not pcmove._lost_slot(conn, got)
    else:
        assert quarantine.read("w1") is None


def test_a_second_move_finds_what_was_shown_at_the_second_place(lab, conn, lost):  # noqa: F811
    """원본은 w1 의 것이어도 보여 주던 파일은 w2 의 자리에 있다."""
    lab.full = {"w2"}
    lab.go()
    conn.execute("INSERT INTO show(key, kind, target, workdir, issue, created, pid, pc) VALUES ('k','file',?,?,?,'t',7,'w2')", (GOT["path"] + "/a.md", GOT["path"], lost))
    conn.commit()
    src, before = pcmove._source(conn, lost, "w2")
    x = {"busy": False, "unsure": False, "live": 0}

    def by(c, iid, pc, to, now, **kw):
        with c:
            kw["then"]([])
    pcmove._mark(conn, lost, "w2", "w3", src, before, {**GOT, "path": "/srv/r3/i1"}, x, False, by=by)
    assert src == "w1" and tuple(conn.execute("SELECT pc, target, workdir FROM show").fetchone()) == ("w3", "/srv/r3/i1/a.md", "/srv/r3/i1")
    assert farwait.read(conn, lost).round and farwait.read(conn, lost).pc == "w3"
