"""「내가 할 일」 매주 하는 일 쓰기 길(이슈 #20152 판 3, 계획이 정한 것 10) — `POST /issues/<id>/week`(`issues.handle_week` 가 부른다).

폼 `do` 넷 — `end`(이번 차례 끝)·`skip`(이번은 건너뛰기)·`day`(요일 하나 켜고 끄기)·`job`(초안 작업 고르기·떼기) — 과 `undo=1`.
날짜 셈은 `mineweek`(순수)가 하고, 여기는 `mineact.handle_move` 와 같은 결로 한 트랜잭션(`BEGIN IMMEDIATE`) 안에서 잰다 —
지문(`mineweek.was_of`) → 상태 → 쓰기 → 새 지문 → 커밋.

쓰는 것: 이슈의 기한(`due` — 「이번 차례」는 늘 기한이다), 반복 줄(`tracker.repeat_*`), 끝·건너뛰기의 메모 줄 하나
(「12/10(목) 차례를 끝냈다」 — 대괄호 머리가 없어 메모로 보인다, 판단 31). 안 쓰는 것: 이슈 상태(닫기는 `/state` 길 —
「반복 그만두기」도 그 폼이다), 요일·작업 바꾸기의 기록 줄(메모가 아니고 알림이 말한다).

팀 이슈(`teamrange.is_team_id`)는 받지 않는다(판단 48 — 매주는 개인 이슈만). 반복 줄을 팀 서버로 보내지 않고, 메모 줄은
`team_log_ins` 트리거가 남의 화면으로 보내 지울 수 없게 남긴다. 닫힌 이슈도 받지 않는다(다시 열면 잇는다, 계획이 정한 것 3).

초안 작업 목록은 `batch.draft_jobs` 로만 읽는다 — 이 모듈은 잡·스케줄 표의 이름을 모른다(표 주인 그물
`tests/test_batch_eff_net.py`). 작업 하나는 이슈 하나라 고르기는 `tracker.repeat_take_job` 이 한다 — 열린 다른 이슈가 쥐었으면
409 「이미 #n 이 쓴다」, 닫힌 이슈가 쥐었으면 그쪽을 비우고 넘겨받는다.

되돌리기(`undo=1`)는 답의 `undo`(`snap` — 앞 상태 JSON `due`·`days`·`job`·`done`·`draft_due`·`draft_at` 과 쓴 때 `at`,
`lid` — 쓴 메모 줄, `was` — 쓴 뒤 지문)를 되받아, 지문이 같고 `UNDO_MAX_SEC` 안일 때만 앞 상태를 바이트 그대로 되쓰고 그
메모 줄을 **지운다**. `mineact._undo` 가 `[되돌림]` 줄을 남기는 것과 다르다 — 이 줄은 사람이 쓴 메모가 아니라 같은 창 안에서
기계가 쓴 줄이고, 남기면 「끝냈다」 메모가 거짓으로 남는다. 닫힌 이슈에서 작업을 넘겨받은 것은 되돌리지 않는다 — 넘겨준
이슈의 `job` 은 빈 채로 둔다(되돌리기는 이 이슈의 칸만 되쓴다).

답은 `fmt=json` 이면 JSON 이다(토큰은 console 라우팅 몫). JS 없는 폼은 성공이면 302 `/issues?t=mine`, 실패면 경고 한 장."""
import json
import re
import sqlite3
from datetime import date

import mine
import mineact
import mineweek
import teamrange
import tracker

BACK = "/issues?t=mine"
SRC = ("web", "매주 하는 일")
STALE = mineact.STALE
NO_ISSUE = mineact.NO_ISSUE
DB_FAIL = "바꾸지 못했다. 아무것도 바뀌지 않았다"
BAD_DO = "모르는 동작이다 — {x}. 아무것도 바꾸지 않았다"
BAD_DAY = "요일 글자 꼴이 틀렸다 — 아무것도 바꾸지 않았다"
UNDO_BAD = mineact.UNDO_BAD
UNDO_OLD = "바꾼 지 오래돼 되돌리지 않는다"
UNDO_NO_LINE = "되돌릴 메모 줄이 없다. 아무것도 바꾸지 않았다"
DOS = ("end", "skip", "day", "job")

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_JOB = re.compile(r"^[A-Za-z0-9_.\-]{1,200}$")
_SNAP_KEYS = ("due", "days", "job", "done", "draft_due", "draft_at")
_MEMO = re.compile(r"^\d{1,2}/\d{1,2}\([월화수목금토일]\) 차례를 (끝냈다|건너뛰었다)$")


