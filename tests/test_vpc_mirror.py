"""거울을 가상 PC 다섯에서 통째로 돌린다(이슈 #20676 판 3 할 일 11). 진짜 콘솔, 다리, feeder, 거울이 함께 도는 자리다. 틀은 `tests/vpc/` 다.

관제소 PC(tower)에는 DB 문과 콘솔과 다리 넷이, 작업자(w1~w4)에는 `sshd` 와 가짜 Claude 세션(`vpc/fakeclaude.py`)이 하나씩 돈다. 세션은
기록에 1초마다 「언제 썼나」를 적고, 시험은 그 이슈의 대화 화면을 브라우저처럼 기다려 받아 그 글이 선 때를 잰다. PC 한 벌을 세워 장면을 차례로
훑고(`_play`), 아래의 시험들은 그 답을 하나씩 읽는다.

**늦음은 둘로 잰다.** 화면에 선 때까지의 초에서, 그동안 같은 기계의 맨 타이머가 밀린 초(`vpc/look.py`)를 뺀 것을 상한에 견준다. 둘 다 적는다.

여기서 못 보는 것: 진짜 망의 지연과 손실, 진짜 Claude 가 쓰는 꼴의 바뀜, systemd 가 다시 띄우는 것(여기서는 시험이 다시 띄운다), 화면의
모양. 주기 일(`timerless`)과 플러그인은 끄고 돈다."""
import contextlib
import hashlib
import http.client
import json
import os
import re
import signal
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.parse

import pytest

import vpc
from vpc import fakeclaude

WORKERS = ("w1", "w2", "w3", "w4")
GEN = 3
LINE_SEC, LOST_SEC = 1, 15      # 합격선 1과 2
STEADY, AFTER = 15, 22          # 늦음을 재는 초: 다 이어져 있을 때, 둘이 끊긴 뒤
WIP_SEC = 120                   # 합격선 5
MARK = re.compile(r"\[(w\d)-0 \d+ ([\d.]+)\]")        # 세션이 다시 뜨면 번호는 1 부터다 — 글은 쓴 시각으로 가른다
STAMP = re.compile(r'data-stamp="([^"]*)"')
TOKEN = "vpc-token"
# 화면 미리보기 포트만 바꿔 끼운다. 루프백을 이 기계와 함께 써서 8100 은 남의 것일 수 있다
CONSOLE = "import runpy, sys\nimport config\nconfig.PREVIEW_PORT = int(sys.argv[1])\nrunpy.run_path({!r}, run_name='__main__')"
# 가짜 CLI. 부른 것을 적고, 목록에는 빈 목록을 답한다
CLAUDE = """#!/bin/sh
echo "$(date +%s) $*" >> "$HOME/claude-calls"
case "$1" in agents) echo '[]';; *) echo "no such session"; exit 1;; esac
"""
# 거울 없는 관제소의 홈에 있어도 되는 것 전부(폴더는 `/` 로 끝난다). `N` 은 pid 다. 거울과 상관없는 파일을 새로
# 만드는 코드가 들어오면 여기에 더한다
HOME_HAS = frozenset("""
.vpc .ssh/ .ssh/config .ssh/id_ed25519 .ssh/id_ed25519.pub .ssh/known_hosts .local/ .local/bin/ .local/bin/claude claude-calls
.watchdog/ .watchdog/token .watchdog/site.toml .cache/ .cache/pyc/
.watchdog/cache/ .watchdog/cache/sl-list-0.json .watchdog/ops.log .watchdog/owner.json .watchdog/owner.json.lock .watchdog/pcs.json
.watchdog/run/ .watchdog/run/beside/ .watchdog/run/beside/N .watchdog/run/door.sock .watchdog/run/door.sock.lock
.watchdog/search/ .watchdog/search/.lock .watchdog/search/search.db .watchdog/search/search.db-shm .watchdog/search/search.db-wal
.watchdog/subagent-brake.json .watchdog/tracker.db .watchdog/tracker.db-shm .watchdog/tracker.db-wal .watchdog/tracker.db.tempsec.lock
""".split())
LINK_HAS = {".watchdog/run/link-w4.json", ".watchdog/run/link-w4.lock"}      # 문만 이은 다리가 더하는 것


def _port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Watch(threading.Thread):
    """브라우저 한 장 — 이슈의 대화 조각을 이어서 기다려 받으며, 가짜 세션의 글이 처음 보인 단조 시각을 적는다."""

    def __init__(self, stage, pc):
        super().__init__(daemon=True)
        self.stage, self.pc, self.seen, self.since, self.bad = stage, pc, {}, 0, []
        self.over = False

    def run(self):
        stamp = ""
        while not self.over:
            try:
                code, body = self.stage.get(f"/issues/{self.stage.issue[self.pc]}/talk/flow?sid=&stamp={urllib.parse.quote(stamp)}"
                                            + ("&wait=1" if stamp else ""))
            except (OSError, http.client.HTTPException):    # 콘솔이 다시 뜨는 동안
                stamp = ""
                time.sleep(0.1)
                continue
            now = time.monotonic()
            if code == 304:
                continue
            got = STAMP.search(body)
            if code != 200 or not got:
                self.bad.append((round(now, 1), code, body[:200]))
                time.sleep(0.3)
                continue
            stamp = got[1]
            for who, t in MARK.findall(body):
                if who == self.pc:
                    self.seen.setdefault(float(t), now)
            self.since = self.since or now


