"""이슈 #20676 판 7 task 3 — 새 이슈의 세션을 띄울 PC 고르기.

다리와 관제소는 `test_far_launch` 의 것이다. PC 의 표본은 콘솔이 적는 `pcs.json` 을 여기서 적는다."""
import json
import os
import sqlite3
import time

import pytest

import batch
import config
import defaults
import dispatch
import driver
import farwait
import gather
import issues
import launchgate
import mirror
import pace
import pcpick
import pcready
import pcs
import plainchat
import plainlist
import repo_pick
import repos
import sessguard
import tracker
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import Asked, OUT, _paths, auto as fire, conn, form, hand, local, logs, new, press, told  # noqa: F401 — 픽스처
from test_mirror_read import A, B, C, Pc, far_row, here, signed  # noqa: F401 — 픽스처

NOW = 1_800_000_000.0
PC = {"slots": 1, "jobs": "session", "session_slots": 2, "on_mode": "always", "rank": 1, "only_on_power": 0, "only_on_net": "", "wd_dir": ""}


MEM_TIGHT = pace.mem_tight         # 픽스처가 바꾸기 앞의 것
_HERE = []


@pytest.fixture(autouse=True)
def mine(monkeypatch):
    _HERE.clear()
    monkeypatch.setattr(sessguard, "_claude_rows", lambda *a, **k: [dict(r) for r in _HERE])


@pytest.fixture
def ready(monkeypatch):
    """갖출 것을 다 본 PC 들."""
    got = {"w1", "w2"}
    monkeypatch.setattr(pcready, "ok", lambda name: name in got)
    monkeypatch.setattr(pcready, "takes", lambda name, key: (name in got, "" if name in got else pcready.state(name)["why"]))
    monkeypatch.setattr(pace, "mem_tight", lambda pc="": False)
    return got


@pytest.fixture
def two(conn, wd, ready, monkeypatch):  # noqa: F811
    """작업자 둘과 관제소 PC. 세 곳 다 저장소가 있고 자리는 작업자가 둘씩이다. `w1` 이 가장 한가하다."""
    roads = {pc: Asked(wd, pc) for pc in ("w1", "w2")}
    monkeypatch.setattr(gather, "lead", lambda key, pc, sec: "")
    pcs.add(conn, {**PC, "name": "hub", "ssh": "local", "session_slots": 0, "rank": 3}, NOW)
    for i, pc in enumerate(roads):
        pcs.add(conn, {**PC, "name": pc, "ssh": f"me@{pc}", "rank": 2 - i}, NOW)
        alive(pc)
    loads(hub=0.5, w1=0.1, w2=0.2)
    yield roads
    for r in roads.values():
        r.shut()


def alive(pc, *rows, places=None):
    """`pc` 의 산 목록 한 벌."""
    folder = [dict(r)["local_path"] for r in _paths()] if places is None else places
    data = json.dumps({"rows": list(rows), "boot": "b1", "repos": folder, "trust": folder}).encode()
    p = Pc(pc)
    p.sink.take({"feed": "live", "len": len(data)}, data)
    return p


def loads(ago=0, **per):
    pcs.write_state(config.PCS_STATE_PATH, [{"name": n, "sample": {"nproc": 10, "load5_core": v, "mem_avail_pct": 60.0} if isinstance(v, float) else v}
                                            for n, v in per.items()], time.time() - ago)


def sid(n):
    return f"{n:08x}-0000-4000-8000-000000000000"


def auto(c, iid):
    """저절로 띄우는 길의 답 — (문이 말한 까닭, 뜰 자리 또는 까닭)."""
    try:
        at = dispatch.launch_place(c, iid, kind="auto")[1]
    except repos.FarUnready as e:
        at = e.why
    return launchgate.far(c, iid), at


# ── 고르기 ─────────────────────────────────────────────────────────────────

def test_새_이슈는_덜_바쁜_PC_에_뜨고_까닭이_선다(conn, two, local, monkeypatch):  # noqa: F811
    iid = new(conn)
    got = sessguard.launch_spot(conn, iid)
    assert got == ("w1", "덜 바쁘다", "")
    said = []
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **k: said.append(k.get("pc")) or ("이름", 0, f"backgrounded · {A[:8]} · 이름"))
    monkeypatch.setattr(sessguard, "check_start", lambda *a, **k: sessguard.Verdict(True, ""))
    assert press(conn, iid).kind == "ok" and said == ["w1"]
    assert "[띄운 PC] w1 — 덜 바쁘다" in logs(conn, iid)


def test_차례는_늘_켜_둔_곳_그다음_설정이다(conn, two):  # noqa: F811
    iid = new(conn)
    defaults.put(conn, "launch.pc_order", "rank")
    assert sessguard.launch_spot(conn, iid)[:2] == ("w2", "순위가 앞이다")
    conn.execute("UPDATE pc SET on_mode='sometimes' WHERE name='w2'")
    assert sessguard.launch_spot(conn, iid)[:2] == ("w1", "늘 켜 두는 PC 다")


def test_관제소_PC_가_가장_한가하면_거기이고_까닭도_선다(conn, two):  # noqa: F811
    loads(hub=0.0, w1=0.3, w2=0.4)
    assert sessguard.launch_spot(conn, new(conn)) == ("", "덜 바쁘다", "")


@pytest.mark.parametrize("how", ["ready", "jobs", "leaving", "off", "folder", "away", "takes", "slots", "power", "net", "closed", "power?"])
def test_못_받는_PC_는_안_고른다(conn, two, ready, monkeypatch, how):  # noqa: F811
    if how == "ready":
        ready.discard("w1")
    elif how == "jobs":
        conn.execute("UPDATE pc SET jobs='run' WHERE name='w1'")
    elif how == "leaving":
        rows = pcs.rows
        monkeypatch.setattr(pcs, "rows", lambda c: [{**r, "leaving": NOW if r["name"] == "w1" else 0} for r in rows(c)])
    elif how == "off":
        pcs.set_off(conn, "w1", pcs.OFF_UNTIL_ON, "나", NOW)
    elif how == "folder":
        alive("w1", places=["/딴곳"])
    elif how == "away":
        two["w1"].tell(up=False)
    elif how == "slots":
        conn.execute("UPDATE pc SET session_slots=0 WHERE name='w1'")
    elif how in LATE:
        late(conn, how)
    else:
        monkeypatch.setattr(pcready, "takes", lambda name, key: (name != "w1", "개발 환경이 없다"))
    assert sessguard.launch_pc(conn, new(conn)) == "w2"


LATE = {"power": ("only_on_power=1", {"mains": False}, "w1 이 전원에 안 꽂혀 기다린다"),
        "net": ("only_on_net='198.51.100.0/24'", {"addrs": ["192.0.2.7"]}, "w1 이 사내망 밖이라 기다린다"),
        "closed": ("only_on_power=0", {"accepting": False}, "w1 이 제 쪽에서 닫혀 있어 기다린다"),
        "power?": ("only_on_power=1", None, "w1 의 전원과 망을 아직 못 재 기다린다")}


