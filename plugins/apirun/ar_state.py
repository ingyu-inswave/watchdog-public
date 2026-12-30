"""세션 파일(이슈 #20637) — 세션 하나가 파일 하나이고, 콘솔과 CLI 와 감독(`ar_super`)이 함께 읽는다.

자리는 `ar_conf.root("sessions")`(0700)이고 상자는 이 자리를 못 본다.
- `<sid>.json` 세션 하나. 임시 이름으로 쓴 뒤 바꿔 끼우고, 읽고 고치는 일은 `.lock` 아래에서 한다(`edit`). 읽기는 잠그지 않는다.
- `<sid>.jsonl` 대화 기록(`ar_record` 만 쓴다), `<id8>.sock` 감독의 제어 소켓(글을 받을 수 있는 동안만 있다)
- `<sid>.run` 감독이 사는 동안 쥐는 잠금 — 같은 저장 폴더에 감독이 둘 서지 않는다. `<sid>.log` 감독의 로그. `<sid>.calls`(옛 모델 부름 기록)는 장부 표(`ar_ledger`)가
  대신해 더 쓰지 않는다 — 남은 파일은 `drop` 이 함께 지운다

세션 파일의 칸
- `phase`: `boot`(처음 띄우는 중 — 어느 목록에도 안 낸다) → `up`. 끝나도 `up` 이다.
- `by`: 처음 띄우는 프로세스([pid, 시작 시각]). `boot` 인데 이것이 없으면 클론하다 죽은 것이라 다음 감독이 치운다(`abandoned`).
- `pid`·`proc_start`: 감독. 곱게 끝나면 0 이다. 0 이 아닌데 그 프로세스가 없으면 밖에서 죽은 것(끊김)이다.
- `end`: 곱게 끝난 모양(`done`·`stopped`). 끊긴 세션을 이어 띄우다 만 것은 `working` 이다.
- `status`(`busy`·`idle`)·`status_at`, `asks`({OpenCode 의 요청 id: {rid, oc}} — 있으면 `waiting`), `oc`(OpenCode 의 세션 id)
- `notes`(기록에 끼운 줄), `branches`·`fetch_why`(가져온 브랜치와 못 가져온 까닭), `stuck`(못 가져온다고 기록에 말한 브랜치), `kept`(상자를 안 치운 까닭), `note`(띄울 때 알릴 것)
- `heir_of`(이어달리기로 이어받은 [옛 sid, 브랜치, 커밋], 아니면 빈 목록)
- `waking`: 이어 띄우는 중인 프로세스([pid, 시작 시각, 한 번 쓰는 글]), 아니면 빈 목록. `given`: 자리를 물려준 이어받은 세션의 sid, 다시 이어 띄우면 빈 글
- `work`: `side-run` 의 일꾼이면 {`role`: impl·review, `caller`: 부른 세션의 sid 나 `driver.for_issue`, 사람이면 빈 글}. 세션에는 없는 칸이다. 일꾼은 자리만 쥐고 세션으로는
  안 보인다: `row` 와 `sid_of` 가 모른다고 하고 대화 기록의 이름도 다르다(`record_path`). `by` 가 죽으면 감독도 끝난다. `verdict`: 일꾼이 끝난 모양
  {`ok`, `why`, `server`: 서버 탓인가}. 없는데 감독이 없으면 도중에 죽은 것이다
- `asked_back`(물음을 되돌린 마지막 사람 글의 메시지 id), `ctx_pct`(띄울 때 읽은 「컨텍스트 상한」 %, 0 이면 아직), `ctx_told`(맥락이 선을 넘었다고
  말했나. 다시 선 밑으로 내려가면 거짓). 옛 파일에는 없다
"""
import contextlib
import fcntl
import functools
import json
import os
import re
import socket
import tempfile
import time
import uuid

import ar_box
import ar_conf
import driver

_SID_RE = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_REPLY_MAX = 64 * 1024
GAVE_UP = "-"           # 띄우기를 그만둔 프로세스의 `by` 에 적는 시작 시각. 어느 프로세스의 것도 아니라 자리를 안 쥐고 `abandoned` 다
TAKEN = "그 세션의 감독이 이미 있다"      # 감독이 이렇게 말하고 물러나면 띄우는 쪽은 이미 선 것에 넣는다


