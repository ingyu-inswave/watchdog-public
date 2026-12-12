"""한 줄 풀기(이슈 #20152 판 2) — 「내가 할 일」 한 줄 담기 칸에 친 글을 기한·프로젝트·태그·제목으로 가른다.

시안 1회차 5절 「한 줄을 읽는 법」 표의 정본이다. 순수하다 — DB·시계를 읽지 않는다(오늘은 인자 `today: datetime.date`).
`web/mineline.js` 앞 절과 한 줄씩 같다 — 하나를 고치면 다른 하나와 사례 표(`tests/mineline_cases.py`)를 함께 고친다
(대조 시험 `tests/test_mineline_pure_js.py`).

- 낱말 첫 글자가 `#`·`~` 일 때만 본다. 기한과 프로젝트는 하나씩, 둘째는 글이다. `~` 없는 날짜는 안 읽는다.
- `#숫자` 는 이슈 번호라 글. `@이름` 은 글과 「세션은 담은 뒤 이슈에서 띄운다」. `~금 18:00` 의 시각은 제목 끝 「· 18:00까지」.
- `~매주` 는 판 3 이 풀었다 — 바로 뒤 글자(`~매주목`·`~매주월,목`)나, 붙은 글자가 없으면 다음 낱말 하나(`~매주 월,목`)가 요일이다.
  `rec` 은 그 요일(월~일 차례, 하나씩), 기한은 `mineweek.first_on(요일, 오늘)`. 요일이 없으면(`~매주 보고`) 글이다.
- `lit` 는 사람이 「글로 두기」 한 조각(첫 낱말) — 그 낱말은 읽지 않고 글에 둔다.
"""
import re
from datetime import date, timedelta

from mineweek import canon, first_on

WD = "일월화수목금토"            # JS getUTCDay 차례(0 = 일)
# 숫자 꼴은 re.ASCII — JS 정규식의 \d 는 ASCII 숫자만이라 전각 숫자(`~１２/２５`)는 두 벌 모두 글로 남는다(대조 시험이 잰다)
NAME_MAX = 40
TEXT_MAX = 200
_TIME = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$", re.ASCII)
_WEEKDAY = re.compile(r"^([일월화수목금토])(요일)?$")
_MD = re.compile(r"^(\d{1,2})/(\d{1,2})$", re.ASCII)
_NUM = re.compile(r"^[0-9]+$", re.ASCII)
_TAG = re.compile(r"^[^\s,:]{1,40}$")
_WEEK = re.compile(r"^매주([월화수목금토일,]*)$")
_WEEK_NEXT = re.compile(r"^[월화수목금토일,]+$")
NOT_DATE = "「{x}」은 날짜가 아니라서 글에 두었다"
ISSUE_NO = "「{x}」은 이슈 번호로 보고 글에 두었다"
NOT_TAG = "「{x}」은 프로젝트·태그로 읽지 않고 글에 두었다"
AT_NOTE = "「{x}」은 글에 두었다. 세션은 담은 뒤 이슈에서 띄운다"
LAST_YEAR = "올해 {m}/{d} 은 지났다. 내년으로 읽었다"


def bare(s):
    return re.sub(r"\s+", "", s or "")


def _dow(d):
    return (d.weekday() + 1) % 7


def _like(names, b):
    for p in names:
        q = bare(p)
        k = sum(1 for j in range(min(len(q), len(b))) if q[j] == b[j])
        if k >= 2 and abs(len(q) - len(b)) <= 1 and k >= len(b) - 1:
            return p
    return ""


def _due(b, today, notes):
    if b == "오늘":
        return today
    if b == "내일":
        return today + timedelta(days=1)
    if b == "모레":
        return today + timedelta(days=2)
    m = _WEEKDAY.match(b)
    if m:
        n = today
        while _dow(n) != WD.index(m.group(1)):
            n += timedelta(days=1)
        return n
    m = _MD.match(b)
    if m:
        mo, dd = int(m.group(1)), int(m.group(2))
        try:
            d = date(today.year, mo, dd)
        except ValueError:
            return None
        if d < today:
            try:
                d = date(today.year + 1, mo, dd)
            except ValueError:
                return None
            notes.append(LAST_YEAR.format(m=mo, d=dd))
        return d
    return None


def parse(text, names, today, lit=()):
    r = {"title": "", "due": "", "time": "", "proj": "", "tag": "", "is_new": False, "like": "", "pick": [],
         "rec": "", "raw": {}, "notes": []}
    title, words, lit = [], (text or "").split(), list(lit or ())
    i = 0
    while i < len(words):
        x, b = words[i], words[i][1:]
        i += 1
        if x in lit:
            title.append(x)
            continue
        if x[0] == "#" and b:
            if _NUM.match(b):
                title.append(x)
                r["notes"].append(ISSUE_NO.format(x=x))
                continue
            if "proj" in r["raw"]:
                title.append(x)
                continue
            tg = ""
            e = next((p for p in names if bare(p) == b), "")
            if not e and b.find("/") > 0:
                tg, b = b[b.find("/") + 1:], b[:b.find("/")]
                e = next((p for p in names if bare(p) == b), "")
            if (tg and not _TAG.match(tg)) or (not e and len(b) > NAME_MAX):
                title.append(x)
                r["notes"].append(NOT_TAG.format(x=x))
                continue
            c = [p for p in names if bare(p).startswith(b)]
            r["raw"]["proj"], r["tag"] = x, tg
            if not e and len(c) > 1:
                r["pick"] = c
                continue
            r["proj"] = e or (c[0] if c else b)
            r["is_new"] = not e and not c
            if r["is_new"]:
                r["like"] = _like(names, b)
            continue
        if x[0] == "~" and b and not r["due"]:
            raw, d, m = x, None, _WEEK.match(b)
            if m:                                   # `~매주` — 붙은 글자, 없으면 다음 낱말 하나가 요일
                q = m.group(1)
                if not q and i < len(words) and _WEEK_NEXT.match(words[i]) and canon(words[i]):
                    q = words[i]
                    raw += " " + words[i]
                    i += 1
                if canon(q):
                    d, r["rec"] = first_on(q, today), canon(q)
            if d is None:
                d = _due(b, today, r["notes"])
            if d is None:
                title.append(x)
                r["notes"].append(NOT_DATE.format(x=x))
                continue
            r["due"] = d.isoformat()
            if i < len(words) and _TIME.match(words[i]):
                r["time"] = words[i]
                raw += " " + words[i]
                i += 1
            r["raw"]["due"] = raw
            continue
        if x[0] == "@" and b:
            r["notes"].append(AT_NOTE.format(x=x))
        title.append(x)
    if r["time"] and title:
        title.append(f"· {r['time']}까지")
    r["title"] = " ".join(title)
    return r
