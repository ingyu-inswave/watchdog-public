"""내 요청(`/requests`, 이슈 #20161) — 사람이 관제소 화면에서 세션에 보낸 글과 결정에 친 글을 모아 두 보기(보낸 순서·결과 기준)로
묶는다. 정본은 `specs/2026-12-09-my-requests-mockups/r3/decisions.md`, 묶기 규칙의 참조 구현은 같은 폴더의
`r3/work/extract3.py` 다(이 모듈의 줄 번호 인용은 그 파일이다).

**아무것도 쓰지 않는다** — 연결을 받아 읽기만 한다. 단계 판정은 `myreq_stage`, 그리기는 `myreq_view` 몫이다."""
import datetime as _dt
import json
import re
import time

CHUNK_GAP = _dt.timedelta(minutes=20)        # 같은 덩이로 묶는 간격
ATTACH_WEAK = _dt.timedelta(hours=24)        # 약한 덩이를 앞 덩이에 붙이는 상한
PAIR_WIN = _dt.timedelta(minutes=120)        # 넘김·답 짝 창의 상한
MSG_DAYS = 30                                # 결과 기준을 짓는 글 범위(일)
RES_DAYS = 7                                 # 결과 기준에 싣는 줄 — 마지막 변화가 이 안(일)
SENT_FIRST_DAYS = 3                          # 보낸 순서 첫 쪽 — 오늘 포함 날 수
SENT_PAGE_DAYS = 7                           # 「더 앞」 한 번에 받는 날 수
SEARCH_MAX = 200                             # 찾기 상한(새것부터 줄 수)

_FMT = "%Y-%m-%dT%H:%M:%S"
_CLEAN = re.compile(r"^(?:```\w*\s*|[\"'「『]\s*|\d+\s*[.)]\s*|[-*]\s+)+")
_TAIL = re.compile(r"\s*\(#\d{3,5} 현장(?:에서)?\)")
_IN_CHUNK = 500                              # IN (...) 한 번에 싣는 수
MEMO_SEC = 5                                 # `build` 메모가 사는 초 — 판 j/k 받기가 매번 다시 짓지 않게
BANDS = ("me", "new", "run", "done")


def ts(s):
    """시각 글 → datetime(앞 19자, 지역 시각). 비면 None."""
    return _dt.datetime.fromisoformat(str(s)[:19]) if s else None


def iso(d):
    return d.strftime(_FMT) if d else None


# ------------------------------------------------------------ 글 다듬기(extract3.py 79~101·386행)

def clean(text):
    """앞머리(코드 울타리·따옴표·`1)`·`-`)를 걷은 한 줄. 다 걷혀 비면 원문 한 줄."""
    one = re.sub(r"\s+", " ", text or "").strip()
    return _CLEAN.sub("", one) or one


def weak(text):
    """줄 제목이 못 되는 글 — 공백 뺀 6자 이하이거나, 걷은 뒤 낱말 하나뿐인 글(「고쳐줘.」·「지워줘.」)."""
    c = clean(text)
    return len(re.sub(r"\s+", "", c)) <= 6 or len(c.split()) <= 1


def best_sentence(msgs):
    """덩이 글 가운데 가장 긴 문장(걷은 뒤, 약한 문장 빼고). 없으면 ''."""
    cands = []
    for m in msgs:
        for s in re.split(r"(?<=[.?!])\s+|\n+", m.get("tx") or ""):
            s = clean(s)
            if s and not weak(s):
                cands.append(s)
    return max(cands, key=len) if cands else ""


def strip_tail(title):
    """제목 끝 「(#2319 현장)」·「(#2319 현장에서)」 꼬리를 뗀다."""
    return _TAIL.sub("", title or "").strip()


def typed_answer(answer, options_json):
    """결정 답이 사람이 친 글인가(extract3.py 111~138행) — 보기 글을 그대로 고른 답, `N) 라벨: ` 묶음 꼴, 보기 글과 표지를 걷고
    남은 한글·영문이 8자 미만이면 False. 그림 꼬리(`decisions.split_answer_images`)는 먼저 뗀다."""
    import decisions                                     # 늦은 import — decisions 가 ui 를 싣는다
    ans, _imgs = decisions.split_answer_images(answer or "")
    try:
        opts = json.loads(options_json or "[]")
    except ValueError:
        opts = []
    flat = []

    def walk(o):
        if isinstance(o, str):
            flat.append(o)
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(opts)
    joined = re.sub(r"\s+", "", " ".join(flat))
    segs = [re.sub(r"^\s*\d+\)\s*", "", g) for g in ans.split(" · ")]
    if segs and all(re.sub(r"\s+", "", g.split(" — ")[0].split(": ")[-1])[:8] in joined for g in segs):
        return False
    if all(re.match(r"^\s*\d+\)\s*[^:]{1,40}: ", g) for g in ans.split(" · ")):
        return False
    rest = ans
    for o in sorted(flat, key=len, reverse=True):
        rest = rest.replace(o, "") if o else rest
    rest = re.sub(r"\d+\)|\d+\.|[·:—\-\s()\[\]]|권장|승인|이대로", "", rest)
    return len(re.findall(r"[가-힣A-Za-z]", rest)) >= 8


# ------------------------------------------------------------ 읽기

def _rows(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, tuple(args))]


def _in(conn, sql, ids, args=()):
    """`{ids}` 자리에 `?` 들을 끼워 나눠 묻는다 → 행 dict 목록. `sql` 의 `{ids}` 앞 인자가 `args` 다."""
    ids = sorted({int(i) for i in ids if i is not None})
    out = []
    for k in range(0, len(ids), _IN_CHUNK):
        part = ids[k:k + _IN_CHUNK]
        out += _rows(conn, sql.format(ids=",".join("?" * len(part))), tuple(args) + tuple(part))
    return out


def field_of(raw, iid):
    """넘기는 창(기술지원·상시비서) 이슈인가 — `sessionchat.forwards`. 없는 이슈는 거짓."""
    import sessionchat                                   # 늦은 import — 무거운 대화 모듈
    row = raw["issues"].get(iid)
    return bool(row) and bool(sessionchat.forwards(row))


