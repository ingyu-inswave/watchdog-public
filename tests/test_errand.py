"""errand — 관제소 PC 가 시킨 일을 작업자 PC 에서 돌리는 자식(이슈 #20676 판 4 과제 1)."""
import base64
import contextlib
import hashlib
import json
import os
import re
import select
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

import claude_run
import codeinbox
import dispatch
import driver
import errand
import farside
import forcerelay
import issue_file
import pcagent
import peersock
import sessguard
import tracker
import work
from helpers import git, git_commit

REPO = Path(__file__).resolve().parent.parent
SID = "5b3b7d3e-1574-4558-b56f-e851c81f5ece"
BG = SID[:8]
SECRET = "비밀글-7f3a"


@pytest.fixture
def home(short_dir, monkeypatch):
    d = short_dir
    monkeypatch.setenv("WATCHDOG_HOME", str(d))
    for name, env in (("claude-sessions", "WATCHDOG_CLAUDE_SESSIONS"), ("projects", "WATCHDOG_CLAUDE_PROJECTS")):
        (d / name).mkdir()
        monkeypatch.setenv(env, str(d / name))
    monkeypatch.delenv("WATCHDOG_CODE_INBOX", raising=False)
    monkeypatch.delenv("WATCHDOG_SESSION_CTL", raising=False)
    monkeypatch.setattr(issue_file, "FILES_DIR", str(d / "files"))
    return d


def _id():
    return uuid.uuid4().hex


# ── 진짜 자식 ───────────────────────────────────────────────────────────────

STUB = """
import json, os, sys, time
import errand
LOG = os.environ["STUB_LOG"]
def put(line):
    with open(LOG, "a") as f:
        f.write(line + "\\n")
def fake(name):
    def run(a):
        put(f"{name} {a.get('n', '')} 시작")
        time.sleep(a.get("sec", 0))
        put(f"{name} {a.get('n', '')} 끝")
        return "done", {"n": a.get("n"), "pid": os.getpid()}
    return run
for k in list(errand.TABLE):
    errand.TABLE[k] = errand.TABLE[k]._replace(fn=fake(k), check=lambda a: a)
"""


