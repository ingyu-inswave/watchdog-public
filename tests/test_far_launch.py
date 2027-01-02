"""이슈 #20676 판 4 — PC 를 골라 띄우고, 떴는지 모르는 것을 정산한다. 한 이슈에 세션이 둘 뜨지 않게 하는 자리다.

`w1` 로 가는 다리는 `test_far_acts.Road` 에 「했나」(`what`)의 답을 더한 것이다."""
import contextlib
import datetime
import json
import subprocess
import threading

import pytest

import config
import dispatch
import errand
import farside
import feeder
import gather
import issue_file
import issue_file_view
import issues
import launchgate
import mirror
import notify
import owner
import pcagent
import pclink
import pcs
import repos
import sessguard
import test_mirror
import tracker
import work
import helpers
from test_far_acts import GOOD, Road, wd  # noqa: F401 — 픽스처
from test_mirror_read import A, B, C, Pc, far_row, here, signed  # noqa: F401 — 픽스처

RUN, STOP = dispatch.run_claude, dispatch.stop_session          # 루트 conftest 가 대역으로 바꾸기 앞의 것
OUT = {"rc": 0, "out": f"backgrounded · {A[:8]} · 이름", "id8": A[:8], "via": "이름"}
WAIT = "w1 이 닿지 않아 기다린다"
UNSURE = "w1 에 띄웠는지 모른다 — 다시 이어지면 확인한다"


class Asked(Road):
    """물음(`what`)에도 답하는 다리. `book` 은 번호 → `(상태, 답)` 이고 없는 번호는 `none` 이다."""

    def __init__(self, wd, pc="w1"):
        self.book, self.asked = {}, []
        super().__init__(wd, pc)

    def _one(self, conn):
        peek = b""
        while not peek.endswith(b"\n") and b"\n" not in peek:
            got = conn.recv(1 << 16, 2)         # MSG_PEEK
            if not got:
                conn.close()
                return
            peek = got
        head = json.loads(peek.split(b"\n", 1)[0])
        if head["errand"] != "what":
            return super()._one(conn)
        with conn:
            conn.recv(1 << 16)
            self.asked.append(head["id"])
            state, result = self.book.get(head["id"], ("none", {}))
            body = json.dumps(result).encode()
            conn.sendall(json.dumps({"errand": "is", "id": head["id"], "state": state, "len": len(body)}).encode() + b"\n" + body)


@pytest.fixture
def road(wd, monkeypatch):  # noqa: F811
    r = Asked(wd)
    r.led = []                      # 기준 브랜치를 맞춘 자리 — 진짜는 창구로 git 을 나른다(`test_gather`)
    monkeypatch.setattr(gather, "lead", lambda key, pc, sec: r.led.append((key, pc, len(r.did))) or "")
    r.say = lambda name, args: ("done", {**GOOD, "launch": OUT, "stop": {"stopped": True, "out": "stopped"}}[name])
    yield r
    r.shut()
    assert r.bad == []


@pytest.fixture
def conn(wd, tmp_path, monkeypatch):  # noqa: F811
    """저장소 `aa` 가 있고 폴더 신뢰도 있는 관제소. 이 PC 에서 뜬 것은 `conn_local` 이 센다."""
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    monkeypatch.setattr(dispatch, "run_claude", RUN)
    monkeypatch.setattr(dispatch, "stop_session", STOP)
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "neutral"))
    monkeypatch.setenv("HOME", str(tmp_path))
    c = tracker.connect()
    (tmp_path / "aa").mkdir()
    repos.add(c, "aa", github="own/aa", base="main")
    repos.bind(c, "aa", "local", str(tmp_path / "aa"))
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {str(tmp_path / "aa"): {"hasTrustDialogAccepted": True}}}))
    yield c
    c.close()


@pytest.fixture
def local(monkeypatch):
    """이 PC 에서 뜬 발사."""
    got = []

    def start(prompt, seq, cwd="~", **kw):
        got.append(cwd)
        return ("여기", 0, f"backgrounded · {B[:8]} · 여기")
    monkeypatch.setattr(dispatch, "_launch_now", start)
    return got


@pytest.fixture
def told(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: got.append((title, kw.get("body", ""))) or True)
    return got


def there(*alive, places=True, age=0, folder=None, trust=True):
    """`w1` 의 산 목록 한 벌. `places` 가 거짓이면 옛 코드의 feeder 다."""
    folder = folder or [dict(r)["local_path"] for r in _paths()]
    d = {"rows": list(alive), "boot": "b1", **({"repos": folder, "trust": folder if trust else []} if places else {})}
    p = Pc("w1")
    data = json.dumps(d).encode()
    p.sink.take({"feed": "live", "len": len(data)}, data)
    if age:
        p.age(age)
    return p


def _paths():
    c = tracker.connect()
    try:
        return c.execute("SELECT local_path FROM executor_repo").fetchall()
    finally:
        c.close()


def new(c, sid="", pc="", **kw):
    iid = tracker.create(c, "일", size="M", tags="repo:aa")
    if sid:
        tracker.add_session(c, iid, "t", claude_sid=sid, bg_id=sid[:8], pc=pc, **kw)
    return iid


def old(c, iid):
    """앞 회차 하나가 어제 `w1` 에서 끝났다."""
    c.execute("INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,origin,pc) VALUES(?,'t',?,'2026-12-24T10:00:00',?,'launch','w1')",
              (iid, C, C[:8]))
    c.commit()
    return iid


def press(c, iid, **opts):
    """사람이 누른 띄우기."""
    return issues._launch_once(c, iid, tracker.get(c, iid), {"model": "opus", "effort": "high", "ctx_max": 70, **opts}, "일해라")


def auto(c, iid, **kw):
    return issues._auto_launch(c, iid, None, auto_next=False, **{"by": "event", **kw})


def rows(c, kind="launch"):
    return [dict(r) for r in c.execute("SELECT * FROM work WHERE kind=? ORDER BY id", (kind,))]


