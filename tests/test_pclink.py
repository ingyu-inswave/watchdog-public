"""다리(이슈 #20676 판 2) — 끊기면 다시 잇나, 거절과 끊김을 가르나, 끝날 때 아무것도 안 남기나. 그리고 유닛을 띄우고 걷는 `ensure`.

유닛은 가짜 `systemctl`·`systemd-run` 으로만 잰다. ssh 도 가짜이고(`link_fake`) 마지막 시험 하나만 진짜 `ssh localhost` 를 쓴다."""
import json
import os
import re
import runpy
import shlex
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

import pytest

import dbdoor
import owner
import pcagent
import pclink
import pcs
import sitecfg
import tracker
import wdhome
from link_fake import WD, Far, ask, wait

HEAD = """
import sys
sys.path.insert(0, {wd!r})
import pclink
for k, v in {const!r}.items():
    assert hasattr(pclink, k)
    setattr(pclink, k, v)
sys.exit(pclink.main({argv!r}))
"""
FAST = {"PULSE_SEC": 0.2, "QUIET_SEC": 5, "RETRY_MIN_SEC": 0.05, "RETRY_MAX_SEC": 0.2}


@pytest.fixture
def far():
    f = Far()
    yield f
    f.close()


class Bridge:
    def __init__(self, far, *, loopback=True, const=None, name="t", **env):
        self.far, self.name = far, name
        argv = ["run", "--name", name, "--target", "box"] + (["--loopback"] if loopback else ["--key", "/k", "--ssh-config", "/c"])
        if not loopback:
            env["FAKE_FAR"] = far.far
        self.p = far.spawn([sys.executable, "-c", HEAD.format(wd=WD, const=dict(FAST, **(const or {})), argv=argv)], env=far.env(**env))

    def row(self):
        try:
            with open(os.path.join(self.far.home, "run", f"link-{self.name}.json"), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return {"state": "", "why": ""}

    def until(self, state, why=""):
        return wait(lambda: (r := self.row())["state"] == state and why in r["why"] and r)


def test_numbers_match_the_other_side():
    assert (pclink.PULSE_SEC, pclink.QUIET_SEC) == (pcagent.LINK_PULSE_S, pcagent.LINK_QUIET_S)
    pairs = lambda a: {a[i + 1] for i, x in enumerate(a) if x == "-o"}      # noqa: E731
    want = {x for x in pairs(pcs.SSH_OPTS) if not x.startswith(("IdentitiesOnly", "ServerAlive"))}
    assert want <= pairs(pclink.SSH_OPTS)


def test_links_answers_and_ends_clean(far):
    far.door()
    b = Bridge(far)
    row = b.until(pclink.LINKED)
    assert row["pid"] == b.p.pid and row["target"] == "box" and row["gen"] == 0 and row["since"]
    assert ask(far.home) == b"PING"
    [argv] = far.calls()
    assert argv[-3:-1] == ["--", "box"] and "ExitOnForwardFailure=yes" in argv and "ControlPath=none" in argv
    assert re.search(r"/run/db\.[0-9a-f]{8}\.sock:.*/run/door\.sock$", argv[argv.index("-R") + 1])
    assert shlex.split(argv[-1])[:2] == ["env", f"WATCHDOG_HOME={far.home}"] and argv[-1].endswith(" loopback")
    b.p.terminate()
    assert b.p.wait(10) == 0
    assert b.row()["state"] == pclink.OFF
    wait(lambda: not far.living())
    assert not [f for f in os.listdir(os.path.join(far.home, "run")) if f.startswith("db.")]


def test_a_worker_gets_only_the_verb(far):
    far.owner(far.home, True, 7)
    far.owner(far.far, False, 7)
    far.door()
    os.mkdir(os.path.join(far.far, "run"), 0o700)
    b = Bridge(far, loopback=False)
    b.until(pclink.LINKED)
    assert ask(far.far) == b"PING"
    [argv] = far.calls()
    assert re.fullmatch(r"link 7 [0-9a-f]{8}", argv[-1])
    assert argv[argv.index("-i") + 1] == "/k" and "IdentitiesOnly=yes" in argv and argv[argv.index("-F") + 1] == "/c"


def test_first_link_makes_the_folder_on_the_worker(far):
    """작업자에 `run/` 이 없으면 소켓을 못 묶는다. 소켓 없이 한 번 불러 만들게 한다."""
    far.owner(far.home, True, 1)
    far.owner(far.far, False, 1)
    far.door()
    Bridge(far, loopback=False).until(pclink.LINKED)
    assert ask(far.far) == b"PING"
    assert ["-R" in c for c in far.calls()] == [True, False, True]


def test_the_door_may_come_later(far):
    b = Bridge(far)
    b.until(pclink.LINKED)
    assert ask(far.home) == b""
    far.door()
    assert ask(far.home) == b"PING"


def test_refused_connection_is_retried(far):
    with open(far.mode, "w", encoding="utf-8") as f:
        f.write("refused")
    b = Bridge(far)
    b.until(pclink.CUT, "Connection refused")
    wait(lambda: len(far.calls()) >= 3)
    os.unlink(far.mode)
    b.until(pclink.LINKED)


def test_old_number_is_a_refusal_not_a_cut(far):
    far.owner(far.home, True, 3)
    far.owner(far.far, False, 5)
    os.mkdir(os.path.join(far.far, "run"), 0o700)
    b = Bridge(far, loopback=False)
    row = b.until(pclink.REFUSED)
    assert "5" in row["why"] and "3" in row["why"] and "옛 관제소" in row["why"]
    time.sleep(1)                                       # 끊김이면 이 사이에 다섯 번 넘게 두드린다
    assert len(far.calls()) == 1 and not [f for f in os.listdir(os.path.join(far.far, "run")) if f.endswith(".sock")]
    b.p.terminate()                                     # 드물게 두드리며 자는 동안에도 곧바로 끝난다
    assert b.p.wait(5) == 0


def test_a_refusal_heals(far):
    far.owner(far.home, True, 3)
    os.mkdir(os.path.join(far.far, "run"), 0o700)
    b = Bridge(far, loopback=False, const={"REFUSED_SEC": 0.1})
    b.until(pclink.REFUSED, "owner.json 이 없다")
    far.owner(far.far, False, 3)
    b.until(pclink.LINKED)


def test_a_silent_agent_is_cut_and_linked_again(far):
    """프로세스는 살았는데 안 도는 짝 — ssh 의 keepalive 로는 안 보인다."""
    far.door()
    b = Bridge(far)
    b.until(pclink.LINKED)
    [pid] = far.agents()
    os.kill(pid, signal.SIGSTOP)
    b.until(pclink.CUT, "답이 없다")
    b.until(pclink.LINKED)
    assert ask(far.home) == b"PING" and len(far.agents()) == 2
    os.kill(pid, signal.SIGCONT)                        # 깨어난 옛 짝이 새 링크를 걷지 않는다
    wait(lambda: not os.path.exists(f"/proc/{pid}"))
    assert ask(far.home) == b"PING"


def test_a_dropped_ssh_is_linked_again_under_a_new_name(far):
    far.door()
    b = Bridge(far)
    b.until(pclink.LINKED)
    here = os.path.join(far.home, "run", "db.sock")
    first = os.readlink(here)
    [sshd] = [p for p in far.living() if (pcagent._who(p) or [""])[0] == "sshd-session"]
    os.kill(sshd, signal.SIGKILL)
    wait(lambda: len(far.agents()) == 2 and os.path.lexists(here) and os.readlink(here) != first)
    b.until(pclink.LINKED)
    assert ask(far.home) == b"PING"


def test_a_frozen_bridge_frees_the_worker(far):
    """다리가 멎으면 작업자가 스스로 안다. 깨어나면 다시 잇는다."""
    far.door()
    b = Bridge(far)
    b.until(pclink.LINKED)
    os.kill(b.p.pid, signal.SIGSTOP)
    wait(lambda: not os.path.lexists(os.path.join(far.home, "run", "db.sock")))
    os.kill(b.p.pid, signal.SIGCONT)
    wait(lambda: ask(far.home) == b"PING")


def test_the_same_name_runs_once(far):
    a = Bridge(far)
    a.until(pclink.LINKED)
    b = Bridge(far)
    time.sleep(0.7)
    assert len(far.agents()) == 1 and b.p.poll() is None
    b.p.terminate()
    assert b.p.wait(5) == 0 and a.row()["state"] == pclink.LINKED       # 기다리던 것이 산 다리의 지금을 안 덮는다
    c = Bridge(far)
    a.p.terminate()
    a.p.wait(5)
    wait(lambda: a.row()["state"] == pclink.LINKED and a.row()["pid"] == c.p.pid)


@pytest.mark.parametrize("pulse", [0.2, 2])
def test_ends_when_the_console_moves_away(far, pulse):
    """맥박이 느리면 짝이 먼저 안다 — 거절의 쉼(60초)을 안 거치고 끝난다."""
    far.owner(far.home, True, 1)
    b = Bridge(far, const={"PULSE_SEC": pulse})
    b.until(pclink.LINKED)
    far.owner(far.home, False, 2)
    assert b.p.wait(10) == owner.EXIT_NOT_OWNER and "관제소 PC 가 아니다" in b.row()["why"]
    wait(lambda: not far.living())


def test_a_killed_bridge_leaves_no_ssh(far):
    b = Bridge(far)
    b.until(pclink.LINKED)
    b.p.kill()
    wait(lambda: not far.living())
    assert not os.path.lexists(os.path.join(far.home, "run", "db.sock"))


def test_pushed_bytes_arrive_whole(far):
    """작은 사본(판 2 의 다음 일)이 지날 길 — 큰 덩어리를 보내는 동안에도 이어져 있다."""
    link = pclink.Link("t", "box")
    link.push("nope", b"\n" * 300000)
    head, tail = next(pcagent._Frames().feed(bytes(link.out)))
    assert head["blob"] == "nope" and head["len"] == len(tail) == 300000
    said = []
    link.took = lambda *a: said.append(a)
    link._heard(json.dumps({"blob": "nope", "ok": False, "code": "unknown-blob"}).encode())
    link._heard(b"Welcome to box")
    assert said == [("nope", False, "unknown-blob")] and not link.linked


# ── 유닛 ──────────────────────────────────────────────────────────────────

TOOL = """#!{python}
import json, os, sys
who, a, d = os.path.basename(sys.argv[0]), sys.argv[1:], {d!r}
with open(d + "/calls", "a") as f:
    f.write(json.dumps([who, *a]) + "\\n")
fail = d + "/fail-" + who
if os.path.exists(fail):
    sys.exit(open(fail).read())
up = set(filter(None, open(d + "/up").read().split())) if os.path.exists(d + "/up") else set()
rc = 0
if who == "systemd-run":
    name = next(x[7:] for x in a if x.startswith("--unit="))
    if name in up:
        sys.exit("Unit " + name + ".service was already loaded or has a fragment file.")
    up.add(name)
elif a[1] == "is-active":
    print("\\n".join("active" if x in up else "inactive" for x in a[2:]))
    rc = 0 if set(a[2:]) <= up else 3
elif a[1] == "stop":
    rc = 0 if a[2] in up else 5
    up.discard(a[2])
open(d + "/up", "w").write(" ".join(up))
sys.exit(rc)
"""


class Sys:
    def __init__(self, d):
        self.d = d

    def calls(self, who=None):
        try:
            with open(self.d / "calls", encoding="utf-8") as f:
                got = [json.loads(x) for x in f]
        except FileNotFoundError:
            return []
        return [c for c in got if who in (None, c[0])]

    def up(self):
        return set((self.d / "up").read_text().split()) if (self.d / "up").exists() else set()

    def clear(self):
        (self.d / "calls").unlink(missing_ok=True)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """기본 뿌리가 아닌 상태 뿌리. 사이트 설정은 `site(True)` 로 쓴다."""
    h = tmp_path / "wd"
    h.mkdir()
    monkeypatch.setenv("WATCHDOG_HOME", str(h))
    monkeypatch.delenv("WATCHDOG_SITE", raising=False)
    monkeypatch.setattr("config.DEPLOY_DIR", "")
    return h


@pytest.fixture
def site(home, monkeypatch):
    def put(on):
        (home / "site.toml").write_text(f"[pc]\nloopback = {'true' if on else 'false'}\n", encoding="utf-8")
        monkeypatch.setattr(sitecfg, "_cache", None)    # 프로세스마다 한 번 읽는다
    return put


@pytest.fixture
def sysd(tmp_path, monkeypatch):
    d = tmp_path / "sysd"
    (d / "systemd").mkdir(parents=True)
    (d / "systemd" / "private").touch()
    for name in ("systemctl", "systemd-run"):
        (d / name).write_text(TOOL.format(python=sys.executable, d=str(d)), encoding="utf-8")
        (d / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{d}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(d))
    return Sys(d)


def test_off_and_never_on_starts_no_process(home, sysd, monkeypatch, capsys):
    """한 PC 구성. 5분 점검과 배치와 콘솔이 뜰 때마다 지나는 길이다."""
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("프로세스를 띄웠다"))
    assert pclink.ensure() == "" and pclink.restart() == ""
    assert sysd.calls() == [] and os.listdir(home) == [] and capsys.readouterr() == ("", "")


