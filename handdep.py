"""선행 옮기기(이슈 #20539) — 「인계」로 닫힌 이슈를 기다리던 열린 이슈의 확정 선행을 일을 받은 이슈로 옮긴다.

`wait:merge` 대기자는 선행의 머지 착지가 깨운다(`batch.merge_waiters`). 선행이 코드 없이 다른 이슈로 인계되면 코드는 받은 이슈
이름으로 들어와 그 착지가 대기자를 못 찾는다(실측: #2548 이 인계된 #2547 을 기다린 채 #2549 의 머지를 놓쳤다). 여기서는 선행만
옮기고 **아무것도 띄우지 않는다** — 뜨는 것은 받은 이슈의 착지·닫힘이 지금 규칙대로 정한다.

옮기지 않는 것:
- 기다리는 동안 앞 이슈의 코드가 들어왔거나 들어올 참인 대기자(`_code`) — 앞 이슈의 착지가 깨운다. 옮기면 잔여까지 기다려 늦어진다.
- 받은 이슈가 없는 인계(`--to 사람`)와 절단·완료, 종료 유형 없이 닫힌 이슈(완료로 본다).
- 이미 시작한 이슈(진행인데 `wait:merge` 가 없다)와 `merge-request --wait` 가 잠깐 건 선행(`issues.release_wait_deps` 가 지운다).
- 대기자 자신이 일을 받았거나, 옮기면 순환이 되는 것(`tracker.dep_reject_reason`).
- 팀 대기자를 개인 이슈로 — 팀 서버는 개인 번호를 안 받아 다른 PC 에서 선행이 사라진다.

부르는 자리는 셋이다: 세션의 닫기와 뒤늦은 `--to`(`issues.handle_close_api`), 후속 등록 폼의 원 이슈 닫기(`issues.handle_followup`),
배치 tick 의 `sweep`(화면에서 닫은 인계, 팀으로 올린 이슈, 열린 머지 요청이 취소로 끝난 인계처럼 앞의 둘이 못 옮긴 것)."""
import json
import re
import sys

import coord
import donefacts
import teamrange
import tracker

LOG_HEAD = "[선행 옮김]"
_MOVED = re.compile(r"^\[인계\] 잔여를 후속 #(\d+)")          # 쓰는 쪽은 `issues.HANDOFF_MOVED_PREFIX`
_MARK = re.compile(r"\(받은 이슈 #(\d+)\)")                    # 쓰는 쪽은 `donefacts.recv_mark`
WAIT_DEP_EV = "conflict_wait_dep"                              # 쓰는 쪽은 `issues.CONFLICT_DEP_EV`
OPEN, LANDED, ENDED = "open", "landed", "ended"                # 옮긴 선행이 대기자를 깨울 수 있나(`_fate`)


def _tags(row):
    return set((row["tags"] or "").split(","))


def _takes(conn, iid, n, *, outside=False):
    """#n 이 #iid 의 일을 받은 이슈일 수 있나 — 있는 다른 이슈이고 조각·일반 대화가 아니다. 판 밖 후속은 그 일의 잔여가 아니라 뺀다
    (`outside` 면 안 뺀다 — 사람이 `--to` 로 밝힌 것)."""
    row = tracker.get(conn, n) if n != iid else None
    return row is not None and row["kind"] not in tracker.HIDDEN_KINDS and (outside or tracker.OUTSIDE_TAG not in _tags(row))


def handed(row):
    return row is not None and row["state"] == "done" and row["end_kind"] == "인계"


