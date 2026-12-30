"""이슈 진단(이슈 #20018 판 3, 설계 `specs/2026-12-07-reserve-diagnose-design.md` 5절) — 이슈 하나가 왜 지금 이런지의 결론 두 문장,
근거 여섯 줄, 고치는 동작과 「누르면 바뀌는 것」.

읽기만 한다. DB 에 쓰지 않고 git 과 네트워크를 돌리지 않는다. 판정도 새로 하지 않는다 — 갈래는 `next_view.launch_ctx` 가 실은
`ctx["turn"]`(`chain_state.kind_of` 결과)이고, 두 문장은 `next_view.turn_text` 가 있는 갈래면 그것 그대로다. 그리는 쪽이 이 모듈을 싣으므로
`next_view` 는 함수 안에서 싣는다.

「누르면 바뀌는 것」은 약속이다. 상태·담당·회차를 쓰는 함수(`issues._mark_doing`·`teamsync.take_over`·`tracker.update`·`tracker.released_state`)가
바뀌면 `tests/test_diagnose.py` 가 그 동작을 정말 해 보고 짚는다. 예약을 걸고 바꾸고 취소하는 것과 예약보다 먼저 띄우는 것(`WINDOW`)은
창(`resv_view`)에서 하고 그 표도 창이 보인다."""
import datetime as _dt
from typing import NamedTuple

import chain_state
import donefacts
import flow
import issues
import launchgate
import merge_queue
import pan_ledger
import pcmark
import preflight
import recheck
import repo_pick
import repo_state
import repos
import reserve
import resvact
import resvtime
import secretgate
import sessionlist
import tracker
import workspan

EV_NAMES = ("판 장부", "이슈 상태", "산 세션", "열린 결정", "머지", "예약")      # 늘 이 차례다
UNKNOWN_FIRST = "모른다 — 세션이 살았는지 못 읽었다"
# 관제소가 저절로 남기는 로그의 머리 — 마지막 기록은 사람이나 세션이 쓴 글이어야 남은 일을 말한다. 「보류 옮김」은 2026-12-07 에 보류
# 8건을 한 번에 옮긴 명령의 줄이다 — 안 거르면 그 이슈들의 남은 일이 이 줄에 가린다
MACHINE = ("[커밋 기록]", "[워크트리", "[머지 완료]", "[push]", "[배포]", "[배포 되돌림]", "[배포 대기]", "[수리 이슈]", "[머지 재개]", "[분류 제안]", "[보류 옮김]", "[발사 옵션]",
           "[판 장부]", "[예약", secretgate.PASS_HEAD)      # 예약을 걸고 바꾸고 깨운 줄(`resvact`·`batch.ROW_WAKE_TAG`)과 그때 함께 남는 장부 줄
RECORD_MAX = 400
WHEN_DONE = {"merged": "착지", "failed": "실패", "canceled": "취소"}
CLOSE_HINT = "끝난 방식을 고르면 닫을 수 있다"
WAKE_OFF = "판 깨우기가 꺼져 있다"                   # 배치 「판 깨우기」가 안 돌면 어느 날짜 예약도 안 뜬다
# 스스로 승인한 조각의 결론 첫 문장(이슈 #20306) — 안내서(docs/coordinator-guide.html)가 이 말을 인용한다
COORD_WAIT_FIRST = f"{tracker.COORD_HOLD_WORD} — 이슈 조정자가 띄울 하위 이슈"
WINDOW = {"book": "예약 띄우기", "edit": "예약 변경", "now": "지금 띄우기", "cancel": "예약 취소"}      # 창에서 하는 동작과 창 이름
USED = "쓴 것으로 끝난다"                            # 먼저 띄우면 남지 않는 예약
_LAUNCH_KINDS = ("broken", "past", "idle", "manual")
ASK_KIND = "askreq"             # 팀원 요청 이슈 — 이슈 세션을 띄울 자리가 아니다. 결론은 요청 상태 한 줄(`askcard.head`, 이슈 #20494 판 3 정한 것 10)
_LINE_LAUNCH = ("first", "ended", "stall")         # 머리 줄이 띄우기 단추를 두는 갈래(`next_view._branch`)
_NOT_MINE = "담당이 아니다"                        # `teamsync.launch_check` 의 담당 거절 — 사람이 누르면 넘겨받아 지나간다


class Ev(NamedTuple):
    name: str          # EV_NAMES 하나
    value: str
    note: str          # 덧말, 없으면 ""
    off: bool          # 갈래를 정한 어긋난 줄 — 여섯 가운데 많아야 하나


class Fix(NamedTuple):
    kind: str          # launch(`POST /issues/N/session`) · close · unhold(`POST /issues/N/state`) · `WINDOW` 의 넷(창을 연다)
    label: str
    changes: tuple     # 누르면 바뀌는 것 ((이름, 앞 값 또는 "", 뒤 값), …). 비면 눌러도 안 되고 `hint` 가 까닭이다
    pre: str           # close 가 골라 둘 끝난 방식(`tracker.END_KINDS`) — "" 이면 사람이 골라야 눌린다
    hint: str          # 단추 옆 한 줄, 없으면 ""


class Diag(NamedTuple):
    first: str         # 언제 또는 누구 차례 — 남은 것
    second: str        # 까닭과 내가 할 일, 없으면 ""
    open: bool         # 처음부터 펴나 — 어긋났거나 모른다
    ev: tuple          # Ev 여섯
    record: object     # (라벨, 글) 또는 None
    fixes: tuple       # Fix — 첫째가 주 동작
    ok: str            # 근거 위 「이상 없음」 줄의 글, 어긋났거나 장담할 수 없으면 ""
    kind: str          # 갈래 — `chain_state` 의 갈래와 manual·done·unknown·coord. 그리는 쪽이 아이콘을 고른다
    code: str = ""     # 끊김 코드(kind 가 broken 일 때만)
    refs: tuple = ()   # 글이 가리키는 이슈 번호 — 그리는 쪽이 이 번호만 링크한다(`chain_state.ref_ids`, #20094)
    pending: bool = False   # 닫혔는데 일이 안 끝난 처음 이슈(이슈 #20134 판단 44) — 결론이 「끝났다」 대신 「이슈 닫힘」이다
    left: tuple = ()        # 머리 줄(`of(head=True)`)만: 닫힌 이슈의 남은 일 — 아직 열린 막는 것의 `chain_state` `open` 원소(이슈 #20621)
    unread: bool = False    # 머리 줄(`of(head=True)`)만: 닫힌 이슈의 남은 일을 못 읽었다 — 「끝남」은 적되 초록으로 말하지 않는다


class _C(NamedTuple):
    """한 번 모은 재료 — 줄과 동작이 같은 값을 읽는다."""
    conn: object
    row: dict
    ctx: dict
    kind: str
    turn: dict         # `chain_state.kind_of` 결과, 없으면 {}
    code: str          # 끊김 코드(kind 가 broken 일 때만)
    today: str
    now: object
    pans: list
    reqs: list         # 이 이슈의 머지 요청, 등록 순
    decs: list         # 답 안 한 결정
    logs: list         # 새것부터
    refusal: str       # 자동 발사의 담당 거절(`teamsync.launch_check`), 없으면 ""
    wake: str          # 배치 「판 깨우기」가 안 돌면 `WAKE_OFF`, 돌면 ""


