"""고를 할 일의 라우트, 정리 완료 알림, 목록 상태, 거두기 판정(이슈 #20788, 설계 3.4·3.7).

`picks` 가 기록과 판을 맡고 여기는 바깥과 닿는 쪽이다. 라우트 함수는 `(code, dict)` 를 돌려주고 실패는
`{"ok": false, "why": …}` 다. 수를 세고 알림 글을 짓는 것은 콘솔이다 — 정리 세션이 세면 틀릴 수 있다."""
import contextlib
import json
import os
import re
import sqlite3

import config
import defaults
import join
import meetings
import notify
import photo_page
import photoread
import picks
import reply
import tracker
import ui

PICK_ASK = defaults.Spec("meetings.pick_ask", "meetings", "할 일 알림",
                         "회의록 정리가 끝났을 때 「답 필요」(소리)로 알리는 조건. 내 몫이 있을 때만 알리거나, 담당이 정해지지 않은 "
                         "것만 있어도 알리거나, 늘 조용히 알린다.",
                         "select", (("mine", "내 몫이 있을 때"), ("unset", "담당 미정이 있어도"), ("off", "쓰지 않는다")),
                         "mine", None)
SETTINGS = (picks.ME, PICK_ASK)
DEDUP = "meetpick:"


def _no(code, why):
    return code, {"ok": False, "why": why}


def _route(fn):
    """라우트 공통 — 없는 회의록 404, 요청의 꼴 400, 트래커·파일·깨진 기록 503."""
    def run(mid, *args):
        if meetings.load_meta(mid) is None:
            return _no(404, "없는 회의록이다")
        try:
            with contextlib.closing(tracker.connect()) as conn:
                return fn(conn, mid, *args)
        except ValueError as e:
            return _no(400, str(e))
        except reply.Refused as e:
            return _no(e.code, e.why)
        except (sqlite3.Error, OSError, picks.Broken) as e:
            return _no(503, str(e) or type(e).__name__)
    return run


def _first(form, name):
    return (form.get(name) or [""])[0].strip()


@_route
def board(conn, mid):
    """판에 그 회의록의 사진과 글(`photos`)을 더한 것 — 현장 마무리(`bin/field-wrapup gather`)가 회의록마다 이것 하나를 읽는다."""
    return 200, {**picks.board(mid, conn), "photos": photo_page.material(mid)}


@_route
def apply(conn, mid, form):
    changes = json.loads(_first(form, "picks"))
    if not isinstance(changes, list):
        raise ValueError("picks 는 JSON 배열이다")
    with picks.locked(mid):         # 합치기는 이 잠금을 쥐고 쓴다 — 화면의 문을 지난 뒤에 합쳐졌을 수 있다
        why = join.closed(mid)
        if why:
            return _no(409, why)
        return 200, {"ok": True, **picks.apply(mid, conn, changes)}


@_route
def me(conn, mid, form):
    """「나는 누구인가」 — 판의 사람 이름 가운데 하나를 직함 없이 `meetings.me` 에 적는다. 이름이 이미 있으면 덮지 않는다."""
    if picks.names(conn):
        return _no(409, "내 이름이 이미 있다 — 설정 화면에서 고친다")
    name = _first(form, "name")
    if name not in picks.board(mid, conn)["people"]:
        raise ValueError("담당 칸에 나온 이름이 아니다")
    defaults.put(conn, picks.ME.key, picks.strip_title(name))
    return 200, {"ok": True, "board": picks.board(mid, conn)}


@_route
def fielded(conn, mid, form):
    """현장 마무리가 물은 항목을 「#issue 에서 정한다」로 세운다."""
    issue, keys = _first(form, "issue"), [k for k in _first(form, "keys").split(",") if k]
    if not re.fullmatch(r"[0-9]{1,12}", issue) or not int(issue) or not keys:
        raise ValueError("issue 는 이슈 번호, keys 는 쉼표로 이은 열쇠다")
    with picks.locked(mid):
        why = join.closed(mid)
        if why:
            return _no(409, why)
        marked, skipped = picks.field_mark(mid, conn, keys, int(issue))
    return 200, {"ok": True, "marked": marked, "skipped": skipped}


def _number(text):
    if not re.fullmatch(r"[0-9]{1,6}", text):
        raise ValueError("초안 번호가 아니다")
    return int(text)


