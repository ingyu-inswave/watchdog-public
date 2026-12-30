"""이름이 안 풀리면 마지막으로 닿은 주소로(`pcaddr`·`bin/pc-ssh`, 이슈 #20797).

앞은 `ssh -G` 의 답과 이름 풀이를 지어내 규칙을 재고, 뒤는 진짜 `ssh` 와 이 PC 에 띄운 `sshd` 로 호스트 키 대조를 잰다."""
import json
import os
import shutil
import socket
import subprocess
import sys
import time

import pytest

import config
import pcaddr
import pcs

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SSHD = shutil.which("sshd") or "/usr/sbin/sshd"
T = 1_798_000_000
A, B = "192.0.2.7", "192.0.2.8"
ARGV = ["-i", "/k", "-o", "BatchMode=yes", "-n", "-T", "user@box", "stat"]


@pytest.fixture
def net(monkeypatch):
    """지어낸 ssh 설정과 이름 — `net.conf`, `net.names`(이름 → 주소들), `net.asked`(물은 이름과 기다릴 초)."""
    class Net:
        conf = {"hostname": "box.local", "port": "22", "hostkeyalias": "box"}
        names, asked = {"box.local": [A]}, []
    n = Net()
    n.conf, n.names, n.asked = dict(Net.conf), dict(Net.names), []
    monkeypatch.setattr(pcaddr, "_conf", lambda ssh, argv: n.conf)
    monkeypatch.setattr(pcaddr, "resolve", lambda host, family=0, wait=None: n.asked.append((host, wait)) or n.names.get(host, []))
    return n


def book():
    with open(pcaddr.path(), encoding="utf-8") as f:
        return json.load(f)["box"]


def to(addr, alias="box"):
    return ["-o", f"HostName={addr}", "-o", f"HostKeyAlias={alias}", "-o", "StrictHostKeyChecking=yes"]


def reached(net, addr=A, now=T):
    """이름으로 한 번 닿았다."""
    net.names["box.local"] = [addr]
    assert pcaddr.plan(ARGV, now=now) == []
    pcaddr.met("user@box", [addr], now=now)


def test_a_name_that_resolves_is_left_to_ssh(net):
    assert pcaddr.plan(ARGV, now=T) == [] and pcaddr.look("user@box", T) is None
    assert "addr" not in book()                             # 닿기 전에는 적지 않는다


def test_a_lost_name_goes_to_the_last_address(net):
    reached(net)
    net.names.clear()
    assert pcaddr.plan(ARGV, now=T + 30) == to(A)
    assert pcaddr.look("other@box", T + 30) == {"host": "box.local", "addr": A, "at": T, "since": T + 30, "other": False}
    assert net.asked[-1] == ("box.local", pcaddr.RESOLVE_S)


def test_a_lost_name_is_not_asked_every_time_and_a_new_address_wins(net):
    reached(net)
    net.names.clear()
    pcaddr.plan(ARGV, now=T)
    n = len(net.asked)
    assert pcaddr.plan(ARGV, now=T + pcaddr.AGAIN_S - 1) == to(A) and len(net.asked) == n
    assert pcaddr.plan(ARGV, now=T + pcaddr.AGAIN_S) == to(A) and len(net.asked) == n + 1
    net.names["box.local"] = [B]                            # 이름이 바뀐 주소로 풀린다
    assert pcaddr.plan(ARGV, now=T + 3 * pcaddr.AGAIN_S) == [] and pcaddr.look("box") is None
    pcaddr.met("user@box", [B], now=T + 200)
    net.names.clear()
    assert pcaddr.plan(ARGV, now=T + 201) == to(B)


def test_no_name_and_no_address_is_said_once(net):
    net.names.clear()
    with pytest.raises(pcaddr.NoName, match="box.local"):
        pcaddr.plan(ARGV, now=T)
    assert pcaddr.look("box", T)["addr"] == "" and net.asked == [("box.local", None)]
    assert pcaddr.plan(ARGV, now=T + 1) == []               # 되묻기는 `ssh` 가 한다


def test_only_an_address_the_pc_calls_its_own_is_kept(net):
    net.names["box.local"] = [A, B]
    pcaddr.plan(ARGV, now=T)
    pcaddr.met("user@box", ["203.0.113.5"], now=T)
    assert "addr" not in book()
    pcaddr.met("user@box", [B, "203.0.113.5"], now=T)
    assert book()["addr"] == B
    pcaddr.met("user@box", None, now=T)                     # 옛 프로그램이나 어긋난 답


def test_another_machine_there_rests_that_address(net):
    reached(net)
    assert not pcaddr.mark_other("user@box", T)             # 이름으로 갔다 — 사람이 볼 일이다
    net.names.clear()
    pcaddr.plan(ARGV, now=T)
    assert pcaddr.mark_other("user@box", T) and pcaddr.look("box", T)["other"]
    assert pcaddr.plan(ARGV, now=T + 1) == []
    assert pcaddr.plan(ARGV, now=T + pcaddr.OTHER_S) == to(A)