class Child:
    """`errand.py serve` 하나. `stub` 이면 몸통을 `STUB` 의 가짜로 바꾼다(그 뒤에 `more` 를 돌린다)."""

    def __init__(self, home, stub=True, more=""):
        self.log = home / "stub.log"
        self.err = home / f"err-{_id()[:6]}"
        run = "\nsys.exit(errand.main(['serve', '--pc', 'w1']))"
        argv = [sys.executable, "-c", STUB + more + run] if stub else [sys.executable, "errand.py", "serve", "--pc", "w1"]
        with open(self.err, "wb") as err:
            self.p = subprocess.Popen(argv, cwd=REPO, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, bufsize=0,
                                      env={**os.environ, "STUB_LOG": str(self.log), "WATCHDOG_FILES_DIR": str(home / "files")})
        self.frames, self.got = pcagent._Frames(), []

    def say(self, head, body=b""):
        self.p.stdin.write(json.dumps({**head, **({"len": len(body)} if body else {})}).encode() + b"\n" + body)

    def do(self, name, args, id="", v=None):
        id = id or _id()
        self.say({"errand": "do", "id": id, "name": name, "v": errand.VERSION if v is None else v}, json.dumps(args).encode())
        return id

    def read(self, sec):
        if select.select([self.p.stdout], [], [], sec)[0]:
            data = os.read(self.p.stdout.fileno(), 1 << 16)
            self.got += [(h, json.loads(t) if t else {}) for h, t in self.frames.feed(data)]
            return bool(data)
        return False

    def until(self, want, sec=20):
        """`want(머리)` 인 말을 꺼낸다."""
        end = time.monotonic() + sec
        while True:
            for i, (h, _b) in enumerate(self.got):
                if want(h):
                    return self.got.pop(i)
            left = end - time.monotonic()
            assert left > 0, f"안 온 말이다: {self.got} / {self.err.read_text()}"
            if not self.read(left) and self.p.poll() is not None:
                raise AssertionError(f"자식이 끝났다({self.p.returncode}): {self.err.read_text()}")

    def end(self, id, sec=20):
        h, body = self.until(lambda h: h["errand"] in ("end", "is") and h["id"] == id, sec)
        return h["errand"], h["state"], body

    def lines(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def seen(self, line, sec=10):
        end = time.monotonic() + sec
        while line not in self.lines():
            assert time.monotonic() < end, self.lines()
            time.sleep(0.01)

    def stop(self):
        with contextlib.suppress(OSError):
            self.p.stdin.close()
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.p.wait(10)
        self.p.kill()
        self.p.wait()
        self.p.stdout.close()


@pytest.fixture
def child(home):
    made = []

    def make(**kw):
        c = Child(home, **kw)
        made.append(c)
        c.up = c.until(lambda h: h["errand"] == "up")[0]
        assert c.up["code"] == ""                       # 개발 나무
        return c
    yield make
    for c in made:
        c.stop()


def test_the_same_id_runs_once(child):
    c = child()
    id = c.do("launch", {"n": 1})
    assert c.until(lambda h: h["errand"] == "got")[0]["id"] == id
    first = c.end(id)
    assert first[:2] == ("end", "done")
    c.do("launch", {"n": 2}, id=id)
    assert c.end(id) == first
    c.stop()
    again = child()                             # 다시 뜬 자식도 장부로 안다
    again.do("launch", {"n": 3}, id=id)
    assert again.end(id) == first
    assert again.lines() == ["launch 1 시작", "launch 1 끝"]


def test_the_same_id_while_it_runs_gets_the_one_answer(child):
    c = child()
    id = c.do("launch", {"n": 1, "sec": 0.5})
    c.seen("launch 1 시작")
    c.do("launch", {"n": 2, "sec": 0.5}, id=id)
    assert c.end(id)[:2] == ("end", "done")
    assert c.lines() == ["launch 1 시작", "launch 1 끝"]


def test_a_child_killed_in_the_middle_never_runs_it_again(child):
    c = child()
    id = c.do("launch", {"n": 1, "sec": 30})
    c.seen("launch 1 시작")
    c.p.send_signal(signal.SIGKILL)
    c.p.wait()
    again = child()
    again.do("launch", {"n": 1}, id=id)
    assert again.end(id) == ("is", "started", {})
    again.say({"errand": "what", "id": id})
    assert again.end(id) == ("is", "started", {})
    assert again.lines() == ["launch 1 시작"]


def test_unknown_words_are_refused_and_nothing_runs(child, home):
    c = child(more="errand.TABLE['chat'] = errand.TABLE['chat']._replace(check=errand._only(sock=errand._text))\n")
    for name, args, v, code in (("rm", {}, None, "name"), ("chat", {"sock": "/x", "cmd": "ls"}, None, "args"), ("chat", {}, None, "args"),
                                ("chat", ["/x"], None, "args"), ("chat", {"sock": "/x"}, errand.VERSION + 1, "version")):
        id = c.do(name, args, v=v)
        kind, state, body = c.end(id)
        assert (kind, state, body["code"]) == ("end", "refused", code)
    c.say({"errand": "do", "id": "../../x", "name": "chat", "v": errand.VERSION}, b"{}")      # 꼴이 아닌 번호는 파일 이름이 못 된다
    c.do("launch", {"n": 9})
    c.seen("launch 9 끝")
    assert c.lines() == ["launch 9 시작", "launch 9 끝"]
    assert len(os.listdir(home / "run" / "errands")) == 1


def test_asked_before_it_ran_means_it_never_runs(child):
    """「안 했다」고 답한 번호는 뒤늦게 와도 안 한다 — 관제소는 그 답을 듣고 다시 띄울 수 있다."""
    c = child()
    id = _id()
    for _ in range(2):
        c.say({"errand": "what", "id": id})
        assert c.end(id) == ("is", "none", {})
    c.do("launch", {"n": 1}, id=id)
    assert c.end(id)[1:] == ("refused", {"code": "asked", "reason": errand.ASKED})
    assert c.lines() == []


def test_one_session_goes_in_order_and_others_do_not_wait(child):
    c = child()
    c.do("launch", {"n": "느림", "sec": 60})
    ids = [c.do("chat", {"sock": "/a", "n": n, "sec": 0.3 - n / 10}) for n in range(3)]
    other = c.do("chat", {"sock": "/b", "n": "딴"})
    assert c.end(other)[1] == "done"
    assert "chat 2 끝" not in c.lines()
    for id in ids:
        assert c.end(id)[1] == "done"
    assert [x for x in c.lines() if re.match(r"chat \d", x)] == [f"chat {n} {w}" for n in range(3) for w in ("시작", "끝")]
    assert "launch 느림 끝" not in c.lines()
    c.p.kill()


def test_eight_at_a_time(child):
    c = child()
    for n in range(9):
        c.do("launch", {"n": n, "sec": 60 if n else 1.5})
    c.seen("launch 8 시작")
    assert c.lines().index("launch 0 끝") < c.lines().index("launch 8 시작") and len(c.lines()) == 10
    c.p.kill()


def test_two_children_share_one_book(child):
    """옛 자식이 돌던 것을 마치는 동안 새 자식이 함께 산다."""
    a, b = child(), child()
    ids = [_id() for _ in range(30)]
    for n, id in enumerate(ids):
        for c in (a, b) if n % 2 else (b, a):
            c.do("launch", {"n": n}, id=id)
    for id in ids:
        got = {a.end(id)[1], b.end(id)[1]}
        assert "done" in got and got <= {"done", "started"}
    assert sorted(a.lines()) == sorted(f"launch {n} {w}" for n in range(30) for w in ("시작", "끝"))


def test_closed_input_finishes_what_runs_and_drops_the_rest(child, home):
    c = child()
    ran = c.do("chat", {"sock": "/a", "n": 1, "sec": 1})
    waits = c.do("chat", {"sock": "/a", "n": 2})
    c.seen("chat 1 시작")
    c.p.stdin.close()
    assert c.p.wait(10) == 0
    book = errand.Book(str(home / "run" / "errands"))
    assert book.look(ran)[0] == "done" and book.look(waits) == ("none", {})
    assert c.lines() == ["chat 1 시작", "chat 1 끝"]


def test_a_broken_output_still_writes_the_book(child, home):
    c = child()
    id = c.do("launch", {"n": 1, "sec": 0.5})
    c.seen("launch 1 시작")
    c.p.stdout.close()
    book = errand.Book(str(home / "run" / "errands"))
    end = time.monotonic() + 10
    while book.look(id)[0] != "done":
        assert time.monotonic() < end
        time.sleep(0.05)


def test_prints_and_children_do_not_touch_the_pipe(child):
    """몸통이 찍은 글은 말 사이에 안 끼고, 몸통이 띄운 프로세스는 다음 말을 못 읽는다."""
    more = """
import subprocess
def loud(a):
    print("끼어든 줄"); os.write(1, b"raw\\n"); sys.stdout.flush()
    got = subprocess.run(["cat"], stdout=subprocess.PIPE, timeout=5).stdout
    subprocess.run(["echo", "child"])
    return "done", {"read": len(got)}
errand.TABLE["launch"] = errand.TABLE["launch"]._replace(fn=loud)
"""
    c = child(more=more)
    ids = [c.do("launch", {}) for _ in range(3)]
    assert [c.end(id)[1:] for id in ids] == [("done", {"read": 0})] * 3


def test_no_value_reaches_the_log_or_the_book(child, home):
    """진짜 몸통으로 — 거절, 실패, 모르는 예외 어디에도 받은 값이 안 남는다."""
    more = f"""
import dispatch
def boom(a):
    print({SECRET!r}); print({SECRET!r}, file=sys.stderr)
    raise RuntimeError(a["text"])
errand.TABLE["stop"] = errand.TABLE["stop"]._replace(fn=boom, check=lambda a: a)
"""
    c = child(more=more)
    c2 = child(stub=False)
    ids = [c.do("stop", {"text": SECRET}), c.do(SECRET, {})]
    ids2 = [c2.do("chat", {"sock": f"/{SECRET}", "text": SECRET}), c2.do("chat", {SECRET: 1}),
            c2.do("resume", {"session_id": SID, "prompt": SECRET, "cwd": SECRET})]
    answers = [c.end(i) for i in ids] + [c2.end(i) for i in ids2]
    c.stop()
    c2.stop()
    left = "".join(p.read_text() for p in [c.err, c2.err, *(home / "run" / "errands").iterdir()])
    assert ids[0] in left and "stop" in left
    assert SECRET not in left and SECRET not in json.dumps(answers, ensure_ascii=False)


@pytest.mark.parametrize("name,target", [("chat", {"sock": "/x/s.sock"}), ("kill", {"pid": os.getpid()})])
def test_the_registry_puts_a_socket_and_a_pid_in_the_sessions_line(child, home, name, target):
    """소켓이나 pid 로만 말하는 부탁도 등록부로 그 세션을 알아 앞의 이어 띄우기 뒤에 선다."""
    _session(home, sock="/x/s.sock")
    c = child()
    first = c.do("resume", {"session_id": SID, "sec": 0.5, "n": 1})
    second = c.do(name, {**target, "n": 2})
    c.end(first), c.end(second)
    assert c.log.read_text().splitlines() == ["resume 1 시작", "resume 1 끝", f"{name} 2 시작", f"{name} 2 끝"]


def test_asked_while_it_waits_in_line_means_it_never_runs(child):
    c = child()
    first = c.do("stop", {"bg_id": BG, "sec": 1, "n": 1})
    second = c.do("stop", {"bg_id": BG, "n": 2})
    c.say({"errand": "what", "id": second})
    assert c.until(lambda h: h["errand"] == "is" and h["id"] == second)[0]["state"] == "none"
    head, got = c.until(lambda h: h["errand"] == "end" and h["id"] == second)
    assert (head["state"], got["code"]) == ("refused", "asked")
    c.end(first)
    assert "stop 2" not in c.log.read_text()


def test_the_code_mark_is_the_folder_name(tmp_path):
    for name, want in (("code-0a1b2c", "0a1b2c"), ("watchdog", ""), ("code-", ""), ("code-1.new", "")):
        d = tmp_path / name
        d.mkdir()
        (d / "errand.py").write_text("")
        link = tmp_path / f"to-{name}"
        link.symlink_to(d)
        assert errand._mark_of(str(link / "errand.py")) == want


def test_only_a_child_with_new_code_raises_the_deploy_mark(home, monkeypatch):
    import merge_worker
    monkeypatch.setattr(merge_worker, "LOCK_DIR", str(home))

    def born(name):
        (home / name).mkdir(exist_ok=True)
        errand._new_code(str(home / name / "errand.py"))
        return merge_worker.deploy_stamp()
    assert born("watchdog") == ""           # 관제소의 코드
    first = born("code-aaa")
    assert first and born("code-aaa") == first
    second = born("code-bbb")
    assert second != first and born("code-bbb") == second


def test_a_mark_that_did_not_move_is_tried_again(home, monkeypatch):
    import merge_worker
    monkeypatch.setattr(merge_worker, "LOCK_DIR", str(home))
    (home / "code-aaa").mkdir()
    with monkeypatch.context() as m:
        m.setattr(merge_worker, "_touch_deploy_stamp", lambda: None)        # 못 쓴 것
        with pytest.raises(OSError, match="배포 표식"):
            errand._new_code(str(home / "code-aaa" / "errand.py"))
    assert not (home / "run" / errand.CODE_SEEN).exists()
    errand._new_code(str(home / "code-aaa" / "errand.py"))
    assert merge_worker.deploy_stamp() and (home / "run" / errand.CODE_SEEN).read_text() == "aaa\n"


def test_the_child_raises_it_before_up(home):
    more = ("\nimport merge_worker\nmerge_worker.LOCK_DIR = os.environ['WATCHDOG_HOME']"
            "\nerrand._mark_of = lambda p: 'abc'")
    c = Child(home, more=more)
    try:
        c.until(lambda h: h["errand"] == "up")
        assert (home / "merge-deploy.stamp").read_text().strip()
        assert (home / "run" / errand.CODE_SEEN).read_text() == "abc\n"
    finally:
        c.stop()


def test_the_window_stands_before_up_and_goes_with_the_child(child, home):
    c = child()
    assert c.up["far"] == ""
    os.makedirs(home / "run" / "far", exist_ok=True)
    os.symlink("../far.sock", home / "run" / "far" / "w1.sock")
    pid = farside.ask("w1", "ping", {}, timeout=20)[0]["pid"]
    assert pid != c.p.pid
    c.p.kill()
    end = time.monotonic() + 20
    while (who := pcagent._who(pid)) and who[1] != "Z":
        assert time.monotonic() < end
        time.sleep(0.02)


# 창구를 놓기 앞에서 멈춰 선다 — 싣는 데 오래 걸리는 바쁜 PC 의 자식
GATED = """
import os, time, farside
_keep = farside.keep
def keep(log):
    open(os.environ['STUB_LOG'] + '.gate', 'w').close()
    while not os.path.exists(os.environ['STUB_LOG'] + '.go'):
        time.sleep(0.01)
    return _keep(log)
farside.keep = keep
"""


def test_a_child_that_was_cut_while_loading_does_not_take_the_window_back(child, home):
    """다리가 끊겨 걷힌 자식이 뒤늦게 다 싣고 창구를 놓으러 와도, 이름은 늦게 뜬 새 자식의 것으로 남는다."""
    old = Child(home, more=GATED)
    try:
        end = time.monotonic() + 30
        while not (home / "stub.log.gate").exists():
            assert time.monotonic() < end and old.p.poll() is None, old.err.read_text()
            time.sleep(0.01)
        old.p.stdin.close()                             # 다리가 끊겼다
        assert child().up["far"] == ""                  # 다시 이은 다리의 새 자식
        os.makedirs(home / "run" / "far", exist_ok=True)
        os.symlink("../far.sock", home / "run" / "far" / "w1.sock")
        pid = farside.ask("w1", "ping", {}, timeout=20)[0]["pid"]
        name = os.stat(home / "run" / "far.sock").st_ino
        (home / "stub.log.go").touch()
        assert old.p.wait(20) == 0
        assert os.stat(home / "run" / "far.sock").st_ino == name
        assert farside.ask("w1", "ping", {}, timeout=5)[0]["pid"] == pid
    finally:
        old.stop()


def test_errands_go_on_without_a_window(child, home):
    os.makedirs(home / "run" / "far.sock")
    c = child()
    assert "소켓이 아닌 것" in c.up["far"]
    assert c.end(c.do("stop", {"bg_id": BG, "n": 1}))[1] == "done"


# ── 장부 ────────────────────────────────────────────────────────────────────

def test_the_book(tmp_path):
    book, id = errand.Book(str(tmp_path / "run" / "errands")), _id()
    assert book.look(id) == ("none", {})
    assert book.begin(id, "launch") is True and book.begin(id, "launch") is False
    assert errand.Book(book.root).look(id) == ("started", {})
    book.end(id, "failed", {"rc": 2})
    assert book.look(id) == ("failed", {"rc": 2}) and book.begin(id, "launch") is False
    path = os.path.join(book.root, f"{id}.json")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600 and stat.S_IMODE(os.stat(book.root).st_mode) == 0o700
    assert set(json.loads(Path(path).read_text())) == {"name", "state", "at", "result"}
    assert os.listdir(book.root) == [f"{id}.json"]
    for bad in ("", "x", "../" + id, id.upper().replace("0", "A"), id + "\n"):
        with pytest.raises(ValueError):
            book.begin(bad, "launch")


@pytest.mark.parametrize("text", ["", "{", "[]", '{"state": "딴것"}', '{"state": "done"'])
def test_a_page_that_cannot_be_read_is_not_a_page_that_is_missing(tmp_path, text):
    """만들고 적기 전에 죽은 장부, 깨진 장부 — 했는지 모른다."""
    book, id = errand.Book(str(tmp_path)), _id()
    (tmp_path / f"{id}.json").write_text(text)
    assert book.look(id) == ("started", {}) and book.begin(id, "launch") is False


def test_the_book_is_on_disk_before_the_body(tmp_path, monkeypatch):
    synced = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: synced.append(stat.S_ISDIR(os.fstat(fd).st_mode)) or real(fd))
    book, id = errand.Book(str(tmp_path / "b")), _id()
    synced.clear()
    book.begin(id, "launch")
    assert synced[-2:] == [False, True]
    synced.clear()
    book.end(id, "done", {})
    assert synced == [False, True]


