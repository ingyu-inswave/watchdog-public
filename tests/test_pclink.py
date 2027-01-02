"""다리(이슈 #20676 판 2) — 끊기면 다시 잇나, 거절과 끊김을 가르나, 끝날 때 아무것도 안 남기나. 그리고 유닛을 띄우고 걷는 `ensure`.

유닛은 가짜 `systemctl`·`systemd-run` 으로만 잰다. ssh 도 가짜이고(`link_fake`) 마지막 시험 하나만 진짜 `ssh localhost` 를 쓴다."""
import ast
import base64
import contextlib
import fcntl
import hashlib
import importlib.util
import http.server
import json
import os
import pathlib
import re
import runpy
import selectors
import shlex
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import types

import pytest

import config
import dbdoor
import errand
import farpipe
import farside
import helpers
import mirror
import owner
import pcagent
import pccode
import pclink
import pcs
import sessfacts
import shortdir
import sitecfg
import tracker
import vpc
import wdhome
from link_fake import CODE, FEEDER, PLACED, WD, Far, ask, wait
from test_pcagent_code import CLAUDE, pack, print_of
from test_pcagent_link import ASKED, ERRAND, errander, gone, permit
from test_work_permit import DATA, HOOKS, SID, _boot, _up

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
# 작은 사본의 부탁(`copies`)은 이을 때마다 나간다 — 짝이 받은 부탁을 그대로 세는 시험이 흐려지지 않게, 재는 시험만 켠다
HEARD = HEAD.replace("sys.exit(", "pclink.Link._ahead = lambda self: True\nsys.exit(")          # 이름은 이미 들었다 — 듣는 것은 `test_last_fix_owner.py`
NO_COPIES = HEARD.replace("sys.exit(", "pclink._Copies.turn = lambda self, now: None\nsys.exit(")


@pytest.fixture
def far():
    f = Far()
    yield f
    f.close()


class Bridge:
    def __init__(self, far, *, loopback=True, const=None, name="t", feed=False, errand=False, stale=0, out=None, copies=False, ask_name=False, **env):
        self.far, self.name = far, name
        argv = ["run", "--name", name, "--target", "box"] + (["--loopback"] if loopback else ["--key", "/k", "--ssh-config", "/c"]) + ["--feed"] * feed + ["--errand"] * errand
        if not loopback:
            env["FAKE_FAR"] = far.far
        env.setdefault("HOME", os.path.join(far.d, "me"))          # 다리는 이 사용자의 배포 락을 본다
        head = HEAD if ask_name else HEARD if copies else NO_COPIES
        head = head.replace("import pclink", f"import pclink, mirror; mirror.LOST_SEC = {stale}") if stale else head
        self.p = far.spawn([sys.executable, "-c", head.format(wd=WD, const=dict(FAST, **(const or {})), argv=argv)], env=far.env(**env),
                           **({"stderr": out} if out else {}))

    def row(self):
        try:
            with open(os.path.join(self.far.home, "run", f"link-{self.name}.json"), encoding="utf-8") as f:
                return json.load(f)
        except (FileNotFoundError, ValueError):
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
    with open(os.path.join(far.far, "owner.json"), "w", encoding="utf-8") as f:        # 이름이 같으면 옮겨 간 제 관제소라 물러난다(`ownerask.heard`)
        json.dump({"here": False, "gen": 5, "owner": "딴 관제소"}, f)
    os.mkdir(os.path.join(far.far, "run"), 0o700)
    b = Bridge(far, loopback=False)
    row = b.until(pclink.REFUSED)
    assert "5" in row["why"] and "3" in row["why"] and "옛 관제소" in row["why"]
    time.sleep(1)                                       # 끊김이면 이 사이에 다섯 번 넘게 두드린다
    assert len([c for c in far.calls() if c[-1].startswith("link ")]) == 1 and not [f for f in os.listdir(os.path.join(far.far, "run")) if f.endswith(".sock")]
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
    [sshd] = far.ends("sshd-session")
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


def test_the_same_name_runs_once(far, tmp_path):
    a = Bridge(far)
    a.until(pclink.LINKED)
    said = tmp_path / "b.err"
    with open(said, "wb") as out:
        b = Bridge(far, out=out)
    wait(lambda: "끝나기를 기다린다" in said.read_text(encoding="utf-8", errors="replace"))      # 시간으로 재면 바쁜 머신에서 신호 처리기를 걸기 전에 끈다(-15)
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
    head, tail = next(pcagent._Frames().feed(b"".join(x.raw for x in link.out.lines[pcagent.OUT_FILE])))
    assert head["blob"] == "nope" and head["len"] == len(tail) == 300000
    said = []
    link.took = lambda *a: said.append(a)
    link._heard({"blob": "nope", "ok": False, "code": "unknown-blob"}, b"")
    assert said == [("nope", False, "unknown-blob")] and not link.linked


# ── 거울 ──────────────────────────────────────────────────────────────────

LIVE = "send({'feed': 'live'}, b'{\"rows\": [{\"sid\": \"s1-local\"}], \"boot\": \"b\"}')\n"


@pytest.fixture
def fed():
    f = Far(more=CODE)
    yield f
    f.close()


def live(far, pc):
    try:
        with open(os.path.join(far.home, "mirror", pc, "live.json"), encoding="utf-8") as f:
            return json.load(f)["rows"]
    except FileNotFoundError:
        return None


def test_the_door_only_loopback_has_no_mirror(fed):
    """지금 운영에서 도는 꼴. 새 코드가 곁에 있어도 자식도 폴더도 상태 칸도 안 생긴다."""
    fed.feeder(LIVE)
    fed.door()
    b = Bridge(fed)
    b.until(pclink.LINKED)
    wait(lambda: b.row().get("slim", {}).get("why"))                # 이어진 뒤 한참 — DB 가 없어 사본을 못 짓는다
    time.sleep(0.5)
    assert ask(fed.home) == b"PING" and fed.fed("pids") == [] and "mirror" not in b.row()
    assert not os.path.exists(os.path.join(fed.home, "mirror")) and "feed" not in fed.calls()[0][-1]


@pytest.mark.parametrize("loopback", [True, False])
def test_the_mirror_stands(fed, loopback):
    if not loopback:
        fed.owner(fed.home, True, 1)
        fed.owner(fed.far, False, 1)
        os.mkdir(os.path.join(fed.far, "run"), 0o700)
    data = b"x" * 70000
    fed.feeder(LIVE + f"send({{'feed': 'add', 'f': 'projects/p/a.jsonl', 'at': 0, 'mtime': 5}}, {data!r})\n"
               "send({'feed': 'add', 'f': 'projects/p/b.jsonl', 'at': 0, 'mtime': 5}, b'y')\nsend({'feed': 'ask', 'f': 'jobs/x/state.json'})\n")
    b = Bridge(fed, loopback=loopback, feed=True, name="w1")
    row = wait(lambda: (r := b.row()).get("mirror", {}).get("live") and r)
    assert row["state"] == pclink.LINKED and row["mirror"]["why"] == "" and fed.calls()[0][-1].endswith(" feed=w1")
    wait(lambda: {"at", "ack"} <= {x["feed"] for x in fed.fed("heard")} and max(x.get("n", 0) for x in fed.fed("heard")) == 70045)     # 마지막 한 바이트까지
    assert live(fed, "w1") == [{"sid": "s1-local"}]
    with open(os.path.join(fed.home, "mirror", "w1", "projects", "p", "a.jsonl"), "rb") as f:
        assert f.read() == data
    assert {"feed": "at", "f": "jobs/x/state.json", "size": 0, "tail": ""}.items() <= next(x for x in fed.fed("heard") if x["feed"] == "at").items()
    b.p.terminate()
    assert b.p.wait(10) == 0 and b.row()["mirror"]["bytes"] >= 0
    wait(lambda: not fed.living())
    assert live(fed, "w1")                              # 다리가 끝나도 받아 둔 것은 남는다


def test_a_reborn_feeder_starts_counting_from_zero(fed):
    fed.feeder(LIVE + "if len(open(os.path.join(D, 'pids')).readlines()) == 1: raise KeyError('비밀')\n")
    b = Bridge(fed, feed=True)
    wait(lambda: fed.fed("heard"))
    assert [x["n"] for x in fed.fed("heard")] == [len(b'{"rows": [{"sid": "s1-local"}], "boot": "b"}')]
    wait(lambda: b.row()["mirror"]["why"] == "")
    assert b.row()["state"] == pclink.LINKED and len(fed.calls()) == 1


def test_a_dead_feeder_is_told_and_the_link_stays(fed):
    fed.door()
    b = Bridge(fed, feed=True)                          # 코드가 없다
    wait(lambda: "관제소 코드" in b.row().get("mirror", {}).get("why", ""))
    assert b.row()["state"] == pclink.LINKED and ask(fed.home) == b"PING" and live(fed, "t") is None
    fed.feeder(LIVE)
    wait(lambda: b.row()["mirror"]["live"] and not b.row()["mirror"]["why"])


def test_a_full_disk_is_told_and_the_link_stays(fed):
    fed.door()
    os.mkdir(os.path.join(fed.home, "mirror"), 0o500)
    fed.feeder("while True:\n    " + LIVE + "    time.sleep(0.1)\n")
    b = Bridge(fed, feed=True)
    wait(lambda: "Permission denied" in b.row().get("mirror", {}).get("why", ""))
    assert b.row()["state"] == pclink.LINKED and ask(fed.home) == b"PING" and b.row()["mirror"]["live"] == ""
    os.chmod(os.path.join(fed.home, "mirror"), 0o700)
    wait(lambda: not b.row()["mirror"]["why"] and b.row()["mirror"]["live"])
    assert len(fed.calls()) == 1


def test_a_stale_list_says_why_without_any_message(fed):
    """feeder 가 산 채로 멎었다 — 아무 말도 안 온다. 산 목록이 다시 오면 까닭이 지워진다."""
    fed.door()
    fed.feeder(LIVE + "import signal\nos.kill(os.getpid(), signal.SIGSTOP)\nwhile True:\n    " + LIVE + "    time.sleep(0.1)\n")
    b = Bridge(fed, feed=True, stale=0.7)
    wait(lambda: "산 목록" in b.row().get("mirror", {}).get("why", ""))
    row = b.row()
    assert row["state"] == pclink.LINKED and row["mirror"]["live"] and row["mirror"]["live"] in row["mirror"]["why"] and ask(fed.home) == b"PING"
    os.kill(fed.fed("pids")[0], signal.SIGCONT)
    wait(lambda: b.row()["mirror"]["why"] == "")
    assert len(fed.fed("pids")) == 1 == len(fed.calls())


def test_a_list_that_never_comes_or_is_wrong_says_why(home, monkeypatch):
    pclink._make_run()
    link, now = pclink.Link("w1", "box", feed=True), [100.0]
    monkeypatch.setattr(pclink.time, "monotonic", lambda: now[0])
    link.linked, m = True, link.mirror
    m.fresh()
    link._heard({"feed": "up", "n": 1}, b"")
    assert m.turn(100.0) == 100.0 + mirror.LOST_SEC and m.row["why"] == ""
    now[0] = 111.0
    link._heard({"feed": "live"}, b"[]")                # 꼴이 틀려 안 섰다
    assert m.turn(111.0) > 1e9 and "산 목록" in m.row["why"] and m.row["live"] == ""
    link._heard({"feed": "live"}, b"[]")
    assert "산 목록" in m.row["why"]
    link._heard({"feed": "live"}, b'{"rows": [], "boot": "b"}')
    assert m.row["why"] == "" and m.row["live"] and m.turn(112.0) == 111.0 + mirror.LOST_SEC
    now[0] = 115.0                                      # 틀린 행이 섞여도 산 목록은 섰고, 그 뒤에 안 오면 안 온다고 한다
    link._heard({"feed": "live"}, b'{"rows": [{"sid": "a/b"}], "boot": "b"}')
    assert "번호" in m.row["why"] and m.turn(116.0) == 115.0 + mirror.LOST_SEC
    now[0] = 126.0
    assert m.turn(126.0) > 1e9 and "안 온다" in m.row["why"]
    link._heard({"feed": "down", "why": "까닭"}, b"")
    m.turn(999.0)
    assert m.row["why"] == "까닭"                       # 더 나은 까닭을 안 덮는다


OLD = CODE + "import re\npcagent.AGENT_VERSION = 8\npcagent._LINK_FEED_RE = re.compile('(?!)')\n"


@pytest.mark.parametrize("ready", [True, False])
def test_an_old_agent_is_linked_without_the_mirror(ready):
    f = Far(more=OLD)
    try:
        f.owner(f.home, True, 1)
        f.owner(f.far, False, 1)
        f.door()
        if ready:
            os.mkdir(os.path.join(f.far, "run"), 0o700)
        b = Bridge(f, loopback=False, feed=True, name="w1")
        b.until(pclink.LINKED)
        assert ask(f.far) == b"PING" and "판 8" in b.row()["mirror"]["why"] and not os.path.exists(os.path.join(f.home, "mirror"))
        words = [(c[-1].endswith(" feed=w1"), "-R" in c) for c in f.calls()]
        assert words == ([(True, True), (False, True)] if ready else [(True, True), (True, False), (False, False), (False, True)])
        [sshd] = f.ends("sshd-session")
        os.kill(sshd, signal.SIGKILL)
        wait(lambda: len(f.calls()) >= len(words) + 2)  # 그사이 새것이 됐을 수 있어 다시 물어본다
        assert f.calls()[len(words)][-1].endswith(" feed=w1") and not f.calls()[-1][-1].endswith(" feed=w1")
        b.until(pclink.LINKED)
    finally:
        f.close()


def test_the_flood_does_not_delay_pulses_and_the_small_copy(fed):
    """feeder 가 5MB 를 쏟는 동안 작은 사본이 오가고 다리가 이어져 있다. 쏟는 것이 4초라 그동안 맥박이 막히면 3초에 끊긴다."""
    fed.owner(fed.home, True, 1)
    fed.owner(fed.far, False, 1)
    os.mkdir(os.path.join(fed.far, "run"), 0o700)
    tracker.connect(os.path.join(fed.home, "tracker.db")).close()
    fed.feeder("go = os.path.join(D, 'go')\nwhile not os.path.exists(go): time.sleep(0.01)\n"
               "for i in range(80):\n    send({'feed': 'add', 'f': 'projects/p/a.jsonl', 'at': i * 65536, 'mtime': 1}, b'x' * 65536)\n    time.sleep(0.05)\n"
               "note('done', '1')\n")
    b = Bridge(fed, loopback=False, feed=True, name="w1", const={"QUIET_SEC": 3, "SLIM_SEC": 0.1})
    since, calls = b.until(pclink.LINKED)["since"], len(fed.calls())       # 바쁜 기계에서는 처음 잇는 데 여러 번 두드린다
    open(os.path.join(fed.d, "code", "go"), "w").close()
    wait(lambda: b.row().get("slim", {}).get("at"))
    slim_during = not fed.fed("done")
    wait(lambda: fed.fed("done"))
    path = os.path.join(fed.home, "mirror", "w1", "projects", "p", "a.jsonl")
    wait(lambda: os.path.exists(path) and os.path.getsize(path) == 80 * 65536)
    assert slim_during and (b.row()["since"], len(fed.calls())) == (since, calls) and os.path.exists(os.path.join(fed.far, "tracker.db"))


# ── 부탁 ──────────────────────────────────────────────────────────────────

NEWS = "1" * 32, "2" * 32, "3" * 32


# 코드가 이미 맞는 작업자. 코드를 놓는 것은 「코드 맞추기」 절이 본다
SAME = """
pcagent.code_at = lambda root: "c0de"
os.environ["E_CODE"] = "c0de"
pcagent.code_conf = lambda *a: {"ok": True, "wrote": [], "site": pcagent.site_print(open(os.path.join(a[1], "site.toml"), "rb").read())}
pcagent.code_plugin = lambda *a: {"ok": True, "registered": True, "said": "", "bin": ""}
"""


def same(f, port=8097):
    """관제소가 보낼 것도 짝의 것도 `c0de` 다."""
    d = os.path.join(f.home, "run", "pc-code")
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(os.path.dirname(d), 0o700)
    with open(os.path.join(d, "want.json"), "w", encoding="utf-8") as fh:
        json.dump({"code": "c0de", "facts": {"url": "http://127.0.0.1:8097", "bind": "127.0.0.1", "port": port}, "deploy": f.pchome, "src": WD,
                   "mark": pccode.placed(f.pchome, WD)}, fh)
    open(os.path.join(d, "c0de.tgz"), "w").close()
    open(os.path.join(f.far, "site.toml"), "a").close()
    with open(os.path.join(f.home, "token"), "w", encoding="utf-8") as fh:
        fh.write("tok\n")
    top = os.path.join(f.pchome, ".local/share/watchdog-pc")
    os.makedirs(top, exist_ok=True)
    open(os.path.join(top, "code-plugin.ok"), "w").close()


@pytest.fixture
def asked(monkeypatch):
    """`WATCHDOG_HOME` 이 이 다리의 관제소다 — `errand.call` 을 이 프로세스에서 부른다."""
    f = Far(more=ASKED + SAME)
    same(f)
    monkeypatch.setenv("WATCHDOG_HOME", f.home)
    f.owner(f.home, True, 1)
    f.owner(f.far, False, 1)
    os.mkdir(os.path.join(f.far, "run"), 0o700)
    yield f
    f.close()


def bridge(far, **kw):
    return Bridge(far, **{"loopback": False, "errand": True, "name": "w1", **kw})


def up(b):
    """부탁을 받을 때까지. 코드를 맞추는 ssh 도 다 끝난 뒤다."""
    return wait(lambda: (r := b.row()).get("errand", {}).get("up") and not r.get("code", {}).get("now"))


def drop(id, timeout=20, **kw):
    """아무 데도 안 닿는 부탁 하나 → `(어떻게 끝났나, 답이나 까닭)`."""
    try:
        return "done", errand.call("w1", "mark", {"op": "drop", "sid": "x", **kw}, id=id, timeout=timeout)
    except errand.Refused as e:
        return e.code, e.reason
    except errand.Unsure as e:
        return "unsure", str(e)


def together(*fns):
    """함께 부르고 답을 차례대로."""
    got = [None] * len(fns)

    def go(i):
        got[i] = fns[i]()
    ts = [threading.Thread(target=go, args=(i,), daemon=True) for i in range(len(fns))]
    for t in ts:
        t.start()

    def end():
        for t in ts:
            t.join(60)
        return got
    return end


ECHO = """up("c0de")
def hear(head, tail):
    say({"errand": "got", "id": head["id"]})
    end(head, json.dumps({"id": head["id"], "len": len(tail), "turn": turns()}).encode())
"""


def test_an_errand_goes_and_the_answer_comes_back(asked):
    errander(asked, ECHO)
    b = bridge(asked)
    up(b)
    sock = os.path.join(asked.home, "run", "ask", "w1.sock")
    assert os.stat(sock).st_mode & 0o777 == 0o600 and os.stat(os.path.dirname(sock)).st_mode & 0o777 == 0o700
    at = time.monotonic()
    assert drop(NEWS[0])[1]["id"] == NEWS[0]
    assert time.monotonic() - at < 1
    row = wait(lambda: (x := b.row())["errand"]["running"] == 0 and x)
    assert row["errand"] == {"up": True, "code": "c0de", "running": 0, "why": "", "at": ""} and "mirror" not in row
    assert asked.calls()[-1][-1].endswith(" errand=w1")
    b.p.terminate()
    assert b.p.wait(10) == 0
    assert not os.path.lexists(sock) and b.row()["errand"]["up"] is False and drop(NEWS[1])[0] == "away"
    wait(lambda: not asked.living())


REAL = """import os, sys
os.umask(0o022)                             # 가짜 sshd 의 umask 를 물려받으면 장부 폴더를 못 연다
sys.path.insert(0, {wd!r})
import errand
errand._mark_of = lambda path: "c0de"
errand.serve(sys.argv[sys.argv.index("--pc") + 1])
"""


def test_the_worker_follows_the_two_small_copies(asked):
    """브레이크 값을 고치면 작업자의 훅이 그 값을 읽고, 원격 끄기 표지를 만들고 지우면 작업자도 따라간다."""
    errander(asked, "")
    with open(os.path.join(asked.d, "code", "errand.py"), "w", encoding="utf-8") as f:
        f.write(REAL.format(wd=WD))
    spec = importlib.util.spec_from_file_location("hook_ctx", os.path.join(WD, "claude-plugin", "lib", "ctx.py"))
    ctx = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ctx)
    brake, off = os.path.join(asked.home, "subagent-brake.json"), os.path.join(asked.home, "pcrun-off")
    theirs = os.path.join(asked.far, "pcrun-off")

    def cut(value):
        with open(brake, "w", encoding="utf-8") as f:
            json.dump({"session_cut": value}, f)
        wait(lambda: ctx.cut_line({"WATCHDOG_HOME": asked.far}) == value, 20)

    b = bridge(asked, const={"COPIES_SEC": 0.2}, copies=True)
    up(b)
    cut(400000)
    open(off, "w").close()
    wait(lambda: os.path.exists(theirs), 20)
    cut(500000)
    os.unlink(off)
    wait(lambda: not os.path.exists(theirs), 20)
    time.sleep(1)                                                   # 마지막 부탁의 장부가 선 뒤에 센다
    ledger = os.path.join(asked.far, "run", "errands")
    before = sorted(os.listdir(ledger))
    time.sleep(1)
    assert sorted(os.listdir(ledger)) == before, "바뀐 것이 없으면 다시 안 보낸다"
    os.unlink(os.path.join(asked.far, "subagent-brake.json"))       # 다시 이어지면 다시 놓는다
    [sshd] = asked.ends("sshd-session")
    os.kill(sshd, signal.SIGKILL)
    wait(lambda: ctx.cut_line({"WATCHDOG_HOME": asked.far}) == 500000, 30)
    b.p.terminate()


