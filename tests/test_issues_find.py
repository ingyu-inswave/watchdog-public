"""이슈 화면 찾기 판 1(이슈 #2344, spec `specs/2026-12-04-issues-find-design.md`) — 거르기 칸, 도구줄, 머지 큐 띠 걷기와
정지 행.

- 거르기 규칙(판단 5·39): 번호 앞자리와 제목 낱말(모두 들어야), 본문은 안 본다 — `tracker.filter_match` 와 `list_issues(q=)`.
- 차례별 거르기(판단 7·41·33): 묶음 안에서 거르고 빈 묶음은 숨고, 대기 접이는 펴고, 맨 앞에 「검색 창에서 더 찾기」 줄.
- 정지 행(판단 48): 「내 차례」 끝 「머지 큐 몫」 층의 첫 행(세지 않는다, 이슈 #20141), 거르는 동안 숨는다.
- 도구줄(#2280 판단 10·48·88, 판단 9·10·47): 나눔 단추 둘 + ⋯ + 거르기 칸.
- 주소: `/issues?q=` 는 차례별, 다른 쿼리는 종전 그대로. 상태별의 목록 몸통 조각 `frag=rows`.
"""
import html
import re
import urllib.parse

from helpers import LiveConsole, new_issue

import flow
import flow_view as fv
import issues
import merge_queue
import tracker
import ui
from test_flow_page import NOW, TODAY, _issue, _req, _row_blocks, _rows, _sess


# ── 거르기 규칙 ──────────────────────────────────────────────────────────────

def test_filter_match_number_prefix_and_all_title_words():
    m = tracker.filter_match
    assert m("", "아무 제목", [1])
    assert m("23", "무관", [2344]) and m("#23", "무관", [2344])       # 번호 앞자리
    assert not m("44", "무관", [2344])                                 # 뒷자리는 번호로 안 맞는다
    assert m("44", "4400 건 정리", [1])                                 # 제목에 든 숫자는 맞는다
    assert m("대화 면", "[관제소 대화 탭] 글자 크기를 줄이면 면 높이", [1])
    assert not m("대화 없는말", "[관제소 대화 탭]", [1])                 # 낱말 모두
    assert m("ABC", "abc 정리", [1])                                    # 대소문자 무시
    assert m("12", "무관", [None, 99, 120])                            # 사슬 구성원 번호도 본다


def test_list_issues_q_is_number_prefix_and_title_only():
    conn = tracker.connect()
    a = new_issue(conn, "대화 면 글자 크기", body="본문에만 있는 낱말 코끼리")
    b = new_issue(conn, "다른 이슈 50%_할인")
    ids = lambda q: [r["id"] for r in tracker.list_issues(conn, q=q)]   # noqa: E731
    assert ids("코끼리") == []                                          # 본문은 안 본다(문항 15)
    assert ids("대화 크기") == [a]
    assert ids(str(a)[:1]) and a in ids(str(a))
    assert ids(f"#{b}") == [b]
    assert ids("50%_") == [b] and ids("5_%") == []                     # % _ 는 글자 그대로
    conn.close()


# ── 차례별 거르기 ─────────────────────────────────────────────────────────────

def _filtered(q, rows=None, **kw):
    rows = rows if rows is not None else _rows(
        [_issue(1, title="대화 면 고치기"), _issue(2, title="머지 큐 손보기"), _issue(3, title="대화 기록")],
        sess=[_sess(1, "wait", "decision"), _sess(2, "work", "working", bg="bbbbbbbb")])
    return fv.render_list(rows, token="TOK", q=q, **kw)


def test_turn_filter_keeps_matching_rows_in_their_groups_and_hides_empty_groups():
    h = _filtered("대화")
    keys = [re.search(r'data-key="([^"]+)"', b).group(1) for b in _row_blocks(h)]
    assert keys == ["issue-1", "issue-3"]
    assert re.findall(r'<section class="wf-b" id="wf-g-([a-z]+)"', h) == ["me", "wait"]
    assert 'data-q="대화"' in h
    assert "data-q" not in _filtered("")


