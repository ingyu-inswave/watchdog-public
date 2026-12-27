"""머지 큐 행·줄 자료(이슈 #2413 판 1) — 순수 함수, HTML 없음, DB 를 열지 않는다.

값은 부르는 쪽(`merge_queue.queue_facts`)이 한 번 모아 `facts` 사전으로 넘긴다. 여기는 그 값으로 화면 행(손댈 것 ·
도는 중 · 차례 · 오늘 끝남)과 줄 행(저장소마다 하나)의 낱말·꼬리·오른쪽 시각을 고른다. 그리기는 `merge_rows_view`.
화면 결정은 `specs/2026-12-05-merge-queue-mockups/decisions.md` 가 정본이고(판단 번호), 꼬리 글의 말은 시안
`work/core.js`(`queueRow`·`runRow`·`failRow`·`mergedTail`·`laneBusy`)다.

`facts` 꼴(만드는 곳은 `merge_queue.queue_facts`) — 열쇠마다 값: now 시각 · rows 요청 dict 목록(merge_reqs, id 내림) ·
halts 저장소→사유 · halt_meta 저장소→dict 또는 None · repairs 요청 id→수리 상태 또는 None · bands 요청 id→띠 · normals
저장소→보통 · briefs 요청 id→(stage, kind) 사전 · titles 이슈 id→제목 · alive 저장소→True·False·None · owned 저장소
모음 또는 None · deploying bool · pending 저장소→(수 또는 None, 오류 글) · marks 저장소→deploy_marks 값 · auto bool · uncertain 요청 id→확인 불가 시각(판 2) ·
lanex 줄 곁 값(판 3 — lane 저장소→merge.lane 답, push_next 저장소→다음 push ISO, hooks 저장소→머지 뒤 훅 목록, hosts
저장소→장비 이름, batch_wait 저장소→배치 게이트의 PC 자리 기다림. 화면 길이 재고 조각은 남긴 값을 다시 쓴다 — `merge_queue._lane_extras_for`) · halts_today 오늘 정지
요약(`merge_halts.today_halts`, 셈 실패면 None) · today 저장소→오늘 머지·정지 수·분(이슈 #20179 판 3, 셈 실패면 빈 값).
(사전 글자 꼴로 적지 않는다 — `tests/test_css_hygiene.py` 가 docstring 의 중괄호를 CSS 규칙으로 읽는다.)

꼬리(`tail`)에는 앞머리 「큐 N · 저장소 · 」가 없다 — 그리는 쪽이 붙인다(판단 5, 한 곳).
"""
import bisect
import datetime as _dt
import math
import time

import codestage
import config
import flow_view
import merge_band
import merge_progress
import merge_queue
import merge_worker
import linewords
import pcmark
import pcwait
import tracker
import ui

UNSURE = "모름"                # 집이 안 닿는 저장소에서 돌던 머지의 상태 낱말
WORD = {"wait": "승인 대기", "fail": "실패", "run": "도는 중", "queue": "자동 차례", "ok": "머지됨", "off": "취소",
        "unc": "확인 불가", "fix": "수리 중", "fixw": "머지 기다림",
        "fixh": "수리 보류", "stop": "멈춤"}
# 지금 선 줄의 도는 행 꼬리와 「도는 중 · 차례」 머리 끝(이슈 #20179 판단 84)
STOP_TAIL = "멈춤 — 저장소 정지"
STOP_HEAD = "저장소 정지로 멈춤"
LANE_WORD = {"halt": "정지", "unc": "확인 불가", "call": "시작하는 중", "run": "도는 중", "post": "머지 뒤 작업", "queue": "차례 기다림",
             "ok": "쉼"}
UNC_TAIL = "워커가 머지 도중 멈춰 결과를 못 쟀다 · 풀기 전엔 이 저장소가 안 민다"
# 해소 안 된 실패가 설 절은 머지 큐의 판정 하나가 가른다 — 사람 손이 필요하면(`merge_queue.needs_hand`) 손댈 것(판단 38), 저절로
# 이어지면(`merge_queue.self_heals`) 도는 중 · 차례(이슈 #20030 — 판단 38 은 수리 중을 오늘 끝남에 두었는데, 끝난 일 목록이라
# 사람이 못 찾고 CPU 와 프로세스를 보고 있었다). 이 표는 도는 중 · 차례에 선 실패의 kind 이고, 적힌 차례로 선다.
LIVE_FAIL_KIND = {"repairing": "fix", "repair_wait": "fixw", "repair_held": "fixh"}
# 오늘 끝남에 서는 해소 안 된 실패 — 뒤 요청이 이어받았다(날짜 무관). 이미 들어간 실패(`landed`)는 오늘 것만 선다.
DONE_FAIL_KEYS = ("reregistered",)
# 「배포 전」이 줄 꼬리에 서는 문턱(판단 36) — 근거 없는 경험값이다(12-04 실측 머지→배포 6분). 그 전에는 행 꼬리만.
DEPLOY_LATE_MIN = 10
TIMEOUT_TEXT = "시한 초과(부하 의심)"
HELD_CUT = 40
# 단계 빠르기(판단 14, 판 3) — 보통보다 이 % 를 넘고 이 초 이상 더 걸릴 때만 「n% 느림」을 말한다(구현자 결정: 몇 초짜리
# 단계가 「150% 느림」으로 소음이 되지 않게).
STAGE_PACE_PCT = 5
STAGE_PACE_MIN_SEC = 10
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


def _item(facts, r, kind, tail, time, *, band=None, folded=(), sig=None, tail_fold=""):
    """`tail_fold` 는 꼬리 안에서 폰 목록 행이 접는 토막(도는 행의 `run_norm`) — 없으면 빈 글."""
    folded = list(folded)
    repo = _repo(r)
    return {"id": int(r["id"]), "kind": kind, "word": WORD[kind], "issue": int(r["issue_id"]),
            "title": _title(facts, r, " (수리)" if _is_repair(facts, r) else ""),
            "repo": repo, "repo_label": merge_queue._repo_label(repo), "tail": tail, "time": time,
            "band": band, "two": kind not in ("ok", "off") or bool(folded), "folded": folded, "row": r,
            "sig": row_sig(facts, r) if sig is None else sig, "tail_fold": tail_fold,
            "pc": r.get("pc") or ""}


