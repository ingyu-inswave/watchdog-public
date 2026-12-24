#!/usr/bin/env python3
"""묵은 이슈 주 1회 정리 카드(이슈 #20259 설계 5) — 안 띄운 채 오래 멈춘 열린 이슈를 한 장의 결정으로 묻는다.

이슈 수의 부담은 사람이 보는 목록이다. 한 번도 띄우지 않은 채 7일(`STALE_DAYS`) 넘게 `updated` 와 로그가 함께 멈춘
열린 이슈를 모아, 주 1회(배치 잡 `stale-sweep`, 월요일 10:40) 결정 「묵은 이슈 정리」 한 장에 싣는다.

- **대상**(`candidates`) — 열림·요건 아님·세션 행 없음·둘 다 오래됨. 고정, 보관·다시 챙길 날(`recheck.held`), 예약
  (`reserve.of`), 답 안 한 결정, 안 끝난 선행, 카드 이슈 자신과 감사 이슈(태그 `묵은정리`·`위임감사`)는 뺀다. 아이디어는
  `issue_task` 뷰가 이미 가린다. 팀 이슈는 내 담당만(`tracker.mine_clause`).
- **카드**(`run`) — 태그 `묵은정리` 의 열린 이슈(담당 `me`)에 단다. 대상이 0건이면 카드도 카드 이슈도 만들지 않는다. 답 없이 열린
  지난 카드는 거두고 새 목록으로 갈음한다 — 목록은 늘 지금 것이다. **기본값은 없다** — 사람이 승인한 것만 닫는다.
- **두 묶음과 셈 줄**(설계 덧붙임 `specs/2026-12-11-issue-origin-split-design.md` 5절) — 본문 머리에 지난 7일 세션이 연
  이슈 셈 한 줄(`week_line`, 하위 갈래는 그릴 때 `why_auto` 로 나눈다 — 저장하지 않는다)을 두고, 목록은 「세션이 연 이슈」
  (`tracker.is_auto`) 묶음이 먼저, 「내 목록」 묶음이 다음이다. 세션이 연 쪽 줄 끝에는 출처 대신 갈래의 까닭(「등록만 · #N 에서」
  등)을 쓴다. 두 묶음이 다 있을 때만 보기 「세션이 연 이슈만 닫는다」가 맨 앞에 선다(`options_for`).
- **답 옮기기**(`apply_answers`, 배치 tick 편승) — 고른 보기는 번호가 아니라 글로 읽는다(옛 카드의 두 보기도 그대로 옮긴다).
  「목록 전부」는 목록 전부, 「세션이 연 이슈만」은 본문의 세션이 연 묶음 번호만(닫기 직전에 아직 세션이 연 쪽인지 한 번 더 보고
  그새 사람이 옮긴 이슈는 건너뛴다), 선택지 밖 답은 거기 `#<번호>` 꼴로 적힌 목록 안 번호만 절단으로 닫는다(`#` 없는 숫자는
  날짜·수량일 수 있어 안 읽는다). 지금 대상이 아니거나 카드를 단 뒤에 손댄 이슈는 건너뛴다.
  카드 한 장의 닫기와 카드 이슈의 적용 줄(`APPLIED_HEAD` — 한 번만 옮기는 표지)은 한 번에 커밋한다.
- 세션을 띄우지 않는다. 묻는 데 AI 가 필요 없다.
"""
import datetime as _dt
import re

import config
import disposition
import notify
import recheck
import reserve
import tracker

