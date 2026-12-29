"""관제소가 정하기만 하고 일은 작업자 PC 에서 도는 것을 가상 PC 다섯에서 운영의 명령 그대로 본다(이슈 #20676 판 6 할 일 11). 틀은 `tests/vpc/`,
손은 `test_vpc_home.Stage` 다 — 저장소의 집이 작업자인 머지 그 자체는 그 파일이 본다.

부탁과 다리와 코드 묶음은 진짜다. 몸통이 정말 그 PC 에 놓인 묶음에서 돌았나는 파이썬이 뜰 때마다 제 자리를 적는 장부(`fake/trace`)에서 센다.

대역은 넷이다. ① 배포의 명령(`DEPLOY`): 진짜 `bin/deploy-console` 이 아니라 그 차례(미완 표식, 놓기, 확인, 지면 고친 때까지 되돌리고 끝, 되면 `pccode prepare`, 다리
다시 띄우기, `pccode watch`)만 따른다. 확인이 진 진짜 배포가 `prepare` 를 안 부르는 것은 `test_deploy_worker_code.py` 가 본다. 다리를 다시 띄우는 systemd 노릇은
`Stage.unit` 이다. ② `tmp-sweep` 의 나이 기준: 파일의 ctime 은 옛 때로 못 적어 1초 안팎으로 줄여 싣는다. ③ 브레이크를 읽는 훅은 이 기계의
`~/.claude/hooks` 의 것을 복사해 쓰고, 없으면 놓인 파일만 본다. ④ 계정 플러그인의 HTTP(`fake_http`): 가상 PC 도 바깥 망에 닿아, 그대로 두면 지어낸
토큰이 진짜 끝점으로 간다. 무엇을 보냈나는 그 PC 의 `fake/tokens` 에 적힌다. 로그인은 모두 지어낸 것이고 `MARKED` 로 시작한다.

여기서 못 보는 것: 사용자 systemd 가 없어 낮추기는 작업자의 거절이 관제소까지 오는 데서 그친다. cgroup 이 옮겨지는 것과 되돌리기는 안 잰다."""
import json
import os
import re
import shutil
import signal
import threading
import time

import pytest

import pcrun
import test_vpc_home as home
import test_vpc_launch as launch
import vpc
from test_vpc_launch import TOP, WORKERS
from test_vpc_repos import BIN, PROJ

