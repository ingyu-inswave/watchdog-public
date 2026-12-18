"""이슈 목록 칸 낱말 넓히기의 화면(이슈 #20525 판 1 작업 4) — 내 글로 맞은 행 아래 한 줄(이스케이프·툴팁), 「내가 할 일」 탭 행에도 같은
줄, 목록 끝 층 「본문·대화·결정에서 맞은 이슈 n건」(목록에 선 행은 빼고 잘렸으면 `n건+`), 층만 선 0건은 0건 줄을 숨기고 색인을 못 읽으면
길잡이에 한 줄. 이름은 모두 지어낸 것이다."""
import datetime as dt
import re

import pytest

import flow_view as fv
import issues
import made_view as mv
import myreq_data as d
import tracker
import widefind
from helpers import index_docs, new_issue
from test_flow_page import _issue, _rows, _row_blocks
from test_mine_view import _mrows, _me, NOW as MINE_NOW

NOW = dt.datetime.now().replace(microsecond=0)
AT = (dt.datetime.now() - dt.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%S")
SAID = widefind.Said({"잘린다": frozenset({1})},
                     {1: (widefind.Msg("c1", '폰에서 <b>"칩"</b>이 잘린다!', AT, "chat"),)})
BODY = widefind.Body((widefind.BodyRow(7, "본문 이슈", "완료", "report", "…잘린다 결론…", "/issues/7"),
                      widefind.BodyRow(1, "겹친 이슈", "열림", "issue", "…", "/issues/1")), False, "ok")


def _turn(q, **kw):
    rows = _rows([_issue(1, title="필터 칸"), _issue(2, title="머지 큐 손보기")])
    return fv.render_list(rows, token="TOK", q=q, **kw)


def test_turn_row_matches_by_my_message_and_shows_one_escaped_line():
    h = _turn("필터 잘린다", said=SAID)
    blocks = _row_blocks(h)
    assert [re.search(r'data-key="([^"]+)"', b).group(1) for b in blocks] == ["issue-1"]
    assert 'data-said="폰에서 &lt;b&gt;&quot;칩&quot;&lt;/b&gt;이 잘린다!"' in blocks[0]
    assert 'class="wf-said" data-said-line title="내가 보낸 글 · ' in blocks[0] and "<b>\"칩\"" not in blocks[0]
    assert "data-said" not in _turn("필터", said=SAID)                    # 제목만으로 맞으면 줄 없음


def test_said_line_tooltip_time_and_decision_head():
    line = widefind.SaidLine("답 글", "2026-12-18T09:05:00", "dec")
    h = fv.said_html(line)
    assert 'title="결정에 쓴 답 · 12-18 09:05"' in h and '<span class="wf-said-t" data-wd-name>답 글</span>' in h
    assert '<b class="wf-said-k">결정 답</b>' in h                          # 폰에는 툴팁이 없다 — 낱말이 보여야 안다
    assert "wf-said-k" not in fv.said_html(line._replace(kind="chat"))
    assert fv.said_html(None) == "" and fv.said_attr(None) == ""


def test_mine_tab_row_shows_the_line_too():
    rows = _mrows([_me(1, title="견적 보내기")], {1: {"project": "가나은행"}})   # tests/test_mine_view.py 의 재료
    h = fv.render_list(rows, token="T", now=MINE_NOW, q="견적 잘린다", tab="mine", said=SAID)
    board = h[h.index("data-mine-board"):]
    assert re.findall(r'data-nav-item data-key="issue-(\d+)"', board) == ["1"] and "data-said-line" in board


def test_turn_body_layer_is_last_and_skips_rows_already_shown():
    h = _turn("잘린다", said=SAID, body=BODY)
    assert h.index('data-key="issue-1"') < h.index('id="wf-g-xbody"')
    sec = h[h.index('id="wf-g-xbody"'):]
    assert "본문·대화·결정에서 맞은 이슈 1건" in sec and 'data-key="xbody-7"' in sec and 'data-key="xbody-1"' not in sec
    assert "<b>리포트</b>" in sec and "data-nav-main" not in sec
    more = _turn("잘린다", said=SAID, body=BODY._replace(more=True))
    assert "맞은 이슈 1건+" in more


def test_turn_zero_list_with_body_rows_has_no_zero_line_and_off_note_goes_to_guide():
    h = _turn("없는말", body=BODY._replace(rows=BODY.rows[:1]))
    assert '<div class="fbox-zero" data-wd-fzero data-subj="이슈가" hidden>' in h and 'id="wf-g-xbody"' in h
    off = _turn("없는말", body=widefind.Body((), False, "off"))
    assert "본문 색인을 못 읽어 본문·대화·결정에서는 못 찾았다" in off and "data-bodyoff" in off
    assert "검색 창에서 더 찾기 — 「필터」" in _turn("필터")


def test_body_section_drops_shown_and_is_empty_without_rows():
    assert fv.body_section(None) == "" and fv.body_section(BODY, shown={1, 7}) == ""
    s = fv.body_section(BODY)
    assert s.count('class="wf-xb"') == 2 and "맞은 이슈 2건" in s and 'title="' + fv.BODY_TIP + '"' in s



@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _seed_views(conn):
    a = new_issue(conn, "필터 칸"); b = new_issue(conn, "본문 이슈")
    d.chat(conn, a, d.stamp(NOW, 30), d.SID, "c0000a5a5", "폰에서 칩이 잘린다!")
    index_docs([dict(kind="issue", key=f"i:{b}", body="칩이 잘린다 본문 너구리", label="b", href=f"/issues/{b}")])
    return a, b


def test_made_view_said_line_and_body_layer(conn):
    a, b = _seed_views(conn)
    h = mv.render_page({"view": ["made"], "q": ["잘린다"]})
    assert f'data-key="issue-{a}"' in h and 'data-said="폰에서 칩이 잘린다!"' in h and "data-said-line" in h
    assert f'data-key="xbody-{b}"' in h and 'data-wd-total="1"' in h          # 층은 수에 안 든다
    assert h.index(f'data-key="issue-{a}"') < h.index('id="wf-g-xbody"')
    s, frag = mv.render_rows({"view": ["made"], "q": ["잘린다"], "offset": ["100"]})
    assert "wf-g-xbody" not in frag                                             # 덧붙임 덩이에는 층이 없다


def test_list_view_said_line_body_layer_and_zero(conn):
    a, b = _seed_views(conn)
    f = issues.render_issues_page("TOK", q="잘린다", frag=True)
    assert f'data-key="issue-{a}"' in f and "data-said-line" in f and f'data-key="xbody-{b}"' in f
    only = issues.render_issues_page("TOK", q="너구리", frag=True)                # 목록 0, 층만
    assert f'data-key="xbody-{b}"' in only and '<div class="fbox-zero" data-wd-fzero data-subj="이슈가" hidden>' in only
    assert "data-wd-nozero" not in only                                          # 0건 줄 판단은 엔진의 beside 가 한다


def test_made_and_list_views_say_so_when_the_index_cannot_be_read(conn, monkeypatch):
    a, _b = _seed_views(conn)
    def boom(*x, **k):
        raise OSError("색인 없음")
    monkeypatch.setattr(widefind, "body_hits", boom)
    assert 'data-bodyoff' in mv.render_page({"view": ["made"], "q": ["잘린다"]})
    assert 'data-bodyoff' in issues.render_issues_page("TOK", q="잘린다", frag=True)


def test_made_view_layer_only_keeps_zero_line_hidden_and_layer_never_repeats_a_row(conn):
    a, b = _seed_views(conn)
    only = mv.render_page({"view": ["made"], "q": ["너구리"]})
    assert f'data-key="xbody-{b}"' in only and 'data-wd-fzero data-subj="이슈가" hidden>' in only
    both = mv.render_page({"view": ["made"], "q": ["잘린다"]})
    assert f'data-key="xbody-{a}"' not in both                                     # 목록에 선 이슈는 층에 안 나온다


def test_done_line_count_includes_my_message_matches(conn):
    a = new_issue(conn, "끝난 일")
    d.chat(conn, a, d.stamp(NOW, 30), d.SID, "c0000b6b6", "코끼리 그림이 잘린다")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (a,)); conn.commit()
    f = issues.render_issues_page("TOK", q="코끼리", frag=True)
    assert "완료 <b>1</b>" in f


