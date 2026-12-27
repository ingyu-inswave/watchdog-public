"""이슈 #20676 판 4 — 처리기가 갈 PC 를 정한다. 이 PC 면 제 함수, 닿는 PC 면 부탁, 닿지 않는 PC 면 PC 이름으로 시작하는 거절이다.

`Road` 는 가짜 다리(진짜 상태 파일과 소켓, 답만 시험이 정한다)이고 `worker` 는 진짜 `errand.py serve` 다."""
import contextlib
import fcntl
import json
import os
import pathlib
import shutil
import signal
import socket
import subprocess
import threading

import pytest

import claude_run
import dispatch
import errand
import forcerelay
import mirror
import pcagent
import pclink
import peersock
import secretary
import sessguard
import sessionchat
import sessionctl
import sessionwake
import shortdir
import test_errand
import tracker
import wdhome
import work
from test_elsewhere import smash_root
from test_mirror_read import A, B, C, Pc, far_row, here, issue, local_record  # noqa: F401 — 픽스처

STOP, RESUME = dispatch.stop_session, dispatch.resume_claude        # 루트 conftest 가 대역으로 바꾸기 앞의 것
SOCK = "w1!/tmp/far.sock"
GOOD = {"stop": {"stopped": True, "out": "stopped"}, "resume": {"ok": True, "out": "woke", "id8": A[:8], "stray": ""}, "chat": {},
        "code_mail": {"mid": "m9"}, "job": {"ok": True}, "kill": {"gone": True}}


@pytest.fixture
def wd(short_dir, monkeypatch):
    d = short_dir
    monkeypatch.setenv(wdhome.ENV, str(d))
    monkeypatch.setenv("WATCHDOG_SESSION_CTL", str(d / "session-ctl"))
    for memo in (mirror._live, mirror._index, sessguard._JOBS, sessguard._TOLD, tracker.PC_WRITTEN, sessionctl._PRESSED, sessionctl._HEARD):
        memo.clear()
    return d


class Road:
    """`w1` 로 가는 다리. `say(이름, 값)` 이 답 `(상태, 답)` 을 낸다 — None 이면 답 없이 끊는다. 작업자가 거절할 꼴의 값(`errand.TABLE`)은 여기서도
    거절하고, 하나라도 왔으면 시험이 진다."""

    def __init__(self, wd, pc="w1"):
        self.pc, self.run, self.did, self.ids, self.bad = pc, wd / "run", [], [], []
        self.say = lambda name, args: ("done", GOOD[name])
        (self.run / "ask").mkdir(parents=True, exist_ok=True)
        self.lock = os.open(self.run / f"link-{pc}.lock", os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.tell()
        self.ear = socket.socket(socket.AF_UNIX)
        self.ear.bind(str(self.run / "ask" / f"{pc}.sock"))
        self.ear.listen(16)
        threading.Thread(target=self._loop, daemon=True).start()

    def tell(self, state=pclink.LINKED, up=True, why=""):
        (self.run / f"link-{self.pc}.json").write_text(json.dumps({"name": self.pc, "state": state, "errand": {"up": up, "why": why}}))

    def names(self):
        return [n for n, _a in self.did]

    def _loop(self):
        with contextlib.suppress(OSError):
            while True:
                threading.Thread(target=self._one, args=(self.ear.accept()[0],), daemon=True).start()

    def _one(self, conn):
        with conn:
            frames = pcagent._Frames(cap=errand.FRAME_MAX)
            while data := conn.recv(1 << 16):
                for head, tail in frames.feed(data):
                    args = json.loads(tail)
                    self.did.append((head["name"], args))
                    self.ids.append(head["id"])
                    try:
                        got = self.say(head["name"], errand.TABLE[head["name"]].check(args))
                    except errand.Refused as e:
                        self.bad.append((head["name"], e.reason))
                        got = "refused", {"code": e.code, "reason": e.reason}
                    if got is None:
                        return
                    body = json.dumps(got[1]).encode()
                    conn.sendall(json.dumps({"errand": "end", "id": head["id"], "state": got[0], "len": len(body)}).encode() + b"\n" + body)
                    return

    def shut(self):
        with contextlib.suppress(OSError):
            self.ear.shutdown(socket.SHUT_RDWR)
        self.ear.close()
        os.close(self.lock)


@pytest.fixture
def road(wd):
    r = Road(wd)
    yield r
    r.shut()
    assert r.bad == []


@pytest.fixture
def still(monkeypatch):
    """이 PC 에서 명령도 세션 소켓도 안 나간다. 이 PC 의 `/proc` 도 안 본다."""
    monkeypatch.setattr(dispatch.subprocess, "run", lambda *a, **k: pytest.fail("이 PC 에서 명령을 냈다"))
    monkeypatch.setattr(peersock, "post", lambda *a, **k: pytest.fail("이 PC 의 소켓에 넣었다"))
    monkeypatch.setattr(dispatch.codeinbox, "post", lambda *a, **k: pytest.fail("이 PC 의 우편함에 넣었다"))
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: pytest.fail(f"이 PC 의 {pid} 를 봤다"))
    monkeypatch.setattr(forcerelay, "_kill", lambda *a: pytest.fail("이 PC 의 프로세스에 신호를 보냈다"))


def far(conn, *alive, sid=A, age=0):
    iid = issue(conn, sid, pc="w1")
    Pc("w1").live(*alive, age=age)
    return iid


def works(conn):
    return [(r["kind"], r["state"], json.loads(r["result"] or "{}")) for r in conn.execute("SELECT kind, state, result FROM work ORDER BY id")]


MAIL = {"sid": A, "full": "전문 {wd_bin}", "short": "짧게", "meta": {"items": 1}}
FOUR = [("stop", dispatch._h_stop, {"bg_id": A[:8]}, {"bg_id": A[:8]}),
        ("resume", dispatch._h_resume, {"session_id": A, "prompt": "{wd_bin}/x", "cwd": "/w"}, None),
        ("chat", dispatch._h_chat, {"sock": SOCK, "text": "{wd_bin}/x {{가}}", "timeout": 3.0},
         {"sock": "/tmp/far.sock", "text": "{wd_bin}/x {{가}}", "timeout": 3.0}),
        ("code_mail", dispatch._h_code_mail, MAIL, None)]


