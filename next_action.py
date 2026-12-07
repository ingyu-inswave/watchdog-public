"""다음 할 일(이슈 #1327, 시안 `specs/2026-10-27-next-action-mockups/decisions.md`) — 이슈 하나에서 사람이 지금 손대야
넘어가는 일(갈래)과 그 자리 동작을 정한다.

갈래는 다섯이고 순서가 곧 우선순위다: 머지 실패 → 멈춤 → 답 기다림 → 계정 → 안 본 리포트(#2349 결정 2349.2 의 3 — 옛
차례는 #1327 결정 5 의 답 기다림 → 머지 실패 → 멈춤). 「지금」 화면은 그 앞뒤에 경고·승인 대기를 끼운 판정 차례
`LANES` 를 쓰고(판단 72), 그 두 갈래 후보는 지금 화면 재료(`now_facts`)만 만든다. 판정은 **한 곳**
`decide(hits)` 다 — 「지금」의 다음 할 일 카드(`card`), 이슈 상세 머리 한 줄(`for_issue`), 그리고 2라운드의 알림 이슈별
묶음 머리가 같은 함수를 부른다(결정 26). 한 이슈는 한 행이고, 앞선 갈래에 서며 뒤 갈래 이름은 「그 밖에 …」다(결정 29).

후보(hit)는 이 모듈이 모은다(`collect`).
- 답 기다림·멈춤: 작업 흐름 행의 `now` 칸(`now_model.build` — 세션 목록이 필요하다, 모르면 「세는 중」)
- 머지 실패: `merge_queue.open_failures`(결정 8) — DB 와 로컬 git 만 본다
- 계정: 조각 자리 `now.next`(개인 계정 플러그인이 재로그인 계정을 낸다 — 핵심은 플러그인을 import 하지 않는다, 결정 31)
- 안 본 리포트: 최근 24시간 안의 이슈별 최신 리포트 가운데 그 뒤로 사람이 그 이슈를 연 적 없는 것(결정 6) —
  열람 시각은 `issue_seen`(`record_view`·「봤음」 `mark_seen`)

여기서는 HTML 을 만들지 않는다 — 그림은 `next_view`."""
import datetime as dt
import re

import flow
import merge_queue
import now_model
import plugin_registry
import sessionlist as sl
import tracker

ORDER = ("fail", "stall", "ask", "acct", "rep")
NAMES = {"ask": "답 기다림", "fail": "머지 실패", "stall": "멈춤", "acct": "계정", "rep": "안 본 리포트",
         "warn": "경고", "appr": "승인 대기"}
# 판정 차례(#2349 판단 72) — 경고 · 머지 실패 · 멈춤 · 답 기다림 · 승인 대기 · 계정 · 리포트. 경고·승인 대기 후보는
# `now_facts` 만 만든다 — `collect` 만 부르는 쪽(할 일·알림 묶음·이슈 머리 줄)의 카드 갈래는 `ORDER` 그대로다(`card`).
LANES = ("warn",) + ORDER[:3] + ("appr",) + ORDER[3:]
SESSION_KINDS = ("ask", "stall")        # 세션 목록이 있어야 아는 갈래(결정 21) — 모르면 「세는 중」
PER_KIND = 3                            # 갈래마다 처음 보이는 행 수(결정 9)
REPORT_HOURS = 24                       # 안 본 리포트 창(결정 6)
FRAG_SLOT = "now.next"                  # 계정 갈래를 받는 조각 자리 — fn() -> [{"name", "href", "why", "p5", "p7", "switch_href"}]
ACCT_WHY = ("relogin", "limit")         # 계정 행의 까닭 — 재로그인 | 5시간·7일 80% 문턱(모르는 값은 재로그인)

# 2라운드(알림 이슈별 묶음)가 알림 종류를 갈래로 접는 표(결정 26 「2라운드로 넘길 말」). 멈춤·계정은 알림이 아니라
# 상태에서 정하므로 없다. 묶음 머리 동작은 이 표가 아니라 `decide` 가 지금 상태로 정한다.
NOTIFICATION_KIND = {"decision": "ask", "report_ask": "ask", "blocked": "ask", "merge_fail": "fail",
                     "report_done": "rep", "session_end": "rep", "chain_done": "rep"}

