"""거울(이슈 #20676 판 3, 설계서 5.1절) — 작업자 PC 가 올려 보낸 세션 파일을 `<상태 뿌리>/mirror/<PC>/` 에 적고 읽게 한다.

- **적는 쪽은 `Sink` 하나다**(다리 프로세스, 작업자마다 하나). 읽는 쪽은 딴 프로세스들(콘솔, 배치, 점검, 머지 워커)이라 작은 파일은
  바꿔 끼우고, 기록은 inode 를 안 바꾸고 제자리에 덧붙인다.
- **「모른다」는 `live.json` 의 나이로만 정한다.** 나이는 이 PC 의 시각으로 잰다 — 작업자가 말한 시각은 판정에 안 든다.
- **작업자는 제 거울 폴더 안만 쓴다.** 자리의 칸마다 검사하고 가는 길의 심링크는 따라가지 않는다.
- **「없다」는 `ENOENT` 뿐이다.** 그 밖의 못 읽음은 「모른다」다 — `mirror/` 를 못 훑으면 `Unreadable`, PC 하나를 못 읽으면 그 PC 만 모른다.
- `mirror/` 가 없으면 읽는 함수는 아무것도 안 만들고 `stat` 한 번으로 끝난다.
- **크기에 한도가 있다** — PC 마다 `LIMIT_BYTES`, 디스크에는 `FREE_PART` 를 남긴다(loopback 도 같다). `trim` 은 `KEEP_SEC` 넘게 안 바뀐 것
  가운데 안 도는 이슈의 증거와 임시 자리를 먼저, 끝난 세션의 기록을 그다음 지우고, 그래도 넘으면 `Sink` 가 큰 갈래(`BULK`)를 안 받는다.
  안전 막이라 설정이 아니다.

표준 라이브러리와 `wdhome` 만 싣는다."""
import collections
import contextlib
import errno
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import time

import wdhome

LOST_SEC = 10                   # 산 목록이 이보다 묵으면 그 PC 는 모른다
AHEAD_SEC = 1                   # 수정 시각이 이보다 앞날이면 모른다
LOOP = "loopback"
ROOT_ENV = "WATCHDOG_MIRROR_DIR"
TREES = "trees.json"            # 폴더 없이 바로 서는 하나 — 저장소마다 ref 의 지문과 워크트리 목록(`feeder.Trees`)
KINDS = frozenset(("facts", "projects", "jobs", "statusline", "tasks", "session-ctl", "code-inbox", "proof", "scratch", "merge-gate", "batch-gate"))
ROUNDS = "batch-gate"           # 배치 게이트의 회차 — 요약, 마지막 회차와 초록, 최근 회차의 빨간 레인 로그(`feeder._look_rounds`)
ROUNDS_SEEN = "seen.json"       # 그 갈래를 다 받았다고 들은 때(수정 시각, 이 PC 의 시계)
ACK_EVERY = 64 * 1024
TAIL_LEN = 4096
PROBE_LEN = 64 * 1024           # 꽉 찬 디스크가 풀렸나 볼 때 적어 보는 크기 — 기록 한 조각
PATH_LEN_MAX, NAME_BYTES_MAX = 1024, 255
FORGET_TRIES = 5
ROWS_MAX = 4096                 # 산 목록 한 벌의 행 — 이보다 길면 통째로 안 받는다(잘라 받으면 빠진 세션이 「끝났다」로 읽힌다)
TEXT_MAX = 1000                 # 산 행의 글 한 칸
PLACES_MAX = 1000               # 산 목록의 머리가 나르는 폴더(`places`)
FACTS_MAX = 8 << 20             # 사실 한 벌의 바이트
MISS_MAX = 1 << 20              # `run/mirror-miss.jsonl` 이 이보다 크면 `.1` 로 밀어낸다 — 화면마다 적힐 수 있다

_PC = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")      # `pcs.NAME_RE` 의 꼴(그 모듈은 트래커까지 싣는다). `loopback` 도 든다
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")          # 세션 번호와 잡 번호 — 자리와 주소와 화면에 그대로 든다
_ODD = re.compile("[\x00-\x1f\x7f-\x9f\ud800-\udfff]")         # 화면과 자리에 못 드는 글자
# 산 행의 칸과 빈 값(`sessguard.registry_rows` 의 행) — 거울의 행은 작업자가 적은 것이라 꼴을 여기에 맞춘다
ROW_CELLS = {"sid": "", "bg": "", "pid": 0, "proc_start": "", "status": "", "status_at": 0, "started_at": 0, "waiting_for": "", "sock": "",
             "cwd": "", "kind": "", "spare": False, "name": ""}
_FACT_CELLS = {"stamp": list, "tail": dict, "marks": (dict, type(None)), "stuck": (list, type(None)), "scan": (dict, type(None)),
               "lines": int, "lines_at": int}
_TMP = ".mirror-tmp."
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_WRITE = os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC
# 자리 탓인 오류. 나머지(꽉 찬 디스크 …)는 `Sink.why` 에 적는다
_PATH_ERRNO = frozenset((errno.ELOOP, errno.ENOTDIR, errno.EISDIR, errno.ENAMETOOLONG, errno.EEXIST))
_FULL_ERRNO = frozenset((errno.ENOSPC, errno.EDQUOT))

LIMIT_BYTES = 60 << 30          # PC 하나의 거울
FREE_PART = 0.10                # 거울이 선 디스크에 남기는 몫
KEEP_SEC = 14 * 86400           # 이 안의 것은 feeder 가 다시 보낸다(`feeder.SWEEP_DAYS`) — 안 지운다
SPARE_BYTES = 3 << 30           # 정리가 한도 아래로 더 비우는 몫 — 다음 정리까지 받을 자리
RESUME_BYTES = 64 << 20         # 멈춘 뒤 이만큼 비어야 다시 받는다 — 문턱에서 켜졌다 꺼졌다 하지 않게
GATE_FLOOR = 64 << 20           # 게이트 로그의 바닥 — 몇 MB 라 남기는 몫(`FREE_PART`)과 거울의 한도는 안 본다. 막히면 화면이 빌드의 까닭을 못 읽는다
ROOM_SEC, ROOM_FULL_SEC = 600, 30       # 거울의 크기를 다시 재는 사이 — 받는 때, 멈춘 때
TRIM_SEC, RETRY_SEC = 86400, 3600      # 정리의 사이, 던진 뒤 다시 하기까지
_ISSUE = re.compile(r"#([0-9]+)\b")      # 세션 이름의 이슈 — `feeder._ISSUE` 와 같다
# 이슈의 증거와 임시 자리 폴더 — `consolecopy._issue_dirs` 와 같다
_ISSUE_DIRS = {"proof": re.compile(r"([0-9]+)(?:-.*)?", re.S), "scratch": re.compile(r"i([0-9]+)")}
BULK = frozenset(("projects", "tasks", "proof", "scratch"))     # 자리가 없으면 안 받는 갈래. 나머지는 작고, 끊기면 화면이 거짓이 된다
_TRIMMED = ".trimmed"           # 마지막으로 정리한 때(수정 시각)

