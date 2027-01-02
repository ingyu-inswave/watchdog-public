"""DB 문(이슈 #20676 판 2, 설계서 4절) — 관제소가 다른 PC 에 있을 때 `tracker.connect` 가 파일 대신 여는 것.

`tracker.connect` 를 부르는 수백 곳은 그대로 두고, 그 함수가 `side(path)` 한 번으로 파일이냐 문이냐를 정한다. 문은 관제소 PC 의
DB 파일 곁에서 도는 프로세스 하나(`serve`)이고, 유닉스 소켓으로 SQL 문장을 받아 그 자리의 SQLite 로 돌린다. 여는 쪽(`Conn`)은
`sqlite3.Connection` 과 같은 꼴이다.

**끊김.** 파일을 바로 열 때는 없는 실패다. 규칙은 하나다 — 되풀이해도 안전한 것만 스스로 다시 한다.

- 트랜잭션 밖의 읽기, 트랜잭션을 여는 첫 문장: 다시 잇고 되풀이한다. 답을 잃은 첫 문장은 문이 되돌렸다.
- 커밋: 번호를 붙여 보내고 문이 같은 트랜잭션 안에서 `door_commit` 에 적는다. 답을 잃으면 다시 이어 그 번호가 있는지 묻는다.
- 트랜잭션 가운데: 「database is locked」로 시작하는 `OperationalError` 를 내고, `rollback()` 이나 `close()` 전까지 모든 문장을 같은
  오류로 거절한다. 앞 문장을 잃은 채 뒤 문장만 커밋되면 안 된다.
- 그 밖(트랜잭션 밖의 DDL, 스크립트, 자동 커밋 쓰기): 됐는지 모른다고 같은 꼴의 오류로 말한다. 이을 수 있으면 다음 문장은 된다.

**말.** 4바이트 길이와 UTF-8 JSON 한 덩어리가 오간다(`_Pipe`). 문장이 오래 돌면 문이 `{"w": 1}` 을 보내고, 여는 쪽은 `QUIET_SEC` 동안
아무것도 안 오면 끊긴 것으로 본다. SQL 의 값은 어디에도 적지 않는다 — 기록에는 프로그램 이름과 동사와 표 이름만 남는다.

`~/.watchdog/run/` 의 자리: `door.sock` 은 문이 듣고, `db.sock` 은 여는 쪽이 붙는다. 둘을 잇는 것은 다리(`pclink`)다."""
import atexit
import base64
import contextlib
import collections
import collections.abc
import fcntl
import functools
import hashlib
import json
import os
import re
import select
import socket
import sqlite3
import struct
import sys
import threading
import time
import urllib.parse

import owner
import sitecfg
import wdhome

PROTO = 1

# 여는 쪽
DIAL_SEC = 60               # 처음 붙을 때와 다시 붙을 때 두드리는 시간
DIAL_MIN_SEC, DIAL_MAX_SEC = 0.05, 1.0
QUIET_SEC = 20              # 이만큼 아무것도 안 오면 끊긴 것이다. 한 덩어리를 보내는 데도 이만큼 기다린다

# 문
WORKING_SEC = 5             # 문장이 이만큼 돌면 「아직 한다」를 보내고, 그 뒤로도 이 간격이다
TX_CAP_SEC = 30             # 트랜잭션을 연 지 이만큼 지나고 다음 말이 없으면 되돌린다
TX_GRACE_SEC = 1.0          # 이만큼은 늘 다음 말을 기다린다 — 30초 넘게 걸린 문장 하나가 커밋할 틈도 없이 되돌아가지 않게
TX_SLOW_SEC = 1.0           # 이보다 오래 쥔 트랜잭션을 적는다
DID_WAIT_SEC = 60           # 앞 연결이 끝나기를 기다리는 시간
TICK_SEC = 1.0              # 지켜보는 스레드의 간격
SCAN_SEC = 5                # 문을 안 지나고 DB 를 연 프로그램을 훑는 간격
AGAIN_SEC, AGAIN = 0.1, 4   # 훑기에 새로 걸린 것을 다시 보는 간격과 횟수
GONE_SEC = 5                # 제 `run/` 이 아직 있나 보는 간격
UNIT_MARK = "WATCHDOG_DOOR_UNIT"      # `pclink._start` 가 띄운 유닛이라는 환경변수
EXIT_GONE = 4               # `run/` 이 사라져 끝냈다 — 유닛이 되살리지 않는다(`pclink._start`)
SWEEP_SEC = 3600            # `door_commit` 의 하루 지난 행을 지우는 간격

LOG_MAX = 5 * 1024 * 1024   # 기록 파일이 이보다 커지면 반으로 줄인다
LIMIT_STEPS = 10000         # `limit` 이 시각을 보는 간격(SQLite 가상 기계 걸음)
MAX_FRAME = 1 << 30
_CHUNK = 1 << 18

ON_MARK = "door-on"         # `run/` 아래. loopback 의 문이 떠 있다는 표지 — `pclink` 가 띄운 뒤에 두고 걷기 앞에 지운다
TEST_ENV = "WATCHDOG_DB_DOOR"       # 시험 안에서만 듣는다 — 이 소켓의 문으로 모든 DB 를 연다

_beside = ""        # 이 프로세스가 파일 곁의 프로그램이면 그 이름
_serving = False    # 이 프로세스가 문이다
_seam = None        # 시험이 문의 커밋 앞뒤에 끼우는 함수(자리 이름) — 운영 코드에는 이것을 켜는 길이 없다


class NotOwner(sqlite3.OperationalError):
    """파일 곁에서 돌아야 하는 프로그램이 관제소 PC 가 아닌 곳에서 DB 를 열려 했다."""


class _Broken(Exception):
    """문과 끊겼다. `sent` 가 거짓이면 말이 다 나가지 않았다 — 문이 그 말을 했을 수 없다."""

    def __init__(self, why, sent=True):
        super().__init__(str(why) or type(why).__name__)
        self.sent = sent


# ── 파일이냐 문이냐 ───────────────────────────────────────────────────────

def _default_db():
    return wdhome.path("tracker.db")


def _is_default(p):
    d = _default_db()
    return p == d or os.path.realpath(p) == os.path.realpath(d)


def _test_sock():
    s = os.environ.get(TEST_ENV)
    return s if s and wdhome.in_pytest() else ""


def _loopback():
    """설정이 켜졌고 문이 떠 있나. 설정은 프로세스마다 한 번 읽히니 표지를 접속마다 본다 — 배포가 도중에 끄면 켜진 채 시작한 머지
    워커도 다음 접속부터 파일로 간다. 켜는 쪽도 유닛이 뜨기 앞에는 파일이다. 파일과 문은 같은 DB 라 섞여도 된다."""
    return sitecfg.get("pc.loopback") is True and os.path.exists(_run_path(ON_MARK))


def side(path=None):
    """이 DB 를 파일로 여나 문으로 여나 — `"file"` 이나 `"door"`. 기본 자리가 아닌 DB 는 늘 파일이다.

    곁의 프로그램(`beside`)이 관제소 PC 가 아닌 곳에서 부르면 `NotOwner` 다. 그 자리의 파일은 원본이 아니다."""
    p = os.fspath(path) if path else _default_db()
    if _serving or p == ":memory:":
        return "file"
    if _test_sock():
        return "door"
    if not _is_default(p):
        return "file"
    o = owner.state()
    if _beside:
        if not o.here:
            raise NotOwner(f"{_beside}: {owner.why_not(o)} — 관제소 PC 의 DB 를 여기서 열 수 없다")
        return "file"
    return "door" if not o.here or _loopback() else "file"


def beside(name):
    """이 프로세스는 DB 파일 곁에서 도는 프로그램이라고 말한다. 진입점이 DB 를 열기 앞에서 한 번 부른다.

    환경변수로 하지 않는 까닭: 콘솔이 띄운 세션과 워커가 물려받아 문을 안 지나게 된다. 문의 훑기(`_scan`)가 알아보게
    `run/beside/<pid>` 에도 남긴다."""
    global _beside
    _beside = name
    if wdhome.in_pytest() and wdhome.is_default():
        return
    try:
        d = _run_path("beside")
        os.makedirs(d, mode=0o700, exist_ok=True)
        for pid in os.listdir(d):
            if not os.path.exists(f"/proc/{pid}"):
                _unlink(os.path.join(d, pid))
        mine = os.path.join(d, str(os.getpid()))
        # 끝날 때 지우지 않는다 — 표지가 연결보다 먼저 사라져, 그 틈의 훑기가 곁의 프로그램을 「문을 안 지났다」로 적었다. 죽은 것은 위에서 걷는다
        with open(mine, "w", encoding="utf-8") as f:
            f.write(f"{_born(os.getpid())} {name}")
    except Exception:  # noqa: BLE001 — 표지를 못 남겨도 프로그램은 돈다
        pass


