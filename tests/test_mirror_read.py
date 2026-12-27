"""읽는 자리가 거울을 본다(이슈 #20676 판 3) — 등록부·산 목록·기록·잡·표식을 읽는 목이 다른 PC 의 세션까지 낸다.

`w1`·`w2` 는 다른 PC, `loopback` 은 이 PC 자신의 거울이다. 거울은 진짜 `mirror.Sink` 로 짓는다."""
import datetime as dt
import json
import os
import sqlite3
import time

import pytest

import bgtasks
import claude_run
import codeinbox
import dispatch
import helpers
import launchgate
import mirror
import pcs
import peersock
import sessguard
import sessionchat
import sessionctl
import sessionwake
import tracker
import transcript
import wdhome
from helpers import write_session

AGENTS, STOP, RESUME = helpers._REAL_AGENTS, dispatch.stop_session, dispatch.resume_claude
A = "aaaaaaaa-1111-4222-8333-944455556666"
B = "bbbbbbbb-1111-4222-8333-944455556666"
C = "cccccccc-1111-4222-8333-944455556666"
CELLS = ["sid", "bg", "pid", "proc_start", "status", "status_at", "started_at", "waiting_for", "sock", "cwd", "kind", "spare", "name"]


class Pc:
    """한 PC 의 거울."""

    def __init__(self, name):
        self.name, self.said = name, []
        self.sink = mirror.Sink(name, self.said.append)

    def live(self, *rows, age=0):
        data = json.dumps({"rows": list(rows), "boot": "b1"}).encode()
        self.sink.take({"feed": "live", "len": len(data)}, data)
        if age:
            self.age(age)
        return self

    def age(self, sec):
        t = time.time() - sec
        os.utime(self.path("live.json"), (t, t))

    def put(self, f, text):
        data = text.encode()
        self.sink.take({"feed": "put", "f": f, "at": 0, "size": len(data), "mtime": 1_700_000_000_000_000_000, "len": len(data)}, data)
        assert os.path.getsize(self.path(*f.split("/"))) == len(data), self.said
        return self.path(*f.split("/"))

    def record(self, sid, text="{}\n", proj="-home-x"):
        return self.put(f"projects/{proj}/{sid}.jsonl", text)

    def path(self, *parts):
        return os.path.join(mirror.root(), self.name, *parts)

    def smash(self):
        """`live.json` 이 깨진 채 새로 뜬 프로세스."""
        with open(self.path("live.json"), "w", encoding="utf-8") as f:
            f.write('{"rows": [')
        mirror._live.clear()


def far_row(sid, **more):
    return {"sid": sid, "bg": sid[:8], "pid": 4242, "proc_start": "77", "status": "idle", "status_at": 5, "started_at": 3, "waiting_for": "",
            "sock": "/tmp/far.sock", "cwd": "/w/x", "kind": "bg", "spare": False, "name": "멀리", "sock_ok": True, "tempo": "",
            "job_state": "working", **more}


@pytest.fixture
def wd(tmp_path, monkeypatch):
    d = tmp_path / "wd"
    d.mkdir()
    monkeypatch.setenv(wdhome.ENV, str(d))
    for memo in (mirror._live, mirror._index, sessguard._JOBS, sessguard._TOLD, tracker.PC_WRITTEN):
        memo.clear()
    return d


@pytest.fixture
def here(monkeypatch):
    """이 PC 의 산 세션을 더하는 함수."""
    alive = {}
    monkeypatch.setattr(sessguard, "proc_start", alive.get)

    def add(sid, pid=11, **kw):
        alive[pid] = "100"
        return write_session(sessguard.root(), sid, pid=pid, **kw)
    add.alive = alive
    return add


@pytest.fixture
def local_record(tmp_path):
    def write(sid, text="{}\n", proj="-home-here"):
        p = tmp_path / "projects" / proj / f"{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        transcript._NAMES_MEMO.clear()
        return str(p)
    return write


@pytest.fixture
def agents(monkeypatch):
    """`dispatch.agents` 를 되돌리고 이 PC 의 `claude agents` 답을 정한다."""
    monkeypatch.setattr(dispatch, "agents", AGENTS)
    mine = []
    monkeypatch.setattr(dispatch, "_claude_agents", lambda: [dict(r) for r in mine])
    return mine


def signed(conn, *names):
    """관제소에 등록한 PC 들 — 등록에 없는 PC 는 돌아오기를 기다리지 않는다(`sessguard._kept`)."""
    for name in names:
        if pcs.get(conn, name) is None:
            pcs.add(conn, {"name": name, "ssh": "me@h", "slots": 1, "jobs": "session", "session_slots": 1, "on_mode": "always", "rank": 1,
                           "only_on_power": 0, "only_on_net": "", "wd_dir": ""}, 1_800_000_000.0)


def issue(conn, sid="", pc="", title="일", **kw):
    signed(conn, "w1", "w2")
    iid = tracker.create(conn, title, size="M")
    if sid:
        tracker.add_session(conn, iid, "t", claude_sid=sid, bg_id=sid[:8], pc=pc, **kw)
    return iid


def bound_agent(sid, **more):
    return {"id": sid[:8], "sid": sid, "name": "", "kind": claude_run.BG_KIND, "cwd": "", "state": "working", "status": "", "pid": "9",
            "startedAt": "", **more}


def test_시험은_운영의_거울을_안_본다(tmp_path, monkeypatch):
    assert mirror.root() == str(tmp_path / "no-mirror")
    monkeypatch.setenv(wdhome.ENV, str(tmp_path / "wd"))
    assert mirror.root() == str(tmp_path / "wd" / "mirror")
    monkeypatch.delenv(wdhome.ENV)
    monkeypatch.setenv("HOME", str(tmp_path / "h"))
    assert mirror.root() == str(tmp_path / "h" / ".watchdog" / "mirror")
    monkeypatch.setenv(mirror.ROOT_ENV, str(tmp_path / "m"))          # 사본 콘솔이 돌리는 자리(이슈 #20721)
    assert mirror.root() == str(tmp_path / "m")


# ── 거울이 없을 때 ─────────────────────────────────────────────────────────