# removed: 지운 `(pc, sid 또는 #이슈, 바이트)` · skipped: 손을 안 댄 PC → 까닭
Trimmed = collections.namedtuple("Trimmed", "removed skipped")

# rows: 산 행(모르면 마지막 값, 한 번도 못 읽었으면 None) · age: 마지막으로 들은 뒤 초(파일이 없으면 None) · boot: 부팅 번호
Live = collections.namedtuple("Live", "pc rows age lost boot")
_Heard = collections.namedtuple("_Heard", "rows boot sids bgs places since")

_live = {}          # live.json 경로 → (파일 지문, _Heard 또는 None, 깨졌나)
_index = {}         # <PC>/projects 경로 → (폴더 지문, {sid: [기록 경로]})
_sids = (None, frozenset())      # (폴더 지문들, 세션 번호) — 통째로 갈아 끼운다


class _Bad(ValueError):
    """말 하나가 꼴이 아니다."""


class Unreadable(OSError):
    """`mirror/` 를 못 훑는다 — 거울이 「없다」가 아니라 「모른다」다."""


def root():
    """거울 자리. `WATCHDOG_MIRROR_DIR` 은 사본 콘솔이 운영 거울을 안 보게 돌리는 값이고(이슈 #20721), 운영은 비워 둔다."""
    return os.environ.get(ROOT_ENV) or wdhome.path("mirror")


def _parts(f):
    """`/` 로 가른 칸들. 거울 밖으로 나가거나 못 적을 자리면 `_Bad`."""
    if not isinstance(f, str) or not f or len(f) > PATH_LEN_MAX:
        raise _Bad("자리의 꼴이 아니다")
    parts = f.split("/")
    for p in parts:
        if p in ("", ".", "..") or "\0" in p or p.startswith(_TMP) or len(os.fsencode(p)) > NAME_BYTES_MAX:
            raise _Bad("못 적는 자리다")
    return parts


def _name(s):
    """한 칸짜리 이름(세션 번호)인가."""
    try:
        return len(_parts(s)) == 1
    except ValueError:
        return False


def _target(f):
    parts = _parts(f)
    if parts == [TREES]:
        return parts
    if len(parts) < 2 or parts[0] not in KINDS:
        raise _Bad("거울의 자리가 아니다")
    return parts


def _int(v):
    if type(v) is not int or not 0 <= v < 1 << 63:
        raise _Bad("수가 아니다")
    return v


def text(s):
    """화면에 못 드는 글자(제어 글자, 짝 없는 서로게이트)를 `�` 로 바꾸고 길이를 자른 글."""
    return _ODD.sub("�", s[:TEXT_MAX])


def _number(s):
    return int(s) if len(s) < 20 else None          # 긴 수는 풀다 던지고, 시각으로 읽다 넘친다


def _row(r):
    """작업자가 올린 산 행 하나 → `(쓸 행 또는 None, 고치거나 버린 까닭 또는 빈 글)`. 번호가 틀렸으면 그 행만 버리고, 다른 칸이 틀렸으면 그 칸만
    고친다 — 산 세션의 행을 통째로 버리면 「끝났다」로 읽힌다. 모르는 칸은 글과 수와 참거짓만 둔다."""
    if not isinstance(r, dict):
        return None, "산 행이 사전이 아니다"
    ids = [r[k] for k in ("sid", "bg") if r.get(k)]
    if not ids:                 # 아직 번호를 안 적은 등록부 파일이다
        return None, ""
    if not all(isinstance(v, str) and _ID.fullmatch(v) for v in ids):
        return None, "산 행의 세션 번호가 아니다"
    out, bad = {}, []
    for k, v in r.items():
        want = type(ROW_CELLS[k]) if k in ROW_CELLS else None
        if type(v) not in ((want,) if want else (str, int, bool, type(None))) or type(v) is int and abs(v) >= 1 << 53:
            bad.append(k)
        elif type(v) is str and v != text(v):
            bad.append(k)
            out[k] = "" if k in ("cwd", "sock") else text(v)        # 고친 자리는 다른 자리다
        else:
            out[k] = v
    return out, f"산 행 {ids[0][:8]} 의 칸이 틀렸다: {', '.join(map(text, bad))}"[:300] if bad else ""


def read_json(path):
    """JSON 파일 하나 — 거울의 것이면 너무 깊은 것과 긴 수에 안 넘어지고 못 적는 글자를 거른다. 이 PC 의 파일은 `json.load` 그대로다.
    못 읽으면 `OSError`, 꼴이 아니면 `ValueError`."""
    with open(path, encoding="utf-8") as f:
        if not path.startswith(root() + os.sep):
            return json.load(f)
        raw = f.read()
    return _safe(raw)


def _safe(raw):
    try:
        d = json.loads(raw, parse_int=_number)
        if "\\ud" in raw.lower():           # 짝 없는 서로게이트는 풀린 뒤에야 보인다
            d = json.loads(json.dumps(d, ensure_ascii=False).encode("utf-8", "replace"))
        return d
    except RecursionError:
        raise _Bad("너무 깊다") from None


def _obj(data):
    try:
        d = json.loads(data.decode("utf-8"), parse_int=_number)
    except RecursionError:
        raise _Bad("너무 깊다") from None
    if not isinstance(d, dict):
        raise _Bad("사전이 아니다")
    return d


def _regular(dfd, name):
    """그 칸의 stat. 없으면 None, 보통 파일이 아니면(심링크 …) `_Bad`."""
    try:
        st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode):
        raise _Bad("보통 파일이 아니다")
    return st


def _clean(text):
    """상태 파일과 답에 못 적는 글자를 거른다."""
    return str(text)[:500].encode("utf-8", "replace").decode()


def _write(fd, data, at):
    view = memoryview(data)
    while view:
        n = os.pwrite(fd, view, at)
        view, at = view[n:], at + n


def _tail(dfd, name, size):
    """끝 `TAIL_LEN` 바이트까지의 sha256. 빈 파일이면 빈 글."""
    if not size:
        return ""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dfd)
    try:
        return hashlib.sha256(os.pread(fd, TAIL_LEN, max(0, size - TAIL_LEN))).hexdigest()
    finally:
        os.close(fd)


# ── 받아 적기 ──────────────────────────────────────────────────────────────

