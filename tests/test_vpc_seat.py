"""관제소를 다른 PC 로 옮기고 되가져오는 것을 가상 PC 에서 운영의 명령 그대로 본다(이슈 #20676 판 8 할 일 10). 틀은 `tests/vpc/`, 몸통은 `vpc/seats.py` 다.

    move      세션이 도는 채로 w1 로 옮기고, 거기서 이슈와 머지를 하고, 되가져온다. 늘 도는 것은 이것뿐이다
    after     옮긴 자리에 떠 둔 변경이 있고, 미리보기 파일이 열리고, 거기서 `bin/deploy-console` 이 돈다
    fails     보내기, 내리기, 앉기, 잇기에서 한 번씩 진다. 그때마다 옛 자리로 돌아오고 잃은 쓰기가 없다
    killed    앉히는 도중에 명령을 죽인다. `--undo` 가 되돌린다
    copy      관제소 PC 의 전원을 뽑고 사본으로 켠다. 옛 PC 가 돌아온다
    hubonly   옮긴 자리는 관제소만 돈다. 저장소 없는 이슈, 거기서 돌던 이슈의 다음 회차, 「여기서 묻기」가 세션 PC 로 간다
    lost      옛 DB 에 쓰는 프로그램이 도는 채로 옮긴다. 새 콘솔이 받은 것을 두고 되돌아온다
    gone      마지막 걸음에서 새 PC 의 전원이 나간다. `--undo --lost`
    reboot    옮긴 뒤 앞문을 가진 PC 를 껐다 켠다
    address   옮긴 뒤 직접 주소를 새 관제소로 가져오고 앞의 PC 를 끈다. 설정의 「구성」 줄이 그때그때 누가 받는지 말한다(이슈 #20913)
    apart     명령의 원본이 배포 사본과 다른 폴더인 관제소. 새 PC 에 원본이 없으면 안 옮기고, 도중에 사라지면 무엇을 기다리는지 말한다(#20911)
    bind      콘솔이 듣는 자리를 바꾸고 콘솔만 다시 켠다(이슈 #20912). 배포는 없다. 옮긴 바로 뒤에도 한다

**평소에는 `move` 하나만 돈다.** 가상 PC 는 기계에 한 벌만 선다. 옮기는 명령(`console_move`·`seat`·`front`·`fromcopy`)을 고쳤으면 게이트가 안 도는 때에
`WATCHDOG_VPC_LONG=1` 로 모두 돌린다. 장면을 고르려면 `VPC_SEAT_ONLY="move fails"` 나
시험의 이름을 다 적는다. 장면마다 한 벌을 새로 세운다.

여기서 못 보는 것: 진짜 systemd(타이머가 때맞춰 도는 것, linger), 진짜 `claude`, WireGuard 와 폰."""
import json
import os
import re
import sqlite3
import time

import pytest

import vpc
from test_vpc_repos import PROJ
from vpc import seats

SCENES = ("move", "after", "fails", "killed", "lost", "gone", "reboot", "address", "hubonly", "apart", "copy", "bind")
ONLY = tuple(os.environ.get("VPC_SEAT_ONLY", "").split()) or (SCENES if os.environ.get("WATCHDOG_VPC_LONG") == "1" else ("move",))
SECRETS = (".watchdog/token", ".watchdog/tls", ".ssh/id_watchdog_pc")
KEPT = ("issue", "issue_decision", "issue_file", "issue_report", "issue_log", "setting")

BOOT_SEC = 5.5                              # 묻는 시한 5초에 스레드를 거두는 틈

LIVE_SETTINGS = ("relay.reach", "stagelog.cursor.")     # 콘솔이 돌며 스스로 고쳐 적는 것(머리 글자) — 단계 기록의 커서는 머지 2분 뒤(`stagelog.LAG_S`) 나아간다