def test_on_starts_both_once_and_off_stops_exactly_them(home, site, sysd, monkeypatch):
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", "/a:/b")
    monkeypatch.setenv("WATCHDOG_BATCH_JOB", "batch")
    site(True)
    assert pclink.ensure() == ""
    door, link = pclink.units()
    runs = sysd.calls("systemd-run")
    assert [c[4] for c in runs] == [f"--unit={door}", f"--unit={link}"] and sysd.up() == {door, link}
    for c, tail in zip(runs, (["dbdoor.py", "serve"], ["pclink.py", "run", "--name", "loopback", "--target", "localhost", "--loopback"])):
        i = c.index("--")
        assert c[i + 1:] == [sys.executable, os.path.join(WD, tail[0]), *tail[1:]]
        head = c[:i]
        assert {"--user", "--collect", "--property=Restart=always", "--property=RestartSec=2", f"--setenv=WATCHDOG_HOME={home}",
                "--setenv=WATCHDOG_PLUGIN_PATH=/a:/b", f"--working-directory={WD}"} <= set(head)
        assert not any("BATCH_JOB" in x for x in head)      # 부른 프로그램마다 다른 값이 문에 남으면 안 된다
    sysd.clear()
    assert pclink.ensure() == "" and not sysd.calls("systemd-run")
    site(False)
    sysd.clear()
    assert pclink.ensure() == ""
    assert sysd.calls() == [["systemctl", "--user", "stop", link], ["systemctl", "--user", "stop", door]] and not sysd.up()
    sysd.clear()
    assert pclink.ensure() == "" and sysd.calls() == []     # 표지도 없어졌다


