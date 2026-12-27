"""작업자마다의 다리를 가상 PC 넷에서 운영의 명령 그대로 돌린다(이슈 #20676 판 7 할 일 1). 틀은 `tests/vpc/` 다.

관제소 PC(tower)와 작업자 셋이다. w1 로 가는 곧은 길이 말없이 막히고, w2 의 열쇠 줄은 넘기기를 막고, w3 의 것은 `bin/pc check` 가 적어 주는 꼴이다.
w1 의 다리는 1분 뒤 w2 를 지나쳐 w3 을 거쳐 이어지고, 곧은 길이 돌아오면 바꿔 탄다. 끝으로 w1 을 거둔다.

줄인 상수는 하나다: 거치는 동안 곧은 길을 다시 보는 사이(운영은 10분). 여기서 못 보는 것: systemd 가 유닛을 띄우고 멈추는 것(`tests/test_pclink.py` 가
가짜로 본다)."""
import json
import os
import signal
import time

import pytest

import pclink
import vpc

GEN, LOOK = 3, 15
WORKERS = ("w1", "w2", "w3")
BLOCK = f'Match originalhost w1 exec "test -e {vpc.HOME}/blocked"\n  ProxyCommand sleep 600\n'
BRIDGE = f"import pclink\npclink.VIA_LOOK_SEC = {LOOK}\nsys.exit(pclink.main(sys.argv[1:]))"
DROP = "import pclink\nprint(repr(pclink.drop(*sys.argv[1:])))"
HOLD = """import os, time, tracker
c = tracker.connect()
c.execute("INSERT INTO setting(key, value, updated) VALUES('vpc.held', '1', '')")
print("held", flush=True)
while not os.path.exists(sys.argv[1]):
    time.sleep(0.2)
c.commit()
print("done", flush=True)"""
# PC 안에서는 /etc/ssh 의 주인이 다르게 보여 ssh 가 제 설정 파일을 거절한다. 다리는 `--ssh-config` 로 비켜 가고, `drop` 에는 그 자리가 없다
SSH = f'#!/bin/sh\nexec ssh -F {vpc.HOME}/.ssh/config "$@"\n'
KEY = {"WATCHDOG_PC_KEY": vpc.HOME + "/.ssh/id_ed25519", "WATCHDOG_PC_SSH": vpc.HOME + "/ssh-f"}
PERMIT = ".watchdog/run/work-permit"


