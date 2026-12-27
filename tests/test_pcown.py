"""작업자의 주인 파일을 놓는 한 줄(이슈 #20676 판 7) — 화면이 준 명령 하나로 다리가 이어지나, 남의 PC 를 말없이 안 뺏나.

`pcagent` 는 진짜 프로세스이고 ssh 만 가짜다(`link_fake`)."""
import json
import os
import re
import sqlite3
import subprocess
import sys

import pytest

import config
import owner
import pcagent
import pccheck
import pclink
import pcown
import pcs
import slimdb
from link_fake import WD, ask, wait
from test_pccheck import PROBE, STAT
from test_pclink import Bridge, far  # noqa: F401

ROW = {"name": "t", "ssh": "box", "slots": 2, "jobs": "session", "session_slots": 2, "only_on_power": 0, "only_on_net": "", "session_up": True}


def put(root, *argv, **env):
    """그 PC 에서 도는 꼴 — 관제소의 코드도 로캘도 없이 표준 입력으로 받는다. → `(종료 코드, 말)`"""
    with open(os.path.join(WD, "pcown.py"), "rb") as f:
        p = subprocess.run([sys.executable, "-", *map(str, argv)], stdin=f, capture_output=True, cwd="/", timeout=30,
                           env={"PATH": os.environ["PATH"], "LC_ALL": "POSIX", "WATCHDOG_HOME": str(root), **env})
    return p.returncode, (p.stdout + p.stderr).decode("utf-8")


@pytest.fixture
def root(tmp_path):
    return tmp_path / "wd"


def body(root):
    with open(root / "owner.json", encoding="utf-8") as f:
        return f.read()


# ── 적는 것과 안 적는 것 ────────────────────────────────────────────────────

def test_a_bare_pc_becomes_a_worker_in_the_form_the_others_read(root):
    rc, said = put(root, 3, "tower-hp")
    assert rc == 0 and "tower-hp" in said and "저절로" in said
    assert owner.state(str(root)) == owner.Owner(False, 3, "tower-hp", "") and pcagent._link_owner(str(root)) == (False, 3)
    keys = json.loads(body(root)).keys()
    other = root.parent / "o"
    owner.write(False, 3, "tower-hp", str(other))
    assert json.loads(body(other)).keys() == keys and sorted(os.listdir(other)) == sorted(os.listdir(root))
    was = body(root)
    assert put(root, 3, "tower-hp")[0] == 0 and body(root) == was
    assert put(root, 4, "tower-hp")[0] == 0 and owner.state(str(root)).gen == 4


def test_no_state_folder_in_the_environment_means_the_home(tmp_path):
    assert put("", 0, "hub", HOME=str(tmp_path))[0] == 0 and owner.state(str(tmp_path / ".watchdog")).owner == "hub"


@pytest.mark.parametrize("now,said", [
    ('{"gen": 0, "here": false, "owner": "tower"}', "다른 관제소 tower"), ('{"gen": 0, "here": false, "owner": ""}', "이름을 안 적은 관제소"),
    ('{"gen": 5, "here": false, "owner": "hub"}', "번호 5"), ('{"gen": 5, "here": false, "owner": "tower"}', "tower"),
    ('{"gen": 0, "here": true, "owner": "hub"}', "관제소 PC 다"), ("{", "못 읽는다"), ("[]", "꼴이 다르다")])
def test_what_belongs_to_another_is_told_and_kept(root, now, said):
    root.mkdir()
    (root / "owner.json").write_text(now, encoding="utf-8")
    rc, text = put(root, 2, "hub")
    assert rc == 1 and text.startswith("안 바꿨다") and said in text and body(root) == now


def test_taking_a_worker_from_another_hub_needs_its_name(root):
    root.mkdir()
    (root / "owner.json").write_text('{"gen": 1, "here": false, "owner": "tower"}', encoding="utf-8")
    assert put(root, 1, "hub", "other")[0] == 1 and owner.state(str(root)).owner == "tower"
    rc, said = put(root, 1, "hub", "tower")
    assert rc == 0 and "tower 에서 떼어 왔다" in said and owner.state(str(root)) == owner.Owner(False, 1, "hub", "")
    for now in ('{"gen": 9, "here": false, "owner": "tower"}', '{"gen": 0, "here": true, "owner": "tower"}'):       # 이름을 적어도 안 되는 둘
        (root / "owner.json").write_text(now, encoding="utf-8")
        assert put(root, 1, "hub", "tower")[0] == 1 and body(root) == now


