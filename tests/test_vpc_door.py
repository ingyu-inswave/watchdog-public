"""DB 문과 다리를 가상 PC 여섯에서 운영의 명령 그대로 돌린다(이슈 #20676 판 2 할 일 6). 틀은 `tests/vpc/` 다.

관제소 PC(tower)와 작업자 넷(w1~w4)과 아직 작업자로 안 등록한 PC 하나(new)다. w4 는 w1 을 거쳐 이어진다. PC 한 벌을 세워 장면을 한 번에
훑고(`_play`), 아래의 시험들은 그 답을 하나씩 읽는다. 문과 다리의 20초를 줄이지 않고 그대로 재므로 오래 기다리는 장면은 나란히 돈다.

여기서 못 보는 것: 진짜 망의 지연과 손실, 다른 커널, systemd 가 다시 띄우는 것(여기서는 시험이 다시 띄운다)."""
import collections
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import threading
import time

import pytest

import pclink
import vpc

QUIET = pclink.QUIET_SEC
LATE = 12                       # 바쁜 PC 에서 신호와 프로세스 띄우기가 밀리는 몫
KILLS, SNAPS = 3, 2             # 문을 죽이는 횟수, 네 망이 답을 잃으며 끊기는 횟수
COMMITS = 400                   # 그동안 넷이 해내야 하는 커밋
GEN = 3
WORKERS = ("w1", "w2", "w3", "w4")

# 트랜잭션을 연 채 신호를 기다렸다가 다음 문장을 부르고, 오류까지 걸린 초와 그 글을 말한다.
HOLD = """
import os, sqlite3, time, tracker
c = tracker.connect()
c.execute(sys.argv[1]).fetchall()
assert c.in_transaction
print("held", flush=True)
while not os.path.exists(sys.argv[2]): time.sleep(0.02)
t0 = time.monotonic()
try:
    c.execute("SELECT count(*) FROM issue").fetchone()
    print("went", flush=True)
except sqlite3.OperationalError as e:
    print("err", round(time.monotonic() - t0, 1), e, flush=True)
c.rollback()
print("after", c.execute("SELECT count(*) FROM vpc_row").fetchone()[0] > 0, round(time.monotonic() - t0, 1), flush=True)
"""
# 한 줄을 쓴다. `silent` 가 쓰기 잠금을 쥔 채 끊기는 동안에는 남의 쓰기가 15초(`tracker.BUSY_TIMEOUT_SEC`) 뒤에 잠겼다고 진다.
WRITE_ONE = """
import sqlite3, time, tracker
c, until = tracker.connect(), time.monotonic() + 45
while True:
    try:
        c.execute("INSERT INTO vpc_row(who, n, half) VALUES (?, 0, 'one')", (sys.argv[1],))
        break
    except sqlite3.OperationalError as e:
        if str(e) != "database is locked" or time.monotonic() > until:
            raise
c.commit()
"""

# 콘솔 대신 서는 것. 작업자가 부르는 주소는 어디에도 없는 주소라, 답이 오면 다리의 소켓으로 온 것이다.
CONSOLE = """
import http.server
class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"console " + self.path.encode())
web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
print("port", web.server_address[1], flush=True)
web.serve_forever()
"""
COMMAND = """
import config, owner
url = config.sitecfg.get("console.url")
print(owner.pc_name(), config.console_opener(url).open(url + "/x", timeout=20).read().decode())
"""