def test_turn_filter_guide_line_is_first_and_opens_search_window():
    h = _filtered("대화 면")
    guide = '<a class="wf-guide" href="/search?q=%EB%8C%80%ED%99%94%20%EB%A9%B4" data-sw-q="대화 면" data-search="/search?q=">'
    assert guide in h and h.index(guide) < h.index('<section class="wf-b"')
    assert "검색 창에서 더 찾기 — 「대화 면」" in h
    # 거르지 않을 때도 길잡이·0건 줄(공용 `ui.filter_zero`, 이슈 #20007 판 3)은 숨긴 채 선다 — 화면 거르기가 서버 조각 전에 켠다
    plain = _filtered("")
    assert '<div class="wf-guides" data-guides hidden>' in plain and '<div class="fbox-zero" data-wd-fzero data-subj="이슈가" hidden>' in plain
    assert '<div class="wf-guides" data-guides>' in h and '<div class="fbox-zero" data-wd-fzero data-subj="이슈가" hidden>' in h


def test_turn_filter_guide_leads_with_the_made_view_line_and_its_count():
    """판단 7·41 — 길잡이 맨 앞 「끝난 이슈까지 만든 순에서 보기 — n건」, n 은 만든 순 「전체」의 같은 글 수(서버가 센다).
    수 자리는 어느 글의 수인지(`data-mq`)를 들어 화면 거르기가 글이 바뀌면 숨긴다. 수를 못 세면 줄만 선다."""
    h = _filtered("대화 면", made_n=1234)
    made = re.search(r'<a class="wf-guide" href="([^"]*)" data-keepq data-made>(.*?)</a>', h)
    assert made and made.group(1) == "/issues?view=made&amp;q=%EB%8C%80%ED%99%94%20%EB%A9%B4"
    assert '끝난 이슈까지 만든 순에서 보기<span data-mn data-mq="대화 면"> — 1,234건</span>' in made.group(2)
    assert "format_list_bulleted" in made.group(2)
    assert made.start() < h.index('data-sw-q="대화 면"') < h.index('<section class="wf-b"')      # 맨 앞, 「검색 창에서 더 찾기」 앞
    assert "data-mn" not in _filtered("대화 면")                         # 못 셈 — 수 없이 줄만
    assert "끝난 이슈까지 만든 순에서 보기</span>" in _filtered("대화 면")
    assert "data-made" in _filtered("")                                  # 숨은 길잡이 상자 안에 서 있다(스크립트가 켠다)
    # 0건이어도 그 줄이 끝난 이슈까지 본다
    none = _filtered("없는말", made_n=3)
    assert '<div class="fbox-zero" data-wd-fzero data-subj="이슈가"><p data-wd-fzt>' in none and "— 3건" in none
    # 만든 순·상태별 길잡이엔 이 줄이 없다
    assert "data-made" not in fv.guide("대화")


def test_made_count_is_the_made_view_total_for_that_word():
    conn = tracker.connect()
    a = new_issue(conn, "대화 면 하나")
    b = new_issue(conn, "대화 면 둘")
    new_issue(conn, "다른 것")
    tracker.update(conn, b, state="done")
    try:
        assert tracker.made_count(conn, "대화 면") == 2 == tracker.made_rows(conn, q="대화 면")["total"]
        assert tracker.made_count(conn, f"#{a}") == tracker.made_rows(conn, q=f"#{a}")["total"]
        assert tracker.made_count(conn, "") == 3
    finally:
        conn.close()


def test_flow_list_counts_the_made_view_only_when_filtering(monkeypatch):
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1, title="가나")]), [], ""))
    monkeypatch.setattr(fv, "_halts", lambda: [])
    conn = tracker.connect()
    new_issue(conn, "가나 끝난 일")
    new_issue(conn, "가나 둘")
    conn.close()
    calls = []
    real = tracker.made_count
    # 거르기 글 수만 적는다 — 대기 「모두」 줄의 수(`state="open"`)는 따로 센다(아래 시험). 두 부름 모두 `ids`(보는 저장소의 이슈
    # 집합, 「전체」면 None)·`works`(일 색인)를 실을 수 있으므로 `state` 로 가른다(이슈 #20179 판 4 작업 5 `_scope_ids`)
    monkeypatch.setattr(tracker, "made_count", lambda c, q="", **kw: (None if kw.get("state") else calls.append(q)) or real(c, q, **kw))
    assert "— 2건" in fv.render_list_fragment("TOK", q="가나") and calls == ["가나"]
    assert "— 2건" in fv.render_page("TOK", q="가나")
    calls.clear()
    fv.render_list_fragment("TOK")
    assert calls == []                                                   # 거르지 않으면 안 센다


