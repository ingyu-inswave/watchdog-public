"""머지 큐 행·줄 자료(이슈 #2413 판 1) — 순수 함수, HTML 없음, DB 를 열지 않는다.

값은 부르는 쪽(`merge_queue.queue_facts`)이 한 번 모아 `facts` 사전으로 넘긴다. 여기는 그 값으로 화면 행(손댈 것 ·
도는 중 · 차례 · 오늘 끝남)과 줄 행(저장소마다 하나)의 낱말·꼬리·오른쪽 시각을 고른다. 그리기는 `merge_rows_view`.
화면 결정은 `specs/2026-12-05-merge-queue-mockups/decisions.md` 가 정본이고(판단 번호), 꼬리 글의 말은 시안
`work/core.js`(`queueRow`·`runRow`·`failRow`·`mergedTail`·`laneBusy`)다.

`facts` 꼴(만드는 곳은 `merge_queue.queue_facts`) — 열쇠마다 값: now 시각 · rows 요청 dict 목록(merge_reqs, id 내림) ·
halts 저장소→사유 · halt_meta 저장소→dict 또는 None · repairs 요청 id→수리 상태 또는 None · bands 요청 id→띠 · normals
저장소→보통 · briefs 요청 id→(stage, kind) 사전 · titles 이슈 id→제목 · alive 저장소→True·False·None · owned 저장소
모음 또는 None · deploying bool · pending 저장소→(수 또는 None, 오류 글) · marks 저장소→deploy_marks 값 · auto bool.
(사전 글자 꼴로 적지 않는다 — `tests/test_css_hygiene.py` 가 docstring 의 중괄호를 CSS 규칙으로 읽는다.)

꼬리(`tail`)에는 앞머리 「큐 N · 저장소 · 」가 없다 — 그리는 쪽이 붙인다(판단 5, 한 곳).
"""
import datetime as _dt

import config
import merge_band
import merge_progress
import merge_queue
import merge_worker
import tracker

WORD = {"wait": "승인 대기", "fail": "실패", "run": "도는 중", "queue": "자동 차례", "ok": "머지됨", "off": "취소"}
LANE_WORD = {"halt": "정지", "run": "도는 중", "post": "머지 뒤 작업", "queue": "차례 기다림", "ok": "쉼"}
# 손댈 것에 서는 실패(판단 38) — 수리 중·재등록됨은 다른 손이 맡았고, 해소됨은 끝났다.
NEEDS_FAIL_KEYS = ("failed", "repair_idle", "repair_held")
# 오늘 끝남에 서는 해소 안 된 실패 — 손은 이미 갔지만 아직 머지는 아니다(날짜 무관).
DONE_FAIL_KEYS = ("repairing", "reregistered")
# 「배포 전」이 줄 꼬리에 서는 문턱(판단 36) — 근거 없는 경험값이다(12-04 실측 머지→배포 6분). 그 전에는 행 꼬리만.
DEPLOY_LATE_MIN = 10
TIMEOUT_TEXT = "시한 초과(부하 의심)"
HELD_CUT = 40
DETAIL_CUT = 60
UNKNOWN = "시각 모름"


# ── 작은 도움 ────────────────────────────────────────────────────────────────

def _repo(r):
    return merge_queue._repo_of(r)


def _first_line(text, cut=DETAIL_CUT):
    line = next((ln.strip() for ln in str(text or "").splitlines() if ln.strip()), "")
    return line[:cut]


def _when(stamp, now):
    """끝난·등록 시각 글 — 오늘이면 「HH:MM」, 아니면 「MM-DD HH:MM」."""
    s = str(stamp or "")
    if len(s) < 16:
        return ""
    return s[11:16] if s[:10] == now.strftime("%Y-%m-%d") else f"{s[5:10]} {s[11:16]}"


def _parse(stamp):
    try:
        return _dt.datetime.fromisoformat(str(stamp)[:19])
    except ValueError:
        return None


def _title(facts, r, suffix=""):
    t = (facts.get("titles") or {}).get(r["issue_id"]) or ""
    return (f"#{int(r['issue_id'])} {t}".rstrip()) + suffix


def _item(facts, r, kind, tail, time, *, band=None, folded=()):
    folded = list(folded)
    repo = _repo(r)
    return {"id": int(r["id"]), "kind": kind, "word": WORD[kind], "issue": int(r["issue_id"]),
            "title": _title(facts, r, " (수리)" if _is_repair(facts, r) else ""),
            "repo": repo, "repo_label": merge_queue._repo_label(repo), "tail": tail, "time": time,
            "band": band, "two": kind not in ("ok", "off") or bool(folded), "folded": folded, "row": r}


