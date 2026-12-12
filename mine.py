"""「내가 할 일」 탭의 순수 모델(이슈 #20152 판 1).

담당 「직접」인 일이 어느 탭·구획에 서고 어떤 차례로 서는지, 때와 제목 뒤의 말, 메모 토막, 칸에 놓으면 무엇이 바뀌는지
(r2 4절 표)를 여기 한 곳이 정한다. DB 를 읽지 않는다 — 행에 싣는 일은 `flow_view._attach_mine`, 쓰는 일은 `mineact` 다.
시계도 읽지 않는다 — 오늘은 늘 인자 `today: datetime.date` 다.

갈래는 태그 `mine:decide`(정할 것)·`mine:wait`(기다리는 것), 없으면 할 일. 고정은 `pinned`·`pin_rank`.
기다림 시작 날은 기록 줄에서 센다(`wait_from`) — #20147 의 `issue.wait_since`(챙길 날 몫)와 다른 것이라 이름을 달리했다.
"""
import hashlib
import re
from datetime import date, timedelta

TAB = "mine"
TAG_DECIDE = "mine:decide"
TAG_WAIT = "mine:wait"
NOW_DAYS = 7                 # 이 날 수 안의 기한(지난 것 포함)은 「지금 할 것」
SOON_DAYS = 14               # 그 뒤 이 날 수까지는 「14일 안 기한」
MEMO_LINES = 8               # 편 메모에 보이는 마지막 날 글줄 수
# 세로 차례(그리는 차례). 한 일이 설 곳을 고르는 차례는 `section_of` 가 따로 정한다(날짜가 먼저다)
SECTIONS = (("now", "지금 할 것"), ("wait", "기다리는 것"), ("soon", "14일 안 기한"), ("todo", "할 일"),
            ("decide", "정할 것"), ("done", "최근 끝남"))
TARGETS = ("now", "wait", "todo", "decide")       # 놓는 칸 차례
GAL_WORD = {"todo": "할 일", "decide": "정할 것", "wait": "기다리는 것"}

SEC_NAME = dict(SECTIONS)
MEMO_BLOCK = "정보에서 보기"          # 표·코드 울타리·그림 줄을 갈음하는 한 줄
WAIT_START = "기다림 시작"
_MOVE_HEAD = "[옮김]"
_ADD_HEAD = "[담음]"            # 한 줄 담기가 「기다리는 것」으로 담을 때 쓰는 줄 머리(이슈 #20152 판 2, `mineadd.WAIT_LINE`)
_UNDO_RE = re.compile(r"^\[되돌림\]\s*#(\d+)")
_BULLET_RE = re.compile(r"^(?:[-*+]|#{1,6})\s+")
_HUMAN_SRC = ("web", "sync", "")
_WEEK = "월화수목금토일"
HERE = "여기 있다"
SAME = "그대로다"
TEAM_OFF = "팀 이슈라 갈래는 바꾸지 않는다. 고정만 한다"
CLOSED_OFF = "끝난 일은 옮기지 않는다"


# ── 날짜 ──

def _day(s):
    """`YYYY-MM-DD`(뒤에 시각이 붙어도 된다) → date. 비었거나 꼴이 틀리면 None."""
    if not s:
        return None
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def md(d):
    """「12/11(금)」 꼴."""
    return f"{d.month}/{d.day}({_WEEK[d.weekday()]})"


def _days(due, today):
    """기한까지 남은 날 수(지났으면 음수). 기한이 없으면 None."""
    d = _day(due)
    return None if d is None else (d - today).days


# ── 담당과 탭 ──

def is_direct(owner, assignee, login):
    """담당이 「직접」(`owner == "me"`)이고 팀 담당이 비었거나 나(`login`, 대소문자 무시)인가."""
    if (owner or "") != "me":
        return False
    a = (assignee or "").strip()
    return not a or a.casefold() == (login or "").strip().casefold()


