"""DB 작업대 SSH 터널 묶음(이슈 #20190 Task 2) — 실제 ssh 는 띄우지 않는다."""
import itertools
import os
import subprocess
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import dbb_tunnel  # noqa: E402

TARGET = "esq@jump.example"

PROC_TCP = (
    "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
    "   0: 0100007F:9C41 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 1 1\n"
    "   1: 0100007F:9C42 0100007F:1538 01 00000000:00000000 00:00000000 00000000  1000        0 2 1\n")


class _FakeProc:
    """subprocess.Popen 대역. exits_after 번째 poll 뒤에 rc 로 죽은 척한다."""

    def __init__(self, exits_after=None, rc=255):
        self.rc = None
        self.polls = 0
        self.terminated = False
        self.killed = False
        self._exits_after = exits_after
        self._rc = rc

    def poll(self):
        self.polls += 1
        if self._exits_after is not None and self.polls > self._exits_after:
            self.rc = self._rc
        return self.rc

    def terminate(self):
        self.terminated = True
        self.rc = -15

    def kill(self):
        self.killed = True
        self.rc = -9

    def wait(self, timeout=None):
        return self.rc


def _tun(procs, calls, *, ready=lambda p: True, free=None, port_free=lambda p: True, stderr=b"", **kw):
    """procs: 차례로 돌려줄 _FakeProc 목록. free: free_port 가 돌려줄 포트 목록."""
    procs = iter(procs)
    ports = iter(free if free is not None else itertools.count(41000))
    text = stderr

    def popen(argv, stdin=None, stdout=None, stderr=None):
        calls.append(argv)
        if text:
            stderr.write(text)
            stderr.flush()
        return next(procs)

    kw.setdefault("sleep", lambda s: None)
    return dbb_tunnel.Tunnels(popen=popen, ready=ready, port_free=port_free,
                              free_port=lambda: next(ports), **kw)


def _local(argv):
    return int(argv[argv.index("-L") + 1].split(":")[1])


def test_argv_shape():
    argv = dbb_tunnel.tunnel_argv(41000, "127.0.0.1", 5433, TARGET)
    assert argv[:2] == ["ssh", "-N"] and argv[-1] == TARGET
    assert argv[argv.index("-L") + 1] == "127.0.0.1:41000:127.0.0.1:5433"
    opts = {argv[i + 1] for i, a in enumerate(argv) if a == "-o"}
    assert {"BatchMode=yes", "ConnectTimeout=5", "ExitOnForwardFailure=yes", "ControlPath=none",
            "ServerAliveInterval=15", "ServerAliveCountMax=3"} <= opts
    assert "-p" not in argv
    argv = dbb_tunnel.tunnel_argv(41000, "::1", 5433, "u@jump.example:2222")
    assert argv[argv.index("-p") + 1] == "2222" and argv[-1] == "u@jump.example"
    assert argv[argv.index("-L") + 1] == "127.0.0.1:41000:[::1]:5433"


def test_same_triple_shares_one_tunnel():
    proc, calls = _FakeProc(), []
    t = _tun([proc], calls)
    a = t.ensure(TARGET, "127.0.0.1", 5433)
    b = t.ensure(TARGET, "127.0.0.1", 5433)
    assert a == b and len(calls) == 1 and _local(calls[0]) == a
    assert not proc.terminated


def test_different_triple_gets_own_tunnel():
    p1, p2, calls = _FakeProc(), _FakeProc(), []
    t = _tun([p1, p2], calls)
    a = t.ensure(TARGET, "127.0.0.1", 5433)
    b = t.ensure(TARGET, "127.0.0.1", 5434)
    assert len(calls) == 2 and a != b
    assert calls[1][calls[1].index("-L") + 1] == f"127.0.0.1:{b}:127.0.0.1:5434"
    assert not p1.terminated and not p2.terminated


def test_port_fixed_across_close_all():
    p1, p2, calls = _FakeProc(), _FakeProc(), []
    t = _tun([p1, p2], calls)
    a = t.ensure(TARGET, "127.0.0.1", 5433)
    t.close_all()
    assert p1.terminated
    b = t.ensure(TARGET, "127.0.0.1", 5433)
    assert len(calls) == 2 and a == b and _local(calls[1]) == a


def test_dead_tunnel_reopens_on_same_port():
    p1, p2, calls = _FakeProc(), _FakeProc(), []
    t = _tun([p1, p2], calls)
    a = t.ensure(TARGET, "127.0.0.1", 5433)
    p1.rc = 1                                          # 죽었다
    b = t.ensure(TARGET, "127.0.0.1", 5433)
    assert len(calls) == 2 and a == b


def test_alive_but_not_listening_reopens():
    p1, p2, calls = _FakeProc(), _FakeProc(), []
    answers = iter([True, False, True])               # 처음 연 뒤 참, 다음 ensure 의 살아 있나 확인은 거짓, 다시 연 뒤 참
    t = _tun([p1, p2], calls, ready=lambda p: next(answers))
    a = t.ensure(TARGET, "127.0.0.1", 5433)
    b = t.ensure(TARGET, "127.0.0.1", 5433)
    assert a == b and p1.terminated and not p2.terminated and len(calls) == 2