def test_거울이_없으면_답이_그대로이고_stat_둘로_끝난다(wd, here, local_record, agents, conn, monkeypatch):
    here(A, sock="/tmp/a.sock", cwd="/w", name="가")
    rec = local_record(A)
    agents.append(bound_agent(A))
    iid = issue(conn, A)
    touched = []
    for name in ("stat", "lstat", "scandir", "listdir", "open"):
        def spy(p, *a, _real=getattr(os, name), _n=name, **kw):
            if isinstance(p, str) and p.startswith(mirror.root()):
                touched.append(_n)
            return _real(p, *a, **kw)
        monkeypatch.setattr(os, name, spy)

    def one(fn, want):
        touched.clear()
        assert fn() == want
        assert touched in ([], ["stat"], ["stat"] * 2), touched

    assert not sessguard.has_far()              # 세션 행에 다른 PC 가 적혀 있나는 프로세스에 한 번 묻는다
    monkeypatch.setattr(tracker, "any_far_session", lambda: pytest.fail("다시 물었다"))
    row = dict(zip(CELLS, [A, "aaaaaaaa", 11, "100", "idle", 0, 0, "", "/tmp/a.sock", "/w", "bg", False, "가"]))
    one(sessguard.registry_rows, [row])
    assert list(sessguard.registry_rows()[0]) == CELLS
    one(dispatch.agents, [bound_agent(A)])
    one(lambda: transcript.path_for(A), rec)
    one(lambda: transcript.path_for(B), None)
    one(lambda: transcript.sid_names(0), {A})
    one(lambda: transcript.look_fresh(sid=B), "")
    one(lambda: claude_run.job_path("bbbbbbbb", "state.json"), os.path.join(claude_run.jobs_dir(), "bbbbbbbb", "state.json"))
    one(lambda: sessionctl.marker(A), None)
    one(lambda: sessionctl.has_gate(A), False)
    one(lambda: sessionchat.statusline_of(B), None)
    one(lambda: sessionchat._statusline_mtime(B), None)
    one(codeinbox.where_all, {})
    one(lambda: bgtasks._has_tmp(B), False)
    one(lambda: peersock.lookup(B), None)
    one(lambda: sessguard.live_bound(conn, iid, sessguard._claude_rows()),
        [{"bg": "aaaaaaaa", "sid": A, "status": "idle", "busy": False, "cwd": "/w", "sock": "/tmp/a.sock", "kind": "bg"}])
    one(lambda: sessguard.check_start(conn, iid, "aaaaaaaa").ok, True)
    one(lambda: sessguard.check_start(conn, iid).ok, False)
    ended = issue(conn, B)
    one(lambda: sessguard.check_start(conn, ended).ok, True)
    one(lambda: launchgate.block(conn, tracker.get(conn, ended), by="own"), None)
    one(lambda: sessguard.elsewhere(B), "")
    assert os.listdir(wd) == []


# ── 등록부와 산 목록 ───────────────────────────────────────────────────────

def test_다른_PC_의_행은_뒤에_서고_이_PC_의_것으로_안_읽힌다(wd, here):
    here(A)
    Pc("w1").live(far_row(B))
    mine, far = sessguard.registry_rows()
    assert list(mine) == CELLS and mine["sid"] == A
    assert far == {**dict.fromkeys(CELLS, ""), "sid": B, "bg": B[:8], "pid": 0, "status": "idle", "status_at": 5, "started_at": 3,
                   "cwd": "/w/x", "kind": "bg", "spare": False, "name": "멀리", "sock": "w1!/tmp/far.sock", "pc": "w1",
                   "lost": False, "sock_ok": True, "proc": {"pid": 4242, "start": "77"}}
    # 앞을 받는 부름(시작 시각을 준 것)도 다른 PC 의 행을 뺀 적이 없다
    assert [r["sid"] for r in sessguard.registry_rows(read_start=lambda pid: "100")] == [A, B]


def test_꼴이_아닌_행은_빈_값으로_서거나_빠진다(wd):
    Pc("w1").live({"sid": B, "pid": "4242", "status": None, "status_at": True, "cwd": ["x"]}, {"pid": 3}, far_row(C, sock_ok="?"))
    rows = sessguard.registry_rows()
    assert [r["sid"] for r in rows] == [B, C]
    assert (rows[0]["bg"], rows[0]["status"], rows[0]["status_at"], rows[0]["cwd"]) == (B[:8], "", 0, "")
    assert rows[1]["sock_ok"] is None


def test_같은_번호는_이_PC_닿는_PC_모르는_PC_순으로_하나다(wd, here, agents):
    Pc("w1").live(far_row(A), far_row(B), far_row(C), age=60)
    Pc("w2").live(far_row(A), far_row(B))
    here(A)
    assert [(r["sid"], r.get("pc"), r.get("lost")) for r in sessguard.registry_rows()] == [
        (A, None, None), (B, "w2", False), (C, "w1", True)]
    agents.append(bound_agent(A))
    assert [(a["sid"], a.get("pc"), a.get("lost")) for a in dispatch.agents()] == [(A, None, None), (B, "w2", False), (C, "w1", True)]


def test_산_목록에는_잡_상태가_실리고_터미널과_예비는_빠진다(wd, agents):
    Pc("w1").live(far_row(A), far_row(B, kind="interactive"), far_row(C, spare=True, job_state=""))
    [a] = dispatch.agents()
    assert a == {"id": A[:8], "sid": A, "name": "멀리", "kind": claude_run.BG_KIND, "cwd": "/w/x", "state": "working", "status": "idle",
                 "pid": "w1:4242", "startedAt": "3", "pc": "w1", "lost": False}
    assert claude_run.finished([{**a, "state": "done"}]) == []


def test_거울_폴더를_못_훑으면_산_세션을_모른다(wd, agents, conn):
    iid = issue(conn, A)
    (wd / "mirror").write_text("폴더가 아니다")
    with pytest.raises(sessguard.RegistryError):
        sessguard.registry_rows()
    with pytest.raises(RuntimeError):
        dispatch.agents()
    with pytest.raises(peersock.RegistryError):
        peersock.lookup(A)
    v = sessguard.check_start(conn, iid)
    assert not v.ok and v.error


# ── 시작해도 되나 ──────────────────────────────────────────────────────────

def test_다른_PC_의_산_세션이_있으면_거절하고_정지를_안_보낸다(wd, conn):
    iid = issue(conn, A, pc="w1")
    tracker.bg_launch_add(conn, A[:8], via="test")
    Pc("w1").live(far_row(A))
    v = sessguard.check_start(conn, iid)
    assert not v.ok and "w1" in v.reason and v.live[0]["pc"] == "w1"
    stopped = []
    ok, why = sessguard.clear_for_launch(conn, iid, stop=lambda bg: stopped.append(bg) or (True, "stopped"))
    assert not ok and stopped == []


@pytest.mark.parametrize("seen", [True, False])
def test_모르는_PC_의_이슈만_거절한다(wd, conn, seen):
    """마지막 값에 그 세션이 있든(True) 끊기기 직전에 떠서 없든(False) 같다."""
    held, other, here_only = issue(conn, A, pc="w1"), issue(conn, B, pc="w2"), issue(conn, C)
    Pc("w1").live(*([far_row(A)] if seen else []), age=200)
    Pc("w2").live()
    stopped = []
    why = "w1 이 닿지 않는다(3분 전 값) — 그 PC 의 세션이 도는지 모른다"
    assert tuple(sessguard.check_start(conn, held))[:3] == (False, why, ())
    launch = lambda i: sessguard.clear_for_launch(conn, i, stop=lambda bg: stopped.append(bg) or (True, "stopped"))  # noqa: E731
    assert launch(held) == (False, why)
    assert sessguard.check_start(conn, here_only).ok and launch(here_only) == (True, "")
    ok, why = launch(other)         # w2 는 닿는다 — 끝난 세션의 이슈라 여기서 안 띄울 뿐이다
    assert not ok and why == sessguard.far_start_why("w2") and "w2 에서 그 세션을 잇고" in why
    assert stopped == []


