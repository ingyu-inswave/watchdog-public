"""「지난번 이야기」 한 장의 자료(이슈 #20789, `specs/2026-12-29-premeet-20789-design.md` 3.2~3.5) — 일정 하나의 고객을 정하고
그 고객의 지난 회의, 하기로 한 것, 열린 이슈, 최근 메일을 모은다. 화면은 `premeet_page`, 알림은 `cal_soon` 이다.

받아 두는 것은 메일뿐이다. 메일은 4초쯤 걸려 알림 앞에 받아 두고, 나머지는 열 때마다 새로 읽어 이슈를 닫고 다시 열면 바뀌어
있다. 고객도 행에 적힌 것을 믿지 않고 읽을 때마다 이름표로 다시 정한다 — 사람이 고치거나 고객을 지운 뒤에도 맞게.
표의 고객, 까닭, 상태는 마지막으로 만든 때의 것이다.

회의록은 `meeting_sheet` 제공자로 읽고, 그 플러그인이 꺼져 있으면 회의록이 없는 것이다. 5분 일과 머지 워커가 이 모듈을
싣기 때문에 `assist`·`draftbox`·`cache` 는 함수 안에서 부른다. 일정, 회의록, 메일의 제목은 로그에 남기지 않는다."""
import collections
import datetime
import email.utils
import json
import re
import subprocess
import sys
import urllib.parse

import cal_source
import customer
import customer_log
import defaults
import plugin_registry
import tracker

SCHEMA = """
-- 「지난번 이야기」의 기록(이슈 #20789, `premeet.py`) — 본 일정마다 한 줄이고 90일 지난 줄은 지운다. `mail` 은 받아 둔 메일 줄(JSON),
-- `mail_for` 는 그것이 어느 고객 것인가다. `seen` 은 일정의 값을 마지막으로 확인한 때이고, `fail` 은 `state` 가 `fail` 인 까닭(`past`
-- 는 회의록이나 이슈를 못 읽었다, `mail` 은 메일을 못 받았고 다른 자료도 없다)이다. 고객 이름과 메일 제목이 들어 팀 서버로 보내지 않는다.
CREATE TABLE IF NOT EXISTS premeet (
  event_id    TEXT PRIMARY KEY,
  start       TEXT NOT NULL DEFAULT '',
  until       TEXT NOT NULL DEFAULT '',
  allday      INTEGER NOT NULL DEFAULT 0,
  title       TEXT NOT NULL DEFAULT '',
  place       TEXT NOT NULL DEFAULT '',
  customer_id INTEGER NOT NULL DEFAULT 0,
  word        TEXT NOT NULL DEFAULT '',
  state       TEXT NOT NULL DEFAULT '',
  others      TEXT NOT NULL DEFAULT '',
  mail        TEXT NOT NULL DEFAULT '',
  mail_for    INTEGER NOT NULL DEFAULT 0,
  mail_at     TEXT NOT NULL DEFAULT '',
  mail_err    TEXT NOT NULL DEFAULT '',
  fail        TEXT NOT NULL DEFAULT '',
  made        TEXT NOT NULL DEFAULT '',
  seen        TEXT NOT NULL DEFAULT '',
  told        TEXT NOT NULL DEFAULT ''
);
"""

# 5분 일은 플러그인 설정을 싣지 않아 정의를 읽는 모듈이 들고 `defaults.resolve_spec` 으로 읽는다(선례 `cal_source`).
ON = defaults.Spec(
    "premeet.on", "premeet", "고객 일정에 지난번 이야기 붙이기",
    "일정 제목에서 고객을 알아보면 지난 회의, 하기로 한 것, 열린 이슈, 최근 메일을 한 장으로 모아 알림에 붙인다. "
    "끄면 지금처럼 곧 시작 알림만 가고, 고친 고객과 이름은 남는다",
    "bool", (), "1", lambda raw: raw == "1")
