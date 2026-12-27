"""바로 녹음한 생각의 저장소(이슈 #20744). 녹음마다 폴더 하나(`<상태 뿌리>/quick/<id>/`)에 `meta.json`, `text.txt`,
`audio<확장자>` 를 둔다. `meta.json` 을 마지막에 쓰고 마지막에 지운다 — 있으면 다 만든 것이고, 지우다 죽으면 목록에 남아
다시 지울 수 있다.

글이 되기 전의 녹음은 `apprec` 이 들고, 글이 되는 순간 `recdoor.handle_text` 가 `make` 를 부른다. 저절로 지우는 것은 없다.
고치는 일은 모두 `apprec` 의 잠금 안에서 한다 — 지우기와 겹치면 지운 폴더에 다시 쓴다. 글과 이름은 로그와 예외 글에 싣지 않는다."""
import contextlib
import errno
import json
import os
import shutil
import threading
import time

import apprec
import wdhome

QUICK_DIR = os.environ.get("WATCHDOG_QUICK_DIR", wdhome.path("quick"))
ID_RE = apprec.ID_RE
OPUS_RATE = 48000               # Ogg Opus 의 granule 은 녹음한 표본율과 상관없이 늘 이 단위다
_OGG_TAIL = 128 * 1024          # Ogg 쪽 하나는 64KB 를 안 넘는다 — 끝에서 이만큼이면 온전한 쪽이 하나는 든다
_KEYS = frozenset(("id", "at", "secs", "arrived", "made", "phone", "ext", "memos"))
_seen = {}                      # 폴더 → (두 파일의 자국, 항목). `all_items` 가 안 바뀐 것을 다시 안 읽는다
_SEEN_LOCK = threading.Lock()


def _known(rid):
    return isinstance(rid, str) and ID_RE.fullmatch(rid) is not None


def _path(rid, *parts):
    return os.path.join(QUICK_DIR, rid, *parts)


# ── 읽기 ────────────────────────────────────────────────────────────────────


def load_meta(rid):
    """다 만든 것의 메타. 없거나 깨졌으면 None, 그 밖의 읽기 실패는 올린다 — 없다고 답하면 폰이 보낸 것을 새로 받는다."""
    if not _known(rid):
        return None
    try:
        with open(_path(rid, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return None
    if not isinstance(meta, dict) or not _KEYS <= meta.keys() or meta["id"] != rid:
        return None
    return meta


def read_text(rid):
    if not _known(rid):
        return None
    try:
        with open(_path(rid, "text.txt"), encoding="utf-8") as f:
            return f.read()
    except (FileNotFoundError, NotADirectoryError):
        return None


def audio_file(rid):
    """소리의 절대경로. 없으면 None."""
    meta = load_meta(rid)
    if meta is None or meta["ext"] not in apprec.EXTS:
        return None
    path = os.path.abspath(_path(rid, "audio" + meta["ext"]))
    return path if os.path.isfile(path) else None


def _stamp(path):
    try:
        st = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    return st.st_ino, st.st_size, st.st_mtime_ns


def all_items():
    """메타에 `text` 를 더한 것 — 녹음한 시각의 새것부터. 못 읽는 것은 건너뛴다. 안 바뀐 것은 다시 읽지 않는다."""
    try:
        names = os.listdir(QUICK_DIR)
    except FileNotFoundError:
        names = []
    with _SEEN_LOCK:
        now = {}
        for rid in filter(_known, names):
            with contextlib.suppress(OSError, ValueError):
                folder = _path(rid)
                stamp = _stamp(_path(rid, "meta.json")), _stamp(_path(rid, "text.txt"))
                kept = _seen.get(folder)
                if kept is None or kept[0] != stamp:
                    meta = load_meta(rid)
                    if meta is None:
                        continue
                    kept = stamp, dict(meta, text=read_text(rid) or "")
                now[folder] = kept
        _seen.clear()
        _seen.update(now)
        items = [dict(item, memos=[dict(m) for m in item["memos"]]) for _stamp_, item in now.values()]
    return sorted(items, key=lambda i: (i["at"], i["id"]), reverse=True)


# ── 만들기 ──────────────────────────────────────────────────────────────────


def ogg_secs(path):
    """Ogg Opus 의 길이(초) — 마지막 쪽의 granule 로 잰다. Ogg 가 아니거나 못 읽으면 None."""
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"OggS":
                return None
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - _OGG_TAIL))
            tail = f.read()
    except OSError:
        return None
    at = tail.rfind(b"OggS")
    while at >= 0:
        # 머리 14바이트: "OggS", 판(0), 갈래, granule(부호 있는 64비트). -1 은 그 쪽에서 끝난 묶음이 없다는 뜻이다.
        if len(tail) >= at + 14 and tail[at + 4] == 0:
            granule = int.from_bytes(tail[at + 6:at + 14], "little", signed=True)
            if granule >= 0:
                return granule // OPUS_RATE
        at = tail.rfind(b"OggS", 0, at)
    return None


