"""터미널의 콘솔 쪽 길(`termdoor`, 이슈 #20898) — 진짜 지킴이와 진짜 `bash` 에 브라우저 흉내(`termpeer.Peer`)로 붙는다. 유닛은 띄우지 않는다.

`_launch` 만 자식 프로세스로 갈아 끼운다. 셸은 임시 HOME 에서 돈다(대화형 `bash` 가 사람의 `~/.bash_history` 를 자른 적이 있다). 기다릴 때는 시간이
아니라 상태를 보고, 시한은 시계(`box.skew`)를 밀어 잰다. 끝날 때마다 셸의 세션에 남은 프로세스가 없는지 센다."""
import contextlib
import json
import os
import shutil
import signal
import subprocess
import threading
import time
import types

import pytest

import config
import console
import defaults
import factory_view
import pcs
import settings_page
import termdoor
import termhosts
import termkeys
import tracker
from helpers import relay_request
from termpeer import LIMIT, Peer, direct, short_dir, wait
from test_door_gate import _oplog, door, stand  # noqa: F401 — 픽스처
from test_termhold import children, in_session
from test_termkeys import clock, gate, term  # noqa: F401 — 픽스처

LATER, CROWD_S = termdoor._later, termdoor.CROWD_S
SHELL = "#!/bin/sh\nexec bash --norc --noprofile\n"


def _db(fn):
    with contextlib.closing(tracker.connect()) as conn:
        return fn(conn)


def put(key, value):
    _db(lambda c: defaults.put(c, key, value))


def logs():
    return _db(lambda c: [dict(r) for r in c.execute("SELECT pc, dev, dev_label, way, closed, why FROM term_log ORDER BY id")])


def allow(label="노트북", way="direct"):
    key = os.urandom(32)
    return termkeys._add(key, label, way)["id"], key


class Box:
    """켜진 기능, 허락한 기기 하나, PC `here`(이 PC)와 `far`(ssh 로 가는 척하는 셸)."""

    def __init__(self, tmp_path, monkeypatch):
        self.tmp, self.mp, self.procs, self.units, self.skew, self.sids = tmp_path, monkeypatch, [], [], 0.0, set()
        self.dev, self.key = allow()
        self.slow = None            # 띄우기를 세워 둘 때의 `threading.Event`

    def script(self, name, text=SHELL):
        p = self.tmp / name
        p.write_text(text, encoding="utf-8")
        p.chmod(0o755)
        return str(p)

    def launch(self, argv, unit):
        self.units.append(unit)
        if self.slow:
            assert self.slow.wait(LIMIT)
        self.procs.append(subprocess.Popen(argv, stdin=subprocess.DEVNULL, cwd=self.tmp))
        return True

    def peer(self, **kw):
        return Peer(self.dev, self.key, **kw)

    def live(self):
        return [p for p in self.procs if p.poll() is None]

    def holder(self, pc="here"):
        got = termdoor._ask(pc)
        if got:
            self.sids.add(got["pid"])
        return got

    def crash(self):
        """콘솔이 죽고 다시 떴다 — 메모리의 것만 사라진다."""
        for ch in termdoor._all():
            termdoor._shut(ch)
        termdoor._seated.clear()
        termdoor._changed()

    def stop(self):
        if self.slow:
            self.slow.set()
        self.crash()
        for p in self.procs:
            self.sids |= children(p.pid)
            if p.poll() is None:
                p.terminate()
        for p in self.procs:
            try:
                p.wait(LIMIT)
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait()
        stop = time.monotonic() + 5
        while any(map(in_session, self.sids)) and time.monotonic() < stop:
            time.sleep(0.02)
        left = [pid for s in self.sids for pid in in_session(s)]
        for pid in left:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        for t in [t for t in threading.enumerate() if t.name.startswith("term-")]:
            t.join(LIMIT)
            assert not t.is_alive(), t.name
        assert not left, "셸이 남았다"


@pytest.fixture
def short_run():
    with short_dir() as d:
        yield d


@pytest.fixture
def box(tmp_path, short_run, monkeypatch):
    home, run = tmp_path / "home", short_run
    home.mkdir()
    for k, v in (("HOME", home), ("XDG_STATE_HOME", home), ("XDG_RUNTIME_DIR", run), ("HISTFILE", "/dev/null"), ("LESSHISTFILE", "-"), ("WATCHDOG_TERM", "1")):
        monkeypatch.setenv(k, str(v))
    put("term.on", "1")
    b = Box(tmp_path, monkeypatch)
    monkeypatch.setattr(termdoor, "_launch", b.launch)
    monkeypatch.setattr(termdoor, "_clock", lambda: time.monotonic() + b.skew)
    monkeypatch.setattr(termdoor, "WAIT_S", 1)
    monkeypatch.setattr(termdoor, "TICK_S", 0.02)
    monkeypatch.setattr(termdoor, "_listed", None)
    shell = b.script("shell")
    monkeypatch.setattr(termhosts, "_login_shell", lambda: shell)
    monkeypatch.setattr(config, "PC_SSH_BIN", b.script("ssh"))
    base = {"slots": "1", "jobs": "run", "session_slots": "0", "on_mode": "always", "rank": "1", "only_on_net": "", "wd_dir": ""}
    _db(lambda c: pcs.add(c, pcs.validate({**base, "name": "here", "ssh": "local"}), time.time()))
    _db(lambda c: pcs.add(c, pcs.validate({**base, "name": "far", "ssh": "user@far.example", "rank": "2"}), time.time()))
    yield b
    b.stop()


# ── 열고 치고 읽고 닫기 ─────────────────────────────────────────────────────

def test_open_type_read_end(box):
    p = box.peer()
    on = p.attach("here", cols=101, rows=33)
    assert (on["pc"], on["fresh"], on["seq"], on["at"], on["keep"]) == ("here", True, 0, 0, 30) and on["host"] and on["since"] > 0
    p.key(1, "stty size; echo a$((40+2))b\r")
    p.sees("33 101")
    p.sees("a42b")
    assert p.hears("ack")["n"] == 1
    row = {"pc": "here", "dev": box.dev, "dev_label": "노트북", "way": "direct"}
    assert [{k: r[k] for k in row} for r in logs()] == [row] and logs()[0]["closed"] == ""
    assert termdoor.shells() == [{"pc": "here", "since": on["since"], "dev": box.dev, "dev_label": "노트북", "quiet": termdoor.shells()[0]["quiet"], "viewing": True}]
    assert box.units[0].startswith("watchdog-term-")
    p.send(t="end")
    assert p.hears("end") == {"t": "end", "why": "user"}
    wait(lambda: logs()[0]["why"] == "user" and logs()[0]["closed"], "연 기록이 닫힘")
    wait(lambda: termdoor.shells() == [] and not box.live(), "셸이 없음")
    assert not termdoor._files("")
    p.pull()
    assert p.code == 410 and p.send(t="beat") == 410