def _unlink(p):
    try:
        os.unlink(p)
    except OSError:
        pass


# ── 기록 ──────────────────────────────────────────────────────────────────

def _run_path(*parts):
    return wdhome.path("run", *parts)


def _prog():
    """이 프로그램의 이름 — 인자는 안 적는다(값이 섞인다)."""
    return os.path.basename(sys.argv[0] if getattr(sys, "argv", None) else "") or "python"


def _halve(fd):
    """뒤쪽 반만 남긴다. 같은 파일을 줄여야 덧붙이던 다른 프로세스가 지워진 파일에 쓰지 않는다."""
    size = os.fstat(fd).st_size
    tail = os.pread(fd, size // 2, size - size // 2)
    os.ftruncate(fd, 0)
    os.write(fd, tail[tail.find(b"\n") + 1:])


def note(name, row):
    """`run/<name>.jsonl` 에 한 줄 덧붙인다. **무엇이 잘못돼도 던지지 않는다.** SQL 의 값은 넘기지 마라."""
    try:
        if wdhome.in_pytest() and wdhome.is_default():
            return
        os.makedirs(_run_path(), mode=0o700, exist_ok=True)
        line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), **row}, ensure_ascii=False) + "\n"
        fd = os.open(_run_path(name + ".jsonl"), os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_CLOEXEC, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = True
            except OSError:
                held = False            # 남이 줄이는 중이어도 기다리지 않는다
            os.write(fd, line.encode("utf-8", "replace"))
            if held and os.fstat(fd).st_size > LOG_MAX:
                _halve(fd)
        finally:
            os.close(fd)
    except Exception:  # noqa: BLE001
        pass


_STAT0 = {"conns": 0, "stmts": 0, "wait": 0.0, "longest": 0.0, "reconnects": 0, "lost": 0}
_stats = dict(_STAT0)
_stats_lock = threading.Lock()
_exit_armed = False


def stats():
    """이 프로세스가 문을 기다린 것: 연결 수, 문장 수, 기다린 초, 가장 긴 것, 다시 이은 수, 잃은 트랜잭션 수. 앞뒤를 빼서 쓴다."""
    with _stats_lock:
        return dict(_stats)


def _count(sec=None, **more):
    with _stats_lock:
        if sec is not None:
            _stats["stmts"] += 1
            _stats["wait"] += sec
            _stats["longest"] = max(_stats["longest"], sec)
        for k, n in more.items():
            _stats[k] += n


def _write_stats():
    s = stats()
    if s["conns"]:
        note("door-wait", {"prog": _prog(), "pid": os.getpid(), **s, "wait": round(s["wait"], 4),
                           "longest": round(s["longest"], 4)})


def _after_fork():
    global _stats, _stats_lock
    _stats, _stats_lock = dict(_STAT0), threading.Lock()


def _arm_exit():
    """처음 문을 열 때 한 번 — 한 PC 구성에서는 아무것도 안 건다."""
    global _exit_armed
    if not _exit_armed:
        _exit_armed = True
        os.register_at_fork(after_in_child=_after_fork)
        atexit.register(_write_stats)


# ── 문을 안 지나고 연 프로그램 ────────────────────────────────────────────

_bypass_told = set()        # 이미 적은 자리 — 프로그램 하나가 같은 자리를 되풀이해 적지 않는다
# 파일을 바로 읽기로 한 자리(작은 사본의 독자, `slimdb`). 작업자 PC 에서는 이 자리에 원본이 아니라 사본이 있다.
SLIM_READERS = {"config.py:_registry_ro", "statusline_merge.py:main"}


def _db_of(arg):
    """`sqlite3.connect` 의 첫 인자 → 파일 경로."""
    p = os.fsdecode(arg)
    if p.startswith("file:"):
        p = urllib.parse.unquote(p[5:].split("?", 1)[0])
        if p.startswith("//"):
            p = "/" + p[2:].partition("/")[2]
    return p


def _on_connect(event, args):
    if event != "sqlite3.connect" or _beside or _serving:
        return
    try:
        if not _loopback():
            return
        p = _db_of(args[0])
        if not p or p == ":memory:" or not _is_default(p):
            return
        f = sys._getframe(1)
        while f is not None and f.f_code.co_filename.endswith(("sqlite3/__init__.py", "dbdoor.py")):
            f = f.f_back
        where = f"{os.path.basename(f.f_code.co_filename)}:{f.f_code.co_name}" if f else ""
        if where in SLIM_READERS or where in _bypass_told:
            return
        _bypass_told.add(where)
        note("door-bypass", {"prog": _prog(), "pid": os.getpid(), "how": "python", "where": where})
    except Exception:  # noqa: BLE001 — 감사 훅이 던지면 남의 연결이 실패한다
        pass


def _arm_bypass():
    """loopback 이면 이 프로세스가 운영 DB 를 바로 여는 것을 적는다. 감사 훅은 뗄 수 없어 켜진 곳에서만 건다."""
    try:
        if not wdhome.in_pytest() and _loopback():
            sys.addaudithook(_on_connect)
    except Exception:  # noqa: BLE001 — 사이트 설정이 깨졌으면 `config` 가 제 말로 진다
        pass


# ── 말 ────────────────────────────────────────────────────────────────────

class _Odd:
    """SQLite 에 못 넣는 값의 자리. 문이 같은 이름의 형으로 되살려 sqlite3 이 제 말로 거절하게 한다."""


def _unpack_hook(d):
    if len(d) == 1:
        if "$b" in d:
            return base64.b64decode(d["$b"])
        if "$u" in d:
            return type(str(d["$u"]), (_Odd,), {})()
    return d


def _json_default(v):
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {"$b": base64.b64encode(v).decode("ascii")}
    raise TypeError(f"말에 못 싣는 값: {type(v).__name__}")


def _pack(o):
    d = json.dumps(o, ensure_ascii=False, separators=(",", ":"), default=_json_default).encode("utf-8", "surrogatepass")
    if len(d) > MAX_FRAME:
        raise sqlite3.DataError(f"문을 지나기에 너무 크다({len(d)}바이트)")
    return struct.pack("!I", len(d)) + d


_WORKING = _pack({"w": 1})


class _Pipe:
    """소켓 하나와 읽다 남은 바이트."""

    def __init__(self, sock):
        self.sock, self.buf = sock, bytearray()

    def send(self, data):
        """`data` 를 다 보낸다. `sendall` 의 시한은 전체에 걸려 큰 답이 느린 길에서 끊긴다 — 조각마다 잰다."""
        view = memoryview(data)
        while view:
            view = view[self.sock.send(view[:_CHUNK]):]

    def _read(self, n):
        while len(self.buf) < n:
            c = self.sock.recv(min(1 << 20, max(1 << 16, n - len(self.buf))))
            if not c:
                raise _Broken("상대가 닫았다")
            self.buf += c
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def recv(self):
        try:
            n, = struct.unpack("!I", self._read(4))
            if n > MAX_FRAME:
                raise _Broken("말의 길이가 이상하다")
            got = json.loads(self._read(n).decode("utf-8", "surrogatepass"), object_hook=_unpack_hook)
        except TimeoutError:
            raise _Broken(f"{self.sock.gettimeout():g}초 동안 답이 없다") from None
        except (OSError, ValueError) as e:
            raise _Broken(e) from None
        if not isinstance(got, dict):
            raise _Broken("말의 꼴이 다르다")
        return got


def _param(v):
    """값 하나를 말에 싣는 꼴로. sqlite3 이 하는 차례(그대로 받는 형 → 어댑터 → 버퍼)를 따른다."""
    t = type(v)
    if t is str or v is None or t is float or t is bool:
        return v
    if t is not int and t is not bytes and t is not bytearray:
        v = sqlite3.adapt(v, sqlite3.PrepareProtocol, v)
        if v is None or isinstance(v, (str, float)):
            return v
    if isinstance(v, int):
        # 64비트를 넘는 정수는 문의 sqlite3 이 거절한다. 자릿수 한도(파이썬의 4300자리) 때문에 값은 줄여 보낸다.
        return v if -(1 << 63) <= v < (1 << 63) else 1 << 64
    try:
        return bytes(memoryview(v))
    except TypeError:
        return {"$u": type(v).__name__}


def _params(p):
    """문장 하나의 값 묶음. 이름으로 주는 것은 `{"d": [[이름, 값], …]}`, 묶음이 아닌 것은 None(문이 거절한다)."""
    if type(p) is tuple or type(p) is list:
        return [_param(v) for v in p]
    if isinstance(p, collections.abc.Mapping):
        return {"d": [[k, _param(v)] for k, v in p.items() if isinstance(k, str)]}
    if hasattr(p, "__getitem__") and hasattr(p, "__len__"):
        return [_param(v) for v in p]
    return None


def _bound(p):
    return _Odd() if p is None else dict(p["d"]) if isinstance(p, dict) else p


_OTHER_ERRORS = {c.__name__: c for c in (TypeError, ValueError, OverflowError, MemoryError, RecursionError,
                                         UnicodeEncodeError, UnicodeDecodeError)}


def _pack_error(e):
    names = [c.__name__ for c in type(e).__mro__]
    name = next((n for n in names if n in _OTHER_ERRORS or isinstance(getattr(sqlite3, n, None), type)), "DatabaseError")
    a = {"e": name, "m": str(e) if name != "DatabaseError" or isinstance(e, sqlite3.Error) else f"{names[0]}: {e}"}
    if isinstance(e, UnicodeError) and len(e.args) == 5:
        a["a"] = list(e.args)
    if getattr(e, "sqlite_errorname", None):
        a["c"], a["en"] = e.sqlite_errorcode, e.sqlite_errorname
    return a


def _unpack_error(a):
    cls = _OTHER_ERRORS.get(a["e"]) or getattr(sqlite3, a["e"], sqlite3.DatabaseError)
    e = cls(*a["a"]) if a.get("a") else sqlite3.DatabaseError(a["m"]) if cls in (UnicodeEncodeError, UnicodeDecodeError) \
        else cls(a["m"])
    if a.get("en"):
        e.sqlite_errorcode, e.sqlite_errorname = a["c"], a["en"]
    return e


def _locked(why):
    """문의 사정으로 못 한 것. 부르는 쪽이 이미 다루는 「DB 가 잠겼다」와 같은 꼴이다."""
    e = sqlite3.OperationalError(f"database is locked: {why}")
    e.sqlite_errorcode, e.sqlite_errorname = sqlite3.SQLITE_BUSY, "SQLITE_BUSY"
    return e


# ── 문장의 갈래 ───────────────────────────────────────────────────────────

# verb: 첫 낱말 · kind: read·begin·dml·end·undo·pragma·other · name: PRAGMA 이름 · keep: 다시 이을 때 되풀이할 설정인가 ·
# pin: 이 연결에만 있는 것을 만드나(TEMP 표, ATTACH) · own: 이 연결이 앞에서 한 일을 묻나 · alters: 바뀐 행 수에 안 잡히는 바꿈인가
_Sort = collections.namedtuple("_Sort", "verb kind name keep pin own alters")
_HEAD = re.compile(r"(?:\s|--[^\n]*+|/\*.*?\*/)*+([A-Za-z]+)", re.S)
_WRITES = re.compile(r"\b(?:INSERT\s+(?:OR|INTO)|REPLACE\s+INTO|UPDATE\s+[\w\"\[`]|DELETE\s+FROM)", re.I)
_PRAGMA = re.compile(r"PRAGMA\s+(?:\w+\s*\.\s*)?(\w+)\s*([=(]?)", re.I)
_PIN = re.compile(r"\bCREATE\s+TEMP(?:ORARY)?\b|\bATTACH\b|\btemp\s*\.", re.I)
_OWN = re.compile(r"\b(?:last_insert_rowid|changes|total_changes)\s*\(", re.I)
_READS = {"SELECT", "VALUES", "EXPLAIN"}
_DML = {"INSERT", "UPDATE", "DELETE", "REPLACE"}
# 파일에 남거나 한 번 하고 마는 PRAGMA — 되풀이하면 그사이 남이 바꾼 값을 덮는다.
_PRAGMA_FILE = {"user_version", "application_id", "schema_version", "journal_mode", "encoding", "page_size", "auto_vacuum",
                "wal_checkpoint", "incremental_vacuum", "optimize", "shrink_memory"}
_PRAGMA_PAREN = {"busy_timeout", "query_only", "foreign_keys", "synchronous", "cache_size", "temp_store", "wal_autocheckpoint",
                 "recursive_triggers", "case_sensitive_like"}


@functools.lru_cache(maxsize=512)
def _sort(sql):
    m = _HEAD.match(sql)
    verb = m.group(1).upper() if m else ""
    name, keep, alters = "", False, verb in ("CREATE", "DROP", "ALTER", "REINDEX", "ANALYZE")
    if verb in _READS:
        kind = "read"
    elif verb == "WITH":
        kind = "other" if _WRITES.search(sql) else "read"
    elif verb in ("BEGIN", "SAVEPOINT"):
        kind = "begin"
    elif verb in _DML:
        kind = "dml"
    elif verb in ("COMMIT", "END"):
        kind = "end"
    elif verb == "ROLLBACK":
        kind = "other" if re.search(r"\bTO\b", sql, re.I) else "undo"
    elif verb == "PRAGMA":
        kind = "pragma"
        p = _PRAGMA.match(sql, m.start(1))
        if p:
            name = p.group(1).lower()
            keep = name not in _PRAGMA_FILE and (p.group(2) == "=" or (p.group(2) == "(" and name in _PRAGMA_PAREN))
            alters = p.group(2) == "=" and name in _PRAGMA_FILE
    else:
        kind = "other"
    return _Sort(verb, kind, name, keep, bool(_PIN.search(sql)) and verb not in _READS, bool(_OWN.search(sql)), alters)


_TABLE = re.compile(r"\b(?:INTO|UPDATE|FROM|TABLE|INDEX|VIEW|TRIGGER)\s+(?:OR\s+\w+\s+)?(?:IF\s+(?:NOT\s+)?EXISTS\s+)?[\"`\[]?(\w+)", re.I)


def _short(sql):
    """기록에 남길 문장 이름 — 동사와 표 이름만. SQL 글에는 값이 박혀 있을 수 있다."""
    m = _TABLE.search(sql[:2000])
    return f"{_sort(sql).verb} {m.group(1) if m else ''}".strip()


# ── 행 ────────────────────────────────────────────────────────────────────

_shapes = {}
_shapes_lock = threading.Lock()
_shape_db = None


def _shape(cols):
    """칸 이름이 `cols` 인 진짜 sqlite3 커서. `sqlite3.Row` 는 커서에서 이름만 가져가니 값은 우리가 얹는다."""
    cur = _shapes.get(cols)
    if cur is None:
        global _shape_db
        with _shapes_lock:
            if _shape_db is None:
                _shape_db = sqlite3.connect(":memory:", check_same_thread=False)
            if len(_shapes) >= 512:
                _shapes.clear()
            names = ", ".join('NULL AS "' + c.replace('"', '""') + '"' for c in cols)
            cur = _shapes[cols] = _shape_db.execute(f"SELECT {names} WHERE 0")
    return cur


class Cursor:
    """`sqlite3.Cursor` 꼴. 결과는 실행할 때 다 받아 들고 있다."""
    __slots__ = ("connection", "arraysize", "row_factory", "description", "rowcount", "lastrowid", "_cols", "_rows", "_at",
                 "_closed", "__weakref__")

    def __init__(self, conn):
        self.connection, self.arraysize, self.row_factory = conn, 1, conn.row_factory
        self.description, self.rowcount, self.lastrowid = None, -1, None
        self._cols, self._rows, self._at, self._closed = (), (), 0, False

    def _check(self):
        self.connection._check()
        if self._closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed cursor.")

    def _ready(self, what, sql):
        """새 문장을 돌리기 앞 — 앞 결과를 버린다. 값을 읽다가 던져도 앞 문장의 것이 남지 않게 먼저 한다."""
        self._check()
        _want_str(what, sql)
        self.description, self.rowcount, self._cols, self._rows, self._at = None, -1, (), (), 0

    def _run(self, op, sql, params):
        a = self.connection._statement(op, sql, params)
        cols = a.get("c")
        if cols is not None:
            self._cols, self._rows = tuple(cols), a["r"]
            self.description = tuple((n, None, None, None, None, None, None) for n in cols)
        self.rowcount = a.get("n", -1)
        if op == "x" and a.get("l") is not None:
            self.lastrowid = a["l"]
        return self

    def execute(self, sql, parameters=(), /):
        self._ready("execute() argument 1", sql)
        return self._run("x", sql, _params(parameters))

    def executemany(self, sql, seq_of_parameters, /):
        self._ready("executemany() argument 1", sql)
        return self._run("m", sql, [_params(p) for p in seq_of_parameters])

    def executescript(self, sql_script, /):
        self._check()
        _want_str("executescript() argument", sql_script)
        self.connection._script(sql_script)
        return self

    def _take(self, n):
        rows = self._rows[self._at:self._at + n]
        self._at += len(rows)
        if self._at >= len(self._rows):
            self._rows, self._at = (), 0
        f = self.row_factory
        if f is None:
            return [tuple(r) for r in rows]
        who = _shape(self._cols) if rows and isinstance(f, type) and issubclass(f, sqlite3.Row) else self
        return [f(who, tuple(r)) for r in rows]

    def fetchone(self):
        self._check()
        return self._take(1)[0] if self._rows else None

    def fetchmany(self, size=None):
        self._check()
        n = self.arraysize if size is None else size
        if n < 0:
            raise ValueError("Cannot convert negative int")
        return self._take(n or len(self._rows))

    def fetchall(self):
        self._check()
        return self._take(len(self._rows))

    def __iter__(self):
        return self

    def __next__(self):
        self._check()
        if not self._rows:
            raise StopIteration
        return self._take(1)[0]

    def close(self):
        self.connection._check()
        self._closed, self._rows = True, ()

    def setinputsizes(self, sizes, /):
        pass

    def setoutputsize(self, size, column=None, /):
        pass


def _want_str(what, sql):
    if not isinstance(sql, str):
        raise TypeError(f"{what} must be str, not {type(sql).__name__}")


# ── 여는 쪽 ───────────────────────────────────────────────────────────────

_print_cache = None         # (tracker._schema_print(), (핵심 지문, 플러그인 지문들))


def _code_print(code, out):
    """함수 몸의 지문 — 파일 자리와 줄 번호는 뺀다(배포본과 체크아웃이 같은 글이면 같아야 한다)."""
    out.append(code.co_code.hex())
    out.append(repr(code.co_names))
    for c in code.co_consts:
        if hasattr(c, "co_code"):
            _code_print(c, out)
        else:
            out.append(repr(sorted(c, key=repr) if isinstance(c, frozenset) else c))


def _prints():
    """이 코드가 까는 표 정의의 지문 → (핵심, [플러그인마다]). 표 글이 같아도 옮기는 함수가 바뀌었으면 다른 것이다."""
    global _print_cache
    import tracker
    want = tracker._schema_print()
    if _print_cache is None or _print_cache[0] != want:
        bits = [sys.version, repr(want[:-1])]       # 바이트코드는 파이썬 판마다 다르다 — 판이 다르면 다른 것으로 친다
        for f in (tracker._prepare, tracker._migrate, tracker._seed_people, tracker._migrate_notification_read):
            if hasattr(f, "__code__"):
                _code_print(f.__code__, bits)
        core = hashlib.sha256("\0".join(bits).encode("utf-8", "replace")).hexdigest()
        plugins = [hashlib.sha256(repr(x).encode("utf-8", "replace")).hexdigest() for x in want[-1]]
        _print_cache = (want, (core, plugins))
    return _print_cache[1]


_ISO = ("", "DEFERRED", "IMMEDIATE", "EXCLUSIVE")


class Conn:
    """`sqlite3.Connection` 꼴. 모르는 이름에 값을 넣으면 `AttributeError` 다(`__slots__`) — 조용히 안 듣는 설정을 만들지 않는다."""
    __slots__ = ("row_factory", "prepared", "file_key", "_path", "_ro", "_busy", "_pipe", "_sid", "_tx", "_dirty", "_lost",
                 "_iso", "_kept", "_deadline", "_pinned", "_reborn", "_epoch", "_changes", "_changes0", "_closed", "_thread",
                 "_pid", "__weakref__")

    def __init__(self, path, ro=False, busy=None, dial=None):
        self._pipe, self._closed = None, False      # `__del__` 이 보는 것 먼저
        self._thread, self._pid = threading.get_ident(), os.getpid()
        self._path, self._ro, self._busy = path, ro, busy
        self.row_factory, self.prepared, self.file_key = None, False, None
        self._sid, self._tx, self._dirty, self._lost = "", False, False, ""
        self._iso, self._kept, self._deadline, self._pinned = "", {}, None, False
        self._reborn, self._epoch, self._changes, self._changes0 = False, 0, 0, 0
        t0 = time.monotonic()
        self._dial(None if dial is None else t0 + dial)
        _count(conns=1)
        _count(time.monotonic() - t0)

    # 잇기

    def _dial(self, until=None, force=False):
        """문에 붙고 이 연결의 설정을 되풀이한다. 안 열리면 `until`(없으면 `DIAL_SEC` 뒤)까지 두드린다."""
        again = bool(self._sid)
        if again and self._pinned and not force:
            raise _locked("DB 문과 끊겼고, TEMP 표나 ATTACH 를 쓰던 연결이라 다시 이을 수 없다. 새로 열어야 한다")
        start = time.monotonic()
        until = start + DIAL_SEC if until is None else until
        if self._deadline is not None:
            until = min(until, self._deadline)
        gap = DIAL_MIN_SEC
        while True:
            try:
                self._open(until)
                break
            except _Broken as e:
                self._drop()
                now = time.monotonic()
                if now >= until:
                    raise _locked(f"DB 문이 {now - start:.0f}초 동안 안 열렸다({e})") from None
                time.sleep(min(gap, until - now))
                gap = min(gap * 2, DIAL_MAX_SEC)
            except BaseException:
                self._drop()
                raise
        if again:
            self._reborn, self._epoch = True, self._epoch + 1
            _count(reconnects=1)

    def _open(self, until):
        where = _test_sock() or _run_path("db.sock")
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.settimeout(QUIET_SEC)
            s.connect(where)
        except (FileNotFoundError, ConnectionError, TimeoutError, BlockingIOError, InterruptedError) as e:
            s.close()
            raise _Broken(e) from None
        except OSError as e:        # 길이가 넘는 자리, 권한 — 기다려도 안 풀린다
            s.close()
            raise sqlite3.OperationalError(f"DB 문에 못 붙는다({where}): {e}") from None
        self._pipe = _Pipe(s)
        core, plugins = _prints()
        sid = os.urandom(16).hex()
        # 자리를 두드리는 동안은 남은 시간만 기다린다. 이은 뒤의 침묵은 `QUIET_SEC` 이 잰다.
        s.settimeout(max(1.0, min(QUIET_SEC, until - time.monotonic())))
        a = self._round({"o": "open", "proto": PROTO, "path": self._path, "prog": _prog(), "print": core, "plugins": plugins,
                         "ro": self._ro, "sid": sid, "busy": self._busy})
        self._sid = sid
        self.prepared, self.file_key = bool(a.get("prepared")), tuple(a["key"]) if a.get("key") else None
        s.settimeout(QUIET_SEC)
        again = {}
        if self._iso != "":
            again["iso"] = self._iso
        if self._kept:
            again["pragmas"] = list(self._kept.values())
        if self._deadline is not None:
            again["deadline_ms"] = self._left_ms()
        if again:
            self._round({"o": "set", **again})

    def _drop(self):
        """소켓을 놓는다. 문은 끊긴 것을 보고 되돌린다."""
        p, self._pipe = self._pipe, None
        self._changes0, self._changes = self._changes0 + self._changes, 0
        if p is not None:
            try:
                if self._pid == os.getpid():        # fork 한 자식이 놓는다고 부모의 연결이 끊기면 안 된다
                    p.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            p.sock.close()

    def _round(self, msg):
        """한 말을 보내고 답 하나를 받는다. 끊기면 `_Broken`, 문의 오류는 그 예외로 올린다."""
        data, pipe = _pack(msg), self._pipe
        try:
            try:
                pipe.send(data)
            except OSError as e:
                raise _Broken(e, sent=False) from None
            a = pipe.recv()
            while "w" in a:
                a = pipe.recv()
        except _Broken:
            raise
        except BaseException:
            # 신호 처리기가 말 가운데서 던졌다. 이 소켓에는 앞 문장의 답이 남아 있어 더 쓰면 답이 하나씩 밀린다.
            self._drop()
            if self._tx:
                self._lost = "문장 가운데서 멈춰 트랜잭션을 잃었다"
            raise
        if "no" in a:
            raise sqlite3.OperationalError(f"DB 문이 거절했다: {a['no']}")
        if "x" in a:
            self._lose(a["x"])
        if "t" in a:
            self._tx, self._changes, self._dirty = bool(a["t"]), a["g"], bool(a["d"])
        if "e" in a:
            raise _unpack_error(a) from None
        return a

    def _lose(self, why):
        """트랜잭션을 잃었다. `rollback()` 전까지 `in_transaction` 은 참이다 — 부르는 쪽의 뒷정리가 그것을 본다."""
        self._lost, self._tx = why, True
        _count(lost=1)
        raise _locked(why) from None

    # 문장

    def _check(self):
        if self._thread != threading.get_ident():
            raise sqlite3.ProgrammingError(
                "SQLite objects created in a thread can only be used in that same thread. The object was created in thread id "
                f"{self._thread} and this is thread id {threading.get_ident()}.")
        if self._pid != os.getpid():
            raise sqlite3.ProgrammingError("fork 앞에서 연 DB 연결은 자식에서 못 쓴다 — 새로 열어라")
        self._alive()

    def _say(self, msg, safe, own=False):
        """말 하나. `safe` 는 답을 잃어도 되풀이해도 되나, `own` 은 이 연결이 앞에서 한 일을 묻는 문장인가."""
        if self._lost:
            raise _locked(self._lost)
        t0, until = time.monotonic(), None
        try:
            while True:
                if self._pipe is None:
                    self._dial(until)
                if own and self._reborn:
                    raise _locked("DB 문과 끊겨 이 연결이 앞에서 한 일(last_insert_rowid·changes)을 물을 수 없다")
                try:
                    return self._round(msg)
                except _Broken as e:
                    self._drop()
                    if self._tx:
                        self._lose(f"트랜잭션 가운데서 DB 문과 끊겨 되돌아갔다({e})")
                    if e.sent and not safe:
                        raise _locked(f"DB 문과 끊겨 이 문장이 됐는지 모른다({e})") from None
                    now = time.monotonic()
                    until = now + DIAL_SEC if until is None else until
                    if now >= until:
                        raise _locked(f"DB 문과 거듭 끊긴다({e})") from None
        finally:
            _count(time.monotonic() - t0)

    def _statement(self, op, sql, params):
        s = _sort(sql)
        msg = {"o": op, "q": sql, "p": params}
        if self._tx and s.kind in ("end", "undo") and op == "x":
            if s.kind == "undo":
                self.rollback()
                return {}
            return self._settle(msg)
        self._pinned = self._pinned or s.pin
        safe = s.kind in ("read", "begin", "pragma") or (s.kind == "dml" and self._iso is not None) or \
            (s.kind in ("end", "undo"))         # 트랜잭션 밖의 COMMIT·ROLLBACK 은 오류만 낸다
        a = self._say(msg, safe, s.own)
        if s.keep:
            self._kept.pop(s.name, None)
            self._kept[s.name] = sql
        elif s.name == "data_version" and self._epoch and a.get("r"):
            # 이 값은 연결마다 따로 센다. 다시 이은 연결의 값이 앞의 값과 우연히 같으면 그사이의 바뀜을 놓친다.
            a["r"] = [[v + (self._epoch << 32) for v in r] for r in a["r"]]
        if s.kind == "dml":
            self._reborn = False
        return a

    def _script(self, sql):
        if self._tx:                    # sqlite3 도 스크립트 앞에서 커밋한다. 따로 보내야 그 커밋을 번호로 확인한다
            self.commit()
        self._pinned = self._pinned or bool(_PIN.search(sql))
        self._say({"o": "s", "q": sql}, False)

    def _settle(self, msg):
        """커밋. 답을 잃으면 다시 이어 앞 연결이 끝난 뒤에 번호를 묻는다."""
        self._check()
        if self._lost:
            raise _locked(self._lost)
        t0 = time.monotonic()
        msg["id"] = os.urandom(16).hex()
        try:
            try:
                return self._round(msg)
            except _Broken as e:
                old, why = self._sid, str(e)
                self._drop()
                if not self._dirty:         # 바뀐 것이 없으면 잃을 것도 없다
                    self._tx = False
                    return {}
                got = self._did(old, msg["id"]) if e.sent else False
            if got:
                self._tx = self._dirty = False
                return {}
            self._lose(f"커밋 앞에서 DB 문과 끊겨 되돌아갔다({why})" if got is False else
                       f"커밋의 답을 못 받고 DB 문과 끊겼다({why}). 됐는지 모른다")
        finally:
            _count(time.monotonic() - t0)

    def _did(self, sid, cid):
        """그 커밋이 됐나 → 참·거짓, 못 물었으면 None."""
        until = time.monotonic() + DIAL_SEC
        while True:
            try:
                self._tx = False            # 새 연결의 사정이 앞 트랜잭션을 잃은 것으로 읽히지 않게
                self._dial(until, force=True)
                got = self._round({"o": "did", "sid": sid, "id": cid}).get("did")
                if self._pinned:
                    self._drop()
                return got
            except _Broken:
                self._drop()
                if time.monotonic() >= until:
                    return None
            except sqlite3.Error:
                return None

    # sqlite3.Connection 의 이름들

    def cursor(self, factory=None):
        self._check()
        return Cursor(self) if factory is None else factory(self)

    def execute(self, sql, parameters=(), /):
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql, parameters, /):
        return self.cursor().executemany(sql, parameters)

    def executescript(self, sql_script, /):
        return self.cursor().executescript(sql_script)

    def commit(self):
        self._check()
        if self._lost:
            raise _locked(self._lost)
        if self._tx:
            self._settle({"o": "commit"})

    def rollback(self):
        self._check()
        if self._lost:
            self._lost, self._tx, self._dirty = "", False, False
        elif self._tx:
            t0 = time.monotonic()
            try:
                self._round({"o": "rollback"})
            except _Broken:
                self._drop()                # 끊기면 문이 되돌린다
            finally:
                self._tx = self._dirty = False
                _count(time.monotonic() - t0)

    def close(self):
        if self._closed and self._thread == threading.get_ident():
            return
        self._check()
        if self._tx and not self._lost and self._pipe is not None:
            try:
                self.rollback()             # 다음에 여는 쪽이 아직 안 풀린 잠금을 보지 않게 답을 받고 닫는다
            except sqlite3.Error:
                pass
        if self._pipe is not None and _test_sock():
            # 시험은 닫은 뒤 DB 파일을 바로 만진다(`-wal` 이 없어졌나, 페이지를 뭉개면 아나). 그래서 문이 다 닫을 때까지 기다린다.
            # 운영에서는 안 한다 — 다른 PC 의 여는 쪽은 그 파일을 못 보니 왕복 한 번이 그냥 는다.
            try:
                self._round({"o": "bye"})
            except (_Broken, sqlite3.Error):
                pass
        self._drop()
        self._closed = True

    def __del__(self):
        try:
            if not self._closed:
                self._drop()
        except Exception:  # noqa: BLE001 — 끝나는 인터프리터에서는 무엇이든 없을 수 있다
            pass

    def __enter__(self):
        self._check()
        return self

    def __exit__(self, kind, value, tb):
        if kind is not None:
            self.rollback()
            return False
        try:
            self.commit()
        except BaseException:
            self.rollback()
            raise
        return False

    def _alive(self):
        if self._closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")

    @property
    def in_transaction(self):
        self._alive()
        return self._tx

    @property
    def total_changes(self):
        self._alive()
        return self._changes0 + self._changes

    @property
    def isolation_level(self):
        self._alive()
        return self._iso

    @isolation_level.setter
    def isolation_level(self, v):
        self._check()
        if v is not None:
            if not isinstance(v, str):
                raise TypeError("isolation_level must be str or None")
            v = v.upper()
            if v not in _ISO:
                raise ValueError("isolation_level string must be '', 'DEFERRED', 'IMMEDIATE', or 'EXCLUSIVE'")
        elif self._tx:
            self.commit()                   # sqlite3 도 자동 커밋으로 바꿀 때 커밋한다
        if v != self._iso:
            self._say({"o": "set", "iso": v}, True)
            self._iso = v

    @property
    def text_factory(self):
        return str

    @text_factory.setter
    def text_factory(self, v):
        if v is not str:
            _absent("text_factory")(self)

    def _left_ms(self):
        return max(0, int((self._deadline - time.monotonic()) * 1000))

    def limit(self, seconds):
        """지금부터 `seconds` 초가 지나면 도는 문장을 끊는다. None 이면 푼다."""
        self._check()
        self._deadline = None if seconds is None else time.monotonic() + seconds
        self._say({"o": "set", "deadline_ms": None if seconds is None else self._left_ms()}, True)

    def iterdump(self, *, filter=None):
        self._check()
        from sqlite3.dump import _iterdump
        return _iterdump(self, filter=filter) if filter is not None else _iterdump(self)



