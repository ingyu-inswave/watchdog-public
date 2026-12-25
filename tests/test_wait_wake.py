"""열어 둔 대화는 새것이 왔을 때만 도장을 다시 잰다(이슈 #20676 판 3 작업 9) — 앞 단(`sessionchat.glance`)이 재료 하나를 빠뜨리면 화면이
말없이 묵는다. 그래서 재료마다 시험이 하나씩 있다.

라우트를 진짜 소켓으로 지나가되 기다림의 시계는 가짜다: `sleep` 의 셋째 부름에서 재료를 바꾸고, 그 뒤 두 회차(0.4초) 안에 답이 오는지
센다. 끝까지 재기(5초)는 스물다섯째 회차라 그것이 깨운 것은 여기서 진다."""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import types

import pytest

import bgtasks
import commits
import console
import mirror
import sessguard
import sessionchat
import sessionchat_data as sd
import sessionwake
import stuck
import talk_data as tk
import talkview
import tracker
import transcript_data as td
import wdhome
from helpers import LiveConsole, write_session

ROUTES = ("talk", "chat")
CHANGE_AT = 3


class World:
    """이슈 하나에 산 세션 하나. `ask` 는 화면처럼 기다리는 GET 이다."""

    def __init__(self, route, tmp_path, monkeypatch):
        self.route, self.tmp, self.mp = route, tmp_path, monkeypatch
        self.alive = {11: "100", 12: "100"}
        self.agents = sd.live(status="idle")
        self.t, self.n, self.change = 0.0, 0, None
        monkeypatch.setattr(sessguard, "proc_start", lambda pid: self.alive.get(pid))
        monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (self.agents, 0))
        monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
        monkeypatch.setattr(console, "_read_token", lambda: "tok")
        kw = sessionchat.wait_fragment.__kwdefaults__
        monkeypatch.setitem(kw, "clock", lambda: self.t)
        monkeypatch.setitem(kw, "sleep", self.sleep)
        self.path = sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("답", ts=tk.z(10))])
        self.reg()
        conn = tracker.connect()
        self.iid = sd.issue_with_session(conn)
        conn.close()

    def reg(self, status="idle", pid=11, sid=sd.SID, **kw):
        return write_session(sessguard.root(), sid, pid=pid, status=status, **kw)

    def sleep(self, s):
        self.t, self.n = self.t + s, self.n + 1
        if self.n == CHANGE_AT and self.change:
            self.change()

    def ask(self, change=None, stamp=None):
        """→ (코드, HTML, 바꾼 뒤 답까지의 회차)."""
        self.change = None
        path = f"/issues/{self.iid}/" + ("talk/flow" if self.route == "talk" else "sessionchat") + f"?sid={sd.SID}&wait=1"
        with LiveConsole() as c:
            if stamp is None:
                for _ in range(2):              # 첫 그림이 채운 기억(하위 작업 표)까지 든 도장
                    code, html = c.get(path)
                    assert code == 200
                stamp = re.search(r'data-stamp="([^"]*)"', html).group(1)
            self.t, self.n, self.change = 0.0, 0, change
            code, html = c.get(f"{path}&stamp={stamp}")
        return code, html, self.n - CHANGE_AT

    def wakes(self, change):
        code, html, rounds = self.ask(change)
        assert code == 200 and 0 <= rounds <= 2, (code, rounds)
        return html

    def sql(self, text, *args):
        conn = tracker.connect()
        try:
            conn.execute(text, args)
            conn.commit()
        finally:
            conn.close()

    def base(self):
        return str(self.path)[:-len(".jsonl")]

    def sub(self, name="a1", finished=False, rows=1):
        d = os.path.join(self.base(), "subagents")
        os.makedirs(d, exist_ok=True)
        with open(f"{d}/agent-{name}.jsonl", "w", encoding="utf-8") as f:
            f.write("{}\n" * rows)
        with open(f"{d}/agent-{name}.meta.json", "w", encoding="utf-8") as f:
            json.dump({"description": "하위", "finished": finished}, f)


@pytest.fixture(params=ROUTES)
def w(request, tmp_path, monkeypatch):
    return World(request.param, tmp_path, monkeypatch)


@pytest.fixture
def talk(tmp_path, monkeypatch):
    return World("talk", tmp_path, monkeypatch)


# ── 안 바뀌면 ─────────────────────────────────────────────────────────────