def of(conn, row, ctx, *, today=None, now=None, head=False):
    """이슈 행(dict)과 `next_view.launch_ctx` 재료 → `Diag`. `now`(datetime)와 `today`(YYYY-MM-DD)는 시험이 준다.

    `head` 는 상세의 「지금 할 일」 줄이다(이슈 #20621 결정 4) — 닫힌 이슈의 결론이 「끝남」·「이 이슈 몫은 끝남」이고 남은 일(`left`)을
    싣는다. 목록의 시트와 판은 끄고 부른다(결론 글이 그대로다).

    예약 줄의 「떠도 막힌다」는 본문 자원을 쟀을 때만 안다(`ctx["pf"]["unreach"]`) — 안 쟀으면 막는 것이 없다고 장담하지 않는다."""
    c = _collect(conn, row, ctx, today, now)
    kind = c.kind
    found = _left_work(conn, row) if head and kind == "done" else ()
    left, unread = found or (), found is None
    pending = kind == "done" and not head and _work_pending(conn, row)
    first, second = _conclude(c, pending=pending, left=left if head else None)
    ev = tuple(Ev(name, *got) for name, got in zip(EV_NAMES, (
        _ev_pans(c), _ev_state(c), _ev_session(c), _ev_decision(c), _ev_merge(c), _ev_resv(c))))
    off = any(e.off for e in ev)
    return Diag(first, second, off or kind == "unknown", ev, _record(c), _fixes(c), "" if off else _ok(c),
                kind, c.code, tuple(chain_state.ref_ids(c.turn)), pending, left, unread)


# 닫아도 일이 안 끝나는 처음 이슈가 목록에서 서는 자리(이슈 #20134 판단 45) — 최근 끝남이 아니라 막는 것 줄 바로 위 「일 아직」 행
WAIT_MOVE = "일 아직 — 막는 것 {more} 줄 위"


def _left_blockers(conn, iid):
    """`iid` 가 처음 이슈라면 그것을 닫은 뒤에도 일을 막을 열린 막는 것(차례 그대로) — 아니거나 못 읽으면 빈 목록."""
    try:
        work = workspan.work_of(conn, iid)
    except Exception:  # noqa: BLE001 — 일 층 하나가 진단을 죽이면 안 된다
        return []
    if not work or work["first"]["id"] != iid or work["end"]:
        return []
    return [b for b in work["blocking"] if b != iid]


def _work_pending(conn, row):
    """이 닫힌 이슈가 처음 이슈이고 일이 안 끝났나(`workspan.pill_word`) — 못 읽으면 아니다(결론은 지금 글 그대로)."""
    try:
        work = workspan.work_of(conn, row["id"])
        return bool(work and workspan.pill_word(work, row["id"]))
    except Exception:  # noqa: BLE001 — 일 층 하나가 진단을 죽이면 안 된다
        return False


def _left_work(conn, row):
    """이 닫힌 이슈가 든 일에 아직 열린 막는 것 — 계보 카드 「막는 것」 묶음과 같은 원소·같은 차례·같은 낱말이다. 없으면 빈 튜플, 못 읽으면 None."""
    try:
        state = chain_state.build(conn, row["id"], work=True)
        if "error" in (state["work"] or {}):        # 일 층만 터지면 예외 대신 실패 표지가 온다
            return None
        work = issues._work_of(state)
        if not work:
            return ()
        return tuple(o for o in issues._work_blockers(state, work) if o["id"] != row["id"])
    except Exception:  # noqa: BLE001 — 일 층 하나가 진단을 죽이면 안 된다
        return None


def _collect(conn, row, ctx, today, now):
    import batch            # 함수 안 — 배치 잡 표를 아는 모듈은 `batch` 와 `tracker` 둘뿐이다(`tests/test_batch_eff_net.py`)
    now = now or _dt.datetime.now()
    kind = _kind(row, ctx)
    turn = (ctx.get("turn") or {}) if kind not in ("unknown", "coord") else {}
    return _C(conn, row, ctx, kind, turn, (turn.get("broken") or {}).get("code", "") if kind == "broken" else "",
              today or now.strftime("%Y-%m-%d"), now,
              pan_ledger.parse_ledger(row.get("body") or "") or [], tracker.merge_reqs_for(conn, row["id"]),
              tracker.unanswered_decisions(conn, row["id"]), tracker.logs(conn, row["id"]), _auto_refusal(conn, row["id"]),
              WAKE_OFF if batch.catalog_off(conn, "pan-wake") else "")


def _kind(row, ctx):
    """`ctx` 가 이미 정한 갈래의 이름 — `chain_state` 의 갈래에 manual(사람이 띄울 판)·coordwait(스스로 승인한 조각의 보류 풀림
    기다림)·done·unknown·coord 를 더한 것."""
    if ctx.get("coord"):
        return "coord"
    if ctx.get("ask"):
        return ASK_KIND                    # 사본 행이 있는 열린 이슈(`next_view.launch_ctx` 가 `askcard.head` 를 싣는다) — 사슬·세션 판정을 안 본다
    if ctx.get("reg_err"):
        return "unknown"
    t = ctx.get("turn")
    if t:
        if t["kind"] == "held" and t["word"] == tracker.COORD_HOLD_WORD:
            return "coordwait"             # 스스로 승인한 조각 — 보류가 풀리면 이슈 조정자가 띄운다(이슈 #20306)
        return "manual" if t["kind"] == "held" and t["word"] == chain_state.MANUAL_WORD else t["kind"]
    if ctx.get("live") and not (row["state"] == "done" and ctx["live"]["idle"]):
        return "run"                   # 닫힌 이슈에는 사슬 판정이 없다. 턴을 끝내고 남은 세션은 일이 남은 것이 아니다
    return "done" if row["state"] == "done" else "unknown"


def _auto_refusal(conn, iid):
    """팀 이슈의 자동 발사를 막는 담당 거절, 없으면 "" — 개인 이슈와 합류하지 않은 콘솔은 늘 "" 다."""
    ts = tracker.teamsync_for_issue(conn, iid)
    return ts.launch_check(iid, conn=conn)[0] if ts is not None else ""


# ── 글 조각 ─────────────────────────────────────────────────────────────────

def _hm(at, today):
    """「08:37」, 오늘이 아니면 「12-06 08:37」."""
    at = str(at or "").replace(" ", "T")
    if len(at) < 16:
        return ""
    return at[11:16] if at[:10] == today else f"{at[5:10]} {at[11:16]}"


def _day(at):
    """「12-13(일)」."""
    import next_view
    return f"{at[5:]}({next_view.WEEKDAYS[_dt.date.fromisoformat(at).weekday()]})"


def _missed(r, c):
    """예약 시각이 지났는데 아직 안 깨웠나 — 막은 것이 풀리면 다음 차례(10분 안)에 뜬다."""
    return r.why == reserve.WHY_MISSED or (not r.past and r.at == c.today and c.now.strftime("%H:%M") >= r.hm)


def _state(row):
    if row["state"] == "done":
        return f"닫힘({row['end_kind']})" if row.get("end_kind") else "닫힘"
    return tracker.STATE_LABEL.get(row["state"], row["state"])


def _first_sentence(text):
    """로그 원문의 첫 문장 — 머리표는 떼고, 줄이 바뀌거나 마침표가 서는 데까지."""
    t = (text or "").strip().split("\n", 1)[0]
    if t.startswith("[") and "] " in t:
        t = t.split("] ", 1)[1]
    return t.split(". ", 1)[0].strip().rstrip(".")[:RECORD_MAX]


def _sess(r):
    import next_view
    return next_view.sess_name(r["n"], r["bg"])


# ── 결론 두 문장 ────────────────────────────────────────────────────────────