def test_starts_only_the_missing_one(home, site, sysd):
    site(True)
    pclink.ensure()
    door, link = pclink.units()
    (sysd.d / "up").write_text(link)
    sysd.clear()
    assert pclink.ensure() == "" and [c[4] for c in sysd.calls("systemd-run")] == [f"--unit={door}"]


def test_restart_replaces_both_door_first(home, site, sysd):
    site(True)
    pclink.ensure()
    door, link = pclink.units()
    sysd.clear()
    assert pclink.restart() == ""
    got = [c[3] if c[0] == "systemctl" else c[4][7:] for c in sysd.calls()]
    assert got == [door, door, link, link] and sysd.up() == {door, link}


def test_deploy_leaves_an_unchanged_door_alone(home, site, sysd, tmp_path, monkeypatch):
    site(True)
    d = tmp_path / "deployed"
    d.mkdir()
    for f in pclink.UNIT_CODE:
        (d / f).write_text(f)
    monkeypatch.setattr("config.DEPLOY_DIR", str(d))
    pclink.ensure()
    sysd.clear()
    assert pclink.restart(if_changed=True) == "" and not sysd.calls("systemd-run")
    (sysd.d / "up").write_text(pclink.units()[1])               # 문이 죽어 있으면 코드가 같아도 띄운다
    assert pclink.restart(if_changed=True) == "" and len(sysd.calls("systemd-run")) == 2
    sysd.clear()
    (d / "dbdoor.py").write_text("새 코드")
    assert pclink.restart(if_changed=True) == "" and len(sysd.calls("systemd-run")) == 2
    sysd.clear()
    assert pclink.restart(if_changed=True) == "" and not sysd.calls("systemd-run")
    site(False)
    assert pclink.restart(if_changed=True) == "" and not sysd.up()      # 배포가 설정을 껐으면 걷는다


