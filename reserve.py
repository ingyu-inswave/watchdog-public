"""예약 판정(이슈 #20018, 설계 `specs/2026-12-07-reserve-diagnose-design.md` 2절).

예약은 저장하는 상태가 아니라 계산하는 사실이다 — 안 끝난 판이 하나 이상이고 그 판이 모두 기다림이면 예약이다. 장부로 말할 수 없는
이슈(장부가 없거나 할 판이 여럿이다)는 이슈 행에 적은 때(날짜·시각 또는 「계정 여유가 돌아오면」, `tracker.resv_set`)가 예약이다. 둘 다 있으면 장부가 이긴다. 이슈 상태
(진행·보류)와 상관없이 같은 답이 나와야 화면마다 말이 안 갈린다. 여기서는 읽기만 한다.

예약이 있다는 사실과 이슈의 갈래는 다르다 — 산 세션이나 열린 결정이 예약보다 앞선다. 화면은 `chain_state.kind_of` 의
갈래를 읽고, 이 모듈은 그 판정과 낱말의 재료다. `issues`·`flow`·`batch` 를 싣지 않는다(그쪽이 이 모듈을 싣는다)."""
import datetime as _dt
import json
import re
from typing import NamedTuple

import pan_ledger
import resvtime
import tracker

NEXT = "다음 차례(10분 안)"          # 막힌·놓친 예약이 다시 뜨는 때 — 배치 tick(`resvtime.TICK_MIN`)이 깨운다(이슈 #20485 3-2)
COND_HEAD = "뜨면 먼저: "           # 조건은 떠서 처음 잴 것이지 떠야 할 조건이 아니다 — 차야 뜨는 것처럼 읽히지 않게 붙인다
COND_BLANK = "남은 일을 이어서 한다"   # 장부의 조건 글은 비울 수 없다 — 사람이 비우고 잡은 예약은 이 글을 적는다
CANCEL_HEAD = "[예약 취소]"          # 사람이 취소한 이슈 로그의 머리(`resvact.cancel`)
ROW_DATE = "이 관제소에 적은 날짜"      # 장부 없는 예약의 출처 — 장부 예약이 「판 k/N」·「판 장부의 날짜」라고 하는 자리에 선다
WHY_MISSED = "그때 안 떴다 · 막은 것이 풀리면 10분 안에 뜬다"     # 안 깨운 기다림은 막은 것이 풀리면 다음 tick 이 띄운다
WHY_STALE = "떴는데 날짜가 그대로다"
WHY_BLOCKED = "그날 못 떴다"
WHY_BACKSTOP = "회차가 너무 많아 멈췄다"
_LAUNCH_CODE = re.compile(r"^(?:launch-[a-z]+:|미발사 —)\s*")


class Resv(NamedTuple):
    at: str            # YYYY-MM-DD
    cond: str          # 뜨면 먼저 잴 것, 장부 없는 예약은 비어도 된다
    pan: int           # 그 판의 번호 k, 0 이면 장부 없는 예약(`n`·`left` 도 0)
    n: int             # 판 머리 「k/N」 의 N
    left: int          # 안 끝난 판 수
    past: bool         # 지난 예약 — 날짜가 지났는데 안 깨웠거나, 깨웠는데 날짜가 그대로다
    why: str           # 지난 까닭, 지난 예약이 아니면 ""
    hm: str = resvtime.LEGACY_AT    # 그 예약의 시각 HH:MM(이슈 #20485 3-2) — 시각 없는 옛 값은 08:00


def _waits(body):
    """안 끝난 판이 모두 기다림이면 그 판들(때 순, 같은 때는 장부 순), 아니면 []."""
    if pan_ledger.BEGIN not in (body or ""):       # 열린 이슈마다 부른다 — 장부 없는 본문은 줄을 나누지 않고 거른다
        return []
    return sorted(pan_ledger.all_waiting(pan_ledger.parse_ledger(body) or []), key=lambda p: resvtime.stamp(p.date, p.hm))


def _resv(p, left, past=False, why=""):
    return Resv(at=p.date, cond=p.cond, pan=p.k, n=p.n, left=left, past=past, why=why, hm=p.hm or resvtime.LEGACY_AT)


def _row_at(row):
    return tracker._row_get(row, "resv_at") or ""


def _row_resv(row, today):
    """이슈 행에 적은 예약, 없으면 None. 깨웠는데 안 뜬 까닭도 행에 있어(`resv_woke`) DB 를 안 읽는다."""
    day, hm = resvtime.split(_row_at(row))
    if not day:
        return None
    woke, late = tracker._row_get(row, "resv_woke") or "", day < today
    return Resv(at=day, cond=tracker._row_get(row, "resv_cond") or "", pan=0, n=0, left=0, past=late or bool(woke),
                why=_woken_why(woke) if woke else WHY_MISSED if late else "", hm=hm)


def row_leads(row, pans):
    """아직 안 쓴 이슈 행 예약이 이 이슈의 다음 발사인가 — 장부(`pans`)가 예약이 아닐 때만이다. 그동안 함께 있는 기다림 판은 날짜가 와도
    안 깨운다. 먼저 뜨면 그 발사가 사람이 잡은 날짜와 조건을 지운다(`issues._mark_doing`)."""
    return bool(_row_at(row)) and not tracker._row_get(row, "resv_woke") and not pan_ledger.all_waiting(pans)