def _round_no(rounds, sid8):
    for n, r in enumerate(rounds, 1):
        if (r[0] or "")[:8] == sid8 or (r[1] or "") == sid8:
            return n
    return None


def _dec_lead(conn, iids):
    """결정 id → 그 답이 든 흐름 답 줄 묶음의 첫 결정 id(`timeline.py` 205~213행 — `(answered_at 분, answered_by)` 로 묶고
    묶음은 `(answered_at, seq)` 순)."""
    import timeline                                      # 늦은 import — 시각 바꾸기 규칙(`norm`)이 화면과 한 벌
    rows = _in(conn, "SELECT id, issue_id, seq, answered_at, answered_by FROM issue_decision"
                     " WHERE answered_at IS NOT NULL AND answered_at<>'' AND COALESCE(answered_by,'')<>'backfill'"
                     " AND issue_id IN ({ids})", iids)
    lead = {}
    groups = {}
    for d in sorted(rows, key=lambda d: (d["issue_id"], d["answered_at"], d["seq"])):
        k = (d["issue_id"], timeline.norm(d["answered_at"])[:16], d["answered_by"] or "")
        lead[d["id"]] = groups.setdefault(k, d["id"])
    return lead


def msg_key(m):
    """글의 짝 값 — 대화 글은 그 `mid`, 결정 답은 `dec-<결정 id>`(판 2, `config.SRC_MID_RE`)."""
    return m["mid"] if m["k"] == "c" else f"dec-{m['did']}"


def _refs_mid(refs):
    """알림 `refs` 의 짝 값(`src_mid`), JSON 이 아니거나 없으면 ''."""
    if not refs or '"src_mid"' not in refs:
        return ""
    try:
        return str((json.loads(refs) or {}).get("src_mid") or "")
    except (ValueError, AttributeError):
        return ""


def _records(conn, lo, keys):
    """짝 기록 셋(판 2) — `rec_issue`: 짝 값 → [(이슈, 만든 시각)], `rec_log`: 짝 값 → [(이슈, 시각)], `rec_note`: 짝 값 →
    [{at, title, issue_id}](시각 차례). `lo` 뒤 기록 가운데 `keys`(이번 글들의 짝 값)에 드는 것만. 알림 `refs` 가 JSON 이
    아니면 건너뛴다."""
    rec_issue, rec_log, rec_note = {}, {}, {}
    for r in _rows(conn, "SELECT id, created, src_mid FROM issue_task WHERE src_mid<>'' AND created>=?"
                         " ORDER BY created, id", (lo,)):
        if r["src_mid"] in keys:
            rec_issue.setdefault(r["src_mid"], []).append((r["id"], r["created"]))
    for r in _rows(conn, "SELECT issue_id, at, src_mid FROM issue_log WHERE src_mid<>'' AND at>=? ORDER BY at, id", (lo,)):
        if r["src_mid"] in keys:
            rec_log.setdefault(r["src_mid"], []).append((r["issue_id"], r["at"]))
    for r in _rows(conn, "SELECT at, title, issue_id, refs FROM notification WHERE refs LIKE '%\"src_mid\"%' AND at>=?"
                         " ORDER BY at, id", (lo,)):
        try:
            mid = (json.loads(r["refs"]) or {}).get("src_mid")
        except (ValueError, AttributeError):
            continue
        if mid in keys:
            rec_note.setdefault(mid, []).append({"at": r["at"], "title": r["title"], "issue_id": r["issue_id"]})
    return rec_issue, rec_log, rec_note