class Listing(threading.Thread):
    """이슈 목록을 열어 둔 브라우저 한 장 — `/fresh` 를 이어 기다리다 낱말 `issues` 가 오면 목록을 다시 받고(`web/fresh.js`), 행이 「모름」으로
    바뀌거나 돌아온 단조 시각을 적는다. 처음 연 화면은 30초마다 스스로 받지 않는다 — 부르지 않으면 안 바뀐다."""

    def __init__(self, stage):
        super().__init__(daemon=True)
        self.stage, self.over, self.turns, self.now, self.got = stage, False, [], {}, 0

    def run(self):
        seq = boot = ""
        while not self.over:
            try:
                if not self.now:
                    self.draw()
                code, body = self.stage.get(f"/fresh?since={seq}&boot={boot}" + ("&wait=1" if boot else ""))
                if code == 200:
                    j = json.loads(body)
                    known, seq, boot = bool(boot), j["seq"], j["boot"]
                    if known and {"*", "issues"} & set(j["kinds"]):
                        self.draw()
            except (OSError, http.client.HTTPException, ValueError):
                time.sleep(0.1)

    def draw(self):
        code, page = self.stage.get("/issues")
        t, self.got = time.monotonic(), self.got + 1
        for n in WORKERS:
            m = re.search(rf'<div class="([^"]*)"[^>]*data-key="issue-{self.stage.issue[n]}"', page)
            if code == 200 and m and self.now.get(n) != (lost := "lost" in m[1].split()):
                self.now[n] = lost
                self.turns.append((t, n, lost))

    def turned(self, n, lost, since):
        return next((t for t, who, x in self.turns if who == n and x is lost and t >= since), None)


