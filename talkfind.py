"""대화 면 「이 대화에서 찾기」(이슈 #20301, 설계 `specs/2026-12-11-20253-pan3-relay-and-find.md` 4.1) — `GET /issues/<id>/talk/find`.

이 이슈의 모든 회차 전사·내 글·흐름의 이력 줄을 그 자리에서 훑는다. 통합 검색 색인(본문 색인·talk 캐시·mangru)은 쓰지 않는다 —
그 색인은 이슈 번호와 줄 열쇠를 갖지 않는다. 캐시도 두지 않는다. **아무것도 쓰지 않는다** — 읽기만 한다.

대상은 흐름(`talkflow.build`)이 그리는 것과 같다.
- 전사: `talkflow.threads` 가운데 `talkflow.drawable` 인 실, 같은 sid 는 처음 실 한 번(흐름과 같다). 회차 8MB 상한(`READ_CAP`)과
  무관하게 파일 전체를 읽는다. 하위 세션(`isSidechain`)·시스템·훅·thinking·`isMeta`·Esc 끊김·`<synthetic>` 답·도구 결과 행의 글은 뺀다.
  글 블록의 `<system-reminder>` 구획과 스킬 본문은 `talk.texts` 와 같이 뺀다.
- 내 글: `talkmine.items` 의 글 행 가운데 첫 같은 sid 실이 그려지는 것(말풍선 `m:<mid>`). 전사 쪽의 같은 글(표지 `MARK_RE`
  든 사람 줄)은 찾지 않는다 — 흐름이 그 줄을 말풍선 하나로 접으니 한 번만 맞는다. 실이 안 그려지는 글은 `[대화]` 로그가
  이력 줄로 남으므로 그 로그가 맞는다(짝 1·5, `talkflow.pair` 그대로).
- 이력: `timeline.events` 의 기록·결정·커밋·리포트·후속 줄과 첨부 줄 — `talkflow.build` 가 빼는 짝과 임시 조수 자식은 뺀다.
  결정 카드에 쓴 내 글은 `m:dec-<id>` 말풍선이다.

줄 열쇠(`k`)는 흐름 `data-k` 와 같다 — 세션 글 전사 `uuid`(한 행의 둘째 글 블록부터 `~2`…, `sessionchat._Keys`), 도구
`t:<tool_use id>`(호출 입력과 결과가 한 줄이라 한 곳), 내 글 `m:<mid>`, 결정 카드 글 `m:dec-<id>`, 이력 `talkview._hist_key`,
첨부 `a:<file id>`. 흐름은 한 번 그리기 안에서 같은 열쇠가 다시 나오면 `~n` 을 단다 — 회차가 서로 같은 uuid 를 나누면(실측 #2294
전사 44개 uuid 18,000개에 겹침 0) 창마다 붙는 수가 달라 맞출 수 없다."""
import json
import re
import time

import commits
import posted
import secretary_ledger
import sessionchat
import talk
import talkflow
import talkmine
import timeline
import tracker
import transcript

CAP = 200                 # 돌려주는 목록 상한(안전 막이 — 설계 5절). `total` 은 전체 수다
BUDGET_S = 5.0            # 한 요청 시간 상한(초). 넘으면 그때까지 찾은 것과 `partial`
EXCERPT = 160             # 발췌 글자 수(판단 40)
LEAD = 16                 # 맞은 자리 앞에 남기는 글자 수(판단 40)
LEAD_AT = 40              # 맞은 자리가 이 뒤면 앞을 「…」로 자른다(판단 40 「41자 뒤면」)
BODY = 1200               # 그 자리 펼치기 글자 수(판단 23)
BODY_LEAD = 200           # 펼치기가 맞은 자리를 품게 앞에 두는 글자 수
CHECK_EVERY = 64          # 후보 줄 몇 개마다 시간을 재나
SCOPES = ("text", "tool", "all")

_TAG_RE = re.compile(r"\[[^\]\n]{1,14}\]")       # 줄 머리 꼬리표 — 괄호 포함 16자 안(판단 40)
_SIDECHAIN = (b'"isSidechain":true', b'"isSidechain": true')


def words(q):
    """찾는 말 → 낱말 목록(소문자). `web/talkmine.js` `match` 와 같다 — 띄어 쓴 낱말, 빈 낱말은 버린다."""
    return [w for w in str(q or "").lower().split() if w]


