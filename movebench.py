"""관제소를 옮기기 앞에 「빨라지나」를 잰다(이슈 #20676 판 8) — 같은 DB 사본의 같은 화면을 두 PC 에서 지어 견준다.

`python3 movebench.py --db <사본.db> --rounds N` 은 JSON 한 줄을 낸다.

    {"screens": {이름: {"ms": 가운데 값, "n": 잰 수, "cold": 첫 짓기, "times": [...], "err": 못 지은 까닭(있을 때만)}},
     "load": {"before", "after"}(코어당 부하 평균), "cores", "python", "sec"}

`ratio(here, there)` 는 화면마다 `there / here`(1 보다 작으면 그 PC 가 빠르다)와 그 가운데 값이고, `sample` 은 두 PC 를 짧은 판으로
번갈아 부른다. 상대 PC 의 답은 ssh 의 출력을 `parse` 로 읽는다.

**재는 자리.** 화면은 새 파이썬 프로세스 하나에서 짓는다. 상태 뿌리와 HOME, 캐시는 사본 곁의 임시 폴더이고 플러그인은 끈다. 그 프로세스는
자식 프로그램(git·claude·ssh)과 망 연결을 못 열고, 캐시 갱신 스레드를 안 건다(`guard`) — 두 PC 에 무엇이 깔렸든 같은 일을 잰다. 그래서
git 이 드는 값은 안 잰다(파이썬이 그리고 DB 를 읽는 값이다). 콘솔은
띄우지 않고(`console.main` 을 안 부른다) 준 DB 는 읽어 베끼기만 한다. 만든 것은 끝나면 지운다. 상태 뿌리 아래의 DB 는 거절한다."""
import argparse
import io
import json
import os
import platform
import pwd
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time

import wdhome

SCREENS = ("issues", "issue_long", "issue_short", "decisions", "settings")
ROUNDS = 5
BUDGET_SEC = 40             # 이만큼 지나면 판을 더 돌리지 않는다(첫 판과 둘째 판은 늘 돈다) — 바쁜 PC 에서도 1분 안팎
CHILD_SEC = 150


class Refused(ValueError):
    """재지 않는 DB — 없거나 운영 것이다."""


# ── 막이 ──────────────────────────────────────────────────────────────────────────────────────

def _live_roots():
    """운영 상태 뿌리들 — 지금 뿌리, 기본 뿌리, 계정 홈의 기본 뿌리(`HOME` 을 갈아 끼운 자리에서도 잡게)."""
    roots = [wdhome.root(), wdhome.default_root()]
    try:
        roots.append(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, os.path.basename(wdhome.DEFAULT)))
    except KeyError:
        pass
    return roots


def refuse_live(db):
    """운영 트래커(상태 뿌리 아래, `WATCHDOG_TRACKER_DB`, 그것들의 링크)면 `Refused`."""
    real = os.path.realpath(db)
    for root in _live_roots():
        base = os.path.realpath(root)
        if real == base or real.startswith(base + os.sep):
            raise Refused(f"상태 뿌리 아래의 DB 는 재지 않는다 — {root} 밖에 사본을 떠라")
    lives = [os.environ.get("WATCHDOG_TRACKER_DB", "")] + [os.path.join(r, "tracker.db") for r in _live_roots()]
    for live in lives:
        if live and os.path.exists(live) and os.path.exists(real) and os.path.samefile(live, real):
            raise Refused("운영 트래커 DB 다 — 사본을 떠라")


def _blocked(*_a, **_kw):
    raise OSError("movebench: 재는 동안은 자식 프로그램과 망을 막는다")


class _Popen:
    """막힌 프로그램 — 아무것도 안 띄우고 「rc 128, 낸 것 없음」으로 끝난 것처럼 군다(저장소가 없는 `git` 과 같다). 던지면 그것을 안 받는
    화면(커밋이 있는 이슈 상세)은 통째로 못 짓는다."""
    returncode, pid = 128, 0

    def __init__(self, args, *_a, stdin=None, stdout=None, stderr=None, text=None, encoding=None, errors=None,
                 universal_newlines=None, **_kw):
        self.args = args
        pipe = io.StringIO if text or encoding or errors or universal_newlines else io.BytesIO
        self.stdin, self.stdout, self.stderr = (pipe() if f == subprocess.PIPE else None for f in (stdin, stdout, stderr))

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return None

    def communicate(self, input=None, timeout=None):
        return tuple(None if f is None else f.getvalue() for f in (self.stdout, self.stderr))

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        return None

    terminate = kill

    def send_signal(self, _sig):
        return None