def late(c, how):
    """`w1` 이 지금만 새 세션을 안 받게 하고 그때의 까닭을 낸다."""
    cell, more, why = LATE[how]
    c.execute(f"UPDATE pc SET {cell} WHERE name='w1'")
    loads(hub=0.5, w2=0.2, w1=more and {"nproc": 10, "load5_core": 0.1, "mem_avail_pct": 60.0, "version": 9, **more})
    return why


@pytest.mark.parametrize("how", LATE)
def test_저장소가_거기만_있으면_지금만_못_받는_PC_를_기다리고_사람은_거기_띄운다(conn, two, told, tmp_path, how):  # noqa: F811
    (tmp_path / "aa").rmdir()
    alive("w2", places=["/딴곳"])
    why, iid = late(conn, how), new(conn)
    assert launchgate.held_why(fire(conn, iid)) == why and told == []
    assert tracker.NO_LAUNCH_TAG not in tracker.get(conn, iid)["tags"] and farwait.tail(why) == farwait.FREE_TAIL
    with tracker.hand_press(preview=True):
        assert sessguard.launch_pc(conn, iid) == "w1" == dispatch.launch_place(conn, iid)[1]
    loads(hub=0.5, w1={"nproc": 10, "load5_core": 0.1, "mem_avail_pct": 60.0, "version": 9, "mains": True, "addrs": ["198.51.100.3"], "accepting": True}, w2=0.2)
    assert auto(conn, iid) == ("", "w1")


def test_전원을_안_따지는_PC_는_표본이_없어도_받는다(conn, two):  # noqa: F811
    loads(hub=0.5, w2=0.2)
    conn.execute("UPDATE pc SET session_slots=0 WHERE name='w2'")
    conn.execute("UPDATE pc SET jobs='run' WHERE ssh='local'")
    tracker.setting_set(conn, pcpick.PLANTED, "1")
    assert auto(conn, new(conn)) == ("", "w1")


@pytest.mark.parametrize("level, want", [("unknown", "w1 의 갖출 것을 다시 확인할 때까지(로그인을 못 물었다) 기다린다"),
                                         ("block", "w1 에 갖출 것이 모자라(로그인을 못 물었다) 사람이 고칠 때까지 기다린다")])
def test_갖출_것이_모자란_PC_에만_저장소가_있으면_사람_몫으로_안_넘긴다(conn, two, ready, told, monkeypatch, tmp_path, level, want):  # noqa: F811
    (tmp_path / "aa").rmdir()
    alive("w2", places=["/딴곳"])
    ready.discard("w1")
    item = {"key": "login", "text": "로그인을 못 물었다", "level": level}
    monkeypatch.setattr(pcready, "takes", lambda name, key: (name in ready, item["text"]))
    monkeypatch.setattr(pcready, "state", lambda name: {"known": True, "why": "", "ok": False, "at": 1.0, "ssh": "", "front": [], "back": [item], "repos": {}})
    iid = tracker.create(conn, "일", size="S", tags="repo:aa", owner="claude")
    conn.execute("UPDATE issue SET owner='claude'")
    said = [launchgate.held_why(fire(conn, iid)), *(issues.launch_ready_now(conn, iid, "시험", live=0) for _ in range(2))]
    assert said == [want, f"대기 — {want}", f"대기 — {want}"] and len(told) == (level == "block")
    row = tracker.get(conn, iid)
    assert tracker.NO_LAUNCH_TAG not in row["tags"] and row["state"] == "open" and farwait.tail(want) == farwait.FREE_TAIL
    ready.add("w1")
    assert auto(conn, iid) == ("", "w1")


@pytest.mark.parametrize("folder", [True, False])
def test_갖출_것을_본_기록이_없는_PC_는_안_받는_곳이_아니라_기다릴_곳이다(conn, two, ready, told, tmp_path, folder):  # noqa: F811
    """점검이 터졌거나 막 더한 PC 다. 폴더가 거기 있는지 알든 모르든 사람 몫으로 안 넘기고, 관제소 PC 가 띄울 수 있으면 거기서 뜬다."""
    ready.discard("w1")
    alive("w2", places=["/딴곳"])
    if not folder:
        data = json.dumps({"rows": [], "boot": "b1"}).encode()
        Pc("w1").sink.take({"feed": "live", "len": len(data)}, data)
    iid = tracker.create(conn, "일", size="S", tags="repo:aa", owner="claude")
    conn.execute("UPDATE issue SET owner='claude'")
    assert auto(conn, iid) == ("", "")
    (tmp_path / "aa").rmdir()
    want = "w1 의 갖출 것을 다시 확인할 때까지(갖출 것을 아직 안 봤다) 기다린다" if folder else "w1 의 폴더를 아직 몰라 기다린다"
    assert pcready.state("w1")["at"] is None and pcpick.elsewhere(conn, "aa")
    assert launchgate.held_why(fire(conn, iid)) == want and issues.launch_ready_now(conn, iid, "시험", live=0) == f"대기 — {want}"
    row = tracker.get(conn, iid)
    assert told == [] and tracker.NO_LAUNCH_TAG not in row["tags"] and row["state"] == "open"
    alive("w1")
    ready.add("w1")
    assert auto(conn, iid) == ("", "w1")


@pytest.fixture
def lacking(conn, two, ready, monkeypatch, tmp_path):  # noqa: F811
    """저장소가 `w1` 에만 있고 거기 갖출 것이 모자란 관제소 — `set(항목들)` 로 바꾼다."""
    (tmp_path / "aa").rmdir()
    alive("w2", places=["/딴곳"])
    ready.discard("w1")
    now = {"items": []}
    monkeypatch.setattr(pcready, "takes", lambda name, key: (not now["items"], "".join(i["text"] for i in now["items"][:1])))
    monkeypatch.setattr(pcready, "state", lambda name: {"known": True, "why": "", "ok": not now["items"], "at": 1.0, "ssh": "", "front": [], "back": now["items"], "repos": {}})

    def put(**items):
        now["items"] = [{"key": k, "level": level, "text": text} for k, (level, text) in items.items()]
    return put


def queued(c):
    iid = tracker.create(c, "일", size="S", tags="repo:aa", owner="claude")
    c.execute("UPDATE issue SET owner='claude' WHERE id=?", (iid,))
    c.commit()
    return iid


def waiting(c, iid):
    return [t for t in logs(c, iid) if t.startswith(farwait.HEAD)]


def test_사람이_고쳐야_풀리는_기다림은_PC_와_까닭마다_한_번_알린다(conn, lacking, told, monkeypatch):  # noqa: F811
    lacking(clock=("block", "시계가 관제소 PC 보다 3초 늦다"))
    one, two_ = queued(conn), queued(conn)
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {})
    for n in range(3):                                      # 대기열의 세 차례 — 글 속의 수가 바뀌어도 같은 까닭이다
        lacking(clock=("block", f"시계가 관제소 PC 보다 {n + 3}초 늦다"))
        assert batch.fill_launch_queue() == (0, "")
    assert len(told) == 1 and "w1" in str(told[0]) and "시계가 관제소 PC 보다 3초 늦다" in str(told[0])
    assert [len(waiting(conn, i)) for i in (one, two_)] == [1, 1] and waiting(conn, one)[0].endswith(farwait.FREE_TAIL)
    lacking(clock=("block", "시계가 늦다"), login=("block", "Claude 로그인이 없다"))
    batch.fill_launch_queue()
    assert len(told) == 1                                   # 앞의 것이 아직 막는다
    lacking(login=("block", "Claude 로그인이 없다"))
    batch.fill_launch_queue()
    batch.fill_launch_queue()
    assert len(told) == 2 and "로그인" in str(told[1])
    lacking(clock=("block", "시계가 또 늦다"))                    # 풀렸다가 다시 모자라다
    batch.fill_launch_queue()
    assert len(told) == 3 and [len(waiting(conn, i)) for i in (one, two_)] == [1, 1]
    assert all(tracker.NO_LAUNCH_TAG not in tracker.get(conn, i)["tags"] for i in (one, two_))


