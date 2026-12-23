"""폰 앱 파일(이슈 #20594 판 5, 설계서 `2026-12-23-mobile-app-p5-20594-design.md` 1·2절) — 팀 서버가 팀원에게 주는 안드로이드 앱.

자리는 트래커 DB 옆의 `app/` 폴더다(폴더 0700, 파일 0600). 새 환경변수 없이 `tracker.DB_PATH` 에서 부를 때마다 계산해 시험과 사본이
저절로 갈린다. 파일은 `<번호>.apk` 와 `release.json` 이고 서버 백업(`state_backup.server_sources`)에는 없다.

- **`release.json`** 의 맨 윗칸은 지금 주는 판이다(`version`·`code`·`sha256`·`bytes`·`at`·`note`). `prev` 는 앞 판의 같은 칸(없으면 null),
  `top` 은 여태 올린 가장 큰 번호다. 셋이 한 파일이라 한 번의 이름 바꾸기로 함께 바뀐다.
- **읽기**(`current`)는 부를 때마다 파일을 읽는다 — 새 판을 올려도 서버를 다시 띄우지 않는다. 못 읽거나 앱 파일의 크기가 다르면 None 이다.
- **쓰기**(`put`·`back`)는 폴더의 `flock` 하나를 처음부터 끝까지 쥔다. 다른 쓰기가 돌고 있으면 기다리지 않고 거절한다. 올리는 앱은 늘 `top`
  보다 커야 하므로 한 번 쓴 파일 이름은 다시 쓰이지 않고, 받는 중인 파일은 지워져도 열어 둔 손잡이로 끝까지 읽힌다.
- **`back` 뒤에도 `top` 은 그대로다** — 거둔 판을 이미 깐 폰은 그보다 큰 번호만 덮어 깔 수 있다. 거둔 판의 파일은 지운다: 되돌리기를 두 번
  쳤을 때 거둔 판이 다시 나가지 않는다.

부르는 것은 서버 머신의 셸 `watchdog-server app …` 뿐이고 웹 화면으로 올리는 길은 없다. 서버는 받은 파일을 실행하지 않는다."""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import unicodedata

import tracker

MAX_BYTES = 200 * 1024 * 1024          # 앱 파일 하나(안전 막이라 설정이 아니다)
PIECE = 1024 * 1024
NOTE_MAX = 200
CODE_MAX = 2 ** 31 - 1                 # 안드로이드 versionCode 는 32비트 정수다
MAGIC = b"PK\x03\x04"                  # APK 는 zip 이다
STATE = "release.json"
VERSION_RE = re.compile(r"[0-9]+(\.[0-9]+){1,3}")
SHA_RE = re.compile(r"[0-9a-f]{64}")
_APK_RE = re.compile(r"[0-9]+\.apk")
_TMP = (".up-", ".release-")           # 받는 중인 파일과 새 release.json — 멎은 쓰기가 남기면 다음 쓰기가 치운다


class Refused(ValueError):
    """올리기나 되돌리기를 거절했다 — 글은 사람이 읽을 까닭 한 줄이다. 지금 주는 판은 그대로다."""


# ── 자리 ──────────────────────────────────────────────────────────────

def app_dir():
    return os.path.join(os.path.dirname(os.path.abspath(tracker.DB_PATH)), "app")


def path_for(code):
    return os.path.join(app_dir(), f"{int(code)}.apk")


def file_name(info):
    """받는 사람의 폰에 남는 이름 — 까는 차례가 「내 파일」에서 이 이름을 찾으라고 한다."""
    return f"watchdog-{info['version']}-{info['code']}.apk"


def state_path():
    return os.path.join(app_dir(), STATE)


# ── 꼴 ────────────────────────────────────────────────────────────────

