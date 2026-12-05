"""머지 진행 띠 그림(이슈 #1328 라운드 1) — 이슈 상세 머리·작업 흐름 패널·「지금」 결정·머지 카드가 같이 쓴다.

재료는 `merge_progress`(띠 자료)가 냈고 여기는 그리기만 한다. 화면 결정의 정본은
`specs/2026-10-27-merge-progress-mockups/decisions.md` 이고, 낱말과 꼴은 시안 `src/band.js` 를 옮겼다.

- 그리는 함수는 하나다(결정 3·15): `band_html(b, place=…)`. 상세 머리(`head`)는 단추를 달고, 패널(`panel`)은 단추가
  없다(결정 17). 「지금」 줄(`row_html`)은 같은 재료로 그린 줄인 꼴이다. 게이트 로그 보기 머리(`merge_gate_view`)도
  단추 없는 꼴(`panel`)을 쓰되 `.mp-slot` 자리로 감싸지 않는다 — 그 쪽 받기는 `gate.json` 하나다.
- 머지 큐의 줄 · 손댈 것 · 도는 중 · 차례(이슈 #2413 — 옛 맨 위 요약 카드 #1217 마크 2 를 갈음)도 같은 자리 `queue`
  하나다 — 그리기는 `merge_queue.live_slot_html` 이고 도는 행의 단계 칸은 이 모듈의 `_track` 이다.
- 띠 자리는 `.mp-slot[data-mpk]` 다. 이 자리를 `web/merge_band.js` 가 훑어 쪽마다 받기 하나로(`GET /merge/bands?k=…`)
  묶어 새로 받는다(구현자 검토 12~14·23). 살아 있는 요청(승인 대기·자동 차례·도는 중)이 있으면 `data-mppoll="4"`,
  없으면 `"30"`(새 요청이 생겼나만 본다). 경과는 `data-mpel`(시작 epoch)로 화면이 1초마다 센다.
- `data-*` 이름은 `data-mp…` 다 — `data-frag` 는 `ui.FRAG_JS` 의 것이라 쓰면 안 된다(console-screens.md 「폴링과 지문」).
- 받기가 두 번 잇달아 실패하면 화면이 살아 있는 띠(`[data-mplive]`)에 `is-stale` 를 달아 「갱신 끊김」 꼴로 얼린다
  (결정 32). 그 꼴의 글은 서버가 미리 숨겨 그려 둔다(`.mp-off`) — 화면은 class 하나와 「HH:MM:SS에 본 값」만 바꾼다.

아이콘 이름은 `ui.icon("이름")` 글자 그대로 쓴다(`icon_scan` 이 줍는다)."""
import datetime as dt
import json

import merge_progress as mp
import tracker
import ui

FRAG_PATH = "/merge/bands"
LIVE_STATES = ("waiting", "approved", "running")
POLL_LIVE_SEC = 4           # 살아 있는 요청이 있을 때(결정 14, 손맛 값 「갱신 간격」)
POLL_IDLE_SEC = 30          # 띠가 없거나 끝난 띠뿐일 때 — 새 요청이 생겼나만(구현자 검토 23)
KEYS_MAX = 8                # 한 받기에 묶는 자리 수 상한
PLACES = ("head", "panel")
NO_STAGE_WORD = "원격 게이트가 줄을 끝에 한꺼번에 보내거나 배포 전에 등록된 요청"   # 구현자 검토 11
_ROW_TITLE_CUT = 30
_SEG_WORD = {"done": "끝남", "run": "도는 중", "todo": "아직", "fail": "실패", "close": "안 함"}
_RESUME_HEAD = "[머지 재개] "   # merge_worker._resume_waiters 가 머지된 이슈에 남기는 줄(자동 이어 실행이 떴다)


# ── 글 조각 ────────────────────────────────────────────────────────────────────

def dur(sec):
    """초 → 「n초」·「n분 n초」·「n분」·「n시간 n분」 — `web/merge_band.js` 의 `dur` 와 같은 꼴이다."""
    s = max(0, int(round(sec or 0)))
    m, r = divmod(s, 60)
    if m >= 60:
        return f"{m // 60}시간 {m % 60}분"
    if m:
        return f"{m}분 {r}초" if r else f"{m}분"
    return f"{r}초"


