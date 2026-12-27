"""누구의 작업자인지 듣기 앞에는 문을 안 연다(이슈 #20676 판 7) — 다른 관제소의 작업자를 말없이 뺏지 않나, 새 작업자와 코드가 옛것인 작업자는 그래도 이어지나.

`pcagent` 와 창구는 진짜 프로세스이고 ssh 만 가짜다. 부탁의 자식은 창구를 놓고 제 코드를 말하는 가짜다."""
import json
import os
import socket
import subprocess
import sys

import pytest

import owner
import pccheck
import pclink
import pcready
import pcs
from link_fake import WD, Far, ask, wait
from test_pcagent_link import ASKED, errander
from test_pclink import ECHO, Bridge, SAME, same

KID = f"""sys.path.insert(0, {WD!r})
OLD
import owner, farside
farside.keep()
""" + ECHO
OLD = f"sys.path.insert(0, D)\nos.environ['PYTHONPATH'] = {WD!r}"       # 곁에 놓은 옛 `farside.py` 를 싣는다
ROW = {"name": "w1", "ssh": "box", "slots": 2, "jobs": "session", "session_slots": 2, "only_on_power": 0, "only_on_net": "", "session_up": True}
NAMES = {"FAR_GAP_SEC": 0.2, "FAR_BAD_SEC": 0.3, "FAR_SEC": 0.5, "REFUSED_SEC": 1, "NAME_LATE_SEC": 0.5}


@pytest.fixture
def two(monkeypatch):
    f = Far(more=ASKED + SAME)
    same(f)
    monkeypatch.setenv("WATCHDOG_HOME", f.home)
    f.owner(f.home, True, 1)
    os.mkdir(os.path.join(f.far, "run"), 0o700)
    f.door()
    yield f
    f.close()


def go(f, **kw):
    return Bridge(f, loopback=False, errand=True, name="w1", ask_name=True, const=NAMES, **kw)


def kid(f, old=False):
    if old:
        with open(os.path.join(WD, "farside.py"), encoding="utf-8") as src:
            text = src.read()
        cell = ', "owner": list(owner.state())'
        assert text.count(cell) == 1
        os.makedirs(os.path.join(f.d, "code"), exist_ok=True)
        with open(os.path.join(f.d, "code", "farside.py"), "w", encoding="utf-8") as out:
            out.write(text.replace(cell, ""))
    errander(f, KID.replace("OLD\n", OLD + "\n" if old else ""))


def doors(f):
    """지금까지의 이음마다 문으로 넘긴 자리."""
    return [a[a.index("-R") + 1].rpartition("/")[2] for a in f.calls() if "-R" in a]


def theirs(f, gen=1, name="hubB"):
    owner.write(False, gen, name, f.far)


def test_our_worker_gets_the_door_only_after_it_said_our_name(two):
    kid(two)
    two.owner(two.far, False, 1)
    b = go(two)
    b.until(pclink.LINKED)
    assert doors(two) == ["closed.sock", "door.sock"] and ask(two.far) == b"PING"
    wait(lambda: b.row()["errand"]["up"])


def test_another_hubs_live_bridge_is_not_touched(two, monkeypatch):
    """거기 창구가 살아 있으면 잇기 앞에 안다 — 그 관제소의 소켓도 허가도 그대로다."""
    theirs(two)
    run = os.path.join(two.far, "run")
    bs = socket.socket(socket.AF_UNIX)
    bs.bind(os.path.join(run, "db.bbbbbbbb.sock"))
    bs.listen()
    two.ears.append(bs)
    os.symlink("db.bbbbbbbb.sock", os.path.join(run, "db.sock"))
    open(os.path.join(run, owner.PERMIT), "w").close()
    serve = f"import sys, os, time; sys.path.insert(0, {WD!r}); import farside; farside.keep(); time.sleep(600)"
    two.spawn([sys.executable, "-c", serve], env={**os.environ, "WATCHDOG_HOME": two.far})
    wait(lambda: os.path.exists(os.path.join(run, "far.sock")))
    b = go(two)
    assert "hubB" in b.until(pclink.REFUSED)["why"]
    assert two.calls() == [] and os.readlink(os.path.join(run, "db.sock")) == "db.bbbbbbbb.sock" and os.path.exists(os.path.join(run, "db.bbbbbbbb.sock"))
    assert pclink._clear("w1", "box", False) == [] and two.calls() == [] and os.path.exists(os.path.join(run, owner.PERMIT)), "뺄 때도 안 잇는다"


