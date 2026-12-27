"""격리 — 이슈를 다른 PC 로 옮긴 작업자가 돌아왔을 때, 옮긴 세션이 멈춘 것을 본 뒤에만 다시 받아들인다(이슈 #20676 판 7, 설계서 9.1절).

    `run/moved-<PC>.json`  {"at", "gen", "target", "sids": [{"sid", "bg", "issue"}]}

- **이 파일이 있으면 그 PC 는 아직 못 돌아왔다.** 다리(`pclink`)가 문과 콘솔과 작업 허가 없이 이어 `clear` 를 돌리고, 파일이 없어진 뒤에 보통으로 다시 잇는다.
  허가를 못 받은 그 PC 의 배경 세션은 그동안 도구를 못 부른다.
- **적는 것은 표시(`tracker.session_moved`)보다 먼저다.** 그 사이에 죽으면 안 옮긴 세션이 멈출 뿐이고, 거꾸로면 옮긴 세션이 허가를 받는다.
- **못 읽는 파일은 「있다」다.** 없는 것만 없는 것이다.
- 시험은 운영의 `run/` 에 못 쓴다(`wdhome.own_in_test`).
- DB 를 안 연다. 고치는 것은 모두 `moved-<PC>.lock` 안에서 한다.
"""
import contextlib
import fcntl
import json
import os
import re
import tempfile
import time

import mirror
import wdhome

FRESH_SEC = 3               # 멈춘 뒤 이만큼 지나서 온 산 목록만 믿는다 — 앞의 것은 멈추기 전에 지은 것일 수 있다
WAIT_SEC = 20               # 그 목록을 기다리는 시간
_NAME = re.compile(r"moved-([a-z0-9][a-z0-9-]{0,23})\.json")
_ISSUE = re.compile(r"#([0-9]+)\b")


class Unread(OSError):
    """격리 파일을 못 읽었다. 「없다」가 아니다."""


def path(pc):
    return wdhome.path("run", f"moved-{pc}.json")


def read(pc):
    """→ 파일의 내용, 없으면 None. 못 읽거나 꼴이 틀리면 `Unread`."""
    try:
        with open(path(pc), encoding="utf-8") as f:
            got = json.load(f)
        if not all(isinstance(s, dict) and type(s["issue"]) is int and isinstance(s["sid"], str) and isinstance(s["bg"], str) for s in got["sids"]):
            raise ValueError("칸의 꼴이 틀리다")
        return got
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, KeyError) as e:
        raise Unread(f"{path(pc)} 를 못 읽었다: {e}") from e


def names():
    """격리 파일이 있는 PC 들. 폴더를 못 읽으면 `Unread`."""
    try:
        return sorted(m[1] for m in map(_NAME.fullmatch, os.listdir(wdhome.path("run"))) if m)
    except FileNotFoundError:
        return []
    except OSError as e:
        raise Unread(f"run/ 을 못 읽었다: {e}") from e


def holding(pc, target=""):
    """`pc` 로 잇는 다리가 비워야 할 격리 파일의 이름들. 이름을 바꿔 다시 등록한 같은 ssh 자리(`target`)의 것도 든다. 못 읽은 파일은 제 것일 때만 센다."""
    try:
        every = names()
    except Unread:
        return [pc]
    out = []
    for name in every:
        if name != pc:
            try:
                if not target or (read(name) or {}).get("target") != target:
                    continue
            except Unread:
                continue
        out.append(name)
    return out