def test_made_view_chip_filter_drops_the_body_layer_and_keeps_zero_line(conn):
    a, b = _seed_views(conn)
    for extra in ({"state": ["done"]}, {"report": ["1"]}, {"from": ["2026-01-01"]}):
        h = mv.render_page({"view": ["made"], "q": ["너구리"], **extra})
        assert "wf-g-xbody" not in h and f'data-key="xbody-{b}"' not in h
        assert '<p data-wd-fzt>「너구리」에 맞는 이슈가 없다</p>' in h        # 0건 줄이 층에 가려지지 않고 선다


def test_made_view_done_order_drops_the_body_layer_too(conn):
    a, b = _seed_views(conn)
    h = mv.render_page({"view": ["made"], "q": ["너구리"], "order": ["done"]})   # 처리된 순은 처리 사건 있는 이슈로 좁아진다
    assert "wf-g-xbody" not in h and f'data-key="xbody-{b}"' not in h


def test_list_view_chip_filter_drops_the_body_layer_and_keeps_zero_line(conn):
    a, b = _seed_views(conn)
    for kw in ({"state": "doing"}, {"tag": "없는태그"}, {"owner": "claude"}, {"archived": True}, {"req_only": True}):
        f = issues.render_issues_page("TOK", q="너구리", frag=True, **kw)
        assert "wf-g-xbody" not in f and f'data-key="xbody-{b}"' not in f