# ── 처리기 ─────────────────────────────────────────────────────────────────

@pytest.fixture
def row(conn):
    """일의 행이 있다 — 처리기는 물을 행이 없으면 부탁을 안 보낸다."""
    conn.execute("INSERT INTO work(id, executor_id, kind, payload, state, created, updated) VALUES (1, 'local', 'resume', '{}', 'started', '', '')")
    conn.commit()
    token = work._CURRENT_ID.set(1)
    yield
    work._CURRENT_ID.reset(token)


@pytest.mark.parametrize("alive", [True, False])
@pytest.mark.parametrize("name,fn,payload,want", FOUR)
def test_닿는_PC_면_부탁으로_간다(road, conn, still, local_record, row, name, fn, payload, want, alive):  # noqa: F811
    far(conn, *([far_row(A)] if alive else []))
    local_record(A)                             # 여기서 일하다 옮겨 간 세션 — 이 PC 에도 기록이 있다
    value, state, result = fn(payload)
    assert road.did == [(name, want or payload)] and state == "done"      # 글은 채우지 않은 채 간다
    assert (value, result) == {"stop": ((True, "stopped"), GOOD["stop"]), "resume": ((True, "woke"), {**GOOD["resume"], "pc": "w1"}),
                               "chat": (None, {}), "code_mail": ("m9", GOOD["code_mail"])}[name]


@pytest.mark.parametrize("shut", ["묵었다", "끊겼다", "안 받는다", "죽었다"])
@pytest.mark.parametrize("name,fn,payload,want", FOUR)
def test_닿지_않는_PC_면_이름을_대고_거절한다(road, conn, still, name, fn, payload, want, shut):
    """거울이 새것이어도 부탁의 길이 닫혔으면 닿지 않는 것이다."""
    far(conn, far_row(A), age=60 if shut == "묵었다" else 0)
    if shut == "끊겼다":
        road.tell(state=pclink.CUT)
    elif shut == "안 받는다":
        road.tell(up=False, why="부탁을 모르는 짝이다")
    elif shut == "죽었다":
        fcntl.flock(road.lock, fcntl.LOCK_UN)   # 다리의 프로세스가 없다 — 상태 파일의 「이어짐」은 옛말이다
    with pytest.raises(dispatch.Elsewhere) as e:
        fn(payload)
    assert e.value.pc == "w1" and str(e.value).startswith("w1") and isinstance(e.value, work.Refused) and road.did == []
    assert shut != "안 받는다" or "부탁을 모르는 짝이다" in str(e.value)


@pytest.mark.parametrize("name,fn,payload,want", [x for x in FOUR if x[0] != "chat"])
def test_못_읽으면_까닭을_들고_거절한다(wd, conn, still, name, fn, payload, want):
    smash_root(wd)
    with pytest.raises(work.Refused, match="거울을 못 읽었다") as e:
        fn(payload)
    assert not isinstance(e.value, dispatch.Elsewhere)


def test_이_PC_의_세션은_제_함수로_간다(road, conn, here, monkeypatch):  # noqa: F811
    Pc("w1").live(far_row(B))
    here(A)
    did = []
    monkeypatch.setattr(dispatch, "_stop_now", lambda bg: did.append(bg) or (True, "stopped"))
    monkeypatch.setattr(dispatch, "_resume_now", lambda sid, prompt, cwd: did.append(prompt) or (True, "woke", sid[:8], ""))
    monkeypatch.setattr(dispatch.codeinbox, "post", lambda sid, *a: did.append(sid) or "m1")
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: did.append((sock, text)))
    assert dispatch._h_stop({"bg_id": A[:8]})[2] == {"stopped": True, "out": "stopped"}
    assert dispatch._h_resume({"session_id": A, "prompt": "글", "cwd": "/w"})[2] == {"ok": True, "out": "woke", "id8": A[:8], "stray": ""}
    dispatch._h_chat({"sock": "/run/a!b.sock", "text": "글", "timeout": 3.0})
    dispatch._h_code_mail(MAIL)
    assert did == [A[:8], "글", ("/run/a!b.sock", "글"), A] and road.did == []


def test_다른_PC_가_없으면_값도_SQL_도_늘지_않는다(wd, conn, monkeypatch):
    monkeypatch.setattr(dispatch, "_stop_now", lambda bg: (True, "stopped"))
    monkeypatch.setattr(dispatch, "_resume_now", lambda sid, *a: (True, "woke", "", ""))
    assert STOP(A[:8]) == (True, "stopped")                             # 다른 PC 가 있는지는 프로세스에 한 번 묻는다
    seen = []
    monkeypatch.setattr(pclink, "links", lambda: pytest.fail("다리를 봤다"))
    monkeypatch.setattr(sessguard, "_claude_rows", lambda *a, **k: pytest.fail("등록부를 읽었다"))
    real = tracker.connect
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: seen.append(1) or real(*a, **k))
    dispatch._h_stop({"bg_id": A[:8]})
    dispatch._h_resume({"session_id": A, "prompt": "글", "cwd": "/w"})
    assert seen == []
    assert STOP(A[:8]) == (True, "stopped") and RESUME(A, "글", "/w") == (True, "woke")
    assert [json.loads(r[0]) for r in conn.execute("SELECT payload FROM work ORDER BY id")][1:] == [
        {"bg_id": A[:8]}, {"session_id": A, "prompt": "글", "cwd": "/w"}]


# ── 장부 ───────────────────────────────────────────────────────────────────

def _calls():
    return [("stop", lambda: STOP(A[:8])), ("resume", lambda: RESUME(A, "글", "/w")), ("chat", lambda: dispatch.post_chat(SOCK, "글")),
            ("code_mail", lambda: dispatch.post_code_mail(A, "전문", "짧게", {}))]