def test_안_바뀌면_SQL_은_5초에_한_번이다(w, monkeypatch):
    real, seen = tracker.connect, []

    def connect(*a, **kw):
        conn = real(*a, **kw)
        conn.set_trace_callback(lambda q: None if q.startswith("PRAGMA") else seen.append(w.t))
        return conn
    code, html, _ = w.ask()
    assert code == 304
    monkeypatch.setattr(tracker, "connect", connect)
    code, _html, _ = w.ask()
    assert code == 304 and w.n >= 99
    at = sorted({round(t, 1) for t in seen})
    assert 4 <= len(at) <= 5 and all(b - a > 4.7 for a, b in zip(at, at[1:])), at


def test_딴_이슈의_세션이_움직여도_도장을_안_잰다(w, monkeypatch):
    w.reg(pid=12, sid=sd.SID2, status="idle", name="딴 세션")
    n = _count(monkeypatch, w)
    w.ask()
    still = len(n)
    n.clear()
    code, _html, _ = w.ask(lambda: w.reg(pid=12, sid=sd.SID2, status="busy", name="딴 세션"))
    assert code == 304 and len(n) == still and not _soon(n)


def _count(monkeypatch, w):
    """도장을 끝까지 잰 때들(가짜 시계)."""
    n = []
    mod, name = (talkview, "flow_stamp") if w.route == "talk" else (sessionchat, "issue_stamp")
    real = getattr(mod, name)

    def spy(*a, **kw):
        n.append(w.t)
        return real(*a, **kw)
    monkeypatch.setattr(mod, name, spy)
    return n


def _soon(n):
    """재료를 바꾼 뒤 두 회차 안에 쟀나."""
    return any(CHANGE_AT * 0.2 - 0.01 < t < (CHANGE_AT + 2) * 0.2 + 0.01 for t in n)


def test_시간만_흘러_바뀌는_것은_5초_안에_잡는다(w, monkeypatch):
    """앞 단이 모르는 바뀜의 그물 — 도장을 재는 함수의 답만 바꾼다."""
    later = [False]
    real = sessionchat.perm_stamp
    monkeypatch.setattr(sessionchat, "perm_stamp", lambda *a: [*real(*a), later[0]])
    code, _html, rounds = w.ask(lambda: later.__setitem__(0, True))
    assert code == 200 and 2 < rounds <= 25


def test_앞_단을_안_주면_회차마다_잰다():
    n = []
    assert sessionchat.wait_fragment(lambda: n.append(1) or "a", None, stamp_in="a", clock=lambda: len(n), sleep=lambda s: None) == (304, "")
    assert len(n) == 20


# ── 등록부와 프로세스 ─────────────────────────────────────────────────────

def test_상태가_바뀐다(w):
    """`busy` 와 `idle` 은 파일 크기가 같다."""
    w.wakes(lambda: w.reg(status="busy"))


def test_프로세스가_죽는다(w):
    """등록부 파일은 그대로다."""
    w.wakes(w.alive.clear)


def test_등록부에서_빠진다(w):
    w.wakes(lambda: os.unlink(os.path.join(sessguard.root(), "11.json")))


def test_등록부를_못_읽는다(w):
    def smash():
        os.rename(sessguard.root(), sessguard.root() + ".off")
        open(sessguard.root(), "w").close()
    w.wakes(smash)


def test_기다리는_상대_세션이_꺼진다(w, monkeypatch):
    """막힌 세션의 도장에는 남의 세션이 드는 자리가 하나 있다."""
    w.reg(pid=12, sid=sd.SID2, status="busy", name="#7 상대")
    w.agents = sd.live(status="idle", state="blocked")
    got = stuck.Read("", stuck.Peer(*(time.time() if f == "at" else "#7 상대" if f == "name" else "" for f in stuck.Peer._fields)), None)
    monkeypatch.setattr(stuck, "of_path", lambda path: got)
    w.wakes(lambda: w.alive.pop(12))


# ── 세션 목록의 캐시 ──────────────────────────────────────────────────────

def test_세션_목록의_상태가_바뀐다(w):
    w.wakes(lambda: setattr(w, "agents", sd.live(status="idle", state="blocked")))


def test_세션_목록을_모르게_된다(talk):
    talk.wakes(lambda: setattr(talk, "agents", None))


# ── 기록과 곁의 파일 ──────────────────────────────────────────────────────

def _append(path, text='{"type":"x"}\n'):
    with open(path, "a", encoding="utf-8") as f:
        f.write(text)


def test_기록에_줄이_붙는다(w):
    w.wakes(lambda: _append(w.path))


