"""작업자 PC 의 저장소를 관제소에서 읽는 것을 가상 PC 다섯에서 운영의 명령 그대로 본다(이슈 #20676 판 5 할 일 7). 틀은 `tests/vpc/`, 세션을
띄우고 말을 거는 손은 `test_vpc_launch.Stage` 다.

관제소 PC(tower)의 `~/git/proj` 를 작업자가 복제해 같은 자리에 둔다. w4 에는 처음에 없다. 원격은 관제소의 `~/git/remote.git` 이고 작업자에는 그 자리가
없다. 저장소에 머지 게이트의 선언(`.watchdog/repo.toml`)과 명령(`gate.sh`)이 들어 있어 머지의 장면도 이 무대에 선다.

**브랜치가 섰나는 화면이 아니라 관제소의 ref 에서 먼저 본다.** `/code` 는 없는 브랜치를 물으면 그 자리에서 받아 와, 화면으로 재면 다리가 저절로
모으는지를 못 본다. 두 PC 가 루프백을 함께 써서 같은 포트는 작업자가 `127.0.0.2`, 관제소가 `127.0.0.1` 에서 듣는다."""
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse

import pytest

import test_vpc_launch as launch
import vpc
from vpc.stage import TOKEN, free_port

PROJ, WORKERS = launch.PROJ, launch.WORKERS
HAVE = WORKERS[:3]                      # 저장소가 있는 작업자
REMOTE = vpc.HOME + "/git/remote.git"
BIN = f"{vpc.HOME}/{launch.TOP}/code/bin"
MERGES = ("landed", "stale", "away", "clash", "after")      # 머지 장면의 이슈 — 장면과 이름이 같다
STAND_SEC = 10                          # 합격선 1: 커밋이 관제소에 서기까지
SNAP_SEC = 200                          # 떠 두기는 90초마다다
GIT_ENV = {"PATH": vpc.ENV["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
# 뜨는 순간의 기준 브랜치를 적고 뜬다 — 세션이 보는 것이 그것이다
CLAUDE = (f'#!/bin/sh\ncase " $* " in *" --bg "*) mkdir -p {vpc.HOME}/fake; git -C {PROJ} rev-parse refs/heads/main >> {vpc.HOME}/fake/base;; esac\n'
          f'exec {vpc.PYTHON} {vpc.CODE}/tests/vpc/fakecli.py "$@"\n')
REPO = '''schema = 1
[repo]
base = "main"
[gate]
cmd = ["sh", "gate.sh"]
marks = ["판정 : 초록"]
timeout = 120
[push]
how = "direct"
window = false
after_merge = true
'''
GATE = '''echo 시작 "$(git rev-parse HEAD)"
: > "$HOME/fake/at-gate"
while [ -e "$HOME/fake/hold-gate" ]; do sleep 0.05; done
grep -rq 빨강 --include='*.py' . && { echo "판정 : 빨강"; exit 1; }
echo "판정 : 초록"
'''


def _quote(text):
    return urllib.parse.quote(text, safe="")


def _plain(page):
    return " ".join(re.sub(r"(?s)<(script|style|svg|nav).*?</\1>|<[^>]+>", " ", page).split())


class Stage(launch.Stage):
    def __init__(self, lab):
        self.lab, self.told, self.link, self.first = lab, {}, {}, {}
        self.tower = lab.pc("tower")
        self.w = {n: lab.pc(n) for n in WORKERS}
        self.repo()
        self.issue = self.seed()
        self.linked = self.tower.py("import pclink\nprint(pclink.LINKED)")
        self.site(launch.DEAD_URL)
        self.tower.write(".watchdog/site.toml", f'[code]\nrepos = ["{PROJ}"]\n', append=True)       # 관전과 코드 화면이 여는 저장소
        with open(os.path.join(vpc.WD, "pcagent.py"), encoding="utf-8") as f:
            agent = f.read()
        for pc in (self.tower, *self.w.values()):
            pc.write(".local/bin/claude", CLAUDE, mode=0o755)
            self.own(pc, pc is self.tower)
        for pc in self.w.values():
            pc.start_sshd()
            pc.write(launch.TOP + "/pcagent.py", agent, 0o755)
            lab.wire(self.tower, pc, permitopen=None, agent=f"{vpc.HOME}/{launch.TOP}/pcagent.py")
        self.tower.spawn([vpc.PYTHON, vpc.CODE + "/dbdoor.py", "serve"], "door")
        self.code = self.prepare(vpc.CODE)
        self.start_console()

    def seed(self):
        """등록한 저장소는 재고 나서야(신뢰와 선언) 화면과 머지 큐에 선다."""
        got = super().seed()
        self.tower.py("import config, repos, tracker\nrepos.probe(tracker.connect(), 'proj')\nassert config.merge_repo('proj')['gate'], config.MERGE_REPOS")
        return {**got, **dict(zip(MERGES, json.loads(self.tower.py(
            "import defaults, json, tracker\nc = tracker.connect()\ndefaults.put(c, 'launch.mode', 'do')\nc.commit()\n"
            "print(json.dumps([tracker.create(c, t, size='M', tags='repo:proj') for t in sys.argv[1:]]))",
            *(f"머지 이슈 {n}" for n in MERGES)))))}

    def repo(self):
        """관제소의 저장소와 그 원격을 짓고 w4 만 빼고 복제한다."""
        for pc in (self.tower, *self.w.values()):
            pc.write(".gitconfig", f"[user]\n\tname = {pc.name}\n\temail = {pc.name}@example.invalid\n[init]\n\tdefaultBranch = main\n")
            pc.write(".claude.json", json.dumps({"projects": {PROJ: {"hasTrustDialogAccepted": True}}}))
        for rel, text in (("a.py", "print('첫')\n"), (".gitignore", "out/\n.claude/\n"), (".watchdog/repo.toml", REPO), ("gate.sh", GATE)):
            self.tower.write("git/proj/" + rel, text, 0o644)
        self.tower.run("cd git/proj && git init -q && git add . && git commit -q -m 첫 && git clone -q --bare . ../remote.git "
                       "&& git remote add origin ~/git/remote.git && git fetch -q")
        for n in HAVE:
            self.clone(n)

    def clone(self, n, *how):
        """관제소의 저장소를 그 PC 의 같은 자리에 복제한다. 홈은 바깥에서 그냥 폴더다."""
        top = self.w[n].path("git/proj")
        os.makedirs(os.path.dirname(top), exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", *how, "-b", "main", self.tower.path("git/proj"), top], check=True, env=GIT_ENV, timeout=60)
        subprocess.run(["git", "-C", top, "remote", "set-url", "origin", REMOTE], check=True, env=GIT_ENV, timeout=60)

    # 묻기

    def git(self, n, *args, check=True):
        pc = self.tower if n == "tower" else self.w[n]
        return pc.run(["git", "-C", PROJ, *args], check=check).stdout.strip()

    def refs(self, *under):
        """관제소의 ref → `{이름: sha}`."""
        return {r: s for s, _, r in (ln.partition(" ") for ln in self.git("tower", "for-each-ref", "--format=%(objectname) %(refname)", *under).splitlines())}

    def page(self, path):
        """→ (코드, 본문과 그 글). 코드 화면은 낱말마다 색을 입혀 본문에서는 문장이 갈린다."""
        code, page = self.get(path)
        return code, page + "\n" + _plain(page)

    def see(self, path, *marks, sec=STAND_SEC, code=200):
        """그 화면에 글이 모두 설 때까지 → 본문과, 거기서 사람이 읽는 글."""
        last = []

        def ok():
            last[:] = self.page(path)
            return last[0] == code and all(m in last[1] for m in marks)
        try:
            vpc.wait(ok, sec, f"{path} 에 {marks}")
        except AssertionError as e:
            raise AssertionError(f"{e}\n{last[0]} {_plain(last[1])[-2500:]}") from None
        return last[1]

    # 하기

    def start(self, name, n):
        """이슈 `name` 의 세션을 `n` 에 띄운다."""
        iid = self.issue[name]
        code, page = self.launch(iid, pc=n)
        assert code == 302, (n, code, page)
        s = vpc.wait(lambda: self.starts(iid), 10, f"{n} 에 세션이 뜨는 것")
        assert len(s) == len(self.starts(iid, n)) == 1
        self.first[name] = {"iid": iid, "sid": s[0]["sid"], "bg": s[0]["sid"][:8], "pid": s[0]["pid"]}
        return self.first[name]

    def sh(self, n, cmd, s=None):
        """그 PC 의 세션이 셸 한 줄을 돌린다 → 장부의 줄."""
        was = len(self.fake(n, "ran"))
        self.tell(n, ">>sh " + cmd, s=s)
        row = vpc.wait(lambda: self.fake(n, "ran")[was:], 40, f"{n} 의 세션이 도는 것: {cmd[:80]}")[0]
        assert row["rc"] == 0, f"{cmd}\n{row['rc']} {row['out']}"
        return row

    def grow(self, n, branch, name, text):
        """세션이 `branch` 의 워크트리를 만들어 파일 하나를 커밋하고, `a.py` 는 고치기만 한다 → (끝 sha, 커밋한 때)."""
        top = f"{PROJ}/.claude/worktrees/{branch}"
        row = self.sh(n, f"git worktree add -q -b {branch} {top} && cd {top} && echo '{text}' > {name} && git add {name} && git commit -q -m '{text}' "
                         f"&& echo '커밋 안 한 {text}' >> a.py && git rev-parse HEAD")
        return row["out"].split()[-1], row["t"]

    # 장면

    def equip(self):
        for n in WORKERS:
            self.link[n] = self.lab.bridge(self.tower, n, feed=True, errand=True)
        for n in WORKERS:
            if n in HAVE:
                self.coded(n, self.code)
            vpc.wait(lambda n=n: self.link[n].row().get("code", {}).get("at") == self.code, 120, f"{n} 의 코드")
            vpc.wait(lambda n=n: self.link[n].row()["far"].get("up"), 30, f"{n} 의 창구")
        assert not self.w["w4"].exists("git/proj")

    def follows(self):
        """w1 — 세션이 커밋한 브랜치가 10초 안에 선다. 관제소에 있던 같은 이름의 브랜치, 기준 브랜치, `origin/*` 는 그대로다."""
        self.git("tower", "branch", "same", "main")
        self.tower.run("cd git/proj && git update-ref refs/heads/same $(git commit-tree 'main^{tree}' -p main -m '관제소의 것')")
        s, was, pace = self.start("w1", "w1"), self.refs("refs/heads", "refs/remotes"), vpc.Pace()
        self.mine = branch = f"i{s['iid']}-far"
        tip, t = self.grow("w1", branch, "new.py", "작업자의 첫 커밋")
        vpc.wait(lambda: self.refs("refs/heads").get("refs/heads/" + branch) == tip, 60, "w1 의 브랜치가 관제소에 서는 것")
        took = self.told["stand_sec"] = {"ref": round(time.monotonic() - t, 1)}
        at = f"/code/proj/{branch}"
        for k, path, mark in (("file", at + "/blob/new.py", "작업자의 첫 커밋"), ("log", at + "/log/new.py", "작업자의 첫 커밋"),
                              ("live", f"/live/w1%3A{branch}", "커밋 안 한 작업자의 첫 커밋"), ("list", "/live", f"/live/w1%3A{branch}")):
            self.see(path, mark)
            took[k] = round(time.monotonic() - t, 1)
        assert pace.within(max(took.values()), STAND_SEC), took
        assert "커밋 안 한 작업자의 첫 커밋" in self.page(at + "/blob/a.py")[1]        # `/code` 도 그 PC 의 작업 트리를 겹친다
        self.sh("w1", f"cd {PROJ}/.claude/worktrees/{branch} && {BIN}/issue-commit {s['iid']}")
        self.see(f"/issues/{s['iid']}", tip[:7], "작업자의 첫 커밋")

        other, t = self.grow("w1", "same", "mine.py", "작업자의 같은 이름")
        ref = "refs/pc/w1/heads/same"
        vpc.wait(lambda: self.refs(ref).get(ref) == other, 60, "같은 이름의 브랜치를 받는 것")
        took["same"] = round(time.monotonic() - t, 1)
        now = {r: x for r, x in self.refs("refs/heads", "refs/remotes").items() if r != f"refs/heads/i{self.issue['w3']}-far"}     # 나란한 장면의 것
        assert now == {**was, "refs/heads/" + branch: tip}, (was, now)
        self.see(f"/code/proj/{_quote(ref)}/blob/mine.py", "작업자의 같은 이름")
        assert "작업자의 같은 이름" not in self.page("/code/proj/same/blob/mine.py")[1]
        assert "same" in vpc.wait(lambda: self.link["w1"].row()["gather"]["proj"]["kept"], 10, "안 옮긴 까닭")

        tip, t = (row := self.sh("w1", f"cd {PROJ}/.claude/worktrees/{branch} && git commit -q --amend -m 다시 && git rev-parse HEAD"))["out"].split()[-1], row["t"]
        vpc.wait(lambda: self.refs("refs/heads")["refs/heads/" + branch] == tip, 60, "고쳐 쓴 커밋을 따라가는 것")
        took["amend"] = round(time.monotonic() - t, 1)
        assert pace.within(max(took.values()), STAND_SEC), took

    def show(self, n, *words):
        """그 PC 에서 `show` 를 친다 → 등록한 것의 콘솔 안 주소."""
        if n == "tower":
            out = self.tower.run([vpc.PYTHON, vpc.CODE + "/bin/show", *words], env=self.door()).stdout
        else:
            out = self.sh(n, f"{BIN}/show {' '.join(words)}")["out"]
        return "/show/" + re.search(r"/show/(\S+)", out)[1]

    def door(self):
        return {"WATCHDOG_OPS": f"http://127.0.0.1:{self.port}", "WATCHDOG_TOKEN": TOKEN}

    def shown(self):
        """w2 — 세션이 등록한 폴더와 포트와 저장소 밖 파일이 열린다. 관제소에 같은 경로, 같은 포트가 있어도 그것이 아니다."""
        w2, port = self.w["w2"], free_port()
        self.start("w2", "w2")
        for pc in (self.tower, w2):
            for rel in ("git/proj/out/site/index.html", "git/proj/out/app/index.html", "Documents/note.txt"):
                pc.write(rel, f"<p>{pc.name} 의 {rel}</p>\n", 0o644)
        for pc, ip in ((self.tower, "127.0.0.1"), (w2, "127.0.0.2")):
            pc.spawn(["sh", "-c", f"cd {PROJ}/out/app && exec {vpc.PYTHON} -m http.server {port} --bind {ip}"], "app")
        vpc.wait(lambda: str(port) in w2.run("ss -ltn", check=False).stdout, 20, "두 서버")

        folder, app = self.show("w2", f"{PROJ}/out/site"), self.show("w2", f"http://127.0.0.2:{port}/")
        self.told["show"] = [folder, app]
        assert "w2 의 git/proj/out/site" in self.see(folder, "의 git/proj/out/site")
        assert "w2 의 git/proj/out/app" in self.see(app, "의 git/proj/out/app")
        here = self.show("tower", f"{PROJ}/out/site")                    # 같은 경로가 두 PC 에 따로 등록된다
        assert here != folder and "tower 의 git/proj/out/site" in self.see(here, "의 git/proj/out/site")
        assert "w2 의 git/proj/out/site" in self.get(folder)[1]
        assert "w2 의 Documents" in self.see("/f/documents/note.txt?pc=w2", "의 Documents")
        assert "tower 의 Documents" in self.see("/f/documents/note.txt", "의 Documents")

        w2.run(["pkill", "-f", f"http.server {port}"])
        code, page = vpc.wait(lambda: (got := self.get(app))[0] != 200 and got, 20, "꺼진 서버를 아는 것")
        assert "의 git/proj/out/app" not in page and "w2" in _plain(page), (code, _plain(page)[-800:])

    def snapped(self):
        """w3 — 세션의 워크트리를 만들고 커밋 안 한 변경이 떠질 때까지 기다린다. 끊는 것은 다음 장면이다."""
        s = self.start("w3", "w3")
        self.cutb = f"i{s['iid']}-far"
        self.grow("w3", self.cutb, "kept.py", "끊기기 전의 커밋")
        t = time.monotonic()
        vpc.wait(lambda: any("커밋 안 한 끊기기 전의 커밋" in self.git("tower", "show", f"{r}:a.py", check=False) for r in self.refs("refs/wip/w3")),
                 SNAP_SEC, "w3 의 떠 둔 것이 관제소에 서는 것")
        self.told["snap_sec"] = round(time.monotonic() - t, 1)

    def pages(self):
        """w1 의 화면들에서 사람이 보는 글. 시각이 흐르는 것은 뺀다."""
        at = f"/live/w1%3A{self.mine}"
        return {p: self.see(p, m) and re.findall(r'data-lvfp="([^"]+)"', self.get(p)[1]) for p, m in (
            (at, "커밋 안 한 작업자의 첫 커밋"), (at + "/f/new.py", "작업자의 첫 커밋"), (f"/code/proj/{self.mine}/blob/new.py", "작업자의 첫 커밋"))}

    def cut(self):
        """w3 를 말없이 끊는다. 목록과 화면은 떠 둔 것과 그 시각으로 서고, 다른 PC 의 화면은 그대로다. 이어지면 스스로 따라간다."""
        w3, wire, at = self.w["w3"], self.lab.wires["w3"], f"/live/w3%3A{self.cutb}"
        top, was = f"{PROJ}/.claude/worktrees/{self.cutb}", self.pages()
        self.see(at, "커밋 안 한 끊기기 전의 커밋")
        wire.silence()
        vpc.wait(lambda: self.link["w3"].row()["state"] != self.linked, 40, "다리가 끊긴 것을 아는 것")
        w3.run(f"cd {top} && echo 끊긴 동안의 줄 >> kept.py && git commit -q -a -m '끊긴 동안의 커밋' && echo 끊긴 동안 고친 것 >> kept.py")
        tip = self.git("w3", "rev-parse", "refs/heads/" + self.cutb)

        slow, pace = {}, vpc.Pace()
        for path, marks in {"/live": [f"/live/w3%3A{self.cutb}", f"/live/w1%3A{self.mine}"], at: ["에 떠 둔 것", "커밋 안 한 끊기기 전의 커밋"],
                            f"/code/proj/{self.cutb}/blob/kept.py": ["끊기기 전의 커밋"], "/sessions/list": [self.first["w3"]["bg"]],
                            f"/issues/{self.first['w3']['iid']}": ["w3"]}.items():
            t = time.monotonic()
            page = self.see(path, *marks)
            slow[path] = round(time.monotonic() - t, 1)
            assert "끊긴 동안" not in page and "바뀐 파일이 없다" not in page, (path, _plain(page)[-1500:])
        self.told["cut_page_sec"] = slow
        assert pace.within(max(slow.values()), STAND_SEC), slow
        assert re.search(r"\d\d:\d\d에 떠 둔 것", _plain(self.get(at)[1]))
        assert self.pages() == was

        t = time.monotonic()
        wire.restore()
        vpc.wait(lambda: self.refs("refs/heads").get("refs/heads/" + self.cutb) == tip, 90, "이어진 뒤 끊긴 동안의 커밋이 서는 것")
        self.told["back_sec"] = round(time.monotonic() - t, 1)
        assert "에 떠 둔 것" not in self.see(at, "끊긴 동안 고친 것", sec=30)

    def moved(self):
        """관제소의 기준 브랜치가 움직인 뒤 띄우면 `claude` 가 뜨기 전에 그 PC 의 기준 브랜치가 같아진다. 저장소가 없는 w4 에는 명령 하나로 놓는다."""
        w1, w4 = self.w["w1"], self.w["w4"]
        self.tower.run("cd git/proj && echo 2 > b.py && git add b.py && git commit -q -m 둘째")
        tip, bases = self.git("tower", "rev-parse", "main"), self.based("w1")
        self.start("window", "w1")
        assert w1.read("fake/base").split()[-1] == tip == self.git("w1", "rev-parse", "main") and w1.exists("git/proj/b.py")
        assert self.git("w1", "status", "--porcelain") == ""
        assert len(self.based("w1")) == len(bases) + 1 and self.based("w1")[-1]["state"] == "done", self.based("w1")

        code, page = self.launch(self.issue["held"], pc="w4")
        assert code == 409 and not w4.read("fake/base") and not self.starts(self.issue["held"]), (code, page)
        said = self.tower.run([vpc.PYTHON, vpc.CODE + "/bin/pc", "repo", "proj", "w4"], env=self.door()).stdout
        self.told["placed"] = said
        assert self.git("w4", "rev-parse", "main") == tip and self.git("w4", "status", "--porcelain") == "", said
        assert self.git("w4", "config", "remote.origin.url") == REMOTE and w4.exists("git/proj/b.py")
        vpc.wait(lambda: PROJ in json.loads(self.tower.read(".watchdog/mirror/w4/live.json") or "{}").get("trust", ()), 40, "w4 가 폴더를 알리는 것")
        self.start("held", "w4")
        assert w4.read("fake/base").split() == [tip]

    def based(self, n):
        """그 PC 의 장부에 있는 `base` 부탁, 먼저 한 것부터."""
        at = self.w[n].path(".watchdog/run/errands")
        rows = [json.loads(self.w[n].read(f".watchdog/run/errands/{f}") or "{}") for f in os.listdir(at) if f.endswith(".json")]
        return sorted((r for r in rows if r.get("name") == "base"), key=lambda r: r["at"])

    def replaced(self):
        """w2 가 저장소를 `main` 만으로 다시 복제한다. 거기만 있던 브랜치는 관제소의 `refs/pc/w2/gone/` 에 남는다."""
        w2, s = self.w["w2"], self.first["w2"]
        branch = f"i{s['iid']}-far"
        tips = {branch: self.grow("w2", branch, "only.py", "여기만 있는 커밋")[0]}
        self.sh("w2", "git branch old/idea main && git update-ref refs/heads/old/idea $(git commit-tree 'main^{tree}' -p main -m 생각)")
        tips["old/idea"] = self.git("w2", "rev-parse", "refs/heads/old/idea")
        vpc.wait(lambda: all(self.refs("refs/pc/w2/heads").get("refs/pc/w2/heads/" + b) == x for b, x in tips.items()), 30, "두 브랜치를 받는 것")
        vpc.wait(lambda: self.refs("refs/heads").get("refs/heads/" + branch) == tips[branch], STAND_SEC, "받은 브랜치를 옮기는 것")     # 받은 다음 걸음이다
        self.turn_off(s)
        vpc.wait(lambda: not self.alive("w2", s), 20, "w2 의 세션이 끝나는 것")
        shutil.rmtree(w2.path("git/proj"))
        self.clone("w2", "--single-branch")

        def kept():
            gone = {r.split("/", 5)[5]: x for r, x in self.refs("refs/pc/w2/gone").items()}
            return all(gone.get("heads/" + b) == x for b, x in tips.items()) and gone
        t = time.monotonic()
        vpc.wait(kept, 90, "없어진 브랜치가 남겨지는 것")
        self.told["gone_sec"] = round(time.monotonic() - t, 1)
        vpc.wait(lambda: not [r for r in self.refs("refs/heads", "refs/pc/w2/heads") if r.endswith(tuple(tips))], STAND_SEC, "없어진 이름을 걷는 것")
        assert "여기만 있는 커밋" in self.git("tower", "show", tips[branch] + ":only.py")
        said = []

        def told():
            said[:] = [self.tower.run([vpc.PYTHON, vpc.CODE + "/bin/pc-link", "status"], check=False).stdout]
            return "없어져 남겨 둔 것" in said[0] and "old/idea" in said[0]
        try:
            vpc.wait(told, STAND_SEC, "`pc-link status` 가 남겨 둔 것을 말하는 것")
        except AssertionError as e:
            raise AssertionError(f"{e}\n{said[0]}") from None

    # 머지 — 요청은 w1 의 세션이 명령으로 하고, 워커는 콘솔이 떼어 띄운 딴 프로세스다. 5분 타이머의 차례는 `tick` 이 대신한다

    def fork(self, name, file, text):
        """이슈 `name` 의 세션이 w1 에서 깨끗한 커밋 하나를 만든다 → (세션, 브랜치, 워크트리, 끝)."""
        self.idle()
        s = self.start(name, "w1")
        branch = f"i{s['iid']}-{name}"
        top = f"{PROJ}/.claude/worktrees/{branch}"
        row = self.sh("w1", f"git worktree add -q -b {branch} {top} && cd {top} && echo '{text}' > {file} && git add {file} && git commit -q -m '{text}' "
                            "&& git rev-parse HEAD", s=s)
        vpc.wait(lambda: f'"{branch}"' in self.tower.read(".watchdog/mirror/w1/trees.json"), 20, "새 워크트리가 w1 의 목록에 실리는 것")
        vpc.wait(lambda: self.known(s), 20, "관제소가 그 세션을 아는 것")
        # 기준 브랜치를 담은 브랜치는 게이트를 건너뛴다 — 도는 것을 보려면 앞서 있어야 한다
        self.tower.run(f"cd git/proj && echo 1 > hub-{name}.txt && git add hub-{name}.txt && git commit -q -m '관제소의 {name}'")
        return s, branch, top, row["out"].split()[-1]

    def request(self, s, branch, top, *more):
        """세션이 제 워크트리에서 머지를 부탁한다 → 요청 번호."""
        words = " ".join((branch, "--green '바꾼 곳의 시험 통과'", *more))
        self.sh("w1", f"cd {top} && {BIN}/merge-request {s['iid']} {words}", s=s)
        return self.mreq(branch)["id"]

    def mreq(self, branch):
        return json.loads(self.tower.py("import json, tracker\nprint(json.dumps(dict(tracker.connect_ro().execute('SELECT * FROM merge_request WHERE branch=? "
                                        "ORDER BY id DESC', (sys.argv[1],)).fetchone() or {})))", branch))

    def until(self, branch, state, sec=60):
        """그 브랜치의 마지막 요청이 `state` 가 될 때까지 → 그 행."""
        try:
            return vpc.wait(lambda: (r := self.mreq(branch)).get("state") == state and r, sec, f"{branch} 가 {state}")
        except AssertionError as e:
            raise AssertionError(f"{e}\n{self.mreq(branch)}\n── 워커\n{self.tower.read('.watchdog/merge-worker.log')[-3000:]}") from None

    def lost(self, branch):
        """게이트가 두 번 진 요청이 떨어질 때까지 → 그 행. 첫 빨강은 줄로 돌아가고 5분 점검이 집의 워커를 깨워 다시 돈다(이슈 #20837)."""
        vpc.wait(lambda: self.mreq(branch).get("again"), 60, f"{branch} 가 한 번 지고 다시 줄에 서는 것")
        assert self.mreq(branch)["state"] != "failed"
        self.worker("--tick")
        return self.until(branch, "failed")

    def why(self, name):
        """진 장면의 이슈에 남은 말 — 요청, 로그, 알림, 워커의 말."""
        iid = self.issue[name]
        told = self.tower.py("import tracker\nfor r in tracker.connect_ro().execute('SELECT title, body FROM notification WHERE issue_id=? ORDER BY id', "
                             "(sys.argv[1],)): print('[알림]', r[0], '—', r[1])", iid)
        return "\n".join([f"── {name} 의 이슈", *self.rows(iid)["logs"], told, str(self.mreq(f"i{iid}-{name}")), self.tower.read(".watchdog/merge-worker.log")[-3000:]])

    def worker(self, *how):
        """머지 워커를 운영의 명령 그대로 돌린다 → 그 말. 앞의 워커가 저장소의 잠금을 놓기 전이면 새 워커는 그냥 나가니 기다린다."""
        self.idle()
        return self.tower.run([vpc.PYTHON, vpc.CODE + "/merge_worker.py", *how],
                              env={"WATCHDOG_PLUGINS": "", "PYTHONPYCACHEPREFIX": vpc.HOME + "/.cache/pyc"}).stdout

    def mended(self, iid, born):
        """수리 세션이 떴나. 부탁한 세션이 아직 일하는 중에 지면 머지 워커가 수리를 보류하고 5분 점검이 다시 띄운다 — 그때는 그 점검을 부른다."""
        if not born() and any("[머지 수리 보류]" in x for x in self.rows(iid)["logs"]):
            self.worker("--tick")
        return born()

    def idle(self):
        vpc.wait(lambda: self.tower.run(["pgrep", "-f", "merge_worker.py --"], check=False).returncode == 1, 60, "앞의 머지 워커가 끝나는 것")

    def hold(self):
        """다음 게이트가 도는 도중에 선다."""
        if self.tower.exists("fake/at-gate"):
            os.unlink(self.tower.path("fake/at-gate"))
        self.tower.write("fake/hold-gate", "")

    def at_gate(self):
        vpc.wait(lambda: self.tower.exists("fake/at-gate"), 60, "관제소에서 게이트가 도는 것")
        assert not self.w["w1"].exists("fake/at-gate")

    def go(self):
        os.unlink(self.tower.path("fake/hold-gate"))

    def finish(self, s):
        """세션을 끄고 관제소가 그것을 알 때까지 — 산 세션의 워크트리는 안 치운다."""
        self.turn_off(s)
        vpc.wait(lambda: not self.known(s), 30, "세션이 끝난 것을 아는 것")

    def known(self, s):
        """관제소의 산 세션 목록에 있나."""
        return s["bg"] in self.tower.py("import sessguard\nprint([r['bg'] for r in sessguard.registry_rows()])")

    def on_main(self, tip):
        """`tip` 이 관제소의 기준 브랜치와 원격에 들었나."""
        main = self.git("tower", "rev-parse", "main")
        vpc.wait(lambda: self.git("tower", "ls-remote", "origin", "refs/heads/main").split()[:1] == [main], 30, "원격에 오르는 것")
        assert self.tower.run(["git", "-C", PROJ, "merge-base", "--is-ancestor", tip, main], check=False).returncode == 0, (tip, main)

    def tidied(self, s, branch, top, sec=60):
        """w1 의 워크트리가 백업되고 치워졌고 이슈의 로그가 백업이 w1 에 있다고 말한다."""
        def gone():
            return not self.w["w1"].exists(os.path.relpath(top, vpc.HOME)) and [x for x in self.rows(s["iid"])["logs"] if branch in x and "RESTORE.md" in x]
        try:
            said = vpc.wait(gone, sec, f"w1 의 {branch} 를 치우는 것")
        except AssertionError as e:
            raise AssertionError(f"{e}\n" + "\n".join(self.rows(s["iid"])["logs"])) from None
        at = re.search(rf"w1 의 {re.escape(vpc.HOME)}/(\S+/RESTORE\.md)", said[-1])
        assert at and self.w["w1"].exists(at[1]) and not self.tower.exists(at[1]), said
        assert top not in self.git("w1", "worktree", "list")

    def landed(self):
        """w1 의 브랜치가 관제소에서 게이트를 지나 관제소의 기준 브랜치와 원격에 오른다. 관제소의 같은 이름 워크트리는 손댄 채 그대로다."""
        branch = f"i{self.issue['landed']}-landed"
        top = f"{PROJ}/.claude/worktrees/{branch}"
        # w1 의 것보다 먼저 만든다 — 뒤에 만들면 다리가 그 이름을 관제소에 먼저 세워 「이미 있다」로 진다
        self.tower.run(f"cd git/proj && git worktree add -q -b {branch} {top} main && cd {top} && echo 관제소의 딴 일 > hub.py && git add hub.py "
                       "&& git commit -q -m '관제소의 딴 일' && echo 커밋 안 한 관제소의 일 >> hub.py")
        mine = self.git("tower", "-C", top, "rev-parse", "HEAD")
        s, *same, tip = self.fork("landed", "landed.py", "w1 의 일")
        assert same == [branch, top]
        self.hold()
        t = time.monotonic()
        self.request(s, branch, top)
        self.at_gate()
        self.told["merge_sec"] = {"gate": round(time.monotonic() - t, 1)}
        self.finish(s)
        t = time.monotonic()
        self.go()
        self.until(branch, "merged")
        self.told["merge_sec"]["land"] = round(time.monotonic() - t, 1)
        self.on_main(tip)
        assert self.git("tower", "show", "main:landed.py") == "w1 의 일" and "hub.py" not in self.git("tower", "ls-tree", "--name-only", "main")
        self.tidied(s, branch, top)
        self.told["merge_sec"]["tidy"] = round(time.monotonic() - t, 1)
        assert self.git("tower", "-C", top, "rev-parse", "HEAD") == self.git("tower", "rev-parse", "refs/heads/" + branch) == mine
        assert self.git("tower", "-C", top, "status", "--porcelain") == "M hub.py"
        assert "커밋 안 한 관제소의 일" in self.tower.read(os.path.relpath(top, vpc.HOME) + "/hub.py")

    def stale(self):
        """게이트가 도는 사이 w1 이 커밋을 더 하면 올리지 않는다. 다음 차례가 새 끝을 재서 올리고, 산 세션의 워크트리는 끝난 뒤의 훑기가 치운다."""
        s, branch, top, _tip = self.fork("stale", "stale.py", "재던 것")
        self.hold()
        self.request(s, branch, top)
        self.at_gate()
        main = self.git("tower", "rev-parse", "main")
        tip = self.sh("w1", f"cd {top} && echo 더한 것 >> stale.py && git commit -q -a -m '더한 커밋' && git rev-parse HEAD", s=s)["out"].split()[-1]
        self.go()
        row = self.until(branch, "approved")
        assert "움직였다" in row["detail"] and self.git("tower", "rev-parse", "main") == main, row
        self.worker("--tick")
        self.until(branch, "merged")
        self.on_main(tip)
        assert "더한 것" in self.git("tower", "show", "main:stale.py")
        assert self.w["w1"].exists(os.path.relpath(top, vpc.HOME)), "산 세션의 워크트리를 치웠다"
        self.finish(s)
        self.worker("--tick")
        self.tidied(s, branch, top)

    def away(self):
        """게이트가 초록인데 올리기 전에 w1 이 끊기면 까닭에 w1 을 대고 세운다. 몇 번을 다시 집어도 안 세고, 이어진 뒤의 차례에 오른다."""
        s, branch, top, tip = self.fork("away", "away.py", "끊기기 전의 일")
        self.hold()
        self.request(s, branch, top)
        self.at_gate()
        main, wire = self.git("tower", "rev-parse", "main"), self.lab.wires["w1"]
        wire.cut()
        vpc.wait(lambda: self.link["w1"].row()["state"] != self.linked, 40, "다리가 끊긴 것을 아는 것")
        self.go()
        said = [self.until(branch, "approved")["detail"]]
        for _ in range(4):                                  # 세는 보류는 셋에서 실패로 내린다
            self.worker("--drain", "--repo", "proj")
            row = self.mreq(branch)
            assert row["state"] == "approved", row
            said.append(row["detail"])
        self.told["away"] = said
        assert all(x.startswith("w1 에 닿지 않아") and "보류(" not in x for x in said), said
        assert self.git("tower", "rev-parse", "main") == main
        wire.restore()
        self.link["w1"].until(self.linked)
        vpc.wait(lambda: self.link["w1"].row()["far"].get("up"), 30, "w1 의 창구")
        # 창구가 서도 산 목록은 끊기기 전 것이다. 새것이 올 때까지 끄기는 거절된다
        vpc.wait(lambda: not self.tower.py("import sessguard\nprint(sessguard.lost_why('w1'))"), 30, "w1 의 산 목록이 새것인 것")
        self.finish(s)
        self.worker("--tick")
        self.until(branch, "merged")
        self.on_main(tip)
        self.tidied(s, branch, top)

    def clash(self):
        """충돌하면 수리 세션이 w1 의 그 워크트리에 뜬다. 발사문이 대는 기준 브랜치가 거기 있고, 그것으로 풀어 다시 올리면 오른다."""
        s, branch, top, _tip = self.fork("clash", "a.py", "작업자의 a")
        self.tower.run("cd git/proj && echo 관제소의 a > a.py && git commit -q -a -m '관제소의 a'")
        main = self.git("tower", "rev-parse", "main")
        rid = self.request(s, branch, top, "--anyway")     # 등록이 이 충돌을 먼저 알아본다
        assert "충돌" in self.until(branch, "failed")["detail"]
        name = f"merge-{rid}-{branch}"

        def born(n):
            return [x for x in self.fake(n, "starts") if x["name"] == name]
        got = vpc.wait(lambda: self.mended(s["iid"], lambda: born("w1")), 60, "w1 에 수리 세션이 뜨는 것")
        assert len(got) == 1 and not born("tower") and "{wd_" not in got[0]["text"], got
        ref = re.search(r"`git merge (refs/pc/\S+)`", got[0]["text"])
        assert ref and self.git("w1", "rev-parse", ref[1]) == main, got[0]["text"]
        fix = {"iid": s["iid"], "sid": got[0]["sid"], "bg": got[0]["sid"][:8], "pid": got[0]["pid"]}
        # 수리의 회차에는 세션 번호가 없고 콘솔은 산 목록을 8초 기억한다 — 갓 뜬 세션에 보낸 글은 그동안 「이 이슈의 세션이 아니다」다
        vpc.wait(lambda: self.send(fix["iid"], fix["sid"], "고쳐라")[0] == 200, 20, "수리 세션에 말이 닿는 것")
        self.sh("w1", f"test \"$(pwd)\" = {top} && {{ git merge -q {ref[1]} || true; }} && printf '관제소의 a\\n작업자의 a\\n' > a.py && git commit -q -a -m 푼다", s=fix)
        self.request(fix, branch, top)
        self.until(branch, "merged")
        self.on_main(self.git("w1", "rev-parse", "refs/heads/" + branch))
        assert self.git("tower", "show", "main:a.py") == "관제소의 a\n작업자의 a"
        self.finish(fix)
        self.worker("--tick")
        self.tidied(s, branch, top)

    def after(self):
        """머지한 것이 든 기준 브랜치로 w2 의 세션이 뜬다."""
        tip = self.git("tower", "rev-parse", "main")
        assert "landed.py" in self.git("tower", "ls-tree", "--name-only", tip)
        self.start("after", "w2")
        assert self.w["w2"].read("fake/base").split()[-1] == tip == self.git("w2", "rev-parse", "main")


SCENES = (("equip",), ("follows", "shown", "snapped"), ("cut",), ("moved", "replaced"), *((n,) for n in MERGES))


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
                if names[0] not in MERGES:
                    break
                got[names[0]] += box[0].why(names[0])       # 머지의 장면은 저마다 제 이슈와 브랜치라 앞이 져도 돈다
        told = {**(box[0].told if box else {}), "marks": told, "load": os.getloadavg()[0]}
        if any(got.values()) and box:
            tails += "\n── 다리의 상태\n" + "\n".join(json.dumps(b.row(), ensure_ascii=False) for b in box[0].link.values())
    print("작업자의 저장소:", json.dumps(told, ensure_ascii=False))
    if out := os.environ.get("VPC_REPOS_OUT"):
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"bad": got, "told": told, "tails": tails}, f, ensure_ascii=False)
    return {"bad": got, "tails": tails, "told": told}


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    got = vpc.once(tmp_path_factory, "repos", _play)
    if "skip" in got:
        pytest.skip(f"가상 PC 를 못 세운다 — {got['skip']}")

    def check(*names):
        bad = [f"[{n}]\n{got['bad'][n]}" for n in ("setup", *names) if got["bad"].get(n)]
        if bad:
            pytest.fail("\n".join(bad) + "\n" + json.dumps(got["told"], ensure_ascii=False) + "\n" + got["tails"], pytrace=False)
        assert all(n in got["bad"] for n in names), "앞 장면이 져서 안 돌았다"
    return check


def test_a_commit_on_a_worker_stands_on_the_hub_within_ten_seconds_and_overwrites_nothing(play):
    play("equip", "follows")


def test_what_a_worker_shows_opens_and_the_same_path_and_port_of_the_hub_do_not(play):
    play("shown")


def test_a_cut_worker_stands_as_last_seen_and_follows_again_by_itself(play):
    play("snapped", "cut")


def test_the_base_branch_is_the_same_before_a_session_starts_and_a_new_worker_gets_the_repository(play):
    play("moved")


def test_branches_lost_by_a_new_clone_are_kept(play):
    play("replaced")


def test_a_worker_branch_lands_on_the_hub_and_only_its_own_worktree_is_cleared(play):
    play("landed", "after")


def test_a_branch_that_moved_or_a_worker_that_left_during_the_gate_is_held_and_lands_later(play):
    play("stale", "away")


def test_the_repair_of_a_conflict_starts_on_the_worker_and_lands(play):
    play("clash")