class Scenes(seats.Seats):

    # 손

    def begin(self, name, n, **more):
        """이슈를 하나 만들어(벌써 있으면 그것을) 그 PC 에 띄우고 도구를 계속 부르게 한다."""
        if name not in self.issue:
            self.new(name, **more)
        s = self.start(name, n)
        self.tell(n, f">>loop {name}", s=s)
        self.beating(n, name)
        return s

    def fill(self, s):
        """옮긴 뒤에 따라왔나 볼 것들. 첨부는 대화로 보내고 로그는 명령으로 쓴다."""
        t, iid = self.tower, str(s["iid"])
        n = next(n for n in self.box if self.alive(n, s))
        self.tell(n, "붙인 파일을 본다", ("note.txt", "첨부한 글".encode()), s=s)
        t.run([vpc.PYTHON, vpc.CODE + "/bin/issue-log", iid, "옮기기 전의 로그"], env=self.PATH)
        t.py("import tracker\ntracker.add_decision(tracker.connect(), int(sys.argv[1]), title='고른다', body='고른다', options=['왼쪽', '오른쪽'])", iid)
        t.py("import defaults, os, tracker, wdhome\nc = tracker.connect()\nr = tracker.add_report(c, int(sys.argv[1]), '옮기기 전 리포트', 20)\nr = r if isinstance(r, int) else r['id']\n"
             "p = wdhome.path('reports', sys.argv[1], f'{r}.html')\nos.makedirs(os.path.dirname(p), exist_ok=True)\nopen(p, 'w').write('<p>리포트</p>')\n"
             "defaults.put(c, 'launch.pc_order', 'rank')\nc.commit()", iid)

    def branch(self, name, repo, n, file, text):
        """사람이 `n` 의 저장소에서 새 이슈의 브랜치에 커밋 하나를 만들고 머지를 부탁한다 → `{iid, branch, tip}`."""
        iid = self.new(name, tags="repo:" + repo)
        b, top = f"i{iid}-{name}", f"{vpc.HOME}/git/{repo}"
        tip = self.box[n].run(f"cd {top} && git fetch -q && git worktree add -q -b {b} .claude/worktrees/{b} origin/main && cd .claude/worktrees/{b} && echo '{text}' > {file} "
                              f"&& git add {file} && git commit -q -m '{text}' && git rev-parse HEAD").stdout.split()[-1]
        self.box["tower"].run(f"cd {top} && echo 1 > at-{name}.txt && git add at-{name}.txt && git commit -q -m '집의 {name}'")       # 기준 브랜치를 담은 브랜치는 게이트를 건너뛴다
        self.box[n].run([vpc.PYTHON, vpc.CODE + "/bin/merge-request", str(iid), b, "--green", "바꾼 곳의 시험 통과"], env={**self.PATH, "PWD": top}, timeout=120)
        return {"iid": iid, "branch": b, "tip": tip, "text": text, "repo": repo}

    def landed_once(self, job):
        def log():
            return self.git_pc.run(["git", "-C", f"{vpc.HOME}/bare/{job['repo']}.git", "log", "--format=%H %s", "main"]).stdout.splitlines()
        vpc.wait(lambda: any(x.startswith(job["tip"]) for x in log()), 60, f"{job['branch']} 가 원격에 오르는 것")
        got = log()
        assert [x.split()[0] for x in got].count(job["tip"]) == 1 and sum(job["text"] in x for x in got) in (1, 2), got        # 둘째는 머지 커밋의 제목이다

    def code_repo(self, n, change="true"):
        """관제소 코드의 저장소를 그 PC 에 둔다. `change` 는 커밋 앞에 치는 셸 한 줄이다(파일은 붙여 둔 것이라 새로 써서 바꾼다)."""
        vpc.subprocess.run(["cp", "-al", "--", self.lab.dir + "/wd", self.box[n].path("git/wd")], check=True)
        self.sha = self.box[n].run(f"cd git/wd && {change} && git init -q && git add -A . && git commit -q -m 코드 && git update-ref refs/remotes/origin/main HEAD && git rev-parse HEAD", timeout=180).stdout.split()[-1]

    def moving(self, n, *words):
        """옮기는 명령을 뒤에서 친다."""
        p = self.box[n].spawn([vpc.PYTHON, vpc.CODE + "/bin/console-move", *words], "move", env=self.PATH)
        return p

    def says(self, p, text, sec=120):
        try:
            vpc.wait(lambda: text in p.text() or p.poll() is not None, sec, f"옮기는 명령이 「{text}」")
            assert text in p.text(), "먼저 끝났다"
        except AssertionError as e:
            raise AssertionError(f"{e}\n{p.text()[-3000:]}") from None

    def ended(self, p, sec=900):
        rc = p.wait(sec)
        self.said += "\n" + p.text()
        return rc, p.text()

    def moved_ok(self, old, new):
        """옛 자리와 새 자리의 꼴."""
        self.now_at(new)
        self.told.setdefault("moves", []).append({"to": new, "took": self.ledger(old).get("took"), "steps": self.spans(old)})
        names = [n for n in self.unit_files(old) if n.endswith(".timer") or n == "console.service"]
        assert names and {self.ctl(old, "is-active", n, check=False) for n in names} == {"inactive"}, names
        assert self.ctl(new, "is-active", "console.service") == "active"
        vpc.wait(lambda: "pccode.py" in self.box[old].read(".watchdog/site.toml").split("\n")[0], 60, "옛 자리가 작업자의 사이트 설정을 받는 것")

    def spans(self, n):
        """걸음마다 걸린 초."""
        from datetime import datetime as d
        return {s["name"]: round((d.fromisoformat(s["done_at"]) - d.fromisoformat(s["at"])).total_seconds()) for s in self.ledger(n)["steps"] if s["done_at"]}

    def faces(self):
        """직접 주소의 화면, 옛 `http://` 링크, 8100 미리보기, 그 PC 들의 명령."""
        assert self.get("/issues")[0] == 200
        code, _ = self._ask("GET", "/issues", tls=False)
        assert code in (301, 302, 307, 308) and self.where == f"{seats.URL}/issues", (code, self.where)
        return self.preview()

    def preview(self, path="/"):
        c = self.conn(port=8100)
        try:
            c.request("GET", path, headers={"User-Agent": "HeadlessChrome vpc"})
            r = c.getresponse()
            return r.status, r.read(200).decode("utf-8", "replace")
        finally:
            c.close()

    # 장면

    def move(self):
        on_old, on_other = self.begin("old", "tower"), self.begin("other", seats.BASE)
        self.fill(on_old)
        self.box[seats.BASE].run(f"cd {PROJ} && git worktree add -q -b wip-x .claude/worktrees/wip-x")
        code, said = self.cmd("tower", "--check", "w1", "--as", "tower")
        chk = json.loads(self.tower.read(".watchdog/move/check-w1.json"))
        assert code == 0 and chk["ok"], (code, said[-3000:])
        said_ok = sum(i["level"] == "ok" for i in chk["items"])
        self.show("[합격선 1] tower 에서 console-move --check w1", f"갖춘 것 {said_ok}개, 모자란 것 없음, w1 은 지금의 {chk['speed']['all']}배 빠르기. 아무것도 안 옮겼다")
        self.told["check"] = {"speed": chk["speed"], "items": {i["key"]: i["level"] for i in chk["items"]}}
        assert self.owner("tower")["here"] and not self.box["w1"].exists(".watchdog/move/in")
        assert self.cmd("tower", "w1", "--as", "tower")[0] == 2 and not self.ledger("tower")
        secrets, before = self.digest("tower", *SECRETS), self.dump("tower", *KEPT)
        files = self.digest("tower", ".watchdog/files", ".watchdog/reports")
        assert files and len(secrets) == 4, (files, secrets)
        # 배포가 있는 저장소의 머지가 게이트를 도는 중에 옮기기를 친다
        self.hold("tower")
        job = self.branch("ship1", "ship", "tower", "version.txt", "새 판 1")
        self.at("tower")
        door = seats.Door(self)
        p = self.moving("tower", "w1", "--as", "tower", "--yes", "w1")
        self.says(p, "끝나기를 기다린다")
        time.sleep(3)
        assert p.poll() is None and self.get("/issues")[0] == 200, p.text()[-2000:]
        self.go("tower")
        code, said = self.ended(p)
        shut = door.stop()
        assert code == 0, (said[-4000:], self.logs())
        self.moved_ok("tower", "w1")
        self.told["moves"][-1]["shut_sec"] = shut
        self.show("[합격선 2] 세션 둘이 돌고 머지가 게이트에 있을 때 console-move w1", f"머지와 배포를 기다린 뒤 옮겼다. 끄고 나서 {self.told['moves'][-1]['took']}초, 화면이 닫혀 있던 것 {shut}초")
        assert self.digest("w1", *SECRETS) == secrets and self.digest("w1", ".watchdog/files", ".watchdog/reports").items() >= files.items()
        self.same(before, self.dump("w1", *KEPT))
        self.lives(on_old, "tower", "old")
        self.lives(on_other, seats.BASE, "other")
        self.show("[합격선 2] 새 자리의 자료를 옛 자리와 견준다", f"비밀값 {len(secrets)}개와 첨부·리포트 {len(files)}개의 해시가 같고, 이슈·결정·로그·설정의 줄이 모두 있다")
        self.show("[합격선 2] tower 와 w2 의 세션에 새 화면에서 말을 건다", f"안 끊겼고 목록에 산 것으로 서고 말이 {self.told['heard_old']}초, {self.told['heard_other']}초에 닿았다")
        self.told["faces"] = self.faces()
        self.show("[합격선 3] 같은 직접 주소와 옛 http:// 링크, 8100 을 연다", f"화면 200, http 는 {seats.URL} 로 넘어간다, 8100 이 답한다({self.told['faces'][0]})")
        self.landed_once(job)
        assert len(self.tower_was("fake/deployed")) == 1, self.rows(job["iid"])["logs"]
        new = {n: self.box[n].read("console-app/shipped.txt").strip() for n in ("tower", "w1")}
        assert new["w1"] == "새 판 1", f"옮기기 앞에 끝난 배포가 새 자리의 코드에 없다: {new}"
        self.show("[합격선 2] 게이트에 있던 머지", "원격에 한 번 들어갔고, 그 배포가 새 자리의 코드에도 있다")
        self.here_work()
        self.home_again(on_old, on_other, before)

    def tower_was(self, rel):
        return self.box["tower"].read(rel).splitlines()

    def here_work(self):
        """옮긴 자리에서 이슈 하나, 명령, 머지 하나."""
        self.made = self.begin("made", seats.BASE)
        for n in ("w1", "tower", seats.BASE):               # 관제소, 앞문인 PC, 그 밖의 작업자
            self.box[n].run([vpc.PYTHON, vpc.CODE + "/bin/issue-log", str(self.made["iid"]), f"{n} 에서 친 로그"], env=self.PATH)
        logs = self.rows(self.made["iid"])["logs"]
        assert all(any(f"{n} 에서 친 로그" in x for x in logs) for n in ("w1", "tower", seats.BASE)), logs
        assert self.sql("SELECT home FROM repo WHERE key='proj'")[0]["home"] == "tower"
        self.show("[합격선 3] w1, tower, w2 에서 issue-log 를 친다", "로그 셋이 새 관제소에 섰다")
        self.job2 = self.branch("land2", "proj", "tower", "b.py", "옮긴 뒤의 머지")
        self.until(self.job2["branch"], "merged", 180)
        self.landed_once(self.job2)
        self.show("[합격선 2] 옮긴 자리에서 이슈를 w2 에 띄우고 tower 의 브랜치를 머지한다", "세션이 떴고 머지가 원격에 한 번 들어갔다. 저장소의 집은 tower 그대로다")

    def home_again(self, on_old, on_other, before):
        """되가져온다. 옮긴 동안 생긴 것이 따라온다."""
        self.checking(self.ready, 120, "옛 자리가 작업자로 갖춰지는 것")
        door = seats.Door(self)
        code, said = self.cmd("w1", "--back", "--as", "w1", "--yes", "tower")
        shut = door.stop()
        assert code == 0, (said[-4000:], self.logs())
        self.moved_ok("w1", "tower")
        self.told["moves"][-1]["shut_sec"] = shut
        self.same(before, self.dump("tower", *KEPT))
        assert any("w1 에서 친 로그" in x for x in self.rows(self.made["iid"])["logs"])
        assert self.mreq(self.job2["branch"])["state"] == "merged" and self.ctl("tower", "is-active", "watchdog-front.socket", check=False) == "inactive"
        self.lives(on_old, "tower", "old")
        self.lives(on_other, seats.BASE, "other")
        self.lives(self.made, seats.BASE, "made")
        self.told["faces_back"] = self.faces()
        self.told["calls"] = self.one_at_a_time()
        self.show("[합격선 5] w1 에서 console-move --back", f"{self.told['moves'][-1]['took']}초에 tower 로 돌아왔다(화면이 닫혀 있던 것 {shut}초). 옮긴 동안의 이슈·로그·머지가 따라왔고 세션 셋이 산다. "
                  f"한 이슈에서 세션이 겹쳐 돈 때가 없다(도구 {self.told['calls']}번)")

    # 옮긴 자리에서 하는 일

    def wips(self, n, pc):
        """`n` 의 `proj` 에 있는 `pc` 의 떠 둔 변경 → `{ref: 커밋}`."""
        return dict(x.split() for x in self.git(n, "for-each-ref", "--format=%(refname) %(objectname)", f"refs/wip/{pc}/").splitlines())

    def after(self):
        """옮긴 자리에 떠 둔 변경이 따라와 있고, 미리보기 파일이 열리고, 배포 명령이 돈다. 앞문만 남은 옛 자리를 거쳐서도 같다."""
        s = self.begin("keep", seats.BASE)                  # 떠 두는 것은 도는 세션의 것과 그 이슈의 워크트리다
        tree = f"i{s['iid']}-keep"
        self.box[seats.BASE].run(f"cd {PROJ} && git worktree add -q -b {tree} .claude/worktrees/{tree} && echo 'print(1)' > .claude/worktrees/{tree}/a.py")

        def snapped():
            self.check()
            return self.wips("tower", seats.BASE)
        was = vpc.wait(snapped, 240, "w2 의 커밋 안 한 변경이 tower 에 떠지는 것")
        assert not self.wips("w1", seats.BASE)
        p = self.moving("tower", "w1", "--as", "tower", "--yes", "w1")
        self.says(p, "[hold] 시작", 300)
        got = self.wips("w1", seats.BASE)                   # 아직 tower 가 관제소다 — w1 이 스스로 받아 온 것일 수 없다
        assert got == was, (got, was)
        code, said = self.ended(p)
        assert code == 0, (said[-3000:], self.logs())
        self.moved_ok("tower", "w1")
        assert self.git("w1", "show", f"{next(iter(was))}:a.py") == "print(1)"
        self.show("[합격선 2] w2 의 커밋 안 한 변경을 떠 둔 채 옮긴다", "떠 둔 것이 같은 커밋으로 w1 에 가 있고 고친 줄이 읽힌다")
        self.up(60)
        self.tower.py("import codecache\ncodecache.snapshot('proj', sys.argv[1])", sha := self.git("w1", "rev-parse", "origin/main"))
        code, page = self.preview(f"/p/proj/{sha}/hello.html")
        assert code == 200 and "미리보기 쪽" in page, (code, page)
        self.show("[합격선 3] 옮긴 뒤 옛 주소의 8100 에서 미리보기 파일 하나를 연다", "200 이고 저장소의 그 글이 보인다")
        w1 = self.box["w1"]
        self.code_repo("w1", "sed -i '$a # 새 판' console_move.py")
        old = w1.read("fake/units/console").strip()
        p = w1.run(["bash", vpc.HOME + "/git/wd/bin/deploy-console"], env=self.PATH, check=False, timeout=600)
        self.said += p.stdout
        assert p.returncode == 0, (p.returncode, p.stdout[-3500:], self.logs())
        assert w1.read("fake/units/console").strip() != old and json.loads(w1.read("console-app/DEPLOYED_FROM"))["sha"] == self.sha and w1.read("console-app/console_move.py").endswith("# 새 판\n")
        self.up(60)
        self.show("[합격선 3] w1 에서 bin/deploy-console 을 친다", "배포가 끝까지 갔다: 콘솔이 새 프로세스로 뜨고, 배포한 커밋이 적히고, 같은 직접 주소가 다시 열린다")
        # 잰 커밋까지만 놓는 배포(이슈 #20816) — 머지 워커가 main 의 끝이 아닌 커밋을 꺼내 같은 명령을 친다
        old, wd = w1.read("fake/units/console").strip(), vpc.HOME + "/git/wd"
        mid, tip = (w1.run(f"cd git/wd && sed -i '$a # {n}' console_move.py && git commit -q -a -m '{n}' && git rev-parse HEAD").stdout.split()[-1] for n in ("잰 것", "안 잰 것"))
        src = w1.py("import json, deployhold\ngot, why = deployhold.take(json.loads(sys.argv[1]), sys.argv[2])\nassert got, why\nprint(got['path'])",
                    json.dumps({"path": wd, "base": self.git_here(w1, "symbolic-ref", "--short", "HEAD")}), mid).splitlines()[-1]
        p = w1.run(["bash", src + "/bin/deploy-console"], env=self.PATH, check=False, timeout=600)
        self.said += p.stdout
        assert p.returncode == 0, (p.returncode, p.stdout[-3500:], self.logs())
        assert json.loads(w1.read("console-app/DEPLOYED_FROM")) | {"at": ""} == {"sha": mid, "at": "", "dirty": False}
        assert w1.read("fake/units/console").strip() != old and w1.read("console-app/console_move.py").endswith("# 잰 것\n")
        assert self.git_here(w1, "rev-parse", "HEAD") == tip and self.git_here(w1, "status", "--porcelain") == ""
        assert src not in w1.run(f"grep -rlI -- {src} console-app .config/systemd .claude/plugins .local/bin 2>/dev/null; true").stdout, "꺼낸 자리는 곧 지운다"
        w1.py("import deployhold\ndeployhold.drop({'path': sys.argv[1]})", src)
        self.up(60)
        self.show("w1 에서 main 의 끝이 아닌 커밋을 꺼내 배포한다", "그 커밋이 놓이고 콘솔이 새로 뜬다. 원본 체크아웃은 끝 그대로고, 꺼낸 자리를 지워도 직접 주소가 열린다")

    @staticmethod
    def git_here(box, *words):
        """그 PC 의 관제소 코드 저장소에 git 하나."""
        return box.run(["git", "-C", vpc.HOME + "/git/wd", *words]).stdout.strip()

    # 관제소만 도는 PC

    def ask_here(self, q, root=None, stop=False):
        """「여기서 묻기」 한 번 → 흐름의 줄들. `stop` 이면 답이 흐르기 시작한 뒤 끊는다."""
        c, rows, t = self.conn(timeout=60), [], time.monotonic()
        head = {"User-Agent": "HeadlessChrome vpc", "X-Watchdog-Token": seats.stage.TOKEN}
        try:
            c.request("POST", "/here/ask", json.dumps({"url": "/docs/console/sessions.md", "q": q, "quote": "" if root else "백그라운드 에이전트 계약", **({"root": root} if root else {})}), {**head, "Content-Type": "application/json"})
            r = c.getresponse()
            assert r.status == 200, (r.status, r.read()[:500])
            while line := r.readline():
                rows.append({**json.loads(line), "at": round(time.monotonic() - t, 2)})
                if stop and "조각2" in line.decode():
                    self.stopped = time.monotonic(), self.answering(self.asks()[-1]["pc"])
                    code, page = self._ask("POST", f"/here/{self.asked(rows)}/stop", "{}", {**head, "Content-Type": "application/json"})
                    assert code == 200, (code, page[:300])
                    stop = False
        finally:
            c.close()
        return rows

    def answering(self, n):
        """그 PC 에서 짧은 물음에 답하는 중인 프로세스들."""
        return [v for v in self.box[n].running().values() if "fakecli.py" in " ".join(v) and {"-p", "--print"} & set(v)]

    def asked(self, rows):
        return next(r["id"] for r in rows if r.get("id"))

    def asks(self):
        return [{**r, "pc": n} for n in self.box for r in self.fake(n, "asks")]

    def once_allowed(self):
        """재해석과 판 짜기가 세션 PC 에 뜨고, 싣고 간 허용 규칙이 그 PC 의 경로로 채워져 있다(이슈 #20771)."""
        iid = self.new("once", tags="repo:none")
        for name, act, cmd in (("재해석", "reinterpret", "issue-close"), ("판 짜기", "milestone-launch", "issue-milestone")):
            code, page = self.post(f"/issues/{iid}/{act}")
            assert code == 302, (name, code, page[-600:])

            def came():
                return [(w, m[1]) for w in self.box for r in self.fake(w, "calls") if "--settings" in r["argv"]
                        for m in re.finditer(rf"Bash\((\S+)/{cmd} {iid} ", r["argv"][r["argv"].index("--settings") + 1])]
            got = vpc.wait(came, 30, f"{name} 세션이 규칙을 싣고 뜨는 것")
            assert {w for w, _at in got} <= set(self.box) - {"w1"} and "{wd_" not in str(got), got
            shut = [(w, r["argv"][r["argv"].index("--add-dir") + 1]) for w in self.box for r in self.fake(w, "calls") if f"/{cmd} {iid} " in str(r["argv"])]
            assert shut and all(d.startswith(f"/tmp/watchdog-i{iid}") and self.box[w].run(f"test -d {d}", check=False).returncode == 0 for w, d in shut), shut  # 이슈 #20882
            for w, at in got:
                assert self.box[w].run(f"test -x {at}/{cmd}", check=False).returncode == 0, (w, at)
            self.show(f"[이슈 20771] 관제소만 도는 w1 에서 「{name}」 단추를 누른다", f"세션이 {got[0][0]} 에 뜨고 허용 규칙이 {got[0][1]}/{cmd} 를 연다. 그 파일이 거기 있다")

    def hubonly(self):
        """관제소만 도는 w1 에서는 세션도 짧은 Claude 호출도 안 뜬다."""
        past = {"loose": self.new("loose", tags="repo:none"), "tree": self.new("tree")}              # w1 이 작업자일 때 거기서 돈 이슈 둘
        for name in past:
            self.finish(self.start(name, "w1"))
        assert self.cmd("tower", "w1", "--as", "tower", "--yes", "w1")[0] == 0, (self.said[-3000:], self.logs())
        self.moved_ok("tower", "w1")
        t = time.monotonic()
        self.checking(lambda: json.loads(self.tower.py("import json, pcready\nprint(json.dumps(all(pcready.takes(n, k)[0] for n in ('tower', 'w2') for k in ('none', 'proj'))))")), 150, "새 관제소가 세션 PC 들이 갖춘 것을 듣는 것")
        self.told["heard_ready_sec"] = round(time.monotonic() - t)
        where = {}
        for name, iid in (("bare", self.new("bare", tags="repo:none")), *past.items()):
            n = len(self.starts(iid))
            code, page = self.launch(iid)
            assert code == 302, (name, code, page[-600:])
            vpc.wait(lambda iid=iid, n=n: len(self.starts(iid)) > n, 30, f"{name} 이 뜨는 것")
            where[name] = [w for w in self.box for _r in self.starts(iid, w)]
        self.told["where"] = where
        assert len(where["bare"]) == 1 and "w1" not in where["bare"] and where["loose"][0] != where["loose"][1] and where["loose"].count("w1") == 1, where
        # 저장소 이슈만 예외다 — 앞 회차의 워크트리가 거기 있어 거기서 잇고, 그 까닭을 로그에 적는다(`pcpick.STAYS`)
        assert where["tree"] == ["w1", "w1"] and "앞 회차의 워크트리가 관제소 PC 에 있다" in str(self.rows(past["tree"])["logs"]), (where, self.rows(past["tree"])["logs"][-3:])
        self.once_allowed()
        rows = self.ask_here("무엇인가")
        text = "".join(str(r) for r in rows)
        assert "조각0" in text and "조각3" in text, rows[-5:]
        loose = next(w for w in where["loose"] if w != "w1")
        self.show("[합격선 9] 관제소만 도는 w1 에서 저장소 없는 새 이슈와, 전에 w1 에서 돌던 저장소 없는 이슈를 띄운다", f"세션이 {where['bare'][0]} 과 {loose} 에 떴고 w1 에는 안 떴다")
        self.show("[합격선 9 의 예외] 전에 w1 에서 돌던 저장소 이슈를 띄운다", "w1 에서 이어 떴다. 「앞 회차의 워크트리가 관제소 PC 에 있다」가 이슈 로그에 있다")
        root, first = self.asked(rows), self.asks()[-1]
        assert first["pc"] != "w1" and len([r for r in rows if "조각" in str(r)]) > 1, (first, rows[:4])
        rows = self.ask_here(">>길게 무엇인가", stop=True)
        long = self.asks()[-1]
        assert long["pc"] != "w1" and "조각399" not in str(rows)
        t, there = self.stopped
        assert there, "끊기 앞에 도는 프로세스를 못 봤다"
        vpc.wait(lambda: not self.answering(long["pc"]), 15, "끊은 물음의 프로세스가 그 PC 에서 끝나는 것")
        self.told["stopped_sec"] = round(time.monotonic() - t, 1)
        self.show("[합격선 9] 「여기서 묻기」 로 묻고, 긴 것 하나를 도중에 끊는다", f"답이 {first['pc']} 에서 조각조각 흘러왔고, 끊은 것의 프로세스가 {long['pc']} 에서 {self.told['stopped_sec']}초에 끝났다")
        again = self.ask_here("이어서", root=root)
        assert "조각3" in str(again) and self.asks()[-1]["pc"] == first["pc"], (again[-3:], self.asks()[-1])
        assert not self.fake("w1", "asks")
        self.checking(self.ready, 120, "옛 자리가 작업자로 갖춰지는 것")
        assert self.cmd("w1", "--back", "--as", "w1", "--yes", "tower")[0] == 0, (self.said[-3000:], self.logs())
        self.moved_ok("w1", "tower")
        n = len(self.asks())
        again = self.ask_here("되가져온 뒤에 이어서", root=root)
        assert "조각3" in str(again) and len(self.asks()) == n + 1, again[-3:]
        self.told["follow_up_at"] = self.asks()[-1]["pc"]
        self.show("[합격선 5, 9] 되가져온 뒤 옮긴 동안의 물음에 이어 묻는다", f"{self.told['follow_up_at']} 에서 답했다")

    # 지는 것과 끊기는 것

    def as_before(self, s, name, wrote, was):
        """옛 자리가 다시 관제소이고 잃은 쓰기가 없고 w1 은 다시 그 작업자다."""
        self.up(60)
        self.now_at("tower")
        assert self.ledger("tower")["end"] == "undone" and not self.tower.exists(".watchdog/run/hold.json"), self.ledger("tower")
        timers = [n for n in self.unit_files("tower") if n.endswith(".timer")]
        assert timers and {self.ctl("tower", "is-active", n, check=False) for n in timers} == {"active"}, timers
        logs = self.rows(s["iid"])["logs"]
        assert any(wrote in x for x in logs), logs[-5:]
        self.same(was, self.dump("tower", *KEPT))
        for n in self.WORKERS:
            self.link[n].until(self.linked.strip(), sec=90)
        assert not self.box["w1"].exists(".watchdog/tracker.db") or self.box["w1"].py("import pcagent, os\nprint(pcagent._is_slim(open(os.path.expanduser('~/.watchdog/tracker.db'), 'rb').read(100)))") == "True"
        assert self.ctl("w1", "is-active", "console.service", check=False) == "inactive"
        self.lives(s, "tower", name)
        self.tower.run([vpc.PYTHON, vpc.CODE + "/bin/issue-log", str(s["iid"]), wrote + " 다음"], env=self.PATH)

    def attempt(self, s, note):
        """옮기기를 뒤에서 시작하고, 화면이 닫히기 앞에 로그 하나를 쓴다."""
        p = self.moving("tower", "w1", "--as", "tower", "--yes", "w1")
        self.says(p, "[hold] 시작", 300)
        self.tower.run([vpc.PYTHON, vpc.CODE + "/bin/issue-log", str(s["iid"]), note], env=self.PATH)
        return p

    def fails(self):
        """보내기, 내리기, 앉기, 잇기에서 지게 한다. 네 번 다 되돌아가고, 그 뒤의 옮기기는 된다."""
        s, t, w1 = self.begin("keep", "tower"), self.box["tower"], self.box["w1"]
        self.fill(s)
        line = self.lines["tower", "w1"]

        def file_in_the_way():
            t.write(".watchdog/was-console", "")
        ways = {"send": (line.cut, line.restore), "yield": (file_in_the_way, lambda: os.unlink(t.path(".watchdog/was-console"))),
                "sit": (lambda: w1.write("fake/ctl-fails", "start console.service"), lambda: os.unlink(w1.path("fake/ctl-fails"))),
                "link": (lambda: t.write("fake/ctl-fails", "enable --now watchdog-front"), lambda: os.unlink(t.path("fake/ctl-fails")))}
        for step, (spoil, mend) in ways.items():
            was, note, door = self.dump("tower", *KEPT), f"{step} 에서 지기 앞의 로그", seats.Door(self)
            if step != "send":
                spoil()
            p = self.attempt(s, note)
            if step == "send":
                self.says(p, "[send] 시작", 300)
                spoil()
            try:
                code, said = self.ended(p)
            finally:
                mend()
            shut = door.stop()
            assert code == 1 and self.ledger("tower").get("at_step") == step, (step, code, self.ledger("tower").get("at_step"), said[-3000:], self.logs())
            self.as_before(s, "keep", note, was)
            what = {"send": "보내는 도중에 두 PC 사이의 망을 끊는다", "yield": "옛 자리가 자료를 치울 자리를 막는다", "sit": "새 자리의 콘솔이 안 켜지게 한다", "link": "앞문이 안 놓이게 한다"}[step]
            self.show(f"[합격선 4] {what}({step} 에서 진다)", f"스스로 되돌아와 옛 자리의 화면이 다시 열렸다(닫혀 있던 것 {shut}초). 멈춘 동안 쓴 로그가 있고 세션이 산다")
            self.told.setdefault("back", {})[step] = {"shut_sec": shut, "why": self.ledger("tower")["why"][:200]}
        code, said = self.cmd("tower", "w1", "--as", "tower", "--yes", "w1")
        assert code == 0, (said[-3000:], self.logs())
        self.moved_ok("tower", "w1")
        self.lives(s, "tower", "keep")
        self.show("[합격선 4] 네 번 진 뒤 막은 것을 치우고 다시 옮긴다", f"{self.told['moves'][-1]['took']}초에 옮겨졌다")

    def killed(self):
        """앉히는 도중에 명령이 죽는다. `--status` 가 그것을 말하고 `--undo` 가 되돌린다."""
        s = self.begin("keep", "tower")
        self.fill(s)
        was = self.dump("tower", *KEPT)
        p = self.attempt(s, "죽기 앞의 로그")
        self.says(p, "[sit] 시작", 300)
        vpc.wait(lambda: self.box["w1"].exists(".watchdog/move/sit.json"), 60, "새 자리가 앉기 시작하는 것")
        p.kill()
        code, said = self.cmd("tower", "--status")
        assert code == 1 and "--undo" in said, said
        t = time.monotonic()
        code, said = self.cmd("tower", "--undo")
        self.told["undo_sec"] = round(time.monotonic() - t, 1)
        assert code == 0, (said[-3000:], self.logs())
        self.as_before(s, "keep", "죽기 앞의 로그", was)
        assert self.cmd("tower", "--undo")[0] == 0
        self.show("[합격선 4] 새 자리가 앉는 도중에 명령을 SIGKILL 로 죽이고 --status, --undo 를 친다",
                  f"--status 가 끊겼다며 --undo 를 말하고, --undo 가 {self.told['undo_sec']}초에 되돌렸다. 로그가 있고 세션이 산다. 두 번 쳐도 같다")

    def lost(self):
        """옛 DB 를 쥔 채 도는 프로그램이 있어도 잃는 쓰기가 없고, 새 콘솔이 잠깐 받은 글과 첨부는 되돌린 뒤에도 어디 있는지 말한다."""
        s = self.begin("keep", "tower")
        t, w1, iid = self.box["tower"], self.box["w1"], str(s["iid"])
        t.write("fake/issue_triage.py", "import os, sys, time\nsys.path.insert(0, '/mnt/wd')\nimport tracker\nc, n = tracker.connect(), 0\nout = open(os.path.expanduser('~/fake/wrote'), 'a', buffering=1)\n"
                                        "end = time.monotonic() + 40\nwhile time.monotonic() < end:\n    n += 1\n    try:\n        tracker.add_log(c, int(sys.argv[1]), f'늦은 쓰기 {n}.')\n"
                                        "    except Exception as e:\n        print('졌다', type(e).__name__, file=out)\n        break\n    print(n, file=out)\n    time.sleep(0.2)\n")
        t.spawn([vpc.PYTHON, vpc.HOME + "/fake/issue_triage.py", iid], "triage", env=self.PATH)
        vpc.wait(lambda: t.exists("fake/wrote"), 20, "분류 배치가 쓰기 시작하는 것")
        code, said = self.cmd("tower", "w1", "--as", "tower", "--yes", "w1")
        assert code == 0 and "issue_triage" in said, (said[-3000:], self.logs())
        self.moved_ok("tower", "w1")
        wrote = [x for x in t.read("fake/wrote").splitlines() if x.isdigit()]
        logs = self.rows(s["iid"])["logs"]
        gone = [n for n in wrote if f"늦은 쓰기 {n}." not in logs]
        assert len(wrote) > 20 and not gone, (len(wrote), gone[:5])
        self.show("[합격선 4] 이슈 분류 배치가 옛 DB 에 0.2초마다 쓰는 채로 옮긴다", f"그것이 끝나기를 기다렸고, 됐다고 들은 쓰기 {len(wrote)}개가 모두 새 자리에 있다")
        self.checking(self.ready, 120, "옛 자리가 작업자로 갖춰지는 것")
        assert self.cmd("w1", "--back", "--as", "w1", "--yes", "tower")[0] == 0, (self.said[-3000:], self.logs())
        self.now_at("tower")
        self.checking(self.ready, 120, "w1 이 작업자로 갖춰지는 것")
        t.write("fake/ctl-fails", "enable --now watchdog-front")
        p = self.moving("tower", "w1", "--as", "tower", "--yes", "w1")
        self.says(p, "[send] 시작", 300)
        line = self.lines["w1", "tower"]
        line.cut()                                          # 새 자리가 옛 자리를 못 들어 잇는 걸음에서 기다린다
        self.says(p, "[link] 시작", 120)
        self.face, self.hub = ("w1", "127.0.0.1"), "w1"
        w1.run([vpc.PYTHON, vpc.CODE + "/bin/issue-log", iid, "새 자리에만 있는 로그"], env=self.PATH)
        body = b"".join(b'--vpc\r\nContent-Disposition: form-data; ' + h + b"\r\n\r\n" + d + b"\r\n" for h, d in (
            (b'name="token"', seats.stage.TOKEN.encode()), (b'name="fmt"', b"json"), (b'name="file"; filename="new.txt"', "새 자리의 첨부".encode()))) + b"--vpc--\r\n"
        code, page = self._ask("POST", f"/issues/{iid}/file", body, {"Content-Type": "multipart/form-data; boundary=vpc"})
        assert code == 200, (code, page[-400:])
        self.face, self.hub = ("tower", seats.ADDR), "tower"
        line.restore()
        code, said = self.ended(p)
        os.unlink(t.path("fake/ctl-fails"))
        assert code == 1 and self.ledger("tower")["at_step"] == "link", said[-2000:]
        self.up(60)
        at = re.search(r"was-seat/\d+", said)
        assert at, said[-1500:]
        files = [os.path.join(d, f) for d, _, fs in os.walk(w1.path(".watchdog/" + at[0])) for f in fs]
        assert any("새 자리의 첨부".encode() in open(f, "rb").read() for f in files), files[:20]
        dbs = [f for f in files if os.path.basename(f) == "tracker.db"]
        got = [sqlite3.connect(f"file:{f}?mode=ro", uri=True).execute("SELECT COUNT(*) FROM issue_log WHERE text LIKE '%새 자리에만 있는 로그%'").fetchone()[0] for f in dbs]
        assert got == [1], (dbs, got)
        self.show("[합격선 4] 잇는 걸음에서 지게 하고, 그 전에 새 콘솔에 로그와 첨부를 넣는다", f"되돌아왔고, 명령이 그것들이 남은 자리(w1 의 {at[0]})를 말한다. 거기 로그와 첨부가 그대로 있다")

    def gone(self):
        """마지막 걸음에서 새 PC 가 꺼진다."""
        s = self.begin("keep", "tower")
        p = self.attempt(s, "꺼지기 앞의 로그")
        self.says(p, "[go] 시작", 300)
        self.box["w1"].kill()
        code, said = self.ended(p, 400)
        assert code == 1, said[-2000:]
        code, said = self.cmd("tower", "--undo", sec=700)
        assert code == 1 and "--lost" in said, said[-1500:]
        self.show("[합격선 4] 마지막 걸음에서 w1 의 전원을 뽑고 --undo 를 친다", "마치지도 되돌리지도 않고, w1 이 꺼진 것이 맞으면 --lost 를 붙이라고 말한다")
        t0 = time.monotonic()
        code, said = self.cmd("tower", "--undo", "--lost", sec=700)
        assert code == 0, (said[-2000:], self.logs())
        self.hub = "tower"
        self.up(60)
        assert self.owner("tower")["here"]
        self.show("[합격선 4] --undo --lost 를 친다", f"{round(time.monotonic() - t0)}초에 tower 가 다시 관제소로 섰다")
        self.lives(s, "tower", "keep")
        self.again("w1")
        self.units_up("w1")

        def down():
            self.box["w1"].run([vpc.PYTHON, f"{vpc.HOME}/console-app/tick.py"], env=self.PATH, check=False, timeout=240)
            self.check()
            return not self.owner("w1")["here"]
        vpc.wait(down, 240, "돌아온 w1 이 물러나는 것")
        vpc.wait(lambda: self.ctl("w1", "is-active", "console.service", check=False) == "inactive", 60, "w1 의 콘솔이 꺼지는 것")
        assert self.owner("tower")["here"]
        code, said = self.cmd("w1", "--join")
        assert code == 0, said
        self.link["w1"].until(self.linked.strip(), sec=180)
        self.show("[합격선 7] w1 의 전원을 다시 넣는다", "더 큰 번호를 듣고 스스로 물러나 콘솔을 껐다. --join 으로 다시 작업자가 됐다")
        self.checking(self.ready, 150, "w1 이 작업자로 갖춰지는 것")
        code, said = self.cmd("tower", "w1", "--as", "tower", "--yes", "w1")
        assert code == 0, (said[-3000:], self.logs())
        self.moved_ok("tower", "w1")
        self.lives(s, "tower", "keep")
        self.show("[합격선 2, 7] 그 w1 로 다시 옮긴다", f"{self.told['moves'][-1]['took']}초에 옮겨졌고 세션이 그대로 산다")

    def reboot(self):
        """앞문을 가진 PC 의 전원이 나갔다 들어온다. 켜 둔 유닛만으로 직접 주소가 다시 열린다."""
        assert self.cmd("tower", "w1", "--as", "tower", "--yes", "w1")[0] == 0, (self.said[-3000:], self.logs())
        self.moved_ok("tower", "w1")
        self.box["tower"].kill()
        self.again("tower")
        t0 = time.monotonic()
        self.units_up("tower")
        self.up(180)
        self.told["back_sec"] = round(time.monotonic() - t0, 1)
        self.now_at("w1")
        self.told["faces"] = self.faces()
        self.show("[합격선 3] 옮긴 뒤 앞문을 가진 tower 를 껐다 켠다", f"켜 둔 유닛만으로 {self.told['back_sec']}초에 직접 주소가 다시 열렸다")

    def says_direct(self):
        """설정 「PC」 카드의 「구성」 줄이 직접 주소를 말하는 대목."""
        code, page = self.get("/settings")
        assert code == 200 and 'id="pc-conf"' in page, (code, page[-600:])
        text = " ".join(re.sub(r"<[^>]+>", " ", page.split('id="pc-conf"')[1]).split())
        return text.split(" 돌린다.")[1].split(" 관제소 PC 가 죽으면")[0].strip()

    def address(self):
        """옮긴 직후에는 tower 가 앞문이다. 주소를 w1 이 가져와 콘솔이 바로 들으면 tower 를 꺼도 열리고, 화면의 글도 그렇게 바뀐다."""
        assert self.cmd("tower", "w1", "--as", "tower", "--yes", "w1")[0] == 0, (self.said[-3000:], self.logs())
        self.moved_ok("tower", "w1")
        self.up()
        self.told["direct"] = [self.says_direct()]
        self.show("옮긴 직후 직접 주소로 설정의 「구성」 줄을 편다", self.told["direct"][0])
        w1 = self.box["w1"]
        self.tower_out("import front\nprint(front.drop())")
        self.box["tower"].forget()
        w1.listen(9999, seats.ADDR).close()                 # 듣는 것은 닫고 주소만 남긴다
        local = w1.read(".watchdog/site.local.toml")
        assert 'bind = "127.0.0.1"' in local and "redirect = " in local, local
        w1.write(".watchdog/site.local.toml", re.sub(r"(?m)^redirect = .*\n", "", local.replace('bind = "127.0.0.1"', f'bind = "{seats.ADDR}"')))
        self.ctl("w1", "restart", "console.service")
        self.face = "w1", seats.ADDR
        self.up()
        self.box["tower"].kill()
        assert self.get("/issues")[0] == 200
        self.told["direct"].append(self.says_direct())
        self.show("주소를 w1 로 옮겨 콘솔이 바로 듣게 하고, 앞문을 걷고 tower 를 끈 뒤 같은 줄을 편다", f"화면 200. {self.told['direct'][1]}")
        assert self.told["direct"] == ["직접 주소는 tower 가 받아 넘긴다. tower 가 꺼지면 도메인으로 연다.", "직접 주소는 w1 이 바로 받는다. tower 가 꺼져도 열린다."], self.told["direct"]

    def tower_out(self, code):
        """작업자가 된 tower 에서 관제소 코드 한 토막을 돈다."""
        self.said += str(self.box["tower"].py(code))

    def bind(self):
        """콘솔이 듣는 자리를 바꾸고 콘솔만 다시 켜도 작업자의 명령이 닿는다. 배포도 손 명령도 없다."""
        iid, far = self.new("seat", tags="repo:none"), self.box[seats.BASE]

        def reach(n, what, sec=40):
            """작업자에서 명령을 친다. 다리는 적힌 것을 10초마다 다시 본다."""
            t, said = time.monotonic(), []

            def ok():
                p = far.run([vpc.PYTHON, vpc.CODE + "/bin/issue-log", str(iid), what], env=self.PATH, check=False, timeout=60)
                said[:] = [p.stdout[-600:]]
                return p.returncode == 0
            try:
                vpc.wait(ok, sec, f"{what} 뒤 작업자의 명령이 닿는 것")
            except AssertionError as e:
                raise AssertionError(f"{e}\n{said[0]}\n{self.unit_log(n, 'console')}\n{links(n)[-2000:]}") from None
            self.told.setdefault("bind", []).append([what, round(time.monotonic() - t, 1)])
            self.show(f"{what} 뒤 {seats.BASE} 에서 issue-log 를 친다", f"{self.told['bind'][-1][1]}초에 닿았다")

        def links(n):
            d = self.box[n].path("fake/units")
            return "".join(self.unit_log(n, x[:-4], 100000) for x in sorted(os.listdir(d)) if "link" in x and x.endswith(".log"))

        def again(n, **console):
            """사이트 설정을 바꾸고 콘솔만 다시 켠다."""
            self.box[n].py("import json, sitecfg\nsitecfg.write_local({'console': json.loads(sys.argv[1])})", json.dumps(console))
            self.ctl(n, "restart", "console.service")
            host, port = self.box[n].py("import config\nprint(config.CONSOLE_BIND, config.CONSOLE_PORT)").split()
            self.opened(n, host, int(port))

        reach("tower", "아무것도 안 바꾼")
        want = self.box["tower"].path(".watchdog/run/pc-code/want.json")
        made, ups = os.stat(want).st_mtime_ns, links("tower").count("] 이어짐")
        again("tower")
        time.sleep(15)                                      # 다리가 적힌 것을 다시 보는 10초를 넘긴다
        assert links("tower").count("] 이어짐") == ups and os.stat(want).st_mtime_ns == made, links("tower")[-2000:]
        self.show("주소를 그대로 두고 콘솔을 다시 켠다", "다리가 안 끊겼고 묶음도 다시 안 지었다")
        again("tower", bind="127.0.0.1")
        reach("tower", "주소를 루프백으로 바꾼")
        again("tower", bind=seats.ADDR)
        reach("tower", "주소를 직접 주소로 바꾼")
        again("tower", port=seats.PORT + 11, url=f"https://{seats.ADDR}:{seats.PORT + 11}")
        reach("tower", "포트와 부르는 주소를 바꾼")
        vpc.wait(lambda: f":{seats.PORT + 11}" in far.read(".watchdog/site.toml"), 30, "작업자의 사이트 설정에 새 주소가 서는 것")
        self.show(f"{seats.BASE} 의 site.toml 을 연다", "새 주소가 적혔다")
        again("tower", port=None, url=None)
        reach("tower", "포트를 되돌린")
        unit = self.box["tower"].read(".config/systemd/user/console.service")
        self.tower.write(".config/systemd/user/console.service", unit.replace("[Service]\n", f"[Service]\nEnvironment=OPS_SVC_PORT={seats.PORT + 12}\n", 1))
        self.ctl("tower", "daemon-reload")
        self.ctl("tower", "restart", "console.service")
        self.opened("tower", seats.ADDR, seats.PORT + 12)
        reach("tower", "환경변수로 포트를 바꾼")
        self.tower.write(".config/systemd/user/console.service", unit)
        self.ctl("tower", "daemon-reload")
        again("tower", bind=None)
        reach("tower", "환경변수를 뺀")
        self.up()
        self.ready()
        assert self.cmd("tower", "w1", "--as", "tower", "--yes", "w1")[0] == 0, (self.said[-3000:], self.logs())
        self.moved_ok("tower", "w1")
        again("w1", port=seats.PORT + 13)
        reach("w1", "w1 로 옮긴 바로 뒤에 포트를 바꾼", 90)
        self.up(60)
        self.show("같은 직접 주소를 연다", "앞문이 새 자리로 이어 200 이다")

    def opened(self, n, host, port):
        vpc.wait(lambda: self.box[n].run([vpc.PYTHON, "-c", f"import socket; socket.create_connection(({host!r}, {port}), 2)"], check=False).returncode == 0, 90,
                 f"{n} 의 콘솔이 {host}:{port} 에서 듣는 것")

    def same(self, a, b):
        """앞의 줄이 모두 그대로 있다. 옮기며 느는 것(로그, `move.last`)은 된다."""
        for t in a:
            if t == "setting":
                was, now = ({r[0]: r[1] for r in x[t]} for x in (a, b))
                bad = {k: (v, now.get(k)) for k, v in was.items() if now.get(k) != v and not k.startswith(LIVE_SETTINGS)}
            else:
                now = {r[0]: r for r in b[t]}
                bad = [r for r in a[t] if now.get(r[0]) is None]
            assert not bad, (t, bad)

    def lives(self, s, n, name):
        """그 세션이 안 끊겼고, 새 관제소의 화면에 산 것으로 서고, 한 이슈에 하나다."""
        self.beating(n, name)
        assert self.alive(n, s) and len(self.starts(s["iid"])) == 1
        vpc.wait(lambda: s["bg"] in self.tower.py("import sessguard\nprint([r['bg'] for r in sessguard.registry_rows()])"), 60, f"{name} 세션이 산 것으로 보이는 것")
        vpc.wait(lambda: f'data-key="{s["bg"]}"' in self.get("/sessions/list")[1], 30, f"{name} 세션이 목록에 서는 것")
        self.told[f"heard_{name}"] = self.tell(n, f"{len(self.fake(n, 'heard'))}번째 뒤의 말 {name}", s=s)[1]