def test_a_mismatch_ends_it_and_only_a_person_brings_it_back(two, monkeypatch):
    kid(two)
    theirs(two)
    b = go(two)
    b.until(pclink.REFUSED, "hubB")
    assert doors(two) == ["closed.sock"] and ask(two.far) == b"" and not os.path.exists(os.path.join(two.far, "run", owner.PERMIT))
    assert pccheck.takes_link(ROW, 1) == ("other", "1 hubB")
    front = pcs._own_item("box", WD, owner.mine(), pccheck.takes_link(ROW, 1), "w1")
    assert front["level"] == "block" and "1 tower hubB" in front["cmd"] and front["cmd"].endswith("/pc check w1")
    n = len(two.calls())
    owner.write(False, 1, "tower", two.far)                 # 명령의 앞쪽. 창구가 안 살아 있으면 다리는 아직 모른다
    with pytest.raises(AssertionError):
        wait(lambda: len(two.calls()) > n, 3)
    pccheck._reheard(ROW)                                    # 명령의 뒤쪽이자 「다시 점검」
    b.until(pclink.LINKED)
    assert ask(two.far) == b"PING" and pclink.theirs("w1", "box") is None


def test_a_name_changed_while_linked_is_heard_at_the_next_knock(two):
    kid(two)
    two.owner(two.far, False, 1)
    b = go(two)
    b.until(pclink.LINKED)
    theirs(two)
    b.until(pclink.REFUSED, "hubB")
    wait(lambda: ask(two.far) == b"")


def test_code_that_cannot_say_a_name_keeps_the_door_shut_and_says_so(two):
    """배포 도중 — 옛 창구와 새 관제소. 보낼 코드도 같으니 더 할 것이 없다."""
    kid(two, old=True)
    two.owner(two.far, False, 1)
    b = go(two)
    b.until(pclink.DIALING, "아직 못 들어")
    assert set(doors(two)) == {"closed.sock"} and not b.row()["errand"]["up"] and b.row()["on"]


@pytest.mark.parametrize("has,dumb,sure,step", [
    ("", False, False, "put"), ("0ld", False, False, ""), ("0ld", True, False, "put"), ("c0de", True, False, ""), ("0ld", False, True, "conf")])
