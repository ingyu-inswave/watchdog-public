"""요건 줄(이슈 #1556) — 요건에 이슈를 다는 판정.

요건은 `issue.is_req=1` 인 행이고, 거기 달린 이슈는 `req_id` 가 그 번호다. 이 모듈은 **새 이슈를 만들 때 어느 요건에
달지**를 정한다(`handle_create` 가 `tracker.create` 앞에서 부른다). 부모를 받는 길의 승계는 `tracker.create` 몫이라
여기서는 하지 않는다.

세션이 연 이슈는 그 세션이 묶인 이슈(발사 행, 없으면 이어달리기 승계 행)의 요건을 잇는다. 어느 이슈에도 묶이지 않은 세션(사람이 터미널에서 띄운 세션)이
`issue-new` 를 치면 어느 요건에 달지 모르니 거절하고 `--req <N|none>` 을 요구한다.

이미 있는 이슈를 요건으로 올리고(`promote`) 내리고(`demote`) 달고(`attach`) 떼고(`detach`) 요건 정보를 고치는(`set_fields`) 조작도
여기 있다 — 화면 폼(`issues.handle_req`)과 CLI(`bin/issue-req`)가 같은 함수를 부른다.

요건을 읽는 쪽은 `digest`(요건 하나를 평문 한 장으로 묶어 읽기)와 `context`(달린 이슈의 세션이 알아야 할 요건
맥락)다. 둘 다 읽기만 한다.

받는 사람 눈으로 한 점검의 결과 파일(`CHECK_FILE`)과 그 형식 판정(`check_result`)도 여기 있다 — 리포트 업로드 관문이
쓴다."""
import json
import os
import re

import reserve
import tracker
import workspan

# 거절문에 싣는 열린 요건 수 — 한 줄 거절문이 화면 한 장을 먹으면 읽히지 않는다.
OPEN_LIMIT = 15
_NUM_RE = re.compile(r"[0-9]{1,9}")


# 세션을 이슈에 묶는 출처 — 관제소가 띄운 세션(`launch`)과 그 이어달리기 세대(`inherit`, `issues.relay_inherit`).
# 손으로 붙인 세션(`attach`)과 커밋 메시지로 우연히 붙은 세션(`commit`)은 그 이슈의 일을 하는 세션이 아니다.
BIND_ORIGINS = ("launch", "inherit")


def bound_issues(conn, sid):
    """세션 id8 이 묶인 이슈 번호들(최신 행 먼저, 중복 없음). 발사 행이 있으면 그 하나만, 없으면 이어달리기
    승계 행(`origin='inherit'`)의 이슈 전부다 — 이어달리기 세대는 앞 세대가 물던 열린 이슈를 모두 잇는다."""
    sid = (sid or "").strip()
    if not sid:
        return []
    for origin, limit in (("launch", " LIMIT 1"), ("inherit", "")):
        rows = conn.execute(
            "SELECT issue_id FROM issue_session WHERE origin=?"
            " AND (substr(claude_sid,1,8)=? OR bg_id=?) ORDER BY id DESC" + limit,
            (origin, sid, sid)).fetchall()
        if rows:
            return list(dict.fromkeys(r["issue_id"] for r in rows))
    return []


_bound_issues = bound_issues   # 옛 이름 — `disposition`·문서가 부른다(#2005 에서 `repos` 가 부르려 공개 이름을 세웠다)


def session_issue(conn, sid):
    """세션 id8 이 묶인 이슈 번호(없으면 None) — 발사 행의 이슈, 없으면 가장 최근 승계 행의 이슈.
    승계 행이 여럿이면 요건이 갈릴 수 있다 — 요건을 정하는 쪽은 `session_req` 를 쓴다."""
    ids = bound_issues(conn, sid)
    return ids[0] if ids else None


def session_req(conn, sid):
    """세션이 묶인 요건 — `(묶임 여부, 요건 번호, 갈린 요건들)`.

    묶인 이슈들(`_bound_issues`)의 요건이 하나로 모이면(모두 「요건 없음」인 경우 포함) 그 값을, 둘 이상으로 갈리면
    `(True, None, 갈린 요건들)` 을 낸다 — 갈린 요건은 번호, 요건 없는 이슈는 None 이다. 갈리면 부르는 쪽이 거절해
    `--req` 를 묻는다(배치로 보고 요건 없이 통과시키면 승계가 조용히 사라진다)."""
    ids = bound_issues(conn, sid)
    if not ids:
        return False, None, ()
    reqs = list(dict.fromkeys(req_of(tracker.get(conn, i)) for i in ids))
    if len(reqs) == 1:
        return True, reqs[0], ()
    return True, None, tuple(reqs)


def req_of(row):
    """이슈 행이 속한 요건 번호. 요건이면 자기 번호, 달렸으면 `req_id`, 아니면 None."""
    if row is None:
        return None
    return row["id"] if row["is_req"] else row["req_id"]


def req_of_thread(conn, thread):
    """같은 Gmail 스레드(`issue.mail_thread`)의 가장 최근 이슈가 속한 요건 번호(없으면 None).

    메일 접수가 새 이슈를 그 스레드의 요건에 잇는 데 쓴다. 빈 값은 늘 None 이다 — `mail_thread` 의 기본값이 빈
    문자열이라 빈 값끼리 묶이면 스레드 없는 이슈 전부가 한 요건에 달린다."""
    thread = (thread or "").strip()
    if not thread:
        return None
    row = conn.execute("SELECT id, is_req, req_id FROM issue_task WHERE mail_thread=? ORDER BY id DESC LIMIT 1",
                       (thread,)).fetchone()
    return req_of(row)


def open_requirements(conn, limit=OPEN_LIMIT):
    """열린 요건 최신순 — `[{"id", "title"}]`. 조각(kind=idea)은 목록에 안 든다(`issue_task` 뷰)."""
    return [{"id": r["id"], "title": r["title"]} for r in conn.execute(
        "SELECT id, title FROM issue_task WHERE is_req=1 AND state<>'done'"
        " ORDER BY id DESC LIMIT ?", (int(limit),))]