def test_했는지_모르면_uncertain_이고_번호와_PC_가_남는다(road, conn, still):
    """정산이 그 PC 에 그 번호로 묻는다."""
    far(conn, far_row(A))
    road.say = lambda name, args: None
    for name, fn in _calls():
        with pytest.raises(peersock.Unsure if name == "chat" else errand.Unsure, match="w1"):
            fn()
    assert [(k, s) for k, s, _r in works(conn)] == [(n, "uncertain") for n, _f in _calls()] and road.names() == [n for n, _f in _calls()]
    rows = [json.loads(r[0]) for r in conn.execute("SELECT payload FROM work ORDER BY id")]
    assert [r["ask"] for r in rows] == road.ids and {r["pc"] for r in rows} == {"w1"} and len(set(road.ids)) == 4


def test_그새_닫힌_길은_거절이다(road, conn, still):
    """본 때와 보낸 때 사이에 닫혔다 — 안 했다는 것을 안다."""
    far(conn, far_row(A))
    road.say = lambda name, args: ("refused", {"code": "away", "reason": "코드를 맞추는 중이다"})
    assert STOP(A[:8]) == (False, "w1: 코드를 맞추는 중이다") and RESUME(A, "글", "/w") == (False, "refused: w1: 코드를 맞추는 중이다")
    with pytest.raises(peersock.PeerError, match="refused: w1: 코드를") as e:
        dispatch.post_chat(SOCK, "글")
    assert not isinstance(e.value, peersock.Unsure)
    with pytest.raises(errand.Refused):
        dispatch.post_code_mail(A, "전문", "짧게", {})
    assert [s for _k, s, _r in works(conn)] == ["refused"] * 4


def test_그새_다른_PC_로_간_세션은_옛_번호로_안_시킨다(road, conn, still):
    far(conn, far_row(A))
    with pytest.raises(work.Refused, match="옮겨"):
        dispatch._h_stop({"bg_id": A[:8], "pc": "w2", "ask": "0" * 32})
    assert road.did == []


def test_안_멈춘_것은_failed_다(road, conn, still):
    far(conn, far_row(A))
    road.say = lambda name, args: ("failed", {"stopped": False, "out": dispatch.TERMINAL_KEEP})
    assert STOP(A[:8]) == (False, dispatch.TERMINAL_KEEP) and works(conn)[0][1] == "failed"


def test_이어_띄운_세션의_원장에_PC_가_선다(road, conn, still):
    far(conn)
    assert RESUME(A, "글", "/w") == (True, "woke")
    assert tuple(conn.execute("SELECT bg_id, via, pc FROM bg_launch").fetchone()) == (A[:8], "resume", "w1")


def test_작업자에서_띄운_결과에_제_이름이_선다(wd, monkeypatch):
    class D:
        NAME = "claude"
        start = staticmethod(lambda **kw: ("가", 0, "out", A[:8]))
    monkeypatch.setattr(dispatch, "_driver_of", lambda p: D)
    assert dispatch._h_launch({"prompt": "글"})[2] == {"rc": 0, "out": "out", "id8": A[:8], "via": "가"}
    monkeypatch.setattr(dispatch.owner, "pc_name", lambda: "w1")
    assert dispatch._h_launch({"prompt": "글"})[2]["pc"] == "w1"


def test_다른_구동기의_이어_띄우기는_부탁하지_않는다(road, conn, still):
    far(conn)
    with pytest.raises(work.Refused, match="w1"):
        dispatch._h_resume({"session_id": A, "prompt": "글", "cwd": "/w", "driver": "api"})
    assert road.did == []


def test_새_세션이_도는지_모르면_옛_세션을_안_끈다(road, conn, still, monkeypatch):
    far(conn, far_row(A))
    monkeypatch.setattr(dispatch, "agents", lambda: [{"id": B[:8], "pc": "w2", "lost": True}])
    with pytest.raises(work.Refused, match="STOP-SKIPPED"):
        dispatch._h_stop({"bg_id": A[:8], "if_alive": B[:8]})
    assert road.did == []


def test_늦춘_정지의_번호는_일의_번호에서_나온다(road, conn, still):
    """값에 번호가 없어도 정산이 그 PC 에 물을 수 있다."""
    far(conn, far_row(A))
    road.say = lambda name, args: None
    wid = dispatch.schedule_stop(conn, A[:8], delay=0)
    assert work.run_queued(conn) == [wid]
    row = conn.execute("SELECT state, payload FROM work WHERE id=?", (wid,)).fetchone()
    assert row["state"] == "uncertain" and road.ids == [dispatch.ask_of(wid, json.loads(row["payload"]))]
    assert dispatch.ask_of(wid + 1, {"bg_id": A[:8]}) != road.ids[0] and dispatch.ask_of(wid, {"ask": "0" * 32}) == "0" * 32


def test_이미_도는_세션은_이어_띄우기의_실패와_다르다(road, conn, still):
    far(conn)
    road.say = lambda *a: ("refused", {"code": "busy", "reason": "이미 돈다"})
    got = RESUME(A, "글", "/w")
    assert got == (False, "w1: 이미 돈다") and isinstance(got, dispatch.Awake) and works(conn)[0][1] == "refused"
    assert sessionchat._call_resume(RESUME, A, "글", "/w") == (sessionchat.RUNS, "w1: 이미 돈다")
    road.say = lambda *a: None
    ok, why = sessionchat._call_resume(RESUME, A, "글", "/w")
    assert ok is None and why.startswith("w1: 보낸 뒤에 끊겼다")
    road.say = lambda *a: ("refused", {"code": "away", "reason": "끊겼다"})
    assert sessionchat._call_resume(RESUME, A, "글", "/w")[0] is False


def test_이미_도는_세션에_깨우려던_글은_그_소켓으로_간다(road, conn, still):
    """작업자가 「이미 돈다」고 거절했다 — 글은 실패도 유실도 아니다."""
    iid = far(conn)
    cid = tracker.add_session_chat(conn, iid, A, "c1a2b3c4d", "resume", "글", [], state="waking")

    def say(name, args):
        if name == "resume":
            Pc("w1").live(far_row(A))                       # 거울이 따라왔다
            return "refused", {"code": "busy", "reason": "이미 돈다"}
        return "done", {}
    road.say = say
    sessionwake.start({"iid": iid, "sid": A, "chat_id": cid, "mid": "c1a2b3c4d", "body": "본문", "cwd": "/w", "path": "", "resume": RESUME},
                      spawn=lambda fn: fn())
    assert road.did[1:] == [("chat", {"sock": "/tmp/far.sock", "text": "본문", "timeout": 3.0})]
    assert tracker.session_chats(conn, iid, A)[0]["state"] == "sent" and not sessionwake.running(A)


