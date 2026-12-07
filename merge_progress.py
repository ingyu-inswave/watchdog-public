"""머지 진행 모델(이슈 #1328) — 이슈 머지 띠·「지금」 요청 줄·게이트 로그 보기가 읽는 자료. 그림은 그리지 않는다.

재료는 머지 워커가 남기는 두 표다(`merge_progress` — 요청마다 네 시각, `merge_stage` — 단계 사건, 스키마 주석은
`tracker.py`). 화면 결정은 `specs/2026-10-27-merge-progress-mockups/decisions.md` 가 정본이다 — 여기 상수의 근거도
그 표의 번호로 적는다.

- 경과·「HH:MM 시작」·보통 시간은 **워커가 집어 든 때**(`picked_at`)부터 센다(구현자 검토 9). 「20분 시한」은 게이트
  명령 예산 시작(`gate_start_at`) + `GATE_BUDGET_SEC` 다. 집은 때가 없는 도는 요청(이 표 전에 등록됐거나 팀 모드
  실행기)은 `updated` 를 시작으로 쓴다(`start_estimated`).
- 「게이트 보통」은 저장소마다 **읽을 때 센다**(요청이 끝날 때 따로 저장하지 않는다 — 끝난 요청이 생기면 다음 읽기가
  곧 새 값이다. 질의는 최근 머지 200건 안이라 싸다). 머지된 요청만, 게이트를 실제로 돈 것만(건너뜀·시한 초과·원격
  실패 뒤 로컬 한 번은 뺀다 — RED·취소·보류는 머지되지 않아 저절로 빠진다), 최근 `NORMAL_WINDOW` 건의 가운데 값이고
  `NORMAL_MIN` 건 미만이면 씨앗 값(로그 추정)이다(구현자 검토 15~17). 값은 집은 때 → 끝난 때다.
- 단계별 보통은 번호 단계 **모두**가 `NORMAL_MIN` 건 이상일 때만 낸다 — 아니면 같은 폭(`equal_width`, 구현자 검토 16).
- 시작 전 단계 목록은 같은 저장소의 마지막 머지된 게이트의 단계, 없으면 결정 6 기본값, 그 밖 저장소는 셋(D3, 검토 19).
- 시각 글은 tracker 꼴(`YYYY-MM-DDTHH:MM:SS`, 로컬 시각)이고, 모든 함수가 `now`(naive datetime)를 받아 고정 시각으로 잴 수
  있다. 화면이 1초마다 경과를 세도록 `*_epoch`(초)도 같이 낸다.
"""
import datetime as dt
import os
import statistics
import time

import config
import gate_stages as gs
import gatelog
import merge_worker
import tracker

# 상태 낱말 — 「승인 대기」·「자동 차례」는 작업 흐름의 머지 호 낱말(`flow._ARC_WORD`) 그대로다(결정 10·18).
WORD = {"waiting": "승인 대기", "approved": "자동 차례", "running": "게이트 도는 중", "merged": "머지됨",
        "failed": "머지 실패"}
# 띠 꼴(아이콘·색 고르기용) — wait 승인 대기 · queue 자동 차례 · run 도는 중 · ok 머지됨 · fail 머지 실패
KIND = {"waiting": "wait", "approved": "queue", "running": "run", "merged": "ok", "failed": "fail"}
MERGED_VISIBLE_SEC = 30 * 60        # 머지됨 띠가 남는 시간(결정 29 — 눈 게이트 질문 3)
GATE_BUDGET_SEC = merge_worker.GATE_TIMEOUT_SEC
# 게이트 로그에서 뽑은 씨앗(검토 17, 시안 build.py). claude 는 claude-home 게이트(`scripts/claude-home-test`, 1단계 —
# 관제소 레인까지 옮겨 찍는다)를 손으로 한 번 돌린 벽시계 값이다(이슈 #2294 판 A 작업 5, 2026-12-03). watchdog 은 관제소
# 작업 레포 게이트(`bin/claude-test`)로, 옛 claude 씨앗(관제소 레인을 포함해 잰 값)을 그대로 옮겼다.
SEED_NORMAL_SEC = {"claude": 346.2, "watchdog": 148.8, "edge": 565.5}
NORMAL_WINDOW = 20
NORMAL_MIN = 5
BAND_CAP = 3                        # 한 이슈에 띠 셋까지(결정 34), 「지금」 줄도 셋까지(결정 22)
_NORMAL_SCAN = 200                  # 보통 시간을 찾을 최근 머지 행 수 — 게이트 건너뜀 행이 많다
_PLAN_SCAN = 50
FAIL_KIND_RED, FAIL_KIND_TIMEOUT, FAIL_KIND_HOLD = "빨강", "시한 초과", "보류"
_LIVE = ("waiting", "approved", "running")
_FMT = "%Y-%m-%dT%H:%M:%S"