def copier(monkeypatch, *answers):
    """다리 없이 `_Copies` 하나 — 부탁의 답은 `answers` 를 차례로 쓴다."""
    sent, left = [], list(answers)

    def call(pc, name, args):
        sent.append((pc, name, args))
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
    monkeypatch.setattr(errand, "call", call)
    return pclink._Copies(types.SimpleNamespace(name="w1", asks=types.SimpleNamespace(up=True))), sent


def turned(copies, now):
    copies.turn(now)
    if copies.thread:
        copies.thread.join(5)
        copies.turn(now)


def test_a_refused_copy_is_put_again_and_a_put_one_is_not(home, monkeypatch):
    copies, sent = copier(monkeypatch, errand.Refused("away", "w1: 없다"), None)
    turned(copies, 100.0)
    turned(copies, 100.0 + pclink.COPIES_SEC)
    assert len(sent) == 1, "거절은 드물게 다시 두드린다"
    turned(copies, 101.0 + pclink.REFUSED_SEC)
    turned(copies, 500.0)
    assert sent == [("w1", "copies", {"brake": "", "pcrun_off": False})] * 2


def test_a_failed_copy_is_put_again_even_when_the_value_went_back(home, monkeypatch):
    """모름으로 끝난 부탁은 작업자에 놓였을 수 있다 — 그 사이에 값이 앞의 것으로 돌아가도 다시 놓는다."""
    copies, sent = copier(monkeypatch, None, errand.Unsure("copies", 10, "w1: 끊겼다"), None)
    turned(copies, 100.0)
    (home / "subagent-brake.json").write_text('{"session_cut": 400000}')
    turned(copies, 200.0)
    (home / "subagent-brake.json").unlink()
    turned(copies, 201.0 + pclink.REFUSED_SEC)
    assert [args["brake"] for _, _, args in sent] == ["", '{"session_cut": 400000}', ""]


def test_a_copy_that_cannot_be_read_is_not_sent(home, monkeypatch):
    copies, sent = copier(monkeypatch)
    (home / "subagent-brake.json").mkdir()                     # 못 읽는 것은 「없다」가 아니다
    turned(copies, 100.0)
    assert not sent and "못 읽었다" in copies.why


def test_a_loopback_link_puts_no_copy_onto_itself(home):
    pclink._make_run()
    assert pclink.Link("loopback", "box", loopback=True, errand=True).copies is None
    assert pclink.Link("w1", "box", errand=True).copies is not None


def test_the_link_without_errands_is_the_one_we_had(asked):
    """지금 운영의 꼴(문과 거울). 부탁의 코드가 곁에 있어도 폴더도 자식도 상태 칸도 새 낱말도 없다."""
    errander(asked, ECHO)
    asked.feeder(LIVE)
    b = bridge(asked, errand=False, feed=True)
    wait(lambda: b.row().get("mirror", {}).get("live"))
    time.sleep(0.5)
    assert not os.path.exists(os.path.join(asked.home, "run", "ask")) and asked.fed("e-pids") == [] and "errand" not in b.row()
    assert asked.calls()[0][-1].endswith(" feed=w1") and drop(NEWS[0])[0] == "away"
    assert len(forwards(asked.calls()[0])) == 1 and "permit" not in b.row()
    assert not {"work-permit", "pc-name", "console.sock"} & set(os.listdir(os.path.join(asked.far, "run")))


def test_the_window_opens_and_closes_with_the_link(asked):
    """창구는 부탁의 자식이 뜬 뒤 스스로 두드려 본 것만 「열렸다」이고, 다리가 끝나면 소켓이 남지 않는다. `kill -9` 로 남은 것은 다음 다리가 치운다."""
    b = window(asked)
    path = farside.hub_sock("w1")
    wait(lambda: b.row().get("far", {}).get("up"))
    assert farside.ask("w1", "ping", {}, timeout=5)[1] == b"" and os.stat(path).st_mode & 0o777 == 0o600
    b.p.kill()
    b.p.wait()
    assert os.path.lexists(path)
    b = bridge(asked)
    wait(lambda: b.row().get("pid") == b.p.pid and b.row()["far"]["up"])
    b.p.terminate()
    b.p.wait(10)
    assert not os.path.lexists(path) and not b.row()["far"]["up"]
    with pytest.raises(farside.Away, match="w1 이 닿지 않는다"):
        farside.ask("w1", "ping", {}, timeout=5)


def window(asked, **kw):
    """부탁의 자식은 가짜이고 창구는 진짜인 작업자."""
    ear = socket.socket(socket.AF_UNIX)
    ear.bind(os.path.join(asked.far, "run", "far.sock"))
    ear.listen()
    asked.ears.append(ear)
    tie = os.pipe()
    threading.Thread(target=farside.serve, args=(ear, tie[0], os.pidfd_open(os.getpid())), daemon=True).start()
    errander(asked, ECHO)
    return bridge(asked, **kw)


def test_the_window_has_its_own_ssh(asked):
    """창구로 큰 것을 받는 동안 다리의 ssh 는 비어 있어야 한다. 같은 자리에 같은 열쇠와 옵션으로 가고, 저쪽에서 아무 명령도 안 돌린다."""
    b = window(asked)
    wait(lambda: b.row().get("far", {}).get("up"))
    [bridge_ssh], [argv] = asked.calls(), asked.calls(".far")
    assert "-L" not in bridge_ssh and "-N" not in bridge_ssh and "-R" not in argv
    more = ["-N", "-o", "StreamLocalBindUnlink=yes", "-L", f"{farside.hub_sock('w1')}:{farside.worker_sock()}"]
    assert argv == [*pclink.SSH_OPTS, "-F", "/c", "-i", "/k", "-o", "IdentitiesOnly=yes", *more, "--", "box"]
    b.p.kill()
    wait(lambda: not asked.living())                    # `-N` 은 표준 입력이 닫혀도 안 끝난다


def test_only_the_window_is_dialed_again(asked):
    """창구의 ssh 가 혼자 죽으면 다리와 부탁은 그대로이고 창구만 다시 선다."""
    b = window(asked, const={"FAR_GAP_SEC": 1})
    wait(lambda: b.row().get("far", {}).get("up"))
    up(b)
    [pid], since, calls, fars = asked.ends("ssh", window=True), b.row()["since"], len(asked.calls()), len(asked.calls(".far"))
    kids = len(asked.fed("e-pids"))
    os.kill(pid, signal.SIGKILL)
    wait(lambda: "ssh 가 끝났다" in b.row()["far"]["why"])
    assert drop("b" * 32)[0] == "done" and not os.path.lexists(farside.hub_sock("w1"))
    with pytest.raises(farside.Away, match="ssh 가 끝났다"):
        farside.ask("w1", "ping", {}, timeout=5)
    wait(lambda: b.row()["far"]["up"])
    assert farside.ask("w1", "ping", {}, timeout=5)[1] == b"" and asked.ends("ssh", window=True) != [pid]
    assert (b.row()["since"], len(asked.calls()), len(asked.fed("e-pids"))) == (since, calls, kids) and len(asked.calls(".far")) == fars + 1


def test_the_window_waits_for_the_child_and_goes_with_the_generation(asked):
    """서버를 띄우는 자식이 없으면 ssh 도 없다. 번호가 바뀌면 다리와 함께 진다."""
    errander(asked, "")
    b = bridge(asked)
    b.until(pclink.LINKED)
    time.sleep(0.5)
    assert asked.calls(".far") == [] and asked.ends("ssh", window=True) == []
    b.p.terminate()
    b.p.wait(10)
    b = window(asked, const={"REFUSED_SEC": 0.2, "RETRY_MAX_SEC": 1})
    wait(lambda: b.row().get("far", {}).get("up"))
    [pid] = asked.ends("ssh", window=True)
    asked.owner(asked.home, True, 2)
    wait(lambda: pid not in asked.ends("ssh", window=True) and b.row()["state"] != pclink.LINKED)
    assert b.p.poll() is None and not os.path.lexists(farside.hub_sock("w1"))


def test_the_window_is_retried_more_and_more_rarely(home, monkeypatch):
    """붙어 있던 시간이 짧으면 사이를 두 배씩 늘리고, 오래 붙어 있었거나 다리를 새로 이으면 처음부터 센다. 안 이어지는 것은 시한에 끝낸다."""
    link, _said = linked()
    monkeypatch.setattr(link, "ssh_argv", lambda *a: ["sleep", "60"])
    link.sel, link.asks.said, f, now, gaps = selectors.DefaultSelector(), "", link.far, 1000.0, []
    try:
        f.open()
        for _ in range(7):
            f.turn(now)
            p = f.p
            assert f.turn(now + pclink.FAR_OPEN_SEC - 1) <= now + pclink.FAR_OPEN_SEC and f.p is p
            now += pclink.FAR_OPEN_SEC
            again = f.turn(now)
            assert f.p is None and p.returncode == -signal.SIGKILL and f"{pclink.FAR_OPEN_SEC}초" in f.row["why"]
            assert f.turn(again - 0.1) == again and f.p is None
            gaps.append(again - now)
            now = again
        assert gaps[:3] == [pclink.FAR_GAP_SEC * n for n in (1, 2, 4)] and gaps[-2:] == [pclink.FAR_GAP_MAX_SEC] * 2
        f.turn(now)
        f.live = True
        f.p.kill()
        f.p.wait()
        now += pclink.FAR_GAP_MAX_SEC + 1
        assert f.turn(now) == now + pclink.FAR_GAP_SEC and "ssh 가 끝났다" in f.row["why"]
        f.gap, f.again = 60, now + 60
        f.open()                                        # 다리를 새로 이었다 — 앞 이음에서 잡은 때를 안 기다린다
        f.turn(now)
        assert f.p and f.gap == pclink.FAR_GAP_SEC
    finally:
        f.cut()
        link.sel.close()


def test_a_signal_while_the_window_is_put_away_does_not_break_the_second_try(home, monkeypatch):
    """신호는 `cut` 의 아무 줄에서나 예외로 솟고, `run` 이 `cut` 을 한 번 더 부른다. 표준 오류를 닫는 자리에서 솟아도 그 두 번째는 지지 않는다."""
    link, _said = linked()
    monkeypatch.setattr(link, "ssh_argv", lambda *a: ["sleep", "60"])
    link.sel, link.asks.said, f = selectors.DefaultSelector(), "", link.far
    with link.sel:
        f.open()
        f.turn(1000.0)
        p, close = f.p, f.p.stderr.close

        def struck():
            close()
            raise KeyboardInterrupt
        monkeypatch.setattr(p, "stderr", types.SimpleNamespace(close=struck, fileno=p.stderr.fileno))
        with pytest.raises(KeyboardInterrupt):
            f.cut()
        f.cut()
        assert p.returncode == -signal.SIGKILL and f.p is None


def test_a_commit_on_the_worker_stands_on_the_hub_within_ten_seconds(asked, tmp_path, monkeypatch):
    """작업자의 지문 재기, 다리의 따라가기, 창구 위의 git 이 모두 진짜다. 목록을 나르는 길만 파일로 놓는다(`tests/test_feeder.py` 가 잰다)."""
    import pathlib

    import feeder
    import gather
    from test_farside import commit, git, init, registry
    hub, far, wt = tmp_path / "hub", tmp_path / "far", tmp_path / "wt"
    for d in (hub, far):
        d.mkdir()
        init(d)
    commit(far, "하나")
    git(far, "worktree", "add", "-q", "-b", "i1", str(wt))
    registry(pathlib.Path(asked.home), edge=hub)
    monkeypatch.setattr(farside, "repo_path", lambda key: str(far))
    monkeypatch.setattr(gather, "rows", lambda: {"edge": gather.Repo(str(far), "main", "", True)})
    place = pathlib.Path(asked.home, "mirror", "w1", "trees.json")
    place.parent.mkdir(parents=True)
    trees, stop = feeder.Trees("w1"), threading.Event()

    def feed():
        while not stop.wait(feeder.TREES_SEC):
            trees.turn()
            if data := trees.take():
                (place.parent / "new").write_bytes(data)
                os.replace(place.parent / "new", place)
    t = threading.Thread(target=feed, daemon=True)
    t.start()
    try:
        b = window(asked)
        on = lambda: gather._refs(str(hub), "refs/heads/i1").get("refs/heads/i1")       # noqa: E731
        wait(on)
        assert git(hub, "branch", "--list").stdout.split() == ["i1"]        # 저쪽의 기준 브랜치는 `refs/heads` 에 안 선다
        sha, at = commit(wt, "둘"), time.monotonic()
        wait(lambda: on() == sha, 10)
        assert time.monotonic() - at < 10
        row = wait(lambda: (r := b.row()["gather"]["edge"]) and not r["busy"] and r)
        assert row["at"] and row["why"] == "" and row["kept"] == {}
        line, link = runpy.run_path(os.path.join(WD, "bin", "pc-link"))["_link_line"], pclink.links()[0]
        assert "모음 edge — 마지막으로 받은 때 20" in line(link) and "남겨 둔" not in line(link)
        gone = {"n": 6, "last": [["x", sha, "20261225-101112"]], "many": "12-25 10:11 에 브랜치 5개가 한꺼번에 없어졌다"}
        assert f"한꺼번에 없어졌다, 그 PC 에서 없어져 남겨 둔 것 6개(x {sha[:10]} …)" in line({**link, "gather": {"edge": {**row, "gone": gone}}})
    finally:
        stop.set()
        t.join()


def test_nobody_gathers_without_another_pc(asked):
    errander(asked, ECHO)
    b = bridge(asked, loopback=True, name="loopback")
    up(b)
    assert "gather" not in b.row() and not os.path.exists(os.path.join(asked.home, "run", "gather"))


@pytest.mark.parametrize("how,why", [("file", "소켓이 아닌 것"), ("folder", "진짜 폴더가 아니다"), ("nolocal", "local forwarding"), ("deny", "permitopen")])
def test_a_window_that_cannot_open_is_told_and_the_link_stays(asked, how, why):
    run = os.path.join(asked.home, "run")
    os.makedirs(run, mode=0o700, exist_ok=True)
    if how == "file":
        os.mkdir(os.path.join(run, "far"), 0o700)
        open(farside.hub_sock("w1"), "w").close()
    elif how == "folder":
        os.symlink(asked.pchome, os.path.join(run, "far"))
    else:
        with open(asked.mode, "w") as f:
            f.write(how)
    b = window(asked)
    up(b)
    wait(lambda: why in b.row()["far"]["why"])
    assert b.row()["state"] == pclink.LINKED and not b.row()["far"]["up"] and drop("a" * 32)[0] == "done"
    with pytest.raises(farside.Away, match=why):
        farside.ask("w1", "ping", {}, timeout=5)
    line = runpy.run_path(os.path.join(WD, "bin", "pc-link"))["_link_line"](pclink.links()[0])
    assert "창구 — 안 닿는다" in line and why in line
    if how == "file":
        assert os.path.isfile(farside.hub_sock("w1"))


def test_a_child_that_could_not_place_the_window_says_why(home, monkeypatch):
    link, _said = linked()
    link.asks.heard({"errand": "up", "code": "", "far": "창구를  못\n놓았다"}, b"")
    monkeypatch.setattr(farpipe, "dial", lambda *a: (_ for _ in ()).throw(farpipe.Cut("x")))
    assert link.far._knock() == (False, "창구를 못 놓았다")


def test_an_old_peer_is_why_there_is_no_window_not_a_cut_link(home, monkeypatch):
    """앞 이음의 까닭이 창구 없이 이은 뒤에도 남지 않는다. sshd 의 거절은 이 이음에서 안 풀리니 드물게 두드린다."""
    link, _said = linked()
    monkeypatch.setattr(link.asks, "_listen", lambda: None)
    link.far.tell(False, "다리가 끊겼다")
    link.mute = True
    link._heard({"ok": True, "link": 1, "version": 8}, b"")
    assert "옛것" in link.far.row["why"] and not link.far.row["up"] and link.far.turn(1.0) == float("inf") and "옛것" in link.far.row["why"]
    link.mute = False
    link._heard({"ok": True, "link": 1, "version": 9, "code": "c0de", "plugin": True}, b"")
    assert link.far.row["why"] == ""
    link.asks.said, link.far.p, link.far.live = "", types.SimpleNamespace(poll=lambda: None), True
    for why, gap in ((pclink.FAR_SHUT, pclink.FAR_SEC), ("다른 까닭", pclink.FAR_BAD_SEC)):
        link.far.knock = threading.Thread(target=int), [(False, why)]
        link.far.knock[0].start()
        link.far.knock[0].join()
        link.far.turn(100.0)
        assert link.far.due == 100.0 + gap
        link.far.knock = None


@pytest.mark.parametrize("kw", [{}, {"feed": True}, {"loopback": True, "feed": True}])
def test_a_link_without_errands_has_no_window(short_dir, monkeypatch, kw):
    home = str(short_dir)
    monkeypatch.setenv("WATCHDOG_HOME", home)
    pclink._make_run()
    link = pclink.Link("w1", "box", **kw)
    assert "-L" not in link.argv("0a0a0a0a") and link.far is None and not os.path.exists(os.path.join(home, "run", "far"))
    link = pclink.Link("w1", "box", errand=True, **{**kw, "feed": False})
    assert "-L" not in link.argv("0a0a0a0a") and link.far.argv().count("-L") == 1


def forwards(argv):
    return [argv[i + 1].partition(":")[::2] for i, x in enumerate(argv) if x == "-R"]


@pytest.mark.parametrize("bind,at", [("192.0.2.7", "192.0.2.7:8097"), ("0.0.0.0", "127.0.0.1:8097"), ("", "127.0.0.1:8097"), ("::", "[::1]:8097"),
                                     ("[::]", "[::1]:8097"), ("fd00::7", "[fd00::7]:8097"), ("localhost", "localhost:8097")])
def test_where_the_console_socket_leads(home, monkeypatch, bind, at):
    monkeypatch.setattr("config.CONSOLE_BIND", bind)
    monkeypatch.setattr("config.CONSOLE_PORT", 8097)
    link = pclink.Link("w1", "box", errand=True)
    link.sure = True
    assert forwards(link.argv("0a0a0a0a")) == [(f"{home}/run/db.0a0a0a0a.sock", f"{home}/run/door.sock"),     # 차례가 계약이다: 콘솔의 것이 맨 끝
                                               (f"{home}/run/preview.0a0a0a0a.sock", at[:-4] + "8100"), (f"{home}/run/console.0a0a0a0a.sock", at)]
    link.dim = True                                     # 미리보기의 소켓을 모르는 짝
    assert [far.rpartition("/")[2] for far, _at in forwards(link.argv("0a0a0a0a"))] == ["db.0a0a0a0a.sock", "console.0a0a0a0a.sock"]
    assert forwards(link.argv("0a0a0a0a", bare=True)) == []
    link.mute = True                                    # 부탁을 모르는 옛 짝은 그 소켓을 안 치운다
    assert len(forwards(link.argv("0a0a0a0a"))) == 1


@pytest.mark.parametrize("kw", [{"loopback": True, "errand": True, "feed": True}, {"loopback": True, "feed": True}, {"feed": True}, {}])
def test_no_console_socket_for_this_pc_or_without_errands(home, kw):
    assert len(forwards(pclink.Link("w1", "box", **kw).argv("0a0a0a0a"))) == 1


CALL = """
import sys, urllib.request
sys.path.insert(0, {wd!r})
import config, owner
o = config.console_opener({url!r})
try:
    print(owner.pc_name(), o.open({url!r} + "/x", timeout=10).read().decode() if o else "없다")
except OSError as e:
    print(owner.pc_name(), e)
"""


def test_a_command_on_the_worker_reaches_the_console(asked):
    """작업자의 명령이 여는 주소는 어디에도 없는 주소다. 답이 오면 다리의 소켓으로 온 것이다. 콘솔이 다른 자리로 다시 떠 그 자리를 적으면 배포가
    적은 것이 그대로여도 다리가 새 자리로 다시 잇는다(이슈 #20912)."""
    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(f"콘솔 {self.headers['Host']}{self.path}".encode())

        def log_message(self, *a):
            pass
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        port = web.server_address[1]
        url = f"http://198.51.100.7:{port}"
        with open(os.path.join(asked.far, "site.toml"), "w", encoding="utf-8") as f:
            f.write(f'[console]\nurl = "{url}"\n')

        def call():
            env = {**asked.env(), "WATCHDOG_HOME": asked.far, "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ""}
            return subprocess.run([sys.executable, "-c", CALL.format(wd=WD, url=url)], env=env, capture_output=True, text=True, timeout=60).stdout.strip()
        assert call() == "없다"                         # 아직 이은 적이 없다
        errander(asked, ECHO)
        same(asked, port)
        b = bridge(asked)
        up(b)
        assert call() == f"w1 콘솔 198.51.100.7:{port}/x"
        more = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=more.serve_forever, daemon=True).start()
        web.shutdown()
        web.server_close()
        web = more
        assert not call().startswith("w1 콘솔")
        with open(os.path.join(asked.home, "run", "console-at.json"), "w", encoding="utf-8") as f:
            json.dump({"url": url, "bind": "127.0.0.1", "port": more.server_address[1]}, f)
        wait(lambda: call() == f"w1 콘솔 198.51.100.7:{port}/x", 30)
        b.p.terminate()
        b.p.wait(10)
        assert call().startswith("w1 ") and "다리가 끊겼다" in call()
    finally:
        web.shutdown()
        web.server_close()


def epoch(text):
    return time.mktime(time.strptime(text, "%Y-%m-%dT%H:%M:%S"))


def test_the_worker_gets_a_permit_and_the_console_knows_when(asked):
    """허가는 5초마다 새로워지고, 관제소가 적은 때는 작업자가 쥔 허가보다 이르지 않다(판 7 이 그때부터 20분을 센다)."""
    errander(asked, ECHO)
    b = bridge(asked)
    first = wait(lambda: permit(asked))
    assert first[0] == _boot() and len(first) == 2 and 0 <= _up() - int(first[1]) <= 3
    wait(lambda: int(permit(asked)[1]) > int(first[1]))
    b.p.send_signal(signal.SIGSTOP)
    time.sleep(0.5)
    with open("/proc/uptime", encoding="ascii") as f:
        asked_at = time.time() - float(f.read().split()[0]) + int(permit(asked)[1])
    assert epoch(b.row()["permit"]) >= asked_at - 0.05 and "permit_why" not in b.row()
    b.p.send_signal(signal.SIGCONT)


