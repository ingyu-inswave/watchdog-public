"""#2348 판 2 Task 5 — 비서를 판단 62·63·32 에 맞춘다(빠진 몫만).

- 판단 62: 「다가오는 일정」 절의 끝 줄 「일정 추가」 → 판 안에 옛 일정 만들기 폼. 따로 선 카드는 걷는다.
- 판단 63: 메일 판에 「Gmail 에서 열기」 줄. 「본문 앞 20줄」은 이 판에서 넣지 않는다(본문 조회가 곧 읽음 처리).
- 판단 32: 비서의 당겨서 새로고침은 `?fresh=1` 로 다시 받는다(`data-ptr-go`).

날짜는 오늘에서 센다 — 픽스처에 절대 날짜를 두지 않는다."""
import datetime

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다
import pytest

import assist
import tracker


@pytest.fixture(autouse=True)
def _tmp_db(tmp_path, monkeypatch):
    """라이브 ~/.watchdog/tracker.db 를 절대 건드리지 않는다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))


def _day(off):
    return (datetime.date.fromisoformat(tracker.today_str()) + datetime.timedelta(days=off)).isoformat()


def _boom():
    raise RuntimeError("gcal 시간 초과")


def test_add_row_is_last_row_of_upcoming(monkeypatch):
    monkeypatch.setattr(assist, "fetch_calendar",
                        lambda: [{"id": "e1", "title": "회의", "when": f"{_day(1)} 10:00 ~ 11:00"}])
    html = assist.render_cal_fragment("tok")
    assert html.rindex('data-key="cal-add"') > html.index('data-key="cal-e1"')
    assert 'action="/assist/event"' in html and ">추가</button>" in html and "data-rp-keep" in html
    # 끝 줄은 같은 목록(`rp-list`) 안의 행이다 — 목록 밖 카드가 아니다
    lst = html[html.index('<div class="rp-list">'):]
    assert lst.index('data-key="cal-e1"') < lst.index('data-key="cal-add"')
    # 판으로 복제된 폼도 폰 폭 날짜 줄 규칙(`.formrow.evwhen`)을 단다
    assert '<div class="formrow evwhen">' in html


def test_add_row_when_no_events(monkeypatch):
    """일정 0건이면 「일정이 없다.」 다음 목록에 그 행과, 그 아래 「지난번 이야기」의 기록으로 가는 행(이슈 #20789)."""
    monkeypatch.setattr(assist, "fetch_calendar", lambda: [])
    html = assist.render_cal_fragment("tok")
    assert html.index("일정이 없다.") < html.index('<div class="rp-list">') < html.index('data-key="cal-add"') < html.index('data-key="cal-meet"')
    assert html.count('class="rp-row') == 2


def test_add_row_survives_calendar_failure(monkeypatch):
    monkeypatch.setattr(assist, "fetch_calendar", _boom)
    html = assist.render_cal_fragment("tok")
    assert "gcal 시간 초과" in html and 'data-key="cal-add"' in html
    assert "일정을 못 가져왔다" in html


def test_add_row_survives_calendar_failure_through_the_fragment_route(monkeypatch):
    """등록된 `/fragment/assist-cal` 페이지 함수(`gscreens.frag_tok`)를 거쳐도 같은 얼굴이다 — 일반 경고 카드로 떨어지지 않는다."""
    monkeypatch.setattr(assist, "fetch_calendar", _boom)
    code, html = ghelpers.fragment("assist-cal", token="tok")
    assert code == 200 and 'data-key="cal-add"' in html and "일정을 못 가져왔다" in html


def test_empty_panel_enter_creates_nothing():
    # 판 Enter 가 원래(빈) 폼을 눌러도 일정이 안 생긴다 — 제목 없는 폼은 argv 가 없다
    assert assist.build_event_argv({"date": [_day(1)]}) is None


def test_add_row_shape():
    html = assist._event_add_row("tok")
    assert "일정 추가" in html and "시각을 비우면 종일" in html
    assert 'class="rp-p" data-rp-primary' in html            # 폼 전체가 판 맨 아래 주 동작 칸이다
    assert html.count("<form") == 1 and 'class="btn wide">추가</button>' in html


def test_assist_page_has_no_separate_event_card():
    html = assist.render_assist_page("tok")
    assert "일정 만들기" not in html and 'data-ptr-go="/assist?fresh=1"' in html
    # 폰 폭 날짜 줄 규칙은 화면에 남는다(조각이 늦게 와도 판 복제본까지 먹는다)
    assert ".formrow.evwhen{flex-wrap:wrap}" in html


def test_assist_page_section_order():
    html = assist.render_assist_page("tok")
    order = [html.index('data-frag="/fragment/assist-cal"'), html.index('data-frag="/fragment/assist-mail"'),
             html.index('data-frag="/fragment/assist-chat"'), html.index('action="/inbox/new"')]
    assert order == sorted(order)


def test_ptr_go_carries_base_prefix(monkeypatch):
    import config
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    html = assist.render_assist_page("tok")
    assert 'data-ptr-go="/watchdog/assist?fresh=1"' in html


def test_mail_panel_has_gmail_line():
    rows = [{"uid": "7", "msgid": "<a@b>", "subject": "s", "frm": "f", "when": "Fri, 4 Dec 2026 10:00:00 +0900",
             "unread": False}]
    html = assist._mail_rows(rows, {}, "tok")
    assert "Gmail 에서 열기" in html and "rfc822msgid" in html and 'target="_blank"' in html
    assert "메일 열기" in html and "이슈로 만들기" in html
    # 줄 순서: 「메일 열기」 → 「Gmail 에서 열기」, 주 단추는 그 뒤
    assert html.index("메일 열기") < html.index("Gmail 에서 열기") < html.index("이슈로 만들기")
    assert 'rel="noopener"' in html


def test_mail_panel_without_msgid_has_no_gmail_line():
    rows = [{"uid": "7", "msgid": "", "subject": "s", "frm": "f", "when": "x", "unread": False}]
    assert "Gmail 에서 열기" not in assist._mail_rows(rows, {}, "tok")


def test_mail_panel_has_no_body_preview():
    """판단 63 의 「본문 앞 20줄」은 이 판에서 넣지 않는다 — 판을 그릴 때 본문을 받으면 목록의 메일이 모두 읽음이 된다."""
    rows = [{"uid": "7", "msgid": "<a@b>", "subject": "s", "frm": "f", "when": "x", "unread": True}]
    html = assist._mail_rows(rows, {}, "tok")
    assert "/fragment/mail-body" not in html and "rp-info" not in html
