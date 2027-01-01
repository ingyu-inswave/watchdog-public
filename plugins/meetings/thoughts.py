"""바로 녹음한 생각의 저장소(이슈 #20744). 녹음마다 폴더 하나(`<상태 뿌리>/quick/<id>/`)에 `meta.json`, `text.txt`,
`audio<확장자>` 를 둔다. `meta.json` 을 마지막에 쓰고 마지막에 지운다 — 있으면 다 만든 것이고, 지우다 죽으면 목록에 남아
다시 지울 수 있다. 다 받고 아직 글이 아닌 녹음은 소리만 여기 있다(`hold`, 백업에 들게).

글이 되기 전의 녹음은 `apprec` 이 들고, 글이 되는 순간 `recdoor.handle_text` 가 `make` 를 부른다. 저절로 지우는 것은 이슈가 된 녹음뿐이다(`ideamake`) — 통화는 사람만 지운다.
고치는 일은 모두 `apprec` 의 잠금 안에서 한다 — 지우기와 겹치면 지운 폴더에 다시 쓴다. 글과 이름은 로그와 예외 글에 싣지 않는다.

아이디어 통화가 남긴 항목(이슈 #20896, `ideacall`)은 같은 폴더에 소리 없이 산다(`ext` 가 빈 글). 지우면 그 id 를 `gone` 에 적는다 —
아직 통화 표에 남은 것을 다시 옮길 때 되살아나지 않게."""
import contextlib
import errno
import fcntl
import json
import os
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
SAID = {"me": "나: ", "call": "상대: "}      # 통화 항목의 `text.txt` 줄머리 — 누가 한 말인가(이슈 #20896)
FINDS_MAX, FIND_LEN = 60, 120   # 통화 하나가 남기는 찾은 것의 수와 제목 길이
GONE_MAX = 200                  # 지운 통화 항목의 id 를 이만큼 기억한다 — 다시 옮기기는 끝난 직후와 콘솔이 다시 뜬 때뿐이다


def _known(rid):
    return isinstance(rid, str) and ID_RE.fullmatch(rid) is not None


def _path(rid, *parts):
    return os.path.join(QUICK_DIR, rid, *parts)