class _Refuse(Exception):
    def __init__(self, code, said, **extra):
        super().__init__(said)
        self.code, self.said, self.extra = code, said, extra


def _f(form, key):
    return (form.get(key) or [""])[0]


def _today():
    return date.fromisoformat(tracker.today_str())


def _day(v):
    """`YYYY-MM-DD` → date, 비었거나 꼴이 틀리면 None."""
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def lead(conn):
    """설정 `mine.week_lead` — 매주 하는 일이 차례 며칠 전부터 「지금 할 것」에 서나. 못 읽으면 1(공장값)."""
    try:
        import auth
        import defaults
        return int(defaults.get(conn, "mine.week_lead", auth.acting_user()))
    except (ValueError, TypeError, KeyError, sqlite3.Error):
        return 1


def _out(form, code, **body):
    """답 — json 이면 그대로, JS 없는 폼은 성공 302 `BACK`, 실패면 경고 한 장."""
    if _f(form, "fmt") == "json":
        return code, json.dumps(body, ensure_ascii=False), ""
    if body.get("ok"):
        return 200, "", BACK
    import ui
    page = ui.alert("바꾸지 못했다", body.get("said", ""), "") + f'<p><a href="{ui.addr(BACK)}">「내가 할 일」로 돌아가기</a></p>'
    return code, ui.page("내가 할 일", page, active="/issues"), ""


def _was(row, rep):
    return mineweek.was_of(row["due"], row["state"], rep)


def was_map(conn, rows):
    """`{이슈 번호: 지문}` — 「이번 차례 끝」을 받을 매주 하는 일만 든다. 목록 행의 ⋯(`rowacts.cell` 의 `wwas`)와 맡길 거리의 줄이 모두 이것으로 완료와
    차례 끝을 가른다(이슈 #20619). `handle_week` 와 같은 잣대다: 닫힌 이슈와 팀 이슈는 빠진다. rows: `id`·`state`·`due` 가 든 이슈 줄."""
    ranges = teamrange.ranges_of(conn)
    live = [r for r in rows if r["state"] != "done" and not (ranges is not None and teamrange.in_range(ranges, "issue", r["id"]))]
    reps = tracker.repeat_map(conn, [r["id"] for r in live])
    return {r["id"]: _was(r, reps[r["id"]]) for r in live if r["id"] in reps}


def _snap(row, rep):
    rep = rep or {}
    snap = {"due": row["due"] or "", **{k: rep.get(k) or "" for k in _SNAP_KEYS[1:]}, "at": tracker._now()}
    return json.dumps(snap, ensure_ascii=False, separators=(",", ":"))


def _sec(conn, row, rep, today, lead_days):
    """쓴 뒤 설 구획 — `mineact._item` 의 item 에 매주 몫(`rec`·`lead`)을 얹는다. 초안 상태는 안 본다(차례가 막 옮겨 갔다)."""
    item, _rank = mineact._item(conn, row, today)
    item["rec"] = (rep or {}).get("days") or ""
    item["lead"] = lead_days
    return mine.section_of(item, today)


def _job_pick(conn, iid, key):
    """초안 작업 키를 잰다 — `(이름, None)` 이거나 `_Refuse`. 켜진 저장소의 켜진 session 주기 작업만 고를 수 있다."""
    import batch                    # 늦은 import — batch 가 무겁고 issues 를 싣는다
    found = next((j for j in batch.draft_jobs(conn) or () if j["key"] == key), None)
    if found is None or not found["on"]:
        raise _Refuse(409, mineweek.JOB_BAD)
    held = tracker.repeat_take_job(conn, iid, key, commit=False)
    if held is not None:
        raise _Refuse(409, mineweek.JOB_TAKEN.format(iid=held))
    return found["name"]