class Copy(Scenes):
    WORKERS = ("w1", seats.BASE, "w3")

    def code_known(self):
        """관제소의 코드도 등록된 저장소라 사본에 함께 간다."""
        t = self.tower
        self.code_repo("tower", "sed -i 's/^MIN_FREE = 30 << 30/MIN_FREE = 1 << 30/' consolecopy.py && grep -q '^MIN_FREE = 1 << 30' consolecopy.py")       # 가상 PC 가 선 `/tmp` 에는 30GB 가 없다
        t.write("console-app/DEPLOYED_FROM", json.dumps({"sha": self.sha, "at": time.strftime("%Y-%m-%dT%H:%M:%S+09:00"), "dirty": False}))
        t.py("import defaults, repos, tracker\nc = tracker.connect()\nrepos.add(c, 'wd', github='', base='main')\nrepos.bind(c, 'wd', 'local', os.path.expanduser('~/git/wd'))\nrepos.probe(c, 'wd')\n"
             "defaults.put(c, 'copy.pc', 'w1')\nc.commit()")

    def send_copy(self, *words):
        p = self.tower.run([vpc.PYTHON, f"{vpc.HOME}/git/wd/bin/console-copy", *words], env=self.PATH, check=False, timeout=400)
        self.said += p.stdout
        assert p.returncode == 0, (words, p.stdout[-3000:])

    def copy(self):
        """관제소 PC 가 죽고 w1 이 마지막 사본으로 켜진다. 옛 PC 는 돌아와도 관제소가 못 되고 `--join` 으로 작업자가 된다."""
        self.code_known()
        self.tower.write(".claude/projects/-vpc/0.jsonl", "{}\n")          # 대화 기록이 하나도 없는 관제소는 사본이 「못 찾았다」로 진다
        kept = self.begin("kept", seats.BASE)
        self.fill(kept)
        self.send_copy("--secrets", "w1")
        self.new("late")
        self.new("far")
        self.send_copy("--now")
        late, far = self.begin("late", seats.BASE), self.begin("far", "w3")          # 사본 뒤에 뜬 세션들
        self.new("unseen")                                  # 사본에 없는 이슈 — 그 번호를 다시 쓰면 안 된다
        self.lines["tower", "w3"].cut()                     # w3 은 켜져 있고 세션도 도는데 망만 끊겼다
        self.lines["w1", "w3"].cut()
        before = int(self.sql("SELECT MAX(id) AS n FROM issue")[0]["n"])
        self.half()
        self.box["tower"].kill()
        t0 = time.monotonic()
        p = self.moving("w1", "--from-copy")
        self.says(p, "콘솔이 떴다", 300)
        self.told["up_sec"] = round(time.monotonic() - t0, 1)
        self.show("[합격선 6] tower 의 전원을 뽑고 w1 에서 console-move --from-copy", f"{self.told['up_sec']}초에 마지막 사본으로 콘솔이 떴다")
        self.face, self.hub = ("w1", "127.0.0.1"), "w1"
        self.up(30)
        assert self.box["w1"].exists(".watchdog/run/hold.json"), "세션을 맞추기 앞에 발사가 풀렸다"
        self.says(p, "기다린다: w3", 180)
        assert p.poll() is None
        code, said = self.cmd("w1", "--go")
        assert code == 0, said
        code, said = self.ended(p, 300)
        assert code == 0 and "안 기다린 PC: w3" in said, said[-3000:]
        self.told["free_sec"] = round(time.monotonic() - t0, 1)
        assert not self.box["w1"].exists(".watchdog/run/hold.json")
        rows = self.sql("SELECT issue_id, bg_id, pc FROM issue_session WHERE bg_id IN (?, ?)", kept["bg"], late["bg"])
        self.told["tied"] = rows
        assert {r["bg_id"] for r in rows} == {kept["bg"], late["bg"]} and {r["pc"] for r in rows} == {seats.BASE}, (rows, said[-2000:])
        assert self.new("after") > before
        self.beating(seats.BASE, "kept")
        self.beating(seats.BASE, "late")
        self.show("[합격선 6] 닿지 않는 w3 을 두고 --go 를 친다", f"w3 을 대며 발사를 멈춘 채 기다리다 --go 로 풀렸다. 사본 뒤에 뜬 w2 의 세션이 제 이슈에 묶였고 새 번호({self.issue['after']})가 옛 끝({before})보다 크다")
        assert not self.sql("SELECT 1 FROM issue_session WHERE bg_id=?", far["bg"])
        self.lines["w1", "w3"].restore()

        def tied():
            self.check()
            return self.sql("SELECT issue_id, pc FROM issue_session WHERE bg_id=?", far["bg"])
        rows = vpc.wait(tied, 240, "돌아온 w3 의 세션이 이슈에 묶이는 것")
        assert rows == [{"issue_id": far["iid"], "pc": "w3"}] and self.alive("w3", far), rows
        self.show("[합격선 6] 두고 온 w3 의 망을 다시 잇는다", f"5분 점검이 거기서 내내 돌던 세션을 제 이슈(#{far['iid']})에 묶었다")
        self.returned()

    def asks_at_boot(self, n):
        """그 PC 가 뜰 때 작업자들에게 번호를 묻는 데 드는 초. 콘솔의 첫 화면이 이만큼 늦는다."""
        return float(self.box[n].py("import ownerask, time\nt = time.monotonic()\nownerask.at_boot()\nprint(time.monotonic() - t)", env=self.PATH).split()[-1])

    def half(self):
        """사본으로 켜던 명령이 끊긴 뒤 옛 관제소가 돌아왔다. 같은 명령을 다시 쳐도 관제소가 둘이 되지 않는다."""
        self.box["tower"].kill()
        w1 = self.box["w1"]
        p = self.moving("w1", "--from-copy")
        self.says(p, "관제소를 켠다")
        p.kill()
        assert not self.owner("w1")["here"] and not json.loads(w1.read(".watchdog/move/copy.json"))["end"], self.owner("w1")
        gen = self.owner("tower")["gen"]
        self.again("tower")
        self.told["boot_ask_sec"] = sec = round(self.asks_at_boot("tower"), 1)
        asked = json.loads(self.box["tower"].read(".watchdog/run/owner-asked.json"))
        assert sec <= BOOT_SEC and asked["gen"] == 0 and asked.get("heard", True), (sec, asked)
        self.units_up("tower")
        self.up(90)
        self.show("tower 를 다시 켜, 뜨는 콘솔이 작업자에게 더 새 관제소가 있나 묻는 시간을 잰다", f"진짜 ssh 로 {sec}초(한도 5초). 더 새 관제소가 없다고 들어 그대로 관제소다")
        road = seats.Direct(w1, self.box["tower"])
        self.lines["tower", "w1"].cut()                     # 다리는 끊기고 직접 주소로만 닿는다
        code, said = self.cmd("w1", "--from-copy")
        assert code == 1 and "답한다" in said and seats.ADDR in said, (code, said[-1500:])
        road.off()
        assert self.owner("tower") == {**self.owner("tower"), "here": True, "gen": gen} and not self.owner("w1")["here"]
        assert not w1.exists(".watchdog/run/hold.json") and not self.box["tower"].exists(".watchdog/run/hold.json")
        assert self.get("/issues")[0] == 200
        self.lines["tower", "w1"].restore()
        self.show("[합격선 6] --from-copy 를 도중에 죽이고, tower 를 다시 켠 뒤 w1 에서 같은 명령을 또 친다", "「관제소가 답한다」며 거절했다. tower 는 번호도 화면도 그대로이고 w1 은 작업자로 남았다")

    def returned(self):
        """옛 PC 가 아무 데도 안 닿는 채로 켜졌다가 1분 뒤 이어진다."""
        for line in self.lines.values():
            if "tower" in (line.near.name, line.to.name):
                line.cut()
        t = self.again("tower")
        for (a, _b), line in self.lines.items():
            if a == "tower":
                line.cut()
        for (a, _b), line in self.lines.items():
            if a == "tower" and line.to is not self.git_pc:
                line.restore()
                line.silence()                              # 거절도 없이 말이 없는 망 — 가장 오래 걸리는 꼴이다
        self.told["boot_silent_sec"] = sec = round(self.asks_at_boot("tower"), 1)
        for (a, _b), line in self.lines.items():
            if a == "tower":
                line.shut()
        assert sec <= BOOT_SEC and self.owner("tower")["here"], sec
        self.show("망이 말없이 죽은 채 tower 를 켜, 작업자에게 묻는 시간을 잰다", f"{sec}초에 그만 묻고(한도 5초) 떴다")
        self.units_up("tower")
        time.sleep(60)
        self.told["alone"] = {"here": self.owner("tower")["here"], "console": self.ctl("tower", "is-active", "console.service", check=False)}
        for line in self.lines.values():
            if "tower" in (line.near.name, line.to.name):
                line.restore()
        t0 = time.monotonic()

        def down():
            t.run([vpc.PYTHON, f"{vpc.HOME}/console-app/tick.py"], env=self.PATH, check=False, timeout=240)        # 5분 점검의 차례
            return not self.owner("tower")["here"]
        vpc.wait(down, 180, "옛 관제소가 물러나는 것")
        self.told["down_sec"] = round(time.monotonic() - t0, 1)
        vpc.wait(lambda: self.ctl("tower", "is-active", "console.service", check=False) == "inactive", 60, "옛 콘솔이 꺼지는 것")
        assert self.owner("w1")["here"] and self.owner("w1")["gen"] <= self.owner("tower")["gen"]
        code, said = self.cmd("tower", "--join")
        assert code == 0, said
        self.told["join"] = said.strip()[-300:]
        self.show("[합격선 7] tower 를 아무 데도 안 닿는 채 켜고 1분 뒤 잇는다", f"떴던 콘솔이 {self.told['down_sec']}초에 스스로 물러나 꺼졌다")
        # 가상 PC 는 서로 루프백으로 닿아 사본의 요약이 옛 관제소를 127.0.0.1 로 적는다. 사람이 화면에서 고치는 칸(ssh 대상)과, 사본이 실어 온 호스트 키의 이름을 맞춘다
        keys = self.tower.read(".ssh/known_hosts")
        assert "\n127.0.0.1 " in "\n" + keys, keys
        self.tower.write(".ssh/known_hosts", ("\n" + keys).replace("\n127.0.0.1 ", "\ntower ")[1:])
        self.tower.py("import tracker\nc = tracker.connect()\nc.execute(\"UPDATE pc SET ssh='tower' WHERE name='tower'\")\nc.commit()")
        self.now_at("w1")
        self.check()
        self.link["tower"].until(self.linked.strip(), sec=120)
        self.show("[합격선 7] tower 에서 console-move --join", "작업자가 되어 새 관제소에 이어졌다")
        self.face = "tower", seats.ADDR
        self.up(60)
        self.told["faces"] = self.faces()
        self.show("[합격선 3] 그 뒤 옛 직접 주소와 http://, 8100 을 연다", "모두 새 관제소의 화면으로 열린다")


