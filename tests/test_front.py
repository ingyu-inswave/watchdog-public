"""앞문(이슈 #20676 판 8) — 유닛 넷의 글, 놓기와 걷기, 그리고 진짜 `systemd-socket-proxyd` 로 다리의 소켓까지. systemd 유닛은 하나도 안 띄운다."""
import contextlib
import os
import shutil
import socket
import subprocess
import sys
import threading
import time

import pytest

import config
import front
import units
import wdhome

ME = "192.0.2.10"
NAMES = ["watchdog-front.socket", "watchdog-front.service", "watchdog-front-preview.socket", "watchdog-front-preview.service"]


class Ctl:
    """가짜 systemctl — 유닛의 켜짐과 돎을 파일과 함께 흉내 낸다."""

    def __init__(self, d):
        self.d, self.active, self.enabled, self.calls, self.fail = d, set(), set(), [], ()

    def __call__(self, args):
        self.calls.append(args)
        verb, who = args[0], [a for a in args[1:] if a[0] != "-"]
        if verb in self.fail:
            return 1, "Failed to listen: Address already in use"
        if verb == "enable":
            for n in who:
                assert (self.d / n).is_file()
                self.enabled.add(n)
                self.active.add(n)
                (self.d / "sockets.target.wants").mkdir(exist_ok=True)
                link = self.d / "sockets.target.wants" / n
                link.exists() or link.symlink_to(self.d / n)
        elif verb == "disable":
            for n in who:
                self.enabled.discard(n)
                self.active.discard(n)
                with contextlib.suppress(FileNotFoundError):
                    (self.d / "sockets.target.wants" / n).unlink()
        elif verb == "stop":
            self.active -= set(who)
        elif verb == "is-active":
            return (0, "active") if who[0] in self.active else (3, "inactive")
        elif verb == "is-enabled":
            return (0, "enabled") if who[0] in self.enabled else (1, "disabled")
        return 0, ""