def logs(c, iid):
    return [r["text"] for r in c.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


def bound(c, iid):
    return [(s["bg_id"], s["pc"], s["origin"]) for s in tracker.sessions_for(c, iid)]


def cut(c, road, iid):
    """`do` 를 보낸 뒤 답 없이 끊긴 띄우기 하나 → 그 행."""
    road.say = lambda name, args: None
    res = press(c, iid)
    assert res.kind == "fail" and res.maybe and "w1" in res.reason
    return rows(c)[-1]


def settle(c, **kw):
    import batch
    return batch.settle_asks(c, **kw)


def ago(c, rid, sec, cell="updated"):
    at = (datetime.datetime.now() - datetime.timedelta(seconds=sec)).isoformat(timespec="seconds")
    c.execute(f"UPDATE work SET {cell}=? WHERE id=?", (at, rid))
    c.commit()


# ── 어디에 띄우나 ──────────────────────────────────────────────────────────

def test_다른_PC_가_없으면_자리와_질의가_전과_같다(conn, tmp_path):
    iid = new(conn, B)
    sessguard.has_far()
    said = []
    conn.set_trace_callback(said.append)
    assert repos.launch_cwd(conn, iid) == str(tmp_path / "aa")
    plain, said[:] = list(said), []
    assert dispatch.launch_place(conn, iid) == (str(tmp_path / "aa"), "")
    conn.set_trace_callback(None)
    extra = [q for q in said if q not in plain]
    assert not any(t in q for q in extra for t in ("issue_session", " work", " pc ", "session_lease"))


def test_다음_회차는_앞_회차가_돈_PC_이고_고른_까닭이_선다(conn, road, tmp_path):
    iid = old(conn, new(conn))
    there()
    assert dispatch.launch_place(conn, iid) == (str(tmp_path / "aa"), "w1")
    assert press(conn, iid).kind == "ok"
    assert any("w1" in x and "앞 회차" in x for x in logs(conn, iid))


@pytest.mark.parametrize("pick, home, want", [("w1", False, "w1"), ("", True, ""), ("w1", True, "w1")])
def test_사람이_고른_PC_가_먼저다(conn, road, local, pick, home, want):
    iid = new(conn)
    if home:
        old(conn, iid)
    there()
    res = press(conn, iid, pc=pick)
    assert res.kind == "ok", res
    assert bound(conn, iid)[0] == ((A if want else B)[:8], want, "launch")
    assert road.names() == (["launch"] if want else []) and len(local) == (not want)
    assert any(("앞 회차가 돈 PC" if home and want else "골랐다") in x for x in logs(conn, iid))        # 칸의 처음 값은 고른 것이 아니다


def test_앞_회차의_PC_가_닿지_않으면_관제소로_떨어지지_않고_기다린다(conn, road, local, told):
    iid = old(conn, new(conn))
    signed(conn, "w1")
    there()
    road.tell(up=False)
    with pytest.raises(repos.NoLaunchRepo, match="^w1 ") as e:
        dispatch.launch_place(conn, iid, kind="auto")
    assert launchgate.is_far(str(e.value))
    for by in ("event", "date", "queue", "own"):
        assert launchgate.block(conn, tracker.get(conn, iid), by=by) == WAIT
    before = logs(conn, iid)
    assert launchgate.held_why(auto(conn, iid)) == WAIT
    assert (logs(conn, iid), told, local, road.did) == (before, [], [], [])
    assert press(conn, iid).kind != "ok" and local == []
    road.tell()
    assert launchgate.block(conn, tracker.get(conn, iid), by="date") is None
    there(age=60)
    assert launchgate.block(conn, tracker.get(conn, iid), by="date") == WAIT


@pytest.mark.parametrize("kw, word", [({"folder": ["/딴곳"]}, "저장소가 없다"), ({"trust": False}, "신뢰가 없다"), ({"places": False}, "아직")])
def test_폴더와_신뢰는_그_PC_의_것을_본다(conn, road, local, kw, word):
    iid = old(conn, new(conn))
    there(**kw)
    with pytest.raises(repos.NoLaunchRepo) as e:
        dispatch.launch_place(conn, iid)
    assert str(e.value).startswith("w1") and word in str(e.value)
    assert press(conn, iid).kind != "ok" and road.did == local == []


def test_폴더를_아직_모르면_자동_길은_기다리고_없으면_까닭과_함께_진다(conn, road, told):
    iid = old(conn, new(conn))
    there(places=False)
    assert launchgate.held_why(auto(conn, iid)) and told == []
    there(trust=False)
    line = auto(conn, iid)
    assert line.startswith("launch-blocked: w1") and len(told) == 1


def test_이_PC_의_폴더가_없어도_그_PC_에_있으면_띄운다(conn, road, tmp_path):
    iid = old(conn, new(conn))
    there()
    (tmp_path / "aa").rmdir()
    assert dispatch.launch_place(conn, iid)[1] == "w1"


def test_그_PC_에_따로_묶은_폴더가_먼저다(conn, road):
    iid = old(conn, new(conn))
    repos.bind(conn, "aa", "w1", "/srv/aa")
    there()
    assert dispatch.launch_place(conn, iid) == ("/srv/aa", "w1")


def test_한_번짜리_도우미와_조정자는_늘_이_PC_다(conn, road, tmp_path):
    iid = old(conn, new(conn))
    there()
    assert dispatch.launch_place(conn, iid, kind="oneshot")[1] == ""
    conn.execute("UPDATE issue SET tags=tags||',조정' WHERE id=?", (iid,))
    conn.commit()
    assert dispatch.launch_place(conn, iid, kind="auto")[1] == ""


# ── 띄우기 ─────────────────────────────────────────────────────────────────

def test_띄우기는_채우지_않은_발사문을_보내고_번호와_PC_를_적는다(conn, road, local):
    there()
    name, rc, out = RUN("{wd_bin}/x 해라", 7, cwd="/w", model="opus", effort="high", pc="w1")
    assert (name, rc) == ("이름", 0) and A[:8] in out and local == []
    (kind, args), = road.did
    assert kind == "launch" and args["prompt"] == "{wd_bin}/x 해라" and not {"pc", "ask", "tie", "driver"} & set(args)
    r, = rows(conn)
    p = json.loads(r["payload"])
    assert (r["state"], p["pc"], [p["ask"]]) == ("done", "w1", road.ids)
    assert tracker.pc_of_session(conn, bg=A[:8]) == "w1"


def test_Claude_가_아닌_구동기와_한_번짜리는_다른_PC_에서_거절한다(conn, road, local, monkeypatch):
    there()
    assert RUN("x", 7, pc="w1", once=True)[1] == 2
    monkeypatch.setattr(dispatch.driver, "pick", lambda *a, **k: dispatch.driver.API)
    monkeypatch.setattr(dispatch.driver, "fit", lambda n, m, e: (m, e))
    monkeypatch.setattr(dispatch.driver, "issue_refusal", lambda *a, **k: "")
    _n, rc, out = RUN("x", 7, pc="w1")
    assert rc == 2 and "w1" in out and road.did == local == []


def test_띄운_직후_거울에_없어도_또_띄우지_않는다(conn, road, local):
    iid = new(conn)
    there()
    assert press(conn, iid, pc="w1").kind == "ok"
    assert bound(conn, iid) == [(A[:8], "w1", "launch")]
    there()                                             # 새 목록이지만 그 세션은 아직 없다
    assert press(conn, iid).kind == "taken"
    assert press(conn, iid, pc="").kind == "taken"      # 다른 PC 를 골라도 같다
    assert launchgate.block(conn, tracker.get(conn, iid), by="date")
    there(far_row(A))
    assert press(conn, iid).kind == "taken"
    there()
    ago(conn, rows(conn)[-1]["id"], 60)
    assert press(conn, iid).kind == "ok"                # 거울이 따라온 뒤에도 없으면 끝난 것이다
    assert road.names() == ["launch"] * 2 and local == []


def test_다른_프로세스가_띄우는_중이면_기다린다(conn, road, local):
    iid = new(conn)
    there()
    conn.execute("INSERT INTO work(executor_id,kind,payload,state,lease_until,issue_id,created,updated) VALUES('local','launch',?,'started',?,?,?,?)",
                 (json.dumps({"pc": "w1", "ask": "a" * 32}), work._now(30), iid, work._now(), work._now()))
    conn.commit()
    v = sessguard.check_start(conn, iid, there=None)
    assert not v.ok and launchgate.is_far(v.reason) and v.reason.startswith("w1")


def test_저절로_띄우던_것이_거절되면_다음_차례로_미룬다(conn, road, local, told):
    iid = old(conn, new(conn))
    there()
    road.say = lambda name, args: ("refused", {"code": "away", "reason": "아직 준비가 안 됐다"})
    before = logs(conn, iid)
    assert launchgate.held_why(auto(conn, iid)) == WAIT
    assert (logs(conn, iid), told, local) == (before, [], []) and tracker.get(conn, iid)["state"] == "open"
    res = press(conn, iid)
    assert res.kind == "fail" and "아직 준비가 안 됐다" in res.reason       # 사람에게는 까닭이 선다
    road.say = lambda name, args: ("done", OUT)
    assert auto(conn, iid).startswith("launched")


def test_예약과_이어달리기도_앞_회차의_PC_로_간다(conn, road, local):
    iid = old(conn, new(conn))
    there()
    assert auto(conn, iid, by="date").startswith("launched") and bound(conn, iid)[0] == (A[:8], "w1", "launch")
    two = new(conn, B, "w1")
    there(far_row(B, status="busy"))
    road.say = lambda name, args: ("done", {**OUT, "id8": "c0c0c0c0", "out": "backgrounded · c0c0c0c0 · 이름"})
    line = auto(conn, two, by="own", caller=B[:8], lease_kind="continue")
    assert line.startswith("launched · c0c0c0c0"), line
    assert bound(conn, two)[0] == ("c0c0c0c0", "w1", "launch") and local == []
    assert tracker.leases_open(conn, two)[0]["old_bg"] == B[:8]


def test_쉬는_옛_세션은_그_PC_에서_끄고_띄운다(conn, road, local, monkeypatch):
    iid = new(conn, B, "w1")
    tracker.bg_launch_add(conn, B[:8], pc="w1")
    there(far_row(B))

    def say(name, args):
        if name == "stop":
            there()
            return "done", {"stopped": True, "out": "stopped"}
        return "done", OUT
    road.say = say
    assert auto(conn, iid, by="answer").startswith("launched")
    assert road.names() == ["stop", "launch"] and local == []


def test_방금_띄운_세션을_멈추면_끝난_것으로_본다(conn, road, local):
    """멈춘 뒤의 물음이 「아직 산 목록에 안 보인다」로 읽으면 세션만 끄고 안 띄운다."""
    iid = new(conn)
    there()
    assert press(conn, iid, pc="w1").kind == "ok"
    assert "방금 띄웠다" in sessguard.clear_for_launch(conn, iid, pick="w1")[1]      # 누가 멈춘 것이 아니면 아직 안 보이는 것이다
    there(far_row(A))
    road.say = lambda name, args: there() and ("done", {"stopped": True, "out": "stopped"})
    assert sessguard.clear_for_launch(conn, iid, pick="w1") == (True, "stopped")
    assert road.names() == ["launch", "stop"] and local == []


def test_방금_띄운_세션을_사람이_멈추고_띄워도_끝난_것으로_본다(conn, road, local):
    iid = new(conn)
    there()
    assert press(conn, iid, pc="w1").kind == "ok"
    there(far_row(A))
    road.say = lambda name, args: there() and ("done", {"stopped": True, "out": "stopped"})
    assert issues._stop_for_manual(conn, iid, pick="w1") == (True, "")
    assert road.names() == ["launch", "stop"]
    again(road)
    assert press(conn, iid, pc="w1").kind == "ok" and bound(conn, iid)[0][0] == C[:8]


def again(road):
    """다음 띄우기는 새 세션 `C` 를 낸다."""
    road.say = lambda name, args: ("done", {"launch": {**OUT, "id8": C[:8], "out": f"backgrounded · {C[:8]} · 이름"}, "stop": {"stopped": there() and True, "out": "stopped"}}[name])


@pytest.mark.parametrize("way", ["저절로", "머지 수리"])
def test_방금_띄운_세션을_가드가_멈추면_그_자리에서_띄운다(conn, road, local, way):
    """띄우기 직전의 재확인도 가드가 멈춘 세션을 「아직 안 보인다」로 안 센다(이슈 #20779) — 세면 세션만 끄고 보류한 뒤 다음 tick 이 띄워 알림이 둘이다."""
    iid = new(conn)
    there()
    assert press(conn, iid, pc="w1").kind == "ok"
    there(far_row(A))
    again(road)
    if way == "저절로":
        assert auto(conn, iid).startswith("launched")
    else:
        mark = sessguard.launch_mark(conn, iid)
        assert sessguard.clear_for_launch(conn, iid, pick="w1") == (True, "stopped")
        assert sessguard.launch_alone(conn, iid, lambda: "떴다", mark=mark) == ("", "떴다")
    assert road.names() == ["launch", "stop", "launch"][:3 if way == "저절로" else 2] and local == []


def test_멈춘_뒤에_다시_이어_띄운_세션은_보일_때까지_기다린다(conn, road, local):
    iid = new(conn)
    there()
    assert press(conn, iid, pc="w1").kind == "ok"
    there(far_row(A))
    again(road)
    assert sessguard.clear_for_launch(conn, iid, pick="w1") == (True, "stopped")
    assert sessguard.check_start(conn, iid, there=None, pick="w1").ok
    conn.execute("INSERT INTO work(executor_id,kind,payload,state,created,updated) VALUES('local','resume',?,'done',?,?)",
                 (json.dumps({"session_id": A, "pc": "w1", "ask": "a" * 32}), work._now(), work._now()))
    conn.commit()
    v = sessguard.check_start(conn, iid, there=None, pick="w1")
    assert not v.ok and "이어 띄웠다" in v.reason


def test_못_멈춘_정지는_끝난_것으로_안_본다(conn, road, local):
    iid = new(conn)
    there()
    assert press(conn, iid, pc="w1").kind == "ok"
    road.say = lambda name, args: ("done", {"stopped": False, "out": "No job matching"})
    assert dispatch.stop_session(A[:8])[0] is False
    assert "방금 띄웠다" in sessguard.check_start(conn, iid, there=None, pick="w1").reason


def test_일하는_세션이_그_PC_에_있으면_안_띄운다(conn, road, local):
    iid = new(conn, B, "w1")
    there(far_row(B, status="busy"))
    v = sessguard.check_start(conn, iid, there=None)
    assert not v.ok and v.live and "볼 수만" not in v.reason
    assert not auto(conn, iid).startswith("launched") and road.did == local == []


# ── 정산 ───────────────────────────────────────────────────────────────────

def test_떴는지_모르면_정산_전에는_새로_띄우지_않는다(conn, road, local, told):
    iid = new(conn)
    there()
    r = cut(conn, road, old(conn, iid))
    assert r["state"] == "uncertain"
    for kw in ({}, {"there": None}, {"there": "w1"}, {"there": None, "pick": ""}, {"there": None, "pick": "w1"}):
        v = sessguard.check_start(conn, iid, **kw)
        assert (v.ok, v.reason) == (False, UNSURE), kw
    assert launchgate.block(conn, tracker.get(conn, iid), by="date") == UNSURE
    assert launchgate.held_why(auto(conn, iid)) == UNSURE and told == []
    assert press(conn, iid, pc="").kind == "taken" and local == []
    assert sessguard.check_start(conn, new(conn), there=None).ok        # 다른 이슈는 지나간다


def test_저절로_띄우다_모르게_된_것은_표식도_알림도_없이_기다린다(conn, road, told):
    iid = old(conn, new(conn))
    there()
    road.say = lambda name, args: None
    assert launchgate.held_why(auto(conn, iid)) == UNSURE and told == []
    assert tracker.NO_LAUNCH_TAG not in tracker.get(conn, iid)["tags"]


def test_뜬_것이면_이슈의_세션으로_선다(conn, road, local, told):
    iid = old(conn, new(conn))
    tracker.add_issue_tag(conn, iid, "wait:push")
    there()
    road.say = lambda name, args: None
    issues._auto_launch(conn, iid, {"notify": 1, "ctx_max": 40}, auto_next=False, by="date")
    r = rows(conn)[-1]
    ago(conn, r["id"], 300, "created")
    there(far_row(A))
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    assert settle(conn)
    s = tracker.sessions_for(conn, iid)[0]
    assert (s["bg_id"], s["pc"], s["origin"], s["notify"], s["ctx_max"], s["launch_by"]) == (A[:8], "w1", "launch", 1, 40, "date")
    assert s["created"] == rows(conn)[-1]["created"]                    # 회차의 시작은 띄운 때다
    row = tracker.get(conn, iid)
    assert row["state"] == "doing" and "wait:push" not in row["tags"]
    assert rows(conn)[-1]["state"] == "done" and A[:8] in tracker.owned_bg_ids(conn)
    assert tracker.pc_of_session(conn, bg=A[:8]) == "w1"
    v = sessguard.check_start(conn, iid, there=None)
    assert not v.ok and v.live
    assert settle(conn) == [] and len(bound(conn, iid)) == 2


def test_인계하다_모르게_된_것이_떴으면_잠금도_선다(conn, road):
    iid = new(conn, B, "w1")
    there(far_row(B, status="busy"))
    road.say = lambda name, args: None
    auto(conn, iid, by="own", caller=B[:8], lease_kind="continue")
    road.book[json.loads(rows(conn)[-1]["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    lease, = tracker.leases_open(conn, iid)
    assert (lease["old_bg"], lease["new_bg"]) == (B[:8], A[:8])


def test_안_뜬_것이면_다시_띄울_수_있다(conn, road, local):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    settle(conn)
    assert road.asked == [json.loads(r["payload"])["ask"]] and rows(conn)[-1]["state"] == "failed"
    road.say = lambda name, args: ("done", OUT)
    assert press(conn, iid).kind == "ok" and road.names() == ["launch"] * 2


@pytest.mark.parametrize("state, result, want", [("refused", {"code": "late", "reason": "늦었다"}, "refused"),
                                                 ("failed", {"code": "error", "reason": "못 띄웠다"}, "failed"),
                                                 ("failed", {"rc": 2, "out": "신뢰", "id8": "", "via": "x"}, "failed")])
def test_안_된_것을_아는_답은_곧바로_풀린다(conn, road, told, state, result, want):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    road.book[json.loads(r["payload"])["ask"]] = (state, result)
    settle(conn)
    assert rows(conn)[-1]["state"] == want and sessguard.check_start(conn, iid, there=None).ok and told == []


@pytest.mark.parametrize("answer", [("started", {}), ("failed", {"code": "unsure", "reason": "하다가 멈췄다"})])
def test_했는지_그_PC_도_모르면_10분을_더_기다리고_알린다(conn, road, told, answer):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    road.book[json.loads(r["payload"])["ask"]] = answer
    settle(conn)
    assert rows(conn)[-1]["state"] == "uncertain" and told == []
    ago(conn, r["id"], 601)
    settle(conn)
    got = rows(conn)[-1]
    assert got["state"] == "failed" and "모른다" in got["result"] and len(told) == 1 and "w1" in "".join(told[0])
    assert any("모른다" in x for x in logs(conn, iid))
    settle(conn)
    assert len(told) == 1


def test_답이_없어도_이름이_같은_산_세션이_보이면_그것이_그_세션이다(conn, road, told):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    p = json.loads(r["payload"])
    road.book[p["ask"]] = ("started", {})
    at = int(datetime.datetime.fromisoformat(r["created"]).timestamp() * 1000) + 500
    there(far_row(B, name=p["display"], started_at=at - 90_000), far_row(A, name=p["display"], started_at=at))
    settle(conn)
    assert bound(conn, iid)[0] == (A[:8], "w1", "launch") and rows(conn)[-1]["state"] == "done" and told == []


def test_사흘_넘은_것의_없다는_안_했다가_아니다(conn, road, told):
    there()
    r = cut(conn, road, old(conn, new(conn)))
    ago(conn, r["id"], errand.KEEP_SEC + 60, "created")
    ago(conn, r["id"], errand.KEEP_SEC)
    settle(conn)
    assert "모른다" in rows(conn)[-1]["result"] and len(told) == 1


def test_닿지_않으면_그대로_둔다(conn, road, told):
    there()
    iid = old(conn, new(conn))
    cut(conn, road, iid)
    before = rows(conn)
    road.tell(up=False)
    settle(conn)
    there(age=60)
    settle(conn)
    assert rows(conn) == before and road.asked == [] and told == []


def test_둘이_함께_정산해도_한_번만_선다(conn, road):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    there(far_row(A))
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    gate, bad = threading.Barrier(4), []

    def one():
        c = tracker.connect()
        try:
            gate.wait()
            settle(c)
        except Exception as e:  # noqa: BLE001
            bad.append(e)
        finally:
            c.close()
    ts = [threading.Thread(target=one) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    settle(conn)
    assert bad == [] and [b for b in bound(conn, iid) if b[0] == A[:8]] == [(A[:8], "w1", "launch")]


def test_정산하다_죽어도_다음_정산이_잇는다(conn, road, monkeypatch):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    with monkeypatch.context() as m:
        m.setattr(work, "settle", lambda *a, **k: (_ for _ in ()).throw(OSError("죽었다")))
        settle(conn)
    assert rows(conn)[-1]["state"] == "uncertain" and not sessguard.check_start(conn, iid, there=None).ok
    settle(conn)
    assert rows(conn)[-1]["state"] == "done" and len([b for b in bound(conn, iid) if b[0] == A[:8]]) == 1


def test_이미_끝난_세션이어도_회차로_남는다(conn, road):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    there()
    assert bound(conn, iid)[0] == (A[:8], "w1", "launch") and dispatch.launch_place(conn, iid)[1] == "w1"
    ago(conn, r["id"], 60)
    assert sessguard.check_start(conn, iid, there=None).ok


def test_그새_닫힌_이슈는_다시_열지_않고_알린다(conn, road, told):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    tracker.update(conn, iid, state="done")
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    there(far_row(A))
    settle(conn)
    assert tracker.get(conn, iid)["state"] == "done" and bound(conn, iid)[0][:2] == (A[:8], "w1")
    assert len(told) == 1 and A[:8] in "".join(told[0])


def test_그새_손으로_띄운_세션이_있으면_알리고_어느_것도_안_끈다(conn, road, told):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    ago(conn, r["id"], 60, "created")
    tracker.add_session(conn, iid, "t", claude_sid=B, bg_id=B[:8], pc="w1")
    there(far_row(A), far_row(B))
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    assert [b[0] for b in bound(conn, iid)][:2] == [B[:8], A[:8]]       # 뒤에 띄운 것이 더 새 회차다
    assert len(told) == 1 and road.names() == ["launch"]


def test_훅이_먼저_붙인_세션은_발사한_회차가_된다(conn, road):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    tracker.attach_session(conn, iid, A[:8], {"sid": A, "name": "x", "started": ""}, pc="w1")
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    assert [b for b in bound(conn, iid) if b[0] == A[:8]] == [(A[:8], "w1", "launch")]


def test_콘솔이_다시_떠_남은_행도_묻는다(conn, road):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    conn.execute("UPDATE work SET state='started', lease_until=? WHERE id=?", (work._now(-5), r["id"]))
    conn.commit()
    assert sessguard.check_start(conn, iid, there=None).reason == UNSURE
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    assert rows(conn)[-1]["state"] == "done" and bound(conn, iid)[0][0] == A[:8]


@pytest.mark.parametrize("kind, payload, result", [
    ("stop", {"bg_id": A[:8]}, {"stopped": True, "out": "stopped"}),
    ("resume", {"session_id": A, "prompt": "x", "cwd": "/w"}, {"ok": True, "out": "woke", "id8": A[:8], "stray": ""}),
    ("chat", {"sock": "w1!/tmp/s", "text": "x", "timeout": 3.0}, {}),
    ("code_mail", {"sid": A, "full": "x", "short": "x", "meta": {}}, {"mid": "m1"})])
def test_다섯_종류를_모두_묻는다(conn, road, kind, payload, result):
    new(conn, A, "w1")
    there()
    wid = work.enqueue(conn, kind, payload, executor_id="local")
    conn.execute("UPDATE work SET state='uncertain' WHERE id=?", (wid,))
    conn.commit()
    road.book[dispatch.ask_of(wid, payload)] = ("done", result)
    settle(conn)
    r = rows(conn, kind)[-1]
    assert r["state"] == "done" and json.loads(r["result"])["settled"]
    if kind == "resume":
        assert tracker.pc_of_session(conn, bg=A[:8]) == "w1"


def test_이어_띄웠는지_모르는_세션이_있어도_새로_안_띄운다(conn, road):
    iid = new(conn, A, "w1")
    there()
    wid = work.enqueue(conn, "resume", {"session_id": A, "prompt": "x", "cwd": "/w", "pc": "w1", "ask": "b" * 32}, executor_id="local")
    conn.execute("UPDATE work SET state='uncertain' WHERE id=?", (wid,))
    conn.commit()
    v = sessguard.check_start(conn, iid, there=None)
    assert not v.ok and launchgate.is_far(v.reason)
    assert sessguard.check_start(conn, iid, caller=A[:8], wake=True).ok        # 그 세션을 다시 깨우는 것은 작업자가 가른다


def test_다른_PC_가_없으면_정산은_아무것도_안_한다(conn, wd):  # noqa: F811
    said, had = [], sorted(p.name for p in wd.rglob("*"))
    conn.set_trace_callback(said.append)
    assert settle(conn) == []
    conn.set_trace_callback(None)
    assert said == [] and sorted(p.name for p in wd.rglob("*")) == had


# ── 이 PC 를 도는 다리 ─────────────────────────────────────────────────────

@pytest.fixture
def loop(wd, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pclink, "loopback_errand", lambda: True)
    r = Asked(wd, "loopback")
    r.say = lambda name, args: ("done", OUT)
    yield r
    r.shut()


def test_loopback_으로_띄운_것은_이_PC_의_세션이다(conn, loop, local):
    iid = new(conn)
    assert dispatch.launch_place(conn, iid)[1] == ""
    assert press(conn, iid).kind == "ok" and loop.names() == ["launch"] and local == []
    assert bound(conn, iid) == [(A[:8], "", "launch")]
    assert conn.execute("SELECT pc FROM bg_launch").fetchone()["pc"] == ""


def test_loopback_으로_띄우고_회차를_적기_전에_죽어도_또_안_뜬다(conn, loop, local):
    iid = new(conn)
    assert RUN("해라", f"i{iid}x1", display="이름", issue_id=iid, tie={})[1] == 0
    assert "이 PC 에 방금 띄웠다" in sessguard.check_start(conn, iid).reason
    ago(conn, rows(conn)[-1]["id"], 4000)
    settle(conn)
    assert bound(conn, iid) == [(A[:8], "", "launch")] and sessguard.check_start(conn, iid).ok


def test_loopback_이_거절하면_여기서_띄우고_모르면_정산한다(conn, loop, local):
    iid = new(conn)
    loop.say = lambda name, args: ("refused", {"code": "away", "reason": "준비"})
    assert press(conn, iid).kind == "ok" and len(local) == 1
    two = new(conn)
    loop.say = lambda name, args: None
    assert press(conn, two).kind == "fail"
    v = sessguard.check_start(conn, two)
    assert not v.ok and v.reason.startswith("이 PC 에 띄웠는지 모른다")
    loop.book[json.loads(rows(conn)[-1]["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    assert bound(conn, two) == [(A[:8], "", "launch")]
    loop.tell(up=False)
    assert press(conn, new(conn)).kind == "ok" and len(local) == 2


# ── 들어오는 값 ────────────────────────────────────────────────────────────

def form(**kw):
    return {k: [v] for k, v in {"prompt": "일해라", "pf_force": "1", **kw}.items()}


def test_폼이_고른_PC_는_서버가_다시_본다(conn, road, local):
    there()
    base = {"ssh": "me@h", "slots": 1, "session_slots": 1, "on_mode": "always", "rank": 1, "only_on_power": 0, "only_on_net": "", "wd_dir": ""}
    pcs.add(conn, {**base, "name": "w1", "jobs": "session"}, 1_800_000_000.0)
    pcs.add(conn, {**base, "name": "w3", "jobs": "run", "session_slots": 0}, 1_800_000_000.0)
    iid = new(conn)
    for pc, word in (("w9", "w9"), ("w3", "w3"), ("W1;x", "PC")):
        code, page, loc = issues.handle_session_launch(iid, form(pc=pc))
        assert 400 <= code < 500 and word in page and loc == "", pc
        code, page, loc = issues.handle_session_launch(iid, form(pc=pc, quick="1"))
        assert 400 <= code < 500 and loc
    road.tell(up=False)
    code, page, _loc = issues.handle_session_launch(iid, form(pc="w1"))
    assert code == 409 and "w1" in page
    road.tell()
    assert road.did == local == [] and bound(conn, iid) == []
    code, page, loc = issues.handle_session_launch(iid, form(pc="w1"))
    assert loc, page
    assert bound(conn, iid) == [(A[:8], "w1", "launch")]
    two = old(conn, new(conn))
    assert issues.handle_session_launch(two, form(pc=dispatch.CONSOLE_PC))[2]
    assert bound(conn, two)[0][:2] == (B[:8], "")


def test_확인_화면은_고른_PC_를_다시_싣는다():
    assert "pc" in issues._LAUNCH_FORM_KEYS


# ── 폴더와 신뢰가 오는 길 ──────────────────────────────────────────────────

def test_산_목록의_머리가_폴더와_신뢰를_나른다(conn, tmp_path):
    there()
    want = (frozenset({str(tmp_path / "aa")}),) * 2
    assert mirror.places("w1") == want
    there(trust=False)                                  # 행은 그대로여도 머리가 바뀌면 새로 적는다
    assert mirror.places("w1") == (want[0], frozenset())
    there(places=False)
    assert mirror.places("w1") == (None, None) and mirror.places("w9") == (None, None)
    for bad in ("x", [1], {"a": 1}, ["/a"] * 5000):
        p = Pc("w1")
        data = json.dumps({"rows": [], "boot": "b", "repos": bad, "trust": bad}).encode()
        p.sink.take({"feed": "live", "len": len(data)}, data)
        assert mirror.places("w1") == (None, None) and not mirror.live("w1").lost


def test_feeder_는_등록_저장소_가운데_있는_것과_신뢰를_잰다(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for d in ("aa", "bb"):
        (tmp_path / d).mkdir()
    cj = tmp_path / ".claude.json"
    cj.write_text(json.dumps({"projects": {str(tmp_path / "aa"): {"hasTrustDialogAccepted": True}}}))
    names = [str(tmp_path / x) for x in ("aa", "bb", "cc")] + ["~/aa"]
    look = lambda got: feeder.Places(registered=lambda: got).look()  # noqa: E731
    assert look([(n, "main") for n in names]) == {"repos": sorted([names[0], names[1], "~/aa"]), "trust": sorted([names[0], "~/aa"])}
    assert look(None) == {}                             # 작은 사본을 못 읽었다
    cj.write_text("{깨짐")
    monkeypatch.setattr(repos, "TRUST_RETRY_S", 0)
    assert look([(names[0], "")]) == {"repos": [names[0]]}
    cj.unlink()
    assert look([(names[0], "")]) == {"repos": [names[0]], "trust": []}


def test_등록_표를_한_번_못_읽어도_아는_폴더를_잃지_않는다(tmp_path, monkeypatch):
    """등록 표는 다리 너머의 문으로 읽어 기계가 밀리면 1초 안에 안 온다. 그때 비우면 다음에 잴 때까지 관제소가 그 PC 에 아무것도 못 띄운다(이슈 #20770)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    for n in ("aa", "bb"):
        (tmp_path / n / ".git").mkdir(parents=True)
    a, b = str(tmp_path / "aa"), str(tmp_path / "bb")
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {a: {"hasTrustDialogAccepted": True}}}))
    says = [None, [(a, "main"), (b, "main")], None, None, [(a, "main")], None]
    p = feeder.Places(registered=lambda: says.pop(0))
    assert p.look() == {}                               # 아직 한 번도 못 읽었다 — 모른다
    assert p.look() == p.look() == {"repos": [a, b], "trust": [a]}
    (tmp_path / "bb").rename(tmp_path / "gone")
    assert p.look() == {"repos": [a], "trust": [a]}     # 폴더와 신뢰는 늘 새로 잰다
    assert p.look() == p.look() == {"repos": [a], "trust": [a]}


# ── 이어달리기의 승계 ──────────────────────────────────────────────────────

def test_인계로_뜬_세션은_거울에_없어도_그_PC_의_것으로_붙는다(conn, road):
    iid = new(conn, B, "w1")
    there(far_row(B))
    assert issues.relay_inherit(conn, B[:8], A[:8])[0] == 1
    assert (A[:8], "w1", "inherit") in bound(conn, iid)
    tracker.bg_launch_add(conn, B[:8], pc="w1")
    issues._relay_ledger(conn, B[:8], A[:8])
    assert conn.execute("SELECT pc FROM bg_launch WHERE bg_id=?", (A[:8],)).fetchone()["pc"] == "w1"


# ── 정산의 빈틈 ────────────────────────────────────────────────────────────

def test_등록에서_지운_PC_의_것은_10분_뒤_모르는_것으로_끝난다(conn, road, told):
    there()
    base = {"ssh": "me@h", "slots": 1, "session_slots": 1, "on_mode": "always", "rank": 1, "only_on_power": 0, "only_on_net": "", "wd_dir": ""}
    pcs.add(conn, {**base, "name": "w1", "jobs": "session"}, 1_800_000_000.0)
    iid = old(conn, new(conn))
    r = cut(conn, road, iid)
    road.tell(up=False)
    ago(conn, r["id"], 601)
    settle(conn)
    assert rows(conn)[-1]["state"] == "uncertain" and told == []       # 등록된 PC 면 돌아오기를 기다린다
    pcs.delete(conn, "w1")
    settle(conn)
    got = rows(conn)[-1]
    assert got["state"] == "failed" and "모른다" in got["result"] and road.asked == []
    assert len(told) == 1 and "w1" in "".join(told[0]) and any("w1" in x and "모른다" in x for x in logs(conn, iid))


def test_뜬_세션이_벌써_적은_것이_있으면_표식과_상태를_안_덮는다(conn, road):
    iid = old(conn, new(conn))
    there()
    road.say = lambda name, args: None
    auto(conn, iid, by="answer")
    r = rows(conn)[-1]
    tracker.add_log(conn, iid, "결정을 올렸다", src=("session", "bin/issue-log", A[:8]))
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    tracker.add_issue_tag(conn, iid, "wait:push")
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    row = tracker.get(conn, iid)
    assert row["state"] == "doing" and {"wait:push", tracker.WAIT_DECISION_TAG} <= set(row["tags"].split(","))
    assert bound(conn, iid)[0] == (A[:8], "w1", "launch")


def test_띄운_뒤에_선_대기는_정산이_떼지_않는다(conn, road):
    iid = old(conn, new(conn))
    there()
    road.say = lambda name, args: None
    auto(conn, iid)
    tracker.add_issue_tag(conn, iid, "wait:push")
    road.book[json.loads(rows(conn)[-1]["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    assert "wait:push" in tracker.get(conn, iid)["tags"]


def test_닫힌_이슈의_세션이_이미_끝났으면_알리지_않는다(conn, road, told):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    tracker.update(conn, iid, state="done")
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    assert tracker.get(conn, iid)["state"] == "done" and bound(conn, iid)[0][0] == A[:8] and told == []


def test_사람이_누른_보류_이슈는_정산이_진행으로_옮긴다(conn, road):
    """누를 때 이미 보류였으면 사람이 푼 것이고, 누른 뒤에 선 보류는 그대로다."""
    for before, after, want in (("hold", "hold", "doing"), ("open", "hold", "hold")):
        iid = old(conn, new(conn))
        there()
        tracker.update(conn, iid, state=before)
        r = cut(conn, road, iid)
        tracker.update(conn, iid, state=after)
        road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
        settle(conn)
        assert tracker.get(conn, iid)["state"] == want, (before, after)


def test_훅이_붙인_행의_살려_둠은_남는다(conn, road):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    tracker.attach_session(conn, iid, A[:8], {"sid": A, "name": "x", "started": ""}, pc="w1")
    issues._keep_session(conn, iid, A[:8])
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    s, = (s for s in tracker.sessions_for(conn, iid) if s["bg_id"] == A[:8])
    assert (s["origin"], s["keep"], s["claude_sid"]) == ("launch", 1, A)


def test_따로_도는_두_프로세스가_함께_정산해도_한_번이다(conn, road, tmp_path, wd):  # noqa: F811
    """콘솔과 5분 점검은 다른 프로세스다 — 하나가 쥔 동안 다른 하나는 아무것도 안 한다."""
    import fcntl
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    with open(errand.wdhome.path("run", "errand-settle.lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert settle(conn) == [] and road.asked == [] and rows(conn)[-1]["state"] == "uncertain"
    assert settle(conn) and settle(conn) == []
    assert len([b for b in bound(conn, iid) if b[0] == A[:8]]) == 1


# ── 저절로 띄우는 자리 ─────────────────────────────────────────────────────

def test_처리기_앞에서_끊겨도_다음_차례로_미룬다(conn, road, local, told, monkeypatch):
    """폴더와 가드를 지난 뒤에 끊긴 것 — 처리기가 `dispatch.Elsewhere` 를 던진다."""
    iid = old(conn, new(conn))
    there()

    def gone(pc):
        raise dispatch.Elsewhere(pc, "w1 에 지금 일을 시킬 수 없다 — 다리가 이어지지 않았다")
    monkeypatch.setattr(dispatch, "_reach", gone)
    before = logs(conn, iid)
    assert launchgate.held_why(auto(conn, iid)) == WAIT and (logs(conn, iid), told, local, road.did) == (before, [], [], [])


def test_push_재개는_길이_닫힌_동안_예약을_지키고_실패로_세지_않는다(conn, road, told, monkeypatch):
    import batch
    iid = old(conn, new(conn))
    tracker.update(conn, iid, owner="claude")
    tracker.add_issue_tag(conn, iid, "wait:push")
    monkeypatch.setattr(batch, "_push_carries_merge", lambda *a: True)
    there()
    road.say = lambda name, args: ("refused", {"code": "away", "reason": "준비"})
    for n in range(batch.PUSH_FAIL_OFF + 2):              # 첫 번은 기준선만 잡는다
        batch.resume_on_push(tip=str(n) * 40, repo="aa")
    assert "wait:push" in tracker.get(conn, iid)["tags"] and batch._push_fail_streak(conn, iid) == 0
    assert any(WAIT in x for x in logs(conn, iid)) and not any("막" in t or "⛔" in t for t, _b in told)
    road.say = lambda name, args: ("done", OUT)
    batch.resume_on_push(tip="b" * 40, repo="aa")
    assert bound(conn, iid)[0] == (A[:8], "w1", "launch") and "wait:push" not in tracker.get(conn, iid)["tags"]


def test_계정_여유로_맡긴_이슈도_길이_닫힌_동안_표식과_몫을_지킨다(conn, road, told, monkeypatch):
    import batch
    iid = old(conn, new(conn))
    tracker.update(conn, iid, owner="claude")
    issues._park_acct(conn, iid, "계정 여유가 없다", {"by": "date", "wake": {"k": 0, "date": "2026-12-25"}})
    monkeypatch.setattr(launchgate, "room_state", lambda c, **k: type("S", (), {"state": "room"})())
    monkeypatch.setattr(launchgate, "acct_block", lambda *a, **k: "")
    there()
    before = logs(conn, iid)
    with monkeypatch.context() as m:                    # 기준 브랜치를 시한 안에 못 보내 물러난 것도 같다
        m.setattr(dispatch, "_lead", lambda pc, cwd: (_ for _ in ()).throw(dispatch._NoBase("away", "기준 브랜치를 보내는 중이다")))
        assert batch.resume_on_acct()[0] == 0 and road.names() == []
        assert tracker.WAIT_ACCT_TAG in tracker.get(conn, iid)["tags"] and logs(conn, iid) == before and told == []
    for answer in (("refused", {"code": "away", "reason": "준비"}), None):
        road.say = lambda name, args, answer=answer: answer
        assert batch.resume_on_acct()[0] == 0
        assert tracker.WAIT_ACCT_TAG in tracker.get(conn, iid)["tags"] and logs(conn, iid) == before and told == []
    road.book[json.loads(rows(conn)[-1]["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    assert tracker.WAIT_ACCT_TAG not in tracker.get(conn, iid)["tags"] and bound(conn, iid)[0][0] == A[:8]
    assert any(x.startswith(batch.ROW_WAKE_TAG) for x in logs(conn, iid))       # 날짜 깨우기는 쓴 것이 된다


def test_모르던_깨우기가_뜬_것이면_같은_깨우기가_또_띄우지_않는다(conn, road, monkeypatch):
    """제 머지를 기다리던 이슈 — 모른 채 미루며 되단 대기와 되밀 표식을 정산이 거둔다."""
    import batch
    iid = old(conn, new(conn))
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (iid,))
    conn.commit()
    tracker.add_issue_tag(conn, iid, "wait:merge")
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, detail="")
    there()
    road.say = lambda name, args: None
    out, _line = batch._resume_self(conn, iid, "a" * 40, "b", 0, "")
    assert out == batch.SELF_RESUME_HELD and "wait:merge" in tracker.get(conn, iid)["tags"]
    assert batch.retry_missed_wakes(conn)["waiting"] == 1 and road.names() == ["launch"]
    road.book[json.loads(rows(conn)[-1]["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    assert bound(conn, iid)[0] == (A[:8], "w1", "launch") and "wait:merge" not in tracker.get(conn, iid)["tags"]
    ago(conn, rows(conn)[-1]["id"], 60)                 # 그 회차가 끝난 뒤
    there()
    assert sum(batch.retry_missed_wakes(conn).values()) == 0 and road.names() == ["launch"]


def test_안_뜬_깨우기는_다음_점검이_다시_민다(conn, road):
    import batch
    iid = old(conn, new(conn))
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (iid,))
    conn.commit()
    tracker.add_issue_tag(conn, iid, "wait:merge")
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, detail="")
    there()
    road.say = lambda name, args: None
    batch._resume_self(conn, iid, "a" * 40, "b", 0, "")
    settle(conn)
    road.say = lambda name, args: ("done", OUT)
    batch.retry_missed_wakes(conn)
    assert bound(conn, iid)[0] == (A[:8], "w1", "launch") and road.names() == ["launch"] * 2


def test_닿지_않는_PC_의_산_세션은_까닭과_함께_기다리고_되풀이해_적지_않는다(conn, road, told):
    import batch
    iid = new(conn, B, "w1")
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (iid,))
    conn.commit()
    there(far_row(B, status="busy"))
    road.tell(up=False)
    out, why = batch._wake_same_issue(conn, iid, "이어라", why="x", by="own")
    assert out == batch.SELF_RESUME_HELD and "w1" in why and launchgate.is_far(why)
    batch._note_missed_wake(conn, iid, "far", iid, "a" * 40, "b", 0, pan=0, base="")
    before = logs(conn, iid)
    assert batch.retry_missed_wakes(conn)["waiting"] == 1 and logs(conn, iid) == before


def test_옛_코드의_작업자는_폴더가_없는_것이_아니라_모르는_것이다(conn, road):
    iid = old(conn, new(conn))
    there(places=False)
    with pytest.raises(repos.FarUnready) as e:
        dispatch.launch_place(conn, iid)
    assert launchgate.is_far(str(e.value)) and launchgate.is_far(e.value.why)


def test_관제소_PC_를_이름으로_대도_같다(conn, road, local, tmp_path):
    there()
    iid = new(conn)
    assert dispatch.launch_place(conn, iid, kind="auto", pc=dispatch.CONSOLE_PC) == (str(tmp_path / "aa"), "")
    assert RUN("x", 7, pc=dispatch.CONSOLE_PC)[1] == 0 and len(local) == 1 and road.did == []
    assert "pc" not in json.loads(rows(conn)[-1]["payload"])
    two = old(conn, new(conn))
    for kw in ({"pick": dispatch.CONSOLE_PC}, {"there": None, "pick": dispatch.CONSOLE_PC}):
        assert sessguard.check_start(conn, two, **kw).ok, kw
    assert sessguard.launch_pc(conn, two, dispatch.CONSOLE_PC) == ""


def test_다른_PC_가_없으면_가드는_다리_모듈도_파일도_더_안_본다(conn, monkeypatch):
    iid = new(conn)
    sessguard.check_start(conn, iid)
    opened, real = [], open
    monkeypatch.setattr("builtins.open", lambda *a, **k: opened.append(a[0]) or real(*a, **k))
    monkeypatch.setattr(pclink, "links", lambda: pytest.fail("다리의 상태를 읽었다"))
    assert not sessguard._looped() and opened == []


# ── 물을 길이 없어진 것, 못 알아본 것 ──────────────────────────────────────

SELF = "이 PC 에 띄웠는지 모른다 — 다시 이어지면 확인한다"


@contextlib.contextmanager
def hand():
    """사람이 콘솔에서 누른 요청."""
    tracker.set_src("web")
    try:
        with tracker.manual_launch():
            assert tracker.in_manual()
            yield
    finally:
        tracker.clear_src()


def late(*a, **k):
    raise subprocess.TimeoutExpired("claude", 20)


def ask(r):
    return json.loads(r["payload"])["ask"]


def slot(r):
    return json.loads(r["payload"])["display"]


def alone(monkeypatch):
    """다른 PC 가 하나도 안 남았다 — 거울 폴더도 지웠다."""
    import shutil
    shutil.rmtree(mirror.root(), ignore_errors=True)
    sessguard._TOLD.clear()


def test_자기_다리가_거절해_바로_띄운_것은_다리에_묻지_않는다(conn, loop, local, told, monkeypatch):
    iid = new(conn)
    loop.say = lambda name, args: ("refused", {"code": "away", "reason": "준비"})
    monkeypatch.setattr(dispatch, "_launch_now", late)
    assert press(conn, iid).maybe
    r, = rows(conn)
    assert r["state"] == "uncertain" and not {"pc", "ask", "tie"} & set(json.loads(r["payload"]))
    ago(conn, r["id"], 601)
    settle(conn)
    assert rows(conn)[0]["state"] == "uncertain" and loop.asked == [] and told == []      # 다리 없이 띄우다 모르게 된 것과 같다


def test_다리의_칸을_못_지우면_바로_띄우지_않는다(conn, loop, local, monkeypatch):
    """지우지 못한 채 띄우다 콘솔이 죽으면 정산이 「하지 않았다」로 읽는다."""
    iid = new(conn)
    loop.say = lambda name, args: ("refused", {"code": "away", "reason": "준비"})
    monkeypatch.setattr(work, "strip", lambda cells: False)
    assert launchgate.held_why(auto(conn, iid)) == "일 기록을 못 고쳤다 — 기다린다" and local == []
    assert press(conn, iid).kind == "fail" and local == []


def test_칸을_지우고_띄우기_전에_죽으면_이슈가_안_막힌다(conn, loop, monkeypatch):
    iid = new(conn)
    loop.say = lambda name, args: ("refused", {"code": "away", "reason": "준비"})

    class Killed(BaseException):
        pass

    def die(*a, **k):
        raise Killed
    monkeypatch.setattr(dispatch, "_launch_now", die)
    with pytest.raises(Killed):
        press(conn, iid)
    r, = rows(conn)
    assert r["state"] == "started" and "ask" not in json.loads(r["payload"])
    assert sessguard.check_start(conn, iid, there=None).ok


@pytest.mark.parametrize("other", [True, False])
@pytest.mark.parametrize("alive", [True, False])
def test_자기_다리를_꺼도_모르던_것은_끝난다(conn, loop, told, monkeypatch, here, other, alive):  # noqa: F811
    """`other` 는 다른 PC 의 거울이 있나."""
    if other:
        there()
    iid = new(conn)
    loop.say = lambda name, args: None
    assert press(conn, iid).maybe
    r, = rows(conn)
    monkeypatch.setattr(pclink, "loopback_errand", lambda: False)
    assert sessguard.check_start(conn, iid, there=None).reason == SELF       # 끝나기 전에는 새로 안 띄운다
    assert launchgate.block(conn, tracker.get(conn, iid), by="date") == SELF
    settle(conn)
    assert rows(conn)[0]["state"] == "uncertain" and told == []
    if alive:
        here(A, name=slot(r))
    ago(conn, r["id"], 601)
    settle(conn)
    assert loop.asked == []
    if alive:
        assert rows(conn)[0]["state"] == "done" and bound(conn, iid) == [(A[:8], "", "launch")] and told == []
        assert not sessguard.check_start(conn, iid, there=None).ok
    else:
        assert rows(conn)[0]["state"] == "failed" and len(told) == 1 and "이 PC" in "".join(told[0])
        assert sessguard.check_start(conn, iid, there=None).ok
    settle(conn)
    assert len(told) == (not alive)


def test_산_목록을_못_읽으면_끝내지_않는다(conn, loop, told, monkeypatch):
    iid = new(conn)
    loop.say = lambda name, args: None
    press(conn, iid)
    ago(conn, rows(conn)[0]["id"], 601)
    monkeypatch.setattr(pclink, "loopback_errand", lambda: False)
    with monkeypatch.context() as m:
        m.setattr(sessguard, "registry_rows", lambda *a, **k: (_ for _ in ()).throw(sessguard.RegistryError("깨졌다")))
        settle(conn)
        assert rows(conn)[0]["state"] == "uncertain" and told == []
    settle(conn)
    assert rows(conn)[0]["state"] == "failed" and len(told) == 1


def test_자기_다리가_잠깐_끊긴_것은_기다린다(conn, loop, told):
    iid = new(conn)
    loop.say = lambda name, args: None
    press(conn, iid)
    ago(conn, rows(conn)[0]["id"], 601)
    loop.tell(up=False)
    settle(conn)
    assert rows(conn)[0]["state"] == "uncertain" and told == [] and not sessguard.check_start(conn, iid).ok


def test_등록과_거울을_다_지워도_모르던_것은_끝난다(conn, road, told, monkeypatch):
    there()
    signed(conn, "w1")
    iid = new(conn)
    road.say = lambda name, args: None
    assert press(conn, iid, pc="w1").maybe
    road.tell(up=False)
    pcs.delete(conn, "w1")
    alone(monkeypatch)
    assert not sessguard.has_far() and not sessguard.check_start(conn, iid, there=None).ok
    ago(conn, rows(conn)[0]["id"], 601)
    settle(conn)
    settle(conn)
    assert rows(conn)[0]["state"] == "failed" and len(told) == 1 and "w1" in "".join(told[0])
    assert sessguard.check_start(conn, iid, there=None).ok


def test_지운_PC_의_마지막_거울에_그_세션이_있으면_회차로_선다(conn, road, told):
    there()
    signed(conn, "w1")
    iid = new(conn)
    road.say = lambda name, args: None
    press(conn, iid, pc="w1")
    there(far_row(A, name=slot(rows(conn)[0])), age=700)
    road.tell(up=False)
    pcs.delete(conn, "w1")
    settle(conn)
    assert bound(conn, iid) == [(A[:8], "w1", "launch")] and rows(conn)[0]["state"] == "done" and told == []


def test_등록_표를_못_읽으면_지운_PC_로_안_친다(conn, road, told, monkeypatch):
    there()
    iid = old(conn, new(conn))
    r = cut(conn, road, iid)
    ago(conn, r["id"], 601)
    road.tell(up=False)
    monkeypatch.setattr(pcs, "get", lambda *a: (_ for _ in ()).throw(OSError("못 읽는다")))
    settle(conn)
    assert rows(conn)[-1]["state"] == "uncertain" and told == []
    v = sessguard.check_start(conn, new(conn, C, "w1"), there=None)
    assert not v.ok and v.error


@pytest.mark.parametrize("what", ["장부", "표시"])
def test_장부에_못_적었으면_부탁을_안_보낸다(conn, road, local, monkeypatch, what):
    import sqlite3
    iid = old(conn, new(conn))
    there(far_row(B))
    if what == "장부":
        monkeypatch.setattr(work._Ledger, "_insert", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    else:
        monkeypatch.setattr(errand, "_mark_used", lambda: (_ for _ in ()).throw(OSError("디스크가 찼다")))
    assert launchgate.held_why(auto(conn, iid)) == "일 기록을 못 적었다 — 기다린다"
    res = press(conn, iid)
    assert res.kind == "fail" and not res.maybe and "일 기록을 못 적었다" in res.reason
    ok, out = STOP(B[:8])
    assert not ok and "일 기록을 못 적었다" in out
    with pytest.raises(dispatch.peersock.PeerError, match="일 기록을 못 적었다"):
        dispatch.post_chat("w1!/tmp/far.sock", "글")
    with pytest.raises(work.Refused, match="일 기록을 못 적었다"):
        dispatch.post_code_mail(B, "글", "글", {})
    assert road.did == [] and local == [] and sessguard.check_start(conn, iid, there=None).ok


def test_장부가_죽어도_자기_다리의_발사는_바로_뜬다(conn, loop, local, monkeypatch):
    import sqlite3
    monkeypatch.setattr(work._Ledger, "_insert", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    assert press(conn, new(conn)).kind == "ok" and len(local) == 1 and loop.did == []


@pytest.mark.parametrize("off", [-7200, -5, 0, 7200])
def test_작업자의_시계가_틀려도_뜬_세션을_알아본다(conn, road, told, off):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    road.book[ask(r)] = ("started", {})
    at = int(datetime.datetime.fromisoformat(r["created"]).timestamp() * 1000) + off * 1000
    there(far_row(A, name=slot(r), started_at=at))
    settle(conn)
    assert bound(conn, iid)[0] == (A[:8], "w1", "launch") and rows(conn)[-1]["state"] == "done" and told == []


def test_띄우기_전부터_있던_같은_이름의_세션은_그_세션이_아니다(conn, road, told):
    iid = old(conn, new(conn))
    row = tracker.get(conn, iid)
    name = issues._session_display(conn, iid, row["title"])
    at = int(datetime.datetime.now().timestamp() * 1000)
    there(far_row(B, name=name, started_at=at + 5_000))         # 시계가 빨라 뒤에 뜬 것으로 보인다
    r = cut(conn, road, iid)
    assert slot(r) == name
    road.book[ask(r)] = ("started", {})
    settle(conn)
    ago(conn, r["id"], 601)
    settle(conn)
    assert B[:8] not in [b[0] for b in bound(conn, iid)] and rows(conn)[-1]["state"] == "failed" and len(told) == 1


def test_다른_이슈에_묶인_세션은_안_붙인다(conn, road, told):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    road.book[ask(r)] = ("started", {})
    two = new(conn, B, "w1")
    there(far_row(B, name=slot(r), started_at=int(datetime.datetime.now().timestamp() * 1000) + 500))
    settle(conn)
    assert B[:8] not in [b[0] for b in bound(conn, iid)] and rows(conn)[-1]["state"] == "uncertain"
    assert [b[0] for b in bound(conn, two)] == [B[:8]]


def test_커밋_글로_다른_이슈에도_묶인_것은_붙인다(conn, road):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    road.book[ask(r)] = ("started", {})
    conn.execute("INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,origin,pc) VALUES(?,'',?,?,?,'commit','w1')",
                 (new(conn), A, work._now(), A[:8]))
    conn.commit()
    there(far_row(A, name=slot(r)))
    settle(conn)
    assert bound(conn, iid)[0] == (A[:8], "w1", "launch")


def test_없다는_답이어도_그_세션이_보이면_뜬_것이다(conn, road, told):
    """작업자의 장부가 지워졌거나 같은 이름의 다른 기계다."""
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    there(far_row(A, name=slot(r)))
    settle(conn)
    assert road.asked == [ask(r)] and bound(conn, iid)[0] == (A[:8], "w1", "launch") and told == []


@pytest.mark.parametrize("seen", [True, False])
def test_됐다는데_세션_번호가_없으면_이름으로_찾고_없으면_알린다(conn, road, told, seen):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    road.book[ask(r)] = ("done", {"rc": 0, "out": "?", "id8": "", "via": "이름"})
    if seen:
        there(far_row(A, name=slot(r)))
    settle(conn)
    if seen:
        assert bound(conn, iid)[0] == (A[:8], "w1", "launch") and told == [] and A[:8] in tracker.owned_bg_ids(conn)
        return
    assert rows(conn)[-1]["state"] == "uncertain" and told == []
    ago(conn, r["id"], 601)
    settle(conn)
    assert rows(conn)[-1]["state"] == "failed" and len(told) == 1 and any("모른다" in x for x in logs(conn, iid))


def test_답하지_않는_PC_에는_한_차례에_한_번만_묻는다(conn, road, monkeypatch):
    there()
    road.say = lambda name, args: None
    for _ in range(3):
        press(conn, old(conn, new(conn)))
    asked, real = [], errand.ask_what

    def mute(pc, id):
        asked.append(id)
        raise errand.Unsure("what", 10, "답이 없다")
    monkeypatch.setattr(errand, "ask_what", mute)
    settle(conn)
    assert len(asked) == 1 and {r["state"] for r in rows(conn)} == {"uncertain"}
    monkeypatch.setattr(errand, "ask_what", real)
    settle(conn)
    assert len(road.asked) == 3 and {r["state"] for r in rows(conn)} == {"failed"}


def test_먼저_선_띄우기가_돌고_있으면_뒤엣것이_물러난다(conn, road, local, monkeypatch):
    """가드를 함께 지난 두 프로세스. 먼저 선 것은 뒤엣것 때문에 안 물러난다."""
    there()
    iid = old(conn, new(conn))
    sql = "INSERT INTO work(executor_id,kind,payload,state,lease_until,issue_id,created,updated) VALUES('local','launch',?,'started',?,?,?,?)"
    val = json.dumps({"pc": "w1", "ask": "a" * 32})
    real = work._Ledger.begin

    def begin(self, *a, **k):
        conn.execute(sql, (val, work._now(30), iid, work._now(), work._now()))
        conn.commit()
        real(self, *a, **k)
    monkeypatch.setattr(work._Ledger, "begin", begin)
    assert launchgate.held_why(auto(conn, iid)) == "같은 이슈를 먼저 띄우는 일이 있다 — 기다린다"
    assert road.did == [] and local == []
    conn.execute("DELETE FROM work")
    conn.commit()

    def after(self, *a, **k):
        real(self, *a, **k)
        conn.execute(sql, (val, work._now(30), iid, work._now(), work._now()))
        conn.commit()
    monkeypatch.setattr(work._Ledger, "begin", after)
    assert auto(conn, iid).startswith("launched") and road.names() == ["launch"]


def test_프리플라이트_사이에_뜬_것이_있으면_자동_발사가_물러난다(conn, road, monkeypatch):
    there()
    iid = old(conn, new(conn))
    monkeypatch.setattr(issues.preflight, "check_body", lambda body: (
        tracker.add_session(conn, iid, "t", claude_sid=B, bg_id=B[:8], pc="w1"), there(far_row(B, status="busy")), ([], ""))[-1])
    line = auto(conn, iid)
    assert not line.startswith("launched") and B[:8] in line and road.did == []


# ── 등록에서 지운 PC ───────────────────────────────────────────────────────

GONE = "w1 은 세션을 받는 PC 로 등록돼 있지 않다 — 이 이슈는 사람이 띄워야 뜬다"


@pytest.mark.parametrize("mirrored", ["묵은 산 세션", "묵었다", "없다"])
def test_지운_PC_에서_돈_이슈는_사람만_띄운다(conn, road, local, told, monkeypatch, mirrored):
    iid = old(conn, new(conn))
    signed(conn, "w1")
    there(*([far_row(C, status="busy")] if mirrored == "묵은 산 세션" else []), age=700)
    if mirrored == "없다":
        alone(monkeypatch)
    road.tell(up=False)
    with hand():
        assert press(conn, iid).kind != "ok"                    # 등록된 PC 면 돌아오기를 기다린다
    pcs.delete(conn, "w1")
    assert launchgate.block(conn, tracker.get(conn, iid), by="date") == GONE
    assert launchgate.held_why(auto(conn, iid)) == GONE
    assert sessguard.check_start(conn, iid, there=None).reason == GONE
    assert press(conn, iid).kind != "ok" and local == [] and told == []         # 세션이 부른 것은 사람이 아니다
    with hand():
        assert press(conn, iid).kind == "ok" and len(local) == 1
    assert bound(conn, iid)[0] == (B[:8], "", "launch") and road.did == []
    assert "산 목록에 보일 때까지" in launchgate.block(conn, tracker.get(conn, iid), by="own")
    conn.execute("UPDATE work SET updated=?", (work._now(-16),))
    conn.commit()
    assert launchgate.block(conn, tracker.get(conn, iid), by="date") is None    # 이제 마지막 회차는 여기 것이다
    assert auto(conn, iid).startswith("launched")


def test_지운_PC_의_이슈를_사람이_다른_PC_로_보낸다(conn, wd, local, monkeypatch):  # noqa: F811
    two = Asked(wd, "w2")
    two.say = lambda name, args: ("done", OUT)
    try:
        signed(conn, "w2")
        iid = old(conn, new(conn))
        p = Pc("w2")
        folder = [dict(r)["local_path"] for r in _paths()]
        data = json.dumps({"rows": [], "boot": "b1", "repos": folder, "trust": folder}).encode()
        p.sink.take({"feed": "live", "len": len(data)}, data)
        assert press(conn, iid, pc="w2").kind != "ok"
        with hand():
            assert press(conn, iid, pc="w2").kind == "ok"
        assert bound(conn, iid)[0] == (A[:8], "w2", "launch") and local == []
    finally:
        two.shut()


def test_지운_PC_에_떴는지_모르는_것이_있으면_정산이_먼저다(conn, road, local, told):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    road.tell(up=False)
    with hand():
        assert press(conn, iid).kind == "taken" and press(conn, iid, pc="").kind == "taken"
        ago(conn, r["id"], 601)
        settle(conn)
        assert len(told) == 1 and press(conn, iid).kind == "ok" and len(local) == 1


def test_지운_PC_라도_아직_닿으면_그_PC_의_산_세션을_본다(conn, road, local):
    iid = old(conn, new(conn))
    there(far_row(C, status="busy"))
    with hand():
        assert press(conn, iid).kind == "taken" and local == []


def test_여기서_도는_세션이_있으면_사람도_둘째를_못_띄운다(conn, road, local, here):  # noqa: F811
    iid = old(conn, new(conn, B))
    there(age=700)
    here(B)
    with hand():
        assert press(conn, iid).kind == "taken" and local == []


def test_지운_PC_의_회차_뒤에_손으로_붙인_세션은_저절로_띄우는_길을_안_연다(conn, road, local):
    """붙인 세션은 가드를 안 지났다 — 지운 PC 의 세션이 끝난 것을 아무도 못 봤다."""
    iid = old(conn, new(conn))
    there(age=700)
    pcs.delete(conn, "w1")
    tracker.attach_session(conn, iid, B[:8], {"sid": B, "name": "x", "started": ""})
    assert launchgate.block(conn, tracker.get(conn, iid), by="own") == GONE
    with hand():
        assert press(conn, iid).kind == "ok"
    assert "산 목록에 보일 때까지" in launchgate.block(conn, tracker.get(conn, iid), by="own")
    conn.execute("UPDATE work SET updated=?", (work._now(-16),))
    conn.commit()
    assert launchgate.block(conn, tracker.get(conn, iid), by="own") is None


def test_다른_PC_때문에_더_읽는_것은_부탁을_보낸_관제소뿐이다(conn, wd, monkeypatch):  # noqa: F811
    iid = new(conn, B)
    sessguard.has_far()
    monkeypatch.setattr(tracker, "errands_open", lambda *a: pytest.fail("일을 읽었다"))
    assert sessguard.check_start(conn, iid).ok and launchgate.block(conn, tracker.get(conn, iid), by="own") is None


def test_띄우기_앞에_첨부를_놓고_curl_대신_그_자리를_적는다(road, conn):
    there()
    iid = tracker.create(conn, "일", size="M")
    fid = issue_file.save(conn, iid, "a.log", b"log")
    say = road.say
    road.say = lambda name, args: ("done", {"done": True, "at": 3, "file": f"/w/files/{args['path']}"}) if name == "put" else say(name, args)
    prompt = "머리" + issue_file_view.prompt_block(iid, tracker.files_for(conn, iid)) + "{wd_bin}/x"
    assert RUN(prompt, f"i{iid}x1", cwd="/w", pc="w1", issue_id=iid)[1] == 0
    sent = dict(road.did)["launch"]["prompt"]
    assert road.names() == ["put", "launch"] and f"/w/files/{iid}/{fid}" in sent and "{wd_curl}" not in sent and "{wd_bin}/x" in sent


def test_첨부를_못_놓으면_안_띄운다(road, conn):
    there()
    iid = tracker.create(conn, "일", size="M")
    issue_file.save(conn, iid, "큰.bin", b"log")
    road.say = lambda name, args: ("refused", {"code": "away", "reason": "닿지 않는다"})
    prompt = issue_file_view.prompt_block(iid, tracker.files_for(conn, iid))
    res = RUN(prompt, f"i{iid}x1", cwd="/w", pc="w1", issue_id=iid)
    assert isinstance(res, dispatch.PutOff) and res[1] == 2 and "큰.bin" in res[2] and road.names() == ["put"]


@pytest.mark.parametrize("ok,refused", [(True, True), (False, False)])
def test_첨부를_놓는_사이_같은_이슈를_띄운_일이_있으면_안_띄운다(road, conn, local, monkeypatch, ok, refused):
    """놓는 동안에는 띄우는 중이라는 기록이 없어 다른 프로세스의 가드가 지나간다."""
    there()
    iid = tracker.create(conn, "일", size="M")
    issue_file.save(conn, iid, "a.log", b"log")
    if not ok:
        monkeypatch.setattr(dispatch, "_launch_now", lambda *a, **k: ("여기", 1, "못 띄웠다"))      # 안 뜬 것은 안 센다
    say = road.say

    def meanwhile(name, args):
        if name != "put":
            return say(name, args)
        RUN("사람이 누른 발사", f"i{iid}x2", cwd="/w", issue_id=iid)
        return "done", {"done": True, "at": 3, "file": f"/w/files/{args['path']}"}
    road.say = meanwhile
    res = RUN(issue_file_view.prompt_block(iid, tracker.files_for(conn, iid)), f"i{iid}x1", cwd="/w", pc="w1", issue_id=iid)
    assert (road.names() == ["put"], isinstance(res, dispatch.PutOff), res[1] == 2) == (refused, refused, refused)


def _behind(c, iid):
    return [x for x in logs(c, iid) if x.startswith("[기준 브랜치]")]


def test_띄우기_직전에_그_PC_의_기준_브랜치를_맞춘다(road, conn, local, tmp_path):
    there()
    iid = tracker.create(conn, "일", size="M")
    issue_file.save(conn, iid, "a.log", b"log")
    say = road.say
    road.say = lambda name, args: say(name, args) if name != "put" else ("done", {"done": True, "at": 3, "file": f"/w/{args['path']}"})
    tree = tmp_path / "aa" / ".claude" / "worktrees" / "x"
    assert RUN(issue_file_view.prompt_block(iid, tracker.files_for(conn, iid)), 1, cwd=str(tree), pc="w1", issue_id=iid)[1] == 0
    assert road.names() == ["put", "launch"] and road.led == [("aa", "w1", 1)] and _behind(conn, iid) == []
    road.led.clear()
    for at, pc in (("aa-fork", "w1"), ("aa", "")):
        got = RUN("해라", 2, cwd=str(tmp_path / at), pc=pc, issue_id=new(conn))
        assert got[1] == 0, got
    assert road.led == [], "저장소가 아닌 자리와 이 PC 의 발사는 묻지 않는다"


def test_다른_PC_에_띄우기_직전에만_함께_쓰는_저장소를_맞춘다(road, conn, local, monkeypatch, tmp_path):
    there()
    asked, why = [], [""]
    monkeypatch.setattr(gather, "share", lambda pc, *, sec: asked.append((pc, sec, len(road.led), len(road.did))) or why[0])
    iid = new(conn)
    assert RUN("해라", 1, cwd=str(tmp_path / "aa"), pc="w1", issue_id=iid)[1] == 0
    assert asked == [("w1", dispatch.SHARE_SEC, 1, 0)] and dispatch.SHARE_SEC < dispatch.LEAD_SEC and _behind(conn, iid) == []
    why[0] = "claude-home: 안 닿는다"                       # 못 맞춰도 띄우고 한 줄 적는다
    iid = new(conn)
    assert RUN("해라", 2, cwd=str(tmp_path / "aa-fork"), pc="w1", issue_id=iid)[1] == 0
    line, = _behind(conn, iid)
    assert line.endswith("claude-home: 안 닿는다") and len(asked) == 2
    assert RUN("해라", 3, cwd=str(tmp_path / "aa"), issue_id=new(conn))[1] == 0
    assert len(asked) == 2, "이 PC 의 발사는 묻지 않는다"


@pytest.mark.parametrize("e", [farside.Away("열쇠 줄이 창구를 막는다"), farside.Failed("자리가 없다", "busy"), farside.Failed("판이 다르다", "version"),
                               farside.Failed("곧 다시 잇는다", "closing"), OSError(28, "자리가 없다")])
def test_기준_브랜치를_지금_못_맞추면_안_띄우고_까닭을_세운다(road, conn, monkeypatch, tmp_path, e):
    def lead(key, pc, sec):
        raise e
    monkeypatch.setattr(gather, "lead", lead)
    there()
    iid = new(conn)
    res = RUN("해라", 1, cwd=str(tmp_path / "aa"), pc="w1", issue_id=iid)
    assert isinstance(res, dispatch.PutOff) and res[1] == 2 and road.did == [] and rows(conn) == [] and _behind(conn, iid) == []
    assert getattr(e, "why", "자리가 없다") in res.why and res.why.endswith("기다린다")


@pytest.mark.parametrize("how", ["까닭", "failed", "gone", "모른다"])
def test_기준_브랜치가_못_따라가도_띄우고_한_줄_적는다(road, conn, monkeypatch, tmp_path, how):
    def lead(key, pc, sec):
        if how == "failed":
            raise farside.Failed("손댄 것이 있다")
        if how == "gone":
            raise farside.Gone("손댄 것이 있다")
        return "손댄 것이 있다"
    monkeypatch.setattr(gather, "lead", lead)
    there()
    iid = new(conn)
    if how == "모른다":
        road.say = lambda name, args: None
        with pytest.raises(errand.Unsure):
            RUN("해라", 1, cwd=str(tmp_path / "aa"), pc="w1", issue_id=iid)
    else:
        assert RUN("해라", 1, cwd=str(tmp_path / "aa"), pc="w1", issue_id=iid)[1] == 0
    line, = _behind(conn, iid)
    assert "w1" in line and "손댄 것이 있다" in line


def test_첨부를_놓는_사이_선_띄우기는_글이_그대로여도_본다(conn, road, local, monkeypatch):  # noqa: F811
    """두 PC 의 홈 경로가 같으면 `far_prompt` 뒤에도 글이 같다(이슈 #20676)."""
    import issue_file
    signed(conn, "w1")
    there()
    iid = new(conn)

    def put(pc, prompt):
        conn.execute("INSERT INTO work (executor_id, kind, state, issue_id, payload, created, updated) VALUES ('local','launch','done',?,?,?,?)",
                     (iid, "{}", tracker._now(), tracker._now()))
        conn.commit()
        return prompt
    monkeypatch.setattr(issue_file, "far_prompt", put)
    _name, rc, out = RUN("해라", 7, cwd="/w", pc="w1", issue_id=iid)
    assert rc == 2 and "첨부를 놓는 사이" in out and road.did == [], out


def test_띄웠다고_답할_때는_그_세션이_산_목록에_있다(conn, road, monkeypatch):
    """화면이 곧바로 물은 목록은 8초를 간다 — 거울에 서기 전에 답하면 그동안 거기 보낸 글이 「이 이슈의 세션이 아니다」로 거절된다."""
    there()
    monkeypatch.setattr(dispatch, "SHOW_SEC", 20)
    was, asked = sessguard._mirrored, []

    def look(*a, **k):
        asked.append(1)
        if len(asked) == 3:                 # 거울은 조금 뒤에 안다
            there(far_row(A))
        return was(*a, **k)
    monkeypatch.setattr(sessguard, "_mirrored", look)
    assert dispatch.until_seen("w1", A[:8]) == A
    assert len(asked) == 3
    monkeypatch.setattr(dispatch, "SHOW_SEC", 0.1)
    assert dispatch.until_seen("w1", B[:8]) == dispatch.until_seen("w1", "") == ""      # 끝내 안 서도 띄운 것은 띄운 것이다


# ── 답이 온 뒤, 회차를 적기 전 ─────────────────────────────────────────────

JUST = "w1 에 방금 띄웠다 — 이 이슈의 회차로 적을 때까지 기다린다"


@pytest.mark.parametrize("how", ["사람", "자동"])
def test_회차를_적기_전에는_거울에_보여도_또_띄우지_않는다(conn, road, local, monkeypatch, how):
    """거울이 먼저 알아도 이슈의 세션이 아니라 가드가 산 세션으로 못 센다."""
    there()
    iid = old(conn, new(conn))
    real, seen = tracker.add_session, []

    def add(c, i, *a, **k):
        if seen:
            return real(c, i, *a, **k)
        seen.append(None)
        there(far_row(A))
        other = tracker.connect()           # 다른 프로세스의 눈
        try:
            seen[0] = ((sessguard.check_start(other, i, there=None).reason, launchgate.block(other, tracker.get(other, i), by="date"),
                         sessguard.check_start(other, i, there=None, pick="").ok, auto(other, i), RUN("둘째", 9, pc="w1", issue_id=i)[1:]))
        finally:
            other.close()
        return real(c, i, *a, **k)
    monkeypatch.setattr(tracker, "add_session", add)
    assert press(conn, iid).kind == "ok" if how == "사람" else auto(conn, iid).startswith("launched")
    (why, held, ok, line, (rc, out)), = seen
    assert why == JUST and held and not ok and not line.startswith("launched") and rc == 2 and "먼저 띄우는" in out
    assert road.names() == ["launch"] and local == []
    assert sessguard.check_start(conn, iid, there=None).live            # 적은 뒤에는 산 세션으로 센다


@pytest.mark.parametrize("how", ["사람", "자동"])
def test_거울을_기다리다_죽어도_회차는_남는다(conn, road, monkeypatch, how):
    there()
    iid, at = old(conn, new(conn)), []

    def die(pc, bg):
        at.append((pc, bg, bound(conn, iid)[0]))
        raise KeyboardInterrupt
    monkeypatch.setattr(dispatch, "until_seen", die)
    with pytest.raises(KeyboardInterrupt):
        press(conn, iid) if how == "사람" else auto(conn, iid)
    assert at == [("w1", A[:8], (A[:8], "w1", "launch"))]


def test_거울을_기다린_뒤_회차의_세션_번호가_찬다(conn, road, monkeypatch):
    there()
    iid = old(conn, new(conn))
    monkeypatch.setattr(dispatch, "until_seen", lambda pc, bg: A)
    assert press(conn, iid).kind == "ok"
    assert [s["claude_sid"] for s in tracker.sessions_for(conn, iid) if s["bg_id"] == A[:8]] == [A]


def orphan(c, iid):
    """답은 왔는데 회차를 적기 전에 죽은 띄우기 → 그 행."""
    assert RUN("해라", f"i{iid}x1", display="이름", pc="w1", issue_id=iid, tie={"ctx_max": 60, "state": "open"})[1] == 0
    return rows(c)[-1]


@pytest.mark.parametrize("shut", [False, True])
def test_회차를_적기_전에_죽은_띄우기는_정산이_회차로_세운다(conn, road, told, shut):
    there()
    iid = new(conn)
    r = orphan(conn, iid)
    there(far_row(A))
    ago(conn, r["id"], 50)                  # 산 목록을 기다리는 15초는 지났다. 부른 쪽이 아직 적고 있을 수 있다
    settle(conn)
    assert bound(conn, iid) == [] and sessguard.check_start(conn, iid, there=None).reason == JUST
    ago(conn, r["id"], 4000)
    assert sessguard.check_start(conn, iid, there=None).reason == JUST
    if shut:                                # 세션 번호를 이미 아니 그 PC 에 물을 것이 없다
        road.tell(up=False)
        there(far_row(A), age=9999)
    settle(conn)
    assert bound(conn, iid) == [(A[:8], "w1", "launch")] and road.asked == [] and told == []
    got = rows(conn)[-1]
    assert got["state"] == "done" and json.loads(got["result"])["id8"] == A[:8]
    settle(conn)
    assert len(bound(conn, iid)) == 1
    if not shut:
        there()
        ago(conn, r["id"], 60)
        assert sessguard.check_start(conn, iid, there=None).ok              # 끝난 뒤에는 다시 띄울 수 있다


def test_인박스_글에서_띄우다_죽은_것도_회차로_세운다(conn, road, told):
    """인박스는 띄우기가 된 뒤에 조각을 이슈로 올린다. 그 앞에 죽었어도 산 세션을 잃지 않는다."""
    there()
    iid = new(conn)
    r = orphan(conn, iid)
    conn.execute("UPDATE issue SET kind='idea' WHERE id=?", (iid,))
    conn.commit()
    there(far_row(A))
    ago(conn, r["id"], 4000)
    settle(conn)
    assert bound(conn, iid) == [(A[:8], "w1", "launch")]


def test_번호_없이_떴다는_띄우기는_이름으로_찾고_없으면_알린다(conn, road, told):
    there()
    iid = new(conn)
    road.say = lambda name, args: ("done", {**OUT, "id8": "", "out": "떴다"})
    r = orphan(conn, iid)
    road.book[json.loads(r["payload"])["ask"]] = ("done", {**OUT, "id8": "", "out": "떴다"})
    ago(conn, r["id"], 4000)
    settle(conn)
    assert not sessguard.check_start(conn, iid, there=None).ok and told == []
    ago(conn, r["id"], 4000)
    settle(conn)
    assert len(told) == 1 and sessguard.check_start(conn, iid, there=None).ok


def test_이슈의_회차가_안_되는_띄우기는_이슈를_안_막는다(conn, road, local, monkeypatch):
    """이슈 없는 것, 한 번짜리, 머지 수리와 조정자(다리를 안 지난다). 다리를 지난 것만 회차를 끝까지 기다린다. 이 PC 의 것은
    회차가 설 때까지 1분만 본다."""
    there()
    iid = new(conn)
    assert RUN("해라", 7, pc="w1")[1] == 0                                   # 이슈가 없다
    assert RUN("해라", 7, issue_id=iid)[1] == 0 and len(local) == 1          # 머지 수리 — 이 PC 에서 뜨고 `tie` 가 없다
    assert RUN("해라", 7, issue_id=iid, once=True)[1] == 0
    assert [json.loads(r["payload"]).get("ask") is None for r in rows(conn)] == [False, True]
    assert "회차로 적을 때까지" in sessguard.check_start(conn, iid, there=None).reason
    for r in rows(conn):
        ago(conn, r["id"], sessguard.LAUNCHED_SEC + 1)
    assert sessguard.check_start(conn, iid, there=None).ok
    for r in rows(conn):
        ago(conn, r["id"], 4000)
    settle(conn)
    assert road.asked == [] and bound(conn, iid) == [] and all(r["state"] == "done" for r in rows(conn))


def test_지운_이슈의_띄우기는_정산이_되풀이하지_않는다(conn, road):
    there()
    iid = new(conn)
    r = orphan(conn, iid)
    assert tracker.delete(conn, iid)
    conn.commit()
    ago(conn, r["id"], 4000)
    assert settle(conn) == [] and rows(conn)[-1]["state"] == "done"


@pytest.mark.parametrize("how", ["사람", "자동", "대화"])
def test_회차를_늦게_적어도_정산이_세운_것과_한_줄이다(conn, road, monkeypatch, how):
    """답을 받고 적기까지 60초를 넘겨 정산이 먼저 세웠다."""
    import plainchat
    there()
    iid, real, first = old(conn, new(conn)), tracker.add_session, []

    def add(c, i, *a, **k):
        if not first:
            first.append(None)
            ago(conn, rows(conn)[-1]["id"], 4000)
            settle(conn)
            assert [b for b in bound(conn, iid) if b[2] == "launch"][0] == (A[:8], "w1", "launch")
        return real(c, i, *a, **k)
    if how == "대화":
        orphan(conn, iid)
    monkeypatch.setattr(tracker, "add_session", add)
    if how == "사람":
        assert press(conn, iid).kind == "ok"
    elif how == "자동":
        assert auto(conn, iid).startswith("launched")
    else:
        got = plainchat._record(conn, tracker.get(conn, iid), A[:8], {"model": "opus", "effort": "high", "ctx_max": 70, "skip_perms": 0, "perm_mode": "",
                                                                    "notify": 0})
        assert got.kind == "ok"
    assert first and [b for b in bound(conn, iid) if b[0] == A[:8]] == [(A[:8], "w1", "launch")]
    assert conn.execute("SELECT COUNT(*) FROM session_event WHERE issue_id=? AND bg_id=? AND kind IN ('launch','auto_launch')", (iid, A[:8])).fetchone()[0] == 1


@pytest.mark.parametrize("how", ["사람", "자동"])
def test_다리를_안_지난_띄우기는_번호가_같아도_늘_한_줄을_더한다(conn, local, how):
    """물러나는 것은 정산이 볼 수 있는 띄우기뿐이다. 다른 PC 가 없는 관제소의 질의는 전과 같다."""
    iid, said = new(conn), []
    conn.set_trace_callback(said.append)
    for _ in range(2):
        assert press(conn, iid).kind == "ok" if how == "사람" else auto(conn, iid).startswith("launched")
        ago(conn, rows(conn)[-1]["id"], 4000)          # 방금 띄운 것이면 산 목록에 보일 때까지 기다린다(이슈 #20910)
    conn.set_trace_callback(None)
    got = bound(conn, iid)
    assert len(got) == 2 and got[0] == got[1] and got[0][1:] == ("", "launch")
    puts = [q for q in said if q.startswith("INSERT INTO issue_session(")]
    assert len(puts) == 2 and not any("NOT EXISTS" in q for q in puts)


@pytest.mark.parametrize("how", ["사람", "자동"])
def test_자기_다리로_띄운_회차도_어느_쪽이_먼저_적든_한_줄이다(conn, loop, local, monkeypatch, how):
    iid, real, first = new(conn), tracker.add_session, []

    def add(c, i, *a, **k):
        if not first:
            first.append(None)
            ago(conn, rows(conn)[-1]["id"], 4000)
            settle(conn)
            assert len(bound(conn, iid)) == 1
        return real(c, i, *a, **k)
    monkeypatch.setattr(tracker, "add_session", add)
    assert press(conn, iid).kind == "ok" if how == "사람" else auto(conn, iid).startswith("launched")
    assert first and bound(conn, iid) == [(A[:8], "", "launch")] and local == []


@pytest.mark.parametrize("how", ["사람", "자동"])
def test_띄운_쪽이_먼저_적었으면_정산이_물러난다(conn, road, how):
    there()
    iid = old(conn, new(conn))
    assert press(conn, iid).kind == "ok" if how == "사람" else auto(conn, iid).startswith("launched")
    was = bound(conn, iid)
    r = rows(conn)[-1]
    issues.bind_settled(conn, {**r, "payload": json.loads(r["payload"])}, {**json.loads(r["result"]), "pc": "w1"})
    assert bound(conn, iid) == was and [b[0] for b in was].count(A[:8]) == 1


@pytest.mark.parametrize("answer,why", [(None, ""), (("failed", {"code": "error", "reason": "폴더가 없다"}), "(폴더가 없다)")])
def test_안_떴다고_확인되면_이슈에_한_번_적는다(conn, road, told, answer, why):
    iid = old(conn, new(conn))
    there()
    r = cut(conn, road, iid)
    issues._log_launch_fail(conn, iid, "w1: 끊겼다", maybe=True, unsure=True)      # 폼이 적는 줄
    if answer:
        road.book[json.loads(r["payload"])["ask"]] = answer
    settle(conn)
    settle(conn)
    assert [t for t in logs(conn, iid) if t.startswith(issues.LAUNCH_NOT_HEAD)] == [f"{issues.LAUNCH_NOT_HEAD} w1 에 물어보니 띄우지 않았다{why} — 다시 띄우면 된다"]