def load(conn, since, now, until=None):
    """내 글과 그 글이 가리키는 이슈들의 자료를 읽는다 → dict(계획 Task 1 의 키). 글은 `since - ATTACH_WEAK` 뒤(`since` 가
    None 이면 모두), `until` 이 있으면 그 앞만. 이슈는 글의 이슈·그 창 세션이 만든 새 이슈·남긴 넘김 기록의 이슈·짝 기록이
    가리키는 이슈와 그 후속(`parent_id` 사슬)만 읽는다. 짝 기록(판 2)은 `rec_issue`·`rec_log`·`rec_note` 이고, 어림 후보
    (`new_by_sid`·`fwd_by_sid`·`notes`)의 `src_mid` 는 그 후보에 달린 기록이다(다른 글 몫이면 어림에서 빠진다)."""
    import next_action                                   # 늦은 import — 사람 id 규칙(`reader`)
    del now
    lo = iso(since - ATTACH_WEAK) if since is not None else ""
    hi = iso(until) if until is not None else None
    upper = " AND created<?" if hi else ""
    # 다시 보내기 사슬(`resend_of`)은 한 글로 — 거두지 않은 새 행이 가리키는 옛 행은 뺀다(새 행이 남는다)
    # 보내기 전 글(이슈 #20289)은 내 글이 아니다 — `tracker.CHAT_NOT_PRE` 와 같은 글자(myreq 는 머리에서 tracker 를 안 싣는다)
    chats = _rows(conn, "SELECT id, issue_id, sid, mid, mode, text, fids, created FROM issue_session_chat"
                        f" WHERE state NOT IN ('withdrawn','kept','sched') AND created>=?{upper}"
                        " AND id NOT IN (SELECT resend_of FROM issue_session_chat"
                        " WHERE resend_of IS NOT NULL AND state<>'withdrawn') ORDER BY created, id",
                  (lo, hi) if hi else (lo,))
    decs = _rows(conn, "SELECT id, issue_id, seq, title, body, options, default_note, state, answer, answer_opt, answered_at,"
                       " answered_by FROM issue_decision"
                       " WHERE answered_by='user' AND answer<>'' AND answered_at>=?"
                       + (" AND answered_at<?" if hi else "") + " ORDER BY answered_at, id",
                 (lo, hi) if hi else (lo,))
    decs = [r for r in decs if typed_answer(r["answer"], r["options"])]
    sids8 = {(c["sid"] or "")[:8] for c in chats}

    new_by_sid, fwd_by_sid = {}, {}
    if sids8:
        for r in _rows(conn, "SELECT id, created, src_session, src_mid FROM issue_task WHERE src_detail='issue-new'"
                             " AND src_session<>'' AND created>=? ORDER BY created, id", (lo,)):
            s8 = r["src_session"][:8]
            if s8 in sids8:
                new_by_sid.setdefault(s8, []).append({"id": r["id"], "created": r["created"], "src_mid": r["src_mid"] or ""})
        for r in _rows(conn, "SELECT issue_id, at, src_session, src_mid FROM issue_log WHERE src_session<>''"
                             " AND src_detail='issue-log' AND text LIKE '[#%현장에서]%' AND at>=? ORDER BY at, id", (lo,)):
            s8 = r["src_session"][:8]
            if s8 in sids8:
                fwd_by_sid.setdefault(s8, []).append({"issue_id": r["issue_id"], "at": r["at"], "src_mid": r["src_mid"] or ""})

    keys = {c["mid"] for c in chats if c["mid"]} | {f"dec-{d['id']}" for d in decs}
    rec_issue, rec_log, rec_note = _records(conn, lo, keys) if keys else ({}, {}, {})
    ids = {c["issue_id"] for c in chats} | {d["issue_id"] for d in decs}
    ids |= {i["id"] for v in new_by_sid.values() for i in v} | {f["issue_id"] for v in fwd_by_sid.values() for f in v}
    ids |= {i for v in rec_issue.values() for i, _a in v} | {i for v in rec_log.values() for i, _a in v}
    front = set(ids)
    while front:                                         # 후속 사슬 — 인계로 닫힌 이슈의 살아 있는 마디까지
        kids = {r["id"] for r in _in(conn, "SELECT id FROM issue_task WHERE parent_id IN ({ids})", front)} - ids
        ids |= kids
        front = kids
    # 이슈는 `issue_task`(조각 `kind='idea'` 를 뺀 뷰)로 읽는다 — 목록형 조회 그물 `tests/test_inbox_leak.py`
    issues = {r["id"]: r for r in _in(conn, "SELECT id, title, state, tags, done_at, created, end_kind, parent_id,"
                                            " src_session, src_detail FROM issue_task WHERE id IN ({ids})", ids)}
    children = {}
    for i in sorted(issues.values(), key=lambda i: (i["created"], i["id"])):
        if i["parent_id"]:
            children.setdefault(i["parent_id"], []).append(i)

    def by_issue(rows, f=lambda r: r):
        out = {}
        for r in rows:
            out.setdefault(r["issue_id"], []).append(f(r))
        return out

    open_dec = by_issue(_in(conn, "SELECT issue_id, id, seq, title, created FROM issue_decision WHERE state='open'"
                                  " AND issue_id IN ({ids}) ORDER BY created, id", ids),
                        lambda r: {"id": r["id"], "seq": r["seq"], "title": r["title"], "created": r["created"]})
    reports = by_issue(_in(conn, "SELECT issue_id, id, created, verdict, title FROM issue_report WHERE issue_id IN ({ids})"
                                 " ORDER BY created, id", ids),
                       lambda r: {"id": r["id"], "created": r["created"], "verdict": r["verdict"] or "", "title": r["title"]})
    merged = {r["issue_id"]: r["at"] for r in _in(conn, "SELECT issue_id, MAX(updated) at FROM merge_request"
                                                        " WHERE state='merged' AND issue_id IN ({ids}) GROUP BY issue_id", ids)}
    import tracker
    deployed = {}
    for iid, lines in tracker.log_lines_like(conn, ids, ("[배포]",)).items():
        ats = [at for at, _t in lines if at]
        if ats:
            deployed[iid] = min(ats)
    last_log = {r["issue_id"]: r["at"] for r in _in(conn, "SELECT issue_id, MAX(at) at FROM issue_log"
                                                          " WHERE issue_id IN ({ids}) GROUP BY issue_id", ids)}
    todo_open = {r["issue_id"]: int(r["n"]) for r in _in(conn, "SELECT issue_id, COUNT(*) n FROM human_todo"
                                                               " WHERE done_at IS NULL AND issue_id IN ({ids}) GROUP BY issue_id", ids)}
    who = next_action.reader(conn)
    seen = {}
    if who is not None:
        seen = {r["issue_id"]: r["seen_at"] for r in _in(conn, "SELECT issue_id, MAX(seen_at) seen_at FROM issue_seen"
                                                               " WHERE user_id=? AND issue_id IN ({ids}) GROUP BY issue_id",
                                                         ids, (int(who),))}
    notes = by_issue(_in(conn, "SELECT issue_id, at, title, refs FROM notification WHERE kind='other' AND at>=?"
                               " AND issue_id IN ({ids}) ORDER BY at, id", ids, (lo,)),
                     lambda r: {"at": r["at"], "title": r["title"], "src_mid": _refs_mid(r["refs"])})
    rounds = by_issue(_in(conn, "SELECT issue_id, claude_sid, bg_id FROM issue_session WHERE issue_id IN ({ids})"
                                " ORDER BY created, id", ids),
                      lambda r: (r["claude_sid"] or "", r["bg_id"] or ""))
    dec_lead = _dec_lead(conn, {d["issue_id"] for d in decs}) if decs else {}

    msgs = []
    for c in chats:
        sid8 = (c["sid"] or "")[:8]
        msgs.append({"k": "c", "id": c["id"], "mid": c["mid"], "did": None, "dseq": None, "dtitle": None,
                     "iid": c["issue_id"], "sid": c["sid"] or "", "sid8": sid8, "at": c["created"], "t": ts(c["created"]),
                     "tx": c["text"] or "", "mode": c["mode"], "nf": len([f for f in (c["fids"] or "").split(",") if f.strip()]),
                     "rn": _round_no(rounds.get(c["issue_id"], []), sid8),
                     "href": f"/issues/{c['issue_id']}/talk#m-{c['mid']}"})
    import decisions                                     # 늦은 import — decisions 가 ui 를 싣는다
    me = decisions.mine_login(conn)
    for d in decs:
        lead = dec_lead.get(d["id"], d["id"])
        # 사람이 쓴 글이 있는 답은 대화 흐름에 내 말풍선(`m:dec-<id>`)으로 선다(이슈 #20260) — 링크도 그 말풍선으로
        to = f"m-dec-{d['id']}" if decisions.typed_text(d, me) else f"da-{lead}"
        msgs.append({"k": "d", "id": f"d{d['id']}", "mid": None, "did": d["id"], "dseq": d["seq"], "dtitle": d["title"],
                     "iid": d["issue_id"], "sid": "", "sid8": "dec", "at": d["answered_at"], "t": ts(d["answered_at"]),
                     "tx": d["answer"], "mode": "dec", "nf": 0, "rn": None,
                     "href": f"/issues/{d['issue_id']}/talk#{to}"})
    msgs.sort(key=lambda m: (m["t"], str(m["id"])))
    return {"msgs": msgs, "issues": issues, "children": children, "open_dec": open_dec, "reports": reports,
            "merged": merged, "deployed": deployed, "last_log": last_log, "todo_open": todo_open, "seen": seen,
            "notes": notes, "rounds": rounds, "dec_lead": dec_lead, "new_by_sid": new_by_sid, "fwd_by_sid": fwd_by_sid,
            "rec_issue": rec_issue, "rec_log": rec_log, "rec_note": rec_note}