def of_row(row, today):
    """이슈 행만 읽은 예약(순수) — 예약이 아니면 None. 장부의 깨움 기록을 모르므로 장부 예약의 `past` 는 날짜가 오늘보다 앞인 것뿐이고,
    닫힌 이슈와 사람 보류도 못 가른다. 화면 판정은 `of` 다."""
    waits = _waits(tracker._row_get(row, "body"))
    if not waits:
        return _row_resv(row, today)
    late = waits[0].date < today
    return _resv(waits[0], len(waits), late, WHY_MISSED if late else "")


def of(conn, row, today=None):
    """이슈 행(dict)의 예약 — 닫힌 이슈와 사람이 세운 보류는 None. 아직 안 깨운 기다림 판 가운데 가장 이른 날짜이고, 모두
    깨웠으면 가장 늦게 깨운 날짜의 지난 예약이다. 깨움 기록은 날짜가 오늘 이하인 판만 묻는다(앞날은 깨웠을 수 없다). 장부가 예약이
    아니면 이슈 행에 적은 날짜다."""
    if row["state"] == "done":
        return None
    waits = _waits(row["body"])
    if not waits and not _row_at(row):
        return None
    if row["state"] == "hold" and not pan_ledger.wait_hold_is_ours(conn, row["id"]):
        return None
    today = today or tracker.today_str()
    if not waits:
        return _row_resv(row, today)
    last = None
    for p in waits:
        note = pan_ledger.wake_note(conn, row["id"], p.k, p.when) if p.date <= today else None
        if note is None:
            late = p.date < today
            return _resv(p, len(waits), late, WHY_MISSED if late else "")
        if last is None or p.date > last[0].date:
            last = (p, note)
    return _resv(last[0], len(waits), True, _woken_why(last[1]))


def row_pan(row):
    """이슈 행 예약을 깨우기 판으로(k 0) — `batch` 의 깨우기가 장부 판과 같은 길로 다룬다(이슈 #20485 3-2)."""
    day, hm = resvtime.split(tracker._row_get(row, "resv_at") or "")
    return pan_ledger.Pan(k=0, n=0, title="", date=day, hm=hm, cond=tracker._row_get(row, "resv_cond") or "")


def stamp(resv):
    """예약의 때 `YYYY-MM-DDTHH:MM` — 예약 창의 `was`(낙관 잠금)와 짧은 글의 재료."""
    return resvtime.stamp(resv.at, resv.hm)


class Room(NamedTuple):
    """「계정 여유가 돌아오면」으로 건 예약(이슈 #20485 3-2)."""
    k: int          # 장부 판 번호, 0 이면 판 없음
    date: str       # 그 판의 깨움 열쇠(`Pan.when`), 판 없으면 ""
    cond: str       # 뜨면 먼저 잴 것
    at: str         # 건 때(사건 시각)


def room(conn, row):
    """「계정 여유가 돌아오면」으로 건 예약, 아니면 None — `wait:acct` 를 달았고 가장 최근 `acct_wait` 사건의 `wake.room` 이 참이다.
    엔진이 정한 때를 계정 여유에 막혀 맡긴 것(`wake.room` 없음)은 계정 여유 예약이 아니다 — 그 이슈의 예약은 원래 때다."""
    if tracker.WAIT_ACCT_TAG not in (row["tags"] or "").split(","):
        return None
    ev = conn.execute("SELECT at, detail FROM session_event WHERE issue_id=? AND kind=? ORDER BY id DESC LIMIT 1",
                      (row["id"], tracker.ACCT_WAIT_EV)).fetchone()
    try:
        wake = (json.loads(ev["detail"]) or {}).get("wake") if ev else None
    except (ValueError, AttributeError, TypeError):
        wake = None
    if not isinstance(wake, dict) or not wake.get("room"):
        return None
    return Room(int(wake.get("k") or 0), str(wake.get("date") or ""), str(wake.get("cond") or ""), ev["at"])


def target_pan(pans, resv):
    """예약을 장부에 적는다면 그 판, 장부에 못 적으면 None(이슈 행에 적는다). 그 판 하나를 기다림으로 두면 이슈가 예약이 되는 판이다 —
    이미 장부 예약이면 화면이 부르는 판(`resv` 는 `of` 의 답), 아니면 안 끝난 판 가운데 기다림이 아닌 하나. 할 판이 여럿이면 하나만
    기다림으로 두어도 다음 판을 해도 되는 것으로 읽혀 예약이 안 된다."""
    left = pan_ledger.unfinished(pans or [])
    if resv is not None and resv.pan:
        return next((p for p in left if p.k == resv.pan), None)
    todo = [p for p in left if p.state != "기다림"]
    return todo[0] if len(todo) == 1 else None


