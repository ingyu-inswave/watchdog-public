"""찍은 사진 묶음이 어느 회의록의 것인가(이슈 #20792, 설계서 3.2·3.3 절). 맞는지는 녹음의 시작과 끝으로만 잰다.

묶음의 `to` 는 붙은 때의 회의록이고 회의록이 합쳐지거나 되돌려져도 고쳐 쓰지 않는다 — 지금 어디에 보이는지는 `home` 하나가 푼다. `to` 로
바로 견주면 합친 회의록에서 사진이 사라지고, 되돌린 회의록을 지울 때 남의 사진을 지운다.

붙이고 떼는 일은 모두 `join.locked()` 안에서 한다. 그래야 재고 나서 붙이는 사이에 그 회의록이 지워지지 않는다. 「둘이 맞는다」 알림(`tell`)은
그 잠금을 나온 뒤에 보낸다. 회의 제목과 사진 속 글은 로그와 알림에 쓰지 않는다."""
import contextlib
import json
import math
import sqlite3
import sys
import time
import unicodedata

import apprec
import config
import defaults
import join
import joinfile
import meetings
import notify
import photos
import tracker

EDGE_S = 600                # 녹음을 켠 앞뒤로 이만큼은 앞 회의의 보드일 수 있어 묻는다
_AT_FORM = "%Y-%m-%dT%H:%M:%S"
DEDUP = "photoask:"
_MANY = {2: "둘", 3: "셋", 4: "넷"}

AUTO = defaults.Spec("photos.auto", "meetings", "맞는 회의록이 하나일 때",
                     "찍은 사진에 맞는 회의록이 하나뿐일 때 어떻게 할지 고른다. 둘 이상이거나 녹음을 막 켰을 때 찍은 것은 늘 묻는다.",
                     "select", (("auto", "저절로 붙인다"), ("ask", "물어보고 붙인다")), "auto", None)
NEAR = defaults.Spec("photos.near", "meetings", "회의가 끝나고 이만큼까지 그 회의로 본다",
                     "녹음이 끝난 뒤 이 시간 안에 찍은 사진은 그 회의의 것으로 본다.",
                     "select", (("15", "15분"), ("30", "30분"), ("60", "60분")), "30", None)
WAIT = defaults.Spec("photos.wait", "meetings", "회의록을 기다리는 시간",
                     "찍은 사진에 맞는 회의록이 아직 없을 때 기다리는 시간이다. 지나면 사진 메모로 남고, 거기서 직접 붙일 수 있다.",
                     "select", (("6h", "6시간"), ("1d", "하루"), ("2d", "이틀")), "2d", None)
READ = defaults.Spec("photos.read", "meetings", "사진을 글로 옮기기",
                     "사진을 받는 대로 글로 옮길지, 사진마다 「글로 옮기기」를 누를 때만 옮길지 고른다.",
                     "select", (("now", "받는 대로"), ("press", "누를 때만")), "now", None)
SETTINGS = (AUTO, NEAR, WAIT, READ)
_WAIT_S = {"6h": 6 * 3600, "1d": 86400, "2d": 2 * 86400}


def _prefs():
    """`{키: 값}`. 5분 일이 콘솔 밖에서 돌아 저장된 설정을 읽는다. 못 읽으면 공장값이다."""
    def read():
        try:
            with contextlib.closing(tracker.connect()) as conn:
                return {s.key: defaults.resolve_spec(conn, s).value for s in SETTINGS}
        except (sqlite3.Error, OSError):
            return {s.key: s.default for s in SETTINGS}
    return joinfile.shared(("photofit.prefs",), read)


@contextlib.contextmanager
def _steady():
    """회의록을 합치고 되돌리고 지우는 일을 세워 두고, 그 안에서는 합친 기록을 한 번만 읽는다. 잠금을 기다리는 사이에 바뀌었을 수 있어
    읽어 둔 것은 버리고 시작한다."""
    with join.locked(), joinfile.once():
        joinfile.forget()
        yield


