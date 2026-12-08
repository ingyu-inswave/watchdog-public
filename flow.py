"""flow — 작업 흐름 목록의 행 모델(이슈 #1082, spec `specs/2026-10-13-console-ux-1055-design.md` §3.3 A·§5.4).

행 하나가 이슈 사슬 하나다(대표는 `/issues` 기본 접기 `tracker.collapse_chains` 그대로). 세 화면의 단위를 이렇게
접는다 — 세션은 그 사슬의 대표 세션 행(세션 목록 `sessionlist` 의 캐시 행)이 다섯 조각과 상태 글을 정하고, 머지는 사슬의
최신 요청 하나가 네 호를 정한다. 이슈 없는 산 세션은 `bg-<8자>` 행이다.

두 층이다. `rows` 는 순수 함수(재료 → 행 dict 목록), `collect` 가 DB 와 세션 목록 캐시에서 재료를 모은다. 그림은
`flow_view` 가 맡는다 — 여기서는 HTML 을 만들지 않는다. 세션 판정은 새로 하지 않는다(`sessionlist` 행을 그대로 빌린다).

칸 상태 키(조각·호·아홉 칸이 같이 쓴다, §3.3 표):
  d 끝남 · c 하는 중 · w 내 차례, 답(머지 축에서는 승인 대기) · h 내 차례, 띄우기 · p 일부 · u 아직 · k 건너뜀 ·
  g 단계 모름 · q 머지 요청 전 · r 등록, 자동 차례 · ok 완료 · f 실패 · x 취소

최근 끝남 행의 판정 키(이슈 #2417 판단 12·17) `verdict` — launch 띄울 차례 · check 후속 확인 · end 끝. 후속 낱말(`fups`,
판단 16·5.1 표)에서만 나오고, 산 세션 없는 회차 끝은 launch 다. #2415 의 `layer`(round·closed)와는 따로 둔다.

예약·지난 예약·닫을 차례·끊김(이슈 #20018)은 사슬 판정(`chain_state.kind_of`)이 정하고 여기서는 자리만 잡는다 — `collect`·
`one` 이 표시 이슈 dict 에 `_turn` 으로 싣고 `_row_for_issue` 가 그 값만 읽는다. 행의 예약은 표시 이슈 자신의 것이다."""
import datetime as dt
import re

import chain_state
import donefacts
import links
import merge_queue
import pan_ledger
import reserve
import secretary_ledger
import sessguard
import sessionlist as sl
import tracker

SESSION_PHASES = tracker.STEPS[:5]          # 여섯째 「머지」는 머지 축이 맡는다
MERGE_STAGES = ("대기", "등록", "진행", "완료")
# 구획 순서(이슈 #1116, spec 1113 §4.4) — 최근 끝남은 대기 위다. 결과 리포트로 바로 가는 자리가 대기 수십 행과 접기 뒤에
# 묻혀 있었다. 예약(이슈 #20018)은 그 앞 — 회차가 막 끝난 예약 이슈가 「띄울 차례」 층에 서지 않게 최근 끝남보다 먼저 판정한다.
BUCKETS = (("me", "내 차례", "내가 움직여야 넘어갑니다"),
           ("run", "진행 중", "세션이나 머지 게이트가 하는 중"),
           ("resv", "예약", "정한 때에 관제소가 띄웁니다"),
           ("done", "최근 끝남", "회차가 끝나 다시 띄울 이슈와 최근에 닫힌 이슈 — 띄울 차례 · 후속 확인 · 끝"),
           ("wait", "대기", "아직 시작 전이거나 앞 일을 기다립니다"))
# 최근 끝남에 싣는 닫힌 사슬 수. 그 밖은 구획 끝 「최근 처리에서 더 보기」(만든 순 「처리된 순」)로 넘긴다. 날짜로 자르지 않아
# 아침에도 어제 닫힌 것이 보인다(옛 「끝남(오늘)」은 아침마다 비어 구획째 사라졌다).
DONE_CAP = 5
# 재료를 모을 때 더 읽는 닫힌 이슈 수 — 사슬 구성원이 아직 열린 이슈는 닫힌 사슬이 아니라서 상한보다 넉넉히 읽는다
DONE_FETCH = DONE_CAP * 4
DONE_MORE_HREF = "/issues?view=made&order=done"   # 만든 순 「처리된 순」(#2348 판단 79 — 옛 `/recent` 를 흡수한 차례)
# 최근 끝남의 판정 층 셋(이슈 #2417 판단 12·14·22·23) — (키, 이름, 짧은 뜻, 아이콘, 색 접미, 머리 title). 띄울 차례·후속
# 확인은 7일 안 전부(넘은 것은 `old` 로 층 끝 접이), 끝은 늦게 닫힌 `DONE_CAP` 개. `layer`(#2415 가 읽는다)와 따로 둔다
# 「띄울 차례」는 상세 머리 줄·지금 화면과 같은 낱말이다(결정 20018.5)
VERDICTS = (("launch", chain_state.LAUNCH_WORD, "7일 안 · 길게 눌러 띄우러 가기", "launch", "warn",
             f"{chain_state.LAUNCH_WORD} — 다시 띄우거나 후속을 띄워야 넘어간다 — 7일 안 전부, 7일 넘은 것은 접이에"),
            ("check", "후속 확인", "7일 안 · 길게 눌러 후속으로", "visibility", "acc",
             "후속 확인 — 열린 후속이 돌거나 기다린다 — 쫓아가 본다. 7일 안 전부, 7일 넘은 것은 접이에"),
            ("end", "끝", f"이어 할 일 없음 · 최근 {DONE_CAP}개", "check_circle", "mute",
             f"끝 — 이어 할 일 없음 — 늦게 닫힌 {DONE_CAP}개, 그 앞은 최근 처리에"))
# 사슬 갈래(`chain_state.KINDS`) 가운데 흐름이 자리를 바꾸는 것(이슈 #20018) — 사람이 움직일 것은 「내 차례」, 때나 사건을
# 기다려 관제소가 띄울 것은 「예약」. 나머지 갈래는 이 모듈의 종전 판정이 그대로 정한다
TURN_ME = ("broken", "past", "close")
TURN_RESV = ("resv", "wait")
# 남이 「화면 보내기」로 나에게 맡긴, 아직 손대지 않은 이슈(이슈 #20110 판단 48·49, `received`) — 차례별 보기와 알림 화면이 부르는 낱말
RECV_WORD = "받은 요청"


def resv_key(turn, iid):
    """예약끼리의 차례 — 이른 날짜, 같은 날은 번호, 사건을 기다리는 예약은 그 뒤. turn: `chain_state.kind_of` 결과."""
    return (turn["resv"].at if turn["kind"] == "resv" else "~", iid)


def closing(kind, code):
    """띄울 것이 아니라 닫을(닫을지 정할) 차례인가 — 판이 다 끝났거나(close) 머지가 들어간 뒤 열린 채다(B2). 화면은 이 행의 주
    동작과 오른쪽 밀기에 띄우기를 두지 않는다."""
    return kind == "close" or (kind == "broken" and code == "B2")


# 후속 낱말 차례(판단 16) — 띄워야 할 대기·회차 끝 → 내 차례 → 진행 중 → 까닭 있는 대기 → 보류 → 닫힘, 같으면 번호 순
FU_RANK = {"wait_launch": 0, "round": 0, "me": 1, "run": 2, "wait_reason": 3, "hold": 4, "done": 5}
_VERDICT_RANK = {k: n for n, (k, *_r) in enumerate(VERDICTS)}
_GIVE_RANK = {"launch": 0, "check": 1, "end": 2}
SESS_PENDING_TEXT = "세션 상태 받는 중"
# 회차 끝이 위층에 서는 창 — 잡 state.json `updatedAt` 에서 지난 시간(7×24시간)으로 잰다. 날짜 차이로 세지 않는다
ROUND_DONE_MIN = 7 * 1440
WORD = {"d": "끝남", "c": "하는 중", "w": "내 차례, 답", "h": "내 차례, 띄우기", "p": "일부", "u": "아직",
        "k": "건너뜀", "g": "단계 모름", "q": "머지 요청 전", "r": "자동 차례", "ok": "완료", "f": "실패", "x": "취소"}
NO_MERGE_FREE = "이슈가 없어 머지 축이 없다"
NO_MERGE_CLOSED = "요청 없이 닫힌 이슈"
# 행 동작 이름은 누르면 일어나는 일이다(이슈 #1116, spec 1113 §4.2). 「이어하기」는 지켜보기·다음 지시·답하기 세 뜻을
# 한 이름으로 졌다 — 터미널 붙기는 「터미널」, 물음에 답하러 붙는 것은 「답하기」(결정 답하기와 아이콘으로 갈린다),
# 끊긴 회차를 새로 띄우는 것은 「다시 띄우기」다(이슈 #1117 — 정상 종료·세움 회차는 내 차례에 서지 않는다). 대기 행의
# 띄우기(첫 발사, 세운 회차, 7일 지난 회차 끝)는 「띄우기」로 남는다.
ACTION_LABEL = {"answer": "답하기", "reply": "답하기", "terminal": "터미널", "launch": "띄우기",
                "relaunch": "다시 띄우기", "open": "열기", "approve": "승인", "retry": "재시도", "log": "로그",
                "report": "리포트", "perm": sl.PERM_LABEL}

# 최신 요청 상태 → 네 호(대기, 등록, 진행, 완료). 실패는 실패한 칸(진행)에 ✕, 취소는 등록 칸에 사선(§3.3 머지 칸 표)
_ARCS = {"waiting": ("d", "w", "u", "u"), "approved": ("d", "r", "u", "u"), "running": ("d", "d", "c", "u"),
         "merged": ("d", "d", "d", "ok"), "failed": ("d", "d", "f", "u"), "canceled": ("d", "x", "u", "u")}
_ARC_WORD = {("등록", "w"): "승인 대기", ("등록", "r"): "자동 차례", ("대기", "q"): "머지 요청 전"}
_MERGE_NOW = {"waiting": "등록", "approved": "등록", "running": "진행", "failed": "진행", "merged": "완료",
              "canceled": "등록"}
_ACTIVE = ("waiting", "approved", "running")
_GROUP_RANK = {"wait": 0, "work": 1, "unknown": 2, "ended": 3}
_WAIT_TEXT = {"decision": "결정 답 기다림", "card": "질문 카드", "perm": sl.PERM_WORD, "ask": "물음",
              "held": "글 승인 기다림", "limit": "계정 한도로 멈춤", "blocked": "막힘", "relaunch": "끊김"}
_TAG_WORD = {"wait:merge": "머지 기다림", "wait:push": "push 기다림", "wait:decision": "결정 기다림",
             "wait:slot": "자리 기다림"}
_STILL = re.compile(r"((?:\d+일 )?(?:\d+시간 )?\d+(?:분|시간|일))째")