def _lane_order(key):
    keys = list(config.MERGE_REPOS)
    return keys.index(key) if key in keys else len(keys)


# ── 줄 사정(정지·수리·머지 뒤 작업) ─────────────────────────────────────────────

def repair_row(facts, repo):
    """정지한 줄의 수리 행 — 같은 저장소에서 정지를 건 이슈의, 정지 행보다 큰 id 의 도는 행(없으면 가장 작은 자동 차례).
    정지가 아니거나 meta 가 없으면 None."""
    if not (facts.get("halts") or {}).get(repo):
        return None
    meta = (facts.get("halt_meta") or {}).get(repo)
    if not meta:
        return None
    mine = [r for r in facts["rows"] if _repo(r) == repo and int(r["issue_id"]) == int(meta["issue"])
            and int(r["id"]) > int(meta["row"])]
    run = sorted((r for r in mine if r["state"] == "running"), key=lambda r: r["id"])
    if run:
        return run[0]
    queued = sorted((r for r in mine if r["state"] == "approved"), key=lambda r: r["id"])
    return queued[0] if queued else None


def _is_repair(facts, r):
    rep = repair_row(facts, _repo(r)) if r["state"] in ("running", "approved") else None
    return rep is not None and int(rep["id"]) == int(r["id"])


def _running_in(facts, repo):
    return sorted((r for r in facts["rows"] if r["state"] == "running" and _repo(r) == repo), key=lambda r: r["id"])


def _post_why(facts, repo):
    """그 줄이 머지 뒤 작업 중인가(판단 35) → 「배포」·「워커」 또는 None. 도는 행이 있으면 아니다.
    워커 판정은 명시 `--repo` 워커만(`merge_queue.worker_lanes` — 못 읽은 None 은 아니라고 본다)."""
    if _running_in(facts, repo):
        return None
    if facts.get("deploying") and merge_worker.deploy_spec(config.MERGE_REPOS.get(repo)):
        return "deploy"
    owned = facts.get("owned")
    if owned is not None and repo in owned:
        return "worker"
    return None


# ── 꼬리 글 ──────────────────────────────────────────────────────────────────

def _stage_text(b, sep=" · "):
    """도는 행의 단계 토막 — 「pytest 2/7」·「원격 게이트(단계 모름)」·「단계 자료 없음」."""
    if b.get("no_stage_data"):
        return "원격 게이트(단계 모름)" if b.get("remote_batch") else "단계 자료 없음"
    cur = (b.get("current") or {}).get("name") or "게이트"
    return f"{cur} {int(b.get('idx') or 0)}/{int(b.get('total') or 0)}"


def run_tail(b):
    """도는 행의 꼬리 — 「pytest 2/7 · 4분 33초째 / 보통 6분 29초」(+ 「 · 보통보다 n 늦음」). 줄 꼬리도 이 글을 쓴다."""
    sec = (b.get("normal") or {}).get("sec")
    norm = f"보통 {merge_band.dur(sec)}" if sec is not None else "보통 기록 없음"
    out = f"{_stage_text(b)} · {merge_band.dur(b.get('elapsed_sec'))}째 / {norm}"
    if b.get("late_sec"):
        out += f" · 보통보다 {merge_band.dur(b['late_sec'])} 늦음"
    return out


def run_time(b):
    if b.get("late_sec"):
        return "늦음"
    return f"{b['expect_end_hm']}쯤 머지" if b.get("expect_end_hm") else UNKNOWN


def _run_item(facts, r):
    b = (facts.get("bands") or {}).get(r["id"])
    if b is None:
        return _item(facts, r, "run", "진행 자료 없음", UNKNOWN)
    return _item(facts, r, "run", run_tail(b), run_time(b), band=b)


