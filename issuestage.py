"""issuestage — 이슈의 단계와 행 앞자리 표지·까닭(이슈 #20145 2회차 시안 4~7절). 순수 — DB·git·파일을 열지 않는다.

정본은 `specs/2026-12-09-one-list-20145-mockups/r2/decisions.md` 다. 판정 둘이 있다.

- `judge(f)` — 이슈의 단계(4절 사다리). 지금 회차의 세션 원장이 아니라 이슈에 남는 사실(판 장부, 그 이슈 자신의 머지 요청, 작업 폴더,
  합격선)을 읽어 「설계 · 구현 · 머지 · 내보내기」 네 칸과 앞뒤 낱말(「시작 전」·「쓸 수 있음」·「끝남」·「단계 모름」)을 낸다. 재료는
  부르는 쪽(`flow.collect` 의 `stage_facts`)이 모으고 `flow.rows` 가 행에 싣는다. 사슬의 다른 이슈는 보지 않는다(판단 6).
- `lead(x)` — 행 앞자리 표지와 꼬리 까닭(6절 겹침 차례, 5절 문제 목록, 7절 꼬리 낱말). `flow._row_for_issue` 가 그 자리에서 아는
  사실을 넘긴다. `finish(row)` 가 단계를 실은 뒤 단계에 기대는 덧말(「안 닫힘」)과 코드 단계의 배포 실패를 더한다.

표지 키: bad 문제 · me 내 차례 · work 일하는 중 · quiet 조용함(일하는 중의 회색) · wait 기다림 · done 끝남 · "" 빈 것."""
import re

import secretary_ledger

STEPS = ("설계", "구현", "머지", "내보내기")
NOT_YET = "시작 전"
USABLE = "쓸 수 있음"
UNKNOWN = "단계 모름"
ENDED = "끝남"
# 단계 열이 없는 이슈(4절 차례 1) — 끝이 정해진 일이 아니다. 기술지원 창·조수·임시 조수. `FIELD_TAG` 는 `fieldstart.FIELD_TAG` 와 같은 글(시험이 잰다)
FIELD_TAG = "기술지원"
NO_STAGE_TAGS = (FIELD_TAG, secretary_ledger.TAG, secretary_ledger.TEMP_TAG)
# 「설계」와 「구현」을 가르는 잣대(판단 3) — 이 꼴만 고친 것은 문서다
DOC_DIRS = ("specs", "plans", "docs")
ACCEPT_BEGIN = "<!-- 합격선:시작 -->"           # `issues.SCOPE_BEGIN` 과 같은 글(시험이 잰다)
_ACCEPT_RE = re.compile(rf"^{re.escape(ACCEPT_BEGIN)}[ \t]*\r?$", re.M)
_OPEN = ("waiting", "approved", "running", "failed")    # 머지 단계에 선 요청 — 승인 대기·차례·도는 중·실패

# 표지(12절 아이콘 표) — (아이콘, 읽는 이름, 까닭 글 색 `.st-*` 꼬리)
MARKS = {"bad": ("warning", "문제", "bad"), "me": ("person", "내 차례", "warn"),
         "work": ("progress_activity", "진행 중", "ok"), "quiet": ("progress_activity", "조용함", "mute"),
         "wait": ("schedule", "기다림", "mute"),
         # 막힘(이슈 #20361) — 닫혔는데 일이 안 끝났거나(「일 아직」) 인계로 닫혔는데 받은 이슈를 못 찾은 행. 색은 글 색(`text`)이라 채움 없다
         "block": ("block", "막힘", "text"), "done": ("check", "끝남", "mute"),
         # 관제소가 깨울 한도 세션(이슈 #20290 시안 판단 25) — 흐린 `token`. 사람 몫 한도 행은 빨간 `warning`(bad)이다
         "lim": ("token", "계정 한도", "mute"),
         # 닿지 않는 PC 의 세션(이슈 #20676) — 일하는 중이던 행의 표지. 세션 목록 머리의 한 줄과 같은 아이콘이다
         "lost": ("cloud_off", "모름", "mute")}
NOT_CLOSED = "안 닫힘"
WORKING = "일하는 중"
# 머지 요청이 실패했고 그 요청의 수리 세션이 일하는 중인 이슈 행의 까닭(이슈 #20277) — 「머지 실패」 글을 대신한다. 표지는 그대로 빨강이다
MQ_REPAIR = "머지 큐 수리 중"