# 행을 짓는 데 쓰는 칸과 꼴. 다른 판이 쓴 파일은 여기서 걸린다
_CELLS = {"phase": str, "pid": int, "proc_start": str, "end": str, "status": str, "status_at": int, "started_at": int, "asks": dict,
          "cwd": str, "name": str}


class Broken(ValueError):
    """읽혔는데 내가 쓴 꼴이 아닌 세션 파일이다."""


class NoRoom(Exception):
    """자리가 없다. 글이 곧 까닭이다."""


class Unreachable(Exception):
    """감독에 못 물었다. 글이 곧 까닭이다. `sent` 가 참이면 부탁은 떠났고 답만 못 들었다."""
    sent = False


class Unheard(Unreachable):
    sent = True


def folder():
    return ar_conf.root("sessions")


def path(sid, ext):
    if not _SID_RE.fullmatch(sid):
        raise ValueError(f"세션 id 꼴이 아니다 — {sid!r}")
    return os.path.join(folder(), sid + ext)


def record_path(s):
    """대화 기록의 자리. 일꾼의 것은 세션의 기록으로 안 세게 이름이 다르다(`recorded`)."""
    return path(s["sid"], ".work.jsonl" if s.get("work") else ".jsonl")


def sock_path(sid):
    return os.path.join(folder(), sid[:8] + ".sock")


def now_ms():
    return int(time.time() * 1000)


# ---------------------------------------------------------------- 파일

def make_folder():
    for p in (ar_conf.root(), folder()):
        os.makedirs(p, mode=0o700, exist_ok=True)


