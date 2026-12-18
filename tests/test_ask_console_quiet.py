"""팀원 요청(사본 표 `team_ask` 의 행이 있는 이슈 — 출처 글이 아니다, 이슈 #20494 판 2 M-4) 에 사람 손 없이 도는 콘솔 일이 소음을 내지 않는다(이슈 #20494, 인터페이스 점검 I-1).

서버는 요청 이슈의 일반 쓰기를 전부 409 `use_ask` 로 막는다. 요청 카드는 뒤 판이라 그 사이 옛 모양의 콘솔 일 — 발사 차단·조용시간 깨우기·
묵은 이슈 정리 — 이 요청을 건드려 로그와 알림이 쌓이지 않게 한다. 양 상태로 잰다: 보통 팀 이슈는 그대로 로그·알림·정리 후보가 된다.
(보내기 쪽의 409 `use_ask` 접기는 `test_teampush.py`.)"""
import datetime
import json

import pytest

import batch
import launchgate
import stalesweep
import team_fixture
import tracker

ME, OTHER_ASK, PLAIN = 160, 161, 162      # 요청(내가 물음)·요청(남이 물음)·보통 팀 이슈
OLD = "2000-01-01T00:00:00"
SILENT = (lambda *a, **k: (True, ""))


def _ago(minutes):
    return (datetime.datetime.now() - datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)                                    # 나 = alice
    for iid, ask, who in ((ME, True, "alice"), (OTHER_ASK, True, "bob"), (PLAIN, False, "bob")):
        team_fixture.team_issue(c, iid, size="S", assignee="alice", created_login=who)
        if ask:                                               # 요청은 사본 표의 행이다 — 출처 글은 일부러 안 넣는다(M-4)
            c.execute("INSERT INTO team_ask(issue_id, from_login, to_login, state) VALUES (?, ?, 'alice', 'waiting')", (iid, who))
    c.commit()
    yield c
    c.close()


def _decision(conn, iid, *, notified=None, **cols):
    row = {"issue_id": iid, "seq": 1, "title": "고를 것", "body": "본문", "options": json.dumps(["가", "나"]),
           "default_opt": None, "state": "open", "notified_at": notified, "created": OLD, **cols}
    conn.execute("INSERT INTO sync_applying(tx) VALUES('tq')")
    try:
        cur = conn.execute(f"INSERT INTO issue_decision({', '.join(row)}) VALUES({', '.join('?' for _ in row)})",
                           tuple(row.values()))
    finally:
        conn.execute("DELETE FROM sync_applying WHERE tx='tq'")
    conn.commit()
    return cur.lastrowid


def _logs(conn, iid):
    return [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


def _events(conn, iid, kind):
    return conn.execute("SELECT COUNT(*) c FROM session_event WHERE issue_id=? AND kind=?", (iid, kind)).fetchone()["c"]


# ── 술어 ─────────────────────────────────────────────────────────────

def test_is_ask_and_clause_agree(conn):
    assert [tracker.is_ask(conn, i) for i in (ME, OTHER_ASK, PLAIN)] == [True, True, False]
    sql = conn.execute(f"SELECT id FROM issue_task t WHERE {tracker.ask_clause(conn, 't')} ORDER BY id").fetchall()
    assert [r["id"] for r in sql] == [ME, OTHER_ASK]
    assert [tracker.asked_by_me(conn, i) for i in (ME, OTHER_ASK, PLAIN)] == [True, False, False]


# ── 발사 차단 ────────────────────────────────────────────────────────

def test_hold_skips_ask_without_log_or_alert(conn):
    _decision(conn, ME, notified=_ago(batch.DECISION_AUTO_MINUTES + 1))
    _decision(conn, OTHER_ASK, notified=_ago(batch.DECISION_AUTO_MINUTES + 1))
    sent = []
    assert batch.hold_undecided_issues(emit_fn=lambda *a, **k: sent.append(a) or (True, "")) == (0, 0)
    assert sent == [] and _logs(conn, ME) == [] and _logs(conn, OTHER_ASK) == []
    assert _events(conn, ME, "decision_block") == 0
    assert not launchgate.decision_blocked(conn, tracker.get(conn, ME))


def test_hold_still_blocks_a_plain_team_issue(conn):
    """짝 — 보통 팀 이슈는 오늘대로 로그·알림·차단이 선다."""
    _decision(conn, PLAIN, notified=_ago(batch.DECISION_AUTO_MINUTES + 1))
    sent = []
    assert batch.hold_undecided_issues(emit_fn=lambda *a, **k: sent.append(a) or (True, "")) == (1, 0)
    assert len(sent) == 1 and sent[0][0] == "launch_blocked"
    assert [t for t in _logs(conn, PLAIN) if t.startswith("[발사 차단]")]
    assert launchgate.decision_blocked(conn, tracker.get(conn, PLAIN))


def test_release_writes_no_log_for_an_ask_but_does_for_a_plain_issue(conn):
    """옛 콘솔이 남긴 차단 표식이 요청 이슈에 있어도 풀 때 「[발사 차단 해제]」를 안 쓴다(표식만 걷는다) — 보통 이슈는 쓴다."""
    for iid in (ME, PLAIN):
        tracker.add_event(conn, "decision_block", issue_id=iid, detail="9:x")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)       # 보통 이슈 하나만 푼 것으로 센다
    assert _logs(conn, ME) == []
    assert [t for t in _logs(conn, PLAIN) if t.startswith("[발사 차단 해제]")]
    assert _events(conn, ME, "decision_unblock") == 1                # 표식은 걷혀 다음 tick 이 되풀이하지 않는다
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)


# ── 조용시간 깨우기 ──────────────────────────────────────────────────

def _wake(conn):
    got = []
    batch.wake_quiet_decisions(now=datetime.datetime.now().replace(hour=12),
                               emit_fn=lambda *a, **kw: got.append(kw["issue_id"]) or (True, ""))
    return sorted(got)


def test_wake_skips_my_own_ask_but_not_the_recipients_or_a_plain_issue(conn):
    for iid in (ME, OTHER_ASK, PLAIN):
        _decision(conn, iid)
    assert _wake(conn) == [OTHER_ASK, PLAIN]


# ── 묵은 이슈 정리 ───────────────────────────────────────────────────

def test_stale_sweep_leaves_asks_out_but_lists_a_plain_issue(conn):
    for iid in (ME, OTHER_ASK, PLAIN):
        conn.execute("UPDATE issue SET updated=? WHERE id=?", (OLD, iid))
    conn.commit()
    assert [r["id"] for r in stalesweep.candidates(conn)] == [PLAIN]


def test_by_hand_clause_covers_asks_whoever_made_them(conn):
    """날짜 깨우기·이슈 정리자·분류 제안·조정이 쓰는 「사람이 눌러야 시작」 조건 — 요청은 만든 사람이 누구든 든다, 보통 팀 이슈는 안 든다."""
    got = {r["id"] for r in conn.execute(
        f"SELECT id FROM issue_task WHERE {tracker.by_hand_clause(conn, 'issue_task.id')}")}
    assert got >= {ME, OTHER_ASK} and PLAIN not in got