def test_wait_more_line_counts_the_made_open_view_not_the_bucket(monkeypatch):
    """대기 「n건 모두 — 만든 순 「대기」」 의 n 은 누른 뒤 서는 쪽의 수(만든 순 「대기」 = `open` 이고 보관 아님)다. 차례별 대기
    구획에는 세션 없는 진행·보류 이슈도 들어 구획 수와 다르다(사본 31 대 28). 구획 알약은 그대로 구획 수."""
    many = _rows([_issue(i, title=f"대기 {i}") for i in range(1, issues.WAIT_FOLD_AFTER + 4)])
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (many, [], ""))
    monkeypatch.setattr(fv, "_halts", lambda: [])
    conn = tracker.connect()
    for i in range(4):
        new_issue(conn, f"열린 일 {i}")
    tracker.update(conn, new_issue(conn, "보류 일"), state="hold")
    tracker.update(conn, new_issue(conn, "진행 일"), state="doing")
    arch = new_issue(conn, "보관 일")
    conn.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (arch,))
    conn.commit()
    want = tracker.made_rows(conn, state="open")["total"]
    assert tracker.made_count(conn, state="open") == want == 4
    conn.close()
    for h in (fv.render_list_fragment("TOK"), fv.render_page("TOK")):
        assert f"<span>대기 {want}건 모두 — 만든 순 「대기」</span>" in h
        assert f'<span class="pill idle">{len(many)}</span>' in h                # 알약은 구획 수 그대로


def test_turn_filter_no_match_is_one_line_plus_guide():
    h = _filtered("없는말")
    assert '<p data-wd-fzt>「없는말」에 맞는 이슈가 없다</p>' in h and "data-guides>" in h
    assert "검색 창에서 「없는말」 찾기" in h and "검색 창에서 더 찾기" not in h        # 0건 줄 단추가 「검색 창에서 더 찾기」 일을 한다
    assert '<section class="wf-b"' not in h and fv.EMPTY not in h


def test_turn_filter_shows_every_matching_wait_row_without_the_more_line():
    """거를 때 대기는 맞는 행을 다 싣고 「대기 n건 모두」 줄이 없다(판단 7, 시안 — 판단 40 의 줄은 안 거를 때만)."""
    many = _rows([_issue(i, title=f"대기 {i}") for i in range(1, issues.WAIT_FOLD_AFTER + 4)])
    plain = fv.render_list(many, token="TOK")
    assert "data-wmore" in plain and f'<span class="pill idle">{len(many)}</span>' in plain
    h = fv.render_list(many, token="TOK", q="대기")
    assert "data-wmore" not in h and "data-wover" not in h and len(_row_blocks(h)) == len(many)


def test_flow_fragment_and_page_carry_q(monkeypatch):
    seen = []
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1, title="가나"),
                                                                           _issue(2, title="다라")]), [], ""))
    monkeypatch.setattr(fv, "_halts", lambda: seen.append(1) or [])
    f = fv.render_list_fragment("TOK", q="가나")
    assert 'data-key="issue-1"' in f and 'data-key="issue-2"' not in f
    p = fv.render_page("TOK", q="가나")
    assert 'data-key="issue-1"' in p and 'data-key="issue-2"' not in p and 'value="가나"' in p


# ── 머지 큐 정지 행(판단 48) ──────────────────────────────────────────────────

HALT = ("EdgeSquare", f"{TODAY}T09:41:07 · 큐 12 #2300 feat-x 게이트 red — 실패 3")