def _failed(what, e):
    print(f"[photofit] {what}: {type(e).__name__}", file=sys.stderr, flush=True)      # 예외 글에 회의록 이름이 섞일 수 있다


def _unknown():
    return photos.Refused(404, "photo", "모르는 사진 묶음이다")


def _no_meeting():
    return photos.Refused(404, "meeting", "없는 회의록이다")


def _shot_at(rec):
    """찍은 때(epoch 초). 못 읽으면 0 — 맞는 회의록이 없는 것이 된다."""
    try:
        return time.mktime(time.strptime(rec["at"], _AT_FORM))
    except (ValueError, TypeError, OverflowError):
        return 0.0


def _say(ts):
    return time.strftime(_AT_FORM, time.localtime(ts))


def _waiting(rec):
    """맞는 회의록을 아직 기다리는 묶음인가 — 사람이 정했거나 이미 붙은 것은 아니다."""
    return rec.get("want") == "meeting" and not rec.get("to")


# ── 보이는 자리 ─────────────────────────────────────────────────────────────


def _part(parts, shot):
    """찍은 때가 든 나뉜 회의록. 녹음 사이에 찍었으면 앞선 것, 모두 뒤면 맨 앞의 것."""
    parts = sorted(parts, key=lambda p: p["at"])
    inside = [p for p in parts if p["at"] <= shot <= p["at"] + p["length"]]
    before = [p for p in parts if p["at"] <= shot]
    return (inside[:1] or before[-1:] or parts[:1])[0]["mid"]


def _top(mid, shot):
    """`mid` 를 가리키는 것이 지금 서는 회의록 — 합쳐졌으면 맨 위의 합친 회의록, 되돌린 합친 회의록이면 나뉜 회의록이다. 되돌린 뒤 그
    나뉜 것이 다시 합쳐졌을 수 있어 그 차례로 푼다. 합친 기록이 깨졌으면 `mid` 그대로다."""
    rec = join.load(mid)
    if rec and rec["undone"]:
        mid = _part(rec["parts"], shot)
    return join.parent(mid) or mid


def _denied(mid):
    """`mid` 의 것이 아니라고 했을 때 함께 아닌 회의록들 — 저와, 합쳐졌으면 그 합친 회의록. 되돌린 합친 회의록이면 거기 들었던 것 모두다."""
    rec = join.load(mid)
    mids = [mid, *(p["mid"] for p in rec["parts"])] if rec and rec["undone"] else [mid]
    return {*mids, *(join.parent(m) or m for m in mids)}


def home(rec):
    """지금 보이는 회의록의 id. 메모이거나 그 회의록이 없어졌으면 `""` — 사진은 메모로 남는다."""
    if not rec.get("to"):
        return ""
    mid = _top(rec["to"], _shot_at(rec))
    return mid if meetings.load_meta(mid) is not None else ""


def unsure(rec):
    """가리키는 회의록이 있는데 못 읽나 — 지금만 못 읽는 것이면 `"busy"`, 기록이 깨졌으면 `"torn"`, 읽히거나 없으면 `""`. `home` 은 이때도
    `""` 라, 지워도 되는지를 가르는 쪽이 함께 묻는다."""
    if not rec.get("to"):
        return ""
    try:
        with open(meetings._meta_path(_top(rec["to"], _shot_at(rec))), encoding="utf-8") as f:
            json.load(f)
    except (FileNotFoundError, NotADirectoryError):
        return ""
    except OSError:
        return "busy"
    except ValueError:
        return "torn"
    return ""


def _by_shot(recs):
    return sorted(recs, key=lambda r: (r["at"], r["id"]))


@joinfile.once()
def shown():
    """`{보이는 회의록: 묶음들}`, 찍은 차례 — 메모인 것은 `""` 에 있다. 화면 한 장이 여러 번 물어도 묶음을 한 번만 읽는다."""
    def make():
        out = {}
        for rec in _by_shot(photos.all_sets()):
            out.setdefault(home(rec), []).append(rec)
        return out
    return joinfile.shared(("photofit.shown", photos.root(), meetings.MEETINGS_DIR), make)