def _conclude(c, pending=False, left=None):
    """결론 두 문장. `left` 가 None 이 아니면 상세 머리 줄이다 — 닫힌 이슈는 「끝남」(남은 일이 있으면 「이 이슈 몫은 끝남」)으로 말하고
    끝난 방식은 「완료」가 아닐 때만 붙인다(이슈 #20621)."""
    import next_view as nv
    k, t, ctx, ran = c.kind, c.turn, c.ctx, len(c.ctx["rounds"])
    if k == "unknown":
        return UNKNOWN_FIRST, "세션이 도는지 알아야 다음을 정한다. 아래에는 아는 것만 적었다"
    if k == "coord":
        return "조정 이슈 — 이슈 조정자가 맡는다", ""
    if k == ASK_KIND:
        return ctx["ask"]["first"], ctx["ask"]["second"]
    if k == "done":
        at = _hm(c.row.get("done_at") or c.row.get("updated"), c.today)
        lv = ctx.get("live")
        end = c.row.get("end_kind")
        if left is None:
            first = ("이슈 닫힘 — " if pending else "끝났다 — ") + " · ".join(x for x in (end, at) if x)
        else:
            word = ("이 이슈 몫은 끝남" if left else "끝남") + (f"({end})" if end and end != "완료" else "")
            first = " · ".join(x for x in (word, at) if x)
        return first, f"{nv.sess_name(lv['n'], lv['bg8'])}이 아직 떠 있다" if lv else ""
    if recheck.on(c.row):           # 다시 챙길 날(이슈 #20147 4.2 「이슈 진단」) — 세션은 저절로 안 뜬다
        first, second = _recheck_text(c.row, c.today)
        if k == "run":              # 산 세션이 있으면 「저절로 안 뜬다」 대신 그 세션이 뭘 하는지 말한다
            second = " · ".join(x for x in _run_text(c) if x)
        return first, second
    if k == "run":
        return _run_text(c)
    if k == "resv" and c.wake:
        return f"{t['resv'].at[5:]} 이 와도 안 뜬다 — {c.wake}", f"배치 화면에서 켜야 {nv._round_no(ctx)}회차가 저절로 뜬다. 지금 띄울 수도 있다"
    if k == "past" and c.wake and t["resv"].why == reserve.WHY_MISSED:
        return nv.turn_text(ctx, c.today)[0], f"까닭: {c.wake}. {nv._round_no(ctx)}회차를 띄울 차례다"
    if k in ("resv", "wait", "past", "close", "broken"):
        return nv.turn_text(ctx, c.today)
    if k == "ask":
        return t["why"], "내가 답해야 넘어간다"
    if k == "merge":
        waiting = [r for r in c.reqs if r["state"] in tracker.MERGE_OPEN_STATES][-1:]
        return t["why"], ("내가 승인해야 들어간다" if waiting and waiting[0]["state"] == "waiting" else
                          "머지 큐가 움직이는 중이다. 지금 할 일은 없다")
    if k == "dep":
        return t["why"], ("앞 이슈가 머지돼도 저절로 안 뜬다. 담당을 넣고, 이미 머지됐으면 띄운다" if t.get("unassigned")
                          else "앞 이슈가 끝나야 풀린다")
    if k == "archived":
        return f"보관 — {c.row['archived_until'][5:]} 까지 숨겼다", "그날 목록에 돌아올 뿐 저절로 뜨지 않는다"
    if k == "held":
        return _held_text(c)
    if k == "coordwait":
        return COORD_WAIT_FIRST, nv.coord_hold_reason(c.conn, c.row, c.logs)
    if k == "manual":
        why = nv._mark_reason(c.conn, c.row, ctx["rounds"], c.logs).removeprefix(f"{chain_state.MANUAL_WORD} — ")
        by = mark_by(c.logs)[0]
        if by == "fail":
            return "띄울 차례 — 자동 발사가 " + ("막혔다" if ran else "막혀 한 번도 안 돌았다"), why
        if by == "cancel":
            return f"{chain_state.MANUAL_WORD} — 내가 띄울 때까지 안 뜬다", why
        if by == "repo":
            return f"{chain_state.MANUAL_WORD} — 저장소를 고를 때까지 안 뜬다", why
        return f"{chain_state.MANUAL_WORD} — 넘긴 세션이 띄우지 말라고 했다", why
    if _queued(c):
        return _idle_first(ran), "승인 대기열에 있다. 자리가 나면 관제소가 띄운다"
    return _idle_first(ran), f"{nv._round_no(ctx)}회차를 띄울 차례다" if ran else nv._origin_reason(c.conn, c.row)


def _recheck_text(row, today):
    at = row["archived_until"] or ""
    if at > today:
        return f"{recheck.day(at)}에 다시 챙긴다", "그날 내 차례에 선다. 세션은 저절로 안 뜬다"
    rc = recheck.due(row, today)
    first = ("챙길 차례 — 오늘이 다시 챙길 날이다" if not rc or not rc["late"]
             else f"챙길 차례 — 다시 챙길 날 {recheck.day(at)}에서 {rc['late']}일 지났다")
    return first, "닫거나 날짜를 다시 잡는다. 세션은 저절로 안 뜬다"


def _idle_first(ran):
    """회차가 보통으로 끝난 이슈는 세 화면이 같은 말로 부른다(결정 20018.5)."""
    return " · ".join(chain_state.round_end(ran)) if ran else "대기 — 아직 안 띄웠다"


def _run_text(c):
    import next_view as nv
    lv = c.ctx["live"]
    if lv is None:                          # `ctx` 를 모으는 사이 세션 목록이 갈렸다 — 판정 글만 안다
        return f"도는 중 — {c.turn['why']}", ""
    name, age = nv.sess_name(lv["n"], lv["bg8"]), lv["min"]
    moved = "" if age is None else "마지막 움직임 방금" if age < 1 else f"마지막 움직임 {sessionlist.dur_text(age)} 전"
    if _backstop(c) is not None:
        return ("백스톱으로 멈춤 — 회차가 너무 많아 이어가기를 막았다",
                f"{name}이 쉬는 채 남았다. 내가 멈추고 {nv._round_no(c.ctx)}회차를 띄워야 이어진다")
    if lv.get("design"):
        return f"설계 끝 — {name}이 계획 승인을 받고 멈췄다", moved
    if pc := lv.get("lost"):                # 닿지 않는 PC 의 세션(이슈 #20676)
        return (f"{pcmark.UNKNOWN} — {name}이 있는 {pcmark.lost_text(pc).split(' · ')[0] or repo_state.josa(pc, '을', '를') + ' 못 읽었다'}",
                " · ".join(x for x in (f"{pcmark.LAST}은 {'쉬는' if lv['idle'] else '일하는'} 중", moved) if x))
    if lv["idle"]:
        return f"쉬는 중 — {name}이 턴을 끝내고 기다린다", moved
    return f"도는 중 — {name}이 일한다", moved


def _backstop(c):
    """쉬는 산 세션이 같은 이슈 이어가기를 회차 백스톱에 걸렸나(이슈 #20075) — 마지막 세션 행 뒤의 `issues.BACKSTOP_TAG` 로그, 없으면 None.

    머리 줄 까닭 줄(`next_view.launch_ctx` 의 쉬는 세션 갈래, `_miss_reason`)과 같은 잣대다 — 안 맞추면 까닭 줄은 「띄우지 못했다」인데
    진단은 「이상 없음」이라 한다. 사슬 판정(`chain_state.kind_of`)은 산 세션이면 「도는 중」이 먼저라 백스톱을 보지 않는다. 그 판정에
    백스톱을 넣으면 예약 백스톱의 「지난 예약」을 가로챈다(#20073 에서 되돌림) — 그래서 진단이 여기서 따로 본다."""
    lv, rounds = c.ctx.get("live"), c.ctx["rounds"]
    if c.kind != "run" or not lv or not (lv["idle"] or lv.get("design")) or not rounds:
        return None
    since = rounds[-1]["created"]
    for e in c.logs:                        # 새것부터
        if (e["at"] or "") <= since:
            return None
        if (e["text"] or "").startswith(issues.BACKSTOP_TAG):
            return e
    return None


