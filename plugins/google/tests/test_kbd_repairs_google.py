"""관제소 마우스 없이 쓰기(이슈 #780) — 일정 시각과 삭제(spec 3e), google 플러그인 몫(판 G #1022).

`tests/test_kbd_repairs.py` 의 달력 절과 비서 일정 행(이사 커밋 3)을 옮겼다. 일정 상세의 시각 폼·삭제 폼과 그 POST(`/calendar/event/…`)
는 google 플러그인의 화면이다."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import calendar_page  # noqa: E402
import calsync  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


# ---- 일정 시각과 삭제(spec 3e) -------------------------------------------------



def _cal(owned=1, allday=0, start="2026-08-24T09:00:00+09:00",
         end="2026-08-24T10:00:00+09:00"):
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, {
        "id": "e1", "cal_id": "cal-1", "title": "회의", "start_at": start,
        "end_at": end, "allday": allday, "location": "", "body": "",
        "category": "", "issue_id": None, "owned": owned, "etag": ""})
    conn.close()


def _ev():
    c = tracker.connect()
    try:
        return dict(c.execute("SELECT start_at, end_at, deleted FROM cal_event WHERE id='e1'").fetchone())
    finally:
        c.close()


def test_move_day_from_to_builds_kst_iso():
    _cal()
    code, body, loc = calendar_page.handle_event_move(
        _f(id="e1", day="2026-08-25", **{"from": "13:00", "to": "14:30"}))
    assert (code, body, loc) == (200, "ok", "")
    assert _ev()["start_at"] == "2026-08-25T13:00:00+09:00"
    assert _ev()["end_at"] == "2026-08-25T14:30:00+09:00"


def test_move_rejects_reverse_foreign_and_allday():
    """네 가드(역전·형식·소유권·종일) 각각이 400 을 낼 때, 어느 가드가 냈는지
    (사유 문자열)와 행이 실제로 안 바뀌었는지까지 잰다(리뷰 Minor 3c) — 상태
    코드만 보면 다른 가드가 우연히 같은 400 을 냈어도 초록이 뜬다."""
    _cal()
    before = _ev()
    assert calendar_page.handle_event_move(
        _f(id="e1", day="2026-08-25", **{"from": "14:00", "to": "13:00"})) \
        == (400, "끝이 시작보다 이르다", "")
    assert _ev() == before

    assert calendar_page.handle_event_move(
        _f(id="e1", day="2026-8-25", **{"from": "13:00", "to": "14:00"})) \
        == (400, "시각 형식이 아니다", "")
    assert _ev() == before

    _cal(owned=0)
    before = _ev()
    assert calendar_page.handle_event_move(
        _f(id="e1", day="2026-08-25", **{"from": "13:00", "to": "14:00"})) \
        == (400, "옮길 수 없는 일정이다", "")
    assert _ev() == before

    _cal(allday=1, start="2026-08-24", end="2026-08-25")
    before = _ev()
    assert calendar_page.handle_event_move(
        _f(id="e1", day="2026-08-25", **{"from": "13:00", "to": "14:00"})) \
        == (400, "종일 일정은 시각으로 옮길 수 없다", "")
    assert _ev() == before
    assert calendar_page.handle_event_move(
        _f(id="e1", start="2026-08-25T13:00:00+09:00", end="2026-08-25T14:00:00+09:00")) \
        == (400, "종일 일정은 시각으로 옮길 수 없다", "")
    assert _ev() == before


def test_move_and_delete_back_is_folded_to_plan():
    _cal()
    code, _b, loc = calendar_page.handle_event_move(
        _f(id="e1", day="2026-08-25", back="/plan?view=week&off=1",
           **{"from": "13:00", "to": "14:00"}))
    assert (code, loc) == (200, "/plan?view=week&off=1")
    code, _b, loc = calendar_page.handle_event_move(
        _f(id="e1", day="2026-08-25", back="https://evil.example/",
           **{"from": "13:00", "to": "14:00"}))
    assert loc == "/plan"
    code, body, loc = calendar_page.handle_event_delete("e1", _f(back="/plan"))
    assert (code, loc) == (200, "/plan") and _ev()["deleted"] == 1


def test_delete_without_back_stays_plain_ok():
    _cal()
    assert calendar_page.handle_event_delete("e1", _f()) == (200, "ok", "")


def test_detail_page_form_only_for_my_same_day_timed_event():
    _cal()
    html = calendar_page.render_event_page("e1", "T", back="/plan?view=week")
    assert 'action="/calendar/event/move"' in html
    assert 'name="day" value="2026-08-24"' in html and 'name="from" value="09:00"' in html
    assert 'name="back" value="/plan?view=week"' in html and ">달력으로</a>" in html
    _cal(owned=0)
    assert 'action="/calendar/event/move"' not in calendar_page.render_event_page("e1", "T")
    _cal(allday=1, start="2026-08-24", end="2026-08-25")
    assert 'action="/calendar/event/move"' not in calendar_page.render_event_page("e1", "T")
    _cal(end="2026-08-25T10:00:00+09:00")                 # 여러 날(Review Focus 4)
    html = calendar_page.render_event_page("e1", "T")
    assert 'action="/calendar/event/move"' not in html and "여러 날에 걸친" in html
    # 안내는 막힌 길을 가리키지 않는다(판정 F-2) — 24시간 이상인 블록은 달력 끌기로도 저장이 400 이다
    assert '<p class="meta">여러 날에 걸친 일정은 여기서 시각을 못 바꾼다.</p>' in html


def test_plugin_calendar_post_honours_loc(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    _cal()
    with LiveConsole() as lc:
        code, where, _b = lc.post("/calendar/event/move",
                                  {"id": "e1", "day": "2026-08-25", "from": "13:00",
                                   "to": "14:00", "back": "/plan"}, token="T")
    assert (code, where) == (302, "/plan")


def test_render_event_page_rejects_javascript_back_scheme():
    """리뷰 Minor 3a — `ui.esc`는 HTML 특수문자만 이스케이프하고 URL 스킴은
    보지 않는다. `render_event_page` 첫 줄의 `back = _cal_back(back)`이 없으면
    `javascript:` 를 그대로 「달력으로」 href·숨은 back 칸에 실어 보낸다 —
    이 테스트가 그 한 줄을 고정한다."""
    _cal()
    html = calendar_page.render_event_page("e1", "T", back="javascript:alert(1)")
    assert "javascript:" not in html
    assert '<p><a href="/plan">달력으로</a></p>' in html
    assert html.count('name="back" value="/plan"') == 2  # 시각 폼 + 삭제 폼


@pytest.mark.parametrize("raw", [
    "https://evil.example/",
    "//evil.example",
    "/planx",
    "/plan\r\nX: y",
    "/calendar?view=week",              # 옛 달력 주소는 판 3 부터 받지 않는다 — 일정 화면으로 접힌다
])
def test_cal_back_rejects_open_redirect_and_header_injection(raw):
    """리뷰 Minor 3b — 열린 리다이렉트(`https://…`·`//…`), fullmatch 우회
    시도(`/planx`), Location 헤더 injection(`\\r\\n`), 옛 `/calendar` 다섯 다 `/plan`으로
    접힌다. `//evil.example`은 `urlparse`가 host로 읽지만 `_cal_back`은 문자
    그대로 비교하므로 프로토콜-상대 URL도 그대로 걸린다."""
    assert calendar_page._cal_back(raw) == "/plan"


# ---- 비서 일정 행(판 G 이사 커밋 3) -------------------------------------------

def test_assist_schedule_rows_take_row_focus_but_mail_rows_do_not_need_it():
    import assist
    rows = [{"when": "2026-09-29 10:00 ~ 11:00", "title": "회의", "place": "", "id": "e1"},
            {"when": "2026-09-29 종일", "title": "휴가", "place": "", "id": ""}]
    html = assist._calendar_rows_with_delete(rows, "T")
    # 이슈 #2308 — 행 자체가 j/k 항목이다(`data-nav-item`, keys.js 가 행에 포커스를 준다). 행 안에 보이는 링크는 없다 —
    # 「달력에서 열기」는 숨은 판 줄이다
    assert html.count('<div class="rp-row rp-2" data-nav-item data-key="cal-') == 2
    import re
    assert 'href=' not in re.sub(r'<div class="rp-acts" hidden>.*?</div>(?=</div>)', "", html)
    mail = assist._mail_rows([{"uid": "7", "subject": "제목", "frm": "a@b", "when": ""}], {}, "T")
    assert 'tabindex' not in mail and '<a href="/assist/mail/7">' in mail   # 제목 링크는 그대로