# 세션 물음 종류 → 갈래 행의 이름(흐름 `_WAIT_TEXT` 와 같은 낱말, 「물음」만 세션 물음으로 — 결정 30 시안)
_ASK_WORD = {"card": "질문 카드", "perm": sl.PERM_WORD, "ask": "세션 물음", "held": "글 승인 기다림",
             "limit": "계정 한도로 멈춤", "blocked": "막힘", "stopped": "세션 물음 · 세움"}
_SENT_RE = re.compile(r"(.+?[.!?。？！])(\s|$)")
_SINCE_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
DETAIL_CUT = 120


# ── 판정 하나 ───────────────────────────────────────────────────────────────

def decide(hits):
    """이슈 하나의 후보들 → 앞선 갈래 하나와 그 동작, 그리고 「그 밖에」 이름들. 후보가 없으면 None.

    hits: 같은 이슈의 후보 dict 목록(순서 무관) — 칸은 `kind`(LANES 의 하나)와 갈래별 재료(`collect`·`now_facts` 가 짓는다).
    반환: `{"kind", "name", "hit", "action": {"kind", "label"}, "also": [이름…], "kinds": [갈래…]}`. `kinds` 는 이 이슈에
    걸린 갈래 전부(LANES 순) — 행이 어느 갈래에 서든 머지 실패 수는 이것으로 센다(`merge_fail_count`). `also` 는 앞선 후보가 스스로 단
    덧말(세션 물음과 결정이 함께면 「결정 N건」, B8) 뒤에 나머지 갈래 이름을 LANES 순으로 한 번씩 잇는다. 경고·승인 대기 후보가
    없으면 LANES 순은 곧 ORDER 순이다.
    동작 이름은 흐름의 `ACTION_LABEL` 과 같은 말이다(결정 25·26).

    `late` 를 단 멈춤 후보(`stall_hit` — 사슬 갈래만으로 선 멈춤, 이슈 #20018)는 안 본 리포트 뒤다 — 결과를 읽고 나서 띄우거나
    닫는다."""
    hs = sorted((h for h in hits or () if h.get("kind") in NAMES),
                key=lambda h: len(LANES) if h.get("late") else LANES.index(h["kind"]))
    if not hs:
        return None
    top = hs[0]
    also = list(top.get("also") or ())
    for h in hs[1:]:
        name = NAMES[h["kind"]]
        if h["kind"] != top["kind"] and name not in also:
            also.append(name)
    kinds = [k for k in LANES if any(h["kind"] == k for h in hs)]
    return {"kind": top["kind"], "name": NAMES[top["kind"]], "hit": top, "action": _action(top), "also": also,
            "kinds": kinds}


def launch_word(r):
    """멈춤 행의 띄우는 동작 이름 — 머리 줄과 같은 말이다(`diagnose._fix_launch`). 돈 회차가 있으면 「다시 띄우기」, 없으면 「띄우기」."""
    return flow.ACTION_LABEL["relaunch" if r.get("rerun") or (r.get("stall") or "none") != "none" else "launch"]


def _action(h):
    k = h["kind"]
    if k == "ask":
        act = h.get("act") or "reply"
        return {"kind": act, "label": flow.ACTION_LABEL.get(act, "답하기")}
    if k == "fail":
        return {"kind": "retry", "label": flow.ACTION_LABEL["retry"]}
    if k == "stall":
        t = (h.get("row") or {}).get("turn") or {}
        if flow.closing(t.get("kind"), t.get("code")):
            return {"kind": "open", "label": flow.ACTION_LABEL["open"]}
        return {"kind": "resume", "label": launch_word(h.get("row") or {})}
    if k == "acct":
        return {"kind": "account", "label": "계정 화면"}
    if k == "warn":
        return {"kind": "open", "label": "그 화면 열기"}
    if k == "appr":
        return {"kind": "approve", "label": "머지 승인"}
    return {"kind": "report", "label": "리포트 열기"}


# ── 후보 모으기 ─────────────────────────────────────────────────────────────