LEAD_MIN = defaults.Spec(
    "premeet.lead_min", "premeet", "몇 분 전에 알릴지",
    "고객 일정의 알림이다. 5분마다 보므로 실제로는 이보다 5분까지 늦다. 달력의 「일정 알림」이 더 크면 그 값을 따른다",
    "int", tuple((n, f"{n}분") for n in (15, 30, 45, 60)), 30, range(10, 121))
ALLDAY_AT = defaults.Spec(
    "premeet.allday_at", "premeet", "종일 일정을 알릴 때",
    "종일로 잡은 고객 일정은 그날 이 시각에 알린다. 12시 전의 「HH:MM」이고, 비우면 종일 일정은 알리지 않는다",
    "text", (), "08:30", re.compile(r"^((0[0-9]|1[01]):[0-5][0-9])?$"))
MAIL_DAYS = defaults.Spec(
    "premeet.mail_days", "premeet", "메일을 며칠 치 볼지", "제목에 고객 이름이 든 메일을 찾는 기간이다",
    "int", tuple((n, f"{n}일") for n in (7, 14, 30, 60, 90)), 30, range(7, 91))

KEEP_DAYS = 90
MAIL_FRESH_MIN = 30         # 이 안에 받은 메일이면 다시 받지 않는다 — 5분 일이 같은 일정을 여러 번 묻는다
MAIL_LIMIT = 60
MAIL_BROKE = "메일을 받다가 문제가 생겼다"
EARLY_MIN = 15              # 녹음은 회의보다 몇 분 먼저 켜기도 한다 — 이 안의 것은 지난 회의가 아니라 이 회의의 것이다

_UNDECIDED = {"none": "none", "two": "two", "not": "not_customer"}      # 판정의 까닭 → 고객이 안 정해진 행의 상태
_WHEN = re.compile(r"^(\d{4}-\d\d-\d\d)(?: (\d\d:\d\d) ~ (\d\d:\d\d)| \(종일\))$")
_REPLY = re.compile(r"^\s*(?:(?:re|fwd?|회신|전달)\s*[:：]\s*)+", re.I)
_AUTO = re.compile(r"(?<![a-z])(?:(?:no|do[-_.]?not)[-_.]?reply|notifications?|mailer-daemon)(?![a-z])")      # 주소의 앞부분에 댄다
_INVITES = ("초대:", "업데이트된 초대:", "취소된 일정:", "invitation:", "updated invitation:", "canceled event:",
            "수락됨:", "거절됨:", "미정:", "accepted:", "declined:", "tentative:")


# ── 일정 ───────────────────────────────────────────────────────────────

def url_of(event_id):
    return "/assist/meet/" + urllib.parse.quote(event_id, safe="")


def parse_when(when):
    """`gcal.py list` 의 때 → `(시작, 끝, 종일인가)`. 모르는 꼴이면 `ValueError`. 그 출력은 끝의 날짜를 안 적어서, 끝이 시작보다
    이르면 다음 날로 읽고 종일은 하루로 본다."""
    m = _WHEN.match(when or "")
    if not m:
        raise ValueError("일정의 때를 못 읽었다")
    day, start, until = m.groups()
    begin = datetime.datetime.fromisoformat(f"{day}T{start or '00:00'}:00")
    end = datetime.datetime.fromisoformat(f"{day}T{until or '00:00'}:00")
    if not start or end < begin:
        end += datetime.timedelta(days=1)
    return begin.isoformat(), end.isoformat(), not start


def _get(conn, spec):
    return defaults.resolve_spec(conn, spec).value


def is_on(conn):
    return _get(conn, ON)


def timing(conn):
    """`(몇 분 전, 종일 일정의 때)` — 실제로 알리는 때다. `cal_soon` 은 두 분 설정 가운데 큰 쪽을 쓴다."""
    return max(_get(conn, LEAD_MIN), _get(conn, cal_source.CAL_LEAD)), _get(conn, ALLDAY_AT)


