"""사람이 화면에 넣은 비밀값의 보관 자리(이슈 #20726, 설계서 5절).

값은 DB 에 넣지 않고 메모리 디스크의 0700 폴더에 둔다 — PC 를 다시 켜면 사라지고 백업·사본 PC·팀 서버가
가져가지 않는다. 콘솔과 `bin/secret-run`(다른 프로세스)이 함께 쓰므로 읽고 고치는 일은 폴더의 `.lock` 안에서 한다.

값 하나는 `<slot>.a`(임의 바이트) · `<slot>.b`(값 XOR a) · `<slot>.json`(시각·시한·쓴 기록)이다. 둘로 나누는 것은
암호화가 아니라 파일 하나를 열었을 때 값이 기록에 남지 않게 하는 장치다. json 을 마지막에 쓰고 먼저 지운다 —
**json 이 없으면 없는 값이다.**

거절 글과 예외에는 값이나 그 일부, 길이를 싣지 않는다. 표준 라이브러리와 `wdhome` 만 쓴다.
"""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
import time

import wdhome

DIR_ENV = "WATCHDOG_SECRET_DIR"
# 설정으로 빼지 않는다 — 풀면 긴 값이 오래 남는다.
MIN_BYTES, MAX_BYTES, MAX_SEC = 4, 8192, 7 * 86400
KEEP_SEC = {"once": MAX_SEC, "1h": 3600, "8h": 28800, "24h": 86400, "close": MAX_SEC}
_USES = 50
_SLOT = re.compile(r"[0-9a-f]{32}")
_PIECE = re.compile(r"([0-9a-f]{32})\.(a|b|json)(\.[0-9a-f]+\.tmp)?")
_WORK = re.compile(r"run-(\d+)-.*")


def root(db_path):
    """값 폴더. 관제소마다(상태 뿌리와 DB 자리) 따로 둔다 — 사본 콘솔은 같은 계정이라, 같이 쓰면 사본의
    지우기가 운영 값을 지운다. 시험은 `DIR_ENV` 없이 부르면 진다(진짜 폴더에 닿지 않게)."""
    env = os.environ.get(DIR_ENV)
    if env:
        return env
    if wdhome.in_pytest():
        raise wdhome.LiveStateInTest(
            f"시험 안에서 {DIR_ENV} 없이 비밀값 폴더를 찾았다 — 루트 conftest.py 와 함께 돌려라. 이슈 #20726")
    return _place(db_path)


def _place(db_path):
    """환경변수가 없을 때의 자리 — 글자만 만든다."""
    who = os.path.realpath(wdhome.root()) + "\n" + os.path.realpath(db_path)
    key = hashlib.sha256(os.fsencode(who)).hexdigest()[:12]
    run = os.environ.get("XDG_RUNTIME_DIR")
    if run and _private(run):
        return os.path.join(run, "watchdog-secret", key)
    return os.path.join(wdhome.path("secret-in"), key)


def _private(d):
    try:
        st = os.stat(d)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and stat.S_IMODE(st.st_mode) == 0o700


def clean(raw):
    """화면에서 받은 글을 저장할 값으로 — CRLF·CR 은 LF. 여러 줄이면 끝을 LF 하나로, 한 줄이면 끝 줄바꿈을 뗀다."""
    s = raw.replace("\r\n", "\n").replace("\r", "\n")
    body = s.rstrip("\n")
    s = body + "\n" if "\n" in body else body
    try:
        b = s.encode("utf-8")
    except UnicodeEncodeError:
        b = None
    # except 밖에서 던진다 — 안에서 던지면 값을 든 예외가 `__context__` 로 따라간다.
    if b is None:
        raise ValueError("값에 UTF-8 로 적을 수 없는 글자가 있다")
    if b"\0" in b:
        raise ValueError("값에 NUL 글자를 넣을 수 없다")
    if not MIN_BYTES <= len(b) <= MAX_BYTES:
        raise ValueError(f"값은 {MIN_BYTES}바이트 이상 {MAX_BYTES}바이트 이하여야 한다")
    return s


def new_slot():
    return secrets.token_hex(16)


def _file(folder, slot, ext):
    if not _SLOT.fullmatch(slot):
        raise ValueError("값 파일 이름 꼴이 아니다")
    return os.path.join(folder, f"{slot}.{ext}")


def _ensure(folder):
    parent = os.path.dirname(folder)
    os.makedirs(os.path.dirname(parent), exist_ok=True)
    with contextlib.suppress(FileExistsError):
        os.mkdir(parent, 0o700)
        os.chmod(parent, 0o700)       # 만들 때만 — 있던 폴더의 권한은 남의 것이다
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        if not stat.S_ISDIR(os.lstat(folder).st_mode):
            raise OSError(f"비밀값 폴더가 폴더가 아니다: {folder}") from None
    os.chmod(folder, 0o700)


