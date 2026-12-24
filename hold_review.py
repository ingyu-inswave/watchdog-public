#!/usr/bin/env python3
"""보류 재고(이슈 #1325) — 오래 손대지 않은 보류 이슈를 결정으로 되묻고, 답을 이슈에 옮긴다.

보류(`hold`)는 사람이 답해야 풀리는 판인데 되묻는 장치가 없었다 — 2026-10-27 실측 보류 12건 중
10건이 5주 넘게 그대로였다. 멈춤 갈래(옛 「지금」의 「N일째 멈춤」)는 진행(`doing`)만 본다.

층은 둘이다.
- **묻기**(`ask`) — 배치 카탈로그 `hold-review`(주 1회)가 부른다. 보류인 채 `REVIEW_DAYS` 일 넘게
  손대지 않은 이슈마다 `[결정 필요] 보류 재고` 한 건을 단다. 보기는 닫기 · 다시 열기 ·
  (`tracker.add_decision` 이 붙이는) 현 상태 유지다. **기본값은 없다** — 기본값이 있으면 기한 뒤
  자동 확정이 「현 상태 유지」로 흘려 보내, 되묻는 뜻이 사라진다.
- **적용**(`apply_answers`) — 배치 tick 에 편승한다(≤10분). 답 즉시(HTTP 응답 안) 옮기지 않는 이유는
  `batch.hold_undecided_issues` 머리말과 같다 — 규칙 주인을 둘로 나누지 않는다.

「손댄 시각」은 이슈 `updated` 와 그 이슈의 마지막 재고 결정(답했으면 답 시각, 아니면 만든 시각) 중
늦은 쪽이다. 현 상태 유지로 답하면 할 일은 없고 그 답 시각부터 다시 센다. `tracker.add_log`·
`add_decision` 은 `updated` 를 안 올리므로 묻는 일 자체가 시계를 밀지 않는다.

**재고 결정은 기본값 없는 결정이라 보류 밖에서는 `batch.hold_undecided_issues` 의 「기한 넘긴 결정 → 발사 차단」에
걸린다.** 그래서 두 자리를 막는다 — ① 열린 결정이 이미 있는 보류는 묻지 않는다(그 물음이 이미 사람을 기다리고,
옛 결정 차단 보류의 풀림은 그 함수 몫이다) ② 답 없이 보류에서 풀린 이슈(사람이 손으로 열었다)의 열린 재고 결정은
`apply_answers` 가 같은 tick 에서 그 함수보다 먼저 거둔다 — 안 거두면 손으로 연 이슈의 발사가 10분 안에 막힌다.

적용은 **마지막 재고 결정 하나만**, 그리고 **답한 뒤 아무도 이슈를 안 건드렸을 때만**
(`updated <= answered_at`) 한다. 사람이 그새 손으로 상태를 바꿨으면 그 손이 이긴다 — 옛 답으로
사람이 고른 상태를 덮지 않는다. 같은 조건이 멱등도 진다: 닫거나 연 뒤에는 보류가 아니다.
"""
import datetime as _dt
import sys

import notify
import pan_ledger  # 기다림 판 가르기(이슈 #1779 D3) — pan_ledger 는 hold_review 를 모른다
import tracker
from config import OPS_SVC_BASE

REVIEW_TITLE = "보류 재고"
REVIEW_DAYS = 28
OPT_CLOSE, OPT_REOPEN = 1, 2
LOG_HEAD = "[보류 재고]"


def _parse(ts):
    return _dt.datetime.fromisoformat(ts) if ts else None


def _now_dt(now=None):
    return _parse(now) if now else _parse(tracker._now())


def _last_review(conn, iid):
    """그 이슈의 마지막 재고 결정 행(없으면 None)."""
    return conn.execute(
        "SELECT * FROM issue_decision WHERE issue_id=? AND title=?"
        " ORDER BY id DESC LIMIT 1", (iid, REVIEW_TITLE)).fetchone()


def _touched(issue, review):
    """손댄 시각 — 이슈 `updated` 와 마지막 재고 결정(답 시각, 없으면 만든 시각) 중 늦은 쪽."""
    times = [_parse(issue["updated"])]
    if review is not None:
        times.append(_parse(review["answered_at"] or review["created"]))
    return max(t for t in times if t is not None)


