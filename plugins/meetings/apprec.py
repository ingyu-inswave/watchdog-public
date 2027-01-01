"""폰 앱이 보낸 녹음의 저장소(이슈 #20594). 녹음마다 폴더 하나(`<뿌리>/<id>/`)다 — `rec.json` 과, 받는 중이면
`audio.part`, 다 받았으면 `audio<확장자>`.

콘솔(스레드)과 수거기(`spk/audio_ingest.py`, venv 프로세스)가 같이 쓴다. 그래서 표준 라이브러리만 쓰고, 고치는
일은 모두 `<뿌리>/.lock` 을 `flock` 으로 짧게 쥐고 한다. 큰 파일의 해시와 `fsync` 는 잠금 밖에서 한다.

저장하는 `state` 는 `receiving`·`queued`·`text`·`done`·`failed`·`deleted`, 저장하는 `why` 는 `repeat`·`empty` 뿐이다.
`deleted` 는 사람이 지운 표시다 — 같은 녹음의 Syncthing 사본이 글로 되살아나지 않게 시각과 크기만 남긴다. 그것을 보는 곳은
수거기와 하루 수 셈, 정리뿐이고(`all_recs(deleted=True)`), 나머지에는 없는 녹음이다(`load` 가 None).

`quick` 은 폰의 「바로 녹음」이다(이슈 #20744). 글과 소리는 `thoughts` 의 폴더로 가고, 지운 표시는 영영 남아 폰이 같은 것을
다시 보내도 새로 받지 않는다. 같은 소리를 회의록·메모로 다시 보내면 그 종류가 되고(`turn`, 이슈 #20742), 거꾸로는 없다.

`join`(묶음 열쇠, 16자리 hex)과 `joined`(그 묶음을 끝낸 때, epoch 초)는 「하나로 받기」(이슈 #20811)의 칸이고 묶인 녹음에만 있다.
`joined` 가 없으면 아직 나머지를 기다리는 묶음이다. `secs` 는 콘솔이 잰 소리 길이다(0 은 못 쟀다).
`told` 는 이어진 녹음 알림을 보낼지 끝까지 봤다는 표시다(`joinroute.arrived`)."""
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import time
import unicodedata

# venv 수거기와 시험이 자리를 준다. 없으면 `WATCHDOG_APP_REC_DIR`, 그것도 없으면 관제소 상태 뿌리 아래다. 이 환경변수와 inbox 의
# `WATCHDOG_AUDIO_INBOX_DIR` 은 콘솔(`root`·`recdoor.inbox_dir`)과 수거기(`spk/audio_ingest.py`·`audiofind.py`)가 똑같이
# 읽어야 한다 — 어긋나면 폴더만 돌린 사본 콘솔이 운영의 녹음을 보고 지운다.
ROOT = None

PART_MAX = 4 * 1024 * 1024              # 조각 하나
SIZE_MAX = 500 * 1024 * 1024            # 파일 하나
DAY_MAX = 100                           # 하루 새 녹음
QUICK_DAY_MAX = 300                     # 하루 새 바로 녹음 — 위와 따로 센다
TRY_MAX = 5                             # 글로 옮기기를 시도하는 수
DISK_SPARE = 2 * 1024 ** 3              # 받고도 남아야 하는 빈 자리
# 같은 녹음으로 치는 크기 차이 — 폰에서 이름을 바꾸면 파일 속 제목 칸이 다시 써진다. 큰 쪽의 2% 까지이고 이 둘 사이로 자른다.
SIZE_SLACK_MIN, SIZE_SLACK = 1024, 64 * 1024
EXTS = (".m4a", ".wav", ".mp3", ".ogg")
INBOX_NAME = "spk-audio-inbox"          # 상태 뿌리 아래의 기본 이름 — 화자 식별이 소리를 찾는 자리(`audiofind.py`)

NAME_MAX_BYTES = 200
TITLE_MAX = 120
RECEIVING_DAYS = 14                     # 이만큼 조각이 안 오면 받던 것을 지운다
DONE_DAYS = 90                          # 글이 된 것과 지운 표시
WAIT_S = 6 * 3600                       # 하나로 받기로 한 녹음이 이만큼 그대로면 온 것만으로 정리한다

KINDS = ("meeting", "memo")             # 사람이 바꿀 수 있는 종류(`rec/kind`)
SRCS = ("call", "voice", "share")
QUICK = "quick"                         # 바로 녹음의 종류이자 출처 — 늘 함께다. `turn` 으로 나갈 뿐 들어오는 길은 없고 `rec/kind` 로는 못 바꾼다
HELD = ("queued", "text", "failed")     # 다 받았고 아직 글이 아니다(`hold`)
ID_RE = re.compile(r"[0-9a-f]{32}")
SHA_RE = re.compile(r"[0-9a-f]{64}")
AT_RE = re.compile(r"\d{6}_\d{6}")
# `spk/audio_ingest.py` 의 `AUTO_TS` 와 같은 꼴이다(그 모듈은 venv 전용이라 import 하지 않는다).
AUTO_TS = re.compile(r"(?<!\d)(?:\d{8}|\d{6})_\d{6}(?!\d)")
DOC_SOURCE = "app"                      # 앱 녹음으로 만든 회의록·메모의 `source`
MID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}(-[a-z0-9-]+)?\Z")      # `meetings.ID_RE` 와 같다

