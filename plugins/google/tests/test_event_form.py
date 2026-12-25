"""일정 만들기 폼 개편(2026-08-14) — date/time picker 값을 서버가 gcal 계약
문자열로 조합한다. '시각을 비우면 종일'(gcal 은 시각 없는 --start 를 --allday
없이 strptime 에서 거부한다, 실측)이 핵심 규칙."""
import os
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다
import assist
import cache


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def test_compose_date_and_times():
    argv = assist.build_event_argv(_f(title="회의", date="2026-08-20",
                                      time_start="14:00", time_end="15:30"))
    s = argv.index("--start")
    assert argv[s + 1] == "2026-08-20 14:00"
    e = argv.index("--end")
    assert argv[e + 1] == "2026-08-20 15:30"
    assert "--allday" not in argv


def test_compose_no_end_time():
    argv = assist.build_event_argv(_f(title="회의", date="2026-08-20",
                                      time_start="14:00"))
    assert "--end" not in argv


def test_empty_time_means_allday():
    argv = assist.build_event_argv(_f(title="휴가", date="2026-08-21"))
    assert argv[argv.index("--start") + 1] == "2026-08-21"
    assert "--allday" in argv


def test_allday_checkbox_ignores_times():
    argv = assist.build_event_argv(_f(title="휴가", date="2026-08-21",
                                      time_start="14:00", time_end="15:00",
                                      allday="1"))
    assert argv[argv.index("--start") + 1] == "2026-08-21"
    assert "--allday" in argv and "--end" not in argv


def test_legacy_free_text_start_still_honored():
    """옛 자유 텍스트 폼(북마크·테스트 잔재)의 start/end 키는 조합 없이 통과 —
    하위 호환을 끊으면 옛 폼 제출이 조용히 None(무동작)이 된다."""
    argv = assist.build_event_argv(_f(title="회의", start="2026-08-20 14:00",
                                      end="2026-08-20 15:00"))
    assert argv[argv.index("--start") + 1] == "2026-08-20 14:00"
    assert argv[argv.index("--end") + 1] == "2026-08-20 15:00"


def test_missing_title_or_date_returns_none():
    assert assist.build_event_argv(_f(date="2026-08-20")) is None
    assert assist.build_event_argv(_f(title="회의")) is None


def test_event_form_uses_pickers_with_today_default():
    html = assist._event_form("TOK")   # 옛 따로 선 카드의 폼 — #2348 판단 62 로 「일정 추가」 끝 줄의 판 안에 선다
    assert 'type="date"' in html and 'type="time"' in html
    assert 'name="date" value="' in html     # 서버가 오늘 날짜를 프리필
    assert 'placeholder="시작 2026' not in html   # 옛 자유 텍스트 입력은 없다


def test_handle_event_invalidates_calendar_caches(monkeypatch):
    """생성 성공·실패 모두 캘린더 캐시를 비운다 — 타임아웃 실패 뒤에도 구글엔
    이미 들어갔을 수 있어, 캐시가 남으면 '새로고침해 확인해라' 지시 자체가
    TTL 동안 무력화된다."""
    cache.save(assist.CAL3_FRAG, [{"t": 1}])
    monkeypatch.setattr(assist, "_run", lambda argv: "ok")
    assist.handle_event(_f(title="회의", date="2026-08-20", time_start="14:00",
                           token="t"))
    assert cache.load(assist.CAL3_FRAG) is None


def test_handle_event_failure_also_invalidates(monkeypatch):
    cache.save(assist.CAL3_FRAG, [{"t": 1}])
    monkeypatch.setattr(assist, "_run", lambda argv: (_ for _ in ()).throw(
        RuntimeError("timeout")))
    code, body, loc = assist.handle_event(
        _f(title="회의", date="2026-08-20", time_start="14:00", token="t"))
    assert "확정하지 못했다" in body
    assert cache.load(assist.CAL3_FRAG) is None


def test_handle_event_delete_invalidates(monkeypatch):
    cache.save(assist.CAL3_FRAG, [{"t": 1}])
    monkeypatch.setattr(assist, "_run", lambda argv: "ok")
    assist.handle_event_delete({"id": ["e1"], "token": ["t"]})
    assert cache.load(assist.CAL3_FRAG) is None


def test_blank_title_is_refused_on_the_spot():
    """돌려보내면 저장된 것처럼 보이고, 쓰던 글도 받아진 것으로 읽혀 지워진다(이슈 #20683)."""
    code, body, loc = assist.handle_event(_f(title="  ", date="2026-08-20", location="사무실"))
    assert code == 200 and loc == "" and "일정을 만들지 않았다" in body


def test_event_form_keeps_what_was_typed_and_wants_a_title():
    html = assist._event_form("tok")
    assert 'data-draft="event"' in html
    assert '<input type="text" name="title" placeholder="일정 제목" required>' in html
    assert 'data-draft="inbox"' in assist._memo_card("tok")
