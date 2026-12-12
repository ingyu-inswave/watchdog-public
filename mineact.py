"""「내가 할 일」 옮기기·되돌리기 쓰기 길(이슈 #20152 판 1) — `POST /issues/<id>/move`(`issues.handle_move` 가 부른다).

무엇이 바뀌는지는 `mine.move_plan`(r2 4절 표) 하나가 정하고, 여기는 그 계획을 한 트랜잭션(`BEGIN IMMEDIATE`)으로 쓴다 —
갈래 태그, 고정, 차례, 기록 줄 하나. 갈래 태그(`mine:decide`·`mine:wait`)만 바꾸고 다른 태그는 둔다. 기한과 다시 챙길 날
칸은 건드리지 않는다(계획이 정한 것 1).

팀 이슈(`teamrange.is_team_id`)는 갈래를 안 바꾸고(`mine.move_plan`) 기록 줄도 쓰지 않는다 — `issue_log` 줄은 `team_log_ins`
트리거가 팀 서버로 보내 남의 화면에 지울 수 없게 남는다(r2 결정 26: 내 정리는 남에게 새지 않는다). 고정(`pinned`)은 함께
쓰는 칸이 아니라 안 간다. 그래서 팀 이슈의 되돌리기는 옮김 줄(`lid`) 없이 `was`·`pin` 으로만 한다.

세션 목록 캐시는 비우지 않는다 — 세션 목록이 이슈에서 읽는 것은 `wait:*` 태그·상태·예약이고, 여기서 바뀌는 갈래 태그·고정·
`[옮김]` 줄은 읽지 않는다(`sessionlist.collect`·`next_turn`).

든 때의 판(`was`)은 `mine.was_of` 지문이다(R10) — `updated` 만으로는 다른 기기의 고정 변경을 못 잡는다. 다르면 409 이고
아무것도 안 쓴다. 고정은 사슬 단위로 본다 — 표시 행(`collapse_chains` 의 `_pinned`)과 같은 자라야 끌어낸 결과가 화면에
나타난다(`issues._bucket_gate` 와 같은 까닭). 고정 풀기는 `tracker.unpin_chain`, 고정은 `tracker.set_pinned` 를
`commit=False` 로 부른다(R11 — 같은 SQL 을 베끼지 않는다).

답은 늘 JSON 이다 — fetch 전용 길이다(`handle_pin_order` 와 같은 결). 토큰은 console 라우팅 몫."""
import json
import re
import sqlite3
from datetime import date

import mine
import recheck
import teamrange
import tracker

STALE = "그새 바뀌었다. 새 목록을 받았다"
DB_FAIL = "옮기지 못했다. 아무것도 바뀌지 않았다"
NO_ISSUE = "없는 이슈다"
UNDONE = "되돌렸다"
UNDO_BAD = "되돌릴 값이 맞지 않다. 아무것도 바꾸지 않았다"
UNDO_NO_LINE = "되돌릴 옮김 줄이 없다. 아무것도 바꾸지 않았다"
_MOVE_HEAD = "[옮김]"
_GAL_TAGS = (mine.TAG_DECIDE, mine.TAG_WAIT)
_GAL_TAG = {"decide": mine.TAG_DECIDE, "wait": mine.TAG_WAIT}


def _f(form, key):
    return (form.get(key) or [""])[0]


def _json(code, **body):
    return code, json.dumps(body, ensure_ascii=False), ""


def _today():
    return date.fromisoformat(tracker.today_str())


def _chain_pin(conn, iid):
    """사슬 고정 — (구성원 하나라도 고정인가, 앞 차례 글). 차례는 이 이슈가 고정이면 제 `pin_rank`, 아니면 고정 구성원의
    가장 앞 차례(`collapse_chains` 의 `_pin_rank` 와 같은 자), 고정이 없으면 빈 글."""
    members = [m for m in tracker.chain_of(conn, tracker.chain_root_id(conn, iid)) if m["pinned"]]
    own = [m["pin_rank"] for m in members if m["id"] == iid and m["pin_rank"] is not None]
    ranks = own or sorted(m["pin_rank"] for m in members if m["pin_rank"] is not None)
    return bool(members), ("" if not ranks else str(ranks[0]))