def _rep_sig(rep):
    """수리 상태의 서명 토막 — 몸통 글(`merge_queue._repair_note`)이 갈리는 상태와 막힌 까닭."""
    return (rep or {}).get("key", "") + (f"!{rep['stuck']}" if (rep or {}).get("stuck") else "")


def row_sig(facts, r, pos=None):
    """행 상태 서명 — 화면이 그린 몸통(단추·알림)이 기대는 값만 잇는다(이슈 #2413 판 2). 4초 조각은 서명이 같을 때만
    옛 몸통을 옮겨 심는다(판 1 리뷰 Minor ③). `pos` 는 `merge_queue.lane_positions` 값 — None 이면 차례 토막이 없다."""
    rid = int(r["id"])
    repo = _repo(r)
    halts = facts.get("halts") or {}
    state = r["state"]
    parts = [state, _rep_sig((facts.get("repairs") or {}).get(rid))]
    if halts.get(repo):
        parts.append("h")
    if state == "approved" and merge_queue.real_hold(r):
        parts.append("held")
    spot = merge_queue.line_spot(r, facts.get("line"))
    if spot:
        parts.append(spot[0])         # 번호와 까닭은 안 잇는다 — 앞 차례 수처럼 30초 화면이 새 몸통으로 고친다
    if pos is not None and pos.get(rid, 1) > 1:
        parts.append("b")
    if state == "approved" and merge_queue.wait_reason(
            r, facts["rows"], halts.get(repo, ""), merge_queue._alive_for(facts.get("alive") or {}, repo),
            facts["now"], halts, facts.get("line"))[1]:
        parts.append("k")
    if rid in (facts.get("uncertain") or {}):
        parts.append("u")
    return "|".join(parts)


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


def halt_fixing(facts, repo):
    """고친 요청이 아직 큐에 없는 정지에서 그 정지를 풀 수리의 상태(`merge_queue.halt_repair`). 정지가 아니거나 누가 세웠는지
    모르거나 고친 요청이 있으면(`repair_row`) None. 확인 불가가 줄을 막고 있으면 세션이 고쳐도 안 도니 `stuck` 이 `unc` 다."""
    meta = (facts.get("halt_meta") or {}).get(repo)
    if not (facts.get("halts") or {}).get(repo) or not meta or repair_row(facts, repo) is not None:
        return None
    x = merge_queue.halt_repair(facts["rows"], facts.get("repairs") or {}, repo, meta)
    return dict(x, stuck="unc") if merge_queue.self_heals(x) and _unc_in(facts, repo) else x


def _is_repair(facts, r):
    rep = repair_row(facts, _repo(r)) if r["state"] in ("running", "approved") else None
    return rep is not None and int(rep["id"]) == int(r["id"])


def _is_unc(facts, r):
    """확인 불가 행 — 워커가 머지 도중 멈춰 결과를 못 잰 `running` 행(판 2, 판단 38). 모음에 있어도 running 이 아니면
    아니다(이미 풀렸다 — 조각은 화면이 남긴 모음을 다시 쓰므로 30초 늦을 수 있다)."""
    return r["state"] == "running" and int(r["id"]) in (facts.get("uncertain") or {})


def _running_in(facts, repo):
    """그 줄의 도는 행(id 오름) — 확인 불가 행은 뺀다(도는 게 아니라 멈췄다)."""
    return sorted((r for r in facts["rows"] if r["state"] == "running" and _repo(r) == repo
                   and not _is_unc(facts, r)), key=lambda r: r["id"])


def _unc_in(facts, repo):
    return sorted((r for r in facts["rows"] if _repo(r) == repo and _is_unc(facts, r)), key=lambda r: r["id"])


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


def stage_pace(b):
    """도는 단계가 그 단계 보통보다 느린가 → (단계 이름, n%) 또는 None(판 3). 원격(단계 모름)·보통 없음·
    `STAGE_PACE_PCT` 이하·`STAGE_PACE_MIN_SEC` 미만 차이는 말하지 않는다. n 은 반올림(12.5 → 13)."""
    if not b or b.get("no_stage_data"):
        return None
    cur = b.get("current") or {}
    el, norm = cur.get("elapsed_sec"), cur.get("normal_sec")
    if not isinstance(el, (int, float)) or not isinstance(norm, (int, float)) or norm <= 0:
        return None
    if el > norm * (1 + STAGE_PACE_PCT / 100) and el - norm >= STAGE_PACE_MIN_SEC:
        return cur.get("name") or "게이트", int(math.floor((el / norm - 1) * 100 + 0.5))
    return None


def pace_text(b):
    """「pytest 보통보다 13% 느림」 또는 빈 글."""
    sp = stage_pace(b)
    return f"{sp[0]} 보통보다 {sp[1]}% 느림" if sp else ""


def run_norm(b):
    """도는 행 꼬리의 보통 토막 「 / 보통 6분 29초」 — 폰 목록 행은 이 토막을 접는다(`merge_rows_view.item_html` 이
    `.mq-pn` 으로 감싸고 `web/mq.css` 의 폰 질의가 숨긴다). 판·시트·데스크톱은 그대로 보인다."""
    sec = (b.get("normal") or {}).get("sec")
    return f" / 보통 {merge_band.dur(sec)}" if sec is not None else " / 보통 기록 없음"


