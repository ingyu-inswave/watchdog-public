"""이슈 정보 면의 제안(이슈 #20056 판단 4·14·30·31·33) — 권장만 있는 결정도 「제안이 있는 결정」에 선다.

정본은 `specs/2026-12-07-answer-all-20056-mockups/decisions.md` 다. 결정 글은 `test_answers_20056.py` 의 지어낸 글을 쓴다."""
import pytest

import issues
import tracker
from test_answers_20056 import BUND, BUND_PART, BUND_TWO, DFLT, DFLT_REC, PLAIN, REC, _issue


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _card(conn, iid):
    return issues.decision_card("tok", iid, "/issues")


def _row(h, did):
    return h.split(f'id="d{did}"', 1)[1].split('<div class="row drow"', 1)[0].split('<div class="bulk">', 1)[0]


def test_info_recommendation_row_stands_with_suggestions(conn):
    iid, (dflt, rec, plain) = _issue(conn, DFLT, REC, PLAIN)
    h = _card(conn, iid)
    assert "제안이 있는 결정 2</h3>" in h and "직접 답할 결정 1</h3>" in h
    r = _row(h, rec)
    assert '<span class="dtag prop">제안</span> <span class="qs">1) 신발장 옆에 둔다</span>' in r
    # 답 아래 그 결과 전문(판단 31)
    assert '<p class="qres">문을 열 때 한 걸음 비켜서야 하지만 젖은 우산이 거실로 들어가지 않는다</p>' in r
    assert r.index('class="qres"') < r.index('<details class="more">')
    # 배경은 접지 않는다 — 기본값이 있는 결정은 지금처럼 접이 안이다
    assert r.index('<span class="lbl2">배경</span>') < r.index('<details class="more">') and 'class="bgd"' not in r
    assert '<form class="def"' in r and 'data-src="rec"' in r and 'name="opt" value="1"' in r
    assert "세션 권장" not in r and "권하는 이유: 물이 덜 튄다" in r and "why-out" not in r
    d = _row(h, dflt)
    assert 'data-src="rec"' not in d and "qres" not in d
    assert "세션이 제안을 남기지 않았다" in _row(h, plain) and "하나를 골라 답한다" in _row(h, plain)


def test_info_bulk_words_and_values(conn):
    iid, (dflt, rec, bund, plain) = _issue(conn, DFLT, REC, BUND, PLAIN)
    h = _card(conn, iid)
    bulk = h[h.index('<div class="bulk">'):h.index("직접 답할 결정 1</h3>")]
    assert ">제안대로 3건 보내기</button>" in bulk and "모두 제안대로" not in h
    assert "위에 보이는 답 3건이 나간다 · 10초 안에 되돌릴 수 있다" in bulk
    assert "의자 천</a>은 제안이 없어 빠진다" in bulk
    for v in (f"{dflt}:2", f"{rec}:1", f"{bund}:b"):
        assert f'value="{v}"' in bulk
    assert f'value="{plain}:' not in bulk


def test_info_full_bundle_has_picks_and_no_result_line(conn):
    iid, (bund,) = _issue(conn, BUND)
    r = _row(_card(conn, iid), bund)
    assert 'data-picks="0,1,0"' in r and "qres" not in r and "세션 권장" not in r
    assert r.count('<span class="dtag prop">제안</span>') == 4            # 요약 줄 하나와 물음 셋
    form = r[r.index('<form class="def"'):]
    form = form[:form.index("</form>")]
    assert [f'name="b{i}" value="{v}"' in form for i, v in enumerate((0, 1, 0))] == [True] * 3


def test_info_partial_bundle_stays_direct(conn):
    """문항 3·19 — 온전하지 않은 묶음은 직접 답할 결정이다. 권장 표는 「세션 권장」, 권장이 하나인 물음만 골라 둔다."""
    iid, (part, two) = _issue(conn, BUND_PART, BUND_TWO)
    h = _card(conn, iid)
    assert "bulkf" not in h and "직접 답할 결정 2</h3>" in h
    r = _row(h, part)
    assert "물음 2개 중 1개에만 세션 권장이 있다 — 나머지를 골라 답한다" in r
    assert '<span class="dtag rec">세션 권장</span>' in r and "dtag prop" not in r and "data-picks" not in r
    assert 'name="b0" value="0" checked' in r and r.count(" checked") == 1
    r2 = _row(h, two)
    assert 'name="b1" value="0" checked' in r2 and r2.count(" checked") == 1    # 권장이 둘인 물음은 비워 둔다


def test_info_default_beats_recommendation(conn):
    iid, (d,) = _issue(conn, DFLT_REC)
    r = _row(_card(conn, iid), d)
    assert '<span class="qs">2) 여섯 개</span>' in r and '<span class="dtag rec">세션 권장</span>' in r
    assert "세션 권장(1번)과 제안(2번)이 다르다" in r and "모두 제안대로" not in r


def test_info_status_quo_suggestion_has_no_result_line(conn):
    iid = tracker.create(conn, "현 상태 유지 제안", size="S")
    sq = tracker.STATUS_QUO_PREFIX + " — 아무것도 하지 않고 지금 있는 문패를 그대로 달아 둔 채 다음 계절까지 기다린다"
    tracker.add_decision(conn, iid, title="문패", body="", options=["바꾼다", sq], default_opt=2)
    h = _card(conn, iid)
    assert "제안이 있는 결정 1</h3>" in h and "qres" not in h


def test_timeline_says_suggestion_for_recommendation(conn):
    import timeline
    iid, (rec, plain) = _issue(conn, REC, PLAIN)
    h = timeline._dec_open(iid, dict(tracker.get_decision(conn, rec)), "", "")
    assert "답 대기 · 제안 1) 신발장 옆에 둔다" in h
    assert "답 대기 · 직접 답할 결정" in timeline._dec_open(iid, dict(tracker.get_decision(conn, plain)), "", "")