def linked(name="w1", **kw):
    """이어진 다리 하나와 짝에게 나간 말. 프로세스는 없다."""
    pclink._make_run()
    link, said = pclink.Link(name, "box", errand=True, **kw), []
    link.linked, link.sure, link.row = True, True, {"name": name, "state": pclink.LINKED, "why": "", "since": ""}
    link._say = lambda row, level=pcagent.OUT_NOW: said.append((row, level))
    if link.code:                                       # 코드가 맞은 뒤다
        c = link.code
        c.want, c.has, c.site, c.hooks, c.conf, c.done = pccode.Want("c0de", "", {}), "c0de", "51te", True, True, True
    return link, said


def test_the_time_is_written_before_the_answer_leaves(home, monkeypatch):
    """적기 앞에 보내면 그 틈에 죽은 다리가 관제소가 모르는 허가를 남긴다. 못 적었으면 답도 안 한다."""
    link, said = linked()
    real, order = pclink._write_json, []
    monkeypatch.setattr(pclink, "_write_json", lambda p, row: (real(p, row), order.append((row["permit"], len(said)))))
    at = time.time()
    link._heard({"permit": 7, "why": "No space\n\ud800 left"}, b"")
    [(when, before)] = order
    assert before == 0 and said == [({"permit": 7}, pcagent.OUT_NOW)] and at <= epoch(when) <= at + 2
    assert json.loads((home / "run" / "link-w1.json").read_text())["permit_why"] == "No space ? left"
    monkeypatch.setattr(pclink, "_write_json", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    link._heard({"permit": 8}, b"")
    assert len(said) == 1
    monkeypatch.setattr(pclink, "_write_json", real)
    link._heard({"permit": 9}, b"")
    assert said[-1][0] == {"permit": 9} and "permit_why" not in json.loads((home / "run" / "link-w1.json").read_text())


def test_who_gets_no_answer(home):
    link, said = linked()
    for n in (True, None, "1", [1]):
        link._heard({"permit": n}, b"")
    link.linked = False
    link._heard({"permit": 1}, b"")
    link.linked = True
    owner.write(False, 5, "lg")                          # 관제소가 옮겨 갔다 — 다음 맥박 앞이라도 허가를 안 준다
    with pytest.raises(pclink._End):
        link._heard({"permit": 1}, b"")
    plain = pclink.Link("w2", "box")
    plain.linked, plain._say = True, lambda *a: said.append(a)
    plain._heard({"permit": 1}, b"")
    assert said == [] and not link.permit and not plain.permit


def test_the_time_outlives_the_bridge(asked):
    """배포가 다리를 다시 띄우는 사이에 닿지 않게 된 작업자도 마지막 허가부터 센다."""
    errander(asked, ECHO)
    b = bridge(asked)
    wait(lambda: b.row().get("permit"))
    b.p.terminate()
    b.p.wait(10)
    was, path = b.row()["permit"], os.path.join(asked.home, "run", "link-w1.json")
    with open(asked.mode, "w", encoding="utf-8") as f:
        f.write("refused")
    b = bridge(asked)
    b.until(pclink.CUT, "Connection refused")
    assert b.row()["permit"] == was
    b.p.kill()
    b.p.wait()
    with open(path, "w", encoding="utf-8") as f:        # 짝이 한 번도 못 적었으면 그 PC 의 세션은 안 선다 — 그 까닭도 이어진다
        json.dump({"state": "", "why": "", "permit": was, "permit_why": "Permission denied"}, f)
    b = bridge(asked)
    b.until(pclink.CUT, "Connection refused")
    assert (b.row()["permit"], b.row()["permit_why"]) == (was, "Permission denied")
    b.p.kill()
    b.p.wait()
    with open(path, "w", encoding="utf-8") as f:
        f.write("{")                                    # 못 읽는 것은 「준 적이 없다」가 아니다. 지금부터 센다
    at = time.time()
    b = bridge(asked)
    b.until(pclink.CUT, "Connection refused")
    assert epoch(b.row()["permit"]) >= at


def awake():
    """켜진 뒤 깨어 있던 초. `/proc/uptime` 은 잠든 시간도 센다."""
    return time.clock_gettime(time.CLOCK_MONOTONIC)


def test_the_age_of_a_permit_does_not_follow_the_wall_clock(home, monkeypatch):
    link, _said = linked()
    link._heard({"permit": 7}, b"")
    row = json.loads((home / "run" / "link-w1.json").read_text())
    assert row["permit_boot"] == _boot() and -1 <= row["permit_up"] - awake() <= 1 and pclink.permit_age(row) == 0
    up = 5000
    monkeypatch.setattr(pcagent, "_uptime", lambda: 90000)          # 하루를 잤다
    monkeypatch.setattr(time, "clock_gettime", lambda clock: {time.CLOCK_MONOTONIC: up}[clock])
    row["permit_up"] = 4000
    monkeypatch.setattr(time, "time", lambda real=time.time: real() + 86400)
    assert pclink.permit_age(row) == 1000                           # 벽시계가 하루 뛰었다
    assert pclink.permit_age({**row, "permit_boot": "앞의 부팅"}) == up       # 이 PC 가 켜진 뒤만 센다
    old = {"permit": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 300))}
    assert 299 <= pclink.permit_age(old) <= 301 and pclink.permit_age({"permit": "2020-01-01T00:00:00"}) == up
    assert pclink.permit_age({}) is None


def test_a_permit_that_cannot_be_read_is_not_a_permit_never_given(home):
    """「준 적이 없다」로 읽으면 도는 세션을 옮긴다. 값이 아니라 예외라 잘못 읽을 수 없다."""
    fd = neighbor(home, "w1", permit="2026-12-26T10:00:00")
    path = home / "run" / "link-w1.json"
    [row] = pclink.links()
    assert pclink.permit_age(row) >= 0 and "unread" not in row
    for broken in ("{", "[]", ""):
        path.write_text(broken)
        [row] = pclink.links()
        with pytest.raises(pclink.PermitUnread):
            pclink.permit_age(row)
    with pytest.raises(pclink.PermitUnread):
        pclink.permit_age({"permit": "어제"})
    path.write_text(json.dumps({"state": pclink.LINKED}))
    assert pclink.permit_age(pclink.links()[0]) is None
    os.close(fd)


def test_the_next_bridge_takes_over_when_the_permit_was_given(home):
    link, _said = linked()
    link._heard({"permit": 7}, b"")
    path = home / "run" / "link-w1.json"
    row = json.loads(path.read_text())
    path.write_text(json.dumps({**row, "permit_boot": "b", "permit_up": 7}))
    after = pclink.Link("w1", "box", errand=True)
    after._granted()
    assert (after.permit, after.permit_boot, after.permit_up) == (row["permit"], "b", 7)
    path.write_text(json.dumps({"permit": row["permit"]}))          # 앞 판의 다리가 적은 것
    after = pclink.Link("w1", "box", errand=True)
    after._granted()
    after.tell(pclink.CUT)
    assert after.permit == row["permit"] and "permit_boot" not in json.loads(path.read_text())
    path.write_text("{")
    after._granted()
    assert after.permit_boot == _boot() and after.permit_up >= int(awake())


def test_a_worker_whose_agent_asks_no_permit_is_not_counted(monkeypatch):
    """옛 짝의 세션은 허가를 안 본다. 앞의 때가 남으면 판 7 이 도는 세션을 끊긴 것으로 센다."""
    f = Far(more=NINE)
    try:
        monkeypatch.setenv("WATCHDOG_HOME", f.home)
        f.owner(f.home, True, 1)
        f.owner(f.far, False, 1)
        for d in (f.home, f.far):
            os.mkdir(os.path.join(d, "run"), 0o700)
        with open(os.path.join(f.home, "run", "link-w1.json"), "w", encoding="utf-8") as fh:
            json.dump({"state": "", "why": "", "permit": "2026-12-25T00:00:00"}, fh)
        b = bridge(f)
        b.until(pclink.LINKED)
        time.sleep(1)
        assert "permit" not in b.row() and permit(f) is None
    finally:
        f.close()


def test_a_cut_off_session_waits_and_goes_on(asked):
    """두 반을 잇는다: 진짜 다리가 적은 허가를 진짜 훅이 읽는다."""
    errander(asked, ECHO)
    env = {**asked.env(), "WATCHDOG_HOME": asked.far, "CLAUDE_CODE_SESSION_ID": SID, "CLAUDE_JOB_DIR": os.path.join(asked.d, "job")}
    env.pop("WATCHDOG_SESSION_CTL", None)

    def tool():
        p = asked.spawn(["bash", os.path.join(HOOKS, "session-stop-gate.sh")], stderr=subprocess.PIPE, env=env)
        with contextlib.suppress(BrokenPipeError):          # 안 서는 훅은 표준 입력을 안 읽고 끝난다
            p.stdin.write(json.dumps(DATA).encode())
            p.stdin.flush()
        with contextlib.suppress(BrokenPipeError):
            p.stdin.close()
        return p

    def passed(p):
        assert (p.wait(20), p.stdout.read(), p.stderr.read()) == (0, b"", b"")
    b = bridge(asked)
    boot, at = wait(lambda: permit(asked))
    passed(tool())
    b.p.terminate()
    b.p.wait(10)
    wait(lambda: not asked.living())
    passed(tool())                                      # 배포가 다리를 다시 띄우는 만큼의 틈에는 안 선다
    with open(os.path.join(asked.far, "run", "work-permit"), "w", encoding="utf-8") as f:
        f.write(f"{boot} {int(at) - 600}\n")
    held = tool()
    with pytest.raises(subprocess.TimeoutExpired):
        held.wait(2.5)
    bridge(asked)
    passed(held)
    assert int(permit(asked)[1]) >= int(at)


def test_twenty_callers_each_get_their_own(asked):
    errander(asked, """up()
lock = threading.Lock()
def one(head):
    time.sleep(0.3)
    with lock:
        end(head, json.dumps({"id": head["id"]}).encode())
def hear(head, tail):
    threading.Thread(target=one, args=(head,)).start()
""")
    b = bridge(asked)
    up(b)
    ids = [f"{i:032x}" for i in range(20)]
    at = time.monotonic()
    got = together(*[lambda i=i: drop(i) for i in ids])()
    assert got == [("done", {"id": i}) for i in ids] and time.monotonic() - at < 5
    assert together(lambda: drop(NEWS[0]), lambda: drop(NEWS[0]))() == [("done", {"id": NEWS[0]})] * 2       # 같은 번호를 기다리는 모두에게


def test_no_child_means_not_sent(asked):
    """코드가 없는 짝 — 곧바로 까닭을 단 거절이다. 코드가 오면 되고, 까닭은 남는다."""
    b = bridge(asked)
    wait(lambda: "관제소 코드" in b.row().get("errand", {}).get("why", ""))
    at = time.monotonic()
    code, why = drop(NEWS[0])
    assert code == "away" and "관제소 코드" in why and time.monotonic() - at < 1
    with pytest.raises(errand.Unsure):
        errand.ask_what("w1", NEWS[0])
    errander(asked, ECHO)
    up(b)
    assert drop(NEWS[1])[0] == "done" and "관제소 코드" in b.row()["errand"]["why"] and b.row()["errand"]["at"]


@pytest.mark.parametrize("how", ["sshd", "bridge", "term"])
def test_not_sent_and_not_known_are_told_apart(asked, how):
    """저쪽이 안 읽는 동안 큰 것 하나는 나가다 멈추고 작은 것은 그 뒤에 섰다. 끊기면 앞엣것은 「모른다」, 뒤엣것은 「안 했다」다."""
    errander(asked, ECHO)
    b = bridge(asked)
    up(b)
    [sshd] = asked.ends("sshd-session")
    os.kill(sshd, signal.SIGSTOP)
    big = together(lambda: drop(NEWS[0], pad="x" * 3_000_000))
    wait(lambda: b.row()["errand"]["running"] == 1)
    small = together(lambda: drop(NEWS[1]), lambda: drop(NEWS[2]))
    wait(lambda: b.row()["errand"]["running"] == 3)
    if how == "sshd":
        os.kill(sshd, signal.SIGKILL)
    else:
        b.p.terminate() if how == "term" else b.p.kill()
    if how == "bridge":                                 # 다리가 통째로 죽으면 가를 이가 없다 — 모두 「모른다」다
        assert [x[0] for x in big() + small()] == ["unsure"] * 3
        return
    assert [x[0] for x in big() + small()] == ["unsure", "away", "away"]
    assert asked.fed("e-heard") == []


def test_a_child_that_changes_leaves_its_errands_unknown(asked):
    errander(asked, "up()\ndef hear(head, tail):\n    os._exit(3) if turns() == 1 else end(head)")
    b = bridge(asked)
    up(b)
    code, why = drop(NEWS[0])
    assert code == "unsure" and "됐는지 모른다" in why
    wait(lambda: "종료 코드 3" in b.row()["errand"]["why"])
    up(b)
    assert drop(NEWS[1])[0] == "done" and [h["id"] for h, _ in asked.fed("e-heard")] == list(NEWS[:2])      # 앞엣것을 다시 안 보냈다
    assert len(asked.calls()) == 1


def test_the_caller_may_leave_first(asked):
    errander(asked, "up()\ndef hear(head, tail):\n    time.sleep(1)\n    end(head)\n    note('e-done', head['id'])")
    b = bridge(asked)
    up(b)
    assert drop(NEWS[0], timeout=0.3)[0] == "unsure"
    assert wait(lambda: asked.fed("e-done")) == [NEWS[0]]
    wait(lambda: b.row()["errand"]["running"] == 0)
    assert drop(NEWS[1])[0] == "done"


def test_a_dead_bridge_leaves_a_socket_and_the_next_one_replaces_it(asked):
    errander(asked, ECHO)
    a = bridge(asked)
    up(a)
    sock = os.path.join(asked.home, "run", "ask", "w1.sock")
    a.p.kill()
    a.p.wait()
    assert os.path.exists(sock) and drop(NEWS[0])[0] == "away"
    first = os.stat(sock).st_ino
    b = bridge(asked)
    wait(lambda: b.row()["pid"] == b.p.pid and up(b))
    assert os.stat(sock).st_ino != first and drop(NEWS[1])[0] == "done" and os.listdir(os.path.dirname(sock)) == ["w1.sock"]


@pytest.mark.parametrize("what", ["file", "link", "folder"])
def test_a_place_that_is_not_ours_is_told_and_the_link_stays(asked, what):
    d, away = os.path.join(asked.home, "run", "ask"), os.path.join(asked.d, "away")
    if what == "folder":
        os.mkdir(away)
        os.symlink(away, d)
    else:
        os.mkdir(d)
        os.symlink(away, os.path.join(d, "w1.sock")) if what == "link" else open(os.path.join(d, "w1.sock"), "w").close()
    asked.door()
    errander(asked, ECHO)
    b = bridge(asked)
    wait(lambda: "들을 자리" in b.row().get("errand", {}).get("why", ""))
    assert b.row()["state"] == pclink.LINKED and ask(asked.far) == b"PING" and drop(NEWS[0])[0] == "away"
    assert (os.listdir(away) == []) if what == "folder" else os.path.lexists(os.path.join(d, "w1.sock"))


def test_the_answer_comes_within_a_second_while_the_mirror_pours(asked):
    asked.feeder("go = os.path.join(D, 'go')\nwhile not os.path.exists(go): time.sleep(0.01)\n"
                 "for i in range(80):\n    send({'feed': 'add', 'f': 'projects/p/a.jsonl', 'at': i * 65536, 'mtime': 1}, b'x' * 65536)\nnote('done', '1')\n")
    errander(asked, ECHO)
    b = bridge(asked, feed=True, const={"QUIET_SEC": 2})
    up(b)
    path = os.path.join(asked.home, "mirror", "w1", "projects", "p", "a.jsonl")
    size = lambda: os.path.getsize(path) if os.path.exists(path) else 0         # noqa: E731
    open(os.path.join(asked.d, "code", "go"), "w").close()
    took, during = [], 0
    while size() < 80 * 65536:
        n, at = size(), time.monotonic()
        assert drop(f"{len(took):032x}")[0] == "done"
        took.append(time.monotonic() - at)
        during += 0 < n < 80 * 65536
    print(f"부탁 {len(took)}번(쏟는 가운데 {during}번), 가장 오래 {max(took) * 1000:.0f}ms")
    assert during and max(took) < 1 and len(asked.calls()) == 1


def rss(pid):
    with open(f"/proc/{pid}/status") as f:
        return int(next(x for x in f if x.startswith("VmRSS")).split()[1]) >> 10


def test_big_values_wait_outside_when_the_child_does_not_read(asked, monkeypatch):
    """16MB 열이 함께 왔는데 자식이 멎어 있다. 둘만 받아 두고 나머지는 부르는 쪽의 관에서 기다린다 — 맥박과 거울은 그대로 간다."""
    asked.feeder("while True:\n    " + LIVE + "    time.sleep(0.1)\n")
    asked.door()
    errander(asked, ECHO + "os.kill(os.getpid(), 19)\n")
    b = bridge(asked, feed=True, const={"QUIET_SEC": 2}, stale=1.5)
    up(b)
    before, peak = [rss(p) for p in (b.p.pid, asked.agents()[0])], [0, 0]
    end = together(*[lambda i=i: drop(f"{i:032x}", pad="x" * (16 << 20), timeout=4) for i in range(10)])
    until = time.monotonic() + 4
    while time.monotonic() < until:
        peak = [max(a, rss(p)) for a, p in zip(peak, (b.p.pid, asked.agents()[0]))]
        time.sleep(0.05)
    got = [x[0] for x in end()]
    print("다리와 짝의 메모리(MB)", before, "→", peak, got)
    assert set(got) == {"away", "unsure"} and got.count("unsure") <= 3
    assert all(p - a < 220 for a, p in zip(before, peak))
    row = b.row()
    assert len(asked.calls()) == 1 and row["mirror"]["why"] == "" and ask(asked.far) == b"PING"


def test_a_small_errand_passes_the_waiting_big_ones(asked):
    errander(asked, "up()\nseen = 0\ndef hear(head, tail):\n    global seen\n    seen += 1\n    len(tail) > 1 << 20 or end(head)\n")
    b = bridge(asked)
    up(b)
    end = together(*[lambda i=i: drop(f"{i:032x}", pad="x" * (16 << 20), timeout=6) for i in range(5)])
    wait(lambda: b.row()["errand"]["running"] == 2)
    at = time.monotonic()
    assert drop(NEWS[0])[0] == "done" and time.monotonic() - at < 2
    assert sorted(x[0] for x in end()) == ["away"] * 3 + ["unsure"] * 2


def test_a_waiting_big_errand_is_not_overtaken_by_a_smaller_one(home):
    """덜 큰 것이 이어지면 앞에 선 큰 것이 끝내 자리를 못 잡는다."""
    asks = pclink.Link("w1", "box", errand=True).asks
    asks._watch = lambda c: None

    def come(mb):
        c = pclink._Caller(None, 0.0)
        asks.calls[c], c.frames.head = None, {"len": mb << 20}
        asks._reserve(c)
        return c
    first, big, less = come(40), come(16), come(4)
    assert [c.paused for c in (first, big, less)] == [False, True, True]
    del asks.calls[first]
    asks.turn(0.0)
    assert not big.paused and not less.paused


def test_callers_that_stand_still_lose_their_seats(asked):
    """말을 안 하는 이음, 자리를 못 잡는 큰 부탁, 답을 안 읽는 이음. 시한이 없으면 그런 것들이 자리를 다 쥐어 아무 부탁도 못 간다."""
    errander(asked, """up()
def hear(head, tail):
    len(tail) > 1 << 20 or end(head, b"x" * 900000 if head["id"][0] == "9" else b"{}")
""")
    b = bridge(asked, const={"ASK_CALLERS": 3, "ASK_READ_SEC": 2, "ASK_SEND_SEC": 1})
    up(b)
    sock = os.path.join(asked.home, "run", "ask", "w1.sock")
    with contextlib.ExitStack() as held:
        for _ in range(3):
            held.enter_context(socket.socket(socket.AF_UNIX)).connect(sock)
        assert drop(NEWS[0])[0] == "done"
        for i in range(3):
            s = held.enter_context(socket.socket(socket.AF_UNIX))
            s.connect(sock)
            s.sendall(json.dumps({"errand": "do", "id": "9" * 31 + str(i), "name": "mark", "v": 1, "len": 2}).encode() + b"\n{}")
        time.sleep(0.3)
        assert drop(NEWS[1])[0] == "done"
    end = together(*[lambda i=i: drop(f"{i:032x}", pad="x" * (16 << 20), timeout=8) for i in range(3)])
    got = sorted(end())
    assert [x[0] for x in got] == ["away", "unsure", "unsure"] and "밀려" in got[0][1]


def test_callers_in_line_hear_not_done_when_the_link_dies(asked):
    """줄에 선 부탁은 부르는 쪽에서는 다 보낸 것이다. 답 없이 닫으면 안 한 것을 「모른다」로 듣는다."""
    errander(asked, "up()\ndef hear(head, tail):\n    pass\n")
    b = bridge(asked, const={"ASK_CALLERS": 1})
    up(b)
    with socket.socket(socket.AF_UNIX) as idle:
        idle.connect(os.path.join(asked.home, "run", "ask", "w1.sock"))
        end = together(*[lambda i=i: drop(NEWS[i]) for i in range(2)])
        time.sleep(0.5)
        [sshd] = asked.ends("sshd-session")
        os.kill(sshd, signal.SIGKILL)
        assert [x[0] for x in end()] == ["away"] * 2 and asked.fed("e-heard") == []