@contextlib.contextmanager
def _locked():
    make_folder()
    with open(os.path.join(folder(), ".lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)           # 닫히면 풀린다
        yield


def read(sid):
    """세션 하나(dict), 없으면 None. 바꿔 끼우며 쓰므로 반쯤 쓴 파일은 없다. 깨졌으면 `ValueError`(`Broken` 포함)를 던진다."""
    try:
        with open(path(sid, ".json"), encoding="utf-8") as f:
            s = json.load(f)
    except FileNotFoundError:
        return None
    if not isinstance(s, dict) or not isinstance(s.get("phase"), str):
        raise Broken("세션 파일의 꼴이 아니다")
    return s


def _write(s):
    fd, tmp = tempfile.mkstemp(dir=folder(), prefix=".new-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())            # 정전 뒤에 이름만 바뀐 빈 파일이 남지 않게
        os.replace(tmp, path(s["sid"], ".json"))
    except BaseException:
        os.unlink(tmp)
        raise


def create(s, cap=None):
    """새 세션을 적는다. 여덟 글자 id 가 이미 있으면 거짓. `cap` 을 주면 자리도 여기서 잡고, 없으면 `NoRoom` 이다. 이어받는 세션은 옛 세션이
    쥔 자리를 쓴다. 옛 세션이 그새 끝나 자리를 놓았으면 새 세션처럼 묻는다."""
    with _locked():
        if any(x.startswith(s["sid"][:8]) for x in sids()):
            return False
        old = read(s["heir_of"][0]) if s.get("heir_of") else None
        if cap is not None and not (old and holds(old)) and (why := full(cap)):
            raise NoRoom(why)
        if old:
            _write({**old, "given": s["sid"]})
        _write(s)
        return True


# ---------------------------------------------------------------- 자리 — 살아 있는 세션의 상한(`api.slots`). 적는 일은 잠근 채 세고 적는다

def _here(who):
    """[pid, 시작 시각, …] 의 프로세스가 살아 있나."""
    return bool(who) and proc_start(who[0]) == who[1]


def holds(s):
    return alive(s) or _here(s.get("by") if s["phase"] == "boot" else s.get("waking"))


def taken():
    """자리를 쥔 세션들의 sid — 산 것, 띄우는 중, 잇는 중. 이어받은 세션이 자리를 쥐고 있으면 물려준 옛 세션은 안 센다. 못 읽는 파일은 건너뛴다."""
    held = {}
    for sid in sids():
        try:
            s = read(sid)
            if s and holds(s):
                held[sid] = s.get("given")
        except (ValueError, OSError, KeyError, TypeError, IndexError):
            continue
    return {sid for sid, given in held.items() if given not in held}


def full(cap, spare=(), ahead=0):
    """자리가 없는 까닭, 있으면 빈 글. `spare`(sid 나 id8)는 세지 않는다. `ahead`(먼저 줄 선 것의 수)는 `spare` 가 쥔 자리로 뜰 때는 안 센다."""
    held = taken()
    n = sum(not any(x and sid.startswith(x) for x in spare) for sid in held)
    if n < len(held):
        ahead = 0
    if n + ahead < cap:
        return ""
    w = sum(map(_worker, held))
    line = (f", 세션이 시킨 일꾼 {w}개" if w else "") + (f", 먼저 줄 선 것 {ahead}개" if ahead else "")
    return f"{driver.FULL_HEAD}(살아 있는 세션 {n - w}개{line}, 동시 세션 수 {cap}개)"


def _worker(sid):
    try:
        return bool((read(sid) or {}).get("work"))
    except (ValueError, OSError):
        return False


@functools.lru_cache(maxsize=4096)
def _caller(p):
    with open(p, encoding="utf-8") as f:
        return (json.load(f).get("work") or {}).get("caller") or ""


def payer(sid):
    """그 세션이 쓴 돈이 붙을 세션의 sid. 일꾼이면 부른 세션이나 이슈(`driver.for_issue`)이고, 그 밖은 저 자신이다. 처음 적은 뒤 안 바뀌는 칸이라 한 번만 읽는다."""
    try:
        return _caller(path(sid, ".json")) or sid
    except (OSError, ValueError, AttributeError, TypeError):
        return sid


@contextlib.contextmanager
def waking(sid, cap):
    """끝난 세션을 이어 띄우는 동안 자리를 쥔다. 자리가 없으면 `NoRoom`. 다른 쪽이 그 세션을 이미 띄웠거나 띄우는 중이면 그 자리를 함께 쓴다."""
    mark = [os.getpid(), proc_start(os.getpid()), uuid.uuid4().hex]
    with edit(sid) as s:
        if sid not in taken() and (why := full(cap)):
            raise NoRoom(why)
        s.update(waking=mark, given="")
    try:
        yield
    finally:
        with contextlib.suppress(KeyError), edit(sid) as s:
            if s.get("waking") == mark:         # 뒤에 온 쪽이 갈아 적었으면 그쪽이 지운다
                s["waking"] = []


@contextlib.contextmanager
def edit(sid):
    """잠근 채 읽고 고친다. 세션이 없으면 KeyError. 안에서 던지면 안 쓴다."""
    with _locked():
        s = read(sid)
        if s is None:
            raise KeyError(sid)
        yield s
        _write(s)


def drop(sid):
    """못 띄운 세션의 흔적을 지운다."""
    with _locked():
        for p in [path(sid, e) for e in (".json", ".jsonl", ".work.jsonl", ".run", ".log", ".calls")] + [sock_path(sid)]:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(p)


def _stems(ext):
    try:
        names = os.listdir(folder())
    except FileNotFoundError:
        return []
    return sorted(n[:-len(ext)] for n in names if n.endswith(ext) and _SID_RE.fullmatch(n[:-len(ext)]))


def sids():
    return _stems(".json")


def recorded():
    return _stems(".jsonl")


def sid_of(x):
    """sid·id8·sock → 내 세션의 sid, 아니면 빈 글. 처음 띄우는 중인 것은 아직 내 것이 아니고, 일꾼은 세션이 아니다."""
    x = str(x or "")
    if x.endswith(".sock") and os.path.dirname(x) == folder():
        x = os.path.basename(x)[:-len(".sock")]
    if re.fullmatch(r"[0-9a-f]{8}", x):
        x = next((s for s in sids() if s.startswith(x)), "")
    if not _SID_RE.fullmatch(x):
        return ""
    s = read(x)
    return x if s and s["phase"] == "up" and not s.get("work") else ""


# ---------------------------------------------------------------- 살아 있나와 행

def proc_start(pid):
    """산 프로세스의 시작 시각 글(`/proc/<pid>/stat` 22번째 칸). 없거나 좀비면 빈 글."""
    try:
        with open(f"/proc/{int(pid)}/stat", encoding="ascii", errors="replace") as f:
            st = f.read()
    except (FileNotFoundError, ProcessLookupError):
        return ""
    cells = st[st.rindex(")") + 2:].split()
    return "" if cells[0] in "ZX" else cells[19]


def alive(s):
    return s["pid"] > 0 and proc_start(s["pid"]) == s["proc_start"]


def abandoned(s):
    """띄우던 프로세스가 죽어 만들다 만 세션인가."""
    pid, start = s.get("by") or (0, "")
    return s["phase"] == "boot" and not alive(s) and pid > 0 and proc_start(pid) != start


@contextlib.contextmanager
def life(sid, wait=0.0):
    """그 세션의 감독 자리. 쥐었으면 참, `wait` 초 안에 못 쥐면 거짓을 준다. 쥔 감독이 글을 받고 있으면(소켓이 있다) 더 기다리지 않는다."""
    make_folder()
    with open(path(sid, ".run"), "a") as f:
        end = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end or os.path.exists(sock_path(sid)):
                    yield False
                    return
                time.sleep(0.05)
        yield True


def _drop_sock(sid):
    """밖에서 죽은 감독이 남긴 소켓을 치운다. 그사이 이어 띄웠으면 두고 온다."""
    with _locked(), contextlib.suppress(FileNotFoundError):
        s = read(sid)
        if s is None or not alive(s):
            os.unlink(sock_path(sid))


def _heir_cells(s):
    old, _branch, head = s.get("heir_of") or ("", "", "")       # 옛 판이 쓴 파일에는 칸이 없다
    return old[:8], head


def row(sid, ended):
    """세션 하나의 `driver` 행. 없거나 처음 띄우는 중이거나, 일꾼이거나, 산 것만 묻는데 끝났으면 None. 깨졌으면 `ValueError`."""
    s = read(sid)
    if s is None or s["phase"] != "up" or s.get("work"):
        return None
    if bad := [k for k, t in _CELLS.items() if not isinstance(s.get(k), t)]:
        raise Broken(f"칸이 없거나 꼴이 다르다 — {', '.join(bad)}")
    up, sock = alive(s), sock_path(sid)
    there = os.path.exists(sock)
    if not up and there:
        _drop_sock(sid)
    if not (up or ended):
        return None
    wait = up and bool(s["asks"])
    return {"sid": sid, "bg": sid[:8], "pid": s["pid"] if up else 0, "proc_start": s["proc_start"] if up else "",
            "status": ("waiting" if wait else s["status"]) if up else "", "status_at": s["status_at"], "started_at": s["started_at"],
            "waiting_for": "permission prompt" if wait else "", "sock": sock if up and there else "", "cwd": s["cwd"], "kind": "bg",
            "spare": False, "name": s["name"], "resumable": not s.get("once") and ar_box.exists(sid),
            **dict(zip(("heir_of", "heir_head"), _heir_cells(s))),
            "state": ("blocked" if wait else "working") if up else s["end"] if s["pid"] == 0 else "working"}


# ---------------------------------------------------------------- 제어 소켓 — 한 줄 JSON 을 보내고 한 줄 JSON 을 받는다

@contextlib.contextmanager
def _near(p):
    """유닉스 소켓 경로는 107바이트가 끝이다. 폴더를 연 손잡이를 거쳐 짧게 부른다."""
    d = os.open(os.path.dirname(p), os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        yield f"/proc/self/fd/{d}/{os.path.basename(p)}"
    finally:
        os.close(d)


def listen(p):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        with _near(p) as at:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(at)
            s.bind(at)
            os.chmod(at, 0o600)
        s.listen(64)
    except BaseException:
        s.close()
        raise
    return s


def dial(p, timeout=5):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        with _near(p) as at:
            s.connect(at)
    except BaseException:
        s.close()
        raise
    return s


def ask(sid, op, timeout, **cells):
    """감독에 시킨다 → 답(dict, `ok` 와 `out`). `until` 을 함께 보내 감독이 그 뒤에는 하지 않는다(단조 시계는 이 머신에 하나다)."""
    until, lost = time.monotonic() + timeout, Unreachable
    try:
        with dial(sock_path(sid), timeout) as s:
            lost = Unheard
            s.sendall(json.dumps({"op": op, "until": until, **cells}, ensure_ascii=False).encode() + b"\n")
            raw = b""
            while not raw.endswith(b"\n"):
                s.settimeout(max(0.01, until + 0.5 - time.monotonic()))
                got = s.recv(65536)
                if not got or len(raw) > _REPLY_MAX:
                    raise lost("감독이 답하다 끊었다")
                raw += got
        return json.loads(raw)
    except TimeoutError:
        raise lost(f"감독이 {timeout:g}초 안에 답하지 않았다") from None
    except (OSError, ValueError) as e:
        raise lost(f"감독에 닿지 못했다({type(e).__name__})") from None