def run_tail(b):
    """도는 행의 꼬리 — 「pytest 2/7 · 4분 33초째 / 보통 6분 29초」. 단계 빠르기는 단계 토막 뒤 괄호(「pytest 2/7(13% 느림)」),
    그것이 없을 때만 끝에 「 · 보통보다 n 늦음」(시안 `runInfo` — 둘 중 하나). 줄 꼬리도 이 글을 쓴다. 괄호에 붙이는 까닭:
    끝에 「· n% 느림」만 두면 게이트 전체가 느린 것으로 읽히고(폰은 보통 토막까지 접혀 더), 「<단계> 보통보다 n% 느림」은 긴
    단계 이름이 두 번 서서 두 줄 꼬리가 잘렸다(판 3 점검기 실측·리뷰). 폰 목록 행은 보통 토막(`run_norm`)을 접는다(판단 4 두 줄).
    판·시트는 이름 그대로(`pace_text`)다."""
    sp = stage_pace(b)
    stage = _stage_text(b) + (f"({sp[1]}% 느림)" if sp else "")
    out = f"{stage} · {merge_band.dur(b.get('elapsed_sec'))}째{run_norm(b)}"
    if not sp and b.get("late_sec"):
        out += f" · 보통보다 {merge_band.dur(b['late_sec'])} 늦음"
    return out


def run_time(b):
    if b.get("late_sec"):
        return "늦음"
    return f"{b['expect_end_hm']}쯤 머지" if b.get("expect_end_hm") else UNKNOWN


def _run_item(facts, r, pos=None):
    b = (facts.get("bands") or {}).get(r["id"])
    sig = row_sig(facts, r, pos)
    if lost := pcmark.lost_home(_repo(r)):          # 집이 안 닿는다(이슈 #20676) — 아직 도는지, 끝났는지 모른다
        return {**_item(facts, r, "run", f"모름 — {lost}", UNKNOWN, sig=sig + "|lost"), "lost": True, "word": UNSURE}
    if b is None:
        return _item(facts, r, "run", "진행 자료 없음", UNKNOWN, sig=sig)
    return _item(facts, r, "run", run_tail(b), run_time(b), band=b, sig=sig, tail_fold=run_norm(b))


def _queue_item(facts, r, pos, sigpos=None):
    repo = _repo(r)
    halted = _halt_held(facts, r)
    # 시험 줄에 있는 요청은 맨 위 블록과 같은 말만 한다 — 시작·머지 시각은 줄이 정하지 않은 것이라 적지 않는다(이슈 #2669 판단 11)
    held = any(x["cls"] == "merge" and x["repo"] == repo for x in (facts.get("line") or {}).get("running") or ())
    post = None if halted or held else _post_why(facts, repo)       # 불린 머지를 모는 워커는 머지 뒤 작업이 아니다
    spot = None if halted else merge_queue.line_spot(r, facts.get("line"))
    if spot and not (post and spot[0] == "wait"):       # 머지 뒤 작업 동안 기다림의 까닭은 그 작업이다 — 표의 「지금」 칸과 같다
        return _item(facts, r, "queue", spot[1], spot[2], sig=row_sig(facts, r, sigpos))
    b = (facts.get("bands") or {}).get(r["id"]) or {}
    unknown = bool(b.get("start_unknown")) or not b.get("expect_start_hm") or repo in facts.get("unsure", ())   # 집에 못 물었다
    parts = []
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
        if merge_queue.real_hold(r):
            parts.append(f"보류 — {(r.get('detail') or '')[:HELD_CUT]}")
        elif pos == 1:
            text, can = merge_queue.wait_reason(r, facts["rows"], "", (facts.get("alive") or {}).get(repo, False),
                                                facts["now"])
            if can:
                parts.append(text.split(" · ", 1)[-1])
    parts.append("시작 시각 모름" if unknown else f"{b['expect_start_hm']} 시작")
    time = UNKNOWN if unknown or not b.get("expect_end_hm") else f"{b['expect_end_hm']}쯤 머지"
    return _item(facts, r, "queue", " · ".join(parts), time, sig=row_sig(facts, r, sigpos))


def _fail_why(facts, r):
    brief = (facts.get("briefs") or {}).get(r["id"]) or {}
    why = TIMEOUT_TEXT if brief.get("kind") == merge_progress.FAIL_KIND_TIMEOUT else (
        _first_line(r.get("detail")) or "사유 없음")
    if why.startswith("충돌:"):              # 뒤는 git 출력이라 꼬리 두 줄을 다 먹는다 — 전문은 판·시트에 있다
        why = why.split(" — ", 1)[0]
    return (f"{brief['stage']} 단계 · " if brief.get("stage") else "") + why


def _fail_item(facts, r, pos=None):
    """해소 안 된 실패 행 — 꼬리는 수리 상태가 먼저, 사유가 뒤다(이슈 #20030 — 사유가 앞이면 두 줄에서 상태가 잘린다)."""
    rep = (facts.get("repairs") or {}).get(int(r["id"]))
    tail = " · ".join(x for x in (merge_queue.repair_text(rep), _fail_why(facts, r)) if x)
    kind = LIVE_FAIL_KIND[rep["key"]] if merge_queue.self_heals(rep) else "fail"
    return _item(facts, r, kind, tail, _when(r["updated"], facts["now"]), sig=row_sig(facts, r, pos))


def _unc_item(facts, r, pos=None):
    return _item(facts, r, "unc", UNC_TAIL, _when(facts["uncertain"][int(r["id"])], facts["now"]),
                 sig=row_sig(facts, r, pos))


def _wait_item(facts, r, pos=None):
    return _item(facts, r, "wait", "승인해야 차례에 든다", _when(r["created"], facts["now"]),
                 sig=row_sig(facts, r, pos))


# ── 손댈 것 · 도는 중 · 차례 ──────────────────────────────────────────────────

def needs_rows(rows, repairs, uncertain):
    """손댈 것에 서는 요청 행 = 승인 대기 + 사람 손이 필요한 실패(`merge_queue.needs_hand`) + 확인 불가(판 2 — 그 시각으로 줄 선다),
    바뀐 때 내림. 화면(`live_items`)과 메뉴 숫자(`menucount.merge_count`, 이슈 #20115)가 같은 조건을 쓴다."""
    repairs, unc = repairs or {}, uncertain or {}

    def is_unc(r):
        return _is_unc({"uncertain": unc}, r)
    out = [r for r in rows if r["state"] == "waiting" or is_unc(r)
           or (r["state"] == "failed" and merge_queue.needs_hand(repairs.get(int(r["id"]))))]
    out.sort(key=lambda r: (str(unc[int(r["id"])] if is_unc(r) else (r.get("updated") or "")), r["id"]), reverse=True)
    return out


