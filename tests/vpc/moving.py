"""옮기기의 장면이 함께 쓰는 것(이슈 #20676 판 7): 때를 줄인 나무, 관제소의 유닛, 5분 점검, 도구 장부, 돌아온 PC 의 차례.

**때.** 운영의 값은 허가 9분, 옮기기 20분, 알리기 5분이고 손잡이가 없다. `short` 가 이 나무의 사본을 만들어 그 수만 바꾸고 가상 PC 는 사본을 본다(`vpc.WD`).
`VPC_REAL_TIMES=1` 이면 때는 안 바꾼다. 디스크의 하한은 늘 낮춘다. 바꾸는 자리의 글이 하나라도 없으면 던진다 — 말없이 진짜 값으로 돌지 않게.

**계정.** 계정 플러그인은 이 저장소 밖(`WATCHDOG_PERSONAL_SRC` 의 `claude_accounts`)에 있다. 있으면 나무의 사본에 함께 넣어 켜고, 없으면 끈 채로 돈다(`ACCT`).
로그인은 모두 지어낸 것이고, 사용량과 갱신을 묻는 주소는 늘 아무도 안 듣는 자리로 바꾼다 — 가상 PC 는 이 기계의 망을 함께 쓴다.

**망의 까닭.** 관제소의 망이 끊긴 것인가를 가를 때 GitHub 에 걸어 본다(`pcmove._github`). 다른 작업자가 하나라도 이어져 있으면 안 묻는다."""
import json
import os
import re
import shutil
import socket
import threading
import time

import vpc
from vpc import calls

REAL = os.environ.get("VPC_REAL_TIMES") == "1"
FRESH, MOVE, ALERT = (540, 1200, 300) if REAL else (45, 80, 20)         # 허가가 묵기까지, 옮기기까지, 알리기까지의 초
EDITS = (("claude-plugin/lib/permit.py", "\nFRESH_SEC = 540 ", f"\nFRESH_SEC = {FRESH} "),
         ("claude-plugin/hooks/session-stop-gate.sh", '[ "$age" -lt 540 ]', f'[ "$age" -lt {FRESH} ]'),
         ("pcagent.py", "\nLINK_PERMIT_S = 540 ", f"\nLINK_PERMIT_S = {FRESH} "),
         ("pcmove.py", "\nMOVE_SEC = 20 * 60 ", f"\nMOVE_SEC = {MOVE} "),
         ("selfcheck.py", ">= alert_min * 60:", f">= alert_min * {ALERT // 5}:"))
ROOM = ("pcs.py", "\n_DISK_FREE_MIN = 20 << 30 ", "\n_DISK_FREE_MIN = 1 << 30 ")      # 가상 PC 의 홈은 이 기계의 임시 폴더다
ACCT = os.path.join(os.path.expanduser(os.environ.get("WATCHDOG_PERSONAL_SRC") or "/nonexistent"), "claude_accounts")
ACCT = ACCT if os.path.isfile(ACCT + "/remote_login.py") else ""
URLS = (("oauthusage.py", 'TOKEN_URL = "https://platform.claude.com/', f'TOKEN_URL = "http://{vpc.CLOSED}/'),
        ("oauthusage.py", 'USAGE_URL = "https://api.anthropic.com/', f'USAGE_URL = "http://{vpc.CLOSED}/'),
        ("oauthusage.py", 'PROFILE_URL = "https://api.anthropic.com/', f'PROFILE_URL = "http://{vpc.CLOSED}/'))
_SKIP = shutil.ignore_patterns(".git", ".claude", ".superpowers", "__pycache__", "node_modules", ".pytest_cache", "specs", "plans")


