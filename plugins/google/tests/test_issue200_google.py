"""처리 주체(이슈 #200) — 오늘 화면(홈) 위임 큐 카드. 옛 `tests/test_issue200.py` 의 「16. today 위임 큐 카드」
와 진행중·보류 블랙홀 수리(16b)의 홈 몫을 판 G 이사 커밋 3 이 옮겼다(`claude_active_count` 그물은 핵심에 남았다)."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import tracker  # noqa: E402


@pytest.fixture(autouse=True)
def _default_web_src():
    """이 파일의 owner='claude' 픽스처는 전부 사람이 이미 확정한 것으로
    취급한다(이슈 #200) — 이슈 #703 owner 게이트보다 먼저 쓰인 파일이다.
    게이트는 `tracker.set_src` 로 심은 스레드 값을 본다(`src=` 인자와
    무관) — 심어 두지 않으면 이 파일의 `tracker.create(..., owner="claude")`
    호출이 전부 "웹 아님"으로 접혀 owner='' 가 된다. 이 파일 어떤 테스트도
    cli 출처를 스스로 검증하지 않으므로(그건 tests/test_owner_gate.py 몫)
    기본값을 여기서 심어도 안전하다."""
    tracker.set_src("web", "test_issue200 기본값")
    yield
    tracker.clear_src()


def _mk(conn, title="이슈", **kw):
    return tracker.create(conn, title, size=kw.pop("size", "M"), **kw)


def test_delegation_card_renders_launch_form_for_top_of_queue():
    import today
    conn = tracker.connect()
    try:
        a = _mk(conn, "먼저 처리", owner="claude")
        b = _mk(conn, "나중 처리", owner="claude")
        conn.execute("UPDATE issue SET rank=1 WHERE id=?", (a,))
        conn.execute("UPDATE issue SET rank=2 WHERE id=?", (b,))
        conn.commit()
    finally:
        conn.close()
    first = a
    html = today._delegation_card("tok123")
    assert f'action="/issues/{first}/session"' in html
    assert 'name="notify" value="1"' in html
    assert 'name="token" value="tok123"' in html
    assert f"다음 발사 — #{first}" in html
    assert '/issues?owner=claude' in html


def test_delegation_card_empty_when_queue_and_hints_both_zero():
    import today
    assert today._delegation_card("tok") == ""


def test_delegation_card_renders_active_meta_line_when_queue_and_hints_zero():
    """큐·제안이 둘 다 0 이어도 진행중·보류가 있으면 카드가 뜬다(브리프 §1) —
    doing 인 claude 이슈만 있는 시나리오가 오늘 화면 블랙홀의 재현이었다."""
    import today
    conn = tracker.connect()
    try:
        iid = _mk(conn, "죽은 세션이 잡고 있던 일", owner="claude", state="doing")
    finally:
        conn.close()
    html = today._delegation_card("tok")
    assert html != ""
    assert "진행 중·보류 1건" in html
    assert '/issues?owner=claude' in html
    # 큐 폼은 없다 — open 이 아니라 doing 이라 발사 버튼 대상이 아니다.
    assert "/session" not in html
    assert iid  # 픽스처가 실제로 심겼다


def test_delegation_card_still_empty_when_all_three_zero():
    """트립와이어 — 진행중·보류 축을 더해도 셋 다 0 이면 여전히 빈 카드다."""
    import today
    assert today._delegation_card("tok") == ""


def test_delegation_card_renders_hint_line_without_launch_form_when_queue_empty():
    import today
    conn = tracker.connect()
    try:
        iid = _mk(conn, "제안만 있음")
        assert tracker.set_owner_hint(conn, iid, "claude") is None
    finally:
        conn.close()
    html = today._delegation_card("tok")
    assert html != ""
    assert "분류 제안 1건" in html
    assert "/issues?owner=none" in html
    assert "/session" not in html
    assert "다음 발사" not in html


def test_delegation_card_escapes_title():
    import today
    conn = tracker.connect()
    try:
        iid = _mk(conn, "<script>alert(1)</script>", owner="claude")
    finally:
        conn.close()
    html = today._delegation_card("tok")
    assert "<script>" not in html
    assert f"#{iid} &lt;script&gt;" in html


def test_delegation_card_survives_db_failure(monkeypatch):
    """DB 가 죽어도 오늘 화면 전체가 죽으면 안 된다(_triage_cards 관용 —
    빈 문자열이 아니라 alert 한 장으로 접는다)."""
    import today
    monkeypatch.setattr(today.tracker, "connect",
                        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("db")))
    html = today._delegation_card("tok")
    assert "위임 큐를 읽지 못했다" in html


def test_today_page_includes_delegation_card():
    import today
    conn = tracker.connect()
    try:
        iid = _mk(conn, "위임 대상", owner="claude")
    finally:
        conn.close()
    html = today.render_today_page("tok")
    assert f'action="/issues/{iid}/session"' in html
