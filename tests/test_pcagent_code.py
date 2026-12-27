"""작업자가 관제소의 코드를 받는 자리 `pcagent code-conf`·`code-put`·`code-plugin`(이슈 #20676 판 4) — 어디서 끊겨도 반쯤 놓인 것이 안 돌고,
나쁜 묶음은 통째로 거절하고, 이 PC 에 제 관제소가 있으면 손대지 않는다.

짝은 진짜 명령줄 그대로 따로 띄우고, 홈과 상태 뿌리는 임시 폴더다. 보내는 쪽은 `test_pccode.py`, 다리를 거친 꼴은 `test_pclink.py` 가 본다."""
import contextlib
import fcntl
import gzip
import hashlib
import io
import json
import os
import signal
import subprocess
import sys
import tarfile
import threading
import time

import pytest

import pcagent
import pccode
from link_fake import WD, wait

TOKEN = "tok-" + "7f3a" * 8
SITE = pccode.SITE_HEAD + '\n\n[console]\nurl = "http://192.0.2.1:8097"\n'
RUN = """import os, signal, sys
sys.path.insert(0, {wd!r})
import pcagent
def die(*_a, **_k):
    os.kill(os.getpid(), signal.SIGKILL)
def die_at(mod, name, nth):
    real, n = getattr(mod, name), [0]
    def fn(*a, **k):
        n[0] += 1
        return die() if n[0] == nth else real(*a, **k)
    setattr(mod, name, fn)
{more}
sys.exit(pcagent.main(["pcagent.py"], dict(os.environ)))
"""


# 플러그인 명령만 아는 가짜 `claude`. 깐 판을 `$HOME/plugin.json` 에 두고 부른 것을 `$HOME/claude-calls` 에 적는다
CLAUDE = """#!/usr/bin/env python3
import json, os, sys
home, a = os.path.expanduser("~"), " ".join(sys.argv[1:])
at, where = os.path.join(home, "plugin.json"), os.path.join(home, "market")
with open(os.path.join(home, "claude-calls"), "a") as f:
    f.write(a + "\\n")
read = lambda p: open(p).read() if os.path.exists(p) else ""
if a == "plugin marketplace list --json":
    print(json.dumps([{"name": "watchdog", "path": read(where)}] if read(where) else []))
elif a == "plugin list --json":
    print(json.dumps([{"id": "watchdog@watchdog", "scope": "user", "version": read(at)}] if read(at) else []))
elif a.startswith("plugin marketplace add "):
    open(where, "w").write(sys.argv[-1])
elif a.startswith(("plugin install", "plugin update")):
    open(at, "w").write(json.load(open(read(where) + "/claude-plugin/.claude-plugin/plugin.json"))["version"])
"""


def tree(mark, **more):
    """작은 관제소 코드 한 벌 → `{이름: (바이트, 실행 비트)}`."""
    rows = {"errand.py": (b"# " + mark.encode() + b"\n" * 3000, False), "bin/watchdog": (b"#!/bin/sh\necho " + mark.encode() + b"\n", True),
            "docs/가.md": (os.urandom(20000), False), "plugin-register.sh": (b"echo ok\n", False)}
    return {**rows, **{k.replace("__", "/"): v for k, v in more.items()}}


def print_of(rows):
    return pcagent.code_print((n, exe, hashlib.sha256(data).hexdigest()) for n, (data, exe) in rows.items())


