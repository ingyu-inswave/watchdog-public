"""flow — 작업 흐름 목록의 행 모델(이슈 #1082, spec `specs/2026-10-13-console-ux-1055-design.md` §3.3 A·§5.4).

행 하나가 열린 이슈 하나고 닫힌 이슈는 그 뒤에 접힌다(`/issues` 기본 접기 `tracker.collapse_chains` 그대로). 세 화면의 단위를 이렇게
접는다 — 세션은 그 행의 대표 세션 행(세션 목록 `sessionlist` 의 캐시 행)이 다섯 조각과 상태 글을 정하고, 머지는 그 행의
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
import sys

import askcopy
import chain_state
import config
import defaults
import donefacts
import driver
import issuegroup
import issuestage
import linestate
import linewords
import links
import merge_queue
import mine as mine_model          # `rows` 안의 지역 이름 `mine`(그 사슬의 세션 행)과 갈라 둔다
import pan_ledger
import pcmark
import recheck
import repos
import reserve
import secretary_ledger
import sessguard
import sessionlist as sl
import tracker
import workspan

SESSION_PHASES = tracker.STEPS[:5]          # 여섯째 「머지」는 머지 축이 맡는다
MERGE_STAGES = ("대기", "등록", "진행", "완료")
# 구획 순서(이슈 #1116, spec 1113 §4.4) — 최근 끝남은 대기 위다. 결과 리포트로 바로 가는 자리가 대기 수십 행과 접기 뒤에
# 묻혀 있었다. 예약(이슈 #20018)은 그 앞 — 회차가 막 끝난 예약 이슈가 「띄울 차례」 층에 서지 않게 최근 끝남보다 먼저 판정한다.
# 계정 한도(이슈 #20290, 매트릭스 `specs/2026-12-12-20290-limit-realign.md` 판단 22′) — 관제소가 사람 손 없이 깨울 한도·로그인 끊김
# 세션은 진행 중과 예약 사이 제 구획이다. 「예약」은 이슈 예약만 든다.
BUCKETS = (("me", "내 차례", "내가 움직여야 넘어갑니다"),
           ("run", "진행 중", "세션이나 머지 게이트가 하는 중"),
           ("lim", "계정 한도", "관제소가 계정 여유가 생기면 깨운다"),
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
# 「띄울 차례」는 상세 머리 줄과 같은 낱말이다(옛 「지금」 화면도 같았다, 결정 20018.5)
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


def turn_me(turn):
    """사슬 갈래가 행을 「내 차례」에 세우나 — `TURN_ME` 이거나, 사람이 띄워야만 움직이는 「사람이 띄울 판」(이슈 #20579,
    `chain_state.manual_mine`)이다. 뒤엣것은 끊김이 아니라서 옛 「지금」 갈래(`now`)의 멈춤에는 안 든다."""
    return (turn or {}).get("kind") in TURN_ME or chain_state.is_mine(turn)


# 남이 「화면 보내기」로 나에게 맡긴, 아직 손대지 않은 이슈(이슈 #20110 판단 48·49, `received`) — 차례별 보기와 알림 화면이 부르는 낱말
RECV_WORD = "받은 요청"


def closing(kind, code):
    """띄울 것이 아니라 닫을(닫을지 정할) 차례인가 — 판이 다 끝났거나(close) 머지가 들어간 뒤 열린 채다(B2). 화면은 이 행의 주
    동작과 오른쪽 밀기에 띄우기를 두지 않는다."""
    return kind == "close" or (kind == "broken" and code == "B2")


# 후속 낱말 차례(판단 16) — 띄워야 할 대기·회차 끝 → 내 차례 → 진행 중 → 까닭 있는 대기 → 보류 → 닫힘, 같으면 번호 순
FU_RANK = {"wait_launch": 0, "round": 0, "me": 1, "run": 2, "wait_reason": 3, "hold": 4, "done": 5}
_VERDICT_RANK = {k: n for n, (k, *_r) in enumerate(VERDICTS)}
_GIVE_RANK = {"launch": 0, "check": 1, "end": 2}
SESS_PENDING_TEXT = "세션 상태 받는 중"
SESS_UNREAD_TEXT = "세션 상태 모름"            # 잇달아 못 모았다(`sessionlist.pending_failed`) — 받는 중이라고 하면 곧 온다는 뜻이 된다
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
              "held": "글 승인 기다림", "limit": "계정 한도", "blocked": "막힘", "relaunch": "끊김",
              "acct": sl.ACCT_LINE}
_TAG_WORD = {"wait:merge": "머지 기다림", "wait:push": "push 기다림", "wait:decision": "결정 기다림",
             "wait:slot": "자리 기다림", "wait:acct": "계정 여유 기다림", "wait:api": "API 자리 기다림", "wait:pc": (PC_WAIT := "다른 PC 대기")}
_STILL = re.compile(r"((?:\d+일 )?(?:\d+시간 )?\d+(?:분|시간|일))째")

# 행 동작 폼의 `back` 값(태스크 5). 받는 쪽 넷(`decisions._back`, `merge_queue._transition`, `sessionlist.handle_launch`,
# `issues.handle_log`)이 `back_loc` 하나로 흐름 화면을 돌려준다 — 값은 이 고정 글자 하나만 받는다(오픈 리다이렉트 없음).
# `now` 는 옛 지금 화면 — 「지금」은 이슈 화면으로 합쳤다(#20145 판 2). 열린 옛 쪽이 보내는 값을 받는 쪽은 남기고 `/issues` 로 돌려준다
BACK = "flow"
BACK_LOC = "/issues"
NOW_BACK = "now"
# 「다음 할 일」 머지 실패 행의 재시도·내리기(이슈 #1327 B9) — 이슈 화면(차례별)으로 돌아가 토스트 한 줄을 띄운다(`flow_view.NX_TOAST`)
NOW_RETRY_BACK = "now-retry"
NOW_DISMISS_BACK = "now-dismiss"
# 옛 「지금」 화면 결정 판의 「제안대로」(`decisions.handle_accept_proposals`)가 받지 않은 결정이 있을 때 돌아갈 곳(리뷰 I2) — 「지금」을
# 이슈 화면으로 합쳐(#20145 판 2) 값은 아래 `FLOW_REFUSED_LOC` 와 같다. 표식 `nx=refused` 로 거절을 가른다. `back` 값이 아니다
NOW_REFUSED_LOC = "/issues?nx=refused"
# 같은 것의 이슈 화면 판(이슈 #2344 판 4 — 패널의 결정 판이 `back=flow` 로 보낸다). 경로 `/issues` 에 쿼리가 `q`·`nx` 뿐이면
# 콘솔이 차례별 보기를 그린다(`console.py` `/issues` 갈래)
FLOW_REFUSED_LOC = "/issues?nx=refused"
# 알림함 이슈별 묶음 머리의 같은 동작(이슈 #1327 2라운드) — 동작 뒤 알림함으로 돌아온다
NOTIF_BACK = "notif"
# 할 일 화면(`/todos`, 이슈 #2145)의 동작 뒤 돌아올 자리
TODOS_BACK = "todos"
# 기술지원 창 목록(`/field`, 이슈 #20243 판 3)의 동작 판 「고정」 — 고정 뒤 그 목록으로(`fieldwin.PIN_BACK` 과 같은 글)
FIELD_BACK = "field"
_BACK_LOCS = {BACK: BACK_LOC, NOW_BACK: "/issues", NOW_RETRY_BACK: "/issues?nx=retry", NOW_DISMISS_BACK: "/issues?nx=dismiss",
              NOTIF_BACK: "/notifications", TODOS_BACK: "/todos", FIELD_BACK: "/field"}


def back_loc(form, *, toast=True):
    """폼(`parse_qs` 꼴 dict)이나 글의 `back` 이 흐름이나 옛 지금 화면이면 `/issues`, 아니면 None — 부르는 쪽이
    제 기본 목적지로 간다. 포커스 복원(`scroll_keep.js`)은 같은 주소일 때만 돌므로 쿼리를 싣지 않는다 — 예외는 옛 지금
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


def _folded(issue, members):
    """사슬 구성원 가운데 이 행이 지는 것 — 열린 이슈마다 가른 사슬(`tracker.collapse_chains` 의 `_fold`)이면 그 몫만."""
    fold = issue.get("_fold")
    return members if fold is None else [m for m in members or () if m["id"] in fold]


def _pick_session(srows):
    """사슬의 대표 세션 행 — 묶음 순서(나를 기다림 > 일하는 중 > 상태 모름 > 끝남), 같으면 늦게 시작한 회차."""
    if not srows:
        return None
    return min(srows, key=lambda r: (_GROUP_RANK.get(r.get("group"), 9), sl._neg(r.get("start") or "")))


def _own_wait(s, issue, pending, cards):
    """세션 행이 결정 칸이 세지 않는 까닭으로 나를 기다리나(이슈 #20141). 대표 세션(`_pick_session`)만 보면 사슬의 다른 세션이 한 물음이
    결정에 가려 어느 칸에도 안 잡힌다. 밀어 둔 결정은 결정 칸도 안 세는데 `sessionlist.verdict` 는 결정을 먼저 봐서, 산 세션의 다른 물음이나
    끊긴 회차가 그 뒤에 가려 있을 수 있다 — 그때는 센다."""
    if s.get("group") != "wait":
        return False
    k = s.get("kind")
    if k == "decision":
        return not pending.get(s["iid"], 0) and (bool(s.get("live")) or s.get("ended") == sl.ENDED_CUT)
    if k == "card":
        return s["iid"] not in cards
    if k == "perm":                   # 열린 요청은 결정 칸이 센다(이슈 #20151). 요청 없이 터미널만 묻는 세션은 결정 칸에 없다.
        # 요청에 가린 물음·막힘은 세지 않는다 — 요청 자체가 잡을 막힘(`tempo=blocked`)으로 만들 수 있어 둘을 못 가르고, 답하면 다시 선다
        return not s.get("perm")
    if k == "relaunch":               # 예약·닫을 차례는 끊긴 회차로 다시 띄우게 하지 않는다, 새 회차가 떴으면 묵은 행이다(`_row_for_issue`)
        return not issue.get("_sess_new") and (issue.get("_turn") or {}).get("kind") not in (*TURN_RESV, "close")
    return True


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


def lim_text(lim):
    """한도 판정(세션 목록 행의 `limit`) → 행 꼬리 글(시안 판단 21′). 관제소 몫은 깨울 때 하나(「00:00 깨움」), 로그인 끊김이면
    「로그인 끊김 · 계정 바뀌면 깨움」. 사람 몫은 판정 꼬리 그대로(「계정 한도 · 00:00 풀림」). 흐른 분은 붙이지 않는다."""
    if lim.get("owner") == "console" and lim.get("why") == "login":
        return sl.limit_line(lim)
    return lim.get("tail") or ""


def _lim_of(srow, issue, *, closed, tk):
    """이 행이 한도 판정을 타나 — 판정 dict 또는 None. 산 한도 세션(`wait/limit`)과 한도 글로 끝난 회차(끝남·끊김)만이고, 닫힌 이슈·보류·
    예약·닫을 차례는 그 판정이 이긴다(`limitwake.collect_live` 도 닫힌 이슈·보류는 안 깨운다)."""
    lim = (srow or {}).get("limit")
    if not lim or closed or tk in (*TURN_RESV, "close") or (issue.get("_rep_state") or issue.get("state")) == "hold":
        return None
    g, k = srow.get("group"), srow.get("kind")
    return lim if (g == "wait" and k in ("limit", "relaunch")) or g == "ended" else None


def _lim_cell(lim, now):
    """행에 싣는 한도 판정 — 세션 목록 판정에 동작 판 「멈춘 때」 글(`halt`, 「12-10 18:44 (5시간 26분째)」 — 흐른 시간은 꼬리가 아니라
    여기에만, 시안 5절 대응표)을 더한 사본."""
    out = dict(lim)
    at = lim.get("at")
    if at is not None and now is not None:
        t = dt.datetime.fromtimestamp(at)
        out["halt"] = f"{t.strftime('%m-%d %H:%M')} ({sl.dur_text(max(0, int((now - t).total_seconds() // 60)))}째)"
    return out


