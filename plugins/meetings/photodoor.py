"""사진의 문(이슈 #20792 설계서 5·6절) — 핵심이 제공자 자리 둘로 부른다. 폰 앱은 `app_photo`(`Door`, 핵심 `appdoor` 가 앱 토큰을 잰 뒤),
브라우저는 `photo_note`(`Note`, 핵심 `photonote`)다. 저장은 `photos`, 짝짓기는 `photofit`, 글로 옮기기는 `photoread` 가 하고 여기는 넘기고
답을 짓는다. 때는 모두 관제소의 벽시계 `YYYY-MM-DDTHH:MM:SS` 다.

다 받은 순간마다 `_arrived` 가 짝을 맞추고 옮기는 세션을 부른다. 둘은 다시 불러도 결과가 같아, 응답을 못 들은 폰과 브라우저가 같은
요청을 다시 보내면 같은 답이 가고 세션은 하나다. 사진의 글, 파일 이름, 회의 제목은 로그에 싣지 않는다."""
import os
import re
import sys
import time

import apprec
import join
import joinfile
import meetings
import photofit
import photoread
import photos
from photos import Refused

_AT_FORM = "%Y-%m-%dT%H:%M:%S"
_AT_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
_NUM_RE = re.compile(r"[0-9]{1,12}")
_LINES = {"join": "회의록에 붙었다", "wait": "회의록이 되면 저절로 붙는다", "memo": "메모로 남겼다"}
_WAIT_T, _WAIT_SUB = "{} 무렵의 회의", "아직 회의록이 없다. 되면 저절로 붙는다"
_REC_T, _REC_SUB = "{} 녹음의 회의", "글로 옮기는 중. 회의록이 되면 저절로 붙는다"
DAY_ROWS = 2
_KEPT = {"phone": "이 폰이 보낸 사진이 아니라 관제소에서만 지울 수 있다",
         "meeting": "이미 회의록에 붙어 관제소에서만 지울 수 있다",
         "memo": "관제소에서 메모로 둔 사진이라 관제소에서만 지울 수 있다",
         "torn": "붙은 회의록의 기록이 깨져 관제소에서만 지울 수 있다",
         "broken": "누가 보냈는지 알 수 없어 지우지 않는다",
         "edited": "글을 고친 것이 있어 관제소에서만 지울 수 있다"}
FIND_ROWS = 10


def _bad():
    return Refused(400, "input", "보낸 값이 맞지 않는다")


def _no_meeting():
    return Refused(404, "meeting", "없는 회의록이라 다른 곳을 고른다")


def _say(ts):
    return time.strftime(_AT_FORM, time.localtime(ts))


def _log(what, e):
    print(f"[photodoor] {what}: {type(e).__name__}", file=sys.stderr, flush=True)      # 예외 글에 파일 이름과 회의 제목이 섞일 수 있다


def _arrived(pid):
    """다 받은 묶음의 짝을 맞추고 옮기기를 부른다. 어느 쪽이 져도 받기의 답은 그대로다 — 못 잰 것은 5분 일이 다시 잰다.
    잠금을 쥐지 않고 부른다(세션을 띄운다)."""
    for what, step in (("사진 묶음을 못 쟀다", photofit.settle), ("사진을 고르라고 못 알렸다", photofit.tell),
                       ("사진을 옮기기 시작하지 못했다", photoread.received)):
        try:
            step(pid)
        except Exception as e:  # noqa: BLE001 — 받기는 이미 끝났다
            _log(what, e)


def _stood(pid):
    """다 받은 묶음이 섰나. 못 읽으면 아니라고 본다 — 폰은 `state` 로 다시 묻는다."""
    try:
        return photos.load(pid) is not None
    except Exception as e:  # noqa: BLE001 — 조각은 이미 받았다
        _log("선 묶음을 못 읽었다", e)
        return False


def _meeting_say(mid):
    """회의록의 `(제목, 시작)` — 시작을 모르면 `""`. 없는 회의록이면 `("", "")`."""
    meta = meetings.load_meta(mid)
    if meta is None:
        return "", ""
    at, known = join.start_of(mid, meta)
    return meetings._subject_of(mid, meta) or meta.get("title") or "회의록", _say(at) if known else ""


@joinfile.once()
def _place(rec):
    """다 받은 묶음이 지금 어디에 있나 → `({"act","title","start","url"}, 맞을 수 있는 회의록 수)`. `act` 는 붙었다(`join`), 회의록을
    기다린다(`wait`), 물을 것이 있다(`ask`), 메모(`memo`)다. 읽기만 한다. 주소는 접두가 없다."""
    mine = f"/photos/{rec['id']}"
    mid = photofit.home(rec)
    if mid:
        title, start = _meeting_say(mid)
        return {"act": "join", "title": title, "start": start, "url": f"/meetings/{mid}"}, 1
    if rec.get("want") == "memo" or rec.get("to"):          # 가리키던 회의록이 없어졌으면 메모다
        return {"act": "memo", "title": "", "start": "", "url": mine}, 0
    got = photofit.verdict(rec)
    return {"act": "ask" if got["act"] == "ask" else "wait", "title": "", "start": got["at"], "url": mine}, len(got["mids"])


