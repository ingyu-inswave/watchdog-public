"""stagelog — 이슈 단계 바뀜 기록(`issue_stage_log`, 이슈 #20328 덩어리 ①, 설계서 `specs/2026-12-12-flow-dash-design.md` 2절).

`issuestage.judge` 는 지금 재료만 보는 순수 함수라 단계에 들어온 시각이 어디에도 안 남는다. 이 모듈이 그 시각을 적는다.

- **쓰는 자리는 콘솔 스레드 `stage-log` 하나다**(설계서 2.4) — `SWEEP_S` 마다 `Worker.once` 가 깨어, 바뀐 낌새(DB 변경 번호·산 세션 표지)가
  있거나 `FORCE_S` 가 지났거나 확인을 기다리는 바뀜이 있을 때만 `sweep` 을 돈다. `sweep` 은 이슈 목록과 같은 재료로 단계를 세고(`_staged`),
  **같은 새 단계가 잇달아 두 회차** 보인 이슈만 마지막 줄과 다르다고 보아 한 줄 쓴다(`observe` — 한 회차 깜박임은 머문 시간을 깨지 않게
  거른다). 까닭은 원천 기록(`stagereplay.events`)에서 고르고 못 찾으면 `snap`(at = 처음 본 회차)이다.
  단계가 그대로인 빨강·다음 판 착지·다시 엶은 `scan_loops` 가 `LAG_S` 늦춰 from = to 되돌이 줄로 쓴다. 빨강은 시각 창
  (`LOOKBACK_S`)으로 훑고 이미 쓴 ref 는 거른다 — 팀 번호로 바꿔 달린 로그(`teampush.renumber_log`)가 번호 커서를 빠져나가서다.
- 첫 회차에 표가 비어 있으면 지난 `BACKFILL_DAYS` 일을 근사 복원한다(`backfill`, 설계서 2.5) — 한 번만(`stagelog.backfilled`).
- 읽는 함수 `current`·`window`·`loop_counts` 는 덩어리 ②·③ 이 쓴다(설계서 2.6).

명령줄: `python3 stagelog.py backfill --dry-run --db 사본경로 [--now ISO]` — 표에 쓰지 않고 복원 결과의 수만 찍는다(`--db` 필수 — 세션 목록 재료가
그 DB 를 열어 캐시 파일을 쓸 수 있어 사본으로만 돌린다). 쓰기는 콘솔 일꾼만 한다."""
import argparse
import datetime as dt
import os
import sqlite3
import sys
import threading
import time
from collections import Counter

import issuestage
import pan_ledger
import stagereplay
import tracker

SWEEP_S = 60            # 일꾼 간격(tick 몫 — 코드 상수)
LAG_S = 120             # 되돌이 줄 늦춤 — 판정이 사건을 따라잡기 전에 되돌이로 써 버리지 않게(설계서 2.4 3)
BACKFILL_DAYS = 30      # 근사 복원 창(한 번 하는 일)
DONE_KEY = "stagelog.backfilled"
FORCE_S = 600           # 낌새가 없어도 이만큼마다 한 번은 센다 — 작업 폴더만 바뀐 것·변경 번호가 안 오르는 쓰기(머지 요청 등)를 잡는다
LOOKBACK_S = 6 * 3600   # 빨강 훑기 창 — `LAG_S` 앞에서 이만큼 거슬러 본다(일꾼이 이보다 오래 서 있었으면 그 빨강은 놓친다)
CURSOR = "stagelog.cursor."     # + session_event · merged_at (issue_log 는 번호가 두 범위라 커서를 안 쓴다)
last_ok = None          # 마지막으로 탈 없이 끝난 회차의 시각(time.time) — 일꾼이 살아 있나 보는 손잡이(쉰 회차도 센다)
last_counted = None     # 마지막으로 단계를 센 회차의 시각

# 까닭 사건 → 그 사건이 까닭이 될 수 있는 뒤 단계(설계서 2.3 「단계를 바꿀 때」 칸)
CAUSES = {
    "create": (issuestage.NOT_YET,),
    "launch": ("설계",),
    "design": ("설계",),
    "pan_start": ("구현",),
    "mr": ("머지", "구현"),
    "red": ("머지", "구현"),
    "canceled": ("구현", "내보내기", issuestage.ENDED),
    "merged": ("내보내기", "머지", "구현"),
    "ship": (issuestage.USABLE,),
    "close": ("머지", "내보내기", issuestage.USABLE, issuestage.ENDED),
    "reopen": ("구현",),
}
_COLS = "issue_id, at, from_stage, to_stage, kind, ref, acc, pans_left, by, noted"