@_route
def draft(conn, mid, form):
    """「회신 초안 쓰기」, 칸 `save=<n>` 이 있으면 「임시보관함에 다시 넣기」."""
    n = _first(form, "save")
    got = reply.resave(mid, _number(n)) if n else reply.start(mid, conn)
    return 200, {**got, "board": picks.board(mid, conn)}


@_route
def drafted(conn, mid, form):
    """회신 세션의 끝(`bin/meeting-reply`)."""
    return 200, reply.finish(mid, _number(_first(form, "n")), _first(form, "why"))


# ── 정리 완료 알림 ──────────────────────────────────────────────────────

@_route
def tidied(conn, mid, form):
    """정리 세션의 끝 — 발사(`meta.run.label`)마다 알림 한 번. 재정리는 새 발사라 다시 알리고 남은 것만 센다."""
    with picks.locked(mid):         # 합치기는 이 잠금을 쥐고 쓴다 — 안에서 재야 방금 합친 것에 알리지 않는다
        meta = meetings.load_meta(mid)
        if meta.get("status") == "완료":
            photoread.settle(mid)   # 요약이 읽은 사진(이슈 #20792) — 알림을 안 보내는 갈래에서도 적는다
        if join.closed(mid):        # 거절하면 `bin/meeting-done` 이 대신 알린다 — 합친 것에 든 것과 되돌린 것은 말없이 넘긴다
            return 200, {"ok": True, "told": False}
        if meta.get("status") != "완료":
            return _no(409, "정리가 끝나지 않았다 — meta.json 의 status 가 「완료」가 아니다")
        label = (meta.get("run") or {}).get("label") or ""
        rec = picks.load(mid)
        if rec.get("told") == label:
            return 200, {"ok": True, "told": False}
        first = not rec.get("told")
        picks.resync(mid, rec)
        rec.update(since=tracker._now(), told=label)
        picks.save(mid, rec)
    _tell(conn, mid, meta, f"{DEDUP}{mid}:{rec['since']}", first)
    return 200, {"ok": True, "told": True}


def _to_pick(t):
    """고를 것이 있을 때의 `(제목 머리, 요지)`, 없으면 None. 항목의 글은 싣지 않는다 — 잠금 화면에 보인다."""
    if not t["named"]:
        return (f"할 일 {t['left']}건", "눌러서 나를 고르면 내 몫이 먼저 선다") if t["left"] else None
    other = f"남의 몫 {t['ot']}" if t["ot"] else ""
    if t["me"]:
        counts = " · ".join(x for x in (f"담당 미정 {t['un']}" if t["un"] else "", other) if x)
        return f"내 몫 {t['me']}건", (f"{counts}. " if counts else "") + "눌러서 하나씩 고른다"
    if t["un"]:
        return f"담당 미정 {t['un']}건", (f"{other}. " if other else "") + "내 것이 있는지 본다"
    return None


def _joined_tail(mid):
    """합친 회의록이면 녹음 수, 하나로 받기로 했는데 빠진 녹음이 있으면 그 수(이슈 #20811). 못 읽으면 빈 글이다 — 정리 알림은 간다."""
    try:
        rec, left = join.load(mid), [r["state"] for r in join.leftover(mid)]
    except (OSError, ValueError):
        return ""
    lost, slow = left.count("failed"), left.count("wait")
    return ((f" · 녹음 {len(rec['parts'])}개" if rec else "") + (f" · 녹음 {lost}개는 글로 못 옮겼다" if lost else "")
            + (f" · 녹음 {slow}개는 아직 안 왔다" if slow else ""))