# ------------------------------------------------------------ 짝 어림과 묶기(extract3.py 143~220행)

def _win_end(by_sid, m):
    """그 글의 짝 창 끝 — 같은 창의 다음 글 전까지, 길어도 `PAIR_WIN`."""
    later = [x for x in by_sid.get(m["sid8"], []) if x["t"] > m["t"]]
    cap = m["t"] + PAIR_WIN
    return min(later[0]["t"], cap) if later else cap


def _recorded_hand(raw, m):
    """짝 기록으로 잇는 넘김(판 2) — 그 글의 짝 값이 적힌 새 이슈는 「새 이슈」, 기록 줄은 「있던 이슈」(새 이슈와 겹치면 한 번).
    보낸 이슈 자신은 뺀다. 어림이 아니다(`est=False`)."""
    key = msg_key(m)
    out, seen = [], {m["iid"]}
    for iid, at in raw.get("rec_issue", {}).get(key, []):
        if iid not in seen:
            seen.add(iid)
            out.append({"iid": iid, "how": "새 이슈", "at": at, "est": False})
    for iid, at in raw.get("rec_log", {}).get(key, []):
        if iid not in seen:
            seen.add(iid)
            out.append({"iid": iid, "how": "있던 이슈", "at": at, "est": False})
    return out


def pair(raw):
    """글마다 넘긴 이슈 `m["hand"]` 를 단다. 짝 기록(판 2)이 있으면 그것으로만 잇는다(어림이 아니다). 기록이 없는 채팅 글은
    언제 보냈든 판 1 그대로 시각으로 어림한다: 짝 창 안에 그 창 세션이 만든 새 이슈(`issue-new`)와 남긴 넘김 기록
    (`[#N 현장에서]`), 「짝 어림」 표지(`est`). 다른 글의 기록이 달린 새 이슈·넘김 기록은 어림 후보에서 뺀다 — 한 이슈가 기록
    글과 어림 글 둘로 갈라지지 않게. 보낸 이슈 자신은 뺀다. 기록 없는 결정 답은 빈 목록이다."""
    by_sid = {}
    for m in raw["msgs"]:
        if m["k"] == "c":
            by_sid.setdefault(m["sid8"], []).append(m)
    for m in raw["msgs"]:
        m["hand"] = _recorded_hand(raw, m)
        if m["hand"] or m["k"] != "c":
            continue
        a, b = m["t"], _win_end(by_sid, m)
        for i in raw["new_by_sid"].get(m["sid8"], []):
            if a <= ts(i["created"]) < b and i["id"] != m["iid"] and not i.get("src_mid"):
                m["hand"].append({"iid": i["id"], "how": "새 이슈", "at": i["created"], "est": True})
        for f in raw["fwd_by_sid"].get(m["sid8"], []):
            if a <= ts(f["at"]) < b and f["issue_id"] != m["iid"] and not f.get("src_mid"):
                m["hand"].append({"iid": f["issue_id"], "how": "있던 이슈", "at": f["at"], "est": True})


def answer_after(raw, iid, a, b, *, free=False):
    """그 이슈의 답 알림 가운데 `a <= at < b` 인 첫 것, 없으면 None. `free` 면 기록(`src_mid`)이 달린 알림은 건너뛴다 — 다른
    글의 답을 어림으로 가져오지 않게."""
    for n in raw["notes"].get(iid, []):
        if a <= ts(n["at"]) < b and not (free and n.get("src_mid")):
            return n
    return None


def _same_win(p, ch):
    return p[0]["iid"] == ch[0]["iid"] and p[0]["sid8"] == ch[0]["sid8"]


def group(raw):
    """→ (결과 단위 글 묶음, 보낸 요청 글 묶음). 덩이 = 같은 이슈·같은 창·`CHUNK_GAP` 안·앞 글이 넘기지 않음·사이에 그 창 답
    알림 없음. 약한 덩이(모든 글 `weak`, 넘김 없음)는 같은 이슈·창의 앞 덩이에 붙는다(`ATTACH_WEAK` 안) — 두 묶음 모두.
    결과 단위만 더: 넘기는 창이 아닌 이슈의 넘김 없는 덩이는 같은 이슈의 앞 넘김 없는 덩이와 사이 리포트가 없으면 합친다."""
    chunks, cur = [], None
    for m in raw["msgs"]:
        if cur is not None:
            last = cur[-1]
            same = last["iid"] == m["iid"] and last["sid8"] == m["sid8"]
            if (same and m["t"] - last["t"] <= CHUNK_GAP and not last.get("hand")
                    and answer_after(raw, m["iid"], last["t"], m["t"]) is None):
                cur.append(m)
                continue
        cur = [m]
        chunks.append(cur)
    sent = []
    for ch in chunks:
        has_hand = any(m.get("hand") for m in ch)
        sp = next((p for p in reversed(sent) if _same_win(p, ch)), None)
        if all(weak(m["tx"]) for m in ch) and not has_hand and sp is not None and ch[0]["t"] - sp[-1]["t"] <= ATTACH_WEAK:
            sp.extend(ch)
        else:
            sent.append(list(ch))
    res = []
    for ch in chunks:
        has_hand = any(m.get("hand") for m in ch)
        if all(weak(m["tx"]) for m in ch) and not has_hand:
            prev = next((p for p in reversed(res) if _same_win(p, ch)), None)
            if prev is not None and ch[0]["t"] - prev[-1]["t"] <= ATTACH_WEAK:
                prev.extend(ch)
                continue
        if not has_hand and not field_of(raw, ch[0]["iid"]):
            prev = next((p for p in reversed(res)
                         if p[0]["iid"] == ch[0]["iid"] and not any(m.get("hand") for m in p)), None)
            if prev is not None:
                between = [r for r in raw["reports"].get(ch[0]["iid"], [])
                           if prev[-1]["t"] <= ts(r["created"]) < ch[0]["t"]]
                if not between:
                    prev.extend(ch)
                    continue
        res.append(list(ch))
    return res, sent