def _shift(at, **by):
    return (datetime.datetime.fromisoformat(at) + datetime.timedelta(**by)).isoformat()


def _row(conn, event_id):
    return conn.execute("SELECT * FROM premeet WHERE event_id=?", (event_id,)).fetchone()


def _said(book, row):
    return book.of("event", customer.event_key(row["event_id"]), row["title"])


def judged(conn, row):
    """행의 고객과 까닭 `(고객 id, why)` — 지금의 이름표로."""
    said = _said(customer.book(conn), row)
    return said.customer_id, said.why


def _values(ev):
    return (ev["title"], ev.get("place") or "", *parse_when(ev["when"]))


def _see(conn, ev, at):
    """일정을 적는다. `at` 은 그 값을 확인한 때이고, 행의 것이 더 새것이면 그대로 둔다. 시작이 바뀌면 알린 때를 비워 새 때에 다시
    알리게 한다. 못 읽는 때면 `ValueError`."""
    values = _values(ev)
    with conn:
        conn.execute(
            "INSERT INTO premeet(event_id, title, place, start, until, allday, made, seen) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(event_id) DO UPDATE SET title=excluded.title, place=excluded.place, start=excluded.start, "
            "until=excluded.until, allday=excluded.allday, seen=excluded.seen, "
            "told=CASE WHEN start=excluded.start THEN told ELSE '' END WHERE excluded.seen>=seen",
            (ev["id"], *values, at, at))


# ── 만들기 ─────────────────────────────────────────────────────────────

def make(conn, ev, now=None):
    """알림 앞에 부른다 — 고객을 정하고 메일을 받아 두고, 장이 될 만한지(`state`)와 이미 알렸는지를 돌려준다."""
    now = now or tracker._now()
    with conn:
        conn.execute("DELETE FROM premeet WHERE start<?", (_shift(now, days=-KEEP_DAYS),))
    _see(conn, ev, now)
    if is_on(conn):
        _settle(conn, ev["id"], now, MAIL_FRESH_MIN)
    else:
        _settle(conn, ev["id"], now, None, "off")
    row = _row(conn, ev["id"])
    return {"state": row["state"], "url": url_of(ev["id"]), "told": bool(row["told"])}


def told(conn, event_id, start):
    """알린 때를 적는다. 그새 옮겨진 일정이면 적지 않는다 — 새 때의 알림이 남아 있다."""
    with conn:
        return conn.execute("UPDATE premeet SET told=? WHERE event_id=? AND start=?",
                            (tracker._now(), event_id, start)).rowcount > 0


def ensure(conn, event_id):
    """행. 비서의 일정 캐시가 행보다 새것이고 값이 다르면(옮겼다, 이름을 바꿨다) 그 값으로 고친다 — 5분 일은 창에 든 일정만 다시 본다.
    행이 없으면 캐시의 것으로 넣고, 캐시에도 없으면 None 이다. 메일은 받지 않는다."""
    row, (ev, at) = _row(conn, event_id), _cached(event_id)
    if ev is None or row and at <= row["seen"]:
        return row
    try:
        if row and _values(ev) == tuple(row[k] for k in ("title", "place", "start", "until", "allday")):
            return row
        _see(conn, ev, at)
    except ValueError:
        return row
    _settle(conn, event_id, tracker._now(), None, "" if is_on(conn) else "off")
    return _row(conn, event_id)


def _cached(event_id):
    """비서의 일정 캐시에 든 이 일정과 그 값을 확인한 때, 없으면 `(None, "")`. 캐시의 때는 다 받은 때라 받기 시작했을 수 있는 가장 이른
    때로 당긴다 — 그 사이에 `make` 가 적은 새 값을 옛 값이 덮지 않게."""
    rows, at = cached()
    ev = next((r for r in rows if r.get("id") == event_id), None)
    return (ev, at) if ev else (None, "")