def pack(rows, members=(), top="code"):
    """tar.gz. `members` 는 뒤에 그대로 붙일 `(TarInfo, 바이트)` 다."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz", format=tarfile.PAX_FORMAT) as tf:
        for n, (data, exe) in sorted(rows.items()):
            info = tarfile.TarInfo(f"{top}/{n}")
            info.size, info.mode = len(data), 0o755 if exe else 0o644
            tf.addfile(info, io.BytesIO(data))
        for info, data in members:
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return out.getvalue()


class Pc:
    def __init__(self, d):
        self.home, self.wd, self.top = str(d), os.path.join(d, ".watchdog"), os.path.join(d, ".local/share/watchdog-pc")
        os.makedirs(self.wd, 0o700)
        self.owner(False, 3)

    def owner(self, here, gen):
        with open(os.path.join(self.wd, "owner.json"), "w", encoding="utf-8") as f:
            json.dump({"here": here, "gen": gen, "owner": "tower"}, f)

    def start(self, words, more="", **env):
        base = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "SSH_"))}
        return subprocess.Popen([sys.executable, "-c", RUN.format(wd=WD, more=more)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=dict(base, HOME=self.home, WATCHDOG_HOME=self.wd, SSH_CONNECTION="x", SSH_ORIGINAL_COMMAND=words, **env))

    def ask(self, words, data=b"", more="", **env):
        """→ 답 사전. 죽였으면 None."""
        p = self.start(words, more, **env)
        try:
            out, self.err = p.communicate(data, timeout=60)
        finally:
            p.kill()
        if p.returncode == -signal.SIGKILL:
            return None
        got = json.loads(out)
        assert p.returncode in ((0,) if got["ok"] else (1, 2)), (p.returncode, got, self.err)
        return got

    def conf(self, site=SITE, token=TOKEN, more="", gen=3):
        return self.ask(f"code-conf {gen}", json.dumps({"site": site, "token": token}).encode(), more)

    def put(self, rows, data=None, more="", gen=3):
        return self.ask(f"code-put {gen} {print_of(rows)}", pack(rows) if data is None else data, more)

    def runs(self):
        """지금 도는 코드의 지문. 링크가 가리키는 폴더가 온전하지 않으면 진다. 없으면 빈 글."""
        link = os.path.join(self.top, "code")
        if not os.path.lexists(link):
            return ""
        name = os.readlink(link)
        assert name == "code-" + pcagent.code_print(pcagent.code_rows(os.path.join(self.top, name))), "반쯤 놓인 코드를 가리킨다"
        return name[5:]

    def folders(self):
        with contextlib.suppress(FileNotFoundError):
            return sorted(n for n in os.listdir(self.top) if n.startswith("code"))
        return []

    def read(self, name):
        with contextlib.suppress(FileNotFoundError), open(os.path.join(self.wd, name), encoding="utf-8") as f:
            return f.read()


@pytest.fixture
def pc(tmp_path):
    return Pc(tmp_path)


OLD, NEW = tree("old"), tree("new")


# ── 묶음 ────────────────────────────────────────────────────────────────────

def test_the_code_is_placed_and_the_link_moves(pc):
    a, b = print_of(OLD), print_of(NEW)
    assert pc.put(OLD) == {"ok": True, "code": a, "same": False}
    assert pc.runs() == a and os.access(os.path.join(pc.top, "code/bin/watchdog"), os.X_OK)
    assert pc.put(NEW) == {"ok": True, "code": b, "same": False}
    assert pc.runs() == b and pc.folders() == sorted(["code", "code-" + a, "code-" + b])


def test_the_same_print_is_not_received_again(pc):
    """있는 폴더는 바이트를 안 읽고 링크만 바꾼다. 돌며 생긴 `__pycache__` 는 다른 코드가 아니다."""
    pc.put(OLD)
    pc.put(NEW)
    os.mkdir(os.path.join(pc.top, "code-" + print_of(OLD), "__pycache__"))
    with open(os.path.join(pc.top, "code-" + print_of(OLD), "__pycache__", "errand.pyc"), "wb") as f:
        f.write(b"x")
    assert pc.put(OLD, data=b"") == {"ok": True, "code": print_of(OLD), "same": True}
    assert os.readlink(os.path.join(pc.top, "code")) == "code-" + print_of(OLD)


def test_a_damaged_folder_is_received_again(pc):
    pc.put(OLD)
    pc.put(NEW)
    with open(os.path.join(pc.top, "code-" + print_of(OLD), "errand.py"), "a", encoding="utf-8") as f:
        f.write("손댐")
    assert pc.put(OLD, data=b"")["ok"] is False and pc.runs() == print_of(NEW)
    assert pc.put(OLD)["same"] is False and pc.runs() == print_of(OLD)


@pytest.mark.parametrize("cut", ["half", "bad", "rename"])
def test_a_damaged_folder_in_use_stays_until_all_came(pc, cut):
    """지금 도는 것이 상했다. 새것이 다 오기 앞에 치우면 받다 끊긴 PC 에 코드가 없다."""
    pc.put(OLD)
    here = os.path.join(pc.top, "code-" + print_of(OLD), "errand.py")
    with open(here, "a", encoding="utf-8") as f:
        f.write("손댐")
    data = pack(OLD)
    if cut == "rename":
        pc.put(OLD, more='die_at(os, "rename", 1)')
    else:
        assert pc.put(OLD, data=data[:len(data) // 2] if cut == "half" else b"x" * 100)["ok"] is False
    assert os.path.exists(here)
    assert pc.put(OLD)["ok"] and pc.runs() == print_of(OLD) and pc.folders() == sorted(["code", "code-" + print_of(OLD)])


def test_conf_does_not_wait_for_a_registration(pc):
    """등록은 잠금을 6분까지 쥔다. 그 사이 새로 뜬 다리의 사이트 설정은 등록과 부딪칠 것이 없다."""
    pc.put(OLD)
    with open(os.path.join(pc.top, "locks", "code"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        t0 = time.monotonic()
        assert pc.conf()["ok"] and time.monotonic() - t0 < 5


def _info(name, kind=tarfile.REGTYPE, link=""):
    t = tarfile.TarInfo(name)
    t.type, t.linkname, t.mode = kind, link, 0o644
    return t


def _sparse():
    """푼 크기만 큰 희소 파일 하나. 묶음에는 몇 바이트다."""
    t = _info("code/big")
    t.pax_headers = {"GNU.sparse.major": "0", "GNU.sparse.minor": "1", "GNU.sparse.map": "0,1", "GNU.sparse.size": str(1 << 40)}
    return t


BAD = {
    "절대경로": lambda pc: pack(NEW, [(_info(pc.home + "/out"), b"x")]),
    "위로": lambda pc: pack(NEW, [(_info("code/../../out"), b"x")]),
    "심링크": lambda pc: pack(NEW, [(_info("code/ln", tarfile.SYMTYPE, "/etc/passwd"), b"")]),
    "심링크 폴더를 지나": lambda pc: pack(NEW, [(_info("code/d", tarfile.SYMTYPE, pc.home), b""), (_info("code/d/out"), b"x")]),
    "하드링크": lambda pc: pack(NEW, [(_info("code/ln", tarfile.LNKTYPE, "code/errand.py"), b"")]),
    "장치": lambda pc: pack(NEW, [(_info("code/dev", tarfile.FIFOTYPE), b"")]),
    "희소": lambda pc: pack(NEW, [(_sparse(), b"x")]),
    "뿌리가 다르다": lambda pc: pack(NEW, top="other"),
    "뿌리가 파일이다": lambda pc: pack({}, [(_info("code"), b"x")]),
    "뿌리가 섞였다": lambda pc: pack(NEW, [(_info("out"), b"x")]),
    "빈 폴더가 더 있다": lambda pc: pack(NEW, [(_info("code/config", tarfile.DIRTYPE), b"")]),
    "캐시가 더 있다": lambda pc: pack(NEW, [(_info("code/__pycache__/errand.cpython-312.pyc"), b"x")]),
    "같은 이름이 둘": lambda pc: pack(NEW, [(_info("code/errand.py"), b"x")]),
    "파일이 폴더도 된다": lambda pc: pack(NEW, [(_info("code/errand.py/x"), b"x")]),
    "지문이 다르다": lambda pc: pack(OLD),
    "빈 묶음": lambda pc: pack({}),
    "아무것도 안 왔다": lambda pc: b"",
    "묶음이 아니다": lambda pc: b"not a bundle" * 1000,
    "gzip 은 맞다": lambda pc: gzip.compress(b"x" * 5000),
}


@pytest.mark.parametrize("what", BAD)
def test_a_bad_bundle_is_refused_whole(pc, what):
    pc.put(OLD)
    before = pc.folders()
    got = pc.put(NEW, data=BAD[what](pc))
    assert got["ok"] is False and got["reason"] and len(got["reason"]) < 400
    assert pc.runs() == print_of(OLD) and pc.folders() == before and not os.path.exists(os.path.join(pc.home, "out"))
    assert not os.path.exists(os.path.join(pc.top, "out"))


@pytest.mark.parametrize("what", ["파일이 크다", "머리가 크다", "수가 많다"])
def test_a_bundle_that_swells_is_stopped_early(pc, what):
    rows = {**NEW, "zero": (bytes(64 << 20), False)} if what == "파일이 크다" else {**NEW, **{f"n/{i}": (b"", False) for i in range(300)}}
    data = pack(rows)
    if what == "머리가 크다":
        t = _info("code/x")
        t.pax_headers = {"comment": "0" * (64 << 20)}
        data = pack(NEW, [(t, b"")])
    got = pc.put(rows, data=data, more="pcagent.CODE_MAX, pcagent.CODE_FILES_MAX = 8 << 20, 200")
    assert got["code"] == "too-big" and pc.folders() == [] and pc.runs() == ""


@pytest.mark.parametrize("words", ["code-put 3", "code-put 3 ../../x", "code-put 3 " + "A" * 32, "code-put 3 " + "a" * 31, "code-put -1 " + "a" * 32,
                                   "code-put 3 " + "a" * 32 + " x", "code-conf", "code-conf x", "code-plugin", "code-plugin 3 x"])
def test_the_words_are_strict(pc, words):
    assert pc.ask(words)["code"] == "bad-request" and pc.folders() == []


@pytest.mark.parametrize("here,gen,code", [(True, 3, "is-owner"), (False, 4, "stale-gen"), (None, 0, "no-owner")])
@pytest.mark.parametrize("verb", ["conf", "put", "plugin"])
def test_only_the_console_of_this_worker_places_code(pc, here, gen, code, verb):
    if here is None:
        os.unlink(os.path.join(pc.wd, "owner.json"))
    else:
        pc.owner(here, gen)
    got = pc.conf() if verb == "conf" else pc.put(NEW) if verb == "put" else pc.ask("code-plugin 3")
    assert got["code"] == code and pc.folders() == [] and pc.read("token") is None and pc.read("site.toml") is None


def test_a_console_that_moved_while_sending_does_not_switch_the_code(pc):
    """받는 사이에 더 큰 번호의 관제소가 이어졌다."""
    pc.put(OLD)
    more = ("real = os.rename\ndef rename(*a):\n    real(*a)\n    open(%r, 'w').write('{\"here\": false, \"gen\": 9, \"owner\": \"x\"}')\nos.rename = rename"
            % os.path.join(pc.wd, "owner.json"))
    assert pc.put(NEW, more=more)["code"] == "stale-gen" and pc.runs() == print_of(OLD)


def test_an_old_python_is_told_before_anything_is_received(pc):
    p = pc.start(f"code-put 3 {print_of(NEW)}", "import collections\nsys.version_info = (3, 9, 1)")
    got = json.loads(p.stdout.readline())               # 표준 입력에 한 바이트도 안 줬다
    p.kill()
    assert got["code"] == "old-python" and "3.11" in got["reason"] and "3.9.1" in got["reason"] and pc.folders() == []


def test_a_real_folder_in_the_place_of_the_link_is_left(pc):
    os.makedirs(os.path.join(pc.top, "code", "mine"))
    assert "링크가 아니다" in pc.put(NEW)["reason"] and pc.folders() == ["code"] and os.path.isdir(os.path.join(pc.top, "code", "mine"))


# ── 끊기 ────────────────────────────────────────────────────────────────────

def _whole(pc, want=None):
    """끊긴 뒤 — 도는 것은 앞의 것 그대로거나 새것 통째다. 다음 회차가 마저 하고 자투리를 치운다."""
    assert pc.runs() in ({print_of(OLD), print_of(NEW)} if want is None else {want})
    got = pc.put(NEW)
    assert got["ok"] is True and pc.runs() == print_of(NEW)
    assert pc.folders() == sorted(["code", "code-" + print_of(OLD), "code-" + print_of(NEW)])
    return got["same"]


@pytest.mark.parametrize("at", [0, 1, 9, 10, 200, 0.3, 0.7, -9, -8, -1])
@pytest.mark.parametrize("how", ["끝", "죽음"])
def test_cut_at_any_byte(pc, at, how):
    """회선이 끊기면 받는 쪽은 입력의 끝을 본다. 받는 쪽이 죽는 것은 그 자리에서 멈춘다."""
    pc.put(OLD)
    data = pack(NEW)
    part = data[:int(len(data) * at) if isinstance(at, float) else at]
    if how == "끝":
        assert pc.put(NEW, data=part)["ok"] is False
        assert pc.folders() == ["code", "code-" + print_of(OLD)]
    else:
        p = pc.start(f"code-put 3 {print_of(NEW)}")
        p.stdin.write(part)
        p.stdin.flush()
        wait(lambda: any(n.endswith(".new") for n in pc.folders()))
        time.sleep(0.05)
        p.kill()
        p.communicate()
    _whole(pc, print_of(OLD))


@pytest.mark.parametrize("cut,same,now", [
    ("die_at(os, 'chmod', 1)", False, OLD), ("die_at(os, 'chmod', 3)", False, OLD),              # 푸는 도중
    ("die_at(pcagent, 'code_print', 1)", False, OLD), ("die_at(os, 'sync', 1)", False, OLD),     # 다 풀고 견주는 때
    ("die_at(os, 'rename', 1)", False, OLD),
    ("die_at(os, 'symlink', 1)", True, OLD), ("die_at(os, 'replace', 1)", True, OLD),            # 이름을 바꾸고 링크 앞
    ("pcagent._code_sweep = die", True, NEW)])                                                   # 링크를 바꾸고 치우기 앞
def test_cut_at_each_step_of_the_table(pc, cut, same, now):
    pc.put(OLD)
    assert pc.put(NEW, more=cut) is None
    assert pc.put(NEW, more=cut) is None or cut.startswith("pcagent._code_sweep")        # 두 번 이어 끊겨도
    assert _whole(pc, print_of(now)) is same


def test_the_very_first_code_cut_before_the_link(pc):
    assert pc.put(NEW, more="die_at(os, 'replace', 1)") is None
    assert pc.runs() == "" and pc.put(NEW, data=b"")["same"] is True and pc.runs() == print_of(NEW)


def test_two_pushes_at_once(pc):
    """같은 것 둘과 다른 것 하나가 한꺼번에 온다. 저마다 온전히 끝나고 자투리가 없다."""
    pc.put(OLD)
    ps = [(rows, pc.start(f"code-put 3 {print_of(rows)}")) for rows in (NEW, NEW, tree("third"))]
    outs = [None] * 3

    def go(i):
        outs[i] = json.loads(ps[i][1].communicate(pack(ps[i][0]), timeout=60)[0])
    ts = [threading.Thread(target=go, args=(i,)) for i in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert all(o["ok"] for o in outs) and sorted(o["same"] for o in outs[:2]) == [False, True]
    assert pc.runs() in {print_of(ps[0][0]), print_of(ps[2][0])} and not [n for n in pc.folders() if n.endswith(".new")]


def test_a_push_that_goes_silent_lets_the_lock_go(pc):
    """망이 말없이 죽으면 이 PC 의 sshd 는 모른다. 받던 프로세스가 잠금을 쥔 채 남으면 다음 이음이 아무것도 못 놓는다."""
    p = pc.start(f"code-put 3 {print_of(NEW)}", "pcagent.CODE_QUIET_S = 1")
    p.stdin.write(pack(NEW)[:100])
    p.stdin.flush()
    wait(lambda: any(n.endswith(".new") for n in pc.folders()))
    assert pc.put(OLD, more="pcagent.CODE_LOCK_S = 0.2")["code"] == "busy"
    t0 = time.monotonic()
    assert pc.put(OLD)["ok"] is True and time.monotonic() - t0 < 10
    got = json.loads(p.stdout.readline())
    p.kill()
    assert got["ok"] is False and "안 온다" in got["reason"] and pc.runs() == print_of(OLD)


def test_a_full_disk_leaves_the_old_code(pc):
    pc.put(OLD)
    got = pc.put(NEW, more="import errno\ndef full(*a, **k): raise OSError(errno.ENOSPC, 'No space left on device')\nos.rename = full")
    assert got["ok"] is False and "No space left" in got["reason"] and pc.folders() == ["code", "code-" + print_of(OLD)]
    assert _whole(pc, print_of(OLD)) is False


# ── 옛 폴더 ─────────────────────────────────────────────────────────────────

def test_three_are_kept_and_one_in_use_stays(pc):
    rows = [tree(str(i)) for i in range(6)]
    prints = [print_of(r) for r in rows]
    pc.put(rows[0])
    old = os.path.join(pc.top, "code-" + prints[0])
    by_cwd = subprocess.Popen(["sleep", "60"], cwd=old)
    pc.put(rows[1])
    by_word = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", os.path.join(pc.top, "code-" + prints[1], "bin", "x")])
    try:
        for i in (0, 1):
            os.utime(os.path.join(pc.top, "code-" + prints[i]), (i, i))
        for i, r in enumerate(rows[2:], 2):
            pc.put(r)
            os.utime(os.path.join(pc.top, "code-" + prints[i]), (i, i))
        assert pc.folders() == sorted(["code"] + ["code-" + x for x in (prints[0], prints[1], *prints[3:])])
    finally:
        for p in (by_cwd, by_word):
            p.kill()
            p.wait()
    assert pc.put(rows[5], data=b"")["same"] is True                                       # 다음 놓기가 치운다
    assert pc.folders() == sorted(["code"] + ["code-" + x for x in prints[3:]])


# ── 사이트 설정과 토큰 ──────────────────────────────────────────────────────

def _mode(pc, name):
    return os.stat(os.path.join(pc.wd, name)).st_mode & 0o777


def test_conf_writes_only_what_differs(pc):
    site = hashlib.sha256(SITE.encode()).hexdigest()[:32]
    assert pc.conf() == {"ok": True, "wrote": ["site.toml", "token"], "site": site}
    assert pc.read("site.toml") == SITE and pc.read("token").strip() == TOKEN and _mode(pc, "token") == _mode(pc, "site.toml") == 0o600
    was = os.stat(os.path.join(pc.wd, "site.toml"))
    assert pc.conf() == {"ok": True, "wrote": [], "site": site}
    now = os.stat(os.path.join(pc.wd, "site.toml"))
    assert (was.st_ino, was.st_mtime_ns) == (now.st_ino, now.st_mtime_ns)
    assert pc.conf(token="tok-other")["wrote"] == ["token"] and pc.conf(site=SITE + "# x\n", token="tok-other")["wrote"] == ["site.toml"]
    os.chmod(os.path.join(pc.wd, "token"), 0o644)
    assert pc.conf(site=SITE + "# x\n", token="tok-other")["wrote"] == ["token"] and _mode(pc, "token") == 0o600


@pytest.mark.parametrize("mine", ["[me]\nname = \"나\"\n", "", "# 관제소 PC 가 적는다\n"])
def test_a_pc_with_its_own_console_is_left_alone(pc, mine):
    with open(os.path.join(pc.wd, "site.toml"), "w", encoding="utf-8") as f:
        f.write(mine)
    got = pc.conf()
    assert got["code"] == "own-console" and "site.toml" in got["reason"] and pc.read("site.toml") == mine and pc.read("token") is None


def test_a_token_of_another_console_is_left_alone(pc):
    """`site.toml` 이 없는 관제소도 있다. 우리는 `site.toml` 부터 놓으므로 그것 없이 있는 다른 토큰은 우리 것이 아니다."""
    with open(os.path.join(pc.wd, "token"), "w", encoding="utf-8") as f:
        f.write("mine\n")
    assert pc.conf()["code"] == "own-console" and pc.read("token") == "mine\n" and pc.read("site.toml") is None
    assert pc.conf(token="mine")["ok"] is True


@pytest.mark.parametrize("name", ["site.toml", "token"])
def test_a_link_in_the_place_is_not_followed(pc, name):
    away = os.path.join(pc.home, "away")
    os.symlink(away, os.path.join(pc.wd, name))
    assert pc.conf()["ok"] is False and not os.path.exists(away) and os.path.islink(os.path.join(pc.wd, name))


@pytest.mark.parametrize("nth", [1, 2])
def test_conf_cut_between_the_two(pc, nth):
    """하나만 쓰고 죽었다. 다음 이음이 견주어 마저 쓰고, 임시 파일은 하나도 안 남는다."""
    assert pc.conf(more=f"die_at(os, 'replace', {nth})") is None
    assert (pc.read("site.toml") is None) == (nth == 1) and pc.read("token") is None
    assert pc.conf()["ok"] is True and pc.read("token").strip() == TOKEN
    assert sorted(os.listdir(pc.wd)) == ["owner.json", "run", "site.toml", "token"]


@pytest.mark.parametrize("data", [b"", b"{", b"[]", b'{"site": 1, "token": "x"}', json.dumps({"site": SITE}).encode(), json.dumps({"site": "x", "token": TOKEN}).encode(),
                                  json.dumps({"site": SITE, "token": TOKEN + "\n" + TOKEN}).encode(), json.dumps({"site": SITE, "token": ""}).encode(),
                                  json.dumps({"site": SITE + "\udcff", "token": TOKEN}).encode(), json.dumps({"site": SITE, "token": TOKEN})[:-3].encode(), b"[" * 100000])
def test_a_half_or_odd_conf_changes_nothing(pc, data):
    got = pc.ask("code-conf 3", data)
    assert got["code"] == "bad-request" and TOKEN[:12] not in json.dumps(got) and TOKEN[:12].encode() not in pc.err
    assert pc.read("site.toml") is None and pc.read("token") is None


def test_the_token_is_only_in_its_own_file(pc):
    got = [pc.conf(), pc.conf(site=SITE + "#\n"), pc.conf(more="import errno\ndef full(*a, **k): raise OSError(errno.ENOSPC, 'full')\nos.replace = full",
                                                       token=TOKEN + "z")]
    assert [x["ok"] for x in got] == [True, True, False] and TOKEN not in json.dumps(got) and TOKEN.encode() not in pc.err
    holds = []
    for d, _, names in os.walk(pc.home):
        for n in names:
            with open(os.path.join(d, n), "rb") as f:
                if TOKEN.encode() in f.read():
                    holds.append(os.path.relpath(os.path.join(d, n), pc.home))
    assert holds == [".watchdog/token"]


# ── 플러그인과 명령의 링크 ──────────────────────────────────────────────────

def _with(script):
    return tree("p", **{"plugin-register.sh": (script.encode(), False)})


def test_the_plugin_is_registered_from_the_link_place(pc):
    pc.put(_with('echo "$1" >> "$HOME/called"; echo "SSH ${SSH_CONNECTION:-없음}" >> "$HOME/called"; echo "깔았다: 하나"\n'))
    assert pc.ask("code-plugin 3") == {"ok": True, "registered": True, "said": "깔았다: 하나", "bin": ""}
    with open(os.path.join(pc.home, "called"), encoding="utf-8") as f:
        assert f.read() == os.path.join(pc.top, "code") + "\nSSH 없음\n"
    place = os.path.join(pc.home, ".local/bin/watchdog")
    assert os.readlink(place) == os.path.join(pc.top, "code/bin/watchdog") and os.access(place, os.X_OK)
    assert pc.ask("code-plugin 3")["ok"] is True and os.readlink(place) == os.path.join(pc.top, "code/bin/watchdog")


def test_registered_once_is_remembered(pc):
    """훅이 한 번도 안 깔린 PC 와 갱신만 진 PC 는 다르다."""
    bad = 'echo "앞줄"; echo "주의: 마켓 등록 실패 — 확인: 이렇게" >&2; echo "      고치기: 저렇게" >&2\n'
    pc.put(_with(bad))
    got = pc.ask("code-plugin 3")
    assert got["ok"] is False and got["registered"] is False and got["reason"] == got["said"] == "주의: 마켓 등록 실패 — 확인: 이렇게"
    pc.put(_with(":\n"))
    assert pc.ask("code-plugin 3")["registered"] is True
    pc.put(_with(bad))
    got = pc.ask("code-plugin 3")
    assert (got["ok"], got["registered"]) == (False, True)


def test_a_failed_update_means_it_was_registered(pc):
    """울타리의 글이다(`bin/deploy-console`)."""
    with open(os.path.join(WD, "bin", "deploy-console"), encoding="utf-8") as f:
        assert "주의: " + pcagent.CODE_UPDATE_FAILED in f.read()
    pc.put(_with(f'echo "주의: {pcagent.CODE_UPDATE_FAILED} — 확인" >&2\n'))
    got = pc.ask("code-plugin 3")
    assert (got["ok"], got["registered"]) == (False, True)


@pytest.mark.parametrize("script,why", [("exit 3\n", "종료 코드 3"), ("sleep 60 &\nsleep 60\n", "안 끝나")])
def test_a_script_that_dies_or_hangs_is_told(pc, script, why):
    pc.put(_with(script))
    t0 = time.monotonic()
    got = pc.ask("code-plugin 3", more="pcagent.CODE_PLUGIN_S = 1")
    assert got["ok"] is False and why in got["reason"] and time.monotonic() - t0 < 15 and got["registered"] is False


def test_no_code_no_plugin(pc):
    assert pc.ask("code-plugin 3")["code"] == "no-code" and not os.path.lexists(os.path.join(pc.home, ".local/bin/watchdog"))


@pytest.mark.parametrize("what", ["file", "link", "dangling"])
def test_a_command_that_is_not_ours_is_left_and_told(pc, what):
    pc.put(_with(":\n"))
    place = os.path.join(pc.home, ".local/bin/watchdog")
    os.makedirs(os.path.dirname(place))
    if what == "file":
        open(place, "w").close()
    else:
        os.symlink("/usr/bin/true" if what == "link" else "/없는/자리", place)

    def look():                 # 링크를 읽기만 해도 읽은 때는 바뀐다
        s = os.lstat(place)
        return s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    was = look()
    got = pc.ask("code-plugin 3")
    assert got["ok"] is True and "~/.local/bin/watchdog" in got["bin"] and look() == was


# ── 관제소를 묻는 동사 ───────────────────────────────────────────────────────

def test_owner_says_who_this_pc_knows(pc):
    """강제 명령으로 되는 읽기다. 새 관제소 PC 자신도 답한다 — PC 가 둘뿐이면 옛 관제소가 물을 곳이 거기뿐이다."""
    assert pc.ask("owner") == {"ok": True, "here": False, "gen": 3, "owner": "tower", "seen": 0}
    pc.owner(True, 5)
    os.makedirs(os.path.join(pc.wd, "run"), exist_ok=True)
    with open(os.path.join(pc.wd, "run", "link-gen"), "w", encoding="ascii") as f:
        f.write("4\n")
    before = sorted(os.listdir(pc.wd))
    assert pc.ask("owner") == {"ok": True, "here": True, "gen": 5, "owner": "tower", "seen": 4}
    assert sorted(os.listdir(pc.wd)) == before
    os.remove(os.path.join(pc.wd, "owner.json"))
    assert pc.ask("owner") == {"ok": True, "here": True, "gen": 0, "owner": "", "seen": 4}
    with open(os.path.join(pc.wd, "owner.json"), "w", encoding="utf-8") as f:
        f.write("{")
    assert pc.ask("owner")["code"] == "bad-owner"
    assert pc.ask("owner x")["ok"] is False