def short(to):
    """때를 줄인 나무를 `to` 에 짓는다 → 가상 PC 가 볼 나무."""
    shutil.copytree(vpc.WD, to, symlinks=True, ignore=_SKIP)
    if ACCT:
        shutil.copytree(ACCT, os.path.join(to, "plugins/claude_accounts"), ignore=shutil.ignore_patterns("tests", "__pycache__"))
    for rel, old, new in (ROOM, *URLS, *(() if REAL else EDITS)):
        with open(os.path.join(to, rel), encoding="utf-8") as f:
            text = f.read()
        assert text.count(old) == 1, f"{rel} 에 「{old.strip()}」 이 하나가 아니다"
        with open(os.path.join(to, rel), "w", encoding="utf-8") as f:
            f.write(text.replace(old, new))
    return to


class Link:
    """유닛으로 도는 다리 — `vpc.Bridge` 처럼 상태를 읽는다."""

    def __init__(self, tower, name):
        self.pc, self.name = tower, name

    row, until = vpc.Bridge.row, vpc.Bridge.until

    def text(self):
        return self.pc.read(f"fake/units/watchdog-link-{self.name}.log")


class Moving:
    """`Stage(Moving, …)` 가 `tower`·`w`·`link` 를 둔다."""
    PATH = {"PATH": f"{vpc.HOME}/.local/bin:{vpc.ENV['PATH']}", "WATCHDOG_PC_SSH": vpc.HOME + "/.local/bin/pc-ssh",
            "WATCHDOG_PC_KEY": vpc.HOME + "/.ssh/id_ed25519", "WATCHDOG_PLUGINS": ""}

    def put_units(self):
        for name in ("systemd-run", "systemctl"):
            self.tower.write(f".local/bin/{name}", f'#!/bin/sh\nexec {vpc.PYTHON} {vpc.CODE}/tests/vpc/units.py {name} "$@"\n', mode=0o755)

        self.tower.run('mkdir -p "/run/user/$(id -u)/systemd" && touch "/run/user/$(id -u)/systemd/private"')         # `claude_run.systemd_user_ok` 가 보는 자리

    @staticmethod
    def manned(pc, sent=False):
        """갖출 것을 다 갖춘 PC 로 보이게 한다: 사용자 매니저(버스 소켓이 있는지만 본다), PC 마다 다른 지어낸 로그인, 첨부 읽기의 허용. `sent` 면 로그인은
        관제소가 보낸 것이다: 관제소가 ssh 로 보내 돌리는 글(`remote_login.py place`)을 그 PC 에서 그대로 돌린다. 여기의 ssh 는 강제 명령이라 그 길만 대신한다."""
        pc.run('mkdir -p "/run/user/$(id -u)" && touch "/run/user/$(id -u)/bus"')
        login = {"claudeAiOauth": {"accessToken": "vpc-" + pc.name, "refreshToken": "vpc-r-" + pc.name, "expiresAt": int((time.time() + 9e6) * 1000)}}
        if sent:
            with open(ACCT + "/remote_login.py", encoding="utf-8") as f:
                pc.run([vpc.PYTHON, "-c", f.read(), "place"], input=json.dumps(
                    {"creds": login, "oauthAccount": {"accountUuid": "vpc-acct-" + pc.name, "emailAddress": pc.name + "@example.invalid"}, "recover_uuids": []}))
        else:
            pc.write(".claude/.credentials.json", json.dumps(login))
        if not pc.exists(".claude/settings.json"):
            pc.write(".claude/settings.json", json.dumps({"permissions": {"allow": ["Read"]}}))

    def own_units(self):
        """문을 유닛에 넘기고 다리들도 유닛으로 띄운다 — 5분 점검이 맞추는 것과 한 벌이다."""
        next(p for p in self.tower.procs if p.log.endswith("-door")).kill()
        said = self.tower.py("import pclink, tracker\nprint(pclink.tend(tracker.connect))", env=self.PATH, timeout=120)       # 5분 점검의 그 줄
        self.link = {n: Link(self.tower, n) for n in self.w}
        return said

    def units(self):
        """도는 유닛들의 이름."""
        top = self.tower.path("fake/units")
        return sorted(n for n in (os.listdir(top) if os.path.isdir(top) else ()) if not n.endswith(".log"))

    def check(self):
        """5분 점검 한 차례 — 타이머가 부르는 그대로다 → 그 말."""
        p = self.tower.run([vpc.PYTHON, vpc.CODE + "/tick.py"], env=self.PATH, check=False, timeout=240)
        self.said = getattr(self, "said", "") + p.stdout
        assert p.returncode == 0, p.stdout[-3000:]
        self.said += self.tower.run([vpc.PYTHON, vpc.CODE + "/merge_worker.py", "--tick"], env=self.PATH, check=False, timeout=240).stdout      # 머지 워커의 타이머
        return p.stdout

    def checking(self, fn, sec, what, every=5):
        """`fn()` 이 참이 될 때까지 점검과 10분 배치를 번갈아 돌린다 → 그 답. 진짜 타이머의 5분, 10분을 줄인 것이다."""
        end = time.monotonic() + sec
        while time.monotonic() < end:
            self.check()
            self.turn()
            t = time.monotonic()
            while time.monotonic() < t + every:
                if got := fn():
                    return got
                time.sleep(0.3)
        raise AssertionError(f"{sec}초 안에 안 됐다: {what}\n{self.tower.read('fake/units/watchdog-pc-move.log')[-3000:]}\n{self.said[-2500:]}")

    def sql(self, q, *args):
        """관제소의 DB 를 읽는다 → 행들."""
        return json.loads(self.tower.py("import json, tracker\nprint(json.dumps([dict(r) for r in tracker.connect_ro().execute(sys.argv[1], json.loads(sys.argv[2]))]))",
                                        q, json.dumps(args)))

    def bells(self):
        """알림함에 선 알림들의 글."""
        return [" ".join(str(v) for v in r.values()) for r in self.sql("SELECT * FROM notification ORDER BY id")]

    # 도구 장부

    def books(self):
        return {n: calls.read(pc.read("fake/tools")) for n, pc in (("tower", self.tower), *self.w.items())}

    def one_at_a_time(self, dead=None):
        """한 이슈에서 도구를 부른 세션이 겹친 때가 없다 → 센 호출의 수."""
        books = self.books()
        bad = calls.overlaps(books, dead)
        assert not bad, bad
        return sum(not r["end"] for v in books.values() for r in v)


