"""sessionsteps — 세션 목록의 회차 하나를 단계로 조립하고 펼친 조각으로 그린다(이슈 #1024 spec 4.4·5.4·5.6).

두 층이다. 큰 단계 여섯(설계·계획·구현·리뷰·리포트·머지)은 관제소 기록과 대화 기록의 근거에서 읽고,
그 안 태스크는 원장(`workledger`)에서 읽는다. 근거가 없는 큰 단계는 점선(`u`) — 「아직 모름」이다.
`assemble` 은 순수 함수다(입력 `Inputs`). DB·파일·git 은 `load_inputs` 가 모은다.

시각: tracker 행은 KST 지역 시각 문자열, 대화 기록·mangru 는 `Z` UTC 다. 늘 `sessionlist.kst`·
`utc_to_kst` 로 `datetime` 을 만들어 비교한다(앞 16자 문자열 비교 금지 — spec 5.6)."""
import datetime as dt
import hashlib
import os
from typing import NamedTuple

import cache
import codeview
import config
import links
import sessfacts
import sessionlist as sl
import sessionref
import tracker
import transcript
import ui
import verdict
import workledger as wl

PHASES = tracker.STEPS
_TASK_WORDS = (("머지", "머지"), ("리포트", "리포트"), ("리뷰", "리뷰"), ("계획", "계획"), ("설계", "설계"))
# `session-report` 는 근거가 아니다(이슈 #1082) — 착수 때 전 상태를 찍는 호출(스킬 절차 ⓪)도 같은 스킬이라
# 회차를 곧바로 리포트 단계로 보이게 했다. 리포트 근거는 `issue_report` 행(`Inputs.reports`)뿐이다.
_SKILL_STAGE = {"brainstorming": "설계", "writing-plans": "계획", "subagent-driven-development": "구현",
                "executing-plans": "구현"}
PERSON = ("user", "user-via-session")
DEFAULTS = ("default-auto", "session-default")
SESSION_DECIDED = "session-decided"
DONE_STATES = ("d", "s")
SOON_PHASES = ("리포트", "머지")
LIVE_TTL_S = 15
NOTED_TTL_S = 300                 # 끝난 회차의 알림 붙은 조립(대화 기록 없음, 원장 줄 못 읽음) — 5분 뒤 다시 본다
_WT_MARKS = ("/.claude/worktrees/", "/.worktrees/")


def stage_of_task(name):
    """태스크 이름 → 큰 단계. 말이 여럿이면 뒤 단계(머지>리포트>리뷰>계획>설계), 없으면 구현(spec 2.1-2)."""
    for word, stage in _TASK_WORDS:
        if word in (name or ""):
            return stage
    return "구현"


def stage_of_skill(name):
    return _SKILL_STAGE.get((name or "").rsplit(":", 1)[-1])


class Inputs(NamedTuple):
    rnd: object
    live: bool
    now: object
    scan: object
    decisions: list
    reports: list
    merges: list
    commits: list
    ledger: object
    notes: list
    mangru: object
    mangru_ok: bool          # mangru 행이 있다(또는 sid 가 없어 물을 것이 없다) — 끝난 회차 영구 캐시 조건


def _in_round(rnd, s):
    return bool(s) and rnd.start <= s and (not rnd.end or s < rnd.end)