def test_못_확인한_것은_한_시간_넘게_그대로일_때만_알린다(conn, lacking, told, monkeypatch):  # noqa: F811
    lacking(login=("unknown", "Claude 로그인을 못 읽었다"))
    iid = queued(conn)
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {})
    at = ["2026-12-26T10:00:00"]
    monkeypatch.setattr(tracker, "_now", lambda: at[0])
    for at[0], want in (("2026-12-26T10:00:00", 0), ("2026-12-26T10:50:00", 0), ("2026-12-26T11:10:00", 1), ("2026-12-26T11:20:00", 1)):
        batch.fill_launch_queue()
        assert (len(told), len(waiting(conn, iid))) == (want, want), at[0]


def test_맡긴_회차의_까닭이_사람_몫으로_바뀌어도_한_번_알린다(conn, two, lacking, told):  # noqa: F811
    iid = queued(conn)
    two["w1"].tell(up=False)
    held = launchgate.held_why(fire(conn, iid))
    assert issues._park_pc(conn, iid, held, None, why="시험") and told == []
    two["w1"].tell(up=True)
    lacking(login=("block", "Claude 로그인이 없다"))
    for _ in range(3):
        assert batch.resume_on_pc(conn, [tracker.get(conn, iid)])[0] == 0
    assert len(told) == 1 and len(waiting(conn, iid)) == 2 and farwait.read(conn, iid).round
    lacking()
    assert conn.execute("SELECT value FROM setting WHERE key=?", (farwait.LACKS_KEY,)).fetchone()[0]
    farwait.eased(conn)
    assert conn.execute("SELECT value FROM setting WHERE key=?", (farwait.LACKS_KEY,)).fetchone()[0] == ""


def test_자리가_찬_것은_수리_세션에_갈_글도_착지_기다리기도_안_막는다(conn, two, told):  # noqa: F811
    iid = new(conn, C, pc="w1")
    tracker.add_session(conn, iid, "수리", claude_sid=B, bg_id=B[:8], origin="repair", pc="")
    conn.execute("UPDATE issue_session SET created='2026-12-24T10:00:00'")
    conn.execute("UPDATE pc SET session_slots=1")
    alive("w1", far_row(sid(1))), at_hub(B)
    for why in ("w1 에 자리가 없어 기다린다", "w1 을 빼 두어 기다린다"):
        row = tracker.get(conn, iid)
        for by in ("event", "own", "answer"):
            assert launchgate.block(conn, row, by=by) == why and launchgate.live_block(conn, row, by=by) is None
        assert issues._wait_merge_refusal(conn, row) == "" and launchgate.held_why(fire(conn, iid)) == why
        pcs.set_off(conn, "w1", pcs.OFF_UNTIL_ON, "나", NOW)
    two["w1"].tell(up=False)
    assert "w1 이 닿지 않아" in launchgate.live_block(conn, row, by="own") and issues._wait_merge_refusal(conn, row)


def test_갖출_것을_본_기록에_없는_저장소는_폴더를_몰라도_안_기다린다(conn, two, ready, monkeypatch, tmp_path):  # noqa: F811
    (tmp_path / "aa").rmdir()
    alive("w2", places=["/딴곳"])
    data = json.dumps({"rows": [], "boot": "b1"}).encode()
    Pc("w1").sink.take({"feed": "live", "len": len(data)}, data)
    monkeypatch.setattr(pcready, "state", lambda name: {"known": True, "why": "", "ok": False, "at": 1.0, "ssh": "", "front": [], "back": [], "repos": {}})
    assert sessguard.launch_spot(conn, new(conn)) == ("", "", "") and not pcpick.elsewhere(conn, "aa")