# ── 단계(4절) ────────────────────────────────────────────────────────────────

def is_doc(path):
    """문서 파일인가 — `specs/`·`plans/`·`docs/` 아래이거나 `.md`. 경로는 저장소 뿌리에서 본 꼴(`git diff --name-only`)."""
    p = (path or "").strip().strip('"')
    return p.split("/", 1)[0] in DOC_DIRS or p.lower().endswith(".md")


def classify(paths):
    """고친 파일 목록 → "code"(문서 아닌 파일이 하나라도) · "doc"(문서만) · "none"(아무것도 안 고쳤다)."""
    paths = [p for p in paths if (p or "").strip()]
    if not paths:
        return "none"
    return "doc" if all(is_doc(p) for p in paths) else "code"


def has_accept(body):
    """본문에 합격선 구획이 있나(0열 단독 표지 줄)."""
    return bool(_ACCEPT_RE.search(body or ""))


def no_stage(tags):
    tags = tags.split(",") if isinstance(tags, str) else (tags or ())
    return any(t in NO_STAGE_TAGS for t in tags)


def _out(word, d=-1, c=-1, p=None, why=""):
    """단계 dict — w 낱말, name 이름(수 없이), d 꽉 찬 칸 수, c 지금 칸(없으면 -1), p 구현 칸의 (착지 판, 하기로 한 판), tip 올림 글."""
    name = word.split(" ", 1)[0] if word.startswith("구현") else word
    if c < 0 and d < 0:
        tip = word + (f" — {why}" if why else "")
    else:
        parts = []
        for i, n in enumerate(STEPS):
            if i == c:
                extra = f"(판 {p[1]}개 가운데 {p[0]}개 착지)" if p else ""
                parts.append(f"{n} 하는 중{extra}")
            else:
                parts.append(f"{n} {'끝남' if i < d else '아직'}")
        tip = " · ".join(parts)
    return {"w": word, "name": name, "d": d, "c": c, "p": p, "tip": tip,
            "dim": word in (NOT_YET, UNKNOWN, ENDED)}


def _latest_per_repo(reqs):
    last = {}
    for r in sorted(reqs, key=lambda r: int(r["id"])):
        last[r.get("repo") or ""] = r
    return list(last.values())


def _pan_no(r):
    try:
        return max(int(r.get("pan") or 0), 0)
    except (TypeError, ValueError):
        return 0