# 행 동작 폼의 `back` 값(태스크 5). 받는 쪽 넷(`decisions._back`, `merge_queue._transition`, `sessionlist.handle_launch`,
# `issues.handle_log`)이 `back_loc` 하나로 흐름 화면을 돌려준다 — 값은 이 고정 글자 하나만 받는다(오픈 리다이렉트 없음).
# `now` 는 지금 화면(`/`) — 판 1, 이슈 #1214
BACK = "flow"
BACK_LOC = "/issues"
NOW_BACK = "now"
# 「다음 할 일」 머지 실패 행의 재시도·내리기(이슈 #1327 B9) — 지금 화면으로 돌아가 토스트 한 줄을 띄운다
NOW_RETRY_BACK = "now-retry"
NOW_DISMISS_BACK = "now-dismiss"
# 지금 화면 결정 판의 「제안대로」(`decisions.handle_accept_proposals`)가 받지 않은 결정이 있을 때 돌아갈 곳(리뷰 I2) — 경로는
# `/` 그대로라 엔진(web/swipe.js `backHere`)이 「돌아왔다」로 보고, 표식 `nx=refused` 로 거절을 가른다. `back` 값이 아니다
NOW_REFUSED_LOC = "/?nx=refused"
# 같은 것의 이슈 화면 판(이슈 #2344 판 4 — 패널의 결정 판이 `back=flow` 로 보낸다). 경로 `/issues` 에 쿼리가 `q`·`nx` 뿐이면
# 콘솔이 차례별 보기를 그린다(`console.py` `/issues` 갈래)
FLOW_REFUSED_LOC = "/issues?nx=refused"
# 알림함 이슈별 묶음 머리의 같은 동작(이슈 #1327 2라운드) — 동작 뒤 알림함으로 돌아온다
NOTIF_BACK = "notif"
# 할 일 화면(`/todos`, 이슈 #2145)의 동작 뒤 돌아올 자리
TODOS_BACK = "todos"
_BACK_LOCS = {BACK: BACK_LOC, NOW_BACK: "/", NOW_RETRY_BACK: "/?nx=retry", NOW_DISMISS_BACK: "/?nx=dismiss",
              NOTIF_BACK: "/notifications", TODOS_BACK: "/todos"}


def back_loc(form, *, toast=True):
    """폼(`parse_qs` 꼴 dict)이나 글의 `back` 이 흐름이면 `/issues`, 지금 화면이면 `/`, 아니면 None — 부르는 쪽이
    제 기본 목적지로 간다. 포커스 복원(`scroll_keep.js`)은 같은 주소일 때만 돌므로 쿼리를 싣지 않는다 — 예외는 지금
    화면의 머지 실패 행 둘(토스트 표식 `nx` 하나, 고정 값)이다. `toast=False` 는 그 표식을 뗀 곳 — 동작이 거절된
    화면의 「돌아가기」가 쓴다(됐다는 토스트가 거짓말을 하면 안 된다)."""
    raw = (form.get("back") or [""])[0] if isinstance(form, dict) else form
    loc = _BACK_LOCS.get(raw)
    return loc.split("?nx=", 1)[0] if loc and not toast else loc


def _cell(name, state, word=None):
    return {"name": name, "state": state, "word": word or WORD[state]}


# ── 두 축 ───────────────────────────────────────────────────────────────────

def _phase_cells(phases):
    return [[p["name"], [s["state"] for s in p.get("steps") or []] or [p["state"]]] for p in phases]


def session_states(srow, *, mark=True):
    """세션 행 → 큰 단계 여섯의 칸 상태(이름, 상태). 마지막 근거 단계 앞의 `u` 는 건너뜀(`k`), 내 차례 행은
    `sessionlist.wait_bar` 와 같은 칸에 `w`(띄우기 기다림이면 `h`). 세션이 없으면 None.
    mark=False: 세션은 기다림이지만 행이 내 차례가 아니다(머지가 도는 끊긴 회차, 이슈 #1117) — 그 칸을 세우지 않는다."""
    if srow is None:
        return None
    phases = list(((srow.get("steps") or {}).get("phases")) or [])
    if not phases:
        return [(p, "u") for p in tracker.STEPS]
    seen = [i for i, p in enumerate(phases) if p["state"] != "u"]
    out = []
    for i, p in enumerate(phases):
        st = p["state"]
        if st == "u" and seen and i < seen[-1]:
            st = "k"
        out.append([p["name"], st])
    if srow.get("group") == "wait" and mark:
        cell = "h" if srow.get("kind") == "relaunch" else "w"
        for (name, cells), o in zip(sl.wait_bar(_phase_cells(phases)), out):
            if "w" in cells and o[1] != "w":
                o[1] = cell
    return [tuple(o) for o in out]


def slices_of(srow, *, has_req, mark=True):
    """다섯 조각(설계~리포트). 이슈 없는 세션은 「단계 모름」, 세션이 없으면 다섯 다 아직. 머지 요청이 생기면
    남은 아직은 건너뜀으로 접는다(접는 규칙 2)."""
    if srow is not None and srow.get("iid") is None:
        return [_cell(n, "g") for n in SESSION_PHASES]
    states = dict(session_states(srow, mark=mark) or ())
    out = []
    for n in SESSION_PHASES:
        st = states.get(n, "u")
        if st == "u" and has_req:
            st = "k"
        out.append(_cell(n, st))
    return out


def arcs_of(req):
    """네 호. 요청이 없으면 대기(요청 전)부터 아직. 칸이 없는 경우(이슈 없음, 요청 없이 닫힘)는 부르는 쪽이 None."""
    states = _ARCS.get((req or {}).get("state"), ("q", "u", "u", "u")) if req else ("q", "u", "u", "u")
    return [_cell(n, st, _ARC_WORD.get((n, st))) for n, st in zip(MERGE_STAGES, states)]


# ── 재료 접기 ───────────────────────────────────────────────────────────────

def _members(issue):
    return issue.get("_members") or [{"id": issue["id"], "state": issue.get("state"),
                                       "done_at": issue.get("done_at")}]


def _pick_session(srows):
    """사슬의 대표 세션 행 — 묶음 순서(나를 기다림 > 일하는 중 > 상태 모름 > 끝남), 같으면 늦게 시작한 회차."""
    if not srows:
        return None
    return min(srows, key=lambda r: (_GROUP_RANK.get(r.get("group"), 9), sl._neg(r.get("start") or "")))


def _now_phase(states):
    if not states:
        return ""
    hot = next((n for n, st in states if st in ("w", "h", "c")), "")
    if hot:
        return hot
    done = [n for n, st in states if st not in ("u", "k")]
    return done[-1] if done else ""


def _dur(m):
    return sl.dur_text(m) if m is not None else ""


def _join(*parts):
    return " · ".join(p for p in parts if p)


def _wait_text(srow):
    """내 차례 세션 글 — 「결정 답 기다림 5분」(세션 목록 상태 줄에서 「째」·「다음 회차 띄워야 함」을 뺀 꼴)."""
    return " ".join(p for p in (_WAIT_TEXT.get(srow.get("kind"), ""), _dur(srow.get("wait_min"))) if p)


def _work_text(srow):
    """일하는 중 세션 글 — 세션 목록 상태 줄에서 「째」와 「기다림」 덧말만 뺀다(글자 규칙 4)."""
    s = srow.get("status") or ""
    if srow.get("group") == "unknown":
        return "상태 모름"
    s = s.replace("하위 작업 기다림", "하위 작업")
    return _STILL.sub(r"\1", s)