def _issue_title(raw, iid):
    return (raw["issues"].get(iid) or {}).get("title", "")


def _question(raw, first):
    """고른 답뿐인 덩이가 답한 물음 — 결정 제목, 없으면 첫 글 앞 `PAIR_WIN` 안 마지막 답 알림 제목(`#N ` 머리 걷음)."""
    if first.get("dtitle"):
        return first["dtitle"]
    n = None
    for x in raw["notes"].get(first["iid"], []):
        if ts(x["at"]) < first["t"] and first["t"] - ts(x["at"]) <= PAIR_WIN:
            n = x
    return re.sub(r"^#\d+\s*", "", n["title"]) if n else None


def finish_title(raw, u):
    """줄 제목 마무리(extract3.py 362~367·386행) — 비거나 약하면 이슈 제목 + 첫 글, 끝 「(#N 현장)」 꼬리를 뗀다."""
    if not u["title"] or weak(u["title"]):
        it = _issue_title(raw, u["iid"])
        w = next((clean(m["tx"]) for m in u["msgs"] if clean(m["tx"])), "")
        u["title"] = it + (f" — 「{w}」" if w else "") if it else (u.get("question") or f"#{u['iid']} 에 보낸 글")
        u["title_from"] = "issue"
    u["title"] = strip_tail(u["title"])


def units_of(raw, groups):
    """결과 단위 줄(단계 없음). 넘긴 덩이는 넘긴 이슈마다 한 줄(`kind="hand"`, `group` 은 이슈가 둘 이상일 때 첫 글 id),
    아니면 `kind="chunk"` 한 줄."""
    out = []
    for ch in groups:
        first, last = ch[0], ch[-1]
        hands = [h for m in ch for h in m.get("hand") or []]
        base = {"msgs": list(ch), "via": first["iid"], "via_title": _issue_title(raw, first["iid"]),
                "field": field_of(raw, first["iid"]), "start": first["at"], "sent_last": last["at"], "group": None,
                "question": None, "title_from": ""}
        if hands:
            for h in hands:
                u = dict(base, kind="hand", iid=h["iid"], title=_issue_title(raw, h["iid"]), how=h["how"], hand_at=h["at"],
                         est=bool(h.get("est", True)), group=(first["id"] if len(hands) > 1 else None))
                u["key"] = f"u:hand:{h['iid']}:{first['id']}"
                finish_title(raw, u)
                out.append(u)
            continue
        title = best_sentence(ch)
        question = None
        if not title:
            question = _question(raw, first)
            title = question or ""
        u = dict(base, kind="chunk", iid=first["iid"], title=title, question=question, how="", hand_at=None, est=False)
        u["key"] = f"u:chunk:{first['iid']}:{first['id']}"
        finish_title(raw, u)
        out.append(u)
    return out


def sents_of(raw, groups, units):
    """보낸 요청 줄(새것 먼저). `groups` 는 `group` 의 둘째(보낸 요청 글 묶음), `units` 는 그 글이 든 결과 단위를 찾을 줄들."""
    by_msg = {}
    for u in units:
        for m in u["msgs"]:
            keys = by_msg.setdefault(m["id"], [])
            if u["key"] not in keys:
                keys.append(u["key"])
    out = []
    for ch in groups:
        keys = []
        for m in ch:
            for k in by_msg.get(m["id"], []):
                if k not in keys:
                    keys.append(k)
        title = best_sentence(ch)
        if not title:
            # 고른 답뿐인 글 — 세션이 물은 것(결정 제목이나 2시간 안 답 알림)에 「고른 답」을 붙인다(extract3.py 426~436행)
            w = next((clean(m["tx"]) for m in ch if clean(m["tx"])), "")
            qn = _question(raw, ch[0])
            it = strip_tail(_issue_title(raw, ch[0]["iid"]))
            title = (qn or it) + (f" — 「{w}」 고름" if w else "")
        out.append({"key": f"s:{ch[0]['id']}", "at": ch[0]["at"], "last": ch[-1]["at"], "title": title,
                    "iid": ch[0]["iid"], "field": field_of(raw, ch[0]["iid"]), "via_title": _issue_title(raw, ch[0]["iid"]),
                    "msgs": list(ch), "units": keys})
    out.sort(key=lambda s: (s["at"], str(s["msgs"][0]["id"])), reverse=True)
    return out


# ------------------------------------------------------------ 조립(단계 매김·같은 결과 합치기)

_MEMO = {}


def _rkey(u):
    """같은 결과를 기다리는 줄 열쇠(extract3.py 337~341행)."""
    if u["kind"] == "chunk" and u["field"]:
        return ("field", u["msgs"][0]["id"])
    live = u["path"][-1] if u.get("path") else u["iid"]
    return ("issue", live, (u.get("result") or {}).get("at") or u["band"])