@pytest.fixture
def ctl(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    monkeypatch.setattr(front, "proxyd", lambda: "/usr/lib/systemd/systemd-socket-proxyd")
    monkeypatch.setattr(front, "here", lambda bind: True)
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    d = tmp_path / "user"
    d.mkdir()
    (d / "console-api.service").write_text("[Unit]\n")                  # 이 PC 의 남의 유닛
    return Ctl(d)


def place(ctl, bind=ME, port=None):
    return front.place(bind, port, unit_dir=str(ctl.d), systemctl=ctl)


def drop(ctl):
    return front.drop(unit_dir=str(ctl.d), systemctl=ctl)


def left(ctl):
    return sorted(os.path.relpath(os.path.join(r, f), ctl.d) for r, _d, fs in os.walk(ctl.d) for f in fs)


def test_the_units_bind_only_to_the_address_given(ctl, tmp_path):
    got = front.texts(ME)
    assert list(got) == NAMES == front.names()
    listens = [ln for t in got.values() for ln in t.splitlines() if ln.startswith("Listen")]
    assert listens == [f"ListenStream={ME}:8097", f"ListenStream={ME}:8100"]
    execs = [ln.split()[-1] for t in got.values() for ln in t.splitlines() if ln.startswith("ExecStart=")]
    assert execs == [str(tmp_path / "wd" / "run" / s) for s in ("console.sock", "preview.sock")]
    assert "ListenStream=[2001:db8::1]:9000" in front.texts("[2001:db8::1]", 9000)[NAMES[0]]


@pytest.mark.parametrize("bad", ["", None, "0.0.0.0", "::", "[::]", "0", "*", "127.0.0.1", "::1", "::ffff:0.0.0.0", "::ffff:192.0.2.1", "localhost", "tower", "224.0.0.1",
                                 "192.0.2.0/24", "fe80::1%eth0", "192.0.2.1\nListenStream=0.0.0.0:1"])
def test_any_other_address_is_refused_before_anything_is_written(ctl, bad):
    with pytest.raises(front.Failed):
        place(ctl, bad)
    assert left(ctl) == ["console-api.service"] and ctl.calls == []


@pytest.mark.parametrize("port", [0, 70000, True, "8097", 8100])
def test_a_wrong_port_is_refused(ctl, port):
    with pytest.raises(front.Failed, match="포트"):
        place(ctl, port=port)


def test_an_address_of_another_pc_is_said_not_installed(ctl, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setenv("WATCHDOG_HOME", str(ctl.d.parent / "wd"))
    monkeypatch.setattr(front, "proxyd", lambda: "/x")
    assert front.here(ME) is False                                      # 문서용 대역 — 어느 PC 에도 없다
    with pytest.raises(front.Failed, match=f"이 PC 에 {ME} 이 없다"):
        place(ctl)
    assert left(ctl) == ["console-api.service"] and ctl.calls == []


def test_without_the_program_it_says_so(ctl, monkeypatch):
    monkeypatch.setattr(front, "proxyd", lambda: "")
    with pytest.raises(front.Failed, match="systemd-socket-proxyd 가 없다"):
        place(ctl)


def test_place_twice_then_drop_leaves_nothing(ctl):
    assert place(ctl) and front.placed(str(ctl.d)) == (ME, 8097)
    socks = {NAMES[0], NAMES[2]}
    assert ctl.active == ctl.enabled == socks                           # 켜져 있어야 부팅 뒤에도 선다. 서비스는 첫 연결이 띄운다
    before = list(ctl.calls)
    assert place(ctl) == [] and not [c for c in ctl.calls[len(before):] if c[0] not in ("is-active", "is-enabled")]
    ctl.active.add(NAMES[1])                                            # 넘기는 중이다
    assert drop(ctl) == [f"걷었다 {n}" for n in NAMES]
    assert left(ctl) == ["console-api.service"] and ctl.active == ctl.enabled == set() and front.placed(str(ctl.d)) is None
    n = len(ctl.calls)
    assert drop(ctl) == [] and len(ctl.calls) == n
    assert {w for c in ctl.calls for w in c if "." in w} == set(NAMES)  # 이름을 정확히 적는다


def test_a_new_address_rebinds(ctl):
    place(ctl)
    place(ctl, "192.0.2.11", 9001)
    assert front.placed(str(ctl.d)) == ("192.0.2.11", 9001)
    verbs = [c[0] for c in ctl.calls]
    assert verbs.count("enable") == 2 and verbs.index("disable") < len(verbs) - 1 - verbs[::-1].index("enable")


def test_a_failed_place_is_taken_back(ctl):
    ctl.fail = ("enable",)
    with pytest.raises(front.Failed, match="Address already in use"):
        place(ctl)
    assert left(ctl) == ["console-api.service"]


def test_units_of_the_same_name_are_not_ours(ctl):
    (ctl.d / NAMES[1]).write_text("[Unit]\nDescription=사람이 둔 것\n")
    with pytest.raises(front.Failed, match="덮지 않는다"):
        place(ctl)
    assert drop(ctl) == [] and left(ctl) == ["console-api.service", NAMES[1]] and ctl.calls == []


def test_a_half_removed_front_is_finished(ctl):
    """파일은 지워졌고 켜 둔 링크만 남은 자리."""
    place(ctl)
    for n in NAMES:
        (ctl.d / n).unlink()
    drop(ctl)
    assert left(ctl) == ["console-api.service"]


def test_a_test_cannot_reach_the_real_systemd(monkeypatch, tmp_path):
    live = sorted(wdhome._live_homes())[0]
    for call in (lambda d: front.drop(unit_dir=d), lambda d: front.placed(d), lambda d: front.place(ME, unit_dir=d)):
        with pytest.raises(wdhome.LiveStateInTest):
            call(os.path.join(live, ".config", "systemd", "user"))
    with pytest.raises(wdhome.LiveStateInTest):
        front._systemctl(["daemon-reload"])
    monkeypatch.setenv("HOME", str(tmp_path))
    assert front.drop() == []


def test_bin_units_does_not_know_them(ctl):
    names = {n for _o, n, _p in units.templates()}
    assert names and not names & set(NAMES)
    place(ctl)
    assert not [n for _o, n in units.stale({}, unit_dir=str(ctl.d)) if n in NAMES]


# ── 진짜 proxyd ────────────────────────────────────────────────────────────

WRAP = "import os,sys\nos.dup2(int(sys.argv[1]),3)\nos.environ.update(LISTEN_FDS='1',LISTEN_PID=str(os.getpid()))\nos.execv(sys.argv[2],sys.argv[2:])"


@pytest.mark.skipif(not front.proxyd(), reason="systemd-socket-proxyd 가 없다")
def test_the_program_follows_the_link_and_closes_when_it_is_down(short_dir, monkeypatch):
    """유닛에 적은 명령 그대로를 systemd 없이 띄운다 — 다리가 바꿔 끼운 소켓을 연결마다 따라가고, 끊기면 매달지 않고 닫는다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(short_dir))
    run = short_dir / "run"
    run.mkdir()
    argv = next(ln for ln in front.texts(ME)[NAMES[1]].splitlines() if ln.startswith("ExecStart="))[len("ExecStart="):].split()
    assert argv[-1] == wdhome.path("run", "console.sock")

    @contextlib.contextmanager
    def far(nonce, word):
        s = socket.socket(socket.AF_UNIX)
        s.bind(str(run / f"console.{nonce}.sock"))
        s.listen()
        s.settimeout(0.1)
        stop = threading.Event()

        def serve():
            while not stop.is_set():
                with contextlib.suppress(TimeoutError):
                    c, _ = s.accept()
                    with c:
                        c.settimeout(5)
                        c.sendall(word + c.recv(10))
        t = threading.Thread(target=serve, daemon=True)
        t.start()
        os.symlink(f"console.{nonce}.sock", run / ".new")
        os.replace(run / ".new", run / "console.sock")
        try:
            yield
        finally:
            stop.set()
            t.join(5)
            s.close()
    lis = socket.socket()
    lis.bind(("127.0.0.1", 0))
    lis.listen()
    p = subprocess.Popen([sys.executable, "-c", WRAP, str(lis.fileno()), *argv], pass_fds=[lis.fileno()], stderr=subprocess.DEVNULL)

    def ask():
        t0 = time.monotonic()
        with socket.create_connection(lis.getsockname(), 5) as c:
            c.settimeout(5)
            with contextlib.suppress(ConnectionError):
                c.sendall(b"hi")
                got = c.recv(99)
                assert time.monotonic() - t0 < 4
                return got
        return b""
    try:
        assert ask() == b""                                             # 다리가 아직 없다
        with far("a1", b"A"):
            assert ask() == b"Ahi"
            with far("b2", b"B"):
                assert ask() == b"Bhi"
        assert ask() == b"" and p.poll() is None                        # 소켓 파일만 남았다 — 닫고, 넘기는 쪽은 산다
        with far("c3", b"C"):
            assert ask() == b"Chi"
    finally:
        p.kill()
        p.wait()
        lis.close()
        shutil.rmtree(run)