def _wait_text(srow):
    """내 차례 세션 글 — 「결정 답 기다림 5분」(세션 목록 상태 줄에서 「째」·「다음 회차 띄워야 함」을 뺀 꼴). 한도 세션은 판정 꼬리이고
    흐른 분을 붙이지 않는다(판정이 안 실린 옛 행은 「계정 한도」 한 낱말, 이슈 #20290)."""
    if srow.get("kind") == "limit":
        return lim_text(srow["limit"]) if srow.get("limit") else _WAIT_TEXT["limit"]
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
    """사람이 다시 올려야 할 실패 — 해소 안 됐고(`superseded_fn`), 같은 일(`merge_queue._same_work`)의 더 늦은 요청이 아직
    돌지 않는 것. 793 실패 뒤 796 이 도는 중이면 793 은 재시도 거리가 아니다(재시도가 같은 브랜치 요청을 하나 더 세운다)."""
    key = merge_queue._same_work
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
                   dec_iid=None, branch=None, mine_turn=True, sess_pending=False, own=False):
    """이슈 행 하나. round_start: 사슬의 가장 늦은 회차 시작 시각. 닫힌 사슬은 모두 최근 끝남 후보이고, 몇 개를
    실을지는 `rows` 가 자른다(`DONE_CAP`).
    dec_iid: 열린 결정을 가진 사슬 구성원(가장 늦은 것) — 「답하기」가 그 이슈의 결정 카드로 간다.
    branch: 요청이 하나도 없는 사슬의 브랜치(`links.branch_of_issue` 의 커밋·폴더 근거, `collect` 가 모은다).
      요청이 있으면 사슬의 가장 늦은 요청이 브랜치다(`links.of_request` — 이슈 상세와 같은 규칙).
    own: 사슬의 어느 세션이 결정 칸이 세지 않는 까닭으로 나를 기다리나(`_own_wait`) — 행의 `other` 가 본다.
    sess_pending: 세션 목록이 아직 없나(`_sess_gap` — 첫 수집 중이거나 잇달아 실패) — 진행(`doing`) 사슬은 내 차례가 아니면 진행 중에 두고 꼬리만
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
    lim = None if sess_new and group is None else _lim_of(srow, issue, closed=closed, tk=tk)
    if lim:
        # 한도로 선 회차(이슈 #20290) — 끊김·회차 끝이 아니라 한도 판정이 자리를 정한다. 관제소 몫은 「계정 한도」 구획, 사람 몫은 내 차례
        group, kind = "wait", "limit"
        if tk == "broken" and (turn.get("broken") or {}).get("code") == "B3":
            # 사슬의 「띄울 차례 · 회차가 끊김」(B3)은 이 한도 끊김을 본 것이다 — 다시 띄우는 일은 한도 판정(관제소가 깨움·사람 몫)이 말한다
            turn, tk = {}, ""
    lim_auto = bool(lim) and lim.get("owner") == "console"
    if group == "wait" and kind == "relaunch" and tk in (*TURN_RESV, "close"):
        # 예약·닫을 차례인 표시 이슈를 끊긴 회차(접힌 구성원이거나 10초 묵은 목록)로 다시 띄우게 하지 않는다 — 서버가 거절한다
        group, kind = "ended", "done"
    # 한도 글로 끝난 회차는 한도 판정을 타도 산 세션이 아니다 — 열린 결정은 그대로 답할 거리다
    live_sess = group in ("wait", "work", "unknown") and not (lim and not srow.get("live"))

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
    asks = (group == "wait" and not relaunch and not lim_auto) or answer or lstate == "waiting" or bool(open_fails) or asked
    me = mine_turn and (asks or (relaunch and not merging))
    # 턴이 끝난 산 세션(R2)도 진행 중이다 — 세션이 살아 있으면 끝난 일이 아니고(`sessguard` 상 다음 회차도 못 띄운다),
    # 닫힌 이슈도 같다(이슈 #2417 판단 7). 되돌리려면 `not closed` 를 더한다
    run = group in ("work", "unknown") or merging
    pending = not me and not run and (sess_new or (sess_pending and rep_state == "doing" and tk not in TURN_RESV))
    blind = pending and sess_pending == "failed"
    turned = turn_me(turn) and not run and not (mine_turn and asks)      # 사슬 갈래가 이 행의 글을 정한다
    manual = tk == "held" and turn.get("word") in chain_state.NO_LAUNCH_WORDS      # 사람이 띄울 판 — 막 끝난 회차라도 최근 끝남에 안 선다. 자리는 내 차례(`turned`)이고, 일부러 미룬 것만 대기다(이슈 #20579)
    if me:
        bucket = "me"
    elif run or pending:
        bucket = "run"
    elif lim_auto:
        bucket = "lim"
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
            rest = lim_text(lim) if lim else _wait_text(srow)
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
    elif bucket == "lim":
        rest, act = lim_text(lim), "reply"          # 대화로 — 들고 있던 글은 계정 여유가 생기면 보낸다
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
    # 다른 메뉴 칸이 세는 행(이슈 #20141) — 까닭이 승인 대기·머지 실패뿐이면 머지 큐(`mq`), 열린 결정·질문 카드·권한 요청뿐이면 결정(`dec`)이고 내
    # 차례 수에 안 든다. 다른 까닭(사슬 세션의 물음 `own`, 끊긴 회차, 지난 예약·닫을 차례·끊김, 받은 요청)이 있으면 센다. 이 이슈 머지가
    # 실패해 안 오는 끊김은 머지 실패와 같은 일이라 다른 까닭이 아니다
    same = act == "retry" and (turn.get("broken") or {}).get("why") == chain_state.B4_OWN_FAILED
    if own or relaunch or (turn_me(turn) and not same) or issue.get("_recv"):
        other = ""
    else:
        other = "mq" if act in ("approve", "retry") else "dec" if act in ("answer", "perm") or (
            act == "reply" and kind in ("card", "perm")) else ""
    status = step if (not rest or rest == step) else f"{step} · {rest}"
    if pending:
        status = SESS_UNREAD_TEXT if blind else SESS_PENDING_TEXT
    set_turn = bucket == "resv" or (turned and bucket in ("me", "wait"))
    paused = bucket == "wait" and tk == "held" and (manual or bool(turn.get("short")))      # 「사람이 띄울 판」·「보류 · 12-09 예약 멈춤」
    if set_turn or paused:
        status = chain_state.row_text(turn)               # 앞머리 단계 이름 없이 — 글은 `chain_state` 한 곳이다
    # 회차가 보통으로 끝난 이슈는 행도 「띄울 차례 · N회차 끝남」이라 한다(결정 20018.5) — 상세(옛 「지금」 화면도)가 그렇게 부르는 것과 같은
    # 판정이다. 잡 폴더가 지워진 회차를 세션 목록은 끊김으로 세지만 사슬 판정이 끊김이 아니면 끊김이라 하지 않는다
    ended = (chain_state.row_text(turn) if turn.get("ran") and chain_state.round_ended(turn)
             and (not live_sess or relaunch) else "")
    round_said = bool(ended) and ((bucket == "me" and act == "relaunch") or layer == "round"
                                  or (bucket == "wait" and rest.startswith(("회차 끝", "세움"))))
    if round_said and layer != "round":
        status = _join(ended, _age(end_min) if bucket == "wait" else "")
    if recv:
        status = _join(RECV_WORD, recv)

    # `now` 갈래(옛 「지금」, 이슈 #1214, spec 1213 §3.1 — 먼저 맞는 줄이 이긴다). 멈춤은 사슬 대표 상태가 아니라 **표시 이슈 자신의
    # state** 로 잰다 — 판 사슬(진행 판 뒤 대기 판들)은 대표 상태가 대기라 대표로 재면 진행 판이 멈춤에서 샌다(계획 D2).
    # 머지 축이 살아 있는 이슈는 머지 큐가 움직이는 중이라 멈춤이 아니다(D3)
    own_state = issue.get("state")
    itags = [t for t in (issue.get("tags") or "").split(",") if t]
    own_round = bool(srow) and srow.get("iid") == issue["id"]
    # 진행인데 아무도 안 도는 이슈의 멈춤 — 팀 모드는 보는 사람 몫만(`mine_turn` — 「내 차례」와 같은 규칙). 개인 모드는 늘
    # 참이다(머지 전 리뷰 Important 1). 꺼진 조수는 멈춤이 아니다 — 글을 보내면 깨어나고 새벽 교체가 새 세대를 띄운다(이슈 #20111)
    idle_doing = (mine_turn and own_state == "doing" and secretary_ledger.TAG not in itags and not any(t.startswith("wait:") for t in itags)
                  and lstate not in _ACTIVE and not live_sess and not sess_new)
    if turned and bucket == "me" and not manual:
        # 회차로 한 번에 띄우는 것은 표시 이슈 자신의 회차일 때만 — 다른 구성원의 회차면 이슈 상세에서 띄운다
        now_k = "stall"
        stall = ("none" if tk == "close" or not own_round
                 else "cut" if relaunch else "next" if round_done else "stopped" if stopped else "none")
    elif bucket == "resv":
        now_k, stall = "resv", ""
    elif bucket == "lim":                                # 관제소가 깨운다 — 멈춤도 돌고 있음도 아니다(이슈 #20290)
        now_k, stall = "", ""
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

    # 앞자리 표지와 까닭의 재료(이슈 #20145 r2 6·7절) — 판정은 `issuestage.lead` 가 한다. 밀어 둔 결정(`deferred`)은 `rows` 가 채운다
    tcell = _turn_cell(turn, issue, srow if own_round else None) if tk and "word" in turn else None
    tmin = _mins(tcell["at"], now) if tcell and tcell["at"] and tk not in TURN_RESV else None
    gated = tk in TURN_ME and not run                    # 머지가 돌거나 차례인 동안의 끊김은 문제가 아니다(5절 「회차가 끊김」)
    fail_req = open_fails[-1] if open_fails else None
    repair_rid = _repair_rid(srow, open_fails)
    wait_round = bucket == "wait" and (round_said or rest.startswith("회차 끝"))
    # 조수·임시 조수(이슈 #20243 판 3 작업 12) — 이슈 목록은 이 행을 빼고 거르기 끝 층에만 세운다(`flow_view.tab_of`). 조수 행의 열쇠
    # (`repo:<키>`, 없으면 "")는 그 층 행 누름이 조수 창을 그 저장소로 여는 데 쓴다 — 임시 조수는 None(그 대화로 간다)
    sec_main = secretary_ledger.TAG in itags
    # 자동 수리 이슈(이슈 #20277) — 기계가 빨강을 보고 연 수리 일이라 이슈 목록 차례에 안 서고 거르기 끝 층에만 선다(`tab_key` 의 `"job"`).
    # 세션이 연 이슈(`auto`, 이슈 #20259)와 다른 축이다
    lx = {"field": issuestage.FIELD_TAG in itags, "closed": closed, "job": "repair" if tracker.REPAIR_TAG in itags else "",
          "sec": sec_main or secretary_ledger.TEMP_TAG in itags,
          "sec_key": (repos.tag_repo(issue.get("tags")) or "") if sec_main else None,
          "pending": pending, "pending_text": SESS_UNREAD_TEXT if blind else SESS_PENDING_TEXT,
          # 잡 폴더가 지워진 회차를 세션 목록은 끊김으로 세지만 사슬 판정이 보통 끝남이라 하면 끊김이 아니다(결정 20018.5)
          "bucket": bucket, "group": group, "kind": kind, "relaunch": relaunch and not round_said, "merging": merging,
          "wait_text": (lim_text(lim) if lim else _wait_text(srow)) if srow else "",
          "lim": (lim or {}).get("owner") or "", "work_text": _work_text(srow) if srow else "",
          "wait_min": (srow or {}).get("wait_min"), "asked": asked, "ask_age": _age(end_min),
          "answer": answer, "dc": dc, "lstate": lstate, "approved_rid": rid if lstate == "approved" else None,
          "fail_word": _fail_word(fail_req), "repair_rid": repair_rid, "recv": recv,
          "tk": tk if (gated or tk in TURN_RESV or tk == "wait") else "",
          "bcode": (turn.get("broken") or {}).get("code") or "" if tk == "broken" and gated else "",
          "turn_word": turn.get("word") or "", "turn_short": turn.get("short") or "", "turn_min": tmin,
          "waits_on": turn.get("waits_on") or "",
          "quiet_resv": _quiet_resv(turn, now) if group == "work" and kind == "quiet" else "",
          "round_text": (_join(ended or "회차 끝", _ago(_end_at(srow), now)) if layer == "round"
                         else status if round_said else rest if wait_round else ""),
          "round_old": wait_round, "blockers": blockers if bucket == "wait" else [],
          "manual_me": manual and turned and bucket == "me",       # 까닭이 「사람이 띄울 판」인 내 차례(이슈 #20579)
          "tag_word": _TAG_WORD.get(next((t for t in itags if t in _TAG_WORD), ""), "") if bucket == "wait" else "",
          "hold_text": (status if paused else turn.get("word") if manual
                        else "보류" if bucket == "wait" and rep_state == "hold" else ""),
          "stopped_text": rest if bucket == "wait" and stopped and rest.startswith("세움") else "",
          "closed_text": " ".join(p for p in ("닫힘", _ago(last_done, now)) if p) if closed else ""}

    # 다시 챙길 날(이슈 #20147 판단 19, 4.1 규칙 마) — 돌아온 행은 내 차례다. 다른 「내 차례」 까닭이 있으면 그 글이 앞이고 뒤에 붙는다.
    # 진행 중·예약·보류·선행·대기·오래 끊긴 회차는 챙길 차례가 이겨 그 글로만 선다. 옛 「지금」 갈래(`now_k`·`stall`)와 조각은 손대지 않는다
    rc = issue.get("_rc")
    rc_only = False
    if rc:
        other = ""
        old = act == "relaunch" and not turned and ((srow or {}).get("wait_min") or 0) > sl.OLD_RELAUNCH_MIN
        if bucket == "me" and not old:
            status = _join(status, recheck.tail_suffix(rc))
        else:
            bucket, rc_only, act, layer, pending, round_said = "me", True, "open", "", False, False
            status = recheck.row_text(rc, working=group == "work")
            center = "f" if latest_fail else "w"
    if rc:                                  # 앞자리 판정(`issuestage.lead`)이 챙길 차례 글을 까닭·덧말로 세운다
        lx.update(rc_line=recheck.row_text(rc) if rc_only else "", rc_tail="" if rc_only else recheck.tail_suffix(rc),
                  rc_work=recheck.WORKING if rc_only and group == "work" else "")
    resv = turn.get("resv") or None
    if resv is not None and (resv.past or not (tk in ("resv", "wait", "ask", "dep") or lx["quiet_resv"])):
        resv = None                         # 앞날 예약만 — 산 세션이 일하는 이슈와 사람이 띄울 판의 날짜는 다음에 일어날 일이 아니다
    iso = lambda m: "" if m is None or now is None else (now - dt.timedelta(minutes=m)).isoformat(timespec="seconds")
    # 묶음 판정(`issuegroup`, 이슈 #20762)의 재료 — 단계와 리포트를 싣기 전의 사실만이라, 그 재료 없이 세는 메뉴 수도 같은 묶음을 낸다
    grp = {"tk": tk, "bcode": lx["bcode"], "short": turn.get("short") or "", "group": group, "kind": kind,
           "under": tuple((srow or {}).get("under") or ()) if kind == "decision" else (),
           "mine": mine_turn, "theirs": not mine_turn and (asks or relaunch or turn_me(turn) or bool(issue.get("_recv")) or layer == "round"),
           "asked": asked, "answer": answer, "merge": lstate, "merging": merging, "fail": bool(open_fails),
           "cut": relaunch and not round_said and not merging, "round": layer == "round" or (relaunch and round_said),
           "turned": tk if turn_me(turn) and not run else "", "recv": bool(recv), "manual_me": lx["manual_me"],
           "held": rep_state == "hold" and tk not in (*TURN_RESV, *TURN_ME), "stopped": stopped,      # 기계가 세운 기다림 보류는 그 갈래가 말한다
           "old": (round_done and not fresh) or (relaunch and ((srow or {}).get("wait_min") or 0) > ROUND_DONE_MIN),
           "deps": list(blockers), "tag": (turn.get("wait") or {}).get("tag") or next((t for t in itags if t in chain_state.WAIT_TAGS), ""),
           "tag_ids": list((turn.get("wait") or {}).get("ids") or ()), "left": turn.get("left") or {}, "quiet": bool(lx["quiet_resv"]), "blind": blind,
           "unassigned": bool(turn.get("unassigned")),
           "resv_on": f"{resv.at}T{resv.hm}" if resv is not None else "", "lim": lim,
           "at": {"run": ((srow or {}).get("start") or "") if live_sess else (latest or {}).get("updated") or "",
                  "wait": iso((srow or {}).get("wait_min")), "asked": _end_at(srow) if asked else "", "decision": "", "put": "",
                  "fail": (fail_req or {}).get("updated") or "", "merge": (latest or {}).get("updated") or "",
                  "turn": tcell["at"] if tcell else "", "end": _end_at(srow), "recheck": (rc or {}).get("since") or "",
                  "changed": issue.get("updated") or "", "created": issue.get("created") or "", "closed": issue.get("done_at") or ""}}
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
            "round_said": round_said,                         # 상태 글이 「띄울 차례 · N회차 끝남」으로 시작한다
            "done_at": last_done if closed else "",           # 닫힘 층 정렬(늦게 닫힌 순) — 구성원 닫힌 시각 최댓값
            # 최근 끝남의 층(round 회차 끝 · closed 닫힘, 다른 구획은 "")과 회차 끝 층 정렬 시각(잡 updatedAt)
            "layer": layer, "end_at": _end_at(srow) if layer == "round" else "",
            # ⋯ 메뉴 「다음 회차 띄우기」의 회차 bg — 회차 끝 행(최근 끝남 위층·대기의 7일 지난 회차 끝)이고 산 세션이
            # 아닐 때만(`/sessions/launch` 가 받는 정상 종료 회차). 그 밖은 None
            "next_bg": (((srow or {}).get("bg") or "")[:8] or None)
            if round_done and (layer == "round" or bucket == "wait" or (bucket == "me" and stall == "next")) else None,
            "bucket": bucket, "other": other, "slices": slices, "arcs": arcs,
            "arcs_none": "" if arcs is not None else NO_MERGE_CLOSED,
            "center": center, "prior_fails": prior_fails, "req_n": len(all_reqs),
            "req": ({k: latest.get(k) for k in ("id", "state", "repo", "branch", "created", "updated")} if latest else None),
            # 브랜치 바로가기(이슈 #1119, spec 1113 §4.7)의 재료 — `links.BranchOf` 또는 None. 묶음은 `build` 가 단다
            "branch": links.of_request(all_reqs[-1]) if all_reqs else branch,
            "fail_rid": open_fails[-1]["id"] if open_fails else None, "repair_rid": repair_rid, "decisions": dc,
            "step": step, "status": status, "hot": bucket == "me", "action": action,
            "session": _sess(srow), "kind": kind,
            # 한도 판정(이슈 #20290) — 「계정 한도」 구획 행과 사람 몫 내 차례 행에만. 구획 머리·동작 판 값 표가 읽는다
            "lim": _lim_cell(lim, now) if lim and (bucket == "lim" or (bucket == "me" and lim.get("owner") == "human")) else None,
            # 큰 단계 → 첫 근거 시각(`sessionsteps` 조립의 evidence) — 상세 패널의 큰 아홉 칸이 단다
            "evidence": dict(((srow or {}).get("steps") or {}).get("evidence") or {}),
            # 동작 판의 줄(`flow_view.panel_lines`)이 읽는 표시 이슈 자신의 값 — 상태 전이는 표시 행 자신이 대상이다
            "issue": {k: issue.get(k) for k in ("id", "state", "archived_until", "wait_since", "wait_note", "pinned", "_pinned",
                                                "prio", "size", "due", "created", "tags", "owner_hint")},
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
            "manual": manual,                      # 사람이 띄울 판 — 「멈춤」이라고 하지 않는다(옛 「지금」 화면도)
            # 물음으로 세운 회차는 세운 뒤 지난 시간이 기다린 시간이다 — 내 차례 안에서 오래 기다린 순에 선다
            "wait_min": end_min if asked else (srow or {}).get("wait_min"), "cost": (srow or {}).get("cost") or "",
            "run": (srow or {}).get("run") or "", "rounds": (srow or {}).get("rounds") or 1,
            "cost_tip": (srow or {}).get("cost_tip") or "",
            "pulse": (srow or {}).get("pulse"),        # 출력 칸 재료 — 옛 목록 캐시의 행에는 없다. 값은 `outpulse.attach` 가 단다
            # 옛 「지금」 갈래(이슈 #1214) — 카드 가르기(now)·멈춤 모양(stall). 할 일·알림함·맡길 거리가 아직 읽는다
            "now": now_k, "stall": stall, "n": (srow or {}).get("n"), "gen": (srow or {}).get("gen"),
            "sstatus": (srow or {}).get("status") or "",
            "last_at": _end_at(srow) or (srow or {}).get("start") or "",
            "member_ids": [m["id"] for m in members], "bg8": ((srow or {}).get("bg") or "")[:8],
            "pending": pending, "grp": grp, "_lx": lx, "_mine_turn": mine_turn,     # 남의 몫이면 문제 행도 「내 차례」로 안 끈다(`_bad_to_me`)
            # 돌아온 다시 챙길 날(`recheck.due` 판정, 이슈 #20147)과 그것이 이 행의 까닭인가 — 차례와 꼬리가 읽는다
            "rc": rc or None, "rc_only": rc_only,
            # 담당(「직접」 = `owner == "me"`)과 팀 담당 — `rows` 가 이 둘로 「내가 할 일」 표식 `direct` 를 단다(이슈 #20152 판 1)
            "owner": issue.get("owner") or "", "assignee": issue.get("assignee") or "", **_pc_cells(srow), **_done_defaults()}


def _repair_rid(srow, open_fails):
    """머지 큐 수리 중인 실패 요청의 큐 번호(이슈 #20277) — 대표 세션이 그 요청의 수리 세션(`origin=repair`, 이름 `merge-<큐>-…`)이고 일하는
    중(`work`)이면 그 큐 번호, 아니면 None. 세션 행이 이미 든 재료(`sessionlist._row` 의 `origin`·`label`)만 읽어 DB 를 더 안 읽는다.
    쉬거나 물음에 걸린 수리 세션은 수리 중이 아니다(`merge_queue.repair_state` 의 `repair_idle`)."""
    if not srow or not open_fails or srow.get("origin") != "repair" or srow.get("group") != "work":
        return None
    label = str(srow.get("label") or "")
    return next((int(f["id"]) for f in reversed(open_fails) if label.startswith(merge_queue._repair_label(f["id"]))), None)


def _fail_word(req):
    """열린 머지 실패의 까닭 글(r2 7절) — 「머지 실패 · 관제소 큐 2438 게이트 시험 실패」. 없으면 빈 글."""
    if not req:
        return ""
    import codestage
    key = merge_queue._repo_of(req)
    label = (config.merge_repo(key) or {}).get("label") or key
    return _join("머지 실패", f"{label} 큐 {int(req['id'])} {codestage._fail_short(req.get('detail') or '')}".strip())


def _quiet_resv(turn, now):
    """세션이 조용한 이슈에 걸린 앞날 예약의 글(「#20485 판 3 착지 기다림 · 예약 12-23 09:00」), 없으면 ""(이슈 #20537). 예약을 건 세션이 열린 채
    남으면 갈래가 「도는 중」이라 행이 「조용함」만 말했다. 다른 구성원의 세션이면 갈래가 run 이 아니라 여기 안 온다."""
    resv = turn.get("resv") if turn.get("kind") == "run" else None
    if resv is None or resv.past:
        return ""
    return issuestage.resv_words(reserve.word(resv, now.strftime("%Y-%m-%d")), reserve.tail(resv), turn.get("waits_on"))


def _turn_cell(turn, issue, srow):
    """행의 `turn` 칸 — 갈래, 끊김 코드, 낱말과 짧은 까닭, 사건 예약의 꼬리표, 시각. 시각은 예약이면 그 날짜(사건을 기다리는 예약은 ""), 나머지는 언제부터 내
    차례였나다 — 끊긴 시각, 지난 예약의 날짜, 닫을 차례는 마지막 회차 끝(없으면 이슈 마지막 변경)."""
    k, b, resv = turn["kind"], turn.get("broken") or {}, turn.get("resv")
    if k in ("resv", "past"):
        at = resv.at if k == "resv" else f"{resv.at}T{resv.hm}:00"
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
    return {"verdict": "", "old": False, "fups": [], "fu_open": 0, "fu_missing": False, "handed_to": "", "rep_n": None, "promoted_from": None,
            "rep_last": None, "rep_title": "", "files_n": 0, "sess_n": 0, "mine": "", "talk_href": "",
            "team": False, "exc": False, "ask_iid": None}


def _sess(srow):
    if srow is None:
        return None
    # detail: 세션이 남긴 상태 한 줄 — 「다음 할 일」의 막힘 행이 물은 말 줄로 쓴다(이슈 #1327 결정 30). want: 세션이 글로 물은 문장
    # (이슈 #20698). perm: 열린 권한 요청
    # stop: 화면에서 끌 수 있는 이슈 없는 세션(이슈 #20052·#20729). talk: 대화로 열 수 있는 이슈 없는 세션(이슈 #20544)
    # term: 터미널에서 연 세션의 확인 글 재료(`termend.facts`)
    return {**{k: srow.get(k) for k in ("key", "iid", "bg", "sid", "n", "group", "kind", "live", "start", "ended_at", "detail", "want", "perm", "stop", "talk", "term")},
            **({"drv": srow["drv"]} if srow.get("drv") else {}), **_pc_cells(srow)}


def _pc_cells(srow):
    """다른 PC 의 세션이면 `pc`, 그 PC 가 닿지 않으면 `lost`·`pc_note`·`pc_short` 까지(이슈 #20676, `sessionlist.with_pcs`). 이 PC 의 세션이면 빈 dict 다."""
    return {k: srow[k] for k in ("pc", "lost", "pc_note", "pc_short") if (srow or {}).get(k)}


def _say_lost(row):
    """닿지 않는 PC 의 세션이 일하는 중이던 행 — 표지도 까닭도 「모름」이다. 답할 것, 문제, 기다림이 까닭인 행은 그 까닭을 두고 「일하는 중」 덧말만
    뺀다(까닭 뒤의 「모름 · w1 이 …」은 `flow_view._values` 가 단다). 칸은 마지막 값 그대로다."""
    if row.get("lead") in ("work", "quiet", "") and (row.get("session") or {}).get("group") in ("work", "unknown"):
        row.update(lead="lost", why=pcmark.UNKNOWN, note=[])
    else:
        row["note"] = [n for n in row.get("note") or () if n != issuestage.WORKING]


def _free_row(srow, now=None):
    """이슈 없는 산 세션 — 단계 모름 다섯 조각, 머지 축 없음. 일을 마치고 쉬는 것(`rest`, 이슈 #20052)은 최근 끝남에 「끝남 · 언제 ·
    세션이 남긴 상태」로 서고 `now` 의 돌고 있음(옛 「지금」)에는 안 든다. 판정(`verdict`)은 없다 — 이슈의 뒷일이 아니라 층 뒤에 선다."""
    me = srow.get("group") == "wait"
    kind = srow.get("kind", "")
    rest = kind == "rest"
    end = (srow.get("ended_at") or "") if rest else ""
    term = srow.get("term")
    if term and not me:                 # 터미널에서 연 세션(이슈 #20729) — 무엇인지와 쉰 때를 목록 줄이 이미 말한다
        status = srow.get("status") or ""
    elif rest:
        status = _join("끝남", _ago(end, now), srow.get("detail") or "")
    elif me:
        status = _join("단계 모름", _wait_text(srow))
    else:
        status = _join("단계 모름", _work_text(srow))
    bg = srow.get("bg") or ""
    act = "terminal" if not me else "perm" if _perm_href(srow) else "reply"
    # 배치 세션(이슈 #20277) — 표시 이름이 `batch-` 로 시작한다. 제목은 요약으로 바뀔 수 있어 등록부의 원래 이름(`name`)으로 안다
    # (터미널에서 연 세션의 이름은 폴더에서 나와 우연히 같을 수 있다)
    job = "batch" if str(srow.get("name") or "").startswith(BATCH_HEAD) and not term else ""
    return {"key": "bg-" + bg[:8], "iid": None, "title": srow.get("title") or bg[:8], "free": True, "cwd": srow.get("cwd") or "", "job": job,
            "other": "dec" if kind == "perm" and srow.get("perm") else "",            # 결정 칸이 센다(이슈 #20151)
            "root_id": None, "state": "", "done_at": end, "bucket": "me" if me else "done" if rest else "run",
            "slices": [_cell(n, "d", "세션 끝남") for n in SESSION_PHASES] if rest else slices_of(srow, has_req=False), "arcs": None, "arcs_none": NO_MERGE_FREE,
            "center": "w" if me else "", "prior_fails": 0, "req_n": 0, "req": None, "fail_rid": None,
            "decisions": 0, "step": "쉼" if rest and term else "끝남" if rest else "단계 모름", "status": status, "hot": me,
            # 내 차례(물음에 걸린 산 세션)면 이슈 행처럼 「답하기」(독립 확인 지적), 권한 요청이면 승인 화면
            "action": {"kind": act, "label": ACTION_LABEL[act], "iid": None, "bg": bg, "href": _perm_href(srow),
                       "rid": None, "report": None, "report_iid": None, "dec_iid": None},
            "session": _sess(srow), "kind": kind, "issue": None, "old_relaunch": False, "evidence": {},
            "layer": "", "end_at": "", "next_bg": None, "branch": None,
            "wait_min": srow.get("wait_min"), "cost": srow.get("cost") or "", "run": srow.get("run") or "",
            "rounds": 1, "cost_tip": "", "pulse": srow.get("pulse"),
            # 옛 「지금」 갈래(`now`, 이슈 #1214) — 이슈 없는 산 세션은 물음이면 답 기다림, 그 밖은 돌고 있음
            "now": "ask" if me else "" if rest else "run", "stall": "", "n": srow.get("n"), "gen": srow.get("gen"),
            "sstatus": srow.get("status") or "", "last_at": _end_at(srow) or srow.get("start") or "",
            "grp": {"group": srow.get("group"), "kind": kind, "at": {
                "run": srow.get("start") or srow.get("began") or "",
                "wait": "" if now is None or srow.get("wait_min") is None else
                (now - dt.timedelta(minutes=srow["wait_min"])).isoformat(timespec="seconds")}},
            "member_ids": [], "bg8": bg[:8], "pending": False, "turn": None, "stall_late": False, "ran": 0,
            "rc": None, "rc_only": False, "owner": "", "assignee": "", **_pc_cells(srow), **_done_defaults()}


def _mins(at, now):
    d = sl.kst(at)
    return None if d is None or now is None else max(0, int((now - d).total_seconds() // 60))


def _sort_key(r, order, now):
    """묶음 안 순서. 내 차례: 답할 것이 오래 기다린 순, 그 뒤 다시 띄울 것·닫을 것이 최근 멈춘 순(세션 목록과 같다).
    예약: 이른 날짜 순, 같은 날은 번호 순, 사건을 기다리는 예약은 그 뒤. 진행 중: `/issues` 정렬(순위). 대기: `wait_key`(이슈 #20421). 최근 끝남: 늦게
    닫힌 순. 이슈 없는 행은 묶음 끝."""
    pos = order.get(r["iid"], len(order)) if r["iid"] is not None else len(order) + 1
    if r["bucket"] == "me":
        if r.get("rc_only"):
            return (2,) + recheck.order_key(r["rc"], r["iid"])      # 챙길 차례뿐인 행은 다른 까닭 뒤(판단 8·9)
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
        # 일이 끝난 처음 이슈 행은 일 끝 시각(닫힌 시각보다 늦으면, `rows` 가 단 `work_end`)이 열쇠다(이슈 #20134 판단 55)
        at = r.get("end_at") if r.get("layer") == "round" else (r.get("work_end") or r.get("done_at"))
        return (_VERDICT_RANK.get(r.get("verdict"), len(VERDICTS)), bool(r.get("old")), sl._neg(at or ""), pos)
    if r["bucket"] == "wait":
        return wait_key(r, pos)
    return (0, 0, pos)


def wait_key(r, pos=0):
    """대기 행의 차례 열쇠(이슈 #20421 → #20762) — 급함 › 이른 마감 › 오래된 것 › `/issues` 순위. 이슈 목록 「시작 전」 묶음과 같은 열쇠
    (`issuegroup.start_key`)라 두 차례가 갈리지 않는다. 만든 날이 없는 행은 끝이다."""
    return issuegroup.start_key(r) + (pos,)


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


def _holders(out):
    """이슈 id → 그 이슈를 담은 행(예외 행·이슈 없는 행은 뺀다).
    후속 낱말(`_attach_done`)과 막는 것 형편(`_attach_cause`)이 같이 쓴다."""
    holder = {}
    for r in out:
        if not r["free"] and not r.get("exc"):
            for m in r["member_ids"]:
                holder.setdefault(m, r)
    return holder


def _attach_done(out, *, ffacts, sessions, followups, team, blockers, sess_pending, now, promoted=None):
    """행마다 끝난 행 사실 칸을 채우고 최근 끝남 행에 판정·접이 표식을 단다(정렬·자르기 앞). 담긴 행 지도는 예외 행·이슈
    없는 행을 빼고 짓는다. 세션 수와 대화 주소는 끝난 행
    재료가 없는 행도 `sessions` 로 채운다 — 같은 행이 화면마다 다른 곳을 열지 않게(이슈 #20145)."""
    holder = _holders(out)
    promoted = promoted or {}
    for r in out:
        iid = r["iid"]
        if iid is None:
            continue
        f = ffacts.get(iid)
        team_row = iid in team
        r["team"] = team_row
        # 팀으로 올린 팀 행(이슈 #20404) — 올리기가 리포트·첨부를 이 번호로 옮겨 이 콘솔에 사본이 있다. 판단 34(리포트는 팀 서버가
        # 든다)의 「—」 대신 개인 이슈 때처럼 리포트 수를 세고, 마지막 보낸 글(서버로 안 가는 로컬 표)은 옛 번호 것을 잇는다
        old = promoted.get(iid) if team_row else None
        r["promoted_from"] = old
        r["sess_n"], sid8 = (f["sess_n"], f["sid8"]) if f is not None else sessions.get(iid, (0, ""))
        if f is not None:
            r.update(mine=f["mine"] or (ffacts.get(old) or {}).get("mine") or "", files_n=f["files_n"],
                     rep_last=f["rep_last"], rep_title=f["rep_title"])
        r["rep_n"] = None if team_row and old is None else (f["rep_n"] if f is not None else 0)
        r["talk_href"] = talk_href(iid, sid8)
        left_fu = False
        if not team_row:
            # 남겨 둔 것(띄우기 전에는 일의 끝을 막지 않는다)은 후속으로 치지 않는다 — 치면 일이 끝난 처음 이슈가 「띄울 차례」로
            # 올라간다(이슈 #20134 decisions.md 11절, 판단 54 에서 버린 꼴)
            left = set((r.get("work") or {}).get("left") or ())
            left_fu = any(fid in left for fid, _v in followups.get(iid, ()))
            fups = [followup_word(fid, via, ffacts.get(fid), holder.get(fid), blockers=blockers.get(fid, ()),
                                  sess_pending=sess_pending) for fid, via in followups.get(iid, ()) if fid not in left]
            fups.sort(key=lambda x: (FU_RANK[x["k"]], x["id"]))
            r["fups"] = fups
            r["fu_open"] = sum(1 for x in fups if x["state"] in ("open", "doing"))
        if r["bucket"] != "done":
            continue
        r["verdict"] = verdict_of(r["fups"], round_end=r.get("layer") == "round", team=team_row)
        if r.get("layer") == "closed":
            # 인계가 가리킨 것이 남겨 둔 것뿐이면 찾은 것이다 — 후속에서 뺐다고 「못 찾음」이라 하지 않는다(이슈 #20134 경우 5)
            # 받은 이슈가 없어도 사람 몫·머지 큐로 넘긴 인계는 받은 곳이 있다(이슈 #20416) — `handed_to` 에 그 갈래를 싣고 못 찾음이 아니다.
            # 행 열쇠 `recv` 는 받은 요청의 보낸 사람이라 쓰지 않는다 — 끝남 기본값이 그것을 빈 값으로 덮어 받은 요청이 사라졌다(이슈 #20417)
            handed = (f or {}).get("recv") or "" if not team_row and not r["fups"] else ""
            r["handed_to"] = handed
            r["fu_missing"] = (not team_row and not r["fups"] and (f or {}).get("end_kind") == "인계"
                               and not left_fu and not handed)
            r["old"] = r["verdict"] in ("launch", "check") and _older(r.get("done_at"), now)


def rows(issues, sess_rows, merges, dcounts, *, today, now, reports=None, blockers=None, branches=None,
         viewer=None, sess_users=None, pending=None, exceptions=None, followups=None, ffacts=None,
         team=None, sess_pending=False, cards=frozenset(), sessions=None, stages=None, repo_of=None, works=None,
         free_scope=None, kids=None, login="", models=None, model_dflt=("", ""), block_sess=None, promoted=None,
         pc_waits=None, dec_times=None, cap=DONE_CAP):
    """재료 → 작업 흐름 행 목록(묶음 순, 묶음 안 정렬까지). 순수 함수.

    issues: `collapse_chains` 를 거친 사슬 대표 행(정렬 그대로). `_members`(사슬 구성원 [{id, state, done_at}])가
      있으면 세션과 요청을 구성원 id 로 붙인다 — 없으면 행 자신만.
    sess_rows: `sessionlist.list_rows_with_hidden` 행. merges: `tracker.merge_reqs` **전체**(해소 판정이 전체 행을 본다).
    cards: 결정 칸이 세는 질문 카드의 이슈 id(`_card_issues`).
    dcounts: 이슈 id → 열린 결정 수. today: `YYYY-MM-DD`(대기 행 나이 `_attach_wait` 만 쓴다 — 최근 끝남은 날짜로 자르지 않는다, 이슈 #1116).
      now: 지역 시각 datetime(「N분 전」).
    reports: 이슈 id → 최신 리포트 id. blockers: 이슈 id → 미완 선행 id 목록.
    branches: 요청 없는 사슬 대표 id → `links.BranchOf`(이슈 #1119 — `collect` 의 `_branches`). 없으면 그 행은 바로가기가 없다.

    viewer: 보는 사람의 `user.id` — 팀 모드만 준다. 그 이슈의 마지막 세션을 시킨 사람(`sess_users`)이나 `owner_user`
      가 보는 사람인 행만 「내 차례」에 담고, 둘 다 없으면 모두에게 담는다. None(개인 모드)이면 거르지 않는다.
    sess_users: 이슈 id → `(마지막 세션 id, 그 세션을 시킨 사람)` (`last_session_users`). 사슬은 구성원 가운데 세션 id 가
      가장 큰 쪽이 마지막이다.

    pending: 이슈 id → 밀어 두지 않은 열린 결정 수(`open_decision_counts(pending_only=True)`). 주면 「답하기」 행의 열린 결정이
      모두 밀어 둔 것일 때 `deferred` 를 참으로 단다 — 차례별 행 꼬리 앞 낱말을 흐리게 칠 재료다(#2280 판단 87). None 이면 늘 거짓.
      행의 `ask_iid` 도 이 수로 정한다(None 이면 `dcounts`) — 밀어 두지 않은 결정이 있는 가장 늦은 구성원, 없으면 None. 「답하기」의
      `dec_iid` 와 다르다: 그것은 도는 세션 행에서 비고 밀어 둔 결정까지 센다(이슈 #20145 판단 4).
    sessions: 이슈 id → (띄운 세션 수, 가장 나중 세션 앞 8자)(`donefacts.sessions`) — `ffacts` 에 없는 행의 `sess_n`·`talk_href`.
    stages: 이슈 id → 단계 재료(`_stage_facts` — `issuestage.judge` 의 f 에서 sess_n·live·closed 를 뺀 것). 주면 행의 이슈가 든 것마다
      `stage`(단계)와 `own_code`(그 이슈 자신의 끝남 뒤 단계)를 싣는다(이슈 #20145 r2 4절). 행마다 앞자리 표지 `lead`·까닭 `why`·덧말 `note`
      는 재료와 상관없이 싣는다(6·7절).
    pc_waits: 이슈 id → 그 이슈의 시험이나 머지 게이트의 PC 기다림(`_pc_waits` — `collect`·`one` 이 싣는다, 이슈 #20631·#2669). 구성원의
      것도 행의 까닭이 된다.
    dec_times: 이슈 id → 열린 결정의 시각(`tracker.open_decision_times`) — 묶음 판정 재료 `grp` 의 「기다린 시작」이다(이슈 #20762).
    repo_of: 이슈 id → 범위 키(`repos.scopes_of`, 이슈 #20179 판 3 — `collect` 가 모은다). 행마다 `repo` 를 단다 — 이슈 행은 그 이슈
      (`iid`)의 범위, 이슈 없는 세션 행은 `repos.NO_ISSUE`. 안 주면(시험) 이슈 행의 `repo` 는 None 이고 범위로 세는 쪽(`menucount`)이 던진다.
    free_scope: 이슈 없는 세션 행의 작업 폴더(`cwd`) → 범위 키 함수(`repos.dir_scope_fn`, 이슈 #20179 판 4 — `collect` 가 꽂는다). 안 주면 이슈 없는 행은
      `repos.NO_ISSUE`. 폴더를 못 읽은(빈 `cwd`) 행도 함수가 `NO_ISSUE` 를 낸다.

    끝난 행 재료(이슈 #2417 — `collect(done_facts=True)`·`one` 만 준다, 옛 「지금」 재료는 주지 않는다 · 판단 33):
    exceptions: 사슬 접기 예외 행의 이슈 dict 목록(`_members` 는 자기 하나). 사슬 행과 따로 짓는다 — 세션 없이, 요청·결정은
      자기 것만, `exc` 참. 최근 끝남에 서지 않는 예외 행(자기 결정·요청이 남은 닫힌 구성원)은 버린다 — 그 일은 사슬 행이 진다.
    followups: 행 이슈 id → [(후속 id, via)]. ffacts: 이슈 id → `donefacts.facts` 사실. team: 팀 번호대 id 집합.
    sess_pending: 세션 목록 첫 수집 중 — 진행 사슬은 진행 중에 「세션 상태 받는 중」(판단 30), doing 후속은 「진행 중」.

    최근 끝남의 끝(end) 판정 닫힌 행만 갈래·누가 바랐나(`auto`)마다 늦게 닫힌 `DONE_CAP` 개를 싣고, 실은 끝 행마다 잘린 수를 `closed_more` 에 단다(그림이
    「더 보기」를 그린다). 띄울 차례·후속 확인은 자르지 않는다 — 7일 넘은 닫힌 행은 `old` 로 층 끝 접이에 든다. cap: 그 상한 — 부르는 쪽이 이미 고른
    행이면 None 으로 자르지 않는다(`closed_rows`).

    works: 이슈 id → 일 요약 dict(`workspan.index`, 이슈 #20134 — `collect(done_facts=True)` 만 준다). 행마다 `work`(그 행 이슈의 요약
    또는 None)를 싣는다. 닫혔는데 일이 안 끝난 처음 이슈 행(`work_wait` 참, 판단 41·45)은 최근 끝남에 서지 않고 막는 것 가운데 가장 앞
    묶음(내 차례 → 진행 중 → 예약 → 대기)의 첫 막는 것 줄 바로 위에 선다 — 막는 것이 목록에 없으면 대기 맨 위. 묶음 수에는 안 든다
    (`flow_view._counts_in`). 일이 끝난 처음 이슈 행은 최근 끝남 차례와 `DONE_CAP` 자르기를 일 끝 시각(`work_end`)으로 잰다(판단 55).

    kids: 이슈 id → 하위 이슈 목록(`kids_of`, 이슈 #20284 2회차 — `collect(done_facts=True)`·`one` 이 준다). 행마다 `kids`(그 행 이슈의 목록,
    없으면 [])를 싣는다 — 펼친 자리·시트와 판의 「관련 이슈」 묶음(`flow_view.rel_items`)의 재료다.

    login: 이 콘솔 사람의 팀 아이디(`setting` `team.login`, `collect` 가 싣는다). 행마다 `direct`(이슈 #20152 판 1 — 담당 「직접」이고 팀
    담당이 비었거나 나다, `mine.is_direct`)를 단다. 이슈 없는 세션 행은 늘 거짓이다. 그 행이 서는 탭은 `tab_key` 다.

    models·model_dflt·block_sess(이슈 #20361 — `collect` 가 싣는다): `models_of` 값 · 설정 `launch.model`·`launch.effort` 값쌍 ·
    막는 번호 → `donefacts.sessions` 값(목록에 행이 없는 막는 것의 세션 수). 행마다 `handoff_block`·`blocked`·`cause`(`_attach_cause`)와
    `model`·`model_dflt`(`_attach_model`)를 단다. 막힌 행(`blocked`)의 앞자리 표지 `lead` 는 문제(`bad`)가 아니면 `"block"` 이다."""
    reports, blockers, branches = reports or {}, blockers or {}, branches or {}
    sess_users = sess_users or {}
    works = works or {}
    superseded = merge_queue.superseded_fn(merges)
    lanes, said = {}, {}                    # 자동 차례 요청 → 그 저장소 줄의 몇 번째인가
    for m in sorted((m for m in merges if m["state"] == "approved"), key=tracker.merge_lane_key):
        k = merge_queue._repo_of(m)
        lanes[m["id"]] = said[k] = said.get(k, 0) + 1
    owner = {}
    for i in issues:
        if i.get("_work_keep"):
            continue                       # 사슬에서 떼어 낸 처음 이슈 행 — 그 이슈의 세션·요청은 사슬 행이 진다(`_carry`)
        for m in _members(i):
            owner[m["id"]] = i["id"]
        for m in i.get("_carry") or ():
            owner[m] = i["id"]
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
                           sess_pending=sess_pending,
                           own=any(_own_wait(s, i, dcounts if pending is None else pending, cards) for s in mine))
        r["deferred"] = (pending is not None and r["action"]["kind"] == "answer"
                         and not sum(pending.get(x, 0) for x in ids))
        # 고정(이슈 #20011) — 그리는 층(`flow_view.render_list`)이 맨 위 고정 구획으로 뽑는다. bucket 은 그대로다(옛 「지금」 화면도
        # 이 행을 썼다). 사슬은 구성원 any(`_pinned`), 차례는 고정 구성원 최솟값(`_pin_rank`). 사슬 행 밖(예외·이슈 없음·멈춤)엔
        # 키가 없다 — 읽는 쪽은 `r.get("pin")`
        r["pin"] = bool(i.get("_pinned") or i.get("pinned"))
        r["pin_rank"] = i.get("_pin_rank", i.get("pin_rank"))
        # 세션이 연 이슈(이슈 #20259 설계 4.4) — 사슬은 `tracker.collapse_chains` 가 모은 `_auto`(구성원 모두 auto), 사슬 밖 행은 제 값.
        # 그리는 층(`flow_view.row_html`)이 이 행 꼬리 맨 앞에 「세션이 연」을 달고 제목을 흐린다(이슈 #20413 — 접힌 구획은 걷었다).
        # `auto_from` 은 만든 세션이 일하던 이슈(`from_id`), 없으면 부모(`parent_id`) — 꼬리 툴팁·판 머리의 「#N 에서」(판 C 판단 5).
        # 사슬 행 밖(예외·이슈 없음·멈춤)엔 키가 없다
        r["auto"] = bool(i.get("_auto", tracker.is_auto(i)))
        r["auto_from"] = (i.get("from_id") or i.get("parent_id")) if r["auto"] else None
        out.append(r)
    out += _exception_rows(exceptions or (), merges, dcounts, reports, blockers, pending, superseded=superseded,
                           now=now, viewer=viewer, sess_users=sess_users)
    out += [_free_row(s, now) for s in frees]
    asks = dcounts if pending is None else pending
    for r in out:
        r["ask_iid"] = max((x for x in r["member_ids"] if asks.get(x, 0) > 0), default=None)
        _attach_group_facts(r, asks, dcounts, dec_times or {}, lanes)
        r["direct"] = not r["free"] and mine_model.is_direct(r.get("owner", ""), r.get("assignee", ""), login)
        r["repo"] = ((free_scope(r["cwd"]) if free_scope else repos.NO_ISSUE) if r["iid"] is None
                     else None if repo_of is None else repo_of.get(r["iid"]))
        w = works.get(r["iid"]) if r["iid"] is not None else None
        r["work"] = w
        r["kids"] = list((kids or {}).get(r["iid"], ())) if r["iid"] is not None else []
        r["work_wait"] = w is not None and workspan.pill_word(w, r["iid"]) is not None
        r["work_end"] = ""
        if w is not None and w["end"] and r["iid"] == workspan.brief_first(w) and r.get("layer") == "closed":
            r["work_end"] = max(w["end"], r.get("done_at") or "")
    waits = [r for r in out if r["work_wait"]]
    for r in waits:
        # 자리 판정은 행을 다 지은 뒤(묶음은 행을 지을 때 정해진다) — 판정 층(`verdict`)·끝 줄 셈을 타지 않게 정렬 앞에서 옮긴다
        anchors = [x for x in out if _blocks_row(x, r)]
        r.update(bucket=min((x["bucket"] for x in anchors), key=_WAIT_RANK.get, default="wait"), layer="", hot=False)
    _attach_done(out, ffacts=ffacts or {}, sessions=sessions or {}, followups=followups or {}, team=team or set(), blockers=blockers,
                 sess_pending=sess_pending, now=now, promoted=promoted or {})
    _attach_lead(out, stages, pc_waits)
    for r in out:
        # 인계로 닫혔는데 받은 이슈를 못 찾았다(이슈 #20361) — 「#N 으로 넘김」은 찾은 것이다. `own_code` 는 `_attach_lead` 가 세운다
        r["handoff_block"] = bool(r.get("fu_missing")) and not re.fullmatch(
            r"#\d+ 으로 넘김", ((r.get("own_code") or {}).get("word") or ""))
        r["blocked"] = bool(r["work_wait"] or r["handoff_block"])
        if r["blocked"] and r.get("lead") != "bad":
            # 앞자리는 막힘(일이 끝나기를 기다리거나 받은 이슈를 모른다). 「일 아직」 행의 꼬리는 조각(`workspan.list_frag` — 「이슈
            # 닫힘 MM-DD HH:MM」까지)이 다 말하니 닫힌 행의 「닫힘 n 전」을 겹쳐 쓰지 않는다. 문제(배포 실패 등)는 그대로 둔다 — 그 글이 더 급하다
            r["lead"] = "block"
            # 제 열린 결정은 이 행만 지니(이슈 #20657) 그 까닭은 남긴다 — 지우면 목록 어디에도 그 결정이 안 선다
            if r["work_wait"]:
                r.update(why=r["why"] if r["ask_iid"] is not None else "", note=[])
    _attach_cause(out, block_sess or {})
    _attach_model(out, models or {}, model_dflt)
    _attach_wait(out, today)
    order = {i["id"]: n for n, i in enumerate(issues)}
    rank = {b: n for n, (b, _l, _m) in enumerate(BUCKETS)}
    # 「일 아직」 행은 그 묶음 차례 열쇠로 재지 않는다 — 닫힌 행이라 예약 열쇠(`turn`)·내 차례 열쇠가 없고, 자리는 `_place_waits` 가
    # 막는 것 줄로 정한다(정렬 뒤 다시 끼운다)
    out = [r for r in out if not r["work_wait"]]
    out.sort(key=lambda r: (rank[r["bucket"]],) + _sort_key(r, order, now))
    # 상한은 끝 판정 닫힌 행에만 건다 — 회차 끝·띄울 차례·후속 확인은 7일 안 전부라 닫힌 사슬이 많아도 밀려나지 않는다
    # (이슈 #1117 → #2417 판단 14)
    # 고정한 닫힌 이슈는 세지도 자르지도 않는다(이슈 #20011) — 고정 구획에 서는 행이라 늦게 닫힌 순 상한 밖이어도 남는다
    # 인계로 막힌 행(`handoff_block`)도 같다(이슈 #20361) — 잘리면 막힘 탭에도 안 선다
    done = [r for r in out if r["bucket"] == "done" and r.get("layer") == "closed" and r.get("verdict") == "end"
            and not r.get("pin") and not r.get("handoff_block")]
    # 상한은 갈래마다 센다(이슈 #20145 r2 판단 36 → #20152 판 1) — 작업 이슈가 하루 수십 건 닫혀도 닫힌 기술지원 창·직접 이슈가
    # 밀려나지 않게. 갈래는 `tab_key`(`flow_view.tab_of` 가 부르는 같은 한 곳)다
    # 세션이 연 행(`auto`)과 사람 쪽 행도 따로 센다(이슈 #20259 판 C 리뷰, 구획을 걷은 #20413 뒤에도 둔다) — 한 셈이면 세션이 연
    # 끝남이 몰릴 때 상한을 다 먹어 사람이 닫은 이슈가 최근 끝남·끝남 탭에서 잘린다
    cut = set()
    for key in [(k, a) for k in TAB_KEYS for a in (False, True)]:
        part = [r for r in done if (tab_key(r), bool(r.get("auto"))) == key]
        keep = len(part) if cap is None else cap
        cut |= {id(r) for r in part[keep:]}
        for r in part[:keep]:
            r["closed_more"] = max(0, len(part) - keep)
    out = [r for r in out if id(r) not in cut]
    if waits:
        out = _place_waits(out, waits)
    return out


# 행의 갈래 열쇠(이슈 #20145 판 3 → #20243 판 3 → #20152 판 1) — 이슈 화면 탭은 작업·내가 할 일 둘(`flow_view.TABS`)이고, 조수(`sec`)·
# 기술지원(`field`) 행은 이슈 목록에 안 서고 거를 때 끝 층에만 선다(기술지원 창 목록은 `/field`). `DONE_CAP` 은 갈래마다 센다
TAB_KEYS = ("work", mine_model.TAB, "field", "sec", "job")
# 배치 세션의 표시 이름 머리(`batch._launch_session` 의 `batch-<잡 키>`) — 이슈 없는 산 세션 가운데 이 머리가 붙은 것이 배치 세션이다(이슈 #20277)
BATCH_HEAD = "batch-"


def tab_key(row):
    """행의 갈래 — 조수·임시 조수 태그(`sec`)면 `"sec"`, 태그 「기술지원」(`field`)이면 `"field"`, 배치 세션과 자동 수리 이슈(`job`, 이슈 #20277)면
    `"job"`, 「내가 할 일」에 서는 직접 이슈(`mine.on_tab`)면 `"mine"`, 그 밖(제목만 「[기술지원]」, 일반 이슈 없는 세션 포함)은 `"work"`. 분류는 이
    한 곳이다 — 갈래마다 `DONE_CAP` 자르기(`rows`)와 그리는 탭(`flow_view.tab_of`)이 같이 쓴다."""
    if row.get("sec"):
        return "sec"
    if row.get("field"):
        return "field"
    if row.get("job"):
        return "job"
    return mine_model.TAB if mine_model.on_tab(row) else "work"


# 「일 아직」 행이 서는 묶음 차례(판단 45 — 「한 사슬에 신호가 여럿이면 앞 묶음이 이긴다」와 같다). 최근 끝남은 없다
_WAIT_RANK = {"me": 0, "run": 1, "lim": 2, "resv": 3, "wait": 4}


def _blocks_row(x, w):
    """행 `x` 가 「일 아직」 행 `w` 의 막는 것을 담은 자리인가 — 그 행 이슈나 접힌 사슬 구성원이 막는 것이다. 고정 행(고정 구획에
    선다)·다른 「일 아직」 행·최근 끝남 행은 자리가 아니다."""
    if x is w or x.get("work_wait") or x.get("pin") or x["bucket"] not in _WAIT_RANK or x["iid"] is None:
        return False
    return bool(set(x["member_ids"]) & set(w["work"]["blocking"]))


_BUCKET_RANK = {b: n for n, (b, _l, _m) in enumerate(BUCKETS)}


def _place_waits(rest, waits):
    """「일 아직」 행(`waits`, 처음 이슈 번호 차례)을 정렬된 `rest` 에서 그 묶음의 첫 막는 것 줄 바로 위에(막는 것이 목록에 없으면 묶음
    맨 위) 끼운다(판단 45). 같은 자리를 둘이 받으면 번호 차례로 선다."""
    rest = list(rest)
    for w in sorted(waits, key=lambda r: r["iid"]):
        at = next((n for n, x in enumerate(rest) if x["bucket"] == w["bucket"] and _blocks_row(x, w)), None)
        if at is None:
            at = next((n for n, x in enumerate(rest)
                       if not x.get("work_wait") and _BUCKET_RANK[x["bucket"]] >= _BUCKET_RANK[w["bucket"]]), len(rest))
        rest.insert(at, w)
    return rest


def _pc_waits(conn, now):
    """이슈 id → PC 기다림 — `rows` 의 `pc_waits` 재료. 목록과 상세가 같은 값을 받는다.

    값은 `linewords.issue_words` 에 그 이슈 번호 `iid` 를 더한 사전이다(도는 것도 든다, 이슈 #2669). 줄은 여기서 한 번만 읽고, 못 읽으면
    비운다 — 행은 다음 까닭을 말한다."""
    line = linestate.safe(conn, now.timestamp())
    if line is None:
        return {}
    try:
        # 사슬 행은 이슈 여럿을 한 줄로 말한다(`_attach_lead`) — 도는 시험, 불린 것, 앞 번호가 먼저다
        rank = {}
        for r in sorted(line["running"], key=lambda r: r["state"] != "run") + line["waiting"]:
            for i in r["issue_ids"]:
                rank.setdefault(i, len(rank))
        return {i: {**linewords.issue_words(i, line), "iid": i, "rank": n, "sent": linewords.sent_runs(i, line)} for i, n in rank.items()}
    except Exception as e:                              # noqa: BLE001 — 꼬리 글 하나가 이슈 화면을 죽이면 안 된다
        print(f"flow._pc_waits: 시험 줄 글을 못 지었다({type(e).__name__}: {e})", file=sys.stderr, flush=True)
        return {}


def _attach_group_facts(r, asks, dcounts, dec_times, lanes):
    """묶음 판정 재료(`grp`)에 행을 다 지어야 아는 것을 더한다 — 답할 결정과 미룬 결정의 수와 시각, 머지 줄의 차례, 「일 아직」으로 옮기기 전의
    bucket(`own`: 닫힌 이슈가 스스로 도는지 묻는지는 막는 이슈의 묶음으로 덮이면 모른다)."""
    g, ids = r["grp"], r["member_ids"]
    g["own"] = r["bucket"]
    g["ask_n"] = sum(asks.get(x, 0) for x in ids)
    g["put_n"] = sum(dcounts.get(x, 0) for x in ids) - g["ask_n"]
    times = [dec_times[x] for x in ids if x in dec_times]
    g["at"].update(decision=min((t["ask"] for t in times if t["ask"]), default=""), put=max((t["put"] for t in times), default=""))
    g["lane"] = lanes.get(r["req"]["id"]) if r["req"] and r["req"]["state"] == "approved" else None


def _attach_lead(out, stages, pc_waits=None):
    """행마다 앞자리 표지·까닭·덧말(`issuestage.lead`)과, 재료가 있으면 단계(`issuestage.judge`)를 싣는다(이슈 #20145 r2 4~7절)."""
    for r in out:
        x = r.pop("_lx", None)
        mine = r.pop("_mine_turn", True)
        if x is None:                       # 이슈 없는 세션 — 단계 열은 비고, 꼬리는 「단계 모름」 앞 낱말을 뺀 세션 글이다
            k = "me" if r["bucket"] == "me" else "done" if r["bucket"] == "done" else (
                "quiet" if (r.get("sstatus") or "").startswith("조용함") else "work")
            st = r.get("status") or ""
            why = st[len("단계 모름 · "):] if st.startswith("단계 모름 · ") else st
            if k == "done" and (r.get("session") or {}).get("term"):
                k = ""                      # 터미널에서 연 세션은 쉬어도 켜져 있다(이슈 #20729) — 「끝남」 표지를 달지 않는다
            r.update(lead=k, why=issuestage.work_words(why) if k == "work" else why, note=[], closed=False, field=False,
                     sec=False, sec_key=None, asks=k == "me")
            if r.get("lost"):
                _say_lost(r)
            continue
        x["deferred"] = bool(r.get("deferred"))
        w = min((pc_waits[m] for m in r["member_ids"] if m in pc_waits), key=lambda w: w["rank"], default=None) if pc_waits else None
        r["line_words"] = {k: v for k, v in w.items() if k not in ("rank", "sent")} if w else None
        r["sent_runs"] = [s for m in r["member_ids"] for s in (pc_waits.get(m) or {}).get("sent", ())] if w else []      # 세션이 보낸 시험(이슈 #20908)
        x["pc_wait"] = r["pc_wait"] = w["text"] if w else ""
        x["pc_run"] = bool(w) and w["work"]
        r["lead"], r["why"], r["note"] = issuestage.lead(x)
        r["asks"] = issuestage.asks(x)
        r["grp"]["pc"] = ("run" if x["pc_run"] else "wait") if x["pc_wait"] else ""
        if r.get("lost"):
            _say_lost(r)
        r.update(closed=x["closed"], closed_text=x["closed_text"], field=x["field"], sec=bool(x.get("sec")),
                 sec_key=x.get("sec_key"), job=x.get("job") or "")
        _bad_to_me(r, mine)                 # 단계 재료 없이 센 수(`menucount.issue_count`)와 목록이 같은 행을 같은 구획에 세운다(판 3 리뷰)
        f = (stages or {}).get(r["iid"]) if stages is not None else None
        if f is None:
            continue
        own = r.get("issue") or {}
        r["own_code"] = f.get("code")
        r["ledger"] = f.get("pans") or []
        r["stage"] = issuestage.judge(dict(f, sess_n=r.get("sess_n") or 0, closed=own.get("state") == "done",
                                           live=bool((r.get("session") or {}).get("live"))
                                           and (r.get("session") or {}).get("iid") == r["iid"]))
        said = r["lead"]
        issuestage.finish(r)
        r["grp"]["ship"] = said != "bad" and r["lead"] == "bad" and not r["closed"] and mine      # 단계 재료가 있는 목록만 아는 배포 실패
        _bad_to_me(r, mine)                 # 구획을 정할 때 안 보던 배포 실패(`finish`) — 단계 재료가 있는 목록에만 선다


def _one_cause(iid, holder, block_sess):
    """막는 번호 하나의 형편 `{"id", "word", "rank"}`(이슈 #20361 6절 — 시안 `oneCause`). 차례가 작을수록 사람 손이 급하다.
    그 번호를 담은 행의 표지(`lead`)와 까닭 첫 마디를 읽고, 목록에 행이 없으면 세션 수(`block_sess`)로 가른다."""
    h = holder.get(iid)
    if h is None:
        return {"id": iid, "word": "멈춤", "rank": 3} if (block_sess.get(iid) or (0, ""))[0] else {
            "id": iid, "word": "안 띄움", "rank": 6}
    k = h.get("lead") or ""
    head = ((h.get("why") or "").split(" · ")[0]).strip()
    if k == "bad":
        return {"id": iid, "word": head or "문제", "rank": 0}
    if k == "me":
        return {"id": iid, "word": head or "내 차례", "rank": 1}
    if k == "block":
        return {"id": iid, "word": "막힘", "rank": 2}
    if k in ("wait", "lim"):
        return {"id": iid, "word": head or issuestage.MARKS[k][1], "rank": 4}
    if k in ("work", "quiet"):
        return {"id": iid, "word": issuestage.MARKS[k][1], "rank": 5}
    return {"id": iid, "word": "멈춤", "rank": 3} if h.get("sess_n") else {"id": iid, "word": "안 띄움", "rank": 6}


def _attach_cause(out, block_sess):
    """막힌 행(`blocked`)마다 첫 꼬리 값 재료 `cause` = `{"id": int|None, "word": str, "rank": int, "n": int, "title": str}` 를 싣는다(이슈 #20361 6절).
    「일 아직」 행은 막는 번호(자기 뺀 `work["blocking"]`)마다 형편을 내 가장 급한 하나(같으면 작은 번호)와 전체 수 `n` 이다. 제목은 그 번호가
    대표인 행이나 하위 이슈 재료에서 찾고, 사슬에 접힌 구성원이라 모르면 빈 글이다(사슬 행의 제목은 다른 이슈의 것이다). 인계로 막힌
    행은 `{"id": None, "word": "받은 이슈 모름", "rank": 3, "n": 1}`. 막힌 행이 아니거나 막는 번호가 자기뿐이면 None. 모든 행의
    `lead`·`blocked` 가 선 뒤 한 번 부른다 — 막는 번호의 행이 막힘 행일 수 있다."""
    holder = _holders(out)
    for r in out:
        r["cause"] = None
        if not r["blocked"]:
            continue
        if r["work_wait"]:
            nums = sorted(set((r.get("work") or {}).get("blocking") or ()) - {r["iid"]})
            if not nums:
                continue
            got = sorted((_one_cause(n, holder, block_sess) for n in nums), key=lambda c: (c["rank"], c["id"]))
            top = got[0]["id"]
            row, kid = holder.get(top) or {}, next((k for k in r.get("kids") or () if k["id"] == top), {})
            r["cause"] = dict(got[0], n=len(got), title=(row.get("title") if row.get("iid") == top else kid.get("title")) or "")
        else:
            r["cause"] = {"id": None, "word": "받은 이슈 모름", "rank": 3, "n": 1}


def issue_facts(r):
    """행 → `delegate_model` 함수에 넘기는 이슈 꼴(`r["issue"]` + 행 주인)."""
    return {**r["issue"], "owner": r.get("owner") or ""}


def _attach_wait(out, today):
    """대기 행의 재료(이슈 #20421) — 만든 날·나이·맡길 거리 갈래. 갈래는 `/delegate` 와 같은 판정이다(`delegate_model.classify`).
    `delegate_model` 이 이 모듈을 싣으므로 늦게 싣는다."""
    import delegate_model
    try:
        day = dt.date.fromisoformat(str(today or "")[:10])
    except ValueError:
        day = None
    for r in out:
        iss = r.get("issue")
        if r["iid"] is None or not iss:
            r.update(created="", age=None, dg="")
            continue
        facts = issue_facts(r)
        r["created"] = iss.get("created") or ""
        r["age"] = delegate_model.age_days(r["created"], day) if day and r["created"] else None
        r["dg"] = delegate_model.classify(facts)


def _attach_model(out, models, model_dflt):
    """행마다 `model` = `{"m", "e", "src"}`(없으면 None)와 `model_dflt`(설정 `launch.model`·`launch.effort` 와 같은가)를 싣는다(이슈 #20361
    판단 14). 행 구성원의 마지막 회차(created, id 가 가장 큰 것)의 값(`src="last"`)이고, 회차가 하나도 없으면 그 행 이슈에 맞춘 값(`src="preset"`).
    마지막 회차의 model 이 빈 값(붙인 회차)이면 모름이라 None — 앞 회차 값으로 채우지 않는다(승계 회차는 `models_of` 가 이미 앞 세대 값을
    이었다). effort `-`(지정 안 함)는 빈 값이다."""
    dm, de = model_dflt[0] or "", ("" if model_dflt[1] == "-" else model_dflt[1] or "")
    for r in out:
        r["model"], r["model_dflt"] = None, False
        iid = r["iid"]
        if iid is None:
            if drv := (r.get("session") or {}).get("drv"):
                r["drv"] = drv
            continue
        ran = max((models[m] for m in r["member_ids"] if m in models and models[m]["last"]), key=lambda x: x["last"], default=None)
        last = ran and ran["last"]
        if ran and ran.get("drv"):
            r["drv"] = ran["drv"]           # Claude 밖 구동기로 돈 행만 단다
        if last is not None:
            m, e, src = last[2], last[3], "last"
        else:
            m, e = (models.get(iid) or {}).get("preset", ("", ""))
            src = "preset"
        e = "" if e == "-" else e
        if not m:
            continue
        r["model"] = {"m": m, "e": e, "src": src}
        r["model_dflt"] = (m, e) == (dm, de)


def _bad_to_me(r, mine=True):
    """안 닫힌 이슈의 문제 행은 고정이 아니면 모두 「내 차례」에 선다(r2 8.2). 닫힌 이슈의 배포 실패는 최근 끝남에 남고 수에 안 든다.
    표지 판정(`issuestage.lead`) 바로 뒤에 한 번 — 단계 재료 없이 세는 메뉴 수(`menucount.issue_count`)도 같은 행을 옮긴다 — 그리고
    단계 손질(`finish`) 뒤에 한 번 더 부른다(배포 실패는 목록만 — 받아들인 맞바꿈). 도는 머지는 끊긴 회차를 이긴다(`_row_for_issue`
    구획 규칙) — 표지 판정도 도는 머지의 끊김을 문제로 안 보니(`issuestage._problems`) 여기서 그 행을 「내 차례」로 끌어오지 않는다.
    팀 모드에서 남의 몫(`mine_turn` 거짓, `_turn_is_mine`)은 끌어오지 않는다 — 「내 차례」 구획 규칙(`_row_for_issue`)과 같다(이슈 #20272)."""
    if r["lead"] == "bad" and not r["closed"] and mine:
        r["bucket"] = "me"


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


# ── 재료 모으기 ─────────────────────────────────────────────────────────────

def mark_reserved(conn, issues):
    """이슈마다 한 줄인 목록(만든 순)의 재료(이슈 #20018) — 이슈 dict 마다 `_turn` 을 싣고, 그 이슈 자신의 갈래가 예약이면 `_resv` 를 단다.
    세션은 세션 목록 캐시에서 기다리지 않고 읽는다."""
    taken = sl.list_taken()
    (srows, notes, _hidden), stale = sl._assembled(False, None, wait=False)
    attach_turns(conn, issues, sl.live_rows(srows, notes, sl.list_state(stale)), dt.datetime.now().strftime("%Y-%m-%d"), taken)
    for i in issues:
        if i.get("state") != "done" and (i.get("_turn") or {}).get("kind") in TURN_RESV:
            i["_resv"] = True
    return issues


def bucket_if(conn, row, turn, *, now):
    """이 이슈의 갈래만 `turn`(`chain_state.kind_of` 꼴)으로 바뀌었다고 치면 차례별 보기의 어느 묶음인가 — 예약 창이 누르기 전에 말한다.
    그 행이 진 닫힌 구성원, 세션, 머지, 결정은 지금 그대로다."""
    (srows, _notes, _hidden), _stale = sl._assembled(False, None, wait=False)
    keep = frozenset(workspan.pending_in(conn, tracker.chain_of(conn, row["id"])))
    rep = next((r for r in tracker.collapse_chains(conn, [dict(row)], keep=keep) if r["id"] == row["id"]), {})
    fold = rep.get("_fold") or ({m["id"] for m in tracker.chain_of(conn, row["id"])} if rep else {row["id"]})
    ms = [{"id": m, "state": st, "done_at": d} for m, (_r, st, d) in tracker.chain_index(conn).items() if m in fold]
    got = rows([dict(row, _turn=turn, _members=ms or None, _carry=rep.get("_carry"))], srows, tracker.merge_reqs(conn), tracker.open_decision_counts(conn),
               today=now.strftime("%Y-%m-%d"), now=now)
    return next(r for r in got if r["iid"] == row["id"])["bucket"]


def received(conn):
    """받은 요청 — `{이슈 번호: 보낸 사람}`(이슈 #20110 판단 48·49, 보낸 사람은 `tracker.sender_of` — 포털 요청은 찍은 사람). 남이 화면 보내기·화면 마킹 보내기로 나에게 맡기거나 내 콘솔이 팀 포털 마크로 지은, 세션이 한 번도 안 붙은 이슈
    (`tracker.received_clause`, 팀원 요청 포함 — 요청은 물음이 늘 열려 있어 갈래 없이 싣는다) 가운데 열려 있고 내가 아직 정하지 않은 것이다. 보류·보관·예약·선행을 걸었거나 결정·띄우기 실패가 있으면 그
    갈래(`chain_state.kind_of`)가 말한다. 보낸 사람이 본문에 붙여 온 장부는 예약이 아니다(`batch.wake_waiting_pans` 와 같은 잣대 — 이 콘솔에서
    건 사건이 있어야 예약이다). 질의는 하나이고 갈래는 걸린 이슈만 잰다."""
    out = {}
    for r in conn.execute("SELECT * FROM issue_task WHERE state='open' AND " + tracker.received_clause(conn, "issue_task.id")).fetchall():
        ask = askcopy.row(conn, r["id"])
        if ask is not None:      # 팀원 요청 — 물음이 늘 열려 있어 갈래를 안 본다, 보낸 사람은 사본 표의 물은 사람이다(이슈 #20494)
            out[r["id"]] = ask["from_login"]
            continue
        kind = chain_state.kind_of(conn, dict(r), live=set())["kind"]
        pasted = kind in ("resv", "past", "close") and conn.execute(
            "SELECT 1 FROM session_event WHERE issue_id=? AND kind=? LIMIT 1", (r["id"], pan_ledger.RESV_ON_EV)).fetchone() is None
        if kind == "idle" or pasted:
            out[r["id"]] = tracker.sender_of(r)
    return out


def attach_turns(conn, issues, live, today, taken=None):
    """열린 이슈 dict 마다 사슬 갈래(`chain_state.kind_of`)를 `_turn` 으로 싣는다(이슈 #20018). live: 산 세션의 등록부 꼴
    (`sessionlist.live_rows`), None 은 「모른다」 — 그때 지난 예약·닫을 차례·끊김은 나오지 않는다.

    taken: 그 목록을 모은 때(`sessionlist.list_taken`). 깨운 기록·머지·회차는 DB 라 바로 서는데 목록은 묵을 수 있어, 목록에 산
    세션이 없는 이슈의 가장 새 회차가 목록보다 나중이면 그 이슈만 「모른다」로 재고 `_sess_new` 를 단다 — 안 그러면 08:00 에 깨운
    직후 「지난 예약」, 방금 띄운 이슈가 「닫을 차례」·「회차가 끊김」으로 선다.

    받은 요청에는 보낸 사람을 `_recv` 로 싣는다(`received`). 돌아온 다시 챙길 날은 `_rc`(`recheck.due` 판정 또는 None, 이슈 #20147)다."""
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
        i["_rc"] = recheck.due(i, today)
    return issues


def _branches(conn, issues, merges, probe):
    """요청이 하나도 없는 사슬 대표 → `links.BranchOf`(커밋 한 쌍 · 워크트리 폴더 근거, 이슈 #1119). 요청이 있는 사슬은
    행이 요청에서 바로 읽으므로 묻지 않는다. 워크트리 조회는 `probe` 한 벌이라 화면당 git 이 행 수만큼 늘지 않는다."""
    has_req = {m["issue_id"] for m in merges}
    out = {}
    for i in issues:
        if not has_req & {*(m["id"] for m in _members(i)), *(i.get("_carry") or ())}:
            b = links.branch_of_issue(conn, i["id"], probe=probe)
            if b is not None:
                out[i["id"]] = b
    return out


def attach_shortcuts(out, probe):
    """행마다 브랜치 바로가기 묶음(`shortcuts`, [(라벨, href, 아이콘)])과 낮춤 표지(`low`, 이슈 #20268 — 판·시트의 「낮추기」·「되돌리기」)를
    단다 — ⋯ 메뉴와 상세 패널이 그린다. `probe` 는 `collect` 와 같은 한 벌이다(브랜치 맵·허용목록을 화면당 한 번). 낮춤 상태 파일도 화면당 한 번 읽는다."""
    import issuelow
    low, far = issuelow.lowered(), issuelow.far_lowered()
    for r in out:
        r["shortcuts"] = links.shortcuts(r.get("branch"), probe)
        own = not r.get("free") and r.get("iid") in low
        pcs = [] if r.get("free") else far.get(r.get("iid"), [])
        r["low"] = own or bool(pcs)
        if pcs and not own:
            r["low_pcs"] = pcs              # 낮춘 곳이 다른 PC 뿐이다 — 다 안 닿으면 「되돌리기」를 잠근다
    return out


def attach_launch(conn, out):
    """안 끝난 이슈의 행마다 띄우기 단추가 읽을 칸(`issues.launch_marks` — 어느 PC 에 뜨나, 못 띄우는 말)을 단다(이슈 #20676). 행의 `pc` 는 세션이 있는
    PC 라 여기 안 쓴다. 다른 PC 가 없으면 아무것도 안 단다. 읽다 터지면 안 달고 누른 뒤의 가드가 막는다."""
    import issues
    todo = [r for r in out if not r.get("free") and r.get("iid") is not None and (r.get("issue") or {}).get("state") != "done"]
    keys = {r["iid"]: r.get("repo") or "" for r in todo}
    try:
        got = issues.launch_marks(conn, keys, keys.get)
    except Exception:  # noqa: BLE001 — 단추 하나 때문에 목록이 죽지 않는다
        got = {}
    for r in todo:
        r.update(got.get(r["iid"], {}))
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


def kids_of(conn, ids):
    """행 이슈 id → 하위 이슈 `[{"id", "state", "title", "sess_n"}]`(id 차례, 이슈 #20284 2회차 R2-2) — 부모 칸 후속(`parent_id`)과, 부모
    칸이 없으면 이어 생긴 이슈(`from_id`). 둘 다 있는 이슈는 부모 칸 쪽에만 선다. `sess_n` 은 이 관제소가 띄운 세션 수(`donefacts.sessions`
    와 같은 표). 행이 몇이든 질의 하나다 — 세션 수는 같은 문장의 하위 질의. 하위 이슈가 없는 행은 빠진다."""
    ids = sorted({int(i) for i in ids if i is not None})
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    out = {}
    for kid, state, title, parent, origin, n in conn.execute(
            "SELECT t.id, t.state, t.title, t.parent_id, t.from_id,"
            " (SELECT COUNT(*) FROM issue_session s WHERE s.issue_id=t.id)"
            f" FROM issue_task t WHERE t.parent_id IN ({marks}) OR (t.parent_id IS NULL AND t.from_id IN ({marks}))"
            " ORDER BY t.id", ids + ids):
        out.setdefault(parent if parent is not None else origin, []).append(
            {"id": kid, "state": state or "", "title": title or "", "sess_n": int(n or 0)})
    return out


def models_of(conn, ids):
    """이슈 id → 마지막 회차 model·effort 와 이슈에 맞춘 값(이슈 #20361 판단 14) — `{"last": (created, id, model, effort) 또는 None,
    "preset": (launch_model, launch_effort)}`. 회차 차례는 `donefacts.sessions` 와 같은 created, id 다. 이어달리기 승계 회차(origin
    `inherit`)의 빈 값은 같은 이슈 바로 앞 회차 값을 잇는다 — 이어달리기가 모델·effort 를 명시 플래그로 물려 띄우는데(플러그인
    `lib/relay.py`) 승계 기록(`issues.relay_inherit`)은 값을 안 싣는다. 그 밖의 붙인 회차(attach·commit·repair)의 빈 model 은 빈 채로
    둔다(`rows` 가 「모름」으로 읽는다). 행이 몇이든 질의 둘이다."""
    ids = sorted({int(i) for i in ids if i is not None})
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    out = {i: {"last": None, "preset": ("", "")} for i in ids}
    for iid, created, sid, model, effort, origin, drv in conn.execute(
            f"SELECT issue_id, created, id, model, effort, origin, driver FROM issue_session WHERE issue_id IN ({marks}) ORDER BY created, id",
            ids):
        prev = out[iid]["last"]
        if origin == "inherit" and not model and prev:              # 승계 회차는 앞 세대 모델·effort 로 돈다
            model, effort = prev[2], prev[3]
        out[iid]["last"] = (created or "", sid, model or "", effort or "")
        out[iid]["drv"] = drv or ""
    for iid, m, e in conn.execute(f"SELECT id, launch_model, launch_effort FROM issue_task WHERE id IN ({marks})", ids):
        out[iid]["preset"] = (m or "", e or "")
    return out


def _model_material(conn, ids, works):
    """`rows` 의 `models`·`block_sess`·`model_dflt`(이슈 #20361) — `collect(done_facts=True)` 와 `one` 이 같이 쓴다. `block_sess` 는 일 요약이
    든 막는 번호 전부의 세션 수(`donefacts.sessions`)다."""
    return {"models": models_of(conn, ids),
            "block_sess": donefacts.sessions(conn, {b for w in (works or {}).values() for b in (w.get("blocking") or ())}),
            # 켜지 않은 구동기의 저장값이면 실제로 뜨는 값이 기본이다. 목록마다 한 번만 푼다(행마다 아니다).
            "model_dflt": driver.launch_values(*(driver.launch_settings(conn)[k] for k in ("launch.model", "launch.effort")))}


def _done_material(conn, issues, *, today, exceptions=True):
    """끝난 행 재료(이슈 #2417) — `{"exceptions", "followups", "ffacts", "team", "promoted"}`(`promoted` 는 팀으로 올린 팀 행의
    새 번호 → 옛 개인 번호, 이슈 #20404). `collect(done_facts=True)` 와 `one` 이
    같이 쓴다. issues: `_members` 가 달린 사슬 대표 행.

    예외 행(판단 13)은 사슬마다 `exception_ids` 로 고르고 `issue_task` 행을 한 번에 읽는다(조각·보관은 빠진다). 후속은 닫힌
    사슬 대표와 예외 행의 것이다 — 대표는 자식·`[인계]` 로그 모두, 닫힌 사슬의 다른 구성원은 사슬 밖을 가리키는 `[인계]`
    로그 후속만 보탠다(그 구성원은 제 행이 없어 로그 후속이 사라지면 「끝」으로 잘못 선다). 팀 번호대 행은 후속을 읽지
    않는다(판단 34 — 로그·리포트는 팀 서버가 든다)."""
    tree = donefacts.tree(conn) if exceptions else {}
    exc_ids = []
    if exceptions:
        for i in issues:
            ms = i.get("_chain") or _members(i)      # 갈라 접은 사슬도 통째로 본다 — 닫힌 앞 이슈의 열린 후속이 다른 행에 있다
            if len(ms) > 1 and any(m.get("state") == "done" for m in ms):
                exc_ids += exception_ids(ms, tree, rep_id=i["id"], today=today)
    kept = {i["id"] for i in issues if i.get("_work_keep")}       # 제 행으로 선 처음 이슈는 예외 행으로 또 세우지 않는다(이슈 #20134)
    exc = [r for r in _issue_rows(conn, [e for e in dict.fromkeys(exc_ids) if e not in kept]) if r.get("state") == "done"]
    shown = [i["id"] for i in issues]
    team = donefacts.team_ids(conn, shown + [e["id"] for e in exc])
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
    # 팀으로 올린 팀 행(이슈 #20404) — 옛 개인 번호의 사실(마지막 보낸 글)도 읽어 팀 행이 개인 이슈 때 보이던 것을 잇는다
    up = {new: old for old, new in donefacts.promoted(conn).items() if new in team}
    ffacts = donefacts.facts(conn, set(shown) | {e["id"] for e in exc} | fids | set(up.values()))
    return {"exceptions": exc, "followups": fu, "ffacts": ffacts, "team": team, "promoted": up}


def _fu_ids(material):
    return [f for v in material.get("followups", {}).values() for f, _v in v]


def _recent_field_done(conn, limit):
    """닫힌 시각이 늦은 순으로 닫힌 기술지원 창(태그 `issuestage.FIELD_TAG`) `limit` 개 — `tracker.recent_done` 의 기술지원 창 짝(`/field` 와 메뉴 수가 쓴다)
    (보관분은 같은 절로 뺀다). 태그 판정은 `fieldstart.is_field` 와 같은 쉼표 낱말 비교다."""
    clause, today = tracker.archive_visible()
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state='done' AND done_at IS NOT NULL"
        " AND (',' || COALESCE(tags, '') || ',') LIKE ?" + clause
        + " ORDER BY done_at DESC, id DESC LIMIT ?", (f"%,{issuestage.FIELD_TAG},%", today, int(limit)))]


def _recent_direct_done(conn, limit):
    """닫힌 시각이 늦은 순으로 닫힌 직접 이슈(`owner='me'`) `limit` 개 — `_recent_field_done` 의 「내가 할 일」 탭 짝(이슈 #20152 판 1,
    최근 끝남 상한이 탭마다라 작업 이슈 닫힘에 밀려 읽기에서 빠지면 안 된다). 보관분은 같은 절로 뺀다."""
    clause, today = tracker.archive_visible()
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state='done' AND done_at IS NOT NULL AND owner='me'" + clause
        + " ORDER BY done_at DESC, id DESC LIMIT ?", (today, int(limit)))]


