"""내 요청(이슈 #20161) 시험이 함께 쓰는 씨앗 도우미 — 시험 모듈이 아니다(pytest 가 안 모은다).

시각은 모두 부른 쪽의 `now` 기준 상대값이다(`stamp`). 절대 날짜를 박으면 날이 갈수록 판정이 갈린다."""
import datetime as _dt
import json

import tracker
from helpers import new_issue

SID = "aaaaaaaa-2222-4333-8444-555555555555"
SID2 = "bbbbbbbb-2222-4333-8444-555555555555"


def stamp(now, minutes_ago):
    """`now` 에서 `minutes_ago` 분 앞의 지역 시각 글(`tracker._now()` 꼴)."""
    return (now - _dt.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%S")


def issue(conn, title, *, at, tags="", state="open", src_session="", src_detail="", parent_id=None, end_kind="",
          done_at=None, src_mid=""):
    """이슈 하나(`helpers.new_issue`) 뒤 칸을 바꾼다 → id. `state='done'` 이면 `done_at` 이 비어도 `at` 으로 채운다.
    `src_mid` 는 짝 기록(판 2) — 이 이슈를 만들게 한 글의 번호."""
    iid = new_issue(conn, title)
    if state == "done" and done_at is None:
        done_at = at
    conn.execute("UPDATE issue SET created=?, updated=?, tags=?, state=?, src_session=?, src_detail=?, parent_id=?,"
                 " end_kind=?, done_at=?, src_mid=? WHERE id=?",
                 (at, at, tags, state, src_session, src_detail, parent_id, end_kind, done_at, src_mid, iid))
    conn.commit()
    return iid


def chat(conn, iid, at, sid, mid, text):
    """보낸 글 한 행 — `created`·`updated` 를 `at` 으로 → id."""
    cid = tracker.add_session_chat(conn, iid, sid, mid, "socket", text, ())
    conn.execute("UPDATE issue_session_chat SET created=?, updated=? WHERE id=?", (at, at, cid))
    conn.commit()
    return cid


def log(conn, iid, at, text):
    """로그 한 줄(출처 칸 없음) → id."""
    lid = tracker.add_log(conn, iid, text)
    conn.execute("UPDATE issue_log SET at=? WHERE id=?", (at, lid))
    conn.commit()
    return lid


def fwd_log(conn, iid, at, sid8, text, src_mid=""):
    """창 세션이 다른 이슈에 남긴 넘김 기록(`src_detail='issue-log'`) → id. `src_mid` 는 짝 기록(판 2)."""
    lid = tracker.add_log(conn, iid, text, src_mid=src_mid)
    conn.execute("UPDATE issue_log SET at=?, src_kind='cli', src_session=?, src_detail='issue-log' WHERE id=?",
                 (at, sid8, lid))
    conn.commit()
    return lid


def report(conn, iid, at, verdict="", title="리포트"):
    """리포트 메타 한 행(본문 파일 없음) → id."""
    cur = conn.execute("INSERT INTO issue_report(issue_id, title, bytes, created, verdict) VALUES (?,?,0,?,?)",
                       (iid, title, at, verdict))
    conn.commit()
    return cur.lastrowid


def note(conn, iid, at, title, src_mid=""):
    """답 알림(`notification.kind='other'`) 한 행 → id. `src_mid` 가 있으면 `refs` 에 짝 기록(판 2)으로 싣는다."""
    refs = json.dumps({"src_mid": src_mid}) if src_mid else ""
    cur = conn.execute("INSERT INTO notification(at, kind, title, issue_id, refs) VALUES (?, 'other', ?, ?, ?)",
                       (at, title, iid, refs))
    conn.commit()
    return cur.lastrowid


def merged(conn, iid, at):
    """머지된 머지 요청 한 행 → id."""
    cur = conn.execute("INSERT INTO merge_request(issue_id, branch, state, created, updated) VALUES (?, 'b', 'merged', ?, ?)",
                       (iid, at, at))
    conn.commit()
    return cur.lastrowid


def decision_answer(conn, iid, at, answer, options=("가", "나"), title="고를 것"):
    """결정 한 건을 만들고 사람이 `answer` 로 답한 것으로 → 결정 id."""
    did = tracker.add_decision(conn, iid, title=title, body="", options=list(options), at=at)
    tracker.answer_decision(conn, did, answer=answer, by="user", at=at)
    return did


def open_decision(conn, iid, at, title="고를 것"):
    """열린 결정 한 건 → id."""
    return tracker.add_decision(conn, iid, title=title, body="", options=["가", "나"], at=at)
