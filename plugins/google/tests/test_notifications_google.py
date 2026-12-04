"""알림함(이슈 #363·#558) — 오늘 화면(홈) 「나를 기다리는 것」 카드의 미확인 요구. 옛
`tests/test_notifications_page.py` 의 홈 몫을 판 G 이사 커밋 3 이 옮겼다(홈은 google 플러그인 화면이다)."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import notify  # noqa: E402
import tracker  # noqa: E402


def test_today_card_shows_unread():
    import today
    conn = tracker.connect()
    try:
        notify.emit("batch", "안 읽은 것", now="2026-08-21T12:00:00", conn=conn)
        html = today.waiting_card(conn=conn)
    finally:
        conn.close()
    assert "1" in html and "/notifications" in html


def test_today_card_silent_when_all_read():
    """미확인이 없으면 카드를 아예 안 그린다 — 빈 섹션은 오늘 화면의 적이다."""
    import today
    conn = tracker.connect()
    try:
        assert today.waiting_card(conn=conn) == ""
    finally:
        conn.close()


def test_today_card_survives_db_failure(monkeypatch):
    """DB 가 죽어도 오늘 화면 전체가 죽으면 안 된다(triage 카드와 같은 규율)."""
    import today
    monkeypatch.setattr(today.notify, "unread_count",
                        lambda c, **k: (_ for _ in ()).throw(RuntimeError("db")))
    conn = tracker.connect()
    try:
        # 카드 하나만 접힌다 — 사유를 달아 접지, 조용히 사라지지 않는다.
        assert "읽지 못했다" in today.waiting_card(conn=conn)
    finally:
        conn.close()
    assert "할 일 한 줄" in today.render_today_page("tok")


def test_today_page_includes_card_when_unread():
    import today
    conn = tracker.connect()
    try:
        notify.emit("batch", "안 읽은 것", now="2026-08-21T12:00:00", conn=conn)
    finally:
        conn.close()
    assert "/notifications" in today.render_today_page("tok")


def test_today_card_counts_demands_only():
    import today
    conn = tracker.connect()
    try:
        notify.emit("merge", "머지 끝", now="2026-09-13T12:00:00", conn=conn)
        notify.emit("merge", "또 머지", now="2026-09-13T12:01:00", conn=conn)
        notify.emit("decision", "답이 필요", now="2026-09-13T12:02:00", conn=conn)
        html = today.waiting_card(conn=conn)
    finally:
        conn.close()
    assert "미확인 요구 1건" in html
    assert "3건" not in html


def test_today_card_silent_when_only_notices_are_unread():
    """통지만 남았으면 홈은 조용하다 — 읽을 필요 없는 것을 읽으라고 조르지 않는다."""
    import today
    conn = tracker.connect()
    try:
        for i, kind in enumerate(notify.NOTICE_KINDS):
            notify.emit(kind, kind, now=f"2026-09-13T12:0{i}:00", conn=conn)
        assert today.waiting_card(conn=conn) == ""
    finally:
        conn.close()