def _tell(conn, mid, meta, dedup, first=True):
    """`first` 는 이 회의록의 첫 정리인가 — 「사진 n장이 붙었다」는 회의록이 되며 한 번만 말한다."""
    subject = meetings._subject_of(mid, meta) or meta.get("title") or "회의록"
    url = f"{config.OPS_SVC_BASE}/meetings/{mid}"
    anon, joined = meetings._attendee_names(mid)[1], _joined_tail(mid) + (photo_page.tail(mid) if first else "")
    t = picks.tally(mid, conn)
    found = None if meta.get("reviewed") else _to_pick(t)
    if found is None:       # 고를 것이 없으면 이 판 전의 꼴 그대로다(`bin/notify` 를 갈래 없이 부른 것과 같다)
        tail = f" · 익명 화자 {anon}명 — 듣고 이름 등록" if anon else ""
        tail += joined
        title = f"회의록 정리 완료: {subject}{tail}"
        notify.emit_detail("other", title, url=url, about=title, gist="", dedup=dedup, burst=False)
        return
    head, body = found
    setting = defaults.resolve_spec(conn, PICK_ASK).value
    ask = t["named"] and setting != "off" and bool(t["me"] or (setting == "unset" and t["un"]))
    title, body = f"{head} — {subject}", body + (f" · 익명 화자 {anon}명" if anon else "") + joined
    notify.emit_detail("report_ask" if ask else "other", title, body=body, url=url + "#pick", about=title, gist=body,
                       lane="ask" if ask else "result", dedup=dedup,
                       burst=False)       # 이름을 달고 바로 재정리한 것도 남은 수로 다시 울린다 — 되풀이는 `told` 가 막는다


def settled(row, now):
    """「답 필요」 알림을 폰에서 거둘 때인가(`reg.notify_resolver`) — 확인했거나, 회의록이 없거나, 다 고르고 안 쓴 초안이 없다.
    모르면 거짓이다. 5분 tick 프로세스에서도 돈다."""
    mid = (str(row.get("dedup") or "").split(":") + [""])[1]
    if not meetings.ID_RE.match(mid):
        return False
    if not os.path.isdir(os.path.join(meetings.MEETINGS_DIR, mid)):
        return os.path.isdir(meetings.MEETINGS_DIR)     # 회의록 자리째 안 보이면 지운 것인지 모른다
    meta = meetings.load_meta(mid)
    if meta is None:
        return False
    if meta.get("reviewed") or join.closed(mid):     # 합쳐진 것은 합친 회의록이 새로 알린다
        return True
    if meta.get("status") != "완료" or meetings.read_text(mid, "notes.md") is None:
        return False
    try:
        with contextlib.closing(tracker.connect()) as conn:
            t = picks.tally(mid, conn)
    except (OSError, sqlite3.Error, picks.Broken):
        return False
    return not t["left"] and not t["reply"]


# ── 목록과 상세 머리의 상태 ─────────────────────────────────────────────

def state(mid, meta, tally):
    """이 판 뒤에 정리된 회의록의 상태(`meetings._state` 의 꼴, `hash` 는 여는 자리). 옛 회의록, 정리 전, 「확인함」, 수를 모를
    때는 None 이고 그때는 지금의 상태가 선다. 이슈를 담은 것만으로는 확인으로 치지 않는다."""
    if not tally or meta.get("status") != "완료" or meta.get("reviewed"):
        return None
    if not picks.since(mid, picks.load(mid), meta):
        return None
    need = {"icon": ui.icon("priority_high"), "cls": "mt-need"}
    if tally["left"]:
        return {**need, "key": "pick", "word": f"고를 것 {tally['left']}", "hash": "#pick"}
    if tally["reply"]:
        return {**need, "key": "reply", "word": f"회신 초안 쓸 것 {tally['reply']}", "hash": "#reply"}
    if tally["need"]:
        return {"key": "picked", "icon": ui.icon("check_circle"), "cls": "mt-done", "word": "할 일 고름"}
    return {**need, "key": "need", "word": "확인 필요"}        # 남의 몫뿐이거나 할 일이 없다 — 저절로 확인되지 않는다


def states(metas):
    """`{mid: state}` — 해당 없는 회의록은 싣지 않는다. 옛 회의록은 수를 세지 않고, 못 읽은 것은 지금 상태로 둔다."""
    want = []
    for m in metas:
        if m.get("status") == "완료" and not m.get("reviewed"):
            with contextlib.suppress(OSError, picks.Broken):
                if picks.since(m["id"], picks.load(m["id"]), m):
                    want.append(m)
    out = {}
    if not want:
        return out
    live = reply.live_once()        # 살아 있는 세션 이름은 화면 한 장에 한 번만 읽는다
    with contextlib.suppress(OSError, sqlite3.Error):
        with contextlib.closing(tracker.connect()) as conn:
            taken = picks.taken(conn)
            for m in want:
                with contextlib.suppress(OSError, sqlite3.Error, picks.Broken):
                    st = state(m["id"], m, picks.tally(m["id"], conn, live, taken.get(m["id"], {})))
                    if st:
                        out[m["id"]] = st
    return out