def _iso(x):
    """datetime·문자열 → `YYYY-MM-DDTHH:MM:SS`."""
    if isinstance(x, dt.datetime):
        return x.strftime("%Y-%m-%dT%H:%M:%S")
    return stagereplay.ts(x)


def _minus(at, seconds):
    return _iso(dt.datetime.fromisoformat(_iso(at)) - dt.timedelta(seconds=seconds))


def _insert(conn, row):
    """한 줄 — 유일 색인(이슈·종류·ref)에 걸리면 안 쓴다. 쓴 줄 수(0·1)."""
    cur = conn.execute(f"INSERT OR IGNORE INTO issue_stage_log({_COLS}) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (row["issue_id"], row["at"], row["from_stage"], row["to_stage"], row["kind"], row["ref"],
                        row["acc"], row["pans_left"], row["by"], tracker._now()))
    return cur.rowcount


def _set(conn, key, value):
    """`tracker.setting_set` 과 같되 커밋하지 않는다 — `sweep` 한 회차가 한 트랜잭션이다."""
    now = tracker._now()
    conn.execute("INSERT INTO setting(key,value,updated) VALUES(?,?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated", (key, str(value), now))


def _last_rows(conn):
    """이슈마다 마지막 줄(시각, 같으면 id 차례)."""
    q = ("SELECT * FROM (SELECT l.*, ROW_NUMBER() OVER (PARTITION BY issue_id ORDER BY at DESC, id DESC) AS rn "
         "FROM issue_stage_log l) WHERE rn = 1")
    return {r["issue_id"]: dict(r) for r in conn.execute(q)}


# ── 원천 읽기 ────────────────────────────────────────────────────────────────

def _pans_n(body):
    pans = pan_ledger.parse_ledger(body) if pan_ledger.BEGIN in (body or "") else None
    return len([p for p in pans if p.state != "안 함"]) if pans else 0


_REQ_Q = ("SELECT m.id, m.issue_id, m.created, m.updated, m.state, m.repo, m.pan, p.finished_at "
          "FROM merge_request m LEFT JOIN merge_progress p ON p.mr_id = m.id")
_SEV_Q = "SELECT id, issue_id, at, kind, detail FROM session_event"
_LOG_Q = "SELECT id, issue_id, at, substr(text, 1, 200) AS text FROM issue_log"
_DEC_Q = "SELECT id, issue_id, seq, created, answered_at, deferred_at FROM issue_decision"
_LOG_LIKE = " OR ".join("text LIKE ?" for _ in stagereplay.LOG_TAGS)
_LOG_ARGS = tuple(t + "%" for t in stagereplay.LOG_TAGS)


def _sources(conn, iids):
    """이슈 id 목록 → {iid: (issue, sev, logs, reqs, decs)} — 원천 표 넷을 한 번씩 읽는다(이슈 id 색인이 없는 표가 있어 통째로 거른다)."""
    want = set(iids)
    out = {}
    for r in conn.execute("SELECT id, created, done_at, body FROM issue_task"):
        if r["id"] in want:
            out[r["id"]] = (dict(r), [], [], [], [])
    for slot, sql, args in ((1, _SEV_Q + " WHERE issue_id IS NOT NULL ORDER BY id", ()),
                            (2, _LOG_Q + f" WHERE ({_LOG_LIKE}) ORDER BY id", _LOG_ARGS),
                            (3, _REQ_Q + " ORDER BY m.id", ()),
                            (4, _DEC_Q + " ORDER BY id", ())):
        for r in conn.execute(sql, args):
            got = out.get(r["issue_id"])
            if got is not None:
                got[slot].append(dict(r))
    return out


def _events(src, now):
    """원천 묶음 하나 → (사건 목록(now 까지), 판 수)."""
    issue, sev, logs, reqs, decs = src
    n = _pans_n(issue.get("body"))
    evs = stagereplay.events(issue, sev, logs, reqs, decs, n)
    return [e for e in evs if e["at"] <= now], n


# ── 쓰기 ─────────────────────────────────────────────────────────────────────