@pytest.mark.parametrize("code", ["\ud800", "../x", "a" * 65, 7, ["a"], None])
def test_a_code_that_is_no_print_is_refused_and_the_link_stays(home, code):
    link = linked()[0]
    link._heard({"errand": "up", "code": code}, b"")
    row = json.loads((home / "run" / "link-w1.json").read_text())["errand"]
    assert (row["up"], row["code"]) == (False, "") and "지문" in row["why"] and not link.asks.up
    link._heard({"errand": "up", "code": "c0de", "site": "51te"}, b"")
    assert link.asks.up and link.asks.row["code"] == "c0de"
    link._heard({"errand": "up"}, b"")                   # 작업자에서는 빈 글도 다른 코드다
    assert not link.asks.up and link.asks.no.startswith("코드가 다르다")
    here = linked("loopback", loopback=True)[0]
    here._heard({"errand": "up"}, b"")
    assert here.asks.up and here.asks.row["code"] == "" and here.code is None


def test_a_place_too_long_to_reach_is_told(tmp_path, monkeypatch):
    """묶을 때의 이름이 끝 이름보다 짧으면 묶기만 되고 아무도 못 붙는다."""
    base = str(tmp_path / "h")
    base += "h" * (106 - len(base) - len("/run/ask/.w1"))
    monkeypatch.setenv("WATCHDOG_HOME", base)
    pclink._make_run()
    asks = pclink.Link("w1", "box", errand=True).asks
    assert len(asks.path) > 107
    asks.open()
    assert asks.ear is None and "자리를 못 놓았다" in asks.row["why"]


def test_more_callers_than_seats_wait_in_line(asked):
    """자리보다 많이 와도 다리가 헛돌지 않고, 자리가 나면 차례로 받는다."""
    errander(asked, ECHO)
    b = bridge(asked, const={"ASK_CALLERS": 3})
    up(b)
    sock = os.path.join(asked.home, "run", "ask", "w1.sock")
    idle = [socket.socket(socket.AF_UNIX) for _ in range(5)]
    try:
        for s in idle:
            s.connect(sock)
        end = together(lambda: drop(NEWS[0]))
        time.sleep(0.3)
        ticks = lambda: sum(int(x) for x in open(f"/proc/{b.p.pid}/stat").read().rpartition(")")[2].split()[11:13])      # noqa: E731
        before = ticks()
        time.sleep(1)
        assert ticks() - before < 30 and asked.fed("e-heard") == []
        for s in idle:
            s.close()
        assert end()[0][0] == "done"
    finally:
        for s in idle:
            s.close()


@pytest.mark.parametrize("raw", [b"hello\n", b'{"errand": "do"}\n', b'{"errand": "do", "id": "../x", "len": 2}\n{}', b'{"errand": "end", "id": "' + b"1" * 32 + b'"}\n',
                                 b'{"errand": "do", "id": "' + b"1" * 32 + b'", "len": 99999999999}\n', b"x" * 100000,
                                 b'{"errand": "do", "id": "' + b"1" * 32 + b'", "name": "' + b"n" * 9000 + b'"}\n'])
def test_a_wrong_word_reaches_nobody(asked, raw):
    errander(asked, ECHO)
    b = bridge(asked)
    up(b)
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5)
        s.connect(os.path.join(asked.home, "run", "ask", "w1.sock"))
        with contextlib.suppress(OSError):
            s.sendall(raw)
        with contextlib.suppress(ConnectionResetError):
            assert s.recv(100) == b""
    assert drop(NEWS[0])[0] == "done" and len(asked.fed("e-heard")) == 1 and len(asked.calls()) == 1


NINE = ASKED + ("import re\npcagent.AGENT_VERSION = 9\npcagent._LINK_ERRAND_RE = re.compile('(?!)')\n"
                "pcagent._LINK_SOCK_RE = re.compile(r'db\\.[0-9a-f]{8,16}\\.sock')\n")


@pytest.mark.parametrize("more,words,mirror", [(NINE, ["errand=w1", "feed=w1"], True), (NINE + OLD, ["errand=w1", "feed=w1", ""], False)])
def test_an_old_agent_is_linked_without_errands(more, words, mirror, monkeypatch):
    f = Far(more=more)
    try:
        monkeypatch.setenv("WATCHDOG_HOME", f.home)
        f.owner(f.home, True, 1)
        f.owner(f.far, False, 1)
        os.mkdir(os.path.join(f.far, "run"), 0o700)
        f.door()
        f.feeder(LIVE)
        errander(f, ECHO)
        b = bridge(f, feed=True)
        b.until(pclink.LINKED)
        wait(lambda: "새것으로 바꿔야" in b.row().get("errand", {}).get("why", ""))
        old = f"판 {8 if words[-1] == '' else 9}"
        code, why = wait(lambda: (x := drop(NEWS[0])) and old in x[1] and x)       # 까닭을 적고 나서 소켓을 놓는다 — 그 틈에는 「닿지 않아」다
        assert ask(f.far) == b"PING" and code == "away"
        assert [c[-1].split()[-1] if "=" in c[-1] else "" for c in f.calls()] == words
        if mirror:
            wait(lambda: b.row()["mirror"]["live"])
        else:
            assert "판 8" in b.row()["mirror"]["why"]
        [sshd] = f.ends("sshd-session")
        os.kill(sshd, signal.SIGKILL)
        wait(lambda: len(f.calls()) > len(words))       # 그사이 새것이 됐을 수 있어 다시 물어본다
        assert f.calls()[len(words)][-1].endswith(" errand=w1") and f.fed("e-pids") == []
        wait(lambda: len(f.calls()) >= 2 * len(words))
        b.until(pclink.LINKED)
        left = [x for x in os.listdir(os.path.join(f.far, "run")) if x.startswith("console.")]
        assert len(left) == 1, left                     # 다시 물어볼 때마다 치울 이가 없는 소켓이 쌓이지 않는다
    finally:
        f.close()


TEN = ASKED + ("import re\npcagent.AGENT_VERSION = 10\npcagent._LINK_SOCK_RE = re.compile(r'(db|console)\\.[0-9a-f]{8,16}\\.sock')\n"
               "_all = pcagent._socks\npcagent._socks = lambda *a: {k: v for k, v in _all(*a).items() if k != 'preview'}\n")


def test_an_agent_that_does_not_know_the_preview_socket(monkeypatch):
    """판 10 의 짝과도 그대로 이어지고 부탁이 된다. 모르는 소켓은 안 치우니 두 번째 이음부터 안 넘긴다."""
    f = Far(more=TEN + SAME)
    try:
        same(f)
        monkeypatch.setenv("WATCHDOG_HOME", f.home)
        f.owner(f.home, True, 1)
        f.owner(f.far, False, 1)
        os.mkdir(os.path.join(f.far, "run"), 0o700)
        errander(f, ECHO)
        b = bridge(f)
        b.until(pclink.LINKED)

        def runs():
            return {x for x in os.listdir(os.path.join(f.far, "run")) if x.startswith(("console.", "preview."))}
        first = runs()
        assert len([x for x in first if x.startswith("preview.")]) == 1 and "preview.sock" not in first and "console.sock" in first
        for sshd in f.ends("sshd-session"):             # 창구의 ssh 가 막 붙었으면 둘이다
            os.kill(sshd, signal.SIGKILL)
        up(b)
        assert {x for x in runs() if x.startswith("preview.")} == {x for x in first if x.startswith("preview.")}
    finally:
        f.close()


def test_an_old_agent_that_became_new_gets_errands(monkeypatch):
    """옛 짝에게는 콘솔의 소켓 없이 물어본다. 그 물음을 새 짝이 받으면 소켓을 넘겨 다시 잇는다."""
    f, new = Far(more=NINE), Far(more=ASKED + SAME)
    try:
        same(f)
        monkeypatch.setenv("WATCHDOG_HOME", f.home)
        f.owner(f.home, True, 1)
        f.owner(f.far, False, 1)
        os.mkdir(os.path.join(f.far, "run"), 0o700)
        errander(f, ECHO)
        b = bridge(f)
        b.until(pclink.LINKED)
        with open(os.path.join(new.d, "agent.py"), encoding="utf-8") as fh:
            text = fh.read().replace(new.d, f.d)
        with open(os.path.join(f.d, "agent.py"), "w", encoding="utf-8") as fh:
            fh.write(text)
        [sshd] = f.ends("sshd-session")
        os.kill(sshd, signal.SIGKILL)
        up(b)
        assert os.path.lexists(os.path.join(f.far, "run", "console.sock"))
    finally:
        f.close()
        new.close()


def test_the_real_errand_child(monkeypatch):
    """진짜 `errand.py` 로 첨부 하나를 loopback 다리 너머에 놓는다. 끝난 부탁의 답은 다시 물어도 같다."""
    far = Far(more="os.umask(0o022)")                   # 가짜 sshd 의 umask 를 물려받으면 폴더를 못 연다
    try:
        monkeypatch.setenv("WATCHDOG_HOME", far.home)
        b = Bridge(far, errand=True, name="loopback")
        up(b)
        data = os.urandom(300000)
        args = {"path": "7/9", "off": 0, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "data": base64.b64encode(data).decode()}
        placed = {"done": True, "at": len(data), "file": os.path.join(far.home, "files", "7/9")}
        assert errand.call("loopback", "put", args, id=NEWS[0]) == placed
        assert errand.ask_what("loopback", NEWS[0]) == ("done", placed)
        assert errand.ask_what("loopback", NEWS[1]) == ("none", {})
        found = [os.path.join(d, n) for d, _, names in os.walk(far.home) for n in names if n == "9"]
        assert len(found) == 1 and open(found[0], "rb").read() == data
        with pytest.raises(errand.Refused) as e:
            errand.call("loopback", "put", {**args, "path": "../9"}, id=NEWS[2])
        assert e.value.code == "args"
        b.p.terminate()
        assert b.p.wait(10) == 0
        wait(lambda: not far.living())
    finally:
        far.close()


# ── 코드 맞추기 ────────────────────────────────────────────────────────────

SHIP = """up(os.path.basename(D)[5:])
def hear(head, tail):
    say({"errand": "got", "id": head["id"]})
    until = time.monotonic() + 60
    while head["id"] == "9" * 32 and not os.path.exists(os.path.join(D, "go")) and time.monotonic() < until:
        time.sleep(0.05)
    note("did", D)
    end(head, json.dumps({"at": D}).encode())
"""
SECRET = "tok-" + "5e1f" * 8


class Works:
    """코드가 하나도 없는 작업자 w1 과 그 다리. 짝은 `<PC 쪽 자리>/pcagent.py` 로 깔린 꼴이고 홈은 임시 폴더다."""

    def __init__(self, monkeypatch, more=""):
        self.f = f = Far(more=PLACED + "os.umask(0o022)\n" + more)
        monkeypatch.setenv("WATCHDOG_HOME", f.home)
        f.owner(f.home, True, 1)
        f.owner(f.far, False, 1)
        f.door()
        os.mkdir(os.path.join(f.far, "run"), 0o700)
        with open(os.path.join(f.home, "token"), "w", encoding="utf-8") as fh:
            fh.write(SECRET + "\n")
        self.top, self.said = os.path.join(f.pchome, ".local/share/watchdog-pc"), os.path.join(f.d, "bridge.out")
        self.dep = os.path.join(f.d, "dep")             # 배포 사본인 셈 치는 폴더

    def ship(self, mark, how=SHIP, plugin="echo x >> $HOME/plug\n", data=None, port=8097, url="http://192.0.2.7:8097", **more):
        """배포가 보낼 것을 새로 적는다 → 지문. 묶음은 작은 것이고 부탁의 자식은 가짜다."""
        rows = {**{n: (t.encode(), False) for n, t in {"errand.py": ERRAND, "e-how": how, "feeder.py": FEEDER, "mark": mark, "plugin-register.sh": plugin}.items()},
                "bin/watchdog": (b"#!/bin/sh\n", True), **more}
        code, d = print_of(rows), os.path.join(self.f.home, "run", "pc-code")
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(os.path.dirname(d), 0o700)
        with open(os.path.join(d, code + ".tgz"), "wb") as fh:
            fh.write(pack(rows) if data is None else data)
        os.makedirs(self.dep, exist_ok=True)
        with open(os.path.join(self.dep, "errand.py"), "w", encoding="utf-8") as fh:
            fh.write(mark)
        with open(os.path.join(d, "want.new"), "w", encoding="utf-8") as fh:
            json.dump({"code": code, "facts": {"url": url, "bind": "192.0.2.7", "port": port}, "deploy": self.dep, "src": WD,
                       "mark": pccode.placed(self.dep, WD)}, fh)
        os.replace(os.path.join(d, "want.new"), os.path.join(d, "want.json"))
        return code

    def bridge(self, sec=None, gap=0.3, const=None, **kw):
        out = open(self.said, "ab")
        with out:
            return bridge(self.f, const={"CODE_SEC": {**pclink.CODE_SEC, **(sec or {})}, "CODE_GAP_SEC": gap, "CODE_SAME_SEC": 0.5, **(const or {})}, out=out, **kw)

    def words(self):
        return [c[-1].split()[0] for c in self.f.calls(".code")]

    def text(self):
        with open(self.said, encoding="utf-8") as fh:
            return fh.read()


@pytest.fixture
def works(monkeypatch):
    made = []

    def make(more=""):
        made.append(Works(monkeypatch, more))
        return made[-1]
    yield make
    for w in made:
        if os.path.exists(w.said):
            print("다리의 말:", w.text()[-3000:])           # 졌을 때만 보인다
        w.f.close()


def coded(b, code):
    """그 코드로 부탁을 받고 걸음이 다 끝날 때까지 → 상태."""
    return wait(lambda: (r := b.row()).get("code", {}).get("at") == code and not r["code"]["now"] and r["errand"]["up"] and r)


def stuck(b, why):
    return wait(lambda: (r := b.row()).get("code") and why in r["code"]["why"] and why in r["errand"]["why"] and r)


def test_a_worker_without_code_gets_all_of_it(works):
    w = works()
    code = w.ship("one")
    b = w.bridge()
    row = coded(b, code)
    assert row["code"] == {"at": code, "now": "", "why": "", "note": ""} and row["errand"]["code"] == code
    assert w.words() == ["code-conf", "code-put", "code-plugin"]
    assert drop(NEWS[0]) == ("done", {"at": os.path.join(w.top, "code-" + code)})
    with open(os.path.join(w.f.far, "site.toml"), encoding="utf-8") as f:
        site = f.read()
    assert site.startswith(pcagent.CODE_SITE_HEAD + "\n") and 'url = "http://192.0.2.7:8097"' in site
    with open(os.path.join(w.f.far, "token"), encoding="utf-8") as f:
        assert f.read() == SECRET + "\n"
    assert os.readlink(os.path.join(w.f.pchome, ".local/bin/watchdog")) == os.path.join(w.top, "code/bin/watchdog")
    # 토큰은 두 PC 의 토큰 파일에만 있다. 인자, 다리의 말, 상태 파일, 가짜 ssh 의 기록 어디에도 없다
    b.p.terminate()
    assert b.p.wait(10) == 0
    out = b.p.stdout.read().decode()
    holds = []
    for d, _, names in os.walk(w.f.d):
        for n in names:
            with contextlib.suppress(OSError), open(os.path.join(d, n), "rb") as f:
                if SECRET.encode() in f.read():
                    holds.append(os.path.join(d, n))
    assert sorted(holds) == sorted([os.path.join(w.f.home, "token"), os.path.join(w.f.far, "token")]) and SECRET not in out and f"코드: {code[:8]} 을 놓았다" in out


def test_the_same_code_is_not_sent_again(works):
    w = works()
    code = w.ship("one")
    b = w.bridge()
    coded(b, code)
    b.p.terminate()
    b.p.wait(10)
    coded(w.bridge(), code)
    assert w.words() == ["code-conf", "code-put", "code-plugin", "code-conf", "code-plugin"]


def test_a_changed_token_goes_once(works):
    """관제소의 토큰만 바뀌었다(`watchdog door rotate`). 이어진 채로 `conf` 만 한 번 더 간다. 지문은 어디에도 안 적힌다."""
    w = works()
    code = w.ship("one")
    b = w.bridge()
    coded(b, code)
    new, far = "tok-" + "0a9b" * 8, os.path.join(w.f.far, "token")
    with open(os.path.join(w.f.home, "token.new"), "w", encoding="utf-8") as fh:
        fh.write(new + "\n")
    os.replace(os.path.join(w.f.home, "token.new"), os.path.join(w.f.home, "token"))
    wait(lambda: open(far, encoding="utf-8").read() == new + "\n", 20)
    row = coded(b, code)
    assert row["code"]["why"] == "" and drop(NEWS[0])[0] == "done"
    time.sleep(1.5)                                     # 다시 보는 틈(0.5초)이 세 번 지난다
    assert w.words() == ["code-conf", "code-put", "code-plugin", "code-conf"] and len(w.f.calls()) == 1
    b.p.terminate()
    b.p.wait(10)
    prints = [hashlib.sha256(t.encode()).hexdigest()[:16] for t in (SECRET, new)]
    for d, _, names in os.walk(w.f.d):
        for n in names:
            with contextlib.suppress(OSError), open(os.path.join(d, n), "rb") as f:
                raw = f.read()
                ok = not any(p.encode() in raw for p in prints) and (new.encode() not in raw or n == "token")
                assert ok, os.path.join(d, n)


def test_a_deploy_while_linked_moves_the_worker(works):
    """다리는 그대로인데 보낼 것이 바뀌었다. 돌던 부탁은 옛 폴더에서 끝나고 다음 것은 새 폴더에서 돈다. 바뀌는 사이의 것은 「안 했다」다."""
    w = works()
    one = w.ship("one")
    b = w.bridge()
    coded(b, one)
    long = together(lambda: drop("9" * 32, timeout=60))         # `go` 가 놓일 때까지 안 끝난다 — 시간으로 재면 바쁜 머신에서 코드가 바뀌기 전에 끝난다
    wait(lambda: b.row()["errand"]["running"] == 1)
    two = w.ship("two")
    code, why = wait(lambda: (x := drop(os.urandom(16).hex()))[0] == "away" and x)
    assert "코드가 다르다" in why
    coded(b, two)
    assert drop(NEWS[1]) == ("done", {"at": os.path.join(w.top, "code-" + two)})
    assert long()[0][0] == "unsure"                     # 자식이 바뀌어 답을 못 듣는다. 진짜 자식이면 장부가 답한다(`test_vpc_door`)
    old = os.path.join(w.top, "code-" + one, "did")
    open(os.path.join(w.top, "code-" + one, "go"), "w").close()
    wait(lambda: os.path.exists(old) and open(old, encoding="utf-8").read().count(one) >= 1)
    assert len(w.f.calls()) == 1                        # 다리는 한 번도 안 끊겼다


def test_a_worker_that_cannot_take_the_code_keeps_everything_else(works):
    """나쁜 묶음 — 부탁만 닫히고 문과 콘솔의 소켓과 허가는 그대로다. 고친 것을 적으면 저절로 열린다."""
    w = works()
    one = w.ship("one")
    b = w.bridge()
    coded(b, one)
    w.ship("two", data=b"broken")
    row = stuck(b, "묶음을 풀 수 없다")
    assert row["state"] == pclink.LINKED and not row["errand"]["up"] and row["errand"]["why"].startswith("코드가 다르다 — ")
    assert drop(NEWS[0])[0] == "away"
    was = row["permit"]
    assert ask(w.f.far) == b"PING" and os.path.lexists(os.path.join(w.f.far, "run", "console.sock"))
    wait(lambda: b.row()["permit"] > was)
    assert os.readlink(os.path.join(w.top, "code")) == "code-" + one        # 옛 코드는 그대로 놓여 있다
    coded(b, w.ship("three"))


@pytest.mark.parametrize("say", ['up("")', 'up("c0de")'])
def test_a_child_that_says_another_code_gets_no_errand(works, say):
    w = works()
    code = w.ship("one", how=say)
    b = w.bridge()
    row = wait(lambda: (r := b.row()).get("code", {}).get("now") == "" and w.words()[-1:] == ["code-plugin"] and "코드가 다르다" in r["errand"]["why"] and r)
    assert not row["errand"]["up"] and row["code"]["at"] != code
    assert drop(NEWS[0])[0] == "away"


def test_a_pc_with_its_own_console_gets_nothing(works):
    w = works()
    w.ship("one")
    with open(os.path.join(w.f.far, "site.toml"), "w", encoding="utf-8") as f:
        f.write("[me]\n")
    b = w.bridge()
    row = stuck(b, "제 관제소의 site.toml")
    assert row["state"] == pclink.LINKED and set(w.words()) == {"code-conf"} and not os.path.lexists(os.path.join(w.top, "code"))
    assert not os.path.exists(os.path.join(w.f.far, "token")) and ask(w.f.far) == b"PING"


def test_a_worker_that_became_a_console_of_its_own_gets_no_errand(works):
    """코드는 맞는데 사이트 설정이 남의 것이 됐다. 그 PC 의 세션은 다른 관제소를 본다."""
    w = works()
    code = w.ship("one")
    b = w.bridge()
    coded(b, code)
    with open(os.path.join(w.f.far, "site.toml"), "w", encoding="utf-8") as f:
        f.write("[me]\n")
    w.ship("one")                                       # 같은 것을 다시 배포했다
    row = stuck(b, "제 관제소의 site.toml")
    wait(lambda: b.row()["code"]["at"] == code)         # 사이트 설정이 바뀌어 새로 뜬 자식도 같은 코드다
    assert not b.row()["errand"]["up"] and row["errand"]["why"].startswith("작업자의 사이트 설정을") and drop(NEWS[0])[0] == "away"


def test_a_push_cut_with_the_link_is_not_repeated_at_once(home):
    """보내기가 회선을 채워 다리가 끊기는 곳에서는 다시 이어도 곧바로 보내지 않는다. 짧은 걸음은 미루지 않는다."""
    for step, later in (("put", True), ("conf", False)):
        c = linked()[0].code
        c.p, c.step = subprocess.Popen(["sleep", "60"], stdout=subprocess.PIPE, stderr=subprocess.PIPE), step
        p, t0 = c.p, time.monotonic()
        c.cut()
        assert p.poll() is not None and (c.due > t0 + pclink.CODE_GAP_SEC - 1) == later and not c.conf


