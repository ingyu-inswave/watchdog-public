"""저장소의 집이 작업자 PC 인 머지를 가상 PC 다섯에서 운영의 명령 그대로 본다(이슈 #20676 판 5 할 일 11). 틀은 `tests/vpc/`, 손은
`test_vpc_repos.Stage` 다. 집이 관제소 PC 인 머지는 그 파일이 본다.

원격은 관제소 PC 의 `git daemon` 이다. 루프백을 다섯이 함께 써서 어느 PC 에서나 닿고, PC 사이의 망을 끊어도 산다 — 진짜 원격 서버의 자리다.
게이트가 돈 PC 는 `gate.sh` 가 적는 `fake/gates` 에서, 세션이 몇 번 떴나는 `fake/starts` 에서, 몇 번 올랐나는 원격의 이력에서 센다.
**5분 점검의 차례는 시험이 `merge_worker.py --tick` 을 불러 대신한다** — 저절로 이어진다는 말은 그 차례에 이어진다는 말이다."""
import json
import os
import re
import threading
import time

import pytest

import test_vpc_repos as repos
import vpc
from test_vpc_repos import BIN, GIT_ENV, PROJ
from vpc.stage import free_port

HOME_SEC = 10                           # 착지가 관제소의 기준 브랜치와 `origin/*` 에 서기까지
ISSUES = ("one", "two", "three", "busy", "hub", "stop", "other", "mid", "land", "push", "mute", "red", "pair1", "pair2")
WAITS = {"two": "w-two", "mid": "w-mid", "land": "w-land", "push": "w-push"}        # 머지를 기다리는 이슈 — w3 에서 한 번 떴다가 끝나 있다
SOLO = "w:solo@w1".replace(":", "%3A").replace("@", "%40")
BIG, RATE = 60 << 20, 6 << 20           # 처음 받는 크기와 그 길의 빠르기(바이트/초)
GATE = '''echo 시작 "$(git rev-parse HEAD)"
git rev-parse HEAD >> "$HOME/fake/gates"
: > "$HOME/fake/at-gate"
n=0
while [ -e "$HOME/fake/hold-gate" ]; do n=$((n+1)); [ $((n % 20)) = 0 ] && echo "기다림 $((n / 20))"; sleep 0.05; done
grep -rq 빨강 --include='*.py' . && { echo "판정 : 빨강"; exit 1; }
echo "판정 : 초록"
'''
REPO = repos.REPO.replace("timeout = 120\n", "timeout = 120\nbundle = true\n")
# `fake/hold-<이름>` 이 있으면 `fake/at-<이름>` 을 만들고 선다. 몇 번 왔나는 `fake/<이름>` 의 줄 수다
STAND = 'at() {{ echo x >> ~/fake/$1; if [ -e ~/fake/hold-$1 ]; then : > ~/fake/at-$1; while [ -e ~/fake/hold-$1 ]; do sleep 0.05; done; fi; }}\n{}\nexit 0\n'
ON_LAND = "#!/bin/sh\n" + STAND.format('[ "$1" = committed ] && while read -r _ _ ref; do [ "$ref" = refs/heads/main ] && at land; done')
ON_PUSH = "#!/bin/sh\n" + STAND.format("at push")
WAITER = ("import json, tracker\nc = tracker.connect()\nfor kid, top in json.loads(sys.argv[1]): c.execute(\"UPDATE issue SET parent_id=?, tags=tags||',wait:merge' "
          "WHERE id=?\", (top, kid))\nc.commit()")
# 2초마다가 아니라 쉬지 않고 묻는다 — 하나가 막힌 때를 놓치지 않게. 다섯째마다 쓴다
ASKS = ("import json, os, time, tracker\nc, took, end = tracker.connect(), [], time.monotonic() + 60\nprint('물음', flush=True)\n"
        "while time.monotonic() < end and not os.path.exists(os.path.expanduser('~/fake/enough')):\n    t = time.monotonic()\n"
        "    c.execute('SELECT COUNT(*) FROM issue').fetchone()\n    len(took) % 5 or tracker.setting_set(c, 'vpc.beat', str(len(took)))\n"
        "    took.append(time.monotonic() - t)\n    time.sleep(0.02)\nprint(json.dumps(took))")


class Narrow:
    """느린 회선 한 가닥 — 그 길을 지나는 이음들이 빠르기 하나를 나눠 쓴다. `rate` 가 0 이면 안 늦춘다."""

    def __init__(self, wire):
        self.rate, self.free, self.mu, pump = 0, 0.0, threading.Lock(), wire._pump
        wire._pump = lambda src, dst, gate: pump(_Slow(src, self), dst, gate)

    def take(self, n):
        if self.rate:
            with self.mu:
                self.free = max(self.free, time.monotonic()) + n / self.rate
                left = self.free - time.monotonic()
            time.sleep(max(0, left))