class Sink:
    """PC 하나의 말을 받아 적는다. `say(dict)` 로 답한다. 한 스레드에서만 부른다.

    `bytes` 받은 바이트의 합 · `errors` 버린 말의 수 · `why` 지금 못 받거나 못 적는 까닭(없으면 빈 글).
    못 적는 까닭은 산 목록을 다시 적을 수 있을 때 지우고, 그때까지 산 목록을 들은 것으로 안 친다.
    한도에 차서 큰 갈래를 안 받는 것은 `why` 에만 든다 — 산 목록은 서서 그 PC 는 아는 PC 다. 자리가 나면 저절로 다시 받는다."""

    def __init__(self, pc, say):
        if not isinstance(pc, str) or not _PC.fullmatch(pc):
            raise ValueError(f"PC 이름의 꼴이 아니다: {pc!r}")
        self.pc, self.say = pc, say
        self.bytes = self.errors = self._acked = 0
        self._disk = self._down = self._full = ""
        self._used, self._measure = None, 0.0       # 이 PC 거울의 크기와 다시 잴 때
        self._odd = {}              # 꼴이 틀려 버리거나 고친 것 — 산 목록은 빈 글, 사실은 세션 번호 → 까닭
        self._puts = {}             # 자리 → [임시 이름, 적은 바이트, 전체]
        self._need = 0              # 자리가 없어 못 적은 가장 큰 파일
        self._rounds = None         # 마지막으로 치울 때의 (있는 회차, 로그까지 있는 회차)
        self._left = set()          # 치우다 진 자리 — 산 목록을 받을 때마다 다시 치운다
        self._last = None           # 마지막으로 적은 산 목록 (내용, inode)
        self._since = time.time()   # 이 다리가 선 때 — 산 목록에 싣는다(`up_sec`)
        self._sweep()
        self._bump()                # 앞의 다리가 기록을 만들고 곧바로 죽었을 수 있다

    @property
    def stopped(self):
        """지금 산 목록을 못 받거나 못 적는 까닭 — 꼴이 틀린 값(`_odd`)은 들지 않는다. 나머지는 받고 있다."""
        return self._disk or self._down

    @property
    def why(self):
        return self.stopped or self._full or next(iter(self._odd.values()), "")

    def _room(self, n):
        """큰 갈래를 `n` 바이트 더 받을 자리 → 못 받는 까닭(자리가 있으면 빈 글). 멈춘 동안은 다시 잴 때까지 그대로다."""
        now, was = time.monotonic(), self._full
        if was and now < self._measure:
            return was
        if self._used is None or now >= self._measure:
            self._used = _size(self._base())
            self._measure = now + ROOM_SEC
        need = max(n, RESUME_BYTES) if was else n
        free, total = _disk_free()
        if self._used + need > LIMIT_BYTES:
            self._full = f"거울이 {LIMIT_BYTES / (1 << 30):g}GB 에 차서 기록을 안 받는다"
        elif free - need < total * FREE_PART:
            self._full = f"디스크 남은 몫이 {FREE_PART:.0%} 아래라 기록을 안 받는다"
        else:
            self._full = ""
        if self._full:
            self._measure = now + ROOM_FULL_SEC
            if not was:                 # 지울 것이 있으면 다음 배치 차례에 지운다
                with contextlib.suppress(OSError):
                    os.unlink(os.path.join(root(), _TRIMMED))
        return self._full

    def _no_room(self, kind, n):
        """그 갈래를 `n` 바이트 더 받을 자리가 없는 까닭, 받으면 빈 글."""
        if kind in ("merge-gate", ROUNDS):
            return gate_full(n)
        return self._room(n) if kind in BULK else ""

    def take(self, head, data):
        """말 하나. 어떤 `head`·`data` 가 와도 던지지 않는다(`say` 가 던지는 것은 올라간다). 틀린 것은 그 말만 버리고, 버리거나 못 적은
        `add`·`put`·`facts` 는 `why` 를 단 `at` 으로 답한다."""
        feed = reply = None
        try:
            self.bytes += len(data)     # 버리는 말의 것도 센다 — 안 세면 보내는 쪽의 창이 안 풀린다
            if not isinstance(head, dict):
                raise _Bad("말의 꼴이 아니다")
            feed = head.get("feed")
            handler = getattr(self, "_on_" + feed, None) if isinstance(feed, str) else None
            if handler:                 # 모르는 말은 넘긴다
                reply = handler(head, data)
        except OSError as e:
            self.errors += 1
            why = e.strerror or type(e).__name__
            if e.errno not in _PATH_ERRNO:
                self._disk = _clean(why)
            if e.errno in _FULL_ERRNO and feed == "put" and type(head.get("size")) is int:
                self._need = max(self._need, head["size"])
            reply = self._refused(feed, head, why)
        except Exception as e:          # 너무 깊은 JSON 같은 것까지 — 다리는 이어 둔다
            self.errors += 1
            why = str(e) or type(e).__name__
            if feed == "live":
                self._odd[""] = _clean(f"산 목록을 못 받았다: {why}")
            elif feed == "facts" and _name(head.get("sid")):
                self._odd[head["sid"]] = _clean(f"세션 {head['sid'][:8]} 의 사실을 못 받았다: {why}")
            reply = self._refused(feed, head, why)
        if reply:
            self.say(reply)
        if feed == "live" or self.bytes - self._acked >= ACK_EVERY:
            self.flush()

    def _refused(self, feed, head, why):
        """못 한 `add`·`put`·`facts` 의 답 — 지금 크기와 지문(못 읽으면 0 과 빈 글)에 까닭. 그 밖의 말은 답이 없다."""
        f = head.get("f") if feed in ("add", "put") else f"facts/{head['sid']}.json" if feed == "facts" and _name(head.get("sid")) else None
        if not isinstance(f, str) or len(f) > PATH_LEN_MAX:
            return None
        size, tail = 0, ""
        with contextlib.suppress(Exception), self._dir(_target(f), False) as (dfd, name):
            st = None if dfd is None else _regular(dfd, name)
            if st:
                size = st.st_size
                tail = _tail(dfd, name, size)
        return {"feed": "at", "f": f, "size": size, "tail": tail, "why": _clean(why)}

    def flush(self):
        """아직 안 알린 바이트가 있으면 `ack` 를 낸다. 받은 말을 다 넘긴 뒤 조용해지면 부른다."""
        if self.bytes > self._acked:
            self._acked = self.bytes
            self.say({"feed": "ack", "n": self.bytes})

    def _base(self):
        return os.path.join(root(), self.pc)

    def _sweep(self):
        """죽은 프로세스가 남긴 임시 파일을 치운다."""
        base = self._base()
        if os.path.islink(base):
            return
        for d, _, names in os.walk(base):
            for n in names:
                if n.startswith(_TMP):
                    with contextlib.suppress(OSError):
                        os.unlink(os.path.join(d, n))

    @contextlib.contextmanager
    def _dir(self, parts, create):
        """`parts` 의 마지막 칸이 들 폴더를 연다 → `(dir_fd, 이름)`. `create` 가 아닌데 길이 없으면 `dir_fd` 가 None."""
        if create:
            os.makedirs(root(), mode=0o700, exist_ok=True)
        fd = None
        try:
            steps = [self._base(), *parts[:-1]]
            for step in steps:
                if create:
                    with contextlib.suppress(FileExistsError):
                        os.mkdir(step, 0o700, dir_fd=fd)
                try:
                    nxt = os.open(step, _DIR, dir_fd=fd)
                except FileNotFoundError:
                    if create:
                        raise
                    yield None, parts[-1]
                    return
                if fd is not None:
                    os.close(fd)
                fd = nxt
            yield fd, parts[-1]
        finally:
            if fd is not None:
                os.close(fd)

    def _replace(self, parts, data, mtime=None):
        with self._dir(parts, True) as (dfd, name):
            _regular(dfd, name)
            tmp = _TMP + secrets.token_hex(8)
            fd = os.open(tmp, _WRITE | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=dfd)
            try:
                try:
                    _write(fd, data, 0)
                    if mtime is not None:
                        os.utime(fd, ns=(mtime, mtime))
                finally:
                    os.close(fd)
                os.replace(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
            except OSError:
                with contextlib.suppress(OSError):
                    os.unlink(tmp, dir_fd=dfd)
                raise

    def _bump(self):
        """`projects` 의 수정 시각을 옮겨 읽는 쪽이 다시 훑게 한다."""
        base = self._base()
        if not os.path.islink(base):
            now = time.time_ns()
            with contextlib.suppress(OSError):
                os.utime(os.path.join(base, "projects"), ns=(now, now), follow_symlinks=False)

    def _fresh(self, parts):
        """기록 파일이 새로 섰거나 바뀌어 끼워졌다."""
        if len(parts) == 3 and parts[0] == "projects" and parts[2].endswith(".jsonl"):
            self._bump()

    def _at(self, f, dfd, name, st):
        size = st.st_size if st else 0
        return {"feed": "at", "f": f, "size": size, "tail": _tail(dfd, name, size), **({"mtime": st.st_mtime_ns} if st else {})}

    def _on_ask(self, head, data):
        parts = _target(head.get("f"))
        with self._dir(parts, False) as (dfd, name):
            return self._at(head["f"], dfd, name, None if dfd is None else _regular(dfd, name))

    def _on_add(self, head, data):
        parts = _target(head.get("f"))
        if parts[0] not in ("projects", "tasks", "merge-gate"):
            raise _Bad("덧붙이는 자리가 아니다")
        at, mtime = _int(head.get("at")), _int(head.get("mtime"))
        with self._dir(parts, False) as (dfd, name):
            st = None if dfd is None else _regular(dfd, name)
            if at != (st.st_size if st else 0):
                return self._at(head["f"], dfd, name, st)
        if why := self._no_room(parts[0], len(data)):
            return self._refused("add", head, why)
        with self._dir(parts, True) as (dfd, name):
            fd = os.open(name, _WRITE | os.O_CREAT, 0o600, dir_fd=dfd)
            try:
                _write(fd, data, at)
                os.utime(fd, ns=(mtime, mtime))
                if self._used is not None:
                    self._used += len(data)
            except OSError:
                if st is None and not os.fstat(fd).st_size:     # 이름만 섰다 — 두면 「모른다」가 「빈 대화」로 읽힌다
                    os.unlink(name, dir_fd=dfd)
                raise
            finally:
                os.close(fd)
                if st is None:      # 적다가 져도 파일은 섰을 수 있다
                    self._fresh(parts)

    def _abandon(self, f):
        put = self._puts.pop(f, None)
        if put:
            with contextlib.suppress(OSError), self._dir(_target(f), False) as (dfd, _):
                if dfd is not None:
                    os.unlink(put[0], dir_fd=dfd)

    def _on_put(self, head, data):
        f = head.get("f")
        parts = _target(f)
        self._left.discard(f)
        at, size, mtime = _int(head.get("at")), _int(head.get("size")), _int(head.get("mtime"))
        if at == 0:
            self._abandon(f)
        put = self._puts.get(f)
        if not put and (why := self._no_room(parts[0], size)):     # 받기 시작한 것은 마저 받는다
            return self._refused("put", head, why)
        if (at and (not put or put[1:] != [at, size])) or at + len(data) > size:
            self._abandon(f)
            raise _Bad("조각이 어긋났다")
        try:
            with self._dir(parts, True) as (dfd, name):
                _regular(dfd, name)
                flags = _WRITE
                if at == 0:
                    put = self._puts[f] = [_TMP + secrets.token_hex(8), 0, size]
                    flags |= os.O_CREAT | os.O_EXCL
                fd = os.open(put[0], flags, 0o600, dir_fd=dfd)
                try:
                    _write(fd, data, at)
                    put[1] = at + len(data)
                    if put[1] == size:
                        os.utime(fd, ns=(mtime, mtime))
                finally:
                    os.close(fd)
                if put[1] < size:
                    return
                os.replace(put[0], name, src_dir_fd=dfd, dst_dir_fd=dfd)
                del self._puts[f]
                if self._used is not None and parts[0] in BULK:
                    self._used += size
                self._fresh(parts)
        except (OSError, ValueError):
            self._abandon(f)
            raise

    def _keep_jobs(self, data):
        """작업자에 남은 잡의 이름 전부를 받아 나머지 잡의 파일을 치운다 — 끊긴 사이에 지워지거나 보관된 것은 작업자도 이름을 모른다."""
        keep = _obj(data).get("keep")
        if not isinstance(keep, list):
            raise _Bad("남길 이름이 없다")
        with self._dir(["jobs", "*"], False) as (dfd, _):
            names = [] if dfd is None else os.listdir(dfd)
        for bg in set(names) - {k for k in keep if isinstance(k, str)}:
            for n in ("state.json", "timeline.jsonl"):
                with contextlib.suppress(OSError, _Bad):
                    self._on_drop({"f": f"jobs/{bg}/{n}"}, b"")
            with contextlib.suppress(OSError), self._dir(["jobs", bg], False) as (dfd, name):
                if dfd is not None:
                    os.rmdir(name, dir_fd=dfd)      # 빈 폴더가 쌓이면 이 목록이 올 때마다 다 연다

    def _on_drop(self, head, data):
        if head.get("f") == "jobs/*":
            self._keep_jobs(data)
            return
        if head.get("f") == ROUNDS + "/*":          # 새 `feed` 이름을 안 만든다 — 작업자에 깔린 `pcagent` 는 모르는 이름을 받으면 feeder 를 끝낸다
            self._keep_rounds(data)
            return
        f = head.get("f")
        parts = _target(f)
        self._abandon(f)
        self._left.discard(f)
        try:
            with self._dir(parts, False) as (dfd, name):
                if dfd is not None and _regular(dfd, name):
                    os.unlink(name, dir_fd=dfd)
        except OSError as e:
            if e.errno not in _PATH_ERRNO:
                self._left.add(f)
            raise

    def _keep_rounds(self, data):
        """작업자가 지금 가진 회차(`keep`)와 그 가운데 로그까지 있는 것(`logs`). 앞서 보낸 것이 다 선 뒤에 오는 말이라 나머지를 치우고 때를
        적는다. 치우다 지면 때를 안 적는다 — 읽는 쪽이 묵은 줄 안다."""
        d = _obj(data)
        keep, logs = (d.get(k) for k in ("keep", "logs"))
        if not all(isinstance(v, list) and all(_name(x) for x in v) for v in (keep, logs)):
            raise _Bad("회차 이름이 없다")
        if self._rounds != (keep, logs):
            self._rounds = None
            with self._dir([ROUNDS, "*"], False) as (dfd, _):
                names = [] if dfd is None else [n for n in os.listdir(dfd)
                                                if stat.S_ISDIR(os.stat(n, dir_fd=dfd, follow_symlinks=False).st_mode)]
            for n in sorted(set(names) - set(logs)):
                gone = n not in keep
                with self._dir([ROUNDS, n, "*"], False) as (dfd, _):
                    for f in [] if dfd is None else os.listdir(dfd):
                        if gone or f != "summary.json":
                            self._abandon(f"{ROUNDS}/{n}/{f}")
                            os.unlink(f, dir_fd=dfd)
                if gone:
                    with self._dir([ROUNDS, n], False) as (dfd, name):
                        os.rmdir(name, dir_fd=dfd)
            self._rounds = (keep, logs)
        self._replace([ROUNDS, ROUNDS_SEEN], b"{}")

    def _on_live(self, head, data):
        d = _obj(data)
        rows, boot = d.get("rows"), d.get("boot")
        if not isinstance(rows, list):
            raise _Bad("행이 없다")
        if len(rows) > ROWS_MAX:
            raise _Bad(f"행이 {len(rows)}개다")
        rows, whys = zip(*map(_row, rows)) if rows else ((), ())
        rows = [r for r in rows if r is not None]
        boot = text(boot) if isinstance(boot, str) else ""
        sids = {r.get("sid") for r in rows}
        odd = {"": next(filter(None, whys), ""), **{k: v for k, v in self._odd.items() if k in sids}}
        self._odd = {k: v for k, v in odd.items() if v}
        for f in list(self._left):
            with contextlib.suppress(OSError, _Bad):
                self._on_drop({"f": f}, b"")
        if self._full:
            self._room(0)               # 기록이 안 와도 자리가 난 것을 안다
        at = {k: d[k] for k in ("repos", "trust") if _folders(d.get(k)) is not None}
        key = json.dumps([rows, boot, at], sort_keys=True)
        with self._dir(["live.json"], True) as (dfd, name):
            st = _regular(dfd, name)
            if self._disk:
                self._probe(dfd)
            if st and self._last == (key, st.st_ino):
                os.utime(name, dir_fd=dfd, follow_symlinks=False)      # 「마지막으로 들은 때」
                self._disk, self._down, self._need = "", "", 0
                return
        body = {"v": 1, "pc": self.pc, "rows": rows, "boot": boot, "at": time.time(), "since": self._since, **at}
        self._replace(["live.json"], json.dumps(body).encode())
        self._last = (key, os.lstat(os.path.join(self._base(), "live.json")).st_ino)
        self._disk, self._down, self._need = "", "", 0

    def _probe(self, dfd):
        """못 적던 자리에 새 블록이 드는 만큼 적어 본다. 지면 던져 산 목록이 묵게 둔다 — 적지 못하는 PC 는 모르는 PC 다. 작은 쓰기가 된
        것은 증거가 아니다: 도장과 짧은 글은 꽉 찬 디스크에서도 된다."""
        if self._need:                  # 한 조각은 들어도 그 파일은 안 들 수 있다
            room = os.fstatvfs(dfd)
            if room.f_bavail * room.f_frsize < self._need:
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        tmp = _TMP + secrets.token_hex(8)
        fd = os.open(tmp, _WRITE | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=dfd)
        try:
            _write(fd, os.urandom(PROBE_LEN), 0)
        finally:
            os.close(fd)
            with contextlib.suppress(OSError):
                os.unlink(tmp, dir_fd=dfd)

    def _on_facts(self, head, data):
        sid = head.get("sid")
        if not _name(sid):
            raise _Bad("세션 번호가 아니다")
        mtime = None if head.get("mtime") is None else _int(head["mtime"])
        if len(data) > FACTS_MAX:
            raise _Bad("너무 크다")
        got = _obj(data)
        wrong = [k for k, want in _FACT_CELLS.items() if k in got and (type(got[k]) is bool or not isinstance(got[k], want))]
        if wrong:
            raise _Bad(f"칸이 틀렸다: {', '.join(wrong)}")
        self._replace(_target(f"facts/{sid}.json"), data, mtime)
        self._odd.pop(sid, None)

    def _on_wip(self, head, data):
        _obj(data)
        self._replace(["wip.json"], data)

    def _on_down(self, head, data):
        self._down = _clean(head.get("why") or "까닭 없이 끊겼다")


# ── 읽기 ───────────────────────────────────────────────────────────────────

def pcs():
    """거울 폴더가 있는 PC 전부, 이름 순. 산 목록이 아직 없거나 못 읽는 PC 도 든다(모르는 PC). `mirror/` 가 없으면 `[]`,
    있는데 못 훑으면 `Unreadable`."""
    r = root()
    try:
        os.stat(r)
        with os.scandir(r) as it:
            names = [e.name for e in it if _PC.fullmatch(e.name) and _folder(e)]
    except FileNotFoundError:
        return []
    except OSError as e:
        raise Unreadable(e.errno, e.strerror, r) from None
    return sorted(names)


def _folder(entry):
    try:
        return entry.is_dir(follow_symlinks=False)
    except OSError:
        return True             # 못 읽는 것은 빼지 않는다


def _quiet(loop=True):
    """빈 답을 내도 되는 읽기의 `pcs()`. `loop=False` 면 자기 자신의 거울을 뺀다."""
    try:
        return [pc for pc in pcs() if loop or pc != LOOP]
    except Unreadable:
        return []


def _parse_live(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC), "rb") as f:
        d = _obj(f.read())
    rows, boot = d.get("rows"), d.get("boot")
    if not isinstance(rows, list) or not isinstance(boot, str) or len(rows) > ROWS_MAX:
        raise _Bad("산 목록의 꼴이 아니다")
    rows = tuple(r for r, _why in map(_row, rows) if r is not None)       # `Sink` 가 이미 봤지만 옛 코드가 적은 거울도 있다
    ids = [frozenset(r[k] for r in rows if isinstance(r.get(k), str) and r[k]) for k in ("sid", "bg")]
    return _Heard(rows, boot, *ids, (_folders(d.get("repos")), _folders(d.get("trust"))), d.get("since"))