def _queue_item(facts, r, pos):
    repo = _repo(r)
    b = (facts.get("bands") or {}).get(r["id"]) or {}
    unknown = bool(b.get("start_unknown")) or not b.get("expect_start_hm")
    parts = []
    halted = bool((facts.get("halts") or {}).get(repo)) and not _is_repair(facts, r)
    post = None if halted else _post_why(facts, repo)
    if halted:
        if repair_row(facts, repo) is None:
            parts.append(f"정지 — 풀려야 {pos}째")
            unknown = True
        else:
            parts.append(f"정지 풀리면 {pos}째")
    elif post:
        parts += [f"{pos}째", "머지 뒤 작업이 끝나면"]
        unknown = True
    else:
        parts.append("다음 차례" if pos == 1 else f"{pos}째")
        if merge_queue.is_held(r):
            parts.append(f"보류 — {(r.get('detail') or '')[:HELD_CUT]}")
        elif pos == 1:
            text, can = merge_queue.wait_reason(r, facts["rows"], "", (facts.get("alive") or {}).get(repo, False),
                                                facts["now"])
            if can:
                parts.append(text.split(" · ", 1)[-1])
    parts.append("시작 시각 모름" if unknown else f"{b['expect_start_hm']} 시작")
    time = UNKNOWN if unknown or not b.get("expect_end_hm") else f"{b['expect_end_hm']}쯤 머지"
    return _item(facts, r, "queue", " · ".join(parts), time)


def _repair_tail(rep):
    key = (rep or {}).get("key")
    mins = (rep or {}).get("mins")
    if key == "repair_idle":
        return "수리 세션이 답을 기다린다" + (f"(쉰 지 {mins}분)" if mins is not None else "")
    if key == "repair_held":
        return "산 세션이 있어 수리 발사 보류"
    return ""


def _fail_why(facts, r):
    brief = (facts.get("briefs") or {}).get(r["id"]) or {}
    why = TIMEOUT_TEXT if brief.get("kind") == merge_progress.FAIL_KIND_TIMEOUT else (
        _first_line(r.get("detail")) or "사유 없음")
    return (f"{brief['stage']} 단계 · " if brief.get("stage") else "") + why


def _fail_item(facts, r):
    rep = (facts.get("repairs") or {}).get(int(r["id"]))
    tail = " · ".join(x for x in (_fail_why(facts, r), _repair_tail(rep)) if x)
    return _item(facts, r, "fail", tail, _when(r["updated"], facts["now"]))


def _wait_item(facts, r):
    return _item(facts, r, "wait", "승인해야 차례에 든다", _when(r["created"], facts["now"]))


# ── 손댈 것 · 도는 중 · 차례 ──────────────────────────────────────────────────

def live_items(facts):
    """→ `{"needs": [item], "live": [item]}`. 손댈 것 = 승인 대기 + 손이 아직 안 간 실패(`NEEDS_FAIL_KEYS`), 바뀐 때
    내림. 도는 중·차례 = 도는 행(id 오름) 다음 자동 차례(저장소는 레지스트리 차례, 그 안은 `tracker.merge_lane_key`)."""
    rows = facts["rows"]
    repairs = facts.get("repairs") or {}
    needs = [r for r in rows if r["state"] == "waiting"
             or (r["state"] == "failed" and (repairs.get(int(r["id"])) or {}).get("key") in NEEDS_FAIL_KEYS)]
    needs.sort(key=lambda r: (str(r.get("updated") or ""), r["id"]), reverse=True)
    pos = merge_queue.lane_positions(rows)
    running = sorted((r for r in rows if r["state"] == "running"), key=lambda r: r["id"])
    queued = sorted((r for r in rows if r["state"] == "approved"),
                    key=lambda r: (_lane_order(_repo(r)), _repo(r), tracker.merge_lane_key(r)))
    return {"needs": [_wait_item(facts, r) if r["state"] == "waiting" else _fail_item(facts, r) for r in needs],
            "live": [_run_item(facts, r) for r in running]
            + [_queue_item(facts, r, pos.get(int(r["id"]), 1)) for r in queued]}


def live_head(live):
    r = sum(1 for x in live if x["kind"] == "run")
    q = sum(1 for x in live if x["kind"] == "queue")
    return f"도는 중 {r} · 차례 {q} · 시각은 보통 시간으로 셈"


# ── 오늘 끝남 ────────────────────────────────────────────────────────────────

def resolver_map(rows):
    """{해소된 실패 rid: 해소한 머지 rid} — `superseded_fn` 이 참인 실패마다 같은 (저장소·브랜치·base) 에서 그 실패보다
    큰 id 가운데 가장 작은 머지, 없으면(「브랜치가 없다」 갈래, 이슈 #1760) 다른 저장소 같은 브랜치의 그런 머지."""
    sup = merge_queue.superseded_fn(rows)
    merged = [r for r in rows if r["state"] == "merged"]
    out = {}
    for f in rows:
        if not sup(f):
            continue
        fid = int(f["id"])
        same = [int(m["id"]) for m in merged if int(m["id"]) > fid
                and (_repo(m), m["branch"], m["base"]) == (_repo(f), f["branch"], f["base"])]
        if not same:
            same = [int(m["id"]) for m in merged if int(m["id"]) > fid and m["branch"] == f["branch"]
                    and _repo(m) != _repo(f)]
        if same:
            out[fid] = min(same)
    return out


