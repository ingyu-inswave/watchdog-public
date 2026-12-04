"""결정(이슈 #404) — 오늘 화면(홈) 결정 타일. 옛 `tests/test_decisions.py` 의 홈 몫을 판 G 이사 커밋 3 이
옮겼다(홈은 google 플러그인 화면이다)."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import tracker  # noqa: E402


def _issue(conn, title="테스트 이슈", state="open"):
    return tracker.create(conn, title, state=state, size="M")


def test_today_decisions_tile_absent_when_no_open_decisions(conn):
    """0이면 빈 문자열 — waiting_card 와 같은 규율(빈 섹션은 오늘 화면의
    적이다). 열린 결정이 하나도 없는 DB(이 conn 은 비어 있다)에서 재는다.

    전체 화면 조립까지 확인할 땐 `/decisions` **href** 로 재면 안 된다 —
    ui.drawer() 가 그룹 목록을 그대로 순회해 **모든** 화면에 그 링크를
    싣는다(이슈 #140 "전 화면 수록" 계약). 타일 본문에만 있는 문구
    "열린 결정"으로 잰다."""
    import today
    # 이슈 #558 로 카드가 타일 한 칸이 됐다 — 0이면 카드가 사라지는 게 아니라
    # 칸이 "다 답했다"로 선다(띠는 상시 표시라 칸이 빠지면 '원래 없었나'가 된다).
    # 대신 사람이 움직여야 할 것이 하나도 없으면 「나를 기다리는 것」이 통째로
    # 안 그려진다 — 빈 섹션을 안 그린다는 규율은 그쪽이 이어받았다.
    # 「다 답했다」는 다음 할 일의 답 기다림까지 0으로 안 때만이다(이슈 #1327 결정 27) — 아직 모르면 「열린 결정 없음」
    import next_view
    next_view._ASK_COUNT.clear()
    tile = today.dash_tiles(conn=conn)
    assert "열린 결정 없음" in tile and "다 답했다" not in tile
    next_view.remember_ask_count(None, 0)
    assert "다 답했다" in today.dash_tiles(conn=conn)
    next_view.remember_ask_count(None, 2)                     # 세션 물음은 있다 — 중립색 「열린 결정 없음」
    assert "열린 결정 없음" in today.dash_tiles(conn=conn)
    next_view._ASK_COUNT.clear()
    assert today.waiting_card(conn=conn) == ""
    # 옛 결정 카드는 없다 — 「열린 결정」 글은 결정 칸의 「열린 결정 없음」 하나뿐이다(이슈 #1327 결정 27)
    page = today.render_today_page("tok")
    assert page.count("열린 결정") == page.count("열린 결정 없음")


def test_today_decisions_tile_shows_total_across_issues(conn):
    """홈 타일은 밀어 두지 않은 열린 결정의 합(`pending_decision_total`, 이슈 #1936)을 쓴다 —
    이슈 둘에 걸쳐도 한 줄로 합산돼야 한다."""
    import today
    a = _issue(conn, "이슈 A")
    b = _issue(conn, "이슈 B")
    tracker.add_decision(conn, a, title="a1", body="b")
    tracker.add_decision(conn, b, title="b1", body="b")
    tracker.add_decision(conn, b, title="b2", body="b")
    html = today.dash_tiles(conn=conn)
    assert "3" in html and "/decisions" in html


def test_today_decisions_tile_survives_db_failure(monkeypatch):
    """DB 가 죽어도 오늘 화면 전체가 죽으면 안 된다(waiting_card 와 같은
    규율)."""
    import today
    monkeypatch.setattr(today.tracker, "pending_decision_total",   # 타일 합계 원천(이슈 #1936)
                        lambda c: (_ for _ in ()).throw(RuntimeError("db")))
    conn = tracker.connect()
    try:
        # 칸이 사라지지 않고 "못 읽음"으로 선다 — 빠지면 사람이 '0이구나'로 읽는다.
        assert "못 읽음" in today.dash_tiles(conn=conn)
    finally:
        conn.close()


def test_today_decision_tile_word_and_merge_fail_tile(conn, monkeypatch):
    """결정 칸은 열린 결정이 있으면 「결정 답 기다림」(경고), 머지 칸은 다음 할 일의 머지 실패가 있으면 「실패 N건」(빨강)
    — 「대기 없다」가 실패를 덮지 않는다(이슈 #1327 결정 27·8)."""
    import merge_queue
    import today
    a = _issue(conn, "실패 이슈")
    tracker.add_decision(conn, a, title="t", body="b")
    conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
                 " VALUES (?,?,?,?,?,?,?,?,?)", (a, "edge", "b1", "develop", "g", "failed", "x", "2026-10-14T10:00:00",
                                                 "2026-10-14T10:00:00"))
    conn.commit()
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    html = today.dash_tiles(conn=conn)
    assert "결정 답 기다림" in html and "실패 1건" in html and "대기 없다" not in html
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: True)      # 이미 base 에 들었다 — 해소
    assert "실패 1건" not in today.dash_tiles(conn=conn)


def test_waiting_card_skips_parked_decisions(conn):
    """밀어 둔 결정(이슈 #1936)은 「나를 기다리는 것」 카드에도 안 선다 — 같은 화면 타일(`pending_decision_total`)과
    다른 수를 내면 안 된다(리뷰 Important 2)."""
    import today
    a = _issue(conn, "지금 답할 이슈")
    b = _issue(conn, "밀어 둔 이슈")
    tracker.add_decision(conn, a, title="a1", body="b")
    tracker.defer_decision(conn, tracker.add_decision(conn, b, title="b1", body="b"), True)
    card = today.waiting_card(conn=conn)
    assert f"#{a}" in card and f"#{b}" not in card