_LOST = {}          # 저장소 키 → (잰 때, `repos_pcs.lost_plan` 의 답). 조각이 4초마다 묻는다
_LOST_KEEP = 10


def _lane_keys(facts):
    only = facts.get("only")          # 보는 저장소의 줄 하나(이슈 #20179 판 4 — `merge_queue.queue_facts`), None 이면 등록 표 전부
    return [k for k in config.MERGE_REPOS if only is None or k == only]


def lost_plan(key):
    """집이 안 닿는 저장소의 앞일, 닿으면 None. 다른 PC 를 집으로 둔 저장소가 아니면 아무것도 안 읽는다."""
    if not pcmark.lost_home(key):
        return None
    at, got = _LOST.get(key, (0, None))
    if not 0 <= time.monotonic() - at < _LOST_KEEP or not at:
        import repos_pcs
        import tracker
        try:
            conn = tracker.connect_ro()
            try:
                got = repos_pcs.lost_plan(conn, key)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 줄은 「모름」으로 선다
            print(f"[merge] {key} 의 집이 어떻게 될지 못 읽었다: {type(e).__name__}: {e}", flush=True)
            got = None
        _LOST[key] = (time.monotonic(), got)
    return got


def halt_items(facts):
    """정지한 저장소마다 행 하나(이슈 #20115 결정 4) — 「손댈 것」 맨 위. 첫 줄은 이슈 화면 정지 행과 같은 글, 꼬리는 줄 행의
    정지 글(`_halt_lane`)이다. `lane` 은 누르면 열 줄의 저장소 키 — 요청 행이 아니라 큐 번호·몸통·서명이 없다."""
    return [{"lane": key, "kind": "halt", "word": LANE_WORD["halt"],
             "title": flow_view.halt_title(merge_queue._repo_label(key), why, facts["now"]),
             "tail": _halt_lane(facts, key, repair_row(facts, key))[0]}
            for key, why in (facts.get("halts") or {}).items()] + [
        {"lane": key, "kind": "halt", "word": "멈춤", "title": f"{merge_queue._repo_label(key)} 머지가 섰다", "tail": p["cell"], "ic": "wait"}
        for key in _lane_keys(facts) if key not in (facts.get("halts") or {}) and (p := lost_plan(key)) and p["ask"]]


def live_items(facts):
    """→ `{"needs": [item], "live": [item]}`. 손댈 것은 `needs_rows`(정지 행 `halt_items` 는 따로다). 도는 중·차례 = 도는 행(id 오름) 다음 저절로 이어지는 실패
    (`merge_queue.self_heals` — `LIVE_FAIL_KIND` 차례, 그 안은 id 오름) 다음 자동 차례(저장소는 레지스트리 차례, 그 안은 `tracker.merge_lane_key`)."""
    rows = facts["rows"]
    repairs = facts.get("repairs") or {}
    needs = needs_rows(rows, repairs, facts.get("uncertain"))
    pos = merge_queue.lane_positions(rows)
    running = sorted((r for r in rows if r["state"] == "running" and not _is_unc(facts, r)), key=lambda r: r["id"])
    order = list(LIVE_FAIL_KIND)
    fixing = sorted((r for r in rows if r["state"] == "failed" and merge_queue.self_heals(repairs.get(int(r["id"])))),
                    key=lambda r: (order.index(repairs[int(r["id"])]["key"]), r["id"]))

    def need(r):
        if r["state"] == "waiting":
            return _wait_item(facts, r, pos)
        return _unc_item(facts, r, pos) if _is_unc(facts, r) else _fail_item(facts, r, pos)

    def run(r):
        return _stop_item(facts, r, pos) if _halt_held(facts, r) else _run_item(facts, r, pos)
    queued = sorted((r for r in rows if r["state"] == "approved"),
                    key=lambda r: (_lane_order(_repo(r)), _repo(r), tracker.merge_lane_key(r)))
    live = ([run(r) for r in running] + [_fail_item(facts, r, pos) for r in fixing]
            + [_queue_item(facts, r, pos.get(int(r["id"]), 1), pos) for r in queued])
    for it in live:
        # 머리 끝 「저장소 정지로 멈춤」(판단 84)이 세는 행 — 멈춘 도는 행(`stop`)과 정지 줄의 차례 행. 수리 중 실패 행은 돌고 있어 안 센다
        it["halted"] = it["kind"] == "stop" or (it["kind"] == "queue" and _halt_held(facts, it["row"]))
    return {"needs": [need(r) for r in needs], "live": live}


def _halt_held(facts, r):
    """지금 선 줄(정지)에 묶인 도는·차례 행인가 — 그 줄의 수리 행은 정지 중에도 돌므로 아니다(이슈 #20179 판단 84). 도는 행의 `stop` 판정과
    차례 행 꼬리(`_queue_item` 「정지 — 풀려야 n째」)가 이 한 식을 쓴다."""
    return bool((facts.get("halts") or {}).get(_repo(r))) and not _is_repair(facts, r)


def _stop_item(facts, r, pos=None):
    """지금 선 줄의 도는 행(판단 84) — 「도는 중」 대신 「멈춤 — 저장소 정지」와 빨간 아이콘. 시각 칸은 등록 시각이다(도는 시각을 셀 수 없다)."""
    return _item(facts, r, "stop", STOP_TAIL, _when(r["created"], facts["now"]), sig=row_sig(facts, r, pos))


def live_head(live):
    n = {k: sum(1 for x in live if x["kind"] == k) for k in ("run", "queue")}
    fix = sum(1 for x in live if x["kind"] in LIVE_FAIL_KIND.values())   # 수리 중과 기다리는 수리를 한 수로 — 폰에서 절 제목이 접히지 않게
    # 지금 선 줄에 묶인 행이 있으면 머리 끝 「저장소 정지로 멈춤」(판단 84) — 아래 행이 「도는 중」·「n째」로만 읽히지 않게
    return " · ".join([f"도는 중 {n['run']}"] + ([f"수리 {fix}"] if fix else [])
                      + [f"차례 {n['queue']}", "보통 시간으로 셈" if fix else "시각은 보통 시간으로 셈"]
                      + ([STOP_HEAD] if any(x.get("halted") for x in live) else []))