def _entry(obj):
    """판 하나의 칸을 재어 사전으로 — 꼴이 틀리면 Refused."""
    version, code, sha, note = obj.get("version"), obj.get("code"), obj.get("sha256"), obj.get("note", "")
    if not isinstance(version, str) or VERSION_RE.fullmatch(version) is None:
        raise Refused("버전은 0.4.1 처럼 점으로 나눈 숫자 두 마디에서 네 마디다")
    if isinstance(code, bool) or not isinstance(code, int) or not 1 <= code <= CODE_MAX:
        raise Refused(f"번호는 1 ~ {CODE_MAX} 의 정수다")
    if not isinstance(sha, str) or SHA_RE.fullmatch(sha) is None:
        raise Refused("sha256 은 16진수 소문자 64자다")
    if not isinstance(note, str) or len(note) > NOTE_MAX:
        raise Refused(f"바뀐 것은 {NOTE_MAX}자까지다")
    if any(unicodedata.category(ch) in ("Cc", "Cs", "Zl", "Zp") for ch in note):
        raise Refused("바뀐 것은 한 줄이고 제어 글자를 담지 않는다")
    return {"version": version, "code": code, "sha256": sha, "note": note}


def _saved(obj):
    """`release.json` 에 적힌 판 하나 — `_entry` 에 `bytes`·`at` 을 더한다. 꼴이 틀리면 Refused."""
    if not isinstance(obj, dict):
        raise Refused("판은 JSON 객체다")
    out = _entry(obj)
    n, at = obj.get("bytes"), obj.get("at")
    if isinstance(n, bool) or not isinstance(n, int) or n <= 0 or not isinstance(at, str):
        raise Refused("bytes 나 at 의 꼴이 틀렸다")
    return {**out, "bytes": n, "at": at}


def _whole(entry):
    """그 판의 앱 파일이 적힌 크기 그대로 있나."""
    try:
        st = os.stat(path_for(entry["code"]))
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_size == entry["bytes"]


def _load():
    """`release.json` 의 JSON 객체 — 파일이 없으면 None, JSON 객체가 아니면 ValueError."""
    try:
        with open(state_path(), encoding="utf-8") as f:
            obj = json.load(f)
    except FileNotFoundError:
        return None
    except RecursionError:
        raise ValueError("너무 깊은 JSON") from None
    if not isinstance(obj, dict):              # `null` 이 「올린 적 없음」으로 읽히지 않게
        raise ValueError("JSON 객체가 아니다")
    return obj


# ── 읽기 ──────────────────────────────────────────────────────────────

def current():
    """지금 주는 판 `{version, code, sha256, bytes, at, note, path}` 또는 None(올린 적 없음, `release.json` 을 못 읽음, 앱 파일이 없거나
    크기가 다름)."""
    try:
        entry = _saved(_load())
    except (OSError, ValueError):
        return None
    return {**entry, "path": path_for(entry["code"])} if _whole(entry) else None


def status():
    """`watchdog-server app show` 의 재료 `{"current", "prev", "top", "broken"}`. `broken` 은 `release.json` 이 있는데 지금 줄 판이 없는 것이다."""
    now = current()
    try:
        entry, prev, top = _state()
    except (OSError, Refused):
        return {"current": now, "prev": None, "top": 0, "broken": True}
    return {"current": now, "prev": prev if prev and _whole(prev) else None, "top": top,
            "broken": entry is not None and now is None}


# ── 쓰기 ──────────────────────────────────────────────────────────────

def _state():
    """쓰기가 읽는 상태 `(지금 판 | None, 앞 판 | None, 가장 큰 번호)`. 파일이 있는데 못 읽으면 Refused — 모르는 채 덮으면
    여태 올린 가장 큰 번호를 잃는다."""
    try:
        raw = _load()
        if raw is None:
            return None, None, 0
        entry = _saved(raw)
        prev = _saved(raw["prev"]) if raw.get("prev") is not None else None
        top = raw.get("top", entry["code"])
        if isinstance(top, bool) or not isinstance(top, int):
            raise Refused("top 의 꼴이 틀렸다")
    except ValueError as e:                    # Refused 도 ValueError 다
        raise Refused(f"{state_path()} 을 못 읽는다({e}) — 내용을 보고 고치거나 지운 뒤 다시 한다") from None
    return entry, prev, max(top, entry["code"])