def _absent(name):
    def refuse(self, *a, **kw):
        raise sqlite3.NotSupportedError(f"문 너머의 DB 연결은 {name} 을(를) 못 한다 — 파일 곁에서 도는 프로그램만 한다")
    refuse.__name__ = name
    return refuse


# 파이썬 함수를 SQLite 안에서 부르거나 파일을 통째로 다루는 것들 — 소켓 너머로는 뜻이 없다. 진행 처리기는 `limit` 이 대신한다.
for _name in ("set_progress_handler", "set_trace_callback", "set_authorizer", "create_function", "create_aggregate",
              "create_window_function", "create_collation", "backup", "blobopen", "serialize", "deserialize", "interrupt",
              "enable_load_extension", "load_extension"):
    setattr(Conn, _name, _absent(_name))


def connect(path=None, ro=False, busy=None, dial=None):
    """문으로 `path`(없으면 기본 자리)를 연다. 파일이냐 문이냐는 `side` 가 정하고, 보통은 `tracker.connect` 가 부른다.

    `busy` 는 잠긴 DB 를, `dial` 은 문이 열리기를 처음에 기다리는 초다(없으면 문의 값, `DIAL_SEC`)."""
    _arm_exit()
    p = os.fspath(path) if path else _default_db()
    # 기본 자리면 이름 없이 부른다 — 작업자 PC 의 홈 자리가 관제소 PC 와 다를 수 있다.
    return Conn(None if not _test_sock() and _is_default(p) else os.path.abspath(p), ro, busy, dial)


