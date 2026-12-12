"""내 요청(이슈 #20161) — 맡긴 일의 단계와 띠. 결과 단위 줄(`myreq.units_of`)마다 지금 어디 있는지(손 필요·새 결과·진행 중·
끝난 것)를 정한다.

손 필요·진행 중은 시안의 시각 어림 대신 제품 판정을 쓴다 — 이슈는 `chain_state.kind_of`(+ 열린 권한 요청), 넘기는 창 안 덩이는
답 알림이 없을 때만 전달 사다리(`transcript.ladders`)를 읽는다. 판정 표는 계획
`specs/2026-12-09-my-requests-20161-pan1-plan.md` Task 3 의 두 표가 정본이다. **아무것도 쓰지 않는다.**"""
import datetime as _dt
import re

import myreq
import next_action

QUIET = _dt.timedelta(hours=2)                                 # 소식 없음 문턱
NEW_WINDOW = _dt.timedelta(hours=next_action.REPORT_HOURS)     # 새 결과 띠에 두는 안 본 결과의 나이

ME, RES, RUN, DONE, NEW = "me", "res", "run", "done", "new"
HAND = "손 필요"
WAITING = "기다리는 중"
DOING = "하는 중"
RESULT = "결과 나옴"
GONE = "이슈 지워짐"
REPLIED = "답함 — 대화에서 보기"
SEEN_WORD = {"old": "안 봄", "none": "답함", "issue_seen": "봤음", "reply": "봤음"}
WAIT_KINDS = ("merge", "dep", "wait", "resv", "held", "archived")
SAY_KINDS = ("broken", "past", "close")
CTX_WORD = {"waking": "깨우는 중", "held": "받아 둠", "after": "끝난 뒤 보냄"}
_HEAD = re.compile(r"^#\d+\s*")


def make_judge(conn, iids, today):
    """이슈 번호 → 판정 dict 를 내는 손잡이. 산 세션 등록부는 한 번만 읽고(못 읽으면 None), 열린 권한 요청을 이슈로 모은다.
    돌려주는 함수는 `{"kind", "word", "short", "perm", "live_known"}` 이고 이슈마다 한 번만 판정한다. 없는 이슈는 kind None."""
    import chain_state
    import permask
    import tracker
    live = chain_state.live_ids(conn, set(iids))
    pend = {w["iid"] for w in permask.waiting(conn) if w["iid"]}
    memo = {}

    def judge(iid):
        if iid not in memo:
            row = tracker.get(conn, iid)
            if row is None:
                memo[iid] = {"kind": None, "word": "", "short": "", "perm": False, "live_known": live is not None}
            else:
                k = chain_state.kind_of(conn, row, live=live, today=today)
                memo[iid] = {"kind": k["kind"], "word": k["word"], "short": k["short"], "perm": iid in pend,
                             "live_known": live is not None}
        return memo[iid]
    return judge


def ladder_of(conn, iid, sid):
    """그 이슈·세션에 보낸 글마다의 전달 사다리 `{mid: {...}}`. 기록 파일이 없으면 {}."""
    import tracker
    import transcript
    if not sid:
        return {}
    path = transcript.path_for(sid)
    if not path:
        return {}
    return transcript.ladders(transcript.tail_rows(path), tracker.session_chats(conn, iid, sid), alive=None)


def chain_path(raw, iid):
    """인계로 닫혔으면 가장 늦은 후속으로 — 살아 있는 마디까지의 번호 목록(extract3.py 224~231행)."""
    path = [iid]
    while True:
        i = raw["issues"].get(path[-1])
        kids = raw["children"].get(path[-1]) if i else None
        if not i or i["state"] != "done" or i["end_kind"] != "인계" or not kids:
            return path
        nxt = max(kids, key=lambda c: (c["created"], c["id"]))["id"]
        if nxt in path:                                  # 고리 막이 — 사슬이 되돌아오면 거기서 멈춘다
            return path
        path.append(nxt)