def _refusal(conn, split=()):
    open_ = " ‖ ".join(f"#{r['id']} {r['title']}" for r in open_requirements(conn)) or "(없음)"
    if split:
        names = ", ".join("요건 없음" if r is None else f"#{r}" for r in split)
        lead = f"이 세션이 이어받은 이슈들의 요건이 갈린다({names}) — 어느 요건에 달지 모른다 — "
    else:
        lead = "이 세션은 어느 이슈에도 묶여 있지 않아 어느 요건에 달지 모른다 — "
    return (lead + "--req <요건 번호|none> 을 줘라(none 이면 어느 요건에도 달지 않는다, "
            f"--req new 면 새 이슈가 요건이 된다). 열린 요건: {open_}")


def resolve_new(conn, *, sid, cli, parent_id, req_arg, now):
    """새 이슈를 어느 요건에 달지 — `(달 요건 번호, 부모 승계 허용, 거절문)`.

    거절문이 비면 통과다. `req_arg` 가 `new` 면 이 함수는 달 요건이 없다고만 답한다 — 새 이슈가 요건이 되는 것은
    부르는 쪽이 `req_arg` 로 안다. `cli` 는 스레드에 심긴 출처가 `issue-new` CLI 일 때만 참이다(웹 폼·사람
    터미널·프로세스 환경에서 유도한 출처는 거짓)."""
    req_arg = (req_arg or "").strip()
    if req_arg == "none" or now:
        return None, False, ""
    if req_arg == "new":
        return None, False, ""
    if req_arg:
        num = req_arg[1:] if req_arg.startswith("#") else req_arg
        if not _NUM_RE.fullmatch(num):
            return None, True, f"--req 는 요건 번호·none·new 중 하나다: {req_arg!r}"
        row = tracker.get(conn, int(num))
        if row is None:
            return None, True, f"--req #{num} 이 없다"
        if not row["is_req"]:
            return None, True, f"--req #{num} 은 요건이 아니다 — 요건에만 달 수 있다"
        return int(num), True, ""
    if parent_id is not None:
        return None, True, ""                  # 승계는 tracker.create 에 맡긴다
    sid = (sid or "").strip()
    if not cli or not sid:
        return None, True, ""
    bound, req, split = session_req(conn, sid)
    if split:
        return None, True, _refusal(conn, split)  # 이어달리기 세대가 요건이 다른 이슈들을 잇는다 — 배치가 아니다
    if bound:
        return req, True, ""
    if sid in tracker.owned_bg_ids(conn):
        return None, True, ""                  # 배치 세션 — 사람이 묻는 자리가 없다
    return None, True, _refusal(conn)


# ── 올리기·달기·떼기·고치기 (3단계) ───────────────────────────────────────────────
# 모든 조작은 이슈 로그에 `[요건] …` 한 줄을 남긴다. 로그의 출처 칸이 사람(`web`)과 세션(`cli`)을 갈라 주므로
# 「사람이 손으로 고친 비율」을 나중에 잰다(요건 줄 spec). 아무것도 안 바뀐 조작(이미 그 요건에 달림 등)은 줄을 안 남긴다.

# 로그 한 줄에 싣는 번호 수 — 밑이 큰 이슈를 올리면 한 줄이 화면을 먹는다.
LOG_NUMS = 12


def parse_req_num(raw):
    """`12`·`#12` → 12. 숫자 꼴이 아니면 ValueError."""
    raw = (raw or "").strip()
    num = raw[1:] if raw.startswith("#") else raw
    if not _NUM_RE.fullmatch(num):
        raise ValueError(f"요건 번호가 아니다: {raw!r}")
    return int(num)


def _nums(ids):
    ids = sorted(ids)
    shown = " ".join(f"#{i}" for i in ids[:LOG_NUMS])
    return shown + (f" 외 {len(ids) - LOG_NUMS}건" if len(ids) > LOG_NUMS else "")


def _launch_sids(conn, iid):
    """그 이슈에 묶인 세션(발사·이어달리기 승계 행, `BIND_ORIGINS`)의 id8 집합 — `issue.src_session` 과 견준다
    (`session_issue` 와 같은 판). 이어달리기 세대가 만든 이슈도 그 이슈의 일이다."""
    out = set()
    for r in conn.execute("SELECT claude_sid, bg_id FROM issue_session WHERE issue_id=? AND origin IN (?, ?)",
                          (iid, *BIND_ORIGINS)):
        out.update(s[:8] for s in (r["claude_sid"], r["bg_id"]) if s)
    return out


def candidates(conn, iid):
    """`iid` 를 요건으로 올리면 함께 달릴 후보 번호(오름차순) — 후손과 그 이슈의 세션이 만든 이슈의 닫힘.

    세션이 만든 이슈는 `issue.src_session` 이 그 이슈 발사·승계 행의 앞 8자와 같은 것이다. 태그 `판밖발사`·`요청발사` 가 붙은
    이슈는 넘지 않는다(그 후손까지) — 판 밖 발견은 이 요건의 일이 아니다. 다른 요건 행도 넘지 않는다(요건은 요건에
    달리지 않고, 그 밑은 그 요건의 몫이다). 읽기만 한다."""
    seen, out, todo = {iid}, [], [iid]
    while todo:
        cur = todo.pop()
        sids = _launch_sids(conn, cur)
        rows = list(conn.execute(
            "SELECT id, tags, is_req FROM issue_task WHERE parent_id=?", (cur,)))
        if sids:
            marks = ",".join("?" * len(sids))
            rows += list(conn.execute(
                f"SELECT id, tags, is_req FROM issue_task WHERE src_session IN ({marks})", tuple(sids)))
        for r in rows:
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            if r["is_req"] or set(tracker.SPAWN_TAGS) & set((r["tags"] or "").split(",")):
                continue
            out.append(r["id"])
            todo.append(r["id"])
    return sorted(out)


def _need(conn, iid, what="이슈"):
    row = tracker.get(conn, iid)
    if row is None:
        cop = "이다" if (ord(what[-1]) - 0xAC00) % 28 else "다"  # 받침이 있으면 「요건이다」
        raise ValueError(f"없는 {what}{cop}: #{iid}")
    return row


