"""#712 — 보관이 새는 자리 중 브리핑 「새로 생긴 미판정」(머지 전 리뷰 I4). 옛 `tests/test_issue712_leaks.py`
의 브리핑 몫을 판 G 이사 커밋 3 이 옮겼다 — 「목록에서 가린다」와 「보관한다」가 같은 말이 아니라는 것이 지키는
사실이다."""
import datetime as _dt

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import tracker  # noqa: E402


def _mk(conn, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, kw.pop("title", "이슈"),
                              size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def _day(n):
    return (_dt.date.today() + _dt.timedelta(days=n)).isoformat()


def test_briefing_new_untriaged_skips_archived(conn):
    """오늘 만들어 오늘 치운 이슈가 저녁 브리핑에 서면, 사람은 방금 치운
    것을 그날 저녁에 다시 읽는다."""
    import briefing
    keep = _mk(conn, title="오늘치움")
    live = _mk(conn, title="오늘새로")
    assert tracker.archive(conn, keep, _day(30))
    since = (_dt.date.today() - _dt.timedelta(days=1)).isoformat() + "T00:00:00"
    until = (_dt.date.today() + _dt.timedelta(days=1)).isoformat() + "T00:00:00"
    ids = [r["id"] for r in briefing._untriaged_new_rows(conn, since, until)]
    assert live in ids
    assert keep not in ids


def test_briefing_new_untriaged_uses_the_day_it_was_given(conn):
    """같은 계약 — `--day` 로 지난 날을 소급 생성할 때 이 절만 기준선이
    어긋나면 안 된다."""
    import briefing
    iid = _mk(conn, title="소급새이슈")
    assert tracker.archive(conn, iid, _day(5))
    since = _day(-1) + "T00:00:00"
    until = _day(1) + "T00:00:00"
    now_ids = [r["id"] for r in
               briefing._untriaged_new_rows(conn, since, until, _day(0))]
    later_ids = [r["id"] for r in
                 briefing._untriaged_new_rows(conn, since, until, _day(10))]
    assert iid not in now_ids
    assert iid in later_ids