PERSONAL = os.environ.get("WATCHDOG_PERSONAL_SRC") or ""
MINE = bool(PERSONAL) and os.path.exists(os.path.join(PERSONAL, "jobs_sweep/FAR_JOBS"))
ACCT = bool(PERSONAL) and os.path.exists(os.path.join(PERSONAL, "claude_accounts/far_accounts.py"))
PUSHES = "edgesquare" in os.listdir(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins"))
EDGE = vpc.HOME + "/git/EdgeSquare"     # 플러그인 `edgesquare` 가 설정 없이 보는 자리
MARKED = "vpcsecret-"
HOOK = os.path.expanduser("~/.claude/hooks/context-budget-guard.py")
WITH = ["env", f"WATCHDOG_PLUGIN_PATH={vpc.HOME}/personal", f"PYTHONPYCACHEPREFIX={vpc.HOME}/.cache/pyc"]
ISSUES = ("fail", "ship1", "ship2", "ship3")
# 파이썬이 뜰 때 읽히는 자리 — 어느 코드의 무엇이 돌았나
TRACE = ("import json, os, sys\na = [x for x in sys.orig_argv if x.endswith(('farjobs.py', 'merge_worker.py'))]\n"
         "if a and os.path.isdir(d := os.path.expanduser('~/fake')):\n    with open(d + '/trace', 'a') as f:\n"
         "        f.write(json.dumps({'argv': sys.orig_argv[1:], 'real': os.path.realpath(a[0]), 'pid': os.getpid()}) + '\\n')\n")
MORE = '''[deploy]
cmd = ["bin/deploy"]
timeout = 300
[pcrun.kinds.heavy]
cmd = ["sh", "heavy.sh"]
mem_mb = 256
[[jobs]]
key = "beat"
name = "집에서 도는 작업"
action = "command"
run = ["sh", "beat.sh"]
timeout = 60
when = [{ at = "00:00" }]
'''
HEAVY = 'echo x >> ~/fake/heavy\nwhile [ -e ~/fake/hold-heavy ]; do sleep 0.05; done\necho 무거운 시험\n'
BEAT = 'echo "$(pwd)" >> ~/fake/beat\necho 뛰었다\n'
DEPLOY = f'''#!/bin/sh
echo "$(git rev-parse HEAD)" >> ~/fake/deploys
cp -p ~/dep/code/CLAUDE.md ~/dep/prev
echo 옮기는중 > ~/dep/code/DEPLOYED_FROM.pending
cp shipped.txt ~/dep/code/CLAUDE.md
if [ -e ~/fake/hold-deploy ]; then : > ~/fake/at-deploy; while [ -e ~/fake/hold-deploy ]; do sleep 0.05; done; fi
if grep -q 못뜬다 ~/dep/code/CLAUDE.md; then cp -p ~/dep/prev ~/dep/code/CLAUDE.md; : > ~/dep/code/DEPLOYED_FROM.pending; echo "되돌림: 새 콘솔이 안 답한다"; exit 5; fi
: > ~/dep/code/DEPLOYED_FROM.pending
{" ".join(WITH)} {vpc.PYTHON} {vpc.CODE}/pccode.py prepare --deploy ~/dep/code --src {vpc.CODE} || exit 1
: > ~/fake/restart-links
{" ".join(WITH)} timeout 90 {vpc.PYTHON} {vpc.CODE}/pccode.py watch
echo 배포했다
'''
# 배치 회차 전체 — 나이 기준만 줄인다(머리말의 대역 ②)
SHORT = ("import runpy, tmpsweep\ntmpsweep.load_rule = lambda: tmpsweep.Rule(0.0003, 1e-5, 80, 1e-5)\nsys.argv = ['batch.py']\n"
         f"runpy.run_path({vpc.CODE!r} + '/batch.py', run_name='__main__')")


# 도는 컨테이너가 없는 docker — 명령은 이 기계의 것이고 데몬은 가상 PC 밖에 있다. 못 물으면 정리는 멈춘다
DOCKER = """import http.server, os, socketserver
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'[]' if 'containers' in self.path else b'OK'
        self.send_response(200)
        for k, v in (('Api-Version', '1.43'), ('Content-Type', 'application/json'), ('Content-Length', str(len(body)))): self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b'' if self.command == 'HEAD' else body)
    do_HEAD = do_GET
    def address_string(self): return 'docker'
class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer): pass
S('/run/docker.sock', H).serve_forever()"""


EDGE_REPO = '''schema = 1
[repo]
base = "develop"
[gate]
cmd = ["true"]
marks = ["판정 : 초록"]
timeout = 60
[push]
how = "batch"
job = "edge-push"
window = true
'''
GATED = f"#!/bin/sh\n{launch.CLAUDE.splitlines()[1]}\n"         # `fake/gate` 가 있으면 띄우기가 거기서 선다
FAKE_HTTP = '''def http(method, url, headers=None, body=None, timeout=10):
    if url != TOKEN_URL:
        return 500, {}
    sent = json.loads(body)["refresh_token"]
    with open(os.path.expanduser("~/fake/tokens"), "a") as f:
        f.write(sent + "\\n")
    return 200, {"access_token": sent + "-at", "refresh_token": sent + "-next", "expires_in": 28800}
oauthusage.http = http
'''


def fake_http(at):
    """플러그인 사본의 `claude_usage.py` 에 가짜 HTTP 를 심는다."""
    with open(at, encoding="utf-8") as f:
        src = f.read()
    mark = "_auth_headers = oauthusage.auth_headers\n"
    assert src.count(mark) == 1, "claude_usage.py 에 가짜 HTTP 를 심을 자리가 없다"
    with open(at, "w", encoding="utf-8") as f:
        f.write(src.replace(mark, mark + FAKE_HTTP))


class Stage(home.Stage):

    def __init__(self, lab):
        lab.bridge = self.bridge
        super().__init__(lab)
        self.w["w1"].write(".local/bin/claude", GATED + self.w["w1"].read(".local/bin/claude").removeprefix("#!/bin/sh\n"), 0o755)

    def bridge(self, frm, name, feed=True, errand=True):
        """개인 묶음의 자리를 아는 다리 — 모르면 배포가 지은 묶음을 제 것과 다르다고 보고 다시 짓는다."""
        b = frm.spawn([*WITH, vpc.PYTHON, vpc.CODE + "/pclink.py", "run", "--name", name, "--target", name, "--ssh-config", vpc.HOME + "/.ssh/config",
                       "--feed", "--errand"], f"link-{name}", kind=vpc.Bridge)
        b.name = name
        return b

    def site(self, url="http://127.0.0.1"):
        super().site(url)
        at, mine = ".watchdog/site.toml", ["jobs_sweep"] * MINE + ["claude_accounts"] * ACCT
        self.tower.write(at, self.tower.read(at).replace('enabled = ["gitbench"]', "enabled = " + json.dumps(["gitbench", "edgesquare", *mine])))
        for name in mine and (*mine, "_core.py"):
            src, dst = os.path.join(PERSONAL, name), self.tower.path("personal/" + name)
            if os.path.isdir(src):
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "tests"))
            elif os.path.exists(src):
                shutil.copy(src, dst)
        if ACCT:
            fake_http(self.tower.path("personal/claude_accounts/claude_usage.py"))

    def repo(self):
        was, wrote = home.REPO, self.tower.write

        def write(rel, text, *how, **kw):
            wrote(rel, text, *how, **kw)
            if rel == "git/proj/gate.sh":
                for name, body, mode in (("heavy.sh", HEAVY, 0o644), ("beat.sh", BEAT, 0o644), ("shipped.txt", "처음\n", 0o644), ("bin/deploy", DEPLOY, 0o755)):
                    wrote("git/proj/" + name, body, mode)
        home.REPO, self.tower.write = was + MORE, write
        try:
            super().repo()
        finally:
            home.REPO, self.tower.write = was, wrote
        t = self.tower
        for rel, text in ((".watchdog/repo.toml", EDGE_REPO), ("bin/batch-gate", "#!/bin/sh\nREQUIRED_LANES=(unit)\n")):
            t.write("git/EdgeSquare/" + rel, text, 0o755)
        t.run("cd git/EdgeSquare && git init -q -b develop && git add . && git commit -q -m 첫 && git clone -q --bare . ~/bare/edge.git "
              f"&& git remote add origin {self.remote}edge.git && git fetch -q")
        self.w["w1"].run(f"git clone -q -b develop {self.remote}edge.git git/EdgeSquare")
        for pc in (t, self.w["w1"]):
            pc.write(".claude.json", json.dumps({"projects": {p: {"hasTrustDialogAccepted": True} for p in (PROJ, EDGE)}}))
        for pc in (self.tower, *self.w.values()):
            pc.write(os.path.relpath(pc.run([vpc.PYTHON, "-c", "import site; print(site.getusersitepackages())"]).stdout.strip(), vpc.HOME)
                     + "/usercustomize.py", TRACE)
            pc.write("fake/trace", "")
            pc.spawn([vpc.PYTHON, "-c", DOCKER], "docker")

    def seed(self):
        got = super().seed()
        self.tower.py("import config, repos, tracker\nc = tracker.connect()\nrepos.add(c, 'edge', github='', base='develop')\n"
                      "repos.bind(c, 'edge', 'local', sys.argv[1])\nrepos.probe(c, 'edge')\nassert config.merge_repo('edge')['push']['job'], config.MERGE_REPOS", EDGE)
        return {**got, **dict(zip(ISSUES, json.loads(self.tower.py(
            "import json, tracker\nc = tracker.connect()\nprint(json.dumps([tracker.create(c, t, size='M', tags='repo:proj') for t in sys.argv[1:]]))",
            *(f"정하는 이슈 {n}" for n in ISSUES)))))}

    def prepare(self, dep):
        self.tower.run([*WITH, vpc.PYTHON, vpc.CODE + "/pccode.py", "prepare", "--deploy", dep, "--src", vpc.CODE])
        return self.want()

    def want(self):
        return json.loads(self.tower.read(".watchdog/run/pc-code/want.json"))["code"]

    def turn(self, short=False, bad=False):
        """배치 회차 하나. 진 줄이 있는 회차는 1 로 끝난다 — 그것을 보려는 장면만 `bad` 를 준다."""
        p = self.tower.run([*WITH, *(self.tower.py_argv(SHORT) if short else [vpc.PYTHON, vpc.CODE + "/batch.py"])], check=not bad)
        assert p.returncode in (0, 1) and "Traceback" not in p.stdout, p.stdout
        return p.stdout

    def worker(self, *how):
        self.idle()
        return self.tower.run([*WITH, vpc.PYTHON, vpc.CODE + "/merge_worker.py", *how]).stdout

    # 묻기

    def sql(self, q, *args):
        return json.loads(self.tower.py("import json, tracker\nprint(json.dumps([dict(r) for r in tracker.connect_ro().execute(sys.argv[1], json.loads(sys.argv[2]))]))",
                                        q, json.dumps(args)))

    def trace(self, n, what):
        return [r for r in map(json.loads, self.pc(n).read("fake/trace").splitlines()) if r["real"].endswith("/" + what)]

    def runs(self, key):
        """그 잡의 이력 `[(PC, ok, 글)]`, 오래된 것부터."""
        return [(r["pc"], r["ok"], r["detail"]) for r in self.sql(
            "SELECT r.pc, r.ok, r.detail FROM batch_run r JOIN batch_job j ON j.id=r.job_id WHERE j.key=? OR j.catalog_key=? ORDER BY r.id", key, key)]

    def job(self, key):
        return self.sql("SELECT id FROM batch_job WHERE key=? OR catalog_key=?", key, key)[0]["id"]

    def switch(self, key, on):
        """배치 화면의 켜기 단추."""
        code, page = self.post(f"/batch/{self.job(key)}/toggle", on=str(int(on)))
        assert code in (200, 302, 303), (code, page[-500:])
        assert self.sql("SELECT enabled FROM batch_job WHERE id=?", self.job(key)) == [{"enabled": int(on)}]

    def due(self, key):
        """그 잡의 차례가 지금 온 것으로 만든다 — 스케줄 하나를 0시에 두고 쓴 표시를 지운다."""
        self.tower.py("import tracker\nc = tracker.connect()\nj = int(sys.argv[1])\n"
                      "keep = c.execute('SELECT MIN(id) FROM batch_schedule WHERE job_id=?', (j,)).fetchone()[0]\nassert keep\n"
                      "c.execute('DELETE FROM batch_schedule WHERE job_id=? AND id<>?', (j, keep))\n"
                      "c.execute(\"UPDATE batch_schedule SET at='00:00', dow='*', enabled=1, last_run=NULL WHERE id=?\", (keep,))\nc.commit()", self.job(key))

    def round(self, key, short=False, bad=False):
        """한 회차를 보내고 결과가 이력에 설 때까지 → 새로 선 줄. 바쁜 PC 가 거절해 「다음 회차에 다시 보낸다」로 선 줄은 아직 결과가 아니다."""
        was = len(self.runs(key))
        self.due(key)
        said = [self.turn(short, bad)]

        def settled():
            got = self.runs(key)[was:]
            if got and not any("도는 중" in text or text.endswith("다음 회차에 다시 보낸다") for _pc, _ok, text in got):
                return got
            said.append(self.turn(short, bad))
        try:
            return vpc.wait(settled, 60, f"{key} 의 결과가 이력에 서는 것")
        except AssertionError as e:
            raise AssertionError(f"{e}\n{self.runs(key)[was:]}\n" + "\n".join(x[-800:] for x in said[-2:])) from None

    # 장면

    def swept(self):
        """작업자마다 도는 잡 — 첫 회차는 목록만, 다음은 하나를 끊고. 이력은 PC 마다 한 줄이고, 끄면 어디로도 안 간다."""
        self.turn()                                         # 첫 회차가 잡의 행을 심는다
        self.switch("tmp-sweep", True)
        for n in WORKERS:
            self.w[n].run("mkdir -p /tmp/vpc-old/in /tmp/vpc-held && head -c 300000 /dev/zero > /tmp/vpc-old/in/big")
            self.w[n].spawn(["sh", "-c", "cd /tmp/vpc-held && exec sleep 3600"], "held")
        time.sleep(2)
        first = self.round("tmp-sweep", short=True)
        assert sorted(pc for pc, _ok, _t in first) == ["", *WORKERS], first
        assert all(ok and "목록만 냈다" in t and "vpc-old" in t for pc, ok, t in first if pc), first
        assert all(self.w[n].run("ls /tmp/vpc-old/in").stdout.split() == ["big"] for n in WORKERS)
        assert not self.trace("tower", "farjobs.py")
        for n in WORKERS:
            [r] = [r for r in self.trace(n, "farjobs.py") if "tmp-sweep" in r["argv"]]
            assert r["real"] == f"{vpc.HOME}/{TOP}/code-{self.code}/farjobs.py", r
        self.cut("w4")
        try:
            got = {pc: (ok, t) for pc, ok, t in self.round("tmp-sweep", short=True)}
        finally:
            self.join("w4")
        self.told["swept"] = got
        assert set(got) == {"", *WORKERS}, got
        assert got["w4"][0] == 1 and got["w4"][1].startswith("건너뜀") and "w4" in got["w4"][1], got
        assert self.w["w4"].run("ls /tmp").stdout.split().count("vpc-old") == 1
        for n in WORKERS[:3]:
            assert got[n][0] == 1 and "목록만" not in got[n][1] and "건너뜀" not in got[n][1], got
            left = self.w[n].run("ls /tmp").stdout.split()
            assert "vpc-old" not in left and "vpc-held" in left, (n, left, got[n])
        self.switch("tmp-sweep", False)
        rows, ran = len(self.runs("tmp-sweep")), [len(self.trace(n, "farjobs.py")) for n in WORKERS]
        files = [self.w[n].run("ls ~/.watchdog/run/far-jobs").stdout for n in WORKERS]
        self.due("tmp-sweep")
        self.turn(True)
        self.turn(True)
        assert len(self.runs("tmp-sweep")) == rows
        assert [len([r for r in self.trace(n, "farjobs.py") if "tmp-sweep" in r["argv"]]) for n in WORKERS] == [2, 2, 2, 1]
        self.told["off"] = [ran, files == [self.w[n].run("ls ~/.watchdog/run/far-jobs").stdout for n in WORKERS]]

    def plugin(self):
        """개인 플러그인의 몸통도 묶음에 실려 작업자에서 돈다."""
        assert MINE, "개인 플러그인이 없다"
        self.switch("jobs-archive", True)
        got = self.round("jobs-archive")
        self.told["plugin"] = got
        assert sorted(pc for pc, _ok, _t in got) == ["", *WORKERS] and all(ok for pc, ok, _t in got if pc), got
        for n in WORKERS:
            assert [r for r in self.trace(n, "farjobs.py") if "jobs-archive" in r["argv"] and f"/code-{self.code}/" in r["real"]]
            assert self.w[n].exists(f"{TOP}/code/plugins/jobs_sweep/FAR_JOBS")
        self.switch("jobs-archive", False)

    def acct(self):
        """작업자의 Claude 로그인을 그 PC 의 회차가 지킨다 — 제 것이라는 표가 있는 사슬만 한 번 갱신한다. 표가 없는 것과 관제소의 것과 같은 사슬은
        안 보낸다. 토큰은 이력에도 관제소의 어느 파일에도 없다."""
        key, w1, top = "claude-login-keep", self.w["w1"], ".watchdog/claude-accounts"
        soon, far = (int((time.time() + s) * 1000) for s in (60, 28800))

        def put(pc, name, rt, ends, home=False):
            at = "" if home else f"{top}/{name}/"
            pc.write(at + (".claude/" if home else "") + ".credentials.json", json.dumps({"claudeAiOauth": {
                "accessToken": MARKED + rt + "-at", "refreshToken": MARKED + rt, "expiresAt": ends, "refreshTokenExpiresAt": far + 20 * 86400_000}}))
            was = json.loads(pc.read(at + ".claude.json") or "{}")
            pc.write(at + ".claude.json", json.dumps({**was, "oauthAccount": {"accountUuid": "u-" + name, "emailAddress": name + "@example.invalid"}}))

        def rt(name):
            return json.loads(w1.read(f"{top}/{name}/.credentials.json"))["claudeAiOauth"]["refreshToken"].removeprefix(MARKED)

        def sent():
            return w1.read("fake/tokens").replace(MARKED, "").split()

        def own(name):
            w1.run([vpc.PYTHON, f"{TOP}/code/plugins/claude_accounts/claude_usage.py", "--own", name])
        self.turn()                                         # 첫 회차가 잡의 행을 심는다
        put(self.tower, "hub", "hub", far, home=True)
        put(self.tower, "pool", "pool", far)
        for n in WORKERS[:3]:
            put(self.w[n], "live" + n, "live" + n, soon, home=True)          # 지금 로그인은 거기 Claude Code 의 것이라 곧 끝나도 안 건드린다
        for name, chain in (("mine", "mine"), ("strange", "strange"), ("twin", "pool")):
            put(w1, name, chain, soon)
        own("mine")
        own("twin")                                         # 사람이 잘못 말했다 — 관제소가 준 표가 이긴다
        self.switch(key, True)
        one = {pc: (ok, t) for pc, ok, t in self.round(key, bad=True)}
        self.told["acct"] = [one]
        assert set(one) == set(WORKERS), one
        assert sent() == ["mine"] and (rt("mine"), rt("strange"), rt("twin")) == ("mine-next", "strange", "pool"), (sent(), one)
        assert one["w1"][0] == 0 and "strange 묶음은" in one["w1"][1] and "갱신하지 않는다" in one["w1"][1], one
        assert one["w2"] == one["w3"] and one["w2"][0] == 1 and "로그인 있음" in one["w2"][1], one
        assert one["w4"][0] == 0 and "로그인이 없다" in one["w4"][1], one
        assert [r for r in self.trace("w1", "farjobs.py") if key in r["argv"] and f"/code-{self.code}/" in r["real"]]
        own("strange")
        two = {pc: (ok, t) for pc, ok, t in self.round(key, bad=True)}
        self.told["acct"].append(two)
        assert sent() == ["mine", "strange"] and rt("mine") == "mine-next" and rt("twin") == "pool", (sent(), two)
        assert two["w1"][0] == 1 and "살아 있는 묶음 mine, strange" in two["w1"][1] and "twin(" in two["w1"][1], two
        assert not any(pc.read("fake/tokens") for pc in (self.tower, self.w["w2"], self.w["w3"], self.w["w4"]))
        assert MARKED not in json.dumps([one, two])
        for pc in (self.tower, w1):
            leak = pc.run(f"grep -rla --exclude-dir=claude-accounts {MARKED} .watchdog", check=False).stdout
            assert not leak, leak
        self.switch(key, False)

    def _home(self, *to):
        p = self.tower.run([vpc.PYTHON, vpc.CODE + "/bin/pc", "home", "edge", *to], env=self.door(), check=False)
        return p.returncode, p.stdout.strip()

    def shove(self):
        """집이 w1 인 저장소의 「지금 push」를 w1 의 프로세스가 당긴다. 세션은 w1 에 하나 뜨고, 띄우는 동안 이력이 그렇다고 말하며 집은 못 옮긴다."""
        w1 = self.w["w1"]
        self.turn()                                         # 첫 회차가 잡의 행을 심는다
        rc, said = self._home("w1")
        assert rc == 0 and "w1 로 바꿨다" in said, (rc, said)
        push = [f"{BIN}/console", "post", "/merge/push", "repo=edge", "confirm=1", "force=1"]
        if w1.exists("fake/at-gate"):
            os.unlink(w1.path("fake/at-gate"))
        starts = len(self.fake("w1", "starts"))
        w1.write("fake/gate", "")
        try:
            p = w1.spawn(push, "push", env={"CLAUDECODE": "1"})
            vpc.wait(lambda: w1.exists("fake/at-gate") or p.poll() is not None, 20, "push 세션을 띄우라는 말이 w1 에 닿는 것")
            assert p.poll() is None, p.text()
            now, move = self.runs("edge-push"), self._home("tower")
            again = w1.run(push, check=False, env={"CLAUDECODE": "1"})
        finally:
            os.unlink(w1.path("fake/gate"))
        self.told["shove"] = [now, move, again.stdout]
        assert len(now) == 1 and "띄우는 중" in now[0][2], now
        assert move[0] and "띄우는 중" in move[1], move
        assert again.returncode == 1 and "503" in again.stdout and "아직 모른다" in again.stdout, (again.returncode, again.stdout)
        assert p.wait() == 0 and "pushed=1" in p.text(), p.text()
        [row, folded], [s] = self.runs("edge-push"), self.fake("w1", "starts")[starts:]
        self.told["shove"] += [row, folded]
        assert "아직 모른다" in folded[2] and row[1] == 1 and "띄우는 중" not in row[2] and s["sid"][:8] in row[2] and "w1 에서" in row[2], row
        self.pusher = s
        vpc.wait(lambda: s["sid"][:8] in self.tower.py("import sessguard\nprint([r['bg'] for r in sessguard.registry_rows()])"), 20, "관제소가 그 세션을 아는 것")
        # 가짜 세션은 발사문을 받고 곧 쉰다 — 게이트를 도는 진짜처럼 일하게 한다
        self.tower.py("import errand, peersock, sessguard\nsock = next(r['sock'] for r in sessguard.registry_rows() if r['bg'] == sys.argv[1])\n"
                      "errand.call('w1', 'chat', {'sock': peersock.split(sock)[1], 'text': '>>loop push'})", s["sid"][:8])
        pushing = "import batch\nprint(batch.running_push_session(batch.catalog_job_id('edge-push')))"
        vpc.wait(lambda: self.tower.py(pushing) == s["sid"][:8], 20, "그 세션이 일하는 것을 아는 것")
        rc, said = self._home("tower")
        assert rc and "살아 있다" in said, (rc, said)
        again = w1.run(push, env={"CLAUDECODE": "1"})
        assert "raced=1" in again.stdout and len(self.fake("w1", "starts")) == starts + 1, again.stdout
        assert not [r for r in self.fake("tower", "starts") if r["sid"] == s["sid"]]
        w1.write("fake/end.push", "")
        vpc.wait(lambda: not self.tower.py(pushing), 20, "턴이 끝난 것을 아는 것")

    def take(self):
        """w1 의 push 세션이 게이트 빨강을 관제소에 청해 맡는다. 하나만 맡고, 관제소에 못 닿으면 모른다(75)다. 맡은 세션은
        턴만 끝나 쉬고 있다 — 게이트의 끝을 기다리는 진짜도 그렇게 선다."""
        w1, s, run = self.w["w1"], self.pusher, "2026-12-26-101500"
        at, rel = time.strftime("%Y-%m-%dT%H:%M:%S%z"), f".watchdog/batch-gate/{run}"
        w1.write(rel + "/unit.log", "SenderTest > 보낸다() FAILED\n")
        w1.write(rel + "/summary.json", json.dumps({"head_sha": "a" * 40, "started": at, "finished": at, "lanes": [
            {"key": "unit", "status": "fail", "log": f"{vpc.HOME}/{rel}/unit.log"}]}))
        w1.write(".watchdog/batch-gate/last.json", json.dumps({"out": f"{vpc.HOME}/{rel}", "status": "fail", "head_sha": "a" * 40}))
        cmd = re.search(r"`(\S+/bin/push-take)`", s["text"])[1].replace("~", vpc.HOME, 1)       # 발사문이 적은 그 자리의 것

        def ask(sid):
            p = w1.run(cmd, check=False, timeout=240, env={"CLAUDE_CODE_SESSION_ID": sid})
            return p.returncode, p.stdout
        first, second, again = ask(s["sid"]), ask("other-session"), ask(s["sid"])
        self.told["take"] = [first, second]
        assert first[0] == 0 and "[네 몫] unit: SenderTest > 보낸다()" in first[1] and "이슈 #" in first[1], first
        assert second[0] == 3 and "남이 다 맡았다" in second[1] and "[남의 몫 #" in second[1] and "[네 몫]" not in second[1], second
        assert again[0] == 0 and "[네 몫]" in again[1], again
        marks = self.tower.run("cat .watchdog/push-gate/*/repair.launched").stdout.splitlines()
        assert len(marks) == 1 and marks[0].endswith("@" + s["sid"]), marks
        self.cut("w1")
        try:                                                # 다시 묻는 3분은 줄인다
            p = w1.run([vpc.PYTHON, "-c", "import runpy, sys\nm = runpy.run_path(sys.argv[1])\nm['main'].__globals__.update(LATE_SEC=3, STEP_SEC=1)\n"
                        "sys.exit(m['main'](['push-take']))", cmd], check=False, env={"CLAUDE_CODE_SESSION_ID": "third"})
        finally:
            self.join("w1")
        self.told["take"].append([p.returncode, p.stdout])
        assert p.returncode == 75 and "고치지 마라" in p.stdout, (p.returncode, p.stdout)
        assert self.tower.run("cat .watchdog/push-gate/*/repair.launched").stdout.splitlines() == marks

    def copies(self):
        """브레이크의 값이 작업자의 훅에 닿는다. 바뀐 때와 다시 이어진 때만 보낸다."""
        at, w = ".watchdog/subagent-brake.json", self.w["w3"]

        def put(cut):
            self.tower.py("import defaults, subbrake, tracker\nc = tracker.connect()\ndefaults.put(c, 'subagent.brake_cut', sys.argv[1])\nc.commit()\nassert subbrake.export(c)", cut)
            vpc.wait(lambda: w.read(at) and w.read(at) == self.tower.read(at), 40, "브레이크의 값이 w3 에 놓이는 것")

        def seat():
            s = os.stat(w.path(at))
            return s.st_ino, s.st_mtime_ns
        put("200000")
        put("150000")
        if os.path.exists(HOOK):
            shutil.copy(HOOK, w.path("guard.py"))
            said = w.run([vpc.PYTHON, "-c", "import json, os, sys\nsys.path.insert(0, os.path.expanduser('~'))\nimport guard\nprint(json.dumps(guard.load_sub_cfg()))"]).stdout
            self.told["brake"] = json.loads(said)
            assert 150000 in json.loads(said).values(), said
        was = seat()
        time.sleep(25)                                      # 보는 사이(10초)를 두 번 넘긴다
        assert seat() == was, "안 바뀐 값을 다시 놓았다"
        self.cut("w3")
        self.join("w3")
        vpc.wait(lambda: seat() != was, 30, "다시 이어져 한 번 더 놓는 것")
        was = seat()
        time.sleep(15)
        assert seat() == was

    def load(self):
        """w1 에서 도는 일의 CPU 가 관제소의 이슈 목록에 제 이슈로 선다. 낮추기는 w1 까지 가고, 못 낮춘 까닭은 누른 사람에게 선다."""
        s, other = self.start("mid", "w1"), self.start("land", "w1")
        pid = self.sh("w1", "setsid nice -n 5 sh -c 'while :; do :; done' > /dev/null 2>&1 & echo $!", s=s)["out"].split()[-1]
        last = {}

        def seen():
            code, page = self._ask("GET", "/issues/load")
            last.update(json.loads(page) if code == 200 else {"code": code})
            return last.get("issues", {}).get(str(s["iid"]), {}).get("cpu", 0) > 0.5
        try:
            vpc.wait(seen, 60, "w1 의 CPU 가 관제소에 서는 것")
        except AssertionError as e:
            raise AssertionError(f"{e}\n{last}") from None
        self.told["far_cpu"] = last["issues"]
        assert last["issues"].get(str(other["iid"]), {}).get("cpu", 0) < 0.2 and last["issues"][str(s["iid"])]["pcs"].keys() == {"w1"}, last
        code, page = self.post(f"/issues/{s['iid']}/lower", fmt="json")
        self.told["low"] = [code, page[-600:]]
        assert "w1" in page and "systemd 없음" in page, (code, page[-1500:])
        assert not json.loads(self.tower.py("import issuelow, json\nprint(json.dumps(sorted(issuelow.far_lowered())))")), "못 낮춘 것을 낮췄다고 적었다"
        assert not json.loads(self.w["w1"].read(".watchdog/issueload-low.json") or "{}").get(str(s["iid"]), {}).get("orig")
        logs = self.rows(s["iid"])["logs"]
        self.told["low_log"] = logs[-2:]
        assert not any(x.startswith("[낮추기]") for x in logs), logs          # 아무것도 안 바뀐 거절은 화면이 말하고 로그에는 낮췄다는 줄이 없다
        code, page = self.post(f"/issues/{s['iid']}/restore", fmt="json")
        self.told["restore"] = [code, page[-400:]]
        self.sh("w1", f"kill -9 -{pid} || kill -9 {pid}", s=s)

    def heavy(self):
        """w1 의 세션이 부른 `pc-run` — 작업자는 모두 무거운 시험을 안 받고(자리 0), w1 에서 관제소 PC 로 갈 길은 없다. 줄은 아무 데도 안 부르고,
        받게 둔 PC 가 등록부에 없으니(`heavyline.grace`) w1 이 제 `heavy.lock` 을 쥐고 바로 차례 없이 돈다. 원장은 부른 PC 를 w1 로 적고 관제소에는 아무것도 안 돈다."""
        s = self.start("push", "w1")
        self.w["w1"].write("fake/hold-heavy", "")
        t = time.monotonic()
        self.sh("w1", f"cd {PROJ}; (setsid {vpc.PYTHON} {vpc.CODE}/bin/pc-run heavy > ~/fake/heavy.out 2>&1; echo rc=$? >> ~/fake/heavy.out) > /dev/null 2>&1 & echo 띄움", s=s)
        try:
            try:
                vpc.wait(lambda: self.w["w1"].read("fake/heavy"), 60, "w1 에서 무거운 시험이 도는 것")
            except AssertionError as e:
                raise AssertionError(f"{e}\n{self.w['w1'].read('fake/heavy.out')}\n{self.sql('SELECT * FROM pc_run')}") from None
            self.told["heavy_sec"] = round(time.monotonic() - t, 1)
            row = self.sql("SELECT * FROM pc_run ORDER BY id DESC LIMIT 1")[0]
            self.told["pc_run"] = {k: row[k] for k in ("pc", "src_pc", "state", "kind", "caller", "issue_id")}
            assert row["src_pc"] == "w1" and row["kind"] == "heavy" and row["pc"] == "w1" and row["issue_id"] == s["iid"], row
            said = self.w["w1"].read("fake/heavy.out")
            assert not row["called"] and self.told["heavy_sec"] < pcrun.DOWN_GRACE_S and f"PC-RUN {pcrun.NO_PC} — 차례 없이" in said, (row, said)
            assert self.w["w1"].py("import pcrun\nprint(pcrun.heavy_slot(wait_s=0))").strip() == "None"      # 도는 동안 혼자 쥔다
            assert not self.tower.read("fake/heavy") and not self.sql("SELECT id FROM pc_run WHERE pc='tower' AND state='running'")
            self.told["board"] = board = self.tower.run([vpc.PYTHON, vpc.CODE + "/bin/pc", "list"], env=self.door()).stdout
            assert any(ln.startswith("tower ") and "도는 중" not in ln for ln in board.splitlines()), board      # 「받는다」는 이 기계의 부하에 따라 갈린다
        finally:
            os.unlink(self.w["w1"].path("fake/hold-heavy"))
        vpc.wait(lambda: "rc=" in self.w["w1"].read("fake/heavy.out"), 60, "무거운 시험이 끝나는 것")
        assert "rc=0" in self.w["w1"].read("fake/heavy.out"), self.w["w1"].read("fake/heavy.out")
        assert self.sql("SELECT src_pc, rc FROM pc_run WHERE id=?", row["id"]) == [{"src_pc": "w1", "rc": 0}]

    def fail(self):
        """집인 w1 의 게이트가 빨강이면 관제소의 알림 하나다 — 막 띄운 w2 의 쉬는 세션을 멈추고 그 자리에서 수리를 띄웠다는 것이다(이슈 #20779)."""
        self.to("w1")
        job = self.fork("fail", "fail.py", "# 빨강")
        self.ask(job)
        self.until(job["branch"], "failed")
        ask = "SELECT kind, title, body FROM notification WHERE issue_id=? AND kind='merge_fail'"
        vpc.wait(lambda: self.sql(ask, job["iid"]), 60, "머지 실패의 알림이 관제소에 서는 것")
        self.worker("--tick")
        self.idle()
        got = self.sql(ask, job["iid"])
        self.told["fail"] = got
        assert len(got) == 1 and "red" in got[0]["title"] and re.search(r"수리 세션 \w+ 발사", got[0]["body"]), got
        assert not self.sql("SELECT key FROM setting WHERE key LIKE '%notify.%' AND value LIKE '%proj%'")

    def unit(self):
        """systemd 노릇 — 배포가 부르면 다리 넷을 다시 띄운다."""
        while not self.done:
            if self.tower.exists("fake/restart-links"):
                os.unlink(self.tower.path("fake/restart-links"))
                for n in WORKERS:
                    self.link[n].signal(signal.SIGTERM)
                for n in WORKERS:
                    self.link[n].wait()
                    self.link[n] = self.lab.bridge(self.tower, n, feed=True, errand=True)
                self.turns += 1
            time.sleep(0.05)

    def again(self, turns):
        """배포가 다리를 `turns` 번째 다시 띄웠고 넷이 모두 일을 받을 때까지."""
        vpc.wait(lambda: self.turns >= turns, 60, f"다리를 {turns}번째 다시 띄우는 것")
        for n in WORKERS[:3]:
            self.coded(n, self.want())
        vpc.wait(lambda: (r := self.link["w4"].row()).get("code", {}).get("at") == self.want() and r["errand"]["up"], 60, "w4 의 코드")    # w4 에는 저장소가 없다

    def deploys(self):
        return self.tower.read("fake/deploys").split()

    def laid(self, n):
        """그 PC 에 놓인 코드의 바이트를 거기서 잰 값 — 지문의 이름이나 표시를 안 믿는다."""
        return self.w[n].run(f"cd ~/{TOP}/code/ && find . -name __pycache__ -prune -o -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum").stdout.split()[0]

    def ship(self):
        """w1 이 집인 저장소의 머지가 관제소의 배포 한 번이 된다. 도는 동안 w1 은 다음 것을 안 집고, 새 코드가 놓이면 새 코드의 워커가 잇는다.
        확인이 지는 배포는 작업자의 코드를 안 바꾸고 알림 하나로 끝난다."""
        self.to("w1")
        self.done, self.turns = False, 0
        self.tower.py("import tarfile\ntarfile.open(os.path.expanduser(sys.argv[1])).extractall(os.path.expanduser('~/dep'), filter='data')",
                      f"~/.watchdog/run/pc-code/{self.want()}.tgz")
        for name in ("jobs_sweep", "claude_accounts"):      # 배포 사본에는 개인 묶음이 없다 — 따로 실린다
            shutil.rmtree(self.tower.path("dep/code/plugins/" + name), ignore_errors=True)
        threading.Thread(target=self.unit, daemon=True).start()
        try:
            self._ship()
        finally:
            if self.tower.exists("fake/hold-deploy"):
                self.go("tower", "deploy")
            self.done = True

    def _ship(self):
        jobs = {n: self.fork(n, "shipped.txt" if n != "ship2" else "ship2.py", {"ship1": "둘째 판", "ship2": "둘", "ship3": "못뜬다"}[n]) for n in ("ship1", "ship2")}
        old, was = self.want(), self.laid("w1")
        self.hold("tower", "deploy")
        n0 = len(self.deploys())
        self.ask(jobs["ship1"])
        self.until(jobs["ship1"]["branch"], "merged")
        self.at("tower", "deploy")
        gates, ran = self.gates("w1"), len(self.trace("w1", "merge_worker.py"))
        self.ask(jobs["ship2"])
        time.sleep(5)
        assert self.mreq(jobs["ship2"]["branch"])["state"] == "approved" and self.gates("w1") == gates, "배포가 도는데 다음 행을 집었다"
        self.go("tower", "deploy")
        vpc.wait(lambda: self.want() != old, 60, "배포가 새 코드를 짓는 것")
        new = self.want()
        self.again(1)
        assert len({self.laid(n) for n in WORKERS}) == 1 and self.laid("w1") != was
        assert self.w["w2"].read(TOP + "/code/CLAUDE.md") == self.w["w1"].read(TOP + "/code/CLAUDE.md") == "둘째 판\n"
        self.until(jobs["ship2"]["branch"], "merged", 60)   # 5분 점검을 안 부른다 — 배포의 끝이 깨운다
        hands = self.trace("w1", "merge_worker.py")[ran:]
        self.told["hands"] = [r["real"].split("/")[-2][:13] for r in hands]
        assert hands and f"/code-{new}/" in hands[-1]["real"], hands
        vpc.wait(lambda: len(self.deploys()) == n0 + 2, 60, "둘째 머지의 배포")
        self.settled()
        self.again(2)
        tips = self.deploys()[n0:]
        assert all(self.tower.run(["git", "-C", PROJ, "merge-base", "--is-ancestor", jobs[n]["tip"], tip], check=False).returncode == 0
                   for n, tip in zip(("ship1", "ship2"), tips)), tips
        # 확인이 지는 배포
        job = self.fork("ship3", "shipped.txt", "못뜬다")
        was, want, n0 = {n: self.laid(n) for n in WORKERS}, self.want(), len(self.deploys())
        self.ask(job)
        self.until(job["branch"], "merged")
        ask = "SELECT title, body FROM notification WHERE issue_id=? AND title LIKE '%배포%'"
        vpc.wait(lambda: self.sql(ask, job["iid"]), 90, "배포 실패의 알림")
        self.settled()
        for _ in range(2):
            self.worker("--tick")
            self.settled()
        time.sleep(12)                                      # 다리는 배포 사본이 바뀌었나를 10초마다 본다
        got = self.sql(ask, job["iid"])
        self.told["ship_fail"] = got
        assert len(got) == 1 and "실패" in got[0]["title"], got
        assert len(self.deploys()) == n0 + 1, self.deploys()
        assert {n: self.laid(n) for n in WORKERS} == was and self.want() == want

    def settled(self):
        """배포의 할 일이 비고 워커가 모두 끝날 때까지."""
        vpc.wait(lambda: not self.sql("SELECT key FROM setting WHERE key LIKE '%deploy.%' AND value LIKE '%\"proj\"%'"), 90, "배포의 할 일이 끝나는 것")
        self.idle()

    def beat(self):
        """저장소가 선언한 작업은 집인 w1 에서 돌고 관제소의 이력이 끝난 것으로 선다."""
        self.to("w1")
        self.turn()                                         # 선언의 작업은 배치 회차가 행으로 심는다
        [row] = self.sql("SELECT id, key, enabled FROM batch_job WHERE repo_key='proj'")
        if not row["enabled"]:
            self.switch(row["key"], True)
        got = self.round(row["key"])
        self.told["beat"] = got
        assert self.w["w1"].read("fake/beat").split() == [PROJ] and not self.tower.read("fake/beat") and not self.w["w2"].read("fake/beat"), got
        assert [x for x in got if x[0]] == [("w1", 1, "뛰었다")] and all(ok for _pc, ok, _t in got), got

    def why(self, name):
        got = [super(Stage, self).why(n) for n in {"load": ("mid",), "heavy": ("push",), "fail": ("fail",), "ship": ("ship1", "ship2", "ship3")}.get(name, ())]
        return "\n".join(got + ["── w1 의 워커\n" + self.w["w1"].read(".watchdog/merge-worker.log")[-2500:]] if got else [])