def test_모르는_PC_에서_옮겨_와_여기서_도는_세션이면_산_세션으로_막는다(wd, here, conn):
    iid = issue(conn, A, pc="w1")
    Pc("w1").live(far_row(A), age=200)
    here(A)
    v = sessguard.check_start(conn, iid)
    assert not v.ok and [s["bg"] for s in v.live] == [A[:8]] and "pc" not in v.live[0]
    assert sessguard.check_start(conn, iid, A[:8]).ok


def test_등록부_행의_PC_가_세션_행과_다르면_도는_쪽을_믿는다(wd, conn):
    """세션 행은 w1 인데 지금 w2 에서 돈다 — w1 이 끊겨도 산 세션으로 막는다."""
    iid = issue(conn, A, pc="w1")
    Pc("w1").live(age=60)
    Pc("w2").live(far_row(A))
    assert [s["pc"] for s in sessguard.check_start(conn, iid).live] == ["w2"]


# ── 인계 잠금과 정지 확인 ──────────────────────────────────────────────────

def _lease(conn, old=A, new=B, pc=""):
    iid = issue(conn, old, pc=pc)
    tracker.add_session(conn, iid, "t2", claude_sid=new, bg_id=new[:8])
    for s in (old, new):
        tracker.bg_launch_add(conn, s[:8], via="test")
    sessguard.open_lease(conn, iid, "relay", old[:8], new[:8])
    t0 = dt.datetime.fromisoformat(tracker.leases_open(conn, iid)[0]["started"])
    return iid, lambda sec: (t0 + dt.timedelta(seconds=sec)).isoformat(timespec="seconds")


def _settle(conn, iid, now):
    stopped, told = [], []
    sessguard.resolve_leases(conn, iid=iid, now=now, stop=lambda bg: stopped.append(bg) or (True, "stopped"),
                             alert=lambda *a, **k: told.append((a, k)) or True)
    return stopped, told, len(tracker.leases_open(conn, iid))


@pytest.mark.parametrize("seen", [True, False])
def test_옛_세대의_PC_를_모르면_잠금을_그대로_둔다(wd, here, conn, seen):
    iid, plus = _lease(conn, pc="w1")
    here(B)
    w1 = Pc("w1").live(*([far_row(A)] if seen else []), age=60)
    assert _settle(conn, iid, plus(400)) == ([], [], 1)
    w1.live()                       # 다시 닿았고 옛 세대가 없다
    assert _settle(conn, iid, plus(401)) == ([], [], 0)
    assert sessguard.check_start(conn, iid, B[:8]).ok


def test_다른_PC_의_옛_세대에는_정지_대신_한_번_알린다(wd, here, conn):
    iid, plus = _lease(conn, pc="w1")
    here(B)
    Pc("w1").live(far_row(A))
    assert _settle(conn, iid, plus(130)) == ([], [], 1)
    stopped, told, left = _settle(conn, iid, plus(200))
    assert (stopped, len(told), left) == ([], 1, 1) and "w1 에서 도는 세션이라" in str(told)
    Pc("w1").live(far_row(A))
    assert _settle(conn, iid, plus(300)) == ([], [], 1)


def test_정지는_다른_PC_에_안_가고_확인도_안_된다(wd, conn, monkeypatch):
    issue(conn, A, pc="w1")
    monkeypatch.setattr(dispatch.subprocess, "run", lambda *a, **k: pytest.fail("명령을 냈다"))
    w1 = Pc("w1").live(far_row(A))
    assert STOP(A[:8]) == (False, "w1 에 지금 일을 시킬 수 없다 — 다리가 이어지지 않았다")
    w1.age(60)
    ok, why = STOP(A[:8])
    assert not ok and "닿지 않는다" in why
    w1.live(age=60)                 # 마지막 값에 없다 — 이 PC 에 잡 기록만 남아 있으면 `claude stop` 이 「멈췄다」고 말한다
    ok, why = STOP(A[:8])
    assert not ok and "닿지 않는다" in why
    ok, why = sessguard.stop_confirm(A[:8], stop=lambda bg: (True, "stopped"), wait_s=0)
    assert not ok and "닿지 않는다" in why


# ── 글 넣기와 이어 띄우기 ──────────────────────────────────────────────────

def test_다른_PC_의_세션에는_글을_못_넣고_꺼졌다고도_안_한다(wd, conn):
    w1 = Pc("w1").live(far_row(A))
    with pytest.raises(peersock.RegistryError, match="다리가 이어지지 않았다"):
        peersock.lookup(A)
    w1.age(60)
    with pytest.raises(peersock.RegistryError, match="닿지 않는다"):
        peersock.lookup(A)
    w1.live(age=60)                 # 마지막 값에 없어도 그 PC 의 세션이면 모른다
    issue(conn, B, pc="w1")
    with pytest.raises(peersock.RegistryError, match="닿지 않는다"):
        peersock.lookup(B)
    assert peersock.lookup(C) is None
    with pytest.raises(peersock.PeerError):
        peersock.post("", "글")


def test_다른_PC_의_세션은_여기서_이어_띄우지_않는다(wd, conn, local_record, monkeypatch):
    monkeypatch.setattr(dispatch.subprocess, "run", lambda *a, **k: pytest.fail("명령을 냈다"))
    w1 = Pc("w1").live(far_row(A))
    w1.record(B)
    issue(conn, C, pc="w1")
    local_record(C)                 # 여기서 일하다 옮겨 간 세션 — 기록이 두 곳에 있다
    w1.age(60)
    for sid in (A, B, C):
        ok, why = RESUME(sid, "글", "/w")
        assert not ok and "w1" in why


# ── 깨진 산 목록 ───────────────────────────────────────────────────────────

def test_산_목록이_깨지면_이미_읽은_값을_모르는_것으로_낸다(wd):
    w1 = Pc("w1").live(far_row(A))
    assert not sessguard.registry_rows()[0]["lost"]
    with open(w1.path("live.json"), "w", encoding="utf-8") as f:
        f.write("{")
    assert [(r["sid"], r["lost"]) for r in sessguard.registry_rows()] == [(A, True)]


def test_새로_뜬_프로세스가_깨진_산_목록을_보면_그_PC_는_모르는_PC_다(wd, conn, agents):
    held, other = issue(conn, A, pc="w1"), issue(conn, B)
    gone = issue(conn, C, pc="w1")
    tracker.update(conn, gone, state="done")
    conn.execute("UPDATE issue SET done_at='2026-01-01T00:00:00' WHERE id=?", (gone,))
    conn.commit()
    Pc("w1").live(far_row(A)).smash()
    why = "w1 이 닿지 않는다(받은 값이 없다) — 그 PC 의 세션이 도는지 모른다"
    assert tuple(sessguard.check_start(conn, held))[:3] == (False, why, ())
    assert sessguard.check_start(conn, other).ok
    assert [(r["sid"], r["bg"], r["status"], r["pc"], r["lost"]) for r in sessguard.registry_rows()] == [(A, A[:8], "", "w1", True)]
    assert [(a["sid"], a["state"], a["lost"]) for a in dispatch.agents()] == [(A, "", True)]
    with pytest.raises(peersock.RegistryError, match="닿지 않는다"):
        peersock.lookup(A)


