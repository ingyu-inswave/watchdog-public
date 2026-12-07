"""예약 판정(이슈 #20018, 설계 `specs/2026-12-07-reserve-diagnose-design.md` 2절).

예약은 저장하는 상태가 아니라 계산하는 사실이다 — 안 끝난 판이 하나 이상이고 그 판이 모두 기다림이면 예약이다. 이슈 상태
(진행·보류)와 상관없이 같은 답이 나와야 화면마다 말이 안 갈린다. 원본은 판 장부 하나이고 여기서는 읽기만 한다.

예약이 있다는 사실과 이슈의 갈래는 다르다 — 산 세션이나 열린 결정이 예약보다 앞선다. 화면은 `chain_state.kind_of` 의
갈래를 읽고, 이 모듈은 그 판정과 낱말의 재료다. `issues`·`flow`·`batch` 를 싣지 않는다(그쪽이 이 모듈을 싣는다)."""
import datetime as _dt
import re
from typing import NamedTuple

import pan_ledger
import tracker

WAKE_AT = "08:00"                  # 배치 「판 깨우기」 시각(`batch.CATALOG["pan-wake"]`) — 같은 값인지 시험이 잰다
COND_HEAD = "뜨면 먼저: "           # 조건은 떠서 처음 잴 것이지 떠야 할 조건이 아니다 — 차야 뜨는 것처럼 읽히지 않게 붙인다
WHY_MISSED = f"그날 안 떴다 · 다음 {WAKE_AT} 에 뜬다"     # 안 깨운 기다림은 막은 것이 풀리면 다음 실행이 띄운다
WHY_STALE = "떴는데 날짜가 그대로다"
WHY_BLOCKED = "그날 못 떴다"
WHY_BACKSTOP = "회차가 너무 많아 멈췄다"
_LAUNCH_CODE = re.compile(r"^(?:launch-[a-z]+:|미발사 —)\s*")


class Resv(NamedTuple):
    at: str            # YYYY-MM-DD
    cond: str          # 기다림 조건 글
    pan: int           # 그 판의 번호 k
    n: int             # 판 머리 「k/N」 의 N
    left: int          # 안 끝난 판 수
    past: bool         # 지난 예약 — 날짜가 지났는데 안 깨웠거나, 깨웠는데 날짜가 그대로다
    why: str           # 지난 까닭, 지난 예약이 아니면 ""


def _waits(body):
    """안 끝난 판이 모두 기다림이면 그 판들(날짜 순, 같은 날은 장부 순), 아니면 []."""
    if pan_ledger.BEGIN not in (body or ""):       # 열린 이슈마다 부른다 — 장부 없는 본문은 줄을 나누지 않고 거른다
        return []
    left = pan_ledger.unfinished(pan_ledger.parse_ledger(body) or [])
    return sorted(left, key=lambda p: p.date) if left and all(p.state == "기다림" for p in left) else []


def _resv(p, left, past=False, why=""):
    return Resv(at=p.date, cond=p.cond, pan=p.k, n=p.n, left=left, past=past, why=why)


def of_body(body, today):
    """장부만 읽은 예약(순수) — 예약이 아니면 None. 깨움 기록을 모르므로 `past` 는 날짜가 오늘보다 앞인 것뿐이고, 닫힌 이슈와
    사람 보류도 못 가른다. 화면 판정은 `of` 다."""
    waits = _waits(body)
    if not waits:
        return None
    late = waits[0].date < today
    return _resv(waits[0], len(waits), late, WHY_MISSED if late else "")


def of(conn, row, today=None):
    """이슈 행(dict)의 예약 — 닫힌 이슈와 사람이 세운 보류는 None. 아직 안 깨운 기다림 판 가운데 가장 이른 날짜이고, 모두
    깨웠으면 가장 늦게 깨운 날짜의 지난 예약이다. 깨움 기록은 날짜가 오늘 이하인 판만 묻는다(앞날은 깨웠을 수 없다)."""
    if row["state"] == "done":
        return None
    waits = _waits(row["body"])
    if not waits:
        return None
    if row["state"] == "hold" and not pan_ledger.wait_hold_is_ours(conn, row["id"]):
        return None
    today = today or tracker.today_str()
    last = None
    for p in waits:
        note = pan_ledger.wake_note(conn, row["id"], p.k, p.date) if p.date <= today else None
        if note is None:
            late = p.date < today
            return _resv(p, len(waits), late, WHY_MISSED if late else "")
        if last is None or p.date > last[0].date:
            last = (p, note)
    return _resv(last[0], len(waits), True, _woken_why(last[1]))


def _woken_why(note):
    """깨운 줄의 꼬리(`batch.wake_waiting_pans` 의 outcome) → 지난 까닭 한 마디. 막힌 것은 그 줄의 첫 문장이다."""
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


# ── 낱말 — 화면과 CLI 가 예약을 부르는 말은 여기 하나다 ─────────────────────

def word(resv, today):
    """「예약 12-13」·「예약 오늘 08:00」·「예약 내일 08:00」·「지난 예약 11-27」."""
    if resv.past:
        return f"지난 예약 {resv.at[5:]}"
    if resv.at == today:
        return f"예약 오늘 {WAKE_AT}"
    if resv.at == (_dt.date.fromisoformat(today) + _dt.timedelta(days=1)).isoformat():
        return f"예약 내일 {WAKE_AT}"
    return f"예약 {resv.at[5:]}"


def row_date(row):
    """열림·진행 행의 장부 예약 날짜 — 예약이 아니거나 본문이 없는 행이면 "". 본문과 상태만 읽는다(순수)."""
    if row["state"] not in ("open", "doing"):
        return ""
    waits = _waits(tracker._row_get(row, "body"))
    return waits[0].date if waits else ""


def state_word(row):
    """상태만 말하는 자리(찾기·프로젝트·요건·일정·보고)의 낱말 — 장부 예약이면 「예약 12-13」, 그 밖은 저장된 상태 이름.

    오늘을 안 보므로 「내일」·「지난 예약」이라고 말하지 않는다 — 이름 색인처럼 한 번 지어 여러 날 쓰는 자리도 이 낱말을 싣는다.
    깨움 기록과 산 세션까지 본 글은 `chain_state.kind_of` 다."""
    at = row_date(row)
    return f"예약 {at[5:]}" if at else tracker.STATE_LABEL.get(row["state"], row["state"] or "")


def tail(resv):
    """낱말 뒤에 잇는 글 — 예약은 「뜨면 먼저: <조건>」, 지난 예약은 까닭."""
    return resv.why if resv.past else COND_HEAD + resv.cond


def text(resv, today):
    """목록 행 글 — `word` 와 `tail` 을 「 · 」로 잇는다."""
    return f"{word(resv, today)} · {tail(resv)}"
