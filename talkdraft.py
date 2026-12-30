"""대화 글 칸에 쓰던 글과 첨부를 기기 사이에 잇는다(이슈 #20783). 설계 `specs/2026-12-29-draft-sync-20783-design.md` 3.2~3.5절.

자리는 DB 곁의 `talk-draft/<이슈>/` 다. `state.json` 이 글과 판 번호, `f/<번호>` 가 첨부, `f/<번호>.s` 가 줄인 사본이다. DB 에도 이슈
기록에도 백업에도 안 들어간다. 잃어도 기기에 있는 것이 다시 올라온다.

- **판 번호로 견주어 쓴다**(`write`). 화면이 본 판이 지금 판과 다르면 안 받고 지금 것을 돌려준다. 맞추는 일은 화면이 한다.
- **보내기는 열쇠를 쥔 화면 하나만 초안을 가져간다**(`sending`). 글 칸의 글이 나가는 길이 모두 이 한 자리를 지난다. 행이 섰을 때만 비운다.
- **누가 언제 썼는지로 비운다.** 화면은 연 한 번마다 이름(`scr`)이 있고 보내기를 누른 수(`pn`)를 쓰기에도 싣는다. 글자를 견주어서는 누르기 전
  사본과 다음 글을 못 가른다 — 한글은 조합 중인 음절이 보낸 글의 앞부분이 아니다.
- **비밀값은 디스크에 닿지 않는다.** 길 표의 문을 안 지나는 길이라 쓰기 앞에서 스스로 훑는다(`_verdict`). 걸린 글은 안 적고 있던 글도
  지운다. 규칙을 못 읽으면 적지 않는다. 임시 파일도 훑은 것만 쓴다.

상태 사전은 고치지 않고 새로 지어 갈아 끼운다. 그래서 `_cv` 밖에서 읽어도 반쯤 고친 것이 안 보이고, 같은 물건인지로 그새 바뀌었나를 안다.
`_cv` 는 상태를 바꾸는 동안만 쥔다. 보내기의 몸통, 비밀값 훑기, 첨부 읽고 쓰기는 모두 밖에서 한다."""
import collections
import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile
import threading
import time

import auth
import defaults
import imgcap
import issue_file
import secretgate
import sessionchat
import tracker

DIR_NAME = "talk-draft"
KEY_RE = re.compile(r"[0-9a-f]{20}")                 # 초안의 열쇠와 누름의 번호
FID_RE = re.compile(r"d[0-9a-f]{16}")                # 초안 첨부의 번호. 이슈 첨부는 수라 안 겹친다
_NUM_RE = re.compile(r"[0-9]{1,15}")
_MID_RE = re.compile(r"[0-9A-Za-z_-]{0,40}")
_DEV_RE = re.compile(r"[0-9A-Za-z_-]{1,40}")
_TYPE_RE = re.compile(r"[\w.+/-]{0,100}", re.A)
KINDS = ("phone", "desk")
WHYS = ("up", "big", "secret", "fail")

TEXT_MAX = 200_000           # 붙여 넣고 줄이는 중인 글까지 받는다. 보내는 상한(`sessionchat.TEXT_MAX`)은 보낼 때 잰다
FILES_MAX = issue_file.MAX_UPLOAD_FILES       # 보내기의 상한과 같다 — 더 받아 두면 보낼 수 없는 초안이 된다
UP_MAX, DEVS_MAX = 20, 8
NAME_MAX = 200
SPENT_KEEP = 100             # 누름마다 열쇠가 둘까지 나간다. 큰 파일을 실은 누름이 오는 동안 뒤에 누른 짧은 글들에 밀려 잊히면 모르는 열쇠로 거절된다
DONE_KEEP = 20
PAST_KEEP = 20
WAIT_S = 20.0                # 바뀌기를 기다리는 요청의 상한
WAIT_SLOTS = 16              # 그 요청의 자리
HOLD_WAIT_S = 25.0           # 같은 초안을 보내는 앞 요청을 기다리는 상한. 중계의 30초보다 짧다
TAIL_LEN, LIKE_A_VALUE = 400, ("a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8s9T0", "A1B2C3D4E5F6G7H8J9K0L1M2N3P4Q5R6")      # 치는 중인 비밀값을 가리는 이음(`_typing`)
UP_FRESH_MS = 60_000         # 「올리는 중」을 믿는 시간
FOLLOW_WAIT_S = 3.0          # 번호가 바뀔 때 그 이슈에서 도는 보내기를 기다리는 상한
UP_KEEP_MS = 24 * 3600_000   # 「폰에만 있다」 같은 나머지는 하루
SENT_KEEP_MS = 24 * 3600_000        # 보낸 첨부 — 답을 잃은 화면이 다시 물을 때까지
LOOSE_KEEP_MS = 3600_000            # 초안에 안 든 첨부
DRAFT_KEEP_MS = 14 * 24 * 3600_000  # 손 안 댄 초안. 기기 초안의 기한과 같다
EMPTY_KEEP_MS = 90 * 24 * 3600_000  # 빈 상태 파일
SWEEP_S = 600
FULL_BYTES = 2 * 1024 ** 3   # 초안 자리 전체
SMALL_EDGE = 1024            # 다른 기기가 보여 줄 사본의 긴 변(픽셀)

SPENT = "다른 기기에서 이미 보냈거나 지운 글이다"
FIRST = "다른 기기에서 먼저 보냈다. 글 칸을 확인하고 다시 누른다"       # 이 글은 아직 초안에 서 있다 — 나갔다고 말하면 안 된다
SENT_ONCE = "이미 보냈다"
BUSY = "다른 기기에서 보내는 중이다. 잠시 뒤 다시 누른다"
GONE = "글 칸의 첨부가 관제소에 없다. 빼거나 다시 붙인 뒤 보낸다"
BAD_KEY = "초안 열쇠의 꼴이 틀리다. 화면을 다시 받는다"
NO_ISSUE = "없는 이슈다"

# 상태 파일의 칸. 뒤의 다섯은 밖에 안 낸다.
#   spent  나간 열쇠 [열쇠, 누름의 번호(글을 다 지워 바뀐 것이면 ''), 나간 때의 판, 화면, 함께 나간 글을 쓴 이 [scr, pn], 함께 나간 첨부의 번호들,
#          그 화면의 몇째 누름인가, 이 줄 탓에 거절된 누름의 pn, 글의 지문(`_print`), 선 행의 `mid`]. 한 열쇠에 여러 줄일 수 있다(같은 화면의 겹친 누름).
#          열쇠를 모르고 누른 것은 열쇠가 '' 다
#   files  첨부 장부 — 번호마다 {name, size, img, type, at(올렸거나 초안에서 빠진 때), sent(보낸 때)}. `lost` 는 되살린 것(`_salvage`)
#   w, fw  글과 첨부마다 누가 언제 넣었나 {scr, pn, rev}. 글이 바뀔 때만 갈린다. 화면을 모르면 `scr` 이 '' 다
#   past   `w` 가 거쳐 온 것 [scr, pn, 마지막으로 고친 판, 밀려난 판]. 누름이 늦게 닿으면 그새 다른 글이 서 있어, 누를 때 본 판으로 누구의
#          글을 싣고 가는지 찾는다
#   done   화면마다 행이 선 마지막 누름의 번호. 그보다 앞서 쓴 것은 언제 닿든 보낸 글의 늦은 사본이다
EMPTY = {"rev": 0, "k": "", "t": "", "s": "", "f": [], "at": 0, "kind": "", "up": {}, "alt": None, "held": False,
         "spent": [], "files": {}, "w": {}, "fw": {}, "done": {}, "past": []}

_cv = threading.Condition()
_slots = threading.BoundedSemaphore(WAIT_SLOTS)
_base = ""                                           # `_mem` 이 든 폴더 — 시험이 DB 자리를 바꾸면 기억을 버린다
_mem = {}                                            # 이슈 → 상태. 없는 초안은 `EMPTY` 그것이다
_runs = {}                                           # 이슈 → 도는 보내기들(`_Run`)
_answers = collections.OrderedDict()                 # (이슈, 열쇠, 누름) → 됐던 답. `once` 가 없는 길의 되풀이에 돌려준다
_ANSWERS_MAX = 256
_unread = set()                                      # 못 읽는다고 이미 적은 이슈 — 0.2초마다 묻는 자리가 있어 한 번만 적는다
_swept = None


# ── 상태 ──────────────────────────────────────────────────────────────
def _ms():
    return int(time.time() * 1000)


def base():
    """초안 자리 — 부를 때 `tracker.DB_PATH` 를 읽는다(시험이 DB 를 임시로 돌린다)."""
    return os.path.join(os.path.dirname(tracker.DB_PATH), DIR_NAME)


def _dir(iid):
    return os.path.join(base(), str(int(iid)))


def _path(iid, fid, small=False):
    if not FID_RE.fullmatch(fid):
        raise ValueError("첨부 번호 꼴이 아니다")
    return os.path.join(_dir(iid), "f", fid + (".s" if small else ""))


