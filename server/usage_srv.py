"""팀 사용량 합계 끝점(이슈 #20436 판 4, 설계서 6절) — 켠 사람의 콘솔이 날짜마다 접은 합계를 올리고, 보낸 사람끼리 팀 합계를 받는다.

| 끝점 | 하는 일 |
|---|---|
| `POST /usage` | 날짜 하나의 내 행을 통째 바꾼다. 빈 목록이면 「그날 쓴 것 없음」 0 표지 한 행 |
| `GET /usage?since=&mid=&until=` | 기간(since 부터 until 앞까지)의 팀 행과 사람 목록 — 팀 설정 `usage.visibility` 대로 |
| `POST /usage/clear` | 내가 올린 행을 모두 지운다 |

- **사람은 연결 토큰의 주인이다** — 본문에 사람 칸이 없다. 기계 토큰은 받지 않는다(`api.endpoint` 기본 `who="person"`).
- **일지에 싣지 않는다** — 일지(`team_change`)는 모든 콘솔이 받아 가므로 실으면 보지 말아야 할 사람에게 간다. 그래서
  `api.run_write`(일지 행이 없으면 되돌린다)가 아니라 `db.tx` 로 쓴다. 날짜 하나를 통째 바꾸므로 다시 보내도 같다(`op_id` 없음).
- **서버가 막는 것** — 저장소는 빈 글(개인 저장소)이거나 이 서버의 팀 레포 키, 이슈 번호는 팀 번호대(1~상한), 계정 구별값은
  16자 16진이거나 빈 글, 금액은 0 이상 `MAX_USD` 이하. 개인 이슈 번호를 거르는 것은 콘솔(`teamrange.in_range`)이다 — 합류 전에 생긴
  개인 번호는 상한 아래에 있어(예 #2168) 서버는 번호대만 보고 가르지 못한다. 서버에 그 이슈 행이 있는지는 묻지 않는다 — 이슈
  동기화가 늦으면 날짜 하나가 통째 거절되기 때문이다.
- **기간을 다 덮었나** — 받기는 사람마다 요청 기간 안 행의 첫 날·끝 날(`first_day`·`last_day`, 0 표지 행도 센다 — 보낸 날의
  증거다)을 내고, 이번 기간·앞 기간을 다 덮지 못한 사람 수를 `partial`·`partial_before` 로 낸다. 콘솔은 그 사람 몫과 팀 합계에
  「이상」을 붙인다(설계서 6.3 「모르는 값은 0 이 아니다」).
- **보냄 판정** — 마지막으로 올린 지 `FRESH_H` 안이면 보내는 사람이다. 「보낸 사람끼리」·「합계만」은 보내는 사람만, 「관리자만」은
  `people_srv.can_admin` 인 사람만 읽는다."""
import datetime as _dt
import math
import re

from server import api, asks, db, people_srv, settings
from server.app import ApiError