def parse_only(raw):
    """내리기 되돌리기의 `only` 칸 — `2,4` → [2, 4], `-` → [](뗀 이슈가 없던 내리기). 숫자 꼴이 아니면 ValueError.
    빈 목록을 `-` 로 적는 이유: 폼 파서(`parse_qs`)가 빈 값을 버려 `only=` 는 「안 줌」(후보 훑기)이 된다."""
    raw = (raw or "").strip()
    if raw == "-":
        return []
    parts = [p.strip() for p in raw.split(",")]
    if not raw or not all(_NUM_RE.fullmatch(p) for p in parts):
        raise ValueError(f"only 는 쉼표로 이은 이슈 번호다: {raw!r}")
    return sorted({int(p) for p in parts})


def shown_count(conn, ids):
    """번호들 가운데 카드가 세는 것(`issue_task` — 조각 kind=idea 는 빠진다)의 수. 알림 글의 수가 카드 수와 같게."""
    ids = list(ids)
    if not ids:
        return 0
    marks = ",".join("?" * len(ids))
    return conn.execute(f"SELECT COUNT(*) FROM issue_task WHERE id IN ({marks})", ids).fetchone()[0]


def promote(conn, iid, *, requester=None, recipient=None, only=None):
    """이슈를 요건으로 올리고 후보(`candidates`)를 단다 → `{"attached": [번호], "skipped": [번호], "shown": 수}`.

    다른 요건에 이미 달린 후보는 건드리지 않고 `skipped` 에 둔다. 이미 요건이거나 어느 요건에 달린 이슈는
    올리지 못한다(ValueError) — 요건은 요건에 달리지 않는다. `requester`·`recipient` 는 주면(None 이 아니면) 쓴다.
    `shown` 은 `attached` 가운데 카드가 세는 수(`shown_count`)다.

    `only`(번호 목록)를 주면 후보를 훑지 않고 그 번호만 단다 — 내리기(`demote`)의 되돌리기다. 내린 뒤 다시 훑으면
    사람이 뗀 후보가 되살아나고 손으로 단 이슈는 빠진다(내리기가 뗀 것과 다르다). 그 사이 없어졌거나, 다른 요건에
    달렸거나, 요건이 된 번호는 `skipped` 에 둔다."""
    row = _need(conn, iid)
    if row["is_req"]:
        raise ValueError(f"#{iid} 은 이미 요건이다")
    if row["req_id"] is not None:
        raise ValueError(f"#{iid} 은 요건 #{row['req_id']} 에 달려 있다 — 올리려면 먼저 떼라")
    attached, skipped = [], []
    if only is None:
        for cid in candidates(conn, iid):
            (skipped if tracker.get(conn, cid)["req_id"] is not None else attached).append(cid)
    else:
        for cid in sorted(set(only) - {iid}):
            cur = tracker.get(conn, cid)
            free = cur is not None and not cur["is_req"] and cur["req_id"] is None
            (attached if free else skipped).append(cid)
    now = tracker._now()
    sets, args = ["is_req=1", "req_id=NULL", "updated=?"], [now]
    for col, val in (("requester", requester), ("recipient", recipient)):
        if val is not None:
            sets.append(f"{col}=?")
            args.append(val.strip())
    conn.execute(f"UPDATE issue SET {', '.join(sets)} WHERE id=?", (*args, iid))
    if attached:
        marks = ",".join("?" * len(attached))
        conn.execute(f"UPDATE issue SET req_id=? WHERE id IN ({marks})", (iid, *attached))
    conn.commit()
    text = ("[요건] 요건으로 올림" if only is None else "[요건] 요건으로 올림(내리기 되돌림)") + \
        f" — 함께 단 이슈 {len(attached)}건"
    if attached:
        text += f": {_nums(attached)}"
    if skipped:
        why = "다른 요건에 달려 있어" if only is None else "없어졌거나 다른 요건에 달려 있어"
        text += f" / {why} 건너뜀 {len(skipped)}건: {_nums(skipped)}"
    text += " — 발사 큐·일정 예측에서 빠진다"  # 요건은 일감이 아니다(plan_rows·launch_queue 제외) — 원인을 로그에서 찾게
    tracker.add_log(conn, iid, text)
    return {"attached": attached, "skipped": skipped, "shown": shown_count(conn, attached)}


def attach(conn, iid, req_id):
    """이슈 하나를 요건에 단다(이미 다른 요건에 달렸으면 옮긴다). 요건이 아닌 곳·요건 자신에게는 못 단다.
    바꿨으면 True, 이미 그 요건에 달려 있어 아무것도 안 했으면 False."""
    row = _need(conn, iid)
    target = _need(conn, req_id, "요건")
    if not target["is_req"]:
        raise ValueError(f"#{req_id} 은 요건이 아니다 — 요건에만 달 수 있다")
    if row["is_req"]:
        raise ValueError(f"#{iid} 은 요건이라 다른 요건에 달 수 없다")
    if row["req_id"] == req_id:
        return False
    conn.execute("UPDATE issue SET req_id=?, updated=? WHERE id=?", (req_id, tracker._now(), iid))
    conn.commit()
    old = row["req_id"]
    tracker.add_log(conn, iid, f"[요건] 요건 #{req_id} 에 달음" + (f" (#{old} 에서 옮김)" if old is not None else ""))
    return True


def detach(conn, iid):
    """이슈 하나를 요건에서 뗀다. `req_id` 만 비운다 — 이미 달린 자식은 그대로 두고, 뗀 뒤 새로 생기는 자식은
    부모의 `req_id` 가 비어 있어 아무것도 물려받지 않는다. 달려 있지 않으면 아무것도 안 한다."""
    row = _need(conn, iid)
    if row["is_req"]:
        raise ValueError(f"#{iid} 은 요건이다 — 요건은 어디에도 달려 있지 않다")
    old = row["req_id"]
    if old is None:
        return
    conn.execute("UPDATE issue SET req_id=NULL, updated=? WHERE id=?", (tracker._now(), iid))
    conn.commit()
    tracker.add_log(conn, iid, f"[요건] 요건 #{old} 에서 뗌")


