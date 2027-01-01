"""찍은 사진 묶음의 저장소(이슈 #20792, 설계서 3.1 절) — 묶음을 읽고 쓰는 자리는 여기 하나다. 설정은 읽지 않는다(`until` 은 0 으로
두고 짝짓는 쪽이 채운다). 사진 속 글과 파일 이름은 로그에 쓰지 않는다.

`photos/<id>/` 에는 다 받은 묶음(`photo.json`, `<n>.jpg`, `<n>.md`)만 산다. 받는 중인 것은 `photo-in/<id>/` 에 있다 — 받는 동안 크기가
바뀌는 파일이 백업 트리에 있으면 그날 백업이 통째로 실패한다. 지운 묶음은 `photo-in/<id>.gone` 표시가 남아 다시 받지 않는다."""
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time

import apprec
import imgcap
import issue_file

ROOT = None
IN_ROOT = None

ID_RE = re.compile(r"[0-9a-f]{32}")
Refused = apprec.Refused

SHOT_MAX = 20                           # 묶음 하나의 장수
SIZE_MAX = 10 * 1024 * 1024             # 줄여 온 사진 한 장
HEIC_MAX = 20 * 1024 * 1024             # HEIC 원본 한 장
DAY_MAX = 200                           # 하루 사진
PART_MAX = 4 * 1024 * 1024              # 조각 하나
EDGE = 3000                             # 긴 변
SMALL_EDGE = 640                        # 화면의 작은 자리(카드, 머리의 물음)에 싣는 판의 긴 변
TITLE_MAX = 40
RECEIVING_DAYS = 7                      # 이만큼 안 움직인 받던 것을 지운다
GONE_DAYS = 14                          # 지운 표시
ORPHAN_DAYS = 1                         # `photo.json` 없는 폴더와 옮기다 남은 것

WANTS = ("meeting", "memo")
SRCS = ("app", "share", "file")
UNREAD = "[[못 읽음]]"
_GUESS_RE = re.compile(r"\[\[\?([^\[\]\n]+)\]\]")
_AT_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
_AT_FORM = "%Y-%m-%dT%H:%M:%S"
_KEYS = frozenset(("id", "at", "state", "shots"))

_RLOCK = threading.RLock()
_held = False


def root():
    if ROOT:
        return ROOT
    import wdhome
    return os.environ.get("WATCHDOG_PHOTOS_DIR") or wdhome.path("photos")


def in_root():
    if IN_ROOT:
        return IN_ROOT
    import wdhome
    return os.environ.get("WATCHDOG_PHOTO_IN_DIR") or wdhome.path("photo-in")