SCENES = (("equip",), ("swept",), ("plugin",), ("acct",), ("copies", "load"), ("heavy",), ("beat",), ("shove",), ("take",), ("ship",), ("fail",))         # 빨강은 그 저장소의 머지를 세우니 맨 뒤다


def _play():
    if why := vpc.missing():
        return {"skip": why}
    got, told, tails, picked = {}, {}, "", os.environ.get("VPC_DECIDE_ONLY", "").split()
    with vpc.Lab(sweep=True) as lab:
        box, t0 = [], time.monotonic()
        for names in (("setup",), *SCENES):
            names = tuple(n for n in names if (n in ("setup", "equip") or not picked or n in picked) and (n != "plugin" or MINE) and (n != "acct" or ACCT)
                          and (n not in ("shove", "take") or PUSHES)
                          and (n != "take" or not got.get("shove", "안 돌았다")))
            if not names:
                continue
            got.update(lab.together({n: (lambda: box.append(Stage(lab))) if n == "setup" else getattr(box[0], n) for n in names}))
            told["+".join(names)] = round(time.monotonic() - t0, 1)
            if any(got[n] for n in names):
                tails = lab.tails()
                if names[0] in ("setup", "equip"):
                    break
                for n in names:
                    got[n] += got[n] and "\n" + box[0].why(n)
        told = {**(box[0].told if box else {}), "marks": told, "load": os.getloadavg()[0]}
    print("정하기만 하는 관제소:", json.dumps(told, ensure_ascii=False))
    return {"bad": got, "tails": tails, "told": told}


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    got = vpc.once(tmp_path_factory, "decide", _play)
    if "skip" in got:
        pytest.skip(f"가상 PC 를 못 세운다 — {got['skip']}")

    def check(*names):
        bad = [f"[{n}]\n{got['bad'][n]}" for n in ("setup", "equip", *names) if got["bad"].get(n)]
        if bad:
            pytest.fail("\n".join(bad) + "\n" + json.dumps(got["told"], ensure_ascii=False) + "\n" + got["tails"], pytrace=False)
        assert all(n in got["bad"] for n in names), "앞 장면이 져서 안 돌았다"
    return check