def merge_same(units):
    """단계를 매긴 줄 가운데 같은 결과를 기다리는 줄을 하나로 합친다(extract3.py 344~361행) — 앞 줄이 남고 글이 합쳐지며, 넘긴
    줄이 끼면 그 넘김 칸을 받는다. 열쇠(`key`)는 합친 뒤의 꼴로 다시 짓는다."""
    grouped, order = {}, []
    for u in units:
        k = _rkey(u)
        if k not in grouped:
            grouped[k] = u
            order.append(k)
            continue
        g = grouped[k]
        ids = {m["id"] for m in g["msgs"]}
        g["msgs"] = sorted(g["msgs"] + [m for m in u["msgs"] if m["id"] not in ids], key=lambda m: (m["at"], str(m["id"])))
        if u["kind"] == "hand" and g["kind"] != "hand":
            for f in ("kind", "title", "how", "hand_at", "via", "via_title", "field", "group"):
                g[f] = u.get(f)
        g["est"] = bool(g.get("est") or u.get("est"))
        g["start"] = min(g["start"], u["start"])
        g["sent_last"] = max(g["sent_last"], u["sent_last"])
    out = [grouped[k] for k in order]
    for u in out:
        u["key"] = f"u:{u['kind']}:{u['iid']}:{u['msgs'][0]['id']}"
    return out


def _decorate(raw, u):
    """줄에 이슈 번호·링크 칸을 더한다 — `no`(창 안 물음 덩이면 None), `go`(첫 글 자리), `open`(`o` 가 갈 곳), `talk`(오른쪽 밀기)."""
    path = u.get("path") or [u["iid"]]
    n = path[-1]
    # 창 안 물음 덩이와 지워진 이슈에는 번호를 달지 않는다 — 지워진 이슈의 링크는 보낸 글 자리로 남는다
    u["no"] = None if (u["kind"] == "chunk" and u["field"]) or n not in raw["issues"] else n
    u["go"] = u["msgs"][0]["href"]
    res = u.get("result") or {}
    decs = raw["open_dec"].get(n) or []
    if u.get("why") == "dec" and decs:
        u["open"] = f"/issues/{n}/talk#dec-{decs[0]['id']}"
    elif res.get("src") == "report":
        u["open"] = f"/issues/{n}/report/{res['rid']}"
    else:
        u["open"] = u["go"]
    u["talk"] = f"/issues/{u['no']}/talk" if u["no"] else u["go"]
    u["iid_title"] = _issue_title(raw, u["iid"])


def _pre_changed(u):
    return max(x for x in (u["sent_last"], u.get("hand_at")) if x)


def _assemble(conn, now, since, until, judge, ladder, *, keep_unit=None, keep_sent=None, limit=None):
    """읽기 → 짝 → 묶기 → (거르기) → 단계 → 합치기 → 띠. `keep_unit(raw, u)`·`keep_sent(raw, s)` 는 단계 매김 전 거르기,
    `limit` 은 거른 뒤 새것부터 남길 줄 수다 → ({"units", "sents"}, 넘친 줄이 있었나)."""
    import myreq_stage                                   # 늦은 import — myreq_stage 가 이 모듈을 싣는다
    raw = load(conn, since, now, until)
    pair(raw)
    groups, sent_groups = group(raw)
    lo = iso(since) if since is not None else ""
    units = [u for u in units_of(raw, groups) if _pre_changed(u) >= lo]
    pre = [s for s in sents_of(raw, sent_groups, units) if s["last"] >= lo]
    capped = False
    if keep_sent is not None:
        pre = [s for s in pre if keep_sent(raw, s)]
        if limit is not None:
            capped, pre = len(pre) > limit, pre[:limit]
        need = {k for s in pre for k in s["units"]}
        units = [u for u in units if u["key"] in need]
    if keep_unit is not None:
        units = [u for u in units if keep_unit(raw, u)]
        if limit is not None:
            units.sort(key=_pre_changed, reverse=True)
            capped, units = len(units) > limit, units[:limit]
            units.sort(key=lambda u: (u["start"], str(u["msgs"][0]["id"])))
    if judge is None:
        lives = {myreq_stage.chain_path(raw, u["iid"])[-1] for u in units if not (u["kind"] == "chunk" and u["field"])}
        judge = myreq_stage.make_judge(conn, lives, now.strftime("%Y-%m-%d"))
    if ladder is None:
        lads = {}

        def ladder(iid, sid):
            if (iid, sid) not in lads:
                lads[(iid, sid)] = myreq_stage.ladder_of(conn, iid, sid)
            return lads[(iid, sid)]
    for u in units:
        if u["kind"] == "chunk" and u["field"]:
            stage = myreq_stage.field_stage(raw, u, now, ladder)
        else:
            stage = myreq_stage.issue_stage(raw, u["iid"], u.get("hand_at") or u["start"], now, judge)
        est = bool(u.get("est") or stage.pop("est", False))
        u.update(stage)
        u["est"] = est
    units = merge_same(units)
    for u in units:
        finish_title(raw, u)
        myreq_stage.settle(u, raw, now)
        _decorate(raw, u)
    by_key = {u["key"]: u for u in units}
    sents = sents_of(raw, [s["msgs"] for s in pre], units)
    for s in sents:
        s["dests"] = [by_key[k] for k in s["units"] if k in by_key]
    return {"units": units, "sents": sents}, capped


def _fingerprint(conn):
    """메모 열쇠에 싣는 자료 지문 — 내 글·이슈·결정·리포트·기록·봤음·알림·머지·사람 몫이 바뀌면 달라진다."""
    db = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    row = conn.execute(
        "SELECT (SELECT COUNT(*)||':'||IFNULL(MAX(id),0)||':'||IFNULL(MAX(updated),'') FROM issue_session_chat),"
        " (SELECT IFNULL(MAX(updated),'') FROM issue_task),"
        " (SELECT COUNT(*)||':'||IFNULL(MAX(answered_at),'') FROM issue_decision),"
        " (SELECT IFNULL(MAX(id),0) FROM issue_report), (SELECT IFNULL(MAX(id),0) FROM issue_log),"
        " (SELECT COUNT(*)||':'||IFNULL(MAX(seen_at),'') FROM issue_seen), (SELECT IFNULL(MAX(id),0) FROM notification),"
        " (SELECT IFNULL(MAX(updated),'') FROM merge_request),"
        " (SELECT COUNT(*) FROM human_todo WHERE done_at IS NULL)").fetchone()
    return (db,) + tuple(row)