def test_off_waits_for_the_ones_still_connected(tmp_path, home, site, sysd, monkeypatch):
    """표지부터 지워 새 접속을 돌리고, 붙어 있는 연결이 있으면 문을 두고 다음에 걷는다."""
    monkeypatch.setattr(pclink, "DRAIN_SEC", 0.2)
    site(True)
    pclink.ensure()
    on, short = home / "run" / dbdoor.ON_MARK, tempfile.mkdtemp(prefix="wdl")
    assert on.exists()
    monkeypatch.setattr(pclink, "run_path", lambda *a, real=pclink.run_path: os.path.join(short, "s") if a == (pclink.DOOR_SOCK,) else real(*a))
    with socket.socket(socket.AF_UNIX) as ear, socket.socket(socket.AF_UNIX) as guest:
        ear.bind(os.path.join(short, "s"))
        ear.listen()
        assert pclink._guests() == 0                            # 듣는 소켓은 안 센다
        guest.connect(os.path.join(short, "s"))
        held, _ = ear.accept()
        site(False)
        assert "1개 남아" in pclink.ensure() and not on.exists() and sysd.up() and (home / "run" / pclink.MARK).exists()
        held.close()
    shutil.rmtree(short)
    assert pclink.ensure() == "" and not sysd.up() and not (home / "run" / pclink.MARK).exists()


