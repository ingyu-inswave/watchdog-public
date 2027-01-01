"""셸 지킴이(`termhold.py`, 이슈 #20898) — 진짜 pty 와 진짜 `bash` 로 잰다. 유닛은 띄우지 않는다.

상자는 둘이다. `proc` 은 지킴이를 자식 프로세스로 띄우고(운영과 같은 길), `desk` 는 고리(`Hold`)를 시험 안에서 한 걸음씩 돌리며 시계를 민다 —
분과 시간 단위의 시한은 모두 `desk` 로 재고 자지 않는다. 둘 다 시한이 아니라 상태를 기다린다(`wait`). 끝날 때마다 셸의 세션에 남은 프로세스가
없는지 `/proc` 으로 센다.
"""
import ast
import hashlib
import json
import os
import select
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import termios
import time
import weakref

import pytest

import termhold

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASH = ["bash", "--norc", "--noprofile"]
LIMIT = 60          # 상태를 기다리는 상한 — 바쁜 머신에서도 넉넉하게. 다 쓰면 결함이다
MIN = 60.0


def in_session(sid):
    """그 세션의 산 프로세스 번호들(좀비는 뺀다)."""
    out = []
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/stat", "rb") as f:
                    w = f.read().rpartition(b")")[2].split()
            except OSError:
                continue
            if int(w[3]) == sid and w[0] not in (b"Z", b"X"):
                out.append(int(d))
    return out


def children(pid):
    """그 프로세스가 띄운 것들 — 지킴이의 자식은 셸 하나이고 세션 머리다."""
    try:
        with open(f"/proc/{pid}/task/{pid}/children") as f:
            return {int(x) for x in f.read().split()}
    except OSError:
        return set()


class Win:
    """창 하나 — 온 글을 모아 둔다."""

    def __init__(self, box):
        self.box, self.c, self.msgs, self.out, self.at, self.gone = box, termhold.Client(box.sock, 5), [], b"", None, False
        box.wins.append(self)

    def pull(self):
        while not self.gone and select.select([self.c], [], [], 0)[0]:
            got = self.c.recv()
            if got is None:
                self.gone = True
            elif got[0] == "o":
                if self.at is None:
                    self.at = got[1]
                assert got[1] == self.at + len(self.out), "화면 글의 자리가 이어진다"
                self.out += got[2]
            else:
                self.msgs.append(got[1])

    def all(self, t):
        return [m for m in self.msgs if m.get("t") == t]

    def send(self, **m):
        self.c.send(m)

    def attach(self, dev="d1", at=None, cols=80, rows=24):
        self.send(op="attach", who={"dev": dev, "label": f"기기 {dev}"}, at=at, cols=cols, rows=rows)
        self.box.wait(lambda: self.all("on"), "on")
        return self.all("on")[0]

    def leave(self):
        """창을 닫는다. 지킴이가 안 것까지 본다."""
        self.c.close()
        self.box.wins.remove(self)
        self.box.wait(lambda: self.box.ask()["viewer"] is None, "떠남")

    def key(self, n, d):
        self.send(t="key", n=n, d=d)

    def typed(self, n, d):
        self.key(n, d)
        self.box.wait(lambda: any(a["n"] == n for a in self.all("ack")), f"ack {n}")

    def sees(self, text):
        self.box.wait(lambda: text.encode() in self.out, text)