def match(ws, hay):
    """낱말이 모두 `hay` 안에 있나(대소문자 무시, 판단 19). 빈 낱말 목록은 맞지 않는다."""
    if not ws:
        return False
    h = str(hay or "").lower()
    return all(w in h for w in ws)


def _first(ws, low):
    found = [i for i in (low.find(w) for w in ws) if i >= 0]
    return min(found) if found else 0


def excerpt(text, ws):
    """발췌 — 빈칸을 접은 한 줄에서 첫 맞은 낱말 앞뒤 약 `EXCERPT` 자. 맞은 자리가 `LEAD_AT` 자 뒤면 그 앞 `LEAD` 자부터 「…」,
    줄 머리 꼬리표(`[...]`, 16자 안)는 늘 남긴다(판단 40)."""
    s = " ".join(str(text or "").split())
    low = s.lower()
    pos = _first(ws, low) if len(low) == len(s) else 0
    if pos <= LEAD_AT:
        return s[:EXCERPT] + ("…" if len(s) > EXCERPT else "")
    start = pos - LEAD
    m = _TAG_RE.match(s)
    tag = m[0] + " " if m and m.end() <= start else ""
    return tag + "…" + s[start:start + EXCERPT] + ("…" if start + EXCERPT < len(s) else "")


def body(text, ws):
    """그 자리 펼치기 글(판단 23) — 줄바꿈을 살린 `BODY` 자. 맞은 자리가 그 밖이면 앞 `BODY_LEAD` 자부터 「…」."""
    s = str(text or "").strip()
    if len(s) <= BODY:
        return s
    low = s.lower()
    pos = _first(ws, low) if len(low) == len(s) else 0
    if pos + BODY_LEAD <= BODY:
        return s[:BODY] + "…"
    start = pos - BODY_LEAD
    return "…" + s[start:start + BODY] + ("…" if start + BODY < len(s) else "")


# ── 바이트 먼저 거르기 ────────────────────────────────────────────────────

def _token(w):
    """낱말 하나 → 줄 바이트(ASCII 만 소문자로 내린 것)에 반드시 들 조각, 없으면 b"".

    전사는 JSON 글이라 `"`·`\\`·제어 글자는 이스케이프로 들고, 그 밖의 글자는 UTF-8 그대로다(실측 #2294 — 한글 `\\uXXXX`
    이스케이프 0건, 1,177건은 모두 글 안의 역슬래시였다). 그래서 낱말을 같은 꼴로 이스케이프한다. `bytes.lower` 는 ASCII 만
    내리므로 ASCII 밖의 대소문자 글자(É 등)는 조각을 끊는다 — 남은 조각 가운데 가장 긴 것이 그 낱말의 거름이다(한글은 대소문자가
    없어 그대로 남는다).

    `"`·`\\` 에서 낱말을 먼저 끊는다 — 도구 입력의 중첩 값(dict·list)은 찾을 글에 `json.dumps` 로 들어가는데(`_input_text`) 전사
    줄에는 이스케이프 없는 JSON 그대로라, 따옴표·역슬래시가 든 낱말(`"done"`·`{"content":`)을 이스케이프한 조각은 그 줄에 없다.
    끊은 조각은 어느 꼴로 들어도 줄에 그대로 있다."""
    best = b""
    for frag in re.split(r'["\\]', w):
        esc = json.dumps(frag, ensure_ascii=False)[1:-1]
        runs, cur = [], []
        for ch in esc:
            if ch.isascii() or ch.lower() == ch.upper():
                cur.append(ch)
            else:
                runs.append("".join(cur))
                cur = []
        runs.append("".join(cur))
        best = max([best, *(r.encode() for r in runs)], key=len)
    return best


def _candidates(data, low, toks):
    """거름 조각이 모두 든 줄의 `(시작, 끝)` — 가장 긴 조각으로 자리를 찾고 나머지는 그 줄에서 본다. 조각이 없으면 모든 줄."""
    toks = sorted({t for t in toks if t}, key=len, reverse=True)
    if not toks:
        pos = 0
        while pos < len(data):
            end = data.find(b"\n", pos)
            end = len(data) if end < 0 else end
            yield pos, end
            pos = end + 1
        return
    head, rest = toks[0], toks[1:]
    pos = 0
    while True:
        i = low.find(head, pos)
        if i < 0:
            return
        s = low.rfind(b"\n", 0, i) + 1
        e = low.find(b"\n", i)
        e = len(low) if e < 0 else e
        pos = e + 1
        if not rest or all(t in low[s:e] for t in rest):
            yield s, e


