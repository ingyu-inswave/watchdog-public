"""다리(이슈 #20676 판 2, 설계서 3.4절) — 관제소 PC 가 작업자 PC 에 ssh 하나를 이어 두고 DB 문을 그 PC 에 놓아 준다.

작업자마다 프로세스 하나다. 길은 관제소 PC 가 건다. 작업자 쪽 짝은 `pcagent link` 이고 ssh 가 띄운다.

    작업자의 프로그램 → run/db.sock → run/db.<이음>.sock =(ssh -R)= run/door.sock ← 문(`dbdoor.py serve`)

- **이을 때마다 이름이 새것이다.** ssh 가 끊겨도 받는 쪽에 소켓 파일이 남아 같은 이름으로는 다시 못 묶는다. 짝이 `db.sock` 링크를
  새 이름으로 바꿔 끼운다.
- **맥박은 양쪽이 저마다 보낸다.** 한쪽이 `QUIET_SEC` 동안 아무것도 못 받으면 끊긴 것으로 보고 제 쪽을 닫는다. ssh 의 keepalive 는
  다리가 멎은 것(프로세스는 살았는데 안 도는 것)을 모른다. 오가는 말의 꼴은 `pcagent._Frames` 에 있다.
- **작은 읽기 사본도 이 길로 간다**(`slimdb`). `SLIM_SEC` 마다 스레드에서 짓고 바뀌었을 때만 보낸다. 못 지어도 다리는 이어져 있다.
- **거울도 이 길로 온다**(`feed`). 짝이 `feeder.py` 를 자식으로 띄워 그 말을 나르고, 받는 쪽은 `mirror.Sink` 다. 못 적어도 다리는
  이어 두고 까닭을 상태 파일의 `mirror` 칸에 적는다. 이 말을 모르는 옛 짝에게는 빼고 다시 잇는다.
- **거절은 끊김과 다르다.** 번호가 작거나 주인 파일이 없다는 답은 다시 두드려도 안 풀린다. 까닭을 적고 드물게 두드린다.

**유닛.** 파일을 깔지 않는다. `ensure()` 가 `systemd-run --user` 로 이름 붙은 임시 유닛을 띄우고, 5분 점검과 배치와 콘솔이 DB 를 열기
앞에서 부른다. 사이트 설정 `[pc] loopback` 이 꺼져 있고 띄운 적이 없으면 프로세스를 하나도 안 띄운다 — 띄운 적이 있나는 `run/units.json`
이 말한다. 켜면 이 PC 가 자기에게 다리를 놓는다(설계서 11.2절). 거울은 `[pc] loopback_mirror` 까지 켜야 붙고, 켜고 끌 때는 다리만 다시 띄운다.

보고 다루는 명령은 `bin/pc-link` 다."""
import argparse
import collections
import contextlib
import fcntl
import hashlib
import json
import os
import selectors
import shlex
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

import dbdoor
import mirror
import owner
import sitecfg
import slimdb
import wdhome

PULSE_SEC, QUIET_SEC = 5, 20            # `pcagent.LINK_PULSE_S`·`LINK_QUIET_S` 와 같다
RETRY_MIN_SEC, RETRY_MAX_SEC = 1, 30
REFUSED_SEC = 60                        # 거절은 사람이 고쳐야 풀린다 — 드물게 두드린다
GRACE_SEC = 2                           # 놓을 때 짝이 링크를 걷기를 기다리는 시간
SLIM_SEC, SLIM_SLOW_SEC = 10, 30        # 작은 사본을 짓는 사이 · 이보다 오래 걸리면 상태에 적는다
MIRROR_SAVE_SEC = 5                     # 거울이 받은 바이트와 때를 상태에 적는 사이. 까닭은 곧바로 적는다
ERR_KEEP = 2000

# `pcs.SSH_OPTS` 의 뜻과 같다(그 모듈은 트래커까지 싣는다). 다중화를 끄는 것이 여기서는 꼭 필요하다 — 짝이 제 `sshd` 를 끝낼 때
# 같은 ssh 를 나눠 쓰던 남의 세션이 함께 끊긴다. 못 묶으면 끝나야 「이어짐」이 거짓이 아니다.
SSH_OPTS = ["-T", "-o", "ExitOnForwardFailure=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
            "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3", "-o", "ControlMaster=no", "-o", "ControlPath=none"]

LINKED, CUT, REFUSED, DIALING, OFF = "이어짐", "끊김", "거절", "잇는 중", "꺼짐"
LOOP = "loopback"
MARK = "units.json"
UNIT_ENV = ("WATCHDOG_HOME", "WATCHDOG_SITE", "WATCHDOG_PLUGIN_PATH", "WATCHDOG_PLUGINS")
# 문과 다리가 싣는 파일 — 배포가 이것이 바뀌었을 때만 둘을 다시 띄운다. 표 정의는 `tracker.py` 다.
UNIT_CODE = ("dbdoor.py", "pclink.py", "pcagent.py", "slimdb.py", "owner.py", "tracker.py", "wdhome.py", "sitecfg.py", "config.py")
# 거울이 보내는 것을 정하는 파일. 거울을 켰을 때만 보고, 바뀌면 다리만 다시 띄운다. 빠진 파일을 고치면 옛 feeder 의 사실을 새 콘솔이 모두
# 버린다(`sessfacts.ours`) — 답은 맞아 아무 데도 안 남는다. 그물은 `tests/test_pclink.py`
FEED_CODE = ("feeder.py", "mirror.py", "sessfacts.py", "transcript.py", "stuck.py", "claude-plugin/lib/asktext.py", "sessguard.py",
             "claude_run.py", "bgtasks.py", "claudedirs.py", "codeinbox.py", "sessionctl.py")
