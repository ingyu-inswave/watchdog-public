"""관제소를 옮기는 장면의 몸통(이슈 #20676 판 8). 쓰는 시험은 `tests/test_vpc_seat.py` 다.

다른 장면과 다른 것 셋이다.

- **PC 마다 제 망을 가진다**(`vpc.PC` 의 `net`). 직접 주소 `ADDR` 은 `tower` 에만 있어, 옮긴 뒤 앞문이 정말 필요하다. 원격(GitHub 의 자리)은 넷째 PC 에 있어
  관제소가 꺼져도 산다.
- **관제소가 유닛 파일로 돈다.** 배포 사본은 `~/console-app`, 코드의 원본은 `/mnt/wd` 다. 가짜 `systemctl` 은 `/usr/bin/systemctl` 자리에 얹혀 ssh 로 들어온 것에도 보인다.
- **ssh 가 두 가지다.** 관제소의 열쇠(`id_watchdog_pc`)는 강제 명령에 묶였고, 사람의 열쇠(`id_ed25519`)는 셸이 열린다. `/etc/ssh` 도 PC 마다 제 것이라 호스트 키의 줄을
  제품이 스스로 놓는다.

`hub` 는 지금 관제소인 PC 이고 앞선 장면들의 손(`tower`)도 이것을 본다."""
import contextlib
import hashlib
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import threading
import time

import config
import test_vpc_home as home
import test_vpc_repos as repos
import vpc
from test_vpc_launch import TOP
from test_vpc_repos import PROJ
from vpc import moving, stage

ADDR, PORT, GIT_PORT = "192.0.2.1", 8097, 9418
URL = f"https://{ADDR}:{PORT}"
BASE = "w2"                                  # 옮기는 장면에 안 끼는 작업자
FAKES = ("systemctl", "systemd-run", "loginctl")
PATH = f"{vpc.HOME}/.local/bin:{vpc.ENV['PATH']}"
DEPLOY = '''#!/bin/sh
# 관제소의 배포와 같은 꼴로 배포 사본을 바꾸고 콘솔을 다시 띄운다
echo "$(git rev-parse HEAD)" >> ~/fake/deploys
: > ~/fake/at-deploy
while [ -e ~/fake/hold-deploy ]; do sleep 0.05; done
cp version.txt ~/console-app/.shipped.new && mv ~/console-app/.shipped.new ~/console-app/shipped.txt
systemctl --user restart console.service
date +%s.%N >> ~/fake/deployed
echo 배포했다
'''
PAGE = config.PREVIEW_DOC_ROOT + "/hello.html"
REPO = repos.REPO + '[deploy]\ncmd = ["./deploy.sh"]\ntimeout = 300\n'


def shot(lab):
    """장면이 볼 나무, 가짜 명령, 인증서 — 한 벌에 한 번 짓는다."""
    d = os.path.join(lab.dir, "over")
    os.makedirs(d + "/certs")
    for name in FAKES:
        with open(f"{d}/{name}", "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\nexec {vpc.PYTHON} {vpc.CODE}/tests/vpc/units.py {name} "$@"\n')
        os.chmod(f"{d}/{name}", 0o755)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2", "-subj", "/CN=vpc", "-addext",
                    f"subjectAltName=IP:{ADDR}", "-keyout", d + "/console.key", "-out", d + "/console.crt"], check=True, capture_output=True)
    shutil.copy(d + "/console.crt", d + "/certs/ca-certificates.crt")
    name = subprocess.run(["openssl", "x509", "-hash", "-noout", "-in", d + "/console.crt"], check=True, capture_output=True, text=True).stdout.strip()
    shutil.copy(d + "/console.crt", f"{d}/certs/{name}.0")
    return d


class Direct(vpc.Line):
    """작업자가 관제소의 직접 주소에 바로 닿는 길(사내망). 있는 동안 그 주소가 `frm` 에도 붙으니 다 보면 `off` 로 뗀다."""

    def __init__(self, frm, to):
        super().__init__(frm, to, PORT, PORT)

    def ends(self):
        return self.near.listen(PORT, ADDR)

    def reach(self):
        return self.to.dial(PORT, ADDR)

    def off(self):
        self.shut()
        self.near.forget()