# ── 전사 행 → 흐름 줄 재료 ───────────────────────────────────────────────

def _input_text(inp):
    """도구 호출 입력 → 찾을 글 — 글 값은 그대로, 그 밖은 JSON 한 줄."""
    if not isinstance(inp, dict):
        return json.dumps(inp, ensure_ascii=False) if inp else ""
    return "\n".join(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for v in inp.values())


def _clean(text):
    """글 블록 거르기(`talk.texts` 와 같다) — 스킬 본문은 버리고 `<system-reminder>` 구획을 뗀다."""
    if not isinstance(text, str) or text.lstrip().startswith(talk._SKILL_BODY):
        return ""
    return talk.strip_reminders(text).strip()


def _posted(kind, who, text, origin):
    """관제소가 넣은 글(`posted`, 이슈 #20899)의 누가 — 결정 답을 전한 글은 ''(접힌 줄이고 그 답은 결정 줄이나 내 말풍선이 맞는다),
    그 밖은 `session`. 관제소 글이 아니면 `who` 그대로."""
    post = posted.read({"t": "other", "who": kind, "text": text, "origin": origin}) if kind in ("human", "peer") else None
    return who if post is None else "" if post.kind == "answer" else "session"


def blocks(r):
    """전사 한 행 → 흐름이 그 행에서 그리는 줄 재료 `[(갈래, 열쇠, 누가, 글, 도구 이름, 도구 쪽)]`. 갈래는 `text`·`tool`,
    도구 쪽은 `input`·`result`(글 줄은 None). 흐름이 그리지 않는 행은 빈 목록. 갈래 판정은 `transcript.turns` 를 따른다 —
    터미널에서 친 사람 줄(턴 첫 줄이 아닌 `origin.kind == "human"`)은 `me`, 세션 답·발사 글(턴 첫 사람 줄 포함)·다른 세션 글은 `session`. 내 글 표지 든 줄은 빈 목록(말풍선이
    대신 맞는다). 도구 결과의 이름은 모르니 None 이다(`_scan` 이 앞 호출 행에서 채운다)."""
    if not isinstance(r, dict) or r.get("isSidechain"):
        return []
    t, uid = r.get("type"), str(r.get("uuid") or "")
    out = []
    if t == "assistant":
        if transcript._content_model(r) == transcript.SYNTHETIC:
            return []
        c = transcript._content(r)
        nsay = 0
        for b in (c if isinstance(c, list) else []):
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and isinstance(b.get("text"), str) and b["text"].strip():
                nsay += 1
                text = _clean(b["text"])
                if uid and text:
                    out.append(("text", uid if nsay == 1 else f"{uid}~{nsay}", "session", text, None, None))
            elif b.get("type") == "tool_use" and b.get("id"):
                out.append(("tool", f"t:{b['id']}", "tool", _input_text(b.get("input")), str(b.get("name") or ""), "input"))
        return out
    if t == "user":
        res = transcript._blocks(r, "tool_result")
        if r.get("toolUseResult") is not None or res:
            return [("tool", f"t:{b['tool_use_id']}", "tool", transcript._result_text(b), None, "result")
                    for b in res if b.get("tool_use_id")]
        text = "\n".join(transcript._texts(r)).strip()
        if text.startswith(transcript.INTERRUPT_HEAD) and not r.get("origin"):
            return []
        if transcript._mark_of(text):
            return []
        kind = transcript._kind_of(r)
        if kind == "human":
            # 턴 첫 사람 줄은 흐름의 「발사 글」이다(`transcript.turns` 의 `prompt`) — 그 뒤 사람 줄이 터미널에서 친 내 글이다
            who = "session" if r.get("turnPosition") == {"promptIndex": 1, "turnIndex": 1} else "me"
        elif kind == "peer":
            who, text = "session", transcript.strip_peer(text, r.get("origin"))
        elif not kind and not r.get("isMeta"):
            who = "session"
        else:
            return []
        who = _posted(kind, who, text, r.get("origin"))
        text = _clean(text)
        return [("text", uid, who, text, None, None)] if uid and who and text else []
    if t == "attachment":
        a = r.get("attachment") or {}
        if a.get("type") != "queued_command" or not isinstance(a.get("prompt"), str) or transcript._mark_of(a["prompt"]):
            return []
        kind = transcript._kind_of(a)
        if kind not in ("human", "peer"):
            return []
        text = transcript.strip_peer(a["prompt"], a.get("origin")) if kind == "peer" else a["prompt"]
        who = _posted(kind, "me" if kind == "human" else "session", text, a.get("origin"))
        text = _clean(text)
        return [("text", uid, who, text, None, None)] if uid and who and text else []
    return []