def collect(conn, *, now=None, probe=None, viewer=None, include_doing=False, branches=True, done_facts=False,
            pins=False, stages=False, works=None):
    """재료 dict — `rows(**재료)` 로 그대로 넘긴다(`notes`·`stale` 은 빼고). 세션 행은 세션 목록의 10초 캐시
    (`sessionlist._assembled`)를 빌린다 — `now` 를 준 호출(시험)은 캐시를 건너뛴다. ssh(agents)는 부르지 않는다.

    이슈는 `/issues` 기본 접기와 같다(`list_issues` → `collapse_chains`). 그 목록 밖(개수 상한)이지만
    세션·진행 중 머지가 있는 이슈, 받은 요청(`received`)과 최근에 닫힌 이슈(`DONE_FETCH` 개)는 더해서 접는다.

    include_doing: 진행(`doing`) 이슈를 개수 상한 밖까지 더한다 — 멈춤(`now_model.build`)은 진행 이슈 전부를 봐야 한다(이슈 #1214).
    branches: 거짓이면 브랜치 바로가기 재료(`_branches`, 행마다 git 조회)를 모으지 않는다 — 안 그리는 쪽(고정 줄·메뉴 수)이 끈다.
    done_facts: 참이면 끝난 행 재료(`_done_material` — 예외 행·후속·사실·팀)를 싣고, 열린 후속이 남은 닫힌 이슈
      (`donefacts.open_parents`, 날짜 칼 없음)를 모집단에 더한다(이슈 #2417). 차례별 보기(`build`)만 켠다 — 옛 「지금」 재료는
      거짓이라 예외 행도 판정 재료도 없다(판단 33). 그때는 세션 수(`sessions`)만 싣는다 — 행이 가는 곳은 같아야 한다.
      `sess_pending`(첫 수집 중)은 이 값과 상관없이 늘 싣는다. 참이면 일 요약(`workspan.index`, 한 번)을 `works` 로 싣고, 닫혔는데 일이 안
      끝난 처음 이슈를 목록 상한·최근 끝남 밖이어도 모집단에 더해 사슬에서 떼어 낸다(`collapse_chains(keep=)`, 이슈 #20134 판단 41·45).
      `works` 를 주면(부르는 화면이 이미 지은 일 색인) 다시 짓지 않는다 — 한 요청에 한 번(머지 전 리뷰 Important 2). 색인이 터지면
      일 없이 짓는다(`workspan.safe_index` — 목록이 통째로 죽지 않는다).
    pins: 참이면 `done_facts` 없이도 고정 이슈(`issue_task.pinned`)를 모집단에 더한다(이슈 #20011 판 2) — 옛 「지금」 화면·대화
      목록 맨 위 고정 자리가 차례별 보기와 같은 고정 집합을 읽게(`flow_view.pin_rows`). `done_facts` 참이면 늘 더한다. 고정한 처음 이슈가 닫혔는데
      일이 안 끝났으면 그것만 사슬에서 떼어 내고 그 일의 요약을 `works` 로 싣는다(이슈 #20657).
    stages: 참이면 행의 단계 재료(`_stage_facts`)를 `stages` 로 싣는다(이슈 #20145) — 차례별 보기와 판, 대화 목록 고정 줄.
    `done_facts` 참이면 안 닫힌 직접 이슈(`owner='me'`) 전부와 닫힌 직접 이슈 `DONE_FETCH` 개(`_recent_direct_done`)를 목록 상한 밖이어도
    더한다(이슈 #20152 판 1 — 「내가 할 일」 탭은 대기 20건 자르기를 받지 않는다). 재료에는 늘 `login`(`team.login`)이 든다 — `rows` 가
    행의 `direct` 를 그것으로 단다.

    재료에는 늘 `repo_of`(행이 설 수 있는 이슈 → 범위 키, `repos.scopes_of`)가 든다(이슈 #20179 판 3) — 라이브 DB 사본에서 이슈 210건에
    약 1ms 다."""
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
    want |= tracker.recheck_due_ids(conn, today)       # 돌아온 다시 챙길 날은 목록 상한 밖이어도 내 차례에 선다(이슈 #20147)
    if include_doing:
        want |= {r["id"] for r in tracker.list_issues(conn, state="doing")}
    if done_facts:
        # 안 닫힌 직접 이슈(이슈 #20152 판 1) — 보관·조각은 아래 `want - have` 루프가 거른다
        want |= {r["id"] for r in conn.execute("SELECT id FROM issue_task WHERE state<>'done' AND owner='me'")}
    if done_facts or pins:
        # 고정 이슈(이슈 #20011) — 차례별 보기 맨 위 고정 구획은 목록 상한·최근 끝남 밖의 고정 이슈도 싣는다. 보관·조각은
        # 아래 `want - have` 루프가 거른다. 옛 「지금」 본 재료(done_facts·pins 거짓)는 고정을 모르니 더하지 않는다 — 고정 자리는
        # `pins=True` 로 따로 모은다(판 2)
        want |= {r["id"] for r in conn.execute("SELECT id FROM issue_task WHERE pinned=1")}
    # 일 요약(이슈 #20134) — 차례별 보기만 한 번 읽는다. 닫혔는데 일이 안 끝난 처음 이슈는 오래전에 닫혔어도 「일 아직」 행으로 선다(판단 41)
    if not done_facts:
        works = {}
    elif works is None:
        works = workspan.safe_index(conn, "flow.collect")
    waiting = workspan.waiting_ids(works)
    if pins and not done_facts:
        # 고정 자리도 차례별 보기와 같은 행을 낸다(이슈 #20657) — 떼어 낸 처음 이슈가 고정이면 자식 행이 아니라 제 행이 고정이다
        # 그 행도 「막힘」으로 말하게 그 일의 요약을 싣는다(없으면 끝남 행으로 선다)
        works = {i: w for r in conn.execute("SELECT id FROM issue_task WHERE pinned=1 AND state='done'").fetchall()
                 for i in (r["id"],) if workspan.pending_word(conn, i) and (w := workspan.work_of(conn, i))}
        waiting = set(works)
    want |= waiting
    extra = [r for r in tracker.recent_done(conn, DONE_FETCH) if r["id"] not in have]
    have |= {r["id"] for r in extra}
    # 닫힌 기술지원 창은 따로 더 읽는다 — 최근 끝남 상한이 탭마다라(판단 36) 작업 이슈 닫힘에 밀려 읽기에서 빠지면 안 된다
    more = [r for r in _recent_field_done(conn, DONE_FETCH) if r["id"] not in have]
    extra += more
    have |= {r["id"] for r in more}
    if done_facts:
        more = [r for r in _recent_direct_done(conn, DONE_FETCH) if r["id"] not in have]
        extra += more
        have |= {r["id"] for r in more}
        # 열린 후속이 남은 닫힌 이슈 — 보관 중인 것은 `open_parents` 가, 조각은 뷰가 뺀다. 한 번에 읽는다
        more = _issue_rows(conn, donefacts.open_parents(conn, today) - have - want)
        extra += more
        have |= {r["id"] for r in more}
    # 목록 밖에서 더 읽을 이슈(세션·머지·받은 요청·직접 이슈 …)는 한 번에 읽는다 — 직접 이슈 전부가 들어온 뒤(이슈 #20152 판 1)
    # 행마다 `tracker.get` 이면 수십 번이다. `issue_task` 라 생각(idea)은 이미 빠진다
    for r in _issue_rows(conn, want - have):
        if not ((r.get("archived_until") or "") > today):
            extra.append(r)
    # 팀으로 올려 봉한 개인 이슈(이슈 #20404)는 행으로 세우지 않는다 — 같은 일이 새 팀 번호 행으로 선다. 봉할 때 「인계」로 닫혀
    # 받은 이슈를 못 찾은 막힘 행이 되고, 목록에 같은 일이 두 줄 섰다. 옛 번호 상세(`one`)는 그대로 열린다
    sealed = set(donefacts.promoted(conn))
    issues = tracker.collapse_chains(conn, [r for r in base + extra if r["id"] not in sealed], keep=frozenset(waiting))
    idx = tracker.chain_index(conn)
    members = {}
    for iid, (root, state, done_at) in idx.items():
        members.setdefault(root, []).append({"id": iid, "state": state, "done_at": done_at})
    for i in issues:
        if i.get("_work_keep"):            # 사슬에서 떼어 낸 처음 이슈 — 구성원은 자기뿐(사슬 행이 나머지를 진다)
            i["_members"] = [{"id": i["id"], "state": "done", "done_at": i.get("done_at")}]
            continue
        i["_chain"] = members.get(idx.get(i["id"], (i["id"],))[0])
        i["_members"] = _folded(i, i["_chain"]) or None
    ids = [m["id"] for i in issues for m in _members(i)]
    attach_turns(conn, issues, live, today, taken)
    material = (_done_material(conn, issues, today=today) if done_facts
                else {"sessions": donefacts.sessions(conn, {i["id"] for i in issues})})
    # 후속 낱말의 「선행 #N 기다림」은 담긴 행이 없는 후속도 읽는다 — 선행 지도에 후속 id 를 더한다
    bids = ids + _fu_ids(material) + [e["id"] for e in material.get("exceptions", ())]
    if stages:
        probe = probe if probe is not None else links.Probe()
        material["stages"] = _stage_facts(conn, issues, list(material.get("exceptions", ())), merges, probe, now)
    # 행이 설 수 있는 이슈(사슬 행·예외 행)마다 범위 — 메뉴 숫자를 범위별로 나눈다(이슈 #20179 판 3)
    row_ids = [i["id"] for i in issues] + [e["id"] for e in material.get("exceptions", ())]
    repo_of = repos.scopes_of(conn, row_ids)
    # 하위 이슈(이슈 #20284 2회차) — 펼친 자리와 시트 「관련 이슈」 묶음의 재료라 그리는 차례별 보기(done_facts)만 읽는다, 질의 한 번
    kids = kids_of(conn, row_ids) if done_facts else {}
    return {"issues": issues, "sess_rows": srows, "merges": merges, "repo_of": repo_of, "free_scope": repos.dir_scope_fn(conn),
            "kids": kids, **_model_material(conn, (set(ids) | set(row_ids)) if done_facts else (), works),
            "dcounts": tracker.open_decision_counts(conn), "pending": tracker.open_decision_counts(conn, pending_only=True), "dec_times": tracker.open_decision_times(conn),
            "today": today, "now": now, "pc_waits": _pc_waits(conn, now),
            "reports": tracker.latest_report_ids(conn, ids), "blockers": tracker.open_blockers_map(conn, bids),
            "branches": (_branches(conn, issues, merges, probe if probe is not None else links.Probe())
                         if branches else {}),
            "viewer": viewer, "sess_users": last_session_users(conn) if viewer is not None else {},
            "sess_pending": _sess_gap(stale), "cards": _card_issues(conn, live),
            "notes": notes, "stale": stale, "login": tracker.setting_get(conn, "team.login", ""),
            **material, **({"works": works} if done_facts or works else {})}