def test_상태_파일이_깨졌으면_다리가_끊겼다고_하지_않는다(road, conn):
    far(conn, far_row(A))
    (road.run / "link-w1.json").write_text("{")
    assert "상태 파일을 못 읽었다" in sessguard.away_why("w1")


# ── 소켓 글 ────────────────────────────────────────────────────────────────

def test_소켓_글을_합치고_가른다():
    assert peersock.far("w1", "/a/b.sock") == "w1!/a/b.sock" and peersock.far("w1", "") == "" and peersock.far("", "/a") == "/a"
    assert peersock.split("w1!/a!b") == ("w1", "/a!b") and peersock.split("/a/w1!b") == ("", "/a/w1!b") and peersock.split("") == ("", "")


def test_찾은_행과_산_목록이_같은_소켓_글을_든다(road, conn):
    far(conn, far_row(A), far_row(B, sock=""))
    assert peersock.lookup(A) == {"pid": 0, "sock": SOCK, "status": "idle", "cwd": "/w/x", "name": "멀리"}
    assert peersock.lookup(B)["sock"] == "" and not peersock.there("")        # 돌고 있다 — 「꺼졌다」(None)가 아니다
    assert peersock.lookup(C) is None
    a, b = sessguard.registry_rows()
    assert (a["sock"], a["pid"], a["proc_start"], a["proc"]) == (SOCK, 0, "", {"pid": 4242, "start": "77"}) and b["sock"] == ""
    Pc("w1").age(60)
    assert sessguard.registry_rows()[0]["sock"] == ""
    with pytest.raises(peersock.Elsewhere, match="^w1 이 닿지 않는다"):
        peersock.lookup(A)


@pytest.mark.parametrize("ok,want", [(True, True), (False, False), (None, True)])
def test_소켓이_있나는_그_PC_가_잰_값이다(road, conn, ok, want):
    """못 잰 것은 「없다」가 아니다 — 넣어 보면 그 PC 가 답한다."""
    far(conn, far_row(A, sock_ok=ok))
    assert peersock.there(SOCK) is want and peersock.there("w1!/tmp/none.sock") is False


def test_모르는_PC_의_소켓은_없다고_하지_않는다(road, conn, tmp_path):
    far(conn, far_row(A))
    road.tell(up=False)
    for sock in (SOCK, "w9!/tmp/x.sock"):
        with pytest.raises(peersock.Elsewhere, match="^w[19] "):
            peersock.there(sock)
    f = tmp_path / "s"
    f.write_text("")
    assert peersock.there(str(f)) is True and peersock.there(str(f) + "x") is False
    with pytest.raises(peersock.PeerError):
        peersock.post(SOCK, "글")


def test_소켓을_보는_자리는_거절로_말한다(road, conn):
    iid = far(conn, far_row(A))
    lookup = peersock.lookup
    up = lookup(A)
    road.tell(up=False)
    code, obj = sessionchat._resolve(A, lambda sid: up, peersock.there, lambda: pytest.fail("목록을 물었다"))[1]
    assert code == 409 and obj["elsewhere"] == "w1" and obj["error"].startswith("w1")
    deps = forcerelay.Deps(registry=sessguard.registry_rows, sleep=lambda s: None, clock=iter(range(0, 9999, 100)).__next__)
    assert forcerelay._wait_registered(A[:8], deps)[1] == ""            # 받아 둔 글은 그대로 둔다
    assert sessionchat.forward(conn, iid, text="글", lookup=lambda sid: up)[0] in ("fail", "skip")


# ── 거절의 글 ──────────────────────────────────────────────────────────────

def test_닿는_PC_의_세션은_거절하지_않는다(road, conn, here):  # noqa: F811
    iid = far(conn, far_row(A))
    here(B)
    rows = sessguard.registry_rows()
    live = sessguard.live_bound(conn, iid, rows)
    assert sessguard.elsewhere_answer(A) is None and sessguard.stop_elsewhere(conn, iid, rows, live) == ("", "")
    assert sessguard.where(A) == ("w1", None) and sessguard.where(B) == ("", None)
    code, obj = sessguard.here_only(A)
    assert code == 409 and obj == {"error": "이 세션은 w1 에 있다 — 여기서는 볼 수만 있다", "elsewhere": "w1"} and sessguard.here_only(B) is None
    road.tell(state=pclink.CUT)
    code, obj = sessguard.elsewhere_answer(A)
    assert code == 409 and obj["elsewhere"] == "w1" and obj["error"].startswith("w1 에 지금 일을 시킬 수 없다")
    assert sessguard.stop_elsewhere(conn, iid, rows, live) == ("w1", obj["error"])


# ── 멈춤 표식 ──────────────────────────────────────────────────────────────

class Marks:
    """작업자의 표식 하나 — `errand._mark` 의 약속."""

    def __init__(self, road, pc):
        self.now, self.pc, self.late, road.say = None, pc, None, self

    def __call__(self, name, a):
        assert name == "mark"
        if a["op"] == "put":
            if self.late and self.now is None:
                return "done", {"ok": False, "id": None, **self.late}
            self.now = self.now or a["rid"]
            return "done", {"ok": True, "id": self.now}
        ok, was = self.now is not None and a.get("only", self.now) == self.now, self.now
        self.now = None if ok else self.now
        return "done", {"ok": ok, "id": was}

    def show(self, sid=A):
        """거울이 따라왔다."""
        self.pc.put(f"session-ctl/{sid}/stop", f"{self.now} t1 0\n")


@pytest.fixture
def marks(road, conn):
    iid = far(conn, far_row(A, status="busy"))
    pc = Pc("w1")
    pc.put(f"session-ctl/{A}/cap", "2\n")
    m = Marks(road, pc)
    m.iid = iid
    return m


def _stop(conn, iid, sid=A):
    row = next(r for r in sessguard.registry_rows() if r["sid"] == sid)
    return sessionctl.stop(conn, iid, sid, reg_row=row, rows=[], path="/없다")