def cached():
    """비서의 일정 캐시 `(일정들, 그 값을 확인한 때)` — 캐시가 없으면 `((), "")`. 바깥 망에 가지 않는다."""
    import assist
    import cache
    got = cache.load(assist.CAL3_FRAG, ttl=float("inf"))
    return (got[0], _shift(tracker._now(), seconds=-got[1] - assist.TIMEOUT)) if got else ((), "")


def _settle(conn, event_id, now, fresh_min, state=""):
    """행의 고객을 정하고 메일을 받아 상태를 적는다. `fresh_min` 은 받아 둔 메일을 그대로 쓰는 분이고 None 이면 받지 않는다.
    `state` 를 주면 그 상태로 적는다. 메일을 받는 몇 초 사이에 사람이 고객을 고치거나 일정이 옮겨지면 버리고 다시 한다."""
    while True:
        row = _row(conn, event_id)
        if row is None:
            return
        book = customer.book(conn)
        said = _said(book, row)
        cid = said.customer_id
        held = mail = _held(row, cid)
        if cid and fresh_min is not None:
            mail = _mail(conn, book, held, cid, now, fresh_min)
        judge = cid and not state and (mail or fresh_min is not None)       # 받지도 않고 받아 둔 것도 없으면 「자료가 없다」고 못 한다
        past = _past(conn, book, cid, row) if judge else None
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            seen = _row(conn, event_id)
            if seen is None or seen["start"] != row["start"] or _said(customer.book(conn), seen) != said:
                continue
            if mail and (mail is held or mail["err"]) and _held(seen, cid) != held:
                mail = _held(seen, cid) or mail         # 그새 다른 쪽이 받아 적었다. 못 받은 것이나 묵은 것으로 덮지 않는다
            got, fail = _verdict(past, mail) if judge else (state or _UNDECIDED.get(said.why, "made"), "")
            conn.execute("UPDATE premeet SET customer_id=?, word=?, state=?, fail=?, others=? WHERE event_id=?",
                         (cid, said.matched, got, fail, ",".join(map(str, said.others)), event_id))
            if mail:
                conn.execute("UPDATE premeet SET mail=?, mail_for=?, mail_at=?, mail_err=? WHERE event_id=?",
                             (json.dumps(mail["rows"], ensure_ascii=False), cid, mail["at"], mail["err"], event_id))
            return


def _past(conn, book, cid, row):
    """지난 회의록이나 열린 이슈가 있나. 못 읽으면 던지지 않고 None — 왜 안 붙었는지 기록에 남긴다."""
    try:
        mine = _meetings(book, cid)
        return bool(_before(mine, row) or _open_issues(conn, book, cid, mine))
    except Exception as e:  # noqa: BLE001
        print(f"[premeet] 지난 자료를 못 읽었다: {type(e).__name__}", file=sys.stderr)
        return None


def _verdict(past, mail):
    """`(상태, 진 까닭)` — 장이 될 자료가 하나라도 있나."""
    if past is None:
        return "fail", "past"
    if past or mail and mail["rows"]:
        return "made", ""
    return ("fail", "mail") if mail and mail["err"] else ("empty", "")


# ── 읽기 ───────────────────────────────────────────────────────────────

def view(conn, event_id, now=None):
    """한 장이 그리는 값 전부. 모르는 일정이면 None. 고객이 안 정해졌으면 일정과 까닭만 차고 아무것도 읽지 않는다.

    `open`·`unknown`·`done` 의 줄은 `customer_log.story_todos` 의 것, `issues` 의 줄은 `customer_log.open_issues` 의 것이다."""
    row = ensure(conn, event_id)
    if row is None:
        return None
    book = customer.book(conn)
    said = _said(book, row)
    cid = said.customer_id
    out = {"ev": event(row, now or tracker._now()),
           "customer": {"id": cid, "name": book.name(cid)} if cid else None,
           "why": said.why, "word": said.matched, "names": [book.name(c) for c in said.others],
           "meetings": [], "last": None, "pending": None, "open": [], "unknown": [], "done": [],
           "issues": [], "issues_above": False, "mail": _mail_view(conn, row, cid), "after": None,
           "off": not is_on(conn)}
    if cid:
        out.update(_story(conn, book, cid, row, out["ev"]["past"]))
    return out


