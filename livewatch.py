"""이 일 지켜보기(이슈 #20791) — 이슈 하나의 단계를 폰 잠금 화면 알림에 세운다. 설계: specs/2026-12-31-live-watch-20791-design.md.

재료(`Facts`)는 `facts` 가 관제소의 지금 상태에서 모으고, 글은 순수 함수 `face` 가 짓는다. 언제 보낼지는 스레드 `live-watch` 의 `Worker` 가
정한다. 켜기·끄기·되돌리기·다시 켜기는 표 `live_watch` 를 고친다. `on` 행은 관제소에 하나뿐이다(부분 유일 색인). 저절로 켜는 길은 만들지 않는다.
보내기와 거두기도 그 스레드만 한다 — 다섯 초까지 걸려 화면과 앱의 요청이 기다리면 안 된다. 끄는 함수(`stop`·`undo`)는 거둘 차례로 적고 스레드를 깨운다."""
import dataclasses
import datetime
import glob
import hashlib
import os
import re
import subprocess
import sys
import threading
import time
import typing

import applink
import apppush
import config
import defaults
import donefacts
import issuestage
import links
import notify
import pan_ledger
import tracker

UNDO_SEC = 60       # 화면의 되돌리기는 10초이고 서버는 늦게 닿은 것까지 60초 받는다
RANG_SEC = notify.BURST_MIN * 60     # 지켜보기의 끝과 같은 이슈의 끝남 알림 가운데 먼저 간 것이 울렸으면 뒤의 것에서 소리를 빼는 동안
REVIVED = -1        # `prev` 의 값 — 되돌리기로 되살린 행. 되돌리기를 또 눌러도 뒤집지 않는다

_STEP_NAMES = {1: "설계", 2: "구현", 3: "확인", 4: "머지"}
_STEP_MOODS = {1: "design", 2: "build", 3: "check", 4: "merge"}
_RUNNING = {    # mood: (제목, 칩, 색, 단계, 끊김 낱말)
    "design": ("설계 중 · 구현, 확인, 머지 남음", "설계", "on", 1, "설계 중"),
    "build": ("구현 중 · 확인, 머지 남음", "구현", "on", 2, "구현 중"),
    "check": ("확인 중 · 머지 남음", "확인", "on", 3, "확인 중"),
    "merge": ("머지 중 · 이것만 남음", "머지", "on", 4, "머지 중"),
    "repair": ("머지 중 · 시험이 져서 고치는 중", "머지", "ask", 4, "머지 중"),
    "none": ("일하는 중 · 단계를 아직 모른다", "일 중", "on", 0, "일하는 중"),
}
_ENDED = ("landed", "nomerge", "handoff")   # 끝까지 간 끝 — 막대가 다 찬다


@dataclasses.dataclass(frozen=True)
class Facts:
    """`face` 의 재료. 시각은 datetime."""
    issue_id: int
    title: str
    mood: str       # design build check merge repair ask stuck rest none | landed nomerge handoff dropped | over
    step: int       # 0~4, 지금(또는 멈춘) 단계
    event: str = ""                                 # 「커밋」「결정 1건」…
    event_at: datetime.datetime | None = None
    pan: tuple[int, int] | None = None              # (지금 판, 판 수), 둘 이상일 때만
    resume_at: datetime.datetime | None = None      # rest
    took_min: int | None = None
    next_id: int = 0
    shipped: bool = True
    report: int = 0                                 # 마지막 리포트 번호, 없으면 0
    hours: int = 12
    ask_url: str = ""


@dataclasses.dataclass(frozen=True)
class Face:
    mood: str
    title: str
    body: str
    chip: str
    step: int       # 0 막대 없음, 1~4 지금 단계, 5 다 참
    tone: str       # on·ask·bad·rest
    ends: bool
    act: str        # stop·more·""
    act_t: str
    acts: tuple     # ((단추 글, 주소), …)
    word: str       # 「소식이 끊겼다 · 09:54엔 구현 중」의 낱말


def _took(minutes):
    h, m = divmod(max(1, minutes), 60)
    return " ".join(p for p in (f"{h}시간" if h else "", f"{m}분" if m else "") if p)


def _event(f):
    """둘째 줄의 사건 — 끝난 글은 걸린 시간에서, 나머지는 받은 사건에서."""
    if f.mood == "over":
        return [f"{f.hours}시간 지켜봄"]
    if f.mood in _ENDED:
        out = [f"{_took(f.took_min)} 걸림"] if f.took_min is not None else []
        if f.mood == "landed" and not f.shipped:
            out.append("반영은 다음 배포")
        if f.mood == "handoff" and f.next_id:
            josa = "으로" if f.next_id % 10 in (0, 3, 6) else "로"
            out.append(f"#{f.next_id}{josa} 이어짐")
        return out
    if not f.event:
        return []
    return [f"{f.event_at:%H:%M} {f.event}" if f.event_at else f.event]


def face(f: Facts) -> Face:
    """재료 → 알림에 세울 글(decisions.md 4절 표). 순수 함수."""
    name = _STEP_NAMES.get(f.step, "")
    chip, ends, act, act_t, word = "", False, "stop", "그만 지켜보기", ""
    if f.mood in _ENDED or f.mood in ("dropped", "over"):
        ends, act, act_t = True, "", ""
        if f.mood in _ENDED:
            title = {"landed": "끝났다 · 머지까지 마침", "nomerge": "끝났다 · 머지할 것 없음",
                     "handoff": "끝났다 · 남은 일은 다른 이슈로"}[f.mood]
            tone, step = "on", 5
        elif f.mood == "dropped":
            title = f"닫혔다 · {name}까지 하고 접음" if name else "닫혔다 · 접음"
            tone, step = "rest", 0
        else:
            title = f"시간이 다 됐다 · 일은 {name} 중" if name else "시간이 다 됐다"
            tone, step = "rest", 0
            act, act_t = "more", f"{f.hours}시간 더"
    elif f.mood in ("ask", "stuck", "rest"):
        where = f" · {name}에서" if name else ""
        step = f.step
        if f.mood == "ask":
            title, chip, tone, word = "답을 기다린다" + where, "답 필요", "ask", "답 필요"
        elif f.mood == "stuck":
            title, chip, tone, word = "멈췄다" + where, "멈춤", "bad", "멈춤"
        else:
            when = f"{f.resume_at:%H:%M}에" if f.resume_at else "저절로"
            title, chip, tone, word = f"쉬는 중 · {when} 이어 간다", "쉬는 중", "rest", "쉬는 중"
    else:
        # 단계를 모르겠다고 왔어도 앞 단계를 물려받았으면 그 단계의 글이다
        mood = _STEP_MOODS.get(f.step, "none") if f.mood == "none" else f.mood
        title, chip, tone, step, word = _RUNNING[mood]
    acts = []
    if f.mood == "ask" and f.ask_url:
        acts.append(("답하기", f.ask_url))
    if f.report and (f.mood in _ENDED):
        acts.append(("리포트 보기", f"/issues/{f.issue_id}/report/{f.report}"))
    body = [f"판 {f.pan[0]}/{f.pan[1]}"] if f.pan and f.pan[1] > 1 else []
    body += _event(f) + [f"#{f.issue_id} {f.title}"]
    return Face(f.mood, title, " · ".join(body), chip, step, tone, ends, act, act_t, tuple(acts), word)