def _merged_tail(facts, r, p, folded):
    parts = []
    p = p or {}
    if p.get("gate_skipped"):
        parts.append("게이트 건너뜀")
    else:
        a, b = _parse(p.get("picked_at")), _parse(p.get("finished_at"))
        if a and b:
            parts.append(f"게이트 {merge_band.dur((b - a).total_seconds())}")
    if folded:
        briefs = facts.get("briefs") or {}
        stages = ", ".join((briefs.get(i) or {}).get("stage") or "게이트" for i in folded)
        parts.append(f"실패 {len(folded)}번 뒤({stages})")
    mark = (facts.get("marks") or {}).get(_repo(r)) or {}
    if (mark.get("state") or {}).get(int(r["id"])) == "pre":
        parts.append("배포 전")                         # 「배포됨」은 쓰지 않는다(판단 17)
    return " · ".join(parts)


def _done_fail_tail(rep, resolver):
    key = (rep or {}).get("key")
    if resolver is not None:
        return f"해소됨 — 큐 {resolver} 머지"
    if key == "repairing":
        mins = rep.get("mins")
        return "수리 중 — " + (f"세션 {mins}분째" if mins is not None else "세션이 도는 중")
    if key == "reregistered":
        return f"다시 등록 — 큐 {rep['later']}"
    return "실패"


def _done_head(facts, resolved):
    today = facts["now"].strftime("%Y-%m-%d")
    mine = [r for r in facts["rows"] if str(r.get("updated") or "")[:10] == today]
    merged = sum(1 for r in mine if r["state"] == "merged")
    fails = [r for r in mine if r["state"] == "failed"]
    canceled = sum(1 for r in mine if r["state"] == "canceled")
    out = f"머지 {merged}"
    if fails:
        out += f" · 실패 {len(fails)}"
        if all(int(r["id"]) in resolved for r in fails):
            out += "(모두 다시 올려 머지)"
    if canceled:
        out += f" · 취소 {canceled}"
    return out


def done_items(facts, progress, *, show_all=False):
    """오늘 끝남 → `{"items": [item], "more": int, "head": str}`(판단 17). `progress` 는 `{rid: merge_progress 행}`.

    기본: 오늘 머지 + 해소 안 된 실패 가운데 수리 중·재등록됨(날짜 무관), 바뀐 때 내림, `CLOSED_SHOWN` 건에서 자르고 남은
    수가 `more`. 해소된 실패는 해소한 머지가 오늘 행이면 그 행 `folded` 에, 아니면 안 보인다. `show_all`: 머지·취소·
    해소된 실패·수리 중/재등록됨 실패 모두 제 행, 자르지 않고 묶지 않는다."""
    now = facts["now"]
    today = now.strftime("%Y-%m-%d")
    rows = facts["rows"]
    repairs = facts.get("repairs") or {}
    resolved = resolver_map(rows)
    progress = progress or {}

    def rkey(r):
        return (repairs.get(int(r["id"])) or {}).get("key")
    if show_all:
        pick = [r for r in rows if r["state"] in ("merged", "canceled")
                or (r["state"] == "failed" and (int(r["id"]) in resolved or rkey(r) in DONE_FAIL_KEYS))]
        folded = {}
    else:
        pick = [r for r in rows if (r["state"] == "merged" and str(r.get("updated") or "")[:10] == today)
                or (r["state"] == "failed" and int(r["id"]) not in resolved and rkey(r) in DONE_FAIL_KEYS)]
        shown = {int(r["id"]) for r in pick if r["state"] == "merged"}
        folded = {}
        for fid, mid in sorted(resolved.items()):
            if mid in shown:
                folded.setdefault(mid, []).append(fid)
    pick.sort(key=lambda r: (str(r.get("updated") or ""), r["id"]), reverse=True)
    more = 0
    if not show_all and len(pick) > merge_queue.CLOSED_SHOWN:
        more = len(pick) - merge_queue.CLOSED_SHOWN
        pick = pick[:merge_queue.CLOSED_SHOWN]
    items = []
    for r in pick:
        rid = int(r["id"])
        when = _when(r["updated"], now)
        if r["state"] == "merged":
            fl = folded.get(rid, [])
            items.append(_item(facts, r, "ok", _merged_tail(facts, r, progress.get(rid), fl), when, folded=fl))
        elif r["state"] == "canceled":
            items.append(_item(facts, r, "off", _first_line(r.get("detail")) or "취소", when))
        else:
            items.append(_item(facts, r, "fail", _done_fail_tail(repairs.get(rid), resolved.get(rid)), when))
    return {"items": items, "more": more, "head": _done_head(facts, resolved)}