# ── 오늘 끝남 ────────────────────────────────────────────────────────────────

def resolver_map(rows):
    """{해소된 실패 rid: 해소한 머지 rid} — `superseded_fn` 이 참인 실패마다 같은 (저장소·브랜치·base) 에서 그 실패보다
    큰 id 가운데 가장 작은 머지, 없으면(「브랜치가 없다」 갈래, 이슈 #1760) 다른 저장소 같은 브랜치의 그런 머지.
    머지 행을 (저장소·브랜치·base) 와 브랜치→저장소로 먼저 묶어 id 를 정렬해 두고 이분 탐색으로 찾는다(이슈 #20060 — 실패마다 머지 행 전부를 훑던 제곱 셈)."""
    # 해소한 머지 행이 있는 두 갈래만 본다 — 다른 요청에 얹혀 든 실패(이슈 #20405)는 해소한 행이 없어 「이미 들어감」 갈래다
    sup = merge_queue.superseded_fn(rows, in_base=lambda r: None)
    by_key, by_branch = {}, {}
    for m in rows:
        if m["state"] != "merged":
            continue
        mid = int(m["id"])
        by_key.setdefault((_repo(m), m["branch"], m["base"]), []).append(mid)
        by_branch.setdefault(m["branch"], {}).setdefault(_repo(m), []).append(mid)
    for ids in by_key.values():
        ids.sort()
    for per in by_branch.values():
        for ids in per.values():
            ids.sort()

    def after(ids, fid):
        i = bisect.bisect_right(ids, fid)
        return ids[i] if i < len(ids) else None
    out = {}
    for f in rows:
        if not sup(f):
            continue
        fid = int(f["id"])
        hit = after(by_key.get((_repo(f), f["branch"], f["base"]), ()), fid)
        if hit is None:
            hits = [h for repo, ids in by_branch.get(f["branch"], {}).items() if repo != _repo(f)
                    for h in (after(ids, fid),) if h is not None]
            hit = min(hits) if hits else None
        if hit is not None:
            out[fid] = hit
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
    if key == "landed":
        return "이미 들어감 — 다른 요청에 얹혀 머지됨"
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


# 전부 보기 한 쪽의 행 수(이슈 #20252) — 2천 건 넘는 종결 행을 한 장에 다 그리던 것을 쪽으로 나눈다. 행 몸통·배포 판정을
# 이 쪽 행만 짓는다(숨기지 않고 서버에서 자른다).
ALL_PAGE = 100


def _newest(r):
    return (str(r.get("updated") or ""), r["id"])


def all_pick(rows, repairs, resolved):
    """전부 보기가 그릴 종결 행 전체 — 머지·취소·해소된 실패·재등록됨·이미 들어간 실패, 최근 바뀐 것부터(쪽 나누기 전)."""
    def rkey(r):
        return ((repairs or {}).get(int(r["id"])) or {}).get("key")
    pick = [r for r in rows if r["state"] in ("merged", "canceled")
            or (r["state"] == "failed" and (int(r["id"]) in resolved or rkey(r) in DONE_FAIL_KEYS + ("landed",)))]
    pick.sort(key=_newest, reverse=True)
    return pick


def page_span(total, page):
    """전부 보기의 쪽 자르기 — `ui.page_span` 에 이 목록의 쪽 크기를 준다."""
    return ui.page_span(total, page, ALL_PAGE)


def req_text(r):
    """필터 칸이 맞추는 요청 한 줄의 글(이슈 #20485 판단 4) — 화면 행의 `data-title` 과 서버 거름이 같은 글을 본다."""
    return f"{r.get('branch') or ''} {_repo(r)} #{r.get('issue_id') or ''}"


def filter_reqs(rows, q):
    """요청 행을 필터 글로 거른다(차례 그대로) — 브랜치·저장소·`#이슈번호`, 번호꼴 낱말은 이슈 번호·요청 번호의 앞자리로도 맞는다.
    빈 글은 모두 맞는다. 화면의 `web/rowfind.js` 와 같은 규칙(`tracker.filter_match`)이다."""
    if not (q or "").strip():
        return list(rows)
    return [r for r in rows if tracker.filter_match(q, req_text(r), ids=(r.get("issue_id"), r.get("id")))]


def all_page(rows, repairs, resolved, page=1, at=None, q=""):
    """전부 보기 한 쪽 → `(쪽 행, page_span)`. `q` 가 있으면 먼저 그 글로 거른 뒤 쪽을 나눈다(판단 4) — `span["total"]` 은 거른 수,
    `span["all"]` 은 거르지 않은 수다. `at`(큐 번호)이 이 목록에 있으면 그 행이 든 쪽이 `page` 를 이긴다 —
    다른 화면이 거는 `#mq<번호>` 링크가 제 행이 든 쪽에 닿게(`?all=1&at=<번호>`). `q` 에 안 맞는 `at` 도 제 차례에 세운다 —
    통합검색은 느슨하게 맞춰 친 글 그대로는 안 맞는 요청을 낸다. 화면의 붙든 줄(`web/rowfind.js`)처럼 수에는 안 든다(판단 73)."""
    full = all_pick(rows, repairs, resolved)
    pick = filter_reqs(full, q)
    try:
        want = None if at is None else int(at)
    except (TypeError, ValueError):
        want = None
    held = next((i for i, r in enumerate(full) if int(r["id"]) == want), None)
    idx = None                                                     # 거른 목록에서 그 행이 설 차례
    if held is not None:
        before = {int(r["id"]) for r in full[:held]}
        idx = sum(1 for r in pick if int(r["id"]) in before)
        page = idx // ALL_PAGE + 1
    span = page_span(len(pick), page)
    span["all"] = len(full)
    shown = pick[span["start"]:span["end"]]
    if idx is not None and all(int(r["id"]) != want for r in shown):
        shown.insert(idx - span["start"], full[held])
    return shown, span


