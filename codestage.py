"""끝남 뒤 단계 순수 셈(이슈 #2415) — 머지 요청 하나가 「쓸 수 있음」까지 어느 단계에 서 있나.

판정 재료는 `codestage_facts` 가 모은다 — 이 모듈은 DB·git·파일을 열지 않는다. 받는 것은 머지 행 dict
(`tracker.merge_reqs` 꼴)과 저장소마다 한 장의 `RepoFacts`(꼴은 아래), 그리고 지금 시각뿐이다. 화면 결정의 정본은
`specs/2026-12-05-done-stages-mockups/decisions.md`(시안 r1)이고 상수 근거는 그 표의 번호로 적는다.

- **단계 표**(4절, R10): 선언의 `deploy` 가 있으면 [머지 게이트, 배포, 배포 확인], 없고 `push` 가 있으면
  [머지 게이트, (push 전 게이트 조각이 답하면 그 이름), push], 둘 다 없으면 [머지 게이트]. 끝 단계 = 마지막 원소.
  화면 글에 저장소 이름을 박지 않는다 — 이름은 `RepoFacts["label"]`.
- **상태 여섯**(R12): `fail > me > run > wait > none > ok` 차례(13절 — 앞이 급하다). 못 쟀으면 「단계 모름」(`none`)이지
  「쓸 수 있음」이 아니다(판단 16).
- **꼬리 낱말**(13절 닫힌 표, R13)은 글자 그대로다. 「줄 정지」 갈래는 이 판에서 그리지 않는다.
- 시각은 모두 로컬 naive `YYYY-MM-DDTHH:MM:SS`. 지난 일 「21:08 배포」, 앞으로 「월 07:00 push 예정」, 도는 것
  「18:18 시작」(판단 28) — 경과 「n분째」는 쓰지 않는다(R19, 자동 갱신 없는 조각이라 낡는다). 배치 게이트가 시험 줄에서 기다리는 것만
  예외로 분을 단다(이슈 #20631 — 기다림이 길어지나를 보는 글이다).

`RepoFacts` 꼴(`codestage_facts.gather` 가 만든다)::

    {"key", "label", "base", "steps": tuple, "push_how": "direct"|"batch"|"", "err": str,
     "landed": {sha: iso}, "pre": frozenset, "deploy": None | {"running", "pending", "bad", "logs": {iid: [(at, text)]}},
     "gate": None | {"name", "cover": {sha: {"start", "finish", "ok", "failed_lanes"}}, "running_since",
                     "last_start", "next", "repair_next", "waiting": 「시험 줄 1번째 · 3분째」 | ""},
     "push_next": iso | "", "progress": {rid: {"stage", "idx", "total", "start_hm", "remote"}},
     "lost": 집이 안 닿는 까닭(도는 요청이 있을 때만 싣는다)}

`landed` = 끝 단계를 지난 머지 sha(머지 행 글 그대로) → 그 시각(모르면 ""), `pre` = 판정했고 끝 단계 전인 sha. 둘 어디에도
없는 sha 는 못 잰 것이다. `err` 가 비지 않으면 그 저장소의 머지된 행은 모두 단계 모름(사유 = `err`)."""
import datetime as _dt
import re

import links

STATES = ("fail", "me", "run", "wait", "none", "ok")
RANK = {k: i for i, k in enumerate(STATES)}
TONE = {"ok": "ok", "run": "acc", "wait": "mute", "me": "warn", "fail": "bad", "none": "mute"}   # `.st-*` 접미
USABLE = "쓸 수 있음"
UNKNOWN = "단계 모름"
GATE = "머지 게이트"
DEPLOY = "배포"
CHECK = "배포 확인"
PUSH = "push"
EARLIER_DAYS = 7         # 「끝 단계 전 머지」·「전에 끝남」 창(R15·R22)
ISSUE_REQ_CAP = 20       # 이슈마다 보는 최근 요청 수(R14)
EARLIER_CAP = 6          # 「전에 끝남 · 아직 못 씀」 행 상한(R22) — 자르기는 그림 몫
_WD = "월화수목금토일"    # `datetime.weekday()` 차례
BACK_HEAD = "[배포 되돌림]"
WAIT_HEAD = "[배포 대기]"           # main 전체 시험이 초록일 때까지 막아 둔 머지의 줄(`deployhold.HEAD`). 배포의 결과가 아니다
_BACK_FAILED = re.compile("실패: (?:되돌리지 못했다|직전 배포로 되돌렸)")      # `bin/deploy-console` 의 되돌리기가 진 줄(시험이 대조한다)
_DEPLOY_LINE = re.compile(r"\[배포(?: 실패| 되돌림)?\] (\S+) — rc=(-?\d+)(?: · (.*))?")