def test_sweep_keeps_three_days(tmp_path):
    root, now = tmp_path / "book", time.time()
    book, old, new = errand.Book(str(root)), _id(), _id()
    book.sweep(now)                             # 폴더가 아직 없다
    for id, age in ((old, 3 * 86400 + 60), (new, 3 * 86400 - 60)):
        book.begin(id, "launch")
        os.utime(root / f"{id}.json", (now - age, now - age))
    book.sweep(now)
    assert os.listdir(root) == [f"{new}.json"]


# ── 고리 안쪽(프로세스 없이) ────────────────────────────────────────────────

class Inside:
    """`_Server` 를 이 프로세스에서 — 시계와 표를 바꿔 끼운다."""

    def __init__(self, tmp_path, monkeypatch, fn, timeout=5):
        self.said, self.now, self.ran = [], [0.0], []
        self.book = errand.Book(str(tmp_path / "book"))

        def run(a):
            self.ran.append(a)
            return fn(a)
        monkeypatch.setitem(errand.TABLE, "launch", errand.Errand(run, lambda a: a, timeout))
        self.srv = errand._Server(self.book, lambda head, body=None: self.said.append((head, body)), lambda line: None,
                                  clock=lambda: self.now[0])

    def do(self, args=None, id=""):
        id = id or _id()
        self.srv.hear({"errand": "do", "id": id, "name": "launch", "v": errand.VERSION}, json.dumps(args or {}).encode())
        return id

    def answer(self, id):
        assert self.srv.drain(10)
        return next((h["state"], b) for h, b in self.said if h["errand"] == "end" and h["id"] == id)


def _raise(e):
    raise e


@pytest.mark.parametrize("error,state,code", [
    (work.Refused("안 한다"), "refused", "refused"),
    (driver.Refused("없다"), "refused", "refused"),
    (sessguard.RegistryError("못 읽었다"), "refused", "registry"),
    (peersock.PeerError("연결 실패"), "failed", "error"),
    (peersock.Unsure("모른다"), "failed", "unsure"),
    (driver.Unsure("모른다"), "failed", "unsure"),
    (subprocess.TimeoutExpired(["claude", SECRET], 20), "failed", "unsure"),
    (RuntimeError(SECRET), "failed", "unsure"),
    (UnicodeDecodeError("utf-8", b"x", 0, 1, SECRET), "failed", "unsure"),
])
def test_how_a_body_that_raised_is_told(tmp_path, monkeypatch, error, state, code):
    s = Inside(tmp_path, monkeypatch, lambda a: _raise(error))
    id = s.do()
    got = s.answer(id)
    assert (got[0], got[1]["code"]) == (state, code)
    assert SECRET not in json.dumps(got[1], ensure_ascii=False)
    assert s.book.look(id) == got


def test_got_is_said_after_the_book_and_before_the_body(tmp_path, monkeypatch):
    seen = []
    s = Inside(tmp_path, monkeypatch, lambda a: (seen.append((s.book.look(id)[0], [h["errand"] for h, _b in s.said])), ("done", {}))[1])
    id = _id()
    s.do(id=id)
    s.answer(id)
    assert seen == [("started", ["got"])]


def test_waiting_past_its_limit_is_not_run(tmp_path, monkeypatch):
    """부른 쪽은 이미 「모른다」로 돌아섰다 — 뒤늦게 하면 사람이 다시 한 것과 겹친다."""
    gate = threading.Event()
    s = Inside(tmp_path, monkeypatch, lambda a: (gate.wait(10), ("done", {}))[1], timeout=5)
    ids = [s.do() for _ in range(errand.AT_ONCE)]
    late = s.do()
    s.now[0] = 5.1
    gate.set()
    assert s.answer(late) == ("refused", {"code": "late", "reason": errand.LATE})
    assert len(s.ran) == len(ids) and s.book.look(late) == ("none", {})


def test_a_book_that_cannot_be_written_stops_the_body(tmp_path, monkeypatch):
    s = Inside(tmp_path, monkeypatch, lambda a: ("done", {}))
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: _raise(OSError(28, "No space left on device")))
    id = s.do()
    assert s.answer(id)[0] == "refused" and s.answer(id)[1]["code"] == "book"
    monkeypatch.setattr(os, "fsync", real)
    assert s.ran == [] and s.book.look(id) == ("none", {})


def test_an_answer_that_cannot_be_written_is_still_told(tmp_path, monkeypatch):
    s = Inside(tmp_path, monkeypatch, lambda a: ("done", {"n": 1}))
    monkeypatch.setattr(s.book, "end", lambda *a: _raise(OSError(28, "No space left on device")))
    id = s.do()
    assert s.answer(id) == ("done", {"n": 1}) and s.book.look(id)[0] == "started"