def done_items(facts, progress, *, show_all=False, resolved=None, page=1, at=None, q=""):
    """오늘 끝남 → `{"items": [item], "more": int, "head": str, "page": page_span|None}`(판단 17). `progress` 는
    `{rid: merge_progress 행}`.

    기본: 오늘 머지 + 해소 안 된 실패 가운데 재등록됨(날짜 무관)·이미 들어감(오늘 것), 바뀐 때 내림. 실패는 자르지 않고 남는 자리
    (`CLOSED_SHOWN` − 실패 수)에 오늘 머지를 채운다 — `more` 는 못 실은 오늘 머지 수(「오늘 N건 더」). 해소된 실패는 해소한 머지가 오늘 행이면 그 행 `folded` 에, 아니면 안 보인다. `show_all`: 머지·취소·
    해소된 실패·재등록됨·이미 들어간 실패 모두 제 행, 묶지 않고 `page` 쪽(`ALL_PAGE` 행)만 낸다(`all_page`, 이슈 #20252).
    `resolved` — 부르는 쪽이 이미 센 `resolver_map(facts["rows"])`(화면 한 장에 두 번 부르는 `_page_parts`)."""
    now = facts["now"]
    today = now.strftime("%Y-%m-%d")
    rows = facts["rows"]
    repairs = facts.get("repairs") or {}
    resolved = resolver_map(rows) if resolved is None else resolved
    progress = progress or {}

    def rkey(r):
        return (repairs.get(int(r["id"])) or {}).get("key")
    span = None
    if show_all:
        pick, span = all_page(rows, repairs, resolved, page, at, q)
        folded = {}
    else:
        pick = [r for r in rows if (r["state"] == "merged" and str(r.get("updated") or "")[:10] == today)
                or (r["state"] == "failed" and int(r["id"]) not in resolved
                    and (rkey(r) in DONE_FAIL_KEYS
                         or (rkey(r) == "landed" and str(r.get("updated") or "")[:10] == today)))]
        shown = {int(r["id"]) for r in pick if r["state"] == "merged"}
        folded = {}
        for fid, mid in sorted(resolved.items()):
            if mid in shown:
                folded.setdefault(mid, []).append(fid)
    more = 0
    if not show_all:
        fails = [r for r in pick if r["state"] == "failed"]
        merged = sorted((r for r in pick if r["state"] != "failed"), key=_newest, reverse=True)
        room = max(0, merge_queue.CLOSED_SHOWN - len(fails))
        more = max(0, len(merged) - room)
        pick = fails + merged[:room]
        pick.sort(key=_newest, reverse=True)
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
    return {"items": items, "more": more, "head": _done_head(facts, resolved), "page": span}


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


# 정지 행 꼬리의 수리 토막 머리 — 지금 일하는 세션이 있나(이슈 #20252, `merge_queue.repair_who`)
HALT_LEAD = {"work": "일하는 중", "wait": "일하는 세션 없음", "ask": "일하는 세션 없음", "none": "일하는 세션 없음",
             "stuck": "일하는 세션 없음", "unknown": "일하는지 못 읽음"}


def _fixing_text(x):
    """고친 요청이 큐에 없는 정지의 수리 토막 — `x` 는 `halt_fixing` 의 값. 정지 해제는 고치는 손이 없을 때만 권한다(이슈 #20040).

    머리가 **지금 일하는 세션이 있나**다(이슈 #20252) — 「산 세션 43fe0… 때문에 수리 발사 보류」만으로는 그 세션이 살아 일하는지
    사람이 몰랐다. 보류 글이 막은 세션의 지금(`busy`)을 이미 말하면 머리를 겹쳐 달지 않는다. 아무도 안 고치면
    「수리 세션을 돌려야 한다」이고, 띄울 수 있으면(`merge_queue.can_launch`) 누르면 띄우기가 있는 줄 판이 열린다."""
    who = merge_queue.repair_who(x)
    text = merge_queue.repair_text(x)
    if who == "nofix" or (who == "none" and x["key"] == "failed" and not x.get("rid") and not x.get("stuck")):
        return "수리 없음 — 눌러서 정지 해제"         # 고칠 실패가 없거나 정지를 건 이슈의 실패 행이 없다 — 띄울 것이 없다
    # 보류 글은 막은 세션을 이미 말한다 · 못 읽음은 머리가 같은 말이다
    said = (x["key"] == "repair_held" and x.get("stuck") not in ("unswept", "reds")) or who == "unknown"
    body = text if said else f"{HALT_LEAD[who]} — {text}"
    if x.get("stuck") == "unc":
        return f"{body} · 확인 불가부터 푼다"
    if who in ("work", "wait"):
        return f"{body} · 기다리면 된다"
    if who == "none" and x.get("stuck") != "reds":    # 이어 빨강은 사람 판단이 먼저다 — 단추는 판에 있다
        return f"{body} · {merge_queue.NEED_LAUNCH} — " + ("눌러서 띄우기" if merge_queue.can_launch(x) else "눌러서 보기")
    return f"{body} — 눌러서 보기"