def judge(f):
    """이슈의 단계(4절 사다리 — 위에서부터 먼저 맞는 줄이 이긴다). 단계 열이 없는 이슈는 None.

    f(재료, 없는 열쇠는 비었다고 본다):
      tags 태그 목록 · closed 닫혔나 · sess_n 이 관제소가 띄운 세션 수 · live 산 세션이 있나
      pans 판 장부(`pan_ledger.parse_ledger`, 없으면 None) · reqs 그 이슈 자신의 머지 요청(id·state·pan·repo)
      docs 문서만 담은 요청 id 집합 · code 셀 요청의 끝남 뒤 단계(`codestage.issue_stage`, 못 쟀으면 None)
      folder 작업 폴더 — None 없음 · "?" 못 읽음 · "code"·"doc"·"none"(`classify`) · accept 합격선이 있나
      other 이 관제소에서 띄운 적 없이 다른 사람이 맡아 진행 중인 팀 이슈인가"""
    if no_stage(f.get("tags")):
        return None
    closed, folder, docs = bool(f.get("closed")), f.get("folder"), set(f.get("docs") or ())
    every = list(f.get("reqs") or ())
    live_reqs = [r for r in every if (r.get("state") or "") != "canceled"]
    pans = f.get("pans")
    ledger = bool(pans)
    plan = [p for p in (pans or ()) if p.state != "안 함"]          # 「안 함」 판은 앞뒤 수에서 다 뺀다(판단 5)
    hit = {_pan_no(r) for r in live_reqs if r.get("state") == "merged" and _pan_no(r)}
    n = sum(1 for p in plan if p.state == "끝남" or p.k in hit)      # 장부와 머지 기록이 어긋나면 더 나아간 쪽
    N = len(plan)
    left = N - n
    # 장부 없는 열린 이슈는 문서만 담은 요청을 단계로 안 친다. 닫힌 이슈는 친다 — 문서가 결과물인 이슈는 닫히면 「쓸 수 있음」이다
    counted = live_reqs if (ledger or closed) else [r for r in live_reqs if int(r["id"]) not in docs]
    landed = any(r.get("state") == "merged" for r in counted)
    pending = any((r.get("state") or "") in _OPEN for r in _latest_per_repo(counted))
    part = (n, N) if N >= 2 else None

    # 2 남은 일이 없다
    if closed or (ledger and N and not left) or (not ledger and landed and folder in (None, "none", "doc")):
        return _done_stage(f.get("code"), counted)
    # 3 머지
    if (not ledger or left <= 1) and pending:
        return _out("머지", 2, 2)
    # 4 구현 — 착지했는데 일이 남았다, 판이 둘 이상 남은 채 요청이 걸렸다, 폴더나 브랜치에 문서 아닌 파일을 고쳤다
    branch_code = any(int(r["id"]) not in docs for r in every)
    if ((landed and ledger and left) or (ledger and left >= 2 and pending) or folder == "code"
            or (branch_code and not (not ledger and landed))):
        return _out("구현" + (f" {n}/{N}판" if part else ""), 1, 1, part if part and n else None)
    # 5 단계 모름 — 폴더가 있는데 못 읽었다, 남의 관제소에서 도는 팀 이슈
    sess_n = int(f.get("sess_n") or 0)
    if folder == "?":
        return _out(UNKNOWN, why="작업 폴더를 못 읽었다")
    if not sess_n and f.get("other"):
        return _out(UNKNOWN, why="다른 사람이 자기 관제소에서 진행 중이다")
    # 6 시작 전
    if not sess_n:
        return _out(NOT_YET, why="띄운 세션이 없다")
    # 7 설계 — 코드를 고치기 전(읽기·재현·시안·합격선·계획)
    if f.get("live") or folder in ("doc", "none") or any(int(r["id"]) in docs for r in every) or f.get("accept"):
        return _out("설계", 0, 0)
    # 8 띄운 적은 있는데 흔적이 하나도 없다
    return _out(UNKNOWN, why="띄운 적은 있는데 작업 폴더도 머지도 합격선도 없다")


def _done_stage(code, counted):
    """남은 일이 없는 이슈의 낱말 — 저장소마다 가장 늦은 요청을 보고 가장 덜 간 것이 정한다(`codestage.issue_stage` 의 차례)."""
    if not counted:
        return _out(ENDED, why="내보낼 코드 없이 끝났다")
    by_id = {int(r["id"]): r for r in counted}
    if code is None:
        if any((r.get("state") or "") in _OPEN for r in _latest_per_repo(counted)):
            return _out("머지", 2, 2)
        return _out(UNKNOWN, why="끝 단계를 못 쟀다")
    if code.get("none") or not code.get("worst"):
        return _out(ENDED, why="내보낼 코드 없이 끝났다")
    w = code["worst"]
    if w["k"] == "ok":
        return _out(USABLE, 4, -1)
    if w["k"] == "none":
        return _out(UNKNOWN, why=w.get("det") or "끝 단계를 못 쟀다")
    if (by_id.get(int(w["rid"])) or {}).get("state") != "merged":
        return _out("머지", 2, 2)
    return _out("내보내기", 3, 3)


# ── 앞자리 표지와 까닭(5~7절) ──────────────────────────────────────────────

_ASK = ("decision", "card", "perm", "ask", "held", "acct")   # 답하면 넘어가는 세션의 물음(6절 차례 1) — acct 는 계정 확인 창(#20450)
_PROBLEM_WAIT = ("limit", "blocked")                    # 세션이 멎었고 사람이 손대야 풀린다(5절)
_TOOL_LINE = re.compile(r"^(?:Running|Ran|Reading|Read|Editing|Edit|Writing|Write|Searching|Search|Bash|Grep|Glob)\b")
_SUB = re.compile(r"^하위 작업(?: (\d[^·]*?))?(?: · .*)?$")