class _Slow:
    def __init__(self, sock, line):
        self.sock, self.line, self.shutdown = sock, line, sock.shutdown

    def recv(self, n):
        data = self.sock.recv(min(n, 1 << 14))
        self.line.take(len(data))
        return data


class Stage(repos.Stage):
    # 플러그인은 사이트 설정에 적은 것이 켜진다. 가상 PC 에서는 /etc/ssh 의 주인이 달라 보여 ssh 가 안 뜬다 — 제 설정만 읽힌다(다리도 그렇다)
    PLUGINS = {"WATCHDOG_PC_SSH": vpc.HOME + "/.local/bin/pc-ssh"}

    def __init__(self, lab):
        super().__init__(lab)
        self.home = "tower"
        self.narrow = Narrow(lab.wires["w4"])

    def site(self, url="http://127.0.0.1"):
        super().site(url)
        self.tower.write(".watchdog/site.toml", f'[plugins]\nenabled = ["gitbench"]\n[plugins.gitbench]\nroots = ["{vpc.HOME}/git"]\n', append=True)

    def start_console(self):
        """무거운 시험을 보내는 길의 열쇠도 둔다. 다리의 것과 같은 열쇠이고 받는 프로그램도 같다."""
        self.tower.write(".ssh/id_watchdog_pc", self.tower.read(".ssh/id_ed25519"))
        self.tower.write(".local/bin/pc-ssh", '#!/bin/sh\nexec ssh -F ~/.ssh/config "$@"\n', mode=0o755)
        super().start_console()

    def repo(self):
        self.remote = f"git://127.0.0.1:{free_port()}/"
        for pc in (self.tower, *self.w.values()):
            pc.write(".gitconfig", f"[user]\n\tname = {pc.name}\n\temail = {pc.name}@example.invalid\n[init]\n\tdefaultBranch = main\n")
            pc.write(".claude.json", json.dumps({"projects": {PROJ: {"hasTrustDialogAccepted": True}}}))
            pc.write("fake/gates", "")
        t = self.tower
        for name in ("proj", "other"):
            for rel, text in (("a.py", "print('첫')\n"), (".gitignore", "out/\n.claude/\n"), (".watchdog/repo.toml", REPO), ("gate.sh", GATE)):
                t.write(f"git/{name}/{rel}", text, 0o644)
            t.run(f"cd git/{name} && git init -q && git add . && git commit -q -m 첫 && mkdir -p ~/bare && git clone -q --bare . ~/bare/{name}.git "
                  f"&& git remote add origin {self.remote}{name}.git")
        t.write("bare/proj.git/hooks/post-receive", ON_PUSH, 0o755)
        port = self.remote.split(":")[2].strip("/")
        t.spawn(["git", "daemon", "--reuseaddr", "--listen=127.0.0.1", f"--port={port}", f"--base-path={vpc.HOME}/bare", "--export-all",
                 "--enable=receive-pack"], "remote")
        vpc.wait(lambda: t.run(f"cd git/proj && git fetch -q && git -C ~/git/other fetch -q", check=False).returncode == 0, 20, "원격이 서는 것")
        for n in repos.HAVE:
            self.clone(n)
        self.w["w1"].write("git/proj/.git/hooks/reference-transaction", ON_LAND, 0o755)
        self.w["w1"].run("mkdir -p git/solo && cd git/solo && git init -q && echo 1 > a && git add a && git commit -q -m 첫 && git clone -q --bare . ~/bare/solo.git "
                         "&& git remote add origin ~/bare/solo.git && git fetch -q && git branch old && echo 2 > a && git commit -q -a -m 둘")
        self.w["w1"].write("bare/solo.git/hooks/post-receive", ON_PUSH, 0o755)

    def clone(self, n, *how):
        super().clone(n, *how)
        repos.subprocess.run(["git", "-C", self.w[n].path("git/proj"), "remote", "set-url", "origin", self.remote + "proj.git"], check=True, env=GIT_ENV, timeout=60)

    def seed(self):
        got = super().seed()
        names = (*ISSUES, *WAITS.values())
        return {**got, **dict(zip(names, json.loads(self.tower.py(
            "import config, json, pcs, repos, tracker\nc = tracker.connect()\n"
            "pcs.add(c, pcs.validate({'name': 'tower', 'ssh': 'local', 'jobs': 'run', 'on_mode': 'always', 'slots': '1', 'session_slots': '0', 'rank': '1'}), 0)\n"
            "repos.add(c, 'other', github='', base='main')\n"
            "repos.bind(c, 'other', 'local', sys.argv[1])\nrepos.probe(c, 'other')\nassert config.merge_repo('other')['gate'], config.MERGE_REPOS\n"
            "print(json.dumps([tracker.create(c, t, size='M', tags='repo:' + ('other' if 'other' in t else 'proj')) for t in sys.argv[2:]]))",
            f"{vpc.HOME}/git/other", *(f"집 이슈 {n}" for n in names)))))}

    # 하기

    def pc(self, n):
        return self.tower if n == "tower" else self.w[n]

    def move(self, *to):
        """`bin/pc home proj [<PC>]` → (코드, 말)."""
        p = self.tower.run([vpc.PYTHON, vpc.CODE + "/bin/pc", "home", "proj", *to], env=self.door(), check=False)
        return p.returncode, p.stdout.strip()

    def to(self, n):
        """집이 거기가 아니면 옮긴다. 앞의 워커가 잠금을 놓기 전이면 거절이라 기다린다."""
        if self.home == n:
            return
        self.idle()
        rc, said = self.move(n)
        assert rc == 0 and f"{n} 로 바꿨다" in said, (rc, said)
        self.home = n

    def idle(self):
        for pc in (self.tower, self.w["w1"]):
            vpc.wait(lambda pc=pc: pc.run(["pgrep", "-f", "merge_worker.py --"], check=False).returncode == 1, 60, f"{pc.name} 의 앞의 머지 워커가 끝나는 것")

    def ahead(self, name, repo="proj", n=""):
        """집의 기준 브랜치를 한 커밋 앞세운다 — 기준 브랜치를 담은 브랜치는 게이트를 건너뛴다."""
        self.pc(n or self.home).run(f"cd git/{repo} && echo 1 > at-{name}.txt && git add at-{name}.txt && git commit -q -m '집의 {name}'")

    def fork(self, name, file, text, n="w2", loose=""):
        """이슈 `name` 의 세션이 `n` 에서 커밋 하나를 만든다 → 그 일감. `loose` 는 커밋 안 하고 `a.py` 에 더할 글이다."""
        self.idle()
        s = self.start(name, n)
        branch = f"i{s['iid']}-{name}"
        top = f"{PROJ}/.claude/worktrees/{branch}"
        row = self.sh(n, f"git worktree add -q -b {branch} {top} && cd {top} && echo '{text}' > {file} && git add {file} && git commit -q -m '{text}' "
                         "&& git rev-parse HEAD" + (f" && echo '{loose}' >> a.py" if loose else ""), s=s)
        vpc.wait(lambda: f'"{branch}"' in self.tower.read(f".watchdog/mirror/{n}/trees.json"), 20, f"새 워크트리가 {n} 의 목록에 실리는 것")
        vpc.wait(lambda: self.known(s), 20, "관제소가 그 세션을 아는 것")
        self.ahead(name)
        return {"name": name, "n": n, "s": s, "iid": s["iid"], "branch": branch, "top": top, "tip": row["out"].split()[-1], "file": file}

    def hub_fork(self, name, file, text, repo="proj"):
        """관제소 PC 의 워크트리에서 사람이 만든 커밋."""
        iid, branch = self.issue[name], f"i{self.issue[name]}-{name}"
        top = f"{vpc.HOME}/git/{repo}/.claude/worktrees/{branch}"
        tip = self.tower.run(f"cd git/{repo} && git worktree add -q -b {branch} {top} main && cd {top} && echo '{text}' > {file} && git add {file} "
                             f"&& git commit -q -m '{text}' && git rev-parse HEAD").stdout.split()[-1]
        self.ahead(name, repo, "tower" if repo == "other" else "")
        return {"name": name, "n": "tower", "s": None, "iid": iid, "branch": branch, "top": top, "tip": tip, "file": file}

    def ask(self, job, *more):
        """그 워크트리에서 머지를 부탁한다 → 요청 번호."""
        words = " ".join((str(job["iid"]), job["branch"], "--green '바꾼 곳의 시험 통과'", *more))
        if job["s"]:
            self.said = self.sh(job["n"], f"cd {job['top']} && {BIN}/merge-request {words}", s=job["s"])["out"]
        else:
            self.said = self.tower.run(f"cd {job['top']} && {vpc.PYTHON} {vpc.CODE}/bin/merge-request {words}", env=self.door()).stdout
        return self.mreq(job["branch"])["id"]

    def until(self, branch, state, sec=60):
        try:
            return super().until(branch, state, sec)
        except AssertionError as e:
            raise AssertionError(f"{e}\n── w1 의 워커\n{self.w['w1'].read('.watchdog/merge-worker.log')[-3000:]}") from None

    def hold(self, n="w1", what="gate"):
        pc = self.pc(n)
        if pc.exists(f"fake/at-{what}"):
            os.unlink(pc.path(f"fake/at-{what}"))
        pc.write(f"fake/hold-{what}", "")

    def at(self, n="w1", what="gate"):
        vpc.wait(lambda: self.pc(n).exists(f"fake/at-{what}"), 60, f"{n} 에서 {what} 에 서는 것")

    def go(self, n="w1", what="gate"):
        os.unlink(self.pc(n).path(f"fake/hold-{what}"))

    def gates(self, n):
        return len(self.pc(n).read("fake/gates").split())

    def cut(self, n="w1"):
        self.lab.wires[n].cut()
        vpc.wait(lambda: self.link[n].row()["state"] != self.linked, 40, f"{n} 의 다리가 끊긴 것을 아는 것")

    def join(self, n="w1"):
        self.lab.wires[n].restore()
        self.link[n].until(self.linked)
        vpc.wait(lambda: (r := self.link[n].row())["far"].get("up") and r["errand"]["up"], 40, f"{n} 의 창구와 부탁")

    # 보기

    def fell(self, tip, repo="proj"):
        """원격의 기준 브랜치에 `tip` 을 담은 머지가 몇 번 올랐나."""
        rows = self.tower.run(["git", "-C", f"{vpc.HOME}/bare/{repo}.git", "rev-list", "--parents", "main"]).stdout.splitlines()
        return sum(tip in r.split()[2:] for r in rows)

    def ashore(self, job, sec=HOME_SEC):
        """원격에 한 번 올랐고, 관제소의 기준 브랜치와 `origin/main` 이 집의 것이 될 때까지 → 걸린 초."""
        t, main = time.monotonic(), self.git("w1", "rev-parse", "main")
        vpc.wait(lambda: self.fell(job["tip"]) == 1, 30, "원격에 오르는 것")

        def same():
            return set(self.refs("refs/heads/main", "refs/remotes/origin/main").values()) == {main}
        try:
            vpc.wait(same, sec, "관제소의 기준 브랜치와 origin 이 따라오는 것")
        except AssertionError as e:
            raise AssertionError(f"{e}\n집 {main}\n{self.refs('refs/heads/main', 'refs/remotes/origin/main', 'refs/pc/w1/heads/main')}") from None
        assert self.git("tower", "status", "--porcelain") == ""
        return round(time.monotonic() - t, 1)

    def cleared(self, job, loose=""):
        """원천 PC 의 워크트리가 거기서 백업되고 치워졌나. `loose` 는 백업에 있어야 할 커밋 안 한 글이다."""
        if job["s"]:
            self.finish(job["s"])
        self.worker("--tick")
        pc, name = self.pc(job["n"]), job["branch"]

        def gone():
            return not pc.exists(os.path.relpath(job["top"], vpc.HOME)) and [x for x in self.rows(job["iid"])["logs"] if name in x and "RESTORE.md" in x]
        try:
            said = vpc.wait(gone, 60, f"{job['n']} 의 {name} 를 치우는 것")
        except AssertionError as e:
            raise AssertionError(f"{e}\n" + "\n".join(self.rows(job["iid"])["logs"])) from None
        at = re.search(rf"{re.escape(vpc.HOME)}/(\S+)/RESTORE\.md", said[-1])
        assert len(said) == 1 and at and pc.exists(at[1] + "/RESTORE.md"), said
        if loose:
            kept = "".join(pc.read(os.path.relpath(os.path.join(d, f), pc.home)) for d, _, fs in os.walk(pc.path(at[1])) for f in fs if f.endswith((".patch", ".diff", ".md")))
            assert loose in kept, (at[1], os.listdir(pc.path(at[1])))

    def woke(self, name, sec=60):
        """머지를 기다리던 이슈가 w3 에서 꼭 한 번 다시 떴나."""
        iid = self.issue[WAITS[name]]
        try:
            vpc.wait(lambda: len(self.starts(iid, "w3")) > 1, sec, f"{name} 을 기다리던 이슈가 깨는 것")
        except AssertionError as e:
            raise AssertionError(f"{e}\n" + "\n".join(self.rows(iid)["logs"] + self.rows(self.issue[name])["logs"])) from None
        assert len(self.starts(iid)) == len(self.starts(iid, "w3")) == 2, self.starts(iid)

    def settle(self, job, sec=150):
        """5분 점검의 차례를 거듭 돌려 그 요청이 머지됨으로 설 때까지. 실패로 선 적이 있으면 진 것이다 → 거친 상태들."""
        t, seen = time.monotonic(), []
        while time.monotonic() - t < sec:
            row = self.mreq(job["branch"])
            if not seen or seen[-1] != [row["state"], row["detail"]]:
                seen.append([row["state"], row["detail"]])
            assert row["state"] != "failed", seen
            if row["state"] == "merged":
                return seen
            self.worker("--tick")
            time.sleep(1)
        raise AssertionError(f"{sec}초 안에 머지됨이 안 됐다\n{seen}\n{self.w['w1'].read('.watchdog/merge-worker.log')[-3000:]}")

    def why(self, name):
        line = self.tower.py("import tracker\nfor r in tracker.connect_ro().execute('SELECT * FROM pc_run ORDER BY id DESC LIMIT 6'): print(dict(r))")
        pcs = self.tower.run([vpc.PYTHON, vpc.CODE + "/bin/pc", "list"], env=self.door(), check=False).stdout
        return "\n".join([*(super(Stage, self).why(n) for n in SHOWN.get(name, ())), "── 줄", line, pcs, "── w1 의 워커", self.w["w1"].read(".watchdog/merge-worker.log")[-3000:]])

    def mend(self):
        """진 장면이 세워 두거나 끊어 둔 것을 푼다 — 뒤의 장면이 함께 지지 않게."""
        for pc in (self.tower, self.w["w1"]):
            pc.run("rm -f fake/hold-*")
        self.join()

    # 장면

    def sleepers(self):
        """기다리는 이슈 넷이 w3 에서 한 번 떴다가 끝나 있다 — 다시 뜰 PC 가 거기다."""
        for name in WAITS.values():
            self.start(name, "w3")
        for name in WAITS.values():
            self.turn_off(self.first[name])
        for name in WAITS.values():
            vpc.wait(lambda name=name: not self.known(self.first[name]), 30, "세션이 끝난 것을 아는 것")
        self.tower.py(WAITER, json.dumps([[self.issue[w], self.issue[n]] for n, w in WAITS.items()]))

    def bench(self):
        """작업대에서 w1 에만 있는 폴더의 브랜치를 지웠다 되살리고 민다. 미는 도중 답을 잃으면 모른다로 서고, 다시 보기가 가린다."""
        w1, at = self.w["w1"], f"/gitbench/api/{SOLO}/"

        def git(*args):
            return w1.run(["git", "-C", vpc.HOME + "/git/solo", *args], check=False).stdout.strip()

        def ask(act, want=200, **form):
            code, text = self.post(at + act, **form)
            assert code == want, (act, code, text)
            return json.loads(text)

        def look(what):
            code, text = self.get(at + what)
            assert code == 200, (what, code, text)
            return json.loads(text)
        vpc.wait(lambda: '"w:solo@w1"' in self.get("/gitbench/api/repos")[1], 40, "작업대에 w1 의 폴더가 서는 것")
        old, main = git("rev-parse", "old"), git("rev-parse", "main")
        assert look("delete-preview?branch=refs%2Fheads%2Fold")["canDelete"]
        assert ask("delete-branch", branch="refs/heads/old", expectSha=old)["ok"] and not git("rev-parse", "-q", "--verify", "refs/heads/old")
        assert [(d["name"], d["sha"]) for d in look("deleted")["deleted"]] == [("old", old)]
        assert ask("restore-branch", name="old", sha=old)["ok"] and git("rev-parse", "refs/heads/old") == old
        assert look("push-preview?branch=refs%2Fheads%2Fold")["sha"] == old

        self.hold("w1", "push")
        got = []
        t = threading.Thread(target=lambda: got.append(self.post(at + "push", branch="refs/heads/main", expectSha=main)), daemon=True)
        t.start()
        self.at("w1", "push")
        self.cut()
        self.go("w1", "push")
        t.join(60)
        assert got and got[0][0] == 504, got
        lost = json.loads(got[0][1])
        assert lost["far"] == "unsure" and "됐는지 모른다" in lost["error"] and look("unsure")["unsure"]["id"] == lost["unsure"]["id"], lost
        assert ask("push", 409, branch="refs/heads/main", expectSha=main)["far"] == "unsure"
        self.join()
        seen = vpc.wait(lambda: (r := ask("look", id=lost["unsure"]["id"]))["state"] != "running" and r, 40, "다시 보기가 가리는 것")
        assert seen["state"] == "answered" and seen["body"]["ok"] and look("unsure")["unsure"] is None, seen
        assert w1.read("fake/push").split() == ["x"] and w1.run("git -C bare/solo.git rev-parse main").stdout.strip() == main

    def first_big(self):
        """느린 회선으로 큰 저장소를 처음 받는 동안에도 w4 의 DB 문장이 밀리지 않는다."""
        w4 = self.w["w4"]
        self.tower.run("mkdir -p git/big && cd git/big && git init -q && echo 1 > a && git add a && git commit -q -m 첫")
        top = w4.path("git/big")
        repos.subprocess.run(["git", "clone", "-q", "--no-hardlinks", self.tower.path("git/big"), top], check=True, env=GIT_ENV, timeout=60)
        with open(top + "/blob", "wb") as f:
            f.write(os.urandom(BIG))
        w4.run("cd git/big && git checkout -q -b heavy && git add blob && git commit -q -m 큰것", timeout=120)
        tip = w4.run("git -C git/big rev-parse heavy").stdout.strip()
        self.narrow.rate = RATE
        try:
            asks = w4.spawn(w4.py_argv(ASKS), "asks")
            vpc.wait(lambda: "물음" in asks.text(), 20, "w4 가 묻기 시작하는 것")
            t, pace = time.monotonic(), vpc.Pace()
            self.tower.py("import repos, tracker\nc = tracker.connect()\nrepos.add(c, 'big', github='', base='main')\nrepos.bind(c, 'big', 'local', sys.argv[1])\nrepos.probe(c, 'big')",
                          vpc.HOME + "/git/big")
            vpc.wait(lambda: self.tower.run(["git", "-C", "git/big", "rev-parse", "-q", "--verify", "refs/pc/w4/heads/heavy"], check=False).stdout.strip() == tip,
                     90, "큰 브랜치를 받는 것")
            took = time.monotonic() - t
            w4.write("fake/enough", "")
            asks.wait(20)
        finally:
            self.narrow.rate = 0
        rows = sorted(json.loads(asks.text().splitlines()[-1]))
        self.told["big"] = {"sec": round(took, 1), "asks": len(rows), "mid": round(rows[len(rows) // 2], 3), "p99": round(rows[len(rows) * 99 // 100], 3), "max": round(rows[-1], 3)}
        assert took > BIG / RATE * 0.8, self.told["big"]          # 정말 느린 길로 왔다
        assert pace.within(rows[-1], 1) and pace.within(rows[len(rows) * 99 // 100], 0.3), self.told["big"]

    def three(self):
        """집을 w1 로 옮긴다. w1, w2(손댄 것이 남은 워크트리), 관제소 PC 의 브랜치가 차례로 w1 에서 게이트를 지나 원격에 오른다."""
        assert "proj 의 집: tower" in self.move()[1]
        self.to("w1")
        assert "proj 의 집: w1 — 이어져 있다" in self.move()[1]
        told = self.told["three"] = {}
        for i, (name, n) in enumerate((("one", "w1"), ("two", "w2"), ("three", "tower"))):
            loose = "커밋 안 한 w2 의 일" if n == "w2" else ""
            job = self.hub_fork(name, name + ".py", "관제소의 일") if n == "tower" else self.fork(name, name + ".py", f"{n} 의 일", n, loose)
            self.hold()
            rid = self.ask(job)
            self.at()
            t = time.monotonic()
            self.see(f"/merge/{rid}/log", "시작", "기다림 1")
            assert "판정" not in self.see(f"/merge/{rid}/log", "기다림 3")      # 도는 동안 자란다
            grew = round(time.monotonic() - t, 1)
            assert self.mreq(job["branch"])["state"] == "running" and self.see("/merge", job["branch"])
            if loose:                                   # 산 세션의 것은 어디서나 남긴다. 끝난 세션이 두고 간 것은 백업하고 치운다
                self.finish(job["s"])
                job["s"] = None
            self.go()
            t = time.monotonic()
            self.until(job["branch"], "merged")
            told[n] = {"log": grew, "land": round(time.monotonic() - t, 1), "follow": self.ashore(job)}
            assert "판정 : 초록" in self.see(f"/merge/{rid}/log", "판정") and self.git("tower", "show", f"main:{job['file']}")
            if name in WAITS:
                self.woke(name)
            self.cleared(job, loose)
            assert (self.gates("w1"), self.gates("tower")) == (i + 1, 0)

    def busy(self):
        """머지가 도는 동안은 집을 못 옮긴다. 끝나면 관제소 PC 로 돌아오고 다음 머지는 거기서 돈다."""
        self.to("w1")
        job = self.fork("busy", "busy.py", "도는 동안")
        self.hold()
        self.ask(job)
        self.at()
        rc, said = self.move("tower")
        assert rc and "머지" in said and "뒤 다시 한다" in said, (rc, said)
        self.told["busy"] = said
        assert "지금은 못 옮긴다" in self.move()[1] and "proj 의 집: w1" in self.move()[1]
        self.go()
        self.until(job["branch"], "merged")
        self.ashore(job)
        self.to("tower")
        self.finish(job["s"])
        was, main = self.gates("w1"), self.git("w1", "rev-parse", "main")
        job = self.fork("hub", "hub.py", "돌아온 뒤")
        self.ask(job)
        self.until(job["branch"], "merged")
        vpc.wait(lambda: self.fell(job["tip"]) == 1, 30, "원격에 오르는 것")
        assert (self.gates("w1"), self.gates("tower")) == (was, 1) and self.git("w1", "rev-parse", "main") == main
        self.cleared(job)
        self.to("w1")
        assert self.git("w1", "rev-parse", "main") == self.git("tower", "rev-parse", "main")

    def stop(self):
        """w1 이 끊기면 그 저장소만 까닭을 말하며 서고 딴 저장소의 머지는 오른다. 이어지면 다음 점검에 이어서 간다."""
        self.to("w1")
        job, far = self.fork("stop", "stop.py", "끊긴 동안"), self.hub_fork("other", "other.py", "딴 저장소", "other")
        self.cut()
        self.ask(job)
        self.see("/merge", "닿지 않아 머지가 섰다")
        assert "닿지 않아 머지가 섰다" in self.said, self.said
        self.ask(far)
        self.until(far["branch"], "merged")
        assert "닿지 않아" not in self.said, self.said
        self.worker("--tick")
        assert self.mreq(job["branch"])["state"] == "approved" and not self.fell(job["tip"]) and self.fell(far["tip"], "other") == 1
        self.join()
        self.settle(job, 40)
        self.ashore(job)
        # 안 민 커밋을 세다 진 까닭은 60초 기억한다(`fetchstate`) — 머지가 선 것이 아니다
        vpc.wait(lambda: not re.search("(?<!fetch 실패: w1 [가이] )닿지 않아 머지가 섰다", self.get("/merge")[1]), 20, "화면에서 섰다는 말이 걷히는 것")
        self.cleared(job)

    def _torn(self, name, where, tear, heal):
        """w1 이 `where`(PC, 자리)에 선 때 `tear` 로 끊고 `heal` 로 잇는다 — 꼭 한 번 오르고, 실패로 안 서고, 뒷일도 한 번이다."""
        self.to("w1")
        job = self.fork(name, name + ".py", f"{name} 의 일")
        self.hold(*where)
        self.ask(job)
        self.at(*where)
        t = time.monotonic()
        tear()
        self.go(*where)
        time.sleep(8)                                   # 워커가 끊긴 채로 제 걸음을 간다
        cut = self.mreq(job["branch"])
        heal()
        seen = self.settle(job)
        self.told.setdefault("torn", {})[name] = {"cut": [cut["state"], cut["detail"]], "seen": seen, "sec": round(time.monotonic() - t, 1)}
        self.ashore(job, 30)
        self.worker("--tick")                           # 끊긴 사이에 미뤄 둔 깨우기는 점검이 한다
        if name in WAITS:
            self.woke(name)
        self.cleared(job)
        assert self.fell(job["tip"]) == 1

    def mid(self):
        self._torn("mid", ("w1", "gate"), self.cut, self.join)

    def land(self):
        self._torn("land", ("w1", "land"), self.cut, self.join)

    def push(self):
        self._torn("push", ("tower", "push"), self.cut, self.join)

    def mute(self):
        """망이 말없이 죽는다 — 끊긴 줄을 아무도 바로 모른다."""
        def heal():
            vpc.wait(lambda: self.link["w1"].row()["state"] != self.linked, 90, "말없이 죽은 것을 아는 것")
            self.join()
        self._torn("mute", ("w1", "gate"), self.lab.wires["w1"].silence, heal)

    def red(self):
        """w1 의 게이트가 빨강이면 수리 세션이 원천인 w2 에 뜬다. 고쳐 다시 부탁하면 정지가 풀리고 오른다."""
        self.to("w1")
        job = self.fork("red", "red.py", "# 빨강")
        rid = self.ask(job)
        self.until(job["branch"], "failed")
        name = f"merge-{rid}-{job['branch']}"

        def born(n):
            return [x for x in self.fake(n, "starts") if x["name"] == name]
        got = vpc.wait(lambda: self.mended(job["iid"], lambda: born("w2")), 60, "w2 에 수리 세션이 뜨는 것")
        assert len(got) == 1 and not born("w1") and not born("tower"), got
        ref = re.search(r"`git merge (refs/pc/\S+)`", got[0]["text"])
        assert ref and self.git("w2", "rev-parse", ref[1]) == self.git("w1", "rev-parse", "main"), got[0]["text"]
        fix = {"iid": job["iid"], "sid": got[0]["sid"], "bg": got[0]["sid"][:8], "pid": got[0]["pid"]}
        vpc.wait(lambda: self.send(fix["iid"], fix["sid"], "고쳐라")[0] == 200, 20, "수리 세션에 말이 닿는 것")
        out = self.sh("w2", f"test \"$(pwd)\" = {job['top']} && echo '# 초록' > red.py && git commit -q -a -m 고친다 && git rev-parse HEAD", s=fix)["out"]
        job = {**job, "s": fix, "tip": out.split()[-1]}
        self.ask(job)
        self.until(job["branch"], "merged")
        self.ashore(job)
        assert len(born("w2")) == 1
        self.cleared(job)

    def pair(self):
        """줄을 켜면 기다리던 둘(w2 와 관제소 PC 의 것)이 w1 에서 한 게이트로 함께 오른다."""
        self.to("w1")
        jobs = [self.fork("pair1", "pair1.py", "묶음 하나"), self.hub_fork("pair2", "pair2.py", "묶음 둘")]
        was = self.gates("w1"), self.gates("tower")
        self.tower.py("import defaults, tracker\nc = tracker.connect()\ndefaults.put(c, 'line.on', '1')\nc.commit()")
        t = time.monotonic()
        for job in jobs:
            self.ask(job)
        for job in jobs:
            self.until(job["branch"], "merged", 200)
        self.told["pair_sec"] = round(time.monotonic() - t, 1)
        for job in jobs:
            self.ashore(job)
        assert (self.gates("w1"), self.gates("tower")) == (was[0] + 1, was[1])
        for job in jobs:
            self.cleared(job)

    def once(self):
        """모든 장면 뒤에 — 기다리던 이슈는 저마다 한 번만 깼고, 치운 것도 한 번씩이다."""
        self.worker("--tick")
        self.idle()
        for name in WAITS:
            self.woke(name, 1)
        for name in ISSUES:
            said = [x for x in self.rows(self.issue[name])["logs"] if "RESTORE.md" in x]
            assert len(said) <= 1, said


SCENES = (("equip",), ("sleepers", "bench", "first_big"), ("three",), ("busy",), ("stop",), ("mid",), ("land",), ("push",), ("mute",), ("red",), ("pair",), ("once",))
FREE = ("sleepers", "three", "busy", "stop", "mid", "land", "push", "mute", "red", "pair")       # 져도 다음 장면이 돈다 — 저마다 제 이슈다
SHOWN = {"three": ("one", "two", "three"), "busy": ("busy", "hub"), "stop": ("stop", "other"), "pair": ("pair1", "pair2"),
         **{n: (n,) for n in ("mid", "land", "push", "mute", "red")}}


def _play():
    if why := vpc.missing():
        return {"skip": why}
    got, told, tails, picked = {}, {}, "", os.environ.get("VPC_HOME_ONLY", "").split()
    with vpc.Lab(sweep=True) as lab:
        box, t0 = [], time.monotonic()
        for names in (("setup",), *SCENES):
            if picked and names[0] not in ("setup", "equip") and not {*names} & {*picked}:
                continue
            got.update(lab.together({n: (lambda: box.append(Stage(lab))) if n == "setup" else getattr(box[0], n) for n in names}))
            told["+".join(names)] = round(time.monotonic() - t0, 1)
            if home := box and box[0].at_home():
                got[names[0]] += f"관제소 PC 에 이슈의 세션이 떴다 — {home}"
            if any(got[n] for n in names):
                tails = lab.tails()
                if names[0] not in FREE:
                    break
                got[names[0]] += box[0].why(names[0]) + lab.together({"mend": box[0].mend})["mend"]
        told = {**(box[0].told if box else {}), "marks": told, "load": os.getloadavg()[0]}
        if any(got.values()) and box:
            tails += "\n── 다리의 상태\n" + "\n".join(json.dumps(b.row(), ensure_ascii=False) for b in box[0].link.values())
    print("작업자가 집인 저장소:", json.dumps(told, ensure_ascii=False))
    if out := os.environ.get("VPC_HOME_OUT"):
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"bad": got, "told": told, "tails": tails}, f, ensure_ascii=False)
    return {"bad": got, "tails": tails, "told": told}


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    got = vpc.once(tmp_path_factory, "home", _play)
    if "skip" in got:
        pytest.skip(f"가상 PC 를 못 세운다 — {got['skip']}")

    def check(*names):
        bad = [f"[{n}]\n{got['bad'][n]}" for n in ("setup", "equip", *names) if got["bad"].get(n)]
        if bad:
            pytest.fail("\n".join(bad) + "\n" + json.dumps(got["told"], ensure_ascii=False) + "\n" + got["tails"], pytrace=False)
        assert all(n in got["bad"] for n in names), "앞 장면이 져서 안 돌았다"
    return check


def test_branches_of_three_pcs_land_at_the_home_and_the_hub_sees_it(play):
    play("sleepers", "three")


def test_the_home_does_not_move_while_a_merge_runs_and_comes_back_after(play):
    play("busy")


def test_a_cut_home_stops_only_its_own_repository(play):
    play("stop")


@pytest.mark.parametrize("name", ["mid", "land", "push", "mute"])
def test_a_home_lost_in_the_middle_lands_once_and_its_aftermath_happens_once(play, name):
    play(name, "once")


def test_the_repair_of_a_red_gate_starts_at_the_source(play):
    play("red")


def test_two_waiting_branches_land_with_one_gate(play):
    play("pair")


def test_the_bench_writes_a_folder_of_a_worker_and_settles_what_it_lost(play):
    play("bench")


def test_a_first_big_receive_does_not_hold_the_door(play):
    play("first_big")