class Kit:
    """`pccode` 대신. 묶음도 토큰도 없다."""

    Failed = pccode.Failed

    def __init__(self, path):
        self.want, self.at, self.busy = pccode.Want("new", str(path), None), 1, False
        self.token = "aa"
        path.write_bytes(b"x")

    def wanted(self):
        return self.want

    def stamp(self):
        return self.at

    def deploying(self):
        return self.busy

    def token_print(self):
        return self.token

    def handover(self, _facts):
        return b"{}"


@pytest.fixture
def steps(home, tmp_path, monkeypatch):
    """`_Code` 하나를 시계를 쥐고 돌린다. `conf` 는 바로 되고 `put` 은 `say` 대로다."""
    link, clock, say = pclink.Link("w1", "box", errand=True), [1000.0], {
        "code-conf": """echo '{"ok": true, "wrote": [], "site": "51te"}'""", "code-put": "sleep 60", "code-plugin": """echo '{"ok": true, "registered": true}'"""}
    c, link.linked, link.sure = link.code, True, True
    c.kit = Kit(tmp_path / "x.tgz")
    pclink._make_run()
    monkeypatch.setattr(pclink.time, "monotonic", lambda: clock[0])
    link.ssh_argv = lambda words, more=(): ["sh", "-c", say[words[0]]]

    def go():
        """지금 할 수 있는 걸음을 다 한다. 안 끝나는 것이 돌면 그대로 둔다."""
        c.turn(clock[0])
        while c.p and (c.step != "put" or say["code-put"] != "sleep 60"):
            c.p.wait()
            c.turn(clock[0])
        return c.step if c.p else ""
    yield c, clock, say, go
    c.cut()


def test_the_wait_grows_while_every_push_cuts_the_link(steps):
    """작은 걸음이 됐다고 미룸이 처음으로 돌아가면, 보내기가 다리를 끊는 회선에서 5초마다 문과 거울이 함께 끊긴다."""
    c, clock, say, go = steps
    waits = []
    for _ in range(9):
        c.open({"code": "old", "version": 10})
        assert go() == "put"
        clock[0] += 20
        c.cut()
        waits.append(c.due - clock[0])
        assert "보내는 중에 다리가 끊겼다" in c.row["why"] and f"{waits[-1]:g}초" in c.row["why"]
        c.open({"code": "old", "version": 10})              # 곧바로 다시 이어진다. 그동안은 아무것도 안 보낸다
        assert "다리가 끊겼다" in c.no(None, "") and go() == ""
        clock[0] = c.due - 0.1
        assert go() == ""
        clock[0] = c.due
        c.cut()
    assert waits == [5, 10, 20, 40, 80, 160, 320, 600, 600]
    say["code-put"] = """echo '{"ok": true, "code": "new"}'"""
    c.open({"code": "old", "version": 10})
    go()
    assert c.done and c.gap == pclink.CODE_GAP_SEC and c.row["why"] == ""


def test_a_token_the_worker_cannot_take_is_retried_more_and_more_rarely(steps):
    """바뀐 토큰을 짝이 못 놓는다. 미루던 것을 한 번 당길 뿐 되풀이해 두드리지 않는다."""
    c, clock, say, go = steps
    say["code-put"] = """echo '{"ok": true, "code": "new"}'"""
    sent = []
    real = c.link.ssh_argv
    c.link.ssh_argv = lambda words, more=(): sent.append(words[0]) or real(words)
    c.open({"code": "new", "version": 10})
    go()
    assert sent == ["code-conf", "code-plugin"] and c.done
    good, say["code-conf"] = say["code-conf"], """echo '{"ok": false, "reason": "못 쓴다"}'"""
    c.kit.token, sent[:] = "bb", []
    waits = []
    for _ in range(4):
        clock[0] = max(clock[0] + pclink.CODE_SAME_SEC, c.due)
        go()
        waits.append(c.due - clock[0])
        go()                                                # 같은 때에 또 돌아도 안 보낸다
    assert waits == [5, 10, 20, 40] and sent == ["code-conf"] * 4 and "못 쓴다" in c.row["why"]
    c.kit.token = ""                                        # 못 읽었다 — 바뀐 것이 아니다
    clock[0] += pclink.CODE_SAME_SEC
    assert go() == "" and len(sent) == 4
    c.kit.token, say["code-conf"] = "cc", good              # 또 바뀌었다 — 미루던 것을 당긴다
    clock[0] += pclink.CODE_SAME_SEC
    go()
    assert sent == ["code-conf"] * 5 and c.conf and c.done and c.row["why"] == ""


def test_what_was_newly_written_is_not_put_off(steps):
    """끊긴 사이에 새로 적힌 것도 새것이다."""
    c, clock, _say, go = steps
    for _ in range(4):
        c.open({"code": "old", "version": 10})
        go()
        c.cut()
        clock[0] = c.due
    c.open({"code": "old", "version": 10})
    go()
    c.cut()
    assert c.due > clock[0] + 60
    c.kit.at, c.kit.want = 2, c.kit.want._replace(code="newer")
    c.open({"code": "old", "version": 10})
    assert go() == "put" and c.gap == pclink.CODE_GAP_SEC


def test_a_child_on_another_code_after_the_push_gets_one_more(steps):
    """앞 다리의 늦은 보내기가 링크를 되돌렸다. 한 번 더 놓고, 그래도 다르면 부탁만 닫아 둔다."""
    c, _clock, say, go = steps
    sent = []
    say["code-put"] = """echo '{"ok": true, "code": "new"}'"""
    real = c.link.ssh_argv
    c.link.ssh_argv = lambda words, more=(): (sent.append(words[0]), real(words))[1]
    c.open({"code": "old", "version": 10})
    go()
    for said, more in (("new", []), ("old", ["code-put", "code-plugin"]), ("old", []), ("", []), ("new", [])):
        sent.clear()
        c.link.asks.heard({"errand": "up", "code": said, "site": "51te"}, b"")
        go()
        assert sent == more and c.link.asks.up == (said == "new"), said


def test_the_bridge_does_not_pack_while_a_deploy_runs(steps):
    c, clock, _say, go = steps
    c.kit.want, c.kit.at, c.kit.busy = None, None, True
    c.open({"code": "old", "version": 10})
    assert go() == "" and "배포가 도는 중" in c.no(None, "")
    clock[0] += pclink.CODE_SAME_SEC
    assert go() == ""


def test_the_child_must_run_with_the_site_that_is_placed(home):
    """코드가 같아도 앞의 사이트 설정으로 뜬 자식에게는 부탁을 안 보낸다. 말이 어느 차례로 오든 같다."""
    link, _said = linked()
    a, c = link.asks, link.code
    a.heard({"errand": "up", "code": "c0de", "site": "51te"}, b"")
    assert a.up
    c.site = "0ther"                                    # `code-conf` 가 새로 썼다고 답했다
    a.gate()
    assert not a.up and "사이트 설정" in a.no
    a.heard({"errand": "up", "code": "c0de", "site": "0ther"}, b"")
    assert a.up
    for odd in ({}, {"site": None}, {"site": ""}, {"site": 3}):
        a.heard({"errand": "up", "code": "c0de", **odd}, b"")
        assert not a.up and "pcagent" in a.no
        c.site = ""                                     # 둘 다 모르는 것은 맞는 것이 아니다
        a.gate()
        assert not a.up
        c.site = "0ther"


def test_a_new_site_never_reaches_the_old_child(works):
    """코드는 같고 주소만 바뀐 배포. 열린 뒤의 첫 부탁은 새 설정으로 뜬 자식이 받는다."""
    w = works(f"pcagent.LINK_PULSE_S = {pclink.PULSE_SEC}")
    code = w.ship("one")
    b = w.bridge(const={"PULSE_SEC": 4, "QUIET_SEC": 20})
    coded(b, code)
    for n in range(3):
        at = f"http://192.0.2.7:8097/{n}"
        w.ship("one", url=at)
        wait(lambda: at in open(os.path.join(w.f.far, "site.toml"), encoding="utf-8").read())
        got = wait(lambda: (x := drop(os.urandom(16).hex()))[0] != "away" and x)
        assert got == ("done", {"at": os.path.join(w.top, "code-" + code)}), n


def test_a_push_that_cuts_the_link_leaves_the_door_alone_for_longer_and_longer(works):
    """보낼 때마다 다리가 죽는 회선. 문은 그 사이사이에 답하고, 보내기는 점점 드물다."""
    w = works("""if os.environ.get('SSH_ORIGINAL_COMMAND', '').startswith('code-put'):
    import signal, subprocess, time
    time.sleep(0.2)
    subprocess.run(["pkill", "-KILL", "-f", os.path.join(%r, "sshd-session")])
    time.sleep(60)
""" % "BIN")
    text = os.path.join(w.f.d, "agent.py")
    with open(text, encoding="utf-8") as f:
        got = f.read().replace("'BIN'", repr(w.f.bin))
    with open(text, "w", encoding="utf-8") as f:
        f.write(got)
    w.ship("one")
    b = w.bridge(gap=0.5)
    puts, cut = lambda: w.words().count("code-put"), []

    def answers():
        with contextlib.suppress(OSError):
            return ask(w.f.far) == b"PING"
    for n in range(1, 5):                                   # 끊긴 뒤 0.5, 1, 2, 4초를 쉰다
        wait(lambda: puts() >= n)
        why = wait(lambda: b.row()["code"]["why"])
        cut.append(time.monotonic())
        assert "다리가 끊겼다" in why or "ssh 가 끝났다" in why          # 다리와 보내기 가운데 먼저 알아챈 쪽의 말이다
        if n > 2:
            wait(answers)
            assert puts() == n                              # 문은 다음 보내기 앞에 돌아온다
    assert cut[3] - cut[2] > 1.7
    time.sleep(max(0, cut[3] + 3 - time.monotonic()))
    assert puts() == 4 and answers()


@pytest.mark.parametrize("when", ["before", "linked"])
def test_code_of_an_older_deploy_is_not_the_code(works, when):
    """배포 사본이 바뀌었는데 보낼 것은 그대로다 — 묶기가 진 배포, 걷었다가 다시 붙인 작업자, 팀 설치의 업데이트가 모두 이 꼴이다. 다리가 다시 짓는다."""
    w = works()
    claude = os.path.join(w.f.pchome, ".local/bin/claude")
    os.makedirs(os.path.dirname(claude))
    with open(claude, "w", encoding="utf-8") as f:
        f.write(CLAUDE)
    os.chmod(claude, 0o755)
    one = w.ship("one")
    lock = os.path.join(w.f.d, "me/.watchdog/merge-deploy.lock")
    os.makedirs(os.path.dirname(lock))
    held = open(lock, "w")

    def deploy():
        with open(os.path.join(w.dep, "errand.py"), "a", encoding="utf-8") as f:
            f.write("# 새 배포\n")
    with held:
        if when == "before":
            deploy()
            b = w.bridge()
        else:
            b = w.bridge()
            coded(b, one)
            fcntl.flock(held, fcntl.LOCK_EX)            # 배포가 도는 동안은 가만히 둔다
            deploy()
            time.sleep(1.5)
            assert b.row()["errand"]["up"] and b.row()["code"]["at"] == one
            fcntl.flock(held, fcntl.LOCK_UN)
            wait(lambda: not b.row()["errand"]["up"])
        row = wait(lambda: (r := b.row()).get("errand", {}).get("up") and r, 60)
    assert row["errand"]["code"] != one and (when == "linked" or os.listdir(w.top).count("code-" + one) == 0)


BAD_PLUGIN = 'echo "주의: claude 명령이 없다" >&2\n'


def test_a_worker_never_registered_gets_no_errand_until_it_is(works):
    w = works()
    code = w.ship("one", plugin=BAD_PLUGIN)
    b = w.bridge()
    row = stuck(b, "claude 명령이 없다")
    assert row["code"]["at"] == code and not row["errand"]["up"] and "플러그인이 등록되지 않아" in row["errand"]["why"]
    coded(b, w.ship("two"))
    three = w.ship("three", plugin=BAD_PLUGIN)          # 등록된 적이 있으면 갱신이 져도 막지 않는다
    row = wait(lambda: (r := b.row())["code"]["at"] == three and "claude 명령이 없다" in r["code"]["why"] and r["errand"]["up"] and r)
    assert drop(NEWS[0])[0] == "done"


def test_an_agent_that_knows_no_code_is_told_apart(works):
    """부탁은 아는데 코드를 못 받는 짝. 첫 줄에 `code` 칸이 없다."""
    w = works("real = pcagent._Out.say\ndef say(self, row, *a):\n    row.pop('code', None) if 'link' in row else None\n    return real(self, row, *a)\npcagent._Out.say = say")
    w.ship("one")
    b = w.bridge()
    row = stuck(b, "새것으로 바꿔야 한다")
    assert "pcagent.py" in row["code"]["why"] and f"판 {pcagent.AGENT_VERSION}" in row["code"]["why"] and w.words() == []
    assert drop(NEWS[0])[0] == "away" and ask(w.f.far) == b"PING"


HANG = "if os.environ.get('SSH_ORIGINAL_COMMAND', '').startswith('%s'):\n    import time\n    time.sleep(300)\n"


@pytest.mark.parametrize("verb,step", [("code-put", "put"), ("code-conf", "conf")])
def test_a_hung_push_does_not_hold_the_bridge_and_backs_off(works, verb, step):
    w = works(HANG % verb)
    w.ship("one", big=(os.urandom(4 << 20), False))
    b = w.bridge(sec={step: 1.5}, gap=0.5)
    wait(lambda: b.row().get("code", {}).get("now") == step)
    slow, until = 0.0, time.monotonic() + 8
    was = b.row().get("permit", "")
    while time.monotonic() < until:
        t0 = time.monotonic()
        assert ask(w.f.far) == b"PING" and drop(os.urandom(16).hex())[0] == "away"
        slow = max(slow, time.monotonic() - t0)
        time.sleep(0.1)
    assert slow < 1 and b.row()["permit"] > was and b.row()["state"] == pclink.LINKED and len(w.f.calls()) == 1
    assert "1.5초 안에 안 끝나" in b.row()["code"]["why"]
    assert 2 <= w.words().count(verb) <= 4              # 1.5+0.5, 1.5+1, 1.5+2 …
    b.p.terminate()
    assert b.p.wait(10) == 0
    wait(lambda: not w.f.ends("ssh") and not w.f.ends("ssh", window=True))


@pytest.mark.parametrize("sig", [signal.SIGKILL, signal.SIGTERM])
def test_a_bridge_that_dies_while_sending_is_finished_by_the_next(works, sig):
    """배포가 다리를 다시 띄우는 때가 바로 이때다."""
    slow = "if os.environ.get('SSH_ORIGINAL_COMMAND', '').startswith('code-put') and not os.path.exists(%r):\n    open(%r, 'w').close()\n    import time\n    time.sleep(1.5)\n"
    w = works()
    mark = os.path.join(w.f.d, "slowed")
    with open(os.path.join(w.f.d, "agent.py"), encoding="utf-8") as f:
        text = f.read()
    with open(os.path.join(w.f.d, "agent.py"), "w", encoding="utf-8") as f:
        f.write(text.replace("sys.exit(pcagent.main", slow % (mark, mark) + "sys.exit(pcagent.main"))
    code = w.ship("one", big=(os.urandom(4 << 20), False))
    b = w.bridge()
    wait(lambda: os.path.exists(mark))
    b.p.send_signal(sig)
    b.p.wait(10)
    coded(w.bridge(), code)
    wait(lambda: not [n for n in os.listdir(w.top) if n.endswith(".new")])


def test_the_reason_and_the_pace_outlive_the_link(works):
    """보내기가 다리를 끊는 회선에서 이을 때마다 곧바로 다시 보내지 않는다."""
    w = works()
    w.ship("one", data=b"broken")
    b = w.bridge(gap=30)
    stuck(b, "묶음을 풀 수 없다")
    for n in (2, 3):
        [sshd] = w.f.ends("sshd-session")
        os.kill(sshd, signal.SIGKILL)
        wait(lambda: len(w.f.calls()) == n and b.row()["state"] == pclink.LINKED)
        time.sleep(0.5)
        assert "묶음을 풀 수 없다" in b.row()["code"]["why"]
    assert w.words().count("code-put") == 1


def test_nothing_prepared_yet_is_prepared_by_the_bridge(works):
    """팀 설치는 배포 스크립트를 안 거친다. 진짜 묶음을 짓고, 진짜 부탁의 자식이 그 코드로 뜬다."""
    w = works()
    claude = os.path.join(w.f.pchome, ".local/bin/claude")
    os.makedirs(os.path.dirname(claude))
    with open(claude, "w", encoding="utf-8") as f:
        f.write(CLAUDE)
    os.chmod(claude, 0o755)
    b = w.bridge()
    row = wait(lambda: (r := b.row()).get("errand", {}).get("up") and r, 60)
    assert len(row["code"]["at"]) == 32 and w.words()[:2] == ["code-conf", "code-put"]
    data = b"x" * 1000
    args = {"path": "7/9", "off": 0, "size": 1000, "sha256": hashlib.sha256(data).hexdigest(), "data": base64.b64encode(data).decode()}
    got = errand.call("w1", "put", args, id=NEWS[0])
    assert (got["done"], got["at"]) == (True, 1000) and got["file"].endswith("/files/7/9")
    print("진짜 묶음:", [ln for ln in w.text().splitlines() if "코드" in ln])


def test_the_console_socket_follows_what_the_deploy_wrote(works):
    """다리의 유닛은 콘솔의 환경변수를 모른다. 배포가 적은 자리를 쓰고, 그 자리가 바뀌면 다시 잇는다."""
    w = works()
    w.ship("one", port=9001)
    b = w.bridge()
    b.until(pclink.LINKED)
    assert w.f.calls()[0][:-1].count("-R") == 3 and any(x.endswith(".sock:192.0.2.7:9001") for x in w.f.calls()[0])
    w.ship("one", port=9002)
    wait(lambda: len(w.f.calls()) == 2)
    assert any(x.endswith(".sock:192.0.2.7:9002") for x in w.f.calls()[1])


def test_this_pc_itself_gets_no_code(far):
    """운영의 꼴. 더 띄우는 것도, 적는 것도, 싣는 것도 없다."""
    far.door()
    b = Bridge(far, loopback=True, errand=True, feed=True, name="loopback")
    row = up(b) and b.row()
    assert "code" not in row and far.calls(".code") == [] and row["errand"] == {**row["errand"], "up": True, "code": ""}
    assert not os.path.exists(os.path.join(far.home, "run", "pc-code")) and "note" not in json.dumps(row)
    assert not os.path.exists(os.path.join(far.home, "site.toml"))


def test_status_says_the_code(home):
    import importlib.machinery
    import importlib.util
    path = os.path.join(WD, "bin", "pc-link")
    spec = importlib.util.spec_from_loader("pc_link_cmd", importlib.machinery.SourceFileLoader("pc_link_cmd", path))
    cmd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cmd)

    def line(**code):
        return cmd._link_line({"name": "w1", "state": pclink.LINKED, "alive": True, "why": "", "since": "", "code": {"at": "", "now": "", "why": "", "note": "", **code}})
    assert "코드 — ab12cd34" in line(at="ab12cd34" * 4) and "아직 못 맞췄다, 새 코드를 보내는 중" in line(now="put")
    assert "디스크가 찼다" in line(why="디스크가 찼다") and "두었다" in line(at="a" * 32, note="두었다")
    assert "코드" not in cmd._link_line({"name": "loopback", "state": pclink.LINKED, "alive": True, "why": "", "since": ""})


def test_errand_numbers():
    assert pclink.ASK_FRAME_MAX == errand.FRAME_MAX and errand.FRAME_MAX * 2 < pclink.ASK_ROOM < pcagent.LINK_ASK_TODO_MAX
    assert pclink._ASK_ID.pattern == errand._ID.pattern


@pytest.mark.parametrize("loose", [True, False])
def test_words_before_the_link_may_be_anything(loose):
    f = pcagent._Frames(loose=loose)
    raw = b'Welcome to box\n[1]\n{"len": -1}\n{"ok": true, "link": 1}\n'
    if loose:
        assert list(f.feed(raw)) == [({"ok": True, "link": 1}, b"")]
    else:
        with pytest.raises(pcagent.Refusal):
            list(f.feed(raw))


def test_an_unwritable_reason_does_not_kill_the_link(home):
    pclink._make_run()
    link = pclink.Link("w1", "box", feed=True)
    link._heard({"feed": "down", "why": "먼저"}, b"")    # 이어지기 전의 말은 안 받는다
    assert link.mirror.row["why"] == ""
    link.linked = True
    link._heard({"feed": "live"}, b"{}")                # `up` 앞의 말도
    link._heard({"feed": "down", "why": "a\ud800\n\nb" + "c" * 999}, b"")
    assert json.loads((home / "run" / "link-w1.json").read_text())["mirror"]["why"].startswith("a? b") and len(link.mirror.row["why"]) == 300
    assert not (home / "mirror").exists()