def _states(conn):
    return [r["state"] for r in tracker.session_ctls(conn, A)]


def test_멈춤은_그_PC_에_놓고_크기는_거기서_잰다(road, conn, marks, still):
    code, got = _stop(conn, marks.iid)
    assert (code, got["ok"], got["id"]) == (200, True, marks.now)
    assert road.did == [("mark", {"op": "put", "sid": A, "rid": got["id"], "turn": "-"})] and _states(conn) == ["asked"]
    assert not os.path.exists(os.path.join(sessionctl.root(), A))


def test_쉬는지는_거울이_아니라_그_PC_가_말한다(road, conn, marks, still):
    """글을 보내자마자 누른 멈춤이다 — 거울에는 아직 쉬는 세션이다."""
    marks.pc.live(far_row(A, status="idle", status_at=1000))
    code, got = _stop(conn, marks.iid)
    assert (code, got) == (200, {"ok": True, "id": marks.now}) and marks.now and _states(conn) == ["asked"]
    assert sessionctl.release(conn, A) is True


def test_그_PC_에서_쉬면_표식도_행도_안_남는다(road, conn, marks, still):
    """거꾸로 거울은 일한다는데 그새 끝났다. 표식이 남으면 다음에 저절로 열린 딴 턴이 막힌다."""
    marks.late = {"late": "idle", "at": 5000}
    assert _stop(conn, marks.iid) == (200, {"late": "idle", "at": 5000}) and _states(conn) == []
    assert sessionctl.seen(A) is None and marks.now is None
    marks.late = None
    first = _stop(conn, marks.iid)[1]["id"]
    marks.now, marks.late = None, {"late": "waiting"}              # 그 PC 의 문이 풀었는데 여기는 아직 서 있는 줄 안다
    assert _stop(conn, marks.iid) == (200, {"late": "waiting"}) and sessionctl.seen(A) is None and first


def test_다시_누른_멈춤은_같은_번호고_앞서_본_것으로는_안_풀린다(road, conn, marks, still):
    first = _stop(conn, marks.iid)[1]["id"]
    seen = sessionctl.seen(A)
    assert _stop(conn, marks.iid)[1] == {"ok": True, "id": first}            # 거울이 아직 안 따라왔다
    assert sessionctl.release(conn, A, seen) is False and marks.now == first
    marks.show()
    seen = sessionctl.seen(A)
    assert _stop(conn, marks.iid)[1] == {"ok": True, "id": first} and _states(conn) == ["asked"]
    assert sessionctl.release(conn, A, seen) is False and marks.now == first
    assert sessionctl.release(conn, A, sessionctl.seen(A)) is True and marks.now is None and _states(conn)[0] == "cleared"


def test_한_번_더_누르기는_거울이_아니라_그_PC_에_놓는다(road, conn, marks, still, monkeypatch):
    assert sessionctl.press(A) is None and road.did == []
    rid = marks.now = _stop(conn, marks.iid)[1]["id"]
    marks.show()
    seen, marks.now = sessionctl.seen(A), None              # 거울이 옛 표식을 보이는 사이 그 PC 의 문이 풀었다 — 관제소는 못 들었다
    assert sessionctl.press(A)["id"] == rid == marks.now
    assert sessionctl.release(conn, A, seen) is False and marks.now == rid
    monkeypatch.setattr(sessionctl, "HEARD_S", 0)
    Pc("w1").put(f"session-ctl/{A}/stop", "깨진 줄이다\n")
    seen, n = sessionctl.seen(A), len(road.did)
    assert sessionctl.press(A)["id"] is None and sessionctl.release(conn, A, seen) is False and len(road.did) == n


def _drop_by(conn, marks, how):
    if how == "취소":
        assert sessionctl.cancel(conn, marks.iid, A, rows=[])[1] == {"ok": True}
    elif how == "풀기":
        assert sessionctl.release(conn, A, sessionctl.seen(A)) is True
    else:
        sessionctl.clear(A, "w1")
    assert marks.now is None


@pytest.mark.parametrize("wait", [False, True])
@pytest.mark.parametrize("how", ["취소", "풀기", "끄기"])
def test_지웠다고_들은_번호는_다시_안_놓는다(road, conn, marks, still, monkeypatch, how, wait):
    """거울은 아직 옛 표식을 보인다. 옛 번호로 다시 서면 그 행은 이미 끝난 행이라 선 멈춤이 화면에서 빠지고, 옛 멈춤 줄이 「늦었다」가 된다."""
    old = _stop(conn, marks.iid)[1]["id"]
    marks.show()
    _drop_by(conn, marks, how)
    if wait:
        monkeypatch.setattr(sessionctl, "HEARD_S", 0)       # 거울이 오래 늦어도 지운 번호는 안 돌아온다
    assert sessionctl.seen(A) is None and sessionctl.marker(A) is None and sessionctl.press(A) is None
    new = _stop(conn, marks.iid)[1]["id"]
    assert new != old and marks.now == new and _states(conn)[-1] == "asked"
    monkeypatch.setattr(sessionctl.transcript, "hook_stops", lambda rows: [{"msg": f"{sessionctl.STOP_HEAD}{old}]", "ts": "2026-12-25T01:00:00Z"}])
    assert sessionctl.cancel(conn, marks.iid, A, rows=[]) == (200, {"ok": True})


def test_누른_직후의_글은_이_PC_의_세션처럼_줄을_선다(road, conn, marks, still):
    rid = _stop(conn, marks.iid)[1]["id"]                   # 거울에는 아직 없다
    stands, seen = sessionchat.stop_look(A, peersock.lookup)
    assert stands is True and seen[0]["id"] == rid and sessionctl.marker(A)["id"] == rid
    code, got = sessionchat.send(conn, marks.iid, {"sid": [A], "text": ["글"]}, [], agents={}, agents_err="", agents_all=lambda: ([], ""),
                                 resume=RESUME)
    assert (code, got["state"]) == (200, "after") and "chat" not in road.names() and marks.now == rid
    assert sessionctl.release(conn, A, seen) is True and marks.now is None      # 본 것이면 풀린다