def test_a_job_runs_on_each_worker_and_a_cut_one_is_skipped_with_the_reason(play):
    play("swept")


@pytest.mark.skipif(not MINE, reason="개인 묶음(WATCHDOG_PERSONAL_SRC)에 작업자에서 도는 플러그인이 없다")
def test_a_personal_plugin_runs_from_the_bundle(play):
    play("plugin")


def test_the_brake_value_reaches_the_hook_of_a_worker_only_when_it_changes(play):
    play("copies")


def test_the_load_of_a_worker_stands_under_its_issue_and_a_refused_lowering_is_told(play):
    play("load")


def test_pc_run_of_a_worker_session_knows_its_pc(play):
    play("heavy")


def test_a_failed_merge_at_the_home_is_one_alert_of_the_hub(play):
    play("fail")


def test_a_merge_at_the_home_is_deployed_by_the_hub_and_a_failed_check_changes_no_worker(play):
    play("ship")


def test_a_declared_job_runs_at_the_home(play):
    play("beat")


@pytest.mark.skipif(not ACCT, reason="개인 묶음(WATCHDOG_PERSONAL_SRC)에 다른 PC 의 로그인을 아는 계정 플러그인이 없다")
def test_a_worker_keeps_only_its_own_logins_alive_and_no_token_leaves_it(play):
    play("acct")


NEEDS_PUSH = pytest.mark.skipif(not PUSHES, reason="발행본은 push 잡을 넣는 프로젝트 플러그인을 뺀다 — 같은 커밋을 작업 체크아웃에서 쟀다")


@NEEDS_PUSH
def test_a_push_session_starts_once_at_the_home_and_the_home_stays_meanwhile(play):
    play("shove")


@NEEDS_PUSH
def test_a_push_session_of_a_worker_takes_the_red_through_the_hub(play):
    play("take")