def test_a_number_that_could_not_be_barred_is_not_promised_as_not_done(tmp_path, monkeypatch):
    s = Inside(tmp_path, monkeypatch, lambda a: ("done", {}))
    monkeypatch.setattr(s.book, "bar", lambda id: _raise(OSError(28, "No space left on device")))
    id = _id()
    s.srv.hear({"errand": "what", "id": id}, b"")
    assert s.said == [({"errand": "is", "id": id, "state": "started"}, {})]


def test_a_thread_that_broke_outside_the_body_leaves_a_line(tmp_path, monkeypatch):
    s = Inside(tmp_path, monkeypatch, lambda a: ("done", {}))
    lines = []
    s.srv.log = lines.append
    monkeypatch.setattr(s.book, "end", lambda *a: _raise(RuntimeError(SECRET)))
    id = s.do({"text": SECRET})
    assert s.srv.drain(10)
    assert len(lines) == 1 and lines[0].startswith(f"{id} launch ") and "RuntimeError" in lines[0] and SECRET not in lines[0]


# ── 몸통 ────────────────────────────────────────────────────────────────────

@pytest.fixture
def body(home, monkeypatch):
    """`errand` 의 몸통 하나를 돌린다. 이 PC 는 작업자라 DB 를 여는 순간 진다 — 관제소의 DB 는 이 PC 의 세션을 「w1 의 것」으로 적고 있다."""
    opened = []

    def no_db(*a, **k):
        opened.append(a)
        raise AssertionError("부탁의 몸통이 DB 를 열었다")
    monkeypatch.setattr(sqlite3, "connect", no_db)
    monkeypatch.setattr(tracker, "connect", no_db)
    monkeypatch.setattr(tracker, "any_far_session", no_db)
    monkeypatch.setattr(driver, "others", no_db)            # 플러그인을 싣는 길도 DB 에 닿는다
    monkeypatch.setattr(sessguard, "_TOLD", {})

    def run(name, args):
        got = errand._outcome(errand.TABLE[name], errand.TABLE[name].check(args))
        assert opened == []
        return got
    return run


def _session(home, *, kind="bg", sock="", sid=SID, **more):
    """산 세션 하나 — 이 시험 프로세스의 pid 를 빌린다."""
    pid = os.getpid()
    (home / "claude-sessions" / f"{sid[:8]}.json").write_text(json.dumps(
        {"pid": pid, "sessionId": sid, "jobId": sid[:8], "kind": kind, "procStart": sessguard.proc_start(pid), "messagingSocketPath": sock, **more}))


@pytest.fixture
def cli(monkeypatch):
    """`dispatch` 가 부르는 프로세스의 대역 — 받은 argv 와 낼 답."""
    class Cli:
        argv, out, rc, error = None, "", 0, None

        def __call__(self, argv, **kw):
            self.argv = argv
            if self.error:
                raise self.error
            return subprocess.CompletedProcess(argv, self.rc, self.out, "")
    c = Cli()
    monkeypatch.setattr(dispatch.subprocess, "run", c)
    return c


LAUNCH = {"prompt": "{wd_bin}/x 안녕", "seq": "i7x1", "cwd": "~/git/w", "model": "opus", "once": False, "display": "#7 가", "effort": "high",
          "skip_perms": True, "perm_mode": None}


def test_launch(body, cli, monkeypatch):
    monkeypatch.setattr(dispatch.config, "CLI_BIN", "~/worker/bin")
    cli.out = f"backgrounded · {BG} · #7 가\n"
    state, got = body("launch", LAUNCH)
    assert (state, got) == ("done", {"rc": 0, "out": cli.out, "id8": BG, "via": "#7 가"})
    at = cli.argv.index("opus")
    assert base64.b64decode(cli.argv[at - 2]).decode() == "~/worker/bin/x 안녕"        # 자리표시는 이 PC 의 값이다
    cli.rc, cli.out = 2, "없는 폴더"
    assert body("launch", LAUNCH) == ("failed", {"rc": 2, "out": "없는 폴더", "id8": "", "via": "#7 가"})
    cli.argv = None
    state, got = body("launch", {**LAUNCH, "prompt": "{wd_none}"})
    assert (state, got["code"], cli.argv) == ("refused", "refused", None)


def test_a_launch_that_may_have_happened_is_not_a_launch_that_did_not(body, cli):
    cli.error = subprocess.TimeoutExpired(["x"], 20)
    assert body("launch", LAUNCH)[1]["code"] == "unsure"
    cli.error = OSError(7, "Argument list too long", "bash")            # 프로세스가 안 떴다
    state, got = body("launch", LAUNCH)
    assert (state, got["code"]) == ("failed", "error")
    cli.error = OSError(5, "Input/output error")
    assert body("launch", LAUNCH)[1]["code"] == "unsure"


@pytest.mark.parametrize("display", ["", "#7 가"])
def test_the_book_does_not_keep_the_prompt_in_a_name(body, cli, tmp_path, display):
    """이름이 없으면 발사 라벨에 발사문 앞 글이 든다 — 부른 쪽에는 그대로 가고 장부에는 안 남는다. 잘린 출력의 조각도 같다."""
    name = display or "subexec-7-zebra-quartz"
    cli.out = f"backgrounded · {BG} · {name}\n" + (f"{name[:-4]}\n" if not display else "")
    said = []
    s = errand._Server(errand.Book(str(tmp_path / "book")), lambda head, tail=None: said.append((head, tail)), lambda line: None)
    id = _id()
    s.hear({"errand": "do", "id": id, "name": "launch", "v": errand.VERSION},
           json.dumps({**LAUNCH, "prompt": "zebra quartz", "seq": "7", "display": display}).encode())
    assert s.drain(10)
    live = said[-1][1]
    assert (live["via"], live["out"]) == (name, cli.out)
    state, kept = s.book.look(id)
    if display:
        assert (state, kept) == ("done", live)
    else:
        assert (state, kept["via"], kept["id8"]) == ("done", "subexec-7", BG)
        assert "zebra" not in json.dumps(kept)


@pytest.mark.parametrize("bad", [
    {"model": "gpt"}, {"effort": "ultra"}, {"perm_mode": "auto"}, {"perm_mode": "plan"}, {"cwd": "/a;rm -rf /"}, {"cwd": "$(id)"},
    {"cwd": "../x"}, {"cwd": "/a b"}, {"seq": "a b"}, {"seq": "$(id)"}, {"seq": True}, {"driver": "api"}, {"extra_env": {}}, {"prompt": 3},
    {"skip_perms": "yes"}, {"ctx_max": "70"}])
def test_launch_values_that_are_refused(bad):
    with pytest.raises(errand.Refused) as e:
        errand.TABLE["launch"].check({**LAUNCH, **bad})
    assert e.value.code == "args"


def test_launch_values_that_are_taken():
    for good in ({"cwd": "~"}, {"cwd": "/srv/가나/git.d/a-b_c"}, {"seq": 1766600000}, {"seq": "coord3"}, {"model": None}, {"effort": None},
                 {"ctx_max": 70}, {"skip_perms": False, "perm_mode": "plan"}):
        assert errand.TABLE["launch"].check({**LAUNCH, **good}) == {**LAUNCH, **good}


def test_resume_brings_the_job_back_without_asking_whose_it_is(body, cli, home, monkeypatch):
    jobs = home / "jobs"
    monkeypatch.setattr(claude_run, "JOBS_DIR", str(jobs))
    monkeypatch.delenv("WATCHDOG_CLAUDE_JOBS", raising=False)
    monkeypatch.setenv("WATCHDOG_CLAUDE_JOBS_ARCHIVE", str(home / "arch"))
    (home / "arch" / BG).mkdir(parents=True)
    cli.out = f"woke session {BG} with its saved options ()"
    assert body("resume", {"session_id": SID, "prompt": "이어서", "cwd": "/srv/w"}) == (
        "done", {"ok": True, "out": cli.out, "id8": BG, "stray": ""})
    assert (jobs / BG).is_dir()
    cli.out = "backgrounded · 0a0a0a0a · x"
    state, got = body("resume", {"session_id": SID, "prompt": "이어서", "cwd": "/srv/w"})
    assert (state, got["ok"], got["stray"]) == ("failed", False, "0a0a0a0a")