@contextlib.contextmanager
def _alone(pc, what="moved"):
    lock = wdhome.own_in_test(wdhome.path("run", f"{what}-{pc}.lock"))
    os.makedirs(wdhome.path("run"), mode=0o700, exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _write(pc, row):
    """디스크까지 내린다 — 표시는 DB 에 남는데 이 파일만 전원과 함께 사라지면 옮긴 세션이 허가를 받는다."""
    folder = os.path.dirname(wdhome.own_in_test(path(pc)))
    fd, tmp = tempfile.mkstemp(prefix=f".moved-{pc}.", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(row, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path(pc))
    except BaseException:
        os.unlink(tmp)
        raise
    _settle(folder)


def _settle(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _key(s):
    return s["issue"], s["bg"], s["sid"]


def add(pc, sids, *, gen=0, target=""):
    """`sids`(`{"sid", "bg", "issue"}` 들)를 더한다. 이미 있는 것은 그대로다. 못 적으면 던진다 — 부르는 쪽은 아무것도 옮기면 안 된다. 앞의 파일이 깨져 있으면
    `Unread` 다: 덮으면 거기 있던 세션을 잃는다."""
    with _alone(pc):
        old = read(pc) or {}
        have = {_key(s): s for s in old.get("sids", ())}
        have.update({_key(s): {k: s[k] for k in ("sid", "bg", "issue")} for s in sids})
        _write(pc, {"at": old.get("at") or time.strftime("%Y-%m-%dT%H:%M:%S"), "gen": gen or old.get("gen", 0),
                    "target": target or old.get("target", ""), "sids": list(have.values())})


def remove(pc, sids):
    """`sids` 를 뺀다. 남은 것이 없으면 파일을 지운다 → 파일이 없나."""
    with _alone(pc):
        old = read(pc)
        if old is None:
            return True
        gone = {_key(s) for s in sids}
        left = [s for s in old["sids"] if _key(s) not in gone]
        if left:
            _write(pc, {**old, "sids": left})
            return False
        os.unlink(path(pc))
        _settle(wdhome.path("run"))
        return True


def still(rows, sids):
    """산 행 `rows` 가운데 멈춰야 할 세션. 번호가 같은 것과, 번호가 빈 줄의 이슈 이름(`#<번호> …`)을 단 배경 세션이다 — 떴는지 모르던 띄우기의
    세션은 번호를 모른다. 번호를 아는 줄은 이름으로 안 견준다: 그 PC 로 되돌아온 이슈의 지금 회차도 이름이 같다."""
    ids, issues = {x for s in sids for x in (s["sid"], s["bg"]) if x}, {s["issue"] for s in sids if not s["sid"] and not s["bg"]}
    out = []
    for r in rows:
        sid = r.get("sid") or ""
        bg, m = r.get("bg") or sid[:8], _ISSUE.match(r.get("name") or "")
        if bg in ids or sid and (sid in ids or sid[:8] in ids) or r.get("kind") != "interactive" and m and int(m[1]) in issues:
            out.append(bg)
    return out


def _fresh(pc, after, sleep):
    """`after`(벽시계) 뒤에 온 산 행들, `WAIT_SEC` 안에 안 오면 None."""
    until = time.monotonic() + WAIT_SEC
    while True:
        got = mirror.live(pc)
        if not got.lost and got.rows is not None and got.age is not None and time.time() - got.age >= after:
            return got.rows
        if time.monotonic() >= until:
            return None
        sleep(0.2)


def clear(pc, target, stop, *, sleep=time.sleep):
    """`pc` 의 격리를 끝까지 민다 → 못 끝낸 까닭, 다 됐으면 빈 글. `stop(bg)` 는 그 세션을 멈추고 못 했으면 까닭을 돌려준다. 몇 번을 불러도, 어디서 죽었다
    다시 불러도 같다: 파일은 새로 온 산 목록에서 모두 사라진 것을 본 뒤에만 지운다."""
    try:
        held = {name: read(name) for name in holding(pc, target)}
    except Unread as e:
        return str(e)
    held = {name: got for name, got in held.items() if got is not None}
    if not held:
        return ""
    wdhome.own_in_test(path(pc))                        # 멈추라 하기 앞에
    sids = [s for got in held.values() for s in got["sids"]]
    rows = _fresh(pc, time.time(), sleep)
    if rows is None:
        return "산 목록이 안 와 옮긴 세션이 도는지 모른다"
    whys = {}
    if on := still(rows, sids):
        whys = {bg: stop(bg) for bg in on}
        rows = _fresh(pc, time.time() + FRESH_SEC, sleep)
        if rows is None:
            return "산 목록이 안 와 옮긴 세션이 멈췄는지 모른다"
        if on := still(rows, sids):
            return f"옮긴 세션이 안 멈춘다: {', '.join(bg + (f'({whys[bg]})' if whys.get(bg) else '') for bg in on)}"
    try:
        done = [remove(name, got["sids"]) for name, got in held.items()]
    except OSError as e:
        return f"격리 파일을 못 지웠다: {e}"
    return "" if all(done) else "그사이 옮긴 세션이 더 있다"
