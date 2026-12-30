"""다른 PC 의 세션을 띄우고 거기에 말을 건네는 것을 가상 PC 다섯에서 운영의 명령 그대로 본다(이슈 #20676 판 4 할 일 11). 틀은 `tests/vpc/` 다.

관제소 PC(tower)에는 DB 문과 콘솔과 다리 넷이, 작업자(w1~w4)에는 `sshd` 와 명령줄로 뜨는 가짜 `claude`(`vpc/fakecli.py`)가 있다. 작업자의 코드는
다리가 보낸 것이고 훅은 거기 든 `hooks.json` 의 것이다. **몇 번 했나는 작업자가 적은 장부**(`fake/starts`·`fake/heard`)에서 센다 — 관제소의 DB 는
제가 한 줄 아는 것을 말할 뿐이다. 콘솔의 주소는 아무도 안 듣는 곳이라, 작업자의 명령은 다리의 소켓으로만 콘솔에 닿는다.

여기서 못 보는 것: 진짜 `claude` 의 출력과 잡 상태의 바뀜, 진짜 회선의 느림, systemd. 거울과 다리가 없는 관제소가 그대로인 것은
`test_vpc_mirror.py` 의 첫 장면이 본다."""
import fcntl
import hashlib
import json
import os
import re
import signal
import threading
import time

import pytest

import vpc
from vpc.stage import Office

WORKERS = ("w1", "w2", "w3", "w4")
TOP = ".local/share/watchdog-pc"
PROJ = vpc.HOME + "/git/proj"
DEAD_URL = "http://198.51.100.7"        # 시험용 대역 — 아무도 안 듣는다
SEEN_SEC, HEARD_SEC = 5, 2              # 계획의 합격선: 띄운 세션이 목록과 대화에 서기까지, 보낸 글이 소켓에 닿기까지
PERMIT_SEC = 540
BIG = 100 << 20
# `fake/gate` 가 있으면 띄우기만 거기서 멈춰 선다 — 부탁이 닿은 뒤에 답만 끊으려는 장면이 쓴다
CLAUDE = (f'#!/bin/sh\ncase " $* " in *" --bg "*) while [ -e {vpc.HOME}/fake/gate ]; do : > {vpc.HOME}/fake/at-gate; sleep 0.05; done;; esac\n'
          f'exec {vpc.PYTHON} {vpc.CODE}/tests/vpc/fakecli.py "$@"\n')
# 배치의 두 걸음 — 10분 배치가 맡긴 것을 잇는 것과 5분 점검이 했는지 모르는 것을 묻는 것
RESUME = "import json, batch\nprint(json.dumps(batch.resume_on_acct(), ensure_ascii=False))"
SETTLE = "import json, batch, tracker\nprint(json.dumps(batch.settle_asks(tracker.connect()), ensure_ascii=False))"
DUE = ("import tracker\nc = tracker.connect()\nn = c.execute(\"UPDATE work SET not_before=? WHERE kind='chat_sched' AND state='queued' AND issue_id=?\","
       " (tracker._now(), int(sys.argv[1]))).rowcount\nc.commit()\nprint(n)")
WAKE = "import batch\nprint(batch.wake_waiting_pans())"
SWEEP = "import json, batch\nprint(json.dumps(batch.sweep_finished(now=sys.argv[1] or None), ensure_ascii=False))"


def _plain(page):
    return " ".join(re.sub(r"(?s)<(script|style|svg|nav).*?</\1>|<[^>]+>", " ", page).split())[-1500:]


def _later(minutes):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + 60 * minutes))


