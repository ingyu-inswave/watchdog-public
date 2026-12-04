"""참조 링크 화면에 겹친 앵커가 없다 — 달력 두 화면, google 플러그인 몫(판 G #1022).

`tests/test_link_refs.py::test_linked_screens_have_no_nested_anchors` 의 `/calendar`·`/calendar/event`
두 갈래를 옮겼다. 일정 제목·본문의 `#N` 이 링크되는 자리를 채우고 화면을 그린다. 그물(정규식 둘)은
핵심 파일 것을 쓴다."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import calendar_page  # noqa: E402
import calsync  # noqa: E402
import test_link_refs as core  # noqa: E402
import tracker  # noqa: E402


def _seed():
    conn = tracker.connect()
    try:
        a = tracker.create(conn, "기준 이슈", size="M")
        b = tracker.create(conn, f"후속 #{a} 검토", size="M",
                           due=tracker.today_str(), promised=tracker.today_str())
        tracker.setting_set(conn, "cal.work_id", "cal-1")
        calsync.upsert(conn, {
            "id": "ev1", "cal_id": "cal-1", "title": f"#{a} 회의",
            "start_at": "2026-08-24T09:00:00+09:00",
            "end_at": "2026-08-24T10:00:00+09:00", "allday": 0,
            "location": "", "body": f"안건 #{b}", "category": "",
            "issue_id": None, "owned": 1, "etag": ""})
        conn.commit()
    finally:
        conn.close()


_SCREENS = {
    "/calendar": lambda: calendar_page.render_page("tok"),
    "/calendar/event": lambda: calendar_page.render_event_page("ev1", "tok"),
}


@pytest.mark.parametrize("path", ["/calendar", "/calendar/event"])
def test_linked_screens_have_no_nested_anchors(path):
    _seed()
    html = core._CODE_BLOCK_RE.sub("", _SCREENS[path]())
    assert core._NESTED_A_RE.search(html) is None