def _cause(conn, iid, to_stage, since_at, now, src=None):
    """`since_at`(마지막 줄 시각, 없으면 처음부터) 뒤 `now` 까지의 원천 사건 중 `to_stage` 의 까닭이 될 수 있는 가장 늦은 것 —
    (at, kind, ref, acc) 또는 None. (이슈·종류·ref)가 이미 표에 있는 사건은 고르지 않는다(한 사건은 한 줄의 까닭)."""
    if src is None:
        src = _sources(conn, [iid]).get(iid)
    if src is None:
        return None
    used = {(r["kind"], r["ref"]) for r in conn.execute(
        "SELECT kind, ref FROM issue_stage_log WHERE issue_id=? AND ref IS NOT NULL", (iid,))}
    evs, _n = _events(src, now)
    best = None
    for e in evs:
        if since_at and e["at"] < since_at:
            continue
        if to_stage in CAUSES.get(e["kind"], ()) and (e["kind"], e["ref"]) not in used:
            best = e
    return (best["at"], best["kind"], best["ref"], best["acc"]) if best else None


def _debounce(last, staged, now, pending):
    """깜박임 거르기(설계서 2.4) — 마지막 줄과 다른 새 단계가 **잇달아 두 회차 같게** 보인 이슈만 확정한다.
    (확정 {iid: 처음 본 시각}, 다음 회차로 들고 갈 {iid: (새 단계, 처음 본 시각)}). 돌아간 단계(마지막 줄과 같아진 것)는 어느 쪽에도 안 든다."""
    confirmed, nxt = {}, {}
    for iid, (word, _left) in staged.items():
        if not word or (last.get(iid) or {}).get("to_stage") == word:
            continue
        seen = pending.get(iid)
        if seen and seen[0] == word:
            confirmed[iid] = seen[1]
        else:
            nxt[iid] = (word, now)
    return confirmed, nxt


def observe(conn, staged, now, by="sweep", seen=None, last=None):
    """센 단계(`staged = {iid: (낱말, pans_left|None)}`)가 이슈의 마지막 줄 `to_stage` 와 다르면 한 줄 쓴다. 첫 줄은 from NULL.
    까닭을 못 찾으면 `snap`·`approx`·`at = seen[iid]`(처음 본 시각, 없으면 now). 커밋하지 않는다. 쓴 줄 수."""
    now = _iso(now)
    last = _last_rows(conn) if last is None else last
    seen = seen or {}
    moved = [iid for iid, (word, _l) in staged.items() if word and (last.get(iid) or {}).get("to_stage") != word]
    srcs = _sources(conn, moved) if moved else {}
    n = 0
    for iid in moved:
        word, left = staged[iid]
        prev = last.get(iid)
        got = _cause(conn, iid, word, prev["at"] if prev else None, now, srcs.get(iid))
        at, kind, ref, acc = got or (seen.get(iid, now), "snap", None, "approx")
        n += _insert(conn, {"issue_id": iid, "at": at, "from_stage": prev["to_stage"] if prev else None,
                            "to_stage": word, "kind": kind, "ref": ref, "acc": acc, "pans_left": left, "by": by})
    return n


def _loop_row(conn, iid, at, kind, ref):
    """되돌이 줄 하나 — 그 ref 가 이미 있거나(단계 바뀜의 까닭으로 썼다) 그 시각 앞에 줄이 없으면 안 쓴다."""
    if conn.execute("SELECT 1 FROM issue_stage_log WHERE issue_id=? AND kind=? AND ref=?", (iid, kind, ref)).fetchone():
        return 0
    prev = conn.execute("SELECT to_stage, pans_left FROM issue_stage_log WHERE issue_id=? AND at<=? "
                        "ORDER BY at DESC, id DESC LIMIT 1", (iid, at)).fetchone()
    if prev is None:
        return 0
    return _insert(conn, {"issue_id": iid, "at": at, "from_stage": prev["to_stage"], "to_stage": prev["to_stage"],
                          "kind": kind, "ref": ref, "acc": "approx" if kind in stagereplay.APPROX_KINDS else "rec",
                          "pans_left": prev["pans_left"], "by": "sweep"})