def _num(text):
    return f'<span class="num">{ui.esc(text)}</span>'


def _el(epoch, sec):
    """1초마다 화면이 다시 세는 경과 「n째」 — epoch 가 없으면 서버 값 그대로 멈춘 글."""
    if epoch is None:
        return _num(f"{dur(sec)}째")
    return f'<span class="num" data-mpel="{epoch:.0f}">{ui.esc(dur(sec))}째</span>'


def _cut(s, n):
    s = str(s or "")
    return s[:n] + "…" if len(s) > n else s


def _seed(b):
    return "(로그 추정)" if (b.get("normal") or {}).get("seed") else ""


def _normal_txt(b):
    sec = (b.get("normal") or {}).get("sec")
    if sec is None:
        return "게이트 보통 기록 없음"
    return f"게이트 보통 {_num(dur(sec))}{_seed(b)}"


def _repo(b):
    return f'<span class="mp-repo">{ui.esc(b["repo"])}</span>' if b.get("show_repo") and b.get("repo") else ""


def _issue_link(iid):
    return f'<a href="{ui.addr(f"/issues/{int(iid)}")}">#{int(iid)}</a>'


def next_line(b):
    """「끝나면 …」 줄(결정 12) — 재료는 `now_view.chain_html` 과 같은 `next_pans` 다(`now_view.next_line`)."""
    import now_view            # 지연 import — now_view 가 issues 를 끌고 오고 issues 가 이 모듈을 부른다
    return now_view.next_line(b.get("next") or [], merged=b["state"] == "merged", auto_hm=b.get("auto_hm") or "")


# ── 단계 칸 ────────────────────────────────────────────────────────────────────

def _track(b, label, cls="mp-track", tag="div"):
    """단계 칸(결정 5·27, 화면 검토 M1) — 네 꼴(끝남 회색 채움 · 도는 중 강조 채움 · 아직/안 함 테두리 · 실패 빨강)뿐이고
    안을 채우지 않는다. 번호 단계 모두에 보통 시간이 있으면 그 비율, 하나라도 없으면 같은 폭(구현자 검토 16).
    `tag` 는 감싸개 요소만 바꾼다 — 머지 큐 행 머리는 `<button>` 이라 안에 `div` 를 못 둔다(이슈 #2413 판 2, `span`)."""
    stages = b.get("stages") or []
    if not stages:
        return ""
    known = (not (b.get("normal") or {}).get("equal_width")) and all(s.get("normal_sec") for s in stages)
    segs = []
    for s in stages:
        tip = f'{s["name"]} · {_SEG_WORD.get(s["state"], s["state"])}'
        if s.get("took_sec") is not None:
            tip += f' · {dur(s["took_sec"])}'
        tip += f' · 보통 {dur(s["normal_sec"])}' if s.get("normal_sec") else " · 보통 시간 기록 없음"
        grow = f'{s["normal_sec"]:g}' if known else "1"
        segs.append(f'<span class="mp-seg {ui.esc(s["state"])}" style="flex-grow:{grow}" title="{ui.esc(tip)}"></span>')
    return f'<{tag} class="{cls}" role="img" aria-label="{ui.esc(label)}">{"".join(segs)}</{tag}>'


def _cur_stage(b):
    """도는 단계(없으면 n/N 의 n 번째) → (이름, 경과 epoch, 경과 초, 보통 초)."""
    cur = b.get("current")
    if cur:
        return cur["name"], cur.get("started_epoch"), cur.get("elapsed_sec"), cur.get("normal_sec")
    stages, idx = b.get("stages") or [], b.get("idx") or 0
    if 1 <= idx <= len(stages):
        s = stages[idx - 1]
        return s["name"], None, None, s.get("normal_sec")
    return "", None, None, None