def candidates(conn, now=None):
    """물을 이슈 — `[(이슈 행, 그대로인 일수, 손댄 시각)]`, 오래된 순. 보관 중인 이슈는 뺀다
    (사람이 일부러 치운 것이다). 열린 결정이 하나라도 있으면 뺀다 — 재고 결정이든 다른 결정이든 이미 사람
    답을 기다리는 물음이 있다(머리말 ①). 판 장부에 기다림 판이 하나라도 있거나 이슈 행에 예약이 있으면 뺀다(이슈 #1779 D3) — 그 보류는 날짜를
    정해 기다리는 중이고 그날 「판 깨우기」(`batch.wake_waiting_pans`)가 같은 이슈를 다시 띄운다."""
    now_dt = _now_dt(now)
    sql = "SELECT * FROM issue_task WHERE state='hold' AND is_req=0"
    clause, day = tracker.archive_visible(now_dt.date().isoformat())
    # 팀 이슈는 내 담당만(이슈 #2294 판 C 3.9), 팀 이슈를 자동으로 맡는 PC 만 묻는다(이슈 #20690) — 답을 옮기는 `apply_answers` 는 가르지 않는다
    mine = " AND " + tracker.auto_clause(conn, "issue_task.id")
    out = []
    for row in conn.execute(sql + clause + mine + " ORDER BY updated", (day,)):
        if tracker.unanswered_decisions(conn, row["id"]):
            continue
        if row["resv_at"] or any(p.state == "기다림" for p in pan_ledger.parse_ledger(row["body"] or "") or []):
            continue
        review = _last_review(conn, row["id"])
        touched = _touched(row, review)
        days = (now_dt - touched).days
        if days >= REVIEW_DAYS:
            out.append((row, days, touched))
    return out


def question(days, touched, owner="", to="open"):
    """결정 한 줄. 제목은 첫 「—」 앞(`REVIEW_TITLE`)이고 보기 둘에 현 상태 유지가 더해진다. `to` 는 다시 열면 갈 상태
    (`tracker.released_state`)다. 열림으로 가고 담당이 클로드면 다시 열자마자 승인 대기열(`batch.fill_launch_queue`)이 세션을
    띄우므로 보기에 적는다."""
    reopen = (f"{tracker.STATE_LABEL[to]}으로 돌린다"
              + ("(담당이 클로드라 곧 세션이 뜬다)" if owner == "claude" and to == "open" else ""))
    return (f"{tracker.DECISION_PREFIX} {REVIEW_TITLE} — {days}일째 그대로(마지막 손댐 "
            f"{touched.date().isoformat()}) · 현 상태 유지로 답하면 {REVIEW_DAYS}일이 지난 뒤 첫 월요일에 "
            f"다시 묻는다 · {OPT_CLOSE}) 닫기 — 절단으로 닫는다 {OPT_REOPEN}) 다시 열기 — {reopen} · "
            "기본값: 없음 — 기다린다")


def ask(now=None, emit_fn=None):
    """오래된 보류마다 재고 결정을 단다. `(물은 수, 결정 id 목록)`. 알림은 한 번에 묶어 한 통이다 —
    결정마다 보내면 첫 회차에 열 통이 한꺼번에 온다. 폰까지 갔을 때만 결정마다 알림 시각을 찍는다
    (안 찍은 결정은 `batch.wake_quiet_decisions` 가 조용시간 뒤 다시 민다)."""
    import issues      # 지연 import — issues 는 무겁고, 결정 행 생성 길을 한 벌로 쓰려고 빌린다
    emit = emit_fn or notify.emit_detail
    conn = tracker.connect()
    try:
        asked = []
        for row, days, touched in candidates(conn, now):
            text = question(days, touched, row["owner"] or "", tracker.released_state(conn, row["id"]))
            lid = tracker.add_log(conn, row["id"], text)
            did = issues.decision_from_log(conn, row["id"], lid, text)
            if did is not None:
                asked.append((row, did))
        if asked:
            lines = [f'#{r["id"]} {r["title"]}' for r, _ in asked]
            pushed, _gate = emit(
                "decision", f"🧭 보류 재고 {len(asked)}건 — 닫을지 다시 열지 묻는다",
                body="\n".join(lines)[:300], url=f"{OPS_SVC_BASE}/decisions", prio=3,
                tags=["compass"],
                dedup=f"hold_review:{_now_dt(now).date().isoformat()}",
                refs={"decisions": [did for _, did in asked]},   # 덮은 결정 — 거두기 판정 근거(이슈 #2355)
                about="보류 재고", gist=f"{len(asked)}건 — 닫을지 다시 열지 묻는다")
            if pushed:
                for _, did in asked:
                    tracker.mark_decision_notified(conn, did)
        return len(asked), [did for _, did in asked]
    finally:
        conn.close()