def on(mid):
    """그 회의록에 보이는 묶음, 찍은 차례."""
    return list(shown().get(mid, ())) if mid else []


@joinfile.once()
def asking(mid):
    """그 회의록의 머리에서 이 회의의 것이냐고 물을 묶음, 찍은 차례."""
    def asks(rec):
        got = verdict(rec)
        return got["act"] == "ask" and mid in got["mids"]
    return [r for r in shown().get("", ()) if _waiting(r) and asks(r)]


@joinfile.once()
def left_behind(mid):
    """이 회의록의 요약이 글을 읽었는데 이제 여기 없는 사진이 있나 — 옮겨 간 묶음은 `sum` 이, 지운 묶음은 회의록의 기록
    (`photoread.note` 의 `left`)이 안다. 재정리를 못 하는 회의록(합쳐진 것, 되돌린 것)에는 말할 것이 없다."""
    import photoread                    # photoread 가 이 모듈을 싣는다(순환)
    if join.closed(mid):
        return False
    return (any(mid in (r.get("sum") or ()) for at, recs in shown().items() if at != mid for r in recs)
            or bool(photoread.note(mid).get("left")))


# ── 맞는 회의록 ─────────────────────────────────────────────────────────────


def judge(at, heads, near_s):
    """`(맞다, 물어볼 것)` — `at` 에 찍은 사진과 `join.heads` 의 줄을 견준다. 녹음을 켠 앞뒤 10분은 앞 회의의 보드일 수 있어 묻고, 그 뒤부터
    끝나고 `near_s` 초까지는 맞다. 통화는 회의가 아니다."""
    heads = [h for h in heads if h["kind"] != "call"]
    return ([h for h in heads if h["at"] + EDGE_S <= at <= h["end"] + near_s],
            [h for h in heads if h["at"] - EDGE_S <= at < h["at"] + EDGE_S])


def _failed_rows(heads):
    """못 옮긴 녹음을 `join.heads` 의 줄로 — 회의는 있었는데 `heads` 에는 없다. 빼고 재면 남은 하나를 「하나뿐」으로 세어 사진이 다른 고객의
    회의록에 붙는다. `silent` 는 말소리가 없어 글이 될 일이 없는 것이다. 같은 녹음이 다른 길로 이미 회의록이 됐으면 뺀다."""
    made, out = {k for h in heads if h["mid"] for k in h["keys"]}, []
    for rec in apprec.all_recs():
        if rec["kind"] != "meeting" or rec["state"] != "failed":
            continue
        meta = join._rec_meta(rec)
        at, known = join.start_of("", meta)
        if known and join._key(at) not in made:
            out.append(join._head(meta, at, math.ceil(rec.get("secs") or 0), [join._key(at)], rid=rec["id"], silent=rec["why"] == "empty"))
    return out


def _rows():
    """견줄 회의록과 녹음의 줄 — `join.heads` 에 못 옮긴 녹음을 더한 것."""
    def make():
        heads = join.heads()
        return heads + _failed_rows(heads)
    return joinfile.shared(("photofit.rows", meetings.MEETINGS_DIR), make)


def _ended(head):
    """길이를 아직 못 잰 녹음은 관제소가 받기 시작한 때에 끝난 것으로 본다 — 폰은 녹음이 끝나야 보낸다."""
    if head["mid"] or head["length"]:
        return head
    rec = apprec.load(head["rid"])
    return {**head, "end": max(head["end"], rec["created"])} if rec else head