class Stage(Office):
    def __init__(self, lab):
        self.lab, self.told, self.link, self.first = lab, {}, {}, {}
        self.tower = lab.pc("tower")
        self.w = {n: lab.pc(n) for n in WORKERS}
        self.issue = self.seed()
        self.linked = self.tower.py("import pclink\nprint(pclink.LINKED)")
        self.site(DEAD_URL)
        for pc in (self.tower, *self.w.values()):
            pc.write(".local/bin/claude", CLAUDE, mode=0o755)
            self.own(pc, pc is self.tower)
        with open(os.path.join(vpc.WD, "pcagent.py"), encoding="utf-8") as f:
            agent = f.read()
        for pc in self.w.values():
            pc.start_sshd()
            pc.write(TOP + "/pcagent.py", agent, 0o755)
            lab.wire(self.tower, pc, permitopen=None, agent=f"{vpc.HOME}/{TOP}/pcagent.py")
        for pc in (self.tower, *self.w.values()):           # 관제소 PC 에도 있다 — 잘못 떨어지면 거기서 정말 뜬다
            pc.run("git init -q -b main git/proj && cd git/proj && git config user.name t && git config user.email t@example.invalid && echo 1 > a.py "
                   "&& git add . && git commit -q -m 첫")
            pc.write(".claude.json", json.dumps({"projects": {PROJ: {"hasTrustDialogAccepted": True}}}))
        self.tower.spawn([vpc.PYTHON, vpc.CODE + "/dbdoor.py", "serve"], "door")
        self.code = self.prepare(vpc.CODE)
        self.start_console()

    def seed(self):
        """등록된 저장소와 PC, 장면이 쓰는 이슈들 → `{이름: 번호}`. 보낸 글을 5초 들고 있는 「보내기 취소 시간」은 끈다 — 닿는 때를 잰다."""
        names = (*WORKERS, "silent", "lost", "idle", "window", "held")
        return dict(zip(names, json.loads(self.tower.py(
            "import defaults, json, pcs, repos, tracker\nc = tracker.connect()\ndefaults.put(c, 'talk.hold_s', '0')\nc.commit()\nrepos.add(c, 'proj', github='own/proj', base='main')\n"
            "repos.bind(c, 'proj', 'local', sys.argv[1])\n"
            "for n in sys.argv[2].split(): pcs.add(c, pcs.validate({'name': n, 'ssh': n, 'jobs': 'session', 'on_mode': 'always', 'slots': '0',"
            " 'session_slots': '4', 'rank': '9'}), 0)\n"
            "print(json.dumps([tracker.create(c, t, size='M', tags='repo:proj') for t in sys.argv[3:]]))",
            PROJ, " ".join(WORKERS), *(f"가상 이슈 {n}" for n in names)))))

    def prepare(self, dep):
        self.tower.run([vpc.PYTHON, vpc.CODE + "/pccode.py", "prepare", "--deploy", dep, "--src", vpc.CODE])
        return json.loads(self.tower.read(".watchdog/run/pc-code/want.json"))["code"]

    # 묻기

    def fake(self, n, name, **want):
        """그 PC 의 가짜 `claude` 가 적은 장부의 줄 가운데 `want` 와 같은 것."""
        rows = [json.loads(ln) for ln in (self.tower if n == "tower" else self.w[n]).read("fake/" + name).splitlines(True) if ln.endswith("\n")]
        return [r for r in rows if all(r.get(k) == v for k, v in want.items())]

    def starts(self, iid, n=""):
        """그 이슈의 발사로 다섯 PC 에서 뜬 것 전부(이어 띄운 것은 뺀다)."""
        return [r for w in ([n] if n else ("tower", *WORKERS)) for r in self.fake(w, "starts", how="launch") if f"#{iid} " in r["name"]]

    def rows(self, iid):
        """관제소가 아는 그 이슈의 세션들과, 됐는지 모르는 일(모든 이슈의 것)."""
        return json.loads(self.tower.py(
            "import json, tracker\nc = tracker.connect_ro()\nprint(json.dumps({'sessions': [dict(r) for r in c.execute('SELECT bg_id, claude_sid, pc "
            "FROM issue_session WHERE issue_id=? ORDER BY id', (sys.argv[1],))], 'logs': [r[0] for r in c.execute('SELECT text FROM issue_log WHERE "
            "issue_id=? ORDER BY id', (sys.argv[1],))], 'tags': c.execute('SELECT tags FROM issue WHERE id=?', (sys.argv[1],)).fetchone()[0], "
            "'unsure': [r[0] for r in c.execute(\"SELECT kind FROM work WHERE state='uncertain' ORDER BY id\")]}))", iid))

    def coded(self, n, code, sec=120):
        b = self.link[n]
        vpc.wait(lambda: (r := b.row()).get("code", {}).get("at") == code and not r["code"]["now"] and r["errand"]["up"], sec, f"{n} 의 코드 {code[:8]}")
        vpc.wait(lambda: PROJ in json.loads(self.tower.read(f".watchdog/mirror/{n}/live.json") or "{}").get("trust", ()), 30, f"{n} 이 폴더를 알리는 것")

    # 누르기

    def launch(self, iid, **form):
        """이슈의 「띄우기」 → (코드, 글). 뜨면 302 다."""
        code, page = self.post(f"/issues/{iid}/session", model="sonnet", effort="high", **form)
        return code, _plain(page)

    def tell(self, n, text, *files, s=None):
        """세션에 글을 보내고 소켓에 온 것을 본다 → (온 글의 줄, 걸린 초)."""
        s, t, pace = s or self.first[n], time.monotonic(), vpc.Pace()
        code, got = self.send(s["iid"], s["sid"], text, *files)
        while code == 409 and "닿지 않는다" in got.get("error", "") and pace.squeezed() and pace.within(time.monotonic() - t, 10):
            time.sleep(1)                   # 맥박까지 밀린 기계다. 거절한 글은 안 간 것이라 다시 보낸다
            code, got = self.send(s["iid"], s["sid"], text, *files)
        assert code == 200, (n, text[:80], code, got)
        hit = vpc.wait(lambda: [r for r in self.fake(n, "heard", sid=s["sid"]) if text in r["text"]], 30, f"{n} 의 소켓에 「{text[:40]}」")
        assert len(hit) == 1, hit
        return hit[0], round(hit[0]["t"] - t, 2)

    def beats(self, n, name):
        return len(self.w[n].read(f"fake/loop.{name}").splitlines())

    def beating(self, n, name):
        was = self.beats(n, name)
        vpc.wait(lambda: self.beats(n, name) > was + 1, 20, f"{n} 의 {name} 이 도는 것")

    def still(self, n, *names):
        """2초 동안 도구가 하나도 안 돈다."""
        was = [self.beats(n, x) for x in names]
        time.sleep(2)
        return [self.beats(n, x) for x in names] == was

    # 장면

    def equip(self):
        t = time.monotonic()
        for n in WORKERS:
            self.link[n] = self.lab.bridge(self.tower, n, feed=True, errand=True)
        for n in WORKERS:
            self.coded(n, self.code)
            assert os.readlink(self.w[n].path(TOP + "/code")) == "code-" + self.code
        self.told["equip_sec"] = round(time.monotonic() - t, 1)

    def born(self, name, n):
        """이슈 `name` 을 `n` 에 띄운다. 목록과 대화에 서기까지 잰다."""
        iid, t, pace = self.issue[name], time.monotonic(), vpc.Pace()
        code, page = self.launch(iid, pc=n)
        assert code == 302, (n, code, page)
        s = vpc.wait(lambda: self.starts(iid), 10, f"{n} 에 세션이 뜨는 것")
        s = {"iid": iid, "sid": s[0]["sid"], "bg": s[0]["sid"][:8], "text": s[0]["text"], "pid": s[0]["pid"]}
        took = {"press": round(time.monotonic() - t, 1)}
        want = {"list": ("/sessions/list", f'data-key="{s["bg"]}"'), "talk": (f"/issues/{iid}/talk/flow?sid=", "했다 — ")}

        def shown():
            took.update({k: round(time.monotonic() - t, 1) for k, (path, mark) in want.items() if k not in took and mark in self.get(path)[1]})
            return len(took) == 3
        vpc.wait(shown, 30, f"{name}: 목록과 대화")
        self.told.setdefault("born_sec", {})[name] = took
        assert pace.within(max(took["talk"], took["list"]), SEEN_SEC), took
        return s

    def launched(self):
        """넷을 한꺼번에 띄운다. 고른 PC 에 하나씩만 뜨고 발사문의 자리는 그 PC 의 것이다."""
        bad = self.lab.together({n: (lambda n=n: self.first.__setitem__(n, self.born(n, n))) for n in WORKERS})
        assert not any(bad.values()), "\n".join(bad.values())
        for n in WORKERS:
            s = self.first[n]
            assert len(self.starts(s["iid"])) == len(self.starts(s["iid"], n)) == 1
            assert "{wd_" not in s["text"] and f"{TOP}/code/bin/" in s["text"], s["text"][:2000]
            assert [(r["bg_id"], r["pc"]) for r in self.rows(s["iid"])["sessions"]] == [(s["bg"], n)]

    def at_home(self):
        """관제소 PC 에서 이슈의 세션이 뜬 적이 있나 — 어느 장면에서도 없어야 한다."""
        return [r for r in self.fake("tower", "starts") if re.search(r"#\d+ ", r["name"])]

    def turn(self):
        """10분 배치 한 차례 — 타이머가 부르는 그대로 프로그램 전체다 → 그 말."""
        return self.tower.run([vpc.PYTHON, vpc.CODE + "/batch.py"], env={"WATCHDOG_PLUGINS": "", "PYTHONPYCACHEPREFIX": vpc.HOME + "/.cache/pyc"}).stdout

    def talk(self):
        """w1 — 보내기, 첨부, 예약 보내기, 명령, 코드 우편, 멈춤, 끄기, 이어 띄우기, 다음 회차."""
        s, w1, told, pace = self.first["w1"], self.w["w1"], self.told, vpc.Pace()
        told["heard_sec"] = {"text": self.tell("w1", "안녕 하나")[1]}

        data = os.urandom(50_000)
        text, told["heard_sec"]["file"] = self.tell("w1", "이 파일을 봐라", ("본 것.bin", data))
        at = re.search(rf"{re.escape(vpc.HOME)}(/\.watchdog/files/\S+)", text["text"])
        assert at, text
        with open(w1.home + at[1], "rb") as f:              # 두 PC 의 홈 글자가 같다 — 관제소의 파일이 아니라 이 PC 의 것을 읽는다
            assert f.read() == data
        assert pace.within(max(told["heard_sec"].values()), HEARD_SEC), told["heard_sec"]

        # 예약은 5분 뒤부터라 일의 때를 당긴다. 보내는 것은 콘솔의 대기 일 고리다
        code, got = self.send(s["iid"], s["sid"], "예약한 글", when="sched", due=_later(6)[:16])
        assert code == 200 and got["state"] == "sched", (code, got)
        assert not self.heard("w1", "예약한 글") and self.tower.py(DUE, s["iid"]) == "1"
        vpc.wait(lambda: self.heard("w1", "예약한 글"), 40, "예약한 글이 w1 의 소켓에 닿는 것")

        self.tell("w1", f">>sh timeout 1 bash -c ': < /dev/tcp/198.51.100.7/{self.port}'")
        self.tell("w1", f'>>sh {vpc.HOME}/{TOP}/code/bin/issue-log {s["iid"]} "작업자가 적었다"')
        ran = vpc.wait(lambda: (r := self.fake("w1", "ran")) and len(r) == 2 and r, 40, "세션의 명령 둘")
        assert ran[0]["rc"] and ran[1]["rc"] == 0, ran
        assert "작업자가 적었다" in " ".join(self.rows(s["iid"])["logs"])

        code, got = self.post("/code-inbox/send", payload=json.dumps({"items": [{"path": "a.py", "start": 1, "end": 1}], "note": "우편으로 온 말", "target": {
            "mode": "session", "sid": s["sid"], "bg": s["bg"], "issue": str(s["iid"])}}))
        assert code == 200, (code, got)
        vpc.wait(lambda: "우편으로 온 말" in self.record("w1"), 20, "우편이 세션의 맥락에 붙는 것")

        self.tell("w1", ">>loop a")
        code, got = self.post(f"/issues/{s['iid']}/sessionchat/stop", sid=s["sid"])       # 거울에는 아직 쉬는 세션이다
        assert code == 200 and json.loads(got).get("ok"), (code, got)
        vpc.wait(lambda: any("pressed Stop" in r["why"] for r in self.fake("w1", "denied")), 10, "멈춤이 도구를 막는 것")
        assert self.still("w1", "a")
        self.tell("w1", "다시 해라")                          # 새 글이 멈춤을 푼다
        self.tell("w1", ">>sh echo 풀렸다")
        vpc.wait(lambda: "풀렸다" in self.fake("w1", "ran")[-1]["out"], 10, "멈춤이 풀려 도구가 도는 것")

        self.turn_off(s)
        vpc.wait(lambda: not self.alive("w1", s), 20, "끄기")
        row = f'data-key="{s["bg"]}" data-grp="'
        vpc.wait(lambda: row + "ended" in self.get("/sessions/list")[1], 15, "목록에서 끝난 세션인 것")
        t, pace = time.monotonic(), vpc.Pace()
        code, got = self.send(s["iid"], s["sid"], "이어서 해라")
        assert code == 200, (code, got)
        woke = vpc.wait(lambda: self.fake("w1", "starts", how="resume"), 30, "이어 띄우기")
        assert [r["sid"] for r in woke] == [s["sid"]] and "이어서 해라" in woke[0]["text"]

        vpc.wait(lambda: (page := self.get("/sessions/list")[1]).count(row) == 1 and row + "ended" not in page, 20, "목록에서 다시 도는 것")
        told["woke_sec"] = round(time.monotonic() - t, 1)
        assert pace.within(told["woke_sec"], SEEN_SEC), told["woke_sec"]

        self.turn_off(s)
        vpc.wait(lambda: not self.alive("w1", s), 20, "두 번째 끄기")
        code, page = vpc.wait(lambda: (got := self.launch(s["iid"]))[0] == 302 and got, 20, "다음 회차")       # PC 를 안 골랐다
        vpc.wait(lambda: len(self.fake("w1", "starts")) == 3, 10, "다음 회차가 같은 PC 에 뜨는 것")
        assert [r["pc"] for r in self.rows(s["iid"])["sessions"]] == ["w1", "w1"]
        assert len(self.starts(s["iid"])) == 2 and len(self.heard("w1", "예약한 글")) == 1

    def book(self, iid):
        """그 이슈의 다음 회차를 지금으로 예약한다."""
        code, said = json.loads(self.tower.py("import json, resvact, tracker\nprint(json.dumps(resvact.put(tracker.connect(), int(sys.argv[1]), "
                                              "sys.argv[2][:10], '', hm=sys.argv[2][11:16])))", iid, _later(0)))
        assert code == 200, said

    def booked(self, iid):
        return self.tower.py("import tracker\nprint(tracker.get(tracker.connect_ro(), int(sys.argv[1]))['resv_at'])", iid)

    def turn_off(self, s):
        """세션 목록의 「끄기」. 막 뜬 세션은 관제소가 안 뒤에 누른다 — 화면에도 그때 단추가 선다."""
        vpc.wait(lambda: s["bg"] in self.tower.py("import sessguard\nprint([r['bg'] for r in sessguard.registry_rows()])"), 20, "관제소가 그 세션을 아는 것")
        t, pace = time.monotonic(), vpc.Pace()
        code, page = self.post("/sessions/stop", bg_id=s["bg"])
        while code == 409 and "닿지 않는다" in _plain(page) and pace.squeezed() and pace.within(time.monotonic() - t, 10):
            time.sleep(1)                   # `tell` 과 같다 — 거절한 끄기는 아무것도 안 껐다
            code, page = self.post("/sessions/stop", bg_id=s["bg"])
        assert code in (200, 302) and "못" not in _plain(page), (code, _plain(page))

    def record(self, n):
        return "".join(self.w[n].read(os.path.relpath(os.path.join(d, f), self.w[n].home)) for d, _, fs in os.walk(
            self.w[n].path(".claude/projects")) for f in fs)

    def alive(self, n, s):
        return any(json.loads(self.w[n].read(f".claude/sessions/{f}") or "{}").get("sessionId") == s["sid"]
                   for f in os.listdir(self.w[n].path(".claude/sessions")) if f.endswith(".json"))

    def doubt(self):
        """w2 — 시킨 뒤 답을 못 들은 띄우기와 글. 망이 말없이 죽는 것과 답만 잃는 것. 한 번만 했고, 물어서 끝낸다."""
        wire, s = self.lab.wires["w2"], self.first["w2"]
        for name, text in (("silent", "말없이 끊긴 글"), ("lost", "답만 잃은 글")):
            iid, got = self.issue[name], {}
            ts = [threading.Thread(target=lambda: got.update(launch=self.launch(iid, pc="w2")), daemon=True),
                  threading.Thread(target=lambda text=text: got.update(send=self.send(s["iid"], s["sid"], text)), daemon=True)]
            t = time.monotonic()
            if self.w["w2"].exists("fake/at-gate"):
                os.unlink(self.w["w2"].path("fake/at-gate"))
            self.w["w2"].write("fake/gate", "")
            ts[0].start()                                   # 띄우기 앞의 기준 브랜치 맞추기는 w2 의 답이 있어야 지나간다
            vpc.wait(lambda: self.w["w2"].exists("fake/at-gate"), 20, f"{name}: 띄우라는 말이 w2 에 닿는 것")
            wire.back.clear()                               # w2 는 듣는데 w2 의 말은 못 온다
            os.unlink(self.w["w2"].path("fake/gate"))
            ts[1].start()
            vpc.wait(lambda: self.starts(iid) and [r for r in self.fake("w2", "heard") if text in r["text"]], 20, f"{name}: 시킨 것이 w2 에서 되는 것")
            assert not got, got
            if name == "silent":
                wire.silence()
            else:
                wire.cut()
                wire.restore()
            for x in ts:
                x.join(60)
            self.told.setdefault("doubt_sec", {})[name] = round(time.monotonic() - t, 1)
            self.told.setdefault("doubt", {})[name] = {k: v[0] for k, v in got.items()}
            assert got["launch"][0] != 302 and got["send"][0] != 200, got
            was = self.rows(iid)
            assert was["sessions"] == [] and {"launch", "chat"} <= set(was["unsure"]), was
            code, page = self.launch(iid, pc="w2")          # 모르는 동안 또 눌러도 안 뜬다
            assert code == 409 and "w2" in page, (code, page)
            wire.restore()
            self.link["w2"].until(self.linked)
            self.coded("w2", self.code)
            settled = self.lab.together({x: (lambda: self.tower.py(SETTLE)) for x in "ab"})        # 점검 둘이 겹쳐도
            assert not any(settled.values()), settled
            now = self.rows(iid)
            assert not now["unsure"] and [(r["pc"], r["bg_id"]) for r in now["sessions"]] == [("w2", self.starts(iid)[0]["sid"][:8])], now
            assert self.launch(iid, pc="w2")[0] == 409      # 세션이 하나 살아 있다
            assert len(self.starts(iid)) == 1 and len([r for r in self.fake("w2", "heard") if text in r["text"]]) == 1

        # 같은 번호의 부탁이 겹쳐 와도 한 번이다 — 작업자의 장부가 막는다
        twice = ("import errand, peersock, sessguard\nsock = next(r['sock'] for r in sessguard.registry_rows() if r['bg'] == sys.argv[1])\n"
                 "try: errand.call('w2', 'chat', {'sock': peersock.split(sock)[1], 'text': '한 번호의 글'}, id='c' * 32)\n"
                 "except (errand.Refused, errand.Unsure) as e: print(type(e).__name__, e)")
        same = self.lab.together({x: (lambda: self.tower.py(twice, s["bg"])) for x in "abc"})
        assert not any(same.values()) and len(self.heard("w2", "한 번호의 글")) == 1, (same, self.heard("w2", "한 번호의 글"))

    def permit(self):
        """w3 — 끊긴 채 허가가 묵으면 배경 세션과 그 하위 에이전트의 도구가 서고, 터미널 세션은 돈다. 끊긴 동안 배치가 온 차례를 돌아도 w3 의 이슈는
        어디에도 새로 안 뜬다. 이어지면 하던 그대로 가고, 기다리는 동안 누른 멈춤은 그때 듣는다."""
        w3, s, wire = self.w["w3"], self.first["w3"], self.lab.wires["w3"]
        did, held = self.ask(s["iid"], "어느 쪽으로 하나"), self.issue["held"]
        ended = self.born("held", "w3")                     # 회차가 w3 에서 끝났고 다음 회차의 때가 된 이슈
        self.turn_off(ended)
        vpc.wait(lambda: not self.alive("w3", ended), 20, "w3 의 회차가 끝나는 것")
        w3.spawn([f"{vpc.HOME}/.local/bin/claude", "--term", "--name", "터미널", ">>loop term"], "term")
        self.tell("w3", ">>both main")
        for x in ("main", "main.sub", "term"):
            self.beating("w3", x)
        calls = self.w["w3"].read("claude-calls")
        t = time.monotonic()
        wire.silence()
        vpc.wait(lambda: self.link["w3"].row()["state"] != self.linked, 40, "다리가 끊긴 것을 아는 것")
        self.told["cut_seen_sec"] = round(time.monotonic() - t, 1)
        self.beating("w3", "main")                          # 허가가 살아 있는 9분은 그대로 일한다
        at = ".watchdog/run/work-permit"
        boot, up = w3.read(at).split()[:2]
        w3.write(at, f"{boot} {int(up) - PERMIT_SEC}\n")
        t = time.monotonic()
        vpc.wait(lambda: self.still("w3", "main", "main.sub"), 10, "두 도구가 서는 것")
        self.told["held_sec"] = round(time.monotonic() - t, 1)
        self.beating("w3", "term")

        # 끊긴 동안 누른 것은 모두 까닭과 함께 거절되고, 답한 결정은 맡겨진다
        iid, sid = s["iid"], s["sid"]
        got = {op: self.post(f"/issues/{iid}/sessionchat/{op}", sid=sid, **more) for op, more in {
            "stop": {}, "stop/cancel": {}, "kill": {}, "model": {"how": "swap", "model": "opus", "effort": "high"}}.items()}
        got["send"] = (x := self.send(iid, sid, "끊긴 동안의 글"))[0], json.dumps(x[1], ensure_ascii=False)
        got |= {"list stop": self.post("/sessions/stop", bg_id=s["bg"]), "issue kill": self.post(f"/issues/{iid}/session/kill", bg_id=s["bg"]),
                "launch": self.launch(iid), "other launch": self.launch(self.issue["window"], pc="w3")}
        assert {k: c for k, (c, _) in got.items()} == dict.fromkeys(got, 409), {k: (c, x[-200:]) for k, (c, x) in got.items() if c != 409}
        assert not [k for k, (_, x) in got.items() if "w3" not in x], got
        self.answer(did, "왼쪽으로 하라")
        assert "wait:pc" in self.rows(iid)["tags"]
        self.book(held)
        self.told["cut_turns"] = [self.turn()[-1500:] for _ in range(2)]
        assert "wait:pc" in self.rows(iid)["tags"] and self.booked(held), self.told["cut_turns"]
        assert self.at_home() == [] and len(self.starts(held)) == len(self.starts(iid)) == 1, self.told["cut_turns"]
        assert w3.read("claude-calls") == calls

        # 돌아오는 순간과 배치가 겹친다
        over, bad = threading.Event(), []

        def batch():
            while not over.is_set():
                try:
                    self.tower.py(RESUME)
                except AssertionError as e:
                    bad.append(str(e))
        ts = [threading.Thread(target=batch, daemon=True) for _ in range(3)]
        try:
            for x in ts:
                x.start()
            t = time.monotonic()
            wire.restore()
            for x in ("main", "main.sub"):
                self.beating("w3", x)
            self.told["resumed_sec"] = round(time.monotonic() - t, 1)
            vpc.wait(lambda: self.heard("w3", "왼쪽으로 하라"), 60, "답한 결정이 전해지는 것")
            vpc.wait(lambda: "wait:pc" not in self.rows(iid)["tags"], 30, "맡긴 표식이 떨어지는 것")
        finally:
            over.set()
        for x in ts:
            x.join(60)
        self.told["answer_sec"] = round(time.monotonic() - t, 1)
        self.tower.py(RESUME)
        assert not bad, bad
        assert len(self.heard("w3", "왼쪽으로 하라")) == 1 and not self.heard("w3", "끊긴 동안의 글")
        assert self.alive("w3", s) and len(self.starts(iid)) == 1
        vpc.wait(lambda: self.turn() is not None and not self.booked(held), 60, "이어진 뒤 배치가 예약을 깨우는 것")
        self.turn()
        assert len(self.starts(held)) == len(self.starts(held, "w3")) == 2
        self.stop_waiting(s, wire)
        w3.write("fake/end.main", "")

    def stop_waiting(self, s, wire):
        """w3 의 말만 못 오게 해(허가의 물음도 못 온다) 도구가 묵은 허가를 기다리게 하고 멈춤을 누른다. 시킨 것은 닿으니 표식이 거기 선다. 기다리던
        도구는 길이 돌아온 뒤에 그 멈춤을 듣는다."""
        w3, got, at = self.w["w3"], [], ".watchdog/run/work-permit"
        mark, waits = f".watchdog/session-ctl/{s['sid']}/stop", lambda: [a for a in w3.running().values() if any(x.endswith("/work-permit.py") for x in a)]
        said = lambda: [r for r in self.fake("w3", "denied") if "pressed Stop" in r["why"]]          # noqa: E731
        assert not said() and not w3.exists(mark)
        wire.back.clear()
        boot, up = w3.read(at).split()[:2]

        def held():
            w3.write(at, f"{boot} {int(up) - PERMIT_SEC}\n")        # 막기 직전에 떠난 답이 새로 적을 수 있다
            return len(waits()) >= 2
        vpc.wait(held, 5, "두 도구가 허가를 기다리는 것")
        press = threading.Thread(target=lambda: got.append(self.post(f"/issues/{s['iid']}/sessionchat/stop", sid=s["sid"])), daemon=True)
        press.start()
        vpc.wait(lambda: w3.exists(mark), 5, "멈춤 표식이 w3 에 서는 것")
        assert self.still("w3", "main", "main.sub") and waits() and not said()
        was = [self.beats("w3", x) for x in ("main", "main.sub")]
        wire.restore()
        vpc.wait(said, 10, "기다리던 도구가 멈춤을 듣는 것")
        press.join(30)
        assert got and got[0][0] == 200 and json.loads(got[0][1]).get("ok"), got
        assert self.still("w3", "main", "main.sub") and [self.beats("w3", x) for x in ("main", "main.sub")] == was       # 기다리던 그 도구도 안 돌았다
        self.tell("w3", "다시 해라", s=s)
        vpc.wait(lambda: not w3.exists(mark), 10, "새 글이 멈춤을 푸는 것")

    def heard(self, n, text):
        return [r for r in self.fake(n, "heard") if text in r["text"]]

    def ask(self, iid, title):
        return int(self.tower.py("import tracker\nprint(tracker.add_decision(tracker.connect(), int(sys.argv[1]), title=sys.argv[2], body='고른다', "
                                 "options=['왼쪽', '오른쪽']))", iid, title))

    def answer(self, did, text):
        code, page = self.post(f"/decisions/{did}/answer", text=text)
        assert code in (200, 302), (code, page[-500:])

    def big(self):
        """w4 — 100MB 첨부가 올라가는 동안에도 맥박과 허가가 흐르고, 다른 세션에 보낸 글이 2초 안에 닿는다."""
        w4, s, idle = self.w["w4"], self.first["w4"], self.born("idle", "w4")
        self.first["idle"], data, got = idle, os.urandom(1 << 20) * (BIG >> 20), []
        up = threading.Thread(target=lambda: got.append(self.send(s["iid"], s["sid"], "큰 파일이다", ("큰 것.bin", data))), daemon=True)
        t, small, ages, n = time.monotonic(), [], [], 0
        up.start()
        vpc.wait(lambda: self.parts(w4), 60, "작업자가 조각을 받기 시작하는 것")
        begun, pace = time.monotonic(), vpc.Pace()
        while self.parts(w4):
            n += 1
            small.append(self.tell("w4", f"작은 글 {n}", s=idle)[1])
            with open("/proc/uptime", encoding="utf-8") as f:
                ages.append(int(float(f.read().split()[0])) - int(w4.read(".watchdog/run/work-permit").split()[1]))
            assert self.link["w4"].row()["state"] == self.linked or pace.squeezed()
            time.sleep(0.1)
        self.told["big"] = {"put_sec": round(time.monotonic() - begun, 1), "small": len(small), "small_max": max(small, default=None), "permit_age": max(ages, default=None)}
        up.join(60)
        assert got and got[0][0] == 200, got
        text = vpc.wait(lambda: self.heard("w4", "큰 파일이다"), 20, "큰 첨부의 글")[0]["text"]
        self.told["big"]["all_sec"] = round(time.monotonic() - t, 1)
        path = w4.home + re.search(rf"{re.escape(vpc.HOME)}(/\.watchdog/files/\S+)", text)[1]
        with open(path, "rb") as f:
            assert hashlib.file_digest(f, "sha256").digest() == hashlib.sha256(data).digest()
        os.unlink(path)
        assert small and pace.within(max(small), HEARD_SEC) and pace.within(max(ages), 15), self.told["big"]

    @staticmethod
    def parts(pc):
        return [f for _, _, fs in os.walk(pc.path(".watchdog/files")) for f in fs if f.endswith(".part")]

    def sweep(self):
        """정리가 쉬는 세션은 끄고, 방금 글을 받아 일을 시작한 세션은 잡 상태가 아직 「끝남」이어도 안 끈다."""
        w4, s, idle = self.w["w4"], self.first["w4"], self.first["idle"]
        state = ("import json, dispatch, sessguard\nprint(json.dumps([[r['state'] for r in dispatch.agents() if r['id'] == sys.argv[1]], "
                 "[r['status'] for r in sessguard.registry_rows() if r['bg'] == sys.argv[1]]]))")
        for x in (s, idle):
            vpc.wait(lambda x=x: json.loads(self.tower.py(state, x["bg"])) == [["done"], ["idle"]], 20, "쉬는 세션")
        self.tower.py(SWEEP, _later(0))
        w4.write("fake/lag", "")
        self.tell("w4", ">>loop busy")
        vpc.wait(lambda: json.loads(self.tower.py(state, s["bg"])) == [["done"], ["busy"]], 20, "글을 받았는데 잡 상태는 아직 끝남인 때")
        self.told["sweep"] = json.loads(self.tower.py(SWEEP, _later(30)))
        assert idle["bg"] in self.told["sweep"][1] and not self.alive("w4", idle) and self.alive("w4", s), (s["bg"], self.told["sweep"])
        self.beating("w4", "busy")
        os.unlink(w4.path("fake/lag"))
        w4.write("fake/end.busy", "")

    def deploy(self):
        """배포 — 사본이 바뀌고 다리가 다시 뜬다. 닿는 셋은 바로, 끊긴 하나는 이어진 뒤 새 코드가 된다. 코드를 맞추는 사이에 누른 것은 까닭과 함께
        거절되고, 답한 결정은 맡겨졌다가 산 세션(w2)에는 글로, 끝난 회차(w1)에는 다음 회차로 한 번 간다. 그 사이 때가 된 예약(w2)도 같다. 돌던 세션은
        그대로 돈다."""
        run, first, late, timed = {"w2": self.first["w2"], "w3": self.first["w3"]}, self.issue["w1"], self.issue["window"], self.issue["lost"]
        slow = self.w["w1"], self.w["w2"]
        for n, s in run.items():
            self.tell(n, ">>loop deploy")
            self.beating(n, "deploy")
        self.turn_off({"bg": (last := self.fake("w1", "starts")[-1]["sid"])[:8]})
        vpc.wait(lambda: not self.alive("w1", {"sid": last}), 20, "w1 의 회차가 끝나는 것")
        self.turn_off({"bg": (gone := self.starts(timed)[0]["sid"])[:8]})
        vpc.wait(lambda: not self.alive("w2", {"sid": gone}), 20, "예약을 걸 이슈의 회차가 끝나는 것")
        self.book(timed)
        self.tower.py("import tracker\ntracker.add_issue_tag(tracker.connect(), int(sys.argv[1]), tracker.WAIT_DECISION_TAG)", first)
        rounds, dids = len(self.starts(first)), [self.ask(x, "배포 가운데의 물음") for x in (first, self.issue["w2"])]
        self.tower.py("import tarfile\ntarfile.open(os.path.expanduser(sys.argv[1])).extractall(os.path.expanduser('~/dep'), filter='data')",
                      f"~/.watchdog/run/pc-code/{self.code}.tgz")
        self.tower.write("dep/code/CLAUDE.md", "둘째\n")
        ver = json.loads(self.tower.read(at := "dep/code/claude-plugin/.claude-plugin/plugin.json"))
        self.tower.write(at, json.dumps({**ver, "version": ver["version"] + "9"}))
        self.lab.wires["w4"].cut()
        locks = [open(pc.path(TOP + "/locks/code"), "a") for pc in slow]
        for f in locks:
            fcntl.flock(f, fcntl.LOCK_EX)                   # 새 코드를 못 놓게 붙든다 — 코드를 맞추는 사이가 놓을 때까지 간다
        two = self.prepare(vpc.HOME + "/dep/code")
        assert two != self.code
        for n in WORKERS:
            self.link[n].signal(signal.SIGTERM)
        for n in WORKERS:
            self.link[n].wait()
            self.link[n] = self.lab.bridge(self.tower, n, feed=True, errand=True)
        t = time.monotonic()
        vpc.wait(lambda: all((r := self.link[n].row()).get("state") == self.linked and r["code"]["now"] == "put" for n in ("w1", "w2")), 60,
                 "w1 과 w2 가 코드를 맞추는 중인 것")
        self.told["window"] = self.link["w1"].row().get("errand")
        code, page = self.launch(late, pc="w1")
        assert code == 409 and "w1" in page and not self.starts(late), (code, page)
        code, got = self.send(run["w2"]["iid"], run["w2"]["sid"], "배포 가운데의 글")
        assert code == 409 and "w2" in json.dumps(got, ensure_ascii=False), (code, got)
        for did in dids:
            self.answer(did, "그대로 가라")
        self.told["wake"] = self.tower.py(WAKE)
        self.tower.py(RESUME)
        held = first, self.issue["w2"]
        now = [self.rows(x) for x in held]
        assert all("wait:pc" in x["tags"] for x in now), [(x["tags"], x["logs"][-4:]) for x in now]
        assert self.booked(timed), (self.told["wake"], self.rows(timed))       # 때가 된 예약은 맡기지 않고 그대로 남아 다음 차례가 깨운다
        assert len(self.starts(first)) == rounds and not self.heard("w2", "그대로 가라") and len(self.starts(timed)) == 1
        for f in locks:
            f.close()
        for n in ("w1", "w2", "w3"):
            self.coded(n, two)
        self.told["deploy_sec"] = round(time.monotonic() - t, 1)
        turns = []

        def batch():                    # 겹친 배치 둘씩. 폴더를 아직 못 들은 차례면 맡긴 채 다음 차례가 잇는다
            both = self.lab.together({x: (lambda x=x: turns.append(self.tower.py(WAKE if x > "b" else RESUME))) for x in "abcd"})
            assert not any(both.values()), both
            return not [x for x in held if "wait:pc" in self.rows(x)["tags"]] and not self.booked(timed)
        vpc.wait(batch, 60, "맡긴 답과 회차를 잇는 것")
        self.told["turns"] = turns
        assert len(self.heard("w2", "그대로 가라")) == 1 and not self.heard("w2", "배포 가운데의 글")
        assert len(self.starts(first)) == rounds + 1 and self.rows(first)["sessions"][-1]["pc"] == "w1", turns
        self.tower.py(WAKE)                                 # 예약도 끝난 것이라 다음 차례가 또 안 띄운다
        self.tower.py(RESUME)
        assert len(self.starts(timed)) == len(self.starts(timed, "w2")) == 2 and self.rows(timed)["sessions"][-1]["pc"] == "w2", turns
        assert self.launch(late, pc="w1")[0] == 302
        vpc.wait(lambda: self.starts(late), 10, "다시 누른 띄우기")
        assert os.readlink(self.w["w4"].path(TOP + "/code")) == "code-" + self.code
        self.lab.wires["w4"].restore()
        self.coded("w4", two)
        for n in WORKERS:
            assert os.readlink(self.w[n].path(TOP + "/code")) == "code-" + two
        for n, s in run.items():
            self.beating(n, "deploy")
            assert [r["pid"] for r in self.fake(n, "starts", sid=s["sid"])] == [s["pid"]]
            self.w[n].write("fake/end.deploy", "")
        assert len(self.starts(late)) == 1