def test_resume_never_goes_into_a_session_that_already_runs(body, cli, home, monkeypatch):
    """산 세션에 `--resume` 을 쓰면 기록 없는 사본이 뜬다(이슈 #746). 도는지 모르는 것도 거절이다."""
    ask = lambda: body("resume", {"session_id": SID, "prompt": "이어서", "cwd": "/srv/w"})  # noqa: E731
    _session(home, sid=SID[:-1] + ("0" if SID[-1] != "0" else "1"))
    f = home / "claude-sessions" / f"{SID[:8]}.json"
    other = json.loads(f.read_text())
    cli.out = f"woke session {BG} with its saved options ()"
    f.write_text(json.dumps({**other, "jobId": "0a0a0a0a"}))
    assert ask()[0] == "done"                                       # 딴 세션이 도는 것은 상관없다
    cli.argv = None
    _session(home)
    state, got = ask()
    assert (state, got["code"], cli.argv) == ("refused", "busy", None)
    f.unlink()
    broken = home / "claude-sessions" / f"{os.getpid()}.json"
    broken.write_text("{")
    state, got = ask()
    assert (state, got["code"], cli.argv) == ("refused", "registry", None)
    broken.rename(broken.with_name("4194305.json"))                 # 죽은 프로세스가 남긴 파일은 영영 막지 않는다
    assert ask()[0] == "done"
    cli.argv = None
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(f.parent / "4194305.json"))
    state, got = ask()
    assert (state, got["code"], cli.argv) == ("refused", "registry", None)


def test_stop(body, cli, home):
    cli.out = f"stopped {BG}"
    _session(home)
    state, got = body("stop", {"bg_id": BG})
    assert (state, got["stopped"]) == ("done", True) and BG in cli.argv
    cli.argv = None
    _session(home, kind="interactive")
    assert body("stop", {"bg_id": BG}) == ("failed", {"stopped": False, "out": dispatch.TERMINAL_KEEP}) and cli.argv is None
    with pytest.raises(errand.Refused):
        errand.TABLE["stop"].check({"bg_id": "--all"})


def test_chat_goes_only_into_a_registered_socket(body, home):
    path = str(home / "s.sock")
    with socket.socket(socket.AF_UNIX) as ear:
        ear.bind(path)
        ear.listen(4)
        ear.settimeout(5)
        state, got = body("chat", {"sock": path, "text": "안녕"})
        assert (state, got["code"]) == ("refused", "socket")
        _session(home, sock=path)
        assert body("chat", {"sock": path, "text": "안녕 {{wd_bin}}"}) == ("done", {})
        conn, _ = ear.accept()
        with conn:
            assert json.loads(conn.makefile().readline())["message"]["content"] == "안녕 {wd_bin}"
    os.unlink(path)
    state, got = body("chat", {"sock": path, "text": "안녕"})
    assert (state, got["code"]) == ("failed", "error")
    assert body("chat", {"sock": "", "text": "안녕"})[1]["code"] == "socket"


def test_code_mail(body, home):
    state, got = body("code_mail", {"sid": SID, "full": "전문", "short": "짧은", "meta": {"n": 1}})
    assert state == "done" and codeinbox.status(SID, got["mid"])
    with pytest.raises(errand.Refused):
        errand.TABLE["code_mail"].check({"sid": "../x", "full": "", "short": "", "meta": {}})


def test_a_stop_pressed_right_after_a_message_waits_for_the_turn(body, home):
    """등록부가 아직 쉰다고 할 때 눌렀다. 상태를 바꿔 쓰는 중이라 파일이 반쪽일 수도 있다."""
    _session(home, status="idle")
    page = home / "claude-sessions" / f"{SID[:8]}.json"

    def begin():
        time.sleep(0.15)
        page.rename(page.with_name(f"{os.getpid()}.json")).write_text("{")
        time.sleep(0.15)
        _session(home, status="busy")
        page.with_name(f"{os.getpid()}.json").unlink()
    t = threading.Thread(target=begin)
    t.start()
    assert body("mark", {"op": "put", "sid": SID, "rid": 7, "turn": ""}) == ("done", {"ok": True, "id": 7})
    t.join()


def test_a_stop_mark_is_not_left_on_a_session_that_rests(body, home, monkeypatch):
    """쉬는지는 이 PC 의 등록부가 말한다 — 표식이 남으면 나중에 저절로 열린 딴 턴이 막힌다. 관제소의 거울은 양쪽으로 1초쯤 늦다."""
    monkeypatch.setattr(errand, "TURN_SEC", 0.1)
    put, stop = {"op": "put", "sid": SID, "rid": 7, "turn": ""}, home / "session-ctl" / SID / "stop"
    assert body("mark", put) == ("done", {"ok": False, "id": None, "late": "gone"})
    _session(home, status="idle", statusUpdatedAt=5000)
    assert body("mark", put) == ("done", {"ok": False, "id": None, "late": "idle", "at": 5000})
    _session(home, status="waiting")
    assert body("mark", put) == ("done", {"ok": False, "id": None, "late": "waiting"}) and not stop.exists()
    (home / "claude-sessions" / f"{os.getpid()}.json").write_text("{")        # 상태를 바꿔 쓰는 중이다
    (home / "claude-sessions" / f"{SID[:8]}.json").unlink()
    state, got = body("mark", put)
    assert (state, got["code"]) == ("refused", "registry") and not stop.exists()


def test_mark(body, home):
    _session(home, status="busy")
    record = home / "projects" / "-w" / f"{SID}.jsonl"
    record.parent.mkdir()
    record.write_text("x" * 123)
    stop = home / "session-ctl" / SID / "stop"
    assert body("mark", {"op": "put", "sid": SID, "rid": 7, "turn": "t-1"}) == ("done", {"ok": True, "id": 7})
    assert stop.read_text() == "7 t-1 123\n"            # 셋째 칸은 이 PC 의 기록에서 잰다
    assert body("mark", {"op": "put", "sid": SID, "rid": 8, "turn": ""}) == ("done", {"ok": True, "id": 7})      # 이미 선 표식이 남는다
    assert body("mark", {"op": "drop", "sid": SID, "only": 9}) == ("done", {"ok": False, "id": 7}) and stop.exists()
    assert body("mark", {"op": "drop", "sid": SID, "only": 7}) == ("done", {"ok": True, "id": 7}) and not stop.exists()
    assert body("mark", {"op": "drop", "sid": SID}) == ("done", {"ok": False, "id": None})
    for bad in ({"op": "put", "sid": SID}, {"op": "x", "sid": SID}, {"op": "put", "sid": SID, "rid": 1, "turn": "a b"},
                {"op": "drop", "sid": SID, "rid": 1}):
        with pytest.raises(errand.Refused):
            errand.TABLE["mark"].check(bad)


def test_job(body, home, monkeypatch):
    monkeypatch.setattr(claude_run, "JOBS_DIR", str(home / "jobs"))
    monkeypatch.delenv("WATCHDOG_CLAUDE_JOBS", raising=False)
    monkeypatch.setenv("WATCHDOG_CLAUDE_JOBS_ARCHIVE", str(home / "arch"))
    (home / "arch" / BG).mkdir(parents=True)
    state = home / "jobs" / BG / "state.json"
    (home / "arch" / BG / "state.json").write_text(json.dumps({"name": "가", "respawnFlags": ["--model", "opus"]}))
    assert body("job", {"op": "unarchive", "bg_id": BG}) == ("done", {"ok": True})
    assert body("job", {"op": "rename_session", "bg_id": BG, "issue_no": 12}) == ("done", {"ok": True})
    assert body("job", {"op": "set_respawn_opts", "bg_id": BG, "model": "sonnet", "effort": None}) == ("done", {"ok": True})
    got = json.loads(state.read_text())
    assert got["name"] == "#12 가" and got["respawnFlags"] == ["--model", "sonnet"]
    assert body("job", {"op": "unarchive", "bg_id": "0a0a0a0a"}) == ("failed", {"ok": False})
    for bad in ({"op": "rmtree", "bg_id": BG}, {"op": "rename_session", "bg_id": BG}, {"op": "unarchive", "bg_id": BG, "issue_no": 1},
                {"op": "set_respawn_opts", "bg_id": BG, "model": "gpt", "effort": None}):
        with pytest.raises(errand.Refused):
            errand.TABLE["job"].check(bad)


