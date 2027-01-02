"""관제소를 다른 PC 로 옮긴다(이슈 #20676 판 8, 설계서 11.3절) — `bin/console-move` 의 몸통. PC 마다의 일은 `seat.py` 가 하고 여기는 차례와 되돌리기만 정한다.

    prepare  갖출 것 → 코드·상태·비밀값을 미리 보낸다(관제소는 그대로 돈다)
    hold     멈추고 도는 것이 끝나기를 기다린다(한도 `WAIT_SEC`). 그사이 끝난 배포가 바꾼 코드와 유닛을 다시 보낸다
    stop → yield → send → sit → link      콘솔을 끄고, 옛 자리를 내리고, 마지막으로 보내고, 새 자리를 올리고, 잇는다(모두 `LIMIT_SEC` 안)
    go       푼다. 여기부터는 되돌리지 않고 앞으로만 마친다

- **걸음은 하기 앞에 장부(`move/state.json`)에 적는다.** 적힌 걸음은 「했을 수 있다」이고 안 적힌 걸음은 「안 했다」다. `undo` 는 그것만 보고 거꾸로 걷는다.
- **마지막으로 보내기는 옛 자리를 내린 뒤다.** 그 앞에 뜨면 뜬 뒤에 이 PC 의 프로그램이 옛 DB 에 쓴 것이 말없이 사라진다. 내린 뒤에는 새로 열려는 것이 졌다고 듣는다.
- **끊긴 ssh 는 「했는지 모른다」다.** 그 PC 의 `facts` 가 답할 때까지 묻고, 답하면 같은 부탁을 다시 넣는다(`seat` 의 동사는 두 번 해도 같다). 짐작으로 옛 자리를 되켜지 않는다:
  새 자리에 앉으라고 한 번이라도 말했으면 `rise` 가 답해야 옛 자리를 켠다. 그 PC 가 꺼진 것을 사람이 알면 `--undo --lost` 다.
- 바깥에 닿는 일(ssh, rsync, 이 PC 의 `seat.py`, 시계)은 `hands` 하나를 지난다. 비밀값은 rsync 로만 가고 명령줄, 장부, 까닭에는 이름만 든다."""
import argparse
import contextlib
import datetime
import fcntl
import glob
import json
import os
import re
import secrets
import shlex
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

import config
import copystate
import deploymark
import hold
import owner
import pccode
import pcs
import seat
import sitecfg
import wdhome

WD = os.path.dirname(os.path.abspath(__file__))
WAIT_SEC, LIMIT_SEC, BACK_SEC = 1800, 600, 300
CALM_SEC = 5                    # 이만큼 두고 두 번 이어 비어야 다 끝난 것이다(`hold.busy`)
ASK_SEC = 3                     # 다시 묻는 사이
CLOCK_WARN, CLOCK_BLOCK = 2, 30
MEMORY_MIN = 3 << 30
BENCH = ".cache/watchdog-move"  # 재는 데 쓰는 DB 사본의 자리(홈에서). 상태 뿌리 밖이어야 한다(`movebench`)
HOST_KEYS = "/etc/ssh/ssh_host_*_key.pub"
SAME = ("seat.py", "console_move.py", "hold.py", "owner.py", "front.py", "quarantine.py", "hubturn.py", "tracker.py", "pclink.py", "pcagent.py", "homefiles.py", "movebench.py", "pccode.py")      # 두 PC 의 판이 같아야 하는 것
SSH = ("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3")
RSYNC_OK = (0, 24)              # 24: 보내는 사이 사라진 파일


class Stop(Exception):
    """더 못 간다 — 까닭 한 줄."""


class Lost(Stop):
    """답을 못 들었다. 했는지 모른다."""


class Hands:
    """바깥에 닿는 것 전부. 시험이 통째로 바꾼다."""
    @staticmethod
    def run(argv, data=None, sec=60, env=None):
        if wdhome.in_pytest():
            raise wdhome.LiveStateInTest(f"시험 안에서 진짜 명령을 부르려 했다 — {argv[0]}")
        try:
            p = subprocess.run(argv, input=data, stdin=None if data is not None else subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                               timeout=max(1, sec), env={**os.environ, "LC_ALL": "C", **(env or {})})
        except subprocess.TimeoutExpired:
            return 124, "", "시한을 넘겼다"
        except OSError as e:
            return 127, "", f"{argv[0]}: {e.strerror}"
        return p.returncode, p.stdout, p.stderr

    def ssh(self, target, command, data=None, sec=60):
        return self.run([*SSH, "--", target, command], data, sec)

    def rsync(self, args, sec=3600):
        return self.run(["rsync", "--modify-window=-1", "-e", shlex.join(SSH), *args], None, sec)     # 크기와 초가 같은 새 글도 간다

    def near(self, script, words, data=None, sec=60):
        return self.run([sys.executable, os.path.join(WD, script), *words], data, sec)

    @staticmethod
    def dial(host, port):
        """그 문이 열리나."""
        try:
            socket.create_connection((host, int(port)), 5).close()
            return True
        except (OSError, ValueError):
            return False

    now, clock, sleep = staticmethod(time.time), staticmethod(time.monotonic), staticmethod(time.sleep)


hands = Hands()


def say(text):
    print(text, flush=True)


def _iso(t=None):
    return datetime.datetime.fromtimestamp(hands.now() if t is None else t).astimezone().isoformat(timespec="seconds")


def _last(text):
    return " ".join((text.strip().splitlines() or [""])[-1].split())[:200]


def _heard(rc, out, err, who):
    """동사의 답 → 사전. 답이 없으면 `Lost`, 못 했다는 답이면 `Stop`."""
    for line in reversed(out.splitlines()):
        if line.startswith("{"):
            with contextlib.suppress(ValueError):
                got = json.loads(line)
                if got.get("ok"):
                    return got
                raise Stop(f"{who}: {got.get('why')}")
    raise Lost(f"{who}: 답이 없다(rc={rc}) {_last(err)}".rstrip())


# ── 장부 ────────────────────────────────────────────────────────────────────

def _path(*parts):
    return wdhome.path("move", *parts)


def _put(name, d):
    path = wdhome.own_in_test(_path(name))
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + name + ".", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def ledger():
    """장부, 없으면 None. 있는데 못 읽으면 `Stop` 이다."""
    try:
        with open(_path("state.json"), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("steps"), list) and isinstance(d.get("end"), str):
            return d
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        pass
    raise Stop(f"장부({_path('state.json')})를 못 읽는다 — 무엇인지 보고 옮긴 뒤 다시 한다")


@contextlib.contextmanager
def _alone():
    """옮기는 명령은 한 번에 하나다."""
    path = wdhome.own_in_test(_path("move.lock"))
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop("옮기는 명령이 이미 돈다 — bin/console-move --status 로 본다") from None
        yield
    finally:
        os.close(fd)


# ── 새 자리에서 도는 손(`--far`) ────────────────────────────────────────────

def _far_hosts(ask):
    """`known_hosts` 의 줄. `do` 가 look 이면 없는 줄만 말하고, add 는 더하고, drop 은 그 줄들만 뺀다."""
    path, lines = os.path.realpath(os.path.expanduser("~/.ssh/known_hosts")), [x for x in ask["lines"] if isinstance(x, str) and "\n" not in x]
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            had = f.read()
    except FileNotFoundError:
        had = ""
    rows = had.splitlines()
    todo = [x for x in lines if (x in rows) == (ask["do"] == "drop")]
    if ask["do"] != "look" and todo:
        text = "".join(x + "\n" for x in (rows + todo if ask["do"] == "add" else [r for r in rows if r not in todo]))
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        seat._put(path, text.encode("utf-8", "surrogateescape"))
    return {"lines": todo}


def _far_knock(ask):
    """관제소 열쇠로 그 PC 의 짝에 닿나 — 짝이 무슨 답이든 JSON 으로 하면 닿은 것이다."""
    _rc, out, err = hands.run([*SSH, "-o", "StrictHostKeyChecking=yes", "-o", "IdentitiesOnly=yes", "-i", ask["key"], "--", ask["target"], "owner"], None, 30)
    return {"in": any(x.startswith("{") for x in out.splitlines()), "err": _last(err)}


