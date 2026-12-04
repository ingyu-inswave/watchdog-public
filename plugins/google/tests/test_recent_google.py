"""오늘 화면 관제 카드와 처리 목록의 이음매(이슈 #477·#770) — 옛 `tests/test_recent.py` 의 홈 카드 몫.

도우미는 판 G 가 핵심 `recent` 로 올렸고, 홈의 관제 카드(`today.render_sessions_fragment`)는 google 플러그인과
함께 왔다(이사 커밋 3). 카드가 「최근 끝남」 줄로 만든 순 「처리된 순」(옛 `/recent`, #2348 판 2)에 나가고 공용
도우미로 그린 행 꼴이 바뀌지 않았는지를 여기서 잰다."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import today as today_mod  # noqa: E402
import tracker  # noqa: E402


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    yield c
    c.close()


def _agent(bg, state, name="", started=""):
    return {"id": bg, "state": state, "name": name or bg, "startedAt": started}


def test_today_card_links_to_the_full_screen(conn):
    """오늘 화면 관제 카드의 「최근 끝남」 절이 전체 보기로 나간다."""
    i = tracker.create(conn, "끝난 일", size="M")
    tracker.update(conn, i, state="done")             # close 이벤트
    html = today_mod.render_sessions_fragment({})
    assert "최근 끝남" in html
    # 이슈 #558 로 이 절은 행 없이 한 줄이 됐다 — 링크는 그 줄 안에 있다.
    head = html[html.index("최근 끝남"):]
    assert 'href="/issues?view=made&amp;order=done"' in head[:head.index("</p>")]


def test_today_card_keeps_its_other_sections_linkless(conn):
    """카드를 재구성하지 않았다 — 앞 두 절은 링크가 없다(지금 도는 세션이라
    잘릴 꼬리가 없다)."""
    i = tracker.create(conn, "막힌 일", size="M")
    tracker.add_session(conn, i, "i1x1", bg_id="aaaa1111")
    agents = {"aaaa1111": {"id": "aaaa1111", "state": "working", "name": "i1x1"}}
    html = today_mod.render_sessions_fragment(agents)
    # 이슈 #558: blocked 절은 「나를 기다리는 것」으로 갔고, 남은 「돌고 있음」
    # 절은 여전히 링크가 없다(지금 도는 세션이라 잘릴 꼬리가 없다).
    assert "돌고 있음" in html and 'href="/issues?view=made&amp;order=done"' not in html


def test_home_card_rows_are_unchanged_by_the_shared_helper(conn):
    """관제 카드의 「돌고 있음」 행은 공용 함수로 옮기기 전과 같은 꼴이다 —
    이슈 링크 + `bg · N대째`."""
    root = tracker.create(conn, "뿌리", size="M")
    child = tracker.create(conn, "후속", size="M", parent_id=root)
    tracker.add_session(conn, child, "c", bg_id="aaaa1111")
    html = today_mod.render_sessions_fragment(
        {"aaaa1111": _agent("aaaa1111", "working")})
    assert f'<a href="/issues/{child}">#{child} 후속</a>' in html
    assert "aaaa1111 · 2대째" in html