def demote(conn, iid):
    """요건을 내린다 → `{"detached": [번호], "shown": 수}`. 올리기(`promote`)의 되돌리기이고, 화면 요건 카드 끝 「요건 내리기」다.
    `detached` 는 뗀 행 전부(조각 포함 — 되돌리기 `promote(only=)` 가 그대로 다시 단다), `shown` 은 그 가운데 카드가
    세는 수(`shown_count`)라 알림 글의 수가 카드의 「달린 이슈 N」과 같다.

    `is_req=0` 으로 두고 이 요건에 달린 이슈를 전부 뗀다(`req_id=NULL`) — 요건이 아닌 이슈에 달린 이슈는 있을 수
    없다. 그 올리기가 단 이슈만 가려 떼지 않는 이유: 올리기 로그의 번호는 `LOG_NUMS` 를 넘으면 잘리고, 어차피 요건이
    아니게 되면 달린 것은 모두 떼야 한다. 요청자·받는 사람 칸은 남긴다(다시 지정하면 그대로 쓴다). 요건이 아니면
    ValueError."""
    row = _need(conn, iid)
    if not row["is_req"]:
        raise ValueError(f"#{iid} 은 요건이 아니다 — 내릴 것이 없다")
    detached = [r["id"] for r in conn.execute("SELECT id FROM issue WHERE req_id=? ORDER BY id", (iid,))]
    conn.execute("UPDATE issue SET is_req=0, updated=? WHERE id=?", (tracker._now(), iid))
    if detached:
        conn.execute("UPDATE issue SET req_id=NULL WHERE req_id=?", (iid,))
    conn.commit()
    text = f"[요건] 요건에서 내림 — 뗀 이슈 {len(detached)}건"
    if detached:
        text += f": {_nums(detached)}"
    tracker.add_log(conn, iid, text)
    return {"detached": detached, "shown": shown_count(conn, detached)}


def set_fields(conn, req_id, requester=None, recipient=None):
    """요건의 요청자·받는 사람을 고친다. 준 칸(None 이 아닌 것)만 바꾸고 빈 문자열은 비움이다."""
    row = _need(conn, req_id, "요건")
    if not row["is_req"]:
        raise ValueError(f"#{req_id} 은 요건이 아니다")
    changes = []
    for col, label, val in (("requester", "요청자", requester), ("recipient", "받는 사람", recipient)):
        if val is None:
            continue
        val = val.strip()
        if val != (row[col] or ""):
            changes.append((col, label, row[col] or "", val))
    if not changes:
        return
    sets = ", ".join(f"{c}=?" for c, _l, _o, _n in changes)
    conn.execute(f"UPDATE issue SET {sets}, updated=? WHERE id=?",
                 (*[n for _c, _l, _o, n in changes], tracker._now(), req_id))
    conn.commit()
    tracker.add_log(conn, req_id, "[요건] 요건 정보 고침 — " + ", ".join(
        f"{label} {old or '(없음)'} → {new or '(없음)'}" for _c, label, old, new in changes))


# ── 묶어 읽기와 읽기 경로 (5단계) ─────────────────────────────────────────────────

# 한 줄에 싣는 글자 수 — 리포트 판정·결정 답이 길면 한 줄이 화면을 먹는다.
LINE_CHARS = 140
# 사람이 답한 결정의 `answered_by` — 직접 눌렀거나(`user`), 대화에서 한 답을 세션이 대신 적었다(`user-via-session`).
# 자동 확정(`default-auto`)·세션이 기본값으로 진행(`session-default`)·세션이 스스로 정함(`session-decided`)·옛 로그
# 추정(`backfill`)은 사람의 말이 아니라 읽을 거리에서 뺀다(decisions.ANSWERED_BY_LABEL).
PERSON_ANSWERED_BY = ("user", "user-via-session")


def _works(conn, kids):
    """달린 이슈 목록의 일 요약 — 닫힌 이슈가 하나라도 있을 때만 `workspan.index` 를 한 번 읽는다(행마다 읽지 않는다)."""
    return workspan.safe_index(conn) if any(k["state"] == "done" for k in kids) else {}


def _word(works, k):
    """달린 이슈의 상태 낱말 — 닫혔는데 일이 안 끝난 처음 이슈는 「완료」 대신 「닫힘 · 일 아직」(이슈 #20134 판단 44·50), 그 밖은 `reserve.state_word`.
    `works` 는 `_works` 의 값이다."""
    return (workspan.pill_word(works.get(k["id"]), k["id"]) if k["state"] == "done" and works.get(k["id"]) else None) \
        or reserve.state_word(k)


def _one_line(text, limit=LINE_CHARS):
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def digest(conn, req_id):
    """요건 하나를 평문 한 장으로 묶는다 — 머리(요건 제목·요청자·받는 사람), 그 아래 달린 이슈를 만든 순서대로.

    이슈마다 `#번호 제목 [상태]` 한 줄(상태는 화면과 같은 이름 `reserve.state_word`), 그 이슈의 최신 리포트 판정 한 줄(있을 때), 사람이 답한 결정(있을 때)이 붙는다.
    열린 결정과 자동·세션이 정한 결정은 안 나온다. 아직 없는 조각(묶음·발송)의 절은 찍지 않는다 — 그 절은 그 조각이
    들어올 때 더한다. 요건이 아니거나 없으면 ValueError."""
    row = tracker.get(conn, req_id)
    if row is None or not row["is_req"]:
        raise ValueError(f"요건이 아니다: #{req_id}")
    out = [f"#{row['id']} {_one_line(row['title'])}",
           f"요청자: {row['requester'] or '(없음)'}",
           f"받는 사람: {row['recipient'] or '(없음)'}"]
    kids = list(conn.execute("SELECT id, title, state, body, resv_at FROM issue_task WHERE req_id=? ORDER BY created, id",
                             (req_id,)))
    verdicts = tracker.latest_verdicts_map(conn, [k["id"] for k in kids])
    if kids:
        out.append("")
    works = _works(conn, kids)
    for k in kids:
        out.append(f"#{k['id']} {_one_line(k['title'])} [{_word(works, k)}]")
        if (verdicts.get(k["id"]) or "").strip():
            out.append(f"  리포트: {_one_line(verdicts[k['id']])}")
        for d in tracker.decisions(conn, k["id"], state="answered"):
            if d["answered_by"] in PERSON_ANSWERED_BY:
                out.append(f"  결정 {d['issue_id']}.{d['seq']} {_one_line(d['title'], 60)} → {_one_line(d['answer'], 60)}")
    return "\n".join(out)


