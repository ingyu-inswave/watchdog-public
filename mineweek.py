"""「내가 할 일」 매주 하는 일의 순수 모델(이슈 #20152 판 3).

반복은 표 `issue_repeat`(tracker) — 이 모듈은 순수하다. DB 도 시계도 읽지 않고 오늘·지금은 늘 인자(`datetime.date`·
`datetime.datetime`)다. 요일은 글자(월~일 차례, 예 `목`·`월목`)이고 배치 요일(월=0)과는 `DAYS.index` 로 맞춘다.

「이번 차례」는 늘 이슈의 기한(`due`)이다 — 끝내거나 건너뛰면 `next_due`, 요일을 바꾸면 `change_due`, 다시 열면 `reopen_due`.
발사 전 문(`gate`)은 배치가, 초안 상태(`draft_state`)·행의 말(`draft_word`)·메모 맨 위 줄(`draft_line`)은 그리는 쪽이 쓴다.
잡·스케줄·이력은 부르는 쪽이 `batch` 의 읽기 함수로 읽어 인자로 넘긴다 — 이 모듈은 그 표 이름을 모른다.
"""
import hashlib
from datetime import date, datetime, timedelta

from mine import md

DAYS = "월화수목금토일"          # 월=0 — `batch.WEEKDAYS` 와 같은 차례
DESK = "월화수목금"              # 요일 단추에 늘 서는 날(토·일은 걸려 있을 때만)
DRAFT_GRACE_MIN = 20             # 차례 날 작업 시각에서 이만큼 지나도 안 떴으면 「안 떴다」
UNDO_MAX_SEC = 120               # 되돌리기 창

# 행의 말(계획이 정한 것 8)
WORD = "매주"
WORD_MAKE = "초안 만드는 중"
WORD_READY = "초안 확인할 차례"
WORD_FAIL = "초안이 안 왔다"
# 펼친 메모 맨 위 한 줄(계획이 정한 것 8)
LINE_READY = "{day}치 초안이 {at} 에 왔다. 읽고 올린 뒤 「이번 차례 끝」을 누른다"
LINE_MAKE = "{at} 에 띄웠다. 다 되면 여기 선다"
LINE_FAIL_TAIL = "직접 쓰고 끝내도 된다"
# 초안 상태의 까닭(계획이 정한 것 6)
WHY_ENDED = "{at} 에 띄운 세션이 초안 없이 끝났다"
WHY_RUN_FAIL = "{at} 에 띄우지 못했다"
WHY_NOT_LAUNCHED = "{day} 차례에 초안 작업이 안 떴다"
# 초안 작업 고르개(계획이 정한 것 9)
JOB_NONE = "없음 — 직접 쓴다"
JOB_OFF = "꺼져 있다 — 배치에서 켠다"
JOB_TAKEN = "이미 #{iid} 이 쓴다"
MISMATCH = "고른 작업은 {when} 에 돈다 — 이 일의 요일({days})과 다르다"
# 쓰기 길(계획이 정한 것 10) — 메모 줄, 알림, 거절
MEMO_END = "{day} 차례를 끝냈다"
MEMO_SKIP = "{day} 차례를 건너뛰었다"
SAID_END = "{day} 차례를 끝냈다. 다음은 {next}"
SAID_SKIP = "건너뛰었다. 다음은 {next}"
SAID_ON = "매주로 바꿨다. 다음은 {next}"
SAID_DAYS = "요일을 바꿨다. 다음은 {next}"
SAID_OFF = "반복을 껐다. 기한은 그대로다"
SAID_JOB = "초안 작업을 이었다 — {name}"
SAID_NOJOB = "초안 없이 직접 쓴다"
SAID_UNDO = "되돌렸다"
TEAM_OFF = "팀 이슈라 매주는 바꾸지 않는다"
CLOSED_OFF = "끝난 일은 바꾸지 않는다"
NOT_WEEKLY = "매주 하는 일이 아니다"
JOB_BAD = "고를 수 없는 작업이다 — 꺼져 있거나 선언에 없다"
# 발사 전 문(계획이 정한 것 4)
GATE_CLOSED = "#{iid} 이 닫혀 있다"
GATE_NO_DUE = "#{iid} 에 기한이 없다"
GATE_NO_DAYS = "#{iid} 에 매주 요일이 없다"
GATE_BEHIND = "#{iid} 의 지난 차례({due})를 아직 안 끝냈다"
GATE_AHEAD = "#{iid} 의 이번 차례({round})는 이미 끝냈다 — 다음은 {due}"
GATE_SENT = "#{iid} 의 {due} 차례로 이미 띄웠다"
GATE_EARLY = "#{iid} 의 차례({due})는 아직이다"