def _sess_gap(stale):
    """세션 목록이 비어 있는 까닭 — 첫 수집 중이면 「pending」, 잇달아 못 모았으면 「failed」, 목록이 있으면 False. 둘 다 진행 이슈를 「처리 중」에 그대로
    둔다: 모르는 것을 멈춘 것으로 말하면 도는 이슈를 또 띄우게 된다(이슈 #20762)."""
    state = sl.list_state(stale)
    return state if state != "ok" else False


def closed_ids(conn, today, *, scope=None, only=None):
    """닫힌 작업 이슈의 `(번호, 닫힌 시각)` — 늦게 닫힌 것부터, 하나씩 낸다(부르는 쪽이 필요한 데서 멈춘다). 끝남 탭에 설 만한 것이다: 보관·조각과
    팀으로 올려 봉한 옛 번호, 조수·기술지원(`tab_key` 의 갈래), 「내가 할 일」의 직접 이슈, 답할 결정이나 산 머지 요청이 남은 이슈는 뺀다. 자동 수리
    이슈는 든다. scope: 범위 키(`repos.scope_of`), None 이면 가리지 않는다. only: 이 번호들 가운데서만."""
    clause, day = tracker.archive_visible(today)
    args = [day]
    if only is not None:
        clause += f" AND id IN ({','.join('?' * len(only))})"
        args += sorted(only)
    out = {secretary_ledger.TAG, secretary_ledger.TEMP_TAG, issuestage.FIELD_TAG}
    login = tracker.setting_get(conn, "team.login", "")
    skip = set(donefacts.promoted(conn)) | set(tracker.open_decision_counts(conn)) | {
        r[0] for r in conn.execute(f"SELECT issue_id FROM merge_request WHERE state IN ({','.join('?' * len(_ACTIVE))})", _ACTIVE)}
    for r in conn.execute("SELECT id, done_at, tags, owner, assignee FROM issue_task WHERE state='done' AND done_at IS NOT NULL" + clause
                          + " ORDER BY done_at DESC, id DESC", args):
        if (r["id"] in skip or out & set((r["tags"] or "").split(",")) or mine_model.is_direct(r["owner"], r["assignee"], login)
                or (scope is not None and repos.scope_of(conn, r["id"]) != scope)):
            continue
        yield r["id"], r["done_at"]