class Watch:
    """돌아온 PC 의 차례를 바깥에서 20ms 마다 본다: 옛 세션이 살아 있나, 허가의 글, 문이 열렸나. 바뀐 때만 적는다.
    격리에서 넘기는 소켓도 이름은 새것이라, 새 소켓이면 걸어 본다: 막다른 곳이면 곧 닫히고 진짜 문이면 말을 기다린다."""

    def __init__(self, pc, sids):
        self.pc, self.sids, self.rows, self._end, self._was = pc, set(sids), [], threading.Event(), None
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _look(self):
        live, top = set(), self.pc.path(".claude/sessions")
        for f in os.listdir(top):
            m = re.search(r'"sessionId": "([^"]+)"', self.pc.read(f".claude/sessions/{f}"))
            if m and m[1] in self.sids:
                live.add(m[1])
        return {"live": sorted(live), "permit": self.pc.read(".watchdog/run/work-permit").strip(), "door": self._door()}

    def _door(self):
        """새로 이은 문이 말을 듣나."""
        try:
            name = os.path.basename(os.readlink(self.pc.path(".watchdog/run/db.sock")))
        except OSError:
            return False
        if self._was is None:
            self._was = name
        if name == self._was:
            return False
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(0.5)
            try:
                s.connect(self.pc.path(".watchdog/run/" + name))
                return bool(s.recv(1))
            except TimeoutError:
                return True
            except OSError:
                return False

    def _run(self):
        while not self._end.wait(0.02):
            now = self._look()
            if not self.rows or {k: v for k, v in self.rows[-1].items() if k != "t"} != now:
                self.rows.append({"t": round(time.monotonic(), 3), **now})

    def stop(self):
        self._end.set()
        self._t.join()
        return self.rows


__all__ = ["ACCT", "REAL", "FRESH", "MOVE", "ALERT", "short", "Moving", "Link", "Watch"]