def scan_loops(conn, now, hold=()):
    """`red`(`[머지 실패]` 로그)·`merged`(착지 시각)·`reopen`(세션 사건) 중 `now - LAG_S` 보다 오래된 것을 차례로 보고 되돌이 줄을 쓴다.
    빨강은 시각 창 `[now - LAG_S - LOOKBACK_S, now - LAG_S]` 로 훑는다 — `issue_log` 번호는 두 범위(팀 1..10,000,000, 개인 그 위)라
    팀 이슈 로그가 개인 번호로 났다가 서버 번호로 바뀌어 달리면 번호 커서 아래로 숨는다. 이미 쓴 ref 는 `_loop_row` 가 거른다.
    다시 엶은 `session_event` 번호 커서·착지는 시각 커서로 본다(둘 다 바꿔 달리지 않는다). `hold` 의 이슈(바뀜이 확인을 기다린다)는
    건너뛴다 — 그 사건이 곧 쓸 단계 바뀜의 까닭일 수 있다. 커서는 건너뛴 줄 앞에서 멈춘다. 커밋하지 않는다. 쓴 줄 수."""
    cut = _minus(now, LAG_S)
    lo = _minus(now, LAG_S + LOOKBACK_S)
    n = 0
    # 날짜까지만 SQL 에 싣는다 — 시각 칸은 사이 칸·오프셋 꼴이 섞일 수 있어 정확한 창은 정규화한 뒤 거른다
    for r in conn.execute("SELECT id, issue_id, at FROM issue_log WHERE at>=? AND text LIKE '[머지 실패]%' ORDER BY at, id",
                          (lo[:10],)).fetchall():
        at = stagereplay.ts(r["at"])
        if lo <= at <= cut and r["issue_id"] not in hold:
            n += _loop_row(conn, r["issue_id"], at, "red", f"issue_log:{r['id']}")
    cur = int(tracker.setting_get(conn, CURSOR + "session_event", "0") or 0)
    seen = cur
    for r in conn.execute("SELECT id, issue_id, at FROM session_event WHERE id>? AND kind='reopen' "
                          "AND issue_id IS NOT NULL ORDER BY id", (cur,)).fetchall():
        at = stagereplay.ts(r["at"])
        if at > cut or r["issue_id"] in hold:
            break
        n += _loop_row(conn, r["issue_id"], at, "reopen", f"session_event:{r['id']}")
        seen = r["id"]
    if seen != cur:
        _set(conn, CURSOR + "session_event", seen)
    cur = tracker.setting_get(conn, CURSOR + "merged_at", "")
    seen = cur
    for r in conn.execute("SELECT * FROM (SELECT m.id, m.issue_id, COALESCE(p.finished_at, m.updated) AS at "
                          "FROM merge_request m LEFT JOIN merge_progress p ON p.mr_id = m.id WHERE m.state='merged') "
                          "WHERE at>=? AND at<=? ORDER BY at, id", (cur, cut)).fetchall():
        if r["issue_id"] in hold:
            break
        at = stagereplay.ts(r["at"])
        n += _loop_row(conn, r["issue_id"], at, "merged", f"merge_request:{r['id']}")
        seen = max(seen, at)
    if seen != cur:
        _set(conn, CURSOR + "merged_at", seen)
    return n


def _set_cursors(conn, now):
    """복원이 now 까지 굴렸다 — 되돌이 커서를 지금 끝으로 둔다(빨강은 시각 창이라 커서가 없다 — 복원이 쓴 빨강은 ref 로 거른다)."""
    top = conn.execute("SELECT COALESCE(MAX(id), 0) FROM session_event WHERE at<=?", (now,)).fetchone()[0]
    _set(conn, CURSOR + "session_event", top)
    _set(conn, CURSOR + "merged_at", now)


def backfill_rows(conn, now, staged):
    """복원할 줄 목록(쓰지 않는다)과 굴린 이슈 수 — 창 시작(now − `BACKFILL_DAYS` 일) 앞에 닫히지 않은, 단계 열이 있는 이슈를
    만든 때부터 굴린다. 굴린 끝 단계가 `staged` 와 다르면 맞춤 줄(`snap`, at = 그 이슈 마지막 원천 사건 시각)을 붙인다."""
    now = _iso(now)
    w0 = _minus(now, BACKFILL_DAYS * 86400)
    iids = [r["id"] for r in conn.execute(
        "SELECT id, tags FROM issue_task WHERE created<=? AND (done_at IS NULL OR done_at>=?) ORDER BY id", (now, w0))
        if not issuestage.no_stage(r["tags"])]
    srcs = _sources(conn, iids)
    rows = []
    for iid in iids:
        evs, n = _events(srcs[iid], now)
        moves = stagereplay.roll(evs, n)
        for at, frm, to, kind, ref, left in moves:
            rows.append({"issue_id": iid, "at": at, "from_stage": frm, "to_stage": to, "kind": kind, "ref": ref,
                         "acc": "approx", "pans_left": left, "by": "backfill"})
        want = (staged or {}).get(iid)
        end = moves[-1][2] if moves else None
        if want and want[0] and want[0] != end and evs:
            rows.append({"issue_id": iid, "at": max(e["at"] for e in evs), "from_stage": end, "to_stage": want[0],
                         "kind": "snap", "ref": None, "acc": "approx", "pans_left": want[1], "by": "backfill"})
    return rows, len(iids)


