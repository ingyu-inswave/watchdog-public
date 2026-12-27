"""옮긴 표시와 격리 파일은 함께 서고, 옮긴 회차는 이 이슈의 세션이 아니다(이슈 #20676 판 7)."""
import json
import os
import threading
import time

import pytest

import mirror
import pclink
import pcmove
import pcs
import quarantine
import sessguard
import tracker
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, two, wd  # noqa: F401 — 픽스처

NOW = "2026-12-26T12:00:00"


def link(pc="w1", ago=3000, state=pclink.CUT, **more):
    """끊긴 다리의 상태 파일. `ago` 는 마지막 허가 뒤의 초이고 None 이면 준 적이 없다."""
    os.makedirs(pclink.run_path(), exist_ok=True)
    when = {} if ago is None else {"permit": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - ago))}
    with open(pclink.run_path(f"link-{pc}.json"), "w", encoding="utf-8") as f:
        json.dump({"name": pc, "state": state, "why": "", "since": "", "holds": True, **when, **more}, f)


def cut(pc="w1", *rows):
    alive(pc, *rows)
    os.utime(os.path.join(mirror.root(), pc, "live.json"), (time.time() - 3000,) * 2)


@pytest.fixture
def lost(conn, site):  # noqa: F811
    """w1 에서 돌던 이슈 하나. w1 이 50분째 안 닿고 마지막 목록에는 그 세션이 살아 있다."""
    iid = new(conn, A, pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    conn.commit()
    cut("w1", far_row(A))
    link()
    return iid


def row_of(conn, iid):
    return tracker.sessions_for(conn, iid)[0]


def test_옮긴_이슈는_새_PC_에_뜨고_옛_세션은_산_것이_아니다(conn, lost):
    assert not sessguard.check_start(conn, lost, there=None).ok
    pcmove.mark(conn, lost, "w1", "w2", NOW, head="h", wip="p", target="box")
    s = row_of(conn, lost)
    assert (s["pc"], s["moved_at"], s["moved_to"]) == ("w1", NOW, "w2")
    assert [x["bg"] for x in quarantine.read("w1")["sids"]] == ["", A[:8]]
    rows = sessguard.registry_rows()
    assert not [r for r in rows if r["bg"] == A[:8]] and not sessguard.live_bound(conn, lost, rows)
    assert sessguard.launch_pc(conn, lost, rows=rows) == "w2" and sessguard.check_start(conn, lost, there=None).ok
    assert sessguard.launch_spots(conn, [lost])[lost][0] == "w2"
    assert sessguard.elsewhere(A, A[:8]) == "w1", "기록을 읽고 끄는 자리는 옛 PC 에서 찾는다"
    assert "옮겨 갔다" in sessguard.check_wake(conn, A[:8], resume=True)
    [m] = tracker.pc_moves(conn, "w1")
    assert (m["issue_id"], m["to_pc"], m["head"], m["wip"], m["done_at"]) == (lost, "w2", "h", "p", NOW)
    pcmove.mark(conn, lost, "w1", "w2", "2026-12-26T13:00:00", head="h", wip="p")
    assert row_of(conn, lost)["moved_at"] == NOW and len(quarantine.read("w1")["sids"]) == 2


def test_관제소_PC_로_옮긴_것과_옮긴_뒤의_회차(conn, lost):
    pcmove.mark(conn, lost, "w1", "", NOW)
    assert sessguard.far_home(conn, lost) == "" and sessguard._ran(conn, lost) == ""
    tracker.add_session(conn, lost, "t2", claude_sid=B, bg_id=B[:8], pc="w2")
    conn.execute("UPDATE issue_session SET created='2099-01-01T00:00:00' WHERE bg_id=?", (B[:8],))
    conn.commit()
    alive("w2", far_row(B))
    assert sessguard.far_home(conn, lost) == "w2" and not sessguard.check_start(conn, lost).ok


def test_격리가_끝난_뒤_다시_살아난_옛_세션은_가드가_본다(conn, lost):
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    alive("w1", far_row(A))
    assert sessguard._bound(conn, lost) == [], "멈추는 중이다"
    os.unlink(quarantine.path("w1"))
    assert sessguard._bound(conn, lost) and not sessguard.check_start(conn, lost, there=None).ok
    alive("w1")
    assert sessguard._bound(conn, lost) == []


@pytest.mark.parametrize("how", [{"ago": 100}, {"ago": None}, {"state": pclink.CUT, "permit": "어제"}])
def test_돌아왔거나_모르면_아무것도_안_옮긴다(conn, lost, how):
    link(**how)
    with pytest.raises(pcmove.CameBack):
        pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert quarantine.read("w1") is None and not row_of(conn, lost)["moved_at"] and tracker.pc_moves(conn) == []
    quarantine.add("w1", [{"sid": B, "bg": B[:8], "issue": 99}])        # 앞서 옮긴 다른 이슈의 것은 안 거둔다
    with pytest.raises(pcmove.CameBack):
        pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert [s["issue"] for s in quarantine.read("w1")["sids"]] == [99]


def test_파일을_못_적으면_표시도_없고_도중에_죽으면_다시_불러_끝낸다(conn, lost, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(quarantine, "_write", lambda *a: (_ for _ in ()).throw(OSError("꽉 찼다")))
        with pytest.raises(OSError):
            pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert not row_of(conn, lost)["moved_at"]
    with monkeypatch.context() as m:
        m.setattr(tracker, "session_moved", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert quarantine.read("w1") and not row_of(conn, lost)["moved_at"], "파일이 먼저다"
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert row_of(conn, lost)["moved_at"] == NOW


def test_옮긴_뒤에_떴다고_밝혀진_띄우기도_옮긴_것이다(conn, lost):
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    tracker.add_session(conn, lost, "t2", claude_sid=B, bg_id=B[:8], pc="w1")
    tracker.moved_late(conn, lost, "w1", B[:8], "2026-12-26T11:00:00")
    got = {s["bg_id"]: s["moved_to"] for s in tracker.sessions_for(conn, lost) if s["moved_at"]}
    assert got == {A[:8]: "w2", B[:8]: "w2"} and sessguard.launch_pc(conn, lost) == "w2"
    conn.execute("UPDATE issue_session SET moved_at='', moved_to='' WHERE bg_id=?", (B[:8],))
    tracker.moved_late(conn, lost, "w1", B[:8], "2026-12-26T12:00:01")          # 옮긴 뒤에 시킨 것
    assert not next(s for s in tracker.sessions_for(conn, lost) if s["bg_id"] == B[:8])["moved_at"]


def test_그래도_뺀_PC_를_다시_더하면_다른_데서_이어_간_이슈의_옛_세션만_격리된다(conn, lost, monkeypatch):
    other = new(conn, "c" * 8 + "-1", pc="w1")
    conn.execute("DELETE FROM pc WHERE name='w1'")
    tracker.add_session(conn, lost, "t2", claude_sid=B, bg_id=B[:8], pc="w2")
    conn.execute("UPDATE issue_session SET created='2099-01-01T00:00:00' WHERE bg_id=?", (B[:8],))
    conn.commit()
    fields = {"name": "w1", "ssh": "box", "jobs": "session"}
    pcs._hub_row(conn, fields, None, [], time.time())
    got = quarantine.read("w1")
    assert [(s["bg"], s["issue"]) for s in got["sids"]] == [(A[:8], lost)] and got["target"] == "box" and other
    monkeypatch.setattr(quarantine, "_write", lambda *a: (_ for _ in ()).throw(OSError("꽉 찼다")))
    with pytest.raises(pcs.Refused):
        pcs._hub_row(conn, fields, None, [], time.time())


def test_끝난_것을_보고_뺀_PC_는_격리하지_않는다(conn, lost):
    tracker.add_session(conn, lost, "t2", claude_sid=B, bg_id=B[:8], pc="w2")
    conn.execute("INSERT INTO setting(key, value, updated) VALUES (?, '2026-12-20T00:00:00', '')", (tracker.PC_LEFT + "w1",))
    conn.commit()
    pcmove.rejoin(conn, "w1", "box")
    assert quarantine.read("w1") is None


# ── 옮기는 순간의 경합 ───────────────────────────────────────────────────────

@pytest.fixture
def running(monkeypatch):
    """w1 의 다리 프로세스가 산 것으로 보인다."""
    held = pclink._held
    monkeypatch.setattr(pclink, "_held", lambda p: p.endswith("link-w1.lock") or held(p))


def said_off(conn, iid=0):
    """사람이 w1 이 꺼진 것을 보고 「옮긴다」를 눌렀다."""
    assert pcmove.choose(conn, "w1", iid, "seen", by="나", now=NOW) == ""


@pytest.mark.parametrize("sure", [False, True])
@pytest.mark.parametrize("state", [pclink.LINKED, pclink.HELD])
def test_격리로_돌아온_PC_도_돌아온_것이다(conn, lost, running, sure, state):
    """첫 이슈를 옮긴 뒤 돌아온 PC 는 언제나 격리다. 허가의 때도 안 바뀐다."""
    link()
    said_off(conn)
    link(state=state)
    with pytest.raises(pcmove.CameBack, match="다시 이어졌다"):
        pcmove.mark(conn, lost, "w1", "w2", NOW, sure=sure)
    assert quarantine.read("w1") is None and not row_of(conn, lost)["moved_at"]


def test_격리_파일을_안_보는_옛_다리가_돌면_안_옮긴다(conn, lost, running):
    link(holds=None)
    with pytest.raises(pcmove.CameBack, match="옛 코드"):
        pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert "옛 코드" in pcmove.choose(conn, "w1", 0, "move", by="나", now=NOW)
    link()
    pcmove.mark(conn, lost, "w1", "w2", NOW)


def test_꺼진_것을_봤다는_말은_그_뒤에_한_번도_안_이어진_동안만_듣는다(conn, lost, running):
    """허가를 안 주는 PC 에는 묵는 허가가 없다. 브랜치를 옮기는 몇 분 사이에 돌아왔다 다시 끊긴 PC 는 산 PC 다."""
    link(ago=None, hand=True, met="m1", back="b1")
    with pytest.raises(pcmove.CameBack, match="꺼진 것을 본 사람이 없다"):
        pcmove.mark(conn, lost, "w1", "w2", NOW, sure=True)
    said_off(conn)
    link(ago=None, hand=True, met="m2", back="b1")                  # 격리로 이어졌던 것도 켜진 것이다
    with pytest.raises(pcmove.CameBack):
        pcmove.mark(conn, lost, "w1", "w2", NOW, sure=True)
    said_off(conn, lost)
    link(ago=None, hand=True, met="m2", back="b1", state=pclink.REFUSED)
    with pytest.raises(pcmove.CameBack, match="켜져 있다"):
        pcmove.mark(conn, lost, "w1", "w2", NOW, sure=True)
    link(ago=None, hand=True, met="m2", back="b1")
    pcmove.mark(conn, lost, "w1", "w2", NOW, sure=True)
    pcmove.mark(conn, lost, "w1", "w2", NOW, sure=True)
    assert row_of(conn, lost)["moved_at"] == NOW


def test_옮기는_사이에_누른_기다린다를_듣는다(conn, lost):
    assert pcmove.choose(conn, "w1", lost, "wait", by="나", now=NOW) == ""
    with pytest.raises(pcmove.CameBack, match="기다린다"):
        pcmove.mark(conn, lost, "w1", "w2", NOW)


@pytest.mark.parametrize("alive_now", [True, False])
def test_상태를_못_읽었으면_그사이_이어졌는지_모른다(conn, lost, running, monkeypatch, alive_now):
    if not alive_now:
        monkeypatch.setattr(pclink, "_held", lambda p: False)
    link()
    said_off(conn)
    with open(pclink.run_path("link-w1.json"), "w") as f:
        f.write("{")
    with pytest.raises(pcmove.CameBack):
        pcmove.mark(conn, lost, "w1", "w2", NOW, sure=True)
    assert quarantine.read("w1") is None


def test_둘이_함께_옮기면_뒤의_것이_앞의_격리_줄을_안_거둔다(conn, lost, monkeypatch):
    real, at, go, whys = quarantine.add, threading.Event(), threading.Event(), []

    def add(*a, **k):
        if threading.current_thread() is one and not at.is_set():
            at.set()
            go.wait(10)
        return real(*a, **k)

    def run():
        c = tracker.connect()
        try:
            pcmove.mark(c, lost, "w1", "w2", NOW)
        except pcmove.CameBack as e:
            whys.append(e)
        finally:
            c.close()
    monkeypatch.setattr(quarantine, "add", add)
    one, two = threading.Thread(target=run), threading.Thread(target=run)
    one.start()
    assert at.wait(10)
    two.start()
    two.join(0.3)
    assert two.is_alive(), "앞의 것이 끝나기를 기다린다"
    go.set()
    one.join(10)
    link(ago=0)
    two.join(10)
    with pytest.raises(pcmove.CameBack):
        pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert row_of(conn, lost)["moved_at"] and [s["bg"] for s in quarantine.read("w1")["sids"]] == ["", A[:8]]


def test_앞의_끊김에서_옮긴_행은_다시_끊긴_이슈의_것과_따로_남는다(conn, lost):
    link(met="m1", back="b1")
    pcmove.mark(conn, lost, "w1", "w2", NOW, head="h1")
    link(met="m2", back="m2")
    os.unlink(quarantine.path("w1"))
    tracker.add_session(conn, lost, "t2", claude_sid=B, bg_id=B[:8], pc="w1")
    conn.commit()
    pcmove.mark(conn, lost, "w1", "w2", "2026-12-26T15:00:00", head="h2")
    assert [(r["head"], bool(r["back_at"])) for r in conn.execute("SELECT * FROM pc_move ORDER BY id")] == [("h1", True), ("h2", False)]


def test_옮긴_뒤_아직_안_뜬_이슈를_팀으로_올려도_옮긴_PC_에서_이어_간다(conn, lost):
    import teampromote
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert pcmove.choose(conn, "w1", lost, "wait", by="나", now=NOW), "이미 옮겼다"
    to = new(conn, "d" * 8 + "-1", pc="")
    conn.execute("DELETE FROM issue_session WHERE issue_id=?", (to,))
    conn.commit()
    assert teampromote.rebind_after_promote(conn, lost, to) == [] == teampromote.rebind_after_promote(conn, lost, to)
    assert sessguard._ran(conn, to) == "w2" == sessguard.launch_pc(conn, to) and len(tracker.sessions_for(conn, to)) == 1
    assert [m["issue_id"] for m in tracker.pc_moves(conn, "w1")] == [to] and tracker.moves_done(conn, to) == {"w1": NOW}


def test_올린_이슈에서_고른_기다린다도_따라간다(conn, lost):
    import teampromote
    assert pcmove.choose(conn, "w1", lost, "wait", by="나", now=NOW) == ""
    to = new(conn, "d" * 8 + "-1", pc="")
    teampromote.rebind_after_promote(conn, lost, to)
    assert [(m["issue_id"], m["choice"]) for m in tracker.pc_moves(conn, "w1")] == [(to, "wait")]


def test_물러설_것이면_격리_파일에_줄을_안_세운다(conn, lost, running, monkeypatch):
    """줄이 잠깐이라도 서면 격리의 `clear` 가 읽고 안 옮긴 세션을 멈춘다."""
    link(state=pclink.HELD)
    quarantine.add("w1", [{"sid": B, "bg": B[:8], "issue": 99}])
    monkeypatch.setattr(quarantine, "add", lambda *a, **k: pytest.fail("줄을 세웠다"))
    with pytest.raises(pcmove.CameBack, match="다시 이어졌다"):
        pcmove.mark(conn, lost, "w1", "w2", NOW)


def test_파일을_적는_사이에_돌아오면_줄을_거둔다(conn, lost, running, monkeypatch):
    add = quarantine.add
    monkeypatch.setattr(quarantine, "add", lambda *a, **k: (add(*a, **k), link(state=pclink.LINKED)))
    with pytest.raises(pcmove.CameBack, match="다시 이어졌다"):
        pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert quarantine.read("w1") is None and not row_of(conn, lost)["moved_at"]