def _hold_on(c):
    """(누가, 언제) — 지금 보류를 세운 `hold_on` 사건. 기록이 없거나 마지막 것이 풀림이면 None(사건을 남기기 전의 보류와 팀에서 받은
    보류다. 사람 것으로 읽는다)."""
    r = c.conn.execute("SELECT kind, at, detail FROM session_event WHERE issue_id=? AND kind IN (?,?) ORDER BY id DESC LIMIT 1",
                       (c.row["id"], tracker.HOLD_ON_EV, tracker.HOLD_OFF_EV)).fetchone()
    return (r["detail"] or "", r["at"]) if r is not None and r["kind"] == tracker.HOLD_ON_EV else None


def _held_by(c):
    """「내가」·「세션 a45f1d94 가」·「관제소 batch 가」."""
    if pan_ledger.wait_hold_is_ours(c.conn, c.row["id"]):
        return "관제소가"
    who = (_hold_on(c) or ("",))[0]
    if who in ("", "사람"):
        return "내가"
    import next_view
    return f"{who}{next_view._hex_josa(who)}" if who == "세션" else f"{who} {next_view._hex_josa(who)}"


def _held_text(c):
    by = _held_by(c)
    first = "보류 — 내가 미뤄 뒀다" if by == "내가" else f"보류 — {by} 세웠다"
    what = c.turn["short"].removesuffix(" 예약 멈춤")
    return first, f"{what} 예약은 보류를 풀 때까지 뜨지 않는다" if what else "풀 때까지 뜨지 않는다"


def mark_by(logs):
    """「사람이 띄울 판」 표식을 누가 달았나 — (`session`·`fail`·`cancel`·`repo`, 그 로그). 이어붙이기 판의 `[잔여]`, 승인 대기열의 발사 실패,
    사람의 예약 취소, 저장소 카드에 고르지 않은 답(이슈 #20596) 가운데 나중 것이다. 넷 다 없으면 ("", None) — 새 번호 후속으로 넘긴 세션이 달았다."""
    for e in logs:                          # 새것부터
        text = e["text"] or ""
        if text.startswith("[잔여]"):
            return "session", e
        if text.startswith(issues.LAUNCH_READY_FAIL_HEAD) and text.endswith(issues.LAUNCH_READY_FAIL_TAIL):
            return "fail", e
        if text.startswith(reserve.CANCEL_HEAD):
            return "cancel", e
        if text.startswith(repos.STOP_FREE_LOG):       # 저장소를 정해 표식이 떨어졌다 — 앞의 기록은 지금 표식의 것이 아니다
            return "", None
        if text.startswith(repos.STOP_HEAD):
            return "repo", e
    return "", None


def _queued(c):
    """승인 대기열이 띄울 이슈인가 — 그러면 아무도 안 눌러도 뜬다."""
    return (c.kind == "idle" and c.row["state"] == "open" and c.row.get("owner") == "claude"
            and launchgate.block(c.conn, c.row, by="queue", today=c.today) is None
            and any(r["id"] == c.row["id"] for r in tracker.launch_queue(c.conn, limit=None)))


# ── 근거 여섯 줄 — 저마다 (값, 덧말, 어긋남인가) ────────────────────────────

def _ev_pans(c):
    if not c.pans:
        return "없음", "판을 나누지 않은 이슈" + ("라 남은 일은 기록으로만 안다" if c.code == "B2" else ""), False
    left = pan_ledger.unfinished(c.pans)
    r = c.turn.get("resv")
    p = (next((x for x in left if r and x.k == r.pan), None) or pan_ledger.current(left) or (left or c.pans)[0 if left else -1])
    name = f"판 {p.k}/{p.n}" + (f" 「{p.title}」" if p.title else "")
    if not left:
        return f"{len(c.pans)}판 모두 끝남", f"마지막 {name} {p.sha or pan_ledger.describe(p)}", False
    said = f"기다림 {p.date[5:]}" if p.state == "기다림" else pan_ledger.describe(p)
    return f"{len(c.pans)}판 중 {len(c.pans) - len(left)}판 끝남", f"{name} — {said}", False


def _ev_state(c):
    value, k = _state(c.row), c.kind
    if k == "close":
        return value, "판이 모두 끝났으면 닫혀 있어야 맞다", True
    if c.row["state"] == "done":
        return value, _hm(c.row.get("done_at"), c.today), False
    if c.row["state"] == "hold":
        if pan_ledger.wait_hold_is_ours(c.conn, c.row["id"]):
            return value, "관제소가 판을 기다리며 세운 옛 보류", False
        got = _hold_on(c)
        return value, f"{_held_by(c)} {_hm(got[1], c.today)} 에 세웠다" if got else "누가 세웠는지 기록이 없다", False
    if k in ("resv", "wait"):
        return value, "화면은 「예약」으로 부른다", False
    if k == "archived":
        if recheck.on(c.row):
            return value, f"{recheck.day(c.row['archived_until'])}에 다시 챙긴다", False
        return value, f"{c.row['archived_until'][5:]} 까지 보관", False
    if k == "coordwait":
        return value, "이슈 조정자가 스스로 승인한 하위 이슈", False
    if k == "manual":
        return value, {"cancel": "예약을 취소했다", "fail": "자동 발사가 막혔다", "repo": "저장소를 안 골랐다"}.get(mark_by(c.logs)[0], "띄우지 말라고 넘긴 판"), False
    return value, "", False


def _ev_session(c):
    ctx, rounds = c.ctx, c.ctx["rounds"]
    if c.kind == "coord":
        return "이슈 조정자", "조정 이슈에는 제 세션이 없다", False
    if c.kind == "unknown":
        return "못 읽음", ctx.get("reg_err") or "", False
    lv = ctx.get("live")
    if lv:
        import next_view
        at = next((r["created"] for r in rounds if r["n"] == lv["n"]), "")
        doing = "설계를 마치고 멈춤" if lv.get("design") else "쉬는 중" if lv["idle"] else "일하는 중"
        said = f"{_hm(at, c.today)} 시작 · {doing}" if at else doing
        stop = _backstop(c)
        if stop is not None:                # 쉬는 세션의 이어가기가 회차 백스톱에 막혔다 — 이 줄이 갈래를 정했다(이슈 #20075)
            return next_view.sess_name(lv["n"], lv["bg8"]), f"{said} · {_hm(stop['at'], c.today)} 이어가기가 회차 백스톱에 막혔다", True
        return next_view.sess_name(lv["n"], lv["bg8"]), said, False
    value = "없음" if rounds else "띄운 적 없음"
    if c.code == "B1":
        b = c.turn["broken"]
        raw = next((e["text"] for e in c.logs if e["at"] == b["at"] and chain_state._clip(e["text"]) == b["miss"]), b["miss"])
        return value, f"{_hm(b['at'], c.today)} 자동 발사가 막힌 뒤 아무도 안 띄웠다 — {_first_sentence(raw)}", True
    if c.code == "B3":
        return value, f"{_sess(rounds[-1])}이 작업 중에 사라졌다", True
    return value, _ended(c, rounds[-1]) if rounds else "", False


def _ended(c, r):
    """마지막 회차가 언제 어떻게 끝났나 — 잡 기록이 없으면 시작 시각만 안다."""
    job = sessionlist.job_state(r["bg"]) if r["bg"] else None
    at = sessionlist.utc_to_kst(job.get("updatedAt")) if isinstance(job, dict) else None
    if at is None:
        return f"{_sess(r)} · {_hm(r['created'], c.today)} 시작"
    hm, shape = _hm(at.isoformat(), c.today), sessionlist.ended_shape(job)
    if shape == sessionlist.ENDED_CUT:
        return f"{_sess(r)} · 마지막 움직임 {hm}"
    return f"{_sess(r)}이 {hm} 에 " + ("끝남" if shape == sessionlist.ENDED_DONE else "세워짐")


