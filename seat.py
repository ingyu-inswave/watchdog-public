"""자리에 앉고 내리기(이슈 #20676 판 8, 설계서 11.3절) — 관제소를 옮기는 명령(`console_move`)이 PC 마다 부르는 몸통.

    python3 seat.py <동사>      # JSON 을 표준 입력으로 받고 한 줄 JSON 으로 답한다. 못 했으면 {"ok": false, "why": …} 이고 종료 코드 1

관제소를 받는 PC: `stage`(받을 자리) → `sit`(제자리에 놓고 주인이 된다) → `start` → `smoke` → `go`(멈춤을 푼다). 되돌리기는 `rise`.
넘기는 PC: `quiet`(콘솔과 타이머와 다리를 멈춘다) → `give`(작업자가 된다, 동사 이름은 `yield`) → 새 자리의 `go` 뒤에 `done`. 되돌리기는 `unyield`. `facts` 는 재기만 한다.

- **하기 앞에 적는다.** `sit` 과 `give` 는 할 일을 다 정해 `move/<동사>.json` 에 적고 시작한다. 어디서 끊겼든 같은 동사는 이어서 하고 되돌리는 동사는 거꾸로 걷는다.
  걸음마다 지금 있는 것을 보고 정하니 두 번 해도 같다. 적기 앞의 점검에서 지면 아무것도 안 바뀐 것이다.
- **지우지 않는다.** 자리에 있던 것은 `was-worker/<번호>/`(관제소가 될 때), `was-console/<번호>/`(작업자가 될 때), `was-seat/<번호>/`(앉았다 내려올 때 쓰던 것)로
  옮긴다. 지우는 것은 여기서 지은 것뿐이다.
- **보낸 DB 는 그대로 두고 복사본을 고쳐 앉힌다.** 관점을 뒤집은 DB 를 받은 자리에 돌려놓으면 다시 앉을 때 두 번 뒤집힌다.
- **주인은 자료가 다 놓인 뒤에 바뀐다.** 그 앞에 이 PC 의 프로그램이 DB 를 열면 작은 사본을 원본으로 읽는다.
- 유닛은 `homefiles` 의 표에 `hub` 로 적힌 이름만 만진다.
- **앉아서 받은 것은 내려올 때 `was-seat/<번호>/` 의 `db` 와 `home` 으로 간다.** 받은 자리(`move/in`)에 돌려놓으면 다음 옮기기의 `rsync --delete` 가 지운다.
- 비밀값은 파일로만 오간다. 답, 예외, 장부에는 이름만 든다."""
import contextlib
import errno
import fcntl
import glob
import json
import os
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import tomllib

import config
import front
import hold
import homefiles
import owner
import pcagent
import sitecfg
import timers
import units
import wdhome

ASK_MAX = 4 << 20
HOLD_WHY = "관제소를 이 PC 로 옮기는 중"
SMOKE = ("/issues", "/settings", "/sessions")
SMOKE_SEC = 90
OPEN_SEC = 20                   # 콘솔을 멈춘 뒤 DB 를 쥔 프로그램이 놓기를 기다리는 시간
NEVER = ("owner.json", "site.local.toml", "run", "move", "mirror", "was-console", "was-worker", "was-seat")      # 받은 것에 있으면 안 되는 이름
# 관제소일 때만 뜻이 있는 `run/` 의 것. 역할이 바뀌면 함께 옮겨 둔다
RUN_HUB = ("links-want.json", "links-failed.json", "link-*.json", "theirs-*.json", "moved-*.json", "pc-rounds.json", "pc-leave-move.json", "owner-asked.json",
           "console-at.json")
SECRETS_IN = ("google/*.json",)      # `console` 쪽 폴더에 든 비밀값(`consolecopy.secret_files`)
_BUSY = ("active", "activating", "reloading", "refreshing", "deactivating")


class Failed(Exception):
    """못 했다 — 까닭 한 줄. 비밀값을 담지 않는다."""


# ── 자리 ────────────────────────────────────────────────────────────────────

def _home(*parts):
    """이 사용자의 홈 아래. 시험이 진짜 홈을 가리키면 던진다."""
    p = os.path.join(os.path.expanduser("~"), *parts)
    if wdhome.in_pytest() and any(os.path.realpath(p).startswith(os.path.realpath(h) + os.sep) for h in wdhome._live_homes()):
        raise wdhome.LiveStateInTest(f"시험 안에서 이 PC 의 홈({p})에 닿으려 했다 — HOME 을 임시 폴더로 돌려라")
    return p


def _state(*parts):
    return wdhome.own_in_test(wdhome.path(*parts))


def _move(*parts):
    return wdhome.own_in_test(wdhome.path("move", *parts))


def _was(kind, gen, *parts):
    return wdhome.own_in_test({"console": wdhome.path("was-console"), "worker": wdhome.path("was-worker"), "seat": wdhome.path("was-seat")}[kind]
                              + os.sep + os.path.join(str(gen), *parts))


def _agent():
    return _home(".local", "share", "watchdog-pc", "pcagent.py")


def _unit_dir():
    return _home(".config", "systemd", "user")


def _systemctl(args):
    """시험이 가는 이음매 → `(rc, 글)`."""
    if wdhome.in_pytest():
        raise wdhome.LiveStateInTest("시험 안에서 이 PC 의 systemd 를 부르려 했다")
    env = {"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", **os.environ, "LC_ALL": "C"}
    p = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=90, env=env)
    return p.returncode, (p.stdout or p.stderr).strip()