def _where(target):
    got = dict(x.split(" ", 1) for x in hands.run(["ssh", "-G", "--", target], None, 10)[1].splitlines() if " " in x)
    return [got.get("user", ""), got.get("hostname", ""), got.get("port", "22")]


def _far_reach(ask):
    """ssh 대상들이 이 PC 에서 어디로 풀리고 문이 열리나 → `{"at": {대상: {"to": [사용자, 주소, 포트], "open"}}}`."""
    out = {}
    for t in ask["targets"]:
        to = _where(t)
        out[t] = {"to": to, "open": hands.dial(to[1], to[2])}
    return {"at": out}


def _far_linked(ask):
    """새 관제소가 그 PC 의 산 목록을 들었나. 아직이면 `why` 가 무엇을 기다리나다."""
    import mirror
    got = mirror.live(ask["pc"])
    fresh = got.rows is not None and got.age is not None and got.age < 60 and not got.lost
    return {"rows": len(got.rows), "why": ""} if fresh else {"rows": None, "why": _waiting(ask["pc"])}


def _waiting(pc):
    """그 PC 로 가는 다리가 지금 어디서 서 있나 — 다리가 적은 상태 파일로 말한다."""
    import pclink
    row = next((r for r in pclink.links() if r["name"] == pc), None)
    if row is None or not row["alive"]:
        return f"{pc} 로 가는 다리가 뜨기를 기다린다"
    code = row.get("code") if isinstance(row.get("code"), dict) else {}
    if code.get("why"):
        return f"{pc} 에 작업자의 코드를 놓기를 기다린다 — {code['why'].removeprefix('[pccode] ')}"
    if row["state"] != pclink.LINKED:
        return f"{pc} 로 가는 다리가 이어지기를 기다린다" + (f" — {row['why']}" if row["why"] else "")
    if code.get("now"):
        return f"{pc} 에 작업자의 코드를 놓기를 기다린다 — {pclink._Code.SAY.get(code['now'], code['now'])}"
    return f"{pc} 의 산 세션 목록을 기다린다"


def _far_source(ask):
    """새 자리의 원본(명령 폴더가 든 저장소 사본)으로 작업자에 줄 코드를 지을 수 있나 → `{"why": 못 짓는 까닭, "files": {이름: 지문}}`."""
    try:
        return {"why": "", "files": pccode.source(ask["src"])}
    except pccode.Failed as e:
        return {"why": str(e), "files": {}}


def _far_local(_ask):
    """앞서 관제소이던 때 이 PC 만의 사이트 값."""
    for n in seat._past():
        path = wdhome.path("was-console", n, "site.local.toml")
        return {"local": sitecfg.load_one(path) if os.path.isfile(path) else {}}
    return {"local": {}}


def _far_keep(ask):
    _put("state.json", ask["book"])
    return {}


FAR = {"hosts": _far_hosts, "knock": _far_knock, "reach": _far_reach, "linked": _far_linked, "source": _far_source, "local": _far_local, "keep": _far_keep}


def _far_main(verb):
    try:
        got = {"ok": True, **FAR[verb](json.loads(sys.stdin.read() or "{}"))}
    except wdhome.LiveStateInTest:
        raise
    except Exception as e:  # noqa: BLE001 — 답은 늘 한 줄 JSON 이다. 예외의 글에 받은 값이 섞일 수 있어 종류만 말한다
        got = {"ok": False, "why": f"{verb}: {type(e).__name__}"}
    print(json.dumps(got, ensure_ascii=False), flush=True)
    return 0 if got["ok"] else 1


# ── 옮기기 ──────────────────────────────────────────────────────────────────

def _at_home(path):
    """이 PC 의 자리 → rsync 의 상대 자리. 홈 아래면 상대 PC 의 홈에서 같은 자리다."""
    p, me = os.path.abspath(os.path.expanduser(path)), os.path.expanduser("~").rstrip("/") + "/"
    return p[len(me):] if p.startswith(me) else p


def _escape(name):
    return re.sub(r"([*?\[\\])", r"\\\1", name)