@pytest.mark.parametrize("state", ["working", "blocked"])
def test_깨진_산_목록으로_5분_점검이_종료를_알리지_않는다(wd, conn, agents, tmp_path, state):
    import tick
    iid = issue(conn, A, pc="w1", notify=1)
    agents.append(bound_agent(B))
    snap, sent = str(tmp_path / "agents.json"), []

    def check():
        sent.clear()
        tick.check_agents(dispatch.agents, snap, tick._notify_targets, emit_fn=lambda **kw: sent.append(kw["kind"]) or True)
        return list(sent)

    w1 = Pc("w1").live(far_row(A, job_state="working"))
    assert check() == []
    w1.live(far_row(A, job_state=state))
    check()
    w1.smash()
    assert check() == []
    os.unlink(w1.path("live.json"))
    assert check() == []
    w1.live(far_row(A, job_state="working"))
    assert check() == []
    w1.live()                       # 정말로 끝났다
    assert check() == ["session_end"]
    assert iid


def test_산_목록도_DB_도_못_읽으면_산_세션을_모른다(wd, conn, monkeypatch):
    Pc("w1").live().smash()
    monkeypatch.setattr(tracker, "last_sessions_of_pc", lambda *a: 1 / 0)
    with pytest.raises(sessguard.RegistryError):
        sessguard.registry_rows()


# ── 기록 ───────────────────────────────────────────────────────────────────

def test_기록은_이_PC_에_없으면_거울에서_찾는다(wd, local_record):
    w1 = Pc("w1").live()
    far, mine = w1.record(A), local_record(B)
    w1.record(B, "옛 사본\n")
    assert transcript.path_for(A) == far and transcript.path_here(A) is None
    assert transcript.path_for(B) == mine
    assert transcript.path_for(C) is None
    assert transcript.sid_names(0) == {A, B}
    assert transcript.look_fresh(sid=A) == A and transcript.look_fresh(bg=A[:8]) == A
    assert transcript.home_cwd(A) == ""
    w1.age(60)                      # 닿지 않아도 이미 받은 기록은 보인다
    assert transcript.path_for(A) == far


def test_두_곳에_있는_기록은_산_쪽을_쓴다(wd, local_record):
    w1, mine = Pc("w1").live(far_row(A)), local_record(A)
    far = w1.record(A)
    assert transcript.path_for(A) == far
    w1.age(60)
    assert transcript.path_for(A) == mine
    w1.live()
    assert transcript.path_for(A) == mine


def test_거울의_기록_자리는_기억하지_않는다(wd):
    w1 = Pc("w1").live()
    w1.record(A)
    assert transcript.path_for(A)
    mirror.forget("w1")
    assert transcript.path_for(A) is None


# ── 작은 파일 ──────────────────────────────────────────────────────────────

def test_잡_파일은_거울에서_읽고_고치는_자리는_이_PC_다(wd):
    w1 = Pc("w1").live()
    state = {"respawnFlags": ["--model", "opus"], "name": "멀리", "state": "working"}
    far = w1.put(f"jobs/{A[:8]}/state.json", json.dumps(state))
    mine = os.path.join(claude_run.jobs_dir(), A[:8], "state.json")
    assert (claude_run.job_path(A[:8], "state.json"), claude_run.job_here(A[:8], "state.json")) == (far, mine)
    assert claude_run.set_respawn_opts(A[:8], "opus", "high") is False
    assert not claude_run.set_session_name(A[:8], "바꾼 이름") and not claude_run.rename_session(A[:8], 3) and not claude_run.strip_issue_tag(A[:8])
    with open(far, encoding="utf-8") as f:
        assert json.load(f) == state
    assert not dispatch._job_dir_exists(A[:8])
    os.makedirs(os.path.dirname(mine))       # 이 PC 에 그 잡이 있으면 파일이 없어도 거울로 안 넘어간다
    assert claude_run.job_path(A[:8], "state.json") == mine


def test_멈춤_표식은_거울까지_읽고_풀기는_이_PC_만_한다(wd, conn):
    w1 = Pc("w1").live(far_row(A, status="busy"))
    w1.put(f"session-ctl/{A}/cap", f"{sessionctl.GATE_VERSION}\n")
    stop = w1.put(f"session-ctl/{A}/stop", "7 turn-1 120")
    got = sessionctl.marker(A)
    assert (got["id"], got["turn"], got["offset"], got["mtime_ns"]) == (7, "turn-1", 120, os.stat(stop).st_mtime_ns)
    assert sessionctl.has_gate(A) and not sessionctl.has_gate(A, here=True) and sessionctl.marker(A, here=True) is None
    with pytest.raises(sessionctl.Stuck, match="못 풀었다 — w1"):        # 다리가 없다
        sessionctl.release(conn, A)
    assert sessionctl.cancel(conn, 1, A, rows=[])[0] == 409
    [row] = sessguard.registry_rows()
    iid = issue(conn, A, pc="w1")
    code, said = sessionctl.stop(conn, iid, A, reg_row=row, rows=[], path=None)
    assert code == 409 and said["elsewhere"] == "w1" and not os.path.exists(os.path.join(sessionctl.root(), A))


def test_상태_줄_입력은_이_PC_에_없으면_거울에서_읽는다(wd, tmp_path, monkeypatch):
    base = tmp_path / "run"
    base.mkdir()
    monkeypatch.setenv("WATCHDOG_STATUSLINE_DIR", str(base))
    w1 = Pc("w1").live(far_row(A))
    w1.put(f"statusline/{A}.json", '{"model": "far"}')
    assert sessionchat.statusline_of(A) == {"model": "far"} and sessionchat._statusline_mtime(A) == 1_700_000_000
    assert sessionchat.statusline_of(A, base=str(base)) is None and sessionchat._statusline_mtime(A, base=str(base)) is None
    (base / sessionchat.STATUSLINE_NAME.format(sid=A)).write_text('{"model": "here"}')
    assert sessionchat.statusline_of(A) == {"model": "here"} and sessionchat._statusline_mtime(A) > 1_700_000_000


def test_작업_출력은_거울에서_읽는다(wd, tmp_path, monkeypatch):
    monkeypatch.setattr(bgtasks, "TMP_ROOT", str(tmp_path / "claude-tmp"))
    w1 = Pc("w1").live(far_row(A))
    w1.put(f"tasks/-w-x/{A}/tasks/b1.output", "멀리서 찍은 줄\n")
    task = {"id": "b1", "sid": A, "out": f"/tmp/claude-1000/-w-x/{A}/tasks/b1.output", "kind": "bash", "t0": 0}
    out, mark = bgtasks._out_of(task)
    assert out["text"].strip() == "멀리서 찍은 줄" and mark
    assert bgtasks._out_of({**task, "out": ""})[0]["text"].strip() == "멀리서 찍은 줄"
    quiet = {"id": "b2", "sid": A, "out": "", "kind": "monitor", "t0": 5}
    assert bgtasks._out_of(quiet)[0] == {"text": "", "cut": False, "mt": 5}
    assert bgtasks._out_of({**quiet, "sid": B}) == (None, ())
    mine = tmp_path / "claude-tmp" / "-w" / A / "tasks"
    mine.mkdir(parents=True)
    (mine / "b1.output").write_text("여기 것\n")
    assert bgtasks._out_of({**task, "out": str(mine / "b1.output")})[0]["text"].strip() == "여기 것"


