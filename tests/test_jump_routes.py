"""번호로 바로 가기의 라우트 그물(이슈 #835) — do_GET 을 실제로 지나가며 잰다."""
import os
import urllib.parse

import flow_view
import merge_queue
import search
import tracker
import ui
from helpers import LiveConsole

_WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


def _seed():
    """새 DB 의 첫 행들 — 이슈 1, 결정 1.1, 리포트 1, 큐 1, 그리고 이슈 2. 회의록 M1 은 meetings
    플러그인의 `test_core_slots.py::test_go_m1_redirects_to_the_meeting` 이 심는다(판 E)."""
    c = tracker.connect()
    try:
        iid = tracker.create(c, "번호로 갈 이슈", size="S")
        did = tracker.add_decision(c, iid, title="무엇을 고를까", body="b")
        tracker.add_report(c, iid, "결과 리포트 하나", 10)
        tracker.merge_req_create(c, iid, "i1-x", "초록", repo="claude")
        second = tracker.create(c, "둘째 이슈", size="S")
    finally:
        c.close()
    assert (iid, second) == (1, 2)
    return did


def test_go_redirects_each_kind_to_its_screen():
    did = _seed()
    with LiveConsole() as lc:
        for q, want in (("%231", "/issues/1"), ("1.1", f"/decisions?d={did}"),
                        ("r1", "/issues/1/report/1"), ("q1", "/merge?all=1&at=1#mq1"),
                        ("2", "/issues/2")):
            status, loc, _body = lc.get_raw("/go?q=" + q)
            assert (status, loc) == (302, want), q


def test_go_lists_candidates_for_an_ambiguous_number():
    _seed()
    with LiveConsole() as lc:
        status, loc, body = lc.get_raw("/go?q=1")
    assert status == 200 and loc == ""
    assert 'id="jump"' in body
    for href in ("/issues/1", "/issues/1/report/1", "/merge?all=1&amp;at=1#mq1"):
        assert f'href="{href}"' in body


def test_go_404_for_a_missing_number_and_search_for_non_addresses():
    _seed()
    with LiveConsole() as lc:
        status, _loc, body = lc.get_raw("/go?q=%2399999")
        assert status == 404 and "없는 번호다" in body
        assert lc.get_raw("/go?q=hello")[:2] == (302, "/search?q=hello")
        assert lc.get_raw("/go")[:2] == (302, "/search?q=")


def test_go_location_cannot_be_split_by_input():
    with LiveConsole() as lc:
        raw = urllib.parse.quote("x\r\nSet-Cookie: a=b")
        status, loc, _body = lc.get_raw("/go?q=" + raw)
    assert status == 302 and loc == "/search?q=" + raw


def test_merge_card_has_an_anchor_and_target_is_styled():
    _seed()
    assert 'id="mq1"' in merge_queue.render_page("tok", show_all=True)
    # 머지 큐 행은 이슈 #2413 판 1 부터 카드가 아니라 `.mq-item` 이다 — 앵커 표시는 그 화면 스타일(`web/mq.css`)
    with open(os.path.join(_WEB, "mq.css"), encoding="utf-8") as f:
        assert ".mq .mq-item:target{" in f.read()


def test_issues_search_box_jumps_on_an_explicit_address():
    did = _seed()
    with LiveConsole() as lc:
        assert lc.get_raw("/issues?q=%231")[:2] == (302, "/issues/1")
        assert lc.get_raw("/issues?q=1.1")[:2] == (302, f"/decisions?d={did}")
        # 다른 필터가 걸려 있어도 명시 주소면 간다
        assert lc.get_raw("/issues?state=done&tag=x&q=%231")[:2] == (302, "/issues/1")


def test_issues_bare_number_shows_the_card_on_every_list():
    """맨숫자는 어디로 갈지 정하지 않는다 — 거르기 칸 아래에 후보 카드가 서고 거른 결과도 그대로다. 쪽과 치는 대로 받는 조각이 같다(이슈 #20619)."""
    _seed()
    with LiveConsole() as lc:
        for path in ("/issues?view=made&q=1", "/issues/made/rows?q=1", "/issues?t=work&q=1", "/issues/flow?t=work&q=1"):
            status, loc, body = lc.get_raw(path)
            assert (status, loc) == (200, ""), path
            assert body.count('id="jump"') == 1 and 'href="/issues/1/report/1"' in body, path
            assert body.index('id="jump"') > body.index("data-pane="), path      # 몸통 안이라 조각과 함께 갈린다
            assert 'data-key="issue-1"' in body, path
            if "/issues?" in path:
                assert body.index('id="jump"') > body.index("data-wd-filter"), path
        for path in ("/issues?view=made", "/issues/made/rows?q=%EB%B2%88%ED%98%B8", "/issues/flow?t=work"):
            assert 'id="jump"' not in lc.get_raw(path)[2], path


def test_issues_missing_explicit_address_neither_jumps_nor_shows_a_card():
    _seed()
    with LiveConsole() as lc:
        status, loc, body = lc.get_raw("/issues?q=%2399999")
        assert status == 200 and loc == "" and 'id="jump"' not in body
        status, _loc, body = lc.get_raw("/issues?q=%EB%B2%88%ED%98%B8")   # 「번호」
        assert status == 200 and 'id="jump"' not in body