# ── 시각 글 ──

def _parse(at):
    try:
        return _dt.datetime.fromisoformat((at or "")[:19])
    except ValueError:
        return None


def hm(at):
    """ISO 시각 → `HH:MM`, 못 읽으면 ""."""
    d = _parse(at)
    return d.strftime("%H:%M") if d else ""


def when(at, now):
    """지난·앞으로 시각 짧은 글 — 오늘이면 `HH:MM`, 아니면 `요일 HH:MM`(판단 28)."""
    d = _parse(at)
    if d is None:
        return ""
    return d.strftime("%H:%M") if d.date() == now.date() else f"{_WD[d.weekday()]} {d:%H:%M}"


def when_long(at, now):
    """시트 시각 칸 — 오늘이면 `HH:MM`, 아니면 `12-07(월) 07:00`."""
    d = _parse(at)
    if d is None:
        return ""
    return d.strftime("%H:%M") if d.date() == now.date() else f"{d:%m-%d}({_WD[d.weekday()]}) {d:%H:%M}"


def weekend_note(now, next_at):
    """주말이고 다음 회차가 오늘이 아니면 꼬리 끝 「 · 주말 쉼」(판단 29), 아니면 ""."""
    d = _parse(next_at)
    if d is None or now.weekday() < 5 or d.date() == now.date():
        return ""
    return " · 주말 쉼"


# ── 단계 표 ──

def steps_of(spec, gate_name=""):
    """저장소 선언 → 단계 이름 튜플(4절 도출 규칙). `gate_name` 은 push 전 게이트 조각이 답한 이름."""
    spec = spec or {}
    if spec.get("deploy"):
        return (GATE, DEPLOY, CHECK)
    if spec.get("push"):
        return (GATE, gate_name, PUSH) if gate_name else (GATE, PUSH)
    return (GATE,)


def _fail_short(detail):
    """머지 실패 사유 한 토막 — 전문은 시트와 게이트 로그(시안 `failShort`)."""
    d = detail or ""
    if d.startswith("게이트 종료코드"):
        return "게이트 시험 실패"
    if "타임아웃" in d or "시한" in d:
        return "시한 초과(부하 의심)"
    if "출력에" in d:
        return "게이트 결과 표지 없음"
    s = re.split(r" — |\(", d)[0].strip()
    return s[:18] + "…" if len(s) > 18 else s


# ── 요청 하나 ──

def _item(req, rf, k, word, det, done, steps, *, fix="", fix_at="", at=""):
    names = tuple(rf.get("steps") or (GATE,))
    return {"repo": rf["key"], "label": rf["label"], "rid": int(req["id"]), "iid": int(req["issue_id"]),
            "k": k, "word": word, "det": det, "done": done, "n": len(names), "end": names[-1], "steps": steps,
            "fix": fix, "fix_at": fix_at, "at": at}