def test_two_calls_that_left_together_both_learn_it_was_another_machine(net):
    reached(net)
    net.names.clear()
    pcaddr.plan(ARGV, now=T)
    assert pcaddr.mark_other("box", T) and pcaddr.mark_other("box", T + 5)
    assert not pcaddr.mark_other("box", T + pcaddr.SAME_S)  # 그 주소를 쉬는 동안이다 — `ssh` 가 이름으로 간 것이다


def test_a_name_back_during_the_rest_does_not_revive_the_other_machine(net):
    """PC 가 A 에서 B 로 옮겼고 A 에는 다른 기기가 있다. 쉬는 사이 `ssh` 가 이름을 풀어 B 로 닿았다."""
    reached(net)
    net.names.clear()
    pcaddr.plan(ARGV, now=T)
    pcaddr.mark_other("box", T)
    assert pcaddr.plan(ARGV, now=T + 5) == []
    net.names["box.local"] = [B]
    pcaddr.met("box", [B], now=T + 6)
    assert book()["addr"] == A and book()["other"] == T
    assert pcaddr.plan(ARGV, now=T + 7) == []               # 바로 다시 묻는다
    pcaddr.met("box", [B], now=T + 7)
    assert pcaddr.look("box", T + 7) is None and book()["addr"] == B


def test_the_first_resolved_address_is_the_one_ssh_used(net):
    net.names["box.local"] = [B, A]
    pcaddr.plan(ARGV, now=T)
    pcaddr.met("box", [A, B], now=T)
    assert book()["addr"] == B


def test_an_address_in_ssh_config_is_kept_for_when_a_name_comes_back(net):
    """`HostName` 을 주소로 적어 둔 동안 닿았으면, 이름으로 되돌린 뒤 그 이름이 아직 안 풀려도 갈 주소를 안다."""
    net.conf["hostname"] = A
    assert pcaddr.plan(ARGV, now=T) == [] and net.asked == []
    pcaddr.met("user@box", [A], now=T)
    net.conf["hostname"] = "box.local"
    net.names.clear()
    assert pcaddr.plan(ARGV, now=T + 5) == to(A)


@pytest.mark.parametrize("conf,alias", [({"hostkeyalias": "", "port": "22"}, "box.local"), ({"hostkeyalias": "", "port": "2200"}, "[box.local]:2200")])
def test_without_an_alias_the_key_is_looked_up_under_the_old_name(net, conf, alias):
    reached(net)
    net.conf.update(conf)
    net.names.clear()
    assert pcaddr.plan(ARGV, now=T) == to(A, alias)


@pytest.mark.parametrize("over", [{"proxycommand": "ssh -W %h:%p hop"}, {"proxyjump": "hop"}, {"hostname": ""}])
def test_a_hop_resolves_the_name_itself(net, over):
    reached(net)
    net.names.clear()
    net.conf.update(over)
    assert pcaddr.plan(ARGV, now=T) == []


@pytest.mark.parametrize("argv,want", [
    (ARGV, "user@box"), (["-p", "22", "box", "-x"], "box"), (["-T", "-oBatchMode=yes", "--", "box", "stat"], "box"), (["-W", "[h]:22", "--", "u@box"], "u@box"),
    (["-nTi", "/k", "box"], "box"), (["-G", "box"], ""), (["-V"], ""), ([], ""), (["-o", "BatchMode=yes"], "")])
def test_the_target_is_found_in_ssh_arguments(argv, want):
    assert pcaddr.dest(argv) == want


def test_a_broken_book_is_an_empty_book(net):
    for text in ("{", "[]", '{"box": 3}', '{"box": {"addr": "-oProxyCommand=x", "miss": "a", "host": 4}}'):
        with open(pcaddr.path(), "w") as f:
            f.write(text)
        assert pcaddr.plan(ARGV, now=T) == [] and pcaddr.look("box") is None
    with open(pcaddr.path(), "w") as f:
        json.dump({"box": {"addr": "-oProxyCommand=x", "miss": 1, "host": "box.local", "asked": T}}, f)
    assert pcaddr.plan(ARGV, now=T) == []


def test_the_default_ssh_of_the_console_is_the_wrapper():
    out = subprocess.run([sys.executable, "-c", "import config; print(config.PC_SSH_BIN)"], cwd=WD, stdout=subprocess.PIPE, text=True, check=True,
                         env={k: v for k, v in os.environ.items() if k != "WATCHDOG_PC_SSH"}).stdout.strip()
    assert out == os.path.join(WD, "bin", "pc-ssh") and os.access(out, os.X_OK)


# ── 진짜 ssh ──