def build(conn, now, *, since, until=None, judge=None, ladder=None):
    """`since`(None 이면 모두) 뒤 내 글로 지은 결과 단위 줄과 보낸 요청 줄 → `{"units": [...], "sents": [...]}`. 단계는 그
    범위 줄에만 매긴다. 판정 손잡이를 안 넘기면 같은 인자(분 단위 `now`)·같은 자료로 `MEMO_SEC` 초 안에 다시 부를 때 메모를
    돌려준다 — 돌려준 dict 는 고치지 않는다."""
    if judge is not None or ladder is not None:
        return _assemble(conn, now, since, until, judge, ladder)[0]
    key = (_fingerprint(conn), iso(since), iso(until), now.strftime("%Y-%m-%dT%H:%M"))
    hit = _MEMO.get(key)
    t = time.monotonic()
    if hit is not None and t - hit[0] < MEMO_SEC:
        return hit[1]
    out = _assemble(conn, now, since, until, None, None)[0]
    if len(_MEMO) > 8:
        _MEMO.clear()
    _MEMO[key] = (t, out)
    return out


# ------------------------------------------------------------ 두 보기·찾기·판 하나

def _bands(rows, now, band=None):
    bands = {b: [] for b in BANDS}
    for u in rows:
        bands.setdefault(u["band"], []).append(u)
    for b in bands:
        bands[b].sort(key=lambda u: u["changed"], reverse=True)
    counts = {b: len(bands[b]) for b in BANDS}
    today = now.strftime("%Y-%m-%d")
    out = {"bands": bands if band is None else {b: (bands[b] if b == band else []) for b in BANDS}, "counts": counts,
           "done_today": sum(1 for u in bands["done"] if u["changed"][:10] == today),
           "done_unseen": sum(1 for u in bands["done"] if u.get("seen_by") == "old")}
    return out


def result_view(conn, now, *, band=None, judge=None, ladder=None):
    """결과 기준 보기 — 지난 `MSG_DAYS` 일 글로 짓고 마지막 변화가 `RES_DAYS` 일 안인 줄만, 띠 넷(띠 안은 새것 먼저).
    `band` 를 주면 그 띠만 싣는다(「더 보기」 — 수는 넷 모두)."""
    b = build(conn, now, since=now - _dt.timedelta(days=MSG_DAYS), judge=judge, ladder=ladder)
    lo = iso(now - _dt.timedelta(days=RES_DAYS))
    return _bands([u for u in b["units"] if u["changed"] >= lo], now, band)


def _days(sents):
    days = {}
    for s in sorted(sents, key=lambda s: (s["at"], str(s["key"])), reverse=True):
        days.setdefault(_dt.date.fromisoformat(s["at"][:10]), []).append(s)
    return list(days.items())


def sent_view(conn, now, *, before=None, judge=None, ladder=None):
    """보낸 순서 보기 — 첫 쪽은 오늘 포함 `SENT_FIRST_DAYS` 날, `before` 를 주면 그 날 앞 `SENT_PAGE_DAYS` 날
    → `{"days": [(날, [보낸 요청…]), …], "more": 그다음 쪽 덩이 수, "next_before": 날 또는 None}`. 날도 줄도 새것 먼저.
    첫 쪽은 결과 기준과 같은 짓기(`build`, `MSG_DAYS`)에서 잘라 간 곳 열쇠가 결과 기준 줄 열쇠와 같다(메모도 함께 쓴다)."""
    if before is None:
        start = _dt.datetime.combine(now.date() - _dt.timedelta(days=SENT_FIRST_DAYS - 1), _dt.time())
        until = None
    else:
        until = _dt.datetime.combine(before, _dt.time())
        start = until - _dt.timedelta(days=SENT_PAGE_DAYS)
    more_lo = iso(start - _dt.timedelta(days=SENT_PAGE_DAYS))
    lo = iso(start)
    older = []

    def keep(raw, s):
        if s["at"] >= lo:
            return True
        if s["at"] >= more_lo:
            older.append(s["key"])
        return False
    if before is None:
        b = build(conn, now, since=now - _dt.timedelta(days=MSG_DAYS), judge=judge, ladder=ladder)
        b = {"sents": [s for s in b["sents"] if keep(None, s)]}
    else:
        b, _capped = _assemble(conn, now, start - _dt.timedelta(days=SENT_PAGE_DAYS), until, judge, ladder, keep_sent=keep)
    if older:
        return {"days": _days(b["sents"]), "more": len(older), "next_before": start.date()}
    # 바로 앞 주가 비었다 — 앞에 글이 실제로 있는 가장 늦은 날 다음 날을 「더 앞」으로 삼고, 그 쪽 수를 따로 센다
    last = _last_msg_before(conn, start)
    nb = last.date() + _dt.timedelta(days=1) if last is not None else None
    n = _page_count(conn, now, nb, judge, ladder) if nb is not None else 0
    return {"days": _days(b["sents"]), "more": n, "next_before": nb if n else None}


def _last_msg_before(conn, t):
    """`t` 앞 내 글(거두지 않은 채팅 글·사람이 친 결정 답) 가운데 가장 늦은 시각, 없으면 None."""
    # 보내기 전 글(이슈 #20289)은 내 글이 아니다 — `tracker.CHAT_NOT_PRE` 와 같은 글자(myreq 는 머리에서 tracker 를 안 싣는다)
    row = conn.execute("SELECT MAX(created) FROM issue_session_chat WHERE state NOT IN ('withdrawn','kept','sched')"
                       " AND created<?",
                       (iso(t),)).fetchone()
    best = ts(row[0]) if row and row[0] else None
    for r in conn.execute("SELECT answer, options, answered_at FROM issue_decision WHERE answered_by='user' AND answer<>''"
                          " AND answered_at<? ORDER BY answered_at DESC", (iso(t),)):
        if best is not None and ts(r[2]) <= best:
            break
        if typed_answer(r[0], r[1]):
            best = ts(r[2])
            break
    return best