def on_tab(row):
    """이 행이 「내가 할 일」 탭에 서나(계획이 정한 것 2) — 직접 이슈이고 세션이 쉬는 행만.

    선다: `bucket` 이 `wait`, 산 세션 없는 `done`(회차 끝·닫힘), `me` 이면서 챙길 차례뿐(`rc_only`).
    안 선다(작업 탭): 산 세션, 물음·답 거리(`me`), 막힘(`lead == "bad"`), 예약(`resv`), 도는 것(`run`), 「일 아직」(`work_wait`).
    이슈 없는 세션 행(`free`)과 기술지원(`field`)은 이 탭이 아니다. 닫힌 행(`closed`)은 `done` 갈래로 들어온다."""
    if not row.get("direct") or row.get("free") or row.get("field") or row.get("work_wait"):
        return False
    if (row.get("session") or {}).get("live"):
        return False
    if row.get("lead") == "bad":
        return False
    bucket = row.get("bucket")
    if bucket in ("wait", "done"):
        return True
    return bucket == "me" and bool(row.get("rc_only"))


def gallery(tags):
    """태그 글(쉼표로 가른 것) → 갈래 `"decide"`·`"wait"`·`"todo"`. 둘 다 있으면 기다림이 이긴다."""
    ts = {t.strip() for t in (tags or "").split(",")}
    if TAG_WAIT in ts:
        return "wait"
    return "decide" if TAG_DECIDE in ts else "todo"


def item_of_row(row):
    """`flow.rows` 행 → 이 모듈의 item(순수). 기한은 `row["issue"]["due"]`, 챙길 날 옴은 `rc_only`, 고정은 행의 `pin`·`pin_rank`.

    행에는 태그가 없어서 갈래는 행에 `tags` 가 실렸을 때만 읽고 아니면 할 일이다 — 「오늘 n」(`today_n`)은 갈래를 안 본다.
    갈래·프로젝트·기록이 필요한 자리는 DB 를 읽는 쪽(`flow_view._attach_mine`)이 이 item 위에 덮어 싣는다.

    매주 하는 일(판 3): 행에 실린 `row["week"]`(그리는 쪽이 싣는 반복 줄·초안 상태 `st`·지문 `was` …)를 `week` 에 통째 싣고,
    거기서 `rec`(요일 글자 — `mine_view.item_of` 의 키워드 `rec`(issue_task 행)와 다른 것이다)·`draft`(초안 상태 열쇠)·
    `lead`(「지금 할 것」 문턱 날 수)를 꺼내 둔다. 반복이 없으면 `week` None, `rec`·`draft` 빈 글, `lead` None."""
    iss = row.get("issue") or {}
    wk = row.get("week") or None
    return {"iid": row.get("iid"), "gal": gallery(row.get("tags") or iss.get("tags") or ""),
            "pin": bool(row.get("pin")), "pin_rank": row.get("pin_rank"), "due": iss.get("due") or None,
            "rc": bool(row.get("rc_only")), "closed": bool(row.get("closed")), "done_at": row.get("done_at") or "",
            "week": wk, "rec": (wk or {}).get("days") or "", "draft": (wk or {}).get("draft") or "",
            "lead": (wk or {}).get("lead")}