def test_port_taken_gets_new_port():
    p1, p2, calls = _FakeProc(), _FakeProc(), []
    free_state = {"free": True}
    t = _tun([p1, p2], calls, free=[41000, 41001], port_free=lambda p: free_state["free"])
    a = t.ensure(TARGET, "127.0.0.1", 5433)
    assert a == 41000
    t.close_all()
    free_state["free"] = False                         # 남이 41000 을 차지했다
    b = t.ensure(TARGET, "127.0.0.1", 5433)
    assert b == 41001 and _local(calls[1]) == 41001


def test_new_port_avoids_ports_remembered_by_other_keys():
    p1, p2, calls = _FakeProc(), _FakeProc(), []
    t = _tun([p1, p2], calls, free=[41000, 41000, 41002])    # 둘째 열쇠에 같은 값이 한 번 더 온다
    a = t.ensure(TARGET, "127.0.0.1", 5433)
    b = t.ensure(TARGET, "127.0.0.1", 5434)
    assert (a, b) == (41000, 41002)


def test_early_exit_reports_rc_and_stderr():
    proc, calls = _FakeProc(exits_after=0, rc=255), []
    t = _tun([proc], calls, stderr=b"Permission denied (publickey).\n")
    with pytest.raises(dbb_tunnel.TunnelError) as ei:
        t.ensure(TARGET, "127.0.0.1", 5433)
    msg = str(ei.value)
    assert msg.startswith("SSH 터널이 안 열렸다(esq@jump.example): rc=255")
    assert "Permission denied" in msg and msg == msg.rstrip()


def test_stderr_tail_is_last_300_chars_and_omitted_when_empty():
    proc, calls = _FakeProc(exits_after=0), []
    t = _tun([proc], calls, stderr=b"x" * 1000 + b"END\n")
    with pytest.raises(dbb_tunnel.TunnelError) as ei:
        t.ensure(TARGET, "127.0.0.1", 5433)
    assert str(ei.value).endswith("x" * 297 + "END")
    proc, calls = _FakeProc(exits_after=0), []
    with pytest.raises(dbb_tunnel.TunnelError) as ei:
        _tun([proc], calls).ensure(TARGET, "127.0.0.1", 5433)
    assert str(ei.value) == "SSH 터널이 안 열렸다(esq@jump.example): rc=255"


def test_wait_timeout_closes_and_keeps_port():
    p1, p2, calls = _FakeProc(), _FakeProc(), []
    up = {"v": False}
    ticks = itertools.chain([0.0, 1.0, 6.0], itertools.repeat(0.0))
    t = _tun([p1, p2], calls, ready=lambda p: up["v"], clock=lambda: next(ticks), stderr=b"hang\n")
    with pytest.raises(dbb_tunnel.TunnelError) as ei:
        t.ensure(TARGET, "127.0.0.1", 5433)
    assert "5초 안에 열리지 않았다" in str(ei.value) and str(ei.value).endswith("hang")
    assert p1.terminated
    first = _local(calls[0])
    up["v"] = True
    assert t.ensure(TARGET, "127.0.0.1", 5433) == first == _local(calls[1])


def test_stderr_is_a_file_not_a_pipe():
    seen = {}

    def popen(argv, stdin=None, stdout=None, stderr=None):
        seen.update(stdin=stdin, stdout=stdout, stderr=stderr)
        return _FakeProc()
    t = dbb_tunnel.Tunnels(popen=popen, ready=lambda p: True, port_free=lambda p: True,
                           free_port=lambda: 41000, sleep=lambda s: None)
    t.ensure(TARGET, "127.0.0.1", 5433)
    assert seen["stdin"] == seen["stdout"] == subprocess.DEVNULL
    assert hasattr(seen["stderr"], "fileno") and seen["stderr"] not in (subprocess.PIPE, subprocess.DEVNULL)


def test_popen_is_looked_up_at_call_time(monkeypatch):
    t = dbb_tunnel.Tunnels(ready=lambda p: True, port_free=lambda p: True,
                           free_port=lambda: 41000, sleep=lambda s: None)
    calls = []

    def recorder(argv, **kw):
        calls.append(argv)
        return _FakeProc()
    monkeypatch.setattr(subprocess, "Popen", recorder)
    assert t.ensure(TARGET, "127.0.0.1", 5433) == 41000
    assert len(calls) == 1 and calls[0][0] == "ssh"


def test_kill_when_terminate_does_not_end_it():
    class Stubborn(_FakeProc):
        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            if not self.killed:
                raise subprocess.TimeoutExpired("ssh", timeout)
            return self.rc
    proc, calls = Stubborn(), []
    t = _tun([proc], calls)
    t.ensure(TARGET, "127.0.0.1", 5433)
    t.close_all()
    assert proc.terminated and proc.killed


def test_free_port_and_port_free_helpers():
    p = dbb_tunnel._free_port()
    assert 0 < p < 65536 and dbb_tunnel._port_free(p)


@pytest.mark.skipif(sys.byteorder != "little", reason="/proc/net/tcp 주소 표기가 호스트 바이트 순서다")
def test_listening_counts_listen_rows_only(tmp_path):
    f = tmp_path / "tcp"
    f.write_text(PROC_TCP)
    assert dbb_tunnel.listening(0x9C41, str(f)) is True
    assert dbb_tunnel.listening(0x9C42, str(f)) is False            # ESTABLISHED(01)
    assert dbb_tunnel.listening(0x9C43, str(f)) is False
    assert dbb_tunnel.listening(0x9C41, str(tmp_path / "없음")) is False