def guard():
    """이 프로세스에서 자식 프로그램, 망 연결, 캐시의 뒤 갱신을 막는다. 콘솔을 싣기 전에 부른다 — import 가 부르는 것도 같은 답을 받는다."""
    subprocess.Popen = _Popen
    os.system = os.popen = os.posix_spawn = os.posix_spawnp = os.fork = _blocked
    socket.socket.connect = socket.socket.connect_ex = socket.getaddrinfo = _blocked
    import cache
    cache._refresh_async = lambda *_a, **_kw: None


# ── 고르기와 짓기(자식) ───────────────────────────────────────────────────────────────────────

def pick(conn):
    """(긴 이슈, 짧은 이슈) — 기록 글의 합이 가장 큰 것과 가장 작은 것. 같은 사본이면 어느 PC 에서나 같다. 이슈가 없으면 None."""
    sql = ("SELECT i.id FROM issue_task i JOIN issue_log l ON l.issue_id=i.id GROUP BY i.id "
           "ORDER BY SUM(LENGTH(l.text)) {0}, i.id {1} LIMIT 1")
    out = [conn.execute(sql.format(*o)).fetchone() for o in (("DESC", "ASC"), ("ASC", "DESC"))]
    return tuple(None if r is None else r[0] for r in out)


def _builders(long_id, short_id):
    """화면 이름 → 한 번 짓는 함수. 콘솔의 라우트가 부르는 것을 그대로 부른다."""
    import auth
    import console
    import decisions
    import settings_page
    import ui

    def target(path):
        def build():
            key = (path, None, True, None)
            code, _body = console.render_target(key, console.target_ctx(key, agents=({}, "")))
            if code != 200:
                raise RuntimeError(f"상태 {code}")
        return build

    def page(path, draw):
        def build():
            auth.bind_request({})
            ui.set_request_path(path)
            draw(auth.page_token())
        return build

    def missing():
        raise RuntimeError("기록이 있는 이슈가 없다")

    return {"issues": target("/issues"),
            "issue_long": target(f"/issues/{long_id}") if long_id else missing,
            "issue_short": target(f"/issues/{short_id}") if short_id else missing,
            "decisions": page("/decisions", lambda token: decisions.render_page(token, {})),
            "settings": page("/settings", settings_page.render_page)}


def _child(rounds):
    """→ `{이름: {"cold", "times", "err"}}`. 화면을 돌아가며 지어, 도중의 부하가 한 화면에 안 몰린다. 첫 판은 `cold` 다."""
    import dbdoor
    dbdoor.beside("movebench")              # 사본 곁에서 돈다 — DB 문을 안 지난다
    guard()
    start = time.monotonic()
    import prebuild_worker
    import tracker
    conn = tracker.connect()                # 표 점검은 사본에서 먼저 끝낸다
    try:
        long_id, short_id = pick(conn)
    finally:
        conn.close()
    builders = _builders(long_id, short_id)
    prebuild_worker.warm()
    out = {n: {"cold": None, "times": []} for n in SCREENS}
    for i in range(rounds + 1):
        if i > 1 and time.monotonic() - start > BUDGET_SEC:
            break
        for name in SCREENS:
            got = out[name]
            if "err" in got:
                continue
            began = time.perf_counter()
            try:
                builders[name]()
            except Exception as e:  # noqa: BLE001 — 못 지은 화면은 답에 적고 나머지를 잰다
                got["err"] = f"{type(e).__name__}: {e}"[:200]
                continue
            ms = round((time.perf_counter() - began) * 1000, 1)
            if i == 0:
                got["cold"] = ms
            else:
                got["times"].append(ms)
    return out


# ── 재기(부모) ────────────────────────────────────────────────────────────────────────────────

def _screen(times, colds, errs):
    """잰 것들 → 답의 화면 한 칸. 한 번이라도 지었으면 까닭은 안 싣는다."""
    out = {"ms": round(statistics.median(times), 1) if times else None, "n": len(times),
           "cold": round(statistics.median(colds), 1) if colds else None, "times": times}
    if not times:
        out["err"] = errs[0] if errs else "잰 것이 없다"
    return out


def _load():
    return round(os.getloadavg()[0] / (os.cpu_count() or 1), 2)