def run_batch():
    """카탈로그 진입점(`batch.RUNNERS["hold_review"]`). `(ok, 한 줄)`."""
    n, _ids = ask()
    return True, f"보류 재고 {n}건 물음"


def apply_answers(now=None):
    """답한 재고 결정을 이슈에 옮기고, 보류에서 풀린 이슈의 열린 재고 결정을 거둔다.
    `(닫은 수, 다시 연 수, 거둔 수)`. 배치 tick 편승 — `hold_undecided_issues` 보다 앞이어야 한다(머리말 ②)."""
    del now   # 시각은 안 쓴다 — 조건은 답 시각과 이슈 updated 의 앞뒤뿐이다
    closed = reopened = withdrawn = 0
    conn = tracker.connect()
    try:
        # 팀 이슈는 담당이 나인 것만 옮긴다(이슈 #2294 판 C 3.9) — 모든 PC 가 같은 답을 옮기면 로그가 사람 수만큼 생긴다
        mine_d = tracker.mine_clause(conn, "d.issue_id")
        mine_i = tracker.mine_clause(conn, "issue_task.id")
        # 닫힌 이슈는 뺀다 — 그 결정은 `batch.settle_closed_issue_decisions` 가 만료시킨다
        for d in conn.execute(
                "SELECT d.id, d.issue_id FROM issue_decision d JOIN issue_task i ON i.id=d.issue_id"
                " WHERE d.title=? AND d.state='open' AND i.state IN ('open','doing') AND " + mine_d,
                (REVIEW_TITLE,)).fetchall():
            if tracker.set_decision_state(conn, d["id"], "dropped", expect_state="open"):
                tracker.add_log(conn, d["issue_id"],
                                f"{LOG_HEAD} 보류가 풀려 물음을 거뒀다")
                withdrawn += 1
        for issue in conn.execute("SELECT * FROM issue_task WHERE state='hold' AND " + mine_i).fetchall():
            review = _last_review(conn, issue["id"])
            if (review is None or review["state"] != "answered"
                    or review["answer_opt"] not in (OPT_CLOSE, OPT_REOPEN)):
                continue
            if _parse(issue["updated"]) > _parse(review["answered_at"]):
                continue           # 답한 뒤 사람이 손댔다 — 그 손이 이긴다
            iid = issue["id"]
            try:
                if review["answer_opt"] == OPT_CLOSE:
                    if not tracker.update(conn, iid, state="done", end_kind="절단",
                                          expect={"state": "hold"}, commit=False):
                        continue
                    # 닫는 이슈에 열린 채 남는 결정은 치운다(관리인 닫기 `steward._do_close` 와 같은 꼴)
                    for e in tracker.unanswered_decisions(conn, iid):
                        tracker.set_decision_state(conn, e["id"], "dropped",
                                                   expect_state="open", commit=False)
                    tracker.add_log(conn, iid, f"{LOG_HEAD} 답(닫기)대로 절단으로 닫았다")
                    closed += 1
                else:
                    to = tracker.released_state(conn, iid)
                    if not tracker.update(conn, iid, state=to,
                                          expect={"state": "hold"}, commit=False):
                        continue
                    tracker.add_log(conn, iid, f"{LOG_HEAD} 답(다시 열기)대로 {tracker.STATE_LABEL[to]}으로 돌렸다")
                    reopened += 1
            except Exception:
                conn.rollback()
                raise
    finally:
        conn.close()
    return closed, reopened, withdrawn


def _main(argv):
    """`--dry-run` 은 물을 이슈만 찍고 아무것도 안 쓴다(사람이 배치 전에 미리 보는 길)."""
    if argv[1:] != ["--dry-run"]:
        print("쓰는 법: hold_review.py --dry-run", file=sys.stderr)
        return 2
    conn = tracker.connect()
    try:
        rows = candidates(conn)
    finally:
        conn.close()
    for row, days, touched in rows:
        print(f'#{row["id"]}\t{days}일째\t{touched.date().isoformat()}\t{row["title"]}')
    print(f"물을 보류 {len(rows)}건 (기준 {REVIEW_DAYS}일)")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