def _ev_decision(c):
    if not c.decs:
        return "없음", "", False
    d = c.decs[0]
    return f"{len(c.decs)}건", f"{c.row['id']}.{d['seq']} 「{d['title']}」", False


def _ev_merge(c):
    if not c.reqs:
        return "요청 없음", "", False
    opened = [r for r in c.reqs if r["state"] in tracker.MERGE_OPEN_STATES]
    if opened:
        r = opened[-1]
        return f"{r['id']} {chain_state.MERGE_WORD[r['state']]}", _hm(r["updated"], c.today), False
    r = c.reqs[-1]
    value, at = f"{r['id']} {WHEN_DONE.get(r['state'], r['state'])}", _hm(r["updated"], c.today)
    if c.code == "B2":
        return value, f"{at} 에 들어간 뒤 닫히지도 다시 뜨지도 않았다", True
    return value, f"{at} · 열린 요청 없음", False


def _date_block(c, row=None):
    """그날이 와도 자동으로 못 뜨는 까닭 — 발사 문(`launchgate`), 팀 담당, 꺼진 「판 깨우기」. `row` 는 예약을 걸고 난 뒤의 행이다(담당은
    그때 나다)."""
    why = launchgate.block(c.conn, row or c.row, by="date", today=c.today) or ("" if row else c.refusal) or c.wake
    return why.removesuffix("이다")


def _pf_block(c):
    """떠도 프리플라이트에 막히나 — 자동 발사와 같은 잣대라 로컬 주소만 안 닿는 것은 막지 않는다(`issues._auto_launch`)."""
    bad = (c.ctx.get("pf") or {}).get("unreach") or []
    if not bad or preflight.local_only(bad):
        return ""
    return f"떠도 막힌다 — {bad[0].get('label') or ''}: {bad[0].get('detail') or '닿지 않음'}"


def _ev_resv(c):
    import next_view
    k, t = c.kind, c.turn
    if k == "done":
        return "없음", "닫힌 이슈는 깨우지 않는다", False
    if k == "held":
        return _ev_paused(c)
    if k == "coordwait":
        return "보류 풀림", "위임대기가 풀리면 이슈 조정자가 띄운다", False
    if k == "wait":
        value = f"{t['word'].removeprefix('예약 · ')} · {next_view._round_no(c.ctx)}회차"
        return (value, f"와도 안 뜬다 — {chain_state.B4_UNASSIGNED}", True) if t.get("unassigned") else (value, _pf_block(c), False)
    if c.code == "B4":                      # 기다리던 사건이 안 온다 — 깨울 것이 사라진 줄이 갈래를 정했다
        if t["broken"].get("unassigned"):   # 사건은 와도 담당이 비어 아무도 안 깨운다(이슈 #20113)
            return "안 뜬다", t["broken"]["miss"], True
        return "안 온다", t["broken"]["miss"], True
    r = t.get("resv") or (reserve.of(c.conn, c.row, c.today) if k == "unknown" else None)
    if r is None:
        return _ev_no_resv(c)
    stop = _date_block(c)
    if r.past:
        why = f"그날 안 떴다 · {c.wake}" if c.wake and r.why == reserve.WHY_MISSED else r.why
        return f"{_day(r.at)} {r.hm} · 지남", why if k == "past" or not stop else f"안 뜬다 — {stop}", k == "past"
    value = f"{_day(r.at)} {r.hm}" + ("" if k == "run" else f" · {next_view._round_no(c.ctx)}회차")
    if stop:
        return value, f"{r.at[5:]} 이 와도 안 뜬다 — {stop}", k == "resv" and stop == WAKE_OFF
    late = f"오늘 {r.hm} 은 지났다 · {reserve.NEXT} 에 뜬다" if _missed(r, c) else ""
    src = "판 장부의 날짜" if r.pan else reserve.ROW_DATE
    return value, " · ".join(x for x in (_pf_block(c), late, src, reserve.tail(r)) if x), False


def _ev_paused(c):
    r = reserve.of_row(c.row, c.today)
    if r is not None:
        return f"{_day(r.at)} {r.hm} · 멈춤", "보류를 풀면 되살아난다", False
    what = c.turn["short"].removesuffix(" 예약 멈춤")
    return (f"{what} 기다림 · 멈춤", "보류를 풀면 되살아난다", False) if what else ("없음", "보류를 풀고 띄워야 돈다", False)


def _ev_no_resv(c):
    k = c.kind
    if k == "run":
        return ("없음", "내가 띄워야 돈다", False) if _backstop(c) is not None else ("필요 없음", "세션이 살아 있다", False)
    if _queued(c):
        return "승인 대기열", "자리가 나면 관제소가 띄운다", False
    why = {"close": "남은 판이 없어 필요 없다", "B1": "자동 발사는 다시 시도하지 않는다", "B2": "내가 닫거나 띄워야 움직인다",
           "B3": "끊긴 회차는 저절로 다시 뜨지 않는다", "idle": "내가 띄워야 돈다", "manual": "내가 띄워야 돈다",
           "coordwait": "보류가 풀리면 이슈 조정자가 띄운다"}
    return "없음", why.get(c.code or k, ""), False


# ── 마지막 기록과 이상 없음 ─────────────────────────────────────────────────

def _machine(text):
    """남은 일을 말하지 않는 줄 — 관제소가 남긴 것과, 화면에서 닫았다 취소한 흔적(안 거르면 취소한 이슈의 남은 일이 그 두 줄에 가린다)."""
    return text.startswith(MACHINE) or text.endswith(issues.CLOSE_LOG_TAIL) or text == issues.UNDO_LOG


def _record(c):
    """(라벨, 글) — 기계가 남긴 줄을 거른 가장 새 로그. 머지 뒤 안 닫힌 이슈는 머지 뒤의 것만, 자르지 않고 준다(남은 일이 거기 적혀
    있어 닫을지 정하는 근거다). 나머지는 앞을 줄이고 끝을 살린다."""
    if c.kind in ("done", "run", "coord", ASK_KIND):
        return None
    since = c.turn["broken"]["at"] if c.code == "B2" else ""
    e = next((x for x in c.logs if x["at"] > since and (x["text"] or "").strip() and not _machine(x["text"])), None)
    if e is None:
        return None
    text, at = e["text"].strip(), _hm(e["at"], c.today)
    if c.code == "B2":
        return f"머지 뒤 마지막 기록 {at}", text
    return f"마지막 기록 {at}", text if len(text) <= RECORD_MAX else "…" + text[-(RECORD_MAX - 1):].lstrip()