def test_갓_뜬_세션의_기록이_생긴다(w):
    text = w.path.read_text()
    w.path.unlink()
    w.wakes(lambda: w.path.write_text(text))


def test_기록이_없어진다(w):
    w.wakes(w.path.unlink)


def test_하위_작업이_뜬다(w):
    w.wakes(w.sub)


def test_하위_기록에_줄이_붙는다(w):
    w.sub()
    w.wakes(lambda: _append(w.base() + "/subagents/agent-a1.jsonl"))


def test_하위_작업이_끝난다(w):
    w.sub()
    w.wakes(lambda: w.sub(finished=True))


def test_기다리던_하위_작업이_깨어난다(talk, monkeypatch):
    """`finished` 인 채 자기 작업을 기다리던 하위 기록은 도는 목록에 없다."""
    talk.sub(finished=True)
    jp = talk.base() + "/subagents/agent-a1.jsonl"
    monkeypatch.setattr(bgtasks, "wait_stamp", lambda p: (("a1", os.stat(jp).st_mtime_ns, os.stat(jp).st_size),))
    talk.wakes(lambda: _append(jp))


def test_상태_줄이_바뀐다(w):
    d = sessionchat._statusline_dir()
    os.makedirs(d, exist_ok=True)

    def put(pct):
        with open(os.path.join(d, sessionchat.STATUSLINE_NAME.format(sid=sd.SID)), "w", encoding="utf-8") as f:
            json.dump({"session_id": sd.SID, "model": {"display_name": "M"}, "context_window": {"used_percentage": pct}}, f)
    put(41)
    w.wakes(lambda: put(42))


@pytest.mark.parametrize("name", ["stop", "cap"])
def test_멈춤_표식과_문이_선다(w, name):
    d = os.path.join(os.environ["WATCHDOG_SESSION_CTL"], sd.SID)

    def put():
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write("1 p1 0\n" if name == "stop" else "1\n")
    w.wakes(put)


def test_계정_사용량이_바뀐다(talk, monkeypatch):
    """한도로 선 세션에서만 도장에 든다."""
    import config
    monkeypatch.setattr(talkview, "_limit_shown", lambda files, paths: True)

    def put():
        with open(config.ACCT_ROOM_PATH, "w", encoding="utf-8") as f:
            f.write("{}")
    talk.wakes(put)


# ── 콘솔 메모리 ───────────────────────────────────────────────────────────

def test_깨우기_일이_오르내린다(w):
    w.wakes(sessionwake._bump)


def test_커밋을_찾는다(talk, monkeypatch):
    got = []
    monkeypatch.setattr(commits, "remembered", lambda iid: list(got))
    row = {"sha": "a" * 40, "repo": "watchdog", "subject": "커밋", "at": tk.loc(20), "ts": tk.loc(20)}
    n = _count(monkeypatch, talk)
    monkeypatch.setattr(talkview, "render_flow", _stub_flow(talkview.render_flow, got))
    talk.wakes(lambda: got.append(row))
    assert _soon(n)


def _stub_flow(real, got):
    """커밋 줄의 그림은 여기서 재지 않는다."""
    return lambda *a, **kw: (200, "") if got else real(*a, **kw)


# ── DB ────────────────────────────────────────────────────────────────────

def _chat(w):
    conn = tracker.connect()
    tracker.add_session_chat(conn, w.iid, sd.SID, "c1a2b3c4e", "socket", "글", [])
    conn.close()


DB = {
    "대화 글": lambda w: _chat(w),
    "질문 카드": lambda w: w.sql("INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, tool_name, can_answer) VALUES(?,?,?,?,?,1)",
                             "k", tk.loc(30), "2099-01-01T00:00:00", sd.SID, "AskUserQuestion"),
    "멈춤 요청": lambda w: w.sql("INSERT INTO session_ctl(issue_id, sid, kind, created, updated) VALUES(?,?,?,?,?)",
                             w.iid, sd.SID, "stop", tk.loc(30), tk.loc(30)),
    "다음 회차 보류": lambda w: w.sql("UPDATE issue SET tags='wait:acct' WHERE id=?", w.iid),
}


@pytest.mark.parametrize("name", DB)
def test_같은_프로세스의_다른_연결이_커밋한다(w, name):
    w.wakes(lambda: DB[name](w))