def _repeats(event_id):
    return customer.event_key(event_id) != event_id


def event(row, now):
    """행의 일정 — 다른 자료를 못 읽은 화면도 이것은 그린다."""
    return {"id": row["event_id"], "title": row["title"], "start": row["start"], "until": row["until"],
            "allday": bool(row["allday"]), "place": row["place"], "past": now >= row["until"],
            "repeats": _repeats(row["event_id"])}


def _story(conn, book, cid, row, past):
    mine = _meetings(book, cid)
    before = _before(mine, row)
    this = _held_at(mine, row) if past else None
    sheets = _sheets([m["id"] for m in before if m["ready"]] + ([this["id"]] if this else []), conn)
    after = sheets.pop() if this and sheets and sheets[-1]["id"] == this["id"] else None
    todos, above = customer_log.story_todos(conn, sheets)
    issues = _open_issues(conn, book, cid, mine)
    return {"meetings": [{k: s[k] for k in ("id", "at", "title", "who")} for s in sheets],
            "last": sheets[0] if sheets else None,
            "pending": {"at": before[0]["at"]} if before and not before[0]["ready"] else None,
            **todos,
            "issues": [i for i in issues if i["id"] not in above], "issues_above": any(i["id"] in above for i in issues),
            "after": {k: after[k] for k in ("id", "title", "left")} if after else None}


def _meetings(book, cid):
    """이 고객의 회의록, 새것부터."""
    box = plugin_registry.PROVIDERS.get("meeting_sheet")
    return [m for m in box.titles() if book.of("meeting", m["id"], m["text"]).customer_id == cid] if box else []


def _sheets(ids, conn):
    """장 하나에 한 번만 부른다 — 제공자가 부를 때마다 이슈 표와 도는 세션을 읽는다."""
    return plugin_registry.PROVIDERS["meeting_sheet"].sheets(ids, conn) if ids else []


def _open_issues(conn, book, cid, mine):
    """이 고객의 열린 이슈. 회의록은 이 고객의 것만 넘긴다 — 나온 회의록으로 이 고객이 되는 이슈는 그것만으로 다 알아본다."""
    return customer_log.open_issues(conn, customer.issue_book(conn, book, mine), cid)


def _edge(row):
    """지난 회의와 이 일정의 회의를 가르는 때. 회의록의 때처럼 분까지다. 종일은 그날 0시다."""
    return (row["start"] if row["allday"] else _shift(row["start"], minutes=-EARLY_MIN))[:16]


def _before(mine, row):
    return [m for m in mine if "" < m["at"] < _edge(row)]


def _held_at(mine, row):
    """이 일정의 회의록 — `_edge` 부터 시작 뒤 하루까지의 첫째. 아직 정리 중이면 None(둘째 것을 이 회의의 것으로 내밀지 않는다)."""
    edge, end = _edge(row), _shift(row["start"], days=1)[:16]
    first = next((m for m in reversed(mine) if edge <= m["at"] < end), None)
    return first if first and first["ready"] else None


# ── 고치기 ─────────────────────────────────────────────────────────────

def choices(conn):
    """고객을 고르는 판의 줄 `[{"id","name","aliases","last"}]` — 최근에 만난 차례이고, 회의록이 없는 고객(`last` 가 빈 글)은 이름
    차례로 뒤에 선다."""
    book, box, last = customer.book(conn), plugin_registry.PROVIDERS.get("meeting_sheet"), {}
    for m in box.titles() if box else ():
        last.setdefault(book.of("meeting", m["id"], m["text"]).customer_id, m["at"])
    return sorted(({**c, "last": last.get(c["id"], "")} for c in book.all()), key=lambda c: c["last"], reverse=True)