# ── 폰 앱 ──────────────────────────────────────────────────────────────────


def _new(data, query, phone_id):
    pid, to = data.get("id"), data.get("to", "")
    if (isinstance(to, str) and apprec.MID_RE.match(to) and photos.got(pid)["state"] == "none"
            and not photofit.home({"to": to, "at": ""})):
        raise _no_meeting()
    if photos.new(pid, data, phone=phone_id)["state"] == "ready":
        _arrived(pid)
    got = photos.got(pid)
    return {"state": got["state"], "got": got["got"]}


def _part(data, query, phone_id):
    pid, n, off = (query.get(k, "") for k in ("id", "n", "off"))
    if not photos.ID_RE.fullmatch(pid) or not _NUM_RE.fullmatch(n) or not _NUM_RE.fullmatch(off):
        raise _bad()
    try:
        size = photos.part(pid, int(n), int(off), data)
    finally:                # 다 찬 사진을 다시 보낸 것(409 `offset`)이 묶음을 세웠을 수 있다
        ready = _stood(pid)
        if ready:
            _arrived(pid)
    return {"got": size, "state": "ready" if ready else "receiving"}


def _state(data, query, phone_id):
    pid = data.get("id")
    got = photos.got(pid)
    out = {"state": got["state"], "got": got["got"], "place": None}
    if got["state"] == "ready":
        try:
            rec = photos.load(pid)
            out["place"] = _place(rec)[0] if rec else None
        except Exception as e:  # noqa: BLE001 — 받은 것은 그대로다
            _log("사진이 간 자리를 못 쟀다", e)
            del out["place"]
    return out


def _drop(data, query, phone_id):
    """앱의 「되돌리기」 — 그 폰이 보낸 것만 지운다. 다 받은 묶음은 회의록에 보이거나, 사람이 관제소에서 메모로 두었거나 글을 고쳤으면
    409 `late` 다. 묶음이나 가리키는 회의록의 기록이 깨졌어도 409 이고, 그 회의록을 지금만 못 읽으면 503 `busy`(다시 해 볼 일)다."""
    pid = data.get("id")
    if not isinstance(pid, str) or not photos.ID_RE.fullmatch(pid):
        return {}
    with join.locked(), joinfile.once():        # 재고 지우는 사이에 회의록에 붙거나 글이 고쳐지지 않게
        joinfile.forget()
        with photos.locked():
            rec = photos.load(pid) or photos._read(photos.in_root(), pid)      # 받는 중의 것까지 누가 보냈는지 본다
            if any(photos._read(top, pid) is None and not photos._missing(os.path.join(top, pid, "photo.json"))
                   for top in (photos.root(), photos.in_root())) and not photos._gone(pid):
                raise Refused(409, "late", _KEPT["broken"])
            if rec:
                stood = rec["state"] == "ready"
                why = ("phone" if not rec.get("phone") or rec["phone"] != phone_id
                       else "meeting" if stood and photofit.home(rec)
                       else "memo" if stood and rec.get("why") in ("moved", "chosen")
                       else "edited" if stood and any(s["edited"] for s in rec["shots"]) else "")
                if why:
                    raise Refused(409, "late", _KEPT[why])
                lost = photofit.unsure(rec) if stood else ""
                if lost == "torn":
                    raise Refused(409, "late", _KEPT["torn"])
                if lost:
                    raise Refused(503, "busy", "회의록을 지금 못 읽는다 — 잠시 뒤 다시")
            photofit.drop(pid)
    return {}


_ENDS = {"new": _new, "part": _part, "state": _state, "drop": _drop}


class Door:
    """제공자 `app_photo` — `call(끝, 본문, 질의, 폰 id) -> (HTTP 코드, 객체)`. 끝은 `new`·`part`·`state`·`drop` 이고 `part` 의 본문만
    바이트다. 거절은 계약의 오류 꼴로 답하고 그 밖의 예외는 올린다(`appdoor` 가 500, 507 로 접는다)."""

    @staticmethod
    def can():
        """사진을 받아 둘 자리에 쓸 수 있나. 아직 없는 폴더는 있는 위 폴더로 잰다(묻기만 해서 만들지 않는다)."""
        def writable(path):
            while not os.path.exists(path) and os.path.dirname(path) != path:
                path = os.path.dirname(path)
            return os.path.isdir(path) and os.access(path, os.W_OK | os.X_OK)
        return writable(photos.root()) and writable(photos.in_root())

    @staticmethod
    def call(end, data, query, phone_id):
        if not Door.can():
            return 409, {"error": "off", "message": "관제소가 지금 사진을 받지 못한다"}
        if end not in _ENDS:
            return 404, {"error": "path", "message": "모르는 주소다"}
        try:
            return 200, _ENDS[end](data, query, phone_id)
        except Refused as e:
            return e.code, {"error": e.word, "message": e.message, **e.extra}


# ── 브라우저 ────────────────────────────────────────────────────────────────