# ── 켜고 끄기 ──────────────────────────────────────────────────────────
# 읽고 고치는 함수는 첫 문장이 쓰기다(`_lock`) — 두 누름이 겹쳐도 「on 이 없다」를 함께 읽지 않는다.

def _ts(t):
    return t.isoformat(timespec="seconds")


def _lock(conn):
    conn.execute("UPDATE live_watch SET tries=tries WHERE 0")


def _until(conn, now):
    return _ts(now + datetime.timedelta(hours=int(defaults.get(conn, "watch.hours"))))


def _recent(at, now):
    return (now - datetime.datetime.fromisoformat(at)).total_seconds() <= UNDO_SEC


def _off(conn, wid, why, now):
    return conn.execute("UPDATE live_watch SET state='off', why=?, ended=? WHERE id=? AND state='on'",
                        (why, _ts(now), wid)).rowcount > 0


def _insert(conn, iid, now, until, prev=0, carry=None):
    """`on` 행 하나를 더하고 id 를 낸다. `carry` 는 되돌리기가 되살리는 행 — 마지막 상태를 이어받고 보낸 기록은 비운다."""
    prev = REVIVED if carry else prev
    mood, since, step = (carry["mood"], carry["since"], carry["step"]) if carry else ("", "", 0)
    return conn.execute(
        "INSERT INTO live_watch(issue_id, began, until, state, prev, mood, since, step) VALUES(?,?,?,'on',?,?,?,?)",
        (iid, _ts(now), until, prev, mood, since, step)).lastrowid


def end_rings(conn) -> bool:
    """끝난 글이 한 번 울리기로 되어 있나(설정 `watch.end_ring`). 조용한 시간은 보내는 쪽이 따로 본다."""
    return defaults.get(conn, "watch.end_ring") == "ring"


def rang(conn, iid, now) -> bool:
    """그 이슈를 지켜보던 알림의 끝이 10분 안에 울렸나."""
    since = _ts(now - datetime.timedelta(seconds=RANG_SEC))
    ids = [r[0] for r in conn.execute("SELECT issue_id FROM live_watch WHERE rang_at>? AND rang_at<=?", (since, _ts(now)))]
    return bool(ids) and (iid in ids or donefacts.promoted(conn).get(iid) in ids)


def _news_rang(conn, iid, now) -> bool:
    """같은 소식(그 이슈의 끝남 알림)이 10분 안에 먼저 울렸나 — 이슈를 닫으면 그 알림이 이 회차보다 먼저 간다. 옛 번호로 울린 것도 센다."""
    olds = [old for old, new in donefacts.promoted(conn).items() if new == iid]
    return notify.watch_end_rang(conn, [iid, *olds], _ts(now - datetime.timedelta(seconds=RANG_SEC)))


def current(conn):
    """`on` 행, 없으면 None."""
    return conn.execute("SELECT * FROM live_watch WHERE state='on'").fetchone()


def of_issue(conn, iid):
    """그 이슈의 `on` 행, 없으면 None."""
    return conn.execute("SELECT * FROM live_watch WHERE state='on' AND issue_id=?", (iid,)).fetchone()


def start(conn, iid, now) -> dict:
    """`iid` 를 지켜본다. 보던 것은 끈다. 이미 보고 있으면 그대로. `swapped` 는 밀어낸 이슈 번호(없으면 0)."""
    with applink.tx(conn):
        _lock(conn)
        cur = current(conn)
        if cur and cur["issue_id"] == iid:
            return {"id": cur["id"], "swapped": 0}
        if cur:
            _off(conn, cur["id"], "swap", now)
        wid = _insert(conn, iid, now, _until(conn, now), prev=cur["id"] if cur else 0)
    kick()
    return {"id": wid, "swapped": cur["issue_id"] if cur else 0}


def stop(conn, *, wid=None, iid=None, why, now) -> bool:
    """번호(`wid`)나 이슈(`iid`)로 지켜보기를 끈다. 끈 것이 있으면 참. 둘 다 없으면 아무것도 안 끈다."""
    if wid is None and iid is None:
        return False
    with applink.tx(conn):
        _lock(conn)
        cur = current(conn)
        if not cur or (wid is not None and cur["id"] != wid) or (iid is not None and cur["issue_id"] != iid):
            return False
        _off(conn, cur["id"], why, now)
        apppush.mark_clear(conn, apppush.WATCH_TAG)
    _fell()
    return True


def undo(conn, iid, now) -> dict | None:
    """`iid` 에서 60초 안에 한 마지막 켜기나 화면에서 끄기를 되돌린다. 되돌릴 것이 없으면 None,
    있으면 `{"id": 지금 `on` 인 행 id|0, "on": 지금 지켜보는 이슈|0}`. 되돌린 것은 다시 되돌리지 않는다."""
    with applink.tx(conn):
        got = _undo(conn, iid, now)
        if got and not got["on"]:
            apppush.mark_clear(conn, apppush.WATCH_TAG)
    if got:
        _fell()
    return got


def _undo(conn, iid, now):
    """`undo` 의 판정과 고치기 — 트랜잭션은 부르는 쪽이 쥔다."""
    _lock(conn)
    cur = current(conn)
    if cur and cur["issue_id"] == iid:
        if cur["prev"] == REVIVED or not _recent(cur["began"], now):
            return None
        _off(conn, cur["id"], "undo", now)      # 「page」 로 적으면 두 번째 되돌리기가 다시 켠다
        prev = conn.execute("SELECT * FROM live_watch WHERE id=? AND why='swap'", (cur["prev"],)).fetchone()
        if not prev or prev["until"] <= _ts(now):
            return {"id": 0, "on": 0}
        return {"id": _insert(conn, prev["issue_id"], now, prev["until"], carry=prev), "on": prev["issue_id"]}
    last = conn.execute("SELECT * FROM live_watch WHERE issue_id=? ORDER BY id DESC LIMIT 1", (iid,)).fetchone()
    # 그 뒤에 다른 이슈를 켰으면 그것을 밀어내지 않는다
    if (cur or not last or (last["state"], last["why"]) != ("off", "page") or not _recent(last["ended"], now)
            or last["until"] <= _ts(now)):
        return None
    return {"id": _insert(conn, iid, now, last["until"], carry=last), "on": iid}


def more(conn, wid, now) -> bool:
    """시간이 다 된(`over`) 그 번호를 지금부터 다시 켠다. 다른 `on` 이 있으면 거짓."""
    with applink.tx(conn):
        return conn.execute(
            "UPDATE live_watch SET state='on', began=?, until=?, prev=0, why='', ended='', sent_print='', sent_at='', "
            "rang_at='', tries=0 WHERE id=? AND state='over' "
            "AND NOT EXISTS (SELECT 1 FROM live_watch WHERE state='on')",
            (_ts(now), _until(conn, now), wid)).rowcount > 0


# ── 폰에서 온 것 ────────────────────────────────────────────────────────