def limit(conn, seconds):
    """`conn` 에서 도는 문장을 지금부터 `seconds` 초 뒤에 끊는다(`OperationalError: interrupted`). None 이면 푼다."""
    if isinstance(conn, Conn):
        conn.limit(seconds)
    elif seconds is None:
        conn.set_progress_handler(None, 0)
    else:
        deadline = time.monotonic() + seconds
        conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, LIMIT_STEPS)


# ── 문 ────────────────────────────────────────────────────────────────────

class _Session:
    """여는 쪽 연결 하나. SQLite 연결은 이 스레드에서만 쓰고, 밖에서는 `kill` 만 한다."""

    def __init__(self, door, sock):
        self.door, self.pipe = door, _Pipe(sock)
        self.sid, self.prog, self.conn = "", "", None
        self.done = threading.Event()
        self.wlock = threading.Lock()       # 답과 「아직 한다」가 섞이지 않게
        self.klock = threading.Lock()       # 닫는 중인 연결을 밖에서 세우지 않게
        self.busy = self.told = None        # 지금 문장을 시작한 때, 마지막으로 「아직 한다」를 보낸 때
        self.lost = ""                      # 다음 말에 답할 까닭(시한에 되돌렸다)
        self.tx_at = None                   # 트랜잭션을 연 때
        self.tx_from = self.tx_n = self.extra = 0
        self.tx_first, self.altered = "", False
        self.poll = select.poll()
        self.poll.register(sock, select.POLLIN)

    # 말 받기

    def _next(self):
        """다음 말. 트랜잭션을 쥔 채 시한이 지나면 되돌리고 계속 기다린다."""
        while not self.pipe.buf:
            wait = None
            if self.tx_at is not None:
                wait = max(TX_GRACE_SEC, self.tx_at + TX_CAP_SEC - time.monotonic())
            if self.poll.poll(None if wait is None else wait * 1000):
                break
            if self.tx_at is not None:
                self.conn.rollback()
                self.lost = f"트랜잭션을 {TX_CAP_SEC:g}초 넘게 쥐고 있어 DB 문이 되돌렸다"
                self._end("cap")
        return self.pipe.recv()

    def run(self):
        try:
            while True:
                msg = self._next()
                self.told = None
                self.busy = time.monotonic()
                try:
                    a = self._answer(msg)
                    data = _pack(a)
                except Exception as e:  # noqa: BLE001 — 종류를 가려 여는 쪽에 그대로 올린다
                    data = _pack({**_pack_error(e), **self._now()})
                with self.wlock:
                    self.busy = None
                    self.pipe.send(data)
        except (_Broken, OSError):
            pass
        finally:
            self._finish()

    def _finish(self):
        try:
            self._shut()
        except sqlite3.Error as e:
            print(f"[dbdoor] 연결을 닫다가: {e}", file=sys.stderr, flush=True)
        finally:
            self.door.gone(self)
            self.done.set()
            self.pipe.sock.close()

    def _shut(self):
        with self.klock:
            c, self.conn = self.conn, None
        if c is not None:
            held = c.in_transaction
            c.close()                           # 열린 트랜잭션은 여기서 되돌아간다
            if held:
                self._end("drop")

    def kill(self):
        """밖에서 끊는다. 도는 문장도 세운다."""
        try:
            self.pipe.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        with self.klock:
            if self.conn is not None:
                self.conn.interrupt()

    def still(self, now):
        """오래 도는 문장이면 「아직 한다」를 보낸다. 받을 쪽이 없으면 그 문장을 세운다."""
        since = self.busy                   # 한 번만 읽는다 — 문장이 끝나면 다른 스레드가 비운다
        if since is None or now - max(since, self.told or 0) < WORKING_SEC or not self.wlock.acquire(blocking=False):
            return
        try:
            if self.busy is not None:
                self.told = now
                if os.write(self.pipe.sock.fileno(), _WORKING) != len(_WORKING):
                    self.kill()             # 반만 나갔다 — 뒤의 답을 못 읽게 된다
        except BlockingIOError:
            pass                            # 받는 쪽이 밀렸다. 한 사람 때문에 다른 연결의 맥박을 세우지 않는다
        except (OSError, ValueError):
            self.kill()
        finally:
            self.wlock.release()

    # 트랜잭션

    def _now(self):
        c = self.conn
        if c is None:
            return {}
        return {"t": int(c.in_transaction), "g": c.total_changes - self.extra, "d": int(self._dirty())}

    def _dirty(self):
        return self.tx_at is not None and (self.altered or self.conn.total_changes != self.tx_from)

    def _end(self, how):
        """트랜잭션이 끝났다. 오래 쥐었거나 부르는 쪽이 원하지 않은 끝이면 적는다."""
        if self.tx_at is not None:
            sec = time.monotonic() - self.tx_at
            if sec > TX_SLOW_SEC or how in ("cap", "drop"):
                note("door-txn", {"prog": self.prog, "how": how, "sec": round(sec, 3), "stmts": self.tx_n, "first": self.tx_first})
        self.tx_at, self.altered = None, False

    def _track(self, before, sql, how="commit"):
        """문장 뒤에 트랜잭션이 열렸나 닫혔나를 본다."""
        c = self.conn
        if not c.in_transaction:
            self._end(how)
            return
        if self.tx_at is None:
            self.tx_at, self.tx_from, self.tx_n, self.tx_first = time.monotonic(), before, 0, _short(sql)
        elif self.tx_n == 1 and self.tx_first.startswith("BEGIN"):
            self.tx_first = _short(sql)     # BEGIN 만으로는 무엇이 쥐었는지 모른다
        self.tx_n += 1
        self.altered = self.altered or _sort(sql).alters

    # 말마다 하는 일

    def _answer(self, msg):
        op = msg.get("o")
        if op == "open":
            return self._open(msg)
        if self.conn is None:
            return {"no": "열지 않은 연결이다"}
        if self.lost:
            why, self.lost = self.lost, ""
            return {**self._now(), **({} if op == "rollback" else {"x": why})}
        do = getattr(self, f"_do_{op}", None) if isinstance(op, str) else None
        if do is None:
            return {"no": f"모르는 말이다: {op}"}
        a = do(msg) or {}
        a.update(self._now())
        return a

    def _open(self, msg):
        if msg.get("proto") != PROTO:
            return {"no": f"말의 판이 다르다(문 {PROTO}, 여는 쪽 {msg.get('proto')}) — 두 PC 의 관제소 코드를 맞춰야 한다"}
        if self.conn is not None:
            return {"no": "이미 연 연결이다"}
        import tracker
        path, ro = msg.get("path"), bool(msg.get("ro"))
        self.prog = str(msg.get("prog") or "")[:80]
        if path is not None and not self.door.any_path and not _is_default(path):
            return {"no": "기본 자리가 아닌 DB 는 이 문으로 못 연다"}
        p = _default_db() if path is None else path
        self.door.came(self, str(msg.get("sid") or ""))
        prepared = False
        if self.door.any_path:
            # 시험의 DB 다. 표를 까는 것도 여는 쪽 코드가 하게 두어야 시험이 재려는 스키마가 문의 것으로 바뀌지 않는다.
            ro_uri = f"file:{urllib.parse.quote(p)}?mode=ro"
            conn = sqlite3.connect(ro_uri, uri=True) if ro else sqlite3.connect(p)
        else:
            conn = tracker.connect_ro(p) if ro else tracker.connect(p)
            core, plugins = _prints()
            prepared = not ro and msg.get("print") == core and set(msg.get("plugins") or ()) <= set(plugins)
        self.conn = conn
        conn.row_factory = None
        if not self.door.any_path:
            conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)     # ATTACH 와 VACUUM INTO 로 이 PC 의 다른 파일에 닿지 못하게
        busy = msg.get("busy")
        conn.execute(f"PRAGMA busy_timeout={int((tracker.BUSY_TIMEOUT_SEC if busy is None else busy) * 1000)}")
        if ro:
            conn.execute("PRAGMA query_only=ON")
        key = None if ro else tracker._file_key(p)
        return {"proto": PROTO, "prepared": prepared, "key": key, **self._now()}

    def _do_x(self, msg):
        c, sql = self.conn, msg["q"]
        before, id_ = c.total_changes, msg.get("id")
        if id_:
            self._mark(id_)
            _at_seam("commit-before")
        try:
            cur = c.execute(sql, _bound(msg.get("p")))
            a = {"n": cur.rowcount, "l": cur.lastrowid}
            if cur.description is not None:
                a["c"] = [d[0] for d in cur.description]
                a["r"] = cur.fetchall()
                a["n"] = cur.rowcount           # `RETURNING` 은 다 읽어야 바뀐 행 수가 나온다
        finally:
            self._track(before, sql)
        if id_:
            _at_seam("commit-after")
        return a

    def _do_m(self, msg):
        c, sql = self.conn, msg["q"]
        before = c.total_changes
        try:
            return {"n": c.executemany(sql, [_bound(p) for p in msg["p"]]).rowcount}
        finally:
            self._track(before, sql)

    def _do_s(self, msg):
        c, sql = self.conn, msg["q"]
        before = c.total_changes
        try:
            c.executescript(sql)
        finally:
            self._track(before, sql)

    def _mark(self, id_):
        """바뀐 것이 있는 트랜잭션에 이 커밋의 번호를 함께 적는다."""
        c = self.conn
        if not self._dirty():
            return
        before = c.total_changes
        try:
            c.execute("INSERT INTO door_commit(id, at) VALUES (?, datetime('now'))", (id_,))
        except sqlite3.OperationalError as e:
            if "no such table" not in str(e):       # 표가 없으면 커밋은 하고, 답을 잃은 때에만 「모른다」가 된다
                raise
        self.extra += c.total_changes - before

    def _do_commit(self, msg):
        if msg.get("id"):
            self._mark(msg["id"])
        _at_seam("commit-before")
        self.conn.commit()
        self._end("commit")
        _at_seam("commit-after")

    def _do_rollback(self, msg):
        self.conn.rollback()
        self._end("rollback")

    def _do_bye(self, msg):
        self._shut()

    def _do_did(self, msg):
        old = self.door.find(msg.get("sid"))
        if old is not None and old is not self:
            old.kill()
            if not old.done.wait(DID_WAIT_SEC):
                return {"did": None}
        try:
            return {"did": self.conn.execute("SELECT 1 FROM door_commit WHERE id=?", (msg["id"],)).fetchone() is not None}
        except sqlite3.OperationalError as e:
            if "no such table" in str(e):
                return {"did": None}
            raise

    def _do_set(self, msg):
        c = self.conn
        if "iso" in msg:
            c.isolation_level = msg["iso"]
        for sql in msg.get("pragmas") or ():
            c.execute(sql).fetchall()
        if "deadline_ms" in msg:
            ms = msg["deadline_ms"]
            limit(c, None if ms is None else ms / 1000)


