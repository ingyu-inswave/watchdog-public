"""#712 태스크 B 화면 — 보관 지정·해제, 보관함, 「돌아옴」 표식.

백엔드(컬럼·필터·멈춤 시계)는 `test_archive.py` 가 잰다. 이 파일이 재는 것은
**사람이 닿는 자리**다: 한 번 눌러 보관되나, 기한을 잘못 주면 조용히
성공처럼 보이나, 끝난 것에는 안 서나. 꺼내는 길(상세)은 `test_issue_absorb_20619.py`, 보관 중인 행의 그날 글은
`test_made_view.py` 가 잰다(이슈 #20619).
"""
import datetime as _dt

import console
import flow_view
import issues
import rowacts
import tracker


def _mk(conn, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, kw.pop("title", "이슈"),
                              size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def _day(n):
    return (_dt.date.today() + _dt.timedelta(days=n)).isoformat()


def _line(conn, iid):
    """작업 판의 「보관」 줄(`flow_view._archive_line`) — 목록에서 보관하고 푸는 자리(이슈 #20619 전에는 상태별 ⋯)."""
    return flow_view._archive_line(iid, dict(tracker.get(conn, iid)), "tok", "")


# ── 한 번 눌러 끝난다 ────────────────────────────────────────────

def test_menu_offers_archive_with_default_deadline(conn):
    """기본 기한이 미리 골라져 있어야 한 번 눌러 끝난다. 비어 있으면 사람이
    날짜를 매번 생각해야 하고, 그 마찰이 곧 "그냥 안 함" 으로 새는 길이 된다."""
    iid = _mk(conn)
    m = _line(conn, iid)
    assert f'action="/issues/{iid}/archive"' in m
    assert f'value="{_day(tracker.ARCHIVE_DEFAULT_DAYS)}" selected' in m
    assert "보관" in m


def test_archive_field_says_what_the_date_means(conn):
    """날짜 상자 하나만 두었더니 그 값이 마감인지 시작일인지 안 읽혔다
    (사용자 피드백 2026-09-21). 고를 값은 **기간과 날짜를 같이** 보여 준다 — 사람이 정하는 것은 「얼마나 뒤」다."""
    iid = _mk(conn)
    m = _line(conn, iid)
    assert '<select name="until"' in m
    assert 'type="date"' not in m          # 맨 날짜 상자로 되돌리지 마라
    assert "1주 뒤 ·" in m and "1달 뒤 ·" in m
    # 기본값이 후보에 없어도 골라져 있어야 한다 — 상수를 바꿨는데 화면이
    # 그 값을 못 고르면 「한 번 눌러 끝난다」가 깨진다.
    assert m.count(" selected") == 1


def test_archive_options_always_contain_the_default(conn, monkeypatch):
    monkeypatch.setattr(tracker, "ARCHIVE_DEFAULT_DAYS", 45)
    iid = _mk(conn)
    m = _line(conn, iid)
    assert f'value="{_day(45)}" selected' in m
    assert "45일 뒤 ·" in m


def test_done_row_has_no_archive():
    """끝난 일은 보관할 것이 없다 — 작업 판에도 맡길 거리 ⋯ 「나중에」에도 안 선다."""
    from test_flow_page import _issue, _rows
    (done,) = _rows([_issue(1, state="done", end_kind="완료", done_at=_dt.datetime.now().isoformat(timespec="seconds"))])
    assert "archive" not in [k for k, _h in flow_view.panel_lines(done, token="T")]
    (live,) = _rows([_issue(2)])
    assert "archive" in [k for k, _h in flow_view.panel_lines(live, token="T")]       # 반대 면
    assert "later" not in rowacts.keys("delegate", closed=True) and "later" in rowacts.keys("delegate")


# ── 핸들러 ───────────────────────────────────────────────────────

def test_handle_archive_rejects_today_and_past(conn):
    """오늘로 잡으면 가시성 규칙(`archived_until > 오늘`)상 보관한 순간 이미
    돌아온 것이 된다 — 사람은 치웠다고 믿는데 화면엔 그대로다. 조용한 성공은
    거짓 기억을 남기므로 400 으로 낸다."""
    iid = _mk(conn)
    conn.close()
    for bad in (_day(0), _day(-1), "", "내일", "2026-13-40"):
        code, body, loc = issues.handle_archive(iid, {"until": [bad],
                                                      "back": ["/issues"]})
        assert code == 400, bad
        assert loc == "", bad
    c2 = tracker.connect()
    assert (tracker.get(c2, iid).get("archived_until") or "") == ""
    c2.close()


def test_handle_archive_and_unarchive_round_trip(conn):
    iid = _mk(conn)
    conn.close()
    code, _, loc = issues.handle_archive(iid, {"until": [_day(30)],
                                               "back": ["/issues"]})
    assert code == 200 and loc == "/issues"
    c2 = tracker.connect()
    assert tracker.get(c2, iid)["archived_until"] == _day(30)
    c2.close()
    code, _, loc = issues.handle_unarchive(iid, {"back": ["/issues"]})
    assert code == 200 and loc == "/issues"
    c3 = tracker.connect()
    assert (tracker.get(c3, iid).get("archived_until") or "") == ""
    c3.close()


def test_handle_archive_missing_issue_is_404(conn):
    conn.close()
    code, _, _ = issues.handle_archive(99999, {"until": [_day(30)],
                                               "back": ["/issues"]})
    assert code == 404


# ── 라우팅 trip-wire ─────────────────────────────────────────────

def test_archive_routes_have_explicit_elif_before_fallback():
    """배선이 빠지면 `/issues/<id>/archive` 가 else(handle_update)로 새어
    제목·본문·상태를 **빈 값으로 덮는다** — 보관 폼엔 그 키들이 없다.
    이슈 #35 spec 이 못 박은 trip-wire 와 같은 자리다."""
    # 이슈 #737 — 소스 글자 대신 동작 표를 실제로 지나가 잰다.
    from helpers import issue_action_dispatch
    for action, fn in (("archive", "handle_archive"),
                       ("unarchive", "handle_unarchive")):
        assert issue_action_dispatch(action) == [fn], action
        assert console.parse_issue_path(f"/issues/7/{action}") == (7, action)


def test_unarchive_on_never_archived_is_a_no_op(conn):
    """보관된 적 없는 이슈에 부르면 아무것도 안 한다 — 무해해 보이지만
    아니다. 그냥 통과시키면 「보관 해제」 로그가 한 줄 붙고, 그 줄이 멈춤
    시계를 0 으로 되돌려 **아무것도 안 바뀌었는데** "손 안 댄 지 오래"라는
    사실이 지워진다(멈춤 문턱이 그 이슈를 영영 못 잡는다)."""
    iid = _mk(conn)
    before = len(tracker.logs(conn, iid))
    assert tracker.unarchive(conn, iid) is False
    assert len(tracker.logs(conn, iid)) == before