def test_a_worker_pc_starts_nothing_and_clears_what_it_had(home, site, sysd):
    site(True)
    pclink.ensure()
    owner.write(False, 1, "다른 PC")
    assert pclink.ensure() == "" and not sysd.up()
    sysd.clear()
    assert pclink.ensure() == "" and sysd.calls() == []


def test_failures_say_one_line_and_never_raise(home, site, sysd, capsys, monkeypatch):
    site(True)
    (sysd.d / "fail-systemd-run").write_text("Failed to start\ntransient unit")
    assert "Failed to start transient unit" in pclink.ensure()
    assert len(capsys.readouterr().err.splitlines()) == 1
    (sysd.d / "fail-systemd-run").unlink()
    pclink.ensure()
    site(False)
    (sysd.d / "fail-systemctl").write_text("Failed to connect to bus")
    assert "못 멈췄다" in pclink.ensure() and (home / "run" / pclink.MARK).exists()     # 다음에 다시 걷는다
    monkeypatch.setattr(pclink, "_apply", lambda **kw: 1 / 0)
    assert "ZeroDivisionError" in pclink.ensure()


def test_no_user_systemd(home, site, sysd, capsys):
    site(True)
    (sysd.d / "systemd" / "private").unlink()
    assert "systemd 사용자 인스턴스가 없어" in pclink.ensure()
    assert len(capsys.readouterr().err.splitlines()) == 1 and sysd.calls() == [] and not (home / "run" / pclink.MARK).exists()


def test_somebody_else_started_it_first(home, site, sysd, monkeypatch):
    site(True)
    pclink.ensure()
    monkeypatch.setattr(pclink, "unit_states", lambda real=pclink.unit_states, n=[]: {} if not n and not n.append(1) else real())
    assert pclink.ensure() == ""


def test_units_run_the_deployed_copy(home, site, sysd, tmp_path, monkeypatch):
    site(True)
    d = tmp_path / "deployed"
    d.mkdir()
    monkeypatch.setattr("config.DEPLOY_DIR", str(d))
    assert "배포 사본에 다리 코드가 없다" in pclink.ensure() and sysd.calls() == []
    for f in ("pclink.py", "dbdoor.py", "pcagent.py"):
        (d / f).touch()
    assert pclink.ensure() == ""
    assert all(any(x.startswith(str(d) + "/") for x in c) for c in sysd.calls("systemd-run"))


def test_unit_names(home, monkeypatch):
    here = pclink.units()
    assert all(re.fullmatch(r"watchdog-(dbdoor|link-loopback)-[0-9a-f]{8}", u) for u in here)
    monkeypatch.setenv("WATCHDOG_HOME", str(home) + "2")
    assert not set(pclink.units()) & set(here)
    monkeypatch.delenv("WATCHDOG_HOME")
    assert pclink.units() == ("watchdog-dbdoor", "watchdog-link-loopback")