class Seats(moving.Moving, home.Stage):
    """`tower`(직접 주소를 가진 관제소), `w1`(옮겨 갈 작업자), `w2`(다른 작업자)."""
    WORKERS = ("w1", BASE)
    PATH = {"PATH": PATH}

    def __init__(self, lab):
        self.lab, self.told, self.link, self.first, self.lines, self.said, self.issue = lab, {}, {}, {}, {}, "", {}
        self.face = "tower", ADDR                   # 화면을 여는 PC 와 거기서의 주소
        self.over = shot(lab)
        wd, vpc.WD = vpc.WD, moving.short(os.path.join(lab.dir, "wd"))
        try:
            self.build(lab)
        finally:
            vpc.WD = wd

    def build(self, lab):
        self.box = {n: self.pc_on(n) for n in ("tower", *self.WORKERS)}
        self.hub, self.w = "tower", {n: self.box[n] for n in self.WORKERS}
        self.git_pc = lab.pc("github", net="")
        for a in self.box:
            self.wire(a, "github", GIT_PORT, GIT_PORT)
        self.roads()
        self.repo()
        self.issue = self.seed()
        self.linked = self.tower.py("import pclink\nprint(pclink.LINKED)")
        self.site()
        for n, pc in self.box.items():
            pc.write(".local/bin/claude", home.repos.CLAUDE, mode=0o755)
            self.own(pc, n == "tower")
            self.manned(pc)
        self.install()
        self.code = self.prepare(vpc.HOME + "/console-app")
        self.start_console()

    @staticmethod
    def show(did, seen):
        """사람이 읽는 한 줄 — 무엇을 했고 무엇이 보였나. 견준 것이 맞은 뒤에만 적는다."""
        print(f"  · {did} → {seen}", flush=True)

    # PC 와 길

    def pc_on(self, n):
        etc = os.path.join(self.lab.dir, "etc-" + n)
        os.makedirs(etc)
        pc = self.lab.pc(n, net=ADDR if n == "tower" else "", over={**{f"/usr/bin/{x}": f"{self.over}/{x}" for x in FAKES}, "/etc/ssl/certs": self.over + "/certs",
                                                                  "/etc/ssh": etc})
        with open(etc + "/ssh_host_ed25519_key.pub", "w", encoding="ascii") as f:
            f.write(pc.host_key() + "\n")
        self.powered(pc)
        return pc

    def again(self, n):
        """꺼진 PC 를 다시 켠다. 길은 그 PC 에서 나가는 것만 되살린다(듣던 소켓이 그 망과 함께 사라졌다)."""
        pc = self.box[n]
        pc.boot()
        if pc.exists(".watchdog/run/owner-asked.json"):         # 켤 때마다 바뀌는 커널의 부팅 번호를 가상 PC 는 이 기계의 것으로 쓴다. 물었다는 표시를 앞 부팅의 것으로 둔다
            pc.write(".watchdog/run/owner-asked.json", json.dumps({**json.loads(pc.read(".watchdog/run/owner-asked.json")), "boot": "앞의 부팅"}))
        self.powered(pc)
        for (a, _b), line in self.lines.items():
            if a == n:
                line.cut()
                line.restore()
        return pc

    def units_up(self, n):
        """켜 둔 유닛들이 뜬다 — linger 가 켜진 사용자의 systemd 가 부팅 때 하는 일."""
        got = self.box[n].run([vpc.PYTHON, vpc.CODE + "/tests/vpc/units.py", "boot"], env=self.PATH).stdout
        self.said += got
        return got

    def powered(self, pc):
        """PC 를 켜면 있는 것 — ssh 의 문과 사용자 systemd 의 자리."""
        pc.run('d="/run/user/$(id -u)"; mkdir -p "$d/systemd" && touch "$d/systemd/private" "$d/bus"')
        pc.start_sshd()

    def wire(self, a, b, port=0, near=0):
        """`a` 의 루프백 포트 → `b` 의 포트(0 이면 ssh)."""
        line = vpc.Line(self.box[a], self.git_pc if b == "github" else self.box[b], port, near)
        self.lines[a, b] = self.lab.wires[f"{a}>{b}"] = line
        return line

    def roads(self):
        """사람의 ssh: tower 는 w1 과 w2 로, w1 은 tower 와 w2 로 간다. 관제소의 열쇠는 작업자에만 놓여 있다."""
        self.tower.write(".ssh/id_watchdog_pc", "")
        os.unlink(self.tower.path(".ssh/id_watchdog_pc"))
        key = self.tower._keygen(".ssh/id_watchdog_pc")
        forced = self.tower.py("import pcs\nprint(pcs._key_line(sys.argv[1]))", key)
        with open(os.path.join(vpc.WD, "pcagent.py"), encoding="utf-8") as f:
            agent = f.read()
        for a, b in (*(("tower", n) for n in self.WORKERS), *(("w1", n) for n in self.box if n != "w1")):
            line = self.wire(a, b, near=2200 + [*self.box].index(b))          # 어느 PC 에서나 같은 이름이 같은 주소로 풀린다
            self.box[a].write(".ssh/config", f"Host {b}\n  HostName 127.0.0.1\n  Port {line.port}\n  HostKeyAlias {b}\n  IdentityFile ~/.ssh/id_ed25519\n", append=True)
            if a == "tower":
                self.box[a].write(".ssh/known_hosts", f"{b} {self.box[b].host_key()}\n", append=True)
        for n in self.WORKERS:
            self.box[n].write(TOP + "/pcagent.py", agent, 0o755)
            self.box[n].write(".ssh/authorized_keys", forced + "\n")
        self.box["w1"].write(".ssh/authorized_keys", self.tower.key() + "\n", append=True)
        self.tower.write(".ssh/authorized_keys", self.box["w1"].key() + "\n")

    @property
    def tower(self):
        """지금의 관제소 — 앞선 장면들의 손이 이 이름으로 부른다."""
        return self.box[self.hub]

    def pc(self, n):
        return self.box[n]

    # 관제소

    def repo(self):
        self.remote = f"git://127.0.0.1:{GIT_PORT}/"
        g = self.git_pc
        for name in ("proj", "ship"):
            for rel, text in (("a.py", "print('첫')\n"), (".gitignore", "out/\n.claude/\n"), (".watchdog/repo.toml", REPO if name == "ship" else repos.REPO), ("gate.sh", home.GATE),
                              ("deploy.sh", DEPLOY), ("version.txt", "0\n"), (PAGE, "<p>미리보기 쪽</p>\n")):
                g.write(f"{name}/{rel}", text, 0o755 if rel == "deploy.sh" else 0o644)
            g.run(f"cd {name} && git init -q -b main && git config user.name g && git config user.email g@example.invalid && git add . && git commit -q -m 첫 "
                  f"&& mkdir -p ~/bare && git clone -q --bare . ~/bare/{name}.git")
        g.spawn(["git", "daemon", "--reuseaddr", "--listen=127.0.0.1", f"--port={GIT_PORT}", f"--base-path={vpc.HOME}/bare", "--export-all", "--enable=receive-pack"], "remote")
        neutral = self.tower.py("import config\nprint(config.NEUTRAL_DIR)")         # 저장소 없는 이슈가 뜨는 폴더. 사람이 PC 마다 한 번 신뢰한다
        for n, pc in self.box.items():
            pc.write(".gitconfig", f"[user]\n\tname = {n}\n\temail = {n}@example.invalid\n[init]\n\tdefaultBranch = main\n")
            pc.write(".claude.json", json.dumps({"projects": {p: {"hasTrustDialogAccepted": True} for p in (f"{vpc.HOME}/git/proj", f"{vpc.HOME}/git/ship", neutral)}}))
            pc.write("fake/gates", "")
            vpc.wait(lambda pc=pc: pc.run(f"mkdir -p git && rm -rf git/proj && git clone -q {self.remote}proj.git git/proj", check=False).returncode == 0, 20, "원격이 서는 것")
        self.tower.run(f"git clone -q {self.remote}ship.git git/ship")

    def seed(self):
        self.tower.py(
            "import config, defaults, pcs, repos, tracker\nc = tracker.connect()\ndefaults.put(c, 'talk.hold_s', '0')\ndefaults.put(c, 'launch.mode', 'do')\nc.commit()\n"
            "pcs.add(c, pcs.validate({'name': 'tower', 'ssh': 'local', 'jobs': 'session', 'on_mode': 'always', 'slots': '1', 'session_slots': '4', 'rank': '1'}), 0)\n"
            "for n in sys.argv[1].split(): pcs.add(c, pcs.validate({'name': n, 'ssh': n, 'jobs': 'session', 'on_mode': 'always', 'slots': '0', 'session_slots': '4', 'rank': '9'}), 0)\n"
            "for r in ('proj', 'ship'):\n    repos.add(c, r, github='', base='main')\n    repos.bind(c, r, 'local', os.path.expanduser('~/git/' + r))\n    repos.probe(c, r)\n"
            "assert config.merge_repo('ship')['gate'], config.MERGE_REPOS", " ".join(self.WORKERS))
        return {}

    def new(self, name, tags="repo:proj"):
        """이슈 하나 → 번호."""
        self.issue[name] = int(self.tower.py("import tracker\nprint(tracker.create(tracker.connect(), sys.argv[1], size='M', tags=sys.argv[2]))", f"가상 이슈 {name}", tags))
        return self.issue[name]

    def site(self):
        t = self.tower
        t.write(".watchdog/token", stage.TOKEN)
        t.run("mkdir -p ~/.watchdog/tls")
        for n in ("console.crt", "console.key"):
            with open(f"{self.over}/{n}", encoding="ascii") as f:
                t.write(".watchdog/tls/" + n, f.read())
        t.write(".watchdog/site.toml", f'[console]\nbind = "{ADDR}"\nport = {PORT}\nurl = "{URL}"\n[claude]\nrun_ssh = "local"\n[paths]\ndeploy_dir = "~/console-app"\n'
                                       f'cli_bin = "{vpc.CODE}/bin"\n[code]\nrepos = ["{PROJ}"]\n[plugins]\nenabled = []\n')

    def install(self):
        """배포 사본과 유닛 파일."""
        top = self.tower.path("console-app")
        subprocess.run(["cp", "-al", "--", vpc.WD, top], check=True)          # 같은 파일 시스템이라 붙여 둔다. 고치는 쪽은 새로 써서 바꾼다
        shutil.rmtree(top + "/tests")
        self.tower.write("console-app/shipped.txt", "0\n", 0o644)
        self.tower.py("import json, os, seat\nd = os.path.expanduser('~/.config/systemd/user')\nos.makedirs(d, exist_ok=True)\n"
                      "for n, t in seat.unit_texts().items(): open(os.path.join(d, n), 'w').write(t)")

    def start_console(self):
        t = time.monotonic()
        self.ctl("tower", "enable", "--now", *(n for n in self.unit_files("tower") if n.endswith(".timer") or n == "console.service"))
        self.up()
        return time.monotonic() - t

    def unit_files(self, n):
        d = self.box[n].path(".config/systemd/user")
        return sorted(x for x in os.listdir(d) if os.path.isfile(os.path.join(d, x))) if os.path.isdir(d) else []

    def ctl(self, n, *args, check=True):
        return self.box[n].run(["systemctl", "--user", *args], env=self.PATH, check=check, timeout=120).stdout.strip()

    def up(self, sec=90):
        def ok():
            with contextlib.suppress(OSError, http.client.HTTPException):
                return self.get("/issues")[0] == 200
        try:
            vpc.wait(ok, sec, "직접 주소로 화면이 열리는 것")
        except AssertionError as e:
            raise AssertionError(f"{e}\n{self.unit_log(self.hub, 'console')}") from None

    def unit_log(self, n, unit, size=3000):
        return self.box[n].read(f"fake/units/{unit}.log")[-size:]

    # 묻기 — 브라우저는 늘 직접 주소로 간다. 옮긴 뒤에는 그것이 앞문이다

    def conn(self, port=PORT, tls=True, timeout=60):
        s = self.box[self.face[0]].dial(port, self.face[1])
        s.settimeout(timeout)
        if tls:
            s = ssl.create_default_context(cafile=self.over + "/console.crt").wrap_socket(s, server_hostname=ADDR)
        c = http.client.HTTPConnection(ADDR, port, timeout=timeout)
        c.sock = s
        return c

    def _ask(self, method, path, body=None, head=(), **how):
        c = self.conn(**how)
        try:
            c.request(method, path, body, {"User-Agent": "HeadlessChrome vpc", **dict(head)})
            r = c.getresponse()
            self.where = r.getheader("Location") or ""
            return r.status, r.read().decode("utf-8", "replace")
        finally:
            c.close()

    def fake(self, n, name, **want):
        rows = [json.loads(ln) for ln in self.box[n].read("fake/" + name).splitlines(True) if ln.endswith("\n")]
        return [r for r in rows if all(r.get(k) == v for k, v in want.items())]

    def starts(self, iid, n=""):
        return [r for w in ([n] if n else self.box) for r in self.fake(w, "starts", how="launch") if f"#{iid} " in r["name"]]

    def books(self):
        return {n: moving.calls.read(pc.read("fake/tools")) for n, pc in self.box.items()}

    def alive(self, n, s):
        d = self.box[n].path(".claude/sessions")
        return any(json.loads(self.box[n].read(f".claude/sessions/{f}") or "{}").get("sessionId") == s["sid"] for f in (os.listdir(d) if os.path.isdir(d) else ()) if f.endswith(".json"))

    def beats(self, n, name):
        return len(self.box[n].read(f"fake/loop.{name}").splitlines())

    def git(self, n, *args, check=True, repo="proj"):
        return self.box[n].run(["git", "-C", f"{vpc.HOME}/git/{repo}", *args], check=check).stdout.strip()

    def units(self, n=""):
        d = self.box[n or self.hub].path("fake/units")
        return sorted(x for x in (os.listdir(d) if os.path.isdir(d) else ()) if not x.endswith(".log"))

    def hold(self, n, what="gate"):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.box[n].path("fake/at-" + what))
        self.box[n].write("fake/hold-" + what, "")

    def at(self, n, what="gate"):
        vpc.wait(lambda: self.box[n].exists("fake/at-" + what), 60, f"{n} 의 {what} 에 서는 것")

    def go(self, n, what="gate"):
        os.unlink(self.box[n].path("fake/hold-" + what))

    # 갖추기

    def equip(self):
        said = self.tower.py("import pclink, tracker\nprint(pclink.tend(tracker.connect))", env=self.PATH, timeout=120)
        self.link = {n: moving.Link(self.tower, n) for n in self.WORKERS}
        for n, b in self.link.items():
            try:
                b.until(self.linked.strip(), sec=90)
            except AssertionError as e:
                raise AssertionError(f"{e}\n{said}\n{b.text()[-1500:]}") from None
            self.coded(n, self.code)
        self.checking(lambda: self.ready(), 150, "작업자들이 proj 를 받는 것")

    def ready(self):
        """관제소 밖의 PC 들이 갖출 것을 다 갖췄고 `proj` 의 세션을 받나."""
        got = json.loads(self.tower.py("import json, pcready\nprint(json.dumps({n: [pcready.takes(n, 'proj'), pcready.state(n)] for n in sys.argv[1:]}))", *(n for n in self.box if n != self.hub)))
        self.told["ready"] = {n: (t[1], s["why"], [i.get("label") for i in s.get("items") or () if i.get("level") == "block"]) for n, (t, s) in got.items() if not t[0] or not s["ok"]}
        return not self.told["ready"]

    def check(self):
        p = self.tower.run([vpc.PYTHON, f"{vpc.HOME}/console-app/tick.py"], env=self.PATH, check=False, timeout=240)
        self.said += p.stdout
        assert p.returncode == 0, p.stdout[-3000:]
        self.said += self.tower.run([vpc.PYTHON, f"{vpc.HOME}/console-app/merge_worker.py", "--tick"], env=self.PATH, check=False, timeout=240).stdout
        return p.stdout

    def turn(self):
        return self.tower.run([vpc.PYTHON, f"{vpc.HOME}/console-app/batch.py"], env=self.PATH, timeout=240).stdout

    # 옮기기

    def cmd(self, n, *words, sec=900, check=None):
        """`bin/console-move …` 를 그 PC 에서 사람이 친다 → (코드, 말)."""
        p = self.box[n].run([vpc.PYTHON, vpc.CODE + "/bin/console-move", *words], env=self.PATH, check=False, timeout=sec)
        self.said += f"\n$ {n}: console-move {' '.join(words)}\n{p.stdout}"
        if check is not None:
            assert p.returncode == check, (p.returncode, p.stdout[-4000:], self.logs())
        return p.returncode, p.stdout

    def logs(self):
        """진 까닭을 볼 때 — 두 PC 의 콘솔과 다리의 끝."""
        return "\n".join(f"── {n}/{u}\n{self.unit_log(n, u, 1200)}" for n in ("tower", "w1") for u in
                         sorted({x.removesuffix(".log") for x in os.listdir(self.box[n].path("fake/units"))} if self.box[n].exists("fake/units") else ()) if u.startswith(("console", "watchdog-")))

    def ledger(self, n):
        return json.loads(self.box[n].read(".watchdog/move/state.json") or "{}")

    def owner(self, n):
        return json.loads(self.box[n].read(".watchdog/owner.json"))

    def now_at(self, n):
        """관제소가 `n` 이다 — 앞으로의 손이 거기를 본다."""
        assert [self.owner(x)["here"] for x in ("tower", "w1")] == [n == "tower", n == "w1"], [self.owner(x) for x in ("tower", "w1")]
        self.hub = n
        self.link = {x: moving.Link(self.tower, x) for x in self.box if x != n}

    def dump(self, n, *tables):
        """표들의 줄 → `{표: [[값…]…]}`."""
        return json.loads(self.box[n].py("import json, tracker\nc = tracker.connect_ro()\nprint(json.dumps({t: [list(r) for r in c.execute('SELECT * FROM ' + t + ' ORDER BY rowid')] "
                                         "for t in sys.argv[1:]}, default=str))", *tables))

    def digest(self, n, *rels):
        """파일과 폴더의 sha256 → `{상대 자리: 값}`. 비밀값은 이것으로만 견준다."""
        out, pc = {}, self.box[n]
        for rel in rels:
            for top, _d, files in os.walk(pc.path(rel)) if os.path.isdir(pc.path(rel)) else [(os.path.dirname(pc.path(rel)), [], [os.path.basename(rel)])]:
                for f in files:
                    p = os.path.join(top, f)
                    if os.path.isfile(p):
                        with open(p, "rb") as h:
                            out[os.path.relpath(p, pc.home)] = hashlib.sha256(h.read()).hexdigest()
        return out


class Door(threading.Thread):
    """직접 주소를 0.3초마다 연다 — 화면이 닫혀 있던 초를 잰다."""

    def __init__(self, seats):
        super().__init__(daemon=True)
        self.seats, self.rows, self.end = seats, [], threading.Event()
        self.start()

    def run(self):
        while not self.end.wait(0.3):
            t = time.monotonic()
            try:
                c = self.seats.conn(timeout=5)
                try:
                    c.request("GET", "/healthz-none", headers={"User-Agent": "HeadlessChrome vpc"})
                    ok = c.getresponse().status < 500
                finally:
                    c.close()
            except (OSError, http.client.HTTPException):
                ok = False
            self.rows.append((t, ok))

    def stop(self):
        """→ 가장 오래 이어서 닫혀 있던 초(머지의 배포가 콘솔을 다시 띄운 틈은 따로다)."""
        self.end.set()
        self.join()
        longest, since = 0.0, None
        for t, ok in [*self.rows, (time.monotonic(), True)]:
            if ok:
                longest, since = max(longest, t - since if since is not None else 0), t
        return round(longest, 1)


def plain(page):
    return " ".join(re.sub(r"(?s)<(script|style|svg|nav).*?</\1>|<[^>]+>", " ", page).split())