def closed_rows(conn, ids, *, now, viewer=None):
    """닫힌 이슈마다 제 행 하나 — 목록에 행이 없는 것(다른 이슈의 행에 접혔거나 상한에 잘린 것)을 「끝남」 줄로 그릴 때 쓴다. 접기 예외 행과 같은
    길(`_exception_rows`)이라 세션은 안 읽는다. 끝남이 아닌 것(제 머지 실패가 남은 것)은 빠진다. 단계 재료는 안 모은다 — 그 줄은 단계를 안 그린다."""
    issues = _issue_rows(conn, ids)
    if not issues:
        return []
    ids, today = [i["id"] for i in issues], now.strftime("%Y-%m-%d")
    mat = _done_material(conn, [dict(i, _members=[{"id": i["id"], "state": "done", "done_at": i.get("done_at")}]) for i in issues],
                         today=today, exceptions=False)
    mat["exceptions"] = issues
    probe = links.Probe()
    got = rows([], [], tracker.merge_reqs(conn), tracker.open_decision_counts(conn), today=today, now=now, viewer=viewer, cap=None,
               reports=tracker.latest_report_ids(conn, ids), blockers=tracker.open_blockers_map(conn, ids + _fu_ids(mat)),
               sess_users=last_session_users(conn) if viewer is not None else {}, login=tracker.setting_get(conn, "team.login", ""),
               repo_of=repos.scopes_of(conn, ids), kids=kids_of(conn, ids), **_model_material(conn, ids, {}), **mat)
    return attach_launch(conn, attach_shortcuts(got, probe))