def _woken_why(note):
    """깨운 줄의 꼬리나 `resv_woke`(`batch.wake_waiting_pans` 의 outcome) → 지난 까닭 한 마디. 막힌 것은 그 줄의 첫 문장이다."""
    outcome, _, line = note.partition(":")
    if outcome == "backstop":
        return WHY_BACKSTOP
    if outcome != "blocked":
        return WHY_STALE
    return _LAUNCH_CODE.sub("", line.strip()).split(" — ")[0].strip() or WHY_BLOCKED


def made_after(conn, iid, at, log_id):
    """발사 실패 기록(`at`, 이슈 로그 번호 `log_id`)보다 나중에 기다림을 걸었나 — 장부 상태 로그나 예약 사건(옛 이름 `pan_wait_block` 포함).
    로그끼리는 같은 초를 행 번호로 가른다. 사건도 보는 까닭: 같은 날짜로 다시 걸면 장부가 안 바뀌어 로그가 없다."""
    head = f"{pan_ledger.LOG_TAG} 판 "
    return conn.execute(
        "SELECT 1 FROM issue_log WHERE issue_id=? AND substr(text, 1, ?)=? AND instr(text, '→ 기다림 ')>0"
        " AND (at>? OR (at=? AND id>?)) UNION ALL "
        "SELECT 1 FROM session_event WHERE issue_id=? AND kind IN (?,?) AND at>=? LIMIT 1",
        (iid, len(head), head, at, at, log_id, iid, pan_ledger.RESV_ON_EV, pan_ledger.WAIT_BLOCK_EV, at)).fetchone() is not None


def canceled_after(conn, iid, at, log_id):
    """발사 실패 기록보다 나중에 사람이 예약을 취소했나 — 잣대는 `made_after` 와 같다. 실패를 보고도 안 띄우기로 정한 것이라, 그 표식
    (`hold:no-launch`)이 서 있는 동안 앞선 실패는 끊김이 아니다."""
    return conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND substr(text, 1, ?)=? AND (at>? OR (at=? AND id>?)) LIMIT 1",
                        (iid, len(CANCEL_HEAD), CANCEL_HEAD, at, at, log_id)).fetchone() is not None


def canceled_since_run(conn, iid):
    """사람이 예약을 취소한 뒤로 한 번도 안 돌았나(이슈 #20579) — 그러면 지금 선 `hold:no-launch` 는 사람이 일부러 멈춘 것이다. 띄우면 그
    표식이 떨어지므로, 취소 뒤에 세션이 떴으면 지금 표식은 그 뒤에 다른 손이 단 것이다."""
    at = conn.execute("SELECT MAX(at) FROM issue_log WHERE issue_id=? AND substr(text, 1, ?)=?",
                      (iid, len(CANCEL_HEAD), CANCEL_HEAD)).fetchone()[0]
    return at is not None and conn.execute("SELECT 1 FROM issue_session WHERE issue_id=? AND created>? LIMIT 1",
                                           (iid, at)).fetchone() is None


# ── 낱말 — 화면과 CLI 가 예약을 부르는 말은 여기 하나다 ─────────────────────

def word(resv, today):
    """「예약 12-13」·「예약 12-13 18:30」·「예약 오늘 08:00」·「예약 내일 18:30」·「지난 예약 11-27」."""
    if resv.past:
        return f"지난 예약 {resv.at[5:]}"
    if resv.at == today:
        return f"예약 오늘 {resv.hm}"
    if resv.at == (_dt.date.fromisoformat(today) + _dt.timedelta(days=1)).isoformat():
        return f"예약 내일 {resv.hm}"
    return f"예약 {resv.at[5:]}" + ("" if resv.hm == resvtime.LEGACY_AT else f" {resv.hm}")      # 판단 19


def row_date(row):
    """열림·진행 행의 예약 날짜 — 예약이 아니면 "". 상태와 본문, `resv_at` 만 읽는다(순수) — 칸을 골라 읽는 질의는 셋을 다 고른다."""
    if row["state"] not in ("open", "doing"):
        return ""
    waits = _waits(tracker._row_get(row, "body"))
    return waits[0].date if waits else _row_at(row)[:10]


def state_word(row):
    """상태만 말하는 자리(찾기·프로젝트·요건·일정·보고)의 낱말 — 예약이면 「예약 12-13」, 그 밖은 저장된 상태 이름.

    오늘을 안 보므로 「내일」·「지난 예약」이라고 말하지 않는다 — 이름 색인처럼 한 번 지어 여러 날 쓰는 자리도 이 낱말을 싣는다.
    깨움 기록과 산 세션까지 본 글은 `chain_state.kind_of` 다."""
    at = row_date(row)
    return f"예약 {at[5:]}" if at else tracker.STATE_LABEL.get(row["state"], row["state"] or "")


def tail(resv):
    """낱말 뒤에 잇는 글 — 예약은 「뜨면 먼저: <조건>」(조건이 없으면 ""), 지난 예약은 까닭."""
    if resv.past:
        return resv.why
    return COND_HEAD + resv.cond if resv.cond else ""


def text(resv, today):
    """목록 행 글 — `word` 와 `tail` 을 「 · 」로 잇는다."""
    return " · ".join(x for x in (word(resv, today), tail(resv)) if x)
