"""보낼 마크 묶음(이슈 #20442) — 팀원 콘솔이 화면에 찍은 마크를 들고 있다가 관제소 담당자에게 이슈 하나로 보낸다.

묶음은 콘솔마다 하나이고 탭이나 폰이 여럿이어도 같은 것을 본다. 마지막으로 찍고 조용한 시간(`mark.quiet`)이 지나면 저절로, 사람이
보내면 10초 유예(`grace`) 뒤에 간다. 시간은 서버가 세서 화면을 옮기거나 닫아도 간다.

**상태는 파일 하나다.** 조작마다 `state.json` 을 잠금 안에서 읽고 고쳐 쓴다 — 메모리에 사본이 없어 콘솔이 언제 내려가도 다시 뜬 콘솔이
같은 것을 본다. 그림은 그 곁의 `<열쇠>.jpg`(자리가 둘 이상인 마크는 자리마다 `<열쇠>-<자리 번호>.jpg`)이고, 상태가 가리키지 않는 그림은 조작 끝에 지운다.

**보내기는 잠금 밖이다**(팀 서버가 1분 넘게 안 답할 수 있다). 때가 된 마크를 먼저 `jobs` 칸으로 옮겨 적고 제목·본문·그림 이름을 거기서 굳힌다.
부르는 동안 담고 빼는 것은 새 묶음만 건드리고, 도중에 죽으면 굳힌 글로 다시 불러 `newissue._sent_before` 가 같은 이슈를 찾는다.
다섯 번 실패하거나 담당자가 없으면 인박스에 담는다. 어느 길이든 마크는 이슈, 인박스, 이 폴더 중 한 곳에 있다.

`state.json` 칸: `marks`(담은 마크, 뺀 것은 `gone` 에 뺀 때) · `due`(저절로 갈 때) · `grace`(유예가 끝날 때, 유예가 아니면 null) · `quiet`(담을 때의
조용한 시간, 초) · `jobs`(보내는 중인 묶음) · `notes`(알림) · `recent`(이미 떠났거나 뺀 열쇠 — 늦게 온 되보내기가 되살리지 않게).

마크 하나에 자리가 둘 이상이면(이슈 #20568 판 4) 마크에 `places`·`screens` 가 더 들고 나머지 칸은 첫 자리를 비춘다 — 그 두 칸을 모르는 옛 코드로
되돌려도 첫 자리의 마크로 읽힌다. 자리가 하나면 두 칸이 없다.
"""
import contextlib
import hashlib
import json
import math
import os
import re
import secrets
import sys
import threading
import time
import traceback

import defaults
import inbox
import issue_file
import markreq
import newissue
import screensend
import sessionchat
import teamrange
import teamsync
import tracker
import wdhome

GRACE_S = 10                             # 사람이 보낸 뒤 되돌릴 수 있는 시간, 뺀 마크가 남는 시간
NOTE_S = 60                              # 간 묶음의 알림을 들고 있는 시간 — 안 간 알림(`STICKY`)은 사람이 닫을 때까지
RETRY_S = 30
TRIES = 5
IDLE_S = 60                              # 할 일이 없을 때 스레드가 다시 보는 간격
MAX_PICS = issue_file.MAX_UPLOAD_FILES   # 묶음 하나가 이슈 하나라 거기 붙는 첨부 수가 상한이다
MAX_MARKS = MAX_PICS
MAX_PIC = 8 * 1024 * 1024
RECENT = 200
STICKY = ("refused", "inbox")
KINDS = ("sent", "late", "picrefused", "queued", *STICKY)
_KIND_OF = {"sent": "sent", "piclate": "late", "picrefused": "picrefused", "queued": "queued", "refused": "refused"}

_KEY_RE = re.compile(r"[a-z0-9]{8,40}")
_PIC_FILE_RE = re.compile(r"([a-z0-9]{8,40}(?:-[1-9][0-9]?)?)\.jpg")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

_LOCK = threading.RLock()                # 상태 파일
_TICK = threading.Lock()                 # 보내기는 한 번에 하나
_WAKE = threading.Event()


class Refused(Exception):
    """지금은 못 하는 조작 — 409."""


def _dir():
    """묶음 폴더 — DB 곁이다(기본 설치는 `wdhome.path("markbatch")`). 사본 DB 로 뜬 콘솔이 산 콘솔의 묶음을 가져다 사본에 보내지 않게 한다."""
    live = os.path.realpath(tracker.DB_PATH) == os.path.realpath(wdhome.path("tracker.db"))
    d = wdhome.path("markbatch") if live else os.path.join(os.path.dirname(os.path.abspath(tracker.DB_PATH)), "markbatch")
    wdhome.refuse_live_in_test(d, "마크 묶음")
    return d


def _state_file():
    return os.path.join(_dir(), "state.json")