def _folder(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def _put(path, data, mode=0o600):
    _folder(os.path.dirname(path))
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def _bytes(path):
    """없으면 None."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


# ── 장부 ────────────────────────────────────────────────────────────────────

def _book(verb):
    """끝나지 않은 장부, 없으면 None. 있는데 못 읽으면 `Failed` — 「없다」로 읽으면 하던 것 위에 새로 시작한다."""
    path = _move(verb + ".json")
    raw = _bytes(path)
    if raw is None:
        return None
    try:
        got = json.loads(raw)
        if isinstance(got, dict):
            return got
    except ValueError:
        pass
    raise Failed(f"{path} 를 못 읽는다. 무엇인지 보고 옮긴 뒤 다시 한다")


def _write(verb, book):
    _put(_move(verb + ".json"), json.dumps(book, ensure_ascii=False, indent=1).encode("utf-8"))


def _close(verb):
    with contextlib.suppress(FileNotFoundError):
        os.unlink(_move(verb + ".json"))


@contextlib.contextmanager
def _alone():
    """바꾸는 동사는 한 번에 하나다."""
    fd = os.open(_folder(_move()) + "/seat.lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failed("앞에 부른 것이 아직 돈다 — 끝난 뒤에 다시 한다") from None
        yield
    finally:
        os.close(fd)


def _number(ask):
    gen = ask.get("gen")
    if type(gen) is not int or gen < 1:
        raise Failed("번호(gen)가 없다")
    return gen


def _seen_gen():
    """이 PC 가 받아 본 가장 큰 번호."""
    return pcagent._link_seen(wdhome.root())


def _only_default():
    if config.INSTANCE:
        raise Failed(f"이름 있는 벌({config.INSTANCE})은 안 옮긴다 — PC 마다 하나인 자리(작업자의 코드, 세션 쪽 플러그인)를 기본 벌이 쓴다")


# ── 옮기고 되돌리기 ─────────────────────────────────────────────────────────

def _shift(src, dst):
    _folder(os.path.dirname(dst))
    try:
        os.rename(src, dst)
    except OSError as e:
        if e.errno != errno.EXDEV or not os.path.isfile(src):
            raise
        shutil.move(src, dst)


def _aside(path, to):
    """자리에 뜻밖에 있는 것을 `to` 로 치운다. 이미 있는 이름이면 뒤에 번호를 붙인다."""
    n, at = 1, to
    while os.path.lexists(at):
        n += 1
        at = f"{to}.{n}"
    _shift(path, at)


def _apply(ops, odd):
    """`[(지금 자리, 갈 자리, 종류)]`. `keep` 은 있던 것을 옮겨 두기, `place` 는 새것을 놓기다. 이미 한 줄은 지나간다."""
    for src, dst, kind in ops:
        if not os.path.lexists(src) or kind == "keep" and os.path.lexists(dst):
            continue
        if os.path.lexists(dst):            # 적은 뒤에 누가 그 자리에 새로 만들었다
            _aside(dst, os.path.join(odd, os.path.basename(dst)))
        _shift(src, dst)


def _back(ops, odd):
    """`_apply` 를 거꾸로. 어디까지 됐는지는 두 자리에 무엇이 있나로 안다."""
    for src, dst, kind in reversed(ops):
        if kind == "place":
            if os.path.lexists(src) or not os.path.lexists(dst):
                continue
            for tail in homefiles.DB_TAILS:             # 앉아서 쓴 DB 의 것이다. DB 보다 먼저 — 끊겨도 남의 DB 곁에 안 남는다
                if os.path.isfile(dst + tail):
                    os.replace(dst + tail, src + tail)
            _shift(dst, src)
        elif os.path.lexists(dst):
            if os.path.lexists(src):                    # 그사이 다른 역할이 놓은 것
                _aside(src, os.path.join(odd, os.path.basename(src)))
            _shift(dst, src)


def _files_put(rows):
    """`[{"at", "from", "keep", "had", "mode"}]` 를 놓는다. 있던 것은 `keep` 으로 옮긴다."""
    for r in rows:
        want = _bytes(r["from"])
        if want is None:
            raise Failed(f"놓을 파일이 없어졌다 — {r['from']}")
        if _bytes(r["at"]) == want and not os.path.islink(r["at"]):
            continue
        if os.path.lexists(r["at"]) and not os.path.lexists(r["keep"]):
            _shift(r["at"], r["keep"])
        _put(r["at"], want, r["mode"])


def _files_back(rows, odd):
    for r in reversed(rows):
        if os.path.lexists(r["keep"]):
            if os.path.lexists(r["at"]) and _bytes(r["at"]) != _bytes(r["from"]):
                _aside(r["at"], os.path.join(odd, os.path.basename(r["at"])))
            _shift(r["keep"], r["at"])
        elif not r["had"] and os.path.lexists(r["at"]):
            if _bytes(r["at"]) == _bytes(r["from"]):
                os.unlink(r["at"])
            else:
                _aside(r["at"], os.path.join(odd, os.path.basename(r["at"])))


def _file_row(at, source, keep, mode=0o600):
    """이미 같으면 None."""
    if _bytes(at) == _bytes(source) and not os.path.islink(at):
        return None
    if os.path.isdir(at) and not os.path.islink(at):
        raise Failed(f"{at} 이 폴더다 — 파일을 놓을 수 없다")
    return {"at": at, "from": source, "keep": keep, "had": os.path.lexists(at), "mode": mode}


def _sweep(*tops):
    """빈 폴더만 걷는다."""
    for top in tops:
        for folder, _dirs, _files in os.walk(top, topdown=False):
            with contextlib.suppress(OSError):
                os.rmdir(folder)
        with contextlib.suppress(OSError):
            os.rmdir(os.path.dirname(top))


def _hub_runs():
    """`run/` 에 있는 관제소의 것."""
    d = wdhome.path("run")
    try:
        return sorted(n for n in os.listdir(d) if homefiles.named(n, RUN_HUB))
    except FileNotFoundError:
        return []


# ── 유닛 ────────────────────────────────────────────────────────────────────

def _sides():
    try:
        return homefiles.tables(config.enabled_plugin_dirs().values())
    except (OSError, ValueError) as e:
        raise Failed(f"플러그인의 homefiles.toml 을 못 읽었다({type(e).__name__})") from None


def _order(names):
    return sorted(names, key=lambda n: (n == "console.service", n.endswith(".service"), n))


def _word(verb, name):
    rc, said = _systemctl([verb, name])
    word = said.split()[0] if said.split() else ""
    if not re.fullmatch(r"[a-z-]+", word):
        raise Failed(f"{name} 의 상태를 못 물었다(systemctl {verb}, rc={rc})")
    return word


def hub_units():
    """이 PC 에 깔린 관제소의 유닛 `{이름: {"enabled", "active"}}`."""
    d = _unit_dir()
    return {n: {"enabled": _word("is-enabled", n) in ("enabled", "enabled-runtime"), "active": _word("is-active", n) in _BUSY}
            for n in _order(u for u, side in _sides()[1].items() if side == "hub") if os.path.lexists(os.path.join(d, n))}


def _ctl(verb, names):
    """이름을 다 적은 유닛에만. 하나씩 한다 — 없는 하나가 나머지를 막지 않게."""
    for n in names:
        rc, said = _systemctl([verb, n])
        if rc:
            raise Failed(f"systemctl --user {verb} {n} 이 졌다(rc={rc}) — {said[-200:]}")


def _halt(names):
    have = [n for n in _order(names) if os.path.lexists(os.path.join(_unit_dir(), n))]
    for n in have:
        _systemctl(["stop", n])
    if live := [n for n in have if _word("is-active", n) in _BUSY]:
        raise Failed(f"멈췄는데 아직 돈다 — {', '.join(live)}")
    return have


def unit_texts(over=None):
    """새 자리에 깔 유닛의 글 `{이름: 글}` — 관제소를 따라가는 것만. **원본 트리에서 부른다**(배포 사본에는 템플릿이 없다). `over` 는 새 자리에서 다른 값이다(`units.NAMES`)."""
    sides = _sides()[1]
    got = {n: text for n, (_o, text) in units.render(over=over).items() if sides.get(n) == "hub"}
    if "console.service" not in got:
        raise Failed("유닛의 템플릿이 없다 — 원본 저장소의 코드로 부른다")
    return got


def _openers(path):
    """`path` 를 연 다른 프로세스들 `["이름(번호)"]`."""
    import dbguard
    out = []
    want = {os.path.realpath(path) + t for t in ("", "-wal", "-shm")}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        if int(pid) != os.getpid() and want & set(dbguard._fd_links(pid)) and dbguard._sees_ours(pid, os.path.realpath(path)):
            with contextlib.suppress(OSError):
                with open(f"/proc/{pid}/comm", encoding="utf-8", errors="replace") as f:
                    out.append(f"{f.read().strip()}({pid})")
    return sorted(out)


def _nobody(path):
    end = time.monotonic() + OPEN_SEC
    while left := _openers(path):
        if time.monotonic() >= end:
            raise Failed(f"DB 를 쥔 프로그램이 안 놓는다 — {', '.join(left[:8])}")
        time.sleep(0.5)


# ── 나를 것 ─────────────────────────────────────────────────────────────────

def cargo(conn=None, was=None):
    """관제소를 옮길 때 이 PC 에서 보낼 것 → `{"items": [{"from", "to", "kind": "db|dir|file"}], "unknown": [쪽이 안 적힌 이름], "outside": [홈 밖이라 못 나르는 비밀값의 이름]}`.
    `to` 는 `move/in` 아래의 자리다. `db` 는 sqlite 백업으로 떠서 보낸다. `conn` 을 주면 비밀값(`consolecopy.secret_files`) 가운데 상태 뿌리 밖의 것도 든다.
    `was` 는 이 PC 가 벌써 내려놓은 번호다: `was-console/<번호>` 로 옮긴 것과 제자리에 남긴 것(`homefiles.STAY`, 비밀값)을 합친다."""
    root, sides = wdhome.root(), _sides()[0]
    items, unknown, outside = [], [], []
    gone = set(os.listdir(_was("console", was))) if was else set()
    for name in sorted({*os.listdir(root), *gone}):
        side, path = homefiles.side_of(name, sides), _was("console", was, name) if name in gone else os.path.join(root, name)
        if not side:
            unknown.append(name)
        if side not in ("console", "console>copy", "secret") or homefiles.named(name, homefiles.FRESH) or homefiles.db_of(name) != name \
                or not (os.path.isdir(path) or os.path.isfile(path)):
            continue
        items.append({"from": path, "to": f"home/{name}", "kind": "db" if name.endswith(".db") else "dir" if os.path.isdir(path) else "file"})
    if conn is not None:
        import consolecopy
        top, me = os.path.realpath(root) + os.sep, os.path.expanduser("~") + os.sep
        for s in consolecopy.secret_files(conn):
            if s.text is not None or os.path.realpath(s.path).startswith(top) or s.path.startswith(top):
                continue
            if s.path.startswith(me):
                items.append({"from": s.path, "to": "out/" + s.path[len(me):], "kind": "file"})
            else:
                outside.append(s.name)
    return {"items": items, "unknown": unknown, "outside": outside}


# ── 재기 ────────────────────────────────────────────────────────────────────

def _run(argv):
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20, env={**os.environ, "LC_ALL": "C"}).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _meminfo():
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            got = dict(ln.split(":", 1) for ln in f)
        return {"total": int(got["MemTotal"].split()[0]) * 1024, "free": int(got["MemAvailable"].split()[0]) * 1024}
    except (OSError, ValueError, LookupError):
        return None


def _stands(path):
    """무엇이 있나. 빈 폴더는 없는 것이다 — 보내다 끊긴 자리다."""
    try:
        return bool(os.listdir(path))
    except NotADirectoryError:
        return True
    except FileNotFoundError:
        return False


def facts(ask):
    """이 PC 의 지금. 아무것도 안 바꾼다. 못 잰 것은 null 이다. `ask`: `{"bind": 앞문이 묶을 주소, "paths": [있나 볼 자리들]}`(둘 다 없어도 된다)."""
    o, out = owner.state(), {}

    def tell(key, do):
        try:
            out[key] = do()
        except (Failed, front.Failed, OSError, ValueError, pcagent.Refusal, subprocess.SubprocessError) as e:
            out[key], out.setdefault("unread", {})[key] = None, f"{type(e).__name__}: {e}" if not isinstance(e, OSError) else e.strerror
    me = os.path.expanduser("~")
    disk = os.statvfs(wdhome.root() if os.path.isdir(wdhome.root()) else me)
    tell("link_gen", _seen_gen)
    tell("units", hub_units)
    tell("front", front.placed)
    tell("front_here", lambda: front.here(ask["bind"]) if ask.get("bind") else None)
    tell("key_line", lambda: _key_state()[0])
    tell("books", lambda: [v for v in ("quiet", "yield", "sit", "let-in") if _book(v)])
    linger = _run(["loginctl", "show-user", str(os.getuid()), "-p", "Linger", "--value"])
    claude = shutil.which("claude", path=os.pathsep.join((os.environ.get("PATH", ""), os.path.join(me, ".local", "bin"))))
    return {**out, "host": socket.gethostname(), "pc_name": owner.pc_name(), "user": _run(["id", "-un"]), "home": me, "root": wdhome.root(),
            "owner": {"here": o.here, "gen": o.gen, "name": owner.mine()[1], "error": o.error}, "time": time.time(),
            "disk": {"free": disk.f_bavail * disk.f_frsize, "total": disk.f_blocks * disk.f_frsize}, "memory": _meminfo(), "cpus": os.cpu_count(),
            "linger": {"yes": True, "no": False}.get(linger), "systemd": _run(["systemctl", "--user", "is-system-running"]) or None, "proxyd": front.proxyd(),
            "python": ".".join(map(str, sys.version_info[:3])), "claude": claude or "", "hold": hold.why(),
            "login": os.path.isfile(os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(me, ".claude"), ".credentials.json")),
            "seen_from": (os.environ.get("SSH_CONNECTION") or "").partition(" ")[0], "code": os.path.dirname(os.path.abspath(__file__)),
            "paths": {p: _stands(os.path.expanduser(p)) for p in ask.get("paths") or [] if isinstance(p, str)},
            "was": {k: sorted(os.listdir(wdhome.path(k))) if os.path.isdir(wdhome.path(k)) else [] for k in ("was-console", "was-worker", "was-seat")}}


# ── 관제소를 받는 쪽 ────────────────────────────────────────────────────────

def stage(ask):
    """받을 자리를 짓는다 → `{"in", "home", "out", "units", "link_dest": {이름: [자리들]}}`. `link_dest` 는 이 PC 에 이미 있는 앞 벌이라 rsync 의 `--link-dest` 에
    준다: 바뀐 것만 온다. 여러 번 불러도 받은 것은 그대로다."""
    _only_default()
    if _book("sit"):
        raise Failed("앉다 만 것이 있다 — 먼저 되돌린다(rise)")
    top = _folder(_move("in"))
    if os.path.islink(top):
        raise Failed(f"{top} 이 심링크다")
    got = {n: _folder(os.path.join(top, n)) for n in ("home", "out", "units")}
    past = [wdhome.root(), *(p for n in _seats() if os.path.isdir(p := _was("seat", n, "home"))), *(wdhome.path("was-console", n) for n in _past())]
    sides = _sides()[0]
    names = {n for d in past for n in os.listdir(d) if homefiles.side_of(n, sides) in ("console", "console>copy") and not homefiles.named(n, homefiles.FRESH)
             and os.path.isdir(os.path.join(d, n)) and not os.path.islink(os.path.join(d, n))}
    return {"in": top, **got, "link_dest": {n: [os.path.join(d, n) for d in past if os.path.isdir(os.path.join(d, n))][:4] for n in sorted(names)}}


def _past():
    """`was-console` 의 번호들, 새것부터."""
    with contextlib.suppress(FileNotFoundError):
        return sorted((n for n in os.listdir(wdhome.path("was-console")) if n.isdigit()), key=int, reverse=True)
    return []


def _seats(gen=None):
    """`was-seat` 의 이름들, 새것부터. `gen` 을 주면 그 번호의 것만 — 사본으로 켜기를 그만두면 같은 번호로 다시 앉는다(`5`, `5.2`)."""
    with contextlib.suppress(FileNotFoundError):
        got = [tuple(map(int, n.split("."))) for n in os.listdir(wdhome.path("was-seat")) if re.fullmatch(r"\d+(\.\d+)?", n)]
        return [".".join(map(str, t)) for t in sorted(got, reverse=True) if gen in (None, t[0])]
    return []


def left(gen):
    """`gen` 으로 앉아 있던 동안 이 PC 에 들어온 것 → `{"kept": 자리, "since": 콘솔을 켠 때나 null}`, 앉은 적이 없으면 `{}`."""
    for n in _seats(gen):
        if raw := _bytes(_was("seat", n, "sit.json")):
            return {"kept": _was("seat", n), "since": json.loads(raw).get("started")}
    return {}


def _is_db(path):
    with open(path, "rb") as f:
        head = f.read(100)
    if pcagent._is_slim(head):
        raise Failed(f"받은 {os.path.basename(path)} 가 작업자의 작은 사본이다")
    return head[:16] == b"SQLite format 3\0"


def _incoming(ask):
    """받은 것이 다 있고 읽히나 → `(놓을 이름들, 그 가운데 DB, 덮은 뒤의 사이트 설정)`."""
    d, sides = _move("in", "home"), _sides()[0]
    try:
        names = sorted(os.listdir(d))
    except FileNotFoundError:
        raise Failed("받은 것이 없다 — stage 뒤에 자료를 먼저 보낸다") from None
    for need in ("tracker.db", "site.toml", "token"):
        if need not in names or not os.path.isfile(os.path.join(d, need)) or not os.path.getsize(os.path.join(d, need)):
            raise Failed(f"받은 것에 {need} 이 없거나 비었다")
    if bad := [n for n in names if n in NEVER or homefiles.db_of(n) != n or homefiles.side_of(n, sides) in ("pc", "pc>mirror", "home>mirror")]:
        raise Failed(f"받은 것에 PC 마다의 것이나 DB 곁의 파일이 섞였다 — {', '.join(bad)}")
    dbs = [n for n in names if n.endswith(".db") and os.path.isfile(os.path.join(d, n))]
    for n in dbs:
        if not _is_db(os.path.join(d, n)):
            raise Failed(f"받은 {n} 이 SQLite 의 DB 가 아니다")
    text = _bytes(os.path.join(d, "site.toml"))
    if text.split(b"\n", 1)[0] == pcagent.CODE_SITE_HEAD.encode():
        raise Failed("받은 site.toml 이 작업자에 가려 쓴 것이다 — 관제소의 원본을 보낸다")
    try:
        site = sitecfg._over(tomllib.loads(text.decode("utf-8")), sitecfg._without_none(json.loads(json.dumps(ask.get("local") or {}))))
    except (ValueError, TypeError, AttributeError) as e:
        raise Failed(f"받은 site.toml 이나 이 PC 만의 값을 못 읽는다({type(e).__name__})") from None
    return names, dbs, site


def _roomy(site):
    """콘솔이 돌 배포 사본이 있나 → 사람에게 할 말들."""
    paths = site.get("paths") or {}
    deploy = os.path.expanduser(str(paths.get("deploy_dir") or os.path.dirname(os.path.abspath(__file__))))
    if lost := [f for f in ("console.py", "pclink.py", "dbdoor.py", "pcagent.py") if not os.path.isfile(os.path.join(deploy, f))]:
        raise Failed(f"배포 사본이 없거나 모자라다 — {deploy} 에 {', '.join(lost)} 이 없다")
    tools = os.path.expanduser(str(paths.get("cli_bin") or os.path.join(deploy, "bin")))
    return [] if os.path.isfile(os.path.join(tools, "deploy-console")) else [f"{tools} 에 deploy-console 이 없다 — 이 PC 에서 배포를 못 하고 다른 작업자에 줄 코드를 못 짓는다"]


def _plan_sit(ask):
    """할 일을 모두 정한다. 여기까지는 아무것도 안 바꾼다."""
    _only_default()
    gen, name, o = _number(ask), ask.get("owner"), owner.state()
    turn, on, local = ask.get("turn"), ask.get("on") or [], ask.get("local") or {}
    if o.error or o.here and os.path.lexists(owner.path()):
        raise Failed(o.error or f"이 PC 가 벌써 관제소 PC 다(번호 {o.gen})")
    if o.here and not ask.get("alone"):         # 주인 파일이 없는 PC. 사본으로 켤 때만 받는다
        raise Failed("이 PC 는 작업자가 아니다 — owner.json 이 없다")
    if not (isinstance(name, str) and name) or o.owner and o.owner != name:
        raise Failed(f"관제소의 이름이 다르다 — 이 PC 는 {o.owner or '아무 데도 안 매였'}{'의 작업자다' if o.owner else '다'}")
    if gen <= max(o.gen, _seen_gen()):
        raise Failed(f"번호 {gen} 은 이 PC 가 아는 번호 {max(o.gen, _seen_gen())} 보다 커야 한다")
    if not (isinstance(turn, dict) and isinstance(turn.get("old"), str) and isinstance(turn.get("new"), str)):
        raise Failed("어느 PC 에서 어느 PC 로 옮기는지(turn) 안 적었다")
    names, dbs, site = _incoming(ask)
    notes = _roomy(site)
    d, ours, root = _move("in"), [u for u, side in homefiles.UNITS.items() if side == "hub"], wdhome.root()
    texts = sorted(os.listdir(os.path.join(d, "units"))) if os.path.isdir(os.path.join(d, "units")) else []
    if odd := [u for u in texts if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.(service|timer|path)", u)]:
        raise Failed(f"받은 유닛의 이름이 이상하다 — {', '.join(odd)}")
    if lost := [u for u in {*ours, *on} if u not in texts]:
        raise Failed(f"받은 유닛에 {', '.join(sorted(lost))} 이 없다")
    keep = _was("worker", gen)
    if os.path.lexists(keep):
        raise Failed(f"{keep} 이 벌써 있다 — 번호를 올려 다시 한다")
    seat, n = str(gen), 1
    while os.path.lexists(_was("seat", seat)):
        n += 1
        seat = f"{gen}.{n}"
    ops = []
    for n in [*names, "site.local.toml"]:
        if n in dbs:
            ops += [(_state(n + t), os.path.join(keep, n + t), "keep") for t in homefiles.DB_TAILS if os.path.lexists(_state(n + t))]
        if os.path.lexists(_state(n)):
            ops.append((_state(n), os.path.join(keep, n), "keep"))
        if n in names:
            ops.append((_move("db", n) if n in dbs else os.path.join(d, "home", n), _state(n), "place"))
    ops += [(_state("run", n), os.path.join(keep, "run", n), "keep") for n in _hub_runs()]
    files = [_file_row(os.path.join(_unit_dir(), u), os.path.join(d, "units", u), os.path.join(keep, "units", u), 0o644) for u in texts]
    for folder, _dirs, fs in os.walk(os.path.join(d, "out")):
        for f in fs:
            src = os.path.join(folder, f)
            rel = os.path.relpath(src, os.path.join(d, "out"))
            if (os.path.realpath(_home(rel)) + os.sep).startswith(os.path.realpath(root) + os.sep) or not stat.S_ISREG(os.lstat(src).st_mode):
                raise Failed(f"상태 뿌리 밖의 파일로 받을 수 없는 것이다 — {rel}")
            files.append(_file_row(_home(rel), src, os.path.join(keep, "out", rel)))
    code = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pcagent.py")
    files.append(_file_row(_agent(), code, os.path.join(keep, "pcagent.py")))
    link, far = _home(".local", "bin", "watchdog"), os.path.join(os.path.dirname(_agent()), "code", "bin", "watchdog")
    to = os.path.join(os.path.expanduser(str((site.get("paths") or {}).get("cli_bin") or "")), "watchdog")
    turned = [link, far, to] if os.path.islink(link) and os.readlink(link) == far and os.path.isfile(to) else None     # 작업자의 코드는 이제 아무도 새로 안 놓는다
    return {"gen": gen, "seat": seat, "owner": name, "was": {"here": o.here, "gen": o.gen, "owner": o.owner, "file": os.path.lexists(owner.path())}, "turn": turn, "skip": ask.get("skip"),
            "on": sorted(on), "units": texts, "local": local, "dbs": dbs, "stood": sorted(os.listdir(root)), "ops": ops, "files": [f for f in files if f], "link": turned,
            "front": front.placed(_unit_dir()), "held": not hold.why(), "notes": notes, "at": time.time(), "done": False}


def _turn_db(book):
    """받은 DB 를 복사해 거기서 관점을 뒤집는다. 끝까지 된 것만 장부에 적히고, 아니면 처음부터 다시 한다."""
    import hubturn
    import pcs
    import tracker
    work = _move("db")
    if os.path.isdir(work):
        shutil.rmtree(work)
    _folder(work)
    for n in book["dbs"]:
        shutil.copyfile(_move("in", "home", n), os.path.join(work, n))
        os.chmod(os.path.join(work, n), 0o600)
    path, t = os.path.join(work, "tracker.db"), book["turn"]
    try:
        with contextlib.closing(tracker.connect(path)) as conn:
            if (said := conn.execute("PRAGMA quick_check(1)").fetchone()[0]) != "ok":
                raise Failed(f"받은 tracker.db 가 깨졌다({said})")
            out = hubturn.turn(conn, t["old"], t["new"], ssh_old=t.get("ssh_old") or "", sessions=t.get("sessions", False), seats=t.get("seats"))
            if book.get("skip") is not None:
                out["skip"] = hubturn.skip(conn, book["skip"])
            conn.execute("DELETE FROM deploy_state")        # 옛 자리에서 돌던 배포의 알림이다. 남으면 작업자의 머지가 90초 쉰다
            conn.commit()
            ssh = {r["name"]: r["ssh"] for r in pcs.rows(conn)}
            book["moved"] = {pc: {"rows": rows, "ssh": ssh.get(pc, "")} for pc, rows in hubturn.quarantined(conn).items()}
    except (hubturn.Refused, sqlite3.Error) as e:
        raise Failed(f"DB 의 관점을 못 뒤집었다 — {e}") from None
    if left := [t for t in homefiles.DB_TAILS if os.path.lexists(path + t) and os.path.getsize(path + t) and t != "-shm"]:
        raise Failed(f"고친 DB 곁에 {', '.join(left)} 가 남았다")
    for t in homefiles.DB_TAILS:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path + t)
    book["turned"] = out


def _site_reads(tls):
    """놓은 사이트 설정이 새 프로세스에서 읽히고 인증서가 있나."""
    code = "import config, os; print('자리', all(map(os.path.isfile, (config.TLS_CERT, config.TLS_KEY))))"
    p = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.abspath(__file__)), capture_output=True, text=True, timeout=60)
    if p.returncode:
        raise Failed(f"놓은 사이트 설정으로 관제소의 코드가 안 실린다 — {(p.stderr.strip().splitlines() or ['까닭 모름'])[-1][:300]}")
    if tls and "자리 True" not in p.stdout:
        raise Failed("인증서나 그 열쇠가 제자리에 없다 — 앞문 뒤의 콘솔은 인증서 없이 안 뜬다")


def sit(ask):
    """받은 것을 제자리에 놓고 유닛을 꺼진 채 깔고 관제소 PC 가 된다(멈춤을 건 채). 끊겼으면 이어서 한다.

    `ask`: `{"gen", "owner": 관제소의 이름, "turn": {"old", "new", "ssh_old", "sessions", "seats"}, "on": [켤 타이머들], "local": 이 PC 만의 사이트 값, "skip": 사본이 묵은
    분이나 null, "alone": 작업자가 아니던 PC 에서도 되나}`."""
    import quarantine
    book = _book("sit")
    if book and book["gen"] != ask.get("gen"):
        raise Failed(f"번호 {book['gen']} 으로 앉다 만 것이 있다 — 먼저 되돌린다(rise)")
    if not book:
        if owner.state().here and os.path.lexists(owner.path()) and owner.state().gen == ask.get("gen"):
            return {"already": True}
        book = _plan_sit(ask)
        if gave := _book("yield"):              # 앞서 관제소를 넘긴 PC 로 돌아왔다
            _file_away(gave)
        _write("sit", book)
    if not book["done"]:
        odd = _was("seat", book["seat"], "odd")
        if not book.get("turned"):
            _turn_db(book)
            _write("sit", book)
        if book["held"]:
            hold.put(HOLD_WHY, "seat")
        if book["front"]:                       # 이 PC 가 앞문이었다. 콘솔이 그 주소에 묶는다
            front.drop(unit_dir=_unit_dir(), systemctl=_systemctl)
        if not book.get("laid"):
            _apply(book["ops"], odd)
            book["laid"] = True                 # 여기부터 생기는 `run/` 의 것과 site.local.toml 은 앉아서 만든 것이다
            _write("sit", book)
        if book["local"]:
            sitecfg.write_local(book["local"], _state("site.toml"))
        _files_put(book["files"])
        _reload()
        if book["link"]:
            _relink(book["link"][0], book["link"][2])
        for pc, m in book["moved"].items():
            quarantine.add(pc, m["rows"], gen=book["gen"], target=m["ssh"])
        _site_reads(bool((book["local"].get("console") or {}).get("redirect")))
        owner.write(True, book["gen"], book["owner"])
        book["done"] = True
        _write("sit", book)
    return {"gen": book["gen"], "turned": {k: v for k, v in book["turned"].items() if k != "work"}, "moved": sorted(book["moved"]), "notes": book["notes"],
            "on": _willing(book)}


def _reload():
    rc, said = _systemctl(["daemon-reload"])
    if rc:
        raise Failed(f"systemctl --user daemon-reload 가 졌다(rc={rc}) — {said[-200:]}")


def _relink(at, to):
    tmp = f"{at}.{os.getpid()}"
    os.symlink(to, tmp)
    os.replace(tmp, at)


def _willing(book):
    """켤 타이머 — 옛 자리에서 켜져 있던 것 가운데 화면에서 끈 것을 뺀다."""
    off = timers.read_off(_state("timers-off.json"))
    return [n for n in book["on"] if n != "console.service" and n.rpartition(".")[0] not in off]


def _seated():
    book = _book("sit")
    if not (book and book["done"] and owner.state().here):
        raise Failed("앉은 자리가 아니다 — sit 이 먼저다")
    return book


def start(_ask):
    """문, 다리, 콘솔을 켠다. 새 프로세스에서 부른다 — 사이트 설정은 프로세스마다 한 번 읽힌다."""
    import pclink
    book = _seated()
    if not book.get("started"):
        _write("sit", {**book, "started": time.time()})
    if why := pclink.settle(follow_table=True):
        raise Failed(f"문이나 다리를 못 놓았다 — {why}")
    _ctl("enable", ["console.service"])
    _ctl("start", ["console.service"])
    return {"links": sorted(pclink._linked())}


def smoke(ask):
    """화면 셋을 이 PC 에서 연다 → `{"screens": [{"path", "ms", "bytes"}]}`. 하나라도 시한 안에 안 열리면 진다."""
    import urllib.request
    end, out = time.monotonic() + min(float(ask.get("sec") or SMOKE_SEC), 600), []
    opener = config.console_opener(config.OPS_SVC_BASE) or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for path in SMOKE:
        while True:
            begun = time.monotonic()
            try:
                with opener.open(urllib.request.Request(config.OPS_SVC_BASE + path, headers=config.cli_get_headers("console-move")), timeout=30) as r:
                    size, status = len(r.read()), r.status
                if status == 200 and size:
                    break
                why = f"상태 {status}, {size}바이트"
            except (OSError, ValueError) as e:
                why = f"{type(e).__name__}: {getattr(e, 'reason', None) or e}"
            if time.monotonic() >= end:
                raise Failed(f"{path} 가 안 열린다 — {str(why)[:200]}")
            time.sleep(1)
        out.append({"path": path, "ms": round((time.monotonic() - begun) * 1000), "bytes": size})
    return {"screens": out}


def go(ask):
    """멈춤을 풀고 타이머를 켠다. 여기서부터는 되돌리기가 아니라 되옮기기다. `ask`: `{"last": 설정 `move.last` 에 적을 것이나 null}`."""
    if not _book("sit") and owner.state().here:
        _unload()
        return {"already": True}
    book = _seated()
    _write("sit", {**book, "going": True})
    if ask.get("last"):
        import tracker
        with contextlib.closing(tracker.connect()) as conn:
            tracker.setting_set(conn, "move.last", json.dumps({**ask["last"], "gen": book["gen"]}, ensure_ascii=False))
    on = _willing(book)
    if ask.get("lift", True):
        hold.lift()
    _ctl("enable", on)
    _ctl("start", on)
    _shift(_move("sit.json"), _was("worker", book["gen"], "sit.json"))
    _unload()
    return {"on": on}


def _unload():
    """받은 자리를 비운다 — 비밀값과 DB 의 사본이 들었고, 모두 제자리에 놓인 뒤다."""
    for n in ("in", "db"):
        shutil.rmtree(_move(n), ignore_errors=True)


def _born(book):
    """앉은 뒤에 상태 뿌리에 새로 생긴 관제소의 이름들. 보낸 것과 앉기 앞부터 있던 것은 아니다."""
    sides, known = _sides()[0], {*book["stood"], *(os.path.basename(dst) for _src, dst, kind in book["ops"] if kind == "place")}
    return [n for n in sorted(os.listdir(wdhome.root())) if homefiles.db_of(n) not in known and n not in known and homefiles.side_of(n, sides) in ("console", "console>copy")
            and not homefiles.named(n, homefiles.FRESH)]


def _shed(kept=""):
    """받은 자리의 비밀값만 지운다. 큰 자료는 남긴다. `out` 은 모두 비밀값의 자리다(`cargo`). `kept` 는 함께 볼 `was-seat` 의 이름이다."""
    shutil.rmtree(_move("in", "out"), ignore_errors=True)
    with contextlib.suppress(FileNotFoundError):
        sides = _sides()[0]
        for n in os.listdir(_move("in", "home")):
            if homefiles.side_of(n, sides) == "secret":
                p = _move("in", "home", n)
                shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
    for g in SECRETS_IN:
        for top in (_move("in", "home"), *([_was("seat", kept, "home")] if kept else [])):
            for p in glob.glob(os.path.join(glob.escape(top), g)):
                os.unlink(p)


def rise(ask):
    """앉았거나 앉다 만 것을 거꾸로 — 켠 것을 끄고 다시 작업자가 된다. 앉아 있는 동안 쓴 것은 비밀값만 빼고 `was-seat` 에 남고, 답의 `kept` 가 그 자리다.

    `ask`: `{"gen", "sat": 앉으라고 했던 번호, "unsaid": 앉은 번호를 들은 PC 가 없나}`. 앞 답이 끊겨 다시 물으면 `sat` 으로 그 자리를 찾아 말한다. `unsaid` 면 주인 파일을 앉기 앞의 것으로 되돌린다 — 큰 번호를 남기면 살아 있는 옛 관제소가 듣고 물러난다."""
    import pclink
    book = _book("sit")
    if not book:
        if owner.state().here and os.path.lexists(owner.path()):
            raise Failed("이미 푼 관제소다 — 되돌리기가 아니라 되옮기기(--back)로 한다")
        _shed()
        return {"already": True, **(left(ask["sat"]) if ask.get("sat") else {})}
    if book.get("going"):
        raise Failed("이미 풀기 시작했다 — go 를 마저 한 뒤 되옮기기(--back)로 한다")
    gen, was, o = _number(ask), book["was"], owner.state()
    if gen <= book["gen"]:
        raise Failed(f"번호 {gen} 은 앉은 번호 {book['gen']} 보다 커야 한다")
    odd, used = _was("seat", book["seat"], "odd"), book["done"] or o.here
    if used:
        have = _halt(book["units"])
        if o.here and (why := pclink.down()):
            raise Failed(f"문이나 다리를 못 걷었다 — {why}")
        for n in have:
            _systemctl(["disable", n])
        if os.path.lexists(_state("tracker.db")):
            _nobody(_state("tracker.db"))
        owner.write(False, gen, book["owner"])
    if not book.get("peeled"):                  # 앉아서 생긴 것. 옛것을 되돌려 놓은 뒤에 다시 하면 그것까지 치운다
        if book.get("laid"):
            if book["local"] and os.path.lexists(_state("site.local.toml")):
                _aside(_state("site.local.toml"), _was("seat", book["seat"], "site.local.toml"))
            for n in _hub_runs():
                _aside(_state("run", n), _was("seat", book["seat"], "run", n))
            for n in _born(book) if used else ():
                _aside(_state(n), _was("seat", book["seat"], "home", n))
        book["peeled"] = True
        _write("sit", book)
    if book["link"] and os.path.islink(book["link"][0]) and os.readlink(book["link"][0]) == book["link"][2]:
        _relink(book["link"][0], book["link"][1])
    _files_back(book["files"], odd)
    _reload()
    if not book.get("backed"):                  # 되돌린 DB 를 치운 뒤에 다시 걸으면 제자리의 작은 사본을 앉았던 DB 로 읽는다
        if book.get("turned"):
            _back(book["ops"], odd)
        book["backed"] = True
        _write("sit", book)
    if book["front"]:
        front.place(*book["front"], unit_dir=_unit_dir(), systemctl=_systemctl)
    if book["held"]:
        hold.lift()
    if os.path.isdir(_move("db")):
        if used:
            _aside(_move("db"), _was("seat", book["seat"], "db"))
        else:
            shutil.rmtree(_move("db"))
    if used and ask.get("unsaid"):
        if was["file"]:
            _put(owner.path(), json.dumps({"gen": was["gen"], "here": was["here"], "owner": was["owner"]}, ensure_ascii=False).encode(), 0o644)
        else:
            os.unlink(owner.path())
    elif not was["file"] and used:              # 주인 파일이 없던 PC. 번호를 잊으면 안 되니 남긴다
        book["notes"] = ["이 PC 는 이제 작업자로 적혀 있다"]
    _shed(book["seat"])
    if used:                                    # 받은 DB 는 두고 간다. 다음 번이 바뀐 것만 받는다
        for n in sorted(set(os.listdir(_move("in", "home"))) - set(book["dbs"])):
            _aside(_move("in", "home", n), _was("seat", book["seat"], "home", n))
        _shift(_move("sit.json"), _was("seat", book["seat"], "sit.json"))
    else:
        _close("sit")
    _sweep(_was("worker", book["gen"]), _was("seat", book["seat"]))
    return {"gen": owner.state().gen, "used": used, **(left(book["gen"]) if used else {})}


# ── 관제소를 넘기는 쪽 ──────────────────────────────────────────────────────

def quiet(_ask):
    """콘솔과 타이머를 멈추고 문과 다리를 걷는다. 켜짐은 안 푼다 — 그 뒤에 이 PC 가 다시 켜지면 관제소가 그대로 뜬다. DB 를 쥔 프로그램이 없는 것까지 본다.

    → `{"on": [켜져 있던 유닛들]}`. 새 자리에서 켤 것이다(`sit` 의 `on`)."""
    _only_default()
    if not owner.state().here:
        raise Failed("이 PC 는 관제소 PC 가 아니다")
    book = _book("quiet")
    if not book:
        got = hub_units()
        book = {"on": [n for n, u in got.items() if u["enabled"]], "live": [n for n, u in got.items() if u["active"]], "units": list(got), "at": time.time()}
        _write("quiet", book)
    import pclink
    _halt(book["units"])
    _shut_shells()
    if why := pclink.down():
        raise Failed(f"문이나 다리를 못 걷었다 — {why}")
    _nobody(_state("tracker.db"))
    return {"on": book["on"]}


def _shut_shells():
    """관제소가 연 터미널 셸의 지킴이를 멈춘다(이슈 #20898) — 새 자리의 관제소는 이 PC 의 셸을 보지도 닫지도 못한다. 콘솔이 멈춘 뒤라 새로 뜨지 않는다.
    못 멈춰도 넘기기는 간다 — 셸은 제 시한에 닫힌다."""
    try:
        import termdoor
        for name in termdoor.units():
            _systemctl(["stop", name])
    except Exception as e:          # noqa: BLE001
        print(f"seat: 터미널 셸을 못 닫았다 — {e.__class__.__name__}: {e}", file=sys.stderr)


def _wake(book):
    _ctl("enable", [n for n in book["on"] if _word("is-enabled", n) not in ("enabled", "enabled-runtime")])
    _ctl("start", [n for n in _order(book["live"]) if not n.endswith(".service") or n == "console.service"])
    _close("quiet")


def _pub():
    for argv in (None, ["ssh-keygen", "-y", "-P", "", "-f", config.PC_SSH_KEY]):
        text = _run(argv) if argv else (_bytes(config.PC_SSH_KEY + ".pub") or b"").decode("utf-8", "replace")
        words = text.split()
        if len(words) >= 2 and re.fullmatch(r"[A-Za-z0-9@.-]+", words[0]) and re.fullmatch(r"[A-Za-z0-9+/=]+", words[1]):
            return " ".join(words)
    raise Failed(f"관제소의 공개 열쇠({config.PC_SSH_KEY}.pub)를 못 읽는다")


def _key_state():
    """`("ok" | "absent" | "other", 줄, 파일의 바이트나 None, 파일의 자리)`. `other` 는 같은 열쇠가 다른 꼴로 적힌 것이다 — sshd 는 먼저 맞는 줄을 쓴다."""
    import pcs
    line = pcs._key_line(_pub()).encode("utf-8")
    path = os.path.realpath(_home(".ssh", "authorized_keys"))
    raw = _bytes(path)
    rows = [r.strip() for r in (raw or b"").splitlines()]
    blob = _pub().split()[1].encode()
    same = [r for r in rows if not r.startswith(b"#") and blob in r.split()]
    ours = [r for r in same if r.startswith(line[:line.index(blob) + len(blob)])]          # 뒤의 설명은 달라도 된다
    return ("ok" if ours and ours[0] == same[0] else "other" if same else "absent"), line, raw, path


def let_in(_ask=None):
    """관제소가 이 PC 에 닿게 한다 — `pcagent.py` 를 놓고 관제소 열쇠의 강제 명령 줄을 더한다. 아직 관제소인 PC 에서 미리 불러도 된다: 짝은 관제소 PC 를 거절한다.

    → `{"line": "ok"}`. 고치기 앞에 사본을 둔다."""
    state, line, raw, path = _key_state()
    if state == "other":
        raise Failed(f"{path} 에 관제소 열쇠가 다른 꼴로 적혀 있다 — 그 줄을 지우고 다시 한다")
    code = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pcagent.py")
    if not _book("let-in"):
        row = _file_row(_agent(), code, _move("keep", "pcagent.py"))
        if row is None and state == "ok":
            return {"line": "ok", "already": True}
        if raw is not None:
            _put(_move("keep", "authorized_keys"), raw)
        _write("let-in", {"file": row, "line": state == "absent", "had": raw is not None, "nl": bool(raw) and not raw.endswith(b"\n"),
                          "mode": stat.S_IMODE(os.stat(path).st_mode) if raw is not None else 0o600})
    book = _book("let-in")
    if book["file"]:
        _files_put([book["file"]])
    if state == "absent":
        if not book["line"]:                    # 적은 뒤에 누가 그 줄을 지웠다
            _write("let-in", {**book, "line": True})
        _put(path, (raw or b"") + (b"\n" if raw and not raw.endswith(b"\n") else b"") + line + b"\n", book["mode"])
    return {"line": "ok"}


def let_out():
    """`let_in` 이 한 것만 거꾸로. 그사이 사람이 고친 다른 줄은 남는다."""
    book = _book("let-in")
    if not book:                                # 사본만 뜨고 끊겼을 수 있다
        with contextlib.suppress(FileNotFoundError):
            os.unlink(_move("keep", "authorized_keys"))
        _sweep(_move("keep"))
        return
    state, line, raw, path = _key_state()
    if book["line"] and state == "ok":
        rows = raw.splitlines(keepends=True)
        left = b"".join(r for r in rows if r.strip() != line)
        if book["nl"] and left == (_bytes(_move("keep", "authorized_keys")) or b"") + b"\n":
            left = left[:-1]
        if left or book["had"]:
            _put(path, left, book["mode"])
        else:
            os.unlink(path)
    if book["file"]:
        _files_back([book["file"]], _move("keep", "odd"))
    with contextlib.suppress(FileNotFoundError):
        os.unlink(_move("keep", "authorized_keys"))
    _close("let-in")
    _sweep(_move("keep"))
    for d in (os.path.dirname(_agent()), os.path.dirname(path)):
        with contextlib.suppress(OSError):
            os.rmdir(d)


def give(ask):
    """관제소였던 이 PC 를 작업자로. 주인을 먼저 내려놓고 자료를 `was-console` 로 옮긴다. 끊겼으면 이어서 한다. 물러난 옛 관제소(`owner.json` 이 이미 작업자다)에서도 된다.

    `ask`: `{"gen", "front": {"bind", "port"} 나 null}`. 앞문은 콘솔이 그 주소에서 내려온 뒤인 맨 끝에 놓고, 다시 부르며 줘도 된다."""
    _only_default()
    book, o, sides = _book("yield"), owner.state(), _sides()[0]
    if o.error:
        raise Failed(o.error)
    if not book:
        gen, root = _number(ask), wdhome.root()
        if o.here and gen <= max(o.gen, _seen_gen()) or gen < o.gen:
            raise Failed(f"번호 {gen} 은 이 PC 가 아는 번호 {max(o.gen, _seen_gen())} 보다 커야 한다")
        real = _bytes(_state("site.toml"))
        own = real is not None and real.split(b"\n", 1)[0] != pcagent.CODE_SITE_HEAD.encode()
        head = (_bytes(_state("tracker.db")) or b"")[:100] if os.path.isfile(_state("tracker.db")) else b""
        if not o.here and not own and (not head or pcagent._is_slim(head)):
            out = {"already": True}
        else:
            if _key_state()[0] == "other":
                let_in()                        # 까닭을 말하며 진다
            if _bytes(_state("site.toml")) is None or not head:
                raise Failed("이 PC 에 넘길 관제소의 자료(tracker.db, site.toml)가 없다")
            on = quiet({})["on"] if o.here else []
            if not o.here:
                _nobody(_state("tracker.db"))
            keep = _was("console", gen)
            names = [n for n in sorted(os.listdir(root)) if homefiles.side_of(n, sides) in ("console", "console>copy") and not homefiles.named(homefiles.db_of(n), homefiles.STAY)]
            names.sort(key=lambda n: homefiles.db_of(n) == n)       # DB 곁의 것부터
            ops = [(_state(n), os.path.join(keep, n), "keep") for n in names] + [(_state("run", n), os.path.join(keep, "run", n), "keep") for n in _hub_runs()]
            book = {"gen": gen, "was": {"here": o.here, "gen": o.gen, "owner": o.owner, "file": os.path.lexists(owner.path())}, "owner": owner.mine()[1], "ops": ops, "on": on,
                    "at": time.time(), "left": [n for n in sorted(os.listdir(root)) if not homefiles.side_of(n, sides)]}
            _write("yield", book)
    if book:
        if ask.get("gen") != book["gen"]:
            raise Failed(f"번호 {book['gen']} 으로 내려놓다 만 것이 있다 — 그 번호로 잇거나 되돌린다(unyield)")
        let_in()
        if o.here:
            owner.write(False, book["gen"], book["owner"])
        for n in book["on"]:
            _systemctl(["disable", n])
        if not book.get("done"):
            _apply(book["ops"], _was("worker", book["gen"], "odd"))
            if os.path.lexists(_was("console", book["gen"], "tracker.db")):
                _nobody(_was("console", book["gen"], "tracker.db"))     # 주인이 바뀌기 바로 앞에 연 것이 마저 쓴다. 놓은 뒤라야 여기서 뜬 것이 마지막이다
            _follow(book)
            book["done"] = True
            _write("yield", book)
        out = {"gen": book["gen"], "was": _was("console", book["gen"]), "on": book["on"], "left": book["left"]}
    if door := ask.get("front"):
        out["front"] = front.place(door["bind"], door.get("port"), unit_dir=_unit_dir(), systemctl=_systemctl)
    return out


def _follow(book):
    """옮긴 DB 를 뒤따라 옮긴다 — 나를 것을 센 뒤에 연 프로그램이 상태 뿌리에 새로 만든 `-wal` 이고, 거기 쓴 것이 들었다. 장부에 먼저 적는다: 안 적으면 되돌릴 때 두고 간다."""
    late = [[src + t, dst + t, "keep"] for src, dst, _k in book["ops"] if src.endswith(".db") and os.path.lexists(dst) and not os.path.lexists(src)
            for t in homefiles.DB_TAILS if os.path.lexists(src + t) and not os.path.lexists(dst + t)]
    if late:
        book["ops"] = late + [o for o in book["ops"] if [o[0], o[1]] not in [x[:2] for x in late]]
        _write("yield", book)
        _apply(late, _was("worker", book["gen"], "odd"))


def unyield(ask):
    """`give` 를 거꾸로 — 자료를 제자리에 놓고 다시 관제소 PC 가 되어 콘솔과 타이머를 켠다. `quiet` 만 한 PC 면 그것만 되돌린다. 멈춤은 안 푼다.
    **새 자리가 관제소가 아닌 것을 본 뒤에 부른다**(`rise`). 그사이 이 PC 에 놓인 작업자의 것은 `was-worker` 로 간다."""
    book, off, o = _book("yield"), _book("quiet"), owner.state()
    if o.error:
        raise Failed(o.error)
    if book:
        gen = _number(ask)
        if gen <= max(book["gen"], _seen_gen()):
            raise Failed(f"번호 {gen} 은 이 PC 가 아는 번호 {max(book['gen'], _seen_gen())} 보다 커야 한다")
        front.drop(unit_dir=_unit_dir(), systemctl=_systemctl)
        if not o.here:
            _back(book["ops"], _was("worker", book["gen"]))
            if book["was"]["here"]:
                owner.write(True, gen, book["owner"])
        let_out()
    elif not off:
        if not o.here:
            raise Failed("되돌릴 장부가 없다 — 관제소를 이 PC 로 가져오려면 되옮기기(--back)로 한다")
        let_out()
        return {"already": True}
    else:
        let_out()                               # 준비 때 미리 놓은 것
    if off:
        _wake(off)
    if book:
        _close("yield")
        _sweep(_was("console", book["gen"]), _was("worker", book["gen"]))
    return {"gen": owner.state().gen, "on": (off or {}).get("live", [])}


def done(_ask):
    """새 자리가 멈춤을 푼 뒤 — 장부를 `was-console` 로 치우고 이 PC 의 멈춤을 푼다(작업자에 남은 멈춤은 여기서 띄우는 것까지 막는다). 여기부터 `unyield` 는 안 된다."""
    book = _book("yield")
    if not book:
        if owner.state().here:
            raise Failed("이 PC 는 관제소 PC 다 — 넘긴 적이 없다")
        _leave_seat(owner.state().gen)
        hold.lift()
        return {"already": True}
    if not book.get("done"):
        raise Failed("작업자가 되다 만 것이 있다 — yield 를 마저 하거나 되돌린다(unyield)")
    _leave_seat(book["gen"])
    _file_away(book)
    hold.lift()
    return {"was": _was("console", book["gen"])}


def _leave_seat(gen):
    """앉았던 장부와 받은 자리를 치운다 — `go` 에서 꺼졌다 돌아와 물러난 PC 다. 남으면 다시 못 앉는다."""
    if not owner.state().here and (_book("sit") or {}).get("done"):
        _unload()
        _aside(_move("sit.json"), _was("console", gen, "move", "sit.json"))


def _file_away(book):
    """넘긴 장부들을 치운다. `yield` 의 것이 맨 뒤라 끊겨도 다시 하면 된다."""
    to = _was("console", book["gen"], "move")
    if os.path.lexists(_move("keep")):
        _aside(_move("keep"), os.path.join(to, "keep"))
    for n in ("quiet.json", "let-in.json", "yield.json"):
        if os.path.lexists(_move(n)):
            _aside(_move(n), os.path.join(to, n))


# ── 들어가는 곳 ─────────────────────────────────────────────────────────────

VERBS = {"facts": facts, "stage": stage, "sit": sit, "start": start, "smoke": smoke, "go": go, "rise": rise, "quiet": quiet, "let-in": let_in, "yield": give,
         "unyield": unyield, "done": done}
READS = ("facts", "smoke")


def call(verb, ask):
    """동사 하나 → 답 사전. 던지지 않는다. 까닭에는 우리가 지은 글과 시스템의 짧은 말만 든다."""
    try:
        with contextlib.nullcontext() if verb in READS else _alone():
            return {"ok": True, **VERBS[verb](ask)}
    except (Failed, front.Failed, sitecfg.SiteError, units.UnitError, pcagent.Refusal) as e:
        why = getattr(e, "reason", None) or str(e)
    except OSError as e:
        why = f"{e.strerror or type(e).__name__}: {e.filename or ''}"
    except wdhome.LiveStateInTest:
        raise
    except Exception as e:  # noqa: BLE001 — 예외의 글에 받은 값이 섞일 수 있어 종류와 자리만 말한다
        tb = e.__traceback__
        while tb.tb_next:
            tb = tb.tb_next
        why = f"{type(e).__name__}({os.path.basename(tb.tb_frame.f_code.co_filename)}:{tb.tb_lineno})"
    return {"ok": False, "why": why}


def main(argv):
    if len(argv) != 1 or argv[0] not in VERBS:
        print(f"쓰는 법: python3 seat.py <{'|'.join(VERBS)}> < 부탁.json", file=sys.stderr)
        return 2
    raw = sys.stdin.buffer.read(ASK_MAX + 1)
    try:
        ask = json.loads(raw or b"{}")
        if len(raw) > ASK_MAX or not isinstance(ask, dict):
            raise ValueError
    except ValueError:
        got = {"ok": False, "why": "부탁이 JSON 사전이 아니다"}
    else:
        os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        with contextlib.redirect_stdout(sys.stderr):        # 답은 한 줄뿐이다
            got = call(argv[0], ask)
    print(json.dumps(got, ensure_ascii=False), flush=True)
    return 0 if got["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