class Box:
    def __init__(self, root):
        self.dir = str(root)
        self.run = tempfile.mkdtemp(prefix="wdt-", dir="/tmp")         # 0700. 소켓 길은 108바이트까지라 긴 임시 자리에는 못 둔다
        weakref.finalize(self, shutil.rmtree, self.run, True)
        self.sock, self.end, self.wins, self.pid = os.path.join(self.run, "s"), os.path.join(self.run, "e.json"), [], None

    def wait(self, pred, what, limit=LIMIT):
        stop = time.monotonic() + limit
        while True:
            for w in [w for w in self.wins if not getattr(w, "stuck", False)]:
                w.pull()
            if pred():
                return
            assert time.monotonic() < stop, f"안 왔다: {what}"
            self.spin()

    def win(self):
        return Win(self)

    def ask(self, **m):
        w = self.win()
        w.send(**(m or {"op": "ask"}))
        self.wait(lambda: w.msgs or w.gone, "답")
        w.c.close()
        self.wins.remove(w)
        return w.msgs[0]

    def ended(self):
        self.wait(self.over, "지킴이가 끝남")
        with open(self.end, encoding="utf-8") as f:
            return json.load(f)

    def sweep(self, sids=()):
        """남은 셸을 센다. 지킴이가 다 못 거둔 것은 여기서 KILL 하고 나서 진다 — 지킴이가 망가진 판에도 고아를 남기지 않는다."""
        for w in self.wins:
            w.c.close()
        sids = {*sids, self.pid} - {None}
        stop = time.monotonic() + 5
        while any(map(in_session, sids)) and time.monotonic() < stop:
            time.sleep(0.02)
        left = [pid for sid in sids for pid in in_session(sid)]
        for pid in left:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        assert not left, "셸이 남았다"


class Proc(Box):
    """지킴이를 자식 프로세스로."""

    def start(self, cmd=BASH, keep=30, idle=60, meta=None, ask=True):
        self.err = open(os.path.join(self.dir, "err"), "w+b")
        self.p = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "termhold.py"), "--sock", self.sock, "--end", self.end, "--keep", str(keep), "--idle", str(idle),
             "--meta", json.dumps(meta or {"pc": "시험"}), "--", *cmd], cwd=self.dir, stdin=subprocess.DEVNULL, stdout=self.err, stderr=self.err)
        if ask:
            self.wait(self.up, "지킴이가 뜸")
            self.pid = self.ask()["pid"]
        return self

    def up(self):
        assert self.p.poll() is None, self.said()
        try:
            termhold.Client(self.sock, 5).close()
            return True
        except (FileNotFoundError, ConnectionRefusedError):
            return False

    def said(self):
        self.err.seek(0)
        return self.err.read()

    def spin(self):
        live = [w.c for w in self.wins if not w.gone and not getattr(w, "stuck", False)]
        select.select(live, [], [], 0.05) if live else time.sleep(0.02)

    def over(self):
        return self.p.poll() is not None

    def stop(self):
        sids = set()
        try:
            if getattr(self, "p", None):
                sids = children(self.p.pid)         # 번호를 묻기 전에 진 시험의 셸도 안다
                if self.p.poll() is None:
                    self.p.terminate()
                try:
                    self.p.wait(LIMIT)
                finally:
                    if self.p.poll() is None:
                        self.p.kill()
                        self.p.wait()
                    self.err.close()
        finally:
            self.sweep(sids)


class Desk(Box):
    """고리를 시험 안에서 — 시계는 `self.now`."""

    hold = None

    def start(self, cmd=("cat",), keep=30, idle=60, meta=None):
        self.now = 1000.0
        self.hold = termhold.Hold(list(cmd), self.sock, self.end, keep, idle, meta or {"pc": "시험"})
        self.pid = self.hold.pid
        return self

    def spin(self):
        if not self.hold.done:
            self.hold.step(0.02)

    def later(self, minutes):
        self.now += minutes * MIN
        for _ in range(3):
            self.spin()
        for w in self.wins:
            w.pull()

    def over(self):
        return self.hold.done

    def stop(self):
        try:
            if self.hold:
                self.hold.stop("user")
                while not self.hold.done:
                    self.hold.step(0.02)
        finally:
            self.sweep()


@pytest.fixture(autouse=True)
def _own_home(tmp_path, monkeypatch):
    """대화형 `bash` 는 끝날 때 `~/.bash_history` 에 친 것을 적고, `--norc` 면 그 파일을 500줄로 자른다 — 사람의 기록에 닿지 않게 한다."""
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HISTFILE", "/dev/null")
    monkeypatch.setenv("LESSHISTFILE", "-")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "home"))


@pytest.fixture
def proc(tmp_path):
    b = Proc(tmp_path)
    yield b
    b.stop()


