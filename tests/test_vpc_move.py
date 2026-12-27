"""작업자가 끊기면 그 이슈를 다른 PC 가 잇는 것을 가상 PC 다섯에서 운영의 명령 그대로 본다(이슈 #20676 판 7 할 일 13). 틀은 `tests/vpc/`, 저장소와 원격과
머지의 손은 `test_vpc_home.Stage`, 줄인 때와 유닛은 `vpc/moving.py`, 도구 장부는 `vpc/calls.py` 다.

**몇이 도구를 불렀나는 세션이 도는 PC 의 장부에서 센다.** 전원을 뽑은 PC 의 홈은 바깥에 남아 그것도 읽는다. 5분 점검과 10분 배치는 타이머 대신 시험이
부른다(`Moving.checking`). 장면 하나만 보려면 `VPC_MOVE_ONLY="equip cut"`, 진짜 때로 돌리려면 `VPC_REAL_TIMES=1`.

**평소에는 전원 죽이기 하나만 돈다.** 가상 PC 는 기계에 한 벌만 서서 여섯을 다 돌리면(22분) 머지 게이트의 시한을 넘긴다. 옮기기, 다리, 허가를 고쳤으면
게이트가 안 도는 때에 `WATCHDOG_VPC_LONG=1` 로 모두 돌린다.

여기서 못 보는 것: 진짜 systemd, 진짜 `claude`, 폰 알림이 닿는 것."""
import json
import os
import shlex
import threading
import time

import pytest

import test_vpc_home as home
import vpc
from vpc import moving

PROJ = home.PROJ
SCENES = ("equip", "round", "killed", "waited", "cut", "merging", "leaving")
ONLY = tuple(os.environ.get("VPC_MOVE_ONLY", "").split()) or (SCENES if os.environ.get("WATCHDOG_VPC_LONG") == "1" else ("equip", "killed"))
AUTO = ">>sh true"                      # 새로 뜬 세션마다 도구를 한 번 부른다
WHO = {"killed": ("w2", "one"), "waiting": ("w2", "two"), "cut": ("w3", "three"), "by": ("w1", "busy"), "leaving": ("w3", "pair2")}       # 장면의 PC 와 이슈