# ── 요일 글자 ──

def canon(s):
    """요일 글자만 남겨 하나씩, 월~일 차례로. 다른 글자(쉼표·빈칸)는 버린다."""
    got = set(s or "")
    return "".join(c for c in DAYS if c in got)


def valid(s):
    """저장해도 되는 요일 글인가 — 비지 않았고 이미 `canon` 꼴."""
    return bool(s) and canon(s) == s


def word(days):
    """「매주 월·목」."""
    return f"{WORD} {'·'.join(canon(days))}"


def buttons(days):
    """요일 단추에 설 글자 — 월~금, 그리고 걸려 있는 토·일."""
    got = canon(days)
    return DESK + "".join(c for c in "토일" if c in got)


# ── 차례 셈(계획이 정한 것 2) ──

def _date(v):
    """date 또는 `YYYY-MM-DD`(뒤에 시각이 붙어도 된다) → date. 비었거나 꼴이 틀리면 None."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _stamp(v):
    """`YYYY-MM-DDTHH:MM:SS`(빈칸 가름도 받는다) → naive datetime. 못 읽거나 시간대(`+09:00`·`Z`)가 붙었으면 None."""
    if isinstance(v, datetime):
        return v if v.tzinfo is None else None
    if not v:
        return None
    try:
        got = datetime.fromisoformat(str(v).strip().replace(" ", "T", 1))
    except ValueError:
        return None
    return None if got.tzinfo is not None else got      # 시간대가 붙은 글은 안 받는다 — 표식·이력은 모두 naive 라 견주다 터진다


def _hm(v):
    s = _stamp(v)
    return s.strftime("%H:%M") if s else ""


def first_on(days, start):
    """`start` 부터(그날 포함) 첫 요일 날짜. 요일이 비면 `ValueError`."""
    got = canon(days)
    if not got:
        raise ValueError("요일이 없다")
    start = _date(start)
    for i in range(7):
        d = start + timedelta(days=i)
        if DAYS[d.weekday()] in got:
            return d
    raise ValueError("요일이 없다")         # 닿지 않는다 — 글자가 하나라도 있으면 7일 안에 있다


def next_due(days, due, today):
    """차례를 끝내거나 건너뛴 뒤의 기한 — `max(due, today)` 다음 날부터 첫 요일(미리 끝내면 다음 주, 늦게 끝내면 오늘 뒤)."""
    return first_on(days, max(_date(due), _date(today)) + timedelta(days=1))


def change_due(days, done, today):
    """요일을 바꾼(또는 처음 건) 뒤의 기한 — 이미 끝낸 차례(`done`) 뒤, 오늘부터의 첫 요일."""
    done = _date(done)
    today = _date(today)
    return first_on(days, max(today, done + timedelta(days=1)) if done else today)


def reopen_due(days, today):
    """다시 연 뒤의 기한 — 오늘부터 센다."""
    return first_on(days, today)


# ── 발사 전 문(계획이 정한 것 4) ──

def gate(*, state, due, days, draft_due, today, iid, runs):
    """작업이 도는 날(`today`)에 이 이슈의 차례로 띄워도 되나 — `(True, "")` 또는 `(False, 까닭)`. 까닭에는 `#<번호>` 가 든다.

    state: 이슈 상태(없는 이슈는 None). due·draft_due: `YYYY-MM-DD` 또는 빈 값. runs: 작업이 도는 요일 집합(월=0, 켜진
    스케줄을 합친 것). 띄우는 날은 차례 날 하나, 작업이 차례 날에 안 돌면 그 하루 전(수요일 작업, 차례 목요일)이다 —
    어긋남 줄(`mismatch`·`_covered`)과 같은 잣대라, 차례 날에도 도는 작업은 앞선 날에 띄우지 않는다."""
    if not state or state == "done":
        return False, GATE_CLOSED.format(iid=iid)
    due_d = _date(due)
    if due_d is None:
        return False, GATE_NO_DUE.format(iid=iid)
    if not canon(days):
        return False, GATE_NO_DAYS.format(iid=iid)
    today = _date(today)
    rnd = first_on(days, today)
    if due_d < rnd:
        return False, GATE_BEHIND.format(iid=iid, due=md(due_d))
    if due_d > rnd:
        return False, GATE_AHEAD.format(iid=iid, round=md(rnd), due=md(due_d))
    if _date(draft_due) == due_d:
        return False, GATE_SENT.format(iid=iid, due=md(due_d))
    # 여기서 `today` 와 차례 날 사이에는 다른 요일이 없다(`rnd == due_d`) — 하루 전이 앞 차례 날이면 위에서 이미 접혔다
    if today == due_d or (today == due_d - timedelta(days=1) and due_d.weekday() not in set(runs or ())):
        return True, ""
    return False, GATE_EARLY.format(iid=iid, due=md(due_d))


def launch_on(due, days, scheds):
    """이 차례(`due`)를 문(`gate`)이 띄우는 `(날, "HH:MM")` — 차례 날에 도는 스케줄이 있으면 그날, 없으면 하루 전(앞 차례 날이
    아닐 때)에 도는 스케줄. 어느 쪽도 없으면 `(None, "")`. scheds: `[(요일 집합(월=0), "HH:MM")]`."""
    d = _date(due)
    if d is None:
        return None, ""
    hm = slot_at(d, scheds)
    if hm:
        return d, hm
    eve = d - timedelta(days=1)
    if DAYS[eve.weekday()] in canon(days):
        return None, ""
    hm = slot_at(eve, scheds)
    return (eve, hm) if hm else (None, "")


# ── 작업 스케줄 ──

def _minutes(hm):
    try:
        h, m = str(hm).split(":", 1)
        return int(h) * 60 + int(m)
    except ValueError:
        return 24 * 60


def slot_at(due, scheds):
    """그 날(`due`) 요일에 도는 가장 이른 작업 시각 `HH:MM`, 없으면 "". scheds: `[(요일 집합(월=0), "HH:MM")]`."""
    d = _date(due)
    if d is None:
        return ""
    times = [hm for wds, hm in scheds or () if d.weekday() in wds]
    return min(times, key=_minutes) if times else ""


def sched_word(scheds):
    """「매주 목 08:30」(스케줄이 여럿이면 「 · 」로 잇는다, 이레 다 돌면 「매일」) — `batch.dow_label` + 시각과 같은 꼴."""
    out = []
    for wds, hm in scheds or ():
        names = [DAYS[i] for i in sorted(wds) if 0 <= i <= 6]
        head = "매일" if len(names) == 7 else f"{WORD} {'·'.join(names)}"
        out.append(f"{head} {hm}")
    return " · ".join(out)


def _covered(i, got, runs):
    """이 일의 요일 `i`(월=0)의 차례를 작업이 띄울 수 있나 — 그 차례를 문(`gate`)이 띄우는 날, 곧 앞 요일 뒤부터 `i` 까지
    가운데 차례 날과 그 하루 전에 도는 날이 있으면 덮인다(계획이 정한 것 4 — 문은 차례 날, 그날 안 도는 작업이면 하루 전에 띄운다)."""
    idx = [DAYS.index(c) for c in got]
    before = [j for j in idx if j < i]
    prev = max(before) if before else max(idx) - 7          # 주를 넘어 앞 요일(하나뿐이면 지난주의 그 요일)
    gap = i - prev                                          # 그 차례를 띄우는 창의 날 수(1~7)
    return any((i - k) % 7 in runs for k in range(min(gap, 2)))


def mismatch(days, scheds):
    """어긋남 줄(계획이 정한 것 9) — 이 일의 요일 가운데 작업이 띄울 수 없는 차례가 있으면 그 글, 맞으면(또는 스케줄이 없으면) "".

    차례 날이나 그 하루 전(앞 요일 뒤일 때만)에 도는 작업은 맞다 — 수요일 작업은 목요일 일의 초안을 하루 전에 띄운다."""
    got = canon(days)
    if not got or not scheds:
        return ""
    runs = set()
    for wds, _hm in scheds:
        runs |= set(wds)
    if all(_covered(DAYS.index(c), got, runs) for c in got):
        return ""
    return MISMATCH.format(when=sched_word(scheds), days="·".join(got))


# ── 초안 상태(계획이 정한 것 6) ──

def _st(k, rid=None, at="", why=""):
    return {"k": k, "rid": rid, "at": at, "why": why}


def _launch_run(runs, since):
    """띄운 표식(`since`) 뒤의 첫 발사 이력 — 세션 번호(`bg`)가 있는 것 가운데 가장 이른 것. runs 는 새것 먼저."""
    got = None
    for r in runs or ():
        at = _stamp(r.get("at"))
        if r.get("bg") and at is not None and (since is None or at >= since):
            got = r
    return got


def draft_state(*, job, on, due, today, now, draft_due, draft_at, reports, runs, live, scheds, days=""):
    """이번 차례의 초안 상태 — `{"k": later|make|ready|fail|off, "rid", "at", "why"}`(`later` 에는 띄울 날 `on` 이 붙을 수
    있다). 작업이 없거나 기한이 없으면 None.

    job: 이슈가 쥔 작업 키(빈 값은 없음). on: 작업 행이 켜졌나. due·draft_due: `YYYY-MM-DD`. draft_at: 띄운 때.
    reports: `[(rid, created)]`(그 이슈의 리포트). runs: `[{"at", "ok", "bg", "first"}]` 그 작업의 최근 이력, 새것 먼저.
    live: 산 세션 번호 집합(앞 8자로 견준다), 못 읽었으면 None. scheds: `[(요일 집합(월=0), "HH:MM")]` 켜진 스케줄.
    days: 이 일의 요일 — 띄울 날(`launch_on`)을 문과 같게 센다(하루 전이 앞 차례 날이면 그날은 안 띄운다).
    리포트를 누가 붙였는지는 안 가린다."""
    if not job:
        return None
    due_d = _date(due)
    if due_d is None:
        return None
    if not on:
        return _st("off")
    if _date(draft_due) == due_d:
        since = _stamp(draft_at)
        fresh = [(rid, _stamp(c)) for rid, c in reports or ()]
        fresh = [(rid, c) for rid, c in fresh if c is not None and (since is None or c >= since)]
        if fresh:
            rid, c = max(fresh, key=lambda x: (x[1], x[0]))
            return _st("ready", rid=rid, at=c.strftime("%H:%M"))
        at = _hm(draft_at)
        if live is None:
            return _st("make", at=at)
        run = _launch_run(runs, since)
        alive = {str(x)[:8] for x in live}
        if run is not None and str(run["bg"])[:8] in alive:
            return _st("make", at=at)
        return _st("fail", at=at, why=WHY_ENDED.format(at=at))
    # 아직 안 띄웠다 — 차례 하루 전 0시 뒤의 실패 이력이 먼저
    eve = datetime.combine(due_d - timedelta(days=1), datetime.min.time())
    for r in runs or ():
        at = _stamp(r.get("at"))
        if at is not None and at >= eve and not r.get("ok"):
            hm = at.strftime("%H:%M")
            why = WHY_RUN_FAIL.format(at=hm)
            first = (r.get("first") or "").strip()
            return _st("fail", at=hm, why=f"{why} — {first}" if first else why)
    day, slot = launch_on(due_d, days, scheds)
    if slot:
        # 문이 띄우는 날(차례 날, 그날 안 도는 작업이면 하루 전)의 작업 시각 — 행의 말도 그날을 댄다
        h, m = divmod(_minutes(slot), 60)
        late = datetime.combine(day, datetime.min.time()) + timedelta(hours=h, minutes=m + DRAFT_GRACE_MIN)
        if _stamp(now) < late:
            return dict(_st("later", at=slot), on=day.isoformat())
    elif _date(today) <= due_d:
        # 띄울 스케줄이 없다(어긋남 줄이 선다) — 차례 날이 지나기 전까지는 기다린다
        return _st("later")
    return _st("fail", at=slot, why=WHY_NOT_LAUNCHED.format(day=md(due_d)))


def draft_word(st, due):
    """제목 뒤 초안 말 `(글, 색)` — 색은 `""`(흐림)·`"work"`·`"warn"`(호박)·`"bad"`(빨강). 없음·꺼짐은 `("", "")`."""
    k = (st or {}).get("k")
    if k == "later":
        d = _date(st.get("on")) or _date(due)
        if d is None:
            return ("", "")
        at = st.get("at") or ""
        return (f"{md(d)} {at} 에 초안" if at else f"{md(d)} 초안", "")
    if k == "make":
        return (WORD_MAKE, "work")
    if k == "ready":
        return (WORD_READY, "warn")
    if k == "fail":
        return (WORD_FAIL, "bad")
    return ("", "")


def draft_line(st, due):
    """펼친 메모 맨 위 한 줄 `(아이콘, 글, 색)` — `ready`·`make`·`fail` 만, 그 밖은 `("", "", "")`."""
    k = (st or {}).get("k")
    at = (st or {}).get("at") or ""
    if k == "ready":
        d = _date(due)
        return ("person", LINE_READY.format(day=md(d) if d else "", at=at), "warn")
    if k == "make":
        return ("progress_activity", LINE_MAKE.format(at=at), "work")
    if k == "fail":
        why = (st.get("why") or "").rstrip(". ")
        return ("warning", f"{why}. {LINE_FAIL_TAIL}" if why else LINE_FAIL_TAIL, "bad")
    return ("", "", "")


# ── 지문과 첫머리 한 줄 ──

def was_of(due, state, rep):
    """매주 쓰기의 「그릴 때의 판」 지문 — `due`·`state`·`days`·`job`·`done`·`draft_due`(`mine.was_of` 와 같은 꼴).
    rep: 반복 줄(dict) 또는 None(반복 없음)."""
    rep = rep or {}
    parts = (due or "", state or "", rep.get("days") or "", rep.get("job") or "", rep.get("done") or "",
             rep.get("draft_due") or "")
    return hashlib.sha1("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:16]


def prefix_line(iid, due):
    """초안 세션 발사문의 첫머리 한 줄(계획이 정한 것 5) — 위치 글자는 `{wd_bin}` 자리표시 그대로(실행기가 채운다)."""
    day = md(_date(due))
    return (f"이 세션은 관제소 이슈 #{iid} 의 {day} 차례 초안을 만든다. 다 쓴 초안은 HTML 파일로 저장해 "
            f"`{{wd_bin}}/issue-report {iid} <파일.html> \"{day} 차례 초안\" --plain \"초안 — 손으로 쓴 HTML\"` "
            "로 그 이슈에 붙인다. 이슈를 닫거나 차례를 끝내지 않는다 — 사람이 읽고 끝낸다.")