def _folders(v):
    """산 목록의 머리에 실린 폴더들, 없거나 꼴이 아니면 None(모른다)."""
    if not isinstance(v, list) or len(v) > PLACES_MAX or not all(isinstance(p, str) and p == text(p) for p in v):
        return None
    return frozenset(v)


def _heard(pc):
    """→ `(마지막으로 읽은 값 또는 None, 수정 시각 또는 None, 모르나)`."""
    p = os.path.join(root(), pc, "live.json")
    hit = _live.get(p)
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        _live.pop(p, None)
        return None, None, True
    except OSError:
        return (hit[1], hit[0][0] / 1e9, True) if hit else (None, None, True)
    mark = (st.st_mtime_ns, st.st_size, st.st_ino)
    if hit and hit[0] == mark:
        got, broken = hit[1], hit[2]
    else:
        try:
            got, broken = _parse_live(p), False
            _live[p] = (mark, got, broken)
        except OSError:                 # 지문을 안 바꾸고 풀린다 — 기억하지 않는다
            got, broken = (hit[1] if hit else None), True
        except ValueError:
            got, broken = (hit[1] if hit else None), True
            _live[p] = (mark, got, broken)
    age = time.time() - st.st_mtime
    return got, st.st_mtime, broken or age > LOST_SEC or age < -AHEAD_SEC