# ── 시각 ────────────────────────────────────────────────────────────────────────

def _dt(s):
    if not s:
        return None
    try:
        return dt.datetime.strptime(str(s)[:19], _FMT)
    except ValueError:
        return None


def _iso(d):
    return d.strftime(_FMT) if d is not None else None


def _epoch(d):
    return time.mktime(d.timetuple()) if d is not None else None


def _sec(a, b):
    """b − a 초(정수) — 둘 중 하나라도 없으면 None."""
    if a is None or b is None:
        return None
    return int(round((b - a).total_seconds()))


def _hm(d, rnd=False):
    """「HH:MM」 — `rnd` 면 분 반올림(「19:44쯤 끝」, 결정 7), 아니면 내림(시한 — 그 분 안에 끊긴다)."""
    if d is None:
        return None
    if rnd:
        d = d + dt.timedelta(seconds=30)
    return d.strftime("%H:%M")


def _now(now):
    return now if now is not None else dt.datetime.now().replace(microsecond=0)


# ── 저장소 단위: 단계 목록·보통 시간 ───────────────────────────────────────────────

def _gate_events(evs):
    return [e for e in evs if not e["lane"] and e["name"] not in (gs.PREP, gs.UPLOAD)]


def stage_plan(conn, repo):
    """시작 전에 그릴 단계 목록(D3) → `{"names": (번호 단계…), "lanes": (같이 도는 레인…), "source": …}`.
    source: last_merged(같은 저장소의 마지막 머지된 게이트, 그 요청 `rid` 도 싣는다) · default(결정 6) · generic(셋).
    default 는 저장소 키가 아니라 그 저장소 게이트 명령의 갈래(`gate_stages.profile_of`)로 고른다 — claude-home 은
    `scripts/claude-home-test`(claude-home 갈래)를 부르고 `bin/claude-test` 갈래는 관제소 작업 레포 몫이다(이슈 #2294 판 A)."""
    rows = tracker.merge_reqs_recent(conn, repo, "merged", _PLAN_SCAN)
    stages = tracker.merge_stages_map(conn, [r["id"] for r in rows])
    for r in rows:
        evs = stages.get(r["id"]) or []
        gate = _gate_events(evs)
        if gate:
            names = (gs.PREP,) + tuple(e["name"] for e in gate) + (gs.UPLOAD,)
            lanes = tuple(e["name"] for e in evs if e["lane"])
            return {"names": names, "lanes": lanes, "source": "last_merged", "rid": r["id"]}
    profile = gs.profile_of((config.MERGE_REPOS.get(repo) or {}).get("gate"))
    if profile in gs.DEFAULT_STAGES:
        return {"names": gs.DEFAULT_STAGES[profile], "lanes": gs.DEFAULT_LANES.get(profile, ()), "source": "default",
                "rid": None}
    return {"names": gs.GENERIC_STAGES, "lanes": (), "source": "generic", "rid": None}


def _qualifies(p):
    return bool(p and p.get("picked_at") and p.get("finished_at") and p.get("gate_start_at")
                and not p.get("gate_skipped") and p.get("gate_ok") == 1 and not p.get("gate_timeout")
                and (p.get("gate_note") or "") != "fallback")