def backfill(conn, now, staged):
    """지난 30일 근사 복원(설계서 2.5) — 한 번만. 이미 했으면(`stagelog.backfilled`) 0. 끝나면 그 열쇠에 「<시각> <줄 수>」를 적고
    되돌이 커서를 now 로 둔다. 커밋하지 않는다. 쓴 줄 수."""
    if tracker.setting_get(conn, DONE_KEY, ""):
        return 0
    now = _iso(now)
    rows, _n = backfill_rows(conn, now, staged)
    n = sum(_insert(conn, r) for r in rows)
    _set_cursors(conn, now)
    _set(conn, DONE_KEY, f"{now} {n}")
    return n


def _pans_left(f):
    """단계 재료(`flow._stage_facts` 의 f) → 남은 판 수, 장부가 없으면 None. `issuestage.judge` 의 n·N 과 같은 셈."""
    pans = (f or {}).get("pans")
    if not pans:
        return None
    plan = [p for p in pans if p.state != "안 함"]
    hit = {issuestage._pan_no(r) for r in (f.get("reqs") or ())
           if r.get("state") == "merged" and issuestage._pan_no(r)}
    return len(plan) - sum(1 for p in plan if p.state == "끝남" or p.k in hit)


def _staged(conn, now=None):
    """이슈 목록과 같은 재료로 센 단계 — {iid: (낱말, pans_left|None)}. 단계 열이 없는 이슈는 빠진다. 같은 이슈가 두 행에 서면 첫 행.
    now 를 주면(명령줄) 세션 목록 캐시를 건너뛰고 바로 모은다. 세션 목록을 아직 모으는 중(콘솔 첫 기동)이면 None — 산 세션이
    비어 「설계」가 잠깐 「단계 모름」으로 읽히니 그 회차는 세지 않는다. 세션 목록이 `ok` 가 아니면(모으는 중 `pending`·잇달아 실패 `failed`)
    마찬가지다 — `menucount.issue_count` 가 같은 까닭으로 던진다."""
    import flow
    import links
    import sessionlist as sl
    got = flow.collect(conn, now=now, probe=links.Probe(), done_facts=True, stages=True)
    got.pop("notes")
    if sl.list_state(got.pop("stale")) != "ok" or got.get("sess_pending"):
        return None
    facts = got.get("stages") or {}
    out = {}
    for r in flow.rows(**got):
        iid, st = r.get("iid"), r.get("stage")
        if iid is None or iid in out or not st or not st.get("name"):
            continue
        out[iid] = (st["name"], _pans_left(facts.get(iid)))
    return out


def sweep(conn, now=None, staged=None, pending=None):
    """일꾼 한 회차 — 단계를 세고(`staged` 를 주면 그것), 표가 비었고 복원 전이면 복원, 바뀐 것 쓰기, 되돌이 훑기. 쓰기는 한 트랜잭션이다.
    {"backfill", "observe", "loops"} 쓴 줄 수. 단계를 못 셌으면(세션 목록이 `ok` 가 아님) 아무것도 안 쓰고 {"skipped": 까닭}.

    `pending` 은 일꾼이 회차 사이에 쥐는 {iid: (새 단계, 처음 본 시각)} 다(`_debounce`) — 주면 같은 새 단계가 두 회차 이어 보인 이슈만 쓰고
    (snap 의 at = 처음 본 시각) 커밋한 뒤에 그 값을 갈아 끼운다. 주지 않으면(명령줄·시험) 본 즉시 쓴다. 복원 길은 그대로다.
    `now` 는 단계를 센 **뒤에** 잡는다 — 세는 동안 들어온 사건이 센 단계에 안 든 채 `now` 앞에 놓여 가짜 snap·되돌이 줄이 서지 않게."""
    if staged is None:
        staged = _staged(conn)
    if staged is None:
        return {"skipped": "sess_not_ok"}
    now = _iso(now or dt.datetime.now())
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        got = {"backfill": 0}
        empty = conn.execute("SELECT 1 FROM issue_stage_log LIMIT 1").fetchone() is None
        if empty and not tracker.setting_get(conn, DONE_KEY, ""):
            got["backfill"] = backfill(conn, now, staged)
        last = _last_rows(conn)
        if pending is None:
            todo, seen, nxt = staged, None, None
        else:
            seen, nxt = _debounce(last, staged, now, pending)
            todo = {iid: staged[iid] for iid in seen}
        got["observe"] = observe(conn, todo, now, seen=seen, last=last)
        got["loops"] = scan_loops(conn, now, hold=set(nxt or ()))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    if pending is not None:
        pending.clear()
        pending.update(nxt)
    return got