class Apart(Scenes):
    """명령 폴더가 든 원본(`~/git/wd`)이 배포 사본(`~/console-app`)과 다른 폴더인 관제소(이슈 #20911). w1 에는 원본이 없다."""
    SRC = vpc.HOME + "/git/wd"

    def site(self):
        super().site()
        self.code_repo("tower")
        text = self.tower.read(".watchdog/site.toml")
        assert text.count(vpc.CODE + "/bin") == 1
        self.tower.write(".watchdog/site.toml", text.replace(vpc.CODE + "/bin", "~/git/wd/bin"))

    def prepare(self, dep):
        self.tower.run([vpc.PYTHON, dep + "/pccode.py", "prepare"])
        want = json.loads(self.tower.read(".watchdog/run/pc-code/want.json"))
        assert want["src"] == self.SRC and want["deploy"] == dep, want
        return want["code"]

    def sourced(self, level):
        """`--check` 를 치고 원본의 항목을 본다 → 그 항목."""
        code, said = self.cmd("tower", "--check", "w1", "--as", "tower")
        got = next(i for i in json.loads(self.tower.read(".watchdog/move/check-w1.json"))["items"] if i["key"] == "source")
        assert got["level"] == level and code == (level == "block"), (code, said[-3000:])
        return got

    def apart(self):
        w1, go = self.box["w1"], ("w1", "--as", "tower", "--yes", "w1")
        got = self.sourced("block")
        assert self.SRC + "/bin" in got["text"], got
        code, said = self.cmd("tower", *go)
        assert code == 1 and "아무것도 안 옮겼다" in said and not self.ledger("tower") and not w1.exists(".watchdog/move/in") and self.get("/issues")[0] == 200, said[-3000:]
        self.show("w1 에 원본이 없을 때 console-move --check w1 과 console-move w1", f"✘ {got['text']} → {got['fix']}. 옮기기도 시작하지 않고 화면이 그대로 열린다")
        self.code_repo("w1", "sed -i '$a # 딴 판' bin/issue-log")
        got = self.sourced("warn")
        assert "(bin/issue-log)" in got["text"], got
        self.show("w1 의 원본이 한 파일만 다를 때", f"! {got['text']}")
        w1.run("rm -rf git/wd")
        # docs/deploy.md 「명령의 원본을 새 PC 에 놓는다」 의 명령 그대로다
        self.tower.run('sha=$(git -C git/wd rev-parse HEAD) && ssh w1 git init -q -b main git/wd && git -C ~/git/wd push -q w1:git/wd "$sha:refs/heads/from-hub" '
                       "&& ssh w1 git -C git/wd checkout -q -B main from-hub", timeout=180)
        self.sourced("ok")
        # 콘솔을 끈 뒤에 원본이 사라졌다가 돌아온다 — 점검이 못 막는 때다
        p = self.moving("tower", *go)
        self.says(p, "[send] 시작", 300)
        w1.run("mv git/wd git/gone")
        self.says(p, "못 묶었다", 180)
        line = next(x.strip() for x in p.text().splitlines() if "못 묶었다" in x)
        assert "작업자의 코드를 놓기를 기다린다 — " in line and self.SRC + "/bin" in line and p.poll() is None, line
        w1.run("mv git/gone git/wd")
        code, said = self.ended(p)
        assert code == 0, (said[-4000:], self.logs())
        self.moved_ok("tower", "w1")
        self.up(60)
        self.show("같은 판의 원본을 놓고 옮기다, 콘솔을 끈 뒤 그 원본을 치웠다가 되돌린다", f"기다리는 동안 「{line}」 이 보이고, 되돌리니 {self.told['moves'][-1]['took']}초에 옮겨졌다")