def phone_act(conn, phone_id, data) -> tuple[int, dict]:
    """`POST /api/app/watch` 한 건 → (HTTP 코드, 답). 보내기는 스레드가 하고 여기서는 기다리지 않는다."""
    act, wid, now = data.get("act"), data.get("id"), datetime.datetime.now().replace(microsecond=0)
    if (act not in ("off", "more", "drawn", "again")
            or not (type(wid) is int and 0 < wid < 2 ** 63 or act == "again" and wid is None)):    # 앱을 새로 깐 폰은 번호를 모를 수 있다
        return 400, {"error": "input"}
    if act == "off":        # 이미 끝난 번호나 모르는 번호도 성공이다. 폰은 벌써 내렸다
        stop(conn, wid=wid, why="phone", now=now)
    elif act == "more":
        more(conn, wid, now)
        cur = current(conn)
        if cur is None or cur["id"] != wid:     # 이미 켜졌으면 성공이다 — 답을 잃은 폰이 다시 누른 것이다
            return 409, {"error": "gone"}
        kick()
    elif act == "drawn":
        bar, blocked = data.get("bar"), data.get("blocked")
        if type(bar) is not bool or type(blocked) is not bool:
            return 400, {"error": "input"}
        with applink.tx(conn):
            conn.execute("INSERT INTO live_drawn(phone_id, watch_id, at, bar, blocked) SELECT ?, id, ?, ?, ? FROM live_watch WHERE id=?"
                         " ON CONFLICT(phone_id) DO UPDATE SET watch_id=excluded.watch_id, at=excluded.at, bar=excluded.bar,"
                         " blocked=excluded.blocked WHERE excluded.watch_id>=live_drawn.watch_id", (phone_id, _ts(now), bar, blocked, wid))
    else:
        on = current(conn) is not None
        t = time.monotonic()
        if on and t - _ASKED.get(phone_id, float("-inf")) >= AGAIN_GAP_SEC:
            _ASKED[phone_id] = t
            _AGAIN.add(phone_id)
            kick()
        return 200, {"ok": True, "on": on}
    return 200, {"ok": True}


def swiped(conn, phone_id, items):
    """옛 앱이 알린 「치운 알림」 가운데 지켜보기의 장이 있으면 그만둔다. 지금 선 장의 때(`app_tag.at`)보다 앞서 치운 것은 앞 장이라 안 본다.
    회차가 시작한 때(`sent_at`)는 글을 지은 때보다 몇 초 일러 못 쓴다. 옛 앱은 치운 때를 초까지만 적어, 장이 선 그 초에 치운 것도 안 본다.

    새 앱(그렸다고 알린 적이 있는 폰)의 것은 보지 않는다. 도는 글을 치우면 `off` 로 알리므로, 여기로 오는 것은 이미 끝난 글이다."""
    now = datetime.datetime.now().replace(microsecond=0)
    ats = [at for it in items if isinstance(it, dict) and it.get("tag") == apppush.WATCH_TAG and it.get("how") == "close"
           and (at := applink._seen_at(it.get("at"), now))]
    if not ats or conn.execute("SELECT 1 FROM live_drawn WHERE phone_id=?", (phone_id,)).fetchone():
        return
    row = current(conn)
    if row is None or not row["sent_at"]:       # 이 지켜보기의 글이 아직 안 나갔다
        return
    note = conn.execute("SELECT at FROM app_tag WHERE tag=?", (apppush.WATCH_TAG,)).fetchone()
    if note is not None and apppush.epoch_ms(max(ats)) > apppush.epoch_ms(note["at"]):
        stop(conn, wid=row["id"], why="swipe", now=now)


# ── 재료 모으기 ─────────────────────────────────────────────────────────

_ENDS = _ENDED + ("dropped",)
_STAGE_STEP = {"설계": 1, "구현": 2, "머지": 4}
_LANDED_STAGES = ("내보내기", issuestage.USABLE)
_AGO = re.compile(r"\s+(?:\d+(?:일|시간|분)\s*)+(?:전|째)?$")


def _dt(at):
    """적힌 시각 → 지역 시각 datetime, 못 읽으면 None."""
    try:
        got = datetime.datetime.fromisoformat(str(at)) if at else None
    except ValueError:
        return None
    return got.astimezone().replace(tzinfo=None) if got is not None and got.tzinfo else got


def _marks(ids):
    return ",".join("?" * len(ids))


def _landed_at(reqs):
    """머지된 요청 가운데 마지막 착지 시각, 없으면 None."""
    return max((t for r in reqs if r["state"] == "merged" and (t := _dt(r["finished_at"] or r["updated"]))), default=None)


def _reqs(conn, nums):
    return [dict(r) for r in conn.execute(
        "SELECT m.*, p.finished_at FROM merge_request m LEFT JOIN merge_progress p ON p.mr_id = m.id"
        f" WHERE m.issue_id IN ({_marks(nums)}) ORDER BY m.id", nums)]


def _numbers(conn, iid):
    import launchmode       # 발사까지 싣는 모듈이다
    return launchmode._numbers(conn, iid)


def checking(conn, iid) -> bool:
    """이 이슈의 독립 확인 회차가 마지막 착지보다 늦게 시작됐나. 이 PC 의 파일만 본다 — 다른 PC 에서 도는 세션의 확인은 모른다."""
    import proofask
    import showreg
    nums = _numbers(conn, iid)
    at = 0.0
    for n in nums:
        for path in (glob.glob(os.path.join(glob.escape(showreg.PROOF_ROOT), f"{n}-*", "check", "*", "prompt.json"))
                     + glob.glob(os.path.join(glob.escape(proofask.root()), str(n), "*", "launch.json"))):
            try:
                at = max(at, os.path.getmtime(path))
            except OSError:         # 보는 사이 지워졌다
                continue
    if not at:
        return False
    landed = _landed_at(_reqs(conn, nums))
    return landed is None or at > landed.timestamp()


def watchable(conn, iid, stage) -> bool:
    """이 이슈를 지켜볼 수 있나 — 단계가 있고, 띄운 적이 있고, 안 끝났다. `stage` 는 `issuestage.judge` 가 낸 것(없으면 None)."""
    name = (stage or {}).get("name") or ""
    if not name or name in (issuestage.NOT_YET, issuestage.ENDED, *_LANDED_STAGES):
        return False
    if name == issuestage.UNKNOWN:
        row = conn.execute("SELECT state FROM issue WHERE id=?", (iid,)).fetchone()
        if row is None or row["state"] == "done":
            return False
    return bool(donefacts.sessions(conn, _numbers(conn, iid)))