TALK_DB = {
    "로그": lambda w: w.sql("INSERT INTO issue_log(issue_id, at, text) VALUES(?,?,?)", w.iid, tk.loc(30), "줄"),
    "새 회차": lambda w: w.sql("INSERT INTO issue_session(issue_id, claude_sid, bg_id, created, origin, tmux) VALUES(?,?,?,?,'launch','t')",
                            w.iid, sd.SID2, sd.SID2[:8], tk.loc(40)),
    "넘기는 중": lambda w: w.sql("INSERT INTO session_ctl(issue_id, sid, kind, created, updated) VALUES(?,'',?,?,?)",
                             w.iid, tracker.RELAY_CTL, tracker._now(), tracker._now()),
}


@pytest.mark.parametrize("name", TALK_DB)
def test_흐름만_읽는_표가_바뀐다(talk, name):
    talk.wakes(lambda: TALK_DB[name](talk))


def test_콘솔_밖_프로세스가_커밋한다(w):
    code = ("import sqlite3, sys\nc = sqlite3.connect(sys.argv[1], timeout=15)\n"
            "c.execute(\"UPDATE issue SET tags='wait:acct' WHERE id=?\", (int(sys.argv[2]),))\nc.commit()\n")
    w.wakes(lambda: subprocess.run([sys.executable, "-I", "-c", code, tracker.DB_PATH, str(w.iid)], check=True, timeout=60))


def test_변경_감시기의_번호는_대화_글에_안_오른다(tmp_path):
    """그래서 앞 단은 `changes` 가 아니라 요청 자신의 연결에 `data_version` 을 묻는다."""
    import changes
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    seen = changes.Watcher(tracker.DB_PATH)
    mine = tracker.connect()
    seen.poll()
    dv = mine.execute("PRAGMA data_version").fetchone()[0]
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4f", "socket", "글", [])
    assert seen.poll() is False and seen.seq == 0
    assert mine.execute("PRAGMA data_version").fetchone()[0] != dv
    assert isinstance(mine, sqlite3.Connection)


# ── 다른 PC 의 세션(거울) ─────────────────────────────────────────────────

class Far:
    """`w` 의 세션이 이 PC 가 아니라 `w1` 에서 돈다."""

    def __init__(self, w):
        self.w = w
        wd = w.tmp / "wd"
        wd.mkdir()
        w.mp.setenv(wdhome.ENV, str(wd))
        for memo in (mirror._live, mirror._index, sessguard._JOBS):
            memo.clear()
        self.said = []
        self.sink = mirror.Sink("w1", self.said.append)
        w.alive.clear()
        self.put(f"projects/-home-x/{sd.SID}.jsonl", w.path.read_text())
        w.path.unlink()
        self.live()

    def live(self, status="idle", **more):
        row = {"sid": sd.SID, "bg": sd.BG, "pid": 7, "proc_start": "1", "status": status, "status_at": 5, "started_at": 3, "waiting_for": "",
               "sock": "/x", "cwd": "/w", "kind": "bg", "spare": False, "name": "멀리", "sock_ok": True, "job_state": "working", **more}
        self.sink.take({"feed": "live"}, json.dumps({"rows": [row], "boot": "b"}).encode())

    def put(self, f, text, at=1_700_000_000_000_000_000):
        data = text.encode()
        self.sink.take({"feed": "put", "f": f, "at": 0, "size": len(data), "mtime": at, "len": len(data)}, data)
        assert not [d for d in self.said if d["feed"] != "ack"], self.said


@pytest.fixture
def far(w):
    return Far(w)


def test_다른_PC_의_상태가_바뀐다(far):
    far.w.wakes(lambda: far.live("busy"))


@pytest.mark.parametrize("alive", [True, False])
def test_다른_PC_가_닿지_않게_된다(far, monkeypatch, alive):
    """파일은 하나도 안 바뀌고 시간만 10초를 넘는다. 끝난 세션이면 등록부의 행도 없다."""
    if not alive:
        far.sink.take({"feed": "live"}, b'{"rows": [], "boot": "b"}')
        far.w.sql("UPDATE issue_session SET pc='w1' WHERE issue_id=?", far.w.iid)
    n = _count(monkeypatch, far.w)
    step = [0.0]
    monkeypatch.setattr(mirror, "time", types.SimpleNamespace(**{**vars(time), "time": lambda: time.time() + step[0]}))
    code, _html, rounds = far.w.ask(lambda: step.__setitem__(0, mirror.LOST_SEC + 1.0))
    assert _soon(n)
    if alive and (far.w.route == "chat" or hasattr(talkview, "_away_stamp")):
        assert code == 200 and rounds <= 2