_KEYS = frozenset(("id", "sha256", "size", "name", "title", "kind", "src", "at", "ext", "phone",
                   "created", "updated", "state", "got", "tries", "why", "doc"))


class Refused(Exception):
    """받지 않는다. `code` 는 HTTP, `word` 는 계약의 낱말, `extra` 는 답에 함께 싣는 칸이다."""

    def __init__(self, code, word, message, **extra):
        super().__init__(message)
        self.code, self.word, self.message, self.extra = code, word, message, extra


def _bad():
    return Refused(400, "input", "보낸 값이 맞지 않습니다")


def _unknown():
    return Refused(404, "rec", "모르는 녹음입니다")


def kind_fixed():
    return Refused(409, "busy", "바로 녹음한 것은 종류를 바꿀 수 없습니다")


def _offset(got):
    return Refused(409, "offset", "이어 보낼 자리가 다릅니다", got=got)


def disk_full(err):
    """디스크가 차서 난 실패인가. 도구가 제 예외로 싸서 올린 것까지 본다."""
    seen = set()
    while err is not None and id(err) not in seen:
        if isinstance(err, OSError) and err.errno in (errno.ENOSPC, errno.EDQUOT):
            return True
        seen.add(id(err))
        err = err.__cause__ or err.__context__
    return False


# ── 자리와 읽고 쓰기 ────────────────────────────────────────────────────────


def root():
    if ROOT:
        return ROOT
    import wdhome
    return os.environ.get("WATCHDOG_APP_REC_DIR") or wdhome.path("app-rec")


def _known_shape(rid):
    return isinstance(rid, str) and ID_RE.fullmatch(rid) is not None


def _path(rid, *parts):
    return os.path.join(root(), rid, *parts)