def offered(conn, iid, probe=None) -> bool:
    """이슈 화면에 지켜보기 단추를 세우나 — 지금 지켜보고 있거나 `watchable` 이다. 답이 뻔하면 단계를 재지 않는다: 열린 이슈에 머지된 요청도
    판 장부도 없으면 「남은 일이 없다」로 갈 수 없고, 닫힌 이슈에 끝나지 않은 요청이 없으면 이미 끝난 것이다(`issuestage.judge`)."""
    import flow
    if of_issue(conn, iid):
        return True
    nums = _numbers(conn, iid)
    issue = next(iter(flow._issue_rows(conn, [iid])), None)
    if issue is None or not donefacts.sessions(conn, nums) or issuestage.no_stage([t for t in (issue["tags"] or "").split(",") if t]):
        return False
    reqs, done = _reqs(conn, nums), issue["state"] == "done"
    if done and not any(r["state"] in issuestage._OPEN for r in reqs):
        return False
    if not done and pan_ledger.BEGIN not in (issue["body"] or "") and not any(r["state"] == "merged" for r in reqs):
        return True
    reqs, probe = [dict(r, issue_id=iid) for r in reqs], probe or links.Probe()
    stage, pans = _alone(conn, issue, nums, reqs, False, probe, datetime.datetime.now())
    return watchable(conn, iid, stage) and not _end_mood(issue, stage, reqs, probe, _pan(pans, reqs)[1])      # 켜자마자 「끝났다」가 오지 않게


def _alone(conn, issue, nums, merges, live, probe, now):
    """그 이슈의 재료만으로 잰 (단계, 판 장부). `merges` 는 이슈 번호를 지금 번호로 맞춘 머지 요청들."""
    import flow
    f = flow._stage_facts(conn, [], [issue], merges, probe, now)[issue["id"]]
    stage = issuestage.judge(dict(f, sess_n=len(donefacts.sessions(conn, nums)), closed=issue["state"] == "done", live=live))
    return stage, f.get("pans")


def _commit_at(probe, iid):
    """이 PC 의 그 이슈 작업 폴더에서 base 에 없는 마지막 커밋의 시각, 없거나 못 읽으면 None."""
    import links
    best = 0
    for key, path in probe.issue_folders(iid):
        base = (config.merge_repo(key) or {}).get("base")
        if not base or not isinstance(path, str):       # 다른 PC 의 폴더는 글자가 아니다
            continue
        try:
            best = max(best, int(links._git(path, "log", "-1", "--format=%ct", f"{base}..HEAD").strip() or 0))
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    return datetime.datetime.fromtimestamp(best) if best else None


def _open_decisions(conn, ids):
    """답을 기다리는(밀어 두지 않은) 결정 — 오래된 것부터."""
    counted = tracker.open_decision_counts(conn, pending_only=True)     # 남의 요청의 물음은 여기서 빠진다
    ids = [i for i in ids if i in counted]
    return conn.execute("SELECT id, created FROM issue_decision WHERE state='open' AND deferred_at IS NULL"
                        f" AND issue_id IN ({_marks(ids)}) ORDER BY created, id", ids).fetchall() if ids else []


def _last_event(conn, nums, reqs, commit, ended):
    """(사건, 시각) — 커밋, 결정, 머지 요청, 시험이 짐, 세션이 끝남 가운데 가장 늦은 것. 하나도 없으면 세션을 띄운 때."""
    asked = conn.execute(f"SELECT MAX(created) FROM issue_decision WHERE issue_id IN ({_marks(nums)})", nums).fetchone()[0]
    found = [("커밋", commit), ("결정", _dt(asked)), ("세션이 끝남", ended)]
    for r in reqs:
        found.append(("머지 요청", _dt(r["created"])))
        if r["state"] == "failed":
            found.append(("시험이 짐", _dt(r["finished_at"] or r["updated"])))
    found = [x for x in found if x[1]]
    if not found:
        up = conn.execute(f"SELECT MAX(created) FROM issue_session WHERE issue_id IN ({_marks(nums)})", nums).fetchone()[0]
        return ("세션을 띄움", _dt(up)) if up else ("", None)
    return max(found, key=lambda x: x[1])


def _ask(conn, row, now):
    """답 필요의 (사건, 시각, 답하는 주소)."""
    act, at, talk = row["action"], row["grp"]["at"], f"/issues/{row['iid']}/talk"
    if act["kind"] == "perm" or row["kind"] == "perm":
        return "권한 요청", _dt(at["wait"]), act.get("href") or talk
    if act["kind"] == "approve":
        return "머지 승인", _dt(at["merge"]), "/merge"
    decs = _open_decisions(conn, row["member_ids"])
    if decs:
        return f"결정 {len(decs)}건", _dt(decs[0]["created"]), f"/decisions?d={decs[0]['id']}"
    return "질문", _dt(at["asked"] or at["wait"]), talk


def _plain(why):
    """목록 꼬리의 까닭에서 첫 마디만, 흐른 시간은 뺀다 — 분마다 글이 바뀌지 않게."""
    return _AGO.sub("", (why or "").split(" · ")[0]).strip()


def _stuck(row, reqs):
    """멈춤의 (사건, 시각)."""
    if row["lead"] == "lost":
        return "세션이 도는 PC 가 안 닿는다", None
    at, turn = row["grp"]["at"], row["grp"]["turned"]
    if row["why"].startswith("머지 실패"):
        fail = next((r for r in reversed(reqs) if r["state"] == "failed"), None)
        return "머지 실패", _dt((fail and (fail["finished_at"] or fail["updated"])) or at["fail"])
    if (row.get("lim") or {}).get("at"):
        return "계정 한도", datetime.datetime.fromtimestamp(row["lim"]["at"])
    if row["grp"]["cut"] or row["grp"]["bcode"] == "B3" or row["round_said"]:
        return "세션이 끝남, 다시 띄울 차례", _dt(at["end"])
    return _plain(row["why"]), _dt(at["turn"]) if turn else None


def _halted(conn, row):
    """산 세션이 없고 관제소도 이어 주지 않는 이슈의 (사건, 시각) — 보류, 밀어 둔 결정, 사람이 세운 세션. 아니면 None.
    예약과 선행, 머지, push 를 기다리는 이슈는 저절로 이어지니 여기가 아니다. 사람이 건 보류는 그 예약까지 멈춘다."""
    grp = row["grp"]
    if row["lead"] not in ("", "wait") or (row.get("session") or {}).get("live"):
        return None
    if grp["held"]:
        import pan_ledger
        if not pan_ledger.wait_hold_is_ours(conn, row["iid"]):      # 관제소가 스스로 세운 기다림은 때가 되면 풀린다
            return "보류", None
    if row["lead"] == "wait":
        if row.get("deferred") and not (grp["resv_on"] or grp["tag"] or grp["deps"]) and row["why"].startswith("밀어 둔 결정"):
            return _plain(row["why"]), _dt(grp["at"]["put"])
        return None
    return ("세션을 세움", _dt(grp["at"]["end"])) if grp["stopped"] else None


def _rest(row, now):
    """쉬는 중의 (사건, 시각, 이어 갈 때). 이어 갈 때는 하루 안일 때만 낸다 — 글이 시각만 적어 그 뒤는 날을 못 가린다."""
    lim = row.get("lim") or {}
    if row["lead"] == "lim":
        event = "계정 한도", datetime.datetime.fromtimestamp(lim["at"]) if lim.get("at") else None
        when = datetime.datetime.fromtimestamp(lim["wake_at"]) if lim.get("wake_at") else None
    else:
        event, when = (_plain(row["why"]), None), _dt(row["grp"]["resv_on"])
    soon = when is not None and now < when < now + datetime.timedelta(days=1)
    return (*event, when if soon else None)


