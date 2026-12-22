"""이슈 상세의 결과 리포트 자리(이슈 #1297 → #1331).

#1081 이 카드를 빼고 리포트를 타임라인 사건으로만 남긴 뒤, 리포트 뒤에 사건이
여럿 붙은 이슈(#1290)에서 리포트가 「이전 기록」 접기 안에만 있었다.
리포트는 그 접기 밖, 본문 열에 서야 한다. #1331 부터 그 자리는 문서 칸이고, #2309 부터
그 칸의 머리가 「결과 리포트 N」이다."""
import issues
import timeline
import tracker


def _detail(iid):
    _code, html = issues.render_issue_detail("T", iid, agents={})
    return html


def test_report_card_stays_outside_timeline_fold():
    conn = tracker.connect()
    iid = tracker.create(conn, "리포트 뒤 기록이 많은 이슈", size="M")
    # 시각을 벌린다 — 같은 초면 순서가 RANK 로 정해져 리포트가 펴진 쪽에 설 수 있다.
    conn.execute("UPDATE issue SET created='2026-10-01T09:00:00' WHERE id=?", (iid,))
    for i in range(timeline.TL_OPEN + 1):
        tracker.add_log(conn, iid, f"리포트 앞 기록 {i}")
    conn.execute("UPDATE issue_log SET at='2026-10-01T09:01:00' WHERE issue_id=?", (iid,))
    tracker.add_report(conn, iid, "묻히면 안 되는 결과", 10)
    conn.execute("UPDATE issue_report SET created='2026-10-01T10:00:00' WHERE issue_id=?", (iid,))
    for i in range(timeline.TL_OPEN_WIDE):
        tracker.add_log(conn, iid, f"리포트 뒤 기록 {i}")
    conn.execute("UPDATE issue_log SET at='2026-10-01T11:00:00' WHERE issue_id=? "
                 "AND text LIKE '리포트 뒤%'", (iid,))
    conn.commit()
    conn.close()
    html = _detail(iid)
    assert '<details class="ifo tlmore"' in html, "전제: 타임라인의 앞선 기록이 접혀야 한다"
    fold = html[html.index('<details class="ifo tlmore"'):html.index("<!--/tlmore-->")]
    assert "묻히면 안 되는 결과" in fold, "전제: 타임라인의 리포트 줄은 접힌 쪽에 있다"
    outside = html.replace(fold, "")
    assert 'id="docs"' in outside and '결과 리포트</h2><span class="c">1</span>' in outside
    assert "묻히면 안 되는 결과" in outside


def test_report_card_in_main_column_not_side():
    """1000px 아래에서 사이드는 타임라인 밑으로 내려간다 — 카드는 본문 열에 둔다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "리포트 있는 이슈", size="M")
    tracker.add_report(conn, iid, "본문 열 리포트", 10)
    conn.close()
    html = _detail(iid)
    main = html[html.index('<div class="id-main">'):html.index('<aside class="id-side"')]
    assert 'id="docs"' in main and '결과 리포트</h2><span class="c">1</span>' in main


def test_no_report_no_card():
    conn = tracker.connect()
    iid = tracker.create(conn, "리포트 없는 이슈", size="M")
    conn.close()
    assert 'id="docs"' not in _detail(iid)
