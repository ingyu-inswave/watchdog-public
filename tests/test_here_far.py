"""이슈 #20676 판 8 task 9 — 「여기서 묻기」가 세션 PC 에서 돈다. 답은 오는 대로 흐르고, 그만두면 그 PC 의 프로세스가 끝나고, 이어 묻기는 처음 답한 PC 로 간다.

작업자는 이 프로세스의 창구 서버(`farside._Server`)이고 `claude` 는 `fake_claude_here.py` 다."""
import contextlib
import os
import socket
import threading

import pytest

import farside
import herask_run as hr
import pcpick
import wdhome
from test_herask_run import H, M, Reading, _alive, _ask, _body, _gone, _more, _text, conn, fake  # noqa: F401 — 픽스처


class Window:
    """`pc` 의 창구. `shut` 이면 안 닿는다."""

    def __init__(self, pc):
        self.pc, self.path, self.took = pc, farside.hub_sock(pc), []
        self.open()

    def open(self):
        self.ear = socket.socket(socket.AF_UNIX)
        self.ear.bind(self.path)
        self.ear.listen(16)
        self.srv = farside._Server(self.ear, lambda line: None)
        real = self.srv._one
        self.srv._one = lambda c: (self.took.append(c), real(c))[1]
        threading.Thread(target=self._loop, args=(self.srv,), daemon=True).start()

    def _loop(self, srv):
        while srv.take():
            pass

    def cut(self):
        """이어진 것을 모두 끊는다."""
        with self.srv.lock:
            for c in self.srv.conns:
                with contextlib.suppress(OSError):
                    c.sock.shutdown(socket.SHUT_RDWR)

    def shut(self):
        with contextlib.suppress(OSError):
            self.ear.shutdown(socket.SHUT_RDWR)
        self.ear.close()
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.path)


@pytest.fixture
def pcs(fake, short_dir, conn, monkeypatch):  # noqa: F811
    """세션을 안 받는 관제소 PC 와 세션 PC 둘."""
    monkeypatch.setenv(wdhome.ENV, str(short_dir))
    os.makedirs(wdhome.path("run", "far"))
    got = {pc: Window(pc) for pc in ("w1", "w2")}
    monkeypatch.setattr(pcpick, "short_pcs", lambda c, key=None: (list(got), ""))
    conn.executemany("INSERT INTO pc(name, ssh, jobs, session_slots, created, updated) VALUES (?, ?, ?, 2, '', '')",
                     [("hub", "local", "run"), ("w1", "me@w1", "session"), ("w2", "me@w2", "session")])
    conn.commit()
    yield got
    for w in got.values():
        w.shut()


def _pc(c, id):
    return hr.herask_db.get(c, id)["read"].get("pc")


def test_세션_PC_에서_돌고_이어_묻기는_그_PC_로_간다(fake, pcs, conn):  # noqa: F811
    rows = _ask()
    assert _text(rows, "m") == M and _text(rows, "h") == H and rows[-1]["state"] == "done"
    root = rows[0]["root"]
    assert _pc(conn, root) == "w1" and "pc" not in rows[0]["read"]
    assert len(pcs["w1"].took) == 1 and pcs["w2"].took == []
    pcs["w1"].shut()
    assert _ask(again=True)[-1]["state"] == "done" and len(pcs["w2"].took) == 1      # 새 물음은 다른 PC 로 간다
    last = _more(root)[-1]
    assert last["t"] == "fail" and "w1" in last["text"] and "이어 묻지 못한다" in last["text"] and len(pcs["w2"].took) == 1
    pcs["w1"].open()
    rows = _more(root)
    assert rows[-1]["state"] == "done" and "--resume" in fake.calls()[-1]["argv"] and _pc(conn, rows[0]["id"]) == "w1"


def test_답이_오는_대로_흐르고_그만두면_그_PC_의_프로세스가_끝난다(fake, pcs, conn):  # noqa: F811
    fake.gate()
    r = Reading(hr.ask(_body()))
    r.has("text")                                                       # 답이 끝나기 앞에 왔다
    pid = fake.wait_calls(1)[0]["pid"]
    assert _alive(pid)
    assert hr.stop(r.has("begin")["id"])
    assert r.end()[-1]["state"] == "stopped"
    _gone(pid)
    fake.mode("hang")                                                   # TERM 을 안 듣는 것도
    r = Reading(hr.ask(_body(again=True)))
    pid = fake.wait_calls(2)[1]["pid"]
    hr.stop(r.has("begin")["id"])
    assert r.end()[-1]["state"] == "stopped"
    _gone(pid)


def test_도중에_끊기면_다시_묻지_않는다(fake, pcs, conn):  # noqa: F811
    root = _ask()[0]["root"]
    fake.mode("hang")
    r = Reading(hr.ask(_body(root=root, q="왜")))
    pid = fake.wait_calls(2)[1]["pid"]
    pcs["w1"].cut()
    last = r.end()[-1]
    assert last["t"] == "fail" and "끊겼다" in last["text"] and len(fake.calls()) == 2 and pcs["w2"].took == []
    _gone(pid)