def _tool_name(data, low_start, tid, tries=8):
    """도구 결과 줄 앞에서 그 호출 행을 거꾸로 찾아 도구 이름 — 못 찾으면 "". 열쇠 글자(`"<id>"`)가 든 줄을 `tries` 개까지 풀어 본다."""
    needle = b'"' + tid.encode() + b'"'
    hi = low_start
    for _ in range(tries):
        i = data.rfind(needle, 0, hi)
        if i < 0:
            return ""
        s = data.rfind(b"\n", 0, i) + 1
        e = data.find(b"\n", i)
        hi = s
        try:
            r = json.loads(data[s:len(data) if e < 0 else e])
        except ValueError:
            continue
        for b in transcript._blocks(r, "tool_use") if isinstance(r, dict) else ():
            if b.get("id") == tid:
                return str(b.get("name") or "")
    return ""


def _scan(data, ws, toks, th, add, over):
    """전사 바이트 하나를 훑어 맞은 줄마다 `add(hit)`. `over()` 가 참이면 멈추고 False(덜 훑음)."""
    low = data.lower()
    tools = {}                                  # 도구 열쇠 → 맞은 hit(호출 입력과 결과가 한 줄이라 한 번만)
    n = 0
    for s, e in _candidates(data, low, toks):
        n += 1
        if n % CHECK_EVERY == 0 and over():
            return False
        line = data[s:e]
        if any(x in line for x in _SIDECHAIN):
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        ts = r.get("timestamp") if isinstance(r, dict) else None
        for kind, key, who, text, name, part in blocks(r):
            if not match(ws, text):
                continue
            if kind == "tool":
                old = tools.get(key)
                if old is not None:
                    old["tool_part"] = "both" if old["tool_part"] != part else part
                    continue
                if name is None:
                    name = _tool_name(data, s, key[2:])
            ms = transcript._ms(ts)
            hit = {"round": th["n"], "sid8": th["sid8"], "k": key, "at": _local(ms), "ms": ms, "who": who,
                   "tool_name": (name or "") if kind == "tool" else "", "kind": kind,
                   "tool_part": part, "label": "", "excerpt": excerpt(text, ws), "body": body(text, ws)}
            if kind == "tool":
                tools[key] = hit
            add(hit)
    return True


def _local(ms):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ms / 1000)) if ms is not None else ""


# ── 이력·내 글 ────────────────────────────────────────────────────────────

def _round_at(ths, at):
    """지역 시각 → 그 시각에 돌던 회차 `(n, sid8)` — 그 시각보다 늦지 않게 뜬 마지막 실, 없으면 `(None, "")`."""
    got = (None, "")
    for t in ths:
        if t.get("at") and at and timeline.norm(t["at"]) <= at:
            got = (t["n"], t["sid8"])
    return got


def _hist_text(conn, ev):
    """이력 사건 → (그 줄을 그리나, 찾을 글). `talkflow.build` 의 이력 거르기와 같은 규칙이다."""
    k, row = ev["kind"], ev.get("row") or {}
    if k == "log":
        tl = talkflow.temp_line(conn, row.get("text") or "")
        return True, (f"{tl['first']}\n{tl['ask']}" if tl is not None else row.get("text") or "")
    if k == "dec_q":
        return True, "\n".join(str(d.get("title") or "") for d in ev["rows"])
    if k == "dec_a":
        return True, "\n".join(f"{d.get('title') or ''} → {d.get('answer') or ''}" for d in ev["rows"])
    if k == "commit":
        return True, str(row.get("subject") or "")
    if k == "commits":
        return True, "\n".join(str(r.get("subject") or "") for r in ev.get("rows") or [row])
    if k == "report":
        return True, f"{row.get('title') or ''}\n{row.get('verdict') or ''}"
    if k == "child":
        return True, str(row.get("title") or "")
    return False, ""