def dur(m):
    """분 → 「N분」·「H시간 M분」·「D일 H시간」(`sessionlist.dur_text` 와 같은 꼴 — 시험이 잰다)."""
    m = max(0, int(m or 0))
    if m < 60:
        return f"{m}분"
    if m < 1440:
        h, mm = divmod(m, 60)
        return f"{h}시간 {mm}분" if mm else f"{h}시간"
    d, h = divmod(m // 60, 24)
    return f"{d}일 {h}시간" if h else f"{d}일"


def _since(word, mins):
    """까닭 낱말 뒤 「언제부터」 — 1분이 안 됐거나 모르면 낱말만."""
    return f"{word} {dur(mins)} 전" if mins else word


def work_words(status):
    """일하는 세션의 글(판단 17) — 도구 줄 원문은 「일하는 중」, 「하위 작업 n분 · 남은 n」은 「하위 작업 중 n분」(1분 안이면 수 없이),
    「곧 끝남」은 뺀다. 세션이 쓴 글은 그대로다."""
    s = (status or "").strip()
    m = _SUB.match(s)
    if m:
        dur = (m.group(1) or "").strip()
        return "하위 작업 중" + (f" {dur}" if dur and not dur.startswith("0") else "")
    s = " · ".join(p for p in s.split(" · ") if p and p != "곧 끝남" and not p.startswith("남은 "))
    if not s or _TOOL_LINE.match(s):
        return WORKING
    return s


def lead(x):
    """`_lead` 에 다시 챙길 날(이슈 #20147 판단 7·19)을 얹는다. 까닭이 챙길 차례뿐인 행(`rc_line`, 「챙길 차례 8일 지남 · 제품 담당 확인
    · 50일째」)은 내 차례 표지에 앞 낱말이 까닭, 나머지가 덧말 하나다 — 다른 판정보다 앞선다(`flow._row_for_issue` 가 내 차례로 옮겼다).
    다른 까닭이 있는 행은 그 판정 뒤 덧말 끝에 `rc_tail`(「챙길 차례 오늘 · 배포 일정 회신」)이 붙는다."""
    line = x.get("rc_line") or ""
    if line:
        head, _sep, rest = line.partition(" · ")
        return "me", head, [p for p in (rest, x.get("rc_work") or "") if p]
    k, why, note = _lead(x)
    if x.get("rc_tail"):
        note = list(note) + [x["rc_tail"]]
    return k, why, note


def asks(x):
    """6절 차례 1(세션의 물음·질문 카드·권한 요청·글 승인, 밀어 두지 않은 결정, 머지 승인 대기)로 표지가 정해졌나 — 목록 수(`flow_view.tab_counts`)가
    고정한 행 가운데 「물음」을 가르는 재료다(r2 8.2). 세션 상태를 받는 중인 행은 아니다."""
    return not x.get("pending") and bool(_answer(x))


def _lead(x):
    """행 하나의 (표지, 까닭, 덧말 목록) — 6절 차례(먼저 맞는 줄이 이긴다). x 는 `flow._row_for_issue` 가 넘기는 사실이다:

      field 기술지원 창인가 · closed · pending(세션 상태 받는 중) · bucket · group·kind(대표 세션) · wait_text · work_text
      wait_min · relaunch · asked(물음으로 세웠다)·ask_age · answer·dc·deferred(열린 결정, 모두 밀어 뒀나) · lstate(최신 요청)
      fail_word(「머지 실패 · 큐 N 까닭」, 없으면 "") · repair_rid(그 요청의 수리 세션이 일하는 중이면 그 큐 번호) · approved_rid · recv(보낸 사람) · tk·bcode·turn_word·turn_short·turn_min(사슬 갈래와 그
      시각에서 지난 분) · round_text(「띄울 차례 · n회차 끝남」) · round_old(7일 넘어 대기에 섰다) · blockers · tag_word · hold_text ·
      stopped_text · quiet_resv(조용한 세션 뒤에 걸린 예약의 글) · waits_on(그 예약이 기다리는 대상) · pc_wait(그 이슈의 시험이나 머지 게이트가 기다리는 PC 자리의 글, 이슈 #20631 — 줄이 켜졌으면 줄의 순번·까닭이나 도는 글, 이슈 #2669) · pc_run(그 글이 도는 시험의 것인가) · manual · closed_text(「닫힘 n 전」) · layer"""
    if x.get("pending"):
        return "", x.get("pending_text") or "", []
    problems = _problems(x)
    me1 = _answer(x)
    if me1:
        return "me", me1, [problems[0][1]] if problems else []
    if problems:
        m, word = problems[0]
        note = [WORKING] if x.get("group") in ("work", "unknown") and word != MQ_REPAIR else []
        return m, word, note
    if x.get("lim") == "console":           # 「계정 한도」 구획 — 까닭은 깨울 때(「00:00 깨움」, 이슈 #20290)
        return "lim", x.get("wait_text") or "", []
    group = x.get("group")
    if x.get("pc_wait"):                   # 세션은 시험을 기다릴 뿐이라 무엇을 기다리나가 까닭, 하는 일은 덧말이다
        mark = "work" if x.get("pc_run") else "wait"       # 줄이 켜졌으면 도는 시험도 여기로 온다(이슈 #2669)
        return mark, x["pc_wait"], [work_words(x.get("work_text"))] if group == "work" else []
    if group == "work":
        w = x.get("work_text") or ""
        if x.get("quiet_resv"):             # 세션은 조용하고 남은 일은 예약뿐 — 무엇을 기다리나가 까닭, 조용한 시간은 덧말이다(이슈 #20537)
            return "wait", x["quiet_resv"], [w] if w else []
        return ("quiet" if w.startswith("조용함") or x.get("kind") == "idle" else "work"), work_words(w), []
    if group == "unknown":
        return "", x.get("work_text") or "상태 모름", []
    if x.get("lstate") == "running":
        return "work", "게이트 도는 중" + (f" · {x['gate_note']}" if x.get("gate_note") else ""), []
    turn4 = _turn4(x)
    if turn4:
        return ("" if x.get("field") else "me"), turn4, []
    waited = _waiting(x)
    if waited:
        return "wait", waited, []
    if x.get("closed"):
        return "done", x.get("closed_text") or "닫힘", []
    return "", _quiet_word(x), []


def _answer(x):
    """6절 차례 1 — 답하면 넘어가는 것. 모두 밀어 둔 결정은 여기가 아니다(차례 5)."""
    k = x.get("kind")
    if x.get("group") == "wait" and not x.get("relaunch") and k in _ASK:
        if k == "decision":
            return _decision_word(x) if not x.get("deferred") else ""
        return x.get("wait_text") or ""
    if x.get("asked"):
        return " ".join(p for p in ("물음 · 세움", x.get("ask_age") or "") if p)
    if x.get("answer") and not x.get("deferred"):
        return _decision_word(x)
    if x.get("lstate") == "waiting":
        return "승인 대기"
    return ""


def _decision_word(x):
    n = int(x.get("dc") or 0)
    return f"결정 {n}건 답 기다림" if n else "결정 답 기다림"


def _problems(x):
    """5절 문제 — [(표지, 까닭)] 급한 차례. 표지는 늘 bad 다."""
    out = []
    bcode, tk, k = x.get("bcode") or "", x.get("tk") or "", x.get("kind")
    if (x.get("relaunch") and not x.get("merging")) or bcode == "B3":
        mins = x.get("turn_min") if bcode == "B3" and x.get("turn_min") is not None else x.get("wait_min")
        out.append(("bad", _since("회차가 끊김", mins)))
    if bcode == "B1":
        out.append(("bad", _since("자동 발사가 막힘", x.get("turn_min"))))
    if bcode == "B4":
        import chain_state
        short = x.get("turn_short") or ""
        out.append(("bad", "담당이 비어 안 뜸" if chain_state.B4_UNASSIGNED in short else short or "기다리던 것이 안 옴"))
    if tk == "past":
        out.append(("bad", " · ".join(p for p in (x.get("turn_word"), x.get("turn_short")) if p)))
    if x.get("fail_word"):
        out.append(("bad", MQ_REPAIR if x.get("repair_rid") else x["fail_word"]))
    if x.get("group") == "wait" and k in _PROBLEM_WAIT and x.get("lim") != "console":     # 관제소가 깨울 한도 행은 문제가 아니다
        out.append(("bad", x.get("wait_text") or ""))
    return out


def _turn4(x):
    """6절 차례 4 — 띄울 차례, 닫을 차례, 닫을지 정할 차례, 받은 요청, 사람이 띄울 판(이슈 #20579). 7일 넘어 대기에 선 회차 끝은 아니다(차례 7)."""
    if x.get("recv"):
        return f"받은 요청 · {x['recv']}"
    if x.get("manual_me"):
        return x.get("turn_word") or ""
    if x.get("round_old"):
        return ""
    tk, bcode = x.get("tk") or "", x.get("bcode") or ""
    if tk == "close":
        return "닫을 차례"
    if bcode == "B2":
        return " · ".join(p for p in (x.get("turn_word"), x.get("turn_short")) if p)
    if x.get("round_text"):
        return x["round_text"]
    return ""


def resv_words(word, short, waits_on=""):
    """예약의 까닭 글. 깨울 대상이 남았으면 대상이 날짜보다 앞이다 — 폰의 한 줄 꼬리는 뒤가 잘리고, 멈춘 까닭은 날짜가 아니라 대상이다
    (이슈 #20537). 그 밖은 「예약 12-13 · 뜨면 먼저: …」 그대로다."""
    return " · ".join(p for p in ((waits_on, word) if waits_on else (word, short)) if p)


def _waiting(x):
    """6절 차례 5 — 예약, 선행·머지·push·자리 기다림, 머지 차례, 밀어 둔 결정."""
    if x.get("bucket") == "resv" or x.get("tk") in ("resv", "wait"):
        return resv_words(x.get("turn_word"), x.get("turn_short"), x.get("waits_on") if x.get("tk") == "resv" else "")
    if x.get("deferred") and int(x.get("dc") or 0):
        return f"밀어 둔 결정 {int(x['dc'])}건"
    if x.get("blockers"):
        return f"선행 #{x['blockers'][0]} 기다림"
    if x.get("tag_word"):
        return x["tag_word"]
    if x.get("lstate") == "approved":
        return "머지 차례" + (f" · 큐 {x['approved_rid']}" if x.get("approved_rid") else "")
    return ""


def _quiet_word(x):
    """6절 차례 7 — 안 띄움, 사람이 띄울 판, 보류, 세움, 상태 모름, 7일 넘은 회차 끝. 표지 없이 글만."""
    for key in ("hold_text", "stopped_text"):
        if x.get(key):
            return x[key]
    if x.get("round_old"):
        return x.get("round_text") or ""
    return ""


def finish(row):
    """단계를 실은 뒤의 손질 — 코드 단계(`row["own_code"]`, 그 이슈 자신의 머지)가 말하는 내보내기와, 단계에 기대는 덧말.

    - 머지된 코드의 배포·push 가 실패했으면 산 세션이 없을 때 문제(5절), 있으면 덧말이다. 돌고 있으면 일하는 중, 기다리면 기다림이다
      (7절 「배포 전·배포 중」 — 닫힌 이슈도 같고 흐린 행이라 회색). 뒤 글이 까닭이다.
    - 닫힌 행의 까닭 앞에 코드 단계의 근거(「관제소 10:58 배포」, 「코드 변경 없음」, 「#N 으로 넘김」)를 붙인다.
    - 코드가 다 나갔는데(쓸 수 있음·내보내기) 열린 이슈에 산 세션이 있으면 「안 닫힘」(판단 43)."""
    st, code = row.get("stage") or {}, row.get("own_code") or {}
    live = row.get("lead") in ("work", "quiet") or bool(row.get("lead") == "wait" and row.get("pc_wait"))   # 자리 기다림은 일하는 중의 한 꼴
    worst = code.get("worst") or {}
    shipped = bool(worst) and worst.get("fix") != "merge" and worst.get("k") in ("fail", "run", "wait") \
        and code.get("k") == worst.get("k") and st.get("name") == "내보내기"
    closed_text = row.get("closed_text") or ""
    if shipped and row.get("lead") in ("done", "", "work", "quiet", "wait", "lost"):
        k, word = worst["k"], code.get("word") or ""
        tail = code.get("det") or word
        if k == "fail" and live:
            row["note"] = list(row.get("note") or ()) + [word]
        elif k == "fail":
            row.update(lead="bad", why=" · ".join(p for p in (word, code.get("det")) if p), note=[])
        elif not live:
            row.update(lead="work" if k == "run" else "wait", why=" · ".join(p for p in (tail, closed_text) if p))
    elif row.get("closed") and code and row.get("lead") == "done":
        head = code.get("word") if code.get("none") else code.get("det")
        if head:
            row["why"] = " · ".join(p for p in (head, row.get("why")) if p)
    if live and st.get("name") in (USABLE, "내보내기") and not row.get("closed"):
        row["note"] = list(row.get("note") or ()) + [NOT_CLOSED]
    return row