def live(pc):
    if not _PC.fullmatch(pc):
        return Live(pc, None, None, True, "")
    got, mtime, gone = _heard(pc)
    return Live(pc, None if got is None else [dict(r) for r in got.rows],
                None if mtime is None else time.time() - mtime, gone, got.boot if got else "")


def up_sec(pc):
    """지금 다리가 선 뒤의 초. 모르면 끝없음."""
    got = _heard(pc)[0]
    since = got.since if got else None
    return time.time() - since if isinstance(since, (int, float)) else float("inf")


def places(pc):
    """그 PC 에 있는 등록 저장소의 폴더와 그 가운데 Claude 가 신뢰하는 폴더 → `(집합, 집합)`. 등록 표에 적힌 글자 그대로다. 그 PC 가 못 읽었거나
    아직 안 알려 왔거나(옛 코드의 feeder) 거울을 못 읽었으면 그 자리가 None 이다 — 「없다」가 아니다. 새것인지는 `live` 가 말한다."""
    got = _heard(pc)[0] if _PC.fullmatch(pc) else None
    return (None, None) if got is None else got.places


def lost():
    """모르는 PC → 마지막으로 들은 epoch(들은 적이 없으면 0.0). `mirror/` 를 못 훑으면 `Unreadable`."""
    out = {}
    for pc in pcs():
        _, mtime, gone = _heard(pc)
        if gone:
            out[pc] = mtime or 0.0
    return out