def repo_normal(conn, repo, plan=None):
    """저장소의 게이트 보통(D4) → `{"repo", "sec", "n", "seed", "stages", "equal_width", "recent"}`.

    sec — 집은 때 → 끝난 때의 가운데 값(초, 소수 한 자리). `n` 건이 `NORMAL_MIN` 미만이면 씨앗 값이고 `seed` 가 참
    (화면 「(로그 추정)」). 씨앗도 없는 저장소는 None. stages — 번호 단계 이름 → 가운데 값(초). 번호 단계 하나라도
    기록이 `NORMAL_MIN` 건 미만이면 None 이고 `equal_width` 가 참(같은 폭 칸, 단계 줄 「보통 기록 없음」).
    recent — 그 가운데 값을 셈한 행들의 id·집은 때·끝난 때·초 목록, 오래된 것 먼저(#2413 판 3 — 줄 판 막대). 4초 조각
    길에서도 돌지만 이미 든 값의 목록이라 질의를 더하지 않는다 — 막대는 줄 판 몸통만 그린다."""
    plan = plan or stage_plan(conn, repo)
    rows = tracker.merge_reqs_recent(conn, repo, "merged", _NORMAL_SCAN)
    prog = tracker.merge_progress_map(conn, [r["id"] for r in rows])
    picked = [r["id"] for r in rows if _qualifies(prog.get(r["id"]))][:NORMAL_WINDOW]
    pairs = [(i, _sec(_dt(prog[i]["picked_at"]), _dt(prog[i]["finished_at"]))) for i in picked]
    pairs = [(i, d) for i, d in pairs if d is not None and d >= 0]
    durs = [d for _, d in pairs]
    recent = [{"id": int(i), "start": prog[i]["picked_at"], "end": prog[i]["finished_at"], "sec": round(float(d), 1)}
              for i, d in reversed(pairs)]
    if len(durs) >= NORMAL_MIN:
        sec, seed = round(float(statistics.median(durs)), 1), False
    else:
        sec, seed = SEED_NORMAL_SEC.get(repo), True
    per = {}
    for evs in tracker.merge_stages_map(conn, picked).values():
        for e in evs:
            d = _sec(_dt(e["started_at"]), _dt(e["ended_at"]))
            if d is not None and d >= 0 and e["result"] == "done":
                per.setdefault(e["name"], []).append(d)
    stages = None
    if all(len(per.get(n, ())) >= NORMAL_MIN for n in plan["names"]):
        stages = {n: round(float(statistics.median(per[n])), 1) for n in plan["names"]}
        stages.update({n: round(float(statistics.median(v)), 1) for n, v in per.items()
                       if n in plan["lanes"] and len(v) >= NORMAL_MIN})
    return {"repo": repo, "sec": sec, "n": len(durs), "seed": seed, "stages": stages, "equal_width": stages is None,
            "recent": recent}


def next_pans(conn, iid):
    """다음 판(D9) — `now_model.next_pans` 그대로(`auto` = 그 판에 `wait:merge` 가 있나)."""
    import now_model        # 지연 import — now_model 이 화면 모듈을 끌고 온다
    return now_model.next_pans(conn, iid)


# ── 띠 하나 ──────────────────────────────────────────────────────────────────────

class _Ctx:
    """한 번의 읽기(쪽 하나)에서 저장소별 단계 목록·보통 시간과 살아 있는 요청 목록을 한 번씩만 센다."""

    def __init__(self, conn, now):
        self.conn, self.now = conn, _now(now)
        self._plan, self._normal, self._live = {}, {}, None
        self._facts = {}

    def plan(self, repo):
        if repo not in self._plan:
            self._plan[repo] = stage_plan(self.conn, repo)
        return self._plan[repo]

    def normal(self, repo):
        if repo not in self._normal:
            self._normal[repo] = repo_normal(self.conn, repo, self.plan(repo))
        return self._normal[repo]

    def live(self):
        if self._live is None:
            self._live = tracker.merge_reqs_live(self.conn)
        return self._live

    def facts(self, ids):
        """→ (prog, stg) — 처음 보는 id 만 묶음 질의 둘로 읽고 id 별로 기억한다(차례 행의 앞 건 셈이 다시 친다)."""
        ids = [int(i) for i in ids]
        new = sorted({i for i in ids if i not in self._facts})
        if new:
            prog, stg = tracker.merge_progress_map(self.conn, new), tracker.merge_stages_map(self.conn, new)
            for i in new:
                self._facts[i] = (prog.get(i), stg.get(i) or [])
        prog, stg = {}, {}
        for i in ids:
            p, evs = self._facts[i]
            if p is not None:
                prog[i] = p
            if evs:
                stg[i] = evs
        return prog, stg