def _minutes(at, now):
    d = sl.kst(at)
    if d is None or now is None:
        return None
    try:
        return max(0, int((now - d).total_seconds() // 60))
    except TypeError:
        return None


def age_text(m):
    """「N분째」 — 모르면 빈 글."""
    return "" if m is None else sl.dur_text(m) + "째"


def reader(conn, user=None):
    """열람을 적고 세는 사람 id — 개인 사람 하나, 없으면 None. 알림 읽음(`notify._reader`)과 같은 규칙이다(B3)."""
    import people
    me = people.personal_user(conn)
    return me["id"] if me else None


def _first_sentence(text):
    t = " ".join((text or "").split())
    if not t:
        return ""
    m = _SENT_RE.match(t)
    return (m.group(1) if m else t)[:DETAIL_CUT * 2]


def _transcript_rows(sid):
    import transcript
    if not sid:
        return []
    path = transcript.path_for(sid)
    if path:
        return transcript.tail_rows(path)
    return []


def asked_text(conn, r, act, word):
    """답 기다림 행의 「물은 말」(결정 30) — 결정은 첫 열린 결정 제목(여럿이면 「외 N건」), 질문 카드는 열린
    AskUserQuestion 의 첫 물음, 물음은 마지막 assistant 글의 첫 문장, 권한 요청은 명령 한 줄, 막힘은 세션이 남긴 상태
    한 줄. 못 읽으면 빈 글(줄째 없다)."""
    if act == "answer":
        iid = (r.get("action") or {}).get("dec_iid") or r.get("iid")
        decs = pending_decisions(conn, iid)
        if not decs:
            return ""
        more = f" 외 {len(decs) - 1}건" if len(decs) > 1 else ""
        return f"{decs[0]['title']}{more}"
    sess = r.get("session") or {}
    kind = r.get("kind") or ""
    if kind == "blocked":
        return (sess.get("detail") or "").strip()[:DETAIL_CUT * 2]
    if kind in ("held", "limit"):
        return ""
    if kind == "perm" and (sess.get("perm") or {}).get("line"):
        return sess["perm"]["line"]
    try:
        import transcript
        rows = _transcript_rows(sess.get("sid") or "")
        if not rows:
            return ""
        if kind == "card":
            return transcript.card_question(rows)
        if kind == "perm":
            t = transcript._open_tool(rows)          # 등록부만 아는 요청 — 부모 기록에 열린 도구가 없으면(subagent) 모른다
            if not t:
                return ""
            gist = transcript.tool_gist(t[0], t[1])
            return gist if t[0] == "Bash" and gist else f"{t[0]} {gist}".strip()
        last = next((x for x in reversed(rows) if transcript._wanted(x) and x.get("type") == "assistant"
                     and any(s.strip() for s in transcript._texts(x))), None)
        return _first_sentence("\n".join(transcript._texts(last))) if last else ""
    except Exception:  # noqa: BLE001 — 물은 말 한 줄이 카드를 죽이면 안 된다
        return ""


def pending_decisions(conn, iid):
    """이슈의 열린 결정 중 밀어 두지 않은 것(이슈 #1936 밀어두기) — 답하기 행의 수·물은 말·기다린 시간의 재료."""
    if iid is None:
        return []
    return [d for d in tracker.decisions(conn, iid, state="open") if not d["deferred_at"]]


def ask_hit(conn, r, now):
    """흐름의 답 기다림 행(`now == "ask"`) → 후보. 답하기 행인데 열린 결정이 모두 밀어 둔 것이면 None — 밀어 둔
    결정은 「다음 할 일」 맨 위에 서지 않고 할 일 화면의 「밀어 둔 결정 N건」 끝 줄로 간다. 흐름 행 자체(작업 흐름
    화면·이슈 목록 알약)는 종전대로 밀어 둔 결정도 센다. 열린 결정도 흐름 행의 결정 수도 0 이면 None — 세션 행이
    「결정 대기」로 남은 10초 동안 답한 결정이 되살아나지 않게(이슈 #20004)."""
    a = r.get("action") or {}
    act = a.get("kind") or "reply"
    dc = int(r.get("decisions") or 0)
    if act == "answer":
        iid = a.get("dec_iid") or r.get("iid")
        decs = pending_decisions(conn, iid)
        if iid is not None and not decs and tracker.decisions(conn, iid, state="open"):
            return None
        if not decs and not dc:
            return None
        word = f"결정 {len(decs) or dc}건"
        wait = _minutes(min((d["created"] for d in decs), default=""), now) if decs else r.get("wait_min")
    else:
        word = _ASK_WORD.get(r.get("kind") or "", "세션 물음")
        wait = r.get("wait_min")
    also = [f"결정 {dc}건"] if act != "answer" and dc else []
    return {"kind": "ask", "iid": r.get("iid"), "title": r.get("title") or "", "free": bool(r.get("free")),
            "bg": a.get("bg") or "", "bg8": r.get("bg8") or "", "act": act, "dec_iid": a.get("dec_iid"),
            "href": a.get("href") or "",
            "word": word, "wait_min": wait, "q": asked_text(conn, r, act, word), "also": also, "row": r}


def stall_hit(r):
    return {"kind": "stall", "iid": r.get("iid"), "title": r.get("title") or "", "wait_min": r.get("stall_min"),
            "late": bool(r.get("stall_late")), "row": r}


def fail_hit(req, issue, now):
    detail = ((req.get("detail") or "").strip().splitlines() or [""])[0][:DETAIL_CUT]
    return {"kind": "fail", "iid": req["issue_id"], "title": (issue or {}).get("title") or "",
            "closed": (issue or {}).get("state") == "done", "rid": req["id"], "repo": req.get("repo") or "",
            "repo_label": merge_queue._repo_label(merge_queue._repo_of(req)), "base": req.get("base") or "",
            "branch": req.get("branch") or "", "at": req.get("updated") or req.get("created") or "",
            "detail": detail, "wait_min": _minutes(req.get("updated") or req.get("created"), now),
            # 재시도 확인 글이 「아직 안 들었다」를 말해도 되나(결정 33) — 못 쟀으면 None(`branch_in_base` 기억에서 읽는다)
            "in_base": merge_queue.branch_in_base(req)}


def rep_hit(rep):
    return {"kind": "rep", "iid": rep["issue_id"], "title": rep.get("title_issue") or "", "rid": rep["id"],
            "rtitle": rep.get("title") or "", "verdict": rep.get("verdict") or "", "at": rep.get("created") or "",
            "closed": rep.get("state") == "done"}


def _pct(v):
    """조각의 쓴 비율 값 → 정수 또는 None(못 읽으면)."""
    if isinstance(v, bool):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def account_hits():
    """조각 자리 `now.next` 의 계정 행 — 플러그인 하나가 터지면 그 조각만 빠진다(`fragment_results`).

    조각 계약(#2349 Task 3): `{"name", "href", "why": "relogin"|"limit", "p5", "p7", "switch_href"}`. `why` 가 없거나
    모르는 값이면 재로그인이다. `p5`·`p7` 은 5시간·7일 쓴 비율(정수, 모르면 None), `switch_href` 는 계정 전환 확인
    주소(날 경로 — `&` 가 든다, 그리는 쪽이 `ui.base()` 를 붙이고 이스케이프한다) 또는 빈 글."""
    out = []
    for got in plugin_registry.fragment_results(FRAG_SLOT):
        for a in got or ():
            if isinstance(a, dict) and a.get("name"):
                why = a.get("why")
                out.append({"kind": "acct", "iid": None, "name": str(a["name"]),
                            "href": str(a.get("href") or "/infra/claude"),
                            "why": why if why in ACCT_WHY else "relogin",
                            "p5": _pct(a.get("p5")), "p7": _pct(a.get("p7")),
                            "switch_href": str(a.get("switch_href") or "")})
    return sorted(out, key=lambda h: h["name"])


def warn_hits(problems):
    """「지금」 경고 갈래 후보 — `now_model.side` 의 `problems`([(글, 갈 곳)]) 를 들어온 차례 그대로."""
    return [{"kind": "warn", "iid": None, "text": str(t), "href": str(h or ""), "seq": i}
            for i, (t, h) in enumerate(problems or ())]


def appr_hits(conn, now):
    """「지금」 승인 대기 갈래 후보 — `waiting` 머지 요청 하나에 하나. 행이 지워진 이슈의 요청은 뺀다
    (`merge_fail_hits` 와 같은 규칙)."""
    reqs = tracker.merge_reqs(conn, "waiting")
    issues = _titles(conn, (r["issue_id"] for r in reqs if r.get("issue_id") is not None))
    out = []
    for req in reqs:
        issue = issues.get(req.get("issue_id"))
        if issue is None:
            continue
        out.append({"kind": "appr", "iid": req["issue_id"], "title": issue.get("title") or "", "rid": req["id"],
                    "repo_label": merge_queue._repo_label(merge_queue._repo_of(req)), "at": req.get("created") or "",
                    "wait_min": _minutes(req.get("created"), now)})
    return out


def _titles(conn, ids):
    ids = sorted({int(i) for i in ids})
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {r["id"]: dict(r) for r in conn.execute(
        f"SELECT id, title, state FROM issue_task WHERE id IN ({marks})", ids)}


def merge_fail_hits(conn, now, *, iid=None, rows=None):
    """머지 실패 후보 — 이슈마다 가장 늦은 실패 하나. 행이 지워진 이슈의 요청은 뺀다."""
    reqs = rows if rows is not None else tracker.merge_reqs(conn)
    fails = merge_queue.open_failures(reqs)
    if iid is not None:
        fails = [f for f in fails if f["issue_id"] == int(iid)]
    latest = {}
    for f in fails:
        if f["issue_id"] not in latest or f["id"] > latest[f["issue_id"]]["id"]:
            latest[f["issue_id"]] = f
    issues = _titles(conn, latest)
    return [fail_hit(f, issues[i], now) for i, f in latest.items() if i in issues]


def merge_fail_count(decided):
    """머지 실패 수 — 풀리지 않은 머지 실패(`merge_fail_hits`)가 걸린 이슈 수. 행이 앞선 갈래(답 기다림 등)에 서도
    센다(리뷰 결정 — 신호 띠 「실패 N건」과 카드 「머지 실패 N」이 같은 모집단을 센다). decided: `decide` 결과들."""
    return sum(1 for d in decided if d is not None and "fail" in (d.get("kinds") or ()))


def merge_fail_issues(conn, now):
    """신호 띠 머지 칸의 「실패 N건」 — 카드와 같은 후보(`merge_fail_hits`)를 같은 셈(`merge_fail_count`)으로 센다."""
    return merge_fail_count(decide([h]) for h in merge_fail_hits(conn, now))


def report_hits(conn, now, user_id, *, iid=None, seen_override=None):
    since = (now - dt.timedelta(hours=REPORT_HOURS)).strftime("%Y-%m-%dT%H:%M:%S")
    return [rep_hit(r) for r in tracker.unseen_reports(conn, user_id, since, iid=iid, seen_override=seen_override)]


def collect(conn, *, now=None, viewer=None, user=None):
    """「지금」 카드의 재료 — `{"hits": {iid: [후보]}, "loose": [이슈 없는 후보], "sess", "at", "note"}`.
    `sess` 가 "ok" 가 아니면 답 기다림·멈춤 후보는 없다(세션 상태를 모른다 — 카드가 「세는 중」으로 그린다)."""
    m = now_model.build(conn, now=now, viewer=viewer)
    at = m["at"]
    hits, loose = {}, []
    for r in m.get("ask") or ():
        h = ask_hit(conn, r, at)
        if h is None:
            continue
        (loose if h["iid"] is None else hits.setdefault(h["iid"], [])).append(h)
    for r in m.get("stall") or ():
        if r.get("iid") is not None:
            hits.setdefault(r["iid"], []).append(stall_hit(r))
    for h in merge_fail_hits(conn, at):
        hits.setdefault(h["iid"], []).append(h)
    for h in report_hits(conn, at, reader(conn, user if user is not None else viewer)):
        hits.setdefault(h["iid"], []).append(h)
    loose += account_hits()
    return {"hits": hits, "loose": loose, "sess": m.get("sess") or "ok", "at": at, "note": m.get("note") or ""}


def now_facts(conn, *, now=None, viewer=None, user=None, problems=()):
    """「지금」 손댈 것의 재료 — `collect` 에 승인 대기(이슈별 `hits`)와 경고(`loose`)를 더하고 `lanes=LANES` 를 단다.
    `card(now_facts(...))` 만 경고·승인 대기 갈래를 낸다(R1)."""
    facts = collect(conn, now=now, viewer=viewer, user=user)
    for h in appr_hits(conn, facts["at"]):
        facts["hits"].setdefault(h["iid"], []).append(h)
    facts["loose"] = warn_hits(problems) + facts["loose"]
    facts["lanes"] = LANES
    return facts


def _sort(k, entries):
    """갈래 안 정렬(B8) — 답 기다림은 오래 기다린 것 먼저, 멈춤은 최근에 멈춘 것 먼저(이슈 #20018 판단 16 — 둘 다 모르는 시각은
    맨 뒤), 머지 실패는 오래된 실패 먼저,
    계정은 이름 순, 안 본 리포트는 새것 먼저. 경고는 들어온 차례, 승인 대기는 오래된 것 먼저(#2349 판단 72)."""
    if k == "warn":
        entries.sort(key=lambda e: e["hit"].get("seq") or 0)
    elif k == "appr":
        entries.sort(key=lambda e: e["hit"].get("at") or "")
    elif k in ("ask", "stall"):
        sign = -1 if k == "ask" else 1
        entries.sort(key=lambda e: (e["hit"].get("wait_min") is None, sign * (e["hit"].get("wait_min") or 0)))
    elif k == "fail":
        entries.sort(key=lambda e: e["hit"].get("at") or "")
    elif k == "acct":
        entries.sort(key=lambda e: e["hit"].get("name") or "")
    else:
        entries.sort(key=lambda e: (e["hit"].get("at") or "", e["hit"].get("rid") or 0), reverse=True)


def card(facts):
    """카드 재료 — `{"rows": {갈래: [decide 결과]}, "counts": {갈래: 수 또는 None}, "sess", "at", "note"}`.
    한 이슈는 한 행(결정 29)이고 갈래 수도 행으로 센다 — 머지 실패만은 행이 선 갈래와 무관하게 실패가 걸린 이슈 수다
    (`merge_fail_count`, 신호 띠와 같은 수). 세션 갈래는 세션 상태를 모르면 수가 None 이다.

    갈래 열쇠는 `facts["lanes"]`(없으면 `ORDER`) — `now_facts` 만 `LANES` 를 달아 경고·승인 대기 갈래가 선다. `collect`
    재료에 그 후보가 섞여 들어와도 갈래가 없으니 버린다(R1)."""
    lanes = tuple(facts.get("lanes") or ORDER)
    rows = {k: [] for k in lanes}
    for iid, hs in facts["hits"].items():
        d = decide([h for h in hs if h.get("kind") in lanes])
        if d is not None:
            d["iid"] = iid
            rows[d["kind"]].append(d)
    for h in facts["loose"]:
        if h.get("kind") not in lanes:
            continue
        d = decide([h])
        d["iid"] = None
        rows[d["kind"]].append(d)
    for k in lanes:
        _sort(k, rows[k])
    known = facts["sess"] == "ok"
    counts = {k: (len(rows[k]) if known or k not in SESSION_KINDS else None) for k in lanes}
    counts["fail"] = merge_fail_count(d for k in lanes for d in rows[k])
    return {"rows": rows, "counts": counts, "sess": facts["sess"], "at": facts["at"], "note": facts["note"]}


def ask_count_known(card_m):
    """신호 띠 「결정」 칸이 읽는 답 기다림 행 수 — 세션 상태를 모르면 None(결정 27)."""
    return card_m["counts"].get("ask")


# ── 이슈 하나(상세 머리 한 줄) ────────────────────────────────────────────────

def valid_since(s):
    """조각 주소의 `seen` 값 — 시각 꼴만 받는다(그 밖은 None)."""
    return s if isinstance(s, str) and _SINCE_RE.fullmatch(s) else None


def for_issue(conn, iid, *, now=None, viewer=None, user=None, seen_override=None, probe=None):
    """상세 머리 한 줄의 재료 — `{"next": decide 결과 또는 None, "sess", "issue", "run": 산 세션 행 또는 None,
    "row": 흐름 행 또는 None, "seen": 지금 열람 시각}`. 이 쪽의 열람을 적기 **전에** 부른다(B5 — 착지한 그 화면에는 「리포트 열기」가 선다).
    seen_override: 조각이 다시 그릴 때 쓰는 「이 쪽을 열기 전」 열람 시각(빈 글이면 연 적 없음).
    probe: 부르는 화면의 워크트리 조회 한 벌(`flow.one`)."""
    issue = tracker.get(conn, iid)
    if issue is None:
        return None
    (_srows, _notes, _hidden), stale = sl._assembled(False, now, wait=False)
    sess = sl.list_state(stale) if now is None else "ok"
    at = now or dt.datetime.now()
    who = reader(conn, user if user is not None else viewer)
    hits, run, row = [], None, None
    if sess == "ok":
        row = flow.one(conn, iid, now=now, viewer=viewer, probe=probe)
        if row is not None:
            if row.get("now") == "ask":
                hits += [h for h in (ask_hit(conn, row, at),) if h is not None]
            elif row.get("now") == "stall" and not row.get("stall_late"):
                # 사슬 갈래만으로 선 멈춤은 머리 줄이 이 이슈 자신의 갈래로 따로 그린다(`next_view.launch_ctx`) — 여기 실으면
                # 닫힌 구성원의 상세에도 열린 구성원의 차례가 선다
                part = now_model.partition(
                    [row], now=at, last_sess=now_model.last_sessions(conn, row.get("member_ids") or ()),
                    updated=now_model._updated(conn, [row["iid"]]))
                hits += [stall_hit(r) for r in part["stall"]]
            elif row.get("now") == "run":
                run = row
    hits += merge_fail_hits(conn, at, iid=iid)
    hits += report_hits(conn, at, who, iid=iid, seen_override=seen_override)
    return {"next": decide(hits), "sess": sess, "issue": issue, "run": run,
            # 흐름 행(없으면 None) — 머리 줄의 「N회차 세션 시각 종료됨」이 회차 끝 시각(`last_at`)을 읽는다(이슈 #1487)
            "row": row,
            "seen": tracker.seen_get(conn, iid, who) if who is not None else None}


# ── 열람 기록(결정 6·28, B3·B4) ─────────────────────────────────────────────

# 사람이 쪽을 연 요청의 `Sec-Fetch-Dest` — 문서(주소창·링크·폼 이동)와 틀(패널 iframe)뿐이다
_VIEW_DESTS = ("document", "iframe", "frame", "nested-document")


def human_get(headers, ua=""):
    """열람으로 셀 GET 인가 — 토큰 머리(`X-Watchdog-Token`, 세션·CLI)와 헤드리스 브라우저는 사람이 아니다(B4).

    스크립트의 fetch 도 사람이 아니다 — 밀기 지연 실행(web/swipe.js)은 리다이렉트를 따라가므로 다시 띄우기 거절이 이슈 상세
    GET 으로 끝나는데, 그걸 열람으로 세면 「서버가 받지 않았다」만 본 사람의 안 본 리포트가 다음 할 일에서 사라진다(#1229).
    fetch 는 리다이렉트를 따라가도 `Sec-Fetch-Dest: empty` 다. 머리가 없으면(https 가 아닌 원격 주소 — Fetch Metadata 는
    안전한 주소에만 붙는다) 종전대로 사람으로 센다."""
    if headers is not None and headers.get("X-Watchdog-Token"):
        return False
    dest = headers.get("Sec-Fetch-Dest") if headers is not None else None
    if dest and dest.strip().lower() not in _VIEW_DESTS:
        return False
    return "HeadlessChrome" not in (ua or "")


def record_view(conn, iid, user=None):
    """사람이 이 이슈(상세 또는 그 이슈의 리포트)를 열었다 — 지금 시각을 적는다. 사람을 모르면 적지 않는다."""
    who = reader(conn, user)
    if who is None or tracker.get(conn, iid) is None:
        return None
    return tracker.seen_mark(conn, iid, who)


def mark_seen(conn, iid, user=None):
    """「봤음」 — 지금 시각을 적고 그 전 값을 낸다(되돌리기가 그 값으로 다시 적는다, 결정 28). 사람을 모르면 False."""
    who = reader(conn, user)
    if who is None:
        return False
    return {"prev": tracker.seen_set(conn, iid, who, tracker._now())}


def undo_seen(conn, iid, prev, user=None):
    """「봤음」 되돌리기 — 그 전 값으로 다시 적는다(빈 값이면 연 적 없음으로 지운다)."""
    who = reader(conn, user)
    if who is None:
        return False
    tracker.seen_set(conn, iid, who, valid_since(prev))
    return True