def find(kind, *parts, loop=True):
    """`mirror/<PC>/<kind>/<parts…>` 가 있는 곳 → `(pc, 경로)`, 없으면 None. 산 PC, 큰 파일, 이름 순으로 고른다.
    `loop=False` 면 다른 PC 의 것만 본다 — 자기 자신의 거울(`LOOP`)에 남은 옛 사본이 다른 PC 의 것을 가리지 않게.
    **못 읽어도 None 이다** — 「모른다」는 `lost()` 로 가른다."""
    if kind not in KINDS or not parts:
        return None
    try:
        rel = _parts("/".join((kind, *parts)))
    except (ValueError, TypeError):
        return None
    hits = []
    for pc in _quiet(loop):
        p = os.path.join(root(), pc, *rel)
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if not stat.S_ISLNK(st.st_mode):
            hits.append((_heard(pc)[2], -st.st_size if stat.S_ISREG(st.st_mode) else 0, pc, p))
    return min(hits)[2:] if hits else None


def rounds(pc):
    """그 PC 의 배치 게이트 회차 → `(거울의 폴더, 다 받았다고 들은 뒤의 초)`. 들은 적이 없거나 못 읽으면 초가 None 이다."""
    d = os.path.join(root(), pc, ROUNDS)
    try:
        return d, max(0.0, time.time() - os.lstat(os.path.join(d, ROUNDS_SEEN)).st_mtime)
    except OSError:
        return d, None


def _sessions(pc):
    """`(projects 지문, {sid: [기록 경로]})`. 지문이 그대로면 폴더를 다시 안 훑는다."""
    d = os.path.join(root(), pc, "projects")
    try:
        st = os.lstat(d)
        if not stat.S_ISDIR(st.st_mode):
            return None, {}
        mark = (d, st.st_mtime_ns, st.st_ino)         # 훑기 전의 지문 — 훑는 새에 선 것은 다음 번에 본다
        hit = _index.get(d)
        if hit and hit[0] == mark:
            return hit
        found = {}
        with os.scandir(d) as projects:
            for proj in projects:
                if not proj.is_dir(follow_symlinks=False):
                    continue
                with os.scandir(proj.path) as entries:
                    for e in entries:
                        if e.name.endswith(".jsonl") and e.is_file(follow_symlinks=False):
                            found.setdefault(e.name[:-6], []).append(e.path)
    except OSError:
        _index.pop(d, None)
        return None, {}
    hit = _index[d] = (mark, found)
    return hit


def _records(pc, sid):
    """그 PC 의 그 세션 기록 → `[(크기, 경로)]`."""
    out = []
    for p in _sessions(pc)[1].get(sid, ()):
        try:
            out.append((os.lstat(p).st_size, p))
        except OSError:
            pass
    return out


def _tier(pc, sid):
    """0 산 행에 있다 · 1 모르는 PC 의 마지막 값에 있다 · 2 행에 없다."""
    got, _, gone = _heard(pc)
    if got is None or sid not in got.sids:
        return 2
    return 1 if gone else 0


def transcript(sid, loop=True):
    """세션 기록 → `(pc, 경로)`, 없으면 None. 여러 PC 에 있으면 산 행에 그 번호가 있는 PC, 큰 파일, 이름 순으로 고른다(작업자의
    수정 시각은 안 본다). `loop=False` 는 `find` 와 같다. **못 읽어도 None 이다** — 「모른다」는 `lost()` 로 가른다."""
    if not sid:
        return None
    hits = [(pc, size, p) for pc in _quiet(loop) for size, p in _records(pc, sid)]
    if not hits:
        return None
    pc, _, p = hits[0] if len(hits) == 1 else min(hits, key=lambda h: (_tier(h[0], sid), -h[1], h[0], h[2]))
    return pc, p