def _stage_line(b):
    if b.get("no_stage_data"):
        return f'<p class="mp-stage">단계 자료 없음 — {ui.esc(NO_STAGE_WORD)}</p>'
    name, ep, el, normal = _cur_stage(b)
    nn = "%d/%d 단계" % (b.get("idx") or 0, b.get("total") or 0)
    out = f'<b>{ui.esc(name)}</b> {_num(nn)}'
    if el is not None:
        out += f' · 이 단계 {_el(ep, el)}'
    out += f' · 보통 {_num(dur(normal))}' if normal else " · 보통 기록 없음"
    return f'<p class="mp-stage">{out}</p>'


# ── 머리·단추 ──────────────────────────────────────────────────────────────────

def _stale_head():
    """「갱신 끊김」 머리(결정 32) — 살아 있는 동안은 숨는다(`.mp-off`). 「HH:MM:SS에 본 값」의 시각은 화면이 채운다."""
    return (f'<span class="mp-st stale mp-off">{ui.icon("sync")} 갱신 끊김</span>'
            '<span class="mp-sub num mp-off"><span class="mp-seen"></span>에 본 값</span>')


def _log_btn(b):
    return f'<a class="mp-btn" href="{ui.addr(b["gate_href"])}">{ui.icon("history")} 게이트 로그</a>'


def _retry_btn(b, token):
    """「재시도」(결정 13·L3) — 글자 단추로 약하게. 같은 트리를 다시 돌리는 일이라 작업 흐름 행 동작과 같은 확인을 묻는다."""
    what = b.get("branch") or "요청 #%d" % int(b["rid"])
    msg = f'{what} 을 큐에 다시 올린다. 이미 다른 요청으로 머지됐다면 빈 머지 커밋이 생긴다 — 재시도할까?'
    return (f'<form class="mp-f" action="{ui.addr("/merge/%d/retry" % int(b["rid"]))}" method="post" '
            f'onsubmit="return confirm({ui.esc(json.dumps(msg, ensure_ascii=False))})">'
            + ui.hidden("token", token)
            + f'<button type="submit" class="mp-btn quiet">{ui.icon("replay")} 재시도</button></form>')


# ── 띠 하나 ────────────────────────────────────────────────────────────────────

def _run_body(b, place):
    head = (f'<div class="mp-head">{_repo(b)}'
            f'<span class="mp-st run mp-on">{ui.icon("progress_activity")} 게이트 도는 중</span>'
            f'<span class="mp-sub mp-on">전체 <b>{_el(b.get("start_epoch"), b.get("elapsed_sec") or 0)}</b></span>'
            f'{_stale_head()}</div>')
    acts = f'<div class="mp-acts">{_log_btn(b)}</div>' if place == "head" else ""
    label = "단계 자료 없음" if b.get("no_stage_data") else f'단계 {b.get("total")}개 중 {b.get("idx")}번째 도는 중'
    out = head + acts + _track(b, label) + _stage_line(b)
    if b.get("late_sec"):
        dl = ""
        if b.get("deadline_hm"):
            dl = (f' · {_num(b["deadline_hm"])}에 {b.get("gate_budget_min") or mp.GATE_BUDGET_SEC // 60}분 시한 — 넘기면 실패로 끊긴다')
        out += f'<p class="mp-eta"><span class="mp-late num">보통보다 {ui.esc(dur(b["late_sec"]))} 늦음</span>{dl}</p>'
    else:
        bits = []
        if b.get("expect_end_hm"):
            bits.append(f'<b class="num">{ui.esc(b["expect_end_hm"])}쯤 끝</b>')
        bits.append(_normal_txt(b))
        if b.get("start_hm"):
            bits.append(f'{_num(b["start_hm"])} 시작')
        out += f'<p class="mp-eta">{" · ".join(bits)}</p>'
    out += next_line(b)
    out += '<p class="mp-eta mp-off">4초마다 다시 받는 중 — 위 값은 멈춘 값이다</p>'
    return out


def _ahead_txt(b):
    a, n = b.get("ahead"), b.get("ahead_n") or 0
    if not n or not a:
        return "앞에 없음"
    stage = f' {ui.esc(a["stage"])} 단계' if a.get("stage") else ""
    return f'앞에 {n}건 · {_issue_link(a["issue"])}{stage}'