STAGE = {"copy": Copy, "apart": Apart}


def _play(name):
    if why := vpc.missing():
        return {"skip": why}
    with vpc.Lab(sweep=True) as lab:
        box, t = [], time.monotonic()
        got = lab.together({"setup": lambda: box.append(STAGE.get(name, Scenes)(lab))})
        for step in ("equip", name) if box else ():
            if not any(got.values()):
                got.update(lab.together({step: getattr(box[0], step)}))
        bad = "\n".join(f"[{k}]\n{v}" for k, v in got.items() if v)
        told = {**(box[0].told if box else {}), "sec": round(time.monotonic() - t)}
        print(name, "짐" if bad else "섬", json.dumps(told, ensure_ascii=False), bad[-3000:], flush=True)
        if out := os.environ.get("VPC_SEAT_KEEP"):
            keep(lab, box, os.path.join(out, name))
        return {"bad": bad, "told": told, "tails": lab.tails()[-20000:] if bad else ""}


def keep(lab, box, out):
    """진 자리를 볼 것 — PC 마다의 상태 폴더와 장부, 친 명령의 말."""
    for n, pc in lab.pcs.items():
        os.makedirs(os.path.join(out, n), exist_ok=True)
        for rel in (".watchdog", "fake", ".ssh/config", ".ssh/authorized_keys", ".ssh/known_hosts", ".config/systemd/user"):
            vpc.subprocess.run(["cp", "-r", "--", pc.path(rel), os.path.join(out, n)], stderr=vpc.subprocess.DEVNULL)
    with open(os.path.join(out, "said"), "w", encoding="utf-8") as f:
        f.write(box[0].said if box else "")