TAG = "묵은정리"
TITLE = "묵은 이슈 정리"
STALE_DAYS = 7
# 보기는 글로 읽는다(`_to_close`) — 두 묶음이 다 있을 때만 「세션이 연 이슈만」이 앞에 서서 번호가 카드마다 다르다.
# 「현 상태 유지」의 머리가 `tracker.STATUS_QUO_PREFIX` 라 `add_decision` 이 그 보기를 하나 더 붙이지 않는다.
OPT_AUTO = "세션이 연 이슈만 닫는다 — 「세션이 연 이슈」 묶음만 절단으로 닫힌다"
OPT_ALL = "목록 전부 닫는다 — 이 목록의 이슈가 절단으로 닫힌다"
OPT_KEEP = "현 상태 유지 — 이번 주는 닫지 않는다"
AUTO_HEAD = "세션이 연 이슈"      # 본문 묶음 머리 「세션이 연 이슈 n건」 — 답 옮기기가 이 머리로 묶음을 다시 가른다
ME_HEAD = "내 목록"
# 세션이 연 이슈의 하위 갈래(`why_auto`) — 셈 줄은 이 차례로 0 아닌 것만 싣는다
WHY_ORDER = ("등록만", "일하던 이슈에서", "이슈 조정자", "배치", "이슈 정리자", "부모 따라", "손으로 옮김", "그 밖")
LOG_HEAD = "[묵은 정리]"
APPLIED_HEAD = "[묵은 정리 적용]"
CARD_BODY = ("주 1회 묵은 이슈 정리(`stale-sweep`)가 한 번도 안 띄운 채 7일 넘게 멈춘 열린 이슈 목록을 결정 하나로 여기 단다. "
             "답한 것만 절단으로 닫는다. 이 이슈는 띄우지 않는다 — 닫으면 다음 정리가 새로 만든다.")
TAIL = "일부만 닫으려면 선택지 밖 답에 닫을 번호를 # 을 붙여 적는다(예: #12 #34). # 없는 숫자와 목록 밖 번호는 무시한다."
_ISSUE_NO = re.compile(r"#(\d+)")      # 선택지 밖 답에서 읽는 번호 — 「12월 7일」이 #12·#7 을 닫지 않게 `#` 붙은 것만
_HAS_TAG = "instr(',' || issue_task.tags || ',', ',' || ? || ',') > 0"


def _tags(row):
    return set((tracker._row_get(row, "tags") or "").split(","))


def is_card(row):
    """정리 카드를 다는 이슈인가(태그 `TAG`)."""
    return TAG in _tags(row)


def _moved(row):
    """마지막 움직임 — `updated` 와 마지막 로그 시각 중 늦은 쪽(글자 비교, 같은 꼴 `YYYY-MM-DDTHH:MM:SS`)."""
    return max(row["updated"] or "", row["last_log"] or "")