def _pic_file(stem):
    """그림 파일 — `stem` 은 마크의 열쇠이거나 `<열쇠>-<자리 번호>`(`_stems`)다."""
    if not _PIC_FILE_RE.fullmatch(stem + ".jpg"):
        raise ValueError("열쇠 꼴이 아니다")
    return os.path.join(_dir(), stem + ".jpg")


def _write(path, data):
    """700/600, 원자 교체."""
    os.makedirs(_dir(), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


# ── 상태 읽고 쓰기 ───────────────────────────────────────────────────────────

def _empty():
    return {"marks": [], "due": None, "grace": None, "quiet": defaults.factory("mark")["mark.quiet"] * 60, "jobs": [], "notes": [],
            "recent": []}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _str(d, *names):
    return all(isinstance(d.get(k), str) for k in names)


def _ints(v, n):
    return isinstance(v, list) and len(v) == n and all(map(_num, v))


def _good_places(m):
    """자리가 하나인 마크(두 칸이 없다)이거나, 둘 이상인 자리와 그 화면이 온전한가."""
    ps, cs = m.get("places"), m.get("screens")
    if "places" not in m and "screens" not in m:
        return True
    return (isinstance(ps, list) and len(ps) > 1 and isinstance(cs, list)
            and all(isinstance(c, dict) and _str(c, "path", "title") and all(c.get(k) is None or _num(c[k]) for k in ("vw", "vh")) for c in cs)
            and all(isinstance(p, dict) and _str(p, "kind", "selector", "excerpt", "note", "nopic") and isinstance(p.get("pic"), bool)
                    and type(p.get("n")) is int and 0 < p["n"] < 100 and type(p.get("s")) is int and 0 <= p["s"] < len(cs) and _num(p.get("masked"))
                    and all(k in p and (p[k] is None or _ints(p[k], n)) for k, n in (("rect", 4), ("shell", 2), ("win", 2))) for p in ps)
            and len({p["n"] for p in ps}) == len(ps))


def _good_mark(m):
    return (isinstance(m, dict) and _str(m, "key", "memo", "path", "title", "selector", "excerpt", "nopic")
            and bool(_KEY_RE.fullmatch(m["key"])) and bool(m["memo"]) and isinstance(m.get("pic"), bool)
            and all(m.get(k) is None or _num(m[k]) for k in ("vw", "vh", "gone")) and _num(m.get("masked"))
            and (m.get("rect") is None or _ints(m["rect"], 4)) and _good_places(m))


def _good_job(j):
    if not (isinstance(j, dict) and _str(j, "id", "title", "since", "made", "why") and _num(j.get("next")) and _num(j.get("tries"))):
        return False
    box = j.get("inbox")
    return (isinstance(j.get("marks"), list) and bool(j["marks"]) and all(map(_good_mark, j["marks"]))
            and (j.get("body") is None or isinstance(j["body"], str)) and isinstance(j.get("names"), dict)
            and all(isinstance(v, str) for v in j["names"].values())
            and (box is None or (isinstance(box, dict) and isinstance(box.get("done"), list))))


def _good_note(n):
    return isinstance(n, dict) and _str(n, "id", "kind", "why") and n["kind"] in KINDS and _num(n.get("at")) and _num(n.get("n"))


def _parse(raw):
    """파일 바이트 → (상태, 온전한가). 읽히는 것은 살린다."""
    s = _empty()
    try:
        d = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return s, False
    if not isinstance(d, dict):
        return s, False
    d = _filled(d)
    whole = True
    for k, good in (("marks", _good_mark), ("jobs", _good_job), ("notes", _good_note), ("recent", lambda v: isinstance(v, str))):
        v = d.get(k)
        s[k] = [x for x in v if good(x)] if isinstance(v, list) else []
        whole = whole and isinstance(v, list) and len(s[k]) == len(v)
    for k in ("due", "grace"):
        whole = whole and (d.get(k) is None or _num(d[k]))
        s[k] = d.get(k) if _num(d.get(k)) else None
    if _num(d.get("quiet")) and d["quiet"] > 0:
        s["quiet"] = d["quiet"]
    else:
        whole = False
    return s, whole


def _filled(d):
    """비어도 되는 칸이 아예 없는 항목에 빈 값을 채운다 — 뒤의 코드는 칸이 있다고 본다."""
    def fill(v, **blank):
        return [{**blank, **x} if isinstance(x, dict) else x for x in v] if isinstance(v, list) else v
    blank = {"vw": None, "vh": None, "rect": None, "gone": None}
    out = {**d, "marks": fill(d.get("marks"), **blank), "jobs": fill(d.get("jobs"), body=None, inbox=None),
           "notes": fill(d.get("notes"), issue=None, group=None)}
    for j in out["jobs"] if isinstance(out["jobs"], list) else []:
        if isinstance(j, dict):
            j["marks"] = fill(j.get("marks"), **blank)
            if isinstance(j["inbox"], dict):
                j["inbox"] = {"group": None, **j["inbox"]}
    return out


def _keys(s):
    return {m["key"] for m in s["marks"]} | {m["key"] for j in s["jobs"] for m in j["marks"]}


def _stems(m):
    """마크가 든 그림들의 파일 이름(`.jpg` 앞), 자리 차례로."""
    if "places" in m:
        return [f"{m['key']}-{p['n']}" for p in m["places"] if p["pic"]]
    return [m["key"]] if m["pic"] else []


def _held(s):
    """들고 있는 마크 전부 — 담은 것과 보내는 중인 것."""
    return [*s["marks"], *(x for j in s["jobs"] for x in j["marks"])]


def _pic_stems(s):
    return {f for m in _held(s) for f in _stems(m)}


def _npics(marks):
    return sum(len(_stems(m)) for m in marks)


def _listdir():
    try:
        return os.listdir(_dir())
    except FileNotFoundError:
        return []


def _set_aside(raw, s, now):
    """못 읽는 상태 파일을 그림과 함께 `broken-<때>` 로 치우고, 닫을 때까지 서는 알림을 세운다. 치우기를 다 하고 나서 새 상태를 쓴다."""
    name = f"broken-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    aside = os.path.join(_dir(), name)
    os.makedirs(aside, mode=0o700)
    _write(os.path.join(aside, "state.json"), raw)
    keep = _pic_stems(s)
    for f in _listdir():
        m = _PIC_FILE_RE.fullmatch(f)
        if m and m[1] not in keep:
            os.replace(os.path.join(_dir(), f), os.path.join(aside, f))
    print(f"[markbatch] 묶음 파일을 다 읽지 못해 {aside} 로 치웠다", file=sys.stderr, flush=True)
    s["notes"].append(_note("refused", now, why=f"보낼 마크를 적어 둔 파일이 깨져 다 읽지 못했다. 깨진 파일은 markbatch/{name} 에 남겼다."))
    _save(s)


def _load(now):
    try:
        with open(_state_file(), "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return _empty()
    s, whole = _parse(raw)
    if not whole:
        _set_aside(raw, s, now)
    return s


def _dumps(s):
    return json.dumps(s, ensure_ascii=False, sort_keys=True)


def _save(s):
    _write(_state_file(), _dumps(s).encode("utf-8"))


def _sweep(s):
    """상태가 가리키지 않는 그림과 쓰다 만 파일을 지운다. 그림은 잠금 안에서 쓰므로 담는 중인 그림을 지우지 않는다."""
    keep = _pic_stems(s)
    for f in _listdir():
        m = _PIC_FILE_RE.fullmatch(f)
        if (m and m[1] not in keep) or f.endswith(".tmp"):
            with contextlib.suppress(OSError):
                os.unlink(os.path.join(_dir(), f))


def _live(s):
    return [m for m in s["marks"] if m["gone"] is None]


def _forget(s, keys):
    s["recent"] = (s["recent"] + [k for k in keys if k not in s["recent"]])[-RECENT:]


def _settle(s, now):
    """때가 지난 것을 걷고 앞뒤를 맞춘다 — 되돌릴 시간이 지난 뺀 마크, 오래된 알림, 보낼 것이 없는데 남은 때."""
    out = [m for m in s["marks"] if m["gone"] is not None and m["gone"] + GRACE_S <= now]
    if out:
        s["marks"] = [m for m in s["marks"] if m not in out]
        _forget(s, [m["key"] for m in out])
    s["notes"] = [n for n in s["notes"] if n["kind"] in STICKY or n["at"] + NOTE_S > now]
    if not _live(s):
        s["due"] = s["grace"] = None
    elif s["grace"] is None and s["due"] is None:
        s["due"] = now + s["quiet"]


@contextlib.contextmanager
def _state(now):
    """잠금 안에서 읽고, 바뀌었으면 쓴다. 안에서 예외가 나면 아무것도 안 쓴다."""
    with _LOCK:
        s = _load(now)
        was = _dumps(s)
        _settle(s, now)
        yield s
        _settle(s, now)
        if _dumps(s) != was:
            _save(s)
        _sweep(s)


def _arm(s, now):
    """조용한 시간을 지금부터 새로 센다 — 유예는 풀린다."""
    s["grace"], s["due"] = None, now + s["quiet"]


def _note(kind, now, *, issue=None, why="", n=0, group=None):
    return {"id": secrets.token_hex(6), "kind": kind, "issue": issue, "why": why or "", "n": n, "group": group, "at": now}


# ── 화면이 읽는 것 ───────────────────────────────────────────────────────────

def goes_to(conn):
    """지금 찍는 마크가 가는 곳 — 담당자가 따로 있고 설정이 그대로면 `keeper`, 아니면 `inbox`."""
    return "keeper" if defaults.get(conn, "mark.to") == "keeper" and screensend.keeper(conn) else "inbox"


def status(now=None):
    """화면이 그릴 묶음 — 꼴은 계획 작업 2. `state` 는 유예(`grace`)가 보내는 중(`sending`)보다, 보내는 중이 기다림(`wait`)보다 먼저다.
    앞 묶음이 가는 동안 새로 담은 마크는 `state` 가 `sending` 이어도 `marks`·`due` 에 든다. `room` 은 더 담을 수 있는 그림 수이고 `full` 은 마크나
    그림이 찬 것이다. `marks` 줄의 `pic` 은 그림이 한 장이라도 있나(`GET /mark/pic/<열쇠>` 가 첫 그림이다), `whole` 은 자리 하나이고 화면 전체인가다."""
    now = time.time() if now is None else now
    with _LOCK:
        s = _load(now)
    _settle(s, now)
    live = _live(s)
    room = max(0, MAX_PICS - _npics(live))
    due = s["grace"] if s["grace"] is not None else s["due"]
    state = "grace" if s["grace"] is not None else "sending" if s["jobs"] else "wait" if live else "idle"
    notes = sorted(s["notes"], key=lambda n: (n["kind"] not in STICKY, n["at"] if n["kind"] in STICKY else -n["at"]))
    conn = tracker.connect()
    try:
        who = screensend.keeper(conn)
    finally:
        conn.close()
    return {"state": state, "n": len(live), "room": room, "full": len(live) >= MAX_MARKS or not room, "keeper": who,
            "marks": [{"key": m["key"], "memo": m["memo"], "title": m["title"], "whole": not m["selector"] and "places" not in m,
                       "pic": bool(_stems(m)), "nopic": "" if _stems(m) else m["nopic"], "places": markreq.count(m),
                       "screens": len({p["s"] for p in m["places"]}) if "places" in m else 1, "gone": m["gone"] is not None} for m in s["marks"]],
            "due": due, "due_text": time.strftime("%H:%M", time.localtime(due)) if due is not None else "", "now": now,
            "note": notes[0] if notes else None}


def mark_status(conn):
    """`GET /inbox/mark` 에 더할 칸 — `to`·`batch`. 팀에 든 적 없는 콘솔에는 없다(떠난 콘솔은 남은 묶음이 있을 수 있어 있다)."""
    if not teamrange.joined(conn) and not os.path.exists(_state_file()):
        return {}
    return {"to": goes_to(conn), "batch": status()}


def picture(key):
    """들고 있는 마크의 첫 그림 바이트, 없으면 None."""
    if not _KEY_RE.fullmatch(key or ""):
        return None
    with _LOCK:
        stems = next((_stems(m) for m in _held(_load(time.time())) if m["key"] == key), [])
        if not stems:
            return None
        try:
            with open(_pic_file(stems[0]), "rb") as f:
                return f.read()
        except FileNotFoundError:
            return None


# ── 담기 ─────────────────────────────────────────────────────────────────────

def _f(form, key):
    return (form.get(key) or [""])[0]


def _plain(t):
    """DB·JSON·본문 줄이 못 싣는 글자를 뺀다(제어 문자, 짝 없는 서로게이트). 줄바꿈과 탭은 남긴다."""
    return _CTRL_RE.sub("", t.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8", "replace").decode("utf-8"))


def _no_query(path):
    head, sharp, tail = path.partition("#")
    return head.partition("?")[0] + sharp + tail


def _readable(m):
    try:
        markreq.body([{**m, "pic": "a.jpg" if m["pic"] else ""}])
        return True
    except ValueError:
        return False


def _old_mark(form, files):
    """옛 폼(칸 `key`·`pic`·`nopic`·`masked`, 배포 때 떠 있던 묵은 탭) → (마크 dict, {파일 이름: 그림}, 까닭). 받는 카드가 도로 읽지 못할 칸은 여기서 비운다 — 담은 뒤에는 묶음이 그 칸 때문에 멈추지 않는다."""
    key, pic = _f(form, "key"), next((f["data"] for f in files if f["name"] == "pic"), None)
    if not _KEY_RE.fullmatch(key):
        return None, {}, "마크 열쇠가 아니다"
    m, why = inbox.parse_mark(_f(form, "payload"))
    if why:
        return None, {}, why
    nopic = _f(form, "nopic")
    if nopic not in ("", "user", "fail"):
        return None, {}, "그림 상태를 모른다"
    nopic = nopic or ("" if pic is not None else "fail")
    if not nopic and len(pic) > MAX_PIC:
        return None, {}, f"그림이 {MAX_PIC // 1024 // 1024}MB 를 넘는다"
    if not nopic and sessionchat.raster_type(pic) != "image/jpeg":
        return None, {}, "그림이 JPEG 가 아니다"
    m, why = _one(m, key, nopic, inbox._int(_f(form, "masked")) or 0)
    return m, {key: pic} if m and m["pic"] else {}, why


NO_MEMO = "메모가 비었다 — 무엇이 불편한지 한 줄 적어라"


def _one(m, key, nopic, masked):
    """거른 칸들 → (자리 하나인 마크, 까닭)."""
    for k in ("memo", "path", "title", "selector", "excerpt"):
        m[k] = _plain(m[k])
    m["memo"] = m["memo"].strip()
    if not m["memo"]:
        return None, NO_MEMO
    if nopic:
        m.update(excerpt="", path=_no_query(m["path"]))
    m.update(key=key, rect=list(m["rect"]) if m["rect"] else None, pic=not nopic, nopic=nopic, gone=None, masked=0 if nopic else masked)
    for drop in ({}, {"title": ""}, {"excerpt": ""}, {"selector": "", "rect": None}):
        m.update(drop)
        if _readable(m):
            break
    return m, None


def _new_mark(form, files):
    """작성자의 `POST /inbox/mark` 와 같은 폼(`id`·`payload`·`pic<n>`) → (마크 dict, {파일 이름: 그림}, 까닭).

    열쇠는 `id` 와 글의 지문이다. 답을 못 들은 브라우저는 그 뒤 더한 자리만 같은 `id` 로 또 보낸다 — `id` 만 열쇠면 그것이 앞의 마크를 덮거나
    「이미 떠난 열쇠」로 삼켜진다."""
    payload = _f(form, "payload")
    key = hashlib.sha256(f"{_f(form, 'id')}\0{payload}".encode("utf-8", "surrogatepass")).hexdigest()[:24]
    m, why = inbox.parse_mark(payload)
    screens, why = (None, why) if why else inbox.parse_screens(payload, m)
    places, why = (None, why) if why else inbox.parse_places(payload, m, screens)
    if why:
        return None, {}, why
    got = inbox.take_pics(places, {f["name"]: f["data"] for f in files})
    ps = [{k: p[k] for k in ("n", "s", "kind", "selector", "excerpt", "note")}
          | {k: list(p[k]) if p[k] else None for k in ("rect", "shell", "win")}
          | {"pic": p["n"] in got, "nopic": "" if p["n"] in got else p["shot"] or "fail", "masked": p["masked"] if p["n"] in got else 0} for p in places]
    if len(ps) == 1:
        p = ps[0]
        memo = m["memo"] + (f"\n{_plain(p['note'])}" if _plain(p["note"]) else "")      # 자리 하나의 본문에는 자리 메모 칸이 없다 — 적은 글을 버리지 않고 메모 끝에 붙인다
        m, why = _one({**markreq.lone(p, screens[p["s"]]), "memo": memo[:inbox.MARK_MEMO_MAX]}, key, p["nopic"], p["masked"])
        return m, {key: got[p["n"]]} if m and m["pic"] else {}, why
    for c in screens:
        c.update(path=_plain(c["path"]), title=_plain(c["title"]))
    for p in ps:
        p.update(selector=_plain(p["selector"]), excerpt="" if p["nopic"] else _plain(p["excerpt"]), note=_plain(p["note"]))
        if not p["selector"] or p["selector"].startswith("("):          # `(화면 전체)`·`(끌어 고름)` 을 흉내 낸 글은 도로 못 읽는다. CSS 선택자는 `(` 로 시작하지 않는다
            p.update(kind="whole", selector="", excerpt="", rect=None)
        if p["nopic"]:                                                  # 같은 화면에 그림이 남은 자리가 있어도 사람이 뺀 화면의 질의는 안 싣는다
            screens[p["s"]]["path"] = _no_query(screens[p["s"]]["path"])
    one, why = _one({**markreq.lone(ps[0], screens[ps[0]["s"]]), "memo": m["memo"]}, key, ps[0]["nopic"], ps[0]["masked"])
    if why:
        return None, {}, why
    return {**one, "places": ps, "screens": screens}, {f"{key}-{n}": b for n, b in got.items()}, None


def _fits(others, m):
    """`others` 에 `m` 을 더해도 상한 안인가 — 넘으면 거절한다."""
    if len(others) >= MAX_MARKS:
        raise Refused(f"한 번에 마크 {MAX_MARKS}개까지다. 담은 것을 먼저 보낸다")
    if _npics([*others, m]) > MAX_PICS:
        raise Refused(f"한 번에 그림 {MAX_PICS}장까지다. 담은 것을 먼저 보낸다")


def add(form, files, now=None):
    """`POST /mark/add` 몸통 → (code, 답). 같은 열쇠가 또 오면 한 마크다: 같은 마크면 그대로 두고(때도 유예도 안 건드린다), 메모를 고쳐
    다시 보낸 것(옛 폼)이면 바꾼다. 이미 떠났거나 뺀 열쇠는 담지 않는다."""
    now = time.time() if now is None else now
    m, pics, why = _new_mark(form, files) if _f(form, "id") else _old_mark(form, files)
    if why:
        return 400, {"error": why}
    key = m["key"]
    conn = tracker.connect()
    try:
        keeps = defaults.get(conn, "mark.to") == "keeper" and teamrange.joined(conn)
        quiet = defaults.get(conn, "mark.quiet") * 60
    finally:
        conn.close()
    try:
        with _state(now) as s:
            old = next((x for x in s["marks"] if x["key"] == key), None)
            if not (old == m or (old and old["gone"] is not None) or (old is None and key in _keys(s) | set(s["recent"]))):
                if not keeps:
                    raise Refused("마크를 내 인박스에 담는 콘솔이다. 화면을 새로 고치고 다시 찍는다")
                _fits([x for x in _live(s) if x is not old], m)
                for stem, data in pics.items():
                    _write(_pic_file(stem), data)
                if old is None:
                    s["marks"].append(m)
                else:
                    old.update(m)
                s["quiet"] = quiet
                _arm(s, now)
    except Refused as e:
        return 409, {"error": str(e), "batch": status(now)}
    _WAKE.set()
    return 200, status(now)


# ── 조작 ─────────────────────────────────────────────────────────────────────

def _op(s, op, key, now):
    live = _live(s)
    m = next((x for x in s["marks"] if x["key"] == key), None)
    if op == "send":
        if live and s["grace"] is None:
            s["grace"], s["due"] = now + GRACE_S, None
        elif not live and not s["jobs"]:
            raise Refused("보낼 마크가 없다")
    elif op == "undo":
        if s["grace"] is None:
            raise Refused("이미 보내고 있다. 되돌릴 수 없다" if s["jobs"] else "되돌릴 것이 없다")
        _arm(s, now)
    elif op == "drop":
        if m is None:
            raise Refused("이 마크는 이미 떠났거나 없다")
        if m["gone"] is None:
            m["gone"] = now
    elif op == "undrop":
        if m is None:
            raise Refused("되돌릴 시간이 지났다")
        if m["gone"] is not None:
            _fits(live, m)
            m["gone"] = None
            if not live:
                _arm(s, now)
    elif op == "dropall":
        for x in live:
            x["gone"] = now
    elif op in ("hold", "release"):
        # 메모 상자가 열려 있다(`hold`)와 닫았다(`release`) — 둘 다 지금부터 새로 센다. 조용한 시간이 1분보다 짧을 수 없어 마지막 `hold` 뒤
        # 60초 동안은 안 가고, 알림이 끊기면 거기서 조용한 시간이 지난 뒤 간다. 사람이 이미 보낸 유예는 안 건드린다.
        if live and s["grace"] is None:
            _arm(s, now)
    elif op == "hush":
        # 화면이 본 알림만 지운다 — 누르는 사이 새로 선 알림이 안 보인 채 걷히지 않게 화면이 그 번호(`note.id`)를 싣는다
        shown = key or (status(now)["note"] or {}).get("id")
        s["notes"] = [n for n in s["notes"] if n["id"] != shown]


OPS = ("send", "undo", "drop", "undrop", "dropall", "hold", "release", "hush")


def act(form, now=None):
    """`POST /mark/op` 몸통 → (code, 답). 지금 못 하는 것은 409 `{"error", "batch"}`."""
    now = time.time() if now is None else now
    op = _f(form, "op")
    if op not in OPS:
        return 400, {"error": "모르는 조작이다"}
    try:
        with _state(now) as s:
            _op(s, op, _f(form, "key"), now)
    except Refused as e:
        return 409, {"error": str(e), "batch": status(now)}
    _WAKE.set()
    return 200, status(now)


# ── 보내기 ───────────────────────────────────────────────────────────────────

def _new_job(marks, now):
    """보낼 마크를 굳힌다 — 제목·본문·그림 이름은 여기서 한 번 정하고 다시 부를 때 그대로 쓴다(같은 요청으로 알아보는 잣대다).
    그림 이름의 번호는 묶음 안의 자리를 차례로 센 것이고, `names` 의 열쇠는 그림 파일 이름이다(`_stems`)."""
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    names, rows, k = {}, [], 0

    def shot(p, stem):
        nonlocal k
        k += 1
        if p["pic"] and os.path.exists(_pic_file(stem)):
            names[stem] = f"mark-{stamp}-{k}.jpg"
            return {**p, "pic": names[stem]}
        return {**p, "pic": "", **({"nopic": "fail", "masked": 0} if p["pic"] else {})}
    for m in marks:
        rows.append({**m, "places": [shot(p, f"{m['key']}-{p['n']}") for p in m["places"]]} if "places" in m else shot(m, m["key"]))
    job = {"id": secrets.token_hex(6), "marks": marks, "names": names, "title": markreq.title(marks), "body": None, "why": "",
           "since": teamsync.plus(None, -newissue.SAME_SEC), "made": tracker._now(), "tries": 0, "next": now, "inbox": None}
    try:
        job["body"] = markreq.body(rows)
    except ValueError as e:
        job["why"] = f"보낼 글을 짓지 못했다({e})."
    return job


def _pictures(job):
    out = []
    for stem in (f for m in job["marks"] for f in _stems(m)):
        name = job["names"].get(stem)
        if name:
            with contextlib.suppress(FileNotFoundError), open(_pic_file(stem), "rb") as f:
                out.append({"name": "files", "filename": name, "data": f.read()})
    return out


def _edit_job(job, now, **kw):
    """보내는 중인 묶음의 칸을 고쳐 적는다 — `job`(잠금 밖의 사본)과 파일 둘 다."""
    job.update(kw)
    with _state(now) as s:
        s["jobs"] = [job if j["id"] == job["id"] else j for j in s["jobs"]]


def _finish(job, note, now):
    with _state(now) as s:
        s["jobs"] = [j for j in s["jobs"] if j["id"] != job["id"]]
        s["notes"].append({**note, "n": len(job["marks"])})


def _answer_note(ans, now):
    """`_to_keeper` 의 200 답 → 알림, 모르는 답이면 None. 그림을 이 콘솔에서 못 붙였으면 간 이슈라도 그림이 안 간 것이다."""
    kind, why = _KIND_OF.get(ans["team"]), ans["why"]
    if kind in ("sent", "late") and ans["failed"]:
        kind, why = "picrefused", f"그림 {len(ans['failed'])}장을 붙이지 못했다({ans['failed'][0]['why']})"
    return _note(kind, now, issue=ans["issue"], why=why) if kind else None


def _sent_already(job, now):
    """앞선 부르기가 이슈를 만들고 나서 실패했으면 그 이슈의 알림, 아니면 None — 같은 마크가 이슈와 인박스 두 곳에 살지 않게."""
    conn = tracker.connect()
    try:
        iid = newissue._sent_before(conn, job["title"], job["body"], tracker.MARK_SEND_SRC, job["since"])
        if iid is None:
            return None
        files = {f["name"]: f["id"] for f in tracker.files_for(conn, iid)}
        lost = [n for n in job["names"].values() if n not in files]
        if not teamrange.is_team_id(conn, "issue", iid):
            wait = newissue._pending(conn, iid)
            if wait and wait["state"] != "held":
                return _note("queued", now, issue=iid)
            return _note("refused", now, issue=iid, why=wait["error"] if wait else newissue._not_sent_why(conn, iid))
        if lost:
            return _note("picrefused", now, issue=iid, why=f"그림 {len(lost)}장을 붙이지 못했다")
        late = any(not teamrange.is_team_id(conn, "issue_file", fid) for fid in files.values())
        return _note("late" if late else "sent", now, issue=iid)
    finally:
        conn.close()


def _payload(m):
    """마크 → 인박스에 담을 글. 자리마다의 글은 다 싣고 그림은 안 싣는다(인박스 조각에는 그림이 안 간다)."""
    def box(v, names):
        return dict(zip(names, v)) if v else None
    out = {**{k: m[k] for k in ("memo", "path", "title", "selector", "excerpt", "vw", "vh")}, "rect": box(m["rect"], "xywh")}
    if "places" in m:
        out.update(screens=m["screens"], places=[
            {**{k: p[k] for k in ("n", "s", "kind", "selector", "excerpt", "note")}, "rect": box(p["rect"], "xywh"),
             "shell": box(p["shell"], ("vw", "vh")), "win": box(p["win"], ("vw", "vh"))} for p in m["places"]])
    return json.dumps(out)


def _piece(m):
    """이 마크로 `inbox.handle_mark` 가 만들 조각의 (제목, 본문)."""
    payload = _payload(m)
    parsed, _why = inbox.parse_mark(payload)
    screens, why = inbox.parse_screens(payload, parsed) if parsed else (None, "-")
    places, why = (None, why) if why else inbox.parse_places(payload, parsed, screens)
    if why:
        return None
    title, rest = inbox._split(parsed["memo"])
    return title, inbox.mark_body(parsed, places=places, screens=screens) + (f"\n\n{rest}" if rest else "")


def _inbox_has(m, job, done):
    """이 마크가 이미 인박스에 담겼나 — 담고 나서 적기 전에 죽었으면 같은 조각이 적힌 것보다 하나 많다."""
    piece = _piece(m)
    conn = tracker.connect()
    try:
        group = inbox.open_mark_group(conn)
        rows = tracker.list_ideas(conn) + (tracker.list_ideas(conn, parent_id=group["id"]) if group else [])
    finally:
        conn.close()
    here = sum((r["title"], r["body"]) == piece and r["created"] >= job["made"] for r in rows)
    return here > sum(x["key"] in done and _piece(x) == piece for x in job["marks"])


def _to_inbox(job, now):
    """담당자에게 못 보낸 묶음을 인박스에 하나씩 담는다 → 다 담았나. 담을 때마다 적어 다시 부르면 남은 것부터 잇는다."""
    if job["inbox"] is None:
        _edit_job(job, now, inbox={"done": [], "group": None})
    box = job["inbox"]
    for m in job["marks"]:
        if m["key"] in box["done"]:
            continue
        if not _inbox_has(m, job, box["done"]):
            code, ans = inbox.handle_mark(_payload(m))
            if code == 400:                              # 되풀이해도 같은 거절이다 — 메모만이라도 담는다
                code, ans = inbox.handle_mark(json.dumps({"memo": m["memo"], "path": "/"}))
            if code != 200:
                raise RuntimeError(ans.get("error") or f"인박스가 {code} 로 답했다")
            box = {**box, "group": ans["group"]}
        box = {**box, "done": [*box["done"], m["key"]]}
        _edit_job(job, now, inbox=box)
    if box["group"] is None:
        conn = tracker.connect()
        try:
            box = {**box, "group": (inbox.open_mark_group(conn) or {}).get("id")}
        finally:
            conn.close()
    _finish(job, _note("inbox", now, why=job["why"], group=box["group"]), now)


def _call(job):
    """`_to_keeper` 한 번 → (code, 답, 까닭). 예외는 500 으로 친다 — 이슈가 생겼을 수 있고, 다시 부르면 그것을 찾는다."""
    try:
        code, ans, _loc = newissue._to_keeper(job["title"], job["body"], _pictures(job), src=tracker.MARK_SEND_SRC, since=job["since"])
        return code, ans, ans.get("why") or f"답 {code}"
    except Exception as e:                               # noqa: BLE001
        traceback.print_exc()
        return 500, {}, str(e) or e.__class__.__name__


def _send(job, clock):
    """묶음 하나를 한 번 보내 본다 — 담당자에게, 안 되면 인박스에. 부르기 전에 몇 번째인지와 다음 때를 적는다: 부르는 도중 콘솔이 죽어도
    끝없이 되풀이하지 않고, 다시 뜬 콘솔이 곧바로 겹쳐 부르지 않는다(그 사이 팀 사본이 앞서 만든 이슈를 받아 온다)."""
    if job["inbox"] is None and job["body"] is not None:
        code, why = 500, job["why"] or "보내는 도중 콘솔이 꺼졌다"
        if job["tries"] < TRIES:
            _edit_job(job, clock(), tries=job["tries"] + 1, next=clock() + RETRY_S)
            code, ans, why = _call(job)
            note = _answer_note(ans, clock()) if code == 200 else None
            if note is not None:
                _finish(job, note, clock())
                return
        if code == 400:
            why = why.split(". ")[0].rstrip(".") + "."   # 뒤 문장은 보내기 창에서 보낼 곳을 다시 고르는 사람의 말이다
        elif job["tries"] < TRIES:
            _edit_job(job, clock(), next=clock() + RETRY_S, why=why)
            return
        else:
            why = f"{TRIES}번 보내려 했으나 이 콘솔에서 실패했다({why})."
        if job["tries"] > 1:
            note = _sent_already(job, clock())
            if note is not None:
                _finish(job, note, clock())
                return
        _edit_job(job, clock(), why=why, inbox={"done": [], "group": None})
    _to_inbox(job, clock())


def tick(now=None):
    """때가 된 일을 한 번 처리하고 다음 때를 준다(할 일이 없으면 None)."""
    now, t0 = time.time() if now is None else now, time.monotonic()

    def clock():                                         # 보내기가 오래 걸려도 알림과 다음 때는 끝난 시각으로 센다
        return now + time.monotonic() - t0
    with _TICK:
        with _state(now) as s:
            at = s["grace"] if s["grace"] is not None else s["due"]
            if at is not None and at <= now:
                live = _live(s)
                s["jobs"].append(_new_job(live, now))
                s["marks"] = [m for m in s["marks"] if m["gone"] is not None]
                _forget(s, [m["key"] for m in live])
            jobs = [j for j in json.loads(_dumps(s))["jobs"] if j["next"] <= now]
        for job in jobs:
            try:
                _send(job, clock)
            except Exception:                            # noqa: BLE001 — 묶음 하나의 실패가 다른 묶음을 막지 않는다
                traceback.print_exc()
                _edit_job(job, clock(), next=clock() + RETRY_S)
        with _LOCK:
            s = _load(now)
        _settle(s, now)
        times = [s["grace"], s["due"], *(j["next"] for j in s["jobs"]), *(m["gone"] + GRACE_S for m in s["marks"] if m["gone"] is not None)]
        return min((t for t in times if t is not None), default=None)


def _loop():
    while True:
        _WAKE.clear()                                    # 보기 전에 내린다 — 보는 사이 담은 것은 다음 바퀴가 바로 본다
        try:
            at = tick()
        except Exception:                                # noqa: BLE001 — 고리는 죽지 않는다
            traceback.print_exc()
            at = time.time() + RETRY_S
        _WAKE.wait(IDLE_S if at is None else min(IDLE_S, max(0.1, at - time.time())))


def start_thread():
    """콘솔이 뜰 때 부른다 — 데몬 스레드 `mark-batch`. 팀에 안 든 콘솔에서도 뜬다(합류한 뒤 다시 띄우지 않아도 되게). 할 일이 없으면 파일도 폴더도
    안 만든다."""
    th = threading.Thread(target=_loop, name="mark-batch", daemon=True)
    th.start()
    return th