def _wait_body(b, place):
    approved = b["state"] == "approved"
    st = (f'{ui.icon("schedule")} 자동 차례' if approved else f'{ui.icon("priority_high")} 승인 대기')
    head = (f'<div class="mp-head">{_repo(b)}<span class="mp-st wait mp-on">{st}</span>'
            f'<span class="mp-sub mp-on">{_ahead_txt(b)}</span>{_stale_head()}</div>')
    acts = ""
    if place == "head":
        acts = (f'<div class="mp-acts">{_log_btn(b)}</div>' if approved else
                f'<div class="mp-acts"><a class="mp-btn" href="{ui.addr("/merge")}">머지 큐에서 승인</a></div>')
    if not approved:
        eta = "자동 처리가 꺼져 있어 승인해야 차례에 든다"
    elif b.get("start_unknown"):
        why = "앞 건이 보통보다 늦어 시작 시각 모름" if (b.get("ahead") or {}).get("late") else "시작 시각 모름"
        eta = f"{why} · {_normal_txt(b)}"
    else:
        bits = []
        if b.get("expect_start_hm"):
            bits.append(f'<b class="num">{ui.esc(b["expect_start_hm"])}쯤 시작</b>')
        if b.get("expect_end_hm"):
            bits.append(f'<b class="num">{ui.esc(b["expect_end_hm"])}쯤 끝</b>')
        bits.append(_normal_txt(b))
        eta = " · ".join(bits)
    return head + acts + f'<p class="mp-eta">{eta}</p>' + next_line(b)


def _merged_body(b):
    if b.get("skipped"):
        sub = f'게이트 건너뜀 — 브랜치에 {ui.esc(b.get("base") or "")} 끝이 이미 들어 있음'
    else:
        bits = []
        if b.get("gate_sec") is not None:
            bits.append(f'게이트 {dur(b["gate_sec"])}')
        if b.get("total_sec") is not None:
            bits.append(f'등록부터 {dur(b["total_sec"])}')
        sub = f'<span class="num">{ui.esc(" · ".join(bits))}</span>'
    head = (f'<div class="mp-head">{_repo(b)}<span class="mp-st ok">{ui.icon("check_circle")} 머지됨 '
            f'{_num(b.get("finished_hm") or "")}</span><span class="mp-sub">{sub}</span></div>')
    return head + next_line(b)


def _fail_body(b, place, token):
    f = b.get("fail") or {}
    stage = f.get("stage")
    where = f'<b>{ui.esc(stage)}</b> 단계' if stage else "단계 모름"
    kind = f' · {ui.esc(f["kind"])}' if f.get("kind") and f["kind"] != mp.FAIL_KIND_RED else ""
    total = (" · " + _num("등록부터 " + dur(b["total_sec"]))) if b.get("total_sec") is not None else ""
    head = (f'<div class="mp-head">{_repo(b)}<span class="mp-st fail">{ui.icon("warning")} 머지 실패 '
            f'{_num(b.get("finished_hm") or "")}</span><span class="mp-sub">{where}{kind}{total}</span></div>')
    out = head + _track(b, f'단계 {b.get("total")}개 중 {stage or "모르는 단계"} 실패')
    if f.get("line"):
        out += f'<p class="mp-why"><code>{ui.esc(f["line"])}</code></p>'
    if place == "head":
        out += f'<div class="mp-acts mp-acts-end">{_log_btn(b)}{_retry_btn(b, token)}</div>'
    return out


def band_html(b, *, place="head", token=""):
    """띠 하나(`<section class="mp">`). place: `head`(상세 머리 — 단추 있음) · `panel`(작업 흐름 패널 — 단추 없음)."""
    st = b["state"]
    if st == "running":
        body = _run_body(b, place)
    elif st in ("waiting", "approved"):
        body = _wait_body(b, place)
    elif st == "merged":
        body = _merged_body(b)
    elif st == "failed":
        body = _fail_body(b, place, token)
    else:                                   # 취소 등 띠 자료 밖 상태 — 게이트 로그 보기만 그린다(`gate_view` 의 대체 사전)
        body = (f'<div class="mp-head">{_repo(b)}<span class="mp-st">'
                f'{ui.esc(b.get("word") or st)}</span></div>')
    live = " data-mplive" if st in LIVE_STATES else ""
    return (f'<section class="mp" data-state="{ui.esc(b.get("kind") or st)}" data-rid="{int(b["rid"])}"{live} '
            f'aria-label="머지 진행">{body}</section>')