def _history(conn, iid, issue, ths, shown, ws, add):
    """이력 줄과 결정 카드에 쓴 내 글을 찾아 `add`. 짝(`talkflow.pair`)으로 빠지는 로그는 `talkflow.build` 와 같이 뺀다 — 말풍선이
    그려진 글(`shown`)의 로그만 빠지고, 못 그린 글의 로그는 이력 줄로 남는다."""
    import decisions                # 늦은 import — decisions 가 ui 를 싣는다
    import talkview                 # 늦은 import — 이력 열쇠(`_hist_key`)는 그리는 쪽이 정본이다
    evs = timeline.events(conn, iid, found=commits.remembered(iid))
    logs = list(reversed(tracker.logs(conn, iid)))
    allc = [dict(r) for r in conn.execute("SELECT * FROM issue_session_chat WHERE issue_id=? ORDER BY id", (int(iid),))]
    chats = tracker.talk_chats(conn, iid)
    paired = talkflow.pair({"logs": logs, "events": evs, "chats": chats, "threads": ths,
                            "leases": tracker.leases_of(conn, iid), "decisions": tracker.decisions(conn, iid),
                            "field": talkflow.field_issue(issue)})
    me = None

    def put(key, who, at, text, label=""):
        at = timeline.norm(at)
        n, sid8 = _round_at(ths, at)
        ms = talkflow._local_ms(at)
        add({"round": n, "sid8": sid8, "k": key, "at": at, "ms": ms, "who": who, "tool_name": "", "kind": "text",
             "tool_part": None, "label": label, "excerpt": excerpt(text, ws), "body": body(text, ws)})

    for ev in evs:
        if ev["kind"] == "child" and secretary_ledger.is_temp(ev["row"]):
            continue
        if ev["kind"] == "log":
            lid = ev["row"]["id"]
            if lid in paired["drop_logs"] and (lid not in paired["log_mid"] or paired["log_mid"][lid] in shown):
                continue
        if ev["kind"] == "dec_q":
            left = [r for r in ev["rows"] if r["id"] not in paired["drop_dec"]]
            if not left:
                continue
            ev = dict(ev, row=left[0], rows=left)
        if ev["kind"] == "dec_a":
            me = me if me is not None else decisions.mine_login(conn)
            mine = [(d, decisions.typed_text(d, me)) for d in ev["rows"]]
            for d, typed in mine:
                if typed and match(ws, typed):
                    put(talkflow.DEC_MINE_KEY.format(id=int(d["id"])), "me", d.get("answered_at") or ev["at"], typed,
                        talkmine.DEC_WHO.format(iid=int(d.get("issue_id") or iid), seq=int(d.get("seq") or 0)))
            left = [d for d, typed in mine if not typed]
            if not left:
                continue
            ev = dict(ev, rows=left)
        drawn, text = _hist_text(conn, ev)
        if drawn and match(ws, text):
            put(talkview._hist_key(ev), "log", ev["at"], text)
    sent = {int(f) for c in allc for f in (c.get("fids") or "").split(",") if f.isdecimal()}
    for r in tracker.files_for(conn, iid):
        if r.get("evidence") or r["id"] in sent:
            continue
        if match(ws, r.get("name") or ""):
            put(f"a:{r['id']}", "log", r.get("created"), r.get("name") or "")


def _mine(conn, iid, issue, ths, ws, add):
    """내 글(말풍선 `m:<mid>`)을 찾아 `add` → 그려지는 글 mid 집합. 첫 같은 sid 실이 그려지는 글만 든다 — 그렇지 않은 글은 흐름에
    말풍선이 없다(로그가 남으면 `_history` 가 그 로그로 맞춘다). 열쇠·이름표는 내 글 목록과 같은 `talkmine._keys` 다. 취소한 글은
    말풍선도 로그도 흐름에 안 서서(이슈 #20705) 안 찾는다. 찾을 글은 `web/talkmine.js` `match` 와 같이 글과
    첨부 이름이다."""
    rows = tracker.talk_chats(conn, iid)
    keys = talkmine._keys(conn, iid, issue, rows, ths)
    files = sessionchat.chat_files(conn, iid, rows)
    first = {}
    for t in ths:
        if t["sid"]:
            first.setdefault(t["sid"], t)
    shown = set()
    for c in rows:
        t = first.get(c["sid"])
        if t is None or not talkflow.drawable(t):
            continue
        shown.add(c["mid"])
        if sessionchat.cancelled(c):
            continue
        key, label = keys[c["mid"]]
        fids = [int(f) for f in (c.get("fids") or "").split(",") if f.isdecimal()]
        hay = "\n".join([c.get("text") or ""] + [files[f][0] for f in fids if f in files])
        if match(ws, hay):
            at = timeline.norm(c["created"])
            add({"round": t["n"], "sid8": t["sid8"], "k": key, "at": at, "ms": talkflow._local_ms(at), "who": "me",
                 "tool_name": "", "kind": "text", "tool_part": None, "label": label,
                 "excerpt": excerpt(hay, ws), "body": body(hay, ws)})
    return shown


