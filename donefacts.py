"""끝난 행 사실(이슈 #2417) — 흐름 행 모델(`flow`)이 읽는 DB 사실을 일괄로 모은다. HTML 은 만들지 않는다.

후속은 parent_id 자식 ∪ 그 이슈 `[인계]` 로그가 넘긴 번호다(판단 15). `PAT` 는 UX 시안 재현 스크립트 `scan/facts.py`
원문이다 — 꼴을 넓히면 판단 15 오탐 사례(거꾸로 넘김 「#2397 을 이 이슈 판 2 로 옮겨」, 맨 번호 「#2344 큐 2127」)를
시험으로 다시 잰다. 이슈 읽기는 `issue_task` 뷰라 조각(idea)이 빠진다. 쿼리는 모두 IN 목록 하나씩이다 — 행마다 묻지 않는다.
"""
import json
import re

import screensend
import teamrange

PAT = (re.compile(r"후속\s*#(\d+)"),
       re.compile(r"#(\d+)(?:\([^)]*\))?\s*(?:로|으로)\s*(?:넘김|옮김|인계|넘긴다|옮긴다|넘겼다|넘겨)"),
       re.compile(r"#(\d+)\s*판\s*\d+\s*(?:로|으로)\s*옮김"),
       re.compile(r"#(\d+)\s*(?:이|가)\s*덮었다"))       # scan/facts.py 원문 그대로 — 고치지 마라
HANDOFF_HEAD = "[인계]"
VIA_PARENT, VIA_LOG = "부모 연결", "[인계] 로그"
VIA_PROMOTE = "팀으로 올림"                       # 팀으로 올려 봉한 개인 이슈 → 새 팀 번호(이슈 #20404)
_LIVE = ("open", "doing")


def _marks(ids):
    return ",".join("?" * len(ids))


def log_targets(text):
    """로그 글 → `PAT` 넷이 잡은 번호(처음 나온 차례, 겹침 없음). 순수."""
    hits = sorted((m.start(), int(m.group(1))) for p in PAT for m in p.finditer(text or ""))
    out = []
    for _pos, n in hits:
        if n not in out:
            out.append(n)
    return out


def _handoff_logs(conn, ids):
    """이슈 id → `[인계]` 로그가 넘긴 번호 집합(자기 자신은 뺀다). 쿼리 하나."""
    out = {}
    if not ids:
        return out
    for iid, text in conn.execute(
            f"SELECT issue_id, text FROM issue_log WHERE issue_id IN ({_marks(ids)}) AND text LIKE ?",
            (*ids, HANDOFF_HEAD + "%")):
        out.setdefault(iid, set()).update(n for n in log_targets(text) if n != iid)
    return out


def promoted(conn):
    """팀으로 올려 봉한 개인 이슈 → 새 팀 번호 `{옛 번호: 새 번호}`(이슈 #20404). 대응표 `migrate_map(kind='seal')` 가운데 옛 번호와
    새 번호가 다르고 이 콘솔 경로 `/issues/<새 번호>` 로 간 행(`teampromote.promote` → `migrate.seal_one`)이고, 새 번호가 `issue_task`
    에 있는 것만 — 팀 콘솔로 옮긴 안내 행(#1165, 같은 번호·팀 콘솔 주소)은 빠진다. 대응표가 없는 DB 면 빈 dict. 쿼리 하나."""
    try:
        got = conn.execute("SELECT m.old_id, m.new_id, m.data FROM migrate_map m JOIN issue_task t ON t.id = m.new_id"
                           " WHERE m.kind='seal' AND m.old_id <> m.new_id").fetchall()
    except Exception:                                   # noqa: BLE001 — 대응표가 아직 없다(올리기를 한 번도 안 했다)
        return {}
    out = {}
    for old, new, data in got:
        try:
            url = (json.loads(data or "{}") or {}).get("url")
        except (ValueError, AttributeError):
            continue
        if url == f"/issues/{int(new)}":
            out[int(old)] = int(new)
    return out


def followups(conn, ids):
    """iid → [(후속 id, via)] id 오름차순. 자식(parent_id) ∪ 그 이슈 `[인계]` 로그 번호 ∪ 팀으로 올린 새 번호(`promoted`, via
    `VIA_PROMOTE`). 자기 자신·`issue_task` 에 없는 번호(지워짐·조각)는 뺀다. 자식이면 via 는 `VIA_PARENT`(로그와 겹쳐도). 걷지
    않는다 — 한 단만."""
    ids = sorted(set(ids))
    if not ids:
        return {}
    kids = {}
    for cid, pid in conn.execute(f"SELECT id, parent_id FROM issue_task WHERE parent_id IN ({_marks(ids)})", ids):
        if cid != pid:
            kids.setdefault(pid, set()).add(cid)
    logs = _handoff_logs(conn, ids)
    named = sorted({n for s in logs.values() for n in s})
    alive = {r[0] for r in conn.execute(f"SELECT id FROM issue_task WHERE id IN ({_marks(named)})", named)} \
        if named else set()
    up = promoted(conn)
    out = {}
    for iid in ids:
        mine = {c: VIA_PARENT for c in kids.get(iid, ())}
        for n in logs.get(iid, ()):
            if n in alive:
                mine.setdefault(n, VIA_LOG)
        if iid in up:
            mine.setdefault(up[iid], VIA_PROMOTE)
        if mine:
            out[iid] = sorted(mine.items())
    return out