def _page_count(conn, now, before, judge, ladder):
    """보낸 순서 `before` 쪽(그 날 앞 `SENT_PAGE_DAYS` 날)의 보낸 요청 수 — 단계는 매기지 않는다."""
    until = _dt.datetime.combine(before, _dt.time())
    lo = iso(until - _dt.timedelta(days=SENT_PAGE_DAYS))
    hit = []

    def keep(raw, s):
        if s["at"] >= lo:
            hit.append(s["key"])
        return False
    _assemble(conn, now, until - _dt.timedelta(days=SENT_PAGE_DAYS), until, judge, ladder, keep_sent=keep)
    return len(hit)


def _hay_issue(raw, iid, start, deep=True):
    """이슈 하나의 찾기 글 — `#번호`·번호·제목, `deep` 이면 최신 리포트 결론(사슬 끝까지)·그 글 뒤 답 알림 제목도.
    받은 창구(기술지원·조수 창, 넘김의 `via`)는 얕게 — 그 창의 뒤 답·리포트가 같은 창의 앞 요청까지 맞히지 않게."""
    import myreq_stage
    parts = [f"#{iid}", str(iid), _issue_title(raw, iid)]
    if not deep:
        return parts
    for n in myreq_stage.chain_path(raw, iid):
        reps = raw["reports"].get(n) or []
        if reps:
            parts.append(reps[-1]["verdict"] or reps[-1]["title"])
    parts += [x["title"] for x in raw["notes"].get(iid, []) if x["at"] >= start]
    return parts


def _hay_unit(raw, u):
    parts = [u["title"]] + [m["tx"] for m in u["msgs"]]
    window = u["kind"] == "chunk" and u.get("field")
    parts += _hay_issue(raw, u["iid"], u["start"], deep=not window)
    if u["via"] != u["iid"]:
        parts += _hay_issue(raw, u["via"], u["start"], deep=False)
    return " ".join(p for p in parts if p).lower()


def search(conn, now, q, view, *, judge=None, ladder=None):
    """날짜 없이(모든 글) 묶은 뒤 낱말 모두가 「제목 · 내 글 · `#번호`·번호 · 이슈 제목 · 최신 리포트 결론 · 답 알림 제목」에 드는
    줄만, 새것부터 `SEARCH_MAX`. `view` 가 `sent` 면 보낸 순서 꼴, 아니면 결과 기준 꼴이고 `capped` 가 더 든다. 단계는 맞은 줄에만
    매긴다."""
    terms = (q or "").lower().split()
    if view == "sent":
        if not terms:
            return {"days": [], "more": 0, "next_before": None, "capped": False}
        hay = {}

        def keep_sent(raw, s):
            parts = [s["title"]] + [m["tx"] for m in s["msgs"]] + _hay_issue(raw, s["iid"], s["at"], deep=False)
            text = " ".join(p for p in parts if p).lower()
            if not hay:
                pair_units = units_of(raw, group(raw)[0])
                hay.update({u["key"]: _hay_unit(raw, u) for u in pair_units})
            text += " " + " ".join(hay.get(k, "") for k in s["units"])
            return all(t in text for t in terms)
        b, capped = _assemble(conn, now, None, None, judge, ladder, keep_sent=keep_sent, limit=SEARCH_MAX)
        return {"days": _days(b["sents"]), "more": 0, "next_before": None, "capped": capped}
    if not terms:
        return dict(_bands([], now), capped=False)
    b, capped = _assemble(conn, now, None, None, judge, ladder,
                          keep_unit=lambda raw, u: all(t in _hay_unit(raw, u) for t in terms), limit=SEARCH_MAX)
    return dict(_bands(b["units"], now), capped=capped)


def item(conn, now, key, *, judge=None, ladder=None):
    """줄 하나 — `u:` 면 그 결과 단위, `s:` 면 그 보낸 요청(`dests` 포함). `MSG_DAYS` 안에서 찾고, 없으면 모든 글에서 한 번 더.
    열쇠가 그대로 없으면 열쇠의 이슈·첫 글이 든 줄(`u:<꼴>:<이슈>:<글>` — 더 앞 쪽은 그 쪽 범위로 묶어 첫 글이 다를 수 있다,
    `s:<글>` — 그 글이 든 보낸 요청)로 찾는다. 없으면 None."""
    if not key or key[:2] not in ("u:", "s:"):
        return None
    unit, parts = key.startswith("u:"), key.split(":")
    if unit:
        iid, mid = (parts[2], parts[3]) if len(parts) == 4 else (None, None)
    else:
        iid, mid = None, (parts[1] if len(parts) == 2 else None)

    def near(r):
        return (iid is None or str(r["iid"]) == iid) and any(str(m["id"]) == mid for m in r["msgs"])

    def find(b, test):
        return next((r for r in (b["units"] if unit else b["sents"]) if test(r)), None)
    builds = [build(conn, now, since=now - _dt.timedelta(days=MSG_DAYS), judge=judge, ladder=ladder)]
    hit = find(builds[0], lambda r: r["key"] == key)
    if hit is not None:
        return hit
    builds.append(build(conn, now, since=None, judge=judge, ladder=ladder))
    for test in ((lambda r: r["key"] == key), near):
        for b in builds:
            hit = find(b, test)
            if hit is not None:
                return hit
    return None


def unsent(conn):
    """「내 요청」 맨 위 「보내기 전」 묶음 자료(이슈 #20289, 시안 판단 16) — 모든 이슈의 임시저장·예약 행에 이슈 제목(`title`)을
    붙인다. 예약을 보낼 시각 차례로 먼저, 임시저장을 id 차례로 뒤(`tracker.pre_chats` 와 같은 차례). 0건이면 빈 목록(화면이 안 그린다)."""
    # 일반 대화(`kind='chat'`, 이슈 #20544)의 보내기 전 글은 뺀다 — 그 대화는 이슈 목록에도 없고 이 묶음의 줄이 열 이슈 화면도 없다.
    # 대화 목록이 「계정 여유 기다림」으로 따로 보인다. 이슈 화면 세 보기(#20525 판 2)도 이 묶음을 싣는다. 행 없음(지워진 이슈)은 그대로 둔다
    return _rows(conn, "SELECT c.*, i.title FROM issue_session_chat c LEFT JOIN issue i ON i.id=c.issue_id"
                       " WHERE c.state IN ('kept','sched') AND COALESCE(i.kind,'')<>'chat' ORDER BY c.state='kept', c.due, c.id")