# ── 줄 행 ────────────────────────────────────────────────────────────────────

def _halt_cause(brief):
    """정지 원인 짧은 글 → (꼬리 토막 — 조사까지, 칸 글). 시한 초과는 단계 이름을 안 쓴다(판단 37)."""
    brief = brief or {}
    if brief.get("kind") == merge_progress.FAIL_KIND_TIMEOUT:
        return f"{TIMEOUT_TEXT}로", "시한 초과"
    if brief.get("stage"):
        return f"{brief['stage']} 실패로", f"{brief['stage']} 실패"
    return "게이트 빨강으로", "게이트 빨강"


def _normal_text(normal):
    sec = (normal or {}).get("sec")
    if sec is None:
        return "보통 기록 없음"
    return f"보통 {merge_band.dur(sec)}" + ("(로그 추정)" if (normal or {}).get("seed") else "")


def _elapsed_text(b):
    return f"{merge_band.dur((b or {}).get('elapsed_sec'))}째"


def _halt_lane(facts, key, rep):
    meta = (facts.get("halt_meta") or {}).get(key)
    if not meta:
        reason = str((facts.get("halts") or {}).get(key) or "")
        return f"누가 세웠는지 모름 — {reason[:DETAIL_CUT]}", "정지 — 누가 세웠는지 모름"
    tail_cause, cell_cause = _halt_cause((facts.get("briefs") or {}).get(meta["row"]))
    if rep is None:
        fix = "수리 없음 — 눌러서 정지 해제"
    elif rep["state"] == "running":
        b = (facts.get("bands") or {}).get(rep["id"]) or {}
        when = (f"초록이면 {b['expect_end_hm']}쯤 풀림" if b.get("expect_end_hm") and not b.get("late_sec")
                else "초록이면 풀림")
        fix = f"수리(큐 {int(rep['id'])}) {_stage_text(b)} {_elapsed_text(b)} · {when}"
    else:
        fix = f"수리(큐 {int(rep['id'])}) 차례 · 초록이면 풀림"
    issue = int(meta["issue"])
    return f"#{issue} {tail_cause} 정지 · {fix}", f"정지 — #{issue} {cell_cause}"


def _queue_lane(facts, key, queued):
    """차례 기다림 줄의 꼬리와 「지금 처리」 큐 번호(옛 요약 카드 `_sum_idle` 의 판정을 줄마다로). 「다음」은 워커가
    집는 순서(`tracker.merge_lane_key`)의 첫 행이고 **보류 행도 든다**(이슈 #2366). 맨 앞이 보류면 같은 줄의 보류 아닌
    행을 「그 뒤」로 잇고 「지금 처리」도 그 행 몫이다. 모두 보류면 단추가 없다(깨워도 같은 보류다)."""
    rows, now = facts["rows"], facts["now"]
    alive = (facts.get("alive") or {}).get(key, False)
    first = queued[0]
    head = f"다음은 큐 {int(first['id'])}"
    if not merge_queue.is_held(first):
        text, can = merge_queue.wait_reason(first, rows, "", alive, now)
        return f"{head} · {text.split(' · ', 1)[-1]}", (int(first["id"]) if can else None), can
    plain = next((r for r in queued if not merge_queue.is_held(r)), None)
    if plain is None:
        return f"{head}(보류 중) · 자동 차례가 모두 보류 중이라 사유를 정리해야 민다", None, None
    text, can = merge_queue.wait_reason(plain, rows, "", alive, now)
    return (f"{head}(보류 중 — 워커가 다시 집는다) · 그 뒤 큐 {int(plain['id'])} · {text.split(' · ', 1)[-1]}",
            (int(plain["id"]) if can else None), can)