def test_kill_touches_only_the_process_that_was_named(body, monkeypatch):
    monkeypatch.setattr(forcerelay, "_kill", os.kill)
    p = subprocess.Popen(["sleep", "60"])
    try:
        start = sessguard.proc_start(p.pid)
        assert body("kill", {"pid": p.pid, "start": str(int(start) + 1)}) == ("done", {"gone": True}) and p.poll() is None
        threading.Thread(target=p.wait, daemon=True).start()            # 좀비로 남으면 산 것으로 읽힌다
        assert body("kill", {"pid": p.pid, "start": start}) == ("done", {"gone": True})
        assert p.wait(5) == -signal.SIGTERM
    finally:
        p.kill()
    for bad in ({"pid": 1, "start": "5"}, {"pid": 0, "start": "5"}, {"pid": -5, "start": "5"}, {"pid": 99, "start": ""}, {"pid": True, "start": "5"}):
        with pytest.raises(errand.Refused):
            errand.TABLE["kill"].check(bad)


def _piece(data, at, n, path="12/345"):
    return {"path": path, "off": at, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "data": base64.b64encode(data[at:at + n]).decode()}


def _placed(home, n, path="12/345"):
    """다 놓인 `put` 의 답 — 놓인 자리도 말한다."""
    return {"done": True, "at": n, "file": str(home / "files" / path)}


def test_put_in_pieces(body, home):
    data, root = os.urandom(2500), home / "files"
    root.mkdir()
    assert body("put", _piece(data, 0, 0)) == ("done", {"done": False, "at": 0})             # 얼마나 와 있나
    assert body("put", _piece(data, 0, 1000)) == ("done", {"done": False, "at": 1000})
    assert body("put", _piece(data, 2000, 500)) == ("done", {"done": False, "at": 1000})      # 건너뛴 조각은 안 적는다
    assert body("put", _piece(data, 1000, 1000)) == ("done", {"done": False, "at": 2000})
    assert not (root / "12" / "345").exists()
    assert body("put", _piece(data, 2000, 1000)) == ("done", _placed(home, 2500))
    assert (root / "12" / "345").read_bytes() == data and stat.S_IMODE(os.stat(root / "12" / "345").st_mode) == 0o600
    assert os.listdir(root / "12") == ["345"]
    assert body("put", _piece(data, 0, 0)) == ("done", _placed(home, 2500))                   # 이미 있는 것은 다시 안 받는다
    assert body("put", _piece(b"", 0, 0, "12/small/345")) == ("done", _placed(home, 0, "12/small/345"))
    assert body("put", _piece(b"new", 0, 3)) == ("done", _placed(home, 3)) and (root / "12" / "345").read_bytes() == b"new"


def test_put_with_a_wrong_mark_leaves_nothing(body, home):
    (home / "files").mkdir()
    bad = {**_piece(b"abc", 0, 3), "sha256": "0" * 64}
    state, got = body("put", bad)
    assert (state, got["code"]) == ("refused", "digest") and os.listdir(home / "files" / "12") == []


def test_put_that_was_placed_is_not_told_as_not_done(body, home, monkeypatch):
    """이름을 바꾼 뒤의 폴더 `fsync` 가 지면 파일은 놓였다."""
    real_fsync, real_replace, placed = os.fsync, os.replace, []

    def replace(*a, **k):
        real_replace(*a, **k)
        placed.append(1)

    def fsync(fd):
        if placed:
            raise OSError(5, "Input/output error")
        real_fsync(fd)
    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(os, "fsync", fsync)
    data = "첨부".encode()
    state, got = body("put", _piece(data, 0, 99))
    assert (state, got["code"]) == ("failed", "unsure")
    assert (home / "files" / "12" / "345").read_bytes() == data


@pytest.mark.parametrize("path", ["../x", "/etc/passwd", "12/../../x", "12", "12/", "12/a", "12/small/../1", "12/345\n", "12/345.tmp", ""])
def test_put_refuses_a_path_outside(path):
    with pytest.raises(errand.Refused) as e:
        errand.TABLE["put"].check(_piece(b"x", 0, 1, path))
    assert e.value.code == "args"


def test_put_refuses_links(body, home):
    root, out = home / "files", home / "out"
    out.mkdir()
    (root / "12").mkdir(parents=True)
    (out / "victim").write_text("그대로")
    (root / "12" / "1").symlink_to(out / "victim")
    (root / "13").symlink_to(out)
    (root / "14").mkdir()
    (root / "14" / "small").symlink_to(out)
    for path in ("12/1", "13/1", "14/small/1"):
        state, got = body("put", _piece(b"x", 0, 1, path))
        assert (state, got["code"]) == ("refused", "link"), path
    (root / "12" / f".2.{hashlib.sha256(b'x').hexdigest()[:16]}.part").symlink_to(out / "victim")
    assert body("put", _piece(b"x", 0, 1, "12/2"))[1]["code"] == "link"
    assert os.listdir(out) == ["victim"] and (out / "victim").read_text() == "그대로"


# ── 옮긴 이슈의 증거와 임시 자리(판 7) ──

@pytest.fixture
def keeps(home, monkeypatch):
    """이 PC 의 증거 폴더와 임시 자리."""
    import consolecopy
    monkeypatch.setattr("showreg.PROOF_ROOT", str(home / "proofs"))
    monkeypatch.setattr(consolecopy, "scratch_root", lambda: str(home / "cache"))
    return {"proof": home / "proofs", "scratch": home / "cache"}


def test_put_lays_evidence_and_scratch_and_never_over_what_is_there(body, home, keeps):
    data, deep = os.urandom(2500), "scratch/i77/메모/" + "가" * 80 + ".txt"
    assert body("put", _piece(data, 0, 1000, deep)) == ("done", {"done": False, "at": 1000})
    assert body("put", _piece(data, 1000, 1500, deep)) == ("done", {"done": True, "at": 2500, "file": str(keeps["scratch"] / deep[8:])})
    assert (keeps["scratch"] / deep[8:]).read_bytes() == data and os.listdir(keeps["scratch"]) == ["i77"]
    assert body("put", _piece(data, 0, 0, deep))[1]["done"]                                     # 두 번 보내도 한 번이다
    assert body("put", _piece(b"x", 0, 1, "proof/77-둘째/a.png"))[1]["done"] and (keeps["proof"] / "77-둘째" / "a.png").read_bytes() == b"x"
    state, got = body("put", _piece(b"other", 0, 5, deep))
    assert (state, got["code"]) == ("refused", "occupied") and (keeps["scratch"] / deep[8:]).read_bytes() == data
    assert not (home / "files").exists()


@pytest.mark.parametrize("path", ["proof/77", "proof/x/a", "proof/../a", "proof/77/../../a", "proof/77//a", "proof/77/a/", "scratch/77/a", "scratch/i77",
                                  "scratch/i77/./a", "scratch/i77x/a", "scratch/../i77/a", "projects/i77/a", "/proof/77/a", "scratch/i77/\0", "cache/i77/a"])
def test_put_takes_only_the_issue_folders(path):
    with pytest.raises(errand.Refused) as e:
        errand.TABLE["put"].check(_piece(b"x", 0, 1, path))
    assert e.value.code == "args"


def test_put_does_not_leave_the_issue_folders(body, home, keeps):
    out = home / "out"
    out.mkdir()
    keeps["scratch"].mkdir()
    (keeps["scratch"] / "i1").symlink_to(out)
    (keeps["scratch"] / "i2").mkdir()
    (keeps["scratch"] / "i2" / "sub").symlink_to(out)
    (keeps["scratch"] / "i2" / "a").symlink_to(out / "a")
    for path in ("scratch/i1/a", "scratch/i2/sub/a", "scratch/i2/a"):
        state, got = body("put", _piece(b"x", 0, 1, path))
        assert (state, got["code"]) == ("refused", "link"), path
    assert os.listdir(out) == []
    big = {**_piece(b"", 0, 0, "scratch/i2/big"), "size": (20 << 20) + 1}
    assert body("put", big)[1]["code"] == "args"


def test_sweep_takes_old_pieces_of_evidence_only(body, home, keeps):
    body("put", _piece(b"abc", 0, 1, "scratch/i77/a"))
    body("put", _piece(b"abc", 0, 1, "proof/77/a"))
    mine = keeps["scratch"] / ".12.0123456789abcdef.part"                # 첨부 조각의 꼴이지만 우리가 놓은 것이 아니다
    mine.write_text("남의 것")
    errand._sweep_parts(time.time())
    assert len(os.listdir(keeps["scratch"])) == 3
    errand._sweep_parts(time.time() + errand.KEEP_SEC + 5)
    assert sorted(os.listdir(keeps["scratch"])) == [mine.name, "i77"] and os.listdir(keeps["proof"]) == ["77"]


# ── 저장소 ──