def candidates(conn, now=None):
    """정리 카드에 실을 이슈 행 — 마지막 움직임이 오래된 순(설계 5.1). 행마다 `last_log`(마지막 로그 시각) 칸이 붙는다."""
    now = now or tracker._now()
    cut = (_dt.datetime.fromisoformat(now) - _dt.timedelta(days=STALE_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    today = now[:10]
    rows = conn.execute(
        "SELECT issue_task.*, (SELECT MAX(at) FROM issue_log l WHERE l.issue_id=issue_task.id) AS last_log"
        " FROM issue_task WHERE state='open' AND is_req=0 AND pinned=0 AND updated<?"
        " AND NOT EXISTS (SELECT 1 FROM issue_session s WHERE s.issue_id=issue_task.id)"
        " AND NOT " + tracker.ask_clause(conn, "issue_task") +             # 팀원 요청은 서버가 쓰기를 막는다 — 정리 대상이 아니다(이슈 #20494)
        " AND COALESCE((SELECT MAX(at) FROM issue_log l WHERE l.issue_id=issue_task.id), '')<?"
        " AND " + tracker.auto_clause(conn, "issue_task.id"),     # 팀 이슈는 내 담당만, 자동으로 맡는 PC 에서만(이슈 #2294 판 C 3.9 · #20690)
        (cut, cut)).fetchall()
    rows = [r for r in rows
            if not ({TAG, disposition.AUDIT_TAG} & _tags(r))
            and not recheck.held(r, today)
            and reserve.of(conn, r, today) is None
            and not tracker.unanswered_decisions(conn, r["id"])]
    blocked = tracker.open_blockers_map(conn, [r["id"] for r in rows])
    rows = [r for r in rows if not blocked.get(r["id"])]
    return sorted(rows, key=lambda r: (_moved(r), r["id"]))


def card_issue(conn):
    """카드 이슈 번호 — 태그 `TAG` 가 달린 열린(`open`) 이슈 가운데 가장 작은 번호. 없으면 만든다(`disposition.audit_issue` 꼴 —
    담당 `me` 라 이슈 정리자 후보도 발사 큐도 아니다). 진행·보류로 옮긴 카드 이슈는 다시 쓰지 않는다 — 사람이 손댄 이슈에
    새 카드를 얹지 않는다. `tracker.create` 에 `source` 칸은 주지 않는다 — 같은 `source` 가 있으면 None 이라 닫은 뒤 새로 못
    만든다. 만든 경로는 `src`(batch·「묵은 이슈 정리」)로 남는다."""
    row = conn.execute("SELECT id FROM issue_task WHERE state='open' AND " + _HAS_TAG + " ORDER BY id LIMIT 1",
                       (TAG,)).fetchone()
    if row:
        return row["id"]
    new = tracker.create(conn, TITLE, body=CARD_BODY, tags=TAG, owner="me", size="S", src=("batch", TITLE))
    if not new:
        raise RuntimeError("묵은 이슈 정리 카드 이슈를 만들지 못했다")
    return new


def _made_by_coord(conn, row):
    """만든 세션이 조정 이슈에 붙어 있었나 — `tracker.asker_of` 규칙 5 의 둘째 줄과 같은 물음."""
    sess = (tracker._row_get(row, "src_session") or "")[:8]
    if not sess:
        return False
    return any(tracker.has_coord_tag(r["tags"]) for r in conn.execute(
        "SELECT i.tags FROM issue_session s JOIN issue_task i ON i.id=s.issue_id"
        " WHERE substr(s.bg_id,1,8)=? AND s.issue_id<>?", (sess, row["id"])))


def why_auto(conn, row):
    """세션이 연 이슈의 하위 갈래 — `(갈래, 줄 끝 글)`. 갈래는 `WHY_ORDER` 하나다. `tracker.asker_of` 의 줄 차례(부모 →
    위임 처분·이슈 정리자·배치 → 세션이 연 것의 이슈 조정자·일하던 이슈)를 따르고, 사람이 「세션이 연 이슈로」 옮긴 것
    (`tracker.ASKER_LINE`)이 먼저다. 저장하지 않고 그릴 때마다 `src_kind`·`from_id`·`parent_id` 로 나눈다."""
    if conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND text=? LIMIT 1",
                    (row["id"], tracker.ASKER_LINE["auto"])).fetchone():
        return "손으로 옮김", "손으로 옮김"
    src = row["src_kind"] or ""
    frm, parent = tracker._row_get(row, "from_id", None), tracker._row_get(row, "parent_id", None)
    at = f"#{frm} 에서" if frm else ""
    if parent is not None:
        return "부모 따라", f"#{parent} 후속"
    if src == "dispose":
        return "등록만", "등록만" + (f" · {at}" if at else "")
    if src == "steward":
        return "이슈 정리자", "이슈 정리자"
    if src == "batch":
        return "배치", "배치"
    if src in ("cli", "session"):
        if _made_by_coord(conn, row):
            return "이슈 조정자", "이슈 조정자"
        if frm:
            return "일하던 이슈에서", at
    return "그 밖", tracker.SRC_LABEL.get(src, src) or "그 밖"


def week_line(conn, now):
    """셈 한 줄 — 지난 7일에 만든 세션이 연 이슈 수와 하위 갈래, 그 가운데 닫힌 수. 아이디어 빼고, 팀 이슈는 내 담당만.
    카드 이슈와 감사 이슈(태그 `묵은정리`·`위임감사`)는 대상 규칙처럼 뺀다 — 정리 장치가 연 이슈를 「남발」로 세지 않는다."""
    cut = (_dt.datetime.fromisoformat(now) - _dt.timedelta(days=STALE_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    rows = [r for r in conn.execute("SELECT * FROM issue_task WHERE asker='auto' AND created>=? AND "
                                    + tracker.mine_clause(conn, "issue_task.id"), (cut,)).fetchall()
            if not ({TAG, disposition.AUDIT_TAG} & _tags(r))]
    by = {}
    for r in rows:
        k = why_auto(conn, r)[0]
        by[k] = by.get(k, 0) + 1
    parts = " · ".join(f"{k} {by[k]}" for k in WHY_ORDER if by.get(k))
    done = sum(1 for r in rows if r["state"] == "done")
    return f"지난 7일 세션이 연 이슈 {len(rows)}건" + (f"({parts})" if parts else "") + f" · 그 가운데 닫힘 {done}"


def options_for(n_auto, n_me):
    """카드 보기 — 두 묶음이 다 있을 때만 「세션이 연 이슈만 닫는다」를 맨 앞에 둔다(한 묶음뿐이면 「목록 전부」와 같다)."""
    return [OPT_AUTO, OPT_ALL, OPT_KEEP] if n_auto and n_me else [OPT_ALL, OPT_KEEP]


def _line(row, tail=None):
    src = row["src_kind"] or ""
    # 결정 본문은 「 — 」와 문장 끝(「다. 」 등, `decisions.bg_lines`)에서 줄을 가른다 — 제목의 줄표는 반각 줄표로,
    # 마침표 뒤 빈칸은 줄 바꿈 없는 빈칸으로 바꿔 한 이슈가 한 줄에 서게 한다(사본 실측 #1802·#2034 등).
    title = (row["title"] or "").replace(" — ", " – ")
    line = (f'#{row["id"]} {title} · {row["size"] or "-"} · {_moved(row)[5:10]} · '
            f'{tail if tail is not None else tracker.SRC_LABEL.get(src, src)}')
    return line.replace(". ", ".\u00a0")


def run(conn, now=None, *, emit=None):
    """정리 카드 한 번 — `(ok, 한 줄)`. `emit` 이 None 이면 `notify.emit_detail`. 카드와 로그는 출처 batch(「묵은 이슈 정리」)로 쓴다."""
    tracker.set_src("batch", TITLE)
    try:
        return _run(conn, now or tracker._now(), emit or notify.emit_detail)
    finally:
        tracker.clear_src()


def _run(conn, now, emit):
    rows = candidates(conn, now)
    if not rows:
        return True, "묵은 이슈 0건 — 카드 없음"
    card = card_issue(conn)
    for d in tracker.unanswered_decisions(conn, card):
        if d["title"] == TITLE and tracker.set_decision_state(conn, d["id"], "dropped", expect_state="open"):
            tracker.add_log(conn, card, f"{LOG_HEAD} {card}.{d['seq']} 은 새 목록으로 갈음했다")
    auto = [r for r in rows if tracker.is_auto(r)]
    mine = [r for r in rows if not tracker.is_auto(r)]
    blocks = [week_line(conn, now)]
    if auto:
        blocks.append("\n".join([f"{AUTO_HEAD} {len(auto)}건"] + [_line(r, why_auto(conn, r)[1]) for r in auto]))
    if mine:
        blocks.append("\n".join([f"{ME_HEAD} {len(mine)}건"] + [_line(r) for r in mine]))
    body = "\n\n".join(blocks + [TAIL])
    did = tracker.add_decision(conn, card, title=TITLE, body=body, options=options_for(len(auto), len(mine)),
                               default_opt=None)
    seq = tracker.get_decision(conn, did)["seq"]
    tracker.add_log(conn, card, f"{LOG_HEAD} 카드 {card}.{seq} — {len(rows)}건(세션이 연 이슈 {len(auto)} · 내 목록 {len(mine)})")
    pushed, gate = emit("decision", f"🧹 묵은 이슈 {len(rows)}건(세션이 연 이슈 {len(auto)}) — 닫을지 묻는다",
                        body="\n\n".join(blocks)[:300], url=f"{config.OPS_SVC_BASE}/decisions", prio=3,
                        tags=["broom"], dedup=f"stale_sweep:{did}",     # 카드(결정)마다 한 통 — 같은 날 갈음한 새 카드도 간다
                        refs={"decisions": [did]},   # 덮은 결정 — 거두기 판정 근거(이슈 #2355)
                        about="묵은 이슈", gist=f"{len(rows)}건(세션이 연 이슈 {len(auto)}) — 닫을지 묻는다")
    if pushed:
        tracker.mark_decision_notified(conn, did)
    tail = "알림 보냄" if pushed else f"알림 못 보냄({gate or '실패'})"
    return True, f"묵은 이슈 {len(rows)}건 — 카드 {card}.{seq} · {tail}"


def run_batch():
    """카탈로그 진입점(`batch.RUNNERS["stale_sweep"]`). `(ok, 한 줄)`."""
    conn = tracker.connect()
    try:
        return run(conn)
    finally:
        conn.close()


def _listed(body):
    """결정 본문의 목록 번호 — 줄머리 `#<번호> `."""
    return [int(n) for n in re.findall(r"^#(\d+) ", body or "", re.M)]


def _auto_listed(body):
    """본문의 세션이 연 묶음 번호 — 머리 「세션이 연 이슈 n건」 아래, 다음 머리 전까지의 줄머리 `#<번호> `."""
    out, cur = [], False
    for ln in (body or "").splitlines():
        if ln.startswith(AUTO_HEAD + " ") or ln.startswith(ME_HEAD + " "):
            cur = ln.startswith(AUTO_HEAD + " ")
            continue
        m = re.match(r"#(\d+) ", ln)
        if m and cur:
            out.append(int(m.group(1)))
    return out


def _to_close(d):
    """`(닫을 번호, 목록 밖 번호, 세션이 연 쪽만인가)` — 고른 보기를 글로 읽는다(카드마다 번호가 다르고 옛 카드는 두 보기다).
    「목록 전부」는 목록 전부, 「세션이 연 이슈만」은 세션이 연 묶음, 선택지 밖 답은 `#<번호>` 가운데 목록 안 것, 그 밖은 없음."""
    listed = _listed(d["body"])
    opts, k = tracker.decision_options(d), d["answer_opt"]
    picked = opts[k - 1] if isinstance(k, int) and 0 < k <= len(opts) else ""
    if picked == OPT_ALL:
        return list(listed), [], False
    if picked == OPT_AUTO:
        return _auto_listed(d["body"]), [], True
    if k is None:
        import decisions  # 지연 import — decisions 가 화면 모듈을 싣는다
        # 붙인 파일의 이름과 첨부 번호(`…(#31) → 경로`)는 사람이 적은 번호가 아니다(이슈 #20600)
        text = decisions.split_answer_tail(d["answer"])[0]
        nums = list(dict.fromkeys(int(n) for n in _ISSUE_NO.findall(text)))
        return [n for n in nums if n in listed], [n for n in nums if n not in listed], False
    return [], [], False


def _applied(conn, card, seq):
    mark = f"{APPLIED_HEAD} {card}.{seq} "
    return conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND substr(text, 1, length(?))=? LIMIT 1",
                        (card, mark, mark)).fetchone() is not None


def apply_answers(now=None):
    """답한 정리 카드를 이슈에 옮긴다 — `(닫은 수, 건너뛴 수)`. 배치 tick 편승(`hold_review.apply_answers` 꼴).
    사람이 승인한 번호만 닫는다. 닫기 직전에 대상 규칙을 다시 재고(`candidates`), 카드를 단 뒤에 손댄 이슈는 그 손이 이긴다.
    카드 한 장의 닫기 전부와 적용 줄은 한 트랜잭션이다 — 사이에서 죽으면 적용 줄 없이 닫힌 것만 남아 다음 tick 이 같은 카드를
    다시 옮긴다. 도중 예외면 그 카드의 쓰기를 전부 되돌리고 올린다."""
    closed = skipped = 0
    tracker.set_src("batch", TITLE)
    conn = tracker.connect()
    try:
        # 팀 이슈는 담당이 나인 것만 옮긴다(이슈 #2294 판 C 3.9) — 카드 이슈는 담당 `me` 라 늘 내 것이다
        rows = conn.execute(
            "SELECT d.* FROM issue_decision d WHERE d.title=? AND d.state='answered' AND "
            + tracker.mine_clause(conn, "d.issue_id") + " ORDER BY d.id", (TITLE,)).fetchall()
        rows = [d for d in rows if not _applied(conn, d["issue_id"], d["seq"])]
        if not rows:
            return 0, 0
        cands = {r["id"] for r in candidates(conn, now)}
        for d in rows:
            conn.execute("BEGIN IMMEDIATE")        # 카드 한 장 동안 쓰기 잠금 — 닫기 직전에 다시 읽은 상태가 커밋까지 그대로다
            try:
                n, m = _apply_card(conn, d, cands)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            closed += n
            skipped += m
    finally:
        conn.close()
        tracker.clear_src()
    return closed, skipped


def _apply_card(conn, d, cands):
    """카드 한 장의 답을 커밋 없이 옮긴다 — `(닫은 수, 건너뛴 수)`. 커밋·되돌림은 부르는 쪽(`apply_answers`)이 쓰기 잠금 안에서 한다.

    한 트랜잭션에 여러 이슈를 닫으므로 `tracker.update(expect=…)` 는 못 쓴다(열린 트랜잭션에서 거절한다) — 대신 잠금 안에서
    이슈를 다시 읽어 열림인지, 카드 뒤에 손댔는지 본다."""
    card, seq = d["issue_id"], d["seq"]
    nums, outside, auto_only = _to_close(d)
    n = 0
    why = {"대상 아님": [], "카드 뒤 손댐": [], "내 목록으로 옮김": []}
    for iid in nums:
        if iid not in cands:
            why["대상 아님"].append(iid)
            continue
        issue = tracker.get(conn, iid)
        if issue is None or issue["state"] != "open":
            why["대상 아님"].append(iid)
            continue
        if (issue["updated"] or "") > (d["created"] or ""):
            why["카드 뒤 손댐"].append(iid)
            continue
        if auto_only and not tracker.is_auto(issue):        # 그새 사람이 옮겼다 — 사람 손이 이긴다(설계 덧붙임 5절)
            why["내 목록으로 옮김"].append(iid)
            continue
        if not tracker.update(conn, iid, state="done", end_kind="절단", commit=False):
            why["대상 아님"].append(iid)
            continue
        # 닫는 이슈에 열린 채 남는 결정은 치운다(`hold_review.apply_answers` 와 같은 꼴)
        for e in tracker.unanswered_decisions(conn, iid):
            tracker.set_decision_state(conn, e["id"], "dropped", expect_state="open", commit=False)
        tracker.add_log(conn, iid, f"{LOG_HEAD} 주간 정리 카드({card}.{seq}) 승인으로 닫았다", commit=False)
        n += 1
    m = sum(len(v) for v in why.values())
    parts = [f"{k} " + "·".join(f"#{i}" for i in v) for k, v in why.items() if v]
    if outside:
        parts.append("목록 밖 " + "·".join(f"#{i}" for i in outside))
    tracker.add_log(conn, card, f"{APPLIED_HEAD} {card}.{seq} — 닫음 {n} · 건너뜀 {m}"
                    + (f"({', '.join(parts)})" if parts else ""), commit=False)
    return n, m