def _pan(pans, reqs):
    """((지금 판, 판 수), 남은 판이 있나) — 앞은 하기로 한 판이 둘 이상일 때만이고 아니면 None."""
    import pan_ledger
    plan = [p for p in pans or () if p.state != "안 함"]
    hit = {pan_ledger.row_pan(r) for r in reqs if r["state"] == "merged"}
    left = [p for p in plan if p.state != "끝남" and p.k not in hit]
    if len(plan) < 2:
        return None, bool(left)
    cur = pan_ledger.current(left) or (left[0] if left else plan[-1])
    return (plan.index(cur) + 1, len(plan)), bool(left)


def _next_issue(conn, iid):
    """인계로 닫은 이슈의 일을 받은 이슈, 모르면 0 — 마지막 `[인계]` 줄이 가리킨 후속이 먼저고, 없으면 가장 늦은 후속."""
    after = [i for i, via in donefacts.followups(conn, [iid]).get(iid, ()) if via != donefacts.VIA_PROMOTE]
    for _at, text in reversed(tracker.log_lines_like(conn, [iid], (donefacts.HANDOFF_HEAD,)).get(iid, ())):
        if named := [n for n in donefacts.log_targets(text) if n in after]:
            return named[-1]
    return after[-1] if after else 0


def _work(probe, iid):
    """그 이슈의 작업 폴더에 남은 일(`links.Probe.work_state`). 머지 큐는 착지시키며 폴더를 지우는데 폴더 목록의 기억에는 30초쯤 더 남아, 그동안은
    「못 읽었다」(`?`)로 나온다. 목록의 폴더가 하나도 디스크에 없으면 폴더가 없는 것(None)이다 — 안 가르면 방금 머지된 일을 「멈췄다」고 한다."""
    got = probe.work_state(iid)
    if got != "?" or int(iid) in probe.lost_issues():
        return got
    hits = probe.issue_folders(iid)
    return None if hits and all(isinstance(at, str) and not os.path.isdir(at) for _repo, at in hits) else got


def _end_mood(issue, stage, reqs, probe, left):
    """끝난 이슈의 상태 — 안 끝났으면 빈 글. `left` 는 남은 판이 있나. 열린 이슈는 머지가 들어간 때만 끝이다. 머지할 것이 없는 일은 닫혀야 끝난다."""
    name, closed = (stage or {}).get("name"), issue["state"] == "done"
    handed = closed and issue["end_kind"] == "인계"
    last = [r["state"] for r in issuestage._latest_per_repo([r for r in reqs if r["state"] != "canceled"])]
    if name == issuestage.UNKNOWN and last and set(last) == {"merged"} and (closed or not left) and (
            closed or _work(probe, issue["id"]) in (None, "none", "doc")):
        name = issuestage.USABLE        # 다 머지됐는데 내보냈는지만 못 쟀다
    if name in _LANDED_STAGES:
        return "handoff" if handed else "landed"
    if name == issuestage.ENDED and closed:
        return "handoff" if handed else "dropped" if issue["end_kind"] == "절단" else "nomerge"
    return ""


def _own_mood(conn, iid, reqs, srows):
    """목록에 제 행이 없는 이슈(닫혔고 후속이 열렸다)의 상태 — 제 결정과 머지 요청만 본다. (상태, 사건, 시각, 주소), 없으면 None."""
    import flow
    if decs := _open_decisions(conn, [iid]):
        return "ask", f"결정 {len(decs)}건", _dt(decs[0]["created"]), f"/decisions?d={decs[0]['id']}"
    last = issuestage._latest_per_repo([r for r in reqs if r["issue_id"] == iid and r["state"] != "canceled"])
    if wait := next((r for r in last if r["state"] == "waiting"), None):
        return "ask", "머지 승인", _dt(wait["created"]), "/merge"
    fails = [r for r in last if r["state"] == "failed"]
    if fails:
        at = _dt(fails[-1]["finished_at"] or fails[-1]["updated"])
        fixing = any(flow._repair_rid(s, fails) for s in srows)
        return ("repair", "시험이 짐", at, "") if fixing else ("stuck", "머지 실패", at, "")
    return None


def _row_mood(conn, row, reqs, now):
    """목록 행의 상태 — 설계서 5절 표의 차례. (상태, 사건, 시각, 주소, 이어 갈 때), 단계 그대로면 None. 상태가 빈 글이면 단계는 그대로이고 사건만 바꾼다."""
    if row["asks"]:
        return ("ask", *_ask(conn, row, now), None)
    if row["repair_rid"]:
        fail = next((r for r in reqs if r["id"] == row["repair_rid"]), None)
        return "repair", "시험이 짐", _dt(fail and (fail["finished_at"] or fail["updated"])), "", None
    if row["lead"] in ("bad", "me"):
        return ("stuck", *_stuck(row, reqs), "", None)
    if (row["stage"] or {}).get("name") == "머지":
        return None
    if row["lead"] == "lost":
        return ("stuck", *_stuck(row, reqs), "", None)
    if row["grp"].get("pc") == "wait":
        return "", "시험 차례를 기다린다", None, "", None
    if halted := _halted(conn, row):
        return ("stuck", *halted, "", None)
    if row["lead"] in ("lim", "wait"):
        event, at, when = _rest(row, now)
        return "rest", event, at, "", when
    return None