def was_of(rec):
    """옮기기의 「든 때의 판」 지문 — `updated`·`tags`·`pinned`·`pin_rank`·`state`(DB 행 꼴, `tracker.get`).

    `updated` 는 고정·기록으로 안 올라서 그것만으로는 다른 기기의 고정 변경을 못 잡는다(R10). 그리는 쪽(`data-was`)과
    옮기는 쪽(비교·새 값)이 이 함수 하나를 쓴다. 고정 0 과 NULL 은 같은 「안 고정」이다."""
    rank = rec.get("pin_rank")
    parts = (rec.get("updated") or "", rec.get("tags") or "", "1" if rec.get("pinned") else "0",
             "" if rank is None else str(rank), rec.get("state") or "")
    return hashlib.sha1("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:16]


# ── 기다림 시작 날 ──

def wait_from(logs):
    """되돌려지지 않은 마지막 「[옮김] … · 기다림 시작」 또는 「[담음] … · 기다림 시작」(판 2 한 줄 담기) 줄의 날(`YYYY-MM-DD`).
    없으면 None(계획이 정한 것 3).

    logs: `{"id","at","text"}` 오래된 차례. 「[되돌림] #<번호> …」 줄이 가리킨 줄은 세지 않는다."""
    undone = set()
    for lg in logs:
        m = _UNDO_RE.match((lg.get("text") or "").lstrip())
        if m:
            undone.add(int(m.group(1)))
    got = None
    for lg in logs:
        text = (lg.get("text") or "").lstrip()
        if text.startswith((_MOVE_HEAD, _ADD_HEAD)) and WAIT_START in text and lg.get("id") not in undone:
            got = (lg.get("at") or "")[:10] or None
    return got


# ── 구획과 차례 ──

def _date_now(item, today):
    """날짜(기한 7일 안, 지난 것 포함)나 챙길 날 때문에 「지금 할 것」에 서나 — 고정과 상관없이.

    매주 하는 일(`rec`)은 문턱이 `lead`(없으면 1)일이고, 초안이 와 있으면(`draft == "ready"`) 기한과 상관없이 선다(판 3)."""
    if item.get("draft") == "ready":
        return True
    n = _days(item.get("due"), today)
    if item.get("rec"):
        lead = item.get("lead")
        limit = 1 if lead is None else int(lead)
    else:
        limit = NOW_DAYS
    return (n is not None and n <= limit) or bool(item.get("rc"))


def section_of(item, today):
    """한 일이 설 구획 열쇠(계획이 정한 것 6 — 처음 맞는 곳). 닫힘이면 `done`.

    지금 할 것(고정·지난 기한·7일 안 기한·챙길 날 옴) → 14일 안 기한(8~14일) → 기다리는 것 → 정할 것 → 할 일."""
    if item.get("closed"):
        return "done"
    if item.get("pin") or _date_now(item, today):
        return "now"
    n = _days(item.get("due"), today)
    if n is not None and n <= SOON_DAYS:
        return "soon"
    gal = item.get("gal") or "todo"
    return gal if gal in ("wait", "decide") else "todo"


def _now_key(item, today):
    """「지금 할 것」 차례(r2 판단 33) — 지난 기한, 오늘, 챙길 날 옴, 날짜 없는 고정(`tracker.pin_key`), 날짜 차례.
    8일 넘게 남은 기한의 고정은 날짜 차례 맨 끝. 초안이 와 있는 매주 일(`draft == "ready"`)은 지난 기한이 아니면
    오늘 기한 무리의 맨 앞이다(판 3 — 「오늘 n」 개가 맨 앞 n 행)."""
    import tracker                 # 지연 import — tracker 가 무겁다
    iid = item.get("iid") or 0
    n = _days(item.get("due"), today)
    due = item.get("due") or ""
    if n is not None and n < 0:
        return (0, due, iid)
    if item.get("draft") == "ready":
        return (1, 0, iid)
    if n == 0:
        return (1, 1, iid)
    if item.get("rc"):
        return (2, "", iid)
    if n is None:
        return (3, tracker.pin_key(item), iid)
    return (4, n > NOW_DAYS, due, iid)


def order(items, sec, today):
    """한 구획 안의 차례. 새 목록을 돌려준다.

    now: `_now_key`. todo·decide: 프로젝트 이름 가나다(없으면 끝) 다음 번호(1회차 판단 15).
    wait: 오래 기다린 것 먼저, 시작 날 없는 것은 끝, 같으면 번호(계획이 정한 것 7). soon: 기한 차례 다음 번호.
    done: 닫힌 시각(`done_at`) 늦은 순."""
    if sec == "now":
        return sorted(items, key=lambda x: _now_key(x, today))
    if sec in ("todo", "decide"):
        return sorted(items, key=lambda x: (not x.get("project"), x.get("project") or "", x.get("iid") or 0))
    if sec == "wait":
        return sorted(items, key=lambda x: (not x.get("wait_from"), x.get("wait_from") or "", x.get("iid") or 0))
    if sec == "soon":
        return sorted(items, key=lambda x: (x.get("due") or "9999", x.get("iid") or 0))
    if sec == "done":
        return sorted(items, key=lambda x: (x.get("done_at") or "", x.get("iid") or 0), reverse=True)
    raise ValueError(f"모르는 구획: {sec}")


def today_n(items, today):
    """「오늘 n」 — 지난 기한, 오늘 기한, 챙길 날 옴, 초안이 와 있는 매주 일(닫힌 것 빼고). 탭 곁의 수와 「지금 할 것」 머리의 호박 수(1회차 판단 5).
    `today` 가 None 이면 0 — 오늘을 안 넘긴 호출자는 이 수를 세지 않는다(R3)."""
    if today is None:
        return 0
    n = 0
    for it in items:
        if it.get("closed"):
            continue
        d = _days(it.get("due"), today)
        if (d is not None and d <= 0) or it.get("rc") or it.get("draft") == "ready":
            n += 1
    return n


# ── 때와 제목 뒤의 말 ──

def when_word(due, today):
    """때 열의 (글, 색 열쇠). 오늘·지남은 `warn`(호박). 기한이 없으면 ("", "")."""
    d = _day(due)
    if d is None:
        return ("", "")
    n = (d - today).days
    if n < 0:
        return (f"{md(d)} {-n}일 지남", "warn")
    if n == 0:
        return (f"{md(d)} 오늘", "warn")
    if n == 1:
        return (f"{md(d)} 내일", "")
    return (f"{md(d)} {n}일 뒤", "")


def _wait_word(item, today):
    start = _day(item.get("wait_from"))
    if start is None:
        return "기다림"
    n = (today - start).days
    return "오늘부터 기다림" if n <= 0 else f"{n}일째 기다림"


def tail_word(item, today):
    """제목 바로 뒤의 말 — `tail_parts` 의 글을 「 · 」로 잇는다."""
    return " · ".join(t for t, _tone in tail_parts(item, today))


def tail_parts(item, today):
    """제목 바로 뒤의 말 조각 `[(글, 색)]`(1회차 판단 14, r2 판단 9). 색은 `""`·`"work"`·`"warn"`·`"bad"`.

    매주 하는 일(판 3)은 「매주 월·목」이 먼저, 그 뒤 초안 말(`mineweek.draft_word` — 상태는 `item["week"]["st"]`, 없으면
    `draft` 열쇠만), 그 뒤 아래의 지금 말이다. 닫힌 일은 매주 말이 없다.

    기다리는 것은 「43일째 기다림」(오늘 시작이면 「오늘부터 기다림」, 시작 날 없으면 「기다림」) — 이 말이 갈래도 말하므로
    「기다리는 것」 낱말을 따로 붙이지 않는다. 14일 넘게 남은 기한은 「1/8(금)까지」. 「지금 할 것」·「14일 안」 행의 정할 것은
    「정할 것」. 팀 이슈는 「팀 이슈」. 닫힌 일은 팀 이슈 표시만."""
    parts = []
    closed = bool(item.get("closed"))
    gal = item.get("gal") or "todo"
    if not closed:
        if item.get("rec"):
            import mineweek       # 지연 import — mineweek 가 이 모듈의 `md` 를 쓴다
            parts.append((mineweek.word(item["rec"]), ""))
            st = (item.get("week") or {}).get("st") or ({"k": item["draft"]} if item.get("draft") else None)
            dw = mineweek.draft_word(st, item.get("due"))
            if dw[0]:
                parts.append(dw)
        if gal == "wait":
            parts.append((_wait_word(item, today), ""))
        n = _days(item.get("due"), today)
        if n is not None and n > SOON_DAYS:
            parts.append((f"{md(_day(item.get('due')))}까지", ""))
        if gal == "decide" and section_of(item, today) in ("now", "soon"):
            parts.append((GAL_WORD["decide"], ""))
    if item.get("team"):
        parts.append(("팀 이슈", ""))
    return parts


# ── 메모 ──

def _memo_lines(text):
    """글 → 메모 글줄. 빈 줄과 기계 표지 줄(줄 전체가 HTML 주석 — `mdrender.is_marker_line`)은 뺀다. 글머리(`- `·`* `·`+ `)와 제목 표시(`# `)는 떼고, 표·코드 울타리·그림 줄은
    잇닿은 것끼리 「정보에서 보기」 한 줄로 바꾼다(1회차 판단 52)."""
    import mdrender               # 지연 import — 본문 그림이 숨기는 기계 표지 줄(`<!-- … -->`)을 같은 잣대로 뺀다
    out = []
    fence = False

    def block():
        if not out or out[-1] != MEMO_BLOCK:
            out.append(MEMO_BLOCK)

    for raw in (text or "").splitlines():
        s = raw.strip()
        if s.startswith(("```", "~~~")):
            fence = not fence
            block()
            continue
        if fence:
            continue
        if not s or mdrender.is_marker_line(s):
            continue
        if s.startswith("|") or s.startswith("!["):
            block()
            continue
        s = _BULLET_RE.sub("", s).strip()
        if s:
            out.append(s)
    return out


def memo(body, logs):
    """본문과 기록 → 메모 토막 `{"day", "by", "lines"}` 목록(1회차 판단 20).

    본문은 `day=""`·`by="me"` 첫 토막. 대괄호(`[`)로 시작하는 기록은 메모가 아니다. 기록의 쓴 쪽은 `src_kind` 가
    `web`·`sync`·빈 값이면 사람(`me`), 그 밖은 세션(`session`)이다(계획이 정한 것 5). 잇닿은 기록이 같은 날·같은 쓴 쪽이면
    한 토막이고, 쓴 쪽이 바뀌는 자리에서 나눈다. logs 는 오래된 차례."""
    chunks = []
    lines = _memo_lines(body)
    if lines:
        chunks.append({"day": "", "by": "me", "lines": lines})
    for lg in logs:
        text = lg.get("text") or ""
        if text.lstrip().startswith("["):
            continue
        lines = _memo_lines(text)
        if not lines:
            continue
        day = (lg.get("at") or "")[:10]
        by = "me" if (lg.get("src_kind") or "") in _HUMAN_SRC else "session"
        if chunks and chunks[-1]["day"] == day and chunks[-1]["by"] == by and day:
            chunks[-1]["lines"].extend(lines)
        else:
            chunks.append({"day": day, "by": by, "lines": lines})
    return chunks


def memo_view(chunks):
    """편 메모에 보일 것 — 마지막 날의 토막 전부(`last`), 그 앞 글줄 수(`before_n`), 마지막 날이 8줄을 넘은 수(`more_n`),
    전체 글줄 수(`n`), 마지막 한 줄(`tail`, 접힌 행 오른쪽). 본문뿐이면 본문이 마지막 날이다."""
    if not chunks:
        return {"last": [], "before_n": 0, "more_n": 0, "n": 0, "tail": ""}
    day = chunks[-1]["day"]
    i = len(chunks)
    while i > 0 and chunks[i - 1]["day"] == day:
        i -= 1
    last = chunks[i:]
    before = sum(len(c["lines"]) for c in chunks[:i])
    shown = sum(len(c["lines"]) for c in last)
    return {"last": last, "before_n": before, "more_n": max(0, shown - MEMO_LINES), "n": before + shown,
            "tail": chunks[-1]["lines"][-1]}


# ── 옮기기(r2 4절 표) ──

def _ro(word):
    """받침이 없거나 ㄹ 이면 「로」, 그 밖은 「으로」."""
    c = ord(word[-1]) - 0xAC00
    j = c % 28 if 0 <= c < 11172 else 0
    return "로" if j in (0, 8) else "으로"


def _stay_why(item, sec, today):
    """그 일이 `sec`(now·soon)에 남는 까닭 머리 — 「12/12(토) 기한이라 」·「챙길 날이 와서 」·고정이면 ""."""
    n = _days(item.get("due"), today)
    if sec == "soon" or (n is not None and n <= NOW_DAYS):
        return f"{md(_day(item.get('due')))} 기한이라 "
    if item.get("rc"):
        return "챙길 날이 와서 "
    return ""


def _off(here, preview):
    return {"off": True, "here": here, "log": "", "said": preview, "preview": preview}


def move_plan(item, to, today):
    """일을 칸 `to`(now·wait·todo·decide)에 놓으면 무엇이 바뀌나 — r2 4절 표의 정본(계획이 정한 것 11).

    item 키: `gal`·`pin`·`due`·`rc`·`closed`·`team`·`keep_pin`(「할 일로 바꾸기」 — 갈래만 바꾸고 고정은 둔다).
    돌려주는 키: `gal`(새 갈래), `pin`(새 고정 여부), `wait_start`(기다림 시작 줄을 쓰나), `off`(그 칸이 꺼짐 — 바뀌는 것이
    없다), `here`(「여기 있다」), `log`(대괄호 머리 기록 한 줄, 바뀌는 것 없으면 ""), `said`(놓은 뒤 알림 글, 「#n 」 머리 없이),
    `preview`(놓기 전 아래 한 줄 글), `stays`(놓은 뒤 서는 구획 열쇠).
    기한과 챙길 날은 바꾸지 않는다(계획이 정한 것 1) — 챙길 날이 와 있으면 갈래를 바꿔도 「지금 할 것」에 남는다."""
    if to not in TARGETS:
        raise ValueError(f"놓는 칸이 아니다: {to}")
    gal = item.get("gal") or "todo"
    pin = bool(item.get("pin"))
    cur = section_of(item, today)
    base = {"gal": gal, "pin": pin, "wait_start": False, "stays": cur}
    if item.get("closed"):
        return {**base, **_off(False, CLOSED_OFF)}
    if to == "now":
        gal2, pin2 = gal, True
    elif item.get("team"):
        # 팀 이슈는 갈래를 안 바꾼다(태그가 팀 서버로 간다). 고정은 사람마다의 칸이라 제 갈래 칸에 놓으면 고정만 푼다
        gal2, pin2 = gal, pin and to != gal
    else:
        gal2, pin2 = to, pin and bool(item.get("keep_pin"))
    wait_start = gal2 == "wait" and gal != "wait"
    if gal2 == gal and pin2 == pin:
        here = cur == to or (to == "wait" and gal == "wait" and bool(item.get("rc")))
        word = HERE if here else TEAM_OFF if item.get("team") and to != "now" else SAME
        return {**base, **_off(here, word)}

    after = {**item, "gal": gal2, "pin": pin2}
    stays = section_of(after, today)
    tail = ""
    if stays in ("now", "soon") and stays != to:
        tail = f"{_stay_why(after, stays, today)}「{SEC_NAME[stays]}」에 남는다"
    log = []
    if gal2 != gal:
        log.append(f"{GAL_WORD[gal]} → {GAL_WORD[gal2]}")
    if pin2 and not pin:
        log.append("고정")
    if pin and not pin2:
        log.append("고정 풂")
    if wait_start:
        log.append(WAIT_START)
    if to == "now":
        said = "고정했다. 「지금 할 것」에 선다"
        preview = "놓으면 고정한다" + (". 기다린 날은 그대로 센다" if gal == "wait" else "")
    else:
        ch = []
        if gal2 != gal:
            w = GAL_WORD[gal2]
            ch.append(f"갈래를 「{w}」{_ro(w)} 바꾼다")
            said = f"「{w}」{_ro(w)} 옮겼다"
        else:
            said = "고정을 풀었다"
        if pin and not pin2:
            ch.append("고정을 푼다")
        if wait_start:
            ch.append("오늘부터 기다린 날을 센다")
        preview = "놓으면 " + ", ".join(ch)
        if tail:
            said += ". " + tail
            preview += ". " + tail
    return {"gal": gal2, "pin": pin2, "wait_start": wait_start, "off": False, "here": False,
            "log": f"{_MOVE_HEAD} " + " · ".join(log), "said": said, "preview": preview, "stays": stays}


def move_table(item, today):
    """놓는 칸 넷의 꺼짐·「여기 있다」·놓기 전 글 — 행의 `data-mv` 재료. 규칙은 `move_plan` 하나다."""
    out = {}
    for to in TARGETS:
        p = move_plan(item, to, today)
        out[to] = {"off": p["off"], "here": p["here"], "preview": p["preview"]}
    return out