def test_shell_exit_closes_log(box):
    p = box.peer()
    p.attach("here")
    p.key(1, "exit\r")
    assert p.hears("end")["why"] == "exit"
    wait(lambda: logs()[0]["why"] == "exit", "연 기록이 닫힘")


def test_size_and_touch_reach_the_shell(box):
    p = box.peer()
    p.attach("here")
    assert p.send(t="size", cols=77, rows=22) == 200 and p.send(t="touch") == 200 and p.send(t="모르는 것") == 200
    p.key(1, "stty size\r")
    p.sees("22 77")


def test_lost_reply_types_once(box):
    p = box.peer()
    p.attach("here")
    p.num += 1
    frame = p.seal(p.num, t="key", n=1, d="echo x$((1+1))y\r")
    assert [p.raw(frame) for _ in range(3)] == [200] * 3
    p.key(2, "echo done$((2+1))\r")
    p.sees("done3")
    assert p.out.count(b"x2y") == 1 and box.holder()["seq"] == 2


def test_new_door_attaches_same_shell(box):
    a = box.peer()
    on = a.attach("here")
    a.key(1, "echo one$((1+0))\r")
    a.sees("one1")
    a.key(2, "echo two$((1+1))\r")
    a.sees("two2")
    pid = box.holder()["pid"]
    box.crash()
    wait(lambda: box.holder()["viewer"] is None, "지킴이가 떠난 것을 앎")
    b = box.peer(win=a.win)
    b.out, b.at = a.out, a.at
    again = b.attach("here", at=a.at, again=True)
    assert (again["fresh"], again["seq"], again["since"], again["at"]) == (False, 2, on["since"], a.at)
    b.key(3, "echo three$((1+2))\r")
    b.sees("three3")
    assert b.cuts == 0 and b.out.count(b"one1") == b.out.count(b"two2") == 1
    assert box.holder()["pid"] == pid and len(box.procs) == 1 and len(logs()) == 1


# ── 첫 글과 번호 ────────────────────────────────────────────────────────────

def test_first_frame_must_open(box):
    p = Peer(box.dev, os.urandom(32))
    assert p.open() == 200 and p.first("here") == 410
    p.pull()
    assert p.code == 410 and box.units == [] and termdoor._all() == []


def test_first_frame_must_come_in_10s(box):
    p = box.peer()
    assert p.open() == 200
    box.skew = 11
    assert p.first("here") == 410 and box.units == []


@pytest.mark.parametrize("m", [{"t": "key", "n": 1, "d": "x"}, {"t": "attach", "pc": 3, "cols": 80, "rows": 24}, {"t": "attach", "pc": "here", "cols": 0, "rows": 24},
                               {"t": "attach", "pc": "here", "cols": True, "rows": 24}, {"t": "attach", "pc": "here"}])
def test_odd_first_frame_closes(box, m):
    p = box.peer()
    assert p.open() == 200 and p.send(**m) == 410 and box.units == [] and termdoor._all() == []


def test_old_and_skipped_numbers_close_channel(box):
    for bad in ("old", "skip", "torn"):
        p = box.peer()
        p.attach("here")
        one, two = p.seal(2, t="beat"), p.seal(3, t="beat")
        assert p.raw(one) == p.raw(two) == 200
        assert p.raw({"old": one, "skip": p.seal(5, t="beat"), "torn": two[:-1] + b"?"}[bad]) == 410
        assert p.raw(p.seal(4, t="beat")) == 410, "닫힌 채널은 맞는 글도 안 받는다"
        wait(lambda: box.holder()["viewer"] is None, "지킴이 연결도 끊김")
    assert len(box.procs) == 1


def test_down_resends_same_bytes(box):
    p = box.peer()
    p.attach("here")
    p.key(1, "echo a$((1+1))b\r")
    p.sees("a2b")
    had = p.got
    p.key(2, "echo c$((1+2))d\r")
    first = []
    while not first:
        first = p.pull(had)
    again = p.pull(had)
    assert again[:len(first)] == first
    p.sees("c3d")
    p.pull()
    code, _b = p.ask("GET", f"/term/down/{p.ch}?after=0")
    assert code == 410, "받았다고 한 글은 더 안 쥔다"
    assert p.ask("GET", f"/term/down/{p.ch}?after=9999")[0] == 410
    assert p.send(t="beat") == 200, "늦게 온 옛 요청이 채널을 닫지는 않는다"


def test_unknown_channel_is_gone(box):
    assert termdoor.up("x" * 32, b"?", relay=False) == termdoor.GONE and termdoor.down("x" * 32, 0, relay=False)[0] == 410


# ── 겹침 ───────────────────────────────────────────────────────────────────