def _tm(start, now):
    """줄 오른쪽의 때 — 오늘이면 시각, 올해면 월일, 아니면 날짜. 모르면 `""`."""
    if not start:
        return ""
    if start[:10] == now[:10]:
        return start[11:16]
    return start[5:10] if start[:4] == now[:4] else start[:10]


def _row(found, now):
    no = found["no"]
    return {"to": f"meet:{found['mid']}", "ic": "mic", "t": found["title"],
            "sub": f"회의록 · M{no}" if isinstance(no, int) else "회의록", "tm": _tm(found["start"], now)}


def _shot(at):
    """짝을 맞춰 볼 때만 쓰는 가짜 묶음."""
    return {"id": "", "at": at, "to": "", "want": "meeting", "no": []}


class Note:
    """제공자 `photo_note` — 「어디에 넣을까」와 회의록 화면이 사진을 올리는 길. 거절은 `photos.Refused` 로 올린다(핵심 `photonote` 가
    답으로 바꾼다)."""

    @staticmethod
    def rows(at):
        """「회의」 묶음의 줄 — 기다리는 줄 하나와, 사진을 찍은 날의 회의록을 찍은 때와 가까운 것부터 둘까지. 바로 붙을 회의록이
        있거나(설정이 「물어보고」여도 같다) 둘이 맞으면 기다리는 줄 대신 그 회의록이 앞에 선다. 녹음을 막 켠 때의 하나는 앞 회의의
        사진일 수 있어 기다리는 줄을 함께 둔다. `at` 이 때가 아니면 지금으로 친다."""
        now = _say(time.time())
        if not isinstance(at, str) or not _AT_RE.fullmatch(at):
            at = now
        with joinfile.once():
            got = photofit.verdict(_shot(at))
            near = photofit.near_rows(_shot(at))
        fits = got["mids"] if got["act"] == "join" or got["act"] == "ask" and (len(got["mids"]) > 1 or got["sure"]) else []
        first = [r for r in near if r["mid"] in fits]
        day = [r for r in near if r["start"][:10] == at[:10] and r["mid"] not in fits]
        rows = [_row(r, now) for r in (first + day)[:DAY_ROWS]]
        if first:                                   # 「아직 회의록이 없다」가 사실이 아니다
            return rows
        known = got["act"] == "wait"                # 그 때의 녹음이 있고 아직 회의록이 아니다
        when = got["at"] if known else at
        return [{"to": "meet:wait", "ic": "hourglass_top", "t": (_REC_T if known else _WAIT_T).format(when[11:16]),
                 "sub": _REC_SUB if known else _WAIT_SUB, "tm": _tm(when, now)}, *rows]

    @staticmethod
    def find(q):
        """`q` 의 낱말이 모두 든 회의록 줄, 최근 것부터 열까지. 빈 글이면 없다."""
        if not isinstance(q, str) or not q.strip():
            return []
        now = _say(time.time())
        return [_row(r, now) for r in photofit.near_rows(_shot(now), q)[:FIND_ROWS]]

    @staticmethod
    def put(pid, n, data, at):
        """사진 한 장. 이미 선 묶음에 든 번호를 다시 올리면 아무것도 안 하고 받은 것으로 답한다 — 「넣기」의 답을 못 들은 브라우저가
        처음부터 다시 보낸다."""
        try:
            photos.put(pid, n, data, at)
        except Refused as e:
            rec = photos.load(pid) if e.word == "late" else None
            if rec is None or not any(s["n"] == n for s in rec["shots"]):
                raise

    @staticmethod
    def commit(pid, to, src):
        """올린 것을 `to`(`meet:wait`, `meet:<mid>`, `memo`)에 세운다 → `{"ok","go","line"}`. 고른 회의록이 없으면 404 `meeting` 이고
        올린 사진은 남는다(다른 자리를 골라 다시 부른다). 이미 선 묶음은 그대로 두고 지금 있는 자리를 답한다."""
        mid = to[5:] if to.startswith("meet:") and apprec.MID_RE.match(to[5:]) else ""
        if src not in ("share", "file") or not (mid or to in ("meet:wait", "memo")):
            raise _bad()
        with join.locked(), joinfile.once():        # 회의록을 지우고 합치는 일과 겹치지 않게
            joinfile.forget()
            if photos.load(pid) is None:
                if mid and not photofit.home({"to": mid, "at": ""}):
                    raise _no_meeting()
                photos.commit(pid, want="memo" if to == "memo" else "meeting", to=mid, src=src)
        _arrived(pid)
        try:
            rec = photos.load(pid)
            where, many = _place(rec) if rec else (None, 0)
        except Exception as e:  # noqa: BLE001 — 묶음은 이미 섰다. 실패로 답하면 다시 보낸다
            _log("사진이 간 자리를 못 쟀다", e)
            return {"ok": True, "go": f"/photos/{pid}", "line": _LINES["memo" if to == "memo" else "wait"]}
        if rec is None:
            raise Refused(410, "gone", "지운 사진 묶음이다")
        line = _LINES.get(where["act"]) or (f"맞는 회의록이 {photofit.many(many)}이다" if many > 1 else "이 회의의 사진인가")
        return {"ok": True, "go": where["url"], "line": line}