def test_a_pc_that_ran_its_own_console_is_not_taken(root):
    """파일이 없는 PC 는 제가 주인인 한 PC 관제소일 수 있다. 적으면 그 콘솔이 선다."""
    root.mkdir()
    sqlite3.connect(root / "tracker.db").execute("CREATE TABLE t(a)")
    rc, said = put(root, 0, "hub")
    assert rc == 1 and "tracker.db" in said and not (root / "owner.json").exists()
    assert pcown.SLIM_MARK == pcagent.SLIM_MARK == slimdb.APP_ID.to_bytes(4, "big")
    (root / "tracker.db").write_bytes(b"SQLite format 3\0" + b"\0" * 52 + pcown.SLIM_MARK + b"\0" * 28)      # 다리가 놓은 작은 사본
    assert put(root, 0, "hub")[0] == 0


def test_a_pc_linked_by_a_newer_hub_is_not_marked(root):
    (root / "run").mkdir(parents=True)
    (root / "run" / "link-gen").write_text("7\n")
    rc, said = put(root, 2, "hub")
    assert rc == 1 and "번호 7" in said and not (root / "owner.json").exists()
    assert put(root, 7, "hub")[0] == 0


@pytest.mark.parametrize("argv", [(), ("0",), ("x", "hub"), ("-1", "hub"), ("0", ""), ("0", "a", "b", "c")])
def test_wrong_words_change_nothing(root, argv):
    assert put(root, *argv)[0] == 2 and not root.exists()


# ── 앞 단의 항목 ────────────────────────────────────────────────────────────

def items(kind="ok", said=None, own=(0, "hub"), **row):
    return {i["key"]: i for i in pcs.check_items({**ROW, **row}, pcs.Reply(kind, STAT if kind == "ok" else None, "x"), {**PROBE, "claude": "/c"} if kind == "ok" else None,
                                                 key_path="/k", pub_key="ssh-ed25519 AAAA c", wd_dir="/wd", own=own, said=said)}


@pytest.mark.parametrize("code,level", [("ok", "ok"), ("no-owner", "block"), ("is-owner", "block"), ("stale-gen", "block"), ("bad-owner", "block"),
                                        ("bad-request", "block"), ("bad-place", "unknown"), ("timeout", "unknown"), ("conn", "unknown")])
def test_every_answer_has_a_line_and_a_way(code, level):
    i = items(said=(code, "까닭"))["owner"]
    assert i["level"] == level and (level == "ok" or i["cmd"] or i["fix"])
    if level == "block" and code != "bad-request":
        assert i["cmd"] == "ssh box 'python3 - 0 hub' < /wd/pcown.py" and i["on"] == pcs.HUB and i["fix"]


def test_the_first_block_marks_the_owner_before_the_key_goes_in():
    """다른 관제소의 PC 면 열쇠가 들어가기 앞에서 멈춘다 — 들어가면 이 관제소의 다리가 번호만 보고 이어진다."""
    for kind in ("auth", "agent"):
        [cmd] = [i["cmd"] for i in items(kind).values() if i["level"] == "block"]
        assert cmd.count("pcown.py") == 1 and cmd.index("pcagent.py") < cmd.index("&& ssh box 'python3 - 0 hub' < /wd/pcown.py") and "\n" not in cmd
        assert kind == "agent" or cmd.index("pcown.py") < cmd.index("authorized_keys")
        assert all("pcown" not in i["cmd"] for i in items(kind, own=None).values())