SCENES = (("equip",), ("launched",), ("talk", "doubt", "permit", "big"), ("deploy",), ("sweep",))


def _play():
    if why := vpc.missing():
        return {"skip": why}
    got, told, tails = {}, {}, ""
    with vpc.Lab(sweep=True) as lab:
        box, t0 = [], time.monotonic()
        for names in (("setup",), *SCENES):
            got.update(lab.together({n: (lambda: box.append(Stage(lab))) if n == "setup" else getattr(box[0], n) for n in names}))
            told["+".join(names)] = round(time.monotonic() - t0, 1)
            if home := box and box[0].at_home():
                got[names[0]] += f"관제소 PC 에 이슈의 세션이 떴다 — {home}"
            if any(got[n] for n in names):
                tails = lab.tails()
                break
        told = {**(box[0].told if box else {}), "marks": told, "load": os.getloadavg()[0]}
        for n in WORKERS:
            tails += f"\n── {n}/fake/err\n" + vpc.tail(os.path.join(lab.dir, n, "home/fake/err")) if any(got.values()) else ""
    print("띄우기와 말 걸기:", json.dumps(told, ensure_ascii=False))
    if out := os.environ.get("VPC_LAUNCH_OUT"):
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"bad": got, "told": told}, f, ensure_ascii=False)
    return {"bad": got, "tails": tails, "told": told}


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    got = vpc.once(tmp_path_factory, "launch", _play)
    if "skip" in got:
        pytest.skip(f"가상 PC 를 못 세운다 — {got['skip']}")

    def check(*names):
        bad = [f"[{n}]\n{got['bad'][n]}" for n in ("setup", *names) if got["bad"].get(n)]
        if bad:
            pytest.fail("\n".join(bad) + "\n" + json.dumps(got["told"], ensure_ascii=False) + "\n" + got["tails"], pytrace=False)
        assert all(n in got["bad"] for n in names), "앞 장면이 져서 안 돌았다"
    return check


def test_four_workers_get_the_same_code(play):
    play("equip")


def test_a_session_starts_once_on_the_chosen_pc_and_is_seen_within_five_seconds(play):
    play("launched")


def test_every_act_reaches_the_session_on_the_other_pc(play):
    play("talk")


def test_what_was_asked_before_the_cut_is_done_once_and_settled(play):
    play("doubt")


def test_a_stale_permit_holds_tools_and_the_answer_goes_once_after_the_return(play):
    play("permit")


def test_a_big_file_does_not_hold_up_others(play):
    play("big")


def test_a_deploy_replaces_the_code_and_leaves_running_sessions_alone(play):
    play("deploy")


def test_cleanup_stops_the_idle_and_spares_the_one_that_just_got_a_message(play):
    play("sweep")