@pytest.fixture
def app(home, monkeypatch):
    """작은 사본의 등록 표 — `app` 의 자리는 아직 없다."""
    top = home / "git" / "app"
    got = [({"key": key, "base": "main", "enabled": on}, {"local_path": str(path)}) for key, on, path in (("app", 1, top), ("off", 0, home / "off"))]
    monkeypatch.setattr("config._registry_rows", lambda: got)
    return top


def test_a_repo_is_laid_once_and_then_follows_the_base(body, app, home):
    src = home / "src"
    src.mkdir()
    git(src, "init", "-q", "-b", "main")
    git_commit(src, "첫", **{"a.txt": "a\n"})
    one = git(src, "rev-parse", "HEAD")
    assert body("base", {"repo": "app", "sha": one})[1]["code"] == "refused"
    assert body("repo_new", {"repo": "app", "origin": "git@github.com:o/app.git"}) == ("done", {"path": str(app), "made": True})
    assert git(app, "remote", "get-url", "origin") == "git@github.com:o/app.git" and git(app, "symbolic-ref", "HEAD") == "refs/heads/main"
    assert body("repo_new", {"repo": "app", "origin": ""}) == ("done", {"path": str(app), "made": False})
    assert os.listdir(app.parent) == ["app"]

    state, got = body("base", {"repo": "app", "sha": one})
    assert state == "done" and got["why"], "아직 안 받은 커밋이다"
    git(app, "fetch", "-q", str(src), "main:refs/pc/tower/heads/main")
    assert body("base", {"repo": "app", "sha": one}) == ("done", {"why": ""})
    assert (app / "a.txt").read_text() == "a\n" and git(app, "status", "--porcelain") == ""

    git_commit(src, "둘", **{"a.txt": "b\n"})
    two = git(src, "rev-parse", "HEAD")
    git(app, "fetch", "-q", str(src), "main:refs/pc/tower/heads/main")
    (app / "a.txt").write_text("고치는 중\n")
    state, got = body("base", {"repo": "app", "sha": two})
    assert state == "done" and got["why"] and git(app, "rev-parse", "main") == one and (app / "a.txt").read_text() == "고치는 중\n"
    git(app, "checkout", "-q", "a.txt")
    assert body("base", {"repo": "app", "sha": two}) == ("done", {"why": ""}) and (app / "a.txt").read_text() == "b\n"


def test_a_repo_is_not_laid_over_anything(body, app, home):
    app.mkdir(parents=True)
    assert body("repo_new", {"repo": "app", "origin": ""})[1]["made"] is True, "빈 폴더는 쓴다"
    shutil.rmtree(app)
    app.mkdir()
    (app / "내것").write_text("x")
    got = body("repo_new", {"repo": "app", "origin": ""})
    assert got[0] == "refused" and got[1]["code"] == "refused" and os.listdir(app) == ["내것"]
    shutil.rmtree(app)
    (home / "딴곳").mkdir()
    app.symlink_to(home / "딴곳")
    assert body("repo_new", {"repo": "app", "origin": ""})[0] == "refused" and os.listdir(home / "딴곳") == []
    assert body("repo_new", {"repo": "off", "origin": ""})[0] == body("repo_new", {"repo": "none", "origin": ""})[0] == "refused"
    assert os.listdir(app.parent) == ["app"]