@pytest.mark.parametrize("slots", [2, 0])
def test_앞_회차의_PC_를_빼_두면_저절로는_기다리고_사람은_거기_띄운다(conn, two, told, slots):  # noqa: F811
    iid = new(conn, C, pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-24T10:00:00'")
    conn.execute("UPDATE pc SET session_slots=? WHERE name='w1'", (slots,))
    why = "w1 을 빼 두어 기다린다"
    pcs.set_off(conn, "w1", pcs.OFF_UNTIL_ON, "나", NOW)
    for rows in ([], [far_row(C)]):                     # 거기 산 세션이 있어도 새 회차는 안 보낸다
        alive("w1", *rows)
        assert sessguard.launch_spot(conn, iid) == ("w1", sessguard.LAST_WHY, why) and auto(conn, iid)[1] == why
    alive("w1")
    assert launchgate.held_why(fire(conn, iid)) == why and told == [] and farwait.tail(why) == farwait.FREE_TAIL
    with tracker.hand_press(preview=True):
        assert dispatch.launch_place(conn, iid)[1] == "w1" and sessguard.check_start(conn, iid, there=None).ok
    pcs.set_off(conn, "w1", 0, "나", NOW)
    assert auto(conn, iid) == ("", "w1")


def test_못_받는_까닭이_여럿이면_끊긴_쪽을_먼저_댄다(conn, two, tmp_path):  # noqa: F811
    (tmp_path / "aa").rmdir()
    pcs.set_off(conn, "w1", pcs.OFF_UNTIL_ON, "나", NOW)
    two["w2"].tell(up=False)
    assert sessguard.launch_spot(conn, new(conn)) == ("w2", "", "w2 가 닿지 않아 기다린다")


HOT = {"nproc": 10, "load5_core": 0.1, "load15_core": 99.0, "mem_avail_pct": 60.0}


def test_과부하는_뒤로_밀_뿐_발사를_안_세운다(conn, two):  # noqa: F811
    loads(hub=0.5, w1=HOT, w2=0.2)
    assert sessguard.launch_spot(conn, new(conn)) == ("w2", "덜 바쁘다", "")
    loads(hub={**HOT, "load5_core": 0.5}, w1=HOT, w2=HOT)
    conn.execute("UPDATE pc SET session_slots=3 WHERE ssh='local'")
    assert auto(conn, new(conn)) == ("", "w1")
    for pc in ("w1", "w2"):
        alive(pc, places=["/딴곳"])
    assert auto(conn, new(conn)) == ("", "")


def test_자리_0_인_작업자에는_사람이_누른_것도_안_가고_고르면_간다(conn, two, tmp_path):  # noqa: F811
    conn.execute("UPDATE pc SET session_slots=0 WHERE ssh<>'local'")
    conn.execute("UPDATE pc SET session_slots=1 WHERE ssh='local'")
    at_hub(sid(1))
    iid = new(conn)
    with tracker.hand_press(preview=True):
        assert sessguard.launch_pc(conn, iid) == "" and sessguard.launch_pc(conn, iid, dispatch.pick_pc(conn, "w1", iid)) == "w1"
    (tmp_path / "aa").rmdir()
    assert not pcpick.elsewhere(conn, "aa")


def test_앞_회차의_PC_에_자리가_없으면_저절로는_그_PC_를_기다린다(conn, two, told, monkeypatch):  # noqa: F811
    ago = "2026-12-24T10:00:00"
    conn.execute("UPDATE pc SET session_slots=1")
    far_, near = new(conn, C, pc="w1"), new(conn, B)
    conn.execute("UPDATE issue_session SET created=?", (ago,))
    alive("w1", far_row(sid(1))), at_hub(sid(3))
    want = {far_: "w1 에 자리가 없어 기다린다", near: "관제소 PC 에 자리가 없어 기다린다"}
    for iid, why in want.items():
        assert auto(conn, iid) == (why, why) and launchgate.held_why(fire(conn, iid)) == why
        assert tracker.NO_LAUNCH_TAG not in tracker.get(conn, iid)["tags"] and sessguard.waits(why)
        assert sessguard.running_hold(conn, iid, sessguard.registry_rows()) == "" and farwait.tail(why) == farwait.ROOM_TAIL
        assert sessguard.far_hold(conn, iid)[0] == ""
        with tracker.hand_press(preview=True):
            assert dispatch.launch_place(conn, iid)[1] == ("w1" if iid == far_ else "")
    behind = new(conn)
    conn.execute("UPDATE issue SET owner='claude'")
    assert told == [] and [r["id"] for r in tracker.launch_queue(conn, limit=1)] == [behind]
    alive("w1", far_row(C)), at_hub(B)                                          # 제 세션의 자리는 잇는다
    assert auto(conn, far_)[1] == "w1" and auto(conn, near)[1] == ""
    alive("w1", far_row(sid(1))), at_hub(sid(3))
    conn.execute("UPDATE pc SET session_slots=0")                                # 하던 일은 자리 0 에서도 잇는다
    assert auto(conn, far_) == ("", "w1") and auto(conn, near) == ("", "")
    conn.execute("UPDATE pc SET session_slots=2")
    assert auto(conn, far_) == ("", "w1") and auto(conn, near) == ("", "")


def test_앞_회차가_관제소_PC_인_이슈는_안_튄다(conn, two):  # noqa: F811
    iid = new(conn, B)
    assert sessguard.launch_spot(conn, iid) == ("", "", "") and auto(conn, iid) == ("", "")
    with tracker.hand_press(preview=True):
        assert sessguard.launch_spots(conn, [iid])[iid] == ("", sessguard._Away(left=sessguard._bound(conn, iid)))


def test_머지_수리_세션만_묶인_이슈도_고른_PC_에_뜬다(conn, two):  # noqa: F811
    iid = new(conn)
    tracker.add_session(conn, iid, "수리", claude_sid=B, bg_id=B[:8], origin="repair", pc="")
    assert auto(conn, iid) == ("", "w1")
    assert sessguard.check_start(conn, iid, there="w1").ok and sessguard.check_start(conn, iid, there=None).ok


def test_가드와_미리_보기와_발사가_같은_답을_한다(conn, two):  # noqa: F811
    """새 이슈, 관제소에서 돈 것, 다른 PC 에서 돈 것, 수리만 있는 것 — 자리가 있을 때와 다 찼을 때."""
    many = {"새것": new(conn), "관제소": new(conn, B), "w2": new(conn, C, pc="w2"), "수리": new(conn, A, origin="repair")}
    for full in (False, True):
        if full:
            conn.execute("UPDATE pc SET session_slots=1")
            alive("w1", far_row(sid(1))), alive("w2", far_row(sid(2)))
            conn.execute("UPDATE pc SET session_slots=1 WHERE ssh='local'")
            at_hub(sid(3))
        with tracker.hand_press(preview=True):
            spots = sessguard.launch_spots(conn, many.values())
            for name, iid in many.items():
                pc = sessguard.launch_pc(conn, iid)
                assert spots[iid][0] == pc == dispatch.launch_place(conn, iid)[1], (full, name)
                assert sessguard.check_start(conn, iid, there=None).ok and sessguard.check_start(conn, iid, there=pc).ok, (full, name)
                assert not spots[iid][1].why
        for name, iid in many.items():
            why, at = auto(conn, iid)
            wait = {"관제소": "관제소 PC 에 자리가 없어 기다린다", "w2": "w2 에 자리가 없어 기다린다"}.get(name, pcpick.FULL)
            assert (why, at) == ((wait,) * 2 if full else ("", {"관제소": "", "w2": "w2"}.get(name, "w1")))
            assert sessguard.check_start(conn, iid, there=None).ok == (not why), (full, name)


# ── 자리 ──────────────────────────────────────────────────────────────────

def at_hub(*sids):
    """이 PC 의 산 세션."""
    _HERE[:] = [{**far_row(s), "sock": ""} for s in sids]


def test_잇따라_다섯을_띄우면_자리대로_나뉜다(conn, two):  # noqa: F811
    on, got = {"w1": [], "w2": []}, []
    conn.execute("UPDATE pc SET session_slots=1 WHERE ssh='local'")
    for i in range(6):
        why, at = auto(conn, new(conn))
        got.append(at)
        if why:
            break
        row = far_row(sid(i + 1), started_at=int(time.time() * 1000))
        if at:
            on[at].append(row)
            alive(at, *on[at])
        else:
            at_hub(sid(i + 1))
    assert sorted(got[:5]) == ["", "w1", "w1", "w2", "w2"] and got[5:] == [pcpick.FULL]


def test_부하가_낮은_PC_하나로_몰리지_않는다(conn, two):  # noqa: F811
    """부하는 5분 평균이라 막 뜬 것을 모른다 — 갓 선 세션을 코어 하나씩으로 얹는다."""
    conn.execute("UPDATE pc SET session_slots=9 WHERE ssh<>'local'")
    alive("w1", *(far_row(sid(i), started_at=int(time.time() * 1000)) for i in (1, 2)))
    assert sessguard.launch_pc(conn, new(conn)) == "w2"
    alive("w1", *(far_row(sid(i)) for i in (1, 2)))
    assert sessguard.launch_pc(conn, new(conn)) == "w1"


def test_방금_띄워_산_목록에_없는_세션도_자리를_차지한다(conn, two):  # noqa: F811
    for s in (A, B):
        new(conn, s, pc="w1")
    assert sessguard.launch_pc(conn, new(conn)) == "w2"


def test_사람의_터미널과_예비_프로세스는_자리를_안_쓴다(conn, two):  # noqa: F811
    alive("w1", far_row(sid(1), kind="interactive"), far_row(sid(2), spare=True), far_row(sid(3)))
    assert sessguard.launch_pc(conn, new(conn)) == "w1"


def test_작업자의_자리_0_은_안_받는다이고_관제소_PC_의_0_은_상한이_없다(conn, two):  # noqa: F811
    conn.execute("UPDATE pc SET session_slots=0")
    at_hub(*(sid(i) for i in range(1, 30)))
    assert auto(conn, new(conn)) == ("", "")


def full(c):
    """작업자 둘이 다 찼고 관제소 PC 는 세션을 안 받는다."""
    c.execute("UPDATE pc SET jobs='run' WHERE ssh='local'")
    tracker.setting_set(c, pcpick.PLANTED, "1")
    c.execute("UPDATE pc SET session_slots=1 WHERE ssh<>'local'")
    alive("w1", far_row(sid(1))), alive("w2", far_row(sid(2)))


def test_다_찼으면_저절로는_기다리고_사람은_덜_바쁜_곳에_띄운다(conn, two, told, monkeypatch):  # noqa: F811
    full(conn)
    iid = new(conn)
    assert auto(conn, iid) == (pcpick.FULL, pcpick.FULL)
    assert launchgate.held_why(fire(conn, iid)) == pcpick.FULL and told == [] and two["w1"].did == two["w2"].did == []
    assert tracker.NO_LAUNCH_TAG not in tracker.get(conn, iid)["tags"] and tracker.get(conn, iid)["state"] == "open"
    assert sessguard.waits(pcpick.FULL) and launchgate.is_far(pcpick.FULL)
    assert sessguard.running_hold(conn, iid, sessguard.registry_rows()) == ""
    with tracker.hand_press(preview=True):
        got = sessguard.launch_spot(conn, iid)
        assert got.pc == "w1" and got.why == "자리가 다 찼다 · 그 가운데 덜 바쁘다"
        assert dispatch.launch_place(conn, iid)[1] == "w1" and sessguard.check_start(conn, iid, there=None).ok
    said, other = [], new(conn)
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **k: said.append(k["pc"]) or ("이름", 0, f"backgrounded · {A[:8]} · 이름"))
    assert issues.handle_session_launch(other, form(pc="*", quick="1"))[2].endswith("look=far#launch") and said == []     # 세션이 부른 것은 사람이 아니다
    with hand():
        assert issues.handle_session_launch(other, form(pc="*", quick="1"))[2] and said == ["w1"]
    alive("w2")
    assert auto(conn, iid) == ("", "w2")