def test_tests_never_reach_the_real_units(monkeypatch, tmp_path, sysd):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("WATCHDOG_HOME", raising=False)
    assert wdhome.is_default()
    (tmp_path / ".watchdog").mkdir()
    (tmp_path / ".watchdog" / "site.toml").write_text("[pc]\nloopback = true\n", encoding="utf-8")
    assert pclink.ensure() == "" and sysd.calls() == [] and not (tmp_path / ".watchdog" / "run").exists()


# ── 진입점 ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["console.py", "batch.py", "tick.py"])
def test_entry_points_stop_on_a_worker_pc(name, home):
    owner.write(False, 4, "tower")
    p = subprocess.run([sys.executable, os.path.join(WD, name)], capture_output=True, text=True, timeout=60)
    assert p.returncode == owner.EXIT_NOT_OWNER and "tower" in p.stderr and len(p.stderr.splitlines()) == 1


def test_entry_order():
    def places(name, *words):
        with open(os.path.join(WD, name), encoding="utf-8") as f:
            src = f.read()
        src = src[src.index('if __name__ == "__main__":\n    ' + ("import owner" if name == "console.py" else ""), 0 if name == "console.py"
                            else src.rindex('if __name__ == "__main__":')):]
        got = [src.index(w) for w in words]
        assert got == sorted(got), name
        return src
    places("console.py", "owner.require(", "servepy.switch()", "dbdoor.beside(", "pclink.ensure()", "import auth ")
    for name, first in (("tick.py", "main()"), ("batch.py", "sys.argv[1]")):
        src = places(name, "owner.require(", "pclink.ensure()", first)
        assert "beside(" not in src                     # 켜 둔 동안 배치와 5분 점검도 문을 지난다(합격선)


# ── 보기 ──────────────────────────────────────────────────────────────────

def cli(capsys, *argv):
    rc = runpy.run_path(os.path.join(WD, "bin", "pc-link"))["main"](["pc-link", *argv])
    return rc, capsys.readouterr().out


def put(home, name, *rows):
    (home / "run").mkdir(exist_ok=True)
    with open(home / "run" / f"{name}.jsonl", "a", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)


@pytest.fixture
def db(home, monkeypatch):
    p = str(home / "tracker.db")
    monkeypatch.setattr(tracker, "DB_PATH", p)
    c = tracker.connect(p)

    def add(detail, state="failed", at="2026-12-28T10:00:00", stage=""):
        rid = c.execute("INSERT INTO merge_request(issue_id, branch, state, detail, created, updated) VALUES (1, 'b', ?, ?, ?, ?)",
                        (state, detail, at, at)).lastrowid
        if stage:
            c.execute("INSERT INTO merge_stage(mr_id, name, result) VALUES (?, ?, 'fail')", (rid, stage))
        c.commit()
        return rid
    yield add
    c.close()


def test_status(home, site, capsys):
    rc, out = cli(capsys)
    assert rc == 0 and out == "[pc] loopback: 꺼짐\n"
    site(True)
    pclink._make_run()
    (home / "run" / "link-loopback.json").write_text(json.dumps({"state": pclink.LINKED, "since": "2026-12-28T10:00:00", "why": ""}))
    (home / "run" / "link-lg.json").write_text("{")
    rc, out = cli(capsys, "status")
    assert rc == 1 and "문(door.sock): 안 듣는다" in out and "프로세스 없음(마지막 말: 이어짐)" in out and "lg — " in out
    rc, out = cli(capsys, "status", "--json")
    assert rc == 1 and [x["alive"] for x in json.loads(out)["links"]] == [False, False]