def judge(req, rf, now):
    """요청 하나의 판정 `Item`(모듈 머리말 꼴은 `issue_items` 가 낸다) — 취소는 None."""
    state = req.get("state") or ""
    if state == "canceled":
        return None
    L, rid = rf["label"], int(req["id"])
    if state == "approved":
        return _item(req, rf, "wait", "머지 차례", f"{L} 큐 {rid} 차례 기다림", 0,
                     [("wait", GATE, f"큐 {rid} 차례 기다림", "")])
    if state == "waiting":
        return _item(req, rf, "me", "승인 대기", f"{L} 큐 {rid} — 머지 큐에서 승인", 0,
                     [("me", GATE, f"큐 {rid} 승인 모드 — 사람이 승인해야 돈다", "")])
    if state == "running" and (lost := rf.get("lost")):          # 집이 안 닿는다(이슈 #20676) — 아직 도는지 모른다
        return _item(req, rf, "wait", "모름", f"{L} 큐 {rid} 모름 — {lost}", 0, [("wait", GATE, f"큐 {rid} 모름 — {lost}", "")])
    if state == "running":
        p = (rf.get("progress") or {}).get(rid) or {}
        remote = bool(p.get("remote"))
        what = ("원격 게이트" if remote else
                f"{p['stage']} {p.get('idx', 0)}/{p['total']}" if p.get("stage") and p.get("total") else "준비")
        start = p.get("start_hm") or ""
        tail = f" · {start} 시작" if start else ""
        desc = f"큐 {rid} · {what}{'(단계 기록 없음)' if remote else ''}{tail}"
        return _item(req, rf, "run", GATE, f"{L} {what}{tail}", 0, [("run", GATE, desc, "")])
    if state == "failed":
        detail = req.get("detail") or ""
        return _item(req, rf, "fail", "머지 실패", f"{L} 큐 {rid} {_fail_short(detail)}".rstrip(), 0,
                     [("fail", GATE, f"큐 {rid} · {detail[:60]} — 다시 올려야 넘어간다", req.get("updated") or "")],
                     fix="merge")
    if state == "merged":
        return _merged(req, rf, now)
    return _unknown(req, rf, "요청 상태를 모른다", [])


def _unknown(req, rf, why, steps):
    return _item(req, rf, "none", UNKNOWN, f"{rf['label']} {why}", 0, steps)


def _merged(req, rf, now):
    rid, fin = int(req["id"]), req.get("updated") or ""
    base = rf.get("base") or ""
    gate_step = ("ok", GATE, f"큐 {rid} · {base} 머지" if base else f"큐 {rid} 머지", fin)
    steps = rf.get("steps") or (GATE,)
    if rf.get("err"):
        return _unknown(req, rf, rf["err"], [gate_step])
    if len(steps) == 1:
        det = f"{rf['label']} {hm(fin)} 머지" if hm(fin) else f"{rf['label']} 머지"
        return _item(req, rf, "ok", USABLE, det, 1, [gate_step], at=fin)
    sha = links.merge_sha_of(req)
    if not sha:
        return _unknown(req, rf, "머지 커밋을 모른다", [gate_step])
    landed, pre = rf.get("landed") or {}, rf.get("pre") or frozenset()
    if sha not in landed and sha not in pre:
        return _unknown(req, rf, "머지 커밋을 못 쟀다", [gate_step])
    post = _deploy(req, rf, sha, now) if steps[1] == DEPLOY else _push(req, rf, sha, now)
    post["steps"] = [gate_step] + post["steps"]
    return post