def test_what_goes_to_a_pc_before_its_name(tmp_path, monkeypatch, has, dumb, sure, step):
    """코드가 없는 새 작업자와 옛 코드의 작업자에는 코드만 먼저 간다. 토큰은 이름을 들은 뒤다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    link = pclink.Link("w1", "box", errand=True)
    assert not link.sure and link.dark()
    link.sure, link.dumb, link.code.has = sure, dumb, has
    link.code.want = link.code.kit.Want("c0de", "", {})
    assert link.code._next() == step
    assert link.sure or "아직 못 들었다" in link.code.no("c0de", "")


def test_an_old_hub_ignores_the_new_cell_and_garbage_is_not_a_name():
    assert pclink._named({"ok": True, "pid": 1}) == () and pclink._named({"ok": False, "code": "busy"}) is None
    for bad in (None, [], [False, 0, "x"], ["no", 0, "x", ""], [False, 0, None, ""]):
        assert pclink._named({"ok": True, "owner": bad}) is None
    assert pclink._named({"ok": True, "owner": [False, 0, "x", ""]}) == owner.Owner(False, 0, "x", "")


@pytest.mark.parametrize("whose", [None, (), owner.Owner(False, 0, "", "못 읽었다"), owner.Owner(True, 0, "tower", "")])
def test_not_knowing_is_not_ours(tmp_path, monkeypatch, whose):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    link = pclink.Link("w1", "box", errand=True)
    link.called(whose)
    assert not link.sure and link.dark() and pclink.theirs("w1", "box") is None


def test_links_that_never_ask_are_as_they_were(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    for kw in ({"loopback": True, "errand": True}, {"loopback": True}, {}):
        link = pclink.Link("loopback", "localhost", **kw)
        assert link.sure and not link.dark() and link.argv("0123abcd")[link.argv("0123abcd").index("-R") + 1].endswith(":" + pclink.run_path("door.sock"))


# ── 창구가 안 떠도 자식의 첫 줄이 이름을 말한다 ──────────────────────────

# 창구를 안 놓는 자식. `up` 에 이름을 싣는 것은 진짜 `errand.serve` 와 같다(`test_pccode.py` 가 고정한다)
TOLD = f"""sys.path.insert(0, {WD!r})
import owner
say({{"errand": "up", "code": "", "owner": list(owner.state())}})"""


def mute_window(f, answer=""):
    """붙기는 되는 창구 — `answer` 가 빈 글이면 아무 말도 안 하고(늦다), 아니면 그 줄을 말한다."""
    path = os.path.join(f.far, "run", "far.sock")
    serve = ("import socket, sys, time\ns = socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(64); keep = []\n"
             "while True:\n    c = s.accept()[0]; keep.append(c)\n    if sys.argv[2]:\n        c.recv(4096); c.sendall(sys.argv[2].encode() + b'\\n'); c.close()")
    f.spawn([sys.executable, "-c", serve, path, answer])
    wait(lambda: os.path.exists(path))


def test_a_child_that_says_our_name_opens_the_door_without_a_window(two):
    errander(two, TOLD)
    two.owner(two.far, False, 1)
    b = go(two)
    b.until(pclink.LINKED)
    assert doors(two) == ["closed.sock", "door.sock"] and ask(two.far) == b"PING"
    wait(lambda: os.path.exists(os.path.join(two.far, "run", owner.PERMIT)))


def test_a_child_that_says_another_name_ends_the_bridge_like_the_window(two):
    errander(two, TOLD)
    theirs(two)
    go(two).until(pclink.REFUSED, "hubB")
    assert doors(two) == ["closed.sock"] and pclink.theirs("w1", "box")["owner"] == "hubB"
    assert not os.path.exists(os.path.join(two.far, "run", owner.PERMIT))


@pytest.mark.parametrize("said", [{"errand": "up", "code": "0ld"}, {"errand": "down", "why": "끝났다(1)"}])
def test_a_child_that_cannot_say_a_name_gets_new_code(tmp_path, monkeypatch, said):
    """칸이 없는 옛 코드와 자꾸 죽는 자식. 창구가 살아 있든 아니든 보낼 것이 다르면 새 코드가 간다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    link = pclink.Link("w1", "box", errand=True)
    link.code.has, link.code.want = "0ld", link.code.kit.Want("c0de", "", {})
    monkeypatch.setattr(link.asks, "gate", lambda **k: None)
    link.asks.heard(said, b"")
    assert link.code._next() == "put" and not link.sure


# ── 바쁘거나 늦은 창구는 「창구가 없다」가 아니다 ────────────────────────

BUSY = json.dumps({"ok": False, "code": "busy", "why": "자리가 없다"})