def _at_seam(where):
    if _seam is not None:
        _seam(where)


class _Door:
    """연결들의 목록과 지켜보는 스레드."""

    def __init__(self, any_path):
        self.any_path = any_path
        self.lock = threading.Lock()
        self.all, self.by_sid = set(), {}

    def start(self, sock):
        s = _Session(self, sock)
        with self.lock:
            self.all.add(s)
        threading.Thread(target=s.run, name="door", daemon=True).start()

    def came(self, s, sid):
        with self.lock:
            s.sid = sid
            self.by_sid[sid] = s

    def gone(self, s):
        with self.lock:
            self.all.discard(s)
            if self.by_sid.get(s.sid) is s:
                del self.by_sid[s.sid]

    def find(self, sid):
        with self.lock:
            return self.by_sid.get(sid)

    def watch(self):
        """맥박을 보내고, 하루 지난 커밋 번호를 지우고, 문을 안 지난 프로그램을 적는다."""
        swept = scanned = None
        seen = set()
        while True:
            time.sleep(TICK_SEC)
            now = time.monotonic()
            with self.lock:
                every = list(self.all)
            for s in every:
                s.still(now)
            if self.any_path:
                continue
            try:
                if swept is None or now - swept >= SWEEP_SEC:
                    swept = now
                    _sweep()
                if (scanned is None or now - scanned >= SCAN_SEC) and _loopback():
                    scanned = now
                    seen = _scan(seen)
            except Exception as e:  # noqa: BLE001 — 뒷일 하나가 맥박을 멈추면 산 연결이 끊긴 것으로 읽힌다
                print(f"[dbdoor] 지켜보다가: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def _sweep():
    import tracker
    conn = tracker.connect(_default_db())       # `tracker.DB_PATH` 는 환경변수로 다른 자리일 수 있다
    try:
        old = "at < datetime('now', '-1 day')"
        if conn.execute(f"SELECT 1 FROM door_commit WHERE {old} LIMIT 1").fetchone():
            conn.execute(f"DELETE FROM door_commit WHERE {old}")
            conn.commit()
    finally:
        conn.close()


def _stat(pid):
    """`/proc/<pid>/stat` 의 괄호 뒤 칸들. 끝난 프로세스면 []."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            return f.read().rpartition(")")[2].split()
    except OSError:
        return []


def _born(pid):
    """프로세스가 뜬 때 — 번호를 되쓴 다른 프로세스와 가른다."""
    st = _stat(pid)
    return st[19] if len(st) > 19 else ""


def _marked(pid):
    try:
        with open(_run_path("beside", str(pid)), encoding="utf-8") as f:
            return f.read().split(" ", 1)[0] == _born(pid)
    except OSError:
        return False


def _cmd(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return [os.fsdecode(x) for x in f.read().split(b"\0")[:-1]]
    except OSError:
        return []


def _cmd_name(argv):
    """프로그램 이름만 — `sqlite3 tracker.db "UPDATE …"` 의 SQL 이 기록에 남지 않게 인자는 버린다."""
    name = os.path.basename(argv[0]) if argv else ""
    if name.startswith("python") or name in ("bash", "sh"):
        inline = any(re.fullmatch(r"-[A-Za-z]*c", x) for x in argv[1:4])        # `-lc` 처럼 묶어 준 것도 뒤가 명령 글이다
        script = "" if inline else next((x for x in argv[1:] if not x.startswith("-")), "")
        return os.path.basename(script) or name
    return name


def _files(paths):
    out = set()
    for p in paths:
        with contextlib.suppress(OSError):
            st = os.stat(p)
            out.add((st.st_dev, st.st_ino))
    return out


def _opens(pid, want):
    """그 프로세스가 `want` 의 파일을 열고 있나."""
    import dbguard
    if not dbguard._fd_links(pid) & want:
        return False
    # 컨테이너나 가상 PC(`tests/vpc`)는 같은 이름의 제 파일을 연 것일 수 있다 — 이름이 맞으면 파일까지 견준다
    with contextlib.suppress(OSError):
        return bool(_files(f"/proc/{pid}/fd/{n}" for n in os.listdir(f"/proc/{pid}/fd")) & _files(want))
    return True


def another(name):
    """이 프로세스 말고 `beside(name)` 이라고 말한 산 프로그램이 있나."""
    with contextlib.suppress(OSError):
        for pid in os.listdir(_run_path("beside")):
            if pid == str(os.getpid()) or not _marked(pid):
                continue
            with contextlib.suppress(OSError), open(_run_path("beside", pid), encoding="utf-8") as f:
                if f.read().partition(" ")[2] == name:
                    return True
    return False


def _scan(seen):
    """운영 DB 를 바로 연 남의 프로세스를 적는다 → 지금 본 것들. 곁의 프로그램과 그 fork 는 뺀다.

    새로 걸린 것은 `AGAIN` 번 더 보고, 한 번이라도 닫혀 있으면 안 적는다. 한 번만 더 보면 되풀이해 읽는 프로그램이 우연히 두 번 다 걸린다. 문을 지나는 프로그램도 등록 표(`config._registry_ro`)는 파일로
    잠깐 읽어서, 그 순간이 걸리면 머지 워커가 「문을 안 지났다」로 적혔다. 파이썬이 잠깐 바로 연 것은 감사 훅(`_on_connect`)이 적는다."""
    real = os.path.realpath(_default_db())
    want = {real, real + "-wal"}
    now = {(pid, _born(pid)) for pid in os.listdir("/proc") if pid.isdigit() and int(pid) != os.getpid() and _opens(pid, want)}
    for _ in range(AGAIN):
        if not (fresh := now - seen):
            break
        time.sleep(AGAIN_SEC)
        now -= {(pid, born) for pid, born in fresh if _born(pid) != born or not _opens(pid, want)}
    for pid, _ in sorted(now - seen):
        if _marked(pid):
            continue
        argv, st = _cmd(pid), _stat(pid)
        parent = st[1] if len(st) > 1 else ""
        if parent and _marked(parent) and _cmd(parent) == argv:
            continue
        note("door-bypass", {"prog": _cmd_name(argv), "pid": int(pid), "how": "proc", "parent": _cmd_name(_cmd(parent))})
    return now


def leave_when_gone(name):
    """제 `run/` 이 사라지면 `EXIT_GONE` 으로 끝낸다. 문과 다리의 유닛이 부른다.

    사본 콘솔의 폴더를 지워도 그 유닛은 남는다. 소켓 자리가 없으니 아무도 못 붙는데, 다리는 거울을 계속 받고 상태를 못 적었다는 줄을 5초마다
    남긴다. 운영의 `run/` 이 사라진 때도 같다 — 끝나 있어야 다음 `pclink.ensure` 가 새로 띄운다.

    있나가 아니라 **처음의 그 폴더인가**를 본다. 뜨는 도중에 지우면 뒤의 `makedirs`(`serve`, `beside`, `note`)가 다시 만든다. 열어 쥐고 있어
    inode 가 새 폴더에 되쓰이지 않는다. 유닛으로 뜰 때(`UNIT_MARK`)는 띄운 쪽이 이미 만들었으니 없으면 지워진 것이고, 손으로 띄울 때는 만든다."""
    path = _run_path()

    def leave():
        print(f"[{name}] {path} 가 사라졌다 — 끝낸다", file=sys.stderr, flush=True)
        os._exit(EXIT_GONE)             # 다리의 ssh 는 유닛이 함께 거둔다(`KillMode=mixed`)
    if os.environ.pop(UNIT_MARK, "") != "1":
        os.makedirs(path, mode=0o700, exist_ok=True)
    try:
        held = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except FileNotFoundError:
        leave()

    def look():
        first = os.fstat(held)
        while True:
            try:
                if not os.path.samestat(first, os.stat(path)):
                    leave()
            except FileNotFoundError:
                leave()
            except OSError:             # 못 본 것은 사라진 것이 아니다
                pass
            time.sleep(GONE_SEC)
    threading.Thread(target=look, name="gone", daemon=True).start()


def _same_user(sock):
    if not hasattr(socket, "SO_PEERCRED"):
        return True                     # 소켓 파일의 0600 이 막는다
    _pid, uid, _gid = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
    return uid == os.getuid()


def serve(sock_path, *, any_path=False):
    """`sock_path` 에서 듣는다. 돌아오지 않는다. `any_path` 는 시험의 문이다 — 기본 자리가 아닌 DB 도 연다."""
    global _serving
    if any_path and not wdhome.in_pytest():
        raise RuntimeError("아무 DB 나 여는 문은 시험 안에서만 띄운다")
    _serving = True
    d = os.path.dirname(os.path.abspath(sock_path))
    os.makedirs(d, mode=0o700, exist_ok=True)
    # 문은 하나다. `did` 는 「모르는 연결은 이미 끝났다」에 기대는데, 옛 문이 아직 살아 있으면 그 말이 틀린다.
    lock = os.open(sock_path + ".lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("[dbdoor] 다른 문이 아직 듣고 있다 — 끝나기를 기다린다", file=sys.stderr, flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        os.unlink(sock_path)
    except FileNotFoundError:
        pass
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as ear:
        old = os.umask(0o177)
        try:
            ear.bind(sock_path)
        finally:
            os.umask(old)
        ear.listen(256)
        door = _Door(any_path)
        threading.Thread(target=door.watch, name="door-watch", daemon=True).start()
        print(f"[dbdoor] 듣는다 {sock_path}", flush=True)
        while True:
            try:
                s, _ = ear.accept()
            except OSError as e:            # 파일 한도 따위 — 문이 죽으면 모두가 멈춘다
                print(f"[dbdoor] 받지 못했다: {e}", file=sys.stderr, flush=True)
                time.sleep(0.1)
                continue
            s.settimeout(QUIET_SEC)
            if _same_user(s):
                door.start(s)
            else:
                s.close()


def _until_eof():
    """부모가 죽으면(표준 입력이 닫히면) 함께 끝난다 — 시험이 띄운 문이 남지 않게."""
    try:
        while os.read(0, 4096):
            pass
    except OSError:
        pass
    os._exit(0)


def main(argv):
    """`python3 dbdoor.py serve [--sock 자리]` 문을 띄운다. `--any-path --until-eof` 는 시험이 쓴다."""
    import argparse
    ap = argparse.ArgumentParser(prog="dbdoor.py")
    ap.add_argument("what", choices=["serve"])
    ap.add_argument("--sock")
    ap.add_argument("--any-path", action="store_true")
    ap.add_argument("--until-eof", action="store_true")
    a = ap.parse_args(argv)
    if a.until_eof:
        threading.Thread(target=_until_eof, daemon=True).start()
    if not a.any_path:
        owner.require("DB 문")
        leave_when_gone("dbdoor")
        beside("DB 문")
        import plugin_registry
        plugin_registry.load_headless(("schema",))
    serve(a.sock or _run_path("door.sock"), any_path=a.any_path)


if __name__ != "__main__":     # 문의 프로그램에서는 아래에서 싣는 `dbdoor` 만 건다 — 이 사본은 `beside` 를 몰라 문이 연 것까지 적는다
    _arm_bypass()

if __name__ == "__main__":
    import dbdoor           # `tracker` 가 싣는 것과 같은 모듈이어야 한다 — `__main__` 은 그 사본이라 상태가 갈린다
    sys.exit(dbdoor.main(sys.argv[1:]))