class Trip:
    """옮기기 한 번. `book` 은 장부이고 `end` 가 빈 동안 이 프로세스가 쥔다."""

    def __init__(self, book):
        self.book, self.grip, self.end_at, self.codes, self.silent = book, None, None, {}, False

    @property
    def target(self):
        return self.book["ssh"]

    # 장부
    def save(self):
        _put("state.json", self.book)

    def own(self):
        self.book.update(pid=os.getpid(), born=copystate._proc_start(os.getpid()) or "")
        self.save()

    def began(self, name):
        return any(s["name"] == name for s in self.book["steps"])

    @contextlib.contextmanager
    def step(self, name):
        row = {"name": name, "at": _iso(), "done_at": "", "note": ""}
        self.book["steps"].append(row)
        self.save()
        say(f"[{name}] 시작")
        yield row
        row["done_at"] = _iso()
        self.save()

    def left(self, most=3600):
        """남은 초(`most` 까지). 한도를 넘겼으면 `Stop`."""
        if self.end_at is None:
            return most
        if (sec := self.end_at - hands.clock()) <= 0:
            raise Stop("한도를 넘겼다")
        return min(sec, most)

    # 부르기
    def near(self, verb, ask=None, sec=300):
        return _heard(*hands.near("seat.py", [verb], json.dumps(ask or {}), self.left(sec)), f"{self.book['from']} {verb}")

    def far(self, verb, ask=None, sec=300, script="seat.py"):
        words = f"python3 {pccode.PLACE}/{script} " + ("--far " if script != "seat.py" else "") + shlex.quote(verb)
        return _heard(*hands.ssh(self.target, words, json.dumps(ask or {}), self.left(sec)), f"{self.book['to']} {verb}")

    def hand(self, verb, ask, sec=60):
        return self.far(verb, ask, sec, "console_move.py")

    def sure(self, verb, ask):
        """바꾸는 동사를 새 자리에. 답이 끊기면 `facts` 가 답할 때까지 물은 뒤 같은 부탁을 다시 넣는다."""
        while True:
            try:
                return self.far(verb, ask)
            except Lost as e:
                say(f"  {e} — 했는지 모른다. 그 PC 에 묻는다")
                self.facts()
            except Stop as e:
                if "아직 돈다" not in str(e):       # 끊긴 앞의 부탁이 그 PC 에서 마저 도는 중이다
                    raise
            self.pause()

    def pause(self):
        self.left()
        hands.sleep(ASK_SEC)

    def facts(self):
        """새 자리의 지금. 답할 때까지 묻는다."""
        while True:
            try:
                got = self.far("facts", {}, 60)
                self.silent = False
                return got
            except Lost:
                first, self.silent = not self.silent, True
                if first and self.end_at is not None:
                    say(f"  {self.book['to']} 가 답하지 않는다. 길어야 {max(1, round(self.left() / 60))}분 더 묻는다")
                self.pause()

    def lost_way(self):
        """묻다 만 까닭 뒤에 붙일 말. 그 PC 가 꺼졌으면 같은 명령을 되풀이해도 안 끝난다."""
        return f". {self.book['to']} 가 끝내 답하지 않았다. 그 PC 가 꺼진 것이 맞으면 bin/console-move --undo --lost 가 이 PC 를 다시 관제소로 켠다" if self.silent else ""

    def rsync(self, args, sec=3600):
        rc, _out, err = hands.rsync(args, self.left(sec))
        if rc not in RSYNC_OK:
            raise Stop(f"rsync 가 졌다(rc={rc}) — {_last(err)}")

    # 0 준비
    def mirror(self, tops, to, rels, link=(), keep=()):
        """`tops` 아래의 `rels`(폴더는 `/` 로 끝난다)만 새 자리의 `to` 에 똑같이. 둘에 다 있으면 앞의 것이다. 목록에 없는 것은 거기서 지운다(`keep` 은 남긴다)."""
        rules = []
        for rel in rels:
            parts = rel.rstrip("/").split("/")
            rules += ["--include=/" + "/".join(map(_escape, parts[:i])) + "/" for i in range(1, len(parts))]
            rules.append("--include=/" + _escape(rel.rstrip("/")) + ("/***" if rel.endswith("/") else ""))
        self.rsync(["-a", "--delete", "--delete-excluded", *(f"--filter=P /{_escape(n)}" for n in keep), *dict.fromkeys(rules), "--exclude=*",
                    *(f"--link-dest={d}" for d in link), *(t.rstrip("/") + "/" for t in tops), f"{self.target}:{to}/"])

    def state(self, cargo, room, was=None):
        """상태 폴더와 비밀값과 DB. 두 번째부터는 바뀐 것만 간다. `was` 는 이 PC 가 내려놓은 번호다(`seat.cargo`)."""
        home, dbs = [], {}
        out = [i["to"][4:] for i in cargo["items"] if i["to"].startswith("out/")]
        for i in cargo["items"]:
            if i["kind"] == "db":
                dbs[i["to"][5:]] = i["from"]
            elif i["to"].startswith("home/"):
                home.append(i["to"][5:] + ("/" if i["kind"] == "dir" else ""))
        self.mirror([*([wdhome.path("was-console", str(was))] if was else []), wdhome.root()], room["home"], home, dict.fromkeys(os.path.dirname(d) for ds in room["link_dest"].values() for d in ds), dbs)
        self.mirror([os.path.expanduser("~")], room["out"], out)
        tray = wdhome.own_in_test(_path("out"))
        os.makedirs(tray, mode=0o700, exist_ok=True)
        try:
            for n, path in dbs.items():
                self.left()
                _copy_db(path, os.path.join(tray, n))
                self.rsync(["-a", os.path.join(tray, n), f"{self.target}:{room['home']}/{n}"])
        finally:
            for n in dbs:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(os.path.join(tray, n))
            os.rmdir(tray)

    def code(self, there, again=False):
        """배포 사본, 바깥 플러그인, 콘솔의 파이썬. 거기 있던 다른 글은 `move/over` 로 옮겨 둔다. 두 번째(`again`)는 우리가 놓은 것을 비키니 자리를 따로 쓴다."""
        deploy = os.path.expanduser(config.DEPLOY_DIR)
        if not deploy:
            raise Stop("사이트 설정 [paths] deploy_dir 이 없다 — 옮길 배포 사본의 자리를 모른다")
        todo = [(deploy, "console.py"), *((p, "") for p in config.plugin_path() if os.path.isdir(p))]
        if config.SERVE_PYTHON and not os.path.realpath(config.SERVE_PYTHON).startswith("/usr/"):
            todo.append((os.path.dirname(os.path.dirname(config.SERVE_PYTHON)), "bin/" + os.path.basename(config.SERVE_PYTHON)))
        names = {t: "~/" + r if not (r := _at_home(t)).startswith("/") else r for t, _m in todo}
        have = self.far("facts", {"paths": [x for t, m in todo for x in (names[t], f"{names[t]}/{m}")]}, 60)["paths"]
        for n, (top, mark) in enumerate(todo):
            if have[names[top]] and mark and not have[f"{names[top]}/{mark}"]:
                raise Stop(f"{self.book['to']} 의 {names[top]} 에 다른 것이 있다 — 무엇인지 보고 옮긴 뒤 다시 한다")
            if have[names[top]] and _in_git(top):
                continue                        # 두 PC 가 저마다 받는 저장소다. 덮으면 그 PC 의 작업 트리가 더러워진다
            hands.ssh(self.target, "mkdir -p -- " + shlex.quote(_at_home(top)))
            self.rsync(["-a", "--delete", "--exclude=__pycache__", "--backup", f"--backup-dir={there['root']}/move/over/{self.book['id']}{'/again' if again else ''}/{n}",
                        top.rstrip("/") + "/", f"{self.target}:{_at_home(top)}/"])

    def recode(self):
        """멈춤을 기다리는 동안 끝난 배포를 새 자리에도. 배포 잠금을 쥔 뒤라 더는 안 바뀐다. 옮기는 코드 자신이 바뀌었으면 `Stop` 이다 — 이 명령은 옛 글을 싣고 있고 새로 부르는
        `seat.py` 는 새것이라 섞인다. 배포 사본까지 보는 것은 다리가 조금 뒤 그것을 새 PC 에 놓아서다."""
        deploy = os.path.expanduser(config.DEPLOY_DIR)
        self.code(self.far("facts", {}, 60), again=True)
        self.units(self.far("stage"))
        far = self.digests()
        level, text, fix = self.source()
        if level == "block":
            raise Stop(f"{text} → {fix}")
        if level == "warn":
            say(f"  주의: {text} → {fix}")
        if diff := [n for n in SAME if not self.codes[n] == _digest(os.path.join(WD, n)) == _digest(os.path.join(deploy, n)) == far.get(n)]:
            raise Stop(f"기다리는 동안 옮기는 코드가 바뀌었다({', '.join(diff)}) — 몇 분 뒤 다시 친다")

    def source(self, same_code=True):
        """새 자리의 원본 → `(level, text, fix)`. 새 관제소는 배포 사본에 원본의 `bin/` 을 더해 작업자에 줄 코드를 짓는데(`pccode.prepare`) 원본은 그 PC 의 저장소라 안 보낸다.
        원본이 배포 사본 안이면 함께 가니 볼 것이 없다(빈 level). 판은 이 관제소가 지금 작업자에 주는 것과 견준다. 달라도 묶음은 지어져 알리기만 한다."""
        paths = sitecfg._over(sitecfg.load_one(sitecfg.site_path()), self.book["local"]).get("paths") or {}
        if not paths.get("cli_bin"):
            return "", "", ""
        src = os.path.dirname(str(paths["cli_bin"]).rstrip("/"))
        deploy = os.path.normpath(os.path.expanduser(config.DEPLOY_DIR or WD))
        if (os.path.normpath(os.path.expanduser(src)) + "/").startswith(deploy + "/"):
            return "", "", ""
        if not same_code:                       # 저쪽의 옛 코드는 이 물음을 모를 수 있다
            return "unknown", "관제소 코드의 판이 같아진 뒤에 본다", ""
        mark, at = deploymark.read(deploy), f"{self.book['to']} 의 {src}"
        same = f"배포한 판({mark['sha'][:10]})" if mark else "이 관제소와 같은 판"
        got = self.hand("source", {"src": src})
        if got["why"]:
            return "block", f"{at} 로는 작업자에 줄 코드를 못 짓는다({got['why']}). 이대로 옮기면 {self.book['from']} 에 작업자의 코드를 못 놓아 잇는 걸음에서 선다", f"그 자리에 이 관제소의 저장소 사본을 {same}으로 놓는다"
        try:
            ours = pccode.sent() or pccode.source(config.CLI_ROOT)
        except pccode.Failed as e:
            return "unknown", f"{at} 의 판을 못 견줬다 — 이 관제소의 원본을 못 읽는다({e})", ""
        if odd := sorted(n for n in {*ours, *got["files"]} if ours.get(n) != got["files"].get(n)):
            return "warn", f"{at} 가 배포한 것과 판이 다르다({', '.join(odd[:3])}{f' 외 {len(odd) - 3}개' if len(odd) > 3 else ''}). 옮긴 뒤 명령이 그 판으로 돈다", f"그 자리를 {same}으로 맞춘다"
        return "ok", f"{at} 가 배포한 것과 같은 판이다", ""

    def digests(self):
        """새 자리의 작업자 코드에서 판이 같아야 하는 것들의 지문."""
        _rc, out, _err = hands.ssh(self.target, f"cd {pccode.PLACE} && sha256sum -- " + " ".join(SAME))
        return {n: d for d, n in (x.split(None, 1) for x in out.splitlines() if len(x.split(None, 1)) == 2)}

    def refs(self, places):
        """떠 둔 변경. 새 자리 자신의 것은 거기가 원본이라 안 보내고, 인계문은 덮지 않는다."""
        new, bad = self.book["to"], []
        for key, here, there in places:
            argv = ["git", "-C", here, "-c", "core.hooksPath=/dev/null", "-c", "push.gpgSign=false", "-c", "push.followTags=false", "push", "--porcelain", "--no-verify",
                    f"{self.target}:{there}", "+refs/wip/*:refs/wip/*", f"^refs/wip/{new}/*", "+refs/pc/*:refs/pc/*", f"^refs/pc/{new}/*", "refs/handoff/*:refs/handoff/*"]
            rc, _out, err = hands.run(argv, None, self.left(600), {"GIT_SSH_COMMAND": shlex.join(SSH), "GIT_SSH_VARIANT": "ssh"})
            if rc:
                bad.append(f"{key}({_last(err)})")
        return "떠 둔 변경을 다 못 보냈다: " + ", ".join(bad) if bad else ""

    def prepare(self, plan):
        there = self.far("facts", {}, 60)
        self.code(there)
        room = self.far("stage")
        with contextlib.closing(_connect()) as conn:
            cargo = seat.cargo(conn)
        self.state(cargo, room)
        self.units(room)
        note = self.refs(plan["repos"])
        lines = plan["hosts"]
        self.book["hosts"] = self.hand("hosts", {"do": "look", "lines": lines})["lines"]
        self.save()                             # 더하기 앞에 적는다 — 되돌릴 때 우리가 더한 줄만 뺀다
        self.hand("hosts", {"do": "add", "lines": lines})
        self.near("let-in")
        key = f"{room['out']}/{_at_home(config.PC_SSH_KEY)}"
        if not (got := self.hand("knock", {"target": self.book["as"], "key": key}))["in"]:
            raise Stop(f"{self.book['to']} 에서 관제소 열쇠로 {self.book['as']} 에 못 닿는다({got['err']}) — 그 PC 가 이 PC 를 부르는 이름을 --as <사용자@주소> 로 준다")
        for pc, ssh in plan["others"]:
            if not self.hand("knock", {"target": ssh, "key": key})["in"]:
                if _far_knock({"target": ssh, "key": config.PC_SSH_KEY})["in"]:
                    raise Stop(f"{self.book['to']} 에서 다른 작업자 {pc}({ssh})에 못 닿는다 — 여기서는 닿는다")
                note += f" {pc} 는 꺼져 있어 못 두드려 봤다."
        return note.strip()

    def units(self, room):
        over = {"CONSOLE_BIND": "127.0.0.1"} if (self.book["local"].get("console") or {}).get("bind") else {}
        with tempfile.TemporaryDirectory(prefix="units-", dir=wdhome.own_in_test(_path())) as d:
            for n, text in seat.unit_texts(over).items():
                with open(os.path.join(d, n), "w", encoding="utf-8") as f:
                    f.write(text)
            self.rsync(["-a", "--delete", d + "/", f"{self.target}:{room['units']}/"])

    # 1 멈춘다
    def calm(self):
        hold.put(f"관제소를 {self.book['to']} 로 옮기는 중", "console-move")
        end = hands.clock() + WAIT_SEC
        late = f"{WAIT_SEC // 60}분을 기다려도 안 끝난다"

        def look():
            with contextlib.closing(_connect()) as conn:
                return hold.busy(conn)
        said = look()
        say("  끝나기를 기다린다(길어야 " + f"{WAIT_SEC // 60}분): " + (", ".join(said)[:400] or "도는 머지와 배포"))
        self.grip = hold.grip(WAIT_SEC)         # 도는 머지가 제 배포까지 마친 뒤에 배포 잠금을 쥔다. 한 번만 부른다
        if self.grip is None:
            raise Stop(f"{late} — {', '.join(look() or ['배포'])[:300]}")
        quiet = 0
        while True:
            busy = look()
            quiet = 0 if busy else quiet + 1
            if quiet == 2:
                return
            if hands.clock() >= end:
                raise Stop(f"{late} — {', '.join(busy or said)[:300]}")
            if busy and busy != said:
                say("  기다린다: " + ", ".join(busy)[:400])
                said = busy
            hands.sleep(CALM_SEC)

    # 차례
    def forward(self, plan):
        b = self.book
        with self.step("prepare") as row:
            row["note"] = self.prepare(plan)
        with self.step("hold"):
            self.calm()
            self.recode()
        self.end_at = hands.clock() + LIMIT_SEC
        with self.step("stop"):
            b["on"] = self.near("quiet")["on"]
            self.grip.hush()                    # 콘솔이 꺼져 이제 들을 PC 가 없다
            with contextlib.closing(_connect()) as conn:        # 홈의 비밀값이 어디 있는지는 DB 가 안다. 내려놓은 뒤에는 못 연다
                out = [i for i in seat.cargo(conn)["items"] if i["to"].startswith("out/")]
            b["gen"] = b["sat"] = self.number()
        with self.step("yield"):
            self.near("yield", {"gen": b["gen"]})
        with self.step("send"):
            self.state({"items": seat.cargo(was=b["gen"])["items"] + out}, self.far("stage"), b["gen"])
        with self.step("sit") as row:
            got = self.sure("sit", {"gen": b["gen"], "owner": b["name"], "on": b["on"], "local": b["local"],
                                    "turn": {"old": b["from"], "new": b["to"], "ssh_old": b["as"], "sessions": b["sessions"], "seats": b["seats"]}})
            row["note"] = " ".join(got.get("notes") or [])
            self.sure("start", {})
            self.far("smoke", {"sec": int(self.left(90))}, 120)
        with self.step("link") as row:
            row["note"] = f"산 세션 {self.linked()}개가 보인다."
            if b["front"]:
                self.near("yield", {"gen": b["gen"], "front": b["front"]})
                self.open(b["url"])
        self.end_at = None
        self.finish()

    def linked(self):
        """새 관제소가 옛 자리의 산 목록을 들을 때까지 → 그 수. 무엇을 기다리나가 바뀔 때마다 말하고, 한도를 넘기면 까닭에 붙인다."""
        said, why = set(), ""
        while True:
            try:
                got = self.hand("linked", {"pc": self.book["from"]})
                if got["rows"] is not None:
                    return got["rows"]
                why = got["why"]
                if why not in said:
                    say("  " + why)
                said.add(why)
                self.pause()
            except Lost:
                raise
            except Stop as e:
                raise Stop(f"{e} — {why}" if why else str(e)) from None

    def number(self):
        """두 PC 와 닿는 작업자들이 아는 가장 큰 번호보다 하나 크게."""
        seen = [self.book["gen"]]
        for f in (self.near("facts"), self.facts()):
            if f["link_gen"] is None or f["owner"]["error"]:
                raise Stop(f"{f['host']} 가 아는 번호를 못 읽었다 — {f['owner']['error'] or (f.get('unread') or {}).get('link_gen')}")
            seen += [f["link_gen"], f["owner"]["gen"]]
        return max(*seen, *self.book.get("gens", [0])) + 1

    def open(self, url):
        """직접 주소가 앞문을 지나 새 콘솔로 열리나."""
        import urllib.request
        while True:
            try:
                with _opener(url).open(urllib.request.Request(url + seat.SMOKE[0], headers=config.cli_get_headers("console-move")), timeout=20) as r:
                    if r.status == 200 and r.read(1):
                        return
                    why = f"상태 {r.status}"
            except (OSError, ValueError) as e:
                why = f"{type(e).__name__}: {getattr(e, 'reason', None) or e}"
            try:
                self.pause()
            except Stop:
                raise Stop(f"직접 주소({url})로 화면이 안 열린다 — {why[:200]}") from None

    def finish(self):
        """푼다. 끊겼으면 다시 불러 마저 한다 — 여기서부터 되돌리기는 없다."""
        b = self.book
        self.end_at = hands.clock() + BACK_SEC
        with self.step("go"):
            began = next((s["at"] for s in b["steps"] if s["name"] == "stop"), _iso())
            took = round(hands.now() - datetime.datetime.fromisoformat(began).timestamp())
            self.sure("go", {"last": {"from": b["from"], "to": b["to"], "at": began, "took": took}})
            self.near("done")
        b.update(end="done", why="", took=took)
        self.save()
        try:
            self.hand("keep", {"book": b})
        except Stop as e:
            say(f"주의: 옮긴 기록을 {b['to']} 에 못 놓았다({e}) — 구성 줄이 되돌릴 PC 의 이름을 덜 정확히 말한다")

    def undo(self, why="", lost=False):
        """적힌 걸음을 거꾸로. 새 자리가 주인이 아닌 것을 들은 뒤에만 옛 자리를 켠다."""
        b = self.book
        self.end_at = hands.clock() + BACK_SEC
        b.setdefault("at_step", next((s["name"] for s in reversed(b["steps"]) if not s["done_at"]), ""))
        b["why"] = b.get("why") or why or "명령이 도중에 끝났다"
        try:
            sat = self.began("sit")
            if lost:
                self.gone()
            if sat and not lost:
                gen = self.number()
                self.told(self.sure("rise", {"gen": gen, "sat": b["sat"]}))
            else:                               # 새 자리의 번호를 못 들으면 앉으라고 한 번호보다 크면 된다
                f = self.near("facts")
                gen = max(f["owner"]["gen"], f["link_gen"] or 0, b["gen"]) + 1
            self.near("unyield", {"gen": gen})
            if self.began("hold"):
                hold.lift()
        except Stop as e:
            b.update(end="failed", why=f"{b['why']} 되돌리다 멈췄다: {e}")
            self.save()
            raise
        if not lost:
            with contextlib.suppress(Stop):
                if b.get("hosts"):
                    self.hand("hosts", {"do": "drop", "lines": b["hosts"]})
                if not sat and self.began("prepare"):
                    self.far("rise")            # 앉은 적이 없으면 보낸 비밀값만 지운다
        b.update(end="undone", gen=max(gen, b["gen"]) if self.began("stop") else b["gen"], **({"owed": True} if sat and lost and not self.began("go") else {}))
        self.save()

    def told(self, got):
        """새 콘솔이 켜져 있던 동안 거기 들어온 것은 옛 자리에 없다 — 어디 남았나를 말하고 장부에 적는다."""
        b = self.book
        if got.get("kept") and got.get("since"):
            b["kept"] = {"at": got["kept"], "since": _iso(got["since"])}
            say(_kept(b))

    def gone(self):
        """`--lost` 라는 새 자리가 정말 말이 없나. 답하면 `Stop` — 살아 있는 관제소 옆에 옛 자리를 켜지 않는다."""
        try:
            self.far("facts", {}, 20)
        except Lost:
            return
        except Stop:
            pass                                # 못 했다는 말도 말이다
        raise Stop(f"{self.book['to']} 가 살아서 답한다 — --lost 를 빼고 다시 친다")

    def close(self):
        if self.grip:
            self.grip.close()