def err_html(e):
    """띠를 못 읽음(결정 18 — 「갱신 끊김」 갈래, 회색) — 빨강은 머지 실패에만 쓴다(화면 검토 M2)."""
    why = f"{type(e).__name__}: {e}" if isinstance(e, BaseException) else str(e)
    return (f'<section class="mp" data-state="err" data-mplive aria-label="머지 진행">'
            f'<div class="mp-head"><span class="mp-st stale">{ui.icon("sync")} 머지 진행을 못 읽었다</span></div>'
            f'<p class="mp-eta">{ui.esc(_cut(why, 160))} · 4초마다 다시 받는 중 · '
            f'<a href="{ui.addr("/merge")}">머지 큐에서 본다</a></p></section>')


# ── 「지금」 줄 ────────────────────────────────────────────────────────────────

def _run_line(b):
    """도는 요청의 줄인 꼴 → (메타 글, 단계 칸) — 「지금」 줄(`row_html`)이 쓴다(머지 큐의 도는 행 꼬리는 이슈 #2413 부터
    `merge_rows.run_tail` 이다). 메타는 「단계 i/N · 전체 n째 · ~쯤 끝」이고, 늦으면
    끝 자리에 「보통보다 n 늦음」이 선다. 경과는 `data-mpel` 이라 화면이 1초마다 센다."""
    if b.get("no_stage_data"):
        where = "단계 자료 없음"
    else:
        name, _ep, _el_, _n = _cur_stage(b)
        where = ui.esc(name) + " " + _num("%d/%d" % (b.get("idx") or 0, b.get("total") or 0))
    when = (f'<span class="mp-late">보통보다 {ui.esc(dur(b["late_sec"]))} 늦음</span>' if b.get("late_sec")
            else (_num(f'{b["expect_end_hm"]}쯤 끝') if b.get("expect_end_hm") else ""))
    meta = f'{where} · 전체 {_el(b.get("start_epoch"), b.get("elapsed_sec") or 0)}' + (f" · {when}" if when else "")
    track = _track(b, f"{where} 도는 중" if not b.get("no_stage_data") else "단계 자료 없음", "mp-track mpl-track")
    return meta, track


def row_html(b):
    """「지금」 결정·머지 카드의 요청 한 줄(결정 15) — 띠와 같은 재료를 줄인 꼴. 단추는 없다."""
    st = b["state"]
    title = f'#{int(b["issue"])} {b.get("title") or ""}'
    link = (f'<a class="mpl-t" href="{ui.addr("/issues/%d" % int(b["issue"]))}" title="{ui.esc(title)}">'
            f'{ui.esc(_cut(title, _ROW_TITLE_CUT))}</a>')
    extra = ""
    if st == "running":
        sign = f'{ui.icon("progress_activity")} 게이트'
        meta, extra = _run_line(b)
        extra += next_line(b)
        cls = "run"
    elif st in ("waiting", "approved"):
        sign = (f'{ui.icon("schedule")} 자동 차례' if st == "approved" else f'{ui.icon("priority_high")} 승인 대기')
        n = b.get("ahead_n") or 0
        if b.get("start_unknown"):
            when = "앞 건이 늦어 시작 시각 모름" if (b.get("ahead") or {}).get("late") else "시작 시각 모름"
        elif st == "waiting":
            when = "승인해야 차례에 든다"
        else:
            when = _num(f'{b["expect_start_hm"]}쯤 시작') if b.get("expect_start_hm") else ""
        meta = f'앞에 {n}건' + (f" · {when}" if when else "")
        cls = "wait"
    elif st == "merged":
        sign = f'{ui.icon("check_circle")} 머지됨'
        meta = _num(b.get("finished_hm") or "") + (" · 게이트 건너뜀" if b.get("skipped") else
                                                    (f' · 게이트 {_num(dur(b["gate_sec"]))}'
                                                     if b.get("gate_sec") is not None else ""))
        extra = next_line(b)
        cls = "ok"
    else:
        sign = f'{ui.icon("warning")} 머지 실패'
        stage = (b.get("fail") or {}).get("stage")
        meta = (f'{ui.esc(stage)} 단계' if stage else "단계 모름") + f' · {_num(b.get("finished_hm") or "")}'
        cls = "fail"
    live = " data-mplive" if st in LIVE_STATES else ""
    stale = (f'<span class="mp-st stale mp-off">{ui.icon("sync")} 갱신 끊김</span>' if live else "")
    return (f'<div class="mpl" data-state="{ui.esc(b["kind"])}" data-rid="{int(b["rid"])}"{live}>'
            f'<span class="mp-st {cls} mp-on">{sign}</span>{stale}{link}'
            f'<p class="mpl-m">{_repo(b) + " " if _repo(b) else ""}{meta}</p>{extra}</div>')


