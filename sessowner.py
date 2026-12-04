"""세션 id8 의 귀속 — 팀 콘솔 P4(이슈 #1159, 머지 전 리뷰 2회차 R2-C1·R2-I1, 정본 13절 실행기 사이 경계).

id8 마다 그 id8 을 **처음 보고한** 실행기 하나를 표 `session_owner` 에 한 번 적고 바꾸지 않는다. 「보고」는 세션을
띄운 일(발사·이어 띄우기·배치 세션·대화 되살림)의 결과가 콘솔 기록 몫에 닿은 때이고(`dispatch._bind_session`), 순서는
그 시각이다 — 일 번호(넣은 순서)가 아니다. 남의 id8 은 그 세션이 뜬 뒤에야 보이므로 가로채려는 쪽은 늘 나중이다.

세션이 어느 실행기의 것인지 묻는 자리는 모두 이 표만 본다: 토큰 묶기(`dispatch._bind_session`), 경로
(`dispatch._session_target`), 맥박 세션 행(`executor_api._store_sessions`·`mirror`), diff(`livediff.team_diff`), 세션 상태
(`sessionlist.sessview`), 발사 가드(`issues.launch_blocked`), 이어달리기·살려 둠·닫기의 세션 토큰 묶음(`issues`).
full sid 의 귀속은 그 앞 여덟 자(`id8`)의 귀속이다 — `claude --bg` 의 id8 이 곧 세션 id 의 앞 여덟 자다.

개인 모드는 이 표를 쓰지 않는다(내장 실행기 몫의 기록은 `_bind_session` 이 원격 일만 만진다).
"""
import tracker


def of_sid(sid):
    """full sid 의 귀속 열쇠 — 앞 여덟 자."""
    return (sid or "")[:8]


def owner(conn, id8):
    """그 id8 이 귀속된 실행기 id, 아직 아무도 보고하지 않았으면 ''."""
    if not id8:
        return ""
    r = conn.execute("SELECT executor_id FROM session_owner WHERE id8=?", (id8,)).fetchone()
    return r[0] if r is not None else ""


def claim(conn, id8, executor_id, *, work_id=None):
    """그 id8 을 `executor_id` 가 보고했다 — 처음이면 그 실행기에 귀속하고, 이미 귀속돼 있으면 그대로 둔다. 귀속된
    실행기 id 를 돌려준다(부르는 쪽이 제 실행기와 견준다). `INSERT OR IGNORE` 라 두 보고가 겹쳐도 먼저 적은 쪽 하나다."""
    conn.execute("INSERT OR IGNORE INTO session_owner(id8, executor_id, work_id, at) VALUES (?, ?, ?, ?)",
                 (id8, executor_id, work_id, tracker._now()))
    conn.commit()
    return owner(conn, id8)