def _out_part(facts, key):
    """내보내기 토막 → (꼬리 토막 | None, 칸 글). push 대기(조각은 캐시 값) · 배포(10분 넘은 배포 전만 꼬리에, 판단 36)."""
    tail, cell = [], []
    if merge_queue.push_spec(key):
        n, err = (facts.get("pending") or {}).get(key) or (None, "")
        push = f"push 대기 {n}" if n is not None else ("push 대기 확인 못 함" if err else "push 대기 세는 중")
        tail.append(push)
        cell.append(push)
    if merge_worker.deploy_spec(config.MERGE_REPOS.get(key)):
        info = (facts.get("marks") or {}).get(key) or {}
        if info.get("mark") is None:
            cell.append("배포 못 잼" if info.get("err") else "배포 기록 없음")
        elif info.get("pre"):
            cell.append(f"배포 전 {int(info['pre'])}건")
        else:
            cell.append("배포 최신")
        pre_ids = {i for i, v in (info.get("state") or {}).items() if v == "pre"}
        late = 0
        for r in facts["rows"]:
            if int(r["id"]) in pre_ids:
                t = _parse(r.get("updated"))
                if t is not None and (facts["now"] - t).total_seconds() > DEPLOY_LATE_MIN * 60:
                    late += 1
        if late:
            tail.append(f"배포 전 {late}건")
    return (" · ".join(tail) or None), (" · ".join(cell) or "—")


def lane_rows(facts):
    """줄 행 자료 — 저장소마다 하나, 레지스트리 차례. 상태 우선은 판단 34(정지 > 도는 중 > 머지 뒤 작업 > 차례 기다림 >
    쉼), 꼬리는 판단 33 차례로 [상태 토막] + [내보내기 토막]. 배치 게이트 칸은 판 3 이 채운다(판 1 내내 「—」).
    `kick` 은 옛 요약 카드의 「지금 처리」가 가리키던 큐 번호(차례 기다림 줄에서 워커가 없을 때만), 없으면 None."""
    out = []
    for key in config.MERGE_REPOS:
        queued = sorted((r for r in facts["rows"] if r["state"] == "approved" and _repo(r) == key),
                        key=tracker.merge_lane_key)
        running = _running_in(facts, key)
        run = running[0] if running else None
        b = (facts.get("bands") or {}).get(run["id"]) if run else None
        normal = (facts.get("normals") or {}).get(key)
        kick = None
        gate = _normal_text(normal)
        if run is not None:
            rep = repair_row(facts, key)
            pre = "수리 " if rep is not None and int(rep["id"]) == int(run["id"]) else ""
            gate = f"{pre}#{int(run['issue_id'])} {_elapsed_text(b)}"
        if (facts.get("halts") or {}).get(key):
            kind = "halt"
            state, now_txt = _halt_lane(facts, key, repair_row(facts, key))
            now_cell = ("halt", now_txt)
        elif run is not None:
            kind = "run"
            issue = int(run["issue_id"])
            if b is None:
                state = f"#{issue}(큐 {int(run['id'])}) 진행 자료 없음"
                stage = "게이트"
            else:
                state = f"#{issue}(큐 {int(run['id'])}) {run_tail(b)}"
                if b.get("expect_end_hm") and not b.get("late_sec"):
                    state += f" · {b['expect_end_hm']}쯤 머지"
                stage = (b.get("current") or {}).get("name") or (
                    "원격 게이트" if b.get("remote_batch") else "게이트")
            now_cell = ("run", f"#{issue} {stage}")
        elif _post_why(facts, key):
            kind = "post"
            why = "배포가 도는 중" if _post_why(facts, key) == "deploy" else "워커가 줄을 쥐고 있다"
            state = f"머지 뒤 작업 — {why} · 끝나야 다음 차례 — {UNKNOWN}"
            now_cell = ("post", "머지 뒤 작업")
        elif queued:
            kind = "queue"
            state, kick, can = _queue_lane(facts, key, queued)
            now_cell = ("queue", "보류 중" if can is None else ("워커 기다림" if can else "곧 집는다"))
        else:
            kind = "ok"
            state = f"게이트 {_normal_text(normal)}"
            now_cell = ("ok", "쉼")
        out_tail, out_cell = _out_part(facts, key)
        out.append({"key": key, "label": merge_queue._repo_label(key), "kind": kind, "word": LANE_WORD[kind],
                    "q": len(queued), "tail": [state] + ([out_tail] if out_tail else []),
                    "cells": {"now": now_cell, "gate": gate, "batch": "—", "out": out_cell}, "kick": kick})
    return out