@pytest.mark.parametrize("answer", ["", BUSY, "깨진 말"])
def test_a_busy_or_slow_window_is_not_linked_over(two, answer):
    theirs(two)
    run = os.path.join(two.far, "run")
    bs = socket.socket(socket.AF_UNIX)
    bs.bind(os.path.join(run, "db.bbbbbbbb.sock"))
    bs.listen()
    two.ears.append(bs)
    os.symlink("db.bbbbbbbb.sock", os.path.join(run, "db.sock"))
    mute_window(two, answer)
    b = Bridge(two, loopback=False, errand=True, name="w1", ask_name=True, const={**NAMES, "NAME_SEC": 1})
    b.until(pclink.CUT, "누구의 것인지 말하지 않는다")
    n = len(two.calls(".far"))
    wait(lambda: len(two.calls(".far")) >= n + 2)           # 다시 묻는다
    assert doors(two) == [] and os.readlink(os.path.join(run, "db.sock")) == "db.bbbbbbbb.sock" and os.path.exists(os.path.join(run, "db.bbbbbbbb.sock"))


def test_our_own_worker_is_not_kept_away_by_a_window_that_stays_busy(two):
    errander(two, TOLD)
    two.owner(two.far, False, 1)
    mute_window(two, BUSY)
    b = Bridge(two, loopback=False, errand=True, name="w1", ask_name=True, const={**NAMES, "NAME_HOLD_SEC": 1})
    b.until(pclink.LINKED)
    assert doors(two) == ["closed.sock", "door.sock"] and ask(two.far) == b"PING"


# ── 벌마다의 이름 ───────────────────────────────────────────────────────────

def test_named_installs_differ_and_the_default_one_stays(tmp_path, monkeypatch):
    host = socket.gethostname()
    names = set()
    for d in ("a/wd-one", "a/wd-two", "b/wd-one"):
        monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / d))
        names.add(owner.mine()[1])
    assert len(names) == 3 and all(n.startswith(host + "/wd-") for n in names)
    monkeypatch.setattr(owner.wdhome, "is_default", lambda: True)
    assert owner.mine() == (0, host)


def test_a_worker_a_named_install_marked_before_is_told_how_to_go_on(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "hub"))
    far, own = tmp_path / "far", owner.mine()
    owner.write(False, 0, socket.gethostname(), str(far))
    [i] = pcready._owner_items("box", list(owner.state(str(far))), own, "w1")
    assert i["level"] == "block" and "가르기 전에" in i["fix"] and i["cmd"].endswith("/pc check w1") and "WATCHDOG_HOME=" in i["cmd"]
    [other] = pcready._owner_items("box", [False, 0, "hubB", ""], own, "w1")
    assert "가르기 전에" not in other["fix"]
    with open(os.path.join(WD, "pcown.py"), "rb") as f:
        words = ["0", own[1], socket.gethostname()]
        p = subprocess.run([sys.executable, "-", *words], stdin=f, env={**os.environ, "WATCHDOG_HOME": str(far)}, capture_output=True)
    assert p.returncode == 0 and json.loads((far / "owner.json").read_text())["owner"] == own[1]
    assert pcready._owner_items("box", list(owner.state(str(far))), own, "w1") == []


def test_what_a_shut_link_costs_a_bridge_whose_window_is_dead(two):
    """남는 틈 — 다른 관제소의 다리는 살았는데 그 창구만 죽어 있으면 잇기 앞에 모른다. 문은 안 열지만 짝이 그 다리의 소켓을 걷는다."""
    kid(two)
    theirs(two)
    run = os.path.join(two.far, "run")
    bs = socket.socket(socket.AF_UNIX)
    bs.bind(os.path.join(run, "db.bbbbbbbb.sock"))
    bs.listen()
    two.ears.append(bs)
    os.symlink("db.bbbbbbbb.sock", os.path.join(run, "db.sock"))
    go(two).until(pclink.REFUSED, "hubB")
    assert doors(two) == ["closed.sock"] and not os.path.exists(os.path.join(run, "db.bbbbbbbb.sock"))
    wait(lambda: not os.path.lexists(os.path.join(run, "db.sock")))
