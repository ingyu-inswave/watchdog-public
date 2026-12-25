"""이슈 상세 정보 면의 배치 틀(이슈 #20621 판 3 작업 1, 결정 3·7·18·19) — 서버는 DOM 을 한 차례로만 그리고 칸 수는 CSS 가 내용 폭으로
고른다. 폭마다의 자리는 진짜 브라우저로 tests/test_issue_layout_js.py 가 잰다."""
import re

import pytest

import commits
import decisions
import flow
import flow_view
import issues
import tracker
import ui

AREAS = ('<div class="ig-top">', '<div class="ig-rep">', '<div class="ig-log">', '<div class="ig-body">')
SIDE = '<aside class="id-side"'


@pytest.fixture(autouse=True)
def _no_commits(monkeypatch):
    monkeypatch.setattr(commits, "discover", lambda iid: ([], ""))


def _issue(*, decision=False, report=False):
    conn = tracker.connect()
    iid = tracker.create(conn, "배치를 재는 이슈", size="M", body="첫 줄\n\n둘째 줄", src=("web", "시험"))
    if decision:
        tracker.add_decision(conn, iid, title="무엇으로 할까", body="둘 가운데 고른다", options=("가", "나"))
    if report:
        tracker.add_report(conn, iid, "결과", 10)
    conn.commit()
    conn.close()
    return iid


def _page(iid, **kw):
    code, html = issues.render_issue_detail("T", iid, agents={}, **kw)
    assert code == 200
    return html


def _at(html, *marks):
    for m in marks:
        assert html.count(m) == 1, m
    return [html.index(m) for m in marks]


def test_dom_order_one_for_all_widths():
    """네 자리는 비어도 늘 있고 차례는 답할 결정, 리포트, 기록, 본문, 옆 칸 하나다."""
    for iid in (_issue(), _issue(decision=True, report=True)):
        html = _page(iid)
        at = _at(html, f'<div class="id-wrap" data-foldmem="issue/{iid}"><div class="id-grid"><div class="id-main">', *AREAS, SIDE)
        assert at == sorted(at), at
    top, rep, log, body, side = _at(html, *AREAS, SIDE)
    assert top < html.index('id="idec"') < rep < html.index("issue-docs", rep) < log < html.index('class="card isec tlsec"') < body
    assert body < html.index('class="card bodycard"') < side


def test_body_before_log_when_waiting_or_editing(monkeypatch):
    iid = _issue(report=True)
    order = [AREAS[0], AREAS[1], AREAS[3], AREAS[2], SIDE]
    at = _at(_page(iid, edit=True), *order)
    assert at == sorted(at), at
    monkeypatch.setattr(issues, "_recv_of", lambda conn, row: ("screen", "alice", True))
    at = _at(_page(iid), *order)
    assert at == sorted(at), at


def test_decision_title_only_on_detail():
    """이 면은 「답할 결정」, 흐름의 동작 판은 옛 이름이다. 스크립트와 앵커가 읽는 이름은 그대로다."""
    iid = _issue(decision=True)
    html = _page(iid)
    assert re.search(r'<div class="card dz" id="idec" data-dec-open data-iid="\d+" data-grace="\d+" data-wait="\d" aria-label="답할 결정">'
                     r'<div class="card-head"><span class="card-title">답할 결정</span><span class="pill warn">1</span>', html)
    assert '<span class="card-title">결정 대기</span>' not in html
    panel = issues.decision_card("T", iid, "/issues", keep=(("back", flow.BACK),), anchor=False)
    assert '<span class="card-title">결정 대기</span>' in panel and '<span class="card-title">답할 결정</span>' not in panel


def test_colcap_only_on_this_face():
    """폭 상한은 `.id-wrap` 을 body 직계로 둔 화면에서만 풀리고, 그 규칙은 이 면만 싣는다."""
    own = str(ui.IDINFO_CSS)
    assert re.search(r"@media \(min-width:1180px\)\{\s*body:has\(>\.id-wrap\)\{--colcap:2240px\}", own)
    assert "id-wrap" not in str(ui.CSS)
    assert own in _page(_issue())
    assert "id-wrap" not in str(flow_view.render_page("T"))
    assert "id-wrap" not in str(decisions.render_page("T", {"f": ["all"]}))