def _stage_facts(conn, issues, extra, merges, probe, now):
    """이슈 id → 단계 재료(이슈 #20145 r2 4절·16절, `issuestage.judge` 의 f — sess_n·live·closed 는 `rows` 가 행에서 채운다).

    issues: 사슬 대표 행, extra: 제 행으로 서는 다른 이슈 행(예외 행). 요청은 그 이슈 자신의 것이다(판단 6). 작업 폴더는
    `probe` 의 폴더 목록에 얹어 읽고(`links.Probe.work_state`), 닫혔거나 단계 열이 없거나 이미 구현 이상인 이슈(장부의 판이 착지했거나 문서
    아닌 요청이 걸렸다)는 읽지 않는다. 문서만 담은 요청은 장부 없는 열린 이슈에서만 가른다(`links.req_paths`). 끝남 뒤 단계는 남은
    일이 없을 수 있는 이슈(닫혔거나 착지한 요청이 있다)만 잰다(`codestage_facts.own_stages`)."""
    by_req = {}
    for m in merges:
        by_req.setdefault(m.get("issue_id"), []).append(m)
    login = None
    out, code_want = {}, {}
    seen = set()
    for i in list(issues) + list(extra):
        iid = i["id"]
        if iid in seen:
            continue
        seen.add(iid)
        tags = [t for t in (i.get("tags") or "").split(",") if t]
        if issuestage.no_stage(tags):
            out[iid] = {"tags": tags}
            continue
        body = i.get("body") or ""
        pans = pan_ledger.parse_ledger(body) if pan_ledger.BEGIN in body else None
        reqs = [{k: r.get(k) for k in ("id", "state", "repo", "branch", "base", "detail", "pan", "issue_id", "created", "updated")}
                for r in sorted(by_req.get(iid, ()), key=lambda r: r["id"])]
        closed = i.get("state") == "done"
        docs = set()
        if not pans and not closed:
            for r in reqs:
                got = links.req_paths(r)
                if got is not None and issuestage.classify(got) != "code":
                    docs.add(int(r["id"]))
        hit = any(r["state"] == "merged" and pan_ledger.row_pan(r) for r in reqs)
        code_open = any(r["state"] in _ACTIVE + ("failed",) and int(r["id"]) not in docs for r in reqs)
        folder = None if closed or (pans and hit) or code_open else probe.work_state(iid)
        other = False
        if (i.get("assignee") or "") and i.get("state") == "doing":
            if login is None:
                row = conn.execute("SELECT value FROM setting WHERE key='team.login'").fetchone()
                login = (row[0] if row else "") or ""
            other = bool(login) and i["assignee"].lower() != login.lower()
        counted = [r for r in reqs if r["state"] != "canceled" and (pans or closed or int(r["id"]) not in docs)]
        if counted and (closed or any(r["state"] == "merged" for r in counted)):
            code_want[iid] = counted
        out[iid] = {"tags": tags, "pans": pans, "reqs": reqs, "docs": docs, "folder": folder,
                    "accept": issuestage.has_accept(body), "other": other, "code": None}
    if code_want:
        try:
            import codestage_facts
            for iid, st in codestage_facts.own_stages(conn, code_want, now).items():
                out[iid]["code"] = st
        except Exception:  # noqa: BLE001 — 끝 단계를 못 재면 「단계 모름」이다(`issuestage._done_stage`), 목록은 산다
            pass
    return out