def _deploy(req, rf, sha, now):
    L, rid, fin = rf["label"], int(req["id"]), req.get("updated") or ""
    at = (rf.get("landed") or {}).get(sha)
    if at is not None:
        det = f"{L} {when(at, now)} 배포" if at else f"{L} 배포"
        return _item(req, rf, "ok", USABLE, det, 3,
                     [("ok", DEPLOY, f"복사·재시작 — 큐 {rid} 까지 놓임", at),
                      ("ok", CHECK, "헬스체크·화면 확인 통과 — 배포 표에 적힘", at)], at=at)
    dep = rf.get("deploy") or {}
    if dep.get("running"):
        return _item(req, rf, "run", "배포 중", f"{L} {hm(fin)} 머지 · 배포 도는 중", 1,
                     [("run", DEPLOY, "복사·재시작 중(배포 락이 잡혀 있다)", fin),
                      ("wait", CHECK, "배포가 끝나면 헬스체크", "")])
    line = _deploy_line_after(dep.get("logs") or {}, req, rf["key"])
    cut = line is not None and (line[1] == 124 or line[1] < 0 or bool(_BACK_FAILED.search(line[2])))
    # 되돌린 자리에도 미완 표식은 남는다. 안 뜬 사본(`bad`)이 함께 있으면 앞 배포가 떠 있는 자리라 이 이슈의 줄이 말한다. 다만 되돌리기가
    # 졌거나 도중에 끊긴 배포(`cut`)도 그 사본을 남긴다.
    if dep.get("pending") and (cut or not dep.get("bad")):
        return _item(req, rf, "fail", "배포 확인 실패", f"{L} 재시작 뒤 확인 못 지남", 2,
                     [("ok", DEPLOY, "복사·재시작은 지났다(미완 표식 남음)", fin),
                      ("fail", CHECK, "헬스체크를 못 지났다 — 상주 콘솔이 옛 코드거나 멈췄을 수 있다"
                       + (f". 배포 기록: {line[2]}" if cut else ""), "")],
                     fix="deploy")
    if line is not None and line[2].startswith(BACK_HEAD):
        when_at, _rc, text = line
        return _item(req, rf, "fail", "되돌림", f"{L} 상주 콘솔은 앞 배포다", 1,
                     [("fail", DEPLOY, f"새 콘솔이 확인을 못 지나 직전 배포로 되돌렸다. 배포 기록: {text}", when_at),
                      ("wait", CHECK, "다음 배포가 이 머지를 담고 지나야 한다", "")], fix="back", fix_at=when_at)
    if line is not None and line[1] != 0:
        when_at, _rc, text = line
        return _item(req, rf, "fail", "배포 실패", f"{L} 복사 전에 멈춤 · 상주 콘솔은 앞 코드", 1,
                     [("fail", DEPLOY, f"배포 명령이 복사 전에 멈췄다 — 상주 콘솔은 앞 배포 그대로다. 배포 기록: {text}",
                       when_at),
                      ("wait", CHECK, "배포가 지나야 돈다", "")], fix="deploy", fix_at=when_at)
    if any(at >= fin and (text or "").startswith(f"{WAIT_HEAD} {rf['key']} ") for at, text in (dep.get("logs") or {}).get(int(req["issue_id"])) or ()):
        return _item(req, rf, "wait", "배포 전", f"{L} {hm(fin)} 머지 · main 전체 시험 결과를 보고 배포", 1,
                     [("wait", DEPLOY, "main 전체 시험이 초록이거나 진 시험이 다른 머지 탓일 때까지 멈춰 두었다", ""), ("wait", CHECK, "배포가 끝나면 헬스체크", "")])
    return _item(req, rf, "wait", "배포 전", f"{L} {hm(fin)} 머지 · 이 패스 끝에 배포", 1,
                 [("wait", DEPLOY, "머지 워커가 이 패스 끝에 친다", ""), ("wait", CHECK, "배포가 끝나면 헬스체크", "")])


def _deploy_line_after(logs, req, key):
    """그 이슈 로그에서 머지 끝 시각 뒤 첫 `[배포]`·`[배포 실패]`·`[배포 되돌림]` 줄(그 저장소 것만) → (시각, rc, 줄 글) 또는 None(R8)."""
    fin = req.get("updated") or ""
    for at, text in logs.get(int(req["issue_id"])) or ():
        if at < fin:
            continue
        m = _DEPLOY_LINE.match(text or "")
        if m and m.group(1) == key:
            return at, int(m.group(2)), text
    return None