def test_halt_row_stands_uncounted_under_the_merge_head_and_links_to_merge():
    rows = _rows([_issue(1), _issue(2)], sess=[_sess(1, "wait", "ask")])
    h = fv.render_list(rows, token="TOK", halts=[HALT], now=NOW)
    me = h[h.index('id="wf-g-me"'):h.index('id="wf-g-wait"')]
    counted, stop = me.split('<div class="wf-layer', 1)
    assert 'data-key="issue-1"' in counted and "halt-" not in counted and '<span class="pill warn">1</span>' in counted
    assert "머지 큐 몫" in stop and 'data-key="halt-EdgeSquare"' in stop and stop.count("data-nav-main") == 1
    assert 'href="/merge"' in stop and "warning" in stop and "wf-danger" in stop
    assert "머지 큐가 멈췄다 · EdgeSquare · 09:41 부터" in stop and "머지 큐에서 다시 돌린다" in stop


def test_halt_row_stands_alone_and_hides_while_filtering():
    h = fv.render_list(_rows([_issue(1)]), token="TOK", halts=[HALT], now=NOW)
    assert 'id="wf-g-me"' in h and "머지 큐가 멈췄다" in h
    assert "머지 큐가 멈췄다" not in fv.render_list(_rows([_issue(1)]), token="TOK", halts=[HALT], q="이슈", now=NOW)
    # 다른 날 정지는 날짜까지, 사유에 시각이 없으면 시각을 뺀다
    other = fv.render_list([], token="TOK", halts=[("A", "2026-10-01T23:05:00 · x"), ("B", "손으로 세움")], now=NOW)
    assert "머지 큐가 멈췄다 · A · 10-01 23:05 부터" in other and "머지 큐가 멈췄다 · B<" in other


def test_merge_queue_halt_rows_reads_halt_keys(monkeypatch):
    import config
    import merge_worker
    conn = tracker.connect()
    assert merge_queue.halt_rows(conn) == []
    key = config.MERGE_REPO_DEFAULT
    tracker.setting_set(conn, merge_worker.halt_key(key), HALT[1])
    assert merge_queue.halt_rows(conn) == [(merge_queue._repo_label(key), HALT[1])]
    conn.close()


def test_issue_page_has_no_merge_strip(monkeypatch):
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [], ""))
    h = fv.render_page("TOK")
    assert "/merge/strip" not in h and "merge-strip" not in h
    assert "wf-lhead" not in h                                           # 범례는 ⋯ 「행 읽는 법」으로
    assert "/merge/strip" not in ui.FLOW_JS and "refreshStrip" not in ui.FLOW_JS


# ── 도구줄 ────────────────────────────────────────────────────────────────

def _segs(h):
    seg = h[h.index('wf-seg'):h.index("</div>", h.index('wf-seg'))]
    return re.findall(r'<a class="chip( on)?" href="([^"]+)" data-base="([^"]+)"([^>]*)>(?:<span class="msr" aria-hidden="true">check</span>)?([^<]+)</a>', seg)


def test_toolbar_segments_three_with_grouping_tooltips_and_q():
    # 판 2 가 가운데에 「만든 순」을 넣었다(판단 9·10)
    h = fv.toolbar("turn", q="대화 면")
    segs = _segs(h)
    assert [s[4] for s in segs] == ["차례별", "만든 순", "상태별"]
    assert [s[1] for s in segs] == ["/issues?q=%EB%8C%80%ED%99%94%20%EB%A9%B4",
                                    "/issues?view=made&amp;q=%EB%8C%80%ED%99%94%20%EB%A9%B4",
                                    "/issues?view=list&amp;q=%EB%8C%80%ED%99%94%20%EB%A9%B4"]
    assert [s[2] for s in segs] == ["/issues", "/issues?view=made", "/issues?view=list"]
    assert segs[0][0] == " on" and segs[1][0] == segs[2][0] == "" and 'aria-current="page"' in segs[0][3]
    assert "다음에 누가 움직이나로 묶음" in segs[0][3] and "저장된 상태로 묶음" in segs[2][3]
    assert "이슈 번호(만든 차례)대로" in segs[1][3]
    assert "data-tabs" in h                                               # ← → 보기 전환(keys.js viewTab)