class Stage:
    def __init__(self, lab):
        self.lab, self.told = lab, {}
        self.tower = lab.pc("tower")
        self.w = {n: lab.pc(n) for n in WORKERS}
        self.tower.write(".ssh/config", BLOCK)
        self.tower.write("ssh-f", SSH, mode=0o700)
        for n, pc in self.w.items():
            pc.start_sshd()
            lab.wire(self.tower, pc, permitopen=() if n == "w2" else None)
        self.tower.py("import tracker\ntracker.connect()")
        for pc, here in ((self.tower, True), *((pc, False) for pc in self.w.values())):
            pc.py("import owner\nowner.write(sys.argv[1] == 'True', int(sys.argv[2]), 'tower')", here, GEN)
        self.tower.spawn([vpc.PYTHON, vpc.CODE + "/dbdoor.py", "serve"], "door")
        self.link = {n: lab.bridge(self.tower, n) for n in ("w2", "w3")}
        self.link["w1"] = b = self.tower.spawn(self.tower.py_argv(BRIDGE, "run", "--name", "w1", "--target", "w1", "--ssh-config",
                                                                  f"{vpc.HOME}/.ssh/config", "--errand"), "link-w1", kind=vpc.Bridge)
        b.name = "w1"
        for b in self.link.values():
            b.until(pclink.LINKED)

    def around(self):
        """곧은 길이 말없이 막혔다 → 1분 뒤 w3 을 거쳐 이어진다."""
        b = self.link["w1"]
        assert "via" not in b.row() and b.row()["why"] == ""
        self.tower.write("blocked", "")
        self.lab.wires["w1"].cut()                      # 서 있던 이음. 새로 거는 것은 위의 설정이 삼킨다
        self.lab.wires["w1"].restore()
        t0 = time.monotonic()
        b.until(pclink.CUT)
        vpc.wait(lambda: b.row().get("via"), 200, "거쳐서 이어지는 것")
        row, self.told["around"] = b.row(), round(time.monotonic() - t0, 1)
        assert (row["state"], row["via"]) == (pclink.LINKED, "w3") and self.told["around"] >= pclink.VIA_SEC, (row, self.told)
        said = b.text()
        assert "w2 경유도 안 된다: 그 PC 의 sshd 가 넘기기를 거절했다" in said, said[-2000:]
        assert self.w["w1"].py("import tracker\nprint(tracker.connect().execute('SELECT 7').fetchone()[0])").strip() == "7"       # 문도 그 길로 간다
        vpc.wait(lambda: self.w["w1"].exists(PERMIT), 30, "거쳐서 받은 허가")

    def straight(self):
        """막힌 동안은 거친 길에 머물고, 풀리면 곧은 길로 바꿔 탄다. 그 PC 의 프로그램이 쥔 트랜잭션이 끝난 뒤에 탄다."""
        b = self.link["w1"]
        time.sleep(LOOK + 10)
        assert b.row().get("via") == "w3", b.row()
        w1 = self.w["w1"]
        held = w1.spawn(w1.py_argv(HOLD, vpc.HOME + "/go"), "held")
        vpc.wait(lambda: "held" in held.text(), 30, "작업자의 트랜잭션")
        os.unlink(self.tower.path("blocked"))
        time.sleep(LOOK + 10)
        assert b.row().get("via") == "w3" and held.poll() is None, b.row()
        w1.write("go", "")
        vpc.wait(lambda: "done" in held.text(), 30, "작업자의 커밋")
        assert "1" == self.tower.py("import tracker\nprint(tracker.connect().execute(\"SELECT value FROM setting WHERE key = 'vpc.held'\").fetchone()[0])").strip()
        vpc.wait(lambda: (r := b.row())["state"] == pclink.LINKED and "via" not in r, 60, "곧은 길로 바꿔 타는 것")

    def drop(self):
        """도는 다리는 안 거둔다. 멈춘 뒤에 거두면 양쪽에 아무것도 안 남고, 곧은 길이 막혀도 w3 을 거쳐 거둔다."""
        b, w1 = self.link["w1"], self.w["w1"]
        vpc.wait(lambda: w1.exists(PERMIT), 30, "허가")
        assert "못 멈췄다" in self.tower.py(DROP, "w1", env=KEY)
        # 같은 PC 를 다른 이름, 다른 ssh 자리로 등록했던 것을 뺀다 — 산 다리의 것을 안 뺏는다
        self.tower.write(".ssh/config", f"Host again\n  HostName 127.0.0.1\n  Port {self.lab.wires['w1'].port}\n  HostKeyAlias w1\n", append=True)
        at = os.readlink(w1.path(".watchdog/run/db.sock"))
        assert self.tower.py(DROP, "old", "again", env=KEY).strip() == "''"
        assert w1.exists(PERMIT) and os.readlink(w1.path(".watchdog/run/db.sock")) == at and b.row()["state"] == pclink.LINKED
        for blocked in (False, True):
            if blocked:
                b = self.link["w1"] = self.lab.bridge(self.tower, "w1", errand=True)
                b.until(pclink.LINKED)
                vpc.wait(lambda: w1.exists(PERMIT), 30, "허가")
            b.signal(signal.SIGTERM)
            b.wait()
            assert w1.exists(PERMIT)
            if blocked:
                self.tower.write("blocked", "")
            assert self.tower.py(DROP, "w1", env=KEY).strip() == "''"
            assert not w1.exists(PERMIT) and not [x for x in os.listdir(self.tower.path(".watchdog/run")) if x.startswith("link-w1.")]
            assert self.link["w3"].row()["state"] == pclink.LINKED


def _play():
    if why := vpc.missing():
        return {"skip": why}
    got, box = {}, []
    with vpc.Lab() as lab:
        got.update(lab.together({"setup": lambda: box.append(Stage(lab))}))
        for name in ("around", "straight", "drop") if box else ():
            got.update(lab.together({name: getattr(box[0], name)}))
        tails = lab.tails() if any(got.values()) else ""
    told = box[0].told if box else {}
    print("가상 PC:", json.dumps(told, ensure_ascii=False))
    return {"bad": got, "tails": tails, "told": told}


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    got = vpc.once(tmp_path_factory, "links", _play)
    if "skip" in got:
        pytest.skip(f"가상 PC 를 못 세운다 — {got['skip']}")
    if got["bad"]["setup"]:
        pytest.fail(f"가상 PC 한 벌을 못 세웠다\n{got['bad']['setup']}\n{got['tails']}", pytrace=False)

    def check(name):
        if got["bad"][name]:
            pytest.fail(f"[{name}]\n{got['bad'][name]}\n{got['tails']}", pytrace=False)
        return got["told"]
    return check


def test_a_blocked_worker_is_reached_through_another(play):
    assert play("around")["around"] < pclink.VIA_SEC + 100


def test_the_straight_road_is_taken_again(play):
    play("straight")


def test_a_dropped_worker_keeps_nothing(play):
    play("drop")