def context(conn, iid):
    """그 이슈가 속한 요건의 맥락 — 달린 이슈를 맡은 세션이 읽는다. 요건에 안 속하거나 없는 이슈면 None.

    키: `req_id`, `title`, `requester`, `recipient`(요건의 값), `brief`(그 이슈에 이은 프로젝트의 브리프 — `bin/project-brief
    show` 가 읽는 `project.brief` 와 같은 칸, 프로젝트가 여럿이면 이름순 첫 번째 비지 않은 것, 없으면 빈 문자열),
    `last_commit`(`last_commit` — 그 요건 리포트의 최신 커밋, 없으면 빈 문자열), `check_rounds`(`check_rounds`),
    `check_round_cap`, `from_check`(`from_check`), `answered`(`answered` — 그 요건에서 앞서 답한 점검 물음 줄, 시각순).
    합격선 유무(`scoped`)는 `issues` 쪽이 채운다 — 이 모듈은 `issues` 를 import 하지 않는다."""
    row = tracker.get(conn, iid)
    rid = req_of(row)
    req = tracker.get(conn, rid) if rid is not None else None
    if req is None:
        return None
    brief = next((p["brief"] for p in tracker.projects_of_issue(conn, iid) if (p["brief"] or "").strip()), "")
    return {"req_id": rid, "title": req["title"], "requester": req["requester"] or "",
            "recipient": req["recipient"] or "", "brief": brief, "last_commit": last_commit(conn, rid),
            "check_rounds": check_rounds(conn, iid), "check_round_cap": CHECK_ROUND_CAP,
            "from_check": from_check(conn, row), "answered": answered(conn, rid)}


# ── 점검이 꼬리를 물지 않게 (이슈 #1819) ───────────────────────────────────────────
# 이슈 하나가 받는 사람 점검을 도는 횟수의 상한 — 첫 점검과, 그 지적을 고친 뒤 확인 한 번. 상한이 없으면 문서 지적을
# 고칠 때마다 보이는 것이 바뀌어 다음 회차 점검이 또 돌았다(#1775 가 8회).
CHECK_ROUND_CAP = 2
# 점검의 기능 지적으로 연 이슈에 붙이는 태그. 이 이슈의 점검은 기능 지적을 결정으로 올리지 않는다 — 올리면 그 답이
# 또 이슈를 열어 연쇄가 대를 잇는다(#1755 → #1767 → #1801~ 3대).
CHECK_ORIGIN_TAG = "from:req-check"
# 태그가 생기기 전에 연 이슈는 경위 첫 줄로 가린다 — 그 이슈들은 모두 「#N … 받는 사람 점검」으로 시작한다(2026-11-15
# 실측: 요건 관련 61건 중 39건, 본문 앞 400자 밖에 그 말이 처음 나오는 점검 출신은 0건).
# 「받는 사람 점검」 말 없이 결정 번호만 대고 연 이슈도 있다(#1814·#1815 「#1798 결정 1798.2-4」) — 그 결정의 제목으로 본다.
_ORIGIN_HEAD = 400
# 점검을 가리키는 말 — 점검 출신 이슈의 경위, 점검 물음을 녹인 결정의 제목·배경, 점검 로그 머리에 든다.
CHECK_PHRASE = "받는 사람 점검"
_ORIGIN_PHRASE = CHECK_PHRASE
_ORIGIN_DECISION_RE = re.compile(r"결정 ([0-9]{1,9})\.([0-9]{1,4})")
# 상한에 닿은 회차를 생략해 올릴 때 이유의 머리 — 요건 카드가 이 머리로 「변화 없음」과 가른다(점검 없이 바뀐 회차다).
CAP_REASON_PREFIX = "점검 상한"


def check_records(conn, iid):
    """그 이슈의 점검 기록(이슈 #1975) — `CHECK_FILE` 이름의 첨부 가운데 설명이 두 기록 상수 중 하나인 것, 최신순.
    키는 `id`·`issue_id`·`created`·`note`. 사람이 설명을 고치거나 첨부를 지우면 기록에서 빠진다 — 그 점검은 없던
    것이 된다(설계 6.4 끝)."""
    return [dict(r) for r in conn.execute(
        "SELECT id, issue_id, created, note FROM issue_file WHERE issue_id=? AND name=? AND note IN (?, ?)"
        " ORDER BY id DESC", (iid, CHECK_FILE, CHECK_NOTE_BEFORE, CHECK_NOTE_AFTER))]


def check_rounds(conn, iid):
    """그 이슈가 지금까지 돈 점검 회차 수 — 점검 기록(`check_records`) 수에, 옛 절차(이슈 #1975 전)로 리포트 묶음에
    `CHECK_FILE` 을 실어 올린 리포트 수를 더한다. 커밋 찬 리포트는 점검의 표지가 아니다 — 점검 기록이 있으면 점검
    없이도 커밋을 적는다. 묶음 유무는 파일 시스템으로 잰다(`_bundle_has`)."""
    rids = [r["id"] for r in conn.execute("SELECT id FROM issue_report WHERE issue_id=?", (iid,))]
    return len(check_records(conn, iid)) + sum(1 for rid in rids if _bundle_has(iid, rid, CHECK_FILE))


def from_check(conn, row):
    """그 이슈가 받는 사람 점검의 지적으로 열렸나 — 태그가 먼저고, 태그 없는 옛 이슈는 경위 첫머리(그 말, 또는 대는
    결정의 제목)로 본다."""
    if row is None:
        return False
    if CHECK_ORIGIN_TAG in (row["tags"] or "").split(","):
        return True
    head = (row["body"] or "")[:_ORIGIN_HEAD]
    if _ORIGIN_PHRASE in head:
        return True
    for iid, seq in _ORIGIN_DECISION_RE.findall(head):
        got = conn.execute("SELECT title FROM issue_decision WHERE issue_id=? AND seq=?", (int(iid), int(seq))).fetchone()
        if got and _ORIGIN_PHRASE in (got["title"] or ""):
            return True
    return False


def cap_skipped(reason):
    """생략 이유가 점검 상한으로 건너뛴 회차인가 — 보이는 것이 바뀌었는데 점검이 없는 회차다."""
    return (reason or "").startswith(CAP_REASON_PREFIX)