class Stage:
    """장면들이 함께 쓰는 한 벌."""

    def __init__(self, lab):
        self.lab, self.told = lab, {}
        self.tower = lab.pc("tower")
        self.w = {n: lab.pc(n) for n in (*WORKERS, "new")}
        for pc in self.w.values():
            pc.start_sshd()
        for n in ("w1", "w2", "w3", "new"):
            lab.wire(self.tower, self.w[n])
        lab.wire(self.tower, self.w["w4"], via="w1")
        self.tower.py("import tracker\nc = tracker.connect()\nc.execute('CREATE TABLE vpc_row(who, n, half)')\nc.commit()")
        self.own(self.tower, True, GEN)
        self.start_door()
        for n in WORKERS:
            self.own(self.w[n], False, GEN)
            os.mkdir(self.w[n].path(".watchdog/run"), 0o700)    # 첫 이음이 폴더를 만드는 길은 `new` 가 본다
        web = self.tower.spawn(self.tower.py_argv(CONSOLE), "console")
        vpc.wait(lambda: web.text().startswith("port "), 30, "콘솔 대신 서는 것")
        port = web.text().split()[1]
        self.tower.write(".watchdog/site.toml", f'[console]\nbind = "127.0.0.1"\nport = {port}\n')
        self.w["w2"].write(".watchdog/site.toml", f'[console]\nurl = "http://198.51.100.7:{port}"\n')
        self.link = {n: lab.bridge(self.tower, n, errand=n == "w2") for n in WORKERS}       # 부탁은 w2 만 — 나머지에 새것이 안 생기나 본다
        for b in self.link.values():
            b.until(pclink.LINKED)
        self.writers = {}

    @staticmethod
    def own(pc, here, gen):
        pc.py("import owner\nowner.write(sys.argv[1] == 'True', int(sys.argv[2]), 'tower')", here, gen)

    def start_door(self):
        self.door = self.tower.spawn([vpc.PYTHON, vpc.CODE + "/dbdoor.py", "serve"], "door")

    def start_writer(self, n):
        self.writers[n] = self.w[n].spawn([vpc.PYTHON, vpc.CODE + "/tests/vpc/writer.py", n, "seen", "stop"], "writer")

    def seen(self, n):
        """그 작업자가 본 것 → `{번호: ("ok", 초) | ("fail", 까닭) | ("try", "")}`."""
        got = {}
        for ln in self.w[n].read("seen").splitlines():
            what, k, *more = ln.split(" ", 2)
            if what in ("try", "ok", "fail"):
                got[int(k)] = (what, more[0] if more else "")
        return got

    def oks(self):
        return sum(self.w[n].read("seen").count("ok ") for n in WORKERS)

    def lose_commit(self, n):
        """문은 커밋했는데 그 답이 망에서 사라진다. 바쁜 PC 에서는 때를 놓쳐 다른 답을 잃기도 한다."""
        until = time.monotonic() + 30
        while not vpc.tail(self.w[n].path("seen"), 60).rpartition("\n")[2].startswith("commit"):
            assert time.monotonic() < until, f"{n} 이 커밋까지 못 간다"
            time.sleep(0.001)
        self.lab.wires[n].lose_answers()

    # 장면

    def permit(self):
        """w2 의 허가가 몇 초 묵었나."""
        with open("/proc/uptime", encoding="ascii") as f:
            up = float(f.read().split()[0])
        boot, at = self.w["w2"].read(".watchdog/run/work-permit").split()
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as f:
            assert boot == f.read().strip()
        return up - int(at)

    def commands(self):
        """w2 의 명령이 콘솔에 닿고 허가가 새로워지나. 부탁을 안 켠 작업자에는 아무것도 안 생긴다."""
        w2 = self.w["w2"]
        assert w2.py(COMMAND) == "w2 console /x"
        vpc.wait(lambda: w2.exists(".watchdog/run/work-permit") and self.permit() < 3 * pclink.PULSE_SEC, 30, "w2 의 허가")
        run = os.listdir(w2.path(".watchdog/run"))
        assert len([f for f in run if f.startswith("console.")]) == 2, run        # 링크와 지금 소켓
        for n in ("w1", "w4"):
            assert not {"work-permit", "pc-name", "console.sock"} & set(os.listdir(self.w[n].path(".watchdog/run"))), n

    def restarts(self):
        """넷이 쓰는 동안 문을 거듭 죽이고, 문은 커밋했는데 그 답이 망에서 사라지게도 한다."""
        for n in WORKERS:
            self.start_writer(n)
        done, back, rng, t0 = 0, [], random.Random(20676), time.monotonic()
        while done < KILLS + SNAPS or self.oks() < COMMITS:
            assert time.monotonic() - t0 < 90, f"90초 동안 커밋 {self.oks()} 건, 끊기 {done} 번"
            t1, base = time.monotonic(), {n: self.w[n].read("seen").count("ok ") for n in WORKERS}
            vpc.wait(lambda: all(self.w[n].read("seen").count("ok ") >= k + 5 for n, k in base.items()), 30, "끊긴 뒤 넷 모두의 커밋")
            back.append(round(time.monotonic() - t1, 1))
            time.sleep(rng.uniform(0, 0.1))
            if done % 2:
                bad = self.lab.together({n: lambda n=n: self.lose_commit(n) for n in WORKERS})
                assert not any(bad.values()), bad
            else:
                self.door.kill()
                self.start_door()
            done += 1
        self.told["restarts"] = {"cuts": done, "commits": self.oks(), "back_sec": back, "sec": round(time.monotonic() - t0, 1)}

    def dead(self):
        """쓰고 있는 w3 의 전원을 뽑고, 나중에 다시 켠다."""
        self.link["w3"].until(pclink.CUT)
        self.others_done.wait(60)
        pc = self.w["w3"]
        pc.boot()
        pc.start_sshd()
        sec = self.link["w3"].until(pclink.LINKED)
        pc.py(WRITE_ONE, "w3-back")
        self.told["dead"] = {"relink_sec": round(sec, 1)}

    def others(self):
        """w1 이 멎고 w3 이 죽은 동안 w2 와 w4 의 쓰기가 느려지지 않나."""
        try:
            assert self.frozen.wait(60), "w1 의 다리가 안 멎었다"
            before = {n: len(self.seen(n)) for n in ("w2", "w4")}
            time.sleep(4)
            for n in before:
                self.w[n].write("stop", "")
            took = {}
            for n, k in before.items():
                assert self.writers[n].wait(30) == 0, self.writers[n].text()
                rows = [v for i, v in self.seen(n).items() if i > k]
                assert all(v[0] == "ok" for v in rows), rows
                took[n] = sorted(float(v[1]) for v in rows)
                assert len(took[n]) >= 10 and took[n][-1] < 5, f"{n}: {len(took[n])}건, 가장 긴 것 {took[n][-1:]}"
            self.told["others"] = {n: {"n": len(t), "median": t[len(t) // 2], "max": t[-1]} for n, t in took.items()}
        finally:
            self.others_done.set()

    def freeze(self):
        """w1 의 다리가 말없이 멎는다. w1 의 프로그램이 걸리지 않고 오류를 받나, 다리가 깨면 다시 이어지나."""
        w1 = self.w["w1"]
        w1.write("stop", "")
        assert self.writers["w1"].wait(30) == 0, self.writers["w1"].text()
        p = w1.spawn(w1.py_argv(HOLD, "BEGIN", "go"), "hold")      # 쓰기 잠금은 안 쥔다 — 그것은 `silent` 가 본다
        vpc.wait(lambda: "held" in p.text(), 30, "w1 이 트랜잭션을 여는 것")
        old = os.readlink(w1.path(".watchdog/run/db.sock"))
        self.link["w1"].freeze()
        t0 = time.monotonic()
        self.frozen.set()
        w1.write("go", "")
        vpc.wait(lambda: "err" in p.text(), QUIET + LATE, "멎은 다리 뒤의 오류")
        sec = time.monotonic() - t0
        assert "database is locked" in p.text(), p.text()
        vpc.wait(lambda: not w1.exists(".watchdog/run/db.sock"), 10, "짝이 링크를 걷는 것")
        self.link["w1"].thaw()
        t1 = time.monotonic()
        assert p.wait(60) == 0 and "after True" in p.text(), p.text()       # 그 연결이 스스로 다시 이어 읽었다
        assert os.readlink(w1.path(".watchdog/run/db.sock")) != old
        w1.py(WRITE_ONE, "w1-back")
        self.told["freeze"] = {"error_sec": round(sec, 1), "relink_sec": round(time.monotonic() - t1, 1)}

    def silent(self):
        """w2 가 쓰기 트랜잭션을 쥔 채 망이 말없이 죽는다."""
        self.others_done.wait(60)
        w2, wire = self.w["w2"], self.lab.wires["w2"]
        p = w2.spawn(w2.py_argv(HOLD, "INSERT INTO vpc_row VALUES ('w2-held', 0, 'one')", "go"), "hold")
        vpc.wait(lambda: "held" in p.text(), 30, "w2 가 트랜잭션을 여는 것")
        wire.silence()
        t0 = time.monotonic()
        w2.write("go", "")
        got = {}

        def write():
            self.w["w4"].py(WRITE_ONE, "w4-waited")
            got["sec"] = time.monotonic() - t0
        other = threading.Thread(target=write, daemon=True)
        other.start()
        vpc.wait(lambda: "err" in p.text(), QUIET + LATE, "말없이 끊긴 망 뒤의 오류")
        sec = time.monotonic() - t0
        assert "database is locked" in p.text(), p.text()
        self.link["w2"].until(pclink.CUT, sec=QUIET + LATE)
        assert self.permit() > QUIET - 2 * pclink.PULSE_SEC, "끊긴 동안 허가가 새로워졌다"
        other.join(60)
        assert got.get("sec", 99) < QUIET + LATE, f"다른 작업자가 쓴 때: {got}"
        wire.restore()                  # 여기까지 모두 망이 죽은 채로 풀렸다
        back = self.link["w2"].until(pclink.LINKED)
        assert p.wait(60) == 0 and "after True" in p.text(), p.text()
        w2.py(WRITE_ONE, "w2-back")
        self.told["silent"] = {"error_sec": round(sec, 1), "others_waited_sec": round(got["sec"], 1), "relink_sec": round(back, 1)}

    def strangers(self):
        """등록하지 않은 PC 와 번호가 어긋난 다리."""
        new = self.w["new"]
        b = self.lab.bridge(self.tower, "new")
        b.until(pclink.REFUSED, "owner.json")
        assert not new.exists(".watchdog"), "거절한 PC 에 무언가 생겼다"
        b.signal(signal.SIGTERM)
        assert b.wait() == 0
        # 옛 관제소: 이 PC 가 아는 번호가 더 크다
        self.own(new, False, GEN + 1)
        b = self.lab.bridge(self.tower, "new")
        b.until(pclink.REFUSED, "옛 관제소")
        assert not new.exists(".watchdog/run/db.sock")
        b.signal(signal.SIGTERM)
        assert b.wait() == 0
        # 이어진 동안 더 큰 번호를 알게 된다. 폴더가 없는 PC 의 첫 이음도 여기서 본다
        os.unlink(new.path(".watchdog/owner.json"))
        self.own(new, False, GEN)
        b = self.lab.bridge(self.tower, "new")
        b.until(pclink.LINKED)
        new.py(WRITE_ONE, "new")
        self.own(new, False, GEN + 1)
        sec = b.until(pclink.REFUSED, "옛 관제소", sec=pclink.PULSE_SEC + LATE)
        vpc.wait(lambda: not new.exists(".watchdog/run/db.sock"), 10, "옛 다리의 링크가 걷히는 것")
        self.told["strangers"] = {"stale_sec": round(sec, 1)}

    def key(self):
        """강제 명령 열쇠가 정한 것만 여나."""
        def ssh(*args):
            p = self.tower.run(["ssh", "-F", vpc.HOME + "/.ssh/config", "-o", "BatchMode=yes", *args], check=False)
            return p.returncode, p.stdout
        wires, mark = self.lab.wires, "keymark"
        for cmd in (f"touch {mark}", "bash", "pcagent.py version; id", f"link 3 0badc0de; touch {mark}", "link 3 0badc0de loopback"):
            rc, out = ssh("new", cmd)
            assert rc != 0 and '"ok": false' in out and "uid=" not in out, (cmd, rc, out)
        assert not self.w["new"].exists(mark)
        assert ssh("new", "version")[0] == 0
        open_port, shut_port = wires["w4"].port, wires["w2"].port
        assert "SSH-2.0" in ssh("-W", f"127.0.0.1:{open_port}", "w1")[1]
        rc, out = ssh("-W", f"127.0.0.1:{shut_port}", "w1")
        assert rc and "SSH-2.0" not in out and "prohibited" in out, out
        rc, out = ssh("-W", f"127.0.0.1:{open_port}", "new")                     # 다른 PC 의 열쇠 줄에는 그 포트가 없다
        assert rc and "prohibited" in out, out
        rc, out = ssh("-N", "-o", "ExitOnForwardFailure=yes", "-R", "127.0.0.1:0:127.0.0.1:1", "w1")
        assert rc and "forwarding" in out, out

    def ledger(self):
        """작업자들이 본 것과 DB 에 남은 것을 견준다."""
        rows = json.loads(self.tower.py("import json, tracker\nc = tracker.connect_ro()\nprint(json.dumps([list(r) for r in "
                                        "c.execute('SELECT who, n, half, count(*) FROM vpc_row GROUP BY 1, 2, 3')]))"))
        have = collections.defaultdict(dict)
        for who, n, half, k in rows:
            have[who, n][half] = k
        total, whys = collections.Counter(), collections.Counter()
        for n in WORKERS:
            for k, (what, why) in self.seen(n).items():
                got = have.pop((n, k), {})
                total[what] += 1
                whys[why.partition("(")[0]] += what == "fail"
                assert "모른다" not in why, (n, k, why)
                if what == "ok":
                    assert got == {"a": 1, "b": 1}, f"{n} 이 됐다고 본 {k} 번이 {got}"
                elif what == "fail":
                    assert not got, f"{n} 이 안 됐다고 본 {k} 번이 남았다: {got} — {why}"
                else:                   # 답을 듣기 앞에 전원이 나갔다. 되고 안 되고는 모르지만 반쪽이나 두 번은 없다
                    assert got in ({}, {"a": 1, "b": 1}), (n, k, got)
        assert total["ok"] >= COMMITS and total["try"] <= 1, total
        assert sorted(have) == sorted((x, 0) for x in ("w1-back", "w2-back", "w3-back", "w4-waited", "new")), sorted(have)
        assert all(v == {"one": 1} for v in have.values()), dict(have)
        asked = sum(self.w[n].read("seen").count("asked True") for n in WORKERS)
        assert asked, "커밋의 답을 잃는 때가 한 번도 안 걸렸다"
        ends = [ln[4:] for n in WORKERS if n != "w3" for ln in self.writers[n].text().splitlines() if ln.startswith("end ")]
        self.told["ledger"] = {**total, "asked": asked, "why": {k: n for k, n in whys.items() if n},
                               "reconnects": sum(json.loads(x)["reconnects"] for x in ends)}

    def local(self):
        """작업자의 홈에 쓸 수 있는 관제소 DB 가 생기지 않았다."""
        for n, pc in self.w.items():
            db = pc.path(".watchdog/tracker.db")
            if os.path.exists(db):      # 다리가 놓는 작은 읽기 사본은 읽기 전용이고 문의 표가 없다
                assert os.stat(db).st_mode & 0o777 == 0o400, f"{n} 에 쓸 수 있는 tracker.db 가 있다"
                with open(db, "rb") as f:
                    assert b"door_commit" not in f.read()
            assert not [f for f in os.listdir(pc.path(".watchdog")) if f.endswith(("-wal", "-journal"))], n


def _play():
    if why := vpc.missing():
        return {"skip": why}
    got, marks = {}, {}

    def scene(name, fn):
        got.update(lab.together({name: fn}))
        marks[name] = round(time.monotonic() - t0, 1)
    with vpc.Lab() as lab:
        box, t0 = [], time.monotonic()
        scene("setup", lambda: box.append(Stage(lab)))
        if got["setup"]:
            return {"bad": got, "tails": lab.tails()}
        s = box[0]
        s.frozen, s.others_done = threading.Event(), threading.Event()
        jump = [p for p in s.link["w4"].tree() if f"-W [127.0.0.1]:{lab.wires['w4'].port} w1".split() == _args(p)[-3:]]
        s.told["jump"] = len(jump)
        scene("commands", s.commands)
        scene("restarts", s.restarts)
        s.w["w3"].kill()                # 쓰는 가운데 전원이 나간다
        got.update(lab.together({n: getattr(s, n) for n in ("dead", "others", "freeze", "silent", "strangers", "key")}))
        marks["wide"] = round(time.monotonic() - t0, 1)
        got.update(lab.together({"ledger": s.ledger, "local": s.local, "commands-again": s.commands}))
        s.told["marks"] = marks
        tails = lab.tails() if any(got.values()) else ""
    s.told["whole"] = round(time.monotonic() - t0, 1)
    print("가상 PC:", json.dumps(s.told, ensure_ascii=False))
    return {"bad": got, "tails": tails, "told": s.told}


def _args(pid):
    with open(f"/proc/{pid}/cmdline", encoding="utf-8") as f:
        return f.read().split("\0")[:-1]


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    got = vpc.once(tmp_path_factory, "door", _play)
    if "skip" in got:
        pytest.skip(f"가상 PC 를 못 세운다 — {got['skip']}")
    if got["bad"]["setup"]:
        pytest.fail(f"가상 PC 한 벌을 못 세웠다\n{got['bad']['setup']}\n{got['tails']}", pytrace=False)

    def check(*names):
        bad = [f"[{n}]\n{got['bad'][n]}" for n in names if got["bad"][n]]
        if bad:
            pytest.fail("\n".join(bad) + "\n" + got["tails"], pytrace=False)
        return got["told"]
    return check


def test_nothing_is_lost_or_doubled_while_the_door_and_links_die(play):
    """넷이 함께 쓰는 동안 문과 다리가 거듭 죽어도, 됐다고 들은 것은 꼭 한 번 있고 안 됐다고 들은 것은 없다."""
    play("restarts", "ledger")


def test_a_dead_or_frozen_worker_does_not_slow_the_others(play):
    play("others")


def test_a_dead_worker_comes_back_by_itself(play):
    play("dead")


def test_a_worker_notices_a_frozen_bridge(play):
    play("freeze")


def test_a_silent_network_frees_both_sides(play):
    """말없이 끊긴 망: 작업자는 걸리지 않고, 문은 열린 트랜잭션을 되돌려 남이 쓰고, 망이 돌아오면 스스로 다시 이어진다."""
    play("silent")


def test_an_old_or_unknown_console_is_refused(play):
    """주인 파일이 없는 PC 와 더 큰 번호를 아는 PC 는 다리를 안 받는다."""
    play("strangers")


def test_a_worker_is_reached_through_another(play):
    """w4 는 w1 을 거친 ssh 하나로만 이어져 있고, 그 길로 쓴다."""
    assert play("restarts", "others")["jump"] == 1


def test_a_command_on_a_worker_reaches_the_console_and_the_permit_renews(play):
    """진짜 sshd 의 강제 명령 열쇠로도 콘솔의 소켓이 놓이고, 망이 말없이 끊겼다 이어진 뒤에도 그대로다."""
    play("commands", "commands-again")


def test_the_key_opens_only_what_it_says(play):
    play("key")


def test_nothing_writes_a_database_on_a_worker(play):
    play("local")


def test_nothing_is_left_when_the_test_is_killed(play):
    """시험이 SIGKILL 로 죽어도 PC 와 그 안에서 돌던 것이 함께 끝난다."""
    code = ("pc = lab.pc('t')\np = pc.spawn(['sleep', '600'])\nprint(pc.init, *p.tree(), lab.dir, flush=True)\ntime.sleep(600)\n")
    with vpc.killed("", code) as (*pids, d):
        assert len(pids) == 2 and not any(vpc._gone(x) for x in pids)
    vpc.wait(lambda: all(vpc._gone(x) for x in pids), 15, "PC 가 함께 끝나는 것")
    shutil.rmtree(d)