def _both(*fns):
    got = [None] * len(fns)

    def run(i, f):
        got[i] = f()
    ts = [threading.Thread(target=run, args=(i, f)) for i, f in enumerate(fns)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(LIMIT)
    return got


def test_two_opens_make_one_shell(box):
    ps = [box.peer() for _ in range(4)]
    assert [p.open() for p in ps] == [200] * 4
    assert _both(*[lambda p=p: p.first("here") for p in ps]) == [200] * 4
    ons = [p.hears("on") for p in ps]
    assert len(box.procs) == 1 and len({o["since"] for o in ons}) == 1 and sum(o["fresh"] for o in ons) == 1
    assert len(logs()) == 1


def test_first_frame_sent_twice_while_launching(box):
    """붙는 사이에 답을 잃고 같은 글을 다시 보낸다 — 둘째는 첫째를 기다렸다가 같은 답을 받는다."""
    box.slow = threading.Event()
    p = box.peer()
    assert p.open() == 200
    p.num = 1
    frame = p.seal(1, t="attach", pc="here", new=True, at=None, cols=80, rows=24, win=p.win)
    box.mp.setattr(termdoor, "LAUNCH_S", LIMIT)
    got = []
    ts = [threading.Thread(target=lambda: got.append(p.raw(frame))) for _ in range(2)]
    for t in ts:
        t.start()
    wait(lambda: box.units, "띄우는 중")
    box.slow.set()
    for t in ts:
        t.join(LIMIT)
    assert got == [200, 200] and len(box.procs) == 1 and p.hears("on")["fresh"]


def test_close_wakes_a_waiting_down(box):
    box.mp.setattr(termdoor, "WAIT_S", LIMIT)
    p = box.peer()
    p.attach("here")
    p.until(lambda: p.out, "첫 화면")
    ch, got = termdoor._find(p.ch), []

    def hang():                                 # 셸의 첫 글이 나뉘어 오면 200 으로 먼저 돌아온다 — 닫힐 때까지 이어 기다린다
        while not got or got[-1] == 200:
            got.append(termdoor.down(p.ch, ch.sent, relay=False)[0])

    t = threading.Thread(target=hang)
    t.start()
    wait(lambda: ch.calls > 1 and not ch.todo and ch.cond._waiters, "기다리는 중")
    termdoor._shut(ch)
    t.join(LIMIT)
    assert got and got[-1] == 410 and not t.is_alive()


def test_newer_down_sends_the_older_home(box):
    """화면이 끊은 요청의 스레드가 20초씩 남지 않는다."""
    box.mp.setattr(termdoor, "WAIT_S", LIMIT * 2)
    box.mp.setattr(termdoor, "FIRST_S", LIMIT * 2)
    p = box.peer()
    assert p.open() == 200
    ch, got = termdoor._find(p.ch), []
    ts = [threading.Thread(target=lambda i=i: got.append((i, termdoor.down(p.ch, 0, relay=False)))) for i in range(2)]
    ts[0].start()
    wait(lambda: ch.cond._waiters, "기다리는 중")
    ts[1].start()
    wait(lambda: got, "앞의 것이 돌아감")
    assert got == [(0, (200, b""))] and ts[1].is_alive()
    termdoor._shut(ch)
    ts[1].join(LIMIT)
    assert got[1][1][0] == 410


def test_fourth_waiting_down_of_a_device_is_short(box):
    """직접 주소(HTTP/1.0)에서 브라우저의 연결은 여섯이다 — 보이는 창마다 20초씩 쥐면 글쇠를 보낼 연결이 없다."""
    assert (termdoor.CROWD, CROWD_S) == (3, 2)
    box.mp.setattr(termdoor, "WAIT_S", LIMIT * 2)
    box.mp.setattr(termdoor, "CROWD_S", 0.05)
    box.mp.setattr(termdoor, "FIRST_S", LIMIT * 2)
    dev, key = allow("내 폰")
    got, ts = [], []

    def hold(p, relay=False):
        assert p.open() == 200
        ts.append(threading.Thread(target=lambda: got.append(termdoor.down(p.ch, 0, relay=relay))))
        ts[-1].start()
        wait(lambda: termdoor._find(p.ch).cond._waiters, "기다리는 중")
    for _ in range(4):                          # 중계는 연결 하나에 여럿이 함께 가고, 다른 기기는 다른 브라우저다
        hold(box.peer(relay=True), True)
    for _ in range(3):
        hold(Peer(dev, key))
    for _ in range(3):
        hold(box.peer())
    assert got == [] and all(t.is_alive() for t in ts)
    p = box.peer()
    assert p.open() == 200 and termdoor.down(p.ch, 0, relay=False) == (200, b"")
    assert got == [] and all(t.is_alive() for t in ts), "앞의 셋은 그대로 기다린다"
    for ch in termdoor._all():
        termdoor._shut(ch)
    for t in ts:
        t.join(LIMIT)
    assert [code for code, _b in got] == [410] * 10


def test_silent_channel_lets_go_of_the_shell(box):
    """`up`·`down` 이 150초 없으면 지킴이 연결도 끊긴다 — 안 끊으면 `keep` 이 안 흐른다."""
    p = box.peer()
    p.attach("here")
    assert box.holder()["viewer"]["dev"] == box.dev
    box.skew += 100
    assert p.send(t="beat") == 200
    box.skew += 100
    assert p.send(t="beat") == 200, "알린 때부터 다시 잰다"
    box.skew += 151
    wait(lambda: box.holder()["viewer"] is None, "보는 창이 아니게 됨")
    assert p.send(t="beat") == 410 and termdoor.shells()[0]["viewing"] is False


def test_hidden_window_keeps_last_256k(box):
    """`down` 을 안 거는 창 — 쌓인 글은 오래된 것부터 버리고 번호는 이어진다. 자리가 건너뛴 것으로 창이 안다."""
    p = box.peer()
    p.attach("here")
    p.until(lambda: p.out, "첫 화면")
    p.key(1, "head -c 700000 /dev/zero | tr '\\0' x; echo; echo en$((1+1))\r")
    ch = termdoor._find(p.ch)
    wait(lambda: any(b"en2" in x[2] for x in list(ch.todo) if x[0] == "o"), "끝까지 쌓임")
    assert ch.size <= termdoor.PENDING_MAX and ch.size == sum(len(x[2]) for x in ch.todo if x[0] == "o")
    p.sees("en2")
    assert p.cuts == 1 and len(p.out) >= termdoor.PENDING_MAX - 1000 and p.send(t="beat") == 200


# ── 넘겨받기 ───────────────────────────────────────────────────────────────

def test_takeover_says_who_and_reconnect_does_not_steal(box):
    a = box.peer()
    a.attach("here")
    dev, key = allow("내 폰", "domain")
    b = Peer(dev, key, relay=True)
    assert b.attach("here")["fresh"] is False
    assert a.send(t="key", n=1, d="echo no\r") == 200, "410 이면 창이 끊긴 줄 알고 도로 뺏는다"
    assert a.hears("taken") == {"t": "taken", "by": "내 폰"}
    c = box.peer(win=a.win)
    assert c.open() == 200 and c.first("here", at=a.at, again=True) == 200
    assert c.hears("taken")["by"] == "내 폰" and box.holder()["viewer"]["dev"] == dev
    d = box.peer(win=a.win)
    assert d.attach("here")["seq"] == 0, "사람이 가져오면 된다"
    assert b.hears("taken")["by"] == "노트북"
    assert [(r["dev"], r["way"]) for r in logs()] == [(box.dev, "direct"), (dev, "domain"), (box.dev, "direct")]
    assert termdoor.end("here", "user") is True
    assert [r["why"] for r in logs()] == ["taken", "taken", "user"]


def test_takeover_closes_the_earlier_row(box):
    """셸 하나를 두 기기가 함께 연 것으로 보이지 않게 — 넘겨받으면 앞 줄을 그때 닫는다. 같은 기기가 다시 이은 것은 새 줄도 닫기도 아니다."""
    a = box.peer()
    a.attach("here")
    dev, key = allow("내 폰", "domain")
    b = Peer(dev, key, relay=True)
    b.attach("here")
    assert [(r["dev"], r["why"], bool(r["closed"])) for r in logs()] == [(box.dev, "taken", True), (dev, "", False)]
    first = logs()[0]
    box.crash()                                                         # 콘솔이 다시 떠도 쥔 기기의 줄에 이어 적는다
    c = Peer(dev, key, relay=True, win=b.win)
    assert c.open() == 200 and c.first("here", at=b.at, again=True) == 200 and c.hears("on")
    termdoor.reap()
    assert len(logs()) == 2 and logs()[1]["closed"] == ""
    box.peer(win=a.win).attach("here")                                  # 도로 가져온다
    assert [(r["dev"], r["why"]) for r in logs()] == [(box.dev, "taken"), (dev, "taken"), (box.dev, "")]
    box.peer().attach("here")                                           # 같은 기기의 다른 창
    box.peer().attach("far")                                            # 다른 PC 의 줄은 안 건드린다
    assert [(r["pc"], r["why"]) for r in logs()] == [("here", "taken"), ("here", "taken"), ("here", ""), ("far", "")]
    assert termdoor.end("here", "user") is True
    assert [r["why"] for r in logs()] == ["taken", "taken", "user", ""] and logs()[0] == first


def test_end_says_which_shells_did_not_end(box):
    """답을 안 하는 지킴이의 셸은 끝났는지 모른다 — 그 PC 를 돌려준다. 끝난 것과 다른 기기가 넘겨받은 것은 안 센다."""
    box.mp.setattr(termdoor, "ASK_S", 0.3)
    box.mp.setattr(termdoor, "KILL_S", 0.5)
    dev, key = allow("내 폰")
    box.peer().attach("here")
    box.peer().attach("far")
    Peer(dev, key).attach("far")
    held = box.procs[0]
    box.holder(), box.holder("far")
    os.kill(held.pid, signal.SIGSTOP)
    try:
        assert termdoor.end_device(box.dev) == ["here"] and logs()[0]["closed"] == ""
        assert [s["pc"] for s in termdoor.shells()] == ["far"]
        assert termdoor.end("here", "user") is False
        assert termdoor.end_all("off") == ["here"]
        assert {r["pc"]: r["why"] for r in logs()} == {"here": "", "far": "off"}
    finally:
        os.kill(held.pid, signal.SIGCONT)
    box.mp.setattr(termdoor, "KILL_S", 10)
    assert termdoor.end_all("off") == [] and termdoor.end_device(dev) == []
    wait(lambda: not box.live() and not [r for r in logs() if not r["closed"]], "다 닫힘")


def test_only_a_reconnect_of_the_same_window_resumes(box):
    """`at` 은 같은 셸을 그리던 창이 저절로 다시 이을 때만 쓴다 — 셸이 바뀌었을 수 있으면 처음부터 준다."""
    a = box.peer()
    a.attach("here")
    a.key(1, "echo a$((1+1))b\r")
    a.sees("a2b")
    b = box.peer()
    assert b.attach("here", at=a.at)["at"] == 0
    b.sees("a2b")
    assert termdoor.end("here", "user")
    join = termdoor._join
    box.mp.setattr(termdoor, "_join", lambda *_a: (None, None))
    c = box.peer()
    assert c.open() == 200 and c.first("here") == 200 and c.hears("fail")["why"] == "launch"
    box.mp.setattr(termdoor, "_join", join)
    assert box.holder()["last"] is None, "아무도 안 붙은 새 셸"
    d = box.peer(win=b.win)
    assert d.open() == 200 and d.first("here", at=3, again=True) == 200 and d.hears("taken")["by"] == ""
    assert box.peer().attach("here")["at"] == 0


def test_reconnect_to_an_ended_shell_says_why(box):
    a = box.peer()
    a.attach("here")
    box.crash()
    assert termdoor._kill("here", "keep") is True
    b = box.peer(win=a.win)
    assert b.open() == 200 and b.first("here", at=5, again=True) == 200
    assert b.hears("end")["why"] == "keep" and len(box.procs) == 1 and logs()[0]["why"] == "keep"
    c = box.peer(win=a.win)
    assert c.open() == 200 and c.first("here", at=5, again=True) == 200
    assert c.hears("end")["why"] == "keep", "끝 파일이 없어진 뒤에도 같은 까닭"


def test_new_ends_the_old_shell(box):
    a, b = box.peer(), box.peer()
    a.attach("here")
    pid = box.holder()["pid"]
    on = b.attach("here", new=True)
    assert on["fresh"] and box.holder()["pid"] != pid and a.hears("end")["why"] == "user"
    assert [r["why"] for r in logs()] == ["user", ""]


def test_ninth_shell_is_refused_with_oldest(box):
    for i in range(9):
        _db(lambda c, i=i: termhosts.save(c, {"name": f"s{i}", "kind": "linux", "host": f"s{i}.example", "port": "", "user": "", "memo": ""}, time.time()))
    ps = [box.peer() for _ in range(8)]
    assert all(p.attach(f"s{i}")["fresh"] for i, p in enumerate(ps))
    real = termdoor._asks
    box.mp.setattr(termdoor, "_asks", lambda: [{**a, "quiet": 500.0 if termdoor._pc_of(a) == "s3" else 1} for a in real()])
    q = box.peer()
    assert q.open() == 200 and q.first("s8") == 200
    assert q.hears("full") == {"t": "full", "pc": "s3", "quiet": 500} and len(box.procs) == 8
    assert box.peer().attach("s3")["fresh"] is False, "산 셸에 붙는 것은 된다"
    assert box.peer().attach("s2", new=True)["fresh"] is True, "갈아 여는 것도 된다"
    assert termdoor.end("s0", "user") and box.peer().attach("s8")["fresh"] is True


def test_seats_hold_when_opened_together(box):
    """서로 다른 PC 를 한꺼번에 열어도 상한을 안 넘는다."""
    for i in range(5):
        _db(lambda c, i=i: termhosts.save(c, {"name": f"s{i}", "kind": "linux", "host": f"s{i}.example", "port": "", "user": "", "memo": ""}, time.time()))
    box.mp.setattr(termdoor, "SHELLS_MAX", 2)
    ps = [box.peer() for _ in range(5)]
    assert all(p.open() == 200 for p in ps)
    _both(*[lambda p=p, i=i: p.first(f"s{i}") for i, p in enumerate(ps)])
    said = [p.until(lambda p=p: [m["t"] for m in p.msgs if m["t"] in ("on", "full")])[0] for p in ps]
    assert sorted(said) == ["full"] * 3 + ["on"] * 2 and termdoor._seated == set()


# ── 끄기, 끊기, 시한 ────────────────────────────────────────────────────────

def test_off_ends_shells_and_404(box, term):  # noqa: F811
    p = box.peer()
    p.attach("here")
    put("term.on", "0")
    assert p.hears("end")["why"] == "off"
    wait(lambda: not box.live() and logs()[0]["why"] == "off", "셸이 닫힘")
    assert p.open() == 404
    tok = {"X-Watchdog-Token": term.page}
    for method, path in (("POST", "/term/open"), ("POST", "/term/up/" + "a" * 32), ("GET", "/term/down/" + "a" * 32), ("GET", "/term/down/x?after=no")):
        assert term.door.ask(method, path, {**tok, "Cookie": term.cookie, "Content-Type": "application/json"}, "{}" if method == "POST" else None).code == 404


def _save_form(key, value):
    settings_page.handle_save({defaults.form_name(key): [value]})


def _save_live(key, value):
    assert settings_page.handle_save({defaults.form_name(key): [value], settings_page.LIVE_MARKER[0]: [settings_page.LIVE_MARKER[1]]})[0] == 204


@pytest.mark.parametrize("save", [_save_form, _save_live, lambda k, v: put(k, v)], ids=["폼", "바로 남기기", "put"])
def test_every_save_path_turns_off(box, save):
    box.peer().attach("here")
    save("term.on", "0")
    wait(lambda: not box.live(), "셸이 닫힘")


@pytest.mark.parametrize("save", [_save_form, _save_live, lambda k, v: put(k, v)], ids=["폼", "바로 남기기", "put"])
def test_every_save_path_closes_an_open_gate(box, save):
    """셸이 하나도 없어도 — 안 닫으면 끈 뒤에 다시 켰을 때 앞서 연 받기가 살아 있다."""
    termkeys.GATE.open()
    save("term.on", "0")
    wait(lambda: not termkeys.GATE.state()["open"], "받기가 닫힘")


def test_follow_team_turns_off(box):
    """「팀 기본값 따르기」·「공장값으로」는 값 행을 지운다 — 공장값이 끔이다."""
    box.peer().attach("here")
    _db(lambda c: defaults.follow_team(c, "term.on"))
    wait(lambda: not box.live(), "셸이 닫힘")
    assert "follow_team" in vars(defaults) and "defaults.follow_team" in open(factory_view.__file__, encoding="utf-8").read()


def test_no_other_way_to_write_these_settings():
    """설정 행을 직접 쓰는 자리가 `term.` 를 쓰면 셸이 모른다."""
    root = os.path.dirname(os.path.abspath(console.__file__))
    bad = []
    for f in sorted(os.listdir(root)):
        if f.endswith(".py"):
            with open(os.path.join(root, f), encoding="utf-8") as h:
                bad += [f"{f}:{i}" for i, line in enumerate(h, 1) if "term." in line and ("setting_set(" in line or "INTO setting" in line)]
    assert bad == []


def test_changed_limits_reach_live_shells(box):
    box.peer().attach("here")
    told = []
    real = termdoor._talk
    box.mp.setattr(termdoor, "_talk", lambda s, m, *a: (told.append(m) if m["op"] == "set" else None) or real(s, m, *a))
    put("term.keep_min", "10")
    wait(lambda: {"op": "set", "keep": 10, "idle": 60} in told, "keep")
    put("term.idle_min", "0")
    wait(lambda: {"op": "set", "keep": 10, "idle": 0} in told, "idle")


def test_off_while_launching_leaves_no_shell(box):
    box.slow = threading.Event()
    p = box.peer()
    assert p.open() == 200
    t = threading.Thread(target=lambda: p.first("here"))
    t.start()
    wait(lambda: box.units, "띄우는 중")
    put("term.on", "0")
    wait(lambda: termdoor._all() == [], "채널이 먼저 닫힘")
    box.slow.set()
    t.join(LIMIT)
    wait(lambda: box.procs and not box.live(), "셸이 닫힘")
    wait(lambda: not termdoor._files(".s"), "소켓이 없음")


def test_off_reaches_a_shell_that_lost_its_channel_while_launching(box):
    """채널도 소켓도 없고 띄우는 자리만 있다 — 끄기가 그것도 기다렸다가 닫는다."""
    box.slow = threading.Event()
    p = box.peer()
    assert p.open() == 200
    t = threading.Thread(target=lambda: p.first("here"))
    t.start()
    wait(lambda: box.units, "띄우는 중")
    termdoor._shut(termdoor._find(p.ch))
    assert termdoor._all() == [] and not termdoor._files(".s") and termdoor._seated == {"here"}
    put("term.on", "0")
    box.slow.set()
    t.join(LIMIT)
    wait(lambda: box.procs and not box.live(), "셸이 닫힘")
    wait(lambda: not termdoor._files(".s"), "소켓이 없음")


def test_dead_channel_launches_nothing(box):
    """자리를 맡기 앞에 채널이 버려졌으면 안 띄운다 — 그때 끄면 채널도 자리도 안 보인다."""
    p = box.peer()
    assert p.open() == 200
    ch, real = termdoor._find(p.ch), termdoor._command
    box.mp.setattr(termdoor, "_command", lambda pc: termdoor._shut(ch) or real(pc))
    assert p.first("here") == 410 and box.units == [] and termdoor._seated == set()


def test_drop_device_ends_only_what_it_holds(box):
    dev, key = allow("내 폰")
    mine = box.peer()
    mine.attach("here")
    box.peer().attach("far")                # 이 기기가 열었지만 폰이 넘겨받았다 — 이제 폰의 것이다
    other = Peer(dev, key)
    other.attach("far")
    idle = box.peer()
    assert idle.open() == 200
    assert termkeys._dropped(box.dev)[0] == 200
    assert mine.hears("end")["why"] == "device"
    assert idle.first("here") == 410 and box.peer().open() == 403
    assert [s["pc"] for s in termdoor.shells()] == ["far"] and other.send(t="beat") == 200
    assert {r["pc"]: r["why"] for r in logs()} == {"here": "device", "far": ""}
    assert termkeys._dropped(box.dev) == termkeys.NO_DEVICE
    assert termkeys.api("off", {}, trusted=True) == (200, {"dropped": 1})
    assert other.hears("end")["why"] == "device" and termdoor.shells() == []


def test_drop_while_launching_leaves_no_shell(box):
    box.slow = threading.Event()
    p = box.peer()
    assert p.open() == 200
    t = threading.Thread(target=lambda: p.first("here"))
    t.start()
    wait(lambda: box.units, "띄우는 중")
    d = threading.Thread(target=lambda: termkeys._dropped(box.dev))
    d.start()
    wait(lambda: termdoor._all() == [], "채널이 먼저 닫힘")
    box.slow.set()
    t.join(LIMIT)
    d.join(LIMIT)
    assert not termdoor._files(".s")
    wait(lambda: not box.live(), "셸이 닫힘")


def test_domain_off_refuses_relay_only(box):
    far = box.peer(relay=True)
    far.attach("here")
    near = box.peer()
    near.attach("far")
    put("term.domain", "0")
    assert far.send(t="beat") == 403
    wait(lambda: not [ch for ch in termdoor._all() if ch.relay], "도메인의 채널이 닫힘")
    assert far.open() == 403 and far.said == {"why": "domain"}
    assert near.send(t="beat") == 200 and box.peer().open() == 200
    assert {s["pc"] for s in termdoor.shells()} == {"here", "far"}, "셸은 산다"


def test_domain_off_refuses_even_when_the_sweep_failed(box, term):  # noqa: F811
    """훑기는 한 번뿐이다 — 그것이 터져도 도메인으로 온 `up`·`down` 은 그 자리에서 거절하고 셸도 놓는다. 콘솔의 입구를 지난다."""
    tok = {"X-Watchdog-Token": term.page, "Content-Type": "application/octet-stream"}

    def far(method, path, body=b""):
        code, _head, data = relay_request(term.srv, method, path, tok, body)
        return code, data
    typing, reading, near = box.peer(ask=far), box.peer(ask=far), box.peer()
    for p, pc in ((typing, "here"), (reading, "far")):
        p.attach(pc)
    assert near.open() == 200
    box.mp.setattr(termdoor, "_follow", lambda: None)
    put("term.domain", "0")
    no = (403, {"why": "domain"})
    code, got = far("POST", f"/term/up/{typing.ch}", typing.seal(typing.num + 1, t="key", n=1, d="echo no\r"))
    assert (code, json.loads(got)) == no
    code, got = far("GET", f"/term/down/{reading.ch}?after={reading.got}")
    assert (code, json.loads(got)) == no
    for pc in ("here", "far"):
        wait(lambda pc=pc: box.holder(pc)["viewer"] is None, "지킴이 연결도 끊김")
    assert box.holder()["seq"] == 0 and near.first("here") == 200 and near.hears("on")


def test_unknown_device_and_odd_bodies(box):
    p = Peer("99", box.key)
    assert p.open() == 403 and p.said == {"why": "device"}
    for body in (b"", b"[]", b"{}", b'{"dev": 1, "pub": "", "n": ""}', b'{"dev": "1", "pub": "%", "n": ""}', b'{"dev": "1", "pub": "", "n": ""}', b"\xff"):
        assert termdoor.open_(body, relay=False)[0] == 400
    assert termdoor._all() == []


def test_channels_are_bounded(box):
    box.mp.setattr(termdoor, "CHANS_MAX", 3)
    a = box.peer()
    a.attach("here")
    ps = [box.peer() for _ in range(6)]
    assert all(p.open() == 200 for p in ps)
    assert len(termdoor._all()) == 3 and a.send(t="beat") == 200 and ps[-1].first("far") == 200


# ── 안 닿음, 못 여는 곳 ─────────────────────────────────────────────────────

@pytest.mark.parametrize("wait_s", ["", "sleep 0.3; "])
def test_unreachable_target_says_unreach(box, wait_s):
    box.mp.setattr(config, "PC_SSH_BIN", box.script("dead", f"#!/bin/sh\n{wait_s}exit 255\n"))
    p = box.peer()
    assert p.open() == 200 and p.first("far") == 200
    assert p.hears("end")["why"] == "unreach"
    wait(lambda: [(r["pc"], r["why"]) for r in logs()] == [("far", "unreach")], "연 기록")


@pytest.mark.parametrize("rc, local, late, why", [(255, False, 5, "unreach"), (255, False, 45, "unreach"), (255, False, 46, "exit"), (255, True, 5, "exit"), (1, False, 5, "exit")])
def test_unreach_is_only_an_early_255_of_ssh(rc, local, late, why):
    assert termdoor._why({"why": "exit", "rc": rc, "at": 1000 + late, "meta": {"born": 1000, "local": local}}) == why


def test_places_without_a_terminal(box):
    _db(lambda c: termhosts.save(c, {"name": "win", "kind": "windows", "host": "win.example", "port": "", "user": "", "memo": ""}, time.time()))
    for pc in ("win", "nowhere", "../x", ""):
        p = box.peer()
        assert p.open() == 200 and p.first(pc) == 200 and p.hears("fail") == {"t": "fail", "why": "pc"}
    assert box.units == [] and logs() == []
    box.mp.setattr(termdoor, "_launch", lambda *_a: False)
    p = box.peer()
    assert p.open() == 200 and p.first("here") == 200 and p.hears("fail")["why"] == "launch"
    assert termdoor._seated == set()


# ── 기록 ───────────────────────────────────────────────────────────────────

def test_logs_and_errors_have_no_text(box, term, capfd):  # noqa: F811
    """직접 주소와 중계의 입구를 진짜로 지난다. 친 글은 셸에만 있다."""
    secret = "비밀XYZ"
    ends = []
    real = termdoor._end_of
    box.mp.setattr(termdoor, "_end_of", lambda f: ends.append(open(f, encoding="utf-8").read()) or real(f))
    tok = {"X-Watchdog-Token": term.page, "Content-Type": "application/octet-stream"}

    def near(method, path, body=b""):
        r = term.door.ask(method, path, {**tok, "Cookie": term.cookie}, body if method == "POST" else None)
        return r.code, r.body

    def far(method, path, body=b""):
        code, head, data = relay_request(term.srv, method, path, tok, body)
        assert head.get("cache-control") == "no-store" or "/down/" not in path or code != 200
        return code, data
    for ask, pc in ((near, "here"), (far, "far")):
        p = box.peer(ask=ask)
        p.attach(pc)
        p.key(1, f"echo {secret}\r")
        p.until(lambda p=p: p.out.count(secret.encode()) >= 2, "되울림과 답")
        assert secret.encode() not in b"".join(p.frames)
        ch = termdoor._find(p.ch)
        assert secret not in repr(ch)
        box.mp.setattr(termdoor, "_later", lambda _ch, m: (_ for _ in ()).throw(RuntimeError(str(m))))
        assert p.key(2, secret) == 410
        box.mp.setattr(termdoor, "_later", LATER)
        assert termdoor.end(pc, "user")
    out = capfd.readouterr()
    log = _oplog()
    assert "RuntimeError" in out.err and len(ends) == 2
    db = b"".join(open(tracker.DB_PATH + t, "rb").read() for t in ("", "-wal") if os.path.exists(tracker.DB_PATH + t))
    found = [name for name, text in (("ops.log", log), ("stderr", out.err), ("stdout", out.out), ("끝 파일", "".join(ends)), ("DB", db.decode("utf-8", "replace"))) if secret in text]
    assert found == []
    assert "/term/open" in log and "/term/up" not in log and "/term/down" not in log


def test_console_says_only_the_name(box, term, capfd):  # noqa: F811
    def boom(*_a, **_k):
        raise RuntimeError("비밀XYZ")
    box.mp.setattr(termdoor, "up", boom)
    box.mp.setattr(termdoor, "down", boom)
    tok = {"X-Watchdog-Token": term.page, "Cookie": term.cookie}
    for method, path in (("POST", "/term/up/x"), ("GET", "/term/down/x")):
        r = term.door.ask(method, path, tok, b"x" if method == "POST" else None)
        assert r.code == 500 and "RuntimeError" in r.text and "비밀XYZ" not in r.text
    assert "비밀XYZ" not in capfd.readouterr().err


def test_gate_of_the_three_routes(box, term):  # noqa: F811
    """토큰 없이는 403, 손님과 보는 사람과 표로 온 요청은 404."""
    from test_termkeys import GUEST
    import relayproto
    for method, path in (("POST", "/term/open"), ("POST", "/term/up/x"), ("GET", "/term/down/x")):
        body = "{}" if method == "POST" else None
        assert term.door.ask(method, path, {"Cookie": term.cookie}, body).code == 403
        assert term.door.ask(method, path, {"X-Watchdog-Token": "no", "Cookie": term.cookie}, body).code == 403
        for extra in (GUEST, {relayproto.H_VIEWER: GUEST[relayproto.H_VIEWER]}):
            assert relay_request(term.srv, method, path, {"X-Watchdog-Token": term.page, **extra}, b"{}" if body else b"")[0] in (403, 404)
        assert relay_request(term.srv, method, path, {"X-Watchdog-Token": term.page}, b"{}" if body else b"")[0] in (400, 410)
    assert term.door.ask("GET", "/term/down/x?after=-1", {"X-Watchdog-Token": term.page, "Cookie": term.cookie}).code == 400


def test_reap_closes_log_after_restart(box):
    """콘솔이 꺼진 사이에 셸이 끝났다 — 끝 파일이 까닭을 말한다."""
    p = box.peer()
    p.attach("here")
    box.peer().attach("far")
    box.crash()
    wait(lambda: not [t for t in threading.enumerate() if t.name == "term-read"], "읽는 스레드가 없음")
    assert termdoor._kill("here", "keep")
    assert logs()[0]["closed"] == ""
    termdoor.start()
    wait(lambda: logs()[0]["why"] == "keep", "닫힘")
    assert not termdoor._files(".end") and logs()[1]["closed"] == "", "산 셸의 줄은 그대로"
    far = next(p for p in box.procs if p.pid and termdoor._ask("far")["pid"] in children(p.pid))
    sid = termdoor._ask("far")["pid"]
    box.sids.add(sid)
    far.kill()                                      # 끝 파일도 못 남긴 죽음
    far.wait()
    with contextlib.suppress(ProcessLookupError):
        os.killpg(sid, signal.SIGKILL)
    termdoor._changed()
    assert termdoor.shells() == [] and logs()[1]["why"] == "exit"


def test_start_ends_shells_when_turned_off_meanwhile(box):
    box.peer().attach("here")
    box.mp.setattr(defaults, "AFTER", [])
    put("term.on", "0")
    assert box.live()
    termdoor.start()
    wait(lambda: not box.live(), "셸이 닫힘")


def test_other_consoles_shells_are_not_ours(box, monkeypatch, tmp_path):
    box.peer().attach("here")
    with monkeypatch.context() as m:
        m.setattr(tracker, "DB_PATH", str(tmp_path / "copy.db"))
        assert termdoor._asks() == [] and termdoor._files("") == []
        m.setattr(config, "INSTANCE", "pub")
        assert termdoor._tag().startswith("term-pub.")
        # 시험의 임시 자리는 길 수 있다 — 실제 자리의 길이를 잰다(소켓 길의 끝은 108바이트)
        m.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
        m.setattr(termdoor.os.path, "isdir", lambda _p: True)
        assert len(termdoor._sock("here").encode()) < 100
    assert len(termdoor._asks()) == 1


def test_launch_makes_its_own_unit(monkeypatch):
    got = []
    monkeypatch.setattr(termdoor.claude_run, "systemd_user_ok", lambda: True)
    monkeypatch.setattr(termdoor.subprocess, "run", lambda argv, **kw: got.append((argv, kw)) or types.SimpleNamespace(returncode=0))
    monkeypatch.setenv("WATCHDOG_TOKEN", "secret")
    assert termdoor._launch(["py", "termhold.py", "--", "sh", "-l"], "watchdog-term-ab-pub") is True
    argv = got[0][0]
    cut = argv.index("--")
    assert argv[:5] == ["systemd-run", "--user", "--collect", "--quiet", "--unit=watchdog-term-ab-pub"]
    assert "--property=KillMode=process" in argv[:cut] and "--setenv=TERM=xterm-256color" in argv[:cut] and argv[cut + 1:] == ["py", "termhold.py", "--", "sh", "-l"]
    assert "secret" not in " ".join(argv) and got[0][1]["stdin"] == subprocess.DEVNULL
    monkeypatch.setattr(termdoor.subprocess, "run", lambda *_a, **_k: types.SimpleNamespace(returncode=1))
    assert termdoor._launch(["x"], "u") is False


def test_direct_helper_covers_the_three_paths():
    assert direct(False)("GET", "/term/down/none?after=0")[0] == 410 and json.loads(direct(False)("POST", "/term/up/none")[1]) == {"why": "gone"}


_NODE = r"""
const disk = {open(){ const rq = {}; rq.result = {createObjectStore(){}, close(){}, transaction(){ const t = {objectStore: () => ({get(){ const q = {};
  queueMicrotask(() => { q.result = {id: process.env.DEV, key: devKey}; q.onsuccess(); queueMicrotask(() => t.oncomplete()); }); return q; }})}; return t; }}; queueMicrotask(() => rq.onsuccess()); return rq; }};
let devKey;
globalThis.indexedDB = disk; globalThis.WD_BASE = process.env.BASE;
globalThis.document = {querySelector: () => ({getAttribute: () => process.env.PAGE_TOKEN})};
const go = fetch; globalThis.fetch = (u, o) => go(u, {...o, headers: {...o.headers, Cookie: process.env.COOKIE}});
const say = o => process.stdout.write(JSON.stringify(o) + '\n');
(async () => {
  devKey = await crypto.subtle.importKey('raw', Buffer.from(process.env.KEY, 'hex'), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  const wire = require(process.argv[1]), dec = new TextDecoder();
  let text = '', end = 0, ch;
  // `at` 은 옛 계약의 칸이다 — 주어도 안 쓴다
  const open = () => { ch = wire.connect({pc: 'here', fresh: false, at: end, size: [91, 31]});
    ch.on('out', (at, b, cut) => { text = (cut ? '<끊김>' : text) + dec.decode(b, {stream: true}); end = at + b.length; say({text, end}); });
    ch.on('msg', m => say({msg: m})); ch.on('state', s => { say({state: s}); if (s === 'stopped' && !process.env.STAY) process.exit(0); }); };
  open();
  require('node:readline').createInterface({input: process.stdin}).on('line', l => { const m = JSON.parse(l); if (m[0] === 'open') open(); else ch[m[0]](...m.slice(1)); });
})().catch(e => { console.error(e); process.exit(1); });
"""


@contextlib.contextmanager
def browser(box, term, **env):  # noqa: F811
    """node 의 `web/termwire.js` 한 창 → (`until(잣대)` 이 맞는 줄을 줄 때까지 읽기, `do(이름, 인자…)`, 읽은 줄들)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    p = subprocess.Popen([node, "-e", _NODE, os.path.join(os.path.dirname(console.__file__), "web", "termwire.js")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, env={**os.environ, "DEV": box.dev, "KEY": box.key.hex(), "PAGE_TOKEN": term.page, "COOKIE": term.cookie,
                                                                 "BASE": f"http://127.0.0.1:{term.door.port}", **env})
    kill = threading.Timer(LIMIT, p.kill)
    kill.start()
    seen = []

    def until(pred):
        while not (seen and pred(seen[-1])):
            line = p.stdout.readline()
            assert line, "node 가 끝났다: " + p.stderr.read() + str(seen[-3:])
            seen.append(json.loads(line))

    def do(*m):
        p.stdin.write(json.dumps(m) + "\n")
        p.stdin.flush()
    try:
        yield until, do, seen
    finally:
        kill.cancel()
        p.kill()
        p.communicate()


def test_browser_channel_meets_console(box, term):  # noqa: F811
    """`web/termwire.js` 의 채널과 진짜 콘솔과 진짜 셸 — 치고, 콘솔이 채널을 잃고, 저절로 같은 셸에 이어지고, 끝낸다."""
    with browser(box, term) as (until, do, seen):
        until(lambda m: m.get("state") == "on")
        do("key", "stty size; echo 한글$((40+2))\r")
        until(lambda m: "한글42" in m.get("text", "") and "31 91" in m["text"])
        box.crash()
        until(lambda m: m.get("state") == "lost")
        until(lambda m: m.get("state") == "on")
        do("key", "echo 다시$((1+1))\r")
        until(lambda m: "다시2" in m.get("text", ""))
        text = seen[-1]["text"]
        assert text.count("한글42") == 1 and text.count("<끊김>") == 1 and text.startswith("<끊김>") and len(box.procs) == 1
        do("end")
        until(lambda m: m.get("state") == "stopped")
        assert [m["msg"] for m in seen if "msg" in m][-1] == {"t": "end", "why": "user"}


def test_taking_back_a_replaced_shell_draws_only_the_new_one(box, term):  # noqa: F811
    """넘겨준 사이에 다른 기기가 셸을 끝내고 새로 열어 더 길게 썼다 — 「여기로 가져오기」의 화면에는 새 셸의 글만 처음부터 있다."""
    with browser(box, term, STAY="1") as (until, do, seen):
        until(lambda m: m.get("state") == "on")
        do("key", "echo old$((40+2))\r")
        until(lambda m: "old42" in m.get("text", ""))
        phone = allow("내 폰")
        b = Peer(*phone)
        b.attach("here")
        until(lambda m: m.get("state") == "stopped")
        had = [m["end"] for m in seen if "end" in m][-1]
        b.send(t="end")
        assert b.hears("end")["why"] == "user"
        c = Peer(*phone)
        assert c.attach("here")["fresh"]
        c.key(1, "echo first$((1+1)); seq 3000; echo last$((1+2))\r")
        c.sees("last3")
        new = c.out.decode()
        assert c.cuts == 0 and "first2" in new and len(c.out) > had * 2
        do("open")
        until(lambda m: "last3" in m.get("text", ""))
        text = seen[-1]["text"]
        assert text.startswith("<끊김>" + new) and "old42" not in text and text.count("<끊김>") == 1