@contextlib.contextmanager
def material_lock():
    """재료 잠금 — 녹음을 재료로 잡는 쪽(정리, 고르기, 재정리)은 재료를 읽어 적을 때까지, 지우는 쪽(`thoughtclean.wipe`)은 재고 지울 때까지 쥔다. 5분 일이
    다른 프로세스라 파일이다. 세션을 띄우는 동안은 안 쥐고, 겹쳐 잡으면 멈춘다. 차례는 `ideabatch` 의 머리에 있다."""
    os.makedirs(QUICK_DIR, exist_ok=True)
    with open(os.path.join(QUICK_DIR, "material.lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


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


def is_call(meta):
    """통화가 남긴 항목인가 — 소리가 없고 글이 두 사람 말이다(이슈 #20896)."""
    return meta.get("kind") == "call"


def turns(text):
    """통화 항목의 글을 `[("me"|"call", 말)]` 로 푼다. 머리말 없는 줄(사람이 손으로 나눈 것)은 앞 사람의 말에 잇는다."""
    out = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        who = next((w for w, head in SAID.items() if line.startswith(head)), None)
        if who:
            out.append((who, line[len(SAID[who]):].strip()))
        elif out:
            out[-1] = (out[-1][0], f"{out[-1][1]} {line.strip()}")
    return out


def audio_file(rid):
    """소리의 절대경로. 없으면 None."""
    meta = load_meta(rid)
    if meta is None or meta["ext"] not in apprec.EXTS:
        return None
    path = os.path.abspath(_path(rid, "audio" + meta["ext"]))
    return path if os.path.isfile(path) else None


def held_sound(rid):
    """`meta.json` 이 없어도(`hold` 가 둔 것) 폴더에 든 소리의 자리. 없으면 None."""
    if not _known(rid):
        return None
    paths = (_path(rid, "audio" + ext) for ext in apprec.EXTS)
    return next((p for p in paths if os.path.isfile(p)), None)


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


def hold(rec):
    """글이 되기 전의 소리를 백업에 드는 이 폴더에 먼저 둔다(`apprec.hold`). 둬 있으면 True."""
    return apprec.hold(rec, QUICK_DIR)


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
    apprec.put_sound(src, sound)
    _write(_path(rid, "text.txt"), text)
    _write_meta({"id": rid, "at": at_secs(rec), "secs": ogg_secs(sound), "arrived": int(rec["created"]),
                 "made": int(time.time()), "phone": rec["phone"], "ext": rec["ext"], "memos": []})
    return doc


# ── 통화가 남긴 것 ──────────────────────────────────────────────────────────


def _gone_ids():
    try:
        with open(os.path.join(QUICK_DIR, "gone"), encoding="utf-8") as f:
            return f.read().split()
    except FileNotFoundError:
        return []


def _mine(text):
    """사람이 말한 글자 수 — 정리를 띄울 만큼 말했나를 이것으로 잰다."""
    return sum(len(said) for who, said in turns(text) if who == "me")


def _finds(rows):
    """통화하는 동안 찾은 것의 제목 `[{"title", "href"}]` — 같은 것은 하나로, `FINDS_MAX` 까지. 정리의 재료에 한 줄씩 들어 빈칸을 모은다."""
    out = {}
    for row in rows or ():
        title = " ".join(str(row.get("title") or "").split())[:FIND_LEN]
        if title:
            out.setdefault(row.get("href") or title, {"title": title, "href": str(row.get("href") or "")})
    return list(out.values())[:FINDS_MAX]


def make_call(rid, call, text):
    """끝난 통화 하나를 소리 없는 항목으로 만들고 그 rid 를 준다. 다 만든 것이 있으면 그대로 두고, 사람이 지운 것이면 만들지 않고 빈 글이다.
    `call` 의 칸은 `plugin_registry.PROVIDER_SLOTS["idea_call"]` 에 있다."""
    with apprec._lock():
        if load_meta(rid) is not None:
            return rid
        if rid in _gone_ids():
            return ""
        os.makedirs(_path(rid), exist_ok=True)
        _write(_path(rid, "text.txt"), text)
        now = int(time.time())
        _write_meta({"id": rid, "at": int(call["at"]), "secs": int(call["secs"]), "arrived": now, "made": now, "phone": call["device"],
                     "ext": "", "memos": [], "kind": "call", "name": call["name"], "mine": _mine(text), "why": call["why"],
                     **{k: True for k in ("unread", "whole") if call.get(k)}, **({"from": call["seed"]} if call.get("seed") else {}),
                     **({"finds": finds} if (finds := _finds(call.get("finds"))) else {})})
    return rid


def amend_call(rid, text, whole=False):
    """통화 항목의 글을 바꾼다. 없거나 통화가 아니거나 이미 정리에 들었으면 False — 정리가 읽은 글과 남은 글이 갈리지 않게.
    `whole` 은 방의 기억에서 온 글이다. 그렇게 적은 항목은 다시 켜진 콘솔이 표에서 읽은 덜 적힌 줄로 안 바뀐다."""
    if not _known(rid):
        return False
    with apprec._lock():
        meta = load_meta(rid)
        if meta is None or not is_call(meta) or meta["memos"] or (meta.get("whole") and not whole):
            return False
        _write(_path(rid, "text.txt"), text)
        _write_meta(dict(meta, mine=_mine(text), **({"whole": True} if whole else {})))
        return True


def untidied(rid, say):
    """통화를 정리하지 못한 까닭 한 줄을 적는다 — 못 띄운 정리는 메모를 안 남기니, 적지 않으면 쪽이 「정리하지 않고 남겼다」고 말한다. 메모가 서면 안 읽는다."""
    with apprec._lock():
        meta = load_meta(rid)
        if meta is not None and is_call(meta):
            _write_meta(dict(meta, untidied=say))


def unread(rid):
    """읽을 계정을 몰라 저절로 정리하지 않았다고 적는다. 쪽이 그 까닭을 말한다."""
    with apprec._lock():
        meta = load_meta(rid)
        if meta is not None and is_call(meta):
            _write_meta(dict(meta, unread=True))


def one_call(memo):
    """메모가 통화 하나의 것이면 그 rid, 아니면 빈 글 — 그 메모는 끝난 통화의 쪽에서 읽는다. 재료가 그 통화뿐이거나, 그 통화가 이어 온 것과 합친
    메모(`talk`, `ideafrom.widen`)다."""
    recs = memo.get("recs") or ()
    rid = memo.get("talk") or (recs[0] if len(recs) == 1 and not memo.get("units") and memo.get("calls") else "")
    meta = load_meta(rid) if rid else None
    return rid if meta is not None and is_call(meta) else ""


def was_call(rid):
    """지운 것이 통화였나."""
    return rid in _gone_ids()


def said_text(meta, said):
    """오간 말을 복사할 글 — 줄 머리는 「나:」와 통화 쪽의 이름이다(이름이 비었으면 「통화:」). `said` 는 `turns` 의 답."""
    return "\n".join(f"{'나' if who == 'me' else meta.get('name') or '통화'}: {words}" for who, words in said)


# ── 마지막으로 본 때 ────────────────────────────────────────────────────────


def seen_at():
    """「아이디어」 화면을 마지막으로 본 때(초). 본 적이 없으면 0. 관제소에 하나다 — 폰에서 봤으면 데스크톱에서도 본 것이다."""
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


def remove(rid):
    """이 녹음의 폴더를 지운다. 있었으면 True. `apprec._lock` 을 쥔 채로 부른다."""
    return _known(rid) and _remove(rid)


def _unhold(rid):
    """`hold` 가 둔 소리만 있는 폴더를 지운다. 글이 된 것(`meta.json` 이 있다)은 두고 본다."""
    if load_meta(rid) is None:
        _remove(rid)


def _drop(rid):
    """사람이 지운 것의 폴더를 지운다. 통화 항목은 지운 표시를 먼저 적는다 — 녹음이 아니라 `apprec` 에 표시가 안 남는다."""
    meta = load_meta(rid)
    if meta is not None and is_call(meta):
        _write(os.path.join(QUICK_DIR, "gone"), "".join(f"{r}\n" for r in [*_gone_ids(), rid][-GONE_MAX:]))
    return _remove(rid)


def delete(rid, inbox):
    """사람이 지운다 — 글, 소리, 받은 자리의 소리, 수거기가 `inbox` 에 둔 소리와 전사. 글이 되기 전의 것도 된다. 지운 것이
    있으면 True. 지운 표시를 폴더보다 먼저 적는다(`apprec.forget`) — 거꾸로면 그 사이에 죽었을 때 `done` 인데 글이 없는
    녹음이 되어 폰이 다시 보낸 것을 새로 받는다. 글이 되기 전의 것은 `hold` 가 둔 소리부터 지운다."""
    return _known(rid) and apprec.forget(rid, inbox, lambda: _unhold(rid), lambda: _drop(rid))