def _item(conn, row, today, *, keep_pin=False):
    """DB 행 → `mine.move_plan` 의 item 과 앞 차례 글. 챙길 날 옴은 `flow` 가 `_rc` 를 지을 때와 같은 `recheck.due`."""
    pin, rank = _chain_pin(conn, row["id"])
    item = {"iid": row["id"], "gal": mine.gallery(row["tags"] or ""), "pin": pin, "pin_rank": row["pin_rank"],
            "due": row["due"] or None, "rc": recheck.due(row, today.isoformat()) is not None,
            "closed": row["state"] == "done", "team": teamrange.is_team_id(conn, "issue", row["id"]),
            "keep_pin": keep_pin}
    return item, rank


def _tags_with(tags, gal):
    """갈래 태그만 `gal` 로 바꾼 태그 글 — 다른 태그는 제자리 그대로."""
    keep = [t for t in (tags or "").split(",") if t.strip() and t.strip() not in _GAL_TAGS]
    return tracker.norm_tags(",".join(keep + ([_GAL_TAG[gal]] if gal in _GAL_TAG else [])))


def handle_move(iid, form):
    """POST /issues/<id>/move — 폼 `to`(now·wait·todo·decide), `was`(든 때의 `mine.was_of`), `keep_pin`(`1` 이면 「할 일로
    바꾸기」 — 갈래만 바꾸고 고정은 둔다). `undo=1` 이면 되돌리기(`_undo`).

    답: 성공 200 `{"ok": true, "said", "stays", "updated", "undo"}` — `updated` 는 쓴 뒤의 새 지문, `undo` 는 그대로 되보낼
    폼 칸(`undo`·`gal`·`pin`·`pin_rank`·`lid`(팀 이슈는 빈 글)·`was`). 「여기 있다」·꺼진 칸은 200 `{"ok": false, "said"}`(아무것도 안 쓴다).
    없는 이슈 404, 모르는 칸 400, 닫힌 이슈 409, 그새 바뀜 409 `{"ok": false, "stale": true, "said"}`, DB 오류 500."""
    if _f(form, "undo") == "1":
        return _undo(iid, form)
    to = _f(form, "to")
    today = _today()
    try:
        conn = tracker.connect()
        try:
            # 쓰기 잠금을 쥐고 읽는다 — 지문을 잰 뒤 쓸 때까지 남이 못 바꾼다
            conn.execute("BEGIN IMMEDIATE")
            row = tracker.get(conn, iid)
            if row is None:
                return _json(404, ok=False, said=NO_ISSUE)
            if to not in mine.TARGETS:
                return _json(400, ok=False, said=f"놓는 칸이 아니다 — {to or '빈 값'}. 아무것도 바꾸지 않았다")
            if row["state"] == "done":
                return _json(409, ok=False, said=mine.CLOSED_OFF)
            if _f(form, "was") != mine.was_of(row):
                return _json(409, ok=False, stale=True, said=STALE)
            item, rank = _item(conn, row, today, keep_pin=_f(form, "keep_pin") == "1")
            plan = mine.move_plan(item, to, today)
            if plan["off"]:
                return _json(200, ok=False, said=plan["said"])
            if plan["gal"] != item["gal"]:
                tracker.update(conn, iid, tags=_tags_with(row["tags"], plan["gal"]), commit=False)
            if plan["pin"] and not item["pin"]:
                tracker.set_pinned(conn, iid, 1, commit=False)
            elif item["pin"] and not plan["pin"]:
                tracker.unpin_chain(conn, iid, commit=False)
            lid = "" if item["team"] else tracker.add_log(conn, iid, plan["log"], commit=False)
            new = mine.was_of(tracker.get(conn, iid))
            conn.commit()
        finally:
            if conn.in_transaction:
                conn.rollback()       # 거절·실패 — 쓴 것이 있어도 하나도 안 남는다
            conn.close()
    except sqlite3.Error:
        return _json(500, ok=False, said=DB_FAIL)
    return _json(200, ok=True, said=plan["said"], stays=plan["stays"], updated=new,
                 undo={"undo": "1", "gal": item["gal"], "pin": "1" if item["pin"] else "0", "pin_rank": rank,
                       "lid": lid, "was": new})


