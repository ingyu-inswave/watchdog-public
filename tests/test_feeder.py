"""feeder — 세션 파일을 관제소 PC 로 올려 보내기(이슈 #20676 판 3)."""
import json
import os
import select
import shutil
import socket
import subprocess
import sys
import threading
import time

import pytest

import bgtasks
import consolecopy
import feeder
import helpers
from helpers import git_tester as git
import mirror
import pcagent
import sessfacts
import sessguard
import sessionchat
import showreg
import tracker
import wipsnap

A = "aaaaaaaa-0000-4000-8000-000000000001"
B = "bbbbbbbb-0000-4000-8000-000000000002"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def line(n, text="말"):
    return json.dumps({"type": "assistant", "uuid": f"u{n}", "timestamp": "2026-12-24T00:00:00.000Z",
                       "message": {"role": "assistant", "content": [{"type": "text", "text": f"{text} {n}"}]}},
                      ensure_ascii=False).encode() + b"\n"


class Wire:
    """관과 다리와 `mirror.Sink` 를 대신한다. 받은 말의 답은 다음 걸음 앞에 돌아간다."""

    def __init__(self, pc="w1"):
        self.log, self.replies = [], []
        self.sink = mirror.Sink(pc, self.replies.append)
        self.open, self.acks, self.cut = True, True, False
        self.old = False                            # 답에 수정 시각을 안 싣는 옛 관제소

    def room(self):
        return self.open

    def send(self, head, data):
        self.log.append((dict(head), data))
        assert head.get("len", 0) == len(data or b"")
        assert head["feed"] in pcagent.LINK_FEEDS     # 다리의 짝이 모르는 말이면 feeder 가 끝난다
        if not self.cut:
            self.sink.take(json.loads(json.dumps(head)), data or b"")

    def of(self, feed, f=None):
        return [(h, d) for h, d in self.log if h["feed"] == feed and (f is None or h.get("f") == f)]


class World:
    def __init__(self, tmp, mp):
        self.tmp, self.mp = tmp, mp
        self.pids, self.t = {}, 1000.0
        self.wire = Wire()
        self.f, self.drip = None, False             # drip: 답이 한 걸음에 하나씩 온다

    def feeder(self, **kw):
        kw.setdefault("loopback", True)
        kw.setdefault("read_start", self.pids.get)
        self.f = feeder.Feeder("w1", self.wire, **kw)
        return self.f

    def again(self, **kw):
        """다리가 끊겼다 다시 이어졌다."""
        self.wire = Wire()
        return self.feeder(**kw)

    def session(self, sid, pid, **kw):
        self.pids[pid] = "100"
        return helpers.write_session(str(self.tmp / "sessions"), sid, pid=pid, **kw)

    def end(self, pid):
        del self.pids[pid]
        os.unlink(self.tmp / "sessions" / f"{pid}.json")

    def job(self, sid, state="working", root="jobs", name="", ago=0, **kw):
        d = self.tmp / root / sid[:8]
        d.mkdir(parents=True, exist_ok=True)
        p = d / "state.json"
        p.write_text(json.dumps({"state": state, "tempo": "idle", "sessionId": sid, "cwd": "/srv/x", "name": name, **kw}))
        os.utime(p, (time.time() - ago,) * 2)
        return p

    def rec(self, sid, data=b"", proj="-srv-x"):
        p = self.tmp / "projects" / proj / f"{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def step(self):
        n = 1 if self.drip else len(self.wire.replies)
        said, self.wire.replies[:] = self.wire.replies[:n], self.wire.replies[n:]
        for m in said:
            if self.wire.old:
                m = {k: v for k, v in m.items() if k != "mtime"}
            if m["feed"] != "ack" or self.wire.acks:
                self.f.hear(m, self.t)
        got = self.f.step(self.t)
        self.wire.sink.flush()
        return got

    def run(self, sec=1.5):
        end = self.t + sec
        while self.t < end:
            wait = self.step()
            if not self.wire.replies:
                self.t += max(wait, 0.01)
            else:
                self.t += 0.001

    def got(self, rel):
        try:
            with open(os.path.join(mirror.root(), "w1", rel), "rb") as fh:
                return fh.read()
        except FileNotFoundError:
            return None


def rel(sid, proj="-srv-x"):
    return f"projects/{proj}/{sid}.jsonl"


def lives(w):
    return [json.loads(d) for _, d in w.wire.of("live")]


@pytest.fixture
def w(tmp_path, monkeypatch):
    (tmp_path / "wd").mkdir()
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    monkeypatch.setenv("WATCHDOG_STATUSLINE_DIR", str(tmp_path / "run"))
    (tmp_path / "run").mkdir()
    monkeypatch.setattr(bgtasks, "TMP_ROOT", str(tmp_path / "claude-tmp"))
    monkeypatch.setattr(showreg, "PROOF_ROOT", str(tmp_path / "proof"))
    monkeypatch.setattr(consolecopy, "scratch_root", lambda: str(tmp_path / "cache"))
    return World(tmp_path, monkeypatch)


# ── 기록 ──

def test_record_goes_up_and_then_only_what_grew(w):
    w.session(A, 11)
    p = w.rec(A, line(1) + line(2))
    w.feeder()
    w.run()
    assert w.got(rel(A)) == p.read_bytes()
    assert not w.wire.of("put", rel(A))
    n = len(w.wire.of("add", rel(A)))
    with open(p, "ab") as f:
        f.write(line(3))
    w.run()
    assert w.got(rel(A)) == p.read_bytes()
    assert [d for _, d in w.wire.of("add", rel(A))[n:]] == [line(3)]
    assert os.stat(p).st_mtime_ns == os.stat(os.path.join(mirror.root(), "w1", rel(A))).st_mtime_ns


def test_half_written_line_goes_as_it_is(w):
    w.session(A, 11)
    whole = line(2)
    p = w.rec(A, line(1) + whole[:17])
    w.feeder()
    w.run()
    assert w.got(rel(A)) == line(1) + whole[:17]
    with open(p, "ab") as f:
        f.write(whole[17:])
    w.run()
    assert w.got(rel(A)) == line(1) + whole


def test_empty_record_stands_empty(w):
    w.session(A, 11)
    p = w.rec(A)
    w.feeder()
    w.run()
    assert w.got(rel(A)) == b""
    p.write_bytes(line(1))
    w.run()
    assert w.got(rel(A)) == line(1)


def test_record_that_appears_later(w):
    w.session(A, 11, cwd="/srv/x")
    w.feeder()
    w.run()
    assert w.got(rel(A)) is None
    w.rec(A, line(1))
    w.run()
    assert w.got(rel(A)) == line(1)


def test_vanished_record_stays_in_mirror_and_a_new_one_replaces_it(w):
    w.session(A, 11)
    p = w.rec(A, line(1) + line(2))
    w.feeder()
    w.run()
    os.unlink(p)
    w.run()
    assert w.got(rel(A)) == line(1) + line(2)
    assert not w.wire.of("drop", rel(A))
    p.write_bytes(line(7) + line(8) + line(9))
    w.run(3)
    assert w.got(rel(A)) == p.read_bytes()


@pytest.mark.parametrize("how", ["shrunk", "longer", "same-size", "renamed", "renamed-far"])
def test_rewritten_record_starts_over(w, how):
    w.session(A, 11)
    tail = b"".join(line(n) for n in range(100)) if how == "renamed-far" else b""      # 바뀐 줄이 견주는 끝 바이트보다 앞에 있다
    p = w.rec(A, line(1) + line(2) + line(3) + tail)
    w.feeder()
    w.run()
    new = {"renamed-far": line(1) + line(5) + line(3) + tail + line(6),
           "shrunk": line(1), "longer": line(1) + line(4) * 9, "same-size": line(1) + line(5) + line(3),
           "renamed": line(1) + line(2) + line(6) + line(7)}[how]
    if how.startswith("renamed"):
        q = p.with_suffix(".new")
        q.write_bytes(new)
        os.replace(q, p)
    else:
        with open(p, "r+b") as f:
            f.write(new)
            f.truncate()
        os.utime(p, ns=(time.time_ns(), os.stat(p).st_mtime_ns + 1_000_000))
    w.run()
    assert w.got(rel(A)) == new
    assert w.wire.of("put", rel(A))


def test_rewritten_between_ask_and_first_piece(w):
    w.session(A, 11)
    p = w.rec(A, line(1) + line(2))
    w.feeder()
    w.run()
    w.again()
    with open(p, "ab") as f:
        f.write(line(3))
    while not w.wire.of("ask", rel(A)):
        w.step()
        w.t += 0.05
    w.step()                                        # 답을 받았다
    p.write_bytes(line(8) * 3 + line(9))
    w.run()
    assert w.got(rel(A)) == p.read_bytes()