def open_parents(conn, today):
    """닫혔고(state='done') 보관 중이 아닌(`archived_until > today` 가 아닌) 이슈 가운데 후속(자식 ∪ `[인계]` 로그) 하나라도
    state 가 open·doing 인 것. 날짜 칼은 없다(판단 10절 「접이 후보」). 쿼리 셋."""
    live = "(" + ",".join(f"'{s}'" for s in _LIVE) + ")"
    out = {r[0] for r in conn.execute(
        "SELECT DISTINCT p.id FROM issue_task p JOIN issue_task c ON c.parent_id = p.id"
        " WHERE p.state='done' AND (p.archived_until IS NULL OR p.archived_until<=?)"
        f" AND c.state IN {live} AND c.id <> p.id", (today,))}
    logs = {}
    for iid, text in conn.execute(
            "SELECT l.issue_id, l.text FROM issue_log l JOIN issue_task p ON p.id = l.issue_id"
            " WHERE p.state='done' AND (p.archived_until IS NULL OR p.archived_until<=?) AND l.text LIKE ?",
            (today, HANDOFF_HEAD + "%")):
        logs.setdefault(iid, set()).update(n for n in log_targets(text) if n != iid)
    named = sorted({n for s in logs.values() for n in s})
    if named:
        hot = {r[0] for r in conn.execute(
            f"SELECT id FROM issue_task WHERE id IN ({_marks(named)}) AND state IN {live}", named)}
        out |= {iid for iid, s in logs.items() if s & hot}
    return out


def tree(conn):
    """id → (parent_id, archived_until 또는 "") — 사슬 접기 예외(판단 13)의 부모 걷기 재료. 쿼리 하나."""
    return {i: (p, a or "") for i, p, a in conn.execute("SELECT id, parent_id, archived_until FROM issue_task")}


def sessions(conn, ids):
    """{iid: (띄운 세션 수, 가장 나중 세션 앞 8자)} — 이 관제소의 `issue_session` 만 센다. 세션이 없던 이슈는 빠진다. sid8 은
    `claude_sid` 가 빈 값이 아닌 가장 나중 세션(created, id 차례 — `talklist._sessions` 와 같은 규칙)이고 없으면 "". 쿼리 하나."""
    ids = sorted(set(ids))
    out = {}
    if not ids:
        return out
    for iid, sid in conn.execute(f"SELECT issue_id, claude_sid FROM issue_session WHERE issue_id IN ({_marks(ids)})"
                                 " ORDER BY created, id", ids):
        n, last = out.get(iid, (0, ""))
        out[iid] = (n + 1, sid[:8] if sid else last)
    return out


def facts(conn, ids):
    """{iid: {title, state, tags, end_kind, done_at, archived_until, sess_n, sid8, mine, rep_n, rep_last, rep_title,
    files_n}} — `issue_task` 에 있는 id 만. sess_n(판단 9)과 sid8 은 `sessions`, mine 은 마지막 보낸 글,
    rep_* 는 그 이슈 자신의 `issue_report`(판단 18), files_n 은 첨부 수. 쿼리 다섯."""
    ids = sorted(set(ids))
    if not ids:
        return {}
    q = _marks(ids)
    out = {}
    for r in conn.execute("SELECT id, title, state, tags, end_kind, done_at, archived_until"
                          f" FROM issue_task WHERE id IN ({q})", ids):
        out[r[0]] = {"title": r[1] or "", "state": r[2] or "", "tags": r[3] or "", "end_kind": r[4] or "",
                     "done_at": r[5] or "", "archived_until": r[6] or "", "sess_n": 0, "sid8": "", "mine": "",
                     "rep_n": 0, "rep_last": None, "rep_title": "", "files_n": 0}
    for iid, (n, sid8) in sessions(conn, ids).items():
        if iid in out:
            out[iid]["sess_n"], out[iid]["sid8"] = n, sid8
    for iid, rid, title in conn.execute(f"SELECT issue_id, id, title FROM issue_report WHERE issue_id IN ({q})"
                                        " ORDER BY id", ids):
        if iid in out:
            o = out[iid]
            o["rep_n"] += 1
            o["rep_last"], o["rep_title"] = rid, title or ""
    for iid, n in conn.execute(f"SELECT issue_id, COUNT(*) FROM issue_file WHERE issue_id IN ({q})"
                               " GROUP BY issue_id", ids):
        if iid in out:
            out[iid]["files_n"] = n
    # 보내기 전 글(이슈 #20289)은 내 글이 아니다 — `tracker.CHAT_NOT_PRE` 와 같은 글자(donefacts 는 머리에서 tracker 를 안 싣는다)
    for iid, text in conn.execute(
            "SELECT issue_id, text FROM issue_session_chat WHERE id IN"
            f" (SELECT MAX(id) FROM issue_session_chat WHERE issue_id IN ({q}) AND state NOT IN ('kept','sched')"
            " GROUP BY issue_id)", ids):
        if iid in out:
            out[iid]["mine"] = screensend.bare(text)
    return out


def team_ids(conn, ids):
    """팀 번호대(`teamrange` — 합류한 콘솔의 `team.ranges`) 안의 id 집합. 합류 안 했으면 빈 집합. 번호 상수를 쓰지 않는다 —
    합류 뒤 개인 이슈는 상한 위(20001~)에 선다."""
    ranges = teamrange.ranges_of(conn)
    if ranges is None:
        return set()
    return {i for i in ids if teamrange.in_range(ranges, "issue", i)}