# ── 찾기 ──────────────────────────────────────────────────────────────────

def _empty(scope, rounds=()):
    return {"q": "", "scope": scope, "hits": [], "total": 0, "text_hits": 0, "tool_hits": 0, "capped": False,
            "partial": False, "unread_rounds": [], "rounds": list(rounds)}


def find(conn, iid, q, scope="text", *, agents=None, registry=None, path_for=transcript.path_for,
         clock=time.monotonic, budget=BUDGET_S, cap=CAP):
    """이 이슈 대화에서 `q` 찾기 → 응답 dict, 없는 이슈면 None. **아무것도 쓰지 않는다.**

    `scope` 는 `text`(기본)·`tool`·`all`, 그 밖은 `text`. 낱말이 없으면 빈 결과. 응답 칸(설계 4.1):
    `hits` — 새 것부터 `cap` 곳, 항목 `{"round", "sid8", "k", "at", "who", "tool_name", "excerpt", "body"}` 와 덧칸 `kind`(`text`·`tool`)·
    `tool_part`(`input`·`result`·`both`, 글 줄은 None)·`label`(내 글 이름표, 이력은 "")·`ms`(정렬 시각). `who` 는 `me`·`session`·
    `log`·`tool`. `round` 는 그 줄의 회차(전사·내 글은 그 실, 이력·첨부는 그 시각에 돌던 회차 — 첫 회차 앞이면 None).
    `total`(고른 범위의 맞은 수 전체)·`text_hits`·`tool_hits`(범위와 상관없이 늘 센다)·`capped`(`total > cap`)·`partial`(시간 상한에
    걸렸다 — 그때까지 찾은 것)·`unread_rounds`(읽지 못한 전사의 회차)·`rounds`(`[{"n", "sid8", "at", "drawable"}]` — 회차 머리 재료).
    전사는 새 회차부터 훑는다 — 시간이 모자라면 옛 회차가 빠진다."""
    scope = scope if scope in SCOPES else "text"
    issue = tracker.get(conn, iid)
    if issue is None:
        return None
    ws = words(q)
    if not ws:
        return _empty(scope)
    deadline = clock() + budget
    ths = talkflow.threads(conn, iid, agents=agents, registry=registry, path_for=path_for)
    out = _empty(scope, [{"n": t["n"], "sid8": t["sid8"], "at": t["at"], "drawable": talkflow.drawable(t)} for t in ths])
    out["q"] = str(q)
    found = []
    issue = dict(issue)
    shown = _mine(conn, iid, issue, ths, ws, found.append)
    _history(conn, iid, issue, ths, shown, ws, found.append)
    toks = [_token(w) for w in ws]
    seen, order = set(), []
    for t in ths:
        if t["sid"] not in seen and talkflow.drawable(t):
            seen.add(t["sid"])
            order.append(t)

    def over():
        return clock() > deadline

    for t in reversed(order):
        if over():
            out["partial"] = True
            break
        try:
            with open(t["path"], "rb") as f:
                data = f.read()
        except OSError:
            out["unread_rounds"].append(t["n"])
            continue
        if not _scan(data, ws, toks, t, found.append, over):
            out["partial"] = True
            break
    out["unread_rounds"].sort()
    out["text_hits"] = sum(1 for h in found if h["kind"] == "text")
    out["tool_hits"] = sum(1 for h in found if h["kind"] == "tool")
    chosen = [h for h in found if scope == "all" or h["kind"] == scope]
    chosen.sort(key=lambda h: (h["ms"] is not None, h["ms"] or 0), reverse=True)
    out["total"] = len(chosen)
    out["capped"] = len(chosen) > cap
    out["hits"] = chosen[:cap]
    starts = {}
    for r in out["rounds"]:
        starts.setdefault(r["n"], r["at"])
    for h in out["hits"]:
        h["round_at"] = starts.get(h["round"])          # 회차 머리 「n회차 · MM-DD HH:MM 시작」(시안 판단 21, talkmine 항목과 같은 칸)
    return out


def render(conn, iid, q, scope, **kw):
    """GET /issues/<id>/talk/find → (코드, JSON 몸). 없는 이슈 404 `""`."""
    got = find(conn, iid, q, scope, **kw)
    if got is None:
        return 404, ""
    return 200, json.dumps(got, ensure_ascii=False)