def test_들은_답은_거울이_따라오거나_몇_초가_지나면_버린다(road, conn, marks, still, monkeypatch):
    rid = _stop(conn, marks.iid)[1]["id"]
    marks.show()
    assert sessionctl.seen(A)[0] == {**sessionctl.marker(A, pc="w1"), "id": rid, "turn": "t1"}      # 이제 거울의 것이다
    os.unlink(Pc("w1").path(f"session-ctl/{A}/stop"))       # 그 PC 의 문이 풀었다
    assert sessionctl.seen(A) is None
    marks.now = None
    _stop(conn, marks.iid)
    marks.now = None                                        # 거울이 보이기도 전에 문이 풀었다
    assert sessionctl.seen(A) is not None and sessionctl.release(conn, A, sessionctl.seen(A)) is False
    monkeypatch.setattr(sessionctl, "HEARD_S", 0)
    assert sessionctl.seen(A) is None


def test_다시_놓은_같은_번호는_옛_거울이_없어져도_서_있다(road, conn, marks, still):
    """거울의 옛 표식과 번호가 같아 따라왔는지 모른다 — 그 뒤 거울에서 사라진 것은 다시 놓기 앞의 풀림이다."""
    rid = _stop(conn, marks.iid)[1]["id"]
    marks.show()
    sessionctl.seen(A)
    marks.now = None
    assert sessionctl.press(A)["id"] == rid == marks.now and sessionctl.seen(A)[0]["id"] == rid
    os.unlink(Pc("w1").path(f"session-ctl/{A}/stop"))
    assert sessionctl.seen(A)[0]["id"] == rid


def _reborn():
    """콘솔이 다시 떴거나 다른 프로세스(배치)다 — 들은 것이 없다."""
    sessionctl._HEARD.clear()
    sessionctl._PRESSED.clear()


def test_들은_것이_없는_프로세스는_요청_행으로_안다(road, conn, marks, still, monkeypatch):
    rid = _stop(conn, marks.iid)[1]["id"]
    _reborn()
    seen = sessionctl.seen(A)
    assert seen[0]["id"] == rid                             # 거울에 아직 없는 표식을 「없다」고 하지 않는다
    assert sessionctl.release(conn, A, seen) is True and marks.now is None
    marks.now = rid
    marks.show()                                            # 거울은 옛 표식을 보인다
    marks.now = None
    _reborn()
    assert sessionctl.press(A) is None and _stop(conn, marks.iid)[1]["id"] != rid
    conn.execute("UPDATE session_ctl SET created='2026-12-25T00:00:00'")
    conn.commit()
    marks.now = None
    _reborn()
    assert sessionctl.seen(A) is None                       # 오래된 요청은 거울이 안다
    _reborn()
    monkeypatch.setattr(tracker, "session_ctls", lambda *a: (_ for _ in ()).throw(sessionctl.sqlite3.OperationalError("잠겼다")))
    assert sessionctl.seen(A) is sessionctl.MAYBE


def test_다른_번호가_서_있으면_새_행을_거두고_그_번호로_답한다(road, conn, marks, still):
    """다른 프로세스가 놓은 멈춤이다."""
    marks.now = 77
    assert _stop(conn, marks.iid)[1] == {"ok": True, "id": 77} and _states(conn) == ["cancelled"]
    assert sessionctl.seen(A)[0]["id"] == 77


def test_답을_못_들은_멈춤은_한_번만_보내고_서_있을_수_있다고_본다(road, conn, marks, still):
    rid = _stop(conn, marks.iid)[1]["id"]
    marks.show()
    road.say, n = (lambda *a: None), len(road.did)
    assert _stop(conn, marks.iid) == (502, {"error": sessionctl.STOP_UNSURE})
    assert len(road.did) == n + 1 and _states(conn) == ["asked"]                # 새 번호로 또 보내지 않는다
    with pytest.raises(sessionctl.Stuck) as e:
        sessionctl.press(A)
    assert e.value.answer == (502, {"error": sessionctl.STOP_UNSURE})
    assert sessionctl.seen(A)[0]["id"] == rid


# ── 못 푼 멈춤 ─────────────────────────────────────────────────────────────

CUT = {"답이 끊겼다": lambda *a: None, "안 했다": lambda *a: ("refused", {"code": "away", "reason": "끊겼다"})}


@pytest.mark.parametrize("why", CUT)
def test_못_푼_멈춤은_풀_것이_없었다와_다르다(road, conn, marks, still, why):
    assert sessionctl.release(conn, A, sessionctl.seen(A)) is False             # 없었다
    _stop(conn, marks.iid)
    seen, road.say = sessionctl.seen(A), CUT[why]
    with pytest.raises(sessionctl.Stuck, match="모른다" if why == "답이 끊겼다" else "못 풀었다 — w1: 끊겼다"):
        sessionctl.release(conn, A, seen)
    code, got = sessionchat._human_ok(conn, A, {"ok": True, "state": "sent"}, seen)
    assert code == 200 and got["ok"] and "멈춤" in got["stop_note"] and "\n" not in got["stop_note"] and "unstopped" not in got
    assert _states(conn) == ["asked"]


def test_끝난_뒤_보내기도_못_푼_멈춤을_기록에_남긴다(road, conn, marks, still, monkeypatch):
    _stop(conn, marks.iid)
    cid = tracker.add_session_chat(conn, marks.iid, A, "c1a2b3c4d", "socket", "글", [], state="after")
    row = {"sid": A, "sock": SOCK, "status": "idle"}
    real, sent = road.say, []
    road.say = lambda name, a: None if a.get("op") == "drop" else real(name, a)
    monkeypatch.setattr(peersock, "there", lambda sock: True)
    sessionchat._AFTER_LAST.clear()
    _v, state, got = sessionchat.run_after({"iid": marks.iid, "sid": A, "chat_id": cid, "mid": "c1a2b3c4d", "body": "글", "turn": 1,
                                            "give_up": "9999"}, registry=lambda broken=None: [row], post=lambda s, t: sent.append(t))
    assert state == "done" and sent == ["글"] and "모른다" in got["stop_note"]
    assert any("모른다" in r["text"] and "멈춤" in r["text"] for r in tracker.logs(conn, marks.iid))