def _stage_list(row, p, evs, plan, normal, now):
    """번호 단계와 같이 도는 레인 → (stages, lanes, no_stage_data)."""
    state = row["state"]
    finished = state in ("merged", "failed")
    gate_red = bool(p and p.get("gate_end_at") and p.get("gate_ok") == 0)
    norm = normal["stages"] or {}
    by = {e["name"]: e for e in evs}
    gate = _gate_events(evs)
    waiting = state in ("waiting", "approved")
    no_data = (not waiting) and not gate and not (p and p.get("gate_skipped"))
    if waiting:
        names, lanes, by = list(plan["names"]), list(plan["lanes"]), {}
    elif no_data:
        names, lanes = list(gs.GENERIC_STAGES), []
        by = {k: v for k, v in by.items() if k in (gs.PREP, gs.UPLOAD)}
        by[gs.GENERIC_GATE] = _generic_gate_event(row, p)
    else:
        names = [n for n in plan["names"] if n != gs.UPLOAD]
        names += [e["name"] for e in gate if e["name"] not in names]
        names.append(gs.UPLOAD)
        lanes = list(plan["lanes"]) + [e["name"] for e in evs if e["lane"] and e["name"] not in plan["lanes"]]

    def one(name, n, lane):
        e = by.get(name)
        if e is None:
            st = "close" if (finished or gate_red) and not waiting else "todo"
            if state == "merged" and (no_data or name == gs.PREP):
                st = "done"                             # 옛 요청(기록 없음)이 머지됐다 — 칸 셋을 끝남으로
            elif no_data and name == gs.PREP and by.get(gs.GENERIC_GATE):
                st = "done"                             # 게이트가 돌고 있으면 준비는 지났다
        else:
            st = {"run": "run", "done": "done", "fail": "fail", "close": "close"}.get(e["result"], "todo")
            if st == "run" and finished:
                st = "done" if state == "merged" else "fail"
        s0, s1 = (_dt(e.get("started_at")), _dt(e.get("ended_at"))) if e else (None, None)
        return {"name": name, "n": n, "state": st, "lane": lane,
                "started_at": _iso(s0), "ended_at": _iso(s1), "took_sec": _sec(s0, s1),
                "elapsed_sec": _sec(s0, now) if st == "run" else None,
                "started_epoch": _epoch(s0) if st == "run" else None,
                "normal_sec": norm.get(name), "offset": e.get("log_offset") if e else None}
    stages = [one(nm, i + 1, False) for i, nm in enumerate(names)]
    lane_list = [one(nm, None, True) for nm in lanes]
    return stages, lane_list, no_data


def _generic_gate_event(row, p):
    """단계 자료가 없을 때 「게이트」 칸 하나를 D1 시각으로 만든다(결정 33)."""
    p = p or {}
    if not p.get("gate_start_at"):
        if row["state"] == "running":
            return {"name": gs.GENERIC_GATE, "started_at": p.get("picked_at") or row["updated"], "ended_at": None,
                    "result": "run", "log_offset": None, "lane": 0}
        return None
    res = "run"
    if p.get("gate_end_at"):
        res = "done" if p.get("gate_ok") == 1 else "fail"
    return {"name": gs.GENERIC_GATE, "started_at": p["gate_start_at"], "ended_at": p.get("gate_end_at"),
            "result": res, "log_offset": None, "lane": 0}


def _fail_kind(row, p):
    """실패 종류 — 시한 초과·보류·빨강(D8). `_fail_info` 와 `fail_briefs` 가 같이 쓴다."""
    detail = row.get("detail") or ""
    p = p or {}
    if (p.get("gate_timeout") or detail.startswith("게이트 타임아웃")
            or "남은 예산 안에 끝나지 않았다" in detail):
        return FAIL_KIND_TIMEOUT
    if detail.startswith((merge_worker._HOLDS_PREFIX, merge_worker._SYNC_HOLDS_PREFIX)):
        return FAIL_KIND_HOLD
    return FAIL_KIND_RED


def _fail_stage(stage, p):
    """실패 단계 대체 — 실패 사건이 없으면 진행 시각으로 준비·올리기를 가른다(그 밖 None)."""
    if stage is None and p.get("picked_at") and not p.get("gate_start_at") and not p.get("gate_skipped"):
        return gs.PREP                                  # 게이트 전(충돌·사전 점검)에서 끝났다
    if stage is None and p.get("gate_ok") == 1:
        return gs.UPLOAD                                # 게이트는 초록, 올리기에서 끝났다
    return stage


def _fail_info(row, p, stages, profile):
    """실패 띠의 재료(D8) → {"stage", "line", "kind", "detail"}."""
    detail = row.get("detail") or ""
    p = p or {}
    kind = _fail_kind(row, p)
    stage = next((s["name"] for s in stages if s["state"] == "fail" and s["name"] != gs.GENERIC_GATE), None)
    stage = _fail_stage(stage, p)
    line = ""
    if stage not in (gs.PREP, gs.UPLOAD) and p.get("gate_start_at"):
        line = gs.first_fail_line(profile, gatelog.read(row["id"]) or "")
    if not line:
        line = gs.strip_ansi(next((ln.strip() for ln in detail.splitlines() if ln.strip()), ""))[:gs.FAIL_LINE_MAX]
    return {"stage": stage, "line": line, "kind": kind, "detail": detail}