class Stage(moving.Moving, home.Stage):
    PLUGINS = {**home.Stage.PLUGINS, "PATH": moving.Moving.PATH["PATH"], "WATCHDOG_PC_KEY": moving.Moving.PATH["WATCHDOG_PC_KEY"]}

    def __init__(self, lab):
        vpc_wd, self.dead = vpc.WD, {}
        vpc.WD = moving.short(os.path.join(lab.dir, "wd"))
        try:
            super().__init__(lab)
        finally:
            vpc.WD = vpc_wd

    def site(self, *a):
        super().site(*a)
        if moving.ACCT:
            text = self.tower.read(".watchdog/site.toml")
            assert text.count('["gitbench"]') == 1
            self.tower.write(".watchdog/site.toml", text.replace('["gitbench"]', '["gitbench", "claude_accounts"]'))

    def start_console(self):
        self.put_units()
        super().start_console()

    def turn(self):
        return self.tower.run([vpc.PYTHON, vpc.CODE + "/batch.py"], env=self.PATH, timeout=240).stdout

    def equip(self):
        for pc in self.w.values():
            self.manned(pc)
        for pc in (self.tower, *self.w.values()):
            pc.write("fake/auto", AUTO)
        said = self.own_units()
        for n, b in self.link.items():
            try:
                b.until(self.linked.strip(), sec=90)
            except AssertionError as e:
                raise AssertionError(f"{e}\n{said}\n{b.text()[-1500:]}") from None
        for n in home.repos.HAVE:
            self.coded(n, self.code)
        self.checking(lambda: self.ready(*home.repos.HAVE), 150, "작업자 셋이 proj 를 받는 것")

    def sh(self, n, cmd, s=None):
        """옮겨 온 세션이 제 도구(`AUTO`)를 부르는 때와 겹쳐도 제 줄을 집는다."""
        was = len(self.fake(n, "ran"))
        self.tell(n, ">>sh " + cmd, s=s)
        row = vpc.wait(lambda: [r for r in self.fake(n, "ran")[was:] if r["cmd"] == cmd], 40, f"{n} 의 세션이 도는 것: {cmd[:80]}")[0]
        assert row["rc"] == 0, f"{cmd}\n{row['rc']} {row['out']}"
        return row

    def ready(self, *names):
        """그 PC 들이 모두 `proj` 의 세션을 받나."""
        got = json.loads(self.tower.py("import json, pcready\nprint(json.dumps({n: pcready.takes(n, 'proj') for n in sys.argv[1:]}))", *names))
        self.told["ready"] = {n: why for n, (ok, why) in got.items() if not ok}
        return not self.told["ready"]

    def tree(self, iid, name):
        return f"{PROJ}/.claude/worktrees/i{iid}-{name}"

    def work(self, key):
        """그 이슈의 세션이 커밋 하나와 커밋 안 한 고침, 새 파일 하나를 만들고 도구를 계속 부른다."""
        n, name = WHO[key]
        s = self.start(name, n)
        branch = f"i{s['iid']}-{name}"
        s["branch"], (s["tip"], _) = branch, self.grow(n, branch, name + ".txt", "커밋한 것")
        self.sh(n, f"cd {self.tree(s['iid'], name)} && echo '새 파일' > {name}-new.txt", s)
        return s

    def snapped(self, s, name, sec=home.repos.SNAP_SEC):
        """떠 둔 것에 새 파일이 들었다."""
        def ok():
            return any(name + "-new.txt" in self.git("tower", "ls-tree", "-r", "--name-only", r) for r in self.refs("refs/wip"))
        vpc.wait(ok, sec, f"{name} 의 커밋 안 한 것이 관제소에 떠지는 것")

    def grow(self, n, branch, name, text):
        row = self.sh(n, f"git worktree add -q -b {branch} {PROJ}/.claude/worktrees/{branch} && cd {PROJ}/.claude/worktrees/{branch} && echo '{text}' > {name} "
                         f"&& git add {name} && git commit -q -m '{text}' && echo '커밋 안 한 것' >> a.py && git rev-parse HEAD", self.last)
        return row["out"].split()[-1], row["t"]

    def start(self, name, n):
        self.last = super().start(name, n)
        return self.last

    def carried(self, s, name, frm):
        """다음 회차가 다른 PC 에 꼭 한 번 떴고, 커밋 안 한 것이 거기 커밋 안 한 채로 있다 → 그 PC."""
        rows = [(w, r) for w in ("tower", *self.w) for r in self.starts(s["iid"], w)]
        assert len(rows) == 2, [(w, r["name"]) for w, r in rows]
        at, new = next((w, r) for w, r in rows if r["sid"] != s["sid"])
        assert at != frm, rows
        top = ["git", "-C", self.tree(s["iid"], name)]
        said = self.pc(at).run([*top, "status", "--porcelain"]).stdout.splitlines()
        assert " M a.py" in said and f"?? {name}-new.txt" in said, (at, said)
        assert self.pc(at).run([*top, "rev-parse", "HEAD"]).stdout.strip() == s["tip"]
        assert "커밋 안 한 것" in self.pc(at).run(["cat", self.tree(s["iid"], name) + "/a.py"]).stdout
        assert "옮겨 온 회차" in new["text"], new["text"][-3000:]
        vpc.wait(lambda: self.fake(at, "tools", sid=new["sid"], end=True), 60, f"{at} 의 다음 회차가 도구를 부르는 것")       # 안 부르면 겹침이 0 이라는 말이 빈다
        return at

    def killed(self):
        """w2 의 전원을 뽑는다. 알리고, 때가 되면 옮기고, 남은 작업자의 세션은 그대로다."""
        self.tower.py("import defaults, tracker\nc = tracker.connect()\ndefaults.put(c, 'launch.pc_order', 'rank')\nc.execute(\"UPDATE pc SET rank=99 WHERE name='tower'\")\nc.commit()")
        s = self.work("killed")
        other = self.start(WHO["by"][1], WHO["by"][0])
        self.tell("w1", ">>loop by", s=other)
        n, name = WHO["waiting"]
        idle = self.work("waiting")
        self.did = self.ask_card(idle["iid"])
        self.tell("w2", ">>loop one", s=s)
        self.beating("w2", "one")
        self.snapped(s, "one")
        self.snapped(idle, name)
        vpc.wait(lambda: not self.fake("w2", "tools", sid=idle["sid"])[-1]["t"] > time.monotonic() - 3, 30, "기다리는 세션이 쉬는 것")
        self.w["w2"].kill()
        t0 = self.dead["w2"] = time.monotonic()
        lost = self.checking(lambda: [x for x in self.bells() if "w2" in x and "닿지" in x], moving.ALERT + 120, "끊긴 것을 알리는 것")
        assert len(lost) == 1 and "세션 2개" in lost[0], lost
        self.told["alert_sec"] = round(time.monotonic() - t0, 1)
        assert len(self.starts(s["iid"])) == 1
        self.checking(lambda: len(self.starts(s["iid"])) > 1, moving.MOVE + 240, "다음 회차가 뜨는 것")
        self.told["moved_sec"] = round(time.monotonic() - t0, 1)
        self.told["to"] = by = self.carried(s, "one", "w2")
        assert self.starts(s["iid"], by)[-1]["t"] - t0 >= moving.MOVE - 15, "20분 앞에 옮겼다"
        self.idle_issue = idle
        self.beating("w1", "by")
        assert self.alive("w1", other) and len(self.starts(other["iid"])) == 1
        self.told["calls"] = self.one_at_a_time(self.dead)

    def ask_card(self, iid):
        return int(self.tower.py("import tracker\nprint(tracker.add_decision(tracker.connect(), int(sys.argv[1]), title='고른다', body='고른다', "
                                 "options=['왼쪽', '오른쪽']))\ntracker.add_issue_tag(tracker.connect(), int(sys.argv[1]), tracker.WAIT_DECISION_TAG)", iid))

    def waited(self):
        """결정을 기다리던(`wait:decision`) 이슈는 자리만 옮겼고, 답하면 거기서 뜬다."""
        s, name = self.idle_issue, WHO["waiting"][1]
        assert len(self.starts(s["iid"])) == 1
        assert [r["moved_to"] for r in self.sql("SELECT moved_to FROM issue_session WHERE issue_id=?", s["iid"])][0], "자리를 안 옮겼다"
        for _ in range(3):
            self.check()
            self.turn()
        assert len(self.starts(s["iid"])) == 1, "답하기 전에 떴다"
        self.answer(self.did, "왼쪽")
        self.checking(lambda: len(self.starts(s["iid"])) > 1, 90, "답한 뒤 뜨는 것")
        self.carried(s, name, "w2")
        self.one_at_a_time(self.dead)

    def cut(self):
        """w3 의 망만 끊는다. 거기 세션은 스스로 멈추고, 옮긴 뒤 이으면 옛 세션이 멈춘 뒤에야 허가와 문이 간다."""
        s, w3 = self.work("cut"), self.w["w3"]
        self.tell("w3", ">>both three", s=s)
        self.beating("w3", "three.sub")
        self.snapped(s, "three")
        self.lab.wires["w3"].silence()
        t0 = time.monotonic()
        self.checking(lambda: len(self.starts(s["iid"])) > 1, moving.MOVE + 240, "다음 회차가 뜨는 것")
        old = [r["t"] for r in self.fake("w3", "tools", sid=s["sid"])]
        self.told["cut"] = {"held_sec": round(max(old) - t0, 1), "moved_sec": round(max(r["t"] for r in self.starts(s["iid"])) - t0, 1)}
        assert max(old) - t0 < moving.FRESH + 10 and self.still("w3", "three", "three.sub") and self.alive("w3", s), self.told["cut"]
        self.told["cut"]["to"] = self.carried(s, "three", "w3")
        w, stale = moving.Watch(w3, [s["sid"]]), w3.read(".watchdog/run/work-permit").strip()
        t1 = time.monotonic()
        self.lab.wires["w3"].cut()                      # 오래 죽었던 이음은 끊긴 것으로 돌아온다
        self.lab.wires["w3"].restore()
        try:
            vpc.wait(lambda: w.rows and w.rows[-1]["permit"] not in ("", stale) and not w.rows[-1]["live"], 180, "옛 세션이 멈추고 허가가 다시 가는 것")
        except AssertionError as e:
            raise AssertionError(f"{e}\n{self.link['w3'].row()}\n{w.rows[-6:]}\n{self.link['w3'].text()[-2500:]}") from None
        time.sleep(8)
        rows = w.stop()
        gone = next(r["t"] for r in rows if not r["live"])
        early = [r for r in rows if r["live"] and (r["permit"] != stale or r["door"])]
        assert any(r["door"] for r in rows), ("문이 다시 안 열렸다", rows[-4:])
        self.told["cut"]["back"] = {"stopped": round(gone - t1, 1), "permit": round(next(r["t"] for r in rows if r["permit"] not in ("", stale)) - t1, 1)}
        assert not early, json.dumps([early[:3], rows[:8]])
        self.told["cut"]["calls"] = self.one_at_a_time(self.dead)
        self.beating("w1", "by")

    def type_owner(self, pc):
        """갖출 것이 보이는 명령을 사람이 친다. 여기의 ssh 는 관제소의 열쇠라 강제 명령에 걸리니, 그 PC 에서 도는 쪽만 같은 글로 돌린다."""
        path = f".watchdog/run/pc-ready/{pc.name}.json"

        def shown():
            return next((i["cmd"] for i in json.loads(self.tower.read(path) or '{"front": []}')["front"] if i["key"] == "owner" and i["level"] == "block"), "")
        words = shlex.split(self.checking(shown, 90, "「이 관제소의 작업자로 적기」가 서는 것"))
        there, script = words[words.index("<") - 1], words[words.index("<") + 1]
        assert os.path.basename(script) == "pcown.py" and there.startswith("python3 - "), words
        with open(os.path.join(vpc.WD, "pcown.py"), encoding="utf-8") as f:
            pc.run(there, input=f.read())

    def round(self):
        """새 PC 하나를 화면의 폼으로 더한다 → 갖추면 다리가 저절로 서고 이슈가 저절로 거기 뜬다 → 화면에서 뺀다 → 아무것도 안 남는다."""
        w5 = self.w["w5"] = self.lab.pc("w5")
        w5.write(".gitconfig", self.w["w1"].read(".gitconfig").replace("w1", "w5"))
        w5.write(".claude.json", self.w["w1"].read(".claude.json"))
        w5.write(".local/bin/claude", self.w["w1"].read(".local/bin/claude"), mode=0o755)
        top = home.repos.launch.TOP
        w5.write(f"{top}/pcagent.py", self.w["w1"].read(f"{top}/pcagent.py"), 0o755)
        self.manned(w5, sent=bool(moving.ACCT))
        w5.write("fake/auto", AUTO)
        w5.start_sshd()
        self.lab.wire(self.tower, w5, permitopen=None, agent=f"{vpc.HOME}/{top}/pcagent.py")
        self.clone("w5")
        t, form = time.monotonic(), {"ssh": "w5", "on_mode": "always", "slots": "0", "session_slots": "4", "rank": "1"}
        code, page = self.post("/settings/pc/add", name="w5", jobs="session", **form)
        assert code in (200, 303), (code, page[-600:])
        self.link["w5"] = b = moving.Link(self.tower, "w5")
        self.tower.py("import defaults, tracker\nc = tracker.connect()\ndefaults.put(c, 'launch.pc_order', 'rank')\nc.execute(\"UPDATE pc SET rank=8 WHERE name='tower'\")\nc.commit()")
        self.type_owner(w5)
        b.until(self.linked.strip(), sec=120)
        self.checking(lambda: self.ready("w5"), 120, "w5 가 proj 를 받는 것")
        self.told["round"] = {"ready_sec": round(time.monotonic() - t, 1)}
        iid = self.issue["pair1"]
        code, page = self.launch(iid)                   # PC 를 안 골랐다
        assert code == 302, (code, page)
        s = vpc.wait(lambda: self.starts(iid, "w5"), 20, "저절로 w5 에 뜨는 것")
        assert not self.starts(iid) and len(s) == 1 and any("w5" in x for x in self.rows(iid)["logs"]), self.rows(iid)["logs"]
        self.tower.py("import defaults, tracker\nc = tracker.connect()\ndefaults.put(c, 'launch.pc_order', 'load')\nc.commit()")
        code, page = self.post("/settings/pc/leave", name="w5", **{"del": "1"})
        assert code in (200, 303), (code, page[-600:])
        self.turn_off({"iid": iid, "sid": s[0]["sid"], "bg": s[0]["sid"][:8]})
        t = time.monotonic()
        try:
            self.checking(lambda: not self.sql("SELECT 1 FROM pc WHERE name='w5'"), 180, "w5 가 등록에서 지워지는 것")
        except AssertionError as e:
            raise AssertionError(f"{self.sql('SELECT * FROM pc WHERE name=?', 'w5')}\n{e}") from None
        self.told["round"]["left_sec"] = round(time.monotonic() - t, 1)
        left = {"유닛": "watchdog-link-w5" in self.units(), "거울": self.tower.exists(".watchdog/mirror/w5"), "허가": w5.exists(".watchdog/run/work-permit"),
                "다리의 파일": [x for x in os.listdir(self.tower.path(".watchdog/run")) if "w5" in x], "준비": self.tower.exists(".watchdog/run/pc-ready/w5.json"),
                "그 PC 의 짝": [v for v in w5.running().values() if "sshd" not in v[0] and "pcagent" in " ".join(v)]}
        assert not any(left.values()), left
        self.told["round"]["login"] = self.login_after("w5", sent=bool(moving.ACCT))
        del self.link["w5"], self.w["w5"]
        w5.kill()

    def login_after(self, name, sent):
        """뺀 PC 에 관제소가 보낸 로그인은 신원 표기까지 없고, 거기서 한 로그인은 그대로 있어 남겼다고 적혀 있다."""
        pc = self.pc(name)
        has = "vpc-r-" + name in pc.read(".claude/.credentials.json")
        told = bool(self.sql("SELECT 1 FROM setting WHERE key=?", "pc.login_left." + name))
        assert (has, told) == (not sent, not sent), (name, has, told, os.listdir(pc.path(".claude")))
        if sent:
            assert not pc.exists(".claude/.credentials.json.placed") and "vpc-acct" not in pc.read(".claude.json")
        return "보낸 것을 거뒀다" if sent else "거기서 한 것이라 뒀다"

    def home_dies(self, job, frm):
        """집을 끄고, 새 집이 그 요청을 끝낼 때까지 점검을 돌린다 → 새 집. 원격의 기준 브랜치에 꼭 한 번 들었다."""
        self.pc(frm).kill()
        t0 = self.dead[frm] = time.monotonic()
        self.checking(lambda: self.mreq(job["branch"])["state"] in ("merged", "failed"), moving.MOVE + 300, "새 집이 머지를 끝내는 것")
        row = self.mreq(job["branch"])
        assert row["state"] == "merged", (row["state"], row["detail"])
        self.told["home"] = {"sec": round(time.monotonic() - t0, 1), "to": self.sql("SELECT home FROM repo WHERE key='proj'")[0]["home"]}
        assert self.told["home"]["to"] != frm
        vpc.wait(lambda: self.fell(job["tip"]) == 1, 60, "원격에 한 번 드는 것")
        return self.told["home"]["to"]

    def merging(self):
        """집(w1)의 전원을 게이트 도중에 뽑는다. 새 집이 그 요청을 처음부터 다시 해 한 번만 넣는다."""
        self.to("w1")
        job = self.fork("land", "land.txt", "집이 죽는 머지", n="w3" if self.w["w2"].alive() is False else "w2")
        self.hold("w1", "gate")
        self.ask(job)
        self.at("w1", "gate")
        self.home_dies(job, "w1")
        self.one_at_a_time(self.dead)

    def leaving(self):
        """산 세션이 있는 w3 을 「지금 옮긴다」로 뺀다. 세션이 멈춘 뒤에 다음 회차가 뜬다. 격리 파일이 섰다 걷히기까지를 잰다."""
        s, file = self.work("leaving"), self.tower.path(".watchdog/run/moved-w3.json")
        self.tell("w3", ">>loop pair2", s=s)
        self.beating("w3", "pair2")
        self.snapped(s, "pair2")
        t0, seen, end = time.monotonic(), [], threading.Event()

        def look():
            while not end.wait(0.05):
                if (now := os.path.exists(file)) != bool(len(seen) % 2):
                    seen.append(round(time.monotonic() - t0, 1))
        t = threading.Thread(target=look, daemon=True)
        t.start()
        try:
            code, page = self.post("/settings/pc/leave", name="w3", how="move")
            assert code in (200, 303), (code, page[-600:])
            self.checking(lambda: len(self.starts(s["iid"])) > 1, 400, "다음 회차가 뜨는 것")
            old = max(r["t"] for r in self.fake("w3", "tools", sid=s["sid"]))
            told = self.told["leaving"] = {"last_call": round(old - t0, 1), "moved_sec": round(max(r["t"] for r in self.starts(s["iid"])) - t0, 1)}
            told["to"] = self.carried(s, "pair2", "w3")
            self.checking(lambda: self.sql("SELECT jobs FROM pc WHERE name='w3'")[0]["jobs"] == "run" and "watchdog-link-w3" not in self.units(), 240, "w3 을 다 거두는 것")
            told["left_sec"] = round(time.monotonic() - t0, 1)
        finally:
            end.set()
            t.join()
            self.told.setdefault("leaving", {})["quarantine"] = seen        # [선 때, 걷힌 때, …]
        assert not self.w["w3"].exists(".watchdog/run/work-permit")
        self.told["leaving"]["login"] = self.login_after("w3", sent=False)
        self.one_at_a_time(self.dead)