def _mins(sec):
    return max(0, int(sec // 60))


def _iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S") if d else ""


# ── 근거와 구간 ─────────────────────────────────────────────────────────────

def _evidence(inp):
    """큰 단계 → 첫 근거 시각(KST datetime)."""
    ev = {}

    def put(stage, at):
        if stage and at and (stage not in ev or at < ev[stage]):
            ev[stage] = at
    sc = inp.scan or {}
    for s in sc.get("skills", []):
        put(stage_of_skill(s["name"]), sl.utc_to_kst(s["at"]))
    for w in sc.get("writes", []):
        put(_write_stage(w["path"]), sl.utc_to_kst(w["at"]))
    for a in sc.get("agents", []):
        if a["type"] == "code-reviewer":
            put("리뷰", sl.utc_to_kst(a["at"]))
    for r in inp.reports:
        put("리포트", sl.kst(r["created"]))
    for m in inp.merges:
        put("머지", sl.kst(m["created"]))
    if inp.ledger and any(stage_of_task(t.name) == "구현" for t in inp.ledger.tasks):
        put("구현", sl.kst(inp.rnd.start))
    return ev


def _write_stage(path):
    if not (path or "").endswith(".md"):
        return None
    return "설계" if "/specs/" in path else "계획" if "/plans/" in path else None


def _phase_at(ev, at):
    """그 시각이 든 큰 단계 — 근거 있는 단계를 시각 순으로 세워, 마지막으로 시작한 단계. 첫 근거 전이면 None."""
    hit = None
    for stage, start in sorted(ev.items(), key=lambda kv: kv[1]):
        if at is not None and start <= at:
            hit = stage
    return hit


# ── 칸 ──────────────────────────────────────────────────────────────────────

def _step(kind, name, state, inp, *, at="", tag="", mid=False, decision=None, card=None, links=None):
    return {"i": 0, "kind": kind, "name": name, "state": state, "round": inp.rnd.n, "mid": mid,
            "at": at, "tag": tag, "decision": decision, "card": card, "links": list(links or [])}


def _task_step(t, inp):
    return _step("task", t.name, t.state, inp, mid=t.mid)


def _is_open(d):
    return (d.get("state") or "") == "open"


def _decision_step(d, inp):
    created = sl.kst(d.get("created"))
    ans = sl.kst(d.get("answered_at"))
    by = d.get("answered_by") or ""
    if _is_open(d):
        tag = f"결정 · 답 기다림 {_mins((inp.now - created).total_seconds()) if created else 0}분째"
        state, href = "w", f"/decisions?d={d['id']}"
    else:
        state, href = "d", f"/decisions?f=all&d={d['id']}"
        if by == SESSION_DECIDED:
            tag = "결정 · 세션이 정함"
        elif by in DEFAULTS:
            tag = "결정 · 기본값"
        elif created and ans:
            tag = f"결정 · {_mins((ans - created).total_seconds())}분 만에 답함"
        else:
            tag = "결정 · 답함"
    info = {k: d.get(k) for k in ("id", "seq", "title", "body", "state", "answered_by", "answer", "options")}
    return _step("decision", d.get("title") or "", state, inp, at=_iso(created), tag=tag, decision=info,
                 links=[["결정", href]])


def _card_step(c, inp):
    op, cl = sl.utc_to_kst(c.get("open")), sl.utc_to_kst(c.get("close")) if c.get("close") else None
    if cl is None:
        tag = f"질문 카드 · 답 기다림 {_mins((inp.now - op).total_seconds()) if op else 0}분째"
        state = "w"
    else:
        how = "되물음" if c.get("rejected") else "답함"
        tag = f"질문 카드 · {_mins((cl - op).total_seconds()) if op else 0}분 만에 {how}"
        state = "d"
    info = {k: c.get(k) for k in ("id", "open", "close", "input", "answers", "rejected")}
    return _step("card", "질문 카드", state, inp, at=_iso(op), tag=tag, card=info)


def _attach(phases, stage, inp, links, *, name, at=""):
    """그 큰 단계의 마지막 칸에 결과물 링크를 붙인다. 칸이 없으면 기록 칸 하나를 만든다."""
    steps = phases[stage]
    if steps:
        steps[-1]["links"].extend(links)
    else:
        steps.append(_step("record", name, "d", inp, at=at, links=links))


def _attach_records(phases, inp):
    """리포트·머지 기록 → 그 단계 마지막 태스크의 links, 태스크가 없으면 record 칸."""
    for stage, rows, link in (
            ("리포트", inp.reports,
             lambda r: [[f"리포트 #{r['id']}", f"/issues/{inp.rnd.iid}/report/{r['id']}"]]),
            ("머지", inp.merges,
             lambda m: [[f"머지 #{m['id']}", f"/merge?all=1&at={m['id']}#mq{m['id']}"], ["머지 로그", f"/merge/{m['id']}/gate"]])):
        tasks = [s for s in phases[stage] if s["kind"] == "task"]
        for r in rows:
            if tasks:
                tasks[-1]["links"].extend(link(r))
            else:
                name = (r.get("title") or "리포트") if stage == "리포트" else f"머지 #{r['id']}"
                phases[stage].append(_step("record", name, "d", inp, at=r.get("created") or "",
                                           links=link(r)))


def _repo_rel(path):
    """절대 경로 → (저장소 키, 저장소 안 상대 경로). 워크트리 안이면 워크트리 머리를 뗀다. 못 찾으면 None."""
    best = None
    for key, spec in config.MERGE_REPOS.items():
        root = (spec.get("path") or "").rstrip("/")
        if root and path.startswith(root + "/") and (best is None or len(root) > len(best[1])):
            best = (key, root)
    if best is None:
        return None
    rel = path[len(best[1]) + 1:]
    for mark in _WT_MARKS:
        head = mark.strip("/") + "/"
        if rel.startswith(head):
            rel = rel[len(head):].split("/", 1)[1] if "/" in rel[len(head):] else ""
            break
    return (best[0], rel) if rel else None


def _attach_results(phases, inp, ev):
    """spec·plan 파일(대화 기록의 Write) → 설계·계획 단계, 회차 커밋 범위 → 구현 단계."""
    seen = set()
    for w in (inp.scan or {}).get("writes", []):
        stage = _write_stage(w["path"])
        hit = _repo_rel(w["path"]) if stage else None
        if not hit or w["path"] in seen:
            continue
        seen.add(w["path"])
        key, rel = hit
        base = config.MERGE_REPOS[key].get("base") or "HEAD"
        _attach(phases, stage, inp, [[os.path.basename(rel), codeview.url(key, base, "blob", rel)]],
                name=f"{stage} 문서", at=_iso(sl.utc_to_kst(w["at"])))
    rng = verdict.range_url(inp.commits) if inp.commits else ""
    if rng:
        _attach(phases, "구현", inp, [[f"커밋 {len(inp.commits)}건", rng]], name="커밋",
                at=inp.commits[-1].get("at") or "")


def _phase_state(steps, stage=None, ev=(), live=False):
    """칸이 있으면 칸 상태에서, 칸 없이 근거만 있으면 근거에서(spec 5.4 — 근거가 있으면 실선).
    근거만 있는 단계는 도는 회차에서 뒤 단계 근거가 없으면 지금(`c`), 아니면 끝남(`d`)."""
    if not steps:
        if stage not in ev:
            return "u"
        later = PHASES[PHASES.index(stage) + 1:]
        return "c" if live and not any(p in ev for p in later) else "d"
    st = [s["state"] for s in steps]
    if "w" in st:
        return "w"
    if "c" in st:
        return "c"
    if all(s in DONE_STATES for s in st):
        return "d"
    return "p"


# ── 시간 ────────────────────────────────────────────────────────────────────

def _run_end(inp):
    """러닝타임 끝: 살았으면 지금, 아니면 mangru 마지막 활동 → 대화 기록 마지막 → 회차 끝 → 지금."""
    if inp.live:
        return inp.now
    for z in ((inp.mangru or {}).get("last_activity_at"), (inp.scan or {}).get("last")):
        d = sl.utc_to_kst(z) if z else None
        if d:
            return d
    return sl.kst(inp.rnd.end) or inp.now


def _ended_at(inp):
    return "" if inp.live else _iso(_run_end(inp))


def _wait(inp):
    """일함·나를 기다림(spec 5.6). 기다림 = 결정 물음→답(사람만, 열림은 →지금) + 카드 열림→닫힘
    (열림은 →지금) + 멈춤→다음 회차 시작. 겹침은 합친다. 막대 `segs` 는 시안 v6 build 353~373행."""
    start = sl.kst(inp.rnd.start) or inp.now
    end = _run_end(inp)
    ivs = []
    for d in inp.decisions:
        c = sl.kst(d.get("created"))
        if c is None or d.get("answered_by") == SESSION_DECIDED:
            continue
        if _is_open(d):
            ivs.append((c, inp.now))
        elif (d.get("answered_by") or "") in PERSON and d.get("answered_at"):
            a = sl.kst(d["answered_at"])
            if a:
                ivs.append((c, a))
    for cd in (inp.scan or {}).get("cards") or []:
        o = sl.utc_to_kst(cd.get("open"))
        if o is None:
            continue
        b = sl.utc_to_kst(cd["close"]) if cd.get("close") else inp.now
        ivs.append((o, b or inp.now))
    if not inp.live:
        # 멈춤 → 다음 회차 시작. 그 구간도 이 회차가 사람을 기다린 시간이라 막대를 거기까지 늘린다
        # (안 늘리면 일함 = 러닝타임 − 기다림 이 음수가 된다). 마지막 회차의 「다시 띄우기 기다림」은
        # 이슈 상태를 아는 목록 쪽(Task 8)이 정한다.
        nxt = sl.kst(inp.rnd.end)
        if nxt and nxt > end:
            ivs.append((end, nxt))
            end = nxt
    merged = []
    for a, b in sorted(ivs):
        a, b = max(a, start), min(b, end)
        if b <= a:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    span = (end - start).total_seconds()
    run_min = _mins(span)
    me_min = _mins(sum((b - a).total_seconds() for a, b in merged))
    segs, cur = [], start
    if span > 0:
        for a, b in merged:
            if a > cur:
                segs.append(["w", round((a - cur).total_seconds() / span, 4)])
            segs.append(["m", round((b - a).total_seconds() / span, 4)])
            cur = b
        if cur < end:
            segs.append(["w", round((end - cur).total_seconds() / span, 4)])
    return {"run_min": run_min, "me_min": me_min, "work_min": max(0, run_min - me_min), "segs": segs}


def _cost(m, now):
    """mangru 행(`m`)의 금액과 토큰. 행이 없으면 None."""
    if not m:
        return None
    tok = ("input_tokens", "output_tokens", "cache_creation_tokens", "cache_read_tokens")

    def both(k):
        return (m.get(k) or 0) + (m.get("sub_" + k) or 0)
    main_usd, sub_usd = m.get("estimated_cost_usd") or 0, m.get("sub_cost_usd") or 0
    up = sl.utc_to_kst(m.get("updated_at")) if m.get("updated_at") else None
    return {"usd": main_usd + sub_usd, "main_usd": main_usd, "sub_usd": sub_usd,
            "sub_n": m.get("sub_count") or 0, "total": sum(both(k) for k in tok),
            "sub_total": sum(m.get("sub_" + k) or 0 for k in tok),
            "cache_read": both("cache_read_tokens"),
            "new_input": both("input_tokens") + both("cache_creation_tokens"),
            "output": both("output_tokens"),
            "age_min": _mins((now - up).total_seconds()) if up else None,
            "basis": sl.cost_basis(m), "unpriced": sl._unpriced(m)}


# ── 조립 ────────────────────────────────────────────────────────────────────

def _number_steps(out):
    i = 0
    for p in out["phases"]:
        for s in p["steps"]:
            s["i"] = i
            i += 1
    for s in out["unstaged"]:
        s["i"] = i
        i += 1


def _open_marks(out, inp, open_phase):
    cards = [c for c in ((inp.scan or {}).get("cards") or []) if not c.get("close")]
    mins = [_mins((inp.now - o).total_seconds()) for o in (sl.utc_to_kst(c.get("open")) for c in cards) if o]
    return {"cards_open": len(cards), "open_card_min": max(mins) if mins else None,
            "open_decision_phase": open_phase}


def visible_phases(phases):
    """막대와 펼친 단계 목록에 그릴 큰 단계(이슈 #1031). 근거 없는 단계(`u`) 가운데 **마지막 근거 단계보다
    앞에 있는 것**은 건너뛴 단계라 뺀다 — 「아직 모름」이 아니다. 그 뒤의 `u` 는 아직 오지 않은 단계라
    점선으로 남긴다. 모두 `u` 면 여섯 다 남긴다. 막대와 펼친 목록이 같은 함수를 써야 둘이 어긋나지 않는다."""
    phases = list(phases or [])
    seen = [i for i, p in enumerate(phases) if p["state"] != "u"]
    if not seen:
        return phases
    return [p for i, p in enumerate(phases) if p["state"] != "u" or i > seen[-1]]


def summary_of(steps):
    """목록 행의 요약 — 단계 막대·남은 칸·곧 끝남·마지막 단계."""
    phases = steps["phases"]
    bar = [[p["name"], [s["state"] for s in p["steps"]] or [p["state"]]] for p in visible_phases(phases)]
    undone = [p["name"] for p in phases if any(s["state"] not in DONE_STATES for s in p["steps"])]
    remaining = (sum(1 for p in phases for s in p["steps"] if s["state"] not in DONE_STATES)
                 if steps.get("has_ledger") else None)
    seen = [p["name"] for p in phases if p["state"] != "u"]
    return {"bar": bar, "remaining": remaining,
            "soon": bool(undone) and all(n in SOON_PHASES for n in undone),
            "last_phase": seen[-1] if seen else ""}


def assemble(inp):
    ev = _evidence(inp)
    phases = {p: [] for p in PHASES}
    unstaged, free, notes = [], [], list(inp.notes)
    open_phase = ""
    for t in (inp.ledger.tasks if inp.ledger else ()):
        phases[stage_of_task(t.name)].append(_task_step(t, inp))
    for d in inp.decisions:
        d = dict(d)
        if d.get("answered_by") == SESSION_DECIDED:
            stage = d.get("step") or ""
            if stage in phases:
                phases[stage].append(_decision_step(d, inp))
            else:
                free.append(d)
            continue
        st = _decision_step(d, inp)
        stage = _phase_at(ev, sl.kst(d.get("created")))
        (phases[stage] if stage else unstaged).append(st)
        if _is_open(d) and not open_phase:
            open_phase = stage or ""
    for c in ((inp.scan or {}).get("cards") or []):
        stage = _phase_at(ev, sl.utc_to_kst(c.get("open")))
        (phases[stage] if stage else unstaged).append(_card_step(c, inp))
    _attach_records(phases, inp)
    _attach_results(phases, inp, ev)
    for p in phases.values():
        p.sort(key=lambda s: s["at"] or "")
    unstaged.sort(key=lambda s: s["at"] or "")
    if inp.scan is None:
        notes.append("대화 기록을 못 읽었다 — 질문 카드·스킬 근거 단계를 빼고 그렸다")
    if inp.ledger and inp.ledger.bad:
        where = ", ".join(f"{f}:{n}" for f, n, _ in inp.ledger.bad[:5])
        notes.append(f"원장 {len(inp.ledger.bad)}줄을 못 읽었다({where})")
    if inp.mangru and "sub_cost_usd" not in inp.mangru:
        notes.append("하위 에이전트 비용을 못 읽었다 — 본 세션 비용만 셌다")
    out = {"phases": [{"name": p, "state": _phase_state(phases[p], p, ev, inp.live), "steps": phases[p]} for p in PHASES],
           "decided_free": free, "unstaged": unstaged, "has_ledger": bool(inp.ledger and inp.ledger.tasks),
           "wait": _wait(inp), "cost": _cost(inp.mangru, inp.now), "notes": notes, "ended_at": _ended_at(inp),
           # 큰 단계마다 첫 근거 시각 — 작업 흐름 상세 패널의 큰 아홉 칸이 단계 이름 밑에 단다(이슈 #1082)
           "evidence": {k: _iso(v) for k, v in ev.items()}}
    _number_steps(out)
    out.update(_open_marks(out, inp, open_phase))
    out.update(summary_of(out))
    return out


# ── 입력 모으기 ─────────────────────────────────────────────────────────────

def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _sdd(text, file, plan_of):
    first = wl.parse_sdd(text, "", file=file)
    plan = plan_of(first.plan) if first.plan else ""
    return wl.parse_sdd(text, plan or "", file=file) if plan else first


def _repo_order(inp_merges):
    keys = [m.get("repo") for m in inp_merges if m.get("repo") in config.MERGE_REPOS]
    return list(dict.fromkeys(keys + sorted(config.MERGE_REPOS)))


def _far_plan(wt, rel, notes):
    """다른 PC 의 워크트리의 계획서 — 관제소가 받은 그 PC 의 커밋에서 읽는다. 아직 커밋 안 한 것은 빈 글이다."""
    try:
        return wl.plan_text(wt.repo, wt.head, rel) if wt.head else ""
    except wl.GitError as e:
        notes.append(f"git 기록을 못 읽었다 — {wt.slug}: {e}")
        return ""


def _ledger_for(conn, rnd, issue, *, live, notes, merges=()):
    """원장 고르기(spec 5.4·5.5). 조정 이슈는 본문 원장, 도는 회차는 워크트리, 끝난 회차는 사본 → git 인계 기록."""
    if tracker.has_coord_tag(issue.get("tags")):
        return wl.coord_tasks(issue.get("body") or "")
    if live and rnd.pc:
        got, whys = wl.far_ledger(rnd.iid, rnd.pc)
        notes += [f"{rnd.pc} 의 원장을 못 읽었다 — {w}" for w in whys]
        if got is None:
            return None
        kind, rel, text, wt = got
        return _sdd(text, rel, lambda p: _far_plan(wt, p, notes)) if kind == "sdd" else wl.parse_handoff(text, file=rel)
    if live:
        found, errs = wl.worktrees_for(rnd.iid)
        notes += [f"git 기록을 못 읽었다 — {e}" for e in errs]
        for _key, wt in found:
            live_files = wl.sdd_live(wt)
            if live_files:
                rel, text = live_files[-1]
                return _sdd(text, rel, lambda p, wt=wt: _read(os.path.join(wt, p)) or "")
            text = _read(os.path.join(wt, "HANDOFF.md"))
            if text is not None:
                return wl.parse_handoff(text, file="HANDOFF.md")
        return None
    copies = sorted((c for c in wl.sdd_copies(conn, rnd.iid) if _in_round(rnd, c.get("copied_at") or "")),
                    key=lambda c: (c["copied_at"], c["id"]))
    if copies:
        c = copies[-1]
        spec = config.MERGE_REPOS.get(c.get("repo")) or {}

        def plan_of(p):
            if not spec:
                return ""
            try:
                return wl.plan_text(spec.get("path") or "", spec.get("base") or "HEAD", p)
            except wl.GitError as e:          # 「계획서 없음」이 아니다 — notes 가 있으면 캐시하지 않는다
                notes.append(f"git 기록을 못 읽었다 — {c.get('repo')}: {e}")
                return ""
        return _sdd(c["content"], c["file_path"], plan_of)
    boxed = tracker.box_bgs(conn, rnd.iid)
    for key in _repo_order(merges):
        spec = config.MERGE_REPOS[key]
        try:
            vers = wl.handoff_versions(spec.get("path") or "", spec.get("base") or "HEAD", rnd.iid, boxed=boxed)
        except wl.GitError as e:
            notes.append(f"git 기록을 못 읽었다 — {key}: {e}")
            continue
        vers = [v for v in vers if _in_round(rnd, v[1])]
        if vers:
            first = wl.parse_handoff(vers[0][2], file="HANDOFF.md")
            last = wl.parse_handoff(vers[-1][2], file="HANDOFF.md")
            return wl.mark_mid(first, last)
    return None


_ASK = object()                   # 「부른 쪽이 mangru 행을 안 줬다 — 직접 묻는다」(None 은 「물었는데 없다」)


def _ask_mrow(rnd):
    return sessionref.get().by_id([rnd.sid]).get(rnd.sid) if rnd.sid else None


def load_inputs(conn, rnd, *, live, now, mrow=_ASK):
    notes = []
    path = transcript.path_for(rnd.sid) if rnd.sid else None
    if live:                       # 도는 회차는 목록을 지을 때마다 묻는다 — 늘어난 몫만 읽는다
        facts = sessfacts.get(path, scan=True)
        scan = facts and facts["scan"]
    else:
        scan = transcript.scan(path) if path else None
    issue = tracker.get(conn, rnd.iid) or {}
    decs = [dict(d) for d in tracker.decisions(conn, rnd.iid) if _in_round(rnd, d["created"])]
    reps = [r for r in tracker.reports_for(conn, rnd.iid) if _in_round(rnd, r["created"])]
    mrgs = [m for m in tracker.merge_reqs_for(conn, rnd.iid) if _in_round(rnd, m["created"])]
    cmts = sorted((c for c in tracker.commits_for(conn, rnd.iid) if _in_round(rnd, c.get("at") or "")),
                  key=lambda c: (c["at"], c["id"]))       # tracker.commits_in_session 과 같은 at 비교·순서
    ledger = _ledger_for(conn, rnd, issue, live=live, notes=notes, merges=mrgs)
    if mrow is _ASK:
        mrow = _ask_mrow(rnd)
    return Inputs(rnd, live, now, scan, decs, reps, mrgs, cmts, ledger, notes,
                  mrow, mrow is not None or not rnd.sid)


# ── 캐시 ────────────────────────────────────────────────────────────────────

def _fingerprint(conn, rnd):
    path = transcript.path_for(rnd.sid) if rnd.sid else None
    st = transcript.stamp(path or "", "")
    d = conn.execute("SELECT COUNT(*) n, MAX(COALESCE(answered_at, created)) m FROM issue_decision"
                     " WHERE issue_id=?", (rnd.iid,)).fetchone()
    m = conn.execute("SELECT COUNT(*) n, MAX(updated) u FROM merge_request WHERE issue_id=?",
                     (rnd.iid,)).fetchone()
    r = conn.execute("SELECT COUNT(*) n FROM issue_report WHERE issue_id=?", (rnd.iid,)).fetchone()
    boxed = tracker.box_bgs(conn, rnd.iid)          # 붙은 상자 세션이 늘면 읽을 인계 판이 는다(이슈 #20643). 없으면 옛 열쇠 그대로다
    tail = f"|box:{','.join(sorted(boxed))}" if boxed else ""
    return f"{st}|{d['n']}:{d['m']}|{m['n']}:{m['u']}|{r['n']}|{rnd.end}{tail}"


def steps_for(conn, rnd, *, live, now=None, mrow=_ASK):
    """끝난 회차는 영구 캐시(키: 세션 id + 대화 기록 크기·수정 시각 + 결정·머지·리포트 지문),
    도는 회차는 15초. **읽기 실패는 캐시하지 않는다** — git 을 못 읽은 조립(`inp.notes`)은 저장하지 않는다(spec 6.2).
    재료는 다 읽었는데 알림이 붙은 끝난 회차(대화 기록이 지워짐, 원장 줄 모양)는 다시 조립해도 같은 답이라 `NOTED_TTL_S`
    만 둔다 — 저장하지 않던 때는 그런 회차 37개가 목록을 열 때마다 git 을 다시 불렀다(이슈 #20027). 대화 기록이나
    세션 id 가 나중에 생기면 키가 바뀐다.
    mangru 가 아직 색인하지 않은 끝난 회차(`mangru_ok` 거짓)도 저장하지 않는다 — 지문에 mangru 가 없어
    비용·끝난 시각이 「없음」으로 영영 얼어붙는다. mrow: 목록이 한 번에 물어 둔 mangru 행(없었으면 None) — 안 주면
    회차마다 묻는데, 하위 에이전트 합을 세느라 물음 하나가 약 16ms 다.
    금액(`cost`)은 캐시에서 꺼낼 때도 지금 행으로 다시 셈한다 — 비용은 회차가 끝난 뒤에도 고쳐지는데(다시 셈, 새 단가) 지문에는
    없어서, 끝난 순간의 0달러가 영영 남았다(이슈 #20700). 행이 없으면 캐시의 금액을 둔다."""
    now = now or dt.datetime.now()
    # 키 머리 `ss3-` — 막대(`summary_of`)가 바뀌면 영구 캐시된 끝난 회차가 옛 막대를 계속 낸다. 조립 결과의
    # 모양이나 근거 규칙을 바꾸면 이 머리를 올린다(이슈 #1031 `ss-` → `ss2-`, #1082 리포트 근거 `ss2-` → `ss3-`).
    key = "ss3-" + hashlib.sha1(f"{rnd.sid or rnd.bg}|{live}|{_fingerprint(conn, rnd)}".encode()).hexdigest()[:24]
    hit = cache.load(key, ttl=LIVE_TTL_S if live else float("inf"))
    if hit is not None and (live or not hit[0].get("notes") or hit[1] < NOTED_TTL_S):
        if live:
            return hit[0]
        if mrow is _ASK:
            mrow = _ask_mrow(rnd)
        return {**hit[0], "cost": _cost(mrow, now)} if mrow else hit[0]
    inp = load_inputs(conn, rnd, live=live, now=now, mrow=mrow)
    out = assemble(inp)
    if not inp.notes and (live or inp.mangru_ok):
        cache.save(key, out)
    return out


# ── 펼친 조각(spec 4.4) ─────────────────────────────────────────────────────
# 조립 판단은 여기서 다시 하지 않는다 — `assemble` 이 낸 dict 를 HTML 로만 옮긴다. 글은 모두 `ui.esc`.

ANSWER_NOTE = "여기서 답하면 결정 화면에서 답한 것과 같습니다"
CARD_NOTE = ("카드는 이 이슈의 대화 면에서 답합니다 — 대화 면에서 보낸 글은 카드 답 뒤에 붙습니다")


def _hm(at):
    return at[11:16] if at and len(at) >= 16 else ""


def _links(links):
    if not links:
        return ""
    return ('<p class="sl-lk">' + "".join(f'<a href="{ui.addr(ui.esc(h))}">{ui.esc(t)}</a>' for t, h in links)
            + "</p>")


def _opts(dec):
    try:
        return tracker.decision_options({"options": dec.get("options")})
    except (KeyError, TypeError):
        return []


def _opt_form(action, keep, n, label):
    """선택지 단추 한 개. 「현 상태 유지」는 번호 없이 `sq=1` 을 싣고 숫자 키에서 빠진다(.sq) — 선택지가 그것 하나뿐인
    결정에 맨 번호 답이 오면 `decisions.handle_answer` 가 400 으로 돌려보내므로(이슈 #1326), 고른 것이 분명한 이 단추는
    표식을 실어 통과한다. 결정 대기 카드의 꼬리 줄 단추와 같은 계약이다."""
    if str(label).startswith(tracker.STATUS_QUO_PREFIX):
        return (f'<form action="{ui.addr(action)}" method="post">{keep}{ui.hidden("sq", "1")}'
                f'<button type="submit" class="sl-opt sq" name="opt" value="{n}">{ui.esc(label)}</button></form>')
    return (f'<form action="{ui.addr(action)}" method="post">{keep}'
            f'<button type="submit" class="sl-opt" name="opt" value="{n}">{n}) {ui.esc(label)}</button></form>')


def _decision_body(st, ctx):
    dec = st.get("decision") or {}
    did = dec.get("id")
    import decisions    # 함수 안 — decisions 는 결정 화면 전부를 싣는다
    opts = _opts(dec)
    paged = tracker.is_page_opts(opts)          # 제 화면이 있는 카드는 보기 글을 뺀 까닭과 그 화면의 링크만 낸다(이슈 #20726)
    text = decisions.page_why(dec) if paged else dec.get("body") or ""
    body = f'<p class="sl-one">{ui.esc(text)}</p>' if text else ""
    if st["state"] != "w":
        ans = dec.get("answer") or ""
        return (f'<p class="sl-one"><b>{ui.esc(dec.get("title") or "")}</b></p>{body}'
                + (f'<p class="sl-one">답: {ui.esc(ans)}</p>' if ans else "") + _links(st["links"]))
    keep = (ui.hidden("token", ctx["token"]) + ui.hidden("back", "sessions")
            + ui.hidden("s", ctx["key"]) + ui.hidden("step", str(st["i"])))
    action = f"/decisions/{int(did)}/answer"
    if paged:
        return (f'<div class="sl-dec"><p class="sl-q">{ui.esc(dec.get("title") or "")}</p>{body}'
                f'{decisions.page_go(dec, "btn primary")}<p class="sl-note">{decisions.page_note(dec)}</p></div>' + _links(st["links"]))
    approve = tracker.is_approve_opts(opts)     # 승인 카드의 둘째 보기는 답 단추가 아니라 글 칸으로 간다(이슈 #20611)
    forms = "".join(decisions.fix_link(f"slfix{int(did)}", "sl-opt") if approve and n == 2 else
                    _opt_form(action, keep, n, label) for n, label in enumerate(opts, 1))
    mark, ph = ((f' id="slfix{int(did)}"', decisions.FIX_PLACEHOLDER) if approve else ("", "선택지 밖 답"))
    free = (f'<form class="sl-free-ans" action="{ui.addr(action)}" method="post" data-draft="step-answer:{int(did)}">{keep}'
            f'<input type="text"{mark} name="text" placeholder="{ph}" autocomplete="off">'
            '<button type="submit" class="sl-opt">직접</button></form>')
    return (f'<div class="sl-dec"><p class="sl-q">{ui.esc(dec.get("title") or "")}</p>{body}'
            f'<p class="sl-act">답하기 ▸</p>{forms}{free}'
            f'<p class="sl-note">{ANSWER_NOTE}</p></div>' + _links(st["links"]))


def _questions(card):
    qs = ((card or {}).get("input") or {}).get("questions") or []
    return [q for q in qs if isinstance(q, dict)]


def _card_body(st, ctx):
    card = st.get("card") or {}
    qs = _questions(card)
    if st["state"] == "w":
        items = ""
        for q in qs:
            opts = "".join(f'<li>{ui.esc(o.get("label") or "")}'
                           + (f' <span class="sl-dim">{ui.esc(o.get("description") or "")}</span>'
                              if o.get("description") else "") + "</li>"
                           for o in (q.get("options") or []) if isinstance(o, dict))
            items += (f'<div class="sl-cq"><span class="sl-tag">{ui.esc(q.get("header") or "")}</span>'
                      f' {ui.esc(q.get("question") or "")}<ul class="sl-picks">{opts}</ul></div>')
        # 웹 터미널 「답하기 ▸」 단추는 걷었다(이슈 #2395) — 답은 대화 면에서 한다(CARD_NOTE)
        return f'{items}<p class="sl-note">{CARD_NOTE}</p>'
    if card.get("rejected"):
        return '<p class="sl-one">사람이 답을 고르지 않고 되물었다</p>'
    answers = card.get("answers") or {}
    rows = ""
    for q in qs:
        text = q.get("question") or ""
        got = str(answers.get(text, ""))
        labels = {str(o.get("label") or "") for o in (q.get("options") or []) if isinstance(o, dict)}
        free = ' <span class="sl-tag">직접 씀</span>' if got and got not in labels else ""
        rows += f'<li><span class="sl-dim">{ui.esc(text)}</span> → {ui.esc(got or "—")}{free}</li>'
    return f'<ul class="sl-picks">{rows}</ul>'


def _step_li(st, ctx):
    open_ = ctx["open_step"] == st["i"]
    kind = st["kind"]
    if kind == "decision":
        inner = _decision_body(st, ctx)
    elif kind == "card":
        inner = _card_body(st, ctx)
    else:
        inner = _links(st["links"]) or f'<p class="sl-one">{ui.esc(st["name"])}</p>'
    mid = ' <span class="sl-tag">중간에 생김</span>' if st.get("mid") else ""
    tag = f' <span class="sl-tag">{ui.esc(st["tag"])}</span>' if st.get("tag") else ""
    cls = f'sl-st {ui.esc(st["state"])}' + (" open" if open_ else "")
    return (f'<li class="{cls}" data-i="{int(st["i"])}" tabindex="0" aria-expanded="{"true" if open_ else "false"}"><span class="sl-ic" aria-hidden="true"></span>'
            f'<span class="sl-nm"><span class="sl-nt">{ui.esc(st["name"])}</span>{mid}{tag}</span>'
            f'<span class="sl-wh">{ui.esc(_hm(st.get("at") or ""))}</span>'
            f'<div class="sl-sb"{"" if open_ else " hidden"}>{inner}</div></li>')


def _total_line(total, c):
    """펼친 요약의 전 회차 합 줄(이슈 #20209) — 회차가 하나면 없다."""
    if total is None or total.rounds <= 1:
        return ""
    here = f"{sl.money(c['usd'], c.get('unpriced'))}({sl.tok_text(c['total'])})" if c else sl.COST_PENDING
    whole = sl.money(total.usd, bool(total.unpriced)) + ("" if total.tokens is None else f"({sl.tok_text(total.tokens)})")
    out = f"이번 회차 {here} · {total.rounds}회차 합 {whole}"
    if total.run is not None:          # 이슈 줄 시간과 같은 합(이슈 #20485 5-1) — 머리의 시간은 이번 회차 것이라 합은 여기에 둔다
        out += f" · 돈 시간 합 {sl.dur_text(total.run)}"
    if total.pending:
        out += f" · 집계 전 회차 {total.pending}개 빠짐"
    line = f'<p class="sl-one">{ui.esc(out)}</p>'
    if total.unpriced:
        line += f'<p class="sl-dim">단가를 못 찾은 모델이 든 회차 {total.unpriced}개 — 합이 실제보다 적다</p>'
    return line


def _unpriced_line(c):
    """이번 회차에 단가를 못 찾은 모델이 들었으면 한 줄(이슈 #20211) — 그 모델 몫이 0 으로 빠져 금액이 모자란다."""
    if not c.get("unpriced"):
        return ""
    return '<p class="sl-dim">단가를 못 찾은 모델이 들어 이 금액은 실제보다 적다</p>'


def _part_money(c, usd, tokens):
    """본 세션이나 하위 에이전트 한쪽의 금액. 단가를 못 찾은 몫이 어느 쪽인지 모르므로 토큰을 쓴 쪽은 둘 다 모자랄 수 있다고 적는다."""
    return sl.money(usd, bool(c.get("unpriced") and tokens))


def _summary(steps, rnd, cost_text, total=None):
    w = steps.get("wait") or {}
    segs = "".join(f'<i class="{"m" if k == "m" else "w"}" style="flex:{max(0.0, float(f)):.4f}"></i>'
                   for k, f in (w.get("segs") or []))
    c = steps.get("cost")
    money = ""
    if c:
        def tok(n):
            return sl.tok_text(n or 0)
        sub_tok = c.get("sub_total") or 0
        age = f" · {sl.dur_text(c['age_min'])} 전 기준" if c.get("age_min") is not None else ""
        money = (f'<p class="sl-one">총 토큰 {tok(c["total"])} · 캐시 읽기 {tok(c["cache_read"])}'
                 f' · 새 입력 {tok(c["new_input"])} · 출력 {tok(c["output"])}</p>'
                 f'<p class="sl-one">본 세션 {_part_money(c, c["main_usd"], c["total"] - sub_tok)}'
                 f' · 하위 에이전트 {int(c["sub_n"])}개'
                 f' {_part_money(c, c["sub_usd"], sub_tok)}</p>{_total_line(total, c)}'
                 f'{_unpriced_line(c)}<p class="sl-dim">{ui.esc(c.get("basis") or sl.COST_BASIS)}{age}</p>')
    else:
        money = f'<p class="sl-dim">{ui.esc(sl.COST_PENDING_TITLE)}</p>{_total_line(total, c)}'
    run = sl.run_text(w.get("run_min") or 0, False)
    cost_text = cost_text or (sl.money(c["usd"], c.get("unpriced")) if c else sl.COST_PENDING)
    cost = (f'<span title="{ui.esc(sl.COST_PENDING_TITLE)}">{ui.esc(cost_text)}</span>'
            if cost_text == sl.COST_PENDING else ui.esc(cost_text))
    return (f'<details class="sl-sum"><summary>시작 {ui.esc(_hm(rnd.start))} · {ui.esc(run)}'
            f' · {cost} ▸</summary>'
            f'<p class="sl-one">일함 {ui.esc(sl.run_text(w.get("work_min") or 0, False))} · 나를 기다림'
            f' {ui.esc(sl.run_text(w.get("me_min") or 0, False))}</p>'
            f'<div class="sl-wtb">{segs}</div>{money}{_usage_link(rnd)}</details>')


USAGE_LABEL = "사용량에서 보기"


def _usage_link(rnd):
    """토큰 사용량 화면의 이 이슈 상세로(이슈 #20436) — 처음부터의 합(`days=all`). 번호 없는 회차면 빈 글."""
    iid = str(rnd.iid or "")
    if not (iid.isascii() and iid.isdigit()):
        return ""
    return (f'<p class="sl-usp"><a class="sl-us" href="{ui.base()}/usage?issue={int(iid)}&amp;days=all">'
            f'{ui.icon("data_usage")}{USAGE_LABEL}</a></p>')


def _free_decided(free):
    if not free:
        return ""
    items = "".join(f'<li>{ui.esc(d.get("title") or "")} → {ui.esc(d.get("answer") or "")}'
                    f' <a href="{ui.base()}/decisions?f=all&amp;d={int(d["id"])}">결정</a></li>' for d in free)
    return (f'<details class="sl-sdg"><summary>세션이 정한 것 {len(free)}</summary>'
            f'<ul class="sl-picks">{items}</ul></details>')


def render_steps(steps, rnd, *, token, rounds, watch="", relaunch=False, spot=None, quiet=False,
                 open_step=None, cost_text=None, cost_total=None):
    """회차 하나의 펼친 조각(spec 4.4) — 지난 회차 줄 · 알림 · 띄우기 · 큰 단계와 단계 줄 ·
    세션이 정한 것 · 단계를 모르는 결정·카드 · 관전 링크 · 요약.
    watch: 관전 주소 — 호출부가 브랜치 바로가기 묶음(`links.branch_entries`)에서 얻는다(이슈 #1119). 비면 링크가 없다.
    spot: 「다시 띄우기」가 뜰 PC 와 못 띄우는 말(`issues.launch_marks` 의 값, 이슈 #20676). 다른 PC 가 없으면 None 이다."""
    import issues       # 함수 안 — issues 가 sessionlist 를 거쳐 이 모듈을 싣는다
    key = rnd.bg[:8]
    ctx = {"token": token, "key": key, "open_step": open_step}
    html = "".join(ui.alert("단계 일부를 못 읽었다", n) for n in steps.get("notes") or [])
    prev = [r for r in rounds if r.n < rnd.n and r.bg]
    if prev:
        html += ('<p class="sl-rds">' + " → ".join(
            f'<a href="{ui.base()}/sessions?s={ui.esc(r.bg[:8])}">회차 {r.n}</a>' for r in prev)
            + f' → <b>회차 {rnd.n}</b></p>')
    pc, shut = (spot or {}).get("launch_pc", ""), (spot or {}).get("launch_shut", "")
    if relaunch and shut:
        html += (f'<p class="sl-launch"><a class="sl-shut" href="{ui.base()}/issues/{int(rnd.iid)}#launch">{ui.icon("lock")} '
                 f'{ui.esc(shut)}</a></p>')
    elif relaunch:
        html += (f'<form class="sl-launch" action="{ui.base()}/sessions/launch" method="post">'
                 f'{ui.hidden("token", token)}{ui.hidden("iid", str(rnd.iid))}{ui.hidden("s", key)}{ui.hidden("pc", pc) if pc else ""}'
                 f'<button type="submit" class="sl-go">{ui.icon("play_arrow")} {ui.esc(issues.at_pc("다시 띄우기", pc))}</button></form>')
    phases = ""
    for p in visible_phases(steps.get("phases")):
        lis = "".join(_step_li(st, ctx) for st in p["steps"])
        phases += (f'<li class="sl-ph {ui.esc(p["state"])}"><div class="sl-phh">'
                   f'<span class="sl-pi" aria-hidden="true"></span><span class="sl-pn">{ui.esc(p["name"])}</span>'
                   f'<span class="sl-pm">{rnd.n}회차</span></div>'
                   + (f'<ul class="sl-steps">{lis}</ul>' if lis else "") + "</li>")
    html += f'<ul class="sl-phs">{phases}</ul>'
    html += _free_decided(steps.get("decided_free") or [])
    un = steps.get("unstaged") or []
    if un:
        opened = any(st["state"] == "w" for st in un) or any(st["i"] == open_step for st in un)
        html += (f'<details class="sl-sdg"{" open" if opened else ""}><summary>단계를 모르는 결정·카드'
                 f' {len(un)}</summary><ul class="sl-steps">'
                 + "".join(_step_li(st, ctx) for st in un) + "</ul></details>")
    if quiet and watch:
        html += f'<p class="sl-lk"><a href="{ui.addr(ui.esc(watch))}">{ui.esc(links.WATCH_LABEL)} ▸</a></p>'
    return html + _summary(steps, rnd, cost_text, cost_total)