def _mkdir(iid):
    """이슈의 자리와 첨부 폴더를 700 으로 만든다(`makedirs` 의 `mode` 는 맨 끝 폴더에만 듣는다). `_cv` 를 쥐고 부른다 — 묵은 빈 자리를
    지우는 `sweep` 이 폴더의 나이를 보므로, 있던 폴더도 새것으로 해 두어야 뒤따르는 파일 쓰기가 갈 곳을 안 잃는다."""
    for d in (base(), _dir(iid), os.path.join(_dir(iid), "f")):
        with contextlib.suppress(FileExistsError):
            os.mkdir(d, 0o700)
    os.utime(os.path.join(_dir(iid), "f"))


def _put(path, data):
    """600 임시 파일에 쓰고 바꿔 끼운다."""
    fd, tmp = tempfile.mkstemp(prefix=".", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def _read(iid):
    """디스크의 상태. 없으면 `EMPTY`, 깨졌으면 첨부 장부만 되살린 빈 상태 — 판 번호는 시각에서 나니 잊어도 뒤로 가지 않는다. 있는데 지금 못
    읽는 것(열린 파일이 너무 많다, 디스크 오류)은 던진다. 비었다고 읽으면 다음 쓰기가 멀쩡한 글과 첨부 장부를 덮는다."""
    try:
        with open(os.path.join(_dir(iid), "state.json"), "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return EMPTY
    try:
        got = json.loads(raw)
        if not isinstance(got, dict) or not isinstance(got.get("files"), dict):
            raise ValueError("상태의 꼴이 아니다")
    except ValueError as e:
        print(f"[talkdraft] 상태를 못 읽었다 {iid}: {type(e).__name__}", file=sys.stderr, flush=True)
        return {**EMPTY, "files": _salvage(iid)}
    return {k: got[k] if k in got and (v is None or isinstance(got[k], type(v))) else v for k, v in EMPTY.items()}


def _salvage(iid):
    """폴더에 있는 첨부로 장부를 다시 짓는다. 못 읽은 상태를 「첨부가 없다」로 읽으면 기기가 든 번호가 모두 헛것이 되고 `sweep` 이 파일을
    지운다. 이름은 잃었다. 형식은 앞 바이트만 본다. 못 여는 파일은 그것만 빼고, 폴더를 못 열면 던진다."""
    out = {}
    try:
        found = list(os.scandir(os.path.join(_dir(iid), "f")))
    except FileNotFoundError:
        return out
    for e in found:
        if FID_RE.fullmatch(e.name):
            with contextlib.suppress(OSError):
                with open(e.path, "rb") as f:
                    img = sessionchat.raster_type(f.read(64))
                out[e.name] = {"name": "첨부" + ("." + img.split("/")[1] if img else ""), "size": e.stat().st_size, "img": bool(img),
                               "type": img or "application/octet-stream", "at": _ms(), "sent": 0, "lost": 1}
    return out


def _load(iid):
    """지금 상태. `_cv` 를 쥐고 부른다. 디스크의 것을 지금 못 읽으면 `OSError` 를 던지고 아무것도 기억하지 않는다."""
    global _base
    iid, now = int(iid), base()
    if _base != now:
        _base = now
        _mem.clear()
        _answers.clear()
    st = _mem.get(iid)
    if st is None:
        if len(_mem) > 500:                          # 초안 없는 이슈를 연 자국 — 아무 번호나 물을 수 있어 쌓이게 두지 않는다
            for n in [n for n, x in _mem.items() if x is EMPTY]:
                del _mem[n]
        try:
            st = _mem[iid] = _read(iid)
        except OSError as e:
            if iid not in _unread:
                _unread.add(iid)
                print(f"[talkdraft] 상태를 지금 못 읽는다 {iid}: {type(e).__name__}", file=sys.stderr, flush=True)
            raise
        _unread.discard(iid)
    return st


def _save(iid, new):
    """상태를 갈아 끼우고 기다리는 요청을 깨운다. `_cv` 를 쥐고 부른다. 못 적으면 기억도 그대로다."""
    _mkdir(iid)
    _put(os.path.join(_dir(iid), "state.json"), json.dumps(new).encode("ascii"))      # 짝 없는 서로게이트도 적히게 ASCII 로
    _mem[int(iid)] = new
    _cv.notify_all()


def _next(st):
    return max(st["rev"] + 1, _ms())


def num(raw):
    """질의와 폼의 수(판 번호, 이슈 번호) — 꼴이 틀리면 None."""
    return int(raw) if _NUM_RE.fullmatch(raw or "") else None


def _new_key():
    return secrets.token_hex(10)


def _ids(f):
    return [str(x["id"]) for x in f]


def _loosen(files, old, new, now):
    """초안에서 빠진 첨부에 때를 적는다. 그 자리에서 지우지 않는다 — 보내기를 누른 화면은 곧바로 빈 글 칸을 올리는데, 그 요청이 큰 파일을
    싣고 오는 보내기보다 먼저 닿는다."""
    gone = set(_ids(old)) - set(_ids(new))
    return {n: {**m, "at": now} if n in gone else m for n, m in files.items()} if gone else files


def _live_up(up, now):
    """다른 기기의 못 올린 첨부. 「올리는 중」은 소식이 끊기면 거짓이 되니 60초만 믿는다. 그 밖(그 기기에만 있다)은 소식이 없어도 참이다."""
    out = {}
    for dev, e in up.items():
        ago = now - e["at"]
        got = [x for x in e["l"] if ago <= (UP_FRESH_MS if x["why"] == "up" else UP_KEEP_MS)]
        if got:
            out[dev] = {**e, "l": got, "ago": max(0, ago)}
    return out


def _view(st):
    """화면에 주는 꼴."""
    now, alt = _ms(), st["alt"]
    return {"rev": st["rev"], "k": st["k"], "t": st["t"], "s": st["s"], "f": st["f"], "kind": st["kind"], "up": _live_up(st["up"], now),
            "alt": {**alt, "ago": max(0, now - alt["at"])} if alt else None, "held": st["held"], "ago": max(0, now - st["at"]) if st["at"] else 0}


NOTHING = _view(EMPTY)                               # 초안이 없는 상태의 꼴


def on(conn=None):
    """설정 「쓰던 글 잇기」가 켜졌나."""
    if conn is None:
        with contextlib.closing(tracker.connect()) as own:
            return on(own)
    return defaults.get(conn, "talk.sync", auth.acting_user()) == "1"


class _Same:
    """지금 못 읽는 자리의 판 번호. 무엇과 견주어도 같아 견주는 쪽(흐름을 기다리는 요청)에 「새것이 없다」가 된다. 0 을 주면 화면은 관제소가
    잊은 것으로 읽는다. 응답 머리에 실려도 수가 아니라 화면이 버린다."""
    __hash__ = None

    def __eq__(self, other):
        return True

    def __str__(self):
        return "-"


SAME = _Same()


def rev_of(iid):
    """지금 판 번호, 지금 못 읽으면 `SAME`. 0.2초마다 묻는 자리라 기억만 본다(처음 한 번 파일을 읽는다)."""
    st = _mem.get(int(iid)) if _base == base() else None
    if st is None:
        try:
            with _cv:
                st = _load(iid)
        except OSError:
            return SAME
    return st["rev"]


def look(iid):
    """지금 상태. 지금 못 읽으면 던진다 — 500 을 받은 화면은 글 칸을 그대로 두고 조금 뒤 다시 묻는다."""
    with _cv:
        return _view(_load(iid))


def wait(iid, rev, budget=None):
    """판이 `rev` 와 달라질 때까지 잠들어 기다린다 → 지금 상태, 그대로면 None. 자리가 없으면 기다리지 않는다."""
    if rev_of(iid) == rev and _slots.acquire(blocking=False):
        try:
            with _cv:
                _cv.wait_for(lambda: rev_of(iid) != rev, WAIT_S if budget is None else budget)
        finally:
            _slots.release()
    return None if rev_of(iid) == rev else look(iid)


# ── 비밀값 ────────────────────────────────────────────────────────────
def _verdict(iid, texts=(), files=()):
    """저장하기 앞에서 훑는다 → '' 깨끗하다, `secret` 걸렸다, `rules` 못 쟀다. 못 쟀으면 부르는 쪽은 적지 않는다."""
    try:
        found = secretgate.scan_parts(f"/issues/{int(iid)}/talk/draft", [(n, t, False) for n, t in texts], files)
    except Exception as e:  # noqa: BLE001 — 예외의 글은 값을 담을 수 있어 종류만 적는다
        print(f"[talkdraft] 비밀값 검사가 깨졌다: {type(e).__name__}", file=sys.stderr, flush=True)
        return "rules"
    return "rules" if found is None else "secret" if found.hits else ""


def _typing(iid, text, caret=None):
    """쓰던 글을 훑는다. 비밀값은 앞부분만 쳤을 때 규칙에 안 걸리는데, 그때 받으면 앞부분이 관제소와 다른 기기에 남는다. 그래서 글의 끝과 커서 자리를
    값다운 글자로 이어 본 것까지 본다 — 「비밀번호:」 뒤나 토큰의 머리말 뒤에서만 걸리고, 이어 친 말이 값이 아니면 풀린다."""
    return _verdict(iid, [("text", x) for x in (text, *(text[:n][-TAIL_LEN:] + more for n in {len(text), caret or len(text)} for more in LIKE_A_VALUE))])


# ── 쓰기 ──────────────────────────────────────────────────────────────
class Bad(ValueError):
    """받을 수 없는 꼴. 글이 곧 400 의 까닭이다."""


def _str(d, name, limit):
    v = d.get(name)
    if v is None:
        return ""
    if not isinstance(v, str) or len(v) > limit:
        raise Bad(f"{name} 의 꼴이 틀리거나 너무 길다")
    return v


def _int(v, top=2 ** 53):
    return max(0, min(int(v), top)) if isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 2 ** 60 else 0


def _list(d, name, limit):
    v = d.get(name) or []
    if not isinstance(v, list) or len(v) > limit or not all(isinstance(x, dict) for x in v):
        raise Bad(f"{name} 의 꼴이 틀리거나 너무 많다")
    return v


def _who(scr, pn):
    """화면의 이름과 누른 수 → `(scr, pn)`. 하나라도 안 실렸으면 `("", 0)` — 화면을 모르는 요청이다."""
    if scr in (None, "") or pn in (None, ""):
        return "", 0
    if not isinstance(scr, str) or not KEY_RE.fullmatch(scr) or not isinstance(pn, int) or isinstance(pn, bool) or not 0 <= pn < 2 ** 53:
        raise Bad("scr 나 pn 의 꼴이 틀리다")
    return scr, pn


def _parse(d):
    """화면이 보낸 `d` → 다듬은 사전. `alt` 는 안 실렸으면 `...`(그대로 둔다)다."""
    if not isinstance(d, dict):
        raise Bad("d 가 JSON 사전이 아니다")
    out = {"rev": _int(d.get("rev")), "t": _str(d, "t", TEXT_MAX), "s": _str(d, "s", 40), "ago": _int(d.get("ago")), "c": _int(d.get("c")),
           "dev": _str(d, "dev", 40), "kind": d.get("kind") if d.get("kind") in KINDS else "", "f": [], "up": None, "alt": ...}
    if not _MID_RE.fullmatch(out["s"]) or out["dev"] and not _DEV_RE.fullmatch(out["dev"]):
        raise Bad("s 나 dev 의 꼴이 틀리다")
    out["scr"], out["pn"] = _who(d.get("scr"), d.get("pn"))
    for x in _list(d, "f", FILES_MAX):
        n = str(x.get("id"))
        if FID_RE.fullmatch(n):
            out["f"].append({"id": n})               # 나머지 칸은 올릴 때 적은 장부의 것이다
        elif _NUM_RE.fullmatch(n):
            kind = _str(x, "type", 100)
            out["f"].append({"id": int(n), "name": _str(x, "name", 1000)[:NAME_MAX], "size": _int(x.get("size")),
                             "img": bool(x.get("img")), "type": kind if _TYPE_RE.fullmatch(kind) else ""})
        else:
            raise Bad("첨부 번호 꼴이 아니다")
    out["f"] = list({str(x["id"]): x for x in out["f"]}.values())
    if out["dev"]:
        out["up"] = [{"name": _str(x, "name", 1000)[:NAME_MAX], "size": _int(x.get("size")), "why": x.get("why")}
                     for x in _list(d, "up", UP_MAX) if x.get("why") in WHYS]
        out["over"] = [x for x in (d.get("over") if isinstance(d.get("over"), list) else []) if isinstance(x, str)]
    if "alt" in d:
        a = {"t": d["alt"]} if isinstance(d["alt"], str) else d["alt"] or {}
        if not isinstance(a, dict):
            raise Bad("alt 의 꼴이 틀리다")
        out["alt"] = {"t": _str(a, "t", TEXT_MAX), "kind": a.get("kind") if a.get("kind") in KINDS else "", "ago": _int(a.get("ago"))}
    return out


def _clean_names(iid, p):
    """파일 이름 같은 잔글도 훑는다. 걸린 이름은 「파일」로 바꾼다 → 못 쟀으면 False."""
    spots = [(x, key) for x in [*p["f"], *(p["up"] or [])] for key in ("name", "type") if x.get(key)] + [(p, key) for key in ("s", "dev") if p[key]]
    got = _verdict(iid, [("name", x[key]) for x, key in spots]) if spots else ""
    if got == "secret":
        for x, key in spots:
            one = _verdict(iid, [("name", x[key])])
            if one == "rules":
                return False
            if one:
                x[key] = "파일" if key == "name" else ""
        if not p["dev"]:
            p["up"] = None
    return got != "rules"


def write(iid, d):
    """`POST …/talk/draft` 의 몸통 → (코드, 답). 판이 다르면 409 와 `now`. 못 올린 첨부의 소식(`up`)만 다르면 판을 안 견준다."""
    try:
        p = _parse(d)
    except Bad as e:
        return 400, {"error": str(e)}
    with contextlib.closing(tracker.connect()) as conn:
        if not on(conn):
            return 200, {"held": "off", "rev": 0, "k": ""}
        if tracker.get(conn, iid) is None:
            return 404, {"error": NO_ISSUE}
    alt = None if p["alt"] is ... or not p["alt"]["t"].strip() else p["alt"]
    bad_t, bad_a = _typing(iid, p["t"], p["c"]) if p["t"] else "", _typing(iid, alt["t"]) if alt else ""
    if "rules" in (bad_t, bad_a) or not _clean_names(iid, p):
        with _cv:
            st = _load(iid)
        return 200, {"held": "rules", "rev": st["rev"], "k": st["k"]}
    held = bool(bad_t or bad_a)
    with _cv:
        st, now = _load(iid), _ms()
        who = {"scr": p["scr"], "pn": p["pn"], "rev": _next(st)}
        stale = bool(p["scr"]) and p["pn"] < st["done"].get(p["scr"], 0)
        if stale:                                     # 보낸 글의 늦은 사본 — 글과 첨부만 버리고 받는다
            # 받았다고 답하면 화면이 이 판을 제 글로 알고, 뒤이은 빈 칸이 남의 글을 지운다. 못 본 진 글도 덮으면 안 된다
            if st["t"].strip() or st["f"] or st["alt"] and p["alt"] is not ... and p["rev"] != st["rev"]:
                return 409, {"now": _view(st)}
            p = {**p, "t": "", "s": "", "f": [], "rev": st["rev"]}
            bad_t, held = "", bool(bad_a)
        gone = [x["id"] for x in p["f"] if FID_RE.fullmatch(str(x["id"])) and x["id"] not in st["files"]]
        f = [x if isinstance(x["id"], int) else _entry(x["id"], st["files"][x["id"]]) for x in p["f"] if x["id"] not in gone]
        t = "" if held else p["t"]
        new = {**st, "t": t, "s": "" if held else p["s"], "f": f, "held": held}
        if p["alt"] is not ...:
            new["alt"] = (None if alt is None or bad_a else st["alt"] if st["alt"] and st["alt"]["t"] == alt["t"]
                          else {"t": alt["t"], "kind": alt["kind"], "at": now - alt["ago"]})
        same = _sig(new) == _sig(st)
        if not same and p["rev"] != st["rev"]:
            if bad_t and st["t"].strip() and st["t"].strip() in p["t"]:      # 있던 글이 걸린 값의 앞부분일 수 있다. 다시 올리기를 기다리지 않는다
                st = {**st, "t": "", "s": "", "held": True, "rev": _next(st), "w": who}
                _save(iid, st)
            return 409, {"now": _view(st)}
        if t != st["t"] or held and not st["held"]:   # 사진만 붙인 것은 글을 친 것이 아니다 — 나중에 친 쪽을 가르는 때라 안 바꾼다
            new.update(at=now - p["ago"], kind=p["kind"])
        if t != st["t"]:
            new.update(_written(st, who, t))
        elif t.strip():
            new["w"] = _again(st["w"], who)
        new["fw"] = {n: _again(st["fw"].get(n, who), who) if n in _ids(st["f"]) else who for n in _ids(f)}
        if p["up"] is not None:
            new["up"] = _with_up(st["up"], p, now)
        new["files"] = _loosen(st["files"], st["f"], f, now)
        if same and _up_lists(new["up"], now) == _up_lists(st["up"], now) and (st["rev"] or not stale):
            if (new["w"], new["fw"]) != (st["w"], st["fw"]):
                _save(iid, {**st, "up": new["up"], "w": new["w"], "fw": new["fw"]})
            elif new["up"] != st["up"]:               # 소식의 때만 새로 적는다 — 아무도 안 깨우고 디스크도 안 쓴다
                _mem[int(iid)] = {**st, "up": new["up"]}
        else:
            new.update(rev=who["rev"], k=st["k"] or _new_key())
            if p["scr"] and not held and (st["t"].strip() or st["f"]) and not (t.strip() or f):
                # 다 지웠으면 다음 글은 다른 초안이다. 오래 끊겼던 기기가 지운 글을 새 글의 열쇠로 보내지 못한다. 진 글로 밀어 둔 것은
                # 지운 것이 아니라 지문을 안 적는다
                aside = st["t"].strip() and new["alt"] and st["t"].strip() in new["alt"]["t"]
                new.update(k=_new_key(), spent=_spend(st, st["k"], "", who["rev"], p["scr"], _author(st), _ids(st["f"]), text=None if aside else st["t"]))
            _save(iid, new)
        cur = _load(iid)
    out = {"held": "secret"} if held else {"ok": True}
    out.update(rev=cur["rev"], k=cur["k"])
    if gone:
        out["gone"] = gone
    return 200, out


def _sig(st):
    return st["t"], st["s"], _ids(st["f"]), (st["alt"] or {}).get("t"), st["held"]


def _again(w, who):
    """`who` 의 화면이 넣어 둔 것을 누른 뒤에 다시 실었다(보내는 중에 또 쳤거나 못 보내 돌아왔다) — 그 누름이 비우면 안 되니 누른 수만 올린다.
    넣은 판은 그대로다. 새 판으로 적으면 그것을 보고 보낸 다른 화면이 못 본 것이 된다."""
    return {**w, "pn": max(w["pn"], who["pn"])} if who["scr"] and w.get("scr") == who["scr"] else w


def _written(st, who, t):
    """글이 `t` 로 바뀐 뒤의 `w` 와 `past`. 비었으면 쓴 이도 없다. 같은 화면이 누르지 않고 이어 친 것은 한 줄이다."""
    old = st["w"] if _author(st) else {}
    on = t.strip() and _author(st) == [who["scr"], who["pn"]]
    past = st["past"] if on or not old else [*st["past"], [old["scr"], old["pn"], old["rev"], who["rev"]]][-PAST_KEEP:]
    return {"w": who if t.strip() else {}, "past": past}


def _spend(st, k, dn, at, scr, took=None, ids=(), pn=0, text="", mid=""):
    return [*st["spent"], [k, dn, at, scr, took, sorted(ids), pn, 0, "" if text is None else _print(k or dn, text), mid]][-SPENT_KEEP:]


def _print(key, text):
    """나간 글의 지문. 글은 보낸 뒤에 디스크에 안 남긴다. 줄의 열쇠를 섞어 같은 글이라도 줄마다 다르다."""
    return hashlib.blake2s(text.strip().encode("utf-8", "surrogatepass"), key=key.encode(), digest_size=16).hexdigest()


def _author(st):
    """지금 글을 쓴 화면과 그때까지 누른 수. 글이 없거나 화면을 모르면 None."""
    return [st["w"]["scr"], st["w"]["pn"]] if st["t"].strip() and st["w"].get("scr") else None


def _up_lists(up, now):
    return {n: e["l"] for n, e in _live_up(up, now).items()}


def _with_up(up, p, now):
    """소식은 창마다 한 줄이다(`dev` 는 `<기기>-<창>`). `over` 는 이 창이 파일을 이어받은 죽은 창들이다 — 그 줄은 걷는다."""
    got = {n: e for n, e in up.items() if n != p["dev"] and n not in p["over"]}
    if p["up"]:
        got[p["dev"]] = {"kind": p["kind"], "at": now, "l": p["up"]}
    return dict(sorted(got.items(), key=lambda x: x[1]["at"])[-DEVS_MAX:])


def _entry(fid, m):
    return {"id": fid, "name": m["name"], "size": m["size"], "img": m["img"], "type": m["type"]}


# ── 첨부 ──────────────────────────────────────────────────────────────
def _total():
    """초안 자리의 바이트 합."""
    n = 0
    for d, _dirs, names in os.walk(base()):
        for name in names:
            with contextlib.suppress(OSError):
                n += os.path.getsize(os.path.join(d, name))
    return n


def upload(iid, name, data):
    """첨부 하나를 받는다 → (코드, 답). 안 받은 까닭은 200 `{"held": …}` 다 — 화면은 파일을 든 채 보낼 때 올린다."""
    with contextlib.closing(tracker.connect()) as conn:
        if not on(conn):
            return 200, {"held": "off"}
        if tracker.get(conn, iid) is None:
            return 404, {"error": NO_ISSUE}
        top = int(defaults.get(conn, "talk.sync_mb", auth.acting_user())) * 1024 * 1024
    if not data:
        return 400, {"error": sessionchat.EMPTY_FILE}
    if len(data) > top:
        return 200, {"held": "big"}
    bad = _verdict(iid, files=[{"name": "f", "filename": name, "data": data}])
    if bad:
        return 200, {"held": bad}
    kind = sessionchat.sniff(data)
    if kind == "heif":                                # 보낼 때 바꾸던 것을 먼저 바꾼다 — 다른 기기의 브라우저는 HEIC 를 못 그린다
        data = sessionchat.heif_to_jpeg(data)
        if data is None:
            return 400, {"error": sessionchat.HEIF_FAIL}
        kind, name = "jpeg", (name.rsplit(".", 1)[0] or "image") + ".jpg"
    if _total() + len(data) > FULL_BYTES:
        return 200, {"held": "full"}
    img = sessionchat.raster_type(data)
    fid = "d" + secrets.token_hex(8)
    path, small = _path(iid, fid), _path(iid, fid, True)
    meta = {"name": sessionchat.file_name(name, time.time(), 1)[:NAME_MAX], "size": len(data), "img": bool(img),
            "type": img or "application/octet-stream", "at": _ms(), "sent": 0}
    with _cv:
        _mkdir(iid)
    try:
        _put(path, data)
        if img:
            imgcap.shrink(path, small, SMALL_EDGE)
        with _cv:
            st = _load(iid)
            _save(iid, {**st, "k": st["k"] or _new_key(), "files": {**st["files"], fid: meta}})
    except BaseException:
        _unlink(path, small)
        raise
    return 200, {"ok": True, "f": _entry(fid, meta)}


def _unlink(*paths):
    for p in paths:
        with contextlib.suppress(OSError):
            os.remove(p)


def file(iid, fid, small=False):
    """첨부 하나 → (바이트, 장부), 없으면 None. `small` 은 줄인 사본이고, 줄일 것이 없던 그림은 원본이다."""
    if not FID_RE.fullmatch(fid or ""):
        return None
    with _cv:
        meta = _load(iid)["files"].get(fid)
    return _bytes(iid, fid, meta, small) if meta else None


def _bytes(iid, fid, meta, small=False):
    for path in ([_path(iid, fid, True)] if small else []) + [_path(iid, fid)]:
        try:
            with open(path, "rb") as f:
                return f.read(), meta
        except FileNotFoundError:
            continue
    return None


# ── 보내기 ────────────────────────────────────────────────────────────
class Sending:
    """`sending` 이 건네는 것. `refused` 가 있으면 몸통을 부르지 않고 그것으로 답한다. 불렀으면 답을 `done` 에 지난다."""

    def __init__(self, fields, files):
        self.fields, self.files, self.refused, self.got = fields, files, None, None

    def done(self, code, obj):
        self.got = (code, obj)
        return code, obj


def _made(got):
    """행이 섰나. 들어갔는지 모르는 502 도 `mid` 가 있으면 행이 있다. 못 띄운 새 시작(`fail_kind`)은 글이 그 대화에 남았다."""
    obj = got[1] if got else None
    return isinstance(obj, dict) and bool(obj.get("mid") or obj.get("ok") or obj.get("fail_kind"))


def _once_state(iid, once):
    """그 `once` 로 이미 선 행의 상태, 없으면 ''."""
    if not once:
        return ""
    with contextlib.closing(tracker.connect()) as conn:
        got = sessionchat._once_reply(conn, iid, once)
    return got[1]["state"] if got else ""


def _unsent(iid, st):
    """`spent` 의 `mid` 가운데 아무 데도 안 간 글의 것 — 보내기를 취소했거나 못 갔다. 다른 대화로 옮겼거나 뒤에 다시 보낸 글은 갔다. 들어갔는지
    모르는 글도 넣는다. 사람이 그것을 알고 다시 보내니 사진을 말없이 빼면 안 된다. `_cv` 밖에서 부른다."""
    mids = [x[9] for x in st["spent"] if x[9]]
    if not mids:
        return set()
    with contextlib.closing(tracker.connect()) as conn:
        rows = conn.execute("SELECT id, mid FROM issue_session_chat WHERE issue_id=? AND state IN ('failed','withdrawn') AND fate<>'move'"
                            f" AND mid IN ({','.join('?' * len(mids))})", (int(iid), *mids)).fetchall()
        return {mid for cid, mid in rows if not tracker.session_chat_resent(conn, iid, cid)}


class _Run:
    """도는 보내기 하나. `keys` 는 끝날 때까지 쥔 열쇠들이다 — 폼의 열쇠 `k`, 제 글이 옮겨 간 지금 열쇠, 같은 화면의 앞 누름에게서 이은 것.
    `took` 은 싣고 가는 글을 쓴 이다(`_author`). 다른 기기의 글을 그대로 보낼 때 그 기기의 누름이 두 번째임을 이것으로 안다. `ids` 는 싣고 가는
    초안 첨부의 번호들이고, 글 없이 사진만 보낼 때 같은 일을 한다. `left` 는 다른 누름으로 이미 나가 이 누름에서 뺀 초안 첨부다. `spare` 는 이
    누름이 도는 사이 같은 화면의 앞 누름이 못 보내 글 칸으로 돌아간 글이 선 판들이다 — 이 누름은 안 실었으니 끝나도 비우지 않는다. `text`,
    `parts`(이슈 첨부까지의 번호), `new`(새로 올린 파일이 있나)는 폼에 실려 온 그대로다."""

    def __init__(self, k, dn="", scr="", pn=0, dv=None, parts=(), text="", new=False):
        self.text, self.parts, self.new = text, frozenset(parts), new
        self.ids, self.left, self.spare = frozenset(x for x in parts if FID_RE.fullmatch(x)), frozenset(), set()
        self.k, self.dn, self.scr, self.pn, self.dv, self.keys, self.took = k, dn, scr, pn, dv, {k} if k else set(), None

    def ally(self, scr):
        return bool(self.scr) and self.scr == scr

    def wrote(self, st):
        """지금 초안의 글(글이 없으면 첨부)이 이 화면이 이 누름 앞에 쓴 것인가 — 그러면 이 누름이 싣고 가는 것이다."""
        marks = [st["w"]] if st["t"].strip() else list(st["fw"].values())
        return any(self.ally(w.get("scr")) and w["pn"] < self.pn for w in marks)

    def saw(self, st):
        """지금 초안의 글(글이 없으면 첨부)이 누를 때 이미 화면에 있던 것인가 — 그새 열쇠만 바뀌었다. 누른 뒤에 여기서 또
        친 똑같은 글은 판이 그대로라 누른 수로 가른다."""
        marks = [st["w"]] if st["t"].strip() else list(st["fw"].values())
        return bool(self.scr) and self.dv is not None and any(
            0 < w.get("rev", 0) <= self.dv and not (self.ally(w["scr"]) and w["pn"] >= self.pn) for w in marks)

    def load(self, st):
        """지금 초안의 글을 이 누름이 싣고 가면 그 글이 선 판(하나짜리 집합). 이 화면이 쓴 것이라도 글이 다르면 안 실은 것이다(앞 누름이 못 보내
        돌아온 글, 고쳐 치기 전 사본)."""
        return {st["w"]["rev"]} if _author(st) and st["t"].strip() == self.text and (self.wrote(st) or self.saw(st)) else set()

    def after(self, w, rev, now_rev):
        """`w` 가 적은 것이 이 누름이 못 본 것인가. 같은 화면이면 누른 뒤에 넣은 것, 아니면 누를 때 본 판 `rev` 보다 새것이다."""
        return w["pn"] >= self.pn if w and self.ally(w["scr"]) else (w["rev"] if w else now_rev) > rev

    def clears(self, x, st, rev):
        """됐으니 초안에서 뺄 첨부인가 — 실어 보낸 초안 첨부는 누가 언제 붙였든 뺀다. 남기면 다음 글에 또 실린다. 이슈 첨부(몇 번이고 보낼 수
        있다)와 이미 나가서 뺀 것(그새 취소해 돌아왔을 수 있다)은 이 누름이 못 본 것이면 남긴다. 안 실은 것은 늘 남는다."""
        n = str(x["id"])
        return n in self.ids or n in self.parts and not self.after(st["fw"].get(n), rev, st["rev"])


def _taken(st, run):
    """이 누름의 열쇠를 다른 화면이 가져갔거나 지웠나. 이 화면이 쓴 열쇠면 다음 글이 옛 열쇠로 온 것이라 새 글이다 — 다만 다른 화면이
    그 열쇠로 정말 보낸 줄이 있으면 이 화면의 빈 칸이 먼저 닿았을 뿐 글은 나갔다."""
    rows = [x for x in st["spent"] if x[0] == run.k]
    return bool(rows) and (not any(run.ally(x[3]) for x in rows) or any(x[1] and not run.ally(x[3]) for x in rows))


def _mine(st, run):
    """다른 화면이 가져간 것이 이 누름의 것인지 답하는 함수를 짓는다 — `at` 은 `spent` 의 자리이고, 안 주면 아직 보내는 중인 것이다.

    글은 쓴 이로 안다. 마지막으로 나간 이 화면의 누름 뒤, 이 누름 앞에 쓴 것이면 이 누름의 글이다. 못 보낸 누름은 글을 글 칸에 되돌려 놓으니
    바로 앞 누름까지만 보면 놓친다. 그 탓에 이미 거절을 받은 화면의 뒤 누름은 알고 누른 것이라 다시 안 막는다. 가져간 열쇠가 이 누름의
    열쇠보다 뒤에 난 것일 때만 그렇다. 그보다 뒤에 난 열쇠로 온 누름은 가져간 것을 알고 친 다음 글이다 — 그새 누른 적이 없으면 누른 수로는
    둘이 안 갈린다.
    첨부는 번호가 하나라도 겹치면 이 누름의 것이다. 나간 뒤에 난 열쇠로 왔으면 그 첨부만 뺀다(`_left`)."""
    born, end = {}, len(st["spent"])                  # 열쇠는 난 차례대로 나간다. 처음 나온 자리가 그 차례고, 안 나간 것은 맨 뒤다
    for i, x in enumerate(st["spent"]):
        born.setdefault(x[0], i)
    mark = born.get(run.k, end) if run.k else -1
    last = max((n for n in [st["done"].get(run.scr, 0), *(x[6] for x in st["spent"] if x[1] and run.ally(x[3]))] if n < run.pn), default=0)

    def mine(k, scr, took, ids=(), told=0, at=end):
        if not run.scr or run.ally(scr):
            return False
        text = took and took[0] == run.scr and last <= took[1] < run.pn and not 0 < told < run.pn and mark < born.get(k, end)
        return bool(text) or mark < at and not run.ids.isdisjoint(ids)
    return mine


def _left(st, run, unsent):
    """이 누름이 실은 초안 첨부 가운데 다른 누름으로 이미 나간 것. 화면은 옛 판을 합치거나 옛 글 칸을 되살리며 나간 사진을 다시 쥘 수 있다.
    `unsent` 는 `_unsent` 의 답이다."""
    return run.ids & {n for x in st["spent"] if x[1] not in ("", run.dn) and x[9] not in unsent for n in x[5]}


def _very(x, run, left):
    """이 누름의 글과 첨부가 모두 `spent` 의 줄 `x` 하나로 나갔거나 지워졌나. `left` 는 다른 줄로 나간 것을 이미 아는 첨부다. 모르면 거짓이다."""
    return bool(run.text or run.parts) and not run.new and run.parts - left <= set(x[5]) and x[8] == _print(x[0] or x[1], run.text)


def _unseen(x, run, left):
    """누를 때 본 판 뒤에 다른 화면이 똑같은 것을 보낸 줄인가. 어느 열쇠로 오든 두 번째다. 그 판을 보고 눌렀으면 알고 또 친 것이라 보낸다."""
    return bool(run.scr and run.dv is not None and x[1] and x[3] and not run.ally(x[3]) and x[2] > run.dv) and _very(x, run, left)


def _took(st, run):
    """이 누름의 글을 다른 화면이 가져간 `spent` 줄들의 자리."""
    mine = _mine(st, run)
    return [i for i, x in enumerate(st["spent"]) if mine(x[0], x[3], x[4], x[5], x[7], i)]


def _writer(st, run):
    """이 누름이 싣고 가는 글을 쓴 이(`_author`), 모르면 None. 누를 때 본 판에 서 있던 글의 임자다. 그 이가 그 뒤에 더 쳤으면 본 것은 옛
    글이라 모른다."""
    if not run.k:
        return None
    if run.dv is None:
        return _author(st) if st["k"] in run.keys else None
    now = [[*_author(st), st["w"]["rev"], run.dv + 1]] if _author(st) else []
    return next(([scr, pn] for scr, pn, last, end in reversed(st["past"] + now) if scr and last <= run.dv < end), None)


def _judge(st, runs, run):
    """이 누름을 들일까 → `mine` 쥔다, `again` 이미 나간 같은 누름이다, `spent`, None 은 아직 모른다(기다린다)."""
    if any(x[0] == run.k and x[1] == run.dn for x in st["spent"]):
        return "again"
    known = any(x[0] == run.k for x in st["spent"])
    if (run.wrote(st) or run.saw(st)) and (not run.k or known):
        run.keys.add(st["k"])                         # 화면이 새 열쇠를 아직 모른다
    mine, writer = _mine(st, run), _writer(st, run)
    whose, n = writer or ("", 0)
    theirs = whose and not run.ally(whose)            # 다른 화면의 글을 받아 보낸다. 그 화면이 그 글을 먼저 눌렀을 수 있다
    for r in runs:
        if r.k == run.k and r.dn == run.dn or not r.ids.isdisjoint(run.ids):
            return None                               # 답을 잃은 같은 누름, 같은 초안 첨부를 싣고 가는 것 — 끝나야 나갔는지 안다
        if not run.ally(r.scr) and (r.keys & run.keys or mine(r.k, r.scr, r.took) or st["k"] in run.keys and r.wrote(st)):
            return None                               # 같은 열쇠, 이 누름의 글을 싣고 가는 것, 지금 글의 임자
        if theirs and r.ally(whose) and n < r.pn:
            return None
        if run.dv is not None and run.scr and r.scr and not run.ally(r.scr) and (r.text, r.new or run.new) == (run.text, False) and run.parts <= r.parts:
            return None                               # 다른 화면이 똑같은 것을 보내는 중이다. 되면 이 누름은 둘째다
    left = _left(st, run, ())                         # 취소한 것인지는 여기서 못 묻는다. 거절한 뒤에 본다(`_refusal`)
    if _took(st, run) or theirs and n < st["done"].get(whose, 0) or any(_unseen(x, run, left) for x in st["spent"]):
        return "spent"
    if run.k and (_taken(st, run) or st["k"] and run.k != st["k"] and not known):
        return "spent"                                # 뒤엣것은 밀려난 열쇠다 — 오래 끊겼던 기기다
    run.took = writer
    return "mine"


def _claim(iid, run, judge=_judge):
    """열쇠를 쥔다 → `judge` 의 답, 앞 요청이 안 끝나면 `busy`. `mine` 이면 `_drop` 으로 놓는다. 상태를 지금 못 읽으면 도는 보내기만 보고
    들인다 — 초안을 못 읽는다고 글이 못 나가면 안 된다."""
    end = time.monotonic() + HOLD_WAIT_S
    with _cv:
        while True:
            runs = _runs.get(int(iid), [])
            try:
                st = _load(iid)
            except OSError:
                st = EMPTY
            how = judge(st, runs, run)
            if how == "mine":
                _runs[int(iid)] = [*runs, run]
            left = end - time.monotonic()
            if how or left <= 0:
                return how or "busy"
            _cv.wait(left)


def _drop(iid, run):
    """`_cv` 를 쥐고 부른다."""
    left = [r for r in _runs.get(int(iid), []) if r is not run]
    if left:
        _runs[int(iid)] = left
    else:
        _runs.pop(int(iid), None)
    _cv.notify_all()


@contextlib.contextmanager
def sending(iid, fields, files, name="img"):
    """글 칸의 글이 나가는 길을 감싼다. 폼의 `draft`(초안의 열쇠)를 먼저 쥔 화면의 누름만 몸통에 들이고, `fids` 의 초안 첨부(`d…`)를
    파일(`name` 칸)로 풀어 `files` 앞에 넣는다. 열쇠도 화면도 없는 요청은 그대로 지나간다.

    `dn` 은 누름의 번호, `scr`·`pn` 은 누른 화면과 그 화면의 몇째 누름인지다. 같은 화면의 겹친 누름은 함께 쥔다. 다른 화면은 다 끝난 뒤
    다시 본다. 같은 `dn` 이 다시 오면 답을 잃은 같은 누름이다. `once` 를 보는 길이면 몸통이 앞 답을 주고, 아니면 기억한 답을 준다. 다른
    `dn` 이라도 같은 `once` 의 행이 이미 있으면 둘째로 치지 않는다. `dv` 는 누를 때 화면이 맞춰 둔 판이다. 그 뒤에 다른 화면이 쓴 글은
    비울 때 남긴다. 없으면 열쇠를 쥔 때의 판으로 친다. 대화의 첫 글은 화면이 열쇠를 아직 몰라 `draft` 가 빌 수 있다. 그때는 제 글을 다른
    화면이 보내는 중이거나 보냈을 때만 기다리거나 거절하고, 행이 서면 제 글의 늦은 사본만 비운다."""
    one = sessionchat._one
    s, k, dn, once = Sending(dict(fields), list(files)), one(fields, "draft"), one(fields, "dn"), one(fields, "once")
    parts = [x.strip() for x in one(fields, "fids").split(",") if x.strip()]
    try:
        pn = one(fields, "pn")
        scr, pn = _who(one(fields, "scr"), pn if num(pn) is None else num(pn))
    except Bad:
        scr = None
    if not k and scr == "" and not any(FID_RE.fullmatch(x) for x in parts):
        yield s
        _off_sent(iid, s, sessionchat._text_field(fields, "text"))
        return
    if scr is None or (k or scr) and not KEY_RE.fullmatch(dn) or k and not KEY_RE.fullmatch(k):
        s.refused = 400, {"error": BAD_KEY}
        yield s
        return
    if not sessionchat.ONCE_RE.match(once) or one(fields, "when") in tracker.CHAT_DRAFT_STATES:
        once = ""                                    # 임시저장과 예약은 `once` 를 안 본다
    dv = num(one(fields, "dv"))
    run = _Run(k, dn, scr, pn, dv, parts, sessionchat._text_field(fields, "text"), bool(files))
    how = _claim(iid, run) if (k or scr) and on() else ""
    try:
        rev = dv if dv is not None else rev_of(iid) if k else 0      # 열쇠를 모르는 화면은 본 판도 없다
        rev = _ms() if rev is SAME else rev                          # 판 번호는 시각에서 난다
        if how == "busy":
            s.refused = 409, {"error": BUSY, "busy": True}
        elif how == "spent" and not _once_state(iid, once):
            s.refused = 409, _refusal(iid, run, how)
        elif how == "again" and not once:
            with _cv:
                s.refused = _answers.get((int(iid), k, dn))
            s.refused = s.refused or (409, _refusal(iid, run, how))
        if s.refused is None and run.ids:
            _unpack(iid, s, run, parts, once, name)
        yield s
    finally:
        if how == "mine":
            _settle(iid, run, s, rev)
        elif not how:
            _off_sent(iid, s, run.text, run.ids)


def _off_sent(iid, s, text, ids=frozenset()):
    """잇기를 끈 화면이 보낸 뒤 — 끄기 전에 둔 초안을 치운다. 두면 다시 켤 때 보낸 글이 글 칸에 선다. 나간 글에 없는 글은 다른 기기의 것일 수
    있어 진 글로 밀어 둔다. 못 치워도 보내기는 된 것이라 던지지 않는다."""
    try:
        if s.refused or not _made(s.got) or not rev_of(iid) or on():
            return
        with _cv:
            st = _load(iid)
            at, now, alt = _next(st), _ms(), _shed(st["alt"], text)
            if not st["t"].strip() and alt is st["alt"] and ids.isdisjoint(_ids(st["f"])):
                return
            if st["t"].strip() and st["t"].strip() not in text:
                alt = {"t": _join(alt["t"] if alt else "", st["t"]), "kind": st["kind"], "at": st["at"]}
            f = [x for x in st["f"] if str(x["id"]) not in ids]
            _save(iid, {**st, "t": "", "s": "", "at": 0, "kind": "", "held": False, "f": f, "alt": alt, "rev": at, "k": _new_key(),
                        "fw": {n: w for n, w in st["fw"].items() if n in _ids(f)}, "files": {n: {**m, "sent": now} if n in ids else m for n, m in st["files"].items()},
                        "spent": _spend(st, st["k"], "", at, "", _author(st), ids, text=text), **_written(st, {"scr": "", "pn": 0, "rev": at}, "")})
    except (OSError, sqlite3.Error) as e:
        print(f"[talkdraft] 끄기 전의 초안을 못 비웠다 {iid}: {type(e).__name__}", file=sys.stderr, flush=True)


def _same(st, run, took, unsent):
    """이 누름의 글과 첨부가 거절한 까닭이 된 줄 하나로 모두 나갔거나 지워졌나. 화면은 참일 때만 글을 버린다 — 모르면 거짓이다. 아무 데도 안 간
    줄(`unsent`)은 까닭이 못 된다. 다른 줄로 나간 첨부는 나간 것이고, 그런 첨부뿐인 누름은 버려도 잃는 것이 없다.

    까닭이 된 줄은 이 누름의 것을 가져간 줄(`took`), 못 본 사이 똑같은 것이 나간 줄, 이 누름의 열쇠로 나간 다른 화면의 줄이나 바로 이 누름의
    줄이다."""
    left = _left(st, run, unsent)
    return bool(left) and left == run.parts and not (run.text or run.new) or any(
        _very(x, run, left) and (i in took or _unseen(x, run, left) or x[0] == run.k and (x[1] == run.dn or run.k and not run.ally(x[3])))
        for i, x in enumerate(st["spent"]) if x[9] not in unsent)


def _refusal(iid, run, how):
    """거절의 답을 짓고, 거절한 까닭이 된 줄에 이 누름을 적는다 — 뒤의 누름은 이것을 보고 누른 것이다. 같은 누름이 다시 오면 또 거절한다."""
    out = {"error": SENT_ONCE if how == "again" else SPENT, "spent": True, "same": False}
    try:
        with _cv:
            st = _load(iid)
        unsent = _unsent(iid, st)
        with _cv:
            st = _load(iid)
            took = _took(st, run)
            out["same"] = _same(st, run, took, unsent) or how == "again" and any(x[1] == run.dn and x[9] not in unsent for x in st["spent"])      # 같은 누름은 같은 폼이다
            if any(st["spent"][i][7] < run.pn for i in took):
                _save(iid, {**st, "spent": [[*x[:7], max(x[7], run.pn), *x[8:]] if i in took else x for i, x in enumerate(st["spent"])]})
    except OSError:                                   # 못 적으면 다음 누름이 한 번 더 거절될 뿐이다
        return out
    here = st["t"].strip() == run.text if run.text else not run.ids.isdisjoint(_ids(st["f"]))
    return {**out, "error": FIRST} if how == "spent" and not out["same"] and (here or run.wrote(st)) else out


def _unpack(iid, s, run, parts, once, name):
    """초안 첨부를 파일로 푼다. 다른 누름으로 이미 나간 것은 뺀다. 뺀 뒤에 보낼 것이 없으면 둘째 누름이라 거절한다. 나간 적 없이 없어진 것이 있어도
    거절한다. 앞 답을 줄 행이 이미 서 있으면 둘 다 안 하고 있는 파일만 푼다(못 간 글은 새로 보내니 뺀다)."""
    with _cv:
        try:
            st = _load(iid)
            book = st["files"]
        except OSError:                               # 이름은 상태에만 있다. 이름을 잃어도 사진은 간다
            st, book = EMPTY, _salvage(iid)
    if _left(st, run, ()) and _once_state(iid, once) in ("", "failed"):
        left = _left(st, run, _unsent(iid, st))
        if left == run.parts and not (run.text or run.new):
            s.refused = 409, _refusal(iid, run, "spent")
            return
        with _cv:
            run.left, run.ids = left, run.ids - left
    own, rest = [x for x in dict.fromkeys(parts) if x in run.ids], [x for x in parts if not FID_RE.fullmatch(x)]
    if len(own) + len(rest) + len(s.files) > issue_file.MAX_UPLOAD_FILES:      # 보내기 몸통도 재지만 그때는 다 읽은 뒤다
        s.refused = 400, {"error": f"파일은 한 번에 {issue_file.MAX_UPLOAD_FILES}개까지다"}
    elif sum(book[x]["size"] for x in own if x in book) + sum(len(x.get("data") or b"") for x in s.files) > issue_file.MAX_UPLOAD_BYTES:
        s.refused = 400, {"error": f"파일 합계가 {issue_file.MAX_UPLOAD_BYTES // 1024 ** 2}MB 를 넘는다"}
    if s.refused:
        return
    got, gone = [], []
    for fid in own:
        one = _bytes(iid, fid, book[fid]) if fid in book else None
        if one is None:
            gone.append(fid)
        else:
            got.append({"name": name, "filename": one[1]["name"], "data": one[0]})
    if gone and _once_state(iid, once) in ("", "failed"):
        s.refused = 409, {"error": GONE, "gone": gone}
        return
    s.fields["fids"] = [",".join(rest)]
    s.files = got + s.files


def _settle(iid, run, s, rev):
    """열쇠를 놓는다. 행이 섰으면 쓴 열쇠로 적고, 실어 보낸 첨부와 진 글의 나간 토막을 덜고, 쥔 초안이면 이 누름이 본 글을 비운다. 못 적어도
    보내기는 된 것이라 던지지 않는다."""
    with _cv:
        mates = [r for r in _runs[int(iid)] if run.ally(r.scr)]
        try:
            if s.refused is None and _made(s.got):
                st, now = _load(iid), _ms()
                at = _next(st)                        # 비울 것이 없어도 올린다 — 다른 화면이 이 글이 나간 것을 보고 누르는지(`_unseen`)를 판으로 안다
                f = [x for x in st["f"] if not run.clears(x, st, rev)]
                files = _loosen(st["files"], st["f"], f, now)
                new = {**st, "f": f, "fw": {n: w for n, w in st["fw"].items() if n in _ids(f)}, "alt": _shed(st["alt"], run.text),
                       "files": {n: {**m, "sent": now} if n in run.ids else m for n, m in files.items()}}
                held = st["k"] and (st["k"] in run.keys or run.wrote(st) or run.text and st["t"].strip() == run.text)
                for k in dict.fromkeys([run.k, st["k"]] if held else [run.k]):       # 제 글이 옮겨 간 지금 열쇠로도 나간 것이다
                    new["spent"] = _spend(new, k, run.dn, at, run.scr, run.took if k == run.k else None, run.parts - run.left, run.pn, run.text,
                                          str(s.got[1].get("mid") or ""))
                if run.scr:
                    rest = {x: n for x, n in st["done"].items() if x != run.scr}         # 방금 쓴 화면을 맨 뒤로 — 앞에서부터 잊는다
                    new["done"] = dict([*rest.items(), (run.scr, max(run.pn, st["done"].get(run.scr, 0)))][-DONE_KEEP:])
                if held:
                    for r in mates:                   # 앞 누름이 아직 싣고 있는 것은 그 누름이 끝날 때 비운다. 지금 비우면 그것이 못 갔을 때 글이 없다
                        if r.pn < run.pn:
                            run.spare |= r.load(st)
                    new = _emptied(new, run, rev, at)
                    for r in mates:                   # 남은 글은 아직 안 끝난 같은 화면의 누름이 싣고 있는 것일 수 있다
                        if st["k"] in r.keys:
                            r.keys.add(new["k"])
                _answers[int(iid), run.k, run.dn] = s.got
                while len(_answers) > _ANSWERS_MAX:
                    _answers.popitem(last=False)
                new["rev"] = at
                _mem[int(iid)] = new
                _save(iid, new)
            else:
                for r in mates:
                    if r.pn > run.pn:
                        r.spare |= run.load(_load(iid))
        except OSError as e:
            print(f"[talkdraft] 보낸 초안을 못 비웠다 {iid}: {type(e).__name__}", file=sys.stderr, flush=True)
        finally:
            _drop(iid, run)


def _shed(alt, text):
    """진 글에서 나간 글이 통째로 품은 토막을 던 것. 화면의 `prune` 과 같다. 덜 것이 없으면 그대로다."""
    parts = re.split(r"\n\n+", alt["t"]) if alt and text else []
    if not any(x.strip() and x.strip() in text for x in parts):
        return alt
    t = "\n\n".join(x for x in parts if x.strip() and x.strip() not in text)
    return {**alt, "t": t} if t else None


def _emptied(st, run, rev, at):
    """이 누름이 본 글을 비우고 열쇠를 바꾼 상태. 남는 글은 누른 뒤에 넣은 것과, 다른 화면이 넣었는데 누를 때 못 본 것이다. 다만 보낸 글과 똑같은
    글은 누가 언제 올렸든 나간 글이다 — 누른 뒤에 여기서 또 친 것만 남긴다."""
    t, w = st["t"].strip(), st["w"]
    keep = t and (w.get("rev") in run.spare or run.after(w, rev, st["rev"]))
    if not (run.scr and w.get("scr")):                # 쓴 이를 모른다 — 보낸 글의 앞부분이면 늦은 사본으로 본다
        keep = keep and not run.text.startswith(t)
    elif t == run.text and not (run.ally(w["scr"]) and w["pn"] >= run.pn):
        keep = False
    new = {**st, "held": False, "k": _new_key()}
    if not keep:
        new.update(t="", s="", at=0, kind="", **_written(st, {"scr": run.scr, "pn": run.pn, "rev": at}, ""))
    return new


# ── 닫힌 임시 조수의 글을 조수로 ──────────────────────────────────────
def _join(a, b):
    """화면의 `draftJoin` 과 같다."""
    return f"{a.rstrip()}\n\n{b}" if a.strip() and b.strip() else b if b.strip() else a


def _both(a, b):
    return b if a.strip() in b else a if b.strip() in a else _join(a, b)


def move(iid, to, rev, text):
    """닫힌 임시 조수 `iid` 의 글과 첨부를 조수 `to` 의 초안 뒤에 붙이고 비운다 → (코드, 답). 닫힘은 연 화면마다 받으니 둘째부터는
    `{"ok", "none"}` 이다. `text` 는 부른 화면의 글이다 — 본 판이 지금 판이면 그것이 최신이고, 아니면 서버의 글과 합친다. 안 실렸으면
    (None) 서버의 글만 옮긴다.
    글이 비밀값에 걸리면 첨부만 옮기고 `held` 로 답한다. 부른 화면이 들고 있지 않거나 합쳐서만 걸린 글은 제자리에 남기고 `kept` 를 싣는다.
    규칙을 못 읽었으면 아무것도 안 옮긴다(`held` 와 `kept`). 상한을 넘는 첨부도 남긴다(`left`)."""
    with contextlib.closing(tracker.connect()) as conn:
        if not on(conn):
            return 200, {"held": "off"}
        closed = sessionchat.closed_temp(tracker.get(conn, iid))
        if closed is None or closed[1]["sec"] != to or tracker.get(conn, to) is None:
            return 409, {"error": "닫힌 임시 조수의 글만 그 조수로 옮긴다"}
    if len(text or "") > TEXT_MAX:
        return 400, {"error": "글이 너무 길다"}
    run = _Run("move")
    if _claim(iid, run, lambda _st, runs, _run: None if any("move" in r.keys for r in runs) else "mine") != "mine":
        return 409, {"error": BUSY, "busy": True}
    try:
        return _move(iid, to, rev, text)
    finally:
        with _cv:
            _drop(iid, run)


def _move(iid, to, rev, text):
    copied, lost = {}, []                             # 이슈 첨부 번호 → 조수 쪽에 새로 올린 것(못 옮겼으면 None)
    for _ in range(5):                                # 훑는 동안 어느 쪽이든 바뀌었으면 다시 짓는다
        with _cv:
            a, b = _load(iid), _load(to)
        if text is None:
            mine = a["t"]
        else:
            mine = text if rev == a["rev"] else _both(a["t"], text) if a["t"] or a["f"] else ""
        if not mine.strip() and not a["f"]:
            return 200, {"ok": True, "none": True}
        t, rest = _join(b["t"], mine), ""
        bad = _verdict(to, [("text", t)]) if mine.strip() else ""
        if bad == "secret":
            alone = _verdict(to, [("text", mine)])
            if alone == "rules":
                bad = alone
            else:                                     # 걸린 글이 품은 앞부분은 지운다. 부른 화면에 없는 글은 여기가 마지막이다
                rest = mine if not alone else "" if a["t"].strip() in (a["t"] if text is None else text) else a["t"]
        if bad == "rules":
            return 200, {"ok": True, "held": bad, "kept": True, "rev": a["rev"], "k": a["k"]}
        room = max(0, FILES_MAX - len(b["f"]))
        for x in a["f"][:room]:
            if isinstance(x["id"], int) and x["id"] not in copied:
                copied[x["id"]] = _copy(iid, to, x["id"])
                if copied[x["id"]] is None:
                    lost.append(x["name"])
        with _cv:
            if _load(iid) is not a or {k: v for k, v in _load(to).items() if k != "files"} != {k: v for k, v in b.items() if k != "files"}:
                continue
            if a["f"][:room] or rest != a["t"] or not bad and mine.strip():
                _hand_over(iid, to, a, _load(to), b["t"] if bad else t, copied, rest, a["f"][room:])
            now = _load(iid)
        out, left = {"ok": True, "rev": now["rev"], "k": now["k"]}, lost + [x["name"] for x in a["f"][room:]]
        out.update({"held": bad} if bad else {}, **({"kept": True} if rest.strip() else {}), **({"left": left} if left else {}))
        return 200, out
    return 409, {"error": BUSY, "busy": True}


def _copy(iid, to, fid):
    """임시 조수의 이슈 첨부는 조수의 첨부가 아니라 번호로 못 싣는다 — 바이트를 조수의 초안 첨부로 올린다."""
    import sentact
    try:
        with contextlib.closing(tracker.connect()) as conn:
            got = sentact._read_files(conn, iid, [fid])
        return upload(to, *got[0])[1].get("f") if got else None
    except (OSError, sqlite3.Error) as e:
        print(f"[talkdraft] 첨부를 못 옮겼다 {iid}/{fid}: {type(e).__name__}", file=sys.stderr, flush=True)
        return None


def _hand_over(iid, to, a, b, t, copied, rest="", stay=(), **over):
    """`iid` 의 첨부를 `to` 로 옮기고 `to` 의 글을 `t` 로, `iid` 의 글과 첨부를 `rest`·`stay` 로 한다. `over` 는 `to` 에 더 적을 칸이다.
    `_cv` 를 쥐고 부른다. 받는 쪽을 먼저 적는다 — 그 사이에 죽으면 두 번 있는 편이 없어지는 것보다 낫다."""
    now, f, files = _ms(), [], dict(b["files"])
    _mkdir(to)
    for x in a["f"][:len(a["f"]) - len(stay)]:
        if isinstance(x["id"], int):
            f += [copied[x["id"]]] if copied[x["id"]] else []
            continue
        with contextlib.suppress(FileNotFoundError):  # 원본이 없으면 초안에 안 넣는다
            with contextlib.suppress(OSError):        # 줄인 사본은 없을 수 있다
                os.link(_path(iid, x["id"], True), _path(to, x["id"], True))
            with contextlib.suppress(FileExistsError):
                os.link(_path(iid, x["id"]), _path(to, x["id"]))
            f.append(x)
            files[x["id"]] = {**a["files"][x["id"]], "at": now, "sent": 0}
    rev = _next(b)
    w = {"scr": "", "pn": 0, "rev": rev}  # 어느 화면의 누름도 이것을 못 봤다
    _save(to, {**b, "t": t, "f": b["f"] + f, "files": files, "rev": w["rev"], "k": b["k"] or _new_key(), "at": now, "kind": a["kind"] or b["kind"],
               "held": b["held"] and t == b["t"], "w": b["w"] if t == b["t"] else w, "fw": {**b["fw"], **dict.fromkeys(_ids(f), w)}, **over})
    src = {**a, "t": rest, "f": list(stay), "held": False, "up": {}, "rev": _next(a), "fw": {n: x for n, x in a["fw"].items() if n in _ids(stay)},
           "files": {n: m for n, m in a["files"].items() if n not in files}}
    if rest != a["t"]:
        src["w"] = {**w, "rev": src["rev"]}
    if not rest.strip():
        src.update(s="", at=0, kind="", k=_new_key())
    _save(iid, src)
    for n in a["files"]:
        if n in files:
            _unlink(_path(iid, n), _path(iid, n, True))


# ── 팀으로 올려 번호가 바뀐 이슈 ──────────────────────────────────────
def follow(old, new):
    """팀으로 올린 이슈의 쓰던 글과 첨부를 새 번호로 옮긴다(`teampromote.rebind_after_promote`). 대화는 새 번호에서 이어지고 화면의 요청은
    옛 번호를 새 번호로 돌리지 않는다(`console._forward_sealed` 는 CLI 만). 이슈 첨부 번호와 대신할 앞 글은 새 번호에서도 읽히니 그대로
    든다. 곁다리라 던지지 않는다. 다시 불러도 옛 자리가 비었으면 아무것도 안 한다."""
    old, new = int(old), int(new)
    try:
        if not os.path.isdir(_dir(old)):
            return
        for _ in range(5):
            with _cv:
                _cv.wait_for(lambda: old not in _runs, FOLLOW_WAIT_S)
                a, b = _load(old), _load(new)
                if old in _runs:                      # 안 끝나는 보내기 — 그 글을 새 번호에 두면 보낸 글이 다시 선다
                    break
            if not (a["t"].strip() or a["f"] or a["alt"]):
                return
            t, both = _join(b["t"], a["t"]), a["t"].strip() and b["t"].strip()
            if both and _verdict(new, [("text", t)]):
                break
            with _cv:
                if _load(old) is a and _load(new) is b and old not in _runs:
                    over = {} if both or not a["t"].strip() else {"s": a["s"], "at": a["at"]}
                    _hand_over(old, new, {**a, "alt": None}, b, t, {x["id"]: x for x in a["f"]}, stay=a["f"][max(0, FILES_MAX - len(b["f"])):],
                               alt=b["alt"] or a["alt"], **over)
                    return
        print(f"[talkdraft] 쓰던 글을 새 번호로 못 옮겼다 {old} → {new}", file=sys.stderr, flush=True)
    except Exception as e:  # noqa: BLE001 — 올리기는 이미 됐다
        print(f"[talkdraft] 쓰던 글을 새 번호로 못 옮겼다 {old} → {new}: {type(e).__name__}", file=sys.stderr, flush=True)


# ── 지우기 ────────────────────────────────────────────────────────────
def sweep(now=None):
    """기한이 지난 첨부, 초안, 빈 자리를 지운다. 보내는 중인 이슈는 건너뛴다."""
    now = _ms() if now is None else now
    try:
        names = os.listdir(base())
    except FileNotFoundError:
        return
    for n in names:
        if _NUM_RE.fullmatch(n):
            with _cv:                                 # 이슈마다 놓는다 — 치는 요청이 전부를 기다리지 않게
                if int(n) not in _runs:
                    _sweep_one(int(n), now)


def _sweep_one(iid, now):
    try:
        st = _load(iid)
    except OSError:                                   # 못 읽은 상태로는 무엇이 안 쓰이는지 모른다. 다른 이슈는 마저 훑는다
        return
    new = st
    if (st["t"] or st["f"] or st["alt"] or st["up"] or st["held"]) and now - st["rev"] > DRAFT_KEEP_MS:
        new = {**st, "t": "", "s": "", "f": [], "at": 0, "kind": "", "alt": None, "up": {}, "held": False, "k": _new_key(), "w": {}, "fw": {},
               "rev": max(st["rev"] + 1, now), "files": _loosen(st["files"], st["f"], [], 0)}
    used = set(_ids(new["f"]))
    files = {n: m for n, m in new["files"].items()
             if n in used or now - (m["sent"] or m["at"]) <= (SENT_KEEP_MS if m["sent"] else DRAFT_KEEP_MS if m.get("lost") else LOOSE_KEEP_MS)}
    if len(files) != len(new["files"]):
        new = {**new, "files": files}
    if new is not st:
        _save(iid, new)
    for d in (_dir(iid), os.path.join(_dir(iid), "f")):
        with contextlib.suppress(FileNotFoundError):
            for e in os.scandir(d):                   # 장부에 없는 것 — 쓰다 끊긴 임시 파일과 적기 전에 죽은 첨부. 올리는 중일 수 있어 한 시간 둔다
                if (e.name not in ("f", "state.json") and e.name.removesuffix(".s") not in files
                        and (e.name.removesuffix(".s") in st["files"] or now - e.stat().st_mtime * 1000 > LOOSE_KEEP_MS)):
                    _unlink(e.path)
    try:                                              # 판이 0 인 자리(첫 첨부를 올리는 중)는 상태에 때가 없다. 폴더의 나이도 본다
        last = max(new["rev"], *(x[2] for x in new["spent"]), *(os.stat(d).st_mtime * 1000 for d in (_dir(iid), os.path.join(_dir(iid), "f"))))
        full = os.listdir(os.path.join(_dir(iid), "f")) or set(os.listdir(_dir(iid))) - {"f", "state.json"}
    except FileNotFoundError:
        return
    if not files and not full and now - last > EMPTY_KEEP_MS and not (new["t"] or new["f"] or new["alt"]):
        shutil.rmtree(_dir(iid), ignore_errors=True)
        _mem.pop(iid, None)
        _cv.notify_all()


def tidy():
    """쓰기 길 끝에서 부른다. 10분에 한 번만 훑고 던지지 않는다."""
    global _swept
    with _cv:
        if _swept is not None and time.monotonic() - _swept < SWEEP_S:
            return
        _swept = time.monotonic()
    try:
        sweep()
    except Exception as e:  # noqa: BLE001 — 지우기는 곁다리다
        print(f"[talkdraft] 묵은 초안을 못 지웠다: {type(e).__name__}", file=sys.stderr, flush=True)