def _ok(c):
    k = c.kind
    if k == "done":
        left = len(pan_ledger.unfinished(c.pans))
        if left:
            return f"닫혔고 도는 세션이 없다. 장부에는 안 끝난 판이 {left}판 있다"
        return "닫혔고 남은 판도 도는 세션도 없다"
    if k == "resv":
        if _date_block(c) or _pf_block(c):
            return ""
        # 본문 자원을 안 쟀으면 떠서 막힐지 모른다 — 막는 것이 없다고 장담하지 않는다
        measured = (c.ctx.get("pf") or {}).get("unreach") is not None
        return "예약이 켜져 있고 막는 것이 없다" if measured else "예약이 켜져 있다"
    if k == "wait":
        tag = c.turn["wait"]["tag"]
        return "" if c.turn.get("unassigned") or _pf_block(c) else {"wait:push": "기다리는 push 가 아직 안 끝났다", "wait:slot": "자리가 아직 안 났다",
                                                                            "wait:acct": "계정 여유를 기다린다", "wait:api": "API 자리가 아직 안 났다", "wait:pc": "다른 PC 가 돌아오기를 기다린다"}.get(
            tag, "기다리는 머지가 아직 들어가지 않았다")
    if k == "held":
        mine = "내가 세운 보류가 예약보다 앞선다" if c.turn["short"] else "보류는 풀 때까지 그대로 선다"
        return f"{mine}. 고칠 것은 없다"
    return {"run": "세션이 살아 있고 나를 기다리는 물음이 없다", "idle": "끊긴 것도 막힌 것도 없다",
            "coordwait": "스스로 승인한 하위 이슈라 보류 풀림을 기다린다. 고칠 것은 없다",
            "manual": {"fail": "", "cancel": "예약을 취소해 저절로 뜨지 않는다", "repo": "저장소를 안 골라 저절로 뜨지 않는다"}.get(
                mark_by(c.logs)[0], "넘긴 세션이 띄우기를 사람에게 맡겼다"),
            "archived": "" if c.turn.get("broken") else "보관한 이슈라 목록에서 숨어 있다"}.get(k, "")


# ── 고치는 동작 ─────────────────────────────────────────────────────────────

def _fixes(c):
    """고치는 동작 — 산 세션이 있거나 있는지 모르면 없다(산 세션 위에 또 띄우지 않는다). 띄울 수 없는 이슈에는 예약도 안 권한다."""
    k = c.kind
    if c.ctx.get("live") or k in ("unknown", "coord", "done", "run", "ask", ASK_KIND):
        return ()
    if tracker.coord_held(c.row):         # 스스로 승인한 조각 — 선행이 걸려도 띄우기를 권하지 않는다(이슈 #20306 결정 3)
        return ()
    if k == "held":
        return (_fix_unhold(c),)
    if k == "close":
        return (_fix_close(c, "완료"),)
    if c.code == "B2":
        return _fix_close(c, ""), _fix_launch(c)
    if k == "resv":
        return _fix_book(c, "edit"), _fix_now(c)
    if k == "wait":
        return _fix_cancel(c), _fix_now(c)
    if k in _LAUNCH_KINDS:
        launch = _fix_launch(c)
        return (launch, _fix_book(c, "book", "다시 예약" if k == "past" else "")) if launch.changes else (launch,)
    if (k in ("dep", "archived", "merge") and c.ctx.get("branch") in _LINE_LAUNCH):
        return (_fix_launch(c),)
    return ()


def _fix_launch(c):
    import next_view as nv
    ctx, row = c.ctx, c.row
    warned = ctx.get("pf_seen") or (ctx.get("fail") or {}).get("maybe")
    label = ("그래도 " if warned else "") + ("다시 띄우기" if ctx["rounds"] else "띄우기")
    take = c.refusal.startswith(_NOT_MINE) and bool(tracker.teamsync_for_issue(c.conn, row["id"]).login(c.conn))
    # 세션을 못 띄우는 저장소(이슈 #20028) — 단추가 잠긴다. 「안 정함」 이슈(`ctx["pick"]`)는 잠그지 않는다: 띄우기 판의 라디오를 고르면 풀리는
    # 단추를 머리 줄이 그린다(이슈 #20179 판 5 작업 4). 다른 PC 에 뜰 이슈의 까닭은 그 PC 의 것이고 단추 곁에 선다(`next_view._pc_shut`)
    locked = "" if ctx.get("pick") is not None or getattr((ctx.get("opts") or {}).get("pcs"), "home", "") else repo_pick.blocked(ctx["repo"]) if ctx.get("repo") else ""
    stop = issues._migrate_hold_line(row) or ("" if take else c.refusal) or locked
    if stop:
        return Fix("launch", label, (), "", stop)
    out = [("세션", "없음", f"{nv._round_no(ctx)}회차")]
    if ctx.get("opts"):
        out.append(("옵션", "", nv.opt_words(ctx["opts"], html=False)))
    if take:
        out.append(("담당", row.get("assignee") or "없음", "나"))
    if row["state"] != "doing":
        out.append(("이슈 상태", _state(row), tracker.STATE_LABEL["doing"]))
    left = _left_resv(c)
    if left:
        out.append(("예약", "", left))
    return Fix("launch", label, tuple(out), "", "")


def _launched_row(c):
    """손으로 띄운 뒤의 이슈 행 — `issues._mark_doing` 이 바꾸는 상태와 떼는 꼬리표, 비우는 장부 없는 예약."""
    gone = {tracker.WAIT_DECISION_TAG, tracker.WAIT_SLOT_TAG, *tracker.LINE_TAGS, tracker.WAIT_PC_TAG, tracker.NO_LAUNCH_TAG}
    if issues.self_merge_landed(c.conn, c.row["id"]):
        gone.add("wait:merge")
    return dict(c.row, state="doing", resv_at="", resv_cond="", resv_woke="",
                tags=",".join(t for t in chain_state._tags(c.row) if t not in gone))


def _left_resv(c):
    """먼저 띄워도 남는 예약 — 그 예약이 오면 회차가 한 번 더 뜬다. 없으면 ""."""
    import next_view
    row, iid = _launched_row(c), c.row["id"]
    r = reserve.of(c.conn, row, c.today)
    waits = [t for t in chain_state._tags(row) if t in chain_state.WAIT_TAGS]
    if r is not None and not r.past:        # 앞날 예약은 남의 사건을 막는다. 제 머지를 기다린 것만 먼저 뜬다(`chain_state.kind_of`)
        own = chain_state._self_awaited(c.conn, iid) is not None and chain_state._merge_gone(c.conn, row) is None
        waits = ["wait:merge"] if "wait:merge" in waits and own else []
    out = []
    if waits and not chain_state._waits_gone(c.conn, row):
        info = chain_state._wait_info(c.conn, row, waits)
        who = ", ".join(f"#{i}" for i in info["ids"])
        out.append("다음 push 뒤에 또 뜬다" if info["tag"] == "wait:push" else
                   f"{who} {next_view._hex_josa(who)} 머지되면 또 뜬다" if who else "이 이슈의 머지가 들어가면 또 뜬다")
    if r is not None and (not r.past or _missed(r, c)):
        day = reserve.NEXT if _missed(r, c) else resvtime.short(reserve.stamp(r))
        stop = launchgate.block(c.conn, row, by="date", today=c.today) or c.wake
        out.append(f"{r.at[5:]} 그대로 — {stop}" if stop else f"{day} 에 또 뜬다")
    return " · ".join(out)


# ── 창에서 하는 동작(`resv_view`) ───────────────────────────────────────────

def at_text(day, hm=resvtime.LEGACY_AT):
    """「12-13(일) 08:00」·「12-13(일) 18:30」."""
    return resvtime.text(day, hm)


def _booked_row(c, old, day, hm):
    """그때로 예약한 뒤의 이슈 행 — `resvact._write` 가 바꾸는 장부나 칸과 떼는 표식."""
    pan = reserve.target_pan(c.pans, old)
    gone = {tracker.NO_LAUNCH_TAG} | (set(chain_state.WAIT_TAGS) if chain_state._b4(c.conn, c.row, c.now) else set())
    row = dict(c.row, tags=",".join(t for t in chain_state._tags(c.row) if t not in gone))
    if pan is None:
        return dict(row, resv_at=resvtime.stamp(day, hm), resv_cond="", resv_woke="")
    return dict(row, body=pan_ledger.set_status(row["body"], pan.k, f"기다림 {resvtime.ledger_when(day, hm)} — {reserve.COND_BLANK}"))