def _mark(conn):
    """셈을 다시 할 낌새 — 이슈 셈의 계기(`menucount.issue_mark`: DB 변경 번호·산 세션 표지·답 기다리는 카드). 같으면 다시 안 센다.
    세션 표지를 못 읽었거나 계기 셈이 터지면 None — 모르니 센다."""
    import menucount
    try:
        mark = menucount.issue_mark(conn)
    except Exception:  # noqa: BLE001 — 낌새를 못 읽으면 세는 쪽으로
        return None
    return None if mark[1] is None else mark


class Worker:
    """일꾼의 회차 사이 기억 — 마지막으로 센 낌새·때, 확인을 기다리는 바뀜(`pending`). `once` 가 한 회차다.

    센다: 한 번도 안 셌거나 · 확인을 기다리는 바뀜이 있거나(다음 회차가 확인한다) · 앞 회차가 못 셌거나 터졌거나 · 낌새가 달라졌거나(모르면 센다)
    · 마지막으로 센 지 `FORCE_S` 가 지났다. 아니면 쉰다(세션 목록 조립이 비싸서 지켜보는 이 없는 때 분마다 만들지 않는다). 쉬는 회차는
    되돌이 훑기도 안 한다 — 단계를 안 세고 빨강만 되돌이 줄로 쓰면 그 빨강이 단계 바뀜의 까닭으로 못 쓰인다(`LAG_S` 의 까닭)."""

    def __init__(self, *, mark=_mark, clock=time.time):
        self._mark_fn, self._clock = mark, clock
        self.pending = {}
        self.mark = None
        self.counted_at = None
        self.retry = False

    def due(self, mark, now):
        return (self.counted_at is None or self.retry or bool(self.pending) or mark is None or mark != self.mark
                or not 0 <= now - self.counted_at < FORCE_S)

    def once(self, conn, now=None):
        """한 회차 — `sweep` 의 결과, 쉬었으면 {"idle": True}. `now` 는 `sweep` 의 기준 시각(시험용)."""
        global last_ok, last_counted
        clock = self._clock()
        mark = self._mark_fn(conn)
        if not self.due(mark, clock):
            last_ok = clock
            return {"idle": True}
        self.retry = True               # 끝까지 가기 전엔 다음 회차가 다시 센다
        got = sweep(conn, now, pending=self.pending)
        if "skipped" not in got:
            self.retry = False
            self.mark, self.counted_at = mark, clock
            last_counted = clock
        last_ok = clock
        return got