@pytest.fixture
def desk(tmp_path, monkeypatch):
    b = Desk(tmp_path)
    monkeypatch.setattr(termhold, "_clock", lambda: b.now)
    yield b
    b.stop()


def test_types_reads_and_resizes(proc):
    w = proc.start(meta={"pc": "집", "host": "h"}).win()
    on = w.attach()
    assert on["fresh"] is True and on["seq"] == 0 and on["at"] == 0 and on["meta"] == {"pc": "집", "host": "h"}
    assert abs(on["since"] - time.time()) < LIMIT * 2
    w.typed(1, "echo '한''글' $TERM\n")
    w.sees("한글 xterm-256color")
    w.send(t="size", cols=133, rows=41)
    w.typed(2, "stty size; stty -a | grep -o iutf8; tty >/dev/null && echo T''TY; set -o | grep monitor\n")
    w.sees("41 133")
    w.sees("\niutf8")           # 줄 단위 입력에서 한글 한 자가 한 번에 지워진다
    w.sees("TTY")
    w.sees("monitor        \ton")   # 제어 터미널이 있어야 Ctrl+C 와 작업 제어가 된다
    w.typed(3, "sleep 1000\n")
    proc.wait(lambda: len(in_session(proc.pid)) > 1, "sleep 이 뜸")
    w.typed(4, "\x03")
    w.typed(5, "echo af''ter\n")
    w.sees("after")
    assert stat.S_IMODE(os.stat(proc.sock).st_mode) == 0o600


def test_command_owns_the_terminal(desk):
    """`ssh` 는 비밀번호와 호스트 키를 `/dev/tty` 로 묻는다 — 제어 터미널이 없으면 못 연다(`bash` 는 스스로 잡아 이 결함을 가린다)."""
    w = desk.start(["sh", "-c", "echo got >/dev/tty || echo none; read x"]).win()
    w.attach()
    desk.wait(lambda: b"\n" in w.out, "한 줄")
    assert w.out == b"got\r\n"


def test_last_words_are_read_when_exit_comes_first(desk):
    """셸이 끝났다는 소식이 마지막 글보다 먼저 와도 글을 마저 읽고 닫는다."""
    desk.start(["echo", "bye"])
    end = time.monotonic() + LIMIT
    while in_session(desk.pid):
        assert time.monotonic() < end
        time.sleep(0.01)
    desk.hold._on_exit(1)
    assert bytes(desk.hold.buf) == b"bye\r\n"
    assert desk.ended()["rc"] == 0


def test_same_number_is_typed_once(proc):
    w = proc.start().win()
    w.attach()
    w.key(1, "echo o''ne\n")
    w.key(1, "echo o''ne\n")
    w.typed(2, "echo t''wo\n")
    w.sees("two")
    assert w.out.count(b"one") == 1
    assert [a["n"] for a in w.all("ack")] == [1, 1, 2]
    assert proc.ask()["seq"] == 2


def test_skipped_number_drops_link(proc):
    w = proc.start().win()
    w.attach()
    w.typed(1, "echo o''ne\n")
    w.key(3, "echo th''ree\n")
    proc.wait(lambda: w.gone, "끊김")
    v = proc.win()
    assert v.attach()["seq"] == 1
    v.typed(2, "echo t''wo\n")
    v.sees("two")
    assert b"three" not in v.out


def test_reattach_replays_from_at(proc):
    w = proc.start().win()
    w.attach()
    w.typed(1, "echo fir''st\n")
    w.sees("first")
    w.leave()
    seen = len(w.out)
    v = proc.win()
    on = v.attach(at=seen)
    assert (on["at"], on["fresh"], on["seq"]) == (seen, False, 1)
    v.typed(2, "echo sec''ond\n")
    v.sees("second")
    assert b"first" not in v.out and v.at == seen
    v.typed(3, "head -c 400000 /dev/zero | tr '\\0' x; echo; echo fi''n\n")
    v.sees("fin")
    for at in (seen, None, 10**9):      # 너무 앞, 모름, 이 셸의 것이 아닌 자리 — 모두 남은 첫 자리부터
        u = proc.win()
        on = u.attach(at=at)
        u.sees("fin")
        assert on["at"] > seen and u.at == on["at"] and len(u.out) >= termhold.KEEP_BYTES
        assert u.at + len(u.out) >= v.at + len(v.out)