def test_rewritten_in_the_middle_of_a_long_put(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.run()
    big = b"".join(line(n, "가" * 200) for n in range(2500))
    assert len(big) > 3 * feeder.WINDOW // 2
    p.write_bytes(big)
    w.wire.acks = False
    w.t += 0.3
    w.step()
    puts = w.wire.of("put", rel(A))
    assert puts and puts[-1][0]["at"] + puts[-1][0]["len"] < len(big)
    assert w.got(rel(A)) == line(1)                 # 다 오기 전에는 옛 벌이 그대로다
    other = b"".join(line(n, "나" * 200) for n in range(2600))
    with open(p, "r+b") as f:
        f.write(other)
        f.truncate()
    w.wire.acks = True
    w.run()
    assert w.got(rel(A)) == other


@pytest.mark.parametrize("how", ["put", "add"])
def test_same_size_rewrite_while_sending(w, how):
    """여러 조각을 보내는 사이에 보낸 쪽과 안 보낸 쪽이 함께 바뀌었다. 조각마다 견주는 바로 앞 4KB 는 그대로다."""
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.run()
    big = b"".join(line(n, "가" * 200) for n in range(2, 2500))
    if how == "put":
        p.write_bytes(big)
    else:
        with open(p, "ab") as f:
            f.write(big)
    w.wire.acks = False
    w.t += 0.3
    w.step()
    sent = w.wire.of(how, rel(A))
    assert sent and sent[-1][0]["at"] + sent[-1][0]["len"] < p.stat().st_size
    with open(p, "r+b") as f:
        f.seek(200)
        f.write(b"XXXX")
        f.seek(-200, 2)
        f.write(b"YYYY")
    w.wire.acks = True
    w.run(5)
    assert w.got(rel(A)) == p.read_bytes()


def test_growing_while_sending_is_checked_without_sending_again(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.run()
    with open(p, "ab") as f:
        f.write(b"".join(line(n, "가" * 200) for n in range(9000)))      # 견주는 몫(1MB)보다 크다
    w.wire.acks = False
    w.t += 0.3
    w.step()
    with open(p, "ab") as f:
        f.write(line(2))
    w.wire.acks = True
    w.run(5)
    assert w.got(rel(A)) == p.read_bytes() and not w.wire.of("put", rel(A))
    assert w.f.sessions[A].told


@pytest.mark.parametrize("old", [False, True])
def test_front_rewritten_while_cut_off(w, old):
    w.session(A, 11)
    p = w.rec(A, b"".join(line(n) for n in range(200)))
    w.feeder()
    w.run()
    with open(p, "r+b") as f:
        f.seek(100)
        f.write(b"ZZZZ")
    w.again()
    w.wire.old = old
    w.run()
    assert (w.got(rel(A)) == p.read_bytes()) is not old          # 옛 관제소는 못 알아본다. 그래도 돈다
    w.run(2)
    n = len(w.wire.of("put", rel(A)))
    w.again()
    w.run()
    assert n == (not old) and w.got(rel(A)) == p.read_bytes()


def test_coarse_times_over_there_are_not_a_rewrite(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.run()
    q = os.path.join(mirror.root(), "w1", rel(A))
    at = os.stat(p).st_mtime_ns // 10 ** 9 * 10 ** 9
    os.utime(q, ns=(at, at))
    w.again()
    w.run()
    assert not w.wire.of("put", rel(A))


def test_growing_during_a_long_put_does_not_restart_it(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.run()
    p.write_bytes(b"".join(line(n, "가" * 200) for n in range(2500)))
    w.wire.acks = False
    w.t += 0.3
    w.step()
    with open(p, "ab") as f:
        f.write(line(9999))
    w.wire.acks = True
    w.run()
    assert w.got(rel(A)) == p.read_bytes()
    assert [h["at"] for h, _ in w.wire.of("put", rel(A))].count(0) == 1


def test_swap_while_reading_a_piece(w):
    """앞 바이트를 본 뒤 읽는 사이에 다시 쓰여도 두 벌이 섞이지 않는다."""
    w.session(A, 11)
    p = w.rec(A, line(1) + line(2))
    w.feeder()
    w.run()
    new = line(6) * 200
    real, hit = os.pread, []

    def pread(fd, n, at):
        got = real(fd, n, at)
        if not hit and n > 9000:
            hit.append(1)                           # 옛 앞바이트에 새 뒷바이트가 붙은 답
            k = len(line(1) + line(2))
            with open(p, "r+b") as f:
                f.write(new)
            return got[:k] + real(fd, n - k, at + k)
        return got
    with open(p, "ab") as f:
        f.write(line(3) * 100)
    w.mp.setattr(os, "pread", pread)
    w.run()
    assert hit
    assert w.got(rel(A)) == p.read_bytes() == new


def test_reconnect_goes_on_from_where_it_was(w):
    w.session(A, 11)
    p = w.rec(A, b"".join(line(n) for n in range(4000)))
    w.feeder()
    w.run()
    assert w.got(rel(A)) == p.read_bytes()
    w.again()
    with open(p, "ab") as f:
        f.write(line(5000))
    w.run()
    assert w.got(rel(A)) == p.read_bytes()
    assert [d for _, d in w.wire.of("add", rel(A))] == [line(5000)]
    assert not w.wire.of("put", rel(A))


def test_reconnect_after_rewrite_starts_over(w):
    w.session(A, 11)
    p = w.rec(A, line(1) + line(2))
    w.feeder()
    w.run()
    p.write_bytes(line(1) + line(3) + line(4))
    w.again()
    w.run()
    assert w.got(rel(A)) == p.read_bytes()


@pytest.mark.parametrize("drip", [False, True])
def test_lost_piece_is_mended(w, drip):
    """저쪽의 자리가 어긋났다는 답이 여럿 와도 한 번만 다시 묻는다."""
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.run()
    os.truncate(os.path.join(mirror.root(), "w1", rel(A)), 5)
    with open(p, "ab") as f:
        f.write(b"".join(line(n) for n in range(2, 2500)))
    asked, w.drip = len(w.wire.of("ask", rel(A))), drip
    for _ in range(100 * drip):
        w.step()
        w.t += 0.1
    w.run()
    assert w.got(rel(A)) == p.read_bytes()
    assert len(w.wire.of("ask", rel(A))) == asked + 1


def test_disk_full_over_there_waits_and_comes_back(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.run()
    real = mirror._write

    def full(*a):
        raise OSError(28, "No space left on device")
    w.mp.setattr(mirror, "_write", full)
    with open(p, "ab") as f:
        f.write(line(2))
    w.run(0.5)
    n = len(w.wire.of("add", rel(A)))
    w.run(4)
    assert len(w.wire.of("add", rel(A))) == n and n
    w.mp.setattr(mirror, "_write", real)
    w.run(4)
    assert w.got(rel(A)) == p.read_bytes()


def test_unanswered_ask_is_asked_again(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.wire.cut = True
    w.run(1)
    assert len(w.wire.of("ask", rel(A))) == 1
    w.wire.cut = False
    w.run(feeder.ASK_WAIT_SEC + 1)
    assert w.got(rel(A)) == p.read_bytes()


def test_first_line_of_a_long_silent_session(w):
    """기록이 늦게 서도 폴더 이름을 알면 곧바로 본다."""
    w.session(A, 11, cwd="/srv/x")
    w.feeder()
    w.run(100)
    w.rec(A, line(1))
    w.run(1)
    assert w.got(rel(A)) == line(1)


def test_every_line_of_a_known_session_within_a_second(w):
    """하위 기록이 새로 서거나, 오래 조용하다 다시 자라도."""
    w.session(A, 11)
    d = w.rec(A, line(1)).parent / A / "subagents"
    d.mkdir(parents=True)
    (d / "agent-1.jsonl").write_bytes(line(1))
    w.feeder()
    w.run(400)
    top = f"projects/-srv-x/{A}/subagents/"
    for i in range(7):
        w.run(0.13)
        with open(d / "agent-1.jsonl", "ab") as f:
            f.write(line(i))
        (d / f"agent-n{i}.jsonl").write_bytes(line(i))
        w.run(0.9)
        assert w.got(top + "agent-1.jsonl") == (d / "agent-1.jsonl").read_bytes()
        assert w.got(top + f"agent-n{i}.jsonl") == line(i)
        w.run(320)


# ── 차례와 한도 ──

def test_big_session_does_not_hold_up_the_others(w):
    w.session(A, 11)
    w.session(B, 12)
    p = w.rec(A, os.urandom(20 << 20))
    q = w.rec(B, line(1))
    w.feeder()
    for _ in range(60):                             # 20MB 의 앞쪽
        w.step()
        w.t += 0.1
        if len(w.wire.of("add", rel(A))) > 20:
            break
    at = len(w.wire.log)
    with open(q, "ab") as f:
        f.write(line(2))
    w.session(B, 12, status="busy")
    while w.got(rel(B)) != line(1) + line(2) or len(lives(w)) < 2 or lives(w)[-1]["rows"][1]["status"] != "busy":
        w.step()
        w.t += 0.1
        assert w.t < 1100
    later = w.wire.log[at:]
    assert w.got(rel(A)) != p.read_bytes()          # 아직 쏟는 중이다
    mine = next(i for i, (h, _) in enumerate(later) if h.get("f") == rel(B))
    ahead = sum(h["len"] for h, _ in later[:mine] if h.get("f") == rel(A))
    assert ahead <= 4 * feeder.WINDOW
    w.run(30)
    assert w.got(rel(A)) == p.read_bytes()


def test_without_ack_stops_at_window_but_live_goes_on(w):
    w.session(A, 11)
    w.rec(A, os.urandom(3 << 20))
    w.feeder()
    w.wire.acks = False
    w.run(10)
    pieces = sum(h["len"] for h, _ in w.wire.of("add"))
    assert feeder.WINDOW - feeder.PIECE <= pieces <= feeder.WINDOW
    assert len(lives(w)) >= 3
    w.wire.acks = True
    w.run(3)
    assert w.f.sent == w.wire.sink.bytes == w.f.acked
    assert len(w.got(rel(A))) == 3 << 20


def test_nothing_is_built_while_the_pipe_is_full(w):
    w.session(A, 11)
    w.rec(A, line(1))
    w.feeder()
    w.wire.open = False
    w.run(5)
    assert w.wire.log == []
    w.wire.open = True
    w.step()
    assert w.wire.log[0][0]["feed"] == "live"


# ── 산 목록 ──

def test_live_rows_carry_socket_and_job(w, short_dir):
    sock = str(short_dir / "s.sock")
    s = socket.socket(socket.AF_UNIX)
    s.bind(sock)
    w.session(A, 11, sock=sock)
    w.session(B, 12, sock=str(w.tmp / "none.sock"))
    d = w.tmp / "jobs" / A[:8]
    d.mkdir(parents=True)
    (d / "state.json").write_text(json.dumps({"tempo": "blocked", "state": "running"}))
    w.feeder()
    w.step()
    a, b = lives(w)[0]["rows"]
    want = {k: v for k, v in sessguard._claude_rows(w.pids.get)[0].items()}
    assert {k: a[k] for k in want} == want
    assert (a["sock_ok"], a["tempo"], a["job_state"]) == (True, "blocked", "running")
    assert (b["sock_ok"], b["tempo"], b["job_state"]) == (False, "", "")
    assert lives(w)[0]["boot"]
    (d / "state.json").write_text('{"tempo": "bl')        # 쓰는 중이다 — 아까 값을 둔다
    w.run(1.1)
    assert lives(w)[-1]["rows"][0]["tempo"] == "blocked"
    s.close()


def test_live_goes_at_once_when_changed_and_every_three_seconds(w):
    w.session(A, 11)
    w.feeder()
    w.run(8.5)
    assert len(lives(w)) == 3
    w.session(A, 11, status="busy")
    w.run(1.1)
    assert len(lives(w)) == 4 and lives(w)[-1]["rows"][0]["status"] == "busy"


def test_unreadable_registry_sends_no_live(w):
    w.session(A, 11)
    w.feeder()
    w.step()
    real = sessguard._claude_rows

    def bad(*a):
        raise sessguard.RegistryError("못 읽었다")
    n = len(lives(w))
    w.wire.open = False                             # 관이 막혀 못 나간 목록도 묵으면 안 나간다
    w.session(A, 11, status="busy")
    w.run(1.1)
    w.mp.setattr(sessguard, "_claude_rows", bad)
    w.run(1.1)
    w.wire.open = True
    w.run(5)
    assert len(lives(w)) == n
    assert w.f.sessions[A].ended is None
    w.mp.setattr(sessguard, "_claude_rows", real)
    w.run(1.1)
    assert len(lives(w)) == n + 1


def test_unchecked_pid_sends_no_live(w):
    w.session(A, 11)
    w.session(B, 12)
    w.feeder()
    w.step()
    n = len(lives(w))
    w.pids[12] = ""
    w.run(5)
    assert len(lives(w)) == n


def test_half_written_registry_file_keeps_the_known_row(w):
    path = w.session(A, 11)
    w.feeder()
    w.step()
    with open(path, "w") as f:
        f.write('{"pid": 11, "sess')
    w.run(4)
    assert [r["sid"] for r in lives(w)[-1]["rows"]] == [A] and len(lives(w)) >= 2
    with open(w.tmp / "sessions" / "13.json", "w") as f:            # 처음 보는 산 프로세스의 깨진 파일은 모른다
        f.write("{")
    w.pids[13] = "7"
    n = len(lives(w))
    w.run(4)
    assert len(lives(w)) == n
    del w.pids[13]                                                  # 죽은 프로세스의 것이면 상관없다
    w.run(1.1)
    assert len(lives(w)) == n + 1


# ── 작은 파일 ──

def test_small_files_follow_the_original(w):
    w.session(A, 11)
    job, ctl = w.tmp / "jobs" / A[:8], w.tmp / "session-ctl" / A
    where = w.tmp / "code-inbox" / "where"
    for d in (job, ctl, where):
        d.mkdir(parents=True)
    (job / "state.json").write_text('{"tempo": "idle"}')
    (job / "timeline.jsonl").write_text("{}\n" * 40_000)            # 한 조각보다 크다
    (ctl / "cap").write_text("1\n")
    (where / f"{A}.json").write_text('{"cwd": "/x"}')
    (w.tmp / "run" / f"claude-statusline-input-{A}.json").write_text('{"model": 1}')
    w.feeder()
    w.run()
    assert w.got(f"jobs/{A[:8]}/state.json") == b'{"tempo": "idle"}'
    assert w.got(f"jobs/{A[:8]}/timeline.jsonl") == b"{}\n" * 40_000
    assert w.got(f"session-ctl/{A}/cap") == b"1\n"
    assert w.got(f"code-inbox/where/{A}.json") == b'{"cwd": "/x"}'
    assert w.got(f"statusline/{A}.json") == b'{"model": 1}'
    (ctl / "stop").write_text("1 t 0")
    w.run()
    assert w.got(f"session-ctl/{A}/stop") == b"1 t 0"
    os.unlink(ctl / "stop")
    w.run()
    assert w.got(f"session-ctl/{A}/stop") is None


def test_marker_removed_while_cut_off_goes_away(w):
    w.session(A, 11)
    ctl = w.tmp / "session-ctl" / A
    ctl.mkdir(parents=True)
    (ctl / "stop").write_text("1 t 0")
    w.feeder()
    w.run()
    os.unlink(ctl / "stop")
    w.again()
    w.run()
    assert w.got(f"session-ctl/{A}/stop") is None


def test_torn_statusline_waits_and_same_content_is_not_sent_twice(w):
    w.session(A, 11)
    p = w.tmp / "run" / f"claude-statusline-input-{A}.json"
    p.write_text('{"model": 1}')
    w.feeder()
    w.run()
    f = f"statusline/{A}.json"
    for i in range(3):
        p.write_text('{"model": 1}')
        os.utime(p, ns=(i, i))
        w.run(1.1)
    assert len(w.wire.of("put", f)) == 1
    p.write_text('{"mod')
    w.run(0.9)
    assert w.got(f) == b'{"model": 1}'
    p.write_text('{"model": 2}')
    w.run(2.1)
    assert w.got(f) == b'{"model": 2}'


def test_refused_small_file_is_sent_again(w):
    w.session(A, 11)
    ctl = w.tmp / "session-ctl" / A
    ctl.mkdir(parents=True)
    (ctl / "cap").write_text("1\n")
    w.feeder()
    real = mirror._write
    w.mp.setattr(mirror, "_write", lambda *a: (_ for _ in ()).throw(OSError(28, "가득")))
    w.run(1)
    w.mp.setattr(mirror, "_write", real)
    w.run(7)
    assert w.got(f"session-ctl/{A}/cap") == b"1\n"


def test_statusline_place_is_the_screens_one(w):
    assert feeder.statusline_path(A) == os.path.join(sessionchat._statusline_dir(), sessionchat.STATUSLINE_NAME.format(sid=A))
    assert feeder.FILE_MAX == consolecopy.FILE_MAX


# ── 하위 기록과 작업 출력 ──

def test_subagents(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    d = p.parent / A / "subagents"
    d.mkdir(parents=True)
    (d / "agent-1.jsonl").write_bytes(line(1))
    (d / "agent-1.meta.json").write_text('{"description": "x"}')
    w.feeder()
    w.run()
    top = f"projects/-srv-x/{A}/subagents/"
    assert w.got(top + "agent-1.jsonl") == line(1)
    assert w.got(top + "agent-1.meta.json") == b'{"description": "x"}'
    (d / "agent-2.jsonl").write_bytes(line(5))
    w.run(2)
    assert w.got(top + "agent-2.jsonl") == line(5)
    w.run(feeder.QUIET_SEC + 5)                     # 조용해진 것도 다시 자라면 본다
    with open(d / "agent-1.jsonl", "ab") as f:
        f.write(line(2))
    w.run(feeder.SLOW_SEC + 0.5)
    assert w.got(top + "agent-1.jsonl") == line(1) + line(2)


def test_task_output_keeps_the_tail(w):
    w.mp.setattr(feeder, "TASK_MAX", 40_000)
    w.session(A, 11)
    w.rec(A, line(1))
    d = w.tmp / "claude-tmp" / "-other" / A / "tasks"       # 기록의 프로젝트 이름과 다르다
    d.mkdir(parents=True)
    p = d / "b1.output"
    p.write_bytes(b"0123456\n" * 10)
    os.symlink(p, d / "b2.output")
    w.feeder()
    w.run(3)
    f = f"tasks/-other/{A}/tasks/b1.output"
    assert w.got(f) == p.read_bytes()
    assert w.got(f"tasks/-other/{A}/tasks/b2.output") is None
    for i in range(12):
        with open(p, "ab") as fh:
            fh.write(b"%06d-\n" % i * 1200)
        w.run(2.5)
        got = w.got(f)
        assert p.read_bytes().endswith(got) and len(got) <= 40_000
        assert len(got) >= min(20_000 - 8, p.stat().st_size) and got[:1].isdigit() and got[6:8] in (b"-\n", b"6\n")
    assert len(w.wire.of("put", f)) < 9


@pytest.mark.parametrize("ended", [False, True])
def test_label_removed_while_cut_off(w, ended):
    w.session(A, 11)
    d = w.rec(A, line(1)).parent / A / "subagents"
    d.mkdir(parents=True)
    (d / "agent-1.jsonl").write_bytes(line(1))
    (d / "agent-1.meta.json").write_text("{}")
    w.feeder(loopback=not ended)
    w.run(3)
    f = f"projects/-srv-x/{A}/subagents/agent-1.meta.json"
    assert w.got(f) == b"{}"
    os.unlink(d / "agent-1.meta.json")
    if ended:
        w.end(11)
    w.again(loopback=not ended)
    w.run(8)
    assert w.got(f) is None and w.got(f[:-10] + ".jsonl") == line(1)


def test_removed_task_outputs_are_forgotten(w):
    w.session(A, 11)
    d = w.tmp / "claude-tmp" / "-srv-x" / A / "tasks"
    w.rec(A, line(1))
    d.mkdir(parents=True)
    for i in range(20):
        (d / f"b{i}.output").write_text("x")
    w.feeder()
    w.run(5)
    n = len(w.f.files)
    for i in range(1, 20):
        os.unlink(d / f"b{i}.output")
    w.run(5)
    assert len(w.f.sessions[A].tasks) == 1 and len(w.f.files) == n - 19
    assert w.got(f"tasks/-srv-x/{A}/tasks/b7.output") == b"x"
    os.unlink(d / "b0.output")
    d.rmdir()
    w.run(5)
    assert not w.f.sessions[A].tasks


def test_one_job_through_two_sessions_and_back(w):
    path = w.session(A, 11)
    q = w.job(A)

    def turn(sid):
        with open(path) as f:
            d = json.load(f)
        with open(path, "w") as f:
            json.dump(dict(d, sessionId=sid), f)
    w.feeder()
    w.run(3)
    turn(B)
    w.run(3)
    turn(A)
    w.run(700)                                      # B 를 놓았다
    assert B not in w.f.sessions
    q.write_text('{"state": "done"}')
    w.run(3)
    assert w.got(f"jobs/{A[:8]}/state.json") == b'{"state": "done"}'


# ── 사실 ──

def test_facts_come_after_the_record_and_describe_it(w):
    w.session(A, 11)
    p = w.rec(A, b"".join(line(n) for n in range(3000)))
    seen = []
    real = w.wire.sink._on_facts

    def on(head, data):
        got = json.loads(data)
        have = w.got(rel(A))
        seen.append(got["stamp"][1] <= len(have) and p.read_bytes().startswith(have))
        return real(head, data)
    w.wire.sink._on_facts = on
    w.feeder()
    w.run()
    for n in range(5):
        with open(p, "ab") as f:
            f.write(line(n))
        w.run(0.7)
    w.run(12)
    assert len(seen) >= 3 and all(seen)
    st = os.stat(p)
    got = json.loads(w.got(f"facts/{A}.json"))
    assert got == sessfacts.compute(str(p)) and got["stamp"] == [st.st_mtime_ns, st.st_size]


def test_facts_wait_for_the_bytes_they_describe(w):
    w.session(A, 11)
    p = w.rec(A, line(1) + line(2))
    real, how = sessfacts.compute, ["grow", "rewrite"]
    stamps = []

    def compute(path, prev=None, *, scan=True):
        do = how.pop() if how else ""
        if do:                                      # 재기 직전에 자랐다
            with open(p, "ab") as f:
                f.write(line(3) * 9)
        got = real(path, prev, scan=scan)
        stamps.append(got["stamp"][1])
        if do == "rewrite":                         # 그 몫을 보내기 앞에 통째로 바뀌었다
            p.write_bytes(line(5, "가" * 200) * 3000)
            w.wire.acks = False
        return got
    w.mp.setattr(sessfacts, "compute", compute)
    w.feeder()
    w.run(2)
    assert stamps and w.wire.of("put", rel(A)) and not w.wire.of("facts")
    w.wire.acks = True
    w.run(4)
    sizes, have = [], 0
    for h, d in w.wire.log:
        if h.get("f") == rel(A) and h["feed"] in ("add", "put"):
            have = h["at"] + h["len"]
        elif h["feed"] == "facts":
            sizes.append((json.loads(d)["stamp"][1], have))
    assert sizes and all(a == b for a, b in sizes)
    assert w.got(rel(A)) == p.read_bytes()


def test_facts_at_most_once_a_second_and_scan_every_ten(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    calls, real = [], sessfacts.compute

    def compute(path, prev=None, *, scan=True):
        calls.append((w.t, scan))
        return real(path, prev, scan=scan)
    w.mp.setattr(sessfacts, "compute", compute)
    w.feeder()
    for n in range(60):
        with open(p, "ab") as f:
            f.write(line(n))
        w.run(0.2)
    at = [t for t, _ in calls]
    assert 8 <= len(at) <= 14 and min(b - a for a, b in zip(at, at[1:])) >= feeder.FACT_SEC
    assert 1 <= sum(s for _, s in calls) <= 2
    w.run(12)
    assert calls[-1][1]                             # 조용해져도 밀린 scan 은 한다
    n = len(calls)
    w.run(5)
    assert len(calls) == n
    w.end(11)
    w.run(5)
    assert [s for _, s in calls[n:]] == [True]      # 끝나면 한 번 더


def test_facts_leave_two_thirds_of_a_core(w):
    """바쁜 세션이 많아도 뽑은 시간의 두 배를 쉰다. 쉬는 시간은 뽑기가 끝난 때부터 센다."""
    for i in range(6):
        w.session(f"{i:08d}-0", 20 + i)
        w.rec(f"{i:08d}-0", line(i))
    used, at, real = [0.0], [], sessfacts.compute

    def compute(*a, **k):
        at.append(w.t)
        used[0] += 0.1
        w.t += 0.1
        return real(*a, **k)
    w.mp.setattr(sessfacts, "compute", compute)
    w.mp.setattr(feeder.time, "thread_time", lambda: used[0])
    w.feeder()
    w.run(4)
    assert len(at) >= 6
    assert min(b - a for a, b in zip(at, at[1:])) >= 0.3 - 1e-6


def test_facts_of_a_rewritten_record_are_thrown_away(w):
    w.session(A, 11)
    p = w.rec(A, line(1) + line(2))
    real = sessfacts.compute
    hit = []

    def compute(path, prev=None, *, scan=True):
        got = real(path, prev, scan=scan)
        if not hit:
            hit.append(1)
            p.write_bytes(line(5) * 6)
        return got
    w.mp.setattr(sessfacts, "compute", compute)
    w.feeder()
    w.run(4)
    assert [json.loads(d)["stamp"][1] for _, d in w.wire.of("facts")] == [len(line(5) * 6)]


# ── 끝난 세션 ──

def test_ended_session_is_watched_ten_more_minutes(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.run()
    w.end(11)
    w.run(300)
    assert lives(w)[-1]["rows"] == []
    with open(p, "ab") as f:
        f.write(line(2))
    w.run(1)
    assert w.got(rel(A)) == p.read_bytes()
    w.run(320)
    assert not w.f.sessions and not w.f.files


def whole_story(w, sid, p):
    """끝난 세션의 마지막 모습이 거울에 다 섰나."""
    assert w.got(rel(sid, p.parent.name)) == p.read_bytes()
    assert w.got(f"jobs/{sid[:8]}/state.json") == (w.tmp / "jobs" / sid[:8] / "state.json").read_bytes()
    assert json.loads(w.got(f"facts/{sid}.json")) == sessfacts.compute(str(p))


@pytest.mark.parametrize("loopback", [True, False])
@pytest.mark.parametrize("old", [False, True])
def test_session_that_ended_while_cut_off(w, loopback, old):
    w.session(A, 11)
    w.job(A)
    p = w.rec(A, line(1))
    w.feeder(loopback=loopback)
    w.run(3)
    w.again(loopback=loopback)
    w.wire.old = old
    with open(p, "ab") as f:
        f.write(line(2))
    w.job(A, "done")
    w.end(11)
    w.run(10)
    whole_story(w, A, p)
    assert not w.f.sessions and not w.f.files and not w.f.probes        # 다 올리면 곧바로 놓는다


def test_only_the_last_lines_were_missed(w):
    """잡 상태는 갔는데 그 뒤의 줄이 못 갔다."""
    w.session(A, 11)
    w.job(A, "done")
    p = w.rec(A, line(1))
    w.feeder()
    w.run(3)
    w.again()
    with open(p, "ab") as f:
        f.write(line(2))
    w.end(11)
    w.run(10)
    whole_story(w, A, p)


@pytest.mark.parametrize("loopback", [True, False])
def test_session_that_lived_between_two_looks(w, loopback):
    w.session(A, 11)
    w.rec(A, line(1))
    w.feeder(loopback=loopback)
    w.run(3)
    p = w.rec(B, line(1) + line(2))
    w.job(B, "done")
    w.run(8)
    whole_story(w, B, p)
    with open(p, "ab") as f:                        # 놓은 뒤에 잡이 또 바뀌면 다시 태운다
        f.write(line(3))
    w.job(B, "stopped")
    w.run(8)
    whole_story(w, B, p)


@pytest.mark.parametrize("loopback", [True, False])
def test_session_that_lived_while_cut_off(w, loopback):
    p = w.rec(B, line(1), proj="-else")             # 폴더 이름이 잡의 것과 다르다
    w.job(B, "done", ago=60)
    w.feeder(loopback=loopback)
    w.run(8)
    whole_story(w, B, p)


def test_old_jobs_never_mirrored_stay_out_of_loopback(w):
    p = w.rec(B, line(1))
    w.job(B, "done", ago=2 * 86400)
    w.feeder()
    w.run(8)
    assert w.got(rel(B)) is None and w.got(f"jobs/{B[:8]}/state.json") is None
    w.again(loopback=False)
    w.run(8)
    whole_story(w, B, p)
    w.job(B, "stopped", ago=86400)                  # 거울에 묵은 것이 섰으면 loopback 도 고친다
    w.again()
    w.run(8)
    whole_story(w, B, p)


def test_ended_session_without_a_job(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.run(3)
    w.again()
    with open(p, "ab") as f:
        f.write(line(2))
    w.end(11)
    w.rec(B, line(1))                               # 거울이 모르는 것은 안 싣는다
    w.run(8)
    assert w.got(rel(A)) == p.read_bytes() and w.got(rel(B)) is None


def _away(w, sid, how):
    d = w.tmp / "jobs" / sid[:8]
    if how == "archived":
        (w.tmp / "jobs-archive").mkdir(exist_ok=True)
        os.rename(d, w.tmp / "jobs-archive" / sid[:8])
    else:
        shutil.rmtree(d)


@pytest.mark.parametrize("loopback", [True, False])
@pytest.mark.parametrize("how", ["archived", "removed"])
@pytest.mark.parametrize("when", ["live", "ended", "let-go", "cut-off"])
def test_a_job_that_went_away_leaves_the_mirror(w, how, when, loopback):
    """`claude agents` 가 더는 안 내는 잡이다. 거울에 `blocked` 로 남으면 끝난 세션이 영영 서 있다."""
    w.session(A, 11)
    w.session(B, 12)
    for sid in (A, B):
        w.job(sid, "blocked")
        (w.tmp / "jobs" / sid[:8] / "timeline.jsonl").write_text("{}\n")
        w.rec(sid, line(1))
    w.feeder(loopback=loopback)
    w.run(3)
    files = [f"jobs/{A[:8]}/{n}" for n in ("state.json", "timeline.jsonl")]
    assert all(map(w.got, files))
    if when != "live":
        w.end(11)
        w.run(700 if when == "let-go" else 2)
    if when == "cut-off":
        with open(w.tmp / "projects" / "-srv-x" / f"{A}.jsonl", "ab") as f:
            f.write(line(2))
    _away(w, A, how)
    if when == "cut-off":
        w.again(loopback=loopback)
    w.run(8)
    assert not any(map(w.got, files))
    assert w.got(rel(A)) == (w.tmp / "projects" / "-srv-x" / f"{A}.jsonl").read_bytes()
    assert w.got(f"jobs/{B[:8]}/state.json") and w.got(f"jobs/{B[:8]}/timeline.jsonl")
    n = len(w.wire.of("drop", "jobs/*"))
    w.run(20)
    assert len(w.wire.of("drop", "jobs/*")) == n    # 바뀔 때만 말한다


@pytest.mark.parametrize("how", ["missing", "unreadable"])
def test_unread_job_folder_drops_nothing(w, how):
    w.session(A, 11)
    w.job(A, "blocked")
    w.rec(A, line(1))
    w.feeder()
    w.run(3)
    w.end(11)
    w.run(700)
    real, top = os.scandir, str(w.tmp / "jobs")
    if how == "missing":
        os.rename(top, top + "-x")
    else:
        w.mp.setattr(os, "scandir", lambda d=".": (_ for _ in ()).throw(OSError(5, "I/O")) if str(d) == top else real(d))
    w.run(5)
    w.again()
    w.run(5)
    assert w.got(f"jobs/{A[:8]}/state.json")


def test_a_job_born_after_the_scan_is_not_dropped(w):
    w.session(A, 11)
    w.job(A)
    w.feeder()
    w.run(3)
    f, real = w.f, w.f._scan_jobs

    def scan(first):
        yield from real(first)
        if B[:8] not in f.job_seen:                 # 훑은 뒤, 말하기 앞에 섰다
            w.session(B, 12)
            w.job(B, "blocked")
            f._look_live(w.t)
            f._look_small(f.sessions[B], w.t)
            while f._second(w.t):
                pass
    w.mp.setattr(f, "_scan_jobs", scan)
    w.job("cccccccc-0")                             # 이름의 묶음이 바뀌게
    w.run(4)
    assert w.wire.of("drop", "jobs/*") and w.got(f"jobs/{B[:8]}/state.json")


def test_old_blocked_jobs_go_too(w):
    p = w.rec(B, line(1))
    w.job(B, "blocked", ago=40 * 86400)
    os.utime(p, (time.time() - 40 * 86400,) * 2)
    w.job(A, "blocked", ago=40 * 86400)             # 기록이 없다
    done = "cccccccc-0000-4000-8000-000000000003"
    w.job(done, "done", ago=40 * 86400)
    w.feeder(loopback=False)
    w.run(10)
    whole_story(w, B, p)
    assert w.got(f"jobs/{A[:8]}/state.json") and w.got(f"jobs/{done[:8]}/state.json") is None


@pytest.mark.parametrize("old", [False, True])
def test_reconnect_with_nothing_missed_sends_nothing(w, old):
    w.session(A, 11)
    w.job(A)
    w.rec(A, line(1))
    w.feeder()
    w.run(3)
    w.job(A, "done")
    w.end(11)
    w.run(20)
    w.again()
    w.wire.old = old
    w.run(10)
    assert {h["feed"] for h, _ in w.wire.log if h.get("f") != "jobs/*"} == {"live", "ask"} and not w.f.sessions
    n = len(w.wire.of("ask"))
    w.run(30)
    assert len(w.wire.of("ask")) == n


def test_many_ended_sessions_go_a_few_at_a_time(w):
    sids = [f"{i:08x}-0000-4000-8000-000000000000" for i in range(30)]
    recs = [w.rec(s, line(1)) for s in sids]
    for s in sids:
        w.job(s, "done", ago=60)
    w.feeder()
    most = 0
    for _ in range(60):
        w.run(1)
        most = max(most, len(w.f.sessions))
    for s, p in zip(sids, recs):
        whole_story(w, s, p)
    assert 1 <= most <= 8 and not w.f.sessions


def test_facts_of_live_sessions_come_before_the_ended(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    for i in range(1, 7):
        sid = f"{i:08x}-0000-4000-8000-000000000000"
        w.rec(sid, line(i))
        w.job(sid, "done", ago=60)
    used, order, real = [0.0], [], sessfacts.compute

    def compute(path, *a, **k):
        order.append(path == str(p))
        used[0] += 1
        return real(path, *a, **k)
    w.mp.setattr(sessfacts, "compute", compute)
    w.mp.setattr(feeder.time, "thread_time", lambda: used[0])       # 하나 뽑고 2초를 쉰다
    w.feeder()
    for i in range(10):
        with open(p, "ab") as f:
            f.write(line(i))
        w.run(2.5)
    assert sum(order[:5]) >= 4


def test_ended_session_waits_out_a_full_disk(w):
    p = w.rec(B, line(1))
    w.job(B, "done")
    w.feeder()
    real = mirror._write
    w.mp.setattr(mirror, "_write", lambda *a: (_ for _ in ()).throw(OSError(28, "가득")))
    w.run(6)
    w.mp.setattr(mirror, "_write", real)
    w.run(20)
    whole_story(w, B, p)


def test_refused_facts_are_drawn_again(w):
    p = w.rec(B, line(1))
    w.job(B, "done")
    w.feeder()
    real, n = mirror.Sink._on_facts, []

    def on(sink, head, data):
        n.append(w.t)
        if len(n) < 3:
            raise OSError(28, "No space left on device")
        return real(sink, head, data)
    w.mp.setattr(mirror.Sink, "_on_facts", on)
    w.run(30)
    whole_story(w, B, p)
    assert len(n) == 3 and min(b - a for a, b in zip(n, n[1:])) >= 4 and not w.f.sessions


def full(w, on=True, real=mirror._write):
    """관제소의 디스크가 찼다."""
    w.mp.setattr(mirror, "_write", (lambda *a: (_ for _ in ()).throw(OSError(28, "가득"))) if on else real)


def all_files(w, sid):
    """세션 하나의 온갖 파일 → `{거울의 자리: 원본}`. 기록과 잡 상태는 벌써 있다."""
    p = w.tmp / "projects" / "-srv-x" / f"{sid}.jsonl"
    subs, tasks = p.with_suffix("") / "subagents", w.tmp / "claude-tmp" / "-else" / sid / "tasks"     # 워크트리로 옮긴 세션
    out = {f"jobs/{sid[:8]}/timeline.jsonl": w.tmp / "jobs" / sid[:8] / "timeline.jsonl",
           f"{rel(sid)[:-6]}/subagents/a.jsonl": subs / "a.jsonl",
           f"{rel(sid)[:-6]}/subagents/a.meta.json": subs / "a.meta.json",
           f"tasks/-else/{sid}/tasks/b1.output": tasks / "b1.output"}
    for q in out.values():
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_bytes(b"{}\n")
    return out


@pytest.mark.parametrize("sec", [30, 700, 2500])
@pytest.mark.parametrize("loopback", [True, False])
def test_session_that_ended_while_the_disk_was_full(w, sec, loopback):
    """못 적는 사이가 세션을 더 보는 시간보다 길어도 풀리면 끝난 모습이 선다."""
    w.session(A, 11)
    w.session(B, 12)
    p = w.rec(A, line(1))
    w.job(A)
    files = all_files(w, A)
    w.feeder(loopback=loopback)
    w.run(5)
    full(w)
    for q in (p, *files.values()):
        with open(q, "ab") as f:
            f.write(line(2))
    w.job(A, "done")
    w.end(11)
    w.run(sec)
    full(w, False)
    w.run(200)
    whole_story(w, A, p)
    assert {r: w.got(r) for r in files} == {r: q.read_bytes() for r, q in files.items()}
    w.run(700)
    assert set(w.f.sessions) == {B} and not w.f.owed


@pytest.mark.parametrize("job", [True, False])
@pytest.mark.parametrize("folder", ["jobs", "projects"])
def test_one_folder_that_cannot_be_written_for_long(w, folder, job):
    if folder == "jobs" and not job:
        return
    w.session(A, 11)
    p = w.rec(A, line(1))
    if job:
        w.job(A)
    w.feeder()
    w.run(5)
    real = mirror.Sink._dir

    def deny(sink, parts, create):
        if create and parts[0] == folder:
            raise OSError(13, "Permission denied")
        return real(sink, parts, create)
    w.mp.setattr(mirror.Sink, "_dir", deny)
    with open(p, "ab") as f:
        f.write(line(2))
    if job:
        w.job(A, "done")
    w.end(11)
    w.run(2000)
    w.mp.setattr(mirror.Sink, "_dir", real)
    w.run(700)
    assert w.got(rel(A)) == p.read_bytes() and json.loads(w.got(f"facts/{A}.json")) == sessfacts.compute(str(p))
    if job:
        whole_story(w, A, p)


def test_sessions_that_never_stand_leave_room_for_the_others(w):
    bad = [f"{i:08x}-0000-4000-8000-000000000000" for i in range(20)]
    for s in bad:
        w.rec(s, line(1))
        w.job(s, "done", ago=60)
    real = mirror.Sink._on_put
    w.mp.setattr(mirror.Sink, "_on_put", lambda sink, h, d: (_ for _ in ()).throw(OSError(13, "거절"))
                 if h["f"].split("/")[1] in {s[:8] for s in bad} else real(sink, h, d))
    w.feeder()
    w.run(2500)
    p = w.rec(B, line(1))
    w.job(B, "done")
    w.run(15)
    whole_story(w, B, p)


@pytest.mark.parametrize("loopback", [True, False])
@pytest.mark.parametrize("what", ["timeline", "a.jsonl", "a.meta", "b1.output"])
@pytest.mark.parametrize("ago", [60, 5 * 86400])
def test_side_file_that_was_missed_while_cut_off(w, loopback, what, ago):
    """기록, 잡 상태, 사실은 다 섰는데 나머지 하나가 덜 선 채 끊기고 세션이 끝났다."""
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.job(A, "done", ago=ago)
    files = all_files(w, A)
    w.feeder(loopback=loopback)
    w.run(70)
    assert all(map(w.got, files))
    [src] = [q for r, q in files.items() if what in r]
    with open(src, "ab") as f:
        f.write(b"{}\n")
    w.end(11)
    w.again(loopback=loopback)
    w.run(30)
    whole_story(w, A, p)
    assert {r: w.got(r) for r in files} == {r: q.read_bytes() for r, q in files.items()}
    w.again(loopback=loopback)
    w.run(30)
    assert not [h for h, _ in w.wire.log if h["feed"] in ("add", "put", "facts")] and not w.f.probes


@pytest.mark.parametrize("times", [1, 2, 3])
def test_ended_session_is_kept_until_a_refused_label_stands(w, times):
    """거절된 이름표는 쉬었다가 `META_SEC` 의 다음 차례에야 다시 본다. 그사이에 다 섰다고 놓으면 안 된다."""
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.job(A)
    files = all_files(w, A)
    [(r, q)] = [(r, q) for r, q in files.items() if r.endswith(".meta.json")]
    w.feeder()
    w.run(70)
    q.write_bytes(b'{"n": 2}')
    w.job(A, "done")
    w.end(11)
    real, n = mirror.Sink._on_put, []

    def on(sink, head, data):
        if head["f"] == r and len(n) < times:
            n.append(w.t)
            raise OSError(28, "가득")
        return real(sink, head, data)
    w.mp.setattr(mirror.Sink, "_on_put", on)
    w.again()
    w.run(60)
    assert len(n) == times and w.got(r) == q.read_bytes() and not w.f.sessions
    whole_story(w, A, p)


def test_timeline_removed_while_cut_off(w):
    w.session(A, 11)
    w.rec(A, line(1))
    w.job(A, "done")
    files = all_files(w, A)
    w.feeder()
    w.run(70)
    os.unlink(w.tmp / "jobs" / A[:8] / "timeline.jsonl")
    w.end(11)
    w.again()
    w.run(30)
    assert [r for r in files if w.got(r) is None] == [f"jobs/{A[:8]}/timeline.jsonl"]


def test_long_task_output_that_stands_is_not_sent_again(w):
    """거울은 5MB 를 넘는 작업 출력의 끝만 가졌다."""
    w.mp.setattr(feeder, "TASK_MAX", 20_000)
    w.session(A, 11)
    w.rec(A, line(1))
    w.job(A, "done")
    [q] = [q for r, q in all_files(w, A).items() if r.startswith("tasks/")]
    q.write_bytes(b"".join(line(n) for n in range(300)))
    w.feeder()
    w.run(70)
    r = f"tasks/-else/{A}/tasks/b1.output"
    assert 0 < len(w.got(r)) <= 20_000 and q.read_bytes().endswith(w.got(r))
    w.end(11)
    w.again()
    w.run(10)
    assert not w.wire.of("put") and not w.wire.of("add")
    with open(q, "ab") as f:
        f.write(line(999))
    w.again()
    w.run(10)
    assert w.got(r).endswith(line(999)) and q.read_bytes().endswith(w.got(r))


@pytest.mark.parametrize("loopback", [True, False])
@pytest.mark.parametrize("gone", [True, False])
@pytest.mark.parametrize("ago", [0, 20 * 86400])
def test_record_the_full_disk_left_empty(w, loopback, gone, ago):
    """꽉 찬 디스크는 이름만 세운다. 그 뒤 끊긴 사이에 잡까지 없어져도 빈 대화로 남지 않는다."""
    w.feeder(loopback=loopback)
    w.run(2)
    full(w)
    p = w.rec(A, line(1))
    os.utime(p, (time.time() - ago,) * 2)
    if not ago:
        w.session(A, 11)
    w.job(A, "blocked", ago=ago)
    if ago:
        w.again(loopback=loopback)
    w.run(4)
    assert mirror.transcript(A) is None
    if not ago:
        w.end(11)
    if gone:
        _away(w, A, "removed")
    full(w, False)
    w.again(loopback=loopback)
    w.run(30)
    assert w.got(rel(A)) in ((p.read_bytes(), None) if gone or loopback and ago else (p.read_bytes(),))


@pytest.mark.parametrize("loopback", [True, False])
def test_empty_file_left_by_a_dead_bridge_is_filled(w, loopback):
    p = w.rec(A, line(1))
    os.utime(p, (time.time() - 3 * 86400,) * 2)
    q = os.path.join(mirror.root(), "w1", rel(A))
    os.makedirs(os.path.dirname(q))
    open(q, "wb").close()                           # 만들자마자 죽었고, 끊긴 사이에 잡이 없어졌다
    w.again(loopback=loopback)
    w.run(10)
    assert w.got(rel(A)) == p.read_bytes()


def test_old_record_stands_whole_or_not_at_all(w):
    """묵은 막힌 잡의 기록은 잡이 없어지면 다음에 이을 때 안 견준다."""
    p = w.rec(A, b"".join(line(n, "가" * 200) for n in range(3000)))
    os.utime(p, (time.time() - 20 * 86400,) * 2)
    w.job(A, "blocked", ago=20 * 86400)
    w.feeder(loopback=False)
    w.wire.acks = False
    w.run(4)
    assert w.got(rel(A)) is None and w.wire.of("put", rel(A))
    w.again(loopback=False)
    w.run(10)
    whole_story(w, A, p)


@pytest.mark.parametrize("how", ["removed", "renumbered"])
def test_record_whose_job_went_elsewhere_while_being_compared(w, how):
    """잡 폴더는 훑을 때 있었는데 읽을 때는 없거나 딴 세션의 것이다."""
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.job(A)
    w.feeder()
    w.run(3)
    with open(p, "ab") as f:
        f.write(line(2))
    w.end(11)
    w.again()
    if how == "renumbered":
        w.job(A, "done", sessionId=B)
    else:
        real = w.f._probe

        def probe(old):
            if old[1] and os.path.isdir(w.tmp / "jobs" / A[:8]):
                _away(w, A, "removed")
            return real(old)
        w.mp.setattr(w.f, "_probe", probe)
    w.run(10)
    assert w.got(rel(A)) == p.read_bytes()


def test_unanswered_comparison_is_not_taken_for_absence(w):
    """잡이 없는 세션의 물음이 다 답을 못 받았다."""
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.run(3)
    with open(p, "ab") as f:
        f.write(line(2))
    w.end(11)
    w.again()
    w.wire.cut = True
    w.run(200)
    w.wire.cut = False
    w.run(100)
    assert w.got(rel(A)) == p.read_bytes()


def test_questions_about_the_ended_stand_behind_the_live(w):
    w.session(A, 11)
    w.rec(A, line(1))
    w.job(A, "done")
    d = all_files(w, A)[f"{rel(A)[:-6]}/subagents/a.jsonl"].parent
    for i in range(400):
        (d / f"b{i}.jsonl").write_bytes(line(i))
    w.feeder()
    w.run(20)
    w.end(11)
    w.again()
    w.drip = True
    for _ in range(3000):
        if len(w.wire.of("ask")) > 60:
            break
        w.step()
        w.t += 0.01
    w.session(B, 12)
    w.rec(B, line(1))
    n = None
    for _ in range(3000):
        w.step()
        w.t += 0.01
        if n is None and B in w.f.sessions:
            n = len(w.wire.of("ask"))
        if w.wire.of("ask", rel(B)):
            break
    assert n and w.wire.of("ask", rel(B)) and len(w.wire.of("ask")) - n <= 40 and len(w.f.probe_asks) > 200


@pytest.mark.parametrize("what", ["a.jsonl", "b1.output"])
def test_file_born_in_the_same_tick_as_the_listing(w, what):
    """폴더의 수정 시각은 몇 ms 단위라, 훑은 바로 뒤에 선 파일이 그 시각을 안 바꿀 수 있다."""
    w.session(A, 11)
    w.rec(A, line(1))
    w.job(A)
    [(r, q)] = [(r, q) for r, q in all_files(w, A).items() if what in r]
    first = q.with_name("z" + q.name)
    os.rename(q, first)
    now = time.time_ns()
    os.utime(q.parent, ns=(now, now))
    w.feeder(clock=lambda: now / 1e9 + w.t - 1000)
    w.run(0.01)
    assert w.f.sessions[A].subs if what == "a.jsonl" else w.f.sessions[A].tasks
    q.write_bytes(line(2))
    os.utime(q.parent, ns=(now, now))
    w.run(5)
    assert w.got(r) == line(2)


def test_time_before_size_in_one_step_is_not_a_rewrite(w):
    """쓰기 하나는 시각을 먼저, 크기를 나중에 바꾼다. 그 틈에 한 걸음이 두 번 볼 수 있다(재기, 사실을 뽑은 뒤)."""
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.feeder()
    w.run(12)
    x = w.f.sessions[A].main
    t = time.time_ns()
    os.utime(p, ns=(t, t))
    w.f._look_at(x, w.t)
    w.f._look_at(x, w.t)
    assert not x.put and w.f.restarts == 0
    w.f._look_at(x, w.t + 0.2)
    assert x.put                                    # 그대로면 정말 다시 쓰인 것이다


def test_a_broken_registry_is_not_silence(w):
    """산 목록을 못 내도 말은 이어진다 — 짝은 30초 말이 없으면 죽은 줄 안다."""
    w.session(A, 11)
    w.rec(A, line(1))
    w.feeder()
    w.run(5)
    w.pids[99] = "100"
    (w.tmp / "sessions" / "99.json").write_text("{")
    w.run(3)
    n, m = len(w.wire.log), len(lives(w))
    w.run(30)
    assert 8 <= len(w.wire.log) - n <= 11 and len(lives(w)) == m and w.wire.sink.errors == 0
    os.unlink(w.tmp / "sessions" / "99.json")
    w.run(3)
    n = len(w.wire.of("ask"))
    w.run(20)
    assert len(lives(w)) > m and len(w.wire.of("ask")) == n


def test_session_waking_while_it_is_being_compared(w):
    w.session(A, 11)
    w.job(A)
    p = w.rec(A, line(1))
    w.feeder()
    w.run(3)
    w.end(11)
    w.again()
    w.drip = True
    for _ in range(300):
        if w.wire.of("ask", rel(A)):
            break
        w.step()
        w.t += 0.01
    assert w.wire.of("ask", rel(A))
    w.session(A, 12)
    w.job(A, "blocked")
    with open(p, "ab") as f:
        f.write(line(2))
    w.t += 1
    for _ in range(300):
        w.step()
        w.t += 0.02
    whole_story(w, A, p)
    assert w.f.sessions[A].ended is None and not w.f.sessions[A].past and not w.f.pasts


# ── 한 세션의 탈 ──

def test_facts_that_raise_rest_only_that_session(w, capfd):
    for sid, pid in ((A, 11), (B, 12)):
        w.session(sid, pid)
        w.rec(sid, line(1))
    pa, pb = (w.tmp / "projects" / "-srv-x" / f"{s}.jsonl" for s in (A, B))
    real, at, bad = sessfacts.compute, [], [True]

    def compute(path, prev=None, *, scan=True):
        if path == str(pa) and bad[0]:
            at.append(w.t)
            raise AttributeError("'list' object")
        return real(path, prev, scan=scan)
    w.mp.setattr(sessfacts, "compute", compute)
    w.feeder()
    w.run(60)
    gaps = [b - a for a, b in zip(at, at[1:])]
    assert len(at) >= 3 and gaps[0] >= 4 and all(b > a * 1.5 for a, b in zip(gaps, gaps[1:]))
    n = len(lives(w))
    for p in (pa, pb):
        with open(p, "ab") as f:
            f.write(line(2))
    w.run(5)
    assert w.got(rel(A)) == pa.read_bytes()                         # 기록은 그대로 간다
    assert json.loads(w.got(f"facts/{B}.json")) == real(str(pb))
    assert len(lives(w)) > n
    bad[0] = False
    w.run(120)
    assert json.loads(w.got(f"facts/{A}.json")) == real(str(pa))
    err = capfd.readouterr().err
    assert A in err and "AttributeError" in err and "'list' object" not in err


def test_record_turned_fifo_does_not_stop_the_feeder(w):
    w.session(A, 11)
    p = w.rec(A, line(1))
    real, hit = sessfacts.compute, []

    def compute(*a, **k):
        if not hit:                                 # 잰 뒤에 바뀌었다
            os.unlink(p)
            os.mkfifo(p)
        t = threading.Thread(target=lambda: hit.append(real(*a, **k)), daemon=True)
        t.start()
        t.join(5)
        if t.is_alive():
            os.close(os.open(p, os.O_WRONLY | os.O_NONBLOCK))
            pytest.fail("여는 데서 멈췄다")
        return hit[-1]
    w.mp.setattr(sessfacts, "compute", compute)
    w.feeder()
    w.run(10)
    assert hit[0] is None and len(lives(w)) >= 3


@pytest.mark.parametrize("what", ["_look_recs", "_look_small", "_look_subs", "_look_tasks"])
def test_a_look_that_raises_rests_only_that_session(w, what):
    for sid, pid in ((A, 11), (B, 12)):
        w.session(sid, pid)
        w.rec(sid, line(1))
    f, n = w.feeder(), []
    real = getattr(f, what)

    def look(s, *a):
        if s.sid == A:
            n.append(1)
            raise TypeError("x")
        return real(s, *a)
    w.mp.setattr(f, what, look)
    w.run(20)
    assert w.got(rel(B)) == line(1) and len(lives(w)) >= 6 and 1 <= len(n) <= 4


def test_a_piece_that_raises_rests_only_that_file(w):
    for sid, pid in ((A, 11), (B, 12)):
        w.session(sid, pid)
        w.rec(sid, line(1))
    real, n = feeder._Rec.piece, []

    def piece(x):
        if A in x.rel and len(n) < 2:
            n.append(1)
            raise ValueError("x")
        return real(x)
    w.mp.setattr(feeder._Rec, "piece", piece)
    w.feeder()
    w.run(4)
    assert w.got(rel(B)) == line(1) and len(n) == 1
    w.run(30)
    assert w.got(rel(A)) == line(1)


@pytest.mark.parametrize("what", ["_scan_jobs", "_probe", "_judge"])
def test_a_fault_in_catching_up_does_not_stop_the_feeder(w, what, capfd):
    w.session(A, 11)
    p = w.rec(A, line(1))
    w.rec(B, line(1))
    w.job(B, "done")
    w.feeder()
    n = []

    def boom(*a):
        n.append(1)
        raise TypeError("x")
    with w.mp.context() as m:
        m.setattr(w.f, what, boom)
        w.run(30)
    assert w.got(rel(A)) == p.read_bytes() and len(lives(w)) >= 9 and 1 <= len(n) <= 8
    assert capfd.readouterr().err.count("\n") == len(n)


def test_a_socket_name_that_cannot_be_a_file(w):
    w.session(A, 11, sock="/tmp/a\0b")
    w.feeder()
    w.step()
    assert lives(w)[0]["rows"][0]["sock_ok"] is False


def test_deep_job_state_does_not_stop_the_feeder(w):
    w.session(A, 11)
    w.job(A).write_text("[" * 200_000)
    w.feeder()
    w.run(5)
    assert len(lives(w)) >= 2


# ── 지난 기록과 증거 ──

def test_sweep_fills_old_records_but_not_ancient(w):
    w.session(A, 11)
    w.rec(A, line(1))
    old = w.rec(B, line(3) * 5000)
    sub = old.parent / B / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-9.jsonl").write_bytes(line(4))
    (sub / "agent-9.meta.json").write_text("{}")
    ancient = w.rec("cccccccc-0", line(9), proj="-old")
    os.utime(ancient, (time.time() - 15 * 86400,) * 2)
    w.feeder(loopback=False)
    w.run(5)
    top = f"projects/-srv-x/{B}"
    assert w.got(top + ".jsonl") == old.read_bytes()
    assert w.got(top + "/subagents/agent-9.jsonl") == line(4)
    assert w.got(top + "/subagents/agent-9.meta.json") == b"{}"
    assert w.got(rel("cccccccc-0", "-old")) is None
    os.truncate(os.path.join(mirror.root(), "w1", top + ".jsonl"), 100)      # 거울이 상했다
    w.run(60)
    assert len(w.got(top + ".jsonl")) == 100
    w.f.lanes[0][3] = w.f.lanes[1][3] = w.t         # 한 시간 뒤
    w.run(5)
    assert w.got(top + ".jsonl") == old.read_bytes()


def test_loopback_fills_nothing(w):
    w.session(A, 11, name="#77 일")
    w.rec(A, line(1))
    w.rec(B, line(3))
    (w.tmp / "proof" / "77").mkdir(parents=True)
    (w.tmp / "proof" / "77" / "a.txt").write_text("x")
    w.feeder()
    w.run(5)
    assert w.got(rel(B)) is None and w.got("proof/77/a.txt") is None


def test_session_waking_during_the_sweep_takes_over(w):
    w.session(A, 11)
    w.rec(A, line(1))
    old = w.rec(B, os.urandom(3 << 20))
    w.feeder(loopback=False)
    while not w.wire.of("add", rel(B)):
        w.step()
        w.t += 0.01
    w.session(B, 12)
    w.run(5)
    with open(old, "ab") as f:
        f.write(line(1))
    w.run(1)
    assert w.got(rel(B)) == old.read_bytes()
    assert not w.wire.of("put", rel(B))
    ats = [h["at"] for h, _ in w.wire.of("add", rel(B))]
    assert len(ats) == len(set(ats))


def test_sweep_waits_for_the_live_sessions(w):
    w.session(A, 11)
    w.rec(A, os.urandom(5 << 20))
    w.rec(B, line(1))
    w.feeder(loopback=False)
    w.run(5)
    order = [h["f"] for h, _ in w.wire.of("add")]
    assert order == [rel(A)] * 80 + [rel(B)]


def test_proof_and_scratch_of_running_issues(w):
    w.session(A, 11, name="#77 2회 일")
    w.rec(A, line(1))
    proof, scratch = w.tmp / "proof" / "77-a", w.tmp / "cache" / "i77" / "deep"
    for d in (proof, scratch, w.tmp / "cache" / "i78"):
        d.mkdir(parents=True)
    (proof / "a.png").write_bytes(os.urandom(200_000))
    (proof / "bad.json").write_text("{")
    (scratch / "b.py").write_text("print()")
    (scratch / "big").write_bytes(b"0" * 3000)
    os.symlink("/etc/passwd", scratch / "link")
    (w.tmp / "cache" / "i78" / "c").write_text("안 도는 이슈")
    w.mp.setattr(consolecopy, "FILE_MAX", 250_000)
    (scratch / "huge").write_bytes(b"0" * 250_001)
    w.feeder(loopback=False)
    w.run(5)
    assert w.got("proof/77-a/a.png") == (proof / "a.png").read_bytes()
    assert w.got("proof/77-a/bad.json") == b"{"
    assert w.got("scratch/i77/deep/b.py") == b"print()"
    for f in ("scratch/i77/deep/link", "scratch/i77/deep/huge", "scratch/i78/c"):
        assert w.got(f) is None
    n = len(w.wire.log)
    (scratch / "b.py").write_text("print(1)")
    os.unlink(scratch / "big")
    w.f.lanes[0][3] = w.f.lanes[1][3] = w.t
    w.run(5)
    assert w.got("scratch/i77/deep/b.py") == b"print(1)" and w.got("scratch/i77/deep/big") is None
    assert not [h for h, _ in w.wire.log[n:] if h.get("f") == "proof/77-a/a.png"]


def test_reconnect_does_not_send_the_same_proof_again(w):
    w.session(A, 11, name="#77 일")
    d = w.tmp / "proof" / "77"
    d.mkdir(parents=True)
    (d / "a.png").write_bytes(os.urandom(100_000))
    w.feeder(loopback=False)
    w.run(3)
    w.again(loopback=False)
    w.run(3)
    assert w.wire.of("ask", "proof/77/a.png") and not w.wire.of("put", "proof/77/a.png")


def test_refused_proof_is_sent_again(w):
    w.session(A, 11, name="#77 일")
    d = w.tmp / "proof" / "77"
    d.mkdir(parents=True)
    (d / "a.png").write_bytes(b"png" * 1000)
    (d / "b.png").write_bytes(os.urandom(200_000))
    real, hit = mirror.Sink._on_put, []

    def on(sink, head, data):
        if head["f"].startswith("proof/") and head["at"] + head["len"] == head["size"] and head["f"] not in hit:
            hit.append(head["f"])
            sink._abandon(head["f"])
            raise OSError(28, "No space left on device")
        return real(sink, head, data)
    w.mp.setattr(mirror.Sink, "_on_put", on)
    w.feeder(loopback=False)
    w.run(40)
    assert len(hit) == 2
    for n in ("a.png", "b.png"):
        assert w.got(f"proof/77/{n}") == (d / n).read_bytes()


def test_proof_changed_in_front_while_cut_off(w):
    w.session(A, 11, name="#77 일")
    d = w.tmp / "proof" / "77"
    d.mkdir(parents=True)
    (d / "a.png").write_bytes(b"a" * 100_000)
    w.feeder(loopback=False)
    w.run(3)
    (d / "a.png").write_bytes(b"b" + b"a" * 99_999)
    w.again(loopback=False)
    w.run(3)
    assert w.got("proof/77/a.png") == (d / "a.png").read_bytes()


def test_secret_names_stay_home_and_only_the_names_are_told(w):
    w.session(A, 11, name="#77 일")
    proof, scratch = w.tmp / "proof" / "77-token", w.tmp / "cache" / "i77"
    for f in (proof / "a.png", proof / ".credentials.json", scratch / "deep" / "service-token", scratch / "x" / "tls.KEY",
              scratch / "cookies" / "one" / "a.txt", scratch / "cookies" / "b.txt", scratch / "ok.txt",
              # 화면이 비밀로 안 보여 주는 이름(`fileview`)
              proof / "firebase-key.json", scratch / "site.toml", scratch / "x" / "db.env", scratch / "people.json",
              scratch / "x" / "copy.db"):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("hush" if f.name not in ("a.png", "ok.txt") else "됨")
    w.mp.setattr(consolecopy, "FILE_MAX", 1000)
    (scratch / "huge").write_bytes(b"0" * 1001)
    w.feeder(loopback=False)
    w.run(5)
    assert w.got("proof/77-token/a.png") and w.got("scratch/i77/ok.txt")
    assert not [h for h, d in w.wire.log if d and b"hush" in d]
    note = "scratch/i77/.mirror-skipped.json"
    got = json.loads(w.got(note))
    assert sorted((r["path"], r["why"]) for r in got["skipped"]) == [
        ("proof/77-token/.credentials.json", "비밀값 이름"), ("proof/77-token/firebase-key.json", "비밀값 이름"),
        ("scratch/i77/cookies/", "비밀값 이름"), ("scratch/i77/deep/service-token", "비밀값 이름"),
        ("scratch/i77/huge", "0MB 넘음"), ("scratch/i77/people.json", "비밀값 이름"), ("scratch/i77/site.toml", "비밀값 이름"),
        ("scratch/i77/x/copy.db", "비밀값 이름"), ("scratch/i77/x/db.env", "비밀값 이름"),
        ("scratch/i77/x/tls.KEY", "비밀값 이름")]
    w.again(loopback=False)
    w.run(5)
    assert not w.wire.of("put", note)               # 그대로면 다시 안 보낸다
    for f in (proof / ".credentials.json", scratch / "deep" / "service-token", scratch / "x" / "tls.KEY", scratch / "huge",
              proof / "firebase-key.json", scratch / "site.toml", scratch / "x" / "db.env", scratch / "people.json",
              scratch / "x" / "copy.db", scratch / "cookies" / "b.txt", scratch / "cookies" / "one" / "a.txt"):
        os.unlink(f)
    for lane in w.f.lanes:
        lane[3] = w.t
    w.run(5)
    assert w.got(note) is None


def test_slow_proof_walk_does_not_hold_the_live_list(w):
    for i in range(5):
        w.session(f"{i:08x}-0", 20 + i, name=f"#{70 + i} 일")
        (w.tmp / "proof" / str(70 + i)).mkdir(parents=True)
        (w.tmp / "proof" / str(70 + i) / "a.txt").write_text("x")
    real = consolecopy._issue_files

    def slow(dirs):
        time.sleep(0.6)
        return real(dirs)
    w.mp.setattr(consolecopy, "_issue_files", slow)
    w.feeder(loopback=False)
    worst, end = 0.0, time.monotonic() + 30
    while w.got("proof/74/a.txt") is None and time.monotonic() < end:
        t0 = time.monotonic()
        w.step()
        worst = max(worst, time.monotonic() - t0)
        w.t += 0.05
    assert w.got("proof/74/a.txt") == b"x" and worst < 0.5


def test_a_step_ends_in_time_whatever_the_lane_does(w):
    """몫마다 조금씩 오래 걸리는 훑기가 이어져도 산 목록을 다시 잴 틈이 난다."""
    w.session(A, 11)
    w.feeder(loopback=False)

    def lane():
        for _ in range(100):
            time.sleep(0.02)
            yield None
    w.f.lanes = [[lane, 3600, None, 0.0]]
    for _ in range(4):
        w.step()
    t0 = time.monotonic()
    w.step()
    assert time.monotonic() - t0 < 0.6


def test_sweep_goes_on_past_a_file_that_vanished(w):
    w.session(A, 11)
    w.rec(A, line(1))
    for i in range(5):
        w.rec(f"cccccccc-{i}", line(i), proj="-old")
    real = os.scandir

    class Gone:
        def __init__(self, e):
            self.name, self.path, self._e = e.name, e.path, e

        def is_file(self, **k):
            return self._e.is_file(**k)

        def is_dir(self, **k):
            return self._e.is_dir(**k)

        def stat(self, **k):
            raise FileNotFoundError(2, "없다")

    class Dir:
        def __init__(self, d):
            self.it = real(d)

        def __enter__(self):
            return iter([Gone(e) if i == 0 else e for i, e in enumerate(self.it)])

        def __exit__(self, *a):
            self.it.close()
    w.mp.setattr(os, "scandir", lambda d=".": Dir(d) if str(d).endswith("-old") else real(d))
    w.feeder(loopback=False)
    w.run(5)
    assert sum(w.got(rel(f"cccccccc-{i}", "-old")) == line(i) for i in range(5)) == 4


def test_nothing_of_another_pc_is_sent(w):
    """이 PC 가 다른 PC 의 거울도 들고 있다. 올리는 것은 제 파일뿐이다."""
    far = mirror.Sink("w9", lambda m: None)
    for sid in (A, B):
        far.take({"feed": "live"}, json.dumps({"rows": [{"sid": sid, "bg": sid[:8]}], "boot": "x"}).encode())
        far.take({"feed": "facts", "sid": sid}, b'{"far": 1}')
        for f in (rel(sid), f"projects/-srv-x/{sid}/subagents/agent-1.jsonl", f"jobs/{sid[:8]}/state.json",
                  f"jobs/{sid[:8]}/timeline.jsonl", f"statusline/{sid}.json", f"session-ctl/{sid}/stop", f"session-ctl/{sid}/cap",
                  f"code-inbox/where/{sid}.json", f"tasks/-srv-x/{sid}/tasks/b1.output", "proof/77/a.png", "scratch/i77/a.txt"):
            data = json.dumps({"far": sid, "sessionId": sid}).encode()
            far.take({"feed": "put", "f": f, "at": 0, "size": len(data), "mtime": time.time_ns()}, data)
    assert far.errors == 0 and mirror.pcs() == ["w9"]
    w.session(A, 11, name="#77 일", cwd="/srv/x")      # 번호는 같고 여기에는 아직 아무 파일이 없다
    w.feeder(loopback=False)
    w.run(10)
    assert not [h for h, d in w.wire.log if d and b'"far"' in d]
    assert {h["feed"] for h, _ in w.wire.log} <= {"live", "ask", "drop"}
    assert [r["sid"] for r in lives(w)[-1]["rows"]] == [A] and w.f.sessions[A].main is None


# ── 떠 두기 ──

PC = "w1"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setattr(wipsnap, "_halted", threading.Event())
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    helpers.git_commit(r, "첫", **{"a.txt": "a\n", ".gitignore": "ig/\nwt-*/\n"})
    return r


def add_wt(repo, name):
    p = repo.parent / name
    git(repo, "worktree", "add", "-q", "-b", name, str(p))
    return p


def claim(**sessions):
    """`see` 에 주는 꼴 — 세션마다 (폴더들, 도는 이슈)."""
    return {globals()[sid]: (frozenset({str(at)}), None) for sid, at in sessions.items()}


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def wipper(clock=None, registered=()):
    said = [[(p, "main") for p in registered] if registered is not None else None]
    w = feeder.Wip(PC, clock=clock or Clock(), registered=lambda: said[0])
    w.said = said
    return w


def fake_snap(monkeypatch):
    """`snapshot_repo` 를 적기만 하는 것으로 바꾼다 → `[(뜬 워크트리 이름들, ignored)]`."""
    calls = []

    def snap(repo, pc, *, only=None, ignored=True, base=None):
        calls.append((sorted(os.path.basename(p) for p in only), ignored))
        return [{"path": p, "commit": "0" * 40, "error": None, "skipped": []} for p in only]
    monkeypatch.setattr(wipsnap, "snapshot_repo", snap)
    return calls


def test_wip_a_change_stands_within_two_minutes_and_leaves_the_session_alone(repo):
    wt = add_wt(repo, "one")
    (wt / "a.txt").write_text("처음 고침\n")
    clock = Clock()
    w = wipper(clock)
    w.see(claim(A=wt))
    w.turn()
    assert git(repo, "show", "refs/wip/w1/one:a.txt") == "처음 고침"
    (wt / "a.txt").write_text("다음 고침\n")
    index = git(wt, "rev-parse", "--absolute-git-dir") + "/index"

    def look():
        return [(open(p, "rb").read(), os.stat(p).st_mtime_ns) for p in (index, str(wt / "a.txt"))]
    was = look()
    clock.t += feeder.WIP_SEC - 1
    assert 0 < w.turn() <= 1 and git(repo, "show", "refs/wip/w1/one:a.txt") == "처음 고침"
    clock.t += 1
    w.turn()
    assert feeder.WIP_SEC == 90 and git(repo, "show", "refs/wip/w1/one:a.txt") == "다음 고침" and look() == was
    raw = w.take()
    got = json.loads(raw)
    assert got["at"] and got["full_at"] and (got["seen"], got["kept"], got["failed"], got["skipped"]) == (2, 1, 0, 0)     # 처음에는 메인도 본다
    assert "고침".encode() not in raw and w.take() is None


def test_wip_looks_at_ignored_every_fifth_round_and_once_more_when_a_session_ends(repo, monkeypatch):
    one, two = add_wt(repo, "one"), add_wt(repo, "two")
    calls = fake_snap(monkeypatch)
    clock = Clock()
    w = wipper(clock)
    w.see(claim(A=one, B=two))
    for _ in range(11):
        w.turn()
        clock.t += feeder.WIP_SEC
    rounds = [c for c in calls if c[0] == ["one", "two"]]
    assert [full for _n, full in rounds] == [i % 5 == 0 for i in range(11)]
    w.turn()
    calls.clear()
    w.see(claim(A=one))                                         # 때가 안 됐어도 곧바로 한 번
    w.turn()
    assert calls == [(["two"], True)]
    calls.clear()
    w.see(claim(A=repo))                                        # 섰던 폴더는 세션이 끝날 때까지 함께 뜬다
    w.turn()
    assert calls == []
    clock.t += feeder.WIP_SEC
    w.turn()
    assert [n for n, _f in calls] == [["one", "repo"]]
    calls.clear()
    w.see({})
    w.turn()
    assert calls == [(["one", "repo"], True)]


def test_wip_takes_every_worktree_of_the_registered_repos_once_without_holding_the_rounds(repo, tmp_path, monkeypatch):
    for name in ("one", "two", "three"):
        add_wt(repo, name)
    monkeypatch.setattr(wipsnap, "AT_ONCE", 1)
    calls = fake_snap(monkeypatch)
    clock = Clock()
    w = wipper(clock, [str(repo), str(tmp_path / "없는 자리")])
    w.see(claim(A=repo.parent / "one"))
    assert w.turn() == 0.0 and calls[0] == (["one"], True)
    clock.t += feeder.WIP_SEC                                   # 다 훑기 전에 때가 된다
    assert w.turn() == 0.0 and (["one"], False) in calls
    while w.turn() == 0.0:
        pass
    assert sorted(n for names, _f in calls for n in names) == ["one", "one", "repo", "three", "two"]
    assert json.loads(w.take())["seen"] == 4


def test_wip_retries_the_small_copy_and_says_why(repo, monkeypatch):
    calls = fake_snap(monkeypatch)
    clock = Clock()
    w = wipper(clock, None)
    w.see({})
    w.turn()
    got = json.loads(w.take())
    assert calls == [] and got["failed"] == 1 and "작은 사본" in got["errors"][0]["why"]
    w.said[0] = [(str(repo), "main")]
    clock.t += feeder.WIP_SEC
    w.turn()
    assert calls == [(["repo"], True)] and json.loads(w.take())["failed"] == 0


def test_wip_a_worktree_that_cannot_be_taken_is_told_and_keeps_its_standing_ref(repo):
    wt = add_wt(repo, "one")
    (wt / "a.txt").write_text("고침\n")
    clock = Clock()
    w = wipper(clock)
    w.see(claim(A=wt))
    w.turn()
    w.take()
    own = git(wt, "rev-parse", "--absolute-git-dir")
    with open(os.path.join(own, "HEAD"), "w", encoding="utf-8") as f:
        f.write("ref: refs/heads/없는-가지\n")
    clock.t += feeder.WIP_SEC
    w.turn()
    got = json.loads(w.take())
    assert got["failed"] == 1 and got["kept"] == 1 and "HEAD" in got["errors"][0]["why"]
    assert git(repo, "show", "refs/wip/w1/one:a.txt") == "고침"


def test_registered_repos_come_from_the_small_copy(tmp_path, monkeypatch):
    path = str(tmp_path / "tracker.db")
    monkeypatch.setattr(tracker, "DB_PATH", path)
    assert feeder._registered() is None and not os.path.exists(path)
    conn = tracker.connect(path)
    conn.executemany("INSERT INTO executor_repo (executor_id, repo_key, local_path) VALUES (?, ?, ?)",
                     [("local", "a", "/x/a"), ("e2", "a", "/x/a"), ("local", "b", "")])
    conn.commit()
    conn.close()
    assert feeder._registered() == [("/x/a", None)]
    conn = tracker.connect(path)
    conn.execute("INSERT INTO repo (key, base, created, updated) VALUES ('a', 'develop', '', '')")
    conn.commit()
    conn.close()
    assert feeder._registered() == [("/x/a", "develop")]


def test_wip_snapshot_that_hangs_does_not_hold_the_live_list(w, repo, monkeypatch):
    gate, began = threading.Event(), threading.Event()

    def hang(repo, pc, *, only=None, ignored=True, base=None):
        began.set()
        gate.wait(60)
        return [{"path": p, "commit": "0" * 40, "error": None, "skipped": []} for p in only]
    monkeypatch.setattr(wipsnap, "snapshot_repo", hang)
    wip = feeder.Wip("w1", registered=lambda: [])
    w.session(A, 11, cwd=str(repo))
    w.feeder(loopback=False, wip=wip)
    wip.start()
    try:
        w.run(1)
        assert began.wait(30)
        was = len(lives(w))
        w.run(20)
        assert len(lives(w)) >= was + 5 and not w.wire.of("wip")
        gate.set()
        end = time.monotonic() + 30
        while w.got("wip.json") is None and time.monotonic() < end:
            w.run(1)
            time.sleep(0.01)
        assert json.loads(w.got("wip.json"))["seen"] == 1
    finally:
        gate.set()
        wip.stop()
    assert not wip.thread.is_alive()


def test_loopback_takes_no_snapshot():
    assert feeder._wip_for("w1", True) is None
    assert isinstance(feeder._wip_for("w1", False), feeder.Wip)


def test_wip_takes_the_worktrees_named_after_a_running_issue(repo, monkeypatch):
    for name in ("i2067", "i2067-화면", "i2067x2", "i20676-p3", "other"):
        add_wt(repo, name)
    calls = fake_snap(monkeypatch)
    clock = Clock()
    w = wipper(clock, [str(repo)])
    w.see({A: (frozenset({str(repo)}), 2067)})                  # 세션은 메인에 서 있다
    while w.turn() == 0.0:
        pass
    calls.clear()
    clock.t += feeder.WIP_SEC
    w.turn()
    assert [n for n, _f in calls] == [["i2067", "i2067-화면", "i2067x2", "repo"]]
    calls.clear()
    w.see({A: (frozenset({str(repo)}), None)})                  # 그 이슈를 도는 세션이 없어지면 한 번 더
    w.turn()
    assert calls == [(["i2067", "i2067-화면", "i2067x2"], True)]


def test_wip_drops_the_refs_of_vanished_worktrees_once_an_hour(repo, monkeypatch):
    monkeypatch.setattr(wipsnap, "LOST_KEEP_S", -1)
    clock = Clock()
    w = wipper(clock, [str(repo)])

    def lose(name, commit=False):
        wt = add_wt(repo, name)
        (wt / "a.txt").write_text(f"{name}\n")
        if commit:
            git(wt, "commit", "-qam", name)
            (wt / "a.txt").write_text(f"{name} 더\n")
        wipsnap.snapshot_repo(str(repo), PC, only={str(wt)})
        git(repo, "worktree", "remove", "--force", str(wt))

    def refs():
        return git(repo, "for-each-ref", "--format=%(refname:lstrip=3)", "refs/wip").split()
    lose("merged")                                  # 브랜치가 base 에 들어 있다
    lose("unmerged", commit=True)
    w.see({})
    w.turn()
    assert refs() == ["unmerged"]
    lose("later")
    clock.t += feeder.WIP_PRUNE_SEC - 1
    w.turn()
    assert sorted(refs()) == ["later", "unmerged"]
    clock.t += feeder.WIP_SEC
    w.turn()
    assert feeder.WIP_PRUNE_SEC == 3600 and refs() == ["unmerged"]


def finish(w):
    while w.turn() == 0.0:
        pass


def test_wip_first_sweep_is_tried_again_after_a_failure(repo, monkeypatch):
    add_wt(repo, "one")
    calls = fake_snap(monkeypatch)
    real, fails = wipsnap.worktree_paths, [1]

    def once(path):
        if fails:
            fails.pop()
            raise wipsnap.WipError("잠깐 못 읽었다")
        return real(path)
    monkeypatch.setattr(wipsnap, "worktree_paths", once)
    clock = Clock()
    w = wipper(clock, [str(repo)])
    w.see({})
    finish(w)
    assert calls == [] and json.loads(w.take())["failed"] == 1
    clock.t += feeder.WIP_SEC
    finish(w)
    assert calls == [(["one", "repo"], True)] and json.loads(w.take())["failed"] == 0


@pytest.mark.parametrize("fails", [1, 99])
def test_wip_a_must_take_that_failed_is_tried_a_few_times_more(repo, monkeypatch, fails):
    """처음 훑기와 끝난 세션의 마지막 것."""
    wt = add_wt(repo, "one")
    seen = []

    def snap(repo_, pc, *, only=None, ignored=True, base=None):
        seen.extend(ignored for p in only if p.endswith("one"))
        bad = len([x for x in seen if x]) <= fails
        return [{"path": p, "commit": None if bad and p.endswith("one") else "0" * 40,
                 "error": "못 떴다" if bad and p.endswith("one") else None, "skipped": []} for p in only]
    monkeypatch.setattr(wipsnap, "snapshot_repo", snap)
    clock = Clock()
    w = wipper(clock)
    w.see(claim(A=wt))
    finish(w)
    w.see({})                                       # 세션이 끝났다
    seen.clear()
    finish(w)
    for _ in range(6):
        clock.t += feeder.WIP_SEC
        finish(w)
    full = seen.count(True)
    assert full == (2 if fails == 1 else feeder.WIP_TRIES)
    assert json.loads(w.take())["failed"] == (0 if fails == 1 else 1)


def test_wip_a_worktree_with_a_submodule_stands_without_its_ignored_files(repo, tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    git(lib, "init", "-q", "-b", "main")
    helpers.git_commit(lib, "첫", **{"l.txt": "l\n"})
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "lib")
    git(repo, "commit", "-qm", "서브모듈")
    wt = add_wt(repo, "one")
    git(wt, "-c", "protocol.file.allow=always", "submodule", "update", "-q", "--init")
    (wt / "a.txt").write_text("고침\n")
    clock = Clock()
    w = wipper(clock)
    w.see(claim(A=wt))
    w.turn()                                        # 첫 차례는 무시 파일까지다
    got = json.loads(w.take())
    assert git(repo, "show", "refs/wip/w1/one:a.txt") == "고침" and got["failed"] == 0
    assert [os.path.basename(r["path"]) for r in got["partial"]] == ["one"] and "서브모듈" in got["partial"][0]["why"]


def test_live_sessions_claim_the_folders_of_their_records_and_their_issue(w):
    class Seen:
        live = None

        def see(self, live):
            self.live = live

        def take(self):
            return None

    def said(cwd):
        return json.dumps({"type": "user", "message": {"content": '"cwd":"/in/text"'}, "cwd": cwd},
                          ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    seen = Seen()
    w.session(A, 11, name="#2067 일", cwd="/srv/x")
    w.session(B, 12, cwd="/srv/y")
    p = w.rec(A, said("/srv/x/.claude/worktrees/i2067-처음"))
    sub = p.with_suffix("") / "subagents" / "agent-1.jsonl"
    sub.parent.mkdir(parents=True)
    sub.write_bytes(said("/srv/x/.claude/worktrees/i2067-sub"))
    w.feeder(loopback=False, wip=seen)
    w.run(5)
    assert seen.live == {A: (frozenset({"/srv/x", "/srv/x/.claude/worktrees/i2067-처음",
                                        "/srv/x/.claude/worktrees/i2067-sub"}), 2067),
                         B: (frozenset({"/srv/y"}), None)}
    with open(p, "ab") as f:
        f.write(said("/srv/x/next"))
    w.run(5)
    assert "/srv/x/next" in seen.live[A][0] and "/srv/x/.claude/worktrees/i2067-처음" not in seen.live[A][0]
    w.again(loopback=False, wip=seen)               # 다시 이어져 보낼 것이 없어도 안다
    w.run(5)
    assert "/srv/x/next" in seen.live[A][0]


# ── 프로그램 ──

def _spawn(w, tmp, *, loopback=True, **env):
    e = {**os.environ, "WATCHDOG_TRACKER_DB": str(tmp / "no" / "tracker.db"), **env}
    args = ["--loopback"] if loopback else []
    return subprocess.Popen([sys.executable, os.path.join(ROOT, "feeder.py"), "--pc", "w1", *args], env=e, cwd="/",
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _own(w, sid):
    pid = os.getpid()
    helpers.write_session(str(w.tmp / "sessions"), sid, pid=pid, proc_start=sessguard.proc_start(pid))


def test_program_speaks_in_frames_without_a_db_and_ends_with_stdin(w, tmp_path):
    _own(w, A)
    p = w.rec(A, line(1) * 3000)
    proc = _spawn(w, tmp_path)
    frames, said = pcagent._Frames(), []
    sink = mirror.Sink("w1", said.append)
    heads, end = [], time.monotonic() + 30
    while time.monotonic() < end and w.got(f"facts/{A}.json") is None:
        if not select.select([proc.stdout], [], [], 0.5)[0]:
            continue
        for head, data in frames.feed(os.read(proc.stdout.fileno(), 1 << 16)):
            heads.append(head)
            sink.take(head, data)
        sink.flush()
        proc.stdin.write(b"".join(json.dumps(m).encode() + b"\n" for m in said) + b"not json\n[]\n")
        proc.stdin.flush()
        said.clear()
    assert heads[0]["feed"] == "live" and w.got(rel(A)) == p.read_bytes()
    assert w.got(f"facts/{A}.json")
    proc.stdin.close()
    assert proc.wait(10) == 0
    assert proc.stderr.read() == b""
    assert not (tmp_path / "no").exists()


@pytest.mark.parametrize("how", ["stdin", "stdout"])
def test_program_ends_even_if_nobody_reads(w, tmp_path, how):
    _own(w, A)
    w.rec(A, line(1) * 30_000)
    proc = _spawn(w, tmp_path)
    assert select.select([proc.stdout], [], [], 20)[0]
    with pytest.raises(subprocess.TimeoutExpired):
        proc.wait(1)                                # 관이 차도 죽지 않고 기다린다
    (proc.stdin if how == "stdin" else proc.stdout).close()
    assert proc.wait(10) == 0


def test_program_ending_leaves_no_git_child_and_no_lock(w, repo, tmp_path):
    """`--loopback` 이 아닌 프로그램이 git 에서 멎은 채 표준 입력이 닫힌다."""
    real = shutil.which("git")
    (tmp_path / "bin").mkdir()
    mark = tmp_path / "hung"
    (tmp_path / "bin" / "git").write_text('#!/bin/sh\ncase " $* " in *" status "*) echo $$ >> ' + str(mark)
                                          + '; exec sleep 600;; esac\nexec ' + real + ' "$@"\n')
    (tmp_path / "bin" / "git").chmod(0o755)
    (tmp_path / "home").mkdir()
    pid = os.getpid()
    helpers.write_session(str(w.tmp / "sessions"), A, pid=pid, proc_start=sessguard.proc_start(pid), cwd=str(repo))
    proc = _spawn(w, tmp_path, loopback=False, HOME=str(tmp_path / "home"), PATH=f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    try:
        end = time.monotonic() + 60
        while not mark.exists() and time.monotonic() < end:
            if select.select([proc.stdout], [], [], 0.1)[0]:
                os.read(proc.stdout.fileno(), 1 << 16)
        child = int(mark.read_text().split()[0])
        proc.stdin.close()
        assert proc.wait(10) == 0
        assert not os.path.exists(f"/proc/{child}/stat") or open(f"/proc/{child}/stat").read().split()[2] == "Z"
        assert list((repo / ".git").rglob("*.lock")) == []
    finally:
        proc.kill()


def test_wip_clears_what_dead_snapshots_left(repo, tmp_path, monkeypatch):
    seen = []
    w = wipper()
    monkeypatch.setattr(wipsnap, "sweep_temp", lambda: seen.append("걷음"))
    monkeypatch.setattr(w, "turn", lambda: seen.append("뜸") or setattr(w, "stopping", True) or 1.0)
    w._run()
    assert seen == ["걷음", "뜸"]


# ── 저장소의 지문과 워크트리 목록(이슈 #20676 판 5) ─────────────────────────

@pytest.fixture
def trees(repo, monkeypatch):
    """저장소 하나를 아는 `Trees`. `git` 은 부른 git 의 일들이다."""
    import gather
    clock, asked, real = Clock(), [], gather._git
    monkeypatch.setattr(gather, "rows", lambda: {"edge": gather.Repo(str(repo), "main", "", True), "off": gather.Repo(str(repo), "", "", False),
                                                 "none": gather.Repo(str(repo / "nowhere"), "", "", True)})
    monkeypatch.setattr(gather, "_git", lambda top, *a, **kw: asked.append(a[0]) or real(top, *a, **kw))
    monkeypatch.setattr(feeder, "RACY_SEC", 0)
    t = feeder.Trees(PC, clock=clock)
    t.at, t.asked = clock, asked
    return t


def said(t):
    t.at.t += feeder.TREES_SEC
    t.turn()
    out = t.take()
    return out and json.loads(out)


def test_trees_tells_the_worktrees_as_git_and_codeopen_say_them(repo, trees):
    import codeopen
    for name in ("i1", "따옴표 '\"와 빈칸", "a\\b"):
        git(repo, "worktree", "add", "-q", "-b", f"b{len(name)}", str(repo.parent / name))
    git(repo, "worktree", "add", "-q", "--detach", str(repo.parent / "떨어짐"))
    got = said(trees)
    assert set(got["repos"]) == {"edge"} and got["lost"] == {}
    rows = got["repos"]["edge"]["trees"]
    assert [(r["path"], r["branch"]) for r in rows] == codeopen._porcelain(str(repo)) and len(rows) == 5
    head = git(repo, "rev-parse", "HEAD").strip()
    assert {r["head"] for r in rows} == {head} and [r["main"] for r in rows] == [True] + [False] * 4
    assert {r["ts"] for r in rows} == {int(git(repo, "log", "-1", "--format=%ct"))}


def test_trees_calls_git_only_after_something_moved(repo, trees):
    wt = add_wt(repo, "wt-1")
    first = said(trees)["repos"]["edge"]
    trees.asked.clear()
    for _ in range(5):
        assert said(trees) is None
    assert trees.asked == []
    moves = [lambda: git(wt, "commit", "-q", "--allow-empty", "-m", "하나"), lambda: git(repo, "pack-refs", "--all"),
             lambda: git(wt, "commit", "-q", "--allow-empty", "-m", "둘"),
             lambda: git(repo, "branch", "깊은/이름/하나"), lambda: git(repo, "update-ref", "refs/handoff/i1", "HEAD"),
             lambda: git(repo, "update-ref", f"refs/wip/{PC}/x", "HEAD"), lambda: git(repo, "update-ref", "refs/remotes/origin/main", "HEAD"),
             lambda: git(repo, "worktree", "add", "-q", str(repo.parent / "뒤에"), "깊은/이름/하나"),     # ref 는 그대로이고 워크트리만 섰다
             lambda: git(wt, "checkout", "-q", "--detach"), lambda: git(repo, "branch", "-D", "wt-1")]
    seen = {first["tips"]}
    for n, move in enumerate(moves):
        trees.asked.clear()
        move()
        got = said(trees)
        assert trees.asked, n
        if n != 1:                                          # 묶기는 값을 안 바꾼다
            assert got["repos"]["edge"]["tips"] not in seen, n
            seen.add(got["repos"]["edge"]["tips"])
        else:
            assert got is None
    trees.asked.clear()
    trees.at.t += feeder.TREES_FULL_SEC
    assert said(trees) is None and trees.asked              # 놓친 것이 있어도 1분이면 본다


def test_trees_reads_again_what_moved_just_now(repo, trees, monkeypatch):
    monkeypatch.setattr(feeder, "RACY_SEC", 3600)
    said(trees)
    trees.asked.clear()
    assert said(trees) is None and trees.asked


def test_trees_keeps_the_last_list_when_git_fails_and_says_why_when_there_was_none(repo, trees, monkeypatch):
    import gather
    good, ok = gather._git, [False]

    def flaky(top, *a, **kw):
        if ok[0]:
            return good(top, *a, **kw)
        trees.asked.append(a[0])
        raise gather.Failed("git 이 졌다")
    monkeypatch.setattr(gather, "_git", flaky)
    got = said(trees)
    assert got["repos"] == {} and got["lost"] == {"edge": "git 이 졌다"}
    trees.asked.clear()
    assert said(trees) is None and not trees.asked          # 진 git 을 2초마다 부르지 않는다
    ok[0] = True
    trees.at.t += feeder.TREES_BAD_SEC
    got = said(trees)
    assert got["lost"] == {} and len(got["repos"]["edge"]["trees"]) == 1
    ok[0] = False
    git(repo, "branch", "새것")
    assert said(trees) is None
    monkeypatch.setattr(gather, "rows", lambda: (_ for _ in ()).throw(gather.Failed("사본이 없다")))
    trees.at.t += feeder.PLACES_SEC
    assert said(trees) is None
    ok[0] = True
    trees.at.t += feeder.TREES_BAD_SEC
    assert said(trees)["repos"]["edge"]["tips"] != got["repos"]["edge"]["tips"]


def test_trees_reach_the_mirror_and_go_again_after_a_refusal(tmp_path, monkeypatch, repo, trees):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    (tmp_path / "wd").mkdir()
    heard, sent = [], []

    class Out:
        def send(self, head, data):
            sent.append(head)
            sink.take(head, data)

        def room(self):
            return True
    sink = feeder.mirror.Sink(PC, heard.append)
    f = feeder.Feeder(PC, Out(), trees=trees)
    trees.turn()
    place = os.path.join(feeder.mirror.root(), PC, feeder.mirror.TREES)
    with monkeypatch.context() as m:
        m.setattr(os, "pwrite", lambda *a: (_ for _ in ()).throw(OSError(28, "꽉 찼다")))
        assert f._first(0) and heard[-1]["why"] and not os.path.exists(place)
    f.hear(heard.pop(), 0)
    assert not f._first(0)
    trees.at.t += feeder.PAUSE_SEC
    assert f._first(0) and feeder.mirror.read_json(place)["repos"]["edge"]["trees"][0]["path"] == str(repo)
    assert not f._first(0) and [h["f"] for h in sent] == ["trees.json"] * 2


def test_no_trees_for_the_hub_itself():
    assert feeder._trees_for("w1", True) is None and isinstance(feeder._trees_for("w1", False), feeder.Trees)