def test_toolbar_menu_items():
    h = fv.toolbar("turn")
    menu = h[h.index('class="rowmenu wf-tools"'):]
    # 항목에 속성이 더 붙을 수 있다 — 「조수 시작」은 `data-sec`(조수 창이 가로챈다, 이슈 #20243)
    assert re.findall(r'<a class="mi" href="([^"]+)"[^>]*>([^<]+)</a>', menu) == [
        ("/issues?view=chains", "사슬 보기"), ("/field", "기술지원 시작"), ("/secretary/start", "조수 시작"),
        ("/delegate", "맡길 거리"), ("/merge", "머지 큐 열기")]     # 맡길 거리는 「지금」 묶음에서 왔다(#20145 판 2 판단 20)
    assert "맡길 거리" in re.search(r'<summary aria-label="더 보기 — 보기"[^>]*>', menu).group(0)    # 툴팁 글에도
    assert "행 읽는 법" in menu and fv.LEGEND in menu and fv.LEGEND_CELLS in menu
    assert "<kbd>n</kbd> 새 이슈" in menu and "<kbd>f</kbd> 필터 칸" in menu and "<kbd>j</kbd>" in menu
    # 키와 행 누르는 법(#2280 판단 88 → 이슈 #20145) — Enter·→·`.`·r, 폰 누름·길게 누름, 데스크톱 누름·점 셋
    legend = menu[menu.index('<div class="wf-legend-b">'):menu.index("</details>")]
    assert re.findall(r"<p>(.*?)</p>", legend) == [
        fv.LEGEND, fv.LEGEND_CELLS,
        "<kbd>n</kbd> 새 이슈 · <kbd>f</kbd> 필터 칸 · <kbd>j</kbd>/<kbd>k</kbd> 행 이동 · <kbd>Enter</kbd> 들어가기 · "
        "<kbd>→</kbd> 동작 판 · <kbd>.</kbd> 판의 고정 · <kbd>r</kbd> 판의 기록 쓰기",
        fv.LEGEND_TOUCH, fv.LEGEND_DESK]     # 한 번 누름=판(이슈 #20255), 숨은 값·관련 이슈 펼침(이슈 #20284, test_flow_page)
    for v in ("list", "chains", "made"):
        other = fv.toolbar(v)
        assert "행 읽는 법" not in other and "길게 누르면" not in other and "<kbd>Enter</kbd>" not in other


def test_toolbar_filter_field_contract():
    h = fv.toolbar("list", q="ab")
    field = re.search(r"<input [^>]*data-wd-filter[^>]*>", h).group(0)
    assert 'name=' not in field and "data-wd-find" not in field          # `/` 가 가로채지 않는다(판단 49)
    assert 'value="ab"' in field and 'data-view="list"' in field
    # 공용 칸(`ui.filter_box`, 이슈 #20007 판 3) — 안내 글은 「번호·제목 거르기」 한 문형, 본문 안내는 0건 줄 단추가 맡는다
    assert 'placeholder="번호·제목 필터" aria-label="번호·제목 필터"' in field and 'data-unit="이슈"' in field
    assert 'class="fbox" role="search" data-wd-fbox' in h
    assert re.search(r'data-wd-fbox><button [^>]*class="fbtn"[^>]*data-wd-fmenu', h)    # 칸 맨 앞은 필터 메뉴 단추다(「내 요청」, 이슈 #20525 판 2)
    jump = re.search(r'data-jump="([^"]+)"', field).group(1)
    rx = re.compile(html.unescape(jump), re.I)
    assert rx.search("#12") and rx.search("1.2") and not rx.search("12") and not rx.search("대화")


def test_chains_toolbar_has_no_pressed_segment_and_no_filter():
    h = fv.toolbar("chains", q="x")
    assert "chip on" not in h and "data-wd-filter" not in h
    assert [s[1] for s in _segs(h)] == ["/issues", "/issues?view=made", "/issues?view=list"]


def test_old_head_link_and_view_chips_are_gone(monkeypatch):
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [], ""))
    for h in (fv.render_page("TOK"), issues.render_issues_page("TOK")):
        # /field 는 화면 메뉴 한 줄 — 서랍 칸·서브탭 칩(이슈 #20243 판 3 「기술지원」 칸)은 메뉴라 따로 센다
        assert "wf-views" not in h and h.count('class="mi" href="/field"') == 1 and "btns end" not in h
        assert h.count('href="/field"') == 1 + h.count('class="ditem sub" href="/field"') + h.count('class="chip" href="/field"')
        assert ui.ISSUEFIND_JS in h
        assert h.index(ui.FILTERBOX_JS) < h.index(ui.ISSUEFIND_JS)          # 공용 거르기 모듈이 이슈 엔진 앞에


