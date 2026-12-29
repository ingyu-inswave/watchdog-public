"""설치할 때 함께 넣는 최대 속도(이슈 #20768, `bin/install` 8-1 과 `bin/uninstall`).

하네스는 `test_install.py` 의 것이다. `sudo`·`tc` 는 PATH 앞의 가짜라 진짜 관리자 명령은 돌지 않고, 관리자 유닛을 찾는 자리는
`WD_NETMAX_ROOT` 아래다. 「터미널에서 처음 설치」는 표준 입력을 가짜 터미널(pty)로 준다.
"""
import os
import sqlite3

import pytest
from test_install import (BASIC, FAKE_SYSTEMCTL_LIVE, HERE, World, _snapshot, stub)  # noqa: F401

UNINSTALL = os.path.join(HERE, "bin", "uninstall")
ASK = "이 PC 의 최대 속도를 정할까요?"
ARRIVED = "y\n"                                   # 8 확인의 도착 질문에 하는 답 — 그다음 줄이 최대 속도의 답이다


def _world(tmp_path, stub, sudo_ok=True, systemd=True):
    w = World(tmp_path, stub, **({"systemctl": FAKE_SYSTEMCTL_LIVE} if systemd else {}))
    if sudo_ok:
        (w.state / "sudo.ok").write_text("", encoding="utf-8")
    return w


def _args(w, *extra):
    return ("--name", "시험", "--webhook-file", str(w.hook_file), *extra)


def _install(w, *extra, stdin=ARRIVED, tty=False):
    r = w.run(*_args(w, *extra), stdin=stdin, env=w.env(WATCHDOG_OPS=w.stub), tty=tty)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def _pc_rows(w):
    c = sqlite3.connect(w.home / ".watchdog" / "tracker.db")
    try:
        return c.execute("SELECT ssh, net_max_mbps FROM pc").fetchall()
    finally:
        c.close()


def _sudo_line(w, quiet=True):
    return f"{'-n ' if quiet else ''}python3 {w.dst}/pcagent.py net-max-install"


def _later(w):
    return f"sudo python3 {w.dst}/pcagent.py net-max-install"


@pytest.mark.parametrize("value", ["-1", "1.5", "100001", "abc", "", "1 2", "0x10", "9999999999999999999999"])
def test_bad_value_is_refused_before_writing(tmp_path, stub, value):
    w = _world(tmp_path, stub)
    r = w.run(*BASIC, "--webhook-file", str(w.hook_file), "--net-max", value)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "--net-max 는 0~100000 의 정수" in r.stderr and r.stdout == ""
    assert _snapshot(w.home, skip=None) == {} and w.log("sudo.log") == []


def test_flag_without_value_is_refused(tmp_path, stub):
    w = _world(tmp_path, stub)
    r = w.run(*BASIC, "--net-max")
    assert r.returncode == 2 and "[--net-max <Mbps>]" in r.stderr
    assert _snapshot(w.home, skip=None) == {}


def test_installs_unit_with_quiet_sudo_and_writes_value(tmp_path, stub):
    w = _world(tmp_path, stub)
    r = _install(w, "--net-max", "50")
    assert w.log("sudo.log") == [_sudo_line(w)]          # 터미널이 아니면 암호를 묻지 않는다
    assert (w.dst / "pcagent.py").exists()
    assert "8-1 최대 속도" in r.stdout and "관리자 유닛(watchdog-netmax)을 깔았다" in r.stdout
    assert "최대 속도를 50 Mbps 로 적었다" in r.stdout and ASK not in r.stdout + r.stderr
    assert _pc_rows(w) == [("local", 50)]
    assert r.stdout.index("8-1 최대 속도") < r.stdout.index("9 기록")
    _install(w, "--net-max", "20")                       # 다시 — 같은 행의 값만 바뀐다
    assert _pc_rows(w) == [("local", 20)]


@pytest.mark.parametrize("missing", [False, True])
def test_failing_sudo_warns_and_goes_on(tmp_path, stub, missing):
    w = _world(tmp_path, stub, sudo_ok=False)
    if missing:                                          # 실행 파일이 아예 안 도는 sudo(127)
        (w.root / "fakebin" / "sudo").write_text("#!/nonexistent\n", encoding="utf-8")
    r = _install(w, "--net-max", "50")
    assert "경고: 관리자 유닛(watchdog-netmax)을 못 깔았다" in r.stderr
    assert f"나중에 이 PC 에서 친다: {_later(w)}" in r.stderr
    assert "설치 끝" in r.stdout and (w.home / ".watchdog" / "install.json").exists()
    assert _pc_rows(w) == [("local", 50)]                # 값은 적는다 — 안 걸렸다는 것은 카드가 말한다


def test_zero_installs_unit_only(tmp_path, stub):
    w = _world(tmp_path, stub)
    r = _install(w, "--net-max", "0")
    assert w.log("sudo.log") == [_sudo_line(w)] and "값은 적지 않았다(0)" in r.stdout
    assert _pc_rows(w) == []