def _push(req, rf, sha, now):
    L, fin = rf["label"], req.get("updated") or ""
    base = rf.get("base") or ""
    steps = rf.get("steps") or (GATE, PUSH)
    end = len(steps)
    at = (rf.get("landed") or {}).get(sha)
    gate = rf.get("gate") if len(steps) == 3 else None
    gname = steps[1] if len(steps) == 3 else ""
    if at is not None:
        det = f"{L} {when(at, now)} push" if at else f"{L} push"
        st = [("ok", PUSH, f"origin/{base}", at)]
        if gname:
            st.insert(0, ("ok", gname, "push 전 시험 통과", ""))
        return _item(req, rf, "ok", USABLE, det, end, st, at=at)
    push_next = rf.get("push_next") or ""
    if gate is None:
        if rf.get("push_how") == "direct":
            return _item(req, rf, "wait", "push 대기", f"{L} 머지 직후 자동 push", 1,
                         [("wait", PUSH, "이 패스 끝에 자동", "")])
        tail = f" {when(push_next, now)} push 예정" if push_next else ""
        desc = f"{when_long(push_next, now)} push 예정" if push_next else "다음 push 를 기다린다"
        return _item(req, rf, "wait", "push 대기", f"{L}{tail}", 1, [("wait", PUSH, desc, "")])
    push_desc = f"{when_long(push_next, now)} 배치 push 예정" if push_next else "다음 배치 push 를 기다린다"
    cov = (gate.get("cover") or {}).get(sha)
    if cov is not None and cov.get("ok") is False:
        lanes = ", ".join(cov.get("failed_lanes") or ()) or "레인 모름"
        fix = gate.get("repair_next") or ""
        fix_txt = f" · {when(fix, now)} 자동 수리" if fix else ""
        desc = f"{lanes} 시험 실패({when(cov.get('finish') or cov.get('start') or '', now)} 판정)"
        desc += f" — 자동 수리가 {when_long(fix, now)} 에 돈다" if fix else ""
        return _item(req, rf, "fail", f"{gname} 실패", f"{L} {lanes} 시험{fix_txt}", 1,
                     [("fail", gname, desc, cov.get("finish") or ""),
                      ("wait", PUSH, f"{gname}가 통과한 뒤 다음 push", "")], fix="gate", fix_at=fix)
    if cov is not None and cov.get("ok"):
        tail = f" {when(push_next, now)} push 예정" if push_next else ""
        return _item(req, rf, "wait", "push 대기", f"{L}{tail}", 2,
                     [("ok", gname, f"{when_long(cov.get('start') or '', now)} 시험 통과", cov.get("finish") or ""),
                      ("wait", PUSH, push_desc, "")])
    if cov is not None:            # ok None = 플러그인이 판정을 못 했다(필수 레인을 못 읽음) — summary.json 은 다 끝난 회차라
        return _unknown(req, rf, f"{gname} 판정을 못 읽었다", [])     # 「도는 중」이 아니다(도는 중은 running_since 만, R7)
    running = gate.get("running_since") or ""
    if running and fin < running:
        tail = f" · {when(push_next, now)} push 예정" if push_next else ""
        waiting = gate.get("waiting") or ""
        det = f"{L} {gname}가 {waiting}" if waiting else f"{L} {hm(running)} 시작{tail}"
        return _item(req, rf, "run", f"{gname} 도는 중", det, 1,
                     [("run", gname, f"{waiting or hm(running) + ' 시작'} — 끝나면 이 머지가 이번 회차에 들었는지 갈린다", running),
                      ("wait", PUSH, push_desc, "")])
    nxt = gate.get("next") or ""
    if push_next and nxt and push_next < nxt:     # 그 push 는 이 머지를 못 싣는다 — 시험 시각만
        push_next = ""
    if push_next:
        det = f"{L} {when(push_next, now)} push 예정" + (f"(시험 {hm(nxt)})" if nxt else "")
    elif nxt:
        det = f"{L} 시험 {when(nxt, now)}"
    else:
        det = L
    off = weekend_note(now, nxt)
    last = gate.get("last_start") or ""
    gdesc = (f"다음 시험 {when_long(nxt, now)}" if nxt else "다음 시험 시각 모름")
    gdesc += f" — {when_long(last, now)} 시험이 시작된 뒤에 머지됐다" if last and last <= fin else ""
    pdesc = (f"{when_long(push_next, now)} 배치 push 예정{off}" if push_next else "다음 배치 push 를 기다린다")
    return _item(req, rf, "wait", f"{gname} 대기", det + off, 1, [("wait", gname, gdesc, ""), ("wait", PUSH, pdesc, "")])