# ── 상태별: 같은 칸, 목록 몸통 조각 ─────────────────────────────────────────

def test_list_view_uses_filter_field_not_search_form():
    h = issues.render_issues_page("TOK", q="ab")
    assert 'class="searchbar"' not in h and ">찾기</button>" not in h
    assert 'data-wd-filter' in h and 'data-view="list"' in h
    assert '<div class="iss-list" data-pane="ilist"' in h


def test_list_rows_fragment_is_the_list_body_only():
    conn = tracker.connect()
    a = new_issue(conn, "가나다 하나")
    new_issue(conn, "라마바 둘")
    conn.close()
    f = issues.render_issues_page("TOK", q="가나다", frag=True)
    assert f.startswith('<div class="iss-list" data-pane="ilist" data-q="가나다"')
    assert "<html" not in f and "data-wd-filter" not in f
    assert f'/issues/{a}"' in f and "라마바" not in f
    assert 'class="chips scrollx"' in f                                   # 칩은 몸통과 함께 갈린다(q 를 싣는다)


def test_list_back_and_chips_never_emit_a_q_only_issues_url():
    assert issues.list_back(q="foo bar") == "/issues?view=list&q=foo%20bar"
    assert issues.list_back(q="x", state="open") == "/issues?state=open&q=x"
    assert issues.list_back() == "/issues?view=list"
    chip = issues._chip("전체", {"q": "x"}, True)
    assert 'href="/issues?view=list&amp;q=x"' in chip


# ── 주소 ────────────────────────────────────────────────────────────────

def test_routes_q_only_is_turn_view_other_queries_unchanged():
    conn = tracker.connect()
    a = new_issue(conn, "가나다 하나")
    new_issue(conn, "라마바 둘")
    conn.close()
    with LiveConsole() as c:
        s, body = c.get("/issues?q=" + urllib.parse.quote("가나다"))
        assert s == 200 and 'data-pane="list"' in body and 'data-q="가나다"' in body
        s, body = c.get("/issues?q=")
        assert s == 200 and 'data-pane="list"' in body
        s, body = c.get("/issues?view=list&q=" + urllib.parse.quote("가나다"))
        assert s == 200 and 'data-pane="ilist"' in body and 'data-pane="list"' not in body
        s, body = c.get("/issues?state=open")
        assert s == 200 and 'data-pane="ilist"' in body
        s, body = c.get("/issues?view=list&frag=rows&q=" + urllib.parse.quote("가나다"))
        assert s == 200 and body.startswith('<div class="iss-list" data-pane="ilist"') and "라마바" not in body
        s, body = c.get("/issues/flow?q=" + urllib.parse.quote("라마바"))
        assert s == 200 and 'data-q="라마바"' in body and f'data-key="issue-{a}"' not in body
        assert c.get_raw(f"/issues?q=%23{a}")[:2] == (302, f"/issues/{a}")   # 명시 번호는 그대로 간다


# ── 스크립트 ────────────────────────────────────────────────────────────────

def test_keys_f_tries_the_filter_field_first():
    js = ui.KEYS_JS
    fn = js[js.index("function focusFind(){"):js.index("function codeTrayAdd")]
    assert fn.index("[data-wd-filter]") < fn.index("codef")


def test_flow_js_refresh_carries_the_filter_and_typing_does_not_block_it():
    js = ui.FLOW_JS
    assert "frag('/issues/flow' + fq(q))" in js and "window._wfRefresh = function(q){ return latest(refreshList(true, false, null, q)); };" in js
    busy = js[js.index("function busy(){"):js.index("function dirty(except){")]
    assert "[data-wd-filter]" in busy