# ── 자료 모으기 ────────────────────────────────────────────────────────────────

def _auto_hm(conn, b):
    """머지된 띠의 「자동으로 떴다 HH:MM」(결정 12) — `wait:merge` 꼬리표는 머지 뒤 지워져 `next_pans` 의 `auto` 로는
    못 가린다. 머지 워커가 머지된 이슈에 남기는 「[머지 재개] …」 줄(끝난 뒤)의 시각을 쓴다. 없으면 빈 글."""
    if b["state"] != "merged" or not b.get("finished_at"):
        return ""
    r = conn.execute("SELECT at FROM issue_log WHERE issue_id=? AND text LIKE ? AND at>=? ORDER BY id LIMIT 1",
                     (int(b["issue"]), _RESUME_HEAD + "%", b["finished_at"][:16])).fetchone()
    return str(r[0])[11:16] if r and r[0] else ""


def issue_bands(conn, iid, now=None):
    """이슈 하나의 띠 자료(`merge_progress.issue_bands`) + 머지된 띠의 자동 이어 실행 시각."""
    bands = mp.issue_bands(conn, iid, now)
    for b in bands:
        b["auto_hm"] = _auto_hm(conn, b)
    return bands


def now_rows(conn, now=None):
    """「지금」 줄 자료 → `{"rows": [띠…], "more": N}` — `merge_progress.now_bands` 에 이슈 제목, 다음 판(도는 줄·머지된
    줄의 「끝나면」), 같은 이슈가 두 줄이면 저장소 이름을 단다."""
    nb = mp.now_bands(conn, now)
    rows = nb["rows"]
    seen = {}
    for b in rows:
        seen[b["issue"]] = seen.get(b["issue"], 0) + 1
    for b in rows:
        iss = tracker.get(conn, b["issue"])
        b["title"] = (iss or {}).get("title") or ""
        b["show_repo"] = seen[b["issue"]] > 1
        if b["state"] in ("running", "merged"):
            b["next"] = mp.next_pans(conn, b["issue"])
            b["auto_hm"] = _auto_hm(conn, b)
    return {"rows": rows, "more": nb["more"]}


# ── 자리(slot) ────────────────────────────────────────────────────────────────

def _now_epoch(now):
    return mp._epoch(now or dt.datetime.now().replace(microsecond=0))


def _slot(key, inner, live, now, cls=""):
    poll = POLL_LIVE_SEC if live else POLL_IDLE_SEC
    return (f'<div class="mp-slot{cls}" data-mpk="{ui.esc(key)}" data-mppoll="{poll}" '
            f'data-mpnow="{_now_epoch(now):.0f}" data-mpsrc="{ui.addr(FRAG_PATH)}">{inner}</div>')