def _card_issues(conn, live):
    """결정 칸이 세는 질문 카드(`decisions.waiting_cards` 와 같은 `permask.card_waits`)의 이슈 id. 산 세션은 이미 모은 목록(`live`)이다 —
    흐름은 등록부를 다시 읽지 않는다(이슈 #20018). 못 읽으면 비운다 — 카드 행이 내 차례 수에 남는다(빠뜨리지 않는 쪽)."""
    import permask
    try:
        return frozenset(c["iid"] for c in permask.card_waits(conn, live=None if live is None else {x["sid"] for x in live}))
    except Exception:  # noqa: BLE001
        return frozenset()


def build(conn, *, now=None, viewer=None, works=None):
    """(행, 알림 `(제목, 사유, 까닭)` 목록, 낡음 알림 HTML) — 목록 조각과 패널이 쓴다. 행마다 바로가기 묶음이 달린다.
    works: 부르는 화면이 이미 지은 일 색인(`collect` 의 `works`)."""
    probe = links.Probe()
    got = collect(conn, now=now, probe=probe, viewer=viewer, done_facts=True, stages=True, works=works)
    notes, stale = got.pop("notes"), got.pop("stale")
    return attach_launch(conn, attach_shortcuts(rows(**got), probe)), notes, stale


def _panel_works(conn, iid, exc):
    """오른쪽 판(exc) 행 이슈의 일(`workspan.work_of`) — 이슈 둘 이상인 일이면 `{iid: 일}`, 아니면 `{}`(이슈 #20134 판단 44·45, 11절).
    목록과 같은 판정을 내려고 행 이슈가 든 일이면 늘 싣는다 — 경우 2 만 실으면 경우 5 판이 남겨 둔 것을 후속으로 세고(「띄울 차례」),
    구성원 판에 「처음 #N」 조각이 안 선다(머지 전 리뷰 Important 1). 거짓(상세 머리 `next_action`)이면 지금처럼 일을 싣지 않는다.
    일 층이 터지면 일 없이 짓는다(판은 산다)."""
    if not exc:
        return {}
    try:
        work = workspan.work_of(conn, iid)
    except Exception as e:  # noqa: BLE001 — 일 조각 하나 때문에 판이 죽으면 안 된다
        workspan.warn("flow.one", e)
        return {}
    return {iid: work} if work and work["size"] >= 2 else {}