def fix(conn, event_id, kind, key, to):
    """사람이 고친 연결을 적는다. `to` 는 고객 번호, `0`(고객 일정이 아니다, 이 고객 회의록이 아니다), 빈 글(되돌리기)이다. 못 적으면
    사람이 읽을 까닭으로 `ValueError`. 회의록을 뺄 때는 어느 고객에게서 뺐는지도 적는데, 그 고객은 화면 말을 믿지 않고 다시 정한다."""
    if kind not in ("event", "meeting") or not key:
        raise ValueError("무엇을 고칠지 모른다")
    key = customer.event_key(key) if kind == "event" else key
    if not to:
        customer.unfix(conn, kind, key)
        return
    book, cid = customer.book(conn), int(to) if to.isdecimal() else -1
    if cid and not book.name(cid):
        raise ValueError("없는 고객이다. 화면을 다시 읽고 고른다")
    title, was = "", 0
    if kind == "meeting":
        box = plugin_registry.PROVIDERS.get("meeting_sheet")
        note = next((m for m in box.titles() if m["id"] == key), None) if box else None
        if note is None:
            raise ValueError("없는 회의록이다. 화면을 다시 읽는다")
        title = note["title"]
        if not cid:
            row = _row(conn, event_id)
            was = _said(book, row).customer_id if row else 0
            if not was or book.of("meeting", key, note["text"]).customer_id != was:
                raise ValueError("그새 고객이 바뀌었다. 화면을 다시 읽는다")
    customer.fix(conn, kind, key, cid, title, was)


def gone(conn, event_id, mid):
    """이 일정의 고객에게서 뺀 회의록 `{"at","title"}`, 아니면 None — 「뺐다」 줄은 되돌릴 것이 남아 있는 동안만 선다."""
    row, box = _row(conn, event_id), plugin_registry.PROVIDERS.get("meeting_sheet")
    cid = _said(customer.book(conn), row).customer_id if row else 0
    if not (box and cid and any(d["kind"] == "meeting" and d["key"] == mid for d in customer.dropped(conn).get(cid, ()))):
        return None
    return next(({"at": m["at"], "title": m["title"]} for m in box.titles() if m["id"] == mid), None)


# ── 메일 ───────────────────────────────────────────────────────────────

def fetch_mail(conn, event_id):
    """메일을 다시 받아 적고 `view` 의 `mail` 을 돌려준다. 꺼 둔 때에 본 일정이라는 기록(`off`)은 그대로 둔다."""
    row = ensure(conn, event_id)
    if row:
        _settle(conn, event_id, tracker._now(), 0, "off" if row["state"] == "off" else "")
        row = _row(conn, event_id)
    return _mail_view(conn, row, _said(customer.book(conn), row).customer_id if row else 0)


def _mail_view(conn, row, cid):
    """`state` 는 `ok`·`fail`(먼저 받아 둔 줄이 있으면 함께)·`off`(메일을 안 켰다)·`none`(이 고객 것을 아직 안 받았다)."""
    import draftbox
    out = {"state": "off", "at": "", "err": "", "rows": [], "days": _get(conn, MAIL_DAYS)}
    if not draftbox.available():
        return out
    held = _held(row, cid)
    return {**out, "state": "fail" if held["err"] else "ok", **held} if held else {**out, "state": "none"}


def _held(row, cid):
    """받아 둔 메일 — 이 고객 것이 아니면 None."""
    if not cid or row["mail_for"] != cid:
        return None
    return {"rows": json.loads(row["mail"] or "[]"), "at": row["mail_at"], "err": row["mail_err"]}