@pytest.fixture
def play(tmp_path_factory, request):
    def check(name):
        asked = any(a.endswith("::" + request.node.name) for a in request.config.args)         # 이름을 다 적어 부른 장면은 늘 돈다
        if name not in ONLY and not asked:
            pytest.skip("긴 장면이라 평소에는 안 돈다 — WATCHDOG_VPC_LONG=1")
        got = vpc.once(tmp_path_factory, "seat-" + name, lambda: _play(name))
        if "skip" in got:
            pytest.skip(f"가상 PC 를 못 세운다 — {got['skip']}")
        if got["bad"]:
            pytest.fail(got["bad"] + "\n" + json.dumps(got["told"], ensure_ascii=False) + "\n" + got["tails"], pytrace=False)
        return got["told"]
    return check


def test_the_console_moves_with_sessions_running_and_comes_back(play):
    play("move")


def test_the_new_seat_has_the_snapped_changes_and_deploys(play):
    play("after")


def test_a_move_that_fails_at_any_step_returns_to_the_old_console(play):
    play("fails")


def test_a_killed_move_is_taken_back_by_undo(play):
    play("killed")


def test_the_front_answers_again_after_its_pc_restarts(play):
    play("reboot")


def test_the_line_says_who_takes_the_direct_address_after_it_is_moved(play):
    play("address")


def test_nothing_of_claude_runs_on_a_pc_that_is_only_the_console(play):
    play("hubonly")


def test_the_copy_pc_takes_over_a_dead_console_and_the_old_one_steps_down(play):
    play("copy")


def test_no_write_is_lost_silently_around_a_move(play):
    play("lost")


def test_a_new_pc_that_dies_at_the_last_step_is_given_up(play):
    play("gone")


def test_a_console_whose_source_is_apart_moves_only_where_the_source_is(play):
    play("apart")


def test_a_worker_reaches_the_console_after_its_address_changes(play):
    play("bind")