def facts(conn, iid, now) -> Facts | None:
    """이슈의 지금 상태를 관제소가 이미 센 것에서 모은다. 아직 못 재면(세션 목록을 모으는 중, 막 띄운 세션이 목록에 없음) None."""
    import flow
    import sessionlist
    (srows, _notes, _hidden), stale = sessionlist._assembled(False, None, wait=False)
    issue = next(iter(flow._issue_rows(conn, [iid])), None)
    if issue is None or sessionlist.list_state(stale) != "ok":
        return None
    probe = links.Probe()
    row = flow.one(conn, iid, exc=True, own=True, probe=probe)
    own = row is not None and row["iid"] == iid
    if own and row["pending"]:
        return None
    nums = _numbers(conn, iid)
    reqs = _reqs(conn, nums)
    moved = len(nums) > 1       # 팀 이슈로 올리기 전에 낸 머지 요청은 옛 번호에 남아, 목록의 행은 그것을 모른다
    if moved:
        reqs = [dict(r, issue_id=iid) for r in reqs]
    if own and not moved:
        stage, pans = row.get("stage"), row.get("ledger")
    else:       # 그 이슈의 재료만으로 단계를 따로 판정한다 — 후속으로 옮겨 가지 않는다
        merges = [dict(m, issue_id=iid) if m["issue_id"] in nums else m for m in tracker.merge_reqs(conn)]
        stage, pans = _alone(conn, issue, nums, merges, own and bool((row.get("session") or {}).get("live")), probe, now)
    pan, left = _pan(pans, reqs)
    base = dict(issue_id=iid, title=issue["title"] or "", pan=pan, hours=int(defaults.get(conn, "watch.hours")))
    step = _STAGE_STEP.get((stage or {}).get("name"), 0)

    if end := _end_mood(issue, stage, reqs, probe, left):
        done = _dt(issue["done_at"])
        at = max((t for t in (_landed_at(reqs), done) if t), default=now) if end != "landed" else _landed_at(reqs) or done or now
        up = _dt(conn.execute(f"SELECT MIN(created) FROM issue_session WHERE issue_id IN ({_marks(nums)})", nums).fetchone()[0])
        return Facts(**base, mood=end, step=step, event="닫힘", event_at=done,
                     took_min=int((at - up).total_seconds() // 60) if up and at >= up else None,
                     next_id=_next_issue(conn, iid) if end == "handoff" else 0,
                     shipped=(stage or {}).get("name") != "내보내기",
                     report=tracker.latest_report_ids(conn, [iid]).get(iid, 0))

    if step == 2 and checking(conn, iid):
        step = 3
    got = None
    if not own or moved and not row["asks"]:
        got = _own_mood(conn, iid, reqs, srows)
        got = got and (*got, None)
    # 옛 번호의 요청이 머지 차례면 행의 「띄울 차례」는 틀린 말이다. 열린 물음은 그때도 먼저다
    if own and got is None and (row["asks"] or not (moved and step == 4)):
        got = _row_mood(conn, row, reqs, now)
    mood, event, at, url, when = got or ("", "", None, "", None)
    if not event:
        sess = (row or {}).get("session") or {}
        ended = _dt(row["grp"]["at"]["end"]) if own and sess and not sess.get("live") else None
        event, at = _last_event(conn, nums, reqs, _commit_at(probe, iid), ended)
    return Facts(**base, mood=mood or _STEP_MOODS.get(step, "none"), step=4 if mood == "repair" else step,
                 event=event, event_at=at, ask_url=url, resume_at=when)


# ── 이슈 화면의 줄 ──────────────────────────────────────────────────────

APP_CARD = "/settings#sec-app"
LATE_SEC = 60       # 이만큼 지나도 폰이 안 그렸으면 말한다. 새 앱이 그렸다고 알릴 틈이기도 하다
DRAW_SEC = 10       # 받았다는 말과 그렸다는 말 사이


def no_phone(conn) -> str:
    """지켜보기를 세울 폰이 없는 까닭 — `none` 이은 폰이 없다, `off` 알림이 폰으로 안 간다, 있으면 빈 글."""
    phones = applink.phones(conn)
    if not phones:
        return "none"
    return "" if "app" in notify.enabled_sinks(conn=conn) and any(p["push"] == "on" for p in phones) else "off"


def _until_word(until, now):
    days = (until.date() - now.date()).days
    return {0: "오늘 ", 1: "내일 "}.get(days, f"{until:%m-%d} ") + f"{until:%H:%M}까지"


class Line(typing.NamedTuple):
    """이슈 화면의 켜짐 줄. 색은 `on` 이나 `warn`(폰에 안 섰다), `go` 는 (단추 이름, 주소)나 None, `state` 는 그 글을 낸 형편이다 —
    `rising`(세우는 중)·`up`(섰다)·`old`(옛 앱)·`blocked`(폰이 막음)·`late`(1분 넘게 안 그림)·
    `off`(켠 뒤에 발송처에서 앱을 뺐다)."""
    tone: str
    text: str
    go: tuple | None
    state: str


def page_line(conn, iid, now):
    """이슈 화면의 켜짐 줄(`Line`). 안 켜졌으면 None.

    폰마다 형편을 보고 가장 나은 것을 말한다. 켠 뒤에 한 번이라도 받은 폰은 선 것으로 친다 — 고쳐 쓴 글을 보낸 때와 견주면 보낼 때마다
    「세우는 중」으로 돌아간다. 그렸다는 말(`live_drawn`)을 한 번도 안 한 폰은 그 말을 모르는 옛 앱이다. 옛 앱은 받았다는 말도 앱을 열 때나 해서, 서버가
    글을 받았으면(`sent`) 선 것으로 친다. 「안 섰다」는 그 말을 할 줄 아는 폰에만 쓴다 — 처음 지켜보는 새 앱이 망에 없으면 그릴 때까지 옛 앱으로 읽힌다."""
    row = of_issue(conn, iid)
    if row is None:
        return None
    if "app" not in notify.enabled_sinks(conn=conn):
        return Line("warn", "알림을 폰으로 보내지 않아 멈춰 있다", ("폰 앱 설정", APP_CARD), "off")
    known = {r["phone_id"]: r for r in conn.execute("SELECT * FROM live_drawn")}      # 폰마다 마지막 보고 하나
    age = (now - datetime.datetime.fromisoformat(row["began"])).total_seconds()
    seen = set()
    for p in applink.phones(conn):
        d, came = known.get(p["id"]), p["got_at"]
        if d is not None and d["watch_id"] == row["id"]:
            seen.add("blocked" if d["blocked"] else "up")
        elif not row["sent_at"]:
            continue
        elif came >= row["began"] and (age < LATE_SEC or (now - datetime.datetime.fromisoformat(came)).total_seconds() < DRAW_SEC):
            seen.add("up")                      # 받았다는 말이 그렸다는 말보다 먼저 온다
        elif d is None and age >= LATE_SEC and max(came, p["sent_at"]) >= row["began"]:
            seen.add("old")
    up = "폰에서 지켜보는 중 · " + _until_word(datetime.datetime.fromisoformat(row["until"]), now)
    if "up" in seen:
        return Line("on", up, None, "up")
    if "old" in seen:
        return Line("on", up + ". 앱이 옛 판이라 단계 막대는 없다", ("앱 새로 받기", APP_CARD), "old")
    if "blocked" in seen:
        return Line("warn", "폰이 알림을 막아 두었다 · 폰 설정에서 「지켜보는 일」 알림을 켜면 선다", None, "blocked")
    if age < LATE_SEC:
        return Line("on", "폰에 세우는 중", None, "rising")
    return Line("warn", "폰에 아직 안 섰다 · 폰이 인터넷에 닿으면 선다", None, "late")


# ── 도는 스레드 ─────────────────────────────────────────────────────────
# 아래 값은 설정이 아니다 — 앱의 끊김(60분)과 서로 맞물린다.

TICK_SEC = 20
NEAR_SEC = 3                # 새 세션 목록을 기다리는 동안의 간격
RECOUNT_SEC = 120           # 낌새가 같아도 이만큼마다 다시 센다
LIST_OLD_SEC = 30           # 막 켰을 때 그대로 써도 되는 세션 목록의 나이
LIST_WAIT_SEC = 180         # 새 목록이 안 오면 있는 것으로 센다
EVENT_SEC = 15 * 60         # 사건만 바뀐 글
ALIVE_SEC = 30 * 60         # 안 바뀌어도 살아 있음을 알린다
RETRY_SEC = 60              # 못 보낸 글을 다시 보내는 간격
END_TRIES = 3               # 끝의 글을 소리 없이 다시 보내는 횟수
END_KEEP = datetime.timedelta(hours=12)     # 끝난 알림이 폰에 서 있는 시간 — 이보다 묵은 끝은 다시 안 보낸다
OVER_WAIT = datetime.timedelta(minutes=10)  # 때가 지났는데 상태를 못 재면 이만큼 기다렸다가 걷는다


def _print(row, f, g):
    """보낸 글의 지문 「상태.글」 — 앞이 바뀌면 바로, 뒤만 바뀌면 15분에 한 번 보낸다."""
    def h(*parts):
        return hashlib.sha256(repr(parts).encode()).hexdigest()[:16]
    return h(f.issue_id, g.mood, g.step, g.title, row["until"]) + "." + h(row["since"], dataclasses.astuple(g))


def _set(conn, wid, was="on", **cols):
    """`was` 상태인 그 행을 고친다. 그사이 사람이 그만뒀으면 거짓."""
    with applink.tx(conn):
        return conn.execute(f"UPDATE live_watch SET {', '.join(c + '=?' for c in cols)} WHERE id=? AND state=?",
                            (*cols.values(), wid, was)).rowcount > 0


def _get(conn, wid):
    return conn.execute("SELECT * FROM live_watch WHERE id=?", (wid,)).fetchone()


class Worker:
    """지켜보기 한 회차. 회차 사이에 기억하는 것은 마지막으로 센 재료뿐이고, 보낸 글과 때는 표에 있다 — 콘솔이 다시 떠도 이어 간다.

    `send(row, face, ring, now, only=None) -> bool` 은 모든 폰에(`only` 면 그 폰에만) 글을 보내고, 보냈으면 참이다."""

    def __init__(self, send, *, mark=None, facts=facts, lists=None):
        self._send, self._mark_fn, self._facts, self._lists = send, mark, facts, lists
        self.waiting = False        # 새 세션 목록을 기다린다 — 고리가 곧 다시 부른다
        self._ended = None          # 마지막 끝의 (번호, 재료) — 못 보냈을 때 다시 보낼 것
        self._missed = {}           # 폰 번호: 다시 달라고 한 글을 못 보낸 때 — `RETRY_SEC` 뒤 한 번 더 보낸다
        self._forget(None)

    def _forget(self, key):
        """앞에 센 것을 버린다. `key` 는 (번호, 켠 때) — 「12시간 더」는 같은 번호를 다시 켜므로 번호만으로는 앞 것을 못 가른다."""
        self._key, self._got, self._mark = key, None, None
        self._counted = self._need = None       # 마지막으로 센 때, 이 때보다 늦게 모은 목록이 있어야 한다(epoch 초)
        self._moved = 0.0                       # 낌새가 마지막으로 바뀐 때
        self._fail = None                       # 못 보낸 (지문, 때)

    def once(self, conn, now) -> str:
        """`idle` 볼 것이 없다 · `same` 보낼 것이 없다(못 보냈다) · `sent` 보냈다 · `end` 끝났다 · `over` 시간이 다 됐다."""
        self.waiting = False
        row = current(conn)
        if row is None:
            _AGAIN.clear()
            self._missed.clear()
            return self._late(conn, now)
        if new := donefacts.promoted(conn).get(row["issue_id"]):    # 팀 이슈로 올라가 번호가 바뀌었다
            if not _set(conn, row["id"], issue_id=new):
                return "idle"
            row = _get(conn, row["id"])
            self._forget((row["id"], row["began"]))
        issue = tracker.get(conn, row["issue_id"])
        if issue is None:           # 지운 이슈 — 더 말할 것이 없으니 조용히 내린다
            stop(conn, wid=row["id"], why="gone", now=now)
            return "idle"
        f = self._look(conn, row, now)
        until = datetime.datetime.fromisoformat(row["until"])
        if f is None:
            if now < until + OVER_WAIT:
                return "same"
            f = Facts(row["issue_id"], issue["title"] or "", "none", 0, hours=int(defaults.get(conn, "watch.hours")))
        f = self._carry(row, f)
        if f.mood in _ENDS:
            return self._end(conn, row, f, "done", now)
        if now >= until:
            return self._end(conn, row, dataclasses.replace(f, mood="over"), "over", now)
        got = self._tell(conn, row, f, now)
        self._again(conn, row["id"], f, now, got)
        return got

    def _again(self, conn, wid, f, now, got):
        """다시 달라고 한 폰에만 지금 글을 소리 없이 보낸다. 못 보냈으면 1분 뒤 한 번만 더 보낸다. 보낸 지문과 때는 안 고친다 — 다른 폰의
        차례가 밀리지 않게."""
        for pid in [p for p, at in self._missed.items() if not 0 <= (now - at).total_seconds() < RETRY_SEC]:
            del self._missed[pid]
            self._resend(conn, wid, f, now, pid)
        while _AGAIN:
            pid = _AGAIN.pop()
            self._missed.pop(pid, None)
            if got != "sent" and not self._resend(conn, wid, f, now, pid):      # 방금 모두에게 보냈으면 그 폰도 받았다
                self._missed[pid] = now

    def _resend(self, conn, wid, f, now, pid):
        """그 폰에만 보낸다. 못 보냈으면 거짓이고, 그사이 그만뒀으면 보낼 것이 없으니 참이다."""
        row = _get(conn, wid)
        if row["state"] != "on":
            return True
        ok = self._send(row, face(f), False, now, only=pid)
        return not self._still(conn, wid) or ok

    def _look(self, conn, row, now):
        """지금의 재료 — 셀 때가 아니면 앞에 센 것. 세션 목록은 보는 창이 없으면 아무도 새로 안 모아, 여기서 낌새 뒤의 것을 청해 받는다."""
        import menucount
        t = now.timestamp()
        if self._key != (row["id"], row["began"]):
            self._forget((row["id"], row["began"]))
        mark = (self._mark_fn or menucount.issue_mark)(conn)
        if self._counted is None and self._need is None:
            self._mark, self._need = mark, t - LIST_OLD_SEC
        elif mark != self._mark:        # 앞의 `_need` 는 그대로 둔다 — 바쁠 때 자꾸 미루면 영영 못 센다
            self._mark, self._moved = mark, t
            self._need = t if self._need is None else self._need
        elif self._need is None and not 0 <= t - self._counted < RECOUNT_SEC:
            self._need = t
        if self._need is None:
            return self._got
        lists = self._lists or menucount.SessionList
        started = lists.started()
        if (started is None or started < self._need) and 0 <= t - self._need < LIST_WAIT_SEC:
            if lists.busy():
                self.waiting = True
            elif started is None or t - started >= menucount.LIST_GAP_S:
                lists.refresh()
                self.waiting = True
            return self._got
        self._got = self._count(conn, row["issue_id"], now)
        if self._got is not None:
            self._counted = t
            self._need = self._moved if started is not None and started < self._moved else None     # 센 목록 뒤에 또 바뀌었다
        return self._got

    def _count(self, conn, iid, now):
        """재료를 센다. 세다 지면 한 줄 남기고 None — 걷을 때는 재료 없이도 와야 한다."""
        try:
            return self._facts(conn, iid, now)
        except Exception as e:  # noqa: BLE001
            print(f"live-watch: #{iid} 의 상태를 못 셌다 — {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            return None

    def _carry(self, row, f):
        """단계를 모르면 앞 단계를 물려받는다."""
        if f.step or not row["step"]:
            return f
        return dataclasses.replace(f, step=row["step"], mood=_STEP_MOODS[row["step"]] if f.mood == "none" else f.mood)

    def _since(self, conn, row, f, now):
        """이 상태가 시작된 때. 켜고 처음이면 단계 기록에서 찾는다 — 켠 때가 아니라 단계가 바뀐 때다."""
        at = f.event_at if f.mood in ("ask", "stuck", "rest", "repair") else None
        if not row["mood"] and at is None:
            import stagelog
            last = stagelog.current(conn, [f.issue_id]).get(f.issue_id)
            if last and _STAGE_STEP.get(last["stage"]) == f.step:
                at = _dt(last["at"])
        if at is None or at > now or _ts(at) < row["since"]:
            at = now
        return _ts(at)

    def _tell(self, conn, row, f, now):
        if (f.mood, f.step) != (row["mood"], row["step"]):
            if not _set(conn, row["id"], mood=f.mood, step=f.step, since=self._since(conn, row, f, now)):
                return "idle"
            row = _get(conn, row["id"])
        g = face(f)
        new, old = _print(row, f, g), row["sent_print"]
        age = (now - datetime.datetime.fromisoformat(row["sent_at"])).total_seconds() if row["sent_at"] else -1
        if new.split(".")[0] == old.split(".")[0] and 0 <= age < (ALIVE_SEC if new == old else EVENT_SEC):
            return "same"
        if self._fail and self._fail[0] == new and 0 <= (now - self._fail[1]).total_seconds() < RETRY_SEC:
            return "same"
        if _get(conn, row["id"])["state"] != "on":      # 세는 사이 그만뒀다
            return "idle"
        if not self._send(row, g, False, now):
            self._fail = new, now
            return "same" if self._still(conn, row["id"]) else "idle"
        self._fail = None
        return "sent" if _set(conn, row["id"], sent_print=new, sent_at=_ts(now)) or self._still(conn, row["id"]) else "idle"

    def _still(self, conn, wid):
        """보내고 난 뒤에도 켜져 있나. 보내는 사이 그만뒀으면 늦게 선 그 글을 다시 거두게 한다(새로 보는 것이 있으면 그 글이 덮는다)."""
        if _get(conn, wid)["state"] == "on":
            return True
        _fell()
        return False

    def _end(self, conn, row, f, state, now):
        """끝을 먼저 적고 한 번 보낸다 — 적은 뒤에 콘솔이 죽거나 보내기가 져도 다시 울리지 않는다."""
        # 때가 다 된 행은 하던 상태를 남긴다. 「더 보기」로 다시 켜면 이어진다
        mood = row["mood"] if state == "over" else f.mood
        if not _set(conn, row["id"], state=state, why="time" if state == "over" else f.mood, ended=_ts(now), mood=mood,
                    step=f.step, since=_ts(now), sent_print="", tries=0):
            return "idle"
        self._ended = row["id"], f
        ring = state == "done" and end_rings(conn) and not _quiet(conn, now) and not _news_rang(conn, row["issue_id"], now)
        self._send_end(conn, _get(conn, row["id"]), f, ring, now)
        return "end" if state == "done" else "over"

    def _send_end(self, conn, row, f, ring, now):
        g = face(f)
        if not self._send(row, g, ring, now):
            return False
        return _set(conn, row["id"], row["state"], sent_print=_print(row, f, g), sent_at=_ts(now),
                    **({"rang_at": _ts(now)} if ring else {}))

    def _late(self, conn, now):
        """`on` 이 없을 때 — 못 보낸 마지막 끝이 있으면 소리 없이 다시 보낸다."""
        row = conn.execute("SELECT * FROM live_watch ORDER BY ended DESC, id DESC LIMIT 1").fetchone()
        if row is None or row["state"] not in ("done", "over") or row["sent_print"] or row["tries"] >= END_TRIES:
            return "idle"
        age = now - datetime.datetime.fromisoformat(row["ended"])
        if not datetime.timedelta(seconds=RETRY_SEC * (row["tries"] + 1)) <= age < END_KEEP:
            return "idle"
        if not _set(conn, row["id"], row["state"], tries=row["tries"] + 1):
            return "same"
        f = self._ended[1] if self._ended and self._ended[0] == row["id"] else self._count(conn, row["issue_id"], now)
        if f is None:               # 다시 뜬 콘솔이 아직 못 셌다 — 적어 둔 상태로 끝을 알린다
            issue = tracker.get(conn, row["issue_id"])
            if issue is None:
                return "same"
            f = Facts(row["issue_id"], issue["title"] or "", "none", 0, hours=int(defaults.get(conn, "watch.hours")),
                      report=tracker.latest_report_ids(conn, [row["issue_id"]]).get(row["issue_id"], 0))
        f = dataclasses.replace(f, mood="over" if row["state"] == "over" else row["mood"], step=row["step"])
        return "sent" if self._send_end(conn, row, f, False, now) else "same"


_KICK = threading.Event()
_DOWN = threading.Event()       # 그만뒀다 — 스레드가 거둔다. 못 하고 콘솔이 꺼져도 `app_tag` 에 거둘 차례로 적혀 있어 쓸기가 거둔다
_AGAIN = set()                  # 지금 글을 다시 받을 폰 번호
_ASKED = {}                     # 폰 번호: 다시 달라는 부탁을 마지막으로 받아들인 때(monotonic)
AGAIN_GAP_SEC = 10              # 같은 폰이 이 안에 또 청하면 답만 한다


def kick():
    """스레드를 바로 깨운다 — 켜고 끈 것이 폰에 곧 닿게."""
    _KICK.set()


def _fell():
    _DOWN.set()
    kick()


def _take_down(conn):
    """그만둔 뒤 새로 보는 것이 없으면 폰의 알림을 거둔다. 새로 보는 것이 있으면 그 글이 덮는다."""
    if _DOWN.is_set():
        _DOWN.clear()
        if current(conn) is None:
            apppush.watch_clear()


def _phones(row, face, ring, now, only=None):
    """`Worker` 의 진짜 보내기. 켠 뒤에 발송처에서 앱을 뺐으면 안 보낸다. 끝난 글이면 서 있던 장을 거둔다 — 안 거두면 끝난 일이 도는 것처럼 남는다."""
    if "app" not in notify.enabled_sinks():
        if face.ends:
            apppush.watch_clear()
        return False
    return apppush.watch(face, wid=row["id"], iid=row["issue_id"], since=row["since"], until=row["until"], ring=ring, only=only)


def _quiet(conn, now):
    """지금이 알림의 조용한 시간인가."""
    pref = dict(notify.load_pref(conn), min_prio=1, mute_kinds=())
    return notify.gate_of("", notify.URGENT - 1, f"{now:%H:%M}", pref) == "quiet"


def _loop(worker, *, wait=_KICK.wait):
    while True:
        _KICK.clear()
        try:
            conn = tracker.connect()
            try:
                _take_down(conn)
                worker.once(conn, datetime.datetime.now().replace(microsecond=0))
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 고리는 죽지 않는다, 다음 회차로
            print(f"live-watch: 회차 실패 — {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        wait(NEAR_SEC if worker.waiting else TICK_SEC)


def start_thread(send=_phones):
    """콘솔이 뜰 때 부른다 — 데몬 스레드 `live-watch`."""
    th = threading.Thread(target=_loop, args=(Worker(send),), name="live-watch", daemon=True)
    th.start()
    return th