@contextlib.contextmanager
def _lock():
    """스레드와 프로세스를 모두 세운다(호출마다 새로 연 fd). 겹쳐 잡지 마라 — 스스로 막힌다."""
    os.makedirs(root(), exist_ok=True)
    fd = os.open(os.path.join(root(), ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _read(rid):
    """`rec.json` 그대로 — 지운 표시까지."""
    if not _known_shape(rid):
        return None
    try:
        with open(_path(rid, "rec.json"), encoding="utf-8") as f:
            rec = json.load(f)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return None
    if not isinstance(rec, dict) or not _KEYS <= rec.keys() or rec["id"] != rid:
        return None
    return rec


def load(rid):
    """녹음 하나. id 꼴이 아니거나 `rec.json` 이 없거나 깨졌거나 사람이 지웠으면 None. 그 밖의 읽기 실패(EIO·EACCES)는
    올린다 — 없다고 답하면 `new` 가 받은 소리를 지운다."""
    rec = _read(rid)
    return None if rec is None or rec["state"] == "deleted" else rec


def all_recs(deleted=False):
    """만든 차례. 읽지 못하는 것은 건너뛴다. `deleted` 면 지운 표시도 준다."""
    try:
        names = os.listdir(root())
    except FileNotFoundError:
        return []
    recs = []
    for name in names:
        with contextlib.suppress(OSError):      # 하나를 못 읽어도 수거기는 나머지를 본다
            rec = _read(name) if deleted else load(name)
            if rec is not None:
                recs.append(rec)
    return sorted(recs, key=lambda r: (r["created"], r["id"]))


def unread(now=None):
    """받는 중일 수 있는데 못 읽는 녹음이 있나 — `rec.json` 이 있는데 깨졌거나 안 읽힌다. 폰 원본 정리가 그 주기를 거른다.
    `RECEIVING_DAYS` 넘게 안 바뀐 것은 세지 않는다 — 받는 중이었어도 버려졌을 나이이고, `prune` 은 못 읽는 것을 안 치워(받은 소리를
    말없이 지우지 않는다) 깨진 하나가 정리를 영영 막게 된다. 목록을 못 읽으면 OSError 를 올린다."""
    now = time.time() if now is None else now
    try:
        names = os.listdir(root())
    except FileNotFoundError:
        return False
    for rid in filter(_known_shape, names):
        try:
            if now - os.stat(_path(rid, "rec.json")).st_mtime <= RECEIVING_DAYS * 86400 and _read(rid) is None:
                return True
        except (FileNotFoundError, NotADirectoryError):
            continue                            # 막 여는 중이거나 그새 지웠다
        except OSError:
            return True
    return False


def _save(rec, now=None):
    """잠금을 쥔 채로만 부른다. 회의록이 아니게 된 녹음은 여기서 묶음에서 빠진다 — 종류를 바꾸는 길이 여럿이다."""
    if rec["kind"] != "meeting":
        rec.pop("join", None)
        rec.pop("joined", None)
    rec["updated"] = time.time() if now is None else now
    tmp = _path(rec["id"], "rec.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, _path(rec["id"], "rec.json"))


def _settle(rid):
    """그 녹음 폴더의 이름들까지 디스크에 내린다. 파일만 내리면 전원이 나갔을 때 이름 바꾸기가 되돌려질 수 있는데, 폰은 다 받았다는
    답을 듣고 제 파일을 지워 다시 보낼 것이 없다."""
    for path in (_path(rid), root()):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        except OSError as e:
            if e.errno not in (errno.EINVAL, errno.ENOTSUP):        # 폴더를 못 내리는 파일시스템이다
                raise
        finally:
            os.close(fd)


def update(rid, **fields):
    """잠그고 고친다. 모르는 id 면 None."""
    if not _known_shape(rid):
        return None
    with _lock():
        rec = load(rid)
        if rec is None:
            return None
        rec.update(fields)
        _save(rec)
        return rec


def update_if(rid, states, still=False, **fields):
    """저장한 상태가 `states` 가운데 하나일 때만 고친다. 고쳤으면 녹음, 아니면 None. 콘솔과 수거기가 서로 앞서 적은
    상태를 덮지 않게 한다. `still` 이면 나아간 것이 아니라 `updated` 를 새로 적지 않는다(`waiting_until`)."""
    if not _known_shape(rid):
        return None
    with _lock():
        rec = load(rid)
        if rec is None or rec["state"] not in states:
            return None
        rec.update(fields)
        _save(rec, rec["updated"] if still else None)
        return rec


def touch(rid):
    """글로 옮기는 일이 나아가고 있다고 적는다(`updated`) — 긴 전사가 도는 동안은 다른 칸이 안 바뀌어, 기다리는 묶음(`waiting_until`)이
    멎은 것으로 읽는다. 옮기는 중이 아니면 두고 본다."""
    return update_if(rid, ("text",))


def finish(rid, make):
    """글이 된 녹음을 마친다. `make(rec)` 가 준 `meetings/<mid>`·`memos/<mid>`·`quick/<id>` 를 `doc` 으로 적고 `done` 으로 바꾼다.
    `make` 는 **잠금 안에서** 돈다 — 종류를 바꾸는 요청이나 겹친 같은 요청이 그 사이에 끼지 못한다. 그래서 `make` 는 짧아야 하고
    이 모듈의 고치는 함수를 부르면 안 된다. `queued`·`text` 가 아니면 `make` 를 부르지 않고 지금 녹음을 준다. 모르는 id 면 None."""
    if not _known_shape(rid):
        return None
    with _lock():
        rec = load(rid)
        if rec is not None and rec["state"] in ("queued", "text"):
            doc = make(rec)
            rec.update(state="done", why="", doc=doc,
                       kind={"memos": "memo", QUICK: QUICK}.get(doc.partition("/")[0], "meeting"))
            _save(rec)
        return rec


def drop_audio(rid):
    """더 쓰지 않는 소리를 지운다 — `done` 이거나 말소리가 없던 것만. 지웠으면 True. 그새 처음부터 다시 하게 된
    녹음(`restart`)의 소리는 지우지 않는다."""
    if not _known_shape(rid):
        return False
    with _lock():
        rec = load(rid)
        path = audio_path(rec) if rec else None
        if path is None or not (rec["state"] == "done" or (rec["state"], rec["why"]) == ("failed", "empty")):
            return False
        os.remove(path)
        return True


def audio_path(rec):
    """다 받은 소리의 자리. 받는 중이거나 지웠으면 None."""
    if not _known_shape(rec["id"]) or rec["ext"] not in EXTS:
        return None
    path = _path(rec["id"], "audio" + rec["ext"])
    return path if os.path.isfile(path) else None


def put_sound(src, dst):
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


def hold(rec, folder):
    """다 받고 아직 글이 아닌 바로 녹음의 소리를 `folder/<id>/audio<확장자>` 에도 둔다(`folder` 는 `thoughts.QUICK_DIR`).
    둬 있으면 True. 폰은 다 받았다는 답에 제 파일을 지우는데 받는 자리는 야간 백업에 안 든다 — 받는 중인 파일이 복사
    도중 크기가 바뀌면 그날 백업이 통째로 실패해 그 자리를 백업에 넣지 않는다. `meta.json` 은 안 만들어 목록에는 안 선다.
    못 해도 던지지 않는다(폰에 줄 답과 수거는 그대로 간다). `_lock` 을 쥔 채로 부르지 않는다. `thoughts` 가 아니라 여기
    있는 것은 수거기의 venv 가 `thoughts` 를 못 싣기 때문이다."""
    if rec["kind"] != QUICK or rec["state"] not in HELD:
        return False
    try:
        with _lock():                   # 그새 지웠거나 글이 됐을 수 있다
            rec = load(rec["id"])
            src = audio_path(rec) if rec and rec["kind"] == QUICK and rec["state"] in HELD else None
            if src is None:
                return False
            dst = os.path.join(folder, rec["id"], "audio" + rec["ext"])
            if not os.path.isfile(dst):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                put_sound(src, dst)
            return True
    except OSError as e:
        print(f"[apprec] 바로 녹음의 소리를 백업 자리에 못 둠 {type(e).__name__}", file=sys.stderr)
        return False


# ── 하나로 받을 묶음(이슈 #20811) ───────────────────────────────────────────


def open_group(rec):
    """아직 안 끝난 묶음의 열쇠, 없으면 `""`."""
    return "" if rec.get("joined") else rec.get("join") or ""


def group(rids):
    """녹음들을 한 묶음으로 → 열쇠. 이미 안 끝난 묶음에 든 것이 있으면 새로 만들지 않고 거기 넣는다(둘이면 하나로 모은다). 끝난
    묶음의 것은 새 묶음으로 옮긴다."""
    rids = list(dict.fromkeys(rids))
    with _lock():
        recs = {rid: load(rid) for rid in rids if _known_shape(rid)}
        if len(recs) != len(rids) or None in recs.values():
            raise _unknown()
        if any(r["kind"] != "meeting" for r in recs.values()):
            raise Refused(409, "busy", "회의록이 될 녹음만 하나로 받습니다")
        had = list(dict.fromkeys(filter(None, map(open_group, recs.values()))))
        if had:
            recs.update((r["id"], r) for r in all_recs() if open_group(r) in had)
        if len(recs) < 2:
            raise _bad()
        gid = had[0] if had else secrets.token_hex(8)
        for rec in recs.values():
            if open_group(rec) != gid:
                rec.pop("joined", None)
                rec["join"] = gid
                _save(rec)
        return gid


def ungroup(gid):
    """안 끝난 묶음을 풀고 푼 녹음들을 준다. 끝난 것은 그대로다 — 빠진 녹음을 거기서 안다. 푼 때의 상태를 줘야 한다 — 따로 읽으면 그 틈에
    글이 된 녹음의 정리를 아무도 안 띄운다."""
    with _lock():
        out = [r for r in all_recs() if gid and open_group(r) == gid]
        for rec in out:
            rec.pop("join")
            _save(rec)
        return out


def grouped(gid):
    """묶음의 녹음들, 만든 차례. 끝난 묶음의 것도 준다. 지운 것은 없다."""
    return [r for r in all_recs() if gid and r.get("join") == gid]


def close_group(rids):
    """이 녹음들의 묶음을 끝냈다고 적는다. 그 사이에 들어온 녹음은 부르는 쪽이 못 본 것이라 여기 없고, 그것만 남아 기다린다."""
    with _lock():
        for rec in map(load, rids):
            if rec is not None and open_group(rec):
                rec["joined"] = int(time.time())
                _save(rec)


def waiting_until(recs):
    """이때까지 달라지는 것이 없으면 온 것만으로 정리한다(epoch 초) — 묶은 때가 아니라 마지막으로 나아간 때에서 센다."""
    return max((r["updated"] for r in recs), default=0.0) + WAIT_S


# ── 받기 ────────────────────────────────────────────────────────────────────


def _clean(text):
    """제어 문자와 짝 없는 서로게이트를 뺀다(서로게이트는 UTF-8 로 못 쓴다)."""
    return "".join(c for c in text if unicodedata.category(c) not in ("Cc", "Cs"))


def _clean_name(name):
    base = re.split(r"[/\\]", _clean(name))[-1].strip().lstrip(". ")
    stem, ext = os.path.splitext(base)
    if ext.lower() not in EXTS:
        raise Refused(415, "type", ".m4a .wav .mp3 .ogg 파일만 받습니다")
    room = NAME_MAX_BYTES - len(ext.encode("utf-8"))
    return stem.encode("utf-8")[:room].decode("utf-8", "ignore") + ext


def checked(body):
    """`new` 의 본문을 재고 저장할 칸만 돌려준다."""
    if not isinstance(body, dict):
        raise _bad()
    sha, size, name = body.get("sha256"), body.get("size"), body.get("name")
    title, at = body.get("title", ""), body.get("at", "")
    kind, src = body.get("kind"), body.get("src")
    if not all(isinstance(v, str) for v in (sha, name, title, at, kind, src)):
        raise _bad()
    if (not SHA_RE.fullmatch(sha) or type(size) is not int or size < 1
            or kind not in KINDS + (QUICK,) or src not in SRCS + (QUICK,) or (kind == QUICK) != (src == QUICK)
            or (at and not AT_RE.fullmatch(at))):
        raise _bad()
    if size > SIZE_MAX:
        raise Refused(413, "size", "파일이 500MB 를 넘습니다")
    name = _clean_name(name)
    title = _clean(" ".join(title.split()))[:TITLE_MAX].strip()
    return {"id": sha[:32], "sha256": sha, "size": size, "name": name, "title": title,
            "kind": kind, "src": src, "at": at, "ext": os.path.splitext(name)[1].lower()}


def _room(size):
    if shutil.disk_usage(root()).free < size + DISK_SPARE:
        raise Refused(507, "disk", "관제소의 남은 자리가 모자랍니다")


def _day(ts):
    return time.localtime(ts)[:3]


def _reset(rec):
    """처음부터 다시. 잠금을 쥔 채로만 부른다."""
    has = audio_path(rec) is not None
    rec.update(tries=0, why="", doc="", state="queued" if has else "receiving",
               got=rec["size"] if has else 0)
    _save(rec)


def restart(rid):
    """`failed` 이거나 만든 글이 지워진 `done` 을 처음부터 다시 하게 한다(글이 지워졌는지는 부르는 쪽이 잰다).
    그 밖의 상태는 그대로 돌려준다. 모르는 id 면 None."""
    if not _known_shape(rid):
        return None
    with _lock():
        rec = load(rid)
        if rec is not None and rec["state"] in ("failed", "done"):
            _reset(rec)
        return rec


def set_kind(rid, kind):
    """글이 안 된 녹음(`receiving`·`queued`·`text`·`failed`)의 종류를 바꾼다. 상태는 잠근 채 다시 본다. `failed` 는 다시 할 때
    새 종류로 돈다. `done` 은 글을 옮겨야 해서 여기서 안 한다(`recdoor.convert`)."""
    if not _known_shape(rid):
        raise _unknown()
    with _lock():
        rec = load(rid)
        if rec is None:
            raise _unknown()
        if rec["kind"] == QUICK:
            raise kind_fixed()
        if rec["state"] not in ("receiving", "queued", "text", "failed"):
            raise Refused(409, "busy", "지금은 종류를 바꿀 수 없습니다")
        rec["kind"] = kind
        _save(rec)
        return rec


def turn(rid, fields, sound, drop):
    """바로 녹음을 `fields`(`checked`)의 종류로 바꾼다 — 아이디어를 회의록·메모로(이슈 #20742). 그 녹음, 없으면 None. 받는 중이
    아니면 처음부터 다시 옮긴다: 아이디어의 글은 시각과 말한 사람이 빠져 회의록이 못 된다. `name` 은 둔다 — `inbox_name` 이 거기서
    나와, 바꾸면 수거기가 쓰던 소리와 전사가 주인 없이 남는다. `sound()`(아이디어 폴더의 소리, 없으면 None)와 `drop()`(그 폴더를
    지운다)은 **잠금 안에서** 도니 이 모듈의 고치는 함수를 부르면 안 된다. `drop` 은 바꾼 것을 적은 뒤에 부르고, 그 사이에 죽어
    남은 폴더는 같은 요청이 다시 올 때 지운다."""
    if not _known_shape(rid):
        return None
    with _lock():
        rec = load(rid)
        if rec is None:
            return None
        quick = rec["kind"] == QUICK
        if quick:
            arriving = rec["state"] == "receiving"
            if not arriving and audio_path(rec) is None and (src := sound()) is not None:
                put_sound(src, _path(rid, "audio" + rec["ext"]))
            rec.update({k: fields[k] for k in ("kind", "src", "title", "at")})
            if arriving:
                _save(rec)
            else:
                _reset(rec)             # 소리가 어디에도 없으면 `receiving` — 폰이 처음부터 보낸다
                _settle(rid)            # 아이디어 폴더를 지우기 전에 옮긴 이름까지 디스크에 내린다
        if rec["state"] != "receiving":     # 소리가 다 올 때까지 아이디어의 글을 둔다. 폰이 그만두면 그 글뿐이다. 다 오면 `handle_text` 가 지운다
            drop()
        return rec


def new(body, phone, now=None):
    """녹음을 연다. 같은 sha256 이 이미 있으면 그 항목이고 이름·제목·종류는 고치지 않는다. 받는 중인데 크기가
    다르면 새 크기로 처음부터 받는다. 지운 것을 다시 보내면 처음 보는 녹음과 같다. 바로 녹음은 다르다 — 폰은 답을 들을 때까지
    저절로 다시 보내니, 사람이 지운 것이면 되살리지 않고 지운 표시(`deleted`)를 준다."""
    fields = checked(body)
    rid = fields["id"]
    now = time.time() if now is None else now
    with _lock():
        rec = load(rid)
        if rec is None:
            quick, mark = fields["kind"] == QUICK, _read(rid)
            if quick and mark is not None and mark["kind"] == QUICK:
                return mark
            # 지운 것도 센다 — 지웠다고 그날 몫이 다시 생기지 않는다. 다시 보낸 제 표시는 덮어쓰니 뺀다.
            most = QUICK_DAY_MAX if quick else DAY_MAX
            if sum(_day(r["created"]) == _day(now) and (r["kind"] == QUICK) == quick
                   for r in all_recs(deleted=True) if r["id"] != rid) >= most:
                raise Refused(429, "day", f"오늘 받을 수 있는 녹음 {most}개를 다 받았습니다")
            _room(fields["size"])
            os.makedirs(_path(rid), exist_ok=True)
            for ext in (".part",) + EXTS:       # `rec.json` 이 깨진 자리에 남은 소리
                with contextlib.suppress(FileNotFoundError):
                    os.remove(_path(rid, "audio" + ext))
            rec = dict(fields, phone=phone, created=now, state="receiving", got=0,
                       tries=0, why="", doc="")
            _save(rec, now)
            return rec
        if rec["state"] == "failed":
            _reset(rec)
        if rec["state"] == "receiving" and rec["size"] != fields["size"]:
            # 앞서 크기를 잘못 말했다 — 그대로 두면 몇 번을 보내도 sha256 이 틀린다.
            _room(fields["size"])
            rec.update(size=fields["size"], got=0)
            _save(rec, now)
    if rec["state"] == "receiving" and rec["got"] >= rec["size"]:
        # 마지막 조각을 쓴 뒤 `queued` 가 되기 전에 죽었다 — 폰은 더 보낼 것이 없으니 여기서 마친다.
        try:
            return _finish(rid)
        except Refused as e:
            if e.word != "sum":
                raise
            return load(rid)
    return rec


def part(rid, off, data):
    """조각 하나를 `off` 자리에 잇는다. 다 오면 sha256 을 재고 `queued` 로 바꾼다."""
    if not _known_shape(rid):
        raise _unknown()
    if len(data) > PART_MAX:
        raise Refused(413, "big", "조각이 4MB 를 넘습니다")
    with _lock():
        rec = load(rid)
        if rec is None:
            raise _unknown()
        if rec["state"] != "receiving":
            raise _offset(rec["got"])
        full = rec["got"] >= rec["size"]        # 마치기 전에 죽었거나 다른 요청이 해시를 재는 중
        if not full:
            path = _path(rid, "audio.part")
            try:
                length = os.path.getsize(path)
            except FileNotFoundError:
                length = 0
            if length < rec["got"]:             # 파일이 기록보다 짧으면 파일을 믿는다
                rec["got"] = length
                _save(rec)
            if off != rec["got"]:
                raise _offset(rec["got"])
            if not data or off + len(data) > rec["size"]:
                raise _bad()
            with open(path, "r+b" if os.path.exists(path) else "wb") as f:
                f.truncate(off)                 # 기록보다 긴 꼬리는 저장 전에 죽은 조각이다
                f.seek(off)
                f.write(data)
            rec["got"] = off + len(data)
            _save(rec)
            if rec["got"] < rec["size"]:
                return rec
    rec = _finish(rid)
    if full:
        raise _offset(rec["got"])
    return rec


def _stamp(st):
    return st.st_ino, st.st_size, st.st_mtime_ns


def _finish(rid):
    """다 온 `audio.part` 를 확인하고 `queued` 로 바꾼다. 해시와 `fsync` 는 잠금 밖에서 하고, 잠근 뒤
    `state`, `got` 과 파일이 해시를 잰 그것인지를 다시 본다."""
    part_path = _path(rid, "audio.part")
    digest = seen = None
    try:
        with open(part_path, "rb") as f:
            seen = _stamp(os.fstat(f.fileno()))
            h = hashlib.sha256()
            for block in iter(lambda: f.read(1024 * 1024), b""):
                h.update(block)
            os.fsync(f.fileno())
            digest = h.hexdigest()
    except FileNotFoundError:
        pass                                    # 이름을 바꾼 뒤 죽었거나 다른 요청이 먼저 마쳤다
    with _lock():
        rec = load(rid)
        if rec is None:
            raise _unknown()
        if rec["state"] != "receiving" or rec["got"] != rec["size"]:
            return rec
        try:
            current = _stamp(os.stat(part_path))
        except FileNotFoundError:
            current = None
        if current != seen:                     # 그 사이에 파일이 바뀌었다 — 다음 요청이 다시 잰다
            return rec
        final = _path(rid, "audio" + rec["ext"])
        if digest is None:
            # 이름은 확인한 뒤에만 바꾼다 — 그 이름의 파일이 있으면 확인이 끝난 것이다.
            if os.path.isfile(final):
                rec["state"] = "queued"
            else:
                rec["got"] = 0
            _save(rec)
            _settle(rid)
        elif digest != rec["sha256"]:
            rec["got"] = 0
            _save(rec)
            with contextlib.suppress(FileNotFoundError):
                os.remove(part_path)
            raise Refused(422, "sum", "받은 파일이 보낸 것과 다릅니다. 처음부터 다시 보내세요")
        else:
            os.replace(part_path, final)
            rec["state"] = "queued"
            _save(rec)
            _settle(rid)
        return rec


# ── 지우기 ──────────────────────────────────────────────────────────────────


def _remove(rid):
    """폴더를 지운다. `rec.json` 은 마지막이라, 도중에 죽어도 다음에 다시 지울 수 있다."""
    for name in sorted(os.listdir(_path(rid)), key=lambda n: n == "rec.json"):
        os.remove(_path(rid, name))
    os.rmdir(_path(rid))


def drop(rid):
    """받는 중인 것만 그만둔다."""
    if not _known_shape(rid):
        raise _unknown()
    with _lock():
        rec = load(rid)
        if rec is None:
            raise _unknown()
        if rec["state"] != "receiving":
            raise Refused(409, "late", "다 받은 녹음은 그만둘 수 없습니다")
        _remove(rid)


def discard(rid, inbox):
    """글이 안 된 녹음을 지운다(사람이 누른 「지우기」). 수거기가 `inbox` 에 이은 소리와 그 전사도 함께 — 처리 이력에 없는
    이름이라 보존 정리가 안 지워 목소리가 남는다. 옮기는 중(`text`)이어도 지운다. 수거기는 녹음이 없어진 것을 보고 제가
    만든 것을 마저 치운다. 지운 표시(`deleted`)는 남기되 제목과 폰의 파일 이름은 비운다. 표시를 마지막에 적어, 도중에 죽어도
    녹음이 남아 다시 누를 수 있다."""
    if not _known_shape(rid):
        raise _unknown()
    with _lock():
        rec = load(rid)
        if rec is None:
            raise _unknown()
        if rec["state"] == "done":
            raise Refused(409, "late", "회의록이나 메모가 된 녹음은 여기서 지우지 않습니다")
        _wipe(rec, inbox)


def _wipe(rec, inbox):
    """소리와 전사를 지우고 지운 표시로 바꾼다. 잠금을 쥔 채로만 부른다."""
    path = os.path.join(inbox, inbox_name(rec))
    for leftover in (path, os.path.splitext(path)[0] + ".txt"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(leftover)
    for name in os.listdir(_path(rec["id"])):
        if name != "rec.json":
            os.remove(_path(rec["id"], name))
    rec.update(state="deleted", why="", doc="", title="", name="")
    _save(rec)


def forget(rid, inbox, unhold, drop):
    """바로 녹음을 상태와 상관없이 지우고, 그다음 **잠금 안에서** `drop()`(만든 글과 소리를 지운다)을 부른다. 지운 것이 있으면
    True. 녹음이 없거나 이미 지운 표시여도 `drop` 은 부른다 — 지우다 죽은 것과 백업에서 되살린 것을 마저 지운다. 다른 종류의
    녹음은 건드리지 않는다. `unhold()`(글이 되기 전에 둔 소리를 지운다)만은 지운 표시보다 먼저다 — 그 소리는 목록에 안 서서,
    표시를 적고 죽으면 다시 지울 길이 없다."""
    if not _known_shape(rid):
        return False
    with _lock():
        rec = _read(rid)
        mine = rec is not None and rec["kind"] == QUICK and rec["state"] != "deleted"
        if mine:
            unhold()
            _wipe(rec, inbox)
        return drop() or mine


def prune(now=None):
    """조각이 끊긴 `receiving` 과 오래된 `done`·`deleted` 를 지우고 지운 수를 준다. 글이 안 된 것은 두고 본다. 바로 녹음의
    `done`·`deleted` 는 남긴다 — 없어지면 폰이 다시 보낸 것을 새로 받아 지운 것이 되살아난다."""
    now = time.time() if now is None else now
    days = {"receiving": RECEIVING_DAYS, "done": DONE_DAYS, "deleted": DONE_DAYS}
    count = 0
    for rid in [r["id"] for r in all_recs(deleted=True)]:
        with _lock():
            rec = _read(rid)
            if rec and rec["kind"] == QUICK and rec["state"] != "receiving":
                continue
            if rec and rec["state"] in days and now - rec["updated"] > days[rec["state"]] * 86400:
                _remove(rid)
                count += 1
    return count


# ── 이름과 차례 ─────────────────────────────────────────────────────────────


def rec_key(src, at):
    """앱과 Syncthing 두 길로 온 같은 녹음을 알아보는 열쇠. 공유받은 파일은 없다."""
    return f"{src}:{at}" if src in ("call", "voice") and at else ""


def at_of(name):
    """이름 속 마지막 `YYMMDD_HHMMSS`. 없으면 `""`. 겹치는 후보까지 본다(`audio_ingest.user_suffix` 와 같다)."""
    found = ""
    for i in range(len(name)):
        m = AUTO_TS.match(name, i)
        if m:
            found = m.group()
    return found[-13:]


def src_of(folder, name):
    if os.path.basename(folder.rstrip("/")) == "call" or name.startswith("통화"):
        return "call"
    return "voice"


def inbox_name(rec):
    """수거기가 쓰는 파일 이름. 늘 id 를 붙인다 — 이름도 시각도 같고 속이 다른 녹음(폰에서 그 자리에 자른 것)이 있다. 이름이
    같으면 inbox 의 소리와 전사가 서로 덮고, `meetings.source_key` 에서 하나로 합쳐져 말없이 사라진다. 같은 녹음인지는
    이름이 아니라 시각과 크기로 안다(`pick_doc`·`same_size`)."""
    stem, ext = os.path.splitext(rec["name"])
    return f"{stem}_{rec['id'][:8]}{ext}"


def doc_at(meta):
    """회의록·메모의 메타 → 그 녹음의 시각(`YYMMDD_HHMMSS`), 모르면 `""`. 통화인지 음성인지는 가르지 않는다 — 이름을
    바꾼 통화 녹음은 「통화」로 시작하지 않고 메타에 폴더가 남지 않으며, 한 폰이 같은 초에 둘을 녹음하지 않는다. 앱이 만든
    글은 만들 때 적은 `rec_at` 만 본다 — 공유받은 녹음(빈 글)은 이름에 시각이 있어도 다른 녹음이고, 이름의 꼴로는 못 가른다."""
    if not isinstance(meta, dict):
        return ""
    if meta.get("source") == DOC_SOURCE:
        at = meta.get("rec_at")
        return at if isinstance(at, str) and AT_RE.fullmatch(at) else ""
    name = meta.get("orig_name")
    return at_of(name) if isinstance(name, str) else ""


DOC_MARKS = ("rec_at", "rec_size", "rec_name", "src")      # 글을 새로 쓸 때 함께 옮기는 `doc_marks` 의 칸 — 빠지면 사본을 못 알아본다


def doc_marks(rec):
    """앱 녹음으로 만드는 글의 메타에 적을 칸 — `rec.json` 이 지워진 뒤에도 같은 녹음의 사본을 알아본다. `rec_name` 은 폰의
    원래 파일 이름이다(`orig_name` 은 id 가 붙은 inbox 이름이라 전사 백업 글과 이름으로 못 견준다). `src` 는 통화와 음성을
    가른다 — 이어진 녹음은 같은 종류끼리만 권한다(`join.linked`)."""
    return {"rec_at": rec["at"] if rec_key(rec["src"], rec["at"]) else "", "rec_size": rec["size"], "rec_name": rec["name"],
            "src": rec["src"]}


def _metas(folder):
    """(mid, 메타) — 새것부터. 못 읽는 것은 건너뛴다."""
    try:
        mids = sorted(os.listdir(folder), reverse=True)
    except OSError:
        return
    for mid in filter(MID_RE.match, mids):
        try:
            with open(os.path.join(folder, mid, "meta.json"), encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        yield mid, meta


def doc_rows(meetings_dir, memos_dir):
    """{녹음 시각: [{"doc": `meetings/<mid>`·`memos/<mid>`, "size": 바이트나 None(모른다), "app": 앱이 만들었나}…]}.
    회의록이 앞이고, 그 안에서는 새것부터."""
    rows = {}
    for folder, where in (("meetings", meetings_dir), ("memos", memos_dir)):
        for mid, meta in _metas(where):
            at = doc_at(meta)
            if at:
                size = meta.get("rec_size")
                rows.setdefault(at, []).append({"doc": f"{folder}/{mid}", "size": size if isinstance(size, int) else None,
                                                "app": meta.get("source") == DOC_SOURCE})
    return rows


def pick_doc(rows, size=None):
    """시각이 같은 글들(`doc_rows` 의 한 칸)에서 이 크기의 녹음과 같은 것, 없으면 `""`. 크기를 모르는 글(옛 Syncthing 글)은
    시각만으로 같다고 본다. `size` 를 안 주면 맨 앞 것이다."""
    fit = rows if size is None else ([r for r in rows if same_size(size, [r["size"]])]
                                     or [r for r in rows if r["size"] is None])
    return fit[0]["doc"] if fit else ""


def same_size(size, others):
    """시각이 같은 녹음 가운데 크기도 같은 것이 있나. 모르면(None) 아니다 — 눈에 보이는 중복 글이 말없이 잃는 것보다 낫다."""
    return size is not None and any(
        other is not None and abs(size - other) <= max(SIZE_SLACK_MIN, min(SIZE_SLACK, max(size, other) // 50)) for other in others)


def next_item(recs, skip):
    """다음에 글로 옮길 것 — 덜 시도한 것, 짧은 것, 먼저 온 것. `text` 로 남은 것은 다시 집는다."""
    left = [r for r in recs if r["state"] in ("queued", "text") and r["id"] not in skip]
    return min(left, key=lambda r: (r["tries"], r["size"], r["created"]), default=None)