def _environment(tmp, db):
    """자식의 환경 — 관제소와 세션의 것은 물려주지 않는다."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", 'CLAUDE', "XDG_")) and k != "PYTHONPATH"}
    home = os.path.join(tmp, "home")
    env.update(HOME=home, WATCHDOG_HOME=os.path.join(home, ".watchdog"), WATCHDOG_TRACKER_DB=db,
               WATCHDOG_CACHE_DIR=os.path.join(tmp, "cache"), WATCHDOG_PLUGINS="", WATCHDOG_PLUGIN_PATH="")
    os.makedirs(env["WATCHDOG_HOME"], mode=0o700)
    return env


def measure(db, rounds=ROUNDS):
    """`db` 의 사본을 임시 폴더에 베껴 자식 하나로 잰다. 답의 꼴은 머리말. 자식이 통째로 못 돌면 화면마다 그 까닭이다."""
    began, before = time.monotonic(), _load()
    refuse_live(db)
    if not os.path.isfile(db):
        raise Refused(f"DB 가 없다 — {db}")
    with tempfile.TemporaryDirectory(prefix=".movebench-", dir=os.path.dirname(os.path.abspath(db))) as tmp:
        work = os.path.join(tmp, "x.db")
        for tail in ("", "-wal"):
            if os.path.exists(db + tail):
                shutil.copyfile(db + tail, work + tail)
        out = os.path.join(tmp, "out.json")
        argv = [sys.executable, os.path.abspath(__file__), "--child", out, "--rounds", str(max(1, rounds))]
        why = ""
        try:
            p = subprocess.run(argv, env=_environment(tmp, work), cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, text=True, errors="replace", timeout=CHILD_SEC)
            if p.returncode:
                why = f"재는 프로세스가 rc={p.returncode} — {p.stderr.strip()[-300:]}"
        except subprocess.TimeoutExpired:
            why = f"{CHILD_SEC}초 안에 못 끝났다"
        got = {}
        if not why:
            with open(out, encoding="utf-8") as f:
                got = json.load(f)
    screens = {}
    for name in SCREENS:
        g = got.get(name) or {}
        screens[name] = _screen(g.get("times") or [], [c for c in (g.get("cold"),) if c is not None], [why or g.get("err", "")])
    return {"screens": screens, "load": {"before": before, "after": _load()}, "cores": os.cpu_count() or 1,
            "python": platform.python_version(), "sec": round(time.monotonic() - began, 1)}


# ── 부르는 쪽 ─────────────────────────────────────────────────────────────────────────────────

def parse(text):
    """`movebench.py` 의 출력에서 답 — 마지막 JSON 줄. 없으면 `ValueError`(ssh 가 다른 말을 했다)."""
    for line in reversed((text or "").splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    raise ValueError(f"잰 답이 없다 — {(text or '').strip()[-300:]}")


def _merge(results):
    screens = {}
    for name in dict.fromkeys(n for r in results for n in r["screens"]):
        parts = [r["screens"][name] for r in results if name in r["screens"]]
        screens[name] = _screen([t for p in parts for t in p.get("times", [])],
                                [p["cold"] for p in parts if p.get("cold") is not None],
                                [p["err"] for p in parts if p.get("err")])
    return {**results[-1], "screens": screens, "load": {"before": results[0]["load"]["before"], "after": results[-1]["load"]["after"]},
            "sec": round(sum(r["sec"] for r in results), 1)}


def sample(here, there, batches=3):
    """`here()` 와 `there()`(답 dict 를 내는 함수)를 `batches` 판씩 번갈아 부르고 화면마다 합친다 → `{"here": 답, "there": 답}`. 판마다
    차례를 뒤집어 도중에 바뀌는 부하가 한쪽에만 안 실린다."""
    sides, got = {"here": here, "there": there}, {"here": [], "there": []}
    for i in range(batches):
        for name in (("here", "there") if i % 2 == 0 else ("there", "here")):
            got[name].append(sides[name]())
    return {name: _merge(results) for name, results in got.items()}


def ratio(here, there):
    """→ `{"screens": {이름: there/here | None}, "all": 그 가운데 값 | None}`. 한쪽이 못 지은 화면은 None 이고 `all` 에 안 든다."""
    screens = {}
    for name in dict.fromkeys([*here["screens"], *there["screens"]]):
        a, b = ((r["screens"].get(name) or {}).get("ms") for r in (here, there))
        screens[name] = round(b / a, 2) if a and b is not None else None
    known = [v for v in screens.values() if v is not None]
    return {"screens": screens, "all": round(statistics.median(known), 2) if known else None}


def main(argv=None):
    ap = argparse.ArgumentParser(description="같은 DB 사본의 화면을 지어 걸리는 시간을 잰다")
    ap.add_argument("--db", help="트래커 DB 의 사본")
    ap.add_argument("--rounds", type=int, default=ROUNDS)
    ap.add_argument("--child", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.child:
        got = _child(args.rounds)
        with open(args.child, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False)
        return 0
    if not args.db:
        ap.error("--db 가 있어야 한다")
    try:
        got = measure(args.db, args.rounds)
    except (Refused, OSError) as e:
        print(json.dumps({"err": str(e)}, ensure_ascii=False))
        return 2
    print(json.dumps(got, ensure_ascii=False, separators=(",", ":")))
    return 0 if any(s["n"] for s in got["screens"].values()) else 1


if __name__ == "__main__":
    for sig in (signal.SIGTERM, signal.SIGHUP):     # 끊겨도 임시 폴더를 지우고 나간다
        signal.signal(sig, lambda n, _f: sys.exit(128 + n))
    sys.exit(main())
