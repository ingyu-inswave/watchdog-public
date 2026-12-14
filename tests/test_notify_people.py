"""알림의 사람 — 개인 사람 하나의 발송·dedup·읽음(이슈 #1157 P3 에서 시작, 팀 모드 갈래는 이슈 #2294 판 B 가 걷었다).

읽음은 `notification_read` 에 개인 사람으로 적힌다. 모드와 DB 는 시험마다 임시로 돌린다.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import batch
import notify
import people
import tracker
from helpers import notices_to_phone

NOON = "2026-10-19T12:00:00"


def _rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM notification ORDER BY id")]


def test_personal_mode_dedup_is_unchanged(monkeypatch):
    """개인 모드는 그대로 — 막힌(게이트) 두 번째 시도도 dedup 행으로 남는다."""
    monkeypatch.setattr(notify, "_dispatch", lambda note: True)
    notices_to_phone()      # `batch`(3)는 기록 갈래 — 공장값 알림함만이면 안 나간다(#20415 판 2)
    c = tracker.connect()
    try:
        assert notify.emit_detail("batch", "x", conn=c, now=NOON, dedup="k") == (True, "")
        assert notify.emit_detail("batch", "x", conn=c, now=NOON, dedup="k") == (False, "dedup")
        assert [r["gate"] for r in _rows(c)] == ["", "dedup"]
    finally:
        c.close()


def test_personal_mode_emit_is_unchanged(monkeypatch):
    seen = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: (seen.append(note), True)[1])
    notices_to_phone()
    c = tracker.connect()
    try:
        ok, gate = notify.emit_detail("batch", "시험", conn=c, now=NOON)
        (row,) = _rows(c)
    finally:
        c.close()
    assert (ok, gate) == (True, "") and len(seen) == 1
    assert row["user_id"] is None and row["sent"] == 1


def test_personal_read_at_moves_to_notification_read_once(monkeypatch):
    c = tracker.connect()
    for i in range(5):
        c.execute("INSERT INTO notification(at,kind,title,read_at) VALUES(?,?,?,?)",
                  (NOON, "blocked", f"n{i}", NOON if i < 2 else None))
    # 옮기기 전 상태로 되돌린다 — 표식과 읽음 행을 지운다(옛 DB 가 처음 이 코드를 만난 모양)
    c.execute("DELETE FROM notification_read")
    c.execute("DELETE FROM setting WHERE key=?", (tracker.NOTIFICATION_READ_MARKER,))
    c.commit()
    before = c.execute("SELECT COUNT(*) FROM notification WHERE read_at IS NULL").fetchone()[0]
    c.close()
    c = tracker.connect()                                 # 첫 시작
    try:
        assert notify.unread_count(c) == before == 3
        me = people.personal_user(c)["id"]
        got = c.execute("SELECT notification_id, user_id, at FROM notification_read ORDER BY 1").fetchall()
        assert [(r[1], r[2]) for r in got] == [(me, NOON)] * 2
        assert c.execute("SELECT COUNT(*) FROM notification WHERE read_at IS NOT NULL").fetchone()[0] == 2
        # 옮긴 뒤 새로 읽은 것은 `notification_read` 에만 적힌다 — `read_at` 은 쓰지 않는다
        nid = c.execute("SELECT id FROM notification WHERE title='n3'").fetchone()[0]
        assert notify.mark_read(c, nid) is True
        assert c.execute("SELECT read_at FROM notification WHERE id=?", (nid,)).fetchone()[0] is None
    finally:
        c.close()
    c = tracker.connect()                                 # 두 번째 시작 — 다시 옮기지 않는다
    try:
        c.execute("UPDATE notification SET read_at=? WHERE title='n4'", (NOON,))   # 옛 코드가 읽음으로 쳤다 해도
        c.commit()
        c.close()
        c = tracker.connect()
        assert notify.unread_count(c) == 2                    # 표식이 선 뒤라 `read_at` 은 안 본다
    finally:
        c.close()


def test_personal_unread_count_and_list_match_before_and_after(monkeypatch):
    c = tracker.connect()
    try:
        for kind in ("watch_fail", "merge", "blocked"):
            notify.emit_detail(kind, f"{kind} 알림", conn=c, now=NOON)
        assert notify.unread_count(c) == 2 and notify.unread_count(c, notice=True) == 1
        first = notify.recent(c, notice=False)[0]
        assert first["is_read"] == 0
        notify.mark_read(c, first["id"])
        assert notify.unread_count(c) == 1
        assert notify.mark_all_read(c) == 2                    # 안 읽은 둘(요구 하나·통지 하나)
        assert notify.unread_count(c) == 0 and notify.unread_count(c, notice=True) == 0
    finally:
        c.close()


def _today_at(hhmm):
    h, m = hhmm.split(":")
    return datetime.datetime.now().replace(hour=int(h), minute=int(m), second=0, microsecond=0
                                           ).isoformat(timespec="seconds")


def test_wake_quiet_decisions_personal_mode_is_unchanged(monkeypatch):
    c = tracker.connect()
    try:
        iid = tracker.create(c, "결정", size="M")
        tracker.add_decision(c, iid, title="t", body="b", options=["가", "나"])
        kws = []
        n = batch.wake_quiet_decisions(now=_today_at("12:00"),
                                       emit_fn=lambda kind, title, **kw: (kws.append(kw), (True, ""))[1])
        assert n == 1 and "to" not in kws[0]
        tracker.setting_set(c, "notify.quiet_from", "11:00")
        tracker.setting_set(c, "notify.quiet_to", "13:00")
        assert batch.wake_quiet_decisions(now=_today_at("12:00"), emit_fn=lambda *a, **k: (True, "")) == 0
    finally:
        c.close()