def test_조수의_멈춤을_못_풀면_교체를_안_시킨다(road, conn, marks, still):
    """그 글의 첫 도구가 막힌다 — 시켰다고 적으면 교체가 소리 없이 선다."""
    _stop(conn, marks.iid)
    road.say = CUT["답이 끊겼다"]
    how, line, _bg = secretary._tell(conn, marks.iid, {"sid": A, "bg": A[:8], "sock": SOCK}, head="[x]", text="글",
                                     post=lambda *a: pytest.fail("글을 넣었다"))
    assert how == "fail" and sessionctl.CANCEL_UNSURE in line


def test_거울을_못_읽어도_이_PC_의_세션은_그대로다(wd, conn, here):  # noqa: F811
    here(A, status="busy")
    issue(conn, A)
    sessionctl.put_marker(A, 7, "-", 0)
    smash_root(wd)
    seen = sessionctl.seen(A)
    assert seen[0]["id"] == 7 and sessionchat.stop_look(A, lambda sid: {"status": "busy"}) == (True, seen) and sessionctl.press(A)["id"] == 7
    assert sessionctl.release(conn, A, seen) is False and sessionctl.release(conn, A) is True and sessionctl.marker(A, here=True) is None
    assert sessguard.where(A) == ("", None)


def test_어느_PC_인지_못_읽으면_서_있을_수_있다(wd, conn):
    issue(conn, A)
    smash_root(wd)

    def lost(sid):
        raise peersock.RegistryError("x")
    assert sessionctl.seen(A) is sessionctl.MAYBE and sessionchat.stop_look(A, lost) == (True, sessionctl.MAYBE)
    assert sessionchat.stop_look(A, lambda sid: {"status": "busy"})[0] is True
    assert sessionchat.stop_look(A, lambda sid: {"status": "idle"})[0] is False and sessionchat.stop_look(A, lambda sid: None)[0] is False
    for fn in (lambda: sessionctl.press(A), lambda: sessionctl.release(conn, A), lambda: sessionctl.release(conn, A, sessionctl.MAYBE)):
        with pytest.raises(sessionctl.Stuck):
            fn()
    os.unlink(wd / "mirror")
    assert sessionctl.release(conn, A, sessionctl.MAYBE) is False                # 이제 보니 없다


def test_끈_세션의_표식을_못_치우면_적는다(road, conn, marks, still, capsys):
    road.say = CUT["답이 끊겼다"]
    sessionctl.clear(A, "w1")
    assert A[:8] in capsys.readouterr().err


def test_그새_새로_선_멈춤은_안_푼다(road, conn, marks, still):
    """본 뒤에 그 PC 의 문이 풀고 사람이 다시 눌렀다 — 거울은 옛 표식을 보인다."""
    marks.now = 5
    marks.show()
    seen = sessionctl.seen(A)
    marks.now = 6
    assert sessionctl.release(conn, A, seen) is False and marks.now == 6
    assert sessionctl.release(conn, A, None) is False and sessionctl.release(conn, A) is True and marks.now is None


def test_취소는_그_PC_의_표식을_지운다(road, conn, marks, still):
    rid = _stop(conn, marks.iid)[1]["id"]
    assert sessionctl.cancel(conn, marks.iid, A, rows=[]) == (200, {"ok": True}) and _states(conn) == ["cancelled"] and marks.now is None
    assert sessionctl.cancel(conn, marks.iid, A, rows=[]) == (200, {"late": "none"}) and rid


def test_됐는지_모르는_멈춤은_못_걸었다고_하지_않는다(road, conn, marks, still):
    road.say = lambda *a: None
    code, got = _stop(conn, marks.iid)
    assert code == 502 and "모른다" in got["error"] and got["error"] != sessionctl.MARKER_FAIL and _states(conn) == ["asked"]
    code, got = sessionctl.cancel(conn, marks.iid, A, rows=[])
    assert code == 502 and "모른다" in got["error"] and _states(conn) == ["asked"]
    with pytest.raises(sessionctl.Stuck, match="모른다"):
        sessionctl.release(conn, A)
    assert _states(conn) == ["asked"]


def test_길이_그새_닫힌_멈춤은_안_걸린_것이다(road, conn, marks, still):
    road.say = lambda *a: ("refused", {"code": "away", "reason": "끊겼다"})
    code, got = _stop(conn, marks.iid)
    assert (code, got) == (409, {"error": "w1: 끊겼다", "elsewhere": "w1"}) and _states(conn) == ["failed"]


# ── 끄기 ───────────────────────────────────────────────────────────────────

def _kill(conn, iid, **kw):
    row = next(r for r in sessguard.registry_rows() if r["sid"] == A)
    return sessionctl.kill(conn, iid, A, A[:8], reg_row=row, rows=[], held=[], stop_session=STOP, **kw), row


def test_끄기는_부탁으로_가고_끄는_중은_그_프로세스만이다(road, conn, still):
    iid = far(conn, far_row(A))
    road.say = lambda name, a: ("done", {"ok": False, "id": None}) if name == "mark" else ("done", GOOD[name])
    (code, got), row = _kill(conn, iid)
    assert code == 200 and got["ok"] and road.names() == ["stop", "mark"]
    ctls = tracker.session_ctls(conn, A)
    assert sessionctl.killing(ctls, row)
    Pc("w1").live(far_row(A, pid=4300))         # 이어 띄운 새 프로세스
    assert not sessionctl.killing(ctls, sessguard.registry_rows()[0])


def test_껐는지_모르면_그렇게_말한다(road, conn, still):
    iid = far(conn, far_row(A))
    road.say = lambda *a: None
    (code, got), _row = _kill(conn, iid)
    assert code == 502 and "모른다" in got["error"] and got["error"] != sessionctl.KILL_FAIL


def _force(road, conn, end=("done", {"gone": True}), gone_after=2):
    """끄기 요청이 안 듣는 세션을 강제로 끝낸다 — 거울은 `gone_after` 번 뒤에 따라온다."""
    far(conn, far_row(A))
    road.say = lambda name, a: end if name == "kill" else ("failed", {"stopped": False, "out": "안 듣는다"})
    slept = []

    def sleep(sec):
        slept.append(sec)
        if "kill" in road.names() and len(slept) >= gone_after and end[0] == "done":
            Pc("w1").live()
    t = iter(range(100000))
    deps = forcerelay.Deps(stop=STOP, sleep=sleep, clock=lambda: next(t))
    return forcerelay._stop_one(A[:8], deps, lambda s: None)