def _moved(c, turn):
    """갈래가 `turn` 으로 바뀌면 이슈 목록(차례별)의 묶음이 어디로 가나 — [("이슈 목록", 앞, 뒤)]. 제 행이 없거나 고정했거나 그대로면 [],
    세션 목록을 모으는 중이라 지금 묶음을 모르면 [] 다."""
    frow, name = c.ctx.get("row") or {}, {k: label for k, label, _m in flow.BUCKETS}
    if frow.get("iid") != c.row["id"] or c.row.get("pinned") or frow.get("pin") or frow.get("pending"):
        return []
    to = flow.bucket_if(c.conn, c.row, {"short": "", "broken": None, **turn}, now=c.now)
    return [] if to == frow["bucket"] else [("이슈 목록", name[frow["bucket"]], name[to])]


def _fix_book(c, kind, label=""):
    """예약 걸기(`book`)와 변경(`edit`). 약속하는 날짜는 창이 처음 고른 것이다 — 걸기는 내일, 변경은 지금 날짜. 함께 기다리는 다른 판의
    날짜가 더 이르면 뒤 값은 그 판의 날짜다."""
    import next_view as nv
    old, label = reserve.of(c.conn, c.row, c.today), label or WINDOW[kind]
    why = resvact.blocked(c.conn, c.row, old)
    if why:
        return Fix(kind, label, (), "", why)
    rm = reserve.room(c.conn, c.row)
    at = old.at if kind == "edit" and old else (_dt.date.fromisoformat(c.today) + _dt.timedelta(days=1)).isoformat()
    hm = old.hm if kind == "edit" and old else resvtime.LEGACY_AT
    first = reserve.of(c.conn, _booked_row(c, old, at, hm), c.today)
    was = resvact.ROOM_WORD if rm else at_text(old.at, old.hm) + (" · 지남" if old.past else "") if old else "없음"
    to = resvact.ROOM_WORD if kind == "edit" and rm else at_text(first.at, first.hm) + (f" · 판 {first.pan}" if first.at != at else "")
    opts = nv.opt_words(issues.manual_launch_opts(c.conn, c.row["id"], c.row, auto=True), html=False)
    out = [("예약", "" if was == to else was, to), ("뜨는 것", "", f"{nv._round_no(c.ctx)}회차 · {opts}")]
    if not c.row.get("assignee") and tracker.teamsync_for_issue(c.conn, c.row["id"]) is not None:
        out.append(("담당", "없음", "나"))
    return Fix(kind, label, (*out, *_moved(c, {"kind": "resv", "word": "", "resv": first})), "", "")


def _pan_next(c):
    """장부 없는 예약을 먼저 쓰면 제 날짜로 돌아오는 기다림 판(`reserve.row_leads` 가 풀린다) — 「판 2 의 기다림은 12-10 에 깨운다」, 없으면 ""."""
    if c.wake or not reserve.row_leads(c.row, c.pans):
        return ""
    waits = [p for p in c.pans if p.state == "기다림" and not pan_ledger.pan_woken(c.conn, c.row["id"], p.k, p.when)]
    if not waits:
        return ""
    p = min(waits, key=lambda x: resvtime.stamp(x.date, x.hm))
    late = resvtime.stamp(p.date, p.hm) <= c.now.strftime("%Y-%m-%dT%H:%M")
    return f"판 {p.k} 의 기다림은 {reserve.NEXT if late else resvtime.short(p.when)} 에 깨운다"


def _resv_words(c):
    """지금 예약을 부르는 말 — 「12-13(일) 08:00」·「#2306 머지되면」, 둘 다면 잇는다."""
    old = reserve.of(c.conn, c.row, c.today)
    waits = [c.turn["word"]] if c.kind == "wait" else [chain_state.WAIT_WORD[t] for t in resvact.waits_of(c.row)]
    return " · ".join([w.removeprefix("예약 · ") for w in waits] + ([at_text(old.at, old.hm)] if old else []))


def _fix_cancel(c):
    why = resvact.cancel_blocked(c.conn, c.row)
    if why:
        return Fix("cancel", WINDOW["cancel"], (), "", why)
    moved = _moved(c, {"kind": "held", "word": chain_state.MANUAL_WORD, "resv": None})
    return Fix("cancel", WINDOW["cancel"], (("예약", _resv_words(c), "없음 — 내가 띄울 때까지 안 뜬다"), *moved), "", "")


def _fix_now(c):
    """예약보다 먼저 띄우기 — 바뀌는 것은 띄우기와 같고 예약 줄이 더 자세하다. 장부의 날짜는 남아 그날 또 뜨고, 장부 없는 예약은 쓴 것으로
    끝난다(결정 20018.2)."""
    f, old = _fix_launch(c), reserve.of(c.conn, c.row, c.today)
    if not f.changes:
        return f._replace(kind="now", label=WINDOW["now"])
    out, left, words = [x for x in f.changes if x[0] != "예약"], _left_resv(c), _resv_words(c)
    if c.kind == "resv" and left:
        again = f"{reserve.NEXT} 에 또 뜬다" if _missed(old, c) else "그때 또 뜬다"
        out.insert(1, ("예약", "", f"{at_text(old.at, old.hm)} 그대로 — {c.wake or again}"))
    elif left:
        out.insert(1, ("예약", "", left))
    elif words:
        out.insert(1, ("예약", words, " · ".join(x for x in (USED, _pan_next(c)) if x)))
    cond = resvact.clean_cond(old.cond) if old else ""
    return Fix("now", WINDOW["now"], (*out, *([("먼저 잴 것", "", cond)] if cond else ())), "", "")


class Plan(NamedTuple):
    """창이 그릴 재료(`resv_view`)."""
    c: object
    fix: object        # `WINDOW` 의 Fix — 바뀌는 것이 비면 할 수 없고 `hint` 가 까닭이다
    old: object        # 지금 예약(`reserve.Resv`) 또는 None
    other: object      # 함께 기다리는 다른 판의 가장 이른 예약 — 이보다 늦게 잡아도 이 날짜에 먼저 뜬다. 없으면 None
    stop: str          # 걸어도 그날 못 뜨는 까닭, 없으면 ""
    gone: tuple = ()   # 「할 일 없음」의 다음 동작 (글, 주소, 아이콘, 단추 글) — 예약이 왜 없어졌는지 가를 때만(이슈 #20485 3-2 판단 21)
    room: object = None    # 「계정 여유가 돌아오면」 예약(`reserve.room`), 없으면 None


NO_RESV = "지금은 예약이 없다. 그새 떴거나 다른 곳에서 취소했다"


def _gone(c):
    """예약이 없어진 까닭과 다음 동작 하나 — (글, 주소, 아이콘, 단추 글). 마지막 예약(`resv_on`) 뒤에 회차가 떴으면 그 회차 보기, 그 뒤
    취소 로그가 있으면 새로 예약하기, 가를 기록이 없으면 지금 글 + 새로 예약하기(설계 7절 「할 일 없음」)."""
    iid = c.row["id"]
    book = (f"/issues/{iid}/resv?do=book", "event", "새로 예약하기")
    on = c.conn.execute("SELECT at FROM session_event WHERE issue_id=? AND kind=? ORDER BY id DESC LIMIT 1",
                        (iid, pan_ledger.RESV_ON_EV)).fetchone()
    if on is None:
        return (NO_RESV, *book)
    since = on["at"]
    sess = c.conn.execute("SELECT id, created FROM issue_session WHERE issue_id=? AND created>=? ORDER BY id LIMIT 1",
                          (iid, since)).fetchone()
    cx = c.conn.execute("SELECT at FROM issue_log WHERE issue_id=? AND at>=? AND text LIKE ? ORDER BY id DESC LIMIT 1",
                        (iid, since, reserve.CANCEL_HEAD + "%")).fetchone()
    if cx is not None and (sess is None or cx["at"] >= sess["created"]):
        return (f"{_hm(cx['at'], '')} 에 예약을 취소했다 — 내가 띄울 때까지 안 뜬다", *book)
    if sess is not None:
        n = c.conn.execute("SELECT COUNT(*) FROM issue_session WHERE issue_id=? AND id<=?", (iid, sess["id"])).fetchone()[0]
        return (f"{n}회차가 {_hm(sess['created'], '')} 에 떠서 예약은 쓰였다", f"/issues/{iid}#launch", "play_circle", f"{n}회차 보기")
    return (NO_RESV, *book)