def one(conn, iid, *, now=None, viewer=None, exc=False, probe=None, own=False):
    """상세 패널의 행 하나 — `iid` 가 든 사슬 하나만 조립한다(목록 전체를 짓지 않는다, 예산 §5.4). 없는 이슈는 None.

    목록과 같은 재료(세션 목록 캐시, 전체 머지 요청 — 해소 판정이 전체를 본다)에 같은 `rows` 를 돌린다. 오래전에
    닫힌 사슬도 패널은 그린다 — 목록이 `DONE_CAP` 밖이라 버리는 행이라도 주소로는 열 수 있다(사슬 하나라 늘 상한 안이다).
    끝난 행 재료(후속·리포트 수, 이슈 #2417)도 그 행 몫만 모은다.

    exc: 참이면(패널 전용) `iid` 가 닫힌 사슬 접기 예외 구성원일 때 — 닫혔고 접은 대표가 iid 가 아니다 — 대표 행 대신
    iid 자신의 예외 행을 낸다(판단 13).
    거짓(기본, `next_action`)은 지금과 같다.
    own: `exc` 와 함께 참이면(자식 행이 연 판, 이슈 #20284) 제 행으로 서지 않는 열린 구성원(보관 중)도 대표 행 대신 iid 자신의 한 행 사슬로 낸다.
    probe: 화면 한 장의 워크트리 조회 한 벌(`links.Probe`) — 이슈 상세가 제 것을 넘겨 git 을 두 벌 부르지 않는다.
    행에는 그 행 이슈 하나의 하위 이슈(`kids_of`, 질의 한 번)를 싣는다 — 판 값 표 뒤 「관련 이슈」 묶음(이슈 #20284 R2-13)의 재료.
    범위(`repo`)도 목록처럼 싣는다 — 「전체」 보기 판 값 표의 「저장소」 줄(이슈 #20284 2.3절)."""
    taken = sl.list_taken() if now is None else None
    (srows, notes, _hidden), stale = sl._assembled(False, now, wait=False)   # 목록과 같다 — 첫 기동엔 세션 없이
    live = sl.live_rows(srows, notes, sl.list_state(stale))
    now = now or dt.datetime.now()
    issue = tracker.get(conn, iid)
    if issue is None:
        return None
    # 열린 이슈가 여럿인 사슬이면 목록에서 이 이슈를 진 행 — 열린 이슈의 판이 형제의 것으로 바뀌지 않게. 떼어 낸 처음 이슈도 목록처럼 제 행이
    # 진다(이슈 #20657) — 상세 머리(`exc` 거짓)만 그 이슈 자신을 열었을 때 종전대로 사슬 행을 읽는다(도는 자식 세션을 말한다)
    keep = workspan.pending_in(conn, tracker.chain_of(conn, iid)) - (set() if exc else {iid})
    reps = tracker.collapse_chains(conn, [dict(issue)], keep=frozenset(keep)) or [dict(issue)]
    rep = next((r for r in reps if iid in r.get("_fold", ())), reps[0])
    idx = tracker.chain_index(conn)
    root = idx.get(rep["id"], (rep["id"],))[0]
    members = [{"id": i, "state": st, "done_at": d} for i, (r, st, d) in sorted(idx.items()) if r == root]
    rep["_members"] = _folded(rep, members) or None
    ids = [m["id"] for m in _members(rep)]
    today = now.strftime("%Y-%m-%d")
    merges = tracker.merge_reqs(conn)
    probe = probe if probe is not None else links.Probe()
    dcounts = tracker.open_decision_counts(conn)
    common = dict(today=today, now=now, pc_waits=_pc_waits(conn, now), reports=tracker.latest_report_ids(conn, ids),
                  viewer=viewer, sess_users=last_session_users(conn) if viewer is not None else {},
                  pending=tracker.open_decision_counts(conn, pending_only=True), dec_times=tracker.open_decision_times(conn),
                  sess_pending=_sess_gap(stale), login=tracker.setting_get(conn, "team.login", ""))
    row = None
    if exc and issue.get("state") == "done" and (rep["id"] != iid or rep.get("_work_keep")):
        # 예외 행 하나만 — 사슬 행은 짓지 않는다. 재료는 목록과 같은 함수(iid 를 닫힌 한 행 사슬로). 최근 끝남에 서지
        # 않는 구성원(자기 결정·요청이 남았다)이면 예외 행이 없으니 아래 사슬 행으로 간다
        mat = _done_material(conn, [dict(issue, _members=[{"id": iid, "state": "done",
                                                            "done_at": issue.get("done_at")}])],
                             today=today, exceptions=False)
        mat["exceptions"] = [issue]
        wk = _panel_works(conn, iid, exc)
        got = rows([], srows, merges, dcounts, blockers=tracker.open_blockers_map(conn, ids + _fu_ids(mat)),
                   stages=_stage_facts(conn, [], [issue], merges, probe, now), works=wk, **_model_material(conn, [iid], wk),
                   kids=kids_of(conn, [iid]), repo_of=repos.scopes_of(conn, [iid]), **common, **mat)
        row = next((r for r in got if r["iid"] == iid and r.get("exc")), None)
    if exc and issue.get("state") != "done" and rep["id"] != iid:
        mine = next(iter(_issue_rows(conn, [iid])), None) if own else None
        if mine is not None:
            rep = dict(mine, _members=[{"id": iid, "state": mine["state"], "done_at": None}])
            ids = [iid]
    if row is None:
        attach_turns(conn, [rep], live, today, taken)
        mat = _done_material(conn, [rep], today=today, exceptions=False)
        wk = _panel_works(conn, rep["id"], exc)
        got = rows([rep], srows, merges, dcounts, blockers=tracker.open_blockers_map(conn, ids + _fu_ids(mat)),
                   branches=_branches(conn, [rep], merges, probe), stages=_stage_facts(conn, [rep], [], merges, probe, now),
                   works=wk, **_model_material(conn, ids + [rep["id"]], wk), kids=kids_of(conn, [rep["id"]]),
                   repo_of=repos.scopes_of(conn, [rep["id"]]), **common, **mat)
        row = next((r for r in got if r["iid"] == rep["id"]), None)
    return attach_launch(conn, attach_shortcuts([row], probe))[0] if row is not None else None
