"""대화 면 테스트(이슈 #2245)가 함께 쓰는 값과 도우미 — 테스트 모듈이 아니다(pytest 가 안 모은다).

시각은 모두 지금 기준 상대값이다(`T0` 는 여섯 시간 전). 절대 날짜를 박으면 보관 기간·하루 경계 판정이
날이 갈수록 갈린다."""
import time

import sessionchat_data
import tracker

T0 = int(time.time()) - 6 * 3600


def loc(sec):
    """`T0 + sec` 의 지역 시각 글(`tracker._now()` 꼴)."""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(T0 + sec))


def z(sec):
    """`T0 + sec` 의 기록 모양 UTC 글(`…T%H:%M:%S.000Z`)."""
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(T0 + sec))


def ms(sec):
    """`T0 + sec` 의 epoch 밀리초."""
    return (T0 + sec) * 1000


def sid_of(n):
    """n 번째 세션의 sid(uuid 꼴). bg id 는 그 앞 8자다."""
    return f"{n:08x}-2222-4333-8444-555555555555"


def session(conn, iid, sec, *, n, origin="launch", tmux="", model="opus"):
    """세션 행 하나 — `created` 는 `loc(sec)` → (sid, bg). `add_session` 이 받지 않는 출처(attach·commit·
    inherit)는 행을 만든 뒤 칸을 바꾼다."""
    sid, bg = sid_of(n), f"{n:08x}"
    rid = tracker.add_session(conn, iid, tmux, claude_sid=sid, bg_id=bg, model=model,
                              origin=origin if origin in ("launch", "repair") else "launch")
    conn.execute("UPDATE issue_session SET created=?, origin=? WHERE id=?", (loc(sec), origin, rid))
    conn.commit()
    return sid, bg


def log(conn, iid, sec, text, *, src="cli", session=""):
    """로그 한 줄 — `at`·출처 칸을 맞춘다 → id."""
    lid = tracker.add_log(conn, iid, text)
    conn.execute("UPDATE issue_log SET at=?, src_kind=?, src_session=? WHERE id=?",
                 (loc(sec), src, session, lid))
    conn.commit()
    return lid


def chat(conn, iid, sec, sid, mid, text, *, mode="socket", fids=()):
    """보낸 글 한 행 — `created`·`updated` 를 `loc(sec)` 로 → id."""
    cid = tracker.add_session_chat(conn, iid, sid, mid, mode, text, fids)
    conn.execute("UPDATE issue_session_chat SET created=?, updated=? WHERE id=?", (loc(sec), loc(sec), cid))
    conn.commit()
    return cid


def transcript(tmp_path, monkeypatch, sid, rows):
    """그 sid 의 기록 파일을 쓴다 — `sessionchat_data.rows_file` 과 같은 자리라 여러 sid 가 한 폴더에 든다
    → 파일 경로."""
    return sessionchat_data.rows_file(tmp_path, monkeypatch, rows, sid=sid)