def test_report_counts_the_three(home, db, capsys):
    for text in (str(dbdoor._locked("DB 문과 끊겼다")), "머지 실패: DB 문이 거절했다: 판이 다르다", "x DB 문에 못 붙는다(/a): b"):
        db(text, stage="기록")
    db("database is locked")                            # 파일을 바로 열어도 나는 오류 — 문 탓이 아니다
    db("DB 문서를 고쳤다", state="merged")
    db(str(dbdoor._locked("옛일")), at="2026-12-20T10:00:00")
    put(home, "door-wait", {"at": "2026-12-20T00:00:00", "req": 9, "sec": 99}, {"at": "2026-12-28T10:00:00", "req": 1, "sec": 3, "stmts": 5},
        {"at": "2026-12-28T10:01:00", "req": 1, "sec": 2.5, "stmts": 2}, {"at": "2026-12-28T10:02:00", "req": 2, "sec": 4, "stmts": 1},
        {"at": "2026-12-28T10:02:00", "prog": "batch.py", "conns": 3, "stmts": 40, "wait": 50, "reconnects": 1, "lost": 2})
    put(home, "door-bypass", *[{"at": "2026-12-28T10:00:00", "prog": "x.py", "where": "x.py:3"}] * 2,
        {"at": "2026-12-28T10:00:00", "prog": "sqlite3", "how": "proc", "parent": "statusline-command.sh"})
    put(home, "door-txn", {"at": "2026-12-28T10:00:00", "how": "cap"})
    with open(home / "run" / "door-wait.jsonl", "a", encoding="utf-8") as f:
        f.write("반쯤 쓴 줄\n")
    rc, out = cli(capsys, "report", "--since", "2026-12-28", "--json")
    r = json.loads(out)
    assert rc == 0 and [f["id"] for f in r["failed"]] == [1, 2, 3] and r["failed"][0]["stage"] == "기록"
    assert r["max_wait"] == {"req": 1, "sec": 5.5, "stmts": 7} and r["merges"] == 2
    assert r["bypass"] == [{"prog": "x.py", "where": "x.py:3", "n": 2, "known": False},
                           {"prog": "sqlite3", "where": "statusline-command.sh", "n": 1, "known": True}] and r["lost"] == {"batch.py": 2} and r["txn"] == {"cap": 1}
    assert r["checks"] == {"door_failed": False, "wait": False, "bypass": False} and r["ok"] is False
    rc, out = cli(capsys, "report")
    assert rc == 0 and "✘ 문 때문에 진 머지: 4건" in out and "99" in out and "x.py x.py:3 — 2번" in out


def test_report_when_all_is_well(home, db, capsys):
    rc, out = cli(capsys, "report")
    assert rc == 0 and "아직 셀 머지가 없다" in out
    put(home, "door-wait", {"at": "2026-12-28T10:00:00", "req": 1, "sec": 0.2, "stmts": 5})
    put(home, "door-bypass", {"at": "2026-12-28T10:00:00", "prog": "test_decisions.py::test_x", "how": "proc", "parent": "pytest"},
        {"at": "2026-12-28T10:00:00", "prog": "python3", "how": "proc", "parent": "sshd-session: me@notty"})
    rc, out = cli(capsys, "report")
    assert rc == 0 and out.count("✔") == 3 and out.endswith("합격선 안이다\n")


def test_report_says_when_it_could_not_count(home, monkeypatch, capsys):
    monkeypatch.setattr(tracker, "DB_PATH", str(home / "없음.db"))
    rc, out = cli(capsys, "report")
    assert rc == 1 and "? 문 때문에 진 머지: 머지 요청을 못 읽었다" in out
    assert not (home / "없음.db").exists()


def test_since(home, capsys):
    f = runpy.run_path(os.path.join(WD, "bin", "pc-link"))["since"]
    assert f("2026-12-28 09:00") == "2026-12-28T09:00" and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", f("3d"))
    with pytest.raises(SystemExit) as e:
        cli(capsys, "report", "--since", "어제")
    assert e.value.code == 2


# ── 배포 ──────────────────────────────────────────────────────────────────

def _deploy_lines():
    with open(os.path.join(WD, "bin", "deploy-console"), encoding="utf-8") as f:
        return f.read().splitlines()