def _digest(path):
    """없으면 빈 글."""
    try:
        return pccode._digest(path)
    except OSError:
        return ""


def _kept(b):
    k = b["kept"]
    return (f"주의: {b['to']} 의 콘솔이 {k['since'][:16].replace('T', ' ')} 부터 켜져 있었다. 그사이 거기 들어온 글과 첨부는 {b['from']} 에 없다. "
            f"{b['to']} 의 {k['at']} 에 남겼다(글은 db/tracker.db, 첨부와 리포트는 home/)")


def _in_git(path):
    while path != os.path.dirname(path):
        if os.path.lexists(os.path.join(path, ".git")):
            return True
        path = os.path.dirname(path)
    return False


def _opener(url):
    import urllib.request
    return config.console_opener(url) or urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _connect():
    import tracker
    return tracker.connect(wdhome.path("tracker.db"))


def _copy_db(src, dst):
    """sqlite 백업으로 뜨고 읽히는지 본다. 내려놓은 DB(`was-console`)는 되돌릴 것이라 곁에 `-wal`·`-shm` 을 안 만든다."""
    with contextlib.suppress(FileNotFoundError):
        os.unlink(dst)
    wal = src + "-wal"
    still = "&immutable=1" if os.path.dirname(src) != wdhome.root() and not (os.path.exists(wal) and os.path.getsize(wal)) else ""
    try:
        with contextlib.closing(sqlite3.connect(f"file:{src}?mode=ro{still}", uri=True, timeout=30)) as a, contextlib.closing(sqlite3.connect(dst)) as b:
            os.chmod(dst, 0o600)
            a.backup(b, pages=4096, sleep=0.01)
            b.execute("PRAGMA journal_mode=DELETE")
            said = b.execute("PRAGMA quick_check(1)").fetchone()[0]
    except sqlite3.Error as e:
        raise Stop(f"{os.path.basename(src)} 를 못 떴다 — {e}") from None
    if said != "ok":
        raise Stop(f"{os.path.basename(src)} 가 깨졌다({said})")


