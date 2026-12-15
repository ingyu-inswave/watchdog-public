"""usageshare — 내 사용량 합계를 팀 서버로 보내고 팀 합계를 받아 온다(이슈 #20436 판 4, 설계서 6절).

- **보내기는 배치 한 줄(`usage-share`)만 한다** — 설정 `usage.team_share` 가 「합계를 보냄」일 때만 오늘을 넣은 31일을
  날짜마다 한 요청으로 올린다(서버가 그 날짜를 통째 바꾼다). 꺼져 있으면 아무것도 안 하고 그렇게 적는다. 31일이라 30일 탭의
  이번 기간을 다 덮는다. 서버에 닿지 않거나 토큰·판이 맞지 않으면 남은 날짜를 보내지 않고 멈춘다 — 다음 보내기가 31일을 다시 보낸다.
- **올리는 칸은 `ROW_KEYS` 열둘뿐이다** — 제목·대화 글·발사문·파일 경로·sid·개인 이슈 번호·시각·계정 이름과 메일은 행에
  만들지도 않는다. 저장소는 팀 레포 키만, 나머지는 빈 글(개인 저장소) 하나로 묶는다. 계정은 이름의 해시(`acct_hash`)다.
- **화면은 `fetch`·`summarize` 로 팀 합계를 받는다** — 꺼져 있으면 부르지 않는다. 사본 콘솔(`teamapi.is_copy`)과 `[team] url`
  없는 관제소는 부르지 않고 까닭(`closed_reason`)을 낸다. 세대 머리는 싣지 않는다 — 사용량은 이슈 동기화와 따로다.
- **서버 상수는 복사다** — 콘솔은 서버 모듈을 import 하지 않는다(`tests/test_server_boundary.py`). `ROW_KEYS`·`MAX_ROWS`·
  `MODEL_RE`·`SLACK_DAYS` 는 `server/usage_srv.py` 와 같아야 하고 `tests/test_usageshare.py` 가 둘을 맞대 본다.
- **기간을 다 보내지 않은 사람 몫은 「이상」이다** — 서버가 사람마다 주는 첫 날·끝 날(`first_day`·`last_day`)로 그 기간을 다
  덮었는지 재고, 못 덮었으면 그 사람 금액과 팀 합계에 「이상」을 붙인다(설계서 6.3 「모르는 값은 0 이 아니다」). 그 칸을 주지 않는
  옛 서버면 모른다 — 덮었다고도 못 덮었다고도 하지 않는다.
"""
import collections
import datetime as dt
import hashlib
import json
import math
import re
import sqlite3
import threading
import time
from typing import NamedTuple

import acctroom
import defaults
import teamapi
import teamrange
import tracker
import usagecalc as uc
import usageprice
import usagewin as uw

SETTING = "usage.team_share"
SEND = "send"
SEND_DAYS = 31                   # 30일 탭의 이번 기간(오늘을 넣은 30일)을 덮는다
MAX_ROWS = 2000                  # 날짜 하나의 행 상한 — 서버 `usage_srv.MAX_ROWS` 와 같다
ROW_KEYS = ("model", "sub", "repo", "issue", "acct", "inp", "cw", "cr", "out", "usd", "n", "lost")
FORBIDDEN = ("title", "body", "prompt", "text", "path", "file", "cwd", "sid", "bg", "agent", "role", "effort",
             "entry", "hour", "time", "at", "mail", "email", "account", "name", "login", "user", "person")
MODEL_RE = re.compile(r"^[A-Za-z0-9._\[\]-]{0,64}$")      # 서버 `usage_srv.MODEL_RE` 와 같다
UNKNOWN_MODEL = "unknown"        # 서버 꼴에 안 맞는 모델 이름은 이 한 칸에 모은다
PERSONAL = ""                    # 개인 저장소 칸의 선 위 값 — 화면 이름은 PERSONAL_NAME
PERSONAL_NAME = "개인 저장소"
ACCT_SALT = "watchdog-usage-acct:"
FETCH_TIMEOUT = 5                # 팀 탭이 서버를 기다리는 한계(초) — 화면이 서버 때문에 오래 서지 않는다
CACHE_S = 60                     # 같은 기간의 받은 답을 다시 쓰는 시간(초)
TOP_ISSUES = 10                  # 팀 이슈 목록 길이
TOP_PERSON = 3                   # 사람마다 이슈 목록 길이
SLACK_DAYS = 2                   # 기간 끝에서 이만큼 앞 날짜까지 보냈으면 끝을 덮었다 — 서버 `usage_srv.SLACK_DAYS` 와 같다
STOP_CODES = (0, 401, 404, 426)  # 날짜와 상관없는 실패(닿지 않음·토큰·끝점 없음·판) — 남은 날짜도 같으니 멈춘다