def sids():
    """거울에 기록이 있는 세션 번호. **못 읽는 것은 빠진다** — 빈 답이 「없다」는 뜻이 아니다."""
    global _sids
    seen = [_sessions(pc) for pc in _quiet()]
    key = tuple(mark for mark, _ in seen)
    hit = _sids
    if hit[0] != key:
        hit = _sids = (key, frozenset().union(*(found for _, found in seen)))
    return hit[1]


def facts(pc, sid):
    if not _PC.fullmatch(pc) or not _name(sid):
        return None
    try:
        got = read_json(os.path.join(root(), pc, "facts", sid + ".json"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def walk_roots():
    """다른 PC 의 `projects` 자리들. loopback 의 것은 이 PC 의 기록이라 넣으면 두 번 센다. **못 읽는 것은 빠진다.**"""
    out = [os.path.join(root(), pc, "projects") for pc in _quiet() if pc != LOOP]
    return [d for d in out if os.path.isdir(d)]


def pc_at(path):
    """거울 안의 자리면 그 PC 이름, 아니면 빈 글."""
    top = root() + os.sep
    return path[len(top):].split(os.sep)[0] if path.startswith(top) else ""


def pc_of(sid="", bg=""):
    """그 세션이 있는 PC 이름. 이 PC(loopback)이거나 거울에 없으면 빈 글. `mirror/` 를 못 훑으면 `Unreadable`."""
    if not sid and not bg:
        return ""
    names = pcs()
    if not names:
        return ""
    hits = []
    for pc in names:
        got, _, gone = _heard(pc)
        if got and (sid in got.sids or bg in got.bgs):
            hits.append((gone, pc))
    if hits:
        pc = hits[0][1] if len(hits) == 1 else \
            min(hits, key=lambda h: (h[0], -max((n for n, _ in _records(h[1], sid)), default=0), h[1]))[1]
    else:
        hit = (sid and transcript(sid, loop=False)) or (bg and find("jobs", bg, loop=False))
        pc = hit[0] if hit else ""
    return "" if pc == LOOP else pc


def miss(what):
    """거울을 못 읽고 제 파일을 읽은 것을 `run/mirror-miss.jsonl` 에 남긴다. 던지지 않는다."""
    try:
        p = wdhome.path("run", "mirror-miss.jsonl")
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        with contextlib.suppress(FileNotFoundError):
            if os.stat(p).st_size > MISS_MAX:
                os.replace(p, p + ".1")
        line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "what": str(what)}) + "\n"
        fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_CLOEXEC, 0o600)
        try:
            os.write(fd, line.encode())
        finally:
            os.close(fd)
    except OSError:
        pass


def forget(pc):
    """그 PC 의 거울을 지운다. **그 PC 의 다리를 먼저 멈추고 부른다** — 돌고 있으면 지우는 새에 다시 적는다. 비우는 새에 파일이
    생기면(`ENOTEMPTY`) 몇 번 다시 해 보고 올린다. 이름이 꼴이 아니거나 폴더가 아니면(심링크 …) `ValueError`."""
    if not _PC.fullmatch(pc):
        raise ValueError(f"PC 이름의 꼴이 아니다: {pc!r}")
    d = os.path.join(root(), pc)
    try:
        st = os.lstat(d)
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError(f"거울 폴더가 아니라 안 지운다: {d}")
    with contextlib.suppress(FileNotFoundError):
        os.unlink(os.path.join(d, "live.json"))       # 지우는 동안 산 PC 로 안 읽히게 먼저
    for left in range(FORGET_TRIES - 1, -1, -1):
        try:
            shutil.rmtree(d)
            break
        except OSError as e:
            if e.errno != errno.ENOTEMPTY or not left:
                raise
            time.sleep(0.05)
    _live.pop(os.path.join(d, "live.json"), None)
    _index.pop(os.path.join(d, "projects"), None)


# ── 크기 ───────────────────────────────────────────────────────────────────

def _raise(e):
    if not isinstance(e, FileNotFoundError):    # 훑는 새에 `Sink` 가 걷은 폴더는 없는 것이다
        raise e


def _files(top):
    """`top` 아래 파일의 `(칸들, 경로, stat)`. 없으면 빈 것, 못 읽는 것이 있으면 `OSError`. 심링크는 안 따라간다."""
    if not os.path.lexists(top):
        return
    for base, _, names in os.walk(top, onerror=_raise):
        for n in names:
            p = os.path.join(base, n)
            try:
                st = os.lstat(p)
            except FileNotFoundError:
                continue
            yield os.path.relpath(p, top).split(os.sep), p, st


def _size(d):
    """폴더의 바이트. 못 읽는 것은 빠진다."""
    total = 0
    for base, _, names in os.walk(d):
        for n in names:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(base, n)).st_size
    return total


def _disk_free():
    """거울이 선(설) 디스크의 `(남은 바이트, 전체)`."""
    d = root()
    u = shutil.disk_usage(d if os.path.isdir(d) else os.path.dirname(d))
    return u.free, u.total


def gate_full(n=0):
    """게이트 로그 `n` 바이트를 받을 자리도 없으면 그 까닭(남은 양까지), 아니면 빈 글 — 받는 쪽(`Sink`)과 화면(`gatelog`)이 같이 쓴다."""
    try:
        free, _ = _disk_free()
    except OSError:
        return ""
    return "" if free - n >= GATE_FLOOR else f"관제소 PC 의 디스크에 자리가 없다(남은 {free / (1 << 20):.0f}MB)"


def _session_files(base):
    """PC 하나의 거울에서 세션마다의 파일 → `{sid: [(경로, stat)]}` — 기록과 그 하위, 작업 출력, 사실, 상태 줄."""
    out = {}
    for kind in ("projects", "tasks", "facts", "statusline"):
        for parts, p, st in _files(os.path.join(base, kind)):
            if kind in ("facts", "statusline"):
                sid = parts[0][:-5] if len(parts) == 1 and parts[0].endswith(".json") else ""
            elif len(parts) > 2:
                sid = parts[1]
            else:
                sid = parts[1][:-6] if kind == "projects" and len(parts) == 2 and parts[1].endswith(".jsonl") else ""
            if _ID.fullmatch(sid):
                out.setdefault(sid, []).append((p, st))
    return out


def _jobs(base):
    """거울의 잡 → `[(bg, 그 잡의 sid, 붙들 것인가, 수정 시각)]`. 답을 기다리는 잡은 feeder 가 아무리 묵어도 다시 보내고, 상태를 못 읽은 잡은
    끝났는지 모른다 — 둘 다 붙든다."""
    seen = {}
    for parts, p, st in _files(os.path.join(base, "jobs")):
        if len(parts) == 2:
            seen.setdefault(parts[0], {})[parts[1]] = (p, st.st_mtime)
    out = []
    for bg, files in seen.items():
        sid, held = "", False
        if "state.json" in files:
            try:
                d = read_json(files["state.json"][0])
                sid, held = d.get("sessionId"), d.get("state") == "blocked"
            except (OSError, ValueError, AttributeError):
                held = True
        out.append((bg, sid, held, max(m for _, m in files.values())))
    return out