# ── 갖춘 것 보기 ────────────────────────────────────────────────────────────

def _host_lines(ssh, others):
    """새 자리의 `known_hosts` 에 있어야 할 줄 — 이 PC 의 호스트 키와 다른 작업자들의 것."""
    import consolecopy
    host, out = ssh.rpartition("@")[2], []
    for p in sorted(glob.glob(HOST_KEYS)):
        with open(p, encoding="ascii", errors="replace") as f:
            words = f.read().split()
        if len(words) >= 2:
            out.append(f"{host} {words[0]} {words[1]}")
    return out + consolecopy._known_hosts([s for _n, s in others]).decode("utf-8", "replace").splitlines()


def _frozen(old):
    """관제소 PC 를 따라 저절로 정해지던 값 가운데 옮겨도 그대로여야 하는 것."""
    import batch
    res = {j["where"][4:] for j in batch.CATALOG.values() if str(j.get("where") or "").startswith("res:")}
    out = {"pc": {"resources": {r: old for r in sorted(res) if not sitecfg.get("pc.resources." + r)}}}
    if "webpush" in config.enabled_plugin_dirs() and not sitecfg.get("plugins.webpush.device_prefix"):
        out["plugins"] = {"webpush": {"device_prefix": ("wd-" + (re.sub(r"[^A-Za-z0-9-]", "", socket.gethostname()) or "host"))[:30]}}
    return out