def test_그_PC_에_기록이_없으면_원문을_다시_싣는다(fake, pcs, conn):  # noqa: F811
    root = _ask()[0]["root"]
    for d, _s, files in os.walk(os.environ["WATCHDOG_CLAUDE_PROJECTS"]):
        for f in files:
            os.remove(os.path.join(d, f))
    rows = _more(root)
    assert rows[-1]["state"] == "done" and "--session-id" in fake.calls()[-1]["argv"] and "[앞 문답]" in fake.calls()[-1]["stdin"]
    assert _pc(conn, rows[0]["id"]) == "w1"


def test_관제소_PC_에서_물었던_것은_세션_PC_가_원문부터_잇는다(fake, pcs, conn, monkeypatch):  # noqa: F811
    with monkeypatch.context() as m:
        m.setattr(pcpick, "short_pcs", lambda c, key=None: None)
        root = _ask()[0]["root"]
    assert _pc(conn, root) is None and pcs["w1"].took == []
    assert _more(root)[-1]["state"] == "done" and "--session-id" in fake.calls()[-1]["argv"] and len(pcs["w1"].took) == 1


def test_관제소가_돌아온_PC_의_문답은_여기_기록으로_잇는다(fake, pcs, conn, monkeypatch):  # noqa: F811
    root = _ask()[0]["root"]
    assert _pc(conn, root) == "w1"
    pcs["w1"].shut()
    conn.execute("DELETE FROM pc WHERE name='hub'")                     # 관제소가 w1 로 돌아왔다. 기록은 이 PC 에 있다
    conn.execute("UPDATE pc SET ssh='local' WHERE name='w1'")
    conn.commit()
    monkeypatch.setattr(pcpick, "short_pcs", lambda c, key=None: None)
    rows = _more(root)
    assert rows[-1]["state"] == "done" and "--resume" in fake.calls()[-1]["argv"] and _pc(conn, rows[0]["id"]) is None
    monkeypatch.setattr(pcpick, "short_pcs", lambda c, key=None: (["w2"], ""))      # w1 이 세션을 안 받는 관제소면 세션 PC 가 원문부터 잇는다
    rows = _more(root)
    assert rows[-1]["state"] == "done" and "--resume" not in fake.calls()[-1]["argv"] and _pc(conn, rows[0]["id"]) == "w2"


@pytest.mark.parametrize("gone", ["DELETE FROM pc WHERE name='w1'", "UPDATE pc SET jobs='run' WHERE name='w1'"])
def test_세션을_더_안_받게_된_PC_의_문답은_원문부터_잇는다(fake, pcs, conn, gone):  # noqa: F811
    root = _ask()[0]["root"]
    pcs["w1"].shut()
    conn.execute(gone)
    conn.commit()
    del pcs["w1"]
    rows = _more(root)
    assert rows[-1]["state"] == "done" and "--resume" not in fake.calls()[-1]["argv"] and _pc(conn, rows[0]["id"]) == "w2"


def test_받을_PC_가_없으면_부르지_않는다(fake, pcs, conn, monkeypatch):  # noqa: F811
    for w in pcs.values():
        w.shut()
    last = _ask()[-1]
    assert last["t"] == "fail" and "w2" in last["text"] and fake.calls() == []
    monkeypatch.setattr(pcpick, "short_pcs", lambda c, key=None: ([], "w1 이 닿지 않아 지금은 돌릴 곳이 없다"))
    row, = _ask(again=True)
    assert row["t"] == "fail" and row["text"].endswith("돌릴 곳이 없다")


@pytest.mark.parametrize("bad", [{"model": "x"}, {"effort": "x"}, {"sid": "../x"}, {"size": 0}, {"size": 1 << 40}, {"what": "sh"}, {"resume": "no"}])
def test_창구는_표_밖의_값을_안_받는다(fake, pcs, bad):  # noqa: F811
    a = {"what": "ask", "model": "sonnet", "effort": "low", "sid": "00000000-0000-4000-8000-000000000001", "resume": False, "size": 3, **bad}
    with pytest.raises(farside.Failed) as e:
        farside.stream("w1", "here", a)
    assert e.value.code == "refused" and fake.calls() == []


def test_이음에_물린_껍데기가_사람의_셸_설정을_안_읽는다(fake, pcs, conn, tmp_path, monkeypatch):  # noqa: F811
    """bash 는 표준 입력이 소켓이면 ssh 로 불린 줄 알고 `~/.bashrc` 를 읽는다."""
    (tmp_path / "h").mkdir()
    (tmp_path / "h" / ".bashrc").write_text(f"touch {tmp_path}/read\n")
    monkeypatch.setenv("HOME", str(tmp_path / "h"))
    monkeypatch.delenv("SHLVL", raising=False)
    assert _ask()[-1]["state"] == "done" and not (tmp_path / "read").exists()