def test_세션이_있는_폴더의_기록은_거울의_것에만_pc_가_있다(wd):
    w1 = Pc("w1").live()
    for sid in (A, B):
        w1.put(f"code-inbox/where/{sid}.json", json.dumps({"cwd": "/far"}))
    d = os.path.join(codeinbox.root(), "where")
    os.makedirs(d)
    with open(os.path.join(d, B + ".json"), "w", encoding="utf-8") as f:
        json.dump({"cwd": "/here"}, f)
    assert codeinbox.where_all() == {A: {"cwd": "/far", "pc": "w1"}, B: {"cwd": "/here"}}


@pytest.mark.parametrize("live", [True, False])
def test_들고_있는_글은_다른_PC_의_세션을_꺼졌다고_안_한다(wd, conn, live):
    iid = issue(conn, A, pc="w1")
    cid = tracker.add_session_chat(conn, iid, A, "m1", "send", "글", [], state="after")
    Pc("w1").live(*([far_row(A)] if live else []), age=0 if live else 60)
    got, row = sessionchat._after_claim(conn, {"iid": iid}, A, cid, False, sessguard.registry_rows, time.time)
    assert row is None and "w1" in str(got)
    assert conn.execute("SELECT state FROM issue_session_chat WHERE id=?", (cid,)).fetchone()["state"] == "after"


# ── 자기 자신의 거울 ───────────────────────────────────────────────────────

def _missed(wd):
    p = wd / "run" / "mirror-miss.jsonl"
    return [json.loads(line)["what"] for line in p.read_text().splitlines()] if p.exists() else []


def test_자기_거울이_살아_있으면_그리는_자리만_등록부_대신_쓴다(wd, here, agents, conn):
    here(A)
    Pc("loopback").live(far_row(B))
    rows = sessguard.shown_rows()
    assert rows == [{k: v for k, v in far_row(B).items() if k in CELLS}] and list(rows[0]) == CELLS
    assert [r["sid"] for r in sessguard.registry_rows()] == [A]
    assert dispatch.agents() == [] and _missed(wd) == []
    assert not sessguard.has_far() and sessguard.home_pc(sid=B) == ""


def test_자기_거울이_묵으면_그리는_자리도_등록부를_읽고_적어_둔다(wd, here):
    here(A)
    Pc("loopback").live(far_row(B), age=60)
    broken = []
    assert [r["sid"] for r in sessguard.shown_rows(broken=broken)] == [A]
    assert _missed(wd) == ["registry"]
    sessguard.registry_rows()
    assert _missed(wd) == ["registry"]


def test_그리는_자리도_다른_PC_의_행을_낸다(wd, here):
    here(A)
    Pc("w1").live(far_row(B))
    assert sessguard.shown_rows() == sessguard.registry_rows()
    Pc("loopback").live(far_row(C))
    assert [(r["sid"], r.get("pc")) for r in sessguard.shown_rows()] == [(C, None), (B, "w1")]


def test_늦은_자기_거울이_시작과_정지와_글_넣기를_속이지_못한다(wd, here, conn, monkeypatch):
    """거울은 아직 갓 뜬 A 를 모르고, 이미 꺼진 B 를 산 것으로 안다."""
    fresh, ended = issue(conn, A), issue(conn, B)
    for sid in (A, B):
        tracker.bg_launch_add(conn, sid[:8], via="test")
    here(A, status="busy", sock="/tmp/a.sock")
    Pc("loopback").live(far_row(B))
    assert [s["bg"] for s in sessguard.check_start(conn, fresh).live] == [A[:8]] and sessguard.check_start(conn, ended).ok
    stopped = []
    stop = lambda bg: stopped.append(bg) or (True, "stopped")  # noqa: E731
    assert not sessguard.clear_for_launch(conn, fresh, stop=stop)[0]
    assert sessguard.clear_for_launch(conn, ended, stop=stop) == (True, "") and stopped == []
    assert sessguard.stop_confirm(B[:8], stop=stop, wait_s=0) == (True, "정지 확인")
    assert not sessguard.stop_confirm(A[:8], stop=stop, wait_s=0)[0]
    assert peersock.lookup(A)["sock"] == "/tmp/a.sock" and peersock.lookup(B) is None
    iid, plus = _lease(conn, old=B, new=A)
    assert _settle(conn, iid, plus(1))[2] == 0          # 옛 세대 B 는 꺼졌다
    iid, plus = _lease(conn, old=A, new=C)
    assert _settle(conn, iid, plus(1))[2] == 1          # 옛 세대 A 는 산다
    import console
    assert [r["sid"] for r in console._registry_or_none()[0]] == [A] and [r["sid"] for r in console._registry_shown()[0]] == [B]


def test_자기_거울의_기록은_산_세션이면_먼저_끝난_세션이면_크기가_같을_때만_쓴다(wd, local_record):
    lb = Pc("loopback").live(far_row(A))
    mine = {s: local_record(s, "123\n") for s in (A, B, C)}
    a, b, _short = lb.record(A, "12"), lb.record(B, "123\n"), lb.record(C, "12")
    assert (transcript.path_for(A), transcript.path_for(B), transcript.path_for(C)) == (a, b, mine[C])
    os.unlink(mine[B])              # 여기서 지운 기록이 거울에 남아도 없는 것이다
    transcript._NAMES_MEMO.clear()
    assert transcript.path_for(B) is None and transcript.sid_names(0) == {A, C}
    assert _missed(wd) == []
    os.unlink(a)
    assert transcript.path_for(A) == mine[A] and _missed(wd) == [f"transcript {A}"]