class Box:
    """이 PC 에 띄운 `sshd` 하나와 그 PC 로 가는 ssh 설정. 답은 `stat` 꼴의 JSON 한 줄이다."""

    def __init__(self, d, monkeypatch):
        self.d, self.procs = str(d), []
        for k in ("host", "other", "id"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", f"{d}/{k}"], check=True, stdin=subprocess.DEVNULL)
        with open(f"{d}/id.pub") as pub, open(f"{d}/keys", "w") as f:
            f.write("""command="echo '{\\"ok\\": true, \\"addrs\\": [\\"127.0.0.1\\"]}'",restrict """ + pub.read())
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        with open(f"{d}/host.pub") as pub, open(f"{d}/known", "w") as f:
            f.write("box " + pub.read())
        os.makedirs(f"{d}/bin")
        with open(f"{d}/bin/ssh", "w") as f:
            f.write(f'#!/bin/sh\nexec {shutil.which("ssh")} -F {d}/config "$@"\n')
        os.chmod(f"{d}/bin/ssh", 0o755)
        monkeypatch.setenv("PATH", f"{d}/bin:{os.environ['PATH']}")
        monkeypatch.setattr(config, "PC_SSH_BIN", os.path.join(WD, "bin", "pc-ssh"))
        monkeypatch.setattr(config, "PC_SSH_KEY", f"{d}/id")

    def name(self, host):
        with open(f"{self.d}/config", "w") as f:            # `accept-new` 는 사람의 설정이다 — 마지막 주소로 갈 때는 안 듣는다
            f.write(f"Host box\n  HostName {host}\n  Port {self.port}\n  HostKeyAlias box\n  StrictHostKeyChecking accept-new\n  UserKnownHostsFile {self.d}/known\n")

    def serve(self, key):
        self.stop()
        opts = {"ListenAddress": f"127.0.0.1:{self.port}", "HostKey": f"{self.d}/{key}", "PidFile": "none", "UsePAM": "no", "StrictModes": "no",
                "AuthorizedKeysFile": f"{self.d}/keys", "PasswordAuthentication": "no"}
        self.procs.append(subprocess.Popen([SSHD, "-D", "-e", "-f", "/dev/null", *(x for k, v in opts.items() for x in ("-o", f"{k}={v}"))],
                                           stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        until = time.monotonic() + 10
        while time.monotonic() < until:
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", self.port)) == 0:
                    return
            time.sleep(0.05)
        raise AssertionError("sshd 가 안 떴다")

    def stop(self):
        while self.procs:
            p = self.procs.pop()
            p.terminate()
            p.wait(10)


@pytest.fixture
def box(tmp_path, monkeypatch):
    if not os.access(SSHD, os.X_OK):
        pytest.skip("sshd 가 없다")
    b = Box(tmp_path, monkeypatch)
    yield b
    b.stop()


def test_real_ssh_reaches_the_pc_whose_name_is_lost(box):
    box.serve("host")
    box.name("nowhere.invalid")
    got = pcs.call("box", ["stat"])
    assert got.kind == "resolve" and "nowhere.invalid" in got.err           # 한 번도 안 닿았다 — 갈 주소가 없다
    box.name("127.0.0.1")
    assert pcs.call("box", ["stat"]).kind == "ok"
    box.name("nowhere.invalid")
    assert pcs.call("box", ["stat"]).kind == "ok"
    way = pcaddr.look("box")
    assert (way["host"], way["addr"], way["other"]) == ("nowhere.invalid", "127.0.0.1", False)
    rc, out, _err = pcs.call_raw("box", ["log"], input=b"")
    assert rc == 0 and b'"ok": true' in out
    git = subprocess.run(["git", "ls-remote", "box:x"], env={**os.environ, "GIT_SSH_COMMAND": f"{config.PC_SSH_BIN} -i {config.PC_SSH_KEY}"},
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    assert "Could not resolve" not in git.stderr and "protocol error" in git.stderr      # 강제 명령의 JSON 이 왔다 — 닿았다


def test_real_ssh_refuses_another_machine_on_the_last_address(box):
    box.serve("host")
    box.name("127.0.0.1")
    assert pcs.call("box", ["stat"]).kind == "ok"
    box.serve("other")                                      # 그 주소를 다른 기기가 받았다
    box.name("nowhere.invalid")
    assert pcs.call("box", ["stat"]).kind == "resolve" and pcaddr.look("box")["other"]
    with open(f"{box.d}/known") as f:
        assert len(f.read().splitlines()) == 1              # 그 기기의 키를 받아 적지 않았다


def test_real_ssh_does_not_take_an_unknown_key_on_the_last_address(box):
    """known_hosts 에 그 이름이 없으면 `accept-new` 여도 마지막 주소의 키를 받아 적지 않는다."""
    box.serve("host")
    box.name("127.0.0.1")
    assert pcs.call("box", ["stat"]).kind == "ok"
    open(f"{box.d}/known", "w").close()
    box.name("nowhere.invalid")
    assert pcs.call("box", ["stat"]).kind == "resolve"
    with open(f"{box.d}/known") as f:
        assert f.read() == ""


def test_the_wrapper_is_still_ssh_when_the_book_cannot_be_written(box, monkeypatch):
    box.serve("host")
    box.name("127.0.0.1")
    monkeypatch.setenv("WATCHDOG_PC_ADDR", f"{box.d}/no/such/book.json")
    assert pcs.call("box", ["stat"]).kind == "ok"
    p = subprocess.run([config.PC_SSH_BIN, "-G", "box"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
    assert p.returncode == 0 and "hostkeyalias box" in p.stdout