def plan(conn, row, ctx, do, *, today=None, now=None):
    """창 하나의 재료. `ctx` 는 `of` 와 같다. 주소로 바로 열 수 있어 지금 할 수 없는 동작이면 그 까닭을 준다."""
    c = _collect(conn, row, ctx, today, now)
    old, why, rm = reserve.of(conn, row, c.today), "", reserve.room(conn, row)
    if row["state"] != "done" and (do == "edit" and old is None and rm is None
                                   or do == "cancel" and old is None and not resvact.waits_of(row)):
        return Plan(c, Fix(do, WINDOW[do], (), "", NO_RESV), old, None, "", _gone(c))
    if do == "now" and (c.kind in ("done", "coord", "unknown", ASK_KIND) or ctx.get("live")):
        why = "닫힌 이슈다" if c.kind == "done" else _conclude(c)[0]
    if why:
        return Plan(c, Fix(do, WINDOW[do], (), "", why), old, None, "", (), rm)
    if do == "now":
        return Plan(c, _fix_now(c), old, None, "", (), rm)
    if do == "cancel":
        return Plan(c, _fix_cancel(c), old, None, "", (), rm)
    fix = _fix_book(c, do)
    if not fix.changes:
        return Plan(c, fix, old, None, "", (), rm)
    last = "9999-12-31"
    first = reserve.of(conn, _booked_row(c, old, last, resvtime.LEGACY_AT), c.today)
    return Plan(c, fix, old, first if first.at != last else None, _date_block(c, _booked_row(c, old, last, resvtime.LEGACY_AT)),
                (), rm)


def _fix_unhold(c):
    """보류 풀기 — 푼 뒤의 갈래는 상태만 바꾼 행으로 `chain_state.kind_of` 에 다시 묻는다."""
    row = dict(c.row, state=tracker.released_state(c.conn, c.row["id"]))
    out = [("이슈 상태", _state(c.row), _state(row))]
    paused = reserve.of_row(c.row, c.today) is not None or bool(c.turn["short"])
    if paused:
        out.append(("예약", "멈춤", _after_unhold(c, row)))
    return Fix("unhold", "보류 풀기", tuple(out), "", "")


def _after_unhold(c, row):
    import next_view
    t, n = chain_state.kind_of(c.conn, row, live=set(), today=c.today), next_view._round_no(c.ctx)
    if t["kind"] == "wait":
        return f"{t['word'].removeprefix('예약 · ')} {n}회차"
    r = t["resv"]
    if c.wake and (t["kind"] == "resv" or t["kind"] == "past" and _missed(r, c)):
        return f"저절로 안 뜬다 — {c.wake}"
    if t["kind"] in ("resv", "past") and _missed(r, c):
        return f"{reserve.NEXT} 에 {n}회차"
    if t["kind"] == "resv":
        return f"{_day(r.at)} {r.hm} 에 {n}회차"
    return f"저절로 안 뜬다 — {chain_state.row_text(t)}"


def _fix_close(c, pre):
    after = f"닫힘({pre})" if pre else "닫힘"
    out = [("이슈 상태", _state(c.row), after)]
    moved = _list_move(c)
    if moved:
        out.append(("이슈 목록", *moved))
    out.append(("이어지는 일", "", _unblocks(c)))
    hint = f"{c.turn['short']}이라 {pre}를 골라 뒀다" if pre else CLOSE_HINT
    return Fix("close", f"{pre}로 닫기" if pre else "닫기", tuple(out), pre, hint)


def _unblocks(c):
    """닫으면 풀리는 이슈 — 닫은 뒤에 세는 `tracker.unblocked_by_done` 과 같은 답을 닫기 전에 낸다."""
    iid = c.row["id"]
    # 확정 선행(proposed=0)만 센다 — `unblocked_by_done` 이 그렇게 바뀌었다(#736 2항, 이슈 #1763).
    waiting = [r[0] for r in c.conn.execute(
        "SELECT i.id FROM issue_dep d JOIN issue_task i ON i.id = d.issue_id"
        " WHERE d.dep_id=? AND d.proposed=0 AND i.state != 'done' ORDER BY i.id", (iid,))]
    stuck = {i for i in waiting if c.conn.execute(
        "SELECT 1 FROM issue_dep d JOIN issue_task b ON b.id = d.dep_id"
        " WHERE d.issue_id=? AND d.proposed=0 AND d.dep_id<>? AND b.state != 'done' LIMIT 1", (i, iid)).fetchone()}
    free = [i for i in waiting if i not in stuck]
    if free:
        return " · ".join(f"#{i}" for i in free) + " 의 선행이 풀린다"
    if stuck:
        return "없음 — " + " · ".join(f"#{i}" for i in sorted(stuck)) + " 은 다른 선행이 남았다"
    return "없음 — 이 이슈를 기다리던 이슈가 없다"


def _list_move(c):
    """닫으면 이슈 목록(차례별)의 어느 구획에서 어디로 가나 — (앞, 뒤), 고정한 이슈는 자리를 지키므로 None. 흐름의 규칙
    (`flow.rows`·`flow.exception_ids`)을 이 이슈가 닫힌 구성원이라고 치고 묻는다."""
    iid, frow = c.row["id"], c.ctx.get("row") or {}
    name = {k: label for k, label, _m in flow.BUCKETS}
    shown = frow.get("iid") == iid
    if c.row.get("pinned") or (shown and frow.get("pin")):
        return None
    before = name[frow["bucket"]] if shown else name["me"]          # 열린 이슈는 제 행이 있다 — 여기 오는 것은 보관 중인 것뿐이다
    left = _left_blockers(c.conn, iid)
    if left:
        more = f"#{left[0]}" + (f" 외 {len(left) - 1}건" if len(left) > 1 else "")
        return before, WAIT_MOVE.format(more=more)
    idx = tracker.chain_index(c.conn)
    root = idx[iid][0] if iid in idx else iid
    ms = [{"id": i, "state": "done" if i == iid else st} for i, (r, st, _d) in idx.items() if r == root]
    merges = tracker.merge_reqs(c.conn)
    superseded, dcounts = merge_queue.superseded_fn(merges), tracker.open_decision_counts(c.conn)

    def mine(ids):                          # 닫아도 남는 내 차례 — 다시 올릴 머지 실패나 답할 결정
        return bool(flow._open_fails([m for m in merges if m["issue_id"] in ids], superseded)) or any(dcounts.get(i) for i in ids)

    opened = [m["id"] for m in ms if m["state"] != "done"]
    if not opened:
        if shown and frow["bucket"] == "run":
            return before, before
        return before, name["me" if mine({m["id"] for m in ms}) else "done"]
    tree = donefacts.tree(c.conn)
    seen = [i for i in opened if not ((tree.get(i) or (None, ""))[1] or "") > c.today]
    if not seen:
        return before, "안 보임 — 남은 이슈가 모두 보관 중이다"
    rep = min(seen)
    if iid in flow.exception_ids(ms, tree, rep_id=rep, today=c.today) and not mine({iid}):
        return before, name["done"]
    return before, f"#{rep} 줄에 접힌다"