def test_a_repo_that_could_not_be_laid_leaves_nothing(body, app, home, monkeypatch):
    (home / "bin").mkdir()
    (home / "bin" / "git").write_text("#!/bin/sh\n[ \"$1\" = init ] && exec /usr/bin/git \"$@\"\nexit 3\n")
    (home / "bin" / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{home / 'bin'}:{os.environ['PATH']}")
    got = body("repo_new", {"repo": "app", "origin": "https://example.com/app.git"})
    assert got[0] == "failed" and got[1]["code"] == "error" and os.listdir(app.parent) == []


def test_only_an_address_that_is_not_a_command_can_be_an_origin():
    check = errand.TABLE["repo_new"].check
    for good in ("", "https://github.com/o/r.git", "ssh://git@host:22/o/r", "git@github.com:o/r.git", "github-team:o/r", "/srv/git/r.git"):
        assert check({"repo": "app", "origin": good})
    for bad in ("ext::sh -c x", "ext::sh", "fd::7", "-oProxyCommand=x", "--upload-pack=x", "ssh://-oProxyCommand=x/y", "-x@h:o", "h:-x", "http://h/r",
                "file:///etc", "https://h/r\nx", "https://h/a b", "r", "../r", None, 3):
        with pytest.raises(errand.Refused):
            check({"repo": "app", "origin": bad})
    for bad in ({"repo": "../x", "sha": "a" * 40}, {"repo": "app", "sha": "main"}, {"repo": "app", "sha": "a" * 40, "base": "x"}):
        with pytest.raises(errand.Refused):
            errand.TABLE["base"].check(bad)


def test_two_errands_on_one_repo_wait_for_each_other():
    a, b = errand._keys("repo_new", {"repo": "app"}), errand._keys("base", {"repo": "app"})
    assert a == b and a.isdisjoint(errand._keys("base", {"repo": "edge"}))


def test_put_takes_a_root_that_is_a_link(body, home):
    """첨부 폴더 자체를 큰 디스크로 돌려 둔 자리 — 놓은 사람은 이 PC 의 주인이다."""
    (home / "big").mkdir()
    (home / "files").symlink_to(home / "big")
    assert body("put", _piece(b"x", 0, 1)) == ("done", _placed(home, 1)) and (home / "big" / "12" / "345").read_bytes() == b"x"


# ── 부르는 쪽 ───────────────────────────────────────────────────────────────

@pytest.fixture
def bridge(home):
    """작은 가짜 다리 — `talk(말, 바이트, 보내기)` 가 이음 하나를 맡고, 돌아오면 끊는다."""
    os.makedirs(home / "run" / "ask")
    ears = []

    def start(talk, pc="w1"):
        ear = socket.socket(socket.AF_UNIX)
        ear.bind(str(home / "run" / "ask" / f"{pc}.sock"))
        ear.listen(16)
        ears.append(ear)

        def one(conn):
            def send(head, body=None):
                data = json.dumps(body).encode() if body is not None else b""
                conn.sendall(json.dumps({**head, **({"len": len(data)} if data else {})}).encode() + b"\n" + data)
            with conn:
                frames = pcagent._Frames()
                while data := conn.recv(1 << 16):
                    for head, tail in frames.feed(data):
                        return talk(head, tail, send)

        def loop():
            with contextlib.suppress(OSError):
                while True:
                    threading.Thread(target=one, args=(ear.accept()[0],), daemon=True).start()
        threading.Thread(target=loop, daemon=True).start()
    yield start
    for ear in ears:
        with contextlib.suppress(OSError):
            ear.shutdown(socket.SHUT_RDWR)
        ear.close()


def test_call_gives_the_answer(bridge):
    heard = []

    def talk(head, tail, send):
        heard.append((head, json.loads(tail)))
        send({"errand": "got", "id": head["id"]})
        send({"errand": "end", "id": _id(), "state": "refused"}, {"code": "x", "reason": "딴 번호"})
        send({"errand": "end", "id": head["id"], "state": heard[-1][1]["state"]}, {"rc": 1})
    bridge(talk)
    id = _id()
    assert errand.call("w1", "launch", {"state": "done"}, id=id) == {"rc": 1}
    assert {k: heard[0][0][k] for k in ("errand", "id", "name", "v")} == {"errand": "do", "id": id, "name": "launch", "v": errand.VERSION}
    assert errand.call("w1", "launch", {"state": "failed"}) == {"rc": 1}      # 몸통이 답했다 — 안 됐다는 것도 답이다
    assert heard[0][0]["id"] != heard[1][0]["id"]


@pytest.mark.parametrize("state,body,want", [
    ("refused", {"code": "away", "reason": "닿지 않는다"}, errand.Refused),
    ("failed", {"code": "error", "reason": "연결 실패"}, errand.Refused),
    ("failed", {"code": "unsure", "reason": "모른다"}, errand.Unsure),
    ("딴것", {}, errand.Unsure),
])
def test_call_tells_not_done_from_not_known(bridge, state, body, want):
    bridge(lambda head, tail, send: send({"errand": "end", "id": head["id"], "state": state}, body))
    with pytest.raises(want) as e:
        errand.call("w1", "stop", {"bg_id": BG})
    assert body.get("reason", "") in str(e.value)
    assert isinstance(e.value, work.Refused if want is errand.Refused else subprocess.TimeoutExpired)


def test_call_when_it_broke_or_took_too_long(bridge, home):
    with pytest.raises(errand.Refused) as e:                    # 듣는 것이 없다
        errand.call("w1", "chat", {})
    assert e.value.code == "away"
    bridge(lambda head, tail, send: None)                       # 받고 끊겼다
    with pytest.raises(errand.Unsure):
        errand.call("w1", "chat", {"text": SECRET})
    bridge(lambda head, tail, send: send({"errand": "is", "id": head["id"], "state": "started"}), pc="w2")
    with pytest.raises(errand.Unsure):
        errand.call("w2", "chat", {})
    bridge(lambda head, tail, send: (send({"errand": "got", "id": head["id"]}), time.sleep(3)), pc="w3")
    at = time.monotonic()
    with pytest.raises(errand.Unsure) as e:
        errand.call("w3", "chat", {"text": SECRET}, timeout=0.3)
    assert time.monotonic() - at < 2 and SECRET not in str(e.value) + repr(e.value) + repr(e.value.args)
    bridge(lambda head, tail, send: send({"errand": "\udcff"}), pc="w4")
    with pytest.raises(errand.Unsure):
        errand.call("w4", "chat", {})


def test_a_word_that_did_not_all_leave_was_not_done(home, bridge):
    """다리는 다 받은 말만 나른다 — 반만 간 말은 안 한 것이다."""
    ear = socket.socket(socket.AF_UNIX)
    ear.bind(str(home / "run" / "ask" / "w1.sock"))
    ear.listen(1)

    def slam():
        conn = ear.accept()[0]
        conn.recv(10)
        conn.close()
    t = threading.Thread(target=slam)
    t.start()
    with pytest.raises(errand.Refused):
        errand.call("w1", "put", {"data": "x" * (4 << 20)})
    t.join()
    ear.close()


def test_call_refuses_before_it_sends(bridge):
    heard = []
    bridge(lambda head, tail, send: heard.append(head))
    for pc, name, args in (("../w1", "chat", {}), ("w1", "rm", {}), ("w1", "put", {"data": "x" * (errand.VALUE_MAX + 1)})):
        with pytest.raises(errand.Refused):
            errand.call(pc, name, args)
    with pytest.raises(ValueError):
        errand.call("w1", "chat", {}, id="x")
    assert heard == []


def test_ask_what(bridge):
    said = {}

    def talk(head, tail, send):
        assert head == {"errand": "what", "id": head["id"]}
        if said:
            send({"id": head["id"], **said["head"]}, said["body"])
    bridge(talk)
    for state, body in (("none", {}), ("started", {}), ("done", {"rc": 0}), ("refused", {"code": "refused", "reason": "x"}), ("failed", {"rc": 2})):
        said.update(head={"errand": "is", "state": state}, body=body)
        assert errand.ask_what("w1", _id()) == (state, body)
    said.update(head={"errand": "end", "state": "refused"}, body={"code": "away", "reason": "닿지 않는다"})

    def unasked(pc):                    # 못 물은 것은 「안 했다」가 아니다
        with pytest.raises(errand.Unsure) as e:
            errand.ask_what(pc, _id())
        assert not isinstance(e.value, work.Refused)
    unasked("w1")
    said.clear()
    unasked("w1")
    unasked("w9")
    unasked("../w1")


def test_call_through_a_bridge_to_a_real_child(bridge, child, home):
    """부르는 쪽에서 진짜 자식의 진짜 몸통까지."""
    c = child(stub=False)
    lock = threading.Lock()

    def talk(head, tail, send):
        with lock:
            c.say({k: v for k, v in head.items() if k != "len"}, tail)
            h, body = c.until(lambda h: h["errand"] in ("end", "is") and h["id"] == head["id"])
        send({k: v for k, v in h.items() if k != "len"}, body)
    bridge(talk)
    data, id = "첨부".encode(), _id()
    assert errand.call("w1", "put", _piece(data, 0, 99), id=id) == _placed(home, len(data))
    assert (home / "files" / "12" / "345").read_bytes() == data
    assert errand.ask_what("w1", id) == ("done", _placed(home, len(data)))
    with pytest.raises(errand.Refused, match="소켓"):
        errand.call("w1", "chat", {"sock": "/no/such", "text": "안녕"})


def test_the_table():
    assert {k: v.timeout for k, v in errand.TABLE.items()} == {
        "launch": 30, "resume": 30, "say": 20, "stop": 20, "chat": 10, "code_mail": 10, "mark": 10, "job": 10, "kill": 15, "put": 60,
        "base": 60, "repo_new": 60, "show_add": 15, "wt_make": 120, "wt_keep": 120, "wt_drop": 120, "bench": 200, "acct": 60, "retention_clean": 45, "remote_view": 120,
        "merge_spawn": 15, "repo_job": 15, "git_push": 200, "git_fetch": 200, "copies": 10, "job_run": 15, "job_result": 10, "issue_low": 20, "sync": 20}


def test_copies_puts_the_two_small_copies_and_takes_them_back(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    off, brake = tmp_path / "pcrun-off", tmp_path / "subagent-brake.json"
    monkeypatch.setattr("config.PCRUN_OFF", str(off))

    before = set(os.listdir(tmp_path))

    def put(**args):
        copies = errand.TABLE["copies"]
        return errand._outcome(copies, copies.check(args))

    assert put(brake='{"session_cut": 400000}\n', pcrun_off=True) == ("done", {})
    assert brake.read_text() == '{"session_cut": 400000}\n' and off.exists()
    assert put(brake="", pcrun_off=False) == ("done", {}) and not brake.exists() and not off.exists()
    assert put(brake="", pcrun_off=False) == ("done", {}), "두 번 놓아도 같다"
    off.write_text("")                                          # 사람이 그 PC 에 만든 표지
    put(brake="", pcrun_off=True)
    put(brake="", pcrun_off=False)
    assert off.read_text() == ""
    assert set(os.listdir(tmp_path)) - before == {"pcrun-off"}, "두 자리 밖에는 안 만든다"


def test_copies_leaves_no_half_made_mark(tmp_path, monkeypatch):
    """적다가 지면(꽉 찬 디스크) 글이 빈 표지가 남지 않는다 — 남으면 관제소가 거둬도 「사람이 만든 것」으로 읽혀 안 지워진다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    off = tmp_path / "pcrun-off"
    monkeypatch.setattr("config.PCRUN_OFF", str(off))
    copies = errand.TABLE["copies"]
    real = open

    def full(path, *a, **kw):
        f = real(path, *a, **kw)
        if "pcrun-off" in str(path):
            def write(_text):
                raise OSError(28, "No space left on device")
            f.write = write
        return f
    monkeypatch.setattr(errand, "open", full, raising=False)
    with pytest.raises(OSError):
        copies.fn({"brake": "", "pcrun_off": True})
    assert not off.exists()
    monkeypatch.setattr(errand, "open", real, raising=False)
    copies.fn({"brake": "", "pcrun_off": True})
    copies.fn({"brake": "", "pcrun_off": False})
    assert not off.exists()


@pytest.mark.parametrize("args", [
    {"brake": "[]", "pcrun_off": True}, {"brake": "{", "pcrun_off": True}, {"brake": None, "pcrun_off": True},
    {"brake": '{"a": "' + "x" * 5000 + '"}', "pcrun_off": True}, {"brake": "", "pcrun_off": 1}, {"brake": ""},
    {"brake": "", "pcrun_off": False, "path": "/srv/x"}])
def test_copies_takes_no_place_and_no_odd_value(args):
    with pytest.raises(errand.Refused):
        errand.TABLE["copies"].check(args)


_SWITCH = {"op": "switch", "name": "b", "approve": True, "at": 1.5, "shared": ["0123456789abcdef"]}


def test_acct_switch_carries_the_hubs_chains_by_hash_only():
    check = errand.TABLE["acct"].check
    assert check(_SWITCH) is _SWITCH and check({**_SWITCH, "shared": []}) and check({**_SWITCH, "auto": True})
    for bad in ({"shared": ["sk-ant-ort01-토큰"]}, {"shared": "0123456789abcdef"}, {"shared": None}, {"at": True}, {"at": float("nan")}, {"auto": 1}, {"name": "../x"}, {"creds": {}}):
        with pytest.raises(errand.Refused):
            check({**_SWITCH, **bad})
    with pytest.raises(errand.Refused):
        check({k: v for k, v in _SWITCH.items() if k != "shared"})