def direct(conn, iid):
    """#iid 의 일을 바로 받은 이슈 번호 하나, 모르면 None. 팀으로 올린 새 번호 → 가장 최근 `--to` 표지 → 후속 등록 줄(안 닫힌 것
    가운데 가장 최근, 없으면 가장 최근) → `[인계]` 글이 가리키는 번호(하나뿐일 때만) 차례다. 사람 몫으로 넘겼으면 없다.

    하나만 고르는 까닭: 둘을 함께 기다리면 먼저 착지한 쪽은 「미완 선행」으로 보류되고 나중 쪽의 닫힘은 머지 요청이 있어 지나쳐
    아무도 깨우지 않을 수 있다. 옛 후속이 열린 채 남아 막는 일도 없다.

    조각이 제 조정 이슈로 넘긴 인계도 없다(이슈 #20842, 재해석의 닫기). 조정 이슈는 조각이 다 닫혀야 닫혀, 형제 조각의 선행을 그리로
    옮기면 서로 기다린다. 이슈 조정자가 새 조각을 만들어 `--to <새 조각>` 을 적으면 그때 옮긴다."""
    up = donefacts.promoted(conn).get(iid)
    if up:
        return up
    lines = [t or "" for (t,) in conn.execute("SELECT text FROM issue_log WHERE issue_id=? AND text LIKE ? ORDER BY id",
                                              (iid, donefacts.HANDOFF_HEAD + "%"))]
    if lines and donefacts.HUMAN_MARK in lines[-1]:
        return None
    marked = [int(n) for t in lines for n in _MARK.findall(t)]
    if marked and marked[-1] == coord.parent_coord(conn, iid):
        return None
    if marked:
        return marked[-1] if _takes(conn, iid, marked[-1], outside=True) else None
    moved = [n for t in lines if (m := _MOVED.match(t)) and _takes(conn, iid, n := int(m.group(1)))]
    if moved:
        return ([n for n in moved if tracker.get(conn, n)["state"] != "done"] or moved)[-1]
    if any(donefacts.HUMAN_PAT.search(t) for t in lines):
        return None
    named = {n for t in lines for n in donefacts.log_targets(t) if _takes(conn, iid, n)}
    return named.pop() if len(named) == 1 else None


def _open_req(conn, iid):
    return any(r["state"] in tracker.MERGE_OPEN_STATES for r in tracker.merge_reqs_for(conn, iid))


def _code(conn, iid, since):
    """`since` 부터 기다린 이슈에게 #iid 의 코드가 들어왔거나 들어올 참인가.

    - 열린 머지 요청, 그 뒤의 착지(남의 PC 에서 머지됐으면 이 DB 에는 `[머지 완료]` 줄만 있다 — `batch._remote_merge` 와 같은 줄).
    - **닫은 뒤** 실패한 요청 — 같은 이름으로 다시 올린다(`merge_queue.handle_retry`). 다른 이슈가 같은 브랜치를 이어 올렸거나
      닫기 전에 이미 실패해 있었으면 그 코드는 받은 이슈 이름으로 들어온다."""
    done_at = (tracker.get(conn, iid) or {}).get("done_at") or ""
    for r in tracker.merge_reqs_for(conn, iid):
        if r["state"] in tracker.MERGE_OPEN_STATES or (r["state"] == "merged" and r["updated"] >= since):
            return True
        if (r["state"] == "failed" and done_at and r["updated"] >= done_at and conn.execute(
                "SELECT 1 FROM merge_request WHERE repo=? AND branch=? AND id>? AND issue_id<>? LIMIT 1",
                (r["repo"], r["branch"], r["id"], iid)).fetchone() is None):
            return True
    import teamapply     # 함수 안 — 받기 모듈은 무겁다
    return conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND src_kind=? AND text LIKE '[머지 완료%' AND at>=? LIMIT 1",
                        (iid, teamapply.MERGE_WORKER_SRC, since)).fetchone() is not None


def receiver(conn, iid, since):
    """#iid 의 일을 마지막으로 받은 이슈 — 받은 이슈도 코드 없이 인계됐으면 그다음으로 걷는다. 모르면 None."""
    seen, at = {iid}, direct(conn, iid)
    while at is not None and handed(tracker.get(conn, at)) and not _code(conn, at, since):
        seen.add(at)
        on = direct(conn, at)
        if on is None or on in seen:
            break
        at = on
    return at


def _fate(conn, n, since):
    """받은 이슈 #n 이 대기자를 깨울 수 있나 — `OPEN` 아직 머지할 수 있다 · `LANDED` 기다리는 동안 이미 착지했고 더 올린 것이 없다
    · `ENDED` 머지 없이 이미 닫혔다."""
    if _open_req(conn, n):
        return OPEN
    if _code(conn, n, since):
        return LANDED
    return ENDED if tracker.get(conn, n)["state"] == "done" else OPEN


_TAIL = {OPEN: ("받은 이슈가 머지되면 띄운다(태그 유지)", "받은 이슈가 끝나면 풀린다"),
         LANDED: ("받은 이슈의 머지는 이미 들어왔다 — 저절로 뜨지 않으니 안 떠 있으면 사람이 띄운다(태그 유지)",
                  "받은 이슈의 머지는 이미 들어왔다"),
         ENDED: ("받은 이슈는 이미 끝나 있다 — 저절로 뜨지 않으니 안 떠 있으면 사람이 띄운다(태그 유지)",
                 "받은 이슈는 이미 끝나 있다")}