def _halt_lane(facts, key, rep):
    meta = (facts.get("halt_meta") or {}).get(key)
    if not meta:
        reason = str((facts.get("halts") or {}).get(key) or "")
        return f"누가 세웠는지 모름 — {reason[:DETAIL_CUT]}", "정지 — 누가 세웠는지 모름"
    tail_cause, cell_cause = _halt_cause((facts.get("briefs") or {}).get(meta["row"]))
    if rep is None:
        fix = _fixing_text(halt_fixing(facts, key))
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
    행을 「그 뒤」로 잇고 「지금 처리」도 그 행 몫이다. 모두 보류면 단추가 없다(깨워도 같은 보류다). 셋째 값은 「지금」 칸의 글이다 —
    말하는 요청이 시험 줄에 있으면 줄의 말이 붙고 단추가 없다(이슈 #2669)."""
    def said(r):
        """→ (꼬리 끝 글, 「지금 처리」 큐 번호, 「지금」 칸)."""
        spot = merge_queue.line_spot(r, facts.get("line"))
        if spot:
            return spot[1], None, LANE_WORD["queue"]
        text, can = merge_queue.wait_reason(r, rows, "", alive, now)
        return text.split(" · ", 1)[-1], (int(r["id"]) if can else None), "워커 기다림" if can else "곧 집는다"
    rows, now = facts["rows"], facts["now"]
    alive = (facts.get("alive") or {}).get(key, False)
    first = queued[0]
    head = f"다음은 큐 {int(first['id'])}"
    # `plain` 은 보류를 말하지 않을 행이다 — 줄로 돌아간 글(`line_talk`)은 자리가 줄에 있을 때만 보류가 아니다
    plain = next((r for r in queued if not merge_queue.real_hold(r) or merge_queue.line_spot(r, facts.get("line"))), None)
    if plain is None:
        return f"{head}(보류 중) · 자동 차례가 모두 보류 중이라 사유를 정리해야 민다", None, "보류 중"
    text, kick, cell = said(plain)
    if plain is first:
        return f"{head} · {text}", kick, cell
    return f"{head}(보류 중 — 워커가 다시 집는다) · 그 뒤 큐 {int(plain['id'])} · {text}", kick, cell


def batch_word(ans, now, wait=None, said=""):
    """배치 게이트 짧은 글(판 3 — 줄 칸·꼬리) — 「14:20부터 도는 중」·「11:20 통과」·「11:20 실패」·「11:20 판정 못 함」·
    「회차 없음」, PC 자리를 기다리면(`wait`, 이슈 #20631) 「lg 자리 기다림 · 3분」. `merge.lane` 답이 없거나 `gate` 가 없으면 None.
    시험 줄이 켜졌으면 `said`(`linewords.gate_cell` — 「lg 8분째」·「줄 3·4번째」·「못 읽음」)가 앞서고, 비었으면 위 글이다."""
    gate = (ans or {}).get("gate")
    if not gate:
        return None
    if said:
        return said
    if wait:
        return pcwait.words(wait)
    if gate.get("running_since"):
        return f"{codestage.when(gate['running_since'], now)}부터 도는 중"
    runs = gate.get("runs") or []
    if not runs:
        return "회차 없음"
    r = runs[-1]
    word = {True: "통과", False: "실패"}.get(r.get("ok"), "판정 못 함")
    return f"{codestage.when(r.get('start'), now)} {word}"


def _out_part(facts, key):
    """내보내기 토막 → (꼬리 토막 | None, 칸 글). push 대기(조각은 캐시 값) · 배포(10분 넘은 배포 전만 꼬리에, 판단 36).
    다음 push 시각(판 3 — `lanex`)은 꼬리와 칸 둘 다에 붙인다 — 시안 줄 표 내보내기 칸이 「push 18:00」이다(판 3 독립 확인
    1회차). 좁은 폭(1180 근처 169px)에서는 칸이 말줄임표 + title 로 끝난다(판 2 deviation 9c48c40 과 같은 처리)."""
    tail, cell = [], []
    if merge_queue.push_spec(key):
        n, err = (facts.get("pending") or {}).get(key) or (None, "")
        push = f"push 대기 {n}" if n is not None else ("push 대기 확인 못 함" if err else "push 대기 세는 중")
        nxt = ((facts.get("lanex") or {}).get("push_next") or {}).get(key)
        tail.append(f"{push}, 다음 {codestage.when(nxt, facts['now'])}" if n is not None and nxt else push)
        cell.append(f"{push} · 다음 {codestage.when(nxt, facts['now'])}" if nxt else push)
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


def _today_part(facts, key):
    """줄의 오늘 값(이슈 #20179 판 3, 시안 판단 30) → (칸 둘, 폰 꼬리 토막 또는 None). 칸은 「오늘 머지」 수와 「오늘 정지」
    「2번 · 39분」(0 이면 「0」)이고 보통 글자다 — 지금 정지의 빨강은 「지금」 칸 몫. 폰은 칸이 없으니 꼬리의 상태 토막 바로 뒤에
    「오늘 머지 n · 정지 n번」을 달되 둘 다 0 이면 안 단다. `facts["today"]` 에 그 줄이 없으면(셈 실패) 칸은 「—」, 꼬리 없음."""
    t = (facts.get("today") or {}).get(key)
    if t is None:
        return {"today_merged": "—", "today_halts": "—"}, None
    merged, halts = int(t.get("merged") or 0), int(t.get("halts") or 0)
    cells = {"today_merged": str(merged),
             "today_halts": f"{halts}번 · {int(t.get('minutes') or 0)}분" if halts else "0"}
    return cells, (f"오늘 머지 {merged} · 정지 {halts}번" if merged or halts else None)


def lane_rows(facts):
    """줄 행 자료 — 저장소마다 하나, 레지스트리 차례. 상태 우선은 판단 34(정지 > 확인 불가(판 2) > 도는 중 > 머지 뒤
    작업 > 차례 기다림 > 쉼), 꼬리는 [상태 토막] + [오늘 토막(`_today_part`, 폰 몫)] + 판단 33 차례로 [배치 게이트 토막] +
    [내보내기 토막]. 오늘 토막이 상태 바로 뒤인 것은 폰 꼬리가 세 줄에서 잘려 끝에 두면 도는 줄에서 안 보였기 때문이다(이슈
    #20179 판 3 독립 확인). 칸은 now·gate·batch·out 에 today_merged·today_halts(이슈 #20179 판 3)가 붙는다. 배치 게이트 칸·
    장비 짧은 이름·다음 push 는 화면 길이 잰 `lanex`(판 3)에서 — 없으면 판 1 글(배치 칸 「—」).
    `kick` 은 옛 요약 카드의 「지금 처리」가 가리키던 큐 번호(차례 기다림 줄에서 워커가 없을 때만), 없으면 None."""
    out = []
    lx = facts.get("lanex") or {}
    # 시험 줄(이슈 #2669, `linestate.for_view`) — 꺼졌으면 None, 못 읽었으면 `{"unread": True}`. 값은 맨 위 블록과 같은 것을 읽는다
    line = facts.get("line")
    for key in _lane_keys(facts):
        host = ((lx.get("hosts") or {}).get(key) or {}).get("short") or ""
        wait = None if line else (lx.get("batch_wait") or {}).get(key)     # 줄이 켜지면 옛 PC 기다림 말은 안 쓴다
        bw = batch_word((lx.get("lane") or {}).get(key), facts["now"], wait, linewords.gate_cell(line, key))
        # 불렸거나 도는 게이트의 머지(태운 것까지)는 대기가 아니다
        held = [x for x in (line or {}).get("running", ()) if x["cls"] == "merge" and x["repo"] == key]
        aboard = {q["id"] for x in held for q in x["reqs"]}
        called = any(x["state"] == "called" for x in held)
        # 자리가 running 이 된 뒤 잠깐은 앞 요청이 approved 로 남는다 — 그 틈도 「시작하는 중」이다
        opening = any(r["state"] == "approved" and r["id"] in aboard for r in facts["rows"])
        queued = sorted((r for r in facts["rows"] if r["state"] == "approved" and _repo(r) == key and r["id"] not in aboard),
                        key=tracker.merge_lane_key)
        running = _running_in(facts, key)
        run = running[0] if running else None
        b = (facts.get("bands") or {}).get(run["id"]) if run else None
        normal = (facts.get("normals") or {}).get(key)
        kick = None
        unc = _unc_in(facts, key)
        norm_cell = f"{host} · {_normal_text(normal)}" if host else _normal_text(normal)
        gate = norm_cell
        if run is not None:
            rep = repair_row(facts, key)
            pre = "수리 " if rep is not None and int(rep["id"]) == int(run["id"]) else ""
            gate = f"{pre}#{int(run['issue_id'])} {_elapsed_text(b)}"
            sp = stage_pace(b)
            if sp:
                gate += f" · {sp[1]}% 느림"
        if (facts.get("halts") or {}).get(key):
            kind = "halt"
            state, now_txt = _halt_lane(facts, key, repair_row(facts, key))
            now_cell = ("halt", now_txt)
        elif unc:
            kind = "unc"
            u = unc[0]
            state = f"#{int(u['issue_id'])}(큐 {int(u['id'])}) 확인 불가 — 눌러서 풀기"
            now_cell = ("unc", f"확인 불가 — 큐 {int(u['id'])}")
            gate = norm_cell
        elif (called and (run is None or run["id"] in aboard)) or (run is None and opening):
            # 불렸고 아직 시작 전 — 게이트 칸은 보통 시간이다. 다른 요청의 짧은 점검이 도는 중이면 도는 것을 말한다
            kind = "call"
            state = f"게이트 {host} {_normal_text(normal)}" if host else f"게이트 {_normal_text(normal)}"
            now_cell = ("call", LANE_WORD[kind])
            gate = norm_cell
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
            if lost := pcmark.lost_home(key):
                state, gate, now_cell = f"#{issue}(큐 {int(run['id'])}) 모름 — {lost}", f"#{issue} {UNSURE}", ("lost", f"#{issue} {UNSURE}")
        elif _post_why(facts, key):
            kind = "post"
            why = "배포가 도는 중" if _post_why(facts, key) == "deploy" else "워커가 줄을 쥐고 있다"
            state = f"머지 뒤 작업 — {why} · 끝나야 다음 차례 — {UNKNOWN}"
            now_cell = ("post", "머지 뒤 작업")
        elif queued:
            kind = "queue"
            state, kick, now_txt = _queue_lane(facts, key, queued)
            now_cell = ("queue", now_txt)
        else:
            kind = "ok"
            state = f"게이트 {host} {_normal_text(normal)}" if host else f"게이트 {_normal_text(normal)}"
            now_cell = ("ok", "쉼")
        out_tail, out_cell = _out_part(facts, key)
        today_cells, today_tail = _today_part(facts, key)
        plan = lost_plan(key) if kind != "halt" else None
        if plan:                                            # 집이 안 닿는다 — 저절로 옮기면 흐리게, 사람이 풀어야 하면 노랑(`repos_pcs.lost_plan`)
            state = plan["cell"] + (f" · {state}" if run is not None or unc else "")
            now_cell = ("wait" if plan["ask"] else "lost", "멈춤" + (f" · {plan['since']}" if plan["since"] else ""))
        elif kind != "halt" and now_cell[0] != "lost" and (lost := pcmark.lost_home(key)):      # 앞일을 못 읽었다 — 쉬는 것으로 안 읽힌다
            state, now_cell = lost + (f" · {state}" if unc else ""), ("lost", UNSURE)
        out.append({"key": key, "label": merge_queue._repo_label(key), "kind": kind, **({"lost": plan["cell"]} if plan else {}),
                    "word": "멈춤" if plan else UNSURE if now_cell[0] == "lost" else LANE_WORD[kind],
                    "q": len(queued),
                    "tail": [state] + ([today_tail] if today_tail else []) + ([f"배치 게이트 {bw}"] if bw else [])
                            + ([out_tail] if out_tail else []),
                    "cells": {"now": now_cell, "gate": gate, "batch": bw or "—", "out": out_cell, **today_cells},
                    "kick": kick,
                    "sig": _lane_sig(facts, key, kind, kick, int(unc[0]["id"]) if unc else None) + (f"|{plan['cell']}" if plan else "")})
    return out


def _lane_sig(facts, key, kind, kick, unc):
    """줄 상태 서명 — 줄 몸통(정지 카드·수리 글과 그 상태·push 카드·깨우기·확인 불가 풀기)이 기대는 값만 잇는다(판 2)."""
    parts = [kind]
    if (facts.get("halts") or {}).get(key):
        parts.append("h")
    rep = repair_row(facts, key)
    if rep is not None:
        parts.append(f"r{int(rep['id'])}")
    fixing = halt_fixing(facts, key)
    if fixing is not None:
        parts.append(_rep_sig(fixing))
    if merge_queue.push_spec(key):
        n = ((facts.get("pending") or {}).get(key) or (None, ""))[0]
        parts.append("?" if n is None else ("0" if not n else "n"))
    else:
        parts.append("")
    if kick:
        parts.append(f"k{kick}")
    if unc:
        parts.append(f"u{unc}")
    return "|".join(parts)
