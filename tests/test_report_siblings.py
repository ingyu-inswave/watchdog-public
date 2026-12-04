"""리포트 열람 바 아래의 「같은 이슈 다른 리포트」 안내 그물.

한 이슈에 리포트가 여럿인데 직접 링크(알림·닫기 문구·검색)로 하나를 열면 앞선 리포트나
더 새 리포트를 모르고 지나갔다. 바 아래 안내가 위치(k/n)·이전/다음·전체 목록을 주고,
더 새 리포트가 있으면 강조 줄을 먼저 세우는지 잰다."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import issue_report       # noqa: E402
import issue_report_view       # noqa: E402
import tracker            # noqa: E402


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(issue_report, "REPORTS_DIR", str(tmp_path / "reports"))
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _set_created(conn, rid, at):
    conn.execute("UPDATE issue_report SET created=? WHERE id=?", (at, rid))
    conn.commit()


def _three(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rids = [issue_report.save(conn, iid, f"리포트 {i}", b"<html><body>R</body></html>")
            for i in (1, 2, 3)]
    for rid, at in zip(rids, ("2026-12-01T10:00:00", "2026-12-02T10:00:00",
                              "2026-12-03T10:00:00")):
        _set_created(conn, rid, at)
    return iid, rids


def _view(conn, iid, rid):
    return issue_report_view.with_view_bar(conn, iid, rid,
                                      issue_report.read(conn, iid, rid)).decode("utf-8")


def test_single_report_bar_is_unchanged(conn):
    """리포트가 하나면 안내가 없다 — 바는 종전과 바이트 동일."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = issue_report.save(conn, iid, "회차", b"<html><body>X</body></html>")
    out = _view(conn, iid, rid)
    assert "data-report-nav" not in out and "data-report-newer" not in out
    bar = issue_report_view.view_bar(iid, "이슈", "회차")
    assert out == "<html><body>" + bar + "X</body></html>"


def test_oldest_report_warns_about_newer_and_links_latest(conn):
    iid, (r1, r2, r3) = _three(conn)
    out = _view(conn, iid, r1)
    assert 'data-report-newer="2"' in out
    assert "새 결과 리포트가 2건 있다" in out and "「리포트 3」" in out
    warn = out[out.index("data-report-newer"):out.index("data-report-nav")]
    assert f'/issues/{iid}/report/{r3}"' in warn and "최신 리포트 열기" in warn
    nav = out[out.index("data-report-nav"):]
    assert "결과 리포트 1/3" in nav
    assert "이전 리포트" not in nav
    assert f'/issues/{iid}/report/{r2}" style' in nav and "다음 리포트" in nav
    # 강조 줄이 위치 줄보다 먼저 — 여는 순간 첫눈에 걸려야 한다
    assert out.index("data-report-newer") < out.index("data-report-nav") < out.index("R</body>")


def test_middle_report_has_prev_and_next(conn):
    iid, (r1, r2, r3) = _three(conn)
    out = _view(conn, iid, r2)
    assert 'data-report-newer="1"' in out and "결과 리포트 2/3" in out
    nav = out[out.index("data-report-nav"):]
    prev_at, next_at = nav.index("◀ 이전 리포트"), nav.index("다음 리포트 ▶")
    assert f'/report/{r1}"' in nav[:prev_at] and f'/report/{r3}"' in nav[prev_at:next_at]


def test_latest_report_marks_latest_without_warning(conn):
    iid, (r1, r2, r3) = _three(conn)
    out = _view(conn, iid, r3)
    assert "data-report-newer" not in out
    nav = out[out.index("data-report-nav"):]
    assert "결과 리포트 3/3" in nav and "· 최신" in nav
    assert f'/report/{r2}" style' in nav and "다음 리포트" not in nav


def test_list_has_all_reports_newest_first_and_marks_current(conn):
    iid, (r1, r2, r3) = _three(conn)
    conn.execute("UPDATE issue_report SET verdict=? WHERE id=?", ("첫 판정 <요약>", r1))
    conn.commit()
    out = _view(conn, iid, r2)
    ol = out[out.index("<ul"):out.index("</ul>")]
    assert "결과 리포트 3건 모두 보기" in out
    assert ol.index("3. 리포트 3") < ol.index("2. 리포트 2") < ol.index("1. 리포트 1")
    assert "(지금 보는 리포트)" in ol and f'/report/{r2}"' not in ol     # 지금 것은 링크가 아니다
    assert f'/report/{r1}"' in ol and f'/report/{r3}"' in ol
    assert "첫 판정 &lt;요약&gt;" in ol                                 # 판정 한 줄, escape


def test_rounds_follow_timeline_boundaries(conn):
    """회차 번호는 이슈 상세 타임라인과 같은 경계 — 회차 시작 이후 리포트가 그 회차."""
    iid, (r1, r2, r3) = _three(conn)
    for at in ("2026-12-01T09:00:00", "2026-12-02T09:00:00"):
        tracker.add_session(conn, iid, "")
        sid = conn.execute("SELECT MAX(id) FROM issue_session").fetchone()[0]
        conn.execute("UPDATE issue_session SET created=? WHERE id=?", (at, sid))
    conn.commit()
    reports = tracker.reports_for(conn, iid)
    assert issue_report_view.report_rounds(conn, iid, reports) == {r1: 1, r2: 2, r3: 2}
    out = _view(conn, iid, r1)
    assert "1. 1회차 · 리포트 1" in out and "3. 2회차 · 리포트 3" in out


def test_nav_is_inline_style_only(conn):
    """바와 같은 CSP 제약 — style 속성만, class·script 없음, 꺾쇠 짝."""
    iid, (r1, r2, r3) = _three(conn)
    nav = issue_report_view.sibling_nav(iid, r2, tracker.reports_for(conn, iid))
    assert nav and "<script" not in nav and 'class="' not in nav
    assert nav.count("<") == nav.count(">")


def test_titles_are_escaped(conn):
    iid = tracker.create(conn, "이슈", size="M")
    a = issue_report.save(conn, iid, "<b>앞</b>", b"<html><body>A</body></html>")
    b = issue_report.save(conn, iid, "뒤 & <i>", b"<html><body>B</body></html>")
    nav = issue_report_view.sibling_nav(iid, a, tracker.reports_for(conn, iid))
    assert "<b>앞</b>" not in nav and "&lt;b&gt;앞" in nav
    assert "뒤 &amp; &lt;i&gt;" in nav
    assert not re.search(r"<i>", nav)
    assert issue_report_view.sibling_nav(iid, b + 999, tracker.reports_for(conn, iid)) == ""