def verdict(rec):
    """기다리는 묶음을 어떻게 할까 — `{"act", "mids", "rid", "at", "sure"}`. 적지는 않는다.

    `act` 는 붙인다(`join`), 묻는다(`ask`), 그 녹음이 회의록이 되기를 기다린다(`wait`), 맞는 것이 없다(`none`)이다. `mids` 는 맞거나
    물어볼 회의록(녹음한 차례)이고, `rid` 는 기다리는 녹음, `at` 은 그 녹음(`wait` 이 아니면 첫 회의록)의 시작이다. `sure` 는 「맞다」 쪽
    하나뿐이라는 것이다 — 참이면서 `ask` 인 것은 설정이 「물어보고」라서다. 하나로 받는 중인
    회의록은 곧 합쳐지니 그것도 기다린다 — 둘이 맞아도 합쳐지면 물을 것이 없다. 못 옮긴 녹음은 다시 옮길 수 있어 기다린다. 말소리가 없는
    녹음은 기다리지 않지만, 그 회의의 사진일 수 있어 남은 하나에 저절로 붙이지도 않는다."""
    shot = _shot_at(rec)
    no = {m for n in rec.get("no") or () for m in _denied(n)}
    rows = [_ended(h) for h in _rows() if not h["mid"] or h["mid"] not in no]
    prefs = _prefs()
    sure, ask = judge(shot, rows, int(prefs[NEAR.key]) * 60)
    seen = sorted(sure + ask, key=lambda h: h["at"])
    fits = [h for h in seen if not h.get("silent")]
    late = [h for h in fits if not h["mid"]] or [h for h in fits if h["gid"]]
    act = ("none" if not fits else "wait" if late
           else "join" if len(seen) == 1 and sure and prefs[AUTO.key] == "auto" else "ask")
    first = (late or fits or [None])[0]
    return {"act": act, "mids": [h["mid"] for h in fits if h["mid"]], "rid": first["rid"] if late else "",
            "at": _say(first["at"]) if first else "", "sure": len(seen) == 1 and bool(sure)}


def settle(pid, now=None):
    """기다리는 묶음을 다시 재서 적는다 → 고친 기록에 `act`(`verdict` 의 것)를 더한 것. 붙었으면 `to` 가 찬다. 사람이 정했거나 이미 붙은
    묶음은 그대로이고 `act` 가 `""` 다. 다시 잰 묶음에는 맞는 회의록의 수 `fits` 도 온다. 그런 묶음이 없으면 None. 때가 지나도 물어볼 것은 메모로 돌리지 않는다."""
    rec = photos.load(pid)
    if rec and _waiting(rec):
        _warm()
    with _steady():
        return _settle(pid, now)


def _warm():
    """처음 보는 회의록의 길이를 잠금 앞에서 읽어 둔다(`join._read_length` 가 들고 있다) — 원문을 모두 읽는 동안 지우기와 합치기가 서지
    않게다."""
    join.heads()


def _settle(pid, now):
    """`_steady` 안에서만 부른다."""
    now = time.time() if now is None else now
    rec = photos.load(pid)
    if rec is None or not _waiting(rec):
        return rec and {**rec, "act": ""}
    got = verdict(rec)

    def write(r):
        was = dict(r)
        r["until"] = r.get("until") or int(now + _WAIT_S[_prefs()[WAIT.key]])
        if got["act"] == "join":
            r["to"] = got["mids"][0]
        elif got["act"] in ("wait", "none") and now > r["until"]:
            r.update(want="memo", why="over")
        return r != was                 # 5분마다 같은 것을 다시 쓰지 않는다
    rec = photos.update(pid, write)
    return rec and {**rec, "act": got["act"], "fits": len(got["mids"])}


def many(count):
    """「맞는 회의록이 둘이다」의 둘."""
    return _MANY.get(count, f"{count}개")


def _asks(rec):
    """사람이 골라야 하는 회의록의 수 — 묻지 않는 묶음이면 0."""
    got = verdict(rec) if _waiting(rec) else None
    return len(got["mids"]) if got and got["act"] == "ask" else 0