def look(trip, need_as=""):
    """옮길 수 있나 → `(항목들, 옮길 때 쓸 것)`. 아무것도 안 바꾼다. 장부의 빈칸(`as`, `local`, `front`, `url`, `name`, `gens`)을 채운다."""
    import hubturn
    import pcready
    import repos
    b, items = trip.book, []

    def tell(key, label, level, text, fix=""):
        items.append({"key": key, "label": label, "level": level, "text": text, "fix": fix})
    old, new = b["from"], b["to"]
    with contextlib.closing(_connect()) as conn:
        rows = {r["name"]: r for r in pcs.rows(conn)}
        why = hubturn.why_not(conn, old, new)
        cargo = seat.cargo(conn)
        places = []
        import consolecopy
        for r in consolecopy.repos():
            with contextlib.suppress(repos.NoLaunchRepo):
                places.append((r["key"], r["path"], repos.launch_path(conn, r["key"], executor_id=new, make=False)))
    others = [(n, r["ssh"]) for n, r in rows.items() if n != new and r["ssh"] != "local" and not r["leaving"]]
    if config.INSTANCE:
        why = why or f"이름 있는 벌({config.INSTANCE})은 안 옮긴다"
    tell("registry", "등록", "block" if why else "ok", why or "등록된 작업자다")
    if new not in rows:
        return items, None
    full = rows[new]["jobs"] == "session"
    tell("jobs", "받는 일", "ok" if full else "block", "세션까지 받는다" if full else "세션을 받는 작업자가 아니다", "" if full else "설정 「PC」 카드에서 「받는 일」을 「세션까지」로")
    st = pcready.state(new)
    lack = [i.get("label") or i.get("key") or "" for i in pcready.missing(st)]
    tell("ready", "갖출 것", "ok" if st["ok"] else "block", "모두 갖췄다" if st["ok"] else st["why"] or ", ".join(lack), "" if st["ok"] else f"bin/pc check {new}")
    try:
        there = trip.far("facts", {}, 60)
    except Stop as e:
        tell("ssh", "사람의 ssh", "block", str(e), f"ssh-copy-id {trip.target}")
        return items, None
    tell("ssh", "사람의 ssh", "ok", f"{trip.target} 가 답한다")
    bind = config.CONSOLE_BIND if not sitecfg.is_loopback(config.CONSOLE_BIND) else ""
    here, now = trip.near("facts"), hands.now()
    base = config.CONSOLE_REDIRECT or (config.OPS_SVC_BASE if bind else "")
    addr = bind or (re.sub(r"^https?://|:\d+$", "", base) if base else "")
    has = trip.far("facts", {"bind": addr}, 60)["front_here"] if addr else False
    trip.codes, far = {n: _digest(os.path.join(WD, n)) for n in SAME}, trip.digests()
    diff = [n for n in SAME if far.get(n) != trip.codes[n]]
    tell("code", "관제소 코드", "block" if diff else "ok", f"판이 다르다({', '.join(diff)})" if diff else "이 PC 와 같은 판이다", "배포한 뒤 몇 분 기다리고, 관제소의 배포와 같은 판의 트리에서 친다" if diff else "")
    o = there["owner"]
    good = not o["here"] and o["name"] == here["owner"]["name"] and not o["error"]
    tell("owner", "주인", "ok" if good else "block", "이 관제소의 작업자다" if good else o["error"] or "이 관제소의 작업자가 아니다", "" if good or not o["here"] else f"{new} 에서 bin/console-move --join")
    books = [f"{pc}: {', '.join(f['books'] or [])}" for pc, f in ((old, here), (new, there)) if f["books"] is None or set(f["books"]) - {"let-in"}]
    tell("books", "하다 만 것", "block" if books else "ok", " · ".join(books) or "없다", "bin/console-move --undo" if books else "")
    tell("login", "Claude 로그인", "ok" if there["login"] else "block", "로그인돼 있다" if there["login"] else "회의록과 메모 정리는 관제소 PC 에서 도는데 로그인이 없다", "" if there["login"] else f"{new} 에서 claude auth login")
    tell("systemd", "사용자 systemd", "ok" if there["systemd"] in ("running", "degraded") else "block", there["systemd"] or "안 돈다")
    tell("linger", "로그인 없이 돌기", {True: "ok", False: "block"}.get(there["linger"], "unknown"), {True: "켜져 있다", False: "꺼져 있다"}.get(there["linger"], "못 쟀다"),
         "" if there["linger"] else f"{new} 에서 sudo loginctl enable-linger {there['user']}")
    size, dbs = _weigh(cargo)
    want, free = size + dbs * 3 + (2 << 30), there["disk"]["free"]
    tell("disk", "디스크", "ok" if free > want else "block", f"{free >> 30}GB 비었고 {(want >> 30) + 1}GB 가 든다")
    mem = there["memory"]
    tell("memory", "메모리", "unknown" if not mem else "ok" if mem["free"] > MEMORY_MIN else "warn", f"{mem['free'] / (1 << 30):.1f}GB 비었다" if mem else "못 쟀다")
    gap = abs(there["time"] - now)
    tell("clock", "시계", "ok" if gap <= CLOCK_WARN else "warn" if gap <= CLOCK_BLOCK else "block", f"{gap:.0f}초 어긋났다" if gap > CLOCK_WARN else "맞는다",
         "" if gap <= CLOCK_WARN else f"{new} 에서 timedatectl set-ntp true")
    b["as"] = need_as or b.get("as") or (f"{here['user']}@{there['seen_from']}" if there["seen_from"] else "")
    if not pcs._SSH_RE.fullmatch(b["as"]):
        tell("as", "이 PC 로 오는 길", "block", f"{new} 가 이 PC 를 부를 이름을 모른다", "--as <사용자@주소> 를 준다")
    else:
        at = trip.hand("reach", {"targets": [b["as"], *(s for _n, s in others)]})["at"]
        ok = at[b["as"]]["open"]
        tell("as", "이 PC 로 오는 길", "ok" if ok else "block", f"{b['as']} 의 ssh 문이 {'열린다' if ok else '안 열린다'}", "" if ok else "--as <사용자@주소> 로 다른 주소를 준다")
        for n, s in others:
            mine_at = _far_reach({"targets": [s]})["at"][s]
            (user, host, port), far_to = mine_at["to"], at[s]["to"]
            if far_to != mine_at["to"]:         # 옮긴 뒤에도 같은 대상을 쓴다. 다르게 풀리면 다른 곳이나 다른 사용자다
                tell("pc-" + n, f"{n} 로 가는 길", "block", f"{s} 가 {old} 에서는 {user}@{host}:{port}, {new} 에서는 {far_to[0]}@{far_to[1]}:{far_to[2]} 로 풀린다",
                     f"설정 「PC」 카드에서 {n} 의 대상을 {user}@{host} 로" if port == "22" else f"{new} 의 ~/.ssh/config 에 {s} 를 {old} 와 같게 적는다")
            elif mine_at["open"] and not at[s]["open"]:
                tell("pc-" + n, f"{n} 로 가는 길", "block", f"{new} 에서 {s} 에 못 닿는다", f"{new} 의 ~/.ssh/config 와 길을 본다")
    if here["key_line"] == "other":
        tell("key", "관제소 열쇠", "block", "이 PC 의 authorized_keys 에 관제소 열쇠가 다른 꼴로 적혀 있다", "그 줄을 지운다")
    front = bool(bind) and not has
    if front:
        tell("front", "직접 주소", "ok" if here["proxyd"] else "block", f"{old} 가 받아 넘긴다" if here["proxyd"] else f"{old} 에 systemd-socket-proxyd 가 없다", "" if here["proxyd"] else "systemd 꾸러미를 다 깐다")
    sides, d = seat._sides()[1], seat._unit_dir()
    import units
    if stay := [n for n in units.render() if n not in sides and os.path.lexists(os.path.join(d, n))]:
        tell("units", f"{old} 에 남는 유닛", "warn", ", ".join(sorted(stay)) + " 은 어느 쪽인지 안 적혀 있어 그대로 둔다")
    if cargo["outside"]:
        tell("outside", "비밀값", "block", ", ".join(cargo["outside"]) + " 이 홈 밖에 있어 못 보낸다", "홈 아래로 옮기고 사이트 설정을 고친다")
    if odd := [n for n in cargo["unknown"] if not n.endswith(".lock")]:
        tell("unknown", f"{old} 에 남는 파일", "warn", ", ".join(odd[:12]) + " 은 어느 쪽인지 안 적혀 있어 그대로 둔다")
    if "meetings" in config.enabled_plugin_dirs():
        tell("rec", "폰 녹음", "warn", f"폰 앱이 보낸 녹음은 옮긴 뒤 글로 바뀌지 않는다 — 받아쓰기는 {old} 에 남는다")
    if has:
        local = trip.hand("local", {})["local"]
    else:
        local = sitecfg._over(_frozen(old), sitecfg.load_one(sitecfg.local_path()) if os.path.isfile(sitecfg.local_path()) else {})
        if front:
            local["console"] = {"bind": "127.0.0.1", "redirect": base}
    gens = [r["gen"] for r in (_gen_of(s) for _n, s in others) if r]
    b["local"] = local
    level, text, fix = trip.source(not diff)
    if level:
        tell("source", "명령의 원본(bin)", level, text, fix)
    b.update(front={"bind": bind, "port": config.CONSOLE_PORT} if front else None, url=base, name=here["owner"]["name"], gens=gens)
    return items, {"repos": places, "others": others, "hosts": _host_lines(b["as"], others)}


def _gen_of(target):
    """다른 작업자가 아는 번호, 안 닿으면 None."""
    got = pcs.call(target, ["owner"], timeout=15)
    d = got.data if isinstance(got.data, dict) else {}
    seen = [x for x in (d.get("gen"), d.get("seen")) if type(x) is int]
    return {"gen": max(seen)} if seen else None


def _weigh(cargo):
    size = dbs = 0
    for i in cargo["items"]:
        for top, _d, files in os.walk(i["from"]) if i["kind"] == "dir" else [(os.path.dirname(i["from"]), [], [os.path.basename(i["from"])])]:
            for f in files:
                with contextlib.suppress(OSError):
                    n = os.lstat(os.path.join(top, f)).st_size
                    size, dbs = size + n, dbs + (n if i["kind"] == "db" else 0)
    return size, dbs


