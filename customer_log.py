"""고객 하나의 기록(이슈 #20796, `specs/2026-12-30-customer-20796-design.md` 4절) — 회의록, 이슈, 메일, 납품을 때 순서의 한 줄 꼴로 모으고
안 끝난 것을 가른다. 고객 화면과 목록과 검색이 같은 수를 말하도록 `gather` 와 `overview` 가 `_collect` 하나로 읽는다.

핵심이라 플러그인을 import 하지 않고 `plugin_registry.PROVIDERS` 의 자리(`meeting_sheet`·`customer_mail`·`customer_event`·`deliveries`)로만
읽는다. 자리가 비면 그 종류가 없는 것이다. 종류마다 따로 읽어, 하나를 못 읽으면 그 종류만 빠지고 `fails` 에 까닭이 선다.

바깥 망에 가는 것은 `mail_fetch` 하나다. 받은 줄은 가리지 않고 적어 두고 읽을 때마다 지금의 이름표와 고친 연결로 다시 가린다 — 뺀
메일을 되돌리면 다시 받지 않아도 돌아온다. 고객 이름과 제목은 로그에 남기지 않는다: stderr 에는 종류와 예외 이름만 적는다.

「지난번 이야기」(google 의 `premeet`)도 할 일 가르기(`story_todos`)와 열린 이슈(`open_issues`)를 여기서 부른다."""
import collections
import datetime
import json
import sys

import customer
import defaults
import mine
import plugin_registry
import repo_state
import tracker

MAIL_LIMIT = 300            # 한 번에 받는 메일의 상한(통)
MAIL_FRESH_MIN = 30         # 이 안에 받은 메일이면 다시 받지 않는다
MAIL_BROKE = "메일을 받다가 문제가 생겼다"
WITHDRAWN = "거둬들였다"     # 거둔 납품의 꼬리 첫 마디 — 화면이 이 글을 보고 굵게 쓴다
FAILS = {"meeting": "회의록을 못 읽었다", "issue": "이슈를 못 읽었다", "mail": "받아 둔 메일을 못 읽었다", "site": "납품 기록을 못 읽었다",
         "event": "다가오는 일정을 못 읽었다", "project": "프로젝트를 못 읽었다"}

_WHO = {"me": "내 몫", "un": "담당 미정"}
_TURN = ("me", "un", "ot")


def _shift(at, **by):
    return (datetime.datetime.fromisoformat(at) + datetime.timedelta(**by)).isoformat()


def readable(at):
    """읽을 수 있는 때면 그대로, 아니면 빈 글. 때로 줄을 세우는 열쇠라 틀린 때(`2026-13-45`)의 줄은 맨 뒤에 선다."""
    try:
        datetime.datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return ""
    return at


def _jo(*parts):
    return " · ".join(p for p in parts if p)