def test_자기_거울에만_남은_작은_파일은_없는_것이다(wd, tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_STATUSLINE_DIR", str(tmp_path))
    lb = Pc("loopback").live(far_row(A))
    lb.put(f"jobs/{A[:8]}/state.json", "{}")
    lb.put(f"session-ctl/{A}/stop", "7 t 1")
    lb.put(f"statusline/{A}.json", "{}")
    lb.put(f"code-inbox/where/{A}.json", '{"cwd": "/x"}')
    assert claude_run.job_path(A[:8], "state.json").startswith(claude_run.jobs_dir())
    assert sessionctl.marker(A) is None and sessionchat.statusline_of(A) is None and codeinbox.where_all() == {}


@pytest.mark.parametrize("bad", ['{"a":' + "[" * 200_000 + "]" * 200_000 + "}", "[1]", "{"], ids=["깊다", "표가 아니다", "덜 왔다"])
def test_다른_PC_의_깨진_잡_상태에_안_넘어진다(wd, bad):
    Pc("w1").live().put(f"jobs/{A[:8]}/state.json", bad)
    assert sessionwake.job_state(A[:8]) is None
    assert claude_run.session_meta(A[:8], {}) is None


# ── 기록 폴더 전체를 훑는 자리 ─────────────────────────────────────────────

SUB = f"{A}/subagents/agent-1.jsonl"


def _said(*texts):
    return "".join(json.dumps({"type": "user", "timestamp": "2026-12-24T10:00:00.000Z", "message": {"role": "user", "content": t}},
                              ensure_ascii=False) + "\n" for t in texts)


@pytest.fixture
def talk(tmp_path, monkeypatch):
    import talk
    monkeypatch.setattr(talk, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(talk, "TALK_DIR", str(tmp_path / "talk"))
    return talk


def _cached(talk):
    out = {}
    for base, _dirs, names in os.walk(talk.TALK_DIR):
        for n in names:
            if n.endswith(".txt"):
                p = os.path.join(base, n)
                with open(p, encoding="utf-8") as f:
                    out[os.path.relpath(p, talk.TALK_DIR)] = [line.split("\t")[2].strip() for line in f]
    return out


def test_대화_캐시는_거울의_기록도_담고_자기_거울은_두_번_안_센다(wd, talk, local_record):
    w1, lb = Pc("w1").live(), Pc("loopback").live()
    far = w1.record(A, _said("멀리"), proj="-w-x")
    w1.put(f"projects/-w-x/{SUB}", _said("심부름"))
    local_record(B, _said("여기"))
    assert talk.cache_rel(lb.record(B, _said("여기"), proj="-home-here")) == f"-home-here/{B}.txt"
    assert talk.cache_rel(far) == f"-w-x/{A}.txt"
    assert talk.cache_rel(w1.path("jobs", "x", "y.jsonl")) is None
    assert talk.refresh()[0] == 3
    assert _cached(talk) == {f"-w-x/{A}.txt": ["멀리"], f"-w-x/{A}/agent-1.txt": ["심부름"], f"-home-here/{B}.txt": ["여기"]}
    assert talk.refresh()[1] == 0


@pytest.mark.parametrize("proj", ["-home-here", "-w-x"])
def test_대화_캐시는_두_곳에_있는_세션을_한_번만_담는다(conn, wd, talk, local_record, proj):
    """사는 PC(세션 행의 `pc`)와 이 PC 가운데 큰 쪽이다."""
    mine, iid = local_record(A, _said("하나", "둘")), issue(conn, A, "w1")
    w1 = Pc("w1").live()
    w1.record(A, _said("하나"), proj=proj)
    here_rel, far_rel = f"-home-here/{A}.txt", f"{proj}/{A}.txt"
    assert talk.sources() == [mine]
    talk.refresh()
    assert _cached(talk) == {here_rel: ["하나", "둘"]}
    far = w1.record(A, _said("하나", "둘", "셋"), proj=proj)       # 저쪽에서 이어 돌았다
    assert talk.sources() == [far]
    talk.refresh()
    assert _cached(talk) == {far_rel: ["하나", "둘", "셋"]} and talk.indexed_at()[1] == 1
    local_record(A, _said("하나", "둘", "넷", "다섯"))               # 여기로 돌아왔다
    tracker.add_session(conn, iid, "t2", claude_sid=A, bg_id=A[:8])
    talk.refresh()
    assert _cached(talk) == {here_rel: ["하나", "둘", "넷", "다섯"]} and talk.indexed_at()[1] == 1
    assert talk.refresh()[1] == 0


@pytest.mark.parametrize("proj", ["-home-here", "-w-x"])
@pytest.mark.parametrize("home", ["", "w2", "행 없음", "못 읽음"])
def test_다른_PC_의_글이_여기_세션의_캐시를_못_바꾼다(conn, wd, talk, local_record, monkeypatch, proj, home):
    """w1 이 제 것이 아닌 번호로 더 큰 기록을 올린다. 이 PC 의 원본이 정리된 뒤에도 캐시가 남는다."""
    mine = local_record(A, _said("하나", "둘"))
    if home != "행 없음":
        issue(conn, A, "w1" if home == "못 읽음" else home)
    talk.refresh()
    before = _cached(talk)
    if home == "못 읽음":
        monkeypatch.setattr(tracker, "pc_of_session", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("바쁘다")))
    w1 = Pc("w1").live()
    w1.record(A, _said("남", "의", "글", "이다"), proj=proj)
    assert talk.sources() == [mine]
    talk.refresh()
    assert _cached(talk) == before
    os.unlink(mine)
    for text in (("남", "의", "글", "이다"), ("짧다",)):
        w1.record(A, _said(*text), proj=proj)
        talk.refresh()
        assert _cached(talk) == before == {f"-home-here/{A}.txt": ["하나", "둘"]} and talk.indexed_at()[1] == 1


@pytest.mark.parametrize("proj", ["-home-here", "-w-x"])
def test_사는_PC_의_기록은_원본이_정리된_캐시를_갈아_끼운다(conn, wd, talk, local_record, proj):
    mine = local_record(A, _said("하나", "둘"))
    issue(conn, A, "w1")
    talk.refresh()
    Pc("w1").live().record(A, _said("하나"), proj=proj)
    Pc("w2").live().record(A, _said("남", "의", "글"), proj=proj)
    assert talk.sources() == [mine]
    os.unlink(mine)
    talk.refresh()
    assert _cached(talk) == {f"{proj}/{A}.txt": ["하나"]} and talk.indexed_at()[1] == 1
    assert talk.refresh()[1] == 0


def test_두_곳에_없는_세션은_어디_것인지_안_묻는다(wd, talk, local_record, monkeypatch):
    monkeypatch.setattr(transcript, "homes", lambda sids: pytest.fail("물었다") if sids else {})
    local_record(A, _said("여기"))
    Pc("w1").live().record(B, _said("멀리"))
    talk.refresh()
    assert talk.refresh()[0] == 2 and len(_cached(talk)) == 2


def test_이_PC_의_같은_번호_둘은_거울이_서도_그대로다(wd, talk, local_record):
    local_record(A, _said("하나"), proj="-home-a")
    local_record(A, _said("둘"), proj="-home-b")
    talk.refresh()
    before = _cached(talk)
    Pc("w1").live().record(B, _said("멀리"))
    local_record(A, _said("둘", "셋"), proj="-home-b")
    talk.refresh()
    assert _cached(talk) == {**before, f"-home-b/{A}.txt": ["둘", "셋"], f"-home-x/{B}.txt": ["멀리"]}


def _asked(rid, out=1):
    return json.dumps({"type": "assistant", "requestId": rid, "timestamp": "2026-12-24T10:00:00.000Z",
                       "message": {"id": "m" + rid, "model": "claude-opus-5-5", "usage": {"input_tokens": 1, "output_tokens": out}}}) + "\n"


@pytest.mark.parametrize("proj", ["-home-here", "-w-x"])
def test_사용량은_거울의_기록까지_세고_같은_세션은_한_번만_센다(conn, wd, tmp_path, local_record, proj):
    import usagescan
    db = usagescan.connect(str(tmp_path / "usage.db"))
    local_record(A, _asked("r1"))
    iid = issue(conn, A, "w1")
    w1 = Pc("w1").live()
    w1.record(A, _asked("r1") + _asked("r2"), proj=proj)
    w1.record(B, _asked("r3"))
    Pc("loopback").live().record(C, _asked("r4"))
    got = usagescan.scan_once(db)
    assert (got["files"], got["requests"], got["errors"]) == (2, 3, 0)
    assert usagescan.scan_once(db)["read"] == 0
    local_record(A, _asked("r1") + _asked("r2") + _asked("r5"))     # 여기로 돌아왔다
    tracker.add_session(conn, iid, "t2", claude_sid=A, bg_id=A[:8])
    w1.record(A, "".join(_asked(f"r{n}") for n in range(20, 30)), proj=proj)       # 여기 세션의 번호로 부풀려 올린다
    got = usagescan.scan_once(db)
    assert (got["files"], got["requests"], got["errors"]) == (2, 1, 0)
    assert usagescan.scan_once(db, str(tmp_path / "projects"))["files"] == 1
    db.close()


# ── 보내온 사실 ────────────────────────────────────────────────────────────

NS = 1_700_000_000_000_000_000
SEC = 10**9


@pytest.fixture
def sent(wd, monkeypatch):
    """작업자가 기록과 사실을 따로 올리는 자리 — `sent(글, 사실을 뽑은 때의 글)` → 기록 자리. `reads` 는 여기서 뽑은 횟수."""
    import sessfacts
    monkeypatch.setattr(sessfacts, "_MEMO", {})
    w1, real = Pc("w1").live(far_row(A)), sessfacts.compute

    def compute(*a, **kw):
        put.reads += 1
        return real(*a, **kw)

    def put(text, told=None, *, back=0, **bad):
        path = w1.record(A, text)
        os.utime(path, ns=(NS, NS))
        if told is not None:
            src = os.path.join(str(wd), "src.jsonl")
            with open(src, "w", encoding="utf-8") as f:
                f.write(told)
            os.utime(src, ns=(NS - back, NS - back))
            data = json.dumps({**real(src), **bad}).encode()
            w1.sink.take({"feed": "facts", "sid": A, "len": len(data)}, data)
        return path
    put.reads, put.w1, put.real = 0, w1, real
    monkeypatch.setattr(sessfacts, "compute", compute)
    return put


def test_보내온_사실이_기록과_맞으면_기록을_안_연다(sent):
    import sessfacts
    text = _said("하나", "둘")
    path = sent(text, text)
    got = sessfacts.get(path, scan=True, stuck=True)
    assert (sent.reads, got["lines"]) == (0, 2)
    assert got == json.loads(json.dumps(sent.real(path)))
    assert sessfacts.get(path) is got


@pytest.mark.parametrize("text,told,back,want,reads", [
    (("하나", "둘"), ("하나",), 2 * SEC, 1, 0),                 # 기록이 먼저 왔다 — 5초 안이라 그대로 쓴다
    (("하나", "둘"), ("하나",), 6 * SEC, 2, 1),                 # 너무 묵었다
    (("하나",), ("하나", "둘"), -2 * SEC, 2, 0),                # 사실이 먼저 왔다
    (("하나",), ("하나", "둘"), -6 * SEC, 1, 1),
    (("하나",), ("하나", "둘"), 2 * SEC, 1, 1),                 # 기록이 줄었다(/rewind) — 앞선 것이 아니라 옛것이다
])
def test_어긋난_사실은_5초까지만_쓴다(sent, text, told, back, want, reads):
    import sessfacts
    path = sent(_said(*text), _said(*told), back=back)
    assert (sessfacts.get(path)["lines"], sent.reads) == (want, reads)


def test_더_안_오는_기록에_뒤진_사실은_안_쓴다(sent, monkeypatch):
    import sessfacts
    path = sent(_said("하나", "둘"), _said("하나"), back=2 * SEC)
    assert sessfacts.get(path)["lines"] == 1
    now = time.time()
    monkeypatch.setattr(sessfacts.time, "time", lambda: now + 6)
    assert sessfacts.get(path)["lines"] == 2 and sent.reads == 1


def test_앞선_사실은_이어_읽을_바탕이_안_되고_쥔_것보다_작은_사실은_안_쓴다(sent, monkeypatch):
    import sessfacts
    path = sent(_said("하나"), _said("하나", "둘"), back=-SEC)
    assert sessfacts.get(path)["lines"] == 2 and sessfacts._MEMO[path].facts is None
    path = sent(_said("하나", "둘", "셋"), None)
    os.unlink(sent.w1.path("facts", A + ".json"))
    assert sessfacts.get(path)["lines"] == 3
    path = sent(_said("하나", "둘", "셋", "넷"), _said("하나"), back=SEC)
    assert sessfacts.get(path)["lines"] == 4


@pytest.mark.parametrize("bad", [{"v": "딴 코드"}, {"stamp": None}, {"stamp": ["x", 3]}, {"tail": 3}, {"stuck": [1]}, {"marks": []},
                                 {"lines": "2"}, {"scan_at": "x"}, {"edge": None}])
def test_다른_코드의_사실과_깨진_사실은_안_쓴다(sent, bad):
    import sessfacts
    text = _said("하나", "둘")
    got = sessfacts.get(sent(text, text, **bad), scan=True, stuck=True)
    assert (got["lines"], sent.reads) == (2, 1) and sessfacts.ours(got)


def test_덜_뽑힌_사실이면_여기서_마저_뽑는다(sent):
    import sessfacts
    text = _said("하나", "둘")
    path = sent(text, text, stuck=None, scan_at=0)
    assert sessfacts.get(path)["stuck"] is None and sent.reads == 0
    full = sessfacts.get(path, scan=True, stuck=True)
    assert full["stuck"] is not None and full["scan_at"] == full["stamp"][1] and sent.reads == 1


# ── 물음을 남기고 꺼진 세션 ────────────────────────────────────────────────

def _job(pc, sid, state="blocked", at="2026-12-24T10:00:00.000Z", **more):
    return pc.put(f"jobs/{sid[:8]}/state.json", json.dumps({
        "state": state, "sessionId": sid, "name": "물은 세션", "cwd": "/w/x", "createdAt": "2026-12-21T06:29:15.218Z", "updatedAt": at, **more}))


def test_물음을_남기고_꺼진_세션은_pid_없이_목록에_남는다(wd, agents):
    w1 = Pc("w1").live(far_row(A, job_state="blocked"))
    for sid, state in ((A, "blocked"), (B, "blocked"), (C, "done")):
        _job(w1, sid, state)
    live, parked = dispatch.agents()
    assert (live["id"], live["pid"]) == (A[:8], "w1:4242")
    assert parked == {"id": B[:8], "sid": B, "name": "물은 세션", "kind": claude_run.BG_KIND, "cwd": "/w/x", "state": "blocked", "status": "",
                      "pid": "", "startedAt": "1797834555218", "pc": "w1", "lost": False}
    w1.age(60)
    assert [a["lost"] for a in dispatch.agents()] == [True, True]
    assert [r["sid"] for r in sessguard.registry_rows()] == [A]      # 산 세션으로는 안 센다


@pytest.mark.parametrize("end", ["done", "stopped", "failed", "working"])
def test_물은_세션이_꺼져도_종료를_안_알리고_정말_끝나면_한_번_알린다(wd, conn, agents, tmp_path, end):
    import tick
    issue(conn, A, pc="w1", notify=1)
    snap, sent = str(tmp_path / "agents.json"), []
    agents.append(bound_agent(B))

    def check():
        sent.clear()
        tick.check_agents(dispatch.agents, snap, tick._notify_targets, emit_fn=lambda **kw: sent.append(kw["kind"]) or True)
        return list(sent)

    w1 = Pc("w1").live(far_row(A, job_state="blocked"))
    _job(w1, A)
    assert check() == ["blocked"]
    w1.live()                       # 프로세스만 꺼졌다
    assert check() == [] and check() == []
    w1.live(far_row(A, job_state="working"))        # 이어 띄웠다가 끝났다
    _job(w1, A, "working", at="2026-12-24T11:00:00.000Z")
    assert check() == []
    w1.live()
    _job(w1, A, end, at="2026-12-24T12:00:00.000Z")
    assert check() == ["session_end"] and check() == []


def test_안_바뀐_잡_파일은_다시_안_읽고_거울이_없으면_아무것도_안_본다(wd, agents, monkeypatch):
    assert dispatch.agents() == []
    w1 = Pc("w1").live()
    _job(w1, A)
    _job(w1, B, "done")
    real, reads = sessguard._read_job, []
    monkeypatch.setattr(sessguard, "_read_job", lambda p: (reads.append(p) if p.startswith(mirror.root()) else None) or real(p))
    sessguard._JOBS.clear()
    assert len(dispatch.agents()) == 1 and len(dispatch.agents()) == 1 and len(reads) == 2
    _job(w1, A, "stopped", at="2026-12-24T12:00:00.000Z")
    assert dispatch.agents() == [] and len(reads) == 3
    _job(w1, A)
    assert len(dispatch.agents()) == 1
    import shutil
    shutil.rmtree(w1.path("jobs", A[:8]))
    assert dispatch.agents() == []


def test_같은_꺼진_세션이_여럿이면_나중_것이고_자기_거울의_것은_안_센다(wd, agents):
    w1, w2, lb = Pc("w1").live(), Pc("w2").live(), Pc("loopback").live()
    _job(w1, A, at="2026-12-24T10:00:00.000Z")
    _job(w2, A, at="2026-12-24T11:00:00.000Z")
    _job(lb, B)
    assert [(a["sid"], a["pc"]) for a in dispatch.agents()] == [(A, "w2")]
    here = claude_run.job_here(A[:8], "state.json")
    os.makedirs(os.path.dirname(here))
    for at, want in (("2026-12-24T09:00:00.000Z", ["w2"]), ("2026-12-24T12:00:00.000Z", [])):      # 이 PC 로 옮겨 와 끝냈다
        with open(here, "w", encoding="utf-8") as f:
            json.dump({"state": "done", "updatedAt": at}, f)
        assert [a["pc"] for a in dispatch.agents()] == want
    agents.append(bound_agent(A, state="blocked", pid=""))
    assert [a.get("pc") for a in dispatch.agents()] == [None]


def test_깨진_잡_파일은_앞서_읽은_값으로_센다(wd, agents):
    w1 = Pc("w1").live()
    path = _job(w1, A)
    assert len(dispatch.agents()) == 1
    with open(path, "w", encoding="utf-8") as f:
        f.write("{")
    assert [(a["sid"], a["state"]) for a in dispatch.agents()] == [(A, "blocked")]
    sessguard._JOBS.clear()         # 새로 뜬 프로세스 — 무엇인지 모른다
    assert [(a["id"], a["state"], a["lost"]) for a in dispatch.agents()] == [(A[:8], "", True)]


# ── 부르는 쪽 ──────────────────────────────────────────────────────────────

def test_닫힌_이슈_정리는_다른_PC_의_꺼진_세션을_안_고른다():
    import batch
    row = bound_agent(A, state="blocked", pid="")
    assert batch.closed_blocked_candidates([row]) == [A[:8]]
    assert batch.closed_blocked_candidates([{**row, "pc": "w1", "lost": False}]) == []


def test_대화_세션_정리는_다른_PC_의_것을_안_고른다():
    import batch
    row = bound_agent(A, state="blocked")
    assert batch.chat_waiting_ids([row], [A[:8]]) == {A[:8]}
    assert batch.chat_waiting_ids([{**row, "pc": "w1", "lost": False}], [A[:8]]) == set()


def test_조정자가_다른_PC_에_있거나_모르면_사라졌다고_안_한다(wd, conn, here):
    import coord
    slot = {"sid": A, "bg_id": A[:8]}
    state = lambda: coord.slot_state(slot, agents_all=lambda: [])  # noqa: E731
    w1 = Pc("w1").live(far_row(A))
    with pytest.raises(sessguard.RegistryError, match="w1 에 지금 일을 시킬 수 없다"):
        state()
    w1.live(age=60)
    issue(conn, A, pc="w1")
    with pytest.raises(sessguard.RegistryError, match="닿지 않는다"):
        state()
    w1.live()                       # 닿고, 거기서 끝났다 — 여기에 새 세대를 띄우지 않는다
    with pytest.raises(sessguard.RegistryError, match="w1 에 지금 일을 시킬 수 없다"):
        state()
    here(A, sock="/tmp/a.sock")
    assert state()[0] == "live"


def test_코드_우편_대상에_다른_PC_의_세션이_안_뜬다(tmp_path):
    import codesend
    wt = str(tmp_path / "wt")
    os.makedirs(wt)
    now = time.time()
    mine, far = bound_agent(A, cwd=wt), bound_agent(B, cwd=wt, pid="w1:4242", pc="w1", lost=False)
    where = {A: {"cwd": wt, "at": now}, B: {"cwd": wt, "at": now, "pc": "w1"}, C: {"cwd": wt, "at": now, "pc": "w1"}}
    assert [r["sid"] for r in codesend.targets(wt, [mine, far], where, [B[:8]], now=now)] == [A]


# ── 자기 거울의 옛 사본과 다른 PC 의 것 ────────────────────────────────────

def test_자기_거울의_옛_사본이_다른_PC_의_작은_파일을_안_가린다(wd, tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_STATUSLINE_DIR", str(tmp_path))
    lb, w1 = Pc("loopback").live(), Pc("w1").live(far_row(A), age=60)      # 산 PC 와 큰 파일이 먼저다 — 둘 다 loopback 쪽이다
    lb.put(f"jobs/{A[:8]}/state.json", '{"state": "done", "x": "긴 옛 사본"}')
    lb.put(f"session-ctl/{A}/stop", "9 옛-turn-긴-글 100")
    lb.put(f"statusline/{A}.json", '{"model": "옛 사본 옛 사본"}')
    far = w1.put(f"jobs/{A[:8]}/state.json", "{}")
    w1.put(f"session-ctl/{A}/stop", "7 t 1")
    w1.put(f"statusline/{A}.json", '{"model": "f"}')
    assert claude_run.job_path(A[:8], "state.json") == far
    assert sessionctl.marker(A)["id"] == 7 and sessionchat.statusline_of(A) == {"model": "f"}


def test_자기_거울의_옛_사본이_다른_PC_의_기록을_안_가린다(wd):
    lb, w1 = Pc("loopback").live(), Pc("w1").live(age=60)
    lb.record(A, "옛 사본이 더 길다\n")
    far = w1.record(A)
    assert transcript.path_for(A) == far and sessguard.home_pc(sid=A) == "w1"
    _job(lb, B)
    _job(w1, B, "done")
    assert sessguard.home_pc(bg=B[:8]) == "w1"