def _issue_files(base):
    """PC 하나의 거울에서 이슈마다의 증거와 임시 자리 → `{이슈: [(경로, stat)]}`."""
    out = {}
    for kind, pat in _ISSUE_DIRS.items():
        for parts, p, st in _files(os.path.join(base, kind)):
            m = len(parts) > 1 and pat.fullmatch(parts[0])
            if m:
                out.setdefault(int(m[1]), []).append((p, st))
    return out


def _live_issues(rows):
    """산 목록에서 도는 이슈들. 이름이 없는 행이 있으면 None — 어느 이슈인지 모른다. 예비 프로세스는 세션이 아니다."""
    out = set()
    for r in rows:
        if r.get("spare"):
            continue
        if not r.get("name"):
            return None
        m = _ISSUE.match(r["name"])
        if m:
            out.add(int(m[1]))
    return out


def _issue_busy(got, n):
    live = _live_issues(got.rows)
    return live is None or n in live


def _session_busy(got, sid):
    return sid in got.sids or sid[:8] in got.bgs


def _ended(pc, cutoff):
    """그 PC 에서 `cutoff` 뒤로 안 바뀐 끝난 것 → `[(차례, 마지막으로 바뀐 때, pc, 이름, 파일, 도는지 보는 함수)]`. 차례는 이슈 폴더가 0, 세션이
    1 이다. 산 목록을 모르면(다리가 끊겼다) `Unreadable` — 어느 것이 끝났는지 모르고, 그 PC 를 잃었으면 거울이 하나뿐인 사본이다."""
    got, _, gone = _heard(pc)
    if got is None or gone:
        raise Unreadable(errno.EAGAIN, "산 목록이 안 와서 끝난 세션을 모른다")
    base = os.path.join(root(), pc)
    jobs = _jobs(base)
    out = []
    for n, files in _issue_files(base).items():
        newest = max(st.st_mtime for _, st in files)
        if newest < cutoff and not _issue_busy(got, n):
            out.append((0, newest, pc, f"#{n}", files, lambda g, n=n: _issue_busy(g, n)))
    for sid, files in _session_files(base).items():
        mine = [j for j in jobs if j[0] == sid[:8] or j[1] == sid]
        if _session_busy(got, sid) or any(held or bg in got.bgs for bg, _, held, _ in mine):
            continue
        newest = max([st.st_mtime for _, st in files] + [j[3] for j in mine])
        if newest < cutoff:
            out.append((1, newest, pc, sid, files, lambda g, sid=sid: _session_busy(g, sid)))
    return out


def _remove(pc, files, cutoff, busy):
    """세션이나 이슈 하나의 파일을 지운다 → 지운 바이트. 훑은 새에 되살아났으면(산 목록, 새 수정 시각) 하나도 안 지운다."""
    got, _, gone = _heard(pc)
    if got is None or gone or busy(got):
        return 0
    base = os.path.join(root(), pc)
    try:
        if any(os.lstat(p).st_mtime >= cutoff for p, _ in files):
            return 0
    except OSError:
        return 0
    freed = 0
    for p, st in files:
        try:
            os.unlink(p)
        except OSError:
            continue
        freed += st.st_size
        d = os.path.dirname(p)
        floor = 1 if os.path.relpath(p, base).split(os.sep)[0] in _ISSUE_DIRS else 2
        while len(os.path.relpath(d, base).split(os.sep)) > floor:     # 갈래와 프로젝트 폴더는 둔다 — `Sink` 가 막 만든 것일 수 있다
            try:
                os.rmdir(d)
            except OSError:
                break
            d = os.path.dirname(d)
    now = time.time_ns()
    with contextlib.suppress(OSError):          # 읽는 쪽이 다시 훑게(`Sink._bump`)
        os.utime(os.path.join(base, "projects"), ns=(now, now), follow_symlinks=False)
    return freed


def trim(now=None):
    """거울을 한도 안으로 — PC 마다 `LIMIT_BYTES`, 디스크에 `FREE_PART`(각각 `SPARE_BYTES` 를 더 비운다). `KEEP_SEC` 넘게 안 바뀐 것 가운데
    안 도는 이슈의 증거와 임시 자리를 먼저, 끝난 세션의 기록을 그다음, 오래된 것부터 지운다. 그 안의 기록은 feeder 가 다시 보내 안 지운다.
    지운 이슈가 다시 돌면 feeder 가 다 다시 보낸다. 산 세션을 모르는 PC 는 손을 안 댄다."""
    now = time.time() if now is None else now
    done = Trimmed([], {})
    try:
        names = pcs()
    except Unreadable as e:
        done.skipped["mirror"] = str(e)
        return done
    if not names:
        return done
    import gatelog
    for pc in names:
        gatelog.prune(top=os.path.join(root(), pc, gatelog.KIND))
    over = {pc: _size(os.path.join(root(), pc)) - (LIMIT_BYTES - SPARE_BYTES) for pc in names}
    free, total = _disk_free()
    short = total * FREE_PART + SPARE_BYTES - free
    found = []
    for pc in names:
        if over[pc] > 0 or short > 0:
            try:
                found += _ended(pc, now - KEEP_SEC)
            except OSError as e:
                done.skipped[pc] = e.strerror or str(e)
    for _rank, _newest, pc, name, files, busy in sorted(found, key=lambda x: x[:4]):
        if over[pc] > 0 or short > 0:
            n = _remove(pc, files, now - KEEP_SEC, busy)
            if n:
                done.removed.append((pc, name, n))
                over[pc] -= n
                short -= n
    return done


def daily_trim(now=None):
    """배치 tick 이 부른다 — 하루 한 번 `trim`. 받기를 멈춘 `Sink` 가 도장을 걷으면 다음 tick 에, `trim` 이 던졌으면 `RETRY_SEC` 뒤에 다시
    한다. 거울이 없으면 아무것도 안 만든다."""
    if not os.path.isdir(root()):
        return None
    now = time.time() if now is None else now
    stamp = os.path.join(root(), _TRIMMED)
    with contextlib.suppress(FileNotFoundError):
        if 0 <= now - os.stat(stamp).st_mtime < TRIM_SEC:
            return None
    with open(stamp, "w"):
        pass
    again = now - TRIM_SEC + RETRY_SEC
    os.utime(stamp, (again, again))             # 던지면 이 도장이 남는다
    done = trim(now)
    with contextlib.suppress(FileNotFoundError):     # 그새 걷힌 도장은 다시 안 세운다
        os.utime(stamp, (now, now))
    return done