def speed(trip):
    """같은 화면을 두 PC 에서 번갈아 지어 견준다."""
    import movebench
    here = os.path.join(os.path.expanduser("~"), BENCH)
    wdhome.own_in_test(os.path.join(here, "x.db"))
    os.makedirs(here, mode=0o700, exist_ok=True)
    py = config.SERVE_PYTHON
    if py and hands.ssh(trip.target, "test -x " + shlex.quote("./" + _at_home(py) if not _at_home(py).startswith("/") else py))[0]:
        py = ""
    far = ("./" + _at_home(py) if not _at_home(py).startswith("/") else py) if py else "python3"

    def told(got):
        rc, out, err = got
        try:
            d = movebench.parse(out)
        except ValueError:
            raise Stop(f"못 쟀다(rc={rc}) — {_last(err)}") from None
        if "screens" not in d:
            raise Stop(str(d.get("err"))[:200])
        return d
    try:
        _copy_db(wdhome.path("tracker.db"), os.path.join(here, "x.db"))
        hands.ssh(trip.target, f"mkdir -p -m 700 {BENCH}")
        trip.rsync(["-a", os.path.join(here, "x.db"), f"{trip.target}:{BENCH}/x.db"])
        got = movebench.sample(lambda: told(hands.run([py or "python3", os.path.join(WD, "movebench.py"), "--db", os.path.join(here, "x.db"), "--rounds", "2"], None, 200)),
                               lambda: told(hands.ssh(trip.target, f"{shlex.quote(far)} {pccode.PLACE}/movebench.py --db {BENCH}/x.db --rounds 2", None, 200)), 2)
    except Stop as e:
        return {"why": str(e)}
    finally:
        with contextlib.suppress(OSError):
            os.unlink(os.path.join(here, "x.db"))
        hands.ssh(trip.target, f"rm -f {BENCH}/x.db")
    ms = {n: [(got[side]["screens"].get(n) or {}).get("ms") for side in ("here", "there")] for n in movebench.ratio(got["here"], got["there"])["screens"]}
    times = {n: round(a / b, 2) if a and b else None for n, (a, b) in ms.items()}
    known = [v for v in times.values() if v]
    if not known:
        return {"why": "두 PC 가 함께 지은 화면이 없다"}
    whole = round(statistics.median(known), 2)
    return {"screens": {n: {"here": ms[n][0], "there": ms[n][1], "times": t} for n, t in times.items()},
            "low": min(known), "high": max(known), "all": whole, "verdict": "faster" if whole >= 1.15 else "slower" if whole <= 0.87 else "same",
            "load": {"here": got["here"]["load"], "there": got["there"]["load"]}}


# ── 명령 ────────────────────────────────────────────────────────────────────

def _new_trip(pc, args):
    import hubturn
    o = owner.state()
    if o.error or not o.here:
        raise Stop(o.error or f"이 PC 는 관제소 PC 가 아니다 — 관제소({o.owner}) 에서 친다")
    if not pcs._NAME_RE.fullmatch(pc):
        raise Stop(f"PC 의 이름이 아니다 — {pc}")
    with contextlib.closing(_connect()) as conn:
        old = hubturn.hub_name(conn) or owner.pc_name()
        row = next((r for r in pcs.rows(conn) if r["name"] == pc), None)
        if not row or row["ssh"] == "local":
            raise Stop(hubturn.why_not(conn, old, pc) or f"{pc} 는 옮길 수 없는 PC 다")
        seats = _seats(conn)
    return Trip({"id": secrets.token_hex(4), "from": old, "to": pc, "ssh": row["ssh"], "gen": o.gen, "as": args.as_ or "", "sessions": bool(args.keep_sessions),
                 "seats": seats, "first": o.gen == 0, "steps": [], "end": "", "why": ""})


def _seats(conn):
    """동시 세션을 무제한으로 쓰는 관제소면 옛 자리가 받을 세션 자리(칸의 위끝), 아니면 None(`hubturn` 이 고른다)."""
    import defaults
    return pcs.SEATS_MAX if defaults.get(conn, "launch.high_open") != "none" else None


def check(pc, args):
    trip = _new_trip(pc, args)
    name, at = f"check-{pc}.json", _iso()
    _put(name, {"pc": pc, "at": at, "busy": True})
    out = {"pc": pc, "at": at, "ok": False, "items": [], "speed": {"why": "안 쟀다"}}
    try:
        out["items"], plan = look(trip, args.as_)
        if plan:
            out["speed"] = speed(trip)
        out["ok"] = plan is not None and all(i["level"] in ("ok", "warn") for i in out["items"])
    except Stop as e:
        out["why"] = str(e)
    finally:
        out["at"] = _iso()
        _put(name, out)
    _show(out["items"])
    sp = out["speed"]
    say("  빠르기: " + (f"못 쟀다 — {sp['why']}" if "why" in sp else f"지금의 {sp['all']}배({sp['low']}~{sp['high']})"))
    if out.get("why"):
        say(out["why"])
    say(f"모자란 것이 없다. 옮기려면 bin/console-move {pc}" if out["ok"] else "모자란 것이 있다. 아무것도 안 옮겼다.")
    return 0 if out["ok"] else 1


def _show(items):
    for i in items:
        say(f"  {({'ok': '✔', 'block': '✘', 'warn': '!'}).get(i['level'], '?')} {i['label']}: {i['text']}" + (f" → {i['fix']}" if i["fix"] else ""))


def _unfinished(b):
    return b is not None and b["end"] in ("", "failed")


def _listed(pc):
    with contextlib.closing(_connect()) as conn:
        return any(r["name"] == pc for r in pcs.rows(conn))


def move(pc, args):
    if _unfinished(last := ledger()):
        raise Stop("끝나지 않은 옮기기가 있다 — 먼저 bin/console-move --undo 로 되돌린다")
    if last and last.get("owed") and _listed(last["to"]):
        raise Stop(f"{last['to']} 이 꺼진 채 되돌린 옮기기가 있다. 켜서 bin/console-move --undo 로 작업자로 돌린 뒤에 한다. 다시 안 쓸 PC 면 설정 「PC」 카드에서 뺀다")
    if why := hold.why():
        raise Stop(f"관제소가 이미 멈춰 있다({why}) — 까닭을 보고 푼 뒤에 한다")
    trip = _new_trip(pc, args)
    b = trip.book
    items, plan = look(trip, args.as_)
    _show(items)
    if plan is None or any(i["level"] in ("block", "unknown") for i in items):
        raise Stop("모자란 것이 있다. 아무것도 안 옮겼다")
    with contextlib.closing(_connect()) as conn:
        busy, stale = hold.busy(conn), hold.stale(conn)
    say(f"관제소를 {b['from']} 에서 {pc} 로 옮긴다. 미리 보내는 동안은 그대로 돌고, 그 뒤 몇 분(길어야 {LIMIT_SEC // 60}분) 화면이 안 열린다. 지면 스스로 되돌린다.")
    say("지금 도는 것(끝나기를 기다린다): " + (", ".join(busy) or "없다"))
    if stale:
        say("끝을 못 적은 채 묵은 일(안 기다린다): " + ", ".join(stale))
    if args.yes != pc:
        say(f"옮기려면 같은 명령에 --yes {pc} 를 붙인다. 아직 아무것도 안 했다.")
        return 2
    trip.own()
    try:
        trip.forward(plan)
    except wdhome.LiveStateInTest:
        raise
    except Exception as e:  # noqa: BLE001 — 무엇으로 졌든 되돌린다. 종류 밖의 예외의 글은 옮기지 않는다
        why = str(e) if isinstance(e, Stop) else f"{type(e).__name__}"
        if trip.began("go"):
            b["why"] = why
            trip.save()
            raise Stop(f"{pc} 가 이미 관제소다. 마지막 걸음만 남았다({why}) — bin/console-move --undo 가 앞으로 마친다{trip.lost_way()}") from e
        say(f"졌다: {why}\n되돌린다")
        _undo(trip, why)
        raise Stop(f"{b['from']} 로 되돌렸다. 까닭: {why}") from e
    finally:
        trip.close()
    say(f"옮겼다. 관제소는 이제 {pc} 다. 되돌리려면 {pc} 에서 bin/console-move --back")
    return 0


def _undo(trip, why="", lost=False):
    try:
        trip.undo(why, lost)
    except Stop as e:
        raise Stop(f"{e}{trip.lost_way()}") from e