def test_강제_종료는_그_PC_의_pid_로_부탁한다(road, conn, still):
    assert _force(road, conn) is None
    assert ("kill", {"pid": 4242, "start": "77"}) in road.did


@pytest.mark.parametrize("end,word", [(("failed", {"gone": False}), "끝내지 못했다"), (("refused", {"code": "away", "reason": "끊겼다"}), "끊겼다"),
                                      (("failed", {"code": "unsure", "reason": "됐는지 모른다"}), "모른다")])
def test_강제_종료가_안_되면_까닭이_선다(road, conn, still, end, word):
    why = _force(road, conn, end)
    assert why and word in why


# ── 잡 고치기 ──────────────────────────────────────────────────────────────

def test_잡_고치기_셋은_부탁으로_간다(road, conn, still):
    far(conn)
    assert claude_run.unarchive(A[:8]) is True and claude_run.rename_session(A[:8], 7) is True
    assert claude_run.set_respawn_opts(A[:8], "opus", None) is True
    assert road.did == [("job", {"op": "unarchive", "bg_id": A[:8]}), ("job", {"op": "rename_session", "bg_id": A[:8], "issue_no": 7}),
                        ("job", {"op": "set_respawn_opts", "bg_id": A[:8], "model": "opus", "effort": None})]
    road.say = lambda *a: ("failed", {"ok": False})
    assert claude_run.unarchive(A[:8]) is False
    road.say = lambda *a: None
    assert claude_run.set_respawn_opts(A[:8], "opus", None) is None     # 됐는지 모른다
    road.tell(up=False)
    assert claude_run.unarchive(A[:8]) is False


# ── 진짜 작업자 ────────────────────────────────────────────────────────────

@pytest.fixture
def worker(road, monkeypatch):
    """`errand.py serve` 를 제 상태 폴더로 띄우고 `road` 의 답으로 삼는다."""
    home = pathlib.Path(shortdir.make())
    for name in ("claude-sessions", "projects"):
        (home / name).mkdir()
    with monkeypatch.context() as m:
        for env, name in (("WATCHDOG_HOME", ""), ("WATCHDOG_CLAUDE_SESSIONS", "claude-sessions"), ("WATCHDOG_CLAUDE_PROJECTS", "projects"),
                          ("WATCHDOG_SESSION_CTL", "ctl"), ("WATCHDOG_CODE_INBOX", "inbox")):
            m.setenv(env, str(home / name) if name else str(home))
        child = test_errand.Child(home, stub=False)
    child.until(lambda h: h["errand"] == "up")
    turn = threading.Lock()

    def say(name, args):
        with turn:
            return child.end(child.do(name, args))[1:]
    road.say = say
    child.home = home
    yield child
    child.stop()
    shutil.rmtree(home, ignore_errors=True)



REAL_START = sessguard.proc_start


def _reg(worker, pid, kind="bg", sock="", **more):
    (worker.home / "claude-sessions" / f"{A[:8]}.json").write_text(json.dumps(
        {"pid": pid, "sessionId": A, "jobId": A[:8], "kind": kind, "procStart": REAL_START(pid), "messagingSocketPath": sock, **more}))


def test_작업자의_터미널_세션은_거기서_안_꺼진다(worker, road, conn, still):
    """거울이 아직 `bg` 라고 하는 사이 사람이 터미널에서 열었다."""
    far(conn, far_row(A))
    _reg(worker, os.getpid(), kind="interactive")
    assert STOP(A[:8]) == (False, dispatch.TERMINAL_KEEP) and works(conn)[0][1] == "failed"


def test_글은_작업자가_제_값으로_한_번_채운다(worker, road, conn, monkeypatch):
    path = str(worker.home / "s.sock")
    far(conn, far_row(A, sock=path))
    _reg(worker, os.getpid(), sock=path)
    got = []
    with socket.socket(socket.AF_UNIX) as ear:
        ear.bind(path)
        ear.listen(1)

        def hear():
            c = ear.accept()[0]
            with c:
                got.append(c.makefile().readline())
        t = threading.Thread(target=hear)
        t.start()
        assert dispatch.post_chat(peersock.lookup(A)["sock"], "{wd_bin}/x {{wd_bin}}") is None
        t.join(5)
    said = json.loads(got[0])["message"]["content"]
    assert said.endswith("/x {wd_bin}") and said.count("{wd_bin}") == 1


def test_표식의_셋째_칸은_작업자의_기록_크기다(worker, road, conn, still):
    iid = far(conn, far_row(A, status="busy"))
    Pc("w1").put(f"session-ctl/{A}/cap", "2\n")
    d = worker.home / "projects" / "-w"
    d.mkdir()
    (d / f"{A}.jsonl").write_text("x" * 777)
    _reg(worker, os.getpid(), status="busy")
    rid = _stop(conn, iid)[1]["id"]
    assert (worker.home / "ctl" / A / "stop").read_text() == f"{rid} - 777\n"
    assert sessionctl.release(conn, A) is True and not (worker.home / "ctl" / A / "stop").exists()


def test_작업자에서_이미_도는_세션은_또_안_띄운다(worker, road, conn, still):
    """거울에 아직 없는, 방금 뜬 세션이다. 산 세션에 `--resume` 을 쓰면 기록 없는 사본이 뜬다."""
    far(conn)
    _reg(worker, os.getpid())
    got = RESUME(A, "글", "/w")
    assert isinstance(got, dispatch.Awake) and "이미" in got[1] and works(conn)[0][1] == "refused"


def test_작업자의_프로세스만_끝난다(worker, road, conn):
    p = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        far(conn, far_row(A, pid=p.pid, proc_start=REAL_START(p.pid)))
        row = sessguard.registry_rows()[0]
        threading.Thread(target=p.wait, daemon=True).start()
        assert forcerelay._end(row, forcerelay.Deps()) == "" and p.wait(5) == -signal.SIGTERM
    finally:
        with contextlib.suppress(ProcessLookupError):
            p.kill()