def at_secs(rec):
    """녹음한 시각(초). 폰이 적은 `at` 을 이 PC 의 시간대로 읽고, 비었거나 없는 날짜면 폰에서 온 때다."""
    try:
        return int(time.mktime(time.strptime(rec["at"], "%y%m%d_%H%M%S")))
    except (ValueError, OverflowError):
        return int(rec["created"])


def _write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _write_meta(meta):
    _write(_path(meta["id"], "meta.json"), json.dumps(meta, ensure_ascii=False))


def _put_sound(src, dst):
    """하드링크로 옮긴다(받을 때 이미 `fsync` 했다). 안 되면 베낀다. `src` 는 남긴다."""
    tmp = dst + ".tmp"
    for old in (tmp, dst):          # 같은 파일의 하드링크끼리는 `os.replace` 가 아무 일도 안 해 tmp 가 남는다
        with contextlib.suppress(FileNotFoundError):
            os.remove(old)
    try:
        os.link(src, tmp)
    except OSError:
        with open(src, "rb") as a, open(tmp, "wb") as b:
            shutil.copyfileobj(a, b, 1024 * 1024)
            b.flush()
            os.fsync(b.fileno())
    os.replace(tmp, dst)


def make(rec, text):
    """글이 된 녹음의 폴더를 만들고 `quick/<id>` 를 준다. `apprec.finish` 가 잠금 안에서 부른다. 다 만든 것이 있으면 그대로
    두고, 만들다 만 폴더면 그 위에 다시 만든다. 받은 자리의 소리는 지우지 않는다 — `done` 을 적은 뒤에 수거기가 지운다."""
    rid = rec["id"]
    doc = f"quick/{rid}"
    if load_meta(rid) is not None:
        return doc
    src = apprec.audio_path(rec)
    if src is None:
        raise FileNotFoundError(errno.ENOENT, "받은 소리가 없다")
    os.makedirs(_path(rid), exist_ok=True)
    sound = _path(rid, "audio" + rec["ext"])
    _put_sound(src, sound)
    _write(_path(rid, "text.txt"), text)
    _write_meta({"id": rid, "at": at_secs(rec), "secs": ogg_secs(sound), "arrived": int(rec["created"]),
                 "made": int(time.time()), "phone": rec["phone"], "ext": rec["ext"], "memos": []})
    return doc


# ── 마지막으로 본 때 ────────────────────────────────────────────────────────


def seen_at():
    """「녹음한 생각」 화면을 마지막으로 본 때(초). 본 적이 없으면 0. 관제소에 하나다 — 폰에서 봤으면 데스크톱에서도 본 것이다."""
    try:
        with open(os.path.join(QUICK_DIR, "seen"), encoding="utf-8") as f:
            return int(f.read())
    except (OSError, ValueError):
        return 0


def mark_seen(at):
    """본 때를 적는다. 뒤로 가지 않는다 — 오래 열어 둔 화면의 늦은 표지가 새 화면의 것을 되돌리지 않게."""
    with apprec._lock():
        if at > seen_at():
            os.makedirs(QUICK_DIR, exist_ok=True)
            _write(os.path.join(QUICK_DIR, "seen"), str(int(at)))


# ── 정리한 메모와 지우기 ────────────────────────────────────────────────────


def add_memo(rid, mid, who, now=None):
    """이 녹음을 정리한 메모를 적는다. 이미 적힌 메모면 그대로 둔다. 그 녹음이 없으면 False."""
    if not _known(rid):
        return False
    with apprec._lock():
        meta = load_meta(rid)
        if meta is None:
            return False
        if all(m["mid"] != mid for m in meta["memos"]):
            meta["memos"].append({"mid": mid, "at": int(time.time() if now is None else now), "who": who})
            _write_meta(meta)
        return True


def drop_memo(rid, mid):
    """메모를 못 띄웠거나 지웠을 때 그 줄을 뺀다."""
    if not _known(rid):
        return
    with apprec._lock():
        meta = load_meta(rid)
        left = [m for m in meta["memos"] if m["mid"] != mid] if meta else []
        if meta and len(left) != len(meta["memos"]):
            _write_meta(dict(meta, memos=left))


def _remove(rid):
    """폴더를 지운다. 있었으면 True."""
    try:
        names = os.listdir(_path(rid))
    except (FileNotFoundError, NotADirectoryError):
        return False
    for name in sorted(names, key=lambda n: n == "meta.json"):
        os.remove(_path(rid, name))
    os.rmdir(_path(rid))
    return True


def delete(rid, inbox):
    """사람이 지운다 — 글, 소리, 받은 자리의 소리, 수거기가 `inbox` 에 둔 소리와 전사. 글이 되기 전의 것도 된다. 지운 것이
    있으면 True. 지운 표시를 폴더보다 먼저 적는다(`apprec.forget`) — 거꾸로면 그 사이에 죽었을 때 `done` 인데 글이 없는
    녹음이 되어 폰이 다시 보낸 것을 새로 받는다."""
    return _known(rid) and apprec.forget(rid, inbox, lambda: _remove(rid))