def test_without_systemd_writes_value_only(tmp_path, stub):
    w = _world(tmp_path, stub, systemd=False)
    r = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file), "--net-max", "50")
    assert w.log("sudo.log") == []
    assert "관리자 유닛은 건너뛴다(--no-systemd)" in r.stdout and _later(w) in r.stdout
    assert _pc_rows(w) == [("local", 50)]


def test_dry_run_only_says(tmp_path, stub):
    w = _world(tmp_path, stub)
    r = w.run_ok("--dry-run", "--yes", "--webhook-file", str(w.hook_file), "--net-max", "50")
    assert f"(dry-run) sudo python3 {w.home}" in r.stdout and "net-max-install" in r.stdout
    assert "(dry-run) 이 PC 의 등록 행에 최대 속도 50 Mbps 를 적는다" in r.stdout
    assert _snapshot(w.home, skip=None) == {} and w.log("sudo.log") == []
    r = w.run_ok("--dry-run", "--yes", "--webhook-file", str(w.hook_file), tty=True)
    assert "최대 속도" not in r.stdout + r.stderr          # 깃발이 없으면 아무 말도 없다


@pytest.mark.parametrize("answer, want", [("50\n", 50), ("\n", None), ("빠르게\n", None), ("100001\n", None), ("0\n", 0)])
def test_first_install_at_a_terminal_asks_once(tmp_path, stub, answer, want):
    w = _world(tmp_path, stub)
    r = _install(w, stdin=ARRIVED + answer, tty=True)
    assert r.stderr.count(ASK) == 1
    if want is None:
        assert w.log("sudo.log") == [] and "8-1 최대 속도" not in r.stdout
        assert ("최대 속도는 정하지 않았다" in r.stdout) == (answer != "\n")
    else:
        assert w.log("sudo.log") == [_sudo_line(w, quiet=False)]   # 터미널이면 sudo 가 암호를 물을 수 있다
    assert _pc_rows(w) == ([("local", want)] if want else [])
    n = len(w.log("sudo.log"))
    r = _install(w, stdin=ARRIVED + "70\n", tty=True)              # 두 번째 설치는 묻지 않는다
    assert ASK not in r.stderr and len(w.log("sudo.log")) == n


@pytest.mark.parametrize("extra", [("--yes",), ("--no-systemd",)])
def test_terminal_is_not_asked_with_these_flags(tmp_path, stub, extra):
    w = _world(tmp_path, stub)
    r = _install(w, *extra, stdin=ARRIVED + "50\n", tty=True)
    assert ASK not in r.stderr and w.log("sudo.log") == [] and "최대 속도" not in r.stdout


def test_piped_input_is_not_asked(tmp_path, stub):
    w = _world(tmp_path, stub)
    r = _install(w, stdin=ARRIVED + "50\n")
    assert ASK not in r.stderr and w.log("sudo.log") == [] and "최대 속도" not in r.stdout


def _put_unit(w, ver):
    """깔린 관리자 유닛을 흉내 낸다 — `ver` 는 /usr/local/sbin 사본의 NET_MAX_VER."""
    for rel, text in (("etc/systemd/system/watchdog-netmax.service", "[Service]\n"),
                      ("usr/local/sbin/watchdog-netmax", f"NET_MAX_VER = {ver}   # 시험\n")):
        p = w.netroot / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def test_update_says_when_the_installed_unit_is_old(tmp_path, stub):
    w = _world(tmp_path, stub, systemd=False)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    stale = "판이 새 것과 다르다"
    r = w.run_ok("--update", tty=True, stdin="50\n")
    assert ASK not in r.stderr and stale not in r.stdout          # 유닛이 없으면 말하지 않는다
    _put_unit(w, 0)
    r = w.run_ok("--update")
    assert stale in r.stdout and _later(w) in r.stdout and "깔린 0" in r.stdout
    line = next(s for s in (w.dst / "pcagent.py").read_text(encoding="utf-8").splitlines() if s.startswith("NET_MAX_VER"))
    _put_unit(w, int(line.split("=")[1].split("#")[0]))
    r = w.run_ok("--update")
    assert stale not in r.stdout and w.log("sudo.log") == []


def test_uninstall_says_how_to_remove_the_unit(tmp_path, stub):
    w = _world(tmp_path, stub, systemd=False)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    args = ("--no-systemd", "--yes", "--no-claude-plugin")
    cmd = "sudo python3 /usr/local/sbin/watchdog-netmax net-max-remove"
    r = w.run_ok("--dry-run", *args, install=UNINSTALL)
    assert "watchdog-netmax" not in r.stdout
    _put_unit(w, 1)
    for extra in (("--dry-run",), ()):
        r = w.run_ok(*extra, *args, install=UNINSTALL)
        assert cmd in r.stdout and "다른 관제소" in r.stdout
    assert w.log("sudo.log") == []                                 # 스스로 sudo 를 부르지 않는다