def _mail(conn, book, held, cid, now, fresh_min):
    """이 고객의 메일 — 받아 둔 것이 새것이면 그것, 아니면 받는다. 못 받으면 까닭을 적고 전에 받은 줄은 남긴다. 메일을 안 켰으면 None."""
    import draftbox
    if not draftbox.available():
        return None
    if held and not held["err"] and held["at"] > _shift(now, minutes=-fresh_min):
        return held
    who = next(c for c in book.all() if c["id"] == cid)
    try:
        raw = _gmail(_query((who["name"], *who["aliases"]), _get(conn, MAIL_DAYS)))
        mine = lambda title: book.judge(title).customer_id == cid      # Gmail 의 검색은 느슨해 제목을 이름표로 다시 가린다
        return {"rows": _threads(raw, draftbox.address(), mine), "at": now, "err": ""}
    except Exception as e:  # noqa: BLE001 — 메일만 바깥 망에 기댄다. 못 받아도 나머지로 장이 선다
        return {"rows": held["rows"] if held else [], "at": held["at"] if held else "", "err": _tool_said(e) or MAIL_BROKE}


def _query(names, days):
    words = " OR ".join('"' + n.replace('"', " ") + '"' for n in names)
    return f"subject:({words}) newer_than:{days}d -in:drafts"


def _tool_said(e):
    """메일 도구가 사람에게 한 말 — 아니면 빈 글. 다른 예외의 글은 경로나 검색어를 담고, 도구가 죽으면 그 말은 영문 traceback 줄이다."""
    return str(e) if type(e) is RuntimeError and re.search("[가-힣]", str(e)) else ""


def _gmail(query, limit=MAIL_LIMIT):
    """전체보관함의 제목 검색. 목록만 읽어 안 읽은 메일이 읽음으로 바뀌지 않는다."""
    import assist
    try:
        return assist._run(["python3", "gmail.py", "list", "--folder", "all", "--with-meta",
                            "--limit", str(limit), "--query", query])
    except subprocess.TimeoutExpired:       # 이 예외의 글에는 검색한 고객 이름이 든다
        raise RuntimeError(f"Gmail 이 {assist.TIMEOUT}초 안에 답하지 않았다") from None


def mail_title(subject):
    """메일 제목에서 회신 머리를 뗀 것. 달력 초대장과 회의록 메일은 고객 기록의 다른 자리에 이미 있는 이야기라 None — 늘 뺀다."""
    title = _REPLY.sub("", subject)
    return None if title.startswith("[회의록]") or title.lower().startswith(_INVITES) else title


def _threads(raw, me, keep=None):
    """검색 결과 → 대화마다 한 줄(가장 새것의 값과 통 수), 새것부터. 줄의 칸은 `PROVIDER_SLOTS` 의 `customer_mail` 주석에 있다. `keep(제목)` 이
    거짓인 메일과 `mail_title` 이 빼는 메일은 안 싣는다."""
    import assist
    own = me.lower().rpartition("@")[2]
    threads = {}
    for r in assist.parse_mail(raw):
        title = mail_title(r["subject"])
        if title is None or keep and not keep(title):
            continue
        name, addr = email.utils.parseaddr(r["frm"])
        local, _at, domain = addr.lower().rpartition("@")
        key = r["thread"] or r["msgid"] or r["uid"]
        threads.setdefault(key, []).append(
            {"key": key, "title": title, "who": name or addr, "addr": addr, "mine": addr.lower() == me.lower(),
             "auto": bool(_AUTO.search(local)), "own": bool(own) and domain == own, "at": _local(r["internal"]),
             "url": assist.gmail_link(r["msgid"]) if r["msgid"] else ""})
    rows = [{**max(got, key=lambda m: m["at"]), "n": len(got)} for got in threads.values()]
    return sorted(rows, key=lambda m: m["at"], reverse=True)


def _local(iso):
    """받은 때(UTC) → 이 머신의 때. 못 읽으면 빈 글."""
    try:
        return datetime.datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return ""