@contextlib.contextmanager
def _lock():
    """폴더를 만들고 쓰기 잠금을 쥔다 — 이미 다른 쓰기가 쥐었으면 Refused."""
    d = app_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)                         # umask 가 깎은 폴더도 0700 으로
    fd = os.open(os.path.join(d, ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("다른 올리기나 되돌리기가 돌고 있다 — 끝난 뒤 다시 한다") from None
        yield
    finally:
        os.close(fd)


def _sweep(*keep):
    """남길 판(`keep`)의 앱 파일만 두고 옛 판과 멎은 쓰기의 부스러기를 지운다. 모르는 이름은 건드리지 않는다. 잠금 안에서 부른다."""
    names = {f"{e['code']}.apk" for e in keep if e}
    for name in os.listdir(app_dir()):
        if name.startswith(_TMP) or (_APK_RE.fullmatch(name) and name not in names):
            try:
                os.remove(os.path.join(app_dir(), name))
            except OSError as e:               # 뒷정리라 쓰기를 무르지 않는다 — 다음 쓰기가 다시 치운다
                print(f"[server] 앱 폴더의 {name} 을 못 지웠다: {e}", file=sys.stderr, flush=True)


def _write_state(entry, prev, top):
    """`release.json` 을 한 번에 갈아 끼운다."""
    fd, tmp = tempfile.mkstemp(prefix=".release-", dir=app_dir())      # mkstemp 는 0600 으로 만든다
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({**entry, "prev": prev, "top": top}, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, state_path())
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def _receive(stream, f, sha):
    """`stream` 을 끝까지 `f` 에 옮긴다 → 바이트 수. 상한, zip 첫 글자, sha256 이 어긋나면 Refused."""
    digest, n, head = hashlib.sha256(), 0, b""
    while True:
        piece = stream.read(PIECE)
        if not piece:
            break
        n += len(piece)
        if n > MAX_BYTES:
            raise Refused(f"앱 파일이 상한({MAX_BYTES // (1024 * 1024)}MB)을 넘는다")
        if len(head) < len(MAGIC):
            head += piece[:len(MAGIC) - len(head)]
            if not MAGIC.startswith(head):
                raise Refused("앱 파일(APK)이 아니다 — zip 으로 시작하지 않는다")
        digest.update(piece)
        f.write(piece)
    if head != MAGIC:
        raise Refused("앱 파일이 비었거나 앱 파일(APK)이 아니다")
    if digest.hexdigest() != sha:
        raise Refused(f"받은 {n}바이트의 sha256 이 다르다 — 오다 끊겼거나 다른 파일이다")
    f.flush()
    os.fsync(f.fileno())
    return n


def put(stream, version, code, sha256, note=""):
    """앱 파일을 `stream`(이진, `read(n)`)에서 받아 지금 판으로 놓는다 → `current()` 꼴. 번호가 여태 올린 가장 큰 번호보다 크지 않거나 꼴·크기·
    sha256 이 어긋나면 Refused 이고 지금 판은 그대로다. 지금 판은 앞 판이 되고 그보다 옛 판은 지운다."""
    entry = _entry({"version": version, "code": code, "sha256": str(sha256).lower(), "note": str(note or "").strip()})
    with _lock():
        old, prev, top = _state()
        if code <= top:
            raise Refused(f"번호 {code} 는 여태 올린 가장 큰 번호 {top} 보다 커야 한다 — 폰은 낮거나 같은 번호로 덮어 깔지 못한다")
        prev = next((e for e in (old, prev) if e and _whole(e)), None)      # 지금 판의 파일이 사라졌으면 그 앞 판을 그대로 남긴다
        _sweep(old, prev)
        fd, tmp = tempfile.mkstemp(prefix=".up-", dir=app_dir())
        try:
            with os.fdopen(fd, "wb") as f:
                entry["bytes"] = _receive(stream, f, entry["sha256"])
            entry["at"] = tracker._now()
            os.replace(tmp, path_for(code))
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(tmp)
            raise
        try:
            _write_state(entry, prev, code)
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(path_for(code))
            raise
        _sweep(entry, prev)
    return {**entry, "path": path_for(code)}


def back():
    """앞 판을 다시 준다 → `current()` 꼴. 앞 판이 없으면 Refused. 거둔 판은 지우고 가장 큰 번호(`top`)는 그대로 둔다."""
    with _lock():
        _old, prev, top = _state()
        if prev is None or not _whole(prev):
            raise Refused("되돌릴 앞 판이 없다")
        _write_state(prev, None, top)
        _sweep(prev)
    return {**prev, "path": path_for(prev["code"])}