def test_issuefind_js_has_no_console_path_literals_and_core_pieces():
    js = ui.ISSUEFIND_JS
    assert "fetch('/" not in js and "'/issues" not in js and "'/search" not in js
    # 주소·쉬는 시간·지우기는 공용 모듈(web/filterbox.js) 몫이다 — 엔진은 그 모듈에 붙는다(이슈 #20007 판 3)
    for needle in ("window.wdFilter", "F.mount(inp", "frag=rows", "window._sw.open(null, {q:", "data-drag", "window._wfRefresh",
                   "data-sw-q", "data-wd-total", "api.flush()"):
        assert needle in js, needle
    # 주소의 글 `q` 는 모듈이 고친다. 엔진이 주소를 고치는 자리는 「내 요청」 칩(`asked`, 이슈 #20525 판 2) 하나다
    assert js.count("history.replaceState(") == 1 and "DEBOUNCE" not in js
    assert "history.replaceState(" in js[js.index("function setAsked("):js.index("function toggle(")]



def test_list_body_fragment_never_follows_the_number_jump():
    """몸통 조각(`frag=rows`)은 번호 주소 꼴 `q` 에도 302 하지 않는다 — 따라가면 조각 자리에 상세 쪽이 끼었다(리뷰 Important 3).
    쪽 주소(조각 아님)의 바로 가기는 그대로다."""
    conn = tracker.connect()
    a = new_issue(conn, "가나다 하나")
    conn.close()
    with LiveConsole() as c:
        s, loc, body = c.get_raw(f"/issues?view=list&frag=rows&q=%23{a}")
        assert (s, loc) == (200, "") and body.startswith('<div class="iss-list" data-pane="ilist"')
        assert c.get_raw(f"/issues?view=list&q=%23{a}")[:2] == (302, f"/issues/{a}")


def test_chains_menu_has_no_way_to_itself():
    # 사슬 보기의 ⋯ 에 지금 쪽을 가리키는 「사슬 보기」는 없다(리뷰 Minor)
    h = fv.toolbar("chains")
    assert "사슬 보기" not in h and 'href="/merge"' in h and 'href="/field"' in h


def test_toolbar_menu_button_is_an_icon_button_not_the_done_more_link():
    """⋯ 는 아이콘 단추다 — 옛 이름 `wf-more` 는 최근 끝남 「더 보기」 링크(12px 글)와 겹쳐 ⋯ 가 작은 글자로 섰다(리뷰 Minor)."""
    from helpers import css_rule
    h = fv.toolbar("turn")
    assert 'class="rowmenu wf-tools"' in h and "wf-more" not in h
    assert f'aria-label="더 보기 — 보기"' in h and ui.icon("more_horiz") in h
    css = open(fv.__file__.rsplit("/", 1)[0] + "/web/shell.css", encoding="utf-8").read()
    btn = css_rule(css, ".wf-bar>.wf-tools>summary")
    assert "min-width:32px" in btn and "min-height:32px" in btn and "border:1px solid var(--control-border)" in btn
    assert "font-size:calc(20px * var(--uz, 1))" in css_rule(css, ".wf-bar>.wf-tools>summary .msr")
    assert ".wf-bar>.wf-tools>summary{min-width:44px;min-height:44px}" in css    # 폰·터치


def test_page_fallback_has_no_dead_filter_field(monkeypatch):
    # 행을 못 만든 쪽에는 거르기 스크립트가 안 실리니 칸도 안 그린다(리뷰 Minor)
    def boom(conn, now=None, **kw):
        raise RuntimeError("깨짐")
    monkeypatch.setattr(flow, "build", boom)
    h = fv.render_page("TOK", q="ab")
    assert "차례별 보기를 만들 수 없다" in h and "data-wd-filter" not in h and "wf-seg" in h