def gate_path(rid):
    """화면이 여는 게이트 로그 보기 주소(결정 20, 접두는 부르는 자리가 붙인다). 로그가 아직 없어도 선다(차례 전 안내).
    평문 `/merge/<id>/log` 는 기계가 읽는 길(API `log` 칸·`bin/merge-status`)에만 남는다."""
    return f"/merge/{int(rid)}/gate"


def _band(ctx, row, p, evs, nexts=None):
    state = row["state"]
    if state not in WORD:
        return None
    now = ctx.now
    repo = row.get("repo") or ""
    plan, normal = ctx.plan(repo), ctx.normal(repo)
    p = p or {}
    stages, lanes, no_data = _stage_list(row, p, evs, plan, normal, now)
    picked = _dt(p.get("picked_at"))
    start = picked or (_dt(row["updated"]) if state == "running" else None)
    created, finished_at = _dt(row["created"]), None
    if state in ("merged", "failed"):
        finished_at = _dt(p.get("finished_at")) or _dt(row["updated"])
    gate_start, gate_end = _dt(p.get("gate_start_at")), _dt(p.get("gate_end_at"))
    numbered = stages
    cur = next((s for s in numbered if s["state"] == "run"), None)
    if cur is not None:
        idx = cur["n"]
    elif state == "failed":
        idx = next((s["n"] for s in numbered if s["state"] == "fail"), len(numbered))
    elif state == "merged":
        idx = len(numbered)
    elif state == "running":
        idx = min(len(numbered), 1 + sum(1 for s in numbered if s["state"] == "done"))
    else:
        idx = 0
    b = {
        "rid": row["id"], "issue": row["issue_id"], "repo": repo, "branch": row["branch"], "base": row["base"],
        "state": state, "word": WORD[state], "kind": KIND[state],
        "created_at": row["created"], "picked_at": p.get("picked_at"), "gate_start_at": p.get("gate_start_at"),
        "gate_end_at": p.get("gate_end_at"), "finished_at": _iso(finished_at),
        "start_at": _iso(start), "start_hm": _hm(start), "start_epoch": _epoch(start),
        "start_estimated": state == "running" and picked is None,
        "now_epoch": _epoch(now),
        "where": p.get("gate_where") or "",
        "remote_batch": state == "running" and p.get("gate_where") == "remote",
        "stages": stages, "lanes": lanes, "idx": idx, "total": len(numbered),
        "stage_source": "generic" if no_data else ("events" if _gate_events(evs) else plan["source"]),
        "no_stage_data": no_data,
        "current": ({"name": cur["name"], "n": cur["n"], "elapsed_sec": cur["elapsed_sec"],
                     "started_epoch": cur["started_epoch"], "normal_sec": cur["normal_sec"]}
                    if cur is not None else None),
        "normal": normal,
        "elapsed_sec": None, "late_sec": None, "expect_end_at": None, "expect_end_hm": None,
        "expect_end_epoch": None, "deadline_at": None, "deadline_hm": None, "deadline_epoch": None,
        "ahead": None, "ahead_n": 0, "expect_start_at": None, "expect_start_hm": None, "start_unknown": False,
        "finished_hm": _hm(finished_at), "gate_sec": _sec(gate_start, gate_end),
        "run_sec": _sec(picked, finished_at), "total_sec": _sec(created, finished_at),
        "skipped": bool(p.get("gate_skipped")), "fail": None,
        "gate_href": gate_path(row["id"]),
        "next": nexts if nexts is not None else [],
    }
    sec = normal["sec"]
    if state == "running" and start is not None:
        b["elapsed_sec"] = _sec(start, now)
        if sec is not None:
            end = start + dt.timedelta(seconds=sec)
            b.update(expect_end_at=_iso(end), expect_end_hm=_hm(end, rnd=True), expect_end_epoch=_epoch(end))
            late = b["elapsed_sec"] - sec
            b["late_sec"] = int(round(late)) if late > 0 else None
        if gate_start is not None and gate_end is None:
            budget = merge_worker.repo_gate_budget(merge_worker._repo_key(row))   # 저장소 선언 시한(이슈 #1456)
            dl = gate_start + dt.timedelta(seconds=budget)
            b.update(deadline_at=_iso(dl), deadline_hm=_hm(dl), deadline_epoch=_epoch(dl),
                     gate_budget_min=budget // 60)
    if state in ("waiting", "approved"):
        _queue_estimate(ctx, row, b)
    if state == "failed":
        b["fail"] = _fail_info(row, p, stages, p.get("gate_profile") or "")
    return b


def _queue_estimate(ctx, row, b):
    """기다리는 요청의 「앞에 N건」·「~쯤 시작 · ~쯤 끝」(구현자 검토 18).

    「앞」은 같은 줄에서 이 요청보다 먼저 돌 요청이다: 도는 요청 전부 + 줄 차례(`tracker.merge_lane_key` — 당긴 행
    먼저 그다음 id 순, `merge_req_next` 와 같은 열쇠, 이슈 #2362)가 이 요청보다 앞인 자동 차례. 줄은 개인 모드(실행기 없음)면 **같은 저장소**다 — 워커·락이 저장소마다라
    (이슈 #1538) 다른 저장소 게이트는 이 요청을 막지 않는다. 팀 모드는 같은 실행기다(그 실행기의 개인 락 종류는
    한 번에 하나다). 시작 예상 =
    도는 앞 건의 예상 끝 + 그 사이 기다리는 앞 건들의 보통 합. 도는 앞 건이 보통보다 늦으면 시작 시각 모름."""
    slot = row.get("executor") or "local"
    lane = merge_worker._repo_key(row) if slot == "local" else None

    def _same_line(r):
        return ((r.get("executor") or "local") == slot
                and (lane is None or merge_worker._repo_key(r) == lane))
    me = tracker.merge_lane_key(row)
    ahead = [r for r in ctx.live() if _same_line(r) and r["id"] != row["id"]
             and (r["state"] == "running" or (r["state"] == "approved" and tracker.merge_lane_key(r) < me))]
    ahead.sort(key=lambda r: (r["state"] != "running", tracker.merge_lane_key(r)))
    b["ahead_n"] = len(ahead)
    now = ctx.now
    t, unknown = now, False
    if ahead:
        prog, stg = ctx.facts([r["id"] for r in ahead])
        first = ahead[0]
        fb = _band(ctx, first, prog.get(first["id"]), stg.get(first["id"]) or [])
        b["ahead"] = {"rid": first["id"], "issue": first["issue_id"], "repo": first.get("repo") or "",
                      "state": first["state"], "stage": (fb["current"] or {}).get("name") if fb else None,
                      "late": bool(fb and fb["late_sec"])}
        for r in ahead:
            sec = ctx.normal(r.get("repo") or "")["sec"]
            if r["state"] == "running":
                rb = fb if r is first else _band(ctx, r, prog.get(r["id"]), stg.get(r["id"]) or [])
                if rb is None or rb["late_sec"] or rb["expect_end_at"] is None:
                    unknown = True
                else:
                    t = max(t, _dt(rb["expect_end_at"]))
            elif sec is None:
                unknown = True
            else:
                t = t + dt.timedelta(seconds=sec)
    b["start_unknown"] = unknown
    if not unknown:
        b["expect_start_at"], b["expect_start_hm"] = _iso(t), _hm(t, rnd=True)
        own = b["normal"]["sec"]
        if own is not None:
            end = t + dt.timedelta(seconds=own)
            b.update(expect_end_at=_iso(end), expect_end_hm=_hm(end, rnd=True), expect_end_epoch=_epoch(end))


def _visible(b, now):
    if b is None:
        return False
    if b["state"] == "merged":
        end = _dt(b["finished_at"])
        return end is not None and (now - end).total_seconds() <= MERGED_VISIBLE_SEC
    return True


# ── 공개 함수 ──────────────────────────────────────────────────────────────────

def band(conn, rid, now=None, *, with_next=True):
    """요청 하나의 띠 자료(취소·없는 요청은 None). 보이는 창(머지됨 30분)은 거르지 않는다 — `issue_bands` 가 거른다."""
    row = tracker.merge_req(conn, rid)
    if row is None:
        return None
    ctx = _Ctx(conn, now)
    prog, stg = ctx.facts([rid])
    return _band(ctx, row, prog.get(rid), stg.get(rid) or [],
                 next_pans(conn, row["issue_id"]) if with_next else None)


def issue_bands(conn, iid, now=None):
    """이슈 하나의 머지 띠들(결정 21·34·35) — 저장소마다 가장 최근 요청 하나씩, 보이는 것만, 최근 것 먼저, 셋까지.

    보이는 것: 승인 대기·자동 차례·도는 중은 늘, 실패는 같은 저장소의 더 새 요청·취소가 올 때까지(가장 최근 요청이
    실패인 동안), 머지됨은 끝나고 `MERGED_VISIBLE_SEC` 동안. 취소·요청 없음은 띠가 없다. 저장소가 둘 이상이면 각 띠의
    `show_repo` 가 참이다(머리에 저장소 이름). `next` 는 이슈의 다음 판 — 띠마다 같은 목록이다."""
    ctx = _Ctx(conn, now)
    latest = {}
    for r in tracker.merge_reqs_for(conn, iid):
        latest[r.get("repo") or ""] = r
    rows = sorted(latest.values(), key=lambda r: -r["id"])
    prog, stg = ctx.facts([r["id"] for r in rows])
    nexts = None
    out = []
    for r in rows:
        if r["state"] not in WORD:
            continue
        if nexts is None:
            nexts = next_pans(conn, iid)
        b = _band(ctx, r, prog.get(r["id"]), stg.get(r["id"]) or [], nexts)
        if _visible(b, ctx.now):
            out.append(b)
    out = out[:BAND_CAP]
    multi = len({b["repo"] for b in out}) > 1
    for b in out:
        b["show_repo"] = multi
    return out


def live_bands(conn, now=None, repos=()):
    """살아 있는 요청(승인 대기·자동 차례·도는 중) 전부의 띠와 저장소 보통 → `{"bands": {rid: 띠}, "normals": {repo: 보통}}`.

    머지 큐 화면(이슈 #2413)이 4초마다 부른다 — `_Ctx` 하나라 단계 목록·보통은 저장소마다 한 번, 진행·단계 사건은 id
    묶음 질의 둘이다(차례 행의 앞 건 셈도 `_Ctx.facts` 기억을 탄다)(`band()` 를 행마다 부르면 행마다 새 `_Ctx`). 다음 판(`next`)은 싣지 않는다. `normals` 는 `repos`
    의 저장소마다 낸다(쉬는 줄 꼬리 재료)."""
    ctx = _Ctx(conn, now)
    rows = ctx.live()
    prog, stg = ctx.facts([r["id"] for r in rows])
    bands = {}
    for r in rows:
        b = _band(ctx, r, prog.get(r["id"]), stg.get(r["id"]) or [])
        if b is not None:
            bands[r["id"]] = b
    return {"bands": bands, "normals": {repo: ctx.normal(repo) for repo in repos}}


def fail_briefs(conn, rows):
    """실패 행들의 단계·종류 → `{rid: {"stage": str|None, "kind": str}}`(이슈 #2413 — 손댈 것 꼬리·정지 원인).

    **게이트 로그를 읽지 않는다**(화면 길이 4초마다 부른다) — 진행·단계 묶음 질의 둘. 단계는 번호 레인(`lane=0`)의
    첫 `fail` 사건(뭉뚱 「게이트」 칸 제외), 없으면 `_fail_info` 와 같은 대체(준비·올리기·None)."""
    ids = [r["id"] for r in rows]
    if not ids:
        return {}
    prog, stg = tracker.merge_progress_map(conn, ids), tracker.merge_stages_map(conn, ids)
    out = {}
    for r in rows:
        p = prog.get(r["id"]) or {}
        stage = next((e["name"] for e in stg.get(r["id"]) or ()
                      if not e.get("lane") and e.get("result") == "fail" and e["name"] != gs.GENERIC_GATE), None)
        out[r["id"]] = {"stage": _fail_stage(stage, p), "kind": _fail_kind(r, p)}
    return out


_NOW_ORDER = {"running": 0, "approved": 1, "waiting": 1, "failed": 2, "merged": 3}


def now_bands(conn, now=None, cap=BAND_CAP):
    """「지금」 결정·머지 카드의 요청 줄(결정 15·22) → `{"rows": [띠…], "more": N}`.

    이슈·저장소마다 가장 최근 요청을 보고 도는 것, 기다리는 것, 실패, 머지됨(30분 안) 순으로 셋까지, 넘치는 수는
    `more`(「외 N건」). 실패는 그 이슈가 닫히지 않았을 때만 선다 — 닫힌 이슈의 옛 실패가 첫 화면에 영영 남지 않게."""
    ctx = _Ctx(conn, now)
    # 최신 고르기와 머지됨 30분 거르기는 SQL 이 한다(이슈 #2142) — 화면이 4초마다 부르는데 이력 전체를 읽어 머지됨마다
    # 시각을 풀었다. 아래 거르기는 그대로 둔다(같은 판정, 후보만 줄었다).
    rows = tracker.merge_reqs_now(conn, _iso(ctx.now - dt.timedelta(seconds=MERGED_VISIBLE_SEC)))
    keep = []
    for r in rows:
        if r["state"] == "failed":
            iss = tracker.get(conn, r["issue_id"])
            if iss is None or iss.get("state") == "done":
                continue
        if r["state"] == "merged":
            end = _dt(r["updated"])
            if end is None or (ctx.now - end).total_seconds() > MERGED_VISIBLE_SEC:
                continue
        keep.append(r)
    keep.sort(key=lambda r: (_NOW_ORDER[r["state"]], r["id"]))
    prog, stg = ctx.facts([r["id"] for r in keep])
    bands = [b for b in (_band(ctx, r, prog.get(r["id"]), stg.get(r["id"]) or []) for r in keep)
             if _visible(b, ctx.now)]
    return {"rows": bands[:cap], "more": max(0, len(bands) - cap)}


def gate_view(conn, rid, now=None):
    """게이트 로그 보기의 자료(결정 20~24, 구현자 검토 12) — 없는 요청은 None.

    `stages`(번호 단계 — 이름·상태·시작·끝·걸린 시간·보통·로그 위치 `offset`), `lanes`(같이 도는 레인),
    `verdict`(판정 줄 유무와 위치), `running`(도는 중 — 덧붙임을 받는다), `final`(끝났다 — 파일이 정본으로 덮였다.
    도는 동안 받은 조각과 바이트가 다를 수 있으니 화면은 끝으로 바뀌는 순간 처음부터 한 번 다시 받는다),
    `remote_batch`(원격 — 끝나면 한꺼번에 온다, 따라가기 없음), `no_stage_split`(단계 위치가 없다 — 한 덩이로 보인다),
    `size`(지금 로그 바이트)."""
    b = band(conn, rid, now)
    if b is None:
        row = tracker.merge_req(conn, rid)
        if row is None:
            return None
        b = {"rid": rid, "issue": row["issue_id"], "repo": row.get("repo") or "", "branch": row["branch"],
             "base": row["base"], "state": row["state"], "word": "취소", "stages": [], "lanes": [],
             "remote_batch": False, "no_stage_data": True}
    p = tracker.merge_progress_map(conn, [rid]).get(rid) or {}
    try:
        size = os.path.getsize(gatelog.path(rid))
    except OSError:
        size = None
    running = b["state"] == "running"
    vo = p.get("verdict_offset")
    return {"rid": rid, "issue": b["issue"], "repo": b["repo"], "branch": b["branch"], "base": b["base"],
            "state": b["state"], "word": b["word"], "running": running, "final": not running,
            "remote_batch": b.get("remote_batch", False), "band": b,
            "stages": b["stages"], "lanes": b["lanes"],
            "verdict": {"present": vo is not None, "offset": vo},
            "no_stage_split": b.get("no_stage_data", True) or all(s["offset"] is None for s in b["stages"]),
            "has_log": size is not None, "size": size, "log_href": f"/merge/{rid}/log"}


CHUNK_MAX = 512 * 1024


def read_chunk(rid, offset=0, final=False, max_bytes=CHUNK_MAX):
    """게이트 로그를 `offset` 바이트부터 읽는다(결정 24 — 덧붙임만, ANSI 색 부호는 지움) →
    `{"text", "start", "end", "size", "reset", "missing"}`. 다음 받기는 `end` 부터다.

    `offset` 이 파일보다 크면(끝난 뒤 정본으로 덮여 줄었다) 처음부터 읽고 `reset` 이 참이다. 도는 중(`final` 거짓)에는
    마지막 줄바꿈까지만 낸다 — 반쯤 쓴 줄·잘린 UTF-8 글자를 내지 않는다. `max_bytes` 를 넘으면 그만큼만(줄 끝에서)."""
    try:
        size = os.path.getsize(gatelog.path(rid))
    except OSError:
        return {"text": "", "start": 0, "end": 0, "size": 0, "reset": False, "missing": True}
    reset = offset < 0 or offset > size
    start = 0 if reset else offset
    try:
        with open(gatelog.path(rid), "rb") as f:
            f.seek(start)
            data = f.read(max_bytes)
    except OSError:
        return {"text": "", "start": start, "end": start, "size": size, "reset": reset, "missing": True}
    whole = final and start + len(data) >= size
    if data and not whole and not data.endswith(b"\n"):
        k = data.rfind(b"\n")
        data = data[:k + 1] if k >= 0 else b""
    return {"text": gs.strip_ansi(data.decode("utf-8", "replace")), "start": start, "end": start + len(data),
            "size": size, "reset": reset, "missing": False}