def _write(conn, iid, row, rep, form, today):
    """`do` 하나를 쓴다(트랜잭션 안) — `(알림 글, 메모 줄 번호 또는 "")`. 거절은 `_Refuse`."""
    do = _f(form, "do")
    md = mine.md
    if do in ("end", "skip"):
        if rep is None:
            raise _Refuse(409, mineweek.NOT_WEEKLY)
        due = _day(row["due"])
        if due is None:
            raise _Refuse(409, mineweek.GATE_NO_DUE.format(iid=iid))
        new = mineweek.next_due(rep["days"], due, today)
        tracker.update(conn, iid, due=new.isoformat(), commit=False)
        tracker.repeat_put(conn, iid, done=due.isoformat(), commit=False)
        memo = (mineweek.MEMO_END if do == "end" else mineweek.MEMO_SKIP).format(day=md(due))
        lid = tracker.add_log(conn, iid, memo, src=SRC, commit=False)
        said = (mineweek.SAID_END.format(day=md(due), next=md(new)) if do == "end"
                else mineweek.SAID_SKIP.format(next=md(new)))
        return said, lid
    if do == "day":
        day = _f(form, "day")
        if len(day) != 1 or day not in mineweek.DAYS:
            raise _Refuse(400, BAD_DAY)
        old = rep["days"] if rep else ""
        days = mineweek.canon(old.replace(day, "") if day in old else old + day)
        if not days:
            tracker.repeat_drop(conn, iid, commit=False)
            return mineweek.SAID_OFF, ""
        new = mineweek.change_due(days, (rep or {}).get("done") or None, today)
        tracker.update(conn, iid, due=new.isoformat(), commit=False)
        tracker.repeat_put(conn, iid, days=days, commit=False)
        return (mineweek.SAID_DAYS if rep else mineweek.SAID_ON).format(next=md(new)), ""
    # do == "job" — 빈 값과 빠진 칸은 떼기(화면이 빈 값을 안 싣는다, F7)
    if rep is None:
        raise _Refuse(409, mineweek.NOT_WEEKLY)
    key = _f(form, "job").strip()
    if not key:
        tracker.repeat_put(conn, iid, job="", commit=False)
        return mineweek.SAID_NOJOB, ""
    if not _JOB.match(key):
        raise _Refuse(409, mineweek.JOB_BAD)
    return mineweek.SAID_JOB.format(name=_job_pick(conn, iid, key)), ""


def handle_week(iid, form):
    """POST /issues/<id>/week — 폼 `do`(`end`·`skip`·`day`·`job`), `day`(요일 글자 하나), `job`(작업 키, 비거나 없으면 떼기),
    `was`(그릴 때의 `mineweek.was_of`), `fmt`. `undo=1` 이면 되돌리기(`_undo`).

    답(json): 성공 200 `{"ok": true, "said", "due", "sec", "updated", "undo": {"undo", "snap", "lid", "was"}}`. 없는 이슈 404,
    모르는 동작·요일 꼴 400, 팀 이슈·닫힌 이슈·반복 없는 이슈의 끝·건너뛰기·고를 수 없는 작업 409, 그새 바뀜 409
    `{"ok": false, "stale": true, "said"}`, DB 오류 500."""
    if _f(form, "undo") == "1":
        return _undo(iid, form)
    do = _f(form, "do")
    today = _today()
    try:
        conn = tracker.connect()
        try:
            lead_days = lead(conn)
            conn.execute("BEGIN IMMEDIATE")      # 쓰기 잠금을 쥐고 읽는다 — 지문을 잰 뒤 쓸 때까지 남이 못 바꾼다
            try:
                row = tracker.get(conn, iid)
                if row is None:
                    raise _Refuse(404, NO_ISSUE)
                if do not in DOS:
                    raise _Refuse(400, BAD_DO.format(x=do or "빈 값"))
                if teamrange.is_team_id(conn, "issue", iid):
                    raise _Refuse(409, mineweek.TEAM_OFF)
                if row["state"] == "done":
                    raise _Refuse(409, mineweek.CLOSED_OFF)
                rep = tracker.repeat_get(conn, iid)
                if _f(form, "was") != _was(row, rep):
                    raise _Refuse(409, STALE, stale=True)
                snap = _snap(row, rep)
                said, lid = _write(conn, iid, row, rep, form, today)
            except _Refuse as e:
                return _out(form, e.code, ok=False, **e.extra, said=e.said)
            after, rep_after = tracker.get(conn, iid), tracker.repeat_get(conn, iid)
            new = _was(after, rep_after)
            sec = _sec(conn, after, rep_after, today, lead_days)
            conn.commit()
        finally:
            if conn.in_transaction:
                conn.rollback()       # 거절·실패 — 쓴 것이 있어도 하나도 안 남는다
            conn.close()
    except sqlite3.Error:
        return _out(form, 500, ok=False, said=DB_FAIL)
    return _out(form, 200, ok=True, said=said, due=after["due"] or "", sec=sec, updated=new,
                undo={"undo": "1", "snap": snap, "lid": lid or "", "was": new})