def _play():
    if why := vpc.missing():
        return {"skip": why}
    got, box, tails = {}, [], ""
    with vpc.Lab(sweep=True) as lab:
        got.update(lab.together({"setup": lambda: box.append(Stage(lab))}))
        for name in SCENES if box else ():
            if name not in ONLY:
                continue
            got.update(lab.together({name: getattr(box[0], name)}))
            print(name, "짐" if got[name] else "섬", json.dumps(box[0].told, ensure_ascii=False), got[name][-900:] if got[name] else "", flush=True)
            if got[name] and name == "equip":
                break
        if any(got.values()):
            tails = lab.tails()
        if out := os.environ.get("VPC_MOVE_KEEP"):
            for n, pc in lab.pcs.items():
                pc_dir = os.path.join(out, n)
                os.makedirs(pc_dir, exist_ok=True)
                for rel in (".watchdog/run", ".watchdog/tracker.db", ".watchdog/tracker.db-wal", ".watchdog/mirror/w2/live.json", ".watchdog/merge-worker.log", "fake"):
                    vpc.subprocess.run(["cp", "-r", "--", pc.path(rel), pc_dir], stderr=vpc.subprocess.DEVNULL)
            if box:
                with open(os.path.join(out, "said"), "w", encoding="utf-8") as f:
                    f.write(getattr(box[0], "said", ""))
    return {"bad": got, "tails": tails, "told": box[0].told if box else {}}


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    got = vpc.once(tmp_path_factory, "move", _play)
    if "skip" in got:
        pytest.skip(f"가상 PC 를 못 세운다 — {got['skip']}")

    def check(name):
        bad = [f"[{n}]\n{got['bad'][n]}" for n in ("setup", "equip", name) if got["bad"].get(n)]
        if bad:
            pytest.fail("\n".join(bad) + "\n" + json.dumps(got["told"], ensure_ascii=False) + "\n" + got["tails"], pytrace=False)
        if name not in got["bad"]:
            assert name not in ONLY, "앞 장면이 져서 안 돌았다"
            pytest.skip("긴 장면이라 평소에는 안 돈다 — WATCHDOG_VPC_LONG=1")
        return got["told"]
    return check


def test_a_worker_is_added_used_and_removed(play):
    play("round")


def test_a_dead_workers_issue_goes_on_elsewhere(play):
    play("killed")


def test_an_issue_waiting_for_an_answer_only_moves(play):
    play("waited")


def test_a_cut_worker_never_works_beside_its_successor(play):
    play("cut")


def test_a_merge_lands_once_when_its_home_dies(play):
    play("merging")


def test_a_worker_is_emptied_by_moving_its_live_session(play):
    play("leaving")