def test_rows_carry_ids_and_title_for_the_on_screen_filter():
    """화면 거르기(issuefind.js)의 재료 — 차례별 행은 번호와 사슬 구성원 번호(서버 `render_list(q=)` 가 보는 번호와 같다)·제목,
    이슈 없는 행은 제목만, 상태별 행은 번호(접힌 사슬은 시작점까지)·제목. 본문은 싣지 않는다."""
    rep = _issue(11, title="대표 <제목>", _members=[{"id": 10, "state": "done", "done_at": "2026-10-13T18:00:00"},
                                                 {"id": 11, "state": "open", "done_at": None}])
    rows = _rows([rep]) + _rows([], sess=[_sess(None, "work", "working", bg="dddddddd")])
    h = fv.render_list(rows, token="TOK")
    assert 'data-key="issue-11" data-ids="11 10" data-title="대표 &lt;제목&gt;" data-lp data-rp-full>' in h
    assert re.search(r'data-key="bg-dddddddd" data-ids="" data-title="[^"]+" data-lp>', h)
    conn = tracker.connect()
    a = new_issue(conn, "상태별 행", body="본문 낱말 코끼리")
    conn.close()
    lst = issues.render_issues_page("TOK", frag=True)
    assert f'data-key="issue-{a}" data-ids="{a}" data-title="상태별 행"' in lst and "코끼리" not in lst
    assert '<div class="wf-guides" data-guides hidden>' in lst and '<div class="fbox-zero" data-wd-fzero data-subj="이슈가" hidden>' in lst


def test_list_body_shows_the_guide_line_when_filtered():
    conn = tracker.connect()
    new_issue(conn, "가나다 하나")
    conn.close()
    f = issues.render_issues_page("TOK", q="가나다", frag=True)
    assert '<div class="wf-guides" data-guides>' in f and 'data-sw-q="가나다"' in f
    assert '<div class="fbox-zero" data-wd-fzero data-subj="이슈가" hidden>' in f                                                   # 걸린 행이 있으면 숨은 채
    assert 'data-q="가나다" data-wd-total="1"' in f                      # 이 글로 센 미결 행 수(판단 45)


def test_list_body_zero_for_the_filter_text_is_the_shared_zero_line():
    """상태별도 거르기 글이 0건이면 공용 0건 줄(판단 29) — 서버 빈 카드는 안 선다. 완료만 걸렸거나 요건 거르기면 카드가
    말하고 뿌리에 `data-wd-nozero`(이슈 엔진이 0건 줄을 안 켠다). 칩만 걸린 빈 목록은 카드 그대로."""
    conn = tracker.connect()
    new_issue(conn, "가나다 하나", tags="t1")
    d = new_issue(conn, "끝난 일")
    tracker.update(conn, d, state="done")
    conn.close()
    f = issues.render_issues_page("TOK", q="zzz없음", frag=True)
    assert '<div class="fbox-zero" data-wd-fzero data-subj="이슈가"><p data-wd-fzt>「zzz없음」에 맞는 이슈가 없다</p>' in f
    assert '<p class="empty">' not in f and "data-wd-nozero" not in f and 'data-wd-total="0"' in f
    done = issues.render_issues_page("TOK", q="끝난", frag=True)
    assert "data-wd-nozero" in done and "조건에 맞는 미결 이슈가 없다" in done
    assert '<div class="fbox-zero" data-wd-fzero data-subj="이슈가" hidden>' in done
    chip = issues.render_issues_page("TOK", tag="없는태그", frag=True)
    assert "조건에 맞는 이슈가 없다" in chip and "data-wd-nozero" not in chip


def test_guide_line_has_one_text_span_marked_for_the_script():
    # 스크립트가 고칠 글 자리는 data-gt 하나 — 아이콘 span(리거처 글꼴)과 갈린다
    for q in ("", "대화"):
        g = fv.guide(q)
        assert g.count("data-gt") == 1 and g.count("<span data-gt>") == 1 and "data-guides" in g
        assert re.search(r'<span class="msr"[^>]*>search</span><span data-gt>', g)


def test_legend_item_in_the_menu_is_styled_like_the_other_items():
    # ⋯ 의 「행 읽는 법」(접이 summary)도 a.mi 와 같은 안쪽 여백·글꼴, 폰·터치 44px(리뷰 — 왼쪽에 붙어 섰다)
    from helpers import css_rule
    css = open(fv.__file__.rsplit("/", 1)[0] + "/web/shell.css", encoding="utf-8").read()
    rule = css_rule(css, ".rowmenu .rmenu summary.mi")
    for decl in ("padding:10px 12px", "font-size:calc(13.5px * var(--uz, 1))", "font-weight:600", "display:flex"):
        assert decl in rule, decl
    assert ".rowmenu .rmenu summary.mi{min-height:44px}" in css