def tell(pid):
    """맞는 회의록이 둘 이상이라고 묶음마다 한 번 조용히 알린다. 하나를 묻는 것은 그 화면에서만 묻는다. 던지지 않는다. 잠금을 쥐지 않고
    부른다."""
    try:
        rec = photos.load(pid)
        count = _asks(rec) if rec and not rec.get("told") else 0
        if count < 2:
            return
        mine = []

        def mark(r):
            if r.get("told") or not _waiting(r):
                return False
            r["told"] = 1
            mine.append(1)

        photos.update(pid, mark)
        if mine:
            title, body = f"사진 {len(rec['shots'])}장을 어디에 붙일까", f"{rec['at'][11:16]} 에 찍었다. 맞는 회의록이 {many(count)}이다"
            try:
                # 갈래는 조용한 「결과」이고, 종류는 답하면 거두는 것(`retract.RETRACT_KINDS`)이어야 한다
                notify.emit_detail("report_ask", title, body=body, url=f"{config.OPS_SVC_BASE}/photos/{pid}", about=title, gist=body,
                                   lane="result", dedup=DEDUP + pid, burst=False)
            except Exception:
                photos.update(pid, lambda r: r.update(told=0))      # 다음 5분 일이 다시 보낸다
                raise
    except Exception as e:  # noqa: BLE001 — 물음은 사진 메모와 회의록에도 서 있다
        _failed("사진을 고르라고 못 알렸다", e)


def answered(row, now):
    """그 알림을 폰에서 거둘 때인가(`reg.notify_resolver`) — 지웠거나, 자리가 정해졌거나, 고를 것이 둘이 아니다. 회의록이 되기를 기다리는
    동안(`wait`)은 답한 것이 아니다 — 거두면 `told` 때문에 다시 못 알린다."""
    pid = str(row.get("dedup") or "").removeprefix(DEDUP)
    if not photos.ID_RE.fullmatch(pid):
        return False
    rec = photos.load(pid)
    if rec is None:         # 묶음 자리째 안 보이거나 기록이 깨졌으면 지운 것인지 모른다
        return photos.got(pid)["state"] == "gone"
    got = verdict(rec) if _waiting(rec) else None
    return got is None or got["act"] != "wait" and (got["act"] != "ask" or len(got["mids"]) < 2)


def _rejudge(now):
    """기다리는 묶음을 모두 다시 재고, 고를 것이 둘이면 알린다. 하나가 안 돼도 나머지는 본다."""
    pids = [r["id"] for r in photos.all_sets() if _waiting(r)]
    if not pids:
        return
    _warm()
    asks = []
    with _steady():
        for pid in pids:
            try:
                rec = _settle(pid, now)
                if rec and rec["act"] == "ask" and rec["fits"] >= 2 and not rec.get("told"):
                    asks.append(pid)
            except Exception as e:  # noqa: BLE001 — 묶음 하나의 탈이다
                _failed("사진 묶음을 못 쟀다", e)
    with joinfile.once():           # 알릴 것이 여럿이어도 회의록은 한 번만 읽는다. 잠금은 아니다
        for pid in asks:
            tell(pid)


def arrived(mid=""):
    """회의록이 섰거나 합쳐졌다. 정리 세션을 띄우기 **전에** 부른다 — 정리가 사진의 글을 읽는다. `mid` 만 보지 않고 기다리는 묶음을 모두
    다시 잰다 — 하나가 서면 그것을 기다리던 다른 짝의 답도 달라진다. 회의록은 이미 섰으니 던지지 않는다. 못 한 것은 5분 일이 다시 한다."""
    try:
        _rejudge(time.time())
    except Exception as e:  # noqa: BLE001
        _failed("찍은 사진을 못 맞춰 봤다", e)


def sweep(now):
    """5분 일 — 기다리는 묶음을 다시 재고, 받다 만 것을 치운다. `now` 는 epoch 초."""
    try:
        _rejudge(now)
    except Exception as e:  # noqa: BLE001 — 못 재도 치우기는 한다
        _failed("찍은 사진을 못 맞춰 봤다", e)
    photos.prune(now)