def test_the_real_feeder_and_sink():
    """진짜 `feeder.py` 가 가짜 세션 하나를 거울에 세운다. 다리가 끊겼다 이어져도 처음부터 다시 안 보내고 바이트까지 같다."""
    far = Far()
    try:
        conf, sid = os.path.join(far.d, ".claude"), "aaaaaaaa-0000-4000-8000-000000000001"
        proj = os.path.join(conf, "projects", "-home-x")
        os.makedirs(proj)
        rec = os.path.join(proj, sid + ".jsonl")
        line = json.dumps({"type": "user", "uuid": "u", "message": {"role": "user", "content": "가" * 300}}, ensure_ascii=False).encode() + b"\n"
        with open(rec, "wb") as f:
            f.write(line * 3000)
        proc = far.spawn(["sleep", "300"])
        os.makedirs(os.path.join(conf, "sessions"))
        helpers.write_session(os.path.join(conf, "sessions"), sid, pid=proc.pid, proc_start=pcagent._who(proc.pid)[2])
        far.door()
        b = Bridge(far, feed=True, name="loopback", HOME=far.d)
        rows = wait(lambda: live(far, "loopback"))
        assert [r["sid"] for r in rows] == [sid]
        copy = os.path.join(far.home, "mirror", "loopback", "projects", "-home-x", sid + ".jsonl")

        def same():
            with open(rec, "rb") as x, contextlib.suppress(FileNotFoundError), open(copy, "rb") as y:
                return x.read() == y.read()
        wait(same)
        wait(lambda: os.path.exists(os.path.join(far.home, "mirror", "loopback", "facts", sid + ".json")))
        inode, got = os.stat(copy).st_ino, b.row()["mirror"]["bytes"]
        [sshd] = far.ends("sshd-session")
        os.kill(sshd, signal.SIGKILL)
        with open(rec, "ab") as f:
            f.write(line * 10)
        wait(same)
        assert os.stat(copy).st_ino == inode and len(far.calls()) == 2      # 제자리에 이어 붙였다
        assert ask(far.home) == b"PING"
        wait(lambda: b.row()["mirror"]["bytes"] >= got)
        assert b.row()["mirror"]["bytes"] < 2 * len(line) * 3000
        b.p.terminate()
        assert b.p.wait(10) == 0
        wait(lambda: not [p for p in far.living() if p != proc.pid])
    finally:
        far.close()


# ── 다른 작업자를 거치기 ──────────────────────────────────────────────────