def test_issues_filter_field_hands_number_addresses_to_the_server():
    # 「#번호는 바로 간다」는 거르기 칸 Enter 가 맡는다(이슈 #2344 구현자 몫) — 칸이 번호 주소 꼴을 들고 있다
    assert 'data-jump="' in flow_view.render_page("tok")
    # 번호 주소 꼴의 Enter 는 그 글을 실은 쪽 주소로(이슈 #20007 판 3 — 이슈 엔진의 top 이 돌려주고 공용 모듈이 간다)
    assert "if (JUMP.test(q)) return here(q);" in ui.ISSUEFIND_JS


def test_search_hits_carry_the_card_and_data_go_on_the_all_tab_only():
    _seed()
    frag = search.render_hits("#1", "all")
    assert frag.startswith('<div id="hits" data-go="/issues/1"><div class="card" id="jump">')
    assert "맞는 게 없다" not in frag                      # 카드가 섰으면 빈 안내는 없다
    bare = search.render_hits("1", "all")
    assert bare.startswith('<div id="hits">') and 'id="jump"' in bare
    assert "data-go" not in bare                           # 맨숫자는 곧장 가지 않는다
    other = search.render_hits("#1", "symbol")
    assert "data-go" not in other and 'id="jump"' not in other
    missing = search.render_hits("#99999", "all")
    assert "data-go" not in missing and 'id="jump"' not in missing
    assert "맞는 게 없다" in missing
    assert 'id="jump"' not in search.render_hits("hello", "all")
    assert 'id="jump"' not in search.render_hits("", "all")


def test_search_page_redirects_only_without_a_tab():
    _seed()
    with LiveConsole() as lc:
        assert lc.get_raw("/search?q=%231")[:2] == (302, "/issues/1")
        status, _loc, body = lc.get_raw("/search?q=q1&tab=all")
        assert status == 200
        assert 'data-go="/merge?all=1&amp;at=1#mq1"' in body and 'id="jump"' in body
        assert lc.get_raw("/search?q=%231&tab=name")[0] == 200
        # 옛 탭 이름은 새 이름으로 302(이슈 #1409 UX 결정 42) — 번호 주소의 302 와는 다른 갈래다
        assert lc.get_raw("/search?q=%231&tab=symbol")[:2] == (302, "/search?q=%231&tab=name")
        assert lc.get_raw("/search?q=1")[0] == 200
        assert lc.get_raw("/search?q=%2399999")[0] == 200
        status, _loc, frag = lc.get_raw("/search/hits?q=%231&tab=all")
        assert status == 200 and frag.startswith('<div id="hits" data-go="/issues/1">')


def test_search_form_names_the_issue_prefix():
    assert "<code>#12</code> 이슈" in search.render_page("")


def test_code_js_moves_only_after_enter():
    """글자 핀 — 이동은 Enter 가 부른 요청이 받은 조각으로만 한다. 손잡이의 change
    처리기는 `go` 에 이벤트 객체를 넘기므로 참 판정이 아니라 `===true` 로 가른다."""
    with open(os.path.join(_WEB, "code.js"), encoding="utf-8") as f:
        js = f.read()
    for needle in ("getAttribute('data-go')", "location.replace(", "go(true)", "===true",
                   "swap(h);if(jump)leap();"):
        assert needle in js, needle
    assert "e.preventDefault();clearTimeout(timer);go(true);" in js
    # 치는 동안의 길: `/code` 는 150ms 그대로, `/search` 만 0~30ms(이슈 #1381 ④). 디바운스 값은
    # 한 자리(`DEBOUNCE`)에서 갈리고 입력·좁힘 두 처리기가 그것을 쓴다.
    assert "DEBOUNCE=SEARCH?20:150" in js
    # 입력 처리기 줄을 통째로 — `setTimeout(go,DEBOUNCE)` 은 두 번 나와 한쪽만 바뀌면 위 줄이 못 잡는다
    assert ("inp.addEventListener('input',function(){clearTimeout(timer);"
            "timer=setTimeout(go,DEBOUNCE);});") in js
    assert "setTimeout(go,150)" not in js, "디바운스 숫자를 처리기에 다시 박았다 — DEBOUNCE 를 써라"


def test_redirect_carries_the_panel_flag_and_only_then():
    """패널(`chrome=0`) 안의 요청이 낸 302 는 그 표시를 잇는다 — 안 이으면 패널이
    목적지에서 전체 틀을 그린다. 표시는 요청마다 읽어 다음 요청으로 새지 않는다."""
    _seed()
    with LiveConsole() as lc:
        assert lc.get_raw("/issues?q=%231&chrome=0")[:2] == (302, "/issues/1?chrome=0")
        assert lc.get_raw("/search?q=q1&chrome=0")[:2] == (302, "/merge?all=1&at=1&chrome=0#mq1")
        assert lc.get_raw("/go?q=hello&chrome=0")[:2] == (302, "/search?q=hello&chrome=0")
        # 표시가 없으면 종전과 같은 글자다 — 바로 앞 요청이 chrome=0 이었어도 새지 않는다
        assert lc.get_raw("/go?q=%231")[:2] == (302, "/issues/1")
        assert lc.get_raw("/search?q=q1")[:2] == (302, "/merge?all=1&at=1#mq1")
        assert lc.get_raw("/go?q=hello")[:2] == (302, "/search?q=hello")