# ── 사람이 정한다 ───────────────────────────────────────────────────────────


def _change(pid, fn):
    rec = photos.update(pid, fn)
    if rec is None:
        raise _unknown()
    return rec


def move(pid, to):
    """다른 회의록으로 옮긴다. `to` 가 `""` 이면 메모로 뗀다. 사람이 정한 것이라 다시 저절로 붙이지 않는다. 앞의 자리는 `from_to` 에 남아
    그것으로 다시 옮기면 제자리다. 이미 거기 보이는 묶음과 이미 메모인 묶음은 그대로다."""
    def turn(r):
        if home(r) == to if to else r.get("want") == "memo" and not r.get("to"):
            return False
        r.update(want="memo", why="" if to else "moved", from_to=r.get("to") or "", to=to)

    with _steady():
        if to and meetings.load_meta(to) is None:
            raise _no_meeting()
        return _change(pid, turn)


def _let_go(rec):
    """저절로 붙은 것을 도로 놓는다 — 사람이 아니라고 누르는 사이에 붙었을 수 있다."""
    if rec.get("to"):
        rec.update(from_to=rec["to"], to="")


def not_this(pid, mid):
    """이 회의록의 것이 아니다 — 남은 것으로 다시 잰다(`settle` 의 답). 사람이 이미 자리를 정한 묶음은 옮기지 않는다."""
    if not apprec.MID_RE.match(mid or ""):
        raise _no_meeting()

    def deny(r):
        r["no"] = list(dict.fromkeys([*(r.get("no") or ()), mid]))
        if r.get("want") == "meeting" and home(r) in _denied(mid):
            _let_go(r)

    _warm()
    with _steady():
        _change(pid, deny)
        return _settle(pid, None)


def stay(pid):
    """기다리지 않는다, 둘 다 아니다 — 메모로 둔다. 사람이 이미 자리를 정한 묶음은 그대로다."""
    def keep(r):
        if r.get("want") != "meeting":
            return False
        _let_go(r)
        r.update(want="memo", why="chosen")

    with _steady():
        return _change(pid, keep)


def _fold(words):
    return unicodedata.normalize("NFC", words).casefold()


@joinfile.once()
def near_rows(rec, q=""):
    """옮길 회의록의 줄, 찍은 때와 가까운 것부터 — `{"mid", "no", "title", "start", "end", "gap", "here"}`. 손으로 고르는 것이라 통화와
    시작을 모르는 회의록도 있다.

    `gap` 은 초다. 찍기 전에 끝났으면 양수, 찍은 뒤에 켰으면 음수, 찍을 때 녹음 중이었으면 0, 시작을 모르면 None(맨 뒤)이다. `start` 를
    모르거나 길이를 몰라 `end` 를 모르면 `""`. `q` 의 낱말이 제목, 번호, 날짜에 모두 들어야 한다."""
    shot, here = _shot_at(rec), home(rec)
    heads = {h["mid"]: h for h in join.heads() if h["mid"]}
    words, rows = _fold(q).split(), []
    for m in meetings.shown_meetings():
        title = meetings._subject_of(m["id"], m) or m.get("title") or "회의록"
        text = _fold(meetings.find_words(m, title))
        if not all(w in text for w in words):
            continue
        h = heads.get(m["id"])
        gap = None if h is None else int(shot - h["end"] if shot > h["end"] else min(shot - h["at"], 0))
        rows.append({"mid": m["id"], "no": m.get("no"), "title": title, "start": _say(h["at"]) if h else "",
                     "end": _say(h["end"]) if h and h["length"] else "", "gap": gap, "here": m["id"] == here})
    return sorted(rows, key=lambda r: (r["gap"] is None, abs(r["gap"] or 0)))