def _read(fails, kind, fn, empty):
    """종류 하나를 읽는다. 지면 `fails` 에 까닭을 적고 `empty` 를 준다. 납품 제공자의 `RuntimeError` 는 사람에게 하는 말이라 그대로 싣는다."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 — 하나를 못 읽어도 나머지는 선다
        print(f"[customer_log] {kind}: {type(e).__name__}", file=sys.stderr)
        fails[kind] = kind == "site" and type(e) is RuntimeError and str(e) or FAILS[kind]
        return empty


# ── 하기로 한 것 ────────────────────────────────────────────────────────

def story_todos(conn, sheets):
    """`({"open","unknown","done"}, 안 끝난 줄에 선 이슈 번호들)`. `sheets` 는 새것부터다. 안 끝난 것만 모든 회의록에서 모은다 — 기록으로
    아는 것은 오래돼도 남고, 모르는 것은 쌓이지 않게.

    줄은 `{"text","who","note","state","at","url","k","mid","g","act","issue"}` 다. `at` 은 그 회의의 때, `state` 는 이슈가 된 줄의 이슈
    상태(아니면 빈 글), `k` 는 고르기 열쇠(재정리로 짝을 잃은 줄은 빈 글), `issue` 는 이슈 번호(없으면 0)다."""
    out, above = {"open": [], "unknown": [], "done": []}, set()
    for i, s in enumerate(sheets):
        for it in s["items"]:
            box, note, issue, state = _where(conn, it)
            if i and box != "open":
                continue
            if box == "open" and issue:
                above.add(issue)
            out[box].append((_TURN.index(it["g"]),
                             {"text": it["text"], "who": _WHO.get(it["g"], it["owner"]), "note": note, "state": state, "at": s["at"],
                              "url": f"/issues/{issue}" if issue else f"/meetings/{s['id']}#pick",
                              "k": it["k"], "mid": s["id"], "g": it["g"], "act": it["act"], "issue": issue}))
    return {box: [t for _g, t in sorted(rows, key=lambda r: r[0])] for box, rows in out.items()}, above


def _where(conn, it):
    """할 일 하나가 서는 칸 — `(칸, 꼬리, 이슈, 이슈 상태)`. 고른 기록이 회의록의 끝남 표시보다 먼저다: 열린 이슈는 눈앞에 있는
    증거다. 골랐다가 다른 것으로 바꾼 줄에 남은 이슈는 열린 이슈로 따로 선다."""
    act = it["act"]
    if act == "drop":
        return "done", "안 하기로 했다", 0, ""
    if act == "done":
        return "done", "끝났다고 적었다", 0, ""
    if act in ("issue", "todo"):
        issue = it["issue"]
        state = (tracker.get(conn, issue) or {"state": "done"})["state"]
        return ("done", f"이슈 #{issue} 닫음", issue, state) if state == "done" else ("open", f"이슈 #{issue}", issue, state)
    if act == "reply" and not it["used"]:
        return "open", "회신 초안을 아직 안 썼다", 0, ""
    if it["done"]:
        return "done", "회의록에 끝남으로 적힘", 0, ""
    note = {"reply": "회신 초안을 썼다. 보냈는지는 모른다", "field": f"현장 마무리 #{it['field']}"}.get(act, "")
    return "unknown", note, 0, ""


# ── 이슈 ───────────────────────────────────────────────────────────────

def _issues(conn, ib, done):
    """고객이 정해진 이슈 `[(행, 고객 id 튜플, 까닭)]`, 새것부터(열린 것은 움직인 때, 닫은 것은 닫은 때). 사람이 바란 일만 — 세션과
    배치가 연 것, 자동 수리는 뺀다. 팀으로 올려 봉한 옛 번호도 뺀다. 보관한 것은 열린 이슈에만 안 선다."""
    if done:
        where, args, turn = "state='done' AND done_at IS NOT NULL", (), "done_at"
    else:
        clause, day = tracker.archive_visible()
        where, args, turn = "state<>'done'" + clause, (day,), "updated"
    rows = conn.execute("SELECT id, title, state, updated, done_at, source, asker, src_kind, tags, assignee FROM issue_task WHERE " + where
                        + tracker._promoted_sql(conn) + f" ORDER BY {turn} DESC, id DESC", args).fetchall()
    got = ((r, *ib.of(r)) for r in rows
           if not tracker.is_auto(r) and r["src_kind"] != "batch" and tracker.REPAIR_TAG not in r["tags"].split(","))
    return [g for g in got if g[1]]


def _colleague(conn):
    """이슈 행 → 담당인 동료의 이름(이름을 모르면 아이디). 내 것이거나 담당이 없으면 빈 글."""
    login = tracker.setting_get(conn, "team.login", "")
    names = {}
    if tracker._has_table(conn, "team_person"):
        names = {r[0].casefold(): r[1] for r in conn.execute("SELECT login, name FROM team_person")}

    def of(row):
        who = (row["assignee"] or "").strip()
        return "" if mine.is_direct("me", who, login) else names.get(who.casefold()) or who
    return of


def _open_line(row, colleague):
    return {"id": row["id"], "title": row["title"], "state": row["state"], "at": row["updated"], "owner": colleague(row)}


def open_issues(conn, ib, cid):
    """이 고객의 열린 이슈 `[{"id","title","state","at","owner"}]`, 마지막에 움직인 것부터. `ib` 는 `customer.IssueBook`, `owner` 는 동료의
    이름이고 내 것이면 빈 글이다."""
    colleague = _colleague(conn)
    return [_open_line(r, colleague) for r, cids, _why in _issues(conn, ib, False) if cid in cids]


def _elsewhere(conn, ib, cid, iid):
    """이슈가 된 할 일의 이슈를 사람이 이 고객에게서 뺐거나 다른 고객의 것인가."""
    row = tracker.get(conn, iid)
    cids, why = ib.of(row) if row else ((), "none")
    return why == "not" or bool(cids) and cid not in cids


# ── 모으기 ─────────────────────────────────────────────────────────────

def _line(kind, key, at, title, meta, url, why, **more):
    return {"kind": kind, "key": key, "at": at, "title": title, "meta": meta, "url": url, "out": bool(url) and not url.startswith("/"),
            "why": why, "hit": "", **more}


def _group(pairs):
    out = collections.defaultdict(list)
    for cid, value in pairs:
        out[cid].append(value)
    return out


def _collect(conn, book, cids, now, free=None):
    """`({고객 id: 자료}, {고객 id: 받아 둔 메일} 또는 None, [회의록 줄])` — 종류마다 한 번만 읽어 `cids` 의 고객으로 가른다. 메일을 안
    켰으면 둘째가 None 이다. 자료는 `{"open","unknown","reply","log","sites","fails"}` 이고 칸의 뜻은 `gather` 에 있다. 받아 둔 메일의 줄은 고객마다
    따로 읽어, 깨진 줄은 그 고객의 `fails` 에만 선다. `free` 는 `overview` 의 것이다."""
    fails, wanted = {}, set(cids)
    box = plugin_registry.PROVIDERS.get("meeting_sheet")
    notes = _read(fails, "meeting", box.titles, []) if box else []
    said = {m["id"]: book.of("meeting", m["id"], m["text"]) for m in notes}
    meetings = _group((said[m["id"]].customer_id, m) for m in sorted(notes, key=lambda m: readable(m["at"]), reverse=True)
                      if said[m["id"]].customer_id in wanted)

    def stories():
        ids = [m["id"] for rows in meetings.values() for m in rows if m["ready"]]
        sheets = {s["id"]: s for s in box.sheets(ids, conn)} if ids else {}
        return {cid: story_todos(conn, [sheets[m["id"]] for m in rows if m["id"] in sheets])[0] for cid, rows in meetings.items()}
    todos = _read(fails, "meeting", stories, None)
    if todos is None:                                   # 할 일을 못 읽었는데 회의록만 세우면 「여기 빠져 있다」가 틀린 말이 된다
        todos, meetings = {}, {}

    def issues():
        ib, colleague = customer.issue_book(conn, book, notes), _colleague(conn)
        opened = _group((cid, _open_line(r, colleague)) for r, ids, _why in _issues(conn, ib, False) for cid in ids)
        shut = _group((cid, _line("issue", str(r["id"]), r["done_at"], r["title"],
                                  _jo(f"#{r['id']} 닫음", (who := colleague(r)) and f"담당 {who}"), f"/issues/{r['id']}", why,
                                  hit=book.judge(r["title"]).matched if why == "title" else ""))
                      for r, ids, why in _issues(conn, ib, True) for cid in ids if cid in wanted)
        return ib, opened, shut
    ib, opened, shut = _read(fails, "issue", issues, (None, {}, {}))

    prov = plugin_registry.PROVIDERS.get("deliveries")
    sent = _read(fails, "site", lambda: _sites(book, prov.rows(), free), {}) if prov else {}
    held, quiet = _read(fails, "mail", lambda: _held(conn, wanted) if _mail_on() else (None, {}), ({}, {}))
    days = defaults.get(conn, "customer.reply_days")
    since = _shift(now, days=-days) if days else ""

    out = {}
    for cid in cids:
        todo = todos.get(cid, {"open": [], "unknown": []})
        issue = sorted(opened.get(cid, []), key=lambda i: readable(i["at"]), reverse=True)
        above = {i["id"] for i in issue}
        picked = [t for t in todo["open"]
                  if not t["issue"] or t["issue"] not in above and not (ib and _elsewhere(conn, ib, cid, t["issue"]))]
        own_fails = dict(fails)
        mails, reply = _read(own_fails, "mail", lambda: _mails(book, (held or {}).get(cid), quiet, cid, since), ([], []))
        lines = [_line("meeting", m["id"], m["at"], m["title"], _jo(m["who"], "" if m["ready"] else "정리 중"), f"/meetings/{m['id']}",
                       said[m["id"]].why, hit=said[m["id"]].matched) for m in meetings.get(cid, ())]
        lines += shut.get(cid, []) + sent.get(cid, []) + mails
        sites = _group((r["key"], r["at"]) for r in sent.get(cid, ()))
        out[cid] = {
            "open": [{"kind": "issue", **i, "url": f"/issues/{i['id']}"} for i in issue] + [{"kind": "todo", **t} for t in picked],
            "unknown": todo["unknown"],
            "reply": reply,
            "log": sorted(lines, key=lambda x: readable(x["at"]), reverse=True),
            "sites": [{"site": s, "n": len(at), "last": max(at, key=readable)} for s, at in sorted(sites.items())],
            "fails": own_fails}
    return out, held, notes


def _mails(book, mail, quiet, cid, since):
    """받아 둔 메일 가운데 이 고객의 것 `(지난 기록의 줄, 답하지 않은 줄)`. `since` 가 빈 글이면 답하지 않은 줄을 안 세운다. 줄에 칸이 빠졌으면
    진다."""
    got = [(r, v) for r in (mail or {"rows": []})["rows"] if (v := book.of("mail", r["key"], r["title"])).customer_id == cid]
    lines = [_line("mail", r["key"], r["at"], r["title"],
                   _jo("내가 보냄" if r["mine"] else f"{repo_state.josa(r['who'] or '상대', '이', '가')} 보냄", r["n"] > 1 and f"{r['n']}통"),
                   r["url"], v.why, hit=v.matched, mine=r["mine"], own=r["own"]) for r, v in got]
    return lines, [r for r, _v in got if since and r["at"] >= since and not (r["mine"] or r["own"] or r["auto"])
                   and quiet.get(r["key"]) != r["at"]]


def _sites(book, rows, free=None):
    """`{고객 id: [납품 줄]}`. 줄의 `key` 는 파일이 아니라 사이트 이름이다 — 고객은 사이트마다 한 번 정한다. `free` 사전을 주면 고객이
    안 정해진 사이트의 납품 때를 `{사이트: [때]}` 로 담는다. 사람이 고객 아님으로 한 사이트는 안 담는다."""
    out = collections.defaultdict(list)
    for r in rows:
        v = book.of("site", r["site"], r["site"])
        if v.customer_id:
            how = WITHDRAWN if r["withdrawn"] else "" if r["sent"] else "보냈는지 적히지 않았다"
            out[v.customer_id].append(_line("site", r["site"], r["at"], r["title"], _jo(how, r["tag"], r["site"]), r["url"], v.why))
        elif free is not None and v.why != "not":
            free.setdefault(r["site"], []).append(r["at"])
    return out


def site_list(conn):
    """납품 사이트마다 한 줄 `[{"site","n","last","cid"}]`, 이름 차례. `cid` 는 지금 고객(없으면 0)이다. 납품 기록이 없는 관제소면 빈 목록이고,
    못 읽으면 제공자의 `RuntimeError` 가 그대로 난다."""
    prov, book, at = plugin_registry.PROVIDERS.get("deliveries"), customer.book(conn), collections.defaultdict(list)
    for r in prov.rows() if prov else ():
        at[r["site"]].append(r["at"])
    return [{"site": s, "n": len(days), "last": max(days, key=readable), "cid": book.of("site", s, s).customer_id} for s, days in sorted(at.items())]


def gather(conn, cid, now=None):
    """고객 화면이 그리는 값 전부. 없는 고객이면 None. 바깥 망에 가지 않는다.

    - `customer` 는 `{"id","name","aliases"}`, `names` 는 모으는 이름들, `dropped` 는 뺀 기록(`customer.dropped` 의 줄에 `at`
      을 더했다 — 읽어 둔 회의록과 메일의 때이고 모르면 빈 글), `event` 는 다가오는 일정이나 None.
    - `open` 은 안 끝난 것 — 열린 이슈(`kind` 는 issue, 칸은 `open_issues` 와 `url`)가 먼저, 골라 둔 할 일(`kind` 는 todo, 칸은 `story_todos`)이
      뒤다. 이슈가 된 할 일은 그 이슈 줄 하나로 선다. 사람이 보관한 이슈처럼 이슈 줄이 안 서는 것만 할 일 줄로 남는다.
    - `unknown` 은 정리가 끝난 가장 최근 회의록에서 끝났는지 적히지 않은 할 일, `reply` 는 답하지 않은 메일(제공자의 줄 그대로)이다.
    - `log` 는 지난 기록, 새것부터 `{"kind","key","at","title","meta","url","out","why","hit"}`. `kind` 는 meeting·issue·mail·site, `key` 는 `customer_fix` 의
      열쇠라 납품은 사이트 이름이고 여러 줄이 같다. `meta` 는 꼬리 글, `out` 은 관제소 밖 주소인가, `hit` 는 제목에서 걸린 이름(제목으로 모았을 때만), `why` 는 모은 까닭(`Verdict.why`,
      이슈는 `IssueBook.of`)이다. 메일 줄은 `mine`(내가 보냄)·`own`(우리 회사 사람)을 더 든다. 때가 적히지 않은 회의록은 `at` 이 빈 글이고
      맨 뒤에 선다.
    - `more_from` 은 상한에 닿은 메일의 첫 날(아니면 빈 글), `projects` 는 `{"key","name","state","next": {"label","due"} 또는 None}`, `sites` 는
      이 고객의 사이트 `{"site","n","last"}`, `run_min`·`rows` 는 화면이 묶는 수(`fold_runs` 에 넘긴다)와 처음에 보일 줄 수의 설정이다.
    - `mail` 은 `{"state","at","err","stale"}`. `state` 는 `off`(메일을 안 켰다)·`none`(아직 안 받았다)·`ok`·`fail`(못 받았다. 먼저 받은 줄은 `at` 까지의
      것으로 함께 선다)이다. 받은 뒤 이름이 바뀌었거나 날 수가 늘었으면 그때는 지금 찾는 것의 것이 아니라 `at` 과 `more_from` 이 빈 글이고,
      `state` 는 `none`(지금 것을 받다가 졌으면 `fail`)이다. 줄은 지금의 이름표로 가려 그대로 선다.
    - `fails` 는 못 읽은 종류마다 사람이 읽을 까닭을 종류별로 든다(`FAILS` 의 종류). 회의록을 못 읽으면 회의록만으로 고객이 정해지는 이슈도 안 선다."""
    now = now or tracker._now()
    book = customer.book(conn)
    who = _one(book, cid)
    if who is None:
        return None
    got, held, notes = _collect(conn, book, [cid], now)
    fails = got[cid]["fails"]
    coming = plugin_registry.PROVIDERS.get("customer_event")
    projects = _read(fails, "project", lambda: _projects(conn, book, cid, now), [])
    mail = _mail_state(conn, who, held, fails.get("mail", ""), now)
    inside = {p for m in notes for p in m.get("parts") or ()}      # 합친 회의록이 뺀 표시를 이어받아 저만 서면 된다(이슈 #20811)
    when = {"meeting": {m["id"]: m["at"] for m in notes}, "mail": {r.get("key"): r.get("at") for r in ((held or {}).get(cid) or {"rows": []})["rows"]}}
    return {"customer": who, "names": _names(who), **got[cid],
            "dropped": [{**d, "at": when.get(d["kind"], {}).get(d["key"]) or ""} for d in customer.dropped(conn).get(cid, [])
                        if d["kind"] != "meeting" or d["key"] not in inside],
            "event": _read(fails, "event", lambda: coming.next(cid, conn), None) if coming else None,
            "projects": projects,
            "more_from": held[cid]["since"] if mail["at"] else "",
            "run_min": defaults.get(conn, "customer.run_min"), "rows": defaults.get(conn, "customer.rows"),
            "mail": mail, "fails": fails}


def _projects(conn, book, cid, now):
    out = []
    for r in tracker.project_list(conn):
        if customer.project_of(book, r).customer_id == cid:
            coming = next((m for m in tracker.milestones(conn, r["id"]) if m["due"] >= now[:10]), None)
            out.append({"key": r["key"], "name": r["name"], "state": r["state"],
                        "next": {k: coming[k] for k in ("label", "due")} if coming else None})
    return out


def fold_runs(rows, run_min):
    """사이에 다른 기록이 끼지 않은 닫은 이슈 `run_min` 건부터 한 줄 `{"kind": "run","at","until","n","rows"}` 로 묶는다. `at` 은 가장 새것,
    `until` 은 가장 옛것의 때다. 둘보다 작은 수는 묶지 않는다는 뜻이다."""
    out, i = [], 0
    while i < len(rows):
        j = i
        while j < len(rows) and rows[j]["kind"] == "issue":
            j += 1
        if run_min >= 2 and j - i >= run_min:
            out.append({"kind": "run", "at": rows[i]["at"], "until": rows[j - 1]["at"], "n": j - i, "rows": rows[i:j]})
        else:
            j = max(j, i + 1)
            out += rows[i:j]
        i = j
    return out


# ── 목록의 수 ───────────────────────────────────────────────────────────

def tally(got):
    """카드, 목록, 검색이 함께 쓰는 수. `last` 는 가장 새 기록 `{"kind","at","mine","own"}` 이나 None 이고, `mine`·`own` 은 메일일 때만 참이 된다."""
    last = got["log"][0] if got["log"] else None
    return {"open": len(got["open"]), "unknown": len(got["unknown"]),
            "last": {"kind": last["kind"], "at": last["at"], "mine": last.get("mine", False), "own": last.get("own", False)} if last else None}


def overview(conn, now=None, cids=None, free=None):
    """모든 고객(`cids` 를 주면 그 고객만) `[{"id","name","aliases","open","unknown","last","mail","fails"}]`, 마지막 기록이 새것부터. 때를 못
    읽는 기록뿐인 고객은 그 뒤, 기록이 없는 고객은 맨 뒤이고 같은 때끼리는 이름 차례다. 고객이 없으면 아무것도 안 읽는다. `free` 사전을 주면
    납품을 한 번만 읽고 고객 없는 사이트를 담는다(`_sites`). 메일은 받아 둔 것만 본다. `mail` 은 `gather` 의 `mail.state` 다. `fails` 는 못 읽었거나 못 받은 종류들이다 — 그때의 수는 「없다」가 아니라 모르는
    것이다. 회의록 장 하나가 깨지면 모든 고객에게서 회의록이 빠진다(한 번에 읽는다)."""
    now = now or tracker._now()
    book = customer.book(conn)
    everyone = [c for c in book.all() if cids is None or c["id"] in cids]
    if not everyone:
        return []
    got, held, _notes = _collect(conn, book, [c["id"] for c in everyone], now, free)
    rows = []
    for c in everyone:
        fails = got[c["id"]]["fails"]
        state = _mail_state(conn, c, held, fails.get("mail", ""), now)["state"]
        if state == "fail":
            fails.setdefault("mail", "")
        rows.append({**c, **tally(got[c["id"]]), "mail": state, "fails": list(fails)})
    return sorted(rows, key=lambda r: (r["last"] is not None, readable(r["last"]["at"]) if r["last"] else ""), reverse=True)


# ── 메일 ───────────────────────────────────────────────────────────────

def _one(book, cid):
    return next((c for c in book.all() if c["id"] == cid), None)


def _names(who):
    return [who["name"], *who["aliases"]]


def _mail_on():
    box = plugin_registry.PROVIDERS.get("customer_mail")
    return bool(box and box.available())


def has_mail():
    """메일을 켠 관제소인가. 못 읽으면 아니라고 본다."""
    return _read({}, "mail", _mail_on, False)


def _held(conn, cids):
    """`({고객 id: 받아 둔 메일}, {답할 것이 없다고 한 대화: 그때의 마지막 글 때})`."""
    held = {r["customer_id"]: {**dict(r), "rows": json.loads(r["rows"])} for r in conn.execute("SELECT * FROM customer_mail")
            if r["customer_id"] in cids}
    return held, dict(conn.execute("SELECT thread, last_at FROM customer_mail_quiet").fetchall())


def _said(who):
    """받은 메일에 적어 두는 이름들의 꼴."""
    return json.dumps(_names(who), ensure_ascii=False)


def _stale(conn, who, mail, now):
    return (mail is None or bool(mail["err"]) or mail["at"] <= _shift(now, minutes=-MAIL_FRESH_MIN)
            or mail["names"] != _said(who) or mail["days"] != defaults.get(conn, "customer.mail_days"))


def _mail_state(conn, who, held, broke, now):
    if broke:
        return {"state": "fail", "at": "", "err": broke, "stale": False}
    if held is None:
        return {"state": "off", "at": "", "err": "", "stale": False}
    mail = held.get(who["id"])
    if mail is None or mail["names"] != _said(who) or mail["days"] < defaults.get(conn, "customer.mail_days"):
        return {"state": "none", "at": "", "err": "", "stale": True}
    return {"state": "fail" if mail["err"] else "ok", "at": mail["at"], "err": mail["err"], "stale": _stale(conn, who, mail, now)}


def mail_stale(conn, cid, now=None):
    """새로 받아야 하나 — 처음이거나, 받은 지 30분이 지났거나, 이름이나 날 수가 바뀌었거나, 앞에 못 받았다."""
    who = _one(customer.book(conn), cid)
    return bool(who and has_mail() and _stale(conn, who, _held(conn, {cid})[0].get(cid), now or tracker._now()))


def mail_fetch(conn, cid, now=None):
    """메일을 받아 적는다. 몇 초 걸린다. 못 받으면 까닭만 적고 먼저 받은 줄과 그때는 남긴다 — 다만 그 뒤 이름이 바뀌었거나 날 수가 늘었으면
    옛 때와 범위는 지운다. 받는 사이 이름이 바뀌거나 고객이 없어지면 버린다 — 앞 이름으로 받은 줄이 새 이름의 것으로 서지 않게. 먼저 시작해
    늦게 끝난 것은 더 새것을 덮지 않는다."""
    now = now or tracker._now()
    who = _one(customer.book(conn), cid)
    if who is None or not has_mail():
        return
    names, days = _said(who), defaults.get(conn, "customer.mail_days")
    before = conn.execute("SELECT at FROM customer_mail WHERE customer_id=?", (cid,)).fetchone()
    rows, since, err = "[]", "", ""
    try:
        got = plugin_registry.PROVIDERS["customer_mail"].fetch(_names(who), days, MAIL_LIMIT)
        rows = json.dumps(got["rows"], ensure_ascii=False)
        since = min((r["at"] for r in got["rows"] if readable(r["at"])), default="")[:10] if got["full"] else ""
    except Exception as e:  # noqa: BLE001 — 메일만 바깥 망에 기댄다. 못 받아도 나머지로 화면이 선다
        print(f"[customer_log] mail: {type(e).__name__}", file=sys.stderr)
        # 제공자가 사람에게 한 말(`RuntimeError`)만 싣는다. 다른 예외의 글은 검색한 이름이나 경로를 담는다
        err = type(e) is RuntimeError and str(e) or MAIL_BROKE
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        after = _one(customer.book(conn), cid)
        if after is None or _names(after) != _names(who):
            return
        if err:                                         # 그새 다른 창이 받아 적었으면(때가 다르다) 그것이 남는다
            keep = "names=excluded.names AND days>=excluded.days"      # 먼저 받은 것의 범위가 지금 찾는 것을 담는다
            conn.execute("INSERT INTO customer_mail(customer_id, names, days, err) VALUES(?,?,?,?) "
                         "ON CONFLICT(customer_id) DO UPDATE SET err=excluded.err, names=excluded.names, "
                         f"days=CASE WHEN {keep} THEN days ELSE excluded.days END, at=CASE WHEN {keep} THEN at ELSE '' END, "
                         f"since=CASE WHEN {keep} THEN since ELSE '' END WHERE at=?",
                         (cid, names, days, err, before["at"] if before else ""))
        else:
            conn.execute("INSERT INTO customer_mail(customer_id, rows, names, days, since, at) VALUES(?,?,?,?,?,?) "
                         "ON CONFLICT(customer_id) DO UPDATE SET rows=excluded.rows, names=excluded.names, days=excluded.days, "
                         "since=excluded.since, at=excluded.at, err='' WHERE at<=excluded.at",
                         (cid, rows, names, days, since, now))


def quiet(conn, thread, last_at):
    """「답할 것이 없다」 — `last_at` 은 그 대화의 마지막 글 때다. 상대가 또 쓰면 때가 달라져 다시 선다."""
    with conn:
        conn.execute("INSERT OR REPLACE INTO customer_mail_quiet(thread, last_at, at) VALUES(?,?,?)", (thread, last_at, tracker._now()))


def unquiet(conn, thread, last_at):
    """`last_at` 의 글에 적은 것만 지우고, 지웠으면 True."""
    with conn:
        return conn.execute("DELETE FROM customer_mail_quiet WHERE thread=? AND last_at=?", (thread, last_at)).rowcount > 0