def neighbor(home, name, **kw):
    (home / "run").mkdir(exist_ok=True)
    (home / "run" / f"link-{name}.json").write_text(json.dumps({"name": name, "target": f"me@{name}", "state": pclink.LINKED, "why": "", **kw}))
    fd = os.open(home / "run" / f"link-{name}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


class Road:
    """`_keep` 을 프로세스와 쉼 없이 돌린다. `answers` 는 `(거치는 이름)` 에 이음 하나의 끝을 내는 함수다."""

    def __init__(self, monkeypatch, link, answer, until):
        self.at, self.went, self.said = 1000.0, [], []
        owner_at = owner.state()
        monkeypatch.setattr(pclink.owner, "state", lambda: owner_at if self.at < until else owner_at._replace(here=False))
        monkeypatch.setattr(pclink.time, "monotonic", lambda: self.at)
        monkeypatch.setattr(pclink.time, "sleep", lambda sec: setattr(self, "at", self.at + sec))

        def once(bare):
            self.went.append((round(self.at - 1000), link.via))
            self.at += 5
            link.linked, end = answer(link, self)
            raise end
        monkeypatch.setattr(link, "once", once)
        monkeypatch.setattr(link, "tell", lambda state, why="": self.said.append((state, why)))
        link._keep()


def test_a_blocked_road_goes_through_another_worker(home, monkeypatch):
    """1분은 곧은 길만 두드리고, 그 뒤에는 바퀴마다 곧은 길과 이어진 작업자를 하나씩 본다. 못 이어진 까닭이 상태에 선다."""
    held = [neighbor(home, "w2"), neighbor(home, "w3"), neighbor(home, "w4", via="w2"), neighbor(home, "w5", state=pclink.CUT), neighbor(home, "loopback")]
    (home / "run" / "link-w6.json").write_text(json.dumps({"target": "x", "state": pclink.LINKED}))      # 다리가 죽었다
    link = pclink.Link("w1", "me@w1", errand=True)
    monkeypatch.setattr(link, "_still", lambda: None)

    def answer(link, road):
        if link.via == "w3" and road.at > 1150:
            road.at += 1000
            return True, pclink._End("ssh 가 끝났다")
        return False, pclink._End(f"{link.via or '곧은 길'} 이 막혔다")
    road = Road(monkeypatch, link, answer, 2400)
    first = next(i for i, (_at, via) in enumerate(road.went) if via)
    assert road.went[first - 1][0] >= pclink.VIA_SEC - 5 and road.went[first][0] < pclink.VIA_SEC + pclink.RETRY_MAX_SEC + 10
    assert [via for _at, via in road.went[first:first + 6]] == ["w2", "w3", "", "w2", "w3", ""]
    assert (pclink.CUT, "곧은 길 이 막혔다. w2 경유도 안 된다: w2 이 막혔다. w3 경유도 안 된다: w3 이 막혔다") in road.said
    back = next(i for i, (at, _via) in enumerate(road.went) if at > 1150)
    assert [via for _at, via in road.went[back:back + 3]] == ["", "w2", "w3"]                # 거친 길이 끊기면 1분을 다시 안 기다린다
    assert not {"w4", "w5", "w6", "loopback"} & {via for _at, via in road.went}
    [os.close(fd) for fd in held]


def test_an_answer_from_the_other_side_keeps_the_road(home, monkeypatch):
    """거절과 열쇠가 안 맞는 것은 길이 막힌 것이 아니다."""
    fd = neighbor(home, "w2")
    for end in (pclink._End("옛 관제소", "stale-gen", refused=True), pclink._End("없다", "no-socket"), pclink._End("열쇠", "auth")):
        link = pclink.Link("w1", "me@w1")
        with monkeypatch.context() as m:
            road = Road(m, link, lambda link, road, end=end: (False, end), 2000)
        assert len(road.went) > 5 and {via for _at, via in road.went} == {""}
    os.close(fd)


def test_every_ssh_of_the_link_takes_the_same_road(home):
    link = pclink.Link("w1", "me@w1", key="/k%1", errand=True)
    assert not any("ProxyCommand" in x for x in link.argv("n"))
    link._route("w2", "me@w2")
    for argv in (link.argv("n"), link.far.argv(), link.ssh_argv(["code-conf"])):
        [proxy] = [x for x in argv if x.startswith("ProxyCommand=")]
        assert proxy.startswith("ProxyCommand=ssh -T ") and proxy.endswith(" -i /k%%1 -o IdentitiesOnly=yes -W '[%h]:%p' -- me@w2")
        assert argv.index("--") > argv.index(proxy) and argv[argv.index("--") + 1] == "me@w1"
    assert not any("ProxyCommand" in x for x in link.ssh_argv(["stat"], straight=True))


def test_why_a_hop_did_not_work_is_told(home):
    def said(via, err):
        link = pclink.Link("w1", "box")
        link.via = via
        p = subprocess.Popen(["true"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.wait()
        with p.stdout, p.stderr:
            return link._gone(p, err.encode())
    shut = "channel 0: open failed: {}\nstdio forwarding failed\nConnection closed by UNKNOWN port 65535\n"
    end = said("w2", shut.format("administratively prohibited: open failed"))
    assert "열쇠 줄" in str(end) and end.code == ""
    end = said("w2", shut.format("connect failed: Connection timed out"))
    assert "connect failed: Connection timed out" in str(end) and end.code == ""
    assert said("", "Error: remote port forwarding failed for listen path /x\n").code == "bind"
    assert said("", "me@w1: Permission denied (publickey).\n").code == "auth"


def test_the_straight_road_is_taken_again_when_nothing_is_carried(home, monkeypatch):
    link, _said = linked()
    link._route("w2", "me@w2")
    link.look, ways = 100.0, [False, True]
    monkeypatch.setattr(link, "_reaches", lambda: ways.pop(0))

    def look(now):
        while (due := link._straight(now)) == now + 0.5:
            time.sleep(0.01)
        return due
    assert link._straight(50.0) == 100.0 and ways == [False, True]
    assert look(100.0) == 100.0 + pclink.VIA_LOOK_SEC and ways == [True]
    link.asks.asks["a"] = object()
    assert look(800.0) == 801.0
    link.asks.asks.clear()
    held = [1]
    monkeypatch.setattr(link, "_guests", lambda: held[0])           # 그 PC 의 프로그램이 문으로 DB 를 쥐고 있다
    assert look(801.0) == 802.0 and look(800.0 + pclink.VIA_WAIT_SEC - 1) == 800.0 + pclink.VIA_WAIT_SEC
    again = 800.0 + pclink.VIA_WAIT_SEC + pclink.VIA_LOOK_SEC
    assert look(800.0 + pclink.VIA_WAIT_SEC) == again and link._straight(again - 1) == again       # 끊지 않고 나중에 다시 본다
    ways.append(True)
    held[0] = None                                      # 못 센 것은 없는 것이 아니다
    assert look(again) == again + 1
    held[0] = 0
    with pytest.raises(pclink._End) as e:
        look(again + 1)
    assert e.value.code == "straight" and ways == []


def test_connections_a_worker_holds_through_the_link_are_counted(home, near):
    """다른 다리의 것은 안 센다. 문이 받은 쪽은 섞여 있어 ssh 가 건 쪽을 센다."""
    door = os.path.join(near, pclink.DOOR_SOCK)
    hold = "import socket,sys\ns = [socket.socket(socket.AF_UNIX) for _ in range(int(sys.argv[2]))]\n[x.connect(sys.argv[1]) for x in s]\nprint(1, flush=True)\nsys.stdin.read()"
    link = pclink.Link("w1", "box")
    assert link._guests() == 0
    with socket.socket(socket.AF_UNIX) as ear:
        ear.bind(door)
        ear.listen()
        ps = [subprocess.Popen([sys.executable, "-c", hold, door, n], stdin=subprocess.PIPE, stdout=subprocess.PIPE) for n in "20"]
        [p.stdout.readline() for p in ps]
        kept = [ear.accept()[0] for _ in range(2)]
        got = []
        for link.proc in ps:
            got.append(link._guests())
        for p in ps:
            p.communicate()
        assert got == [2, 0] and link._guests() is None
        [x.close() for x in kept]


# ── 거두기 ────────────────────────────────────────────────────────────────

@pytest.fixture
def leaving(asked, sysd, monkeypatch):
    """다리가 허가를 준 적이 있는 작업자. 다리는 신호로 끝났고 허가는 남았다."""
    monkeypatch.delenv("WATCHDOG_SITE", raising=False)
    monkeypatch.setattr(config, "PC_SSH_BIN", os.path.join(asked.bin, "ssh"))
    monkeypatch.setenv("FAKE_FAR", asked.far)
    errander(asked, ECHO)
    b = bridge(asked)
    wait(lambda: permit(asked))
    b.p.terminate()
    b.p.wait(10)
    os.makedirs(os.path.join(asked.home, "mirror", "w1"))
    return asked


def left(f, name="w1"):
    """그 PC 의 이름으로 이 PC 에 남은 것."""
    return [x for x in os.listdir(os.path.join(f.home, "run")) if x.startswith(f"link-{name}.")] + [
        x for x in os.listdir(os.path.join(f.home, "mirror")) if x == name]


def test_dropping_a_worker_leaves_nothing_on_either_side(leaving):
    assert permit(leaving) and len(left(leaving)) == 3
    before = len(leaving.calls())
    assert pclink.drop("w1") == ""
    assert permit(leaving) is None and left(leaving) == [] and len(leaving.calls()) == before + 1
    assert "errand=" not in leaving.calls()[-1][-1] and not [x for x in os.listdir(os.path.join(leaving.far, "run")) if x.endswith(".sock")]
    why = pclink.drop("w1")                             # 어디로 이을지 모른다 — 「다 됐다」가 아니다
    assert "지웠는지 모른다" in why and "rm -f " in why and len(leaving.calls()) == before + 1 and left(leaving) == []
    assert pclink.drop("w1", "box") == "" and len(leaving.calls()) == before + 2


def test_dropping_a_worker_that_does_not_answer_says_what_is_left(leaving):
    with open(leaving.mode, "w", encoding="utf-8") as f:
        f.write("refused")
    why = pclink.drop("w1")
    assert "Connection refused" in why and "rm -f " in why and "run/work-permit" in why
    assert permit(leaving) and left(leaving) == []
    for target in ("", "box"):                          # 사람이 그 PC 에서 지웠다고 했다. 더 묻지 않는다
        before = len(leaving.calls())
        assert pclink.drop("w1", target) != "" and pclink.drop("w1", target, by_hand=True) == ""
        assert len(leaving.calls()) == before + bool(target)
    os.unlink(leaving.mode)
    assert pclink.drop("w1", "box") == "" and permit(leaving) is None


def test_dropping_goes_through_another_worker_too(leaving, monkeypatch):
    fd, real = neighbor(pathlib.Path(leaving.home), "w2"), pclink.Link.argv
    monkeypatch.setattr(pclink, "_host_keys", lambda target: {"ed25519": {target}})
    monkeypatch.setattr(pclink.Link, "argv", lambda self, *a: real(self, *a) if self.via else ["sh", "-c", "echo 막혔다 >&2; exit 255"])
    assert pclink.drop("w1") == "" and permit(leaving) is None and any("me@w2" in x for x in leaving.calls()[-1])
    os.close(fd)


def test_dropping_an_old_name_does_not_take_the_pc_from_the_new_one(leaving, monkeypatch):
    """이름을 바꾸려면 새 행을 더하고 옛 행을 뺀다. 허가와 소켓은 이제 새 이름의 것이다."""
    b, run = bridge(leaving, name="w2"), os.path.join(leaving.far, "run")
    b.until(pclink.LINKED)
    wait(lambda: "permit" in b.row())
    calls, at = lambda: [c for c in leaving.calls() if c[-1] != "perf"], os.readlink(os.path.join(run, "db.sock"))
    before = calls()
    keys = {"box": {"rsa": {"1"}, "ed25519": {"a"}}, "me@box": {"ed25519": {"a"}}, "else": {}}
    monkeypatch.setattr(pclink, "_host_keys", keys.get)
    assert pclink.drop("w1", "box") == "" and leaving.calls() == before             # 글이 같으면 묻지 않는다
    for target in ("me@box", "else"):                   # 가짜 ssh 는 이 PC 의 진짜 `pcagent perf` 를 돌린다
        assert pclink.drop("w1", target) == "" and left(leaving) == [] and leaving.calls()[-1][-1] == "perf"
    with monkeypatch.context() as m:
        m.setattr(pclink, "_sight", lambda name, target: None)
        for target in ("me@box", "else"):               # 키가 같아도 물어봐야 안다
            why = pclink.drop("w1", target)
            assert "w2 과 같은 PC 인지 몰라" in why and "rm -f " in why and owner.PERMIT in why
            assert pclink.drop("w1", target, by_hand=True) == "" and left(leaving) == []
    assert calls() == before and permit(leaving) and os.readlink(os.path.join(run, "db.sock")) == at
    keys["else"] = {"ed25519": {"b"}}                   # 다른 PC 다
    with monkeypatch.context() as m:
        m.setattr(pclink, "_sight", lambda *a: pytest.fail("키가 다른데 물었다"))
        assert pclink._sharing("w1", "else") == ([], [])
    assert b.row()["state"] == pclink.LINKED
    b.p.terminate()
    b.p.wait(10)
    monkeypatch.setattr(pclink, "_sight", lambda name, target: None)
    keys["else"] = {}                                   # 안 이어진 이름은 뺏길 것이 없다
    assert pclink._sharing("w1", "else") == pclink._sharing("w1", "me@box") == ([], [])


def test_a_pc_cloned_from_an_image_is_another_pc(leaving, monkeypatch):
    """호스트 키도 이름도 같다. 남기고 「다 됐다」고 하면 그 PC 의 배경 세션이 9분 뒤에 선다."""
    fd = neighbor(pathlib.Path(leaving.home), "w2")
    monkeypatch.setattr(pclink, "_host_keys", lambda target: {"ed25519": {"a"}})
    real, off = pclink._sight, {}

    def sight(name, target):
        up, who = real(name, target)
        return up + off.get(target, 0), who
    monkeypatch.setattr(pclink, "_sight", sight)
    assert pclink._sharing("w1", "box") == (["w2"], [])
    for sec in (-100, 100):
        off["me@w2"] = sec
        assert pclink._sharing("w1", "box") == ([], [])
    assert pclink.drop("w1", "box") == "" and permit(leaving) is None
    os.close(fd)


def test_what_tells_one_pc_from_another(home, monkeypatch):
    here, there = ("a", ("192.0.2.1",)), ("a", ("192.0.2.2",))
    for seen, want in (([(10.0, here), (11.0, here), (12.0, here)], True), ([(10.0, here), (12.5, here), (12.0, here)], False),
                       ([(10.0, here), (9.5, here), (12.0, here)], False),
                       ([(10.0, here), (11.0, there), (12.0, here)], False),        # 커널을 나눠 쓰는 컨테이너
                       ([(10.0, here), (11.0, here), (3.0, here)], None),           # 묻는 사이에 다시 켰다
                       ([(10.0, here), (11.0, here), (12.0, there)], None),
                       ([None], None), ([(10.0, here), None], None), ([(10.0, here), (11.0, here), None], None)):
        asked = iter(seen)
        monkeypatch.setattr(pclink, "_sight", lambda name, target: next(asked))
        assert pclink._one_pc(("w1", "a"), ("w2", "b")) is want and next(asked, "다") == "다"


def test_a_pc_is_asked_through_another_worker_too(leaving, monkeypatch):
    fd, real = neighbor(pathlib.Path(leaving.home), "w2"), pclink.Link.ssh_argv
    monkeypatch.setattr(pclink.Link, "ssh_argv", lambda self, *a: real(self, *a) if self.via else ["false"])
    up, who = pclink._sight("w1", "box")
    assert abs(up - time.monotonic()) < 60 and who[0] == os.uname().nodename and any("me@w2" in x for x in leaving.calls()[-1])
    monkeypatch.setattr(pclink.Link, "ssh_argv", lambda *a: ["echo", '{"ok": false, "code": "bad-request"}'])       # 이 동사를 모르는 옛 짝
    assert pclink._sight("w1", "box") is None
    os.close(fd)


@pytest.mark.skipif(not (shutil.which("ssh") and shutil.which("ssh-keygen")), reason="ssh 가 없다")
def test_the_same_pc_is_known_by_its_host_key(home, tmp_path, monkeypatch):
    """진짜 `ssh -G` 와 `ssh-keygen -F` 로 본다. 아무 데도 안 잇는다."""
    key = {}
    for n in "ab":
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", tmp_path / n], check=True)
        key[n] = " ".join((tmp_path / f"{n}.pub").read_text().split()[:2])
    known, conf, wrap = (tmp_path / x for x in ("known", "conf", "ssh"))
    known.write_text(f"w1.example {key['a']}\n192.0.2.7 {key['a']}\n[w2.example]:2200 {key['b']}\nalias {key['b']}\n@revoked w3.example {key['a']}\n")
    subprocess.run(["ssh-keygen", "-q", "-H", "-f", known], check=True, capture_output=True)
    conf.write_text(f"Host w1\n HostName w1.example\nHost w2\n HostName w2.example\n Port 2200\nHost by\n HostName 192.0.2.9\n HostKeyAlias alias\n"
                    f"Host *\n UserKnownHostsFile {known}\n GlobalKnownHostsFile /dev/null\n")
    wrap.write_text(f'#!/bin/sh\nexec ssh -F {conf} "$@"\n')
    wrap.chmod(0o755)
    monkeypatch.setattr(config, "PC_SSH_BIN", str(wrap))
    a, b = ({"ssh-ed25519": {key[n].split()[1]}} for n in "ab")
    assert [pclink._host_keys(t) for t in ("w1", "me@w1", "me@192.0.2.7", "w1.example")] == [a] * 4
    assert pclink._host_keys("w2") == pclink._host_keys("by") == b
    assert [pclink._host_keys(t) for t in ("w3.example", "nobody.example", "-bad")] == [{}] * 3
    fds = [neighbor(home, n) for n in ("w1", "w2")]     # 자리는 `me@w1`·`me@w2` 다
    monkeypatch.setattr(pclink, "_one_pc", lambda mine, other: True if mine[1] != "nobody.example" else None)       # 키가 다르면 안 묻는다
    assert pclink._sharing("old", "192.0.2.7") == (["w1"], []) and pclink._sharing("old", "by") == (["w2"], [])
    assert pclink._sharing("old", "nobody.example") == ([], ["w1", "w2"]) and pclink._sharing("w1", "w1") == ([], [])
    [os.close(fd) for fd in fds]


def test_a_link_started_while_the_old_one_is_put_away_lives(leaving, monkeypatch):
    """거두는 도중에 사람이 취소했다. 새 다리는 다 거둔 뒤에 뜨고, 산 것으로 보인다."""
    real, new = pclink._let_go, []

    def slow(name, target):
        [row] = pclink.links()
        assert (row["state"], row["why"], row["target"]) == (pclink.OFF, "거두는 중이다", "box")
        new.append(bridge(leaving))
        time.sleep(1)
        assert new[0].row()["state"] == pclink.OFF and "못 멈췄다" in pclink.drop("w1", "box")       # 둘이 함께 거두지도 않는다
        return real(name, target)
    monkeypatch.setattr(pclink, "_let_go", slow)
    state = os.path.join(leaving.home, "run", "link-w1.json")
    with open(state, encoding="utf-8") as f:
        row = json.load(f)
    with open(state, "w", encoding="utf-8") as f:
        json.dump({**row, "state": pclink.LINKED}, f)   # 죽임을 당해 옛말을 남긴 다리
    assert pclink.drop("w1", "box") == ""
    [b] = new
    b.until(pclink.LINKED)
    [row] = pclink.links()
    assert row["alive"] and wait(lambda: permit(leaving))
    second = bridge(leaving)                            # 이름 하나에 다리 하나다
    time.sleep(1)
    assert second.p.poll() is None and b.row()["pid"] == b.p.pid


def test_a_pc_that_is_no_longer_a_worker_has_already_let_go(leaving):
    os.unlink(os.path.join(leaving.far, "owner.json"))
    assert pclink.drop("w1") == "" and permit(leaving) is None


def test_a_link_that_does_not_stop_is_not_dropped(home, sysd, table, monkeypatch):
    """돌고 있는 다리의 거울을 지우면 다시 적힌다."""
    table.put("w1")
    pclink.ensure()
    (home / "mirror" / "w1").mkdir(parents=True)
    monkeypatch.setattr(pclink, "_let_go", lambda *a: pytest.fail("멈추기 앞에 이었다"))
    (sysd.d / "fail-systemctl").write_text("Failed")
    assert "못 멈췄다" in pclink.drop("w1", by_hand=True) and (home / "mirror" / "w1").exists()
    (sysd.d / "fail-systemctl").unlink()
    monkeypatch.setattr(pclink, "_let_go", lambda *a: "")
    fd = neighbor(home, "w1")
    assert "못 멈췄다" in pclink.drop("w1") and (home / "mirror" / "w1").exists()
    os.close(fd)
    assert pclink.drop("w1") == "" and not sysd.up() and not (home / "mirror" / "w1").exists() and not (home / "run" / pclink.WANT).exists()


def test_dropping_one_leaves_the_others_and_the_loopback(home, site, sysd, table, monkeypatch):
    monkeypatch.setattr(pclink, "_let_go", lambda *a: "")
    site(True)
    table.put("w1")
    table.put("w2")
    assert pclink.ensure() == ""
    did(sysd)
    assert pclink.drop("w1") == "" and did(sysd) == [("stop", pclink.link_unit("w1"))] and pclink.link_unit("w2") in sysd.up()
    monkeypatch.setattr(sitecfg, "_cache", (sitecfg.site_path(), {}))               # loopback 이 켜진 줄 모르는 콘솔
    assert pclink.drop("w2") == "" and did(sysd) == [("stop", pclink.link_unit("w2"))] and sysd.up() == set(pclink.units())
    assert (home / "run" / dbdoor.ON_MARK).exists()
    for bad in ("loopback", "../x", ""):
        with pytest.raises(ValueError):
            pclink.drop(bad)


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
    def put(on, mirror=None, errand=None):
        more = "".join(f"loopback_{k} = {'true' if v else 'false'}\n" for k, v in (("mirror", mirror), ("errand", errand)) if v is not None)
        (home / "site.toml").write_text(f"[pc]\nloopback = {'true' if on else 'false'}\n{more}", encoding="utf-8")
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


def test_what_can_not_run_again_is_not_revived(home, site, sysd, monkeypatch):
    """코드의 자리가 워크트리면 지워진 뒤에도 systemd 가 2초마다 되살린다. 배포 사본은 잠깐 빌 수 있어 되살린다."""
    def said():
        got = [x for c in sysd.calls("systemd-run") for x in c if "RestartPreventExitStatus" in x]
        sysd.clear()
        return got
    site(True)
    assert pclink.ensure() == ""
    assert said() == [f"--property=RestartPreventExitStatus={owner.EXIT_NOT_OWNER} {dbdoor.EXIT_GONE} {pclink.EXIT_CHDIR}"] * 2
    monkeypatch.setattr("config.DEPLOY_DIR", WD)
    assert pclink.restart() == ""
    assert said() == [f"--property=RestartPreventExitStatus={owner.EXIT_NOT_OWNER} {dbdoor.EXIT_GONE}"] * 2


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
    (sysd.d / "up").write_text(pclink.units()[1])               # 문이 죽어 있으면 코드가 같아도 문만 띄운다
    assert pclink.restart(if_changed=True) == "" and len(sysd.calls("systemd-run")) == 1
    sysd.clear()
    (d / "dbdoor.py").write_text("새 코드")
    assert pclink.restart(if_changed=True) == "" and len(sysd.calls("systemd-run")) == 2
    sysd.clear()
    assert pclink.restart(if_changed=True) == "" and not sysd.calls("systemd-run")
    site(False)
    assert pclink.restart(if_changed=True) == "" and not sysd.up()      # 배포가 설정을 껐으면 걷는다


def test_mirror_on_and_off_touch_the_link_only(home, site, sysd, tmp_path, monkeypatch):
    """문은 그대로 두고 다리만 다시 띄운다. 끄면 받아 둔 `mirror/loopback` 만 지운다."""
    d = tmp_path / "deployed"
    d.mkdir()
    for f in (*pclink.UNIT_CODE, *pclink.FEED_CODE):
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text(f + ' "--feed"')
    monkeypatch.setattr("config.DEPLOY_DIR", str(d))
    site(True)
    pclink.ensure()
    door, link = pclink.units()
    mark = home / "run" / pclink.MARK
    row = json.loads(mark.read_text())
    assert row.pop("feed") == ""
    mark.write_text(json.dumps(row))                    # 판 2 가 적은 표지에는 그 칸이 없다
    sysd.clear()
    for f in pclink.FEED_CODE:
        (d / f).write_text(f + "새 코드")                # 거울이 꺼졌으면 아무 까닭도 아니다
    assert pclink.ensure() == "" == pclink.restart(if_changed=True)
    assert {c[2] for c in sysd.calls()} == {"is-active"}
    site(True, False)
    assert pclink.ensure() == "" and not sysd.calls("systemd-run")

    def redone():
        got = [c[3] if c[0] == "systemctl" else c[4][7:] for c in sysd.calls() if "is-active" not in c]
        tail = [c[-1] for c in sysd.calls("systemd-run")]
        sysd.clear()
        return got, tail
    redone()
    site(True, True)
    for w1 in ("loopback", "w1"):
        (home / "mirror" / w1).mkdir(parents=True)
        (home / "mirror" / w1 / "live.json").write_text("{}")
    assert pclink.ensure() == "" and redone() == ([link, link], ["--feed"]) and (home / "mirror" / "loopback").exists()
    assert pclink.ensure() == "" == pclink.restart(if_changed=True) and redone() == ([], [])
    (d / "sessfacts.py").write_text("새 코드")
    assert pclink.ensure() == "" and redone() == ([], [])                                # 다시 띄우는 것은 배포다
    assert pclink.restart(if_changed=True) == "" and redone() == ([link, link], ["--feed"])
    os.unlink(d / "claude-plugin/lib/asktext.py")       # 배포 사본에 없는 파일이 있어도 지문이 선다
    assert pclink.restart(if_changed=True) == "" and redone() == ([link, link], ["--feed"])
    assert pclink.restart(if_changed=True) == "" and redone() == ([], [])
    (d / "dbdoor.py").write_text("새 코드")
    assert pclink.restart(if_changed=True) == "" and redone()[0] == [door, door, link, link]
    site(True, False)
    (sysd.d / "fail-systemctl").write_text("Failed")
    assert "못 멈췄다" in pclink.ensure() and (home / "mirror" / "loopback").exists()     # 아직 받고 있을 수 있다
    (sysd.d / "fail-systemctl").unlink()
    redone()
    assert pclink.ensure() == "" and redone() == ([link, link], ["--loopback"])
    assert os.listdir(home / "mirror") == ["w1"]
    assert pclink.ensure() == "" and redone() == ([], [])


def test_every_file_that_shapes_what_the_feeder_sends_restarts_the_link(monkeypatch):
    """빠지면 고친 배포 뒤에 옛 feeder 가 계속 돌고, 그 사실은 판이 달라 콘솔이 모두 버린다."""
    wd, read = os.path.dirname(os.path.abspath(pclink.__file__)), []

    def spy(path, *a, **kw):
        read.append(os.path.relpath(path, wd))
        return open(path, *a, **kw)
    monkeypatch.setattr(sessfacts, "open", spy, raising=False)
    assert sessfacts._fingerprint() == sessfacts.VERSION and len(read) == 4
    seen = {*pclink.UNIT_CODE, *pclink.FEED_CODE}
    assert set(read) <= seen and all(os.path.isfile(os.path.join(wd, f)) for f in seen)
    loaded = set()
    for f in ("feeder.py", "sessfacts.py", "stuck.py"):
        with open(os.path.join(wd, f), encoding="utf-8") as src:
            loaded |= {f"{a.name}.py" for node in ast.parse(src.read()).body if isinstance(node, ast.Import) for a in node.names}
    # `workledger` 는 떠 두기만 쓰고 자기 거울은 떠 두지 않는다
    assert {f for f in loaded if os.path.isfile(os.path.join(wd, f))} - seen == {"workledger.py"}


def test_errands_on_and_off_touch_the_link_only(home, site, sysd, tmp_path, monkeypatch):
    d = tmp_path / "deployed"
    d.mkdir()
    for f in {*pclink.UNIT_CODE, *pclink.FEED_CODE, *pclink.ERRAND_CODE}:
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text(f + ' "--feed"')             # 부탁을 모르는 앞의 배포
    monkeypatch.setattr("config.DEPLOY_DIR", str(d))
    door, link = pclink.units()

    def redone():
        got = [c[3] if c[0] == "systemctl" else c[4][7:] for c in sysd.calls() if "is-active" not in c]
        tail = [c[c.index("--loopback") + 1:] for c in sysd.calls("systemd-run") if "--loopback" in c]
        sysd.clear()
        return got, tail
    site(True, True)
    pclink.ensure()
    assert redone()[1] == [["--feed"]]
    (d / "errand.py").write_text("새 코드")              # 부탁을 껐으면 아무 까닭도 아니다
    assert pclink.restart(if_changed=True) == "" and redone() == ([], [])
    site(True, True, True)
    assert "부탁을 모른다" in pclink.ensure() and redone() == ([], [])
    (d / "pclink.py").write_text('"--feed" "--errand"')
    assert pclink.restart(if_changed=True) == "" and redone() == ([link, door, door, link, link], [["--feed", "--errand"]])
    assert pclink.ensure() == "" == pclink.restart(if_changed=True) and redone() == ([], [])
    (d / "errand.py").write_text("더 새 코드")
    assert pclink.ensure() == "" and redone() == ([], [])
    assert pclink.restart(if_changed=True) == "" and redone() == ([link, link], [["--feed", "--errand"]])
    site(True, False, True)
    assert pclink.ensure() == "" and redone() == ([link, link], [["--errand"]])
    site(True, False, False)
    assert pclink.ensure() == "" and redone() == ([link, link], [[]])
    site(False, False, True)                            # 다리가 없으면 부탁도 없다
    assert pclink.ensure() == "" and not sysd.up() and not pclink.loopback_errand()


def test_every_file_the_errand_child_calls_restarts_the_link():
    """빠지면 고친 배포 뒤에 옛 자식이 옛 방식으로 띄우고 보낸다."""
    wd = os.path.dirname(os.path.abspath(pclink.__file__))
    used = set()
    for name in ("errand.py", "farside.py", "wtread.py", "gather.py", "showhost.py", "issuelow.py"):      # 뒤의 셋은 머리의 import 만 — 몸통 안의 것은 관제소 쪽이 부른다
        with open(os.path.join(wd, name), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree) if name in ("errand.py", "farside.py") else tree.body:
            used |= {f"{a.name}.py" for a in node.names} if isinstance(node, ast.Import) else set()
            used |= {f"{node.module}.py"} if isinstance(node, ast.ImportFrom) else set()
    used = {f for f in used if os.path.isfile(os.path.join(wd, f))} - {"sessionchat.py", "repo_state.py"}      # 관제소만 부른다(정산, 안 닿는 까닭의 조사). 넣으면 화면을 고친 배포마다 부탁이 끊긴다
    used.add("consolecopy_restore.py")                  # `wt_make` 의 몸통이 `pcmove` 안에서 싣는다. 그 파일의 나머지는 관제소 쪽이다
    used.add("repos.py")                                # 함께 쓰는 저장소를 보내는 `gather` 의 몸통과 준비 점검(`pcready.look`)이 싣는다
    used |= {"claude-plugin/lib/permit.py", "claude-plugin/lib/wdtree.py"}      # `git_push` 의 몸통이 허가를 본다(`merge_worker._permit` 가 파일로 싣는다)
    assert {"dispatch.py", "driver.py", "claude_run.py"} <= used
    assert used - {*pclink.UNIT_CODE} == set(pclink.ERRAND_CODE) - {"errand.py"} and "errand.py" in pclink.ERRAND_CODE


def test_an_older_deployed_copy_gets_no_new_word(home, site, sysd, tmp_path, monkeypatch):
    """설정을 배포보다 먼저 켜고 저장소의 코드로 `ensure` 를 불렀다. 멀쩡한 다리를 안 건드리고, 배포하면 켜진다."""
    d = tmp_path / "deployed"
    d.mkdir()
    for f in (*pclink.UNIT_CODE, *pclink.FEED_CODE):
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text(f)
    monkeypatch.setattr("config.DEPLOY_DIR", str(d))
    site(True)
    assert pclink.ensure() == ""
    sysd.clear()
    site(True, True)
    assert "배포한 뒤" in pclink.ensure() and {c[2] for c in sysd.calls()} == {"is-active"}
    assert "배포한 뒤" in pclink.restart() and sysd.calls("systemd-run")[-1][-1] == "--loopback"
    sysd.clear()
    (d / "pclink.py").write_text('ap.add_argument("--feed")')
    assert pclink.restart(if_changed=True) == "" and sysd.calls("systemd-run")[-1][-1] == "--feed"


def test_down_takes_the_door_and_every_link_away_and_ensure_brings_them_back(home, site, sysd, monkeypatch):
    """관제소를 넘기기 앞 — loopback 까지 걷고, 놓을 다리의 목록은 남는다. 붙은 연결이 안 빠지면 시한 뒤에 까닭을 말한다."""
    site(True)
    pclink._put_want([{"name": "w1", "target": "me@w1"}])
    assert pclink.ensure() == ""
    up = {u for u, s in pclink.unit_states().items() if s == "active"}
    assert up == set(pclink.units()) and len(up) == 3
    monkeypatch.setattr(pclink, "DRAIN_SEC", 0)
    monkeypatch.setattr(pclink, "_guests", lambda: 1)
    assert "연결이 1개" in pclink.down(wait=0.1)
    monkeypatch.setattr(pclink, "_guests", lambda: 0)
    assert pclink.down() == "" and not (home / "run" / pclink.MARK).exists() and not (home / "run" / pclink.dbdoor.ON_MARK).exists()
    assert (sysd.d / "up").read_text() == ""
    n = len(sysd.calls("systemd-run"))
    assert pclink.down() == "" and pclink.wants_any() and len(sysd.calls("systemd-run")) == n
    assert pclink.ensure() == "" and len((sysd.d / "up").read_text().split()) == 3


def test_turning_the_loopback_off_drops_the_permit(home, site, sysd):
    """재기만 하던 허가를 남기지 않는다. 그사이 작업자가 된 PC 의 진짜 허가는 둔다 — 걷으면 끊긴 세션이 이어 간다."""
    path = home / "run" / owner.PERMIT

    def off(text):
        site(True, None, True)
        pclink.ensure()
        path.write_text(text)
        site(False)
        assert pclink.ensure() == "" and not (home / "run" / pclink.MARK).exists()
        return path.exists()
    assert not off("b 1 watch\n") and not off("b 1\n")
    site(True)
    pclink.ensure()
    owner.write(False, 2, "lg")
    path.write_text("b 1\n")
    assert pclink.ensure() == "" and path.read_text() == "b 1\n"
    (home / "run" / pclink.MARK).write_text("{}")
    path.write_text("b 1 watch\n")
    assert pclink.ensure() == "" and not path.exists()


def test_turning_everything_off_drops_the_mirror(home, site, sysd, monkeypatch):
    site(True, True)
    pclink.ensure()
    (home / "mirror" / "loopback").mkdir(parents=True)
    site(False, True)
    with monkeypatch.context() as mp:
        mp.setattr(mirror, "forget", lambda pc: (_ for _ in ()).throw(OSError("바쁘다")))
        assert "거울을 못 지웠다" in pclink.ensure() and (home / "run" / pclink.MARK).exists()
    assert pclink.ensure() == "" and not (home / "mirror" / "loopback").exists() and not (home / "run" / pclink.MARK).exists()


def test_off_waits_for_the_ones_still_connected(home, site, sysd, near, monkeypatch):
    """표지부터 지워 새 접속을 돌리고, 붙어 있는 연결이 있으면 문을 두고 다음에 걷는다."""
    monkeypatch.setattr(pclink, "DRAIN_SEC", 0.2)
    site(True)
    pclink.ensure()
    on, where = home / "run" / dbdoor.ON_MARK, os.path.join(near, pclink.DOOR_SOCK)
    assert on.exists()
    with socket.socket(socket.AF_UNIX) as ear, socket.socket(socket.AF_UNIX) as guest:
        ear.bind(where)
        ear.listen()
        assert pclink._guests() == 0                            # 듣는 소켓은 안 센다
        guest.connect(where)
        held, _ = ear.accept()
        site(False)
        assert "1개 남아" in pclink.ensure() and not on.exists() and sysd.up() and (home / "run" / pclink.MARK).exists()
        held.close()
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


# 작업자마다의 다리

def form(name, jobs="session", ssh="", **kw):
    return {"name": name, "ssh": ssh or f"me@{name}", "slots": "1", "jobs": jobs, "session_slots": "2", "on_mode": "always", "rank": "10", **kw}


@pytest.fixture
def table(home):
    """등록 표를 고치고 다리의 목록을 따라가게 한다 — `pcs._dispatch` 가 하는 일을 스레드 없이."""
    conn = tracker.connect()
    conn.execute("DELETE FROM pc")
    conn.commit()

    def put(name, jobs="session", ssh="", **kw):
        fields = pcs.validate(form(name, jobs, ssh, **kw))
        if not pcs.update(conn, name, fields, time.time()):
            pcs.add(conn, fields, time.time())
        return pclink.follow(conn)

    def gone(name):
        pcs.delete(conn, name)
        return pclink.follow(conn)
    yield types.SimpleNamespace(put=put, gone=gone, conn=conn)
    conn.close()


def did(sysd):
    """유닛을 바꾼 부르기만, 차례대로 `(멈춤·띄움, 유닛)`."""
    got = [("stop", c[3]) if c[0] == "systemctl" else ("run", c[4][7:]) for c in sysd.calls() if "is-active" not in c]
    sysd.clear()
    return got


def test_a_row_for_sessions_is_a_link(home, sysd, table):
    """행이 둘이면 유닛이 둘이고 문이 뜬다. 하나를 되돌리면 그것만 멈추고, 모두 되돌리면 아무것도 안 남는다."""
    door, a, b = pclink.units()[0], pclink.link_unit("w1"), pclink.link_unit("w2")
    assert not table.put("here", ssh="local") and not table.put("lg", "run") and not (home / "run").exists()
    assert table.put("w1") and table.put("w2", ssh="w2.example") and not table.put("w2", ssh="w2.example", rank="3")
    assert pclink.wanted(table.conn) == [{"name": "w1", "target": "me@w1"}, {"name": "w2", "target": "w2.example"}]
    assert pclink.ensure() == "" and sysd.up() == {door, a, b}
    [run] = [c for c in sysd.calls("systemd-run") if f"--unit={b}" in c]
    assert run[run.index("--") + 1:] == [sys.executable, os.path.join(WD, "pclink.py"), "run", "--name", "w2", "--target", "w2.example",
                                         "--key", config.PC_SSH_KEY, "--feed", "--errand"]
    assert did(sysd)[0] == ("run", door) and pclink.ensure() == "" and did(sysd) == []
    assert table.put("w1", "run") and pclink.ensure() == "" and did(sysd) == [("stop", a)] and sysd.up() == {door, b}
    assert table.put("w2", ssh="w2.other") and pclink.ensure() == "" and did(sysd) == [("stop", b), ("run", b)]
    assert table.gone("w2") and pclink.ensure() == "" and did(sysd)[0] == ("stop", b) and not sysd.up()
    sysd.clear()
    assert pclink.ensure() == "" == pclink.restart(if_changed=True) and sysd.calls() == []
    assert not {pclink.MARK, pclink.WANT} & set(os.listdir(home / "run"))


def test_only_the_loopback_sends_this_pc_through_the_door(home, site, sysd, table):
    """작업자의 문이 떠 있어도 관제소의 프로그램은 파일로 연다."""
    table.put("w1")
    assert pclink.ensure() == "" and dbdoor.side() == "file" and not (home / "run" / dbdoor.ON_MARK).exists()
    site(True)
    door, loop = pclink.units()[:2]
    sysd.clear()
    assert pclink.ensure() == "" and dbdoor.side() == "door" and did(sysd) == [("run", loop)]
    site(False)
    assert pclink.ensure() == "" and dbdoor.side() == "file" and did(sysd) == [("stop", loop)]
    assert sysd.up() == {door, pclink.link_unit("w1")} and pclink.ensure() == "" and did(sysd) == []


@contextlib.contextmanager
def guest_of(sock):
    """그 자리의 소켓에 붙어 있는 연결 하나."""
    with socket.socket(socket.AF_UNIX) as ear, socket.socket(socket.AF_UNIX) as guest:
        ear.bind(sock)
        ear.listen()
        guest.connect(sock)
        held, _ = ear.accept()
        with held:
            yield


@pytest.fixture
def near(monkeypatch):
    """`run/` 의 소켓을 짧은 자리에 둔다 → 그 폴더."""
    short = shortdir.make()
    monkeypatch.setattr(pclink, "run_path", lambda *a, real=pclink.run_path: os.path.join(short, a[0]) if a and (a[0].startswith("db.") or a[0] == pclink.DOOR_SOCK) else real(*a))
    yield short
    shutil.rmtree(short)


def test_the_loopback_waits_for_its_own_connections_beside_a_worker(home, site, sysd, table, near, monkeypatch):
    """이 PC 의 프로그램은 loopback 다리의 소켓에 붙어 있다. 다리를 멈추면 도는 머지의 트랜잭션을 잃는다. 문의 수로는 못 센다 — 작업자의 연결도 거기 있다."""
    monkeypatch.setattr(pclink, "DRAIN_SEC", 0.2)
    site(True, True, True)
    table.put("w1")
    assert pclink.ensure() == ""
    door, loop = pclink.units()[:2]
    os.symlink("db.0a1b.sock", os.path.join(near, "db.sock"))
    did(sysd)
    with guest_of(os.path.join(near, pclink.DOOR_SOCK)):
        with guest_of(os.path.join(near, "db.0a1b.sock")):
            site(False)
            for _ in range(2):
                assert "1개 남아" in pclink.ensure() and dbdoor.side() == "file" and did(sysd) == [] and loop in sysd.up()
            table.put("w2")                             # 미룬 동안에도 작업자의 다리는 따라간다
            assert "1개 남아" in pclink.ensure() and pclink.link_unit("w2") in sysd.up() and loop in sysd.up()
            site(True, True, True)                      # 도로 켜면 그 다리를 그대로 쓴다
            assert pclink.ensure() == "" and dbdoor.side() == "door" and loop in sysd.up()
            site(False)
            assert "1개 남아" in pclink.ensure()
            did(sysd)
        assert pclink.ensure() == "" and did(sysd) == [("stop", loop)] and door in sysd.up()       # 작업자의 연결은 문에 남아 있다
    assert pclink.ensure() == "" and did(sysd) == []


ELSEWHERE = """import os, socket, sys
kept = []
for path in sys.argv[1:]:
    ear, guest = socket.socket(socket.AF_UNIX), socket.socket(socket.AF_UNIX)
    ear.bind(path)
    ear.listen()
    guest.connect(path)
    kept += [ear, guest, ear.accept()]
print(1, flush=True)
sys.stdin.read()"""


def test_a_virtual_pc_on_this_machine_is_not_a_guest(home, near):
    """가상 PC 시험은 마운트만 따로라 같은 글자의 자리에 붙은 연결이 이 PC 의 소켓 표에 함께 보인다."""
    if why := vpc.missing():
        pytest.skip(why)
    door, mine, other = (os.path.join(near, x) for x in (pclink.DOOR_SOCK, "db.0a1b.sock", "db.ffff.sock"))
    p = subprocess.Popen(["bwrap", "--dev-bind", "/", "/", "--tmpfs", near, "--", sys.executable, "-c", ELSEWHERE, door, other],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert p.stdout.readline() == b"1\n" and {door, other} <= {at for _ino, at in pclink._joined()}
        assert (pclink._guests(), pclink._loop_guests()) == (0, 0)
        os.symlink("db.0a1b.sock", os.path.join(near, "db.sock"))
        with guest_of(door), guest_of(mine):
            assert (pclink._guests(), pclink._loop_guests()) == (1, 1)
    finally:
        p.communicate()


def test_links_come_and_go_beside_a_running_loopback(home, site, sysd, table):
    """머지 워커가 문에 연결을 쥐고 있다."""
    site(True, True, True)
    assert pclink.ensure() == ""
    both = set(pclink.units())
    sysd.clear()
    unit = pclink.link_unit("w1")
    table.put("w1")
    assert pclink.ensure() == "" and did(sysd) == [("stop", unit), ("run", unit)]
    table.put("w1", "run")
    assert pclink.ensure() == "" and did(sysd) == [("stop", unit)] and sysd.up() == both
    (sysd.d / "fail-systemd-run").write_text("nope")
    table.put("w1")
    assert "nope" in pclink.ensure() and dbdoor.side() == "door" and sysd.up() == both       # 작업자의 다리가 못 떠도 문을 안 떠난다


def test_a_deploy_restarts_what_its_code_changed(home, sysd, table, tmp_path, monkeypatch):
    d = tmp_path / "deployed"
    for f in {*pclink.UNIT_CODE, *pclink.FEED_CODE, *pclink.ERRAND_CODE}:
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text(f)
    monkeypatch.setattr("config.DEPLOY_DIR", str(d))
    table.put("w1")
    door, a = pclink.units()[0], pclink.link_unit("w1")
    assert pclink.ensure() == ""
    sysd.clear()
    assert pclink.restart(if_changed=True) == "" and did(sysd) == []
    (d / "errand.py").write_text("새 코드")
    assert pclink.ensure() == "" and did(sysd) == []
    assert pclink.restart(if_changed=True) == "" and did(sysd) == [("stop", a), ("run", a)]
    (d / "dbdoor.py").write_text("새 코드")
    assert pclink.restart(if_changed=True) == "" and did(sysd) == [("stop", door), ("run", door), ("stop", a), ("run", a)]
    assert pclink.restart(if_changed=True) == "" and did(sysd) == []
    (sysd.d / "up").write_text(door)                    # 죽은 다리 때문에 문을 다시 띄우지 않는다
    assert pclink.restart(if_changed=True) == "" and did(sysd) == [("run", a)]


def test_a_deploy_that_cannot_ask_systemd_restarts_nothing(home, site, sysd, table, monkeypatch):
    """답을 못 읽은 것은 「안 떠 있다」가 아니다. 죽은 것은 그것만 띄운다."""
    site(True)
    table.put("w1")
    assert pclink.ensure() == ""
    door, loop, a = pclink.units()
    did(sysd)
    with monkeypatch.context() as m:
        m.setattr(pclink, "unit_states", dict)
        m.setattr(pclink.time, "sleep", lambda sec: None)
        pclink.restart(if_changed=True)
    assert {what for what, _unit in did(sysd)} == {"run"} and sysd.up() == {door, loop, a}
    (sysd.d / "up").write_text(f"{door} {a}")
    assert pclink.restart(if_changed=True) == "" and did(sysd) == [("run", loop)]
    (sysd.d / "up").write_text(f"{loop} {a}")
    assert pclink.restart(if_changed=True) == "" and did(sysd) == [("run", door)]


def test_what_cannot_be_read_does_not_cut_a_worker(home, sysd, table):
    table.put("w1")
    pclink.ensure()
    sysd.clear()
    (home / "run" / pclink.WANT).write_text("{")
    assert pclink.ensure() == "" and did(sysd) == [] and pclink.link_unit("w1") in sysd.up()
    assert pclink.follow(table.conn) and json.loads((home / "run" / pclink.WANT).read_text()) == pclink.wanted(table.conn)


def test_a_name_that_is_not_a_worker_never_reaches_a_unit(home, sysd, table):
    """등록이 이미 막는다. `loopback` 은 등록의 꼴에는 맞지만 이 PC 자신의 다리와 거울의 이름이다."""
    for bad in ("a b", "a%i", "../x", "w1.service", "-x", "W1", "w" * 25, "w\n", ""):
        with pytest.raises(pcs.Refused):
            pcs.validate(form(bad))
    assert not table.put("loopback") and pclink.wanted(table.conn) == []
    (home / "run").mkdir()
    (home / "run" / pclink.WANT).write_text(json.dumps([{"name": "../x", "target": "a"}, {"name": "loopback", "target": "a"}]))
    assert pclink.ensure() == "" and sysd.calls() == []


@pytest.fixture
def outside(home, sysd, table, monkeypatch):
    """`wake` 가 띄우는 새 프로세스가 이 시험의 등록 표를 본다."""
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", table.conn.execute("PRAGMA database_list").fetchone()[2])
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", "")


def idle():
    return wait(lambda: not pclink._waking.locked() and not pclink._woken.is_set())


def test_saving_the_card_wakes_the_link(home, sysd, table, outside):
    assert pcs._dispatch("add", form("lg", "run"), "t", time.time())[0] == 200 and not (home / "run").exists()
    assert pcs._dispatch("add", form("w1"), "t", time.time())[0] == 200
    wait(lambda: pclink.link_unit("w1") in sysd.up())
    assert pcs._dispatch("delete", {"name": "w1"}, "t", time.time())[0] == 200
    wait(lambda: not sysd.up() and not (home / "run" / pclink.MARK).exists())


def test_a_deployed_console_has_no_bin_folder(home, sysd, table, outside, tmp_path):
    """배포가 놓는 것은 최상위 `*.py` 와 몇 폴더다. 거기서 저장해도 다리가 뜬다."""
    d = tmp_path / "deployed"
    shutil.copytree(os.path.join(WD, "claude-plugin", "lib"), d / "claude-plugin" / "lib")
    for f in pathlib.Path(WD).glob("*.py"):
        shutil.copy(f, d)
    pcs.add(table.conn, pcs.validate(form("w1")), time.time())
    code = "import pclink, tracker\npclink.wake(tracker.connect())\nwhile pclink._waking.locked() or pclink._woken.is_set(): pclink.time.sleep(0.05)\nprint(pclink.__file__)"
    p = subprocess.run([sys.executable, "-c", code], cwd=d, env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"}, capture_output=True, text=True, timeout=120)
    assert p.stdout.strip() == str(d / "pclink.py") and p.stderr == "" and pclink.link_unit("w1") in sysd.up()


def test_a_wake_that_failed_is_told_until_it_works(home, sysd, table, outside, capfd, monkeypatch):
    (sysd.d / "fail-systemd-run").write_text("nope")
    assert pcs._dispatch("add", form("w1"), "t", time.time())[0] == 200
    failed = wait(lambda: pclink.status()["failed"])
    idle()
    assert "nope" in failed["why"] and failed["at"] and "nope" in capfd.readouterr().err
    assert cli(capfd, "status")[1].count("맞추다 졌다") == 1
    (sysd.d / "fail-systemd-run").unlink()
    assert pclink.ensure() == "" and pclink.status()["failed"] is None
    monkeypatch.setattr(sys, "executable", "/bin/false")                        # 뜨지도 못했다
    pclink._afresh("ensure")
    assert "종료 코드 1" in pclink.status()["failed"]["why"] and "종료 코드 1" in capfd.readouterr().err
    monkeypatch.setattr(sys, "executable", str(home / "none"))
    pclink._afresh("ensure")
    assert "FileNotFoundError" in pclink.status()["failed"]["why"]


def test_a_console_older_than_the_site_file_keeps_its_hands_off(home, site, sysd, table, outside, monkeypatch):
    """사이트 설정은 프로세스마다 한 번 읽힌다. 콘솔이 뜬 뒤에 loopback 을 켰거나 껐는데 그 콘솔에서 카드를 저장한다."""
    site(True)
    fresh = sitecfg._data()
    assert pclink.ensure() == ""
    loop = pclink.units()[1]
    monkeypatch.setattr(sitecfg, "_cache", (sitecfg.site_path(), {}))               # 이 콘솔은 꺼진 줄 안다
    assert not pclink.loopback()
    did(sysd)
    assert pcs._dispatch("add", form("w1"), "t", time.time())[0] == 200
    wait(lambda: pclink.link_unit("w1") in sysd.up())
    assert pcs._dispatch("delete", {"name": "w1"}, "t", time.time())[0] == 200
    wait(lambda: pcs.get(table.conn, "w1") is None)                                 # 빼는 걸음(`pcleave`)이 다 걷고 행을 지웠다
    idle()
    assert {u for _what, u in did(sysd)} == {pclink.link_unit("w1")} and (home / "run" / dbdoor.ON_MARK).exists()
    site(False)
    assert pclink.ensure() == "" and not sysd.up()
    monkeypatch.setattr(sitecfg, "_cache", (sitecfg.site_path(), fresh))            # 이번에는 켜진 줄 안다
    assert pclink.loopback() and pcs._dispatch("add", form("w1"), "t", time.time())[0] == 200
    wait(lambda: pclink.link_unit("w1") in sysd.up())
    idle()
    assert loop not in sysd.up() and not (home / "run" / dbdoor.ON_MARK).exists()


def test_saves_in_a_row_run_one_at_a_time_and_the_last_one_counts(home, table, monkeypatch):
    runs, go = [], threading.Event()
    monkeypatch.setattr(pclink, "_afresh", lambda *a: (runs.append(a), go.wait(10)))
    pcs.add(table.conn, pcs.validate(form("w1")), time.time())
    pclink.wake(table.conn)
    assert wait(lambda: runs) == [("ensure", "--follow")]
    began = time.monotonic()
    for _ in range(4):
        pclink.wake(table.conn)
    assert time.monotonic() - began < 1 and len(runs) == 1
    go.set()
    idle()
    assert runs == [("ensure", "--follow")] * 2
    pclink.follow(table.conn)
    pclink.wake(table.conn)                             # 달라진 것이 없으면 아무것도 안 띄운다
    idle()
    assert len(runs) == 2


def test_the_table_is_read_again_inside_the_lock(home, table):
    """앞서 읽은 표로 그사이 더한 작업자를 지우지 않는다."""
    pcs.add(table.conn, pcs.validate(form("w1")), time.time())
    with pclink._units_lock(True):
        path = table.conn.execute("PRAGMA database_list").fetchone()[2]

        def late():
            with contextlib.closing(tracker.connect(path)) as mine:
                pclink.follow(mine)
        t = threading.Thread(target=late)
        t.start()
        t.join(0.5)
        assert t.is_alive() and not (home / "run" / pclink.WANT).exists()
        pcs.add(table.conn, pcs.validate(form("w2")), time.time())
    t.join(10)
    assert [r["name"] for r in json.loads((home / "run" / pclink.WANT).read_text())] == ["w1", "w2"]


def test_the_status_counts_the_workers(home, site, sysd, table, monkeypatch, capsys):
    monkeypatch.setattr(pclink, "_listening", lambda name: name == "door.sock")
    assert pclink.status()["ok"] is True
    table.put("w1")
    pclink.ensure()
    got = pclink.status()
    assert got["ok"] is False and got["want"] == ["w1"] and list(got["units"]) == [pclink.units()[0], pclink.link_unit("w1")]
    assert "표지가 남았다" not in cli(capsys)[1]                # 끊긴 작업자는 걷을 것이 아니다
    fd = neighbor(home, "w1")
    assert pclink.status()["ok"] is True
    site(True)                                          # loopback 까지 켜면 그 다리도 돼야 한다
    assert pclink.status()["ok"] is False
    os.close(fd)


def test_the_five_minute_check_follows_the_table(home, sysd, table, monkeypatch):
    """콘솔이 저장하고 다리를 맞추기 앞에 죽었다. 작업자가 없는 관제소에서는 DB 도 안 연다."""
    opened, board = [], tmp_board(home, monkeypatch)
    fn = lambda: opened.append(1) or tracker.connect()      # noqa: E731
    pclink.tend(fn)
    board([{"name": "here", "ssh": "local", "jobs": "session"}, {"name": "lg", "ssh": "lg", "jobs": "run"}])
    pclink.tend(fn)
    assert not opened and sysd.calls() == []
    pcs.add(table.conn, pcs.validate(form("w1")), time.time())
    board([{"name": "w1", "ssh": "me@w1", "jobs": "session"}])
    pclink.tend(fn)
    assert opened and pclink.link_unit("w1") in sysd.up()
    board([])
    pcs.delete(table.conn, "w1")
    pclink.tend(fn)
    assert not sysd.up() and not (home / "run" / pclink.MARK).exists()
    opened.clear()
    pclink.tend(fn)
    assert not opened


def tmp_board(home, monkeypatch):
    monkeypatch.setattr(config, "PCS_STATE_PATH", str(home / "pcs.json"))
    return lambda rows: (home / "pcs.json").write_text(json.dumps({"ts": 1, "pcs": rows}))


def test_a_save_stands_even_when_the_link_cannot_follow(home, table, monkeypatch, capsys):
    monkeypatch.setattr(pclink, "wanted", lambda conn: 1 / 0)
    assert pcs._dispatch("add", form("w1"), "t", time.time())[0] == 200 and "ZeroDivisionError" in capsys.readouterr().err


def test_a_unit_left_over_is_told(home, site, sysd, capsys):
    site(True)
    pclink.ensure()
    site(False)
    assert "표지가 남았다" in cli(capsys)[1]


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


def test_status(home, site, capsys, monkeypatch):
    rc, out = cli(capsys)
    assert rc == 0 and out == "[pc] loopback: 꺼짐\n"
    site(True)
    pclink._make_run()
    (home / "run" / "link-loopback.json").write_text(json.dumps({"state": pclink.LINKED, "since": "2026-12-28T10:00:00", "why": ""}))
    (home / "run" / "link-lg.json").write_text("{")
    rc, out = cli(capsys, "status")
    assert rc == 1 and "문(door.sock): 안 듣는다" in out and "프로세스 없음(마지막 말: 이어짐)" in out and "lg — " in out
    assert not any(x in out for x in ("거울", "loopback_mirror", "부탁", "loopback_errand"))
    site(True, True)
    (home / "run" / "link-loopback.json").write_text(json.dumps({"state": pclink.LINKED, "mirror": {
        "live": "2026-12-28T10:00:07", "bytes": 12_340_000, "why": "No space left on device"}}))
    out = cli(capsys, "status")[1]
    assert "[pc] loopback_mirror: 켜짐" in out and "거울 — 산 목록 2026-12-28T10:00:07, 받은 것 12.3MB, No space left on device" in out
    held = pclink._held
    monkeypatch.setattr(pclink, "_held", lambda p: True)        # 꽉 찬 디스크에 까닭을 못 적은 다리 — 산 목록의 나이로 말한다
    row = {"state": pclink.LINKED, "mirror": {"live": "2026-12-28T10:00:07", "bytes": 1, "why": ""}}
    (home / "run" / "link-loopback.json").write_text(json.dumps(row))
    (home / "mirror" / "loopback").mkdir(parents=True)
    (home / "mirror" / "loopback" / "live.json").write_text('{"v": 1, "pc": "loopback", "rows": [], "boot": "", "at": 1}')
    assert "초째 안 온다" not in cli(capsys, "status")[1]
    os.utime(home / "mirror" / "loopback" / "live.json", (time.time() - 60,) * 2)
    assert re.search(r"산 목록이 6\d초째 안 온다", cli(capsys, "status")[1])
    row["errand"] = {"up": True, "code": "", "running": 2, "why": "errand 가 끝났다(종료 코드 1)", "at": "2026-12-28T10:00:07"}
    (home / "run" / "link-loopback.json").write_text(json.dumps(row))
    site(True, True, True)
    out = cli(capsys, "status")[1]
    assert "[pc] loopback_errand: 켜짐" in out
    assert "    부탁 — 받는다, 도는 것 2개, 마지막 까닭 2026-12-28T10:00:07 errand 가 끝났다(종료 코드 1)\n" in out + "\n"
    assert "허가" not in out
    row.update(permit="2026-12-28T10:00:09", permit_why="No space left on device")
    (home / "run" / "link-loopback.json").write_text(json.dumps(row))
    assert "    작업 허가 — 마지막으로 준 때 2026-12-28T10:00:09, 짝이 못 적었다: No space left on device\n" in cli(capsys, "status")[1] + "\n"
    monkeypatch.setattr(pclink, "_held", held)
    assert "부탁 — 못 받는다" in cli(capsys, "status")[1]        # 죽은 다리의 「받는다」는 옛말이다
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
        [ssh] = far.ends("ssh")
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


def test_real_ssh_cut_in_the_middle_of_an_errand(monkeypatch):
    """진짜 ssh 를 부탁이 도는 가운데 죽인다. 부르는 쪽은 「모른다」를 듣고, 떼어진 자식이 마저 해 장부에 적은 답을 새 다리가 찾아 준다."""
    if why := _ssh_works():
        pytest.skip(f"ssh localhost 가 묻지 않고는 안 된다: {why}")
    far = Far()
    try:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
        env.update(WATCHDOG_HOME=far.home, WATCHDOG_PLUGIN_PATH="", WATCHDOG_PLUGINS="")
        monkeypatch.setenv("WATCHDOG_HOME", far.home)
        b = Bridge.__new__(Bridge)
        b.far, b.name = far, "loopback"
        b.p = far.spawn([sys.executable, os.path.join(WD, "pclink.py"), "run", "--name", "loopback", "--target", "localhost", "--loopback", "--errand"],
                        env=env)
        up(b)
        deaf = far.spawn([sys.executable, "-c", "import signal, time; signal.signal(15, signal.SIG_IGN); print(1, flush=True); time.sleep(300)"])
        deaf.stdout.readline()                          # SIGTERM 을 안 듣는다 — 부탁이 몇 초 걸린다
        end = together(lambda: _kill(deaf.pid, NEWS[0]))
        time.sleep(1)
        [ssh] = far.ends("ssh")
        assert deaf.poll() is None
        os.kill(ssh, signal.SIGKILL)
        assert end() == ["unsure"] and deaf.poll() is None
        wait(lambda: deaf.poll() is not None)           # 다리가 끊긴 뒤에도 하던 일은 끝까지 갔다
        up(b)
        state, got = wait(lambda: (x := errand.ask_what("loopback", NEWS[0]))[0] != "started" and x)
        assert state in ("done", "failed") and "gone" in got       # 답이 있다. 걷히는 것을 언제 봤나는 시험의 `poll` 이 정한다
        b.p.terminate()
        assert b.p.wait(15) == 0
        wait(lambda: not far.living())
    finally:
        far.close()


def test_real_ssh_of_the_window_dies_and_stands_alone(monkeypatch):
    """진짜 ssh 의 `-N` 으로 창구가 서고, 그것만 죽이면 그것만 다시 서고, 다리를 `kill -9` 하면 함께 사라진다."""
    if why := _ssh_works():
        pytest.skip(f"ssh localhost 가 묻지 않고는 안 된다: {why}")
    far = Far()
    try:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
        env.update(WATCHDOG_HOME=far.home, WATCHDOG_PLUGIN_PATH="", WATCHDOG_PLUGINS="")
        monkeypatch.setenv("WATCHDOG_HOME", far.home)
        b = Bridge.__new__(Bridge)
        b.far, b.name = far, "loopback"
        b.p = far.spawn([sys.executable, os.path.join(WD, "pclink.py"), "run", "--name", "loopback", "--target", "localhost", "--loopback", "--errand"],
                        env=env)
        wait(lambda: b.row().get("far", {}).get("up"))
        [pid], since = far.ends("ssh", window=True), b.row()["since"]
        os.kill(pid, signal.SIGKILL)
        wait(lambda: not b.row()["far"]["up"])
        wait(lambda: b.row()["far"]["up"])
        assert farside.ask("loopback", "ping", {}, timeout=5)[1] == b"" and b.row()["since"] == since and len(far.ends("ssh", window=True)) == 1
        b.p.kill()
        wait(lambda: not far.living())
    finally:
        far.close()


def _kill(pid, id):
    try:
        return errand.call("loopback", "kill", {"pid": pid, "start": pcagent._who(pid)[2]}, id=id)
    except errand.Unsure:
        return "unsure"