def _ago(at, now):
    d = sl.kst(at)
    if d is None or now is None:
        return ""
    return sl.dur_text(max(0, int((now - d).total_seconds() // 60))) + " 전"


def _end_at(srow):
    """회차 끝 시각. 산 세션(턴 끝, R2)은 조용함 판정과 같은 잡 타임라인 마지막 줄 시각(`last_at`)이다 — 잡 updatedAt 은
    타임라인 없이도 갱신된다(리뷰 반영). 끝난 회차는 잡 state.json `updatedAt`(`job_at`), 없으면 세션 목록의 끝난 시각."""
    s = srow or {}
    if s.get("group") == "work" and s.get("last_at"):
        return s["last_at"]
    return s.get("job_at") or s.get("ended_at") or ""


def _spaced(word, age):
    """「세움 4일」 — 나이를 모르면 이름만(빈칸을 남기지 않는다)."""
    return f"{word} {age}" if age else word


def _end_min(srow, now):
    d = sl.kst(_end_at(srow))
    return None if d is None or now is None else max(0, int((now - d).total_seconds() // 60))


def _age(m):
    """세움·회차 끝 나이 — 하루 넘으면 날만(「세움 4일」), 하루 안이면 시간과 분. 모르면 빈 글."""
    if m is None:
        return ""
    return f"{m // 1440}일" if m >= 1440 else sl.dur_text(m)


def _current_reqs(reqs, round_start, closed):
    """머지 축을 정하는 요청 — 사슬의 최신 회차가 시작한 뒤(같은 시각 포함)에 만든 것과, 시각과 상관없이 아직 도는
    요청(`_ACTIVE`). 앞 구성원이 머지된 뒤 새 회차가 일하는 중이면 그 머지는 지난 일이라 축이 「대기」다(#1085·#1082 행이
    「완료 · 하위 작업」으로 보였다). 앞 구성원의 승인 대기·실행 중 요청은 지난 일이 아니다 — 거르면 「승인」이 사라진다.
    닫힌 대표는 걸러내지 않는다 — 머지 뒤 마무리 회차가 지난 머지를 지우면 안 된다. 시각을 못 읽으면 거르지 않는다."""
    start = sl.kst(round_start) if round_start else None
    if closed or start is None:
        return reqs
    return [r for r in reqs if r["state"] in _ACTIVE or (sl.kst(r.get("created")) or start) >= start]


def _open_fails(all_reqs, superseded):
    """사람이 다시 올려야 할 실패 — 해소 안 됐고(`superseded_fn`), 같은 (저장소, 브랜치, base)의 더 늦은 요청이 아직
    돌지 않는 것. 793 실패 뒤 796 이 도는 중이면 793 은 재시도 거리가 아니다(재시도가 같은 브랜치 요청을 하나 더 세운다)."""
    def key(r):
        return (merge_queue._repo_of(r), r.get("branch"), r.get("base"))
    live = {}
    for r in all_reqs:
        if r["state"] in _ACTIVE:
            live[key(r)] = max(live.get(key(r), 0), r["id"])
    return [r for r in all_reqs
            if r["state"] == "failed" and not superseded(r) and live.get(key(r), 0) <= r["id"]]


def _turn_is_mine(issue, last_user, viewer):
    """팀 모드의 「내 차례」 몫(팀 콘솔 P3, 이슈 #1157). 그 이슈의 마지막 세션을 시킨 사람(`last_user`)이나
    `owner_user` 가 보는 사람(`viewer`)이면 내 몫이다. 둘 다 없으면 모두에게 내 몫이다. 보는 사람을 모르는
    호출(개인 모드·시험)은 거르지 않는다."""
    if viewer is None:
        return True
    names = {u for u in (last_user, issue.get("owner_user")) if u is not None}
    return not names or viewer in names


def _perm_href(srow):
    """열린 권한 요청의 승인 화면 경로 — 요청이 없거나 주소를 모르면 빈 글(그때 행 동작은 「열기」다, 이슈 #20020)."""
    return ((srow or {}).get("perm") or {}).get("path") or ""


def _row_for_issue(issue, srow, reqs, dc, *, superseded, now, report_id, blockers, round_start=None,
                   dec_iid=None, branch=None, mine_turn=True, sess_pending=False):
    """이슈 행 하나. round_start: 사슬의 가장 늦은 회차 시작 시각. 닫힌 사슬은 모두 최근 끝남 후보이고, 몇 개를
    실을지는 `rows` 가 자른다(`DONE_CAP`).
    dec_iid: 열린 결정을 가진 사슬 구성원(가장 늦은 것) — 「답하기」가 그 이슈의 결정 카드로 간다.
    branch: 요청이 하나도 없는 사슬의 브랜치(`links.branch_of_issue` 의 커밋·폴더 근거, `collect` 가 모은다).
      요청이 있으면 사슬의 가장 늦은 요청이 브랜치다(`links.of_request` — 이슈 상세와 같은 규칙).
    sess_pending: 세션 목록 첫 수집 중(`sl.PENDING`) — 진행(`doing`) 사슬은 내 차례가 아니면 진행 중에 두고 꼬리만
      「세션 상태 받는 중」(판단 30). 대기로 떨어졌다 캐시가 오면 돌아오던 깜박임을 막는다.

    표시 이슈에 실린 사슬 갈래(`issue["_turn"]`, 이슈 #20018)는 답·승인·재시도·산 세션·도는 머지 **뒤**에 본다. 그 갈래가 행의
    자리와 글을 정했으면 행의 `turn` 이 그 값(`_turn_cell`)이고, 아니면 None 이다.

    `issue["_sess_new"]` — 세션 목록을 모은 뒤에 회차가 떴다(`attach_turns`). 묵은 목록의 지난 회차로 말하지 않고 그 이슈만 진행
    중에 「세션 상태 받는 중」으로 둔다.

    `issue["_recv"]` — 받은 요청이면 보낸 사람(`received`). 도는 것이 없으면 내 차례에 「받은 요청 · <보낸 사람>」으로 서고 행의 `recv` 가 그
    사람이다. 그때 사슬 갈래는 보지 않는다 — 남은 갈래는 보낸 사람이 본문에 붙여 온 장부의 말뿐이다."""
    recv = issue.get("_recv") or ""
    turn = {} if recv else issue.get("_turn") or {}
    tk = turn.get("kind") or ""
    sess_new = bool(issue.get("_sess_new"))
    all_reqs = sorted(reqs, key=lambda r: r["id"])
    members = _members(issue)
    rep_state = issue.get("_rep_state") or issue.get("state")
    closed = rep_state == "done"
    last_done = max((m.get("done_at") or "" for m in members), default="")
    reqs = _current_reqs(all_reqs, round_start, closed)
    latest = reqs[-1] if reqs else None
    # 해소 안 된 실패는 회차와 상관없이 센다 — 새 회차가 섰다고 사람이 다시 올려야 할 요청을 숨기지 않는다.
    # 뒤에 같은 브랜치 요청이 도는 실패는 뺀다(재시도 중복). 앞선 실패 수(빨간 숫자)는 그와 따로 센다
    open_fails = _open_fails(all_reqs, superseded)
    prior_fails = sum(1 for r in reqs[:-1] if r["state"] == "failed")
    lstate = (latest or {}).get("state", "")
    group = (srow or {}).get("group")
    kind = (srow or {}).get("kind", "")
    if sess_new and not (srow or {}).get("live") and (srow or {}).get("iid") == issue["id"]:
        group, kind = None, ""             # 새 회차가 이 회차를 이었다
    if group == "wait" and kind == "relaunch" and tk in (*TURN_RESV, "close"):
        # 예약·닫을 차례인 표시 이슈를 끊긴 회차(사슬의 다른 구성원이거나 10초 묵은 목록)로 다시 띄우게 하지 않는다 — 서버가
        # 거절한다. 진행 중인 다른 구성원의 끊김은 지금 화면에 제 행으로 선다(`_member_stalls`)
        group, kind = "ended", "done"
    live_sess = group in ("wait", "work", "unknown")

    # 끝난 모양(이슈 #1117, spec 1113 §4.1) — 세션 목록이 잡 state 로 가른 세 갈래를 빌린다. 끊긴 회차(relaunch)만
    # 「다시 띄우기」 거리다. 정상 종료(next)는 닫거나 다음 회차를 정할 회차, 세움(stopped)은 세운 쪽이 까닭을 안다
    relaunch = group == "wait" and kind == "relaunch"
    stopped = group == "ended" and kind == "stopped"
    round_done = group == "ended" and kind == "next"
    asked = stopped and (srow or {}).get("last_state") == "blocked"        # 사람을 기다리다 세워졌다
    end_min = _end_min(srow, now) if (stopped or round_done) else None
    fresh = end_min is not None and end_min <= ROUND_DONE_MIN
    merging = lstate in ("approved", "running")

    # 묶음(§5.4 판단 1, spec 1113 §4.1 구획 규칙 — 먼저 맞는 줄이 이긴다) — 내 차례 > 진행 중 > 최근 끝남 > 대기.
    # 끝난 회차는 산 세션이 아니라 열린 결정이 그대로 답할 거리다. 승인됐거나 도는 머지는 끊긴 회차도 이긴다 —
    # 머지가 끝나면 닫을 일이라 지금 다시 띄울 까닭이 없다(옛 판정은 멈춘 회차가 이겨 「띄우기」를 냈다)
    answer = dc > 0 and (not live_sess or relaunch)
    # 팀 모드면 무리 판정 뒤에 「내 몫인가」를 더한다 — 남의 몫이면 `me` 대신 그다음(`run` 이하) 판정을 탄다
    asks = (group == "wait" and not relaunch) or answer or lstate == "waiting" or bool(open_fails) or asked
    me = mine_turn and (asks or (relaunch and not merging))
    # 턴이 끝난 산 세션(R2)도 진행 중이다 — 세션이 살아 있으면 끝난 일이 아니고(`sessguard` 상 다음 회차도 못 띄운다),
    # 닫힌 이슈도 같다(이슈 #2417 판단 7). 되돌리려면 `not closed` 를 더한다
    run = group in ("work", "unknown") or merging
    pending = not me and not run and (sess_new or (sess_pending and rep_state == "doing" and tk not in TURN_RESV))
    turned = tk in TURN_ME and not run and not (mine_turn and asks)      # 사슬 갈래가 이 행의 글을 정한다
    manual = tk == "held" and turn.get("word") == chain_state.MANUAL_WORD      # 사람이 띄울 판 — 막 끝난 회차라도 대기에 선다(설계 3절)
    if me:
        bucket = "me"
    elif run or pending:
        bucket = "run"
    elif (turned or recv) and mine_turn:
        bucket = "me"
    elif tk in TURN_RESV:
        bucket = "resv"
    elif closed or (round_done and fresh and not manual):
        bucket = "done"
    else:
        bucket = "wait"
    layer = ("closed" if closed else "round") if bucket == "done" else ""
    recv = recv if bucket == "me" and not me else ""       # 답·승인·재시도가 먼저 걸린 행은 그 일의 글이다

    slices = slices_of(srow, has_req=latest is not None, mark=bucket == "me")
    arcs = None if (closed and latest is None) else arcs_of(latest)
    latest_fail = lstate == "failed" and not superseded(latest)
    center = "f" if latest_fail else "w" if bucket == "me" else "ok" if lstate == "merged" else ""

    # 지금 단계 이름(상태 글 앞머리 — 폰의 유일한 이름표)
    states = session_states(srow, mark=bucket == "me")
    phase = _now_phase(states)
    if lstate in _ACTIVE or latest_fail:
        step = _MERGE_NOW[lstate]
    elif live_sess and phase:
        step = phase
    elif open_fails:
        step = "진행"                      # 앞선 요청이 게이트에서 깨진 채 남았다(접는 규칙 3)
    elif lstate == "merged":
        step = "완료"
    else:
        step = phase or ("끝남" if closed else "대기")

    # 행 동작 하나(§5.4 판단 2)와 상태 글
    rid = (latest or {}).get("id")
    act, rest = None, ""
    if bucket == "me":
        # 사람 일이 여럿이면 다시 띄우기가 맨 뒤다 — 끊긴 회차보다 답, 승인, 재시도가 먼저다(오래 끊긴 회차 접이에
        # 그런 행이 숨으면 안 된다). 질문 카드·물음·글 승인은 그 세션을 여는 자리로 간다(reply), 권한 요청은 승인 화면이다(perm)
        if group == "wait" and not relaunch:
            rest = _wait_text(srow)
            act = {"decision": "answer", "blocked": "open"}.get(kind, "reply")
            if kind == "perm" and _perm_href(srow):
                act = "perm"
        elif asked:
            # 물음으로 끝난 턴을 세웠다 — 터미널에 붙으면 끝난 대화도 다시 열려 답한다(spec 1113 §4.2)
            rest, act = _spaced("물음 · 세움", _age(end_min)), "reply"
        elif answer:
            rest, act = f"결정 {dc}건 답 기다림", "answer"
        elif lstate == "waiting":
            rest, act = "승인 대기", "approve"
        elif open_fails:
            rid = open_fails[-1]["id"]
            rest, act = ("실패" if latest_fail else f"실패한 요청 #{rid}"), "retry"
        elif recv:
            act = "launch"                 # 상세의 띄우기 자리로 간다 — 글과 그림을 보고 정한다
        elif turned:
            act = ("open" if closing(tk, (turn.get("broken") or {}).get("code")) else
                   "relaunch" if relaunch else "launch")
        else:
            rest, act = _wait_text(srow), "relaunch"
    elif bucket == "resv":
        act = "open"                       # 띄우기는 이슈에서 — `/sessions/launch` 는 예약 이슈를 받지 않는다
    elif pending:
        act = "open"
    elif bucket == "run":
        if live_sess and not relaunch:           # 끊긴 회차는 붙을 세션이 없다 — 도는 머지의 로그다
            rest, act = _work_text(srow), "terminal"
        else:
            rest, act = ("자동 차례" if lstate == "approved" else "게이트 도는 중"), "log"
    elif bucket == "wait":
        tags = [t for t in (issue.get("tags") or "").split(",") if t]
        tag = next((t for t in tags if t in _TAG_WORD), "")
        if blockers:
            rest = f"선행 #{blockers[0]} 기다림"
        elif tag:
            rest = _TAG_WORD[tag]
        elif rep_state == "hold":
            rest = "보류"
        elif stopped:
            rest = _spaced("세움", _age(end_min))
        elif round_done:
            rest = _spaced("회차 끝", _age(end_min))    # 7일이 지난 회차 끝(창 밖이라 「N일」), 시각 모르면 이름만
        act = "launch"
    else:
        act = "report" if report_id else "open"
    status = step if (not rest or rest == step) else f"{step} · {rest}"
    if pending:
        status = SESS_PENDING_TEXT
    set_turn = bucket == "resv" or (turned and bucket in ("me", "wait"))
    paused = bucket == "wait" and tk == "held" and (manual or bool(turn.get("short")))      # 「사람이 띄울 판」·「보류 · 12-09 예약 멈춤」
    if set_turn or paused:
        status = chain_state.row_text(turn)               # 앞머리 단계 이름 없이 — 글은 `chain_state` 한 곳이다
    # 회차가 보통으로 끝난 이슈는 행도 「띄울 차례 · N회차 끝남」이라 한다(결정 20018.5) — 상세와 지금 화면이 그렇게 부르는 것과 같은
    # 판정이다. 잡 폴더가 지워진 회차를 세션 목록은 끊김으로 세지만 사슬 판정이 끊김이 아니면 끊김이라 하지 않는다
    ended = (chain_state.row_text(turn) if turn.get("ran") and chain_state.round_ended(turn)
             and (not live_sess or relaunch) else "")
    round_said = bool(ended) and ((bucket == "me" and act == "relaunch") or layer == "round"
                                  or (bucket == "wait" and rest.startswith(("회차 끝", "세움"))))
    if round_said and layer != "round":
        status = _join(ended, _age(end_min) if bucket == "wait" else "")
    if recv:
        status = _join(RECV_WORD, recv)

    # 「지금」 갈래(이슈 #1214, spec 1213 §3.1 — 먼저 맞는 줄이 이긴다). 멈춤은 사슬 대표 상태가 아니라 **표시 이슈 자신의
    # state** 로 잰다 — 판 사슬(진행 판 뒤 대기 판들)은 대표 상태가 대기라 대표로 재면 진행 판이 멈춤에서 샌다(계획 D2).
    # 머지 축이 살아 있는 이슈는 머지 큐가 움직이는 중이라 멈춤이 아니다(D3)
    own_state = issue.get("state")
    itags = [t for t in (issue.get("tags") or "").split(",") if t]
    own_round = bool(srow) and srow.get("iid") == issue["id"]
    # 진행인데 아무도 안 도는 이슈의 멈춤 — 팀 모드는 보는 사람 몫만(`mine_turn` — 「내 차례」와 같은 규칙). 개인 모드는 늘
    # 참이다(머지 전 리뷰 Important 1). 꺼진 상시 비서는 멈춤이 아니다 — 글을 보내면 깨어나고 새벽 교체가 새 세대를 띄운다(이슈 #20111)
    idle_doing = (mine_turn and own_state == "doing" and secretary_ledger.TAG not in itags and not any(t.startswith("wait:") for t in itags)
                  and lstate not in _ACTIVE and not live_sess and not sess_new)
    if turned and bucket == "me":
        # 회차로 한 번에 띄우는 것은 표시 이슈 자신의 회차일 때만 — 다른 구성원의 회차면 이슈 상세에서 띄운다
        now_k = "stall"
        stall = ("none" if tk == "close" or not own_round
                 else "cut" if relaunch else "next" if round_done else "stopped" if stopped else "none")
    elif bucket == "resv":
        now_k, stall = "resv", ""
    elif bucket == "me" and act in ("answer", "reply", "open", "perm"):
        now_k, stall = "ask", ""
    elif group in ("work", "unknown"):                   # 산 세션(턴 끝 조용함 포함)
        now_k, stall = "run", ""
    elif bucket == "me" and act == "relaunch":
        now_k, stall = "stall", "cut"
    elif idle_doing:
        now_k = "stall"
        stall = "next" if round_done else "stopped" if stopped else "cut" if relaunch else "none"
    else:
        now_k, stall = "", ""
    if layer == "closed":
        # 정렬(닫힌 시각이 늦은 순)과 같은 시각을 쓴다 — 머지 나이를 쓰면 「머지됨 15일 전」이 오늘 닫힌 행 사이에 낀다
        status = _join("닫힘", _ago(last_done, now))
    elif layer == "round":
        # 회차 끝 시각(잡 updatedAt — 정렬과 같다)과 세션이 남긴 상태 한 줄(spec 1113 §4.4)
        status = _join(ended or "회차 끝", _ago(_end_at(srow), now), (srow or {}).get("detail") or "")

    bg = (srow or {}).get("bg") or ""
    action = {"kind": act, "label": ACTION_LABEL[act], "iid": issue["id"], "bg": bg,
              "rid": rid if act in ("approve", "retry", "log") else None,
              "report": report_id[0] if act == "report" else None,
              # 리포트 주소는 그 리포트를 가진 구성원 이슈 아래다(`/issues/<그 이슈>/report/<id>` — 이슈 경계 검사)
              "report_iid": report_id[1] if act == "report" else None,
              # 열린 결정이 사슬의 다른 구성원에 있으면 「답하기」는 그 이슈 상세의 결정 카드로 간다. 권한 요청에 밀린 결정도 싣는다
              "dec_iid": (dec_iid or issue["id"]) if act == "answer" or (act == "perm" and dc) else None,
              "href": _perm_href(srow) if act == "perm" else ""}
    return {"key": f"issue-{issue['id']}", "iid": issue["id"], "title": issue.get("title") or "",
            "free": False, "root_id": issue.get("_root_id") or issue["id"], "state": rep_state,
            "ended_word": chain_state.LAUNCH_WORD if ended else "",   # 패널의 상태 칩 — 상세의 칩(`issues._turn_of`)과 같은 낱말
            "round_said": round_said,                         # 상태 글이 「띄울 차례 · N회차 끝남」으로 시작한다
            "done_at": last_done if closed else "",           # 닫힘 층 정렬(늦게 닫힌 순) — 구성원 닫힌 시각 최댓값
            # 최근 끝남의 층(round 회차 끝 · closed 닫힘, 다른 구획은 "")과 회차 끝 층 정렬 시각(잡 updatedAt)
            "layer": layer, "end_at": _end_at(srow) if layer == "round" else "",
            # ⋯ 메뉴 「다음 회차 띄우기」의 회차 bg — 회차 끝 행(최근 끝남 위층·대기의 7일 지난 회차 끝)이고 산 세션이
            # 아닐 때만(`/sessions/launch` 가 받는 정상 종료 회차). 그 밖은 None
            "next_bg": (((srow or {}).get("bg") or "")[:8] or None)
            if round_done and (layer == "round" or bucket == "wait" or (bucket == "me" and stall == "next")) else None,
            "bucket": bucket, "slices": slices, "arcs": arcs,
            "arcs_none": "" if arcs is not None else NO_MERGE_CLOSED,
            "center": center, "prior_fails": prior_fails, "req_n": len(all_reqs),
            "req": ({k: latest.get(k) for k in ("id", "state", "repo", "branch", "created", "updated")} if latest else None),
            # 브랜치 바로가기(이슈 #1119, spec 1113 §4.7)의 재료 — `links.BranchOf` 또는 None. 묶음은 `build` 가 단다
            "branch": links.of_request(all_reqs[-1]) if all_reqs else branch,
            "fail_rid": open_fails[-1]["id"] if open_fails else None, "decisions": dc,
            "step": step, "status": status, "hot": bucket == "me", "action": action,
            "session": _sess(srow), "kind": kind,
            # 큰 단계 → 첫 근거 시각(`sessionsteps` 조립의 evidence) — 상세 패널의 큰 아홉 칸이 단다
            "evidence": dict(((srow or {}).get("steps") or {}).get("evidence") or {}),
            # 행 메뉴(`issues._row_menu`)가 읽는 표시 이슈 자신의 값 — 상태 전이는 표시 행 자신이 대상이다
            "issue": {k: issue.get(k) for k in ("id", "state", "archived_until", "pinned", "_pinned")},
            # 오래 끊긴 회차 접이에는 다시 띄우기만 든다 — 답, 승인, 재시도가 걸린 행은 접지 않는다
            # 사슬 판정이 끊김이라고 한 것도 접지 않는다 — 접혀서 잊힌 것이 이 갈래를 만든 까닭이다(이슈 #20018)
            "old_relaunch": act == "relaunch" and not turned and (srow.get("wait_min") or 0) > sl.OLD_RELAUNCH_MIN,
            "turn": _turn_cell(turn, issue, srow if own_round else None) if set_turn else None,
            "recv": recv,                          # 받은 요청을 보낸 사람 — 폰은 이 이름을 안 보인다(`flow_view.tail`)
            # 사슬 갈래만으로 멈춤에 선 행(끊긴 회차도 세션 없는 진행도 아니다) — 안 본 리포트가 먼저다(`next_action.decide`)
            "stall_late": now_k == "stall" and turned and not relaunch and not idle_doing,
            # 보통으로 끝난 회차 수 — 이 멈춤은 「띄울 차례 · N회차 끝남」이라 부른다(결정 20018.5). 안 돈 이슈는 0. 끊겼는지는
            # 사슬 판정만 본다(상세와 같다) — 잡 폴더가 지워진 회차를 세션 목록은 끊김으로 세지만 여기서는 끊김이라고 하지 않는다
            "ran": (turn.get("ran") or 0) if now_k == "stall" and tk == "idle" else 0,
            # 이 이슈가 한 번이라도 돌았나 — 멈춤 행의 「다시 띄우기」와 「띄우기」를 가른다. 사슬의 다른 구성원이 돈 것은 아니다
            "rerun": own_round or bool(turn.get("ran")) or (turn.get("broken") or {}).get("code") == "B3",
            "manual": manual,                      # 사람이 띄울 판 — 지금 화면도 「멈춤」이라고 하지 않는다
            # 물음으로 세운 회차는 세운 뒤 지난 시간이 기다린 시간이다 — 내 차례 안에서 오래 기다린 순에 선다
            "wait_min": end_min if asked else (srow or {}).get("wait_min"), "cost": (srow or {}).get("cost") or "",
            "run": (srow or {}).get("run") or "",
            # 「지금」 갈래(이슈 #1214) — 카드 가르기(now)·멈춤 모양(stall)과 지금 화면 행이 그리는 칸
            "now": now_k, "stall": stall, "n": (srow or {}).get("n"), "gen": (srow or {}).get("gen"),
            "sstatus": (srow or {}).get("status") or "",
            "last_at": _end_at(srow) or (srow or {}).get("start") or "",
            "member_ids": [m["id"] for m in members], "bg8": ((srow or {}).get("bg") or "")[:8],
            "pending": pending, **_done_defaults()}


def _turn_cell(turn, issue, srow):
    """행의 `turn` 칸 — 갈래, 끊김 코드, 낱말과 짧은 까닭, 사건 예약의 꼬리표, 시각. 시각은 예약이면 그 날짜(사건을 기다리는 예약은 ""), 나머지는 언제부터 내
    차례였나다 — 끊긴 시각, 지난 예약의 날짜, 닫을 차례는 마지막 회차 끝(없으면 이슈 마지막 변경)."""
    k, b, resv = turn["kind"], turn.get("broken") or {}, turn.get("resv")
    if k in ("resv", "past"):
        at = resv.at if k == "resv" else f"{resv.at}T{reserve.WAKE_AT}:00"
    elif k == "wait":
        at = ""
    else:
        ended = _end_at(srow) if k == "close" or b.get("code") == "B3" else ""      # B3 의 시각은 회차 시작이다
        at = ended or b.get("at") or issue.get("updated") or ""
    return {"kind": k, "code": (b.get("code") or "") if k == "broken" else "", "word": turn["word"],
            "short": turn.get("short") or "", "tag": (turn.get("wait") or {}).get("tag") or "", "at": at,
            "ids": chain_state.ref_ids(turn)}            # 글이 가리키는 이슈 — 화면이 이 번호만 링크한다(#20094)


# 끝난 행 사실 칸(이슈 #2417)의 기본값 — 모든 행이 같은 열쇠를 갖는다. 값은 `rows` 가 재료(`ffacts`·`followups`)로 채운다
def _done_defaults():
    return {"verdict": "", "old": False, "fups": [], "fu_open": 0, "fu_missing": False, "rep_n": None,
            "rep_last": None, "rep_title": "", "files_n": 0, "sess_n": 0, "mine": "", "talk_href": "",
            "team": False, "exc": False}


def _sess(srow):
    if srow is None:
        return None
    # detail: 세션이 남긴 상태 한 줄 — 「다음 할 일」의 막힘 행이 물은 말 줄로 쓴다(이슈 #1327 결정 30). perm: 열린 권한 요청
    # stop: 화면에서 끌 수 있는 이슈 없는 백그라운드 세션(이슈 #20052)
    return {k: srow.get(k) for k in ("key", "bg", "sid", "n", "group", "kind", "live", "start", "ended_at", "detail", "perm", "stop")}


def _free_row(srow, now=None):
    """이슈 없는 산 세션 — 단계 모름 다섯 조각, 머지 축 없음. 일을 마치고 쉬는 것(`rest`, 이슈 #20052)은 최근 끝남에 「끝남 · 언제 ·
    세션이 남긴 상태」로 서고 「지금」의 돌고 있음에는 안 든다. 판정(`verdict`)은 없다 — 이슈의 뒷일이 아니라 층 뒤에 선다."""
    me = srow.get("group") == "wait"
    kind = srow.get("kind", "")
    rest = kind == "rest"
    end = (srow.get("ended_at") or "") if rest else ""
    if rest:
        status = _join("끝남", _ago(end, now), srow.get("detail") or "")
    elif me:
        status = _join("단계 모름", _wait_text(srow))
    else:
        status = _join("단계 모름", _work_text(srow))
    bg = srow.get("bg") or ""
    act = "terminal" if not me else "perm" if _perm_href(srow) else "reply"
    return {"key": "bg-" + bg[:8], "iid": None, "title": srow.get("title") or bg[:8], "free": True,
            "root_id": None, "state": "", "done_at": end, "bucket": "me" if me else "done" if rest else "run",
            "slices": [_cell(n, "d", "세션 끝남") for n in SESSION_PHASES] if rest else slices_of(srow, has_req=False), "arcs": None, "arcs_none": NO_MERGE_FREE,
            "center": "w" if me else "", "prior_fails": 0, "req_n": 0, "req": None, "fail_rid": None,
            "decisions": 0, "step": "끝남" if rest else "단계 모름", "status": status, "hot": me,
            # 내 차례(물음에 걸린 산 세션)면 이슈 행처럼 「답하기」(독립 확인 지적), 권한 요청이면 승인 화면
            "action": {"kind": act, "label": ACTION_LABEL[act], "iid": None, "bg": bg, "href": _perm_href(srow),
                       "rid": None, "report": None, "report_iid": None, "dec_iid": None},
            "session": _sess(srow), "kind": kind, "issue": None, "old_relaunch": False, "evidence": {},
            "layer": "", "end_at": "", "next_bg": None, "branch": None,
            "wait_min": srow.get("wait_min"), "cost": srow.get("cost") or "", "run": srow.get("run") or "",
            # 「지금」 갈래(이슈 #1214) — 이슈 없는 산 세션은 물음이면 답 기다림, 그 밖은 돌고 있음
            "now": "ask" if me else "" if rest else "run", "stall": "", "n": srow.get("n"), "gen": srow.get("gen"),
            "sstatus": srow.get("status") or "", "last_at": _end_at(srow) or srow.get("start") or "",
            "member_ids": [], "bg8": bg[:8], "pending": False, "turn": None, "stall_late": False, "ran": 0, **_done_defaults()}


def _mins(at, now):
    d = sl.kst(at)
    return None if d is None or now is None else max(0, int((now - d).total_seconds() // 60))


def _sort_key(r, order, now):
    """묶음 안 순서. 내 차례: 답할 것이 오래 기다린 순, 그 뒤 다시 띄울 것·닫을 것이 최근 멈춘 순(세션 목록과 같다).
    예약: 이른 날짜 순, 같은 날은 번호 순, 사건을 기다리는 예약은 그 뒤. 진행 중·대기: `/issues` 정렬(순위). 최근 끝남: 늦게
    닫힌 순. 이슈 없는 행은 묶음 끝."""
    pos = order.get(r["iid"], len(order)) if r["iid"] is not None else len(order) + 1
    if r["bucket"] == "me":
        w = r["wait_min"] or 0
        if r["turn"]:
            m = _mins(r["turn"]["at"], now)
            return (1, m if m is not None else float("inf"), pos)
        return (1, w, pos) if r["action"]["kind"] == "relaunch" else (0, -w, pos)
    if r["bucket"] == "resv":
        return (0, r["turn"]["at"] or "~", r["iid"])
    if r["bucket"] == "done":
        # 판정 층 차례(띄울 차례 → 후속 확인 → 끝, 이슈 #2417), 층 안에서 7일 넘은 것(접이)은 뒤, 끝난 시각이 늦은 순
        # (회차 끝은 잡 updatedAt, 닫힌 행은 닫힌 시각). 재료 없는 호출은 회차 끝이 launch·닫힘이 end 라 옛 두 층 차례와 같다
        at = r.get("end_at") if r.get("layer") == "round" else r.get("done_at")
        return (_VERDICT_RANK.get(r.get("verdict"), len(VERDICTS)), bool(r.get("old")), sl._neg(at or ""), pos)
    return (0, 0, pos)


# ── 끝난 행 판정(이슈 #2417) ────────────────────────────────────────────────

def followup_word(fid, via, fact, row, *, blockers=(), sess_pending=False):
    """후속 하나의 낱말(판단 16, 5.1 표) — `{id, title, state, via, word, tone, give, k}`. 순수. 먼저 맞는 줄이 이긴다.
    fact: `donefacts.facts` 의 그 후속 사실(없으면 빈 dict). row: 그 후속을 담은 흐름 행(그 id 가 행 이슈이거나 사슬
    구성원인 행 — 예외 행·이슈 없는 행은 담지 않는다), 없으면 None(보관·목록 상한 밖). tone ∈ warn·acc·mute,
    give ∈ launch·check·end(판정에 주는 것), k 는 `FU_RANK` 열쇠."""
    fact = fact or {}
    row = row or {}
    state = fact.get("state") or ""
    title = fact.get("title") or (row.get("title") if row.get("iid") == fid else "") or ""

    def out(word, tone, give, k):
        return {"id": fid, "title": title, "state": state, "via": via, "word": word, "tone": tone, "give": give,
                "k": k}
    if state == "done":
        return out("닫힘", "mute", "end", "done")
    t = row.get("turn") if row.get("iid") == fid else None      # 행의 갈래는 표시 이슈 것이라 다른 구성원에는 안 쓴다
    if t and t["kind"] in TURN_RESV:
        return out(t["word"], "acc", "check", "wait_reason")     # 관제소가 띄운다 — 사람은 쫓아가 보기만
    if t and closing(t["kind"], t["code"]):
        return out(t["word"], "warn", "check", "me")
    if t:
        return out(t["word"], "warn", "launch", "wait_launch")
    if state == "hold":
        return out("보류", "mute", "end", "hold")
    if sess_pending and state == "doing":
        return out("진행 중", "acc", "check", "run")        # 캐시 없이는 진행 중·내 차례를 못 가른다(판단 30)
    bucket = row.get("bucket")
    if bucket == "me":
        st = row.get("status") or ""
        return out(_join("내 차례", st.split(" · ", 1)[1] if " · " in st else ""), "warn", "check", "me")
    if bucket == "run":
        return out("진행 중", "acc", "check", "run")
    if bucket == "done" and row.get("layer") == "round":
        return out("회차 끝", "warn", "launch", "round")     # 열린 이슈의 산 세션 없는 회차 끝(판단 17과 같은 뜻)
    tags = [t for t in (fact.get("tags") or "").split(",") if t]
    tag = next((t for t in tags if t in _TAG_WORD), "")
    if blockers:
        return out(f"대기 · 선행 #{blockers[0]} 기다림", "mute", "check", "wait_reason")
    if tag:
        return out(f"대기 · {_TAG_WORD[tag]}", "mute", "check", "wait_reason")
    if tracker.NO_LAUNCH_TAG in tags or not fact.get("sess_n"):
        return out("대기 · 띄운 적 없음", "warn", "launch", "wait_launch")
    return out("대기 · 세션 없음", "warn", "launch", "wait_launch")


def verdict_of(fups, *, round_end, team):
    """최근 끝남 행의 판정(판단 17) — "launch"|"check"|"end". 순수. 팀 이슈는 회차 끝 규칙만(판단 34). 산 세션 없는 회차
    끝은 launch. 그 밖은 후속 낱말에서만 — 띄워야 할 것이 하나라도 있으면 launch, 볼 것이 있으면 check, 아니면 end.
    이슈 자신의 태그·닫힘 종류·#2415 단계는 안 든다."""
    if team:
        return "launch" if round_end else "end"
    if round_end:
        return "launch"
    gives = {f["give"] for f in fups}
    return min(gives, key=_GIVE_RANK.get) if gives else "end"


def exception_ids(members, tree, *, rep_id, today):
    """사슬 접기 예외(판단 13) — 열린 후속이 남아 제 행으로 최근 끝남에 설 닫힌 구성원 id(오름차순). 순수.
    사슬 구성원 가운데 state 가 open·doing 이고 보관 중이 아닌 것마다 부모를 거슬러 처음 만나는 `done` 구성원을 모은다
    (여러 단 A 닫힘 → B 닫힘 → C 열림이면 B 만). 대표(`rep_id`)와 보관 중인 것은 뺀다. 본 id 를 기억해 순환에서도 끝난다.
    tree: `donefacts.tree` — id → (parent_id, archived_until)."""
    state = {m["id"]: m.get("state") for m in members}

    def parent(i):
        return (tree.get(i) or (None, ""))[0]

    def parked(i):
        return ((tree.get(i) or (None, ""))[1] or "") > today
    out = set()
    for m in members:
        if m.get("state") not in ("open", "doing") or parked(m["id"]):
            continue
        seen, cur = {m["id"]}, parent(m["id"])
        while cur is not None and cur not in seen and cur in state:
            seen.add(cur)
            if state[cur] == "done":
                if cur != rep_id and not parked(cur):
                    out.add(cur)
                break
            cur = parent(cur)
    return sorted(out)


def _older(at, now):
    d = sl.kst(at) if at else None
    return d is not None and now is not None and (now - d).total_seconds() / 60 > ROUND_DONE_MIN


def talk_href(iid, sid8=""):
    """이슈 대화 면 주소(접두 없음) — sid8 이 있으면 그 회차 자리 `#s-<sid8>` 까지(판단 25, `talklist.href` 와 같은 규칙).
    끝난 행 사실 칸과 메뉴 시트 「이어 가는 대화」(`flow_view.talk_top`)가 같이 쓴다."""
    return f"/issues/{int(iid)}/talk" + (f"#s-{sid8}" if sid8 else "")


def _attach_done(out, *, ffacts, followups, team, blockers, sess_pending, now):
    """행마다 끝난 행 사실 칸을 채우고 최근 끝남 행에 판정·접이 표식을 단다(정렬·자르기 앞). 담긴 행 지도는 예외 행·이슈
    없는 행을 빼고 짓는다 — 사슬 행이 먼저라 같은 id 의 멈춤 행(지금 화면)보다 사슬 행이 이긴다."""
    holder = {}
    for r in out:
        if not r["free"] and not r.get("exc"):
            for m in r["member_ids"]:
                holder.setdefault(m, r)
            if r["turn"]:
                holder[r["iid"]] = r       # 뒤 구성원이 제 차례로 선 행(`_member_stalls`) — 그 이슈 말은 이 행이 안다
    for r in out:
        iid = r["iid"]
        if iid is None:
            continue
        f = ffacts.get(iid)
        team_row = iid in team
        r["team"] = team_row
        if f is not None:
            r.update(sess_n=f["sess_n"], mine=f["mine"], files_n=f["files_n"], rep_last=f["rep_last"],
                     rep_title=f["rep_title"])
        r["rep_n"] = None if team_row else (f["rep_n"] if f is not None else 0)
        r["talk_href"] = talk_href(iid, (f or {}).get("sid8") or "")
        if not team_row:
            fups = [followup_word(fid, via, ffacts.get(fid), holder.get(fid), blockers=blockers.get(fid, ()),
                                  sess_pending=sess_pending) for fid, via in followups.get(iid, ())]
            fups.sort(key=lambda x: (FU_RANK[x["k"]], x["id"]))
            r["fups"] = fups
            r["fu_open"] = sum(1 for x in fups if x["state"] in ("open", "doing"))
        if r["bucket"] != "done":
            continue
        r["verdict"] = verdict_of(r["fups"], round_end=r.get("layer") == "round", team=team_row)
        if r.get("layer") == "closed":
            r["fu_missing"] = not team_row and not r["fups"] and (f or {}).get("end_kind") == "인계"
            r["old"] = r["verdict"] in ("launch", "check") and _older(r.get("done_at"), now)


def rows(issues, sess_rows, merges, dcounts, *, today, now, reports=None, blockers=None, branches=None,
         viewer=None, sess_users=None, member_issues=None, pending=None, exceptions=None, followups=None, ffacts=None,
         team=None, sess_pending=False):
    """재료 → 작업 흐름 행 목록(묶음 순, 묶음 안 정렬까지). 순수 함수.

    issues: `collapse_chains` 를 거친 사슬 대표 행(정렬 그대로). `_members`(사슬 구성원 [{id, state, done_at}])가
      있으면 세션과 요청을 구성원 id 로 붙인다 — 없으면 행 자신만.
    sess_rows: `sessionlist.list_rows_with_hidden` 행. merges: `tracker.merge_reqs` **전체**(해소 판정이 전체 행을 본다).
    dcounts: 이슈 id → 열린 결정 수. today: `YYYY-MM-DD`(쓰지 않는다 — 최근 끝남은 날짜로 자르지 않는다, 이슈 #1116.
      재료 dict 를 그대로 받으려고 남긴다). now: 지역 시각 datetime(「N분 전」).
    reports: 이슈 id → 최신 리포트 id. blockers: 이슈 id → 미완 선행 id 목록.
    branches: 요청 없는 사슬 대표 id → `links.BranchOf`(이슈 #1119 — `collect` 의 `_branches`). 없으면 그 행은 바로가기가 없다.

    viewer: 보는 사람의 `user.id` — 팀 모드만 준다. 그 이슈의 마지막 세션을 시킨 사람(`sess_users`)이나 `owner_user`
      가 보는 사람인 행만 「내 차례」에 담고, 둘 다 없으면 모두에게 담는다. None(개인 모드)이면 거르지 않는다.
    sess_users: 이슈 id → `(마지막 세션 id, 그 세션을 시킨 사람)` (`last_session_users`). 사슬은 구성원 가운데 세션 id 가
      가장 큰 쪽이 마지막이다.

    member_issues: 사슬의 표시 이슈가 아닌 구성원 id → 이슈 행(`collect` 의 `_hidden_members`). 그 구성원이 멈춤 정의에 맞을 때 제
      id 의 멈춤 행을 더한다(`now="stall"`) — 사슬은 가장 작은 미완 id 를 보이므로 표시 이슈만 재면 뒤 구성원의 멈춤이 샌다
      (spec §2 「빠짐없이」, 머지 전 리뷰 Important 2). 끊김·지난 예약·닫을 차례인 열린 구성원은 두 화면 모두(이슈 #20018),
      세션 없는 진행 구성원은 지금 화면만 준다.

    pending: 이슈 id → 밀어 두지 않은 열린 결정 수(`open_decision_counts(pending_only=True)`). 주면 「답하기」 행의 열린 결정이
      모두 밀어 둔 것일 때 `deferred` 를 참으로 단다 — 차례별 행 꼬리 앞 낱말을 흐리게 칠 재료다(#2280 판단 87). None 이면 늘 거짓.

    끝난 행 재료(이슈 #2417 — `collect(done_facts=True)`·`one` 만 준다, 「지금」은 주지 않는다 · 판단 33):
    exceptions: 사슬 접기 예외 행의 이슈 dict 목록(`_members` 는 자기 하나). 사슬 행과 따로 짓는다 — 세션 없이, 요청·결정은
      자기 것만, `exc` 참. 최근 끝남에 서지 않는 예외 행(자기 결정·요청이 남은 닫힌 구성원)은 버린다 — 그 일은 사슬 행이 진다.
    followups: 행 이슈 id → [(후속 id, via)]. ffacts: 이슈 id → `donefacts.facts` 사실. team: 팀 번호대 id 집합.
    sess_pending: 세션 목록 첫 수집 중 — 진행 사슬은 진행 중에 「세션 상태 받는 중」(판단 30), doing 후속은 「진행 중」.

    최근 끝남의 끝(end) 판정 닫힌 행만 늦게 닫힌 `DONE_CAP` 개를 싣고, 실은 끝 행마다 잘린 수를 `closed_more` 에 단다(그림이
    「더 보기」를 그린다). 띄울 차례·후속 확인은 자르지 않는다 — 7일 넘은 닫힌 행은 `old` 로 층 끝 접이에 든다."""
    reports, blockers, branches = reports or {}, blockers or {}, branches or {}
    sess_users = sess_users or {}
    superseded = merge_queue.superseded_fn(merges)
    owner = {}
    for i in issues:
        for m in _members(i):
            owner[m["id"]] = i["id"]
    by_sess, by_req, frees = {}, {}, []
    for s in sess_rows:
        if s.get("iid") is None:
            if s.get("group") in ("wait", "work", "unknown") or s.get("kind") == "rest":
                frees.append(s)
            continue
        if s["iid"] in owner:
            by_sess.setdefault(owner[s["iid"]], []).append(s)
    for m in merges:
        if m.get("issue_id") in owner:
            by_req.setdefault(owner[m["issue_id"]], []).append(m)
    out = []
    for i in issues:
        ids = [m["id"] for m in _members(i)]
        mine = by_sess.get(i["id"]) or []
        last_user = max((sess_users[x] for x in ids if x in sess_users), default=(0, None))[1]
        r = _row_for_issue(i, _pick_session(mine), by_req.get(i["id"], []),
                           sum(dcounts.get(x, 0) for x in ids), superseded=superseded, now=now,
                           round_start=max((s.get("start") or "" for s in mine), default="") or None,
                           report_id=max(((reports[x], x) for x in ids if x in reports), default=None),
                           dec_iid=max((x for x in ids if dcounts.get(x, 0) > 0), default=None),
                           blockers=[b for x in ids for b in blockers.get(x, ()) if b not in ids],
                           branch=branches.get(i["id"]), mine_turn=_turn_is_mine(i, last_user, viewer),
                           sess_pending=sess_pending)
        r["deferred"] = (pending is not None and r["action"]["kind"] == "answer"
                         and not sum(pending.get(x, 0) for x in ids))
        # 고정(이슈 #20011) — 그리는 층(`flow_view.render_list`)이 맨 위 고정 구획으로 뽑는다. bucket 은 그대로다(지금 화면도
        # 이 행을 쓴다). 사슬은 구성원 any(`_pinned`), 차례는 고정 구성원 최솟값(`_pin_rank`). 사슬 행 밖(예외·이슈 없음·멈춤)엔
        # 키가 없다 — 읽는 쪽은 `r.get("pin")`
        r["pin"] = bool(i.get("_pinned") or i.get("pinned"))
        r["pin_rank"] = i.get("_pin_rank", i.get("pin_rank"))
        out.append(r)
        out += _member_stalls(i, r, member_issues or {}, mine, by_req.get(i["id"], []), dcounts, blockers, ids,
                              superseded=superseded, now=now, viewer=viewer, sess_users=sess_users)
    out += _exception_rows(exceptions or (), merges, dcounts, reports, blockers, pending, superseded=superseded,
                           now=now, viewer=viewer, sess_users=sess_users)
    out += [_free_row(s, now) for s in frees]
    _attach_done(out, ffacts=ffacts or {}, followups=followups or {}, team=team or set(), blockers=blockers,
                 sess_pending=sess_pending, now=now)
    order = {i["id"]: n for n, i in enumerate(issues)}
    rank = {b: n for n, (b, _l, _m) in enumerate(BUCKETS)}
    out.sort(key=lambda r: (rank[r["bucket"]],) + _sort_key(r, order, now))
    # 상한은 끝 판정 닫힌 행에만 건다 — 회차 끝·띄울 차례·후속 확인은 7일 안 전부라 닫힌 사슬이 많아도 밀려나지 않는다
    # (이슈 #1117 → #2417 판단 14)
    # 고정한 닫힌 이슈는 세지도 자르지도 않는다(이슈 #20011) — 고정 구획에 서는 행이라 늦게 닫힌 순 상한 밖이어도 남는다
    done = [r for r in out if r["bucket"] == "done" and r.get("layer") == "closed" and r.get("verdict") == "end"
            and not r.get("pin")]
    cut = {id(r) for r in done[DONE_CAP:]}
    for r in done[:DONE_CAP]:
        r["closed_more"] = len(cut)
    return [r for r in out if id(r) not in cut]


def _exception_rows(exceptions, merges, dcounts, reports, blockers, pending, *, superseded, now, viewer, sess_users):
    """사슬 접기 예외 행(판단 13) — 닫힌 구성원 하나를 제 행으로. 세션은 없고(사슬 행이 대표 세션을 진다), 요청·결정·
    리포트·선행은 자기 id 것만. 열쇠는 `issue-<id>` 그대로, `exc` 참. 최근 끝남이 아닌 행은 버린다."""
    out = []
    for e in exceptions:
        eid = e["id"]
        issue = dict(e, _members=[{"id": eid, "state": "done", "done_at": e.get("done_at")}], _rep_state="done")
        dc = dcounts.get(eid, 0)
        r = _row_for_issue(issue, None, [m for m in merges if m.get("issue_id") == eid], dc,
                           superseded=superseded, now=now,
                           report_id=(reports[eid], eid) if eid in reports else None,
                           dec_iid=eid if dc > 0 else None, blockers=[b for b in blockers.get(eid, ()) if b != eid],
                           mine_turn=_turn_is_mine(e, sess_users.get(eid, (0, None))[1], viewer))
        if r["bucket"] != "done":
            continue
        r["exc"] = True
        r["deferred"] = pending is not None and r["action"]["kind"] == "answer" and not pending.get(eid, 0)
        out.append(r)
    return out


def _member_stalls(chain, rep_row, member_issues, sess, reqs, dcounts, blockers, ids, *, superseded, now, viewer,
                   sess_users):
    """사슬의 표시 이슈가 아닌 구성원의 멈춤 행 — 구성원 자신의 세션·요청·결정으로 `_row_for_issue` 를 한 번 더
    재서 멈춤(`now="stall"`)과 받은 요청(`recv`)인 것만 낸다(정의가 둘로 갈리지 않게). 행 동작은 그 구성원 id 를 겨눈다."""
    out = []
    for m in _members(chain):
        mi = member_issues.get(m["id"])
        if m["id"] == chain["id"] or mi is None:
            continue
        msess = [s for s in sess if s.get("iid") == m["id"]]
        mrow = _row_for_issue(mi, _pick_session(msess), [q for q in reqs if q.get("issue_id") == m["id"]],
                              dcounts.get(m["id"], 0), superseded=superseded, now=now,
                              round_start=max((s.get("start") or "" for s in msess), default="") or None,
                              report_id=None, blockers=[b for b in blockers.get(m["id"], ()) if b not in ids],
                              mine_turn=_turn_is_mine(mi, sess_users.get(m["id"], (0, None))[1], viewer))
        if mrow["recv"]:
            out.append(mrow)               # 부모를 달아 사슬 뒤에 숨은 받은 요청도 제 행으로 선다(이슈 #20110)
            continue
        if mrow["now"] != "stall":
            continue
        if rep_row["now"] == "stall" and not rep_row["turn"] and mrow["bg8"] and mrow["bg8"] == rep_row["bg8"]:
            # 표시 행이 이미 그 회차로 멈춤에 섰다 — 같은 회차를 두 번 세우지 않는다. 표시 행이 제 갈래(닫을 차례 등)로 섰으면
            # 그 글은 이 회차를 말하지 않으니 거르지 않는다
            continue
        out.append(mrow)
    return out


# ── 재료 모으기 ─────────────────────────────────────────────────────────────

def mark_reserved(conn, issues, *, viewer=None, chain=True):
    """상태별 보기의 재료(이슈 #20018) — 이슈 dict 마다 `_turn` 을 싣고, 차례별 보기라면 예약 묶음에 설 것에 `_resv` 를 단다.
    갈래가 예약이어도 사슬의 다른 구성원이 돌거나 머지 중이거나 답을 기다리면 차례별은 예약에 세우지 않는다 — 같은 행 계산
    (`rows`)을 그 이슈 하나로 돌려 두 보기가 갈리지 않게 한다. 세션은 세션 목록 캐시에서 기다리지 않고 읽는다.

    chain: 사슬을 접은 목록인가. 상태로 거른 목록은 이슈마다 한 줄이라 False — 그 이슈 자신의 갈래로만 가른다. 사슬로 재면
    자식이 도는 예약 이슈가 「보류」 목록에 선다."""
    taken = sl.list_taken()
    (srows, notes, _hidden), stale = sl._assembled(False, None, wait=False)
    state, now = sl.list_state(stale), dt.datetime.now()
    today = now.strftime("%Y-%m-%d")
    attach_turns(conn, issues, sl.live_rows(srows, notes, state), today, taken)
    cands = [i for i in issues if i.get("state") != "done" and (i.get("_turn") or {}).get("kind") in TURN_RESV]
    if not cands:
        return issues
    if not chain:
        for i in cands:
            i["_resv"] = True
        return issues
    idx = tracker.chain_index(conn)
    merges, dcounts = tracker.merge_reqs(conn), tracker.open_decision_counts(conn)
    users = last_session_users(conn) if viewer is not None else {}
    for i in cands:
        root = idx.get(i["id"], (i["id"],))[0]
        ms = [{"id": m, "state": st, "done_at": d} for m, (r, st, d) in idx.items() if r == root]
        got = rows([dict(i, _members=ms or None)], srows, merges, dcounts, today=today, now=now, viewer=viewer,
                   sess_users=users, sess_pending=state == "pending")
        i["_resv"] = next(r for r in got if r["iid"] == i["id"])["bucket"] == "resv"
    return issues


def bucket_if(conn, row, turn, *, now):
    """이 이슈의 갈래만 `turn`(`chain_state.kind_of` 꼴)으로 바뀌었다고 치면 차례별 보기의 어느 묶음인가 — 예약 창이 누르기 전에 말한다.
    사슬의 다른 구성원, 세션, 머지, 결정은 지금 그대로다."""
    (srows, _notes, _hidden), _stale = sl._assembled(False, None, wait=False)
    idx = tracker.chain_index(conn)
    root = idx.get(row["id"], (row["id"],))[0]
    ms = [{"id": m, "state": st, "done_at": d} for m, (r, st, d) in idx.items() if r == root]
    got = rows([dict(row, _turn=turn, _members=ms or None)], srows, tracker.merge_reqs(conn), tracker.open_decision_counts(conn),
               today=now.strftime("%Y-%m-%d"), now=now)
    return next(r for r in got if r["iid"] == row["id"])["bucket"]


def received(conn):
    """받은 요청 — `{이슈 번호: 보낸 사람}`(이슈 #20110 판단 48·49). 남이 화면 보내기로 나에게 맡긴, 세션이 한 번도 안 붙은 이슈
    (`tracker.received_clause`) 가운데 열려 있고 내가 아직 정하지 않은 것이다. 보류·보관·예약·선행을 걸었거나 결정·띄우기 실패가 있으면 그
    갈래(`chain_state.kind_of`)가 말한다. 보낸 사람이 본문에 붙여 온 장부는 예약이 아니다(`batch.wake_waiting_pans` 와 같은 잣대 — 이 콘솔에서
    건 사건이 있어야 예약이다). 질의는 하나이고 갈래는 걸린 이슈만 잰다."""
    out = {}
    for r in conn.execute("SELECT * FROM issue_task WHERE state='open' AND " + tracker.received_clause(conn, "issue_task.id")).fetchall():
        kind = chain_state.kind_of(conn, dict(r), live=set())["kind"]
        pasted = kind in ("resv", "past", "close") and conn.execute(
            "SELECT 1 FROM session_event WHERE issue_id=? AND kind=? LIMIT 1", (r["id"], pan_ledger.RESV_ON_EV)).fetchone() is None
        if kind == "idle" or pasted:
            out[r["id"]] = r["created_login"]
    return out


def attach_turns(conn, issues, live, today, taken=None):
    """열린 이슈 dict 마다 사슬 갈래(`chain_state.kind_of`)를 `_turn` 으로 싣는다(이슈 #20018). live: 산 세션의 등록부 꼴
    (`sessionlist.live_rows`), None 은 「모른다」 — 그때 지난 예약·닫을 차례·끊김은 나오지 않는다.

    taken: 그 목록을 모은 때(`sessionlist.list_taken`). 깨운 기록·머지·회차는 DB 라 바로 서는데 목록은 묵을 수 있어, 목록에 산
    세션이 없는 이슈의 가장 새 회차가 목록보다 나중이면 그 이슈만 「모른다」로 재고 `_sess_new` 를 단다 — 안 그러면 08:00 에 깨운
    직후 「지난 예약」, 방금 띄운 이슈가 「닫을 차례」·「회차가 끊김」으로 선다.

    받은 요청에는 보낸 사람을 `_recv` 로 싣는다(`received`)."""
    todo = [i for i in issues if i.get("state") != "done"]
    recv = received(conn) if todo else {}
    newest = {}
    if taken is not None and live is not None and todo:
        marks = ",".join("?" * len(sessguard.BOUND_ORIGINS))
        newest = {r[0]: r[1] for r in conn.execute(
            f"SELECT issue_id, MAX(created) FROM issue_session WHERE origin IN ({marks}) AND created>=? GROUP BY issue_id",
            (*sessguard.BOUND_ORIGINS, taken.strftime("%Y-%m-%dT%H:%M:%S")))}
    for i in todo:
        ids = None if live is None else ({i["id"]} if live and sessguard.live_bound(conn, i["id"], live) else set())
        if not ids and i["id"] in newest:
            i["_sess_new"], ids = True, None
        i["_turn"] = chain_state.kind_of(conn, i, live=ids, today=today)
        i["_recv"] = recv.get(i["id"], "")
    return issues


def _hidden_members(conn, issues, live, today, taken, *, doing):
    """사슬의 표시 이슈 뒤에 숨은 구성원 가운데 제 행으로 설 것(id → 이슈 행, `rows` 의 `member_issues`) — 사슬 갈래가 내 차례인
    열린 구성원(이슈 #20018)과 받은 요청, `doing` 이면(지금 화면) 진행 구성원 전부. 조각과 보관 중인 것은 뺀다."""
    shown = {i["id"] for i in issues}
    ids = [m["id"] for i in issues for m in _members(i) if m["id"] not in shown and m.get("state") != "done"]
    got = [r for r in _issue_rows(conn, ids) if r.get("kind") != "idea" and not ((r.get("archived_until") or "") > today)]
    attach_turns(conn, got, live, today, taken)
    return {r["id"]: r for r in got if r["_turn"]["kind"] in TURN_ME or r["_recv"] or (doing and r["state"] == "doing")}


def _branches(conn, issues, merges, probe):
    """요청이 하나도 없는 사슬 대표 → `links.BranchOf`(커밋 한 쌍 · 워크트리 폴더 근거, 이슈 #1119). 요청이 있는 사슬은
    행이 요청에서 바로 읽으므로 묻지 않는다. 워크트리 조회는 `probe` 한 벌이라 화면당 git 이 행 수만큼 늘지 않는다."""
    has_req = {m["issue_id"] for m in merges}
    out = {}
    for i in issues:
        if not any(m["id"] in has_req for m in _members(i)):
            b = links.branch_of_issue(conn, i["id"], probe=probe)
            if b is not None:
                out[i["id"]] = b
    return out


def attach_shortcuts(out, probe):
    """행마다 브랜치 바로가기 묶음(`shortcuts`, [(라벨, href, 아이콘)])을 단다 — ⋯ 메뉴와 상세 패널이 그린다.
    `probe` 는 `collect` 와 같은 한 벌이다(브랜치 맵·허용목록을 화면당 한 번)."""
    for r in out:
        r["shortcuts"] = links.shortcuts(r.get("branch"), probe)
    return out


def last_session_users(conn):
    """이슈 id → `(마지막 세션 id, 그 세션을 시킨 사람)` — 사람이 NULL 인 세션도 마지막 세션으로 센다(옛 세션이
    새 세션 앞에서 사람을 지어내지 않게)."""
    return {r["issue_id"]: (r["id"], r["user_id"]) for r in conn.execute(
        "SELECT issue_id, id, user_id FROM issue_session"
        " WHERE id IN (SELECT MAX(id) FROM issue_session GROUP BY issue_id)")}


def _issue_rows(conn, ids):
    """id 들 → `issue_task` 행 dict 목록(id 차례) — 행마다 `tracker.get` 을 부르지 않는 한 번 읽기."""
    ids = sorted(set(ids))
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    return [dict(r) for r in conn.execute(f"SELECT * FROM issue_task WHERE id IN ({marks}) ORDER BY id", ids)]


def _done_material(conn, issues, *, today, exceptions=True, also=()):
    """끝난 행 재료(이슈 #2417) — `{"exceptions", "followups", "ffacts", "team"}`. `collect(done_facts=True)` 와 `one` 이
    같이 쓴다. issues: `_members` 가 달린 사슬 대표 행.

    예외 행(판단 13)은 사슬마다 `exception_ids` 로 고르고 `issue_task` 행을 한 번에 읽는다(조각·보관은 빠진다). 후속은 닫힌
    사슬 대표와 예외 행의 것이다 — 대표는 자식·`[인계]` 로그 모두, 닫힌 사슬의 다른 구성원은 사슬 밖을 가리키는 `[인계]`
    로그 후속만 보탠다(그 구성원은 제 행이 없어 로그 후속이 사라지면 「끝」으로 잘못 선다). 팀 번호대 행은 후속을 읽지
    않는다(판단 34 — 로그·리포트는 팀 서버가 든다).

    also: 사슬 대표 말고 제 행으로 서는 열린 구성원 id(`_hidden_members`, 이슈 #20018) — 사실(`ffacts`)과 팀만 읽는다. 빠지면 그
    행이 「세션 0번」이 되어 눌러도 대화로 안 간다(이슈 #20027)."""
    tree = donefacts.tree(conn) if exceptions else {}
    exc_ids = []
    if exceptions:
        for i in issues:
            ms = _members(i)
            if len(ms) > 1 and any(m.get("state") == "done" for m in ms):
                exc_ids += exception_ids(ms, tree, rep_id=i["id"], today=today)
    exc = [r for r in _issue_rows(conn, exc_ids) if r.get("state") == "done"]
    shown = [i["id"] for i in issues]
    team = donefacts.team_ids(conn, shown + [e["id"] for e in exc] + list(also))
    closed = [i for i in issues if (i.get("_rep_state") or i.get("state")) == "done" and i["id"] not in team]
    src = {m["id"] for i in closed for m in _members(i)} | {e["id"] for e in exc if e["id"] not in team}
    raw = donefacts.followups(conn, src)
    fu = {e["id"]: raw.get(e["id"], []) for e in exc if e["id"] not in team}
    for i in closed:
        chain = {m["id"] for m in _members(i)}
        mine = dict((f, v) for f, v in raw.get(i["id"], ()))
        for m in chain - {i["id"]}:
            for f, v in raw.get(m, ()):
                if v == donefacts.VIA_LOG and f not in chain:
                    mine.setdefault(f, v)
        fu[i["id"]] = sorted(mine.items())
    fu = {k: v for k, v in fu.items() if v}
    fids = {f for v in fu.values() for f, _v in v}
    ffacts = donefacts.facts(conn, set(shown) | {e["id"] for e in exc} | fids | set(also))
    return {"exceptions": exc, "followups": fu, "ffacts": ffacts, "team": team}


def _fu_ids(material):
    return [f for v in material.get("followups", {}).values() for f, _v in v]


def collect(conn, *, now=None, probe=None, viewer=None, include_doing=False, branches=True, done_facts=False,
            pins=False):
    """재료 dict — `rows(**재료)` 로 그대로 넘긴다(`notes`·`stale` 은 빼고). 세션 행은 세션 목록의 10초 캐시
    (`sessionlist._assembled`)를 빌린다 — `now` 를 준 호출(시험)은 캐시를 건너뛴다. ssh(agents)는 부르지 않는다.

    이슈는 `/issues` 기본 접기와 같다(`list_issues` → `collapse_chains`). 그 목록 밖(개수 상한)이지만
    세션·진행 중 머지가 있는 이슈, 받은 요청(`received`)과 최근에 닫힌 이슈(`DONE_FETCH` 개)는 더해서 접는다.

    include_doing: 진행(`doing`) 이슈를 개수 상한 밖까지 더한다 — 지금 화면의 멈춤은 진행 이슈 전부를 봐야 한다(이슈 #1214).
    branches: 거짓이면 브랜치 바로가기 재료(`_branches`, 행마다 git 조회)를 모으지 않는다 — 지금 화면은 안 그린다.
    done_facts: 참이면 끝난 행 재료(`_done_material` — 예외 행·후속·사실·팀)를 싣고, 열린 후속이 남은 닫힌 이슈
      (`donefacts.open_parents`, 날짜 칼 없음)를 모집단에 더한다(이슈 #2417). 차례별 보기(`build`)만 켠다 — 「지금」은
      거짓이라 예외 행도 판정 재료도 없다(판단 33). `sess_pending`(첫 수집 중)은 이 값과 상관없이 늘 싣는다.
    pins: 참이면 `done_facts` 없이도 고정 이슈(`issue_task.pinned`)를 모집단에 더한다(이슈 #20011 판 2) — 지금 화면·대화
      목록 맨 위 고정 자리가 차례별 보기와 같은 고정 집합을 읽게(`flow_view.pin_rows`). `done_facts` 참이면 늘 더한다."""
    # 세션 목록 캐시가 아예 없으면(첫 기동) 조립을 기다리지 않고 빈 세션 행 + 「모으는 중」 알림(`sl.PENDING`)으로 그린다
    taken = sl.list_taken() if now is None else None
    (srows, notes, _hidden), stale = sl._assembled(False, now, wait=False)
    live = sl.live_rows(srows, notes, sl.list_state(stale))
    now = now or dt.datetime.now()
    today = now.strftime("%Y-%m-%d")
    base = tracker.list_issues(conn)
    merges = tracker.merge_reqs(conn)
    have = {r["id"] for r in base}
    want = {s["iid"] for s in srows if s.get("iid") is not None}
    superseded = merge_queue.superseded_fn(merges)
    want |= {m["issue_id"] for m in merges
             if m["state"] in _ACTIVE or (m["state"] == "failed" and not superseded(m))}
    want |= set(received(conn))
    if include_doing:
        want |= {r["id"] for r in tracker.list_issues(conn, state="doing")}
    if done_facts or pins:
        # 고정 이슈(이슈 #20011) — 차례별 보기 맨 위 고정 구획은 목록 상한·최근 끝남 밖의 고정 이슈도 싣는다. 보관·조각은
        # 아래 `want - have` 루프가 거른다. 지금 화면 본 재료(done_facts·pins 거짓)는 고정을 모르니 더하지 않는다 — 고정 자리는
        # `pins=True` 로 따로 모은다(판 2)
        want |= {r["id"] for r in conn.execute("SELECT id FROM issue_task WHERE pinned=1")}
    extra = [r for r in tracker.recent_done(conn, DONE_FETCH) if r["id"] not in have]
    have |= {r["id"] for r in extra}
    if done_facts:
        # 열린 후속이 남은 닫힌 이슈 — 보관 중인 것은 `open_parents` 가, 조각은 뷰가 뺀다. 한 번에 읽는다
        more = _issue_rows(conn, donefacts.open_parents(conn, today) - have - want)
        extra += more
        have |= {r["id"] for r in more}
    for iid in sorted(want - have):
        r = tracker.get(conn, iid)
        if r and r.get("kind") != "idea" and not ((r.get("archived_until") or "") > today):
            extra.append(r)
    issues = tracker.collapse_chains(conn, base + extra)
    idx = tracker.chain_index(conn)
    members = {}
    for iid, (root, state, done_at) in idx.items():
        members.setdefault(root, []).append({"id": iid, "state": state, "done_at": done_at})
    for i in issues:
        i["_members"] = members.get(idx.get(i["id"], (i["id"],))[0]) or None
    ids = [m["id"] for i in issues for m in _members(i)]
    attach_turns(conn, issues, live, today, taken)
    member_issues = _hidden_members(conn, issues, live, today, taken, doing=include_doing)
    material = _done_material(conn, issues, today=today, also=member_issues) if done_facts else {}
    # 후속 낱말의 「선행 #N 기다림」은 담긴 행이 없는 후속도 읽는다 — 선행 지도에 후속 id 를 더한다
    bids = ids + _fu_ids(material) + [e["id"] for e in material.get("exceptions", ())]
    return {"issues": issues, "sess_rows": srows, "merges": merges,
            "dcounts": tracker.open_decision_counts(conn), "pending": tracker.open_decision_counts(conn, pending_only=True),
            "today": today, "now": now,
            "reports": tracker.latest_report_ids(conn, ids), "blockers": tracker.open_blockers_map(conn, bids),
            "branches": (_branches(conn, issues, merges, probe if probe is not None else links.Probe())
                         if branches else {}),
            "viewer": viewer, "sess_users": last_session_users(conn) if viewer is not None else {},
            "member_issues": member_issues, "sess_pending": sl.list_state(stale) == "pending",
            "notes": notes, "stale": stale, **material}


def build(conn, *, now=None, viewer=None):
    """(행, 알림 `(제목, 사유, 까닭)` 목록, 낡음 알림 HTML) — 목록 조각과 패널이 쓴다. 행마다 바로가기 묶음이 달린다."""
    probe = links.Probe()
    got = collect(conn, now=now, probe=probe, viewer=viewer, done_facts=True)
    notes, stale = got.pop("notes"), got.pop("stale")
    return attach_shortcuts(rows(**got), probe), notes, stale


def one(conn, iid, *, now=None, viewer=None, exc=False, probe=None):
    """상세 패널의 행 하나 — `iid` 가 든 사슬 하나만 조립한다(목록 전체를 짓지 않는다, 예산 §5.4). 없는 이슈는 None.

    목록과 같은 재료(세션 목록 캐시, 전체 머지 요청 — 해소 판정이 전체를 본다)에 같은 `rows` 를 돌린다. 오래전에
    닫힌 사슬도 패널은 그린다 — 목록이 `DONE_CAP` 밖이라 버리는 행이라도 주소로는 열 수 있다(사슬 하나라 늘 상한 안이다).
    끝난 행 재료(후속·리포트 수, 이슈 #2417)도 그 행 몫만 모은다.

    exc: 참이면(패널 전용) `iid` 가 닫힌 사슬 접기 예외 구성원일 때 — 닫혔고 접은 대표가 iid 가 아니다 — 대표 행 대신
    iid 자신의 예외 행을 낸다(판단 13). 표시 이슈 뒤에 숨은 열린 구성원이 제 차례로 선 행(`_hidden_members`)도 그 이슈 것이다.
    거짓(기본, `next_action`)은 지금과 같다.
    probe: 화면 한 장의 워크트리 조회 한 벌(`links.Probe`) — 이슈 상세가 제 것을 넘겨 git 을 두 벌 부르지 않는다."""
    taken = sl.list_taken() if now is None else None
    (srows, notes, _hidden), stale = sl._assembled(False, now, wait=False)   # 목록과 같다 — 첫 기동엔 세션 없이
    live = sl.live_rows(srows, notes, sl.list_state(stale))
    now = now or dt.datetime.now()
    issue = tracker.get(conn, iid)
    if issue is None:
        return None
    reps = tracker.collapse_chains(conn, [dict(issue)]) or [dict(issue)]
    rep = reps[0]
    idx = tracker.chain_index(conn)
    root = idx.get(rep["id"], (rep["id"],))[0]
    members = [{"id": i, "state": st, "done_at": d} for i, (r, st, d) in sorted(idx.items()) if r == root]
    rep["_members"] = members or None
    ids = [m["id"] for m in _members(rep)]
    today = now.strftime("%Y-%m-%d")
    merges = tracker.merge_reqs(conn)
    probe = probe if probe is not None else links.Probe()
    dcounts = tracker.open_decision_counts(conn)
    common = dict(today=today, now=now, reports=tracker.latest_report_ids(conn, ids),
                  viewer=viewer, sess_users=last_session_users(conn) if viewer is not None else {},
                  pending=tracker.open_decision_counts(conn, pending_only=True),
                  sess_pending=sl.list_state(stale) == "pending")
    row = None
    if exc and issue.get("state") == "done" and rep["id"] != iid:
        # 예외 행 하나만 — 사슬 행은 짓지 않는다. 재료는 목록과 같은 함수(iid 를 닫힌 한 행 사슬로). 최근 끝남에 서지
        # 않는 구성원(자기 결정·요청이 남았다)이면 예외 행이 없으니 아래 사슬 행으로 간다
        mat = _done_material(conn, [dict(issue, _members=[{"id": iid, "state": "done",
                                                            "done_at": issue.get("done_at")}])],
                             today=today, exceptions=False)
        mat["exceptions"] = [issue]
        got = rows([], srows, merges, dcounts, blockers=tracker.open_blockers_map(conn, ids + _fu_ids(mat)),
                   **common, **mat)
        row = next((r for r in got if r["iid"] == iid and r.get("exc")), None)
    if exc and issue.get("state") != "done" and rep["id"] != iid:
        own = _hidden_members(conn, [rep], live, today, taken, doing=False).get(iid)
        if own is not None:
            rep = dict(own, _members=[{"id": iid, "state": own["state"], "done_at": None}])
            ids = [iid]
    if row is None:
        attach_turns(conn, [rep], live, today, taken)
        mat = _done_material(conn, [rep], today=today, exceptions=False)
        got = rows([rep], srows, merges, dcounts, blockers=tracker.open_blockers_map(conn, ids + _fu_ids(mat)),
                   branches=_branches(conn, [rep], merges, probe), **common, **mat)
        row = next((r for r in got if r["iid"] == rep["id"]), None)
    return attach_shortcuts([row], probe)[0] if row is not None else None
