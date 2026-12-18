"""달력이 일정 화면(`/plan`)의 보기 셋(월·주·일)으로 선다(이슈 #2348 판 3, Task 3).

- 구글 플러그인이 `reg.view("/plan", …)` 셋을 등록한다.
- `render_view` 는 `ui.page` 로 감싸지 않은 본문이다 — #2308 조작 줄(앞·뒤·오늘·칸 크기·칩·범례)은 그대로, 나눔은 화면 머리 줄 몫.
- 옛 `render_page` 는 합친 일정 화면을 달력 보기로 여는 감쌈이다(시험의 입구).
"""
import re

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import calendar_page  # noqa: E402
import plugin_registry  # noqa: E402
from helpers import LiveConsole  # noqa: E402

TODAY = "2026-08-24"


def test_google_registers_three_views_on_plan():
    import console  # noqa: F401 — import 가 플러그인을 싣는다
    got = [(v.plugin, v.key, v.label) for v in plugin_registry.screen_views("/plan")]
    assert got == [("google", "month", "월"), ("google", "week", "주"), ("google", "day", "일")]


def test_render_view_is_a_body_with_the_2308_control_row():
    body = calendar_page.render_view("T", "week", {}, today=TODAY)
    assert "<html" not in body and '<div class="card calnav"' in body
    assert 'class="cseg"' not in body and "calsee" not in body and "다른 정본" not in body
    assert body.count('class="ob ib') == 2 + 1 + 2        # 앞·뒤 + 오늘(아이콘만, #20278) + 칸 크기 작게·크게(값 단추 `ob zv` 는 따로, #20279 판 2)


def _seg(html):
    """나눔 단추 줄만 — 셸 서브탭도 `aria-current` 를 달아(`ui._subchip`, `ui.py:1107`) 화면 전체로 세면 섞인다."""
    s = html[html.index('class="chips wf-seg"'):]
    return s[:s.index("</div>")]


def test_wrapper_is_the_plan_page_with_the_calendar_lit():
    html = calendar_page.render_page("T", view_raw="month", today=TODAY)
    assert "<title>" in html and "일정" in html.split("</title>")[0]
    assert re.findall(r'aria-current="page"><span class="msr" aria-hidden="true">check</span>([^<]+)<', _seg(html)) == ["월"]


def test_no_link_points_at_the_old_calendar_screen():
    # 본문만 잰다 — 셸(메뉴·드로어)의 옛 주소는 메뉴 골든과 `tests/test_menu_absorb.py` 가 잰다
    for view in calendar_page.VIEWS:
        body = calendar_page.render_view("T", view, {}, today=TODAY)
        assert not re.search(r'(?:href|action)="/calendar(?!/event/|/issue/new)', body), view
        assert "back=/calendar" not in body, view


def _issue_backs(body):
    """본문의 이슈 링크(`/issues/<번호>?back=…`)마다 상세가 받을 `back` 값(질의 해석 뒤)."""
    import html as htmlmod
    import urllib.parse
    return [urllib.parse.parse_qs(urllib.parse.urlsplit(htmlmod.unescape(h)).query).get("back", [""])[0]
            for h in re.findall(r'href="(/issues/\d+\?back=[^"]*)"', body)]


def test_issue_links_return_to_the_view_they_were_opened_from():
    """판 3 최종 리뷰 Important 1c — 달력 보기의 이슈 링크(칸 블록·롤오버·약속·트레이·폰 「일」 행)가 맨 `/plan` 으로
    돌아오면 기억이 간트인 사람은 「일」에서 이슈를 열고 돌아와 간트에 떨어진다. 지금 보기의 `back`(`view`·`off`·`src`)을
    싣는다 — 완료/재개 토글이 이미 쓰던 값이다."""
    import issues
    import tracker
    conn = tracker.connect()
    tracker.create(conn, "마감 있는 일", due="2026-08-24", size="M")
    tracker.create(conn, "약속 있는 일", promised="2026-08-24", size="M")
    tracker.create(conn, "밀린 일", due="2026-08-01", size="M")
    tracker.create(conn, "날짜 없는 일", size="M")
    conn.close()
    for view in calendar_page.VIEWS:
        for q, tail in (({"off": ["0"]}, ""), ({"off": ["0"], "src": ["issue"]}, "&src=issue")):
            body = calendar_page.render_view("T", view, q, today=TODAY)
            want = f"/plan?view={view}&off=0{tail}"
            backs = _issue_backs(body)
            assert len(backs) >= 3 and set(backs) == {want}, (view, q, set(backs))
            assert issues.safe_back(want) == want


def test_event_page_issue_link_returns_to_its_view():
    import tracker
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    import calsync
    calsync.upsert(conn, {
        "id": "e1", "cal_id": "cal-1", "title": "회의",
        "start_at": "2026-08-24T09:00:00+09:00", "end_at": "2026-08-24T10:00:00+09:00", "allday": 0,
        "location": "", "body": "", "category": "", "issue_id": 42, "owned": 1, "etag": ""})
    conn.close()
    html = calendar_page.render_event_page("e1", back="/plan?view=day&off=2&src=issue%2Cdone")
    assert _issue_backs(html) == ["/plan?view=day&off=2&src=issue%2Cdone"]
    assert _issue_backs(calendar_page.render_event_page("e1")) == ["/plan"]


def test_cal_back_takes_plan_only():
    assert calendar_page._cal_back("/plan?view=week&off=1") == "/plan?view=week&off=1"
    assert calendar_page._cal_back("/calendar?view=week") == "/plan"
    assert calendar_page._cal_back("//evil.example") == "/plan"


def test_assist_day_link_opens_the_plan_day_view():
    import assist
    import datetime
    assert assist._cal_day_href("2026-08-26 10:00 ~ 11:00", datetime.date(2026, 8, 24)) == "/plan?view=day&off=2"


def test_live_plan_week_view_has_the_calendar():
    with LiveConsole() as c:
        code, html = c.get("/plan?view=week&off=0")
    assert code == 200 and 'class="card calnav"' in html and 'data-seg="gantt"' in html