def last_commit(conn, req_id):
    """그 요건의 리포트(요건 자신과 달린 이슈의 것) 가운데 커밋(`issue_report.commit_sha`)이 찬 가장 최근 값.
    없으면 빈 문자열. 리포트 업로드 관문이 점검을 지난 리포트에만 커밋을 적는다."""
    row = conn.execute(
        "SELECT r.commit_sha FROM issue_report r JOIN issue_task i ON i.id=r.issue_id"
        " WHERE r.commit_sha<>'' AND ((i.id=? AND i.is_req=1) OR i.req_id=?)"
        " ORDER BY r.id DESC LIMIT 1", (req_id, req_id)).fetchone()
    return row["commit_sha"] if row else ""


# ── 점검 결과 형식 (8단계) ─────────────────────────────────────────────────────────
# 받는 사람 눈으로 한 점검의 결과 — 리포트 묶음 뿌리에 이 이름으로 둔다. 업로드 관문은 형식만 본다(물음이 원자료와
# 맞는지는 대조하지 않는다).
CHECK_FILE = "recipient-check.json"
# 물음의 갈래 — 받는 사람이 물을 수 있는 것은 기능·문서·납품물 셋이다.
CHECK_KINDS = ("기능", "문서", "납품물")
# 거절 이유에 싣는 값의 글자 수 — 이유는 한 줄이다.
_CHECK_SHOW = 40
# 점검 기록(이슈 #1975) — 결과를 이슈 첨부(`CHECK_FILE`)로 남기고 설명에 기록한 때가 합격선 전인지 뒤인지를 적는다.
# 설명이 이 둘 중 하나인 첨부만 기록이다(`check_records`).
CHECK_NOTE_BEFORE = "받는 사람 점검 · 합격선 전"
CHECK_NOTE_AFTER = "받는 사람 점검 · 합격선 뒤"
# 기록 라우트 본문 상한 — 물음 15개 JSON 은 수 KB 다.
CHECK_MAX_BYTES = 1024 * 1024
# 기록이 요건에 남기는 로그 줄의 머리 — 옛 절차 7단계 줄과 같아 같은 쿼리로 이어 센다.
_CHECK_LOG_HEAD = "[받는 사람 점검]"
# 앞서 답한 물음(`answered`)으로 모으는 로그 머리 — 결정으로 올리지 않은 기능 지적과, 그대로 두기로 한 물음.
ANSWERED_LOG_HEADS = ("[받는 사람 점검 기능 지적 — 결정 안 올림]", "[받는 사람 점검 — 그대로 둠]")
# `answered` 상한 — 실측(11-20): 요건 하나에 답한 점검 줄 최대 34건, 결정 답 최대 507자·제목 최대 55자, 로그 최대 458자.
ANSWERED_MAX = 40
ANSWERED_LINE_CHARS = 600


def check_result(data, allow_empty=False):
    """점검 결과 파일 내용(bytes)의 형식 판정 — 문제없으면 빈 글, 아니면 한 줄 이유.

    형식은 `{"questions": [{"text": 글, "kind": "기능"|"문서"|"납품물", "evidence": 글}]}` 이다. 물음 0개는
    `allow_empty` 일 때만 받는다 — 그 요건에 앞서 답한 물음이 있어 새로 물을 것이 없을 때다(기록 라우트가 정한다).
    그 밖에 0개를 허용하면 빈 파일로 관문을 지나는 길이 된다(실제 점검은 0개를 낸 적이 없다)."""
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return f"{CHECK_FILE} 이 UTF-8 JSON 이 아니다"
    qs = doc.get("questions") if isinstance(doc, dict) else None
    if not isinstance(qs, list):
        return f"{CHECK_FILE} 에 questions 목록이 없다"
    if not qs:
        return "" if allow_empty else f"{CHECK_FILE} 의 물음이 0개다 — 점검이 물음을 하나 이상 내야 한다"
    for n, q in enumerate(qs, 1):
        if not isinstance(q, dict):
            return f"{CHECK_FILE} 의 {n}번째 물음이 객체가 아니다"
        for key in ("text", "evidence"):
            if not isinstance(q.get(key), str) or not q[key].strip():
                return f"{CHECK_FILE} 의 {n}번째 물음에 {key} 가 비었다"
        if q.get("kind") not in CHECK_KINDS:
            return (f"{CHECK_FILE} 의 {n}번째 물음 kind 가 {_one_line(str(q.get('kind')), _CHECK_SHOW)!r} 이다"
                    f" — {'·'.join(CHECK_KINDS)} 중 하나여야 한다")
    return ""


def check_log_line(data, iid, scoped):
    """점검 기록이 요건에 남기는 로그 한 줄 — `data` 는 형식이 맞은 결과(`check_result` 가 빈 글)다.
    `scoped` 는 기록하는 순간 그 이슈에 합격선(구획이나 판 장부)이 있었나."""
    qs = json.loads(data.decode("utf-8"))["questions"]
    when = "합격선 뒤" if scoped else "합격선 전"
    if not qs:
        return f"{_CHECK_LOG_HEAD} 물음 0개(앞서 답한 물음으로 덮임) · #{iid} {when}"
    kinds = ", ".join(f"{k} {sum(1 for q in qs if q['kind'] == k)}" for k in CHECK_KINDS)
    return f"{_CHECK_LOG_HEAD} 물음 {len(qs)}개({kinds}) · #{iid} {when}"


def _at(stamp):
    """저장 꼴 시각(`%Y-%m-%dT%H:%M:%S`) → `YYYY-MM-DD HH:MM`."""
    return (stamp or "")[:16].replace("T", " ")