class Stage:
    """장면들이 함께 쓰는 한 벌."""

    def __init__(self, lab):
        self.lab, self.told, self.watch, self.fake = lab, {}, {}, {}
        self.tower = lab.pc("tower")
        self.w = {n: lab.pc(n) for n in WORKERS}
        self.issue, self.free = self.seed()
        self.link, self.linked = {}, self.tower.py("import pclink\nprint(pclink.LINKED)")     # 이 프로세스는 관제소 모듈을 안 싣는다
        self.tower.write(".watchdog/token", TOKEN)
        self.port, self.preview = _port(), _port()
        self.tower.write(".watchdog/site.toml", f'[console]\nbind = "127.0.0.1"\nport = {self.port}\nurl = "http://127.0.0.1:{self.port}"\n'
                                                '[claude]\nrun_ssh = "local"\n')
        for pc in (self.tower, *self.w.values()):
            pc.write(".local/bin/claude", CLAUDE, mode=0o755)
        for n, pc in self.w.items():
            pc.start_sshd()
            lab.wire(self.tower, pc)
            self.repo(pc)
            self.own(pc, False)
        self.own(self.tower, True)
        self.tower.spawn([vpc.PYTHON, vpc.CODE + "/dbdoor.py", "serve"], "door")
        self.start_console()

    @staticmethod
    def own(pc, here):
        pc.py("import owner\nowner.write(sys.argv[1] == 'True', int(sys.argv[2]), 'tower')", here, GEN)

    def seed(self):
        got = json.loads(self.tower.py(
            "import json, tracker\nc = tracker.connect()\nprint(json.dumps([tracker.create(c, t, state='doing', size='M') for t in sys.argv[1:]]))",
            *(f"가상 이슈 {n}" for n in WORKERS), "세션 없는 이슈"))
        return dict(zip(WORKERS, got)), got[-1]

    def repo(self, pc):
        """커밋 하나와 워크트리 둘이 있는 저장소. 세션은 `work` 에서 돌고, w4 의 세션만 메인 폴더에 선 채 이슈 이름의 워크트리에서 일한다."""
        pc.run("git init -q -b main git/proj && cd git/proj && git config user.name t && git config user.email t@example.invalid && echo 1 > a.py "
               "&& printf 'out/\\n' > .gitignore && git add . && git commit -q -m 첫 && git worktree add -q -b work .claude/worktrees/work "
               f"&& git worktree add -q -b side .claude/worktrees/{self.side(pc.name)}")

    def side(self, n):
        return f"i{self.issue[n]}-side"

    @staticmethod
    def cwd(n):
        return vpc.HOME + "/git/proj" + ("" if n == "w4" else "/.claude/worktrees/work")

    # 콘솔

    def start_console(self):
        self.console = self.tower.spawn(self.tower.py_argv(CONSOLE.format(vpc.CODE + "/console.py"), self.preview), "console", env={
            "WATCHDOG_TIMERLESS": "0", "WATCHDOG_PLUGINS": "", "PYTHONPYCACHEPREFIX": vpc.HOME + "/.cache/pyc"})
        t0 = time.monotonic()

        def up():
            assert self.console.poll() is None, f"콘솔이 죽었다\n{self.console.text()[-3000:]}"
            with contextlib.suppress(OSError, http.client.HTTPException):
                return self.get("/issues")[0] == 200
        vpc.wait(up, 90, "콘솔이 첫 화면을 내는 것")
        return time.monotonic() - t0

    def _ask(self, method, path, body=None, head=()):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            c.request(method, path, body, {"User-Agent": "HeadlessChrome vpc", **dict(head)})
            r = c.getresponse()
            return r.status, r.read().decode("utf-8", "replace")
        finally:
            c.close()

    def get(self, path):
        return self._ask("GET", path)

    def post(self, path, **form):
        return self._ask("POST", path, urllib.parse.urlencode({"token": TOKEN, **form}), {
            "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})

    # 작업자

    def start_fake(self, n, *more):
        self.w[n].spawn([vpc.PYTHON, vpc.CODE + "/tests/vpc/fakeclaude.py", "--pc", n, "--issues", str(self.issue[n]), "--mark", "1", "--subs", "1",
                         "--cwd", self.cwd(n), *map(str, more)], "fake")
        self.fake[n] = json.loads(vpc.wait(lambda: self.w[n].read("fake/ready"), 60, f"{n} 의 가짜 세션"))[0]

    def bridge(self, n, feed=True):
        self.link[n] = b = self.lab.bridge(self.tower, n, feed=feed)
        return b.until(self.linked)

    def sid(self, n):
        return fakeclaude.sid(n, 0)

    # 재기

    def notes(self):
        return [json.loads(ln) for ln in self.tower.read("look").splitlines(True) if ln.endswith("\n")]

    def turned(self, n, lost, since):
        """`since` 뒤로 `n` 의 판정이 `lost` 로 바뀐 단조 시각, 아직이면 None."""
        return next((r["t"] for r in self.notes() if r.get("pc") == n and r["lost"] is lost and r["t"] >= since), None)

    def lag(self, n, a, b):
        """[a, b) 에 쓴 글마다 `(화면에 선 때까지의 초, 그동안 맨 타이머가 밀린 초)`. 안 선 글이 있으면 진다."""
        rows = [(t, seen) for t, seen in self.watch[n].seen.copy().items() if a <= t < b]
        lost = sorted(self.wrote(n, a, b) - {t for t, _ in rows})
        assert not lost, f"{n}: 화면에 안 선 글 {lost} — {self.watch[n].bad[-3:]}"
        late = [(r["t"], r["late"]) for r in self.notes() if "late" in r]
        return [(seen - t, sum(max(0, min(seen, e) - max(t, e - d)) for e, d in late)) for t, seen in rows]

    def wrote(self, n, a=0, b=float("inf")):
        """세션이 [a, b) 에 쓴 글의 시각들 — 원본에서 읽는다."""
        return {float(t) for _, t in MARK.findall(self.w[n].read(self.rel(n))) if a <= float(t) < b}

    def rel(self, n):
        return os.path.relpath(self.fake[n]["record"], vpc.HOME)

    def told_lag(self, name, n, a, b):
        got = sorted(self.lag(n, a, b))
        raw, own = [x for x, _ in got], sorted(x - s for x, s in got)
        self.told.setdefault(name, {})[n] = {"n": len(got), "median": round(statistics.median(raw), 2), "max": round(raw[-1], 2),
                                             "own_max": round(own[-1], 2), "stall_max": round(max(s for _, s in got), 2)}
        assert len(got) >= (b - a) * 0.5, f"{n}: {b - a:.0f}초에 글이 {len(got)} 줄뿐이다"
        assert own[-1] <= LINE_SEC, f"{n}: 새 줄이 늦다 {self.told[name][n]}"

    # 장면

    def strange(self, known):
        """관제소의 홈에 있는데 `known` 에 없는 것. 파이썬이 모듈마다 두는 `.cache/pyc` 안은 안 본다."""
        home, out = self.tower.home, set()
        for base, dirs, files in os.walk(home):
            rel = os.path.relpath(base, home)
            out |= {re.sub(r"^(\.watchdog/run/beside/)\d+$", r"\1N", os.path.normpath(os.path.join(rel, x))) + end
                    for names, end in ((dirs, "/"), (files, "")) for x in names}
            if rel == ".cache":
                dirs[:] = [d for d in dirs if d != "pyc"]
        return out - known

    def alone(self):
        """거울 없는 관제소. 다리가 아예 없을 때와, 문만 이은 다리가 있을 때."""
        for path in ("/issues", "/sessions", "/statusbar", f"/issues/{self.free}"):
            assert self.get(path)[0] == 200, path

        def clean(known):
            new = self.strange(known)
            if new:                     # 바꿔 끼우는 가운데의 임시 파일은 곧 없어진다
                time.sleep(1)
                new &= self.strange(known)
            assert not new, f"홈에 새로 선 것: {sorted(new)}"
            ran = self.ran()
            assert sorted(re.findall(r"(\w+)\.py", " ".join(a))[-1] for a in ran["tower"] if "pclink.py" not in " ".join(a)
                          and a[0] != "ssh") == ["console", "dbdoor", "prebuild_worker"], ran["tower"]
            assert not [a for argv in ran.values() for a in argv if "feed" in " ".join(a)], ran
        clean(HOME_HAS)
        self.told["procs"] = sorted(" ".join(a)[-60:] for a in self.ran()["tower"])
        self.bridge("w4", feed=False)
        time.sleep(3)
        clean(HOME_HAS | LINK_HAS)
        assert "mirror" not in self.link["w4"].row()
        self.link["w4"].signal(signal.SIGTERM)
        assert self.link["w4"].wait() == 0

    def join(self):
        """넷을 잇는다 → 세션이 목록과 상태 표시줄과 대화에 선다."""
        self.tower.spawn([vpc.PYTHON, vpc.CODE + "/tests/vpc/look.py", "look", *WORKERS], "look")
        for n in WORKERS:
            self.start_fake(n)
        self.dirty()
        self.link_at = time.monotonic()
        for n in WORKERS:
            self.link[n] = self.lab.bridge(self.tower, n, feed=True)
        for n in WORKERS:
            self.link[n].until(self.linked)
        self.told["join_sec"] = {n: round(vpc.wait(lambda n=n: self.turned(n, False, self.link_at), 60, f"{n} 의 산 목록") - self.link_at, 1)
                                 for n in WORKERS}
        # 관제소가 세션을 이슈에 묶을 때 부르는 함수로 PC 를 적는다
        pcs = json.loads(self.tower.py(
            "import json, sessguard, tracker\nc, out = tracker.connect(), {}\nfor f in json.loads(sys.argv[1]):\n"
            "    out[f['name']] = pc = sessguard.row_pc(f['sid'], f['bg'])\n"
            "    tracker.add_session(c, f['issue'], f['name'], f['sid'], f['bg'], model='opus', effort='high', notify=1, pc=pc)\nprint(json.dumps(out))",
            json.dumps(list(self.fake.values()))))
        assert pcs == {self.fake[n]["name"]: n for n in WORKERS}, pcs
        for n in WORKERS:
            self.watch[n] = Watch(self, n)
            self.watch[n].start()
        vpc.wait(lambda: all(w.since and w.seen for w in self.watch.values()), 60, "넷의 대화 화면")
        self.listing = Listing(self)
        self.listing.start()
        vpc.wait(lambda: self.listing.now == dict.fromkeys(WORKERS, False), 30, "이슈 목록의 행 넷")

    def sealed(self):
        """콘솔, 문, 다리, ssh 로 뜬 짝과 feeder 까지 모두 임시 상태 폴더를 본다."""
        ran = [(pc.name, p, " ".join(a)) for pc in (self.tower, *self.w.values()) for p, a in pc.running().items() if vpc.CODE + "/" in " ".join(a)]
        for name in ("console.py", "prebuild_worker.py", "dbdoor.py", "pclink.py", "pcagent.py", "feeder.py", "look.py"):
            assert any(name in a for _, _, a in ran), (name, ran)
        for pc, p, a in ran:
            with contextlib.suppress(FileNotFoundError, ProcessLookupError), open(f"/proc/{p}/environ", encoding="utf-8") as f:
                env = f.read().split("\0")
                assert f"WATCHDOG_HOME={vpc.HOME}/.watchdog" in env and "WATCHDOG_PLUGIN_PATH=" in env, (pc, a, env)

    def shown(self):
        """세션이 서는 두 화면과, 그 화면들을 짓는 값."""
        rows = self.rows()
        for n in WORKERS:
            r, a = rows["registry"].get(self.sid(n)), rows["agents"].get(self.sid(n))
            assert r and r["pc"] == n and not r["lost"] and r["pid"] == 0 and r["sock"] == "" and r["sock_ok"] is True, (n, r)
            assert a and a["pc"] == n and not a["lost"], (n, a)
        self.on_screen(WORKERS)

    def on_screen(self, names, lost=()):
        """세션 목록의 행과 상태 표시줄. 행의 상태 칸은 닿는 PC 면 이름을, 안 닿으면 「모름」과 까닭을 말한다."""
        def listed():
            page = self.get("/sessions/list")[1]
            says = {}
            for n in names:
                row = page.partition(f'data-key="{self.fake[n]["bg"]}"')[2].partition("data-key=")[0]
                says[n] = re.sub(r"<[^>]+>", " ", row.partition('class="sl-s">')[2].partition('<span class="sl-run"')[0])
                if f"가상 이슈 {n}" not in row or n not in says[n] or ("모름" in says[n] and "닿지 않는다" in says[n]) != (n in lost):
                    return False
            self.told["row" + "_lost" * bool(lost)] = {n: " ".join(t.split()) for n, t in says.items()}
            return True

        def turns():
            got = json.loads(self.get("/statusbar")[1])["turns"]
            return all(got.get(str(self.issue[n]), {}).get("state") == "run" for n in names)
        vpc.wait(listed, 30, f"세션 목록의 행 {names}")
        vpc.wait(turns, 20, f"상태 표시줄이 읽는 이슈의 상태 {names}")

    def rows(self):
        return json.loads(self.tower.py(
            "import json, dispatch, sessguard\nprint(json.dumps({'registry': {r['sid']: r for r in sessguard.registry_rows()}, "
            "'agents': {r['sid']: r for r in dispatch.agents()}}))"))

    def starts(self):
        """이슈마다 여기서 새 세션을 띄워도 되나 → `{이름: [되나, 까닭]}`. 정지 명령은 안 나간다."""
        return json.loads(self.tower.py(
            "import json, sessguard, tracker\nc = tracker.connect()\ndef stop(*a, **k): raise SystemExit('정지를 불렀다')\n"
            "print(json.dumps({n: [(v := sessguard.check_start(c, i, stop=stop)).ok, v.reason] for n, i in json.loads(sys.argv[1]).items()}))",
            json.dumps({**self.issue, "free": self.free})))

    def tick(self):
        """5분 점검의 세션 몫을 한 번 돌린다 → 나갔을 알림의 `[갈래, 이슈]`. 점검은 회차마다 새 프로세스라 여기서도 그렇다."""
        return json.loads(self.tower.py(
            "import json, dispatch, tick\nsent = []\ntick.check_agents(dispatch.agents, os.path.expanduser('~/agents-snap.json'), tick._notify_targets, "
            "emit_fn=lambda **kw: sent.append([kw['kind'], kw.get('issue_id')]) or True)\nprint(json.dumps(sent))"))

    def steady(self):
        """다 이어져 있을 때의 늦음."""
        assert self.tick() == []
        t = time.monotonic()
        time.sleep(STEADY + 3)
        for n in WORKERS:
            self.told_lag("steady", n, t, t + STEADY)

    def cut(self):
        """w1 의 전원을 뽑고 w2 의 망을 말없이 끊는다."""
        t = time.monotonic()
        self.w["w1"].kill()
        self.lab.wires["w2"].silence()
        took = {n: vpc.wait(lambda n=n: self.turned(n, True, t), 30, f"{n} 을 모른다고 하는 것") - t for n in ("w1", "w2")}
        self.told["lost_sec"] = {n: round(s, 1) for n, s in took.items()}
        assert max(took.values()) <= LOST_SEC, took
        self.told["lost_in_issues_sec"] = {n: round(vpc.wait(lambda n=n: self.listing.turned(n, True, t), 40, f"이슈 목록의 {n} 이 모름이 되는 것") - t, 1)
                                           for n in ("w1", "w2")}
        assert max(self.told["lost_in_issues_sec"].values()) <= LOST_SEC, self.told["lost_in_issues_sec"]
        quiet = self.listing.got
        self.on_screen(WORKERS, ("w1", "w2"))
        self.told["lost_on_screen_sec"] = round(time.monotonic() - t, 1)
        assert self.told["lost_on_screen_sec"] <= LOST_SEC, self.told["lost_on_screen_sec"]
        assert "닿지 않는다" in self.get(f"/issues/{self.issue['w1']}/talk")[1]
        rows = self.rows()
        assert {n: rows["registry"][self.sid(n)]["lost"] for n in WORKERS} == {"w1": True, "w2": True, "w3": False, "w4": False}
        assert {n: rows["agents"][self.sid(n)]["lost"] for n in WORKERS} == {"w1": True, "w2": True, "w3": False, "w4": False}
        ok = self.starts()
        self.told["starts"] = {n: v[1] for n, v in ok.items()}
        assert not ok["w1"][0] and "w1" in ok["w1"][1] and not ok["w2"][0] and "w2" in ok["w2"][1], ok
        assert ok["free"][0], ok
        assert not ok["w3"][0] and "닿지" not in ok["w3"][1] and not ok["w4"][0] and "닿지" not in ok["w4"][1], ok      # 산 세션이 있어서다
        assert self.tick() == [], "모르는 PC 의 세션을 끝났다고 알린다"
        self.refused("w1", "닿지 않는다")
        time.sleep(max(0, t + AFTER + 3 - time.monotonic()))
        self.told["list_draws_while_lost"] = self.listing.got - quiet      # 끊겨 있는 동안 목록을 거듭 짓지 않는다
        assert self.listing.got - quiet <= 2, self.told["list_draws_while_lost"]
        for n in ("w3", "w4"):
            assert self.turned(n, True, t) is None and not self.listing.turned(n, True, t), f"{n} 까지 모른다고 했다"
            self.told_lag("after_cut", n, t, t + AFTER)

    def back(self):
        """둘을 다시 잇는다. w1 의 세션은 전원과 함께 끝났다가 다시 뜨고, w2 의 세션은 그동안에도 돌았다."""
        w1, t = self.w["w1"], time.monotonic()
        self.lab.wires["w2"].restore()
        w1.boot()
        w1.start_sshd()
        took = {n: round(vpc.wait(lambda n=n: self.turned(n, False, t), 60, f"{n} 이 다시 닿는 것") - t, 1) for n in ("w1", "w2")}
        self.told["back_sec"] = took
        self.told["back_in_issues_sec"] = round(vpc.wait(lambda: self.listing.turned("w2", False, t), 60, "이슈 목록의 w2 가 돌아오는 것") - t, 1)
        assert self.told["back_in_issues_sec"] <= took["w2"] + 5, (self.told["back_in_issues_sec"], took)
        vpc.wait(lambda: self.sid("w1") not in self.rows()["registry"], 10, "전원과 함께 끝난 세션이 산 목록에서 빠지는 것")
        ok = self.starts()
        assert not ok["w1"][0] and "마지막 세션이 w1" in ok["w1"][1], ok["w1"]
        sent = self.tick()
        assert [i for _, i in sent] == [self.issue["w1"]], sent         # 정말 끝난 것은 한 번 알린다
        assert self.tick() == []
        self.start_fake("w1", "--history", 0)
        vpc.wait(lambda: self.sid("w1") in self.rows()["registry"], 20, "다시 뜬 세션")
        self.same("back")
        # 망이 끊긴 동안 쓴 것까지 화면에 다 섰다
        for n in ("w1", "w2"):
            wrote = self.wrote(n, self.watch[n].since)
            vpc.wait(lambda n=n, wrote=wrote: wrote <= set(self.watch[n].seen), 20, f"{n} 이 끊긴 동안 쓴 글이 화면에 서는 것")

    def files(self, n):
        """작업자의 것 → `{거울의 자리: 지문}`. 상태 줄과 작업 출력은 그 PC 안에서만 보인다."""
        return json.loads(self.w[n].py(
            "import glob, hashlib, json, os\nh, out = os.path.expanduser('~/.claude/'), {}\n"
            "def add(rel, p): out[rel] = hashlib.sha256(open(p, 'rb').read()).hexdigest()\n"
            "for p in glob.glob(h + 'projects/**', recursive=True) + glob.glob(h + 'jobs/*/*'):\n"
            "    if os.path.isfile(p): add(p[len(h):], p)\n"
            "for p in glob.glob(f'/run/user/{os.getuid()}/claude-statusline-input-*.json'): add('statusline/' + p[-41:], p)\n"
            "t = f'/tmp/claude-{os.getuid()}/'\n"
            "for p in glob.glob(t + '*/*/tasks/*'): add('tasks/' + p[len(t):], p)\nprint(json.dumps(out))"))

    def mirrored(self, n):
        top, out = self.tower.path(f".watchdog/mirror/{n}"), {}
        for kind in ("projects", "jobs", "statusline", "tasks"):
            for d, _, names in os.walk(os.path.join(top, kind)):
                for f in names:
                    out[os.path.relpath(os.path.join(d, f), top)] = _digest(os.path.join(d, f))
        return out

    def same(self, name, who=WORKERS):
        """쓰기를 멈추고 원본과 거울을 바이트까지 견준다."""
        for n in who:
            self.w[n].write("fake/pause", "")
        try:
            vpc.wait(lambda: all(self.w[n].exists("fake/paused") for n in who), 20, "쓰기가 멎는 것")
            t = time.monotonic()
            for n in who:
                want = self.files(n)
                assert {k.partition("/")[0] for k in want} == {"projects", "jobs", "statusline", "tasks"}, sorted(want)

                def differ():
                    have = self.mirrored(n)
                    return sorted(k for k in want.keys() | have.keys() if want.get(k) != have.get(k))
                try:
                    vpc.wait(lambda: not differ(), 20, "거울이 원본과 같아지는 것")
                except AssertionError:
                    raise AssertionError(f"{n}: 원본과 다른 것 " + ", ".join(
                        f"{k}(원본 {'있다' if k in want else '없다'})" for k in differ()[:10])) from None
            self.told.setdefault("same_sec", {})[name] = round(time.monotonic() - t, 1)
        finally:
            for n in who:
                os.unlink(self.w[n].path("fake/pause"))

    def bridges(self):
        """다리만 죽었다 뜬다(w2). 처음부터 다시 보내지 않고, 있던 파일에 이어 쓴다."""
        at, t = self.tower.path(f".watchdog/mirror/w2/{self.rel('w2')[len('.claude/'):]}"), time.monotonic()
        was = os.stat(at)
        self.link["w2"].kill()
        sec = vpc.wait(lambda: self.turned("w2", True, t), 30, "다리가 죽은 것을 모른다고 하는 것") - t
        self.told["link_lost_sec"] = round(sec, 1)
        assert sec <= LOST_SEC, sec
        t = time.monotonic()
        self.bridge("w2")
        self.told["relink_sec"] = round(vpc.wait(lambda: self.turned("w2", False, t), 60, "w2 의 산 목록") - t, 1)
        self.same("bridges", ("w2",))
        time.sleep(6)                           # 상태 파일의 바이트는 5초에 한 번 적힌다
        now, sent = os.stat(at), self.link["w2"].row()["mirror"]["bytes"]
        self.told["resent"] = {"bytes": sent, "record": now.st_size, "grew": now.st_size - was.st_size}
        assert now.st_ino == was.st_ino and sent < now.st_size / 2, f"기록을 처음부터 다시 받았다 {self.told['resent']}"

    def restart(self):
        """콘솔과 w1 의 다리가 함께 죽었다 뜬다."""
        t = time.monotonic()
        self.link["w1"].kill()
        self.console.kill()
        self.told["console_sec"] = round(self.start_console(), 1)
        self.bridge("w1")
        self.on_screen(WORKERS)
        t1 = time.monotonic()
        vpc.wait(lambda: self.turned("w1", True, t) is None or self.turned("w1", False, self.turned("w1", True, t)), 60, "w1 이 다시 닿는 것")
        for n in WORKERS:
            wrote = self.wrote(n, t, t1)
            vpc.wait(lambda n=n, wrote=wrote: wrote <= set(self.watch[n].seen), 30, f"{n} 이 그동안 쓴 글이 화면에 서는 것")
        t = time.monotonic()
        time.sleep(8 + 3)
        for n in WORKERS:
            self.told_lag("after_restart", n, t, t + 8)
        self.same("restart")

    # 다른 PC 의 세션을 건드리기

    def acts(self, n):
        """화면이 부르는 쓰기 전부 → `{이름: (코드, 글)}`."""
        iid, sid, bg = self.issue[n], self.sid(n), self.fake[n]["bg"]
        out = {op: self.post(f"/issues/{iid}/sessionchat/{op}", sid=sid, **more) for op, more in {
            "stop": {}, "stop/cancel": {}, "kill": {}, "resend": {"mid": "x"}, "model": {"how": "swap", "model": "opus", "effort": "high"}}.items()}
        rows = "".join(f'--vpc\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in (
            ("token", TOKEN), ("sid", sid), ("text", "안녕"))) + "--vpc--\r\n"
        out["send"] = self._ask("POST", f"/issues/{iid}/sessionchat", rows.encode(), {
            "Content-Type": "multipart/form-data; boundary=vpc", "Accept": "application/json"})
        for mode in ("session", "resume"):
            out["code " + mode] = self.post("/code-inbox/send", payload=json.dumps({
                "items": [{"path": "a.py", "start": 1, "end": 1}], "note": "봐라", "target": {"mode": mode, "sid": sid, "bg": bg, "issue": str(iid)}}))
        out["list stop"] = self.post("/sessions/stop", bg_id=bg)
        out["issue kill"] = self.post(f"/issues/{iid}/session/kill", bg_id=bg)
        out["launch"] = self.post(f"/issues/{iid}/session")
        out["again"] = self.post("/sessions/launch", iid=iid)
        return out

    def calls(self):
        """PC 마다 `claude` 를 부른 것(목록 묻기는 뺀다)."""
        return {pc.name: [ln for ln in pc.read("claude-calls").splitlines() if " agents " not in ln] for pc in (self.tower, *self.w.values())}

    def bound(self):
        return self.tower.py("import json, tracker\nprint(json.dumps([tuple(r) for r in tracker.connect_ro().execute("
                             "'SELECT issue_id, bg_id, pc FROM issue_session ORDER BY id')]))")

    def refused(self, n, why):
        """다른 PC 의 세션을 건드리면 모두 까닭과 함께 거절된다. 어느 PC 에서도 아무것도 안 돌고 소켓에 온 것이 없다."""
        was, calls, bound = {p for pc in (self.tower, *self.w.values()) for p in pc.running()}, self.calls(), self.bound()
        got = self.acts(n)
        self.told.setdefault("acts", {})[n] = {k: c for k, (c, _) in got.items()}
        again = got.pop("again")
        assert again[0] in (302, 409), again
        bad = {k: (c, re.sub(r"<[^>]+>|\s+", " ", b)[:300]) for k, (c, b) in got.items() if c != 409 or n not in b}
        assert not bad, bad
        for k in ("stop", "stop/cancel", "kill", "resend", "model", "send", "code session", "code resume"):
            d = json.loads(got[k][1])
            assert d["elsewhere"] == n and why in d["error"], (k, d)
        new = [{(pc.name, p): " ".join(a) for pc in (self.tower, *self.w.values()) for p, a in pc.running().items() if p not in was}
               for _ in range(2) if not time.sleep(1.5)]
        stay = {k: a for k, a in new[0].items() if k in new[1]}
        assert not stay, stay
        assert self.calls() == calls and self.bound() == bound
        assert not [w for w in self.w if self.w[w].exists("fake/heard")]

    def posts(self):
        self.refused("w3", "여기서는 볼 수만 있다")

    # 커밋 안 한 변경

    def dirty(self):
        """w3 의 워크트리에 커밋 안 한 변경을 두고, 떠지는 때를 옆에서 잰다. w3 과 w4 의 다리는 끝까지 안 건드린다."""
        w3, wt = self.w["w3"], "git/proj/.claude/worktrees/work/"
        w3.write(wt + "a.py", "고쳤다\n")
        w3.write(wt + "new.py", "새것\n")
        index = w3.path("git/proj/.git/worktrees/work/index")

        def show(name, n="w3"):
            return self.w[n].run(f"cd git/proj && r=$(git for-each-ref --format='%(refname)' refs/wip/{n} | head -1) && [ -n \"$r\" ] && "
                                 f"git show \"$r:{name}\"", check=False).stdout

        def stats():
            return [(os.stat(p).st_mtime_ns, _digest(p)) for p in (index, w3.path(wt + "a.py"), w3.path(wt + "new.py"))]

        def watch():
            try:
                t, was = time.monotonic(), stats()
                vpc.wait(lambda: show("a.py") == "고쳤다\n" and show("new.py") == "새것\n", WIP_SEC + 30, "처음 떠 두기")
                assert stats() == was, "세션의 인덱스나 파일이 바뀌었다"
                first, t = time.monotonic() - t, time.monotonic()
                w3.write(wt + "a.py", "또 고쳤다\n")
                self.w["w4"].write(f"git/proj/.claude/worktrees/{self.side('w4')}/a.py", "곁에서 고쳤다\n")
                was = stats()
                while show("a.py") != "또 고쳤다\n":
                    assert time.monotonic() - t < WIP_SEC + 30, "고친 것이 안 떠졌다"
                    time.sleep(1)
                assert stats() == was, "세션의 인덱스나 파일이 바뀌었다"
                took = {"first": first, "next": time.monotonic() - t}
                while show("a.py", "w4") != "곁에서 고쳤다\n":
                    assert time.monotonic() - t < WIP_SEC + 30, "이슈 이름의 워크트리에서 고친 것이 안 떠졌다"
                    time.sleep(1)
                self.told["wip_sec"] = {k: round(v, 1) for k, v in {**took, "side": time.monotonic() - t}.items()}
            except BaseException as e:  # noqa: BLE001 — `wip` 장면이 말한다
                self.wip_bad = f"{type(e).__name__}: {e}"
        self.wip_bad, self.snap = "", threading.Thread(target=watch, daemon=True)
        self.snap.start()

    def wip(self):
        self.snap.join(2 * WIP_SEC + 60)
        assert not self.snap.is_alive() and not self.wip_bad, self.wip_bad
        assert max(self.told["wip_sec"].values()) <= WIP_SEC, self.told["wip_sec"]
        refs = self.w["w3"].run("cd git/proj && git for-each-ref --format='%(refname)'").stdout.split()
        assert [r for r in refs if r.startswith("refs/wip/w3/")] and not [r for r in refs if r.startswith("refs/wip/") and "/w3/" not in r], refs
        told = json.loads(self.tower.read(".watchdog/mirror/w3/wip.json"))
        self.told["wip"] = told
        assert told["kept"] == 1 and told["failed"] == 0, told

    def ran(self):
        """PC 마다 지금 도는 것의 명령줄."""
        return {pc.name: list(pc.running().values()) for pc in (self.tower, *self.w.values())}


def _play():
    if why := vpc.missing():
        return {"skip": why}
    got, marks, tails = {}, {}, ""
    with vpc.Lab(sweep=True) as lab:
        box, t0 = [], time.monotonic()

        def scene(*names):
            got.update(lab.together({n: (lambda: box.append(Stage(lab))) if n == "setup" else getattr(box[0], n) for n in names}))
            marks["+".join(names)] = round(time.monotonic() - t0, 1)
            return not any(got[n] for n in names)
        if scene("setup"):
            for names in SCENES:
                if not scene(*names) and names[0] in ("alone", "join"):
                    break
            box[0].told["marks"] = marks
            box[0].told["load"] = os.getloadavg()[0]
        if any(got.values()):
            tails = lab.tails()
    told = box[0].told if box else {}
    print("가상 PC:", json.dumps(told, ensure_ascii=False))
    return {"bad": got, "tails": tails, "told": told}


SCENES = (("alone",), ("join",), ("sealed", "shown"), ("steady",), ("cut",), ("back",), ("bridges",), ("restart",), ("posts",), ("wip",))


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    got = vpc.once(tmp_path_factory, "mirror", _play)
    if "skip" in got:
        pytest.skip(f"가상 PC 를 못 세운다 — {got['skip']}")
    if got["bad"]["setup"]:
        pytest.fail(f"가상 PC 한 벌을 못 세웠다\n{got['bad']['setup']}\n{got['tails']}", pytrace=False)

    def check(*names):
        bad = [f"[{n}]\n{got['bad'].get(n, '앞 장면이 져서 안 돌았다')}" for n in names if got["bad"].get(n, "안 돌았다")]
        if bad:
            pytest.fail("\n".join(bad) + "\n" + got["tails"], pytrace=False)
        return got["told"]
    return check


def test_a_console_without_a_mirror_gains_nothing(play):
    play("alone")


def test_worker_sessions_stand_in_the_list_and_the_status_bar(play):
    play("join", "shown")


def test_every_program_of_the_scene_uses_a_temporary_state_folder(play):
    play("join", "sealed")


def test_a_new_line_is_on_the_screen_within_a_second(play):
    play("steady")


def test_only_the_dead_and_the_cut_off_become_unknown(play):
    """전원이 나간 PC 와 망만 끊긴 PC 만 15초 안에 모름이 된다. 마지막 값은 남고, 그 이슈의 시작만 까닭과 함께 막히고, 나머지는 그대로다."""
    play("cut")


def test_the_mirror_is_the_original_after_the_return(play):
    play("back")


def test_a_dead_link_continues_where_it_stopped(play):
    play("bridges")


def test_the_console_and_a_link_restart_together(play):
    play("restart")


def test_acts_on_a_session_of_another_pc_are_refused(play):
    """닿는 PC(w3)의 세션과 닿지 않는 PC(w1)의 세션. 뒤의 것은 `cut` 이 끊긴 동안 잰다."""
    play("posts", "cut")


def test_uncommitted_changes_are_kept_on_the_worker_within_two_minutes(play):
    play("wip")


def test_nothing_is_left_when_the_test_is_killed(play):
    """시험이 SIGKILL 로 죽어도 PC, 그 안에서 돌던 것, 임시 폴더가 함께 없어진다."""
    code = ("pc = lab.pc('t')\n"
            "p = pc.spawn([vpc.PYTHON, vpc.CODE + '/tests/vpc/fakeclaude.py', '--pc', 't', '--mark', '1'])\n"
            "vpc.wait(lambda: pc.exists('fake/ready'), 60, 'ready')\nprint(lab.dir, pc.init, lab._sweep.pid, *pc.running(), flush=True)\ntime.sleep(600)\n")
    with vpc.killed("sweep=True", code) as (d, *pids):
        assert len(pids) >= 4 and os.path.isdir(d) and not any(vpc._gone(x) for x in pids)
    vpc.wait(lambda: all(vpc._gone(x) for x in pids) and not os.path.exists(d), 20, "PC 와 임시 폴더가 함께 없어지는 것")
    with open("/proc/self/mountinfo", encoding="utf-8") as f:
        assert d not in f.read()