@contextlib.contextmanager
def locked():
    """묶음을 고치는 잠금. 스레드와 프로세스를 모두 세우고 같은 스레드는 다시 들어간다(`picks.locked` 와 같은 꼴) — 5분 일이 콘솔
    밖에서 돈다. 잠금 파일은 백업 트리 밖(`photo-in`)에 둔다."""
    global _held
    with _RLOCK:
        if _held:
            yield
            return
        os.makedirs(in_root(), exist_ok=True)
        fd = os.open(os.path.join(in_root(), ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            _held = True
            try:
                yield
            finally:
                _held = False
        finally:
            os.close(fd)


# ── 읽고 쓰기 ───────────────────────────────────────────────────────────────


def _known(pid):
    return isinstance(pid, str) and ID_RE.fullmatch(pid) is not None


def _names(top):
    try:
        return sorted(os.listdir(top))
    except FileNotFoundError:
        return []


def _read(top, pid):
    """`<top>/<pid>/photo.json`. 없거나 꼴이 깨졌으면 None. 그 밖의 `OSError`(EMFILE, EIO)는 올린다 — 「없음」으로 읽으면 받던 것을
    처음부터 다시 만들거나 치운다."""
    try:
        with open(os.path.join(top, pid, "photo.json"), encoding="utf-8") as f:
            rec = json.load(f)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return None
    if not isinstance(rec, dict) or not _KEYS <= rec.keys() or rec["id"] != pid or not isinstance(rec["shots"], list):
        return None
    return rec


def _missing(path):
    """`path` 가 없는 것이 확실한가. 못 물어본 것(EIO 따위)은 `OSError` 로 올린다."""
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    return False


def _write_file(path, data):
    """임시 파일에 다 쓰고 디스크에 내린 뒤 바꿔 끼운다 — 폰은 다 받았다는 답을 들으면 제 사진을 지울 수 있다."""
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _write_json(path, obj):
    _write_file(path, json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def _write(folder, rec):
    _write_json(os.path.join(folder, "photo.json"), rec)


def _sync(path):
    """파일이나 폴더 하나를 디스크에 내린다."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno not in (errno.EINVAL, errno.ENOTSUP):    # 폴더를 못 내리는 파일시스템이다
            raise
    finally:
        os.close(fd)


def _stamp(ts):
    return time.strftime(_AT_FORM, time.localtime(ts))


def _when(at, now):
    """보낸 쪽이 말한 때. 꼴이 아니거나 앞날이면 받은 때다."""
    if isinstance(at, str) and _AT_RE.fullmatch(at) and at <= _stamp(now):
        with contextlib.suppress(ValueError):
            time.strptime(at, _AT_FORM)
            return at
    return _stamp(now)


# ── 거절 ───────────────────────────────────────────────────────────────────


def _bad():
    return Refused(400, "input", "보낸 값이 맞지 않는다")


def _unknown():
    return Refused(404, "photo", "모르는 사진 묶음이다")


def _many():
    return Refused(413, "many", f"사진은 한 번에 {SHOT_MAX}장까지 받는다")


def _big():
    return Refused(413, "big", "사진이 너무 크다")


def _offset(got):
    return Refused(409, "offset", "이어 보낼 자리가 다르다", got=got)


def _mark_path(pid):
    return os.path.join(in_root(), pid + ".gone")


def _gone(pid):
    return not _missing(_mark_path(pid))


def _alive(pid):
    if not _known(pid):
        raise _bad()
    if _gone(pid):
        raise Refused(410, "gone", "지운 사진 묶음이다")


def _today(day, skip):
    """`day` 에 받기 시작한 장수 — 받던 것, 다 받은 것, 지운 것까지. `skip` 묶음은 뺀다."""
    seen = {}
    for top in (root(), in_root()):
        for name in _names(top):
            if _known(name) and name != skip and name not in seen:
                with contextlib.suppress(OSError):
                    rec = _read(top, name)
                    if rec:
                        seen[name] = (str(rec.get("came", ""))[:10], len(rec["shots"]))
    for name in _names(in_root()):
        pid = name.removesuffix(".gone")
        if pid != name and pid != skip and pid not in seen:
            with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
                with open(os.path.join(in_root(), name), encoding="utf-8") as f:
                    mark = json.load(f)
                seen[pid] = (str(mark["came"])[:10], int(mark["shots"]))
    return sum(count for came, count in seen.values() if came == day)


def _day_room(pid, count, now):
    if _today(_stamp(now)[:10], pid) + count > DAY_MAX:
        raise Refused(429, "day", f"오늘 받을 수 있는 사진 {DAY_MAX}장을 다 받았다")


def _room(size):
    if shutil.disk_usage(in_root()).free < size + apprec.DISK_SPARE:
        raise Refused(507, "disk", "PC 의 디스크가 가득 찼다.")


# ── 받기 ───────────────────────────────────────────────────────────────────


def _blank(pid, at, src, phone, want, to, now):
    """새 묶음의 `photo.json`. `came` 은 받기 시작한 때다(하루 장수를 센다) — `at` 은 찍은 때라 지난 날일 수 있다."""
    return {"v": 1, "id": pid, "at": at, "from": src, "phone": phone, "state": "receiving", "shots": [], "want": want,
            "until": 0, "to": to, "from_to": "", "no": [], "sum": [], "why": "", "told": 0, "run": {}, "came": _stamp(now)}


def _shot(n, at, size):
    return {"n": n, "at": at, "size": size, "read": "wait", "edited": ""}


def _find(rec, n):
    return next((s for s in rec["shots"] if s["n"] == n), None)


def _meeting_ok(to):
    return isinstance(to, str) and (to == "" or apprec.MID_RE.match(to) is not None)


def _length(path):
    try:
        return os.path.getsize(path)
    except FileNotFoundError:
        return 0


def _accept(n, data):
    """받은 사진 한 장 → 둘 JPEG 바이트. JPEG 와 HEIC 만 받는다. HEIC 는 여기서 바꾸고 긴 변이 `EDGE` 를 넘으면 줄인다(못 줄이면
    그대로 둔다). 몇 초가 걸릴 수 있어 잠금 밖에서 부른다."""
    import sessionchat
    kind = sessionchat.sniff(data)
    broken = Refused(415, "shot", f"사진 {n} 은 그림이 아니거나 깨져 읽지 못한다", n=n)
    if kind not in ("jpeg", "heif"):
        raise broken if kind is None else Refused(415, "shot", f"사진 {n}은 JPEG 가 아니다", n=n)
    if len(data) > (HEIC_MAX if kind == "heif" else SIZE_MAX):
        raise _big()
    if kind == "heif":
        out = sessionchat.heif_to_jpeg(data)
        if out is None:
            why = ("이 PC 에는 HEIC 를 바꾸는 도구(ffmpeg 나 heif-convert)가 없어 받지 못한다"
                   if not sessionchat.heif_tools() else "HEIC 를 JPEG 로 바꾸지 못했다")
            raise Refused(415, "heic", f"사진 {n}: {why}", n=n)
        data = out
    os.makedirs(in_root(), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".shrink-", dir=in_root()) as d:
        src, dst = os.path.join(d, "in"), os.path.join(d, "out")
        with open(src, "wb") as f:
            f.write(data)
        got = imgcap.info(src)
        if got is None:
            raise broken
        if max(got[1:3]) > EDGE and imgcap.shrink(src, dst, EDGE):
            with open(dst, "rb") as f:
                data = f.read()
    if len(data) > SIZE_MAX:            # HEIC 를 바꾸고 줄인 것도 한 장의 크기를 넘지 못한다
        raise _big()
    return data


def _stand(rec):
    """받던 폴더를 다 받은 자리로 옮긴다. 잠금을 쥔 채로만 부른다. 중간에 죽으면 `state` 가 `ready` 인 폴더가 `photo-in` 에 남고 다음
    `new`·`part`·`commit`·`prune` 이 마저 옮긴다."""
    pid = rec["id"]
    src, dst = os.path.join(in_root(), pid), os.path.join(root(), pid)
    had = load(pid)
    if had:
        shutil.rmtree(src)
        return had
    rec["state"] = "ready"
    _write(src, rec)
    _sync(src)
    os.makedirs(root(), exist_ok=True)
    if os.path.exists(dst):             # 읽지 못하는 것이 자리를 차지했다 — 사람이 고친 글이 있을 수 있어 비켜 둔다
        os.rename(dst, os.path.join(root(), f".broken-{pid}-{time.time_ns()}"))
    try:
        os.rename(src, dst)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        tmp = os.path.join(root(), ".in-" + pid)
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(src, tmp)
        for name in os.listdir(tmp):
            _sync(os.path.join(tmp, name))
        _sync(tmp)
        os.rename(tmp, dst)
        _sync(root())
        shutil.rmtree(src)
    _sync(root())
    return rec


def _full(folder, rec):
    """바이트가 다 왔는데 아직 안 받아들인 첫 사진 → `(n, 바이트)`. 없으면 None."""
    for shot in rec["shots"]:
        part_path = os.path.join(folder, f"{shot['n']}.part")
        if not os.path.exists(os.path.join(folder, f"{shot['n']}.jpg")) and _length(part_path) >= shot["size"]:
            with open(part_path, "rb") as f:
                return shot["n"], f.read()
    return None


def _finish(pid):
    """앱이 보내는 묶음에서 바이트가 다 온 사진을 받아들이고, 다 모였으면 세운다 → 지금 기록. 못 읽는 사진은 받은 것을 버려 다시
    받는다. 잠금을 쥐지 않고 부른다 — 바꾸고 줄이는 동안 다른 요청이 서지 않게 사진마다 잠금을 놓는다. 그 사이에 지워졌으면 410 이고,
    다른 요청이 같은 사진을 먼저 받아들였거나 조각이 달라졌으면 그대로 두고 다시 본다."""
    folder = os.path.join(in_root(), pid)

    def current():
        _alive(pid)
        rec = load(pid) or _read(in_root(), pid)
        if rec is None:
            raise _unknown()
        return rec

    while True:
        with locked():
            rec = current()
            if rec["state"] == "ready":
                return load(pid) or _stand(rec)
            full = _full(folder, rec)
            if full is None:
                done = all(os.path.exists(os.path.join(folder, f"{s['n']}.jpg")) for s in rec["shots"])
                return _stand(rec) if done and rec.get("from") == "app" else rec
        n, data = full
        out = refused = None
        try:
            out = _accept(n, data)
        except Refused as e:
            refused = e
        with locked():
            rec = current()
            if rec["state"] == "ready" or _full(folder, rec) != full:
                continue
            part_path = os.path.join(folder, f"{n}.part")
            if refused:
                os.remove(part_path)
                raise refused
            _write_file(os.path.join(folder, f"{n}.jpg"), out)
            os.remove(part_path)


def _checked(body):
    """앱이 말한 묶음 → `(want, to, shots)`."""
    if not isinstance(body, dict):
        raise _bad()
    want, to, shots = body.get("want"), body.get("to", ""), body.get("shots")
    if want not in WANTS or not _meeting_ok(to) or not isinstance(shots, list) or not shots:
        raise _bad()
    if len(shots) > SHOT_MAX:
        raise _many()
    seen = set()
    for s in shots:
        if not isinstance(s, dict):
            raise _bad()
        n, size = s.get("n"), s.get("size")
        if type(n) is not int or type(size) is not int or not 1 <= n <= SHOT_MAX or size < 1 or n in seen:
            raise _bad()
        if size > SIZE_MAX:
            raise _big()
        seen.add(n)
    return want, to, shots


def new(pid, body, phone=0, now=None):
    """앱이 묶음을 연다. 다시 불러도 같은 묶음이고 받은 바이트는 남는다 — 받는 중에 어떤 사진의 크기가 다르게 오면 그 사진만 처음부터
    받는다. 다 받은 묶음이면 `state` 가 `ready` 인 그것을 준다."""
    _alive(pid)
    want, to, shots = _checked(body)
    now = time.time() if now is None else now
    with locked():
        _alive(pid)
        rec = load(pid)
        if rec:
            return rec
        folder = os.path.join(in_root(), pid)
        rec = _read(in_root(), pid)
        if rec and rec["state"] == "ready":
            return _stand(rec)
        old = {s["n"]: s for s in rec["shots"]} if rec else {}
        fresh, keep = [], set()
        for s in shots:
            had = old.get(s["n"])
            if had and had["size"] == s["size"]:
                keep.add(s["n"])
                fresh.append(had)
            else:
                fresh.append(_shot(s["n"], _when(s.get("at"), now), s["size"]))
        if rec is None or keep != set(old) or len(fresh) != len(old):
            _day_room(pid, len(fresh), now)
            _room(sum(s["size"] for s in fresh if s["n"] not in keep))
            os.makedirs(folder, exist_ok=True)
            for n in range(1, SHOT_MAX + 1):
                if n not in keep:
                    for ext in (".part", ".jpg"):
                        with contextlib.suppress(FileNotFoundError):
                            os.remove(os.path.join(folder, f"{n}{ext}"))
            if rec is None:
                rec = _blank(pid, _when(body.get("at"), now), "app", phone, want, to, now)
            rec["shots"] = sorted(fresh, key=lambda s: s["n"])
            _write(folder, rec)
        else:
            os.utime(os.path.join(folder, "photo.json"))        # 다시 부르는 것도 움직인 것이다
    return _finish(pid)


def part(pid, n, off, data):
    """앱이 사진 `n` 의 조각을 `off` 자리에 잇는다 → 그 사진의 받은 바이트. 자리가 어긋나면(이미 다 받은 것 포함) 409 `offset` 이고
    `got` 부터 이어 보낸다. 마지막 사진이 다 오면 묶음이 선다."""
    if len(data) > PART_MAX:
        raise _big()
    with locked():
        _alive(pid)
        done = load(pid)
        rec = done or _read(in_root(), pid)
        shot = _find(rec, n) if rec else None
        if shot is None:
            raise _unknown()
        if done:
            raise _offset(shot["size"])
        if rec["state"] == "ready":
            _stand(rec)
            raise _offset(shot["size"])
        folder = os.path.join(in_root(), pid)
        path = os.path.join(folder, f"{n}.part")
        length = _length(path)
        full = os.path.exists(os.path.join(folder, f"{n}.jpg")) or length >= shot["size"]
        if not full:
            if off != length:
                raise _offset(length)
            if not data or off + len(data) > shot["size"]:
                raise _bad()
            with open(path, "r+b" if length else "wb") as f:
                f.seek(off)
                f.write(data)
            if off + len(data) < shot["size"]:
                return off + len(data)
    _finish(pid)                        # 이미 다 찬 사진도 마치기 전에 죽었을 수 있다
    if full:
        raise _offset(shot["size"])
    return shot["size"]


def put(pid, n, data, at=""):
    """브라우저가 사진 한 장을 통째로 올린다. 순서는 상관없고 같은 `n` 을 다시 올리면 덮는다. 묶음은 `commit` 때 선다."""
    _alive(pid)
    if type(n) is not int or n < 1 or not data:
        raise _bad()
    if n > SHOT_MAX:
        raise _many()

    def open_set():
        _alive(pid)
        if load(pid):
            raise Refused(409, "late", "이미 다 받은 묶음이다")

    with locked():
        open_set()
    data = _accept(n, data)         # 바꾸고 줄이는 데 몇 초가 걸릴 수 있어 잠금 밖이다
    now = time.time()
    with locked():
        open_set()
        rec = _read(in_root(), pid) or _blank(pid, "", "file", 0, "memo", "", now)
        shots = [s for s in rec["shots"] if s["n"] != n]
        _day_room(pid, len(shots) + 1, now)
        _room(len(data))
        folder = os.path.join(in_root(), pid)
        os.makedirs(folder, exist_ok=True)
        _write_file(os.path.join(folder, f"{n}.jpg"), data)
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(folder, f"{n}.part"))
        rec["shots"] = sorted(shots + [_shot(n, _when(at, now), len(data))], key=lambda s: s["n"])
        rec["at"] = min(s["at"] for s in rec["shots"])
        _write(folder, rec)


def commit(pid, *, want, to="", src):
    """브라우저가 올린 것으로 묶음을 세운다 → 다 받은 기록. 1 번부터 가장 큰 번호까지 빠진 사진이 있으면 409 `missing` 이다. 이미
    선 묶음이면 그 기록 그대로다(다시 눌러도 바뀌지 않는다)."""
    _alive(pid)
    if want not in WANTS or src not in SRCS or not _meeting_ok(to):
        raise _bad()
    with locked():
        _alive(pid)
        rec = load(pid)
        if rec:
            return rec
        rec = _read(in_root(), pid)
        if rec is None or not rec["shots"]:
            raise _unknown()
        if rec["state"] == "ready":
            return _stand(rec)
        folder = os.path.join(in_root(), pid)
        have = {s["n"] for s in rec["shots"] if os.path.exists(os.path.join(folder, f"{s['n']}.jpg"))}
        for n in range(1, max(s["n"] for s in rec["shots"]) + 1):
            if n not in have:
                raise Refused(409, "missing", f"사진 {n} 이 아직 오지 않았다", n=n)
        rec.update({"want": want, "to": to, "from": src})
        return _stand(rec)


def got(pid):
    """`{"state": "receiving|ready|gone|none", "got": {"1": 바이트}}`."""
    if not _known(pid):
        return {"state": "none", "got": {}}
    with locked():
        if os.path.exists(_mark_path(pid)):
            return {"state": "gone", "got": {}}
        rec = load(pid)
        if rec:
            return {"state": "ready", "got": {str(s["n"]): s["size"] for s in rec["shots"]}}
        rec = _read(in_root(), pid)
        if rec is None:
            return {"state": "none", "got": {}}
        folder = os.path.join(in_root(), pid)
        return {"state": "receiving",
                "got": {str(s["n"]): s["size"] if os.path.exists(os.path.join(folder, f"{s['n']}.jpg"))
                        else _length(os.path.join(folder, f"{s['n']}.part")) for s in rec["shots"]}}


# ── 다 받은 묶음 ────────────────────────────────────────────────────────────


def load(pid):
    """다 받은 묶음의 `photo.json`. 받는 중이거나 없거나 깨졌거나 지운 것이면 None."""
    if not _known(pid) or _gone(pid):
        return None
    rec = _read(root(), pid)
    return rec if rec and rec["state"] == "ready" else None


def all_sets():
    """다 받은 묶음, `at` 새것부터."""
    recs = []
    for name in _names(root()):
        try:
            rec = load(name)
        except OSError as e:            # 하나를 못 읽어도 나머지는 보인다
            print(f"[photos] 묶음을 못 읽었다: {type(e).__name__}", file=sys.stderr, flush=True)
            continue
        if rec:
            recs.append(rec)
    return sorted(recs, key=lambda r: (r["at"], r["id"]), reverse=True)


def update(pid, fn):
    """잠금 안에서 `fn(rec)` 로 고치고 쓴다. `fn` 이 False 를 주면 안 쓴다. 다 받은 묶음이 없으면 None."""
    with locked():
        rec = load(pid)
        if rec is not None and fn(rec) is not False:
            _write(os.path.join(root(), pid), rec)
        return rec


def shot_path(pid, n):
    rec = load(pid)
    if rec is None or _find(rec, n) is None:
        return None
    path = os.path.join(root(), pid, f"{n}.jpg")
    return path if os.path.isfile(path) else None


def small_path(pid, n):
    """사진 `n` 의 작은 판(긴 변 `SMALL_EDGE`) `<묶음>/small/<n>.jpg` — 처음 청할 때 만든다. 이미 작거나 못 줄이면 원본 자리이고, 그런
    사진이 없으면 None. 옆 자리에서 만들어 잠금 안에서 옮긴다 — 만드는 사이에 지운 묶음의 폴더가 도로 서면 지운 사진이 남는다.
    다 받은 사진은 안 바뀌어 만든 것을 그대로 쓴다. 폴더 이름은 백업이 빼는 것이다(`state_backup`)."""
    src = shot_path(pid, n)
    if src is None:
        return None
    dst = os.path.join(root(), pid, issue_file.SMALL_DIR, f"{n}.jpg")
    if os.path.isfile(dst):
        return dst
    try:
        with tempfile.TemporaryDirectory(prefix=".in-", dir=root()) as d:      # 남으면 `prune` 이 치운다
            made = os.path.join(d, "small.jpg")
            if imgcap.shrink(src, made, SMALL_EDGE):
                with locked():
                    if shot_path(pid, n):
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        os.replace(made, dst)
                        return dst
    except OSError as e:        # 작은 판이 없어도 원본이 있다
        print(f"[photos] 작은 판을 못 만들었다: {type(e).__name__}", file=sys.stderr, flush=True)
    return shot_path(pid, n)


def _text_path(pid, n):
    return os.path.join(root(), pid, f"{n}.md")


def text(pid, n):
    """사진 `n` 의 옮긴 글. 없으면 빈 글."""
    if shot_path(pid, n) is None:
        return ""
    try:
        with open(_text_path(pid, n), encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def sum_of(words):
    """글의 지문 — 화면이 고치기 시작한 글을 저장할 때 되보낸다. NUL 은 화면이 글을 읽으며 버려 빼고 잰다."""
    return hashlib.sha1(words.replace("\0", "").encode("utf-8", "replace")).hexdigest()[:16]


def save_text(pid, n, words, was=""):
    """사람이 고친 글을 적는다 → 고친 기록. 그런 사진이 없으면 None. `was` 는 고치기 시작한 글의 `sum_of` 다 — 그새 화면에 보일 글(글이
    되기 전이면 빈 글)이 달라졌으면 409 `changed` 다. 지금 글이 적으려는 글과 같으면 잃을 것이 없어 받는다. `was` 가 비면 견주지 않는다."""
    words = words.replace("\r\n", "\n").replace("\r", "\n")

    def fix(rec):
        _write_file(_text_path(pid, n), words.encode("utf-8", "replace"))
        _find(rec, n).update(read="done", edited=_stamp(time.time()))

    with locked():
        if not shot_path(pid, n):
            return None
        now = text(pid, n) if _find(load(pid), n)["read"] == "done" else ""
        if was and now != words and was != sum_of(now):
            raise Refused(409, "changed", "그새 글이 바뀌었다")
        return update(pid, fix)


def marks(words):
    """(못 읽은 곳, 헷갈린 곳) 수. 보드에 원래 적힌 `(?)` 나 `[못 읽음]` 은 여느 글자다."""
    return words.count(UNREAD), len(_GUESS_RE.findall(words))


def plain(words):
    """표식을 사람이 읽는 꼴로 푼 글 — `(못 읽음)` 과 `낱말(?)`. 관제소 밖의 자리(이슈 글, 검색)에 건넨다."""
    return _GUESS_RE.sub(r"\1(?)", words.replace(UNREAD, "(못 읽음)"))


def words_of(rec):
    """묶음의 글을 사진 차례로 이은 것(`plain`). 글이 된 것이 없으면 빈 글."""
    return "\n\n".join(filter(None, (plain(text(rec["id"], s["n"])).strip() for s in rec["shots"])))


def title(rec):
    """첫 글의 첫 줄(표식을 벗기고 40자). 글이 없으면 찍은 때와 장수."""
    for shot in rec["shots"]:
        for line in text(rec["id"], shot["n"]).splitlines():
            plain = " ".join(_GUESS_RE.sub(r"\1", line.replace(UNREAD, " ")).split())
            if plain:
                return plain[:TITLE_MAX].rstrip()
    return f"{rec['at'][11:16]} 에 찍은 사진 {len(rec['shots'])}장"


# ── 지우고 치우기 ───────────────────────────────────────────────────────────


def _purge(pid):
    """지운 묶음의 폴더를 두 뿌리에서 지운다(비켜 둔 것까지) → 남은 것이 없나."""
    stood, aside = os.path.join(root(), pid), os.path.join(root(), ".del-" + pid)
    if os.path.isdir(stood):
        shutil.rmtree(aside, ignore_errors=True)
        with contextlib.suppress(OSError):          # 이름을 먼저 바꿔 반쯤 지운 묶음이 목록에 안 선다
            os.rename(stood, aside)
    paths = [stood, aside, os.path.join(in_root(), pid), os.path.join(root(), ".in-" + pid)]
    paths += [os.path.join(root(), n) for n in _names(root()) if n.startswith(f".broken-{pid}-")]
    for path in paths:
        shutil.rmtree(path, ignore_errors=True)
    return all(_missing(path) for path in paths)


def drop(pid):
    """묶음을 받던 것까지 지우고 지운 표시를 남긴다. 표시를 먼저 적는다 — 그 뒤에 죽거나 못 지워도 그 묶음은 없는 것이고 남은 폴더는
    `prune` 이 지운다."""
    if not _known(pid):
        return
    with locked():
        rec = None
        for top in (root(), in_root()):
            with contextlib.suppress(OSError):      # 못 읽어도 지운다
                rec = rec or _read(top, pid)
        if rec or _missing(_mark_path(pid)):
            _write_json(_mark_path(pid), {"came": rec.get("came", "") if rec else "",
                                          "shots": len(rec["shots"]) if rec else 0})
        _purge(pid)


def _idle(path, now):
    """폴더나 그 안의 파일이 마지막으로 바뀐 지 몇 초인가."""
    times = [os.path.getmtime(path)]
    if os.path.isdir(path):
        times += [os.path.getmtime(os.path.join(path, name)) for name in os.listdir(path)]
    return now - max(times)


def prune(now):
    """7일 안 움직인 받던 것, 하루 지난 `photo.json` 없는 폴더, 14일 지난 지운 표시를 지운다. 다 받고 못 옮긴 것은 옮긴다. 지운 묶음의
    남은 폴더는 세우지 않고 지우고, 다 지워지기 전에는 표시를 두고 본다. 다 받은 묶음은 `photo.json` 이 깨졌어도 두고 본다. 못 읽은
    것은 건드리지 않는다. `now` 는 epoch 초."""
    day = 86400

    def failed(e):                      # 하나가 안 돼도 나머지는 치운다
        print(f"[photos] 못 치웠다: {type(e).__name__}", file=sys.stderr, flush=True)

    with locked():
        for name in _names(in_root()):
            pid = name.removesuffix(".gone")
            if pid == name or not _known(pid):
                continue
            path = os.path.join(in_root(), name)
            try:
                if _purge(pid) and _idle(path, now) > GONE_DAYS * day:
                    os.remove(path)
            except OSError as e:
                failed(e)
        for name in _names(in_root()):
            path = os.path.join(in_root(), name)
            try:
                if not os.path.isdir(path) or (_known(name) and _gone(name)):
                    continue
                rec = _read(in_root(), name) if _known(name) else None
                if rec and rec["state"] == "ready":
                    _stand(rec)
                    continue
                has_json = not _missing(os.path.join(path, "photo.json"))
                if _idle(path, now) > (RECEIVING_DAYS if has_json else ORPHAN_DAYS) * day:
                    shutil.rmtree(path)
            except OSError as e:
                failed(e)
        for name in _names(root()):
            path = os.path.join(root(), name)
            try:
                left = name.startswith((".in-", ".del-"))
                orphan = _known(name) and _missing(os.path.join(path, "photo.json"))
                if (left or orphan) and os.path.isdir(path) and _idle(path, now) > ORPHAN_DAYS * day:
                    shutil.rmtree(path, ignore_errors=True)
            except OSError as e:
                failed(e)