# ── 저장소와 자리가 갈리는 이슈 ─────────────────────────────────────────────

def test_관제소_PC_에_폴더가_없는_이슈는_있는_PC_로_간다(conn, two, tmp_path):  # noqa: F811
    folder = str(tmp_path / "aa")
    (tmp_path / "aa").rmdir()
    alive("w2", places=["/딴곳"])
    iid = new(conn)
    assert sessguard.launch_spot(conn, iid) == ("w1", "받는 PC 가 여기뿐이다", "")
    repos.check_pick(conn, "aa"), repos.check_launch(conn, iid)
    assert "aa" in dict(repos.ask_options(conn, new(conn))) and plainchat._usable(conn, "aa")
    assert [(j["key"], j["can_launch"]) for j in repo_pick.light_judged(conn)] == [("aa", True)]
    two["w1"].tell(up=False)                    # 잠깐 끊긴 것은 없는 것이 아니다 — 저절로는 기다리고 사람은 까닭을 듣는다
    assert launchgate.held_why(fire(conn, iid)) == "w1 이 닿지 않아 기다린다"
    assert tracker.NO_LAUNCH_TAG not in tracker.get(conn, iid)["tags"]
    with hand():
        assert "w1 에 지금 일을 시킬 수 없다" in press(conn, iid).reason
    assert plainchat._usable(conn, "aa")
    pcs.set_off(conn, "w1", pcs.OFF_UNTIL_ON, "나", NOW)
    assert launchgate.held_why(fire(conn, iid)) == "w1 을 빼 두어 기다린다"
    alive("w1", places=["/딴곳"])               # 어디에도 없으면 관제소 PC 의 까닭이다
    assert sessguard.launch_spot(conn, iid) == ("", "", "") and not plainchat._usable(conn, "aa")
    with pytest.raises(repos.PickRefused, match="폴더가 없다"):
        repos.check_pick(conn, "aa")
    assert folder in press(conn, iid).reason


def test_API_모델과_조정자와_저장소_없는_이슈는_관제소_PC_다(conn, two, monkeypatch):  # noqa: F811
    for tags in ("repo:aa," + tracker.COORD_TAG, "repo:aa,조수", "repo:aa,임시조수", "repo:" + repos.NO_REPO, ""):
        assert sessguard.launch_spot(conn, tracker.create(conn, "일", size="M", tags=tags)) == ("", "", ""), tags
    assert sessguard.launch_pc(conn, tracker.create(conn, "일", size="M", tags="repo:aa,기술지원")) == "w1"
    iid = new(conn)
    assert sessguard.launch_pc(conn, iid) == "w1"
    monkeypatch.setattr(driver, "launches_claude", lambda *a, **k: False)
    assert sessguard.launch_spot(conn, iid) == ("", "", "")


def test_등록에서_지운_PC_에서_돈_이슈는_사람이_누르면_다시_고른다(conn, two):  # noqa: F811
    iid = new(conn, C, pc="w3")
    with tracker.hand_press(preview=True):
        assert sessguard.launch_pc(conn, iid) == "w1"
    assert sessguard.launch_pc(conn, iid) == "w3"


@pytest.mark.parametrize("ago, sample", [(0, None), (pcs.STATE_FRESH_S + 60, 0.01)])
def test_부하를_모르는_PC_는_잰_곳_뒤다(conn, two, ago, sample):  # noqa: F811
    loads(hub=0.5, w1=sample, w2=0.9)
    if ago:
        loads(ago, hub=0.5, w1=sample, w2=0.9)
        alive("w1", far_row(sid(1)))            # 모두 모르면 세션이 적은 곳이다
        at_hub(sid(2))
    assert sessguard.launch_pc(conn, new(conn)) == ("w2" if ago else "")


# ── 폼이 보낸 값 ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("sent, went, why", [("*", "w2", "덜 바쁘다"), ("", "w2", "덜 바쁘다"), ("w1", "w1", "내가 골랐다"), ("w2", "w2", "내가 골랐다"), ("-", "", "내가 골랐다")])
def test_그린_뒤_부하가_바뀌어도_저절로_고른_것은_고른_것이_아니다(conn, two, monkeypatch, sent, went, why):  # noqa: F811
    iid = new(conn)
    assert issues.launch_pcs(conn, iid).home == "w1"            # 화면이 말한 것
    loads(hub=0.9, w1=0.8, w2=0.1)
    said = []
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **k: said.append(k.get("pc") or "") or ("이름", 0, f"backgrounded · {A[:8]} · 이름"))
    assert issues.handle_session_launch(iid, form(pc=sent, quick="1"))[2] and said == [went]
    assert f"[띄운 PC] {went or '관제소 PC'} — {why}" in logs(conn, iid)


def test_저절로_고른다는_단추의_이름에_안_선다():
    assert issues.at_pc("그래도 띄우기", issues._form_pc({"pc": [dispatch.AUTO_PC]})) == "그래도 띄우기"
    assert issues.at_pc("그래도 띄우기", issues._form_pc({"pc": ["w1"]})) == "그래도 w1 에 띄우기"