# ── 비서의 일정 줄과 기록 ───────────────────────────────────────────────

def names(conn):
    """이름표 화면의 줄 `[{"id","name","aliases","n","dropped"}]`, 이름 차례. `n` 은 이 고객의 회의록 수(회의록을 볼 수 없는 관제소면
    None, 못 읽은 때도 그렇다)이고 `dropped` 는 뺀 회의록 `{"key","title","at"}` 다(때를 모르면 `at` 이 빈 글)."""
    book, gone, box = customer.book(conn), customer.dropped(conn), plugin_registry.PROVIDERS.get("meeting_sheet")
    try:
        notes = box.titles() if box else None
    except Exception as e:  # noqa: BLE001 — 회의록을 못 읽어도 이름은 고칠 수 있어야 한다
        print(f"[premeet] 회의록 목록을 못 읽었다: {type(e).__name__}", file=sys.stderr)
        notes = None
    n = collections.Counter(book.of("meeting", m["id"], m["text"]).customer_id for m in notes or ())
    at = {m["id"]: m["at"] for m in notes or ()}
    inside = {p for m in notes or () for p in m["parts"]}       # 합친 회의록이 뺀 표시를 이어받아 저만 서면 된다
    meetings = {cid: [{"key": d["key"], "title": d["title"], "at": at.get(d["key"], "")} for d in rows if d["kind"] == "meeting" and d["key"] not in inside]
                for cid, rows in gone.items()}
    return [{**c, "n": None if notes is None else n[c["id"]], "dropped": meetings.get(c["id"], [])} for c in book.all()]


def links(conn, rows):
    """비서의 일정 줄마다 `{일정 id: {"url","customer"(이름),"why","names","state"}}`. 열 장이 없으면(고객이 안 정해졌다, 꺼 두었다, 지난
    자료가 없다) `url` 이 빈 글이다. `state` 는 지난 자료가 없으면 `empty`, 아니면 빈 글이다."""
    on, book = is_on(conn), customer.book(conn)
    ids = [r["id"] for r in rows if r["id"]]
    empty = {(r["event_id"], r["customer_id"]) for r in conn.execute(
        f"SELECT event_id, customer_id FROM premeet WHERE state='empty' AND event_id IN ({','.join('?' * len(ids))})", ids)}
    out = {}
    for r in rows:
        if r["id"]:
            said = book.of("event", customer.event_key(r["id"]), r["title"])
            bare = (r["id"], said.customer_id) in empty
            out[r["id"]] = {"url": url_of(r["id"]) if on and said.customer_id and not bare else "", "customer": book.name(said.customer_id),
                            "why": said.why, "names": [book.name(c) for c in said.others], "state": "empty" if bare else ""}
    return out


def history(conn):
    """본 일정, 새것부터. 고객과 까닭은 지금의 이름표로 다시 정한다 — 「안 붙임」 줄에서 고객을 고르면 그 줄이 바로 붙임이 된다.
    `state` 가 `fail` 이면 `fail` 이 까닭이다: `past` 는 회의록이나 이슈를 못 읽었다, `mail` 은 메일을 못 받았고 다른 자료도 없다."""
    book, out = customer.book(conn), []
    for r in conn.execute("SELECT * FROM premeet ORDER BY start DESC, event_id"):
        said = _said(book, r)
        cid = said.customer_id
        state = r["state"]
        if state != "off" and (not cid or cid != r["customer_id"]):
            state = _UNDECIDED.get(said.why, "made")
        out.append({"id": r["event_id"], "start": r["start"], "allday": bool(r["allday"]), "title": r["title"], "state": state,
                    "customer": book.name(cid), "word": said.matched, "why": said.why,
                    "names": [book.name(c) for c in said.others], "repeats": _repeats(r["event_id"]),
                    "mail_err": r["mail_err"] if cid and r["mail_for"] == cid else "",
                    "fail": r["fail"] if state == "fail" else ""})
    return out