def undo(args):
    import fromcopy
    try:
        copy = fromcopy._load()
        if fromcopy.give_up():
            say("사본으로 켜던 것을 그만뒀다. 이 PC 는 전처럼 작업자다")
            if (got := seat.left(copy["gen"])).get("since"):
                say(_kept({**copy, "kept": {"at": got["kept"], "since": _iso(got["since"])}}))
            return 0
    except (fromcopy.Refused, OSError) as e:
        raise Stop(str(e)) from None
    b = ledger()
    if b is None:
        raise Stop("옮긴 적이 없다")
    trip = Trip(b)
    if b["end"] == "undone" and b.get("owed"):          # 꺼져 있던 새 자리가 돌아왔다
        trip.end_at = hands.clock() + BACK_SEC
        trip.told(trip.sure("rise", {"gen": owner.state().gen, "sat": b["sat"]}))
        b.pop("owed")
        trip.save()
        say(f"{b['to']} 를 다시 작업자로 돌렸다")
        return 0
    if not _unfinished(b):
        say("되돌릴 것이 없다 — " + ("이미 되돌렸다" if b["end"] == "undone" else f"다 옮겼다. 되가져오려면 {b['to']} 에서 bin/console-move --back"))
        return 0
    trip.own()
    if trip.began("go") and not args.lost:      # 새 PC 가 죽었으면 앞으로 못 간다. `done` 앞이라 옛 자리의 장부가 그대로 있다
        b["steps"] = [s for s in b["steps"] if s["name"] != "go"]
        b["end"] = ""
        try:
            trip.finish()
        except Stop as e:
            raise Stop(f"앞으로 못 마쳤다: {e}{trip.lost_way()}") from e
        say(f"앞으로 마쳤다. 관제소는 {b['to']} 다")
        return 0
    _undo(trip, lost=args.lost)
    say(f"되돌렸다. 관제소는 {b['from']} 다")
    if args.lost and trip.began("go"):
        say(f"{b['to']} 는 이미 관제소로 풀리던 참이었다. 돌아오면 거기서 bin/console-move --join 을 친다")
    return 0


def back(args):
    import tracker
    with contextlib.closing(_connect()) as conn:
        import hubturn
        me = hubturn.hub_name(conn) or owner.pc_name()
        try:
            last = json.loads(tracker.setting_get(conn, "move.last") or "{}")
        except ValueError:
            last = {}
    if last.get("to") == me and pcs._NAME_RE.fullmatch(str(last.get("from"))):
        return move(last["from"], args)
    try:
        with open(_path("copy.json"), encoding="utf-8") as f:
            copy = json.load(f)
    except (OSError, ValueError):
        raise Stop("앞의 관제소 PC 를 모른다 — 옮긴 적이 없다") from None
    old = str(copy.get("from"))
    trip = _new_trip(old, args)
    try:
        here = trip.far("facts", {}, 60)["owner"]
    except Stop as e:
        raise Stop(f"사본으로 켠 관제소다. {old} 가 안 닿는다({e}) — 켜서 거기서 bin/console-move --join 을 먼저 친다") from None
    if here["here"] or here["name"] != owner.mine()[1]:
        raise Stop(f"사본으로 켠 관제소다. {old} 에 옛 자료가 남아 있으니 거기서 bin/console-move --join 을 먼저 친다")
    return move(old, args)


def _own_door():
    """이 PC 가 관제소일 때 열던 직접 주소 → `{"bind", "port"}`. 없거나 지금 이 PC 의 주소가 아니면 None. 이미 작업자면 `was-console` 의 설정에서 읽는다."""
    import front
    for d in (wdhome.root(), *(wdhome.path("was-console", n) for n in seat._past())):
        try:
            site = sitecfg.load_one(os.path.join(d, "site.toml"))
            if os.path.isfile(local := os.path.join(d, "site.local.toml")):
                site = sitecfg._over(site, sitecfg.load_one(local))
        except (sitecfg.SiteError, OSError):
            continue
        c = site.get("console") or {}
        bind = str(c.get("bind") or "")
        if not bind:
            continue                            # 작업자에 가려 쓴 설정이다
        if sitecfg.is_loopback(bind):
            bind = re.sub(r"^https?://|:\d+$", "", str(c.get("redirect") or "")).strip("[]")
        return {"bind": bind, "port": c.get("port") or config.CONSOLE_PORT} if bind and front.here(bind) else None
    return None


def join(_args):
    """되살아난 옛 관제소 PC 를 작업자로."""
    import ownerask
    if owner.state().here:
        with contextlib.suppress(SystemExit):
            ownerask.at_boot()
    o = owner.state()
    if o.error or o.here:
        raise Stop(o.error or "이 PC 가 관제소 PC 다 — 작업자에게 물어도 더 새 관제소가 없다")
    if (sit := seat._book("sit")) and not sit["done"]:
        raise Stop("이 PC 는 새 관제소로 앉다 만 자리다 — 옮기던 PC 에서(사본으로 켜던 것이면 여기서) bin/console-move --undo 를 먼저 친다")
    trip = Trip({"from": owner.pc_name(), "to": o.owner})
    door = _own_door()                          # 내려오면 사이트 설정이 작업자의 것으로 바뀐다
    got = trip.near("yield", {"gen": o.gen})
    trip.near("done")
    if door:
        try:
            trip.near("yield", {"gen": o.gen, "front": door})
            say(f"직접 주소 {door['bind']} 를 새 관제소로 넘긴다")
        except Stop as e:
            say(f"주의: 직접 주소 {door['bind']} 를 못 열었다 — {e}. 고친 뒤 같은 명령을 다시 친다")
    say("이미 작업자다" if got.get("already") else f"작업자가 됐다. 옛 자료는 {got['was']} 에 있다")
    return 0


def status(_args):
    o, b = owner.state(), ledger()
    say(f"이 PC: {owner.pc_name() or socket.gethostname()} — " + (o.error or (f"관제소 PC(번호 {o.gen})" if o.here else f"작업자(관제소 {o.owner}, 번호 {o.gen})")))
    if why := hold.why():
        say(f"멈춤: {why}")
    if b is None:
        say("옮긴 기록이 없다")
        return 0
    say(f"옮기기 {b.get('id')}: {b.get('from')} → {b.get('to')}")
    for s in b["steps"]:
        say(f"  {'✔' if s.get('done_at') else '…'} {s.get('name')} {s.get('at')}" + (f" — {s['note']}" if s.get("note") else ""))
    if b.get("kept"):
        say(_kept(b))
    going = b["end"] == "" and alive(b)
    say({"done": "다 옮겼다", "undone": f"되돌렸다. 까닭: {b.get('why')}", "failed": f"되돌리다 멈췄다: {b.get('why')} — bin/console-move --undo"}.get(
        b["end"], "도는 중이다" if going else "옮기다 끊겼다 — bin/console-move --undo"))
    return 0 if b["end"] in ("done", "undone") or going else 1


def alive(b):
    """장부를 쥔 명령이 아직 도나. pid 는 다시 쓰이니 뜬 때까지 견준다."""
    return bool(b.get("born")) and copystate._proc_start(b.get("pid")) == b["born"]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "--far" and argv[1] in FAR:
        return _far_main(argv[1])
    if {"--from-copy", "--go"} & set(argv):         # 제 인자를 스스로 읽는다
        import fromcopy
        return fromcopy.main(argv)
    p = argparse.ArgumentParser(prog="console-move", description="관제소를 다른 PC 로 옮긴다")
    p.add_argument("pc", nargs="?")
    for flag, text in (("--back", "앞의 관제소 PC 로 되옮긴다"), ("--undo", "끊긴 옮기기를 되돌린다. 사본으로 켜던 것이면 그만둔다"), ("--from-copy", "사본 PC 에서 마지막 사본으로 켠다"),
                       ("--go", "안 닿는 작업자를 기다리지 않고 푼다"), ("--join", "되살아난 옛 관제소 PC 를 작업자로"), ("--status", "어디까지 했나"),
                       ("--lost", "--undo 와 함께: 새 PC 가 꺼진 것을 안다"), ("--keep-sessions", "새 관제소 PC 가 세션도 받는다")):
        p.add_argument(flag, action="store_true", help=text)
    p.add_argument("--check", metavar="PC", help="아무것도 안 옮기고 재 본다")
    p.add_argument("--yes", metavar="PC", help="옮길 PC 의 이름을 다시 적는다")
    p.add_argument("--as", dest="as_", metavar="사용자@주소", help="새 PC 가 이 PC 를 부를 ssh 대상")
    args = p.parse_args(argv)
    todo = [f for on, f in ((args.pc, lambda a: move(a.pc, a)), (args.check, lambda a: check(a.check, a)), (args.back, back), (args.undo, undo), (args.join, join),
                            (args.status, status)) if on]
    if len(todo) != 1 or args.lost and not args.undo:
        p.error("하나만 고른다: <PC>, --check <PC>, --back, --undo, --from-copy, --join, --status")
    try:
        with contextlib.nullcontext() if args.status else _alone():
            return todo[0](args)
    except (Stop, seat.Failed, sitecfg.SiteError) as e:
        print(str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