def issue_slot(conn, iid, *, place="head", token="", now=None):
    """이슈 하나의 띠 자리 — 띠는 저장소마다 하나씩 쌓인다(결정 34). 띠가 없어도 빈 자리는 선다(30초마다 새 요청을
    본다). 못 읽으면 「머지 진행을 못 읽었다」 띠 하나(4초마다 다시 받는다)."""
    try:
        bands = issue_bands(conn, iid, now)
        inner = "".join(band_html(b, place=place, token=token) for b in bands)
        live = any(b["state"] in LIVE_STATES for b in bands)
    except Exception as e:                                  # noqa: BLE001 — 띠 하나가 화면을 죽이면 안 된다
        inner, live = err_html(e), True
    return _slot(f"{place}:{int(iid)}", inner, live, now)


def now_slot_html(m, *, now=None):
    """「지금」 결정·머지 카드 안 요청 줄 자리 — `m` 은 `now_rows` 의 값(또는 실패면 예외). 셋을 넘으면 「외 N건」."""
    if isinstance(m, BaseException):
        return _slot("now", err_html(m), True, now, " mpl-list")
    rows = m.get("rows") or []
    inner = "".join(row_html(b) for b in rows)
    if m.get("more"):
        inner += (f'<p class="mpl-more">외 {int(m["more"])}건 · '
                  f'<a href="{ui.addr("/merge")}">머지 큐</a></p>')
    live = any(b["state"] in LIVE_STATES for b in rows)
    return _slot("now", inner, live, now, " mpl-list")


def now_slot(conn, *, now=None):
    try:
        m = now_rows(conn, now)
    except Exception as e:                                  # noqa: BLE001
        m = e
    return now_slot_html(m, now=now)


def queue_slot(conn, *, token="", now=None):
    """머지 큐의 줄 · 손댈 것 · 도는 중 · 차례 자리(이슈 #2413) — 그리기는 `merge_queue.live_slot_html` 이 한다(정지·워커·
    대기 이유·수리 상태가 거기 있다). 조각이라 행 몸통은 빈 자리다 — 브라우저가 옛 몸통을 옮겨 심는다. 함수 안 import 는
    순환 회피다(merge_queue 가 이 모듈을 부른다). 못 그리면 「머지 진행을 못 읽었다」 띠 하나(4초마다 다시 받는다)."""
    try:
        import merge_queue
        return merge_queue.live_slot_html(conn, now, token=token)
    except Exception as e:                                  # noqa: BLE001 — 요약 하나가 화면을 죽이면 안 된다
        return _slot("queue", err_html(e), True, now)


_SOLO_KEYS = ("now", "queue")          # 이슈 id 없이 쪽에 하나뿐인 자리


def parse_keys(raw):
    """`k` 값들 → 중복 없는 [(자리, 이슈 id | None)] — `head:<n>`·`panel:<n>`·`now`·`queue` 만, `KEYS_MAX` 개까지."""
    out = []
    for k in raw or ():
        k = str(k).strip()
        if k in _SOLO_KEYS:
            item = (k, None)
        else:
            place, _, n = k.partition(":")
            if place not in PLACES or not n.isdecimal() or len(n) > 9:
                continue
            item = (place, int(n))
        if item not in out:
            out.append(item)
        if len(out) >= KEYS_MAX:
            break
    return out


def render_fragment(raw_keys, token, now=None):
    """`GET /merge/bands?k=…` — 쪽에 보이는 띠 자리들을 한 번에 다시 그린다(구현자 검토 12~14). 뿌리
    `<div class="mp-batch">` 아래 자리마다 `.mp-slot[data-mpk]` 하나다. DB 를 못 열면 자리마다 못 읽음 띠."""
    keys = parse_keys(raw_keys)
    if not keys:
        return '<div class="mp-batch"></div>'
    try:
        conn = tracker.connect()
    except Exception as e:                                  # noqa: BLE001
        return ('<div class="mp-batch">' + "".join(
            _slot(p if p in _SOLO_KEYS else f"{p}:{i}", err_html(e), True, now,
                  " mpl-list" if p == "now" else "") for p, i in keys) + "</div>")
    try:
        out = [now_slot(conn, now=now) if p == "now" else
               queue_slot(conn, token=token, now=now) if p == "queue" else
               issue_slot(conn, i, place=p, token=token, now=now)
               for p, i in keys]
    finally:
        conn.close()
    return '<div class="mp-batch">' + "".join(out) + "</div>"