def test_takeover_tells_first_window(proc):
    a = proc.start().win()
    a.attach("d1")
    a.typed(1, "X=ke''pt\n")
    b = proc.win()
    assert b.attach("d2")["fresh"] is False
    proc.wait(lambda: a.gone, "앞 창이 끊김")
    assert a.all("taken") == [{"t": "taken", "by": {"dev": "d2", "label": "기기 d2"}}]
    b.typed(2, "echo $X-val\n")
    b.sees("kept-val")
    assert proc.ask()["viewer"]["dev"] == "d2"


def test_keep_counts_from_leaving(desk):
    w = desk.start().win()
    w.attach()
    desk.later(40)
    w.leave()
    assert desk.ask()["quiet"] >= 40 * MIN
    desk.later(29)
    assert not desk.hold.done
    desk.later(2)
    got = desk.ended()
    assert got["why"] == "keep" and not os.path.exists(desk.sock)


def test_output_keeps_detached_shell_until_12h(desk):
    """글을 내는 명령은 창이 없어도 살고, 보는 창 없이 12시간이면 닫힌다."""
    pipe = os.path.join(desk.dir, "pipe")
    os.mkfifo(pipe)
    desk.start(["bash", "-c", 'exec 3<>"$0"; echo up; while read x <&3; do echo "$x"; done', pipe])
    desk.wait(lambda: desk.hold.total, "up")
    fd = os.open(pipe, os.O_RDWR)
    try:
        for _ in range(35):             # 20분마다 한 줄, 11시간 40분까지
            desk.later(20)
            assert not desk.hold.done
            was = desk.hold.total
            os.write(fd, b"x\n")
            desk.wait(lambda: desk.hold.total > was, "한 줄")
        desk.later(19)
        assert not desk.hold.done
        desk.later(1)
        assert desk.ended()["why"] == "long"
    finally:
        os.close(fd)


def test_idle_warns_then_closes_and_touch_resets(desk):
    w = desk.start().win()
    w.attach()
    desk.later(54)
    assert not w.all("soon")
    desk.later(2)
    desk.later(1)
    assert [m["left"] for m in w.all("soon")] == [240]
    w.send(t="touch")
    desk.wait(lambda: len(w.all("soon")) == 2, "물러남")
    assert w.all("soon")[1] == {"t": "soon", "left": None}
    desk.later(54)
    assert len(w.all("soon")) == 2 and not desk.hold.done
    desk.later(2)
    assert w.all("soon")[2]["left"] == 240
    desk.later(5)
    assert desk.ended()["why"] == "idle"
    w.pull()
    assert w.msgs[-1]["t"] == "end" and w.msgs[-1]["why"] == "idle" and w.gone


def test_coming_back_late_is_warned_not_closed(desk):
    """50분 조용한 뒤 떠났다가 20분 뒤 돌아오면 안 쓴 지 70분이다 — 붙자마자 닫지 않고 5분을 준다."""
    w = desk.start(keep=0).win()
    w.attach()
    desk.later(50)
    w.leave()
    desk.later(20)
    v = desk.win()
    v.attach()
    desk.later(0)
    assert [m["left"] for m in v.all("soon")] == [300]
    desk.later(4)
    assert not desk.hold.done
    desk.later(1)
    assert desk.ended()["why"] == "idle"