def _loop(*, wait=time.sleep, worker=None):
    worker = worker or Worker()
    while True:
        try:
            conn = tracker.connect()
            try:
                worker.once(conn)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 고리는 죽지 않는다, 다음 회차로
            print(f"stage-log: 회차 실패 — {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        wait(SWEEP_S)


def start_thread():
    """콘솔이 뜰 때 부른다 — 데몬 스레드 `stage-log`, `SWEEP_S` 마다 `Worker.once`. 연결은 회차마다 열고 닫는다."""
    th = threading.Thread(target=_loop, name="stage-log", daemon=True)
    th.start()
    return th


# ── 읽기(덩어리 ②·③) ─────────────────────────────────────────────────────────

def current(conn, iids=None, before=None):
    """{iid: {"stage", "at", "acc", "kind"}} — 이슈마다 지금 단계에 들어온 줄(단계가 바뀐 마지막 줄 — 되돌이 줄은 들어온 때를 안 바꾼다).
    머문 시간 = 지금 − at. `before` 를 주면 그 시각 앞(`at < before`) 줄만 본다 — 재생 창 시작의 들어온 때(덩어리 ③)."""
    cut, args = ("", ()) if before is None else (" AND at < ?", (_iso(before),))
    q = ("SELECT * FROM (SELECT l.*, ROW_NUMBER() OVER (PARTITION BY issue_id ORDER BY at DESC, id DESC) AS rn "
         f"FROM issue_stage_log l WHERE (from_stage IS NULL OR from_stage <> to_stage){cut}) WHERE rn = 1")
    want = None if iids is None else set(iids)
    return {r["issue_id"]: {"stage": r["to_stage"], "at": r["at"], "acc": r["acc"], "kind": r["kind"]}
            for r in conn.execute(q, args) if want is None or r["issue_id"] in want}


def window(conn, t0):
    """(처음 상태 {iid: t0 앞 마지막 줄}, [t0 이후 줄 — (at, id) 차례]) — 재생 원천. 줄은 dict."""
    t0 = _iso(t0)
    q = ("SELECT * FROM (SELECT l.*, ROW_NUMBER() OVER (PARTITION BY issue_id ORDER BY at DESC, id DESC) AS rn "
         "FROM issue_stage_log l WHERE at < ?) WHERE rn = 1")
    first = {}
    for r in conn.execute(q, (t0,)):
        d = dict(r)
        d.pop("rn", None)
        first[r["issue_id"]] = d
    after = [dict(r) for r in conn.execute("SELECT * FROM issue_stage_log WHERE at >= ? ORDER BY at, id", (t0,))]
    return first, after


def loop_counts(conn, t0):
    """{단계: {"red": n, "merged": n, "reopen": n}} — t0 이후 되돌이 줄(from = to) 수. 칸마다 「다음 판 n · 빨강 n」."""
    out = {}
    for r in conn.execute("SELECT to_stage, kind, COUNT(*) AS n FROM issue_stage_log WHERE at >= ? "
                          "AND from_stage = to_stage AND kind IN ('red', 'merged', 'reopen') GROUP BY to_stage, kind",
                          (_iso(t0),)):
        out.setdefault(r["to_stage"], {"red": 0, "merged": 0, "reopen": 0})[r["kind"]] = r["n"]
    return out


# ── 명령줄 ───────────────────────────────────────────────────────────────────

def _dry_run(db, now):
    os.environ["WATCHDOG_TRACKER_DB"] = db     # 목록 재료가 여는 연결(세션 목록 등)도 이 DB 로
    tracker.DB_PATH = db
    now_dt = dt.datetime.fromisoformat(now) if now else dt.datetime.now().replace(microsecond=0)
    # 읽기 전용 — 미리 보기가 표를 만들거나 쓰지 않게(스키마도). 목록 재료 안쪽의 세션 목록은 제 연결을 연다
    conn = sqlite3.connect(f"file:{os.path.abspath(db)}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        staged = _staged(conn, now_dt) or {}
        rows, n = backfill_rows(conn, _iso(now_dt), staged)
    finally:
        conn.close()
    print(f"(주의: 세션 목록 재료가 {db} 를 열어 캐시 파일을 쓰고 표를 만들 수 있다 — 사본으로만 돌려라)")
    print(f"이슈 {n} · 줄 {len(rows)} · 단계 센 이슈 {len(staged)} · 기준 시각 {_iso(now_dt)}")
    print("날별:")
    for d, c in sorted(Counter(r["at"][:10] for r in rows).items()):
        print(f"  {d} {c}")
    print("종류별:")
    for k, c in Counter(r["kind"] for r in rows).most_common():
        print(f"  {k} {c}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="stagelog.py", description="이슈 단계 바뀜 기록 — 복원 미리 보기")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backfill", help="지난 30일 복원 결과의 수(쓰지 않는다 — 쓰기는 콘솔 일꾼만)")
    b.add_argument("--dry-run", action="store_true", required=True)
    b.add_argument("--db", default="", help="트래커 DB 사본 경로(필수 — 세션 목록이 그 DB 를 열어 쓸 수 있어 라이브 DB 를 기본으로 두지 않는다)")
    b.add_argument("--now", default="", help="기준 시각 ISO(기본: 지금)")
    a = ap.parse_args(argv)
    if a.cmd == "backfill":
        if not a.db:
            ap.error("--db 가 필요하다 — 라이브 DB 가 아니라 사본(sqlite3 .backup)을 가리켜라")
        _dry_run(a.db, a.now)
    return 0


if __name__ == "__main__":
    sys.exit(main())