def _elapsed(now, since):
    mins = max(0, int((now - myreq.ts(since)).total_seconds() // 60))
    return f"{mins}분" if mins < 60 else f"{mins // 60}시간"


def _out(band, word, line, at, path, *, result=None, marks=None, why=""):
    return {"band": band, "word": word, "line": line, "at": at, "path": path, "result": result,
            "marks": list(marks or []), "why": why}


def issue_stage(raw, iid, since, now, judge):
    """이슈 하나에 맡긴 일의 지금 → dict(band, word, line, at, path, result, marks, why). `since` 는 맡긴 시각 글."""
    path = chain_path(raw, iid)
    live = path[-1]
    i = raw["issues"].get(live)
    head = raw["issues"].get(iid) or {}
    if not i:
        return _out(DONE, GONE, GONE, since, path, why="gone")
    if i["state"] == "done":
        lo = myreq.ts(since) - _dt.timedelta(minutes=5)
        rep = [r for r in raw["reports"].get(live, []) + (raw["reports"].get(iid, []) if live != iid else [])
               if myreq.ts(r["created"]) >= lo]
        rep.sort(key=lambda r: (r["created"], r["id"]))
        r = rep[-1] if rep else None
        marks = []
        if len(path) > 1:
            marks.append(f"일부 — 나머지 #{live}")
        if head.get("end_kind") == "절단":
            marks.append("일부(절단)")
        if raw["deployed"].get(live) or raw["deployed"].get(iid):
            marks.append("배포됨")
        elif raw["merged"].get(live) or raw["merged"].get(iid):
            marks.append("머지됨")
        if raw["todo_open"].get(live) or raw["todo_open"].get(iid):
            marks.append("사람 확인 남음")
        text = (r["verdict"] or f"리포트 「{r['title']}」") if r else "닫힘 — 리포트 없음"
        result = ({"src": "report", "text": text, "at": r["created"], "rid": r["id"], "verdict": bool(r["verdict"])}
                  if r else None)
        return _out(RES, RESULT, " · ".join(marks + [text]), r["created"] if r else (i["done_at"] or since), path,
                    result=result, marks=marks, why="done")
    j = judge(live)
    kind = j.get("kind")
    last = raw["last_log"].get(live) or since
    if kind == "ask":
        decs = raw["open_dec"].get(live, [])
        if decs:
            return _out(ME, HAND, f"결정 {len(decs)}건 — {decs[0]['title']}", decs[0]["created"], path, why="dec")
        return _out(ME, HAND, j.get("word") or "결정 기다림", last, path, why="dec")
    if j.get("perm"):
        return _out(ME, HAND, "권한 요청", last, path, why="perm")
    if kind in SAY_KINDS:
        return _out(ME, HAND, j["word"] + (f" · {j['short']}" if j.get("short") else ""), last, path, why=kind)
    if kind == "idle" and i["state"] == "doing" and j.get("live_known"):
        return _out(ME, HAND, "띄울 차례", last, path, why="launch")
    if kind == "run":
        quiet = now - myreq.ts(last)
        if quiet > QUIET:
            return _out(ME, HAND, f"소식 없음 {int(quiet.total_seconds() // 3600)}시간", last, path, why="quiet")
        return _out(RUN, DOING, f"하는 중 · {_elapsed(now, since)}", last, path, why="run")
    if kind in WAIT_KINDS:
        return _out(RUN, WAITING, j["word"], last, path, why=kind)
    if kind == "idle" and i["state"] == "open":
        return _out(RUN, WAITING, "아직 안 띄움", since, path, why="idle")
    if not j.get("live_known"):
        return _out(RUN, WAITING, "상태 모름", last, path, why="unknown")
    return _out(RUN, WAITING, j.get("word") or "기다리는 중", last, path, why=kind or "")


def field_stage(raw, unit, now, ladder):
    """넘기는 창 안 덩이의 지금 → `issue_stage` 와 같은 칸. `ladder` 는 `(iid, sid) -> {mid: 사다리}` 손잡이 — 답 알림이 없고
    덩이가 그 창 마지막일 때만 부른다. 답 알림은 짝 기록(`rec_note`)을 먼저 본다(판 2)."""
    del now
    iid = unit["iid"]
    msgs = unit["msgs"]
    first, last = msgs[0], msgs[-1]
    path = [iid]
    nxt = next((m for m in raw["msgs"] if m["iid"] == iid and m["sid8"] == last["sid8"] and m["t"] > last["t"]), None)
    cap = last["t"] + myreq.PAIR_WIN
    b = min(nxt["t"], cap) if nxt else cap
    # 답 짝(판 2) — 덩이 글 가운데 하나라도 짝 기록(알림 `refs.src_mid`)이 있으면 그 가운데 가장 늦은 답이다(다음 글 뒤에 왔어도).
    # 없으면 언제 보냈든 판 1 시각 어림(「짝 어림」) — 다른 글의 기록이 달린 알림은 후보에서 뺀다.
    rec = [n for m in msgs for n in raw.get("rec_note", {}).get(myreq.msg_key(m), [])]
    if rec:
        ans, est = max(rec, key=lambda n: n["at"]), False
    else:
        ans, est = myreq.answer_after(raw, iid, first["t"], b, free=True), True
    if ans:
        text = _HEAD.sub("", ans["title"])
        seen_it = nxt is not None and nxt["t"] > myreq.ts(ans["at"])
        st = _out(DONE if seen_it else RES, RESULT, f"답 · {text}", ans["at"], path,
                  result={"src": "answer", "text": text, "at": ans["at"]}, why="answer")
        st.update(est=est, seen_by="reply" if seen_it else None)
        return st
    if nxt is not None or last["k"] != "c":
        st = _out(DONE, REPLIED, REPLIED, last["at"], path, why="replied")
        st["seen_by"] = "none"
        return st
    lad = (ladder(iid, last["sid"]) or {}).get(last["mid"]) or {}
    s, branch = lad.get("st"), lad.get("branch") or ""
    if s == "lost":
        why = lad.get("why") or ""
        return _out(ME, HAND, "글이 세션에 닿지 않았다" + (f" — {why}" if why else ""), last["at"], path, why="lost")
    if s == "read" and branch == "card":
        return _out(ME, HAND, "질문 카드", last["at"], path, why="card")
    if s == "read" and branch == "cut":
        return _out(ME, HAND, "턴이 끊김", last["at"], path, why="cut")
    if s in ("sent", "recv"):
        return _out(RUN, WAITING, CTX_WORD.get(lad.get("ctx") or "", "안 읽음"), last["at"], path, why="unread")
    if s == "read":
        return _out(RUN, DOING, "하는 중 · 읽는 중", last["at"], path, why="read")
    st = _out(DONE, REPLIED, REPLIED, last["at"], path, why="replied")
    st["seen_by"] = "none"
    return st


def settle(unit, raw, now):
    """띠를 마무리한다 — 결과 나옴(`res`)을 새 결과(`new`)·끝난 것(`done`)으로, 끝난 것의 낱말을 「봤음」·「안 봄」·「답함」으로.
    `changed`·`seen_url`·`seen_by` 를 채운다."""
    unit.setdefault("seen_by", None)
    path = unit.get("path") or [unit["iid"]]
    tgt = path[-1]
    if unit["band"] == RES:
        res = unit.get("result")
        at = (res or {}).get("at") or unit["at"]
        seen = raw["seen"].get(tgt)
        if now - myreq.ts(at) > NEW_WINDOW:
            unit["band"], unit["seen_by"] = DONE, "old"
        elif res and res["src"] == "report" and seen and myreq.ts(seen) >= myreq.ts(at):
            unit["band"], unit["seen_by"] = DONE, "issue_seen"
        elif res is None and seen and myreq.ts(seen) >= myreq.ts(at):
            unit["band"], unit["seen_by"] = DONE, "issue_seen"
        else:
            unit["band"] = NEW
    if unit["band"] == DONE and unit["seen_by"] in SEEN_WORD:
        unit["word"] = SEEN_WORD[unit["seen_by"]]
    res = unit.get("result")
    unit["seen_url"] = f"/issues/{tgt}/seen" if unit["band"] == NEW and res and res["src"] == "report" else None
    unit["changed"] = max(x for x in (unit.get("sent_last"), unit.get("hand_at"), unit.get("at")) if x)