@contextlib.contextmanager
def _locked(folder):
    fd = os.open(os.path.join(folder, ".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _write(path, data):
    tmp = f"{path}.{secrets.token_hex(4)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(fd, 0o600)
            f.write(data)
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(tmp)


def _read(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
        return f.read()


def _remove(folder, slot):
    """json 부터 지운다 — 중간에 끊겨도 없는 값으로 읽힌다."""
    found = False
    for ext in ("json", "a", "b"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(_file(folder, slot, ext))
            found = True
    return found


def _meta(folder, slot, now):
    """잠금 안에서 — 산 값의 기록. 없거나 시한이 지났거나 끊긴 것이면 조각을 지우고 None."""
    try:
        meta = json.loads(_read(_file(folder, slot, "json")))
        if now < meta["until"]:
            return meta
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass
    _remove(folder, slot)
    return None


def put(root, slot, value, keep, now=None):
    """`clean` 을 지난 값을 둔다. 같은 자리에 다시 넣으면 새 값이다(쓴 기록도 새로)."""
    if keep not in KEEP_SEC:
        raise ValueError("지우는 때가 정해진 값이 아니다")
    now = time.time() if now is None else now
    data = value.encode("utf-8")
    pad = secrets.token_bytes(len(data))
    meta = {"at": now, "until": now + KEEP_SEC[keep], "keep": keep, "uses": []}
    paths = [_file(root, slot, ext) for ext in ("a", "b", "json")]
    _ensure(root)
    with _locked(root):
        _remove(root, slot)
        _write(paths[0], pad)
        _write(paths[1], bytes(x ^ y for x, y in zip(data, pad)))
        _write(paths[2], json.dumps(meta).encode())
    return meta


def info(root, slot, now=None):
    if not os.path.isdir(root):
        return None
    with _locked(root):
        return _meta(root, slot, time.time() if now is None else now)


def take(root, slot, cmd, now=None):
    """값을 낸다. 쓴 기록에는 `cmd` 의 첫 낱말만 남긴다 — 인자에는 값이 섞일 수 있다."""
    if not os.path.isdir(root):
        return None
    now = time.time() if now is None else now
    with _locked(root):
        meta = _meta(root, slot, now)
        if meta is None:
            return None
        try:
            pad, mix = _read(_file(root, slot, "a")), _read(_file(root, slot, "b"))
        except FileNotFoundError:
            pad, mix = b"", None
        if mix is None or len(pad) != len(mix):
            _remove(root, slot)
            return None
        try:
            value = bytes(x ^ y for x, y in zip(pad, mix)).decode("utf-8")
        except UnicodeDecodeError:
            value = None               # 예외는 값 전체를 `.object` 에 싣는다 — 여기서 끝낸다
        if value is None:
            _remove(root, slot)
            return None
        meta["uses"] = (meta["uses"] + [{"at": now, "cmd": (cmd.split() or [""])[0]}])[-_USES:]
        if meta["keep"] == "once":
            _remove(root, slot)
        else:
            _write(_file(root, slot, "json"), json.dumps(meta).encode())
    return value


def drop(root, slot):
    if not os.path.isdir(root):
        return False
    with _locked(root):
        return _remove(root, slot)


def slots(root):
    """값이 있는 자리들(시한은 `info` 가 본다). json 없이 남은 조각은 여기서 지운다 — 쓰다 끊긴 것이
    다시 켤 때까지 남지 않게."""
    if not os.path.isdir(root):
        return []
    with _locked(root):
        found = [(m.group(1), m.group(2), m.group(3), n) for n in os.listdir(root) if (m := _PIECE.fullmatch(n))]
        live = {s for s, ext, tmp, _ in found if ext == "json" and not tmp}
        for slot, _, tmp, name in found:
            if tmp or slot not in live:
                with contextlib.suppress(FileNotFoundError):
                    os.remove(os.path.join(root, name))
    return sorted(live)


def workdir(root):
    """`secret-run` 이 명령이 도는 동안만 쓰는 파일의 자리. 이름의 pid 로 `sweep_work` 가 주인을 본다. 만들기 전에 앞서 강제로
    끊긴 것이 남긴 자리를 치운다 — tick 은 관제소 PC 에서만 돌아 작업자 PC 에는 달리 치우는 것이 없다."""
    _ensure(root)
    sweep_work(root)
    return tempfile.mkdtemp(prefix=f"run-{os.getpid()}-", dir=root)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def sweep_work(root):
    """주인이 죽었거나 최장 보관보다 오래된 `run-*` 를 지운다 — 강제로 끊긴 `secret-run` 은 제 파일을 못 지우고,
    pid 가 다시 쓰이면 산 것으로 보인다."""
    if not os.path.isdir(root):
        return 0
    n = 0
    for name in os.listdir(root):
        m = _WORK.fullmatch(name)
        if not m:
            continue
        path = os.path.join(root, name)
        with contextlib.suppress(OSError):
            if not _alive(int(m.group(1))) or os.lstat(path).st_mtime < time.time() - MAX_SEC:
                shutil.rmtree(path)
                n += 1
    return n
