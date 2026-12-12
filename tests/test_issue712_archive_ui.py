"""#712 태스크 B 화면 — 보관 지정·해제, 보관함, 「돌아옴」 표식.

백엔드(컬럼·필터·멈춤 시계)는 `test_archive.py` 가 잰다. 이 파일이 재는 것은
**사람이 닿는 자리**다: 한 번 눌러 보관되나, 기한을 잘못 주면 조용히
성공처럼 보이나, 꺼내는 길이 있나, 돌아온 것이 왜 돌아왔는지 화면이 말하나.
"""
import datetime as _dt

import console
import issues
import tracker


def _mk(conn, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, kw.pop("title", "이슈"),
                              size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def _row(conn, iid):
    return [dict(tracker.get(conn, iid))]


def _menu(html, iid):
    """그 행의 ⋯ 메뉴 안쪽만 자른다."""
    i = html.index(f"#{iid} ")
    j = html.index('<div class="rmenu">', i) + len('<div class="rmenu">')
    return html[j:html.index("</details>", j)]


def _day(n):
    return (_dt.date.today() + _dt.timedelta(days=n)).isoformat()


# ── 한 번 눌러 끝난다 ────────────────────────────────────────────

def test_menu_offers_archive_with_default_deadline(conn):
    """기본 기한이 미리 골라져 있어야 한 번 눌러 끝난다. 비어 있으면 사람이
    날짜를 매번 생각해야 하고, 그 마찰이 곧 "그냥 안 함" 으로 새는 길이 된다."""
    iid = _mk(conn)
    m = _menu(issues.issue_rows(_row(conn, iid), "tok", "/issues"), iid)
    assert f'action="/issues/{iid}/archive"' in m
    assert f'value="{_day(tracker.ARCHIVE_DEFAULT_DAYS)}" selected' in m
    assert "보관" in m


def test_archive_field_says_what_the_date_means(conn):
    """날짜 상자 하나만 두었더니 그 값이 마감인지 시작일인지 안 읽혔다
    (사용자 피드백 2026-09-21). 라벨이 무엇인지 말하고, 고를 값은 **기간과
    날짜를 같이** 보여 준다 — 사람이 정하는 것은 「얼마나 뒤」다."""
    iid = _mk(conn)
    m = _menu(issues.issue_rows(_row(conn, iid), "tok", "/issues"), iid)
    assert '<span class="miarch-lab">돌아올 날</span>' in m
    assert '<select name="until">' in m
    assert 'type="date"' not in m          # 맨 날짜 상자로 되돌리지 마라
    assert "1주 뒤 ·" in m and "1달 뒤 ·" in m
    # 기본값이 후보에 없어도 골라져 있어야 한다 — 상수를 바꿨는데 화면이
    # 그 값을 못 고르면 「한 번 눌러 끝난다」가 깨진다.
    assert m.count(" selected") == 1


def test_archive_options_always_contain_the_default(conn, monkeypatch):
    monkeypatch.setattr(tracker, "ARCHIVE_DEFAULT_DAYS", 45)
    iid = _mk(conn)
    m = _menu(issues.issue_rows(_row(conn, iid), "tok", "/issues"), iid)
    assert f'value="{_day(45)}" selected' in m
    assert "45일 뒤 ·" in m


def test_done_row_has_no_archive(conn):
    """끝난 일은 보관할 것이 없다 — 판정 칸을 완료 행에서 뺀 것과 같은 판정."""
    iid = _mk(conn)
    tracker.update(conn, iid, state="done")
    m = _menu(issues.issue_rows(_row(conn, iid), "tok", "/issues"), iid)
    assert f'action="/issues/{iid}/archive"' not in m


def test_archived_row_offers_the_way_out(conn):
    """기한만이 유일한 출구면 보관은 되돌릴 수 없는 버림이 된다 —
    「나중에 꺼낼 수 있으면 좋겠다」가 원래 요구였다."""
    iid = _mk(conn)
    assert tracker.archive(conn, iid, _day(30))
    m = _menu(issues.issue_rows(_row(conn, iid), "tok", "/issues"), iid)
    assert f'action="/issues/{iid}/unarchive"' in m
    assert f'action="/issues/{iid}/archive"' not in m


# ── 화면이 왜 그런지 말한다 ──────────────────────────────────────

def test_pills_tell_archived_apart_from_returned(conn):
    """보관 중과 돌아옴은 **다른 사실**이라 다르게 서야 한다. 돌아온 것이
    왜 판정 큐에 다시 떴는지를 화면이 말하지 않으면, 사람은 그 물음을 매번
    다시 푼다."""
    # 제목에 표식 낱말을 쓰지 마라 — `html.index("돌아옴")` 이 알약이 아니라
    # 제목에 걸려 거짓 실패(그리고 반대 방향이면 거짓 통과)가 난다.
    keep = _mk(conn, title="치워둔판")
    back = _mk(conn, title="기한지난판")
    assert tracker.archive(conn, keep, _day(30))
    # 돌아온 상태는 기한을 지난 값으로 직접 만든다 — archive() 는 과거를
    # 안 받는다(그 거절 자체가 계약이라 여기서 우회하는 것이 맞다).
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?",
                 (_day(-3), back))
    conn.commit()
    html = issues.issue_rows(
        [dict(tracker.get(conn, keep)), dict(tracker.get(conn, back))],
        "tok", "/issues")
    # 보관 중은 그날 일어날 일을 말한다(이슈 #20147 규칙 바) — 「12-15(화) 대기로」 뒤에 ` · 보관`
    wd = "월화수목금토일"[_dt.date.fromisoformat(_day(30)).weekday()]
    assert 'class="pill idle"' in html and f"{_day(30)[5:]}({wd}) 대기로</span> · 보관" in html
    assert "돌아옴" in html
    # 「돌아옴」은 경고가 아니라 사실이다 — warn 은 「N일 멈춤」 몫이다.
    i = html.index("돌아옴")
    assert 'pill ok' in html[max(0, i - 80):i]


# ── 보관함 ───────────────────────────────────────────────────────

def test_archive_shelf_chip_exists(conn):
    chips = issues._filter_chips(conn, None, None, None, None)
    assert "보관함" in chips
    assert "archived=1" in chips


def test_shelf_view_shows_only_archived(conn):
    keep = _mk(conn, title="보관중")
    plain = _mk(conn, title="그냥열림")
    assert tracker.archive(conn, keep, _day(30))
    html = issues.render_issues_page("tok", archived=True)
    assert "보관중" in html
    assert "그냥열림" not in html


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


def test_shelf_chip_turns_off_the_all_chip(conn):
    """둘이 같이 켜지면 지금 보는 것이 전체인지 보관함인지 화면이 두 말을
    한다 — 보관함은 다른 화면이지 전체의 부분집합이 아니다."""
    on = issues._filter_chips(conn, None, None, None, None, archived=True)
    i_all = on.index("전체")
    assert 'class="chip on"' not in on[max(0, i_all - 120):i_all]
    # 꺼진 상태에선 「전체」가 켜져 있어야 한다(반대 방향 대조군).
    off = issues._filter_chips(conn, None, None, None, None)
    j = off.index("전체")
    assert 'class="chip on"' in off[max(0, j - 120):j]