# ── 관제소 PC 의 행 ────────────────────────────────────────────────────────

def test_관제소_PC_는_이름으로_적혀_있어도_하나다(conn, two):  # noqa: F811
    iid = new(conn)
    assert [v for v, _n, _w in issues.launch_pcs(conn, iid).opts] == [dispatch.CONSOLE_PC, "w2", "w1"]
    assert dispatch.pick_pc(conn, "hub", iid) == "" == dispatch.pick_pc(conn, dispatch.CONSOLE_PC, iid)


def hub(c):
    return next(r["jobs"] for r in pcs.rows(c) if r["ssh"] == "local")


def test_첫_작업자를_저장할_때_관제소_PC_의_행을_함께_옮겨_심는다(conn):  # noqa: F811
    pcs.add(conn, {**PC, "name": "hub", "ssh": "local", "jobs": "run", "session_slots": 0}, NOW)
    pcs.add(conn, {**PC, "name": "w1", "ssh": "me@w1", "jobs": "run", "session_slots": 0}, NOW)
    assert hub(conn) == "run"
    pcpick.plant_local(conn, NOW)
    with pytest.raises(pcs.Refused):                                # 저장이 지면 함께 되돌아간다
        pcs.add(conn, {**PC, "name": "w1", "ssh": "me@w1"}, NOW)
    assert hub(conn) == "run" and not tracker.setting_get(conn, pcpick.PLANTED)
    pcpick.plant_local(conn, NOW)
    pcs.update(conn, "w1", {**PC, "name": "w1", "ssh": "me@w1"}, NOW)
    assert hub(conn) == "session" and tracker.setting_get(conn, pcpick.PLANTED) == "1"
    conn.execute("UPDATE pc SET jobs='run'")                        # 작업자를 걷고 사람이 고친 뒤 새 작업자가 와도 사람의 값이다
    pcpick.plant_local(conn, NOW)
    assert hub(conn) == "run"


@pytest.mark.parametrize("before", ["행이 없다", "작업자가 있었다"])
def test_옮겨_심을_것이_없으면_행을_안_건드린다(conn, before):  # noqa: F811
    if before == "작업자가 있었다":
        pcs.add(conn, {**PC, "name": "hub", "ssh": "local", "jobs": "run", "session_slots": 0}, NOW)
        pcs.add(conn, {**PC, "name": "w1", "ssh": "me@w1"}, NOW)
    was = pcs.rows(conn)
    pcpick.plant_local(conn, NOW)
    pcpick.plant_local(conn, NOW)
    conn.commit()
    assert pcs.rows(conn) == was and not tracker.setting_get(conn, pcpick.PLANTED)


def test_옮겨_심은_뒤_사람이_고른_무거운_실행만은_듣는다(conn, two):  # noqa: F811
    loads(hub=0.0, w1=0.3, w2=0.4)
    conn.execute("UPDATE pc SET jobs='run' WHERE ssh='local'")
    assert sessguard.launch_pc(conn, new(conn)) == ""               # 아직 안 옮겨 심었다 — 처음 값이지 고른 값이 아니다
    tracker.setting_set(conn, pcpick.PLANTED, "1")
    assert sessguard.launch_pc(conn, new(conn)) == "w1"


# ── 다른 PC 가 없을 때와 많이 물을 때 ────────────────────────────────────────

def test_다른_PC_가_없으면_고르기는_아무것도_안_읽는다(conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pcpick, "Facts", None)
    iid, said = new(conn), []
    sessguard.has_far()
    conn.set_trace_callback(said.append)
    assert sessguard.launch_spot(conn, iid) == ("", "", "") and not pcpick.elsewhere(conn, "aa") and said == []
    conn.set_trace_callback(None)


def test_목록은_PC_의_형편을_한_번만_읽는다(conn, two, monkeypatch):  # noqa: F811
    read, real = [], pcpick.Facts
    monkeypatch.setattr(pcpick, "Facts", lambda *a: read.append(1) or real(*a))
    iids = [new(conn) for _ in range(5)]
    assert {pc for pc, _a in sessguard.launch_spots(conn, iids).values()} == {"w1"} and read == [1]


@pytest.mark.parametrize("who", ["목록", "대기열"])
def test_앞_회차_없는_이슈가_늘어도_SQL_수가_같다(conn, two, who):  # noqa: F811
    def count():
        said = []
        conn.set_trace_callback(said.append)
        try:
            if who == "목록":
                issues.launch_marks(conn, iids, lambda i: "aa")
            else:
                tracker._far_blocker(conn, iids)(iids[0]), [ask(i) for ask in [tracker._far_blocker(conn, iids)] for i in iids]
        finally:
            conn.set_trace_callback(None)
        return len(said)
    iids = [new(conn) for _ in range(3)] + [tracker.create(conn, "안 정한 일", size="M")]
    few = count()
    iids += [new(conn) for _ in range(20)] + [tracker.create(conn, "안 정한 일", size="M")]
    assert count() == few


def test_저장소_키를_한_번에_읽어도_하나씩_물은_것과_같다(conn, two, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "SELF_REPO", ("bb", ""))
    conn.execute("INSERT INTO project(key, name, default_repo, created, updated) VALUES('p1','가','bb','',''), ('p2','나','','',''), ('p3','다','cc','','')")
    pid = {r["key"]: r["id"] for r in conn.execute("SELECT id, key FROM project")}
    iids = [new(conn), tracker.create(conn, "없음", size="M"), *(tracker.create(conn, "프로젝트", size="M") for _ in range(2))]
    for iid, key in ((iids[2], "p2"), (iids[2], "p3"), (iids[2], "p1"), (iids[3], "p2")):
        conn.execute("INSERT INTO issue_project(issue_id, project_id) VALUES(?,?)", (iid, pid[key]))
    got = repos.keys_of(conn, tracker.tags_by_issue(conn, iids))
    assert got == {i: repos.repo_key_for(conn, i) for i in iids} and got[iids[2]] == "cc"


def test_DB_가_잠깐_잠긴_것은_사람_몫이_아니다(conn, two, told, monkeypatch):  # noqa: F811
    iid, err = new(conn), sqlite3.OperationalError("database is locked")

    def shut(*a, **k):
        raise err
    monkeypatch.setattr(pcpick, "Facts", shut)
    assert launchgate.held_why(fire(conn, iid)) == "어느 PC 에 띄울지 지금 못 읽어 기다린다" and told == []
    err = sqlite3.OperationalError("no such table: pc")                          # 다시 읽어도 못 읽는다
    assert fire(conn, iid).startswith("launch-blocked: 어느 PC 에 띄울지 못 읽었다") and told


def test_저장소를_폼에서_정하는_이슈도_뜰_PC_로_관제소의_자리를_묻는다(conn, two, monkeypatch):  # noqa: F811
    iid = tracker.create(conn, "안 정한 일", size="M")
    monkeypatch.setattr(issues, "_untouched", lambda *a: False)
    monkeypatch.setattr(issues.prompt_pieces, "console_places", lambda *a: [(0, 2, "wd_dir")])
    row = tracker.get(conn, iid)
    with tracker.hand_press(preview=True):
        assert issues._console_text_page(conn, iid, row, form(repo="aa"), "일해라", None) and not issues._console_text_page(conn, iid, row, form(), "일해라", None)