def test_a_pc_that_only_runs_tests_has_no_such_item(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    asked = []
    monkeypatch.setattr(pcs, "call", lambda _t, w, **_k: asked.append(w[0]) or pcs.Reply("ok", STAT if w[0] == "stat" else PROBE, ""))
    got = pccheck.check({**ROW, "jobs": "run"})
    assert asked == ["stat", "probe"] and not any("작업자" in ln for ln in got["lines"])


# ── 끝에서 끝 ───────────────────────────────────────────────────────────────

@pytest.fixture
def pc(far, tmp_path, monkeypatch):  # noqa: F811
    """열쇠와 `pcagent` 만 놓인 PC 와 이 관제소. 사람의 ssh 는 그 PC 의 셸이다."""
    key, mine = tmp_path / "k", tmp_path / "bin"
    key.write_text("")
    mine.mkdir()
    (mine / "ssh").write_text(f'#!/bin/sh\nshift\nWATCHDOG_HOME={far.far} exec sh -c "$*"\n')
    (mine / "ssh").chmod(0o755)
    monkeypatch.setenv("WATCHDOG_HOME", far.home)
    monkeypatch.setenv("FAKE_FAR", far.far)
    monkeypatch.setattr(config, "PC_SSH_BIN", os.path.join(far.bin, "ssh"))
    monkeypatch.setattr(config, "PC_SSH_KEY", str(key))
    monkeypatch.setattr(config, "WD_DIR", WD)

    def look():
        said = pccheck.takes_link(ROW, owner.mine()[0])
        return pcs._own_item(ROW["ssh"], WD, owner.mine(), said)

    def type_it(cmd):
        return subprocess.run(["bash", "-c", cmd], env={**os.environ, "PATH": f"{mine}:{os.environ['PATH']}"}, capture_output=True, text=True, timeout=30)
    far.look, far.type = look, type_it
    return far


def test_one_typed_line_brings_the_link_up_by_itself(pc):
    pc.door()
    b = Bridge(pc, loopback=False, const={"REFUSED_SEC": 0.5})
    b.until(pclink.REFUSED, "owner.json 이 없다")
    missing = pc.look()
    assert (missing["level"], missing["on"]) == ("block", pcs.HUB)
    p = pc.type(missing["cmd"])
    assert p.returncode == 0, p.stderr
    b.until(pclink.LINKED)
    assert ask(pc.far) == b"PING" and pc.look()["level"] == "ok"
    assert owner.state(pc.far)[:3] == (False, *owner.mine())


def test_asking_leaves_the_pc_as_it_was(pc):
    """받겠다는 답은 소켓을 안 넘겨 얻는다. 그 물음이 이어진 다리나 작업 허가를 건드리면 안 된다."""
    owner.write(False, 0, owner.mine()[1], pc.far)
    assert pc.look()["level"] == "ok"                   # 다리가 아직 안 떴어도 안다
    pc.door()
    b = Bridge(pc, loopback=False)
    b.until(pclink.LINKED)
    permit = os.path.join(pc.far, "run", owner.PERMIT)
    open(permit, "w").close()
    link = os.readlink(os.path.join(pc.far, "run", "db.sock"))
    got = pcs.call("box", ["link", "0", "0123abcd"])
    assert got.data["code"] == "no-socket" and os.path.exists(permit) and os.readlink(os.path.join(pc.far, "run", "db.sock")) == link
    assert ask(pc.far) == b"PING" and b.row()["state"] == pclink.LINKED


@pytest.mark.parametrize("here,gen,said", [(True, 0, "관제소 PC 다"), (False, 4, "번호 4")])
def test_the_line_for_a_pc_of_another_hub_only_tells(pc, here, gen, said):
    pc.owner(pc.far, here, gen)
    i = pc.look()
    assert i["level"] == "block" and "안 바꾼다" in i["fix"]
    p = pc.type(i["cmd"])
    assert p.returncode == 1 and said in p.stderr and "tower" in p.stderr and owner.state(pc.far)[:3] == (here, gen, "tower")


def test_a_pc_taken_by_the_first_block_stops_before_the_key(pc, tmp_path):
    """한 상자로 치는 명령 전부 — 다른 관제소의 PC 면 열쇠 줄이 안 들어간다."""
    pc.owner(pc.far, False, 0)
    (tmp_path / "bin" / "scp").write_text("#!/bin/sh\nexit 0\n")
    (tmp_path / "bin" / "scp").chmod(0o755)
    home = tmp_path / "me"
    home.mkdir()
    cmd = re.sub(r"^", f"export HOME={home}; ", items("auth", own=owner.mine())["key-line"]["cmd"].replace("/wd/", WD + "/"))
    p = pc.type(cmd)
    assert p.returncode == 1 and "다른 관제소 tower" in p.stderr and not (home / ".ssh").exists()
    os.unlink(os.path.join(pc.far, "owner.json"))
    assert pc.type(cmd).returncode == 0 and "AAAA" in (home / ".ssh" / "authorized_keys").read_text()
    assert owner.state(pc.far).owner == owner.mine()[1]