def _undo(iid, form):
    """옮기기 되돌리기 — 앞 갈래 태그·고정·`pin_rank` 를 되쓰고 `[되돌림] #<lid> <옮김 줄 머리 뒤 글>` 을 남긴다. 기록은 지우지
    않는다(Review Focus 4 — `mine.wait_from` 이 되돌린 시작 줄을 안 센다).

    `was` 는 옮긴 뒤의 지문이다 — 다르면(그새 바뀜, 두 번 되돌리기) 409 이고 아무것도 안 쓴다. `lid` 가 이 이슈의 옮김 줄이
    아니면 409. 꼴이 틀린 값은 400. 팀 이슈는 갈래를 안 바꿨으니 갈래를 되쓰지 않고, 옮김 줄이 없으니(머리 주석) `lid` 를
    보지 않고 되돌림 줄도 쓰지 않는다 — `was` 가 두 번 되돌리기를 막는다. 답: 200 `{"ok": true, "said", "stays", "updated"}`."""
    gal, pin, rank, lid = _f(form, "gal"), _f(form, "pin"), _f(form, "pin_rank"), _f(form, "lid")
    if (gal not in mine.GAL_WORD or pin not in ("0", "1") or not re.fullmatch(r"[0-9]{0,9}", rank)
            or not re.fullmatch(r"[0-9]{0,12}", lid)):
        return _json(400, ok=False, said=UNDO_BAD)
    today = _today()
    try:
        conn = tracker.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = tracker.get(conn, iid)
            if row is None:
                return _json(404, ok=False, said=NO_ISSUE)
            if _f(form, "was") != mine.was_of(row):
                return _json(409, ok=False, stale=True, said=STALE)
            team = teamrange.is_team_id(conn, "issue", iid)
            line = None
            if not team:
                if not lid:
                    return _json(400, ok=False, said=UNDO_BAD)
                line = conn.execute("SELECT text FROM issue_log WHERE id=? AND issue_id=?", (int(lid), iid)).fetchone()
                if line is None or not (line["text"] or "").startswith(_MOVE_HEAD):
                    return _json(409, ok=False, said=UNDO_NO_LINE)
            if not team and mine.gallery(row["tags"] or "") != gal:
                tracker.update(conn, iid, tags=_tags_with(row["tags"], gal), commit=False)
            pinned, _ = _chain_pin(conn, iid)
            if pin == "1" and not pinned:
                tracker.set_pinned(conn, iid, 1, commit=False)
                if rank:
                    tracker.set_pin_rank(conn, iid, int(rank), commit=False)
            elif pin == "0" and pinned:
                tracker.unpin_chain(conn, iid, commit=False)
            if line is not None:
                tracker.add_log(conn, iid, f"[되돌림] #{lid} {line['text'][len(_MOVE_HEAD):].strip()}", commit=False)
            after = tracker.get(conn, iid)
            new = mine.was_of(after)
            stays = mine.section_of(_item(conn, after, today)[0], today)
            conn.commit()
        finally:
            if conn.in_transaction:
                conn.rollback()
            conn.close()
    except sqlite3.Error:
        return _json(500, ok=False, said=DB_FAIL)
    return _json(200, ok=True, said=UNDONE, stays=stays, updated=new)