@pytest.mark.parametrize("marked,rc", [(False, 0), (True, 0), (True, 1)])
def test_deploy_restarts_them_only_when_they_were_started(tmp_path, marked, rc):
    lines = _deploy_lines()
    [a], [b] = ([i for i, s in enumerate(lines) if s.startswith(m)] for m in ("# >>> pc-link-restart", "# <<< pc-link-restart"))
    restart = next(i for i, s in enumerate(lines) if s.startswith("systemctl --user restart"))
    disarm = max(i for i, s in enumerate(lines) if s.strip() == "rb_disarm")
    assert restart < disarm < a < b
    (tmp_path / "run").mkdir()
    if marked:
        (tmp_path / "run" / pclink.MARK).touch()
    (tmp_path / "python3").write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/called\nexit {rc}\n')
    (tmp_path / "python3").chmod(0o755)
    script = f'set -euo pipefail\nWD_HOME="{tmp_path}"\nSRC=/src\n' + "\n".join(lines[a + 1:b]) + "\necho rc-ok\n"
    p = subprocess.run(["bash", "-c", script], env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}"), capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0 and "rc-ok" in p.stdout and ("주의:" in p.stderr) is bool(rc)
    called = tmp_path / "called"
    assert (called.read_text() if called.exists() else "") == ("/src/bin/pc-link restart --if-changed\n" if marked else "")


# ── 진짜 ssh ──────────────────────────────────────────────────────────────

def _ssh_works():
    try:
        p = subprocess.run(["ssh", *pclink.SSH_OPTS, "--", "localhost", "echo ok"], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    return "" if p.stdout.strip() == "ok" else p.stderr.strip() or f"종료 코드 {p.returncode}"


def test_real_ssh_end_to_end():
    """진짜 `ssh localhost` 로 문과 다리를 이어 `tracker.connect` 가 문으로 쓴다. ssh 를 죽이고 문을 다시 띄워도 이어진다."""
    if why := _ssh_works():
        pytest.skip(f"ssh localhost 가 묻지 않고는 안 된다: {why}")
    far = Far()
    try:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
        env.update(WATCHDOG_HOME=far.home, WATCHDOG_PLUGIN_PATH="", WATCHDOG_PLUGINS="")
        with open(os.path.join(far.home, "site.toml"), "w", encoding="utf-8") as f:
            f.write("[pc]\nloopback = true\n")
        os.makedirs(os.path.join(far.home, "run"), mode=0o700, exist_ok=True)
        open(os.path.join(far.home, "run", dbdoor.ON_MARK), "w").close()       # 유닛을 안 거치니 `ensure` 몫을 대신한다
        door = [sys.executable, os.path.join(WD, "dbdoor.py"), "serve"]
        doors = [far.spawn(door, env=env)]
        b = Bridge.__new__(Bridge)
        b.far, b.name = far, "loopback"
        b.p = far.spawn([sys.executable, os.path.join(WD, "pclink.py"), "run", "--name", "loopback", "--target", "localhost", "--loopback"],
                        env=env)
        code = ("import sys, dbdoor, tracker\nassert dbdoor.side() == 'door'\nc = tracker.connect()\nassert type(c) is dbdoor.Conn\n"
                "c.execute('CREATE TABLE IF NOT EXISTS zz(a)')\nc.execute('INSERT INTO zz VALUES (?)', (sys.argv[1],))\nc.commit()\n"
                "print(c.execute('SELECT count(*) FROM zz').fetchone()[0])\n")

        def write(x):
            p = subprocess.run([sys.executable, "-c", code, x], cwd=WD, env=env, capture_output=True, text=True, timeout=90)
            assert p.returncode == 0, p.stderr
            return int(p.stdout)
        assert write("a") == 1
        b.until(pclink.LINKED)
        here = os.path.join(far.home, "run", "db.sock")
        first = os.readlink(here)
        [ssh] = [p for p in far.living() if (pcagent._who(p) or [""])[0] == "ssh"]
        os.kill(ssh, signal.SIGKILL)
        wait(lambda: os.path.lexists(here) and os.readlink(here) != first)
        assert write("b") == 2
        doors[0].kill()
        doors[0].wait()
        far.spawn(door, env=env)
        assert write("c") == 3
        b.p.terminate()
        assert b.p.wait(15) == 0
        wait(lambda: not far.living())                  # ssh 도 짝도 없다(문의 명령줄에는 이 폴더의 글자가 없다)
        assert not [f for f in os.listdir(os.path.dirname(here)) if f.startswith("db.")]
        raw = sqlite3.connect(os.path.join(far.home, "tracker.db"))
        assert [r[0] for r in raw.execute("SELECT a FROM zz ORDER BY a")] == ["a", "b", "c"]
        raw.close()
    finally:
        far.close()