def drop(pid):
    """묶음을 지운다 — 다 받은 묶음을 지우는 길은 모두 여기를 지난다. 그 글을 읽은 회의록의 `photos.md` 에서 글을 먼저 빼고 지운다.
    거꾸로 하면 사이에서 끊겼을 때 어느 회의록에 글이 남았는지 아는 것이 없다. 못 뺐어도 지운다."""
    import photoread                    # photoread 가 이 모듈을 싣는다(순환)
    with _steady(), photos.locked():
        try:
            rec = photos.load(pid) or {}
        except OSError as e:            # 못 읽어도 지운다
            rec = {}
            _failed("지울 사진의 글을 읽은 회의록을 못 찾았다", e)
        photoread.unread(pid, rec.get("sum") or ())
        photos.drop(pid)


# ── 회의록이 없어질 때 ──────────────────────────────────────────────────────


def before_delete(mid):
    """회의록을 지우기 앞에 사진을 어떻게 할지 정해 둔다 — 지운 뒤에는 무엇이 여기 보였는지 알 수 없다. 아무것도 안 고친다. `join.locked()`
    안에서 부르고, 지워진 뒤에 `after_delete` 에 넘긴다.

    여기 보이는 묶음은 함께 지우고 그 장수를 `shots` 에 적는다. 되돌린 합친 회의록은 저만 지워지므로 묶음을 지우지 않고, 그것을 가리키던 것을 지금 보이는 나뉜
    회의록으로 옮긴다. 합친 기록이 깨졌으면 되돌린 것인지 알 수 없어 지우지 않는다 — 사진은 메모로 남는다."""
    plan = {"mid": mid, "drop": [], "shots": 0, "point": {}, "parts": []}
    try:
        with _steady():
            rec = joinfile.load(meetings.MEETINGS_DIR, mid)     # 깨졌으면 던진다. `join.load` 는 여느 회의록으로 읽는다
            if rec and rec["undone"]:
                plan["parts"] = [p["mid"] for p in rec["parts"]]
                plan["point"] = {r["id"]: _top(mid, _shot_at(r)) for r in photos.all_sets()
                                 if r.get("to") == mid or mid in (r.get("no") or ())}
            else:
                gone = on(mid)
                plan["drop"], plan["shots"] = [r["id"] for r in gone], sum(len(r["shots"]) for r in gone)
    except Exception as e:  # noqa: BLE001 — 못 정한 사진은 메모로 남는다. 회의록은 지울 수 있어야 한다
        _failed("지울 회의록의 사진을 못 찾았다", e)
    return plan


def after_delete(plan):
    """`before_delete` 가 정한 대로 한다. 회의록은 이미 없으니 던지지 않는다 — 못 지운 묶음은 메모로 보인다."""
    old = plan["mid"]

    def point(part):
        def turn(r):
            if r.get("to") == old:
                r["to"] = part
            if old in (r.get("no") or ()):      # 아니라고 한 것도 따라간다 — 안 그러면 나뉜 회의록에 저절로 붙는다
                r["no"] = list(dict.fromkeys(n for m in r["no"] for n in (plan["parts"] if m == old else [m])))
        return turn

    for pid, do in [*((p, drop) for p in plan["drop"]),
                    *((p, lambda p, part=part: photos.update(p, point(part))) for p, part in plan["point"].items())]:
        try:
            do(pid)
        except Exception as e:  # noqa: BLE001 — 하나가 안 돼도 나머지는 한다
            _failed("지운 회의록의 사진을 못 치웠다", e)


def detach_all(mid):
    """회의록이 메모로 바뀐다 — 보이던 사진을 떼어 메모로 둔다. 던지지 않는다. 못 뗀 것도 회의록이 없어지면 메모로 보인다."""
    try:
        with _steady():
            for rec in on(mid):
                move(rec["id"], "")
    except Exception as e:  # noqa: BLE001 — 회의록은 이미 메모로 옮겨졌다
        _failed("메모로 바뀐 회의록의 사진을 못 뗐다", e)