# ── 대화 ───────────────────────────────────────────────────────────────────

@pytest.fixture
def ran(monkeypatch):
    """띄운 세션이 간 PC 들(관제소 PC 는 빈 글)."""
    got = []
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **k: got.append(k.get("pc") or "") or ("이름", 0, f"backgrounded · {A[:8]} · 이름"))
    return got


def test_대화는_자리가_다_차도_덜_바쁜_곳에_뜬다(conn, two, ran, monkeypatch):  # noqa: F811
    full(conn)
    assert plainchat.new(conn, "안녕", [], repo="aa", nonce="n1")["ok"] and ran == ["w1"]
    monkeypatch.setattr(repos, "_neutral_path", lambda *a: "/srv/none")
    got = plainchat.new(conn, "안녕", [], repo=repos.NO_REPO, nonce="n2")
    assert got["ok"] and ran == ["w1", "w1"], got
    iid = plainchat.create(conn, "맡긴 글", repo="aa", nonce="n3")[0]
    plainchat.hold(conn, iid)
    monkeypatch.setattr(launchgate, "room_state", lambda *a, **k: launchgate.Room("room", None, "", 0, None))
    assert plainchat.start_held(conn) == 1 and ran[2:] == ["w1"]
    assert not tracker.pressed()


def test_새_이슈_판에서_바로_띄운_것은_자리가_다_차도_뜬다(conn, two, ran):  # noqa: F811
    full(conn)
    iid = new(conn)
    assert not issues.launch_new(conn, iid).launched and ran == []              # 사람의 요청이 아니다
    tracker.set_src("web")
    try:
        assert issues.launch_new(conn, iid).launched and ran == ["w1"] and not tracker.pressed()
    finally:
        tracker.clear_src()


def test_PC_탓에_못_뜬_대화는_폴더_탓이_아니다(conn, two, ran, tmp_path):  # noqa: F811
    (tmp_path / "aa").rmdir()
    alive("w2", places=["/딴곳"])
    two["w1"].tell(up=False)
    got = plainchat.new(conn, "안녕", [], repo="aa", nonce="n1")
    assert (got["ok"], got["fail_kind"]) == (False, "glitch") and "w1" in got["error"] and ran == []
    alive("w1", places=["/딴곳"])
    assert plainchat.new(conn, "안녕", [], repo="aa", nonce="n2")["fail_kind"] == "trust"


def test_작업자에서_돈_대화는_그_PC_에서_다시_시작한다(conn, two, ran, monkeypatch):  # noqa: F811
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {a["id"]: a for a in agents})
    agents, iid = [], plainchat.create(conn, "안녕", repo="aa", nonce="n1")[0]
    tracker.add_session(conn, iid, "t", claude_sid=C, bg_id=C[:8], pc="w1")
    plainchat._set(conn, iid, turn="")
    loads(hub=0.0, w1=0.9, w2=0.1)
    with pytest.raises(plainchat.Refused, match="기록이 아직 안 왔을 수 있다"):
        plainchat.restart(conn, iid, "다시")
    conn.execute("UPDATE issue_session SET created='2026-12-24T10:00:00'")
    agents = [{"id": C[:8], "sid": C, "pid": 7, "pc": "w1"}]
    with pytest.raises(plainchat.Refused, match="앞 대화가 남아 있다"):
        plainchat.restart(conn, iid, "다시")
    agents = []
    assert ran == [] and plainchat.restart(conn, iid, "다시")["ok"] and ran == ["w1"]
    conn.execute("DELETE FROM issue_session WHERE bg_id=?", (A[:8],))
    plainchat._set(conn, iid, turn="", fail_kind="glitch")
    assert plainchat.place(conn, iid, "aa")["ok"] and ran == ["w1", "w1"]


def talked(c, **cols):
    """`w1` 에서 돌았고 기록이 거울에 없는 대화."""
    iid = plainchat.create(c, "안녕", repo="aa", nonce="n1")[0]
    tracker.add_session(c, iid, "t", claude_sid=C, bg_id=C[:8], pc="w1")
    plainchat._set(c, iid, turn="", **cols)
    c.execute("UPDATE issue_session SET created='2026-12-24T10:00:00'")
    return iid


@pytest.mark.parametrize("press", ["restart", "retry", "held", "place"])
def test_작업자의_터미널에_열린_대화는_하나_더_안_띄운다(conn, two, ran, monkeypatch, press):  # noqa: F811
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {a["id"]: a for a in sessguard.far_agents([])})
    monkeypatch.setattr(launchgate, "room_state", lambda *a, **k: launchgate.Room("room", None, "", 0, None))
    iid = talked(conn, **{"retry": {"fail_kind": "glitch"}, "place": {"fail_kind": "glitch"}, "held": {"hold_at": "2026-12-24T11:00:00"}}.get(press, {}))
    go = {"restart": lambda: plainchat.restart(conn, iid, "다시"), "place": lambda: plainchat.place(conn, iid, "aa")}.get(press, lambda: plainchat.start(conn, iid))
    alive("w1", far_row(C, kind="interactive"))
    with pytest.raises(plainchat.Refused, match="w1 의 터미널에 열려 있다 — 거기서 끝낸 뒤 다시 누른다"):
        go()
    assert press != "held" or plainchat.start_held(conn) == 0
    if press == "held":
        alive("w1", far_row(C))
        with pytest.raises(plainchat.Refused, match="w1 에서 돌고 있다"):
            go()
    assert ran == []
    alive("w1")
    assert go()["ok"] and ran == ["w1"]


def test_닿지_않는_PC_의_대화는_푸는_길과_함께_거절한다(conn, two, ran, monkeypatch):  # noqa: F811
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {})
    iid = talked(conn)
    two["w1"].tell(up=False)
    with pytest.raises(plainchat.Refused, match="w1 에 지금 일을 시킬 수 없다.*안 쓰는 PC 면 「PC」 화면에서 등록을 지운 뒤 누른다"):
        plainchat.restart(conn, iid, "다시")
    assert ran == []
    pcs.delete(conn, "w1")
    assert plainchat.restart(conn, iid, "다시")["ok"] and ran == ["w2"]


def test_맡긴_글은_PC_가_끊긴_동안_10분_안에_시작한다고_안_한다(conn, two, ran, monkeypatch):  # noqa: F811
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {})
    monkeypatch.setattr(launchgate, "room_state", lambda *a, **k: launchgate.Room("room", None, "", 0, None))
    iid = talked(conn, hold_at="2026-12-24T11:00:00")

    def said():
        card = plainchat.start_card(conn, iid)
        return [c.sub for _name, cells in plainlist.build(conn, scope=None, agents=[]).groups for c in cells if c.id == iid][0], card["title"], card["body"]
    monkeypatch.setattr(plainchat, "_wake_off", lambda c: False)
    assert said()[:2] == ("10분 안에 시작", "10분 안에 시작한다")
    two["w1"].tell(up=False)
    sub, title, body = said()
    assert (sub, title) == ("w1 이 돌아오면 시작", "w1 이 돌아오면 시작한다") and "등록을 지운 뒤 「지금 시작하기」" in body
    assert plainchat.start_held(conn) == 0 and ran == [] and plainchat.get(conn, iid)["hold_at"]
    two["w1"].tell(up=True)
    assert plainchat.start_held(conn) == 1 and ran == ["w1"]