def test_set_and_kill_by_device(desk):
    w = desk.start().win()
    w.attach("d1")
    desk.later(58)
    assert len(w.all("soon")) == 1
    assert desk.ask(op="set", keep=10, idle=0) == {"ok": True}
    desk.later(60 * 24)
    assert not desk.hold.done and w.all("soon")[-1]["left"] is None
    for bad in (-1, "5", True, float("nan")):
        assert desk.ask(op="set", keep=bad, idle=0) == {"ok": False}
    assert desk.ask(op="kill", why="device", dev="d2") == {"ok": False}
    w.leave()
    desk.later(9)
    assert not desk.hold.done           # 바뀐 keep 은 10분이다
    assert desk.ask(op="kill", why="지어낸 까닭", dev=None) == {"ok": False}
    assert desk.ask(op="kill", why="device", dev="d1") == {"ok": True}     # 창은 닫았어도 마지막에 쥔 기기의 것이다
    assert desk.ended()["why"] == "device"


def test_big_paste_is_not_cut(proc):
    line = "가나다 0123456789 abcdefghijklmnopqrstuvwxyz\n"
    text = "".join(f"{i:06d} {line}" for i in range(200_000 // len(line.encode()) + 1))
    want = hashlib.sha256(text.encode()).hexdigest()
    w = proc.start().win()
    w.attach()
    w.typed(1, "echo re''ady; cat > big; echo sa''ved\n")
    w.sees("ready")
    parts = [text[i:i + 16384] for i in range(0, len(text), 16384)]
    for n, p in enumerate(parts, 2):
        w.key(n, p)
    w.typed(len(parts) + 2, "\x04")
    w.sees("saved")
    with open(os.path.join(proc.dir, "big"), "rb") as f:
        assert hashlib.sha256(f.read()).hexdigest() == want


def test_stuck_reader_does_not_stall_shell(proc):
    w = proc.start().win()
    w.attach()
    w.stuck = True                      # 여기서부터 읽지 않는다
    w.key(1, "head -c 6000000 /dev/zero | tr '\\0' x; touch done\n")
    proc.wait(lambda: os.path.exists(os.path.join(proc.dir, "done")), "셸이 끝까지 감")
    proc.wait(lambda: proc.ask()["viewer"] is None, "안 읽는 창은 끊긴다")
    v = proc.win()
    assert v.attach()["at"] > 5_000_000


def test_keys_wait_for_a_busy_program(desk):
    """읽지 않는 프로그램에 친 글은 쥐고 있고(고리는 안 헛돈다), 상한을 넘으면 치지 않고 끊는다."""
    w = desk.start(["sleep", "1000"]).win()
    w.attach()
    part, n = ("x" * 99 + "\n") * 500, 0
    while not w.gone:
        n += 1
        assert n * len(part) < termhold.TYPE_MAX * 2
        w.key(n, part)
        desk.wait(lambda: w.gone or any(a["n"] == n for a in w.all("ack")), "답")
    took = desk.ask()["seq"]
    assert took == n - 1 == len(w.all("ack")) and took * len(part) > termhold.TYPE_MAX * 0.9
    turns, t0 = 0, time.monotonic()
    while time.monotonic() < t0 + 0.5:
        desk.hold.step(0.1)
        turns += 1
    assert turns < 100
    assert desk.ask(op="kill", why="user", dev=None) == {"ok": True}
    assert desk.ended()["why"] == "user"


def test_end_file_has_no_screen_text(proc):
    w = proc.start(meta={"pc": "집", "dev": "d1"}).win()
    w.attach()
    w.typed(1, "echo 비밀''XYZ; exit 7\n")
    got = proc.ended()
    w.pull()
    assert "비밀XYZ".encode() in w.out   # 끝나기 직전의 글까지 온다
    assert w.msgs[-1] == {"t": "end", "why": "exit", "rc": 7} and w.gone
    assert set(got) == {"meta", "why", "at", "rc"} and (got["why"], got["rc"], got["meta"]) == ("exit", 7, {"pc": "집", "dev": "d1"})
    assert abs(got["at"] - time.time()) < LIMIT * 2
    assert os.listdir(proc.run) == ["e.json"] and stat.S_IMODE(os.stat(proc.end).st_mode) == 0o600
    assert proc.said() == b""
    with open(proc.end, "rb") as f:
        assert b"XYZ" not in f.read()


def test_password_prompt_turns_echo_off(proc):
    with open(os.path.join(proc.dir, "page"), "w") as f:
        f.write("쪽글\n" * 500)
    w = proc.start().win()
    w.attach()
    w.typed(1, "LESS= less page\n")
    w.sees("쪽글")
    w.typed(2, "q")
    w.typed(3, "echo ba''ck\n")
    w.sees("back")
    assert w.all("echo") == []          # 한 글자씩 읽는 화면은 echo 가 꺼져 있어도 비밀번호가 아니다
    w.typed(4, "read -s X\n")
    proc.wait(lambda: w.all("echo"), "echo 꺼짐")
    v = proc.win()
    v.attach()
    proc.wait(lambda: v.all("echo"), "새 창도 듣는다")
    v.typed(5, "pw\n")
    proc.wait(lambda: len(v.all("echo")) == 2, "echo 켜짐")
    assert [m["on"] for m in v.all("echo")] == [False, True] and w.all("echo") == [{"t": "echo", "on": False}]


def test_imports_no_console_module():
    with open(os.path.join(ROOT, "termhold.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names and {n.partition(".")[0] for n in names} <= sys.stdlib_module_names


def test_user_end_kills_what_ignores_hup(proc):
    """HUP 을 안 듣는 셸도 2초 뒤에는 끝난다. 앞에서 돌던 명령도 함께 간다."""
    w = proc.start(["bash", "-c", "trap '' HUP; echo up; for i in $(seq 120); do sleep 1; done"]).win()
    w.attach()
    w.sees("up")
    w.send(t="end")
    got = proc.ended()
    assert got["why"] == "user" and got["rc"] == -signal.SIGKILL
    assert in_session(proc.pid) == []


def test_foreground_job_ignoring_hup_is_killed(proc):
    """작업 제어를 쓰는 셸의 앞 명령은 제 묶음에 있다 — 셸만 죽이면 남는다."""
    w = proc.start().win()
    w.attach()
    w.typed(1, "python3 -c 'import signal,time; signal.signal(1, signal.SIG_IGN); print(\"st\"+\"uck\", flush=True); time.sleep(120)'\n")
    w.sees("stuck")
    assert proc.ask(op="kill", why="off", dev=None) == {"ok": True}
    assert proc.ended()["why"] == "off"
    assert in_session(proc.pid) == []


def test_stale_socket_is_replaced_and_live_one_is_not(proc, tmp_path):
    s = socket.socket(socket.AF_UNIX)
    s.bind(proc.sock)
    s.close()                           # 죽은 지킴이가 남긴 파일
    proc.start()
    (tmp_path / "b").mkdir()
    other = Proc(tmp_path / "b")
    other.sock = proc.sock
    try:
        other.start(ask=False)
        assert other.p.wait(LIMIT) == 1 and not os.path.exists(other.end)
    finally:
        other.stop()
    assert proc.ask()["pid"] == proc.pid


def test_open_folder_is_refused(tmp_path):
    b = Proc(tmp_path)
    os.chmod(b.run, 0o755)
    try:
        b.start(ask=False)
        assert b.p.wait(LIMIT) == 1 and os.listdir(b.run) == []
    finally:
        b.stop()


def test_stop_signal_leaves_end_file(proc):
    proc.start().p.terminate()
    assert proc.ended()["why"] == "exit" and not os.path.exists(proc.sock)


def test_command_that_cannot_start_leaves_end_file(proc):
    proc.start(["/없는/명령"], ask=False)
    got = proc.ended()
    assert (got["why"], got["rc"]) == ("exit", 127) and not os.path.exists(proc.sock)


def test_bad_frames_drop_only_that_link(proc):
    w = proc.start().win()
    w.attach()
    for raw in (b"\x00\x00\x00\x03jxx", b"\xff\xff\xff\xffj", b"\x00\x00\x00\x00", b"\x00\x00\x00\x03j[]", b"\x00\x00\x00\x02oo"):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(LIMIT)
        s.connect(proc.sock)
        s.sendall(raw)
        try:
            assert s.recv(10) == b""
        except ConnectionResetError:
            pass
        s.close()
    w.typed(1, "echo \ud800 o''k\n")     # 반쪽 글자가 와도 산다
    w.sees("ok")
    assert proc.said() == b""


@pytest.mark.parametrize("bad", [{"op": "kill", "why": []}, {"op": "set", "keep": 10**400, "idle": 1}, {"op": "ask", "boom": 1}])
def test_bad_message_drops_only_its_link(desk, monkeypatch, bad):
    """콘솔의 잘못된 글 하나가 셸을 끝내면 안 된다 — 무엇이 터지든 그 연결만 끊는다."""
    desk.start()
    with monkeypatch.context() as m:
        if "boom" in bad:
            m.setattr(desk.hold, "_asked", lambda k, m: 1 / 0)
        w = desk.win()
        w.send(**bad)
        desk.wait(lambda: w.gone, "그 연결만 끊김")
    assert w.msgs == [] and not desk.hold.why and desk.ask()["pid"] == desk.pid


def test_bad_window_message_keeps_shell(desk, monkeypatch):
    w = desk.start().win()
    w.attach()
    with monkeypatch.context() as m:
        m.setattr(desk.hold, "_typed", lambda k, m: 1 / 0)
        w.key(1, "x")
        desk.wait(lambda: w.gone, "그 창만 끊김")
    assert desk.ask()["viewer"] is None


@pytest.mark.parametrize("where", ["openpty", "tcgetattr", "Popen", "pidfd_open"])
def test_failed_launch_leaves_end_file(tmp_path, monkeypatch, where):
    b = Desk(tmp_path)
    shells = []
    real = subprocess.Popen

    def popen(*a, **k):
        shells.append(real(*a, **k))
        return shells[-1]

    def fail(*a, **k):
        raise {"openpty": OSError(24, "x"), "tcgetattr": termios.error(5, "x"), "Popen": subprocess.SubprocessError("x"),
               "pidfd_open": OSError(24, "x")}[where]

    monkeypatch.setattr(termhold.subprocess, "Popen", popen)
    monkeypatch.setattr({"tcgetattr": termhold.termios, "Popen": termhold.subprocess}.get(where, termhold.os), where, fail)
    try:
        b.start(["sleep", "120"])
        assert b.hold.done
        got = b.ended()
        assert got["why"] == "exit" and got["rc"] == (-signal.SIGHUP if where == "pidfd_open" else 127)
        assert os.listdir(b.run) == ["e.json"]
    finally:
        b.sweep({p.pid for p in shells})
    assert len(shells) == (where == "pidfd_open")


def test_crash_says_no_text(tmp_path, monkeypatch, capsys):
    """고리도 마무리도 터졌을 때 — 표준 에러에는 이름과 자리만, 예외의 글은 하나도 없다."""
    b = Desk(tmp_path)
    holds, real = [], termhold.Hold._finish

    def step(self, limit):
        holds.append(self)
        raise ValueError("비밀XYZ")

    def finish(self, why):
        real(self, why)
        raise ValueError("비밀XYZ")

    monkeypatch.setattr(termhold.signal, "signal", lambda *a: None)
    monkeypatch.setattr(termhold.Hold, "step", step)
    monkeypatch.setattr(termhold.Hold, "_finish", finish)
    try:
        rc = termhold.main(["--sock", b.sock, "--end", b.end, "--keep", "30", "--idle", "60", "--meta", "{}", "--", "cat"])
        err = capsys.readouterr().err
        assert rc == 1 and err.startswith("termhold: ValueError ") and "XYZ" not in err
        assert os.listdir(b.run) == ["e.json"]
    finally:
        b.sweep({h.pid for h in holds})


def test_moved_closing_time_is_told_again(desk):
    """닫기 알림이 떠 있는 동안 설정이 닫을 때를 옮기면 남은 시간을 다시 말한다."""
    w = desk.start().win()
    w.attach()
    desk.later(56)
    for idle in (58, 58, 60, 120):
        assert desk.ask(op="set", keep=30, idle=idle) == {"ok": True}
        desk.later(0)
    assert [m["left"] for m in w.all("soon")] == [240, 120, 240, None]