VIS_KEY = "usage.visibility"
SENDERS, ADMINS, TOTALS = "senders", "admins", "totals"
ROW_KEYS = ("model", "sub", "repo", "issue", "acct", "inp", "cw", "cr", "out", "usd", "n", "lost")
INT_KEYS = ("inp", "cw", "cr", "out", "n", "lost")
COLS = ("login", "date") + ROW_KEYS
MAX_ROWS = 2000                  # 날짜 하나의 행 상한(안전 막이) — 콘솔 `usageshare.MAX_ROWS` 와 같다
MAX_SPAN_DAYS = 62               # 한 번에 읽는 기간 상한 — 30일과 그 앞 30일
KEEP_DAYS = 62                   # 오늘에서 이보다 앞선 날짜는 받지 않는다
FRESH_H = 48                     # 마지막으로 올린 지 이 시간 안이면 「보내는 사람」
SLACK_DAYS = 2                   # 기간 끝(until, 내일)에서 이만큼 앞 날짜까지 보냈으면 끝을 덮었다 — 아침 첫 보내기 전엔 어제가 끝이다
MAX_USD = 1e9                    # 행 하나의 금액 상한(안전 막이) — 큰 정수·무한이 합에서 Infinity 가 되지 않게
MODEL_RE = re.compile(r"^[A-Za-z0-9._\[\]-]{0,64}$")
ACCT_RE = re.compile(r"^(?:[0-9a-f]{16})?$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STAMP = "%Y-%m-%dT%H:%M:%S"
_HIDDEN = {SENDERS: "팀 설정이 「보낸 사람끼리」다 — 내 합계를 보내면 열린다",
           ADMINS: "팀 설정이 「관리자만」이라 팀 서버 관리자만 본다",
           TOTALS: "팀 설정이 「합계만」이어도 내 합계를 보내는 사람만 본다"}
_ZERO = ("", 0, "", 0, "", 0, 0, 0, 0, 0.0, 0, 0)     # 보낸 날에 쓴 것이 없다는 표지(빈 칸·0)


def _clock():
    return _dt.datetime.now()


def _date(value, key):
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise api.bad_request(f"{key} 는 YYYY-MM-DD 꼴이다", [key])
    try:
        return _dt.date.fromisoformat(value)
    except ValueError:
        raise api.bad_request(f"{key} 는 있는 날짜다", [key]) from None


def _usd_ok(usd):
    if isinstance(usd, bool) or not isinstance(usd, (int, float)):
        return False
    try:
        v = float(usd)                       # 10**400 같은 큰 정수는 여기서 OverflowError
    except OverflowError:
        return False
    return math.isfinite(v) and 0 <= v <= MAX_USD


def _row(r, i, team_repos, ceiling):
    """올린 행 하나 → 표에 넣을 값(사람·날짜·sent_at 앞까지). 꼴이 틀리면 400."""
    where = f"rows[{i}]"
    if not isinstance(r, dict) or set(r) != set(ROW_KEYS):
        raise api.bad_request(f"{where} 의 칸은 {'·'.join(ROW_KEYS)} 열둘이다", [where])
    model, sub, repo, issue, acct, usd = r["model"], r["sub"], r["repo"], r["issue"], r["acct"], r["usd"]
    if not isinstance(model, str) or not MODEL_RE.match(model):
        raise api.bad_request(f"{where}.model 이 모델 이름 꼴이 아니다", [where])
    if isinstance(sub, bool) or sub not in (0, 1):
        raise api.bad_request(f"{where}.sub 는 0(주 세션)이나 1(하위)이다", [where])
    if not isinstance(repo, str) or (repo and repo not in team_repos):
        raise api.bad_request(f"{where}.repo 는 팀 레포 키이거나 빈 글(개인 저장소)이다", [where])
    if issue is not None and (isinstance(issue, bool) or not isinstance(issue, int) or not 1 <= issue <= ceiling):
        raise api.bad_request(f"{where}.issue 는 팀 이슈 번호(1~{ceiling})이거나 null 이다", [where])
    if not isinstance(acct, str) or not ACCT_RE.match(acct):
        raise api.bad_request(f"{where}.acct 는 16자 16진이거나 빈 글이다", [where])
    for k in INT_KEYS:
        api.int_of(r[k], f"{where}.{k}")
    if usd is not None and not _usd_ok(usd):
        raise api.bad_request(f"{where}.usd 는 0 이상 {MAX_USD:,.0f} 이하의 수이거나 null(단가 모름)이다", [where])
    return (model, sub, repo, issue or 0, acct, r["inp"], r["cw"], r["cr"], r["out"],
            None if usd is None else float(usd), r["n"], r["lost"])


def post_usage(ctx):
    conn, who = ctx.conn, ctx.who
    _, obj = ctx.json(("date", "rows"), required=("date", "rows"))
    day, now = _date(obj["date"], "date"), _clock()
    if not now.date() - _dt.timedelta(days=KEEP_DAYS) <= day <= now.date() + _dt.timedelta(days=1):
        raise api.bad_request(f"date 는 오늘에서 {KEEP_DAYS}일 안이다", ["date"])
    rows = obj["rows"]
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise api.bad_request(f"rows 는 {MAX_ROWS}줄까지의 목록이다", ["rows"])
    team_repos = {r[0] for r in conn.execute("SELECT key FROM repo WHERE team=1")}
    ceiling = db.ceilings()["issue"]
    vals = [_row(r, i, team_repos, ceiling) for i, r in enumerate(rows)]
    if len({v[:5] for v in vals}) != len(vals):
        raise api.bad_request("같은 칸(모델·주/하위·저장소·이슈·계정)의 행이 둘이다", ["rows"])
    stamp = now.strftime(STAMP)
    with db.tx(conn):
        conn.execute("DELETE FROM usage_day WHERE user_id=? AND date=?", (who.user_id, day.isoformat()))
        conn.executemany(
            "INSERT INTO usage_day(user_id, date, model, sub, repo, issue_id, acct, inp, cw, cr, out, usd, n, lost, sent_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(who.user_id, day.isoformat(), *v, stamp) for v in (vals or [_ZERO])])
    return api.ok(200, {"date": day.isoformat(), "rows": len(vals)}, conn)


def _last_sent(conn):
    return {r[0]: r[1] for r in conn.execute("SELECT user_id, MAX(sent_at) FROM usage_day GROUP BY user_id")}


def _fresh(last, now):
    cut = (now - _dt.timedelta(hours=FRESH_H)).strftime(STAMP)
    return {uid for uid, at in last.items() if at >= cut}


def _fold_totals(rows):
    """「합계만」 — 사람과 계정 구별값을 지우고 같은 칸끼리 더한다. 단가 모름이 섞인 칸의 금액은 null."""
    acc = {}
    for r in rows:
        k = (r["date"], r["model"], r["sub"], r["repo"], r["issue"])
        a = acc.setdefault(k, {"login": "", "date": k[0], "model": k[1], "sub": k[2], "repo": k[3], "issue": k[4],
                               "acct": "", "inp": 0, "cw": 0, "cr": 0, "out": 0, "usd": 0.0, "n": 0, "lost": 0})
        for c in INT_KEYS:
            a[c] += r[c]
        a["usd"] = None if a["usd"] is None or r["usd"] is None else a["usd"] + r["usd"]
    return list(acc.values())


def _spans(rows):
    """사람마다 (첫 날, 끝 날) — 날짜순 행에서. 0 표지 행도 센다(그날 보냈다는 증거다)."""
    out = {}
    for r in rows:
        out.setdefault(r["login"], [r["date"], r["date"]])[1] = r["date"]
    return {k: tuple(v) for k, v in out.items()}


def _covers(span, a, b):
    """(첫 날, 끝 날) 이 [a, b) 를 다 덮었나 — 첫 날이 a 이전이고 끝 날이 b − `SLACK_DAYS` 이후(콘솔 `usageshare._covers` 와 같다)."""
    first, last = span
    return first <= a.isoformat() and last >= (b - _dt.timedelta(days=SLACK_DAYS)).isoformat()


def get_usage(ctx):
    conn, who, req = ctx.conn, ctx.who, ctx.req
    since, until = _date(req.arg("since"), "since"), _date(req.arg("until"), "until")
    mid = _date(req.arg("mid"), "mid") if req.arg("mid") else since
    if not since <= mid < until or (until - since).days > MAX_SPAN_DAYS:
        raise api.bad_request(f"since ≤ mid < until 이고 기간은 {MAX_SPAN_DAYS}일까지다", ["since", "mid", "until"])
    vis = settings.get(conn, VIS_KEY)
    last = _last_sent(conn)
    fresh = _fresh(last, _clock())
    if not (people_srv.can_admin(conn, who.user_id) if vis == ADMINS else who.user_id in fresh):
        raise ApiError(403, "usage_hidden", _HIDDEN[vis], visibility=vis, sent=who.user_id in fresh)
    team = [p for p in people_srv.list_people(conn) if not p["disabled"]]
    rows = [dict(r) for r in conn.execute(
        "SELECT u.github_login AS login, d.date, d.model, d.sub, d.repo, NULLIF(d.issue_id, 0) AS issue, d.acct,"
        " d.inp, d.cw, d.cr, d.out, d.usd, d.n, d.lost FROM usage_day d JOIN user u ON u.id = d.user_id"
        " WHERE u.kind='person' AND u.disabled=0 AND d.date >= ? AND d.date < ? ORDER BY d.date, u.github_login",
        (since.isoformat(), until.isoformat()))]
    hidden = asks.hidden_ids(conn, who.login)
    for r in rows:
        if r["issue"] in hidden:         # 못 보는 요청의 번호는 안 보인다 — 쓴 몫은 「이슈 없음」으로 남아 합계가 맞다
            r["issue"] = None
    cut = mid.isoformat()
    now_in = {r["login"] for r in rows if r["date"] >= cut}
    before_in = {r["login"] for r in rows if r["date"] < cut}
    span = _spans(rows)
    partial = len([x for x in now_in if not _covers(span[x], mid, until)])
    partial_before = len([x for x in before_in if not _covers(span[x], since, mid)])
    people = []
    if vis == TOTALS:
        rows = _fold_totals(rows)
    else:
        people = [{"login": p["login"], "name": p["name"] or p["login"],
                   "state": "sent" if p["id"] in fresh else "stopped" if p["id"] in last else "none",
                   "last": (last.get(p["id"]) or "")[:10],
                   "first_day": span.get(p["login"], ("", ""))[0], "last_day": span.get(p["login"], ("", ""))[1]}
                  for p in team]
    return api.ok(200, {"visibility": vis, "me": who.login, "team": len(team), "counted": len(now_in),
                        "counted_before": len(before_in), "partial": partial, "partial_before": partial_before,
                        "people": people, "cols": list(COLS), "rows": [[r[c] for c in COLS] for r in rows]}, conn)


def clear_usage(ctx):
    conn, who = ctx.conn, ctx.who
    ctx.json((), required=())
    with db.tx(conn):
        n = conn.execute("DELETE FROM usage_day WHERE user_id=?", (who.user_id,)).rowcount
    return api.ok(200, {"deleted": n}, conn)