def test_목록의_SQL_은_다른_PC_를_기다리는_대화가_늘어도_대화마다_더_안_쓴다(conn, two, monkeypatch):  # noqa: F811
    def count(pc):
        conn.execute("DELETE FROM issue_session")
        for iid in many:
            tracker.add_session(conn, iid, "t", claude_sid=sid(iid), bg_id=sid(iid)[:8], pc=pc)
        said = []
        conn.set_trace_callback(said.append)
        subs = [c.sub for _name, cells in plainlist.build(conn, scope=None, agents=[]).groups for c in cells]
        conn.set_trace_callback(None)
        return len(said), set(subs)
    many = [plainchat.create(conn, f"안녕 {i}", repo="aa", nonce=f"n{i}")[0] for i in range(6)]
    for iid in many:
        plainchat._set(conn, iid, turn="", hold_at="2026-12-24T11:00:00")
    monkeypatch.setattr(plainchat, "_wake_off", lambda c: False)
    two["w1"].tell(up=False)
    here_, far_ = count(""), count("w1")
    assert far_[1] == {"w1 이 돌아오면 시작"} and here_[1] != far_[1] and here_[0] == far_[0]


def test_떴는지_모르는_대화는_다시_눌러도_하나다(conn, two, monkeypatch):  # noqa: F811
    two["w1"].say = lambda name, args: None
    got = plainchat.new(conn, "안녕", [], repo="aa", nonce="n1")
    assert not got["ok"] and got["fail_kind"] == "glitch"
    before = len(conn.execute("SELECT id FROM work WHERE kind='launch'").fetchall())
    with pytest.raises(plainchat.Refused, match="w1"):
        plainchat.start(conn, got["id"])
    assert len(conn.execute("SELECT id FROM work WHERE kind='launch'").fetchall()) == before


def test_메모리는_띄울_PC_의_것을_본다(conn, two):  # noqa: F811
    low = {"nproc": 10, "load5_core": 0.1, "mem_avail_pct": 10.0}
    loads(hub=low, w1=low, w2=0.9)
    assert sessguard.launch_spot(conn, new(conn))[:2] == ("w2", "메모리가 넉넉하다")
    assert MEM_TIGHT("w1") and not MEM_TIGHT("w2") and MEM_TIGHT("w9")


def test_무제한은_메모리가_넉넉한_PC_가_하나라도_있으면_열린다(conn, two, monkeypatch):  # noqa: F811
    defaults.put(conn, "launch.high_open", "queue")
    kind = "queue"
    monkeypatch.setattr(pace, "mem_tight", lambda pc="": True)
    assert pace.picks(conn, kind).get("high") == pace.UNLIMITED
    low = {"nproc": 10, "load5_core": 0.1, "mem_avail_pct": 10.0}
    loads(hub=0.1, w1=low, w2=low)
    assert pace.picks(conn, kind).get("high") != pace.UNLIMITED


def test_기다리는_이슈가_없어도_갖춰진_것은_잊는다(conn, lacking, told, monkeypatch):  # noqa: F811
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {})
    lacking(login=("block", "Claude 로그인이 없다"))
    one = queued(conn)
    batch.fill_launch_queue()
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (one,))
    conn.commit()
    lacking()
    batch.resume_on_acct()
    lacking(login=("block", "Claude 로그인이 없다"))
    queued(conn)
    batch.fill_launch_queue()
    assert len(told) == 2


def test_갖출_것_목록에_없는_까닭도_오래가면_알린다(conn, lacking, told, monkeypatch):  # noqa: F811
    """폴더는 있는데 `.git` 이 없으면 갖출 것의 저장소에 안 들고 항목도 안 선다."""
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {})
    takes = [(False, "aa 저장소가 없다")]
    monkeypatch.setattr(pcready, "takes", lambda name, key: takes[0])
    iid = queued(conn)
    batch.fill_launch_queue()
    batch.resume_on_acct()
    assert told == [] and "takes" in tracker.setting_get(conn, farwait.LACKS_KEY)
    conn.execute("UPDATE setting SET value=replace(value, ?, '2020-01-01') WHERE key=?", (tracker._now()[:10], farwait.LACKS_KEY))
    conn.commit()
    batch.fill_launch_queue()
    batch.fill_launch_queue()
    assert len(told) == 1 and "aa 저장소가 없다" in str(told[0]) and len(waiting(conn, iid)) == 1
    takes[0] = (True, "")
    farwait.eased(conn)
    assert tracker.setting_get(conn, farwait.LACKS_KEY) == ""


def test_등록에서_지운_PC_에_남은_마지막_값의_터미널은_대화를_안_막는다(conn, two, ran, monkeypatch):  # noqa: F811
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {a["id"]: a for a in sessguard.far_agents([])})
    monkeypatch.setattr(launchgate, "room_state", lambda *a, **k: launchgate.Room("room", None, "", 0, None))
    iid = talked(conn)
    alive("w1", far_row(C, kind="interactive"))
    two["w1"].tell(up=False)
    old = time.time() - 700
    os.utime(Pc("w1").path("live.json"), (old, old))          # 끊긴 지 오래다
    pcs.delete(conn, "w1")
    assert plainchat.restart(conn, iid, "다시")["ok"] and ran == ["w2"]


@pytest.mark.parametrize("code,day,hour,why", [("cap_day", 21, 0, "w1 이 오늘 트래픽 한도를 넘어 기다린다"),
                                              ("cap_hour", 1, 6, "w1 이 1시간 트래픽 한도를 넘어 기다린다")])
def test_트래픽_한도를_넘은_작업자는_새_세션을_안_받고_관제소_PC_는_넘어도_뜬다(conn, two, told, tmp_path, code, day, hour, why):  # noqa: F811
    traffic = {"day": day << 30, "hour": hour << 30, "since": None, "at": time.time()}
    conn.execute("UPDATE pc SET net_cap_gb=20, net_hour_gb=5")
    conn.commit()
    ok = {"nproc": 10, "load5_core": 0.1, "mem_avail_pct": 60.0, "version": 9}
    pcs.write_state(config.PCS_STATE_PATH, [{"name": "hub", "sample": {**ok, "load5_core": 0.5}, "traffic": traffic},
                                            {"name": "w1", "sample": ok, "traffic": traffic},
                                            {"name": "w2", "sample": {**ok, "load5_core": 0.2}, "traffic": None}], time.time())
    assert sessguard.launch_pc(conn, new(conn)) == "w2"
    (tmp_path / "aa").rmdir()
    alive("w2", places=["/딴곳"])
    iid = new(conn)
    assert launchgate.held_why(fire(conn, iid)) == why and told == []
    pcs.write_state(config.PCS_STATE_PATH, [{"name": n, "sample": ok, "traffic": traffic} for n in ("hub", "w2")]
                    + [{"name": "w1", "sample": ok, "traffic": None}], time.time())
    assert auto(conn, new(conn)) == ("", "w1")