# ── 이슈 접기 ──

def _rank_key(it):
    return RANK[it["k"]], it["done"] / (it.get("n") or 1)


def _facts_for(facts, key):
    rf = facts.get(key)
    if rf is not None:
        return rf
    return {"key": key, "label": key, "base": "", "steps": (GATE,), "push_how": "", "err": "등록되지 않은 저장소",
            "landed": {}, "pre": frozenset(), "deploy": None, "gate": None, "push_next": "", "progress": {}}


def issue_items(reqs, facts, now):
    """이슈 하나의 저장소별 `Item` 목록(R14) — 저장소마다 가장 늦은 요청이 말하고, 그것이 머지 전인데 앞서 머지된
    요청이 끝 단계 전이면 상태 차례가 앞인 쪽. 이슈마다 id 큰 `ISSUE_REQ_CAP` 건만 보고 취소는 건너뛴다. 차례는
    `facts` 차례(등록 차례), 그 밖 저장소는 뒤에."""
    recent = sorted(reqs, key=lambda r: int(r["id"]))[-ISSUE_REQ_CAP:]
    by_repo = {}
    for r in recent:
        if (r.get("state") or "") == "canceled":
            continue
        by_repo.setdefault(r.get("repo") or "", []).append(r)
    order = [k for k in facts if k in by_repo] + [k for k in by_repo if k not in facts]
    out = []
    for key in order:
        rs, rf = by_repo[key], _facts_for(facts, key)
        last = rs[-1]
        li = judge(last, rf, now)
        if li is None:
            continue
        if last.get("state") != "merged":
            lm = next((r for r in reversed(rs) if r.get("state") == "merged"), None)
            mi = judge(lm, rf, now) if lm is not None else None
            if mi is not None and mi["k"] != "ok" and RANK[mi["k"]] < RANK[li["k"]]:
                li = mi
        out.append(li)
    return out


def issue_stage(meta, reqs, facts, now, *, handoff="", flow=None):
    """이슈 한 행의 `Stage` — `{"k", "word", "det", "items", "worst", "none"}`(13절·R12·R16·R23·판단 11).

    `meta = {"state", "end_kind", "done_at"}`, `handoff` = 「#2403」 꼴 또는 "", `flow = {"bucket", "layer", "live"}`."""
    items = issue_items(reqs, facts, now)
    if not items:
        closed = (meta or {}).get("state") == "done"
        if closed and (meta or {}).get("end_kind") == "인계":
            m = re.search(r"#(\d+)", handoff or "")
            word = f"#{m.group(1)} 으로 넘김" if m else "다른 이슈로 넘김"
            return _stage("none", word, "코드는 그 이슈에서 착지", items, None, True)
        if closed:
            return _stage("ok", "코드 변경 없음", "", items, None, True)
        if flow and flow.get("live"):
            return _stage("run", "도는 중", "세션 진행 중", items, None, True)
        return _stage("me", "머지 요청 전", "닫거나 다음 회차를 정할 차례", items, None, True)
    worst = min(items, key=_rank_key)
    if worst["k"] == "ok":
        det = " · ".join(x["det"] for x in items)
    else:
        bad = [f"{x['label']} {x['word']}" for x in items if x is not worst and x["k"] != "ok"]
        good = [f"{x['label']} {USABLE}" for x in items if x is not worst and x["k"] == "ok"]
        det = worst["det"] + "".join(" · " + s for s in bad + good)
    return _stage(worst["k"], worst["word"], det, items, worst, False)


def _stage(k, word, det, items, worst, none):
    return {"k": k, "word": word, "det": det, "items": items, "worst": worst, "none": none}


# ── 저장소 행 접기 ──

def _strip_label(det, label):
    return det[len(label) + 1:] if det.startswith(label + " ") else ("" if det == label else det)