def acct_hash(name):
    return hashlib.sha256((ACCT_SALT + name).encode("utf-8")).hexdigest()[:16] if name else ""


def _guard(row):
    """올릴 행이 `ROW_KEYS` 열둘뿐이고 금지 칸 이름이 하나도 없는지 — 어기면 만들지 않고 던진다(런타임 막이)."""
    if tuple(row) != ROW_KEYS:
        raise ValueError(f"올리는 행의 칸이 {ROW_KEYS} 와 다르다: {tuple(row)}")
    text = json.dumps(row, ensure_ascii=False)
    for word in FORBIDDEN:
        if f'"{word}":' in text:
            raise ValueError(f"올리는 행에 금지 칸 이름 {word!r} 이 있다")
    return row


def fold(cells, owners, lost=(), *, team_repos, team_issue, holder):
    """칸 → {날짜: 올릴 행}. `lost` 는 못 센 회차마다 `(날짜, 저장소 이름, 이슈 번호)`.
    `team_issue(번호)` 는 팀 번호대인가, `holder(시간 칸)` 은 그 칸의 계정 이름(모르면 None)."""
    acc, names = {}, {}

    def where(repo, iid):
        return (repo if repo in team_repos else PERSONAL), (iid if iid is not None and team_issue(iid) else None)

    def slot(key):
        return acc.setdefault(key, {"raw": [0, 0, 0, 0], "usd": [], "blind": False, "n": 0, "lost": 0})

    for c in cells:
        own = owners[c.sid]
        repo, iid = where(own.repo, own.iid)
        if c.hour not in names:
            names[c.hour] = acct_hash(holder(c.hour) or "")
        model = usageprice.canon(c.model)
        if not MODEL_RE.match(model):
            model = UNKNOWN_MODEL                          # 서버가 막는 꼴의 이름 — 한 칸으로 합친다
        r = slot((c.hour[:10], model, 1 if c.agent else 0, repo, iid, names[c.hour]))
        for i in range(4):
            r["raw"][i] += c.raw[i]
        r["n"] += c.n
        if c.usd is not None:
            r["usd"].append(c.usd)
        elif c.old or any(c.tok):
            r["blind"] = True                              # 단가 모름 — 0 으로 보내지 않는다
    for date, repo, iid in lost:
        repo, iid = where(repo, iid)
        slot((date, "", 0, repo, iid, ""))["lost"] += 1
    out = collections.defaultdict(list)
    for (date, model, sub, repo, iid, acct), r in sorted(acc.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        out[date].append(_guard({"model": model, "sub": sub, "repo": repo, "issue": iid, "acct": acct,
                                 "inp": r["raw"][0], "cw": r["raw"][1], "cr": r["raw"][2], "out": r["raw"][3],
                                 "usd": None if r["blind"] else math.fsum(r["usd"]), "n": r["n"], "lost": r["lost"]}))
    return dict(out)


def collect(book):
    """`usagewin.Book` → 오늘을 넣은 `SEND_DAYS` 날짜마다 올릴 행(쓴 것이 없는 날은 빈 목록 — 서버가 0 표지를 둔다)."""
    since, until, _, _ = uw.window(book.now, SEND_DAYS)
    w, tconn = book.win(since, until), book.tracker
    team_repos = {r[0] for r in tconn.execute("SELECT key FROM repo WHERE team=1")}
    ranges = teamrange.ranges_of(tconn)
    log, end = acctroom.switches(), book.now + uw.HOUR
    lost = [(m.created[:10], uc.issue_name(tconn, m.iid)[1], m.iid) for m in w.missing]
    days = fold(w.cells, w.own, lost, team_repos=team_repos,
                team_issue=lambda iid: teamrange.in_range(ranges, "issue", iid),
                holder=lambda hour: uw.holder(log, dt.datetime.fromisoformat(hour + ":00"), end))
    first = dt.date.fromisoformat(since[:10])
    dates = [(first + dt.timedelta(days=k)).isoformat() for k in range(SEND_DAYS)]
    return {d: days.get(d, []) for d in dates}


def is_on(conn):
    return defaults.get(conn, SETTING) == SEND


def closed_reason():
    """팀 서버를 부르면 안 되는 까닭 한 줄, 부를 수 있으면 빈 글."""
    if not teamapi.url():
        return "팀 서버에 잇지 않은 관제소다 — 사이트 설정 [team] url 이 비었다"
    if teamapi.is_copy(tracker.DB_PATH):
        return "사본 콘솔이라 팀 서버를 부르지 않는다"
    return ""


def _call(method, path, **kw):
    try:
        return teamapi.call(method, path, **kw)
    except teamapi.NotConfigured as e:
        return 0, {"error": "unset", "message": str(e)}, {}


def why(code, body):
    """서버 답 → 사람이 읽는 까닭 한 줄."""
    if code == 200:
        return "팀 서버 답을 읽지 못했다 — 서버와 이 관제소의 판이 맞지 않을 수 있다"
    body = body if isinstance(body, dict) else {}
    if code == 0:
        return f"팀 서버에 닿지 못했다({body.get('message', '')})"
    if code == 404:
        return "팀 서버가 아직 사용량을 받지 않는 판이다 — 서버를 올리면 열린다"
    if code == 401:
        return "팀 서버가 연결 토큰을 받지 않았다 — 포털 「내 연결 토큰」에서 새로 받는다"
    if code == 426:
        return "이 관제소의 판이 낮아 팀 서버가 받지 않았다 — 업데이트한다"
    return f"팀 서버 답 {code} {body.get('error', '')}: {body.get('message', '')}"


def run_batch():
    """카탈로그 진입점(`batch.RUNNERS["usage_share"]`) → (ok, 한 줄). 꺼져 있으면 아무것도 안 하고 참이다.
    날짜마다 한 요청이다. 그 날짜만의 거절(상한 초과·400)이면 남은 날짜를 이어 보내고, 닿지 않음·토큰·끝점·판 실패(`STOP_CODES`)면
    남은 날짜도 같으니 멈춘다 — 배치 한 번이 시간 제한(15초) × 날짜 수만큼 서지 않게. 못 보낸 날은 한 줄에 적는다."""
    conn = tracker.connect()
    try:
        on = is_on(conn)
    finally:
        conn.close()
    if not on:
        return True, "보내지 않음 설정이라 보내지 않았다"
    reason = closed_reason()
    if reason:
        return False, reason
    try:
        book = uw.open_book()
        if book is None:
            return True, "아직 센 사용량이 없어 보내지 않았다"
        with book:
            days = collect(book)
    except sqlite3.Error as e:
        return False, f"사용량 기록을 못 읽었다({e})"
    sent, unsent, failed = 0, 0, []
    order = sorted(days.items())
    for k, (date, rows) in enumerate(order):
        if len(rows) > MAX_ROWS:
            unsent += 1
            failed.append(f"{date} 행이 {len(rows):,}줄로 상한 {MAX_ROWS:,}줄을 넘어 보내지 않았다")
            continue
        code, body, _ = _call("POST", "/usage", json={"date": date, "rows": rows})
        if code in STOP_CODES:
            unsent += len(order) - k
            failed.append(f"{date}부터 {len(order) - k}일은 보내지 않고 멈췄다(다음 보내기가 다시 보낸다) — {why(code, body)}")
            break
        if code != 200:
            unsent += 1
            failed.append(f"{date} 보내기 실패 — {why(code, body)}")
            continue
        sent += 1
    _clear_cache()
    line = f"{sent}일 합계 보냄({sum(len(r) for r in days.values()):,}줄)"
    if failed:
        return False, f"{line}, 못 보낸 날 {unsent}일: " + " / ".join(failed)
    return True, line


def clear():
    """내가 팀 서버에 올린 것을 모두 지운다(서버만 부른다 — 화면 길은 따로)."""
    reason = closed_reason()
    if reason:
        return False, reason
    code, body, _ = _call("POST", "/usage/clear", json={})
    _clear_cache()
    if code != 200:
        return False, why(code, body)
    return True, f"팀 서버에서 내가 올린 {body.get('deleted', 0):,}줄을 지웠다"


_CACHE, _LOCK = {}, threading.Lock()


def _clear_cache():
    with _LOCK:
        _CACHE.clear()


def fetch(since, mid, until):
    """`GET /usage` → (코드, 본문). 성공만 `CACHE_S` 동안 담는다."""
    key = (since, mid, until)
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_S:
            return hit[1]
    code, body, _ = _call("GET", "/usage", query={"since": since, "mid": mid, "until": until}, timeout=FETCH_TIMEOUT)
    if code == 200:
        with _LOCK:
            _CACHE.clear()
            _CACHE[key] = (time.monotonic(), (code, body))
    return code, body


class Amount(NamedTuple):
    """`usage_page.money` 가 읽는 칸 셋(`usd`·`at_least`·`unpriced_tok`) + 주/하위 금액."""
    usd: object
    at_least: bool
    unpriced_tok: int
    main: float
    sub: float


class Person(NamedTuple):
    login: str
    name: str
    me: bool
    state: str
    last: str
    now: object          # Amount, 이번 기간에 올린 행이 없으면 None(「안 보냄」 — 0달러가 아니다)
    before: object
    top: list
    covered: object      # 이번 기간을 다 덮지 못했으면 보낸 날 수(그 몫은 「이상」), 다 덮었거나 모르면 None
    covered_before: object


class Team(NamedTuple):
    visibility: str
    team: int
    counted: int
    counted_before: int
    total: Amount
    repos: list
    issues: list
    models: list
    people: list
    lost: int
    partial: int         # 이번 기간을 다 보내지 않은 사람 수 — 0 보다 크면 합계는 「이상」. 옛 서버면 0(모름)


def amount(rows):
    known = [r["usd"] for r in rows if r["usd"] is not None]
    blind = sum(r["inp"] + r["cw"] + r["cr"] + r["out"] for r in rows if r["usd"] is None)
    lost = sum(r["lost"] for r in rows)
    return Amount(None if (blind or lost) and not known else math.fsum(known), bool(blind or lost), blind,
                  math.fsum(r["usd"] for r in rows if r["usd"] is not None and not r["sub"]),
                  math.fsum(r["usd"] for r in rows if r["usd"] is not None and r["sub"]))


def _ranked(rows, key):
    """`key` 값마다 합, 금액 큰 순(이름 순 깨기). 키가 None 인 행은 뺀다. 사람에는 쓰지 않는다 — 사람은 이름순이다."""
    groups = collections.defaultdict(list)
    for r in rows:
        k = key(r)
        if k is not None:
            groups[k].append(r)
    return sorted(((k, amount(v)) for k, v in groups.items()), key=lambda x: (-(x[1].usd or 0), str(x[0])))


def _covered(p, span):
    """`span`(since, until) 가운데 이 사람이 보낸 날 수 — 다 덮었거나(서버 `usage_srv._covers` 와 같은 판정) 서버가 첫 날·끝 날을
    주지 않았으면(옛 서버·그 기간에 행 없음) None. 끝 날이 until 에서 `SLACK_DAYS` 안이면 끝을 덮었다(아침 첫 보내기 전은 어제가 끝)."""
    first, last = p.get("first_day") or "", p.get("last_day") or ""
    if not first:
        return None
    a, b = span
    end = dt.date.fromisoformat(b)
    if first <= a and last >= (end - dt.timedelta(days=SLACK_DAYS)).isoformat():
        return None
    lo = max(dt.date.fromisoformat(first), dt.date.fromisoformat(a))
    hi = min(dt.date.fromisoformat(last) + dt.timedelta(days=1), end)
    return max(0, (hi - lo).days)


def _short(a, covered):
    """다 덮지 못한 기간의 금액은 「이상」이다."""
    return a._replace(at_least=True) if a is not None and covered is not None else a


def summarize(body, this, before):
    """서버 본문 → `Team`. `this`·`before` 는 `(since, until)` 날짜 글이고 until 은 안 든다."""
    cols = body["cols"]
    rows = [dict(zip(cols, r)) for r in body["rows"]]
    now = [r for r in rows if this[0] <= r["date"] < this[1]]
    prev = [r for r in rows if before[0] <= r["date"] < before[1]]
    spent = [r for r in now if r["inp"] + r["cw"] + r["cr"] + r["out"] or r["lost"]]
    people = []
    for p in body["people"]:
        mine = [r for r in now if r["login"] == p["login"]]
        old = [r for r in prev if r["login"] == p["login"]]
        cov = _covered(p, this) if mine else None
        cov_before = _covered(p, before) if old else None
        people.append(Person(p["login"], p["name"], p["login"] == body["me"], p["state"], p["last"],
                             _short(amount(mine) if mine else None, cov), _short(amount(old) if old else None, cov_before),
                             _ranked(mine, lambda r: r["issue"])[:TOP_PERSON], cov, cov_before))
    people.sort(key=lambda x: (x.name, x.login))
    # 사람 목록이 있으면(보낸 사람끼리·관리자만) 이 기간으로 센다. 합계만이면 서버가 센 `partial`(옛 서버면 없어 0)이다.
    partial = sum(1 for p in people if p.covered is not None) if body["people"] else int(body.get("partial") or 0)
    total = amount(now)
    return Team(body["visibility"], body["team"], body["counted"], body["counted_before"],
                total._replace(at_least=True) if partial else total,
                _ranked(spent, lambda r: r["repo"]), _ranked(spent, lambda r: r["issue"])[:TOP_ISSUES],
                _ranked([r for r in spent if r["model"]], lambda r: usageprice.family(r["model"]) or uc.UNKNOWN),
                people, sum(r["lost"] for r in now), partial)