def _wait_dep(conn, w, dep, created):
    """그 선행이 `merge-request --wait` 가 건 것인가(`issues.release_wait_deps` 와 같은 판정)."""
    for (detail,) in conn.execute("SELECT detail FROM session_event WHERE issue_id=? AND kind=?", (w, WAIT_DEP_EV)):
        try:
            m = json.loads(detail)
            if int(m["dep"]) == dep and m.get("created") == created:
                return True
        except (ValueError, KeyError, TypeError):
            continue
    return False


def move(conn, iid):
    """#iid 를 확정 선행으로 기다리는 열린 이슈의 선행을 마지막 받은 이슈로 옮긴다. [(기다리던 번호, 받은 번호, `_fate`)]. 옮긴
    이슈마다 로그 한 줄. 부르는 쪽은 쓰기 트랜잭션 밖이어야 한다 — 이슈 하나를 한 트랜잭션으로 묶고, 선행을 지워 쓰기 잠금을 쥔 뒤에
    받은 이슈의 지금 상태를 읽는다(그새 착지하거나 다른 길이 먼저 옮긴 것을 놓치지 않게)."""
    if not handed(tracker.get(conn, iid)):
        return []
    rows = conn.execute("SELECT t.id, t.tags, d.created FROM issue_dep d JOIN issue_task t ON t.id=d.issue_id"
                        " WHERE d.dep_id=? AND d.proposed=0 AND (t.state IN ('open','hold')"
                        " OR (t.state='doing' AND ','||t.tags||',' LIKE '%,wait:merge,%')) ORDER BY t.id", (iid,)).fetchall()
    out = []
    for r in rows:
        w, since = r["id"], r["created"]
        if _code(conn, iid, since) or _wait_dep(conn, w, iid, since):
            continue
        try:
            took = conn.execute("DELETE FROM issue_dep WHERE issue_id=? AND dep_id=? AND proposed=0", (w, iid)).rowcount
            to = receiver(conn, iid, since) if took else None
            if (to is None or tracker.dep_reject_reason(conn, w, to, allow_done=True) is not None
                    or (teamrange.is_team_id(conn, "issue", w) and not teamrange.is_team_id(conn, "issue", to))):
                conn.rollback()
                continue
            fate = _fate(conn, to, since)
            # 깨울 일이 이미 지나간 이슈로 옮길 때는 건 시각을 잇는다 — 새 시각이면 다음 tick 이 그 착지를 「기다리기 전」으로 읽고
            # 또 옮긴다
            conn.execute("INSERT OR IGNORE INTO issue_dep(issue_id, dep_id, created) VALUES (?,?,?)",
                         (w, to, tracker._now() if fate == OPEN else since))
            conn.execute("UPDATE issue_dep SET proposed=0 WHERE issue_id=? AND dep_id=? AND proposed<>0", (w, to))
            tracker.add_log(conn, w, f"{LOG_HEAD} #{iid} → #{to} — #{iid} 이 「인계」로 닫혀 일이 넘어갔다. "
                                     + _TAIL[fate]["wait:merge" not in _tags(r)], commit=False)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        out.append((w, to, fate))
    return out


def sweep(conn):
    """닫기가 못 옮긴 인계를 줍는다(배치 tick) — [(앞 번호, *`move` 한 건)]. 옮길 것이 없으면 조회 한 번으로 끝난다. 앞 이슈가 남의
    담당 팀 이슈면 건드리지 않는다 — 그 머지 큐는 그 PC 에만 있어 「들어올 참」인지 여기서 모른다. 앞 이슈 하나의 실패는 그
    이슈에서 접는다."""
    out = []
    for (iid,) in conn.execute(
            "SELECT DISTINCT p.id FROM issue_dep d JOIN issue_task t ON t.id=d.issue_id JOIN issue_task p ON p.id=d.dep_id"
            " WHERE d.proposed=0 AND t.state<>'done' AND p.state='done' AND p.end_kind='인계'"
            " AND " + tracker.mine_clause(conn, "p.id") + " ORDER BY p.id").fetchall():
        try:
            out += [(iid, *m) for m in move(conn, iid)]
        except Exception as e:  # noqa: BLE001
            print(f"[handdep] #{iid} 의 선행 옮기기 실패: {e!r}", file=sys.stderr, flush=True)
    return out