DOOR_SOCK = "door.sock"
DRAIN_SEC = 3.0             # 걷기 앞에서 붙은 연결이 빠지기를 기다리는 시간. 콘솔이 뜨는 길에서도 불려 짧다
_UP = ("active", "activating", "reloading", "refreshing")


def run_path(*parts):
    return wdhome.path("run", *parts)


def _make_run():
    os.makedirs(run_path(), mode=0o700, exist_ok=True)


def _write_json(path, row):
    """읽는 쪽이 반쯤 쓴 파일을 안 보게 바꿔 끼운다."""
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(row, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


# ── 다리 하나 ─────────────────────────────────────────────────────────────

class _Stop(BaseException):
    """끝내라는 신호. `except Exception` 에 안 걸리고 끝까지 올라간다."""


class _End(Exception):
    """이음 하나가 끝났다. `code` 는 짝이 준 코드(없으면 빈 글), `refused` 면 다시 두드려도 안 풀린다."""

    def __init__(self, why, code="", refused=False):
        super().__init__(why)
        self.code, self.refused = code, refused


class _Slim:
    """작은 읽기 사본을 짓고 보낸다. 짓기는 스레드 하나다 — 디스크가 막혀 안 끝나도 맥박이 그 뒤에 안 선다. 잘 됐나와 까닭은 다리의
    상태 파일 `slim` 칸에 적는다."""

    def __init__(self, link):
        self.link, self.thread, self.began, self.got, self.row = link, None, 0.0, None, {}
        self.fresh()

    def fresh(self):
        """새 이음 — 짝이 무엇을 가졌는지 모르니 처음부터 보낸다."""
        self.sent, self.sending, self.due = "", "", 0.0

    def turn(self, now):
        """이어진 동안 고리마다 부른다. 답을 기다리는 동안은 새로 안 짓는다."""
        if self.thread is not None:
            if self.thread.is_alive():
                if now - self.began >= SLIM_SLOW_SEC:
                    self.tell(f"짓기가 {SLIM_SLOW_SEC:g}초 넘게 안 끝난다")
                return
            self.thread, (data, why) = None, self.got
            if why:
                self.tell(f"못 지었다({why})")
            elif slimdb.digest(data) == self.sent:
                self.tell("")
            else:
                self.sending = slimdb.digest(data)
                self.link.push("slim", data)
        elif now >= self.due and not self.sending:
            self.began, self.due = now, now + SLIM_SEC
            self.thread = threading.Thread(target=self._make, daemon=True)
            self.thread.start()

    def _make(self):
        try:
            self.got = slimdb.read(wdhome.path("tracker.db")), ""
        except Exception as e:  # noqa: BLE001 — 까닭은 상태에 적고 다음 차례에 다시 짓는다
            self.got = b"", f"{type(e).__name__}: {e}"

    def took(self, ok, why):
        if ok:
            self.sent, self.sending = self.sending, ""
            self.tell("", at=_now())
        else:                                           # 대개 사람이 치워야 풀린다(옛 DB 가 그 자리에 있다)
            self.sending, self.due = "", time.monotonic() + REFUSED_SEC
            self.tell(f"짝이 안 놓았다({why})")

    def tell(self, why, **more):
        row = {"at": "", **self.row, "why": why, **more}
        if row == self.row:
            return
        if why != self.row.get("why", ""):
            print(f"[다리 {self.link.name}] 작은 사본: {why or '다시 된다'}", file=sys.stderr, flush=True)
        self.row = row
        self.link.save()


class _Mirror:
    """거울의 말을 `mirror.Sink` 에 넘기고, 지금을 다리의 상태 파일 `mirror` 칸에 적는다.

    `Sink` 는 짝이 feeder 를 새로 띄울 때마다 새것이다 — 바이트의 합을 양쪽이 0 부터 센다."""

    def __init__(self, link):
        self.link, self.sink, self.why, self.past = link, None, "", 0
        self.row, self.saved = {"live": "", "bytes": 0, "why": ""}, 0.0
        self.at = time.monotonic()                      # 산 목록이 마지막으로 선 때(없으면 기다리기 시작한 때)

    def fresh(self):
        """새 이음."""
        self.past, self.sink, self.at = self.row["bytes"], None, time.monotonic()

    def turn(self, now):
        """이어진 동안 고리마다 — 아무 말도 안 와도 까닭을 적는다 → 다음에 볼 때."""
        due = self.at + mirror.LOST_SEC
        if self.why or self.sink and self.sink.stopped:
            return float("inf")
        if now >= due:
            self.tell(f"산 목록이 {mirror.LOST_SEC:g}초 넘게 안 온다(마지막 {self.row['live'] or '없음'})")
            return float("inf")
        return due

    def heard(self, head, data):
        feed = head["feed"]
        if feed == "up":
            self.fresh()
            self.sink = mirror.Sink(self.link.name, self.link._say)
            self.link._say(head)                        # 짝은 이 되말 뒤의 답만 새 feeder 에게 준다
        elif feed == "down":
            self.tell(" ".join(str(head.get("why") or "까닭 없이 끝났다").split())[:300])
        elif self.sink:
            bad = self.sink.errors
            self.sink.take(head, data)
            if feed != "live" or self.sink.errors > bad and not self.sink.stopped:      # 꼴이 틀린 산 목록은 안 선다
                self.tell(self.why)
            elif self.sink.stopped:
                self.tell("")
            else:
                self.at = time.monotonic()
                self.tell("", live=_now())

    def flush(self):
        """받은 말을 다 넘겼다."""
        if self.sink:
            self.sink.flush()

    def tell(self, why, **more):
        """`why` 는 feeder 가 안 도는 까닭이고 다음 산 목록이 지운다. 없으면 못 적는 까닭(`Sink.why`)을 적는다."""
        self.why = why = why.encode("utf-8", "replace").decode()       # 짝이 준 글이다 — 못 적는 글자에 다리가 죽지 않게
        row = {**self.row, "bytes": self.past + (self.sink.bytes if self.sink else 0), "why": why or (self.sink.why if self.sink else ""), **more}
        turned, now = row["why"] != self.row["why"], time.monotonic()
        if turned:
            print(f"[다리 {self.link.name}] 거울: {row['why'] or '다시 된다'}", file=sys.stderr, flush=True)
        self.row = row
        if turned or now - self.saved >= MIRROR_SAVE_SEC:
            self.saved = now
            self.link.save()


class Link:
    """이름 하나의 다리. `run()` 은 끝내라는 신호를 받거나 이 PC 가 관제소 PC 가 아니게 될 때까지 돈다. `feed` 면 거울도 받는다 —
    다리의 이름이 거울의 PC 이름이다."""

    def __init__(self, name, target, *, loopback=False, key="", ssh_config="", ssh="ssh", feed=False):
        self.name, self.target, self.loopback = name, target, loopback
        self.key, self.ssh_config, self.ssh = key, ssh_config, ssh
        self.proc, self.linked, self.gen = None, False, 0
        self.out, self.row = bytearray(), {}
        self.slim = _Slim(self)
        self.mirror = _Mirror(self) if feed else None
        self.plain = False                              # 짝이 옛것이라 이번에는 거울 없이 잇는다

    # 지금을 적기

    def tell(self, state, why=""):
        """`link-<이름>.json` 과 한 줄 기록. 같은 말은 다시 안 적는다 — `since` 가 그 상태가 된 때다."""
        if (state, why) == (self.row.get("state"), self.row.get("why")):
            return
        since = self.row["since"] if state == self.row.get("state") else _now()
        self.row = {"name": self.name, "target": self.target, "state": state, "why": why, "since": since, "gen": self.gen,
                    "pid": os.getpid()}
        print(f"[다리 {self.name}] {state}{' — ' + why if why else ''}", flush=True)
        self.save()

    def save(self):
        try:
            _write_json(run_path(f"link-{self.name}.json"),
                        {**self.row, "slim": self.slim.row, **({"mirror": self.mirror.row} if self.mirror else {})})
        except OSError as e:            # 디스크가 찼다고 DB 로 가는 길을 끊지 않는다
            print(f"[다리 {self.name}] 지금을 못 적었다: {e}", file=sys.stderr, flush=True)

    # ssh 하나

    def argv(self, nonce, bare=False):
        """ssh 의 argv. `bare` 면 소켓을 안 넘긴다 — 짝이 `run/` 을 만들고 거절의 까닭을 말하게 하려는 것이다."""
        words = ["link", str(self.gen), nonce]
        if self.loopback:
            here = os.path.dirname(os.path.abspath(__file__))
            words = ["env", f"WATCHDOG_HOME={wdhome.root()}", sys.executable, os.path.join(here, "pcagent.py"), *words, LOOP]
        if self.mirror and not self.plain:
            words.append(f"feed={self.name}")
        a = [self.ssh, *SSH_OPTS]
        if self.ssh_config:
            a += ["-F", self.ssh_config]
        if self.key:
            a += ["-i", self.key, "-o", "IdentitiesOnly=yes"]
        if not bare:
            a += ["-R", f"{run_path(f'db.{nonce}.sock')}:{run_path('door.sock')}"]      # 홈 자리는 모든 PC 가 같다(설계서 3.3절)
        return [*a, "--", self.target, shlex.join(words)]

    def push(self, name, data):
        """덩어리 하나를 보낼 줄에 세운다. 답은 `took` 이 받는다. 짝이 그 이름을 모르면 거절한다(`pcagent.LINK_BLOBS`)."""
        self._say({"blob": name, "len": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        self.out += data

    def took(self, name, ok, why):
        if name == "slim":
            self.slim.took(ok, why)
        elif not ok:
            print(f"[다리 {self.name}] 덩어리 {name} 을 안 받았다: {why}", file=sys.stderr, flush=True)

    def _say(self, row):
        self.out += json.dumps(row).encode("ascii") + b"\n"

    def once(self, bare=False):
        """ssh 하나를 띄워 끝날 때까지 산다. 늘 `_End` 로 끝난다."""
        self.linked, self.out = False, bytearray()
        self.slim.fresh()
        if self.mirror:
            self.mirror.fresh()
        try:
            self.proc = p = subprocess.Popen(self.argv(os.urandom(4).hex(), bare), stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            raise _End(f"ssh 를 못 띄웠다: {e}") from None
        os.set_blocking(p.stdin.fileno(), False)
        quiet = False
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(p.stdout, selectors.EVENT_READ)
                sel.register(p.stderr, selectors.EVENT_READ)
                try:
                    self._talk(p, sel)
                except TimeoutError as e:
                    quiet = True
                    raise _End(str(e)) from None
        finally:
            self._hang_up(0 if quiet else GRACE_SEC)

    def _talk(self, p, sel):
        import pcagent
        heard, sent, count = time.monotonic(), 0.0, 0
        frames, err, writing, stale = pcagent._Frames(loose=True), b"", False, float("inf")
        while True:
            now = time.monotonic()
            if now - heard >= QUIET_SEC:
                raise TimeoutError(f"{QUIET_SEC:g}초 동안 답이 없다")
            if now - sent >= PULSE_SEC:
                o = owner.state()
                if not o.here or o.gen != self.gen:
                    raise _End("이 PC 의 owner.json 이 바뀌었다")
                sent, count = now, count + 1
                self._say({"pulse": count})
            if self.linked:
                self.slim.turn(now)
                stale = self.mirror.turn(now) if self.mirror and not self.plain else stale
            if bool(self.out) != writing:
                writing = not writing
                (sel.register(p.stdin, selectors.EVENT_WRITE) if writing else sel.unregister(p.stdin))
            for key, _ in sel.select(max(0.0, min(sent + PULSE_SEC, heard + QUIET_SEC, stale, now + (1 if self.slim.thread else PULSE_SEC)) - now)):
                if key.fileobj is p.stdin:
                    try:
                        del self.out[:os.write(p.stdin.fileno(), self.out[:1 << 16])]
                    except BlockingIOError:
                        pass
                    except OSError:                     # 짝이 먼저 닫았다 — 까닭은 표준 출력과 오류에 온다
                        self.out.clear()
                    continue
                data = os.read(key.fileobj.fileno(), 1 << 16)
                if key.fileobj is p.stderr:
                    if not data:
                        sel.unregister(p.stderr)
                    err = (err + data)[-ERR_KEEP:]
                    continue
                if not data:
                    raise self._gone(p, err)
                heard = time.monotonic()
                try:
                    for row, tail in frames.feed(data):
                        self._heard(row, tail)
                        frames.loose = not self.linked  # 이어진 뒤에 말이 어긋나면 어디까지가 말인지 모른다
                except pcagent.Refusal as e:
                    raise _End(f"짝의 말이 틀렸다({e.reason})") from None
                if self.mirror:
                    self.mirror.flush()

    def _heard(self, row, data):
        if "feed" in row:
            if self.mirror and self.linked:
                self.mirror.heard(row, data)
            return
        why = f"{row.get('reason') or row.get('code') or row.get('end') or '까닭 없음'}"
        if "blob" in row:
            self.took(row["blob"], row.get("ok") is True, why)
        elif row.get("ok") is False:
            code = str(row.get("code") or "")
            raise _End(why, code, refused=code not in ("no-socket", "error"))
        elif "end" in row:
            code = str(row["end"])
            raise _End(why, code, refused=code in ("stale-gen", "is-owner", "no-owner", "not-owner", "bad-owner"))
        elif row.get("ok") is True and row.get("link") == 1:
            self.linked = True
            self.tell(LINKED)
            if self.plain:
                self.mirror.tell(f"짝의 pcagent 가 판 {row.get('version')} 이라 거울을 모른다 — 새것으로 바꿔야 한다")

    def _gone(self, p, err):
        """표준 출력이 닫혔다 → 까닭을 담은 `_End`."""
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(1)
        os.set_blocking(p.stderr.fileno(), False)
        with contextlib.suppress(OSError):              # 표준 오류가 나중에 온다 — 남은 것을 마저 읽는다
            err += os.read(p.stderr.fileno(), 1 << 16)
        text = [x for x in err.decode("utf-8", "replace").splitlines() if x.strip()]
        code = "bind" if any("forwarding failed" in x for x in text) else ""
        return _End(f"ssh 가 끝났다({text[-1].strip()[:300] if text else f'종료 코드 {p.poll()}'})", code)

    def _hang_up(self, grace):
        """ssh 를 끝낸다. 표준 입력을 먼저 닫아 짝이 링크를 걷을 틈을 준다."""
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            with contextlib.suppress(OSError):
                p.stdin.close()
            for end, wait in ((None, grace if self.linked else 0), (p.terminate, 2), (p.kill, None)):
                if end:
                    end()
                try:
                    p.wait(wait)
                    break
                except subprocess.TimeoutExpired:
                    pass
        except _Stop:                                   # 신호는 한 번만 올라온다(`run` 이 뒤엣것을 막는다)
            p.kill()
            p.wait()
            raise
        finally:
            p.stdout.close()
            p.stderr.close()

    # 이어 두기

    def _alone(self):
        """같은 이름의 다리는 하나다. 둘이면 서로 링크를 뺏는다. 잠금은 프로세스가 끝날 때 풀린다."""
        fd = os.open(run_path(f"link-{self.name}.lock"), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"[다리 {self.name}] 같은 이름의 다리가 아직 돈다 — 끝나기를 기다린다", file=sys.stderr, flush=True)
            fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def run(self):
        """→ 종료 코드."""
        owner.require("다리")
        _make_run()

        def stop(sig, _frame):
            for s in (signal.SIGTERM, signal.SIGINT):
                signal.signal(s, signal.SIG_IGN)
            raise _Stop(sig)
        lock = None
        try:
            for s in (signal.SIGTERM, signal.SIGINT):
                signal.signal(s, stop)
            lock = self._alone()
            return self._keep()
        except _Stop:
            self._hang_up(GRACE_SEC)
            if lock is not None:                        # 기다리던 다리가 산 다리의 지금을 덮어쓰지 않게
                self.tell(OFF, "끝내라는 신호를 받았다")
            return 0
        finally:
            if lock is not None:
                os.close(lock)

    def _keep(self):
        gap, bare = RETRY_MIN_SEC, False
        while True:
            o = owner.state()
            if not o.here:
                self.tell(OFF, owner.why_not(o))
                return owner.EXIT_NOT_OWNER
            self.gen = o.gen
            if not self.row:
                self.tell(DIALING)
            try:
                self.once(bare)
            except _End as e:
                end = e
            if bare and end.code == "no-socket":        # 짝이 `run/` 을 갖췄다 — 이제 소켓을 넘겨 본다
                bare = False
                continue
            if end.code == "bad-request" and self.mirror and not self.plain:    # `feed=` 를 모르는 옛 짝 — DB 로 가는 길은 잇는다
                self.plain = True
                continue
            if self.linked or end.refused:              # 그사이 짝이 새것이 됐을 수 있다
                self.plain = False
            if not owner.state().here:                  # 짝이 먼저 알고 「거절」로 끝냈다 — 드물게 두드리는 쉼 없이 놓는다
                continue
            bare = end.code == "bind"
            self.tell(REFUSED if end.refused else CUT, str(end))
            if self.linked:
                gap = RETRY_MIN_SEC
            time.sleep(REFUSED_SEC if end.refused else gap)
            gap = min(gap * 2, RETRY_MAX_SEC)


# ── 유닛 ──────────────────────────────────────────────────────────────────

def units():
    """`(문의 유닛 이름, loopback 다리의 유닛 이름)`. 기본 뿌리면 짧은 이름, 다른 벌이면 뿌리에서 끌어낸 꼬리가 붙는다."""
    tail = "" if wdhome.is_default() else "-" + hashlib.sha256(os.path.realpath(wdhome.root()).encode()).hexdigest()[:8]
    return f"watchdog-dbdoor{tail}", f"watchdog-link-{LOOP}{tail}"


def loopback():
    return sitecfg.get("pc.loopback") is True


def loopback_mirror():
    return loopback() and sitecfg.get("pc.loopback_mirror") is True


def _feeding(code):
    """그 자리의 코드로 거울을 켤 수 있나 — 옛 배포 사본의 다리는 모르는 인자에 끝나고, 그러면 DB 로 가는 길까지 끊긴다."""
    if not loopback_mirror():
        return False
    try:
        with open(os.path.join(code, "pclink.py"), encoding="utf-8") as f:
            return '"--feed"' in f.read()
    except OSError:
        return False


def _code_dir():
    """유닛이 돌 코드의 자리 — 배포 사본이다. 배포 사본이 없는 설치면 이 파일의 자리다. 배포 사본에 아직 다리가 없으면 `""`:
    워크트리에서 띄우면 그 워크트리가 지워질 때 함께 죽는다."""
    import config
    d = os.path.normpath(os.path.expanduser(config.DEPLOY_DIR)) if config.DEPLOY_DIR else ""
    if not d:
        return os.path.dirname(os.path.abspath(__file__))
    return d if all(os.path.isfile(os.path.join(d, f)) for f in ("pclink.py", "dbdoor.py", "pcagent.py")) else ""


def _call(argv, timeout=10):
    """→ `(rc, 표준출력, 한 줄 까닭)`. 시한이 짧은 까닭: 콘솔이 첫 화면을 내야 하는 시간(`servepy.BOOT_LIMIT_S`) 안에 여러 번 부른다."""
    env = dict(os.environ, LC_ALL="C")                  # 아래에서 까닭의 글을 읽는다
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return 255, "", f"{type(e).__name__}: {e}"
    return p.returncode, p.stdout, " ".join((p.stderr or p.stdout).split())[:300]


def unit_states():
    """`{유닛: systemd 의 한 낱말}`. 못 물으면 빈 사전."""
    names = units()
    _rc, out, _why = _call(["systemctl", "--user", "is-active", *names])
    got = out.split()
    return dict(zip(names, got)) if len(got) == len(names) else {}


def _start(name, code):
    door = name == units()[0]
    script = ["dbdoor.py", "serve"] if door else ["pclink.py", "run", "--name", LOOP, "--target", "localhost", "--loopback",
                                                                   *(["--feed"] if _feeding(code) else [])]
    argv = ["systemd-run", "--user", "--quiet", "--collect", f"--unit={name}",
            f"--description=관제소 {'DB 문' if door else '다리(자기에게)'}", f"--working-directory={code}",
            # 다리만 신호를 받아야 짝이 링크를 걷을 틈이 있다. 되살리기에 상한을 두지 않는다 — 문이 없으면 배치와 머지가 모두 선다.
            "--property=Restart=always", "--property=RestartSec=2", "--property=StartLimitIntervalSec=0",
            f"--property=RestartPreventExitStatus={owner.EXIT_NOT_OWNER}", "--property=KillMode=mixed",
            "--property=TimeoutStopSec=10", "--setenv=PYTHONUNBUFFERED=1"]
    argv += [f"--setenv={k}={os.environ[k]}" for k in UNIT_ENV if os.environ.get(k) is not None]
    # 콘솔이 다른 파이썬으로 갈아타 있어도 `sys.executable` 은 배치와 5분 점검의 파이썬이다(`servepy.adopt`). 판이 다르면 문의 표
    # 지문이 어긋나 여는 프로그램마다 준비를 다시 한다.
    argv += ["--", sys.executable, os.path.join(code, script[0]), *script[1:]]
    for _ in range(5):
        rc, _out, why = _call(argv)
        if rc == 0 or "already" not in why:
            break
        if unit_states().get(name) in _UP:              # 그사이 다른 프로그램이 띄웠다
            return ""
        time.sleep(0.3)                                 # 방금 멈춘 유닛은 systemd 가 걷을 때까지 이름을 쥔다
    return "" if rc == 0 else f"유닛 {name} 을 못 띄웠다: {why or f'종료 코드 {rc}'}"


def _stop(name):
    """멈춘다. 5 는 그런 유닛이 없다는 답이다."""
    rc, _out, why = _call(["systemctl", "--user", "stop", name], 15)
    return "" if rc in (0, 5) else f"유닛 {name} 을 못 멈췄다: {why or f'종료 코드 {rc}'}"


def _guests():
    """지금 문에 붙어 있는 연결 수. 못 세면 0 — 걷기를 영영 미루지 않는다."""
    where = run_path(DOOR_SOCK)
    try:
        with open("/proc/net/unix", encoding="utf-8", errors="replace") as f:
            rows = [ln.split(None, 7) for ln in f]
    except OSError:
        return 0
    return sum(len(r) == 8 and r[5] == "03" and r[7].strip() == where for r in rows)     # 03 은 이어진 것, 듣는 것은 01


def _turn_off():
    """우리 유닛 둘을 멈추고 표지를 지운다. 다리를 먼저 멈춘다 — 짝이 링크를 걷고 나서 문이 닫힌다.

    새 접속을 파일로 돌린 뒤 붙어 있는 연결이 빠지기를 잠깐 기다리고, 안 빠지면 다음 점검에 미룬다. 배포는 머지 워커가 하니
    그대로 걷으면 그 워커와 게이트를 돌던 다른 저장소의 워커가 쥔 연결을 잃는다."""
    door, link = units()
    with contextlib.suppress(FileNotFoundError):
        os.unlink(run_path(dbdoor.ON_MARK))
    end = time.monotonic() + DRAIN_SEC
    while (n := _guests()) and time.monotonic() < end:
        time.sleep(0.1)
    if n:
        return f"문에 붙은 연결이 {n}개 남아 다음 점검 때 걷는다 — 새 접속은 이미 파일로 간다"
    bad = [w for w in (_stop(link), _stop(door)) if w]
    if bad:
        return "; ".join(bad)
    if why := _drop_mirror():
        return why
    with contextlib.suppress(FileNotFoundError):
        os.unlink(run_path(MARK))
    return ""


def _turn_on(again=False, refeed=False):
    """둘이 떠 있게 한다. `again` 이면 떠 있어도 새로 띄운다 — `systemctl restart` 는 옛 명령줄을 되풀이해 새 배포의 인자를 모른다.
    거울을 켜거나 껐으면, 그리고 `refeed` 인데 거울의 코드가 바뀌었으면 다리만 다시 띄운다."""
    import claude_run
    if not claude_run.systemd_user_ok():
        return "systemd 사용자 인스턴스가 없어 DB 문과 다리를 못 띄운다 — site.toml 의 [pc] loopback 을 꺼라"
    code = _code_dir()
    if not code:
        return "배포 사본에 다리 코드가 없다 — 배포한 뒤에 켜진다"
    door, link = units()
    if again or not os.path.exists(run_path(MARK)):     # 띄우기 앞에 적는다 — 띄우다 죽어도 끌 때 걷는다
        _make_run()
        _write_json(run_path(MARK), {"units": [door, link], "at": _now(), "code": _code_print(code), "feed": _marked().get("feed", "")})
    was, feed = _marked(), _feed_print(code)
    old = was.get("feed", "")
    if bool(old) != bool(feed) or (again or refeed) and old != feed:
        if why := _stop(link):                          # 표지를 그대로 둬 다음 점검이 다시 한다
            return why
        _write_json(run_path(MARK), {**was, "feed": feed})
    states, bad = {} if again else unit_states(), []
    for name in (door, link):
        if states.get(name) in _UP:
            continue
        bad.append((again and _stop(name)) or _start(name, code))
    why = "; ".join(w for w in bad if w)
    if not why and not os.path.exists(run_path(dbdoor.ON_MARK)):
        with open(run_path(dbdoor.ON_MARK), "w", encoding="utf-8"):
            pass
    if not why and not feed:
        why = _drop_mirror() or ("배포 사본의 다리가 거울을 모른다 — 배포한 뒤에 켜진다" if loopback_mirror() else "")
    return why


def _drop_mirror():
    """거울을 껐으면 받아 둔 것을 지운다. 다리를 멈췄거나 거울 없이 다시 띄운 뒤에 부른다."""
    if not os.path.lexists(os.path.join(mirror.root(), LOOP)):
        return ""
    try:
        mirror.forget(LOOP)
    except (OSError, ValueError) as e:
        return f"자기 거울을 못 지웠다: {e}"
    return ""


def _marked():
    """`units.json` 의 내용. 못 읽으면 빈 사전."""
    try:
        with open(run_path(MARK), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _feed_print(code):
    """거울이 싣는 파일의 지문. 거울을 껐으면 빈 글이다 — 그 파일이 바뀌어도 아무것도 다시 안 띄운다."""
    return _code_print(code, FEED_CODE) if _feeding(code) else ""


def _code_print(code, names=UNIT_CODE):
    """문과 다리가 싣는 파일의 지문. 플러그인 표는 안 본다 — 새 표는 그것을 쓰는 여는 쪽이 깐다."""
    h = hashlib.sha256()
    for name in names:
        with contextlib.suppress(OSError), open(os.path.join(code, name), "rb") as f:
            h.update(name.encode() + b"\0" + f.read())
    return h.hexdigest()


def _same_code():
    """떠 있는 문과 다리가 지금 배포 사본과 같은 코드인가."""
    was, states = _marked().get("code"), unit_states()
    return bool(was) and was == _code_print(_code_dir()) and all(states.get(u) in _UP for u in units())


@contextlib.contextmanager
def _units_lock(wait):
    """→ 잡았나. 콘솔과 배치와 5분 점검이 같은 때에 띄우려 할 수 있다."""
    _make_run()
    fd = os.open(run_path("units.lock"), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            yield True
        except BlockingIOError:
            yield False
    finally:
        os.close(fd)


def _apply(wait, again=False, refeed=False):
    if wdhome.in_pytest() and wdhome.is_default():
        return ""                                       # 시험이 이 PC 의 진짜 유닛에 닿지 않게
    want = loopback() and owner.state().here
    if not (want and not again) and not os.path.exists(run_path(MARK)):
        return ""                                       # 끔이고 띄운 적도 없다 — 아무 프로세스도 안 띄운다
    with _units_lock(wait) as mine:
        if not mine:
            return ""
        return _turn_on(again, refeed) if want else _turn_off()


def ensure():
    """켜졌으면 문과 loopback 다리의 유닛이 떠 있게 하고, 껐으면 걷는다 → 못 한 까닭(됐으면 빈 글). **던지지 않는다.** 까닭은
    한 줄로 찍는다 — DB 를 여는 프로그램이 진입점에서 부르므로 무엇이 잘못돼도 그 프로그램은 돌아야 한다."""
    try:
        why = _apply(wait=False)
    except Exception as e:  # noqa: BLE001
        why = f"{type(e).__name__}: {e}"
    if why:
        print(f"[다리] {why}", file=sys.stderr, flush=True)
    return why


def restart(if_changed=False):
    """띄워 둔 것이 있으면 둘 다 새 코드로 다시 띄운다(문 먼저) → 못 한 까닭. 띄운 적이 없으면 아무것도 안 한다.

    `if_changed` 면 문과 다리의 코드가 그대로일 때 두고 간다(거울의 코드만 바뀌었으면 다리만). 배포가 이렇게 부른다 — 배포마다 도는 프로그램의 연결을 끊지 않는다."""
    if if_changed and loopback() and owner.state().here and os.path.exists(run_path(MARK)) and _same_code():
        return _apply(wait=True, refeed=True)
    return _apply(wait=True, again=True)


# ── 보기 ──────────────────────────────────────────────────────────────────

def _held(path):
    """그 잠금을 누가 쥐고 있나."""
    try:
        fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def links():
    """다리마다 `link-<이름>.json` 의 내용과 `alive`(그 프로세스가 지금 있나). 죽은 다리의 「이어짐」은 옛말이다."""
    out = []
    try:
        names = sorted(f for f in os.listdir(run_path()) if f.startswith("link-") and f.endswith(".json"))
    except OSError:
        return out
    for f in names:
        try:
            with open(run_path(f), encoding="utf-8") as fh:
                row = json.load(fh)
        except (OSError, ValueError):
            row = None
        row = row if isinstance(row, dict) else {"why": "상태 파일을 못 읽었다"}
        row = {"name": f[5:-5], "state": "", "why": "", "since": "", **row, "alive": _held(run_path(f[:-5] + ".lock"))}
        m = row.get("mirror")
        if isinstance(m, dict) and not m.get("why") and row["alive"] and row["state"] == LINKED:
            got = mirror.live(f[5:-5])                  # 디스크가 차면 다리가 까닭을 이 파일에도 못 적는다
            if got.lost and got.age is not None:
                row["mirror"] = {**m, "why": f"산 목록이 {got.age:.0f}초째 안 온다"}
        out.append(row)
    return out


def _listening(name):
    with contextlib.closing(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)) as s:
        s.settimeout(2)
        try:
            s.connect(run_path(name))
            return True
        except OSError:
            return False


def status():
    """지금. `ok` 는 켜졌으면 문과 loopback 다리가 다 되는 것, 껐으면 걷을 것이 안 남은 것이다."""
    o, on = owner.state(), loopback()
    marked = os.path.exists(run_path(MARK))
    got = {"loopback": on, "mirror": loopback_mirror(), "here": o.here, "gen": o.gen, "owner": o.owner, "error": o.error,
           "units": unit_states() if marked else {}, "door": _listening("door.sock"), "db": _listening("db.sock"), "links": links()}
    loop = next((x for x in got["links"] if x["name"] == LOOP), None)
    got["ok"] = bool(got["door"] and got["db"] and loop and loop["alive"] and loop["state"] == LINKED) if on and o.here else not marked
    return got


# 문의 오류 글(`dbdoor._locked` 과 그 옆의 둘). SQLite 자신의 「database is locked」 뒤에는 쌍점이 없다.
DOOR_ERRORS = ("database is locked: ", "DB 문이 거절했다", "DB 문에 못 붙는다")
WAIT_MAX_SEC = 5                # 합격선: 머지 한 건이 문을 기다린 초의 합


def _rows(name, since):
    """`run/<name>.jsonl` 의 `since` 뒤 줄들. 깨진 줄은 넘긴다."""
    out = []
    try:
        with open(run_path(name + ".jsonl"), encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    row = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(row, dict) and str(row.get("at", "")) >= since:
                    out.append(row)
    except FileNotFoundError:
        pass
    return out


def _door_merges(since):
    """문의 오류 글이 남은 머지 요청들."""
    import tracker
    conn = tracker.connect_ro()
    try:
        like = " OR ".join("instr(r.detail, ?)" for _ in DOOR_ERRORS)
        return [dict(r) for r in conn.execute(
            "SELECT r.id, r.issue_id, r.repo, r.state, r.updated, substr(r.detail, 1, 300) AS detail, "
            "(SELECT group_concat(s.name, ', ') FROM merge_stage s WHERE s.mr_id = r.id AND s.result = 'fail') AS stage "
            f"FROM merge_request r WHERE r.updated >= ? AND ({like}) ORDER BY r.id", (since, *DOOR_ERRORS))]
    finally:
        conn.close()


def _slim_reader(prog, where):
    """파일을 바로 읽기로 한 프로그램인가 — 작업자 PC 에서는 그 자리에 작은 사본(`slimdb`)이 있다. 훅이 못 거르는 `/proc` 줄의 몫이다."""
    if prog.startswith("test_decisions.py::"):          # 운영의 결정 글을 읽기로만 훑는 시험 — 작업자 PC 에서는 말뭉치가 없어 건너뛴다
        return True
    if prog == "python3" and where.startswith("sshd-session:"):     # 노트북 대시보드의 수집기 — ssh 로 보낸 `python3 -u -` 라 이름이 없다
        return True
    return prog in ("statusline_merge.py", "subagent-model.py") or (where == "statusline-command.sh" and prog.startswith("sqlite"))


def report(since=""):
    """판 2 의 합격선 셋을 센다: 문 때문에 진 머지, 머지 요청마다 문을 기다린 초, 문을 안 지나고 DB 를 연 프로그램."""
    waits, per, lost = _rows("door-wait", since), collections.defaultdict(lambda: {"sec": 0.0, "stmts": 0}), collections.Counter()
    whole = collections.Counter()
    for r in waits:
        if "req" in r:                                  # 머지 워커가 요청 하나를 끝낼 때 적는 줄 — 프로세스 전체의 줄과 겹쳐 세지 않는다
            per[r["req"]]["sec"] += r.get("sec") or 0
            per[r["req"]]["stmts"] += r.get("stmts") or 0
            continue
        whole.update({k: r.get(k) or 0 for k in ("conns", "stmts", "reconnects", "lost")}, programs=1)
        if r.get("lost"):
            lost[r.get("prog", "")] += r["lost"]
    by = collections.Counter((r.get("prog", ""), r.get("where") or r.get("parent", "")) for r in _rows("door-bypass", since))
    txns = _rows("door-txn", since)
    top = max(per.items(), key=lambda kv: kv[1]["sec"], default=None)
    failed, error = [], ""
    try:
        failed = _door_merges(since)
    except (sqlite3.Error, OSError) as e:
        error = f"머지 요청을 못 읽었다: {e}"
    checks = {"door_failed": None if error else not failed, "wait": top is None or top[1]["sec"] <= WAIT_MAX_SEC, "bypass": all(_slim_reader(*k) for k in by)}
    return {"since": since, "first": min((str(r["at"]) for r in waits), default=""), "failed": failed, "error": error,
            "merges": len(per), "max_wait": {"req": top[0], "sec": round(top[1]["sec"], 3), "stmts": top[1]["stmts"]} if top else None,
            "bypass": [{"prog": p, "where": w, "n": n, "known": _slim_reader(p, w)} for (p, w), n in by.most_common()],
            "whole": dict(whole), "lost": dict(lost), "txn": dict(collections.Counter(r.get("how", "") for r in txns)),
            "links": links(), "checks": checks, "ok": all(checks.values()) and bool(per)}


def main(argv):
    """`python3 pclink.py run --name <이름> --target <ssh 자리> …` 다리 하나. 유닛이 부른다."""
    import config
    import pcagent
    ap = argparse.ArgumentParser(prog="pclink.py")
    ap.add_argument("what", choices=["run"])
    ap.add_argument("--name", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--loopback", action="store_true")
    ap.add_argument("--feed", action="store_true", help="그 PC 의 세션 파일을 거울로 받는다")
    ap.add_argument("--key", default="")
    ap.add_argument("--ssh-config", default="")
    a = ap.parse_args(argv)
    if not a.name.replace("-", "").replace("_", "").isalnum() or not a.name.isascii():
        ap.error("이름은 영문자와 숫자와 - _ 만 쓴다")
    if a.feed and not pcagent._LINK_FEED_RE.fullmatch("feed=" + a.name):
        ap.error("거울을 받는 다리의 이름은 PC 이름의 꼴이다(소문자와 숫자와 -)")
    dbdoor.beside("다리")                                # 작은 사본을 DB 파일에서 바로 짓는다
    return Link(a.name, a.target, loopback=a.loopback, key=a.key, ssh_config=a.ssh_config, ssh=config.PC_SSH_BIN, feed=a.feed).run()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