def repo_stage(rf, reqs, now, superseded):
    """저장소 한 행의 `RepoStage`(R15) — `{"key", "label", "k", "word", "det", "notyet", "fails", "top", "run",
    "steps"}`. `reqs` 는 그 저장소 요청(다른 저장소 행은 걸러 낸다), `superseded(req) -> bool` 은 해소 판정
    (`merge_queue.superseded_fn(전체 행)`). 「끝 단계 전」은 `EARLIER_DAYS` 안 머지만 센다."""
    key, label = rf["key"], rf["label"]
    mine = sorted((r for r in reqs if (r.get("repo") or "") == key), key=lambda r: -int(r["id"]))
    since = (now - _dt.timedelta(days=EARLIER_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    run, queued, appr, fails, notyet, ok_rows = [], [], [], [], [], []
    last_id = {}               # (이슈, 브랜치) → 가장 큰 요청 id — 실패 뒤에 같은 일의 요청이 있나(전체 행이라 한 번에)
    for r in mine:
        k2 = (r.get("issue_id"), r.get("branch"))
        last_id[k2] = max(last_id.get(k2, 0), int(r["id"]))
    for r in mine:
        st = r.get("state") or ""
        if st == "canceled":
            continue
        if st == "merged" and (r.get("updated") or "") < since:
            continue
        if st == "failed":
            if last_id[(r.get("issue_id"), r.get("branch"))] > int(r["id"]) or superseded(r):
                continue
        it = judge(r, rf, now)
        if it is None:
            continue
        if st == "running":
            run.append(it)
        elif st == "approved":
            queued.append(it)
        elif st == "waiting":
            appr.append(it)
        elif st == "failed":
            fails.append(it)
        elif st == "merged":
            (ok_rows if it["k"] == "ok" else notyet).append(it)
    post_fail = [x for x in notyet if x["k"] == "fail"]
    top = None
    if fails:
        k, word = "fail", f"머지 실패 {len(fails)}"
        det = " · ".join(f"#{x['iid']} 큐 {x['rid']}" for x in fails) + " — 머지 큐에서 다시 올리기"
    elif appr:
        k, word, det = "me", f"승인 대기 {len(appr)}", "머지 큐에서 승인"
    elif post_fail:
        w = post_fail[0]
        k, word, det = "fail", f"{w['word']} · {len(notyet)}건 멈춤", _strip_label(w["det"], label)
    elif notyet:
        w = min(notyet, key=lambda x: x["done"])
        k, word, det = w["k"], f"{w['word']} {len(notyet)}건", _strip_label(w["det"], label)
    else:
        k, word = "ok", USABLE
        top = ok_rows[0] if ok_rows else None
        det = (f"{_strip_label(top['det'], label)} · 큐 {top['rid']}(#{top['iid']})까지" if top else "머지 기록 없음")
    if top is None and ok_rows:
        top = ok_rows[0]
    busy = f" · {GATE} {len(run)}" if run else f" · 머지 차례 {len(queued)}" if queued else ""
    return {"key": key, "label": label, "k": k, "word": word, "det": det + busy,
            "notyet": notyet, "fails": fails, "top": top, "run": run, "steps": tuple(rf.get("steps") or (GATE,))}


# ── 절 머리 수 ──

def tally(stages):
    """(아직 못 씀, 손댈 것)(판단 10) — 아직 못 씀 = 도는 중·기다림·내 차례·실패, 손댈 것 = 내 차례 + 실패(자동 수리가
    잡힌 배치 게이트 실패 — `fix == "gate"` 이고 `fix_at` 이 있는 것 — 만 뺀다). 넘김·단계 모름·코드 변경 없음·쓸 수 있음은 안 센다."""
    notyet = mine = 0
    for st in stages:
        k = st.get("k")
        if k not in ("run", "wait", "me", "fail"):
            continue
        notyet += 1
        w = st.get("worst") or {}
        if k == "me" or (k == "fail" and not (w.get("fix") == "gate" and w.get("fix_at"))):
            mine += 1
    return notyet, mine