def answered(conn, req_id):
    """그 요건(요건 자신과 달린 이슈)에서 앞서 답한 점검 물음 — 점검이 같은 것을 다시 묻지 않게 입력으로 싣는다.

    ① 답이 달린 결정 가운데 제목이나 배경에 `CHECK_PHRASE` 가 든 것: `<시각> #<이슈> 결정 <이슈>.<번호> <제목> → <답>`
    (시각은 답한 때, 비면 만든 때) ② `ANSWERED_LOG_HEADS` 로 시작하는 로그: `<시각> #<이슈> <로그>`. 누가 답했는지
    가리지 않는다 — 받는 사람 쪽에서 보면 모두 업체의 답이다. (시각, 결정이 로그보다 먼저, 행 id) 순으로 합쳐 마지막
    `ANSWERED_MAX` 줄, 줄마다 `ANSWERED_LINE_CHARS` 자까지."""
    scope = "((i.id=? AND i.is_req=1) OR i.req_id=?)"
    rows = []
    for d in conn.execute(
            "SELECT d.id, d.issue_id, d.seq, d.title, d.answer, COALESCE(NULLIF(d.answered_at, ''), d.created) AS at"
            " FROM issue_decision d JOIN issue_task i ON i.id=d.issue_id"
            f" WHERE d.state='answered' AND (instr(d.title, ?) > 0 OR instr(d.body, ?) > 0) AND {scope}",
            (CHECK_PHRASE, CHECK_PHRASE, req_id, req_id)):
        rows.append(((d["at"] or ""), 0, d["id"],
                     f"{_at(d['at'])} #{d['issue_id']} 결정 {d['issue_id']}.{d['seq']} {d['title']} → {d['answer']}"))
    heads = " OR ".join("substr(l.text, 1, ?) = ?" for _h in ANSWERED_LOG_HEADS)
    args = [x for h in ANSWERED_LOG_HEADS for x in (len(h), h)]
    for g in conn.execute(
            "SELECT l.id, l.issue_id, l.at, l.text FROM issue_log l JOIN issue_task i ON i.id=l.issue_id"
            f" WHERE ({heads}) AND {scope}", (*args, req_id, req_id)):
        rows.append(((g["at"] or ""), 1, g["id"], f"{_at(g['at'])} #{g['issue_id']} {g['text']}"))
    rows.sort(key=lambda r: r[:3])
    return [_one_line(r[3], ANSWERED_LINE_CHARS) for r in rows[-ANSWERED_MAX:]]


# ── 화면 재료: 이슈 상세의 요건 카드 (14단계) ─────────────────────────────────────
# 화면 모양은 따로 정한다 — 여기서는 카드가 받을 값만 만든다. 읽기만 한다. 조회 수는 이슈·리포트 수에 매이지 않는다
# (달린 이슈 한 번, 그 리포트 한 번). 묶음 파일 유무는 파일 시스템으로 잰다.

# 카드 목록 상한 — 요건 하나에 이슈가 수십 건 달린다(실측 최대 ~70). 넘쳐도 화면 한 장이 끝없이 늘지 않게.
CARD_ROWS = 200
# 비교본 — diff-report 가 묶음에 싣는 자리.
COMPARE_FILE = "compare/index.html"


def _bundle_has(iid, rid, rel):
    """그 리포트 묶음에 `rel` 파일이 있나 — 상수 경로만 받는다(사용자 입력이 아니다)."""
    import issue_report                         # issue_report 가 이 모듈을 import 한다 — 순환을 부를 때로 미룬다
    return os.path.isfile(os.path.join(issue_report.bundle_dir(iid, rid), *rel.split("/")))


def _parse_questions(data):
    """점검 결과 바이트 → 물음 목록 `{"text","kind","evidence"}`(빈 목록 포함). 못 읽거나 꼴이 어긋나면 None."""
    if data is None:
        return None
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    qs = doc.get("questions") if isinstance(doc, dict) else None
    if not isinstance(qs, list):
        return None
    return [{k: q.get(k) if isinstance(q.get(k), str) else "" for k in ("text", "kind", "evidence")}
            for q in qs if isinstance(q, dict)]


def _check_questions(conn, iid, rid):
    """그 리포트 묶음의 점검 결과에서 물음 목록 — 못 읽거나 꼴이 어긋나면 None."""
    import issue_report
    got = issue_report.read_asset(conn, iid, rid, CHECK_FILE)
    return _parse_questions(got[0] if got is not None else None)


# 점검 기록 설명 → 카드의 단계 글(`questions_from["stage"]`). 옛 리포트 묶음에서 온 물음은 `CARD_STAGE_REPORT`.
CARD_STAGES = {CHECK_NOTE_BEFORE: "합격선 전", CHECK_NOTE_AFTER: "합격선 뒤"}
CARD_STAGE_REPORT = "리포트"


def _newest_record(conn, req_id):
    """그 요건(요건 자신과 달린 이슈)의 점검 기록 가운데 가장 최근 하나 — 이슈 제목을 함께. 없으면 None."""
    return conn.execute(
        "SELECT f.id, f.issue_id, f.created, f.note, i.title FROM issue_file f JOIN issue_task i ON i.id=f.issue_id"
        " WHERE f.name=? AND f.note IN (?, ?) AND ((i.id=? AND i.is_req=1) OR i.req_id=?)"
        " ORDER BY f.id DESC LIMIT 1", (CHECK_FILE, CHECK_NOTE_BEFORE, CHECK_NOTE_AFTER, req_id, req_id)).fetchone()


# 제안 줄의 「함께 달릴 이슈」 접이에 싣는 후보 수 상한 — 접이 하나가 사이드 열을 끝없이 늘리지 않게.
SUGGEST_ROWS = 50


def _suggest(conn, row):
    """요건도 달린 이슈도 아닌 이슈의 제안 재료 — 띄울 것이 없으면 None.

    뿌리(부모 없음)이고 보관 중이 아닐 때만 후보를 훑는다 — 사슬 가운데 마디마다 뜨면 한 나무에 요건 후보가 여럿
    생긴다(가운데 마디는 계보 카드의 입구로 지정한다). 다른 요건에 이미 달린 후보는 올려도 건너뛰므로(`promote` 의
    `skipped`) 그 수는 `suggest_skip` 으로 따로 세고, 빈 후보(`suggest_count`)가 둘 이상일 때만 띄운다. 상태는 따지지
    않는다 — 완료된 뿌리도 뒤늦게 지정한다."""
    if row["parent_id"] is not None:
        return None
    if (row.get("archived_until") or "") > tracker.today_str():
        return None
    ids = candidates(conn, row["id"])
    if not ids:
        return None
    marks = ",".join("?" * len(ids))
    info = {r["id"]: r for r in conn.execute(
        f"SELECT id, title, req_id FROM issue_task WHERE id IN ({marks})", tuple(ids))}
    free = [i for i in ids if info[i]["req_id"] is None]
    if len(free) < 2:
        return None
    rows = [{"id": i, "title": info[i]["title"], "elsewhere": info[i]["req_id"] is not None}
            for i in ids][:SUGGEST_ROWS]
    return {"kind": "suggest", "req_id": None, "req_title": "", "requester": "", "recipient": "", "issues": [],
            "questions": [], "questions_state": "none", "questions_from": None, "decisions_open": 0,
            "open_count": 0, "rounds": [], "suggest_count": len(free), "suggest_skip": len(ids) - len(free),
            "suggest": rows}