def test_다른_PC_가_다시_닿는다(far):
    p = os.path.join(mirror.root(), "w1", "live.json")
    os.utime(p, (time.time() - 60,) * 2)
    n = _count(far.w.mp, far.w)
    far.w.ask(far.live)
    assert _soon(n)


FAR = {
    "기록": lambda f: f.sink.take({"feed": "add", "f": f"projects/-home-x/{sd.SID}.jsonl", "at": f.size, "mtime": 1_700_000_001_000_000_000},
                                b'{"type":"x"}\n'),
    "하위 작업": lambda f: f.put(f"projects/-home-x/{sd.SID}/subagents/agent-a1.meta.json", '{"description":"하위"}'),
    "상태 줄": lambda f: f.put(f"statusline/{sd.SID}.json", json.dumps({"session_id": sd.SID, "model": {"display_name": "M"}})),
    "멈춤 표식": lambda f: f.put(f"session-ctl/{sd.SID}/stop", "1 p1 0\n"),
    "멈춤 문": lambda f: f.put(f"session-ctl/{sd.SID}/cap", "1\n"),
}


@pytest.mark.parametrize("name", FAR)
def test_거울의_작은_파일이_바뀐다(far, name):
    far.size = os.path.getsize(os.path.join(mirror.root(), "w1", "projects", "-home-x", sd.SID + ".jsonl"))
    far.w.wakes(lambda: FAR[name](far))


def test_산_목록을_한_번도_못_읽은_PC_가_있어도_SQL_은_5초에_한_번이다(far, monkeypatch):
    with open(os.path.join(mirror.root(), "w1", "live.json"), "w", encoding="utf-8") as f:
        f.write('{"rows": [')
    mirror._live.clear()
    sessguard._MAYBE.clear()
    asked = []
    real = sessguard._maybe_alive
    monkeypatch.setattr(sessguard, "_maybe_alive", lambda pc: asked.append(pc) or real(pc))
    code, _html, rounds = far.w.ask()
    assert code == 304 and rounds > 90 and 1 <= len(asked) < 15


# ── 등록부 파일의 기억 ────────────────────────────────────────────────────

def _opened(monkeypatch):
    got, real = [], json.load
    monkeypatch.setattr(sessguard.json, "load", lambda f: got.append(f.name) or real(f))
    return got


def test_안_바뀐_등록부_파일은_다시_안_풀고_시작_시각은_다시_읽는다(monkeypatch):
    p = write_session(sessguard.root(), sd.SID, pid=11)
    os.utime(p, (time.time() - 5,) * 2)
    alive = {11: "100"}
    opened = _opened(monkeypatch)
    rows = [sessguard._claude_rows(alive.get) for _ in range(3)]
    assert len(opened) == 1 and rows[0] == rows[2] and rows[0][0]["sid"] == sd.SID
    alive[11] = "101"
    assert sessguard._claude_rows(alive.get) == [] and len(opened) == 1


def test_갓_쓴_등록부_파일은_기억하지_않는다():
    """같은 시각 눈금, 같은 크기, 같은 inode 로 다시 쓴 것."""
    now = time.time_ns() - 1_000_000
    p = write_session(sessguard.root(), sd.SID, pid=11, status="busy")
    os.utime(p, ns=(now, now))
    ino = os.stat(p).st_ino
    assert sessguard._claude_rows({11: "100"}.get)[0]["status"] == "busy"
    write_session(sessguard.root(), sd.SID, pid=11, status="idle")
    os.utime(p, ns=(now, now))
    assert os.stat(p).st_ino == ino
    assert sessguard._claude_rows({11: "100"}.get)[0]["status"] == "idle"


def test_깨진_등록부_파일은_깨졌다고_하고_고쳐지면_읽는다():
    p = write_session(sessguard.root(), sd.SID, pid=11)
    text = open(p, encoding="utf-8").read()
    old = (time.time() - 5,) * 2
    for body, want in (("{", ["11.json"]), ("[]", ["11.json"]), (text, [])):
        with open(p, "w", encoding="utf-8") as f:
            f.write(body)
        os.utime(p, old)
        broken = []
        assert len(sessguard._claude_rows({11: "100"}.get, broken)) == (not want) and broken == want


def test_시작_시각은_글이고_없는_프로세스는_None(monkeypatch):
    with open("/proc/self/stat", encoding="ascii", errors="replace") as f:
        want = f.read().rpartition(")")[2].split()[19]
    assert sessguard.proc_start(os.getpid()) == want
    p = subprocess.Popen(["true"])
    p.wait()
    assert sessguard.proc_start(p.pid) is None and sessguard.proc_start("x") == ""