def _read_snap(raw):
    """되돌릴 앞 상태 — 꼴이 틀리면 None."""
    try:
        snap = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(snap, dict) or set(snap) != set(_SNAP_KEYS) | {"at"}:
        return None
    if not all(isinstance(snap[k], str) for k in snap):
        return None
    # 때 칸은 읽는 쪽(`mineweek._stamp` — 빈칸 가름·분 단위도 받는다)과 같은 자로 잰다. 따로 엄한 꼴을 두면 작업 5 가
    # 적은 `draft_at` 꼴에 따라 되돌리기가 통째로 400 이 된다
    if (snap["days"] and not mineweek.valid(snap["days"])) or mineweek._stamp(snap["at"]) is None:
        return None
    for k in ("due", "done", "draft_due"):
        if snap[k] and not _DATE.match(snap[k]):
            return None
    if (snap["job"] and not _JOB.match(snap["job"])) or (snap["draft_at"] and mineweek._stamp(snap["draft_at"]) is None):
        return None
    return snap


def _age(at):
    return (mineweek._stamp(tracker._now()) - mineweek._stamp(at)).total_seconds()


def _undo(iid, form):
    """되돌리기 — 지문(`was`, 쓴 뒤의 것)이 같고 `UNDO_MAX_SEC` 안일 때만 기한과 반복 줄 칸을 앞 상태로 되쓰고 메모 줄(`lid`)을
    지운다(머리 주석). 다르면 409 이고 아무것도 안 쓴다. 꼴이 틀린 값은 400. 답: 200 `{"ok": true, "said", "due", "sec", "updated"}`."""
    snap, lid = _read_snap(_f(form, "snap")), _f(form, "lid")
    if snap is None or not re.fullmatch(r"[0-9]{0,12}", lid):
        return _out(form, 400, ok=False, said=UNDO_BAD)
    today = _today()
    try:
        conn = tracker.connect()
        try:
            lead_days = lead(conn)
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = tracker.get(conn, iid)
                if row is None:
                    raise _Refuse(404, NO_ISSUE)
                if teamrange.is_team_id(conn, "issue", iid):
                    raise _Refuse(409, mineweek.TEAM_OFF)
                if _f(form, "was") != _was(row, tracker.repeat_get(conn, iid)):
                    raise _Refuse(409, STALE, stale=True)
                if not 0 <= _age(snap["at"]) <= mineweek.UNDO_MAX_SEC:      # 앞날의 때도 거절한다
                    raise _Refuse(409, UNDO_OLD)
                if lid:
                    line = conn.execute("SELECT text FROM issue_log WHERE id=? AND issue_id=?", (int(lid), iid)).fetchone()
                    if line is None or not _MEMO.match(line["text"] or ""):
                        raise _Refuse(409, UNDO_NO_LINE)
                tracker.update(conn, iid, due=snap["due"], commit=False)
                if snap["days"]:
                    tracker.repeat_put(conn, iid, **{k: snap[k] for k in _SNAP_KEYS[1:]}, commit=False)
                else:
                    tracker.repeat_drop(conn, iid, commit=False)
            except _Refuse as e:
                return _out(form, e.code, ok=False, **e.extra, said=e.said)
            after, rep_after = tracker.get(conn, iid), tracker.repeat_get(conn, iid)
            new = _was(after, rep_after)
            sec = _sec(conn, after, rep_after, today, lead_days)
            if lid:
                tracker.log_delete(conn, iid, int(lid))   # 안에서 커밋한다 — 그래서 맨 끝이다(위 쓰기와 함께 커밋된다)
            else:
                conn.commit()
        finally:
            if conn.in_transaction:
                conn.rollback()
            conn.close()
    except sqlite3.IntegrityError:
        # 그새 다른 이슈가 그 작업을 쥐었다 — 지문은 이 이슈 칸만 봐서 못 잡는다
        return _out(form, 409, ok=False, stale=True, said=STALE)
    except sqlite3.Error:
        return _out(form, 500, ok=False, said=DB_FAIL)
    return _out(form, 200, ok=True, said=mineweek.SAID_UNDO, due=after["due"] or "", sec=sec, updated=new)