def card_data(conn, iid):
    """이슈 상세의 요건 카드 재료 — 해당 없으면 None.

    `kind` 는 요건 자신이면 `requirement`, 요건에 달렸으면 `attached`(값은 그 요건의 것), 둘 다 아니면 `suggest`
    (조건은 `_suggest`)다. 키:
    - `req_id`·`req_title`(제안이면 None·빈 글), `requester`, `recipient`
    - `issues`: 달린 이슈 `{"id","title","status","word"}` 번호순(`word` 는 상태 낱말 `reserve.state_word`), `open_count`: 그 가운데 완료 아닌 수
    - `questions_state`: 가장 최근 점검 결과가 없으면 `none`, 물음 0개를 포함해 읽었으면 `ok`, 못 읽거나 꼴이
      어긋나면 `broken`. 가장 최근은 그 요건의 점검 기록(이슈 첨부, 이슈 #1975)과 옛 리포트 묶음의 점검 결과 가운데
      `created` 가 늦은 하나다 — 같은 시각이면 기록이 이긴다
    - `questions`: 그 점검 결과의 물음 `{"text","kind","evidence"}`(`broken` 이면 빈 목록 — 옛 회차로 내려가지 않는다)
    - `questions_from`: 그 점검이 나온 자리 `{"issue","report","file","title","at","stage"}`(`broken` 이면 깨진 자리,
      `none` 이면 None). 리포트 묶음이면 `report`=리포트 번호·`file`=None·`title`=리포트 제목·`stage`=「리포트」,
      점검 기록이면 `report`=None·`file`=첨부 번호·`title`=그 이슈 제목·`stage`=「합격선 전」|「합격선 뒤」
      (설명에서 「받는 사람 점검 · 」을 뗀 것). `at` 은 리포트나 첨부의 `created`
    - `decisions_open`: `questions_from` 이슈의 답 기다리는 결정 수
    - `rounds`: 리포트 최신순 `{"issue","report","title","at","compare","no_change"}` — `compare` 는 비교본이 묶음에
      있을 때만 주소, `no_change` 는 「받는 사람에게 보이는 변화 없음」 이유(없으면 빈 글)
    - `suggest_count`·`suggest_skip`·`suggest`: 제안 줄 재료(요건·달린 이슈에서는 후보를 훑지 않고 0·0·빈 목록)."""
    import issue_file
    import issue_report
    import issue_report_view
    row = tracker.get(conn, iid)
    if row is None:
        return None
    rid = req_of(row)
    if rid is None:
        return _suggest(conn, row)
    req = row if row["is_req"] else tracker.get(conn, rid)
    if req is None:
        return None
    kid_rows = list(conn.execute(
        "SELECT id, title, state, body, resv_at FROM issue_task WHERE req_id=? ORDER BY id LIMIT ?", (rid, CARD_ROWS)))
    works = _works(conn, kid_rows)
    kids = [{"id": r["id"], "title": r["title"], "status": r["state"], "word": _word(works, r)} for r in kid_rows]
    reports = list(conn.execute(
        "SELECT r.id, r.issue_id, r.title, r.created, r.no_change_reason FROM issue_report r"
        " JOIN issue_task i ON i.id=r.issue_id"
        " WHERE (i.id=? AND i.is_req=1) OR i.req_id=? ORDER BY r.id DESC LIMIT ?", (rid, rid, CARD_ROWS)))
    rounds, bundle = [], None
    for r in reports:
        rounds.append({"issue": r["issue_id"], "report": r["id"], "title": r["title"], "at": r["created"],
                       "compare": (issue_report_view.asset_url(r["issue_id"], r["id"], COMPARE_FILE)
                                   if _bundle_has(r["issue_id"], r["id"], COMPARE_FILE) else None),
                       "no_change": r["no_change_reason"] or ""})
        if bundle is None and _bundle_has(r["issue_id"], r["id"], CHECK_FILE):
            bundle = r
    # 가장 최근 점검 결과 하나만 본다 — 그것이 깨졌어도 옛 것으로 내려가지 않는다(옛 물음은 이미 지난 것이다).
    # 두 `created` 는 같은 꼴(`tracker._now()`, add_report·add_file)이라 글자로 견준다.
    rec = _newest_record(conn, rid)
    questions, questions_from, state = [], None, "none"
    if rec is not None and (bundle is None or rec["created"] >= bundle["created"]):
        got = _parse_questions(issue_file.read(conn, rec["issue_id"], rec["id"]))
        questions_from = {"issue": rec["issue_id"], "report": None, "file": rec["id"], "title": rec["title"],
                          "at": rec["created"], "stage": CARD_STAGES[rec["note"]]}
    elif bundle is not None:
        got = _check_questions(conn, bundle["issue_id"], bundle["id"])
        questions_from = {"issue": bundle["issue_id"], "report": bundle["id"], "file": None, "title": bundle["title"],
                          "at": bundle["created"], "stage": CARD_STAGE_REPORT}
    if questions_from is not None:
        state = "broken" if got is None else "ok"
        questions = got or []
    decisions_open = 0
    if questions_from is not None:
        decisions_open = conn.execute("SELECT COUNT(*) FROM issue_decision WHERE issue_id=? AND state='open'",
                                      (questions_from["issue"],)).fetchone()[0]
    return {"kind": "requirement" if row["is_req"] else "attached", "req_id": rid, "req_title": req["title"],
            "requester": req["requester"] or "", "recipient": req["recipient"] or "", "issues": kids,
            "open_count": sum(1 for k in kids if k["status"] != "done"),
            "questions": questions, "questions_state": state, "questions_from": questions_from,
            "decisions_open": decisions_open, "rounds": rounds,
            "suggest_count": 0, "suggest_skip": 0, "suggest": []}
